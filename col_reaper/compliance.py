"""
Security and compliance analysis for col-reaper.

DESIGNED FOR HIGH-SECURITY ORGANIZATIONS
==========================================
Healthcare, financial services, defense contractors, and regulated industries
face unique challenges when managing dead columns:

  1. GDPR / CCPA: Dead PII columns must be formally deleted with an audit trail,
     not just forgotten. Art. 17 Right to Erasure applies to ALL copies.

  2. HIPAA: PHI (Protected Health Information) must be tracked through its
     lifecycle. Dropping a PHI column without documentation may itself be
     a HIPAA violation.

  3. SOC 2 Type II: Auditors look for evidence that you manage data minimization.
     "We found and removed 500 unused PII columns" is a positive finding.

  4. PCI-DSS: Cardholder data columns must follow specific retention/deletion
     policies. Dead card data columns are a liability.

  5. FedRAMP / FISMA: Federal contractors must demonstrate controlled data
     inventories. Dead columns in federal systems may violate NIST SP 800-53.

  6. ISO 27001: Annex A.8 requires documented asset management, including
     data assets. Dead columns are undocumented or mis-documented data assets.

WHAT THIS MODULE PROVIDES
==========================
  - Compliance classification of dead columns by regulatory framework
  - Audit-trail generation (who found what, when, what action is recommended)
  - Risk scoring by regulatory impact
  - Machine-readable compliance reports (JSON) for GRC tools
  - Drop approval workflow documentation

WHAT WE RECOMMEND
==================
Never drop columns from regulated systems without:
  1. A signed-off data classification review
  2. Confirmation the column contains no live data subject requests
  3. Documented evidence of data minimization (this tool provides that)
  4. A retention period check (some data must be kept for 7 years)
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import ClassVar

from col_reaper.connectors.base import DeadColumn
from col_reaper.pii import PIISignal, detect_pii


class ComplianceFramework:
    """Supported regulatory frameworks."""

    GDPR = "GDPR"
    CCPA = "CCPA"
    HIPAA = "HIPAA"
    PCI_DSS = "PCI-DSS"
    SOC2 = "SOC 2"
    FEDRAMP = "FedRAMP"
    ISO27001 = "ISO 27001"
    ALL: ClassVar[list[str]] = [GDPR, CCPA, HIPAA, PCI_DSS, SOC2, FEDRAMP, ISO27001]


@dataclass
class ComplianceFinding:
    """A compliance issue related to a dead column."""

    database: str
    schema: str
    table: str
    column: str
    table_full_name: str
    data_type: str

    # PII analysis
    pii_signal: PIISignal | None = None

    # Applicable frameworks
    applicable_frameworks: list[str] = field(default_factory=list)

    # Specific risks
    risks: list[str] = field(default_factory=list)

    # Required actions before dropping
    required_actions: list[str] = field(default_factory=list)

    # Suggested data retention period (months)
    min_retention_months: int | None = None

    # Priority level
    compliance_priority: str = "low"  # critical | high | medium | low

    @property
    def drop_blocker(self) -> bool:
        """True if this column MUST NOT be dropped without additional review."""
        return self.compliance_priority in ("critical", "high")


@dataclass
class ComplianceReport:
    """Full compliance analysis for a set of dead columns."""

    generated_at: str
    generated_by: str
    scan_period_days: int
    warehouse: str

    total_dead_columns: int
    pii_columns: int
    compliance_findings: list[ComplianceFinding]

    # Summary by framework
    findings_by_framework: dict[str, int] = field(default_factory=dict)

    # Columns safe to drop (no compliance issues)
    safe_to_drop: int = 0

    # Recommended workflow
    workflow_steps: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        """Serialize to JSON for GRC tool ingestion."""
        d = {
            "generated_at": self.generated_at,
            "generated_by": self.generated_by,
            "scan_period_days": self.scan_period_days,
            "warehouse": self.warehouse,
            "summary": {
                "total_dead_columns": self.total_dead_columns,
                "pii_columns": self.pii_columns,
                "safe_to_drop": self.safe_to_drop,
                "compliance_findings": len(self.compliance_findings),
                "findings_by_framework": self.findings_by_framework,
            },
            "findings": [
                {
                    "table": f.table_full_name,
                    "column": f.column,
                    "data_type": f.data_type,
                    "pii_category": f.pii_signal.category.value
                    if f.pii_signal and f.pii_signal.category
                    else None,
                    "pii_confidence": f.pii_signal.confidence if f.pii_signal else None,
                    "applicable_frameworks": f.applicable_frameworks,
                    "compliance_priority": f.compliance_priority,
                    "risks": f.risks,
                    "required_actions": f.required_actions,
                    "min_retention_months": f.min_retention_months,
                }
                for f in self.compliance_findings
            ],
            "workflow_steps": self.workflow_steps,
        }
        return json.dumps(d, indent=2)


def _classify_frameworks(pii_signal: PIISignal) -> tuple[list[str], list[str], str, int | None]:
    """
    Map PII category to applicable compliance frameworks, risks, priority, and retention.

    Returns: (frameworks, risks, priority, min_retention_months)
    """
    from col_reaper.pii import PIICategory

    if not pii_signal or not pii_signal.is_pii:
        return [], [], "low", None

    cat = pii_signal.category

    if cat == PIICategory.HEALTH:
        return (
            [ComplianceFramework.HIPAA, ComplianceFramework.GDPR],
            [
                "PHI (Protected Health Information) may be present",
                "HIPAA minimum 6-year retention for some health records",
                "Requires HIPAA Business Associate review before deletion",
            ],
            "critical",
            72,  # 6 years
        )

    if cat == PIICategory.FINANCIAL:
        return (
            [ComplianceFramework.PCI_DSS, ComplianceFramework.GDPR, ComplianceFramework.CCPA],
            [
                "PCI-DSS Requirement 3: Protect stored cardholder data",
                "PCI-DSS Requirement 9.4.3: Secure disposal of card data",
                "GDPR Art.17 Right to Erasure applies",
            ],
            "critical",
            84,  # 7 years for financial records
        )

    if cat == PIICategory.BIOMETRIC:
        return (
            [ComplianceFramework.GDPR, ComplianceFramework.CCPA, ComplianceFramework.ISO27001],
            [
                "GDPR Art.9: biometric data is 'special category' — highest protection",
                "CCPA: biometric info is explicitly covered sensitive personal information",
                "ISO 27001 Annex A.8: data asset must be inventoried before deletion",
            ],
            "critical",
            None,
        )

    if cat == PIICategory.DIRECT_IDENTIFIER:
        frameworks = [ComplianceFramework.GDPR, ComplianceFramework.CCPA]
        if ComplianceFramework.SOC2 not in frameworks:
            frameworks.append(ComplianceFramework.SOC2)
        return (
            frameworks,
            [
                "GDPR Art.4(1): directly identifies a natural person",
                "CCPA: personal information as defined in Cal. Civ. Code § 1798.140",
                "SOC 2 CC6.1: logical access controls required for PII",
            ],
            "high",
            36,  # 3 years typical retention
        )

    if cat == PIICategory.CONTACT:
        return (
            [ComplianceFramework.GDPR, ComplianceFramework.CCPA, ComplianceFramework.SOC2],
            [
                "Contact data subject to GDPR Art.17 deletion requests",
                "Must verify no active data subject deletion requests before dropping",
            ],
            "high",
            36,
        )

    if cat == PIICategory.DEMOGRAPHIC:
        return (
            [ComplianceFramework.GDPR],
            [
                "Demographic data may be Art.9 special category (race, ethnic origin, religion)",
                "Review whether data constitutes special category requiring explicit consent",
            ],
            "medium",
            24,
        )

    if cat in (PIICategory.DEVICE, PIICategory.LOCATION):
        return (
            [ComplianceFramework.GDPR, ComplianceFramework.CCPA],
            [
                "Device/location data is personal data under GDPR Recital 30",
                "May be subject to CCPA if linked to a consumer",
            ],
            "medium",
            12,
        )

    return (
        [ComplianceFramework.GDPR],
        ["Potential PII — verify data content before dropping"],
        "low",
        None,
    )


def _required_actions_for_priority(priority: str, pii_signal: PIISignal | None) -> list[str]:
    """Return required actions before dropping based on priority."""
    actions = []
    if priority == "critical":
        actions.extend(
            [
                "Obtain written approval from Data Protection Officer (DPO)",
                "Verify no active data subject deletion requests (DSAR) reference this column",
                "Check data retention schedule — may require keeping data for N years",
                "Document deletion in data processing register (Art.30 GDPR)",
                "Inform data subjects if required by consent agreements",
            ]
        )
    elif priority == "high":
        actions.extend(
            [
                "Confirm column contains no live data subject requests",
                "Get sign-off from Privacy/Legal team",
                "Document action in data inventory / ROPA",
            ]
        )
    elif priority == "medium":
        actions.extend(
            [
                "Verify data content matches column name expectations",
                "Notify data owner before dropping",
            ]
        )
    else:
        actions.append("Standard review process — no special compliance requirements")

    return actions


def analyze_compliance(
    dead_columns: list[DeadColumn],
    since_days: int,
    warehouse: str,
    frameworks: list[str] | None = None,
    generated_by: str = "col-reaper",
) -> ComplianceReport:
    """
    Perform compliance analysis on dead columns.

    Classifies each dead column by applicable regulatory framework,
    assigns compliance priority, and generates required actions.

    Args:
        dead_columns:  Dead columns to analyze.
        since_days:    Scan period (for report metadata).
        warehouse:     Warehouse name (for report metadata).
        frameworks:    Filter to specific frameworks (default: all).
        generated_by:  Who/what ran this analysis (for audit trail).

    Returns:
        ComplianceReport with full compliance findings.
    """
    target_frameworks = set(frameworks or ComplianceFramework.ALL)
    findings: list[ComplianceFinding] = []
    pii_count = 0
    findings_by_framework: dict[str, int] = {f: 0 for f in ComplianceFramework.ALL}

    for dc in dead_columns:
        pii_signal = detect_pii(dc.column.column)
        if pii_signal.is_pii:
            pii_count += 1

        applicable, risks, priority, retention = _classify_frameworks(pii_signal)

        # Filter to requested frameworks
        applicable = [f for f in applicable if f in target_frameworks]

        if not applicable and not pii_signal.is_pii:
            continue  # Skip non-PII columns with no framework issues

        required_actions = _required_actions_for_priority(priority, pii_signal)

        finding = ComplianceFinding(
            database=getattr(dc.column, "database", ""),
            schema=dc.column.schema,
            table=dc.column.table,
            column=dc.column.column,
            table_full_name=dc.column.table_full_name,
            data_type=dc.column.data_type or "unknown",
            pii_signal=pii_signal if pii_signal.is_pii else None,
            applicable_frameworks=applicable,
            risks=risks,
            required_actions=required_actions,
            min_retention_months=retention,
            compliance_priority=priority,
        )
        findings.append(finding)

        for fw in applicable:
            findings_by_framework[fw] = findings_by_framework.get(fw, 0) + 1

    # Sort: critical first
    priority_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    findings.sort(key=lambda f: priority_order.get(f.compliance_priority, 99))

    safe_to_drop = len(dead_columns) - len(findings)

    workflow_steps = [
        "1. Run compliance analysis: col-reaper scan ... --compliance-report compliance.json",
        "2. Share compliance.json with your DPO / Privacy team",
        "3. For each 'critical' finding: obtain written DPO sign-off",
        "4. Check active DSAR (Data Subject Access Request) queue for column references",
        "5. Verify data retention schedules (some columns must be kept for 7+ years)",
        "6. After all approvals: run generated DROP statements in a transaction",
        "7. Archive the compliance report as evidence for auditors (SOC 2, GDPR Art.30)",
    ]

    return ComplianceReport(
        generated_at=datetime.now(timezone.utc).isoformat(),
        generated_by=generated_by,
        scan_period_days=since_days,
        warehouse=warehouse,
        total_dead_columns=len(dead_columns),
        pii_columns=pii_count,
        compliance_findings=findings,
        findings_by_framework={k: v for k, v in findings_by_framework.items() if v > 0},
        safe_to_drop=safe_to_drop,
        workflow_steps=workflow_steps,
    )


def format_compliance_terminal(report: ComplianceReport) -> str:
    """Format compliance report for terminal display."""
    critical = [f for f in report.compliance_findings if f.compliance_priority == "critical"]
    high = [f for f in report.compliance_findings if f.compliance_priority == "high"]
    medium = [f for f in report.compliance_findings if f.compliance_priority == "medium"]

    lines = [
        "🔒  Compliance Analysis Report",
        "─" * 72,
        f"   Dead columns analyzed:    {report.total_dead_columns}",
        f"   PII columns found:        {report.pii_columns}",
        f"   Compliance findings:      {len(report.compliance_findings)}",
        f"   Safe to drop (no issues): {report.safe_to_drop}",
        "",
    ]

    if report.findings_by_framework:
        lines.append("   Frameworks triggered:")
        for fw, count in sorted(report.findings_by_framework.items()):
            lines.append(f"   • {fw}: {count} column(s)")
        lines.append("")

    if critical:
        lines.append(
            f"🚨  CRITICAL — {len(critical)} column(s) require DPO approval before dropping:"
        )
        for f in critical[:10]:
            frameworks = ", ".join(f.applicable_frameworks[:3])
            lines.append(f"   {f.table_full_name}.{f.column}  [{frameworks}]")
            for risk in f.risks[:2]:
                lines.append(f"      ⚠️  {risk}")
        if len(critical) > 10:
            lines.append(f"   … and {len(critical) - 10} more")
        lines.append("")

    if high:
        lines.append(f"🔴  HIGH — {len(high)} column(s) require Privacy/Legal sign-off:")
        for f in high[:10]:
            frameworks = ", ".join(f.applicable_frameworks[:2])
            lines.append(f"   {f.table_full_name}.{f.column}  [{frameworks}]")
        if len(high) > 10:
            lines.append(f"   … and {len(high) - 10} more")
        lines.append("")

    if medium:
        lines.append(f"🟡  MEDIUM — {len(medium)} column(s) require data owner notification:")
        for f in medium[:10]:
            lines.append(f"   {f.table_full_name}.{f.column}")
        lines.append("")

    lines.extend(
        [
            "📋  Required workflow:",
            *[f"   {step}" for step in report.workflow_steps[:4]],
            "",
            "💾  Export full report: col-reaper scan ... --compliance-report compliance.json",
        ]
    )

    return "\n".join(lines)
