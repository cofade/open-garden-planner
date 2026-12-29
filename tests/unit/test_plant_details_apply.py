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
    ({"target_height_cm": 20000}, "out_of_range"),
    ({"target_spread_cm": "wide"}, "invalid_value"),
    ({"size_observations": "not-a-list"}, "invalid_value"),
    ({"size_observations": [{"date": "2026-04-18"}]}, "invalid_value"),
    ({"size_observations": [{"date": "2026-04-18", "height_cm": 0}]}, "out_of_range"),
    ({"size_observations": [
        {"date": "2026-04-18", "height_cm": 100},
        {"date": "2026-04-18", "spread_cm": 80},
    ]}, "invalid_value"),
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


def test_growth_observations_and_pruning_caps_roundtrip_one_undo(plant: Any) -> None:
    manager = CommandManager()
    cmd = plant_details_command(plant, {
        "planting_date": "2021-11-06",
        "target_height_cm": 300.0,
        "target_spread_cm": 450.0,
        "size_observations": [
            {"date": "2026-04-18", "height_cm": 290.0, "spread_cm": 240.0},
            {"date": "2021-11-06", "height_cm": 170.0, "spread_cm": 100.0},
        ],
    })
    manager.execute(cmd)
    assert manager.undo_depth == 1
    inst = read_plant_details(plant)["instance"]
    assert inst["target_height_cm"] == 300.0
    assert inst["target_spread_cm"] == 450.0
    # Stored sorted chronologically regardless of input order.
    assert [e["date"] for e in inst["size_observations"]] == ["2021-11-06", "2026-04-18"]
    manager.undo()
    assert read_plant_details(plant)["instance"]["size_observations"] is None
    assert read_plant_details(plant)["instance"]["target_height_cm"] is None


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


@pytest.mark.parametrize("checked", [True, False])
def test_both_trait_paths_store_a_repeated_function_once(plant: Any, checked: bool) -> None:
    """The agent's checked path and the GUI's unchecked one (``plant_traits.change_trait``)
    apply the same normalisation: a repeated function is stored once, in first place."""
    from open_garden_planner.ui.object_property_apply import trait_command

    command = trait_command(
        plant, "functions", ["nitrogen_fixer", "pollinator_attractor", "nitrogen_fixer"],
        checked=checked,
    )
    assert command is not None
    command.execute()
    assert plant.metadata["plant_species"]["functions"] == ["nitrogen_fixer", "pollinator_attractor"]


def test_the_unchecked_trait_path_leaves_other_fields_alone(plant: Any) -> None:
    """Only ``functions`` lists are normalised; any other species-snapshot field the GUI
    writes unchecked is stored as given."""
    from open_garden_planner.ui.object_property_apply import trait_command

    command = trait_command(plant, "sun_requirement", "full_shade", checked=False)
    assert command is not None
    command.execute()
    assert plant.metadata["plant_species"]["sun_requirement"] == "full_shade"


def test_strict_observation_validation_rejects_iso_week_dates_and_huge_ints(plant: Any) -> None:
    """Regression pins (#1309 review): reject '2026-W01-1' and 10**400 with PropertyRefused."""
    with pytest.raises(PropertyRefused) as week_err:
        plant_details_command(
            plant,
            {"size_observations": [{"date": "2026-W01-1", "height_cm": 100.0}]},
        )
    assert week_err.value.code == "invalid_value"

    with pytest.raises(PropertyRefused) as huge_obs_err:
        plant_details_command(
            plant,
            {"size_observations": [{"date": "2026-04-18", "height_cm": 10**400}]},
        )
    assert huge_obs_err.value.code == "out_of_range"

    with pytest.raises(PropertyRefused) as huge_cur_err:
        plant_details_command(plant, {"current_height_cm": 10**400})
    assert huge_cur_err.value.code == "out_of_range"


def test_observations_and_legacy_current_never_contradict_at_planting_date(plant: Any) -> None:
    """Writing size_observations on planting_date syncs legacy current_spread_cm."""
    plant.metadata["plant_instance"] = {
        "planting_date": "2021-11-06",
        "current_spread_cm": 100.0,
    }
    cmd = plant_details_command(
        plant,
        {
            "size_observations": [
                {"date": "2021-11-06", "spread_cm": 40.0},
                {"date": "2026-04-18", "spread_cm": 180.0},
            ]
        },
    )
    cmd.execute()
    inst = read_plant_details(plant)["instance"]
    assert inst["current_spread_cm"] == 40.0
    assert inst["size_observations"][0]["spread_cm"] == 40.0
