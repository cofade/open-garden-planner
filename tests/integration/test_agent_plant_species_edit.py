"""#1168 end to end: editing a plant's species through the custom library.

The agent path is ``save_custom_plant`` (the library write, not undoable) followed by
``apply_custom_species`` (one undo step); the GUI path is the Plant Details panel's own
species edit, which runs the same two operations. The equivalence assertion is the
owner's acceptance: a genuine species change through the panel and through the agent
leaves the same species record, the same plant picture, the same footprint and the same
custom-library record. Every library lives under ``tmp_path``
(``tests.library_helpers``); nothing here touches the user's data folder.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.ui.operations.libraries import PLANT_FIELDS
from tests.library_helpers import Libraries, isolate_app_libraries
from tests.library_mcp import depth as _depth
from tests.library_mcp import ok as _ok
from tests.library_mcp import refused as _refused
from tests.library_mcp import run as _run

TOMATO = "Solanum lycopersicum"


@pytest.fixture()
def libs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Libraries:
    return isolate_app_libraries(tmp_path / "app-data", monkeypatch)


@pytest.fixture()
def app(qtbot: Any, monkeypatch: pytest.MonkeyPatch, libs: Libraries) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Discard
    )
    window = GardenPlannerApp()
    qtbot.addWidget(window)
    window.canvas_view.set_snap_enabled(False)
    try:
        yield window
    finally:
        window._stop_agent_api()


def _item(app: GardenPlannerApp, item_id: str) -> Any:
    item = app.canvas_scene.find_item_by_id(UUID(item_id))
    assert item is not None, item_id
    return item


def _save_fields(record: dict[str, Any], max_spread: float) -> dict[str, Any]:
    """The custom-plant tool's fields for a species record, with one edited max spread."""
    fields = {key: record[key] for key in PLANT_FIELDS if record.get(key) is not None}
    fields["max_spread_cm"] = max_spread
    return fields


async def _plant(session: Any, x: float) -> str:
    made = await _ok(session, "create_object", {
        "object_type": "PERENNIAL", "x": x, "y": 500.0, "radius": 20.0})
    return str(made["item_id"])


async def _tomato_record(session: Any) -> dict[str, Any]:
    """The full species record of a bundled Tomato, as the library would hold it."""
    plant = (await _ok(session, "create_object", {
        "object_type": "PERENNIAL", "x": 1900.0, "y": 500.0, "radius": 20.0,
        "species": "Tomato"}))["item_id"]
    return dict((await _ok(session, "get_plant_details", {"item_id": plant}))["species"])


