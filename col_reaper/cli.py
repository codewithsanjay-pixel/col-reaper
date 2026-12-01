"""
col-reaper CLI

Commands:
  col-reaper scan    — scan a warehouse for dead columns
  col-reaper demo    — run a demo scan on synthetic data (no credentials needed)
  col-reaper version — print the version
"""

from __future__ import annotations

import sys
import time
from typing import Optional

import click

from col_reaper import __version__


WAREHOUSES = ["snowflake", "bigquery"]
FORMATS = ["terminal", "json", "markdown", "sql", "html"]
CONFIDENCE_LEVELS = ["low", "medium", "high"]


def _build_snowflake_connector(
    account: Optional[str],
    user: Optional[str],
    password: Optional[str],
    database: Optional[str],
    warehouse: Optional[str],
    role: Optional[str],
    schema: Optional[str],
):
    """Instantiate a SnowflakeConnector from CLI args / env vars."""
    from col_reaper.connectors.snowflake import SnowflakeConnector

    return SnowflakeConnector(
        account=account,
        user=user,
        password=password,
        database=database,
        warehouse=warehouse,
        role=role,
        schema=schema,
    )


def _build_bigquery_connector(
    project: Optional[str],
    dataset: Optional[str],
    credentials: Optional[str],
    region: Optional[str],
):
    """Instantiate a BigQueryConnector from CLI args / env vars."""
    from col_reaper.connectors.bigquery import BigQueryConnector

    return BigQueryConnector(
        project=project,
        dataset=dataset,
        credentials_path=credentials,
        region=region,
    )


@click.group()
@click.version_option(version=__version__, prog_name="col-reaper")
def main():
    """
    ⚰  col-reaper — find dead columns in your data warehouse.

    Dead columns are schema columns that nobody has queried recently.
    Dropping them reduces costs, speeds up scans, and cleans up your schema.

    \b
    Quick start (no credentials needed):
      col-reaper demo

    \b
    Snowflake:
      export SNOWFLAKE_ACCOUNT=xy12345.us-east-1
      export SNOWFLAKE_USER=col_reaper_svc
      export SNOWFLAKE_PASSWORD=...
      export SNOWFLAKE_DATABASE=ANALYTICS
      export SNOWFLAKE_WAREHOUSE=COMPUTE_WH
      col-reaper scan --warehouse snowflake --days 90

    \b
    BigQuery:
      export GOOGLE_CLOUD_PROJECT=my-gcp-project
      col-reaper scan --warehouse bigquery --days 90
    """


@main.command()
@click.option(
    "--warehouse", "-w",
    type=click.Choice(WAREHOUSES, case_sensitive=False),
    required=True,
    help="Warehouse to scan.",
)
@click.option(
    "--days", "-d",
    default=90,
    show_default=True,
    help="Look back this many days in query history.",
)
@click.option(
    "--format", "-f", "fmt",
    type=click.Choice(FORMATS, case_sensitive=False),
    default="terminal",
    show_default=True,
    help="Output format.",
)
@click.option(
    "--output", "-o",
    default=None,
    help="Write output to this file instead of stdout.",
)
@click.option(
    "--database",
    default=None,
    envvar="SNOWFLAKE_DATABASE",
    help="Database / BQ project to scan. Can also be set via env var.",
)
@click.option(
    "--schema",
    default=None,
    help="Limit scan to a single schema / BQ dataset.",
)
@click.option(
    "--exclude-column",
    "exclude_columns",
    multiple=True,
    help="Skip columns whose name contains this substring. Repeatable.",
)
@click.option(
    "--exclude-table",
    "exclude_tables",
    multiple=True,
    help="Skip this table entirely. Repeatable.",
)
@click.option(
    "--exclude-schema",
    "exclude_schemas",
    multiple=True,
    help="Skip this schema entirely. Repeatable.",
)
@click.option(
    "--min-confidence",
    type=click.Choice(CONFIDENCE_LEVELS, case_sensitive=False),
    default="low",
    show_default=True,
    help=(
        "Only show dead columns at or above this confidence level. "
        "'high' = specific column names only; "
        "'medium' = short names included; "
        "'low' = all columns including 'id', 'name', etc."
    ),
)
@click.option(
    "--limit",
    default=None,
    type=int,
    help="Cap the number of dead columns shown (useful for first exploration).",
)
@click.option(
    "--fail-on-found",
    is_flag=True,
    default=False,
    help="Exit with code 1 if any dead columns are found (useful in CI).",
)
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help=(
        "Report dead columns but do NOT generate DROP statements. "
        "Outputs deprecation COMMENTs instead — safe for review before action."
    ),
)
# Snowflake-specific options (hidden — set via env vars in production)
@click.option("--sf-account", default=None, envvar="SNOWFLAKE_ACCOUNT", hidden=True)
@click.option("--sf-user", default=None, envvar="SNOWFLAKE_USER", hidden=True)
@click.option("--sf-password", default=None, envvar="SNOWFLAKE_PASSWORD", hidden=True)
@click.option("--sf-warehouse", default=None, envvar="SNOWFLAKE_WAREHOUSE", hidden=True)
@click.option("--sf-role", default=None, envvar="SNOWFLAKE_ROLE", hidden=True)
# BigQuery-specific options
@click.option("--bq-project", default=None, envvar="GOOGLE_CLOUD_PROJECT", hidden=True)
@click.option("--bq-dataset", default=None, envvar="BIGQUERY_DATASET", hidden=True)
@click.option("--bq-credentials", default=None, envvar="GOOGLE_APPLICATION_CREDENTIALS", hidden=True)
@click.option("--bq-region", default=None, envvar="BIGQUERY_REGION", hidden=True,
              help="BigQuery region for JOBS_BY_PROJECT (default: us). Set to 'eu' for EU projects.")
