# col-reaper Roadmap

This document describes the planned direction for col-reaper.
It is not a binding commitment — priorities can shift based on community feedback.

To influence priorities, open a [GitHub Discussion](https://github.com/codewithsanjay-pixel/col-reaper/discussions)
or add a 👍 to an existing issue.

---

## ✅ v0.1.0 — Foundation (Released 2026-11-30)

- Snowflake connector (ACCOUNT_USAGE + INFORMATION_SCHEMA fallback)
- BigQuery connector (JOBS_BY_PROJECT with region support)
- Four-tier column matching (db.schema.table.col → bare name)
- Confidence scoring (high / medium / low)
- Query deduplication (huge win for BI-heavy orgs)
- Output formats: terminal, JSON, Markdown, SQL, HTML
- Dry-run mode (deprecation COMMENTs, no DROP statements)
- Demo mode (no credentials needed)
- CI integration with `--fail-on-found`

---

## ✅ v0.2.0 — Platform Expansion (Released 2026-11-30)

- Dead table detection (ghost / write-only / rarely-read)
- Impact analysis — "What breaks if I drop this column?"
- GDPR / HIPAA / CCPA / PCI-DSS / SOC2 compliance analysis
- dbt manifest cross-reference
- Column lineage (CTAS + INSERT INTO)
- Cost estimation (Snowflake credit approximation)
- Ignore list (`.col-reaper-ignore`)
- GitHub Actions CI matrix

---

## ✅ v0.3.0 — Deeper Analysis (Released 2026-12-01)

- Wide-table detector — micro-partition overhead, SELECT * cost, Time Travel risk
- Data Debt Score (0–100) — composite health metric across 5 dimensions
- Efficiency grading (A–F) per table and schema
- Beta-quality release (classifier: `4 - Beta`)

---

## ✅ v0.4.0 — Slack Integration (Released 2026-12-01)

- **`col-reaper slack`** command — posts a weekly schema health digest to any
  Slack channel via an incoming webhook
- Block Kit message with score, dead columns/tables, compliance issues, and
  top-offending tables; trend indicators (week-over-week delta)
- `--dry-run` flag for safe terminal preview before sending
- Zero new dependencies (uses stdlib `urllib` only)

---

## 🚀 v0.5.0 — More Warehouses (Q1 2027)

- **Redshift** connector (STL_QUERY / SVL_STATEMENTTEXT)
- **Databricks** connector (system.access.audit log)
- **DuckDB** connector (local / MotherDuck)
- Connector plugin API (third-party connectors via entry points)

---

## 📊 v0.6.0 — Intelligence Layer (Q2 2027)

- **Column Archaeology** — git blame integration to show who added a column,
  when, and from which PR; surfaces the original business intent
- **Dead column heat map** — 30/60/90/180-day windows showing staleness trend
  per column; identify accelerating decay before it becomes permanent
- **Column usage trending** — not just "referenced or not" but how usage
  changed over time (monthly heatmap in HTML report)
- **Write-reference detection** — distinguish INSERT/UPDATE references from
  SELECT references in impact scoring

---

## 🔐 v0.7.0 — Enterprise Features (Q3 2027)

- **Owner notification workflow** — open GitHub issues or post to Slack when
  a column crosses a staleness threshold; configurable per schema/team
- **Multi-database scan** — scan all databases in one command
- **Scheduled scan mode** — emit JSON to stdout for cron / Airflow integration
- **GitHub Actions action** — `codewithsanjay-pixel/col-reaper-action@v1`
- **Config file** (`.col-reaper.yml`) — persist exclude lists, confidence
  thresholds, and output format settings
- **Signed releases** — GPG-signed GitHub releases + SHA-256 checksums

---

## 💡 Future Ideas (Backlog)

These are not scheduled but have strong community interest:

- PostgreSQL connector (pg_stat_statements)
- Trino / Presto connector
- Interactive TUI (textual-based terminal UI for explore-then-drop workflow)
- VS Code extension (hover to show column usage stats)
- API server mode (REST endpoint for dashboard integration)
- Column rename detection (fuzzy match to catch renames, not just drops)
- Slack / Teams notification on scan completion

---

## Decision Process

- **Bug fixes** are merged as soon as they are ready.
- **Minor features** (new output format, new flag) need one maintainer approval.
- **New connectors** need tests covering the happy path and at least one error
  path before merge.
- **Breaking changes** (removed flags, changed output schema) are only made in
  major version bumps and are announced in CHANGELOG.md at least one minor
  release ahead.

---

*Last updated: 2026-12-01*