def test_the_panel_and_the_agent_edit_arrive_at_the_same_species(
    app: GardenPlannerApp, qtbot: Any
) -> None:
    body: Any = SimpleNamespace()

    async def setup(session: Any) -> None:
        body.record = await _tomato_record(session)
        body.a = await _plant(session, 500.0)
        body.b = await _plant(session, 900.0)
        body.record_a = (await _ok(
            session, "save_custom_plant", _save_fields(body.record, 60.0)))["plant_id"]
        body.record_b = (await _ok(
            session, "save_custom_plant", _save_fields(body.record, 60.0)))["plant_id"]
        await _ok(session, "apply_custom_species",
                  {"item_id": body.a, "plant_id": body.record_a})
        await _ok(session, "apply_custom_species",
                  {"item_id": body.b, "plant_id": body.record_b})

    _run(app, setup, qtbot)
    plant_a = _item(app, body.a)
    plant_b = _item(app, body.b)
    assert plant_a.radius == pytest.approx(30.0)
    assert plant_b.radius == pytest.approx(30.0)
    assert plant_a.plant_species == plant_b.plant_species == "Tomato"

    # The GUI path: a genuine species change through the Plant Details panel.
    panel = app.plant_database_panel
    panel.set_selected_items([plant_a])
    depth = _depth(app)
    panel.common_edit.setText("Panel basil")
    panel.scientific_edit.setText("Ocimum panel")
    panel.family_edit.setText("Lamiaceae")
    panel.max_spread_spin.setValue(45.0)
    panel._on_field_changed()
    species_a = plant_a.metadata["plant_species"]
    assert (species_a["common_name"], species_a["scientific_name"],
            species_a["family"]) == ("Panel basil", "Ocimum panel", "Lamiaceae")
    assert plant_a.radius == pytest.approx(22.5)
    from open_garden_planner.ui.plant_species_assignment import species_display_name

    expected_name = species_display_name(plant_a, species_a)
    assert plant_a.plant_species == expected_name != "Tomato", (
        "the picture follows the species"
    )
    assert _depth(app) == depth + 1, "the panel edit is one undo step"

    # The agent path: save the same edited record (not undoable), then apply it.
    edited = dict(plant_b.metadata["plant_species"])
    edited.update({
        "common_name": "Panel basil", "scientific_name": "Ocimum panel",
        "family": "Lamiaceae", "max_spread_cm": 45.0,
    })

    async def agent_edit(session: Any) -> None:
        body.record_b_new = (await _ok(
            session, "save_custom_plant", _save_fields(edited, 45.0)))["plant_id"]
        body.depth_before_apply = _depth(app)
        body.applied = await _ok(
            session, "apply_custom_species",
            {"item_id": body.b, "plant_id": body.record_b_new})
        body.depth_after_apply = _depth(app)
        body.library = await _ok(session, "list_custom_plants")

    _run(app, agent_edit, qtbot)
    assert body.applied["item_id"] == body.b
    assert body.applied["plant_id"] == body.record_b_new
    assert body.applied["changed_fields"] == [
        "scientific_name", "common_name", "family", "max_spread_cm"], body.applied
    assert body.applied["radius_cm"] == pytest.approx(22.5)
    assert body.depth_after_apply == body.depth_before_apply + 1
    assert plant_b.radius == pytest.approx(22.5)
    assert plant_b.plant_species == expected_name

    # Equivalence: the species record (apart from its library id), the species name, the
    # radius and the library record's fields (apart from its id) agree.
    species_a = dict(plant_a.metadata["plant_species"])
    species_b = dict(plant_b.metadata["plant_species"])
    species_a.pop("source_id")
    species_b.pop("source_id")
    assert species_a == species_b
    assert plant_a.plant_species == plant_b.plant_species
    assert plant_a.radius == pytest.approx(plant_b.radius)

    records = {p["plant_id"]: dict(p["species"]) for p in body.library["plants"]}
    record_a = records[body.record_a]
    record_b = records[body.record_b_new]
    record_a.pop("source_id")
    record_b.pop("source_id")
    assert record_a == record_b

    # One undo restores the agent-edited plant's species, NAME and radius; the library
    # record is deliberately not undone (#559).
    manager = app.canvas_view.command_manager
    manager.undo()
    assert plant_b.metadata["plant_species"]["scientific_name"] == "Solanum lycopersicum"
    assert plant_b.metadata["plant_species"]["max_spread_cm"] == 60.0
    assert plant_b.plant_species == "Tomato"
    assert plant_b.radius == pytest.approx(30.0)
    from open_garden_planner.services import get_plant_library

    stored = {pid: p.to_dict() for pid, p in get_plant_library().get_all_plants()}
    assert stored[body.record_b_new]["max_spread_cm"] == 45.0
    manager.redo()
    assert plant_b.metadata["plant_species"]["scientific_name"] == "Ocimum panel"
    assert plant_b.plant_species == expected_name
    assert plant_b.radius == pytest.approx(22.5)


