"""Parity scenarios: the 3D workspace tools (``agent_api/tools/view3d.py``, #835).

The suite runs under ``QT_QPA_PLATFORM=offscreen``, where Qt Quick 3D cannot render
(``tests/parity/scenarios/render.py``). So the workspace's engine is replaced at its own
seam (``Workspace.engine_factory``, the director's-cut rig's ``CapturingHost``): the tool,
the operation, the workspace and its coordinators are the real ones, over a real MCP
transport; only the pictures are stand-ins. What a real engine draws is in the render tier
(``tests/integration/test_agent_3d_control_render.py``).

Every set-up starts from one quiet state (``_quiet``): the plan mode, no walk, no analysis,
clear weather, photo mode off, no recording, and the Garden Plan tab in front. Every call
here is ``not_undoable``: the generic assertions are that nothing was pushed and, for the
read, that nothing changed.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from PyQt6.QtGui import QImage

from tests.parity.harness import Harness, Result, pump_until
from tests.parity.scenario import Bag, Refusal, Scenario, Variant

_TOUR = {"format": "png", "duration_s": 1.0, "fps": 24, "size": "1280x720"}


def _workspace(h: Harness) -> Any:
    return h.app._workspace


def _stand_in_engine(h: Harness) -> None:
    """Build the engine at the seam, once per app: a stand-in host and sink."""
    from open_garden_planner.core.scene3d import RecordingSink
    from open_garden_planner.ui.view3d.init_guard import Init3DGuard
    from tests.integration.test_directors_cut import CapturingHost

    workspace = _workspace(h)
    if getattr(workspace, "_parity_stand_in", False):
        return

    def factory(prefer_software: bool) -> Any:
        return CapturingHost(prefer_software), RecordingSink()

    workspace.engine_factory = factory
    # the start marker of the real engine goes under the test's folder, not the user's
    workspace._guard = Init3DGuard(h.files, pid=4242, is_running=lambda _pid: False)
    workspace._parity_stand_in = True


def _quiet(h: Harness, bag: Bag | None = None) -> None:
    """The quiet state every scenario starts from (module docstring)."""
    from open_garden_planner.core.scene3d.photo import NO_PHOTO
    from open_garden_planner.ui.view3d.analysis_modes import DrapeMode
    from open_garden_planner.ui.view3d.workspace import WorkspaceMode

    _stand_in_engine(h)
    workspace = _workspace(h)
    capture = workspace.capture
    if capture.recording:
        capture.cancel_recording()
        pump_until(lambda: not capture.recording, 30.0, "the recording to end")
    if workspace.controller is not None:
        workspace.set_walking(False)
        analysis = workspace.analysis
        if analysis is not None:
            workspace.set_sweeping(False)
            workspace.set_drape_mode(DrapeMode.NONE)
            workspace.set_sun_path_visible(False)
            workspace.set_cutaway(False)
        if workspace.growth is not None:
            workspace.growth_back()
        capture.set_photo_mode(False)
    capture.set_settings(NO_PHOTO)
    workspace._eye_height = None
    workspace.living.set_weather("clear")
    workspace.living.set_life_enabled(True)
    workspace.set_mode(WorkspaceMode.PLAN)
    h.app._tab_widget.setCurrentIndex(0)


def _ready(h: Harness) -> None:
    """Wait for the stand-in engine to be built and its first frame to be 'presented'."""
    from tests.integration.test_view3d_workspace_widget import pipeline_settled

    workspace = _workspace(h)
    pump_until(lambda: pipeline_settled(workspace), 10.0, "the 3D pipeline to settle")
    workspace.host.health_now.frames_presented = 3
    workspace._poll_health()
    pump_until(lambda: workspace.capture.capture_blocker() is None, 10.0, "the 3D view to be ready")


def _open(h: Harness, bag: Bag) -> None:
    """3D open and ready, through the tool an agent uses."""
    _quiet(h, bag)
    h.setup("set_workspace_mode", {"mode": "split"})
    _ready(h)


def _walking(h: Harness, bag: Bag) -> None:
    _open(h, bag)
    h.setup("set_3d_walk", {"on": True})


def _check_pitch(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["pitch_deg"] == _workspace(h).walk.state.pitch_deg == -35.0
    eye, target, _fov = _workspace(h).host.cameras[-1]
    assert target[2] < eye[2]


def _recording(h: Harness, bag: Bag) -> None:
    """3D open and a recording running, started through ``record_3d_tour``."""
    _open(h, bag)
    # a folder of its own each time: a tour refuses one that holds another tour's frames
    folder = bag["files"] / f"running-{uuid.uuid4().hex[:8]}"
    h.setup("record_3d_tour", {**_TOUR, "file_path": str(folder), "duration_s": 5.0})
    assert _workspace(h).capture.recording_file


def _state(h: Harness) -> dict[str, Any]:
    return dict(h.setup("get_3d_state"))


def _check_state(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["mode"] == "plan" and value["engine_state"] == "not_started"
    assert value["picture_ready"] is False and value["blocker"] == "not_open"
    assert value["weather"] == "clear" and value["recording"] is False


def _check_mode(h: Harness, bag: Bag, result: Result) -> None:
    workspace = _workspace(h)
    assert result.value()["mode"] == "split" and workspace.mode.value == "split"
    assert h.app._tab_widget.currentIndex() == 0


def _tasks_tab_in_front(h: Harness, bag: Bag) -> None:
    """Split mode with another tab in front: the 3D view is there, nobody sees it."""
    from open_garden_planner.ui.view3d.workspace import WorkspaceMode

    _quiet(h, bag)
    _workspace(h).set_mode(WorkspaceMode.SPLIT)
    h.app._tab_widget.setCurrentIndex(1)


def _check_tab_back(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["mode_changed"] is False and value["garden_plan_tab_switched"] is True
    assert h.app._tab_widget.currentIndex() == 0


def _check_reset(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["action"] == "reset_3d_view" and result.value()["walking"] is False


def _check_walk(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["walking"] is True and result.value()["eye_height_cm"] == 110.0
    assert _workspace(h).walking and _state(h)["walking"] is True


def _check_analysis(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert (value["ground_overlay"], value["sun_path"], value["cutaway"]) == ("shadows", True, True)
    state = _state(h)
    assert (state["ground_overlay"], state["sun_path"], state["cutaway"]) == ("shadows", True, True)
    assert _workspace(h).host.roofs_hidden is True


def _check_years(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    today = h.app._sim_clock.plan_date
    assert value["years_ahead"] == 3 and value["plan_date"] == today.isoformat()
    assert _state(h)["start_date"] == value["start_date"] != value["plan_date"]


def _check_weather(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["weather"] == "rain" and result.value()["wildlife"] is False
    assert h.app._project_manager.plan_weather == "rain", "the plan keeps a concrete weather"
    assert _state(h)["weather"] == "rain"


def _check_photo_mode(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["photo_mode"] is True and value["exposure_ev"] == 0.5 and value["grade"] == "film"
    assert _workspace(h).host.photos[-1].exposure_ev == 0.5


def _check_photo_saved(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    path = Path(value["file_path"])
    assert path.parent == bag["files"] and path.suffix == ".png"
    image = QImage(str(path))
    assert (image.width(), image.height()) == (1920, 1080) == (value["width_px"], value["height_px"])


def _check_tour_started(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["started"] is True and value["frames"] == 24
    state = _state(h)
    assert state["recording"] is True and state["frames_total"] == 24, "it runs on, in the background"
    capture = _workspace(h).capture
    pump_until(lambda: not capture.recording, 60.0, "the recording to end")
    assert _state(h)["last_recording"]["outcome"] == "finished"
    assert len(list((bag["files"] / "tour").glob("frame_*.png"))) == 24


def _check_cancelled(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["cancelling"] is True
    capture = _workspace(h).capture
    pump_until(lambda: not capture.recording, 60.0, "the recording to end")
    assert _state(h)["last_recording"]["outcome"] == "cancelled"


_NOT_OPEN = "The 3D view is not open"
_RECORDING = "A camera tour is being recorded"

SCENARIOS: dict[str, Scenario] = {
    "get_3d_state": Scenario(call={}, setup=_quiet, check=_check_state),
    "set_workspace_mode": Scenario(
        call={"mode": "split"}, setup=_quiet, check=_check_mode,
        refusals=(
            Refusal({"mode": "plan"}, "is already in 'plan' mode", setup=_quiet, redo=True),
        ),
        variants=(
            # in the right mode with another tab in front: only the tab comes back
            Variant({"mode": "split"}, setup=_tasks_tab_in_front, check=_check_tab_back),
        ),
    ),
    "reset_3d_view": Scenario(
        call={}, setup=_open, check=_check_reset,
        refusals=(Refusal({}, _NOT_OPEN, setup=_quiet),),
    ),
    "set_3d_walk_pitch": Scenario(
        call={"pitch_deg": -35.0}, setup=_walking, check=_check_pitch,
        refusals=(
            Refusal({"pitch_deg": 20}, "Call set_3d_walk(on=true) first", setup=_open),
            Refusal({"pitch_deg": -81}, "Use a finite pitch_deg from -80 to 80", setup=_walking),
        ),
    ),
    "set_3d_walk": Scenario(
        call={"on": True, "eye_height_cm": 110.0}, setup=_open, check=_check_walk,
        refusals=(
            Refusal({"on": True}, _NOT_OPEN, setup=_quiet),
            Refusal({"on": True, "eye_height_cm": 170.0}, "eye_height_cm must be 165",
                    setup=_open),
        ),
    ),
    "set_3d_analysis": Scenario(
        call={"ground_overlay": "shadows", "sun_path": True, "cutaway": True},
        setup=_open, check=_check_analysis,
        refusals=(
            Refusal({"cutaway": True}, _NOT_OPEN, setup=_quiet),
            Refusal({}, "Give at least one of ground_overlay", setup=_open),
            Refusal({"sweep_day": True, "ground_overlay": "shadows"},
                    "A day sweep always lays the hours-of-sun map", setup=_open),
            Refusal({"cutaway": True}, _RECORDING, setup=_recording),
        ),
    ),
    "set_3d_years_ahead": Scenario(
        call={"years": 3}, setup=_open, check=_check_years,
        refusals=(
            Refusal({"years": 1}, _NOT_OPEN, setup=_quiet),
            Refusal({"years": 0}, "already the start date", setup=_open),
        ),
    ),
    "set_3d_weather": Scenario(
        call={"weather": "rain", "wildlife": False}, setup=_quiet, check=_check_weather,
        refusals=(
            Refusal({}, "Give weather, wildlife or both", setup=_quiet),
            Refusal({"weather": "clear", "wildlife": True},
                    "already as asked", setup=_quiet),
            Refusal({"weather": "snow"}, _RECORDING, setup=_recording),
        ),
    ),
    "set_3d_photo_mode": Scenario(
        call={"on": True, "exposure_ev": 0.5, "grade": "film"}, setup=_open,
        check=_check_photo_mode,
        refusals=(
            Refusal({"on": True}, _NOT_OPEN, setup=_quiet),
            Refusal({"on": True, "exposure_ev": 3.0}, "exposure_ev must lie between",
                    setup=_open),
        ),
    ),
    "save_3d_photo": Scenario(
        call=lambda bag: {"file_path": str(bag["files"] / "photo.png"), "size": "1080p"},
        setup=_open, check=_check_photo_saved,
        refusals=(
            Refusal(lambda bag: {"file_path": str(bag["files"] / "photo.png")}, _NOT_OPEN,
                    setup=_quiet),
            Refusal(lambda bag: {"file_path": str(bag["files"] / "missing" / "photo.png")},
                    "Parent directory does not exist", setup=_open),
        ),
    ),
    "record_3d_tour": Scenario(
        call=lambda bag: {**_TOUR, "file_path": str(bag["files"] / "tour")},
        setup=_open, check=_check_tour_started,
        refusals=(
            Refusal(lambda bag: {**_TOUR, "file_path": str(bag["files"] / "tour")}, _NOT_OPEN,
                    setup=_quiet),
            Refusal(lambda bag: {**_TOUR, "file_path": str(bag["files"] / "tour"),
                                 "motion": "path"}, "needs at least two different camera keys",
                    setup=_open),
        ),
    ),
    "cancel_3d_recording": Scenario(
        call={}, setup=_recording, check=_check_cancelled,
        refusals=(Refusal({}, "No camera tour is being recorded", setup=_open),),
    ),
}


# ── tours kept in the plan (#826 group A): plan data, one undo step each, no engine ─────

_KEYS = [
    {"eye": [0.0, -500.0, 300.0], "target": [500.0, 500.0, 0.0], "fov_deg": 40.0},
    {"eye": [1000.0, -500.0, 300.0], "target": [500.0, 500.0, 0.0], "fov_deg": 40.0},
]
_FLIGHT: dict[str, Any] = {"name": "Promo Flight", "motion": "path", "keys": _KEYS,
                           "duration_s": 12.0}
_ORBIT: dict[str, Any] = {
    "name": "Drone", "motion": "orbit", "duration_s": 15.0, "fps": 25,
    "orbit": {"target": [500.0, 400.0], "distance_cm": 1500.0, "yaw_deg": 30.0,
              "pitch_deg": 20.0, "fov_deg": 40.0, "turns": 0.5, "clockwise": False,
              "ease": True},
}
_DAWN: dict[str, Any] = {"name": "Dawn", "motion": "hold", "held": _KEYS[0],
                         "time_range": ["06:00", "09:00"], "duration_s": 12.0}


def _a_flight(h: Harness, bag: Bag) -> None:
    h.setup("save_camera_tour", _FLIGHT)


def _two_tours(h: Harness, bag: Bag) -> None:
    h.setup("save_camera_tour", _FLIGHT)
    h.setup("save_camera_tour", _DAWN)


def _no_tour(h: Harness, bag: Bag) -> None:
    """A refusal's own set-up that keeps no tour."""


