"""The seven selection tools end to end, and the GUI methods that share their bodies (#817).

``delete_objects``, ``move_objects``, ``group_objects``, ``ungroup_objects``,
``align_objects``, ``distribute_objects`` and ``arrange_objects`` are driven through a real
MCP client over the app's own provider graph, as an agent would call them: each is ONE undo
step (the real ``undo`` tool restores the plan), a refused call is an error that changes
nothing, and the result is the same as the GUI gesture's. The GUI half drives the view's
own methods (``group_selected``, ``align_selected``, the Delete key's question and so on).
"""

from __future__ import annotations

import math
from typing import Any
from uuid import UUID

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.alignment import AlignMode, DistributeMode
from open_garden_planner.core.item_geometry import scene_frame_rect
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.stacking import ArrangeMode
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN, _run
from tests.operation_calls import call_op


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


def rect(win: GardenPlannerApp, x: float, y: float, w: float = 50, h: float = 50,
         object_type: ObjectType = ObjectType.GENERIC_RECTANGLE) -> Any:
    item = RectangleItem(x, y, w, h, object_type=object_type,
                         layer_id=win.canvas_scene.active_layer.id)
    win.canvas_scene.addItem(item)
    return item


def planted_bed(win: GardenPlannerApp) -> tuple[Any, Any]:
    bed = rect(win, 0, 0, 400, 300, ObjectType.GARDEN_BED)
    plant = CircleItem(100, 100, 20, object_type=ObjectType.TREE,
                       layer_id=win.canvas_scene.active_layer.id)
    win.canvas_scene.addItem(plant)
    call_op(win, "set_parent_bed", item_id=str(plant.item_id), bed_id=str(bed.item_id))
    return bed, plant


def centre(item: Any) -> tuple[float, float]:
    c = scene_frame_rect(item).center()
    return (round(c.x(), 6), round(c.y(), 6))


def centres(win: GardenPlannerApp) -> dict[str, tuple[float, float]]:
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    return {str(i.item_id): centre(i) for i in win.canvas_scene.items()
            if isinstance(i, GardenItemMixin) and i.parentItem() is None}


def call_tools(win: GardenPlannerApp, qtbot: Any,
               calls: list[tuple[str, dict[str, Any]]]) -> list[Any]:
    """Call each tool in turn over a real MCP client; return every result."""
    server, _ = start_server(win._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True)
    out: list[Any] = []

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            for name, args in calls:
                out.append(await session.call_tool(name, args))

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()
    return out


def ids(*items: Any) -> list[str]:
    return [str(i.item_id) for i in items]


def text(result: Any) -> str:
    return " ".join(getattr(part, "text", "") for part in result.content)


# ------------------------------------------------------------------ MCP: one step each


def test_group_then_ungroup_over_mcp_are_one_undo_step_each(window: GardenPlannerApp,
                                                            qtbot: Any) -> None:
    a, b = rect(window, 0, 0), rect(window, 300, 0)
    manager, start = window.canvas_view.command_manager, window.canvas_view.command_manager.undo_depth
    before = centres(window)

    grouped, = call_tools(window, qtbot, [("group_objects", {"item_ids": ids(b, a)})])

    assert not grouped.isError, text(grouped)
    out = grouped.structuredContent
    assert out["action"] == "group_objects" and out["item_ids"] == ids(b, a)
    [group_id] = out["created_ids"]
    group = window.canvas_scene.find_item_by_id(UUID(group_id))
    assert a.parentItem() is group and b.parentItem() is group
    assert manager.undo_depth == start + 1
    assert out["layer_id"] == str(window.canvas_scene.active_layer.id)

    freed, = call_tools(window, qtbot, [("ungroup_objects", {"group_ids": [group_id]})])
    assert not freed.isError, text(freed)
    assert sorted(freed.structuredContent["item_ids"]) == sorted(ids(a, b))
    assert a.parentItem() is None and b.parentItem() is None
    assert manager.undo_depth == start + 2
    manager.undo()
    assert a.parentItem() is group
    manager.undo()
    assert centres(window) == before and manager.undo_depth == start


