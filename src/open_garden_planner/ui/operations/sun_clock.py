"""Sun-clock operations (#824, ADR-084 addendum): the shared simulated date and time.

The app has ONE clock (``core/sim_clock.SimClock``, ADR-053/062) for the plan date and the
time of day; the sun toolbar is only its face. ``set_sun_clock`` writes that clock, drives
the toolbar's animation and switches the shared Hours of Sun map; ``get_sun_clock`` reads
them. The date and the time are written as ONE naive wall reading in the clock's zone (the
plan's ``location["timezone"]``), so the plan date is the one asked for. Nothing here polls
or mirrors the clock: each call reads the live objects.

While a 3D camera tour records a file, or any tour holds the owner's reading to put it
back when it ends, a write would be overwritten, so it is refused: the one rule of the 3D
operations (``view3d.tour_holds_clock``), which ``get_sun_clock`` reports as
``tour_recording``. A preview of a plain flight never touches the clock and refuses nothing.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time
from typing import TYPE_CHECKING, Any

from open_garden_planner.core.operations import OperationRefused, operation
from open_garden_planner.core.playback import SPEEDS, PlaybackMode
from open_garden_planner.core.sim_clock import MAX_PLAN_DATE, MIN_PLAN_DATE
from open_garden_planner.ui.operations.view3d import require_clock_free, tour_holds_clock

if TYPE_CHECKING:
    from open_garden_planner.ui.operations.context import OpContext

CLOCK_REASON = (
    "It changes the shared simulated date and time (view state), not the plan; write the "
    "previous date and time to restore it."
)
_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
#: The ISO calendar date the description promises, nothing looser (Python's
#: ``date.fromisoformat`` also reads the basic form "20270601").
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _capture(ctx: OpContext) -> Any:
    return getattr(ctx.workspace, "capture", None)


def _touring(ctx: OpContext) -> bool:
    """The 3D operations' one rule (``view3d.tour_holds_clock``)."""
    return tour_holds_clock(_capture(ctx))


def _location(ctx: OpContext) -> dict[str, Any]:
    return ctx.project_manager.location or {}


def _clock_payload(ctx: OpContext) -> dict[str, Any]:
    from open_garden_planner.core.plan_time import plan_timezone_name

    clock = ctx.sim_clock
    toolbar, live_map = ctx.sun_toolbar, ctx.live_sun_map
    capture = _capture(ctx)
    held = capture.held_reading() if capture is not None else None
    wall = held if held is not None else clock.wall  # a tour moves the clock, not the owner's moment
    return {
        "date": ctx.plan_date().isoformat(),
        "time": wall.strftime("%H:%M"),
        "time_zone": plan_timezone_name(_location(ctx)),
        "animation": {
            "running": bool(toolbar.animation_active) if toolbar is not None else False,
            "mode": toolbar.playback_mode.value if toolbar is not None else PlaybackMode.DAY.value,
            "speed": toolbar.playback_speed if toolbar is not None else "normal",
        },
        "hours_of_sun_map": bool(live_map.enabled) if live_map is not None else False,
        "location_set": _has_place(ctx),
        "tour_recording": _touring(ctx),
    }


def _has_place(ctx: OpContext) -> bool:
    from open_garden_planner.core.solar import plan_place

    return plan_place(_location(ctx)) is not None


@operation(domain="sun_clock", effect="read", gate="open")
def get_sun_clock(ctx: OpContext) -> dict[str, Any]:
    """The simulated date and time, the animation and whether the Hours of Sun map is on."""
    return _clock_payload(ctx)


@operation(domain="sun_clock", effect="view", gate="write_token",
           undo="not_undoable", reason=CLOCK_REASON)
