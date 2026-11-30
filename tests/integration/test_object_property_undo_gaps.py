"""#816 - five canvas edits that bypassed the undo stack are one undo step each.

Show/Hide Grid in a bed's menu, Edit Label (in place), Show Area in a shape's
menu, and editing a text note or a callout in place wrote the item directly: the
edit was not undoable and did not mark the plan modified. Each now takes its
command from the property table (``ui/object_property_apply``), so one Ctrl+Z
restores it. A placement's first typing stays part of the placement (#827/#909):
a new note is one undo step, and an empty one leaves none. A colour dialog the
user cancels pushes no undo entry.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QGraphicsSceneContextMenuEvent, QLabel, QMenu

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import (
    CalloutItem,
    CircleItem,
    EllipseItem,
    PolygonItem,
    RectangleItem,
    TextItem,
)
from open_garden_planner.ui.panels import PropertiesPanel
from open_garden_planner.ui.panels.properties_panel import ColorButton


@pytest.fixture()
def canvas(qtbot) -> CanvasView:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    return view


def _choose(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    """Make the next ``QMenu.exec`` return the action labelled ``text``."""

    def fake_exec(menu: QMenu, *_args: Any, **_kwargs: Any) -> Any:
        for action in menu.actions():
            if action.text() == text:
                return action
        raise AssertionError(f"the menu has no {text!r}")

    monkeypatch.setattr(QMenu, "exec", fake_exec)


def _open_menu(item: Any) -> None:
    event = MagicMock(spec=QGraphicsSceneContextMenuEvent)
    event.screenPos.return_value = QPoint(0, 0)
    item.contextMenuEvent(event)


def test_show_grid_in_a_beds_menu_is_one_undo_step(canvas: CanvasView, monkeypatch) -> None:
    bed = RectangleItem(100, 100, 400, 300, object_type=ObjectType.RAISED_BED)
    canvas.scene().addItem(bed)
    manager = canvas.command_manager
    depth = manager.undo_depth
    _choose(monkeypatch, "Show Grid")

    _open_menu(bed)

    assert bed.grid_enabled is True
    assert manager.undo_depth == depth + 1
    assert manager.undo_description == "Change grid"
    manager.undo()
    assert bed.grid_enabled is False


SHAPES = [
    lambda: RectangleItem(100, 100, 400, 300),
    lambda: PolygonItem([QPointF(0, 0), QPointF(300, 0), QPointF(300, 200)]),
    lambda: EllipseItem(100, 100, 300, 200),
    lambda: CircleItem(500, 500, 80),
]


@pytest.mark.parametrize("factory", SHAPES, ids=["rectangle", "polygon", "ellipse", "circle"])
def test_show_area_in_a_shapes_menu_is_one_undo_step(
    canvas: CanvasView, monkeypatch, factory: Any
) -> None:
    item = factory()
    canvas.scene().addItem(item)
    manager = canvas.command_manager
    depth = manager.undo_depth
    _choose(monkeypatch, "Show Area")

    _open_menu(item)

    assert item.area_label_visible is True
    assert manager.undo_depth == depth + 1
    assert manager.undo_description == "Change area label visibility"
    manager.undo()
    assert item.area_label_visible is False
    manager.redo()
    assert item.area_label_visible is True


def test_edit_label_in_place_is_one_undo_step(canvas: CanvasView) -> None:
    bed = RectangleItem(100, 100, 400, 300, object_type=ObjectType.RAISED_BED, name="Old")
    canvas.scene().addItem(bed)
    manager = canvas.command_manager
    depth = manager.undo_depth

    bed.start_label_edit()
    bed._edit_label_item.setPlainText("  New  ")
    bed._finish_label_edit()

    assert bed.name == "New"
    assert manager.undo_depth == depth + 1
    assert manager.undo_description == "Change name"
    manager.undo()
    assert bed.name == "Old"


def test_an_unchanged_label_edit_is_no_undo_step(canvas: CanvasView) -> None:
    bed = RectangleItem(100, 100, 400, 300, object_type=ObjectType.RAISED_BED, name="Old")
    canvas.scene().addItem(bed)
    depth = canvas.command_manager.undo_depth
    bed.start_label_edit()
    bed._finish_label_edit()
    assert canvas.command_manager.undo_depth == depth


@pytest.mark.parametrize("kind", ["text", "callout"])
def test_editing_a_placed_note_in_place_is_one_undo_step(canvas: CanvasView, kind: str) -> None:
    item: Any = (TextItem(200, 200, content="Hello") if kind == "text"
                 else CalloutItem(QPointF(0, 0), QPointF(80, -60), content="Hello"))
    canvas.scene().addItem(item)
    manager = canvas.command_manager
    depth = manager.undo_depth

    item.start_editing()
    document = item.document() if kind == "text" else item._text_child.document()
    document.setPlainText("Goodbye")
    item.finish_editing()

    assert item.content == "Goodbye"
    assert manager.undo_depth == depth + 1
    assert manager.undo_description == "Change text content"
    manager.undo()
    assert item.content == "Hello"
    manager.redo()
    assert item.content == "Goodbye"


@pytest.mark.parametrize("tool_kind", ["TEXT", "CALLOUT"])
def test_a_new_note_is_still_one_undo_step_and_an_empty_one_none(
    canvas: CanvasView, qtbot, tool_kind: str
) -> None:
    """The placement's own typing is not a second step (#827/#909)."""
    from open_garden_planner.core.tools import ToolType

    manager = canvas.command_manager
    canvas.set_active_tool(getattr(ToolType, tool_kind))
    tool = canvas.tool_manager.active_tool
    depth = manager.undo_depth

    def place(at: QPointF) -> Any:
        before = set(canvas.scene().items())
        press = MagicMock()
        press.button.return_value = Qt.MouseButton.LeftButton
        tool.mouse_press(press, at)
        if tool_kind == "CALLOUT":
            tool.mouse_move(press, at + QPointF(120, -90))
            tool.mouse_release(press, at + QPointF(120, -90))
        new = [i for i in canvas.scene().items() if i not in before
               and isinstance(i, (TextItem, CalloutItem))]
        assert len(new) == 1
        return new[0]

    note = place(QPointF(300, 300))
    document = note.document() if tool_kind == "TEXT" else note._text_child.document()
    document.setPlainText("Typed")
    tool.cancel()  # ends the placement, as a tool switch or the next click does
    assert note.content == "Typed"
    assert manager.undo_depth == depth + 1, "the note and its text are one step"

    place(QPointF(900, 900))
    tool.cancel()  # nothing typed
    assert manager.undo_depth == depth + 1, "an empty note leaves no step"


