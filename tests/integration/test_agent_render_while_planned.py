"""#736: ``render_3d_view`` while the owner sees only the 2D plan (ADR-034 addendum).

The owner's decision of 2026-11-24: a hidden engine may start for an agent while only
the plan is shown. The owner's workspace mode, camera and date never change; the first
call starts the build and, until it is ready, answers "warming up" with nothing changed;
the engine stays warm about two minutes after the agent's last picture and is then torn
down. The default tier: the workspace on its stand-in host (the director's cut rig), the
engine replaced at the seam. The real engine's unseen window is in
``test_agent_render_while_planned_render.py``.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from open_garden_planner.core.camera_path import HeldCamera, TourSpec
from open_garden_planner.core.scene3d.photo import NO_PHOTO
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot
from open_garden_planner.ui.view3d.video_writer import NullWriter
from open_garden_planner.ui.view3d.workspace import View3DState, WorkspaceMode
from open_garden_planner.ui.view3d.workspace_capture import BLOCKERS, CaptureRefused
from tests.integration.test_directors_cut import Rig


@pytest.fixture()
def rig(canvas: CanvasView, qtbot: Any, tmp_path: Path) -> Rig:
    return Rig(canvas, qtbot, tmp_path)


def _owner_state(rig: Rig) -> tuple[Any, ...]:
    """Everything the owner sees that an agent must not change."""
    workspace = rig.workspace
    pane = workspace.pane
    capture = workspace.capture
    return (workspace.mode, workspace.camera.pose, rig.clock.wall, rig.commands.can_undo,
            pane is not None and pane.isVisible(), rig.view.isVisible(), capture.photo_mode,
            capture.dialog, capture.recording, workspace.walking,
            [action.isChecked() for action in workspace.drape_actions.values()],
            workspace.sun_path_action.isChecked(), workspace.cutaway_action.isChecked(),
            # the owner's 3D menu: nothing of it comes alive for an engine nobody sees
            capture.photo_action.isEnabled(), capture.tour_action.isEnabled(),
            workspace.reset_view_action.isEnabled(), workspace.walk_action.isEnabled(),
            workspace.sun_path_action.isEnabled(), workspace.cutaway_action.isEnabled(),
            [action.isEnabled() for action in workspace.drape_actions.values()])


def _present_a_frame(rig: Rig) -> None:
    """The stand-in host presents one more frame (Qt's frameSwapped)."""
    rig.host.health_now.frames_presented += 1


def _ready_unseen(rig: Rig) -> None:
    """The unseen engine presents its frames as Qt would and its pipeline settles."""
    rig.settle(150)

    def ready() -> bool:
        _present_a_frame(rig)
        return rig.workspace.capture.capture_blocker(for_agent=True) is None

    rig.qtbot.waitUntil(ready, timeout=5000)


def _agent_picture(rig: Rig, size: tuple[int, int] = (640, 360), shot: Any = None) -> dict[str, Any]:
    """A picture; an engine already built (a taken-over warm engine) answers at once, a
    freshly started one is refused ``warming_up`` until it settles."""
    try:
        return rig.workspace.capture.agent_picture(size, shot)
    except CaptureRefused as refused:
        assert refused.code == "warming_up", refused.code
        _ready_unseen(rig)
        return rig.workspace.capture.agent_picture(size, shot)


def test_the_first_call_in_plan_starts_an_unseen_engine_and_changes_nothing(rig: Rig) -> None:
    rig.bed(100.0, 100.0)
    rig.clock.set_datetime(datetime(2026, 6, 21, 15, 0))
    before = _owner_state(rig)
    with pytest.raises(CaptureRefused) as refused:
        rig.workspace.capture.agent_picture((640, 360))
    assert refused.value.code == "warming_up" and "Nothing was changed" in str(refused.value)
    assert len(rig.hosts) == 1 and rig.hosts[0].unseen, "an engine, in a window nobody sees"
    assert rig.hosts[0].widget is None, "never put into the owner's pane"
    assert rig.workspace.agent_engine and rig.workspace.mode is WorkspaceMode.PLAN
    assert _owner_state(rig) == before


def test_once_built_the_picture_is_taken_and_the_owner_sees_no_change(rig: Rig) -> None:
    rig.bed(100.0, 100.0)
    rig.clock.set_datetime(datetime(2026, 6, 21, 15, 0))
    capture = rig.workspace.capture
    with pytest.raises(CaptureRefused):
        capture.agent_picture((640, 360))
    _ready_unseen(rig)
    before = _owner_state(rig)
    answer = capture.agent_picture((640, 360))
    assert answer["png_bytes"].startswith(b"\x89PNG") and answer["image_width_px"] == 640
    assert answer["plan_date"] == "2026-06-21" and answer["time_of_day"] == "15:00"
    # the owner never looked at this plan in 3D: the picture is the view 3D WOULD open on,
    # and the session camera is not framed for it
    shot = rig.host.pictures[-1]["shot"]
    assert isinstance(shot, PerspectiveShot)
    assert answer["eye"] == pytest.approx(shot.eye)
    from open_garden_planner.core.scene3d.camera import opening_pose

    assert rig.workspace._opening_side is None
    opening = opening_pose(rig.workspace._controller.plan_bounds(), 640 / 360)
    assert shot.eye == pytest.approx(opening.eye) and shot.target == pytest.approx(opening.target_scene)
    other = capture.agent_picture((512, 256), PerspectiveShot((1.0, 2.0, 300.0), (4.0, 5.0, 6.0), 50.0))
    assert other["eye"] == (1.0, 2.0, 300.0)
    assert _owner_state(rig) == before


def test_the_unseen_engine_goes_after_its_warm_time(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    from open_garden_planner.ui.view3d import workspace as workspace_module

    rig.bed(100.0, 100.0)
    with pytest.raises(CaptureRefused):
        rig.workspace.capture.agent_picture((640, 360))
    _ready_unseen(rig)
    monkeypatch.setattr(workspace_module, "AGENT_WARM_MS", 200)
    rig.workspace.capture.agent_picture((640, 360))   # the last picture: two minutes from here
    host = rig.host
    rig.qtbot.waitUntil(lambda: host.closed, timeout=3000)
    assert rig.workspace.host is None and not rig.workspace.agent_engine
    assert rig.workspace.view3d_state is View3DState.NOT_STARTED
    assert rig.workspace.mode is WorkspaceMode.PLAN


def test_each_picture_restarts_the_warm_time(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    from open_garden_planner.ui.view3d import workspace as workspace_module

    rig.bed(100.0, 100.0)
    # set before the first request: a timer started at two minutes would hide a missing restart
    monkeypatch.setattr(workspace_module, "AGENT_WARM_MS", 3000)
    with pytest.raises(CaptureRefused):
        rig.workspace.capture.agent_picture((640, 360))
    _ready_unseen(rig)
    # Each picture asks for its camera's plant detail, so the next one waits until the
    # pipeline has settled (CI's coverage run: more than 250 ms). Four pictures about a
    # second apart span more than one warm time (4 x 1 s of waiting alone): only a
    # restart keeps the engine.
    for _ in range(4):
        rig.qtbot.wait(1000)
        _ready_unseen(rig)
        rig.workspace.capture.agent_picture((640, 360))
    assert not rig.host.closed, "pictures about a second apart keep a 3 s warm engine"


def test_the_owner_opening_3d_takes_over_the_unseen_engine(rig: Rig) -> None:
    """#1271: the owner opens 3D while an agent's unseen engine runs: that engine is taken
    over (same host, same scene, no rebuild), shown in the pane and made the owner's."""
    rig.bed(100.0, 100.0)
    with pytest.raises(CaptureRefused):
        rig.workspace.capture.agent_picture((640, 360))
    _ready_unseen(rig)
    unseen = rig.host
    rig.workspace.set_mode(WorkspaceMode.VIEW3D)
    assert not unseen.closed, "the unseen engine is taken over, not torn down"
    assert len(rig.hosts) == 1 and rig.host is unseen
    assert rig.host.widget is not None and not rig.host.unseen
    rig.open_3d()
    assert rig.workspace.capture.capture_blocker() is None
    assert not rig.workspace.agent_engine
    assert rig.workspace.reset_view_action.isEnabled()
    assert rig.workspace.walk_action.isEnabled()


def test_the_owner_opening_3d_after_an_unseen_engine_frames_the_pane_aspect(
        rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """#1271 senior review P2: the owner's first 3D view, taken over from an unseen engine,
    frames at the shown pane's aspect (800x500), never the unseen 64x64 window's."""
    from open_garden_planner.core.scene3d.camera import opening_pose

    rig.bed(100.0, 100.0)
    with pytest.raises(CaptureRefused):
        rig.workspace.capture.agent_picture((640, 360))
    _ready_unseen(rig)
    workspace, host = rig.workspace, rig.host

    def view_size() -> tuple[float, float]:
        shown = workspace.pane is not None and workspace.pane.isVisible()
        return (800.0, 500.0) if shown else (64.0, 64.0)

    monkeypatch.setattr(host, "view_size", view_size)
    workspace.set_mode(WorkspaceMode.VIEW3D)
    rig.settle(150)
    assert workspace._framed_document
    pose = opening_pose(workspace._controller.plan_bounds(), 800.0 / 500.0)
    assert workspace.camera.pose.eye == pytest.approx(pose.eye)
    assert workspace.camera.pose.target_scene == pytest.approx(pose.target_scene)


def test_an_agents_picture_takes_over_the_owners_warm_hidden_engine(rig: Rig) -> None:
    """#1271: an agent's call while the owner's engine is warm and hidden keeps that engine
    and presents it unseen: no rebuild, and the owner's state survives in the carriage."""
    rig.bed(100.0, 100.0)
    rig.open_3d()
    workspace, capture = rig.workspace, rig.workspace.capture
    owner_host = rig.host
    capture.set_photo_mode(True)
    assert owner_host.previews[-1] is True, "#831: the owner's photo preview is on"
    workspace.set_cutaway(True)
    workspace.set_mode(WorkspaceMode.PLAN)
    rig.settle(150)
    grabbed = _agent_picture(rig)
    assert len(rig.hosts) == 1 and rig.host is owner_host, "the owner's warm engine is kept"
    assert rig.host.unseen and workspace.agent_engine
    assert grabbed["image_width_px"] == 640
    assert rig.host.pictures[-1]["photo"] == NO_PHOTO
    assert not capture.photo_mode and not workspace.cutaway_action.isChecked(), "neutral view"
    assert owner_host.previews[-1] is False, "an unseen agent engine never renders the photo preview"
    workspace.set_mode(WorkspaceMode.VIEW3D)
    rig.open_3d()
    assert rig.host is owner_host and not rig.host.closed and not rig.host.unseen
    assert len(rig.hosts) == 1
    assert capture.photo_mode and workspace.cutaway_action.isChecked(), "the owner's state is back"
    assert owner_host.previews[-1] is True, "the owner's photo preview comes back with photo mode"


def test_the_carried_owner_state_is_data_driven_and_fully_restored(rig: Rig) -> None:
    """#1271: every key the carry reads belongs to a carrier row with a read, restore and
    neutralise in a known phase, and every row's methods exist: no hand-kept whitelist."""
    from open_garden_planner.ui.view3d import workspace as workspace_module

    rows = workspace_module._OWNER_STATE_CARRIERS
    assert {row.when for row in rows} == {"now", "document"}
    keys: list[str] = []
    for row in rows:
        keys.extend(row.keys)
        assert callable(getattr(rig.workspace, row.read))
        assert callable(getattr(rig.workspace, row.restore))
        assert callable(getattr(rig.workspace, row.neutralise))
        assert callable(getattr(rig.workspace, row.actions))
    assert len(keys) == len(set(keys))
    carried = rig.workspace._carry_owner_state()
    assert set(carried) == set(keys)
    assert carried["walking"] is False and carried["walk_state"] is None
    assert carried["drape"] is not None


def test_every_checkable_3d_action_is_carried_neutralised_or_declared(rig: Rig) -> None:
    """#1271 item 1 (senior review P1): a real drift guard - every checkable action the 3D
    workspace offers is accounted for in the carrier table (carried and neutralised), as
    active work that refuses the agent (``refuses``), or as state kept across the swap
    (``kept``). A new 3D view toggle added without a carrier fails this test."""
    from PyQt6.QtGui import QAction

    from open_garden_planner.ui.view3d import workspace as workspace_module

    rig.bed(100.0, 100.0)
    rig.open_3d()   # builds the pane: walk, eye height and analysis actions exist
    workspace = rig.workspace
    actual = {id(action): action for action in workspace.findChildren(QAction)
              if action.isCheckable()}
    assert len(actual) >= 15, [action.text() for action in actual.values()]
    accounting = workspace._owner_state_action_accounting()
    missing = {action.text(): action for key, action in actual.items() if key not in accounting}
    assert not missing, f"checkable 3D actions not accounted for: {sorted(missing)}"
    assert set(accounting) == set(actual)
    rows = workspace_module._OWNER_STATE_CARRIERS
    keys = {row.keys[0] for row in rows}
    assert set(accounting.values()) <= keys | {"refuses", "kept"}
    for row in rows:
        actions = getattr(workspace, row.actions)()
        assert actions, f"carrier {row.keys[0]} names no action"
        for action in actions:
            assert action.isCheckable() and accounting[id(action)] == row.keys[0]
    assert accounting[id(workspace.sweep_action)] == "refuses"
    for action in (*workspace.mode_actions(), *workspace.eye_height_actions):
        assert accounting[id(action)] == "kept"


def test_the_handover_uses_every_carrier_neutralise_hook(rig: Rig) -> None:
    """#1271 item 1 (senior review P1): neutralisation is one table too - the handover calls
    each carrier's own neutralise hook, and every carried setting is turned off for the
    agent's plain view and restored for the owner's next 3D view."""
    from open_garden_planner.ui.view3d import workspace as workspace_module
    from open_garden_planner.ui.view3d.analysis_modes import DrapeMode

    rig.bed(100.0, 100.0)
    rig.open_3d()
    workspace, capture = rig.workspace, rig.workspace.capture
    capture.set_photo_mode(True)
    workspace.set_cutaway(True)
    workspace.set_sun_path_visible(True)
    workspace.set_drape_mode(DrapeMode.SHADOWS)
    assert workspace.set_walking(True)
    workspace.set_mode(WorkspaceMode.PLAN)
    rig.settle(150)
    calls: list[str] = []
    originals: dict[str, Any] = {}
    for row in workspace_module._OWNER_STATE_CARRIERS:
        original = getattr(workspace, row.neutralise)
        originals[row.neutralise] = original

        def spy(_original: Any = original, _name: str = row.neutralise) -> None:
            calls.append(_name)
            _original()

        setattr(workspace, row.neutralise, spy)
    try:
        _agent_picture(rig)
    finally:
        for name, original in originals.items():
            setattr(workspace, name, original)
    assert sorted(calls) == sorted(row.neutralise for row in workspace_module._OWNER_STATE_CARRIERS)
    assert not capture.photo_mode and not workspace.cutaway_action.isChecked()
    assert not workspace.walking and not workspace.sun_path_action.isChecked()
    assert workspace.drape_actions[DrapeMode.NONE].isChecked()
    workspace.set_mode(WorkspaceMode.VIEW3D)
    rig.open_3d()
    assert capture.photo_mode and workspace.cutaway_action.isChecked()
    assert workspace.walking and workspace.sun_path_action.isChecked()
    assert workspace.drape_actions[DrapeMode.SHADOWS].isChecked()


def test_an_agent_takes_over_a_hidden_owner_engine_that_is_still_starting(rig: Rig) -> None:
    """#1271 item 2 (senior review P1): a hidden owner engine still STARTING cannot be
    handed over unseen; it is ended and replaced, never left to hang the agent on a
    hidden window that renders nothing."""
    rig.bed(100.0, 100.0)
    rig.workspace.set_mode(WorkspaceMode.VIEW3D)
    assert rig.workspace.view3d_state is View3DState.STARTING
    owner_host = rig.host
    rig.workspace.set_mode(WorkspaceMode.PLAN)
    rig.settle(150)
    assert rig.workspace.view3d_state is View3DState.STARTING
    answer = _agent_picture(rig)
    assert answer["image_width_px"] == 640
    assert owner_host.closed, "the hidden STARTING owner engine is ended, not waited on"
    assert len(rig.hosts) == 2 and rig.host is not owner_host
    assert rig.host.unseen and rig.workspace.agent_engine


def test_the_owner_taking_over_the_unseen_engine_lets_go_of_the_agents_camera(
        rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """#1271 item 2 (senior review P1): the agent's warming-up camera detail stays asked
    for until the owner takes the engine back - then the owner's engine lets it go."""
    rig.bed(100.0, 100.0)
    calls: list[Any] = []

    def spy(eyes: Any) -> None:
        calls.append(eyes)

    monkeypatch.setattr(rig.workspace.capture, "_agent_eyes", spy)
    monkeypatch.setattr(rig.workspace, "_agent_eyes", spy)
    shot = PerspectiveShot((1.0, 2.0, 300.0), (4.0, 5.0, 6.0), 50.0)
    with pytest.raises(CaptureRefused) as refused:
        rig.workspace.capture.agent_picture((640, 360), shot)  # starts the unseen engine
    assert refused.value.code == "warming_up"
    assert calls and calls[-1] == [(1.0, 2.0, 300.0)], "warming up keeps the eyes"
    _ready_unseen(rig)
    assert rig.workspace.agent_engine and rig.host.unseen
    rig.workspace.set_mode(WorkspaceMode.VIEW3D)
    assert not rig.workspace.agent_engine and not rig.host.unseen
    assert calls[-1] is None, "the owner's engine lets go of the agent's camera's plant detail"


def test_an_owner_who_framed_the_plan_keeps_the_camera_through_an_agents_picture(rig: Rig) -> None:
    """The owner looked at 3D and turned the camera, then went back to the plan. An agent's
    picture then — and the owner's next 3D view — never move that camera."""
    rig.bed(100.0, 100.0)
    rig.open_3d()
    camera = rig.workspace.camera
    camera.orbit(40.0, 5.0)
    camera.snap()
    turned = camera.pose
    rig.workspace.set_mode(WorkspaceMode.PLAN)
    rig.settle(150)
    answer = _agent_picture(rig)
    assert answer["eye"] == pytest.approx(turned.eye), "the owner's own view"
    assert rig.workspace.camera.pose == turned
    rig.workspace.set_mode(WorkspaceMode.VIEW3D)
    rig.open_3d()
    assert rig.workspace.camera.pose == turned, "not framed again for the same document"


def test_a_recording_refuses_before_anything_is_started(rig: Rig, qtbot: Any) -> None:
    rig.open_3d()
    capture = rig.workspace.capture
    recorder = capture.start_tour(TourSpec(HeldCamera(capture.camera_key()), 1.0, 24), (64, 36),
                                  NullWriter())
    hosts = len(rig.hosts)
    with pytest.raises(CaptureRefused) as refused:
        capture.agent_picture((640, 360))
    assert refused.value.code == "recording" and len(rig.hosts) == hosts
    recorder.cancel()


def test_where_3d_cannot_run_the_agent_is_told_and_nothing_is_built(rig: Rig) -> None:
    rig.workspace._set_state(View3DState.UNAVAILABLE)
    with pytest.raises(CaptureRefused) as refused:
        rig.workspace.capture.agent_picture((640, 360))
    assert refused.value.code == "unavailable" and str(refused.value) == BLOCKERS["unavailable"]
    assert rig.hosts == []


def test_on_a_platform_that_draws_no_window_the_agent_is_told_3d_is_unavailable(
        rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """The real engine on an offscreen/minimal platform: the agent hears "unavailable" (as
    the tool's description promises), never "ask the user to switch to 3D" (senior review
    of #736: ``serve_agent``'s answer was dropped and the blocker said ``not_open``)."""
    from open_garden_planner.ui.view3d import workspace as workspace_module

    monkeypatch.setattr(workspace_module, "_platform_draws_no_window", lambda: True)
    rig.workspace.engine_factory = workspace_module.quick3d_engine
    with pytest.raises(CaptureRefused) as refused:
        rig.workspace.capture.agent_picture((640, 360))
    assert refused.value.code == "unavailable" and str(refused.value) == BLOCKERS["unavailable"]
    assert rig.hosts == []


def test_a_refused_picture_gives_its_plants_detail_back(
        rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """A memory refusal says "Nothing was changed": the agent's eyes are let go at once,
    not after the two warm minutes (senior review of #736)."""
    calls: list[Any] = []
    monkeypatch.setattr(rig.workspace, "_agent_eyes", calls.append)
    rig.workspace.capture._agent_eyes = calls.append
    from open_garden_planner.ui.view3d import workspace_capture

    rig.open_3d()
    monkeypatch.setattr(workspace_capture, "_headrooms", lambda _host: (None, None, 0))
    shot = PerspectiveShot((1.0, 2.0, 300.0), (4.0, 5.0, 6.0), 50.0)
    with pytest.raises(CaptureRefused) as refused:
        rig.workspace.capture.agent_picture((640, 360), shot)
    assert refused.value.code == "memory"
    assert calls == [[(1.0, 2.0, 300.0)], None]


def test_a_picture_that_fails_otherwise_gives_its_plants_detail_back(
        rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """An unexpected failure of the capture itself lets the agent's eyes go too, not two
    warm minutes later (senior review round 2: only a lost device did)."""
    calls: list[Any] = []
    monkeypatch.setattr(rig.workspace, "_agent_eyes", calls.append)
    rig.workspace.capture._agent_eyes = calls.append
    rig.open_3d()

    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("the capture broke")

    monkeypatch.setattr(rig.host, "capture", broken)
    shot = PerspectiveShot((1.0, 2.0, 300.0), (4.0, 5.0, 6.0), 50.0)
    with pytest.raises(RuntimeError):
        rig.workspace.capture.agent_picture((640, 360), shot)
    assert calls == [[(1.0, 2.0, 300.0)], None]


@pytest.mark.parametrize("failure", ["memory", "capture"])
def test_a_failed_agent_picture_after_a_warm_handover_clears_the_notice(
        rig: Rig, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    """#1271 senior review P1: a warm handover starts on an engine whose first frame is
    long past; a memory refusal or an unexpected capture failure must not leave the
    status bar stuck on "preparing" until the warm time ends."""
    from open_garden_planner.ui.view3d import workspace_capture

    notices: list[str] = []
    rig.workspace.agent_notice.connect(notices.append)
    rig.bed(100.0, 100.0)
    rig.open_3d()
    workspace = rig.workspace
    workspace.set_mode(WorkspaceMode.PLAN)
    rig.settle(150)
    if failure == "memory":
        monkeypatch.setattr(workspace_capture, "_headrooms", lambda _host: (None, None, 0))
        with pytest.raises(CaptureRefused) as refused:
            workspace.capture.agent_picture((640, 360))
        assert refused.value.code == "memory"
    else:
        def broken(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("the capture broke")

        monkeypatch.setattr(rig.host, "capture", broken)
        with pytest.raises(RuntimeError):
            workspace.capture.agent_picture((640, 360))
    assert not workspace._agent_preparing
    assert any("preparing a 3D picture" in notice for notice in notices), notices
    assert notices[-1] == "", notices


def test_a_warming_up_refusal_after_a_warm_handover_clears_on_the_next_health_poll(
        rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """#1271 senior review P1: a transient HostStateError ("warming up") keeps the notice
    briefly, and the next health poll clears it once the engine is idle again."""
    from open_garden_planner.ui.view3d.quick3d.lifecycle import HostStateError

    notices: list[str] = []
    rig.workspace.agent_notice.connect(notices.append)
    rig.bed(100.0, 100.0)
    rig.open_3d()
    workspace = rig.workspace
    workspace.set_mode(WorkspaceMode.PLAN)
    rig.settle(150)
    real_capture = rig.host.capture

    def busy(*_args: Any, **_kwargs: Any) -> Any:
        raise HostStateError("a frame is being taken")

    monkeypatch.setattr(rig.host, "capture", busy)
    with pytest.raises(CaptureRefused) as refused:
        workspace.capture.agent_picture((640, 360))
    assert refused.value.code == "warming_up"
    assert workspace._agent_preparing and notices[-1] != ""
    monkeypatch.setattr(rig.host, "capture", real_capture)
    workspace._poll_health()
    assert not workspace._agent_preparing and notices[-1] == ""


def test_the_agents_camera_asks_for_its_plants_detail_and_lets_go_after(
        rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """Upgrade-only detail for the agent's camera (``ForgeWorker.agent_eyes``): asked for
    before the picture, given back once it is taken."""
    calls: list[Any] = []
    monkeypatch.setattr(rig.workspace, "_agent_eyes", calls.append)
    rig.workspace.capture._agent_eyes = calls.append
    rig.open_3d()
    shot = PerspectiveShot((1.0, 2.0, 300.0), (4.0, 5.0, 6.0), 50.0)
    rig.workspace.capture.agent_picture((640, 360), shot)
    assert calls == [[(1.0, 2.0, 300.0)], None]


def test_a_minimised_3d_window_is_answered_as_before_and_its_engine_kept(rig: Rig) -> None:
    """Only the PLAN mode starts an unseen engine: a 3D view in a minimised window is the
    owner's, and stays as it is (it says "not open", as before #736)."""
    rig.bed(100.0, 100.0)
    rig.open_3d()
    host = rig.host
    rig.window.showMinimized()
    rig.qtbot.waitUntil(lambda: rig.window.isMinimized(), timeout=3000)
    with pytest.raises(CaptureRefused) as refused:
        rig.workspace.capture.agent_picture((640, 360))
    assert refused.value.code == "not_open"
    assert rig.hosts == [host] and not host.closed and not host.unseen
    assert rig.workspace.mode is WorkspaceMode.VIEW3D
    rig.window.showNormal()


def test_an_owner_whose_hidden_3d_view_holds_work_is_not_rebuilt_for_an_agent(rig: Rig) -> None:
    """The owner's engine hidden behind the plan cannot render (a hidden window draws
    nothing); with a tour dialog OPEN on screen the owner is using it, so the agent is
    told to ask for 3D instead - and nothing changes."""
    rig.bed(100.0, 100.0)
    rig.open_3d()
    capture = rig.workspace.capture
    capture.open_tour_dialog()
    rig.workspace.set_mode(WorkspaceMode.PLAN)
    host = rig.host
    before = _owner_state(rig)
    with pytest.raises(CaptureRefused) as refused:
        capture.agent_picture((640, 360))
    assert refused.value.code == "hidden_view" and "Nothing was changed" in str(refused.value)
    assert rig.hosts == [host] and not host.closed and capture.dialog.isVisible()
    assert _owner_state(rig) == before
    capture.dialog.close()


def test_a_closed_tour_dialog_is_not_work_in_use_and_survives_the_swap(rig: Rig) -> None:
    """The coordinator's P1: a tour dialog the owner opened and CLOSED must not refuse
    agents for the rest of the session. The agent's picture goes ahead, and the closed
    dialog (its unsaved tour lives in it) is the same object when the owner comes back."""
    rig.bed(100.0, 100.0)
    rig.open_3d()
    capture = rig.workspace.capture
    capture.open_tour_dialog()
    dialog = capture.dialog
    assert dialog is not None and dialog.isVisible()
    dialog.close()
    rig.qtbot.waitUntil(lambda: not dialog.isVisible(), timeout=3000)
    rig.workspace.set_mode(WorkspaceMode.PLAN)
    rig.settle(150)
    assert _agent_picture(rig)["image_width_px"] == 640
    assert capture.dialog is dialog, "the closed dialog and its unsaved tour are kept"
    rig.workspace.set_mode(WorkspaceMode.VIEW3D)
    rig.open_3d()
    assert capture.dialog is dialog and capture.tour_action.isEnabled()


def test_settings_only_set_in_the_hidden_view_are_carried_to_the_owners_next_view(rig: Rig) -> None:
    """Photo mode and Cutaway set in the hidden view do not refuse the agent; the owner's
    next 3D view has them again (now over the owner's own taken-over engine, #1271)."""
    rig.bed(100.0, 100.0)
    rig.open_3d()
    workspace, capture = rig.workspace, rig.workspace.capture
    capture.set_photo_mode(True)
    workspace.set_cutaway(True)
    workspace.set_mode(WorkspaceMode.PLAN)
    rig.settle(150)
    _agent_picture(rig)
    workspace.set_mode(WorkspaceMode.VIEW3D)
    rig.open_3d()
    assert capture.photo_mode and workspace.cutaway_action.isChecked()


def test_an_owner_walking_in_the_hidden_view_walks_on_from_the_same_spot(rig: Rig) -> None:
    """Walking is only SET in the hidden view: it does not refuse the agent, and after the
    engine swap the owner stands where they stood and looks where they looked - not at
    the orbit target, where a new walk would start (senior review round 4)."""
    from open_garden_planner.core.scene3d.walk import WalkState

    rig.bed(100.0, 100.0)
    rig.open_3d()
    workspace = rig.workspace
    assert workspace.set_walking(True)
    walk = workspace.walk
    start = walk.state
    # the owner walked 3 m east and 2 m south of where the walk began, and turned
    walked = (start.east + 300.0, start.north - 200.0)
    walk._state = WalkState(walked[0], walked[1], 123.0, -12.0, 0.0, walked)
    workspace.set_mode(WorkspaceMode.PLAN)
    rig.settle(150)
    _agent_picture(rig)
    workspace.set_mode(WorkspaceMode.VIEW3D)
    rig.open_3d()
    assert workspace.walking
    after = workspace.walk.state
    assert (after.east, after.north, after.yaw_deg, after.pitch_deg) == pytest.approx(
        (walked[0], walked[1], 123.0, -12.0))


def test_a_walk_not_yet_taken_up_survives_a_second_swap(rig: Rig) -> None:
    """The owner opens 3D after an agent's picture and goes back to the plan before the
    document reached the new engine; a second agent picture swaps that engine too. The
    carried walk is still the owner's (senior review round 5)."""
    from open_garden_planner.core.scene3d.walk import WalkState

    rig.bed(100.0, 100.0)
    rig.open_3d()
    workspace = rig.workspace
    assert workspace.set_walking(True)
    start = workspace.walk.state
    walked = (start.east + 300.0, start.north - 200.0)
    workspace.walk._state = WalkState(walked[0], walked[1], 123.0, -12.0, 0.0, walked)
    for _swap in range(2):
        workspace.set_mode(WorkspaceMode.PLAN)
        rig.settle(150)
        _agent_picture(rig)
        workspace.set_mode(WorkspaceMode.VIEW3D)   # over the same engine, back and forth
    rig.open_3d()
    assert workspace.walking
    after = workspace.walk.state
    assert (after.east, after.north, after.yaw_deg) == pytest.approx((walked[0], walked[1], 123.0))


def test_the_hidden_view_refusal_names_what_refuses() -> None:
    """The agent's ``hidden_view`` text names the work that refuses it, and nothing that
    is only carried (``Workspace._owner_has_3d_state``)."""
    text = BLOCKERS["hidden_view"]
    for refusing in ("camera tour", "sun sweep", "growth jump"):
        assert refusing in text
    for carried in ("photo mode", "walking", "analysis"):
        assert carried not in text


def test_the_owner_is_told_while_the_unseen_engine_starts_and_the_notice_goes(rig: Rig) -> None:
    notices: list[str] = []
    rig.workspace.agent_notice.connect(notices.append)
    rig.bed(100.0, 100.0)
    with pytest.raises(CaptureRefused):
        rig.workspace.capture.agent_picture((640, 360))
    assert notices and "preparing a 3D picture" in notices[0], "said before the work"
    _ready_unseen(rig)
    rig.qtbot.waitUntil(lambda: notices[-1] == "", timeout=3000)
    assert len(notices) == 2


def test_an_unseen_engine_whose_device_fails_leaves_nothing_warm_and_clears_its_notice(
        rig: Rig) -> None:
    """The unseen engine's graphics device fails before it is ready (senior review round
    1's fix, pinned in round 2): it is no longer the agent's engine, its warm time stops,
    the owner's notice goes, and the next call hears "unavailable"."""
    notices: list[str] = []
    rig.workspace.agent_notice.connect(notices.append)
    rig.bed(100.0, 100.0)
    with pytest.raises(CaptureRefused):
        rig.workspace.capture.agent_picture((640, 360))
    assert rig.workspace.agent_engine and notices and notices[-1]
    rig.workspace._graphics_failed("device removed")
    assert not rig.workspace.agent_engine
    assert not rig.workspace._agent_warm_timer.isActive()
    assert notices[-1] == "", "the notice went"
    with pytest.raises(CaptureRefused) as refused:
        rig.workspace.capture.agent_picture((640, 360))
    assert refused.value.code == "unavailable"


def test_the_window_shows_the_notice_in_its_status_bar_and_clears_only_its_own(qtbot: Any) -> None:
    from open_garden_planner.app.application import GardenPlannerApp

    window = GardenPlannerApp()
    qtbot.addWidget(window)
    status = window.statusBar()
    window._workspace.agent_notice.emit("An AI assistant is preparing a 3D picture…")
    assert status.currentMessage() == "An AI assistant is preparing a 3D picture…"
    window._workspace.agent_notice.emit("")
    assert status.currentMessage() == ""
    window._workspace.agent_notice.emit("An AI assistant is preparing a 3D picture…")
    status.showMessage("Auto-saved")   # a newer message is not the notice's to clear
    window._workspace.agent_notice.emit("")
    assert status.currentMessage() == "Auto-saved"


def test_set_3d_walk_off_cancels_carried_walk_before_document_shown(rig: Rig) -> None:
    """#1061: set_3d_walk(on=False) during the build hold cancels a carried walk."""
    from unittest.mock import MagicMock

    from open_garden_planner.ui.operations import view3d as view3d_ops

    rig.bed(100.0, 100.0)
    rig.open_3d()
    workspace = rig.workspace
    assert workspace.set_walking(True)
    workspace.set_mode(WorkspaceMode.PLAN)
    rig.settle(150)
    _agent_picture(rig)
    workspace._end_agent_engine()   # the agent's warm time ends before the owner returns
    # Enter 3D without settling: carried walk is pending while the new build holds.
    workspace.set_mode(WorkspaceMode.VIEW3D)
    assert workspace.walk_pending and not workspace.walking

    ctx = MagicMock()
    ctx.workspace = workspace
    res = view3d_ops.set_3d_walk(ctx, on=False)
    assert res["walking"] is False
    assert not workspace.walk_pending

    # After the document finishes building, walk stays off.
    rig.open_3d()
    assert not workspace.walking


def test_reset_view_cancels_carried_walk_before_document_shown(rig: Rig) -> None:
    """#1061: Reset 3D View during the build hold cancels a carried walk."""
    rig.bed(100.0, 100.0)
    rig.open_3d()
    workspace = rig.workspace
    assert workspace.set_walking(True)
    workspace.set_mode(WorkspaceMode.PLAN)
    rig.settle(150)
    _agent_picture(rig)
    workspace._end_agent_engine()
    workspace.set_mode(WorkspaceMode.VIEW3D)
    assert workspace.walk_pending and not workspace.walking

    workspace.reset_view()
    assert not workspace.walk_pending

    rig.open_3d()
    assert not workspace.walking


def test_unseen_startup_exception_does_not_fail_owners_first_open(rig: Rig) -> None:
    """#1061: a synchronous unseen startup exception leaves owner's 3D open working."""
    rig.bed(100.0, 100.0)
    real_factory = rig.workspace.engine_factory
    fail_once = [True]

    def _flaky_factory(*args: Any, **kwargs: Any) -> Any:
        if fail_once[0]:
            fail_once[0] = False
            raise RuntimeError("transient headless init error")
        return real_factory(*args, **kwargs)

    rig.workspace.engine_factory = _flaky_factory
    with pytest.raises(CaptureRefused) as refused:
        rig.workspace.capture.agent_picture((640, 360))
    assert refused.value.code == "unavailable"
    assert rig.workspace.view3d_state is View3DState.NOT_STARTED
    assert not rig.workspace.agent_engine

    # Owner's first 3D open still starts normally.
    rig.open_3d()
    assert rig.workspace.view3d_state is View3DState.RUNNING

    # Returning to Plan mode after a healthy owner frame allows agent pictures again
    # (#1271: over the owner's warm hidden engine, answered without a wait).
    rig.workspace.set_mode(WorkspaceMode.PLAN)
    rig.settle(150)
    assert _agent_picture(rig)["image_width_px"] == 640


def test_unseen_show_unseen_exception_clears_notice_and_leaves_owners_open_working(
    rig: Rig,
) -> None:
    """#1061: a late failure in host.show_unseen() cleans up, clears the notice, and
    leaves the owner's first 3D open working."""
    notices: list[str] = []
    rig.workspace.agent_notice.connect(notices.append)
    rig.bed(100.0, 100.0)
    real_factory = rig.workspace.engine_factory
    fail_once = [True]

    def _late_fail_factory(*args: Any, **kwargs: Any) -> Any:
        host, sink = real_factory(*args, **kwargs)
        if fail_once[0]:
            fail_once[0] = False

            def _boom() -> None:
                raise RuntimeError("show_unseen failed")

            host.show_unseen = _boom  # type: ignore[method-assign]
        return host, sink

    rig.workspace.engine_factory = _late_fail_factory
    with pytest.raises(CaptureRefused) as refused:
        rig.workspace.capture.agent_picture((640, 360))
    assert refused.value.code == "unavailable"
    assert rig.workspace.view3d_state is View3DState.NOT_STARTED
    assert not rig.workspace.agent_engine
    assert rig.workspace._host is None
    assert notices and notices[-1] == ""

    # Owner's first 3D open still starts cleanly.
    rig.open_3d()
    assert rig.workspace.view3d_state is View3DState.RUNNING


def test_eye_height_change_preserves_carried_walk(rig: Rig) -> None:
    """#1061: changing eye height during the build hold keeps the carried walk pending."""
    rig.bed(100.0, 100.0)
    rig.open_3d()
    workspace = rig.workspace
    assert workspace.set_walking(True)
    workspace.set_mode(WorkspaceMode.PLAN)
    rig.settle(150)
    _agent_picture(rig)
    workspace._end_agent_engine()
    workspace.set_mode(WorkspaceMode.VIEW3D)
    assert workspace.walk_pending and not workspace.walking

    workspace._on_eye_height_action(150.0)
    assert workspace.eye_height_cm == 150.0
    assert workspace.walk_pending

    rig.open_3d()
    assert workspace.walking
    assert workspace.eye_height_cm == 150.0


def test_unseen_health_poll_exception_tears_down_cleanly(rig: Rig) -> None:
    """#1061: an exception in host.health() on an unseen engine tears it down and
    leaves the owner's first 3D open working."""
    notices: list[str] = []
    rig.workspace.agent_notice.connect(notices.append)
    rig.bed(100.0, 100.0)
    with pytest.raises(CaptureRefused):
        rig.workspace.capture.agent_picture((640, 360))
    assert rig.workspace.agent_engine and rig.workspace._host is not None

    def _health_boom() -> Any:
        raise RuntimeError("health probe exploded")

    rig.workspace._host.health = _health_boom  # type: ignore[method-assign]
    rig.workspace._poll_health()

    assert not rig.workspace.agent_engine
    assert rig.workspace._host is None
    assert rig.workspace.view3d_state is View3DState.NOT_STARTED
    assert notices and notices[-1] == ""

    rig.open_3d()
    assert rig.workspace.view3d_state is View3DState.RUNNING


def test_mcp_walk_off_with_eye_height_cancels_carried_walk(rig: Rig) -> None:
    """#1061: explicit set_3d_walk(on=False, eye_height_cm=150) cancels carried walk
    and applies the new eye height."""
    from unittest.mock import MagicMock

    from open_garden_planner.ui.operations import view3d as view3d_ops

    rig.bed(100.0, 100.0)
    rig.open_3d()
    workspace = rig.workspace
    assert workspace.set_walking(True)
    workspace.set_mode(WorkspaceMode.PLAN)
    rig.settle(150)
    _agent_picture(rig)
    workspace._end_agent_engine()
    workspace.set_mode(WorkspaceMode.VIEW3D)
    assert workspace.walk_pending and not workspace.walking

    ctx = MagicMock()
    ctx.workspace = workspace
    res = view3d_ops.set_3d_walk(ctx, on=False, eye_height_cm=150.0)
    assert res["walking"] is False
    assert res["eye_height_cm"] == 150.0
    assert not workspace.walk_pending

    rig.open_3d()
    assert not workspace.walking
    assert workspace.eye_height_cm == 150.0


def test_unseen_activation_exception_in_on_pane_showing_tears_down_cleanly(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1061: an exception in _on_pane_showing during unseen activation tears down
    the unseen engine and leaves the owner's first 3D open working."""
    notices: list[str] = []
    rig.workspace.agent_notice.connect(notices.append)
    rig.bed(100.0, 100.0)

    real_showing = rig.workspace._on_pane_showing
    fail_once = [True]

    def _flaky_showing(shown: bool = False) -> None:
        if fail_once[0]:
            fail_once[0] = False
            raise RuntimeError("activation hook failed")
        real_showing(shown)

    monkeypatch.setattr(rig.workspace, "_on_pane_showing", _flaky_showing)
    with pytest.raises(CaptureRefused) as refused:
        rig.workspace.capture.agent_picture((640, 360))
    assert refused.value.code == "unavailable"
    assert not rig.workspace.agent_engine
    assert rig.workspace._host is None
    assert rig.workspace.view3d_state is View3DState.NOT_STARTED
    assert notices and notices[-1] == ""

    rig.open_3d()
    assert rig.workspace.view3d_state is View3DState.RUNNING


def test_unseen_terminal_sync_failure_tears_down_and_recovers(rig: Rig) -> None:
    """#1061: terminal Scene3DController.failed on an unseen engine tears it down,
    refuses the agent with unavailable, and still lets the owner open 3D and recover."""
    notices: list[str] = []
    rig.workspace.agent_notice.connect(notices.append)
    rig.bed(100.0, 100.0)
    with pytest.raises(CaptureRefused):
        rig.workspace.capture.agent_picture((640, 360))
    assert rig.workspace.agent_engine and rig.workspace._host is not None

    rig.workspace._on_sync_failed("fatal scene sync error")
    assert not rig.workspace.agent_engine
    assert rig.workspace._host is None
    assert rig.workspace.view3d_state is View3DState.NOT_STARTED
    assert notices and notices[-1] == ""

    with pytest.raises(CaptureRefused) as refused:
        rig.workspace.capture.agent_picture((640, 360))
    assert refused.value.code == "unavailable"

    rig.open_3d()
    assert rig.workspace.view3d_state is View3DState.RUNNING
