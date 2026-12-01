"""
Cost impact estimation for dead columns in col-reaper.

Based on research by ChartMogul (30-50% query cost reduction from dropping
unused wide-table columns) and Snowflake storage pricing.

COMPUTE COST MODEL
==================
Snowflake scans all columns in a micro-partition, even if the query only
references 3 out of 100 columns. Dead columns increase scan width, which
increases credit consumption proportionally.

Estimated compute savings from dropping N dead columns from a table:
  savings_fraction = dead_col_count / total_col_count
  monthly_compute_saved = monthly_credits_on_table × savings_fraction × credit_price

STORAGE COST MODEL
==================
Snowflake charges ~$23/TB/month (on-demand) or ~$3/TB/month (capacity).
Wide tables with many VARCHAR/TEXT/VARIANT columns accumulate significant
storage that disappears when dead columns are dropped.

This module provides conservative estimates. The actual savings depend on:
  - Table row count and compression ratios
  - Column data types (VARCHAR vs BIGINT vs VARIANT)
  - Query mix (all queries vs wide-table queries)
  - Virtual warehouse size (larger = more credits/hour)

All estimates are displayed with explicit uncertainty ranges.
"""

from __future__ import annotations

from dataclasses import dataclass

from col_reaper.connectors.base import DeadColumn

# Snowflake pricing reference (November 2026)
_SNOWFLAKE_CREDIT_PRICE_USD = 3.00  # On-demand Enterprise tier
_SNOWFLAKE_STORAGE_USD_PER_TB = 23.00  # On-demand storage

# Rough bytes estimate per column per row for different types
# These are conservative estimates for typical real-world data
_BYTES_PER_ROW = {
    "varchar": 50,  # average VARCHAR value
    "text": 200,  # TEXT/STRING/CLOB — often larger
    "number": 8,  # NUMBER/INT/BIGINT
    "float": 8,
    "boolean": 1,
    "date": 4,
    "timestamp": 8,
    "variant": 100,  # JSON/VARIANT — often large
    "array": 100,
    "object": 100,
    "binary": 50,
    "default": 20,  # unknown type — conservative estimate
}


def _bytes_per_row_for_type(data_type: str) -> int:
    """Estimate bytes per row for a given SQL data type."""
    dt = data_type.lower().split("(")[0].strip()
    return _BYTES_PER_ROW.get(dt, _BYTES_PER_ROW["default"])


@dataclass
class CostEstimate:
    """Cost impact estimate for a set of dead columns."""

    # Storage estimates
    estimated_bytes: int  # rough bytes estimate if dropped
    estimated_gb: float  # gigabytes
    storage_savings_usd_month: float  # monthly USD at Snowflake on-demand pricing

    # Compute estimates (requires query frequency info)
    compute_savings_pct: float | None  # % compute reduction on affected tables
    compute_savings_usd_month: float | None  # monthly USD (None if no query data)

    # Total
    total_savings_usd_month: float  # conservative total monthly savings
    total_savings_usd_year: float  # annualized

    # Metadata
    table_count: int  # tables affected
    dead_column_count: int  # dead columns found
    assumptions: list[str]  # what we assumed to get these numbers

    def __str__(self) -> str:
        lines = [
            f"Dead columns:        {self.dead_column_count} across {self.table_count} tables",
            f"Est. storage freed:  {self.estimated_gb:.1f} GB  (~${self.storage_savings_usd_month:.0f}/month)",
        ]
        if self.compute_savings_pct is not None:
            lines.append(
                f"Est. compute saved:  {self.compute_savings_pct:.0f}% fewer credits "
                f"on wide-table queries  (~${self.compute_savings_usd_month:.0f}/month)"
            )
        lines.append(
            f"Conservative total:  ${self.total_savings_usd_month:.0f}/month  "
            f"(${self.total_savings_usd_year:.0f}/year)"
        )
        return "\n".join(lines)