def test_align_and_distribute_over_mcp(window: GardenPlannerApp, qtbot: Any) -> None:
    a, b, c = rect(window, 100, 100), rect(window, 400, 300), rect(window, 1300, 900)
    manager = window.canvas_view.command_manager
    start, before = manager.undo_depth, centres(window)

    aligned, distributed = call_tools(window, qtbot, [
        ("align_objects", {"item_ids": ids(a, b, c), "mode": "TOP"}),
        ("distribute_objects", {"item_ids": ids(a, b, c), "mode": "HORIZONTAL"}),
    ])

    assert not aligned.isError and not distributed.isError, (text(aligned), text(distributed))
    # TOP: every NORTH edge on the northernmost one (y of the highest object, #1125)
    assert {scene_frame_rect(i).bottom() for i in (a, b, c)} == {950.0}
    centres_x = sorted(centre(i)[0] for i in (a, b, c))
    assert centres_x[1] - centres_x[0] == pytest.approx(centres_x[2] - centres_x[1])
    assert manager.undo_depth == start + 2
    manager.undo()
    manager.undo()
    assert centres(window) == before


def test_arrange_over_mcp_and_its_refusal_names_the_outcome(window: GardenPlannerApp,
                                                            qtbot: Any) -> None:
    a, b, c = (rect(window, 0, 0, 100, 100) for _ in range(3))
    manager, start = window.canvas_view.command_manager, window.canvas_view.command_manager.undo_depth

    moved, refused = call_tools(window, qtbot, [
        ("arrange_objects", {"item_ids": ids(a, b), "action": "bring_to_front"}),
        ("arrange_objects", {"item_ids": ids(a, b), "action": "bring_to_front"}),
    ])

    assert not moved.isError, text(moved)
    assert refused.isError and "already_at_front" in text(refused)
    assert manager.undo_depth == start + 1, "the refused call pushed nothing"
    assert c.zValue() < a.zValue()


def test_move_objects_over_mcp_carries_the_plants_in_one_step(window: GardenPlannerApp,
                                                              qtbot: Any) -> None:
    bed, plant = planted_bed(window)
    other = rect(window, 1000, 1000)
    manager, start = window.canvas_view.command_manager, window.canvas_view.command_manager.undo_depth
    before = centres(window)

    moved, refused, = call_tools(window, qtbot, [
        ("move_objects", {"item_ids": ids(bed, other), "dx": 40, "dy": 25}),
        ("move_objects", {"item_ids": ids(bed), "dx": 0, "dy": 0}),
    ])

    assert not moved.isError, text(moved)
    assert moved.structuredContent["children_moved"] == 1
    assert centre(bed) == (before[str(bed.item_id)][0] + 40, before[str(bed.item_id)][1] + 25)
    assert centre(plant) == (before[str(plant.item_id)][0] + 40, before[str(plant.item_id)][1] + 25)
    assert refused.isError and "dx and dy are both 0" in text(refused)
    assert manager.undo_depth == start + 1
    manager.undo()
    assert centres(window) == before


def test_delete_objects_over_mcp_keeps_or_deletes_the_plants(window: GardenPlannerApp,
                                                             qtbot: Any) -> None:
    bed, plant = planted_bed(window)
    other = rect(window, 1000, 0)
    manager, start = window.canvas_view.command_manager, window.canvas_view.command_manager.undo_depth

    kept, = call_tools(window, qtbot, [("delete_objects", {"item_ids": ids(bed, other)})])

    assert not kept.isError, text(kept)
    assert kept.structuredContent["deleted_count"] == 2
    assert bed.scene() is None and plant.scene() is not None and plant.parent_bed_id is None
    manager.undo()
    assert plant.parent_bed_id == bed.item_id and manager.undo_depth == start

    gone, refused = call_tools(window, qtbot, [
        ("delete_objects", {"item_ids": ids(bed), "contained_plants": "delete"}),
        ("delete_objects", {"item_ids": ids(bed)}),  # the bed is gone now
    ])
    assert not gone.isError and gone.structuredContent["deleted_count"] == 2
    assert bed.scene() is None and plant.scene() is None
    assert refused.isError and "No object with id" in text(refused)
    assert manager.undo_depth == start + 1
    manager.undo()
    assert plant.scene() is not None and plant.parent_bed_id == bed.item_id


def test_a_refused_call_is_an_error_and_changes_nothing(window: GardenPlannerApp,
                                                        qtbot: Any) -> None:
    a = rect(window, 0, 0)
    manager = window.canvas_view.command_manager
    start, before = manager.undo_depth, centres(window)

    results = call_tools(window, qtbot, [
        ("group_objects", {"item_ids": ids(a)}),
        ("ungroup_objects", {"group_ids": ids(a)}),
        ("align_objects", {"item_ids": ids(a), "mode": "LEFT"}),
        ("distribute_objects", {"item_ids": ids(a, a, a), "mode": "HORIZONTAL"}),
        ("delete_objects", {"item_ids": []}),
    ])

    assert all(r.isError for r in results), [text(r) for r in results]
    assert manager.undo_depth == start and centres(window) == before


