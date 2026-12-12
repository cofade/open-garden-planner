"""A date tour's flight ends on the restored-date snapshot, never on an older read.

#1226: the round-13 review of PR #1224 found that the suite's cancellation test only
changes the time of day, so a regression in the serial check inside
``WorkspaceCaptureCoordinator._end_flight_after_restore`` would not fail it. The cases
below drive the coordinator with a fake controller whose reads complete out of order.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QWidget

from open_garden_planner.ui.view3d.sync_controller import SceneDiff, TickReport
from open_garden_planner.ui.view3d.workspace_capture import WorkspaceCaptureCoordinator

OWNER_DATE = date(2026, 6, 21)
TOUR_DATE = date(2026, 3, 1)


class FakeClock:
    """The shared clock's one reading the flight end consults."""

    def __init__(self, plan_date: date) -> None:
        self.plan_date = plan_date


class FakeController(QObject):
    """The controller's read bookkeeping and its two report signals."""

    applied = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self.last_snapshot_tick: TickReport | None = None
        self.snapshot_serial = 0


def _tick(pass_date: date, serial: int) -> TickReport:
    return TickReport(SceneDiff(), True, 1, 1.0, 1.0, pass_date=pass_date, serial=serial)


def _coordinator(qtbot: Any) -> tuple[WorkspaceCaptureCoordinator, FakeController, FakeClock,
                                      list[Any]]:
    """A real coordinator whose controller, clock and flight are fakes.

    The constructor's other callables are never reached by the flight-end path; they
    exist so the object is the production one and not a copy of its method.
    """
    controller, clock = FakeController(), FakeClock(OWNER_DATE)
    flights: list[Any] = []
    parent = QWidget()
    qtbot.addWidget(parent)
    capture = WorkspaceCaptureCoordinator(
        get_host=lambda: None,
        get_controller=lambda: controller,
        get_look=lambda: None,
        get_clock=lambda: clock,
        get_camera=lambda: None,
        get_camera_now=lambda: (None, None, 0.0),
        forge_pending=lambda: 0,
        is_pane_showing=lambda: False,
        view_state=lambda: "",
        ground_point=lambda _x, _y: None,
        default_path=lambda name: name,
        fly_path=flights.append,
        is_walking=lambda: False,
        parent=parent,
    )
    return capture, controller, clock, flights


def test_the_flight_waits_for_the_restored_date_read_not_an_older_tour_read(
        qtbot: Any) -> None:
    """#1226: the tour-date ticket may apply before the restored-date one.

    A pre-tour snapshot already has the owner's date but an older serial; the pending
    tour-date read is newer and has not applied yet, so ending the flight there would
    let the grown record stand in for the restored one.
    """
    capture, controller, _clock, flights = _coordinator(qtbot)
    # The owner's pre-tour pass is installed (serial 1); the tour-date read (serial 2)
    # and the restored-date read (serial 3) are both started before the cancellation.
    controller.last_snapshot_tick = _tick(OWNER_DATE, 1)
    controller.snapshot_serial = 3

    capture._end_flight_after_restore()
    qtbot.wait(20)  # the immediate check (QTimer.singleShot(0)) has run
    assert flights == [], "the older pre-tour snapshot ended the flight"

    # The tour-date pass completes first, out of order. It must not end the flight.
    controller.applied.emit(_tick(TOUR_DATE, 2))
    qtbot.wait(20)
    assert flights == [], "the tour's grown date ended the flight"

    # A camera-only pass in between writes no date and must not end it either.
    controller.applied.emit(TickReport(SceneDiff(), False, 1, 0.0, 0.0))
    qtbot.wait(20)
    assert flights == []

    # The restored-date pass applies: now the flight ends, exactly once.
    controller.last_snapshot_tick = _tick(OWNER_DATE, 3)
    controller.applied.emit(_tick(OWNER_DATE, 3))
    qtbot.waitUntil(lambda: flights == [None], timeout=1000)
    assert capture._flight_end_token is None


def test_the_flight_ends_at_once_when_the_owner_date_is_already_current(
        qtbot: Any) -> None:
    """The control: no newer read pending, so the guard must not delay the end."""
    capture, controller, _clock, flights = _coordinator(qtbot)
    controller.last_snapshot_tick = _tick(OWNER_DATE, 4)
    controller.snapshot_serial = 4

    capture._end_flight_after_restore()
    qtbot.waitUntil(lambda: flights == [None], timeout=1000)
    assert capture._flight_end_token is None
