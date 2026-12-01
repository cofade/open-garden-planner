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
