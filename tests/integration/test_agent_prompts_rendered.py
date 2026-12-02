"""Every MCP prompt renders over the app's own provider graph (#813).

Since #813 a prompt reaches the plan through ``providers.call(name, ...)`` and the app's
dispatcher. The D3 prompts (``plan-polyculture-bed``, ``plan-succession``) were only
ever listed by the tests, never rendered; this drives all six through a real MCP
client against a real window with a bed and two plants, so each one's provider calls,
argument shapes and curated models are exercised end to end.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from tests.agent_api_helpers import start_server
from tests.operation_calls import call_op


@pytest.fixture
def garden(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    scene = win.canvas_scene
    bed = RectangleItem(0, 0, 400, 300, object_type=ObjectType.GARDEN_BED,
                        layer_id=scene.active_layer.id)
    scene.addItem(bed)
    for x, species in ((100, "Tomato"), (250, "Basil")):
        plant = CircleItem(x, 150, 20, object_type=ObjectType.PERENNIAL,
                           layer_id=scene.active_layer.id)
        scene.addItem(plant)
        call_op(win, "set_parent_bed", item_id=str(plant.item_id), bed_id=str(bed.item_id))
        call_op(
            win, "set_species",
            item_id=str(plant.item_id),
            species=species,
            apply_database_size=True,
        )
    try:
        yield win, str(bed.item_id)
    finally:
        win._stop_agent_api()


def _render(win: GardenPlannerApp, calls: list[tuple[str, dict[str, Any]]],
            qtbot: Any) -> dict[str, Any]:
    server, _ = start_server(win._agent_host.build_dispatcher())
    out: dict[str, Any] = {}

    async def body() -> None:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client

        async with (
            streamablehttp_client(server.url) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            for name, arguments in calls:
                result = await session.get_prompt(name, arguments)
                out[name] = "".join(
                    getattr(message.content, "text", "") for message in result.messages
                )

    def drive() -> None:
        try:
            asyncio.run(body())
        except Exception as exc:  # surfaced below, on the test's thread
            out["error"] = exc
        finally:
            out["done"] = True

    threading.Thread(target=drive, name="mcp-prompt-test-client").start()
    try:
        qtbot.waitUntil(lambda: out.get("done", False), timeout=60000)
    finally:
        server.stop()
    assert out.get("error") is None, out.get("error")
    return out


def test_every_prompt_renders_over_the_dispatcher(garden: Any, qtbot: Any) -> None:
    win, bed_id = garden
    out = _render(win, [
        ("audit-plan", {}),
        ("describe-garden", {}),
        ("plan-polyculture-bed", {"bed_id": bed_id}),
        ("plan-succession", {"bed_id": bed_id}),
        ("plan-my-week", {"today": "2026-05-01"}),
        ("plan-soil-amendments", {"bed_id": bed_id}),
    ], qtbot)
    for name in ("audit-plan", "describe-garden", "plan-polyculture-bed", "plan-succession",
                 "plan-my-week", "plan-soil-amendments"):
        assert out[name].strip(), name
    assert bed_id in out["plan-polyculture-bed"]
    assert bed_id in out["plan-succession"]
    assert bed_id in out["plan-soil-amendments"]


def test_a_prompt_for_an_unknown_bed_still_renders(garden: Any, qtbot: Any) -> None:
    """The polyculture brief of an id that names no bed says so instead of failing."""
    win, _bed_id = garden
    out = _render(win, [("plan-polyculture-bed",
                         {"bed_id": "00000000-0000-0000-0000-000000000000"})], qtbot)
    assert out["plan-polyculture-bed"].strip()
