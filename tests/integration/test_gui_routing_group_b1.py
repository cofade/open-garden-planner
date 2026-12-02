"""#826 group B1: the window's own writes run the operations the agent's tools run.

The Layers panel, the Tasks tab, the succession dialog's answer, Save / Save As / Open,
the Weather menu's choice, Skip this version, the Welcome dialog and Preferences. Each
case checks the visible outcome, the undo steps (counted) and the GUI-only kwarg that
keeps the GUI's behaviour where the operation is stricter for an agent.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.models.layer import Layer


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    monkeypatch.setattr(win, "_confirm_discard_changes", lambda: True)
    win.canvas_scene.add_layer(Layer(name="Extra"))
    try:
        yield win
    finally:
        win._stop_agent_api()


def _layer(win: GardenPlannerApp, name: str) -> Layer:
    return next(layer for layer in win.canvas_scene.layers if layer.name == name)


def _status(win: GardenPlannerApp) -> str:
    return win.statusBar().currentMessage()


# ------------------------------------------------------------------------ layers


def test_add_rename_and_visibility_are_one_step_each(window: GardenPlannerApp) -> None:
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth
    window._on_layer_add_requested("Added")
    assert _layer(window, "Added") is window.canvas_scene.active_layer
    window._on_layer_renamed(_layer(window, "Added").id, "Renamed")
    window._on_layer_visibility_change_requested(_layer(window, "Renamed").id, False)
    assert not _layer(window, "Renamed").visible
    assert manager.undo_depth == depth + 3
    manager.undo()
    assert _layer(window, "Renamed").visible
    manager.undo()
    assert _layer(window, "Added")


def test_an_unchanged_rename_is_silent_and_pushes_nothing(window: GardenPlannerApp) -> None:
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth
    window.statusBar().clearMessage()
    window._on_layer_renamed(_layer(window, "Extra").id, "Extra")
    window._on_layer_visibility_change_requested(_layer(window, "Extra").id, True)
    assert manager.undo_depth == depth
    assert _status(window) == ""


def test_a_locked_layer_is_not_deleted_and_the_user_is_told(window: GardenPlannerApp) -> None:
    """The coordinator's policy (#826 group B): the GUI refuses it as the agent does."""
    manager = window.canvas_view.command_manager
    extra = _layer(window, "Extra")
    window._on_layer_lock_change_requested(extra.id, True)
    depth = manager.undo_depth
    window._on_layer_deleted(extra.id)
    assert extra in window.canvas_scene.layers
    assert manager.undo_depth == depth
    assert "unlock" in _status(window).lower()
    window._on_layer_lock_change_requested(extra.id, False)
    window._on_layer_deleted(extra.id)
    assert extra not in window.canvas_scene.layers
    manager.undo()
    assert any(layer.id == extra.id for layer in window.canvas_scene.layers)


def test_an_opacity_drag_commits_one_step_that_restores_the_start(
        window: GardenPlannerApp) -> None:
    manager = window.canvas_view.command_manager
    extra = _layer(window, "Extra")
    depth = manager.undo_depth
    window.canvas_scene.preview_layer_opacity(extra.id, 0.4)   # the live preview
    window._on_layer_opacity_committed(extra.id, 1.0, 0.4)
    assert extra.opacity == pytest.approx(0.4)
    assert manager.undo_depth == depth + 1
    manager.undo()
    assert extra.opacity == pytest.approx(1.0)


def test_the_hidden_plant_menu_shows_its_layer_through_the_operation(
        window: GardenPlannerApp) -> None:
    from open_garden_planner.ui.operations.layers import set_layer_property

    extra = _layer(window, "Extra")
    ctx = window._agent_host.op_context
    set_layer_property(ctx, layer_id=str(extra.id), visible=False)
    depth = window.canvas_view.command_manager.undo_depth
    assert window._sun_toolbar._show_layer(extra)
    assert extra.visible
    assert window.canvas_view.command_manager.undo_depth == depth + 1


# ------------------------------------------------------------------------- tasks


def test_the_tasks_tab_adds_an_untitled_task_edits_and_deletes_it(
        window: GardenPlannerApp) -> None:
    """The dialog has always saved a task without a title; the agent's tool refuses one."""
    from open_garden_planner.models.task import ManualTask

    view = window.tasks_view
    manager = window.canvas_view.command_manager
    pm = window._project_manager
    depth = manager.undo_depth
    view._commit_manual(ManualTask(date="2026-05-01", title="", notes=""), edit=False)
    assert len(pm.manual_tasks) == 1
    task_id = next(iter(pm.manual_tasks))
    view._commit_manual(ManualTask(id=task_id, date="2026-05-02", title="Weed"), edit=True)
    assert pm.manual_tasks[task_id]["title"] == "Weed"
    assert manager.undo_depth == depth + 2

    class _Row:
        pass

    row = _Row()
    row.task_id = task_id  # type: ignore[attr-defined]
    view._delete_manual(row)  # type: ignore[arg-type]
    assert task_id not in pm.manual_tasks
    assert manager.undo_depth == depth + 3
    manager.undo()
    assert task_id in pm.manual_tasks


def test_editing_a_task_removed_meanwhile_is_said_in_words(
        window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch) -> None:
    from open_garden_planner.models.task import ManualTask

    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, _t, text: shown.append(text))
    depth = window.canvas_view.command_manager.undo_depth
    window.tasks_view._commit_manual(ManualTask(id="gone", title="x"), edit=True)
    assert window.canvas_view.command_manager.undo_depth == depth
    assert shown == ["The task is no longer in the plan"]


