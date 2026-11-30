"""``AgentProviders.call``: the one way a tool handler reaches its operation (#813).

With the app's ``OperationDispatcher`` the call goes to the operation by name; a bundle
built by hand (tests, ``--selftest``) answers from its own fields, and only a read of a
static, Qt-free table answers without a field (``STATIC_READS``).
"""

from __future__ import annotations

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
