"""
Output formatters for col-reaper scan results.

Supported formats:
  - terminal  (default) — rich table printed to stdout
  - json               — machine-readable JSON
  - markdown           — GitHub/Slack-friendly table
  - sql                — ready-to-run ALTER TABLE DROP COLUMN statements
  - html               — self-contained HTML report (shareable, no deps)
  - summary            — table-level rollup: which tables have the most dead columns

dry_run mode:
  When dry_run=True, SQL output uses COMMENTs instead of DROP COLUMN statements.
  This lets teams mark columns as deprecated and monitor them for 30+ days
  before actually dropping them.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from typing import TextIO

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


def _deprecation_comment(dc: DeadColumn, since_days: int) -> str:
    """Generate a SQL comment marking this column as deprecated (dry-run mode)."""
    today = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
    return (
        f"-- [DEPRECATED {today}] {dc.column.table_full_name}.{dc.column.column} "
        f"— not queried in {since_days} days (confidence: {dc.confidence}). "
        f"Review before dropping."
    )


# ---------------------------------------------------------------------------
# Terminal (rich)
# ---------------------------------------------------------------------------


def print_terminal(
    dead_columns: list[DeadColumn],
    since_days: int,
    warehouse: str,
    out: TextIO = sys.stdout,
    dry_run: bool = False,
) -> None:
    """Print a rich table to the terminal."""
    try:
        from rich import box
        from rich.console import Console
        from rich.table import Table
        from rich.text import Text
    except ImportError:
        # Fall back to plain text if rich is not installed
        print_plain(dead_columns, since_days, warehouse, out, dry_run=dry_run)
        return

    console = Console(file=out)

    if not dead_columns:
        console.print(
            f"\n[bold green]✓ No dead columns found[/bold green] "
            f"in the last [bold]{since_days}[/bold] days on [bold]{warehouse}[/bold].\n"
        )
        return

    dry_tag = " [bold yellow](DRY RUN)[/bold yellow]" if dry_run else ""
    console.print()
    console.print(
        f"[bold red]⚰  col-reaper[/bold red]  |  "
        f"[bold]{warehouse}[/bold]  |  "
        f"lookback: [bold]{since_days}d[/bold]  |  "
        f"found: [bold red]{len(dead_columns)}[/bold red] dead columns" + dry_tag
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

    if dry_run:
        console.print(
            "\n[bold yellow]⚠  DRY RUN:[/bold yellow] "
            "[dim]No DROP statements generated. "
            "Run without --dry-run and with --format sql to get the migration script.[/dim]\n"
        )
    else:
        console.print(
            "\n[dim]Run with [bold]--format sql[/bold] to generate DROP COLUMN statements.[/dim]\n"
        )


def print_plain(
    dead_columns: list[DeadColumn],
    since_days: int,
    warehouse: str,
    out: TextIO = sys.stdout,
    dry_run: bool = False,
) -> None:
    """Plain text fallback when rich is not available."""
    if not dead_columns:
        print(f"No dead columns found in the last {since_days} days.", file=out)
        return

    tag = " [DRY RUN]" if dry_run else ""
    print(
        f"col-reaper | {warehouse} | {since_days}d | {len(dead_columns)} dead columns{tag}\n",
        file=out,
    )
    print(
        f"{'Schema':<20} {'Table':<30} {'Column':<30} {'Type':<20} {'Last Seen':<15} Confidence",
        file=out,
    )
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
    dry_run: bool = False,
) -> None:
    """Output results as JSON."""
    now = datetime.now(tz=timezone.utc).isoformat()
    result = {
        "meta": {
            "generated_at": now,
            "warehouse": warehouse,
            "lookback_days": since_days,
            "dead_column_count": len(dead_columns),
            "dry_run": dry_run,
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
                "drop_statement": None if dry_run else dc.drop_statement,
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
    dry_run: bool = False,
) -> None:
    """Output results as a Markdown table."""
    now = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    tag = " _(dry run)_" if dry_run else ""
    print(f"## col-reaper scan — {warehouse}", file=out)
    print(
        f"_Generated {now} · lookback {since_days} days · {len(dead_columns)} dead columns found{tag}_\n",
        file=out,
    )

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
    if dry_run:
        for dc in dead_columns:
            print(_deprecation_comment(dc, since_days), file=out)
    else:
        for dc in dead_columns:
            print(dc.drop_statement, file=out)
    print("```", file=out)

    if dry_run:
        print(
            "\n> ⚠️ **Dry run mode** — the SQL above contains review comments, "
            "not DROP statements. Remove `--dry-run` to generate the actual migration.",
            file=out,
        )


# ---------------------------------------------------------------------------
# SQL migration
# ---------------------------------------------------------------------------


def print_sql(
    dead_columns: list[DeadColumn],
    since_days: int,
    warehouse: str,
    out: TextIO = sys.stdout,
    dry_run: bool = False,
) -> None:
    """Output ALTER TABLE DROP COLUMN statements (or deprecation comments in dry-run mode)."""
    now = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    mode = "DRY RUN — deprecation comments only" if dry_run else "migration script"
    print(f"-- col-reaper {mode}", file=out)
    print(f"-- Warehouse : {warehouse}", file=out)
    print(f"-- Generated : {now}", file=out)
    print(f"-- Lookback  : {since_days} days", file=out)
    print(f"-- Columns   : {len(dead_columns)}", file=out)
    print("--", file=out)
    if dry_run:
        print("-- DRY RUN: These are review comments, NOT DROP statements.", file=out)
        print("-- Step 1: Paste these comments into your migration tool to mark columns.", file=out)
        print(
            "-- Step 2: Monitor for 30 days. If no complaints, re-run without --dry-run.", file=out
        )
    else:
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
        if dry_run:
            print(_deprecation_comment(dc, since_days), file=out)
        else:
            print(dc.drop_statement, file=out)


# ---------------------------------------------------------------------------
# HTML (self-contained, no external dependencies)
# ---------------------------------------------------------------------------


def print_html(
    dead_columns: list[DeadColumn],
    since_days: int,
    warehouse: str,
    out: TextIO = sys.stdout,
    dry_run: bool = False,
) -> None:
    """Output a self-contained HTML report with filtering and sorting."""
    now = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    tag = " (DRY RUN)" if dry_run else ""

    # Build schema options separately to avoid nested f-string quote conflicts on Python 3.9
    schema_options = "".join(
        f"<option>{s}</option>" for s in sorted({d.column.schema for d in dead_columns})
    )
    action_header = "Action (DRY RUN)" if dry_run else "Drop Statement"

    rows_html = ""
    for dc in dead_columns:
        confidence_class = {
            "high": "conf-high",
            "medium": "conf-medium",
            "low": "conf-low",
        }.get(dc.confidence, "")

        action = _deprecation_comment(dc, since_days) if dry_run else dc.drop_statement

        rows_html += f"""
        <tr>
          <td>{dc.column.schema}</td>
          <td>{dc.column.table}</td>
          <td class="col-name">{dc.column.column}</td>
          <td class="type">{dc.column.data_type}</td>
          <td class="last-seen">{_format_last_seen(dc)}</td>
          <td><span class="badge {confidence_class}">{dc.confidence}</span></td>
          <td class="action"><code>{action}</code></td>
        </tr>"""

    empty_msg = ""
    if not dead_columns:
        empty_msg = '<p class="no-dead">✅ No dead columns found.</p>'

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>col-reaper report — {warehouse}{tag}</title>
<style>
  :root {{
    --bg: #0f1117;
    --surface: #1a1d27;
    --border: #2a2d3e;
    --text: #e2e8f0;
    --muted: #64748b;
    --accent: #ef4444;
    --green: #22c55e;
    --yellow: #eab308;
    --blue: #3b82f6;
    --code-bg: #0d1117;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: var(--bg); color: var(--text); font-family: system-ui, -apple-system, sans-serif; padding: 2rem; }}
  h1 {{ font-size: 1.5rem; font-weight: 700; color: var(--accent); margin-bottom: 0.25rem; }}
  .meta {{ color: var(--muted); font-size: 0.85rem; margin-bottom: 1.5rem; }}
  .stats {{ display: flex; gap: 1.5rem; margin-bottom: 2rem; flex-wrap: wrap; }}
  .stat {{ background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 1rem 1.5rem; min-width: 140px; }}
  .stat-label {{ font-size: 0.75rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; }}
  .stat-value {{ font-size: 1.75rem; font-weight: 700; margin-top: 0.25rem; }}
  .stat-value.dead {{ color: var(--accent); }}
  .filter-bar {{ display: flex; gap: 1rem; margin-bottom: 1rem; flex-wrap: wrap; }}
  .filter-bar input, .filter-bar select {{
    background: var(--surface); border: 1px solid var(--border); color: var(--text);
    padding: 0.5rem 0.75rem; border-radius: 6px; font-size: 0.875rem; outline: none;
  }}
  .filter-bar input:focus, .filter-bar select:focus {{ border-color: var(--blue); }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.875rem; }}
  th {{ background: var(--surface); border: 1px solid var(--border); padding: 0.6rem 0.75rem; text-align: left; color: var(--muted); font-weight: 600; cursor: pointer; white-space: nowrap; user-select: none; }}
  th:hover {{ color: var(--text); }}
  td {{ border: 1px solid var(--border); padding: 0.6rem 0.75rem; vertical-align: top; }}
  tr:hover td {{ background: var(--surface); }}
  .col-name {{ color: #fbbf24; font-family: monospace; }}
  .type {{ color: var(--muted); font-size: 0.8rem; }}
  .action code {{ font-family: monospace; font-size: 0.75rem; color: #94a3b8; word-break: break-all; }}
  .badge {{ display: inline-block; padding: 0.15rem 0.5rem; border-radius: 999px; font-size: 0.75rem; font-weight: 600; }}
  .conf-high {{ background: #450a0a; color: #fca5a5; }}
  .conf-medium {{ background: #422006; color: #fcd34d; }}
  .conf-low {{ background: #1c1917; color: #a8a29e; }}
  .no-dead {{ color: var(--green); font-size: 1.1rem; padding: 2rem 0; }}
  .dry-run-banner {{ background: #422006; border: 1px solid #92400e; border-radius: 8px; padding: 0.75rem 1rem; margin-bottom: 1.5rem; color: #fcd34d; font-size: 0.875rem; }}
  .footer {{ margin-top: 2rem; color: var(--muted); font-size: 0.75rem; }}
  .footer a {{ color: var(--blue); text-decoration: none; }}
</style>
</head>
<body>
<h1>⚰ col-reaper</h1>
<div class="meta">
  Warehouse: <strong>{warehouse}</strong> &nbsp;·&nbsp;
  Lookback: <strong>{since_days} days</strong> &nbsp;·&nbsp;
  Generated: <strong>{now}</strong>
</div>

{
        "<div class='dry-run-banner'>⚠️ <strong>DRY RUN</strong> — the action column contains deprecation comments, not DROP statements. Review these columns, then re-run without --dry-run to get the migration script.</div>"
        if dry_run
        else ""
    }

<div class="stats">
  <div class="stat">
    <div class="stat-label">Dead columns</div>
    <div class="stat-value dead">{len(dead_columns)}</div>
  </div>
  <div class="stat">
    <div class="stat-label">Lookback</div>
    <div class="stat-value">{since_days}d</div>
  </div>
  <div class="stat">
    <div class="stat-label">High confidence</div>
    <div class="stat-value">{sum(1 for d in dead_columns if d.confidence == "high")}</div>
  </div>
  <div class="stat">
    <div class="stat-label">Medium</div>
    <div class="stat-value" style="color:var(--yellow)">{
        sum(1 for d in dead_columns if d.confidence == "medium")
    }</div>
  </div>
</div>

{empty_msg}

{
        ""
        if not dead_columns
        else f'''
<div class="filter-bar">
  <input id="search" type="text" placeholder="Filter columns…" oninput="filterTable()">
  <select id="confFilter" onchange="filterTable()">
    <option value="">All confidence</option>
    <option value="high">High</option>
    <option value="medium">Medium</option>
    <option value="low">Low</option>
  </select>
  <select id="schemaFilter" onchange="filterTable()">
    <option value="">All schemas</option>
    {schema_options}
  </select>
</div>

<table id="mainTable">
  <thead>
    <tr>
      <th onclick="sortTable(0)">Schema ↕</th>
      <th onclick="sortTable(1)">Table ↕</th>
      <th onclick="sortTable(2)">Column ↕</th>
      <th onclick="sortTable(3)">Type ↕</th>
      <th onclick="sortTable(4)">Last Seen ↕</th>
      <th onclick="sortTable(5)">Confidence ↕</th>
      <th>{action_header}</th>
    </tr>
  </thead>
  <tbody>
    {rows_html}
  </tbody>
</table>'''
    }

<div class="footer">
  Generated by <a href="https://github.com/codewithsanjay-pixel/col-reaper">col-reaper</a>
  &nbsp;·&nbsp; MIT License
</div>

<script>
function filterTable() {{
  const search = document.getElementById('search').value.toLowerCase();
  const conf = document.getElementById('confFilter').value.toLowerCase();
  const schema = document.getElementById('schemaFilter').value.toLowerCase();
  const rows = document.querySelectorAll('#mainTable tbody tr');
  rows.forEach(row => {{
    const text = row.textContent.toLowerCase();
    const rowConf = row.cells[5].textContent.trim().toLowerCase();
    const rowSchema = row.cells[0].textContent.trim().toLowerCase();
    const show = (!search || text.includes(search))
              && (!conf || rowConf === conf)
              && (!schema || rowSchema === schema);
    row.style.display = show ? '' : 'none';
  }});
}}

let sortDir = {{}};
function sortTable(col) {{
  const table = document.getElementById('mainTable');
  const tbody = table.querySelector('tbody');
  const rows = Array.from(tbody.querySelectorAll('tr'));
  const dir = (sortDir[col] = -(sortDir[col] || 1));
  rows.sort((a, b) => {{
    const aVal = a.cells[col].textContent.trim();
    const bVal = b.cells[col].textContent.trim();
    return dir * aVal.localeCompare(bVal);
  }});
  rows.forEach(r => tbody.appendChild(r));
}}
</script>
</body>
</html>"""

    print(html, file=out)


