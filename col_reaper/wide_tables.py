"""
Wide Table Detector — col-reaper

THE PROBLEM (discovered through deep research):
================================================
Snowflake is columnar, but that doesn't mean it handles wide tables well.
Every column adds metadata overhead, micro-partition statistics, and planning
cost. A table with 500 columns where only 10 are ever SELECTed is an
active performance and cost bomb:

  • Each column = its own micro-partition metadata tracked at all times
  • DML on a 200-column table computes statistics for 2B column values (10M rows × 200 cols)
  • SELECT * on a 300-column table reads 30× more data than needed
  • Query planning scales with column count even for 3-column SELECTs
  • Time Travel storage is multiplied for every write to every unused column

This module finds tables where the ratio of USED columns to TOTAL columns
is dangerously low — a "dead weight ratio" — and reports the actual column
utilization to guide denormalization or column pruning.

WHAT NO OTHER TOOL SOLVES:
  - Monte Carlo: monitors data freshness, not column utilization ratios
  - dbt: documents models, doesn't analyze query-level column utilization
  - Atlan: catalogs columns, no utilization scoring
  - col-reaper: cross-references actual query history to find exactly
    which columns are NEVER used in a wide table

WHO THIS HELPS:
  - Teams inheriting Salesforce-synced tables (500+ columns, 10 used)
  - Teams with legacy ERP warehouse dumps
  - Any team that uses SELECT * in production queries
  - Organizations paying Snowflake Time Travel on wide high-churn tables
"""

from __future__ import annotations

from dataclasses import dataclass, field

from col_reaper.connectors.base import ColumnInfo, DeadColumn, QueryRecord


@dataclass
class WideTableAnalysis:
    """Analysis of a table with high dead column ratio."""

    database: str
    schema: str
    table: str
    table_full_name: str

    total_columns: int
    dead_columns: int
    used_columns: int

    dead_ratio: float  # 0.0–1.0: fraction of columns never used
    utilization_pct: float  # 100 - dead_ratio*100

    dead_column_names: list[str] = field(default_factory=list)
    used_column_names: list[str] = field(default_factory=list)

    # Severity bucketing
    severity: str = "low"  # low / medium / high / critical

    # Time Travel risk flag (high churn tables)
    has_time_travel_risk: bool = False
    time_travel_multiplier: int = 1  # up to 90x for 90-day retention on permanent tables

    # Estimated query performance impact
    select_star_queries: int = 0  # queries using SELECT * on this table

    @property
    def columns_wasted(self) -> int:
        return self.dead_columns

    @property
    def efficiency_grade(self) -> str:
        """Letter grade for column utilization."""
        if self.utilization_pct >= 90:
            return "A"
        if self.utilization_pct >= 75:
            return "B"
        if self.utilization_pct >= 50:
            return "C"
        if self.utilization_pct >= 25:
            return "D"
        return "F"

    @property
    def recommendation(self) -> str:
        if self.dead_ratio >= 0.8:
            return (
                f"CRITICAL: {self.dead_columns}/{self.total_columns} columns unused "
                f"({self.utilization_pct:.0f}% utilization). "
                "Consider splitting into a narrow core table + archive table, "
                "or dropping all dead columns after impact analysis."
            )
        if self.dead_ratio >= 0.5:
            return (
                f"HIGH: {self.dead_columns}/{self.total_columns} columns unused. "
                "Run `col-reaper scan` to generate DROP statements for all dead columns."
            )
        if self.dead_ratio >= 0.25:
            return (
                f"MEDIUM: {self.dead_columns}/{self.total_columns} columns unused. "
                "Review dead columns and drop in next maintenance window."
            )
        return f"LOW: {self.dead_columns}/{self.total_columns} columns unused. Monitor over time."


