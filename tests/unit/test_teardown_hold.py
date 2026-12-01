"""The teardown hold (debug-verbose case 302, ``tests/teardown_hold.py``).

A full run lost an xdist worker to an access violation under pytest-qt's teardown
``processEvents()``: the test's ``CanvasView`` was only cyclic garbage there (qtbot keeps
a weak reference), and a collection that started inside the event delivery deleted it.
These tests pin the two halves of the fix: the hold keeps such a widget alive through a
collection, and the conftest's wrapper runs around pytest-qt's teardown.
"""

from __future__ import annotations

import gc
import weakref
from typing import Any

import pytest
from PyQt6.QtWidgets import QWidget

from tests.teardown_hold import widgets_to_hold


def _cycle_only_widget(qtbot: Any) -> weakref.ReferenceType[QWidget]:
    """A registered top-level widget that only a reference cycle keeps alive, as a
    test's ``CanvasView`` is once the test function has returned."""
    widget = QWidget()
    widget.cycle = widget  # type: ignore[attr-defined]
    qtbot.addWidget(widget)
    return weakref.ref(widget)


def test_a_cycle_only_registered_widget_dies_in_a_collection(qtbot: Any) -> None:
    """The control: without the hold, a collection deletes the widget (the hazard)."""
    ref = _cycle_only_widget(qtbot)
    gc.collect()
    assert ref() is None


def test_the_hold_keeps_a_registered_widget_through_a_collection(
    qtbot: Any, request: pytest.FixtureRequest
) -> None:
    ref = _cycle_only_widget(qtbot)
    held = widgets_to_hold(request.node)
    gc.collect()
    assert ref() is not None, "a collection inside teardown would delete it mid-event"
    widget = ref()
    assert any(entry is widget for entry in held)
    del widget, held
    gc.collect()
    assert ref() is None, "released, it is garbage again"


def test_the_hold_wraps_pytest_qts_teardown(request: pytest.FixtureRequest) -> None:
    """The conftest's wrapper is outside pytest-qt's: it holds before pytest-qt's first
    teardown ``processEvents()`` and releases after every finaliser. pluggy calls the
    implementations from the end of ``get_hookimpls()`` towards the start."""
    impls = request.config.pluginmanager.hook.pytest_runtest_teardown.get_hookimpls()
    names = [impl.plugin_name for impl in impls]
    ours = next(i for i, impl in enumerate(impls)
                if getattr(impl.function, "__module__", "") == "tests.conftest")
    qt = next(i for i, name in enumerate(names) if name == "pytest-qt")
    assert impls[ours].opts.get("wrapper") or impls[ours].opts.get("hookwrapper")
    assert ours > qt, names
