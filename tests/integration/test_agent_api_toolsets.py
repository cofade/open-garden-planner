"""The ``?toolsets=`` visibility filter, end to end through a real MCP client (#812).

A client may add ``toolsets=core,garden`` to its connect URL to see fewer tools. It is a
visibility filter only (ADR-084): a tool that is not listed can still be called, and the
write-token check is the same as without the parameter. These tests start a real server
on an OS-assigned port and connect the SDK's own streamable-HTTP client to it.
"""

from __future__ import annotations

import asyncio
import dataclasses
import threading
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from open_garden_planner.agent_api import AgentProviders
from open_garden_planner.agent_api.server import build_server
from tests.agent_api_helpers import start_server

_TOKEN = "toolsets-test-token"

Body = Callable[[Any, dict[str, Any]], Awaitable[None]]


def _providers(calls: list[str]) -> AgentProviders:
    def _never(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("this provider must not run in a toolset test")

    def _companions(*_a: Any, **_k: Any) -> list[dict[str, Any]]:
        calls.append("suggest_companions")
        return []

    def _undo() -> dict[str, Any]:
        calls.append("undo")
        return {"action": "undo", "command_description": "Move", "can_undo": False,
                "can_redo": True}

    inert = AgentProviders(**{f.name: _never for f in dataclasses.fields(AgentProviders)})
    return dataclasses.replace(inert, suggest_companions=_companions, undo=_undo)


def _toolset_of() -> dict[str, str | None]:
    """Tool name -> toolset, from the record ``build_server()`` keeps (writes on)."""
    mcp = build_server(_providers([]), writes_enabled=True, write_token=_TOKEN)
    return {x.name: x.toolset for x in mcp.registrations if x.kind == "tool"}


def _drive(url: str, body: Body, out: dict[str, Any]) -> None:
    async def run() -> None:
        from mcp import ClientSession

        try:  # SDK renamed it; fall back for the pinned floor (mcp>=1.12)
            from mcp.client.streamable_http import (
                streamable_http_client as http_client,
            )
        except ImportError:
            from mcp.client.streamable_http import (
                streamablehttp_client as http_client,
            )

        async with (
            http_client(url) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            await body(session, out)

    try:
        asyncio.run(run())
    except Exception as exc:  # surfaced by _run's assertion
        out["error"] = exc
    finally:
        out["done"] = True


def _run(url: str, body: Body, qtbot: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    threading.Thread(target=_drive, args=(url, body, out), name="mcp-toolsets-client").start()
    qtbot.waitUntil(lambda: out.get("done", False), timeout=15000)
    assert out.get("error") is None, out.get("error")
    return out


async def _list(session: Any, out: dict[str, Any]) -> None:
    out["names"] = {t.name for t in (await session.list_tools()).tools}


@pytest.fixture()
def served(qtbot: Any) -> Any:
    calls: list[str] = []
    server, _ = start_server(_providers(calls), write_token=_TOKEN, writes_enabled=True)
    try:
        yield server, calls
    finally:
        server.stop()


def test_no_parameter_lists_every_tool(served: Any, qtbot: Any) -> None:
    server, _calls = served
    out = _run(f"{server.url}?token={_TOKEN}", _list, qtbot)
    assert out["names"] == set(_toolset_of())
    assert len(out["names"]) == 59  # reorder_layers joined in #813


def test_core_lists_only_core_tools(served: Any, qtbot: Any) -> None:
    server, _calls = served
    core = {name for name, toolset in _toolset_of().items() if toolset == "core"}
    out = _run(f"{server.url}?token={_TOKEN}&toolsets=core", _list, qtbot)
    assert out["names"] == core
    assert {"get_plan_summary", "move_object", "undo"} <= out["names"]
    assert "suggest_companions" not in out["names"]  # garden
    assert "get_geometry" not in out["names"]  # cad


def test_several_toolsets_and_unknown_names(served: Any, qtbot: Any) -> None:
    server, _calls = served
    toolset_of = _toolset_of()
    out = _run(f"{server.url}?toolsets=garden,%20cad,bogus", _list, qtbot)
    assert out["names"] == {n for n, t in toolset_of.items() if t in {"garden", "cad"}}
    # No known name at all: every tool is listed, rather than none.
    out = _run(f"{server.url}?toolsets=bogus,nothing", _list, qtbot)
    assert out["names"] == set(toolset_of)


def test_a_hidden_tool_is_still_callable(served: Any, qtbot: Any) -> None:
    server, calls = served

    async def body(session: Any, out: dict[str, Any]) -> None:
        await _list(session, out)
        out["call"] = await session.call_tool("suggest_companions", {"species_key": "Tomato"})
        # Hidden does not mean unchecked: a malformed call is still refused.
        out["bad"] = await session.call_tool("suggest_companions", {"species_key": [1]})

    out = _run(f"{server.url}?toolsets=core", body, qtbot)
    assert "suggest_companions" not in out["names"]
    assert out["call"].isError is False, out["call"].content
    assert out["call"].structuredContent == {"result": []}
    assert out["bad"].isError is True
    assert calls == ["suggest_companions"]


def test_the_write_token_check_is_unaffected(served: Any, qtbot: Any) -> None:
    server, calls = served

    async def body(session: Any, out: dict[str, Any]) -> None:
        out["call"] = await session.call_tool("undo", {})

    refused = _run(f"{server.url}?toolsets=core&token=wrong", body, qtbot)
    assert refused["call"].isError is True
    assert "write token" in str(refused["call"].content)
    assert calls == []

    # undo is a core tool, hidden under ?toolsets=garden, and still needs and takes
    # the token exactly as without the parameter.
    accepted = _run(f"{server.url}?toolsets=garden&token={_TOKEN}", body, qtbot)
    assert accepted["call"].isError is False, accepted["call"].content
    assert accepted["call"].structuredContent["action"] == "undo"
    assert calls == ["undo"]
