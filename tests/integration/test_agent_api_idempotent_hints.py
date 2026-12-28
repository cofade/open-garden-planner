"""A tool declared ``idempotent`` really changes nothing more on a repeat (#812).

``idempotentHint`` tells a client it may retry a call blindly. The registrar takes
the hint from each tool's hand-written ``idempotent=`` declaration (the rule is in
``agent_api/registry.py``), so these tests check the declaration against the real
app: every idempotent tool of the layer module, and ``set_object_position`` and
``delete_object`` of the object module, is called twice in a row through a real MCP
client against a production-wired ``GardenPlannerApp``. The first call must change
the plan; the second must leave the layers and the objects exactly as the first
left them (a refusal of the repeat is allowed: it changes nothing). A relative move
is the counter-check that the comparison sees a change at all.
"""

from __future__ import annotations

import asyncio
import base64
import datetime
import re
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.agent_api.providers import stub_dispatcher
from open_garden_planner.agent_api.server import build_server
from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from tests.agent_api_helpers import start_server
from tests.network_fakes import block_internet, configure_keys, install_fake_services

_TOKEN = "idempotent-hints-token"

Body = Callable[[Any, dict[str, Any]], Awaitable[None]]


@pytest.fixture()
def app(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Discard
    )
    window = GardenPlannerApp()
    qtbot.addWidget(window)
    window.canvas_view.set_snap_enabled(False)
    try:
        yield window
    finally:
        window._stop_agent_api()


@pytest.fixture(autouse=True)
def _fake_network(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: Any) -> Any:
    """The network tools (#834) run against fake services, never the internet."""
    guard = block_internet(monkeypatch)
    install_fake_services(monkeypatch, cache_dir=tmp_path_factory.mktemp("companions"))
    configure_keys(trefle=True, permapeople=True, google=True)
    yield
    assert guard.attempts == [], guard.attempts


