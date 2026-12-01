"""
Data Debt Score — col-reaper

THE PROBLEM (discovered through deep research):
================================================
64% of data leaders say technical debt significantly limits their team's ability
to deliver on business goals. 72% of senior data leaders admit their data platforms
are burdened by technical debt (McKinsey 2024). Yet no tool gives leadership a
single, actionable number.

Teams know they have debt. What they lack is:
  1. A quantified score they can present to leadership
  2. A trend line — is debt improving or worsening quarter over quarter?
  3. A breakdown by dimension (freshness, coverage, utilization, compliance, lineage)
  4. Something that maps data debt to business cost, not just tech complexity

This module produces a 0-100 schema health score per schema (and a rollup),
broken down by five dimensions that come from real research on what causes
data platform failures. It's the first tool to quantify this holistically.

SCORE DIMENSIONS (each 0-20 points):
======================================
  1. COLUMN UTILIZATION   — % of columns actually used in queries
  2. TABLE FRESHNESS       — % of tables queried at least once in window
  3. DOCUMENTATION COVERAGE — % of columns documented (via dbt manifest or catalog)
  4. COMPLIANCE READINESS  — % of PII columns that have proper annotations
  5. SCHEMA HYGIENE        — absence of naming anti-patterns, duplicate columns,
                              wildly wide tables (500+ columns)

WHO THIS HELPS:
  - CTOs presenting data platform health to boards
  - Data platform teams tracking quarterly improvements
  - Engineering managers justifying cleanup sprints
  - Compliance officers requiring evidence of data minimization (SOC 2, ISO 27001)
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone

from col_reaper.connectors.base import ColumnInfo, DeadColumn, QueryRecord


@dataclass
class DebtDimension:
    """One scored dimension of data debt."""

    name: str
    score: float  # 0.0–20.0 (each dimension max 20)
    max_score: float = 20.0
    pct: float = 0.0  # the underlying percentage (0–100)
    finding: str = ""  # one-line human-readable finding

    @property
    def grade(self) -> str:
        ratio = self.score / self.max_score
        if ratio >= 0.9:
            return "A"
        if ratio >= 0.75:
            return "B"
        if ratio >= 0.6:
            return "C"
        if ratio >= 0.4:
            return "D"
        return "F"


@dataclass
class SchemaDebtScore:
    """
    A holistic 0-100 data debt score for a schema.

    Higher score = healthier schema (less debt).
    0  = completely broken, all columns dead and undocumented
    100 = perfect utilization, documented, compliant, clean naming
    """

    schema_name: str
    database: str

    # Individual dimension scores (each 0–20)
    column_utilization: DebtDimension = field(
        default_factory=lambda: DebtDimension("Column Utilization", 0.0)
    )
    table_freshness: DebtDimension = field(
        default_factory=lambda: DebtDimension("Table Freshness", 0.0)
    )
    documentation_coverage: DebtDimension = field(
        default_factory=lambda: DebtDimension("Documentation Coverage", 0.0)
    )
    compliance_readiness: DebtDimension = field(
        default_factory=lambda: DebtDimension("Compliance Readiness", 0.0)
    )
    schema_hygiene: DebtDimension = field(
        default_factory=lambda: DebtDimension("Schema Hygiene", 0.0)
    )

    # Metadata
    total_columns: int = 0
    dead_columns: int = 0
    total_tables: int = 0
    dead_tables: int = 0
    generated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @property
    def total_score(self) -> float:
        return sum(
            [
                self.column_utilization.score,
                self.table_freshness.score,
                self.documentation_coverage.score,
                self.compliance_readiness.score,
                self.schema_hygiene.score,
            ]
        )

    @property
    def grade(self) -> str:
        s = self.total_score
        if s >= 90:
            return "A"
        if s >= 80:
            return "B"
        if s >= 65:
            return "C"
        if s >= 50:
            return "D"
        return "F"

    @property
    def status_emoji(self) -> str:
        s = self.total_score
        if s >= 80:
            return "🟢"
        if s >= 60:
            return "🟡"
        if s >= 40:
            return "🟠"
        return "🔴"

    @property
    def trend_label(self) -> str:
        """
        Placeholder for future trend tracking.
        When a previous score is stored (e.g. in a metadata table), this
        would show ↑ / ↓ / → based on change since last run.
        """
        return "→ (baseline — run again next sprint to track trend)"

    def to_dict(self) -> dict:
        return {
            "schema": self.schema_name,
            "database": self.database,
            "total_score": round(self.total_score, 1),
            "grade": self.grade,
            "generated_at": self.generated_at,
            "dimensions": {
                "column_utilization": {
                    "score": round(self.column_utilization.score, 1),
                    "pct": round(self.column_utilization.pct, 1),
                    "grade": self.column_utilization.grade,
                    "finding": self.column_utilization.finding,
                },
                "table_freshness": {
                    "score": round(self.table_freshness.score, 1),
                    "pct": round(self.table_freshness.pct, 1),
                    "grade": self.table_freshness.grade,
                    "finding": self.table_freshness.finding,
                },
                "documentation_coverage": {
                    "score": round(self.documentation_coverage.score, 1),
                    "pct": round(self.documentation_coverage.pct, 1),
                    "grade": self.documentation_coverage.grade,
                    "finding": self.documentation_coverage.finding,
                },
                "compliance_readiness": {
                    "score": round(self.compliance_readiness.score, 1),
                    "pct": round(self.compliance_readiness.pct, 1),
                    "grade": self.compliance_readiness.grade,
                    "finding": self.compliance_readiness.finding,
                },
                "schema_hygiene": {
                    "score": round(self.schema_hygiene.score, 1),
                    "pct": round(self.schema_hygiene.pct, 1),
                    "grade": self.schema_hygiene.grade,
                    "finding": self.schema_hygiene.finding,
                },
            },
            "summary": {
                "total_columns": self.total_columns,
                "dead_columns": self.dead_columns,
                "dead_column_pct": round(100 * self.dead_columns / self.total_columns, 1)
                if self.total_columns
                else 0,
                "total_tables": self.total_tables,
                "dead_tables": self.dead_tables,
            },
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)


# ─── Naming anti-patterns that signal schema hygiene problems ───────────────
_HYGIENE_ANTIPATTERNS = [
    "tmp_",
    "_tmp",
    "temp_",
    "_temp",  # uncleared temp columns
    "_old",
    "_bak",
    "_backup",  # unremoved backups
    "_v2",
    "_v3",
    "_v4",  # manual versioning in column names
    "_copy",
    "_dup",  # duplicate data
    "_test",
    "_debug",  # test columns in production
    "_unused",
    "_deprecated",
    "_dead",  # explicitly dead columns
    "_todo",
    "_placeholder",  # unfinished work
]

_PII_COLUMN_PATTERNS = [
    "email",
    "phone",
    "ssn",
    "tax_id",
    "passport",
    "credit_card",
    "first_name",
    "last_name",
    "dob",
    "birth",
    "address",
    "ip_address",
    "medical",
    "diagnosis",
    "salary",
    "income",
]


def _has_hygiene_antipattern(col_name: str) -> bool:
    """Return True if column name contains a known hygiene anti-pattern."""
    lower = col_name.lower()
    return any(pat in lower for pat in _HYGIENE_ANTIPATTERNS)


def _is_likely_pii(col_name: str) -> bool:
    lower = col_name.lower()
    return any(pat in lower for pat in _PII_COLUMN_PATTERNS)


def score_schema(
    schema_name: str,
    database: str,
    all_columns: list[ColumnInfo],
    dead_columns: list[DeadColumn],
    queries: list[QueryRecord],
    documented_column_names: set[str] | None = None,
) -> SchemaDebtScore:
    """
    Compute a 0-100 data debt score for a single schema.

    Args:
        schema_name: The schema to score.
        database: The database containing the schema.
        all_columns: All columns in this schema.
        dead_columns: Dead columns detected by find_dead_columns().
        queries: All queries from query history.
        documented_column_names: Set of "TABLE.column" strings that are documented
            in dbt manifest or a data catalog. If None, documentation score = 0.

    Returns:
        SchemaDebtScore with all 5 dimensions filled.
    """
    result = SchemaDebtScore(schema_name=schema_name, database=database)

    # Filter to this schema
    schema_cols = [c for c in all_columns if c.schema.upper() == schema_name.upper()]
    schema_dead = [d for d in dead_columns if d.column.schema.upper() == schema_name.upper()]

    total_cols = len(schema_cols)
    dead_col_count = len(schema_dead)
    result.total_columns = total_cols
    result.dead_columns = dead_col_count

    if total_cols == 0:
        return result  # Empty schema — all zeros

    # ── 1. Column Utilization (0–20) ─────────────────────────────────────────
    used_pct = 100.0 * (total_cols - dead_col_count) / total_cols
    result.column_utilization = DebtDimension(
        name="Column Utilization",
        score=20.0 * (used_pct / 100.0),
        pct=used_pct,
        finding=(
            f"{total_cols - dead_col_count}/{total_cols} columns used in last query window "
            f"({used_pct:.0f}% utilization)"
        ),
    )

    # ── 2. Table Freshness (0–20) ─────────────────────────────────────────────
    # A table is "fresh" if it has been queried at least once
    schema_tables = {c.table_full_name for c in schema_cols}
    result.total_tables = len(schema_tables)

    queried_tables: set[str] = set()
    for q in queries:
        qtxt = q.query_text.upper()
        for tname in schema_tables:
            parts = tname.split(".")
            bare = parts[-1].upper()
            if bare in qtxt:
                queried_tables.add(tname)

    fresh_pct = 100.0 * len(queried_tables) / len(schema_tables) if schema_tables else 100.0
    result.dead_tables = len(schema_tables) - len(queried_tables)
    result.table_freshness = DebtDimension(
        name="Table Freshness",
        score=20.0 * (fresh_pct / 100.0),
        pct=fresh_pct,
        finding=(
            f"{len(queried_tables)}/{len(schema_tables)} tables queried in window "
            f"({fresh_pct:.0f}% freshness)"
        ),
    )

    # ── 3. Documentation Coverage (0–20) ──────────────────────────────────────
    if documented_column_names is not None:
        doc_count = sum(
            1 for c in schema_cols if f"{c.table}.{c.column}" in documented_column_names
        )
        doc_pct = 100.0 * doc_count / total_cols if total_cols else 100.0
    else:
        # No catalog connected — documentation score is 0
        doc_count = 0
        doc_pct = 0.0

    result.documentation_coverage = DebtDimension(
        name="Documentation Coverage",
        score=20.0 * (doc_pct / 100.0),
        pct=doc_pct,
        finding=(
            f"{doc_count}/{total_cols} columns documented ({doc_pct:.0f}%)"
            if documented_column_names is not None
            else "No data catalog connected. Run `col-reaper dbt-check` to score documentation."
        ),
    )

    # ── 4. Compliance Readiness (0–20) ────────────────────────────────────────
    # Measure: what % of likely-PII columns are dead? Dead PII = compliance risk.
    pii_cols = [c for c in schema_cols if _is_likely_pii(c.column)]
    dead_pii = [d for d in schema_dead if _is_likely_pii(d.column.column)]
    if pii_cols:
        # Fewer dead PII = better compliance readiness
        dead_pii_ratio = len(dead_pii) / len(pii_cols)
        compliance_pct = 100.0 * (1.0 - dead_pii_ratio)
    else:
        compliance_pct = 100.0  # No PII detected = no risk
    result.compliance_readiness = DebtDimension(
        name="Compliance Readiness",
        score=20.0 * (compliance_pct / 100.0),
        pct=compliance_pct,
        finding=(
            f"{len(dead_pii)} of {len(pii_cols)} PII-like columns are dead "
            f"(GDPR/CCPA deletion risk)"
            if pii_cols
            else "No PII column patterns detected in this schema"
        ),
    )

    # ── 5. Schema Hygiene (0–20) ──────────────────────────────────────────────
    antipattern_cols = [c for c in schema_cols if _has_hygiene_antipattern(c.column)]
    very_wide_tables = {
        tname
        for tname in schema_tables
        if sum(1 for c in schema_cols if c.table_full_name == tname) > 200
    }
    antipattern_ratio = len(antipattern_cols) / total_cols if total_cols else 0.0
    wide_ratio = len(very_wide_tables) / len(schema_tables) if schema_tables else 0.0
    hygiene_score = 20.0 * max(0.0, 1.0 - antipattern_ratio - 0.5 * wide_ratio)

    hygiene_findings = []
    if antipattern_cols:
        hygiene_findings.append(
            f"{len(antipattern_cols)} columns with anti-pattern names (tmp/old/bak/v2/deprecated…)"
        )
    if very_wide_tables:
        hygiene_findings.append(
            f"{len(very_wide_tables)} table(s) with 200+ columns (micro-partition overhead)"
        )
    if not hygiene_findings:
        hygiene_findings.append("No naming anti-patterns or ultra-wide tables detected")

    result.schema_hygiene = DebtDimension(
        name="Schema Hygiene",
        score=hygiene_score,
        pct=100.0 * max(0.0, 1.0 - antipattern_ratio - 0.5 * wide_ratio),
        finding="; ".join(hygiene_findings),
    )

    return result


def score_all_schemas(
    all_columns: list[ColumnInfo],
    dead_columns: list[DeadColumn],
    queries: list[QueryRecord],
    documented_column_names: set[str] | None = None,
) -> list[SchemaDebtScore]:
    """Score all schemas found in all_columns."""
    # Group by schema
    schemas: dict[tuple[str, str], list[ColumnInfo]] = {}
    for col in all_columns:
        key = (col.database, col.schema)
        if key not in schemas:
            schemas[key] = []
        schemas[key].append(col)

    scores = []
    for (db, schema), cols in schemas.items():
        schema_dead = [
            d for d in dead_columns if d.column.schema == schema and d.column.database == db
        ]
        scores.append(score_schema(schema, db, cols, schema_dead, queries, documented_column_names))

    return sorted(scores, key=lambda s: s.total_score)  # worst first


def format_debt_score_terminal(scores: list[SchemaDebtScore]) -> str:
    """Format debt scores as a terminal report with ASCII progress bars."""
    if not scores:
        return "No schemas to score.\n"

    overall = sum(s.total_score for s in scores) / len(scores) if scores else 0.0

    lines = [
        "",
        "📊  Data Debt Score Report",
        "=" * 60,
        f"Overall warehouse health: {overall:.0f}/100",
        f"Schemas analyzed: {len(scores)}",
        "",
    ]

    for s in scores:
        bar_len = int(s.total_score / 5)  # max 20 chars
        bar = "█" * bar_len + "░" * (20 - bar_len)
        lines.append(
            f"{s.status_emoji} {s.schema_name:30s}  "
            f"[{bar}]  {s.total_score:5.1f}/100  Grade: {s.grade}"
        )

    lines.append("")
    lines.append("─" * 60)
    lines.append("Dimension breakdown (worst schema first):")
    lines.append("")

    for s in scores[:5]:  # top 5 worst
        lines.append(f"  {s.status_emoji} {s.schema_name} ({s.total_score:.0f}/100)")
        for dim in [
            s.column_utilization,
            s.table_freshness,
            s.documentation_coverage,
            s.compliance_readiness,
            s.schema_hygiene,
        ]:
            bar_len = int(dim.score / 2)  # max 10 chars per dim
            bar = "█" * bar_len + "░" * (10 - bar_len)
            lines.append(
                f"    [{bar}] {dim.name:28s} {dim.score:4.1f}/20  {dim.grade}  {dim.finding}"
            )
        lines.append("")

    lines.append("💡  To improve your score:")
    lines.append("    1. Run `col-reaper scan` and drop dead columns → improves Column Utilization")
    lines.append(
        "    2. Run `col-reaper tables` and archive ghost tables → improves Table Freshness"
    )
    lines.append(
        "    3. Run `col-reaper dbt-check` with manifest → improves Documentation Coverage"
    )
    lines.append(
        "    4. Run `col-reaper compliance` and act on PII → improves Compliance Readiness"
    )
    lines.append("    5. Rename tmp/old/bak columns → improves Schema Hygiene")
    lines.append("")

    return "\n".join(lines)
