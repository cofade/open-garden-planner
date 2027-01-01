"""#1317: rigid items rotate to satisfy several point-on-edge constraints.

The real shared constraint operation, the real viewport drag and the real
``CoincidentConstraintTool`` face a polygon greenhouse and a polygon house.
"""

from __future__ import annotations

import math
from typing import Any
from uuid import UUID

import pytest
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtTest import QTest

from open_garden_planner.core.commands import CreateItemCommand, MoveItemsCommand
from open_garden_planner.core.constraints import ConstraintType
from open_garden_planner.core.measure_snapper import AnchorType, get_anchor_points
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.roof_ridge import compute_roof_ridge_endpoints
from open_garden_planner.core.tools.constraint_tool import CoincidentConstraintTool
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.geometry_apply import apply_rotation
from open_garden_planner.ui.canvas.items import CircleItem, PolygonItem, RectangleItem
from open_garden_planner.ui.canvas.roof_ridge_link import build_linked_ridge
from open_garden_planner.ui.constraint_presentation import (
    constraint_residual,
    constraint_satisfied,
)
from open_garden_planner.ui.operations import constraints as ops
from open_garden_planner.ui.operations import objects as object_ops
from open_garden_planner.ui.operations.constraints import ConstraintConflict
from tests.constraint_tool_helpers import click

SLANT_DEGREES = math.degrees(math.atan2(200.0, 400.0))


def _make_pair(
    canvas: CanvasView, *, ridges: bool = True
) -> tuple[PolygonItem, PolygonItem, Any | None, Any | None]:
    scene = canvas.scene()
    layer_id = scene.active_layer.id
    greenhouse = PolygonItem(
        [QPointF(0.0, 0.0), QPointF(300.0, 0.0), QPointF(300.0, 200.0), QPointF(0.0, 200.0)],
        object_type=ObjectType.GREENHOUSE,
        layer_id=layer_id,
    )
    greenhouse.setPos(500.0, 400.0)
    scene.addItem(greenhouse)
    house = PolygonItem(
        [QPointF(0.0, 0.0), QPointF(400.0, 200.0), QPointF(400.0, 400.0), QPointF(0.0, 400.0)],
        object_type=ObjectType.HOUSE,
        layer_id=layer_id,
    )
    house.setPos(1300.0, 900.0)
    scene.addItem(house)
    if not ridges:
        return greenhouse, house, None, None
    greenhouse_ridge = build_linked_ridge(greenhouse, layer_id)
    house_ridge = build_linked_ridge(house, layer_id)
    for ridge in (greenhouse_ridge, house_ridge):
        if ridge is not None:
            scene.addItem(ridge)
    return greenhouse, house, greenhouse_ridge, house_ridge


def _add_poe(ctx: Any, greenhouse: PolygonItem, house: PolygonItem, corner: int) -> Any:
    return ops.add_constraint(
        ctx,
        constraint_type="POINT_ON_EDGE",
        a_item_id=str(greenhouse.item_id),
        a_anchor_type="CORNER",
        a_anchor_index=corner,
        b_item_id=str(house.item_id),
        b_anchor_type="CORNER",
        b_anchor_index=0,
        c_item_id=str(house.item_id),
        c_anchor_type="CORNER",
        c_anchor_index=1,
    )


def _all_satisfied(scene: Any) -> bool:
    return all(
        constraint_satisfied(scene, constraint)
        for constraint in scene.constraint_graph.constraints.values()
    )


def _max_residual(scene: Any) -> float:
    return max(
        (
            constraint_residual(scene, constraint)
            for constraint in scene.constraint_graph.constraints.values()
        ),
        default=0.0,
    )


def _corner_scene(item: Any, index: int) -> QPointF:
    for anchor in get_anchor_points(item):
        if anchor.anchor_type == AnchorType.CORNER and anchor.anchor_index == index:
            return QPointF(anchor.point)
    raise AssertionError(f"corner {index} not found")


def _polygon_points(item: PolygonItem) -> list[QPointF]:
    return [QPointF(point) for point in item.polygon()]


def _ridge_deviation(owner: PolygonItem, ridge: Any) -> float:
    local_a, local_b = compute_roof_ridge_endpoints(owner.polygon(), QPointF(0.0, 0.0))
    canonical_a = owner.mapToScene(local_a)
    canonical_b = owner.mapToScene(local_b)
    live_a = ridge.mapToScene(ridge.points[0])
    live_b = ridge.mapToScene(ridge.points[-1])
    return max(
        math.hypot(live_a.x() - canonical_a.x(), live_a.y() - canonical_a.y()),
        math.hypot(live_b.x() - canonical_b.x(), live_b.y() - canonical_b.y()),
    )


def test_two_point_on_edges_rotate_a_greenhouse_about_a_house(canvas: CanvasView) -> None:
    ctx = canvas.operation_context
    greenhouse, house, greenhouse_ridge, house_ridge = _make_pair(canvas)
    assert greenhouse_ridge is not None and house_ridge is not None
    scene = canvas.scene()
    greenhouse_points = _polygon_points(greenhouse)
    house_pose = (QPointF(house.pos()), house.rotation())
    house_ridge_points = [QPointF(point) for point in house_ridge.points]
    depth = canvas.command_manager.undo_depth

    # One corner on the house line needs translation only: no rotation.
    _add_poe(ctx, greenhouse, house, 0)
    assert greenhouse.rotation() == pytest.approx(0.0, abs=1e-9)
    assert greenhouse.pos() == pytest.approx(QPointF(460.0, 480.0))
    assert _polygon_points(greenhouse) == greenhouse_points
    assert _all_satisfied(scene)
    assert _ridge_deviation(greenhouse, greenhouse_ridge) <= 0.05
    assert (QPointF(house.pos()), house.rotation()) == house_pose
    assert [QPointF(point) for point in house_ridge.points] == house_ridge_points
    assert canvas.command_manager.undo_depth == depth + 1

    # The second corner unlocks rotation: the rigid polygon turns about its
    # canonical centre instead of deforming or jumping to the last constraint.
    _add_poe(ctx, greenhouse, house, 1)
    assert greenhouse.rotation() == pytest.approx(SLANT_DEGREES, abs=1e-6)
    assert _polygon_points(greenhouse) == greenhouse_points
    assert greenhouse.transformOriginPoint() == pytest.approx(
        greenhouse.boundingRect().center()
    )
    assert _all_satisfied(scene)
    assert _ridge_deviation(greenhouse, greenhouse_ridge) <= 0.05
    assert (QPointF(house.pos()), house.rotation()) == house_pose
    assert [QPointF(point) for point in house_ridge.points] == house_ridge_points
    assert canvas.command_manager.undo_depth == depth + 2
    rotated_pose = (QPointF(greenhouse.pos()), greenhouse.rotation())

    # Adding the already-satisfied PARALLEL must not move the solved pose.
    ops.add_constraint(
        ctx,
        constraint_type="PARALLEL",
        a_item_id=str(greenhouse.item_id),
        a_anchor_type="EDGE_TOP",
        a_anchor_index=0,
        b_item_id=str(house.item_id),
        b_anchor_type="EDGE_TOP",
        b_anchor_index=0,
    )
    assert (QPointF(greenhouse.pos()), greenhouse.rotation()) == rotated_pose
    assert _polygon_points(greenhouse) == greenhouse_points
    assert _all_satisfied(scene)
    assert canvas.command_manager.undo_depth == depth + 3

    # Every add is one atomic undo step; undo/redo keep the relation satisfied.
    canvas.command_manager.undo()
    assert (QPointF(greenhouse.pos()), greenhouse.rotation()) == rotated_pose
    assert _all_satisfied(scene)
    canvas.command_manager.undo()
    assert greenhouse.rotation() == pytest.approx(0.0, abs=1e-9)
    assert greenhouse.pos() == pytest.approx(QPointF(460.0, 480.0))
    assert _all_satisfied(scene)
    assert _ridge_deviation(greenhouse, greenhouse_ridge) <= 0.05
    canvas.command_manager.redo()
    assert greenhouse.rotation() == pytest.approx(SLANT_DEGREES, abs=1e-6)
    assert _polygon_points(greenhouse) == greenhouse_points
    assert _all_satisfied(scene)
    assert _ridge_deviation(greenhouse, greenhouse_ridge) <= 0.05


