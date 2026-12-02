"""``get_north_orientation`` / ``set_north_orientation`` end to end (#826, group A).

File > Set North Orientation and the MCP tool run the same operation; each is one undo
step. The tools are driven through a real MCP client over the app's own provider graph.
"""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtWidgets import QDialog, QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN, _run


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


def test_set_north_over_mcp_is_one_undo_step(window: GardenPlannerApp, qtbot: Any) -> None:
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth
    server, _ = start_server(window._agent_host.build_dispatcher(), write_token=TOKEN,
                             writes_enabled=True)

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            ok = await session.call_tool("set_north_orientation", {"angle_deg": -45.0})
            body.ok = ok.structuredContent  # type: ignore[attr-defined]
            read = await session.call_tool("get_north_orientation", {})
            body.read = read.structuredContent  # type: ignore[attr-defined]
            body.refused = await session.call_tool(  # type: ignore[attr-defined]
                "set_north_orientation", {"angle_deg": 315.0})
            undone = await session.call_tool("undo", {})
            body.undone = undone.structuredContent  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.ok["action"] == "set_north_orientation"  # type: ignore[attr-defined]
    assert body.ok["north_angle_deg"] == 315.0  # type: ignore[attr-defined]
    assert body.read == {"north_angle_deg": 315.0}  # type: ignore[attr-defined]
    refused = body.refused  # type: ignore[attr-defined]
    assert refused.isError and "already lies at 315" in refused.content[0].text
    assert body.undone["command_description"] == "Set north orientation"  # type: ignore[attr-defined]
    assert window._project_manager.north_angle_deg == 0.0
    assert manager.undo_depth == depth


def test_the_menu_entry_runs_the_operation(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dialog's answer goes through ``set_north_orientation``: one step, and the
    operation (not a command built in the handler) made it."""
    from open_garden_planner.ui.dialogs import north_orientation_dialog as module
    from open_garden_planner.ui.operations import plan_setup

    calls: list[float] = []
    real = plan_setup.set_north_orientation

    def spy(ctx: Any, *, angle_deg: float) -> dict[str, Any]:
        calls.append(angle_deg)
        return real(ctx, angle_deg=angle_deg)

    monkeypatch.setattr(plan_setup, "set_north_orientation", spy)
    monkeypatch.setattr(module.NorthOrientationDialog, "exec",
                        lambda _self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(module.NorthOrientationDialog, "angle_deg",
                        property(lambda _self: 120.0))
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    window._on_set_north_orientation()

    assert calls == [120.0]
    assert window._project_manager.north_angle_deg == 120.0
    assert manager.undo_depth == depth + 1
    manager.undo()
    assert window._project_manager.north_angle_deg == 0.0
