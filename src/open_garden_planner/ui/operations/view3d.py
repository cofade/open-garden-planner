"""3D workspace operations (#835, ADR-084 addendum): the mode, the camera, the analysis
switches, the plan date ahead, the weather, photo mode, a saved photo and a recorded tour.

The 3D pane's own controls (the Plan / 3D / Split switch, the Analyze menu, the Weather
menu, the Capture menu and the photo row, Save Photo) and the agent's tools run these
bodies. None of those touches the plan's undo stack: they are session state of the view
(the weather is also kept in the plan, as the menu always did), a picture and a video. The
exception is the plan's saved camera tours at the end of the module (#826): saving,
renaming and deleting one is ONE undo step each, they need no 3D engine, and a recording
does not refuse them (a saved tour is plan data; the recording runs its own spec).

**One guard.** Every operation that needs the 3D view running asks ``_engine`` first, which
refuses with ``CaptureRefused``'s own code and sentence (``workspace_capture.BLOCKERS``)
instead of calling a setter that would silently do nothing without an engine. While a
camera tour is RECORDED (a run that writes a file) every operation here refuses with
``recording``, except the reads, the cancel and the saved-tour writes: the recording drives
the sim clock and the camera. A preview of a tour in the dialog does not count (the owner's own controls keep
working as they always did); it still blocks a picture (``capture_blocker``).

**One clock rule.** A write of the shared sun clock (``set_sun_clock``, a day sweep, the years
ahead) asks ``tour_holds_clock``: refused ``tour_recording`` while a recording writes a file or
a tour holds the owner's reading (a preview that moves the date or time). The owner's Save
Photo passes ``while_busy`` and renders while the pipeline is busy, as it always did.

**Nothing waits for a recording.** ``record_3d_tour`` starts the recorder, which is paced
by the main thread's event loop frame by frame, and returns at once; ``get_3d_state``
reports its progress and how it ended. A photo is one frame on the main thread, as
``render_3d`` is (30 s hop, ``warming_up`` asked again for a bounded time).
"""

from __future__ import annotations

import logging
import math
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from open_garden_planner.config.paths import default_save_path
from open_garden_planner.core.operations import AGENT_CALL, OperationRefused, operation
from open_garden_planner.core.plain_text import log_text
from open_garden_planner.ui.view3d.workspace_capture import (
    BLOCKERS,
    PHOTO_SIZES,
    CaptureRefused,
)

if TYPE_CHECKING:
    from open_garden_planner.ui.operations.context import OpContext

_LOG = logging.getLogger(__name__)

#: Why none of these operations is an undo step.
VIEW_REASON = (
    "It changes what the 3D view shows, not the plan: the view's state is not on the undo "
    "stack."
)
FILE_REASON = "It writes a file to disk and does not change the plan."
#: The weather is the one view setting the plan also keeps (``set_plan_weather``): the
#: menu always stored a concrete choice with the plan, and never as an undo step.
WEATHER_REASON = (
    "A weather is a setting of the view that the plan also remembers, as the Weather menu "
    "always did; it was never an undo step."
)

#: The warming-up refusal is asked again for a bounded time (#736).
WARMING_UP = "warming_up"
#: The ways to a mode, as ``WorkspaceMode`` values.
_MODES = ("plan", "3d", "split")
_OVERLAYS = ("none", "shadows", "sun_hours")
_YEARS = (0, 1, 3, 10)
_MOTIONS = ("orbit", "path", "hold", "held")
_FORMATS = ("mp4", "png")
_PHOTO_SUFFIXES = (".png", ".jpg", ".jpeg")
#: The most keys a path takes (``core/camera_tours.MAX_TOUR_KEYS``).
_MAX_KEYS = 100
#: What a refusal for a view that is not open adds: the way to open it.
_NOT_OPEN_HINT = (
    " To open it yourself, call set_workspace_mode with '3d' or 'split', then wait until "
    "get_3d_state reports picture_ready."
)


# ---------------------------------------------------------------- the guards


def _workspace(ctx: OpContext) -> Any:
    workspace = ctx.workspace
    if workspace is None:
        raise OperationRefused("unavailable", BLOCKERS["unavailable"])
    return workspace


def _blocked(code: str) -> OperationRefused:
    text = BLOCKERS[code]
    if code == "not_open":
        text += _NOT_OPEN_HINT
    return OperationRefused(code, text)


def _not_recording(workspace: Any) -> None:
    """Refuse while a recording runs: it drives the sim clock and the camera."""
    if workspace.capture.recording_file:
        raise OperationRefused(
            "recording",
            "A camera tour is being recorded: the recording drives the plan's date and the "
            "camera, so nothing of the 3D view is changed meanwhile. Wait until get_3d_state "
            "reports recording false, or stop it with cancel_3d_recording. Nothing was "
            "changed.",
        )



#: The one refusal of a write of the shared sun clock while a tour holds it (#824, #835).
TOUR_CLOCK_SENTENCE = (
    "A 3D camera tour is recording, or is moving the plan's date and time and puts the "
    "owner's reading back when it ends, so a change of the date or time now would be lost. "
    "Wait until get_3d_state reports recording false, or stop it with cancel_3d_recording, "
    "then try again. Nothing was changed."
)


def tour_holds_clock(capture: Any) -> bool:
    """THE rule for writes of the shared sun clock while a camera tour runs (#824, #835).

    True while a recording writes a file (it moves the clock frame by frame) or while any
    tour holds the owner's reading to put it back when it ends (``held_reading``), a
    preview that moves the date or time included: a write then would be overwritten. A
    preview of a plain flight never touches the clock, so it holds nothing.
    ``set_sun_clock``, the day sweep and the years ahead ask this, and ``get_sun_clock``
    reports it as ``tour_recording``.
    """
    if capture is None:
        return False
    return bool(capture.recording_file or capture.held_reading() is not None)


def require_clock_free(capture: Any) -> None:
    """Refuse a write of the shared sun clock while ``tour_holds_clock``."""
    if tour_holds_clock(capture):
        raise OperationRefused("tour_recording", TOUR_CLOCK_SENTENCE)


def _engine(ctx: OpContext) -> Any:
    """The workspace with its engine showing, or the refusal that says why not."""
    workspace = _workspace(ctx)
    _not_recording(workspace)
    code = workspace.capture.capture_blocker()
    if (code in (WARMING_UP, "recording") and workspace.controller is not None
            and workspace.analysis is not None):
        # The engine is built and its pane is showing, but a frame is not out yet or the
        # pipeline is busy (or a PREVIEW runs): the pane's own controls are enabled then
        # and always worked, so they do here too. Only a picture waits for all of it.
        code = None
    if code is not None:
        raise _blocked(code)
    return workspace


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _years_ahead(origin: date | None, today: date) -> int:
    return 0 if origin is None else max(0, round((today - origin).days / 365.25))


# ---------------------------------------------------------------- the state