def test_a_bed_carrying_a_locked_plant_is_refused_over_mcp(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    """#1174, Fable's three live cases through the real MCP client."""
    from open_garden_planner.models.layer import Layer

    bed, plant = planted_bed(window)
    locked = Layer(name="Locked")
    window.canvas_scene.add_layer(locked)
    plant.layer_id = locked.id
    window.canvas_scene.update_layer_lock(locked.id, True)
    other = rect(window, 900, 900)
    manager = window.canvas_view.command_manager
    start, before = manager.undo_depth, centres(window)

    moved, moved_one, aligned, deleted, copied = call_tools(window, qtbot, [
        ("move_objects", {"item_ids": ids(bed), "dx": 50, "dy": 0}),
        ("move_object", {"item_id": str(bed.item_id), "dx": 50, "dy": 0}),
        ("align_objects", {"item_ids": ids(bed, other), "mode": "RIGHT"}),
        ("delete_objects", {"item_ids": ids(bed), "contained_plants": "delete"}),
        ("copy_objects", {"item_ids": ids(bed)}),
    ])
    assert all(r.isError for r in (moved, moved_one, aligned, deleted)), [
        text(r) for r in (moved, moved_one, aligned, deleted)
    ]
    assert all("locked" in text(r).lower() for r in (moved, moved_one, aligned, deleted))
    assert not copied.isError, text(copied)

    # The copied bed's own layer is now locked too: paste must refuse it.
    bed.layer_id = locked.id
    window.canvas_scene.update_layer_lock(locked.id, True)
    (pasted,) = call_tools(window, qtbot, [("paste_objects", {"dx": 20, "dy": 20})])

    assert pasted.isError and "locked" in text(pasted).lower()
    assert manager.undo_depth == start and centres(window) == before


def test_a_solver_following_bed_refuses_a_locked_plant_over_mcp(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    """The requested mover is clear; the solver moves the bed (#1174 review P0)."""
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType
    from open_garden_planner.models.layer import Layer

    mover = rect(window, 100, 100)
    locked = Layer(name="Locked")
    window.canvas_scene.add_layer(locked)
    bed = rect(window, 500, 500, 400, 300, ObjectType.GARDEN_BED)
    plant = CircleItem(600, 600, 20, object_type=ObjectType.PERENNIAL,
                       name="Tomato", layer_id=locked.id)
    window.canvas_scene.addItem(plant)
    bed.add_child_id(plant.item_id)
    plant.parent_bed_id = bed.item_id
    window.canvas_scene.update_layer_lock(locked.id, True)
    a_centre = mover.mapToScene(mover.rect().center())
    b_centre = bed.mapToScene(bed.rect().center())
    window.canvas_scene.constraint_graph.add_constraint(
        AnchorRef(mover.item_id, AnchorType.CENTER),
        AnchorRef(bed.item_id, AnchorType.CENTER),
        math.hypot(b_centre.x() - a_centre.x(), b_centre.y() - a_centre.y()),
    )
    manager = window.canvas_view.command_manager
    start, before = manager.undo_depth, centres(window)

    (result,) = call_tools(window, qtbot, [
        ("move_objects", {"item_ids": ids(mover), "dx": 20, "dy": 0}),
    ])

    assert result.isError and "locked" in text(result).lower()
    assert manager.undo_depth == start and centres(window) == before


# -------------------------------------------------------------- the GUI shares the bodies


def test_gui_group_and_ungroup_are_one_step_each(window: GardenPlannerApp) -> None:
    a, b = rect(window, 0, 0), rect(window, 300, 0)
    view, manager = window.canvas_view, window.canvas_view.command_manager
    start = manager.undo_depth
    for item in (a, b):
        item.setSelected(True)

    view.group_selected()

    group = a.parentItem()
    assert group is not None and b.parentItem() is group
    assert manager.undo_depth == start + 1
    window.canvas_scene.clearSelection()
    group.setSelected(True)
    view.ungroup_selected()
    assert a.parentItem() is None and manager.undo_depth == start + 2
    manager.undo()
    manager.undo()
    assert a.parentItem() is None and manager.undo_depth == start


@pytest.mark.parametrize("mode", list(AlignMode))
def test_gui_align_matches_the_tool(window: GardenPlannerApp, qtbot: Any, mode: AlignMode) -> None:
    items = [rect(window, 100, 100), rect(window, 400, 600), rect(window, 900, 300)]
    view, manager = window.canvas_view, window.canvas_view.command_manager
    start, before = manager.undo_depth, centres(window)
    for item in items:
        item.setSelected(True)

    view.align_selected(mode)

    gui = centres(window)
    assert manager.undo_depth == start + 1
    manager.undo()
    assert centres(window) == before
    result, = call_tools(window, qtbot, [
        ("align_objects", {"item_ids": ids(*items), "mode": mode.name})])
    assert not result.isError, text(result)
    assert centres(window) == gui, "the GUI gesture and the tool end in the same place"


@pytest.mark.parametrize("mode", list(DistributeMode))
def test_gui_distribute_matches_the_tool(window: GardenPlannerApp, qtbot: Any,
                                         mode: DistributeMode) -> None:
    items = [rect(window, 100, 100), rect(window, 500, 700), rect(window, 1300, 300)]
    view, manager = window.canvas_view, window.canvas_view.command_manager
    start, before = manager.undo_depth, centres(window)
    for item in items:
        item.setSelected(True)

    view.distribute_selected(mode)

    gui = centres(window)
    assert manager.undo_depth == start + 1
    manager.undo()
    assert centres(window) == before
    result, = call_tools(window, qtbot, [
        ("distribute_objects", {"item_ids": ids(*items), "mode": mode.name})])
    assert not result.isError, text(result)
    assert centres(window) == gui


def test_gui_align_with_nothing_to_move_pushes_no_step(window: GardenPlannerApp) -> None:
    items = [rect(window, 100, 100), rect(window, 400, 100)]
    for item in items:
        item.setSelected(True)
    manager = window.canvas_view.command_manager
    start = manager.undo_depth
    window.canvas_view.align_selected(AlignMode.TOP)  # already level
    assert manager.undo_depth == start


def test_gui_arrange_is_one_step_and_a_noop_is_silent(window: GardenPlannerApp) -> None:
    a, b = rect(window, 0, 0, 100, 100), rect(window, 0, 0, 100, 100)
    view, manager = window.canvas_view, window.canvas_view.command_manager
    start = manager.undo_depth
    a.setSelected(True)
    view.arrange_selected(ArrangeMode.BRING_TO_FRONT)
    assert manager.undo_depth == start + 1 and a.zValue() > b.zValue()
    view.arrange_selected(ArrangeMode.BRING_TO_FRONT)
    assert manager.undo_depth == start + 1


def test_gui_delete_asks_the_bed_question_and_passes_the_answer(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    bed, plant = planted_bed(window)
    view, manager = window.canvas_view, window.canvas_view.command_manager
    start = manager.undo_depth

    def answer(label: str) -> None:
        def exec_(self: QMessageBox) -> int:
            for button in self.buttons():
                if button.text() == label:
                    self._answer = button  # type: ignore[attr-defined]
            return 0
        monkeypatch.setattr(QMessageBox, "exec", exec_)
        monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: self._answer)

    answer("Keep plants")
    window.canvas_scene.clearSelection()
    bed.setSelected(True)
    view._delete_selected_items()
    assert bed.scene() is None and plant.scene() is not None and plant.parent_bed_id is None
    assert manager.undo_depth == start + 1
    manager.undo()
    assert plant.parent_bed_id == bed.item_id

    answer("Delete bed and plants")
    window.canvas_scene.clearSelection()
    bed.setSelected(True)
    view._delete_selected_items()
    assert bed.scene() is None and plant.scene() is None
    manager.undo()
    assert plant.scene() is not None and plant.parent_bed_id == bed.item_id


def test_gui_nudge_moves_the_selection_in_one_step(window: GardenPlannerApp) -> None:
    bed, plant = planted_bed(window)
    other = rect(window, 1000, 1000)
    view, manager = window.canvas_view, window.canvas_view.command_manager
    start, before = manager.undo_depth, centres(window)
    bed.setSelected(True)
    other.setSelected(True)

    view._move_selected_items(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Up,
                                        Qt.KeyboardModifier.NoModifier))

    step = view._grid_size
    assert centre(other)[1] == before[str(other.item_id)][1] + step
    assert centre(plant)[1] == before[str(plant.item_id)][1] + step, "the bed carried its plant"
    assert manager.undo_depth == start + 1
    manager.undo()
    assert centres(window) == before
    assert QPointF(plant.pos()) is not None