def test_parallel_first_then_two_point_on_edges_preserves_both_shapes(
    canvas: CanvasView,
) -> None:
    ctx = canvas.operation_context
    greenhouse, house, greenhouse_ridge, house_ridge = _make_pair(canvas)
    assert greenhouse_ridge is not None and house_ridge is not None
    scene = canvas.scene()
    greenhouse_points = _polygon_points(greenhouse)
    house_points = _polygon_points(house)
    initial_greenhouse = (QPointF(greenhouse.pos()), greenhouse.rotation())
    initial_house = (QPointF(house.pos()), house.rotation())
    initial_greenhouse_ridge = [QPointF(point) for point in greenhouse_ridge.points]
    initial_house_ridge = [QPointF(point) for point in house_ridge.points]
    depth = canvas.command_manager.undo_depth

    ops.add_constraint(
        ctx,
        constraint_type="PARALLEL",
        a_item_id=str(greenhouse.item_id),
        a_anchor_type="EDGE_TOP",
        a_anchor_index=0,
        b_item_id=str(house.item_id),
        b_anchor_type="EDGE_TOP",
        b_anchor_index=0,
    )
    assert _all_satisfied(scene)
    _add_poe(ctx, greenhouse, house, 0)
    _add_poe(ctx, greenhouse, house, 1)
    assert _all_satisfied(scene)
    assert _polygon_points(greenhouse) == greenhouse_points
    assert _polygon_points(house) == house_points
    assert _ridge_deviation(greenhouse, greenhouse_ridge) <= 0.05
    assert _ridge_deviation(house, house_ridge) <= 0.05
    assert canvas.command_manager.undo_depth == depth + 3

    for _ in range(3):
        canvas.command_manager.undo()
    assert not scene.constraint_graph.constraints
    assert (QPointF(greenhouse.pos()), greenhouse.rotation()) == initial_greenhouse
    assert (QPointF(house.pos()), house.rotation()) == initial_house
    assert [QPointF(point) for point in greenhouse_ridge.points] == initial_greenhouse_ridge
    assert [QPointF(point) for point in house_ridge.points] == initial_house_ridge


def test_dragging_the_rotated_greenhouse_keeps_both_edges_satisfied(
    canvas: CanvasView, qtbot: Any
) -> None:
    ctx = canvas.operation_context
    greenhouse, house, greenhouse_ridge, house_ridge = _make_pair(canvas)
    assert greenhouse_ridge is not None and house_ridge is not None
    scene = canvas.scene()
    _add_poe(ctx, greenhouse, house, 0)
    _add_poe(ctx, greenhouse, house, 1)
    assert _all_satisfied(scene)
    greenhouse_points = _polygon_points(greenhouse)
    house_pose = (QPointF(house.pos()), house.rotation())
    house_ridge_points = [QPointF(point) for point in house_ridge.points]
    pose_before = (QPointF(greenhouse.pos()), greenhouse.rotation())
    ridge_before = [QPointF(point) for point in greenhouse_ridge.points]
    depth = canvas.command_manager.undo_depth

    canvas.resize(1200, 900)
    canvas.show()
    qtbot.waitExposed(canvas)
    drag_local = QPointF(75.0, 170.0)  # away from the ridge along y = 100
    drag_scene = greenhouse.mapToScene(drag_local)
    canvas.centerOn(drag_scene)
    qtbot.wait(20)
    press = canvas.mapFromScene(drag_scene)
    QTest.mousePress(
        canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, press
    )
    qtbot.wait(10)
    assert greenhouse in scene.selectedItems()

    # A one-pixel drag must not flip which POE is satisfied: both hold, the
    # rigid pose stays rigid, and the pose changes only along the edge.
    one_pixel = press + QPoint(1, 0)
    QTest.mouseMove(canvas.viewport(), one_pixel)
    qtbot.wait(20)
    assert _all_satisfied(scene)
    assert _polygon_points(greenhouse) == greenhouse_points
    assert greenhouse.rotation() == pytest.approx(pose_before[1], abs=1e-6)
    pose_after_one_pixel = (QPointF(greenhouse.pos()), greenhouse.rotation())
    assert pose_after_one_pixel != pose_before
    assert _ridge_deviation(greenhouse, greenhouse_ridge) <= 0.05

    QTest.mouseRelease(
        canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, one_pixel
    )
    qtbot.wait(20)
    assert _all_satisfied(scene)
    assert (QPointF(greenhouse.pos()), greenhouse.rotation()) == pose_after_one_pixel
    assert canvas.command_manager.undo_depth == depth + 1
    assert (QPointF(house.pos()), house.rotation()) == house_pose
    assert [QPointF(point) for point in house_ridge.points] == house_ridge_points

    # One undo restores the pre-drag pose and ridge; redo restores the drag.
    canvas.command_manager.undo()
    assert (QPointF(greenhouse.pos()), greenhouse.rotation()) == pose_before
    assert [QPointF(point) for point in greenhouse_ridge.points] == ridge_before
    assert _all_satisfied(scene)
    canvas.command_manager.redo()
    assert (QPointF(greenhouse.pos()), greenhouse.rotation()) == pose_after_one_pixel
    assert _all_satisfied(scene)
    assert _ridge_deviation(greenhouse, greenhouse_ridge) <= 0.05

    # A longer drag along the same house edge also stays jointly satisfied.
    drag_scene = greenhouse.mapToScene(drag_local)
    canvas.centerOn(drag_scene)
    qtbot.wait(20)
    press = canvas.mapFromScene(drag_scene)
    target = press + QPoint(60, 30)
    QTest.mousePress(
        canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, press
    )
    qtbot.wait(10)
    QTest.mouseMove(canvas.viewport(), target)
    qtbot.wait(20)
    assert _all_satisfied(scene)
    assert _polygon_points(greenhouse) == greenhouse_points
    assert greenhouse.rotation() == pytest.approx(pose_before[1], abs=1e-6)
    QTest.mouseRelease(
        canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target
    )
    qtbot.wait(20)
    assert _all_satisfied(scene)
    assert _polygon_points(greenhouse) == greenhouse_points
    assert (QPointF(greenhouse.pos()), greenhouse.rotation()) != pose_after_one_pixel
    assert canvas.command_manager.undo_depth == depth + 2
    assert _ridge_deviation(greenhouse, greenhouse_ridge) <= 0.05
    assert (QPointF(house.pos()), house.rotation()) == house_pose
    assert [QPointF(point) for point in house_ridge.points] == house_ridge_points

    canvas.command_manager.undo()
    assert (QPointF(greenhouse.pos()), greenhouse.rotation()) == pose_after_one_pixel
    assert _all_satisfied(scene)


@pytest.mark.parametrize("rotation", [0.0, 25.0])
@pytest.mark.parametrize("kind", ["rectangle", "polygon"])
def test_the_poe_picker_prefers_the_edge_over_the_midpoint_anchor(
    canvas: CanvasView, kind: str, rotation: float
) -> None:
    scene = canvas.scene()
    if kind == "rectangle":
        target = RectangleItem(0.0, 0.0, 400.0, 200.0)
        target.setPos(1000.0, 700.0)
        target.setTransformOriginPoint(target.rect().center())
        target._apply_rotation(rotation)
    else:
        target = PolygonItem(
            [QPointF(0.0, 0.0), QPointF(400.0, 0.0), QPointF(400.0, 200.0), QPointF(0.0, 200.0)]
        )
        target.setPos(1000.0, 700.0)
        target._apply_rotation(rotation)
    scene.addItem(target)
    source = RectangleItem(0.0, 0.0, 100.0, 100.0)
    source.setPos(300.0, 300.0)
    scene.addItem(source)

    tool = CoincidentConstraintTool(canvas)
    tool.activate()
    try:
        source_anchor = next(
            anchor
            for anchor in get_anchor_points(source)
            if anchor.anchor_type is AnchorType.CENTER
        )
        click(tool, source_anchor.point)
        midpoint = target.mapToScene(QPointF(200.0, 0.0))
        tool.mouse_move(None, midpoint)
        assert tool._hovered_edge is not None
        click(tool, midpoint)
        constraints = list(scene.constraint_graph.constraints.values())
        assert len(constraints) == 1
        constraint = constraints[0]
        assert constraint.constraint_type is ConstraintType.POINT_ON_EDGE
        assert constraint.anchor_a.item_id == source.item_id
        assert constraint.anchor_a.anchor_type is AnchorType.CENTER
        assert constraint.anchor_b.item_id == target.item_id
        assert constraint.anchor_b.anchor_type is AnchorType.CORNER
        assert constraint.anchor_b.anchor_index == 0
        assert constraint.anchor_c is not None
        assert constraint.anchor_c.item_id == target.item_id
        assert constraint.anchor_c.anchor_type is AnchorType.CORNER
        assert constraint.anchor_c.anchor_index == 1
    finally:
        tool.cancel()


