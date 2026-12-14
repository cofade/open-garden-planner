"""#1257: vertex and curve handles commit through the same operations as the tools.

Each handle kind -- a vertex drag, a midpoint click, Delete Vertex, a Bezier/Arc
control point and a constrained drag release -- is driven the way the user does it,
and compared with the matching operation call: the same plan, the same geometry and
the same undo depth (one step). Refusals of a locked layer, a group member, a fixed
shape and an infeasible constrained corner change nothing and show the translated
status text of the refusal code.
"""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtTest import QTest

from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import (
    ArcItem,
    BezierItem,
    PolygonItem,
    PolylineItem,
    RectangleItem,
)
from open_garden_planner.ui.canvas.items.vertex_handles import (
    MidpointHandle,
    VertexHandle,
    curve_handle_refusal_messages,
    run_vertex_operation,
    vertex_menu_refusal_messages,
)
from open_garden_planner.ui.operations import constraints as constraint_ops
from open_garden_planner.ui.operations import geometry as geometry_ops
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.selection import group_items


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    view.resize(1000, 800)
    view.show()
    qtbot.waitExposed(view)
    return OpContext(
        SimpleNamespace(canvas_scene=scene, canvas_view=view,
                        _project_manager=ProjectManager())
    )


def _plan(ctx: OpContext) -> Any:
    snap = ProjectManager().snapshot_dict(ctx.scene)
    return snap.get("objects"), snap.get("constraints")


def _same(gui: Any, tool: Any) -> None:
    if isinstance(gui, dict):
        assert set(gui) == set(tool), (gui, tool)
        for key in gui:
            _same(gui[key], tool[key])
    elif isinstance(gui, (list, tuple)):
        assert len(gui) == len(tool), (gui, tool)
        for left, right in zip(gui, tool, strict=True):
            _same(left, right)
    elif isinstance(gui, float):
        assert gui == pytest.approx(tool, abs=1e-6)
    else:
        assert gui == tool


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


def _vertex_scene(item: Any, index: int) -> QPointF:
    return QPointF(item.mapToScene(item._get_vertex_position(index)))


def _enter_vertex_mode(ctx: OpContext, item: Any) -> None:
    ctx.scene.clearSelection()
    item.setSelected(True)
    item.enter_vertex_edit_mode()
    ctx.view.centerOn(item)


def _drag_vertex(ctx: OpContext, item: Any, index: int, target: QPointF) -> None:
    _enter_vertex_mode(ctx, item)
    handle = next(
        child for child in item.childItems()
        if isinstance(child, VertexHandle) and child.vertex_index == index
    )
    viewport = ctx.view.viewport()
    start = ctx.view.mapFromScene(handle.scenePos())
    end = ctx.view.mapFromScene(target)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    QTest.mouseMove(viewport, end)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
    item.exit_vertex_edit_mode()


def _drag_curve_handle(
    ctx: OpContext, item: Any, kind: str, index: int, target: QPointF
) -> None:
    ctx.scene.clearSelection()
    item.setSelected(True)
    assert item.is_curve_edit_mode
    handle = next(
        child for child in item._control_handles
        if child.kind == kind and child.control_index == index
    )
    ctx.view.centerOn(handle.scenePos())
    viewport = ctx.view.viewport()
    start = ctx.view.mapFromScene(handle.scenePos())
    end = ctx.view.mapFromScene(target)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    QTest.mouseMove(viewport, end)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)


def _bezier_params(item: Any, state: Any) -> dict[str, Any]:
    def scene_points(local: Any) -> list[list[float]]:
        return [
            [point.x(), point.y()]
            for point in (item.mapToScene(QPointF(x, y)) for x, y in local)
        ]

    return {
        "anchors": scene_points(state[1]),
        "handles_in": scene_points(state[2]),
        "handles_out": scene_points(state[3]),
    }


# --------------------------------------------------------------------------- vertex move


def test_vertex_drag_matches_set_vertex_and_undo_depth(ctx: OpContext) -> None:
    poly = _square(ctx)
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    start = _vertex_scene(poly, 1)
    _drag_vertex(ctx, poly, 1, QPointF(start.x() + 60.0, start.y() + 40.0))
    assert ctx.command_manager.undo_depth == depth + 1
    gui = _plan(ctx)
    reached = _vertex_scene(poly, 1)
    assert reached != start
    ctx.command_manager.undo()
    _same(_plan(ctx), before)
    geometry_ops.set_vertex(
        ctx, item_id=str(poly.item_id), index=1, x=reached.x(), y=reached.y()
    )
    assert ctx.command_manager.undo_depth == depth + 1
    _same(_plan(ctx), gui)


