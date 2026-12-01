"""No automatic collection during teardown (debug-verbose case 302, ``tests/teardown_gc.py``).

A full run lost an xdist worker to an access violation under pytest-qt's teardown
``processEvents()``: the test's ``CanvasView`` was only cyclic garbage there (qtbot keeps
a weak reference), and a collection that started inside the event delivery deleted it.
These tests pin the hazard and the two halves of the fix: the pause stops automatic
collection and restores the collector's state, and the conftest's wrapper runs around
pytest-qt's teardown.
"""

from __future__ import annotations

import gc
import weakref
from typing import Any

import pytest
from PyQt6.QtCore import QCoreApplication, QEvent, QObject
from PyQt6.QtWidgets import QApplication, QWidget

from tests.teardown_gc import no_automatic_collection


def test_a_registered_widget_in_a_cycle_dies_in_any_collection(qtbot: Any) -> None:
    """The hazard: what qtbot registers is only weakly held, so a widget that a cycle
    keeps (as a test's ``CanvasView`` is once the test has returned) dies in whatever
    collection runs next - inside an event delivery, if that is where it starts."""
    widget = QWidget()
    widget.cycle = widget  # type: ignore[attr-defined]
    qtbot.addWidget(widget)
    ref = weakref.ref(widget)
    del widget
    gc.collect()
    assert ref() is None


def test_the_pause_stops_automatic_collection_and_restores_the_collector() -> None:
    assert gc.isenabled()
    with no_automatic_collection():
        assert not gc.isenabled(), "no automatic run can start inside the block"
    assert gc.isenabled()
    gc.disable()
    try:
        with no_automatic_collection():
            pass
        assert not gc.isenabled(), "a collector the test turned off stays off"
    finally:
        gc.enable()


def test_the_pause_wraps_pytest_qts_teardown(request: pytest.FixtureRequest) -> None:
    """The conftest's wrapper is outside pytest-qt's: the collector is paused before
    pytest-qt's first teardown ``processEvents()`` and resumed after every finaliser.
    pluggy calls the implementations from the end of ``get_hookimpls()`` to the start."""
    impls = request.config.pluginmanager.hook.pytest_runtest_teardown.get_hookimpls()
    names = [impl.plugin_name for impl in impls]
    ours = next(i for i, impl in enumerate(impls)
                if getattr(impl.function, "__module__", "") == "tests.conftest")
    qt = next(i for i, name in enumerate(names) if name == "pytest-qt")
    assert impls[ours].opts.get("wrapper") or impls[ours].opts.get("hookwrapper")
    assert ours > qt, names


class _AllocatingFilter(QObject):
    """On the armed event, make allocations that start an automatic collection whenever
    the collector is on (thresholds 1/1/1), and record whether the view is still alive
    at that moment: inside Qt's delivery of an event to the view's viewport."""

    def __init__(self, ref: weakref.ref) -> None:
        super().__init__()
        self.ref = ref
        self.alive_inside: bool | None = None

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if self.alive_inside is None and event.type() == QEvent.Type.User:
            old = gc.get_threshold()
            gc.set_threshold(1, 1, 1)
            try:
                junk = [[i] for i in range(200)]
            finally:
                gc.set_threshold(*old)
            del junk
            self.alive_inside = self.ref() is not None
        return False


def test_the_view_survives_an_allocation_inside_a_teardown_delivery(qtbot: Any) -> None:
    """Case 302's probe, the half that is safe to run: while the pause is active, the
    allocations that start an automatic collection inside the delivery to a cycle-only
    ``CanvasView``'s viewport leave the view alive (the probe printed ``view alive
    [False]`` without the pause and ``[True]`` with it); a collection after the block,
    outside any delivery, then reclaims it.

    The unpaused half is not run: it deletes the view under Qt's delivery, the very
    use-after-free that crashed the worker, and whether CPython starts a FULL automatic
    collection there depends on its long-lived-objects heuristic.
    """
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.canvas_view import CanvasView

    view = CanvasView(scene=CanvasScene(width_cm=1000, height_cm=1000))
    view.cycle = view  # type: ignore[attr-defined]
    qtbot.addWidget(view)
    ref = weakref.ref(view)
    viewport = view.viewport()
    del view
    app = QApplication.instance()
    probe = _AllocatingFilter(ref)
    app.installEventFilter(probe)
    try:
        with no_automatic_collection():
            QCoreApplication.postEvent(viewport, QEvent(QEvent.Type.User))
            del viewport
            QCoreApplication.processEvents()
            assert probe.alive_inside is True
        gc.collect()
        assert ref() is None, "outside the delivery a collection reclaims the view"
    finally:
        app.removeEventFilter(probe)