@pytest.mark.parametrize("rotation", [0.0, 25.0])
@pytest.mark.parametrize("kind", ["rectangle", "polygon"])
def test_the_poe_picker_keeps_a_true_corner_within_the_snap_radius(
    canvas: CanvasView, kind: str, rotation: float
) -> None:
    scene = canvas.scene()
    if kind == "rectangle":
        target = RectangleItem(0.0, 0.0, 400.0, 200.0)
        target.setPos(1000.0, 700.0)
        target.setTransformOriginPoint(target.rect().center())
        target._apply_rotation(rotation)
    else:
        target = PolygonItem(
            [QPointF(0.0, 0.0), QPointF(400.0, 0.0), QPointF(400.0, 200.0), QPointF(0.0, 200.0)]
        )
        target.setPos(1000.0, 700.0)
        target._apply_rotation(rotation)
    scene.addItem(target)
    source = RectangleItem(0.0, 0.0, 100.0, 100.0)
    source.setPos(300.0, 300.0)
    scene.addItem(source)

    tool = CoincidentConstraintTool(canvas)
    tool.activate()
    try:
        source_anchor = next(
            anchor
            for anchor in get_anchor_points(source)
            if anchor.anchor_type is AnchorType.CENTER
        )
        click(tool, source_anchor.point)
        click(tool, target.mapToScene(QPointF(5.0, 0.0)))
        constraints = list(scene.constraint_graph.constraints.values())
        assert len(constraints) == 1
        constraint = constraints[0]
        assert constraint.constraint_type is ConstraintType.COINCIDENT
        assert constraint.anchor_b.item_id == target.item_id
        assert constraint.anchor_b.anchor_type is AnchorType.CORNER
        assert constraint.anchor_b.anchor_index == 0
        assert constraint.anchor_c is None
    finally:
        tool.cancel()


def _plan_state(ctx: Any) -> tuple[Any, ...]:
    shapes = []
    for item in ctx.scene.items():
        if getattr(item, "item_id", None) is None:
            continue
        geometry: Any = None
        if hasattr(item, "polygon"):
            geometry = tuple((p.x(), p.y()) for p in item.polygon())
        elif hasattr(item, "rect"):
            rect = item.rect()
            geometry = (rect.x(), rect.y(), rect.width(), rect.height())
        elif hasattr(item, "points"):
            geometry = tuple((p.x(), p.y()) for p in item.points)
        shapes.append(
            (
                str(item.item_id),
                item.pos().x(),
                item.pos().y(),
                item.rotation(),
                geometry,
            )
        )
    graph = ctx.scene.constraint_graph
    constraints = sorted((str(cid), c.to_dict()) for cid, c in graph.constraints.items())
    manager = ctx.command_manager
    return (
        sorted(shapes),
        constraints,
        manager.undo_depth,
        len(manager._redo_stack),
    )


def _put_one_step_on_redo(ctx: Any) -> None:
    spare = RectangleItem(0.0, 0.0, 10.0, 10.0)
    spare.setPos(2200.0, 500.0)
    ctx.scene.addItem(spare)
    ctx.command_manager.execute(MoveItemsCommand([spare], QPointF(1.0, 0.0)))
    ctx.command_manager.undo()
    assert len(ctx.command_manager._redo_stack) == 1


@pytest.mark.parametrize("case", ["contradictory_orientation", "fixed_pair"])
def test_a_conflicting_constraint_is_refused_without_changing_plan_or_history(
    canvas: CanvasView, case: str
) -> None:
    ctx = canvas.operation_context
    greenhouse, house, _, _ = _make_pair(canvas, ridges=False)
    if case == "contradictory_orientation":
        _add_poe(ctx, greenhouse, house, 0)
        _add_poe(ctx, greenhouse, house, 1)
        poe_ids = set(canvas.scene().constraint_graph.constraints)
        _put_one_step_on_redo(ctx)
        before = _plan_state(ctx)
        with pytest.raises(ConstraintConflict) as caught:
            ops.add_constraint(
                ctx,
                constraint_type="PARALLEL",
                a_item_id=str(greenhouse.item_id),
                a_anchor_type="EDGE_RIGHT",
                a_anchor_index=1,
                b_item_id=str(house.item_id),
                b_anchor_type="EDGE_TOP",
                b_anchor_index=0,
            )
        named = set(caught.value.conflict_ids)
        # #1334: the refusal names one inclusion-minimal core, not every candidate.
        assert named and named < poe_ids
        assert _plan_state(ctx) == before
    else:
        ops.lock_object_position(ctx, item_id=str(greenhouse.item_id))
        ops.lock_object_position(ctx, item_id=str(house.item_id))
        _put_one_step_on_redo(ctx)
        before = _plan_state(ctx)
        with pytest.raises(OperationRefused) as caught:
            ops.add_constraint(
                ctx,
                constraint_type="PARALLEL",
                a_item_id=str(greenhouse.item_id),
                a_anchor_type="EDGE_TOP",
                a_anchor_index=0,
                b_item_id=str(house.item_id),
                b_anchor_type="EDGE_TOP",
                b_anchor_index=0,
            )
        assert caught.value.code == "rotation_blocked"
        assert _plan_state(ctx) == before


def _drag_item_by(
    canvas: CanvasView, qtbot: Any, item: Any, local_point: QPointF, offset: QPoint
) -> None:
    scene_point = item.mapToScene(local_point)
    canvas.resize(1200, 900)
    canvas.show()
    qtbot.waitExposed(canvas)
    canvas.centerOn(scene_point)
    qtbot.wait(20)
    press = canvas.mapFromScene(scene_point)
    QTest.mousePress(
        canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, press
    )
    qtbot.wait(10)
    assert item in canvas.scene().selectedItems()
    QTest.mouseMove(canvas.viewport(), press + offset)
    qtbot.wait(20)
    QTest.mouseRelease(
        canvas.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        press + offset,
    )
    qtbot.wait(20)


