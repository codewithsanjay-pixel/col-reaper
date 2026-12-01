"""Tests for col_reaper.scoring module."""

from __future__ import annotations

from datetime import datetime, timezone

from col_reaper.connectors.base import ColumnInfo, DeadColumn
from col_reaper.scoring import ColumnScore, score_column, score_label


def _make_dead(
    column: str,
    data_type: str = "VARCHAR(256)",
    schema: str = "PUBLIC",
    days_since: int | None = None,
) -> DeadColumn:
    col_info = ColumnInfo(
        database="DB",
        schema=schema,
        table="ORDERS",
        column=column,
        data_type=data_type,
    )
    return DeadColumn(
        column=col_info,
        last_seen=None if days_since is None else datetime(2024, 1, 1, tzinfo=timezone.utc),
        days_since_last_use=days_since,
        confidence="high",
    )


class TestScoreColumn:
    def test_legacy_column_scores_high(self):
        dead = _make_dead("legacy_user_flag")
        s = score_column(dead)
        assert s.total >= 40, f"Expected high score for legacy_ column, got {s.total}"
        assert "legacy" in s.reasoning.lower() or "dead-column pattern" in s.reasoning.lower()

    def test_deprecated_column_scores_high(self):
        dead = _make_dead("shipping_v1_address_deprecated")
        s = score_column(dead)
        assert s.total >= 40

    def test_generic_id_column_scores_low(self):
        dead = _make_dead("id")
        s = score_column(dead)
        # Generic "id" should get a penalty
        assert s.generic_penalty < 0

    def test_old_column_with_year_scores_high(self):
        dead = _make_dead("fb_pixel_id_2019")
        s = score_column(dead)
        assert s.total >= 30, f"Expected elevated score for year suffix, got {s.total}"
        assert s.name_signal > 0 or "year" in s.reasoning.lower()

    def test_expensive_type_increases_score(self):
        dead_text = _make_dead("some_col", data_type="TEXT")
        dead_varchar = _make_dead("some_col", data_type="VARCHAR(50)")
        s_text = score_column(dead_text)
        s_varchar = score_column(dead_varchar)
        assert s_text.type_signal >= s_varchar.type_signal

    def test_long_unseen_column_scores_high(self):
        dead = _make_dead("some_obscure_col", days_since=400)
        s = score_column(dead)
        assert s.age_signal >= 25

    def test_never_seen_column_max_age_signal(self):
        dead = _make_dead("orphan_col", days_since=None)
        s = score_column(dead)
        assert s.age_signal == 30

    def test_staging_schema_adds_signal(self):
        dead = _make_dead("some_col", schema="STAGING")
        s = score_column(dead)
        assert s.schema_signal > 0

    def test_score_capped_at_100(self):
        # Even with all signals firing, score should not exceed 100
        dead = _make_dead(
            "legacy_v2_deprecated_2018_backup",
            data_type="TEXT",
            schema="staging",
            days_since=400,
        )
        s = score_column(dead)
        assert s.total <= 100

    def test_score_minimum_zero(self):
        dead = _make_dead("id", days_since=1)
        s = score_column(dead)
        assert s.total >= 0

    def test_returns_column_score_dataclass(self):
        dead = _make_dead("test_col")
        s = score_column(dead)
        assert isinstance(s, ColumnScore)
        assert hasattr(s, "total")
        assert hasattr(s, "reasoning")


class TestScoreLabel:
    def test_high_score_label(self):
        assert "High" in score_label(80)

    def test_medium_score_label(self):
        assert "Medium" in score_label(55)

    def test_low_score_label(self):
        assert "Low" in score_label(20)

    def test_boundary_values(self):
        assert "High" in score_label(70)
        assert "Medium" in score_label(40)
        assert "Low" in score_label(39)
        assert "High" in score_label(100)
        assert "Low" in score_label(0)