@operation(domain="view3d", effect="read", gate="open", timeout_s=30.0)
def get_3d_state(ctx: OpContext) -> dict[str, Any]:
    """Everything the 3D tools set, and whether a picture can be taken now."""
    workspace = _workspace(ctx)
    capture = workspace.capture
    analysis, growth, living = workspace.analysis, workspace.growth, workspace.living
    blocker = capture.capture_blocker()
    today = ctx.plan_date()
    settings = capture.settings
    progress = capture.tour_progress
    paused = bool(capture.tour_paused)
    last = capture.last_tour
    outcome: dict[str, Any] | None = None
    if last is not None:
        ok, cancelled, frames, unsettled, reason = last
        outcome = {
            "outcome": "cancelled" if cancelled else "finished" if ok else "failed",
            "frames_written": frames,
            "unsettled_frames": unsettled,
            "reason": reason if not ok and not cancelled else None,
        }
    return {
        "mode": workspace.mode.value,
        "garden_plan_tab_showing": ctx.plan_tab_showing(),
        "engine_state": workspace.view3d_state.value,
        "picture_ready": blocker is None,
        "blocker": blocker,
        "blocker_sentence": BLOCKERS[blocker] if blocker is not None else None,
        "walking": bool(workspace.walking),
        "eye_height_cm": float(workspace.eye_height_cm),
        "ground_overlay": analysis.drape_mode.value if analysis is not None else None,
        "sun_path": bool(analysis.sun_path_visible) if analysis is not None else None,
        "sweeping_day": bool(analysis.sweeping) if analysis is not None else None,
        "cutaway": bool(analysis.cutaway) if analysis is not None else None,
        "plan_date": today.isoformat(),
        "start_date": growth.origin.isoformat() if growth is not None and growth.origin else None,
        "years_ahead": _years_ahead(growth.origin if growth is not None else None, today),
        "weather": living.weather_choice,
        "wildlife": bool(living.life_enabled),
        "photo_mode": bool(capture.photo_mode),
        "exposure_ev": float(settings.exposure_ev),
        "vignette": float(settings.vignette),
        "grade": settings.grade,
        "blur": float(settings.blur),
        "recording": bool(capture.recording),
        "recording_to_file": bool(capture.recording_file),
        "frames_done": progress[0] if progress is not None else None,
        "frames_total": progress[1] if progress is not None else None,
        "paused": paused,
        "paused_reason": (None if not paused
                          else "no_frame" if capture.view_showing() else "view_hidden"),
        "last_recording": outcome,
    }


# ---------------------------------------------------------------- the mode


@operation(domain="view3d", effect="view", gate="write_token", undo="not_undoable",
           reason=VIEW_REASON, timeout_s=30.0)
def set_workspace_mode(ctx: OpContext, *, mode: str) -> dict[str, Any]:
    """Plan, 3D or Split, and the Garden Plan tab in front (the View menu's entries)."""
    from open_garden_planner.ui.view3d.workspace import WorkspaceMode

    if not isinstance(mode, str) or mode not in _MODES:
        raise OperationRefused(
            "unknown_mode",
            f"mode must be one of 'plan', '3d' or 'split', not {mode!r}. Nothing was changed.",
        )
    workspace = _workspace(ctx)
    _not_recording(workspace)
    target = WorkspaceMode(mode)
    if workspace.mode is target and ctx.plan_tab_showing():
        raise OperationRefused(
            "unchanged",
            f"The workspace is already in {mode!r} mode with the Garden Plan tab in front. "
            "Nothing was changed.",
        )
    changed_mode = workspace.mode is not target
    if changed_mode:
        workspace.set_mode(target)
    tab_switched = ctx.show_plan_tab()
    return {
        "action": "set_workspace_mode",
        "mode": workspace.mode.value,
        "mode_changed": changed_mode,
        "garden_plan_tab_switched": tab_switched,
        "engine_state": workspace.view3d_state.value,
        "picture_ready": workspace.capture.capture_blocker() is None,
    }


@operation(domain="view3d", effect="view", gate="write_token", undo="not_undoable",
           reason=VIEW_REASON)
def reset_3d_view(ctx: OpContext) -> dict[str, Any]:
    """Frame the whole plan again in the 3D view (leaving walk mode)."""
    workspace = _engine(ctx)
    workspace.reset_view()
    return {"action": "reset_3d_view", "mode": workspace.mode.value,
            "walking": bool(workspace.walking)}


@operation(domain="view3d", effect="view", gate="write_token", undo="not_undoable",
           reason=VIEW_REASON)
def set_3d_camera(
    ctx: OpContext,
    *,
    target_x_cm: float | None = None,
    target_y_cm: float | None = None,
    distance_cm: float | None = None,
    azimuth_deg: float | None = None,
    elevation_deg: float | None = None,
    eye_x_cm: float | None = None,
    eye_y_cm: float | None = None,
    heading_deg: float | None = None,
) -> dict[str, Any]:
    """Move the live 3D camera (orbit target/distance/azimuth/elevation or walk pose, #1173)."""
    from open_garden_planner.core.scene3d.camera import (
        MAX_DISTANCE_CM,
        MAX_PITCH_DEG,
        MIN_DISTANCE_CM,
        MIN_PITCH_DEG,
    )

    orbit_vals = (target_x_cm, target_y_cm, distance_cm, azimuth_deg, elevation_deg)
    walk_vals = (eye_x_cm, eye_y_cm, heading_deg)
    has_orbit = any(v is not None for v in orbit_vals)
    has_walk = any(v is not None for v in walk_vals)
    if not has_orbit and not has_walk:
        raise OperationRefused(
            "nothing_given",
            "Pass at least one camera parameter (orbit: target_x_cm, target_y_cm, "
            "distance_cm, azimuth_deg, elevation_deg; walk: eye_x_cm, eye_y_cm, heading_deg).",
        )
    if has_orbit and has_walk:
        raise OperationRefused(
            "mixed_modes",
            "Pass either orbit parameters or walk parameters in one call, not both.",
        )
    for name, val in (
        ("target_x_cm", target_x_cm),
        ("target_y_cm", target_y_cm),
        ("distance_cm", distance_cm),
        ("azimuth_deg", azimuth_deg),
        ("elevation_deg", elevation_deg),
        ("eye_x_cm", eye_x_cm),
        ("eye_y_cm", eye_y_cm),
        ("heading_deg", heading_deg),
    ):
        if val is not None and not _is_number(val):
            raise OperationRefused("invalid_value", f"{name} must be a finite number.")
    if distance_cm is not None and not (MIN_DISTANCE_CM <= float(distance_cm) <= MAX_DISTANCE_CM):
        raise OperationRefused(
            "invalid_value",
            f"distance_cm must be between {MIN_DISTANCE_CM:g} and {MAX_DISTANCE_CM:g}.",
        )
    if elevation_deg is not None and not (MIN_PITCH_DEG <= float(elevation_deg) <= MAX_PITCH_DEG):
        raise OperationRefused(
            "invalid_value",
            f"elevation_deg must be between {MIN_PITCH_DEG:g} and {MAX_PITCH_DEG:g}.",
        )

    workspace = _engine(ctx)
    _not_recording(workspace)
    if has_walk and not workspace.walking:
        raise OperationRefused(
            "not_walking",
            "Walk camera parameters require walk mode. Call set_3d_walk(on=true) first.",
        )
    if has_orbit and workspace.walking:
        raise OperationRefused(
            "walking",
            "Orbit camera parameters cannot be applied while walking. Call "
            "set_3d_walk(on=false) first, or pass eye_x_cm/eye_y_cm/heading_deg.",
        )

    pose = workspace.set_camera_pose(
        target_x_cm=target_x_cm,
        target_y_cm=target_y_cm,
        distance_cm=distance_cm,
        azimuth_deg=azimuth_deg,
        elevation_deg=elevation_deg,
        eye_x_cm=eye_x_cm,
        eye_y_cm=eye_y_cm,
        heading_deg=heading_deg,
    )
    return {"action": "set_3d_camera", **pose}


