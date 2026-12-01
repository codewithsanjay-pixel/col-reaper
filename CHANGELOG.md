# Changelog

All notable changes to col-reaper are documented here.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).  
This project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

---

## [0.4.1] — 2026-12-01

### Fixed
- `col_reaper/__init__.py` `__version__` string corrected to `"0.4.1"` (was
  accidentally left at `"0.3.0"` in the v0.4.0 wheel, so `col-reaper --version`
  reported the wrong version despite the correct package being installed)
- CI workflow: SHA-256 checksum generation moved to after the PyPI upload step
  to prevent `InvalidDistribution: Unknown distribution format: 'SHA256SUMS'`
  error from the `pypa/gh-action-pypi-publish` action
- CI workflow: macOS runners temporarily removed from test matrix due to GitHub
  capacity constraints blocking the release job

---

## [0.4.0] — 2026-12-01

### Added
- **`slack` command** — posts a weekly schema health digest to any Slack channel
  via an incoming webhook; uses Slack Block Kit for rich formatting with headers,
  stat fields, top-offending tables, and a colour-coded Data Debt Score
- **`slack_digest` module** (`col_reaper/slack_digest.py`) — `build_digest()`,
  `send_to_slack()`, `format_digest_terminal()` with trend indicators (week-over-week
  delta for dead columns and score) and zero extra dependencies (stdlib `urllib` only)
- **`--dry-run` flag** on `slack` command — renders the full Block Kit message as
  plain text in the terminal so the digest can be previewed before sending
- **`tests/test_slack_digest.py`** — 7 unit tests covering payload structure,
  trend calculations, top-table aggregation, and terminal rendering

---

## [0.3.0] — 2026-12-01

### Added
- **`wide-tables` command** — finds tables with high dead-column ratios that cause
  Snowflake micro-partition overhead and slow SELECT * queries; flags Time Travel
  storage risk; grades tables A–F by efficiency; supports `--min-columns` and
  `--min-dead-ratio` thresholds
- **`score` command** — Data Debt Score (0–100) across 5 weighted dimensions:
  Column Utilization, Table Freshness, Documentation Coverage, Compliance
  Readiness, and Schema Hygiene; produces a letter grade (A–F) with per-dimension
  breakdown; accepts optional dbt manifest for Documentation score
- **`wide_tables` module** (`col_reaper/wide_tables.py`) — `find_wide_tables()`,
  `format_wide_tables_terminal()`, and `format_wide_tables_json()` with
  severity classification and SELECT * detection
- **`debt_score` module** (`col_reaper/debt_score.py`) — `score_all_schemas()`,
  `format_debt_score_terminal()`, and `format_debt_score_json()` with configurable
  thresholds and dimension weights

### Changed
- `pyproject.toml` version bumped from `0.2.0` → `0.3.0` (synced with `__init__.py`)
- `pyproject.toml` description updated to reflect full platform scope
- `pyproject.toml` keywords expanded: added `dbt`, `compliance`, `gdpr`, `hipaa`,
  `schema-management`, `data-debt`
- `Development Status` classifier changed from `3 - Alpha` to `4 - Beta`
- CI lint step updated: `ruff --fix` + `ruff format` before `git diff --exit-code`
  to handle platform line-ending differences (CRLF on Windows → LF on Linux runner)

### Fixed
- `tests/test_dbt_integration.py` — `pytest.raises(Exception)` → `pytest.raises((ValueError, KeyError, TypeError))` to satisfy ruff B017
- `tests/test_compliance.py`, `test_dead_tables.py`, `test_lineage.py`,
  `test_pii.py`, `test_wide_tables.py` — removed unused `import pytest` (ruff F401)

---

## [0.2.0] — 2026-11-30

### Added
- **`tables` command** — dead table detection (ghost / write-only / rarely-read)
- **`impact` command** — "What breaks if I drop this column?" lineage analysis
- **`compliance` command** — GDPR / HIPAA / CCPA / PCI-DSS / SOC2 / ISO 27001
  PII exposure mapping across 9 identifier categories
