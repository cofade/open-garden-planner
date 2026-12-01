"""Hold a test's widgets while its teardown delivers events (debug-verbose case 302).

pytest-qt's ``qtbot.addWidget`` keeps a WEAK reference (``pytestqt.qtbot._add_widget``),
and a test's ``CanvasView`` lives in a reference cycle (its tools, its scene, its
signal slots). Once the test function returns, the view is garbage for the cyclic
collector. pytest-qt's teardown then calls ``processEvents()`` before it closes
anything. An automatic collection that starts inside that call (any allocation in a
Python slot or event handler can trigger one) has sip delete the view while Qt is
still delivering an event to it or to one of its children: a use-after-free. In the
full suite it surfaced as ``Windows fatal exception: access violation`` under
``pytestqt/plugin.py`` ``_process_events``, in whichever test's teardown the
collection happened to land.

The product holds its view strongly (``GardenPlannerApp.canvas_view``), so this is the
harness's gap: the conftest holds every registered widget and every top-level widget
from before pytest-qt's first teardown ``processEvents()`` until the teardown (and the
``_reclaim_widgets`` flush) is over. Deletion then happens the way the harness asks for
it — ``close()`` + ``deleteLater()``, delivered by Qt — and never from inside an event.
"""

from __future__ import annotations

from typing import Any


def widgets_to_hold(item: Any) -> list[Any]:
    """Strong references to the widgets a teardown may deliver events to.

    The widgets registered with ``qtbot.addWidget`` (``item.qt_widgets`` holds weak
    references) and every top-level widget of the application. Wrappers of objects that
    Qt already deleted are harmless to hold.
    """
    from PyQt6.QtWidgets import QApplication

    held: list[Any] = []
    for ref, _before_close in getattr(item, "qt_widgets", ()):
        widget = ref()
        if widget is not None:
            held.append(widget)
    app = QApplication.instance()
    if app is not None:
        held.extend(app.topLevelWidgets())  # type: ignore[attr-defined]
    return held