def _drive(url: str, body: Body, out: dict[str, Any]) -> None:
    async def run() -> None:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client as http_client

        headers = {"Authorization": f"Bearer {_TOKEN}"}
        async with (
            http_client(url, headers=headers) as (read, write, _),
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


def _run(app: GardenPlannerApp, body: Body, qtbot: Any) -> dict[str, Any]:
    server, _ = start_server(
        app._agent_host.build_dispatcher(), write_token=_TOKEN, writes_enabled=True
    )
    out: dict[str, Any] = {}
    try:
        threading.Thread(
            target=_drive, args=(server.url, body, out), name="mcp-idempotent-client"
        ).start()
        qtbot.waitUntil(lambda: out.get("done", False), timeout=30000)
    finally:
        server.stop()
    assert out.get("error") is None, out.get("error")
    return out


async def _state(session: Any) -> tuple[Any, Any]:
    layers = await session.call_tool("list_layers", {})
    objects = await session.call_tool("list_objects", {})
    assert not layers.isError and not objects.isError
    return layers.structuredContent, objects.structuredContent


async def _ok(session: Any, name: str, args: dict[str, Any]) -> dict[str, Any]:
    result = await session.call_tool(name, args)
    assert not result.isError, (name, result.content)
    return dict(result.structuredContent)


def _idempotent_tools_of(module: str | None) -> set[str]:
    """The idempotent changing tools a module declares (every module's for ``None``),
    from the registrar's record."""
    inert = stub_dispatcher()
    mcp = build_server(inert, writes_enabled=True, write_token=_TOKEN)
    return {
        x.name
        for x in mcp.registrations
        if x.kind == "tool"
        and x.effect != "read"
        and x.idempotent
        and (module is None or x.module == f"open_garden_planner.agent_api.tools.{module}")
    }


def test_each_idempotent_layer_and_object_tool_changes_nothing_on_a_repeat(
    app: GardenPlannerApp, qtbot: Any
) -> None:
    async def body(session: Any, out: dict[str, Any]) -> None:
        base_layers, _objects = await _state(session)
        base_layer = base_layers["result"][0]["layer_id"]
        layer = (await _ok(session, "create_layer", {"name": "Idem"}))["layer_id"]
        item = (
            await _ok(
                session,
                "create_object",
                {"object_type": "TREE", "x": 800.0, "y": 600.0, "radius": 45.0},
            )
        )["item_id"]
        # list_layers lists top first; reorder_layers takes bottom to top, so handing
        # it the listed order reverses the stack (there are at least two layers).
        top_first = [x["layer_id"] for x in (await _state(session))[0]["result"]]

        repeats: list[tuple[str, dict[str, Any]]] = [
            ("set_object_layer", {"item_id": item, "layer_id": base_layer}),
            # #826: the selection's Move to Layer; then back, before the layer goes
            ("set_objects_layer", {"item_ids": [item], "layer_id": layer}),
            ("set_object_layer", {"item_id": item, "layer_id": base_layer}),
            ("rename_layer", {"layer_id": layer, "name": "Renamed"}),
            ("set_layer_property", {"layer_id": layer, "opacity": 0.5}),
            ("set_active_layer", {"layer_id": base_layer}),
            ("reorder_layers", {"layer_ids": top_first}),
            ("set_object_position", {"item_id": item, "x": 900.0, "y": 700.0}),
            ("delete_layer", {"layer_id": layer}),
        ]
        out["seen"] = []
        for name, args in repeats:
            before = await _state(session)
            await _ok(session, name, args)
            after_first = await _state(session)
            assert after_first != before, f"{name}'s first call changed nothing"
            await session.call_tool(name, args)  # may be refused: that is no change
            assert await _state(session) == after_first, f"{name} is not idempotent"
            out["seen"].append(name)

        # The counter-check: a relative move is not idempotent, and the comparison
        # above would have seen it.
        await _ok(session, "move_object", {"item_id": item, "dx": 10.0, "dy": 0.0})
        after_first = await _state(session)
        await _ok(session, "move_object", {"item_id": item, "dx": 10.0, "dy": 0.0})
        assert await _state(session) != after_first

        before = await _state(session)
        await _ok(session, "delete_object", {"item_id": item})
        after_first = await _state(session)
        assert after_first != before
        again = await session.call_tool("delete_object", {"item_id": item})
        assert again.isError  # an unknown id now: refused, nothing changes
        assert await _state(session) == after_first
        out["seen"].append("delete_object")

    out = _run(app, body, qtbot)
    # Every idempotent tool the layer module declares is exercised here, so a new
    # one cannot be declared idempotent without being checked.
    assert _idempotent_tools_of("layers") <= set(out["seen"])
    assert {"set_object_position", "delete_object"} <= set(out["seen"])


# ---------------------------------------------------------------------------
# The rest of the idempotent tools: species, parent bed, resize, vertex, manual
# tasks and the three exports. One parametrised case each, so a hint cannot be
# declared without a repeat being run.
# ---------------------------------------------------------------------------

#: What a case hands back: the repeated call, the objects whose full detail is part of
#: the compared state, and (file tools) the files that call writes.
Case = tuple[str, dict[str, Any], list[str], list[Path]]
#: What the GUI thread prepared before the client runs (a text note: no tool creates one).
Gui = dict[str, str]
Setup = Callable[[Any, Path, Gui], Awaitable[Case]]

_ISO_TIME = rb"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?"
_UUID = rb"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"

#: What a repeat is allowed to differ in, per file suffix, and nothing else: a mask
#: that covered ids as well would let a tool that re-mints them pass. A drawing's
#: creation/update times are Julian dates, it carries GUIDs and ezdxf's own ISO
#: version stamp ("1.4.5 @ <time>"); a PDF writes a ``D:`` creation date, a trailer
#: ``/ID`` (the hex of its XMP document id, whose ``uuid:`` is the one id masked) and
#: XMP times; a CSV has no embedded time, so it is compared byte for byte. ``.ogp`` has no entry on purpose: its
#: only repeat case was ``save_plan``, which is not idempotent (a relative path
#: resolves against the open file and a save moves it, #812), and a file with no
#: entry here is refused rather than compared unmasked.
_MASKS: dict[str, re.Pattern[bytes]] = {
    ".dxf": re.compile(
        rb"(?<=\$TDCREATE)\s+40\s+[\d.]+|(?<=\$TDUPDATE)\s+40\s+[\d.]+"
        rb"|(?<=\$TDUCREATE)\s+40\s+[\d.]+|(?<=\$TDUUPDATE)\s+40\s+[\d.]+|"
        + _ISO_TIME + rb"|" + _UUID
    ),
    ".pdf": re.compile(
        rb"D:\d{14}[^)]*|/ID\s*\[[^\]]*\]|" + _ISO_TIME
        + rb'|(?<=xmpMM:DocumentID="uuid:)' + _UUID
    ),
    ".csv": re.compile(rb"(?!)"),  # matches nothing: a CSV is compared as written
    # #823: a PNG and an SVG hold no time and are compared as written. A TEMPLATE
    # (``save_plan_as_template``, the only ``.ogp`` repeat case) carries its write time and
    # nothing else that differs: its item ids are the open plan's own, so ids stay unmasked.
    ".png": re.compile(rb"(?!)"),
    ".svg": re.compile(rb"(?!)"),
    ".ogp": re.compile(_ISO_TIME),
}


def _masked(path: Path) -> bytes:
    """The file's bytes without the times its suffix allows to differ."""
    return _MASKS[path.suffix.lower()].sub(b"<t>", path.read_bytes())


def _file_state(files: list[Path], root: Path) -> tuple[Any, ...]:
    """The folder's file set, and each written file's bytes without embedded times."""
    names = sorted(p.name for p in root.iterdir())
    return (names, [_masked(p) for p in files if p.is_file()])


async def _plan_state(session: Any, ids: list[str]) -> tuple[Any, ...]:
    """Layers, the object list, each named object in full (its detail, geometry,
    properties and plant details: get_object shows no stroke, font or plant notes)
    and the tasks."""
    parts: list[Any] = list(await _state(session))
    for item in ids:
        detail = await session.call_tool("get_object", {"item_id": item})
        assert not detail.isError, detail.content
        parts.append(detail.structuredContent)
        for read in ("get_geometry", "list_object_properties", "get_plant_details"):
            answer = await session.call_tool(read, {"item_id": item})
            parts.append(None if answer.isError else answer.structuredContent)
    tasks = await session.call_tool("get_tasks", {})
    assert not tasks.isError, tasks.content
    parts.append(tasks.structuredContent)
    calendar = await session.call_tool("get_task_calendar", {})  # moved propagation dates (#821)
    assert not calendar.isError, calendar.content
    parts.append(calendar.structuredContent)
    # The plan's own settings (#833): the canvas size, the location, the guides, the images.
    for setting_read in ("get_plan_summary", "get_garden_location", "list_guides",
                         "get_surroundings", "list_background_images"):
        setting = await session.call_tool(setting_read, {})
        assert not setting.isError, setting.content
        content = dict(setting.structuredContent)
        content.pop("is_dirty", None)  # the dirty flag is not a plan setting
        parts.append(content)
    # the garden records (#820) and the plan data of #821 (crop rotation, amendments, shopping)
    for records_read in ("list_pest_logs", "list_harvest_records", "list_soil_tests", "list_journal_notes",
                         "list_planting_records", "get_amendment_preferences", "get_shopping_list"):
        listed = await session.call_tool(records_read, {})
        assert not listed.isError, listed.content
        parts.append(listed.structuredContent)
    georef = await session.call_tool("get_georeference", {})
    assert not georef.isError, georef.content
    parts.append(georef.structuredContent)
    # #826 group A: the plan's north and its saved camera tours
    for group_a_read in ("get_north_orientation", "list_camera_tours"):
        answer = await session.call_tool(group_a_read, {})
        assert not answer.isError, answer.content
        parts.append(answer.structuredContent)
    return tuple(parts)


async def _create(session: Any, **args: Any) -> str:
    return str((await _ok(session, "create_object", args))["item_id"])


async def _case_set_species(session: Any, _tmp: Path, _gui: Gui) -> Case:
    tree = await _create(session, object_type="TREE", x=800.0, y=600.0, radius=45.0)
    return "set_species", {"item_id": tree, "species": "Tomato"}, [tree], []


async def _case_set_parent_bed(session: Any, _tmp: Path, _gui: Gui) -> Case:
    # A plant created inside a bed is linked to it, so the repeated call detaches it.
    bed = await _create(
        session, object_type="RAISED_BED", x=800.0, y=600.0, width=400.0, height=300.0
    )
    tree = await _create(session, object_type="TREE", x=800.0, y=600.0, radius=45.0)
    return "set_parent_bed", {"item_id": tree, "bed_id": None}, [tree, bed], []


async def _case_resize_object(session: Any, _tmp: Path, _gui: Gui) -> Case:
    bed = await _create(
        session, object_type="RAISED_BED", x=800.0, y=600.0, width=400.0, height=300.0
    )
    return "resize_object", {"item_id": bed, "width": 250.0, "height": 150.0}, [bed], []


async def _case_set_vertex(session: Any, _tmp: Path, _gui: Gui) -> Case:
    poly = await _create(
        session,
        object_type="GENERIC_POLYGON",
        points=[[100.0, 100.0], [400.0, 100.0], [400.0, 300.0], [100.0, 300.0]],
    )
    return "set_vertex", {"item_id": poly, "index": 1, "x": 450.0, "y": 80.0}, [poly], []


async def _case_edit_manual_task(session: Any, _tmp: Path, _gui: Gui) -> Case:
    task = (await _ok(session, "add_manual_task", {"title": "Order seed"}))["task_id"]
    args = {"task_id": task, "title": "Order seed potatoes", "notes": "Two kilos"}
    return "edit_manual_task", args, [], []


async def _case_delete_manual_task(session: Any, _tmp: Path, _gui: Gui) -> Case:
    task = (await _ok(session, "add_manual_task", {"title": "Order seed"}))["task_id"]
    return "delete_manual_task", {"task_id": task}, [], []


async def _case_delete_pest_log(session: Any, _tmp: Path, _gui: Gui) -> Case:
    bed = await _create(
        session, object_type="RAISED_BED", x=800.0, y=600.0, width=400.0, height=300.0
    )
    entry = await _ok(session, "add_pest_log", {"target_id": bed, "name": "Aphids"})
    return "delete_pest_log", {"target_id": bed, "record_id": entry["record_id"]}, [bed], []


async def _case_delete_harvest_record(session: Any, _tmp: Path, _gui: Gui) -> Case:
    bed = await _create(
        session, object_type="RAISED_BED", x=800.0, y=600.0, width=400.0, height=300.0
    )
    entry = await _ok(session, "add_harvest_record", {"target_id": bed, "quantity": 2})
    return "delete_harvest_record", {"target_id": bed, "record_id": entry["record_id"]}, [bed], []


async def _case_edit_soil_test(session: Any, _tmp: Path, _gui: Gui) -> Case:
    bed = await _create(
        session, object_type="RAISED_BED", x=800.0, y=600.0, width=400.0, height=300.0
    )
    await _ok(session, "record_soil_test", {"bed_id": bed, "ph": 6.5, "n_level": 2})
    record = (await _ok(session, "list_soil_tests", {"bed_id": bed}))["records"][0]["record_id"]
    args = {"bed_id": bed, "record_id": record, "ph": 7.2, "n_level": 3}
    return "edit_soil_test", args, [bed], []


async def _case_edit_lab_soil_test(session: Any, _tmp: Path, _gui: Gui) -> Case:
    bed = await _create(
        session, object_type="RAISED_BED", x=800.0, y=600.0, width=400.0, height=300.0
    )
    await _ok(session, "record_lab_soil_test",
               {"bed_id": bed, "date": "2026-04-01", "ppm": {"n_ppm": 40.0}, "ph": 6.5})
    record = (await _ok(session, "list_soil_tests", {"bed_id": bed}))["records"][0]["record_id"]
    args = {"bed_id": bed, "record_id": record, "ppm": {"n_ppm": 55.0}, "ph": 6.8}
    return "edit_lab_soil_test", args, [bed], []


async def _case_convert_lab_soil_test_to_kit(session: Any, _tmp: Path, _gui: Gui) -> Case:
    bed = await _create(
        session, object_type="RAISED_BED", x=800.0, y=600.0, width=400.0, height=300.0
    )
    await _ok(session, "record_lab_soil_test",
               {"bed_id": bed, "date": "2026-04-01", "ppm": {"n_ppm": 40.0}, "ph": 6.5})
    record = (await _ok(session, "list_soil_tests", {"bed_id": bed}))["records"][0]["record_id"]
    args = {"bed_id": bed, "record_id": record, "ph": 6.8, "n_level": 2}
    return "convert_lab_soil_test_to_kit", args, [bed], []


async def _case_delete_soil_test(session: Any, _tmp: Path, _gui: Gui) -> Case:
    # the plan-wide default test: list_soil_tests() with no bed is part of the compared state
    await _ok(session, "record_soil_test", {"ph": 6.5})
    record = (await _ok(session, "list_soil_tests", {}))["records"][0]["record_id"]
    return "delete_soil_test", {"record_id": record}, [], []


async def _case_delete_journal_note(session: Any, _tmp: Path, _gui: Gui) -> Case:
    note = await _ok(session, "add_journal_note", {"x": 500.0, "y": 400.0, "text": "Frogs"})
    return "delete_journal_note", {"note_id": note["record_id"]}, [], []


# -- #826 group A --------------------------------------------------------------------

_TOUR_KEYS = [
    {"eye": [0.0, -500.0, 300.0], "target": [500.0, 500.0, 0.0], "fov_deg": 40.0},
    {"eye": [1000.0, -500.0, 300.0], "target": [500.0, 500.0, 0.0], "fov_deg": 40.0},
]
_TOUR = {"name": "Idempotent Flight", "motion": "path", "keys": _TOUR_KEYS, "duration_s": 12.0}


async def _case_set_north_orientation(_session: Any, _tmp: Path, _gui: Gui) -> Case:
    return "set_north_orientation", {"angle_deg": 30.0}, [], []


async def _case_save_camera_tour(_session: Any, _tmp: Path, _gui: Gui) -> Case:
    return "save_camera_tour", {**_TOUR, "replace": True}, [], []


async def _case_rename_camera_tour(session: Any, _tmp: Path, _gui: Gui) -> Case:
    await _ok(session, "save_camera_tour", _TOUR)
    return "rename_camera_tour", {"name": "Idempotent Flight", "new_name": "Renamed"}, [], []


async def _case_delete_camera_tour(session: Any, _tmp: Path, _gui: Gui) -> Case:
    await _ok(session, "save_camera_tour", _TOUR)
    return "delete_camera_tour", {"name": "Idempotent Flight"}, [], []


async def _case_edit_reference_point(session: Any, _tmp: Path, _gui: Gui) -> Case:
    point = await _ok(session, "create_reference_point", {"x": 500.0, "y": 400.0, "name": "A"})
    item = str(point["item_id"])
    return "edit_reference_point", {"item_id": item, "name": "B", "size": 10.0}, [item], []


async def _file_case(session: Any, tmp: Path, tool: str, name: str, **extra: Any) -> Case:
    await _create(session, object_type="TREE", x=800.0, y=600.0, radius=45.0)
    target = tmp / name
    return tool, {"file_path": str(target), **extra}, [], [target]


async def _case_export_pdf(session: Any, tmp: Path, _gui: Gui) -> Case:
    return await _file_case(session, tmp, "export_pdf", "idem.pdf")


async def _case_export_dxf(session: Any, tmp: Path, _gui: Gui) -> Case:
    return await _file_case(session, tmp, "export_dxf", "idem.dxf")


async def _case_export_csv(session: Any, tmp: Path, _gui: Gui) -> Case:
    return await _file_case(session, tmp, "export_csv", "idem.csv", kind="shopping_list")


async def _case_export_png(session: Any, tmp: Path, _gui: Gui) -> Case:
    return await _file_case(session, tmp, "export_png", "idem.png", dpi=72, output_width_cm=10.0)


async def _case_export_svg(session: Any, tmp: Path, _gui: Gui) -> Case:
    return await _file_case(session, tmp, "export_svg", "idem.svg", output_width_cm=10.0)


async def _case_save_plan_as_template(session: Any, tmp: Path, _gui: Gui) -> Case:
    return await _file_case(session, tmp, "save_plan_as_template", "idem.ogp")


async def _case_set_object_properties(session: Any, _tmp: Path, _gui: Gui) -> Case:
    bed = await _create(
        session, object_type="RAISED_BED", x=800.0, y=600.0, width=400.0, height=300.0
    )
    args = {"item_ids": [bed], "properties": {"name": "North", "fill_color": "#4CAF50"}}
    return "set_object_properties", args, [bed], []


async def _case_preset_and_stroke(session: Any, _tmp: Path, _gui: Gui) -> Case:
    # a preset sets the line's colour and width; the stroke values go on top of it
    path = await _create(session, object_type="PATH", points=[[100.0, 100.0], [500.0, 100.0]])
    args = {"item_ids": [path], "properties": {
        "path_fence_style": "GRAVEL_PATH", "stroke_width": 80, "stroke_color": "#112233"}}
    return "set_object_properties", args, [path], []


async def _case_font_size_snaps(_session: Any, _tmp: Path, gui: Gui) -> Case:
    # 50 cm is no whole point: the stored size snaps, and the repeat must see that
    text = gui["text_id"]
    return "set_object_properties", {"item_ids": [text], "properties": {"font_size_cm": 50}}, \
        [text], []


async def _case_change_object_type(session: Any, _tmp: Path, _gui: Gui) -> Case:
    rect = await _create(
        session, object_type="GENERIC_RECTANGLE", x=800.0, y=600.0, width=400.0, height=300.0
    )
    return "change_object_type", {"item_ids": [rect], "object_type": "RAISED_BED"}, [rect], []


async def _case_set_plant_details(session: Any, _tmp: Path, _gui: Gui) -> Case:
    tree = await _create(session, object_type="TREE", x=800.0, y=600.0, radius=45.0)
    args = {"item_id": tree, "details": {"notes": "prune in March",
                                         "planting_date": "2026-03-01"}}
    return "set_plant_details", args, [tree], []


async def _case_set_plant_recipe(session: Any, _tmp: Path, _gui: Gui) -> Case:
    tree = await _create(session, object_type="TREE", x=800.0, y=600.0, radius=45.0)
    args = {"item_id": tree, "recipe": {"crown": {"shape": "vase", "lobe_bias_strength": 0.25}}}
    return "set_plant_recipe", args, [tree], []


async def _case_set_object_height(session: Any, _tmp: Path, _gui: Gui) -> Case:
    house = await _create(session, object_type="HOUSE", x=1500.0, y=1500.0,
                          width=800.0, height=600.0)
    # a repeat returns changed=false with no undo step (#1043's published contract)
    return "set_object_height", {"item_id": house, "height_cm": 520}, [house], []


async def _case_set_curve_geometry(session: Any, _tmp: Path, _gui: Gui) -> Case:
    arc = str((await _ok(session, "create_arc", {
        "start_x": 600.0, "start_y": 500.0, "through_x": 500.0, "through_y": 600.0,
        "end_x": 400.0, "end_y": 500.0}))["item_id"])
    args = {"item_id": arc, "start": [1000.0, 1000.0], "through": [1100.0, 1100.0],
            "end": [1200.0, 1000.0]}
    return "set_curve_geometry", args, [arc], []
async def _constrained_pair(session: Any) -> tuple[str, str, str]:
    """Two rectangles 400 cm apart and a DISTANCE constraint of 300 cm between them."""
    a = await _create(session, object_type="GENERIC_RECTANGLE", x=300.0, y=300.0,
                      width=200.0, height=100.0)
    b = await _create(session, object_type="GENERIC_RECTANGLE", x=700.0, y=300.0,
                      width=200.0, height=100.0)
    added = await _ok(session, "add_constraint", {
        "constraint_type": "DISTANCE", "a_item_id": a, "b_item_id": b, "value": 300.0})
    return a, b, str(added["constraint_id"])


async def _case_edit_constraint_value(session: Any, _tmp: Path, _gui: Gui) -> Case:
    a, b, cid = await _constrained_pair(session)
    return "edit_constraint_value", {"constraint_id": cid, "value": 500.0}, [a, b], []


async def _case_remove_constraints(session: Any, _tmp: Path, _gui: Gui) -> Case:
    a, b, cid = await _constrained_pair(session)
    return "remove_constraints", {"constraint_ids": [cid]}, [a, b], []


async def _case_lock_object_position(session: Any, _tmp: Path, _gui: Gui) -> Case:
    rect = await _create(session, object_type="GENERIC_RECTANGLE", x=300.0, y=300.0,
                         width=200.0, height=100.0)
    return "lock_object_position", {"item_id": rect}, [rect], []


async def _case_unlock_object_position(session: Any, _tmp: Path, _gui: Gui) -> Case:
    rect = await _create(session, object_type="GENERIC_RECTANGLE", x=300.0, y=300.0,
                         width=200.0, height=100.0)
    await _ok(session, "lock_object_position", {"item_id": rect})
    return "unlock_object_position", {"item_id": rect}, [rect], []


async def _case_apply_online_species(session: Any, _tmp: Path, _gui: Gui) -> Case:
    """A tree takes an online record (#834, a fake Trefle); the repeat finds it has it."""
    tree = await _create(session, object_type="TREE", x=800.0, y=600.0, radius=45.0)
    return ("apply_online_species", {"item_id": tree, "source": "trefle", "plant_id": "101"},
            [tree], [])


async def _case_replace_species(session: Any, _tmp: Path, _gui: Gui) -> Case:
    """Two trees take one species (#832); the repeat finds both already have it."""
    trees = [await _create(session, object_type="TREE", x=x, y=600.0, radius=45.0)
             for x in (800.0, 1100.0)]
    return "replace_species", {"item_ids": trees, "species": "Tomato"}, trees, []


#: A 1x1 PNG, so a case can import an image without drawing one off the main thread.
_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)

