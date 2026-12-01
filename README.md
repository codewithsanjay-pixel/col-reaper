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

col-reaper ships with **10 CLI commands** covering the full schema management lifecycle:
