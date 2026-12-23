"""The 3D workspace's remote control (#835, ADR-084): the eleven operations on the real
workspace and its coordinators, the engine replaced at the seam (``CapturingHost``).

What is pinned: every engine-dependent operation refuses with the blocker's code and
sentence while 3D is not open (and starts nothing), each operation's effect reaches the
host the way the pane's own control does, a recording refuses everything but the read and
the cancel, a tour is started and returned at once and reports its progress, and the
pane's own controls run the same bodies (a control refused during a recording stays as it
was). The same tools over real MCP, on the real app, are in ``tests/parity`` (G5) and in
``test_agent_3d_control_app.py``. The real engine's pictures are in
``test_agent_3d_control_render.py`` (the render tier).
"""

from __future__ import annotations

import contextlib
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QTabWidget, QWidget

from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.operations import view3d as operations
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.view3d.quick3d.lifecycle import CaptureIncomplete, HostStateError
from open_garden_planner.ui.view3d.workspace import View3DState, WorkspaceMode
from open_garden_planner.ui.view3d.workspace_capture import BLOCKERS
from tests.integration.test_directors_cut import Rig
from tests.integration.test_view3d_analysis import BERLIN

TOOLS_OF_THE_ENGINE = (
    ("set_3d_walk_pitch", {"pitch_deg": 20}),
    ("reset_3d_view", {}),
    ("set_3d_walk", {"on": True}),
    ("set_3d_analysis", {"sun_path": True}),
    ("set_3d_years_ahead", {"years": 1}),
    ("set_3d_photo_mode", {"on": True}),
    ("save_3d_photo", {}),
    ("record_3d_tour", {}),
)
#: Every operation a recording refuses (the read and the cancel stay open).
REFUSED_WHILE_RECORDING = (
    ("set_3d_walk_pitch", {"pitch_deg": 20}),
    ("set_workspace_mode", {"mode": "plan"}),
    ("reset_3d_view", {}),
    ("set_3d_walk", {"on": True}),
    ("set_3d_analysis", {"sun_path": True}),
    ("set_3d_years_ahead", {"years": 1}),
    ("set_3d_weather", {"weather": "rain"}),
    ("set_3d_photo_mode", {"on": True}),
    ("save_3d_photo", {"file_path": "x.png"}),
)


class ThreeDRig(Rig):
    """The director's-cut rig with the garden at Berlin (the sun needs a place) and the
    context an operation runs with: the workspace, the clock and a tab widget."""

    def __init__(self, view: CanvasView, qtbot: Any, folder: Path) -> None:
        super().__init__(view, qtbot, folder, location=dict(BERLIN))
        # the app's tab widget, as far as an operation looks at it: which tab is in front
        self.tabs = QTabWidget()
        self.tabs.addTab(QWidget(), "Garden Plan")
        self.tabs.addTab(QWidget(), "Tasks")
        qtbot.addWidget(self.tabs)
        manager = SimpleNamespace(current_file=None, file_stem="plan")
        self.ctx = OpContext(SimpleNamespace(
            _workspace=self.workspace, _sim_clock=self.clock, _tab_widget=self.tabs,
            _project_manager=manager))

    def _factory(self, prefer_software: bool) -> tuple[Any, Any]:
        if self.fail_next is not None:   # the seam's own way to an engine that cannot start
            error, self.fail_next = self.fail_next, None
            raise error
        return super()._factory(prefer_software)

    def run(self, name: str, **params: Any) -> dict[str, Any]:
        return OPERATIONS[name].fn(self.ctx, **params)

    def refusal(self, name: str, **params: Any) -> OperationRefused:
        with pytest.raises(OperationRefused) as caught:
            self.run(name, **params)
        return caught.value

    def open_by_tool(self, mode: str = "3d") -> None:
        """What an agent does: ``set_workspace_mode``, then wait for the engine."""
        self.run("set_workspace_mode", mode=mode)
        self.wait_ready()

    def wait_ready(self) -> None:
        self.settle(150)
        self.host.health_now.frames_presented = 3
        self.workspace._poll_health()
        self.qtbot.waitUntil(lambda: self.workspace.capture.capture_blocker() is None, timeout=5000)

    def state(self) -> dict[str, Any]:
        return self.run("get_3d_state")


@pytest.fixture()
def rig(canvas: CanvasView, qtbot: Any, tmp_path: Path) -> ThreeDRig:
    return ThreeDRig(canvas, qtbot, tmp_path)


# ── 3D is not open ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(("name", "params"), TOOLS_OF_THE_ENGINE)
def test_without_the_3d_view_each_tool_refuses_with_the_blocker_and_starts_nothing(
        rig: ThreeDRig, name: str, params: dict[str, Any]) -> None:
    refused = rig.refusal(name, **params)
    assert refused.code == "not_open"
    assert BLOCKERS["not_open"] in str(refused) and "set_workspace_mode" in str(refused)
    assert rig.factory_calls == [], "a refused call starts no engine"
    assert rig.workspace.mode is WorkspaceMode.PLAN
    assert rig.workspace.view3d_state is View3DState.NOT_STARTED


def test_when_3d_cannot_start_on_this_computer_they_say_so(rig: ThreeDRig) -> None:
    rig.fail_next = ImportError("no graphics device")
    rig.run("set_workspace_mode", mode="3d")
    assert rig.state()["engine_state"] == "failed"
    for name, params in TOOLS_OF_THE_ENGINE:
        refused = rig.refusal(name, **params)
        assert refused.code == "unavailable" and BLOCKERS["unavailable"] in str(refused), name
    assert rig.state()["blocker"] == "unavailable"


def test_the_weather_needs_no_engine_and_is_applied_when_it_runs(rig: ThreeDRig) -> None:
    chosen: list[str] = []
    rig.workspace.living.weather_chosen.connect(chosen.append)
    assert rig.run("set_3d_weather", weather="rain", wildlife=False) == {
        "action": "set_3d_weather", "weather": "rain", "wildlife": False}
    assert chosen == ["rain"], "the app stores a concrete choice with the plan from this signal"
    assert rig.factory_calls == []
    rig.open_by_tool()
    assert rig.workspace.look.weather == "rain" and rig.host.life[-1] is False


@pytest.mark.parametrize(("params", "code"), [
    ({}, "nothing_given"),
    ({"weather": "hail"}, "unknown_weather"),
    ({"wildlife": "yes"}, "not_a_flag"),
    ({"weather": "clear", "wildlife": True}, "unchanged"),
])
def test_a_weather_request_that_is_wrong_or_changes_nothing_is_refused(
        rig: ThreeDRig, params: dict[str, Any], code: str) -> None:
    assert rig.refusal("set_3d_weather", **params).code == code
    assert rig.workspace.living.weather_choice == "clear" and rig.workspace.living.life_enabled


