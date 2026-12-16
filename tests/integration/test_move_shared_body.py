"""The drag, the arrow-key nudge and the agent's move share their move body (#813).

``ui.operations.objects`` holds the three pieces: ``contained_plants`` (which plants
follow a moved bed), ``bed_link_change``/``bed_link_command`` (the re-link a plant's
position asks for) and ``move_command`` (one undo step, links riding in it). These
tests drive each GUI path and the agent tool to the same outcome.
"""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from open_garden_planner.ui.operations.objects import (
    bed_link_change,
    contained_plants,
    move_command,
)
from tests.operation_calls import call_op


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> GardenPlannerApp:
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    return win


def _bed(win: GardenPlannerApp, x: float) -> Any:
    bed = RectangleItem(x, 0, 400, 300, object_type=ObjectType.GARDEN_BED,
                        layer_id=win.canvas_scene.active_layer.id)
    win.canvas_scene.addItem(bed)
    return bed


def _planted_bed(win: GardenPlannerApp) -> tuple[Any, Any]:
    bed = _bed(win, 0)
    plant = CircleItem(100, 100, 20, object_type=ObjectType.TREE,
                       layer_id=win.canvas_scene.active_layer.id)
    win.canvas_scene.addItem(plant)
    call_op(win, "set_parent_bed", item_id=str(plant.item_id), bed_id=str(bed.item_id))
    return bed, plant


def test_the_shared_pieces_answer_for_a_planted_bed(window: GardenPlannerApp) -> None:
    bed, plant = _planted_bed(window)
    scene = window.canvas_scene
    assert list(contained_plants(scene, bed, moved={bed}, skip_constrained=True)) == [plant]
    other = _bed(window, 1000)
    assert bed_link_change(scene, plant) is None, "where it stands, the link holds"
    assert bed_link_change(scene, plant, delta=QPointF(1000, 0)) == (bed.item_id, other.item_id)
    command = move_command([(bed, QPointF(5, 0)), (plant, QPointF(5, 0))],
                           delta_frame="scene", uniform=True)
    assert command.description == "Move 2 items"


def test_a_nudged_bed_takes_its_plant_in_one_step(window: GardenPlannerApp) -> None:
    bed, plant = _planted_bed(window)
    view = window.canvas_view
    plant_before, depth = QPointF(plant.pos()), view.command_manager.undo_depth
    bed.setSelected(True)
    view._move_selected_items(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))
    assert plant.pos().x() > plant_before.x()
    assert view.command_manager.undo_depth == depth + 1
    view.command_manager.undo()
    assert plant.pos() == plant_before


def test_a_dragged_plant_relinks_to_the_bed_it_lands_in(window: GardenPlannerApp) -> None:
    """The GUI drop: the drag moved the plant live; the release links it in the
    same undo step as the move."""
    bed, plant = _planted_bed(window)
    other = _bed(window, 1000)
    view = window.canvas_view
    start, depth = QPointF(plant.pos()), view.command_manager.undo_depth
    plant.setSelected(True)
    view._drag_start_positions = {plant: start}
    plant.setPos(start + QPointF(1000, 0))
    view._finalize_drag_move()
    assert plant.parent_bed_id == other.item_id
    assert view.command_manager.undo_depth == depth + 1
    view.command_manager.undo()
    assert plant.parent_bed_id == bed.item_id and plant.pos() == start


