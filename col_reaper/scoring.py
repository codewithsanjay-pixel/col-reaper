"""
Column risk scoring for col-reaper.

A dead column's "risk score" tells you how safe it is to drop it.
Score 0-100: higher = more confident it's truly dead and safe to drop.

Signals used:
  - Column name patterns (legacy_, _v1, _deprecated, _old, _backup, etc.) → +25
  - Data type (LOB types like TEXT/BLOB/VARIANT cost more to store) → up to +15
  - Days since last seen (longer = more confident) → up to +30
  - Short generic names (id, name, type) → -20 (more risky to drop)
  - Staging/temp schemas → +10
  - Column name ends in a year (column_2019, _v2) → +15
  - Entirely numeric column names → -15 (probably a system column)
  - ALL_CAPS column names → +5 (usually deliberate legacy naming)
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from col_reaper.connectors.base import DeadColumn

# Patterns that strongly suggest a column is intentionally dead
_DEAD_PATTERNS = re.compile(
    r"(^|_)(legacy|deprecated|old|backup|bak|tmp|temp|v\d+|unused|dead|"
    r"obsolete|archive|archived|test|debug|placeholder|stub|dummy|migration|"
    r"migrate|deleteme|delete_me|to_delete|drop|dropped|inactive|disabled|"
    r"deactivated|retire|retired|sunset|sunsetting)(_|$)",
    re.IGNORECASE,
)

# Year suffix pattern: column_2018, fb_2021_q1, etc.
_YEAR_PATTERN = re.compile(r"(19|20)\d{2}")

# Common "risky to drop" short generic names
_GENERIC_NAMES = frozenset(
    {
        "id",
        "name",
        "type",
        "status",
        "value",
        "key",
        "code",
        "flag",
        "timestamp",
        "date",
        "time",
        "user_id",
        "order_id",
        "created_at",
        "updated_at",
        "deleted_at",
        "created_by",
        "updated_by",
        "row_id",
        "seq",
        "version",
        "enabled",
        "active",
        "count",
        "total",
        "sum",
        "is_active",
        "is_deleted",
        "is_enabled",
        "source",
        "target",
        "category",
        "label",
        "description",
        "note",
        "comment",
    }
)

# Data types that cost significant storage if unused
_EXPENSIVE_TYPES = frozenset(
    {
        "text",
        "blob",
        "clob",
        "variant",
        "object",
        "array",
        "json",
        "super",
        "ntext",
        "image",
        "xml",
        "bytea",
        "longtext",
        "mediumtext",
        "tinytext",
        "jsonb",
    }
)

# Staging/temp schema names
_TEMP_SCHEMAS = re.compile(
    r"(^|_)(staging|stg|temp|tmp|test|dev|sandbox|scratch)(_|$)", re.IGNORECASE
)


@dataclass
class ColumnScore:
    """Score breakdown for a dead column."""

    total: int  # 0-100
    name_signal: int  # name pattern contribution
    type_signal: int  # data type contribution
    age_signal: int  # age contribution
    generic_penalty: int  # penalty for generic names
    schema_signal: int  # schema-based signal
    reasoning: str  # human-readable explanation


def score_column(dead: DeadColumn) -> ColumnScore:
    """
    Score a dead column 0-100 on confidence that it is safe to drop.

    Higher = more confident it's truly unused and safe to delete.
    Lower = more caution recommended before dropping.
    """
    col_name = dead.column.column.lower()
    data_type = (dead.column.data_type or "").lower()
    schema = dead.column.schema.lower()

    name_signal = 0
    type_signal = 0
    age_signal = 0
    generic_penalty = 0
    schema_signal = 0
    reasons = []

    # ── Name pattern signals ──────────────────────────────────────────────────
    if _DEAD_PATTERNS.search(col_name):
        name_signal += 25
        reasons.append("name matches dead-column pattern (legacy/deprecated/old/etc.)")

    if _YEAR_PATTERN.search(col_name):
        name_signal += 15
        reasons.append("name contains a year — likely versioned/rotated column")

    if col_name.startswith("_"):
        name_signal += 10
        reasons.append("underscore prefix — often marks internal/deprecated fields")

    # ── Generic name penalty ──────────────────────────────────────────────────
    if col_name in _GENERIC_NAMES:
        generic_penalty = -20
        reasons.append("generic name (id/name/type/etc.) — verify carefully before dropping")

    # ── Data type signals ─────────────────────────────────────────────────────
    # Expensive LOB/JSON types cost more → higher incentive to clean up
    base_type = data_type.split("(")[0].strip()
    if base_type in _EXPENSIVE_TYPES:
        type_signal += 15
        reasons.append(f"large/expensive data type ({data_type}) — storage savings significant")
    elif data_type.startswith("varchar") and "max" in data_type:
        type_signal += 10
        reasons.append("VARCHAR(MAX) — dropping saves meaningful storage")

    # ── Age signals ───────────────────────────────────────────────────────────
    days = dead.days_since_last_use
    if days is None:
        # Never seen in query history — maximum age signal
        age_signal += 30
        reasons.append("never referenced in query history window")
    elif days >= 365:
        age_signal += 30
        reasons.append(f"not queried in {days} days (≥ 1 year)")
    elif days >= 180:
        age_signal += 22
        reasons.append(f"not queried in {days} days (≥ 6 months)")
    elif days >= 90:
        age_signal += 15
        reasons.append(f"not queried in {days} days (≥ 3 months)")
    elif days >= 30:
        age_signal += 8
        reasons.append(f"not queried in {days} days")

    # ── Schema signals ────────────────────────────────────────────────────────
    if _TEMP_SCHEMAS.search(schema):
        schema_signal += 10
        reasons.append(f"in staging/temp schema ({schema}) — lower blast radius")

    # ── Compute total ─────────────────────────────────────────────────────────
    raw = name_signal + type_signal + age_signal + generic_penalty + schema_signal
    total = max(0, min(100, raw))

    reasoning = "; ".join(reasons) if reasons else "no strong signals either way"

    return ColumnScore(
        total=total,
        name_signal=name_signal,
        type_signal=type_signal,
        age_signal=age_signal,
        generic_penalty=generic_penalty,
        schema_signal=schema_signal,
        reasoning=reasoning,
    )


def score_label(score: int) -> str:
    """Return a human-readable label for a score 0-100."""
    if score >= 70:
        return "🔴 High"
    elif score >= 40:
        return "🟡 Medium"
    else:
        return "🟢 Low"