BERLIN = {"latitude": 52.52, "longitude": 13.405, "last_spring_frost": "05-10"}


async def _case_set_garden_location(session: Any, _tmp: Path, _gui: Gui) -> Case:
    return "set_garden_location", dict(BERLIN), [], []


async def _case_clear_garden_location(session: Any, _tmp: Path, _gui: Gui) -> Case:
    await _ok(session, "set_garden_location", dict(BERLIN))
    return "clear_garden_location", {}, [], []


async def _case_set_surroundings(session: Any, _tmp: Path, _gui: Gui) -> Case:
    return "set_surroundings", {"kind": "gravel", "elevation_cm": 425}, [], []


async def _case_set_canvas_size(session: Any, _tmp: Path, _gui: Gui) -> Case:
    return "set_canvas_size", {"width_cm": 3300.0, "height_cm": 2200.0}, [], []


async def _case_set_guides(session: Any, _tmp: Path, _gui: Gui) -> Case:
    guides = [{"orientation": "vertical", "position_cm": 200.0},
              {"orientation": "horizontal", "position_cm": 100.0}]
    return "set_guides", {"guides": guides}, [], []


async def _imported(session: Any, tmp: Path) -> str:
    path = tmp / "tiny.png"
    path.write_bytes(_TINY_PNG)
    done = await _ok(session, "import_background_image", {"file_path": str(path)})
    return str(done["details"]["image"]["image_id"])


