"""Tests for the CI timing follow-up issue filer (#1336)."""

from __future__ import annotations

import pytest
from scripts.ci_timing_followup import (
    OverBudgetEntry,
    issue_body,
    issue_title,
    parse_report,
)

pytestmark = pytest.mark.guard


def test_parse_report_extracts_tolerance_warnings() -> None:
    text = (
        "OVER BUDGET (tolerance): tests/a.py::test_x took 22.2 s, over the 20 s duration budget\n"
        "::warning title=Over the duration budget::tests/b.py::test_y took 25.0 s, over the 20 s\n"
        "some other line\n"
    )
    entries = parse_report(text)
    assert len(entries) == 2
    assert entries[0].node_id == "tests/a.py::test_x"
    assert entries[0].seconds == 22.2
    assert entries[0].kind == "tolerance"
    assert entries[1].node_id == "tests/b.py::test_y"
    assert entries[1].kind == "tolerance"


def test_parse_report_extracts_ceiling_failures() -> None:
    text = (
        "OVER BUDGET: tests/a.py::test_x took 35.0 s, over the 30 s duration budget\n"
        "::error title=Over the duration budget::tests/b.py::test_y took 40.0 s, over the 30 s\n"
    )
    entries = parse_report(text)
    assert len(entries) == 2
    assert all(e.kind == "ceiling" for e in entries)


def test_parse_report_ignores_unrelated_lines() -> None:
    text = "PASSED tests/a.py::test_x\nSome random output\n"
    assert parse_report(text) == []


def test_issue_title_includes_node_id() -> None:
    assert issue_title("tests/a.py::test_x") == "CI timing: tests/a.py::test_x"


def test_issue_body_carries_all_context() -> None:
    entry = OverBudgetEntry("tests/a.py::test_x", 22.2, "tolerance")
    body = issue_body(entry, 20.0, 1.25, 1.5, "0", "abc123", "https://example.com/run/1")
    assert "tests/a.py::test_x" in body
    assert "22.2" in body
    assert "20" in body
    assert "25" in body  # 20 * 1.25
    assert "30" in body  # 20 * 1.5
    assert "abc123" in body
    assert "https://example.com/run/1" in body
    assert "soft-tolerance" in body


def test_issue_body_marks_ceiling_as_failure() -> None:
    entry = OverBudgetEntry("tests/a.py::test_x", 35.0, "ceiling")
    body = issue_body(entry, 20.0, 1.25, 1.5, "0", "abc123", "https://example.com/run/1")
    assert "hard-ceiling overrun (run failed)" in body
