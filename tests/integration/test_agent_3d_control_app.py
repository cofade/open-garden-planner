"""The 3D workspace tools on the real app over real MCP (#835), and the app's own menu.

Under the offscreen platform the real engine cannot render, so the one thing proven here
without a stand-in is the refusal an agent gets while 3D is not open: the tools refuse at
once with the blocker's sentence and start nothing. The mode switch, the Garden Plan tab
and the menu entries run on the workspace's stand-in engine (the seam), exactly as the
parity scenarios do (``tests/parity/scenarios/view3d.py``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from open_garden_planner.ui.view3d.workspace import View3DState, WorkspaceMode
from tests.parity.harness import Harness, harness, pump_until
from tests.parity.scenarios.view3d import _quiet, _ready


@pytest.fixture()
def h(qtbot: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    with harness(qtbot, monkeypatch, tmp_path) as built:
        yield built


def _tab_names(h: Harness) -> list[str]:
    tabs = h.app._tab_widget
    return [tabs.tabText(i) for i in range(tabs.count())]


def test_over_real_mcp_every_engine_tool_refuses_at_once_while_3d_was_never_opened(h: Harness) -> None:
    workspace = h.app._workspace
    assert workspace.view3d_state is View3DState.NOT_STARTED
    state = h.setup("get_3d_state")
    assert state["engine_state"] == "not_started" and state["blocker"] == "not_open"
    for tool, arguments in (
            ("reset_3d_view", {}), ("set_3d_walk", {"on": True}),
            ("set_3d_walk_pitch", {"pitch_deg": 10}),
            ("set_3d_analysis", {"sun_path": True}), ("set_3d_years_ahead", {"years": 1}),
            ("set_3d_photo_mode", {"on": True}), ("save_3d_photo", {"file_path": str(h.files / "a.png")}),
            ("record_3d_tour", {"file_path": str(h.files / "t"), "format": "png"})):
        result = h.call(tool, arguments)
        assert result.is_error and "The 3D view is not open" in result.text, tool
        assert "set_workspace_mode" in result.text, "it says how to open it"
        assert result.pushes == 0
    assert workspace.view3d_state is View3DState.NOT_STARTED, "no refusal started an engine"
    assert workspace.mode is WorkspaceMode.PLAN


def test_walk_pitch_rejects_boolean_without_a_camera_change(h: Harness) -> None:
    _quiet(h)
    h.setup("set_workspace_mode", {"mode": "3d"})
    _ready(h)
    h.setup("set_3d_walk", {"on": True})
    before = h.app._workspace.walk.camera()
    result = h.call("set_3d_walk_pitch", {"pitch_deg": True})
    assert result.is_error and result.pushes == 0
    assert h.app._workspace.walk.camera() == before


def test_a_photo_over_real_mcp_keeps_the_jpeg_after_trailing_dots_and_replaces_a_file(
    h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The format is chosen from the name Windows creates, and an existing file is replaced."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    _quiet(h)
    h.setup("set_workspace_mode", {"mode": "3d"})
    _ready(h)
    first = h.setup(
        "save_3d_photo", {"file_path": "~/photo.jpg...", "size": "1080p"}
    )
    target = Path(first["file_path"])
    assert target.name == "photo.jpg" and target.exists()
    target.write_bytes(b"old")
    second = h.setup("save_3d_photo", {"file_path": str(target), "size": "1080p"})
    assert second["file_path"] == str(target)
    assert target.read_bytes() != b"old"


def test_the_tool_brings_the_garden_plan_tab_back_and_the_menu_does_the_same(h: Harness) -> None:
    from open_garden_planner.ui.operations.binding import OP_PROPERTY

    _quiet(h)
    workspace, tabs = h.app._workspace, h.app._tab_widget
    assert tabs.count() > 1, _tab_names(h)
    tabs.setCurrentIndex(tabs.count() - 1)
    result = h.call("set_workspace_mode", {"mode": "3d"})
    assert not result.is_error, result.text
    assert workspace.mode is WorkspaceMode.VIEW3D and tabs.currentIndex() == 0
    assert result.value()["garden_plan_tab_switched"] is True
    _ready(h)
    # View > Workspace > Plan with another tab in front: the pane's own action is the same body
    tabs.setCurrentIndex(1)
    plan, _view3d, split = workspace.mode_actions()
    assert plan.property(OP_PROPERTY) == "set_workspace_mode"
    split.trigger()
    assert workspace.mode is WorkspaceMode.SPLIT and tabs.currentIndex() == 0
    # View > 3D View: from the plan it opens Split; in 3D or Split it only brings the tab back
    plan.trigger()
    tabs.setCurrentIndex(1)
    h.app._view3d_action.trigger()
    assert workspace.mode is WorkspaceMode.SPLIT and tabs.currentIndex() == 0
    tabs.setCurrentIndex(1)
    h.app._view3d_action.trigger()
    assert workspace.mode is WorkspaceMode.SPLIT and tabs.currentIndex() == 0
    h.app._view3d_action.trigger()   # nothing left to change: no error, no change
    assert workspace.mode is WorkspaceMode.SPLIT


def test_the_menu_entries_name_the_operation_they_run(h: Harness) -> None:
    from open_garden_planner.ui.operations.binding import OP_PROPERTY, VIEW_ONLY_PROPERTY

    workspace = h.app._workspace
    declared = {
        "set_workspace_mode": [*workspace.mode_actions(), h.app._view3d_action],
        "reset_3d_view": [workspace.reset_view_action],
        "set_3d_walk": [workspace.walk_action],
        "set_3d_analysis": [*workspace.drape_actions.values(), workspace.sun_path_action,
                            workspace.sweep_action, workspace.cutaway_action],
        "set_3d_years_ahead": [*workspace.jump_actions.values(), workspace.back_action],
        "set_3d_weather": [*workspace.living.actions.values(), workspace.living.life_action],
        "set_3d_photo_mode": [workspace.capture.photo_action],
    }
    for operation, actions in declared.items():
        assert actions and all(a.property(OP_PROPERTY) == operation for a in actions), operation
    assert workspace.capture.tour_action.property(VIEW_ONLY_PROPERTY)


# ── an agent's recording, seen and cancelled by the owner (#835 review, P1-2) ──


def _agent_records(h: Harness, name: str) -> Any:
    """3D open in Split, then a long PNG tour started by the agent's tool."""
    _quiet(h)
    h.setup("set_workspace_mode", {"mode": "split"})
    _ready(h)
    h.setup("record_3d_tour", {"format": "png", "duration_s": 600.0, "fps": 24,
                               "size": "1280x720", "file_path": str(h.files / name)})
    capture = h.app._workspace.capture
    assert capture.recording_file
    return capture


