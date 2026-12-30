"""A locked layer protects what a bed carries and what a paste restores (#1174).

Fable's three live cases, through the GUI: the arrow-key nudge and a mouse drag of a bed
that holds a plant on a locked layer are refused, the Delete key with "delete plants" is
refused, and Ctrl+V from a locked original layer is refused. Each shows its translated
status text and changes nothing (positions, plan, undo depth).
"""

from __future__ import annotations

import json
import math
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QDoubleSpinBox

from open_garden_planner.core.alignment import AlignMode, DistributeMode
from open_garden_planner.core.constraints import AnchorRef, ConstraintType
from open_garden_planner.core.measure_snapper import AnchorType
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.models.layer import Layer
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.editing import copy_objects
from open_garden_planner.ui.panels.properties_panel import PropertiesPanel
from tests.integration.constrained_cases import build_case, deformable_partner, rotate


@pytest.fixture
def canvas(qtbot: Any) -> CanvasView:
    scene = CanvasScene(width_cm=3000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    view.set_object_snap_enabled(False)
    view.op_context = OpContext(
        SimpleNamespace(
            canvas_scene=scene, canvas_view=view, _project_manager=ProjectManager()
        )
    )
    return view


def _plan(canvas: CanvasView) -> str:
    """The plan as saved, without the volatile runtime keys the snapshot also carries."""
    data = canvas.operation_context.project_manager.snapshot_dict(canvas.scene())
    data.pop("agent_meta", None)
    data.get("metadata", {}).pop("modified", None)
    return json.dumps(data, default=str, sort_keys=True)


def _bed_with_locked_plant(
    canvas: CanvasView,
) -> tuple[RectangleItem, CircleItem, Layer]:
    layer = Layer(name="Locked")
    canvas.scene().add_layer(layer)
    bed = RectangleItem(
        x=500.0,
        y=500.0,
        width=400.0,
        height=300.0,
        object_type=ObjectType.GARDEN_BED,
        name="Bed",
        layer_id=canvas.scene().active_layer.id,
    )
    canvas.scene().addItem(bed)
    plant = CircleItem(
        center_x=700.0,
        center_y=650.0,
        radius=20.0,
        object_type=ObjectType.PERENNIAL,
        name="Tomato",
        layer_id=layer.id,
    )
    canvas.scene().addItem(plant)
    bed.add_child_id(plant.item_id)
    plant.parent_bed_id = bed.item_id
    canvas.scene().update_layer_lock(layer.id, True)
    return bed, plant, layer


def _follower_bed_with_locked_plant(
    canvas: CanvasView,
) -> tuple[RectangleItem, RectangleItem, CircleItem]:
    """A mover constrained to a bed whose external plant is on a locked layer."""
    active = canvas.scene().active_layer
    assert active is not None
    mover = RectangleItem(
        x=100.0,
        y=100.0,
        width=100.0,
        height=100.0,
        object_type=ObjectType.GENERIC_RECTANGLE,
        layer_id=active.id,
    )
    canvas.scene().addItem(mover)
    bed, plant, _layer = _bed_with_locked_plant(canvas)
    a_centre = mover.mapToScene(mover.rect().center())
    b_centre = bed.mapToScene(bed.rect().center())
    canvas.scene().constraint_graph.add_constraint(
        AnchorRef(mover.item_id, AnchorType.CENTER),
        AnchorRef(bed.item_id, AnchorType.CENTER),
        math.hypot(b_centre.x() - a_centre.x(), b_centre.y() - a_centre.y()),
    )
    return mover, bed, plant


def _select(canvas: CanvasView, *items: Any) -> None:
    canvas.scene().clearSelection()
    for item in items:
        item.setSelected(True)


def _status(canvas: CanvasView) -> list[str]:
    said: list[str] = []
    canvas.status_message.connect(said.append)
    return said


@pytest.mark.parametrize("mode", [AlignMode.LEFT, DistributeMode.VERTICAL])
def test_layout_menu_protects_a_carried_plant(
    canvas: CanvasView, mode: AlignMode | DistributeMode,
) -> None:
    bed, _plant, _layer = _bed_with_locked_plant(canvas)
    for pos in (100.0, 1600.0):
        item = RectangleItem(x=pos, y=pos, width=100, height=100,
                             layer_id=canvas.scene().active_layer.id)
        canvas.scene().addItem(item)
        item.setSelected(True)
    bed.setSelected(True)
    said = _status(canvas)
    before, depth = _plan(canvas), canvas.command_manager.undo_depth
    if isinstance(mode, AlignMode):
        canvas.align_selected(mode)
    else:
        canvas.distribute_selected(mode)
    assert said == [canvas.nudge_refusal_messages()["carries_locked"]]
    assert (_plan(canvas), canvas.command_manager.undo_depth) == (before, depth)


def test_the_nudge_refuses_a_bed_that_carries_a_locked_plant(canvas: CanvasView) -> None:
    bed, plant, _layer = _bed_with_locked_plant(canvas)
    before = (QPointF(bed.pos()), QPointF(plant.pos()))
    depth = canvas.command_manager.undo_depth
    _select(canvas, bed)
    said = _status(canvas)

    canvas._move_selected_items(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
    )

    assert said == [canvas.nudge_refusal_messages()["carries_locked"]]
    assert (QPointF(bed.pos()), QPointF(plant.pos())) == before
    assert canvas.command_manager.undo_depth == depth


def test_the_delete_key_refuses_a_locked_plant_and_keeps_everything(
    canvas: CanvasView, monkeypatch: pytest.MonkeyPatch
) -> None:
    bed, plant, _layer = _bed_with_locked_plant(canvas)
    depth = canvas.command_manager.undo_depth
    _select(canvas, bed)
    said = _status(canvas)
    monkeypatch.setattr(canvas, "_ask_delete_contained_plants", lambda _selected: True)

    QTest.keyClick(canvas, Qt.Key.Key_Delete)

    assert said == [canvas.delete_refusal_messages()["contains_locked"]]
    assert bed.scene() is canvas.scene() and plant.scene() is canvas.scene()
    assert canvas.command_manager.undo_depth == depth


def test_ctrl_v_refuses_a_copied_objects_locked_layer(canvas: CanvasView) -> None:
    layer = Layer(name="Locked")
    canvas.scene().add_layer(layer)
    source = RectangleItem(
        x=1200.0,
        y=1200.0,
        width=100.0,
        height=80.0,
        object_type=ObjectType.GENERIC_RECTANGLE,
        layer_id=layer.id,
    )
    canvas.scene().addItem(source)
    kept = RectangleItem(
        x=1600.0,
        y=1200.0,
        width=100.0,
        height=80.0,
        object_type=ObjectType.GENERIC_RECTANGLE,
        layer_id=canvas.scene().active_layer.id,
    )
    canvas.scene().addItem(kept)
    copy_objects(canvas.operation_context, item_ids=[str(source.item_id)])
    canvas.scene().update_layer_lock(layer.id, True)
    _select(canvas, kept)
    depth = canvas.command_manager.undo_depth
    count = len(canvas.scene().items())
    said = _status(canvas)

    QTest.keyClick(canvas, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)

    assert said == [canvas.paste_refusal_messages()["layer_locked"]]
    assert len(canvas.scene().items()) == count
    assert canvas.command_manager.undo_depth == depth
    assert kept.isSelected(), "a refused paste leaves the selection as it was"


def test_a_mouse_drag_refuses_a_bed_that_carries_a_locked_plant(
    canvas: CanvasView, qtbot: Any
) -> None:
    bed, plant, _layer = _bed_with_locked_plant(canvas)
    before = (QPointF(bed.pos()), QPointF(plant.pos()))
    depth, before_plan = canvas.command_manager.undo_depth, _plan(canvas)
    _select(canvas, bed)
    canvas.set_zoom(1.0)
    canvas.resize(1200, 900)
    canvas.show()
    qtbot.waitExposed(canvas)
    canvas.centerOn(bed.sceneBoundingRect().center())
    start = bed.mapToScene(bed.rect().center())
    finish = start + QPointF(100.0, 0.0)
    said = _status(canvas)
    viewport = canvas.viewport()

    qtbot.mousePress(viewport, Qt.MouseButton.LeftButton, pos=canvas.mapFromScene(start))
    qtbot.mouseMove(viewport, canvas.mapFromScene(finish))
    qtbot.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=canvas.mapFromScene(finish))

    assert said == [canvas.nudge_refusal_messages()["carries_locked"]]
    assert (QPointF(bed.pos()), QPointF(plant.pos())) == before
    assert canvas.command_manager.undo_depth == depth
    assert _plan(canvas) == before_plan


