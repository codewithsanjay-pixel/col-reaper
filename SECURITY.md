# Security Policy

## Zero Data Exfiltration Guarantee

**col-reaper never reads, transmits, or stores your actual data.**

It only reads *metadata*:
- Column names and data types (`INFORMATION_SCHEMA.COLUMNS`)
- SQL query text from your warehouse's own query history views

Your data rows are never touched. No network calls are made to any external service.
All analysis runs in memory on the machine where you run col-reaper, and nothing is
persisted beyond the duration of the scan.

---

## Minimum-Privilege Setup

You should create a **dedicated read-only role** for col-reaper. Never run it as
`ACCOUNTADMIN` or with any role that has write access.

### Snowflake: Minimum Permissions

```sql
-- ============================================================
-- col-reaper minimum-privilege role for Snowflake
-- Run as ACCOUNTADMIN (one-time setup)
-- ============================================================

-- 1. Create a dedicated role
CREATE ROLE IF NOT EXISTS COL_REAPER_ROLE;

-- 2. Grant access to query history (pick ONE option below)

-- Option A: ACCOUNT_USAGE (recommended — gives 365 days of history)
-- This requires the role to have SELECT on SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
GRANT IMPORTED PRIVILEGES ON DATABASE SNOWFLAKE TO ROLE COL_REAPER_ROLE;

-- Option B: INFORMATION_SCHEMA only (no special grants, but limited to 7 days)
-- (no additional grants needed — INFORMATION_SCHEMA is accessible to all roles
--  for the databases they can USE)

-- 3. Grant USAGE on the databases you want to scan (read-only)
-- Replace ANALYTICS, WAREHOUSE with your actual database names.
GRANT USAGE ON DATABASE ANALYTICS TO ROLE COL_REAPER_ROLE;
GRANT USAGE ON DATABASE WAREHOUSE TO ROLE COL_REAPER_ROLE;

-- 4. Grant USAGE on all schemas in those databases (read-only)
GRANT USAGE ON ALL SCHEMAS IN DATABASE ANALYTICS TO ROLE COL_REAPER_ROLE;
GRANT USAGE ON ALL SCHEMAS IN DATABASE WAREHOUSE TO ROLE COL_REAPER_ROLE;

-- If you add schemas in the future, run:
GRANT USAGE ON FUTURE SCHEMAS IN DATABASE ANALYTICS TO ROLE COL_REAPER_ROLE;
GRANT USAGE ON FUTURE SCHEMAS IN DATABASE WAREHOUSE TO ROLE COL_REAPER_ROLE;

-- 5. Grant SELECT on INFORMATION_SCHEMA (for column listing)
-- This is automatic: any role with USAGE on a schema can read its INFORMATION_SCHEMA.

-- 6. Grant usage on a compute warehouse (use a small one — metadata queries are cheap)
GRANT USAGE ON WAREHOUSE COL_REAPER_WH TO ROLE COL_REAPER_ROLE;

-- 7. Create a service user and assign the role
CREATE USER IF NOT EXISTS COL_REAPER_SVC
    PASSWORD = '<strong-random-password>'
    DEFAULT_ROLE = COL_REAPER_ROLE
    DEFAULT_WAREHOUSE = COL_REAPER_WH
    COMMENT = 'Service account for col-reaper dead-column scanner';

GRANT ROLE COL_REAPER_ROLE TO USER COL_REAPER_SVC;

-- ============================================================
-- What this role can do:
--   ✓ Read column metadata (INFORMATION_SCHEMA.COLUMNS)
--   ✓ Read query history text (ACCOUNT_USAGE.QUERY_HISTORY)
--   ✗ Cannot read any table data
--   ✗ Cannot write, insert, update, or delete anything
--   ✗ Cannot create or drop any objects
--   ✗ Cannot access other databases
-- ============================================================
```

### BigQuery: Minimum IAM Roles

Assign these two **predefined roles** to a dedicated service account:

