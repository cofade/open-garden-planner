"""The garden records over a real MCP client, and through the GUI's own handlers (#820).

Soil tests, pest and disease logs, harvest entries and journal notes: each tool is driven
through a real MCP client against a production-wired ``GardenPlannerApp``, and the GUI
paths (the dialogs' History tabs, the main-window handlers) run the same record helpers.
Every write is one undo step and survives a save and a reload.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from PyQt6.QtWidgets import QDialog, QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN, _run


def _real_png(path: Path) -> None:
    """A tiny image the reader accepts: Attach Photo runs the operation's own photo check,
    which refuses a file that is not an image (#826 group B)."""
    from PyQt6.QtGui import QColor, QImage

    image = QImage(4, 4, QImage.Format.Format_RGB32)
    image.fill(QColor("green"))
    assert image.save(str(path))

Step = tuple[str, dict[str, Any]] | Callable[[list[Any]], tuple[str, dict[str, Any]]]


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Discard
    )
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win.canvas_view.set_snap_enabled(False)
    try:
        yield win
    finally:
        win._stop_agent_api()


def _add_bed(win: GardenPlannerApp, name: str = "South bed") -> str:
    bed = RectangleItem(500, 500, 300, 200)
    bed.object_type = ObjectType.RAISED_BED
    bed.name = name
    win.canvas_scene.addItem(bed)
    return str(bed.item_id)


def _add_plant(win: GardenPlannerApp, species: dict[str, Any] | None = None) -> str:
    plant = CircleItem(900, 900, 25)
    plant.object_type = ObjectType.PERENNIAL
    if species is not None:
        plant.metadata["plant_species"] = dict(species)
    win.canvas_scene.addItem(plant)
    return str(plant.item_id)


def _calls(win: GardenPlannerApp, qtbot: Any, steps: list[Step]) -> list[Any]:
    """Run ``steps`` in order over one MCP session; each result is the raw tool result.

    A step may be a function of the results so far (a later call needs an earlier id)."""
    server, _ = start_server(
        win._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True
    )
    results: list[Any] = []

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            for step in steps:
                name, args = step(results) if callable(step) else step
                results.append(await session.call_tool(name, args))

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()
    return results


def _text(result: Any) -> str:
    return " ".join(getattr(part, "text", "") for part in (result.content or []))


def _depth(win: GardenPlannerApp) -> int:
    return int(win.canvas_view.command_manager.undo_depth)


def _snapshot(win: GardenPlannerApp) -> dict[str, Any]:
    """The plan as the agent reads it, without the two keys that always move."""
    import json

    plan = json.loads(json.dumps(
        win._project_manager.snapshot_dict(win.canvas_scene), default=str, sort_keys=True))
    plan["agent_meta"].pop("is_dirty", None)
    plan["metadata"].pop("modified", None)
    return plan


def _reload(win: GardenPlannerApp, tmp_path: Path) -> ProjectManager:
    """Save the open plan and load it into a fresh manager and scene."""
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene

    path = tmp_path / "round_trip.ogp"
    win._project_manager.save(win.canvas_scene, path)
    reloaded = ProjectManager()
    reloaded.load(CanvasScene(), path)
    return reloaded


# =============================================================================
# Pest and disease
# =============================================================================


