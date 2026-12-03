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


@pytest.mark.parametrize("kind", KINDS)
def test_pre_package_2_tools_address_curves_and_construction_geometry(
    ctx: OpContext, kind: str
) -> None:
    """#1131: every pre-package-2 tool resolves curves and helper geometry instead of 'No object'."""
    from open_garden_planner.models.layer import Layer
    from open_garden_planner.ui.operations import geometry as geom_ops
    from open_garden_planner.ui.operations import layers as layer_ops
    from open_garden_planner.ui.operations import objects as obj_ops
    from open_garden_planner.ui.operations import properties as prop_ops

    extra_layer = Layer(name="Extra")
    ctx.scene.add_layer(extra_layer)
    curve, _a, _b = _setup(ctx, kind)
    base_depth = ctx.command_manager.undo_depth

    # Supported writes succeed in one undo step each; set_object_layer succeeds
    # for arcs/beziers and refuses construction helpers (which carry no layer).
    move_ops: list[tuple[Any, dict[str, Any]]] = [
        (obj_ops.move_object, {"item_id": curve, "dx": 20.0, "dy": 15.0}),
        (obj_ops.set_object_position, {"item_id": curve, "x": 850.0, "y": 950.0}),
    ]
    if kind in ("arc", "bezier"):
        move_ops.append(
            (layer_ops.set_object_layer, {"item_id": curve, "layer_id": str(extra_layer.id)})
        )
    for fn, kwargs in move_ops:
        res = fn(ctx, **kwargs)
        assert res["undo_description"]
        assert ctx.command_manager.undo_depth == base_depth + 1
        ctx.command_manager.undo()
        assert ctx.command_manager.undo_depth == base_depth

    if kind in ("construction_line", "construction_circle"):
        with pytest.raises(ValueError) as exc_info:
            layer_ops.set_object_layer(ctx, item_id=curve, layer_id=str(extra_layer.id))
        msg = str(exc_info.value)
        assert kind in msg and "no layer" in msg
        assert ctx.command_manager.undo_depth == base_depth

    # arrange_object either succeeds in 1 step or refuses with an arrange outcome (never unknown).
    try:
        obj_ops.arrange_object(ctx, item_id=curve, action="send_to_back")
        assert ctx.command_manager.undo_depth == base_depth + 1
        ctx.command_manager.undo()
    except ValueError as exc:
        assert "No object with id" not in str(exc)
        if kind in ("construction_line", "construction_circle"):
            assert kind in str(exc) and "no layer" in str(exc), str(exc)
        assert ctx.command_manager.undo_depth == base_depth

    # list_object_properties reads cleanly and reports the item's kind.
    props = prop_ops.list_object_properties(ctx, item_id=curve)
    assert props["item_id"] == curve
    assert props["object_type"] in ("arc", "bezier", "construction_line", "construction_circle")

    # Unsupported writes refuse cleanly by kind, never 'No object with id', and push no undo step.
    for fn, kwargs in (
        (geom_ops.resize_object, {"item_id": curve, "width": 100.0, "height": 100.0, "radius": None}),
        (geom_ops.rotate_object, {"item_id": curve, "angle": 45.0, "relative": False}),
        (geom_ops.set_vertex, {"item_id": curve, "index": 0, "x": 10.0, "y": 10.0}),
        (geom_ops.add_vertex, {"item_id": curve, "index": 0, "x": 10.0, "y": 10.0}),
        (geom_ops.delete_vertex, {"item_id": curve, "index": 0}),
        (prop_ops.set_object_properties, {"item_ids": [curve], "properties": {"fill_color": "#ff0000"}}),
        (prop_ops.change_object_type, {"item_ids": [curve], "object_type": "GARDEN_BED"}),
        (prop_ops.set_object_height, {"item_id": curve, "height_cm": 100.0}),
    ):
        with pytest.raises(ValueError) as exc_info:
            fn(ctx, **kwargs)
        msg = str(exc_info.value)
        assert "No object with id" not in msg, (fn.__name__, kind, msg)
        assert "A other" not in msg and "other object" not in msg, (fn.__name__, kind, msg)
        if fn in (prop_ops.set_object_properties, prop_ops.change_object_type):
            assert kind in msg, (fn.__name__, kind, msg)
        if kind == "arc" and fn is prop_ops.change_object_type:
            assert "An arc" in msg, msg
        if kind in ("construction_line", "construction_circle") and fn in (
            geom_ops.set_vertex,
            geom_ops.add_vertex,
            geom_ops.delete_vertex,
        ):
            assert "resize_object" not in msg, (fn.__name__, kind, msg)
        assert ctx.command_manager.undo_depth == base_depth