# ---------------------------------------------------------------------------
# Summary formatter — table-level rollup
# ---------------------------------------------------------------------------


def print_summary(
    dead_columns: list[DeadColumn],
    since_days: int,
    warehouse: str,
    out: TextIO,
    dry_run: bool = False,
) -> None:
    """
    Print a table-level summary: which tables have the most dead columns.

    This is the first thing a data lead wants to see before diving into
    individual columns. It answers: "where is the most schema debt?"
    """
    from collections import defaultdict

    from rich.console import Console
    from rich.table import Table as RichTable

    console = Console(file=out)

    if not dead_columns:
        console.print("[green]✓  No dead columns found — schema is clean![/green]")
        return

    # Roll up: table_full_name → {count, schemas, columns}
    table_stats: dict[str, dict] = defaultdict(
        lambda: {"count": 0, "schema": "", "table": "", "columns": []}
    )
    for dc in dead_columns:
        key = dc.column.table_full_name
        table_stats[key]["count"] += 1
        table_stats[key]["schema"] = dc.column.schema
        table_stats[key]["table"] = dc.column.table
        table_stats[key]["columns"].append(dc.column.column)

    # Sort by dead column count descending
    rows = sorted(table_stats.values(), key=lambda x: x["count"], reverse=True)

    console.print(
        f"\n[bold]⚰  col-reaper  |  {warehouse}  |  Table Summary  |  {len(dead_columns)} dead columns across {len(rows)} tables[/bold]\n"
    )

    tbl = RichTable(show_header=True, header_style="bold cyan", box=None, pad_edge=False)
    tbl.add_column("Schema", style="dim")
    tbl.add_column("Table", style="bold")
    tbl.add_column("Dead Cols", justify="right", style="red")
    tbl.add_column("Top Dead Columns (preview)", style="dim")

    for row in rows:
        preview = ", ".join(row["columns"][:5])
        if len(row["columns"]) > 5:
            preview += f" … +{len(row['columns']) - 5} more"
        tbl.add_row(
            row["schema"],
            row["table"],
            str(row["count"]),
            preview,
        )

    console.print(tbl)
    console.print("\n[dim]Tip: run with --format terminal to see all individual columns[/dim]")


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

FORMATTERS = {
    "terminal": print_terminal,
    "json": print_json,
    "markdown": print_markdown,
    "sql": print_sql,
    "html": print_html,
    "summary": print_summary,
}


def render(
    dead_columns: list[DeadColumn],
    since_days: int,
    warehouse: str,
    fmt: str = "terminal",
    out: TextIO | None = None,
    dry_run: bool = False,
) -> None:
    """
    Render dead column results in the requested format.

    Args:
        dead_columns: Results from the analyzer.
        since_days:   Lookback window used for the scan.
        warehouse:    Warehouse name string (for display).
        fmt:          One of: terminal, json, markdown, sql, html.
        out:          Output stream (defaults to sys.stdout).
        dry_run:      If True, suppress DROP statements; output review comments instead.
    """
    if out is None:
        out = sys.stdout

    formatter = FORMATTERS.get(fmt)
    if formatter is None:
        raise ValueError(f"Unknown format '{fmt}'. Choose one of: {', '.join(FORMATTERS)}")

    formatter(dead_columns, since_days, warehouse, out, dry_run=dry_run)