def test_pest_log_over_mcp_add_edit_delete_each_one_undo_step(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    bed = _add_bed(window)
    start = _snapshot(window)
    depth = _depth(window)

    results = _calls(window, qtbot, [
        ("add_pest_log", {"target_id": bed, "name": "Aphids", "severity": "medium"}),
        ("list_pest_logs", {"target_id": bed}),
        lambda r: ("edit_pest_log", {"target_id": bed, "record_id": r[0].structuredContent["record_id"],
                                     "resolved": True}),
        lambda r: ("delete_pest_log", {"target_id": bed, "record_id": r[0].structuredContent["record_id"]}),
        ("undo", {}),
        ("undo", {}),
        ("undo", {}),
    ])
    added, listed, edited, deleted, *undone = results
    assert not any(r.isError for r in results), [_text(r) for r in results]
    assert added.structuredContent["undo_description"] == "Add pest/disease log"
    assert added.structuredContent["target_id"] == bed
    assert listed.structuredContent["records"][0]["name"] == "Aphids"
    assert listed.structuredContent["records"][0]["target_name"] == "South bed"
    assert edited.structuredContent["undo_description"] == "Edit pest/disease log"
    assert deleted.structuredContent["undo_description"] == "Delete pest/disease log"
    assert [u.structuredContent["command_description"] for u in undone] == [
        "Delete pest/disease log", "Edit pest/disease log", "Add pest/disease log"]
    assert _depth(window) == depth
    assert _snapshot(window) == start, "three undos restore the plan exactly"


def test_a_pest_entry_an_agent_wrote_shows_in_the_dialog_and_survives_save_and_reload(
    window: GardenPlannerApp, qtbot: Any, tmp_path: Path
) -> None:
    from open_garden_planner.ui.dialogs import PestLogDialog

    bed = _add_bed(window)
    [added] = _calls(window, qtbot, [
        ("add_pest_log", {"target_id": bed, "name": "Aphids", "treatment": "Neem"})])
    record_id = added.structuredContent["record_id"]

    history = window._project_manager.get_pest_log_history(bed)
    dialog = PestLogDialog(
        parent=window, target_id=bed, target_name="South bed", existing_history=history,
        project_manager=window._project_manager,
        operation_context=window._agent_host.op_context,
    )
    qtbot.addWidget(dialog)
    assert [r.id for r in dialog._existing_history.records] == [record_id]
    assert any("Aphids" in lab.text() for lab in dialog.findChildren(type(dialog._photo_label)))

    reloaded = _reload(window, tmp_path)
    record = reloaded.get_pest_log_history(bed).records[0]
    assert (record.id, record.name, record.treatment) == (record_id, "Aphids", "Neem")


def test_a_refused_pest_call_over_mcp_changes_nothing(window: GardenPlannerApp, qtbot: Any) -> None:
    bed = _add_bed(window)
    start, depth = _snapshot(window), _depth(window)
    results = _calls(window, qtbot, [
        ("add_pest_log", {"target_id": bed, "name": ""}),
        ("add_pest_log", {"target_id": bed, "name": "x", "severity": "dire"}),
        ("edit_pest_log", {"target_id": bed, "record_id": "nope", "resolved": True}),
        ("delete_pest_log", {"target_id": bed, "record_id": "nope"}),
    ])
    assert all(r.isError for r in results)
    assert "name must say what was seen" in _text(results[0])
    assert "is not one of low, medium, high" in _text(results[1])
    assert "has no pest or disease entry with id" in _text(results[2])
    assert _depth(window) == depth and _snapshot(window) == start


def test_pest_dialog_history_buttons_and_the_main_window_run_the_operations(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dialog's History-tab Edit/Delete and the context-menu Add each push ONE step."""
    from open_garden_planner.ui.dialogs import PestLogDialog

    bed = _add_bed(window)
    manager = window.canvas_view.command_manager

    # Add: the main-window handler with a dialog that fills the name and accepts.
    def accept_with_name(self: PestLogDialog) -> QDialog.DialogCode:
        if not self._edit_mode:
            self._name_edit.setText("Aphids")
            self._on_accept()
        else:
            self._name_edit.setText("Edited")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(PestLogDialog, "exec", accept_with_name)
    depth = _depth(window)
    window._open_pest_log_dialog(bed, "South bed")
    assert _depth(window) == depth + 1
    assert manager.undo_description == "Add pest/disease log"
    record = window._project_manager.get_pest_log_history(bed).records[0]

    history = window._project_manager.get_pest_log_history(bed)
    dialog = PestLogDialog(
        parent=window, target_id=bed, target_name="South bed", existing_history=history,
        project_manager=window._project_manager,
        operation_context=window._agent_host.op_context,
    )
    qtbot.addWidget(dialog)

    dialog._on_edit_record(record)
    assert _depth(window) == depth + 2
    assert window._project_manager.get_pest_log_history(bed).records[0].name == "Edited"
    manager.undo()
    assert window._project_manager.get_pest_log_history(bed).records[0].name == "Aphids"
    manager.redo()

    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    dialog._on_delete_record(record)
    assert _depth(window) == depth + 3
    assert window._project_manager.get_pest_log_history(bed).records == []
    manager.undo()
    assert len(window._project_manager.get_pest_log_history(bed).records) == 1


def test_a_photo_over_mcp_is_copied_next_to_the_saved_plan(
    window: GardenPlannerApp, qtbot: Any, tmp_path: Path
) -> None:
    from tests.records_helpers import write_image

    bed = _add_bed(window)
    image = write_image(tmp_path / "leaf.png")
    unsaved, = _calls(window, qtbot, [
        ("add_pest_log", {"target_id": bed, "name": "Aphids", "photo_file": str(image)})])
    assert unsaved.isError and "save the plan first" in _text(unsaved).lower()

    plan_dir = tmp_path / "plan"
    plan_dir.mkdir()
    window._project_manager.save(window.canvas_scene, plan_dir / "plan.ogp")
    [added] = _calls(window, qtbot, [
        ("add_pest_log", {"target_id": bed, "name": "Aphids", "photo_file": str(image)})])
    assert not added.isError, _text(added)
    stored = window._project_manager.get_pest_log_history(bed).records[0].photo_path
    assert stored and (plan_dir / stored).is_file()
    assert UUID(str(added.structuredContent["record_id"]))


# =============================================================================
# Harvest
# =============================================================================

TOMATO = {"scientific_name": "Solanum lycopersicum", "common_name": "Tomato"}


def test_harvest_over_mcp_add_edit_delete_each_one_undo_step_with_the_journal_note(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    plant = _add_plant(window, TOMATO)
    start, depth = _snapshot(window), _depth(window)

    results = _calls(window, qtbot, [
        ("add_harvest_record", {"target_id": plant, "quantity": 2, "unit": "kg"}),
        ("list_harvest_records", {}),
        lambda r: ("edit_harvest_record", {"target_id": plant,
                                           "record_id": r[0].structuredContent["record_id"],
                                           "quantity": 3.5}),
        lambda r: ("delete_harvest_record", {"target_id": plant,
                                             "record_id": r[0].structuredContent["record_id"]}),
        ("undo", {}),
        ("undo", {}),
        ("undo", {}),
    ])
    added, listed, edited, deleted, *undone = results
    assert not any(r.isError for r in results), [_text(r) for r in results]
    assert added.structuredContent["undo_description"] == "Add harvest entry"
    entry = listed.structuredContent["records"][0]
    assert (entry["species_name"], entry["quantity"], entry["unit"]) == ("Tomato", 2.0, "kg")
    assert entry["journal_note_id"]
    assert edited.structuredContent["undo_description"] == "Edit harvest entry"
    assert deleted.structuredContent["undo_description"] == "Delete harvest entry"
    assert [u.structuredContent["command_description"] for u in undone] == [
        "Delete harvest entry", "Edit harvest entry", "Add harvest entry"]
    assert _depth(window) == depth and _snapshot(window) == start


def test_a_harvest_an_agent_wrote_shows_in_the_harvest_tab_and_survives_save_and_reload(
    window: GardenPlannerApp, qtbot: Any, tmp_path: Path
) -> None:
    plant = _add_plant(window, TOMATO)
    [added] = _calls(window, qtbot, [
        ("add_harvest_record", {"target_id": plant, "quantity": 2.5, "unit": "kg",
                                "date": "2026-06-01"})])
    assert not added.isError, _text(added)
    window.harvest_view.refresh()
    # The tab's Export CSV runs export_csv with the app's one context (#826 group B).
    assert window.harvest_view._operation_context is window._agent_host.op_context
    table = window.harvest_view._table
    assert table.rowCount() == 1
    assert table.item(0, 0).text() == "Tomato"
    assert table.item(0, 2).text() == "2.5"

    reloaded = _reload(window, tmp_path)
    history = reloaded.get_harvest_history(plant)
    assert (history.species_name, history.records[0].quantity) == ("Tomato", 2.5)
    assert reloaded.get_journal_note(history.records[0].journal_note_id) is not None


def test_refused_harvest_calls_over_mcp_change_nothing(window: GardenPlannerApp, qtbot: Any) -> None:
    bed = _add_bed(window)
    start, depth = _snapshot(window), _depth(window)
    results = _calls(window, qtbot, [
        ("add_harvest_record", {"target_id": bed, "quantity": 0}),
        ("add_harvest_record", {"target_id": bed, "quantity": 1, "unit": ""}),
        ("edit_harvest_record", {"target_id": bed, "record_id": "nope", "quantity": 1}),
        ("delete_harvest_record", {"target_id": bed, "record_id": "nope"}),
    ])
    assert all(r.isError for r in results)
    assert "above 0" in _text(results[0])
    assert "unit must name" in _text(results[1])
    assert "has no harvest entry with id" in _text(results[2])
    assert _depth(window) == depth and _snapshot(window) == start


def test_harvest_dialog_and_history_buttons_run_the_operations(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.dialogs import HarvestLogDialog

    plant = _add_plant(window, TOMATO)
    manager = window.canvas_view.command_manager

    def accept(self: HarvestLogDialog) -> QDialog.DialogCode:
        self._quantity_spin.setValue(6.0 if self._edit_mode else 4.0)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(HarvestLogDialog, "exec", accept)
    depth = _depth(window)
    window._open_harvest_dialog(plant, "")
    assert _depth(window) == depth + 1
    assert manager.undo_description == "Add harvest entry"
    history = window._project_manager.get_harvest_history(plant)
    assert history.species_name == "Tomato" and history.records[0].quantity == 4.0
    record = history.records[0]

    dialog = HarvestLogDialog(
        parent=window, target_id=plant, existing_history=history,
        project_manager=window._project_manager,
        operation_context=window._agent_host.op_context,
    )
    qtbot.addWidget(dialog)
    dialog._on_edit_record(record)
    assert _depth(window) == depth + 2
    assert window._project_manager.get_harvest_history(plant).records[0].quantity == 6.0
    manager.undo()
    assert window._project_manager.get_harvest_history(plant).records[0].quantity == 4.0
    manager.redo()

    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    dialog._on_delete_record(record)
    assert _depth(window) == depth + 3
    assert plant not in window._project_manager.harvest_logs
    assert window._project_manager.get_journal_note(record.journal_note_id) is None
    manager.undo()
    assert window._project_manager.get_journal_note(record.journal_note_id) is not None


# =============================================================================
# Soil tests
# =============================================================================


def test_soil_tests_over_mcp_record_edit_delete_each_one_undo_step(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    bed = _add_bed(window)
    start, depth = _snapshot(window), _depth(window)

    results = _calls(window, qtbot, [
        ("record_soil_test", {"bed_id": bed, "ph": 6.5, "n_level": 2, "test_date": "2026-04-01"}),
        ("list_soil_tests", {"bed_id": bed}),
        lambda r: ("edit_soil_test", {"bed_id": bed,
                                      "record_id": r[1].structuredContent["records"][0]["record_id"],
                                      "ph": 7.2, "n_level": 3}),
        lambda r: ("delete_soil_test", {"bed_id": bed,
                                        "record_id": r[1].structuredContent["records"][0]["record_id"]}),
        ("undo", {}),
        ("undo", {}),
        ("undo", {}),
    ])
    recorded, listed, edited, deleted, *undone = results
    assert not any(r.isError for r in results), [_text(r) for r in results]
    assert listed.structuredContent["records"][0]["mode"] == "kit"
    assert edited.structuredContent["undo_description"] == "Edit soil test"
    assert deleted.structuredContent["undo_description"] == "Delete soil test"
    assert [u.structuredContent["command_description"] for u in undone] == [
        "Delete soil test", "Edit soil test", "Add soil test"]
    assert recorded.structuredContent["action"] == "record_soil_test"
    assert _depth(window) == depth and _snapshot(window) == start


def test_an_edit_over_mcp_refreshes_the_canvas_and_a_lab_test_is_refused(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    from open_garden_planner.models.soil_test import SoilTestRecord
    from open_garden_planner.ui.operations.records import add_soil_record

    bed = _add_bed(window)
    lab = SoilTestRecord(date="2026-04-01", ph=6.0, n_level=2, n_ppm=40.0, mode="lab")
    add_soil_record(window._agent_host.op_context, bed, lab)
    window.canvas_view.command_manager.clear()
    start = _snapshot(window)
    refused, listed = _calls(window, qtbot, [
        ("edit_soil_test", {"bed_id": bed, "record_id": lab.id, "ph": 7.0, "n_level": 2}),
        ("list_soil_tests", {"bed_id": bed}),
    ])
    assert refused.isError and "laboratory report" in _text(refused)
    assert listed.structuredContent["records"][0]["mode"] == "lab"
    assert listed.structuredContent["records"][0]["n_ppm"] == 40.0
    assert _depth(window) == 0 and _snapshot(window) == start


def test_a_soil_test_an_agent_wrote_shows_in_the_dialog_and_survives_save_and_reload(
    window: GardenPlannerApp, qtbot: Any, tmp_path: Path
) -> None:
    from open_garden_planner.ui.dialogs import SoilTestDialog

    bed = _add_bed(window)
    [recorded] = _calls(window, qtbot, [
        ("record_soil_test", {"bed_id": bed, "ph": 6.5, "n_level": 2, "test_date": "2026-04-01"})])
    assert not recorded.isError
    history = window._soil_service.get_history(bed)
    dialog = SoilTestDialog(
        parent=window, target_id=bed, target_name="South bed",
        existing_latest=history.latest, existing_history=history,
        project_manager=window._project_manager,
        operation_context=window._agent_host.op_context,
        # A new Add form starts blank (#1190); the agent's stored readings show
        # in the History editor, which is what "shows in the dialog" means here.
        edit_mode=True,
    )
    qtbot.addWidget(dialog)
    assert dialog.result_record().ph == 6.5

    from open_garden_planner.services.soil_service import SoilService

    reloaded = _reload(window, tmp_path)
    assert SoilService(reloaded).get_history(bed).records[0].ph == 6.5


def test_soil_dialog_add_and_history_buttons_run_the_helpers(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.dialogs import SoilTestDialog

    bed = _add_bed(window)
    manager = window.canvas_view.command_manager

    def accept(self: SoilTestDialog) -> QDialog.DialogCode:
        self.set_values(ph=7.4 if self._edit_mode else 6.8, n_level=2)
        self._on_save()
        return self.result()

    monkeypatch.setattr(SoilTestDialog, "exec", accept)
    depth = _depth(window)
    window._open_soil_test_dialog(bed, "South bed")
    assert _depth(window) == depth + 1
    assert manager.undo_description == "Add soil test"
    history = window._soil_service.get_history(bed)
    assert history.records[0].ph == 6.8
    record = history.records[0]

    dialog = SoilTestDialog(
        parent=window, target_id=bed, existing_latest=record, existing_history=history,
        project_manager=window._project_manager,
        operation_context=window._agent_host.op_context,
    )
    qtbot.addWidget(dialog)
    dialog._on_edit_record(record)
    assert _depth(window) == depth + 2
    assert window._soil_service.get_history(bed).records[0].ph == 7.4
    manager.undo()
    assert window._soil_service.get_history(bed).records[0].ph == 6.8
    manager.redo()

    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    dialog._on_delete_record(record)
    assert _depth(window) == depth + 3
    assert window._soil_service.get_history(bed).records == []
    manager.undo()
    assert len(window._soil_service.get_history(bed).records) == 1


# =============================================================================
# Journal notes and pins
# =============================================================================


def test_journal_over_mcp_add_move_edit_delete_each_one_undo_step(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    start, depth = _snapshot(window), _depth(window)

    results = _calls(window, qtbot, [
        ("add_journal_note", {"x": 500.0, "y": 400.0, "text": "Frogs returned at the pond"}),
        lambda r: ("set_object_position", {"item_id": r[0].structuredContent["pin_id"],
                                           "x": 700.0, "y": 650.0}),
        ("list_journal_notes", {}),
        lambda r: ("edit_journal_note", {"note_id": r[0].structuredContent["record_id"],
                                         "text": "Frogs and a heron"}),
        lambda r: ("delete_journal_note", {"note_id": r[0].structuredContent["record_id"]}),
        ("undo", {}),
        ("undo", {}),
        ("undo", {}),
        ("undo", {}),
    ])
    added, moved, listed, edited, deleted, *undone = results
    assert not any(r.isError for r in results), [_text(r) for r in results]
    assert added.structuredContent["undo_description"] == "Add garden journal note"
    assert (moved.structuredContent["x"], moved.structuredContent["y"]) == (700.0, 650.0)
    note = listed.structuredContent["notes"][0]
    assert (note["x"], note["y"], note["pin_id"]) == (700.0, 650.0, added.structuredContent["pin_id"])
    assert edited.structuredContent["undo_description"] == "Edit garden journal note"
    assert deleted.structuredContent["undo_description"] == "Delete garden journal note"
    assert [u.structuredContent["command_description"] for u in undone] == [
        "Delete garden journal note", "Edit garden journal note", "Move item",
        "Add garden journal note"]
    assert _depth(window) == depth and _snapshot(window) == start


def test_a_note_an_agent_wrote_shows_in_the_journal_panel_and_survives_save_and_reload(
    window: GardenPlannerApp, qtbot: Any, tmp_path: Path
) -> None:
    [added, moved] = _calls(window, qtbot, [
        ("add_journal_note", {"x": 500.0, "y": 400.0, "text": "Put a note at the pond"}),
        lambda r: ("move_object", {"item_id": r[0].structuredContent["pin_id"],
                                   "dx": 25.0, "dy": 25.0}),
    ])
    assert not added.isError and not moved.isError, (_text(added), _text(moved))
    note_id = added.structuredContent["record_id"]
    panel = window.journal_panel._list
    assert any("Put a note at the pond" in panel.item(i).text() for i in range(panel.count()))
    assert window._project_manager.get_journal_note(note_id).text == "Put a note at the pond"

    reloaded = _reload(window, tmp_path)
    note = reloaded.get_journal_note(note_id)
    assert (note.text, note.scene_x, note.scene_y) == ("Put a note at the pond", 525.0, 425.0)


def test_refused_journal_calls_over_mcp_change_nothing(window: GardenPlannerApp, qtbot: Any) -> None:
    start, depth = _snapshot(window), _depth(window)
    results = _calls(window, qtbot, [
        ("add_journal_note", {"x": 500.0, "y": 400.0, "text": ""}),
        ("add_journal_note", {"x": -900.0, "y": 400.0, "text": "off the plan"}),
        ("edit_journal_note", {"note_id": "nope", "text": "x"}),
        ("delete_journal_note", {"note_id": "nope"}),
    ])
    assert all(r.isError for r in results)
    assert "text must say what the note is about" in _text(results[0])
    assert "is outside the canvas" in _text(results[1]) or "unreachable" in _text(results[1]).lower()
    assert "No journal note has id" in _text(results[2])
    assert _depth(window) == depth and _snapshot(window) == start


def test_main_window_journal_handlers_run_the_operations(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.dialogs.journal_note_dialog import JournalNoteDialog

    manager = window.canvas_view.command_manager
    state: dict[str, str] = {"text": "Placed by the pin tool"}

    def accept(self: JournalNoteDialog) -> QDialog.DialogCode:
        self.set_values(text=state["text"])
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(JournalNoteDialog, "exec", accept)
    depth = _depth(window)
    window._on_journal_note_placement(300.0, 200.0)
    assert _depth(window) == depth + 1
    assert manager.undo_description == "Add garden journal note"
    [note_id] = list(window._project_manager.garden_journal_notes)

    state["text"] = "Edited in the dialog"
    window._on_journal_note_edit(note_id)
    assert _depth(window) == depth + 2
    assert window._project_manager.get_journal_note(note_id).text == "Edited in the dialog"

    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    window._on_journal_note_delete(note_id)
    assert _depth(window) == depth + 3
    assert window._project_manager.garden_journal_notes == {}
    manager.undo()
    assert note_id in window._project_manager.garden_journal_notes

    # a locked active layer refuses the placement, with a status message and no step
    manager.undo()
    manager.undo()
    window.canvas_scene.active_layer.locked = True
    before = _depth(window)
    window._on_journal_note_placement(300.0, 200.0)
    assert _depth(window) == before
    assert "locked" in window.statusBar().currentMessage()


def test_a_locked_layer_refuses_the_pin_before_the_dialog_opens(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lock is checked BEFORE the dialog (package-2 review P1.6): the user types no
    text that is then thrown away, and no photo is copied into journal_photos/ for a
    note that is never added."""
    from open_garden_planner.ui.dialogs.journal_note_dialog import JournalNoteDialog

    opened: list[bool] = []

    def exec_(self: JournalNoteDialog) -> QDialog.DialogCode:
        opened.append(True)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(JournalNoteDialog, "exec", exec_)
    window.canvas_scene.active_layer.locked = True
    before = _depth(window)
    window._on_journal_note_placement(300.0, 200.0)
    assert opened == [], "the dialog opened on a locked layer"
    assert _depth(window) == before
    assert "locked" in window.statusBar().currentMessage()


def test_a_refusal_after_the_dialog_is_not_reported_as_a_lock(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each refusal code has its own text; only ``locked_layer`` says "locked"."""
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.dialogs.journal_note_dialog import JournalNoteDialog
    from open_garden_planner.ui.operations import records

    def accept(self: JournalNoteDialog) -> QDialog.DialogCode:
        self.set_values(text="A note")
        return QDialog.DialogCode.Accepted

    def refuse(_ctx: Any, _note: Any) -> Any:
        raise OperationRefused("outside_canvas", "off the plan")

    monkeypatch.setattr(JournalNoteDialog, "exec", accept)
    monkeypatch.setattr(records, "add_journal_note", refuse)
    window._on_journal_note_placement(300.0, 200.0)
    message = window.statusBar().currentMessage()
    assert message and "locked" not in message


@pytest.mark.parametrize("refused", [False, True])
def test_a_refused_note_takes_back_the_photo_its_dialog_copied(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, tmp_path: Any, refused: bool
) -> None:
    """Any refusal after the dialog closed leaves no orphan in journal_photos/: the copy
    the dialog made is deleted (round-2 review P2). A stored note keeps its copy, and an
    edited note's EARLIER photo is never touched."""
    from PyQt6.QtWidgets import QFileDialog

    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.models.journal_note import JournalNote
    from open_garden_planner.ui.dialogs import journal_note_dialog
    from open_garden_planner.ui.dialogs.journal_note_dialog import JournalNoteDialog
    from open_garden_planner.ui.operations import records

    monkeypatch.setattr(window._project_manager, "_current_file", tmp_path / "plan.ogp")
    source = tmp_path / "leaf.png"
    _real_png(source)
    monkeypatch.setattr(journal_note_dialog.QFileDialog, "getOpenFileName",
                        lambda *_a, **_k: (str(source), ""))
    assert journal_note_dialog.QFileDialog is QFileDialog

    def attach_and_accept(self: JournalNoteDialog) -> QDialog.DialogCode:
        self.set_values(text="Aphids on the beans")
        self._on_attach_photo()
        return QDialog.DialogCode.Accepted

    def refuse(_ctx: Any, _note: Any) -> Any:
        raise OperationRefused("outside_canvas", "off the plan")

    monkeypatch.setattr(JournalNoteDialog, "exec", attach_and_accept)
    add_note, edit_note = records.add_journal_note, records.edit_journal_note
    photos = tmp_path / "journal_photos"

    def stored() -> set[str]:
        return {p.name for p in photos.iterdir()} if photos.exists() else set()

    # A new note.
    if refused:
        monkeypatch.setattr(records, "add_journal_note", refuse)
    window._on_journal_note_placement(300.0, 200.0)
    notes = window._project_manager.garden_journal_notes
    if refused:
        assert stored() == set() and notes == {}
    else:
        [note] = [window._project_manager.get_journal_note(n) for n in notes]
        assert stored() == {note.photo_path.split("/")[1]}

    # An existing note with its own photo, edited and then refused (deleted meanwhile).
    photos.mkdir(exist_ok=True)
    (photos / "old_leaf.png").write_bytes(b"old")
    existing = JournalNote(text="Old", scene_x=100.0, scene_y=100.0,
                           photo_path="journal_photos/old_leaf.png")
    add_note(window._agent_host.op_context, existing)
    before = stored()
    monkeypatch.setattr(records, "edit_journal_note", refuse if refused else edit_note)
    window._on_journal_note_edit(existing.id)
    after = stored()
    assert "old_leaf.png" in after
    if refused:
        assert after == before
        assert window._project_manager.get_journal_note(existing.id).photo_path == (
            "journal_photos/old_leaf.png")
        # Said, as the add path says it (round-3 review P2): the dialog closed as saved.
        assert window.statusBar().currentMessage() == (
            "The journal note could not be saved; nothing changed")
    else:
        [new] = after - before
        assert window._project_manager.get_journal_note(existing.id).photo_path == (
            f"journal_photos/{new}")


def test_a_cancelled_or_replaced_photo_copy_is_taken_back(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """Round-3 review P2: Cancel left the photo the dialog had copied in journal_photos/,
    and so did OK for a photo the user replaced by attaching another. Cancel deletes
    every copy; OK deletes the replaced ones and keeps the note's own (which a refused
    save can still take back)."""
    from types import SimpleNamespace

    from open_garden_planner.ui.dialogs import journal_note_dialog
    from open_garden_planner.ui.dialogs.journal_note_dialog import JournalNoteDialog

    sources = []
    for name in ("first.png", "second.png"):
        source = tmp_path / name
        _real_png(source)
        sources.append(source)
    picks = iter(sources * 2)
    monkeypatch.setattr(journal_note_dialog.QFileDialog, "getOpenFileName",
                        lambda *_a, **_k: (str(next(picks)), ""))
    manager = SimpleNamespace(current_file=tmp_path / "plan.ogp")
    photos = tmp_path / "journal_photos"

    def stored() -> set[str]:
        return {p.name for p in photos.iterdir()} if photos.exists() else set()

    cancelled = JournalNoteDialog(project_manager=manager)
    qtbot.addWidget(cancelled)
    cancelled._on_attach_photo()
    cancelled._on_attach_photo()
    assert len(stored()) == 2
    cancelled.reject()
    assert stored() == set()

    saved = JournalNoteDialog(project_manager=manager)
    qtbot.addWidget(saved)
    saved._on_attach_photo()
    saved._on_attach_photo()
    saved.accept()
    kept = saved.result_note().photo_path
    assert kept is not None and stored() == {kept.split("/")[1]}
    # The note's own copy is still this dialog's: a refused save takes it back.
    assert saved.discard_copied_photos() == [kept]
    assert stored() == set()


def test_the_canvas_group_delete_path_still_gets_its_note_commands(window: GardenPlannerApp) -> None:
    """``_journal_note_commands_for`` feeds the canvas's delete compound (not an operation)."""
    from open_garden_planner.models.journal_note import JournalNote
    from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem
    from open_garden_planner.ui.operations.records import add_journal_note

    note = JournalNote(text="x", scene_x=100.0, scene_y=100.0)
    add_journal_note(window._agent_host.op_context, note)
    commands = window._journal_note_commands_for([note.id, "unknown"])
    assert len(commands) == 1
    assert any(isinstance(i, JournalPinItem) for i in window.canvas_scene.items())