@pytest.mark.parametrize("link", ["coincident", "distance"])
@pytest.mark.parametrize("follower_is_a", [True, False])
def test_multi_select_drag_of_incidence_owner_and_follower_keeps_both_satisfied(
    canvas: CanvasView, qtbot: Any, link: str, follower_is_a: bool
) -> None:
    """#1328: the incidence pass snaps only the owner; a selected follower must
    be solved with it, in one undo step, instead of staying cursor-offset."""
    ctx = canvas.operation_context
    scene = canvas.scene()
    layer_id = scene.active_layer.id
    guide = RectangleItem(0.0, 0.0, 400.0, 200.0, layer_id=layer_id)
    guide.setPos(1000.0, 1000.0)
    scene.addItem(guide)
    ops.lock_object_position(ctx, item_id=str(guide.item_id))
    owner = RectangleItem(0.0, 0.0, 100.0, 100.0, layer_id=layer_id)
    owner.setPos(1200.0, 1200.0)
    scene.addItem(owner)
    # Owner corner 0 sits on the guide's bottom edge (corners 2 -> 3).
    ops.add_constraint(
        ctx,
        constraint_type="POINT_ON_EDGE",
        a_item_id=str(owner.item_id),
        a_anchor_type="CORNER",
        a_anchor_index=0,
        b_item_id=str(guide.item_id),
        b_anchor_type="CORNER",
        b_anchor_index=2,
        c_item_id=str(guide.item_id),
        c_anchor_type="CORNER",
        c_anchor_index=3,
    )
    if link == "coincident":
        follower = RectangleItem(0.0, 0.0, 60.0, 60.0, layer_id=layer_id)
        follower.setPos(1200.0, 1300.0)
        scene.addItem(follower)
        a_id, a_index, b_id, b_index = (
            (follower.item_id, 0, owner.item_id, 2)
            if follower_is_a
            else (owner.item_id, 2, follower.item_id, 0)
        )
        ops.add_constraint(
            ctx,
            constraint_type="COINCIDENT",
            a_item_id=str(a_id),
            a_anchor_type="CORNER",
            a_anchor_index=a_index,
            b_item_id=str(b_id),
            b_anchor_type="CORNER",
            b_anchor_index=b_index,
        )
    else:
        follower = RectangleItem(0.0, 0.0, 60.0, 60.0, layer_id=layer_id)
        follower.setPos(1200.0, 1500.0)
        scene.addItem(follower)
        a_id, a_index, b_id, b_index = (
            (follower.item_id, 0, owner.item_id, 2)
            if follower_is_a
            else (owner.item_id, 2, follower.item_id, 0)
        )
        ops.add_constraint(
            ctx,
            constraint_type="DISTANCE",
            a_item_id=str(a_id),
            a_anchor_type="CORNER",
            a_anchor_index=a_index,
            b_item_id=str(b_id),
            b_anchor_type="CORNER",
            b_anchor_index=b_index,
            value=200.0,
        )
    assert _all_satisfied(scene)
    owner_before = QPointF(owner.pos())
    follower_before = QPointF(follower.pos())
    depth = canvas.command_manager.undo_depth

    owner.setSelected(True)
    follower.setSelected(True)
    _drag_item_by(canvas, qtbot, follower, QPointF(30.0, 30.0), QPoint(60, -80))

    assert _all_satisfied(scene)
    assert owner.pos().x() - owner_before.x() > 5.0
    assert abs(owner.pos().y() - owner_before.y()) < 1.5
    assert abs(
        (follower.pos().y() - owner.pos().y())
        - (follower_before.y() - owner_before.y())
    ) < 1.5
    assert canvas.command_manager.undo_depth == depth + 1
    owner_after = QPointF(owner.pos())
    follower_after = QPointF(follower.pos())

    canvas.command_manager.undo()
    assert _all_satisfied(scene)
    assert QPointF(owner.pos()) == owner_before
    assert QPointF(follower.pos()) == follower_before

    canvas.command_manager.redo()
    assert _all_satisfied(scene)
    assert QPointF(owner.pos()) == owner_after
    assert QPointF(follower.pos()) == follower_after


def test_dragging_the_edge_owner_moves_it_and_keeps_the_incidence(
    canvas: CanvasView, qtbot: Any
) -> None:
    """#1317 senior review SR-001: the house (anchor_b) must stay draggable."""
    ctx = canvas.operation_context
    greenhouse, house, _, _ = _make_pair(canvas, ridges=False)
    scene = canvas.scene()
    _add_poe(ctx, greenhouse, house, 0)
    assert _all_satisfied(scene)
    house_before = QPointF(house.pos())
    greenhouse_before = QPointF(greenhouse.pos())
    depth = canvas.command_manager.undo_depth

    _drag_item_by(canvas, qtbot, house, QPointF(100.0, 350.0), QPoint(40, 0))

    assert _all_satisfied(scene)
    assert house.pos().x() - house_before.x() > 5.0
    assert greenhouse.pos().x() - greenhouse_before.x() > 5.0
    assert canvas.command_manager.undo_depth == depth + 1
    canvas.command_manager.undo()
    assert QPointF(house.pos()) == house_before
    assert QPointF(greenhouse.pos()) == greenhouse_before
    assert _all_satisfied(scene)


def test_dragging_a_distance_linked_neighbour_moves_the_component(
    canvas: CanvasView, qtbot: Any
) -> None:
    """#1317 senior review SR-001: a third connected item is not snapped back."""
    ctx = canvas.operation_context
    greenhouse, house, _, _ = _make_pair(canvas, ridges=False)
    scene = canvas.scene()
    _add_poe(ctx, greenhouse, house, 0)
    neighbour = RectangleItem(
        0.0, 0.0, 100.0, 100.0, layer_id=scene.active_layer.id
    )
    neighbour.setPos(300.0, 1500.0)
    scene.addItem(neighbour)
    house_corner = house.mapToScene(QPointF(400.0, 400.0))
    neighbour_corner = neighbour.mapToScene(QPointF(0.0, 0.0))
    distance = math.hypot(
        house_corner.x() - neighbour_corner.x(),
        house_corner.y() - neighbour_corner.y(),
    )
    ops.add_constraint(
        ctx,
        constraint_type="DISTANCE",
        a_item_id=str(house.item_id),
        a_anchor_type="CORNER",
        a_anchor_index=2,
        b_item_id=str(neighbour.item_id),
        b_anchor_type="CORNER",
        b_anchor_index=0,
        value=distance,
    )
    assert _all_satisfied(scene)
    house_before = QPointF(house.pos())
    greenhouse_before = QPointF(greenhouse.pos())
    neighbour_before = QPointF(neighbour.pos())
    depth = canvas.command_manager.undo_depth

    _drag_item_by(canvas, qtbot, neighbour, QPointF(50.0, 50.0), QPoint(40, 0))

    assert _all_satisfied(scene)
    assert neighbour.pos().x() - neighbour_before.x() > 5.0
    assert house.pos().x() - house_before.x() > 5.0
    assert greenhouse.pos().x() - greenhouse_before.x() > 5.0
    assert canvas.command_manager.undo_depth == depth + 1
    canvas.command_manager.undo()
    assert QPointF(neighbour.pos()) == neighbour_before
    assert QPointF(house.pos()) == house_before
    assert QPointF(greenhouse.pos()) == greenhouse_before
    assert _all_satisfied(scene)


@pytest.mark.parametrize("link", ["coincident", "coincident_reverse", "distance"])
def test_dragging_anchor_a_with_a_free_downstream_follower_matches_move_object(
    canvas: CanvasView, qtbot: Any, link: str
) -> None:
    """#1317 senior review SR-001: a free follower must not pin the dragged owner."""
    ctx = canvas.operation_context
    greenhouse, house, _, _ = _make_pair(canvas, ridges=False)
    scene = canvas.scene()
    _add_poe(ctx, greenhouse, house, 0)
    assert _all_satisfied(scene)
    corner_1 = greenhouse.mapToScene(QPointF(300.0, 0.0))
    shed = RectangleItem(0.0, 0.0, 100.0, 100.0, layer_id=scene.active_layer.id)
    if link == "distance":
        shed.setPos(corner_1.x() + 100.0, corner_1.y())
        scene.addItem(shed)
        ops.add_constraint(
            ctx,
            constraint_type="DISTANCE",
            a_item_id=str(shed.item_id),
            a_anchor_type="CORNER",
            a_anchor_index=0,
            b_item_id=str(greenhouse.item_id),
            b_anchor_type="CORNER",
            b_anchor_index=1,
            value=100.0,
        )
    else:
        shed.setPos(corner_1.x(), corner_1.y())
        scene.addItem(shed)
        if link == "coincident":
            a_id, a_index, b_id, b_index = (
                greenhouse.item_id,
                1,
                shed.item_id,
                0,
            )
        else:
            a_id, a_index, b_id, b_index = (
                shed.item_id,
                0,
                greenhouse.item_id,
                1,
            )
        ops.add_constraint(
            ctx,
            constraint_type="COINCIDENT",
            a_item_id=str(a_id),
            a_anchor_type="CORNER",
            a_anchor_index=a_index,
            b_item_id=str(b_id),
            b_anchor_type="CORNER",
            b_anchor_index=b_index,
        )
    assert _all_satisfied(scene)
    greenhouse_before = QPointF(greenhouse.pos())
    house_before = QPointF(house.pos())
    shed_before = QPointF(shed.pos())
    depth = canvas.command_manager.undo_depth

    _drag_item_by(canvas, qtbot, greenhouse, QPointF(100.0, 100.0), QPoint(60, 0))

    assert max(
        constraint_residual(scene, constraint)
        for constraint in scene.constraint_graph.constraints.values()
    ) <= 1.0
    gui_greenhouse = QPointF(greenhouse.pos())
    gui_shed = QPointF(shed.pos())
    assert gui_greenhouse.x() - greenhouse_before.x() > 5.0
    assert QPointF(house.pos()) == house_before
    assert (gui_shed - shed_before).manhattanLength() > 1.0
    assert canvas.command_manager.undo_depth == depth + 1

    canvas.command_manager.undo()
    assert QPointF(greenhouse.pos()) == greenhouse_before
    assert QPointF(shed.pos()) == shed_before
    assert QPointF(house.pos()) == house_before
    assert _all_satisfied(scene)

    delta = gui_greenhouse - greenhouse_before
    object_ops.move_object(
        ctx, item_id=str(greenhouse.item_id), dx=delta.x(), dy=delta.y()
    )
    assert QPointF(greenhouse.pos()).x() == pytest.approx(gui_greenhouse.x(), abs=1.0)
    assert QPointF(greenhouse.pos()).y() == pytest.approx(gui_greenhouse.y(), abs=1.0)
    assert QPointF(shed.pos()).x() == pytest.approx(gui_shed.x(), abs=1.5)
    assert QPointF(shed.pos()).y() == pytest.approx(gui_shed.y(), abs=1.5)
    assert _all_satisfied(scene)


