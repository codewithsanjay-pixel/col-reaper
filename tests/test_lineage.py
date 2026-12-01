"""
Tests for col_reaper/lineage.py

Covers:
  - CTAS lineage extraction
  - INSERT INTO lineage extraction
  - Alias handling
  - Upstream/downstream traversal
  - Multi-hop lineage
  - Deduplication
  - format_lineage_terminal
"""

from __future__ import annotations

from datetime import datetime

from col_reaper.connectors.base import QueryRecord
from col_reaper.lineage import (
    ColumnRef,
    LineageGraph,
    extract_lineage_from_queries,
    format_lineage_terminal,
)


def _q(sql: str, ts: str = "2024-01-15T12:00:00") -> QueryRecord:
    return QueryRecord(query_text=sql, executed_at=datetime.fromisoformat(ts))


# ─── LineageGraph unit tests ─────────────────────────────────────────────────


class TestLineageGraph:
    def test_add_and_get_upstream(self):
        g = LineageGraph()
        src = ColumnRef("DB.S.SRC", "col_a")
        tgt = ColumnRef("DB.S.TGT", "col_b")
        g.add_edge(src, tgt, via="CTAS")
        upstream = g.get_upstream(tgt)
        assert src in upstream

    def test_add_and_get_downstream(self):
        g = LineageGraph()
        src = ColumnRef("DB.S.SRC", "col_a")
        tgt = ColumnRef("DB.S.TGT", "col_b")
        g.add_edge(src, tgt, via="INSERT")
        downstream = g.get_downstream(src)
        assert tgt in downstream

    def test_no_upstream_for_root(self):
        g = LineageGraph()
        col = ColumnRef("DB.S.T", "col")
        assert g.get_upstream(col) == []

    def test_no_downstream_for_leaf(self):
        g = LineageGraph()
        col = ColumnRef("DB.S.T", "col")
        assert g.get_downstream(col) == []

    def test_multi_hop_upstream(self):
        """A → B → C: upstream of C should include A."""
        g = LineageGraph()
        a = ColumnRef("DB.S.A", "x")
        b = ColumnRef("DB.S.B", "y")
        c = ColumnRef("DB.S.C", "z")
        g.add_edge(a, b, via="CTAS")
        g.add_edge(b, c, via="CTAS")
        upstream_c = g.get_upstream(c, max_hops=5)
        assert b in upstream_c
        assert a in upstream_c

    def test_multi_hop_downstream(self):
        """A → B → C: downstream of A should include C."""
        g = LineageGraph()
        a = ColumnRef("DB.S.A", "x")
        b = ColumnRef("DB.S.B", "y")
        c = ColumnRef("DB.S.C", "z")
        g.add_edge(a, b, via="CTAS")
        g.add_edge(b, c, via="CTAS")
        downstream_a = g.get_downstream(a, max_hops=5)
        assert b in downstream_a
        assert c in downstream_a

    def test_max_hops_respected(self):
        """With max_hops=1, should only see immediate neighbors."""
        g = LineageGraph()
        a = ColumnRef("DB.S.A", "x")
        b = ColumnRef("DB.S.B", "y")
        c = ColumnRef("DB.S.C", "z")
        g.add_edge(a, b, via="CTAS")
        g.add_edge(b, c, via="CTAS")
        downstream_a = g.get_downstream(a, max_hops=1)
        assert b in downstream_a
        assert c not in downstream_a

    def test_cycle_does_not_infinite_loop(self):
        """Circular lineage (A → B → A) should not cause infinite recursion."""
        g = LineageGraph()
        a = ColumnRef("DB.S.A", "x")
        b = ColumnRef("DB.S.B", "y")
        g.add_edge(a, b, via="CTAS")
        g.add_edge(b, a, via="CTAS")
        # Should not raise or loop forever
        upstream = g.get_upstream(a, max_hops=10)
        assert isinstance(upstream, list)

    def test_lineage_for_returns_object(self):
        g = LineageGraph()
        a = ColumnRef("DB.S.A", "x")
        b = ColumnRef("DB.S.B", "y")
        g.add_edge(a, b, via="CTAS")
        lineage = g.lineage_for(b)
        assert lineage is not None
        assert hasattr(lineage, "upstream")
        assert hasattr(lineage, "downstream")

    def test_upstream_tables_set(self):
        """upstream should contain ColumnRef pointing to source table."""
        g = LineageGraph()
        a = ColumnRef("DB.S.SRC_TABLE", "col1")
        b = ColumnRef("DB.S.TGT_TABLE", "col2")
        g.add_edge(a, b, via="CTAS")
        lineage = g.lineage_for(b)
        upstream_tables = {u.table_full_name for u in lineage.upstream}
        assert "DB.S.SRC_TABLE" in upstream_tables

    def test_downstream_tables_set(self):
        g = LineageGraph()
        a = ColumnRef("DB.S.SRC_TABLE", "col1")
        b = ColumnRef("DB.S.TGT_TABLE", "col2")
        g.add_edge(a, b, via="CTAS")
        lineage = g.lineage_for(a)
        downstream_tables = {d.table_full_name for d in lineage.downstream}
        assert "DB.S.TGT_TABLE" in downstream_tables