# ── the mode and the tab ─────────────────────────────────────────────────────


def test_set_workspace_mode_switches_the_mode_the_tab_and_reports_the_engine(rig: ThreeDRig) -> None:
    rig.tabs.setCurrentIndex(1)   # the Tasks tab in front: the 3D view is not visible
    answer = rig.run("set_workspace_mode", mode="split")
    assert answer["mode"] == "split" and answer["mode_changed"] and answer["garden_plan_tab_switched"]
    assert rig.workspace.mode is WorkspaceMode.SPLIT and rig.tabs.currentIndex() == 0
    assert answer["engine_state"] in ("starting", "running") and answer["picture_ready"] is False
    assert rig.factory_calls == [False], "the engine started, once"
    for target in ("3d", "plan", "split"):
        rig.run("set_workspace_mode", mode=target)
        assert rig.workspace.mode.value == target
    assert rig.factory_calls == [False], "switching modes builds no second engine"


def test_in_the_right_mode_with_another_tab_in_front_it_only_brings_the_tab_back(rig: ThreeDRig) -> None:
    rig.run("set_workspace_mode", mode="3d")
    rig.tabs.setCurrentIndex(1)
    answer = rig.run("set_workspace_mode", mode="3d")
    assert answer["mode_changed"] is False and answer["garden_plan_tab_switched"] is True
    assert rig.tabs.currentIndex() == 0


def test_a_mode_that_is_already_shown_and_an_unknown_mode_are_refused(rig: ThreeDRig) -> None:
    assert rig.refusal("set_workspace_mode", mode="plan").code == "unchanged"
    assert rig.refusal("set_workspace_mode", mode="side by side").code == "unknown_mode"
    assert rig.workspace.mode is WorkspaceMode.PLAN and rig.factory_calls == []


def test_the_mode_actions_of_the_pane_run_the_same_operation(rig: ThreeDRig) -> None:
    """The pane's own switch (and Alt+1/2/3) is ``set_workspace_mode``: the same body,
    refused while a recording runs and then left as it was."""
    plan, view3d, split = rig.workspace.mode_actions()
    split.trigger()
    assert rig.workspace.mode is WorkspaceMode.SPLIT and split.isChecked()
    rig.wait_ready()
    capture = rig.workspace.capture
    from open_garden_planner.core.camera_path import HeldCamera, TourSpec
    from open_garden_planner.ui.view3d.video_writer import NullWriter

    capture.start_tour(TourSpec(HeldCamera(capture.camera_key()), 5.0, 24), (64, 36), NullWriter())
    assert capture.recording and capture.recording_file
    view3d.trigger()
    assert rig.workspace.mode is WorkspaceMode.SPLIT and split.isChecked() and not view3d.isChecked()
    capture.cancel_recording()
    rig.qtbot.waitUntil(lambda: not capture.recording, timeout=20000)
    view3d.trigger()
    assert rig.workspace.mode is WorkspaceMode.VIEW3D


# ── the camera, the walk and the analysis ────────────────────────────────────


def test_reset_3d_view_frames_the_plan_again_and_leaves_walk_mode(rig: ThreeDRig) -> None:
    rig.bed()
    rig.open_by_tool()
    workspace = rig.workspace
    framed = workspace.camera.pose
    workspace.camera.orbit(120.0, 30.0)
    workspace.camera.snap()
    assert workspace.set_walking(True)
    assert rig.run("reset_3d_view") == {"action": "reset_3d_view", "mode": "3d", "walking": False}
    assert workspace.camera.goal == framed and not workspace.walking


def test_walk_pitch_reaches_the_host_without_moving_the_eye(rig: ThreeDRig) -> None:
    rig.open_by_tool()
    tool = "set_3d_walk_pitch"
    assert rig.refusal(tool, pitch_deg=30).code == "not_walking"
    rig.run("set_3d_walk", on=True)
    walk = rig.workspace.walk
    before = walk.state
    eye = walk.camera()[0]
    for angle in (-80, 0, 80):
        assert rig.run(tool, pitch_deg=angle) == {"action": tool, "pitch_deg": angle}
        assert walk.state.pitch_deg == angle and walk.state.yaw_deg == before.yaw_deg
        assert rig.host.cameras[-1] == walk.camera()
        assert walk.camera()[0] == eye
        assert rig.refusal(tool, pitch_deg=angle).code == "unchanged"
    for bad in (-81, 81, True, float("nan"), float("inf")):
        assert rig.refusal(tool, pitch_deg=bad).code == "invalid_value"
        assert walk.state.pitch_deg == 80


def test_walking_has_three_eye_heights_and_a_refusal_changes_nothing(
        rig: ThreeDRig, monkeypatch: pytest.MonkeyPatch) -> None:
    rig.open_by_tool()
    workspace = rig.workspace
    assert rig.refusal("set_3d_walk", on=True, eye_height_cm=170.0).code == "bad_eye_height"
    assert rig.refusal("set_3d_walk", on=False).code == "unchanged"
    answer = rig.run("set_3d_walk", on=True, eye_height_cm=110.0)
    assert answer == {"action": "set_3d_walk", "walking": True, "eye_height_cm": 110.0}
    assert rig.run("set_3d_walk", on=True, eye_height_cm=150.0)["eye_height_cm"] == 150.0
    assert rig.run("set_3d_walk", on=False)["walking"] is False
    # no free ground: walking is refused, and the height that came with it is not kept
    monkeypatch.setattr(workspace._walk_coordinator.walk, "enter", lambda *_a, **_k: False)
    refused = rig.refusal("set_3d_walk", on=True, eye_height_cm=165.0)
    assert refused.code == "no_ground" and "no free ground" in str(refused)
    assert not workspace.walking and workspace.eye_height_cm == 150.0


def test_the_analysis_switches_reach_the_host_and_the_pane_menu(rig: ThreeDRig) -> None:
    rig.bed()
    rig.open_by_tool()
    workspace, host = rig.workspace, rig.host
    answer = rig.run("set_3d_analysis", ground_overlay="shadows", sun_path=True, cutaway=True)
    assert answer == {"action": "set_3d_analysis", "ground_overlay": "shadows", "sun_path": True,
                      "sweeping_day": False, "cutaway": True}
    assert host.roofs_hidden is True
    assert workspace.analysis.drape_mode.value == "shadows"
    assert workspace.sun_path_action.isChecked() and workspace.cutaway_action.isChecked()
    assert [a.isChecked() for a in workspace.drape_actions.values()] == [False, True, False]
    start = rig.clock.time_of_day
    sweep = rig.run("set_3d_analysis", sweep_day=True)
    assert sweep["sweeping_day"] is True and sweep["ground_overlay"] == "sun_hours"
    assert rig.run("set_3d_analysis", sweep_day=False)["sweeping_day"] is False
    assert rig.clock.time_of_day == start, "the sweep gives the time of day back"