@operation(domain="view3d", effect="view", gate="write_token", undo="not_undoable",
           reason=VIEW_REASON)
def set_3d_walk_pitch(ctx: OpContext, *, pitch_deg: float) -> dict[str, Any]:
    """Aim the walker above or below the horizon without changing the orbit pose."""
    from open_garden_planner.core.scene3d.walk import PITCH_LIMIT_DEG

    walk = _engine(ctx).walk
    if walk is None or walk.state is None:
        raise OperationRefused("not_walking", "Call set_3d_walk(on=true) first.")
    if not _is_number(pitch_deg) or abs(pitch_deg) > PITCH_LIMIT_DEG:
        raise OperationRefused(
            "invalid_value", f"Use a finite pitch_deg from {-PITCH_LIMIT_DEG:g} to {PITCH_LIMIT_DEG:g}.",
        )
    delta = pitch_deg - walk.state.pitch_deg
    if abs(delta) < 1e-12:
        raise OperationRefused("unchanged", "The walker already has that pitch.")
    walk.turn(0.0, delta)
    return {"action": "set_3d_walk_pitch", "pitch_deg": walk.state.pitch_deg}


@operation(domain="view3d", effect="view", gate="write_token", undo="not_undoable",
           reason=VIEW_REASON)
def set_3d_walk(
    ctx: OpContext,
    *,
    on: bool,
    eye_height_cm: float | None = None,
    preserve_pending_walk: bool = False,
) -> dict[str, Any]:
    """Walk through the garden at eye height, or stop; or change the eye height.

    ``preserve_pending_walk`` is the GUI's height-only action reach: it keeps a walk
    pending build completion alive (#1061). It is listed in
    ``core.operations.GUI_ONLY_KWARGS`` (#1176 P1-10), so no tool passes it.
    """
    from open_garden_planner.core.scene3d.walk import EYE_HEIGHTS_CM

    if not isinstance(on, bool):
        raise OperationRefused("not_a_flag", "on must be true or false. Nothing was changed.")
    if eye_height_cm is not None and not (
            _is_number(eye_height_cm) and float(eye_height_cm) in EYE_HEIGHTS_CM):
        raise OperationRefused(
            "bad_eye_height",
            "eye_height_cm must be 165 (adult), 150 (smaller adult) or 110 (child), "
            f"not {eye_height_cm!r}. Nothing was changed.",
        )
    workspace = _engine(ctx)
    height = None if eye_height_cm is None else float(eye_height_cm)
    # #1061: explicit on=False cancels a carried walk pending build completion
    # (even if eye_height_cm is also supplied); only the GUI's height-only
    # action passes preserve_pending_walk=True.
    cancelling_pending = (not on) and (not preserve_pending_walk) and workspace.walk_pending
    if (
        (workspace.walking is on)
        and not cancelling_pending
        and (height is None or height == workspace.eye_height_cm)
    ):
        raise OperationRefused(
            "unchanged",
            f"Walk mode is already {'on' if on else 'off'}"
            + ("" if height is None else f" at {height:g} cm")
            + ". Nothing was changed.",
        )
    previous = workspace.eye_height_cm
    if height is not None:
        workspace.set_eye_height(height)
    if on and not workspace.walking:
        if not workspace.set_walking(True):
            if height is not None:
                workspace.set_eye_height(previous)   # a refusal changes nothing
            raise OperationRefused(
                "no_ground",
                "There is no free ground to stand on in this garden, so walk mode cannot "
                "start. Nothing was changed.",
            )
    elif not on and (workspace.walking or cancelling_pending):
        workspace.set_walking(False)
    return {"action": "set_3d_walk", "walking": bool(workspace.walking),
            "eye_height_cm": float(workspace.eye_height_cm)}


# ---------------------------------------------------------------- the analysis


@operation(domain="view3d", effect="view", gate="write_token", undo="not_undoable",
           reason=VIEW_REASON)
def set_3d_analysis(
    ctx: OpContext,
    *,
    ground_overlay: str | None = None,
    sun_path: bool | None = None,
    sweep_day: bool | None = None,
    cutaway: bool | None = None,
) -> dict[str, Any]:
    """The Analyze menu's four switches, as far as they were given."""
    if ground_overlay is None and sun_path is None and sweep_day is None and cutaway is None:
        raise OperationRefused(
            "nothing_given",
            "Give at least one of ground_overlay, sun_path, sweep_day or cutaway. Nothing "
            "was changed.",
        )
    if ground_overlay is not None and ground_overlay not in _OVERLAYS:
        raise OperationRefused(
            "bad_overlay",
            "ground_overlay must be 'none', 'shadows' or 'sun_hours', "
            f"not {ground_overlay!r}. Nothing was changed.",
        )
    for name, value in (("sun_path", sun_path), ("sweep_day", sweep_day), ("cutaway", cutaway)):
        if value is not None and not isinstance(value, bool):
            raise OperationRefused("not_a_flag", f"{name} must be true or false. Nothing was changed.")
    if sweep_day is True and ground_overlay in ("none", "shadows"):
        raise OperationRefused(
            "conflict",
            "A day sweep always lays the hours-of-sun map on the ground, so it cannot be "
            f"combined with ground_overlay={ground_overlay!r}. Ask for one of them, or use "
            "ground_overlay='sun_hours'. Nothing was changed.",
        )
    from open_garden_planner.ui.view3d.analysis_modes import DrapeMode

    workspace = _engine(ctx)
    analysis = workspace.analysis
    differs = (
        (ground_overlay is not None and ground_overlay != analysis.drape_mode.value)
        or (sun_path is not None and sun_path != analysis.sun_path_visible)
        or (sweep_day is not None and sweep_day != analysis.sweeping)
        or (cutaway is not None and cutaway != analysis.cutaway)
    )
    if not differs:
        raise OperationRefused("unchanged", "Every switch is already as asked. Nothing was changed.")
    # the one step that can fail goes first, so a refusal leaves everything as it was
    if sweep_day is True and not analysis.sweeping:
        require_clock_free(workspace.capture)
    if sweep_day is True and not analysis.sweeping and not workspace.set_sweeping(True):
        raise OperationRefused(
            "no_daylight",
            "There is no daylight to sweep on the plan date at the garden's location, or the "
            "garden has no location. Set the location (set_garden_location) or move the plan "
            "date, then try again. Nothing was changed.",
        )
    if sweep_day is False and analysis.sweeping:
        workspace.set_sweeping(False)
    if ground_overlay is not None:
        workspace.set_drape_mode(DrapeMode(ground_overlay))
    if sun_path is not None:
        workspace.set_sun_path_visible(sun_path)
    if cutaway is not None:
        workspace.set_cutaway(cutaway)
    return {
        "action": "set_3d_analysis",
        "ground_overlay": analysis.drape_mode.value,
        "sun_path": bool(analysis.sun_path_visible),
        "sweeping_day": bool(analysis.sweeping),
        "cutaway": bool(analysis.cutaway),
    }


@operation(domain="view3d", effect="view", gate="write_token", undo="not_undoable",
           reason="It moves the app's one plan date (the sun clock), which is not an undo "
                  "step: set_3d_years_ahead(years=0) puts it back.")
