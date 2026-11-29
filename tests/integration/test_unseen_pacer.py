"""#736: the unseen window holds Qt's update requests back while a frame is in flight.

Measured on the real engine (ADR-034 addendum): with every producer of the workspace
stopped, Qt Quick still asked the unseen window for a frame 0.2 s into the 8.5 s first
full-scene frame, and the GUI thread waited at that sync for the rest of the render. The
pacer (``host._UnseenPacer``) holds such a request while a frame the GUI thread started
(``afterAnimating``) is not yet presented (``frameSwapped``), and asks again once it is.
"""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtCore import QEvent
from PyQt6.QtQuick import QQuickWindow

from open_garden_planner.ui.view3d.quick3d import host as host_module


@pytest.fixture()
def paced(qtbot: Any) -> Any:
    window = QQuickWindow()
    presented = [0]
    pacer = host_module._UnseenPacer(window, lambda: presented[0])
    window.installEventFilter(pacer)
    asked: list[int] = []
    window.requestUpdate = lambda: asked.append(1)  # type: ignore[method-assign]
    yield window, pacer, presented, asked
    window.removeEventFilter(pacer)


def test_a_request_while_a_frame_is_in_flight_is_held_and_asked_again(paced: Any) -> None:
    window, pacer, presented, asked = paced
    assert not pacer.eventFilter(window, QEvent(QEvent.Type.UpdateRequest)), "nothing in flight"
    window.afterAnimating.emit()   # a frame starts (the GUI thread polished it)
    assert pacer.in_flight()
    assert pacer.eventFilter(window, QEvent(QEvent.Type.UpdateRequest)), "held"
    assert pacer.eventFilter(window, QEvent(QEvent.Type.UpdateRequest)), "and again"
    assert pacer.held == 2 and asked == []
    presented[0] = 1
    pacer.frame_presented()
    assert asked == [1], "asked for again once, when the frame is out"
    assert not pacer.eventFilter(window, QEvent(QEvent.Type.UpdateRequest))


def test_a_frame_that_never_comes_cannot_strand_the_window(paced: Any, qtbot: Any) -> None:
    window, pacer, _presented, asked = paced
    pacer._LONGEST_HOLD_MS = 50
    window.afterAnimating.emit()
    assert pacer.eventFilter(window, QEvent(QEvent.Type.UpdateRequest))
    qtbot.waitUntil(lambda: asked == [1], timeout=2000)
    assert not pacer.eventFilter(window, QEvent(QEvent.Type.UpdateRequest)), "let through"
