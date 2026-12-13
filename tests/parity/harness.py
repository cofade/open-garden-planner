"""The parity scenario harness (gate G5, #814, ADR-084).

One real ``GardenPlannerApp``, its production provider graph served by a real
``AgentApiServer`` with writes on and a token, and one real MCP client session that
lives for the whole harness: every scenario's calls go over the same streamable-HTTP
transport an AI assistant uses. The client runs its own asyncio loop in one thread;
the test's main thread pumps the Qt event loop while a call is in flight, because
every operation hops to the main thread (``MainThreadBridge``).

**The generic assertions are the harness's, not the scenario author's.** For each
call, the harness reads the operations the tool dispatched (it wraps the app's
``AgentHost.dispatch``) and the Command classes that landed on the undo stack (it
wraps ``CommandManager.execute`` and ``register_applied`` on the live manager and
looks inside ``CompoundCommand``), then:

- an operation declared ``one_step``: exactly one push and the undo depth grew by
  exactly 1; the document, marked clean just before the call, is dirty after it;
  one undo makes the plan equal the plan before the call
  (``ProjectManager.snapshot_dict``); one redo makes it equal the plan after the call;
- an operation declared ``not_undoable``: no command was pushed (a read also leaves
  the plan and the undo depth unchanged);
- every declared refusal: the call fails with the declared text, and the plan, the
  undo and redo stacks (compared command by command) and the stack pushes are
  unchanged. A refusal marked ``redo=True`` runs with one step on the redo stack.

``tests/parity/test_harness_self.py`` breaks a real operation once per assertion and
proves the harness fails with the expected text.

**Why one app per domain test, not per pytest session.** ``tests/conftest.py``'s
autouse ``_reclaim_widgets`` deletes every top-level widget after each test and
``_reset_app_settings`` replaces the settings singleton; under ``--dist worksteal``
other tests share the worker between two parity tests, and
``tests/integration/conftest.py`` warns about a server thread that outlives a test.
A session-long app would therefore be destroyed or reported mid-run. Each domain
test builds one harness and runs all of its domain's scenarios as subtests, so the
build cost is paid once per domain and nothing outlives the test.

PF-TST-43: the client thread is always joined, the session closed first and the
server stopped after, inside ``finally``.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import hashlib
import json
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication

TOKEN = "parity-write-token-814"
#: How long one MCP call may take, pumping Qt meanwhile (the 3D view's warm-up
#: retry and the PDF export are the slow ones).
CALL_TIMEOUT_S = 60.0
#: Keys of ``snapshot_dict`` that legitimately differ between the plan before a call
#: and the plan after its undo, each with the reason. Nothing else is ignored.
VOLATILE_KEYS: dict[tuple[str, ...], str] = {
    ("agent_meta", "is_dirty"): (
        "the dirty flag is document state, not plan content: an undo after a change "
        "leaves the document dirty, exactly as in the GUI"
    ),
    ("metadata", "modified"): (
        "snapshot_dict stamps the time it was taken, so two reads never agree on it"
    ),
    ("agent_meta", "as_of_date"): (
        "the shared plan clock is view state (ADR-053): set_sun_clock changes the date, "
        "and the garden content is unchanged"
    ),
    ("agent_meta", "active_layer_id"): (
        "the active layer is a view choice persisted so a plan reopens on it; no object "
        "moved or changed"
    ),
}
OBSERVED_PATH = Path(__file__).with_name("observed_commands.json")


# ------------------------------------------------------------------ the pump


#: The longest the pump blocks in Qt's event wait with nothing to do. Every awaited
#: change but one announces itself (:func:`wake_pump`, or the bridge's queued call);
#: a client thread that has ended is seen at this tick.
IDLE_WAKE_MS = 20


def wake_pump() -> None:
    """Wake a :func:`pump_until` blocked in Qt's event wait; safe from any thread."""
    app = QCoreApplication.instance()
    if app is not None:
        QCoreApplication.postEvent(app, QEvent(QEvent.Type.User))