@pytest.mark.parametrize(("params", "code"), [
    ({}, "nothing_given"),
    ({"ground_overlay": "lava"}, "bad_overlay"),
    ({"cutaway": 1}, "not_a_flag"),
    ({"sweep_day": True, "ground_overlay": "shadows"}, "conflict"),
    ({"ground_overlay": "none", "sun_path": False, "cutaway": False}, "unchanged"),
])
def test_analysis_requests_that_are_wrong_or_change_nothing_are_refused(
        rig: ThreeDRig, params: dict[str, Any], code: str) -> None:
    rig.open_by_tool()
    refused = rig.refusal("set_3d_analysis", **params)
    assert refused.code == code and "Nothing was changed" in str(refused)
    assert rig.workspace.analysis.drape_mode.value == "none"


def test_a_sweep_without_daylight_says_why_and_changes_nothing(rig: ThreeDRig) -> None:
    rig.location = None   # a garden with no place has no sun to sweep
    rig.open_by_tool()
    refused = rig.refusal("set_3d_analysis", sweep_day=True, cutaway=True)
    assert refused.code == "no_daylight" and "no daylight to sweep" in str(refused)
    assert not rig.workspace.analysis.sweeping and not rig.workspace.analysis.cutaway


def test_the_pane_menu_runs_the_operation_and_a_refused_switch_stays_as_it_was(rig: ThreeDRig) -> None:
    rig.open_by_tool()
    workspace = rig.workspace
    workspace.sun_path_action.trigger()
    assert workspace.analysis.sun_path_visible and workspace.sun_path_action.isChecked()
    capture = workspace.capture
    from open_garden_planner.core.camera_path import HeldCamera, TourSpec
    from open_garden_planner.ui.view3d.video_writer import NullWriter

    capture.start_tour(TourSpec(HeldCamera(capture.camera_key()), 5.0, 24), (64, 36), NullWriter())
    workspace.cutaway_action.trigger()   # the recording owns the camera: refused
    assert not workspace.analysis.cutaway and not workspace.cutaway_action.isChecked()
    capture.cancel_recording()
    rig.qtbot.waitUntil(lambda: not capture.recording, timeout=20000)


# ── the years ahead ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("years", [1, 3, 10])
def test_years_ahead_move_the_shared_sun_clock_and_zero_puts_it_back(rig: ThreeDRig, years: int) -> None:
    rig.open_by_tool()
    start = rig.clock.plan_date
    answer = rig.run("set_3d_years_ahead", years=years)
    assert rig.clock.plan_date == date(start.year + years, start.month, start.day)
    assert answer["plan_date"] == rig.clock.plan_date.isoformat()
    assert answer["start_date"] == start.isoformat() and answer["years_ahead"] == years
    state = rig.state()
    assert state["years_ahead"] == years and state["plan_date"] == answer["plan_date"]
    back = rig.run("set_3d_years_ahead", years=0)
    assert rig.clock.plan_date == start and back["start_date"] is None and back["years_ahead"] == 0


def test_two_jumps_add_up_and_a_return_without_a_jump_is_refused(rig: ThreeDRig) -> None:
    rig.open_by_tool()
    start = rig.clock.plan_date
    assert rig.refusal("set_3d_years_ahead", years=0).code == "at_start"
    rig.run("set_3d_years_ahead", years=1)
    rig.run("set_3d_years_ahead", years=3)
    assert rig.clock.plan_date.year == start.year + 4
    assert rig.refusal("set_3d_years_ahead", years=2).code == "bad_years"
    assert rig.clock.plan_date.year == start.year + 4
    rig.run("set_3d_years_ahead", years=0)
    assert rig.clock.plan_date == start


# ── photo mode and a photo ───────────────────────────────────────────────────


def test_photo_mode_and_its_settings_reach_the_host_and_the_row(rig: ThreeDRig) -> None:
    rig.open_by_tool()
    capture, host = rig.workspace.capture, rig.host
    answer = rig.run("set_3d_photo_mode", on=True, exposure_ev=1.0, vignette=0.4, grade="golden")
    assert answer["photo_mode"] is True and answer["grade"] == "golden"
    assert host.photos[-1].exposure_ev == 1.0 and host.photos[-1].grade == "golden"
    assert capture._exposure.value() == 10 and capture.photo_row_open
    blurred = rig.run("set_3d_photo_mode", on=True, blur=0.5)
    assert blurred["focus_set"] is True and host.photos[-1].depth_of_field, "a blur gets its focus"
    assert rig.run("set_3d_photo_mode", on=False)["photo_mode"] is False
    from open_garden_planner.core.scene3d.photo import NO_PHOTO

    assert host.photos[-1] == NO_PHOTO
    assert capture.settings.grade == "golden", "the settings wait for the next time"


@pytest.mark.parametrize(("params", "code"), [
    ({"exposure_ev": 2.5}, "exposure_out_of_range"),
    ({"exposure_ev": float("nan")}, "bad_exposure_ev"),
    ({"vignette": 1.5}, "vignette_out_of_range"),
    ({"blur": -0.1}, "blur_out_of_range"),
    ({"grade": "sepia"}, "unknown_grade"),
])
def test_photo_settings_out_of_range_are_refused_and_nothing_of_them_is_kept(
        rig: ThreeDRig, params: dict[str, Any], code: str) -> None:
    rig.open_by_tool()
    capture = rig.workspace.capture
    before, shown = capture.settings, len(rig.host.photos)
    refused = rig.refusal("set_3d_photo_mode", **{"on": True, "vignette": 0.2, **params})
    assert refused.code == code
    assert capture.settings == before and not capture.photo_mode and len(rig.host.photos) == shown


@pytest.mark.parametrize(("size", "pixels"), [
    ("4k", (3840, 2160)), ("1440p", (2560, 1440)), ("1080p", (1920, 1080)), ("window", (800, 500))])
def test_a_saved_photo_has_the_size_it_was_asked_for(
        rig: ThreeDRig, tmp_path: Path, size: str, pixels: tuple[int, int]) -> None:
    rig.open_by_tool()
    target = tmp_path / "pictures"
    target.mkdir()
    answer = rig.run("save_3d_photo", file_path=str(target / "photo.png"), size=size)
    assert (answer["width_px"], answer["height_px"]) == pixels and answer["size_saved"] == size
    saved = QImage(str(target / "photo.png"))
    assert (saved.width(), saved.height()) == pixels
    assert answer["file_path"] == str(target / "photo.png")