def test_the_agents_add_manual_task_still_refuses_an_empty_title(
        window: GardenPlannerApp) -> None:
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.operations.garden import add_manual_task

    with pytest.raises(OperationRefused) as refused:
        add_manual_task(window._agent_host.op_context, title="  ")
    assert refused.value.code == "empty_title"
    assert str(refused.value) == "title is required and must not be empty."


# ------------------------------------------------------------------- succession


def test_the_succession_dialogs_plan_is_stored_as_one_step(window: GardenPlannerApp) -> None:
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.models.succession import SuccessionEntry, SuccessionPlan
    from open_garden_planner.ui.canvas.items import RectangleItem
    from open_garden_planner.ui.operations.garden import set_succession_plan

    bed = RectangleItem(0, 0, 200, 100, object_type=ObjectType.GARDEN_BED)
    window.canvas_scene.addItem(bed)
    bed_id = str(bed.item_id)
    # A name outside the species roster: the dialog allows it, the agent's builder not.
    plan = SuccessionPlan(bed_id=bed_id, year=2026, entries=[SuccessionEntry(
        common_name="Grandma's bean", start_date="2026-04-01", end_date="2026-06-01")])
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth
    set_succession_plan(window._agent_host.op_context, bed_id=bed_id, entries=None,
                        year=None, plan=plan)
    assert bed_id in window._project_manager.succession_plans
    assert manager.undo_depth == depth + 1
    manager.undo()
    assert bed_id not in window._project_manager.succession_plans


# ------------------------------------------------------------------- files


def test_save_as_runs_save_plan_and_open_reads_any_suffix_back(
        window: GardenPlannerApp, tmp_path: Path) -> None:
    """Save gives the file the .ogp suffix (ProjectManager.save always did); File > Open
    offers All Files, so a plan renamed to another suffix still opens (``any_suffix``)."""
    target = tmp_path / "my-garden.ogp"
    window._save_to_file(target)
    assert target.is_file()
    assert window._project_manager.current_file == target
    assert _status(window) == f"Saved: {target}"
    renamed = target.rename(tmp_path / "my-garden.plan")
    _layer(window, "Extra").name = "Changed in memory"
    window._open_project_file(str(renamed))
    assert any(layer.name == "Extra" for layer in window.canvas_scene.layers)


def test_a_failed_save_says_why_in_words(
        window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "critical", lambda _p, _t, text: shown.append(text))
    window._save_to_file(tmp_path / "no-such-folder" / "x.ogp")
    assert shown == ["Failed to save file:\nThe folder does not exist"]


def test_a_showcase_error_after_the_write_is_not_a_failed_save(
        window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The file is written before the showcase ends: a clock listener's error there is
    logged, save_plan reports the save, and File > Save still clears the autosave."""
    from open_garden_planner.ui.operations.files import save_plan

    def broken(_path: Path) -> bool:
        raise RuntimeError("a clock listener failed")

    monkeypatch.setattr(window, "_end_showcase_after_save", broken)
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "critical", lambda _p, _t, text: shown.append(text))
    cleared: list[bool] = []
    monkeypatch.setattr(window._autosave_manager, "clear_autosave", lambda: cleared.append(True))
    by_menu = tmp_path / "menu.ogp"
    window._save_to_file(by_menu)
    assert by_menu.is_file()
    assert shown == []
    assert cleared == [True]
    assert _status(window) == f"Saved: {by_menu}"
    by_tool = tmp_path / "tool.ogp"
    result = save_plan(window._agent_host.op_context, file_path=str(by_tool))
    assert by_tool.is_file() and Path(result["file_path"]) == by_tool


# ------------------------------------------------------------------- settings


def test_skip_this_version_is_stored_through_the_setting_operation(
        window: GardenPlannerApp) -> None:
    window._on_skip_version("v99.0.0")
    assert get_settings().skipped_version == "v99.0.0"
    window._on_skip_version("v99.0.0")   # already skipped: silent
    get_settings().skipped_version = ""


def test_the_welcome_switch_and_clear_recent_run_their_operations(
        window: GardenPlannerApp, qtbot: Any, tmp_path: Path) -> None:
    from PyQt6.QtCore import Qt

    from open_garden_planner.ui.dialogs import WelcomeDialog

    plan = tmp_path / "a.ogp"
    window._save_to_file(plan)
    assert get_settings().recent_files
    dialog = WelcomeDialog(window, operation_context=window._agent_host.op_context)
    qtbot.addWidget(dialog)
    dialog._on_checkbox_changed(Qt.CheckState.Checked.value)
    assert get_settings().show_welcome_on_startup
    dialog._on_checkbox_changed(Qt.CheckState.Unchecked.value)
    assert not get_settings().show_welcome_on_startup
    dialog._on_clear_recent()
    assert get_settings().recent_files == []
    dialog._on_clear_recent()   # nothing left to clear: silent


def test_the_succession_dialog_still_saves_on_a_trellis(window: GardenPlannerApp) -> None:
    """The bed menu offers Plan Succession on every plant parent; the dialog's answer is
    stored for a trellis as before, though the agent's entries need a soil bed."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.models.succession import SuccessionPlan
    from open_garden_planner.ui.canvas.items import RectangleItem
    from open_garden_planner.ui.operations.garden import set_succession_plan

    trellis = RectangleItem(0, 0, 200, 20, object_type=ObjectType.TRELLIS)
    window.canvas_scene.addItem(trellis)
    bed_id = str(trellis.item_id)
    set_succession_plan(window._agent_host.op_context, bed_id=bed_id, entries=None,
                        year=None, plan=SuccessionPlan(bed_id=bed_id, year=2026))
    assert bed_id in window._project_manager.succession_plans