def test_rotated_vertex_drag_matches_set_vertex_and_undo_depth(ctx: OpContext) -> None:
    poly = _square(ctx, angle=35.0)
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    start = _vertex_scene(poly, 2)
    _drag_vertex(ctx, poly, 2, QPointF(start.x() - 50.0, start.y() + 35.0))
    assert ctx.command_manager.undo_depth == depth + 1
    gui = _plan(ctx)
    reached = _vertex_scene(poly, 2)
    ctx.command_manager.undo()
    _same(_plan(ctx), before)
    geometry_ops.set_vertex(
        ctx, item_id=str(poly.item_id), index=2, x=reached.x(), y=reached.y()
    )
    assert ctx.command_manager.undo_depth == depth + 1
    _same(_plan(ctx), gui)


# --------------------------------------------------------------------------- vertex add


def test_midpoint_click_matches_add_vertex_and_undo_depth(ctx: OpContext) -> None:
    poly = _square(ctx)
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    _enter_vertex_mode(ctx, poly)
    handle = next(
        child for child in poly.childItems()
        if isinstance(child, MidpointHandle) and child.edge_index == 0
    )
    target = QPointF(handle.scenePos())
    QTest.mouseClick(
        ctx.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
        ctx.view.mapFromScene(target),
    )
    poly.exit_vertex_edit_mode()
    assert ctx.command_manager.undo_depth == depth + 1
    assert poly._get_vertex_count() == 5
    gui = _plan(ctx)
    ctx.command_manager.undo()
    _same(_plan(ctx), before)
    geometry_ops.add_vertex(
        ctx, item_id=str(poly.item_id), index=1, x=target.x(), y=target.y()
    )
    assert ctx.command_manager.undo_depth == depth + 1
    _same(_plan(ctx), gui)


def test_rotated_midpoint_click_matches_add_vertex_and_undo_depth(ctx: OpContext) -> None:
    poly = _square(ctx, angle=30.0)
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    _enter_vertex_mode(ctx, poly)
    handle = next(
        child for child in poly.childItems()
        if isinstance(child, MidpointHandle) and child.edge_index == 0
    )
    target = QPointF(handle.scenePos())
    QTest.mouseClick(
        ctx.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
        ctx.view.mapFromScene(target),
    )
    poly.exit_vertex_edit_mode()
    assert ctx.command_manager.undo_depth == depth + 1
    gui = _plan(ctx)
    ctx.command_manager.undo()
    _same(_plan(ctx), before)
    geometry_ops.add_vertex(
        ctx, item_id=str(poly.item_id), index=1, x=target.x(), y=target.y()
    )
    assert ctx.command_manager.undo_depth == depth + 1
    _same(_plan(ctx), gui)


# --------------------------------------------------------------------------- vertex delete


def test_handle_delete_matches_delete_vertex_and_undo_depth(ctx: OpContext) -> None:
    poly = _square(ctx)
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    run_vertex_operation(poly, "delete_vertex", index=1)
    assert ctx.command_manager.undo_depth == depth + 1
    assert poly._get_vertex_count() == 3
    gui = _plan(ctx)
    ctx.command_manager.undo()
    _same(_plan(ctx), before)
    geometry_ops.delete_vertex(ctx, item_id=str(poly.item_id), index=1)
    assert ctx.command_manager.undo_depth == depth + 1
    _same(_plan(ctx), gui)


# --------------------------------------------------------------------- curve control point


def test_bezier_control_point_drag_matches_set_curve_geometry(ctx: OpContext) -> None:
    item_id = str(geometry_ops.create_bezier(
        ctx, anchors=[[100.0, 100.0], [200.0, 200.0], [300.0, 100.0]],
        handles_in=[[100.0, 100.0], [150.0, 210.0], [300.0, 100.0]],
        handles_out=[[120.0, 100.0], [250.0, 190.0], [300.0, 100.0]],
    )["item_id"])
    ctx.command_manager.clear()
    (curve,) = [i for i in ctx.scene.items() if isinstance(i, BezierItem)]
    curve.setPos(120.0, 80.0)
    curve.setRotation(25.0)
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    ctx.scene.clearSelection()
    curve.setSelected(True)
    assert curve.is_curve_edit_mode
    handle = next(
        child for child in curve._control_handles
        if child.kind == "handle_out" and child.control_index == 1
    )
    target = handle.scenePos() + QPointF(45.0, 25.0)
    _drag_curve_handle(ctx, curve, "handle_out", 1, target)
    assert ctx.command_manager.undo_depth == depth + 1
    gui = _plan(ctx)
    params = _bezier_params(curve, curve._capture_geometry())
    ctx.command_manager.undo()
    _same(_plan(ctx), before)
    geometry_ops.set_curve_geometry(ctx, item_id=item_id, **params)
    assert ctx.command_manager.undo_depth == depth + 1
    _same(_plan(ctx), gui)


