# ruff: noqa: ARG005 - every gesture row takes (panel, item) whether it reads the item or not
"""#816 - every Properties-panel property edit is one undo step, byte for byte.

A characterisation of the panel's property gestures, written BEFORE the panel was
switched to the shared property table (``core/object_properties.py`` and its one
applicator, ``ui/object_property_apply.py``): for each gesture it pins the undo
entry's text, that the gesture is exactly one undo step, the value after the edit,
after one undo and after one redo. The switch-over must leave every row green and
unedited; the rows are what "without changing behaviour" means.

The gestures are driven through the panel's real widgets where a widget can be
driven without a modal dialog, and through the handler the widget calls where it
cannot (a colour button opens ``QColorDialog``; the test sets the button's colour
and calls the handler the button's ``clicked`` reaches).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QLabel, QLineEdit

from open_garden_planner.core.fill_patterns import FillPattern
from open_garden_planner.core.object_types import ObjectType, PathFenceStyle, StrokeStyle
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import (
    CircleItem,
    PolylineItem,
    RectangleItem,
)
from open_garden_planner.ui.canvas.items.text_item import TextItem
from open_garden_planner.ui.panels import PropertiesPanel
from open_garden_planner.ui.panels.properties_panel import ColorButton


@pytest.fixture()
def canvas(qtbot) -> CanvasView:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    return view


@pytest.fixture()
def panel(qtbot, canvas: CanvasView) -> PropertiesPanel:
    p = PropertiesPanel(command_manager=canvas.command_manager)
    qtbot.addWidget(p)
    return p


def _field(panel: PropertiesPanel, label_text: str) -> Any:
    """The field of the form row whose label reads exactly ``label_text``."""
    form = panel._form_layout
    for i in range(form.rowCount()):
        label_item = form.itemAt(i, form.ItemRole.LabelRole)
        field_item = form.itemAt(i, form.ItemRole.FieldRole)
        if label_item is None or field_item is None:
            continue
        widget = label_item.widget()
        if isinstance(widget, QLabel) and widget.text() == label_text:
            return field_item.widget() or field_item.layout()
    raise AssertionError(f"no form row {label_text!r}")


def _rgba(color: QColor) -> tuple[int, int, int, int]:
    return (color.red(), color.green(), color.blue(), color.alpha())


def _make(kind: str, canvas: CanvasView) -> Any:
    scene = canvas.scene()
    if kind == "bed":
        item: Any = RectangleItem(100.0, 100.0, 400.0, 300.0, object_type=ObjectType.RAISED_BED)
    elif kind == "rect":
        item = RectangleItem(100.0, 100.0, 400.0, 300.0, object_type=ObjectType.GENERIC_RECTANGLE)
    elif kind == "container":
        item = CircleItem(800.0, 800.0, 60.0, object_type=ObjectType.CONTAINER_ROUND)
    elif kind == "house":
        item = RectangleItem(100.0, 100.0, 800.0, 600.0, object_type=ObjectType.HOUSE)
    elif kind == "tree":
        item = CircleItem(500.0, 500.0, 80.0, object_type=ObjectType.TREE)
    elif kind == "line":
        item = PolylineItem(
            [QPointF(0.0, 0.0), QPointF(300.0, 0.0), QPointF(300.0, 200.0)],
            object_type=ObjectType.PATH,
        )
    elif kind == "text":
        item = TextItem(200.0, 200.0, content="Hello")
    else:  # pragma: no cover - a typo in a row
        raise AssertionError(kind)
    scene.addItem(item)
    return item


def _set_color(panel: PropertiesPanel, label: str, handler: Callable[..., None], *args: Any) -> None:
    button = _field(panel, label)
    assert isinstance(button, ColorButton)
    button.set_color(QColor(12, 34, 56))
    handler(*args, button)


def _spin(panel: PropertiesPanel, label: str, value: float) -> None:
    spin = _field(panel, label)
    assert isinstance(spin, QDoubleSpinBox)
    spin.setValue(value)


def _combo(panel: PropertiesPanel, label: str, data: Any) -> None:
    combo = _field(panel, label)
    assert isinstance(combo, QComboBox)
    index = combo.findData(data)
    assert index >= 0, f"{label} has no entry {data!r}"
    combo.setCurrentIndex(index)


def _check(panel: PropertiesPanel, label: str, checked: bool) -> None:
    box = _field(panel, label)
    assert isinstance(box, QCheckBox)
    box.setChecked(checked)


def _name(panel: PropertiesPanel, text: str) -> None:
    edit = _field(panel, "Name:")
    assert isinstance(edit, QLineEdit)
    edit.setText(text)
    edit.editingFinished.emit()


def _text_content(panel: PropertiesPanel, item: TextItem, text: str) -> None:
    edit = _field(panel, "Content:")
    edit.setPlainText(text)
    panel._on_text_content_commit(item, edit)


# (row id, item kind, gesture(panel, item), read(item), expected undo entry)
GESTURES: list[tuple[str, str, Callable[[PropertiesPanel, Any], None], Callable[[Any], Any], str]] = [
    ("name", "bed", lambda p, it: _name(p, "North"), lambda it: it.name, "Change name"),
    ("label_visible", "bed", lambda p, it: _check(p, "Label:", not it.label_visible),
     lambda it: it.label_visible, "Change label visibility"),
    ("fill_color", "rect",
     lambda p, it: _set_color(p, "Fill Color:", p._on_color_changed, it, "fill_color"),
     lambda it: (_rgba(it.fill_color), _rgba(it.brush().color())), "Change fill color"),
    ("fill_pattern", "rect", lambda p, it: _combo(p, "Fill Pattern:", FillPattern.GRASS),
     lambda it: (it.fill_pattern, it.brush().style()), "Change fill pattern"),
    ("fill_transform", "rect", lambda p, it: _spin(p, "Pattern Angle:", 30.0),
     lambda it: it.fill_transform, "Change fill pattern transform"),
    ("stroke_color", "rect",
     lambda p, it: _set_color(p, "Stroke Color:", p._on_color_changed, it, "stroke_color"),
     lambda it: (_rgba(it.stroke_color), _rgba(it.pen().color())), "Change stroke color"),
    ("stroke_width", "rect", lambda p, it: _spin(p, "Stroke Width:", 7.5),
     lambda it: (it.stroke_width, it.pen().widthF()), "Change stroke width"),
    ("stroke_style", "rect", lambda p, it: _combo(p, "Stroke Style:", StrokeStyle.DASHED),
     lambda it: (it.stroke_style, it.pen().style()), "Change stroke style"),
    ("line_stroke_width", "line", lambda p, it: _spin(p, "Stroke Width:", 120.0),
     lambda it: (it.stroke_width, it.pen().widthF()), "Change stroke width"),
    ("path_fence_style", "line", lambda p, it: _combo(p, "Style:", PathFenceStyle.GRAVEL_PATH),
     lambda it: (it.path_fence_style, it.stroke_width, _rgba(it.pen().color())),
     "Change path/fence style"),
    ("grid_enabled", "bed", lambda p, it: _check(p, "Grid:", True),
     lambda it: it.grid_enabled, "Change grid"),
    ("grid_spacing", "bed", lambda p, it: _spin(p, "Spacing:", 45.0),
     lambda it: it.grid_spacing, "Change grid spacing"),
    ("soil_depth", "bed", lambda p, it: _spin(p, "Soil depth:", 45.0),
     lambda it: it.metadata.get("soil_depth_cm", "absent"), "Change soil depth"),
    ("raised_bed_frame_material", "bed", lambda p, it: _combo(p, "Frame Material:", "CORTEN"),
     lambda it: it.metadata.get("raised_bed_frame_material", "absent"),
     "Change raised bed frame material"),
    ("bed_fill_transform", "bed", lambda p, it: _spin(p, "Pattern Angle:", 30.0),
     lambda it: it.fill_transform.angle_deg, "Change fill pattern transform"),
    ("container_material", "container", lambda p, it: _combo(p, "Material:", "metal"),
     lambda it: it.metadata.get("container_material", "absent"), "Change container material"),
    ("container_drainage", "container", lambda p, it: _check(p, "Drainage:", False),
     lambda it: it.metadata.get("container_drainage", "absent"), "Change container drainage"),
    ("container_height", "container", lambda p, it: _spin(p, "Height:", 55.0),
     lambda it: it.metadata.get("container_height_cm", "absent"), "Change container height"),
    ("container_volume", "container", lambda p, it: _spin(p, "Soil volume:", 12.5),
     lambda it: it.metadata.get("container_soil_volume_l", "absent"),
     "Change container soil volume"),
    ("object_height", "bed", lambda p, it: _spin(p, "Object height:", 80.0),
     lambda it: it.metadata.get("object_height_cm", "absent"), "Change object height"),
    ("roof_style", "house", lambda p, it: _combo(p, "Roof style:", "hip"),
     lambda it: it.metadata.get("roof_style", "absent"), "Change roof style"),
    ("roof_pitch", "house", lambda p, it: _spin(p, "Roof pitch:", 40.0),
     lambda it: it.metadata.get("roof_pitch_deg", "absent"), "Change roof pitch"),
    ("roof_overhang", "house", lambda p, it: _spin(p, "Roof overhang:", 30.0),
     lambda it: it.metadata.get("roof_overhang_cm", "absent"), "Change roof overhang"),
    ("windows_lit", "house", lambda p, it: _check(p, "Windows:", True),
     lambda it: it.metadata.get("windows_lit_at_night", "absent"),
     "Change windows lit at night"),
    ("spacing_radius", "tree", lambda p, it: _spin(p, "Spacing radius:", 65.0),
     lambda it: it.spacing_radius_cm, "Change spacing radius"),
    ("frost_protection", "tree",
     lambda p, it: _field(p, "Frost protection:").setCheckState(Qt.CheckState.Checked),
     lambda it: it.frost_protection_needed, "Change frost protection"),
    ("text_content", "text", lambda p, it: _text_content(p, it, "Goodbye"),
     lambda it: it.content, "Change text content"),
    ("font_size", "text", lambda p, it: _spin(p, "Size:", 30.0),
     lambda it: it.font_size, "Change font size"),
    ("bold", "text", lambda p, it: _check_text_style(p, "Bold"),
     lambda it: it.bold, "Change bold"),
    ("italic", "text", lambda p, it: _check_text_style(p, "Italic"),
     lambda it: it.italic, "Change italic"),
    ("text_color", "text",
     lambda p, it: _set_color(p, "Color:", p._on_text_color_changed, it),
     lambda it: _rgba(it.text_color), "Change text color"),
]


def _check_text_style(panel: PropertiesPanel, text: str) -> None:
    row = _field(panel, "Style:")
    for i in range(row.count()):
        widget = row.itemAt(i).widget()
        if isinstance(widget, QCheckBox) and widget.text() == text:
            widget.setChecked(not widget.isChecked())
            return
    raise AssertionError(f"no {text} checkbox")


@pytest.mark.parametrize(
    ("kind", "gesture", "read", "description"),
    [row[1:] for row in GESTURES],
    ids=[row[0] for row in GESTURES],
)
def test_a_panel_property_edit_is_one_undo_step(
    canvas: CanvasView,
    panel: PropertiesPanel,
    kind: str,
    gesture: Callable[[PropertiesPanel, Any], None],
    read: Callable[[Any], Any],
    description: str,
) -> None:
    item = _make(kind, canvas)
    panel.set_selected_items([item])
    manager = canvas.command_manager
    before = read(item)
    depth = manager.undo_depth

    gesture(panel, item)
    after = read(item)

    assert after != before, "the gesture changed the property"
    assert manager.undo_depth == depth + 1, "the gesture is exactly one undo step"
    assert manager.undo_description == description

    manager.undo()
    assert read(item) == before, "one undo puts the old value back"
    manager.redo()
    assert read(item) == after, "one redo puts the new value back"
