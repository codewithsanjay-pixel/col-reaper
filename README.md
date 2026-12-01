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