def _polygon_with_free_coincident(
    canvas: CanvasView,
) -> tuple[PolygonItem, RectangleItem]:
    ctx = canvas.operation_context
    scene = canvas.scene()
    layer_id = scene.active_layer.id
    polygon = PolygonItem(
        [
            QPointF(0.0, 0.0),
            QPointF(100.0, 0.0),
            QPointF(100.0, 100.0),
            QPointF(0.0, 100.0),
        ],
        object_type=ObjectType.GARDEN_BED,
        layer_id=layer_id,
    )
    polygon.setPos(2000.0, 2000.0)
    scene.addItem(polygon)
    free_box = RectangleItem(0.0, 0.0, 50.0, 50.0, layer_id=layer_id)
    free_box.setPos(2000.0, 2000.0)
    scene.addItem(free_box)
    ops.add_constraint(
        ctx,
        constraint_type="COINCIDENT",
        a_item_id=str(free_box.item_id),
        a_anchor_type="CORNER",
        a_anchor_index=0,
        b_item_id=str(polygon.item_id),
        b_anchor_type="CORNER",
        b_anchor_index=0,
    )
    assert _all_satisfied(scene)
    return polygon, free_box


def test_first_edge_length_on_polygon_with_a_free_partner_is_feasible(
    canvas: CanvasView,
) -> None:
    """#1317 senior review SR-003/SR-010: the add solves the whole component."""
    ctx = canvas.operation_context
    polygon, free_box = _polygon_with_free_coincident(canvas)
    scene = canvas.scene()
    before_points = _polygon_points(polygon)
    before_polygon_pos = QPointF(polygon.pos())
    before_box_pos = QPointF(free_box.pos())

    result = ops.add_constraint(
        ctx,
        constraint_type="EDGE_LENGTH",
        a_item_id=str(polygon.item_id),
        a_anchor_type="EDGE_TOP",
        a_anchor_index=0,
        value=200.0,
    )

    assert result["constraint_id"]
    assert _all_satisfied(scene)
    assert str(free_box.item_id) in result["moved_item_ids"]
    points = _polygon_points(polygon)
    edge_length = math.hypot(
        points[1].x() - points[0].x(), points[1].y() - points[0].y()
    )
    assert edge_length == pytest.approx(200.0, abs=1e-2)
    after_polygon_pos = QPointF(polygon.pos())
    after_box_pos = QPointF(free_box.pos())
    assert (after_box_pos - before_box_pos).manhattanLength() > 1.0
    after_points = _polygon_points(polygon)

    canvas.command_manager.undo()
    assert _all_satisfied(scene)
    assert _polygon_points(polygon) == before_points
    assert QPointF(polygon.pos()) == before_polygon_pos
    assert QPointF(free_box.pos()) == before_box_pos

    canvas.command_manager.redo()
    assert _all_satisfied(scene)
    assert _polygon_points(polygon) == after_points
    assert QPointF(polygon.pos()) == after_polygon_pos
    assert QPointF(free_box.pos()) == after_box_pos


def test_first_edge_length_keeps_anchor_c_point_on_edge_satisfied(
    canvas: CanvasView,
) -> None:
    """#1317 senior review SR-010: anchor_c/item-level constraints run the solver."""
    ctx = canvas.operation_context
    scene = canvas.scene()
    layer_id = scene.active_layer.id
    polygon = PolygonItem(
        [
            QPointF(0.0, 0.0),
            QPointF(100.0, 0.0),
            QPointF(100.0, 100.0),
            QPointF(0.0, 100.0),
        ],
        object_type=ObjectType.GARDEN_BED,
        layer_id=layer_id,
    )
    polygon.setPos(2000.0, 2000.0)
    scene.addItem(polygon)
    box = RectangleItem(0.0, 0.0, 50.0, 50.0, layer_id=layer_id)
    # Corner 0 sits on polygon edge 3->0 (the left edge), which references the
    # vertex EDGE_LENGTH will move.
    box.setPos(2000.0, 2050.0)
    scene.addItem(box)
    poe = ops.add_constraint(
        ctx,
        constraint_type="POINT_ON_EDGE",
        a_item_id=str(box.item_id),
        a_anchor_type="CORNER",
        a_anchor_index=0,
        b_item_id=str(polygon.item_id),
        b_anchor_type="CORNER",
        b_anchor_index=3,
        c_item_id=str(polygon.item_id),
        c_anchor_type="CORNER",
        c_anchor_index=0,
    )
    assert _all_satisfied(scene)
    before_points = _polygon_points(polygon)
    before_polygon_pos = QPointF(polygon.pos())
    before_box_pos = QPointF(box.pos())

    result = ops.add_constraint(
        ctx,
        constraint_type="EDGE_LENGTH",
        a_item_id=str(polygon.item_id),
        a_anchor_type="EDGE_TOP",
        a_anchor_index=0,
        value=200.0,
    )

    assert result["constraint_id"]
    assert _all_satisfied(scene)
    poe_constraint = scene.constraint_graph.constraints[UUID(poe["constraint_id"])]
    assert constraint_residual(scene, poe_constraint) <= 1.0
    points = _polygon_points(polygon)
    edge_length = math.hypot(
        points[1].x() - points[0].x(), points[1].y() - points[0].y()
    )
    assert edge_length == pytest.approx(200.0, abs=1e-2)
    assert result["moved_item_ids"]
    after_points = _polygon_points(polygon)
    after_polygon_pos = QPointF(polygon.pos())
    after_box_pos = QPointF(box.pos())

    canvas.command_manager.undo()
    assert _all_satisfied(scene)
    assert _polygon_points(polygon) == before_points
    assert QPointF(polygon.pos()) == before_polygon_pos
    assert QPointF(box.pos()) == before_box_pos

    canvas.command_manager.redo()
    assert _all_satisfied(scene)
    assert _polygon_points(polygon) == after_points
    assert QPointF(polygon.pos()) == after_polygon_pos
    assert QPointF(box.pos()) == after_box_pos


