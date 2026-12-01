"""
PII column detection for col-reaper.

Before dropping a dead column, teams MUST check whether it contains
Personally Identifiable Information (PII). Dropping PII columns without
a proper GDPR/CCPA deletion workflow can:
  - Violate data subject deletion requests
  - Destroy audit trails needed for compliance
  - Expose the company to regulatory fines

This module uses name-pattern heuristics to flag likely-PII columns.
It is NOT a substitute for a proper data classification tool — it is
a first-pass safety net to catch obvious cases.

Coverage:
  - Direct identifiers: name, email, phone, SSN, passport, national ID
  - Indirect identifiers: IP address, device ID, cookie, location data
  - Financial: credit card, bank account, routing number
  - Health: diagnosis, medication, condition, insurance
  - Biometric: fingerprint, face, voice, retina
  - Age/demographic: DOB, birthdate, gender, race, religion

Teams should maintain their own .col-reaper-pii-patterns file for
organization-specific PII column names.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class PIICategory(str, Enum):
    """Category of PII detected."""

    DIRECT_IDENTIFIER = "direct_identifier"
    CONTACT = "contact"
    FINANCIAL = "financial"
    HEALTH = "health"
    BIOMETRIC = "biometric"
    DEMOGRAPHIC = "demographic"
    DEVICE = "device"
    LOCATION = "location"
    BEHAVIORAL = "behavioral"


@dataclass
class PIISignal:
    """Result of PII detection for a single column."""

    is_pii: bool
    category: PIICategory | None
    confidence: str  # "high" | "medium" | "low"
    reason: str
    gdpr_note: str  # Action required under GDPR/CCPA


# High-confidence PII patterns — almost certainly PII
# Uses re.search() so patterns match anywhere in the column name
_HIGH_CONFIDENCE: list[tuple[re.Pattern, PIICategory, str]] = [
    # Government / national identifiers
    (
        re.compile(
            r"ssn|social.?security|national.?id|passport|tax.?id|tin\b|ein\b|nino\b",
            re.IGNORECASE,
        ),
        PIICategory.DIRECT_IDENTIFIER,
        "government ID",
    ),
    # Email — broad: matches user_email_verified, emailaddr, etc.
    (
        re.compile(r"email|e.?mail", re.IGNORECASE),
        PIICategory.CONTACT,
        "email address",
    ),
    # Phone — broad: matches contact_phone_ext, phone_number, etc.
    (
        re.compile(r"phone|mobile|telephone|tel\b|cell_num", re.IGNORECASE),
        PIICategory.CONTACT,
        "phone number",
    ),
    # Payment card
    (
        re.compile(r"credit.?card|card.?number|card.?num|cc.?num|cvv|cvc\b|\bpan\b", re.IGNORECASE),
        PIICategory.FINANCIAL,
        "payment card data",
    ),
    # Bank account
    (
        re.compile(
            r"bank.?account|account.?number|routing.?number|iban|bic\b|swift.?code",
            re.IGNORECASE,
        ),
        PIICategory.FINANCIAL,
        "bank account",
    ),
    # Biometrics
    (
        re.compile(r"fingerprint|face.?id|retina|biometric|voice.?print", re.IGNORECASE),
        PIICategory.BIOMETRIC,
        "biometric data",
    ),
    # Date of birth
    (
        re.compile(r"date.?of.?birth|dob\b|birth.?date|birthdate|birthday", re.IGNORECASE),
        PIICategory.DEMOGRAPHIC,
        "date of birth",
    ),
    # Personal name — specific patterns (full/first/last) are high confidence
    (
        re.compile(
            r"full.?name|first.?name|last.?name|surname|given.?name|middle.?name", re.IGNORECASE
        ),
        PIICategory.DIRECT_IDENTIFIER,
        "personal name",
    ),
    # Credentials
    (
        re.compile(r"password|passwd|pwd\b|secret.?key|api.?key|private.?key", re.IGNORECASE),
        PIICategory.DIRECT_IDENTIFIER,
        "credential/secret",
    ),
    # Medical
    (
        re.compile(
            r"medical.?record|diagnosis|medication|prescription|health.?condition|icd.?code",
            re.IGNORECASE,
        ),
        PIICategory.HEALTH,
        "medical data",
    ),
]

# Medium-confidence PII patterns — likely PII depending on context
_MEDIUM_CONFIDENCE: list[tuple[re.Pattern, PIICategory, str]] = [
    # Generic name (not first/last/full — those are high)
    (
        re.compile(r"(^|_)name($|_)", re.IGNORECASE),
        PIICategory.DIRECT_IDENTIFIER,
        "name field",
    ),
    # IP address — MUST come before the general address pattern
    (
        re.compile(r"ip.?address|ipaddr|client.?ip|user.?ip|remote.?addr", re.IGNORECASE),
        PIICategory.DEVICE,
        "IP address",
    ),
    # Address — broad: billing_address, shipping_addr, street_address
    # Uses negative lookbehind to avoid matching ip_address
    (
        re.compile(
            r"(?<!ip_)address|(?<!ip)addr(?!ess)|street|zip.?code|postal.?code|(^|_)city($|_)|(^|_)state($|_)",
            re.IGNORECASE,
        ),
        PIICategory.LOCATION,
        "address data",
    ),
    # Device identifiers
    (
        re.compile(
            r"device.?id|device.?fingerprint|(^|_)cookie($|_)|session.?token|user.?agent",
            re.IGNORECASE,
        ),
        PIICategory.DEVICE,
        "device identifier",
    ),
    # Sensitive demographics
    (
        re.compile(r"\bgender\b|\bsex\b|\brace\b|ethnicity|religion|sexual.?orient", re.IGNORECASE),
        PIICategory.DEMOGRAPHIC,
        "sensitive demographic",
    ),
    # Salary / income — broad: salary_usd, annual_salary, income_band, etc.
    (
        re.compile(r"salary|income|\bwage\b|compensation|net.?worth", re.IGNORECASE),
        PIICategory.FINANCIAL,
        "financial information",
    ),
    # IP address — check BEFORE general location to ensure DEVICE category wins
    (
        re.compile(r"ip.?address|ipaddr|client.?ip|user.?ip|remote.?addr", re.IGNORECASE),
        PIICategory.DEVICE,
        "IP address",
    ),
    # Location / GPS
    (
        re.compile(
            r"latitude|longitude|(^|_)gps($|_)|geolocation|geo.?lat|geo.?lng|(^|_)location($|_)",
            re.IGNORECASE,
        ),
        PIICategory.LOCATION,
        "location data",
    ),
    # Insurance / health admin
    (
        re.compile(r"insurance|policy.?num|claim.?id|provider.?id", re.IGNORECASE),
        PIICategory.HEALTH,
        "insurance data",
    ),
    # Age — match "age" as a word-segment in underscore names: user_age, age_group, age
    (
        re.compile(r"(^|_)age($|_)|birth.?year|(^|_)yob($|_)", re.IGNORECASE),
        PIICategory.DEMOGRAPHIC,
        "age/birth year",
    ),
]

# Low-confidence — could be PII depending on context
# Use (^|_) and ($|_) instead of \b because \b doesn't work around underscores
_LOW_CONFIDENCE: list[tuple[re.Pattern, PIICategory, str]] = [
    (
        re.compile(
            r"(^|_)(customer|client|user|person|individual)($|_)",
            re.IGNORECASE,
        ),
        PIICategory.DIRECT_IDENTIFIER,
        "person reference",
    ),
    (
        re.compile(r"\bphoto\b|\bavatar\b|profile.?pic|headshot", re.IGNORECASE),
        PIICategory.BIOMETRIC,
        "photo/image",
    ),
    (
        re.compile(r"encrypted|hashed|pii_|personal_", re.IGNORECASE),
        PIICategory.DIRECT_IDENTIFIER,
        "marked as PII/encrypted",
    ),
]

_GDPR_NOTES = {
    PIICategory.DIRECT_IDENTIFIER: "GDPR Art.17: verify deletion requests before dropping; retain audit trail",
    PIICategory.CONTACT: "GDPR Art.17: contact data subject to right-to-erasure — coordinate with DPO",
    PIICategory.FINANCIAL: "PCI-DSS scope: consult security team before dropping payment data columns",
    PIICategory.HEALTH: "HIPAA/GDPR special category: requires explicit legal basis to process or delete",
    PIICategory.BIOMETRIC: "GDPR Art.9 special category: highest protection — requires DPA approval to delete",
    PIICategory.DEMOGRAPHIC: "GDPR Art.9: special category data — verify no active processing before dropping",
    PIICategory.DEVICE: "GDPR recital 30: device IDs are personal data — check cookie consent implications",
    PIICategory.LOCATION: "GDPR: precise location is personal data — check if used for consent-based tracking",
    PIICategory.BEHAVIORAL: "GDPR: behavioral data tied to users is personal data — verify retention policy",
}


def detect_pii(column_name: str) -> PIISignal:
    """
    Detect whether a column name suggests it contains PII.

    Uses regex pattern matching on the column name only.
    Does NOT read actual data — purely name-based heuristic.

    Returns a PIISignal with:
      - is_pii: True if any pattern matched
      - category: type of PII detected
      - confidence: high/medium/low
      - reason: human-readable explanation
      - gdpr_note: compliance action required
    """
    name = column_name.strip()

    for pattern, category, reason in _HIGH_CONFIDENCE:
        if pattern.search(name):
            return PIISignal(
                is_pii=True,
                category=category,
                confidence="high",
                reason=f"Column name matches {reason} pattern",
                gdpr_note=_GDPR_NOTES.get(category, "Consult your DPO before dropping this column"),
            )

    for pattern, category, reason in _MEDIUM_CONFIDENCE:
        if pattern.search(name):
            return PIISignal(
                is_pii=True,
                category=category,
                confidence="medium",
                reason=f"Column name may indicate {reason}",
                gdpr_note=_GDPR_NOTES.get(category, "Verify data content before dropping"),
            )

    for pattern, category, reason in _LOW_CONFIDENCE:
        if pattern.search(name):
            return PIISignal(
                is_pii=True,
                category=category,
                confidence="low",
                reason=f"Column name possibly contains {reason}",
                gdpr_note="Review data content to confirm whether PII is present",
            )

    return PIISignal(
        is_pii=False,
        category=None,
        confidence="high",
        reason="No PII patterns detected in column name",
        gdpr_note="",
    )


def pii_emoji(signal: PIISignal) -> str:
    """Return an emoji indicator for PII status."""
    if not signal.is_pii:
        return ""
    return {"high": "🔐", "medium": "⚠️", "low": "❓"}.get(signal.confidence, "⚠️")
