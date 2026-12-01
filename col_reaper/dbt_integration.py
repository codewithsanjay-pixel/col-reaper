"""
dbt manifest integration for col-reaper.

THE PROBLEM
============
dbt is now the standard for warehouse transformation. But there's a critical
blind spot: dbt's manifest.json knows every model, every column, every ref()
dependency — but nobody has cross-referenced this against actual query history.

This module solves three problems no other tool addresses:

1. ORPHANED dbt MODELS
   A dbt model is "run" by dbt but never queried by any user or BI tool.
   dbt runs successfully, but its output is a table nobody reads.
   We detect these by cross-referencing dead_tables with dbt models.

2. UNDOCUMENTED COLUMNS
   A warehouse column has no corresponding dbt model column definition.
   It was added directly via ALTER TABLE, bypassing dbt.
   These "shadow columns" are invisible to the data catalog.

3. dbt MODEL → DEAD COLUMN COVERAGE
   A dbt model references columns that col-reaper has identified as dead.
   The model is computing values nobody uses. This is compute waste.

WHAT IS manifest.json?
========================
Every dbt project generates a manifest.json in the target/ folder after
`dbt compile` or `dbt run`. It contains the full DAG of models, sources,
tests, and their column definitions.

USAGE
======
  from col_reaper.dbt_integration import DbtManifest
  manifest = DbtManifest.load("/path/to/target/manifest.json")
  gaps = manifest.find_undocumented_columns(warehouse_columns)
  orphans = manifest.find_orphaned_models(dead_tables)
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class DbtModel:
    """A model from dbt's manifest.json."""

    unique_id: str
    name: str
    schema: str
    database: str
    alias: str  # actual table name in the warehouse
    materialization: str  # table | view | incremental | ephemeral
    documented_columns: set[str]  # columns defined in schema.yml
    tags: list[str] = field(default_factory=list)
    description: str = ""

    @property
    def table_full_name(self) -> str:
        return f"{self.database}.{self.schema}.{self.alias}".upper()


@dataclass
class UndocumentedColumn:
    """A warehouse column that has no dbt model column definition."""

    database: str
    schema: str
    table: str
    column: str
    table_full_name: str
    nearest_dbt_model: str | None = None  # closest model by table name


@dataclass
class OrphanedDbtModel:
    """A dbt model whose output table is never read in query history."""

    model: DbtModel
    dead_table_confidence: str  # from DeadTable.confidence
    write_count: int  # number of times dbt ran it (INSERT/MERGE)


@dataclass
class DeadColumnInDbt:
    """A column referenced in a dbt model that col-reaper says is dead."""

    model_name: str
    column_name: str
    table_full_name: str
    days_dead: int | None


@dataclass
class DbtManifestReport:
    """Full cross-reference report between dbt manifest and col-reaper findings."""

    manifest_path: str
    model_count: int
    source_count: int
    undocumented_columns: list[UndocumentedColumn]
    orphaned_models: list[OrphanedDbtModel]
    dead_columns_in_models: list[DeadColumnInDbt]
    shadow_columns: list[UndocumentedColumn]  # undocumented AND dead

    def to_json(self) -> str:
        """Serialize report to JSON for catalog tool integration."""
        import json

        return json.dumps(
            {
                "manifest_path": self.manifest_path,
                "model_count": self.model_count,
                "source_count": self.source_count,
                "orphaned_models": [
                    {
                        "model_name": o.model.name,
                        "schema": o.model.schema,
                        "database": o.model.database,
                        "materialization": o.model.materialization,
                        "write_count": o.write_count,
                        "confidence": o.dead_table_confidence,
                    }
                    for o in self.orphaned_models
                ],
                "undocumented_columns": [
                    {
                        "table_full_name": u.table_full_name,
                        "column_name": u.column,
                        "data_type": "",
                    }
                    for u in self.undocumented_columns
                ],
                "dead_columns_in_models": [
                    {
                        "model_name": d.model_name,
                        "column_name": d.column_name,
                        "table_full_name": d.table_full_name,
                        "days_dead": d.days_dead,
                    }
                    for d in self.dead_columns_in_models
                ],
                "shadow_columns": [
                    {"table_full_name": s.table_full_name, "column_name": s.column}
                    for s in self.shadow_columns
                ],
            },
            indent=2,
        )


