"""Daemon-thread runner for the Garden Assistant engine (ADR-092, #1283).

The assistant session is not thread-safe and its provider I/O must never block
the Qt event loop, so :class:`AssistantWorker` owns one daemon thread running
its own ``asyncio`` event loop.  It is strictly Qt-free: no PyQt6 import, at
module level or under ``TYPE_CHECKING``.

Construction is lazy: the thread is spawned by :meth:`AssistantWorker.start`
(or on the first :meth:`AssistantWorker.send`), and the session itself is built
by the injected ``session_factory`` on first use, inside the worker loop.  Every
public callback is invoked without holding the internal lock, so a callback may
read ``state`` or call :meth:`cancel` without deadlocking.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import logging
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Literal

from open_garden_planner.assistant.config import TurnContext
from open_garden_planner.assistant.events import (
    AssistantEvent,
    RunFailedEvent,
)

if TYPE_CHECKING:
    from open_garden_planner.assistant.engine import AssistantSession

logger = logging.getLogger(__name__)

WorkerState = Literal["idle", "running", "stopping"]

#: The daemon thread's name, used by tests and diagnostics to find a live worker.
WORKER_THREAD_NAME = "assistant-worker"

#: Default bound (seconds) for :meth:`AssistantWorker.shutdown` and startup waits.
DEFAULT_STOP_TIMEOUT_S = 5.0

#: Bound (seconds) for waiting until the worker loop reports itself running.
_START_TIMEOUT_S = 5.0


class AssistantWorker:
    """Own one daemon ``asyncio`` loop and run assistant turns sequentially."""

    def __init__(
        self,
        session_factory: Callable[[], AssistantSession],
        *,
        on_event: Callable[[AssistantEvent], None] | None = None,
        on_state_changed: Callable[[WorkerState], None] | None = None,
        on_error: Callable[[str, bool], None] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._on_event = on_event
        self._on_state_changed = on_state_changed
        self._on_error = on_error
        self._lock = threading.Lock()
        self._state: WorkerState = "idle"
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._session: AssistantSession | None = None
        self._active_future: concurrent.futures.Future[Any] | None = None
        #: Monotonic id of the turn currently submitted, so late completions
        #: from an earlier turn can never clobber the active turn's state.
        self._turn_seq = 0
        self._active_turn_id: int | None = None
        #: A write-mode change requested before the session exists (or deferred
        #: until the active turn exits): None means nothing to apply.
        self._pending_writes_enabled: bool | None = None

    # -- inspection -------------------------------------------------------

    @property
    def state(self) -> WorkerState:
        with self._lock:
            return self._state

    @property
    def is_running(self) -> bool:
        with self._lock:
            thread = self._thread
        return thread is not None and thread.is_alive()

    @property
    def is_busy(self) -> bool:
        with self._lock:
            return self._state == "running"

    # -- lifecycle --------------------------------------------------------

    def start(self) -> None:
        """Start the daemon worker thread and wait (bounded) for its loop."""
        with self._lock:
            existing = self._thread
            if existing is not None and existing.is_alive():
                return
            ready = threading.Event()
            thread = threading.Thread(
                target=self._thread_main,
                args=(ready,),
                name=WORKER_THREAD_NAME,
                daemon=True,
            )
            self._thread = thread
        thread.start()
        if not ready.wait(_START_TIMEOUT_S):
            # Best effort: forget the thread so a later start can try again.
            with self._lock:
                if self._thread is thread and not thread.is_alive():
                    self._thread = None
            raise RuntimeError(
                f"Assistant worker loop did not start within {_START_TIMEOUT_S:g} s"
            )

    def _thread_main(self, ready: threading.Event) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        with self._lock:
            self._loop = loop
        # Signal readiness only once the loop is actually running, so a caller
        # that immediately schedules work passes the loop.is_running() check.
        loop.call_soon(ready.set)
        try:
            loop.run_forever()
        finally:
            try:
                pending = [task for task in asyncio.all_tasks(loop) if not task.done()]
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(
                        asyncio.gather(*pending, return_exceptions=True)
                    )
            except Exception:
                logger.warning("Assistant worker loop teardown failed", exc_info=True)
            finally:
                try:
                    loop.close()
                except Exception:
                    logger.warning("Assistant worker loop close failed", exc_info=True)
                with self._lock:
                    if self._loop is loop:
                        self._loop = None

    # -- turns ------------------------------------------------------------

    def reset_session(self) -> None:
        """Discard the previous plan/provider conversation before the next turn."""
        with self._lock:
            self._session = None

    def send(self, text: str, *, context: TurnContext | None = None) -> bool:
        """Schedule one turn on the worker loop; refuse while busy or stopping."""
        with self._lock:
            if self._state != "idle":
                return False
            self._state = "running"
            self._turn_seq += 1
            turn_id = self._turn_seq
            self._active_turn_id = turn_id
        self._notify_state("running")
        try:
            self.start()
            with self._lock:
                loop = self._loop
                thread = self._thread
                if (
                    self._state != "running"
                    or self._active_turn_id != turn_id
                    or loop is None
                    or thread is None
                    or not thread.is_alive()
                    or loop.is_closed()
                    or not loop.is_running()
                ):
                    raise RuntimeError("Assistant worker loop is not running")
                coro = self._run_turn_coro(text, context, turn_id)
                try:
                    future = asyncio.run_coroutine_threadsafe(coro, loop)
                except Exception:
                    coro.close()
                    raise
                self._active_future = future
            future.add_done_callback(self._on_future_done)
        except Exception as exc:
            with self._lock:
                if self._active_turn_id == turn_id:
                    self._active_turn_id = None
                transitioned = self._state == "running"
                if transitioned:
                    self._state = "idle"
            if transitioned:
                self._notify_state("idle")
            self._notify_error(str(exc) or type(exc).__name__, False)
            return False
        return True

    async def _run_turn_coro(
        self, text: str, context: TurnContext | None, turn_id: int
    ) -> None:
        session: AssistantSession | None = None
        try:
            with self._lock:
                session = self._session
            if session is None:
                session = self._session_factory()
                with self._lock:
                    self._session = session
                    pending = self._pending_writes_enabled
                    active_turn_id = self._active_turn_id
            else:
                with self._lock:
                    pending = self._pending_writes_enabled
                    active_turn_id = self._active_turn_id
            # Apply any pending write-mode change unconditionally before the
            # turn runs, whether the session was fresh or reused (including a
            # toggle made while session_factory() was running), so a
            # set_writes_enabled() followed by an immediate send() can never
            # execute the new turn under the old mode.
            if pending is not None and active_turn_id == turn_id:
                session.rebuild_for_write_mode(pending)
                with self._lock:
                    if self._pending_writes_enabled == pending:
                        self._pending_writes_enabled = None
            await session.run_turn(
                text,
                context=context,
                on_event=self._handle_event,
            )
        except asyncio.CancelledError:
            # Shutdown/cancel during a turn is not an error; the engine itself
            # emits a cancelled TurnFinishedEvent when it handles cancellation.
            pass
        except Exception as exc:
            message = str(exc) or type(exc).__name__
            retryable = self._classify_retryable(exc)
            self._handle_event(
                RunFailedEvent(
                    message=message,
                    retryable=retryable,
                    error_code=type(exc).__name__,
                )
            )
        finally:
            self._finish_turn(turn_id)

    def _handle_event(self, event: AssistantEvent) -> None:
        callback = self._on_event
        if callback is not None:
            try:
                callback(event)
            except Exception:
                logger.exception("Assistant event callback failed")
        if isinstance(event, RunFailedEvent) and self._on_error is not None:
            self._notify_error(event.message, event.retryable)

    def _finish_turn(self, turn_id: int) -> None:
        with self._lock:
            if self._active_turn_id != turn_id or self._state != "running":
                return
            pending = self._pending_writes_enabled
            session = self._session
        if pending is not None and session is not None:
            try:
                session.rebuild_for_write_mode(pending)
            except Exception as exc:
                self._handle_event(
                    RunFailedEvent(
                        message=str(exc) or type(exc).__name__,
                        retryable=self._classify_retryable(exc),
                        error_code=type(exc).__name__,
                    )
                )
            else:
                with self._lock:
                    if self._pending_writes_enabled == pending:
                        self._pending_writes_enabled = None

    def _on_future_done(
        self, future: concurrent.futures.Future[Any]
    ) -> None:
        with self._lock:
            if self._active_future is not future:
                return
            self._active_future = None
            self._active_turn_id = None
            transitioned = self._state == "running"
            if transitioned:
                self._state = "idle"
        if transitioned:
            self._notify_state("idle")

    def cancel(self) -> bool:
        """Request cancellation of the active turn; never blocks the caller."""
        with self._lock:
            if self._state != "running":
                return False
            loop = self._loop
        if loop is not None and not loop.is_closed() and loop.is_running():
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(self._cancel_on_loop)
        return True

    def _cancel_on_loop(self) -> None:
        with self._lock:
            session = self._session
            future = self._active_future
        cancelled = False
        if session is not None:
            try:
                cancelled = bool(session.cancel())
            except Exception:
                logger.exception("Assistant session cancel failed")
        if not cancelled and future is not None and not future.done():
            future.cancel()

    # -- write mode -------------------------------------------------------

    def set_writes_enabled(self, enabled: bool) -> None:
        """Change the session's write mode; applied on the worker loop."""
        enabled = bool(enabled)
        with self._lock:
            self._pending_writes_enabled = enabled
            session = self._session
            loop = self._loop
            thread = self._thread
        if session is not None and not enabled:
            # Immediate second-line defense: the auth flag is a plain boolean
            # assignment, so write_auth refuses at once even before the worker
            # loop processes the cancellation/rebuild below.
            with contextlib.suppress(Exception):
                session.set_writes_allowed(False)
        if (
            session is None
            or loop is None
            or loop.is_closed()
            or not loop.is_running()
            or thread is None
            or not thread.is_alive()
        ):
            return
        try:
            loop.call_soon_threadsafe(self._apply_writes_mode_on_loop, enabled)
        except RuntimeError:
            return

    def _apply_writes_mode_on_loop(self, enabled: bool) -> None:
        with self._lock:
            session = self._session
            state = self._state
        if session is None or state != "idle":
            # While a turn is active the mode change is deferred: cancel the
            # turn and let _finish_turn apply the latest pending mode.
            if session is not None and state == "running":
                try:
                    session.cancel()
                except Exception:
                    logger.exception("Assistant session cancel failed")
            return
        try:
            session.rebuild_for_write_mode(enabled)
        except Exception as exc:
            self._handle_event(
                RunFailedEvent(
                    message=str(exc) or type(exc).__name__,
                    retryable=self._classify_retryable(exc),
                    error_code=type(exc).__name__,
                )
            )
        else:
            with self._lock:
                if self._pending_writes_enabled == enabled:
                    self._pending_writes_enabled = None

    # -- shutdown ---------------------------------------------------------

    def shutdown(self, timeout: float = DEFAULT_STOP_TIMEOUT_S) -> None:
        """Stop the worker loop and join the thread within ``timeout`` seconds.

        Idempotent and safe when the worker was never started.
        """
        with self._lock:
            thread = self._thread
            loop = self._loop
            session = self._session
            if thread is None and loop is None and session is None:
                self._state = "idle"
                return
            previous_state = self._state
            self._state = "stopping"
        if previous_state != "stopping":
            self._notify_state("stopping")
        if loop is not None and not loop.is_closed() and loop.is_running():
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(self._shutdown_on_loop)
        if (
            thread is not None
            and thread is not threading.current_thread()
            and thread.is_alive()
        ):
            thread.join(timeout=max(0.0, timeout))
            if thread.is_alive():
                logger.warning(
                    "Assistant worker thread did not stop within %.1f s", timeout
                )
        with self._lock:
            if self._thread is thread:
                self._thread = None
            if self._loop is loop:
                self._loop = None
            self._active_future = None
            self._active_turn_id = None
            self._session = None
            self._pending_writes_enabled = None
            self._state = "idle"
        self._notify_state("idle")

    def _shutdown_on_loop(self) -> None:
        with self._lock:
            session = self._session
            future = self._active_future
        if session is not None:
            try:
                session.cancel()
            except Exception:
                logger.exception("Assistant session cancel failed")
        if future is not None and not future.done():
            future.cancel()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        current = asyncio.current_task(loop)
        for task in asyncio.all_tasks(loop):
            if task is not current and not task.done():
                task.cancel()
        loop.stop()

    # -- callbacks / helpers ---------------------------------------------

    def _notify_state(self, state: WorkerState) -> None:
        callback = self._on_state_changed
        if callback is None:
            return
        try:
            callback(state)
        except Exception:
            logger.exception("Assistant state callback failed")

    def _notify_error(self, message: str, retryable: bool) -> None:
        callback = self._on_error
        if callback is None:
            return
        try:
            callback(message, retryable)
        except Exception:
            logger.exception("Assistant error callback failed")

    @staticmethod
    def _classify_retryable(exc: BaseException) -> bool:
        from open_garden_planner.assistant.engine import _is_retryable_error

        return _is_retryable_error(exc)