def set_3d_years_ahead(ctx: OpContext, *, years: int) -> dict[str, Any]:
    """Look 1, 3 or 10 years ahead (the plan date moves), or back to the start date."""
    from open_garden_planner.core.sim_clock import MAX_PLAN_DATE, MIN_PLAN_DATE
    from open_garden_planner.ui.view3d.analysis_controller import add_years

    if isinstance(years, bool) or not isinstance(years, int) or years not in _YEARS:
        raise OperationRefused(
            "bad_years",
            f"years must be 0 (back to the start date), 1, 3 or 10, not {years!r}. Nothing "
            "was changed.",
        )
    workspace = _engine(ctx)
    require_clock_free(workspace.capture)
    growth = workspace.growth
    today = ctx.sim_clock.plan_date
    if years == 0:
        if growth.origin is None:
            raise OperationRefused(
                "at_start",
                "The plan date is already the start date: there is no jump to go back from. "
                "Nothing was changed.",
            )
        workspace.growth_back()
        clamped = False
    else:
        # the +1/+3/+10 entries' own rule: the date stops at the clock's latest
        # (``add_years(..., highest=MAX_PLAN_DATE)``), and the result says it did
        target = add_years(today, years, lowest=MIN_PLAN_DATE, highest=MAX_PLAN_DATE)
        if target == today:
            raise OperationRefused(
                "unchanged",
                f"The plan date is {today.isoformat()}, in {MAX_PLAN_DATE.year}, the "
                "latest year the clock allows, so it cannot move further ahead. Nothing was "
                "changed.",
            )
        clamped = target.year != today.year + years
        workspace.jump_years(years)
    now = ctx.sim_clock.plan_date
    return {
        "action": "set_3d_years_ahead",
        "plan_date": now.isoformat(),
        "start_date": growth.origin.isoformat() if growth.origin else None,
        "years_ahead": _years_ahead(growth.origin, now),
        "clamped": bool(clamped),
    }


# ---------------------------------------------------------------- weather and photo mode


@operation(domain="view3d", effect="plan_write", gate="write_token", undo="not_undoable",
           reason=WEATHER_REASON)
def set_3d_weather(
    ctx: OpContext, *, weather: str | None = None, wildlife: bool | None = None
) -> dict[str, Any]:
    """Choose the weather (the Weather menu) and whether wildlife and leaves show.

    A concrete weather becomes the plan's own (#944): it is stored in the plan, which
    then counts as changed. Today's Weather is a live forecast choice, not a plan fact,
    and is not stored. The store was a listener of the window's; it is this body's own
    since #826 group B, so a choice that does not come through here is not stored.
    """
    from open_garden_planner.core.scene3d.weather import WEATHER_CHOICES, WEATHERS

    if weather is None and wildlife is None:
        raise OperationRefused(
            "nothing_given", "Give weather, wildlife or both. Nothing was changed.")
    if weather is not None and weather not in WEATHER_CHOICES:
        raise OperationRefused(
            "unknown_weather",
            f"weather must be one of {', '.join(repr(w) for w in WEATHER_CHOICES)}, not "
            f"{weather!r}. Nothing was changed.",
        )
    if wildlife is not None and not isinstance(wildlife, bool):
        raise OperationRefused("not_a_flag", "wildlife must be true or false. Nothing was changed.")
    workspace = _workspace(ctx)
    _not_recording(workspace)
    living = workspace.living
    if ((weather is None or weather == living.weather_choice)
            and (wildlife is None or wildlife == living.life_enabled)):
        raise OperationRefused(
            "unchanged", "The weather and the wildlife are already as asked. Nothing was changed.")
    if weather is not None and weather != living.weather_choice:
        living.set_weather(weather)
        manager = _plan_manager(ctx)
        if manager is not None and weather in WEATHERS:
            manager.set_plan_weather(weather)
    if wildlife is not None and wildlife != living.life_enabled:
        living.set_life_enabled(wildlife)
    return {"action": "set_3d_weather", "weather": living.weather_choice,
            "wildlife": bool(living.life_enabled)}


def _plan_manager(ctx: OpContext) -> Any:
    """The open document's manager, or ``None`` for a workspace built on its own (or a
    stand-in source without a document)."""
    try:
        manager = ctx.project_manager
    except AttributeError:
        return None
    return manager if callable(getattr(manager, "set_plan_weather", None)) else None


def _photo_settings(current: Any, **given: Any) -> Any:
    """``current`` with what was given, checked: the sentences of every refusal."""
    from open_garden_planner.core.scene3d.photo import EXPOSURE_EV_RANGE, GRADES

    low, high = EXPOSURE_EV_RANGE
    for name, value in given.items():
        if value is None or name == "grade":
            continue
        if not _is_number(value):
            raise OperationRefused(f"bad_{name}", f"{name} must be a number. Nothing was changed.")
    exposure = given.get("exposure_ev")
    if exposure is not None and not low <= float(exposure) <= high:
        raise OperationRefused(
            "exposure_out_of_range",
            f"exposure_ev must lie between {low:g} and {high:g} stops, not {exposure!r}. "
            "Nothing was changed.",
        )
    for name in ("vignette", "blur"):
        value = given.get(name)
        if value is not None and not 0.0 <= float(value) <= 1.0:
            raise OperationRefused(
                f"{name}_out_of_range",
                f"{name} must lie between 0 and 1, not {value!r}. Nothing was changed.",
            )
    grade = given.get("grade")
    if grade is not None and grade not in GRADES:
        raise OperationRefused(
            "unknown_grade",
            f"grade must be one of {', '.join(repr(g) for g in GRADES)}, not {grade!r}. "
            "Nothing was changed.",
        )
    from open_garden_planner.core.scene3d.photo import PhotoSettings

    def pick(name: str) -> Any:
        value = given.get(name)
        return getattr(current, name) if value is None else value

    return PhotoSettings(
        exposure_ev=float(pick("exposure_ev")), vignette=float(pick("vignette")),
        grade=str(pick("grade")), blur=float(pick("blur")), focus_scene=current.focus_scene)


@operation(domain="view3d", effect="view", gate="write_token", undo="not_undoable",
           reason=VIEW_REASON)
def set_3d_photo_mode(
    ctx: OpContext,
    *,
    on: bool,
    exposure_ev: float | None = None,
    vignette: float | None = None,
    grade: str | None = None,
    blur: float | None = None,
) -> dict[str, Any]:
    """Photo mode on or off, with the development it keeps (the Capture menu and its row)."""
    if not isinstance(on, bool):
        raise OperationRefused("not_a_flag", "on must be true or false. Nothing was changed.")
    workspace = _engine(ctx)
    capture = workspace.capture
    settings = _photo_settings(capture.settings, exposure_ev=exposure_ev, vignette=vignette,
                               grade=grade, blur=blur)
    if settings != capture.settings:
        capture.set_settings(settings)   # off: kept for the next time; on: developed now
    capture.set_photo_mode(on)
    kept = capture.settings
    return {
        "action": "set_3d_photo_mode",
        "photo_mode": bool(capture.photo_mode),
        "exposure_ev": float(kept.exposure_ev),
        "vignette": float(kept.vignette),
        "grade": kept.grade,
        "blur": float(kept.blur),
        "focus_set": kept.focus_scene is not None,
    }


# ---------------------------------------------------------------- a photo

