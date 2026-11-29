"""The gravel colour row, driven through the real Properties panel (#1046, FR-TEX-06).

An area filled with gravel and a gravel path both offer the four presets; a choice is one
undo step, undo gives the previous colour back with the combo on "Custom", and the colour
survives a save and reload with the very same pixels, at the usual zoom and above 100 %
(where the detail tile and its hue-keeping path paint).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import QComboBox

from open_garden_planner.core import ProjectManager
from open_garden_planner.core.commands import CommandManager
from open_garden_planner.core.fill_patterns import FillPattern
from open_garden_planner.core.object_types import ObjectType, PathFenceStyle
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items import PolylineItem, RectangleItem
from open_garden_planner.ui.panels.properties_panel import PropertiesPanel

RUST = QColor("#96593b")
TAN = QColor("#ad967a")
PLAN_GREY = QColor("#708090")


def _combo(panel: PropertiesPanel) -> QComboBox:
    combo = panel.findChild(QComboBox, "gravel_color_combo")
    assert combo is not None
    return combo


def _pick(combo: QComboBox, key: str) -> None:
    combo.setCurrentIndex(combo.findData(key))


@pytest.fixture()
def driveway(qtbot):
    scene = CanvasScene(2000, 1500)
    scene.set_command_manager(CommandManager())
    item = RectangleItem(100, 100, 600, 400, ObjectType.DRIVEWAY, fill_pattern=FillPattern.GRAVEL)
    item.fill_color = PLAN_GREY
    scene.addItem(item)
    return scene, item


def test_choosing_rust_is_one_undo_step_and_undo_restores_custom(qtbot, driveway) -> None:
    scene, item = driveway
    manager = scene.get_command_manager()
    panel = PropertiesPanel(manager)
    qtbot.addWidget(panel)
    panel.set_selected_items([item])
    combo = _combo(panel)
    assert combo.isVisibleTo(panel) and combo.currentData() is None  # a plan grey reads "Custom"

    depth = manager.undo_depth
    _pick(combo, "rust")
    assert item.fill_color.name() == RUST.name()
    assert manager.undo_depth == depth + 1  # exactly one step

    manager.undo()
    panel.set_selected_items([item])  # the main window re-presents the selection after an undo
    assert item.fill_color.name() == PLAN_GREY.name()
    assert manager.undo_depth == depth
    assert _combo(panel).currentData() is None  # back on Custom
    manager.redo()
    assert item.fill_color.name() == RUST.name()


def test_the_row_is_hidden_for_other_patterns(qtbot) -> None:
    scene = CanvasScene(2000, 1500)
    scene.set_command_manager(CommandManager())
    item = RectangleItem(100, 100, 600, 400, ObjectType.DRIVEWAY, fill_pattern=FillPattern.CONCRETE)
    scene.addItem(item)
    panel = PropertiesPanel(scene.get_command_manager())
    qtbot.addWidget(panel)
    panel.set_selected_items([item])
    combo = panel.findChild(QComboBox, "gravel_color_combo")
    assert combo is None or not combo.isVisibleTo(panel)


def test_a_gravel_path_gets_the_presets_on_its_stroke_colour(qtbot) -> None:
    scene = CanvasScene(2000, 1500)
    scene.set_command_manager(CommandManager())
    path = PolylineItem([QPointF(100, 100), QPointF(900, 300)], ObjectType.PATH,
                        path_fence_style=PathFenceStyle.GRAVEL_PATH)
    scene.addItem(path)
    manager = scene.get_command_manager()
    panel = PropertiesPanel(manager)
    qtbot.addWidget(panel)
    panel.set_selected_items([path])
    combo = _combo(panel)
    assert combo.isVisibleTo(panel)
    depth = manager.undo_depth
    _pick(combo, "tan")
    assert path.stroke_color.name() == TAN.name()
    assert manager.undo_depth == depth + 1
    manager.undo()
    assert path.stroke_color.name() != TAN.name()


def test_a_plain_path_style_has_no_gravel_row(qtbot) -> None:
    scene = CanvasScene(2000, 1500)
    scene.set_command_manager(CommandManager())
    path = PolylineItem([QPointF(100, 100), QPointF(900, 300)], ObjectType.PATH,
                        path_fence_style=PathFenceStyle.NONE)
    scene.addItem(path)
    panel = PropertiesPanel(scene.get_command_manager())
    qtbot.addWidget(panel)
    panel.set_selected_items([path])
    combo = panel.findChild(QComboBox, "gravel_color_combo")
    assert combo is None or not combo.isVisibleTo(panel)


def _render(scene: CanvasScene, zoom: float) -> np.ndarray:
    """The plan region around the driveway as pixels, painted at ``zoom`` device px per cm."""
    image = QImage(480, 320, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    scene.render(painter, QRectF(0, 0, 480, 320), QRectF(150, 150, 480 / zoom, 320 / zoom))
    painter.end()
    ptr = image.constBits().asstring(image.sizeInBytes())
    return np.frombuffer(ptr, dtype=np.uint8).reshape(image.height(), image.bytesPerLine() // 4, 4).copy()


@pytest.mark.parametrize("zoom", [0.4, 1.0, 3.0], ids=["zoomed-out", "100pct", "above-100pct"])
def test_the_colour_survives_save_and_reload_pixel_for_pixel(qtbot, driveway, tmp_path: Path, zoom) -> None:
    scene, item = driveway
    panel = PropertiesPanel(scene.get_command_manager())
    qtbot.addWidget(panel)
    panel.set_selected_items([item])
    _pick(_combo(panel), "rust")
    before = _render(scene, zoom)

    plan = tmp_path / "gravel.ogp"
    ProjectManager().save(scene, plan)
    reloaded = CanvasScene(2000, 1500)
    ProjectManager().load(reloaded, plan)
    again = next(i for i in reloaded.items() if getattr(i, "object_type", None) == ObjectType.DRIVEWAY)
    assert again.fill_color.name() == RUST.name()
    assert again.fill_pattern == FillPattern.GRAVEL
    assert np.array_equal(before, _render(reloaded, zoom))
