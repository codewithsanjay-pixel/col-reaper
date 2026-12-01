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
       - bigquery.tables.list
       - bigquery.jobs.list
     on the project being scanned.

Required environment variables (or pass as constructor args):
  GOOGLE_CLOUD_PROJECT  — your GCP project ID
  BIGQUERY_DATASET      — (optional) limit scan to one dataset
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Optional

from col_reaper.connectors.base import BaseConnector, ColumnInfo, QueryRecord


class BigQueryConnector(BaseConnector):
    """
    Connector for Google BigQuery.

    Example
    -------
    >>> conn = BigQueryConnector(
    ...     project="my-gcp-project",
    ...     dataset="analytics",           # optional
    ... )
    >>> columns = conn.get_columns()
    >>> queries = conn.get_query_history(since_days=90)
    """

    def __init__(
        self,
        project: Optional[str] = None,
        dataset: Optional[str] = None,
        credentials_path: Optional[str] = None,
    ) -> None:
        self.project = project or os.environ.get("GOOGLE_CLOUD_PROJECT", "")
        self.dataset = dataset or os.environ.get("BIGQUERY_DATASET", "")
        self.credentials_path = credentials_path or os.environ.get(
            "GOOGLE_APPLICATION_CREDENTIALS", ""
        )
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
    ) -> list[ColumnInfo]:
        """
        Fetch all columns from INFORMATION_SCHEMA.COLUMNS.

        In BigQuery:
          - database → project
          - schema   → dataset

        Args:
            database: GCP project (defaults to self.project).
            schema:   BigQuery dataset name (defaults to self.dataset if set).
        """
        client = self._get_client()
        project = database or self.project
        dataset_filter = schema or self.dataset

        columns: list[ColumnInfo] = []

        if dataset_filter:
            # Scan one specific dataset
            datasets = [dataset_filter]
        else:
            # Scan all datasets in the project
            datasets = [ds.dataset_id for ds in client.list_datasets()]

        for ds_id in datasets:
            query = f"""
                SELECT
                    '{project}' AS table_catalog,
                    table_schema,
                    table_name,
                    column_name,
                    data_type
                FROM `{project}`.`{ds_id}`.INFORMATION_SCHEMA.COLUMNS
                WHERE table_schema NOT IN ('INFORMATION_SCHEMA')
                ORDER BY table_schema, table_name, ordinal_position
            """
            try:
                rows = client.query(query).result()
                for row in rows:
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
                # Skip datasets we can't read (e.g. permission denied)
                continue

        return columns

    def get_query_history(
        self,
        since_days: int = 90,
        database: Optional[str] = None,
    ) -> list[QueryRecord]:
        """
        Fetch recent SELECT queries from INFORMATION_SCHEMA.JOBS_BY_PROJECT.

        Requires bigquery.jobs.list permission on the project.
        """
        client = self._get_client()
        project = database or self.project

        query = f"""
            SELECT
                query,
                creation_time,
                statement_type,
                default_dataset.project_id AS db,
                default_dataset.dataset_id AS schema_id
            FROM `{project}`.`region-us`.INFORMATION_SCHEMA.JOBS_BY_PROJECT
            WHERE
                creation_time >= TIMESTAMP_SUB(
                    CURRENT_TIMESTAMP(), INTERVAL {since_days} DAY
                )
                AND statement_type = 'SELECT'
                AND state = 'DONE'
                AND error_result IS NULL
                AND query IS NOT NULL
            ORDER BY creation_time DESC
            LIMIT 50000
        """

        records: list[QueryRecord] = []
        try:
            rows = client.query(query).result()
            for row in rows:
                q_text, created_at, stmt_type, db_name, schema_name = (
                    row[0],
                    row[1],
                    row[2],
                    row[3],
                    row[4],
                )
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
            raise RuntimeError(
                f"Failed to fetch BigQuery job history: {exc}\n"
                "Ensure the service account has bigquery.jobs.list permission."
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
