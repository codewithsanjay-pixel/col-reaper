"""Tests for impact analysis (col_reaper/impact.py)."""

from __future__ import annotations

import pytest

from col_reaper.connectors.base import ColumnInfo, DeadColumn, QueryRecord
from col_reaper.impact import (
    ColumnImpact,
    ImpactedQuery,
    analyze_column_impact,
    analyze_multiple_columns,
    format_impact_report,
)


def _make_dead(table: str, column: str) -> DeadColumn:
    col = ColumnInfo(database="DB", schema="ANALYTICS", table=table, column=column, data_type="varchar")
    return DeadColumn(column=col, last_seen=None, days_since_last_use=180, query_count_in_window=0)


def _make_query(sql: str, ts: str = "2026-10-01T00:00:00") -> QueryRecord:
    from datetime import datetime
    return QueryRecord(query_text=sql, executed_at=datetime.fromisoformat(ts))


# ── Truly dead column ─────────────────────────────────────────────────────────

def test_truly_dead_no_impact():
    dead = _make_dead("ORDERS", "legacy_col")
    queries = [_make_query("SELECT id, amount FROM DB.ANALYTICS.ORDERS")]
    impact = analyze_column_impact(dead, queries)
    assert impact.is_truly_dead
    assert impact.impact_count == 0


def test_impact_returns_columnimpact():
    dead = _make_dead("ORDERS", "legacy_col")
    impact = analyze_column_impact(dead, [])
    assert isinstance(impact, ColumnImpact)


# ── Column with active references ──────────────────────────────────────────────

def test_active_column_detected():
    dead = _make_dead("ORDERS", "user_id")
    queries = [_make_query("SELECT user_id, amount FROM DB.ANALYTICS.ORDERS WHERE status = 'done'")]
    impact = analyze_column_impact(dead, queries)
    assert not impact.is_truly_dead
    assert impact.impact_count > 0


def test_impact_count_matches():
    dead = _make_dead("ORDERS", "user_id")
    queries = [
        _make_query("SELECT user_id FROM DB.ANALYTICS.ORDERS"),
        _make_query("SELECT user_id FROM DB.ANALYTICS.ORDERS WHERE id > 1"),
        _make_query("SELECT amount FROM DB.ANALYTICS.ORDERS"),  # no user_id
    ]
    impact = analyze_column_impact(dead, queries)
    assert impact.impact_count == 2  # only 2 queries reference user_id


# ── SELECT * risk ─────────────────────────────────────────────────────────────

def test_star_select_risk_detected():
    dead = _make_dead("ORDERS", "legacy_col")
    queries = [_make_query("SELECT * FROM DB.ANALYTICS.ORDERS")]
    impact = analyze_column_impact(dead, queries)
    assert impact.has_star_select_risk
    assert impact.star_select_queries > 0


def test_star_select_no_explicit_ref():
    # SELECT * doesn't count as an explicit reference — just a risk flag
    dead = _make_dead("ORDERS", "legacy_col")
    queries = [_make_query("SELECT * FROM DB.ANALYTICS.ORDERS")]
    impact = analyze_column_impact(dead, queries)
    # still "dead" in terms of explicit refs — but has star risk
    assert impact.is_truly_dead
    assert impact.has_star_select_risk


# ── Risk level string ────────────────────────────────────────────────────────

def test_risk_level_low_for_truly_dead():
    dead = _make_dead("ORDERS", "legacy_col")
    impact = analyze_column_impact(dead, [])
    assert "LOW" in impact.risk_level.upper() or "🟢" in impact.risk_level


def test_risk_level_high_for_referenced():
    dead = _make_dead("ORDERS", "user_id")
    queries = [_make_query("SELECT user_id FROM DB.ANALYTICS.ORDERS")]
    impact = analyze_column_impact(dead, queries)
    assert "HIGH" in impact.risk_level.upper() or "🔴" in impact.risk_level


# ── Drop recommendation ────────────────────────────────────────────────────────

def test_drop_recommendation_safe():
    dead = _make_dead("ORDERS", "legacy_col")
    impact = analyze_column_impact(dead, [])
    rec = impact.drop_recommendation()
    assert "SAFE" in rec.upper() or "✅" in rec


def test_drop_recommendation_do_not_drop():
    dead = _make_dead("ORDERS", "user_id")
    queries = [_make_query("SELECT user_id FROM DB.ANALYTICS.ORDERS")]
    impact = analyze_column_impact(dead, queries)
    rec = impact.drop_recommendation()
    assert "DO NOT DROP" in rec or "❌" in rec


# ── Dark usage warnings ───────────────────────────────────────────────────────

def test_dark_usage_warnings_always_present():
    dead = _make_dead("ORDERS", "legacy_col")
    impact = analyze_column_impact(dead, [])
    assert len(impact.dark_usage_warnings) > 0


def test_dark_usage_kafka_warning():
    dead = _make_dead("ORDERS", "legacy_col")
    impact = analyze_column_impact(dead, [])
    all_warnings = " ".join(impact.dark_usage_warnings).lower()
    assert "kafka" in all_warnings or "spark" in all_warnings or "jdbc" in all_warnings


def test_lookback_warning_for_short_window():
    dead = _make_dead("ORDERS", "legacy_col")
    impact = analyze_column_impact(dead, [], since_days=30)
    all_warnings = " ".join(impact.dark_usage_warnings).lower()
    assert "30 days" in all_warnings or "annual" in all_warnings or "quarterly" in all_warnings


# ── analyze_multiple_columns ──────────────────────────────────────────────────

def test_analyze_multiple_returns_list():
    dead = [_make_dead("ORDERS", "legacy_col"), _make_dead("USERS", "old_field")]
    result = analyze_multiple_columns(dead, [])
    assert isinstance(result, list)
    assert len(result) == 2


# ── format_impact_report ──────────────────────────────────────────────────────

def test_format_impact_report_string():
    dead = [_make_dead("ORDERS", "legacy_col")]
    impacts = analyze_multiple_columns(dead, [])
    output = format_impact_report(impacts)
    assert isinstance(output, str)
    assert len(output) > 10


def test_format_includes_safe_count():
    dead = [_make_dead("ORDERS", "legacy_col")]
    impacts = analyze_multiple_columns(dead, [])
    output = format_impact_report(impacts)
    assert "1" in output  # 1 safe to drop
