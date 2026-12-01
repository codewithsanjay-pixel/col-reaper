"""
Tests for col_reaper/debt_score.py

Covers:
  - score_schema(): all 5 dimensions
  - Column utilization scoring
  - Table freshness scoring
  - Documentation coverage (with and without catalog)
  - Compliance readiness (PII detection)
  - Schema hygiene (antipatterns, wide tables)
  - Total score aggregation
  - Grade letters
  - score_all_schemas()
  - format_debt_score_terminal()
  - to_json() output
"""

from __future__ import annotations

import json
from datetime import datetime

import pytest

from col_reaper.connectors.base import ColumnInfo, DeadColumn, QueryRecord
from col_reaper.debt_score import (
    DebtDimension,
    SchemaDebtScore,
    format_debt_score_terminal,
    score_all_schemas,
    score_schema,
)


def _col(table: str, col: str, schema: str = "ANALYTICS", db: str = "DB") -> ColumnInfo:
    return ColumnInfo(database=db, schema=schema, table=table, column=col, data_type="VARCHAR")


def _dead(col_info: ColumnInfo) -> DeadColumn:
    return DeadColumn(
        column=col_info,
        last_seen=None,
        days_since_last_use=180,
        query_count_in_window=0,
        confidence="high",
    )


def _q(sql: str) -> QueryRecord:
    return QueryRecord(query_text=sql, executed_at=datetime.fromisoformat("2024-01-15T12:00:00"))


# ─── DebtDimension ───────────────────────────────────────────────────────────


class TestDebtDimension:
    def test_grade_a(self):
        d = DebtDimension("test", score=19.0, max_score=20.0)
        assert d.grade == "A"

    def test_grade_b(self):
        d = DebtDimension("test", score=16.0, max_score=20.0)
        assert d.grade == "B"

    def test_grade_c(self):
        d = DebtDimension("test", score=12.0, max_score=20.0)
        assert d.grade == "C"

    def test_grade_d(self):
        d = DebtDimension("test", score=8.0, max_score=20.0)
        assert d.grade == "D"

    def test_grade_f(self):
        d = DebtDimension("test", score=5.0, max_score=20.0)
        assert d.grade == "F"

    def test_grade_zero(self):
        d = DebtDimension("test", score=0.0, max_score=20.0)
        assert d.grade == "F"


# ─── score_schema: empty schema ──────────────────────────────────────────────


class TestScoreSchemaEmpty:
    def test_empty_schema_returns_zero(self):
        result = score_schema("ANALYTICS", "DB", [], [], [], None)
        assert result.total_score == 0.0

    def test_empty_schema_has_correct_name(self):
        result = score_schema("MY_SCHEMA", "MY_DB", [], [], [], None)
        assert result.schema_name == "MY_SCHEMA"
        assert result.database == "MY_DB"


# ─── Dimension 1: Column Utilization ─────────────────────────────────────────


class TestColumnUtilization:
    def test_all_columns_used(self):
        """Zero dead columns = 100% utilization = 20/20."""
        cols = [_col("T", f"c{i}") for i in range(10)]
        result = score_schema("ANALYTICS", "DB", cols, [], [], None)
        assert result.column_utilization.score == pytest.approx(20.0)

    def test_half_columns_dead(self):
        """50% dead = 50% utilization = 10/20."""
        cols = [_col("T", f"c{i}") for i in range(10)]
        dead = [_dead(cols[i]) for i in range(5)]
        result = score_schema("ANALYTICS", "DB", cols, dead, [], None)
        assert result.column_utilization.score == pytest.approx(10.0)

    def test_all_columns_dead(self):
        """100% dead = 0/20."""
        cols = [_col("T", f"c{i}") for i in range(10)]
        dead = [_dead(c) for c in cols]
        result = score_schema("ANALYTICS", "DB", cols, dead, [], None)
        assert result.column_utilization.score == pytest.approx(0.0)

    def test_utilization_pct_stored(self):
        cols = [_col("T", f"c{i}") for i in range(10)]
        dead = [_dead(cols[i]) for i in range(2)]
        result = score_schema("ANALYTICS", "DB", cols, dead, [], None)
        assert result.column_utilization.pct == pytest.approx(80.0)


# ─── Dimension 2: Table Freshness ────────────────────────────────────────────


class TestTableFreshness:
    def test_all_tables_queried(self):
        """All tables appear in query history = 20/20."""
        cols = [_col("ORDERS", "id"), _col("USERS", "id")]
        queries = [
            _q("SELECT id FROM ORDERS"),
            _q("SELECT id FROM USERS"),
        ]
        result = score_schema("ANALYTICS", "DB", cols, [], queries, None)
        assert result.table_freshness.score > 0.0

    def test_no_tables_queried(self):
        """No queries = 0 freshness."""
        cols = [_col("ORDERS", "id"), _col("USERS", "id")]
        result = score_schema("ANALYTICS", "DB", cols, [], [], None)
        assert result.table_freshness.score == pytest.approx(0.0)

    def test_half_tables_fresh(self):
        cols = [_col("ORDERS", "id"), _col("GHOST_T", "id")]
        queries = [_q("SELECT id FROM ORDERS")]
        result = score_schema("ANALYTICS", "DB", cols, [], queries, None)
        assert result.table_freshness.score == pytest.approx(10.0)

    def test_dead_tables_count(self):
        cols = [_col("ORDERS", "id"), _col("GHOST_T", "id")]
        queries = [_q("SELECT id FROM ORDERS")]
        result = score_schema("ANALYTICS", "DB", cols, [], queries, None)
        assert result.dead_tables == 1