def _end(capture: Any) -> None:
    if capture.recording:
        capture.cancel_recording()
        pump_until(lambda: not capture.recording, 30.0, "the recording to end")


def test_an_agents_recording_shows_its_notice_and_the_owners_cancel_stops_it(h: Harness) -> None:
    capture = _agent_records(h, "seen")
    workspace = h.app._workspace
    notice = workspace.recording_notice
    try:
        assert notice is not None
        pump_until(notice.isVisible, 10.0, "the recording notice to show")
        assert "camera tour is being recorded" in notice.text()
        writer = capture._recorder._writer
        released: list[bool] = []
        writer.destroyed.connect(lambda *_a: released.append(True))
        notice.cancel_button.click()
        pump_until(lambda: not capture.recording, 30.0, "the recording to end")
        pump_until(lambda: bool(released), 10.0, "the writer to be released")
        state = h.setup("get_3d_state")
        assert state["recording"] is False and state["last_recording"]["outcome"] == "cancelled"
        assert not notice.isVisible(), "the notice goes with the recording"
    finally:
        _end(capture)


def test_a_pane_control_refused_by_a_recording_points_at_the_notice(h: Harness) -> None:
    capture = _agent_records(h, "pointed")
    workspace = h.app._workspace
    try:
        h.app.statusBar().clearMessage()
        workspace.reset_view_action.trigger()
        notice = workspace.recording_notice
        assert notice is not None and notice.isVisible() and notice.highlighted
        assert "recording notice" in h.app.statusBar().currentMessage()
        # View > 3D View is refused too, and says the same
        h.app.statusBar().clearMessage()
        h.app._view3d_action.trigger()
        assert "recording notice" in h.app.statusBar().currentMessage()
        h.setup("cancel_3d_recording")
        pump_until(lambda: not capture.recording, 30.0, "the recording to end")
        assert h.app.statusBar().currentMessage() == "", "the word goes with the recording"
    finally:
        _end(capture)


