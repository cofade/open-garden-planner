"""File menu entries end where the agent's tools end (part of #1162, #826 group B).

Open, Open Recent, Save and Save As run ``open_plan`` / ``save_plan``, the operations the
agent's tools run. Each case drives the menu entry's own handler (the file dialog
answered by a stub) and the operation, and compares the document they leave: the plan
read back from the file, and the live plan after an open.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtWidgets import QFileDialog, QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.models.layer import Layer
from open_garden_planner.ui.operations import files


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    monkeypatch.setattr(win, "_confirm_discard_changes", lambda: True)
    win.canvas_scene.add_layer(Layer(name="Beds"))
    try:
        yield win
    finally:
        win._stop_agent_api()


#: What two saves of one plan may differ in: when each was written (metadata.modified).
VOLATILE = {"modified"}


def _stable(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _stable(v) for k, v in value.items() if k not in VOLATILE}
    if isinstance(value, list):
        return [_stable(v) for v in value]
    return value


def _file(path: Path) -> Any:
    return _stable(json.loads(path.read_text(encoding="utf-8")))


def _live(win: GardenPlannerApp) -> Any:
    return _stable(win._project_manager.recovery_dict(win.canvas_scene))


def _answer(monkeypatch: pytest.MonkeyPatch, name: str, path: Path) -> None:
    monkeypatch.setattr(QFileDialog, name, lambda *_a, **_k: (str(path), ""))


def test_save_as_and_save_plan_with_a_path_write_the_same_plan(
        window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    by_menu, by_tool = tmp_path / "menu.ogp", tmp_path / "tool.ogp"
    _answer(monkeypatch, "getSaveFileName", by_menu)
    window._on_save_as()
    files.save_plan(window._agent_host.op_context, file_path=str(by_tool))
    assert by_menu.is_file() and by_tool.is_file()
    assert _file(by_menu) == _file(by_tool)


def test_save_and_save_plan_without_a_path_write_the_same_plan(
        window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    target = tmp_path / "garden.ogp"
    _answer(monkeypatch, "getSaveFileName", target)
    window._on_save_as()
    next(layer for layer in window.canvas_scene.layers if layer.name == "Beds").name = "Paths"
    window._on_save()
    by_menu = _file(target)
    assert window._project_manager.current_file == target
    files.save_plan(window._agent_host.op_context, file_path=None)
    assert window._project_manager.current_file == target
    assert _file(target) == by_menu
    assert any(layer["name"] == "Paths" for layer in by_menu["layers"])


@pytest.mark.parametrize("entry", ["open", "open_recent"])
def test_open_and_open_recent_load_what_open_plan_loads(
        window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
        entry: str) -> None:
    plan = tmp_path / "garden.ogp"
    files.save_plan(window._agent_host.op_context, file_path=str(plan))
    context = window._agent_host.op_context

    files.new_plan(context, force=True)
    files.open_plan(context, file_path=str(plan), force=True)
    by_tool = _live(window)
    assert window._project_manager.current_file == plan

    files.new_plan(context, force=True)
    assert _live(window) != by_tool
    if entry == "open":
        _answer(monkeypatch, "getOpenFileName", plan)
        window._on_open_project()
    else:
        window._on_open_recent_file(str(plan))
    assert window._project_manager.current_file == plan
    assert _live(window) == by_tool
