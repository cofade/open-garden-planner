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
        plant.metadata = {"plant_species": species}
    win.canvas_scene.addItem(plant)
    return str(plant.item_id)


def _calls(win: GardenPlannerApp, qtbot: Any, steps: list[Step]) -> list[Any]:
    """Run ``steps`` in order over one MCP session; each result is the raw tool result.

    A step may be a function of the results so far (a later call needs an earlier id)."""
    server, _ = start_server(
        win._build_agent_providers(), write_token=TOKEN, writes_enabled=True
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
