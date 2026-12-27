"""Unit tests for the assistant tool catalog, search and visible budget (#1282)."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

from pydantic_ai.capabilities import keywords_search
from pydantic_ai.models.function import FunctionModel

from open_garden_planner.agent_api.providers import stub_dispatcher
from open_garden_planner.agent_api.server import build_server
from open_garden_planner.assistant.catalog import (
    CORE_READ_TOOLS,
    CORE_TOOLS,
    CORE_WRITE_TOOLS,
    VISIBLE_BUDGET_CHARS_READ_ONLY,
    VISIBLE_BUDGET_CHARS_WRITES_ON,
    build_tool_search_capability,
    search_deferred_tools,
    split_tool_catalog,
)
from open_garden_planner.assistant.config import AssistantConfig
from open_garden_planner.assistant.engine import AssistantSession
from open_garden_planner.assistant.toolset import InProcessToolset


def _providers() -> Any:
    return stub_dispatcher()


def _tool_names(server: Any) -> list[str]:
    return [tool.name for tool in asyncio.run(server.list_tools())]


def test_core_tool_sets_are_exact() -> None:
    assert frozenset(
        {
            "get_plan_summary",
            "get_diagnostics",
            "list_objects",
            "get_object",
            "find_objects",
            "get_geometry",
            "list_layers",
            "list_object_properties",
            "list_creatable_types",
            "get_selection",
            "get_view_state",
            "search_plant_catalog",
            "get_history",
        }
    ) == CORE_READ_TOOLS
    assert frozenset(
        {
            "create_object",
            "move_object",
            "set_object_position",
            "delete_object",
            "place_plant",
            "set_object_properties",
        }
    ) == CORE_WRITE_TOOLS
    assert len(CORE_READ_TOOLS) == 13
    assert len(CORE_WRITE_TOOLS) == 6
    assert len(CORE_TOOLS) == 19
    assert CORE_TOOLS == CORE_READ_TOOLS | CORE_WRITE_TOOLS


def test_split_tool_catalog_matches_external_server_counts() -> None:
    providers = _providers()

    writes_on = split_tool_catalog(
        build_server(
            providers, writes_enabled=True, write_auth=lambda: None
        ).registrations
    )
    assert len(writes_on.visible) == 19
    assert len(writes_on.deferred) == 224
    assert len(writes_on.registrations) == 243
    assert "get_surroundings" in writes_on.deferred
    controls = {"weather_forecast", "set_3d_walk_pitch", "set_surroundings"}
    assert controls.issubset(writes_on.deferred)
    assert set(writes_on.visible) == CORE_TOOLS
    assert set(writes_on.visible).isdisjoint(writes_on.deferred)
    assert set(writes_on.registrations) == set(writes_on.visible) | set(
        writes_on.deferred
    )

    read_only = split_tool_catalog(
        build_server(
            providers, writes_enabled=False, write_auth=lambda: None
        ).registrations
    )
    assert len(read_only.visible) == 13
    assert len(read_only.deferred) == 55
    assert len(read_only.registrations) == 68
    assert "get_surroundings" in read_only.deferred
    assert controls.isdisjoint(read_only.registrations)
    assert set(read_only.visible) == CORE_READ_TOOLS
    assert set(read_only.deferred).isdisjoint(CORE_WRITE_TOOLS)
    assert all(
        registration.gate != "write_token"
        for registration in read_only.registrations.values()
    )
    assert set(CORE_WRITE_TOOLS).isdisjoint(read_only.registrations)


def test_assistant_toolset_conforms_to_external_server_names() -> None:
    providers = _providers()
    for writes_enabled, expected_count in ((True, 243), (False, 68)):
        external = build_server(
            providers,
            writes_enabled=writes_enabled,
            write_auth=lambda: None,
        )
        toolset = InProcessToolset(providers, writes_enabled=writes_enabled)
        external_names = sorted(_tool_names(external))
        assistant_names = sorted(_tool_names(toolset.server))
        assert len(assistant_names) == expected_count
        assert assistant_names == external_names
        assert toolset.writes_enabled is writes_enabled
        assert toolset.writes_allowed is writes_enabled
        assert toolset.catalog.visible
        assert toolset.registration_for("list_objects") is not None
        assert toolset.registration_for("does_not_exist") is None


def test_in_process_toolset_lazy_properties_and_write_switch() -> None:
    toolset = InProcessToolset(_providers(), writes_enabled=True)
    assert toolset._toolset is None
    assert toolset._tool_search is None
    mcp_toolset = toolset.toolset
    assert mcp_toolset is toolset.toolset
    capability = toolset.tool_search
    assert capability is toolset.tool_search
    assert type(capability).__name__ == "ToolSearch"
    assert toolset.server is toolset.server
    assert toolset.catalog.visible

    toolset.set_writes_allowed(False)
    assert toolset.writes_allowed is False
    toolset.set_writes_allowed(True)
    assert toolset.writes_allowed is True


def _deferred_tools() -> tuple[list[str], list[SimpleNamespace]]:
    providers = _providers()
    server = build_server(providers, writes_enabled=True, write_auth=lambda: None)
    split = split_tool_catalog(server.registrations)
    mcp_tools = asyncio.run(server.list_tools())
    descriptions = {tool.name: tool.description or "" for tool in mcp_tools}
    defs = [
        SimpleNamespace(name=name, description=descriptions.get(name, ""))
        for name in split.deferred
    ]
    return list(split.deferred), defs


def test_search_deferred_tools_finds_every_deferred_tool_at_rank_zero() -> None:
    deferred_names, defs = _deferred_tools()
    assert len(deferred_names) == 224
    for name in deferred_names:
        ranked = search_deferred_tools(None, [name], defs)
        assert ranked[0] == name, (name, ranked[:3])
    # Case-insensitive exact match too.
    assert search_deferred_tools(None, ["UNDO"], defs)[0] == "undo"


def test_search_deferred_tools_covers_keywords_search_misses() -> None:
    _deferred_names, defs = _deferred_tools()
    missed_by_builtin = [
        "undo",
        "new_plan",
        "open_plan",
        "save_plan",
        "create_layer",
        "set_object_layer",
        "set_objects_layer",
        "delete_plant_list",
    ]
    for name in missed_by_builtin:
        builtin = keywords_search(None, [name], defs)
        assert name not in builtin[:10], (name, builtin[:12])
        assert search_deferred_tools(None, [name], defs)[0] == name


def test_search_deferred_tools_normalized_and_substring_queries() -> None:
    _deferred_names, defs = _deferred_tools()
    assert search_deferred_tools(None, ["set object layer"], defs)[0] == (
        "set_object_layer"
    )
    assert search_deferred_tools(None, ["move objects"], defs)[0] == "move_objects"
    layer_matches = search_deferred_tools(None, ["layer"], defs)
    assert "set_object_layer" in layer_matches
    assert "delete_layer" in layer_matches
    assert len(layer_matches) == len(set(layer_matches))
    # Short queries do not do substring matching.
    short_defs = [SimpleNamespace(name="xyz", description="")]
    assert search_deferred_tools(None, ["xy"], short_defs) == []
    # Empty queries return nothing and do not raise.
    assert search_deferred_tools(None, [], defs) == []
    assert search_deferred_tools(None, ["", "   "], defs) == []
    # Duplicate queries are deduplicated.
    ranked = search_deferred_tools(None, ["undo", "undo"], defs)
    assert ranked.count("undo") == 1
    assert ranked[0] == "undo"


def test_build_tool_search_capability_uses_strategy_and_limit() -> None:
    capability = build_tool_search_capability(["undo", "new_plan"], max_results=5)
    assert type(capability).__name__ == "ToolSearch"


def _capture_visible_tools(writes_enabled: bool) -> tuple[list[Any], int]:
    captured: dict[str, list[Any]] = {}
    calls = {"n": 0}

    async def stream_fn(messages: Any, info: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            captured["tools"] = list(info.function_tools)
        yield "ok"

    session = AssistantSession(
        _providers(),
        config=AssistantConfig(model="test-model"),
        model=FunctionModel(stream_function=stream_fn),
        writes_enabled=writes_enabled,
    )
    asyncio.run(session.run_turn("hello"))
    return captured["tools"], len(captured["tools"])


def _payload_chars(tools: list[Any]) -> int:
    docs = [
        {
            "name": tool.name,
            "description": tool.description or "",
            "parameters_json_schema": tool.parameters_json_schema,
        }
        for tool in tools
    ]
    return len(json.dumps(docs, sort_keys=True, default=str, ensure_ascii=False))


def test_visible_payload_budget_writes_on() -> None:
    tools, count = _capture_visible_tools(True)
    assert count == 20
    names = {tool.name for tool in tools}
    assert names >= CORE_TOOLS
    assert "search_tools" in names
    assert "undo" not in names
    assert all(not tool.defer_loading for tool in tools)
    payload = _payload_chars(tools)
    assert payload <= VISIBLE_BUDGET_CHARS_WRITES_ON, payload


def test_visible_payload_budget_read_only() -> None:
    tools, count = _capture_visible_tools(False)
    assert count == 14
    names = {tool.name for tool in tools}
    assert names >= CORE_READ_TOOLS
    assert "search_tools" in names
    assert names.isdisjoint(CORE_WRITE_TOOLS)
    assert "undo" not in names
    assert all(not tool.defer_loading for tool in tools)
    payload = _payload_chars(tools)
    assert payload <= VISIBLE_BUDGET_CHARS_READ_ONLY, payload
