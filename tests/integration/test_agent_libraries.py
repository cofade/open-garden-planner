"""The libraries outside the plan through a real MCP client and the GUI paths (#822).

Plant lists and favourites, the seed inventory and the custom plants are app-wide: no tool
here is an undo step, and a change an agent makes must be visible in the panel, the tab or
the dialog that shows it, without a restart. Each GUI action reaches its store through the
operation the tool runs. Every store lives under ``tmp_path``
(``tests/library_helpers.isolate_app_libraries``): nothing here reads or writes the
user's data folder.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtWidgets import QDialog, QFileDialog, QInputDialog, QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.operations import OPERATIONS
from open_garden_planner.models.seed_inventory import SeedPacket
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


# -- plant lists ------------------------------------------------------------------------


def test_plant_list_tools_end_to_end_and_the_panel_follows(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any
) -> None:
    panel = app.plant_lists_panel
    depth = _depth(app)

    async def body(session: Any) -> None:
        made = await _ok(session, "create_plant_list", {"name": "Summer", "description": "warm"})
        list_id = made["list_id"]
        assert made["undoable"] is False
        other = (await _ok(session, "create_plant_list", {"name": "Winter"}))["list_id"]
        plant = (await _ok(session, "create_object", {
            "object_type": "PERENNIAL", "x": 500.0, "y": 500.0, "radius": 20.0,
            "species": "Tomato"}))["item_id"]
        by_plant = await _ok(session, "add_plant_list_entry",
                             {"list_id": list_id, "item_id": plant, "note": "from the plan"})
        await _ok(session, "add_plant_list_entry", {"list_id": list_id, "species_key": "basil"})
        shown = {pl["list_id"]: pl for pl in (await _ok(session, "list_plant_lists"))["lists"]}
        assert [e["note"] for e in shown[list_id]["entries"]] == ["from the plan", ""]
        await _ok(session, "update_plant_list_entry", {
            "list_id": list_id, "entry_id": by_plant["entry_id"], "note": "ripe",
            "move_to_list_id": other})
        exported = await _ok(session, "export_plant_list", {"list_id": other})
        imported = await _ok(session, "import_plant_list", {"json_text": exported["json_text"]})
        assert imported["list_id"] not in (list_id, other)
        await _ok(session, "set_favorite", {"species_key": "tomato", "favorite": True})
        await _refused(session, "set_favorite", {"species_key": "tomato", "favorite": True},
                       "already a favourite")
        await _ok(session, "rename_plant_list", {"list_id": list_id, "name": "Autumn"})
        await _ok(session, "remove_plant_list_entry", {"list_id": other,
                                                       "entry_id": by_plant["entry_id"]})
        await _ok(session, "delete_plant_list", {"list_id": imported["list_id"]})

    _run(app, body, qtbot)
    names = {pl.name for pl in libs.plant_lists.all_lists()}
    assert {"Autumn", "Winter"} <= names and "Summer" not in names
    assert libs.plant_lists.is_favorite("tomato")
    assert _depth(app) == depth + 1, "only create_object pushed a step"
    # the panel shows what the agent made, without a restart
    assert panel._list_combo.findText("Autumn") >= 0 and panel._list_combo.findText("Winter") >= 0
    # and the file on disk holds it
    saved = json.loads(libs.plant_lists.path.read_text(encoding="utf-8"))
    assert "Autumn" in json.dumps(saved)


def test_a_favourite_set_by_an_agent_shows_on_the_open_details_star(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any
) -> None:
    from open_garden_planner.models.plant_data import PlantSpeciesData

    panel = app.plant_database_panel
    panel._current_plant_data = PlantSpeciesData(
        scientific_name="Solanum lycopersicum", common_name="Tomato", source_id="")

    async def body(session: Any) -> None:
        await _ok(session, "set_favorite",
                  {"species_key": "solanum lycopersicum", "favorite": True})

    _run(app, body, qtbot)
    assert panel._favorite_btn.text() == "⭐"


def test_the_plant_lists_panel_runs_the_operations(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any, monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    panel = app.plant_lists_panel
    answers = iter([("Herbs", True), ("Spices", True)])
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_k: next(answers))
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *_a, **_k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *_a, **_k: None)

    panel._on_new_list()
    herbs = panel._current_list_id
    assert libs.plant_lists.get_list(herbs).name == "Herbs"
    panel._on_rename_list()
    assert libs.plant_lists.get_list(herbs).name == "Spices"

    # export to a file, import it again
    target = tmp_path / "export.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(target), ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(target), ""))
    panel._on_export_list()
    assert json.loads(target.read_text(encoding="utf-8"))["list"]["name"] == "Spices"
    panel._on_import_list()
    assert libs.plant_lists.get_list(panel._current_list_id).name == "Spices (1)"
    panel._on_delete_list()
    assert panel._current_list_id == "favorites"


def test_the_import_tool_refuses_a_text_over_its_own_limit_and_the_panel_does_not(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any
) -> None:
    from open_garden_planner.agent_api.tools.libraries import MCP_IMPORT_MAX_CHARS as tool_limit
    from open_garden_planner.ui.operations.libraries import MAX_IMPORT_CHARS as panel_limit

    assert tool_limit < panel_limit
    before = [pl.id for pl in libs.plant_lists.all_lists()]

    async def body(session: Any) -> None:
        await _refused(session, "import_plant_list", {"json_text": "x" * (tool_limit + 1)},
                       f"over {tool_limit} characters")

    _run(app, body, qtbot)
    assert [pl.id for pl in libs.plant_lists.all_lists()] == before


def test_the_plant_lists_panel_entry_actions_use_the_operations(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import CircleItem

    panel = app.plant_lists_panel
    scene = app.canvas_scene
    item = CircleItem(center_x=400, center_y=400, radius=20, object_type=ObjectType.PERENNIAL)
    item.metadata["plant_species"] = {"scientific_name": "Ocimum basilicum",
                                      "common_name": "Basil"}
    scene.addItem(item)
    item.setSelected(True)
    monkeypatch.setattr(QMessageBox, "information", lambda *_a, **_k: None)

    panel._on_add_selected_from_canvas()
    entries = libs.plant_lists.get_list("favorites").entries
    assert [e.species.common_name for e in entries] == ["Basil"]
    panel._on_add_selected_from_canvas()  # again: the entry is refreshed, not duplicated
    assert len(libs.plant_lists.get_list("favorites").entries) == 1
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_k: ("sow in May", True))
    panel._on_edit_entry_note(entries[0])
    assert libs.plant_lists.get_list("favorites").entries[0].note == "sow in May"
    item.metadata["plant_species"]["family"] = "Lamiaceae"
    panel._on_update_entry_from_plan(entries[0], item)
    assert libs.plant_lists.get_list("favorites").entries[0].species.family == "Lamiaceae"


# -- seed inventory ---------------------------------------------------------------------


def test_seed_packets_an_agent_saves_are_in_the_open_tab(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any
) -> None:
    view = app.seed_inventory_view
    assert view._model.rowCount() == 0
    depth = _depth(app)
    seen: dict[str, Any] = {}

    async def body(session: Any) -> None:
        made = await _ok(session, "save_seed_packet", {
            "species_name": "Tomato", "variety": "Cherry", "quantity": 25,
            "germination_days_min": 5, "light_germinator": True})
        packet_id = made["packet_id"]
        seen["id"] = packet_id
        await _ok(session, "save_seed_packet", {"packet_id": packet_id, "quantity": 0})
        await _ok(session, "save_seed_packet", {"packet_id": packet_id,
                                                "clear_fields": ["light_germinator"]})
        listed = (await _ok(session, "list_seed_packets"))["packets"]
        seen["listed"] = listed

    _run(app, body, qtbot)
    assert view._model.rowCount() == 1, "the tab shows the packet without a restart"
    packet = libs.seeds.get(seen["id"])
    assert (packet.quantity, packet.light_germinator, packet.germination_days_min) == (0.0, None, 5)
    assert seen["listed"][0]["variety"] == "Cherry"
    assert _depth(app) == depth, "no seed packet call is an undo step"

    async def delete(session: Any) -> None:
        await _ok(session, "delete_seed_packet", {"packet_id": seen["id"]})
        await _refused(session, "delete_seed_packet", {"packet_id": seen["id"]},
                       "No seed packet has the id")

    _run(app, delete, qtbot)
    assert view._model.rowCount() == 0 and view._empty_label.isHidden() is False


def test_the_seed_tab_buttons_run_the_operations(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.views import seed_inventory_view as module

    view = app.seed_inventory_view
    made = SeedPacket(species_name="Pea", variety="Kelvedon", quantity=50, purchase_year=2025,
                      germination_days_min=7, stratification_days=None)

    class Dialog:
        packet = made

        def __init__(self, packet: SeedPacket | None = None, parent: Any = None) -> None:
            self.packet = Dialog.packet  # what the user typed, new or edited

        def exec(self) -> int:
            return int(QDialog.DialogCode.Accepted)

        def get_packet(self) -> SeedPacket:
            return self.packet

    monkeypatch.setattr(module, "SeedPacketEditDialog", Dialog)
    view._on_add()
    stored = libs.seeds.all()
    assert [(p.species_name, p.variety, p.quantity) for p in stored] == [("Pea", "Kelvedon", 50.0)]
    packet_id = stored[0].id
    assert packet_id != made.id, "the store gives a new packet its own id"
    # edit through the dialog: the fields it does not show stay
    libs.seeds.add(SeedPacket(**{**stored[0].__dict__, "photo_path": "p.png",
                                 "species_id": "pisum sativum"}))
    Dialog.packet = SeedPacket(id=packet_id, species_name="Pea", variety="Meteor", quantity=10,
                               purchase_year=2025)
    view._table.selectRow(0)
    view._on_edit()
    edited = libs.seeds.get(packet_id)
    assert (edited.variety, edited.quantity, edited.germination_days_min) == ("Meteor", 10.0, None)
    assert (edited.photo_path, edited.species_id) == ("p.png", "pisum sativum")
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    view._table.selectRow(0)
    view._on_mark_used()
    assert libs.seeds.get(packet_id).quantity == 0.0
    view._table.selectRow(0)
    view._on_delete()
    assert libs.seeds.get(packet_id) is None and view._model.rowCount() == 0


def test_deleting_a_packet_leaves_a_linked_plant_with_a_stale_link(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any
) -> None:
    from open_garden_planner.models.plant_data import PlantSpeciesData

    seen: dict[str, Any] = {}

    async def body(session: Any) -> None:
        seen["packet"] = (await _ok(session, "save_seed_packet",
                                    {"species_name": "Carrot"}))["packet_id"]
        seen["plant"] = (await _ok(session, "create_object", {
            "object_type": "PERENNIAL", "x": 500.0, "y": 500.0, "radius": 20.0,
            "species": "Carrot"}))["item_id"]

    _run(app, body, qtbot)
    from uuid import UUID

    item = app.canvas_scene.find_item_by_id(UUID(seen["plant"]))
    item.metadata.setdefault("plant_instance", {})["seed_packet_id"] = seen["packet"]

    async def delete(session: Any) -> None:
        seen["result"] = await _ok(session, "delete_seed_packet", {"packet_id": seen["packet"]})

    _run(app, delete, qtbot)
    assert "1 plant(s)" in seen["result"]["detail"]
    assert item.metadata["plant_instance"]["seed_packet_id"] == seen["packet"], "the link is kept"
    panel = app.plant_database_panel
    panel._populate_seed_packet_combo(
        PlantSpeciesData(scientific_name="Daucus carota", common_name="Carrot"),
        item.metadata["plant_instance"])
    assert panel.seed_packet_combo.currentData() is None, "the panel shows 'No packet linked'"


# -- custom plants ----------------------------------------------------------------------


def test_custom_plants_an_agent_saves_reach_an_open_dialog(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any
) -> None:
    from open_garden_planner.ui.dialogs.custom_plants_dialog import CustomPlantsDialog

    dialog = CustomPlantsDialog()
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.table.rowCount() == 0
    seen: dict[str, Any] = {}

    async def body(session: Any) -> None:
        seen["id"] = (await _ok(session, "save_custom_plant", {
            "common_name": "Lemon thyme", "scientific_name": "Thymus citriodorus",
            "max_height_cm": 30, "functions": ["pest_deterrent"],
            "sun_requirement": "full_sun"}))["plant_id"]

    _run(app, body, qtbot)
    assert dialog.table.rowCount() == 1, "the open dialog shows the new plant"
    assert dialog.table.item(0, 0).text() == "Lemon thyme"
    dialog.table.selectRow(0)
    assert dialog.selected_plant_id == seen["id"]

    async def change(session: Any) -> None:
        await _ok(session, "save_custom_plant", {"plant_id": seen["id"], "common_name": "Thyme"})

    _run(app, change, qtbot)
    assert dialog.table.item(0, 0).text() == "Thyme"
    assert dialog.selected_plant_id == seen["id"], "the selection survives the reload"

    async def delete(session: Any) -> None:
        await _ok(session, "delete_custom_plant", {"plant_id": seen["id"]})

    _run(app, delete, qtbot)
    assert dialog.table.rowCount() == 0


def test_the_custom_plants_dialog_runs_the_operations(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.dialogs.custom_plants_dialog import CustomPlantsDialog

    dialog = CustomPlantsDialog()
    qtbot.addWidget(dialog)
    dialog._on_create_new()
    assert libs.plants.get_all_plants() == [], "the creation is staged until OK"
    assert dialog.table.rowCount() == 1
    dialog.accept()
    plants = libs.plants.get_all_plants()
    assert len(plants) == 1 and plants[0][1].data_source == "custom"

    dialog = CustomPlantsDialog()
    qtbot.addWidget(dialog)
    assert dialog.table.rowCount() == 1
    dialog.table.selectRow(0)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    dialog._on_delete()
    assert len(libs.plants.get_all_plants()) == 1, "the deletion is staged until OK"
    dialog.accept()
    assert libs.plants.get_all_plants() == [] and dialog.table.rowCount() == 0


def test_the_details_panel_saves_a_custom_plant_through_the_operation(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any
) -> None:
    """A bundled/online species edited in the Plant Details panel becomes a custom plant
    (``save_custom_plant``, trusted); a second edit updates it in place."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.models.plant_data import PlantSpeciesData
    from open_garden_planner.ui.canvas.items import CircleItem
    from open_garden_planner.ui.panels.plant_database_panel import PlantDatabasePanel

    panel = PlantDatabasePanel()
    qtbot.addWidget(panel)
    tree = CircleItem(center_x=0, center_y=0, radius=20, object_type=ObjectType.TREE, name="T")
    tree.metadata["plant_species"] = PlantSpeciesData(
        scientific_name="Juglans regia", common_name="Walnut").to_dict()
    panel.set_selected_items([tree])
    panel.family_edit.setText("Juglandaceae")
    panel.family_edit.editingFinished.emit()
    plants = libs.plants.get_all_plants()
    assert [(p.scientific_name, p.family, p.data_source) for _, p in plants] == [
        ("Juglans regia", "Juglandaceae", "custom")]
    plant_id = plants[0][0]
    assert libs.plants.stored_record(plant_id)["family"] == "Juglandaceae"
    panel.family_edit.setText("Juglandaceae X")
    panel.family_edit.editingFinished.emit()
    assert len(libs.plants.get_all_plants()) == 1, "the second edit updates, it does not add"
    assert libs.plants.get_plant(plant_id).family == "Juglandaceae X"


