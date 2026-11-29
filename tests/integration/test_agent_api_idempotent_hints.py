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
import threading
from collections.abc import Awaitable, Callable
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

        repeats: list[tuple[str, dict[str, Any]]] = [
            ("set_object_layer", {"item_id": item, "layer_id": base_layer}),
            ("rename_layer", {"layer_id": layer, "name": "Renamed"}),
            ("set_layer_property", {"layer_id": layer, "opacity": 0.5}),
            ("set_active_layer", {"layer_id": base_layer}),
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