def test_a_drill_down_nudge_is_one_step_and_matches_move_object(window: GardenPlannerApp) -> None:
    """#1256: the focused member's arrow-key nudge runs move_object, one undo step."""
    first = RectangleItem(0, 0, 100, 100, layer_id=window.canvas_scene.active_layer.id)
    second = RectangleItem(200, 0, 100, 100, layer_id=window.canvas_scene.active_layer.id)
    view = window.canvas_view
    for item in (first, second):
        window.canvas_scene.addItem(item)
        item.setSelected(True)
    view.group_selected()
    group = first.parentItem()
    assert group is not None
    window.canvas_scene.clearSelection()
    group.setSelected(True)
    view.begin_group_drill_down(first)
    start = QPointF(first.scenePos())
    group_before = QPointF(group.pos())
    depth = view.command_manager.undo_depth
    view._move_selected_items(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
    )
    gui_end = QPointF(first.scenePos())
    assert gui_end.x() > start.x()
    assert group.pos() == group_before, "the group itself did not move"
    assert view.command_manager.undo_depth == depth + 1
    view.command_manager.undo()
    assert first.scenePos() == start

    result = call_op(
        window,
        "move_object",
        item_id=str(first.item_id),
        dx=gui_end.x() - start.x(),
        dy=gui_end.y() - start.y(),
    )
    assert result["action"] == "move"
    assert first.scenePos() == pytest.approx(gui_end, abs=1e-6)
    assert view.command_manager.undo_depth == depth + 1
    view.command_manager.undo()
    assert first.scenePos() == start


def test_the_agent_move_gives_the_same_outcome(window: GardenPlannerApp) -> None:
    bed, plant = _planted_bed(window)
    other = _bed(window, 1000)
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth
    result = call_op(window, "move_object", item_id=str(plant.item_id), dx=1000.0, dy=0.0)
    assert result["bed_membership_changed"] is True
    assert plant.parent_bed_id == other.item_id
    assert manager.undo_depth == depth + 1
    manager.undo()
    assert plant.parent_bed_id == bed.item_id


def test_a_rotated_group_drill_down_drag_is_one_step_and_undo_restores(
    window: GardenPlannerApp,
) -> None:
    """#1256 review: _finish_drill_down_drag maps a parent-frame drag through the
    rotated group to the asked scene delta, pushes ONE undo step, and undo restores."""
    scene = window.canvas_scene
    view = window.canvas_view
    first = RectangleItem(0, 0, 100, 100, layer_id=scene.active_layer.id)
    second = RectangleItem(200, 0, 100, 100, layer_id=scene.active_layer.id)
    for item in (first, second):
        scene.addItem(item)
        item.setSelected(True)
    view.group_selected()
    group = first.parentItem()
    assert group is not None
    group.setRotation(30.0)
    scene.clearSelection()
    group.setSelected(True)
    view.begin_group_drill_down(first)

    start_scene = first.mapToScene(first.boundingRect().center())
    depth = view.command_manager.undo_depth
    view.begin_drill_down_drag(first, start_scene)
    view._move_drill_down_item(start_scene + QPointF(20.0, 10.0))
    view._finish_drill_down_drag()

    end_scene = first.mapToScene(first.boundingRect().center())
    assert end_scene.x() == pytest.approx(start_scene.x() + 20.0, abs=0.01)
    assert end_scene.y() == pytest.approx(start_scene.y() + 10.0, abs=0.01)
    assert view.command_manager.undo_depth == depth + 1
    view.command_manager.undo()
    restored = first.mapToScene(first.boundingRect().center())
    assert restored.x() == pytest.approx(start_scene.x(), abs=0.01)
    assert restored.y() == pytest.approx(start_scene.y(), abs=0.01)


def test_a_refused_lone_object_drag_restores_its_start_and_pushes_nothing(
    window: GardenPlannerApp,
) -> None:
    """#1256 review: a lone FIXED object's drag is refused like move_object, puts
    the object back at its drag start and leaves the undo stack untouched."""
    item = RectangleItem(
        100, 100, 80, 40, layer_id=window.canvas_scene.active_layer.id
    )
    window.canvas_scene.addItem(item)
    call_op(window, "lock_object_position", item_id=str(item.item_id))
    view = window.canvas_view
    start = QPointF(item.pos())
    depth = view.command_manager.undo_depth
    said: list[str] = []
    view.status_message.connect(said.append)
    item.setSelected(True)
    view._drag_start_positions = {item: start}
    item.setPos(start + QPointF(80.0, 0.0))
    view._finalize_drag_move()

    assert item.pos() == start
    assert view.command_manager.undo_depth == depth
    assert said == [view.nudge_refusal_messages()["fixed"]]
    assert not view._drag_start_positions
