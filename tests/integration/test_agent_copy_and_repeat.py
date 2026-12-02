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
    server, _ = start_server(window._agent_host.build_dispatcher(), write_token=TOKEN,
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

    # contained_plants is a Literal now (as delete_objects'), so the schema refuses it
    assert bad.isError and "Input should be 'keep' or 'delete'" in bad.content[0].text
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


# -------------------------------------------------------------------------------- arrays


def _new_rect_centres(window: Any, exclude: Any) -> list[tuple[float, float]]:
    out = []
    for item in window.canvas_scene.items():
        if isinstance(item, RectangleItem) and item is not exclude:
            c = item.sceneBoundingRect().center()
            out.append((round(c.x(), 1), round(c.y(), 1)))
    return sorted(out)


def test_a_three_by_four_grid_is_one_undo_step(window: Any, qtbot: Any) -> None:
    """Manual test 7 of the issue (a 3 by 4 grid of a raised bed, 60 cm apart): one Ctrl+Z
    removes all eleven copies."""
    bed = RectangleItem(x=500.0, y=1000.0, width=40.0, height=30.0,
                        object_type=ObjectType.RAISED_BED, name="Bed")
    window.canvas_scene.addItem(bed)
    start = bed.sceneBoundingRect().center()
    before, d0 = all_ids(window), depth(window)

    grid, undone = mcp(window, qtbot, [
        ("create_grid_array", {"item_id": str(bed.item_id), "rows": 3, "cols": 4,
                               "row_spacing_cm": 60, "col_spacing_cm": 60}),
        ("undo", {}),
    ])

    body = _ok(grid)
    assert body["count"] == 11 and body["action"] == "create_grid_array"
    assert _ok(undone)["command_description"] == "Create grid array (12 items)"
    assert all_ids(window) == before and depth(window) == d0
    assert start == bed.sceneBoundingRect().center()


def test_array_tools_place_copies_where_the_description_says(window: Any, qtbot: Any) -> None:
    source = add_rect(window, 800.0, 800.0)
    c0 = source.sceneBoundingRect().center()
    x0, y0 = round(c0.x(), 1), round(c0.y(), 1)
    sid = str(source.item_id)

    linear, grid, circular = mcp(window, qtbot, [
        ("create_linear_array", {"item_id": sid, "count": 2, "spacing_cm": 100, "angle_deg": 90}),
        ("create_grid_array", {"item_id": sid, "rows": 2, "cols": 2, "row_spacing_cm": 200,
                               "col_spacing_cm": 300}),
        ("create_circular_array", {"item_id": sid, "count": 2, "radius_cm": 50}),
    ])

    assert centre(window, _ok(linear)["item_ids"][0]) == (x0, y0 - 100), "90 degrees is SOUTH"
    assert {centre(window, i) for i in _ok(grid)["item_ids"]} == {
        (x0 + 300, y0), (x0, y0 - 200), (x0 + 300, y0 - 200)}, "columns east, rows south"
    # count 2, full sweep, start 0: the original is the circle's east point; the copy is
    # on the opposite (west) point of a circle of radius 50, i.e. 100 WEST of the original.
    assert centre(window, _ok(circular)["item_ids"][0]) == (x0 - 100, y0)


def test_array_along_a_path_over_mcp(window: Any, qtbot: Any) -> None:
    from PyQt6.QtCore import QPointF

    from open_garden_planner.ui.canvas.items import PolylineItem

    lamp = add_rect(window, 100.0, 100.0, "Lamp")
    path = PolylineItem([QPointF(300.0, 800.0), QPointF(1100.0, 800.0)],
                        object_type=ObjectType.PATH)
    window.canvas_scene.addItem(path)
    before, d0 = all_ids(window), depth(window)

    (ok,) = mcp(window, qtbot, [
        ("create_array_along_path", {"item_id": str(lamp.item_id), "path_id": str(path.item_id),
                                     "count": 5}),
    ])
    xs = [centre(window, i)[0] for i in _ok(ok)["item_ids"]]
    assert xs == [300.0, 500.0, 700.0, 900.0, 1100.0]
    both, bad_path, undone = mcp(window, qtbot, [
        ("create_array_along_path", {"item_id": str(lamp.item_id), "path_id": str(path.item_id),
                                     "count": 5, "spacing_cm": 100}),
        ("create_array_along_path", {"item_id": str(path.item_id), "path_id": str(lamp.item_id),
                                     "count": 5}),
        ("undo", {}),
    ])

    assert both.isError and "exactly one of count" in both.content[0].text
    assert bad_path.isError and "path_id must name a polyline" in bad_path.content[0].text
    assert "array" in _ok(undone)["command_description"].lower()
    assert all_ids(window) == before and depth(window) == d0


def test_an_out_of_range_array_is_refused_over_mcp(window: Any, qtbot: Any) -> None:
    source = add_rect(window)
    before, d0 = all_ids(window), depth(window)
    (result,) = mcp(window, qtbot, [
        ("create_linear_array", {"item_id": str(source.item_id), "count": 500, "spacing_cm": 10}),
    ])
    assert result.isError and "count must be a whole number from 2 to 100" in result.content[0].text
    assert all_ids(window) == before and depth(window) == d0


def test_the_grid_dialog_and_the_tool_run_the_same_operation(
    window: Any, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dialog's answer is the operation's parameters: the window's grid array and the
    agent's land the copies on the same cells, each as ONE undo step."""
    from PyQt6.QtWidgets import QDialog

    from open_garden_planner.ui.dialogs import grid_array_dialog as module

    source = add_rect(window, 500.0, 500.0)
    source.setSelected(True)
    d0 = depth(window)
    values = {"rows": 2, "cols": 3, "row_spacing_cm": 150.0, "col_spacing_cm": 200.0,
              "create_constraints": False}
    monkeypatch.setattr(module.GridArrayDialog, "__init__", lambda _self, *_a, **_k: None)
    monkeypatch.setattr(module.GridArrayDialog, "exec", lambda _self: QDialog.DialogCode.Accepted)
    for key, value in values.items():
        monkeypatch.setattr(module.GridArrayDialog, key, property(lambda _s, v=value: v))

    window.canvas_view.create_grid_array()

    assert depth(window) == d0 + 1
    from_dialog = _new_rect_centres(window, source)
    assert len(from_dialog) == 5
    assert len(window.canvas_scene.selectedItems()) == 6, "the original and its copies"
    window.canvas_view.command_manager.undo()

    (result,) = mcp(window, qtbot, [
        ("create_grid_array", {"item_id": str(source.item_id), "rows": 2, "cols": 3,
                               "row_spacing_cm": 150, "col_spacing_cm": 200}),
    ])
    assert _ok(result)["count"] == 5
    assert _new_rect_centres(window, source) == from_dialog


# -------------------------------------------------------------------------------- mirror


def _add_poly(window: Any) -> Any:
    from PyQt6.QtCore import QPointF

    from open_garden_planner.ui.canvas.items import PolygonItem

    poly = PolygonItem(vertices=[QPointF(200, 200), QPointF(300, 200), QPointF(300, 260)],
                       object_type=ObjectType.GENERIC_POLYGON)
    window.canvas_scene.addItem(poly)
    return poly


def _poly_xs(window: Any, item_id: str) -> list[float]:
    item = window.canvas_scene.find_item_by_id(UUID(item_id))
    return sorted(round(item.mapToScene(p).x(), 1) for p in item.polygon())


def test_mirror_objects_copy_and_move_over_mcp(window: Any, qtbot: Any) -> None:
    poly = _add_poly(window)
    pid = str(poly.item_id)
    axis = {"axis_x1": 1000, "axis_y1": 0, "axis_x2": 1000, "axis_y2": 500}
    before, d0 = all_ids(window), depth(window)

    copied, undone = mcp(window, qtbot, [
        ("mirror_objects", {"item_ids": [pid], **axis, "copy": True}),
        ("undo", {}),
    ])
    body = _ok(copied)
    assert body["action"] == "mirror_objects" and body["item_ids"][0] != pid
    assert "irror" in _ok(undone)["command_description"]
    assert all_ids(window) == before and depth(window) == d0

    moved, zero, undone_move = mcp(window, qtbot, [
        ("mirror_objects", {"item_ids": [pid], **axis, "copy": False}),
        ("mirror_objects", {"item_ids": [pid], "axis_x1": 5, "axis_y1": 5,
                            "axis_x2": 5, "axis_y2": 5}),
        ("undo", {}),
    ])
    assert _ok(moved)["item_ids"] == [pid], "Move keeps the id"
    assert zero.isError and "The mirror axis has no length" in zero.content[0].text
    assert _ok(undone_move)["command_description"]
    assert window.canvas_scene.find_item_by_id(UUID(pid)) is poly
    assert _poly_xs(window, pid) == [200.0, 300.0, 300.0]
    assert depth(window) == d0


def test_the_mirror_tool_and_the_agent_tool_reflect_identically(window: Any, qtbot: Any) -> None:
    from unittest.mock import MagicMock

    from PyQt6.QtCore import QPointF, Qt
    from PyQt6.QtGui import QMouseEvent

    from open_garden_planner.core.tools.base_tool import ToolType

    poly = _add_poly(window)
    poly.setSelected(True)
    d0 = depth(window)
    tool_ids = {str(i.item_id) for i in window.canvas_scene.items() if hasattr(i, "item_id")}

    window.canvas_view.tool_manager.set_active_tool(ToolType.MIRROR)
    tool = window.canvas_view.tool_manager.active_tool
    tool._copy_mode = True

    def click() -> Any:
        event = MagicMock(spec=QMouseEvent)
        event.button.return_value = Qt.MouseButton.LeftButton
        event.buttons.return_value = Qt.MouseButton.LeftButton
        event.modifiers.return_value = Qt.KeyboardModifier.NoModifier
        return event

    tool.mouse_press(click(), QPointF(1000, 0))
    tool.mouse_press(click(), QPointF(1000, 500))
    assert depth(window) == d0 + 1, "the tool's mirror is one undo step"
    (from_tool,) = all_ids(window) - tool_ids
    xs_tool = _poly_xs(window, from_tool)
    window.canvas_view.command_manager.undo()

    (result,) = mcp(window, qtbot, [
        ("mirror_objects", {"item_ids": [str(poly.item_id)], "axis_x1": 1000, "axis_y1": 0,
                            "axis_x2": 1000, "axis_y2": 500}),
    ])
    assert _poly_xs(window, _ok(result)["item_ids"][0]) == xs_tool == [1700.0, 1700.0, 1800.0]


# -------------------------------------------------------------------------------- boolean


def _overlapping_pair(window: Any) -> tuple[Any, Any]:
    first = RectangleItem(x=100.0, y=100.0, width=200.0, height=100.0,
                          object_type=ObjectType.GENERIC_RECTANGLE, name="A")
    second = RectangleItem(x=250.0, y=100.0, width=200.0, height=100.0,
                           object_type=ObjectType.GENERIC_RECTANGLE, name="B")
    window.canvas_scene.addItem(first)
    window.canvas_scene.addItem(second)
    return first, second


def test_boolean_objects_union_and_subtract_over_mcp(window: Any, qtbot: Any) -> None:
    a, b = _overlapping_pair(window)
    before, d0 = all_ids(window), depth(window)

    union, undone, linked, subtract = mcp(window, qtbot, [
        ("boolean_objects", {"item_ids": [str(a.item_id), str(b.item_id)],
                             "operation": "union"}),
        ("undo", {}),
        ("boolean_objects", {"item_ids": [str(a.item_id), str(b.item_id)],
                             "operation": "merge"}),
        ("boolean_objects", {"item_ids": [str(b.item_id), str(a.item_id)],
                             "operation": "subtract"}),
    ])

    body = _ok(union)
    assert body["action"] == "boolean_objects" and body["operation"] == "union"
    assert sorted(body["removed_item_ids"]) == sorted([str(a.item_id), str(b.item_id)])
    assert "boolean" in _ok(undone)["command_description"].lower()
    sub = _ok(subtract)
    assert sub["vertex_count"] >= 4 and sub["item_id"] not in before
    assert linked.isError and "operation must be" in linked.content[0].text
    # the subtract is one step; undoing it restores both shapes
    window.canvas_view.command_manager.undo()
    assert all_ids(window) == before and depth(window) == d0


def test_the_window_asks_and_applies_the_shared_boolean_in_stacking_order(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Subtract cuts the shape IN FRONT out of the one behind (the window's deterministic
    order); the confirmation stays in the window."""
    from open_garden_planner.ui.operations.selection import arrange_objects

    a, b = _overlapping_pair(window)
    a.layer_id = b.layer_id = window.canvas_scene.active_layer.id
    # Explicit ranks: A in FRONT of B, so the order is not left to insertion order.
    arrange_objects(window._agent_host.op_context, item_ids=[str(a.item_id)],
                    action="bring_to_front")
    assert a.zValue() > b.zValue()
    a.setSelected(True)
    b.setSelected(True)
    asked: list[str] = []

    def answer(*args: Any, **_kw: Any) -> Any:
        asked.append(args[2])
        return QMessageBox.StandardButton.Ok

    monkeypatch.setattr(QMessageBox, "question", answer)
    d0 = depth(window)

    window.canvas_view.boolean_operation("subtract")

    assert asked == ["Apply boolean subtract?"] and depth(window) == d0 + 1
    (result,) = [i for i in window.canvas_scene.items() if hasattr(i, "item_id")
                 and i not in (a, b)]
    xs = sorted(round(result.mapToScene(p).x()) for p in result.polygon())
    # B (behind) keeps the part A (in front, x 100..300) does not cover: x 300..450
    assert (xs[0], xs[-1]) == (300, 450)
    window.canvas_view.command_manager.undo()
    assert a.scene() is window.canvas_scene and b.scene() is window.canvas_scene


def test_the_window_keeps_its_one_sentence_for_the_linked_causes(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = _overlapping_pair(window)
    b.metadata["guild"] = {"guild_id": "g"}
    a.setSelected(True)
    b.setSelected(True)
    d0 = depth(window)
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: pytest.fail("a refused boolean must not ask"))
    said: list[str] = []
    monkeypatch.setattr(window.canvas_view, "set_status_message", said.append)
    window.canvas_view.boolean_operation("union")
    assert depth(window) == d0
    assert said == ["Boolean operations refuse plants, linked objects, constraints, and "
                    "locked layers"]


# ------------------------------------------------------------------------ find and replace


def _lettuce(window: Any, x: float) -> CircleItem:
    from open_garden_planner.services.bundled_species_db import lookup_species, merge_calendar_data
    from open_garden_planner.ui.plant_species_assignment import apply_species_to_item

    plant = CircleItem(center_x=x, center_y=x, radius=15.0, object_type=ObjectType.PERENNIAL,
                       name="Lettuce row")
    window.canvas_scene.addItem(plant)
    apply_species_to_item(plant, merge_calendar_data(dict(lookup_species("Lettuce"))))
    window.canvas_view.command_manager.clear()
    return plant


def _species_key(plant: Any) -> str:
    return str(plant.metadata["plant_species"]["scientific_name"])


def test_replace_every_lettuce_with_spinach_over_mcp(window: Any, qtbot: Any) -> None:
    """Manual test 8 of the issue: find the lettuces, replace them, one Ctrl+Z restores them."""
    plants = [_lettuce(window, 300.0 * (i + 1)) for i in range(3)]
    other = add_rect(window, 1500.0, 1500.0, "Shed")
    d0 = depth(window)

    (found,) = mcp(window, qtbot, [("find_objects", {"species_contains": "lettuce"})])
    rows = found.structuredContent["result"]
    ids = [row["item_id"] for row in rows]
    assert sorted(ids) == sorted(str(p.item_id) for p in plants)
    assert str(other.item_id) not in ids

    replaced, again, undone = mcp(window, qtbot, [
        ("replace_species", {"item_ids": ids, "species": "Spinach"}),
        ("replace_species", {"item_ids": ids, "species": "Spinach"}),
        ("undo", {}),
    ])
    body = _ok(replaced)
    assert body["species_key"] == "Spinacia oleracea" and sorted(body["item_ids"]) == sorted(ids)
    assert again.isError and "already has the species" in again.content[0].text
    assert _ok(undone)["command_description"] == "Apply species data"
    assert all(_species_key(p) == "Lactuca sativa" for p in plants), "one undo restored all three"
    assert depth(window) == d0


def test_find_objects_without_a_criterion_and_replace_with_a_bad_species_are_errors(
    window: Any, qtbot: Any
) -> None:
    plant = _lettuce(window, 300.0)
    d0 = depth(window)
    nothing, bad = mcp(window, qtbot, [
        ("find_objects", {}),
        ("replace_species", {"item_ids": [str(plant.item_id)], "species": "Moon cheese"}),
    ])
    assert nothing.isError and "Give at least one of" in nothing.content[0].text
    assert bad.isError and "No species named 'Moon cheese'" in bad.content[0].text
    assert _species_key(plant) == "Lactuca sativa" and depth(window) == d0


def test_the_panels_replace_marks_the_plan_changed_and_undoes_with_one_step(window: Any) -> None:
    """The panel's replace used to bypass the undo stack and leave the plan clean."""
    plants = [_lettuce(window, 300.0), _lettuce(window, 900.0)]
    window._project_manager.mark_clean()
    panel = window._find_panel
    panel.refresh_combos()
    panel._species_edit.setText("lettuce")
    panel._on_search()
    panel._replace_species_edit.setText("Spinach")
    d0 = depth(window)

    panel._on_replace_species()

    assert all(_species_key(p) == "Spinacia oleracea" for p in plants)
    assert depth(window) == d0 + 1
    assert window._project_manager.is_dirty, "the title bar shows unsaved changes"
    window.canvas_view.command_manager.undo()
    assert all(_species_key(p) == "Lactuca sativa" for p in plants)
    assert depth(window) == d0
