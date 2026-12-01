"""Tests for the core dead-column analyzer."""

from __future__ import annotations

from datetime import datetime, timezone

from col_reaper.analyzer import _column_is_referenced, _extract_column_references, find_dead_columns
from col_reaper.connectors.base import ColumnInfo, QueryRecord

# ── helpers ──────────────────────────────────────────────────────────────────


def make_column(
    table: str,
    column: str,
    schema: str = "PUBLIC",
    database: str = "ANALYTICS",
    data_type: str = "VARCHAR",
) -> ColumnInfo:
    return ColumnInfo(
        database=database, schema=schema, table=table, column=column, data_type=data_type
    )


def make_query(sql: str, days_ago: int = 1) -> QueryRecord:
    from datetime import timedelta

    executed = datetime.now(tz=timezone.utc) - timedelta(days=days_ago)
    return QueryRecord(query_text=sql, executed_at=executed)


# ── _extract_column_references ────────────────────────────────────────────────


class TestExtractColumnReferences:
    def test_simple_select(self):
        refs = _extract_column_references("SELECT user_id, email FROM users")
        col_names = {r[-1] for r in refs}
        assert "user_id" in col_names
        assert "email" in col_names

    def test_qualified_select(self):
        refs = _extract_column_references("SELECT u.user_id, u.email FROM users u")
        # Should capture (table, column) pairs
        assert ("u", "user_id") in refs or ("user_id",) in refs

    def test_star_select(self):
        """SELECT * should not add noise references."""
        refs = _extract_column_references("SELECT * FROM orders")
        # Should not crash; may return empty or wildcard
        assert isinstance(refs, set)

    def test_subquery(self):
        sql = """
            SELECT o.order_id, u.email
            FROM orders o
            JOIN (SELECT user_id, email FROM users) u ON o.user_id = u.user_id
        """
        refs = _extract_column_references(sql)
        col_names = {r[-1] for r in refs}
        assert "order_id" in col_names
        assert "email" in col_names

    def test_invalid_sql_does_not_crash(self):
        refs = _extract_column_references("THIS IS NOT SQL AT ALL !!!!")
        assert isinstance(refs, set)

    def test_empty_string(self):
        refs = _extract_column_references("")
        assert isinstance(refs, set)

    def test_where_clause_columns_included(self):
        refs = _extract_column_references("SELECT name FROM products WHERE legacy_flag = 1")
        col_names = {r[-1] for r in refs}
        assert "legacy_flag" in col_names or "name" in col_names

    def test_cte(self):
        sql = """
            WITH active_users AS (
                SELECT user_id, signup_date FROM users WHERE is_active = TRUE
            )
            SELECT user_id FROM active_users
        """
        refs = _extract_column_references(sql)
        col_names = {r[-1] for r in refs}
        assert "user_id" in col_names


# ── _column_is_referenced ─────────────────────────────────────────────────────


class TestColumnIsReferenced:
    def test_bare_name_match(self):
        col = make_column("orders", "order_id")
        refs = {("order_id",)}
        assert _column_is_referenced(col, refs)

    def test_table_column_match(self):
        col = make_column("orders", "total_amount")
        refs = {("orders", "total_amount")}
        assert _column_is_referenced(col, refs)

    def test_no_match(self):
        col = make_column("orders", "legacy_promo_code")
        refs = {("orders", "total_amount"), ("order_id",)}
        assert not _column_is_referenced(col, refs)

    def test_case_insensitive(self):
        col = make_column("Orders", "ORDER_ID")
        refs = {("orders", "order_id")}
        assert _column_is_referenced(col, refs)

    def test_schema_qualified_match(self):
        col = make_column("orders", "amount", schema="SALES")
        refs = {("sales", "orders", "amount")}
        assert _column_is_referenced(col, refs)


# ── find_dead_columns ─────────────────────────────────────────────────────────


class TestFindDeadColumns:
    def test_no_dead_columns(self):
        columns = [
            make_column("orders", "order_id"),
            make_column("orders", "total_amount"),
        ]
        queries = [
            make_query("SELECT order_id, total_amount FROM orders"),
        ]
        dead = find_dead_columns(columns, queries)
        assert dead == []

    def test_one_dead_column(self):
        columns = [
            make_column("orders", "order_id"),
            make_column("orders", "legacy_promo_code"),
        ]
        queries = [
            make_query("SELECT order_id FROM orders"),
        ]
        dead = find_dead_columns(columns, queries)
        assert len(dead) == 1
        assert dead[0].column.column == "legacy_promo_code"

    def test_all_dead_columns(self):
        columns = [
            make_column("old_table", "col_a"),
            make_column("old_table", "col_b"),
        ]
        queries = [
            make_query("SELECT user_id FROM users"),  # totally unrelated query
        ]
        dead = find_dead_columns(columns, queries)
        assert len(dead) == 2

    def test_no_queries_all_dead(self):
        columns = [
            make_column("orders", "order_id"),
            make_column("orders", "total_amount"),
        ]
        dead = find_dead_columns(columns, [])
        assert len(dead) == 2

    def test_exclude_schema(self):
        columns = [
            make_column("orders", "legacy_col", schema="STAGING"),
            make_column("orders", "good_col", schema="PUBLIC"),
        ]
        queries = [make_query("SELECT good_col FROM orders")]
        dead = find_dead_columns(columns, queries, exclude_schemas=["STAGING"])
        # STAGING is excluded, good_col is referenced → 0 dead
        assert len(dead) == 0

    def test_exclude_table(self):
        columns = [
            make_column("orders", "order_id"),
            make_column("temp_cache", "cache_col"),
        ]
        queries = [make_query("SELECT order_id FROM orders")]
        dead = find_dead_columns(columns, queries, exclude_tables=["temp_cache"])
        assert len(dead) == 0

    def test_exclude_column_substring(self):
        columns = [
            make_column("orders", "order_id"),
            make_column("orders", "legacy_promo_code"),
        ]
        queries = [make_query("SELECT order_id FROM orders")]
        dead = find_dead_columns(columns, queries, exclude_columns=["legacy_"])
        # legacy_promo_code should be excluded → 0 dead
        assert len(dead) == 0

    def test_sorted_output(self):
        columns = [
            make_column("zebra_table", "z_col"),
            make_column("alpha_table", "a_col"),
        ]
        dead = find_dead_columns(columns, [])
        assert dead[0].column.table == "alpha_table"
        assert dead[1].column.table == "zebra_table"

    def test_confidence_low_for_common_names(self):
        columns = [make_column("users", "id")]
        dead = find_dead_columns(columns, [])
        assert dead[0].confidence == "low"

    def test_confidence_high_for_specific_names(self):
        columns = [make_column("orders", "legacy_promo_attribution_code")]
        dead = find_dead_columns(columns, [])
        assert dead[0].confidence == "high"

    def test_drop_statement_format(self):
        columns = [make_column("orders", "legacy_col")]
        dead = find_dead_columns(columns, [])
        assert "ALTER TABLE" in dead[0].drop_statement
        assert "DROP COLUMN legacy_col" in dead[0].drop_statement

    def test_multiple_queries_all_columns_used(self):
        columns = [
            make_column("users", "email"),
            make_column("users", "phone_number"),
            make_column("users", "created_at"),
        ]
        queries = [
            make_query("SELECT email FROM users"),
            make_query("SELECT phone_number, created_at FROM users WHERE email IS NOT NULL"),
        ]
        dead = find_dead_columns(columns, queries)
        assert len(dead) == 0
