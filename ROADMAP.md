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

## 🚀 v0.2.0 — More Warehouses (Q1 2027)

- **Redshift** connector (STL_QUERY / SVL_STATEMENTTEXT)
- **Databricks** connector (system.access.audit log)
- **DuckDB** connector (local / MotherDuck)
- Connector plugin API (third-party connectors via entry points)

---

## 📊 v0.3.0 — Deeper Analysis (Q2 2027)

- **Column usage trending** — not just "referenced or not" but how usage
  changed over time (monthly heatmap in HTML report)
- **Table-level summary** — % dead columns per table, surfaced in report
- **Write-reference detection** — distinguish INSERT/UPDATE references from
  SELECT references
- **dbt integration** — parse dbt models to supplement query-history analysis
- **Column lineage awareness** — skip columns that are referenced in dbt
  source definitions even if absent from query history

---

## 🔐 v0.4.0 — Enterprise Features (Q3 2027)

- **Multi-database scan** — scan all databases in one command
- **Scheduled scan mode** — emit JSON to stdout for cron / Airflow integration
- **Slack / Teams notification** — post summary to a webhook after scan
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

*Last updated: 2026-11-30*
