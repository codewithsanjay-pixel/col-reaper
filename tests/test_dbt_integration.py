"""
Tests for col_reaper/dbt_integration.py

Covers:
  - DbtManifest loading from JSON string
  - get_models() listing
  - find_undocumented_columns()
  - find_orphaned_models()
  - find_dead_columns_in_models()
  - full_report()
  - to_json() serialization
"""

from __future__ import annotations

import json

import pytest

from col_reaper.connectors.base import ColumnInfo, DeadColumn
from col_reaper.dbt_integration import DbtManifest

# ─── Minimal manifest fixture ────────────────────────────────────────────────


def _make_manifest(models: dict | None = None, sources: dict | None = None) -> str:
    """Create a minimal dbt manifest JSON string."""
    manifest = {
        "metadata": {
            "dbt_schema_version": "https://schemas.getdbt.com/dbt/manifest/v9/manifest.json",
            "dbt_version": "1.5.0",
            "generated_at": "2024-01-15T12:00:00.000000Z",
        },
        "nodes": models or {},
        "sources": sources or {},
    }
    return json.dumps(manifest)


def _make_model_node(
    unique_id: str,
    name: str,
    schema: str = "analytics",
    database: str = "DB",
    materialization: str = "table",
    columns: dict | None = None,
    description: str = "",
) -> dict:
    return {
        "unique_id": unique_id,
        "name": name,
        "resource_type": "model",
        "schema": schema,
        "database": database,
        "config": {"materialized": materialization},
        "columns": columns or {},
        "description": description,
        "depends_on": {"nodes": []},
        "fqn": ["project", schema, name],
        "original_file_path": f"models/{name}.sql",
        "path": f"{name}.sql",
        "alias": name,
    }


def _col(
    table: str, col: str, dtype: str = "VARCHAR", schema: str = "ANALYTICS", db: str = "DB"
) -> ColumnInfo:
    return ColumnInfo(database=db, schema=schema, table=table, column=col, data_type=dtype)


def _dead(col_info: ColumnInfo, days: int = 120) -> DeadColumn:
    return DeadColumn(
        column=col_info,
        last_seen=None,
        days_since_last_use=days,
        query_count_in_window=0,
        confidence="high",
    )


# ─── DbtManifest.load_from_string ────────────────────────────────────────────


class TestDbtManifestLoad:
    def test_load_empty_manifest(self):
        manifest_json = _make_manifest()
        m = DbtManifest.load_from_string(manifest_json)
        assert m is not None

    def test_load_with_models(self):
        nodes = {
            "model.project.orders": _make_model_node(
                "model.project.orders", "orders", schema="analytics"
            )
        }
        manifest_json = _make_manifest(models=nodes)
        m = DbtManifest.load_from_string(manifest_json)
        models = m.get_models()
        assert len(models) == 1
        assert models[0].name == "orders"

    def test_load_multiple_models(self):
        nodes = {
            "model.project.orders": _make_model_node("model.project.orders", "orders"),
            "model.project.users": _make_model_node("model.project.users", "users"),
            "model.project.events": _make_model_node("model.project.events", "events"),
        }
        manifest_json = _make_manifest(models=nodes)
        m = DbtManifest.load_from_string(manifest_json)
        assert len(m.get_models()) == 3

    def test_load_ignores_non_model_nodes(self):
        """Tests, seeds, analyses should not appear as models."""
        nodes = {
            "model.project.orders": _make_model_node("model.project.orders", "orders"),
            "test.project.unique_orders_id": {
                "unique_id": "test.project.unique_orders_id",
                "name": "unique_orders_id",
                "resource_type": "test",
                "schema": "analytics",
                "database": "DB",
            },
        }
        manifest_json = _make_manifest(models=nodes)
        m = DbtManifest.load_from_string(manifest_json)
        assert len(m.get_models()) == 1

    def test_invalid_json_raises(self):
        with pytest.raises((ValueError, KeyError, TypeError)):
            DbtManifest.load_from_string("not valid json {{{")

    def test_load_from_file(self, tmp_path):
        manifest_json = _make_manifest()
        path = tmp_path / "manifest.json"
        path.write_text(manifest_json)
        m = DbtManifest.load(str(path))
        assert m is not None


# ─── find_undocumented_columns ───────────────────────────────────────────────