def test_a_photo_keeps_a_jpeg_suffix_and_forces_png_on_anything_else(rig: ThreeDRig, tmp_path: Path) -> None:
    rig.open_by_tool()
    jpg = rig.run("save_3d_photo", file_path=str(tmp_path / "a.JPG"), size="1080p")
    assert Path(jpg["file_path"]).suffix.lower() == ".jpg" and Path(jpg["file_path"]).exists()
    odd = rig.run("save_3d_photo", file_path=str(tmp_path / "b.txt"), size="1080p")
    assert Path(odd["file_path"]).name == "b.png" and (tmp_path / "b.png").exists()


def test_a_photo_that_memory_cannot_hold_is_saved_smaller_and_says_so(
        rig: ThreeDRig, tmp_path: Path) -> None:
    rig.open_by_tool()
    rig.host.memory_headroom = lambda: 600 * 2 ** 20   # 4K needs 776 MiB, 1440p less
    answer = rig.run("save_3d_photo", file_path=str(tmp_path / "p.png"), size="4k")
    assert answer["size_asked"] == "4k" and answer["size_saved"] in ("1440p", "1080p")
    assert answer["width_px"] < 3840
    rig.host.memory_headroom = lambda: 1 * 2 ** 20
    refused = rig.refusal("save_3d_photo", file_path=str(tmp_path / "q.png"))
    assert refused.code == "memory" and not (tmp_path / "q.png").exists()


@pytest.mark.parametrize(("error", "code"), [
    (HostStateError("minimised"), "warming_up"),
    (CaptureIncomplete("device lost"), "device_lost"),
])
def test_a_picture_that_cannot_be_had_is_a_blocker_sentence_and_no_file(
        rig: ThreeDRig, tmp_path: Path, error: Exception, code: str) -> None:
    rig.open_by_tool()
    rig.host.capture_error = error
    refused = rig.refusal("save_3d_photo", file_path=str(tmp_path / "x.png"))
    assert refused.code == code and BLOCKERS[code] in str(refused)
    assert not (tmp_path / "x.png").exists()


@pytest.mark.parametrize(("params", "code"), [
    ({"size": "8k"}, "bad_size"),
    ({"file_path": "no_such_folder/x.png"}, "bad_path"),
    ({"file_path": 7}, "bad_path"),
])
def test_a_photo_request_that_is_wrong_is_refused_before_anything_renders(
        rig: ThreeDRig, tmp_path: Path, params: dict[str, Any], code: str) -> None:
    rig.open_by_tool()
    taken = len(rig.host.pictures)
    if "file_path" in params and isinstance(params["file_path"], str):
        params = {"file_path": str(tmp_path / params["file_path"])}
    assert rig.refusal("save_3d_photo", **params).code == code
    assert len(rig.host.pictures) == taken


def test_a_file_that_cannot_be_written_is_refused_after_the_picture(
        rig: ThreeDRig, tmp_path: Path) -> None:
    rig.open_by_tool()
    folder = tmp_path / "taken.png"
    folder.mkdir()   # a folder under the file's name: the write fails
    refused = rig.refusal("save_3d_photo", file_path=str(folder), size="1080p")
    assert refused.code == "write_failed"


