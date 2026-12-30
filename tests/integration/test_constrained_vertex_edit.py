"""#1319: constraint overlays must not steal presses from polygon vertex handles.

Constraint markers are top-level scene items at z=900/901 while vertex handles
are children of their polygon.  ``QGraphicsScene.itemAt`` therefore returns the
marker even where a vertex handle is drawn on top, and the select tool used to
arm box-select and clear the selection after >4 px -- which ended vertex edit
mode mid-drag.  These tests drive the real viewport with constrained polygons
and assert the handle receives the press, the document stays selected and in
edit mode, the constraint stays satisfied, and one undo step is recorded.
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
from open_garden_planner.ui.canvas.items import PolygonItem, RectangleItem
from open_garden_planner.ui.canvas.items.vertex_handles import VertexHandle
from open_garden_planner.ui.operations import constraints as constraint_ops
from open_garden_planner.ui.operations.context import OpContext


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


def _handle(item: Any, index: int) -> VertexHandle:
    return next(
        child for child in item.childItems()
        if isinstance(child, VertexHandle) and child.vertex_index == index
    )


def _constrained_pair(ctx: OpContext) -> PolygonItem:
    """A square whose corner 1 sits on a vertical edge of a rectangle.

    The POINT_ON_EDGE marker draws a dot at the constrained corner, at the
    exact scene position of the vertex handle, reproducing the #1319 overlap.
    The polygon is added last so it stacks above the reference, as the
    selected/edited polygon does in the user's plan.
    """
    reference = RectangleItem(0, 0, 300, 500, layer_id=ctx.scene.active_layer.id)
    reference.setPos(1300.0, 800.0)
    ctx.scene.addItem(reference)

    poly = PolygonItem(
        [QPointF(0, 0), QPointF(300, 0), QPointF(300, 300), QPointF(0, 300)],
        layer_id=ctx.scene.active_layer.id,
    )
    poly.setPos(1000.0, 1000.0)
    ctx.scene.addItem(poly)

    constraint_ops.add_constraint(
        ctx,
        constraint_type="POINT_ON_EDGE",
        a_item_id=str(poly.item_id),
        a_anchor_type="CORNER",
        a_anchor_index=1,
        b_item_id=str(reference.item_id),
        b_anchor_type="CORNER",
        b_anchor_index=0,
        c_item_id=str(reference.item_id),
        c_anchor_type="CORNER",
        c_anchor_index=2,
    )
    return poly


def _enter_vertex_mode(ctx: OpContext, item: Any) -> None:
    ctx.scene.clearSelection()
    item.setSelected(True)
    item.enter_vertex_edit_mode()
    ctx.view.centerOn(item)


def _drag_handle(
    ctx: OpContext,
    item: Any,
    index: int,
    target: QPointF,
    modifier: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
) -> None:
    handle = _handle(item, index)
    viewport = ctx.view.viewport()
    start = ctx.view.mapFromScene(handle.scenePos())
    end = ctx.view.mapFromScene(target)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, modifier, start)
    QTest.mouseMove(viewport, end)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, modifier, end)


@pytest.mark.parametrize(
    "modifier",
    [Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier],
    ids=["plain", "shift"],
)
def test_constrained_vertex_drag_survives_overlay_at_handle(
    ctx: OpContext, modifier: Qt.KeyboardModifier
) -> None:
    poly = _constrained_pair(ctx)
    # Precondition: itemAt sees the constraint overlay, not the polygon handle.
    top = ctx.scene.itemAt(QPointF(1300.0, 1000.0), ctx.view.transform())
    assert top is not None and top.zValue() >= 900, (
        "a constraint overlay must cover the constrained corner"
    )

    _enter_vertex_mode(ctx, poly)
    assert ctx.view.drag_handle_at(QPointF(1300.0, 1000.0)) is _handle(poly, 1)
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    start = QPointF(poly.mapToScene(poly._get_vertex_position(1)))
    target = QPointF(start.x(), start.y() + 60.0)

    _drag_handle(ctx, poly, 1, target, modifier)

    assert poly.isSelected(), "the polygon must stay selected through the drag"
    assert poly.is_vertex_edit_mode, "the drag must not exit vertex edit mode"
    reached = QPointF(poly.mapToScene(poly._get_vertex_position(1)))
    assert reached.y() == pytest.approx(start.y() + 60.0, abs=1.0), (
        "the constrained vertex follows the pointer along the edge"
    )
    assert reached.x() == pytest.approx(start.x(), abs=0.1), "still on the edge"
    assert ctx.command_manager.undo_depth == depth + 1, "one undo step"

    # Every constraint is still satisfied after the drag.
    graph = ctx.scene.constraint_graph
    constraint = next(iter(graph.constraints.values()))
    edge_a = QPointF(1300.0, 800.0)
    edge_b = QPointF(1300.0, 1300.0)
    t = (reached.y() - edge_a.y()) / (edge_b.y() - edge_a.y())
    nearest = edge_a + t * (edge_b - edge_a)
    assert math.hypot(reached.x() - nearest.x(), reached.y() - nearest.y()) < 0.1
    assert constraint.constraint_type.name == "POINT_ON_EDGE"

    poly.exit_vertex_edit_mode()
    ctx.command_manager.undo()
    after_undo, depth_after_undo = _plan(ctx), ctx.command_manager.undo_depth
    assert depth_after_undo == depth
    assert after_undo == before


def test_free_vertex_drag_near_overlay_still_moves(ctx: OpContext) -> None:
    """An unconstrained vertex has no marker over it but must keep working too."""
    poly = _constrained_pair(ctx)
    _enter_vertex_mode(ctx, poly)
    depth = ctx.command_manager.undo_depth
    start = QPointF(poly.mapToScene(poly._get_vertex_position(2)))
    target = QPointF(start.x() - 40.0, start.y() + 50.0)
    _drag_handle(ctx, poly, 2, target)
    reached = QPointF(poly.mapToScene(poly._get_vertex_position(2)))
    assert reached != start
    assert poly.isSelected() and poly.is_vertex_edit_mode
    assert ctx.command_manager.undo_depth == depth + 1
    poly.exit_vertex_edit_mode()


def test_double_click_constraint_line_edit_suppressed_during_vertex_edit(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While editing vertices, the constraint overlay cannot steal the double-click."""
    poly = _constrained_pair(ctx)
    cid = next(iter(ctx.scene.constraint_graph.constraints))
    called: list[Any] = []
    monkeypatch.setattr(
        ctx.view, "_edit_constraint_distance", lambda value: called.append(value)
    )
    monkeypatch.setattr(
        ctx.scene.dimension_line_manager, "get_constraint_at",
        lambda *_args, **_kwargs: cid,
    )
    _enter_vertex_mode(ctx, poly)
    viewport = ctx.view.viewport()
    point = ctx.view.mapFromScene(QPointF(1300.0, 1000.0))
    QTest.mouseDClick(
        viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point
    )
    assert called == []
    assert poly.is_vertex_edit_mode and poly.isSelected()

    # Outside vertex edit mode the overlay keeps its edit action.
    poly.exit_vertex_edit_mode()
    QTest.mouseDClick(
        viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point
    )
    assert called == [cid]