def test_deleting_a_custom_plant_keeps_a_placed_copy_and_a_plan_load_restores_it(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any
) -> None:
    from uuid import UUID

    seen: dict[str, Any] = {}

    async def body(session: Any) -> None:
        seen["id"] = (await _ok(session, "save_custom_plant",
                                {"common_name": "Placed thyme"}))["plant_id"]
        seen["plant"] = (await _ok(session, "create_object", {
            "object_type": "PERENNIAL", "x": 500.0, "y": 500.0, "radius": 20.0,
            "species": "Tomato"}))["item_id"]

    _run(app, body, qtbot)
    item = app.canvas_scene.find_item_by_id(UUID(seen["plant"]))
    item.metadata["plant_species"] = libs.plants.get_plant(seen["id"]).to_dict()

    async def delete(session: Any) -> None:
        await _ok(session, "delete_custom_plant", {"plant_id": seen["id"]})

    _run(app, delete, qtbot)
    assert libs.plants.get_plant(seen["id"]) is None
    assert item.metadata["plant_species"]["common_name"] == "Placed thyme"
    # opening a plan that carries the plant puts its copy back (what the tool says)
    app._project_manager._sync_custom_plants(app.canvas_scene)
    assert libs.plants.get_plant(seen["id"]) is not None


# -- the contract of the whole set ------------------------------------------------------


