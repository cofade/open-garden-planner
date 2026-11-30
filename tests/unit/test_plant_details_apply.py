"""#816 - plant details as one request (``ui/plant_details_apply.py``)."""

from __future__ import annotations

from typing import Any

import pytest

from open_garden_planner.core.commands import CommandManager, CompoundCommand
from open_garden_planner.core.object_properties import PropertyRefused
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from open_garden_planner.ui.plant_details_apply import (
    plant_details_command,
    plant_instance_command,
    read_plant_details,
)


@pytest.fixture()
def plant(qtbot) -> Any:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    item = CircleItem(500, 500, 60, object_type=ObjectType.SHRUB,
                      metadata={"plant_species": {"common_name": "Lavender"},
                                "plant_instance": {"notes": "old"}})
    scene.addItem(item)
    item._test_scene = scene  # keep the scene alive
    return item


def test_instance_dates_and_traits_are_one_undo_step(plant: Any) -> None:
    manager = CommandManager()
    before = read_plant_details(plant)
    command = plant_details_command(plant, {
        "variety_cultivar": "Hidcote", "current_height_cm": 40, "notes": "",
        "custom_fields": {"bed": "north"}, "planting_date": "2026-04-01",
        "removal_date": "2026-10-01", "permaculture_layer": "shrub",
        "functions": ["pollinator_attractor"],
    })
    assert isinstance(command, CompoundCommand)
    manager.execute(command)
    assert manager.undo_depth == 1
    details = read_plant_details(plant)
    assert details["instance"]["variety_cultivar"] == "Hidcote"
    assert details["instance"]["current_height_cm"] == 40.0
    assert details["instance"]["notes"] is None, "an empty value removes the key"
    assert details["dates"] == {"planting_date": "2026-04-01", "removal_date": "2026-10-01"}
    assert details["traits"] == {"permaculture_layer": "shrub", "functions": ["pollinator_attractor"]}
    manager.undo()
    # a trait's undo writes the default it read ("unknown", []) - the trait
    # command's existing rule; the instance, dates and traits read as before
    restored = read_plant_details(plant)
    assert {k: restored[k] for k in ("instance", "dates", "traits")} == {
        k: before[k] for k in ("instance", "dates", "traits")}
    manager.redo()
    assert read_plant_details(plant) == details


@pytest.mark.parametrize(("values", "code"), [
    ({"colour": "red"}, "unknown_property"),
    ({"current_height_cm": -1}, "out_of_range"),
    ({"current_height_cm": True}, "invalid_value"),
    ({"custom_fields": {"a": 1}}, "invalid_value"),
    ({"planting_date": "April"}, "invalid_value"),
    ({"planting_date": "2026-05-01", "removal_date": "2026-04-01"}, "invalid_value"),
    ({"permaculture_layer": "attic"}, "invalid_value"),
    ({"functions": "dye"}, "invalid_value"),
    ({"notes": "old"}, "unchanged"),
    ({}, "no_properties"),
])
def test_a_refusal_changes_nothing(plant: Any, values: dict[str, Any], code: str) -> None:
    before = read_plant_details(plant)
    with pytest.raises(PropertyRefused) as refused:
        plant_details_command(plant, {"variety_cultivar": "X", **values} if code not in (
            "unchanged", "no_properties") else values)
    assert refused.value.code == code
    assert read_plant_details(plant) == before


def test_only_a_plant_has_details(qtbot) -> None:
    bed = RectangleItem(0, 0, 100, 100, object_type=ObjectType.RAISED_BED)
    with pytest.raises(PropertyRefused) as refused:
        plant_details_command(bed, {"notes": "x"})
    assert refused.value.code == "not_applicable"


def test_the_panels_single_field_edit(plant: Any) -> None:
    assert plant_instance_command(plant, "notes", "old") is None
    command = plant_instance_command(plant, "notes", None)
    assert command is not None
    command.execute()
    assert "notes" not in plant.metadata["plant_instance"]
