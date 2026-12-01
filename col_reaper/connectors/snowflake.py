"""
Snowflake connector for col-reaper.

Uses:
  - INFORMATION_SCHEMA.COLUMNS   — to list all columns in scope
  - ACCOUNT_USAGE.QUERY_HISTORY  — to get recent query text (requires ACCOUNTADMIN
    or SNOWFLAKE database access; falls back to INFORMATION_SCHEMA.QUERY_HISTORY
    for the last 7 days if ACCOUNT_USAGE is not accessible)

Required environment variables (or pass as constructor args):
  SNOWFLAKE_ACCOUNT   — e.g. xy12345.us-east-1
  SNOWFLAKE_USER      — your Snowflake username
  SNOWFLAKE_PASSWORD  — your Snowflake password  (or use key-pair / SSO)
  SNOWFLAKE_DATABASE  — default database to scan
  SNOWFLAKE_WAREHOUSE — compute warehouse to use for metadata queries
  SNOWFLAKE_ROLE      — (optional) role to assume
  SNOWFLAKE_SCHEMA    — (optional) default schema
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Optional

from col_reaper.connectors.base import BaseConnector, ColumnInfo, QueryRecord


class SnowflakeConnector(BaseConnector):
    """
    Connector for Snowflake data warehouse.

    Example
    -------
    >>> conn = SnowflakeConnector(
    ...     account="xy12345.us-east-1",
    ...     user="myuser",
    ...     password="mypassword",
    ...     database="ANALYTICS",
    ...     warehouse="COMPUTE_WH",
    ... )
    >>> columns = conn.get_columns(schema="PUBLIC")
    >>> queries = conn.get_query_history(since_days=90)
    """

    def __init__(
        self,
        account: Optional[str] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
        database: Optional[str] = None,
        warehouse: Optional[str] = None,
        role: Optional[str] = None,
        schema: Optional[str] = None,
        private_key_path: Optional[str] = None,
    ) -> None:
        self.account = account or os.environ.get("SNOWFLAKE_ACCOUNT", "")
        self.user = user or os.environ.get("SNOWFLAKE_USER", "")
        self.password = password or os.environ.get("SNOWFLAKE_PASSWORD", "")
        self.database = database or os.environ.get("SNOWFLAKE_DATABASE", "")
        self.warehouse = warehouse or os.environ.get("SNOWFLAKE_WAREHOUSE", "")
        self.role = role or os.environ.get("SNOWFLAKE_ROLE", "")
        self.schema = schema or os.environ.get("SNOWFLAKE_SCHEMA", "")
        self.private_key_path = private_key_path

        self._conn = None

    def _connect(self):
        """Create and cache a Snowflake connection."""
        if self._conn is not None:
            return self._conn

        try:
            import snowflake.connector  # type: ignore
        except ImportError:
            raise ImportError(
                "snowflake-connector-python is required for Snowflake support.\n"
                "Install it with:  pip install col-reaper[snowflake]"
            )

        connect_kwargs: dict = {
            "account": self.account,
            "user": self.user,
            "database": self.database,
        }

        if self.password:
            connect_kwargs["password"] = self.password
        elif self.private_key_path:
            connect_kwargs["private_key"] = self._load_private_key()

        if self.warehouse:
            connect_kwargs["warehouse"] = self.warehouse
        if self.role:
            connect_kwargs["role"] = self.role
        if self.schema:
            connect_kwargs["schema"] = self.schema

        self._conn = snowflake.connector.connect(**connect_kwargs)
        return self._conn

    def _load_private_key(self) -> bytes:
        """Load a PEM private key for key-pair authentication."""
        from cryptography.hazmat.primitives.serialization import (
            Encoding,
            NoEncryption,
            PrivateFormat,
            load_pem_private_key,
        )

        with open(self.private_key_path, "rb") as f:
            private_key = load_pem_private_key(f.read(), password=None)
        return private_key.private_bytes(
            encoding=Encoding.DER,
            format=PrivateFormat.PKCS8,
            encryption_algorithm=NoEncryption(),
        )

    def test_connection(self) -> bool:
        """Verify the connector can reach Snowflake."""
        conn = self._connect()
        cur = conn.cursor()
        cur.execute("SELECT CURRENT_VERSION()")
        result = cur.fetchone()
        cur.close()
        return result is not None

    def get_columns(
        self,
        database: Optional[str] = None,
        schema: Optional[str] = None,
    ) -> list[ColumnInfo]:
        """
        Fetch all columns from INFORMATION_SCHEMA.COLUMNS.

        Excludes system databases (SNOWFLAKE, SNOWFLAKE_SAMPLE_DATA).
        """
        db = database or self.database
        if not db:
            raise ValueError(
                "A database must be specified either in the constructor "
                "or via the SNOWFLAKE_DATABASE environment variable."
            )

        conn = self._connect()
        cur = conn.cursor()

        schema_filter = f"AND TABLE_SCHEMA = '{schema.upper()}'" if schema else ""

        query = f"""
            SELECT
                TABLE_CATALOG,
                TABLE_SCHEMA,
                TABLE_NAME,
                COLUMN_NAME,
                DATA_TYPE
            FROM {db}.INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA NOT IN ('INFORMATION_SCHEMA')
            {schema_filter}
            ORDER BY TABLE_SCHEMA, TABLE_NAME, ORDINAL_POSITION
        """

        cur.execute(query)
        rows = cur.fetchall()
        cur.close()

        return [
            ColumnInfo(
                database=row[0],
                schema=row[1],
                table=row[2],
                column=row[3],
                data_type=row[4],
            )
            for row in rows
        ]

    def get_query_history(
        self,
        since_days: int = 90,
        database: Optional[str] = None,
    ) -> list[QueryRecord]:
        """
        Fetch recent queries from ACCOUNT_USAGE.QUERY_HISTORY.

        Falls back to INFORMATION_SCHEMA.QUERY_HISTORY (7-day limit) if
        ACCOUNT_USAGE is not accessible.

        Only SELECT-type queries are returned; DDL and system queries are skipped.
        """
        db = database or self.database
        conn = self._connect()
        cur = conn.cursor()

        db_filter = f"AND DATABASE_NAME = '{db.upper()}'" if db else ""

        # Try ACCOUNT_USAGE first (requires SNOWFLAKE DB access or ACCOUNTADMIN)
        account_usage_query = f"""
            SELECT
                QUERY_TEXT,
                START_TIME,
                QUERY_TYPE,
                DATABASE_NAME,
                SCHEMA_NAME
            FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
            WHERE
                START_TIME >= DATEADD(day, -{since_days}, CURRENT_TIMESTAMP())
                AND QUERY_TYPE IN ('SELECT')
                AND EXECUTION_STATUS = 'SUCCESS'
                AND QUERY_TEXT IS NOT NULL
                AND QUERY_TEXT != ''
                {db_filter}
            ORDER BY START_TIME DESC
            LIMIT 50000
        """

        # Fallback: INFORMATION_SCHEMA (only last 7 days, current DB only)
        info_schema_query = f"""
            SELECT
                QUERY_TEXT,
                START_TIME,
                QUERY_TYPE,
                '{db.upper()}' AS DATABASE_NAME,
                '' AS SCHEMA_NAME
            FROM TABLE(INFORMATION_SCHEMA.QUERY_HISTORY(
                DATEADD('days', -{min(since_days, 7)}, CURRENT_TIMESTAMP()),
                CURRENT_TIMESTAMP()
            ))
            WHERE
                QUERY_TYPE IN ('SELECT')
                AND EXECUTION_STATUS = 'SUCCESS'
                AND QUERY_TEXT IS NOT NULL
            ORDER BY START_TIME DESC
            LIMIT 10000
        """

        try:
            cur.execute(account_usage_query)
            rows = cur.fetchall()
            source = "ACCOUNT_USAGE"
        except Exception:
            # ACCOUNT_USAGE not accessible — fall back
            cur.execute(info_schema_query)
            rows = cur.fetchall()
            source = "INFORMATION_SCHEMA"

        cur.close()

        records = []
        for row in rows:
            query_text, start_time, query_type, db_name, schema_name = row
            if isinstance(start_time, str):
                start_time = datetime.fromisoformat(start_time)
            if start_time.tzinfo is None:
                start_time = start_time.replace(tzinfo=timezone.utc)
            records.append(
                QueryRecord(
                    query_text=query_text or "",
                    executed_at=start_time,
                    query_type=query_type or "SELECT",
                    database=db_name or "",
                    schema=schema_name or "",
                )
            )

        return records

    def close(self) -> None:
        """Close the warehouse connection."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
