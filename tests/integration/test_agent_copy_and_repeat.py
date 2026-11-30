"""Copy, paste, duplicate, arrays, mirror, boolean, find and replace end to end (#832).

Each tool is driven through a real MCP client over the app's own provider graph (the
dispatcher), as an agent would call it, and each GUI entry point that now runs the same
operation is driven through the real window. The two share ONE clipboard and ONE undo
stack, so a Ctrl+C in the window can be pasted by the agent and the other way round.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN, _run


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win.canvas_view.set_snap_enabled(False)
    try:
        yield win
    finally:
        win._stop_agent_api()


def mcp(window: Any, qtbot: Any, calls: list[tuple[str, dict[str, Any]]]) -> list[Any]:
    """Call the tools in order over a real MCP session; return every ``CallToolResult``."""
    server, _ = start_server(window._build_agent_providers(), write_token=TOKEN,
                             writes_enabled=True)
    results: list[Any] = []

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            for name, args in calls:
                results.append(await session.call_tool(name, args))

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()
    return results


def add_rect(window: Any, x: float = 300.0, y: float = 300.0, name: str = "Box") -> RectangleItem:
    item = RectangleItem(x=x, y=y, width=60.0, height=40.0,
                         object_type=ObjectType.GENERIC_RECTANGLE, name=name)
    window.canvas_scene.addItem(item)
    return item


def add_bed_with_plant(window: Any) -> tuple[RectangleItem, CircleItem]:
    bed = RectangleItem(x=500.0, y=500.0, width=300.0, height=200.0,
                        object_type=ObjectType.RAISED_BED, name="Bed")
    window.canvas_scene.addItem(bed)
    plant = CircleItem(center_x=600.0, center_y=600.0, radius=20.0,
                       object_type=ObjectType.PERENNIAL, name="Basil")
    window.canvas_scene.addItem(plant)
    bed.add_child_id(plant.item_id)
    plant.parent_bed_id = bed.item_id
    return bed, plant


def all_ids(window: Any) -> set[str]:
    return {str(i.item_id) for i in window.canvas_scene.items() if hasattr(i, "item_id")}


def centre(window: Any, item_id: str) -> tuple[float, float]:
    item = window.canvas_scene.find_item_by_id(UUID(item_id))
    c = item.sceneBoundingRect().center()
    return round(c.x(), 2), round(c.y(), 2)


def depth(window: Any) -> int:
    return int(window.canvas_view.command_manager.undo_depth)


def _ok(result: Any) -> dict[str, Any]:
    assert not result.isError, result.content[0].text
    return result.structuredContent  # type: ignore[no-any-return]


# ------------------------------------------------------------------ duplicate, copy, paste, cut


def test_duplicate_objects_is_one_undo_step_over_mcp(window: Any, qtbot: Any) -> None:
    source = add_rect(window)
    start = centre(window, str(source.item_id))
    before, d0 = all_ids(window), depth(window)

    duplicated, refused, undone = mcp(window, qtbot, [
        ("duplicate_objects", {"item_ids": [str(source.item_id)], "dx": 100, "dy": -50}),
        ("duplicate_objects", {"item_ids": ["00000000-0000-0000-0000-000000000000"]}),
        ("undo", {}),
    ])

    body = _ok(duplicated)
    (new_id,) = body["item_ids"]
    assert body["action"] == "duplicate_objects" and body["count"] == 1
    assert refused.isError and "No object with id" in refused.content[0].text
    assert _ok(undone)["command_description"] == "Create duplicated objects"
    assert all_ids(window) == before and depth(window) == d0
    assert new_id not in all_ids(window)
    assert start == centre(window, str(source.item_id))


def test_the_window_and_the_agent_share_one_clipboard(window: Any, qtbot: Any) -> None:
    source = add_rect(window)
    start = centre(window, str(source.item_id))
    source.setSelected(True)
    window.canvas_view.copy_selected()  # Ctrl+C in the window
    d0 = depth(window)

    pasted, again = mcp(window, qtbot, [
        ("paste_objects", {"dx": 70, "dy": 30}),
        ("paste_objects", {"dx": 70, "dy": 30}),
    ])

    first, second = _ok(pasted), _ok(again)
    assert depth(window) == d0 + 2
    assert centre(window, first["item_ids"][0]) == (start[0] + 70, start[1] + 30)
    assert centre(window, second["item_ids"][0]) == centre(window, first["item_ids"][0]), (
        "the offset is not cumulative"
    )

    # and the other way round: the agent fills the clipboard, Ctrl+V in the window pastes it
    window.canvas_scene.clearSelection()
    other = add_rect(window, 900.0, 900.0, "Other")
    (copied,) = mcp(window, qtbot, [("copy_objects", {"item_ids": [str(other.item_id)]})])
    assert _ok(copied)["stored"] == 1 and depth(window) == d0 + 2
    window.canvas_view.paste()
    assert depth(window) == d0 + 3
    assert any(i.name == "Other" and i is not other for i in window.canvas_scene.items()
               if isinstance(i, RectangleItem))


def test_cut_objects_deletes_and_fills_the_clipboard_in_one_step(window: Any, qtbot: Any) -> None:
    bed, plant = add_bed_with_plant(window)
    d0, before = depth(window), all_ids(window)

    cut, pasted, undone = mcp(window, qtbot, [
        ("cut_objects", {"item_ids": [str(bed.item_id)], "contained_plants": "delete"}),
        ("paste_objects", {"dx": 1000, "dy": 0}),
        ("undo", {}),
    ])

    assert _ok(cut)["stored"] == 2
    assert bed.scene() is None and plant.scene() is None
    assert _ok(pasted)["count"] == 2
    assert "pasted" in _ok(undone)["command_description"]
    assert depth(window) == d0 + 1, "the paste was undone, the cut remains one step"
    window.canvas_view.command_manager.undo()
    assert all_ids(window) == before and depth(window) == d0


def test_cut_objects_refusals_leave_the_plan_and_the_clipboard(window: Any, qtbot: Any) -> None:
    kept = add_rect(window)
    window.canvas_scene.clearSelection()
    window.canvas_view._clipboard = [{"marker": "old"}]
    before, d0 = all_ids(window), depth(window)

    (bad,) = mcp(window, qtbot, [
        ("cut_objects", {"item_ids": [str(kept.item_id)], "contained_plants": "everything"}),
    ])

    assert bad.isError and "contained_plants must be" in bad.content[0].text
    assert window.canvas_view._clipboard == [{"marker": "old"}]
    assert all_ids(window) == before and depth(window) == d0


def test_paste_with_an_empty_clipboard_is_refused(window: Any, qtbot: Any) -> None:
    window.canvas_view._clipboard = []
    d0 = depth(window)
    (result,) = mcp(window, qtbot, [("paste_objects", {})])
    assert result.isError and "The clipboard is empty" in result.content[0].text
    assert depth(window) == d0


# ----------------------------------------------------------------------- the window's own entries


def test_ctrl_d_runs_the_operation_as_one_step_and_selects_the_copy(window: Any) -> None:
    source = add_rect(window)
    source.setSelected(True)
    d0 = depth(window)
    window.canvas_view.duplicate_selected()
    assert depth(window) == d0 + 1
    assert window.canvas_view.command_manager.undo_description == "Create duplicated objects"
    selected = window.canvas_scene.selectedItems()
    assert len(selected) == 1 and selected[0] is not source
    window.canvas_view.command_manager.undo()
    assert len(all_ids(window)) == 1


@pytest.mark.parametrize("answer", [True, False, None])
def test_ctrl_x_asks_the_delete_bed_question_then_cuts_in_one_step(
    window: Any, monkeypatch: pytest.MonkeyPatch, answer: bool | None
) -> None:
    bed, plant = add_bed_with_plant(window)
    bed.setSelected(True)
    d0 = depth(window)
    monkeypatch.setattr(type(window.canvas_view), "_ask_delete_contained_plants",
                        lambda _self, _selected: answer)
    window.canvas_view._clipboard = []

    window.canvas_view.cut_selected()

    if answer is None:
        assert bed.scene() is window.canvas_scene and depth(window) == d0
        assert window.canvas_view._clipboard == []
        return
    assert depth(window) == d0 + 1 and bed.scene() is None
    assert (plant.scene() is None) is answer
    assert len(window.canvas_view._clipboard) == 2
    window.canvas_view.command_manager.undo()
    assert bed.scene() is window.canvas_scene and plant.scene() is window.canvas_scene