# ─── Dimension 3: Documentation Coverage ─────────────────────────────────────


class TestDocumentationCoverage:
    def test_no_catalog_gives_zero(self):
        cols = [_col("T", "c1"), _col("T", "c2")]
        result = score_schema("ANALYTICS", "DB", cols, [], [], documented_column_names=None)
        assert result.documentation_coverage.score == pytest.approx(0.0)

    def test_all_documented(self):
        cols = [_col("T", "c1"), _col("T", "c2")]
        doc_names = {"T.c1", "T.c2"}
        result = score_schema("ANALYTICS", "DB", cols, [], [], documented_column_names=doc_names)
        assert result.documentation_coverage.score == pytest.approx(20.0)

    def test_half_documented(self):
        cols = [_col("T", "c1"), _col("T", "c2")]
        doc_names = {"T.c1"}
        result = score_schema("ANALYTICS", "DB", cols, [], [], documented_column_names=doc_names)
        assert result.documentation_coverage.score == pytest.approx(10.0)

    def test_none_documented_with_empty_set(self):
        cols = [_col("T", "c1"), _col("T", "c2")]
        result = score_schema("ANALYTICS", "DB", cols, [], [], documented_column_names=set())
        assert result.documentation_coverage.score == pytest.approx(0.0)


# ─── Dimension 4: Compliance Readiness ───────────────────────────────────────


class TestComplianceReadiness:
    def test_no_pii_gives_perfect_score(self):
        """No PII columns = no compliance risk = 20/20."""
        cols = [_col("T", "order_count"), _col("T", "total_revenue")]
        result = score_schema("ANALYTICS", "DB", cols, [], [], None)
        assert result.compliance_readiness.score == pytest.approx(20.0)

    def test_dead_pii_reduces_score(self):
        """Dead email column = compliance risk = less than 20."""
        cols = [_col("T", "user_email"), _col("T", "order_count")]
        dead = [_dead(_col("T", "user_email"))]
        result = score_schema("ANALYTICS", "DB", cols, dead, [], None)
        assert result.compliance_readiness.score < 20.0

    def test_all_pii_dead_gives_zero(self):
        """All PII columns dead = 0/20."""
        cols = [_col("T", "email"), _col("T", "phone")]
        dead = [_dead(_col("T", "email")), _dead(_col("T", "phone"))]
        result = score_schema("ANALYTICS", "DB", cols, dead, [], None)
        assert result.compliance_readiness.score == pytest.approx(0.0)

    def test_active_pii_no_penalty(self):
        """PII columns that are actively used = no penalty."""
        cols = [_col("T", "email"), _col("T", "order_count")]
        # No dead columns
        result = score_schema("ANALYTICS", "DB", cols, [], [], None)
        assert result.compliance_readiness.score == pytest.approx(20.0)


# ─── Dimension 5: Schema Hygiene ─────────────────────────────────────────────


class TestSchemaHygiene:
    def test_clean_schema_perfect_hygiene(self):
        cols = [_col("T", "user_id"), _col("T", "email"), _col("T", "created_at")]
        result = score_schema("ANALYTICS", "DB", cols, [], [], None)
        assert result.schema_hygiene.score == pytest.approx(20.0)

    def test_tmp_column_reduces_hygiene(self):
        cols = [_col("T", "user_id"), _col("T", "tmp_migration_flag")]
        result = score_schema("ANALYTICS", "DB", cols, [], [], None)
        assert result.schema_hygiene.score < 20.0

    def test_deprecated_column_reduces_hygiene(self):
        cols = [_col("T", "user_id"), _col("T", "address_deprecated")]
        result = score_schema("ANALYTICS", "DB", cols, [], [], None)
        assert result.schema_hygiene.score < 20.0

    def test_v2_column_reduces_hygiene(self):
        cols = [_col("T", "user_id"), _col("T", "total_v2"), _col("T", "total_v3")]
        result = score_schema("ANALYTICS", "DB", cols, [], [], None)
        # 2 anti-patterns out of 3 = significant penalty
        assert result.schema_hygiene.score < 15.0

    def test_all_antipatterns_gives_low_hygiene(self):
        cols = [
            _col("T", "tmp_col"),
            _col("T", "col_bak"),
            _col("T", "data_v2"),
            _col("T", "field_copy"),
            _col("T", "test_flag"),
        ]
        result = score_schema("ANALYTICS", "DB", cols, [], [], None)
        assert result.schema_hygiene.score < 5.0


