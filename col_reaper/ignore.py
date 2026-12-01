"""
.col-reaper-ignore file loader.

Allows teams to permanently exclude specific columns from dead-column reports.
Useful for:
  - Columns under legal hold (must not be dropped)
  - Audit columns required by compliance (even if unused in queries)
  - Known false positives (columns used by non-SQL tools: Kafka, CDC, etc.)
  - Columns used only in annual/quarterly reports (not in 90-day window)

File format (.col-reaper-ignore):
  Lines starting with # are comments.
  Blank lines are ignored.
  Each non-blank line is an ignore pattern:
    - schema.table.column  → exact match (most specific)
    - table.column         → matches that column in any schema
    - column               → matches that column name in any table (use cautiously)
    - schema.*             → matches all columns in all tables in that schema (not yet)
    - table.*              → matches all columns in that table

Example .col-reaper-ignore:
  # Legal hold — do not drop under any circumstances
  PUBLIC.USERS.ssn_encrypted
  PUBLIC.USERS.pci_card_hash

  # Used by Kafka CDC pipeline — not visible in SQL query history
  EVENTS.kafka_offset
  EVENTS.kafka_partition

  # Used by annual finance audit (outside 90-day window)
  FINANCE.REVENUE.legacy_gaap_adjustment

  # Bare name — skip this column everywhere
  _dbt_scd_id
"""

from __future__ import annotations

import re
from pathlib import Path

_IGNORE_FILENAMES = [
    ".col-reaper-ignore",
    "col-reaper-ignore",
    ".colreaper-ignore",
]

_TABLE_WILDCARD_RE = re.compile(r"^(\w+)\.\*$")


def _find_ignore_file(explicit_path: str | None = None) -> Path | None:
    """Find the ignore file to load."""
    if explicit_path:
        p = Path(explicit_path)
        return p if p.exists() else None

    cwd = Path.cwd()
    for name in _IGNORE_FILENAMES:
        p = cwd / name
        if p.exists():
            return p

    home = Path.home()
    for name in _IGNORE_FILENAMES:
        p = home / name
        if p.exists():
            return p

    return None


def load_ignore_file(explicit_path: str | None = None) -> set[str]:
    """
    Load a .col-reaper-ignore file and return a set of lowercased ignore keys.

    Keys can be:
      "schema.table.column"  — exact match
      "table.column"         — table-qualified match
      "column"               — bare name match
      "table.*"              — all columns in table (expanded at match time — stored as "table.*")

    Returns an empty set if no ignore file is found.
    """
    ignore_path = _find_ignore_file(explicit_path)
    if ignore_path is None:
        return set()

    entries: set[str] = set()
    with open(ignore_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            entries.add(line.lower())

    return entries


def matches_ignore(
    schema: str,
    table: str,
    column: str,
    ignore_entries: set[str],
) -> bool:
    """
    Return True if this column matches any entry in the ignore set.

    Matching rules (all case-insensitive):
      1. schema.table.column  — exact three-part match
      2. table.column         — two-part match (any schema)
      3. column               — bare name match (any table)
      4. table.*              — wildcard: all columns in table
    """
    if not ignore_entries:
        return False

    s = schema.lower()
    t = table.lower()
    c = column.lower()

    return (
        f"{s}.{t}.{c}" in ignore_entries
        or f"{t}.{c}" in ignore_entries
        or c in ignore_entries
        or f"{t}.*" in ignore_entries
    )