@pytest.mark.parametrize("rotated", [False, True])
def test_equal_resize_on_coincident_rect_stays_satisfied_through_undo_redo(
    canvas: CanvasView, rotated: bool
) -> None:
    """#1317 senior review SR-011: EQUAL resize runs before solver moves/rotations."""
    ctx = canvas.operation_context
    scene = canvas.scene()
    layer_id = scene.active_layer.id
    source = RectangleItem(0.0, 0.0, 200.0, 100.0, layer_id=layer_id)
    source.setPos(100.0, 100.0)
    scene.addItem(source)
    anchor_box = RectangleItem(0.0, 0.0, 100.0, 100.0, layer_id=layer_id)
    anchor_box.setPos(500.0, 100.0)
    scene.addItem(anchor_box)
    partner = RectangleItem(0.0, 0.0, 100.0, 100.0, layer_id=layer_id)
    partner.setPos(500.0, 300.0)
    scene.addItem(partner)
    if rotated:
        apply_rotation(partner, 30.0)
    ops.lock_object_position(ctx, item_id=str(source.item_id))
    ops.lock_object_position(ctx, item_id=str(anchor_box.item_id))
    ops.add_constraint(
        ctx,
        constraint_type="COINCIDENT",
        a_item_id=str(partner.item_id),
        a_anchor_type="CORNER",
        a_anchor_index=0,
        b_item_id=str(anchor_box.item_id),
        b_anchor_type="CORNER",
        b_anchor_index=1,
    )
    assert _all_satisfied(scene)
    before_pos = QPointF(partner.pos())
    before_rect = partner.rect()

    result = ops.add_constraint(
        ctx,
        constraint_type="EQUAL",
        a_item_id=str(source.item_id),
        a_anchor_type="EDGE_TOP",
        a_anchor_index=0,
        b_item_id=str(partner.item_id),
        b_anchor_type="EDGE_TOP",
        b_anchor_index=0,
    )

    assert result["constraint_id"]
    assert _all_satisfied(scene)
    assert _max_residual(scene) <= 0.1
    assert partner.rect().width() == pytest.approx(200.0, abs=1e-2)
    assert partner.rotation() == pytest.approx(30.0 if rotated else 0.0, abs=1e-9)
    after_pos = QPointF(partner.pos())
    after_rect = partner.rect()

    canvas.command_manager.undo()
    assert _all_satisfied(scene)
    assert _max_residual(scene) <= 0.1
    assert QPointF(partner.pos()) == before_pos
    assert partner.rect() == before_rect

    canvas.command_manager.redo()
    assert _all_satisfied(scene)
    assert _max_residual(scene) <= 0.1
    assert QPointF(partner.pos()) == after_pos
    assert partner.rect() == after_rect


def _bed_centred_offset(bed: Any, plant: Any) -> QPointF:
    """Plant centre offset from the bed's scene centre, in the bed's local frame."""
    centre = bed.mapToScene(bed.rect().center())
    plant_centre = plant.mapToScene(plant.rect().center())
    delta = plant_centre - centre
    angle = math.radians(-bed.rotation())
    return QPointF(
        delta.x() * math.cos(angle) - delta.y() * math.sin(angle),
        delta.x() * math.sin(angle) + delta.y() * math.cos(angle),
    )


@pytest.mark.parametrize(
    (
        "scenario",
        "bed_width",
        "bed_height",
        "rotation_deg",
        "source_width",
        "expected_width",
    ),
    [
        ("expand_unrotated", 100.0, 100.0, 0.0, 200.0, 200.0),
        ("shrink_right_pinned", 200.0, 100.0, 0.0, 100.0, 100.0),
        ("expand_rotated_90", 100.0, 100.0, 90.0, 300.0, 300.0),
        ("move_rotate_rotated_90", 100.0, 100.0, 90.0, 200.0, 200.0),
    ],
)
def test_equal_resize_on_plant_bed_keeps_plant_centred_position(
    canvas: CanvasView,
    scenario: str,
    bed_width: float,
    bed_height: float,
    rotation_deg: float,
    source_width: float,
    expected_width: float,
) -> None:
    """#1317 senior review SR-011: resize keeps the scene centre, children follow translation/rotation."""
    ctx = canvas.operation_context
    scene = canvas.scene()
    layer_id = scene.active_layer.id
    source = RectangleItem(0.0, 0.0, source_width, 100.0, layer_id=layer_id)
    source.setPos(100.0, 100.0)
    scene.addItem(source)
    bed = RectangleItem(
        0.0,
        0.0,
        bed_width,
        bed_height,
        object_type=ObjectType.RAISED_BED,
        layer_id=layer_id,
    )
    bed.setPos(1000.0, 300.0)
    canvas.command_manager.execute(CreateItemCommand(scene, bed, "bed"))
    if rotation_deg:
        apply_rotation(bed, rotation_deg)
    bed_centre = bed.mapToScene(bed.rect().center())
    plant = CircleItem(
        bed_centre.x() + 5.0,
        bed_centre.y() + 5.0,
        10.0,
        object_type=ObjectType.PERENNIAL,
        layer_id=layer_id,
    )
    canvas.command_manager.execute(CreateItemCommand(scene, plant, "plant"))
    assert plant.parent_bed_id == bed.item_id

    pin_corner = 1 if scenario == "shrink_right_pinned" else 0
    anchor_box = RectangleItem(0.0, 0.0, 100.0, 100.0, layer_id=layer_id)
    anchor_box.setPos(_corner_scene(bed, pin_corner))
    scene.addItem(anchor_box)
    ops.lock_object_position(ctx, item_id=str(source.item_id))
    ops.lock_object_position(ctx, item_id=str(anchor_box.item_id))
    ops.add_constraint(
        ctx,
        constraint_type="COINCIDENT",
        a_item_id=str(bed.item_id),
        a_anchor_type="CORNER",
        a_anchor_index=pin_corner,
        b_item_id=str(anchor_box.item_id),
        b_anchor_type="CORNER",
        b_anchor_index=0,
    )
    if scenario == "move_rotate_rotated_90":
        second_post = RectangleItem(0.0, 0.0, 20.0, 20.0, layer_id=layer_id)
        bed_corner_1 = _corner_scene(bed, 1)
        second_post.setPos(bed_corner_1 + QPointF(200.0, 0.0))
        scene.addItem(second_post)
        ops.lock_object_position(ctx, item_id=str(second_post.item_id))
        ops.add_constraint(
            ctx,
            constraint_type="DISTANCE",
            a_item_id=str(bed.item_id),
            a_anchor_type="CORNER",
            a_anchor_index=1,
            b_item_id=str(second_post.item_id),
            b_anchor_type="CORNER",
            b_anchor_index=0,
            value=200.0,
        )
    assert _all_satisfied(scene)
    before_bed_pos = QPointF(bed.pos())
    before_bed_rect = bed.rect()
    before_bed_rotation = bed.rotation()
    before_plant_centre = plant.mapToScene(plant.rect().center())
    before_offset = _bed_centred_offset(bed, plant)

    result = ops.add_constraint(
        ctx,
        constraint_type="EQUAL",
        a_item_id=str(source.item_id),
        a_anchor_type="EDGE_TOP",
        a_anchor_index=0,
        b_item_id=str(bed.item_id),
        b_anchor_type="EDGE_TOP",
        b_anchor_index=0,
    )

    assert result["constraint_id"]
    assert _all_satisfied(scene)
    assert _max_residual(scene) <= 0.1
    assert bed.rect().width() == pytest.approx(expected_width, abs=1e-2)
    if scenario == "move_rotate_rotated_90":
        assert abs(bed.rotation() - rotation_deg) > 1.0
    after_bed_pos = QPointF(bed.pos())
    after_bed_rect = bed.rect()
    after_bed_rotation = bed.rotation()
    after_plant_centre = plant.mapToScene(plant.rect().center())
    assert plant.parent_bed_id == bed.item_id
    assert _bed_centred_offset(bed, plant) == pytest.approx(before_offset, abs=1e-6)

    canvas.command_manager.undo()
    assert _all_satisfied(scene)
    assert QPointF(bed.pos()) == before_bed_pos
    assert bed.rect() == before_bed_rect
    assert bed.rotation() == pytest.approx(before_bed_rotation, abs=1e-9)
    assert plant.mapToScene(plant.rect().center()) == before_plant_centre
    assert plant.parent_bed_id == bed.item_id

    canvas.command_manager.redo()
    assert _all_satisfied(scene)
    assert _max_residual(scene) <= 0.1
    assert QPointF(bed.pos()) == after_bed_pos
    assert bed.rect() == after_bed_rect
    assert bed.rotation() == pytest.approx(after_bed_rotation, abs=1e-9)
    assert plant.mapToScene(plant.rect().center()) == after_plant_centre
    assert plant.parent_bed_id == bed.item_id
    assert _bed_centred_offset(bed, plant) == pytest.approx(before_offset, abs=1e-6)


