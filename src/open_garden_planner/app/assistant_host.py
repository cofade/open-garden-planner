"""Garden Assistant app facade: worker lifecycle, main-thread bridge, plan guard.

ADR-092 #1283 wires the Qt-free ``assistant`` engine (built in #1282) to the
running ``GardenPlannerApp``.  This module is deliberately lazy and silent:
importing it (or constructing :class:`AssistantHost`) creates no thread, no
event loop, no network client and imports neither PydanticAI nor a provider
SDK.  No dock, menu, shortcut or UI text lives here (#1284/#1285 own those).

The host owns its own :class:`MainThreadBridge`, independent of the external
Agent API server's bridge, so tearing down the assistant never aborts the
server and vice versa.  Every assistant tool call hops to the Qt main thread
through that bridge and is checked against the plan generation immediately
before the operation body runs, so a plan switch during a pending call refuses
the stale write.
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QObject, Qt, pyqtSignal

from open_garden_planner.agent_api.bridge import BridgeClosedError, MainThreadBridge
from open_garden_planner.assistant.config import AssistantConfig, TurnContext
from open_garden_planner.assistant.events import AssistantEvent
from open_garden_planner.assistant.worker import AssistantWorker, WorkerState

if TYPE_CHECKING:
    from open_garden_planner.app.application import GardenPlannerApp
    from open_garden_planner.assistant.engine import AssistantSession


class PlanChangedError(RuntimeError):
    """A pending assistant tool call belongs to a plan that is no longer open."""


class AssistantHost(QObject):
    """Lazy facade between the Qt window and one background assistant worker."""

    #: Emitted on the Qt main thread for every :data:`AssistantEvent`.
    event_received = pyqtSignal(object)
    conversation_reset = pyqtSignal()
    #: Emitted on the Qt main thread on worker state transitions.
    state_changed = pyqtSignal(str)
    #: Emitted on the Qt main thread for a run error (message, retryable).
    turn_failed = pyqtSignal(str, bool)

    # Internal relays: emitted from the worker thread and connected queued to
    # this object's main-thread slots, guaranteeing main-thread delivery.
    _relay_event = pyqtSignal(object)
    _relay_state = pyqtSignal(str)
    _relay_failure = pyqtSignal(str, bool)

    def __init__(
        self,
        host: GardenPlannerApp,
        *,
        config: AssistantConfig | None = None,
        model: Any | None = None,
        writes_enabled: bool = False,
        resolve_api_key: Callable[[AssistantConfig], str | None] | None = None,
    ) -> None:
        super().__init__(host if isinstance(host, QObject) else None)
        self._host = host
        self._config = config
        self._turn_config = config
        self._model = model
        self._resolve_api_key = resolve_api_key
        self._writes_enabled = bool(writes_enabled)
        # Independent of the external Agent API's bridge on purpose.
        self._bridge = MainThreadBridge(self)
        self._gen_lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._plan_generation = 0
        self._active_turn_generation: int | None = None
        self._shutting_down = False
        self._worker: AssistantWorker | None = None
        self._reset_pending = False
        self._relay_event.connect(
            self._deliver_event, Qt.ConnectionType.QueuedConnection
        )
        self._relay_state.connect(
            self._deliver_state, Qt.ConnectionType.QueuedConnection
        )
        self._relay_failure.connect(
            self._deliver_failure, Qt.ConnectionType.QueuedConnection
        )

    # -- inspection -------------------------------------------------------

    @property
    def configured(self) -> bool:
        """Whether the host holds a provider snapshot, including while idle."""
        return self._config is not None

    @property
    def plan_generation(self) -> int:
        with self._gen_lock:
            return self._plan_generation

    @property
    def state(self) -> str:
        worker = self._worker
        return worker.state if worker is not None else "idle"

    @property
    def is_busy(self) -> bool:
        worker = self._worker
        return worker is not None and worker.is_busy

    @property
    def writes_enabled(self) -> bool:
        return self._writes_enabled

    # -- context sampling / generation guard ------------------------------

    def sample_context(self) -> TurnContext:
        """Sample the open plan as plain turn context on the Qt main thread."""
        with self._gen_lock:
            if self._shutting_down:
                raise PlanChangedError("The Garden Assistant is shutting down.")
        return self._bridge.run_on_main(self._sample_context_on_main)

    def _sample_context_on_main(self) -> TurnContext:
        from open_garden_planner.config.settings import active_language
        from open_garden_planner.core.unit_preference import get_unit_preference

        host = self._host
        pm = host._project_manager
        scene = host.canvas_scene
        with self._gen_lock:
            if self._shutting_down:
                raise PlanChangedError("The Garden Assistant is shutting down.")
            generation = self._plan_generation

        current_file = getattr(pm, "current_file", None)
        plan_path = str(current_file) if current_file is not None else None
        plan_name = str(getattr(pm, "display_name", "") or "")
        plan_date = host._agent_host.op_context.plan_date().isoformat()

        active_layer = getattr(scene, "active_layer", None)
        active_layer_id: str | None = None
        active_layer_name: str | None = None
        if active_layer is not None:
            layer_id = getattr(active_layer, "id", None)
            active_layer_id = str(layer_id) if layer_id is not None else None
            layer_name = getattr(active_layer, "name", None)
            active_layer_name = str(layer_name) if layer_name is not None else None

        object_count = sum(
            1
            for item in scene.items()
            if getattr(item, "item_id", None) is not None
        )
        selected: list[str] = []
        for selected_item in scene.selectedItems():
            selected_id = getattr(selected_item, "item_id", None)
            if selected_id is not None:
                selected.append(str(selected_id))
        selection_ids = tuple(selected)
        return TurnContext(
            plan_generation=generation,
            plan_name=plan_name,
            plan_path=plan_path,
            plan_date=plan_date,
            locale=active_language(),
            display_units=get_unit_preference().profile.preset.value,
            active_layer_id=active_layer_id,
            active_layer_name=active_layer_name,
            object_count=object_count,
            selection_ids=selection_ids,
            selection_count=len(selection_ids),
        )

    def _check_active_generation(self) -> None:
        """Refuse a tool call when the plan moved on since the turn began."""
        with self._gen_lock:
            shutting_down = self._shutting_down
            active = self._active_turn_generation
            current = self._plan_generation
        if shutting_down:
            raise PlanChangedError(
                "The Garden Assistant is shutting down; this tool call was cancelled."
            )
        if active is not None and active != current:
            raise PlanChangedError(
                "The open plan changed; this tool call was cancelled."
            )

    # -- turns ------------------------------------------------------------

    def _build_session(self) -> AssistantSession:
        """Build the engine session on the worker loop (lazy pydantic_ai import)."""
        from open_garden_planner.assistant.engine import AssistantSession

        providers = self._host._agent_host.build_dispatcher(
            bridge=self._bridge,
            before_run=self._check_active_generation,
        )
        return AssistantSession(
            providers,
            config=self._turn_config,
            model=self._model,
            writes_enabled=self._writes_enabled,
            resolve_api_key=self._resolve_api_key,
        )

    def send(self, text: str, *, context: TurnContext | None = None) -> bool:
        """Start one assistant turn if the worker is idle; return whether accepted."""
        turn_context = context
        if turn_context is None:
            try:
                turn_context = self.sample_context()
            except (PlanChangedError, BridgeClosedError):
                return False
        with self._send_lock:
            with self._gen_lock:
                if self._shutting_down:
                    return False
                generation = self._plan_generation
            # Refuse a context sampled for a different plan (explicit stale
            # context, or a switch that happened while sampling).
            if turn_context.plan_generation != generation:
                return False
            worker = self._worker
            if worker is None:
                worker = AssistantWorker(
                    self._build_session,
                    on_event=self._on_worker_event,
                    on_state_changed=self._on_worker_state,
                    on_error=self._on_worker_error,
                )
                self._worker = worker
            if worker.is_busy or worker.state == "stopping":
                return False
            if self._reset_pending:
                worker.reset_session()
                self._reset_pending = False
            with self._gen_lock:
                if self._shutting_down or self._plan_generation != generation:
                    return False
                self._active_turn_generation = generation
            # Snapshot before the worker can build a session. A settings change
            # while the thread starts must never forward this prompt to a new endpoint.
            self._turn_config = self._config
            started = worker.send(text, context=turn_context)
            if not started:
                with self._gen_lock:
                    if self._active_turn_generation == generation:
                        self._active_turn_generation = None
            return started

    def cancel(self) -> bool:
        """Request cancellation of the active turn without blocking."""
        worker = self._worker
        if worker is None:
            return False
        return worker.cancel()

    def on_plan_changed(self) -> None:
        """Record a document boundary and cancel any active turn, best effort."""
        with self._gen_lock:
            self._plan_generation += 1
        self._reset_conversation()

    def configure(self, config: AssistantConfig | None) -> None:
        """Apply a saved provider on the next turn, never replaying prior history."""
        if self._config != config:
            self._config = config
            self._reset_conversation()

    def _reset_conversation(self) -> None:
        self._reset_pending = True
        self.cancel()
        self._discard_idle_session()
        self.conversation_reset.emit()

    def _discard_idle_session(self) -> None:
        with self._send_lock:
            if self._reset_pending and not self.is_busy:
                self._turn_config = None
                if self._worker:
                    self._worker.reset_session()
                self._reset_pending = False

    def set_writes_enabled(self, enabled: bool) -> None:
        """Switch the assistant between read-only and write-enabled modes."""
        self._writes_enabled = bool(enabled)
        worker = self._worker
        if worker is not None:
            worker.set_writes_enabled(self._writes_enabled)

    def shutdown(self, timeout: float = 5.0) -> None:
        """Abort queued bridge hops, stop the worker thread and reset state."""
        # Serialize with send(): mark shutdown and advance the generation so no
        # new turn can be accepted and any pending tool call refuses before
        # hopping to the main thread.
        with self._send_lock:
            with self._gen_lock:
                self._shutting_down = True
                self._plan_generation += 1
            with contextlib.suppress(Exception):
                self._bridge.close()
            worker = self._worker
            if worker is not None:
                worker.cancel()
                worker.shutdown(timeout=timeout)
            with self._gen_lock:
                self._active_turn_generation = None

    # -- worker callbacks (worker thread) ---------------------------------

    def _on_worker_event(self, event: AssistantEvent) -> None:
        self._emit_relay(self._relay_event, event)

    def _on_worker_state(self, state: WorkerState) -> None:
        self._emit_relay(self._relay_state, state)

    def _on_worker_error(self, message: str, retryable: bool) -> None:
        self._emit_relay(self._relay_failure, message, retryable)

    @staticmethod
    def _emit_relay(signal: Any, *args: Any) -> None:
        with contextlib.suppress(RuntimeError):
            signal.emit(*args)

    # -- main-thread relay slots ------------------------------------------

    def _deliver_event(self, event: object) -> None:
        with contextlib.suppress(RuntimeError):
            self.event_received.emit(event)

    def _deliver_state(self, state: str) -> None:
        if state == "idle":
            self._discard_idle_session()
        with contextlib.suppress(RuntimeError):
            self.state_changed.emit(state)

    def _deliver_failure(self, message: str, retryable: bool) -> None:
        with contextlib.suppress(RuntimeError):
            self.turn_failed.emit(message, retryable)