def scan(
    warehouse,
    days,
    fmt,
    output,
    database,
    schema,
    exclude_columns,
    exclude_tables,
    exclude_schemas,
    min_confidence,
    limit,
    fail_on_found,
    dry_run,
    sf_account,
    sf_user,
    sf_password,
    sf_warehouse,
    sf_role,
    bq_project,
    bq_dataset,
    bq_credentials,
    bq_region,
):
    """
    Scan a warehouse for columns that nobody has queried recently.

    \b
    Examples:
      col-reaper scan --warehouse snowflake --days 90
      col-reaper scan --warehouse bigquery --days 60 --format json
      col-reaper scan --warehouse snowflake --format sql --output cleanup.sql
      col-reaper scan --warehouse snowflake --dry-run --format sql
      col-reaper scan --warehouse snowflake --min-confidence high
      col-reaper scan --warehouse snowflake --exclude-schema STAGING --fail-on-found
    """
    from col_reaper.analyzer import find_dead_columns
    from col_reaper.reporter import render

    t_start = time.monotonic()

    if dry_run:
        click.echo(
            "⚠️   DRY RUN — no DROP statements will be generated. "
            "Review the report before taking any action.",
            err=True,
        )

    # ── build connector ──────────────────────────────────────────────────────
    try:
        if warehouse.lower() == "snowflake":
            connector = _build_snowflake_connector(
                account=sf_account,
                user=sf_user,
                password=sf_password,
                database=database,
                warehouse=sf_warehouse,
                role=sf_role,
                schema=schema,
            )
        else:  # bigquery
            connector = _build_bigquery_connector(
                project=bq_project or database,
                dataset=bq_dataset or schema,
                credentials=bq_credentials,
                region=bq_region,
            )
    except (ImportError, ValueError) as exc:
        click.echo(f"\n❌  {exc}\n", err=True)
        sys.exit(1)

    # ── test connection ───────────────────────────────────────────────────────
    try:
        click.echo(f"🔌  Connecting to {warehouse}…", err=True)
        connector.test_connection()
        click.echo("✓   Connected.", err=True)
    except Exception as exc:
        click.echo(f"\n❌  Could not connect to {warehouse}:\n    {exc}\n", err=True)
        sys.exit(1)

    # ── fetch schema columns ──────────────────────────────────────────────────
    try:
        click.echo("📋  Fetching schema columns…", err=True)
        columns = connector.get_columns(database=database, schema=schema)
        click.echo(f"✓   Found {len(columns):,} columns.", err=True)
    except (ValueError, RuntimeError, Exception) as exc:
        click.echo(f"\n❌  Failed to fetch columns:\n    {exc}\n", err=True)
        sys.exit(1)

    if not columns:
        click.echo("⚠️   No columns found. Check your --database / --schema filters.", err=True)
        sys.exit(0)

    # ── fetch query history ───────────────────────────────────────────────────
    try:
        click.echo(f"🔍  Fetching query history (last {days} days)…", err=True)
        queries = connector.get_query_history(since_days=days, database=database)
        click.echo(f"✓   Loaded {len(queries):,} queries.", err=True)
    except Exception as exc:
        click.echo(f"\n❌  Failed to fetch query history:\n    {exc}\n", err=True)
        sys.exit(1)

    # ── analyze ───────────────────────────────────────────────────────────────
    click.echo("⚰   Analyzing dead columns…", err=True)
    dead = find_dead_columns(
        columns=columns,
        queries=queries,
        since_days=days,
        exclude_columns=list(exclude_columns),
        exclude_tables=list(exclude_tables),
        exclude_schemas=list(exclude_schemas),
        min_confidence=min_confidence,
    )

    # Surface deduplication stats from analyzer
    unique_parsed = getattr(dead, 'unique_queries_parsed', len(queries))
    total_queries = getattr(dead, 'total_queries', len(queries))
    star_count = getattr(dead, 'star_select_count', 0)
    dedup_savings = total_queries - unique_parsed

    t_elapsed = time.monotonic() - t_start

    click.echo(
        f"✓   Analysis complete in {t_elapsed:.1f}s. "
        f"{len(dead):,} dead column(s) found out of {len(columns):,} total.",
        err=True,
    )
    if dedup_savings > 0:
        click.echo(
            f"    (Parsed {unique_parsed:,} unique queries; "
            f"skipped {dedup_savings:,} duplicates — "
            f"{100*dedup_savings//total_queries}% dedup savings)",
            err=True,
        )
    if star_count > 0:
        click.echo(
            f"⚠️   {star_count:,} queries used SELECT * — column-level access "
            f"inside those queries cannot be confirmed. "
            f"Results may include false positives for tables queried via SELECT *.",
            err=True,
        )

    # Apply --limit
    if limit is not None and len(dead) > limit:
        click.echo(
            f"⚠️   Showing first {limit} dead columns (--limit {limit}). "
            f"Remove --limit to see all {len(dead):,}.",
            err=True,
        )
        dead = dead[:limit]
        # Preserve attributes on the sliced list
        dead_obj = dead  # list slice loses attributes — that's fine, we already echoed them

    # ── render output ─────────────────────────────────────────────────────────
    if output:
        with open(output, "w", encoding="utf-8") as f:
            render(dead, days, warehouse, fmt=fmt, out=f, dry_run=dry_run)
        click.echo(f"📄  Report written to {output}", err=True)
    else:
        render(dead, days, warehouse, fmt=fmt, dry_run=dry_run)

    # ── CI exit code ──────────────────────────────────────────────────────────
    if fail_on_found and dead:
        sys.exit(1)