def _names(h: Harness) -> list[str]:
    return [tour.name for tour in h.project.camera_tours]


def _check_tours_read(h: Harness, bag: Bag, result: Result) -> None:
    tours = result.value()["tours"]
    assert [t["name"] for t in tours] == ["Promo Flight", "Dawn"]
    assert tours[1]["time_range"] == ["06:00", "09:00"]


def _check_flight_saved(h: Harness, bag: Bag, result: Result) -> None:
    assert _names(h) == ["Promo Flight"] and result.value()["replaced"] is False


def _check_orbit_saved(h: Harness, bag: Bag, result: Result) -> None:
    (tour,) = h.project.camera_tours
    assert tour.orbit is not None and tour.orbit.turns == 0.5 and tour.orbit.ease
    assert result.value()["tour"]["orbit"]["clockwise"] is False


def _check_replaced(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["replaced"] is True
    assert [t.duration_s for t in h.project.camera_tours] == [20.0, 12.0]


def _check_renamed(h: Harness, bag: Bag, result: Result) -> None:
    assert _names(h) == ["Morning", "Dawn"]


def _check_deleted(h: Harness, bag: Bag, result: Result) -> None:
    assert _names(h) == ["Dawn"]


TOUR_SCENARIOS: dict[str, Scenario] = {
    "list_camera_tours": Scenario(call={}, setup=_two_tours, check=_check_tours_read),
    "save_camera_tour": Scenario(
        call=_FLIGHT,
        check=_check_flight_saved,
        variants=(
            Variant(_ORBIT, check=_check_orbit_saved),
            Variant({**_FLIGHT, "name": "promo flight", "duration_s": 20.0, "replace": True},
                    setup=_two_tours, check=_check_replaced),
        ),
        refusals=(
            Refusal({**_FLIGHT, "duration_s": 20.0}, "Pass replace=true to replace it",
                    setup=_a_flight, redo=True),
            Refusal({**_FLIGHT, "keys": _KEYS[:1]}, "needs at least two different keys"),
            Refusal(_FLIGHT, "already keeps exactly this tour", setup=_a_flight),
        ),
    ),
    "rename_camera_tour": Scenario(
        call={"name": "promo flight", "new_name": "Morning"},
        setup=_two_tours,
        check=_check_renamed,
        refusals=(
            Refusal({"name": "Promo Flight", "new_name": "DAWN"},
                    "already has a camera tour named"),
            Refusal({"name": "Sunset", "new_name": "Dusk"}, "has no camera tour named"),
        ),
    ),
    "delete_camera_tour": Scenario(
        call={"name": "PROMO FLIGHT"},
        setup=_two_tours,
        check=_check_deleted,
        refusals=(
            Refusal({"name": "Promo Flight"}, "has no camera tour named", setup=_no_tour),
        ),
    ),
    "set_3d_camera": Scenario(
        setup=_open,
        call={"target_x_cm": 500.0, "target_y_cm": 400.0, "distance_cm": 1500.0,
              "azimuth_deg": 45.0, "elevation_deg": 35.0},
        check=lambda _h, _bag, result: _check_camera_set(result),
        refusals=(
            Refusal({}, "Pass at least one camera parameter"),
            Refusal({"distance_cm": 10.0}, "distance_cm must be between"),
            Refusal({"eye_x_cm": 100.0}, "require walk mode"),
        ),
    ),
}


def _check_camera_set(result: Result) -> None:
    value = result.value()
    assert value["action"] == "set_3d_camera" and value["mode"] == "orbit"
    assert value["distance_cm"] == 1500.0 and value["azimuth_deg"] == 45.0


SCENARIOS.update(TOUR_SCENARIOS)
