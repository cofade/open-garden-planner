"""The 13 constraint tools' exact outcome, recorded before #819's extraction.

``run_gesture`` checks what each tool advertises (the relation holds, one undo step
restores the drawing, a redo re-applies it). This test adds the exact numbers: the
geometry of every object after the gesture and the saved form of the constraint,
compared with ``tests/data/constraint_gesture_golden.json``, which was recorded on
the code BEFORE the tools were moved onto the ``add_constraint`` operation (#819).
A refactor that changes any outcome, however slightly, fails here.

Regenerate only for a deliberate behaviour change:
``OGP_REGENERATE_GESTURE_GOLDEN=1 pytest tests/integration/test_constraint_gesture_golden.py -n 0``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from tests.constraint_tool_helpers import SCENARIOS, run_gesture

GOLDEN = Path(__file__).resolve().parents[1] / "data" / "constraint_gesture_golden.json"
CASES = [(name, rotation, "H") for name in SCENARIOS for rotation in (0, 45, 215)]
CASES += [("symmetry", rotation, "V") for rotation in (0, 45)]


def _round(value: float) -> float:
    # Six decimals: far below the 0.01 cm the app displays, far above float noise.
    return round(float(value), 6) + 0.0


def _record(items: list[Any], constraint: Any) -> dict[str, Any]:
    shapes = []
    for item in items:
        rect = item.rect()
        shapes.append({
            "pos": [_round(item.pos().x()), _round(item.pos().y())],
            "rect": [_round(rect.x()), _round(rect.y()), _round(rect.width()), _round(rect.height())],
            "rotation": _round(item.rotation()),
        })
    saved = constraint.to_dict()
    saved.pop("constraint_id")
    # Object ids are random per run: name each object by its place in ``items``.
    index = {str(item.item_id): n for n, item in enumerate(items)}
    for key in ("anchor_a", "anchor_b", "anchor_c"):
        if isinstance(saved.get(key), dict):
            saved[key] = {**saved[key], "item_id": index[saved[key]["item_id"]]}
    for key in ("target_distance", "target_x", "target_y"):
        if key in saved:
            saved[key] = _round(saved[key])
    return {"items": shapes, "constraint": saved}


def _load() -> dict[str, Any]:
    return json.loads(GOLDEN.read_text(encoding="utf-8")) if GOLDEN.exists() else {}


@pytest.mark.parametrize(("name", "rotation", "axis"), CASES)
def test_gesture_outcome_matches_the_recording(canvas, monkeypatch, name, rotation, axis):
    _tool, items = run_gesture(canvas, monkeypatch, name, rotation=rotation, axis=axis)
    graph = canvas.scene().constraint_graph
    (constraint,) = graph.constraints.values()
    key = f"{name}/{rotation}/{axis}"
    observed = _record(items, constraint)
    if os.environ.get("OGP_REGENERATE_GESTURE_GOLDEN") == "1":
        data = _load()
        data[key] = observed
        GOLDEN.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        return
    assert observed == _load()[key]
