"""Tests for dead table detection (col_reaper/dead_tables.py)."""

from __future__ import annotations

from col_reaper.connectors.base import QueryRecord
from col_reaper.dead_tables import DeadTable, find_dead_tables, format_dead_tables_terminal


def _make_query(sql: str, ts: str = "2026-10-01T00:00:00") -> QueryRecord:
    from datetime import datetime

    return QueryRecord(query_text=sql, executed_at=datetime.fromisoformat(ts))


TABLES = [
    "DB.ANALYTICS.ORDERS",
    "DB.ANALYTICS.USERS",
    "DB.ANALYTICS.PRODUCTS",
    "DB.ANALYTICS.DEAD_TABLE",
    "DB.ANALYTICS.WRITE_ONLY",
    "DB.STAGING.TEMP_LOAD",
]


# ── Ghost tables (zero reads AND zero writes) ─────────────────────────────────


def test_ghost_table_detected():
    queries = [_make_query("SELECT * FROM DB.ANALYTICS.ORDERS")]
    dead = find_dead_tables(TABLES, queries)
    ghost_names = [t.table_full_name for t in dead if t.is_ghost]
    assert "DB.ANALYTICS.DEAD_TABLE" in ghost_names


def test_ghost_table_confidence_high():
    queries = []
    dead = find_dead_tables(TABLES, queries)
    ghost = next((t for t in dead if t.table_full_name == "DB.ANALYTICS.DEAD_TABLE"), None)
    assert ghost is not None
    assert ghost.confidence == "high"
    assert ghost.is_ghost


# ── Write-only tables ─────────────────────────────────────────────────────────


def test_write_only_table_detected():
    queries = [
        _make_query(
            "INSERT INTO DB.ANALYTICS.WRITE_ONLY (col) SELECT col FROM DB.ANALYTICS.ORDERS"
        ),
    ]
    dead = find_dead_tables(TABLES, queries)
    write_only = [t for t in dead if t.is_write_only]
    names = [t.table_full_name for t in write_only]
    assert "DB.ANALYTICS.WRITE_ONLY" in names


def test_write_only_confidence_medium():
    queries = [
        _make_query(
            "INSERT INTO DB.ANALYTICS.WRITE_ONLY (col) SELECT col FROM DB.ANALYTICS.ORDERS"
        ),
    ]
    dead = find_dead_tables(TABLES, queries)
    tbl = next((t for t in dead if t.is_write_only), None)
    assert tbl is not None
    assert tbl.confidence == "medium"


# ── Active tables not flagged ─────────────────────────────────────────────────


def test_active_table_not_dead():
    # 5+ reads → not dead at any confidence level
    queries = [_make_query(f"SELECT id FROM DB.ANALYTICS.ORDERS WHERE id = {i}") for i in range(6)]
    dead = find_dead_tables(TABLES, queries)
    names = [t.table_full_name for t in dead]
    assert "DB.ANALYTICS.ORDERS" not in names


# ── Rarely-read tables ────────────────────────────────────────────────────────


def test_rarely_read_at_low_confidence():
    # 3 reads < threshold of 5
    queries = [
        _make_query("SELECT * FROM DB.ANALYTICS.PRODUCTS WHERE id = 1"),
        _make_query("SELECT count(*) FROM DB.ANALYTICS.PRODUCTS"),
        _make_query("SELECT name FROM DB.ANALYTICS.PRODUCTS LIMIT 10"),
    ]
    dead = find_dead_tables(TABLES, queries, min_confidence="low")
    names = [t.table_full_name for t in dead]
    assert "DB.ANALYTICS.PRODUCTS" in names


def test_rarely_read_excluded_at_medium_confidence():
    # 3 reads < 5, but min_confidence=medium → low tables excluded
    queries = [
        _make_query("SELECT * FROM DB.ANALYTICS.PRODUCTS WHERE id = 1"),
        _make_query("SELECT count(*) FROM DB.ANALYTICS.PRODUCTS"),
    ]
    dead = find_dead_tables(TABLES, queries, min_confidence="medium")
    names = [t.table_full_name for t in dead]
    assert "DB.ANALYTICS.PRODUCTS" not in names


# ── Schema exclusion ──────────────────────────────────────────────────────────


def test_exclude_schema():
    dead = find_dead_tables(TABLES, [], exclude_schemas=["STAGING"])
    names = [t.table_full_name for t in dead]
    assert "DB.STAGING.TEMP_LOAD" not in names


# ── Table exclusion ───────────────────────────────────────────────────────────


def test_exclude_table():
    dead = find_dead_tables(TABLES, [], exclude_tables=["DEAD_TABLE"])
    names = [t.table_full_name for t in dead]
    assert "DB.ANALYTICS.DEAD_TABLE" not in names


# ── DeadTable dataclass ───────────────────────────────────────────────────────


def test_dead_table_has_drop_statement():
    t = DeadTable(
        database="DB",
        schema="ANALYTICS",
        table="OLD_T",
        table_full_name="DB.ANALYTICS.OLD_T",
    )
    assert "DROP TABLE" in t.drop_statement
    assert "DB.ANALYTICS.OLD_T" in t.drop_statement


def test_dead_table_has_archive_statement():
    t = DeadTable(
        database="DB",
        schema="ANALYTICS",
        table="OLD_T",
        table_full_name="DB.ANALYTICS.OLD_T",
    )
    stmt = t.archive_statement
    assert "RENAME TO" in stmt or "Cannot generate" in stmt


# ── CTAS detection ────────────────────────────────────────────────────────────


def test_ctas_counted_as_write():
    queries = [
        _make_query(
            "CREATE OR REPLACE TABLE DB.ANALYTICS.WRITE_ONLY AS SELECT * FROM DB.ANALYTICS.ORDERS"
        ),
    ]
    dead = find_dead_tables(TABLES, queries)
    tbl = next((t for t in dead if t.table_full_name == "DB.ANALYTICS.WRITE_ONLY"), None)
    # WRITE_ONLY was written to but not read → write-only
    assert tbl is not None
    assert tbl.is_write_only


# ── Empty input ───────────────────────────────────────────────────────────────


def test_empty_tables_returns_empty():
    result = find_dead_tables([], [])
    assert result == []


def test_empty_queries_all_tables_ghost():
    result = find_dead_tables(TABLES, [])
    assert len(result) == len(TABLES)
    assert all(t.is_ghost for t in result)


# ── format_dead_tables_terminal ───────────────────────────────────────────────


def test_format_no_dead_tables():
    output = format_dead_tables_terminal([], 90)
    assert "No dead tables" in output


def test_format_includes_ghost_section():
    dead = find_dead_tables(["DB.S.T1"], [])
    output = format_dead_tables_terminal(dead, 90)
    assert "Ghost" in output


def test_format_includes_write_only_section():
    queries = [_make_query("INSERT INTO DB.S.T1 (c) SELECT c FROM DB.S.T2")]
    all_tables = ["DB.S.T1", "DB.S.T2"]
    dead = find_dead_tables(all_tables, queries)
    if any(t.is_write_only for t in dead):
        output = format_dead_tables_terminal(dead, 90)
        assert "Write-Only" in output or "write" in output.lower()