async def _case_set_background_image(session: Any, tmp: Path, _gui: Gui) -> Case:
    image = await _imported(session, tmp)
    return "set_background_image", {"image_id": image, "opacity": 0.5, "locked": True}, [], []


async def _case_remove_background_image(session: Any, tmp: Path, _gui: Gui) -> Case:
    image = await _imported(session, tmp)
    return "remove_background_image", {"image_id": image}, [], []


async def _awkward_rects(session: Any, count: int, *, turned: bool) -> list[str]:
    """Rectangles at fractional positions and sizes, optionally turned: the inputs whose
    repeated align once pushed a ghost step of about 1e-13 cm (package-2 review)."""
    spots = [(100.137, 200.71), (433.3331, 517.29), (812.07, 931.913), (1201.3, 77.1)]
    ids = []
    for i, (x, y) in enumerate(spots[:count]):
        rect = await _create(session, object_type="GENERIC_RECTANGLE", x=x, y=y,
                             width=123.457 + i, height=77.77 + i)
        if turned:
            await _ok(session, "rotate_object", {"item_id": rect, "angle": 33.3 + i})
        ids.append(rect)
    return ids


async def _case_align_objects(session: Any, _tmp: Path, _gui: Gui) -> Case:
    ids = await _awkward_rects(session, 3, turned=False)
    return "align_objects", {"item_ids": ids, "mode": "CENTER_H"}, ids, []


