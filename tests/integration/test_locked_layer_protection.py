"""A locked layer protects what a bed carries and what a paste restores (#1174).

Fable's three live cases, through the GUI: the arrow-key nudge and a mouse drag of a bed
that holds a plant on a locked layer are refused, the Delete key with "delete plants" is
refused, and Ctrl+V from a locked original layer is refused. Each shows its translated
status text and changes nothing (positions, plan, undo depth).
"""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtTest import QTest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.models.layer import Layer
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from open_garden_planner.ui.operations.editing import copy_objects


@pytest.fixture
def canvas(qtbot: Any) -> CanvasView:
    scene = CanvasScene(width_cm=3000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    view.set_object_snap_enabled(False)
    return view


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


def _select(canvas: CanvasView, *items: Any) -> None:
    canvas.scene().clearSelection()
    for item in items:
        item.setSelected(True)


def _status(canvas: CanvasView) -> list[str]:
    said: list[str] = []
    canvas.status_message.connect(said.append)
    return said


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
    depth = canvas.command_manager.undo_depth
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
