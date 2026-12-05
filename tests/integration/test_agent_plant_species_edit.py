"""#1168 end to end: a placed plant's species fields and a custom-library species.

The tool paths run over a real MCP client against a production-wired
``GardenPlannerApp``; the GUI path drives the Plant Details panel in the same app. The
equivalence assertion is the issue's acceptance: a max-spread edit through the tool and
through the panel leaves the same species dict and the same footprint, each as ONE undo
step. Every library lives under ``tmp_path`` (``tests.library_helpers``): nothing here
touches the user's data folder.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from tests.library_helpers import Libraries, isolate_app_libraries
from tests.library_mcp import depth as _depth
from tests.library_mcp import ok as _ok
from tests.library_mcp import refused as _refused
from tests.library_mcp import run as _run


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


def test_the_tool_and_the_panel_edit_the_same_species_fields(
    app: GardenPlannerApp, qtbot: Any
) -> None:
    async def body(session: Any) -> None:
        for name in ("tool_tree", "panel_tree"):
            made = await _ok(session, "create_object", {
                "object_type": "TREE", "x": 800.0 if name == "tool_tree" else 1600.0,
                "y": 600.0, "radius": 80.0})
            body.ids[name] = made["item_id"]  # type: ignore[attr-defined]
            # create_object keeps its explicit radius; set_species makes the footprint
            # follow the species' mature spread, as a gallery-dropped plant's does.
            await _ok(session, "set_species", {
                "item_id": made["item_id"], "species": "Apple Tree"})
        body.depth = _depth(app)  # type: ignore[attr-defined]
        body.result = await _ok(session, "set_plant_species_fields", {  # type: ignore[attr-defined]
            "item_id": body.ids["tool_tree"],  # type: ignore[attr-defined]
            "fields": {"max_spread_cm": 45.0}})

    body.ids = {}  # type: ignore[attr-defined]
    _run(app, body, qtbot)  # type: ignore[arg-type]

    tool_tree = _item(app, body.ids["tool_tree"])  # type: ignore[attr-defined]
    panel_tree = _item(app, body.ids["panel_tree"])  # type: ignore[attr-defined]
    result = body.result  # type: ignore[attr-defined]
    assert result["changed_fields"] == ["max_spread_cm"]
    assert result["custom_plant_detail"] == "created"
    assert tool_tree.radius == pytest.approx(22.5)
    assert tool_tree.metadata["plant_species"]["max_spread_cm"] == 45.0
    assert _depth(app) == body.depth + 1  # type: ignore[attr-defined]

    # The tool's edit is ONE undo step: it restores the dict and the footprint.
    manager = app.canvas_view.command_manager
    manager.undo()
    assert tool_tree.metadata["plant_species"]["max_spread_cm"] != 45.0
    assert tool_tree.radius != pytest.approx(22.5)
    manager.redo()
    assert tool_tree.metadata["plant_species"]["max_spread_cm"] == 45.0
    assert tool_tree.radius == pytest.approx(22.5)

    # The GUI path: the same edit through the Plant Details panel's widget. Its species
    # dict is the same apart from the library id it was saved under.
    panel = app.plant_database_panel
    panel.set_selected_items([panel_tree])
    depth = _depth(app)
    panel.max_spread_spin.setValue(45.0)
    panel._on_field_changed()

    assert panel_tree.metadata["plant_species"]["max_spread_cm"] == 45.0
    assert panel_tree.radius == pytest.approx(22.5)
    for key in ("scientific_name", "common_name", "family", "max_spread_cm",
                "data_source"):
        assert tool_tree.metadata["plant_species"][key] == (
            panel_tree.metadata["plant_species"][key]), key
    assert _depth(app) == depth + 1, "the panel edit is one undo step"

    manager.undo()
    assert panel_tree.metadata["plant_species"]["max_spread_cm"] != 45.0
    assert panel_tree.radius != pytest.approx(22.5)


def test_apply_custom_species_keeps_the_id_and_is_one_undo_step(
    app: GardenPlannerApp, qtbot: Any
) -> None:
    async def body(session: Any) -> None:
        body.custom = (await _ok(session, "save_custom_plant", {  # type: ignore[attr-defined]
            "common_name": "Scenario lavender",
            "scientific_name": "Lavandula scenario",
            "max_spread_cm": 80.0,
        }))["plant_id"]
        body.plant = (await _ok(session, "create_object", {  # type: ignore[attr-defined]
            "object_type": "PERENNIAL", "x": 500.0, "y": 500.0, "radius": 50.0,
            "species": "Tomato"}))["item_id"]
        body.depth = _depth(app)  # type: ignore[attr-defined]
        body.result = await _ok(session, "apply_custom_species", {  # type: ignore[attr-defined]
            "item_id": body.plant, "plant_id": body.custom})  # type: ignore[attr-defined]
        body.undo_depth_after = _depth(app)  # type: ignore[attr-defined]
        body.undone = await _ok(session, "undo")  # type: ignore[attr-defined]
        body.species_after_undo = (await _ok(  # type: ignore[attr-defined]
            session, "get_plant_details", {"item_id": body.plant}))["species"]  # type: ignore[attr-defined]
        body.library_after_undo = await _ok(session, "list_custom_plants")  # type: ignore[attr-defined]
        body.depth_after_undo = _depth(app)  # type: ignore[attr-defined]
        await _refused(session, "apply_custom_species", {
            "item_id": body.plant, "plant_id": "no-such-plant"},  # type: ignore[attr-defined]
            "No custom plant has the id")

    _run(app, body, qtbot)  # type: ignore[arg-type]

    result = body.result  # type: ignore[attr-defined]
    assert result["action"] == "apply_custom_species"
    assert result["item_id"] == body.plant  # type: ignore[attr-defined]
    assert result["plant_id"] == body.custom  # type: ignore[attr-defined]
    assert body.undo_depth_after == body.depth + 1  # type: ignore[attr-defined]
    assert body.species_after_undo["scientific_name"] == "Solanum lycopersicum"  # type: ignore[attr-defined]
    assert body.depth_after_undo == body.depth  # type: ignore[attr-defined]
    assert body.custom in {p["plant_id"] for p in body.library_after_undo["plants"]}  # type: ignore[attr-defined]

    plant = _item(app, body.plant)  # type: ignore[attr-defined]
    manager = app.canvas_view.command_manager
    manager.redo()
    assert str(plant.item_id) == body.plant  # type: ignore[attr-defined]
    assert plant.metadata["plant_species"]["scientific_name"] == "Lavandula scenario"
    assert plant.radius == pytest.approx(40.0)
