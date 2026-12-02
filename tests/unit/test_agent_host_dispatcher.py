"""The app's dispatcher and the Agent API's lifecycle on ``AgentHost`` (#813, #826).

The per-operation shims on ``AgentHost`` and their forwarders on ``GardenPlannerApp``
are gone (#826). What stays:

* :meth:`AgentHost.build_dispatcher`, the dispatcher the embedded server serves: every
  tool call goes through ``AgentHost.call_operation`` (the operation's ``bind`` checks
  the named arguments) to ``AgentHost.dispatch`` (one main-thread hop);
* ``_start_agent_api`` / ``_stop_agent_api`` on the host, forwarded by the window
  together with ``_maybe_start_agent_api`` (the lifecycle the issue keeps).

A source scan keeps the shims gone: no ``AgentHost`` method but the dispatcher's own
``call_operation`` and ``run_operation`` ends, after trivial assignments and imports at
most, in a call into ``dispatch`` / ``run_operation`` / ``call_operation`` /
``OPERATIONS[...].fn`` / an operation (as an attribute or a bare name, through one local
alias), and no ``GardenPlannerApp`` method forwards to the host except the three
lifecycle methods.

The scan's limits, stated plainly: it does not follow a body that branches, loops or
computes before its call, an alias of an alias, a call through ``getattr`` or a helper
function, or a forwarder defined outside these two classes. It is a second net; the
guarantee is the exact-name gate ``tests/unit/test_agent_scaffolding_retired.py``, which
refuses every retired name anywhere in the source tree.
"""

from __future__ import annotations

import ast
import inspect
import textwrap
from typing import Any

import pytest
from PyQt6.QtCore import QCoreApplication

from open_garden_planner.agent_api.providers import CAPABILITIES, OperationDispatcher
from open_garden_planner.agent_api.server import PortInUseError
from open_garden_planner.app import agent_host as agent_host_module
from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.operations import OPERATIONS

_RESULT = object()

#: The window methods that may forward to the host: the server's lifecycle (#826 keeps it).
KEPT_FORWARDERS = frozenset({"_maybe_start_agent_api", "_start_agent_api", "_stop_agent_api"})


class _Recorder:
    """Records each call and returns one sentinel result."""

    def __init__(self) -> None:
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((args, kwargs))
        return _RESULT


def _class_methods(
    source: str, class_name: str
) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    tree = ast.parse(textwrap.dedent(source))
    class_def = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and node.name == class_name
    )
    return [
        node for node in class_def.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    ]


def _is_trivial(node: ast.stmt) -> bool:
    """A statement a forwarder may make before its call: a docstring, an import, or an
    assignment of a name, an attribute or a constant (``host = self._host``)."""
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
        return True
    if isinstance(node, ast.Import | ast.ImportFrom):
        return True
    if isinstance(node, ast.Assign | ast.AnnAssign):
        return isinstance(node.value, ast.Name | ast.Attribute | ast.Constant)
    return False


def _forwarded_call(
    method: ast.FunctionDef | ast.AsyncFunctionDef,
) -> tuple[ast.Call, dict[str, ast.expr]] | None:
    """The call a forwarding body ends with (``return f(...)`` or ``f(...)``, seen through
    a ``cast(..., f(...))``) when every statement before it is trivial, with the body's
    one-level local aliases (``f = undo``, ``h = self._agent_host``); else ``None``."""
    *head, last = method.body
    if not all(_is_trivial(node) for node in head):
        return None
    aliases: dict[str, ast.expr] = {}
    for node in head:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                aliases[target.id] = node.value
    value = last.value if isinstance(last, ast.Return | ast.Expr) else None
    if (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
            and value.func.id == "cast" and len(value.args) == 2):
        value = value.args[1]
    return (value, aliases) if isinstance(value, ast.Call) else None


#: The dispatcher's own entry points: a call into one of them forwards to an operation.
_DISPATCH = ("dispatch", "run_operation", "call_operation")


