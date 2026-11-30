"""``AgentProviders.call``: the one way a tool handler reaches its operation (#813).

With the app's ``OperationDispatcher`` the call goes to the operation by name; a bundle
built by hand (tests, ``--selftest``) answers from its own fields, and only a read of a
static, Qt-free table answers without a field (``STATIC_READS``).
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

from open_garden_planner.agent_api import providers as providers_module
from open_garden_planner.agent_api.providers import (
    STATIC_READS,
    AgentProviders,
    OperationDispatcher,
)
from open_garden_planner.core.agent.creates import list_creatable_types


def _bundle(**overrides: Any) -> AgentProviders:
    fields = dict.fromkeys(AgentProviders.__dataclass_fields__)
    fields.update(overrides)
    return AgentProviders(**fields)


def test_the_static_reads_stay_one_qt_free_table() -> None:
    """Only a read of a static table may answer without the dispatcher or a field."""
    assert {"list_creatable_types": list_creatable_types} == STATIC_READS
    assert STATIC_READS["list_creatable_types"].__module__ == (
        "open_garden_planner.core.agent.creates")


def test_a_bundle_without_the_dispatcher_answers_list_creatable_types() -> None:
    bundle = _bundle()
    assert bundle.call("list_creatable_types") == list_creatable_types()


def test_the_dispatcher_runs_list_creatable_types_when_it_is_set() -> None:
    seen: list[tuple[str, dict[str, Any]]] = []

    def run(name: str, **params: Any) -> str:
        seen.append((name, params))
        return "dispatched"

    bundle = _bundle(operations=OperationDispatcher(run=run))
    assert bundle.call("list_creatable_types") == "dispatched"
    assert seen == [("list_creatable_types", {})]


def test_an_unknown_name_without_the_dispatcher_is_refused() -> None:
    with pytest.raises(LookupError, match="'no_such_operation'"):
        _bundle().call("no_such_operation")


def test_the_operation_body_returns_the_same_roster() -> None:
    """The tool's operation and the bundle fallback read the same table."""
    import open_garden_planner.app.agent_host  # noqa: F401  (registers every operation)
    from open_garden_planner.core.operations import OPERATIONS

    spec = OPERATIONS["list_creatable_types"]
    assert (spec.effect, spec.gate, spec.undo) == ("read", "open", "not_undoable")
    assert spec.fn(object()) == list_creatable_types()
    assert providers_module.STATIC_READS is STATIC_READS


# -- arguments by name only (#813 review) ----------------------------------------------
TOOLS = Path(providers_module.__file__).parent / "tools"


def provider_calls(source: str) -> list[ast.Call]:
    """Every ``providers.call(...)`` in ``source``."""
    return [node for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "call" and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "providers"]


def call_problems(source: str, params: dict[str, tuple[str, ...]]) -> list[str]:
    """What is wrong with each ``providers.call``: a positional value, an unknown name."""
    problems: list[str] = []
    for node in provider_calls(source):
        first = node.args[0] if node.args else None
        if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
            problems.append(f"line {node.lineno}: the operation name is not a literal")
            continue
        name = first.value
        if name not in params:
            problems.append(f"line {node.lineno}: no operation {name!r}")
            continue
        if len(node.args) > 1:
            problems.append(f"line {node.lineno}: {name} gets a positional argument")
        for keyword in node.keywords:
            if keyword.arg is None or keyword.arg not in params[name]:
                problems.append(f"line {node.lineno}: {name} has no parameter {keyword.arg!r}")
    return problems


def _operation_params() -> dict[str, tuple[str, ...]]:
    import open_garden_planner.app.agent_host  # noqa: F401  (registers every operation)
    from open_garden_planner.core.operations import OPERATIONS

    return {name: spec.params for name, spec in OPERATIONS.items()}


@pytest.mark.guard
@pytest.mark.parametrize("path", sorted(TOOLS.glob("*.py")), ids=lambda p: p.name)
def test_every_handler_passes_its_operation_named_arguments(path: Path) -> None:
    assert call_problems(path.read_text(encoding="utf-8"), _operation_params()) == []


@pytest.mark.guard
def test_the_handler_scan_is_not_blind() -> None:
    params = {"export_csv": ("kind", "file_path")}
    planted = (
        'providers.call("export_csv", file_path, kind)\n'
        'providers.call("export_csv", kind=kind, path=file_path)\n'
        'providers.call("export_cvs", kind=kind)\n'
    )
    assert call_problems(planted, params) == [
        "line 1: export_csv gets a positional argument",
        "line 2: export_csv has no parameter 'path'",
        "line 3: no operation 'export_cvs'",
    ]
    assert len(provider_calls(TOOLS.joinpath("files.py").read_text(encoding="utf-8"))) >= 6


def test_bind_refuses_a_positional_argument_and_an_unknown_name() -> None:
    import open_garden_planner.app.agent_host  # noqa: F401
    from open_garden_planner.core.operations import OPERATIONS

    spec = OPERATIONS["export_csv"]
    with pytest.raises(TypeError, match="by name"):
        spec.bind("harvest", None)
    with pytest.raises(TypeError, match="no parameter 'path'"):
        spec.bind(kind="harvest", path=None)
    assert spec.bind(kind="harvest", file_path=None) == {"kind": "harvest", "file_path": None}


def test_call_refuses_a_positional_argument() -> None:
    with pytest.raises(TypeError):
        _bundle().call("list_creatable_types", "positional")  # type: ignore[call-arg]