def test_the_save_photo_button_runs_the_operation_and_explains_a_refusal(
        rig: ThreeDRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rig.open_by_tool()
    capture = rig.workspace.capture
    warnings: list[str] = []
    monkeypatch.setattr(capture, "_warn", warnings.append)
    monkeypatch.setattr("open_garden_planner.ui.view3d.workspace_capture.QFileDialog.getSaveFileName",
                        lambda *_a, **_k: (str(tmp_path / "gui.png"), ""))
    capture.save_photo()
    assert (tmp_path / "gui.png").exists() and warnings == []
    rig.host.memory_headroom = lambda: 1 * 2 ** 20
    capture.save_photo()
    assert warnings and "graphics memory" in warnings[-1]


def _save_photo_by_button(rig: ThreeDRig, path: Path,
                          monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Click Save Photo (the file dialog answers ``path``); the warnings it showed."""
    capture = rig.workspace.capture
    warnings: list[str] = []
    monkeypatch.setattr(capture, "_warn", warnings.append)
    monkeypatch.setattr("open_garden_planner.ui.view3d.workspace_capture.QFileDialog.getSaveFileName",
                        lambda *_a, **_k: (str(path), ""))
    capture.save_photo()
    return warnings


def test_save_photo_renders_while_the_plants_are_still_forged(
        rig: ThreeDRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The owner's Save Photo renders whenever the view is shown, as it always did (P1-1 of
    the #835 review): a forge still upgrading plants holds back only an AGENT's picture."""
    rig.open_by_tool()
    capture = rig.workspace.capture
    monkeypatch.setattr(capture, "_forge_pending", lambda: 2)
    assert capture.capture_blocker() == "warming_up"   # the agent would be told to wait
    warnings = _save_photo_by_button(rig, tmp_path / "forging.png", monkeypatch)
    assert warnings == [] and (tmp_path / "forging.png").exists()
    assert rig.refusal("save_3d_photo", file_path=str(tmp_path / "agent.png")).code == "warming_up"
    assert not (tmp_path / "agent.png").exists()


def test_save_photo_renders_while_the_date_animates(
        rig: ThreeDRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The toolbar's date animation moves the clock every few milliseconds, so the 3D
    pipeline is never idle while it plays; the owner's Save Photo still renders."""
    from datetime import timedelta

    from PyQt6.QtCore import QTimer

    rig.open_by_tool()
    capture = rig.workspace.capture
    clock = rig.clock
    animation = QTimer()
    animation.setInterval(20)
    animation.timeout.connect(lambda: clock.set_datetime(clock.wall + timedelta(days=1)))
    animation.start()
    try:
        rig.qtbot.waitUntil(lambda: capture.capture_blocker() == "warming_up", timeout=5000)
        warnings = _save_photo_by_button(rig, tmp_path / "playing.png", monkeypatch)
    finally:
        animation.stop()
    assert warnings == [] and (tmp_path / "playing.png").exists()


# ── a camera tour ────────────────────────────────────────────────────────────


def frames_of(folder: Path) -> list[Path]:
    return sorted(folder.glob("frame_*.png"))


def wait_until_over(rig: ThreeDRig) -> None:
    rig.qtbot.waitUntil(lambda: not rig.workspace.capture.recording, timeout=60000)


def test_a_tour_returns_at_once_reports_its_progress_and_writes_its_frames(
        rig: ThreeDRig, tmp_path: Path) -> None:
    rig.open_by_tool()
    folder = tmp_path / "frames"
    answer = rig.run("record_3d_tour", file_path=str(folder), format="png", motion="orbit",
                     duration_s=1.0, fps=24, size="1280x720")
    assert answer["started"] is True and answer["frames"] == 24 and answer["size"] == "1280x720"
    state = rig.state()
    assert state["recording"] and state["recording_to_file"] and state["frames_total"] == 24
    assert state["last_recording"] is None and state["picture_ready"] is False
    assert state["blocker"] == "recording"
    wait_until_over(rig)
    done = rig.state()
    assert done["recording"] is False and done["frames_done"] is None
    assert done["last_recording"] == {"outcome": "finished", "frames_written": 24,
                                      "unsettled_frames": done["last_recording"]["unsettled_frames"],
                                      "reason": None}
    assert len(frames_of(folder)) == 24
    assert QImage(str(frames_of(folder)[0])).size().width() == 1280


def test_an_orbit_from_a_camera_and_a_ground_target_starts_at_that_camera(
        rig: ThreeDRig, tmp_path: Path) -> None:
    rig.open_by_tool()
    eye, target = [1500.0, -800.0, 400.0], [900.0, 700.0, 0.0]
    rig.run("record_3d_tour", file_path=str(tmp_path / "o"), format="png", motion="orbit",
            keys=[{"eye": eye, "target": target, "fov_deg": 50.0}], duration_s=1.0, fps=24,
            turns=0.5, clockwise=False)
    wait_until_over(rig)
    first = rig.host.pictures[0]["shot"]
    assert first.eye == pytest.approx(eye, abs=1e-6) and first.target == pytest.approx(target)
    assert first.fov_deg == 50.0
    last = rig.host.pictures[-1]["shot"]
    assert last.target == pytest.approx(target) and last.eye != pytest.approx(eye), "it turned"


def test_a_path_flies_through_its_keys_and_a_held_camera_stays_still(
        rig: ThreeDRig, tmp_path: Path) -> None:
    rig.open_by_tool()
    keys = [{"eye": [0.0, -500.0, 300.0], "target": [500.0, 500.0, 0.0]},
            {"eye": [1000.0, -500.0, 300.0], "target": [500.0, 500.0, 0.0]},
            {"eye": [1000.0, 1500.0, 300.0], "target": [500.0, 500.0, 0.0]}]
    rig.run("record_3d_tour", file_path=str(tmp_path / "p"), format="png", motion="path",
            keys=keys, duration_s=1.0, fps=24, size="1280x720")
    wait_until_over(rig)
    shots = [p["shot"] for p in rig.host.pictures if p["label"].startswith("tour")]
    assert shots[0].eye == pytest.approx(keys[0]["eye"]) and shots[-1].eye == pytest.approx(keys[-1]["eye"])
    rig.host.pictures.clear()
    rig.run("record_3d_tour", file_path=str(tmp_path / "h"), format="png", motion="held",
            keys=keys[:1], duration_s=1.0, fps=24)
    wait_until_over(rig)
    held = {tuple(p["shot"].eye) for p in rig.host.pictures}
    assert held == {tuple(keys[0]["eye"])}


def test_a_tour_without_keys_orbits_what_the_owners_view_looks_at(
        rig: ThreeDRig, tmp_path: Path) -> None:
    rig.open_by_tool()
    pose = rig.workspace.capture.orbit_pose()
    rig.run("record_3d_tour", file_path=str(tmp_path / "v"), format="png", duration_s=1.0, fps=24)
    wait_until_over(rig)
    assert rig.host.pictures[0]["shot"].target == pytest.approx((pose.target[0], pose.target[1], 0.0))


def test_an_mp4_goes_to_the_video_writer_with_its_suffix_and_the_writer_goes_with_the_run(
        rig: ThreeDRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from open_garden_planner.ui.view3d import video_writer

    made: list[Any] = []

    class StubWriter(video_writer.NullWriter):
        def __init__(self, path: Path, size: tuple[int, int], fps: int, parent: Any = None, *,
                     quality: str = "standard") -> None:
            super().__init__(parent)
            self.path, self.size, self.fps, self.quality = path, size, fps, quality
            made.append(self)

    monkeypatch.setattr(video_writer, "Mp4Writer", StubWriter)
    rig.open_by_tool()
    answer = rig.run("record_3d_tour", file_path=str(tmp_path / "tour.avi"), duration_s=1.0, fps=25,
                     size="1920x1080", motion="held")
    assert answer["format"] == "mp4" and answer["file_path"] == str(tmp_path / "tour.mp4")
    assert made[0].path == tmp_path / "tour.mp4" and made[0].size == (1920, 1080) and made[0].fps == 25
    wait_until_over(rig)
    assert rig.state()["last_recording"]["outcome"] == "finished"


@pytest.mark.parametrize(("params", "code"), [
    ({"format": "gif"}, "unknown_format"),
    ({"size": "800x600"}, "bad_size"),
    ({"motion": "spiral"}, "unknown_motion"),
    ({"fps": 29}, "bad_fps"),
    ({"duration_s": 601.0}, "bad_duration"),
    ({"duration_s": 0.5}, "bad_duration"),
    ({"turns": 5.0}, "bad_turns"),
    ({"motion": "path"}, "needs_keys"),
    ({"motion": "path", "keys": [{"eye": [0, 0, 100], "target": [10, 10, 0]}]}, "needs_keys"),
    ({"motion": "held", "keys": [{"eye": [0, 0, 100], "target": [10, 10, 0]}] * 2}, "too_many_keys"),
    ({"keys": [{"eye": [0, 0, 100], "target": [10, 10, 5]}]}, "orbit_target_not_on_ground"),
    ({"keys": [{"eye": [0, 0, 0], "target": [500, 0, 0]}]}, "orbit_pitch"),
    ({"keys": [{"eye": [0, 0, 100], "target": [0, 0, 100]}]}, "bad_key"),
    ({"keys": [{"eye": [0, 0], "target": [10, 10, 0]}]}, "bad_key"),
    ({"keys": [{"eye": [0, 0, 100], "target": [10, 10, 0], "fov_deg": 1.0}]}, "bad_key"),
    ({"file_path": "no_such_folder/x"}, "bad_path"),
])
def test_a_tour_request_outside_its_limits_is_refused_before_anything_starts(
        rig: ThreeDRig, tmp_path: Path, params: dict[str, Any], code: str) -> None:
    rig.open_by_tool()
    target = params.pop("file_path", str(tmp_path / "t"))
    if code == "bad_path":
        target = str(tmp_path / target)
    params.setdefault("format", "png")
    refused = rig.refusal("record_3d_tour", file_path=target, **params)
    assert refused.code == code
    assert not rig.workspace.capture.recording and not (tmp_path / "t").exists()
    assert rig.host.sessions == [], "no capture session was begun"


def test_a_second_recording_is_refused_and_the_first_goes_on(rig: ThreeDRig, tmp_path: Path) -> None:
    rig.open_by_tool()
    rig.run("record_3d_tour", file_path=str(tmp_path / "a"), format="png", duration_s=2.0, fps=24)
    refused = rig.refusal("record_3d_tour", file_path=str(tmp_path / "b"), format="png")
    assert refused.code == "recording" and "cancel_3d_recording" in str(refused)
    assert rig.workspace.capture.recording
    rig.run("cancel_3d_recording")
    wait_until_over(rig)


@pytest.mark.parametrize(("name", "params"), REFUSED_WHILE_RECORDING)
def test_while_a_tour_is_recorded_every_other_tool_is_refused_and_changes_nothing(
        rig: ThreeDRig, tmp_path: Path, name: str, params: dict[str, Any]) -> None:
    rig.open_by_tool()
    rig.run("record_3d_tour", file_path=str(tmp_path / "r"), format="png", duration_s=3.0, fps=24)
    before = (rig.state()["mode"], rig.clock.plan_date, rig.workspace.camera.pose)
    refused = rig.refusal(name, **params)
    assert refused.code == "recording" and "cancel_3d_recording" in str(refused)
    assert (rig.workspace.mode.value, rig.clock.plan_date, rig.workspace.camera.pose) == before
    assert rig.state()["recording"] is True, "the read stays open"
    rig.run("cancel_3d_recording")
    wait_until_over(rig)


def test_a_photo_row_slider_refused_by_a_recording_shows_the_settings_again(
        rig: ThreeDRig, tmp_path: Path) -> None:
    """The row's sliders run ``set_3d_photo_mode``; refused (a recording runs), the row
    shows the settings that are in force, not the value the owner dragged to."""
    rig.open_by_tool()
    capture = rig.workspace.capture
    capture.photo_action.trigger()
    assert capture.photo_mode and capture._exposure is not None
    before, slider = capture.settings, capture._exposure
    shown = slider.value()
    rig.run("record_3d_tour", file_path=str(tmp_path / "row"), format="png", duration_s=5.0, fps=24)
    try:
        slider.setValue(shown + 5)   # the owner drags: valueChanged runs the operation
        assert capture.settings == before, "the recording refused the change"
        assert slider.value() == shown, "the slider shows the settings in force again"
    finally:
        rig.run("cancel_3d_recording")
        wait_until_over(rig)


def test_the_recording_notice_says_what_the_tour_moves(rig: ThreeDRig, tmp_path: Path) -> None:
    """A flight moves the camera only; a time-lapse also moves the plan's date and time
    (#835 review r2: the notice said "the plan's date" for every tour)."""
    from datetime import time

    from open_garden_planner.core.camera_path import HeldCamera, TourSpec
    from open_garden_planner.ui.view3d.video_writer import NullWriter

    rig.open_by_tool()
    notice = rig.workspace.recording_notice
    assert notice is not None
    rig.run("record_3d_tour", file_path=str(tmp_path / "flight"), format="png", duration_s=5.0,
            fps=24)
    assert notice.isVisibleTo(rig.workspace)
    assert "moves the camera" in notice.text() and "date" not in notice.text()
    rig.run("cancel_3d_recording")
    wait_until_over(rig)
    capture = rig.workspace.capture
    capture.start_tour(TourSpec(HeldCamera(capture.camera_key()), 5.0, 24,
                                time_range=(time(8, 0), time(20, 0))),
                       (64, 36), NullWriter())
    try:
        assert capture.recording_file and capture.held_reading() is not None
        assert "plan's date" in notice.text()
    finally:
        capture.cancel_recording()
        wait_until_over(rig)


def test_a_refused_cancel_says_why_until_the_next_frame_and_keeps_the_runs_text(
        rig: ThreeDRig, tmp_path: Path) -> None:
    """#835 review r2: a refused Cancel's reason no longer hides the run's own text until
    it ends: both show, and the next frame takes the reason away."""
    from open_garden_planner.ui.view3d.workspace_recording import RecordingNotice

    rig.open_by_tool()
    notice = rig.workspace.recording_notice
    assert notice is not None
    rig.run("record_3d_tour", file_path=str(tmp_path / "why"), format="png", duration_s=20.0,
            fps=24)
    capture = rig.workspace.capture
    try:
        reason = RecordingNotice.refusal_messages()["too_late"]
        notice.say_refused("too_late")
        assert reason in notice.text() and "camera tour is being recorded" in notice.text()
        done = capture.tour_progress[0]
        rig.qtbot.waitUntil(lambda: capture.tour_progress[0] > done, timeout=20000)
        assert reason not in notice.text() and "camera tour is being recorded" in notice.text()
    finally:
        rig.run("cancel_3d_recording")
        wait_until_over(rig)


def test_a_recording_can_be_cancelled_and_the_clock_and_tools_come_back(
        rig: ThreeDRig, tmp_path: Path) -> None:
    rig.open_by_tool()
    assert rig.refusal("cancel_3d_recording").code == "not_recording"
    rig.run("record_3d_tour", file_path=str(tmp_path / "c"), format="png", duration_s=5.0, fps=24)
    assert rig.run("cancel_3d_recording") == {"action": "cancel_3d_recording", "cancelling": True}
    wait_until_over(rig)
    state = rig.state()
    assert state["last_recording"]["outcome"] == "cancelled" and state["recording"] is False
    assert rig.run("set_3d_analysis", sun_path=True)["sun_path"] is True, "the tools are back"


def test_a_plan_that_is_replaced_ends_the_recording_it_was_started_for(
        rig: ThreeDRig, tmp_path: Path) -> None:
    rig.open_by_tool()
    rig.run("record_3d_tour", file_path=str(tmp_path / "n"), format="png", duration_s=5.0, fps=24)
    rig.workspace.capture.document_changed()   # File > New: the same-plan rule of a tour
    wait_until_over(rig)
    assert rig.state()["last_recording"]["outcome"] == "cancelled"


def test_a_preview_in_the_dialog_blocks_a_picture_but_not_the_panes_own_controls(
        rig: ThreeDRig) -> None:
    from open_garden_planner.core.camera_path import HeldCamera, TourSpec
    from open_garden_planner.ui.view3d.video_writer import NullWriter

    rig.open_by_tool()
    capture = rig.workspace.capture
    capture.start_tour(TourSpec(HeldCamera(capture.camera_key()), 3.0, 24), (64, 36), NullWriter(),
                       realtime=True)
    assert capture.recording and not capture.recording_file
    assert rig.refusal("save_3d_photo", file_path="x.png").code in ("recording", "bad_path")
    assert rig.run("set_3d_analysis", sun_path=True)["sun_path"] is True
    capture.cancel_recording()
    rig.qtbot.waitUntil(lambda: not capture.recording, timeout=20000)


# ── the read ─────────────────────────────────────────────────────────────────


def test_the_state_reads_everything_the_tools_set(rig: ThreeDRig) -> None:
    quiet = rig.state()
    assert quiet["mode"] == "plan" and quiet["engine_state"] == "not_started"
    assert quiet["blocker"] == "not_open" and quiet["blocker_sentence"] == BLOCKERS["not_open"]
    assert quiet["ground_overlay"] is None and quiet["sun_path"] is None, "no engine, no value"
    assert quiet["weather"] == "clear" and quiet["wildlife"] is True and quiet["eye_height_cm"] == 165.0
    rig.open_by_tool()
    rig.run("set_3d_analysis", ground_overlay="sun_hours", sun_path=True)
    rig.run("set_3d_weather", weather="snow")
    rig.run("set_3d_photo_mode", on=True, exposure_ev=-1.0, grade="mono")
    state = rig.state()
    assert state["picture_ready"] is True and state["blocker"] is None
    assert (state["ground_overlay"], state["sun_path"], state["cutaway"]) == ("sun_hours", True, False)
    assert (state["weather"], state["photo_mode"], state["exposure_ev"], state["grade"]) == (
        "snow", True, -1.0, "mono")
    assert state["garden_plan_tab_showing"] is True
    rig.tabs.setCurrentIndex(1)
    assert rig.state()["garden_plan_tab_showing"] is False


def test_the_tools_add_no_undo_step_and_do_not_touch_the_plan(rig: ThreeDRig, tmp_path: Path) -> None:
    rig.bed()
    rig.open_by_tool()
    depth, snapshot = rig.commands.undo_depth, [i.pos() for i in rig.scene.items()]
    rig.run("set_3d_analysis", sun_path=True)
    rig.run("set_3d_years_ahead", years=3)
    rig.run("set_3d_photo_mode", on=True, blur=0.3)
    rig.settle(150)   # the years ahead regrow the plants: a picture waits for them
    rig.run("save_3d_photo", file_path=str(tmp_path / "u.png"), size="1080p")
    assert rig.commands.undo_depth == depth and [i.pos() for i in rig.scene.items()] == snapshot
    for name in ("set_workspace_mode", "reset_3d_view", "set_3d_walk", "set_3d_analysis",
                 "set_3d_years_ahead", "set_3d_weather", "set_3d_photo_mode", "save_3d_photo",
                 "record_3d_tour", "cancel_3d_recording", "get_3d_state"):
        spec = OPERATIONS[name]
        assert spec.domain == "view3d" and spec.undo == "not_undoable", name
    assert operations.WARMING_UP in OPERATIONS["save_3d_photo"].retry_codes


#: The idempotent tools of #835 with the call that first changes something: a repeat leaves
#: the view (``get_3d_state``) and the files as the first call left them, or is refused.
IDEMPOTENT_CALLS = (
    ("set_workspace_mode", {"mode": "split"}),
    ("reset_3d_view", {}),
    ("set_3d_walk", {"on": True, "eye_height_cm": 150.0}),
    ("set_3d_analysis", {"ground_overlay": "shadows", "sun_path": True, "cutaway": True}),
    ("set_3d_weather", {"weather": "snow", "wildlife": False}),
    ("set_3d_photo_mode", {"on": True, "exposure_ev": 1.0, "grade": "cool", "vignette": 0.3}),
    ("save_3d_photo", {"size": "1080p"}),
    ("cancel_3d_recording", {}),
)


@pytest.mark.parametrize(("name", "params"), IDEMPOTENT_CALLS)
def test_a_repeated_idempotent_tool_leaves_the_view_and_the_files_as_the_first_call_did(
        rig: ThreeDRig, tmp_path: Path, name: str, params: dict[str, Any]) -> None:
    if name != "set_workspace_mode":
        rig.open_by_tool()
    if name == "save_3d_photo":
        params = {**params, "file_path": str(tmp_path / "repeat.png")}
    if name == "cancel_3d_recording":
        rig.run("record_3d_tour", file_path=str(tmp_path / "r"), format="png", duration_s=5.0, fps=24)
    rig.run(name, **params)
    if name == "cancel_3d_recording":
        wait_until_over(rig)
    rig.settle(150)
    after_first = rig.state()
    photos_first = [p.read_bytes() for p in sorted(tmp_path.glob("*.png"))]
    with contextlib.suppress(OperationRefused):   # a repeat is refused (nothing to change) or repeats
        rig.run(name, **params)
    rig.settle(150)
    assert rig.state() == after_first, f"{name} is not idempotent"
    assert [p.read_bytes() for p in sorted(tmp_path.glob("*.png"))] == photos_first


# ── the shared sun clock while a tour runs (#824 with #835) ──────────────────


def _with_the_sun_controls(rig: ThreeDRig) -> OpContext:
    """The rig's context plus the two sun controls ``set_sun_clock`` needs (#824).

    The clock and the capture are the rig's real ones; the toolbar and the Hours of Sun map
    are read only for their state on a date or time write, so plain holders stand in."""
    from open_garden_planner.core.playback import PlaybackMode

    manager = SimpleNamespace(current_file=None, file_stem="plan", location=dict(BERLIN))
    return OpContext(SimpleNamespace(
        _workspace=rig.workspace, _sim_clock=rig.clock, _tab_widget=rig.tabs,
        _project_manager=manager,
        _sun_toolbar=SimpleNamespace(animation_active=False, playback_mode=PlaybackMode.DAY,
                                     playback_speed="normal"),
        _live_sun_map=SimpleNamespace(enabled=False)))


def test_an_agent_recording_refuses_the_sun_clock_and_years_ahead_until_it_ends(
        rig: ThreeDRig, tmp_path: Path) -> None:
    ctx = _with_the_sun_controls(rig)
    rig.open_by_tool()
    rig.run("record_3d_tour", file_path=str(tmp_path / "t"), format="png", duration_s=5.0, fps=24)
    before = rig.clock.wall
    assert rig.state()["recording"] is True
    with pytest.raises(OperationRefused) as clock_refused:
        OPERATIONS["set_sun_clock"].fn(ctx, date="2026-08-01", time="09:00")
    assert clock_refused.value.code == "tour_recording"
    assert "cancel_3d_recording" in str(clock_refused.value)
    assert rig.state()["recording"] is True
    assert rig.refusal("set_3d_years_ahead", years=1).code == "recording"
    assert rig.clock.wall == before, "neither refusal moved the clock"
    rig.run("cancel_3d_recording")
    wait_until_over(rig)
    # the cause was the recording: with it over, both go through
    assert OPERATIONS["set_sun_clock"].fn(ctx, date="2026-08-01", time="09:00")["date"] == "2026-08-01"
    assert rig.run("set_3d_years_ahead", years=1)["plan_date"] == "2027-08-01"


def test_a_preview_that_moves_the_clock_refuses_years_ahead_and_a_sweep(rig: ThreeDRig) -> None:
    """A preview leaves the pane's controls working, but not the ones that write the clock:
    the preview puts the owner's reading back at its end, over the jump (#824 with #835)."""
    from datetime import time

    from open_garden_planner.core.camera_path import HeldCamera, TourSpec
    from open_garden_planner.ui.view3d.video_writer import NullWriter

    ctx = _with_the_sun_controls(rig)
    rig.open_by_tool()
    capture = rig.workspace.capture
    capture.start_tour(TourSpec(HeldCamera(capture.camera_key()), 5.0, 24,
                                time_range=(time(8, 0), time(20, 0))),
                       (64, 36), NullWriter(), realtime=True)
    assert capture.recording and not capture.recording_file
    assert capture.held_reading() is not None
    held = capture.held_reading()
    assert rig.refusal("set_3d_years_ahead", years=1).code == "tour_recording"
    assert rig.refusal("set_3d_analysis", sweep_day=True).code == "tour_recording"
    with pytest.raises(OperationRefused) as clock_refused:
        OPERATIONS["set_sun_clock"].fn(ctx, time="09:00")
    assert clock_refused.value.code == "tour_recording"
    # the pane's own entries run the same operations: refused, and they show what is
    workspace = rig.workspace
    assert workspace.sweep_action.isEnabled() and workspace.jump_actions[1].isEnabled()
    workspace.sweep_action.trigger()
    assert not workspace.analysis.sweeping and not workspace.sweep_action.isChecked()
    workspace.jump_actions[1].trigger()
    assert workspace.growth.origin is None, "the +1 year entry started no jump"
    assert rig.run("set_3d_analysis", sun_path=True)["sun_path"] is True, "the rest still works"
    capture.cancel_recording()
    rig.qtbot.waitUntil(lambda: not capture.recording, timeout=20000)
    assert rig.clock.wall == held, "the owner's reading came back"
    assert rig.workspace.growth.origin is None, "no jump was started"



# ── the dogfood of 5c6976c4 (#835) ──────────────────────────────────────────


def test_a_jump_past_the_clocks_latest_date_stops_there_as_the_menu_does(
        rig: ThreeDRig) -> None:
    """The +1/+3/+10 entries stop at 2999-12-31 (``add_years(..., highest=...)``); the
    agent's jump does the same and says so (#835 review r5: one rule for both)."""
    from datetime import datetime

    rig.open_by_tool()
    rig.clock.set_datetime(datetime(2995, 6, 1, 12, 0))
    result = rig.run("set_3d_years_ahead", years=10)
    assert result["clamped"] is True and result["plan_date"] == "2999-06-01"
    stuck = rig.refusal("set_3d_years_ahead", years=1)
    assert stuck.code == "unchanged", "nowhere to go"
    assert "2999-06-01" in str(stuck) and "2999-12-31" not in str(stuck)
    rig.run("set_3d_years_ahead", years=0)
    assert rig.clock.plan_date == date(2995, 6, 1)
    assert rig.run("set_3d_years_ahead", years=3)["clamped"] is False
    # the pane's own entry, from the same date, ends at the same place
    rig.run("set_3d_years_ahead", years=0)
    rig.workspace.jump_actions[10].trigger()
    assert rig.clock.plan_date == date(2999, 6, 1)


def test_a_date_set_on_the_sun_clock_ends_the_years_ahead_jump(rig: ThreeDRig) -> None:
    ctx = _with_the_sun_controls(rig)
    rig.open_by_tool()
    rig.run("set_3d_years_ahead", years=1)
    assert rig.workspace.growth.origin is not None
    OPERATIONS["set_sun_clock"].fn(ctx, date="2030-05-01")
    assert rig.workspace.growth.origin is None
    assert rig.refusal("set_3d_years_ahead", years=0).code == "at_start"
    assert rig.clock.plan_date == date(2030, 5, 1), "years=0 did not jump back to an old date"


def test_the_owners_date_edit_ends_the_years_ahead_jump_too(rig: ThreeDRig) -> None:
    """The rule lives in ``GrowthJump`` (#824/#835 review r5): any writer of the plan date
    other than the jump itself - here the sun toolbar's own path, ``SimClock.set_date`` -
    leaves Back nothing to return to, and the Back entry is disabled."""
    rig.open_by_tool()
    rig.workspace.jump_actions[1].trigger()
    growth = rig.workspace.growth
    assert growth.origin is not None and rig.workspace.back_action.isEnabled()
    rig.clock.set_date(date(2031, 3, 1))   # what the toolbar's date edit writes
    assert growth.origin is None
    assert not rig.workspace.back_action.isEnabled()
    assert rig.refusal("set_3d_years_ahead", years=0).code == "at_start"
    assert rig.clock.plan_date == date(2031, 3, 1)
    # a jump's own move, and a time of day, keep it
    rig.run("set_3d_years_ahead", years=1)
    rig.clock.set_time_of_day(__import__("datetime").time(15, 0))
    assert growth.origin == date(2031, 3, 1)


def test_a_failed_recording_says_why(rig: ThreeDRig) -> None:
    from open_garden_planner.core.camera_path import HeldCamera, TourSpec
    from open_garden_planner.ui.view3d.video_writer import NullWriter, VideoError

    class BrokenWriter(NullWriter):
        def write(self, _image: Any) -> bool:
            raise VideoError("the disk is full")

    rig.open_by_tool()
    capture = rig.workspace.capture
    capture.start_tour(TourSpec(HeldCamera(capture.camera_key()), 2.0, 24), (64, 36),
                       BrokenWriter())
    wait_until_over(rig)
    last = rig.state()["last_recording"]
    assert last["outcome"] == "failed" and last["reason"] == "write_failed"
    assert "disk" not in str(last), "a code, never the writer's message"
