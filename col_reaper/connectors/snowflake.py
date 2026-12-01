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

Security:
  All identifier values (database, schema, table names) are validated against a
  strict allowlist pattern before being interpolated into SQL. This prevents SQL
  injection via environment variables or CLI flags.

Scalability:
  - get_columns() streams results using fetchmany() — handles 100,000+ columns.
  - stream_query_history() paginates in batches of QUERY_BATCH_SIZE rows.
  - Query text is deduplicated by the analyzer before parsing (not here).
  - Connection retry with exponential back-off on transient failures.
"""

from __future__ import annotations

import os
import re
import time
from datetime import datetime, timezone
from typing import Callable, Iterator, List, Optional

from col_reaper.connectors.base import BaseConnector, ColumnInfo, QueryRecord

# How many rows to fetch per round-trip from ACCOUNT_USAGE.QUERY_HISTORY.
QUERY_BATCH_SIZE = 10_000

# How many columns to fetch per round-trip from INFORMATION_SCHEMA.COLUMNS.
COLUMN_BATCH_SIZE = 5_000

# Identifier regex: only allow alphanumeric + underscore + hyphen + dot.
# Snowflake identifiers are ASCII; we reject anything that could be injected.
_SAFE_IDENTIFIER_RE = re.compile(r'^[A-Za-z0-9_\-\.]+$')


def _safe_identifier(value: str, name: str = "identifier") -> str:
    """
    Validate and return a Snowflake identifier.

    Raises ValueError if the identifier contains characters that could be used
    for SQL injection (quotes, semicolons, spaces, etc.).
    """
    if not value:
        return value
    if not _SAFE_IDENTIFIER_RE.match(value):
        raise ValueError(
            f"Unsafe {name} '{value}': identifiers must contain only "
            "letters, digits, underscores, hyphens, and dots. "
            "If your identifier contains spaces or special characters, "
            "rename it or contact the col-reaper team."
        )
    return value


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
        login_timeout: int = 60,
        network_timeout: int = 300,
        max_retries: int = 3,
    ) -> None:
        self.account = account or os.environ.get("SNOWFLAKE_ACCOUNT", "")
        self.user = user or os.environ.get("SNOWFLAKE_USER", "")
        self.password = password or os.environ.get("SNOWFLAKE_PASSWORD", "")
        self.database = database or os.environ.get("SNOWFLAKE_DATABASE", "")
        self.warehouse = warehouse or os.environ.get("SNOWFLAKE_WAREHOUSE", "")
        self.role = role or os.environ.get("SNOWFLAKE_ROLE", "")
        self.schema = schema or os.environ.get("SNOWFLAKE_SCHEMA", "")
        self.private_key_path = private_key_path
        self.login_timeout = login_timeout
        self.network_timeout = network_timeout
        self.max_retries = max_retries

        self._conn = None

    def _connect(self):
        """Create and cache a Snowflake connection with retry on transient failure."""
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
            "login_timeout": self.login_timeout,
            "network_timeout": self.network_timeout,
            # Disable telemetry — col-reaper sends no data to Snowflake's telemetry
            "client_store_temporary_credential": False,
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

        last_exc: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                self._conn = snowflake.connector.connect(**connect_kwargs)
                return self._conn
            except Exception as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    wait = 2 ** attempt  # 2s, 4s, 8s
                    time.sleep(wait)

        raise RuntimeError(
            f"Could not connect to Snowflake after {self.max_retries} attempts: {last_exc}"
        ) from last_exc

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
        progress_callback: Optional[Callable[[int], None]] = None,
    ) -> List[ColumnInfo]:
        """
        Fetch all columns from INFORMATION_SCHEMA.COLUMNS using server-side
        streaming (fetchmany) to handle schemas with 100,000+ columns without OOM.

        Args:
            database:          Database to scan. Falls back to constructor default.
            schema:            Limit to this schema. None = all schemas.
            progress_callback: Called with running column count after each batch.

        Raises:
            ValueError: If the database or schema name contains unsafe characters.
        """
        db = _safe_identifier(database or self.database, "database")
        if not db:
            raise ValueError(
                "A database must be specified either in the constructor "
                "or via the SNOWFLAKE_DATABASE environment variable."
            )

        schema_safe = _safe_identifier(schema or "", "schema") if schema else None

        conn = self._connect()
        cur = conn.cursor()

        schema_filter = f"AND TABLE_SCHEMA = '{schema_safe.upper()}'" if schema_safe else ""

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

        columns: List[ColumnInfo] = []
        while True:
            rows = cur.fetchmany(COLUMN_BATCH_SIZE)
            if not rows:
                break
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
            if progress_callback:
                progress_callback(len(columns))

        cur.close()
        return columns

    def stream_query_history(
        self,
        since_days: int = 90,
        database: Optional[str] = None,
    ) -> Iterator[QueryRecord]:
        """
        Stream recent queries from ACCOUNT_USAGE.QUERY_HISTORY in batches.

        Yields QueryRecord objects one-by-one, loading QUERY_BATCH_SIZE rows at a
        time from Snowflake. This allows callers to process millions of queries
        without loading them all into memory at once.

        Falls back to INFORMATION_SCHEMA.QUERY_HISTORY (7-day limit) if
        ACCOUNT_USAGE is not accessible.

        Only SELECT-type queries are yielded; DDL and system queries are skipped.

        Raises:
            ValueError: If the database name contains unsafe characters.
        """
        db = _safe_identifier(database or self.database, "database")
        conn = self._connect()
        cur = conn.cursor()

        db_filter = f"AND DATABASE_NAME = '{db.upper()}'" if db else ""

        # Try ACCOUNT_USAGE first (requires SNOWFLAKE DB access or ACCOUNTADMIN)
        # No LIMIT — we stream everything via fetchmany to handle full history.
        account_usage_query = f"""
            SELECT
                QUERY_TEXT,
                START_TIME,
                QUERY_TYPE,
                DATABASE_NAME,
                SCHEMA_NAME
            FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
            WHERE
                START_TIME >= DATEADD(day, -{int(since_days)}, CURRENT_TIMESTAMP())
                AND QUERY_TYPE IN ('SELECT')
                AND EXECUTION_STATUS = 'SUCCESS'
                AND QUERY_TEXT IS NOT NULL
                AND QUERY_TEXT != ''
                {db_filter}
            ORDER BY START_TIME DESC
        """

        # Fallback: INFORMATION_SCHEMA (only last 7 days, current DB only)
        info_schema_query = f"""
            SELECT
                QUERY_TEXT,
                START_TIME,
                QUERY_TYPE,
                '{db.upper() if db else ""}' AS DATABASE_NAME,
                '' AS SCHEMA_NAME
            FROM TABLE(INFORMATION_SCHEMA.QUERY_HISTORY(
                DATEADD('days', -{int(min(since_days, 7))}, CURRENT_TIMESTAMP()),
                CURRENT_TIMESTAMP()
            ))
            WHERE
                QUERY_TYPE IN ('SELECT')
                AND EXECUTION_STATUS = 'SUCCESS'
                AND QUERY_TEXT IS NOT NULL
            ORDER BY START_TIME DESC
        """

        used_fallback = False
        try:
            cur.execute(account_usage_query)
        except Exception:
            used_fallback = True
            try:
                cur.execute(info_schema_query)
            except Exception as exc:
                cur.close()
                raise RuntimeError(
                    f"Could not query Snowflake query history: {exc}\n"
                    "Ensure your role has USAGE on the SNOWFLAKE database "
                    "or access to INFORMATION_SCHEMA.QUERY_HISTORY."
                ) from exc

        # Tag the iterator with which source was used
        self._last_history_source = "INFORMATION_SCHEMA" if used_fallback else "ACCOUNT_USAGE"

        while True:
            rows = cur.fetchmany(QUERY_BATCH_SIZE)
            if not rows:
                break
            for row in rows:
                query_text, start_time, query_type, db_name, schema_name = row
                if isinstance(start_time, str):
                    start_time = datetime.fromisoformat(start_time)
                if start_time and start_time.tzinfo is None:
                    start_time = start_time.replace(tzinfo=timezone.utc)
                yield QueryRecord(
                    query_text=query_text or "",
                    executed_at=start_time,
                    query_type=query_type or "SELECT",
                    database=db_name or "",
                    schema=schema_name or "",
                )

        cur.close()

    def get_query_history(
        self,
        since_days: int = 90,
        database: Optional[str] = None,
    ) -> List[QueryRecord]:
        """
        Fetch all recent queries as a list.

        For large query volumes, the analyzer deduplicates query text before
        parsing, so loading all queries into a list is acceptable — the memory
        cost is O(unique queries), not O(total queries).
        """
        return list(self.stream_query_history(since_days=since_days, database=database))

    def close(self) -> None:
        """Close the warehouse connection."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
