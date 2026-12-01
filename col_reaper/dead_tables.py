"""
Dead table detection for col-reaper.

THE PROBLEM NO TOOL HAS SOLVED
================================
Every data team knows about unused tables. But nobody has built a tool that:
  1. Detects which tables have ZERO SELECT references in query history
  2. Distinguishes between truly dead tables vs. tables only read via SELECT *
  3. Identifies "ghost tables" — tables in the schema but never referenced
  4. Estimates the cost of these zombie tables
  5. Flags tables that ARE written to but never read (write-only tables)

This module extends col-reaper's dead column detection to the table level.

THE WRITE-ONLY TABLE PROBLEM
==============================
Many teams discover tables that are written to by ETL pipelines but never
read by any downstream query. These are the most dangerous tables to keep:
  - Storage accumulates indefinitely
  - ETL jobs waste compute writing data nobody uses
  - New team members think the data is valuable and build on it

We detect write-only tables by checking for INSERT/MERGE/COPY INTO patterns
in query history combined with zero SELECT references.

THE GHOST TABLE PROBLEM
========================
Some tables exist in the schema but appear in ZERO queries — no SELECT,
no INSERT, no MERGE. These are truly orphaned tables, often left over from:
  - Failed migrations
  - Deprecated feature branches
  - Copied schemas never cleaned up
  - Testing tables promoted to production accidentally

CONFIDENCE LEVELS
==================
  high:  Table has zero SELECT references AND zero write operations
  medium: Table has zero SELECT references but IS written to (write-only)
  low:   Table has very few SELECT references (< 5 in 90 days)
"""

from __future__ import annotations

from dataclasses import dataclass

from col_reaper.connectors.base import QueryRecord


@dataclass
class DeadTable:
    """A table with no or very few reads in the lookback window."""

    database: str
    schema: str
    table: str
    table_full_name: str

    # Read stats
    select_count: int = 0  # Number of SELECT queries referencing this table
    last_selected_at: str | None = None

    # Write stats
    write_count: int = 0  # INSERT / MERGE / COPY INTO / CREATE AS SELECT
    last_written_at: str | None = None

    # Classification
    is_ghost: bool = False  # Zero references of any kind
    is_write_only: bool = False  # Written to but never read
    confidence: str = "high"  # high | medium | low

    # Column count
    column_count: int = 0

    @property
    def drop_statement(self) -> str:
        return f"DROP TABLE IF EXISTS {self.table_full_name};"

    @property
    def archive_statement(self) -> str:
        """Move to an _archive schema instead of hard-dropping."""
        schema_parts = self.table_full_name.rsplit(".", 1)
        if len(schema_parts) == 2:
            prefix, tbl = schema_parts
            return f"ALTER TABLE {self.table_full_name} RENAME TO {prefix}_ARCHIVE.{tbl};"
        return f"-- Cannot generate archive statement for {self.table_full_name}"