def test_arc_control_point_drag_matches_set_curve_geometry(ctx: OpContext) -> None:
    item_id = str(geometry_ops.create_arc(
        ctx, start_x=100.0, start_y=300.0, through_x=200.0, through_y=260.0,
        end_x=300.0, end_y=300.0,
    )["item_id"])
    ctx.command_manager.clear()
    (arc,) = [i for i in ctx.scene.items() if isinstance(i, ArcItem)]
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    ctx.scene.clearSelection()
    arc.setSelected(True)
    assert arc.is_curve_edit_mode
    handle = next(
        child for child in arc._control_handles if child.kind == "arc_through"
    )
    target = handle.scenePos() + QPointF(0.0, -35.0)
    _drag_curve_handle(ctx, arc, "arc_through", 0, target)
    assert ctx.command_manager.undo_depth == depth + 1
    gui = _plan(ctx)
    params = {
        "start": [arc.start_point().x(), arc.start_point().y()],
        "through": [arc.through_point().x(), arc.through_point().y()],
        "end": [arc.end_point().x(), arc.end_point().y()],
    }
    ctx.command_manager.undo()
    _same(_plan(ctx), before)
    geometry_ops.set_curve_geometry(ctx, item_id=item_id, **params)
    assert ctx.command_manager.undo_depth == depth + 1
    _same(_plan(ctx), gui)


@pytest.mark.parametrize(
    ("kind", "handle_kind", "handle_index"),
    [
        ("bezier_anchor", "anchor", 1),
        ("bezier_handle_in", "handle_in", 1),
        ("arc_start", "arc_start", 0),
        ("arc_end", "arc_end", 0),
    ],
)
def test_every_curve_control_point_kind_matches_set_curve_geometry(
    ctx: OpContext, kind: str, handle_kind: str, handle_index: int
) -> None:
    """The remaining curve control-point kinds: the same plan and undo depth as the tool."""
    if kind.startswith("arc_"):
        item_id = str(geometry_ops.create_arc(
            ctx, start_x=100.0, start_y=300.0, through_x=200.0, through_y=260.0,
            end_x=300.0, end_y=300.0,
        )["item_id"])
        ctx.command_manager.clear()
        (item,) = [i for i in ctx.scene.items() if isinstance(i, ArcItem)]
    else:
        item_id = str(geometry_ops.create_bezier(
            ctx, anchors=[[100.0, 100.0], [200.0, 200.0], [300.0, 100.0]],
            handles_in=[[100.0, 100.0], [150.0, 210.0], [300.0, 100.0]],
            handles_out=[[120.0, 100.0], [250.0, 190.0], [300.0, 100.0]],
        )["item_id"])
        ctx.command_manager.clear()
        (item,) = [i for i in ctx.scene.items() if isinstance(i, BezierItem)]
        item.setPos(60.0, -30.0)
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    ctx.scene.clearSelection()
    item.setSelected(True)
    assert item.is_curve_edit_mode
    handle = next(
        child for child in item._control_handles
        if child.kind == handle_kind and child.control_index == handle_index
    )
    target = handle.scenePos() + QPointF(35.0, 45.0)
    _drag_curve_handle(ctx, item, handle_kind, handle_index, target)
    assert ctx.command_manager.undo_depth == depth + 1
    gui = _plan(ctx)
    if isinstance(item, ArcItem):
        params = {
            "start": [item.start_point().x(), item.start_point().y()],
            "through": [item.through_point().x(), item.through_point().y()],
            "end": [item.end_point().x(), item.end_point().y()],
        }
    else:
        params = _bezier_params(item, item._capture_geometry())
    ctx.command_manager.undo()
    _same(_plan(ctx), before)
    geometry_ops.set_curve_geometry(ctx, item_id=item_id, **params)
    assert ctx.command_manager.undo_depth == depth + 1
    _same(_plan(ctx), gui)


def test_polyline_vertex_drag_matches_set_vertex_and_undo_depth(ctx: OpContext) -> None:
    polyline = PolylineItem(
        [QPointF(1000, 1000), QPointF(1200, 1000), QPointF(1400, 1100)],
        layer_id=ctx.scene.active_layer.id,
    )
    ctx.scene.addItem(polyline)
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    start = _vertex_scene(polyline, 1)
    _drag_vertex(ctx, polyline, 1, QPointF(start.x() + 80.0, start.y() + 60.0))
    assert ctx.command_manager.undo_depth == depth + 1
    gui = _plan(ctx)
    reached = _vertex_scene(polyline, 1)
    assert reached != start
    ctx.command_manager.undo()
    _same(_plan(ctx), before)
    geometry_ops.set_vertex(
        ctx, item_id=str(polyline.item_id), index=1, x=reached.x(), y=reached.y()
    )
    assert ctx.command_manager.undo_depth == depth + 1
    _same(_plan(ctx), gui)


