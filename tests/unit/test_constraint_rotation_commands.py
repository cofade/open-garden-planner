"""Command-level undo/redo for solver rotations and carried children (#1317).

Every command that can apply a solver rotation (``MultiRotationCommand``,
``ConstraintFollowCommand``, ``AddConstraintCommand``, ``EditConstraintDistanceCommand``,
``move_command`` and ``RotateItemCommand`` partner rotations) must carry plant-parent
children and bound reference points in the SAME undo step, restore them exactly on
undo, and reapply them on redo.
"""

from __future__ import annotations

import math
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core import reference_points as ref
from open_garden_planner.core.commands import (
    AddConstraintCommand,
    ConstraintFollowCommand,
    CreateItemCommand,
    EditConstraintDistanceCommand,
    GroupCommand,
    MultiRotationCommand,
    RotateItemCommand,
)
from open_garden_planner.core.constraints import AnchorRef, ConstraintType
from open_garden_planner.core.measure_snapper import AnchorType
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.geometry_apply import apply_rotation
from open_garden_planner.ui.canvas.items import (
    CircleItem,
    PolygonItem,
    RectangleItem,
    ReferencePointItem,
)
from open_garden_planner.ui.operations.objects import move_command


@pytest.fixture
def canvas(qtbot: Any) -> tuple[CanvasScene, CanvasView]:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    return scene, view


def _bed_with_children(view: CanvasView) -> tuple[PolygonItem, CircleItem, ReferencePointItem]:
    """A raised-bed polygon with a linked plant and a bound reference point."""
    scene = view.scene()
    bed = PolygonItem(
        [
            QPointF(0.0, 0.0),
            QPointF(400.0, 0.0),
            QPointF(400.0, 200.0),
            QPointF(0.0, 200.0),
        ],
        object_type=ObjectType.RAISED_BED,
        layer_id=scene.active_layer.id,
    )
    bed.setPos(700.0, 300.0)
    view.command_manager.execute(CreateItemCommand(scene, bed, "bed"))
    plant = CircleItem(
        750.0,
        400.0,
        15.0,
        object_type=ObjectType.PERENNIAL,
        layer_id=scene.active_layer.id,
    )
    view.command_manager.execute(CreateItemCommand(scene, plant, "plant"))
    assert plant.parent_bed_id == bed.item_id
    stake = ReferencePointItem(
        1050.0,
        300.0,
        6.0,
        metadata=ref.build_metadata(parent=bed.item_id, size=6.0),
        layer_id=scene.active_layer.id,
    )
    scene.addItem(stake)
    view.command_manager.clear()
    return bed, plant, stake


def _rect(view: CanvasView, x: float, y: float) -> RectangleItem:
    item = RectangleItem(0.0, 0.0, 200.0, 100.0)
    item.setPos(x, y)
    item.setTransformOriginPoint(item.rect().center())
    view.scene().addItem(item)
    return item


def _point(x: float, y: float) -> QPointF:
    return QPointF(x, y)


# Bed pivot is local (200, 100) -> scene (900, 400) before any translation.
# A CircleItem's ``pos()`` is its local piece offset; its scene centre is what
# follows the parent.  Initial centre (750, 400) -> (900, 250) after a 90 deg turn.
PLANT_OLD = _point(750.0, 400.0)
PLANT_NEW_90 = _point(900.0, 250.0)
PLANT_OLD_POS = _point(0.0, 0.0)
PLANT_NEW_90_POS = _point(150.0, -150.0)
STAKE_OLD = _point(1050.0, 300.0)
STAKE_NEW_90 = _point(1000.0, 550.0)


def _assert_bed_rotated(
    bed: PolygonItem,
    plant: CircleItem,
    stake: ReferencePointItem,
    angle: float,
    plant_pos: QPointF,
    stake_pos: QPointF,
) -> None:
    assert bed.rotation() == pytest.approx(angle, abs=1e-6)
    # A CircleItem keeps its centre in local rect coordinates; its scene
    # centre is what must follow the parent, so check that and the resulting pos.
    centre = plant.mapToScene(plant.rect().center())
    assert abs(centre.x() - plant_pos.x()) < 1e-6
    assert abs(centre.y() - plant_pos.y()) < 1e-6
    local_centre = plant.rect().center()
    expected_pos = QPointF(plant_pos.x() - local_centre.x(), plant_pos.y() - local_centre.y())
    assert abs(plant.pos().x() - expected_pos.x()) < 1e-6
    assert abs(plant.pos().y() - expected_pos.y()) < 1e-6
    assert plant.rotation() == pytest.approx(0.0 if angle == 0.0 else angle, abs=1e-6)
    assert abs(stake.pos().x() - stake_pos.x()) < 1e-6
    assert abs(stake.pos().y() - stake_pos.y()) < 1e-6
    assert stake.rotation() == pytest.approx(0.0 if angle == 0.0 else angle, abs=1e-6)
    assert plant.parent_bed_id == bed.item_id


