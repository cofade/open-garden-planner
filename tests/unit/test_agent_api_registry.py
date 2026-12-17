"""The Agent API's registrar (#812): gates, refusals, the record and the tool metadata.

The registrar is exercised on a bare ``FastMCP`` (no network server is started), and
the metadata tests read the record ``build_server()`` keeps on the server it returns.
The hand-written list of write tools stays in ``test_agent_api_auth.py``: deriving it
from the registry would make that test prove nothing.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from mcp.server.fastmcp import FastMCP

from open_garden_planner.agent_api.providers import stub_dispatcher
from open_garden_planner.agent_api.registry import (
    EFFECTS,
    GATES,
    TOOLSETS,
    Registrar,
    RegistrationError,
)
from open_garden_planner.agent_api.server import build_server


def _registrar(*, writes_active: bool, check: Any = None) -> tuple[FastMCP, Registrar]:
    mcp = FastMCP("registry-test")
    return mcp, Registrar(
        mcp, writes_active=writes_active, check_write_auth=check or (lambda: None)
    )


#: The two hints every changing tool must state; the values do not matter here.
_WRITE: dict[str, Any] = {"additive": False, "idempotent": False}


def _names(mcp: FastMCP) -> set[str]:
    return {t.name for t in asyncio.run(mcp.list_tools())}


def _inert_providers() -> Any:
    return stub_dispatcher()


# --- the registrar -------------------------------------------------------------


def test_duplicate_tool_name_is_refused() -> None:
    _mcp, r = _registrar(writes_active=True)

    @r.tool(effect="read", gate="open", toolset="core")
    async def probe() -> int:
        return 1

    with pytest.raises(RegistrationError, match="twice"):

        @r.tool(effect="plan_write", gate="write_token", toolset="core", **_WRITE)
        async def probe() -> int:
            return 2


def test_duplicate_is_refused_even_while_the_write_tool_is_not_registered() -> None:
    """A name is claimed whether or not the tool is added, so a clash is found in
    every configuration, not only with writes on."""
    _mcp, r = _registrar(writes_active=False)

    @r.tool(effect="plan_write", gate="write_token", toolset="core", **_WRITE)
    async def probe() -> int:
        return 1

    with pytest.raises(RegistrationError):

        @r.tool(effect="read", gate="open", toolset="core")
        async def probe() -> int:
            return 2


def test_duplicate_resource_and_prompt_are_refused() -> None:
    _mcp, r = _registrar(writes_active=False)

    @r.resource("test://a", mime_type="application/json")
    async def a() -> dict[str, Any]:
        return {}

    with pytest.raises(RegistrationError):

        @r.resource("test://a")
        async def b() -> dict[str, Any]:
            return {}

    @r.prompt(name="p")
    async def p1() -> str:
        return ""

    with pytest.raises(RegistrationError):

        @r.prompt(name="p")
        async def p2() -> str:
            return ""


def test_a_tool_and_a_prompt_may_share_a_name() -> None:
    """MCP keeps tools, prompts and resources in separate namespaces."""
    _mcp, r = _registrar(writes_active=False)

    @r.tool(effect="read", gate="open", toolset="core")
    async def shared() -> int:
        return 1

    @r.prompt(name="shared")
    async def shared_prompt() -> str:
        return ""

    assert [(x.kind, x.name) for x in r.registrations] == [("tool", "shared"), ("prompt", "shared")]


def test_write_tool_is_absent_when_writes_are_off() -> None:
    mcp, r = _registrar(writes_active=False)

    @r.tool(effect="read", gate="open", toolset="core")
    async def reader() -> int:
        return 1

    @r.tool(effect="plan_write", gate="write_token", toolset="core", **_WRITE)
    async def writer() -> int:
        return 2

    assert _names(mcp) == {"reader"}
    record = {x.name: x for x in r.registrations}
    assert record["reader"].registered is True
    assert record["writer"].registered is False


def test_write_tool_is_present_when_writes_are_on() -> None:
    mcp, r = _registrar(writes_active=True)

    @r.tool(effect="plan_write", gate="write_token", toolset="core", **_WRITE)
    async def writer() -> int:
        return 2

    assert _names(mcp) == {"writer"}


def test_token_check_runs_before_the_body_and_stops_it() -> None:
    events: list[str] = []

    def check() -> None:
        events.append("check")
        raise PermissionError("no token")

    mcp, r = _registrar(writes_active=True, check=check)

    @r.tool(effect="plan_write", gate="write_token", toolset="core", **_WRITE)
    async def writer(x: int) -> int:
        events.append("body")
        return x

    with pytest.raises(Exception, match="no token"):
        asyncio.run(mcp.call_tool("writer", {"x": 1}))
    assert events == ["check"]


def test_token_check_passes_then_body_runs() -> None:
    events: list[str] = []
    mcp, r = _registrar(writes_active=True, check=lambda: events.append("check"))

    @r.tool(effect="plan_write", gate="write_token", toolset="core", **_WRITE)
    async def writer(x: int) -> int:
        events.append("body")
        return x * 2

    _content, structured = asyncio.run(mcp.call_tool("writer", {"x": 21}))
    assert structured == {"result": 42}
    assert events == ["check", "body"]


def test_open_tool_never_runs_the_token_check() -> None:
    mcp, r = _registrar(writes_active=True, check=lambda: pytest.fail("checked a read"))

    @r.tool(effect="read", gate="open", toolset="core")
    async def reader() -> int:
        return 1

    asyncio.run(mcp.call_tool("reader", {}))


def test_token_wrapper_keeps_the_published_schema_and_description() -> None:
    """The wrapper must be invisible to the SDK: same input schema, output schema and
    description as the bare handler (``functools.wraps`` + ``__wrapped__``)."""

    async def handler(item_id: str, dx: float, dy: float = 0.0) -> dict[str, float]:
        """Move something.

        Args:
            item_id: The id.
        """
        return {"dx": dx, "dy": dy}

    open_mcp, open_r = _registrar(writes_active=True)
    open_r.tool(effect="read", gate="open", toolset="core")(handler)
    gated_mcp, gated_r = _registrar(writes_active=True)
    gated_r.tool(effect="plan_write", gate="write_token", toolset="core", **_WRITE)(handler)
    (bare,) = asyncio.run(open_mcp.list_tools())
    (wrapped,) = asyncio.run(gated_mcp.list_tools())
    assert wrapped.name == bare.name == "handler"
    assert wrapped.description == bare.description
    assert wrapped.inputSchema == bare.inputSchema
    assert wrapped.outputSchema == bare.outputSchema


def test_sync_handler_is_refused() -> None:
    _mcp, r = _registrar(writes_active=True)

    def blocking() -> int:
        return 1

    for decorate in (
        r.tool(effect="read", gate="open", toolset="core"),
        r.resource("test://sync"),
        r.prompt(name="sync"),
    ):
        with pytest.raises(RegistrationError, match="async def"):
            decorate(blocking)  # type: ignore[type-var]
    assert r.registrations == ()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"effect": "write", "gate": "open", "toolset": "core"},
        {"effect": "read", "gate": "token", "toolset": "core"},
        {"effect": "read", "gate": "open", "toolset": "everything"},
        {"effect": "read", "gate": "open", "toolset": "core", "additive": True},
        {"effect": "read", "gate": "open", "toolset": "core", "idempotent": True},
        {"effect": "plan_write", "gate": "write_token", "toolset": "core"},
        {"effect": "plan_write", "gate": "write_token", "toolset": "core", "additive": True},
        {"effect": "file", "gate": "write_token", "toolset": "files", "idempotent": True},
    ],
    ids=[
        "effect",
        "gate",
        "toolset",
        "additive-on-read",
        "idempotent-on-read",
        "write-states-neither",
        "write-without-idempotent",
        "write-without-additive",
    ],
)
def test_bad_metadata_is_refused(kwargs: dict[str, Any]) -> None:
    _mcp, r = _registrar(writes_active=True)
    with pytest.raises(RegistrationError):
        r.tool(**kwargs)


def test_registrations_are_recorded_in_order() -> None:
    _mcp, r = _registrar(writes_active=True)

    @r.tool(effect="read", gate="open", toolset="garden")
    async def first() -> int:
        return 1

    @r.resource("test://second", mime_type="application/json")
    async def second() -> dict[str, Any]:
        return {}

    @r.prompt(name="third")
    async def third() -> str:
        return ""

    kinds = [(x.kind, x.name, x.module) for x in r.registrations]
    assert kinds == [
        ("tool", "first", __name__),
        ("resource", "test://second", __name__),
        ("prompt", "third", __name__),
    ]
    tool = r.registrations[0]
    assert (tool.effect, tool.gate, tool.toolset) == ("read", "open", "garden")
    assert r.registrations[1].effect is None and r.registrations[1].toolset is None


# --- the metadata of the real surface --------------------------------------------

#: Hand-written, like the two sets below: deriving them from the registry would make
#: the test prove nothing. The tools that only ADD and change nothing that exists;
#: every other changing tool is ``destructiveHint`` (MCP: ``false`` means "performs
#: only additive updates"). Not here, on purpose: ``add_vertex`` (on a bed it
#: re-decides which plants the reshaped bed holds, so it can unlink one),
#: ``create_layer`` (it also switches the active layer) and ``undo``/``redo``.
ADDITIVE = frozenset({
    "create_object", "add_manual_task", "record_soil_test", "record_lab_soil_test",
    # #832: duplicate and paste only add copies; the originals and the clipboard stay
    "duplicate_objects", "paste_objects",
    "create_linear_array", "create_grid_array", "create_circular_array",
    "create_array_along_path",
    # #818: each only adds one new object
    "create_construction_line", "create_construction_circle", "create_text",
    "create_arc", "create_bezier", "offset_object",
    # #820: the three tools that add one record and change nothing that exists
    "add_pest_log", "add_harvest_record", "add_journal_note",
    # #833: an image is only added; the food-forest layers are only added
    "import_background_image", "create_food_forest_layers",
    # #822: a new list, an imported list (always a new one) and a new guild only add
    "create_plant_list", "import_plant_list", "insert_guild",
    # #823: a DXF import only adds objects (and layers the plan lacks)
    "import_dxf",
    # #834: an online search changes nothing at all. Not idempotent on purpose: every
    # repeat spends the user's API quota, so it is not offered as retry-safe
    "search_plants_online",
    # #826: a reference point (create only adds one; an edit repeated is refused as unchanged)
    "create_reference_point",
    # #826: a plant grid only adds its plants (and their group); a plant's bed link is
    # decided inside the one create, as create_object's is
    "create_plant_grid",
    # #1179 & #1172: single-plant placement and coordinate climate lookup
    "place_plant",
    "lookup_location_climate",
    # #767: the whole library import only adds missing entries (a repeat is all skipped)
    "import_library",
})

#: The changing tools whose repeat with the same arguments changes nothing more
#: (the rule is in ``agent_api/registry.py``). Not here, on purpose: ``move_object``,
#: ``rotate_object`` (``relative=True`` accumulates), ``arrange_object``
#: (``bring_forward`` steps again), ``delete_vertex`` (the index then names the next
#: vertex), ``add_vertex``, the three additive tools, ``create_layer``, ``undo``,
#: ``redo``, ``save_plan`` (a relative path resolves against the open file and the save
#: moves the open file), ``new_plan`` (a fresh plan has fresh layer ids), ``open_plan`` (a file
#: without layers gets fresh default layers, a duplicate item id is re-minted) and
#: ``set_succession_plan`` (each write gives the slots fresh ids).
IDEMPOTENT_WRITES = frozenset(
    {
        "export_pdf",
        "export_dxf",
        "export_csv",
        # #823: the same call writes the same file again / finds the list already empty
        # (refused); print_plan and import_dxf repeat their effect, so they are not here
        "export_png",
        "export_svg",
        "save_plan_as_template",
        "clear_recent_plans",
        "edit_manual_task",
        "delete_manual_task",
        "set_species",
        "set_plant_recipe",
        "set_parent_bed",
        "resize_object",
        "set_vertex",
        "set_object_layer",
        "set_objects_layer",  # #826 group B; the same move again is refused
        "rename_layer",
        "delete_layer",
        "set_active_layer",
        "set_layer_property",
        "reorder_layers",  # #813; the same order again is refused ("unchanged")
        "set_object_position",
        "delete_object",
        # #1041: the same georeference again is refused ("unchanged"), and a second clear
        # finds nothing to clear; calibrate_georeference is not listed (append=True
        # accumulates), though a repeat of the same points is refused too.
        "set_georeference",
        "clear_georeference",
        # #816: a repeat of the same call is refused ("unchanged"), plan untouched
        # (pinned by tests/unit/test_property_operations.py)
        "set_object_properties",
        "change_object_type",
        "set_plant_details",
        # #1043: the same value again returns changed=false and pushes no undo step
        "set_object_height",
        # #832: a second copy_objects of the same objects leaves the clipboard as it was
        "copy_objects",
        # #832: the same species again is refused ("already has"), plan untouched
        "replace_species",
        # #818: the same geometry again is refused ("already has exactly that geometry")
        "set_curve_geometry",
        # #817: the same align / distribute again moves nothing (within the round-trip
        # tolerance) and is refused ("already aligned" / "already equally spaced")
        "align_objects",
        "distribute_objects",
        # #819: a repeat is refused (already locked / not locked / unchanged value /
        # unknown id after the removal), plan untouched
        "edit_constraint_value",
        "remove_constraints",
        "lock_object_position",
        "unlock_object_position",
        # #820: a repeat is refused (the record is gone, or the values are unchanged)
        "delete_pest_log",
        "delete_harvest_record",
        "edit_soil_test",
        "edit_lab_soil_test",  # #1169: a repeat is refused ("already has those values")
        "convert_lab_soil_test_to_kit",  # #1190: a repeat is refused (no longer a lab test)
        "delete_soil_test",
        "delete_journal_note",
        # #821: a repeat is refused ("already has", "unchanged", "no stored dates"),
        # plan untouched
        "set_task_status",
        "set_propagation_dates",
        "reset_propagation_dates",
        "set_planting_records",
        "set_amendment_preferences",
        "set_shopping_item",
        # #833: a repeat is refused (unchanged / unknown id / the season file exists),
        # plan and files untouched. Not here: create_food_forest_layers (additive, which
        # the rule keeps apart from idempotent), calibrate_background_image
        # (the points are measured on the image as it is, so a repeat rescales again) and
        # import_background_image (a second call adds a second image).
        "set_garden_location",
        "clear_garden_location",
        "set_canvas_size",
        "set_guides",
        "set_background_image",
        "remove_background_image",
        "create_season",
        "set_permaculture_auto_assign",
        # #822: a repeat is refused (the entry or list is gone, already listed or already in
        # that state, or the note and the species data are unchanged), the stores untouched
        # (run against the real app in tests/integration/test_agent_libraries.py and
        # test_agent_guilds.py)
        "rename_plant_list",
        "delete_plant_list",
        "add_plant_list_entry",
        "update_plant_list_entry",
        "remove_plant_list_entry",
        "set_favorite",
        "delete_seed_packet",
        "delete_custom_plant",
        "save_guild_template",
        "add_to_guild",
        "remove_from_guild",
        # #834: the same record again is refused ("already has exactly this species
        # record"), plan untouched
        "apply_online_species",
        # #824: the same value, view, selection or tool again leaves the app as the first
        # call did (run in tests/integration/test_agent_view_and_settings.py)
        "set_app_setting",
        "set_view_state",
        "set_selection",
        "set_active_tool",
        # #835: the 3D view's setters leave the view as the first call left it (a repeat
        # that changes nothing is refused); set_3d_years_ahead (moves on) and
        # record_3d_tour (a second run) are not here
        "set_workspace_mode",
        "reset_3d_view",
        "set_3d_walk",
        "set_3d_analysis",
        "set_3d_weather",
        "set_3d_photo_mode",
        "save_3d_photo",
        "cancel_3d_recording",
        # #826: the same angle again is refused ("already lies at"), plan untouched
        "set_north_orientation",
        # #826: a repeat is refused (already kept, already named, no such tour), plan untouched
        "save_camera_tour",
        "rename_camera_tour",
        "delete_camera_tour",
        # #826: a reference point (create only adds one; an edit repeated is refused as unchanged)
        "edit_reference_point",
        # #1171, #1172, #1173: polygon scale, shopping list PDF export, and 3D camera positioning
        "scale_polygon",
        "export_shopping_list_pdf",
        "set_3d_camera",
        # #767: exporting twice writes the same deterministic archive; importing twice
        # skips every existing entry and changes nothing
        "export_library",
        "import_library",
    }
)


@pytest.fixture(scope="module")
def surface() -> Any:
    return build_server(_inert_providers(), writes_enabled=True, write_token="tok")


def test_every_tool_states_effect_gate_and_toolset(surface: Any) -> None:
    tools = [x for x in surface.registrations if x.kind == "tool"]
    assert len(tools) == 239  # +5 backlog package tools (#1171 scale_polygon, #1172 export_shopping_list_pdf & lookup_location_climate, #1173 set_3d_camera, #1179 place_plant), +2 #767 library export/import
    for x in tools:
        assert x.effect in EFFECTS, x
        assert x.gate in GATES, x
        assert x.toolset in TOOLSETS, x
        assert x.module.startswith("open_garden_planner.agent_api.tools."), x
    listed = {t.name for t in asyncio.run(surface.list_tools())}
    assert listed == {x.name for x in tools}


def test_every_tools_module_registers_into_the_surface(surface: Any) -> None:
    """Every module in ``agent_api/tools/`` (found on disk, not listed) registers at
    least one tool, resource or prompt, so a new module cannot be left unwired, and
    the guards that read the registrations (idempotent repeats, hints) see it."""
    from pathlib import Path

    import open_garden_planner.agent_api.tools as tools_package

    on_disk = {
        path.stem for path in Path(tools_package.__file__).parent.glob("*.py")
        if path.stem != "__init__"
    }
    registered = {x.module.rsplit(".", 1)[-1] for x in surface.registrations}
    assert on_disk == registered


def test_resources_and_prompts_are_recorded(surface: Any) -> None:
    kinds = [x.kind for x in surface.registrations]
    assert kinds.count("resource") == 7
    assert kinds.count("prompt") == 6


def test_every_tool_carries_all_four_hints(surface: Any) -> None:
    effects = {x.name: x.effect for x in surface.registrations if x.kind == "tool"}
    for tool in asyncio.run(surface.list_tools()):
        hints = tool.annotations
        assert hints is not None, tool.name
        for field in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
            assert getattr(hints, field) is not None, (tool.name, field)
        read = effects[tool.name] == "read"
        assert hints.readOnlyHint is read, tool.name
        assert hints.destructiveHint is (not read and tool.name not in ADDITIVE), tool.name
        assert hints.idempotentHint is (read or tool.name in IDEMPOTENT_WRITES), tool.name
        assert hints.openWorldHint is (effects[tool.name] == "network"), tool.name


def test_file_tools_are_file_effect_behind_the_token(surface: Any) -> None:
    record = {x.name: x for x in surface.registrations if x.kind == "tool"}
    for name in ("save_plan", "export_pdf", "export_dxf", "export_csv"):
        assert (record[name].effect, record[name].gate, record[name].toolset) == (
            "file", "write_token", "files"
        ), name


def test_every_open_tool_is_a_read(surface: Any) -> None:
    """Today every tool without the token only reads; a write that is open would be a
    gate hole (ADR-036)."""
    for x in surface.registrations:
        if x.kind == "tool" and x.gate == "open":
            assert x.effect == "read", x.name


def test_the_hand_written_sets_name_real_write_tools(surface: Any) -> None:
    """A renamed or removed tool must not leave a stale name in the sets above."""
    writes = {x.name for x in surface.registrations if x.kind == "tool" and x.effect != "read"}
    assert writes >= ADDITIVE
    assert writes >= IDEMPOTENT_WRITES
    # #767: importing a library is additive and a repeat adds nothing (all skipped).
    assert {"import_library"} == ADDITIVE & IDEMPOTENT_WRITES


def test_the_record_carries_the_declared_hints(surface: Any) -> None:
    record = {x.name: x for x in surface.registrations if x.kind == "tool"}
    assert (record["create_object"].additive, record["create_object"].idempotent) == (True, False)
    assert record["create_object"].destructive is False
    assert (record["delete_object"].additive, record["delete_object"].idempotent) == (False, True)
    assert record["delete_object"].destructive is True
    reader = record["get_plan_summary"]
    assert (reader.additive, reader.idempotent, reader.destructive) == (None, True, False)
    resource = next(x for x in surface.registrations if x.kind == "resource")
    assert (resource.additive, resource.idempotent, resource.destructive) == (None, None, False)
