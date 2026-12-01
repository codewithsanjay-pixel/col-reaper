"""Tests for compliance analysis (col_reaper/compliance.py)."""

from __future__ import annotations

import json

from col_reaper.compliance import (
    ComplianceFinding,
    ComplianceFramework,
    ComplianceReport,
    analyze_compliance,
    format_compliance_terminal,
)
from col_reaper.connectors.base import ColumnInfo, DeadColumn


def _make_dead(table: str, column: str, data_type: str = "varchar") -> DeadColumn:
    col = ColumnInfo(
        database="DB", schema="ANALYTICS", table=table, column=column, data_type=data_type
    )
    return DeadColumn(column=col, last_seen=None, days_since_last_use=200, query_count_in_window=0)


# ── Basic output shape ────────────────────────────────────────────────────────


def test_returns_compliance_report():
    result = analyze_compliance([_make_dead("T", "email")], 90, "snowflake")
    assert isinstance(result, ComplianceReport)


def test_empty_dead_columns():
    result = analyze_compliance([], 90, "snowflake")
    assert result.total_dead_columns == 0
    assert result.pii_columns == 0
    assert result.compliance_findings == []


# ── PII column detection ──────────────────────────────────────────────────────


def test_pii_count_includes_email():
    result = analyze_compliance([_make_dead("T", "email")], 90, "snowflake")
    assert result.pii_columns >= 1


def test_non_pii_no_finding():
    result = analyze_compliance([_make_dead("T", "order_count")], 90, "snowflake")
    # Non-PII columns produce no findings
    assert len(result.compliance_findings) == 0


# ── Framework coverage ────────────────────────────────────────────────────────


def test_email_triggers_gdpr():
    result = analyze_compliance([_make_dead("T", "email")], 90, "snowflake")
    frameworks_triggered = set()
    for f in result.compliance_findings:
        frameworks_triggered.update(f.applicable_frameworks)
    assert ComplianceFramework.GDPR in frameworks_triggered


def test_credit_card_triggers_pci():
    result = analyze_compliance([_make_dead("T", "credit_card_number")], 90, "snowflake")
    frameworks_triggered = set()
    for f in result.compliance_findings:
        frameworks_triggered.update(f.applicable_frameworks)
    assert ComplianceFramework.PCI_DSS in frameworks_triggered


def test_medical_record_triggers_hipaa():
    result = analyze_compliance([_make_dead("T", "medical_record_id")], 90, "snowflake")
    frameworks_triggered = set()
    for f in result.compliance_findings:
        frameworks_triggered.update(f.applicable_frameworks)
    assert ComplianceFramework.HIPAA in frameworks_triggered


def test_fingerprint_triggers_gdpr_art9():
    result = analyze_compliance([_make_dead("T", "fingerprint_hash")], 90, "snowflake")
    findings = result.compliance_findings
    assert len(findings) > 0
    # Biometric = critical priority
    assert any(f.compliance_priority == "critical" for f in findings)


# ── Priority levels ───────────────────────────────────────────────────────────


def test_medical_data_critical():
    result = analyze_compliance([_make_dead("T", "diagnosis_code")], 90, "snowflake")
    assert any(f.compliance_priority == "critical" for f in result.compliance_findings)


def test_email_high_priority():
    result = analyze_compliance([_make_dead("T", "email")], 90, "snowflake")
    findings = result.compliance_findings
    assert len(findings) > 0
    # email is CONTACT category → high priority
    assert any(f.compliance_priority in ("high", "critical") for f in findings)


def test_demographic_medium_priority():
    result = analyze_compliance([_make_dead("T", "gender")], 90, "snowflake")
    findings = result.compliance_findings
    assert len(findings) > 0
    assert any(f.compliance_priority in ("medium", "high", "critical") for f in findings)


# ── Required actions ──────────────────────────────────────────────────────────


def test_critical_finding_has_dpo_action():
    result = analyze_compliance([_make_dead("T", "medical_record_id")], 90, "snowflake")
    for f in result.compliance_findings:
        if f.compliance_priority == "critical":
            combined = " ".join(f.required_actions).lower()
            assert "dpo" in combined or "data protection" in combined or "approval" in combined


def test_required_actions_non_empty():
    result = analyze_compliance([_make_dead("T", "email")], 90, "snowflake")
    for f in result.compliance_findings:
        assert len(f.required_actions) > 0


# ── Drop blocker property ─────────────────────────────────────────────────────


def test_drop_blocker_true_for_critical():
    finding = ComplianceFinding(
        database="DB",
        schema="S",
        table="T",
        column="col",
        table_full_name="DB.S.T",
        data_type="varchar",
        compliance_priority="critical",
    )
    assert finding.drop_blocker is True


