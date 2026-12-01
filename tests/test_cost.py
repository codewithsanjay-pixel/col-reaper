"""Tests for cost estimation (col_reaper/cost.py)."""

from __future__ import annotations

import pytest

from col_reaper.connectors.base import ColumnInfo, DeadColumn
from col_reaper.cost import CostEstimate, _bytes_per_row_for_type, estimate_cost_savings


def _make_dead(table: str, column: str, data_type: str = "varchar") -> DeadColumn:
    col = ColumnInfo(
        database="DB",
        schema="ANALYTICS",
        table=table,
        column=column,
        data_type=data_type,
    )
    return DeadColumn(
        column=col,
        last_seen=None,
        days_since_last_use=400,
        query_count_in_window=0,
    )


# ── Empty input ───────────────────────────────────────────────────────────────


def test_empty_dead_columns():
    result = estimate_cost_savings([])
    assert result.dead_column_count == 0
    assert result.table_count == 0
    assert result.total_savings_usd_month == 0
    assert result.total_savings_usd_year == 0
    assert result.estimated_bytes == 0


# ── Basic output shape ────────────────────────────────────────────────────────


def test_returns_cost_estimate():
    dead = [_make_dead("ORDERS", "legacy_col")]
    result = estimate_cost_savings(dead)
    assert isinstance(result, CostEstimate)


def test_dead_column_count():
    dead = [_make_dead("ORDERS", "a"), _make_dead("ORDERS", "b"), _make_dead("USERS", "c")]
    result = estimate_cost_savings(dead)
    assert result.dead_column_count == 3


def test_table_count_unique():
    dead = [_make_dead("ORDERS", "a"), _make_dead("ORDERS", "b"), _make_dead("USERS", "c")]
    result = estimate_cost_savings(dead)
    assert result.table_count == 2


# ── Storage estimate ──────────────────────────────────────────────────────────


def test_storage_estimate_positive():
    dead = [_make_dead("BIG_TABLE", "old_col", "text")]
    result = estimate_cost_savings(
        dead,
        estimated_row_counts={"DB.ANALYTICS.BIG_TABLE": 10_000_000},
    )
    assert result.estimated_bytes > 0
    assert result.estimated_gb > 0
    assert result.storage_savings_usd_month > 0


def test_larger_type_costs_more():
    dead_text = [_make_dead("T1", "col", "text")]
    dead_int = [_make_dead("T1", "col", "number")]
    rows = {"DB.ANALYTICS.T1": 1_000_000}
    result_text = estimate_cost_savings(dead_text, estimated_row_counts=rows)
    result_int = estimate_cost_savings(dead_int, estimated_row_counts=rows)
    assert result_text.estimated_bytes > result_int.estimated_bytes


def test_variant_expensive():
    dead = [_make_dead("T1", "json_col", "variant")]
    rows = {"DB.ANALYTICS.T1": 1_000_000}
    result = estimate_cost_savings(dead, estimated_row_counts=rows)
    # variant = 100 bytes/row × 1M rows, uncompressed
    # estimated_bytes is the raw uncompressed estimate; compression applied for GB calc
    assert result.estimated_bytes == pytest.approx(100 * 1_000_000, rel=0.01)


def test_more_rows_costs_more():
    dead = [_make_dead("T", "col")]
    small = estimate_cost_savings(dead, estimated_row_counts={"DB.ANALYTICS.T": 100_000})
    large = estimate_cost_savings(dead, estimated_row_counts={"DB.ANALYTICS.T": 10_000_000})
    assert large.estimated_bytes > small.estimated_bytes


# ── Compute estimate ──────────────────────────────────────────────────────────


def test_compute_none_without_credits():
    dead = [_make_dead("T", "col")]
    result = estimate_cost_savings(dead)
    assert result.compute_savings_pct is None
    assert result.compute_savings_usd_month is None


def test_compute_estimate_with_credits():
    dead = [_make_dead("T", "col")]
    result = estimate_cost_savings(dead, monthly_credits_estimate=1000.0)
    assert result.compute_savings_pct is not None
    assert result.compute_savings_usd_month is not None
    assert result.compute_savings_usd_month > 0


def test_compute_with_col_counts():
    # 20 dead out of 100 total → 20% dead fraction → 10% effective (×0.5)
    dead = [_make_dead("T", f"col_{i}") for i in range(20)]
    col_counts = {"DB.ANALYTICS.T": 100}
    result = estimate_cost_savings(
        dead,
        all_column_counts=col_counts,
        monthly_credits_estimate=1000.0,
    )
    # 20% dead × 50% query overlap = 10% compute savings → 1000 × 0.10 × 3.00 = 300
    assert result.compute_savings_usd_month == pytest.approx(300.0, rel=0.05)


# ── Total savings ─────────────────────────────────────────────────────────────


def test_total_is_storage_plus_compute():
    dead = [_make_dead("T", "col")]
    result = estimate_cost_savings(dead, monthly_credits_estimate=500.0)
    expected = (result.storage_savings_usd_month or 0) + (result.compute_savings_usd_month or 0)
    assert result.total_savings_usd_month == pytest.approx(expected, rel=0.001)


def test_annual_is_12x_monthly():
    dead = [_make_dead("T", "col")]
    result = estimate_cost_savings(dead, monthly_credits_estimate=500.0)
    assert result.total_savings_usd_year == pytest.approx(
        result.total_savings_usd_month * 12, rel=0.001
    )


# ── Assumptions list ──────────────────────────────────────────────────────────


def test_assumptions_non_empty():
    dead = [_make_dead("T", "col")]
    result = estimate_cost_savings(dead)
    assert isinstance(result.assumptions, list)
    assert len(result.assumptions) > 0


def test_default_row_count_assumption_noted():
    dead = [_make_dead("T", "col")]
    result = estimate_cost_savings(dead)
    text = " ".join(result.assumptions).lower()
    assert "row count" in text or "rows" in text


# ── __str__ representation ────────────────────────────────────────────────────


def test_str_output_has_dead_count():
    dead = [_make_dead("T", "col")]
    result = estimate_cost_savings(dead)
    s = str(result)
    assert "1" in s


def test_str_output_has_savings():
    dead = [_make_dead("T", "col")]
    result = estimate_cost_savings(dead, monthly_credits_estimate=500.0)
    s = str(result)
    assert "$" in s


# ── _bytes_per_row_for_type helper ────────────────────────────────────────────


def test_varchar_bytes():
    assert _bytes_per_row_for_type("varchar") == 50


def test_text_bytes():
    assert _bytes_per_row_for_type("text") == 200


def test_number_bytes():
    assert _bytes_per_row_for_type("number") == 8


def test_boolean_bytes():
    assert _bytes_per_row_for_type("boolean") == 1


def test_variant_bytes():
    assert _bytes_per_row_for_type("variant") == 100


def test_unknown_type_default():
    assert _bytes_per_row_for_type("some_exotic_type") == 20


def test_type_with_precision_stripped():
    # varchar(255) should still map to varchar bucket
    assert _bytes_per_row_for_type("varchar(255)") == 50


def test_type_uppercase_handled():
    assert _bytes_per_row_for_type("VARCHAR") == 50
    assert _bytes_per_row_for_type("TEXT") == 200