def test_an_agent_cannot_hide_the_recording_behind_another_tab(h: Harness) -> None:
    capture = _agent_records(h, "kept")
    tabs = h.app._tab_widget
    try:
        result = h.call("set_view_state", {"tab": "calendar"})
        assert result.is_error and "cancel_3d_recording" in result.text
        assert tabs.currentIndex() == 0 and capture.recording_file
        assert not h.call("set_view_state", {"tab": "plan"}).is_error, "the plan tab stays allowed"
        # the preview would hide the pane's strip, with the notice and its Cancel
        preview = h.call("set_view_state", {"fullscreen_preview": True})
        assert preview.is_error and "cancel_3d_recording" in preview.text
        assert not h.app._preview_mode
        # the owner's own F11 goes through (and leaves again the same way)
        h.app._preview_action.trigger()
        assert h.app._preview_mode
        h.app._preview_action.trigger()
        assert not h.app._preview_mode
    finally:
        _end(capture)


def test_the_owners_ctrl_2_switches_the_tab_and_the_recording_waits(h: Harness) -> None:
    from PyQt6.QtGui import QKeySequence

    capture = _agent_records(h, "waits")
    tabs = h.app._tab_widget
    try:
        ctrl_2 = next(a for a in h.app.actions() if a.shortcut() == QKeySequence("Ctrl+2"))
        ctrl_2.trigger()
        assert tabs.currentIndex() == 1, "the owner's own switch is allowed"
        pump_until(lambda: h.setup("get_3d_state")["paused"], 30.0, "the recording to wait")
        state = h.setup("get_3d_state")
        assert state["paused_reason"] == "view_hidden" and state["recording"] is True
        assert "paused" in h.app.statusBar().currentMessage()
        tabs.setCurrentIndex(0)
        pump_until(lambda: not h.setup("get_3d_state")["paused"], 30.0, "the recording to go on")
        assert "paused" not in h.app.statusBar().currentMessage()
    finally:
        _end(capture)


def test_an_agent_cannot_start_a_recording_the_preview_would_hide(h: Harness) -> None:
    """#835 review r2: the fullscreen preview hides the pane's strip, with the recording's
    notice and its Cancel, so record_3d_tour is refused while it is on."""
    _quiet(h)
    h.setup("set_workspace_mode", {"mode": "split"})
    _ready(h)
    h.setup("set_view_state", {"fullscreen_preview": True})
    try:
        result = h.call("record_3d_tour", {"format": "png", "duration_s": 1.0, "fps": 24,
                                           "file_path": str(h.files / "hidden")})
        assert result.is_error and "set_view_state(fullscreen_preview=false)" in result.text
        assert not h.app._workspace.capture.recording
        assert not (h.files / "hidden").exists()
    finally:
        h.setup("set_view_state", {"fullscreen_preview": False})
    assert not h.call("record_3d_tour", {"format": "png", "duration_s": 1.0, "fps": 24,
                                         "file_path": str(h.files / "shown")}).is_error
    _end(h.app._workspace.capture)



def test_a_growth_jump_stops_the_toolbars_year_animation(h: Harness) -> None:
    """#835 review r6: the year animation moves the date at its next tick, which ends a
    jump (``GrowthJump._on_date``); a jump stops it, as it stops a day sweep. A day
    animation moves only the time and plays on."""
    from PyQt6.QtTest import QTest

    from open_garden_planner.core.playback import PlaybackMode

    _quiet(h)
    h.setup("set_workspace_mode", {"mode": "split"})
    _ready(h)
    workspace, toolbar = h.app._workspace, h.app._sun_toolbar
    toolbar.set_playback_mode(PlaybackMode.YEAR)
    toolbar.set_animation_active(True)
    try:
        assert toolbar.animation_active
        workspace.jump_actions[1].trigger()
        assert not toolbar.animation_active, "the year animation stopped"
        origin = workspace.growth.origin
        assert origin is not None
        QTest.qWait(400)   # several animation ticks would have come by now
        assert workspace.growth.origin == origin, "the jump survived the animation"
        workspace.back_action.trigger()
        toolbar.set_playback_mode(PlaybackMode.DAY)
        toolbar.set_animation_active(True)
        workspace.jump_actions[1].trigger()
        assert toolbar.animation_active, "a day animation plays on"
    finally:
        toolbar.set_animation_active(False)
        if workspace.growth.origin is not None:
            workspace.back_action.trigger()
