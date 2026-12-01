"""Tests for PII detection (col_reaper/pii.py)."""

from __future__ import annotations

import pytest

from col_reaper.pii import PIICategory, PIISignal, detect_pii, pii_emoji


# ── High-confidence detections ────────────────────────────────────────────────

def test_ssn_detected():
    sig = detect_pii("ssn")
    assert sig.is_pii
    assert sig.confidence == "high"
    assert sig.category == PIICategory.DIRECT_IDENTIFIER


def test_email_detected():
    sig = detect_pii("email_address")
    assert sig.is_pii
    assert sig.confidence == "high"


def test_phone_detected():
    sig = detect_pii("phone_number")
    assert sig.is_pii
    assert sig.confidence == "high"
    assert sig.category == PIICategory.CONTACT


def test_credit_card_detected():
    sig = detect_pii("credit_card_number")
    assert sig.is_pii
    assert sig.confidence == "high"
    assert sig.category == PIICategory.FINANCIAL


def test_bank_account_detected():
    sig = detect_pii("bank_account_no")
    assert sig.is_pii
    assert sig.confidence == "high"


def test_fingerprint_detected():
    sig = detect_pii("fingerprint_hash")
    assert sig.is_pii
    assert sig.confidence == "high"
    assert sig.category == PIICategory.BIOMETRIC


def test_dob_detected():
    sig = detect_pii("date_of_birth")
    assert sig.is_pii
    assert sig.confidence == "high"
    assert sig.category == PIICategory.DEMOGRAPHIC


def test_full_name_detected():
    sig = detect_pii("full_name")
    assert sig.is_pii
    assert sig.confidence == "high"


def test_password_detected():
    sig = detect_pii("password_hash")
    assert sig.is_pii
    assert sig.confidence == "high"
    assert sig.category == PIICategory.DIRECT_IDENTIFIER


def test_medical_record_detected():
    sig = detect_pii("medical_record_id")
    assert sig.is_pii
    assert sig.confidence == "high"
    assert sig.category == PIICategory.HEALTH


# ── Medium-confidence detections ──────────────────────────────────────────────

def test_name_medium():
    # generic "last_name" matches the high-confidence personal name pattern
    sig = detect_pii("last_name")
    assert sig.is_pii
    assert sig.confidence == "high"


def test_address_medium():
    sig = detect_pii("billing_address")
    assert sig.is_pii
    assert sig.confidence == "medium"
    assert sig.category in (PIICategory.LOCATION, PIICategory.CONTACT)


def test_ip_address_medium():
    sig = detect_pii("ip_address")
    assert sig.is_pii
    assert sig.confidence == "medium"
    # ip_address maps to DEVICE category
    assert sig.category == PIICategory.DEVICE


def test_gender_medium():
    sig = detect_pii("gender")
    assert sig.is_pii
    assert sig.confidence == "medium"
    assert sig.category == PIICategory.DEMOGRAPHIC


def test_salary_medium():
    sig = detect_pii("salary_usd")
    assert sig.is_pii
    assert sig.confidence == "medium"
    assert sig.category == PIICategory.FINANCIAL


def test_latitude_medium():
    sig = detect_pii("last_known_latitude")
    assert sig.is_pii
    assert sig.confidence == "medium"
    assert sig.category == PIICategory.LOCATION


def test_insurance_medium():
    sig = detect_pii("insurance_policy_id")
    assert sig.is_pii
    assert sig.confidence == "medium"
    assert sig.category == PIICategory.HEALTH


def test_age_medium():
    sig = detect_pii("user_age")
    assert sig.is_pii
    assert sig.confidence == "medium"


# ── Low-confidence detections ─────────────────────────────────────────────────

def test_customer_low():
    sig = detect_pii("customer_segment")
    assert sig.is_pii
    assert sig.confidence == "low"


def test_user_low():
    sig = detect_pii("user_id")
    assert sig.is_pii
    assert sig.confidence == "low"


def test_encrypted_pii_low():
    sig = detect_pii("encrypted_value")
    assert sig.is_pii
    assert sig.confidence == "low"


# ── Non-PII columns ───────────────────────────────────────────────────────────

def test_created_at_not_pii():
    sig = detect_pii("created_at")
    assert not sig.is_pii


def test_amount_not_pii():
    sig = detect_pii("order_amount")
    assert not sig.is_pii


def test_product_id_not_pii():
    sig = detect_pii("product_id")
    assert not sig.is_pii


def test_status_not_pii():
    sig = detect_pii("order_status")
    assert not sig.is_pii


def test_revenue_not_pii():
    sig = detect_pii("monthly_revenue")
    assert not sig.is_pii


def test_legacy_flag_not_pii():
    sig = detect_pii("is_deprecated")
    assert not sig.is_pii


# ── GDPR notes present ────────────────────────────────────────────────────────

def test_gdpr_note_present_for_pii():
    sig = detect_pii("email")
    assert sig.gdpr_note
    assert len(sig.gdpr_note) > 5


def test_gdpr_note_empty_for_non_pii():
    sig = detect_pii("order_count")
    assert sig.gdpr_note == ""


# ── PIISignal dataclass ────────────────────────────────────────────────────────

def test_pii_signal_is_dataclass():
    sig = detect_pii("email")
    assert isinstance(sig, PIISignal)
    assert hasattr(sig, "is_pii")
    assert hasattr(sig, "category")
    assert hasattr(sig, "confidence")
    assert hasattr(sig, "reason")
    assert hasattr(sig, "gdpr_note")


# ── Emoji helper ──────────────────────────────────────────────────────────────

def test_pii_emoji_high():
    sig = detect_pii("ssn")
    emoji = pii_emoji(sig)
    assert emoji == "🔐"


def test_pii_emoji_medium():
    sig = detect_pii("billing_address")
    emoji = pii_emoji(sig)
    assert emoji == "⚠️"


def test_pii_emoji_low():
    # "customer_segment" has "customer" in it → low confidence (word boundary match)
    sig = detect_pii("customer_segment")
    # low-confidence boundary pattern \bcustomer\b matches
    assert sig.is_pii
    emoji = pii_emoji(sig)
    assert emoji == "❓"


def test_pii_emoji_none_for_non_pii():
    sig = detect_pii("order_count")
    emoji = pii_emoji(sig)
    assert emoji == ""


# ── Case-insensitive matching ─────────────────────────────────────────────────

def test_uppercase_column_name():
    sig = detect_pii("EMAIL_ADDRESS")
    assert sig.is_pii


def test_mixed_case_ssn():
    sig = detect_pii("SSN_Number")
    assert sig.is_pii


# ── Partial / substring matching ──────────────────────────────────────────────

def test_embedded_email():
    sig = detect_pii("user_email_verified")
    assert sig.is_pii


def test_embedded_phone():
    sig = detect_pii("contact_phone_ext")
    assert sig.is_pii


def test_tax_id():
    sig = detect_pii("tax_id")
    assert sig.is_pii


def test_passport():
    sig = detect_pii("passport_number")
    assert sig.is_pii
    assert sig.category == PIICategory.DIRECT_IDENTIFIER