def _resolve(node: ast.expr, aliases: dict[str, ast.expr]) -> ast.expr:
    """One level of local alias: ``f`` -> what ``f = ...`` assigned."""
    if isinstance(node, ast.Name) and node.id in aliases:
        return aliases[node.id]
    return node


def _callee(call: ast.Call, aliases: dict[str, ast.expr]) -> str:
    """The called name: an attribute's name, a bare name (through one alias), or
    ``dispatch`` for ``OPERATIONS[...].fn(...)``, the registry's own body call."""
    func = _resolve(call.func, aliases)
    if isinstance(func, ast.Attribute):
        owner = func.value
        if (func.attr == "fn" and isinstance(owner, ast.Subscript)
                and isinstance(owner.value, ast.Name) and owner.value.id == "OPERATIONS"):
            return "dispatch"
        return func.attr
    return func.id if isinstance(func, ast.Name) else ""


def _is_agent_host(node: ast.expr, aliases: dict[str, ast.expr]) -> bool:
    node = _resolve(node, aliases)
    return (
        isinstance(node, ast.Attribute) and node.attr == "_agent_host"
        and isinstance(node.value, ast.Name) and node.value.id == "self"
    ) or (isinstance(node, ast.Name) and node.id == "AgentHost")


def host_shims(source: str) -> list[str]:
    """``AgentHost`` methods whose body forwards to ``dispatch``, ``run_operation``,
    ``call_operation``, ``OPERATIONS[...].fn`` or a registered operation's body, as an
    attribute call or a bare name (through one local alias), after trivial assignments
    and imports at most."""
    found: list[str] = []
    for method in _class_methods(source, "AgentHost"):
        forwarded = _forwarded_call(method)
        if forwarded is None:
            continue
        call, aliases = forwarded
        name = _callee(call, aliases)
        if name in _DISPATCH or name in OPERATIONS:
            found.append(method.name)
    return found


def window_forwarders(source: str) -> list[str]:
    """``GardenPlannerApp`` methods whose body, after trivial assignments and imports at
    most, ends by calling ``self._agent_host.<x>(...)`` (also through a local alias of
    ``self._agent_host``), ``AgentHost.<x>(...)`` or the dispatcher's entry points (as an
    attribute or a bare name). A GUI handler that calls an operation function itself with
    the app's context is the intended pattern and is not counted."""
    found: list[str] = []
    for method in _class_methods(source, "GardenPlannerApp"):
        forwarded = _forwarded_call(method)
        if forwarded is None:
            continue
        call, aliases = forwarded
        func = _resolve(call.func, aliases)
        to_host = isinstance(func, ast.Attribute) and _is_agent_host(func.value, aliases)
        if to_host or _callee(call, aliases) in _DISPATCH:
            found.append(method.name)
    return found


# -- the shims stay gone ------------------------------------------------------------


@pytest.mark.guard
def test_no_shim_is_left_on_the_agent_host() -> None:
    """The dispatcher's own entry points are not shims: ``call_operation`` checks the
    arguments and calls ``dispatch``, which does the hop; ``run_operation`` runs a body
    inline for a GUI handler on the main thread."""
    assert host_shims(inspect.getsource(agent_host_module)) == ["call_operation", "run_operation"]


@pytest.mark.guard
def test_the_window_forwards_only_the_server_lifecycle() -> None:
    from open_garden_planner.app import application

    assert set(window_forwarders(inspect.getsource(application))) == KEPT_FORWARDERS