def test_a_drilled_bed_drag_refuses_a_carried_locked_plant(
    canvas: CanvasView,
) -> None:
    """The drilled member's own MoveItemsCommand must run the carrier preflight (#1174)."""
    from open_garden_planner.core.commands import GroupCommand

    active = canvas.scene().active_layer
    assert active is not None
    bed, plant, layer = _bed_with_locked_plant(canvas)
    other = RectangleItem(
        x=1200.0,
        y=500.0,
        width=100.0,
        height=100.0,
        object_type=ObjectType.GENERIC_RECTANGLE,
        layer_id=active.id,
    )
    canvas.scene().addItem(other)
    canvas.command_manager.execute(GroupCommand(canvas.scene(), [bed, other]))
    canvas.begin_group_drill_down(bed)
    start = bed.mapToScene(bed.rect().center())
    before = (QPointF(bed.pos()), QPointF(plant.pos()))
    depth = canvas.command_manager.undo_depth
    canvas.scene().update_layer_lock(layer.id, True)
    before_locked = _plan(canvas)
    said = _status(canvas)

    assert canvas.begin_drill_down_drag(bed, start) is False

    assert said == [canvas.nudge_refusal_messages()["carries_locked"]]
    assert (QPointF(bed.pos()), QPointF(plant.pos())) == before
    assert canvas.command_manager.undo_depth == depth
    assert _plan(canvas) == before_locked

    # Unlock, start the gesture, then lock it before the release: the release
    # re-checks and reverts, so no undo step can be pushed (#1174).
    canvas.scene().update_layer_lock(layer.id, False)
    assert canvas.begin_drill_down_drag(bed, start) is True
    canvas._move_drill_down_item(start + QPointF(80.0, 0.0))
    canvas.scene().update_layer_lock(layer.id, True)
    said.clear()

    canvas._finish_drill_down_drag()

    assert said == [canvas.nudge_refusal_messages()["carries_locked"]]
    assert (QPointF(bed.pos()), QPointF(plant.pos())) == before
    assert canvas.command_manager.undo_depth == depth
    assert _plan(canvas) == before_locked


