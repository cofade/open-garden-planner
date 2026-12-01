"""Guild templates and guilds through a real MCP client and the GUI paths (#822).

``insert_guild``, ``add_to_guild`` and ``remove_from_guild`` are one undo step each, the
same step the Insert guild dialog and the right-click entries push; ``save_guild_template``
writes a user file outside the plan. Every library lives under ``tmp_path``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtWidgets import QDialog, QMenu, QMessageBox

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


def _template(**changes: Any) -> dict[str, Any]:
    template: dict[str, Any] = {
        "template_id": "agent-guild", "name": "Agent guild", "centre": "malus domestica",
        "license": "CC0-1.0", "attribution": "test",
        "roles": [{"function": "nitrogen_fixer", "count_min": 2, "ring_radius_cm": 90,
                   "suggested_species": ["phaseolus coccineus"]}],
    }
    template.update(changes)
    return template


def test_guild_tools_end_to_end_each_plan_write_is_one_undo_step(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any
) -> None:
    seen: dict[str, Any] = {}

    async def body(session: Any) -> None:
        templates = (await _ok(session, "list_guild_templates"))["templates"]
        assert {t["template_id"] for t in templates} >= {"apple-guild", "three-sisters-mound"}
        depth0 = _depth(app)
        saved = await _ok(session, "save_guild_template", _template())
        assert saved["template_id"] == "agent-guild" and saved["undoable"] is False
        assert _depth(app) == depth0, "saving a template is not an undo step"
        made = await _ok(session, "insert_guild", {
            "template_id": "agent-guild", "name": "Mine", "x": 1500.0, "y": 1500.0})
        assert _depth(app) == depth0 + 1 and len(made["item_ids"]) == 3
        guilds = (await _ok(session, "list_guilds"))["guilds"]
        assert [g["guild_id"] for g in guilds] == [made["guild_id"]]
        plant = (await _ok(session, "create_object", {
            "object_type": "PERENNIAL", "x": 600.0, "y": 600.0, "radius": 20.0,
            "species": "Tomato"}))["item_id"]
        depth1 = _depth(app)
        await _ok(session, "add_to_guild", {
            "item_id": plant, "guild_id": made["guild_id"], "role": "dye"})
        assert _depth(app) == depth1 + 1
        await _ok(session, "remove_from_guild", {"item_id": made["item_ids"][0]})
        assert _depth(app) == depth1 + 2
        assert (await _ok(session, "list_guilds"))["guilds"] == []
        await _ok(session, "undo")  # the dissolve
        assert len((await _ok(session, "list_guilds"))["guilds"][0]["members"]) == 4
        await _ok(session, "undo")  # the join
        assert len((await _ok(session, "list_guilds"))["guilds"][0]["members"]) == 3
        await _refused(session, "add_to_guild", {
            "item_id": plant, "guild_id": "nope", "role": "dye"}, "No guild in the plan")
        await _refused(session, "save_guild_template", _template(template_id="apple-guild"),
                       "bundled template")
        seen["done"] = True

    _run(app, body, qtbot)
    assert seen["done"]
    assert (libs.guilds.user_dir / "agent-guild.json").is_file()


def test_the_insert_guild_dialog_runs_the_operation_as_one_step(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.dialogs.insert_guild_dialog import InsertGuildDialog
    from open_garden_planner.ui.operations.guilds import list_guilds

    def accept(self: InsertGuildDialog) -> int:
        self.x_spin.setValue(1500)
        self.y_spin.setValue(1500)
        self.insert()
        accepted = self.request is not None
        return int(QDialog.DialogCode.Accepted if accepted else QDialog.DialogCode.Rejected)

    monkeypatch.setattr(InsertGuildDialog, "exec", accept)
    depth = _depth(app)
    app._on_insert_guild()
    ctx = app._agent_host.op_context
    assert _depth(app) == depth + 1
    guilds = list_guilds(ctx)["guilds"]
    assert len(guilds) == 1 and len(guilds[0]["members"]) == 4
    app.canvas_view.command_manager.undo()
    assert list_guilds(ctx)["guilds"] == []


def test_the_right_click_guild_entries_run_the_operations(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui import guild_actions
    from open_garden_planner.ui.canvas.items import CircleItem
    from open_garden_planner.ui.operations.guilds import insert_guild, list_guilds

    ctx = app._agent_host.op_context
    insert_guild(ctx, template_id="apple-guild", name="Orchard", x=1500, y=1500)
    plant = CircleItem(center_x=600, center_y=600, radius=20, object_type=ObjectType.PERENNIAL)
    plant.metadata["plant_species"] = {"scientific_name": "Solanum lycopersicum",
                                       "common_name": "Tomato"}
    app.canvas_scene.addItem(plant)
    view = app.canvas_view
    monkeypatch.setattr(QDialog, "exec", lambda _self: True)  # the dialog's first guild and role
    depth = _depth(app)
    guild_actions.add_to_guild(plant, view)
    assert _depth(app) == depth + 1
    assert plant.metadata["guild"]["role"] == "nitrogen_fixer"
    menu = QMenu()
    guild_actions.build_guild_actions(menu, plant)
    remove = next(a for a in menu.actions() if a.text() == "Remove from guild")
    assert remove.isEnabled()
    remove.trigger()
    assert _depth(app) == depth + 2 and "guild" not in plant.metadata
    guild_actions.add_to_guild(plant, view)  # again: the same answers make a new link
    assert plant.metadata["guild"]["role"] == "nitrogen_fixer"
    assert len(list_guilds(ctx)["guilds"][0]["members"]) == 5


def test_the_template_editor_saves_through_the_operation(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any
) -> None:
    from open_garden_planner.ui.dialogs.guild_template_editor import GuildTemplateEditor

    template = libs.guilds.templates["apple-guild"]
    editor = GuildTemplateEditor(libs.guilds, template, duplicate=True)
    qtbot.addWidget(editor)
    editor.id_edit.setText("editor-guild")
    editor.name_edit.setText("From the editor")
    editor.save()
    assert editor.saved_template is not None and editor.saved_template.id == "editor-guild"
    assert (libs.guilds.user_dir / "editor-guild.json").is_file()
    # the same id again: the operation's refusal, in the dialog's own words
    again = GuildTemplateEditor(libs.guilds, template, duplicate=True)
    qtbot.addWidget(again)
    again.id_edit.setText("editor-guild")
    again.save()
    assert again.saved_template is None
    assert "this template already exists" in again.validation_label.text()
    # editing the user template replaces it
    editing = GuildTemplateEditor(libs.guilds, libs.guilds.templates["editor-guild"])
    qtbot.addWidget(editing)
    editing.name_edit.setText("Edited")
    editing.save()
    assert editing.saved_template is not None and editing.saved_template.version == 2
    assert libs.guilds.templates["editor-guild"].name == "Edited"


def test_a_repeat_of_every_idempotent_guild_tool_changes_nothing_more(
    app: GardenPlannerApp, libs: Libraries, qtbot: Any
) -> None:
    async def state(session: Any) -> Any:
        return [await _ok(session, "list_guilds"), await _ok(session, "list_guild_templates"),
                await _ok(session, "list_objects")]

    async def body(session: Any) -> None:
        made = await _ok(session, "insert_guild", {
            "template_id": "apple-guild", "name": "O", "x": 1500.0, "y": 1500.0})
        plant = (await _ok(session, "create_object", {
            "object_type": "PERENNIAL", "x": 600.0, "y": 600.0, "radius": 20.0,
            "species": "Tomato"}))["item_id"]
        cases = [
            ("save_guild_template", {**_template(), "replace_existing": True}),
            ("add_to_guild", {"item_id": plant, "guild_id": made["guild_id"], "role": "dye"}),
            ("remove_from_guild", {"item_id": plant}),
        ]
        for name, args in cases:
            await _ok(session, name, args)
            after_first = await state(session)
            await session.call_tool(name, args)  # a refusal is "no change"
            assert await state(session) == after_first, f"{name} is not idempotent"

    _run(app, body, qtbot)