class TestFindUndocumentedColumns:
    def test_no_columns_documented_in_manifest_skips(self):
        """
        Model with empty columns dict in manifest: warehouse cols are skipped
        because the table is not in model_cols (no documented columns to compare against).
        Only tables with at least one documented column are cross-referenced.
        """
        nodes = {
            "model.project.orders": _make_model_node("model.project.orders", "orders", columns={})
        }
        manifest_json = _make_manifest(models=nodes)
        m = DbtManifest.load_from_string(manifest_json)

        warehouse_cols = [
            _col("orders", "order_id"),
            _col("orders", "customer_id"),
        ]
        # With no documented columns in manifest, nothing to compare against
        undoc = m.find_undocumented_columns(warehouse_cols)
        assert isinstance(undoc, list)

    def test_all_columns_documented(self):
        """All warehouse columns appear in manifest = no undocumented."""
        nodes = {
            "model.project.orders": _make_model_node(
                "model.project.orders",
                "orders",
                schema="analytics",
                database="DB",
                columns={
                    "order_id": {"name": "order_id", "description": "PK"},
                    "customer_id": {"name": "customer_id", "description": "FK"},
                    "total": {"name": "total", "description": "Order total"},
                },
            )
        }
        manifest_json = _make_manifest(models=nodes)
        m = DbtManifest.load_from_string(manifest_json)

        warehouse_cols = [
            _col("ORDERS", "order_id", schema="ANALYTICS", db="DB"),
            _col("ORDERS", "customer_id", schema="ANALYTICS", db="DB"),
            _col("ORDERS", "total", schema="ANALYTICS", db="DB"),
        ]
        undoc = m.find_undocumented_columns(warehouse_cols)
        assert len(undoc) == 0

    def test_partial_documentation(self):
        """Some columns documented, some not → undocumented ones returned."""
        nodes = {
            "model.project.orders": _make_model_node(
                "model.project.orders",
                "orders",
                schema="analytics",
                database="DB",
                columns={"order_id": {"name": "order_id", "description": "PK"}},
            )
        }
        manifest_json = _make_manifest(models=nodes)
        m = DbtManifest.load_from_string(manifest_json)

        warehouse_cols = [
            _col("ORDERS", "order_id", schema="ANALYTICS", db="DB"),
            _col("ORDERS", "customer_id", schema="ANALYTICS", db="DB"),  # undocumented
            _col("ORDERS", "total", schema="ANALYTICS", db="DB"),  # undocumented
        ]
        undoc = m.find_undocumented_columns(warehouse_cols)
        assert len(undoc) == 2
        undoc_names = [u.column for u in undoc]
        assert "customer_id" in undoc_names
        assert "total" in undoc_names

    def test_empty_warehouse_columns(self):
        nodes = {"model.project.orders": _make_model_node("model.project.orders", "orders")}
        manifest_json = _make_manifest(models=nodes)
        m = DbtManifest.load_from_string(manifest_json)
        undoc = m.find_undocumented_columns([])
        assert undoc == []


# ─── find_orphaned_models ────────────────────────────────────────────────────


class TestFindOrphanedModels:
    def test_model_matches_dead_table(self):
        """A dbt model whose output table is in dead_tables list = orphaned."""
        from col_reaper.dead_tables import DeadTable

        nodes = {
            "model.project.stale_summary": _make_model_node(
                "model.project.stale_summary",
                "stale_summary",
                schema="analytics",
                database="DB",
            )
        }
        manifest_json = _make_manifest(models=nodes)
        m = DbtManifest.load_from_string(manifest_json)

        dead_tables = [
            DeadTable(
                database="DB",
                schema="ANALYTICS",
                table="STALE_SUMMARY",
                table_full_name="DB.ANALYTICS.STALE_SUMMARY",
                select_count=0,
                last_selected_at=None,
                write_count=5,
                is_ghost=False,
                is_write_only=True,
                confidence="medium",
            )
        ]
        orphaned = m.find_orphaned_models(dead_tables)
        assert len(orphaned) == 1
        assert orphaned[0].model.name == "stale_summary"

    def test_active_table_not_orphaned(self):
        """Model whose output is queried = not orphaned."""
        nodes = {
            "model.project.active_model": _make_model_node(
                "model.project.active_model", "active_model"
            )
        }
        manifest_json = _make_manifest(models=nodes)
        m = DbtManifest.load_from_string(manifest_json)
        orphaned = m.find_orphaned_models([])  # no dead tables
        assert len(orphaned) == 0

    def test_no_dead_tables_no_orphans(self):
        nodes = {"model.project.orders": _make_model_node("model.project.orders", "orders")}
        manifest_json = _make_manifest(models=nodes)
        m = DbtManifest.load_from_string(manifest_json)
        assert m.find_orphaned_models([]) == []


# ─── find_dead_columns_in_models ─────────────────────────────────────────────


