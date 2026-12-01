"""
col-reaper: Find dead columns in your data warehouse.

Dead columns are columns that exist in your schema but have not been
referenced in any query within a configurable time window (default: 90 days).
Dropping them saves storage, reduces confusion, and lowers scan costs.

Supported warehouses:
  - Snowflake
  - BigQuery (coming in v0.2)

Usage:
    col-reaper scan --warehouse snowflake --days 90
"""

__version__ = "0.4.0"
__author__ = "Sanjay Kandimalla"