#: Every code ``save_3d_photo`` can refuse with: the Save Photo button maps each to its
#: own translated text (``WorkspaceCaptureCoordinator.photo_refusal_messages``).
SAVE_PHOTO_CODES = frozenset({"bad_size", "bad_path", "write_failed", *BLOCKERS})
#: Every code ``cancel_3d_recording`` can refuse with (the recording notice's Cancel).
CANCEL_RECORDING_CODES = frozenset({"unavailable", "not_recording", "too_late"})


def _file_path(ctx: OpContext, requested: str | None, *, default_name: str, suffixes: tuple[str, ...],
               folder: bool = False) -> Path:
    """Where a file goes: the export tools' rule (relative to the plan's folder, the folder
    of the file must exist; a suffix outside ``suffixes`` becomes the first)."""
    from open_garden_planner.services.agent.exports import (
        ExportRefused,
        resolve_export_path,
        resolve_plan_relative,
    )
    from open_garden_planner.services.agent.paths import check_agent_path, normalized_name

    if requested is not None and not isinstance(requested, str):
        raise OperationRefused("bad_path", "file_path must be text. Nothing was changed.")
    if requested is not None and not requested.strip():
        raise OperationRefused(
            "bad_path",
            "file_path is empty: give a file name or path, or leave it out for the default "
            "name next to the plan. Nothing was changed.")
    # an absolute path never needs the plan's folder: a widget without a plan can use it
    needs_plan = requested is None or not Path(requested).is_absolute()
    manager = cast("Any", ctx.project_manager if needs_plan else None)
    try:
        if folder:
            if requested is None and AGENT_CALL.get():
                # The default folder is next to the plan: refuse a remote plan before
                # default_save_path probes it (#1175 review).
                check_agent_path(
                    str(resolve_plan_relative(default_name, project_manager=manager))
                )
            path = (Path(default_save_path(default_name, manager.current_file))
                    if requested is None
                    else resolve_plan_relative(requested, project_manager=manager))
            if not path.parent.is_dir():
                raise ExportRefused("bad_path", f"Parent directory does not exist: {path.parent}")
            return path
        # The format is chosen from the name Windows would create: trailing dots and
        # spaces are dropped first, so photo.jpg... is a JPEG, not the PNG fallback
        # (#1175 review).
        suffix = normalized_name(Path(requested)).suffix.lower() if requested else ""
        return resolve_export_path(
            requested, default_filename=default_name,
            suffix=suffix if suffix in suffixes else suffixes[0], project_manager=manager)
    except ExportRefused as refused:
        if refused.code == "network_path":
            raise OperationRefused(refused.code, str(refused)) from None
        raise OperationRefused(
            "bad_path", f"{refused} Choose a folder that exists. Nothing was changed.") from refused


@operation(domain="view3d", effect="file", gate="write_token", undo="not_undoable",
           reason=FILE_REASON, timeout_s=30.0, retry_codes=frozenset({WARMING_UP}))
def save_3d_photo(
    ctx: OpContext, *, file_path: str | None = None, size: str = "4k",
    while_busy: bool = False,
) -> dict[str, Any]:
    """Save a picture of the 3D view, developed as photo mode develops it (Save Photo).

    ``while_busy`` is the Save Photo button's (GUI-only; the agent's tool never passes it):
    the owner's photo renders whenever the view is shown, as it always did, even while the
    pipeline is busy (``warming_up``: the date or season animates, plants are still forged)
    or a tour is only previewed. An agent's photo waits for an idle pipeline, as
    ``render_3d`` does, so its picture is the settled view.

    ``while_busy`` is GUI-only: ``core.operations.GUI_ONLY_KWARGS`` lists it and gate G4 fails
    a tool that passes one.
    """
    from PyQt6.QtGui import QImageReader

    from open_garden_planner.ui.view3d.quick3d.lifecycle import CaptureIncomplete, HostStateError

    if not isinstance(size, str) or size not in PHOTO_SIZES:
        raise OperationRefused(
            "bad_size",
            f"size must be one of {', '.join(repr(s) for s in PHOTO_SIZES)}, not {size!r}. "
            "Nothing was changed.",
        )
    path = _file_path(ctx, file_path, default_name="garden-photo.png", suffixes=_PHOTO_SUFFIXES)
    workspace = _workspace(ctx)
    _not_recording(workspace)
    capture = workspace.capture
    blocker = capture.capture_blocker()
    if while_busy and blocker in (WARMING_UP, "recording"):
        blocker = None   # the owner's button: ``write_photo`` says if no frame can be had
    if blocker is not None:
        raise _blocked(blocker)
    try:
        written = capture.write_photo(path, size)
    except CaptureRefused as refused:
        raise _blocked(refused.code) from refused
    except HostStateError as error:   # resized or hidden a moment ago: "not now"
        _LOG.info("save_3d_photo: no frame right now (%s)", log_text(error))
        raise _blocked(WARMING_UP) from error
    except CaptureIncomplete as error:
        _LOG.error("Photo mode: the picture is incomplete (%s)", log_text(error))
        raise _blocked("device_lost") from error
    if not written:
        raise OperationRefused(
            "write_failed",
            "The picture was rendered but the file could not be written (is the folder "
            "writable and the file not open elsewhere?). Choose another path.",
        )
    fallback = capture.photo_fallback
    dimensions = QImageReader(str(path)).size()
    return {
        "action": "save_3d_photo",
        "file_path": str(path),
        "width_px": int(dimensions.width()),
        "height_px": int(dimensions.height()),
        "size_asked": size,
        "size_saved": fallback[1] if fallback is not None else size,
        "photo_mode": bool(capture.photo_mode),
    }


# ---------------------------------------------------------------- a camera tour


def _require_writable(folder: Path) -> None:
    """Refuse a folder no file can be written to, before anything starts: ONE probe file
    with a random name is created exclusively and removed (``os.access`` says yes to a
    protected folder on Windows).

    Never ``tempfile`` here: on Windows ``tempfile._mkstemp_inner`` takes a
    ``PermissionError`` in a folder that exists and that ``os.access`` calls writable for a
    name clash and tries again, up to ``os.TMP_MAX`` (2**31 - 1) names (CPython #66305), so
    a probe of ``C:/Windows/System32`` spun the main thread for minutes (#835 exe check).
    One attempt, whatever it raises, is the answer."""
    import uuid

    probe = folder / f".ogp-write-probe-{uuid.uuid4().hex}.tmp"
    created = False
    try:
        with open(probe, "xb"):
            created = True
    except FileNotFoundError:
        raise OperationRefused(
            "bad_path",
            "The folder for the recording does not exist (any more). Choose a folder that "
            "exists. Nothing was changed.",
        ) from None
    except OSError as error:
        _LOG.info("record_3d_tour: %s is not writable (%s)", log_text(str(folder)),
                  type(error).__name__)
        raise OperationRefused(
            "not_writable",
            "No file can be written in that folder (it is protected or read-only). Choose "
            "another path, for example one next to the plan. Nothing was changed.",
        ) from None
    finally:
        try:
            if created:   # only the file this probe made, never one it did not
                probe.unlink(missing_ok=True)
        except OSError as error:   # the probe was made and cannot go: say so, never raise
            _LOG.warning("record_3d_tour: the write probe %s stayed (%s)",
                         log_text(str(probe)), type(error).__name__)


