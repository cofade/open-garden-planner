"""Live canvas-size preview in Edit > Canvas Size and File > New Project (#1315).

While either size dialog is open, changes preview only on the canvas display; the
committed plan, undo stack, dirty flag, autosave/recovery data and Agent API
snapshot keep the committed size until the user accepts. Cancel, refusal and
failure restore the old plan and its view exactly.
"""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtCore import QObject, QRectF, QSize, pyqtSignal
from PyQt6.QtGui import QTransform
from PyQt6.QtWidgets import QDialog, QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.agent.mapping import plan_summary_from_snapshot
from open_garden_planner.ui.dialogs import NewProjectDialog
from open_garden_planner.ui.operations.plan_setup import set_canvas_size, set_guides


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_a, **_k: QMessageBox.StandardButton.Discard,
    )
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        yield win
    finally:
        win._stop_agent_api()


def _depth(win: GardenPlannerApp) -> int:
    return int(win.canvas_view.command_manager.undo_depth)


def _plan_snapshot(win: GardenPlannerApp) -> dict[str, Any]:
    data = win._project_manager.snapshot_dict(win.canvas_scene)
    data.pop("agent_meta", None)
    if isinstance(data.get("metadata"), dict):
        data["metadata"].pop("modified", None)
    return data


def _show_and_fit(win: GardenPlannerApp, qtbot: Any) -> tuple[QTransform, QSize]:
    win.resize(1100, 800)
    win.show()
    win.canvas_view.fit_in_view()
    qtbot.wait(10)
    view = win.canvas_view
    return QTransform(view.viewportTransform()), view.viewport().size()


def _scroll_values(win: GardenPlannerApp) -> tuple[int, int]:
    return (
        win.canvas_view.horizontalScrollBar().value(),
        win.canvas_view.verticalScrollBar().value(),
    )


def _seed_old_plan(win: GardenPlannerApp, *, guide: bool = False) -> None:
    ctx = win._agent_host.op_context
    set_canvas_size(ctx, width_cm=4000.0, height_cm=3000.0)
    if guide:
        set_guides(ctx, guides=[{"orientation": "vertical", "position_cm": 1234.0}])


class _FakePreviewSizeDialog(QObject):
    """Plain dialog double that emits a preview and returns a chosen answer."""

    dimensions_changed = pyqtSignal(float, float)
    preview_size = (2500.0, 2000.0)
    answer_size = (25.0, 25.0)
    on_exec: Any = None

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        super().__init__()
        self._on_exec = type(self).on_exec

    def setWindowTitle(self, _title: str) -> None:
        pass

    def set_dimensions_cm(self, *_args: Any) -> None:
        pass

    def exec(self) -> bool:
        self.dimensions_changed.emit(*self.preview_size)
        if self._on_exec is not None:
            self._on_exec()
        return True

    @property
    def width_cm(self) -> float:
        return self.answer_size[0]

    @property
    def height_cm(self) -> float:
        return self.answer_size[1]

    @property
    def garden_year(self) -> int | None:
        return None


# --------------------------------------------------------------------------- Canvas Size