def test_equal_resize_on_two_point_on_edges_keeps_both_satisfied(
    canvas: CanvasView,
) -> None:
    """#1317 senior review SR-011: resize + solver replay keeps both POE holds."""
    ctx = canvas.operation_context
    scene = canvas.scene()
    layer_id = scene.active_layer.id
    source = RectangleItem(0.0, 0.0, 200.0, 100.0, layer_id=layer_id)
    source.setPos(100.0, 100.0)
    scene.addItem(source)
    house = RectangleItem(0.0, 0.0, 400.0, 200.0, layer_id=layer_id)
    house.setPos(1000.0, 1000.0)
    scene.addItem(house)
    apply_rotation(house, 20.0)
    greenhouse = RectangleItem(
        0.0,
        0.0,
        100.0,
        80.0,
        object_type=ObjectType.GREENHOUSE,
        layer_id=layer_id,
    )
    greenhouse.setPos(0.0, 0.0)
    scene.addItem(greenhouse)
    apply_rotation(greenhouse, 20.0)
    greenhouse.setPos(_corner_scene(house, 0) - (_corner_scene(greenhouse, 0) - greenhouse.pos()))
    ops.lock_object_position(ctx, item_id=str(source.item_id))
    ops.lock_object_position(ctx, item_id=str(house.item_id))
    for corner in (0, 1):
        ops.add_constraint(
            ctx,
            constraint_type="POINT_ON_EDGE",
            a_item_id=str(greenhouse.item_id),
            a_anchor_type="CORNER",
            a_anchor_index=corner,
            b_item_id=str(house.item_id),
            b_anchor_type="CORNER",
            b_anchor_index=0,
            c_item_id=str(house.item_id),
            c_anchor_type="CORNER",
            c_anchor_index=1,
        )
    assert _all_satisfied(scene)
    before_pos = QPointF(greenhouse.pos())
    before_rect = greenhouse.rect()

    result = ops.add_constraint(
        ctx,
        constraint_type="EQUAL",
        a_item_id=str(source.item_id),
        a_anchor_type="EDGE_TOP",
        a_anchor_index=0,
        b_item_id=str(greenhouse.item_id),
        b_anchor_type="EDGE_LEFT",
        b_anchor_index=0,
    )

    assert result["constraint_id"]
    assert _all_satisfied(scene)
    assert _max_residual(scene) <= 0.1
    assert greenhouse.rect().height() == pytest.approx(200.0, abs=1e-2)
    after_pos = QPointF(greenhouse.pos())
    after_rect = greenhouse.rect()

    canvas.command_manager.undo()
    assert _all_satisfied(scene)
    assert _max_residual(scene) <= 0.1
    assert QPointF(greenhouse.pos()) == before_pos
    assert greenhouse.rect() == before_rect

    canvas.command_manager.redo()
    assert _all_satisfied(scene)
    assert _max_residual(scene) <= 0.1
    assert QPointF(greenhouse.pos()) == after_pos
    assert greenhouse.rect() == after_rect


def test_equal_resize_with_coincident_and_distance_moves_and_rotates(
    canvas: CanvasView,
) -> None:
    """#1317 senior review SR-011: resize + solver move + rotation undo exactly."""
    ctx = canvas.operation_context
    scene = canvas.scene()
    layer_id = scene.active_layer.id
    source = RectangleItem(0.0, 0.0, 200.0, 100.0, layer_id=layer_id)
    source.setPos(100.0, 100.0)
    scene.addItem(source)
    post_a = RectangleItem(0.0, 0.0, 20.0, 20.0, layer_id=layer_id)
    post_a.setPos(1000.0, 1000.0)
    scene.addItem(post_a)
    post_b = RectangleItem(0.0, 0.0, 20.0, 20.0, layer_id=layer_id)
    post_b.setPos(1300.0, 1000.0)
    scene.addItem(post_b)
    partner = RectangleItem(0.0, 0.0, 100.0, 100.0, layer_id=layer_id)
    partner.setPos(1000.0, 1000.0)
    scene.addItem(partner)
    for locked in (source, post_a, post_b):
        ops.lock_object_position(ctx, item_id=str(locked.item_id))
    ops.add_constraint(
        ctx,
        constraint_type="COINCIDENT",
        a_item_id=str(partner.item_id),
        a_anchor_type="CORNER",
        a_anchor_index=0,
        b_item_id=str(post_a.item_id),
        b_anchor_type="CORNER",
        b_anchor_index=0,
    )
    ops.add_constraint(
        ctx,
        constraint_type="DISTANCE",
        a_item_id=str(partner.item_id),
        a_anchor_type="CORNER",
        a_anchor_index=1,
        b_item_id=str(post_b.item_id),
        b_anchor_type="CORNER",
        b_anchor_index=0,
        value=200.0,
    )
    assert _all_satisfied(scene)
    before_pose = (QPointF(partner.pos()), partner.rotation(), partner.rect())

    result = ops.add_constraint(
        ctx,
        constraint_type="EQUAL",
        a_item_id=str(source.item_id),
        a_anchor_type="EDGE_TOP",
        a_anchor_index=0,
        b_item_id=str(partner.item_id),
        b_anchor_type="EDGE_TOP",
        b_anchor_index=0,
    )

    assert result["constraint_id"]
    assert _all_satisfied(scene)
    assert _max_residual(scene) <= 0.1
    assert partner.rect().width() == pytest.approx(200.0, abs=1e-2)
    assert abs(partner.rotation()) > 1.0
    after_pose = (QPointF(partner.pos()), partner.rotation(), partner.rect())

    canvas.command_manager.undo()
    assert _all_satisfied(scene)
    assert QPointF(partner.pos()) == before_pose[0]
    assert partner.rotation() == pytest.approx(before_pose[1], abs=1e-9)
    assert partner.rect() == before_pose[2]

    canvas.command_manager.redo()
    assert _all_satisfied(scene)
    assert _max_residual(scene) <= 0.1
    assert QPointF(partner.pos()) == after_pose[0]
    assert partner.rotation() == pytest.approx(after_pose[1], abs=1e-9)
    assert partner.rect() == after_pose[2]


def test_first_edge_length_conflict_with_pinned_corners_is_reported(
    canvas: CanvasView,
) -> None:
    """#1317 senior review SR-003: an infeasible first edge length names conflicts."""
    ctx = canvas.operation_context
    scene = canvas.scene()
    layer_id = scene.active_layer.id
    polygon = PolygonItem(
        [
            QPointF(0.0, 0.0),
            QPointF(100.0, 0.0),
            QPointF(100.0, 100.0),
            QPointF(0.0, 100.0),
        ],
        object_type=ObjectType.GARDEN_BED,
        layer_id=layer_id,
    )
    polygon.setPos(2000.0, 2000.0)
    scene.addItem(polygon)
    fixed_a = RectangleItem(0.0, 0.0, 20.0, 20.0, layer_id=layer_id)
    fixed_a.setPos(2000.0, 2000.0)
    scene.addItem(fixed_a)
    fixed_b = RectangleItem(0.0, 0.0, 20.0, 20.0, layer_id=layer_id)
    fixed_b.setPos(2100.0, 2000.0)
    scene.addItem(fixed_b)
    ops.lock_object_position(ctx, item_id=str(fixed_a.item_id))
    ops.lock_object_position(ctx, item_id=str(fixed_b.item_id))
    coincidences = [
        ops.add_constraint(
            ctx,
            constraint_type="COINCIDENT",
            a_item_id=str(polygon.item_id),
            a_anchor_type="CORNER",
            a_anchor_index=index,
            b_item_id=str(fixed.item_id),
            b_anchor_type="CORNER",
            b_anchor_index=0,
        )
        for index, fixed in enumerate((fixed_a, fixed_b))
    ]
    assert _all_satisfied(scene)
    before = _plan_state(ctx)

    with pytest.raises(ConstraintConflict) as caught:
        ops.add_constraint(
            ctx,
            constraint_type="EDGE_LENGTH",
            a_item_id=str(polygon.item_id),
            a_anchor_type="EDGE_TOP",
            a_anchor_index=0,
            value=200.0,
        )

    expected = {str(row["constraint_id"]) for row in coincidences}
    named = {str(cid) for cid in caught.value.conflict_ids}
    # #1334: one inclusion-minimal core, not every candidate (SR-001 fix).
    assert named and named < expected
    assert _plan_state(ctx) == before


