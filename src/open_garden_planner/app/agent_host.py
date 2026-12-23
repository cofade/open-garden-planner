"""AgentHost: the Agent API's wiring in the app, and the operation dispatcher (#813).

Every operation body lives in ``ui/operations/<domain>.py`` and is registered in
``core.operations.OPERATIONS``. :meth:`AgentHost.dispatch` is the ONE path from a
tool to its body: look the operation up by name, hop to the Qt main thread once
(with the operation's ``timeout_s``, behind the sun-map gate or with its bounded
retry when the spec says so) and return the body's result.

:meth:`AgentHost.build_dispatcher` hands the server that path as an
``agent_api.providers.OperationDispatcher``; :meth:`AgentHost.run_operation` runs a
body inline for a GUI handler on the main thread. The host also starts and stops the
embedded server.
"""
from __future__ import annotations

import importlib
import logging
import time
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, cast

from PyQt6.QtCore import QCoreApplication, QThread

from open_garden_planner.agent_api.providers import CAPABILITIES, OperationDispatcher
from open_garden_planner.core.operations import AGENT_CALL, OPERATIONS
from open_garden_planner.ui.operations.context import OpContext

# Every operation module is imported here, so its operations register;
# the dispatcher finds them by name in OPERATIONS (installer/ogp.spec bundles them).
_OPERATION_MODULES: tuple[str, ...] = (
    "constraints",
    "editing",
    "files",
    "garden",
    "geometry",
    "guilds",
    "history",
    "layers",
    "libraries",
    "network",
    "objects",
    "plan",
    "plan_data",
    "plan_setup",
    "properties",
    "recipes",
    "render",
    "resolve",
    "selection",
    "settings",
    "sun_clock",
    "view3d",
    "view_state",
)
for _op_mod in _OPERATION_MODULES:
    importlib.import_module(f"open_garden_planner.ui.operations.{_op_mod}")

if TYPE_CHECKING:
    from open_garden_planner.app.application import GardenPlannerApp

logger = logging.getLogger(__name__)

#: #736 (ADR-034 addendum): how long ``render_3d_view`` waits for a view that is warming
#: up - the engine its first call started unseen, or the detail of the plants near its
#: camera - before it answers "call again in a few seconds", and how often it asks. The
#: first picture of an unseen engine came after 11.6-12.4 s on the RTX 3090 (ADR-034
#: addendum) and this machine drifts by a third or more, so 20 s: the first call is
#: answered with a picture, not with "call again" (senior review: 10 s refused it always).
AGENT_BUILD_WAIT_S = 20.0
AGENT_POLL_S = 0.25


