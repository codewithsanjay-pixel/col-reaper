"""
col-reaper CLI

Commands:
  col-reaper scan    — scan a warehouse for dead columns
  col-reaper demo    — run a demo scan on synthetic data (no credentials needed)
  col-reaper explain — explain what col-reaper would do (dry analysis)
  col-reaper version — print the version
"""

from __future__ import annotations

import sys
import time

import click

from col_reaper import __version__

WAREHOUSES = ["snowflake", "bigquery"]
FORMATS = ["terminal", "json", "markdown", "sql", "html", "summary"]
CONFIDENCE_LEVELS = ["low", "medium", "high"]


def _build_snowflake_connector(
    account: str | None,
    user: str | None,
    password: str | None,
    database: str | None,
    warehouse: str | None,
    role: str | None,
    schema: str | None,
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
    project: str | None,
    dataset: str | None,
    credentials: str | None,
    region: str | None,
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
    "--config",
    "-c",
    default=None,
    help="Path to .col-reaper.yml config file. Defaults to auto-discovery.",
)
@click.option(
    "--warehouse",
    "-w",
    type=click.Choice(WAREHOUSES, case_sensitive=False),
    required=False,
    default=None,
    help="Warehouse to scan.",
)
@click.option(
    "--days",
    "-d",
    default=90,
    show_default=True,
    help="Look back this many days in query history.",
)
@click.option(
    "--format",
    "-f",
    "fmt",
    type=click.Choice(FORMATS, case_sensitive=False),
    default="terminal",
    show_default=True,
    help="Output format.",
)
@click.option(
    "--output",
    "-o",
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
@click.option(
    "--ignore-file",
    default=None,
    help=(
        "Path to a .col-reaper-ignore file listing columns to always skip. "
        "Auto-discovered from cwd and home dir if not specified."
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
@click.option(
    "--bq-credentials", default=None, envvar="GOOGLE_APPLICATION_CREDENTIALS", hidden=True
)
@click.option(
    "--bq-region",
    default=None,
    envvar="BIGQUERY_REGION",
    hidden=True,
    help="BigQuery region for JOBS_BY_PROJECT (default: us). Set to 'eu' for EU projects.",
)
@click.option(
    "--show-scores",
    is_flag=True,
    default=False,
    help="Show drop-safety risk scores (0-100) for each dead column.",
)
@click.option(
    "--show-pii",
    is_flag=True,
    default=False,
    help="Flag columns that may contain PII (GDPR/CCPA relevant). Shows category and confidence.",
)
@click.option(
    "--estimate-cost",
    is_flag=True,
    default=False,
    help="Estimate monthly storage + compute savings from dropping dead columns.",
)
@click.option(
    "--monthly-credits",
    default=None,
    type=float,
    help=(
        "Your monthly Snowflake credit spend. Used with --estimate-cost to compute "
        "savings estimate. Example: --monthly-credits 5000"
    ),
)
def scan(
    config,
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
    ignore_file,
    sf_account,
    sf_user,
    sf_password,
    sf_warehouse,
    sf_role,
    bq_project,
    bq_dataset,
    bq_credentials,
    bq_region,
    show_scores,
    show_pii,
    estimate_cost,
    monthly_credits,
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
    from col_reaper.config import config_path_used, load_config, merge_config_with_cli
    from col_reaper.ignore import load_ignore_file
    from col_reaper.reporter import render

    t_start = time.monotonic()

    # ── Load config file ──────────────────────────────────────────────────────
    try:
        file_config = load_config(config)
        if file_config:
            cfg_path = config or config_path_used()
            click.echo(f"📄  Loaded config from {cfg_path}", err=True)
            # Merge: CLI options take priority over config file
            cli_opts = {
                "warehouse": warehouse,
                "days": days,
                "format": fmt,
                "min_confidence": min_confidence,
                "dry_run": dry_run,
                "fail_on_found": fail_on_found,
                "exclude_schemas": list(exclude_schemas),
                "exclude_tables": list(exclude_tables),
                "exclude_columns": list(exclude_columns),
            }
            merged = merge_config_with_cli(file_config, cli_opts)
            warehouse = merged.get("warehouse", warehouse)
            days = merged.get("days", days)
            fmt = merged.get("format", fmt)
            min_confidence = merged.get("min_confidence", min_confidence)
            dry_run = merged.get("dry_run", dry_run)
            fail_on_found = merged.get("fail_on_found", fail_on_found)
            exclude_schemas = tuple(merged.get("exclude_schemas", list(exclude_schemas)))
            exclude_tables = tuple(merged.get("exclude_tables", list(exclude_tables)))
            exclude_columns = tuple(merged.get("exclude_columns", list(exclude_columns)))
    except (FileNotFoundError, ImportError) as exc:
        click.echo(f"⚠️   Config: {exc}", err=True)

    if warehouse is None:
        click.echo("❌  --warehouse is required (or set it in .col-reaper.yml).", err=True)
        sys.exit(1)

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

    # ── load ignore file ──────────────────────────────────────────────────────
    ignore_entries = load_ignore_file(ignore_file)
    if ignore_entries:
        click.echo(f"🚫  Ignoring {len(ignore_entries)} entries from ignore file.", err=True)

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
        ignore_entries=ignore_entries,
    )

    # Surface deduplication stats from analyzer
    unique_parsed = getattr(dead, "unique_queries_parsed", len(queries))
    total_queries = getattr(dead, "total_queries", len(queries))
    star_count = getattr(dead, "star_select_count", 0)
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
            f"{100 * dedup_savings // total_queries}% dedup savings)",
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

    # ── optional score display ─────────────────────────────────────────────────
    if show_scores and dead:
        from col_reaper.scoring import score_column, score_label

        click.echo("\n📊  Drop-safety risk scores:", err=True)
        scored = sorted(
            [(d, score_column(d)) for d in dead],
            key=lambda x: x[1].total,
            reverse=True,
        )
        for d, s in scored[:20]:  # top 20
            label = score_label(s.total)
            click.echo(
                f"    {label} {s.total:>3}/100  "
                f"{d.column.table}.{d.column.column}  "
                f"— {s.reasoning[:80]}",
                err=True,
            )
        if len(scored) > 20:
            click.echo(
                f"    … and {len(scored) - 20} more (run --format json for full list)", err=True
            )

    # ── PII scan ──────────────────────────────────────────────────────────────
    if show_pii and dead:
        from col_reaper.pii import detect_pii, pii_emoji

        pii_hits = []
        for d in dead:
            sig = detect_pii(d.column.column)
            if sig.is_pii:
                pii_hits.append((d, sig))

        if pii_hits:
            click.echo(
                f"\n🔐  PII WARNING — {len(pii_hits)} dead column(s) may contain personal data:",
                err=True,
            )
            for d, sig in pii_hits:
                click.echo(
                    f"    {pii_emoji(sig)} [{sig.confidence.upper()}] "
                    f"{d.column.table}.{d.column.column} "
                    f"→ {sig.category.value if sig.category else 'unknown'}  "
                    f"({sig.gdpr_note})",
                    err=True,
                )
            click.echo(
                "    ⚠️   Dead PII columns may still be subject to GDPR Art.17 / CCPA deletion rights.",
                err=True,
            )
        else:
            click.echo("🔐  PII scan: no PII patterns detected in dead column names.", err=True)

    # ── cost estimate ─────────────────────────────────────────────────────────
    if estimate_cost and dead:
        from col_reaper.cost import estimate_cost_savings

        click.echo("\n💰  Cost impact estimate:", err=True)
        estimate = estimate_cost_savings(
            dead_columns=dead,
            monthly_credits_estimate=monthly_credits,
        )
        for line in str(estimate).splitlines():
            click.echo(f"    {line}", err=True)
        click.echo("    ─────────────────────────────────────────────────", err=True)
        for assumption in estimate.assumptions:
            click.echo(f"    ℹ️   {assumption}", err=True)
        click.echo(
            "    Note: Estimates are conservative. Actual savings depend on row counts,",
            err=True,
        )
        click.echo(
            "    query mix, and compression ratios. Use --monthly-credits for compute estimate.",
            err=True,
        )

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
    "--format",
    "-f",
    "fmt",
    type=click.Choice(FORMATS, case_sensitive=False),
    default="terminal",
    show_default=True,
    help="Output format.",
)
@click.option(
    "--output",
    "-o",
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


@main.command()
@click.option(
    "--warehouse",
    "-w",
    type=click.Choice(WAREHOUSES, case_sensitive=False),
    default="snowflake",
    show_default=True,
    help="Warehouse type to explain setup for.",
)
def explain(warehouse):
    """
    Explain how col-reaper works and what it needs to run.

    Use this to understand what permissions and setup are required
    before running a real scan. No credentials needed.

    \b
    Examples:
      col-reaper explain
      col-reaper explain --warehouse bigquery
    """
    click.echo(f"\n⚰   col-reaper — Dead Column Detection for {warehouse.title()}")
    click.echo("=" * 60)
    click.echo("\n🔍  What col-reaper does:")
    click.echo("    1. Reads your warehouse schema (column names, types)")
    click.echo("    2. Reads your query history (SQL text, timestamps)")
    click.echo("    3. Parses every unique SQL query to find column references")
    click.echo("    4. Reports columns with zero references = dead columns")
    click.echo("    5. Never reads actual data — only metadata and query logs")

    click.echo("\n🔒  Security model:")
    click.echo("    • Zero data leaves your warehouse")
    click.echo("    • Read-only: SELECT on INFORMATION_SCHEMA and query logs only")
    click.echo("    • No network calls outside your warehouse connection")
    click.echo("    • Open source — you can audit every line of code")

    if warehouse.lower() == "snowflake":
        click.echo("\n📋  Snowflake permissions needed:")
        click.echo("    CREATE ROLE COL_REAPER_ROLE;")
        click.echo("    GRANT IMPORTED PRIVILEGES ON DATABASE SNOWFLAKE TO ROLE COL_REAPER_ROLE;")
        click.echo("    GRANT USAGE ON DATABASE <your_db> TO ROLE COL_REAPER_ROLE;")
        click.echo("    GRANT USAGE ON ALL SCHEMAS IN DATABASE <your_db> TO ROLE COL_REAPER_ROLE;")
        click.echo("    GRANT SELECT ON ALL TABLES IN DATABASE <your_db> TO ROLE COL_REAPER_ROLE;")
        click.echo("\n📋  Environment variables:")
        click.echo("    export SNOWFLAKE_ACCOUNT=xy12345.us-east-1")
        click.echo("    export SNOWFLAKE_USER=col_reaper_svc")
        click.echo("    export SNOWFLAKE_PASSWORD=...")
        click.echo("    export SNOWFLAKE_DATABASE=ANALYTICS")
        click.echo("    export SNOWFLAKE_WAREHOUSE=COMPUTE_WH")
    else:
        click.echo("\n📋  BigQuery permissions needed:")
        click.echo("    roles/bigquery.metadataViewer  (on project)")
        click.echo("    roles/bigquery.jobViewer       (on project)")
        click.echo("\n📋  Environment variables:")
        click.echo("    export GOOGLE_CLOUD_PROJECT=my-gcp-project")
        click.echo("    export GOOGLE_APPLICATION_CREDENTIALS=/path/to/key.json")

    click.echo("\n🚀  Quick start:")
    click.echo("    col-reaper demo                              # no credentials needed")
    click.echo(f"    col-reaper scan --warehouse {warehouse} --days 90  # real scan")
    click.echo("    col-reaper scan ... --format html -o report.html  # HTML report")
    click.echo("    col-reaper scan ... --show-scores            # risk scores")
    click.echo("    col-reaper scan ... --fail-on-found          # CI gate")
    click.echo("\n📄  Config file (.col-reaper.yml in current dir):")
    click.echo(f"    warehouse: {warehouse}")
    click.echo("    days: 90")
    click.echo("    min_confidence: medium")
    click.echo("    exclude_schemas:")
    click.echo("      - STAGING")
    click.echo("      - RAW")
    click.echo()


@main.command()
@click.option(
    "--warehouse", "-w", type=click.Choice(WAREHOUSES, case_sensitive=False), required=True
)
@click.option("--days", "-d", default=90, show_default=True, help="Query history lookback window.")
@click.option("--database", default=None, envvar="SNOWFLAKE_DATABASE")
@click.option("--schema", default=None)
@click.option(
    "--format",
    "-f",
    "fmt",
    type=click.Choice(FORMATS, case_sensitive=False),
    default="terminal",
    show_default=True,
)
@click.option("--output", "-o", default=None)
@click.option(
    "--min-confidence",
    type=click.Choice(CONFIDENCE_LEVELS, case_sensitive=False),
    default="low",
    show_default=True,
)
@click.option("--exclude-schema", "exclude_schemas", multiple=True)
@click.option("--exclude-table", "exclude_tables", multiple=True)
@click.option("--sf-account", default=None, envvar="SNOWFLAKE_ACCOUNT", hidden=True)
@click.option("--sf-user", default=None, envvar="SNOWFLAKE_USER", hidden=True)
@click.option("--sf-password", default=None, envvar="SNOWFLAKE_PASSWORD", hidden=True)
@click.option("--sf-warehouse", default=None, envvar="SNOWFLAKE_WAREHOUSE", hidden=True)
@click.option("--sf-role", default=None, envvar="SNOWFLAKE_ROLE", hidden=True)
@click.option("--bq-project", default=None, envvar="GOOGLE_CLOUD_PROJECT", hidden=True)
@click.option("--bq-dataset", default=None, envvar="BIGQUERY_DATASET", hidden=True)
@click.option(
    "--bq-credentials", default=None, envvar="GOOGLE_APPLICATION_CREDENTIALS", hidden=True
)
@click.option("--bq-region", default=None, envvar="BIGQUERY_REGION", hidden=True)
def tables(
    warehouse,
    days,
    database,
    schema,
    fmt,
    output,
    min_confidence,
    exclude_schemas,
    exclude_tables,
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
    Find dead tables: ghost tables (no reads OR writes), write-only tables, and rarely-read tables.

    Ghost tables are the most dangerous — they may be artifacts of migrations, abandoned
    experiments, or shadow schemas consuming storage with zero business value.

    \b
    Examples:
      col-reaper tables --warehouse snowflake --days 90
      col-reaper tables --warehouse snowflake --min-confidence high --format json
      col-reaper tables --warehouse snowflake --exclude-schema STAGING
    """
    from col_reaper.dead_tables import find_dead_tables, format_dead_tables_terminal

    t_start = time.monotonic()

    try:
        if warehouse.lower() == "snowflake":
            connector = _build_snowflake_connector(
                sf_account, sf_user, sf_password, database, sf_warehouse, sf_role, schema
            )
        else:
            connector = _build_bigquery_connector(
                bq_project or database, bq_dataset or schema, bq_credentials, bq_region
            )
    except (ImportError, ValueError) as exc:
        click.echo(f"\n❌  {exc}\n", err=True)
        sys.exit(1)

    try:
        click.echo(f"🔌  Connecting to {warehouse}…", err=True)
        connector.test_connection()
        click.echo("✓   Connected.", err=True)
    except Exception as exc:
        click.echo(f"\n❌  Could not connect: {exc}\n", err=True)
        sys.exit(1)

    try:
        click.echo("📋  Fetching table list…", err=True)
        columns = connector.get_columns(database=database, schema=schema)
        # Derive table names and column counts
        table_col_counts: dict[str, int] = {}
        for col in columns:
            tname = col.table_full_name
            table_col_counts[tname] = table_col_counts.get(tname, 0) + 1
        table_names = list(table_col_counts.keys())
        click.echo(f"✓   Found {len(table_names):,} tables.", err=True)
    except Exception as exc:
        click.echo(f"\n❌  Failed to fetch schema: {exc}\n", err=True)
        sys.exit(1)

    try:
        click.echo(f"🔍  Fetching query history (last {days} days)…", err=True)
        queries = connector.get_query_history(since_days=days, database=database)
        click.echo(f"✓   Loaded {len(queries):,} queries.", err=True)
    except Exception as exc:
        click.echo(f"\n❌  Failed to fetch query history: {exc}\n", err=True)
        sys.exit(1)

    click.echo("💀  Detecting dead tables…", err=True)
    dead = find_dead_tables(
        table_names=table_names,
        queries=queries,
        since_days=days,
        column_counts=table_col_counts,
        min_confidence=min_confidence,
        exclude_schemas=list(exclude_schemas),
        exclude_tables=list(exclude_tables),
    )
    t_elapsed = time.monotonic() - t_start
    click.echo(f"✓   Found {len(dead):,} dead table(s) in {t_elapsed:.1f}s.", err=True)

    report = format_dead_tables_terminal(dead, days)
    if output:
        with open(output, "w", encoding="utf-8") as f:
            f.write(report)
        click.echo(f"📄  Report written to {output}", err=True)
    else:
        click.echo(report)


@main.command()
@click.option(
    "--warehouse", "-w", type=click.Choice(WAREHOUSES, case_sensitive=False), required=True
)
@click.option(
    "--column", "-c", required=True, help="Column to analyze: TABLE.column or SCHEMA.TABLE.column"
)
@click.option("--days", "-d", default=90, show_default=True)
@click.option("--database", default=None, envvar="SNOWFLAKE_DATABASE")
@click.option("--schema", default=None)
@click.option(
    "--format",
    "-f",
    "fmt",
    type=click.Choice(["terminal", "json"], case_sensitive=False),
    default="terminal",
    show_default=True,
)
@click.option("--sf-account", default=None, envvar="SNOWFLAKE_ACCOUNT", hidden=True)
@click.option("--sf-user", default=None, envvar="SNOWFLAKE_USER", hidden=True)
@click.option("--sf-password", default=None, envvar="SNOWFLAKE_PASSWORD", hidden=True)
@click.option("--sf-warehouse", default=None, envvar="SNOWFLAKE_WAREHOUSE", hidden=True)
@click.option("--sf-role", default=None, envvar="SNOWFLAKE_ROLE", hidden=True)
@click.option("--bq-project", default=None, envvar="GOOGLE_CLOUD_PROJECT", hidden=True)
@click.option("--bq-dataset", default=None, envvar="BIGQUERY_DATASET", hidden=True)
@click.option(
    "--bq-credentials", default=None, envvar="GOOGLE_APPLICATION_CREDENTIALS", hidden=True
)
@click.option("--bq-region", default=None, envvar="BIGQUERY_REGION", hidden=True)
def impact(
    warehouse,
    column,
    days,
    database,
    schema,
    fmt,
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
    Schema Ghost Problem: "What breaks if I drop this column?"

    Analyzes all queries in history to find which ones reference the column,
    detects SELECT * queries that implicitly include it, and warns about dark
    usage patterns (ORMs, Kafka consumers, Spark jobs) that never appear in
    query history but may depend on the column.

    \b
    Examples:
      col-reaper impact --warehouse snowflake --column ORDERS.user_id
      col-reaper impact --warehouse snowflake --column ANALYTICS.EVENTS.session_id --days 180
      col-reaper impact --warehouse snowflake --column USERS.legacy_field --format json
    """
    import json as _json

    from col_reaper.connectors.base import ColumnInfo, DeadColumn
    from col_reaper.impact import analyze_column_impact

    try:
        if warehouse.lower() == "snowflake":
            connector = _build_snowflake_connector(
                sf_account, sf_user, sf_password, database, sf_warehouse, sf_role, schema
            )
        else:
            connector = _build_bigquery_connector(
                bq_project or database, bq_dataset or schema, bq_credentials, bq_region
            )
    except (ImportError, ValueError) as exc:
        click.echo(f"\n❌  {exc}\n", err=True)
        sys.exit(1)

    # Parse column spec: TABLE.col or SCHEMA.TABLE.col or DB.SCHEMA.TABLE.col
    parts = column.split(".")
    if len(parts) < 2:
        click.echo("❌  --column must be TABLE.column or SCHEMA.TABLE.column", err=True)
        sys.exit(1)
    col_name = parts[-1]
    table_name = parts[-2]
    schema_name = parts[-3] if len(parts) >= 3 else (schema or "PUBLIC")
    db_name = parts[-4] if len(parts) >= 4 else (database or "")

    try:
        click.echo(f"🔌  Connecting to {warehouse}…", err=True)
        connector.test_connection()
        click.echo(f"🔍  Fetching query history (last {days} days)…", err=True)
        queries = connector.get_query_history(since_days=days, database=database)
        click.echo(f"✓   Loaded {len(queries):,} queries.", err=True)
    except Exception as exc:
        click.echo(f"\n❌  Error: {exc}\n", err=True)
        sys.exit(1)

    col_info = ColumnInfo(
        database=db_name, schema=schema_name, table=table_name, column=col_name, data_type="unknown"
    )
    dead_col = DeadColumn(
        column=col_info,
        last_seen=None,
        days_since_last_use=days,
        query_count_in_window=0,
        confidence="high",
    )

    result = analyze_column_impact(dead_col, queries, since_days=days)

    if fmt == "json":
        import dataclasses

        click.echo(_json.dumps(dataclasses.asdict(result), indent=2, default=str))
    else:
        click.echo(f"\n🔎  Impact analysis: {column}")
        click.echo(f"    Risk level: {result.risk_level}")
        click.echo(f"    Explicit references: {len(result.impacted_queries)}")
        click.echo(f"    SELECT * queries (implicit risk): {result.star_select_queries}")
        click.echo(
            f"    Truly dead: {'Yes ✓' if result.is_truly_dead else 'No — still referenced'}"
        )
        if result.dark_usage_warnings:
            click.echo("\n    ⚠️  Dark usage warnings:")
            for w in result.dark_usage_warnings:
                click.echo(f"       • {w}")
        click.echo(f"\n    📋  Recommendation: {result.drop_recommendation()}")
        if result.impacted_queries:
            click.echo("\n    🔗  Sample impacted queries (first 3):")
            for q in result.impacted_queries[:3]:
                click.echo(f"       [{q.executed_at}] {q.query_text[:120]}…")


@main.command()
@click.option(
    "--warehouse", "-w", type=click.Choice(WAREHOUSES, case_sensitive=False), required=True
)
@click.option("--days", "-d", default=90, show_default=True)
@click.option("--database", default=None, envvar="SNOWFLAKE_DATABASE")
@click.option("--schema", default=None)
@click.option(
    "--frameworks",
    default=None,
    help="Comma-separated list: GDPR,HIPAA,PCI-DSS,CCPA,SOC 2,FedRAMP,ISO 27001",
)
@click.option(
    "--format",
    "-f",
    "fmt",
    type=click.Choice(["terminal", "json"], case_sensitive=False),
    default="terminal",
    show_default=True,
)
@click.option("--output", "-o", default=None)
@click.option("--sf-account", default=None, envvar="SNOWFLAKE_ACCOUNT", hidden=True)
@click.option("--sf-user", default=None, envvar="SNOWFLAKE_USER", hidden=True)
@click.option("--sf-password", default=None, envvar="SNOWFLAKE_PASSWORD", hidden=True)
@click.option("--sf-warehouse", default=None, envvar="SNOWFLAKE_WAREHOUSE", hidden=True)
@click.option("--sf-role", default=None, envvar="SNOWFLAKE_ROLE", hidden=True)
@click.option("--bq-project", default=None, envvar="GOOGLE_CLOUD_PROJECT", hidden=True)
@click.option("--bq-dataset", default=None, envvar="BIGQUERY_DATASET", hidden=True)
@click.option(
    "--bq-credentials", default=None, envvar="GOOGLE_APPLICATION_CREDENTIALS", hidden=True
)
@click.option("--bq-region", default=None, envvar="BIGQUERY_REGION", hidden=True)
def compliance(
    warehouse,
    days,
    database,
    schema,
    frameworks,
    fmt,
    output,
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
    Compliance analysis for dead columns: GDPR, HIPAA, PCI-DSS, CCPA, SOC 2, FedRAMP, ISO 27001.

    Maps each dead column to applicable regulatory frameworks, identifies drop blockers,
    and generates required actions for DPO review, Legal sign-off, or audit evidence.

    Designed for healthcare, financial services, defense contractors, and federal agencies.

    \b
    Examples:
      col-reaper compliance --warehouse snowflake --days 90
      col-reaper compliance --warehouse snowflake --frameworks GDPR,HIPAA
      col-reaper compliance --warehouse snowflake --format json --output compliance.json
    """
    from col_reaper.analyzer import find_dead_columns
    from col_reaper.compliance import analyze_compliance, format_compliance_terminal

    t_start = time.monotonic()
    fw_list = [f.strip() for f in frameworks.split(",")] if frameworks else None

    try:
        if warehouse.lower() == "snowflake":
            connector = _build_snowflake_connector(
                sf_account, sf_user, sf_password, database, sf_warehouse, sf_role, schema
            )
        else:
            connector = _build_bigquery_connector(
                bq_project or database, bq_dataset or schema, bq_credentials, bq_region
            )
    except (ImportError, ValueError) as exc:
        click.echo(f"\n❌  {exc}\n", err=True)
        sys.exit(1)

    try:
        click.echo(f"🔌  Connecting to {warehouse}…", err=True)
        connector.test_connection()
        click.echo("📋  Fetching schema…", err=True)
        columns = connector.get_columns(database=database, schema=schema)
        click.echo(f"🔍  Fetching query history (last {days} days)…", err=True)
        queries = connector.get_query_history(since_days=days, database=database)
        click.echo(f"✓   Loaded {len(columns):,} columns, {len(queries):,} queries.", err=True)
    except Exception as exc:
        click.echo(f"\n❌  Error: {exc}\n", err=True)
        sys.exit(1)

    dead = find_dead_columns(
        columns=columns, queries=queries, since_days=days, min_confidence="low"
    )
    report = analyze_compliance(dead, since_days=days, warehouse=warehouse, frameworks=fw_list)

    t_elapsed = time.monotonic() - t_start
    click.echo(
        f"✓   Compliance analysis complete in {t_elapsed:.1f}s. {len(report.findings)} finding(s).",
        err=True,
    )

    if fmt == "json":
        out_text = report.to_json()
    else:
        out_text = format_compliance_terminal(report)

    if output:
        with open(output, "w", encoding="utf-8") as f:
            f.write(out_text)
        click.echo(f"📄  Report written to {output}", err=True)
    else:
        click.echo(out_text)


@main.command(name="dbt-check")
@click.option("--manifest", "-m", required=True, help="Path to dbt target/manifest.json")
@click.option(
    "--warehouse",
    "-w",
    type=click.Choice(WAREHOUSES, case_sensitive=False),
    required=False,
    default=None,
)
@click.option("--days", "-d", default=90, show_default=True)
@click.option("--database", default=None, envvar="SNOWFLAKE_DATABASE")
@click.option("--schema", default=None)
@click.option(
    "--format",
    "-f",
    "fmt",
    type=click.Choice(["terminal", "json"], case_sensitive=False),
    default="terminal",
    show_default=True,
)
@click.option("--output", "-o", default=None)
@click.option("--sf-account", default=None, envvar="SNOWFLAKE_ACCOUNT", hidden=True)
@click.option("--sf-user", default=None, envvar="SNOWFLAKE_USER", hidden=True)
@click.option("--sf-password", default=None, envvar="SNOWFLAKE_PASSWORD", hidden=True)
@click.option("--sf-warehouse", default=None, envvar="SNOWFLAKE_WAREHOUSE", hidden=True)
@click.option("--sf-role", default=None, envvar="SNOWFLAKE_ROLE", hidden=True)
@click.option("--bq-project", default=None, envvar="GOOGLE_CLOUD_PROJECT", hidden=True)
@click.option("--bq-dataset", default=None, envvar="BIGQUERY_DATASET", hidden=True)
@click.option(
    "--bq-credentials", default=None, envvar="GOOGLE_APPLICATION_CREDENTIALS", hidden=True
)
@click.option("--bq-region", default=None, envvar="BIGQUERY_REGION", hidden=True)
def dbt_check(
    manifest,
    warehouse,
    days,
    database,
    schema,
    fmt,
    output,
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
    Cross-reference your dbt manifest against the warehouse to find dbt-specific problems.

    Detects:
      • Orphaned dbt models (run and materialized but output never read)
      • Undocumented "shadow" columns (exist in warehouse but absent from manifest)
      • Dead columns that are still referenced in model specs (stale documentation)

    Pass --warehouse to also cross-reference against live dead column analysis.
    Without --warehouse, analyzes the manifest alone.

    \b
    Examples:
      col-reaper dbt-check --manifest ./target/manifest.json
      col-reaper dbt-check --manifest ./target/manifest.json --warehouse snowflake
      col-reaper dbt-check --manifest ./target/manifest.json --format json -o dbt_report.json
    """
    from col_reaper.dbt_integration import DbtManifest

    try:
        with open(manifest, encoding="utf-8") as f:
            manifest_obj = DbtManifest.load_from_string(f.read())
    except FileNotFoundError:
        click.echo(f"❌  manifest.json not found: {manifest}", err=True)
        sys.exit(1)
    except Exception as exc:
        click.echo(f"❌  Failed to parse manifest: {exc}", err=True)
        sys.exit(1)

    models = manifest_obj.get_models()
    click.echo(f"📦  Loaded {len(models)} dbt model(s) from manifest.", err=True)

    warehouse_columns = []
    dead_columns = []
    dead_tables = []

    if warehouse:
        try:
            if warehouse.lower() == "snowflake":
                connector = _build_snowflake_connector(
                    sf_account, sf_user, sf_password, database, sf_warehouse, sf_role, schema
                )
            else:
                connector = _build_bigquery_connector(
                    bq_project or database, bq_dataset or schema, bq_credentials, bq_region
                )
            click.echo(f"🔌  Connecting to {warehouse}…", err=True)
            connector.test_connection()
            click.echo("📋  Fetching schema…", err=True)
            warehouse_columns = connector.get_columns(database=database, schema=schema)
            click.echo(f"🔍  Fetching query history (last {days} days)…", err=True)
            queries = connector.get_query_history(since_days=days, database=database)
            from col_reaper.analyzer import find_dead_columns
            from col_reaper.dead_tables import find_dead_tables

            dead_columns = find_dead_columns(
                columns=warehouse_columns, queries=queries, since_days=days
            )
            table_names = list({c.table_full_name for c in warehouse_columns})
            dead_tables = find_dead_tables(
                table_names=table_names, queries=queries, since_days=days
            )
            click.echo(
                f"✓   Loaded {len(warehouse_columns):,} columns, {len(dead_columns):,} dead.",
                err=True,
            )
        except Exception as exc:
            click.echo(
                f"⚠️   Warehouse connection failed: {exc}. Running manifest-only analysis.", err=True
            )

    report = manifest_obj.full_report(
        warehouse_columns=warehouse_columns,
        dead_columns=dead_columns,
        dead_tables=dead_tables,
    )

    click.echo(
        f"✓   {len(report.orphaned_models)} orphaned model(s), "
        f"{len(report.undocumented_columns)} undocumented column(s), "
        f"{len(report.dead_columns_in_models)} dead column(s) in model specs.",
        err=True,
    )

    if fmt == "json":
        out_text = report.to_json()
    else:
        lines = ["\n⚰   dbt Manifest Analysis Report", "=" * 50]
        if report.orphaned_models:
            lines.append(
                f"\n🔴  ORPHANED dbt MODELS ({len(report.orphaned_models)}) — run but output never read:"
            )
            for m in report.orphaned_models:
                lines.append(f"    • {m.model_name}  [{m.materialization}]  schema={m.schema}")
                lines.append(f"      → {m.reason}")
        if report.undocumented_columns:
            lines.append(
                f"\n🟡  UNDOCUMENTED COLUMNS ({len(report.undocumented_columns)}) — in warehouse but missing from manifest:"
            )
            for c in report.undocumented_columns[:20]:
                lines.append(f"    • {c.table_full_name}.{c.column_name}  ({c.data_type})")
            if len(report.undocumented_columns) > 20:
                lines.append(f"    … and {len(report.undocumented_columns) - 20} more")
        if report.dead_columns_in_models:
            lines.append(
                f"\n🟠  STALE MODEL SPECS ({len(report.dead_columns_in_models)}) — dead columns still in manifest docs:"
            )
            for d in report.dead_columns_in_models:
                lines.append(
                    f"    • {d.model_name}.{d.column_name}  (days_dead={d.days_since_last_use})"
                )
        if not (
            report.orphaned_models or report.undocumented_columns or report.dead_columns_in_models
        ):
            lines.append("\n✅  No dbt manifest issues found!")
        out_text = "\n".join(lines)

    if output:
        with open(output, "w", encoding="utf-8") as f:
            f.write(out_text)
        click.echo(f"📄  Report written to {output}", err=True)
    else:
        click.echo(out_text)


@main.command(name="wide-tables")
@click.option(
    "--warehouse",
    "-w",
    type=click.Choice(["snowflake", "bigquery"], case_sensitive=False),
    default=None,
    help="Warehouse type.",
)
@click.option(
    "--database", "-d", default=None, envvar="COL_REAPER_DATABASE", help="Database/project."
)
@click.option("--schema", "-s", default=None, envvar="COL_REAPER_SCHEMA", help="Schema/dataset.")
@click.option("--days", default=30, show_default=True, help="Query history lookback window (days).")
@click.option(
    "--min-columns", default=30, show_default=True, help="Minimum total columns to flag a table."
)
@click.option(
    "--min-dead-ratio",
    default=0.25,
    show_default=True,
    help="Minimum dead-column ratio to flag (0.0–1.0).",
)
@click.option("--sf-account", envvar="SNOWFLAKE_ACCOUNT", default=None)
@click.option("--sf-user", envvar="SNOWFLAKE_USER", default=None)
@click.option("--sf-password", envvar="SNOWFLAKE_PASSWORD", default=None)
@click.option("--sf-warehouse", envvar="SNOWFLAKE_WAREHOUSE", default=None)
@click.option("--sf-role", envvar="SNOWFLAKE_ROLE", default=None)
@click.option("--bq-project", envvar="BIGQUERY_PROJECT", default=None)
@click.option("--bq-dataset", envvar="BIGQUERY_DATASET", default=None)
@click.option("--bq-credentials", envvar="BIGQUERY_CREDENTIALS_JSON", default=None)
@click.option("--bq-region", envvar="BIGQUERY_REGION", default="US")
@click.option("--format", "-f", "fmt", type=click.Choice(["terminal", "json"]), default="terminal")
@click.option("--output", "-o", default=None, help="Write output to this file path.")
def wide_tables_cmd(
    warehouse,
    database,
    schema,
    days,
    min_columns,
    min_dead_ratio,
    sf_account,
    sf_user,
    sf_password,
    sf_warehouse,
    sf_role,
    bq_project,
    bq_dataset,
    bq_credentials,
    bq_region,
    fmt,
    output,
):
    """Find tables with high dead-column ratio — micro-partition bombs and SELECT * cost traps."""
    from col_reaper.analyzer import find_dead_columns
    from col_reaper.wide_tables import find_wide_tables, format_wide_tables_terminal

    if not warehouse:
        click.echo("❌  --warehouse/-w is required (snowflake or bigquery).", err=True)
        sys.exit(1)

    if warehouse.lower() == "snowflake":
        connector = _build_snowflake_connector(
            sf_account, sf_user, sf_password, database, sf_warehouse, sf_role, schema
        )
    else:
        connector = _build_bigquery_connector(
            bq_project or database, bq_dataset or schema, bq_credentials, bq_region
        )

    click.echo(f"🔌  Connecting to {warehouse}…", err=True)
    connector.test_connection()
    click.echo("📋  Fetching schema…", err=True)
    all_columns = connector.get_columns(database=database, schema=schema)
    click.echo(f"🔍  Fetching query history (last {days} days)…", err=True)
    queries = connector.get_query_history(since_days=days, database=database)

    click.echo("💀  Identifying dead columns…", err=True)
    dead_columns = find_dead_columns(columns=all_columns, queries=queries, since_days=days)

    click.echo("📊  Analysing wide tables…", err=True)
    analyses = find_wide_tables(
        all_columns=all_columns,
        dead_columns=dead_columns,
        queries=queries,
        min_total_columns=min_columns,
        min_dead_ratio=min_dead_ratio,
    )

    click.echo(
        f"✓   {len(analyses)} wide table(s) found with ≥{min_columns} cols and "
        f"≥{int(min_dead_ratio * 100)}% dead ratio.",
        err=True,
    )

    if fmt == "json":
        import json

        out_text = json.dumps(
            [
                {
                    "table": a.table_full_name,
                    "total_columns": a.total_columns,
                    "dead_columns": a.dead_columns,
                    "used_columns": a.used_columns,
                    "dead_ratio": round(a.dead_ratio, 4),
                    "utilization_pct": round(a.utilization_pct, 2),
                    "severity": a.severity,
                    "efficiency_grade": a.efficiency_grade,
                    "has_time_travel_risk": a.has_time_travel_risk,
                    "time_travel_multiplier": a.time_travel_multiplier,
                    "select_star_queries": a.select_star_queries,
                    "dead_column_names": a.dead_column_names,
                    "recommendation": a.recommendation,
                }
                for a in analyses
            ],
            indent=2,
        )
    else:
        out_text = format_wide_tables_terminal(analyses)

    if output:
        with open(output, "w", encoding="utf-8") as f:
            f.write(out_text)
        click.echo(f"📄  Report written to {output}", err=True)
    else:
        click.echo(out_text)


@main.command()
@click.option(
    "--warehouse",
    "-w",
    type=click.Choice(["snowflake", "bigquery"], case_sensitive=False),
    default=None,
    help="Warehouse type.",
)
@click.option(
    "--database", "-d", default=None, envvar="COL_REAPER_DATABASE", help="Database/project."
)
@click.option(
    "--schema",
    "-s",
    default=None,
    envvar="COL_REAPER_SCHEMA",
    help="Schema/dataset to score. Omit to score all schemas.",
)
@click.option("--days", default=30, show_default=True, help="Query history lookback window (days).")
@click.option("--sf-account", envvar="SNOWFLAKE_ACCOUNT", default=None)
@click.option("--sf-user", envvar="SNOWFLAKE_USER", default=None)
@click.option("--sf-password", envvar="SNOWFLAKE_PASSWORD", default=None)
@click.option("--sf-warehouse", envvar="SNOWFLAKE_WAREHOUSE", default=None)
@click.option("--sf-role", envvar="SNOWFLAKE_ROLE", default=None)
@click.option("--bq-project", envvar="BIGQUERY_PROJECT", default=None)
@click.option("--bq-dataset", envvar="BIGQUERY_DATASET", default=None)
@click.option("--bq-credentials", envvar="BIGQUERY_CREDENTIALS_JSON", default=None)
@click.option("--bq-region", envvar="BIGQUERY_REGION", default="US")
@click.option(
    "--manifest", default=None, help="Path to dbt manifest.json (improves documentation score)."
)
@click.option("--format", "-f", "fmt", type=click.Choice(["terminal", "json"]), default="terminal")
@click.option("--output", "-o", default=None, help="Write output to this file path.")
def score(
    warehouse,
    database,
    schema,
    days,
    sf_account,
    sf_user,
    sf_password,
    sf_warehouse,
    sf_role,
    bq_project,
    bq_dataset,
    bq_credentials,
    bq_region,
    manifest,
    fmt,
    output,
):
    """Data Debt Score: 0–100 schema health score across 5 dimensions.

    \b
    Dimensions (each 0–20 pts):
      1. Column Utilization    — % of columns actually queried
      2. Table Freshness       — % of tables appearing in recent queries
      3. Documentation Coverage— % of columns documented (needs --manifest or catalog)
      4. Compliance Readiness  — PII columns with zero dead exposure
      5. Schema Hygiene        — absence of tmp/old/bak/v2/deprecated naming antipatterns

    Grades: A ≥ 90  B ≥ 80  C ≥ 65  D ≥ 50  F < 50
    """
    from col_reaper.analyzer import find_dead_columns
    from col_reaper.debt_score import format_debt_score_terminal, score_all_schemas

    if not warehouse:
        click.echo("❌  --warehouse/-w is required (snowflake or bigquery).", err=True)
        sys.exit(1)

    if warehouse.lower() == "snowflake":
        connector = _build_snowflake_connector(
            sf_account, sf_user, sf_password, database, sf_warehouse, sf_role, schema
        )
    else:
        connector = _build_bigquery_connector(
            bq_project or database, bq_dataset or schema, bq_credentials, bq_region
        )

    click.echo(f"🔌  Connecting to {warehouse}…", err=True)
    connector.test_connection()
    click.echo("📋  Fetching schema…", err=True)
    all_columns = connector.get_columns(database=database, schema=schema)
    click.echo(f"🔍  Fetching query history (last {days} days)…", err=True)
    queries = connector.get_query_history(since_days=days, database=database)

    click.echo("💀  Identifying dead columns…", err=True)
    dead_columns = find_dead_columns(columns=all_columns, queries=queries, since_days=days)

    # Collect documented column names from dbt manifest if provided
    documented_column_names: set[str] = set()
    if manifest:
        try:
            from col_reaper.dbt_integration import DbtManifest

            manifest_obj = DbtManifest.from_file(manifest)
            for model in manifest_obj.get_models():
                for col_name in model.documented_columns:
                    # Store as schema.table.column for precise matching
                    table_key = f"{model.schema}.{model.alias or model.name}".upper()
                    documented_column_names.add(f"{table_key}.{col_name.upper()}")
            click.echo(
                f"📦  Loaded dbt manifest: {len(documented_column_names)} documented column(s).",
                err=True,
            )
        except Exception as exc:
            click.echo(
                f"⚠️   Could not load manifest ({exc}). Documentation score will be 0.", err=True
            )

    click.echo("📊  Scoring schema(s)…", err=True)
    scores = score_all_schemas(
        all_columns=all_columns,
        dead_columns=dead_columns,
        queries=queries,
        documented_column_names=documented_column_names,
    )

    # Filter to requested schema if provided
    if schema:
        scores = [s for s in scores if s.schema_name.upper() == schema.upper()]

    click.echo(
        f"✓   Scored {len(scores)} schema(s).",
        err=True,
    )

    if fmt == "json":
        import json

        out_text = json.dumps([s.to_dict() for s in scores], indent=2)
    else:
        out_text = format_debt_score_terminal(scores)

    if output:
        with open(output, "w", encoding="utf-8") as f:
            f.write(out_text)
        click.echo(f"📄  Report written to {output}", err=True)
    else:
        click.echo(out_text)


@main.command()
@click.option(
    "--webhook",
    "-w",
    required=True,
    envvar="SLACK_WEBHOOK_URL",
    help="Slack incoming webhook URL (or set SLACK_WEBHOOK_URL env var).",
)
@click.option(
    "--warehouse",
    type=click.Choice(["snowflake", "bigquery"], case_sensitive=False),
    default=None,
    help="Warehouse to connect to.",
)
@click.option(
    "--days",
    default=90,
    show_default=True,
    help="Lookback window in days for dead column detection.",
)
@click.option(
    "--manifest", default=None, help="Path to dbt manifest.json (enables Documentation score)."
)
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Preview the Slack message in the terminal without sending it.",
)
# Snowflake options
@click.option("--account", envvar="SNOWFLAKE_ACCOUNT", default=None, help="Snowflake account.")
@click.option("--user", envvar="SNOWFLAKE_USER", default=None, help="Snowflake user.")
@click.option("--password", envvar="SNOWFLAKE_PASSWORD", default=None, help="Snowflake password.")
@click.option(
    "--database",
    "sf_database",
    envvar="SNOWFLAKE_DATABASE",
    default=None,
    help="Snowflake database.",
)
@click.option(
    "--sf-warehouse",
    envvar="SNOWFLAKE_WAREHOUSE",
    default=None,
    help="Snowflake virtual warehouse.",
)
@click.option("--role", envvar="SNOWFLAKE_ROLE", default=None, help="Snowflake role.")
@click.option(
    "--schema", "sf_schema", envvar="SNOWFLAKE_SCHEMA", default=None, help="Snowflake schema."
)
# BigQuery options
@click.option("--project", envvar="BIGQUERY_PROJECT", default=None, help="BigQuery project.")
@click.option("--dataset", envvar="BIGQUERY_DATASET", default=None, help="BigQuery dataset.")
@click.option(
    "--credentials",
    envvar="GOOGLE_APPLICATION_CREDENTIALS",
    default=None,
    help="Path to GCP service account JSON.",
)
@click.option("--region", envvar="BIGQUERY_REGION", default=None, help="BigQuery region.")
def slack(
    webhook,
    warehouse,
    days,
    manifest,
    dry_run,
    account,
    user,
    password,
    sf_database,
    sf_warehouse,
    role,
    sf_schema,
    project,
    dataset,
    credentials,
    region,
):
    """Post a weekly schema health digest to a Slack channel.

    Set up a Slack incoming webhook at api.slack.com/apps, then run:

        col-reaper slack --webhook https://hooks.slack.com/... --warehouse snowflake

    Or store the webhook in SLACK_WEBHOOK_URL and omit --webhook.
    Use --dry-run to preview the message before sending.
    """
    from col_reaper.slack_digest import build_digest, format_digest_terminal, send_to_slack

    # Collect analysis results
    dead_columns: list = []
    dead_tables: list = []
    compliance_issues: list = []
    debt_score_result = None
    database = "UNKNOWN"

    if warehouse:
        try:
            if warehouse.lower() == "snowflake":
                conn = _build_snowflake_connector(
                    account=account,
                    user=user,
                    password=password,
                    database=sf_database,
                    warehouse=sf_warehouse,
                    role=role,
                    schema=sf_schema,
                )
                database = sf_database or conn.database or "SNOWFLAKE"
            else:
                conn = _build_bigquery_connector(
                    project=project,
                    dataset=dataset,
                    credentials=credentials,
                    region=region,
                )
                database = project or getattr(conn, "project", None) or "BIGQUERY"

            # Dead columns
            from col_reaper.analyzer import analyze
            from col_reaper.ignore import load_ignore_list

            ignore = load_ignore_list()
            dead_columns = analyze(conn, days=days, ignore=ignore)

            # Dead tables
            from col_reaper.dead_tables import find_dead_tables

            dead_tables = find_dead_tables(conn, days=days)

            # Compliance
            from col_reaper.compliance import find_compliance_issues

            compliance_issues = find_compliance_issues(dead_columns)

            # Debt score
            from col_reaper.debt_score import score_all_schemas

            scores = score_all_schemas(
                dead_columns=dead_columns,
                dead_tables=dead_tables,
                compliance_issues=compliance_issues,
                manifest_path=manifest,
            )
            if scores:
                s = scores[0]
                debt_score_result = {
                    "overall_score": s.overall_score,
                    "grade": s.grade,
                }

        except Exception as exc:
            click.echo(f"⚠️  Could not connect to warehouse: {exc}", err=True)
            click.echo("    Running digest with empty data (use --dry-run to preview).", err=True)
    else:
        click.echo("ℹ️  No --warehouse specified. Building digest with empty data.", err=True)

    payload = build_digest(
        dead_columns=dead_columns,
        dead_tables=dead_tables,
        compliance_issues=compliance_issues,
        debt_score=debt_score_result,
        warehouse=warehouse or "demo",
        database=database,
        days=days,
    )

    if dry_run:
        click.echo("\n── Slack digest preview ──────────────────────────────")
        click.echo(format_digest_terminal(payload))
        click.echo("──────────────────────────────────────────────────────")
        click.echo("✅  Dry run complete. Use without --dry-run to send.")
        return

    try:
        send_to_slack(payload, webhook)
        click.echo("✅  Digest sent to Slack.")
    except RuntimeError as exc:
        click.echo(f"❌  Failed to send: {exc}", err=True)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
