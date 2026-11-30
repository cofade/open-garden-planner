"""#816 - the panel's length fields under an imperial profile reach the table.

An imperial field sends centimetres with up to twelve decimals (18 in is
45.72 cm), and at its ends exactly the field's cm limits. The property table
must take every such value: a refusal inside a Qt slot would be a crash path.
"""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtWidgets import QDoubleSpinBox, QLabel

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.unit_preference import UnitProfile, get_unit_preference
from open_garden_planner.core.units import UnitSystem
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from open_garden_planner.ui.panels import PropertiesPanel


@pytest.fixture()
def imperial(qtbot) -> Any:
    preference = get_unit_preference()
    previous = preference.profile
    preference.set_profile(UnitProfile.all(UnitSystem.IMPERIAL))
    yield
    preference.set_profile(previous)


def _spins(panel: PropertiesPanel) -> dict[str, QDoubleSpinBox]:
    form = panel._form_layout
    out = {}
    for i in range(form.rowCount()):
        label = form.itemAt(i, form.ItemRole.LabelRole)
        field = form.itemAt(i, form.ItemRole.FieldRole)
        if label and field and isinstance(label.widget(), QLabel) and isinstance(
            field.widget(), QDoubleSpinBox
        ):
            out[label.widget().text()] = field.widget()
    return out


@pytest.mark.parametrize("kind", ["bed", "container", "house"])
def test_every_length_field_takes_imperial_values_and_its_ends(qtbot, imperial: Any, kind: str) -> None:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene)
    qtbot.addWidget(view)
    item: Any = {
        "bed": lambda: RectangleItem(0, 0, 400, 300, object_type=ObjectType.RAISED_BED),
        "container": lambda: CircleItem(500, 500, 60, object_type=ObjectType.CONTAINER_ROUND),
        "house": lambda: RectangleItem(0, 0, 800, 600, object_type=ObjectType.HOUSE),
    }[kind]()
    scene.addItem(item)
    panel = PropertiesPanel(command_manager=view.command_manager)
    qtbot.addWidget(panel)
    panel.set_selected_items([item])
    spins = _spins(panel)
    imperial_fields = [label for label, spin in spins.items()
                       if getattr(spin, "unit_system", lambda: None)() is UnitSystem.IMPERIAL]
    assert imperial_fields, "the profile reached the panel's length fields"
    for label in imperial_fields:
        for value in (45.72, spins[label].minimum(), spins[label].maximum()):
            spin = _spins(panel)[label]
            spin.setValue(value)  # a refusal here would raise inside the slot
            assert spin.value() == pytest.approx(value)
    if kind == "bed":
        _spins(panel)["Soil depth:"].setValue(45.72)  # 18 in
        assert item.metadata["soil_depth_cm"] == pytest.approx(45.72)
