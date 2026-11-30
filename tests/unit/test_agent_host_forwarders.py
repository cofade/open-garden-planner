"""Contract tests for the Agent API's forwarding shims (#813, until #826 removes them).

Three layers sit between an MCP tool and an operation body:

1. ``AgentProviders`` fields, built by ``AgentHost._build_agent_providers`` from
   the window's own ``GardenPlannerApp._agent_*`` methods;
2. those window methods, each a one-line delegate to ``AgentHost``;
3. ``AgentHost._agent_*`` (``dispatch``) and ``_do_agent_*`` (``run_operation``),
   each naming one registered operation and passing its arguments by name.

A shim that names a misspelled or unregistered operation, passes a parameter
the operation lacks, drops a required one, or forwards a value under the wrong
name breaks only the one tool that reaches it, and only at call time. These
tests call every shim with a unique sentinel per parameter and check the
operation name and every forwarded value against the registry, so a new shim
or a new provider field is covered the moment it exists: the lists are derived
from the source and from the dataclass, never written out by hand.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import textwrap
from typing import Any

import pytest
from PyQt6.QtCore import QCoreApplication

from open_garden_planner.agent_api import AgentProviders
from open_garden_planner.agent_api.providers import OperationDispatcher
from open_garden_planner.agent_api.server import PortInUseError
from open_garden_planner.app import agent_host as agent_host_module
from open_garden_planner.app.agent_host import AgentHost
from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.operations import OPERATIONS

_RESULT = object()


class _Recorder:
    """Records each call and returns one sentinel result."""

    def __init__(self) -> None:
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((args, kwargs))
        return _RESULT


def _sentinels(func: Any) -> dict[str, object]:
    """One unique sentinel per parameter of ``func`` (``self`` excluded)."""
    return {
        name: object()
        for name, param in inspect.signature(func).parameters.items()
        if name != "self"
        and param.kind not in (param.VAR_POSITIONAL, param.VAR_KEYWORD)
    }


def _call_by_signature(func: Any, values: dict[str, object], *bound: Any) -> Any:
    """Call ``func`` passing positional parameters by position, the rest by name."""
    args: list[Any] = list(bound)
    kwargs: dict[str, Any] = {}
    for name, param in inspect.signature(func).parameters.items():
        if name == "self":
            continue
        if param.kind == param.KEYWORD_ONLY:
            kwargs[name] = values[name]
        else:
            args.append(values[name])
    return func(*args, **kwargs)


def _class_methods(cls: type) -> list[ast.FunctionDef]:
    tree = ast.parse(textwrap.dedent(inspect.getsource(cls)))
    class_def = tree.body[0]
    assert isinstance(class_def, ast.ClassDef)
    return [node for node in class_def.body if isinstance(node, ast.FunctionDef)]


def _single_call(method: ast.FunctionDef) -> ast.Call | None:
    """The call a one-statement body makes (``return f(...)`` or ``f(...)``)."""
    body = [
        node for node in method.body
        if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))
    ]
    if len(body) != 1:
        return None
    statement = body[0]
    value = statement.value if isinstance(statement, ast.Return | ast.Expr) else None
    return value if isinstance(value, ast.Call) else None


def _operation_shims() -> list[tuple[str, str, str]]:
    """``(method, kind, operation)`` for each AgentHost shim, in source order.

    ``kind`` is ``dispatch`` or ``run_operation``. A shim is a one-statement body
    that returns ``cast(..., self.<kind>("<operation>", ...))``.
    """
    shims: list[tuple[str, str, str]] = []
    for method in _class_methods(AgentHost):
        call = _single_call(method)
        if call is None:
            continue
        if isinstance(call.func, ast.Name) and call.func.id == "cast":
            call = call.args[1] if len(call.args) == 2 else None
            if not isinstance(call, ast.Call):
                continue
        func = call.func
        if not (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == "self"
            and func.attr in ("dispatch", "run_operation")
            and call.args
            and isinstance(call.args[0], ast.Constant)
        ):
            continue
        shims.append((method.name, func.attr, call.args[0].value))
    return shims


def _window_delegates() -> list[tuple[str, str, str]]:
    """``(method, via, callee)`` for each one-line window delegate, in source order.

    ``via`` is ``instance`` for ``self._agent_host.<callee>(...)`` and ``class`` for
    a static method's ``AgentHost.<callee>(...)``.
    """
    delegates: list[tuple[str, str, str]] = []
    for method in _class_methods(GardenPlannerApp):
        call = _single_call(method)
        if call is None or not isinstance(call.func, ast.Attribute):
            continue
        owner = call.func.value
        if (
            isinstance(owner, ast.Attribute)
            and owner.attr == "_agent_host"
            and isinstance(owner.value, ast.Name)
            and owner.value.id == "self"
        ):
            delegates.append((method.name, "instance", call.func.attr))
        elif isinstance(owner, ast.Name) and owner.id == "AgentHost":
            delegates.append((method.name, "class", call.func.attr))
    return delegates


OPERATION_SHIMS = _operation_shims()
WINDOW_DELEGATES = _window_delegates()

#: Provider fields that are not a one-operation forwarder, and what they are instead.
NON_FORWARDER_FIELDS = {
    "operations": "the dispatcher itself (tested below)",
    "plan_date": "the plan date as ISO text (tested below)",
}


def _check_operation_call(
    operation: str, params: dict[str, Any], expected: dict[str, object]
) -> None:
    """The operation is registered and receives exactly ``expected``, by name."""
    assert operation in OPERATIONS, f"{operation!r} is not a registered operation"
    spec = OPERATIONS[operation]
    unknown = sorted(set(params) - set(spec.params))
    assert not unknown, f"{operation} has no parameter(s) {unknown}"
    body_params = inspect.signature(spec.fn).parameters
    missing = [
        name for name in spec.params
        if name not in params and body_params[name].default is inspect.Parameter.empty
    ]
    assert not missing, f"{operation} is called without its required {missing}"
    assert params.keys() == expected.keys(), (operation, sorted(params), sorted(expected))
    for name, value in expected.items():
        assert params[name] is value, f"{operation}: {name!r} was not forwarded unchanged"


# -- 3: AgentHost shims ----------------------------------------------------------


def test_the_shim_scan_finds_both_kinds() -> None:
    """The source scan is live: it sees dispatch and run_operation shims."""
    kinds = {kind for _, kind, _ in OPERATION_SHIMS}
    assert kinds == {"dispatch", "run_operation"}
    assert len(OPERATION_SHIMS) >= 60


@pytest.mark.parametrize(
    ("method", "kind", "operation"), OPERATION_SHIMS, ids=[m for m, _, _ in OPERATION_SHIMS]
)
def test_agent_host_shim_forwards_to_its_operation(
    method: str, kind: str, operation: str
) -> None:
    host = AgentHost.__new__(AgentHost)
    recorder = _Recorder()
    setattr(host, kind, recorder)
    func = getattr(AgentHost, method)
    values = _sentinels(func)

    result = _call_by_signature(func, values, host)

    assert result is _RESULT
    assert len(recorder.calls) == 1
    args, kwargs = recorder.calls[0]
    assert args[0] == operation
    if kind == "dispatch":
        assert not kwargs and len(args) == 2
        params = dict(args[1])
    else:
        assert len(args) == 1
        params = kwargs
    _check_operation_call(operation, params, values)


# -- 2: window delegates -----------------------------------------------------------


def test_the_window_scan_finds_the_delegates() -> None:
    assert len(WINDOW_DELEGATES) >= 100
    assert {via for _, via, _ in WINDOW_DELEGATES} == {"instance", "class"}


@pytest.mark.parametrize(
    ("method", "via", "callee"), WINDOW_DELEGATES, ids=[m for m, _, _ in WINDOW_DELEGATES]
)
def test_window_method_delegates_to_its_agent_host_twin(
    method: str, via: str, callee: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each window method calls the AgentHost method of its own name, values unchanged."""
    assert callee == method, f"{method} delegates to AgentHost.{callee}"
    recorder = _Recorder()
    raw = inspect.getattr_static(GardenPlannerApp, method)
    func = getattr(GardenPlannerApp, method)
    values = _sentinels(func)
    # Read the target's signature before a static target is patched out below.
    target = inspect.getattr_static(AgentHost, callee)
    target_func = target.__func__ if isinstance(target, staticmethod) else target
    signature = inspect.signature(target_func)
    leading = () if isinstance(target, staticmethod) else (None,)
    if via == "class":
        assert isinstance(raw, staticmethod)
        monkeypatch.setattr(AgentHost, callee, staticmethod(recorder))
        result = _call_by_signature(func, values)
    else:
        stand_in = type("Window", (), {})()
        stand_in._agent_host = type("Host", (), {callee: staticmethod(recorder)})()
        result = _call_by_signature(func, values, stand_in)

    assert result is _RESULT or (result is None and method == "_agent_refuse_generated_task")
    assert len(recorder.calls) == 1
    args, kwargs = recorder.calls[0]
    bound = signature.bind(*leading, *args, **kwargs).arguments
    bound.pop("self", None)
    assert bound.keys() == values.keys(), (method, sorted(bound), sorted(values))
    for name, value in values.items():
        assert bound[name] is value, f"{method}: {name!r} reached AgentHost.{callee} changed"