def test_every_write_says_it_is_not_an_undo_step_and_none_names_a_disk_path(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any
) -> None:
    seen: dict[str, Any] = {}

    async def body(session: Any) -> None:
        tools = {t.name: t for t in (await session.list_tools()).tools}
        seen["tools"] = tools
        made = await _ok(session, "create_plant_list", {"name": "X"})
        packet = await _ok(session, "save_seed_packet", {"species_name": "Pea"})
        plant = await _ok(session, "save_custom_plant", {"common_name": "Y"})
        seen["results"] = [made, packet, plant,
                           await _ok(session, "list_plant_lists"),
                           await _ok(session, "list_seed_packets"),
                           await _ok(session, "list_custom_plants")]

    _run(app, body, qtbot)
    app_data = {name for name, spec in OPERATIONS.items()
                if spec.effect == "app_data" and spec.domain == "libraries"}
    assert len(app_data) == 13  # 12 from #822 and #767's import_library
    for name in app_data:
        description = seen["tools"][name].description
        assert "NOT an undo step" in description or "not an undo step" in description.lower(), name
        assert seen["tools"][name].annotations.readOnlyHint is False
    text = json.dumps(seen["results"])
    assert str(libs.root) not in text and "custom_plants.json" not in text


def test_a_repeat_of_every_idempotent_library_tool_changes_nothing_more(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any
) -> None:
    """The ``idempotent`` declarations of the library tools, run twice against the real app
    (the shared hint test compares plan state, which these tools do not touch)."""

    async def state(session: Any) -> Any:
        return [await _ok(session, name) for name in
                ("list_plant_lists", "list_seed_packets", "list_custom_plants")]

    async def body(session: Any) -> None:
        a = (await _ok(session, "create_plant_list", {"name": "A"}))["list_id"]
        b = (await _ok(session, "create_plant_list", {"name": "B"}))["list_id"]
        packet = (await _ok(session, "save_seed_packet", {"species_name": "Pea"}))["packet_id"]
        plant = (await _ok(session, "save_custom_plant", {"common_name": "Z"}))["plant_id"]
        entry = (await _ok(session, "add_plant_list_entry",
                           {"list_id": a, "species_key": "tomato"}))["entry_id"]
        entry2 = (await _ok(session, "add_plant_list_entry",
                            {"list_id": a, "species_key": "basil"}))["entry_id"]
        cases = [
            ("add_plant_list_entry", {"list_id": b, "species_key": "tomato", "note": "n"}),
            ("update_plant_list_entry", {"list_id": a, "entry_id": entry, "move_to_list_id": b}),
            ("update_plant_list_entry", {"list_id": a, "entry_id": entry2, "note": "x"}),
            ("remove_plant_list_entry", {"list_id": b, "entry_id": entry}),
            ("set_favorite", {"species_key": "tomato", "favorite": True}),
            ("rename_plant_list", {"list_id": a, "name": "A2"}),
            ("delete_seed_packet", {"packet_id": packet}),
            ("delete_custom_plant", {"plant_id": plant}),
            ("delete_plant_list", {"list_id": b}),
        ]
        for name, args in cases:
            await _ok(session, name, args)
            after_first = await state(session)
            repeat = await session.call_tool(name, args)  # a refusal is "no change"
            assert await state(session) == after_first, f"{name} is not idempotent"
            del repeat

    _run(app, body, qtbot)


