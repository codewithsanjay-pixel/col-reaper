# ⚰ col-reaper

**Find dead columns in your data warehouse — before they cost you money.**

[![PyPI version](https://badge.fury.io/py/col-reaper.svg)](https://badge.fury.io/py/col-reaper)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)

---

Dead columns are schema columns that **nobody has queried in weeks or months**.
They bloat your schema, slow down `SELECT *` queries, confuse new engineers, and in
columnar warehouses like Snowflake and BigQuery they silently add to your scan costs.

`col-reaper` connects to your warehouse, reads the last N days of query history,
and tells you exactly which columns are dead — with a ready-to-run SQL script to drop them.

```
$ col-reaper scan --warehouse snowflake --days 90

🔌  Connecting to snowflake…
✓   Connected.
📋  Fetching schema columns…
✓   Found 1,842 columns.
🔍  Fetching query history (last 90 days)…
✓   Loaded 24,301 queries.
⚰   Analyzing dead columns…
✓   Analysis complete. 47 dead column(s) found out of 1,842 total.

╭──────────┬──────────────────────┬──────────────────────────┬─────────┬────────────┬────────────╮
│ Schema   │ Table                │ Column                   │ Type    │ Last Seen  │ Confidence │
├──────────┼──────────────────────┼──────────────────────────┼─────────┼────────────┼────────────┤
│ PUBLIC   │ orders               │ legacy_promo_code        │ VARCHAR │ 2026-07-14 │    high    │
│ PUBLIC   │ orders               │ old_tracking_id          │ VARCHAR │ never      │    high    │
│ PUBLIC   │ users                │ deprecated_partner_id    │ NUMBER  │ 2026-05-02 │    high    │
│ STAGING  │ raw_events           │ _fivetran_deleted        │ BOOLEAN │ never      │    high    │
│ ...      │ ...                  │ ...                      │ ...     │ ...        │    ...     │
╰──────────┴──────────────────────┴──────────────────────────┴─────────┴────────────┴────────────╯

Run with --format sql to generate DROP COLUMN statements.
```

---

## Why col-reaper?

| Problem | col-reaper solution |
|---------|-------------------|
| "Which columns can I safely drop?" | Scans real query history — not guesswork |
| "I need a migration script" | `--format sql` outputs ready-to-run `ALTER TABLE` statements |
| "I want to add this to CI" | `--fail-on-found` exits with code 1 if dead columns are found |
| "I want to share this with my team" | `--format markdown` for Slack/GitHub, `--format json` for automation |

---

## Installation

```bash
# Snowflake users
pip install col-reaper[snowflake]

# BigQuery users
pip install col-reaper[bigquery]

# Both
pip install col-reaper[all]
```

---

## Quick Start

### Snowflake

```bash
export SNOWFLAKE_ACCOUNT=xy12345.us-east-1
export SNOWFLAKE_USER=myuser
export SNOWFLAKE_PASSWORD=mypassword
export SNOWFLAKE_DATABASE=ANALYTICS
export SNOWFLAKE_WAREHOUSE=COMPUTE_WH

col-reaper scan --warehouse snowflake --days 90
```

### BigQuery

```bash
export GOOGLE_CLOUD_PROJECT=my-gcp-project
# Uses Application Default Credentials (gcloud auth application-default login)
# or set GOOGLE_APPLICATION_CREDENTIALS to your service account key file

col-reaper scan --warehouse bigquery --days 90
```

---

## Output Formats

```bash
# Pretty terminal table (default)
col-reaper scan --warehouse snowflake

# JSON — for automation and dashboards
col-reaper scan --warehouse snowflake --format json

# Markdown — paste into Slack or a GitHub PR
col-reaper scan --warehouse snowflake --format markdown

# SQL — ready to run in your warehouse
col-reaper scan --warehouse snowflake --format sql --output cleanup.sql
```

**Example SQL output (`--format sql`):**
```sql
-- col-reaper generated cleanup
-- Warehouse : snowflake
-- Generated : 2026-11-30 21:00 UTC
-- Lookback  : 90 days
-- Columns   : 47
--
-- REVIEW CAREFULLY before running. These columns had zero
-- SELECT references in the last 90 days.

-- Table: ANALYTICS.PUBLIC.orders  (last seen: never (in window))
ALTER TABLE ANALYTICS.PUBLIC.orders DROP COLUMN legacy_promo_code;
ALTER TABLE ANALYTICS.PUBLIC.orders DROP COLUMN old_tracking_id;

-- Table: ANALYTICS.PUBLIC.users  (last seen: 2026-05-02)
ALTER TABLE ANALYTICS.PUBLIC.users DROP COLUMN deprecated_partner_id;
```

---

## CI/CD Integration

Fail your pipeline if dead columns are found:

```yaml
# .github/workflows/col-reaper.yml
name: Dead Column Check

on:
  schedule:
    - cron: '0 9 * * 1'  # Every Monday at 9am
  workflow_dispatch:

jobs:
  scan:
    runs-on: ubuntu-latest
    steps:
      - name: Install col-reaper
        run: pip install col-reaper[snowflake]

      - name: Scan for dead columns
        env:
          SNOWFLAKE_ACCOUNT: ${{ secrets.SNOWFLAKE_ACCOUNT }}
          SNOWFLAKE_USER: ${{ secrets.SNOWFLAKE_USER }}
          SNOWFLAKE_PASSWORD: ${{ secrets.SNOWFLAKE_PASSWORD }}
          SNOWFLAKE_DATABASE: ANALYTICS
          SNOWFLAKE_WAREHOUSE: COMPUTE_WH
        run: |
          col-reaper scan --warehouse snowflake --days 90 \
            --format markdown --output dead-columns.md
          cat dead-columns.md >> $GITHUB_STEP_SUMMARY
```

---

## Filtering

```bash
# Skip entire schemas
col-reaper scan --warehouse snowflake --exclude-schema STAGING --exclude-schema RAW

# Skip specific tables
col-reaper scan --warehouse snowflake --exclude-table temp_cache --exclude-table _fivetran_log

# Skip columns matching a pattern (substring match)
col-reaper scan --warehouse snowflake --exclude-column _fivetran --exclude-column legacy_

# Combine filters
col-reaper scan --warehouse snowflake \
  --exclude-schema STAGING \
  --exclude-column _fivetran \
  --days 60 \
  --format sql \
  --output cleanup.sql
```

---

## How It Works

1. **Fetch schema** — queries `INFORMATION_SCHEMA.COLUMNS` to get every column in scope.
2. **Fetch query history** — reads `ACCOUNT_USAGE.QUERY_HISTORY` (Snowflake) or `INFORMATION_SCHEMA.JOBS_BY_PROJECT` (BigQuery) to get recent SELECT queries.
3. **Parse SQL** — uses [sqlglot](https://github.com/tobymao/sqlglot) to extract every column reference from every query.
4. **Set difference** — any column not found in any query reference = dead column.
5. **Report** — formats results for your chosen output.

### Confidence scores

| Score | Meaning |
|-------|---------|
| `high` | Long, specific column name — very unlikely to be a false positive |
| `medium` | Short name (≤3 chars) — worth double-checking |
| `low` | Very common name (`id`, `name`, `created_at`) — may be referenced via `SELECT *` or dynamic SQL |

---

## Supported Warehouses

| Warehouse | Status |
|-----------|--------|
| Snowflake | ✅ Supported |
| BigQuery | ✅ Supported |
| Redshift | 🔜 Coming in v0.2 |
| Databricks | 🔜 Coming in v0.2 |
| DuckDB | 🔜 Coming in v0.2 |

---

## Permissions Required

### Snowflake
- `USAGE` on the database and schema
- `REFERENCES` on tables (to read INFORMATION_SCHEMA)
- `IMPORTED PRIVILEGES` on the `SNOWFLAKE` database (for ACCOUNT_USAGE.QUERY_HISTORY)
  - Falls back to INFORMATION_SCHEMA.QUERY_HISTORY (last 7 days only) if unavailable

### BigQuery
- `bigquery.tables.list` on the project
- `bigquery.jobs.list` on the project (for query history)

---

## Contributing

Contributions are welcome! This is an open source project under the MIT license.

```bash
git clone https://github.com/codewithsanjay-pixel/col-reaper
cd col-reaper
pip install -e ".[dev]"
pytest
```

Please open an issue before submitting a large PR so we can discuss the approach.

---

## License

MIT © [Sanjay Kandimalla](https://github.com/codewithsanjay-pixel)