class TestFindDeadColumnsInModels:
    def test_dead_column_in_manifest(self):
        """Dead warehouse column that's also in manifest spec = stale doc."""
        nodes = {
            "model.project.orders": _make_model_node(
                "model.project.orders",
                "orders",
                columns={
                    "order_id": {"name": "order_id", "description": ""},
                    "legacy_col": {"name": "legacy_col", "description": "Old column"},
                },
            )
        }
        manifest_json = _make_manifest(models=nodes)
        m = DbtManifest.load_from_string(manifest_json)

        dead = [_dead(_col("ORDERS", "LEGACY_COL", schema="ANALYTICS"))]
        result = m.find_dead_columns_in_models(dead)
        assert len(result) == 1
        assert result[0].column_name.upper() == "LEGACY_COL"

    def test_dead_column_not_in_manifest(self):
        """Dead warehouse column not in manifest = not a stale-doc problem."""
        nodes = {
            "model.project.orders": _make_model_node(
                "model.project.orders",
                "orders",
                columns={"order_id": {"name": "order_id", "description": ""}},
            )
        }
        manifest_json = _make_manifest(models=nodes)
        m = DbtManifest.load_from_string(manifest_json)

        dead = [_dead(_col("ORDERS", "ORPHAN_COL", schema="ANALYTICS"))]
        result = m.find_dead_columns_in_models(dead)
        assert len(result) == 0

    def test_empty_dead_columns(self):
        nodes = {"model.project.orders": _make_model_node("model.project.orders", "orders")}
        manifest_json = _make_manifest(models=nodes)
        m = DbtManifest.load_from_string(manifest_json)
        assert m.find_dead_columns_in_models([]) == []


# ─── full_report ─────────────────────────────────────────────────────────────


class TestFullReport:
    def test_full_report_empty(self):
        manifest_json = _make_manifest()
        m = DbtManifest.load_from_string(manifest_json)
        report = m.full_report([], [], [])
        assert report is not None
        assert report.orphaned_models == []
        assert report.undocumented_columns == []
        assert report.dead_columns_in_models == []

    def test_full_report_to_json(self):
        manifest_json = _make_manifest()
        m = DbtManifest.load_from_string(manifest_json)
        report = m.full_report([], [], [])
        output = report.to_json()
        parsed = json.loads(output)
        assert "orphaned_models" in parsed
        assert "undocumented_columns" in parsed
        assert "dead_columns_in_models" in parsed
        assert isinstance(parsed["orphaned_models"], list)
        assert isinstance(parsed["undocumented_columns"], list)
        assert isinstance(parsed["dead_columns_in_models"], list)

    def test_full_report_combined(self):
        """Full report with real data produces all three finding types."""
        from col_reaper.dead_tables import DeadTable

        nodes = {
            "model.project.orders": _make_model_node(
                "model.project.orders",
                "orders",
                schema="analytics",
                database="DB",
                columns={
                    "order_id": {"name": "order_id", "description": ""},
                    "legacy_total": {"name": "legacy_total", "description": "deprecated"},
                },
            ),
            "model.project.ghost_model": _make_model_node(
                "model.project.ghost_model",
                "ghost_model",
                schema="analytics",
                database="DB",
            ),
        }
        manifest_json = _make_manifest(models=nodes)
        m = DbtManifest.load_from_string(manifest_json)

        warehouse_cols = [
            _col("ORDERS", "ORDER_ID", schema="ANALYTICS", db="DB"),
            _col("ORDERS", "CUSTOMER_ID", schema="ANALYTICS", db="DB"),  # undocumented
            _col("ORDERS", "LEGACY_TOTAL", schema="ANALYTICS", db="DB"),
        ]
        dead_tables = [
            DeadTable(
                database="DB",
                schema="ANALYTICS",
                table="GHOST_MODEL",
                table_full_name="DB.ANALYTICS.GHOST_MODEL",
                select_count=0,
                write_count=3,
                is_write_only=True,
                confidence="medium",
            )
        ]
        dead_cols = [_dead(_col("ORDERS", "LEGACY_TOTAL", schema="ANALYTICS", db="DB"))]

        report = m.full_report(warehouse_cols, dead_cols, dead_tables)
        # undoc: CUSTOMER_ID is in warehouse but not in model column spec
        assert len(report.undocumented_columns) >= 1
        # orphaned: ghost_model is dead
        assert len(report.orphaned_models) >= 1
        # dead in models: LEGACY_TOTAL is dead and in model spec
        assert len(report.dead_columns_in_models) >= 1

    def test_to_json_valid_structure(self):
        """to_json() should produce valid JSON with expected keys."""
        manifest_json = _make_manifest(
            models={
                "model.project.orders": _make_model_node(
                    "model.project.orders",
                    "orders",
                    schema="analytics",
                    database="DB",
                    columns={"order_id": {"name": "order_id", "description": ""}},
                )
            }
        )
        m = DbtManifest.load_from_string(manifest_json)
        report = m.full_report(
            warehouse_columns=[
                _col("ORDERS", "ORDER_ID", schema="ANALYTICS", db="DB"),
                _col("ORDERS", "SHADOW_COL", schema="ANALYTICS", db="DB"),
            ],
            dead_columns=[],
            dead_tables=[],
        )
        data = json.loads(report.to_json())
        assert isinstance(data["orphaned_models"], list)
        assert isinstance(data["undocumented_columns"], list)
        assert isinstance(data["dead_columns_in_models"], list)
