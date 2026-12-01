"""Tests for the output reporter."""

from __future__ import annotations

import io
import json
from datetime import datetime, timezone

from col_reaper.connectors.base import ColumnInfo, DeadColumn
from col_reaper.reporter import render, print_json, print_markdown, print_sql


def _make_dead(table: str, column: str, schema: str = "PUBLIC") -> DeadColumn:
    col = ColumnInfo(
        database="ANALYTICS",
        schema=schema,
        table=table,
        column=column,
        data_type="VARCHAR",
    )
    return DeadColumn(
        column=col,
        last_seen=datetime(2026, 9, 1, tzinfo=timezone.utc),
        days_since_last_use=90,
        query_count_in_window=0,
        confidence="high",
    )


class TestJsonReporter:

    def test_structure(self):
        dead = [_make_dead("orders", "legacy_code")]
        out = io.StringIO()
        print_json(dead, since_days=90, warehouse="snowflake", out=out)
        result = json.loads(out.getvalue())

        assert result["meta"]["warehouse"] == "snowflake"
        assert result["meta"]["lookback_days"] == 90
        assert result["meta"]["dead_column_count"] == 1
        assert result["dead_columns"][0]["column"] == "legacy_code"
        assert result["dead_columns"][0]["table"] == "orders"
        assert "drop_statement" in result["dead_columns"][0]

    def test_empty_results(self):
        out = io.StringIO()
        print_json([], since_days=90, warehouse="snowflake", out=out)
        result = json.loads(out.getvalue())
        assert result["meta"]["dead_column_count"] == 0
        assert result["dead_columns"] == []

    def test_drop_statement_in_json(self):
        dead = [_make_dead("orders", "old_col")]
        out = io.StringIO()
        print_json(dead, since_days=90, warehouse="snowflake", out=out)
        result = json.loads(out.getvalue())
        assert "ALTER TABLE" in result["dead_columns"][0]["drop_statement"]


class TestMarkdownReporter:

    def test_contains_table_header(self):
        dead = [_make_dead("orders", "legacy_code")]
        out = io.StringIO()
        print_markdown(dead, since_days=90, warehouse="bigquery", out=out)
        content = out.getvalue()
        assert "| Schema |" in content
        assert "legacy_code" in content

    def test_contains_sql_block(self):
        dead = [_make_dead("orders", "old_col")]
        out = io.StringIO()
        print_markdown(dead, since_days=90, warehouse="bigquery", out=out)
        content = out.getvalue()
        assert "```sql" in content
        assert "DROP COLUMN" in content

    def test_empty_results_message(self):
        out = io.StringIO()
        print_markdown([], since_days=90, warehouse="bigquery", out=out)
        content = out.getvalue()
        assert "No dead columns" in content


class TestSqlReporter:

    def test_contains_alter_table(self):
        dead = [_make_dead("orders", "legacy_col")]
        out = io.StringIO()
        print_sql(dead, since_days=90, warehouse="snowflake", out=out)
        content = out.getvalue()
        assert "ALTER TABLE" in content
        assert "DROP COLUMN legacy_col" in content

    def test_contains_header_comment(self):
        dead = [_make_dead("orders", "old_col")]
        out = io.StringIO()
        print_sql(dead, since_days=90, warehouse="snowflake", out=out)
        content = out.getvalue()
        assert "col-reaper" in content
        assert "REVIEW CAREFULLY" in content

    def test_groups_by_table(self):
        dead = [
            _make_dead("orders", "col_a"),
            _make_dead("orders", "col_b"),
            _make_dead("users", "col_c"),
        ]
        out = io.StringIO()
        print_sql(dead, since_days=90, warehouse="snowflake", out=out)
        content = out.getvalue()
        # Table comment should appear once per unique table
        assert content.count("Table: ANALYTICS.PUBLIC.orders") == 1
        assert content.count("Table: ANALYTICS.PUBLIC.users") == 1

    def test_empty_results(self):
        out = io.StringIO()
        print_sql([], since_days=90, warehouse="snowflake", out=out)
        content = out.getvalue()
        assert "No dead columns" in content


class TestRenderDispatch:

    def test_unknown_format_raises(self):
        import pytest
        with pytest.raises(ValueError, match="Unknown format"):
            render([], since_days=90, warehouse="snowflake", fmt="xlsx")

    def test_json_format_dispatches(self):
        dead = [_make_dead("t", "c")]
        out = io.StringIO()
        render(dead, since_days=30, warehouse="snowflake", fmt="json", out=out)
        result = json.loads(out.getvalue())
        assert result["meta"]["lookback_days"] == 30

    def test_sql_format_dispatches(self):
        dead = [_make_dead("t", "c")]
        out = io.StringIO()
        render(dead, since_days=30, warehouse="snowflake", fmt="sql", out=out)
        content = out.getvalue()
        assert "ALTER TABLE" in content
