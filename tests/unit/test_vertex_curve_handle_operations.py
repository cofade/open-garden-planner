"""Operation tests for the vertex and curve handle edits (#1257).

``set_vertex``, ``add_vertex``, ``delete_vertex`` and ``set_curve_geometry`` are the
one implementation the GUI handles and the agent tools share. Each call is one undo
step, reversibly round-trips, and refuses a locked layer, a group member, a fixed
shape, an infeasible constrained corner and an unchanged request with nothing changed.
"""

from __future__ import annotations

import json
import math
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import (
    ArcItem,
    BezierItem,
    PolygonItem,
    RectangleItem,
)
from open_garden_planner.ui.operations import constraints as constraint_ops
from open_garden_planner.ui.operations import geometry as ops
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.selection import group_items

NAMES = ("set_vertex", "add_vertex", "delete_vertex", "set_curve_geometry")


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    return OpContext(
        SimpleNamespace(canvas_scene=scene, canvas_view=view,
                        _project_manager=ProjectManager())
    )


def _plan(ctx: OpContext) -> str:
    data = ctx.project_manager.snapshot_dict(ctx.scene)
    data.pop("agent_meta", None)
    data.get("metadata", {}).pop("modified", None)
    data["objects"] = sorted(
        data.get("objects") or [], key=lambda obj: json.dumps(obj, default=str, sort_keys=True)
    )
    return json.dumps(data, default=str, sort_keys=True)


def _unchanged(ctx: OpContext, call: Any, code: str) -> OperationRefused:
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    with pytest.raises(OperationRefused) as refused:
        call()
    assert refused.value.code == code
    assert isinstance(refused.value, ValueError) and str(refused.value)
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


def _square(ctx: OpContext, *, angle: float = 0.0) -> PolygonItem:
    poly = PolygonItem(
        [QPointF(0, 0), QPointF(300, 0), QPointF(300, 300), QPointF(0, 300)],
        layer_id=ctx.scene.active_layer.id,
    )
    poly.setPos(1000.0, 1000.0)
    if angle:
        poly.setRotation(angle)
    ctx.scene.addItem(poly)
    return poly


def _rect(ctx: OpContext, x: float, y: float, width: float, height: float) -> RectangleItem:
    item = RectangleItem(0, 0, width, height, layer_id=ctx.scene.active_layer.id)
    item.setPos(x, y)
    item.setTransformOriginPoint(item.rect().center())
    ctx.scene.addItem(item)
    return item


def _scene_point(item: Any, index: int) -> QPointF:
    return QPointF(item.mapToScene(item._get_vertex_position(index)))


@pytest.mark.parametrize("name", NAMES)
def test_each_handle_operation_is_a_token_gated_plan_write(name: str) -> None:
    spec = OPERATIONS[name]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
        "geometry", "plan_write", "write_token", "one_step"
    )


# --------------------------------------------------------------------------- set_vertex


def test_set_vertex_is_one_undo_step_and_round_trips(ctx: OpContext) -> None:
    poly = _square(ctx)
    result = _one_undo_step(
        ctx,
        lambda: ops.set_vertex(
            ctx, item_id=str(poly.item_id), index=1, x=1350.0, y=1120.0
        ),
    )
    assert result["action"] == "set_vertex"
    assert result["item_id"] == str(poly.item_id)
    assert result["vertex_index"] == 1
    assert result["vertex_x_cm"] == pytest.approx(1350.0)
    assert result["vertex_y_cm"] == pytest.approx(1120.0)
    assert _scene_point(poly, 1) == pytest.approx(QPointF(1350.0, 1120.0), abs=1e-6)


def test_set_vertex_moves_a_rotated_polygon_corner_in_scene_points(ctx: OpContext) -> None:
    poly = _square(ctx, angle=37.0)
    old_scene = _scene_point(poly, 0)
    result = _one_undo_step(
        ctx,
        lambda: ops.set_vertex(
            ctx, item_id=str(poly.item_id), index=0,
            x=old_scene.x() + 40.0, y=old_scene.y() - 25.0,
        ),
    )
    assert _scene_point(poly, 0) == pytest.approx(
        QPointF(result["vertex_x_cm"], result["vertex_y_cm"]), abs=1e-6
    )
    assert _scene_point(poly, 0) == pytest.approx(
        QPointF(old_scene.x() + 40.0, old_scene.y() - 25.0), abs=1e-6
    )


def test_set_vertex_refuses_the_same_point(ctx: OpContext) -> None:
    poly = _square(ctx)
    current = _scene_point(poly, 2)
    _unchanged(
        ctx,
        lambda: ops.set_vertex(
            ctx, item_id=str(poly.item_id), index=2, x=current.x(), y=current.y()
        ),
        "unchanged",
    )