async def _case_align_objects_turned(session: Any, _tmp: Path, _gui: Gui) -> Case:
    ids = await _awkward_rects(session, 3, turned=True)
    return "align_objects", {"item_ids": ids, "mode": "LEFT"}, ids, []


async def _case_distribute_objects(session: Any, _tmp: Path, _gui: Gui) -> Case:
    ids = await _awkward_rects(session, 4, turned=False)
    return "distribute_objects", {"item_ids": ids, "mode": "VERTICAL"}, ids, []


async def _case_distribute_objects_turned(session: Any, _tmp: Path, _gui: Gui) -> Case:
    ids = await _awkward_rects(session, 4, turned=True)
    return "distribute_objects", {"item_ids": ids, "mode": "HORIZONTAL"}, ids, []


def _this_year(month_day: str) -> str:
    return f"{datetime.date.today().year}-{month_day}"


async def _case_set_task_status(session: Any, _tmp: Path, _gui: Gui) -> Case:
    task = (await _ok(session, "add_manual_task", {"title": "Order seed"}))["task_id"]
    return "set_task_status", {"task_id": task, "status": "done"}, [], []


async def _case_set_propagation_dates(session: Any, _tmp: Path, _gui: Gui) -> Case:
    plant = await _create(session, object_type="PERENNIAL", x=800.0, y=600.0, radius=20.0)
    await _ok(session, "set_species", {"item_id": plant, "species": "Tomato"})
    args = {"species_key": "solanum lycopersicum", "step_id": "prick_out",
            "start": _this_year("08-01"), "end": _this_year("08-01")}
    return "set_propagation_dates", args, [plant], []


