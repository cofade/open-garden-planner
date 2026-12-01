"""No automatic collection while a test's teardown delivers events (debug-verbose case 302).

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
harness's gap. The conftest pauses AUTOMATIC collection for the teardown: pytest-qt
closes and ``deleteLater()``s the widgets qtbot registered (``qtbot.addWidget``), and
``_reclaim_widgets`` flushes the deferred deletions, so Qt has deleted those C++ widgets
(and their Qt children) before the pause ends; a widget no test registered is not covered
by this claim. What is left are
Python wrappers in cycles; the next automatic run frees them wherever it starts, which
no longer touches a widget Qt is delivering to. An explicit ``gc.collect()`` inside the
block (a test's finaliser) still runs. Holding the widgets strongly instead was tried
and refused: pytest-qt then finds the wrapper of a dialog that Qt already deleted with
its parent and its ``close()`` raises.

The block does not end with its own ``gc.collect()``: a full collection after every
teardown made ``pytest tests/unit -n 2 -k "canvas or editing or command or bed"``
(1 255 tests) take 152.6 s and 152.8 s against 37.7 s and 39.3 s without it
(2026-12-01, two runs each, interleaved).
"""

from __future__ import annotations

import gc
from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def no_automatic_collection() -> Iterator[None]:
    """Pause the cyclic collector's automatic runs for the block; restore the previous
    state after it (a test may have turned the collector off itself). The garbage the
    block leaves is freed by the next automatic run (see the module docstring)."""
    enabled = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if enabled:
            gc.enable()
