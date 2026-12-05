"""#1168 end to end: editing a plant's species through the custom library.

The agent path is ``save_custom_plant`` (the library write, not undoable) followed by
``apply_custom_species`` (one undo step); the GUI path is the Plant Details panel's own
species edit, which runs the same two operations. The equivalence assertion is the
owner's acceptance: the same tomato edit (max spread 60 -> 45) through the panel and
through the agent leaves the same species record, the same footprint and the same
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

    # The GUI path: the same max-spread edit through the Plant Details panel.
    panel = app.plant_database_panel
    panel.set_selected_items([plant_a])
    depth = _depth(app)
    panel.max_spread_spin.setValue(45.0)
    panel._on_field_changed()
    assert plant_a.metadata["plant_species"]["max_spread_cm"] == 45.0
    assert plant_a.radius == pytest.approx(22.5)
    assert _depth(app) == depth + 1, "the panel edit is one undo step"

    # The agent path: save_custom_plant (not undoable) then apply_custom_species.
    async def agent_edit(session: Any) -> None:
        await _ok(session, "save_custom_plant",
                  {"plant_id": body.record_b, "max_spread_cm": 45.0})
        body.depth_before_apply = _depth(app)
        body.applied = await _ok(session, "apply_custom_species",
                                 {"item_id": body.b, "plant_id": body.record_b})
        body.depth_after_apply = _depth(app)
        body.library = await _ok(session, "list_custom_plants")

    _run(app, agent_edit, qtbot)
    assert body.applied["item_id"] == body.b
    assert body.applied["plant_id"] == body.record_b
    assert body.applied["changed_fields"] == ["max_spread_cm"]
    assert body.applied["radius_cm"] == pytest.approx(22.5)
    assert body.depth_after_apply == body.depth_before_apply + 1
    assert plant_b.radius == pytest.approx(22.5)

    # Equivalence: the species record (apart from its library id), the radius and the
    # library record's fields (apart from its id) agree.
    species_a = dict(plant_a.metadata["plant_species"])
    species_b = dict(plant_b.metadata["plant_species"])
    species_a.pop("source_id")
    species_b.pop("source_id")
    assert species_a == species_b
    assert plant_a.radius == pytest.approx(plant_b.radius)

    records = {p["plant_id"]: dict(p["species"]) for p in body.library["plants"]}
    record_a = records[body.record_a]
    record_b = records[body.record_b]
    record_a.pop("source_id")
    record_b.pop("source_id")
    assert record_a == record_b

    # One undo restores the agent-edited plant's species and radius; the library record
    # is deliberately not undone (#559).
    manager = app.canvas_view.command_manager
    manager.undo()
    assert plant_b.metadata["plant_species"]["max_spread_cm"] == 60.0
    assert plant_b.radius == pytest.approx(30.0)
    from open_garden_planner.services import get_plant_library

    stored = {pid: p.to_dict() for pid, p in get_plant_library().get_all_plants()}
    assert stored[body.record_b]["max_spread_cm"] == 45.0
    manager.redo()
    assert plant_b.metadata["plant_species"]["max_spread_cm"] == 45.0
    assert plant_b.radius == pytest.approx(22.5)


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
