"""``create_plant_grid`` end to end (#826 group A).

The Plant Grid tool commits through the same operation the MCP tool runs: one undo step
for the whole grid. The tool is driven through a real MCP client over the app's own
provider graph; the GUI side is ``tests/integration/test_plant_grid_tool.py``, whose
commits can only run the operation (the tool builds no command of its own any more).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.items import RectangleItem
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN, _run

GRID = {"species": "Tomato", "x": 500.0, "y": 400.0, "rows": 2, "columns": 2,
        "width_cm": 200.0, "height_cm": 200.0, "rotation_deg": 90.0}


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    try:
        yield win
    finally:
        win._stop_agent_api()


def test_a_grid_over_mcp_is_one_undo_step(window: GardenPlannerApp, qtbot: Any) -> None:
    bed = RectangleItem(350, 250, 300, 300, object_type=ObjectType.RAISED_BED)
    window.canvas_scene.addItem(bed)
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth
    server, _ = start_server(window._agent_host.build_dispatcher(), write_token=TOKEN,
                             writes_enabled=True)
    calls: dict[str, Any] = {}

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            calls["ok"] = await session.call_tool("create_plant_grid", {**GRID, "group": True})
            calls["outside"] = await session.call_tool(
                "create_plant_grid", {**GRID, "x": 20.0})
            calls["undone"] = await session.call_tool("undo", {})

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    ok = calls["ok"].structuredContent
    assert len(ok["item_ids"]) == 4 and ok["group_id"] is not None
    assert ok["parent_bed_ids"] == [str(bed.item_id)] * 4, "each plant linked to its bed"
    outside = calls["outside"]
    assert outside.isError and "outside the plan" in outside.content[0].text
    assert calls["undone"].structuredContent["command_description"] == ok["undo_description"]
    scene = window.canvas_scene
    assert all(scene.find_item_by_id(UUID(i)) is None for i in ok["item_ids"])
    assert manager.undo_depth == depth