def _camera_key(raw: Any, what: str, *, fov_default: float) -> Any:
    """A ``CameraKey`` from ``{eye, target, fov_deg}``, refused with a sentence."""
    from open_garden_planner.core.camera_path import CameraKey
    from open_garden_planner.core.camera_tours import MAX_REACH_CM

    if not isinstance(raw, dict):
        raise OperationRefused("bad_key", f"{what} must be an object with eye and target.")
    points: list[tuple[float, float, float]] = []
    for name in ("eye", "target"):
        point = raw.get(name)
        if (not isinstance(point, (list, tuple)) or len(point) != 3
                or not all(_is_number(v) and abs(float(v)) <= MAX_REACH_CM for v in point)):
            raise OperationRefused(
                "bad_key",
                f"{what}.{name} must be three numbers [east, north, height] in scene "
                f"centimetres, within {MAX_REACH_CM:.0f} cm of the plan's origin.",
            )
        points.append((float(point[0]), float(point[1]), float(point[2])))
    fov = raw.get("fov_deg", fov_default)
    if not _is_number(fov) or not 5.0 <= float(fov) <= 120.0:
        raise OperationRefused("bad_key", f"{what}.fov_deg must lie between 5 and 120.")
    if points[0] == points[1]:
        raise OperationRefused("bad_key", f"{what}: the eye and the target must not be the same point.")
    return CameraKey(points[0], points[1], float(fov))


def _orbit_from(key: Any, turns: float, clockwise: bool) -> Any:
    """A drone orbit that starts at ``key``'s camera and circles its target, a point on
    the ground (the dialog's orbit: ``CameraPose`` is a target, a distance and two angles)."""
    from open_garden_planner.core.camera_path import DroneOrbit, orbit_pitch_range
    from open_garden_planner.core.scene3d.camera import CameraPose

    if abs(key.target[2]) > 1e-6:
        raise OperationRefused(
            "orbit_target_not_on_ground",
            "An orbit circles a point ON THE GROUND: give the target a height of 0 (the "
            "plant or bed to circle sits at its east/north position), and put the camera's "
            "height in the eye. Nothing was changed.",
        )
    forward = [t - e for e, t in zip(key.eye, key.target, strict=True)]
    distance = math.sqrt(sum(f * f for f in forward))
    pitch = math.degrees(math.asin(-forward[2] / distance))
    low, high = orbit_pitch_range(distance)
    if not low <= pitch <= high:
        raise OperationRefused(
            "orbit_pitch",
            f"An orbit looks down at its ground point: from this distance the camera must "
            f"look down between {low:.0f} and {high:.0f} degrees, and yours looks down "
            f"{pitch:.0f}. Raise the eye's height or move it nearer to the target. Nothing "
            "was changed.",
        )
    yaw = math.degrees(math.atan2(forward[0], forward[1]))
    pose = CameraPose((key.target[0], key.target[1]), distance, yaw, pitch)
    return DroneOrbit(pose, fov_deg=key.fov_deg, turns=turns, clockwise=clockwise, ease=True)


def _parse_time_lapse(
    start: str | None, end: str | None
) -> tuple[tuple[date, date] | None, tuple[Any, Any] | None]:
    """Parse ``time_lapse_start`` / ``time_lapse_end`` into a date or time range (#1158)."""
    from datetime import time as dt_time

    if start is None and end is None:
        return None, None
    if start is None or end is None:
        raise OperationRefused(
            "bad_time_lapse",
            "Pass both time_lapse_start and time_lapse_end, or neither. Nothing was changed.",
        )
    if not isinstance(start, str) or not isinstance(end, str):
        raise OperationRefused(
            "bad_time_lapse",
            "time_lapse_start and time_lapse_end must be ISO dates (YYYY-MM-DD) or times (HH:MM).",
        )
    s_text, e_text = start.strip(), end.strip()
    d1: date | None = None
    d2: date | None = None
    try:
        d1, d2 = date.fromisoformat(s_text), date.fromisoformat(e_text)
    except ValueError:
        d1 = d2 = None
    if d1 is not None and d2 is not None:
        if d2 <= d1:
            raise OperationRefused(
                "bad_time_lapse",
                "time_lapse_end must be after time_lapse_start. Nothing was changed.",
            )
        return (d1, d2), None
    try:
        t1, t2 = dt_time.fromisoformat(s_text), dt_time.fromisoformat(e_text)
    except ValueError:
        raise OperationRefused(
            "bad_time_lapse",
            "time_lapse_start and time_lapse_end must both be ISO dates (YYYY-MM-DD) "
            "or both be ISO times (HH:MM). Nothing was changed.",
        ) from None
    if t2 <= t1:
        raise OperationRefused(
            "bad_time_lapse",
            "time_lapse_end must be after time_lapse_start. Nothing was changed.",
        )
    return None, (t1, t2)


def _tour_spec(capture: Any, *, motion: str, keys: list[Any] | None,
               closed: bool, turns: float, clockwise: bool, duration_s: float | None,
               fps: int, time_lapse_start: str | None = None,
               time_lapse_end: str | None = None) -> Any:
    from open_garden_planner.core.camera_path import (
        FRAME_RATES,
        MAX_DURATION_S,
        MIN_DURATION_S,
        CameraPath,
        HeldCamera,
        TourSpec,
    )
    from open_garden_planner.core.camera_tours import (
        ORBIT_TURNS,
        default_duration_s,
    )
    from open_garden_planner.core.scene3d.camera import FOV_DEG

    if motion not in _MOTIONS:
        raise OperationRefused(
            "unknown_motion",
            f"motion must be 'orbit', 'path', 'hold' or 'held', not {motion!r}. Nothing was changed.")
    canonical_motion = "hold" if motion == "held" else motion
    if isinstance(fps, bool) or not isinstance(fps, int) or fps not in FRAME_RATES:
        raise OperationRefused(
            "bad_fps",
            f"fps must be one of {', '.join(str(f) for f in FRAME_RATES)}, not {fps!r}. "
            "Nothing was changed.")
    if not _is_number(turns) or not ORBIT_TURNS[0] <= float(turns) <= ORBIT_TURNS[1]:
        raise OperationRefused(
            "bad_turns",
            f"turns must lie between {ORBIT_TURNS[0]:g} and {ORBIT_TURNS[1]:g}, not {turns!r}. "
            "Nothing was changed.")
    if not isinstance(clockwise, bool) or not isinstance(closed, bool):
        raise OperationRefused("not_a_flag", "clockwise and closed must be true or false.")
    date_range, time_range = _parse_time_lapse(time_lapse_start, time_lapse_end)
    if duration_s is None:
        clock_kind = "season" if date_range is not None else "day" if time_range is not None else "none"
        duration = default_duration_s(canonical_motion, float(turns), clock_kind)
    elif not _is_number(duration_s) or not MIN_DURATION_S <= float(duration_s) <= MAX_DURATION_S:
        raise OperationRefused(
            "bad_duration",
            f"duration_s must lie between {MIN_DURATION_S:g} and {MAX_DURATION_S:g} seconds, "
            f"not {duration_s!r}. Nothing was changed.")
    else:
        duration = float(duration_s)
    raw = list(keys) if keys else []
    if len(raw) > _MAX_KEYS:
        raise OperationRefused("too_many_keys", f"A tour takes at most {_MAX_KEYS} camera keys.")
    built = [_camera_key(item, f"keys[{index}]", fov_default=FOV_DEG)
             for index, item in enumerate(raw)]
    if motion == "path":
        if len(built) < 2:
            raise OperationRefused(
                "needs_keys",
                "motion 'path' needs at least two different camera keys (keys: a list of "
                "{eye, target, fov_deg}). Nothing was changed.")
        try:
            camera: Any = CameraPath(built, closed=closed)
        except ValueError as error:
            raise OperationRefused("bad_key", f"The camera keys cannot be flown: {error}") from error
    else:
        if len(built) > 1:
            raise OperationRefused(
                "too_many_keys",
                f"motion {motion!r} takes ONE camera key (or none, for the owner's own view); "
                f"got {len(built)}. Use motion 'path' to fly through several. Nothing was "
                "changed.")
        if canonical_motion == "hold":
            camera = HeldCamera(built[0] if built else capture.camera_key())
        elif built:
            camera = _orbit_from(built[0], float(turns), clockwise)
        else:
            camera = _orbit_of_the_view(capture, float(turns), clockwise)
    return TourSpec(
        camera, duration, fps, date_range=date_range, time_range=time_range,
        wind=not capture.reduced_motion(),
    )