def test_multi_rotation_command_carries_children_through_undo_redo(canvas: Any) -> None:
    _scene, view = canvas
    bed, plant, stake = _bed_with_children(view)
    manager = view.command_manager

    manager.execute(MultiRotationCommand([(bed, 0.0, 90.0, apply_rotation)]))
    assert manager.undo_depth == 1
    _assert_bed_rotated(
        bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90
    )

    manager.undo()
    _assert_bed_rotated(
        bed, plant, stake, 0.0, PLANT_OLD, STAKE_OLD
    )

    manager.redo()
    _assert_bed_rotated(
        bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90
    )


def test_multi_rotation_command_with_explicit_children(canvas: Any) -> None:
    _scene, view = canvas
    bed, plant, stake = _bed_with_children(view)
    children = [
        (plant, PLANT_OLD_POS, PLANT_NEW_90_POS, 0.0, 90.0),
        (stake, STAKE_OLD, STAKE_NEW_90, 0.0, 90.0),
    ]
    command = MultiRotationCommand([(bed, 0.0, 90.0, apply_rotation)], children=children)

    command.execute()
    _assert_bed_rotated(
        bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90
    )
    command.undo()
    _assert_bed_rotated(
        bed, plant, stake, 0.0, PLANT_OLD, STAKE_OLD
    )
    command.execute()
    _assert_bed_rotated(
        bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90
    )


def test_constraint_follow_command_rotates_and_restores_children(canvas: Any) -> None:
    _scene, view = canvas
    bed, plant, stake = _bed_with_children(view)
    manager = view.command_manager

    command = ConstraintFollowCommand([], rotations=[(bed, 0.0, 90.0, apply_rotation)])
    manager.execute(command)
    _assert_bed_rotated(
        bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90
    )
    assert plant in command.moved_items and stake in command.moved_items

    manager.undo()
    _assert_bed_rotated(
        bed, plant, stake, 0.0, PLANT_OLD, STAKE_OLD
    )

    manager.redo()
    _assert_bed_rotated(
        bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90
    )


def test_add_constraint_command_rotation_is_one_undo_step(canvas: Any) -> None:
    scene, view = canvas
    bed, plant, stake = _bed_with_children(view)
    rect = _rect(view, 200.0, 300.0)
    graph = scene.constraint_graph
    manager = view.command_manager

    command = AddConstraintCommand(
        graph,
        AnchorRef(rect.item_id, AnchorType.CORNER, 0),
        AnchorRef(bed.item_id, AnchorType.CORNER, 0),
        100.0,
        constraint_type=ConstraintType.DISTANCE,
        item_rotations=[(bed, 0.0, 90.0, apply_rotation)],
    )
    manager.execute(command)
    assert manager.undo_depth == 1
    assert len(graph.constraints) == 1
    constraint_id = command.constraint_id
    assert constraint_id is not None and constraint_id in graph.constraints
    _assert_bed_rotated(bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90)

    manager.undo()
    assert not graph.constraints
    assert manager.undo_depth == 0
    _assert_bed_rotated(bed, plant, stake, 0.0, PLANT_OLD, STAKE_OLD)

    manager.redo()
    assert list(graph.constraints) == [constraint_id]
    _assert_bed_rotated(bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90)


def test_edit_constraint_distance_command_rotation_is_one_undo_step(canvas: Any) -> None:
    scene, view = canvas
    bed, plant, stake = _bed_with_children(view)
    rect = _rect(view, 200.0, 300.0)
    graph = scene.constraint_graph
    manager = view.command_manager
    constraint = graph.add_constraint(
        AnchorRef(rect.item_id, AnchorType.CORNER, 0),
        AnchorRef(bed.item_id, AnchorType.CORNER, 0),
        100.0,
        constraint_type=ConstraintType.DISTANCE,
    )

    command = EditConstraintDistanceCommand(
        graph,
        constraint.constraint_id,
        100.0,
        250.0,
        rotations=[(bed, 0.0, 90.0, apply_rotation)],
    )
    manager.execute(command)
    assert manager.undo_depth == 1
    assert graph.constraints[constraint.constraint_id].target_distance == 250.0
    _assert_bed_rotated(bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90)

    manager.undo()
    assert graph.constraints[constraint.constraint_id].target_distance == 100.0
    _assert_bed_rotated(bed, plant, stake, 0.0, PLANT_OLD, STAKE_OLD)

    manager.redo()
    assert graph.constraints[constraint.constraint_id].target_distance == 250.0
    _assert_bed_rotated(bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90)