async def _case_reset_propagation_dates(session: Any, _tmp: Path, _gui: Gui) -> Case:
    name, args, ids, files = await _case_set_propagation_dates(session, _tmp, _gui)
    assert name == "set_propagation_dates"
    await _ok(session, name, args)
    return "reset_propagation_dates", {"species_key": args["species_key"],
                                       "step_id": args["step_id"]}, ids, files


async def _case_set_planting_records(session: Any, _tmp: Path, _gui: Gui) -> Case:
    bed = await _create(
        session, object_type="RAISED_BED", x=800.0, y=600.0, width=400.0, height=300.0
    )
    record = {"year": 2025, "season": "spring", "common_name": "Potato", "family": "Solanaceae"}
    return "set_planting_records", {"bed_id": bed, "records": [record]}, [bed], []


async def _case_set_amendment_preferences(session: Any, _tmp: Path, _gui: Gui) -> Case:
    return "set_amendment_preferences", {"prefer_organic": False}, [], []


async def _case_set_shopping_item(session: Any, _tmp: Path, _gui: Gui) -> Case:
    plant = await _create(session, object_type="PERENNIAL", x=800.0, y=600.0, radius=20.0)
    await _ok(session, "set_species", {"item_id": plant, "species": "Tomato"})
    rows = (await _ok(session, "get_shopping_list", {}))["items"]
    item = next(r["item_id"] for r in rows if r["category"] == "plants")
    return "set_shopping_item", {"item_id": item, "price": 2.5}, [plant], []


async def _case_set_georeference(session: Any, _tmp: Path, _gui: Gui) -> Case:
    # a repeat is refused as "already has this georeference" (#1041): no change
    args = {"origin_lat": 52.52, "origin_lon": 13.405, "origin_x_cm": 100.0, "origin_y_cm": 200.0}
    return "set_georeference", args, [], []


async def _case_clear_georeference(session: Any, _tmp: Path, _gui: Gui) -> Case:
    # a second clear is refused as "nothing to clear" (#1041): no change
    await _ok(session, "set_georeference", {"origin_lat": 52.52, "origin_lon": 13.405})
    return "clear_georeference", {}, [], []


#: The cases, by ``tool`` or ``tool:variant`` (a tool may have several).
_REST: dict[str, Setup] = {
    "set_species": _case_set_species,
    "set_parent_bed": _case_set_parent_bed,
    "resize_object": _case_resize_object,
    "set_vertex": _case_set_vertex,
    "edit_manual_task": _case_edit_manual_task,
    "delete_manual_task": _case_delete_manual_task,
    "delete_pest_log": _case_delete_pest_log,
    "delete_harvest_record": _case_delete_harvest_record,
    "edit_soil_test": _case_edit_soil_test,
    "edit_lab_soil_test": _case_edit_lab_soil_test,
    "convert_lab_soil_test_to_kit": _case_convert_lab_soil_test_to_kit,
    "delete_soil_test": _case_delete_soil_test,
    "delete_journal_note": _case_delete_journal_note,
    "export_pdf": _case_export_pdf,
    "export_dxf": _case_export_dxf,
    "export_csv": _case_export_csv,
    "export_png": _case_export_png,
    "export_svg": _case_export_svg,
    "save_plan_as_template": _case_save_plan_as_template,
    "set_object_properties": _case_set_object_properties,
    "set_object_properties:preset+stroke": _case_preset_and_stroke,
    "set_object_properties:font-size-snap": _case_font_size_snaps,
    "change_object_type": _case_change_object_type,
    "set_plant_details": _case_set_plant_details,
    "set_object_height": _case_set_object_height,
    "set_curve_geometry": _case_set_curve_geometry,
    "replace_species": _case_replace_species,
    "apply_online_species": _case_apply_online_species,
    "align_objects": _case_align_objects,
    "align_objects:turned": _case_align_objects_turned,
    "distribute_objects": _case_distribute_objects,
    "distribute_objects:turned": _case_distribute_objects_turned,
    "edit_constraint_value": _case_edit_constraint_value,
    "remove_constraints": _case_remove_constraints,
    "lock_object_position": _case_lock_object_position,
    "unlock_object_position": _case_unlock_object_position,
    "set_task_status": _case_set_task_status,
    "set_propagation_dates": _case_set_propagation_dates,
    "reset_propagation_dates": _case_reset_propagation_dates,
    "set_planting_records": _case_set_planting_records,
    "set_amendment_preferences": _case_set_amendment_preferences,
    "set_shopping_item": _case_set_shopping_item,
    "set_garden_location": _case_set_garden_location,
    "clear_garden_location": _case_clear_garden_location,
    "set_canvas_size": _case_set_canvas_size,
    "set_surroundings": _case_set_surroundings,
    "set_guides": _case_set_guides,
    "set_background_image": _case_set_background_image,
    "remove_background_image": _case_remove_background_image,
    "set_georeference": _case_set_georeference,
    "clear_georeference": _case_clear_georeference,
    # #826 group A
    "set_north_orientation": _case_set_north_orientation,
    "save_camera_tour": _case_save_camera_tour,
    "rename_camera_tour": _case_rename_camera_tour,
    "delete_camera_tour": _case_delete_camera_tour,
    "edit_reference_point": _case_edit_reference_point,
    "set_plant_recipe": _case_set_plant_recipe,
}
#: The property tools refuse a repeat as ``unchanged`` (ADR-084 addendum, #816).
_REFUSES_REPEAT = {
    "set_object_properties", "change_object_type", "set_plant_details", "set_curve_geometry",
    "replace_species", "align_objects", "distribute_objects", "apply_online_species",
    # #821: each refuses the repeat ("already has ...", "already as asked", "already apply")
    "set_task_status", "set_propagation_dates", "reset_propagation_dates",
    "set_planting_records", "set_amendment_preferences", "set_shopping_item",
    # #833: the repeat is refused ("already exactly that", "already ... that opacity")
    "set_garden_location", "set_canvas_size", "set_surroundings", "set_guides", "set_background_image",
    # #1041: the same georeference again is refused ("already has this georeference");
    # clear_georeference is not listed: its repeat finds nothing to clear (no "already")
    "set_georeference",
    # #826 group A: "already lies at", "already keeps exactly", "already looks and sits"
    "set_north_orientation", "save_camera_tour", "edit_reference_point",
    # #1169: a repeat of a laboratory edit is refused ("already has those values")
    "edit_lab_soil_test",
    # #1040: the same recipe again is refused ("already has this recipe")
    "set_plant_recipe",
}


