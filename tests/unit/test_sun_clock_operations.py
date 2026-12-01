"""``get_sun_clock`` / ``set_sun_clock`` (#824): the shared simulated date and time.

The clock is the app's ONE ``SimClock`` (ADR-053/062): the operation writes date and time as
one naive wall reading in the plan's zone (``location["timezone"]``), so the plan date is the
one asked for; it drives the toolbar's animation and the shared Hours of Sun map; and it
refuses while a 3D camera tour holds the clock. Nothing is an undo step.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.core.playback import SPEEDS
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.sun_clock import get_sun_clock, set_sun_clock

BERLIN = {"latitude": 52.52, "longitude": 13.405, "timezone": "Europe/Berlin"}
AUCKLAND = {"latitude": -36.85, "longitude": 174.76, "timezone": "Pacific/Auckland"}


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> GardenPlannerApp:
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win.show()
    return win


@pytest.fixture
def ctx(window: GardenPlannerApp) -> OpContext:
    return window._agent_host.op_context


def _locate(window: GardenPlannerApp, location: dict[str, Any] | None) -> None:
    window._project_manager.set_location(location)
    window._project_manager.mark_clean()


def test_the_specs() -> None:
    read, write = OPERATIONS["get_sun_clock"], OPERATIONS["set_sun_clock"]
    assert (read.domain, read.effect, read.gate, read.undo) == (
        "sun_clock", "read", "open", "not_undoable")
    assert (write.domain, write.effect, write.gate, write.undo) == (
        "sun_clock", "view", "write_token", "not_undoable")


def test_get_reads_the_clock_the_toolbar_shows(window: GardenPlannerApp, ctx: OpContext) -> None:
    state = get_sun_clock(ctx)
    wall = window._sim_clock.wall
    assert state["date"] == wall.date().isoformat() and state["time"] == wall.strftime("%H:%M")
    assert state["animation"] == {"running": False, "mode": "day", "speed": "normal"}
    assert state["hours_of_sun_map"] is False and state["tour_recording"] is False
    assert state["location_set"] is False and state["time_zone"] is None


def test_set_writes_the_one_clock_once_and_the_toolbar_follows(
    window: GardenPlannerApp, ctx: OpContext
) -> None:
    heard: list[Any] = []
    window._sim_clock.instant_changed.connect(heard.append)
    depth, dirty = ctx.command_manager.undo_depth, window._project_manager.is_dirty
    result = set_sun_clock(ctx, date="2026-06-21", time="12:00")
    assert (result["date"], result["time"]) == ("2026-06-21", "12:00")
    assert window._sim_clock.wall == datetime(2026, 6, 21, 12, 0)
    assert len(heard) == 1, "date and time are ONE write"
    assert window._sun_toolbar.current_wall_datetime() == datetime(2026, 6, 21, 12, 0)
    assert (ctx.command_manager.undo_depth, window._project_manager.is_dirty) == (depth, dirty)
    assert get_sun_clock(ctx)["date"] == "2026-06-21"


def test_one_of_date_and_time_keeps_the_other(ctx: OpContext) -> None:
    set_sun_clock(ctx, date="2026-06-21", time="08:30")
    assert set_sun_clock(ctx, time="17:45")["date"] == "2026-06-21"
    result = set_sun_clock(ctx, date="2027-01-02")
    assert (result["date"], result["time"]) == ("2027-01-02", "17:45")


@pytest.mark.parametrize(
    ("location", "date", "time"),
    [
        (AUCKLAND, "2026-06-21", "00:30"),  # a zone far ahead of UTC: the date stays the asked one
        (BERLIN, "2026-03-29", "02:30"),    # a time the spring-forward gap skips
        (BERLIN, "2026-10-25", "02:30"),    # a time that happens twice
        (BERLIN, "2026-06-21", "23:59"),
    ],
)
def test_the_plan_date_is_the_date_asked_for_in_the_plans_zone(
    window: GardenPlannerApp, ctx: OpContext, location: dict[str, Any], date: str, time: str
) -> None:
    _locate(window, location)
    result = set_sun_clock(ctx, date=date, time=time)
    assert result["date"] == date
    assert window._sim_clock.plan_date.isoformat() == date
    assert result["time_zone"] == location["timezone"]
    assert get_sun_clock(ctx)["date"] == date


# -- the animation and the map -----------------------------------------------------------


def test_animation_starts_stops_and_takes_a_mode_and_a_speed(
    window: GardenPlannerApp, ctx: OpContext
) -> None:
    toolbar = window._sun_toolbar
    result = set_sun_clock(ctx, animation_mode="year", animation_speed="fast", animate=True)
    assert result["animation"] == {"running": True, "mode": "year", "speed": "fast"}
    assert toolbar.animation_active and toolbar.playback_speed == "fast"
    assert window.canvas_scene.is_animating_timeline is True
    assert set_sun_clock(ctx, animate=False)["animation"]["running"] is False
    assert not toolbar.animation_active and window.canvas_scene.is_animating_timeline is False
    for speed in SPEEDS:
        assert set_sun_clock(ctx, animation_speed=speed)["animation"]["speed"] == speed
    assert set_sun_clock(ctx, animation_mode="day")["animation"]["mode"] == "day"


def test_the_hours_of_sun_map_needs_a_location(window: GardenPlannerApp, ctx: OpContext) -> None:
    depth = ctx.command_manager.undo_depth
    with pytest.raises(OperationRefused) as caught:
        set_sun_clock(ctx, hours_of_sun_map=True)
    assert caught.value.code == "no_location" and "set_garden_location" in str(caught.value)
    assert not window._live_sun_map.enabled
    assert ctx.command_manager.undo_depth == depth
    # switching it off needs no location
    assert set_sun_clock(ctx, hours_of_sun_map=False)["hours_of_sun_map"] is False


def test_the_map_switches_on_and_off_with_a_location(
    window: GardenPlannerApp, ctx: OpContext
) -> None:
    _locate(window, BERLIN)
    on = set_sun_clock(ctx, hours_of_sun_map=True)
    assert on["hours_of_sun_map"] is True and window._live_sun_map.enabled
    assert window._sun_toolbar._heatmap_button.isChecked()  # the button follows
    off = set_sun_clock(ctx, hours_of_sun_map=False)
    assert off["hours_of_sun_map"] is False and not window._sun_toolbar._heatmap_button.isChecked()


# -- refusals ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "code"),
    [
        ({}, "nothing_to_change"),
        ({"date": "21.06.2026"}, "invalid_date"),
        ({"date": "2026-02-30"}, "invalid_date"),
        ({"date": "20270601"}, "invalid_date"),   # the basic ISO form fromisoformat reads
        ({"date": "2027-6-1"}, "invalid_date"),
        ({"date": 20260621}, "invalid_date"),
        ({"date": "1970-12-31"}, "date_out_of_range"),
        ({"date": "3000-01-01"}, "date_out_of_range"),
        ({"time": "25:00"}, "invalid_time"),
        ({"time": "9:5"}, "invalid_time"),
        ({"time": "12:60"}, "invalid_time"),
        ({"time": 1200}, "invalid_time"),
        ({"animation_mode": "week"}, "unknown_mode"),
        ({"animation_speed": "warp"}, "unknown_speed"),
        ({"animate": "yes"}, "wrong_type"),
        # a bad value anywhere refuses the whole call: nothing is applied
        ({"date": "2026-06-21", "time": "noon"}, "invalid_time"),
        ({"date": "2026-06-21", "animation_speed": "warp"}, "unknown_speed"),
    ],
)
def test_a_refusal_changes_nothing(
    window: GardenPlannerApp, ctx: OpContext, args: dict[str, Any], code: str
) -> None:
    before = (get_sun_clock(ctx), ctx.command_manager.undo_depth)
    with pytest.raises(OperationRefused) as caught:
        set_sun_clock(ctx, **args)
    assert caught.value.code == code
    assert (get_sun_clock(ctx), ctx.command_manager.undo_depth) == before


def test_a_recording_tour_holds_the_clock(window: GardenPlannerApp, ctx: OpContext,
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    capture = window._workspace.capture
    before = get_sun_clock(ctx)
    monkeypatch.setattr(type(capture), "recording", property(lambda _self: True))
    monkeypatch.setattr(type(capture), "recording_file", property(lambda _self: True))
    assert get_sun_clock(ctx)["tour_recording"] is True
    with pytest.raises(OperationRefused) as caught:
        set_sun_clock(ctx, date="2026-06-21")
    assert caught.value.code == "tour_recording" and "camera tour" in str(caught.value)
    monkeypatch.undo()
    assert get_sun_clock(ctx)["date"] == before["date"]


def test_a_tour_that_still_holds_the_owners_reading_refuses_too(
    window: GardenPlannerApp, ctx: OpContext
) -> None:
    capture = window._workspace.capture
    capture._clock_hold = datetime(2026, 5, 1, 9, 0)
    try:
        owners = get_sun_clock(ctx)  # the owner's moment, not the tour's current frame
        assert (owners["date"], owners["time"]) == ("2026-05-01", "09:00")
        with pytest.raises(OperationRefused) as caught:
            set_sun_clock(ctx, time="10:00")
        assert caught.value.code == "tour_recording"
    finally:
        capture._clock_hold = None


def test_a_preview_of_a_plain_flight_leaves_the_clock_free(
    window: GardenPlannerApp, ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One rule (``view3d.tour_holds_clock``): a preview that never holds the clock (a
    flight with no date or time range) refuses no clock write, and reports no tour."""
    capture = window._workspace.capture
    monkeypatch.setattr(type(capture), "recording", property(lambda _self: True))
    assert capture.recording_file is False and capture.held_reading() is None
    assert get_sun_clock(ctx)["tour_recording"] is False
    assert set_sun_clock(ctx, date="2026-06-21")["date"] == "2026-06-21"