def find_wide_tables(
    all_columns: list[ColumnInfo],
    dead_columns: list[DeadColumn],
    queries: list[QueryRecord],
    min_total_columns: int = 30,
    min_dead_ratio: float = 0.25,
) -> list[WideTableAnalysis]:
    """
    Find tables where a significant fraction of columns are dead.

    Args:
        all_columns: All columns in the warehouse.
        dead_columns: Pre-computed dead columns from find_dead_columns().
        queries: All queries from query history (for SELECT * detection).
        min_total_columns: Only flag tables with at least this many columns.
        min_dead_ratio: Only flag tables where dead_ratio >= this threshold.

    Returns:
        List of WideTableAnalysis sorted by dead_ratio descending.
    """
    # Build per-table sets
    table_all_cols: dict[str, list[str]] = {}
    for col in all_columns:
        tname = col.table_full_name
        if tname not in table_all_cols:
            table_all_cols[tname] = []
        table_all_cols[tname].append(col.column)

    # Dead column names per table
    table_dead_cols: dict[str, list[str]] = {}
    for dc in dead_columns:
        tname = dc.column.table_full_name
        if tname not in table_dead_cols:
            table_dead_cols[tname] = []
        table_dead_cols[tname].append(dc.column.column)

    # SELECT * query count per table (for Time Travel risk)
    table_star_queries: dict[str, int] = {}
    for q in queries:
        qtxt = q.query_text.upper()
        if "SELECT *" in qtxt or "SELECT\n*" in qtxt:
            # Find which table(s) this references
            for tname in table_all_cols:
                parts = tname.split(".")
                bare = parts[-1].upper()
                if bare in qtxt:
                    table_star_queries[tname] = table_star_queries.get(tname, 0) + 1

    results = []
    for tname, all_cols in table_all_cols.items():
        total = len(all_cols)
        if total < min_total_columns:
            continue

        dead = table_dead_cols.get(tname, [])
        dead_count = len(dead)
        dead_ratio = dead_count / total if total > 0 else 0.0

        if dead_ratio < min_dead_ratio:
            continue

        used = [c for c in all_cols if c not in set(dead)]
        utilization_pct = 100.0 * len(used) / total

        # Severity
        if dead_ratio >= 0.8:
            severity = "critical"
        elif dead_ratio >= 0.6:
            severity = "high"
        elif dead_ratio >= 0.4:
            severity = "medium"
        else:
            severity = "low"

        # Decompose table_full_name
        parts = tname.split(".")
        db = parts[0] if len(parts) >= 3 else ""
        schema = parts[1] if len(parts) >= 3 else (parts[0] if len(parts) == 2 else "")
        table = parts[-1]

        star_queries = table_star_queries.get(tname, 0)

        results.append(
            WideTableAnalysis(
                database=db,
                schema=schema,
                table=table,
                table_full_name=tname,
                total_columns=total,
                dead_columns=dead_count,
                used_columns=len(used),
                dead_ratio=dead_ratio,
                utilization_pct=utilization_pct,
                dead_column_names=sorted(dead),
                used_column_names=sorted(used),
                severity=severity,
                select_star_queries=star_queries,
                # Time travel risk: tables with SELECT * reads get written constantly by pipelines
                has_time_travel_risk=star_queries > 0 and dead_count > 20,
                time_travel_multiplier=90 if star_queries > 10 else (30 if star_queries > 0 else 1),
            )
        )

    return sorted(results, key=lambda w: w.dead_ratio, reverse=True)


def format_wide_tables_terminal(analyses: list[WideTableAnalysis]) -> str:
    """Format wide table analysis as a terminal report."""
    if not analyses:
        return "✅  No wide tables with high dead-column ratios found.\n"

    _SEVERITY_ICON = {
        "critical": "🔴",
        "high": "🟠",
        "medium": "🟡",
        "low": "🟢",
    }

    lines = [
        "",
        "⚰   Wide Table Analysis — Column Utilization Report",
        "=" * 60,
        f"Found {len(analyses)} wide table(s) with low column utilization.",
        "",
    ]

    for w in analyses:
        icon = _SEVERITY_ICON.get(w.severity, "⚪")
        bar_used = "█" * int(w.utilization_pct / 5)
        bar_dead = "░" * (20 - len(bar_used))
        grade = w.efficiency_grade

        lines.append(f"{icon} [{w.severity.upper()}] {w.table_full_name}  (Grade: {grade})")
        lines.append(
            f"   Columns: {w.total_columns} total  |  {w.used_columns} used  |  {w.dead_columns} dead"
        )
        lines.append(f"   Utilization: [{bar_used}{bar_dead}] {w.utilization_pct:.0f}%")
        if w.select_star_queries > 0:
            lines.append(f"   ⚠️   {w.select_star_queries} SELECT * queries detected on this table")
        if w.has_time_travel_risk:
            lines.append(
                f"   ⏱️   TIME TRAVEL RISK: Dead columns are stored for each update. "
                f"Estimated {w.time_travel_multiplier}× storage multiplier."
            )
        lines.append(f"   → {w.recommendation}")
        lines.append("")

    return "\n".join(lines)