def test_move_command_with_rotation_and_children_is_one_undo_step(canvas: Any) -> None:
    _scene, view = canvas
    bed, plant, stake = _bed_with_children(view)
    rect = _rect(view, 200.0, 300.0)
    manager = view.command_manager
    old_rect = QPointF(rect.pos())
    delta = QPointF(30.0, -20.0)
    children = [
        (plant, PLANT_OLD_POS, PLANT_NEW_90_POS, 0.0, 90.0),
        (stake, STAKE_OLD, STAKE_NEW_90, 0.0, 90.0),
    ]

    command = move_command(
        [(rect, delta)],
        delta_frame="scene",
        uniform=True,
        rotations=[(bed, 0.0, 90.0, apply_rotation)],
        rotation_children=children,
    )
    manager.execute(command)
    assert manager.undo_depth == 1
    assert rect.pos() == old_rect + delta
    _assert_bed_rotated(bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90)

    manager.undo()
    assert rect.pos() == old_rect
    _assert_bed_rotated(bed, plant, stake, 0.0, PLANT_OLD, STAKE_OLD)

    manager.redo()
    assert rect.pos() == old_rect + delta
    _assert_bed_rotated(bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90)


def test_move_command_with_rotation_only_is_one_undo_step(canvas: Any) -> None:
    """A solver-rotated item that stayed at its start position still gets one step."""
    _scene, view = canvas
    bed, plant, stake = _bed_with_children(view)
    manager = view.command_manager
    children = [
        (plant, PLANT_OLD_POS, PLANT_NEW_90_POS, 0.0, 90.0),
        (stake, STAKE_OLD, STAKE_NEW_90, 0.0, 90.0),
    ]

    command = move_command(
        [],
        delta_frame="local",
        uniform=False,
        rotations=[(bed, 0.0, 90.0, apply_rotation)],
        rotation_children=children,
        description="Move items (constrained)",
        english_description="Move items (constrained)",
    )
    manager.execute(command)
    assert manager.undo_depth == 1
    _assert_bed_rotated(bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90)

    manager.undo()
    _assert_bed_rotated(bed, plant, stake, 0.0, PLANT_OLD, STAKE_OLD)
    manager.redo()
    _assert_bed_rotated(bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90)


def test_multi_rotation_command_reconciles_bed_membership(canvas: Any) -> None:
    """#1317 senior review SR-009: rotation-only bed turns reconcile plant links."""
    scene, view = canvas
    manager = view.command_manager
    bed = PolygonItem(
        [
            QPointF(0.0, 0.0),
            QPointF(200.0, 0.0),
            QPointF(200.0, 60.0),
            QPointF(0.0, 60.0),
        ],
        object_type=ObjectType.GARDEN_BED,
        layer_id=scene.active_layer.id,
    )
    bed.setPos(500.0, 500.0)
    scene.addItem(bed)
    plant = CircleItem(
        600.0,
        610.0,
        10.0,
        object_type=ObjectType.PERENNIAL,
        layer_id=scene.active_layer.id,
    )
    scene.addItem(plant)
    assert plant.parent_bed_id is None

    command = MultiRotationCommand([(bed, 0.0, 90.0, apply_rotation)])
    manager.execute(command)
    assert bed.rotation() == pytest.approx(90.0, abs=1e-6)
    assert plant.parent_bed_id == bed.item_id

    manager.undo()
    assert bed.rotation() == pytest.approx(0.0, abs=1e-6)
    assert plant.parent_bed_id is None

    manager.redo()
    assert bed.rotation() == pytest.approx(90.0, abs=1e-6)
    assert plant.parent_bed_id == bed.item_id