@pytest.mark.parametrize("order", ["incidence_first", "length_first"])
def test_a_polygon_with_inter_and_intra_constraints_edits_its_edge(
    canvas: CanvasView, order: str
) -> None:
    """#1317 senior review SR-003: mixed intra+inter polygons stay deformable."""
    ctx = canvas.operation_context
    scene = canvas.scene()
    layer_id = scene.active_layer.id
    house = PolygonItem(
        [QPointF(0.0, 0.0), QPointF(400.0, 0.0), QPointF(400.0, 200.0), QPointF(0.0, 200.0)],
        object_type=ObjectType.HOUSE,
        layer_id=layer_id,
    )
    house.setPos(1000.0, 1000.0)
    scene.addItem(house)
    polygon = PolygonItem(
        [QPointF(0.0, 0.0), QPointF(200.0, 0.0), QPointF(200.0, 100.0), QPointF(0.0, 100.0)],
        object_type=ObjectType.GARDEN_BED,
        layer_id=layer_id,
    )
    polygon.setPos(1000.0, 1000.0)
    scene.addItem(polygon)

    def add_edge_length() -> str:
        result = ops.add_constraint(
            ctx,
            constraint_type="EDGE_LENGTH",
            a_item_id=str(polygon.item_id),
            a_anchor_type="EDGE_RIGHT",
            a_anchor_index=1,
            value=250.0,
        )
        return str(result["constraint_id"])

    def add_coincident() -> None:
        ops.add_constraint(
            ctx,
            constraint_type="COINCIDENT",
            a_item_id=str(polygon.item_id),
            a_anchor_type="CORNER",
            a_anchor_index=0,
            b_item_id=str(house.item_id),
            b_anchor_type="CORNER",
            b_anchor_index=0,
        )

    if order == "incidence_first":
        add_coincident()
        edge_id = add_edge_length()
    else:
        edge_id = add_edge_length()
        add_coincident()
    assert _all_satisfied(scene)

    ops.edit_constraint_value(ctx, constraint_id=edge_id, value=300.0)
    assert _all_satisfied(scene)
    points = _polygon_points(polygon)
    edge_length = math.hypot(points[2].x() - points[1].x(), points[2].y() - points[1].y())
    assert edge_length == pytest.approx(300.0, abs=1e-2)


def test_a_translated_and_rotated_bed_undoes_its_carried_plant_exactly(
    canvas: CanvasView, qtbot: Any
) -> None:
    """#1317 senior review SR-002: finalize must not double-record rotation children."""
    ctx = canvas.operation_context
    scene = canvas.scene()
    layer_id = scene.active_layer.id
    bed = PolygonItem(
        [QPointF(0.0, 0.0), QPointF(400.0, 0.0), QPointF(400.0, 200.0), QPointF(0.0, 200.0)],
        object_type=ObjectType.RAISED_BED,
        layer_id=layer_id,
    )
    bed.setPos(2000.0, 1000.0)
    canvas.command_manager.execute(CreateItemCommand(scene, bed, "bed"))
    plant = CircleItem(
        2200.0, 1100.0, 15.0, object_type=ObjectType.PERENNIAL, layer_id=layer_id
    )
    canvas.command_manager.execute(CreateItemCommand(scene, plant, "plant"))
    assert plant.parent_bed_id == bed.item_id
    post = RectangleItem(0.0, 0.0, 20.0, 20.0, layer_id=layer_id)
    post.setPos(2000.0, 1000.0)
    scene.addItem(post)
    driver = RectangleItem(0.0, 0.0, 100.0, 100.0, layer_id=layer_id)
    driver.setPos(2400.0, 1000.0)
    scene.addItem(driver)
    ops.lock_object_position(ctx, item_id=str(post.item_id))
    ops.add_constraint(
        ctx,
        constraint_type="COINCIDENT",
        a_item_id=str(bed.item_id),
        a_anchor_type="CORNER",
        a_anchor_index=0,
        b_item_id=str(post.item_id),
        b_anchor_type="CORNER",
        b_anchor_index=0,
    )
    ops.add_constraint(
        ctx,
        constraint_type="COINCIDENT",
        a_item_id=str(bed.item_id),
        a_anchor_type="CORNER",
        a_anchor_index=1,
        b_item_id=str(driver.item_id),
        b_anchor_type="CORNER",
        b_anchor_index=0,
    )
    assert _all_satisfied(scene)
    bed_before = (QPointF(bed.pos()), bed.rotation())
    plant_before = QPointF(plant.pos())
    plant_centre_before = plant.mapToScene(plant.rect().center())
    driver_before = QPointF(driver.pos())
    depth = canvas.command_manager.undo_depth

    canvas.resize(1200, 900)
    canvas.show()
    qtbot.waitExposed(canvas)
    canvas.set_zoom(10.0)
    press_scene = driver.mapToScene(QPointF(50.0, 50.0))
    # Rotate the bed 3 degrees about the fixed post corner: the driver corner
    # stays 400 cm from the post and moves along the circle. Zoom 10 keeps one
    # pixel of mouse rounding at 0.1 cm, inside the display tolerance.
    angle = math.radians(3.0)
    corner_delta = QPointF(
        400.0 * math.cos(angle) - 400.0, 400.0 * math.sin(angle)
    )
    target_scene = press_scene + corner_delta
    canvas.centerOn((press_scene + target_scene) / 2.0)
    qtbot.wait(20)
    press_px = canvas.mapFromScene(press_scene)
    target_px = canvas.mapFromScene(target_scene)
    QTest.mousePress(
        canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, press_px
    )
    qtbot.wait(10)
    assert driver in scene.selectedItems()
    QTest.mouseMove(canvas.viewport(), target_px)
    qtbot.wait(20)
    from open_garden_planner.ui.constraint_presentation import constraint_residual

    def max_residual() -> float:
        return max(
            constraint_residual(scene, constraint)
            for constraint in scene.constraint_graph.constraints.values()
        )

    # Pixel rounding moves the driver corner slightly off the exact circle;
    # within the drag solver's 1.0 cm tolerance is a converged live preview.
    assert max_residual() <= 0.5
    assert bed.rotation() == pytest.approx(3.0, abs=0.5)
    pose_before_release = (QPointF(bed.pos()), bed.rotation())
    assert pose_before_release[0] != bed_before[0]
    assert plant.mapToScene(plant.rect().center()) != plant_centre_before
    QTest.mouseRelease(
        canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target_px
    )
    qtbot.wait(20)
    assert canvas.command_manager.undo_depth == depth + 1

    canvas.command_manager.undo()
    assert _all_satisfied(scene)
    assert (QPointF(bed.pos()), bed.rotation()) == bed_before
    assert QPointF(driver.pos()) == driver_before
    assert QPointF(plant.pos()) == plant_before
    assert plant.mapToScene(plant.rect().center()) == plant_centre_before
    canvas.command_manager.redo()
    assert (QPointF(bed.pos()), bed.rotation()) == pose_before_release
    assert max_residual() <= 0.5


def test_a_non_converged_solve_refuses_without_changing_plan_or_history(
    canvas: CanvasView, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.canvas.drag_constraints import DragConstraints

    ctx = canvas.operation_context
    greenhouse, house, _, _ = _make_pair(canvas, ridges=False)
    _put_one_step_on_redo(ctx)
    before = _plan_state(ctx)

    def not_converged(_self: Any, *_args: Any, **_kwargs: Any) -> tuple[Any, ...]:
        return [], [], [], False

    monkeypatch.setattr(
        DragConstraints, "solve_with_convergence", not_converged
    )
    with pytest.raises(OperationRefused) as caught:
        _add_poe(ctx, greenhouse, house, 0)
    assert caught.value.code == "not_feasible"
    assert _plan_state(ctx) == before
