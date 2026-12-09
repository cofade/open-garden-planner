"""The ``?toolsets=`` visibility filter, end to end through a real MCP client (#812).

A client may add ``toolsets=core,garden`` to its connect URL to see fewer tools. It is a
visibility filter only (ADR-084): a tool that is not listed can still be called, and the
write-token check is the same as without the parameter. These tests start a real server
on an OS-assigned port and connect the SDK's own streamable-HTTP client to it.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from open_garden_planner.agent_api.providers import stub_dispatcher
from open_garden_planner.agent_api.server import build_server
from tests.agent_api_helpers import start_server

_TOKEN = "toolsets-test-token"

Body = Callable[[Any, dict[str, Any]], Awaitable[None]]


def _providers(calls: list[str]) -> Any:
    def _companions(*_a: Any, **_k: Any) -> list[dict[str, Any]]:
        calls.append("suggest_companions")
        return []

    def _undo() -> dict[str, Any]:
        calls.append("undo")
        return {"action": "undo", "command_description": "Move", "can_undo": False,
                "can_redo": True}

    return stub_dispatcher(suggest_companions=_companions, undo=_undo)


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
    assert len(out["names"]) == 232  # reorder_layers (#813), five property tools (#816), ten #1043 tools, seven #817 tools, twelve #832 tools, twelve #818 tools, seven #819 tools, fifteen #820 tools, two #1169 lab-soil tools, the #1190 lab-to-kit conversion, nine #821 tools, fifteen #833 tools, twenty-two #822 tools, eleven #823 tools, five #834 tools, nine #824 tools, eleven #835 tools, two #826 north tools, four #826 camera-tour tools, two #826 reference-point tools, one #826 plant-grid tool, one #826 group-B set_objects_layer tool, two #1141 read tools, move_background_image (#1170), one #1168 custom-species tool, and the four georeference tools of #1041 (get, set, clear, calibrate), and the two plant-recipe tools of #1040 (list_plant_archetypes, set_plant_recipe)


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


def test_a_filtered_client_does_not_switch_off_validation_for_an_unfiltered_one(
    served: Any, qtbot: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """The SDK keeps ONE tool cache per server and refills it on every ``tools/list``
    (``lowlevel/server.py``), so after a ``?toolsets=core`` client lists, the cache
    holds core tools only. The unfiltered client's call to a tool the filter hid is a
    cache miss, which re-lists in the CALLER's own context and so finds the tool: its
    result is still checked against the output schema. The SDK's own marker of a
    call that skips that check is the warning "not listed, no validation will be
    performed"; the filtered client's call logs it, the unfiltered one's must not
    (PF-API-25). The unfiltered client lists first, so a stale full cache could not be
    what rescues its call.

    This test depends on the warning text and the logger name of ``mcp`` 1.30
    (``mcp.server.lowlevel.server``, "not listed, no validation will be performed"):
    a later SDK that rewords or moves the warning makes the counts below read 0, and
    the marker is then what to update, not the server."""
    server, calls = served
    marker = "not listed, no validation will be performed"

    def unlisted_warnings() -> int:
        return sum(1 for r in caplog.records if marker in r.getMessage())

    async def run(out: dict[str, Any]) -> None:
        from mcp import ClientSession

        try:  # SDK renamed it; fall back for the pinned floor (mcp>=1.12)
            from mcp.client.streamable_http import streamable_http_client as http_client
        except ImportError:
            from mcp.client.streamable_http import streamablehttp_client as http_client

        async with (
            http_client(f"{server.url}?token={_TOKEN}") as (read_a, write_a, _),
            ClientSession(read_a, write_a) as everything,
            http_client(f"{server.url}?token={_TOKEN}&toolsets=core") as (read_b, write_b, _),
            ClientSession(read_b, write_b) as core_only,
        ):
            await everything.initialize()
            await core_only.initialize()
            out["all_before"] = {t.name for t in (await everything.list_tools()).tools}
            out["core"] = {t.name for t in (await core_only.list_tools()).tools}
            args = {"species_key": "Tomato"}
            # The filtered client's own call to a tool its filter hides: unchecked.
            out["filtered"] = await core_only.call_tool("suggest_companions", args)
            out["warned_after_filtered"] = unlisted_warnings()
            # The shared cache now holds core tools only; the unfiltered client's call
            # is a cache miss that re-lists in its own context.
            out["unfiltered"] = await everything.call_tool("suggest_companions", args)
            out["warned_after_unfiltered"] = unlisted_warnings()
            out["unfiltered_bad"] = await everything.call_tool(
                "suggest_companions", {"species_key": [1]}
            )

    def drive() -> None:
        try:
            asyncio.run(run(out))
        except Exception as exc:  # surfaced by the assertion below
            out["error"] = exc
        finally:
            out["done"] = True

    out: dict[str, Any] = {}
    with caplog.at_level("WARNING", logger="mcp.server.lowlevel.server"):
        threading.Thread(target=drive, name="mcp-two-clients").start()
        qtbot.waitUntil(lambda: out.get("done", False), timeout=20000)
    assert out.get("error") is None, out.get("error")

    assert "suggest_companions" in out["all_before"]
    assert "suggest_companions" not in out["core"]
    assert out["filtered"].isError is False, out["filtered"].content
    assert out["warned_after_filtered"] == 1  # the filtered client's call skips the check
    assert out["unfiltered"].isError is False, out["unfiltered"].content
    assert out["warned_after_unfiltered"] == 1  # and the unfiltered client's call does not
    assert unlisted_warnings() == 1  # nor does its malformed one, which is still refused
    assert out["unfiltered_bad"].isError is True
    assert calls == ["suggest_companions", "suggest_companions"]
