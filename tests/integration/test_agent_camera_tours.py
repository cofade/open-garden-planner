"""The plan's saved camera tours over MCP (#826 group A; #737).

``list_camera_tours``, ``save_camera_tour``, ``rename_camera_tour`` and
``delete_camera_tour`` through a real MCP client over the app's own provider graph: the
same operations the Camera Tour dialog's buttons run, one undo step each, and no 3D view
needed. The dialog's side is ``tests/integration/test_tour_persistence.py``.
"""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.camera_tours import tour_from_request
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN, _run
from tests.unit.test_camera_tours import flight, orbit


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


def test_tours_over_mcp_are_one_undo_step_each(window: GardenPlannerApp, qtbot: Any) -> None:
    pm = window._project_manager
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
            for label, tool, args in (
                ("saved", "save_camera_tour", flight().to_dict()),
                ("orbit", "save_camera_tour", orbit().to_dict()),
                ("listed", "list_camera_tours", {}),
                ("taken", "save_camera_tour", {**flight().to_dict(), "duration_s": 30.0}),
                ("renamed", "rename_camera_tour", {"name": "drone", "new_name": "Overview"}),
                ("deleted", "delete_camera_tour", {"name": "Promo Flight"}),
                ("unknown", "delete_camera_tour", {"name": "Promo Flight"}),
                ("undone", "undo", {}),
            ):
                calls[label] = await session.call_tool(tool, args)

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    # what the tools return is what save_camera_tour takes: read, change, write back
    assert tour_from_request(calls["saved"].structuredContent["tour"]) == flight()
    listed = calls["listed"].structuredContent
    assert [tour_from_request(tour) for tour in listed["tours"]] == [flight(), orbit()]
    assert listed["max_tours"] == 50
    taken = calls["taken"]
    assert taken.isError and "Pass replace=true" in taken.content[0].text
    assert calls["renamed"].structuredContent["previous_name"] == "Drone"
    unknown = calls["unknown"]
    assert unknown.isError and "has no camera tour named" in unknown.content[0].text
    assert calls["undone"].structuredContent["command_description"] == "Delete camera tour"
    assert [tour.name for tour in pm.camera_tours] == ["Promo Flight", "Overview"]
    assert manager.undo_depth == depth + 3, "save, save, rename (the delete was undone)"
    for _ in range(3):
        manager.undo()
    assert pm.camera_tours == ()