def _tool(case: str) -> str:
    return case.split(":", 1)[0]
_FILE_TOOLS = {
    "export_pdf", "export_dxf", "export_csv", "export_png", "export_svg", "save_plan_as_template",
}


def _add_text_note(app: GardenPlannerApp) -> Gui:
    """A text note, added on the GUI thread (no Agent API tool creates one)."""
    from open_garden_planner.ui.canvas.items import TextItem

    note = TextItem(300, 300, content="Idempotent")
    app.canvas_scene.addItem(note)
    return {"text_id": str(note.item_id)}


@pytest.mark.parametrize("case", sorted(_REST))
def test_every_other_idempotent_tool_changes_nothing_on_a_repeat(
    case: str, app: GardenPlannerApp, qtbot: Any, tmp_path: Path
) -> None:
    tool = _tool(case)
    gui = _add_text_note(app) if case.endswith("font-size-snap") else {}
    if tool.endswith("propagation_dates"):
        # The calendar derives the propagation steps from a frost date (#821).
        app._project_manager.set_location({
            "latitude": 50.0, "longitude": 8.0,
            "frost_dates": {"last_spring_frost": "04-20", "first_fall_frost": "10-20"},
        })

    async def body(session: Any, out: dict[str, Any]) -> None:
        name, args, ids, files = await _REST[case](session, tmp_path, gui)
        assert name == tool
        before = await _plan_state(session, ids)
        files_before = _file_state(files, tmp_path)
        await _ok(session, name, args)
        after_first = await _plan_state(session, ids)
        files_first = _file_state(files, tmp_path)
        if tool in _FILE_TOOLS:
            assert files_first != files_before, f"{name}'s first call wrote nothing"
            assert all(p.is_file() and p.stat().st_size > 0 for p in files)
        else:
            assert after_first != before, f"{name}'s first call changed nothing"
        repeat = await session.call_tool(name, args)  # may be refused: that is no change
        if tool in _FILE_TOOLS:
            assert repeat.isError is False, (name, repeat.content)  # a file write is not refused
        if tool in _REFUSES_REPEAT:
            # the refusal's code does not cross MCP; its message ("... already ...") does
            text = " ".join(getattr(part, "text", "") for part in repeat.content)
            assert repeat.isError and "already" in text, (name, repeat.content)
        assert await _plan_state(session, ids) == after_first, f"{name} is not idempotent"
        assert _file_state(files, tmp_path) == files_first, f"{name} is not idempotent"
        out["tool"] = name

    out = _run(app, body, qtbot)
    assert out["tool"] == tool


def test_a_repeated_copy_leaves_the_clipboard_as_the_first_copy_did(
    app: GardenPlannerApp, qtbot: Any
) -> None:
    """``copy_objects`` (#832) changes only the in-app clipboard, which no read tool
    shows, so the generic plan comparison cannot see its first call. Here the
    clipboard is read through a paste: after one copy and after a repeat of it, a
    paste brings the same objects (two, not four: a copy replaces the clipboard), and
    neither copy changes the plan."""

    async def body(session: Any, out: dict[str, Any]) -> None:
        ids = [await _create(session, object_type="TREE", x=x, y=600.0, radius=45.0)
               for x in (800.0, 1100.0)]
        before = await _plan_state(session, ids)
        first = await _ok(session, "copy_objects", {"item_ids": ids})
        assert await _plan_state(session, ids) == before, "a copy changed the plan"
        pasted_once = await _ok(session, "paste_objects", {"dx": 0.0, "dy": 500.0})
        await _ok(session, "undo", {})
        repeat = await _ok(session, "copy_objects", {"item_ids": ids})
        assert await _plan_state(session, ids) == before, "a repeated copy changed the plan"
        pasted_twice = await _ok(session, "paste_objects", {"dx": 0.0, "dy": 500.0})
        out["counts"] = (first["stored"], repeat["stored"],
                         pasted_once["count"], pasted_twice["count"])
        out["tool"] = "copy_objects"

    out = _run(app, body, qtbot)
    assert out["counts"] == (2, 2, 2, 2)


