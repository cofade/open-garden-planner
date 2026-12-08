"""Mulch end to end (§8.10): drawn with its tool, undone, saved and loaded, recoloured
from the Properties panel's mulch types (one undo step), exported to PNG and SVG,
and kept by the Agent API's create roster — the whole path a user takes, not the registries."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QMouseEvent
from PyQt6.QtWidgets import QComboBox

from open_garden_planner.core.commands import CommandManager
from open_garden_planner.core.fill_patterns import MULCH_COLORS, FillPattern
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.core.tools import ToolType
from open_garden_planner.services.export_service import ExportService
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import PolygonItem
from open_garden_planner.ui.panels import PropertiesPanel


def _click() -> MagicMock:
    event = MagicMock(spec=QMouseEvent)
    event.button.return_value = Qt.MouseButton.LeftButton
    event.modifiers.return_value = Qt.KeyboardModifier.NoModifier
    return event


def _draw_mulch(canvas: CanvasView) -> PolygonItem:
    canvas.set_active_tool(ToolType.MULCH)
    tool = canvas.tool_manager.active_tool
    for point in (QPointF(200, 100), QPointF(500, 100), QPointF(500, 400), QPointF(200, 400)):
        tool.mouse_press(_click(), point)
    tool.mouse_double_click(_click(), QPointF(200, 400))
    found = [i for i in canvas.scene().items() if isinstance(i, PolygonItem)]
    assert len(found) == 1
    return found[0]


def test_the_mulch_tool_draws_undoes_and_redoes_a_mulch_surface(canvas: CanvasView, qtbot: object) -> None:
    item = _draw_mulch(canvas)
    assert item.object_type is ObjectType.MULCH
    assert item.fill_pattern is FillPattern.MULCH
    assert QColor(item.fill_color).name() == "#7a5234"
    canvas.command_manager.undo()
    assert not [i for i in canvas.scene().items() if isinstance(i, PolygonItem)]
    canvas.command_manager.redo()
    assert len([i for i in canvas.scene().items() if isinstance(i, PolygonItem)]) == 1


def test_mulch_survives_save_and_load_and_keeps_its_type_and_layer(
        canvas: CanvasView, qtbot: object, tmp_path: Path) -> None:
    item = _draw_mulch(canvas)
    layer = item.layer_id
    path = tmp_path / "mulch.ogp"
    ProjectManager().save(canvas.scene(), path)
    loaded = CanvasScene(width_cm=5000, height_cm=3000)
    ProjectManager().load(loaded, path)
    (back,) = [i for i in loaded.items() if isinstance(i, PolygonItem)]
    assert back.object_type is ObjectType.MULCH
    assert back.fill_pattern is FillPattern.MULCH
    assert back.layer_id == layer


def test_the_panel_offers_mulch_types_and_recolours_in_one_undo_step(qtbot: object) -> None:
    scene = CanvasScene(width_cm=2000, height_cm=1500)
    commands = CommandManager()
    scene.set_command_manager(commands)
    item = PolygonItem([QPointF(0, 0), QPointF(300, 0), QPointF(300, 200)], ObjectType.MULCH)
    scene.addItem(item)
    panel = PropertiesPanel(command_manager=commands)
    qtbot.addWidget(panel)
    panel.set_selected_items([item])
    combo = panel.findChild(QComboBox, "mulch_color_combo")
    assert combo is not None and combo.count() == 1 + len(MULCH_COLORS)
    assert combo.isVisibleTo(panel) and combo.currentData() == "bark"
    index = combo.findData("black")
    combo.setCurrentIndex(index)
    combo.activated.emit(index)  # a user choice, not a programmatic refresh
    assert QColor(item.fill_color).name() == QColor("#3a3027").name()
    commands.undo()
    panel.set_selected_items([item])  # the main window re-presents the selection after an undo
    assert QColor(item.fill_color).name() == "#7a5234"
    commands.redo()
    assert QColor(item.fill_color).name() == QColor("#3a3027").name()
    # a gravel item shows no mulch row
    gravel = PolygonItem([QPointF(0, 0), QPointF(300, 0), QPointF(300, 200)], ObjectType.DRIVEWAY)
    panel.set_selected_items([gravel])
    shown = panel.findChild(QComboBox, "mulch_color_combo")
    assert shown is None or not shown.isVisibleTo(panel)


def test_mulch_exports_to_png_and_svg(qtbot: object, tmp_path: Path) -> None:
    scene = CanvasScene(width_cm=2000, height_cm=1400)
    scene.addItem(PolygonItem([QPointF(200, 200), QPointF(900, 200), QPointF(900, 700),
                               QPointF(200, 700)], ObjectType.MULCH, layer_id=scene.layers[0].id))
    out = tmp_path / "mulch.png"
    ExportService.export_to_png(scene, out, dpi=72, output_width_cm=40)
    image = QImage(str(out))
    assert not image.isNull() and image.width() > 50
    assert len({image.pixel(x, y) for x in range(0, image.width(), 5)
                for y in range(0, image.height(), 5)}) > 3


def test_the_svg_export_paints_the_same_mulch_as_the_png(qtbot: object, tmp_path: Path) -> None:
    """The SVG, rasterised on the PNG's grid, matches the PNG: the same mean difference,
    the same mulch tint inside the polygon and the bare page outside it."""
    from tests.integration.test_svg_export_fidelity import (
        MAX_MEAN_DIFFERENCE,
        MAX_SHARE_OFF,
        _colour_at,
        _difference,
        _export_both,
        _near,
    )

    scene = CanvasScene(width_cm=2000, height_cm=1400)
    scene.addItem(PolygonItem([QPointF(200, 200), QPointF(900, 200), QPointF(900, 700),
                               QPointF(200, 700)], ObjectType.MULCH, layer_id=scene.layers[0].id))
    png, svg, text = _export_both(scene, tmp_path, width_cm=40.0)
    mean, share = _difference(png, svg)
    assert mean <= MAX_MEAN_DIFFERENCE and share <= MAX_SHARE_OFF, (mean, share)
    inside, outside = (550.0, 450.0), (1500.0, 1100.0)
    ref_in = _colour_at(png, scene, *inside)
    assert _near(ref_in, _colour_at(svg, scene, *inside), tolerance=32)
    assert not _near(ref_in, _colour_at(png, scene, *outside), tolerance=32)  # the polygon is drawn
    assert _near(_colour_at(png, scene, *outside), _colour_at(svg, scene, *outside))
    assert "<svg" in text


def test_custom_opens_the_picker_commits_an_accepted_colour_and_survives_reopening(
        qtbot: object, tmp_path: Path, monkeypatch) -> None:
    from open_garden_planner.ui.panels import properties_panel as pp

    scene = CanvasScene(width_cm=2000, height_cm=1500)
    commands = CommandManager()
    scene.set_command_manager(commands)
    item = PolygonItem([QPointF(0, 0), QPointF(300, 0), QPointF(300, 200)], ObjectType.MULCH)
    scene.addItem(item)
    panel = PropertiesPanel(command_manager=commands)
    qtbot.addWidget(panel)
    panel.set_selected_items([item])
    combo = panel.findChild(QComboBox, "mulch_color_combo")
    assert combo is not None and combo.currentData() == "bark"

    # cancelled picker: nothing is stored and the combo goes back to Bark
    monkeypatch.setattr(pp.QColorDialog, "exec", lambda _self: 0)
    depth = commands.undo_depth
    combo.setCurrentIndex(combo.findData(None))
    combo.activated.emit(combo.findData(None))
    assert commands.undo_depth == depth
    assert QColor(item.fill_color).name() == "#7a5234" and combo.currentData() == "bark"

    # accepted picker: one undo step, stored, and the combo reads Custom after a refresh
    chosen = QColor("#7b5234")  # one blue-channel step off Bark: a custom colour
    monkeypatch.setattr(pp.QColorDialog, "exec", lambda _self: 1)
    monkeypatch.setattr(pp.QColorDialog, "selectedColor", lambda _self: chosen)
    combo.setCurrentIndex(combo.findData(None))
    combo.activated.emit(combo.findData(None))
    assert commands.undo_depth == depth + 1
    assert QColor(item.fill_color).name() == "#7b5234"
    panel.set_selected_items([item])
    combo = panel.findChild(QComboBox, "mulch_color_combo")
    assert combo.currentData() is None and combo.currentText() == "Custom"

    path = tmp_path / "custom.ogp"
    ProjectManager().save(scene, path)
    loaded = CanvasScene(width_cm=2000, height_cm=1500)
    loaded.set_command_manager(CommandManager())
    ProjectManager().load(loaded, path)
    (back,) = [i for i in loaded.items() if isinstance(i, PolygonItem)]
    assert QColor(back.fill_color).name() == "#7b5234"
    reopened = PropertiesPanel(command_manager=loaded.get_command_manager())
    qtbot.addWidget(reopened)
    reopened.set_selected_items([back])
    reopened_combo = reopened.findChild(QComboBox, "mulch_color_combo")
    assert reopened_combo.currentData() is None

    # a saved custom colour is still reachable: choosing the CURRENT Custom entry
    # (the index does not change) must open the picker (2nd review of #1046)
    opened: list[int] = []
    monkeypatch.setattr(pp.QColorDialog, "exec", lambda _self: opened.append(1) or 0)
    reopened_combo.activated.emit(reopened_combo.currentIndex())
    assert opened == [1]
    assert reopened_combo.currentData() is None and QColor(back.fill_color).name() == "#7b5234"


def test_a_mulch_area_with_corners_on_one_line_is_refused_with_a_message(
        canvas: CanvasView, qtbot: object) -> None:
    messages: list[str] = []
    canvas.status_message.connect(messages.append)
    canvas.set_active_tool(ToolType.MULCH)
    tool = canvas.tool_manager.active_tool
    for point in (QPointF(100, 100), QPointF(300, 100), QPointF(500, 100)):
        tool.mouse_press(_click(), point)
    tool.mouse_double_click(_click(), QPointF(500, 100))
    assert not [i for i in canvas.scene().items() if isinstance(i, PolygonItem)]
    assert any("span both directions" in m for m in messages), messages


def test_the_mulch_tool_refuses_a_locked_active_layer(
        canvas: CanvasView, qtbot: object) -> None:
    """2nd review of #1046: the GUI used to draw onto a locked layer that
    create_object refuses before it builds a command. No item, no undo step."""
    messages: list[str] = []
    canvas.status_message.connect(messages.append)
    canvas.scene().active_layer.locked = True
    depth = canvas.command_manager.undo_depth
    canvas.set_active_tool(ToolType.MULCH)
    tool = canvas.tool_manager.active_tool
    for point in (QPointF(200, 100), QPointF(500, 100), QPointF(500, 400), QPointF(200, 400)):
        tool.mouse_press(_click(), point)
    tool.mouse_double_click(_click(), QPointF(200, 400))
    assert not [i for i in canvas.scene().items() if isinstance(i, PolygonItem)]
    assert canvas.command_manager.undo_depth == depth
    assert any("locked" in m for m in messages), messages