def test_set_vertex_refuses_a_locked_layer(ctx: OpContext) -> None:
    poly = _square(ctx)
    ctx.scene.active_layer.locked = True
    _unchanged(
        ctx,
        lambda: ops.set_vertex(
            ctx, item_id=str(poly.item_id), index=0, x=900.0, y=900.0
        ),
        "locked_layer",
    )


def test_set_vertex_refuses_a_group_member(ctx: OpContext) -> None:
    poly = _square(ctx)
    group_items(ctx, [poly, _rect(ctx, 2000.0, 2000.0, 100.0, 100.0)])
    _unchanged(
        ctx,
        lambda: ops.set_vertex(
            ctx, item_id=str(poly.item_id), index=0, x=900.0, y=900.0
        ),
        "group_member",
    )


def test_set_vertex_refuses_a_fixed_shape(ctx: OpContext) -> None:
    poly = _square(ctx)
    constraint_ops.lock_object_position(ctx, item_id=str(poly.item_id))
    _unchanged(
        ctx,
        lambda: ops.set_vertex(
            ctx, item_id=str(poly.item_id), index=0, x=900.0, y=900.0
        ),
        "fixed",
    )


def test_set_vertex_refuses_an_infeasible_constrained_corner(ctx: OpContext) -> None:
    poly = _square(ctx)
    other = _rect(ctx, 1600.0, 900.0, 200.0, 100.0)
    corner = _scene_point(poly, 1)
    centre = other.mapToScene(other.rect().center())
    distance = math.hypot(corner.x() - centre.x(), corner.y() - centre.y())
    constraint_ops.add_constraint(
        ctx, constraint_type="DISTANCE", a_item_id=str(poly.item_id),
        a_anchor_type="CORNER", a_anchor_index=1, b_item_id=str(other.item_id),
        value=distance,
    )
    _unchanged(
        ctx,
        lambda: ops.set_vertex(
            ctx, item_id=str(poly.item_id), index=1,
            x=corner.x() + 70.0, y=corner.y() + 90.0,
        ),
        "vertex_not_feasible",
    )


# --------------------------------------------------------------- add / delete vertex


def test_add_vertex_is_one_undo_step_and_round_trips(ctx: OpContext) -> None:
    poly = _square(ctx)
    result = _one_undo_step(
        ctx,
        lambda: ops.add_vertex(
            ctx, item_id=str(poly.item_id), index=1, x=1150.0, y=1000.0
        ),
    )
    assert result["action"] == "add_vertex"
    assert result["vertex_count"] == 5
    assert _scene_point(poly, 1) == pytest.approx(QPointF(1150.0, 1000.0), abs=1e-6)
    assert _scene_point(poly, 2) == pytest.approx(QPointF(1300.0, 1000.0), abs=1e-6)


def test_add_vertex_refuses_out_of_range_and_locked_layer(ctx: OpContext) -> None:
    poly = _square(ctx)
    _unchanged(
        ctx,
        lambda: ops.add_vertex(
            ctx, item_id=str(poly.item_id), index=9, x=1150.0, y=1000.0
        ),
        "index_out_of_range",
    )
    _unchanged(
        ctx,
        lambda: ops.add_vertex(
            ctx, item_id=str(poly.item_id), index=1, x=float("nan"), y=1000.0
        ),
        "invalid_point",
    )
    ctx.scene.active_layer.locked = True
    _unchanged(
        ctx,
        lambda: ops.add_vertex(
            ctx, item_id=str(poly.item_id), index=1, x=1150.0, y=1000.0
        ),
        "locked_layer",
    )


def test_delete_vertex_is_one_undo_step_and_round_trips(ctx: OpContext) -> None:
    poly = _square(ctx)
    result = _one_undo_step(
        ctx,
        lambda: ops.delete_vertex(ctx, item_id=str(poly.item_id), index=1),
    )
    assert result["action"] == "delete_vertex"
    assert result["vertex_count"] == 3
    assert _scene_point(poly, 1) == pytest.approx(QPointF(1300.0, 1300.0), abs=1e-6)


def test_delete_vertex_refuses_too_few_vertices_and_group_member(ctx: OpContext) -> None:
    triangle = PolygonItem(
        [QPointF(0, 0), QPointF(200, 0), QPointF(100, 200)],
        layer_id=ctx.scene.active_layer.id,
    )
    ctx.scene.addItem(triangle)
    _unchanged(
        ctx,
        lambda: ops.delete_vertex(ctx, item_id=str(triangle.item_id), index=0),
        "too_few_vertices",
    )
    poly = _square(ctx)
    group_items(ctx, [poly, _rect(ctx, 2000.0, 2000.0, 100.0, 100.0)])
    _unchanged(
        ctx,
        lambda: ops.delete_vertex(ctx, item_id=str(poly.item_id), index=0),
        "group_member",
    )


