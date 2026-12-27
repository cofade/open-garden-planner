"""Unit tests for the Agent API write-tool bearer-token gate (US-D2.0).

These exercise the pure gate logic without a running server:
  - ``_require_write_auth`` accepts the exact token, rejects wrong/missing.
  - ``_bearer_token_middleware`` extracts the token from either the
    ``Authorization: Bearer`` header or the ``?token=`` query param into the
    ContextVar (the URL query token wins when both are present).
  - the write tools are registered only when writes are enabled AND a token
    is configured (the ADR-033/ADR-036 gate).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from open_garden_planner.agent_api.providers import stub_dispatcher
from open_garden_planner.agent_api.server import (
    WriteAuthError,
    _bearer_token_middleware,
    _presented_token,
    _require_write_auth,
    build_server,
)


def _stub_providers(**answers: Any) -> Any:
    """The reads answer inertly; every write operation is refused by the stub, so a
    write that got past the token check would fail loudly. ``answers`` adds or
    replaces operations a test names."""
    return stub_dispatcher(**{
        "snapshot": lambda: {},
        "diagnostics": lambda: [],
        "render": lambda *_a, **_k: {},
        "save_plan": lambda **_k: {},
        "export_pdf": lambda *_a, **_k: {},
        "export_dxf": lambda **_k: {},
        "export_csv": lambda *_a, **_k: {},
        **answers,
    })


def _tool_names(mcp: Any) -> list[str]:
    return [t.name for t in asyncio.run(mcp.list_tools())]


def test_require_write_auth_accepts_exact_token() -> None:
    _presented_token.set("s3cret")
    _require_write_auth("s3cret")  # no raise


@pytest.mark.parametrize("presented", [None, "", "wrong", "s3cre", "s3crett"])
def test_require_write_auth_rejects_bad_token(presented: str | None) -> None:
    _presented_token.set(presented)
    with pytest.raises(WriteAuthError):
        _require_write_auth("s3cret")


def test_require_write_auth_rejects_non_ascii_without_raising_typeerror() -> None:
    """secrets.compare_digest raises TypeError on non-ASCII str input; a
    malformed/hostile Authorization header must fail closed as a normal
    WriteAuthError, never propagate an unhandled exception."""
    _presented_token.set("café")
    with pytest.raises(WriteAuthError):
        _require_write_auth("s3cret")


def test_require_write_auth_rejects_when_no_token_configured() -> None:
    # Even a present header can't authorise if the server has no token.
    _presented_token.set("anything")
    with pytest.raises(WriteAuthError):
        _require_write_auth(None)


#: Every scene-mutating tool, which must ALL sit behind the ADR-036 double gate.
#: Named explicitly rather than derived, so adding a write tool without adding
#: it here fails ``test_gate_covers_every_write_tool`` below — the guard exists
#: because the original tests only named move_object/delete_object, so a new
#: write tool registered outside the gate would have gone unnoticed.
WRITE_TOOL_NAMES = frozenset(
    {
        "set_workspace_mode",
        "reset_3d_view",
        "set_3d_walk",
        "set_3d_camera",  # #1173
        "set_3d_walk_pitch",
        "weather_forecast",
        "set_3d_analysis",
        "set_3d_years_ahead",
        "set_3d_weather",
        "set_3d_photo_mode",
        "save_3d_photo",
        "record_3d_tour",
        "cancel_3d_recording",
        "create_object",
        "place_plant",  # #1179
        "scale_polygon",  # #1171
        "export_shopping_list_pdf",  # #1172
        "lookup_location_climate",  # #1172
        "duplicate_objects",
        "copy_objects",
        "cut_objects",
        "paste_objects",
        "create_linear_array",
        "create_grid_array",
        "create_circular_array",
        "create_array_along_path",
        "mirror_objects",
        "boolean_objects",
        "replace_species",
        # #834: the network tools (the two searches spend the user's API quota)
        "search_plants_online",
        "apply_online_species",
        "fetch_companion_data",
        "load_satellite_background",
        "move_object",
        "set_object_position",
        "delete_object",
        "resize_object",
        "rotate_object",
        "set_object_height",
        "set_vertex",
        "add_vertex",
        "delete_vertex",
        "set_species",
        "set_parent_bed",
        "arrange_object",
        # #1041: the plan's georeference anchor (ProjectData state): one undoable command.
        "set_georeference",
        "clear_georeference",
        "calibrate_georeference",
        # US-D3.3 / US-D3.4: manual-task writes and the soil-test write. The
        # manual-task writes mutate ProjectManager.manual_tasks and the soil
        # write mutates ProjectManager.soil_tests - stored document state, not
        # scene state - so they carry the same gate as set_succession_plan.
        "add_manual_task",
        "edit_manual_task",
        "delete_manual_task",
        "record_soil_test",
        "record_lab_soil_test",
        "edit_lab_soil_test",
        # #1040: the custom 3D recipe (a plan write; the species targets write the library).
        "set_plant_recipe",
        # US-D2.4: layer write tools.
        "set_object_layer",
        "set_objects_layer",  # #826 group B
        "create_layer",
        "rename_layer",
        "delete_layer",
        "set_active_layer",
        "set_layer_property",
        # #813: the worked example of the operations layer.
        "reorder_layers",
        # #817: the seven tools that act on several objects at once.
        "delete_objects",
        "move_objects",
        "group_objects",
        "ungroup_objects",
        "align_objects",
        "distribute_objects",
        "arrange_objects",
        # #820: the garden records (soil, pest, harvest, journal); stored document state.
        "edit_soil_test",
        "convert_lab_soil_test_to_kit",
        "delete_soil_test",
        "add_pest_log",
        "edit_pest_log",
        "delete_pest_log",
        "add_harvest_record",
        "edit_harvest_record",
        "delete_harvest_record",
        "add_journal_note",
        "edit_journal_note",
        "delete_journal_note",
        # #821: task status, propagation dates, crop-rotation records, amendment
        # preferences and the shopping list; stored document state, one undo step each.
        "set_task_status",
        "set_propagation_dates",
        "reset_propagation_dates",
        "set_planting_records",
        "set_amendment_preferences",
        "set_shopping_item",
        # #816: the object property table, type change and plant details.
        "set_object_properties",
        "change_object_type",
        "set_plant_details",
        # #818: curves, helper geometry and text.
        "create_construction_line",
        "create_construction_circle",
        "create_text",
        "create_arc",
        "create_bezier",
        "set_curve_geometry",
        # #818: trim, extend, split, offset, fillet and chamfer.
        "trim_object",
        "extend_object",
        "split_objects",
        "offset_object",
        "fillet_corner",
        "chamfer_corner",
        # #819: constraints and the position lock.
        "add_constraint",
        "edit_constraint_value",
        "remove_constraints",
        "lock_object_position",
        "unlock_object_position",
        # issue #365: document lifecycle. These REPLACE the open document and
        # can discard unsaved work, so they are gated exactly like
        # delete_object rather than sitting ungated beside save_plan.
        "new_plan",
        "open_plan",
        "undo",
        "redo",
        # US-D3.2: the first agent write into ProjectData rather than the scene
        # graph. Gated exactly like delete_object - it replaces or deletes a
        # stored plan.
        "set_succession_plan",
        # #812 (owner's decision of 2026-11-09, ADR-084): the file-writing tools.
        # They do not change the plan, but they write - and overwrite - a file at
        # a path the caller chooses, so without the token any local program could
        # make the app do that.
        "save_plan",
        "export_pdf",
        "export_dxf",
        "export_csv",
        # #833: the plan's own settings (location, canvas size, guides, background
        # images, a season file, the permaculture switches).
        "set_garden_location",
        "clear_garden_location",
        "set_canvas_size",
        "set_surroundings",
        "set_guides",
        "import_background_image",
        "set_background_image",
        "move_background_image",
        "calibrate_background_image",
        "remove_background_image",
        "create_season",
        "create_food_forest_layers",
        "set_permaculture_auto_assign",
        # #822: the app-wide libraries (not undo steps) and the guilds in the plan.
        "create_plant_list",
        "rename_plant_list",
        "delete_plant_list",
        "add_plant_list_entry",
        "update_plant_list_entry",
        "remove_plant_list_entry",
        "set_favorite",
        "import_plant_list",
        "export_library",  # #767
        "import_library",  # #767
        "save_seed_packet",
        "delete_seed_packet",
        "save_custom_plant",
        "delete_custom_plant",
        "save_guild_template",
        "insert_guild",
        "add_to_guild",
        "remove_from_guild",
        # #823: the rest of the File menu. All eleven are behind the token, the four
        # reads too: they show paths, files and devices of the owner's machine.
        "export_png",
        "export_svg",
        "list_dxf_layers",
        "import_dxf",
        "list_printers",
        "print_plan",
        "list_plan_templates",
        "save_plan_as_template",
        "new_plan_from_template",
        "list_recent_plans",
        "clear_recent_plans",
        # Reads that name files on the owner's machine (section 8.19).
        "list_seasons",
        "list_background_images",
        "list_guild_templates",
        # #824: the five writes (the four reads of the nine are open).
        "set_app_setting",
        "set_view_state",
        "set_selection",
        "set_active_tool",
        "set_sun_clock",
        # #826: the same angle again is refused ("already lies at"), plan untouched
        "set_north_orientation",
        # #826: a repeat is refused (already kept, already named, no such tour), plan untouched
        "save_camera_tour",
        "rename_camera_tour",
        "delete_camera_tour",
        # #826: a reference point (create only adds one; an edit repeated is refused as unchanged)
        "create_reference_point",
        "edit_reference_point",
        # #826: the Plant Grid tool's commit
        "create_plant_grid",
        # #1168: a custom-library species applied to an existing plant
        "apply_custom_species",
    }
)

#: The four file-writing tools that moved behind the write gate in #812.
FILE_TOOL_NAMES = ("save_plan", "export_pdf", "export_dxf", "export_csv")


def test_gate_covers_every_write_tool() -> None:
    """The tools that appear when writes are enabled are EXACTLY the ones this
    file knows about — so a new write tool must be added to WRITE_TOOL_NAMES,
    and one registered outside the ``if writes_active:`` block is caught here."""
    ungated = set(_tool_names(build_server(_stub_providers(), writes_enabled=False)))
    gated = set(
        _tool_names(
            build_server(_stub_providers(), writes_enabled=True, write_token="tok")
        )
    )
    assert gated - ungated == set(WRITE_TOOL_NAMES)


def test_write_tools_absent_when_writes_disabled() -> None:
    names = set(_tool_names(build_server(_stub_providers(), writes_enabled=False)))
    assert not (names & WRITE_TOOL_NAMES)
    # Read tools still present, including the D2.6 low-level geometry read.
    assert "get_plan_summary" in names
    assert "get_geometry" in names


def test_write_tools_absent_when_token_missing() -> None:
    names = set(
        _tool_names(
            build_server(_stub_providers(), writes_enabled=True, write_token=None)
        )
    )
    assert not (names & WRITE_TOOL_NAMES)


def test_write_tools_present_when_enabled_and_tokened() -> None:
    names = set(
        _tool_names(
            build_server(_stub_providers(), writes_enabled=True, write_token="tok")
        )
    )
    assert names >= WRITE_TOOL_NAMES


def test_write_auth_registers_write_tools_without_a_token() -> None:
    mcp = build_server(_stub_providers(), writes_enabled=True, write_auth=lambda: None)
    assert set(WRITE_TOOL_NAMES) <= set(_tool_names(mcp))


def test_write_auth_registers_no_write_tools_when_writes_disabled() -> None:
    mcp = build_server(_stub_providers(), writes_enabled=False, write_auth=lambda: None)
    assert not (set(_tool_names(mcp)) & WRITE_TOOL_NAMES)


@pytest.mark.parametrize(
    "name,arguments",
    [
        ("move_object", {"item_id": "obj-1", "dx": 1.0, "dy": 0.0}),
        ("save_plan", {}),
    ],
)
def test_write_tool_checks_write_auth_before_provider(
    name: str, arguments: dict[str, Any]
) -> None:
    from mcp.server.fastmcp.exceptions import ToolError

    calls: list[str] = []
    checks: list[bool] = []

    def _record(*_a: Any, **_k: Any) -> dict[str, Any]:
        calls.append(name)
        return {}

    def _deny() -> None:
        checks.append(True)
        raise WriteAuthError("Plan changes are switched off for the assistant.")

    providers = _stub_providers(**{name: _record})
    mcp = build_server(providers, writes_enabled=True, write_auth=_deny)

    async def call() -> None:
        await mcp.call_tool(name, arguments)

    with pytest.raises(ToolError, match="Plan changes are switched off for the assistant."):
        asyncio.run(call())
    assert checks == [True]
    assert calls == []


def test_write_tool_runs_when_write_auth_allows() -> None:
    calls: list[str | None] = []
    checks: list[bool] = []

    def _save(file_path: str | None) -> dict[str, Any]:
        calls.append(file_path)
        return {"file_path": "x.ogp", "format": "ogp"}

    def _allow() -> None:
        checks.append(True)

    providers = _stub_providers(save_plan=_save)
    mcp = build_server(providers, writes_enabled=True, write_auth=_allow)
    asyncio.run(mcp.call_tool("save_plan", {}))
    assert checks == [True]
    assert calls == [None]


def test_write_auth_instructions_name_the_in_app_switch() -> None:
    mcp = build_server(_stub_providers(), writes_enabled=True, write_auth=lambda: None)
    assert "?token=" not in mcp.instructions
    assert "in-app assistant write switch" in mcp.instructions
    tokened = build_server(_stub_providers(), writes_enabled=True, write_token="tok")
    assert "?token=<token>" in tokened.instructions


def test_registry_gates_exactly_the_hand_written_write_tools() -> None:
    """Appearing only with writes on is not enough: each of these must also be
    declared ``gate="write_token"``, or it would be listed without its token check
    (a tool pasted into the ``if r.writes_active:`` block with ``gate="open"``)."""
    mcp = build_server(_stub_providers(), writes_enabled=True, write_token="tok")
    gated = {x.name for x in mcp.registrations if x.kind == "tool" and x.gate == "write_token"}
    assert gated == set(WRITE_TOOL_NAMES)


def test_write_tool_names_count() -> None:
    # 148 in all: 115 scene, document, plan-data, library and network writes (among them
    # reorder_layers since #813, three property writes since #816, set_object_height since
    # #1043, seven multi-object tools since #817, eleven copy-and-repeat tools since #832,
    # twelve drawing-board tools since #818, five constraint writes since #819, eleven
    # record writes since #820, six plan-data writes since #821, eleven plan-setup writes
    # since #833, sixteen library and guild writes since #822, four network tools since
    # #834), the ten 3D workspace tools (#835), the four file tools (#812), the eleven
    # File-menu tools (#823; 115 + 10 + 4 + 11 = 140), the three reads that name files on
    # the owner's machine (list_seasons, list_background_images, list_guild_templates;
    # 143) and the five writes of #824 (settings, view state, selection, tool and sun
    # clock; 148). #826 group A: set_north_orientation (149), the three tour writes (152),
    # the two reference-point writes (154), create_plant_grid (155). #826 group B:
    # set_objects_layer (156), move_background_image (157), the two #1169
    # laboratory soil-test writes (159), the #1168 custom-species write (160),
    # the #1190 lab-to-kit conversion (164), the #1040 set_plant_recipe write (165),
    # and the 5 backlog package tools (#1171, #1172, #1173, #1179 -> 170),
    # and #767's export_library and import_library (172).
    # #826 adds walk pitch and the calendar forecast.
    assert len(WRITE_TOOL_NAMES) == 175  # #962 set_surroundings


@pytest.mark.parametrize("name", FILE_TOOL_NAMES)
def test_file_tool_absent_when_writes_disabled(name: str) -> None:
    """With writes off a client cannot save or export at all (#812)."""
    for kwargs in ({"writes_enabled": False}, {"writes_enabled": True, "write_token": None}):
        assert name not in _tool_names(build_server(_stub_providers(), **kwargs)), kwargs


@pytest.mark.parametrize("name", FILE_TOOL_NAMES)
@pytest.mark.parametrize("presented", [None, "wrong"])
def test_file_tool_refused_without_the_token(name: str, presented: str | None) -> None:
    """A call without the right token is refused before the provider runs (#812)."""
    from mcp.server.fastmcp.exceptions import ToolError

    calls: list[str] = []

    def _record(*_a: Any, **_k: Any) -> dict[str, Any]:
        calls.append(name)
        return {}

    providers = _stub_providers(**{name: _record})
    mcp = build_server(providers, writes_enabled=True, write_token="tok")

    async def call() -> None:
        _presented_token.set(presented)
        await mcp.call_tool(name, {})

    with pytest.raises(ToolError, match="write token"):
        asyncio.run(call())
    assert calls == []


def test_file_tool_runs_with_the_token() -> None:
    """The control for the refusal test: with the token the provider does run."""
    calls: list[str | None] = []

    def _save(file_path: str | None) -> dict[str, Any]:
        calls.append(file_path)
        return {"file_path": "x.ogp", "format": "ogp"}

    providers = _stub_providers(save_plan=_save)
    mcp = build_server(providers, writes_enabled=True, write_token="tok")

    async def call() -> None:
        _presented_token.set("tok")
        await mcp.call_tool("save_plan", {})

    asyncio.run(call())
    assert calls == [None]


def test_callout_offset_schema_matches_null_rejection_contract() -> None:
    tools = asyncio.run(
        build_server(
            _stub_providers(), writes_enabled=True, write_token="tok"
        ).list_tools()
    )
    create = next(tool for tool in tools if tool.name == "create_object")
    properties = create.inputSchema["properties"]
    for field in ("box_dx", "box_dy"):
        assert properties[field]["type"] == "number"
        assert "anyOf" not in properties[field]
        assert "default" not in properties[field]


def test_move_object_description_uses_y_up_compass_frame() -> None:
    """Regression (#267): the move_object description must tell the agent the
    canvas is Y-up (a positive dy moves NORTH, a negative dy SOUTH). It used to
    say "+y is down", so an agent asked to move an object south computed a
    positive dy and moved it the wrong way (north)."""
    tools = asyncio.run(
        build_server(
            _stub_providers(), writes_enabled=True, write_token="tok"
        ).list_tools()
    )
    move = next(t for t in tools if t.name == "move_object")
    desc = (move.description or "").lower()
    assert "north" in desc and "south" in desc
    # The exact mis-description that caused the bug must not reappear.
    assert "+y is down" not in desc
    assert "+y down" not in desc


def _run_middleware(
    headers: list[tuple[bytes, bytes]], query_string: bytes = b""
) -> str | None:
    """Drive the ASGI middleware with a fake HTTP scope; return the captured token."""
    return _run_middleware_full(headers, query_string)["token"]


def _run_middleware_full(
    headers: list[tuple[bytes, bytes]], query_string: bytes = b""
) -> dict[str, Any]:
    """Like ``_run_middleware`` but also returns the (possibly mutated) scope's
    ``query_string`` as seen by the downstream app."""
    captured: dict[str, Any] = {}

    async def inner(scope: dict[str, Any], receive: Any, send: Any) -> None:
        captured["token"] = _presented_token.get()
        captured["downstream_query_string"] = scope.get("query_string")

    wrapped = _bearer_token_middleware(inner)

    async def drive() -> None:
        _presented_token.set("stale-from-a-previous-request")
        scope = {"type": "http", "headers": headers, "query_string": query_string}
        await wrapped(scope, None, None)

    asyncio.run(drive())
    return captured


def test_middleware_extracts_bearer_token() -> None:
    assert _run_middleware([(b"authorization", b"Bearer abc123")]) == "abc123"


def test_middleware_is_case_insensitive_on_scheme() -> None:
    assert _run_middleware([(b"authorization", b"bearer abc123")]) == "abc123"


def test_middleware_sets_none_without_header() -> None:
    # No Authorization header -> None (not the stale value from a prior request).
    assert _run_middleware([(b"content-type", b"application/json")]) is None


def test_middleware_ignores_non_bearer_scheme() -> None:
    assert _run_middleware([(b"authorization", b"Basic Zm9v")]) is None


def test_middleware_extracts_query_param_token() -> None:
    # The ?token= route Claude Code needs (headers not transmitted on tool calls).
    assert _run_middleware([], query_string=b"token=abc123") == "abc123"


def test_middleware_query_token_among_other_params() -> None:
    assert _run_middleware([], query_string=b"foo=bar&token=abc123&baz=1") == "abc123"


def test_middleware_query_token_wins_over_header() -> None:
    # Both present: the URL query token wins (it's the reliable primary channel;
    # a stale legacy header must not shadow a fresh URL token).
    got = _run_middleware(
        [(b"authorization", b"Bearer from-header")], query_string=b"token=from-query"
    )
    assert got == "from-query"


def test_middleware_falls_back_to_query_when_header_non_bearer() -> None:
    # A non-Bearer header yields no header token, so the query param is used.
    got = _run_middleware(
        [(b"authorization", b"Basic Zm9v")], query_string=b"token=from-query"
    )
    assert got == "from-query"


def test_middleware_sets_none_without_header_or_query() -> None:
    assert _run_middleware([], query_string=b"") is None


def test_middleware_strips_token_from_scope_for_downstream() -> None:
    # Defense-in-depth: the secret must not survive in the scope the MCP app /
    # any access logger sees.
    got = _run_middleware_full([], query_string=b"foo=bar&token=s3cret&baz=1")
    assert got["token"] == "s3cret"
    downstream = got["downstream_query_string"].decode("latin-1")
    assert "token" not in downstream
    assert "s3cret" not in downstream
    # Other params are preserved.
    assert "foo=bar" in downstream
    assert "baz=1" in downstream


def test_middleware_leaves_scope_untouched_when_token_in_header() -> None:
    # No query token to strip; the query string passes through unchanged.
    got = _run_middleware_full(
        [(b"authorization", b"Bearer h")], query_string=b"foo=bar"
    )
    assert got["token"] == "h"
    assert got["downstream_query_string"] == b"foo=bar"


def test_middleware_strips_query_token_even_when_header_present() -> None:
    # A query token is stripped from the scope regardless of whether a header is
    # also present — the secret must never survive downstream.
    got = _run_middleware_full(
        [(b"authorization", b"Bearer h")], query_string=b"token=s3cret&keep=1"
    )
    downstream = got["downstream_query_string"].decode("latin-1")
    assert "s3cret" not in downstream
    assert "keep=1" in downstream


def test_plant_lists_resource_default_store(tmp_path: Path) -> None:
    """garden://plant-lists resource reads from global store when no provider callback is set."""
    from open_garden_planner.models.plant_data import PlantSpeciesData
    from open_garden_planner.models.plant_lists import (
        get_plant_list_store,
        reset_plant_list_store,
    )

    reset_plant_list_store()
    try:
        store = get_plant_list_store(tmp_path / "test_api_lists.json")
        sp = PlantSpeciesData(scientific_name="Malus domestica", common_name="Apple Tree")
        store.add_entry(store.FAVORITES_ID, sp, note="Test note")

        mcp = build_server(_stub_providers(), writes_enabled=False)
        res = asyncio.run(mcp.read_resource("garden://plant-lists"))
        assert len(res) == 1
        data = json.loads(res[0].content)
        assert any(pl["id"] == "favorites" for pl in data)
        fav = next(pl for pl in data if pl["id"] == "favorites")
        assert len(fav["entries"]) == 1
        assert fav["entries"][0]["common_name"] == "Apple Tree"
        assert fav["entries"][0]["note"] == "Test note"
    finally:
        reset_plant_list_store()


def test_plant_lists_resource_custom_provider() -> None:
    """garden://plant-lists asks the dispatcher's get_plant_lists operation when the dispatcher
    has that capability (`has("get_plant_lists")`, set by answering it)."""
    custom_called: list[bool] = []

    def custom_provider() -> list[dict[str, Any]]:
        custom_called.append(True)
        return [{"id": "custom-list", "name": "Custom", "description": "", "entries": []}]

    providers = _stub_providers(get_plant_lists=custom_provider)

    mcp = build_server(providers, writes_enabled=False)
    res = asyncio.run(mcp.read_resource("garden://plant-lists"))
    assert len(res) == 1
    assert len(custom_called) == 1
    data = json.loads(res[0].content)
    assert data[0]["id"] == "custom-list"

