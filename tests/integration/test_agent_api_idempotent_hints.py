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
import re
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.agent_api.providers import AgentProviders
from open_garden_planner.agent_api.server import build_server
from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from tests.agent_api_helpers import start_server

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
        app._build_agent_providers(), write_token=_TOKEN, writes_enabled=True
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


def _idempotent_tools_of(module: str) -> set[str]:
    """The idempotent changing tools a module declares, from the registrar's record."""
    def _never(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("no provider runs while the record is read")

    import dataclasses

    inert = AgentProviders(**{f.name: _never for f in dataclasses.fields(AgentProviders)})
    mcp = build_server(inert, writes_enabled=True, write_token=_TOKEN)
    return {
        x.name
        for x in mcp.registrations
        if x.kind == "tool"
        and x.effect != "read"
        and x.idempotent
        and x.module == f"open_garden_planner.agent_api.tools.{module}"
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
Setup = Callable[[Any, Path], Awaitable[Case]]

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
}


def _masked(path: Path) -> bytes:
    """The file's bytes without the times its suffix allows to differ."""
    return _MASKS[path.suffix.lower()].sub(b"<t>", path.read_bytes())


def _file_state(files: list[Path], root: Path) -> tuple[Any, ...]:
    """The folder's file set, and each written file's bytes without embedded times."""
    names = sorted(p.name for p in root.iterdir())
    return (names, [_masked(p) for p in files if p.is_file()])


async def _plan_state(session: Any, ids: list[str]) -> tuple[Any, ...]:
    """Layers, the object list, each named object in full, its geometry and the tasks."""
    parts: list[Any] = list(await _state(session))
    for item in ids:
        detail = await session.call_tool("get_object", {"item_id": item})
        assert not detail.isError, detail.content
        parts.append(detail.structuredContent)
        geometry = await session.call_tool("get_geometry", {"item_id": item})
        parts.append(None if geometry.isError else geometry.structuredContent)
    tasks = await session.call_tool("get_tasks", {})
    assert not tasks.isError, tasks.content
    parts.append(tasks.structuredContent)
    return tuple(parts)


async def _create(session: Any, **args: Any) -> str:
    return str((await _ok(session, "create_object", args))["item_id"])


async def _case_set_species(session: Any, _tmp: Path) -> Case:
    tree = await _create(session, object_type="TREE", x=800.0, y=600.0, radius=45.0)
    return "set_species", {"item_id": tree, "species": "Tomato"}, [tree], []


async def _case_set_parent_bed(session: Any, _tmp: Path) -> Case:
    # A plant created inside a bed is linked to it, so the repeated call detaches it.
    bed = await _create(
        session, object_type="RAISED_BED", x=800.0, y=600.0, width=400.0, height=300.0
    )
    tree = await _create(session, object_type="TREE", x=800.0, y=600.0, radius=45.0)
    return "set_parent_bed", {"item_id": tree, "bed_id": None}, [tree, bed], []


async def _case_resize_object(session: Any, _tmp: Path) -> Case:
    bed = await _create(
        session, object_type="RAISED_BED", x=800.0, y=600.0, width=400.0, height=300.0
    )
    return "resize_object", {"item_id": bed, "width": 250.0, "height": 150.0}, [bed], []


async def _case_set_vertex(session: Any, _tmp: Path) -> Case:
    poly = await _create(
        session,
        object_type="GENERIC_POLYGON",
        points=[[100.0, 100.0], [400.0, 100.0], [400.0, 300.0], [100.0, 300.0]],
    )
    return "set_vertex", {"item_id": poly, "index": 1, "x": 450.0, "y": 80.0}, [poly], []


async def _case_edit_manual_task(session: Any, _tmp: Path) -> Case:
    task = (await _ok(session, "add_manual_task", {"title": "Order seed"}))["task_id"]
    args = {"task_id": task, "title": "Order seed potatoes", "notes": "Two kilos"}
    return "edit_manual_task", args, [], []


async def _case_delete_manual_task(session: Any, _tmp: Path) -> Case:
    task = (await _ok(session, "add_manual_task", {"title": "Order seed"}))["task_id"]
    return "delete_manual_task", {"task_id": task}, [], []


async def _file_case(session: Any, tmp: Path, tool: str, name: str, **extra: Any) -> Case:
    await _create(session, object_type="TREE", x=800.0, y=600.0, radius=45.0)
    target = tmp / name
    return tool, {"file_path": str(target), **extra}, [], [target]


async def _case_export_pdf(session: Any, tmp: Path) -> Case:
    return await _file_case(session, tmp, "export_pdf", "idem.pdf")


async def _case_export_dxf(session: Any, tmp: Path) -> Case:
    return await _file_case(session, tmp, "export_dxf", "idem.dxf")


async def _case_export_csv(session: Any, tmp: Path) -> Case:
    return await _file_case(session, tmp, "export_csv", "idem.csv", kind="shopping_list")


_REST: dict[str, Setup] = {
    "set_species": _case_set_species,
    "set_parent_bed": _case_set_parent_bed,
    "resize_object": _case_resize_object,
    "set_vertex": _case_set_vertex,
    "edit_manual_task": _case_edit_manual_task,
    "delete_manual_task": _case_delete_manual_task,
    "export_pdf": _case_export_pdf,
    "export_dxf": _case_export_dxf,
    "export_csv": _case_export_csv,
}
_FILE_TOOLS = {"export_pdf", "export_dxf", "export_csv"}


@pytest.mark.parametrize("tool", sorted(_REST))
def test_every_other_idempotent_tool_changes_nothing_on_a_repeat(
    tool: str, app: GardenPlannerApp, qtbot: Any, tmp_path: Path
) -> None:
    async def body(session: Any, out: dict[str, Any]) -> None:
        name, args, ids, files = await _REST[tool](session, tmp_path)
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
        assert await _plan_state(session, ids) == after_first, f"{name} is not idempotent"
        assert _file_state(files, tmp_path) == files_first, f"{name} is not idempotent"
        out["tool"] = name

    out = _run(app, body, qtbot)
    assert out["tool"] == tool


def test_the_parametrised_cases_cover_every_remaining_idempotent_tool() -> None:
    """A tool declared idempotent in any module is exercised here or in the layer and
    object test above, so no hint is declared without a repeat being run."""
    declared: set[str] = set()
    for module in ("plan", "objects", "geometry", "layers", "history", "garden", "files"):
        declared |= _idempotent_tools_of(module)
    layer_and_object = {
        "set_object_layer", "rename_layer", "set_layer_property", "set_active_layer",
        "reorder_layers", "set_object_position", "delete_layer", "delete_object",
    }
    assert declared - layer_and_object == set(_REST)