def set_sun_clock(
    ctx: OpContext,
    *,
    date: str | None = None,
    time: str | None = None,
    animate: bool | None = None,
    animation_mode: str | None = None,
    animation_speed: str | None = None,
    hours_of_sun_map: bool | None = None,
) -> dict[str, Any]:
    """Write the shared sun clock and drive the animation and the Hours of Sun map."""
    given = (date, time, animate, animation_mode, animation_speed, hours_of_sun_map)
    if all(value is None for value in given):
        raise OperationRefused(
            "nothing_to_change",
            "Pass at least one of date, time, animate, animation_mode, animation_speed or "
            "hours_of_sun_map; there is nothing to change otherwise.",
        )
    toolbar, live_map = ctx.sun_toolbar, ctx.live_sun_map
    if toolbar is None or live_map is None:
        raise OperationRefused("no_window", "The app's sun controls are not available.")
    require_clock_free(_capture(ctx))
    day = _parse_date(date) if date is not None else None
    moment = _parse_time(time) if time is not None else None
    mode = _parse_mode(animation_mode) if animation_mode is not None else None
    if animation_speed is not None and animation_speed not in SPEEDS:
        raise OperationRefused(
            "unknown_speed", f"animation_speed must be one of {list(SPEEDS)}; got {animation_speed!r}."
        )
    for name, flag in (("animate", animate), ("hours_of_sun_map", hours_of_sun_map)):
        if flag is not None and not isinstance(flag, bool):
            raise OperationRefused("wrong_type", f"{name} must be true or false.")
    if hours_of_sun_map is True and not _has_place(ctx):
        raise OperationRefused(
            "no_location",
            "The Hours of Sun map needs a garden location; set one first with "
            "set_garden_location.",
        )
    if mode is not None:
        toolbar.set_playback_mode(mode)
    if animation_speed is not None:
        toolbar.set_playback_speed(animation_speed)
    if day is not None or moment is not None:
        clock = ctx.sim_clock
        wall = clock.wall
        ctx.sim_clock.set_datetime(datetime.combine(day or wall.date(), moment or wall.time()))
        if day is not None:
            # a date of the agent's own: the 3D view's years-ahead jump has nothing to go
            # back to any more (set_3d_years_ahead(years=0) would undo this write)
            growth = getattr(ctx.workspace, "growth", None)
            if growth is not None:
                growth.forget()
    if animate is not None:
        toolbar.set_animation_active(animate)
    if hours_of_sun_map is not None:
        live_map.set_enabled(hours_of_sun_map)
    result = _clock_payload(ctx)
    result["action"] = "set_sun_clock"
    return result


def _parse_date(text: Any) -> date:
    if not isinstance(text, str):
        raise OperationRefused("invalid_date", "date must be an ISO date such as '2026-06-21'.")
    try:
        if not _DATE.match(text.strip()):
            raise ValueError(text)
        day = date.fromisoformat(text.strip())
    except ValueError:
        raise OperationRefused(
            "invalid_date", f"Not a date: {text!r}. Use the ISO form YYYY-MM-DD, such as '2026-06-21'."
        ) from None
    if not MIN_PLAN_DATE <= day <= MAX_PLAN_DATE:
        raise OperationRefused(
            "date_out_of_range",
            f"The date must lie between {MIN_PLAN_DATE.isoformat()} and "
            f"{MAX_PLAN_DATE.isoformat()}; got {day.isoformat()}.",
        )
    return day


def _parse_time(text: Any) -> time:
    match = _TIME.match(text.strip()) if isinstance(text, str) else None
    if match is None:
        raise OperationRefused(
            "invalid_time", f"Not a time: {text!r}. Use 24-hour HH:MM, such as '12:00'."
        )
    return time(int(match.group(1)), int(match.group(2)))


def _parse_mode(text: Any) -> PlaybackMode:
    try:
        return PlaybackMode(str(text).strip().lower())
    except ValueError:
        raise OperationRefused(
            "unknown_mode", "animation_mode must be 'day' (the sun across the day) or "
            "'year' (the plan date through its year)."
        ) from None