def test_a_custom_plant_is_a_species_key_for_lists_favourites_and_guilds_but_not_set_species(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any
) -> None:
    """What the tool descriptions say about where a custom plant id works."""
    seen: dict[str, Any] = {}

    async def body(session: Any) -> None:
        plant_id = (await _ok(session, "save_custom_plant", {
            "common_name": "Probe fern", "scientific_name": "Probeus fernus",
            "functions": ["nitrogen_fixer"], "max_height_cm": 80, "max_spread_cm": 60}))["plant_id"]
        listed = (await _ok(session, "create_plant_list", {"name": "Ferns"}))["list_id"]
        await _ok(session, "add_plant_list_entry", {"list_id": listed, "species_key": plant_id})
        await _ok(session, "set_favorite", {"species_key": plant_id, "favorite": True})
        tree = (await _ok(session, "create_object", {
            "object_type": "PERENNIAL", "x": 500.0, "y": 500.0, "radius": 20.0,
            "species": "Tomato"}))["item_id"]
        await _refused(session, "set_species", {
            "item_id": tree, "species": plant_id, "apply_database_size": True},
            "in the bundled database")
        made = await _ok(session, "insert_guild", {
            "template_id": "apple-guild", "name": "Ferns", "x": 1500.0, "y": 1500.0,
            "selections": {"nitrogen_fixer": plant_id}})
        seen["members"] = made["item_ids"]
        seen["id"] = plant_id

    _run(app, body, qtbot)
    from open_garden_planner.ui.operations.guilds import list_guilds

    guild = list_guilds(app._agent_host.op_context)["guilds"][0]
    assert seen["id"] in {m["species_key"] for m in guild["members"]}
    assert libs.plant_lists.is_favorite(seen["id"])


