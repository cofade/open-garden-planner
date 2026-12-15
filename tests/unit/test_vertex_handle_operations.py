"""The vertex and curve operations the handles run (#1257).

``set_vertex``, ``add_vertex``, ``delete_vertex`` and ``set_curve_geometry`` each make
ONE undo step (and redo it), refuse before changing anything, and share their bodies
with the vertex and curve handles (``ui/canvas/items/vertex_handles.py``).
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import ArcItem, PolygonItem, PolylineItem, RectangleItem
from open_garden_planner.ui.operations import constraints as constraint_ops
from open_garden_planner.ui.operations import geometry as ops
from open_garden_planner.ui.operations import selection as selection_ops
from open_garden_planner.ui.operations.context import OpContext

NAMES = ("set_vertex", "add_vertex", "delete_vertex", "set_curve_geometry")


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    return OpContext(
        SimpleNamespace(canvas_scene=scene, canvas_view=view, _project_manager=ProjectManager())
    )


def _plan(ctx: OpContext) -> str:
    data = ctx.project_manager.snapshot_dict(ctx.scene)
    data.pop("agent_meta", None)
    data.get("metadata", {}).pop("modified", None)
    data["objects"] = sorted(
        data.get("objects") or [], key=lambda o: json.dumps(o, default=str, sort_keys=True)
    )
    return json.dumps(data, default=str, sort_keys=True)


def _unchanged(ctx: OpContext, call: Any, code: str) -> OperationRefused:
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    with pytest.raises(OperationRefused) as refused:
        call()
    assert refused.value.code == code
    assert _plan(ctx) == before
    assert ctx.command_manager.undo_depth == depth
    assert not ctx.command_manager.can_redo
    return refused.value


def _one_undo_step(ctx: OpContext, call: Any) -> Any:
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    result = call()
    assert ctx.command_manager.undo_depth == depth + 1
    after = _plan(ctx)
    assert after != before
    ctx.command_manager.undo()
    assert _plan(ctx) == before
    ctx.command_manager.redo()
    assert _plan(ctx) == after
    return result


def _polygon(ctx: OpContext, *, rotation: float = 0.0) -> PolygonItem:
    item = PolygonItem(
        [QPointF(0, 0), QPointF(300, 0), QPointF(300, 300), QPointF(0, 300)],
        layer_id=ctx.scene.active_layer.id,
    )
    item.setPos(1000.0, 1000.0)
    if rotation:
        item.setRotation(rotation)
    ctx.scene.addItem(item)
    return item


def _polyline(ctx: OpContext) -> PolylineItem:
    item = PolylineItem(
        [QPointF(1000, 1000), QPointF(1200, 1000), QPointF(1400, 1100)],
        layer_id=ctx.scene.active_layer.id,
    )
    ctx.scene.addItem(item)
    return item


def _arc(ctx: OpContext) -> ArcItem:
    item = ArcItem(
        center=QPointF(500.0, 500.0), radius=100.0, start_deg=0.0, span_deg=90.0,
        through=QPointF(500.0 + 100.0 * 0.7071067811865476, 500.0 + 100.0 * 0.7071067811865476),
        layer_id=ctx.scene.active_layer.id,
    )
    ctx.scene.addItem(item)
    return item


@pytest.mark.parametrize("name", NAMES)
def test_each_is_a_token_gated_plan_write_in_the_geometry_domain(name: str) -> None:
    spec = OPERATIONS[name]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
        "geometry", "plan_write", "write_token", "one_step")


def test_set_vertex_is_one_undo_step_and_redo(ctx: OpContext) -> None:
    poly = _polygon(ctx)
    result = _one_undo_step(
        ctx,
        lambda: ops.set_vertex(
            ctx, item_id=str(poly.item_id), index=1, x=1300.0, y=900.0
        ),
    )
    assert result["action"] == "set_vertex"
    assert result["vertex_index"] == 1
    assert result["vertex_count"] == 4
    point = poly.mapToScene(poly._get_vertex_position(1))
    assert (point.x(), point.y()) == pytest.approx((1300.0, 900.0))


@pytest.mark.parametrize("rotation", [0.0, 30.0])
def test_set_vertex_understands_a_rotated_item_in_scene_coordinates(
    ctx: OpContext, rotation: float
) -> None:
    poly = _polygon(ctx, rotation=rotation)
    _one_undo_step(
        ctx,
        lambda: ops.set_vertex(
            ctx, item_id=str(poly.item_id), index=2, x=1400.0, y=1450.0
        ),
    )
    point = poly.mapToScene(poly._get_vertex_position(2))
    assert (point.x(), point.y()) == pytest.approx((1400.0, 1450.0), abs=1e-6)


@pytest.mark.parametrize("kind", ["polygon", "polyline"])
def test_add_vertex_is_one_undo_step_and_redo(ctx: OpContext, kind: str) -> None:
    item = _polygon(ctx) if kind == "polygon" else _polyline(ctx)
    before = item._get_vertex_count()
    result = _one_undo_step(
        ctx,
        lambda: ops.add_vertex(
            ctx, item_id=str(item.item_id), index=1, x=1100.0, y=1250.0
        ),
    )
    assert result["action"] == "add_vertex"
    assert result["vertex_index"] == 1
    assert result["vertex_count"] == before + 1
    assert item._get_vertex_count() == before + 1
    point = item.mapToScene(item._get_vertex_position(1))
    assert (point.x(), point.y()) == pytest.approx((1100.0, 1250.0))


@pytest.mark.parametrize("kind", ["polygon", "polyline"])
def test_delete_vertex_is_one_undo_step_and_redo(ctx: OpContext, kind: str) -> None:
    item = _polygon(ctx) if kind == "polygon" else _polyline(ctx)
    before = item._get_vertex_count()
    result = _one_undo_step(
        ctx,
        lambda: ops.delete_vertex(ctx, item_id=str(item.item_id), index=1),
    )
    assert result["action"] == "delete_vertex"
    assert result["vertex_index"] == 1
    assert result["vertex_count"] == before - 1
    assert item._get_vertex_count() == before - 1


def test_set_curve_geometry_is_one_undo_step_and_redo(ctx: OpContext) -> None:
    arc = _arc(ctx)
    result = _one_undo_step(
        ctx,
        lambda: ops.set_curve_geometry(
            ctx, item_id=str(arc.item_id),
            start=[600.0, 500.0], through=[500.0, 600.0], end=[400.0, 500.0],
        ),
    )
    assert result["action"] == "set_curve_geometry" and result["kind"] == "arc"
    start = arc.start_point()
    assert (start.x(), start.y()) == pytest.approx((600.0, 500.0))


def test_vertex_write_refusals_change_nothing(ctx: OpContext) -> None:
    poly = _polygon(ctx)
    _unchanged(
        ctx,
        lambda: ops.set_vertex(ctx, item_id=str(poly.item_id), index=99, x=1.0, y=1.0),
        "index_out_of_range",
    )
    point = poly.mapToScene(poly._get_vertex_position(0))
    _unchanged(
        ctx,
        lambda: ops.set_vertex(
            ctx, item_id=str(poly.item_id), index=0, x=point.x(), y=point.y()
        ),
        "unchanged",
    )
    _unchanged(
        ctx,
        lambda: ops.add_vertex(ctx, item_id=str(poly.item_id), index=99, x=1.0, y=1.0),
        "index_out_of_range",
    )
    _unchanged(
        ctx,
        lambda: ops.delete_vertex(ctx, item_id=str(poly.item_id), index=99),
        "index_out_of_range",
    )
    triangle = PolygonItem(
        [QPointF(0, 0), QPointF(100, 0), QPointF(50, 100)],
        layer_id=ctx.scene.active_layer.id,
    )
    triangle.setPos(2000.0, 2000.0)
    ctx.scene.addItem(triangle)
    _unchanged(
        ctx,
        lambda: ops.delete_vertex(ctx, item_id=str(triangle.item_id), index=0),
        "too_few_vertices",
    )
    rect = RectangleItem(0, 0, 100, 50, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(rect)
    _unchanged(
        ctx,
        lambda: ops.set_vertex(ctx, item_id=str(rect.item_id), index=0, x=10.0, y=10.0),
        "not_vertex_editable",
    )


def test_a_constrained_corner_refuses_an_infeasible_target(ctx: OpContext) -> None:
    poly = _polygon(ctx)
    other = RectangleItem(0, 0, 200, 100, layer_id=ctx.scene.active_layer.id)
    other.setPos(1600.0, 900.0)
    ctx.scene.addItem(other)
    corner = poly.mapToScene(poly._get_vertex_position(1))
    centre = other.mapToScene(other.rect().center())
    distance = ((corner.x() - centre.x()) ** 2 + (corner.y() - centre.y()) ** 2) ** 0.5
    constraint_ops.add_constraint(
        ctx, constraint_type="DISTANCE", a_item_id=str(poly.item_id),
        a_anchor_type="CORNER", a_anchor_index=1, b_item_id=str(other.item_id),
        value=distance,
    )
    ctx.command_manager.clear()
    # A target off the corner's circle is refused; the projected point is accepted.
    _unchanged(
        ctx,
        lambda: ops.set_vertex(
            ctx, item_id=str(poly.item_id), index=1, x=corner.x() + 60.0,
            y=corner.y() + 80.0,
        ),
        "vertex_not_feasible",
    )
    projected = ctx.scene.project_vertex_drag(poly, 1, QPointF(corner.x() + 60.0, corner.y() + 80.0))
    _one_undo_step(
        ctx,
        lambda: ops.set_vertex(
            ctx, item_id=str(poly.item_id), index=1, x=projected.x(), y=projected.y()
        ),
    )


def test_locked_layer_and_group_member_are_refused(ctx: OpContext) -> None:
    poly = _polygon(ctx)
    ctx.scene.active_layer.locked = True
    _unchanged(
        ctx,
        lambda: ops.set_vertex(ctx, item_id=str(poly.item_id), index=0, x=1000.0, y=1200.0),
        "locked_layer",
    )
    ctx.scene.active_layer.locked = False

    other = RectangleItem(0, 0, 100, 50, layer_id=ctx.scene.active_layer.id)
    other.setPos(1600.0, 1000.0)
    ctx.scene.addItem(other)
    selection_ops.group_items(ctx, [poly, other])
    ctx.command_manager.clear()
    _unchanged(
        ctx,
        lambda: ops.set_vertex(ctx, item_id=str(poly.item_id), index=0, x=1000.0, y=1200.0),
        "group_member",
    )
    _unchanged(
        ctx,
        lambda: ops.add_vertex(ctx, item_id=str(poly.item_id), index=1, x=1100.0, y=1100.0),
        "group_member",
    )
    _unchanged(
        ctx,
        lambda: ops.delete_vertex(ctx, item_id=str(poly.item_id), index=1),
        "group_member",
    )


def test_fixed_shape_is_refused_for_every_vertex_write(ctx: OpContext) -> None:
    poly = _polygon(ctx)
    constraint_ops.lock_object_position(ctx, item_id=str(poly.item_id))
    ctx.command_manager.clear()
    _unchanged(
        ctx,
        lambda: ops.set_vertex(ctx, item_id=str(poly.item_id), index=0, x=1000.0, y=1200.0),
        "fixed",
    )
    _unchanged(
        ctx,
        lambda: ops.add_vertex(ctx, item_id=str(poly.item_id), index=1, x=1100.0, y=1100.0),
        "fixed",
    )
    _unchanged(
        ctx,
        lambda: ops.delete_vertex(ctx, item_id=str(poly.item_id), index=1),
        "fixed",
    )


ARC_GEOMETRY = {
    "start": [600.0, 500.0],
    "through": [500.0 + 100.0 * 0.7071067811865476, 500.0 + 100.0 * 0.7071067811865476],
    "end": [500.0, 600.0],
}


def test_curve_refusals_change_nothing(ctx: OpContext) -> None:
    arc = _arc(ctx)
    _unchanged(
        ctx,
        lambda: ops.set_curve_geometry(ctx, item_id=str(arc.item_id), **ARC_GEOMETRY),
        "unchanged",
    )
    rect = RectangleItem(0, 0, 100, 50, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(rect)
    _unchanged(
        ctx,
        lambda: ops.set_curve_geometry(ctx, item_id=str(rect.item_id), **ARC_GEOMETRY),
        "not_a_curve",
    )
    ctx.scene.active_layer.locked = True
    _unchanged(
        ctx,
        lambda: ops.set_curve_geometry(ctx, item_id=str(arc.item_id), **ARC_GEOMETRY),
        "locked_layer",
    )
    ctx.scene.active_layer.locked = False
    constraint_ops.lock_object_position(ctx, item_id=str(arc.item_id))
    ctx.command_manager.clear()
    _unchanged(
        ctx,
        lambda: ops.set_curve_geometry(ctx, item_id=str(arc.item_id), **ARC_GEOMETRY),
        "constrained",
    )
