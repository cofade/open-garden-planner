"""#1330: the three constraint commands replay solver geometry in one order.

Forward: moves, rotations, vertex moves. Undo: vertex moves, rotations, moves.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.commands import (
    AddConstraintCommand,
    ConstraintFollowCommand,
    EditConstraintDistanceCommand,
)
from open_garden_planner.core.constraints import (
    AnchorRef,
    ConstraintGraph,
    ConstraintType,
)
from open_garden_planner.core.measure_snapper import AnchorType


class _Recorder:
    """Minimal item interface the three constraint commands touch."""

    def __init__(self, log: list[tuple[Any, ...]], name: str) -> None:
        self._log = log
        self._name = name

    def scene(self) -> None:
        return None

    def setPos(self, position: QPointF) -> None:
        self._log.append(
            ("move", self._name, round(position.x(), 3), round(position.y(), 3))
        )

    def _move_vertex_to(self, index: int, point: QPointF) -> None:
        self._log.append(
            ("vertex", self._name, index, round(point.x(), 3), round(point.y(), 3))
        )


def _rotator(log: list[tuple[Any, ...]], name: str) -> Any:
    def apply(item: Any, angle: float) -> None:
        log.append(("rotate", name, round(float(angle), 3)))

    apply._is_canonical_rotation = True  # type: ignore[attr-defined]
    return apply


def _payload(
    log: list[tuple[Any, ...]],
) -> tuple[list[Any], list[Any], list[Any]]:
    item = _Recorder(log, "r")
    moves = [(item, QPointF(1.0, 2.0), QPointF(11.0, 22.0))]
    rotations = [(item, 10.0, 40.0, _rotator(log, "r"))]
    vertex_moves = [(item, 2, QPointF(3.0, 4.0), QPointF(5.0, 6.0))]
    return moves, rotations, vertex_moves


def _follow(payload: tuple[list[Any], list[Any], list[Any]]) -> Any:
    moves, rotations, vertex_moves = payload
    return ConstraintFollowCommand(
        moves, vertex_moves=vertex_moves, rotations=rotations
    )


def _add(payload: tuple[list[Any], list[Any], list[Any]]) -> Any:
    moves, rotations, vertex_moves = payload
    graph = ConstraintGraph()
    return AddConstraintCommand(
        graph,
        AnchorRef(uuid4(), AnchorType.CENTER, 0),
        AnchorRef(uuid4(), AnchorType.CENTER, 0),
        100.0,
        ConstraintType.DISTANCE,
        item_moves=moves,
        item_rotations=rotations,
        vertex_moves=vertex_moves,
    )


def _edit(payload: tuple[list[Any], list[Any], list[Any]]) -> Any:
    moves, rotations, vertex_moves = payload
    graph = ConstraintGraph()
    existing = graph.add_constraint(
        AnchorRef(uuid4(), AnchorType.CENTER, 0),
        AnchorRef(uuid4(), AnchorType.CENTER, 0),
        100.0,
        constraint_type=ConstraintType.DISTANCE,
    )
    return EditConstraintDistanceCommand(
        graph,
        existing.constraint_id,
        100.0,
        150.0,
        item_moves=moves,
        vertex_moves=vertex_moves,
        rotations=rotations,
    )


@pytest.mark.parametrize("factory", [_follow, _add, _edit], ids=["follow", "add", "edit"])
def test_constraint_geometry_replays_forward_and_reverse_in_one_order(
    factory: Any,
) -> None:
    log: list[tuple[Any, ...]] = []
    command = factory(_payload(log))

    command.execute()
    assert log == [
        ("move", "r", 11.0, 22.0),
        ("rotate", "r", 40.0),
        ("vertex", "r", 2, 5.0, 6.0),
    ]

    log.clear()
    command.undo()
    assert log == [
        ("vertex", "r", 2, 3.0, 4.0),
        ("rotate", "r", 10.0),
        ("move", "r", 1.0, 2.0),
    ]