def pump_until(predicate: Callable[[], bool], timeout: float, what: str) -> None:
    """Process Qt events until ``predicate()`` holds; fail after ``timeout`` seconds.

    The main thread blocks in Qt's event wait instead of polling: the bridge's queued
    call, :func:`wake_pump` or the idle tick wakes it. The former ``sleep(0.001)`` poll
    woke the main thread about every 3 ms (Windows) to take the interpreter lock from
    the server and client threads; one read call measured 14.6 ms with it, 12.8 ms
    without (50 calls, twice each, dev box).
    """
    app = QApplication.instance()
    assert app is not None
    deadline = time.monotonic() + timeout
    tick = QTimer()
    tick.setInterval(IDLE_WAKE_MS)
    tick.start()
    try:
        while not predicate():
            if time.monotonic() > deadline:
                raise AssertionError(f"timed out after {timeout:.0f} s waiting for {what}")
            app.processEvents(QEventLoop.ProcessEventsFlag.WaitForMoreEvents)
    finally:
        tick.stop()


# ---------------------------------------------------------------- the client


class McpClient:
    """One MCP client session in one thread, for the life of the harness."""

    def __init__(self, url: str, token: str) -> None:
        self._url = url
        self._token = token
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop: asyncio.Event | None = None
        self._session: Any = None
        self._ready = threading.Event()
        self._error: BaseException | None = None
        self._thread = threading.Thread(target=self._main, name="parity-mcp-client")

    def start(self) -> None:
        self._thread.start()
        pump_until(self._ready.is_set, 30.0, "the MCP client session")
        if self._error is not None:
            raise AssertionError(f"the MCP client did not connect: {self._error!r}")

    def _main(self) -> None:
        try:
            asyncio.run(self._run())
        except BaseException as exc:  # reported on the main thread
            self._error = exc
        finally:
            self._ready.set()
            wake_pump()

    async def _run(self) -> None:
        import httpx
        from mcp import ClientSession
        from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        headers = {"Authorization": f"Bearer {self._token}"}
        # The SDK's own factory and the timeouts the deprecated streamablehttp_client
        # used (30 s, 300 s to read); a bare httpx client's 5 s would cut off the PDF.
        http = create_mcp_http_client(headers=headers, timeout=httpx.Timeout(30.0, read=300.0))
        async with (
            http,
            streamable_http_client(self._url, http_client=http) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            self._session = session
            self._ready.set()
            wake_pump()
            await self._stop.wait()

    def _submit(self, coro: Any) -> Any:
        assert self._loop is not None and self._session is not None, "client not started"
        future: concurrent.futures.Future[Any] = asyncio.run_coroutine_threadsafe(
            coro, self._loop
        )
        future.add_done_callback(lambda _done: wake_pump())
        pump_until(future.done, CALL_TIMEOUT_S, "the MCP call")
        return future.result()

    def call_tool(self, name: str, arguments: Mapping[str, Any]) -> Any:
        return self._submit(self._session.call_tool(name, dict(arguments)))

    def tool_names(self) -> set[str]:
        listed = self._submit(self._session.list_tools())
        return {tool.name for tool in listed.tools}

    def close(self) -> None:
        if self._loop is not None and self._stop is not None and self._thread.is_alive():
            self._loop.call_soon_threadsafe(self._stop.set)
        if self._thread.ident is not None:
            pump_until(lambda: not self._thread.is_alive(), 30.0, "the MCP client to close")
            self._thread.join(5.0)


# ---------------------------------------------------------------- the result


@dataclass
class Result:
    """One tool call: its outcome, what it dispatched and what it pushed."""

    tool: str
    is_error: bool
    text: str
    data: Any
    operations: list[str]
    commands: list[str]
    pushes: int

    def value(self) -> Any:
        """The structured result; a list-returning tool's list is unwrapped."""
        if isinstance(self.data, dict) and set(self.data) == {"result"}:
            return self.data["result"]
        return self.data


def command_names(command: Any) -> list[str]:
    """The class names of ``command`` and of every command inside a compound."""
    names = [type(command).__name__]
    for inner in getattr(command, "commands", ()) or ():
        names += command_names(inner)
    return names


def plan_diff(before: Any, after: Any, path: str = "", limit: int = 12) -> list[str]:
    """The JSON paths at which two snapshots differ (at most ``limit``)."""
    out: list[str] = []

    def walk(a: Any, b: Any, at: str) -> None:
        if len(out) >= limit:
            return
        if isinstance(a, dict) and isinstance(b, dict):
            for key in sorted(set(a) | set(b), key=str):
                if key not in a or key not in b:
                    out.append(f"{at}/{key}: {'missing before' if key not in a else 'missing after'}")
                else:
                    walk(a[key], b[key], f"{at}/{key}")
        elif isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                out.append(f"{at}: {len(a)} entries, then {len(b)}")
            for index, (x, y) in enumerate(zip(a, b, strict=False)):
                walk(x, y, f"{at}[{index}]")
        elif a != b:
            out.append(f"{at}: {json.dumps(a, default=str)[:80]} -> {json.dumps(b, default=str)[:80]}")

    walk(before, after, path)
    return out


# --------------------------------------------------------------- the harness


@dataclass
class Harness:
    app: Any
    server: Any
    client: McpClient
    files: Path
    _dispatched: list[str] = field(default_factory=list)
    #: The test's ``monkeypatch``: a scenario that needs a seam (the printer, #823) patches
    #: through it, so the patch is undone with the test.
    monkeypatch: Any = None

    # -- the plan ------------------------------------------------------------
    @property
    def view(self) -> Any:
        return self.app.canvas_view

    @property
    def scene(self) -> Any:
        return self.app.canvas_scene

    @property
    def commands(self) -> Any:
        return self.app.canvas_view.command_manager

    @property
    def project(self) -> Any:
        return self.app._project_manager

    def plan(self) -> dict[str, Any]:
        """The plan as ``ProjectManager.snapshot_dict`` reports it, volatile keys removed."""
        snapshot = json.loads(
            json.dumps(self.project.snapshot_dict(self.scene), default=str, sort_keys=True)
        )
        for path in VOLATILE_KEYS:
            node = snapshot
            for key in path[:-1]:
                node = node.get(key, {})
            node.pop(path[-1], None)
        return snapshot

    def raw_plan_hash(self) -> str:
        """A hash of the plan the ``garden://plan/raw`` resource reports (#1177 P2 #8).

        The volatile keys ``plan()`` removes are left out: a view operation may update
        the selection or a stored UI hint, and those are not plan data.
        """
        raw = json.dumps(self.plan(), default=str, sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def app_data_hash(self) -> str:
        """A hash of the app-wide library files this harness isolated (#1177 P2 #8)."""
        root = self.files / "app-data"
        digest = hashlib.sha256()
        for folder in (root, root / "guilds"):
            for path in sorted(folder.glob("*.json")):
                digest.update(path.relative_to(root).as_posix().encode("utf-8"))
                digest.update(path.read_bytes())
        return digest.hexdigest()

    def settings_hash(self) -> str:
        """A hash of every stored setting value (#1177 P2 #8)."""
        from open_garden_planner.app.settings import get_settings

        settings = get_settings()._settings  # the one QSettings chokepoint (ADR-041)
        values = sorted((key, str(settings.value(key))) for key in settings.allKeys())
        return hashlib.sha256(json.dumps(values).encode("utf-8")).hexdigest()

    def depth(self) -> int:
        return int(self.commands.undo_depth)

    def stacks(self) -> tuple[list[int], list[int]]:
        """The undo and redo stacks, as the identities of the commands on them."""
        manager = self.commands
        return [id(c) for c in manager._undo_stack], [id(c) for c in manager._redo_stack]

    def seed_redo(self) -> None:
        """Leave one step on the redo stack (a layer created and undone): the plan is
        as before, and a refusal that clears the redo stack is then visible."""
        self.setup("create_layer", {"name": "Redo seed"})
        self.commands.undo()
        assert self.commands.redo_depth == 1

    def reset(self) -> None:
        """A fresh plan through the ``new_plan`` operation; selection, tool and stacks cleared."""
        from open_garden_planner.core.operations import OPERATIONS
        from open_garden_planner.core.tools.base_tool import ToolType

        OPERATIONS["new_plan"].fn(self.app._agent_host.op_context, force=True)
        self.scene.clearSelection()
        self.view.set_active_tool(ToolType.SELECT)
        self.commands.clear()
        QApplication.processEvents()
        assert self.depth() == 0 and self.commands.redo_depth == 0
        # save_plan and open_plan set a file; the next scenario must start untitled and clean.
        assert self.project.current_file is None, self.project.current_file
        assert not self.project.is_dirty

    # -- calls ---------------------------------------------------------------
    @contextlib.contextmanager
    def _recording(self) -> Iterator[tuple[list[str], list[int]]]:
        manager = self.commands
        names: list[str] = []
        pushes = [0]
        original_execute = manager.execute
        original_register = manager.register_applied

        def record(command: Any) -> None:
            if not getattr(command, "is_noop", False):
                names.extend(command_names(command))
                pushes[0] += 1

        def execute(command: Any) -> None:
            record(command)
            original_execute(command)

        def register_applied(command: Any) -> None:
            record(command)
            original_register(command)

        manager.execute = execute
        manager.register_applied = register_applied
        self._dispatched.clear()
        try:
            yield names, pushes
        finally:
            del manager.execute
            del manager.register_applied

    def call(self, tool: str, arguments: Mapping[str, Any] | None = None) -> Result:
        """Call ``tool`` over MCP and record what it dispatched and pushed."""
        with self._recording() as (names, pushes):
            outcome = self.client.call_tool(tool, arguments or {})
        text = "\n".join(
            getattr(part, "text", "") for part in (outcome.content or []) if hasattr(part, "text")
        )
        return Result(
            tool=tool,
            is_error=bool(outcome.isError),
            text=text,
            data=outcome.structuredContent,
            operations=list(self._dispatched),
            commands=names,
            pushes=pushes[0],
        )

    def setup(self, tool: str, arguments: Mapping[str, Any] | None = None) -> Any:
        """A set-up call: it must succeed; its structured value is returned."""
        result = self.call(tool, arguments)
        assert not result.is_error, f"set-up call {tool}({arguments}) failed: {result.text}"
        return result.value()


@contextlib.contextmanager
def harness(qtbot: Any, monkeypatch: Any, files: Path) -> Iterator[Harness]:
    """Build the app, the server with writes on and the client; tear all down after.

    The "discard unsaved changes?" question is answered through ``monkeypatch`` so
    the answer still holds while pytest-qt closes the window after the test (a
    restored ``QMessageBox.question`` there opens a modal that never returns
    under the offscreen platform), and the plan is left clean as well."""
    from PyQt6.QtWidgets import QMessageBox

    from open_garden_planner.app.application import GardenPlannerApp
    from open_garden_planner.app.settings import get_settings
    from tests.agent_api_helpers import start_server
    from tests.library_helpers import isolate_app_libraries

    # The plant lists, the seed inventory, the custom plants and the guild templates are
    # app-wide singletons: the scenarios of #822 write them, so they live under ``files``.
    isolate_app_libraries(files / "app-data", monkeypatch)
    get_settings().show_welcome_on_startup = False
    app = GardenPlannerApp()
    qtbot.addWidget(app)
    app.canvas_view.set_snap_enabled(False)
    host = app._agent_host
    dispatched: list[str] = []
    original_dispatch = host.dispatch

    def dispatch(operation: str, params: Mapping[str, Any]) -> Any:
        dispatched.append(operation)
        return original_dispatch(operation, params)

    # An instance attribute: call_operation and every provider look it up per call.
    host.dispatch = dispatch
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Discard
    )
    server = client = None
    try:
        server, _port = start_server(
            app._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True
        )
        client = McpClient(server.url, TOKEN)
        client.start()
        h = Harness(app, server, client, files, dispatched, monkeypatch)
        try:
            yield h
        finally:
            # Leave the document clean whatever happened, so closing the window after
            # the test never asks a question (the monkeypatched answer is the backstop).
            with contextlib.suppress(Exception):
                h.reset()
    finally:
        if client is not None:
            client.close()
        if server is not None:
            server.stop()
        app._stop_agent_api()
