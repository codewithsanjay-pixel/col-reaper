"""
Core dead-column detection logic for col-reaper.

The analyzer:
  1. Takes the full list of columns from the warehouse schema.
  2. Takes the full list of recent queries from query history.
  3. Parses each query with sqlglot to extract every column reference.
  4. Computes the set difference: schema_columns - referenced_columns = dead_columns.
  5. Returns DeadColumn objects with metadata (last seen date, query count, etc.)

Column matching uses a three-tier approach:
  - Exact match:   DATABASE.SCHEMA.TABLE.COLUMN  (most precise)
  - Table match:   TABLE.COLUMN                  (common in practice)
  - Name match:    COLUMN                         (conservative, flagged lower confidence)
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timezone
from typing import Optional

import sqlglot
import sqlglot.expressions as exp

from col_reaper.connectors.base import ColumnInfo, DeadColumn, QueryRecord


def _normalize(value: str) -> str:
    """Lowercase and strip quotes from an identifier."""
    return value.strip().strip('"').strip("'").strip("`").lower()


def _extract_column_references(query_text: str) -> set[tuple[str, ...]]:
    """
    Parse a SQL query and extract all column references.

    Returns a set of tuples, each of which may be:
      ("column",)
      ("table", "column")
      ("schema", "table", "column")
      ("database", "schema", "table", "column")

    Uses sqlglot for robust multi-dialect SQL parsing.
    Non-parseable queries are silently skipped.
    """
    references: set[tuple[str, ...]] = set()

    try:
        # Try parsing with generic dialect first
        statements = sqlglot.parse(query_text, error_level=sqlglot.ErrorLevel.IGNORE)
    except Exception:
        return references

    for statement in statements:
        if statement is None:
            continue
        try:
            for column in statement.find_all(exp.Column):
                parts = []
                if column.table:
                    parts.append(_normalize(column.table))
                if column.name:
                    parts.append(_normalize(column.name))
                if parts:
                    references.add(tuple(parts))

                # Also capture with schema/db prefix if present
                full_parts = []
                if hasattr(column, "db") and column.db:
                    full_parts.append(_normalize(column.db))
                if hasattr(column, "catalog") and column.catalog:
                    # sqlglot stores database as catalog
                    pass
                if column.table:
                    full_parts.append(_normalize(column.table))
                if column.name:
                    full_parts.append(_normalize(column.name))
                if len(full_parts) > len(parts):
                    references.add(tuple(full_parts))

        except Exception:
            continue

    # Fallback: also extract bare column names from SELECT clause with regex
    # This catches simple "SELECT col1, col2 FROM table" patterns that
    # complex parsers might miss in edge cases.
    try:
        bare_col_pattern = re.compile(
            r"SELECT\s+(.*?)\s+FROM",
            re.IGNORECASE | re.DOTALL,
        )
        match = bare_col_pattern.search(query_text)
        if match:
            select_clause = match.group(1)
            # Remove subqueries
            select_clause = re.sub(r"\(.*?\)", "", select_clause, flags=re.DOTALL)
            for col_expr in select_clause.split(","):
                col_expr = col_expr.strip()
                # Remove aliases (AS something)
                col_expr = re.sub(r"\s+AS\s+\w+", "", col_expr, flags=re.IGNORECASE)
                # Extract the last part of dotted references
                parts = [p.strip() for p in col_expr.split(".") if p.strip()]
                if parts and parts[-1] and re.match(r"^\w+$", parts[-1]):
                    references.add((_normalize(parts[-1]),))
    except Exception:
        pass

    return references


def _column_is_referenced(
    col: ColumnInfo,
    references: set[tuple[str, ...]],
) -> bool:
    """
    Check whether a ColumnInfo matches any reference in the parsed set.

    Matching tiers (most specific to least):
      1. (table, column)      — most common pattern in real queries
      2. (column,)            — matches bare column names
      3. (schema, table, col) — fully qualified without database
    """
    col_norm = _normalize(col.column)
    table_norm = _normalize(col.table)
    schema_norm = _normalize(col.schema)
    db_norm = _normalize(col.database)

    # Tier 1: table.column
    if (table_norm, col_norm) in references:
        return True

    # Tier 2: bare column name
    if (col_norm,) in references:
        return True

    # Tier 3: schema.table.column
    if (schema_norm, table_norm, col_norm) in references:
        return True

    # Tier 4: database.schema.table.column
    if (db_norm, schema_norm, table_norm, col_norm) in references:
        return True

    return False


def find_dead_columns(
    columns: list[ColumnInfo],
    queries: list[QueryRecord],
    since_days: int = 90,
    exclude_columns: Optional[list[str]] = None,
    exclude_tables: Optional[list[str]] = None,
    exclude_schemas: Optional[list[str]] = None,
) -> list[DeadColumn]:
    """
    Identify dead columns given a column list and query history.

    Args:
        columns:         All columns from the warehouse schema.
        queries:         Recent queries from warehouse query history.
        since_days:      The lookback window (used to describe the scan).
        exclude_columns: Column name patterns to skip (e.g. ["_deleted", "legacy_"]).
        exclude_tables:  Table names to skip entirely.
        exclude_schemas: Schema names to skip entirely.

    Returns:
        List of DeadColumn objects, sorted by table then column name.
    """
    exclude_columns = [c.lower() for c in (exclude_columns or [])]
    exclude_tables = [t.lower() for t in (exclude_tables or [])]
    exclude_schemas = [s.lower() for s in (exclude_schemas or [])]

    # Build a map: column full_name → list of query timestamps where it was seen
    # We also track the global reference set for fast lookup
    all_references: set[tuple[str, ...]] = set()
    column_last_seen: dict[str, datetime] = {}
    column_query_count: dict[str, int] = defaultdict(int)

    for query in queries:
        refs = _extract_column_references(query.query_text)
        all_references.update(refs)

        # For last-seen tracking, we need to match per-column per-query
        # We'll do a second pass for dead columns specifically (see below)

    # First pass: find all dead columns (not in any reference set)
    dead: list[DeadColumn] = []

    for col in columns:
        # Apply exclusions
        if _normalize(col.schema) in exclude_schemas:
            continue
        if _normalize(col.table) in exclude_tables:
            continue
        col_name_lower = _normalize(col.column)
        if any(pat in col_name_lower for pat in exclude_columns):
            continue

        if not _column_is_referenced(col, all_references):
            dead.append(DeadColumn(column=col, query_count_in_window=0))

    # Second pass: for dead columns, find their last-seen date by scanning
    # all queries (this is a targeted scan, so it's acceptable)
    if dead:
        dead_set = {(dc.column.table.lower(), dc.column.column.lower()) for dc in dead}

        for query in queries:
            refs = _extract_column_references(query.query_text)
            for ref in refs:
                if len(ref) >= 2:
                    key = (ref[-2], ref[-1])  # (table, column)
                    if key in dead_set:
                        col_key = f"{key[0]}.{key[1]}"
                        existing = column_last_seen.get(col_key)
                        if existing is None or query.executed_at > existing:
                            column_last_seen[col_key] = query.executed_at

        now = datetime.now(tz=timezone.utc)
        for dc in dead:
            key = f"{dc.column.table.lower()}.{dc.column.column.lower()}"
            last = column_last_seen.get(key)
            dc.last_seen = last
            if last is not None:
                delta = now - last
                dc.days_since_last_use = delta.days
            else:
                dc.days_since_last_use = None  # never seen in window

            # Confidence scoring
            # Bare-name matches are lower confidence (column "id" matches everything)
            col_norm = _normalize(dc.column.column)
            if col_norm in {"id", "created_at", "updated_at", "deleted_at", "name"}:
                dc.confidence = "low"
            elif len(col_norm) <= 3:
                dc.confidence = "medium"
            else:
                dc.confidence = "high"

    dead.sort(key=lambda d: (d.column.schema, d.column.table, d.column.column))
    return dead