def test_the_nudge_refuses_a_solver_following_bed_with_a_locked_plant(
    canvas: CanvasView,
) -> None:
    """The requested mover is clear; the nudge's solver moves the bed (#1174 P0)."""
    mover, bed, plant = _follower_bed_with_locked_plant(canvas)
    before = (QPointF(mover.pos()), QPointF(bed.pos()), QPointF(plant.pos()))
    depth, before_plan = canvas.command_manager.undo_depth, _plan(canvas)
    _select(canvas, mover)
    said = _status(canvas)

    canvas._move_selected_items(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
    )

    assert said == [canvas.nudge_refusal_messages()["carries_locked"]]
    assert (QPointF(mover.pos()), QPointF(bed.pos()), QPointF(plant.pos())) == before
    assert canvas.command_manager.undo_depth == depth
    assert _plan(canvas) == before_plan


def test_the_properties_panel_position_refuses_a_carried_locked_plant(
    canvas: CanvasView, qtbot: Any
) -> None:
    """The panel builds its own move command; it must run the same preflight (#1174)."""
    bed, plant, _layer = _bed_with_locked_plant(canvas)
    panel = PropertiesPanel(command_manager=canvas.command_manager)
    qtbot.addWidget(panel)
    panel.set_selected_items([bed])
    x_spin = next(
        spin
        for spin in panel.findChildren(QDoubleSpinBox)
        if spin.prefix() == "X: "
    )
    before = (QPointF(bed.pos()), QPointF(plant.pos()))
    before_x = x_spin.value()
    depth, before_plan = canvas.command_manager.undo_depth, _plan(canvas)
    said = _status(canvas)

    x_spin.setValue(before_x + 50.0)

    assert said == [canvas.nudge_refusal_messages()["carries_locked"]]
    assert (QPointF(bed.pos()), QPointF(plant.pos())) == before
    assert canvas.command_manager.undo_depth == depth
    assert _plan(canvas) == before_plan
    assert x_spin.value() == before_x, "the refused value is put back"


