---
name: Bug report
about: Something broke — help us fix it
title: "[BUG] "
labels: bug
assignees: ''
---

## Describe the bug

A clear and concise description of what went wrong.

## To reproduce

Steps to reproduce the behavior:

1. Command I ran: `col-reaper scan --warehouse ...`
2. What happened (paste error or unexpected output):
   ```
   <paste here>
   ```

## Expected behavior

What you expected to happen instead.

## Environment

| Field | Value |
|---|---|
| col-reaper version | `col-reaper version` output |
| Python version | `python --version` output |
| Warehouse | Snowflake / BigQuery / other |
| OS | Ubuntu 22.04 / macOS 14 / Windows 11 / … |

## Additional context

- Were you using `--dry-run`?
- Approximate number of tables / columns in your warehouse:
- Approximate number of queries in your query history window:
- Any relevant sanitised snippets of your query history (no actual data, just SQL structure if helpful)?
