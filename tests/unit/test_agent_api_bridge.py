"""Unit tests for the Agent API main-thread marshaling bridge.

The bridge lets a worker thread run a callable on the Qt main thread and get the
result back. These tests drive it from a real worker thread while the main test
thread pumps the Qt event loop via ``qtbot``.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import TimeoutError as FutureTimeoutError
from typing import Any

from PyQt6.QtCore import QThread

from open_garden_planner.agent_api.bridge import BridgeClosedError, MainThreadBridge, busy_message


class TestMainThreadBridge:
    def test_runs_callable_on_main_thread(self, qtbot: Any) -> None:
        bridge = MainThreadBridge()
        main_thread = QThread.currentThread()
        captured: dict[str, Any] = {}

        def worker() -> None:
            captured["ran_on"] = bridge.run_on_main(
                QThread.currentThread, timeout=5.0
            )
            captured["worker_thread"] = QThread.currentThread()

        thread = threading.Thread(target=worker)
        thread.start()
        qtbot.waitUntil(lambda: "ran_on" in captured, timeout=5000)
        thread.join(timeout=5.0)

        assert captured["ran_on"] is main_thread
        assert captured["worker_thread"] is not main_thread

    def test_same_thread_fast_path(self, qtbot: Any) -> None:
        bridge = MainThreadBridge()
        # Called directly on the main thread: runs inline, no event loop hop.
        assert bridge.run_on_main(lambda: 21 * 2) == 42

    def test_exception_propagates_to_caller(self, qtbot: Any) -> None:
        bridge = MainThreadBridge()
        captured: dict[str, Any] = {}

        def worker() -> None:
            try:
                bridge.run_on_main(lambda: 1 / 0)
            except ZeroDivisionError as exc:
                captured["error"] = exc

        thread = threading.Thread(target=worker)
        thread.start()
        qtbot.waitUntil(lambda: "error" in captured, timeout=5000)
        thread.join(timeout=5.0)

        assert isinstance(captured["error"], ZeroDivisionError)

    def test_timeout_when_loop_not_pumped(self, qtbot: Any) -> None:
        bridge = MainThreadBridge()
        captured: dict[str, Any] = {}

        def worker() -> None:
            try:
                # The main thread is blocked on join() below (no event
                # processing), so the queued call cannot complete and must
                # time out.
                bridge.run_on_main(lambda: 1, timeout=0.1)
            except FutureTimeoutError as exc:
                captured["timeout"] = exc

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join(timeout=5.0)

        assert "timeout" in captured
        assert "0.1 s" in str(captured["timeout"]), (
            "timeout error must carry a non-empty message so MCP does not show a blank error (#1139)"
        )

    def test_callable_raising_own_timeout_preserves_original_message(self, qtbot: Any) -> None:
        """A TimeoutError raised by fn itself must not be overwritten by the bridge timeout."""
        bridge = MainThreadBridge()
        captured: dict[str, Any] = {}

        def _inner_timeout() -> None:
            raise TimeoutError("upstream socket timed out")

        def worker() -> None:
            try:
                bridge.run_on_main(_inner_timeout, timeout=5.0)
            except TimeoutError as exc:
                captured["error"] = exc

        thread = threading.Thread(target=worker)
        thread.start()
        qtbot.waitUntil(lambda: not thread.is_alive(), timeout=5000)
        thread.join(timeout=1.0)

        assert "error" in captured
        assert str(captured["error"]) == "upstream socket timed out"

    def test_a_timeout_says_the_app_was_busy(self, qtbot: Any) -> None:
        """The same TimeoutError as before, with a sentence: an agent used to read only
        "Error executing tool get_3d_state: " (#835 dogfood)."""
        bridge = MainThreadBridge()
        captured: dict[str, Any] = {}

        def worker() -> None:
            try:
                bridge.run_on_main(lambda: 1, timeout=0.1)
            except FutureTimeoutError as exc:
                captured["timeout"] = exc

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join(timeout=5.0)

        assert isinstance(captured["timeout"], TimeoutError)
        assert str(captured["timeout"]) == busy_message(0.1)
        assert "busy for 0.1 s" in str(captured["timeout"])

    def test_a_timeout_raised_by_the_callable_keeps_its_own_text(self, qtbot: Any) -> None:
        bridge = MainThreadBridge()
        captured: dict[str, Any] = {}

        def raises() -> None:
            raise TimeoutError("the callable's own timeout")

        def worker() -> None:
            try:
                bridge.run_on_main(raises, timeout=5.0)
            except TimeoutError as exc:
                captured["error"] = exc

        thread = threading.Thread(target=worker)
        thread.start()
        qtbot.waitUntil(lambda: not thread.is_alive(), timeout=5000)
        assert str(captured["error"]) == "the callable's own timeout"

    def test_a_call_that_finishes_in_the_race_window_still_says_busy(
            self, qtbot: Any) -> None:
        """The wait timed out, and the main thread completed the call a moment later: the
        error is still the sentence, not the empty text (#835 review r5). The late future
        is this one bridge's own (its ``_new_future`` seam): nothing else is patched."""
        from concurrent.futures import Future

        class LateFuture(Future[Any]):
            def result(self, timeout: float | None = None) -> Any:
                if timeout is not None and not self.done():
                    self.set_result(1)   # done just after the wait gave up
                    raise FutureTimeoutError()
                return super().result(timeout)

        class LateBridge(MainThreadBridge):
            def _new_future(self) -> Future[Any]:
                return LateFuture()

        bridge = LateBridge()
        captured: dict[str, Any] = {}

        def worker() -> None:
            try:
                bridge.run_on_main(lambda: 1, timeout=0.1)
            except FutureTimeoutError as exc:
                captured["timeout"] = exc

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join(timeout=5.0)
        assert str(captured["timeout"]) == busy_message(0.1)

    def test_abort_pending_unblocks_in_flight_call(self, qtbot: Any) -> None:
        bridge = MainThreadBridge()
        captured: dict[str, Any] = {}

        def worker() -> None:
            try:
                # Long timeout: only abort_pending should release this. The main
                # thread below deliberately never pumps the Qt loop, so the
                # queued call is not serviced normally.
                bridge.run_on_main(lambda: 1, timeout=30.0)
            except BridgeClosedError as exc:
                captured["aborted"] = exc

        thread = threading.Thread(target=worker)
        thread.start()
        # Wait until the worker has registered its pending future WITHOUT pumping
        # Qt events (time.sleep, not qtbot.wait), so the call cannot complete
        # normally before we abort it.
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            with bridge._lock:
                if bridge._pending:
                    break
            time.sleep(0.01)
        bridge.abort_pending()
        thread.join(timeout=5.0)

        assert isinstance(captured.get("aborted"), BridgeClosedError)