def _orbit_of_the_view(capture: Any, turns: float, clockwise: bool) -> Any:
    """The orbit the dialog starts with: from the owner's view, tilted as a new orbit is."""
    from open_garden_planner.core.camera_path import DroneOrbit, clamp_orbit_pitch
    from open_garden_planner.core.camera_tours import DEFAULT_ORBIT_PITCH_DEG
    from open_garden_planner.core.scene3d.camera import FOV_DEG, CameraPose

    start = capture.orbit_pose()
    pitch = clamp_orbit_pitch(DEFAULT_ORBIT_PITCH_DEG, start.distance_cm)
    pose = CameraPose(start.target, start.distance_cm, start.yaw_deg, pitch)
    return DroneOrbit(pose, fov_deg=FOV_DEG, turns=turns, clockwise=clockwise, ease=True)


@operation(domain="view3d", effect="file", gate="write_token", undo="not_undoable",
           reason=FILE_REASON, timeout_s=30.0, retry_codes=frozenset({WARMING_UP}))
def record_3d_tour(
    ctx: OpContext,
    *,
    file_path: str | None = None,
    format: str = "mp4",
    motion: str = "orbit",
    keys: list[dict[str, Any]] | None = None,
    duration_s: float | None = None,
    fps: int = 30,
    size: str = "1920x1080",
    turns: float = 1.0,
    clockwise: bool = True,
    closed: bool = False,
    tour_name: str | None = None,
    time_lapse_start: str | None = None,
    time_lapse_end: str | None = None,
    quality: str = "standard",
    tour_spec: Any = None,
    on_started: Any = None,
) -> dict[str, Any]:
    """Start recording a camera tour to a video or a PNG sequence; returns at once."""
    from open_garden_planner.core.camera_path import frame_count
    from open_garden_planner.core.camera_tours import TOUR_SIZES
    from open_garden_planner.ui.view3d.video_writer import (
        VIDEO_QUALITIES,
        FrameSink,
        Mp4Writer,
        PngSequenceWriter,
        VideoError,
    )

    if format not in _FORMATS:
        raise OperationRefused(
            "unknown_format", f"format must be 'mp4' or 'png', not {format!r}. Nothing was changed.")
    if not isinstance(quality, str) or quality not in VIDEO_QUALITIES:
        raise OperationRefused(
            "bad_quality",
            f"quality must be one of {', '.join(repr(q) for q in VIDEO_QUALITIES)}, not {quality!r}. "
            "Nothing was changed.",
        )
    shown = {f"{w}x{h}": (w, h) for w, h in TOUR_SIZES}
    if not isinstance(size, str) or size not in shown:
        raise OperationRefused(
            "bad_size",
            f"size must be one of {', '.join(repr(s) for s in shown)}, not {size!r}. Nothing "
            "was changed.")
    if tour_name is not None and keys is not None:
        raise OperationRefused(
            "mutually_exclusive",
            "Pass either tour_name (a saved camera tour) or explicit keys, not both. "
            "Nothing was changed.",
        )
    if tour_name is not None and (time_lapse_start is not None or time_lapse_end is not None):
        raise OperationRefused(
            "mutually_exclusive",
            "Pass either tour_name (which carries its own time-lapse range) or "
            "time_lapse_start/time_lapse_end, not both. Nothing was changed.",
        )
    workspace = _workspace(ctx)
    controls = ctx.view_controls
    if controls is not None and controls.preview_active:
        raise OperationRefused(
            "fullscreen_preview",
            "The fullscreen preview is on: it hides the 3D view's strip, where the user sees "
            "a recording and can cancel it. Leave it first with "
            "set_view_state(fullscreen_preview=false), then call this again. Nothing was "
            "changed.")
    if workspace.capture.recording:
        raise OperationRefused(
            "recording",
            "A camera tour is already being recorded or previewed. Wait until get_3d_state "
            "reports recording false, or stop it with cancel_3d_recording. Nothing was changed.")
    capture = workspace.capture
    if tour_spec is not None:
        spec = tour_spec
        effective_motion = motion
        pixels = shown[size]
        effective_size = size
    elif tour_name is not None:
        saved = _tour_named(ctx, tour_name)
        spec = saved.spec(wind=not capture.reduced_motion())
        effective_motion = saved.motion
        pixels = saved.size
        effective_size = f"{pixels[0]}x{pixels[1]}"
    else:
        spec = _tour_spec(capture, motion=motion, keys=keys, closed=closed, turns=turns,
                          clockwise=clockwise, duration_s=duration_s, fps=fps,
                          time_lapse_start=time_lapse_start, time_lapse_end=time_lapse_end)
        effective_motion = motion
        pixels = shown[size]
        effective_size = size
    if tour_spec is not None and file_path is not None:
        target = Path(file_path)
    else:
        target = _file_path(
            ctx, file_path, default_name="garden-tour.mp4" if format == "mp4" else "garden-tour",
            suffixes=(".mp4",), folder=format == "png")
    blocker = capture.capture_blocker()
    if blocker is not None:
        raise _blocked(blocker)   # first: a warming-up retry writes no probe file
    writer: FrameSink
    # just before the writer is built. ``start_tour`` below can still refuse (memory, a
    # blocker that came meanwhile, an encoder that cannot start); the probe's own file is
    # removed at once, so a refusal there leaves nothing of the probe behind
    _require_writable(target if format == "png" and target.is_dir() else target.parent)
    if format == "mp4":
        writer = Mp4Writer(target, pixels, spec.fps, capture, quality=quality)
    else:
        writer = PngSequenceWriter(target, capture)
    try:
        recorder = capture.start_tour(spec, pixels, writer)
    except CaptureRefused as refused:
        cast("Any", writer).deleteLater()
        raise _blocked(refused.code) from refused
    except VideoError as error:
        cast("Any", writer).deleteLater()
        _LOG.warning("record_3d_tour: %s", log_text(error))
        raise OperationRefused(
            "video_failed",
            "The recording could not start: this computer has no MP4 encoder, or the file or "
            "folder cannot be written (a folder that already holds another tour's frames "
            "is refused). Try format 'png' or another path. Nothing was changed.") from error
    if on_started is not None:
        on_started(recorder, writer)
    # the writer lives until the run ends; the capture coordinator holds the recorder
    recorder.finished.connect(lambda _result, w=cast("Any", writer): w.deleteLater())
    return {
        "action": "record_3d_tour",
        "started": True,
        "format": format,
        "file_path": str(target),
        "motion": effective_motion,
        "frames": int(frame_count(spec)),
        "duration_s": float(spec.duration_s),
        "fps": int(spec.fps),
        "size": effective_size,
    }


