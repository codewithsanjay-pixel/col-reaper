# Contributing to col-reaper

Thank you for wanting to make col-reaper better. This guide covers everything you
need to go from "I found a bug" or "I have an idea" to a merged pull request.

---

## Table of Contents

- [Code of Conduct](#code-of-conduct)
- [Getting started](#getting-started)
- [Project structure](#project-structure)
- [Running the tests](#running-the-tests)
- [How to add a new warehouse connector](#how-to-add-a-new-warehouse-connector)
- [Pull request checklist](#pull-request-checklist)
- [Reporting bugs](#reporting-bugs)

---

## Code of Conduct

Be kind and constructive. We follow the
[Contributor Covenant](https://www.contributor-covenant.org/version/2/1/code_of_conduct/).

---

## Getting started

```bash
# 1. Fork and clone
git clone https://github.com/YOUR_USERNAME/col-reaper.git
cd col-reaper

# 2. Create a virtual environment
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# 3. Install in editable mode with dev extras
pip install -e ".[dev]"

# 4. Run the test suite
pytest tests/ -v

# 5. Run the linter
ruff check col_reaper/ tests/
```

You should see all tests pass and no lint errors before making changes.

---

## Project structure

```
col-reaper/
├── col_reaper/
│   ├── __init__.py          # version
│   ├── cli.py               # Click CLI entrypoint
│   ├── analyzer.py          # Dead-column detection logic
│   ├── reporter.py          # Output formatters (terminal, json, markdown, sql, html)
│   └── connectors/
│       ├── base.py          # ColumnInfo, QueryRecord, DeadColumn, BaseConnector
│       ├── snowflake.py     # Snowflake connector
│       └── bigquery.py      # BigQuery connector
├── tests/
│   ├── test_analyzer.py     # Unit tests for analyzer logic
│   ├── test_reporter.py     # Unit tests for reporters
│   └── test_cli.py          # CLI integration tests (dry-run, demo)
├── SECURITY.md              # Minimum permissions + zero-exfiltration docs
├── CONTRIBUTING.md          # This file
└── pyproject.toml
```

The most important invariant: **col-reaper is strictly read-only.**
No connector may ever execute an INSERT, UPDATE, DELETE, CREATE, DROP, or ALTER.
The test suite checks this — keep it that way.

---

## Running the tests

```bash
# All tests
pytest tests/ -v

# With coverage
pytest tests/ -v --cov=col_reaper --cov-report=term-missing

# Just the analyzer
pytest tests/test_analyzer.py -v

# Just the reporter
pytest tests/test_reporter.py -v
```

Tests use only stdlib + sqlglot + rich — no warehouse connections required.
Connector tests are unit-tested with mocks; there are no live integration tests in CI.

---

## How to add a new warehouse connector

Adding support for Redshift, Databricks, DuckDB, or any other warehouse takes about
150 lines of code. Here is the step-by-step guide.

### 1. Create `col_reaper/connectors/<warehouse>.py`

```python
"""
<Warehouse> connector for col-reaper.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Optional

from col_reaper.connectors.base import BaseConnector, ColumnInfo, QueryRecord


class <Warehouse>Connector(BaseConnector):

    def __init__(self, ...):
        # Read connection params from constructor args or env vars
        ...

    def test_connection(self) -> bool:
        """Return True if the connection works."""
        ...

    def get_columns(
        self,
        database: Optional[str] = None,
        schema: Optional[str] = None,
    ) -> list[ColumnInfo]:
        """
        Return every column in scope as ColumnInfo objects.
        Query INFORMATION_SCHEMA.COLUMNS or the warehouse equivalent.
        NEVER read table row data.
        """
        ...

    def get_query_history(
        self,
        since_days: int = 90,
        database: Optional[str] = None,
    ) -> list[QueryRecord]:
        """
        Return recent SELECT queries from the warehouse's query log.
        Return only query TEXT — not results, not row data.
        """
        ...

    def close(self) -> None:
        """Release the connection."""
        ...

    def __enter__(self): return self
    def __exit__(self, *a): self.close()
```

### 2. Register the connector in `col_reaper/cli.py`

Add `"<warehouse>"` to the `WAREHOUSES` list and add a `_build_<warehouse>_connector`
function following the existing pattern. Add hidden CLI options for the connection
params (`--<wh>-host`, `--<wh>-port`, etc.) with matching env var names.

### 3. Add optional dependency in `pyproject.toml`

```toml
[project.optional-dependencies]
<warehouse> = ["<warehouse-python-driver>>=x.y"]
all = ["col-reaper[snowflake,bigquery,<warehouse>]"]
```

### 4. Write tests

Add `tests/test_connector_<warehouse>.py` with at least:
- `test_get_columns_returns_column_info_objects`
- `test_get_query_history_returns_query_records`
- `test_get_query_history_filters_by_days`
- `test_connector_is_read_only` — assert no DDL/DML in any SQL the connector executes

Use `unittest.mock.MagicMock` to mock the driver — no live connection needed.

### 5. Update the README

Add your warehouse to the "Supported warehouses" table and the "Quick start" section.

---

## Pull request checklist

Before opening a PR, make sure:

- [ ] `pytest tests/ -v` passes with no failures
- [ ] `ruff check col_reaper/ tests/` reports no errors
- [ ] New code has docstrings on public functions and classes
- [ ] New connector follows the read-only invariant (no DDL/DML)
- [ ] `SECURITY.md` is updated if new permissions are required
- [ ] `README.md` is updated if the user-facing interface changed
- [ ] PR description explains *what* changed and *why*

---

## Reporting bugs

Open a GitHub issue with:

1. **What you expected** to happen
2. **What actually happened** (include the full error message)
3. **How to reproduce** it (minimal example)
4. Your Python version (`python --version`) and col-reaper version (`col-reaper --version`)
5. Your warehouse type and version (if known)

For security vulnerabilities, see [SECURITY.md](SECURITY.md) — please do not open
a public issue for security bugs.
