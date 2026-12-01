"""
Output formatters for col-reaper scan results.

Supported formats:
  - terminal  (default) — rich table printed to stdout
  - json               — machine-readable JSON
  - markdown           — GitHub/Slack-friendly table
  - sql                — ready-to-run ALTER TABLE DROP COLUMN statements
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from typing import Optional, TextIO

from col_reaper.connectors.base import DeadColumn


def _format_last_seen(dc: DeadColumn) -> str:
    """Human-readable last-seen string."""
    if dc.last_seen is None:
        return "never (in window)"
    return dc.last_seen.strftime("%Y-%m-%d")


def _format_days(dc: DeadColumn) -> str:
    """Human-readable days-since-last-use string."""
    if dc.days_since_last_use is None:
        return "unknown"
    return f"{dc.days_since_last_use}d ago"


# ---------------------------------------------------------------------------
# Terminal (rich)
# ---------------------------------------------------------------------------

def print_terminal(
    dead_columns: list[DeadColumn],
    since_days: int,
    warehouse: str,
    out: TextIO = sys.stdout,
) -> None:
    """Print a rich table to the terminal."""
    try:
        from rich.console import Console
        from rich.table import Table
        from rich import box
        from rich.text import Text
    except ImportError:
        # Fall back to plain text if rich is not installed
        print_plain(dead_columns, since_days, warehouse, out)
        return

    console = Console(file=out)

    if not dead_columns:
        console.print(
            f"\n[bold green]✓ No dead columns found[/bold green] "
            f"in the last [bold]{since_days}[/bold] days on [bold]{warehouse}[/bold].\n"
        )
        return

    console.print()
    console.print(
        f"[bold red]⚰  col-reaper[/bold red]  |  "
        f"[bold]{warehouse}[/bold]  |  "
        f"lookback: [bold]{since_days}d[/bold]  |  "
        f"found: [bold red]{len(dead_columns)}[/bold red] dead columns"
    )
    console.print()

    table = Table(
        box=box.ROUNDED,
        show_header=True,
        header_style="bold cyan",
        expand=False,
    )
    table.add_column("Schema", style="dim")
    table.add_column("Table", style="bold white")
    table.add_column("Column", style="yellow")
    table.add_column("Type", style="dim")
    table.add_column("Last Seen", justify="right")
    table.add_column("Confidence", justify="center")

    confidence_colors = {"high": "red", "medium": "yellow", "low": "dim yellow"}

    for dc in dead_columns:
        confidence_color = confidence_colors.get(dc.confidence, "white")
        table.add_row(
            dc.column.schema,
            dc.column.table,
            dc.column.column,
            dc.column.data_type,
            _format_last_seen(dc),
            Text(dc.confidence, style=confidence_color),
        )

    console.print(table)
    console.print(
        f"\n[dim]Run with [bold]--format sql[/bold] to generate DROP COLUMN statements.[/dim]\n"
    )


def print_plain(
    dead_columns: list[DeadColumn],
    since_days: int,
    warehouse: str,
    out: TextIO = sys.stdout,
) -> None:
    """Plain text fallback when rich is not available."""
    if not dead_columns:
        print(f"No dead columns found in the last {since_days} days.", file=out)
        return

    print(f"col-reaper | {warehouse} | {since_days}d | {len(dead_columns)} dead columns\n", file=out)
    print(f"{'Schema':<20} {'Table':<30} {'Column':<30} {'Type':<20} {'Last Seen':<15} Confidence", file=out)
    print("-" * 120, file=out)
    for dc in dead_columns:
        print(
            f"{dc.column.schema:<20} {dc.column.table:<30} {dc.column.column:<30} "
            f"{dc.column.data_type:<20} {_format_last_seen(dc):<15} {dc.confidence}",
            file=out,
        )


# ---------------------------------------------------------------------------
# JSON
# ---------------------------------------------------------------------------

def print_json(
    dead_columns: list[DeadColumn],
    since_days: int,
    warehouse: str,
    out: TextIO = sys.stdout,
) -> None:
    """Output results as JSON."""
    now = datetime.now(tz=timezone.utc).isoformat()
    result = {
        "meta": {
            "generated_at": now,
            "warehouse": warehouse,
            "lookback_days": since_days,
            "dead_column_count": len(dead_columns),
        },
        "dead_columns": [
            {
                "database": dc.column.database,
                "schema": dc.column.schema,
                "table": dc.column.table,
                "column": dc.column.column,
                "data_type": dc.column.data_type,
                "last_seen": dc.last_seen.isoformat() if dc.last_seen else None,
                "days_since_last_use": dc.days_since_last_use,
                "query_count_in_window": dc.query_count_in_window,
                "confidence": dc.confidence,
                "drop_statement": dc.drop_statement,
            }
            for dc in dead_columns
        ],
    }
    print(json.dumps(result, indent=2), file=out)


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

def print_markdown(
    dead_columns: list[DeadColumn],
    since_days: int,
    warehouse: str,
    out: TextIO = sys.stdout,
) -> None:
    """Output results as a Markdown table."""
    now = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    print(f"## col-reaper scan — {warehouse}", file=out)
    print(f"_Generated {now} · lookback {since_days} days · {len(dead_columns)} dead columns found_\n", file=out)

    if not dead_columns:
        print("✅ No dead columns found.", file=out)
        return

    print("| Schema | Table | Column | Type | Last Seen | Confidence |", file=out)
    print("|--------|-------|--------|------|-----------|------------|", file=out)
    for dc in dead_columns:
        print(
            f"| {dc.column.schema} | {dc.column.table} | `{dc.column.column}` "
            f"| {dc.column.data_type} | {_format_last_seen(dc)} | {dc.confidence} |",
            file=out,
        )

    print(file=out)
    print("### Suggested cleanup", file=out)
    print("```sql", file=out)
    for dc in dead_columns:
        print(dc.drop_statement, file=out)
    print("```", file=out)


# ---------------------------------------------------------------------------
# SQL migration
# ---------------------------------------------------------------------------

def print_sql(
    dead_columns: list[DeadColumn],
    since_days: int,
    warehouse: str,
    out: TextIO = sys.stdout,
) -> None:
    """Output ready-to-run ALTER TABLE DROP COLUMN statements."""
    now = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    print(f"-- col-reaper generated cleanup", file=out)
    print(f"-- Warehouse : {warehouse}", file=out)
    print(f"-- Generated : {now}", file=out)
    print(f"-- Lookback  : {since_days} days", file=out)
    print(f"-- Columns   : {len(dead_columns)}", file=out)
    print("--", file=out)
    print("-- REVIEW CAREFULLY before running. These columns had zero", file=out)
    print(f"-- SELECT references in the last {since_days} days.", file=out)
    print("-- Back up your data and test in a non-production environment first.", file=out)
    print(file=out)

    if not dead_columns:
        print("-- No dead columns found.", file=out)
        return

    current_table = None
    for dc in dead_columns:
        if dc.column.table_full_name != current_table:
            if current_table is not None:
                print(file=out)
            current_table = dc.column.table_full_name
            last = _format_last_seen(dc)
            print(f"-- Table: {current_table}  (last seen: {last})", file=out)
        print(dc.drop_statement, file=out)


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

FORMATTERS = {
    "terminal": print_terminal,
    "json": print_json,
    "markdown": print_markdown,
    "sql": print_sql,
}


def render(
    dead_columns: list[DeadColumn],
    since_days: int,
    warehouse: str,
    fmt: str = "terminal",
    out: Optional[TextIO] = None,
) -> None:
    """
    Render dead column results in the requested format.

    Args:
        dead_columns: Results from the analyzer.
        since_days:   Lookback window used for the scan.
        warehouse:    Warehouse name string (for display).
        fmt:          One of: terminal, json, markdown, sql.
        out:          Output stream (defaults to sys.stdout).
    """
    if out is None:
        out = sys.stdout

    formatter = FORMATTERS.get(fmt)
    if formatter is None:
        raise ValueError(
            f"Unknown format '{fmt}'. Choose one of: {', '.join(FORMATTERS)}"
        )

    formatter(dead_columns, since_days, warehouse, out)