@operation(domain="view3d", effect="view", gate="write_token", undo="not_undoable",
           reason="It stops a running recording: an MP4 is removed, the PNG frames "
                  "written so far stay on disk.")
def cancel_3d_recording(ctx: OpContext) -> dict[str, Any]:
    """Cancel the camera tour that is being recorded."""
    workspace = _workspace(ctx)
    capture = workspace.capture
    if not capture.recording:
        raise OperationRefused(
            "not_recording", "No camera tour is being recorded. Nothing was changed.")
    if not capture.cancel_recording():
        raise OperationRefused(
            "too_late",
            "The last frame is already out and the file is being closed, so the recording "
            "cannot be cancelled any more; get_3d_state reports how it ended.")
    return {"action": "cancel_3d_recording", "cancelling": True}


# ── tours kept in the plan (#737; #826 group A) ───────────────────────────────────────

#: The refusal codes of the three tour writes. The Camera Tour dialog maps each to its own
#: text (``TourDialog.tour_refusal_messages``, pinned by ``test_gui_refusal_messages``).
TOUR_CODES = frozenset({
    "invalid_tour", "name_taken", "too_many_tours", "unchanged", "unknown_tour", "invalid_name",
})


def _plan_tours(ctx: OpContext) -> tuple[Any, ...]:
    return tuple(ctx.project_manager.camera_tours)


def _tour_named(ctx: OpContext, name: Any) -> Any:
    from open_garden_planner.core.camera_tours import find_tour

    found = find_tour(_plan_tours(ctx), name) if isinstance(name, str) else None
    if found is None:
        raise OperationRefused(
            "unknown_tour",
            f"The plan has no camera tour named {name!r}; list_camera_tours lists them "
            "(names ignore case). Nothing was changed.")
    return found


@operation(domain="view3d", effect="read", gate="open")
def list_camera_tours(ctx: OpContext) -> dict[str, Any]:
    """The camera tours saved in the plan, in the plan file's own shape (#737)."""
    from open_garden_planner.core.camera_tours import MAX_TOURS

    return {"tours": [tour.to_dict() for tour in _plan_tours(ctx)], "max_tours": MAX_TOURS}


@operation(domain="view3d", effect="plan_write", gate="write_token")
def save_camera_tour(
    ctx: OpContext,
    *,
    name: str,
    motion: str,
    keys: list[dict[str, Any]] | None = None,
    held: dict[str, Any] | None = None,
    orbit: dict[str, Any] | None = None,
    closed: bool = False,
    date_range: list[str] | None = None,
    time_range: list[str] | None = None,
    duration_s: float = 12.0,
    fps: int = 30,
    size: list[int] | None = None,
    replace: bool = False,
) -> dict[str, Any]:
    """Keep a camera tour in the plan: ONE ``SaveCameraTourCommand`` (#737, #826).

    The parameters are the plan file's own fields (``SavedTour.to_dict``), so the Camera
    Tour dialog saves its draft with ``**tour.to_dict()`` and an agent writes what
    ``list_camera_tours`` reads. The request is checked strictly
    (``camera_tours.tour_from_request``): a setting outside its range is refused, never put
    back into it. A tour of a name the plan has (whatever its case) is replaced in place
    only with ``replace`` (the dialog asks the user first); a new one is added at the end.
    Nothing of the 3D view is needed: a tour is plan data.
    """
    from open_garden_planner.core.camera_tours import (
        DEFAULT_SIZE,
        MAX_TOURS,
        find_tour,
        tour_from_request,
    )
    from open_garden_planner.core.commands import SaveCameraTourCommand

    if not isinstance(replace, bool):
        raise OperationRefused("invalid_tour", "replace must be true or false.")
    raw: dict[str, Any] = {
        "name": name, "motion": motion, "keys": keys, "held": held, "orbit": orbit,
        "closed": closed, "date_range": date_range, "time_range": time_range,
        "duration_s": duration_s, "fps": fps,
        "size": list(DEFAULT_SIZE) if size is None else size,
    }
    try:
        tour = tour_from_request(raw)
    except ValueError as error:
        raise OperationRefused(
            "invalid_tour", f"{error}. Nothing was changed.") from None
    tours = _plan_tours(ctx)
    existing = find_tour(tours, tour.name)
    if existing is None and len(tours) >= MAX_TOURS:
        raise OperationRefused(
            "too_many_tours",
            f"A plan keeps at most {MAX_TOURS} camera tours; delete one first with "
            "delete_camera_tour. Nothing was changed.")
    if existing is not None and existing == tour:
        raise OperationRefused(
            "unchanged", f"The plan already keeps exactly this tour as {tour.name!r}; "
            "nothing to change.")
    if existing is not None and not replace:
        raise OperationRefused(
            "name_taken",
            f"The plan already has a camera tour named {existing.name!r}. Pass replace=true "
            "to replace it, or choose another name. Nothing was changed.")
    command = SaveCameraTourCommand(ctx.project_manager, tour)
    ctx.command_manager.execute(command)
    return {
        "action": "save_camera_tour",
        "undo_description": command.english_description,
        "name": tour.name,
        "replaced": existing is not None,
        "tour": tour.to_dict(),
    }


@operation(domain="view3d", effect="plan_write", gate="write_token")
def rename_camera_tour(ctx: OpContext, *, name: str, new_name: str) -> dict[str, Any]:
    """Rename a saved camera tour: ONE ``RenameCameraTourCommand`` (#737, #826).

    A change of case alone is a rename; a name another tour has (whatever its case) is
    refused, as the dialog refuses it."""
    from open_garden_planner.core.camera_tours import (
        MAX_NAME_LENGTH,
        clean_tour_name,
        find_tour,
    )
    from open_garden_planner.core.commands import RenameCameraTourCommand

    tour = _tour_named(ctx, name)
    cleaned = clean_tour_name(new_name)
    if not cleaned:
        raise OperationRefused(
            "invalid_name",
            f"new_name must be a non-empty text of at most {MAX_NAME_LENGTH} characters. "
            "Nothing was changed.")
    if cleaned == tour.name:
        raise OperationRefused(
            "unchanged", f"The tour is already named {tour.name!r}; nothing to change.")
    other = find_tour(_plan_tours(ctx), cleaned)
    if other is not None and other is not tour:
        raise OperationRefused(
            "name_taken",
            f"The plan already has a camera tour named {other.name!r}; choose another "
            "name. Nothing was changed.")
    command = RenameCameraTourCommand(ctx.project_manager, tour.name, cleaned)
    ctx.command_manager.execute(command)
    return {
        "action": "rename_camera_tour",
        "undo_description": command.english_description,
        "name": cleaned,
        "previous_name": tour.name,
    }


@operation(domain="view3d", effect="plan_write", gate="write_token")
def delete_camera_tour(ctx: OpContext, *, name: str) -> dict[str, Any]:
    """Remove a saved camera tour from the plan: ONE ``DeleteCameraTourCommand``."""
    from open_garden_planner.core.commands import DeleteCameraTourCommand

    tour = _tour_named(ctx, name)
    command = DeleteCameraTourCommand(ctx.project_manager, tour.name)
    ctx.command_manager.execute(command)
    return {
        "action": "delete_camera_tour",
        "undo_description": command.english_description,
        "name": tour.name,
    }