def test_canvas_size_dialog_cancel_restores_original_view_and_plan(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_old_plan(window)
    window._project_manager.mark_clean()
    transform, viewport_size = _show_and_fit(window, qtbot)
    scene = window.canvas_scene
    view = window.canvas_view
    pm = window._project_manager
    before = {
        "size": (scene.width_cm, scene.height_cm),
        "canvas_rect": QRectF(scene.canvas_rect),
        "scene_rect": QRectF(scene.sceneRect()),
        "plan_revision": scene.plan_revision,
        "depth": _depth(window),
        "undo_description": view.command_manager.undo_description,
        "snapshot": _plan_snapshot(window),
        "scroll": _scroll_values(window),
    }
    seen: dict[str, Any] = {}

    def fake_exec(dialog: NewProjectDialog) -> QDialog.DialogCode:
        seen["title"] = dialog.windowTitle()
        seen["hint_hidden"] = dialog.info_label.isHidden()
        seen["year_hidden"] = dialog.year_group.isHidden()
        seen["prefill"] = (dialog.width_cm, dialog.height_cm)

        dialog.width_spinbox.setValue(35.0)
        dialog.height_spinbox.setValue(22.0)

        seen["display_rect"] = QRectF(scene.display_canvas_rect())
        seen["committed_size"] = (scene.width_cm, scene.height_cm)
        seen["canvas_rect"] = QRectF(scene.canvas_rect)
        seen["scene_rect"] = QRectF(scene.sceneRect())
        seen["plan_revision"] = scene.plan_revision
        seen["dirty"] = pm.is_dirty
        seen["depth"] = _depth(window)
        seen["undo_description"] = view.command_manager.undo_description
        seen["transform"] = QTransform(view.viewportTransform())
        seen["viewport_size"] = view.viewport().size()
        seen["scroll"] = _scroll_values(window)
        seen["recovery_canvas"] = pm.recovery_dict(scene)["canvas"]
        snapshot = pm.snapshot_dict(scene)
        seen["snapshot_canvas"] = snapshot["canvas"]
        summary = plan_summary_from_snapshot(snapshot)
        seen["summary_canvas"] = (summary.canvas_width_cm, summary.canvas_height_cm)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(NewProjectDialog, "exec", fake_exec)
    window._on_canvas_size()

    assert seen["title"] == "Canvas Size"
    assert seen["hint_hidden"] is True
    assert seen["year_hidden"] is True
    assert seen["prefill"] == before["size"]
    assert seen["display_rect"] == QRectF(0.0, 0.0, 3500.0, 2200.0)
    assert seen["committed_size"] == before["size"]
    assert seen["canvas_rect"] == before["canvas_rect"]
    assert seen["scene_rect"] == before["scene_rect"]
    assert seen["plan_revision"] == before["plan_revision"]
    assert seen["dirty"] is False
    assert seen["depth"] == before["depth"]
    assert seen["undo_description"] == before["undo_description"]
    assert seen["transform"] == transform
    assert seen["viewport_size"] == viewport_size
    assert seen["scroll"] == before["scroll"]
    assert seen["recovery_canvas"] == {"width": 4000.0, "height": 3000.0}
    assert seen["snapshot_canvas"] == {"width": 4000.0, "height": 3000.0}
    assert seen["summary_canvas"] == (4000.0, 3000.0)

    assert QRectF(scene.display_canvas_rect()) == before["canvas_rect"]
    assert (scene.width_cm, scene.height_cm) == before["size"]
    assert QRectF(scene.canvas_rect) == before["canvas_rect"]
    assert QRectF(scene.sceneRect()) == before["scene_rect"]
    assert scene.plan_revision == before["plan_revision"]
    assert pm.is_dirty is False
    assert _depth(window) == before["depth"]
    assert view.command_manager.undo_description == before["undo_description"]
    assert QTransform(view.viewportTransform()) == transform
    assert view.viewport().size() == viewport_size
    assert _scroll_values(window) == before["scroll"]
    assert _plan_snapshot(window) == before["snapshot"]

    window.canvas_view.command_manager.undo()
    assert (scene.width_cm, scene.height_cm) == (5000.0, 3000.0)
    assert QRectF(scene.display_canvas_rect()) == scene.canvas_rect
    window.canvas_view.command_manager.redo()
    assert (scene.width_cm, scene.height_cm) == (4000.0, 3000.0)


def test_canvas_size_dialog_ok_commits_one_undo_step(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = window.canvas_scene
    depth = _depth(window)
    during: dict[str, Any] = {}

    def fake_exec(dialog: NewProjectDialog) -> QDialog.DialogCode:
        dialog.width_spinbox.setValue(35.0)
        dialog.height_spinbox.setValue(22.0)
        during["display"] = QRectF(scene.display_canvas_rect())
        during["committed"] = (scene.width_cm, scene.height_cm)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(NewProjectDialog, "exec", fake_exec)
    window._on_canvas_size()

    assert during == {"display": QRectF(0.0, 0.0, 3500.0, 2200.0),
                      "committed": (5000.0, 3000.0)}
    assert (scene.width_cm, scene.height_cm) == (3500.0, 2200.0)
    assert QRectF(scene.display_canvas_rect()) == QRectF(0.0, 0.0, 3500.0, 2200.0)
    assert _depth(window) == depth + 1
    assert window._project_manager.is_dirty
    assert window.canvas_view.command_manager.undo_description == "Resize canvas"

    window.canvas_view.command_manager.undo()
    assert (scene.width_cm, scene.height_cm) == (5000.0, 3000.0)
    assert QRectF(scene.display_canvas_rect()) == QRectF(0.0, 0.0, 5000.0, 3000.0)
    window.canvas_view.command_manager.redo()
    assert (scene.width_cm, scene.height_cm) == (3500.0, 2200.0)


def test_canvas_size_dialog_unchanged_adds_no_step_and_clears_preview(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = window.canvas_scene
    seen: dict[str, Any] = {}

    def fake_exec(dialog: NewProjectDialog) -> QDialog.DialogCode:
        dialog.width_spinbox.setValue(35.0)
        seen["preview"] = QRectF(scene.display_canvas_rect())
        dialog.width_spinbox.setValue(50.0)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(NewProjectDialog, "exec", fake_exec)
    window._on_canvas_size()

    assert seen["preview"] == QRectF(0.0, 0.0, 3500.0, 3000.0)
    assert (scene.width_cm, scene.height_cm) == (5000.0, 3000.0)
    assert QRectF(scene.display_canvas_rect()) == scene.canvas_rect
    assert _depth(window) == 0
    assert not window._project_manager.is_dirty


def test_canvas_size_dialog_refusal_restores_committed_plan(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    import open_garden_planner.ui.dialogs as dialogs

    scene = window.canvas_scene
    seen: dict[str, Any] = {}
    _FakePreviewSizeDialog.preview_size = (2500.0, 2000.0)
    _FakePreviewSizeDialog.answer_size = (25.0, 25.0)
    _FakePreviewSizeDialog.on_exec = lambda: seen.update(
        display=QRectF(scene.display_canvas_rect()),
        committed=(scene.width_cm, scene.height_cm),
    )
    monkeypatch.setattr(dialogs, "NewProjectDialog", _FakePreviewSizeDialog)
    window.statusBar().clearMessage()

    window._on_canvas_size()

    assert seen == {"display": QRectF(0.0, 0.0, 2500.0, 2000.0),
                    "committed": (5000.0, 3000.0)}
    assert (scene.width_cm, scene.height_cm) == (5000.0, 3000.0)
    assert QRectF(scene.display_canvas_rect()) == scene.canvas_rect
    assert _depth(window) == 0
    assert not window._project_manager.is_dirty
    assert window.statusBar().currentMessage()


# --------------------------------------------------------------------------- New Project


def test_new_project_live_preview_cancel_restores_old_plan(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_old_plan(window, guide=True)
    transform, viewport_size = _show_and_fit(window, qtbot)
    scene = window.canvas_scene
    view = window.canvas_view
    pm = window._project_manager
    before_snapshot = _plan_snapshot(window)
    before = {
        "size": (scene.width_cm, scene.height_cm),
        "canvas_rect": QRectF(scene.canvas_rect),
        "scene_rect": QRectF(scene.sceneRect()),
        "plan_revision": scene.plan_revision,
        "depth": _depth(window),
        "undo_description": view.command_manager.undo_description,
        "dirty": pm.is_dirty,
        "scroll": _scroll_values(window),
        "guides": [(g.is_horizontal, g.position) for g in scene.guide_lines],
    }
    seen: dict[str, Any] = {}

    def fake_exec(dialog: NewProjectDialog) -> QDialog.DialogCode:
        seen["title"] = dialog.windowTitle()
        seen["hint_hidden"] = dialog.info_label.isHidden()
        seen["year_hidden"] = dialog.year_group.isHidden()
        seen["prefill"] = (dialog.width_cm, dialog.height_cm)
        dialog.width_spinbox.setValue(12.0)
        dialog.height_spinbox.setValue(8.0)
        seen["display"] = QRectF(scene.display_canvas_rect())
        seen["committed"] = (scene.width_cm, scene.height_cm)
        seen["canvas_rect"] = QRectF(scene.canvas_rect)
        seen["scene_rect"] = QRectF(scene.sceneRect())
        seen["plan_revision"] = scene.plan_revision
        seen["dirty"] = pm.is_dirty
        seen["depth"] = _depth(window)
        seen["undo_description"] = view.command_manager.undo_description
        seen["transform"] = QTransform(view.viewportTransform())
        seen["scroll"] = _scroll_values(window)
        seen["snapshot"] = _plan_snapshot(window)
        seen["recovery_canvas"] = pm.recovery_dict(scene)["canvas"]
        snapshot = pm.snapshot_dict(scene)
        summary = plan_summary_from_snapshot(snapshot)
        seen["summary_canvas"] = (summary.canvas_width_cm, summary.canvas_height_cm)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(NewProjectDialog, "exec", fake_exec)
    assert window._on_new_project() is False

    assert seen["title"] == "New Project"
    assert seen["hint_hidden"] is False
    assert seen["year_hidden"] is False
    assert seen["prefill"] == before["size"]
    assert seen["display"] == QRectF(0.0, 0.0, 1200.0, 800.0)
    assert seen["committed"] == before["size"]
    assert seen["canvas_rect"] == before["canvas_rect"]
    assert seen["scene_rect"] == before["scene_rect"]
    assert seen["plan_revision"] == before["plan_revision"]
    assert seen["dirty"] is True
    assert seen["depth"] == before["depth"]
    assert seen["undo_description"] == before["undo_description"]
    assert seen["transform"] == transform
    assert seen["scroll"] == before["scroll"]
    assert seen["snapshot"] == before_snapshot
    assert seen["recovery_canvas"] == {"width": 4000.0, "height": 3000.0}
    assert seen["summary_canvas"] == (4000.0, 3000.0)

    assert QRectF(scene.display_canvas_rect()) == before["canvas_rect"]
    assert (scene.width_cm, scene.height_cm) == before["size"]
    assert QRectF(scene.canvas_rect) == before["canvas_rect"]
    assert QRectF(scene.sceneRect()) == before["scene_rect"]
    assert scene.plan_revision == before["plan_revision"]
    assert pm.is_dirty is True
    assert _depth(window) == before["depth"]
    assert view.command_manager.undo_description == before["undo_description"]
    assert QTransform(view.viewportTransform()) == transform
    assert view.viewport().size() == viewport_size
    assert _scroll_values(window) == before["scroll"]
    assert _plan_snapshot(window) == before_snapshot
    assert [(g.is_horizontal, g.position) for g in scene.guide_lines] == before["guides"]


def test_new_project_live_preview_ok_replaces_document(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_old_plan(window, guide=True)
    scene = window.canvas_scene
    seen: dict[str, Any] = {}

    def fake_exec(dialog: NewProjectDialog) -> QDialog.DialogCode:
        seen["hint_hidden"] = dialog.info_label.isHidden()
        seen["year_hidden"] = dialog.year_group.isHidden()
        seen["prefill"] = (dialog.width_cm, dialog.height_cm)
        dialog.width_spinbox.setValue(12.0)
        dialog.height_spinbox.setValue(8.0)
        seen["display"] = QRectF(scene.display_canvas_rect())
        seen["committed"] = (scene.width_cm, scene.height_cm)
        seen["snapshot_canvas"] = window._project_manager.snapshot_dict(scene)["canvas"]
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(NewProjectDialog, "exec", fake_exec)
    assert window._on_new_project() is True

    assert seen == {
        "hint_hidden": False,
        "year_hidden": False,
        "prefill": (4000.0, 3000.0),
        "display": QRectF(0.0, 0.0, 1200.0, 800.0),
        "committed": (4000.0, 3000.0),
        "snapshot_canvas": {"width": 4000.0, "height": 3000.0},
    }
    assert (scene.width_cm, scene.height_cm) == (1200.0, 800.0)
    assert QRectF(scene.display_canvas_rect()) == QRectF(0.0, 0.0, 1200.0, 800.0)
    assert scene.canvas_rect == QRectF(0.0, 0.0, 1200.0, 800.0)
    assert scene.sceneRect() == QRectF(-600.0, -400.0, 2400.0, 1600.0)
    assert not window._project_manager.is_dirty
    assert _depth(window) == 0
    assert window.canvas_view.command_manager.undo_description is None
    assert scene.guide_lines == []


def test_new_project_failure_restores_old_plan(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    import open_garden_planner.ui.dialogs as dialogs

    _seed_old_plan(window, guide=True)
    scene = window.canvas_scene
    pm = window._project_manager
    before_snapshot = _plan_snapshot(window)
    before_guides = [(g.is_horizontal, g.position) for g in scene.guide_lines]
    before_depth = _depth(window)
    errors: list[tuple[Any, ...]] = []
    monkeypatch.setattr(
        QMessageBox, "critical", staticmethod(lambda *args: errors.append(args))
    )
    seen: dict[str, Any] = {}
    _FakePreviewSizeDialog.preview_size = (2500.0, 2000.0)
    _FakePreviewSizeDialog.answer_size = (25.0, 25.0)
    _FakePreviewSizeDialog.on_exec = lambda: seen.update(
        display=QRectF(scene.display_canvas_rect()),
        committed=(scene.width_cm, scene.height_cm),
    )
    monkeypatch.setattr(dialogs, "NewProjectDialog", _FakePreviewSizeDialog)

    assert window._on_new_project() is False

    assert seen == {"display": QRectF(0.0, 0.0, 2500.0, 2000.0),
                    "committed": (4000.0, 3000.0)}
    assert len(errors) == 1
    assert (scene.width_cm, scene.height_cm) == (4000.0, 3000.0)
    assert QRectF(scene.display_canvas_rect()) == scene.canvas_rect
    assert _plan_snapshot(window) == before_snapshot
    assert [(g.is_horizontal, g.position) for g in scene.guide_lines] == before_guides
    assert pm.is_dirty is True
    assert _depth(window) == before_depth
