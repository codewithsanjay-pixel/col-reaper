# ⚰ col-reaper

**The schema management platform for data warehouses.**

[![CI](https://github.com/codewithsanjay-pixel/col-reaper/actions/workflows/ci.yml/badge.svg)](https://github.com/codewithsanjay-pixel/col-reaper/actions)
[![PyPI](https://img.shields.io/pypi/v/col-reaper.svg)](https://pypi.org/project/col-reaper/)
[![PyPI Downloads](https://img.shields.io/pypi/dm/col-reaper.svg)](https://pypi.org/project/col-reaper/)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://python.org)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Snowflake](https://img.shields.io/badge/Snowflake-✓-29b5e8.svg)](https://snowflake.com)
[![BigQuery](https://img.shields.io/badge/BigQuery-✓-4285F4.svg)](https://cloud.google.com/bigquery)

col-reaper is an open-source schema management platform that connects to your Snowflake or BigQuery warehouse and gives your data engineering team a complete picture of schema health — dead columns, dead tables, compliance exposure, dbt drift, wide-table performance problems, and a 0–100 Data Debt Score.

**Zero data leaves your warehouse.** col-reaper is strictly read-only. It only reads column metadata and query text — never your actual data.

---

## Why col-reaper?

Data warehouses accumulate **schema debt** silently. McKinsey (2024) found that 72% of data leaders admit technical debt is slowing their teams — but no tool quantifies it. col-reaper is built to solve the problems that Monte Carlo, Atlan, Alation, and Datafold don't:

| Problem | col-reaper | Monte Carlo | Atlan | dbt |
|---------|-----------|-------------|-------|-----|
| Dead column detection | ✅ | ❌ | ❌ | ❌ |
| Dead table detection (ghost/write-only/rarely-read) | ✅ | partial | ❌ | ❌ |
| Column-level lineage (CTAS + INSERT INTO) | ✅ | paid | ❌ | partial |
| "What breaks if I drop this?" impact analysis | ✅ | ❌ | ❌ | ❌ |
| Wide-table performance analysis | ✅ | ❌ | ❌ | ❌ |
| Data Debt Score (0–100) | ✅ | ❌ | ❌ | ❌ |
| GDPR/HIPAA/CCPA/PCI-DSS compliance analysis | ✅ | ❌ | paid | ❌ |
| dbt manifest cross-reference | ✅ | ❌ | paid | ✅ |
| Free & open source | ✅ | ❌ | ❌ | ✅ |

---

## Try it in 30 seconds (no credentials needed)

```bash
pip install col-reaper
col-reaper demo
```

This runs against built-in synthetic e-commerce data — no warehouse connection required.

---

## Installation

```bash
# Base install (demo + all analysis, no warehouse drivers)
pip install col-reaper

# With Snowflake
pip install "col-reaper[snowflake]"

# With BigQuery
pip install "col-reaper[bigquery]"

# Everything
pip install "col-reaper[all]"
```

---

## Commands

col-reaper ships with **11 CLI commands** covering the full schema management lifecycle:

```
col-reaper demo          Run against synthetic data — no warehouse needed
col-reaper scan          Find dead columns
col-reaper tables        Find dead tables (ghost, write-only, rarely-read)
col-reaper impact        "What queries break if I drop this column?"
col-reaper compliance    GDPR / HIPAA / CCPA / PCI-DSS / SOC2 exposure
col-reaper dbt-check     Cross-reference dbt manifest against warehouse
col-reaper wide-tables   Find tables with high dead-column ratio (perf bombs)
col-reaper score         Data Debt Score: 0–100 schema health across 5 dimensions
col-reaper slack         Post a weekly schema health digest to Slack
col-reaper explain       How col-reaper works and what it needs
col-reaper version       Print version
```

---

## Quick start

### Snowflake

```bash
export SNOWFLAKE_ACCOUNT=xy12345.us-east-1
export SNOWFLAKE_USER=col_reaper_svc
export SNOWFLAKE_PASSWORD=...
export SNOWFLAKE_DATABASE=ANALYTICS
export SNOWFLAKE_WAREHOUSE=COMPUTE_WH

col-reaper scan --warehouse snowflake --days 90
```

### BigQuery

```bash
export GOOGLE_CLOUD_PROJECT=my-gcp-project
export GOOGLE_APPLICATION_CREDENTIALS=/path/to/key.json

col-reaper scan --warehouse bigquery --days 90
```

---

## Feature deep-dives

### 1. Dead Column Detection

Finds columns that nobody has queried in N days. Uses SQL parsing (sqlglot) with a regex fallback for 100% query coverage.

```bash
col-reaper scan --warehouse snowflake --days 90 --format sql --output cleanup.sql
```

Output: terminal report, SQL migration script, JSON, HTML, or Markdown.

---

### 2. Dead Table Detection

Three categories of dead tables that waste money and confuse analysts:

- **Ghost tables** — zero reads AND zero writes in the window
- **Write-only tables** — data flows in but nobody reads it
- **Rarely-read tables** — read fewer than 5 times in 90 days

```bash
col-reaper tables --warehouse snowflake --days 90
```

---

### 3. Schema Ghost Problem — Impact Analysis

*"What queries BREAK if I drop this column?"* — the question every data engineer asks before a schema change, and the question no other tool answers.

```bash
col-reaper impact --column ANALYTICS.ORDERS.referral_source_v1 --warehouse snowflake
```

Output:
```
⚡  Impact Analysis: ANALYTICS.ORDERS.referral_source_v1
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Risk level     : MEDIUM
Impacted queries: 3
Dark usage warnings: 1 (SELECT * query — column may be used downstream)

Impacted queries:
  1. SELECT referral_source_v1, order_id FROM ORDERS WHERE ...
  2. INSERT INTO reporting.daily SELECT *, referral_source_v1 FROM ORDERS
```

---

### 4. Compliance Analysis

Maps dead columns to GDPR, HIPAA, CCPA, PCI-DSS, SOC2, FedRAMP, and ISO 27001 frameworks. Dead PII columns are a compliance liability — this surfaces them before an audit does.

```bash
col-reaper compliance --warehouse snowflake --frameworks GDPR,HIPAA --format json
```

Detects 9 PII categories: direct identifiers, quasi-identifiers, financial, health, biometric, location, behavioral, credentials, and sensitive demographics.

---

### 5. dbt Manifest Integration

Cross-reference your dbt `manifest.json` against the actual warehouse state to find:

- **Orphaned dbt models** — model runs but output is never read
- **Undocumented columns** — in warehouse but missing from manifest
- **Dead columns in model specs** — documented in manifest but never queried
- **Shadow columns** — in warehouse but not in any manifest at all

```bash
col-reaper dbt-check --manifest path/to/manifest.json --warehouse snowflake
```

---

### 6. Wide Table Detector

Snowflake stores data in micro-partitions. A 500-column table where only 10 columns are used means:
- Every micro-partition carries 490 columns of metadata overhead
- `SELECT *` scans all 500 columns even if only 10 are needed
- Time Travel retention multiplies storage by up to **90×** for high-churn wide tables

col-reaper finds these before they become a $10k/month problem:

```bash
col-reaper wide-tables --warehouse snowflake --min-columns 30 --min-dead-ratio 0.25
```

Output per table: severity (critical/high/medium/low), efficiency grade (A–F), SELECT * query count, Time Travel risk flag, and a drop recommendation.

---

### 7. Data Debt Score

The first open-source tool to give your schema a **0–100 Data Debt Score** — a composite health metric across 5 dimensions:

| Dimension | Weight | What it measures |
|-----------|--------|-----------------|
| Column Utilization | 20 pts | % of columns queried recently |
| Table Freshness | 20 pts | % of tables touched in query history |
| Documentation Coverage | 20 pts | % of columns in dbt manifest |
| Compliance Readiness | 20 pts | PII columns free of dead exposure |
| Schema Hygiene | 20 pts | Absence of `_tmp`, `_old`, `_v2`, `_deprecated` antipatterns |

```bash
col-reaper score --warehouse snowflake --manifest manifest.json
```

Output:
```
📊  Data Debt Score — ANALYTICS
════════════════════════════════════════════
🟡  Overall Score: 61 / 100   Grade: C

  Column Utilization     ████████████░░░░░░░░  14.2 / 20
  Table Freshness        ████████████████░░░░  16.0 / 20
  Documentation Coverage ████░░░░░░░░░░░░░░░░   4.0 / 20   ← needs dbt
  Compliance Readiness   ████████████████████  20.0 / 20
  Schema Hygiene         ██████░░░░░░░░░░░░░░   7.0 / 20
```

Grades: **A** ≥ 90 · **B** ≥ 80 · **C** ≥ 65 · **D** ≥ 50 · **F** < 50

---

## Output formats

Every command supports `--format terminal|json` and `--output <file>`. The `scan` command additionally supports `sql`, `html`, and `markdown`.

```bash
# Terminal (default)
col-reaper scan --warehouse snowflake --days 90

# JSON — pipe into your data pipeline
col-reaper score --warehouse snowflake --format json | jq '.[] | select(.grade == "F")'

# SQL migration script
col-reaper scan --warehouse snowflake --days 90 --format sql --output cleanup.sql

# Shareable HTML report
col-reaper scan --warehouse snowflake --days 90 --format html --output report.html
```

---

### 8. Slack digest

Send a weekly schema health summary directly to your data team's Slack channel — no dashboard login required.

```bash
# Set webhook once
export SLACK_WEBHOOK_URL=https://hooks.slack.com/services/T.../B.../xxx

# Preview in terminal first
col-reaper slack --dry-run --warehouse snowflake

# Send to Slack
col-reaper slack --warehouse snowflake

# BigQuery
col-reaper slack --warehouse bigquery --project my-project --days 30
```

The digest includes: Data Debt Score with letter grade, dead column and table counts, compliance exposure, and the top tables to fix first. Week-over-week trend indicators (+2, -5) show whether schema health is improving.

Set up a Slack incoming webhook at [api.slack.com/apps](https://api.slack.com/apps).

---

## Ignore list

Create a `.col-reaper-ignore` file to whitelist columns that should never be flagged:

```
# Ignore these columns even if they appear dead
analytics.orders.legacy_id      # kept for external partner
analytics.users.gdpr_flags      # legal requirement
```

---

## CI/CD integration

Run col-reaper on a schedule to enforce schema hygiene automatically:

```yaml
# .github/workflows/warehouse-hygiene.yml
name: Warehouse hygiene
on:
  schedule:
    - cron: '0 9 * * 1'   # every Monday 9am UTC
  workflow_dispatch:

jobs:
  schema-health:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Install col-reaper
        run: pip install "col-reaper[snowflake]"

      - name: Dead column scan
        env:
          SNOWFLAKE_ACCOUNT: ${{ secrets.SNOWFLAKE_ACCOUNT }}
          SNOWFLAKE_USER: ${{ secrets.SNOWFLAKE_USER }}
          SNOWFLAKE_PASSWORD: ${{ secrets.SNOWFLAKE_PASSWORD }}
          SNOWFLAKE_DATABASE: ANALYTICS
          SNOWFLAKE_WAREHOUSE: COMPUTE_WH
        run: |
          col-reaper scan --warehouse snowflake --days 90 --format json --output dead-columns.json
          col-reaper score --warehouse snowflake --format json --output debt-score.json
          col-reaper compliance --warehouse snowflake --format json --output compliance.json

      - name: Upload reports
        uses: actions/upload-artifact@v4
        with:
          name: schema-health-reports
          path: "*.json"
```

---

## How it works

1. **Fetch schema** — reads `INFORMATION_SCHEMA.COLUMNS` for every column in scope (read-only, metadata only)
2. **Fetch query history** — reads recent queries from:
   - Snowflake: `SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY` (365d) with `INFORMATION_SCHEMA` fallback (7d)
   - BigQuery: `INFORMATION_SCHEMA.JOBS_BY_PROJECT` (180d)
3. **Parse SQL** — every query is parsed with [sqlglot](https://github.com/tobymao/sqlglot) to extract column references; regex fallback handles edge cases
4. **Dead = not referenced** — a column is dead if it appears in zero parsed queries in the lookback window
5. **Score & report** — results flow into 7 analysis modules and are rendered in your chosen format

---

## Security

col-reaper is **strictly read-only**. It never executes DDL or DML against your warehouse.

See [SECURITY.md](SECURITY.md) for:
- Minimum-permission SQL scripts for Snowflake and BigQuery service accounts
- Network traffic audit instructions
- Complete list of what col-reaper reads and what it never touches

---

## Supported warehouses

| Warehouse | Status | Query history source | History depth |
|-----------|--------|---------------------|---------------|
| Snowflake | ✅ Stable | `ACCOUNT_USAGE.QUERY_HISTORY` (+ `INFORMATION_SCHEMA` fallback) | 365 days (7 fallback) |
| BigQuery | ✅ Stable | `INFORMATION_SCHEMA.JOBS_BY_PROJECT` | 180 days |
| Redshift | 🔜 Planned | `STL_QUERY` | 7 days |
| Databricks | 🔜 Planned | `system.access.audit` | 365 days |
| DuckDB | 🔜 Planned | — | — |

---

## Confidence scores

| Score | Meaning |
|-------|---------|
| **high** | Specific name, low false-positive risk |
| **medium** | Short name (≤ 3 chars) — slightly ambiguous |
| **low** | Very common name (`id`, `name`) — review manually |

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for a step-by-step guide on adding new warehouse connectors, analysis modules, and output formats.

---

## License

MIT © 2026 Sanjay Kandimalla