# --------------------------------------------------------------- constrained vertex drag


def _constrained_corner(ctx: OpContext) -> PolygonItem:
    poly = _square(ctx)
    other = _rect(ctx, 1600.0, 900.0, 200.0, 100.0)
    corner = _vertex_scene(poly, 1)
    centre = other.mapToScene(other.rect().center())
    distance = math.hypot(corner.x() - centre.x(), corner.y() - centre.y())
    constraint_ops.add_constraint(
        ctx, constraint_type="DISTANCE", a_item_id=str(poly.item_id),
        a_anchor_type="CORNER", a_anchor_index=1, b_item_id=str(other.item_id),
        value=distance,
    )
    return poly


def test_constrained_vertex_drag_matches_set_vertex_and_undo_depth(ctx: OpContext) -> None:
    poly = _constrained_corner(ctx)
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    start = _vertex_scene(poly, 1)
    _drag_vertex(ctx, poly, 1, QPointF(start.x() + 60.0, start.y() + 80.0))
    assert ctx.command_manager.undo_depth == depth + 1
    gui = _plan(ctx)
    reached = _vertex_scene(poly, 1)
    assert reached != start, "the constrained corner moved along its allowed arc"
    ctx.command_manager.undo()
    _same(_plan(ctx), before)
    geometry_ops.set_vertex(
        ctx, item_id=str(poly.item_id), index=1, x=reached.x(), y=reached.y()
    )
    assert ctx.command_manager.undo_depth == depth + 1
    _same(_plan(ctx), gui)


# ------------------------------------------------------------------------------ refusals


def test_vertex_handle_refusals_change_nothing_and_show_translated_text(
    ctx: OpContext,
) -> None:
    said: list[str] = []
    ctx.view.status_message.connect(said.append)
    messages = vertex_menu_refusal_messages()

    poly = _square(ctx)
    ctx.scene.active_layer.locked = True
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    run_vertex_operation(poly, "delete_vertex", index=1)
    assert poly._get_vertex_count() == 4
    _same(_plan(ctx), before)
    assert ctx.command_manager.undo_depth == depth
    assert said[-1] == messages["locked_layer"]
    ctx.scene.active_layer.locked = False

    grouped = _square(ctx)
    group_items(ctx, [grouped, _rect(ctx, 2000.0, 2000.0, 100.0, 100.0)])
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    run_vertex_operation(grouped, "delete_vertex", index=1)
    _same(_plan(ctx), before)
    assert ctx.command_manager.undo_depth == depth
    assert said[-1] == messages["group_member"]

    constrained = _constrained_corner(ctx)
    old = QPointF(constrained._get_vertex_position(1))
    target = QPointF(old.x() + 80.0, old.y())
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    constrained._move_vertex_to(1, target)  # the live preview
    constrained._on_vertex_move_end(1, old, target)
    _same(_plan(ctx), before)
    assert ctx.command_manager.undo_depth == depth
    assert said[-1] == messages["vertex_not_feasible"]


def test_curve_handle_refusals_change_nothing_and_show_translated_text(
    ctx: OpContext,
) -> None:
    said: list[str] = []
    ctx.view.status_message.connect(said.append)
    messages = curve_handle_refusal_messages()

    item_id = str(geometry_ops.create_arc(
        ctx, start_x=100.0, start_y=300.0, through_x=200.0, through_y=260.0,
        end_x=300.0, end_y=300.0,
    )["item_id"])
    ctx.command_manager.clear()
    (arc,) = [i for i in ctx.scene.items() if isinstance(i, ArcItem)]
    old = arc._capture_geometry()
    new = ("arc", 100.0, 280.0, 100.0, 0.0, 90.0, 170.0, 280.0)

    ctx.scene.active_layer.locked = True
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    arc._begin_curve_edit()
    arc._restore_geometry(new)
    arc._end_curve_edit()
    assert arc._capture_geometry() == old
    _same(_plan(ctx), before)
    assert ctx.command_manager.undo_depth == depth
    assert said[-1] == messages["locked_layer"]
    ctx.scene.active_layer.locked = False

    group_items(ctx, [arc, _rect(ctx, 2000.0, 2000.0, 100.0, 100.0)])
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    arc._begin_curve_edit()
    arc._restore_geometry(new)
    arc._end_curve_edit()
    assert arc._capture_geometry() == old
    _same(_plan(ctx), before)
    assert ctx.command_manager.undo_depth == depth
    assert said[-1] == messages["group_member"]
    assert item_id == str(arc.item_id)
