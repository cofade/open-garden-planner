"""Unit tests for QThread retirement draining and DeferredDelete teardown (#1116, #1072)."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtWidgets import QMainWindow

from open_garden_planner.core import worker_lifecycle


class _FakeWorker:
    def __init__(self, *, finishes_on_wait: bool) -> None:
        self._running = True
        self._finishes_on_wait = finishes_on_wait
        self.waited_ms: list[int] = []

    def isRunning(self) -> bool:
        return self._running

    def wait(self, timeout_ms: int) -> bool:
        self.waited_ms.append(timeout_ms)
        if self._finishes_on_wait:
            self._running = False
            return True
        return False


def test_drain_retiring_workers_discards_finished_and_retains_still_running() -> None:
    done = _FakeWorker(finishes_on_wait=True)
    stuck = _FakeWorker(finishes_on_wait=False)
    worker_lifecycle._RETIRING_WORKERS.add(done)  # type: ignore[arg-type]
    worker_lifecycle._RETIRING_WORKERS.add(stuck)  # type: ignore[arg-type]
    try:
        worker_lifecycle.drain_retiring_workers(timeout_ms=50)
        assert done.waited_ms == [50]
        assert stuck.waited_ms == [50]
        assert done not in worker_lifecycle._RETIRING_WORKERS
        # Still running -> MUST stay retained so Python GC never invokes ~QThread().
        assert stuck in worker_lifecycle._RETIRING_WORKERS
    finally:
        worker_lifecycle._RETIRING_WORKERS.discard(done)  # type: ignore[arg-type]
        worker_lifecycle._RETIRING_WORKERS.discard(stuck)  # type: ignore[arg-type]


def test_deferred_delete_fires_destroyed_before_app_teardown(qtbot: Any) -> None:
    """Explicitly dispatching QEvent.Type.DeferredDelete destroys a QMainWindow immediately."""
    destroyed: list[bool] = []
    win = QMainWindow()
    win.destroyed.connect(lambda *_a: destroyed.append(True))
    win.deleteLater()
    QCoreApplication.sendPostedEvents(win, QEvent.Type.DeferredDelete)
    assert destroyed == [True]


def test_closing_main_window_during_thumbnail_fetch_exits_cleanly() -> None:
    """#1072 Round 2: closing GardenPlannerApp with an active thumbnail worker must not abort."""
    import os
    import subprocess
    import sys

    script = """
import contextlib, time
from scripts.script_isolation import isolate
isolate()
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication
from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.core.worker_lifecycle import drain_retiring_workers
from open_garden_planner.services.plant_api import thumbnail_loader

def slow_fetch(_url):
    time.sleep(0.35)
    return None

thumbnail_loader.fetch_thumbnail = slow_fetch
app = QApplication([])
win = GardenPlannerApp()
win.plant_database_panel._start_thumbnail_fetch("https://example.invalid/thumb.png")
assert win.plant_database_panel._thumb_worker is not None
win.close()
with contextlib.suppress(RuntimeError):
    win.deleteLater()
    app.sendPostedEvents(win, QEvent.Type.DeferredDelete)
app.processEvents()
del win
drain_retiring_workers(timeout_ms=5000)
"""
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    proc = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"exit={proc.returncode}\nstderr:\n{proc.stderr}"


def test_closing_main_window_with_timed_out_heatmap_worker_exits_cleanly() -> None:
    """#1072 Round 3: SunHeatmapController.shutdown() must detach and retain a timed-out
    worker before DeferredDelete destroys the main window."""
    import os
    import subprocess
    import sys

    script = """
import contextlib, time
from scripts.script_isolation import isolate
isolate()
from PyQt6.QtCore import QEvent, QThread
from PyQt6.QtWidgets import QApplication
from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.core.worker_lifecycle import _RETIRING_WORKERS, drain_retiring_workers

class _SlowWorker(QThread):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.cancelled = False
    def cancel(self):
        self.cancelled = True
    def run(self):
        time.sleep(0.35)

app = QApplication([])
win = GardenPlannerApp()
w = _SlowWorker(win._sun_heatmap)
win._sun_heatmap._worker = w
w.start()
# Force a short timeout so wait() returns False while the thread is still running.
win._sun_heatmap.shutdown(timeout_ms=5)
assert w.parent() is None
assert w.isRunning()
assert w in _RETIRING_WORKERS
# Drop the local reference before deleting win so only the retirement registry holds it.
del w
win.close()
with contextlib.suppress(RuntimeError):
    win.deleteLater()
    app.sendPostedEvents(win, QEvent.Type.DeferredDelete)
app.processEvents()
del win
drain_retiring_workers(timeout_ms=5000)
"""
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    proc = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"exit={proc.returncode}\nstderr:\n{proc.stderr}"
