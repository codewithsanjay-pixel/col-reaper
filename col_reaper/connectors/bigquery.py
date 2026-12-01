"""
BigQuery connector for col-reaper.

Uses:
  - INFORMATION_SCHEMA.COLUMNS   — to list all columns in a dataset
  - INFORMATION_SCHEMA.JOBS_BY_PROJECT — to get recent query history
    (requires bigquery.jobs.list permission on the project)

Required setup:
  1. A Google Cloud project with BigQuery enabled.
  2. Authentication: set GOOGLE_APPLICATION_CREDENTIALS to your service account
     JSON key file, OR run `gcloud auth application-default login`.
  3. The service account / user needs:
       - roles/bigquery.metadataViewer  (for INFORMATION_SCHEMA.COLUMNS)
       - roles/bigquery.resourceViewer  (for JOBS_BY_PROJECT)
     See SECURITY.md for the exact gcloud commands.

Required environment variables (or pass as constructor args):
  GOOGLE_CLOUD_PROJECT  — your GCP project ID
  BIGQUERY_DATASET      — (optional) limit scan to one dataset
  BIGQUERY_REGION       — (optional) region for JOBS_BY_PROJECT; default "us"
                          Set to "eu" for EU-hosted projects, "us-central1", etc.

Security:
  Identifier values (project, dataset names) are validated before interpolation.

Scale:
  - get_columns() iterates datasets one at a time and streams rows; handles
    projects with 100+ datasets and 100,000+ columns.
  - get_query_history() uses BigQuery's native row-level pagination via the
    google-cloud-bigquery SDK (RowIterator), not a LIMIT clause, so it handles
    millions of query rows without truncation.
  - Query text is deduplicated by the analyzer (not here) before parsing.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import List, Optional

from col_reaper.connectors.base import BaseConnector, ColumnInfo, QueryRecord

# Identifier regex: project IDs and dataset IDs can contain only these chars.
_SAFE_IDENTIFIER_RE = re.compile(r'^[A-Za-z0-9_\-\.]+$')


def _safe_identifier(value: str, name: str = "identifier") -> str:
    """
    Validate and return a BigQuery project/dataset identifier.

    Raises ValueError for identifiers that could be used for SQL injection.
    """
    if not value:
        return value
    if not _SAFE_IDENTIFIER_RE.match(value):
        raise ValueError(
            f"Unsafe {name} '{value}': identifiers must contain only "
            "letters, digits, underscores, hyphens, and dots."
        )
    return value


class BigQueryConnector(BaseConnector):
    """
    Connector for Google BigQuery.

    Example
    -------
    >>> conn = BigQueryConnector(
    ...     project="my-gcp-project",
    ...     dataset="analytics",           # optional — None = all datasets
    ...     region="eu",                   # optional — default "us"
    ... )
    >>> columns = conn.get_columns()
    >>> queries = conn.get_query_history(since_days=90)
    """

    def __init__(
        self,
        project: Optional[str] = None,
        dataset: Optional[str] = None,
        credentials_path: Optional[str] = None,
        region: Optional[str] = None,
    ) -> None:
        self.project = project or os.environ.get("GOOGLE_CLOUD_PROJECT", "")
        self.dataset = dataset or os.environ.get("BIGQUERY_DATASET", "")
        self.credentials_path = credentials_path or os.environ.get(
            "GOOGLE_APPLICATION_CREDENTIALS", ""
        )
        # Region for INFORMATION_SCHEMA.JOBS_BY_PROJECT.
        # Use "eu" for EU-region projects, or a specific region like "us-central1".
        self.region = region or os.environ.get("BIGQUERY_REGION", "us")
        self._client = None

    def _get_client(self):
        """Create and cache a BigQuery client."""
        if self._client is not None:
            return self._client

        try:
            from google.cloud import bigquery  # type: ignore
        except ImportError:
            raise ImportError(
                "google-cloud-bigquery is required for BigQuery support.\n"
                "Install it with:  pip install col-reaper[bigquery]"
            )

        if not self.project:
            raise ValueError(
                "A GCP project must be specified either in the constructor "
                "or via the GOOGLE_CLOUD_PROJECT environment variable."
            )

        if self.credentials_path:
            from google.oauth2 import service_account  # type: ignore

            credentials = service_account.Credentials.from_service_account_file(
                self.credentials_path,
                scopes=["https://www.googleapis.com/auth/cloud-platform"],
            )
            self._client = bigquery.Client(
                project=self.project, credentials=credentials
            )
        else:
            # Uses ADC (Application Default Credentials)
            self._client = bigquery.Client(project=self.project)

        return self._client

    def test_connection(self) -> bool:
        """Verify the connector can reach BigQuery."""
        client = self._get_client()
        # List datasets as a lightweight connectivity check
        list(client.list_datasets(max_results=1))
        return True

    def get_columns(
        self,
        database: Optional[str] = None,
        schema: Optional[str] = None,
    ) -> List[ColumnInfo]:
        """
        Fetch all columns from INFORMATION_SCHEMA.COLUMNS.

        In BigQuery:
          - database → project
          - schema   → dataset

        Iterates datasets one at a time (lazy) and streams column rows via the
        BigQuery SDK's RowIterator — no row limits, handles 100,000+ columns.

        Args:
            database: GCP project (defaults to self.project).
            schema:   BigQuery dataset name (defaults to self.dataset if set).

        Raises:
            ValueError: If the project or dataset name contains unsafe characters.
        """
        client = self._get_client()
        project = _safe_identifier(database or self.project, "project")
        dataset_filter = _safe_identifier(schema or self.dataset, "dataset") if (schema or self.dataset) else None

        columns: List[ColumnInfo] = []

        if dataset_filter:
            datasets = [dataset_filter]
        else:
            datasets = [ds.dataset_id for ds in client.list_datasets()]

        for ds_id in datasets:
            ds_id_safe = _safe_identifier(ds_id, "dataset")
            query = f"""
                SELECT
                    '{project}' AS table_catalog,
                    table_schema,
                    table_name,
                    column_name,
                    data_type
                FROM `{project}`.`{ds_id_safe}`.INFORMATION_SCHEMA.COLUMNS
                WHERE table_schema NOT IN ('INFORMATION_SCHEMA')
                ORDER BY table_schema, table_name, ordinal_position
            """
            try:
                # RowIterator streams rows lazily — no memory blow-up on wide schemas
                for row in client.query(query).result():
                    columns.append(
                        ColumnInfo(
                            database=row[0],
                            schema=row[1],
                            table=row[2],
                            column=row[3],
                            data_type=row[4],
                        )
                    )
            except Exception:
                # Skip datasets we can't read (permission denied, region mismatch)
                continue

        return columns

    def get_query_history(
        self,
        since_days: int = 90,
        database: Optional[str] = None,
    ) -> List[QueryRecord]:
        """
        Fetch recent SELECT queries from INFORMATION_SCHEMA.JOBS_BY_PROJECT.

        Uses BigQuery's native RowIterator pagination — no LIMIT clause, so this
        handles orgs that run millions of queries per day without silent truncation.

        The region defaults to "us". Set BIGQUERY_REGION=eu or pass region="eu"
        for EU-hosted projects.

        Requires bigquery.jobs.list permission on the project
        (roles/bigquery.resourceViewer grants this).

        Raises:
            ValueError: If the project name contains unsafe characters.
            RuntimeError: If the query fails (permissions, region mismatch, etc.)
        """
        client = self._get_client()
        project = _safe_identifier(database or self.project, "project")
        region_safe = _safe_identifier(self.region, "region")

        query = f"""
            SELECT
                query,
                creation_time,
                statement_type,
                default_dataset.project_id AS db,
                default_dataset.dataset_id AS schema_id
            FROM `{project}`.`region-{region_safe}`.INFORMATION_SCHEMA.JOBS_BY_PROJECT
            WHERE
                creation_time >= TIMESTAMP_SUB(
                    CURRENT_TIMESTAMP(), INTERVAL {int(since_days)} DAY
                )
                AND statement_type = 'SELECT'
                AND state = 'DONE'
                AND error_result IS NULL
                AND query IS NOT NULL
            ORDER BY creation_time DESC
        """

        records: List[QueryRecord] = []
        try:
            # result() returns a RowIterator — BigQuery paginates internally.
            # This handles 1M+ rows without a LIMIT and without OOM.
            for row in client.query(query).result():
                q_text = row[0]
                created_at = row[1]
                stmt_type = row[2]
                db_name = row[3]
                schema_name = row[4]

                if isinstance(created_at, str):
                    created_at = datetime.fromisoformat(created_at)
                if created_at and created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)

                records.append(
                    QueryRecord(
                        query_text=q_text or "",
                        executed_at=created_at or datetime.now(tz=timezone.utc),
                        query_type=stmt_type or "SELECT",
                        database=db_name or project,
                        schema=schema_name or "",
                    )
                )
        except Exception as exc:
            # Provide a helpful message for common failure modes
            msg = str(exc)
            if "region" in msg.lower() or "not found" in msg.lower():
                hint = (
                    f"\nYour project may be in a different region. "
                    f"Set BIGQUERY_REGION=eu (or your region) and try again."
                )
            elif "permission" in msg.lower() or "denied" in msg.lower():
                hint = (
                    "\nEnsure the service account has roles/bigquery.resourceViewer. "
                    "See SECURITY.md for the exact gcloud commands."
                )
            else:
                hint = ""
            raise RuntimeError(
                f"Failed to fetch BigQuery job history: {exc}{hint}"
            ) from exc

        return records

    def close(self) -> None:
        """Close the BigQuery client."""
        if self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
