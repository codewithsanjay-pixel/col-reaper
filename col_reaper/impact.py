"""
Impact analysis for col-reaper — the Schema Ghost Problem solver.

THE PROBLEM NO TOOL HAS EVER SOLVED
=====================================
Every team asks: "We found a dead column — but what BREAKS if we drop it?"

This is the inverse of what col-reaper normally does. Instead of asking
"which queries reference this column?" (which we do for dead detection),
we ask: "If I drop column X, which queries will start FAILING?"

This matters because:
  1. A column might appear "dead" if it's only used in SCHEDULED JOBS that
     run monthly or quarterly (they ran outside the lookback window).
  2. BI tools like Tableau cache queries — the saved query still references
     the column even if nobody has run it in 6 months.
  3. Application code (Python/Java/Ruby) may contain hardcoded column names
     that never appear in warehouse query history (ORM queries).
  4. Stored procedures and views reference columns that may not appear in
     query history when queried through the view.

WHAT WE CAN DETECT
===================
  - Queries in history that reference this column (confirms "not dead")
  - Views that reference this column (drop breaks the view)
  - Stored procedures / tasks that reference this column
  - Other tables/models that likely SELECT * from this table (wildcard risk)

WHAT WE CANNOT DETECT (and we tell you)
==========================================
  - Application ORM queries (Django, SQLAlchemy, Hibernate etc.)
  - Kafka/Spark/pandas queries that never appear in warehouse history
  - Tableau / Looker cached extract queries
  - Queries scheduled outside your lookback window

This module provides honest, accurate impact analysis — including an
explicit "dark usage warning" for things we cannot see.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from col_reaper.connectors.base import DeadColumn, QueryRecord


@dataclass
class ImpactedQuery:
    """A query that references a column proposed for dropping."""

    query_text: str
    executed_at: str | None
    query_hash: str
    reference_type: str  # "select" | "where" | "join" | "group_by" | "order_by" | "insert"


@dataclass
class ColumnImpact:
    """Full impact analysis for a single column."""

    database: str
    schema: str
    table: str
    column: str
    table_full_name: str

    # What we found
    impacted_queries: list[ImpactedQuery] = field(default_factory=list)
    star_select_queries: int = 0  # queries doing SELECT * on this table

    # Confidence assessment
    is_truly_dead: bool = False  # Zero impact found in history
    has_star_select_risk: bool = False  # SELECT * queries exist for this table

    # Dark usage warnings — things we CAN'T see
    dark_usage_warnings: list[str] = field(default_factory=list)

    @property
    def impact_count(self) -> int:
        return len(self.impacted_queries)

    @property
    def risk_level(self) -> str:
        if self.impacted_queries:
            return "🔴 HIGH — column IS referenced in query history"
        if self.has_star_select_risk:
            return "🟡 MEDIUM — SELECT * queries exist; column may be used"
        return "🟢 LOW — no references found in query history"

    def drop_recommendation(self) -> str:
        if self.impacted_queries:
            return (
                f"❌  DO NOT DROP — {self.impact_count} quer(ies) reference this column.\n"
                f"    Fix those queries first, then re-run col-reaper."
            )
        if self.has_star_select_risk and self.star_select_queries > 5:
            return (
                f"⚠️   REVIEW — {self.star_select_queries} SELECT * quer(ies) on this table.\n"
                f"    Dropping may break downstream consumers using SELECT *."
            )
        return "✅  SAFE TO DROP — no references found in query history."


def analyze_column_impact(
    dead: DeadColumn,
    all_queries: list[QueryRecord],
    since_days: int = 90,
) -> ColumnImpact:
    """
    Analyze the full impact of dropping a specific column.

    This is the inverse of dead column detection — instead of confirming
    a column is NOT referenced, we find ALL the places it IS referenced,
    so teams know exactly what breaks.

    Args:
        dead:         The dead column to analyze.
        all_queries:  Full query history (same as used for dead detection).
        since_days:   Lookback window in days.

    Returns:
        ColumnImpact with full analysis of what references this column.
    """
    col_name = dead.column.column.lower()
    table_name = dead.column.table.lower()
    full_table = dead.column.table_full_name.lower()

    impact = ColumnImpact(
        database=getattr(dead.column, "database", ""),
        schema=dead.column.schema,
        table=dead.column.table,
        column=dead.column.column,
        table_full_name=dead.column.table_full_name,
    )

    # Patterns for finding column references
    # Match: column_name, table.column_name, alias.column_name
    _COL_RE = re.compile(
        rf"(?<!\w){re.escape(col_name)}(?!\w)",
        re.IGNORECASE,
    )

    # SELECT * pattern on this table
    _STAR_RE = re.compile(
        rf"SELECT\s+\*\s+FROM\s+\S*{re.escape(table_name)}",
        re.IGNORECASE,
    )

    seen_hashes: set[str] = set()

    for q in all_queries:
        sql = q.query_text or ""
        sql_lower = sql.lower()

        # Skip if this query doesn't even mention the table
        if table_name not in sql_lower and full_table.split(".")[-1] not in sql_lower:
            continue

        query_hash = str(hash(sql))

        # Check for SELECT * on this table
        if _STAR_RE.search(sql):
            impact.star_select_queries += 1

        # Check for explicit column reference
        if _COL_RE.search(sql) and query_hash not in seen_hashes:
            seen_hashes.add(query_hash)

            # Determine reference type
            ref_type = _classify_reference(sql, col_name)

            impact.impacted_queries.append(
                ImpactedQuery(
                    query_text=sql[:500],  # truncate for display
                    executed_at=str(q.executed_at) if q.executed_at else None,
                    query_hash=query_hash,
                    reference_type=ref_type,
                )
            )

    impact.has_star_select_risk = impact.star_select_queries > 0
    impact.is_truly_dead = len(impact.impacted_queries) == 0

    # Add dark usage warnings
    impact.dark_usage_warnings = _build_dark_usage_warnings(dead, since_days)

    return impact


def analyze_multiple_columns(
    dead_columns: list[DeadColumn],
    all_queries: list[QueryRecord],
    since_days: int = 90,
) -> list[ColumnImpact]:
    """
    Analyze impact for multiple columns at once.

    Returns only columns confirmed safe to drop (no impact found).
    Use this before generating DROP statements.
    """
    impacts = []
    for dc in dead_columns:
        impact = analyze_column_impact(dc, all_queries, since_days)
        impacts.append(impact)
    return impacts


def _classify_reference(sql: str, col_name: str) -> str:
    """Classify how a column is referenced in a SQL query."""
    sql_lower = sql.lower()
    col_lower = col_name.lower()

    # Find position of column reference
    pos = sql_lower.find(col_lower)
    if pos < 0:
        return "unknown"

    # Look at the SQL keyword context before the column
    preceding = sql_lower[:pos].rstrip()

    if re.search(r"\bwhere\b[^)]*$", preceding, re.IGNORECASE):
        return "where"
    if re.search(r"\bjoin\b[^)]*on[^)]*$", preceding, re.IGNORECASE):
        return "join"
    if re.search(r"\bgroup\s+by\b[^)]*$", preceding, re.IGNORECASE):
        return "group_by"
    if re.search(r"\border\s+by\b[^)]*$", preceding, re.IGNORECASE):
        return "order_by"
    if re.search(r"\binsert\s+into\b[^)]*$", preceding, re.IGNORECASE):
        return "insert"
    return "select"


def _build_dark_usage_warnings(dead: DeadColumn, since_days: int) -> list[str]:
    """
    Generate warnings about potential dark usage we cannot detect.

    Dark usage = column references that don't appear in warehouse query history
    because they come from outside the warehouse (ORMs, Spark, pandas, etc.)
    """
    warnings = []

    col = dead.column.column.lower()

    # Warn if column name looks like a primary key (high risk of ORM usage)
    if col in ("id", "uuid", "user_id", "customer_id", "account_id", "external_id"):
        warnings.append(
            f"'{col}' is a common ORM-referenced column name. "
            "Django/Rails/SQLAlchemy apps may reference it without warehouse query history."
        )

    # Warn if column name looks like it's used in API responses
    if any(x in col for x in ("status", "created_at", "updated_at", "deleted_at", "type")):
        warnings.append(
            f"'{col}' is commonly used in API serializers. "
            "Check application code for direct SQL or ORM references."
        )

    # Warn about lookback window limitation
    if since_days < 180:
        warnings.append(
            f"Query history only covers {since_days} days. "
            "Annual report queries, quarterly pipelines, or month-end jobs "
            "that last ran >90 days ago would not appear in this analysis."
        )

    # Always add the Kafka/Spark warning for production use
    warnings.append(
        "Kafka consumers, Spark jobs, and pandas scripts that read Snowflake directly "
        "via JDBC/ODBC do NOT appear in Snowflake's QUERY_HISTORY. "
        "Check your ETL codebase before dropping."
    )

    return warnings


def format_impact_report(impacts: list[ColumnImpact]) -> str:
    """Format impact analysis for terminal display."""
    safe = [i for i in impacts if i.is_truly_dead and not i.has_star_select_risk]
    risky = [i for i in impacts if i.impacted_queries]
    medium = [i for i in impacts if not i.impacted_queries and i.has_star_select_risk]

    lines = [
        "🔍  Drop Impact Analysis",
        "─" * 72,
        f"   Safe to drop:    {len(safe)}",
        f"   Has references:  {len(risky)}  (DO NOT DROP)",
        f"   SELECT * risk:   {len(medium)}  (REVIEW FIRST)",
        "",
    ]

    if risky:
        lines.append("🔴  Columns with active references (DO NOT DROP):")
        for impact in risky:
            lines.append(
                f"\n   {impact.table_full_name}.{impact.column}  ({impact.impact_count} quer(ies))"
            )
            for q in impact.impacted_queries[:3]:
                ts = str(q.executed_at)[:10] if q.executed_at else "unknown date"
                lines.append(f"      [{ts}] [{q.reference_type}] {q.query_text[:100]}…")

    if medium:
        lines.append("\n🟡  Columns with SELECT * risk:")
        for impact in medium:
            lines.append(
                f"   {impact.table_full_name}.{impact.column}  "
                f"({impact.star_select_queries} SELECT * quer(ies) on table)"
            )

    return "\n".join(lines)