| Role | Why it is needed |
|------|-----------------|
| `roles/bigquery.metadataViewer` | Read `INFORMATION_SCHEMA.COLUMNS` and dataset metadata |
| `roles/bigquery.resourceViewer` | Read `INFORMATION_SCHEMA.JOBS_BY_PROJECT` (query history) |

```bash
# Create a dedicated service account
gcloud iam service-accounts create col-reaper-svc \
  --display-name="col-reaper dead-column scanner"

# Grant minimum roles at the PROJECT level
gcloud projects add-iam-policy-binding YOUR_PROJECT_ID \
  --member="serviceAccount:col-reaper-svc@YOUR_PROJECT_ID.iam.gserviceaccount.com" \
  --role="roles/bigquery.metadataViewer"

gcloud projects add-iam-policy-binding YOUR_PROJECT_ID \
  --member="serviceAccount:col-reaper-svc@YOUR_PROJECT_ID.iam.gserviceaccount.com" \
  --role="roles/bigquery.resourceViewer"

# Generate a key file (store it securely, never commit it)
gcloud iam service-accounts keys create col-reaper-key.json \
  --iam-account=col-reaper-svc@YOUR_PROJECT_ID.iam.gserviceaccount.com

export GOOGLE_APPLICATION_CREDENTIALS=col-reaper-key.json
```

**What this service account can do:**
- ✅ Read column metadata from `INFORMATION_SCHEMA`
- ✅ Read job/query history from `JOBS_BY_PROJECT`
- ❌ Cannot read any table data (`bigquery.dataViewer` is NOT granted)
- ❌ Cannot write, modify, or delete anything
- ❌ Cannot run new queries (only reads pre-existing query history)

---

## Network Traffic

col-reaper makes exactly two types of outbound connections:

1. **To your warehouse** — using the official Snowflake or BigQuery SDK/connector.
   The connection goes to the same endpoint your existing analytics tools use.
2. **Nowhere else** — no telemetry, no analytics, no license checks, no update pings.

You can verify this yourself:
```bash
# Run col-reaper under strace / dtruss to audit syscalls
strace -e trace=network -f col-reaper scan --warehouse snowflake --days 90

# Or use a network proxy and inspect traffic
# col-reaper respects HTTP_PROXY / HTTPS_PROXY env vars set by the connectors.
```

---

## What col-reaper reads and what it does NOT read

| What it reads | Purpose |
|--------------|---------|
| `INFORMATION_SCHEMA.COLUMNS` | Column names, table names, data types |
| `ACCOUNT_USAGE.QUERY_HISTORY` (Snowflake) | SQL query *text* only — not results |
| `INFORMATION_SCHEMA.JOBS_BY_PROJECT` (BigQuery) | SQL query *text* only — not results |

| What it NEVER reads | |
|--------------------|--|
| Table row data | col-reaper has no `SELECT * FROM your_table` |
| Passwords or secrets | Not stored, not logged |
| Personal/PII columns | Column *names* only, never column *values* |
| Credentials | Passed as env vars, never written to disk by col-reaper |

---

## Reporting a Vulnerability

If you discover a security issue in col-reaper, please **do not open a public issue.**

Instead, email: **security@col-reaper** (or open a private GitHub security advisory).

Please include:
- Description of the vulnerability
- Steps to reproduce
- Potential impact

We will respond within 48 hours and issue a patch within 7 days for critical issues.

---

## Open Source Verification

col-reaper is fully open source (MIT license). You can:
- Read the source: `col_reaper/connectors/` — all SQL queries are visible
- Audit network calls: `grep -r "requests\|urllib\|http" col_reaper/` (you won't find any)
- Run in a network-isolated environment with egress only to your warehouse

```bash
# Quick audit: list all outbound-network imports
grep -rn "import requests\|import urllib\|import http\|import socket" col_reaper/
# Expected output: nothing (col-reaper has no such imports)
```