def test_the_shim_scans_are_not_blind() -> None:
    planted_host = (
        "class AgentHost:\n"
        "    def call_operation(self, operation, /, **params):\n"
        "        return self.dispatch(operation, params)\n"
        "    def old_undo(self):\n"
        "        return cast('dict', self.dispatch('undo', {}))\n"
        "    def move(self, **params):\n"
        "        return self.run_operation('move_object', **params)\n"
        "    def snapshot(self):\n"
        "        return snapshot(self.op_context)\n"
        "    def _start_agent_api(self):\n"
        "        host = self._host\n"
        "        host.start()\n"
    )
    assert host_shims(planted_host) == ["call_operation", "old_undo", "move", "snapshot"]
    planted_window = (
        "class GardenPlannerApp:\n"
        "    def _stop_agent_api(self):\n"
        "        return self._agent_host._stop_agent_api()\n"
        "    def renamed_undo(self):\n"
        "        return self._agent_host.run_operation('undo')\n"
        "    @staticmethod\n"
        "    def uuid_of(item):\n"
        "        return AgentHost.item_uuid(item)\n"
        "    def _on_layers_reordered(self, order):\n"
        "        ids = [str(x) for x in order]\n"
        "        reorder_layers(self._agent_host.op_context, layer_ids=ids)\n"
    )
    assert window_forwarders(planted_window) == ["_stop_agent_api", "renamed_undo", "uuid_of"]


def test_the_scans_see_a_multi_statement_forwarder_and_a_bare_name() -> None:
    """A forwarder dressed up with trivial assignments or an import, or calling a bare
    name, is still a forwarder; a body that decides or computes something is not."""
    planted_host = (
        "class AgentHost:\n"
        "    def wrapped(self, item_id):\n"
        "        'Docstring.'\n"
        "        from x import y\n"
        "        ctx = self.op_context\n"
        "        n: int = 3\n"
        "        return move_object(ctx, item_id=item_id, dx=1.0, dy=0.0)\n"
        "    def by_name(self, **params):\n"
        "        return dispatch('undo', params)\n"
        "    def decides(self, item_id):\n"
        "        if item_id:\n"
        "            return self.dispatch('undo', {})\n"
        "        return None\n"
        "    def computes(self, item_id):\n"
        "        ids = [str(item_id)]\n"
        "        return self.dispatch('delete_objects', {'item_ids': ids})\n"
    )
    assert host_shims(planted_host) == ["wrapped", "by_name"]
    planted_window = (
        "class GardenPlannerApp:\n"
        "    def wrapped(self):\n"
        "        host = self._agent_host\n"
        "        return self._agent_host.run_operation('undo')\n"
        "    def by_name(self):\n"
        "        return run_operation('redo')\n"
        "    def handler(self):\n"
        "        ctx = self._agent_host.op_context\n"
        "        clear_recent_plans(ctx)\n"
    )
    assert window_forwarders(planted_window) == ["wrapped", "by_name"]


def test_the_scans_see_the_registry_call_and_one_level_of_alias() -> None:
    """``OPERATIONS[...].fn(...)`` is a dispatch; ``f = undo; return f(ctx)`` and
    ``h = self._agent_host; return h.x()`` are seen through their alias."""
    planted_host = (
        "class AgentHost:\n"
        "    def by_registry(self, **params):\n"
        "        return OPERATIONS['undo'].fn(self.op_context, **params)\n"
        "    def by_alias(self):\n"
        "        f = undo\n"
        "        return f(self.op_context)\n"
        "    def other_registry(self):\n"
        "        return SPECS['undo'].fn(self.op_context)\n"
    )
    assert host_shims(planted_host) == ["by_registry", "by_alias"]
    planted_window = (
        "class GardenPlannerApp:\n"
        "    def by_alias(self):\n"
        "        h = self._agent_host\n"
        "        return h.build_dispatcher()\n"
        "    def other_alias(self):\n"
        "        h = self._view\n"
        "        return h.refresh()\n"
    )
    assert window_forwarders(planted_window) == ["by_alias"]


# -- the real dispatcher -------------------------------------------------------------


@pytest.fixture()
def window(qtbot: Any) -> Any:
    get_settings().show_welcome_on_startup = False
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    yield win
    win._stop_agent_api()


def test_the_dispatcher_routes_a_call_to_dispatch_by_name(window: Any) -> None:
    recorder = _Recorder()
    window._agent_host.dispatch = recorder
    providers = window._agent_host.build_dispatcher()
    assert isinstance(providers, OperationDispatcher)
    item_id = object()

    assert providers.call("get_geometry", item_id=item_id) is _RESULT
    assert len(recorder.calls) == 1
    (operation, params), _ = recorder.calls[0]
    assert operation == "get_geometry"
    assert params == {"item_id": item_id} and params["item_id"] is item_id
    with pytest.raises(TypeError):
        providers.call("get_geometry", no_such_parameter=1)
    assert len(recorder.calls) == 1, "a refused binding never reaches the hop"