class DbtManifest:
    """
    Parsed dbt manifest.json with cross-reference capabilities.

    Load with:
        manifest = DbtManifest.load("target/manifest.json")
    or:
        manifest = DbtManifest.load_from_string(json_text)
    """

    def __init__(self, raw: dict[str, Any]) -> None:
        self._raw = raw
        self._metadata = raw.get("metadata", {})
        self._nodes = raw.get("nodes", {})
        self._sources = raw.get("sources", {})

    @classmethod
    def load(cls, path: str | Path) -> DbtManifest:
        """Load a manifest.json from a file path."""
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(
                f"dbt manifest not found at {path}\n"
                f"Run `dbt compile` or `dbt run` in your dbt project first.\n"
                f"The manifest is generated at: <dbt-project>/target/manifest.json"
            )
        with p.open() as f:
            return cls(json.load(f))

    @classmethod
    def load_from_string(cls, json_text: str) -> DbtManifest:
        """Load a manifest from a JSON string (useful for testing)."""
        return cls(json.loads(json_text))

    @property
    def dbt_version(self) -> str:
        return self._metadata.get("dbt_schema_version", "unknown")

    @property
    def project_name(self) -> str:
        return self._metadata.get("env", {}).get("DBT_PROJECT_NAME", "unknown")

    def get_models(self) -> list[DbtModel]:
        """Return all dbt models (non-ephemeral, non-test nodes)."""
        models = []
        for uid, node in self._nodes.items():
            if node.get("resource_type") not in ("model",):
                continue
            config = node.get("config", {})
            materialization = config.get("materialized", "view")
            if materialization == "ephemeral":
                continue

            # Documented columns from schema.yml
            documented_cols = {col_name.lower() for col_name in node.get("columns", {})}

            models.append(
                DbtModel(
                    unique_id=uid,
                    name=node.get("name", ""),
                    schema=node.get("schema", "").upper(),
                    database=node.get("database", "").upper(),
                    alias=node.get("alias", node.get("name", "")).upper(),
                    materialization=materialization,
                    documented_columns=documented_cols,
                    tags=node.get("tags", []),
                    description=node.get("description", ""),
                )
            )
        return models

    def find_undocumented_columns(
        self,
        warehouse_columns: list[Any],  # list of ColumnInfo
    ) -> list[UndocumentedColumn]:
        """
        Find warehouse columns that have no corresponding dbt model column doc.

        These are "shadow columns" — added via ALTER TABLE directly, bypassing
        dbt's schema management. They are invisible to the data catalog and
        often represent ad-hoc additions by analysts.

        Args:
            warehouse_columns: ColumnInfo objects from connector.get_columns()

        Returns:
            Columns in the warehouse with no matching dbt model column definition.
        """
        # Build lookup: table_full_name → set of documented columns
        model_cols: dict[str, set[str]] = {}
        for model in self.get_models():
            key = model.table_full_name
            if model.documented_columns:
                model_cols[key] = model.documented_columns

        undocumented = []
        for col in warehouse_columns:
            full_name = col.table_full_name.upper()
            if full_name not in model_cols:
                continue  # table not managed by dbt — skip

            documented = model_cols[full_name]
            if col.column.lower() not in documented:
                undocumented.append(
                    UndocumentedColumn(
                        database=getattr(col, "database", ""),
                        schema=col.schema,
                        table=col.table,
                        column=col.column,
                        table_full_name=full_name,
                        nearest_dbt_model=full_name,
                    )
                )

        return undocumented

    def find_orphaned_models(
        self,
        dead_tables: list[Any],  # list of DeadTable
    ) -> list[OrphanedDbtModel]:
        """
        Find dbt models whose output tables are never read.

        A model that runs in dbt but whose output is never queried by any
        user or BI tool is pure compute waste — doubly so because dbt is
        also paying to INSERT into it.

        Args:
            dead_tables: DeadTable objects from find_dead_tables()

        Returns:
            dbt models whose output tables appear in the dead tables list.
        """
        dead_full_names = {t.table_full_name.upper() for t in dead_tables}
        dead_by_full_name = {t.table_full_name.upper(): t for t in dead_tables}

        orphaned = []
        for model in self.get_models():
            if model.table_full_name in dead_full_names:
                dead = dead_by_full_name[model.table_full_name]
                orphaned.append(
                    OrphanedDbtModel(
                        model=model,
                        dead_table_confidence=dead.confidence,
                        write_count=dead.write_count,
                    )
                )
        return orphaned

    def find_dead_columns_in_models(
        self,
        dead_columns: list[Any],  # list of DeadColumn
    ) -> list[DeadColumnInDbt]:
        """
        Find dead columns that are defined in dbt model column specs.

        When col-reaper finds a column dead, but it has a dbt model column
        definition, it means someone once thought this was important enough
        to document — but it's now unused. These are high-priority candidates
        for removal because:
          1. They inflate the dbt model's SELECT list
          2. They add noise to the data catalog
          3. If the column is in the SELECT *, all downstream models inherit waste

        Args:
            dead_columns: DeadColumn objects from find_dead_columns()

        Returns:
            Dead columns that are explicitly documented in dbt model specs.
        """
        # Build lookup: table_full_name → set of documented column names
        model_cols: dict[str, tuple[str, set[str]]] = {}
        for model in self.get_models():
            key = model.table_full_name
            if model.documented_columns:
                model_cols[key] = (model.name, model.documented_columns)

        dead_in_models = []
        for dc in dead_columns:
            full_name = dc.column.table_full_name.upper()
            if full_name not in model_cols:
                continue

            model_name, documented = model_cols[full_name]
            if dc.column.column.lower() in documented:
                dead_in_models.append(
                    DeadColumnInDbt(
                        model_name=model_name,
                        column_name=dc.column.column,
                        table_full_name=full_name,
                        days_dead=dc.days_since_last_use,
                    )
                )
        return dead_in_models

    def full_report(
        self,
        warehouse_columns: list[Any],
        dead_columns: list[Any],
        dead_tables: list[Any],
    ) -> DbtManifestReport:
        """
        Generate a complete cross-reference report.

        This is the full picture:
          - Which warehouse columns are undocumented in dbt?
          - Which dbt models have dead output tables?
          - Which dead columns are explicitly defined in dbt models?
          - Which undocumented columns are ALSO dead? (shadow + dead = safe to drop)

        Args:
            warehouse_columns: All ColumnInfo objects from the warehouse.
            dead_columns:      Dead columns from find_dead_columns().
            dead_tables:       Dead tables from find_dead_tables().
        """
        undocumented = self.find_undocumented_columns(warehouse_columns)
        orphaned = self.find_orphaned_models(dead_tables)
        dead_in_models = self.find_dead_columns_in_models(dead_columns)

        # Shadow columns = undocumented AND dead (high confidence to drop)
        dead_col_keys = {
            f"{dc.column.table_full_name.upper()}.{dc.column.column.lower()}" for dc in dead_columns
        }
        shadow = [
            u
            for u in undocumented
            if f"{u.table_full_name.upper()}.{u.column.lower()}" in dead_col_keys
        ]

        return DbtManifestReport(
            manifest_path=str(self._metadata.get("generated_at", "unknown")),
            model_count=len([n for n in self._nodes.values() if n.get("resource_type") == "model"]),
            source_count=len(self._sources),
            undocumented_columns=undocumented,
            orphaned_models=orphaned,
            dead_columns_in_models=dead_in_models,
            shadow_columns=shadow,
        )