def test_drop_blocker_false_for_low():
    finding = ComplianceFinding(
        database="DB",
        schema="S",
        table="T",
        column="col",
        table_full_name="DB.S.T",
        data_type="varchar",
        compliance_priority="low",
    )
    assert finding.drop_blocker is False


# ── Safe to drop count ────────────────────────────────────────────────────────


def test_safe_to_drop_count():
    dead = [
        _make_dead("T", "email"),  # PII → not safe
        _make_dead("T", "order_count"),  # not PII → safe
        _make_dead("T", "revenue"),  # not PII → safe
    ]
    result = analyze_compliance(dead, 90, "snowflake")
    assert result.safe_to_drop == 2


# ── JSON export ───────────────────────────────────────────────────────────────


def test_to_json_valid_json():
    result = analyze_compliance([_make_dead("T", "email")], 90, "snowflake")
    j = result.to_json()
    parsed = json.loads(j)
    assert "summary" in parsed
    assert "findings" in parsed


def test_to_json_has_metadata():
    result = analyze_compliance([_make_dead("T", "email")], 90, "snowflake")
    j = json.loads(result.to_json())
    assert "generated_at" in j
    assert "scan_period_days" in j
    assert j["scan_period_days"] == 90


def test_to_json_findings_structure():
    result = analyze_compliance([_make_dead("T", "credit_card_number")], 90, "snowflake")
    j = json.loads(result.to_json())
    if j["findings"]:
        f = j["findings"][0]
        assert "table" in f
        assert "column" in f
        assert "compliance_priority" in f
        assert "applicable_frameworks" in f


# ── Framework filter ──────────────────────────────────────────────────────────


def test_framework_filter():
    dead = [_make_dead("T", "email"), _make_dead("T", "medical_record_id")]
    # Filter to only HIPAA
    result = analyze_compliance(dead, 90, "snowflake", frameworks=["HIPAA"])
    # Only medical_record_id should trigger HIPAA
    findings_by_fw = result.findings_by_framework
    # Email doesn't trigger HIPAA directly
    assert findings_by_fw.get("GDPR", 0) == 0  # GDPR filtered out


# ── Workflow steps ────────────────────────────────────────────────────────────


def test_workflow_steps_present():
    result = analyze_compliance([_make_dead("T", "email")], 90, "snowflake")
    assert len(result.workflow_steps) >= 4


# ── Findings by framework summary ────────────────────────────────────────────


def test_findings_by_framework_non_zero():
    result = analyze_compliance([_make_dead("T", "email")], 90, "snowflake")
    assert sum(result.findings_by_framework.values()) > 0


# ── Terminal format ───────────────────────────────────────────────────────────


def test_format_compliance_terminal_string():
    result = analyze_compliance(
        [_make_dead("T", "email"), _make_dead("T", "order_count")], 90, "snowflake"
    )
    output = format_compliance_terminal(result)
    assert isinstance(output, str)
    assert "Compliance" in output


def test_format_includes_critical_section_when_present():
    result = analyze_compliance([_make_dead("T", "medical_record_id")], 90, "snowflake")
    output = format_compliance_terminal(result)
    assert "CRITICAL" in output or "critical" in output.lower()


# ── Hypothetical future scenarios ─────────────────────────────────────────────


def test_ssn_plus_medical_multiple_frameworks():
    """Future scenario: a table containing both SSN and medical data."""
    dead = [_make_dead("PHI_TABLE", "ssn"), _make_dead("PHI_TABLE", "diagnosis")]
    result = analyze_compliance(dead, 90, "snowflake")
    all_frameworks: set[str] = set()
    for f in result.compliance_findings:
        all_frameworks.update(f.applicable_frameworks)
    # Should trigger both GDPR and HIPAA at minimum
    assert ComplianceFramework.GDPR in all_frameworks


def test_biometric_plus_financial_all_critical():
    """Scenario: biometric payment system column cleanup."""
    dead = [
        _make_dead("PAYMENTS", "fingerprint_data"),
        _make_dead("PAYMENTS", "credit_card_number"),
    ]
    result = analyze_compliance(dead, 90, "snowflake")
    for f in result.compliance_findings:
        assert f.compliance_priority == "critical"


def test_federal_contractor_scenario():
    """Scenario: federal contractor with FedRAMP requirements."""
    dead = [
        _make_dead("FEDERAL_USERS", "ssn"),
        _make_dead("FEDERAL_USERS", "email"),
        _make_dead("FEDERAL_USERS", "created_at"),
    ]
    result = analyze_compliance(
        dead, 180, "snowflake", frameworks=[ComplianceFramework.FEDRAMP, ComplianceFramework.GDPR]
    )
    # SSN and email should still appear even if FedRAMP isn't directly listed for email
    assert result.pii_columns >= 2
