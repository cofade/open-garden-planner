"""A redo of an array with constraints restores the SAME constraints (#832).

``LinearArrayCommand`` and ``GridArrayCommand`` used to mint new constraint ids on every
``execute``, so after undo and redo the plan held different constraint ids than after the
first call: the parity harness (G5) compares the plan after a redo with the plan after the
call and reported the difference.
"""

from __future__ import annotations

from typing import Any

import pytest

from open_garden_planner.core.commands import (
    CommandManager,
    GridArrayCommand,
    LinearArrayCommand,
)
from open_garden_planner.core.constraints import AnchorRef, ConstraintGraph
from open_garden_planner.core.measure_snapper import AnchorType
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items import RectangleItem


def _items(scene: CanvasScene, n: int) -> list[RectangleItem]:
    items = [
        RectangleItem(x=100.0 * i, y=100.0, width=40.0, height=30.0,
                      object_type=ObjectType.GENERIC_RECTANGLE)
        for i in range(n)
    ]
    scene.addItem(items[0])
    return items


def _pairs(items: list[Any]) -> list[tuple[AnchorRef, AnchorRef, float]]:
    return [
        (AnchorRef(a.item_id, AnchorType.CENTER), AnchorRef(b.item_id, AnchorType.CENTER), 100.0)
        for a, b in zip(items, items[1:], strict=False)
    ]


@pytest.mark.parametrize("command_class", [LinearArrayCommand, GridArrayCommand])
def test_redo_restores_the_same_constraint_ids(qtbot: Any, command_class: Any) -> None:
    scene = CanvasScene(width_cm=2000, height_cm=2000)
    graph = ConstraintGraph()
    items = _items(scene, 4)
    manager = CommandManager()
    command = command_class(scene, items[1:], constraint_pairs=_pairs(items), graph=graph)
    manager.execute(command)
    first = sorted(str(c.constraint_id) for c in graph.constraints.values())
    assert len(first) == 3

    manager.undo()
    assert not graph.constraints
    manager.redo()
    assert sorted(str(c.constraint_id) for c in graph.constraints.values()) == first
    manager.undo()
    manager.redo()
    assert sorted(str(c.constraint_id) for c in graph.constraints.values()) == first
