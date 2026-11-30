"""Arcs, beziers and helper lines and circles in the package-2 list tools (dogfood B).

``list_objects`` reports these four kinds with ids, and the GUI's selection actions
(group, move, align, distribute, arrange, copy, cut, duplicate, mirror, the arrays) take
them. Before, every package-2 tool but ``delete_objects`` resolved ids without them and
answered "No object with id" for an id ``list_objects`` had just returned. Each tool now
either does what the GUI does with the kind, or refuses it by a named code; none answers
``unknown_object``.
"""

# The tool table passes every call the same (ctx, curve, a, b); most use only some.
# ruff: noqa: ARG005

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import ArcItem, BezierItem, RectangleItem
from open_garden_planner.ui.canvas.items.construction_item import (
    ConstructionCircleItem,
    ConstructionLineItem,
)
from open_garden_planner.ui.operations import cad_edits, editing, selection
from open_garden_planner.ui.operations.context import OpContext


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=3000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view))


def _make(kind: str, layer_id: Any) -> Any:
    if kind == "arc":
        return ArcItem(QPointF(800, 800), 100.0, 0.0, 120.0, layer_id=layer_id)
    if kind == "bezier":
        return BezierItem(
            [QPointF(700, 700), QPointF(900, 760)],
            [QPointF(700, 700), QPointF(860, 820)],
            [QPointF(760, 640), QPointF(900, 760)],
            layer_id=layer_id,
        )
    if kind == "construction_line":
        return ConstructionLineItem(QPointF(700, 700), QPointF(950, 820))
    return ConstructionCircleItem(820.0, 820.0, 90.0)


KINDS = ["arc", "bezier", "construction_line", "construction_circle"]


def _setup(ctx: OpContext, kind: str) -> tuple[str, str, str]:
    layer = ctx.scene.active_layer.id if ctx.scene.active_layer else None
    curve = _make(kind, layer)
    ctx.scene.addItem(curve)
    rects = []
    for x in (200.0, 1500.0):
        rect = RectangleItem(x, 300.0, 100.0, 60.0, object_type=ObjectType.GENERIC_RECTANGLE,
                             layer_id=layer)
        ctx.scene.addItem(rect)
        rects.append(str(rect.item_id))
    return str(curve.item_id), rects[0], rects[1]


AXIS = {"axis_x1": 2000.0, "axis_y1": 0.0, "axis_x2": 2000.0, "axis_y2": 500.0}

#: tool -> (call, the codes it may refuse with for a kind it cannot take)
CALLS: dict[str, tuple[Callable[[OpContext, str, str, str], Any], set[str]]] = {
    "move_objects": (lambda c, k, a, b: selection.move_objects(
        c, item_ids=[k], dx=10.0, dy=5.0), set()),
    "group_objects": (lambda c, k, a, b: selection.group_objects(c, item_ids=[k, a]), set()),
    "align_objects": (lambda c, k, a, b: selection.align_objects(
        c, item_ids=[k, a], mode="LEFT"), set()),
    "distribute_objects": (lambda c, k, a, b: selection.distribute_objects(
        c, item_ids=[a, k, b], mode="HORIZONTAL"), {"unchanged"}),
    "arrange_objects": (lambda c, k, a, b: selection.arrange_objects(
        c, item_ids=[k], action="send_to_back"), {"already_at_back", "nothing_selected"}),
    "copy_objects": (lambda c, k, a, b: editing.copy_objects(c, item_ids=[k]), set()),
    "cut_objects": (lambda c, k, a, b: editing.cut_objects(c, item_ids=[k]), set()),
    "duplicate_objects": (lambda c, k, a, b: editing.duplicate_objects(c, item_ids=[k]),
                          set()),
    "mirror_objects": (lambda c, k, a, b: editing.mirror_objects(
        c, item_ids=[k], **AXIS), {"not_mirrorable"}),
    "create_linear_array": (lambda c, k, a, b: editing.create_linear_array(
        c, item_id=k, count=3, spacing_cm=200.0), {"not_copyable"}),
    "create_grid_array": (lambda c, k, a, b: editing.create_grid_array(
        c, item_id=k, rows=2, cols=2, row_spacing_cm=200.0, col_spacing_cm=200.0),
        {"not_copyable"}),
    "create_circular_array": (lambda c, k, a, b: editing.create_circular_array(
        c, item_id=k, count=3, radius_cm=300.0), {"not_copyable"}),
    # Closed shapes only: a curve or helper line is refused by name, not "unknown".
    "boolean_objects": (lambda c, k, a, b: editing.boolean_objects(
        c, item_ids=[a, k], operation="union"), {"not_closed"}),
    "split_objects": (lambda c, k, a, b: cad_edits.split_objects(
        c, item_ids=[k], x1=820.0, y1=600.0, x2=820.0, y2=1000.0),
        {"split_not_closed_shape"}),
}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("tool", sorted(CALLS))
def test_a_curve_id_is_found_and_handled(ctx: OpContext, tool: str, kind: str) -> None:
    curve, a, b = _setup(ctx, kind)
    call, allowed = CALLS[tool]
    depth = ctx.command_manager.undo_depth
    try:
        call(ctx, curve, a, b)
    except OperationRefused as refused:
        assert refused.code in allowed, (tool, kind, refused.code, str(refused))
        assert ctx.command_manager.undo_depth == depth
        return
    if tool != "copy_objects":
        assert ctx.command_manager.undo_depth == depth + 1, (tool, kind)
        ctx.command_manager.undo()
        assert ctx.command_manager.undo_depth == depth


SINGLE: dict[str, tuple[Callable[[OpContext, str], Any], str]] = {
    "trim_object": (lambda c, k: cad_edits.trim_object(c, item_id=k, x=800.0, y=900.0),
                    "not_trimmable"),
    "extend_object": (lambda c, k: cad_edits.extend_object(c, item_id=k, end="end"),
                      "not_a_polyline"),
    "offset_object": (lambda c, k: cad_edits.offset_object(
        c, item_id=k, distance_cm=10.0, direction="outward"), "not_offsettable"),
    "fillet_corner": (lambda c, k: cad_edits.corner_edit(
        c, kind="fillet", item_id=k, vertex_index=1, value=5.0), "unsupported_type"),
    "chamfer_corner": (lambda c, k: cad_edits.corner_edit(
        c, kind="chamfer", item_id=k, vertex_index=1, value=5.0), "unsupported_type"),
}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("tool", sorted(SINGLE))
def test_the_one_object_drawing_tools_name_a_curve_they_cannot_edit(
    ctx: OpContext, tool: str, kind: str
) -> None:
    """The #818 tools refuse a curve or helper geometry by its kind, not as unknown."""
    curve, _a, _b = _setup(ctx, kind)
    call, code = SINGLE[tool]
    with pytest.raises(OperationRefused) as refused:
        call(ctx, curve)
    assert refused.value.code == code, (tool, kind, str(refused.value))
    assert ctx.command_manager.undo_depth == 0