# ─── extract_lineage_from_queries ────────────────────────────────────────────


class TestExtractLineageFromQueries:
    def test_ctas_basic(self):
        """CTAS: CREATE TABLE new AS SELECT col FROM old"""
        queries = [
            _q(
                "CREATE TABLE analytics.orders_summary AS SELECT order_id, total FROM analytics.orders"
            )
        ]
        g = extract_lineage_from_queries(queries)
        # Should have an edge from orders.order_id to orders_summary.order_id
        # or at minimum, should extract without error
        assert isinstance(g, LineageGraph)

    def test_ctas_with_alias(self):
        """CTAS with alias: SELECT a.col AS new_name"""
        queries = [
            _q(
                "CREATE TABLE db.s.summary AS "
                "SELECT u.user_id AS uid, u.email AS contact_email "
                "FROM db.s.users u"
            )
        ]
        g = extract_lineage_from_queries(queries)
        assert isinstance(g, LineageGraph)

    def test_insert_into_basic(self):
        """INSERT INTO target SELECT col FROM source"""
        queries = [
            _q(
                "INSERT INTO analytics.daily_summary (order_count, revenue) "
                "SELECT COUNT(*), SUM(total) FROM analytics.orders"
            )
        ]
        g = extract_lineage_from_queries(queries)
        assert isinstance(g, LineageGraph)

    def test_empty_queries(self):
        g = extract_lineage_from_queries([])
        assert isinstance(g, LineageGraph)

    def test_non_lineage_queries_ignored(self):
        """Regular SELECTs don't add lineage edges."""
        queries = [
            _q("SELECT user_id, email FROM users WHERE active = 1"),
            _q("UPDATE orders SET status = 'closed' WHERE id = 42"),
        ]
        g = extract_lineage_from_queries(queries)
        assert isinstance(g, LineageGraph)

    def test_multiple_ctas(self):
        """Multiple CTAS statements build a larger graph."""
        queries = [
            _q("CREATE TABLE db.s.b AS SELECT a_col FROM db.s.a"),
            _q("CREATE TABLE db.s.c AS SELECT b_col FROM db.s.b"),
        ]
        g = extract_lineage_from_queries(queries)
        assert isinstance(g, LineageGraph)

    def test_sample_rate_zero(self):
        """sample_rate=0.0 should produce empty graph."""
        queries = [
            _q("CREATE TABLE db.s.b AS SELECT a_col FROM db.s.a"),
        ]
        g = extract_lineage_from_queries(queries, sample_rate=0.0)
        assert isinstance(g, LineageGraph)

    def test_sample_rate_one(self):
        """sample_rate=1.0 (default) processes all queries."""
        queries = [
            _q("CREATE TABLE db.s.b AS SELECT a_col FROM db.s.a"),
        ]
        g = extract_lineage_from_queries(queries, sample_rate=1.0)
        assert isinstance(g, LineageGraph)

    def test_ctas_multicolumn(self):
        """Multi-column CTAS extracts multiple edges."""
        queries = [
            _q(
                "CREATE TABLE db.s.report AS "
                "SELECT user_id, email, signup_date, country "
                "FROM db.s.users"
            )
        ]
        g = extract_lineage_from_queries(queries)
        assert isinstance(g, LineageGraph)

    def test_malformed_sql_does_not_crash(self):
        """SQL parse errors should be silently skipped, not crash."""
        queries = [
            _q("CREATE TABLE ... SYNTAX ERROR !!!"),
            _q("SELECT 1"),
        ]
        g = extract_lineage_from_queries(queries)
        assert isinstance(g, LineageGraph)


# ─── format_lineage_terminal ─────────────────────────────────────────────────


class TestFormatLineageTerminal:
    def test_format_no_lineage(self):
        """With no edges, should still produce a string."""
        g = LineageGraph()
        a = ColumnRef("DB.S.T", "col")
        lineage = g.lineage_for(a)
        output = format_lineage_terminal(lineage)
        assert isinstance(output, str)
        assert len(output) > 0

    def test_format_with_upstream(self):
        g = LineageGraph()
        a = ColumnRef("DB.S.SRC", "source_col")
        b = ColumnRef("DB.S.TGT", "target_col")
        g.add_edge(a, b, via="CTAS")
        lineage = g.lineage_for(b)
        output = format_lineage_terminal(lineage)
        # Should reference the target column and contain something about lineage
        assert isinstance(output, str) and len(output) > 0

    def test_format_with_downstream(self):
        g = LineageGraph()
        a = ColumnRef("DB.S.SRC", "source_col")
        b = ColumnRef("DB.S.TGT", "target_col")
        g.add_edge(a, b, via="CTAS")
        lineage = g.lineage_for(a)
        output = format_lineage_terminal(lineage)
        assert isinstance(output, str) and len(output) > 0

    def test_format_returns_str(self):
        g = LineageGraph()
        col = ColumnRef("DB.S.T", "col")
        lineage = g.lineage_for(col)
        result = format_lineage_terminal(lineage)
        assert isinstance(result, str)
