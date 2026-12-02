"""``stub_dispatcher``: a server's dispatcher that answers only the operations named (#826).

``--selftest``, the surface snapshot and the tests that serve a stand-in plan build
their server from it; the app builds its own (``AgentHost.build_dispatcher``).
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from open_garden_planner.agent_api.providers import (
    OperationDispatcher,
    StubDispatcherRefusal,
    stub_dispatcher,
)
from open_garden_planner.agent_api.server import build_server

# The operation registry the names are checked against (the app's operation modules).
from tests import operation_calls as _registry  # noqa: F401


def test_an_operation_not_named_is_refused_with_the_names_it_answers() -> None:
    stub = stub_dispatcher(snapshot=lambda: {"objects": []})
    with pytest.raises(StubDispatcherRefusal, match=r"refuses 'move_object'.*snapshot"):
        stub.call("move_object", item_id="x", dx=1.0, dy=0.0)


def test_with_no_answers_every_operation_is_refused() -> None:
    stub = stub_dispatcher()
    for name in ("snapshot", "undo", "list_creatable_types", "render_3d"):
        with pytest.raises(StubDispatcherRefusal, match="answers only no operation"):
            stub.call(name)


def test_a_named_operation_receives_the_named_arguments() -> None:
    seen: list[dict[str, Any]] = []

    def move(**params: Any) -> dict[str, Any]:
        seen.append(params)
        return {"action": "move"}

    stub = stub_dispatcher(move_object=move)
    assert stub.call("move_object", item_id="a", dx=1.0, dy=-2.0) == {"action": "move"}
    assert seen == [{"item_id": "a", "dx": 1.0, "dy": -2.0}]


def test_the_capabilities_read_as_absent_unless_named() -> None:
    bare = stub_dispatcher()
    assert not bare.has("render_3d")
    assert not bare.has("get_plant_lists")
    assert bare.plan_date is None

    def render_3d(**_params: Any) -> dict[str, Any]:
        return {"rendered": True}

    named = stub_dispatcher(
        render_3d=render_3d, get_plant_lists=lambda: [], plan_date=lambda: "2026-05-01"
    )
    assert named.has("render_3d")
    assert named.has("get_plant_lists")
    assert named.plan_date is not None
    assert named.plan_date() == "2026-05-01"
    assert named.call("get_plant_lists") == []
    assert named.call("render_3d", camera=None, size=(1, 1)) == {"rendered": True}
    with pytest.raises(StubDispatcherRefusal, match="refuses 'plan_date'"):
        named.call("plan_date")   # the date is no operation


def test_an_unknown_capability_is_refused() -> None:
    """A misspelt capability would otherwise read as absent for ever."""
    with pytest.raises(ValueError, match="Unknown dispatcher capability"):
        stub_dispatcher().has("render3d")
    with pytest.raises(ValueError, match="Unknown dispatcher capabilities"):
        OperationDispatcher(run=lambda *_a, **_k: None, capabilities=frozenset({"3d"}))


def test_a_server_built_on_it_registers_every_tool_and_refuses_a_call() -> None:
    """The selftest's construction: every tool registered, none of them runs."""
    mcp = build_server(stub_dispatcher(), writes_enabled=True, write_token="tok")
    names = {t.name for t in asyncio.run(mcp.list_tools())}
    assert {"list_layers", "move_object", "undo"} <= names
    with pytest.raises(Exception, match="refuses 'snapshot'"):
        asyncio.run(mcp.call_tool("list_layers", {}))


def test_a_name_that_is_no_operation_is_refused_at_once() -> None:
    """A misspelt answer would otherwise never run, and the test would pass on the
    refusal instead of the answer."""
    with pytest.raises(LookupError, match="'move_objekt' is not a registered operation"):
        stub_dispatcher(move_objekt=lambda **_k: {})
    stub_dispatcher(move_object=lambda **_k: {}, plan_date=lambda: "2026-05-01")
