"""Tests for the CI flake rerun policy (#1352, D7)."""

from __future__ import annotations

import pytest
from scripts.ci_flake_rerun import (
    has_functional_timeout,
    has_hard_ceiling_overrun,
    is_known_flake,
    parse_failures,
)

pytestmark = pytest.mark.guard


def test_parse_failures_extracts_node_ids() -> None:
    text = (
        "FAILED tests/a.py::test_x - AssertionError\n"
        "FAILED tests/b.py::test_y - Timeout\n"
        "PASSED tests/c.py::test_z\n"
    )
    assert parse_failures(text) == ["tests/a.py::test_x", "tests/b.py::test_y"]


def test_functional_timeout_is_detected() -> None:
    assert has_functional_timeout("Timeout >300.0s")
    assert has_functional_timeout("some output\nTimeout >180.0s\nmore output")
    assert not has_functional_timeout("all tests passed")


def test_hard_ceiling_overrun_is_detected() -> None:
    assert has_hard_ceiling_overrun("OVER BUDGET: tests/a.py::test_x took 35.0 s")
    assert not has_hard_ceiling_overrun("OVER BUDGET (tolerance): tests/a.py::test_x took 22.0 s")
    assert not has_hard_ceiling_overrun("all tests passed")


def test_is_known_flake_matches_registered_prefixes() -> None:
    # KNOWN_FLAKES is empty by default; monkeypatch it for the test
    import scripts.ci_flake_rerun as mod
    original = mod.KNOWN_FLAKES
    mod.KNOWN_FLAKES = {"tests/integration/test_agent_network_actions.py": "#9999"}
    try:
        assert is_known_flake("tests/integration/test_agent_network_actions.py::test_x")
        assert not is_known_flake("tests/unit/test_something.py::test_y")
    finally:
        mod.KNOWN_FLAKES = original