def test_a_cancelled_colour_dialog_pushes_no_undo_entry(canvas: CanvasView, qtbot) -> None:
    panel = PropertiesPanel(command_manager=canvas.command_manager)
    qtbot.addWidget(panel)
    item = RectangleItem(100, 100, 400, 300)
    canvas.scene().addItem(item)
    panel.set_selected_items([item])
    form = panel._form_layout
    buttons = {}
    for i in range(form.rowCount()):
        label = form.itemAt(i, form.ItemRole.LabelRole)
        field = form.itemAt(i, form.ItemRole.FieldRole)
        if label and field and isinstance(label.widget(), QLabel):
            buttons[label.widget().text()] = field.widget()
    depth = canvas.command_manager.undo_depth
    for label in ("Fill Color:", "Stroke Color:"):
        button = buttons[label]
        assert isinstance(button, ColorButton)
        # the dialog was cancelled: the button keeps the colour it showed
        panel._on_color_changed(item, "fill_color" if label.startswith("Fill") else "stroke_color",
                                button)
    assert canvas.command_manager.undo_depth == depth
    button = buttons["Fill Color:"]
    button.set_color(QColor(1, 2, 3))
    panel._on_color_changed(item, "fill_color", button)
    assert canvas.command_manager.undo_depth == depth + 1


def test_a_double_click_on_a_note_being_placed_keeps_it_one_step(canvas: CanvasView) -> None:
    from open_garden_planner.core.tools import ToolType

    manager = canvas.command_manager
    canvas.set_active_tool(ToolType.TEXT)
    tool = canvas.tool_manager.active_tool
    depth = manager.undo_depth
    press = MagicMock()
    press.button.return_value = Qt.MouseButton.LeftButton
    tool.mouse_press(press, QPointF(300, 300))
    note = next(i for i in canvas.scene().items() if isinstance(i, TextItem))
    note.start_editing()  # what a double-click on the note being typed calls
    note.document().setPlainText("Typed")
    tool.cancel()
    assert manager.undo_depth == depth + 1, "the placement stays the one step"