def test_rotate_item_command_applies_partner_rotation_and_followers(canvas: Any) -> None:
    _scene, view = canvas
    bed, plant, stake = _bed_with_children(view)
    main = _rect(view, 200.0, 300.0)
    manager = view.command_manager
    followers = [
        (plant, PLANT_OLD_POS, PLANT_NEW_90_POS, 0.0, 90.0),
        (stake, STAKE_OLD, STAKE_NEW_90, 0.0, 90.0),
    ]

    command = RotateItemCommand(
        main,
        0.0,
        30.0,
        apply_rotation,
        followers=followers,
        partner_rotations=[(bed, 0.0, 90.0, apply_rotation)],
    )
    manager.execute(command)
    assert manager.undo_depth == 1
    assert main.rotation() == pytest.approx(30.0, abs=1e-6)
    _assert_bed_rotated(bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90)

    manager.undo()
    assert main.rotation() == pytest.approx(0.0, abs=1e-6)
    _assert_bed_rotated(bed, plant, stake, 0.0, PLANT_OLD, STAKE_OLD)

    manager.redo()
    assert main.rotation() == pytest.approx(30.0, abs=1e-6)
    _assert_bed_rotated(bed, plant, stake, 90.0, PLANT_NEW_90, STAKE_NEW_90)


def test_rotate_item_command_keeps_partner_bed_membership_for_a_group(canvas: Any) -> None:
    """#1317 senior review SR-006: partner rotations must not drop bed membership."""
    scene, view = canvas
    from open_garden_planner.ui.canvas.items.group_item import GroupItem

    manager = view.command_manager
    bed, plant, _stake = _bed_with_children(view)
    assert plant.parent_bed_id == bed.item_id
    first = _rect(view, 200.0, 300.0)
    second = _rect(view, 200.0, 450.0)
    manager.execute(GroupCommand(scene, [first, second]))
    group = next(item for item in scene.items() if isinstance(item, GroupItem))

    command = RotateItemCommand(
        group,
        0.0,
        30.0,
        apply_rotation,
        partner_rotations=[(bed, 0.0, 90.0, apply_rotation)],
    )
    manager.execute(command)
    assert bed.rotation() == pytest.approx(90.0, abs=1e-6)
    assert plant.parent_bed_id is None

    manager.undo()
    assert bed.rotation() == pytest.approx(0.0, abs=1e-6)
    assert plant.parent_bed_id == bed.item_id

    manager.redo()
    assert bed.rotation() == pytest.approx(90.0, abs=1e-6)
    assert plant.parent_bed_id is None


@pytest.mark.parametrize("angle", [37.0, -37.0, 90.0])
def test_rotation_command_matches_canonical_transform(canvas: Any, angle: float) -> None:
    """The command applies the same canonical pose as ``geometry_apply.apply_rotation``."""
    _scene, view = canvas
    bed, plant, _stake = _bed_with_children(view)
    expected = bed.boundingRect().center()
    pivot = bed.mapToScene(expected)
    radians = math.radians(angle)
    vx = PLANT_OLD.x() - pivot.x()
    vy = PLANT_OLD.y() - pivot.y()
    expected_plant = QPointF(
        pivot.x() + vx * math.cos(radians) - vy * math.sin(radians),
        pivot.y() + vx * math.sin(radians) + vy * math.cos(radians),
    )

    plant_centre_before = plant.mapToScene(plant.rect().center())
    local_centre = plant.rect().center()
    command = MultiRotationCommand([(bed, 0.0, angle, apply_rotation)])
    command.execute()

    assert bed.rotation() == pytest.approx(angle, abs=1e-6)
    centre = plant.mapToScene(plant.rect().center())
    assert centre.x() == pytest.approx(expected_plant.x(), abs=1e-3)
    assert centre.y() == pytest.approx(expected_plant.y(), abs=1e-3)
    assert plant.pos().x() == pytest.approx(expected_plant.x() - local_centre.x(), abs=1e-3)
    assert plant.pos().y() == pytest.approx(expected_plant.y() - local_centre.y(), abs=1e-3)
    assert plant.rotation() == pytest.approx(angle, abs=1e-6)

    command.undo()
    assert bed.rotation() == pytest.approx(0.0, abs=1e-6)
    undone_centre = plant.mapToScene(plant.rect().center())
    assert undone_centre.x() == pytest.approx(plant_centre_before.x(), abs=1e-6)
    assert undone_centre.y() == pytest.approx(plant_centre_before.y(), abs=1e-6)
    assert plant.pos().x() == pytest.approx(PLANT_OLD.x() - local_centre.x(), abs=1e-6)
    assert plant.pos().y() == pytest.approx(PLANT_OLD.y() - local_centre.y(), abs=1e-6)
    assert plant.rotation() == pytest.approx(0.0, abs=1e-6)
