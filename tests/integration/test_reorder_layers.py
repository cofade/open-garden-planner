"""``reorder_layers`` end to end (#813): the Layers panel's drag and the MCP tool run the
same operation, and each is one undo step.

The tool is driven through a real MCP client over the app's own provider graph (the
dispatcher), as an agent would call it.
"""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.models.layer import Layer
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN, _run


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    for name in ("Paths", "Plants"):
        win.canvas_scene.add_layer(Layer(name=name))
    try:
        yield win
    finally:
        win._stop_agent_api()


def _bottom_to_top(win: GardenPlannerApp) -> list[str]:
    return [str(layer.id) for layer in reversed(win.canvas_scene.layers)]


def test_the_panel_drag_runs_the_operation_as_one_step(window: GardenPlannerApp) -> None:
    before = _bottom_to_top(window)
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth
    dropped_top_first = list(reversed(window.canvas_scene.layers))  # the panel's order

    window._on_layers_reordered(dropped_top_first)

    assert _bottom_to_top(window) == list(reversed(before))
    assert manager.undo_depth == depth + 1
    assert manager.undo_description == "Reorder layers"
    manager.undo()
    assert _bottom_to_top(window) == before


def test_a_drag_that_ends_where_it_started_is_silent(window: GardenPlannerApp) -> None:
    depth = window.canvas_view.command_manager.undo_depth
    window._on_layers_reordered(list(window.canvas_scene.layers))
    assert window.canvas_view.command_manager.undo_depth == depth


def test_reorder_layers_over_mcp_is_one_undo_step(window: GardenPlannerApp, qtbot: Any) -> None:
    before = _bottom_to_top(window)
    wanted = [before[-1], *before[:-1]]  # the top layer goes to the bottom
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
            ok = await session.call_tool("reorder_layers", {"layer_ids": wanted})
            body.ok = ok.structuredContent  # type: ignore[attr-defined]
            refused = await session.call_tool("reorder_layers", {"layer_ids": wanted[:-1]})
            body.refused = refused  # type: ignore[attr-defined]
            undone = await session.call_tool("undo", {})
            body.undone = undone.structuredContent  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.ok["action"] == "reorder_layers"  # type: ignore[attr-defined]
    assert body.ok["undo_description"] == "Reorder layers"  # type: ignore[attr-defined]
    assert body.ok["layer_ids"] == wanted  # type: ignore[attr-defined]
    refused = body.refused  # type: ignore[attr-defined]
    assert refused.isError and "missing" in refused.content[0].text
    assert body.undone["command_description"] == "Reorder layers"  # type: ignore[attr-defined]
    assert _bottom_to_top(window) == before, "one undo restored the order"
    assert manager.undo_depth == depth


def test_the_panel_signal_reaches_the_operation(window: GardenPlannerApp) -> None:
    """The real chain: the Layers panel emits layers_reordered, the app's slot runs
    the operation; a refusal other than "unchanged" is logged, never raised."""
    before = _bottom_to_top(window)
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    window.layers_panel.layers_reordered.emit(list(reversed(window.canvas_scene.layers)))

    assert _bottom_to_top(window) == list(reversed(before))
    assert manager.undo_depth == depth + 1

    # An order missing a layer cannot come from the panel's rows; the slot must not
    # let the refusal escape into the event loop.
    window.layers_panel.layers_reordered.emit(window.canvas_scene.layers[:-1])
    assert manager.undo_depth == depth + 1


def test_list_layers_reversed_is_the_current_order_for_reorder_layers(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    """The documented relationship (round-1 review): list_layers lists top first,
    reorder_layers takes bottom to top, so the reversed listing is the current order and
    reorder_layers refuses it as ``unchanged``; the plan and the undo stack stay as they
    were."""
    before = _bottom_to_top(window)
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
            listed = await session.call_tool("list_layers", {})
            top_first = [layer["layer_id"] for layer in listed.structuredContent["result"]]
            body.top_first = top_first  # type: ignore[attr-defined]
            body.answer = await session.call_tool(  # type: ignore[attr-defined]
                "reorder_layers", {"layer_ids": list(reversed(top_first))})

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert list(reversed(body.top_first)) == before  # type: ignore[attr-defined]
    answer = body.answer  # type: ignore[attr-defined]
    assert answer.isError and "already in that order" in answer.content[0].text
    assert _bottom_to_top(window) == before
    assert manager.undo_depth == depth
