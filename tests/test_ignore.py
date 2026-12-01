"""Tests for ignore file loading and matching (col_reaper/ignore.py)."""

from __future__ import annotations

import os
import tempfile

import pytest

from col_reaper.ignore import load_ignore_file, matches_ignore


# ── load_ignore_file ──────────────────────────────────────────────────────────

def test_load_nonexistent_returns_empty():
    result = load_ignore_file("/tmp/this_file_does_not_exist_col_reaper.ignore")
    assert result == set()


def test_load_explicit_path(tmp_path):
    f = tmp_path / ".col-reaper-ignore"
    f.write_text("analytics.orders.legacy_col\nusers.email\n")
    result = load_ignore_file(str(f))
    assert "analytics.orders.legacy_col" in result
    assert "users.email" in result


def test_load_strips_comments(tmp_path):
    f = tmp_path / ".col-reaper-ignore"
    f.write_text("# This is a comment\norders.old_col\n# another comment\nusers.ssn\n")
    result = load_ignore_file(str(f))
    assert "orders.old_col" in result
    assert "users.ssn" in result
    # comments should not be in the result
    for entry in result:
        assert not entry.startswith("#")


def test_load_strips_blank_lines(tmp_path):
    f = tmp_path / ".col-reaper-ignore"
    f.write_text("\n\norders.col\n\n\n")
    result = load_ignore_file(str(f))
    assert "" not in result
    assert "orders.col" in result


def test_load_lowercases_entries(tmp_path):
    f = tmp_path / ".col-reaper-ignore"
    f.write_text("ANALYTICS.ORDERS.LEGACY_COL\n")
    result = load_ignore_file(str(f))
    assert "analytics.orders.legacy_col" in result
    assert "ANALYTICS.ORDERS.LEGACY_COL" not in result


def test_load_returns_set(tmp_path):
    f = tmp_path / ".col-reaper-ignore"
    f.write_text("orders.col\nusers.email\n")
    result = load_ignore_file(str(f))
    assert isinstance(result, set)


def test_load_deduplicates(tmp_path):
    f = tmp_path / ".col-reaper-ignore"
    f.write_text("orders.col\norders.col\norders.col\n")
    result = load_ignore_file(str(f))
    assert len([e for e in result if e == "orders.col"]) == 1


def test_load_no_path_returns_empty_or_discovers(tmp_path, monkeypatch):
    """When no ignore file exists in cwd or home, returns empty set."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    result = load_ignore_file(None)
    assert isinstance(result, set)


# ── matches_ignore ────────────────────────────────────────────────────────────

def test_full_key_match():
    entries = {"analytics.orders.legacy_col"}
    assert matches_ignore("analytics", "orders", "legacy_col", entries)


def test_table_column_match():
    entries = {"orders.legacy_col"}
    assert matches_ignore("analytics", "orders", "legacy_col", entries)


def test_bare_column_match():
    entries = {"legacy_col"}
    assert matches_ignore("analytics", "orders", "legacy_col", entries)


def test_wildcard_table_match():
    entries = {"orders.*"}
    assert matches_ignore("analytics", "orders", "any_col", entries)
    assert matches_ignore("analytics", "orders", "another_col", entries)


def test_no_match():
    entries = {"analytics.orders.old_col"}
    assert not matches_ignore("analytics", "orders", "new_col", entries)


def test_different_schema_no_match():
    entries = {"prod.orders.legacy_col"}
    assert not matches_ignore("staging", "orders", "legacy_col", entries)


def test_different_table_no_match():
    entries = {"users.email"}
    assert not matches_ignore("analytics", "orders", "email", entries)


def test_bare_name_only_matches_column_not_table():
    # bare 'email' should match only as column name
    entries = {"email"}
    assert matches_ignore("analytics", "orders", "email", entries)
    # but NOT match the table name itself
    assert not matches_ignore("analytics", "email", "some_col", entries)


def test_case_insensitive_match():
    entries = {"analytics.orders.legacy_col"}  # already lowercased by loader
    assert matches_ignore("ANALYTICS", "ORDERS", "LEGACY_COL", entries)


def test_empty_ignore_set():
    assert not matches_ignore("analytics", "orders", "col", set())


def test_wildcard_does_not_match_different_table():
    entries = {"users.*"}
    assert not matches_ignore("analytics", "orders", "col", entries)


def test_multiple_entries():
    entries = {"analytics.orders.old_col", "users.email", "ssn"}
    assert matches_ignore("analytics", "orders", "old_col", entries)
    assert matches_ignore("any", "users", "email", entries)
    assert matches_ignore("any", "any", "ssn", entries)
    assert not matches_ignore("any", "any", "created_at", entries)