# ─── Total score and grades ───────────────────────────────────────────────────


class TestTotalScore:
    def test_perfect_schema_scores_100(self):
        """Perfect schema: all columns used, all tables queried, documented, no PII dead, clean names."""
        cols = [_col("ORDERS", "order_id"), _col("ORDERS", "total")]
        queries = [_q("SELECT order_id, total FROM ORDERS")]
        doc_names = {"ORDERS.order_id", "ORDERS.total"}
        result = score_schema("ANALYTICS", "DB", cols, [], queries, doc_names)
        assert result.total_score == pytest.approx(100.0)

    def test_zero_score_worst_case(self):
        """Worst case: all columns dead, undocumented, PII all dead, antipatterns, no queries."""
        cols = [_col("T", "tmp_email"), _col("T", "tmp_phone")]
        dead = [_dead(c) for c in cols]
        result = score_schema("ANALYTICS", "DB", cols, dead, [], documented_column_names=set())
        assert result.total_score < 10.0

    def test_grade_a_above_90(self):
        s = SchemaDebtScore("S", "DB")
        s.column_utilization = DebtDimension("x", 19.0)
        s.table_freshness = DebtDimension("x", 19.0)
        s.documentation_coverage = DebtDimension("x", 18.0)
        s.compliance_readiness = DebtDimension("x", 19.0)
        s.schema_hygiene = DebtDimension("x", 19.0)
        assert s.total_score >= 90.0
        assert s.grade == "A"

    def test_grade_f_below_50(self):
        s = SchemaDebtScore("S", "DB")
        # All zeros
        assert s.total_score == 0.0
        assert s.grade == "F"


# ─── score_all_schemas ────────────────────────────────────────────────────────


class TestScoreAllSchemas:
    def test_groups_by_schema(self):
        cols = [
            _col("T1", "c1", schema="SCHEMA_A"),
            _col("T2", "c2", schema="SCHEMA_B"),
        ]
        scores = score_all_schemas(cols, [], [], None)
        schema_names = {s.schema_name for s in scores}
        assert "SCHEMA_A" in schema_names
        assert "SCHEMA_B" in schema_names

    def test_sorted_worst_first(self):
        cols = [_col("T1", f"c{i}", schema="BAD") for i in range(10)] + [
            _col("T2", f"c{i}", schema="GOOD") for i in range(10)
        ]
        dead = [_dead(_col("T1", f"c{i}", schema="BAD")) for i in range(10)]
        queries = [_q("SELECT c0 FROM T2")]
        scores = score_all_schemas(cols, dead, queries, None)
        assert scores[0].schema_name == "BAD"

    def test_empty_returns_empty(self):
        scores = score_all_schemas([], [], [], None)
        assert scores == []


# ─── to_json and format ───────────────────────────────────────────────────────


class TestOutput:
    def test_to_json_valid(self):
        cols = [_col("T", "c1"), _col("T", "c2")]
        result = score_schema("ANALYTICS", "DB", cols, [], [], None)
        data = json.loads(result.to_json())
        assert "total_score" in data
        assert "grade" in data
        assert "dimensions" in data
        assert "column_utilization" in data["dimensions"]

    def test_format_terminal_returns_str(self):
        cols = [_col("T", "c1"), _col("T", "c2")]
        result = score_schema("ANALYTICS", "DB", cols, [], [], None)
        output = format_debt_score_terminal([result])
        assert isinstance(output, str)
        assert len(output) > 0

    def test_format_terminal_empty(self):
        output = format_debt_score_terminal([])
        assert isinstance(output, str)

    def test_format_shows_schema_name(self):
        cols = [_col("T", "c1")]
        result = score_schema("MY_SCHEMA", "DB", cols, [], [], None)
        output = format_debt_score_terminal([result])
        assert "MY_SCHEMA" in output

    def test_status_emoji_green_for_high_score(self):
        s = SchemaDebtScore("S", "DB")
        s.column_utilization = DebtDimension("x", 20.0)
        s.table_freshness = DebtDimension("x", 20.0)
        s.documentation_coverage = DebtDimension("x", 20.0)
        s.compliance_readiness = DebtDimension("x", 20.0)
        s.schema_hygiene = DebtDimension("x", 20.0)
        assert s.status_emoji == "🟢"

    def test_status_emoji_red_for_low_score(self):
        s = SchemaDebtScore("S", "DB")
        # All zeros
        assert s.status_emoji == "🔴"

    def test_to_json_summary_has_column_counts(self):
        cols = [_col("T", f"c{i}") for i in range(5)]
        dead = [_dead(c) for c in cols[:2]]
        result = score_schema("ANALYTICS", "DB", cols, dead, [], None)
        data = json.loads(result.to_json())
        assert data["summary"]["total_columns"] == 5
        assert data["summary"]["dead_columns"] == 2