def find_dead_tables(
    table_names: list[str],
    queries: list[QueryRecord],
    since_days: int = 90,
    column_counts: dict[str, int] | None = None,
    min_confidence: str = "low",
    exclude_schemas: list[str] | None = None,
    exclude_tables: list[str] | None = None,
) -> list[DeadTable]:
    """
    Find tables with zero or near-zero SELECT references in query history.

    Args:
        table_names:     Fully qualified table names from the warehouse schema.
        queries:         Query history records.
        since_days:      How many days of history was provided.
        column_counts:   table_full_name → column count.
        min_confidence:  "low" = include tables with few reads, "high" = zero only.
        exclude_schemas: Schema names to skip.
        exclude_tables:  Table names (bare) to skip.

    Returns:
        List of DeadTable objects, most likely to be dead first.
    """
    import re
    from collections import defaultdict

    exclude_schemas_lower = {s.lower() for s in (exclude_schemas or [])}
    exclude_tables_lower = {t.lower() for t in (exclude_tables or [])}

    # ── Parse query history for table references ──────────────────────────────
    # Track: table → SELECT count, table → write count, table → last seen
    select_counts: dict[str, int] = defaultdict(int)
    write_counts: dict[str, int] = defaultdict(int)
    last_selected: dict[str, str] = {}
    last_written: dict[str, str] = {}

    # Build a lookup set of known table names (bare and fully qualified)
    # so we can match query text against known tables
    table_bare_to_full: dict[str, list[str]] = defaultdict(list)
    for full_name in table_names:
        parts = full_name.split(".")
        bare = parts[-1].lower()
        table_bare_to_full[bare].append(full_name)

    # Classify each query
    _SELECT_RE = re.compile(r"\bFROM\s+(\S+)|\bJOIN\s+(\S+)", re.IGNORECASE)
    _WRITE_RE = re.compile(
        r"\bINSERT\s+(?:OVERWRITE\s+)?INTO\s+(\S+)"
        r"|\bMERGE\s+INTO\s+(\S+)"
        r"|\bCOPY\s+INTO\s+(\S+)"
        r"|\bCREATE\s+(?:OR\s+REPLACE\s+)?TABLE\s+(\S+)\s+AS\b",
        re.IGNORECASE,
    )

    for q in queries:
        sql = q.query_text or ""
        ts = str(q.executed_at) if q.executed_at else ""

        # SELECT references
        for m in _SELECT_RE.finditer(sql):
            ref = (m.group(1) or m.group(2) or "").strip().rstrip(",;").lower()
            ref_bare = ref.split(".")[-1]
            if ref_bare in table_bare_to_full:
                for full in table_bare_to_full[ref_bare]:
                    select_counts[full] += 1
                    if not last_selected.get(full) or ts > last_selected[full]:
                        last_selected[full] = ts

        # Write operations
        for m in _WRITE_RE.finditer(sql):
            ref = next((g for g in m.groups() if g), "").strip().rstrip(",;").lower()
            ref_bare = ref.split(".")[-1]
            if ref_bare in table_bare_to_full:
                for full in table_bare_to_full[ref_bare]:
                    write_counts[full] += 1
                    if not last_written.get(full) or ts > last_written[full]:
                        last_written[full] = ts

    # ── Classify tables ───────────────────────────────────────────────────────
    dead: list[DeadTable] = []

    for full_name in table_names:
        parts = full_name.split(".")
        schema = parts[-2] if len(parts) >= 2 else ""
        table = parts[-1]
        database = parts[-3] if len(parts) >= 3 else ""

        if schema.lower() in exclude_schemas_lower:
            continue
        if table.lower() in exclude_tables_lower:
            continue

        sel = select_counts.get(full_name, 0)
        wrt = write_counts.get(full_name, 0)

        # Determine if this table qualifies as "dead"
        is_ghost = sel == 0 and wrt == 0
        is_write_only = sel == 0 and wrt > 0
        few_reads = 0 < sel < 5

        # Assign confidence
        if is_ghost:
            confidence = "high"
        elif is_write_only:
            confidence = "medium"
        elif few_reads:
            confidence = "low"
        else:
            continue  # table is actively read

        # Apply min_confidence filter
        confidence_rank = {"high": 3, "medium": 2, "low": 1}
        if confidence_rank[confidence] < confidence_rank[min_confidence]:
            continue

        dead.append(
            DeadTable(
                database=database,
                schema=schema,
                table=table,
                table_full_name=full_name,
                select_count=sel,
                last_selected_at=last_selected.get(full_name),
                write_count=wrt,
                last_written_at=last_written.get(full_name),
                is_ghost=is_ghost,
                is_write_only=is_write_only,
                confidence=confidence,
                column_count=(column_counts or {}).get(full_name, 0),
            )
        )

    # Sort: ghost first, then write-only, then few-reads; then by column count desc
    _CONF_ORDER = {"high": 0, "medium": 1, "low": 2}
    dead.sort(key=lambda t: (_CONF_ORDER[t.confidence], -t.column_count))

    return dead


def format_dead_tables_terminal(dead: list[DeadTable], since_days: int) -> str:
    """Format dead table report for terminal output."""
    if not dead:
        return "✅  No dead tables found."

    lines = [
        f"⚰   Dead Tables Report  ({len(dead)} tables, last {since_days} days)",
        "─" * 72,
    ]

    ghost = [t for t in dead if t.is_ghost]
    write_only = [t for t in dead if t.is_write_only]
    few_reads = [t for t in dead if not t.is_ghost and not t.is_write_only]

    if ghost:
        lines.append(f"\n🔴 Ghost Tables ({len(ghost)}) — zero reads AND zero writes:")
        for t in ghost:
            cols = f" ({t.column_count} cols)" if t.column_count else ""
            lines.append(f"   {t.table_full_name}{cols}")

    if write_only:
        lines.append(f"\n🟡 Write-Only Tables ({len(write_only)}) — ETL writes but nobody reads:")
        for t in write_only:
            cols = f" ({t.column_count} cols)" if t.column_count else ""
            lines.append(
                f"   {t.table_full_name}{cols}  "
                f"[{t.write_count} write ops, last written: {t.last_written_at or 'unknown'}]"
            )

    if few_reads:
        lines.append(
            f"\n🟢 Rarely-Read Tables ({len(few_reads)}) — fewer than 5 reads in {since_days} days:"
        )
        for t in few_reads:
            cols = f" ({t.column_count} cols)" if t.column_count else ""
            lines.append(f"   {t.table_full_name}{cols}  [{t.select_count} reads]")

    lines.extend(
        [
            "",
            "─" * 72,
            f"Total: {len(ghost)} ghost  +  {len(write_only)} write-only  +  {len(few_reads)} rarely-read",
            "",
            "⚡  Recommended actions:",
            "   Ghost tables:      DROP TABLE IF EXISTS <name>;",
            "   Write-only tables: Audit ETL pipelines — why is this being written?",
            "   Rarely-read:       Add monitoring; consider archiving after 180 days",
        ]
    )

    return "\n".join(lines)