def test_a_repeated_create_season_changes_nothing_more(
    app: GardenPlannerApp, qtbot: Any, tmp_path: Path
) -> None:
    """``create_season`` (#833) writes a FILE, so no plan read shows its first call: the
    folder does. A repeat is refused (the file exists) and leaves every file as it was."""
    plan = tmp_path / "Garden_2025.ogp"
    app._project_manager.set_season(2025)
    app._project_manager.save(app.canvas_scene, plan)
    app._project_manager.mark_clean()

    async def body(session: Any, out: dict[str, Any]) -> None:
        await _ok(session, "list_seasons", {})
        first = await _ok(session, "create_season", {"year": 2026})
        files_first = {p.name: p.read_bytes() for p in sorted(tmp_path.iterdir())}
        assert (tmp_path / "Garden_2026.ogp").is_file()
        assert first["undo_description"] is None
        repeat = await session.call_tool("create_season", {"year": 2026})
        assert repeat.isError and "already exists" in repeat.content[0].text
        assert {p.name: p.read_bytes() for p in sorted(tmp_path.iterdir())} == files_first
        out["tool"] = "create_season"

    assert _run(app, body, qtbot)["tool"] == "create_season"


def test_a_repeated_auto_assign_switch_changes_nothing_more(
    app: GardenPlannerApp, qtbot: Any
) -> None:
    """The switch (#833) is project state no read tool shows; the manager is read directly."""

    async def body(session: Any, out: dict[str, Any]) -> None:
        await _ok(session, "set_permaculture_auto_assign", {"enabled": True})
        out["after_first"] = app._project_manager.auto_assign_permaculture_layers
        repeat = await session.call_tool("set_permaculture_auto_assign", {"enabled": True})
        assert repeat.isError and "already on" in repeat.content[0].text
        out["after_repeat"] = app._project_manager.auto_assign_permaculture_layers
        out["tool"] = "set_permaculture_auto_assign"

    out = _run(app, body, qtbot)
    assert out["after_first"] is True and out["after_repeat"] is True


def test_clearing_the_recent_list_twice_leaves_it_as_the_first_call_did(
    app: GardenPlannerApp, qtbot: Any, tmp_path: Path
) -> None:
    """``clear_recent_plans`` (#823) changes only the app-wide recent list, which the
    plan comparison cannot see: here the list itself is read after the first call and
    after a repeat, which is refused as already empty and changes nothing."""
    settings = get_settings()
    saved = list(settings.recent_files)
    settings.recent_files = [str(tmp_path / "a.ogp"), str(tmp_path / "b.ogp")]

    async def body(session: Any, out: dict[str, Any]) -> None:
        before = await _plan_state(session, [])
        first = await _ok(session, "clear_recent_plans", {})
        after_first = (await _ok(session, "list_recent_plans", {}))["plans"]
        repeat = await session.call_tool("clear_recent_plans", {})
        out["counts"] = (first["cleared_count"], len(after_first))
        out["repeat_refused"] = repeat.isError and "already empty" in " ".join(
            getattr(part, "text", "") for part in repeat.content
        )
        out["after_repeat"] = (await _ok(session, "list_recent_plans", {}))["plans"]
        out["plan_unchanged"] = await _plan_state(session, []) == before
        out["tool"] = "clear_recent_plans"

    try:
        out = _run(app, body, qtbot)
    finally:
        settings.recent_files = saved
    assert out["counts"] == (2, 0) and out["repeat_refused"] and out["after_repeat"] == []
    assert out["plan_unchanged"]


def test_an_online_search_and_its_repeat_change_nothing(
    app: GardenPlannerApp, qtbot: Any
) -> None:
    """``search_plants_online`` (#834, a fake Trefle) is ADDITIVE without adding: it
    changes nothing at all, and both calls answer the same. It is declared NOT
    idempotent anyway, because every repeat spends the user's API quota."""

    async def body(session: Any, out: dict[str, Any]) -> None:
        tree = await _create(session, object_type="TREE", x=800.0, y=600.0, radius=45.0)
        before = await _plan_state(session, [tree])
        first = await _ok(session, "search_plants_online", {"query": "apple"})
        repeat = await _ok(session, "search_plants_online", {"query": "apple"})
        assert await _plan_state(session, [tree]) == before, "a search changed the plan"
        out["same"] = first == repeat and bool(first["results"])

    out = _run(app, body, qtbot)
    assert out["same"] is True


#: Idempotent tools with a test of their own above (their effect is not plan state).
_OWN_TESTS: set[str] = {
    "copy_objects", "create_season", "set_permaculture_auto_assign", "clear_recent_plans",
    # #822: the library and guild tools change no plan state; their repeats are run (and
    # compared against the libraries) in tests/integration/test_agent_libraries.py and
    # tests/integration/test_agent_guilds.py.
    "add_plant_list_entry", "update_plant_list_entry", "remove_plant_list_entry",
    "rename_plant_list", "delete_plant_list", "set_favorite", "delete_seed_packet",
    "delete_custom_plant", "save_guild_template", "add_to_guild", "remove_from_guild",
    # #824: view and setting state, repeated in tests/integration/test_agent_view_and_settings.py
    "set_app_setting", "set_view_state", "set_selection", "set_active_tool",
    # #835: the 3D view's setters change no plan state; their repeats are run (and compared
    # against get_3d_state and the files) in tests/integration/test_agent_3d_control.py.
    "set_workspace_mode", "reset_3d_view", "set_3d_walk", "set_3d_camera", "set_3d_walk_pitch", "set_3d_analysis",
    "set_3d_weather", "set_3d_photo_mode", "save_3d_photo", "cancel_3d_recording",
    # #1171, #1172: covered in tests/integration/test_backlog_package_workflows.py
    "scale_polygon", "export_shopping_list_pdf",
    # #767: export writes the same deterministic archive; import adds nothing on a repeat
    # (tests/integration/test_library_export_import.py and the parity scenarios).
    "export_library", "import_library",
}


def test_the_parametrised_cases_cover_every_remaining_idempotent_tool() -> None:
    """A tool declared idempotent in ANY tools module is exercised here or in the
    layer and object test above, so no hint is declared without a repeat being run.
    The modules are not listed: a new one is covered the day it registers a tool."""
    declared = _idempotent_tools_of(None)
    layer_and_object = {
        "set_object_layer", "set_objects_layer", "rename_layer", "set_layer_property",
        "set_active_layer", "reorder_layers", "set_object_position", "delete_layer",
        "delete_object",
    }
    assert declared - layer_and_object - _OWN_TESTS == {_tool(case) for case in _REST}