# -- 1: the real provider graph ----------------------------------------------------


@pytest.fixture()
def window(qtbot: Any) -> Any:
    get_settings().show_welcome_on_startup = False
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    yield win
    win._stop_agent_api()


def test_every_provider_field_reaches_its_operation(window: Any) -> None:
    """Through the real ``_build_agent_providers``: each field dispatches its namesake.

    Every dataclass field is either a forwarder checked here or named in
    ``NON_FORWARDER_FIELDS``, so a new field cannot escape the check.
    """
    recorder = _Recorder()
    window._agent_host.dispatch = recorder
    providers = window._build_agent_providers()
    assert isinstance(providers, AgentProviders)

    fields = [field.name for field in dataclasses.fields(AgentProviders)]
    forwarders = [name for name in fields if name not in NON_FORWARDER_FIELDS]
    assert set(NON_FORWARDER_FIELDS) <= set(fields)
    failures: list[str] = []
    for name in forwarders:
        provider = getattr(providers, name)
        assert callable(provider), f"providers.{name} is not callable"
        values = _sentinels(provider)
        recorder.calls.clear()
        # The tool handlers call providers by name (see CreateObjectProvider).
        result = provider(**values)
        try:
            assert result is _RESULT, f"{name}: the result was not returned unchanged"
            assert len(recorder.calls) == 1, f"{name}: {len(recorder.calls)} dispatches"
            (operation, params), kwargs = recorder.calls[0]
            assert not kwargs
            assert operation == name, f"providers.{name} dispatches {operation!r}"
            _check_operation_call(operation, dict(params), values)
        except AssertionError as error:
            failures.append(str(error))
    assert not failures, "\n".join(failures)


def test_the_operations_field_is_the_dispatcher(window: Any) -> None:
    recorder = _Recorder()
    window._agent_host.dispatch = recorder
    providers = window._build_agent_providers()
    assert isinstance(providers.operations, OperationDispatcher)
    item_id = object()

    assert providers.call("get_geometry", item_id=item_id) is _RESULT
    assert len(recorder.calls) == 1
    (operation, params), _ = recorder.calls[0]
    assert operation == "get_geometry"
    assert params == {"item_id": item_id} and params["item_id"] is item_id
    with pytest.raises(TypeError):
        providers.call("get_geometry", no_such_parameter=1)


def test_the_plan_date_field_reads_the_operation_context(window: Any) -> None:
    providers = window._build_agent_providers()
    assert providers.plan_date() == window._agent_host.op_context.plan_date().isoformat()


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
    assert isinstance(server.providers, AgentProviders)
    expected = _tr("Agent API running at {url}").format(url=server.url)
    assert window.statusBar().currentMessage() == expected

    window._start_agent_api()  # already running: returns before building anything

    assert len(fake_server.instances) == 1
    assert window._agent_server is server

    window._stop_agent_api()
    assert server.stopped and window._agent_server is None
