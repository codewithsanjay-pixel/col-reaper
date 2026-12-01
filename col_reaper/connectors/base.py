"""Base connector interface for col-reaper warehouse connectors."""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class ColumnInfo:
    """Represents a single column in a warehouse table."""

    database: str
    schema: str
    table: str
    column: str
    data_type: str

    @property
    def full_name(self) -> str:
        """Return fully qualified column name."""
        return f"{self.database}.{self.schema}.{self.table}.{self.column}"

    @property
    def table_full_name(self) -> str:
        """Return fully qualified table name."""
        return f"{self.database}.{self.schema}.{self.table}"


@dataclass
class QueryRecord:
    """Represents a single query from warehouse query history."""

    query_text: str
    executed_at: datetime
    query_type: str = "SELECT"
    database: str = ""
    schema: str = ""


@dataclass
class DeadColumn:
    """Represents a column confirmed to be unused within the lookback window."""

    column: ColumnInfo
    last_seen: Optional[datetime] = None
    days_since_last_use: Optional[int] = None
    query_count_in_window: int = 0
    confidence: str = "high"  # high | medium | low

    @property
    def drop_statement(self) -> str:
        """Generate the ALTER TABLE statement to drop this column."""
        return (
            f"ALTER TABLE {self.column.table_full_name} "
            f"DROP COLUMN {self.column.column};"
        )


class BaseConnector(abc.ABC):
    """
    Abstract base class for warehouse connectors.

    Every connector must implement:
      - get_columns()     — list all columns in scope
      - get_query_history() — fetch recent queries from warehouse logs
    """

    @abc.abstractmethod
    def get_columns(
        self,
        database: Optional[str] = None,
        schema: Optional[str] = None,
    ) -> list[ColumnInfo]:
        """
        Fetch all columns from the warehouse information schema.

        Args:
            database: Limit to this database (None = all accessible databases).
            schema:   Limit to this schema (None = all schemas in scope).

        Returns:
            List of ColumnInfo objects, one per column.
        """

    @abc.abstractmethod
    def get_query_history(
        self,
        since_days: int = 90,
        database: Optional[str] = None,
    ) -> list[QueryRecord]:
        """
        Fetch recent SELECT queries from warehouse query history.

        Args:
            since_days: Look back this many days (default 90).
            database:   Limit history to queries against this database.

        Returns:
            List of QueryRecord objects.
        """

    @abc.abstractmethod
    def test_connection(self) -> bool:
        """
        Test that the connector can reach the warehouse.

        Returns:
            True if connection succeeds, raises on failure.
        """