# ------------------------------------------------------------------- set_curve_geometry


def test_set_curve_geometry_reshapes_an_arc_and_round_trips(ctx: OpContext) -> None:
    item_id = str(ops.create_arc(
        ctx, start_x=600.0, start_y=500.0, through_x=500.0, through_y=600.0,
        end_x=400.0, end_y=500.0,
    )["item_id"])
    ctx.command_manager.clear()
    result = _one_undo_step(
        ctx,
        lambda: ops.set_curve_geometry(
            ctx, item_id=item_id, start=[1000.0, 1000.0], through=[1100.0, 1100.0],
            end=[1200.0, 1000.0],
        ),
    )
    (arc,) = [i for i in ctx.scene.items() if isinstance(i, ArcItem)]
    assert result["kind"] == "arc"
    assert (arc.start_point().x(), arc.start_point().y()) == pytest.approx((1000.0, 1000.0))
    assert (arc.end_point().x(), arc.end_point().y()) == pytest.approx((1200.0, 1000.0))


def test_set_curve_geometry_reshapes_a_bezier_and_round_trips(ctx: OpContext) -> None:
    item_id = str(ops.create_bezier(
        ctx, anchors=[[100.0, 100.0], [300.0, 100.0]]
    )["item_id"])
    ctx.command_manager.clear()
    anchors = [[120.0, 140.0], [380.0, 160.0], [520.0, 120.0]]
    _one_undo_step(
        ctx,
        lambda: ops.set_curve_geometry(
            ctx, item_id=item_id, anchors=anchors, handles_in=anchors,
            handles_out=anchors,
        ),
    )
    (curve,) = [i for i in ctx.scene.items() if isinstance(i, BezierItem)]
    scene_anchors = [curve.mapToScene(p) for p in curve.anchors]
    assert [coord for p in scene_anchors for coord in (p.x(), p.y())] == pytest.approx(
        [120.0, 140.0, 380.0, 160.0, 520.0, 120.0]
    )


def test_set_curve_geometry_refuses_constrained_locked_grouped_and_unchanged(
    ctx: OpContext,
) -> None:
    arc_id = str(ops.create_arc(
        ctx, start_x=600.0, start_y=500.0, through_x=500.0, through_y=600.0,
        end_x=400.0, end_y=500.0,
    )["item_id"])
    (arc,) = [i for i in ctx.scene.items() if isinstance(i, ArcItem)]
    _unchanged(
        ctx,
        lambda: ops.set_curve_geometry(
            ctx, item_id=arc_id, start=[600.0, 500.0], through=[500.0, 600.0],
            end=[400.0, 500.0],
        ),
        "unchanged",
    )
    ctx.scene.active_layer.locked = True
    _unchanged(
        ctx,
        lambda: ops.set_curve_geometry(
            ctx, item_id=arc_id, start=[1000.0, 1000.0], through=[1100.0, 1100.0],
            end=[1200.0, 1000.0],
        ),
        "locked_layer",
    )
    ctx.scene.active_layer.locked = False
    group_items(ctx, [arc, _rect(ctx, 2000.0, 2000.0, 100.0, 100.0)])
    _unchanged(
        ctx,
        lambda: ops.set_curve_geometry(
            ctx, item_id=arc_id, start=[1000.0, 1000.0], through=[1100.0, 1100.0],
            end=[1200.0, 1000.0],
        ),
        "group_member",
    )


def test_set_curve_geometry_refuses_a_constrained_curve(ctx: OpContext) -> None:
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    first_id = str(ops.create_arc(
        ctx, start_x=600.0, start_y=500.0, through_x=500.0, through_y=600.0,
        end_x=400.0, end_y=500.0,
    )["item_id"])
    second_id = str(ops.create_arc(
        ctx, start_x=0.0, start_y=0.0, through_x=50.0, through_y=60.0,
        end_x=100.0, end_y=0.0,
    )["item_id"])
    first = next(i for i in ctx.scene.items() if isinstance(i, ArcItem)
                 and str(i.item_id) == first_id)
    second = next(i for i in ctx.scene.items() if isinstance(i, ArcItem)
                  and str(i.item_id) == second_id)
    ctx.scene.constraint_graph.add_constraint(
        AnchorRef(first.item_id, AnchorType.CENTER),
        AnchorRef(second.item_id, AnchorType.CENTER),
        250.0,
    )
    _unchanged(
        ctx,
        lambda: ops.set_curve_geometry(
            ctx, item_id=first_id, start=[1000.0, 1000.0], through=[1100.0, 1100.0],
            end=[1200.0, 1000.0],
        ),
        "constrained",
    )