class AgentHost:
    """Uses the original host for state, translation context and command ownership."""

    def __init__(self, host: GardenPlannerApp) -> None:
        self._host = host
        #: The ONE context every operation body receives, GUI or agent (#813).
        self.op_context = OpContext(host)

    # -- the dispatcher (#813) ----------------------------------------------------
    def dispatch(
        self,
        operation: str,
        params: Mapping[str, Any],
        *,
        bridge: Any | None = None,
        before_run: Callable[[], None] | None = None,
    ) -> Any:
        """Run ``operation`` on the Qt main thread for the server; return its result.

        One hop, with what the operation's spec states: ``timeout_s`` for the wait,
        ``waits_for_sun_map`` to run behind the sun-map export gate (a render or the
        PDF, ``SunExportGate.run_worker``), and ``retry_codes``: a refusal whose
        ``code`` is listed is asked again from THIS worker thread every
        ``AGENT_POLL_S`` for at most ``AGENT_BUILD_WAIT_S`` (the 3D view warming up,
        #736) - short hops, so the GUI thread is never held and no nested event loop
        runs. Called on the main thread itself (a test), the body runs inline once.

        ``bridge`` overrides the app's Agent API bridge (the Garden Assistant owns
        its own), and ``before_run`` runs immediately before the body on the main
        thread - and once on the calling thread before any hop, so a stale call
        refuses without queuing.
        """
        spec = OPERATIONS[operation]
        context = self.op_context
        arguments = dict(params)

        def body() -> Any:
            if before_run is not None:
                before_run()
            # The body runs on the Qt main thread; the flag lets a path resolver
            # refuse a relative/default destination on another computer before it
            # probes it (#1175 review). Reset on the same thread, in finally.
            token = AGENT_CALL.set(True)
            try:
                return spec.fn(context, **arguments)
            finally:
                AGENT_CALL.reset(token)

        host = self._host
        target_bridge = host._agent_bridge if bridge is None else bridge
        if before_run is not None and QThread.currentThread() is not target_bridge.thread():
            before_run()
        if spec.waits_for_sun_map:
            return host._sun_export_gate.run_worker(target_bridge, body)
        if not spec.retry_codes:
            return target_bridge.run_on_main(body, timeout=spec.timeout_s)
        on_main = QThread.currentThread() is target_bridge.thread()
        # Module globals read at call time: tests shorten the wait.
        deadline = time.monotonic() + AGENT_BUILD_WAIT_S
        while True:
            if before_run is not None and not on_main:
                before_run()
            try:
                return target_bridge.run_on_main(body, timeout=spec.timeout_s)
            except Exception as refused:
                if (on_main or getattr(refused, "code", None) not in spec.retry_codes
                        or time.monotonic() >= deadline):
                    raise
            time.sleep(AGENT_POLL_S)

    def call_operation(self, operation: str, /, **params: Any) -> Any:
        """:meth:`dispatch` with a tool handler's named arguments, checked first."""
        return self.dispatch(operation, OPERATIONS[operation].bind(**params))

    def run_operation(self, operation: str, /, **params: Any) -> Any:
        """Run ``operation`` inline on the calling thread (the main thread)."""
        return OPERATIONS[operation].fn(self.op_context, **params)

    def build_dispatcher(
        self,
        *,
        bridge: Any | None = None,
        before_run: Callable[[], None] | None = None,
    ) -> OperationDispatcher:
        """The app's dispatcher, as the embedded MCP server serves it (#813, #826).

        Every tool calls :meth:`call_operation` through it. The app has every
        capability a tool asks about (a 3D view, the plant lists), and the prompt's
        plan date is the operation context's. Integration tests serve this same object,
        so they drive the exact wiring an agent reaches.

        ``bridge`` and ``before_run`` (the Garden Assistant's own bridge and
        plan-generation guard) ride into :meth:`dispatch`; with neither given the
        dispatcher is the unchanged :meth:`call_operation` wiring.
        """
        run: Callable[..., Any]
        if bridge is None and before_run is None:
            run = self.call_operation
        else:
            def _run(operation: str, /, **params: Any) -> Any:
                return self.dispatch(
                    operation,
                    OPERATIONS[operation].bind(**params),
                    bridge=bridge,
                    before_run=before_run,
                )

            run = _run
        return OperationDispatcher(
            run=run,
            capabilities=CAPABILITIES,
            plan_date=lambda: self.op_context.plan_date().isoformat(),
        )

    def _maybe_start_agent_api(self) -> None:
        """Start the Agent API server iff it is enabled in settings."""
        host = self._host
        from open_garden_planner.app.settings import get_settings

        if get_settings().agent_api_enabled:
            host._start_agent_api()

    def _start_agent_api(self) -> None:
        """Start the embedded MCP server, surfacing failures in the status bar."""
        host = self._host
        from open_garden_planner.agent_api import (
            AgentApiServer,
            PortInUseError,
        )
        from open_garden_planner.app.settings import get_settings

        if host._agent_server is not None and host._agent_server.is_running:
            return
        settings = get_settings()
        port = settings.agent_api_port
        providers = self.build_dispatcher()
        writes_enabled = settings.agent_api_writes_enabled
        # Only read (and thus auto-generate) the token when writes are on, so a
        # user who never enables editing never has a token sitting in settings.
        write_token = settings.agent_api_token if writes_enabled else None
        try:
            server = AgentApiServer(
                providers,
                port=port,
                write_token=write_token,
                writes_enabled=writes_enabled,
            )
            server.start()
        except PortInUseError:
            host._agent_server = None
            cast(Any, host.statusBar()).showMessage(
                QCoreApplication.translate("GardenPlannerApp", "Agent API: port {port} is already in use").format(port=port),
                8000,
            )
            return
        except Exception:
            host._agent_server = None
            logger.exception("Agent API failed to start")
            cast(Any, host.statusBar()).showMessage(
                QCoreApplication.translate("GardenPlannerApp", "Agent API failed to start (see log)"), 8000
            )
            return
        host._agent_server = server
        cast(Any, host.statusBar()).showMessage(
            QCoreApplication.translate("GardenPlannerApp", "Agent API running at {url}").format(url=server.url), 5000
        )

    def _stop_agent_api(self) -> None:
        """Stop the embedded MCP server if it is running."""
        host = self._host
        if host._agent_server is not None:
            # Abort any in-flight main-thread hops first so the server thread's
            # tool handler returns at once — otherwise stop()'s join could wait
            # on a queued call the (now tearing-down) main thread won't service.
            host._agent_bridge.abort_pending()
            host._agent_server.stop()
            host._agent_server = None


