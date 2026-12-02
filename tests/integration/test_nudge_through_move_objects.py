"""The arrow-key nudge of a top-level selection runs ``move_objects`` (#826 group B).

The GUI's own keywords keep what the nudge always did: a selected journal pin moves with
the rest, a selected background image (it has no object id) rides along by the same
offset, a locked-in-place object is skipped, and a move the canvas edge cancels says
nothing. Each nudge is ONE undo step.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QKeyEvent

from open_garden_planner.core.commands import CreateItemCommand
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import BackgroundImageItem, RectangleItem
from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem


@pytest.fixture
def view(qtbot: Any) -> CanvasView:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    canvas = CanvasView(scene=scene)
    qtbot.addWidget(canvas)
    canvas.set_snap_enabled(False)
    return canvas


def _right(view: CanvasView) -> None:
    view._move_selected_items(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
    )


def _rect(view: CanvasView, x: float, y: float) -> RectangleItem:
    item = RectangleItem(x, y, 200.0, 100.0, object_type=ObjectType.GENERIC_RECTANGLE)
    view.command_manager.execute(CreateItemCommand(view.scene(), item, "rectangle"))
    return item


def test_a_background_image_rides_with_the_selection_in_one_step(
    view: CanvasView, tmp_path: Path
) -> None:
    png = tmp_path / "bg.png"
    image = QImage(20, 10, QImage.Format.Format_RGB32)
    image.fill(QColor("green"))
    assert image.save(str(png))
    background = BackgroundImageItem(str(png))
    view.scene().addItem(background)
    rect = _rect(view, 1000.0, 1000.0)
    bg_before, rect_before = QPointF(background.pos()), QPointF(rect.pos())
    depth = view.command_manager.undo_depth
    view.scene().clearSelection()
    background.setSelected(True)
    rect.setSelected(True)

    _right(view)

    step = view.grid_size
    assert background.pos() == bg_before + QPointF(step, 0.0)
    assert rect.pos() == rect_before + QPointF(step, 0.0)
    assert view.command_manager.undo_depth == depth + 1
    view.command_manager.undo()
    assert background.pos() == bg_before and rect.pos() == rect_before


def test_a_lone_background_image_is_nudged(view: CanvasView, tmp_path: Path) -> None:
    png = tmp_path / "bg.png"
    image = QImage(20, 10, QImage.Format.Format_RGB32)
    image.fill(QColor("green"))
    assert image.save(str(png))
    background = BackgroundImageItem(str(png))
    view.scene().addItem(background)
    before = QPointF(background.pos())
    view.scene().clearSelection()
    background.setSelected(True)

    _right(view)

    assert background.pos() == before + QPointF(view.grid_size, 0.0)
    assert view.command_manager.undo_depth == 1


def test_a_journal_pin_is_nudged(view: CanvasView) -> None:
    pin = JournalPinItem(1500.0, 1500.0, note_id="n1")
    view.scene().addItem(pin)
    before = QPointF(pin.pos())
    view.scene().clearSelection()
    pin.setSelected(True)

    _right(view)

    assert pin.pos() == before + QPointF(view.grid_size, 0.0)
    assert view.command_manager.undo_depth == 1


def test_a_nudge_into_the_canvas_edge_is_silent(view: CanvasView) -> None:
    rect = _rect(view, 4800.0, 1000.0)
    view.scene().clearSelection()
    rect.setSelected(True)
    said: list[str] = []
    view.status_message.connect(said.append)
    for _ in range(3):
        _right(view)
    edge = QPointF(rect.pos())
    depth = view.command_manager.undo_depth
    _right(view)
    assert rect.pos() == edge
    assert view.command_manager.undo_depth == depth
    assert said == []