def test_ctrl_k_applies_a_legacy_custom_entry_like_load_custom(
    app: GardenPlannerApp, libs: Libraries, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A legacy library record (no embedded provenance) is still a CUSTOM result.

    The offline catalog stamps the library key, so Ctrl+K routes it through
    ``apply_custom_species`` and produces exactly what Load Custom Plant does (#1168).
    """
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.models.plant_data import PlantSpeciesData
    from open_garden_planner.services.species_catalog import search_offline
    from open_garden_planner.ui.canvas.items import CircleItem
    from open_garden_planner.ui.operations import libraries as libraries_ops

    legacy_id = libs.plants.add_plant(PlantSpeciesData(
        scientific_name="Legacy mint", common_name="Legacy mint", max_spread_cm=80.0))
    stored = libs.plants.get_plant(legacy_id)
    assert stored is not None
    # What a legacy file loads as: no embedded data_source/source_id.
    stored.data_source = ""
    stored.source_id = ""

    matches = search_offline("Legacy", library=libs.plants)
    assert len(matches) == 1, [p.common_name for p in matches]
    result = matches[0]
    assert (result.data_source, result.source_id) == ("custom", legacy_id), (
        "the search result carries the library key"
    )

    def _scene_plant(x: float) -> CircleItem:
        item = CircleItem(x, 500.0, 20.0, object_type=ObjectType.PERENNIAL)
        item.layer_id = app.canvas_scene.active_layer.id
        app.canvas_scene.addItem(item)
        return item

    ctrl_k = _scene_plant(500.0)
    load = _scene_plant(900.0)
    calls: list[dict[str, Any]] = []
    real = libraries_ops.apply_custom_species

    def spy(ctx: Any, **params: Any) -> Any:
        calls.append(params)
        return real(ctx, **params)

    monkeypatch.setattr(libraries_ops, "apply_custom_species", spy)
    depth = _depth(app)

    app._apply_searched_species(ctrl_k, result)
    assert calls and calls[0]["plant_id"] == legacy_id, calls
    assert app.plant_database_panel._apply_species_to_item(load, legacy_id)
    assert [c["plant_id"] for c in calls] == [legacy_id, legacy_id]

    for item in (ctrl_k, load):
        species = item.metadata["plant_species"]
        assert (species["data_source"], species["source_id"]) == ("custom", legacy_id)
        assert item.plant_species == "Legacy mint"
        assert item.radius == pytest.approx(40.0)
    assert ctrl_k.metadata["plant_species"] == load.metadata["plant_species"]
    assert _depth(app) == depth + 2, "one undo step per apply"

    app.canvas_view.command_manager.undo()
    assert "plant_species" not in load.metadata
    assert load.plant_species == ""
    assert load.radius == pytest.approx(20.0)


def test_apply_custom_species_refusals_leave_the_plan_untouched(
    app: GardenPlannerApp, qtbot: Any
) -> None:
    body: Any = SimpleNamespace()

    async def setup(session: Any) -> None:
        body.record = (await _ok(session, "save_custom_plant", {
            "common_name": "Scenario lavender",
            "scientific_name": "Lavandula scenario",
            "max_spread_cm": 80.0,
        }))["plant_id"]
        body.plant = await _plant(session, 500.0)
        body.bed = (await _ok(session, "create_object", {
            "object_type": "RAISED_BED", "x": 900.0, "y": 500.0,
            "width": 200.0, "height": 100.0}))["item_id"]
        layer = (await _ok(session, "create_layer", {"name": "Locked"}))["layer_id"]
        body.locked = await _plant(session, 1400.0)
        await _ok(session, "set_layer_property", {"layer_id": layer, "locked": True})

    _run(app, setup, qtbot)
    depth = _depth(app)

    async def refusals(session: Any) -> None:
        body.before = await _ok(
            session, "get_object", {"item_id": body.plant, "raw": True})
        for args, phrase in (
            ({"item_id": body.plant, "plant_id": "no-such-plant"},
             "No custom plant has the id"),
            ({"item_id": body.bed, "plant_id": body.record},
             "not a plant, so apply_custom_species does not apply"),
            ({"item_id": body.locked, "plant_id": body.record},
             "is on a locked layer"),
        ):
            await _refused(session, "apply_custom_species", args, phrase)
        body.depth_after = _depth(app)
        body.after = await _ok(
            session, "get_object", {"item_id": body.plant, "raw": True})

    _run(app, refusals, qtbot)
    assert body.depth_after == depth
    assert body.after == body.before
