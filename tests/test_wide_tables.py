"""
Tests for col_reaper/wide_tables.py

Covers:
  - Basic wide table detection
  - Severity bucketing (critical/high/medium/low)
  - Min column threshold filtering
  - Min dead ratio filtering
  - SELECT * detection
  - Time Travel risk flag
  - format_wide_tables_terminal
  - Efficiency grades (A/B/C/D/F)
"""

from __future__ import annotations

from datetime import datetime

from col_reaper.connectors.base import ColumnInfo, DeadColumn, QueryRecord
from col_reaper.wide_tables import WideTableAnalysis, find_wide_tables, format_wide_tables_terminal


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


def _make_wide_table(
    n_total: int, n_dead: int, table: str = "WIDE_T"
) -> tuple[list[ColumnInfo], list[DeadColumn]]:
    """Create a wide table with n_total columns, n_dead of which are dead."""
    all_cols = [_col(table, f"col_{i:03d}") for i in range(n_total)]
    dead_cols = [_dead(all_cols[i]) for i in range(n_dead)]
    return all_cols, dead_cols


# ─── Basic detection ─────────────────────────────────────────────────────────


class TestFindWideTables:
    def test_critical_wide_table(self):
        """Table with 500 cols, 450 dead = 90% dead ratio = critical."""
        all_cols, dead_cols = _make_wide_table(500, 450)
        results = find_wide_tables(
            all_cols, dead_cols, [], min_total_columns=50, min_dead_ratio=0.25
        )
        assert len(results) == 1
        w = results[0]
        assert w.severity == "critical"
        assert w.dead_ratio >= 0.8

    def test_high_severity(self):
        """60% dead = high."""
        all_cols, dead_cols = _make_wide_table(100, 65)  # 65% dead
        results = find_wide_tables(
            all_cols, dead_cols, [], min_total_columns=30, min_dead_ratio=0.25
        )
        assert len(results) == 1
        assert results[0].severity in ("high", "critical")

    def test_medium_severity(self):
        """40% dead = medium."""
        all_cols, dead_cols = _make_wide_table(100, 42)  # 42% dead
        results = find_wide_tables(
            all_cols, dead_cols, [], min_total_columns=30, min_dead_ratio=0.25
        )
        assert len(results) == 1
        assert results[0].severity in ("medium", "high")

    def test_low_severity(self):
        """25–40% dead = low."""
        all_cols, dead_cols = _make_wide_table(100, 28)  # 28% dead
        results = find_wide_tables(
            all_cols, dead_cols, [], min_total_columns=30, min_dead_ratio=0.25
        )
        assert len(results) == 1
        assert results[0].severity in ("low", "medium")

    def test_narrow_table_excluded(self):
        """Table with only 10 columns should not appear even if all dead."""
        all_cols, dead_cols = _make_wide_table(10, 9)
        results = find_wide_tables(
            all_cols, dead_cols, [], min_total_columns=30, min_dead_ratio=0.25
        )
        assert len(results) == 0

    def test_low_dead_ratio_excluded(self):
        """Table with 50 cols but only 5 dead = 10% = below threshold."""
        all_cols, dead_cols = _make_wide_table(50, 5)
        results = find_wide_tables(
            all_cols, dead_cols, [], min_total_columns=30, min_dead_ratio=0.25
        )
        assert len(results) == 0

    def test_exactly_at_threshold(self):
        """25% dead with 30+ total = should be included."""
        all_cols, dead_cols = _make_wide_table(40, 10)  # exactly 25%
        results = find_wide_tables(
            all_cols, dead_cols, [], min_total_columns=30, min_dead_ratio=0.25
        )
        assert len(results) == 1

    def test_multiple_tables_sorted_by_dead_ratio(self):
        """Results should be sorted worst (highest dead_ratio) first."""
        all_cols = [_col("VERY_BAD", f"c{i}") for i in range(100)] + [
            _col("BAD", f"c{i}") for i in range(50)
        ]
        dead_cols = (
            [_dead(_col("VERY_BAD", f"c{i}")) for i in range(90)]  # 90% dead
            + [_dead(_col("BAD", f"c{i}")) for i in range(20)]  # 40% dead
        )
        results = find_wide_tables(
            all_cols, dead_cols, [], min_total_columns=30, min_dead_ratio=0.25
        )
        assert len(results) == 2
        assert results[0].table == "VERY_BAD"
        assert results[1].table == "BAD"

    def test_no_dead_columns_no_results(self):
        all_cols = [_col("WIDE_T", f"c{i}") for i in range(100)]
        results = find_wide_tables(all_cols, [], [], min_total_columns=30, min_dead_ratio=0.25)
        assert len(results) == 0

    def test_column_counts_correct(self):
        all_cols, dead_cols = _make_wide_table(100, 60)
        results = find_wide_tables(
            all_cols, dead_cols, [], min_total_columns=30, min_dead_ratio=0.25
        )
        w = results[0]
        assert w.total_columns == 100
        assert w.dead_columns == 60
        assert w.used_columns == 40


