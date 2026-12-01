"""
Slack digest — post a weekly schema health summary to a Slack webhook.

Usage:
    col-reaper slack --webhook https://hooks.slack.com/... --warehouse snowflake
    col-reaper slack --webhook https://hooks.slack.com/... --warehouse snowflake --dry-run
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

# ---------------------------------------------------------------------------
# Data collection
# ---------------------------------------------------------------------------


def _grade_emoji(grade: str) -> str:
    return {
        "A": ":white_check_mark:",
        "B": ":large_green_circle:",
        "C": ":large_yellow_circle:",
        "D": ":large_orange_circle:",
        "F": ":red_circle:",
    }.get(grade, ":white_circle:")


def _trend(current: int, previous: int | None) -> str:
    if previous is None:
        return ""
    delta = current - previous
    if delta > 0:
        return f" (+{delta})"
    if delta < 0:
        return f" ({delta})"
    return " (no change)"


def build_digest(
    dead_columns: list[dict],
    dead_tables: list[dict],
    compliance_issues: list[dict],
    debt_score: dict | None,
    warehouse: str,
    database: str,
    days: int,
    previous_score: int | None = None,
    previous_dead_columns: int | None = None,
) -> dict:
    """
    Build a Slack Block Kit message payload from col-reaper analysis results.

    Parameters
    ----------
    dead_columns      : list of dead column dicts (from analyzer)
    dead_tables       : list of dead table dicts (from dead_tables)
    compliance_issues : list of compliance issue dicts (from compliance)
    debt_score        : debt score result dict (from debt_score), may be None
    warehouse         : "snowflake" or "bigquery"
    database          : database name
    days              : lookback window used
    previous_score    : last week's overall score (for trend), optional
    previous_dead_columns : last week's dead column count (for trend), optional
    """

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    dead_col_count = len(dead_columns)
    dead_table_count = len(dead_tables)
    compliance_count = len(compliance_issues)

    # Score section
    if debt_score:
        score = debt_score.get("overall_score", 0)
        grade = debt_score.get("grade", "?")
        grade_emoji = _grade_emoji(grade)
        score_trend = _trend(score, previous_score)
        score_line = f"{grade_emoji} *{score}/100* — Grade *{grade}*{score_trend}"
    else:
        score_line = ":white_circle: Score not available (run with --manifest for full score)"

    # Top tables by dead column count
    table_counts: dict[str, int] = {}
    for col in dead_columns:
        key = f"{col.get('schema', '')}.{col.get('table', '')}"
        table_counts[key] = table_counts.get(key, 0) + 1
    top_tables = sorted(table_counts.items(), key=lambda x: x[1], reverse=True)[:5]

    top_table_lines = ""
    for tbl, count in top_tables:
        top_table_lines += f"\n    • `{tbl}` — {count} dead column{'s' if count != 1 else ''}"

    if not top_table_lines:
        top_table_lines = "\n    No dead columns found."

    # Compliance summary
    frameworks: dict[str, int] = {}
    for issue in compliance_issues:
        for fw in issue.get("frameworks", []):
            frameworks[fw] = frameworks.get(fw, 0) + 1
    if frameworks:
        fw_summary = ", ".join(f"{fw} ({n})" for fw, n in sorted(frameworks.items()))
    else:
        fw_summary = "None"

    col_trend = _trend(dead_col_count, previous_dead_columns)

    blocks: list[dict[str, Any]] = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f":coffin: Weekly Schema Health Report — {database}",
                "emoji": True,
            },
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": f"Warehouse: *{warehouse}* | Lookback: *{days} days* | Generated: {now}",
                }
            ],
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Data Debt Score*\n{score_line}",
            },
        },
        {"type": "divider"},
        {
            "type": "section",
            "fields": [
                {
                    "type": "mrkdwn",
                    "text": f"*Dead Columns*\n:file_folder: {dead_col_count}{col_trend}",
                },
                {
                    "type": "mrkdwn",
                    "text": f"*Dead Tables*\n:wastebasket: {dead_table_count}",
                },
                {
                    "type": "mrkdwn",
                    "text": f"*Compliance Risks*\n:shield: {compliance_count}",
                },
                {
                    "type": "mrkdwn",
                    "text": f"*Frameworks affected*\n{fw_summary}",
                },
            ],
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Top tables by dead columns*{top_table_lines}",
            },
        },
        {"type": "divider"},
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": (
                        "Run `col-reaper scan --warehouse "
                        f"{warehouse} --days {days}` for the full report. "
                        "Built with <https://github.com/codewithsanjay-pixel/col-reaper|col-reaper>."
                    ),
                }
            ],
        },
    ]

    return {"blocks": blocks}


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------


def send_to_slack(payload: dict, webhook_url: str, timeout: int = 10) -> None:
    """POST the Block Kit payload to the Slack incoming webhook URL."""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            if body != "ok":
                raise RuntimeError(f"Slack returned unexpected response: {body!r}")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"Slack webhook returned HTTP {exc.code}: {exc.read().decode()}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach Slack webhook: {exc.reason}") from exc


def format_digest_terminal(payload: dict) -> str:
    """Render the digest as plain text for --dry-run terminal preview."""
    lines: list[str] = []
    for block in payload.get("blocks", []):
        btype = block.get("type")
        if btype == "header":
            lines.append(block["text"]["text"])
            lines.append("=" * len(block["text"]["text"]))
        elif btype == "divider":
            lines.append("-" * 60)
        elif btype == "section":
            text = block.get("text", {}).get("text", "")
            if text:
                # strip basic mrkdwn markers
                text = text.replace("*", "").replace("`", "")
                lines.append(text)
            for field in block.get("fields", []):
                ft = field.get("text", "").replace("*", "").replace("`", "")
                lines.append("  " + ft.replace("\n", " — "))
        elif btype == "context":
            for el in block.get("elements", []):
                t = el.get("text", "").replace("*", "").replace("`", "")
                lines.append(t)
    return "\n".join(lines)
