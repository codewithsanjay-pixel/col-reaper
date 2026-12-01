# Changelog

All notable changes to col-reaper are documented here.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).  
This project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Added
- Initial public release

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
- Full test suite (50 tests)
- GitHub Actions CI matrix (Python 3.9 – 3.12, Ubuntu / macOS)
- MIT License

---

[Unreleased]: https://github.com/codewithsanjay-pixel/col-reaper/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/codewithsanjay-pixel/col-reaper/releases/tag/v0.1.0