@pytest.mark.parametrize("gesture", ["drag", "rotate"])
@pytest.mark.parametrize("deformable", [False, True], ids=["translation", "vertex"])
def test_gesture_refuses_locked_solver_follower(
    canvas: CanvasView, qtbot: Any, gesture: str, deformable: bool
) -> None:
    """A follower outside the selection is protected even when only a vertex moves."""
    ctx = canvas.operation_context
    if deformable:
        anchor, follower = deformable_partner(ctx)
    else:
        items = build_case(ctx, "COINCIDENT" if gesture == "rotate" else "DISTANCE")
        anchor, follower = items["A"], items["B"]
    layer = Layer(name="Locked")
    canvas.scene().add_layer(layer)
    follower.layer_id = layer.id
    canvas.scene().update_layer_lock(layer.id, True)
    depth, before = canvas.command_manager.undo_depth, _plan(canvas)
    said = _status(canvas)

    if gesture == "rotate":
        rotate(ctx, anchor, qtbot)
    else:
        _drag_anchor(canvas, anchor, qtbot)

    assert said == [canvas.nudge_refusal_messages()["locked_layer"]]
    assert canvas.command_manager.undo_depth == depth
    assert _plan(canvas) == before


def test_unlocked_solver_follower_follows_drag_and_undo(canvas: CanvasView, qtbot: Any) -> None:
    anchor, follower = deformable_partner(canvas.operation_context)
    depth, before = canvas.command_manager.undo_depth, _plan(canvas)
    old_pose = (QPointF(follower.pos()), float(follower.rotation()))
    old_vertex = QPointF(follower._get_vertex_position(0))
    _drag_anchor(canvas, anchor, qtbot)
    after = _plan(canvas)
    assert (QPointF(follower.pos()), float(follower.rotation())) != old_pose
    assert follower._get_vertex_position(0) == old_vertex, (
        "the inter-object constrained follower moves rigidly, preserving its local shape"
    )
    assert canvas.command_manager.undo_depth == depth + 1
    canvas.command_manager.undo()
    assert _plan(canvas) == before
    assert (QPointF(follower.pos()), float(follower.rotation())) == old_pose
    canvas.command_manager.redo()
    assert _plan(canvas) == after


def _drag_anchor(canvas: CanvasView, anchor: RectangleItem, qtbot: Any) -> None:
    _select(canvas, anchor)
    canvas.set_zoom(1.0)
    canvas.resize(1200, 900)
    canvas.show()
    qtbot.waitExposed(canvas)
    start = anchor.mapToScene(anchor.rect().center())
    canvas.centerOn(start)
    finish = start + QPointF(120.0, 0.0)
    viewport = canvas.viewport()
    qtbot.mousePress(viewport, Qt.MouseButton.LeftButton, pos=canvas.mapFromScene(start))
    qtbot.mouseMove(viewport, canvas.mapFromScene(finish))
    qtbot.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=canvas.mapFromScene(finish))


@pytest.mark.parametrize("gesture", ["drag", "rotate"])
def test_a_drag_refuses_a_constraint_follower_bed_carrying_a_locked_plant(
    canvas: CanvasView, qtbot: Any, gesture: str
) -> None:
    """The solver can move a DIFFERENT bed than the selection (#1174 review)."""
    active = canvas.scene().active_layer
    assert active is not None
    anchor = RectangleItem(
        x=200.0,
        y=200.0,
        width=100.0,
        height=100.0,
        object_type=ObjectType.GENERIC_RECTANGLE,
        layer_id=active.id,
    )
    canvas.scene().addItem(anchor)
    bed, plant, _layer = _bed_with_locked_plant(canvas)
    # A corner swings around the pivot in a rotation, the centre stays put.
    turning = gesture == "rotate"
    local = anchor.rect().topLeft() if turning else anchor.rect().center()
    start = anchor.mapToScene(local)
    bed_centre = bed.mapToScene(bed.rect().center())
    distance = math.hypot(bed_centre.x() - start.x(), bed_centre.y() - start.y())
    canvas.scene().constraint_graph.add_constraint(
        AnchorRef(anchor.item_id, AnchorType.CORNER if turning else AnchorType.CENTER),
        AnchorRef(bed.item_id, AnchorType.CENTER),
        distance,
        constraint_type=ConstraintType.DISTANCE,
    )
    before = (QPointF(anchor.pos()), QPointF(bed.pos()), QPointF(plant.pos()))
    depth, before_plan = canvas.command_manager.undo_depth, _plan(canvas)
    said = _status(canvas)
    if turning:
        rotate(canvas.operation_context, anchor, qtbot)
    else:
        _drag_anchor(canvas, anchor, qtbot)

    assert said == [canvas.nudge_refusal_messages()["carries_locked"]]
    assert (QPointF(anchor.pos()), QPointF(bed.pos()), QPointF(plant.pos())) == before
    assert canvas.command_manager.undo_depth == depth
    assert _plan(canvas) == before_plan