def format_dbt_report_terminal(report: DbtManifestReport) -> str:
    """Format dbt cross-reference report for terminal display."""
    lines = [
        "🔄  dbt Manifest Cross-Reference Report",
        "─" * 72,
        f"   dbt models scanned:          {report.model_count}",
        f"   Undocumented columns:         {len(report.undocumented_columns)}",
        f"   Orphaned dbt models:          {len(report.orphaned_models)}",
        f"   Dead columns in dbt specs:    {len(report.dead_columns_in_models)}",
        f"   Shadow+dead (safe to drop):   {len(report.shadow_columns)}",
        "",
    ]

    if report.orphaned_models:
        lines.append("🔴  Orphaned dbt Models (output table never read):")
        for o in report.orphaned_models[:20]:
            lines.append(
                f"   {o.model.name:40s}  → {o.model.table_full_name}  [{o.model.materialization}]"
            )
        if len(report.orphaned_models) > 20:
            lines.append(f"   … and {len(report.orphaned_models) - 20} more")
        lines.append("")

    if report.shadow_columns:
        lines.append("🟡  Shadow+Dead Columns (undocumented in dbt AND never read — safe to drop):")
        for s in report.shadow_columns[:20]:
            lines.append(f"   {s.table_full_name}.{s.column}")
        if len(report.shadow_columns) > 20:
            lines.append(f"   … and {len(report.shadow_columns) - 20} more")
        lines.append("")

    if report.dead_columns_in_models:
        lines.append("🟡  Dead Columns That ARE Documented in dbt (remove from schema.yml too):")
        for d in report.dead_columns_in_models[:20]:
            days = f"{d.days_dead}d dead" if d.days_dead else "dead"
            lines.append(f"   {d.model_name}.{d.column_name:30s}  ({days})")
        if len(report.dead_columns_in_models) > 20:
            lines.append(f"   … and {len(report.dead_columns_in_models) - 20} more")

    return "\n".join(lines)