# -- the library widgets write in the app's context -------------------------


def test_a_custom_plant_made_in_the_details_panel_refreshes_an_open_library_dialog(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any
) -> None:
    """The Plant Details panel wrote through a bare context, so its write ran
    none of the app's refresh hooks and an open Manage Custom Plants dialog kept its old
    rows. It now runs in the app's context."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import CircleItem
    from open_garden_planner.ui.dialogs.custom_plants_dialog import CustomPlantsDialog

    plant = CircleItem(center_x=400.0, center_y=400.0, radius=20.0, object_type=ObjectType.TREE)
    app.canvas_scene.addItem(plant)
    panel = app.plant_database_panel
    panel._current_plant_item = plant
    dialog = CustomPlantsDialog(app)
    qtbot.addWidget(dialog)
    dialog.show()
    before = dialog.table.rowCount()

    panel._on_create_custom_plant()

    assert len(libs.plants.get_all_plants()) == before + 1
    assert dialog.table.rowCount() == before + 1, "the open dialog was not refreshed"
    dialog.done(0)


def test_a_library_widget_outside_the_app_gets_its_own_store_first(qtbot: Any) -> None:
    """The overlay: the widget's own store wins, the app's hooks run when there is an app,
    and a widget built on its own gets hooks that do nothing."""
    from PyQt6.QtWidgets import QWidget

    from open_garden_planner.ui.operations.context import library_context

    store = object()
    alone = QWidget()
    qtbot.addWidget(alone)
    context = library_context(alone, plant_list_store=store)
    assert context.plant_list_store is store
    context.refresh_custom_plants()  # no app: nothing to refresh, nothing raised
    context.refresh_seed_inventory()