- **`dbt-check` command** — cross-reference dbt `manifest.json` against warehouse;
  finds orphaned models, undocumented columns, and shadow columns
- **`explain` command** — explains how col-reaper works and what permissions it needs
- **Dead table module** (`col_reaper/dead_tables.py`) — classifies ghost, write-only,
  and rarely-read tables
- **Impact / lineage module** (`col_reaper/impact.py`, `col_reaper/lineage.py`) —
  CTAS + INSERT INTO lineage with SELECT * dark-usage warnings
- **Compliance module** (`col_reaper/compliance.py`, `col_reaper/pii.py`) —
  PII detection with per-framework rule sets
- **dbt integration module** (`col_reaper/dbt_integration.py`) — manifest parser
  and cross-reference engine
- **Cost estimation** (`col_reaper/cost.py`) — Snowflake credit cost approximation
  per dead column
- **Ignore list** (`col_reaper/ignore.py`) — `.col-reaper-ignore` file support
  for whitelisting columns
- **Scoring module** (`col_reaper/scoring.py`) — confidence scoring engine
- GitHub Actions CI matrix (Python 3.10/3.11/3.12 × ubuntu/macos)
- Dependabot configuration for dependency updates
- Issue templates (bug report, feature request, new connector)
- Pull request template
- Workflow template for weekly warehouse hygiene scans

---

## [0.1.0] — 2026-11-30

### Added
- **Core analysis engine** — dead column detection via query-history parsing
- **Snowflake connector** — ACCOUNT_USAGE.QUERY_HISTORY (365-day) with
  INFORMATION_SCHEMA fallback (7-day); exponential back-off retry on connect
- **BigQuery connector** — INFORMATION_SCHEMA.JOBS_BY_PROJECT with native
  RowIterator pagination; configurable `--bq-region` / `BIGQUERY_REGION`
- **Four-tier column matching** — `db.schema.table.col`, `schema.table.col`,
  `table.col`, bare column name
- **Confidence scoring** — high / medium / low based on identifier specificity
- **Query deduplication** — parse each unique query text once; huge win for
  Tableau / Looker / dbt workloads that re-run identical SQL thousands of times
- **Single-pass last-seen tracking** — O(n) reference building, not O(n²)
- **Streaming fetch** — `fetchmany()` batches for Snowflake; native RowIterator
  for BigQuery; handles millions of rows without loading into RAM
- **SQL injection prevention** — `_safe_identifier()` regex validation on all
  identifier interpolation in both connectors
- **Output formats** — terminal (Rich), JSON, Markdown, SQL DROP, HTML report
- **HTML report** — self-contained dark-theme page with filter, sort, and
  copy-to-clipboard; no external dependencies
- **Dry-run mode** (`--dry-run`) — deprecation COMMENTs instead of DROP
  statements; safe for review workflows
- **Demo mode** (`col-reaper demo`) — 68-column synthetic e-commerce schema,
  no credentials needed
- **`--min-confidence`** flag — filter output to high / medium / low confidence
- **`--fail-on-found`** flag — exit code 1 for CI pipeline integration
- **`--limit`** flag — cap output for first-exploration scans
- **Star-select detection** — warns when SELECT * queries are present (may hide
  true column access)
- **Minimum-privilege documentation** — exact SQL for Snowflake role; exact IAM
  roles for BigQuery (no dataViewer required)
- **SECURITY.md** — zero-data-exfiltration guarantee, network audit instructions
- **CONTRIBUTING.md** — dev setup, project structure, adding a new connector
- Full test suite (50+ tests)
- MIT License

---

[Unreleased]: https://github.com/codewithsanjay-pixel/col-reaper/compare/v0.4.1...HEAD
[0.4.1]: https://github.com/codewithsanjay-pixel/col-reaper/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/codewithsanjay-pixel/col-reaper/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/codewithsanjay-pixel/col-reaper/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/codewithsanjay-pixel/col-reaper/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/codewithsanjay-pixel/col-reaper/releases/tag/v0.1.0
