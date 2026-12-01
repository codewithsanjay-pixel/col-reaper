"""
col-reaper demo mode.

Simulates scanning a realistic e-commerce analytics database with:
  - 4 schemas (PUBLIC, MARKETING, FINANCE, STAGING)
  - 12 tables, 68 columns
  - 90 days of realistic query history
  - A mix of active columns and dead columns with different confidence levels

No warehouse connection required. Run with:
    col-reaper demo
    col-reaper demo --format json
    col-reaper demo --format html --output report.html
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Tuple

from col_reaper.connectors.base import ColumnInfo, DeadColumn, QueryRecord
from col_reaper.analyzer import find_dead_columns


# ── Synthetic schema ──────────────────────────────────────────────────────────

DEMO_COLUMNS = [
    # PUBLIC.USERS  (8 columns)
    ColumnInfo("DEMO_DB", "PUBLIC", "USERS", "user_id", "NUMBER"),
    ColumnInfo("DEMO_DB", "PUBLIC", "USERS", "email", "VARCHAR"),
    ColumnInfo("DEMO_DB", "PUBLIC", "USERS", "created_at", "TIMESTAMP_NTZ"),
    ColumnInfo("DEMO_DB", "PUBLIC", "USERS", "country_code", "VARCHAR"),
    ColumnInfo("DEMO_DB", "PUBLIC", "USERS", "referral_source", "VARCHAR"),       # DEAD
    ColumnInfo("DEMO_DB", "PUBLIC", "USERS", "legacy_user_flag", "BOOLEAN"),      # DEAD
    ColumnInfo("DEMO_DB", "PUBLIC", "USERS", "subscription_tier", "VARCHAR"),
    ColumnInfo("DEMO_DB", "PUBLIC", "USERS", "last_login_at", "TIMESTAMP_NTZ"),

    # PUBLIC.ORDERS  (10 columns)
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDERS", "order_id", "NUMBER"),
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDERS", "user_id", "NUMBER"),
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDERS", "status", "VARCHAR"),
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDERS", "total_amount", "FLOAT"),
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDERS", "currency", "VARCHAR"),
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDERS", "shipping_v1_address", "VARCHAR"),  # DEAD (renamed)
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDERS", "promo_code_internal", "VARCHAR"),  # DEAD
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDERS", "created_at", "TIMESTAMP_NTZ"),
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDERS", "updated_at", "TIMESTAMP_NTZ"),
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDERS", "fulfillment_partner_id", "NUMBER"), # DEAD

    # PUBLIC.PRODUCTS  (7 columns)
    ColumnInfo("DEMO_DB", "PUBLIC", "PRODUCTS", "product_id", "NUMBER"),
    ColumnInfo("DEMO_DB", "PUBLIC", "PRODUCTS", "name", "VARCHAR"),
    ColumnInfo("DEMO_DB", "PUBLIC", "PRODUCTS", "category", "VARCHAR"),
    ColumnInfo("DEMO_DB", "PUBLIC", "PRODUCTS", "price_usd", "FLOAT"),
    ColumnInfo("DEMO_DB", "PUBLIC", "PRODUCTS", "stock_count", "NUMBER"),
    ColumnInfo("DEMO_DB", "PUBLIC", "PRODUCTS", "erp_sku_legacy", "VARCHAR"),     # DEAD
    ColumnInfo("DEMO_DB", "PUBLIC", "PRODUCTS", "is_active", "BOOLEAN"),

    # PUBLIC.ORDER_ITEMS  (6 columns — heavily queried)
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDER_ITEMS", "order_item_id", "NUMBER"),
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDER_ITEMS", "order_id", "NUMBER"),
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDER_ITEMS", "product_id", "NUMBER"),
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDER_ITEMS", "quantity", "NUMBER"),
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDER_ITEMS", "unit_price", "FLOAT"),
    ColumnInfo("DEMO_DB", "PUBLIC", "ORDER_ITEMS", "discount_pct", "FLOAT"),

    # MARKETING.CAMPAIGNS  (8 columns)
    ColumnInfo("DEMO_DB", "MARKETING", "CAMPAIGNS", "campaign_id", "NUMBER"),
    ColumnInfo("DEMO_DB", "MARKETING", "CAMPAIGNS", "campaign_name", "VARCHAR"),
    ColumnInfo("DEMO_DB", "MARKETING", "CAMPAIGNS", "channel", "VARCHAR"),
    ColumnInfo("DEMO_DB", "MARKETING", "CAMPAIGNS", "budget_usd", "FLOAT"),
    ColumnInfo("DEMO_DB", "MARKETING", "CAMPAIGNS", "spend_usd", "FLOAT"),
    ColumnInfo("DEMO_DB", "MARKETING", "CAMPAIGNS", "impressions", "NUMBER"),
    ColumnInfo("DEMO_DB", "MARKETING", "CAMPAIGNS", "old_attribution_model", "VARCHAR"),  # DEAD
    ColumnInfo("DEMO_DB", "MARKETING", "CAMPAIGNS", "fb_pixel_id_deprecated", "VARCHAR"), # DEAD

    # MARKETING.EMAIL_EVENTS  (7 columns)
    ColumnInfo("DEMO_DB", "MARKETING", "EMAIL_EVENTS", "event_id", "NUMBER"),
    ColumnInfo("DEMO_DB", "MARKETING", "EMAIL_EVENTS", "user_id", "NUMBER"),
    ColumnInfo("DEMO_DB", "MARKETING", "EMAIL_EVENTS", "event_type", "VARCHAR"),
    ColumnInfo("DEMO_DB", "MARKETING", "EMAIL_EVENTS", "sent_at", "TIMESTAMP_NTZ"),
    ColumnInfo("DEMO_DB", "MARKETING", "EMAIL_EVENTS", "opened_at", "TIMESTAMP_NTZ"),
    ColumnInfo("DEMO_DB", "MARKETING", "EMAIL_EVENTS", "mailchimp_list_id_v1", "VARCHAR"),  # DEAD
    ColumnInfo("DEMO_DB", "MARKETING", "EMAIL_EVENTS", "legacy_template_key", "VARCHAR"),   # DEAD

    # FINANCE.INVOICES  (8 columns)
    ColumnInfo("DEMO_DB", "FINANCE", "INVOICES", "invoice_id", "NUMBER"),
    ColumnInfo("DEMO_DB", "FINANCE", "INVOICES", "order_id", "NUMBER"),
    ColumnInfo("DEMO_DB", "FINANCE", "INVOICES", "amount_usd", "FLOAT"),
    ColumnInfo("DEMO_DB", "FINANCE", "INVOICES", "tax_usd", "FLOAT"),
    ColumnInfo("DEMO_DB", "FINANCE", "INVOICES", "issued_at", "TIMESTAMP_NTZ"),
    ColumnInfo("DEMO_DB", "FINANCE", "INVOICES", "paid_at", "TIMESTAMP_NTZ"),
    ColumnInfo("DEMO_DB", "FINANCE", "INVOICES", "xero_sync_status", "VARCHAR"),  # DEAD
    ColumnInfo("DEMO_DB", "FINANCE", "INVOICES", "currency", "VARCHAR"),

    # FINANCE.REFUNDS  (6 columns)
    ColumnInfo("DEMO_DB", "FINANCE", "REFUNDS", "refund_id", "NUMBER"),
    ColumnInfo("DEMO_DB", "FINANCE", "REFUNDS", "order_id", "NUMBER"),
    ColumnInfo("DEMO_DB", "FINANCE", "REFUNDS", "amount_usd", "FLOAT"),
    ColumnInfo("DEMO_DB", "FINANCE", "REFUNDS", "reason", "VARCHAR"),
    ColumnInfo("DEMO_DB", "FINANCE", "REFUNDS", "created_at", "TIMESTAMP_NTZ"),
    ColumnInfo("DEMO_DB", "FINANCE", "REFUNDS", "processed_by_user", "VARCHAR"),

    # STAGING.RAW_EVENTS  (5 columns)
    ColumnInfo("DEMO_DB", "STAGING", "RAW_EVENTS", "event_id", "VARCHAR"),
    ColumnInfo("DEMO_DB", "STAGING", "RAW_EVENTS", "event_type", "VARCHAR"),
    ColumnInfo("DEMO_DB", "STAGING", "RAW_EVENTS", "payload", "VARIANT"),
    ColumnInfo("DEMO_DB", "STAGING", "RAW_EVENTS", "ingest_v1_col", "VARCHAR"),   # DEAD
    ColumnInfo("DEMO_DB", "STAGING", "RAW_EVENTS", "deprecated_session_id", "VARCHAR"), # DEAD

    # STAGING.TEMP_MIGRATION  (3 columns — legacy table)
    ColumnInfo("DEMO_DB", "STAGING", "TEMP_MIGRATION", "row_id", "NUMBER"),
    ColumnInfo("DEMO_DB", "STAGING", "TEMP_MIGRATION", "migrated_data_blob", "VARCHAR"),  # DEAD
    ColumnInfo("DEMO_DB", "STAGING", "TEMP_MIGRATION", "migration_v1_flag", "BOOLEAN"), # DEAD
]


def _make_queries() -> list[QueryRecord]:
    """
    Generate realistic synthetic query history (90 days).

    Every query explicitly references only the ACTIVE (non-dead) columns
    so the dead columns are definitively unqueried.
    """
    now = datetime.now(tz=timezone.utc)
    queries = []

    # These queries reference only the actively-used columns
    active_queries = [
        # Users table — referencing user_id, email, country_code, subscription_tier, last_login_at
        "SELECT user_id, email, country_code, subscription_tier FROM USERS WHERE last_login_at > '2024-01-01'",
        "SELECT u.user_id, u.email, u.subscription_tier FROM USERS u WHERE u.country_code = 'US'",
        # Orders — referencing order_id, user_id, status, total_amount, currency, created_at
        "SELECT o.order_id, o.user_id, o.status, o.total_amount, o.currency FROM ORDERS o WHERE o.created_at >= DATEADD(day, -30, CURRENT_DATE())",
        "SELECT order_id, status, total_amount FROM ORDERS WHERE status = 'completed'",
        # Products — referencing product_id, name, category, price_usd, is_active
        "SELECT p.product_id, p.name, p.category, p.price_usd FROM PRODUCTS p WHERE p.is_active = TRUE",
        "SELECT product_id, category, price_usd FROM PRODUCTS WHERE is_active = TRUE AND category = 'Electronics'",
        # Order items — all columns active
        "SELECT oi.order_id, oi.product_id, oi.quantity, oi.unit_price, oi.discount_pct FROM ORDER_ITEMS oi",
        "SELECT order_item_id, order_id, product_id, quantity, unit_price FROM ORDER_ITEMS WHERE discount_pct > 0",
        # Campaigns — referencing campaign_id, campaign_name, channel, budget_usd, spend_usd, impressions
        "SELECT c.campaign_id, c.campaign_name, c.channel, c.budget_usd, c.spend_usd, c.impressions FROM CAMPAIGNS c",
        "SELECT channel, SUM(spend_usd) AS total_spend, SUM(impressions) AS total_impr FROM CAMPAIGNS GROUP BY 1",
        # Email events — referencing event_id, user_id, event_type, sent_at, opened_at
        "SELECT e.user_id, e.event_type, e.sent_at, e.opened_at FROM EMAIL_EVENTS e WHERE e.event_type = 'click'",
        "SELECT event_type, COUNT(*) AS cnt FROM EMAIL_EVENTS WHERE sent_at >= '2026-01-01' GROUP BY 1",
        # Invoices — referencing invoice_id, order_id, amount_usd, tax_usd, issued_at, paid_at, currency
        "SELECT i.invoice_id, i.order_id, i.amount_usd, i.tax_usd, i.paid_at, i.currency FROM INVOICES i WHERE i.paid_at IS NOT NULL",
        "SELECT invoice_id, amount_usd, issued_at FROM INVOICES WHERE currency = 'USD'",
        # Refunds — all active columns
        "SELECT r.refund_id, r.order_id, r.amount_usd, r.reason, r.created_at, r.processed_by_user FROM REFUNDS r",
        # Raw events — referencing event_id, event_type, payload
        "SELECT event_id, event_type, payload FROM RAW_EVENTS WHERE event_type = 'purchase' LIMIT 1000",
        # Cross-table joins
        "SELECT u.country_code, COUNT(DISTINCT o.order_id) AS orders, SUM(o.total_amount) AS revenue FROM USERS u JOIN ORDERS o ON u.user_id = o.user_id GROUP BY 1",
        "SELECT DATE_TRUNC('week', o.created_at) AS week, SUM(o.total_amount) AS revenue FROM ORDERS o GROUP BY 1 ORDER BY 1",
        "SELECT p.category, SUM(oi.quantity * oi.unit_price) AS sales FROM ORDER_ITEMS oi JOIN PRODUCTS p ON oi.product_id = p.product_id GROUP BY 1",
        "SELECT c.channel, SUM(c.spend_usd) AS total_spend FROM CAMPAIGNS c GROUP BY 1 ORDER BY 2 DESC",
    ]

    # Spread queries across the last 90 days with varied timestamps
    for i, query_text in enumerate(active_queries * 5):  # ~100 total query executions
        days_ago = (i * 90.0 / (len(active_queries) * 5))
        executed_at = now - timedelta(days=days_ago)
        queries.append(
            QueryRecord(
                query_text=query_text,
                executed_at=executed_at,
                query_type="SELECT",
                database="DEMO_DB",
                schema="PUBLIC",
            )
        )

    return queries


def run_demo(min_confidence: str = "low") -> Tuple[list[DeadColumn], int]:
    """
    Run the dead-column analysis on synthetic data.

    Args:
        min_confidence: Minimum confidence level to include ("low", "medium", "high").

    Returns:
        (dead_columns, total_column_count)
    """
    queries = _make_queries()
    dead = find_dead_columns(
        columns=DEMO_COLUMNS,
        queries=queries,
        since_days=90,
        exclude_columns=[],
        exclude_tables=[],
        exclude_schemas=[],
        min_confidence=min_confidence,
    )
    return dead, len(DEMO_COLUMNS)
