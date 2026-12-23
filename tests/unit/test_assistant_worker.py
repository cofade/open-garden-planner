"""Unit tests for the Qt-free Garden Assistant worker thread (#1283)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from open_garden_planner.assistant.config import TurnContext
from open_garden_planner.assistant.events import (
    AssistantUsage,
    RunFailedEvent,
    TextDeltaEvent,
    TurnFinishedEvent,
)
from open_garden_planner.assistant.worker import (
    DEFAULT_STOP_TIMEOUT_S,
    WORKER_THREAD_NAME,
    AssistantWorker,
    WorkerState,
)

ROOT = Path(__file__).resolve().parents[2]


def _worker_threads() -> list[threading.Thread]:
    return [
        thread
        for thread in threading.enumerate()
        if thread.name == WORKER_THREAD_NAME and thread.is_alive()
    ]


class _Recorder:
    def __init__(self) -> None:
        self._cond = threading.Condition()
        self.events: list[Any] = []
        self.states: list[WorkerState] = []
        self.errors: list[tuple[str, bool]] = []

    def on_event(self, event: Any) -> None:
        with self._cond:
            self.events.append(event)
            self._cond.notify_all()

    def on_state(self, state: WorkerState) -> None:
        with self._cond:
            self.states.append(state)
            self._cond.notify_all()

    def on_error(self, message: str, retryable: bool) -> None:
        with self._cond:
            self.errors.append((message, retryable))
            self._cond.notify_all()

    def wait_until(
        self, predicate: Callable[[], bool], timeout: float = 5.0
    ) -> None:
        with self._cond:
            assert self._cond.wait_for(predicate, timeout=timeout), (
                self.states,
                self.events,
                self.errors,
            )

    def wait_idle(self, count: int = 1, timeout: float = 5.0) -> None:
        self.wait_until(lambda: self.states.count("idle") == count, timeout)


class _FakeSession:
    def __init__(
        self,
        *,
        writes_enabled: bool = False,
        run_impl: Callable[..., Any] | None = None,
    ) -> None:
        self.writes_enabled = writes_enabled
        self.writes_allowed = writes_enabled
        self.set_writes_allowed_calls: list[bool] = []
        self.rebuild_calls: list[bool] = []
        self.cancel_calls = 0
        self.run_threads: list[str] = []
        self.contexts: list[TurnContext | None] = []
        self.texts: list[str] = []
        self.rebuild_event = threading.Event()
        self._run_impl = run_impl
        self._active_task: asyncio.Task[Any] | None = None

    async def run_turn(
        self,
        text: str,
        *,
        context: TurnContext | None = None,
        on_event: Callable[[Any], None] | None = None,
    ) -> None:
        self.texts.append(text)
        self.contexts.append(context)
        self.run_threads.append(threading.current_thread().name)
        self._active_task = asyncio.current_task()
        try:
            if self._run_impl is not None:
                await self._run_impl(self, text, context, on_event)
            elif on_event is not None:
                on_event(TextDeltaEvent(delta="ok"))
                on_event(
                    TurnFinishedEvent(
                        final_text="ok",
                        usage=AssistantUsage(),
                        stop_reason="completed",
                    )
                )
        except asyncio.CancelledError:
            if on_event is not None:
                on_event(
                    TurnFinishedEvent(
                        final_text="",
                        usage=AssistantUsage(),
                        stop_reason="cancelled",
                    )
                )
        finally:
            self._active_task = None

    def cancel(self) -> bool:
        self.cancel_calls += 1
        task = self._active_task
        if task is not None and not task.done():
            task.cancel()
            return True
        return False

    def set_writes_allowed(self, allowed: bool) -> None:
        self.writes_allowed = bool(allowed)
        self.set_writes_allowed_calls.append(bool(allowed))

    def rebuild_for_write_mode(self, enabled: bool) -> None:
        self.rebuild_calls.append(bool(enabled))
        self.writes_enabled = bool(enabled)
        self.writes_allowed = bool(enabled)
        self.rebuild_event.set()


def test_importing_worker_loads_no_qt_or_provider_runtime() -> None:
    banned = [
        "PyQt6",
        "pydantic_ai",
        "pydantic_ai_harness",
        "fastmcp",
        "keyring",
        "openai",
        "anthropic",
        "google.genai",
    ]
    code = (
        "import json, sys\n"
        "import open_garden_planner.assistant.worker\n"
        f"banned = {banned!r}\n"
        "found = sorted(m for m in sys.modules if any("
        "m == b or m.startswith(b + '.') for b in banned))\n"
        "print(json.dumps(found))\n"
    )
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "src"),
        "PYTHONUTF8": "1",
    }
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    assert json.loads(result.stdout) == []
    assert DEFAULT_STOP_TIMEOUT_S > 0


def test_worker_construction_and_start_are_lazy() -> None:
    calls: list[int] = []

    def factory() -> _FakeSession:
        calls.append(1)
        return _FakeSession()

    worker = AssistantWorker(factory)  # type: ignore[arg-type]
    try:
        assert calls == []
        assert worker.state == "idle"
        assert worker.is_running is False
        assert worker.is_busy is False
        assert not _worker_threads()

        worker.start()
        assert calls == []
        assert worker.is_running is True
        assert worker.state == "idle"
        # Starting again is idempotent and creates no second thread.
        worker.start()
        assert len(_worker_threads()) == 1
    finally:
        worker.shutdown()
    assert not _worker_threads()


def test_single_turn_runs_on_worker_thread_and_delivers_events() -> None:
    session = _FakeSession()
    rec = _Recorder()
    worker = AssistantWorker(
        lambda: session,  # type: ignore[arg-type]
        on_event=rec.on_event,
        on_state_changed=rec.on_state,
        on_error=rec.on_error,
    )
    try:
        context = TurnContext(plan_name="Backyard")
        assert worker.send("hello", context=context) is True
        rec.wait_idle()
        assert session.texts == ["hello"]
        assert session.contexts == [context]
        assert session.run_threads == [WORKER_THREAD_NAME]
        assert threading.current_thread().name != WORKER_THREAD_NAME
        assert [type(event) for event in rec.events] == [
            TextDeltaEvent,
            TurnFinishedEvent,
        ]
        assert rec.states == ["running", "idle"]
        assert rec.errors == []
        assert worker.state == "idle"
        assert worker.is_busy is False
    finally:
        worker.shutdown()
    assert not _worker_threads()


def test_concurrent_send_is_refused_until_turn_finishes() -> None:
    started = threading.Event()
    release = threading.Event()

    async def run_impl(
        session: _FakeSession,
        text: str,
        context: TurnContext | None,
        on_event: Callable[[Any], None] | None,
    ) -> None:
        if text == "first":
            started.set()
            while not release.is_set():
                await asyncio.sleep(0.005)
        if on_event is not None:
            on_event(
                TurnFinishedEvent(
                    final_text=text,
                    usage=AssistantUsage(),
                    stop_reason="completed",
                )
            )

    session = _FakeSession(run_impl=run_impl)
    rec = _Recorder()
    worker = AssistantWorker(
        lambda: session,  # type: ignore[arg-type]
        on_event=rec.on_event,
        on_state_changed=rec.on_state,
    )
    try:
        assert worker.send("first") is True
        assert started.wait(5.0)
        assert worker.state == "running"
        assert worker.is_busy is True
        assert worker.send("second") is False
        release.set()
        rec.wait_idle(1)
        assert worker.send("third") is True
        rec.wait_idle(2)
        assert session.texts == ["first", "third"]
        assert rec.states == ["running", "idle", "running", "idle"]
    finally:
        release.set()
        worker.shutdown()
    assert not _worker_threads()


def test_cancel_during_in_flight_turn_returns_to_idle() -> None:
    started = threading.Event()

    async def run_impl(
        session: _FakeSession,
        text: str,
        context: TurnContext | None,
        on_event: Callable[[Any], None] | None,
    ) -> None:
        started.set()
        await asyncio.Event().wait()

    session = _FakeSession(run_impl=run_impl)
    rec = _Recorder()
    worker = AssistantWorker(
        lambda: session,  # type: ignore[arg-type]
        on_event=rec.on_event,
        on_state_changed=rec.on_state,
    )
    try:
        assert worker.cancel() is False
        assert worker.send("slow") is True
        assert started.wait(5.0)
        assert worker.cancel() is True
        rec.wait_idle()
        final = rec.events[-1]
        assert isinstance(final, TurnFinishedEvent)
        assert final.stop_reason == "cancelled"
        assert session.cancel_calls == 1
        assert worker.cancel() is False
        assert worker.state == "idle"
    finally:
        worker.shutdown()
    assert not _worker_threads()


def test_set_writes_enabled_before_start_applies_on_lazy_session() -> None:
    session = _FakeSession(writes_enabled=False)
    rec = _Recorder()
    worker = AssistantWorker(
        lambda: session,  # type: ignore[arg-type]
        on_event=rec.on_event,
        on_state_changed=rec.on_state,
    )
    try:
        worker.set_writes_enabled(True)
        assert session.rebuild_calls == []
        assert worker.send("hello") is True
        rec.wait_idle()
        assert session.rebuild_calls == [True]
        assert session.writes_enabled is True
    finally:
        worker.shutdown()
    assert not _worker_threads()


def test_set_writes_enabled_while_idle_and_during_turn_rebuilds() -> None:
    started = threading.Event()

    async def run_impl(
        session: _FakeSession,
        text: str,
        context: TurnContext | None,
        on_event: Callable[[Any], None] | None,
    ) -> None:
        if text == "block":
            started.set()
            await asyncio.Event().wait()
        if on_event is not None:
            on_event(
                TurnFinishedEvent(
                    final_text="done",
                    usage=AssistantUsage(),
                    stop_reason="completed",
                )
            )

    session = _FakeSession(writes_enabled=False, run_impl=run_impl)
    rec = _Recorder()
    worker = AssistantWorker(
        lambda: session,  # type: ignore[arg-type]
        on_event=rec.on_event,
        on_state_changed=rec.on_state,
    )
    try:
        # First turn creates the session while idle, then a mode toggle while
        # idle is scheduled on the worker loop.
        assert worker.send("first") is True
        rec.wait_idle(1)
        session.rebuild_event.clear()
        worker.set_writes_enabled(True)
        assert session.rebuild_event.wait(5.0)
        assert session.writes_enabled is True

        # A mode toggle during an active turn cancels that turn and the new
        # mode is applied once the turn exits.
        assert worker.send("block") is True
        assert started.wait(5.0)
        worker.set_writes_enabled(False)
        rec.wait_idle(2)
        assert session.rebuild_calls == [True, False]
        assert session.writes_enabled is False
        assert isinstance(rec.events[-1], TurnFinishedEvent)
        assert rec.events[-1].stop_reason == "cancelled"
    finally:
        worker.shutdown()
    assert not _worker_threads()


def test_set_writes_enabled_false_then_immediate_send_rebuilds_before_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    modes: list[bool] = []

    async def run_impl(
        session: _FakeSession,
        text: str,
        context: TurnContext | None,
        on_event: Callable[[Any], None] | None,
    ) -> None:
        modes.append(session.writes_enabled)
        if on_event is not None:
            on_event(
                TurnFinishedEvent(
                    final_text=text,
                    usage=AssistantUsage(),
                    stop_reason="completed",
                )
            )

    session = _FakeSession(writes_enabled=True, run_impl=run_impl)
    rec = _Recorder()

    def factory() -> Any:
        return session

    worker = AssistantWorker(
        factory,
        on_event=rec.on_event,
        on_state_changed=rec.on_state,
    )
    try:
        assert worker.send("first") is True
        rec.wait_idle(1)
        assert modes == [True]
        assert session.rebuild_calls == []

        # Simulate the loop not having processed the scheduled write-mode
        # callback yet when the next turn is sent.
        monkeypatch.setattr(worker, "_apply_writes_mode_on_loop", lambda _enabled: None)
        worker.set_writes_enabled(False)
        assert session.writes_allowed is False
        assert worker.send("second") is True
        rec.wait_idle(2)
        assert session.rebuild_calls == [False]
        assert modes == [True, False]
        assert session.writes_enabled is False
    finally:
        worker.shutdown()
    assert not _worker_threads()


def test_set_writes_enabled_false_during_turn_blocks_writes_immediately() -> None:
    started = threading.Event()

    async def run_impl(
        session: _FakeSession,
        text: str,
        context: TurnContext | None,
        on_event: Callable[[Any], None] | None,
    ) -> None:
        started.set()
        await asyncio.Event().wait()

    session = _FakeSession(writes_enabled=True, run_impl=run_impl)
    rec = _Recorder()

    def factory() -> Any:
        return session

    worker = AssistantWorker(
        factory,
        on_event=rec.on_event,
        on_state_changed=rec.on_state,
    )
    try:
        assert worker.send("write-turn") is True
        assert started.wait(5.0)
        assert session.writes_allowed is True
        worker.set_writes_enabled(False)
        # Refuses writes synchronously, before the cancellation/rebuild runs.
        assert session.writes_allowed is False
        assert session.set_writes_allowed_calls == [False]
        rec.wait_idle(1)
        assert session.rebuild_calls == [False]
        assert session.writes_enabled is False
        assert session.cancel_calls >= 1
        final = rec.events[-1]
        assert isinstance(final, TurnFinishedEvent)
        assert final.stop_reason == "cancelled"
    finally:
        worker.shutdown()
    assert not _worker_threads()


def test_idle_callback_send_starts_next_turn_without_clobbering_state() -> None:
    turn2_started = threading.Event()

    async def run_impl(
        session: _FakeSession,
        text: str,
        context: TurnContext | None,
        on_event: Callable[[Any], None] | None,
    ) -> None:
        if text == "turn 2":
            turn2_started.set()
            await asyncio.Event().wait()
            return
        if on_event is not None:
            on_event(
                TurnFinishedEvent(
                    final_text=text,
                    usage=AssistantUsage(),
                    stop_reason="completed",
                )
            )

    session = _FakeSession(run_impl=run_impl)
    rec = _Recorder()
    holder: list[AssistantWorker] = []
    idle_count = {"n": 0}
    resent: list[bool] = []

    def on_state(state: WorkerState) -> None:
        rec.on_state(state)
        if state == "idle":
            idle_count["n"] += 1
            if idle_count["n"] == 1:
                resent.append(holder[0].send("turn 2"))

    def factory() -> Any:
        return session

    worker = AssistantWorker(
        factory,
        on_event=rec.on_event,
        on_state_changed=on_state,
    )
    holder.append(worker)
    try:
        assert worker.send("turn 1") is True
        assert turn2_started.wait(5.0)
        assert resent == [True]
        assert worker.state == "running"
        assert worker.is_busy is True
        assert worker.send("turn 3") is False
        assert worker.cancel() is True
        rec.wait_idle(2)
        assert worker.state == "idle"
        assert session.texts == ["turn 1", "turn 2"]
        assert rec.states == ["running", "idle", "running", "idle"]
    finally:
        worker.shutdown()
    assert not _worker_threads()


def test_shutdown_during_active_turn_is_bounded_and_idempotent() -> None:
    started = threading.Event()

    async def run_impl(
        session: _FakeSession,
        text: str,
        context: TurnContext | None,
        on_event: Callable[[Any], None] | None,
    ) -> None:
        started.set()
        await asyncio.Event().wait()

    session = _FakeSession(run_impl=run_impl)
    rec = _Recorder()
    worker = AssistantWorker(
        lambda: session,  # type: ignore[arg-type]
        on_event=rec.on_event,
        on_state_changed=rec.on_state,
    )
    assert worker.send("slow") is True
    assert started.wait(5.0)
    worker.shutdown(timeout=2.0)
    assert not _worker_threads()
    assert worker.state == "idle"
    assert worker.is_running is False
    assert rec.states[-1] == "idle"
    # A second shutdown and a shutdown of a never-started worker are no-ops.
    worker.shutdown()
    unused = AssistantWorker(lambda: _FakeSession())  # type: ignore[arg-type]
    unused.shutdown()
    assert not _worker_threads()


def test_factory_failure_reports_error_and_worker_recovers() -> None:
    attempts = {"n": 0}

    def factory() -> _FakeSession:
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("factory boom")
        return _FakeSession()

    rec = _Recorder()
    worker = AssistantWorker(
        factory,  # type: ignore[arg-type]
        on_event=rec.on_event,
        on_state_changed=rec.on_state,
        on_error=rec.on_error,
    )
    try:
        assert worker.send("first") is True
        rec.wait_idle(1)
        assert rec.errors == [("factory boom", False)]
        failed = rec.events[-1]
        assert isinstance(failed, RunFailedEvent)
        assert failed.message == "factory boom"
        assert worker.state == "idle"

        # The failure did not wedge the worker: a second send succeeds.
        assert worker.send("second") is True
        rec.wait_idle(2)
        assert isinstance(rec.events[-1], TurnFinishedEvent)
        assert rec.events[-1].stop_reason == "completed"
    finally:
        worker.shutdown()
    assert not _worker_threads()


def test_run_failed_event_forwards_message_and_retryable_to_on_error() -> None:
    async def run_impl(
        session: _FakeSession,
        text: str,
        context: TurnContext | None,
        on_event: Callable[[Any], None] | None,
    ) -> None:
        raise TimeoutError("network timeout")

    session = _FakeSession(run_impl=run_impl)
    rec = _Recorder()
    worker = AssistantWorker(
        lambda: session,  # type: ignore[arg-type]
        on_event=rec.on_event,
        on_state_changed=rec.on_state,
        on_error=rec.on_error,
    )
    try:
        assert worker.send("hello") is True
        rec.wait_idle()
        assert len(rec.errors) == 1
        message, retryable = rec.errors[0]
        assert "network timeout" in message
        assert retryable is True
        assert isinstance(rec.events[-1], RunFailedEvent)
        assert rec.events[-1].retryable is True
    finally:
        worker.shutdown()
    assert not _worker_threads()


def test_callbacks_may_read_state_and_cancel_without_deadlocking() -> None:
    rec = _Recorder()
    built: list[AssistantWorker] = []
    observed: list[str] = []

    def on_event(event: Any) -> None:
        rec.on_event(event)
        worker = built[0]
        observed.append(f"event:{event.kind}:{worker.state}")
        worker.cancel()

    def on_state(state: WorkerState) -> None:
        rec.on_state(state)
        worker = built[0]
        observed.append(f"state:{state}:{worker.state}:{worker.is_busy}")

    worker = AssistantWorker(
        lambda: _FakeSession(),  # type: ignore[arg-type]
        on_event=on_event,
        on_state_changed=on_state,
    )
    built.append(worker)
    try:
        assert worker.send("hello") is True
        rec.wait_idle()
        assert worker.state == "idle"
        assert "state:running:running:True" in observed
        assert "event:text_delta:running" in observed
        assert "state:idle:idle:False" in observed
    finally:
        worker.shutdown()
    assert not _worker_threads()


def test_rebuild_failure_reports_run_failed_and_keeps_worker_usable() -> None:
    class _FlakyRebuildSession(_FakeSession):
        def __init__(self) -> None:
            super().__init__(writes_enabled=False)
            self.attempts = 0

        def rebuild_for_write_mode(self, enabled: bool) -> None:
            self.attempts += 1
            if self.attempts == 1:
                raise RuntimeError("rebuild failed")
            super().rebuild_for_write_mode(enabled)

    session = _FlakyRebuildSession()
    rec = _Recorder()
    worker = AssistantWorker(
        lambda: session,  # type: ignore[arg-type]
        on_event=rec.on_event,
        on_state_changed=rec.on_state,
        on_error=rec.on_error,
    )
    try:
        assert worker.send("first") is True
        rec.wait_idle(1)
        worker.set_writes_enabled(True)
        rec.wait_until(lambda: bool(rec.errors))
        assert rec.errors == [("rebuild failed", False)]
        assert isinstance(rec.events[-1], RunFailedEvent)
        assert worker.state == "idle"

        session.rebuild_event.clear()
        worker.set_writes_enabled(True)
        assert session.rebuild_event.wait(5.0)
        assert session.attempts == 2
        assert session.writes_enabled is True
    finally:
        worker.shutdown()
    assert not _worker_threads()


def test_propagated_cancellation_is_contained_without_error() -> None:
    started = threading.Event()

    class _PropagatingSession(_FakeSession):
        async def run_turn(
            self,
            text: str,
            *,
            context: TurnContext | None = None,
            on_event: Callable[[Any], None] | None = None,
        ) -> None:
            started.set()
            await asyncio.Event().wait()

    session = _PropagatingSession()
    rec = _Recorder()
    worker = AssistantWorker(
        lambda: session,  # type: ignore[arg-type]
        on_event=rec.on_event,
        on_state_changed=rec.on_state,
        on_error=rec.on_error,
    )
    assert worker.send("slow") is True
    assert started.wait(5.0)
    worker.shutdown(timeout=2.0)
    assert not _worker_threads()
    assert worker.state == "idle"
    assert rec.errors == []
    assert not any(isinstance(event, RunFailedEvent) for event in rec.events)


def test_send_failure_starting_worker_reverts_state_and_reports_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec = _Recorder()
    worker = AssistantWorker(
        lambda: _FakeSession(),  # type: ignore[arg-type]
        on_event=rec.on_event,
        on_state_changed=rec.on_state,
        on_error=rec.on_error,
    )

    def failing_start() -> None:
        raise RuntimeError("cannot start")

    monkeypatch.setattr(worker, "start", failing_start)
    assert worker.send("hello") is False
    assert worker.state == "idle"
    assert rec.states == ["running", "idle"]
    assert rec.errors == [("cannot start", False)]
    assert rec.events == []
    worker.shutdown()
    assert not _worker_threads()


def test_set_writes_enabled_during_cold_start_factory_rebuilds_before_turn() -> None:
    factory_entered = threading.Event()
    release_factory = threading.Event()
    seen_mode_on_turn: list[tuple[bool, bool]] = []
    session = _FakeSession(writes_enabled=True)

    async def run_impl(
        s: _FakeSession,
        text: str,
        context: TurnContext | None,
        on_event: Callable[[Any], None] | None,
    ) -> None:
        seen_mode_on_turn.append((s.writes_enabled, s.writes_allowed))

    session._run_impl = run_impl

    def slow_factory() -> _FakeSession:
        factory_entered.set()
        assert release_factory.wait(5.0)
        return session

    rec = _Recorder()
    worker = AssistantWorker(
        slow_factory,  # type: ignore[arg-type]
        on_event=rec.on_event,
        on_state_changed=rec.on_state,
    )
    try:
        assert worker.send("first") is True
        assert factory_entered.wait(5.0)
        # Toggle writes off while session_factory() is still running (self._session is None).
        worker.set_writes_enabled(False)
        release_factory.set()
        rec.wait_idle()
        assert seen_mode_on_turn == [(False, False)]
    finally:
        release_factory.set()
        worker.shutdown()
    assert not _worker_threads()