def test_the_app_has_every_capability(window: Any) -> None:
    providers = window._agent_host.build_dispatcher()
    assert all(providers.has(name) for name in CAPABILITIES)


def test_the_plan_date_reads_the_operation_context(window: Any) -> None:
    providers = window._agent_host.build_dispatcher()
    assert providers.plan_date is not None
    assert providers.plan_date() == window._agent_host.op_context.plan_date().isoformat()


def test_the_frost_alerts_slot_keeps_a_copy(window: Any) -> None:
    """The calendar's frost alerts reach the operations (``OpContext.frost_alerts``)."""
    alerts = [object()]
    window.calendar_view.frost_alerts_ready.emit(alerts)
    assert window._agent_frost_alerts == alerts
    assert window._agent_frost_alerts is not alerts
    assert window._agent_host.op_context.frost_alerts == alerts
    window.calendar_view.frost_alerts_ready.emit(None)
    assert window._agent_frost_alerts == []
    assert window._agent_host.op_context.frost_alerts is None


# -- _start_agent_api ------------------------------------------------------------------


class _FakeServer:
    """Stands in for AgentApiServer; never binds a port."""

    instances: list[_FakeServer] = []
    error: BaseException | None = None

    def __init__(self, providers: Any, **kwargs: Any) -> None:
        self.providers = providers
        self.kwargs = kwargs
        self.is_running = False
        self.stopped = False
        self.url = "http://127.0.0.1:1/mcp"
        _FakeServer.instances.append(self)

    def start(self) -> None:
        if _FakeServer.error is not None:
            raise _FakeServer.error
        self.is_running = True

    def stop(self) -> None:
        self.stopped = True
        self.is_running = False


@pytest.fixture()
def fake_server(monkeypatch: pytest.MonkeyPatch) -> type[_FakeServer]:
    import open_garden_planner.agent_api as agent_api

    _FakeServer.instances = []
    _FakeServer.error = None
    monkeypatch.setattr(agent_api, "AgentApiServer", _FakeServer)
    return _FakeServer


def _tr(text: str) -> str:
    return QCoreApplication.translate("GardenPlannerApp", text)


def test_start_reports_a_port_in_use(window: Any, fake_server: type[_FakeServer]) -> None:
    port = get_settings().agent_api_port
    fake_server.error = PortInUseError(port)

    window._start_agent_api()

    assert window._agent_server is None
    assert len(fake_server.instances) == 1
    assert fake_server.instances[0].kwargs["port"] == port
    expected = _tr("Agent API: port {port} is already in use").format(port=port)
    assert window.statusBar().currentMessage() == expected


def test_start_logs_any_other_failure(
    window: Any, fake_server: type[_FakeServer], caplog: pytest.LogCaptureFixture
) -> None:
    fake_server.error = RuntimeError("boom")

    with caplog.at_level("ERROR", logger=agent_host_module.logger.name):
        window._start_agent_api()

    assert window._agent_server is None
    assert any(
        record.getMessage() == "Agent API failed to start" and record.exc_info
        for record in caplog.records
    )
    assert window.statusBar().currentMessage() == _tr("Agent API failed to start (see log)")


def test_start_runs_the_server_once(window: Any, fake_server: type[_FakeServer]) -> None:
    window._start_agent_api()

    assert len(fake_server.instances) == 1
    server = fake_server.instances[0]
    assert window._agent_server is server and server.is_running
    assert isinstance(server.providers, OperationDispatcher)
    expected = _tr("Agent API running at {url}").format(url=server.url)
    assert window.statusBar().currentMessage() == expected

    window._start_agent_api()  # already running: returns before building anything

    assert len(fake_server.instances) == 1
    assert window._agent_server is server

    window._stop_agent_api()
    assert server.stopped and window._agent_server is None