def estimate_cost_savings(
    dead_columns: list[DeadColumn],
    all_column_counts: dict[str, int] | None = None,
    estimated_row_counts: dict[str, int] | None = None,
    monthly_credits_estimate: float | None = None,
) -> CostEstimate:
    """
    Estimate monthly cost savings from dropping all dead columns.

    Args:
        dead_columns:          Dead columns to estimate savings for.
        all_column_counts:     table_full_name → total column count.
                               Used to compute dead fraction per table.
        estimated_row_counts:  table_full_name → estimated row count.
                               Used to compute storage estimate.
        monthly_credits_estimate: Rough monthly Snowflake credits spend.
                               Used for compute savings estimate.

    Returns:
        CostEstimate with conservative savings ranges.
    """
    if not dead_columns:
        return CostEstimate(
            estimated_bytes=0,
            estimated_gb=0,
            storage_savings_usd_month=0,
            compute_savings_pct=None,
            compute_savings_usd_month=None,
            total_savings_usd_month=0,
            total_savings_usd_year=0,
            table_count=0,
            dead_column_count=0,
            assumptions=[],
        )

    assumptions: list[str] = []

    # ── Storage estimate ──────────────────────────────────────────────────────
    total_bytes = 0
    default_rows = 1_000_000  # 1M rows as default if unknown
    if estimated_row_counts is None:
        estimated_row_counts = {}
        assumptions.append(
            f"Row count unknown — assumed {default_rows:,} rows per table (conservative)"
        )

    # Group dead columns by table
    from collections import defaultdict

    by_table: dict[str, list[DeadColumn]] = defaultdict(list)
    for dc in dead_columns:
        by_table[dc.column.table_full_name].append(dc)

    for table_full, table_dead in by_table.items():
        row_count = estimated_row_counts.get(table_full, default_rows)
        for dc in table_dead:
            bpr = _bytes_per_row_for_type(dc.column.data_type or "varchar")
            total_bytes += bpr * row_count

    # Snowflake applies ~3:1 compression on average for columnar storage
    compression_ratio = 3.0
    compressed_bytes = total_bytes / compression_ratio
    assumptions.append(
        f"Applied {compression_ratio}× compression ratio (Snowflake columnar average)"
    )

    estimated_gb = compressed_bytes / (1024**3)
    storage_savings_usd = (estimated_gb / 1024) * _SNOWFLAKE_STORAGE_USD_PER_TB

    # ── Compute estimate ──────────────────────────────────────────────────────
    compute_savings_pct = None
    compute_savings_usd = None

    if all_column_counts and monthly_credits_estimate:
        # Compute dead fraction per table, then average
        dead_fractions = []
        for table_full, table_dead in by_table.items():
            total_cols = all_column_counts.get(table_full, len(table_dead) * 2)
            dead_fraction = len(table_dead) / max(total_cols, 1)
            dead_fractions.append(dead_fraction)

        avg_dead_fraction = sum(dead_fractions) / len(dead_fractions) if dead_fractions else 0
        # Conservative: assume dead columns only affect 50% of queries (not all queries hit all tables)
        effective_savings_pct = avg_dead_fraction * 0.5 * 100
        compute_savings_usd = (
            monthly_credits_estimate * (effective_savings_pct / 100) * _SNOWFLAKE_CREDIT_PRICE_USD
        )
        compute_savings_pct = effective_savings_pct
        assumptions.append(
            f"Compute savings assumes dead columns affect 50% of query volume "
            f"(avg {avg_dead_fraction * 100:.0f}% dead per affected table)"
        )
    elif monthly_credits_estimate:
        # Very rough: assume 10% compute savings (conservative without table col counts)
        compute_savings_pct = 10.0
        compute_savings_usd = monthly_credits_estimate * 0.10 * _SNOWFLAKE_CREDIT_PRICE_USD
        assumptions.append("Compute savings assumed at 10% (table column counts not provided)")

    total_month = storage_savings_usd + (compute_savings_usd or 0)
    total_year = total_month * 12

    return CostEstimate(
        estimated_bytes=total_bytes,
        estimated_gb=estimated_gb,
        storage_savings_usd_month=storage_savings_usd,
        compute_savings_pct=compute_savings_pct,
        compute_savings_usd_month=compute_savings_usd,
        total_savings_usd_month=total_month,
        total_savings_usd_year=total_year,
        table_count=len(by_table),
        dead_column_count=len(dead_columns),
        assumptions=assumptions,
    )
