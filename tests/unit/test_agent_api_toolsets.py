"""The ``?toolsets=`` parameter: middleware parsing and the list filter, in process (#812).

The end-to-end behaviour through a real MCP client (a hidden tool stays callable, the
write-token check is unchanged) is in ``tests/integration/test_agent_api_toolsets.py``.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from open_garden_planner.agent_api.providers import stub_dispatcher
from open_garden_planner.agent_api.server import (
    _bearer_token_middleware,
    _presented_token,
    _requested_toolsets,
    build_server,
)


def _middleware(query_string: bytes, headers: list[tuple[bytes, bytes]] | None = None) -> dict[str, Any]:
    """Drive the middleware with a fake HTTP scope; return what the inner app saw."""
    seen: dict[str, Any] = {}

    async def inner(scope: dict[str, Any], receive: Any, send: Any) -> None:
        seen["toolsets"] = _requested_toolsets.get()
        seen["token"] = _presented_token.get()
        seen["query_string"] = scope.get("query_string")

    async def drive() -> None:
        _requested_toolsets.set(frozenset({"stale-from-a-previous-request"}))
        scope = {"type": "http", "headers": headers or [], "query_string": query_string}
        await _bearer_token_middleware(inner)(scope, None, None)

    asyncio.run(drive())
    return seen


def test_no_parameter_means_no_filter() -> None:
    seen = _middleware(b"foo=bar")
    assert seen["toolsets"] is None
    assert seen["query_string"] == b"foo=bar"  # untouched, as before #812


def test_names_are_parsed_and_the_parameter_is_stripped() -> None:
    seen = _middleware(b"foo=bar&toolsets=core,%20garden,,cad&baz=1")
    assert seen["toolsets"] == frozenset({"core", "garden", "cad"})
    downstream = seen["query_string"].decode("latin-1")
    assert "toolsets" not in downstream
    assert "foo=bar" in downstream and "baz=1" in downstream


def test_several_parameters_are_joined() -> None:
    seen = _middleware(b"toolsets=core&toolsets=files")
    assert seen["toolsets"] == frozenset({"core", "files"})


def test_token_and_toolsets_together() -> None:
    seen = _middleware(b"token=s3cret&toolsets=core")
    assert seen["token"] == "s3cret"
    assert seen["toolsets"] == frozenset({"core"})
    assert seen["query_string"] == b""


def test_toolsets_do_not_disturb_the_header_token() -> None:
    seen = _middleware(b"toolsets=core", headers=[(b"authorization", b"Bearer h")])
    assert seen["token"] == "h"


def _inert() -> Any:
    return stub_dispatcher()


@pytest.fixture(scope="module")
def mcp() -> Any:
    return build_server(_inert(), writes_enabled=True, write_token="tok")


def _listed(mcp: Any, toolsets: frozenset[str] | None) -> set[str]:
    async def run() -> set[str]:
        _requested_toolsets.set(toolsets)
        return {t.name for t in await mcp.list_tools()}

    return asyncio.run(run())


def _of(mcp: Any, *toolsets: str) -> set[str]:
    return {x.name for x in mcp.registrations if x.kind == "tool" and x.toolset in toolsets}


def test_filter_keeps_only_the_requested_toolsets(mcp: Any) -> None:
    every = _listed(mcp, None)
    assert len(every) == 232  # reorder_layers (#813), five property tools (#816), ten #1043 tools, seven #817 tools, twelve #832 tools, twelve #818 tools, seven #819 tools, fifteen #820 tools, two #1169 lab-soil tools, the #1190 lab-to-kit conversion, nine #821 tools, fifteen #833 tools, twenty-two #822 tools, eleven #823 tools, five #834 tools, nine #824 tools, eleven #835 tools, two #826 north tools, four #826 camera-tour tools, two #826 reference-point tools, one #826 plant-grid tool, one #826 group-B set_objects_layer tool, two #1141 read tools, move_background_image (#1170), one #1168 custom-species tool, and the four georeference tools of #1041 (get, set, clear, calibrate), and the two plant-recipe tools of #1040 (list_plant_archetypes, set_plant_recipe)
    assert _listed(mcp, frozenset({"core"})) == _of(mcp, "core")
    assert _listed(mcp, frozenset({"garden", "view"})) == _of(mcp, "garden", "view")
    assert _listed(mcp, frozenset({"core", "bogus"})) == _of(mcp, "core")


def test_no_known_name_lists_every_tool(mcp: Any) -> None:
    every = _listed(mcp, None)
    assert _listed(mcp, frozenset({"bogus"})) == every
    assert _listed(mcp, frozenset()) == every


def test_a_known_but_empty_toolset_lists_nothing() -> None:
    """With writes off every ``files`` tool is gone: asking for that toolset alone is a
    valid, empty answer (it was ``settings`` until #824 gave that toolset its tools)."""
    read_only = build_server(_inert(), writes_enabled=False)

    def registered(*toolsets: str) -> set[str]:
        return {x.name for x in read_only.registrations
                if x.kind == "tool" and x.registered and x.toolset in toolsets}

    assert registered("files") == set()  # every file tool needs the write token
    assert _listed(read_only, frozenset({"files"})) == set()
    assert _listed(read_only, frozenset({"files", "settings"})) == registered("settings")


def test_the_settings_toolset_is_the_two_settings_tools(mcp: Any) -> None:
    """``settings`` was empty until #824; asking for it alone lists exactly its tools."""
    assert _listed(mcp, frozenset({"settings"})) == {"get_app_settings", "set_app_setting"}
    assert _listed(mcp, frozenset({"settings"})) == _of(mcp, "settings")