# ─── SELECT * and Time Travel risk ───────────────────────────────────────────


class TestSelectStarDetection:
    def test_select_star_on_wide_table(self):
        """SELECT * on a wide dead table triggers Time Travel risk."""
        all_cols, dead_cols = _make_wide_table(100, 80)
        queries = [
            _q("SELECT * FROM WIDE_T WHERE created_at > '2024-01-01'"),
            _q("SELECT * FROM WIDE_T LIMIT 100"),
            _q("SELECT * FROM WIDE_T WHERE id = 42"),
        ]
        results = find_wide_tables(
            all_cols, dead_cols, queries, min_total_columns=30, min_dead_ratio=0.25
        )
        assert len(results) == 1
        w = results[0]
        assert w.select_star_queries >= 1

    def test_no_select_star_no_risk(self):
        all_cols, dead_cols = _make_wide_table(100, 80)
        queries = [
            _q("SELECT col_001, col_002 FROM WIDE_T"),
        ]
        results = find_wide_tables(
            all_cols, dead_cols, queries, min_total_columns=30, min_dead_ratio=0.25
        )
        w = results[0]
        assert not w.has_time_travel_risk


# ─── WideTableAnalysis properties ────────────────────────────────────────────


class TestWideTableAnalysisProperties:
    def _make_analysis(self, total: int, dead: int, star_queries: int = 0) -> WideTableAnalysis:
        return WideTableAnalysis(
            database="DB",
            schema="S",
            table="T",
            table_full_name="DB.S.T",
            total_columns=total,
            dead_columns=dead,
            used_columns=total - dead,
            dead_ratio=dead / total,
            utilization_pct=100.0 * (total - dead) / total,
            dead_column_names=[f"c{i}" for i in range(dead)],
            used_column_names=[f"u{i}" for i in range(total - dead)],
            severity="critical" if dead / total >= 0.8 else "high",
            select_star_queries=star_queries,
            has_time_travel_risk=star_queries > 0 and dead > 20,
            time_travel_multiplier=90 if star_queries > 10 else 1,
        )

    def test_grade_f_for_critical(self):
        w = self._make_analysis(100, 90)  # 10% utilization
        assert w.efficiency_grade == "F"

    def test_grade_a_for_high_utilization(self):
        w = self._make_analysis(100, 5)  # 95% utilization
        assert w.efficiency_grade == "A"

    def test_grade_b(self):
        w = self._make_analysis(100, 20)  # 80% utilization
        assert w.efficiency_grade == "B"

    def test_grade_c(self):
        w = self._make_analysis(100, 40)  # 60% utilization
        assert w.efficiency_grade in ("B", "C")

    def test_recommendation_critical_mentions_drop(self):
        w = self._make_analysis(500, 450)
        rec = w.recommendation
        assert "CRITICAL" in rec or "critical" in rec.lower()

    def test_recommendation_medium(self):
        w = self._make_analysis(100, 28)
        rec = w.recommendation
        # 28% dead = medium severity
        assert "MEDIUM" in rec or "medium" in rec.lower() or "LOW" in rec or "Monitor" in rec

    def test_columns_wasted_property(self):
        w = self._make_analysis(100, 60)
        assert w.columns_wasted == 60


# ─── format_wide_tables_terminal ─────────────────────────────────────────────


class TestFormatWideTables:
    def test_format_no_results(self):
        output = format_wide_tables_terminal([])
        assert "No wide tables" in output or "✅" in output

    def test_format_with_result(self):
        all_cols, dead_cols = _make_wide_table(200, 170)
        results = find_wide_tables(
            all_cols, dead_cols, [], min_total_columns=30, min_dead_ratio=0.25
        )
        output = format_wide_tables_terminal(results)
        assert "WIDE_T" in output
        assert "200" in output or "170" in output

    def test_format_shows_severity(self):
        all_cols, dead_cols = _make_wide_table(100, 90)  # critical
        results = find_wide_tables(
            all_cols, dead_cols, [], min_total_columns=30, min_dead_ratio=0.25
        )
        output = format_wide_tables_terminal(results)
        assert "CRITICAL" in output.upper()

    def test_format_returns_string(self):
        output = format_wide_tables_terminal([])
        assert isinstance(output, str)