@main.command()
@click.option(
    "--format", "-f", "fmt",
    type=click.Choice(FORMATS, case_sensitive=False),
    default="terminal",
    show_default=True,
    help="Output format.",
)
@click.option(
    "--output", "-o",
    default=None,
    help="Write output to this file instead of stdout.",
)
@click.option(
    "--min-confidence",
    type=click.Choice(CONFIDENCE_LEVELS, case_sensitive=False),
    default="low",
    show_default=True,
    help="Only show dead columns at or above this confidence level.",
)
def demo(fmt, output, min_confidence):
    """
    Run col-reaper on synthetic sample data — no warehouse credentials needed.

    This is the fastest way to understand what col-reaper does. It simulates
    scanning a small e-commerce database with realistic dead columns.

    \b
    Examples:
      col-reaper demo
      col-reaper demo --format json
      col-reaper demo --format html --output demo_report.html
      col-reaper demo --format sql
      col-reaper demo --min-confidence high
    """
    from col_reaper.demo import run_demo
    from col_reaper.reporter import render

    click.echo("🎭  Running col-reaper demo on synthetic data…", err=True)
    dead, total_columns = run_demo(min_confidence=min_confidence)
    click.echo(
        f"✓   Demo complete. {len(dead):,} dead column(s) found out of {total_columns:,} total.",
        err=True,
    )

    if output:
        with open(output, "w", encoding="utf-8") as f:
            render(dead, 90, "demo (synthetic)", fmt=fmt, out=f, dry_run=False)
        click.echo(f"📄  Demo report written to {output}", err=True)
    else:
        render(dead, 90, "demo (synthetic)", fmt=fmt, dry_run=False)


@main.command()
def version():
    """Print the col-reaper version."""
    click.echo(f"col-reaper {__version__}")


if __name__ == "__main__":
    main()
