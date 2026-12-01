"""``broken_constraints`` (#825): which held constraints an edit left out of tolerance.

A residual that is not a number (a degenerate anchor, a NaN coordinate) must count as
broken: a plain ``after > limit`` is False for NaN, so such a constraint passed (review r7).
"""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any

import pytest

from open_garden_planner.ui import constraint_presentation
from open_garden_planner.ui.operations.constrained import broken_constraints


def _scene(*cids: str) -> Any:
    constraints = {cid: SimpleNamespace(id=cid) for cid in cids}
    return SimpleNamespace(constraint_graph=SimpleNamespace(constraints=constraints))


@pytest.mark.parametrize(("residual", "broken"), [
    (0.0, False),
    (math.nan, True),
    (math.inf, True),
    (None, True),
    (5.0, True),
])
def test_a_residual_that_is_not_within_the_limit_is_broken(
        monkeypatch: pytest.MonkeyPatch, residual: Any, broken: bool) -> None:
    monkeypatch.setattr(constraint_presentation, "constraint_residual",
                        lambda _scene, _constraint: residual)
    scene = _scene("c1")
    result = broken_constraints(scene, {"c1": 0.0})
    assert [c.id for c in result] == (["c1"] if broken else [])


def test_a_constraint_gone_from_the_graph_is_not_judged(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(constraint_presentation, "constraint_residual",
                        lambda _scene, _constraint: math.nan)
    assert broken_constraints(_scene(), {"gone": 0.0}) == []
