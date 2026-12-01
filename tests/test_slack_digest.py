"""Tests for the Slack digest module."""

from col_reaper.slack_digest import build_digest, format_digest_terminal

SAMPLE_DEAD_COLUMNS = [
    {"schema": "PUBLIC", "table": "ORDERS", "column": "referral_source", "confidence": "high"},
    {"schema": "PUBLIC", "table": "ORDERS", "column": "legacy_flag", "confidence": "high"},
    {"schema": "PUBLIC", "table": "USERS", "column": "old_email", "confidence": "medium"},
]

SAMPLE_DEAD_TABLES = [
    {"schema": "PUBLIC", "table": "TEMP_MIGRATION", "category": "ghost"},
    {"schema": "PUBLIC", "table": "STAGING_OLD", "category": "write-only"},
]

SAMPLE_COMPLIANCE = [
    {
        "column": "old_email",
        "frameworks": ["GDPR", "CCPA"],
        "pii_category": "direct_identifier",
    }
]

SAMPLE_SCORE = {"overall_score": 72, "grade": "B"}


def test_build_digest_returns_blocks():
    payload = build_digest(
        dead_columns=SAMPLE_DEAD_COLUMNS,
        dead_tables=SAMPLE_DEAD_TABLES,
        compliance_issues=SAMPLE_COMPLIANCE,
        debt_score=SAMPLE_SCORE,
        warehouse="snowflake",
        database="ANALYTICS",
        days=90,
    )
    assert "blocks" in payload
    assert len(payload["blocks"]) > 0


def test_build_digest_header_contains_database():
    payload = build_digest(
        dead_columns=SAMPLE_DEAD_COLUMNS,
        dead_tables=SAMPLE_DEAD_TABLES,
        compliance_issues=SAMPLE_COMPLIANCE,
        debt_score=SAMPLE_SCORE,
        warehouse="snowflake",
        database="ANALYTICS",
        days=90,
    )
    header = payload["blocks"][0]
    assert header["type"] == "header"
    assert "ANALYTICS" in header["text"]["text"]


def test_build_digest_no_score():
    payload = build_digest(
        dead_columns=[],
        dead_tables=[],
        compliance_issues=[],
        debt_score=None,
        warehouse="bigquery",
        database="my-project",
        days=30,
    )
    assert "blocks" in payload
    # Should still build without a score
    text_blocks = [
        b
        for b in payload["blocks"]
        if b.get("type") == "section" and "Score not available" in b.get("text", {}).get("text", "")
    ]
    assert len(text_blocks) == 1


def test_build_digest_trend_positive():
    payload = build_digest(
        dead_columns=SAMPLE_DEAD_COLUMNS,
        dead_tables=SAMPLE_DEAD_TABLES,
        compliance_issues=SAMPLE_COMPLIANCE,
        debt_score=SAMPLE_SCORE,
        warehouse="snowflake",
        database="ANALYTICS",
        days=90,
        previous_dead_columns=1,  # was 1, now 3 -> +2
    )
    # Find the fields section with dead columns count
    fields_blocks = [b for b in payload["blocks"] if b.get("type") == "section" and "fields" in b]
    assert len(fields_blocks) > 0
    dead_col_field = fields_blocks[0]["fields"][0]["text"]
    assert "+2" in dead_col_field


def test_build_digest_trend_negative():
    payload = build_digest(
        dead_columns=SAMPLE_DEAD_COLUMNS,
        dead_tables=SAMPLE_DEAD_TABLES,
        compliance_issues=SAMPLE_COMPLIANCE,
        debt_score=SAMPLE_SCORE,
        warehouse="snowflake",
        database="ANALYTICS",
        days=90,
        previous_score=80,  # score went down from 80 to 72
    )
    score_block = [
        b
        for b in payload["blocks"]
        if b.get("type") == "section" and "Data Debt Score" in b.get("text", {}).get("text", "")
    ]
    assert len(score_block) == 1
    assert "-8" in score_block[0]["text"]["text"]


def test_format_digest_terminal():
    payload = build_digest(
        dead_columns=SAMPLE_DEAD_COLUMNS,
        dead_tables=SAMPLE_DEAD_TABLES,
        compliance_issues=SAMPLE_COMPLIANCE,
        debt_score=SAMPLE_SCORE,
        warehouse="snowflake",
        database="ANALYTICS",
        days=90,
    )
    text = format_digest_terminal(payload)
    assert "ANALYTICS" in text
    assert isinstance(text, str)
    assert len(text) > 0


def test_top_tables_aggregation():
    # ORDERS has 2 dead columns, USERS has 1 — ORDERS should be first
    payload = build_digest(
        dead_columns=SAMPLE_DEAD_COLUMNS,
        dead_tables=[],
        compliance_issues=[],
        debt_score=None,
        warehouse="snowflake",
        database="ANALYTICS",
        days=90,
    )
    text = format_digest_terminal(payload)
    orders_pos = text.find("ORDERS")
    users_pos = text.find("USERS")
    assert orders_pos < users_pos
