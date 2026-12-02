"""The drawing-board tools end to end (#818, ADR-084 addendum of #818).

Two halves. (1) An agent drives all twelve tools through a real MCP client over the
app's own provider graph: each call is ONE undo step (so as many undos as calls bring
the plan back exactly), and every refusal leaves the plan and the undo stack alone.
(2) The GUI tools run the very same operations: one click, one undo step.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.tools.base_tool import ToolType
from open_garden_planner.ui.canvas.items import (
    ArcItem,
    BezierItem,
    ConstructionCircleItem,
    ConstructionLineItem,
    PolygonItem,
    PolylineItem,
    RectangleItem,
    TextItem,
)
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN, _run


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Discard
    )
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win.canvas_view.set_snap_enabled(False)
    try:
        yield win
    finally:
        win._stop_agent_api()


def _plan(win: GardenPlannerApp) -> str:
    data = win._project_manager.snapshot_dict(win.canvas_scene)
    data.pop("agent_meta", None)
    data.get("metadata", {}).pop("modified", None)
    data["objects"] = sorted(
        data.get("objects") or [], key=lambda o: json.dumps(o, default=str, sort_keys=True)
    )
    return json.dumps(data, default=str, sort_keys=True)


def _fence(win: GardenPlannerApp, points: list[tuple[float, float]]) -> PolylineItem:
    item = PolylineItem(points=[QPointF(x, y) for x, y in points], object_type=ObjectType.FENCE)
    win.canvas_scene.addItem(item)
    return item


def _polygon(win: GardenPlannerApp, x: float, y: float, size: float = 100.0) -> PolygonItem:
    item = PolygonItem(
        vertices=[QPointF(x, y), QPointF(x + size, y), QPointF(x + size, y + size),
                  QPointF(x, y + size)],
        object_type=ObjectType.GENERIC_POLYGON,
    )
    win.canvas_scene.addItem(item)
    return item


def _rect(win: GardenPlannerApp, x: float, y: float, w: float, h: float) -> RectangleItem:
    item = RectangleItem(x, y, w, h, object_type=ObjectType.GENERIC_RECTANGLE)
    win.canvas_scene.addItem(item)
    return item


def _id(item: Any) -> str:
    return str(item.item_id)


def _drive(win: GardenPlannerApp, qtbot: Any, body: Any) -> None:
    server, _ = start_server(
        win._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True
    )

    async def run(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            await body(session)

    try:
        _run(server, run, qtbot)
    finally:
        server.stop()


# ----------------------------------------------------------------------------- MCP


def test_all_twelve_tools_are_one_undo_step_each(window: GardenPlannerApp, qtbot: Any) -> None:
    scene = window.canvas_scene
    fence = _fence(window, [(100, 500), (1100, 500)])
    _fence(window, [(500, 300), (500, 700)])
    _fence(window, [(800, 300), (800, 700)])
    reach = _fence(window, [(100, 1000), (400, 1000)])
    _fence(window, [(700, 800), (700, 1200)])
    to_split = _rect(window, 1500, 300, 400, 200)
    to_offset = _rect(window, 1500, 700, 400, 200)
    to_fillet = _polygon(window, 2500, 300)
    to_chamfer = _polygon(window, 2500, 700)
    before = _plan(window)
    depth = window.canvas_view.command_manager.undo_depth
    done: list[tuple[str, dict[str, Any]]] = []

    async def body(session: Any) -> None:
        async def call(name: str, args: dict[str, Any]) -> dict[str, Any]:
            answer = await session.call_tool(name, args)
            assert not answer.isError, (name, answer.content)
            done.append((name, answer.structuredContent))
            return answer.structuredContent

        line = await call("create_construction_line",
                          {"x1": 100.0, "y1": 100.0, "x2": 400.0, "y2": 100.0})
        await call("create_construction_circle", {"x": 700.0, "y": 100.0, "radius_cm": 300.0})
        await call("create_text", {"x": 900.0, "y": 200.0, "text": "Compost",
                                   "font_size_cm": 50.0})
        arc = await call("create_arc", {
            "start_x": 3000.0, "start_y": 1500.0, "through_x": 3100.0, "through_y": 1600.0,
            "end_x": 3200.0, "end_y": 1500.0})
        await call("create_bezier", {"anchors": [[3000.0, 2000.0], [3200.0, 2100.0],
                                                 [3400.0, 2000.0]]})
        await call("set_curve_geometry", {
            "item_id": arc["item_id"], "start": [3000.0, 1500.0], "through": [3100.0, 1700.0],
            "end": [3200.0, 1500.0]})
        await call("trim_object", {"item_id": _id(fence), "x": 650.0, "y": 500.0})
        await call("extend_object", {"item_id": _id(reach), "end": "end"})
        await call("split_objects", {"item_ids": [_id(to_split)], "x1": 1700.0, "y1": 200.0,
                                     "x2": 1700.0, "y2": 600.0})
        await call("offset_object", {"item_id": _id(to_offset), "distance_cm": 25.0,
                                     "direction": "outward"})
        await call("fillet_corner", {"item_id": _id(to_fillet), "vertex_index": 2,
                                     "radius_cm": 20.0})
        await call("chamfer_corner", {"item_id": _id(to_chamfer), "vertex_index": 1,
                                      "distance_cm": 20.0})
        await call("delete_object", {"item_id": line["item_id"]})  # a helper line is deletable
        body.descriptions = []  # type: ignore[attr-defined]
        for _ in range(len(done)):
            undone = await session.call_tool("undo", {})
            assert not undone.isError, undone.content
            body.descriptions.append(  # type: ignore[attr-defined]
                undone.structuredContent["command_description"])

    _drive(window, qtbot, body)

    manager = window.canvas_view.command_manager
    assert len(done) == 13
    assert manager.undo_depth == depth, "one undo per call: 13 calls, 13 undos"
    assert _plan(window) == before
    expected = [result["undo_description"] for _name, result in reversed(done)
                if "undo_description" in result]
    assert body.descriptions[: len(expected)] == expected  # type: ignore[attr-defined]
    assert not [i for i in scene.items() if isinstance(i, (ArcItem, BezierItem, TextItem,
                ConstructionLineItem, ConstructionCircleItem))]


def test_every_refusal_over_mcp_changes_nothing(window: GardenPlannerApp, qtbot: Any) -> None:
    fence = _fence(window, [(100, 500), (1100, 500)])
    lonely = _fence(window, [(100, 2500), (400, 2500)])  # nothing lies beyond it
    square = _polygon(window, 2500, 300)
    rect = _rect(window, 1500, 300, 400, 200)
    before = _plan(window)
    depth = window.canvas_view.command_manager.undo_depth
    refusals = [
        ("create_construction_line", {"x1": 0.0, "y1": 0.0, "x2": 0.2, "y2": 0.0},
         "must be longer than 0.5 cm"),
        ("create_construction_circle", {"x": 10.0, "y": 10.0, "radius_cm": 0.3},
         "more than 0.5 cm"),
        ("create_text", {"x": 10.0, "y": 10.0, "text": "  "}, "must not be empty"),
        ("create_arc", {"start_x": 0.0, "start_y": 0.0, "through_x": 5.0, "through_y": 0.0,
                        "end_x": 10.0, "end_y": 0.0}, "lie on one straight line"),
        ("create_bezier", {"anchors": [[0.0, 0.0]]}, "at least 2 points"),
        ("set_curve_geometry", {"item_id": _id(rect), "start": [0.0, 0.0],
                                "through": [1.0, 1.0], "end": [2.0, 0.0]},
         "not an arc or a bezier curve"),
        ("trim_object", {"item_id": _id(fence), "x": 650.0, "y": 560.0}, "farther than 10 cm"),
        ("extend_object", {"item_id": _id(lonely), "end": "end"}, "nothing to extend it to"),
        ("split_objects", {"item_ids": [_id(rect)], "x1": 0.0, "y1": 0.0, "x2": 10.0,
                           "y2": 0.0}, "does not cross"),
        ("offset_object", {"item_id": _id(rect), "distance_cm": 1.0, "direction": "left"},
         "outward"),
        ("fillet_corner", {"item_id": _id(square), "vertex_index": 2, "radius_cm": 9000.0},
         "does not fit corner 2"),
        ("chamfer_corner", {"item_id": _id(fence), "vertex_index": 0, "distance_cm": 5.0},
         "INNER vertices"),
    ]
    seen: list[tuple[str, bool, str]] = []

    async def body(session: Any) -> None:
        for name, args, _match in refusals:
            answer = await session.call_tool(name, args)
            seen.append((name, answer.isError, answer.content[0].text))

    _drive(window, qtbot, body)

    for (name, _args, match), (_n, is_error, text) in zip(refusals, seen, strict=True):
        assert is_error and match in text, (name, text)
    assert _plan(window) == before
    assert window.canvas_view.command_manager.undo_depth == depth


def test_an_arc_a_bezier_and_helper_geometry_are_listed_and_deletable(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    """The ids the creation tools return are the ids list_objects and get_geometry use
    (the helper lines and circles included), and delete_object removes them."""
    found: dict[str, Any] = {}

    async def body(session: Any) -> None:
        line = (await session.call_tool("create_construction_line",
                {"x1": 0.0, "y1": 0.0, "x2": 300.0, "y2": 0.0})).structuredContent["item_id"]
        circle = (await session.call_tool("create_construction_circle",
                  {"x": 400.0, "y": 400.0, "radius_cm": 100.0})).structuredContent["item_id"]
        arc = (await session.call_tool("create_arc", {
            "start_x": 600.0, "start_y": 500.0, "through_x": 500.0, "through_y": 600.0,
            "end_x": 400.0, "end_y": 500.0})).structuredContent["item_id"]
        listed = (await session.call_tool("list_objects", {})).structuredContent["result"]
        found["listed"] = {o["item_id"]: o["type"] for o in listed}
        found["ids"] = [line, circle, arc]
        found["geometry"] = (await session.call_tool("get_geometry", {"item_id": arc})
                             ).structuredContent
        found["detail"] = (await session.call_tool("get_object", {"item_id": line})
                           ).structuredContent
        found["deleted"] = [
            (await session.call_tool("delete_object", {"item_id": i})).isError
            for i in (line, circle, arc)
        ]
        found["after"] = (await session.call_tool("list_objects", {})).structuredContent["result"]

    _drive(window, qtbot, body)

    line, circle, arc = found["ids"]
    assert {found["listed"][i] for i in found["ids"]} == {
        "construction_line", "construction_circle", "arc"}
    detail = found["detail"]["result"]
    assert detail["type"] == "construction_line" and detail["item_id"] == line
    assert found["geometry"]["curve"]["kind"] == "arc"
    assert found["geometry"]["curve"]["radius_cm"] == pytest.approx(100.0)
    assert found["deleted"] == [False, False, False]
    assert not [o for o in found["after"] if o["item_id"] in found["ids"]]


def test_delete_objects_takes_arcs_beziers_and_helper_geometry_in_one_step(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    """delete_objects (#817) addresses the curve and helper ids delete_object takes
    (#818's include_curves): one call removes an arc, a bezier, a helper line and
    circle and a rectangle as ONE undo step, and one undo brings them all back."""
    found: dict[str, Any] = {}
    rect = str(_rect(window, 900.0, 900.0, 200.0, 100.0).item_id)

    async def body(session: Any) -> None:
        async def made(tool: str, args: dict[str, Any]) -> str:
            return str((await session.call_tool(tool, args)).structuredContent["item_id"])

        async def listing() -> list[Any]:
            return sorted(
                json.dumps(o, sort_keys=True) for o in
                (await session.call_tool("list_objects", {})).structuredContent["result"])

        ids = [
            await made("create_construction_line", {"x1": 0.0, "y1": 0.0, "x2": 300.0, "y2": 0.0}),
            await made("create_construction_circle", {"x": 400.0, "y": 400.0, "radius_cm": 100.0}),
            await made("create_arc", {"start_x": 600.0, "start_y": 500.0, "through_x": 500.0,
                                      "through_y": 600.0, "end_x": 400.0, "end_y": 500.0}),
            await made("create_bezier", {"anchors": [[0.0, 700.0], [200.0, 800.0], [400.0, 700.0]]}),
        ]
        found["ids"] = [*ids, rect]
        found["before"] = await listing()
        result = await session.call_tool("delete_objects", {"item_ids": found["ids"]})
        found["error"] = result.isError
        found["result"] = result.structuredContent
        found["left"] = [o for o in await listing() if any(i in o for i in found["ids"])]
        await session.call_tool("undo", {})
        found["after_undo"] = await listing()

    _drive(window, qtbot, body)

    assert found["error"] is False, found["result"]
    assert found["result"]["deleted_count"] == 5
    assert found["left"] == []
    assert found["after_undo"] == found["before"]
    # four creations, then the delete undone by ONE undo: the delete was one step
    assert window.canvas_view.command_manager.undo_depth == 4


# ------------------------------------------------------------------------------ GUI


def _click() -> MagicMock:
    event = MagicMock(spec=QMouseEvent)
    event.button.return_value = Qt.MouseButton.LeftButton
    event.buttons.return_value = Qt.MouseButton.LeftButton
    event.modifiers.return_value = Qt.KeyboardModifier.NoModifier
    return event


def _manager(win: GardenPlannerApp) -> Any:
    return win.canvas_view.command_manager


def test_the_construction_tools_draw_through_the_operations(window: GardenPlannerApp) -> None:
    view, manager = window.canvas_view, _manager(window)
    depth = manager.undo_depth
    view.set_active_tool(ToolType.CONSTRUCTION_LINE)
    tool = view.tool_manager.active_tool
    tool.mouse_press(_click(), QPointF(100, 100))
    tool.mouse_press(_click(), QPointF(400, 100))
    assert manager.undo_depth == depth + 1
    view.set_active_tool(ToolType.CONSTRUCTION_CIRCLE)
    tool = view.tool_manager.active_tool
    tool.mouse_press(_click(), QPointF(700, 700))
    tool.mouse_press(_click(), QPointF(700, 1000))
    assert manager.undo_depth == depth + 2
    (circle,) = [i for i in window.canvas_scene.items() if isinstance(i, ConstructionCircleItem)]
    assert circle.radius == pytest.approx(300.0)
    manager.undo()
    manager.undo()
    assert not [i for i in window.canvas_scene.items()
                if isinstance(i, (ConstructionLineItem, ConstructionCircleItem))]


def test_the_arc_and_bezier_tools_draw_through_the_operations(window: GardenPlannerApp) -> None:
    view, manager = window.canvas_view, _manager(window)
    depth = manager.undo_depth
    view.set_active_tool(ToolType.ARC)
    tool = view.tool_manager.active_tool
    for point in (QPointF(600, 500), QPointF(400, 500), QPointF(500, 600)):
        tool.mouse_press(_click(), point)
    assert manager.undo_depth == depth + 1
    (arc,) = [i for i in window.canvas_scene.items() if isinstance(i, ArcItem)]
    assert arc.radius == pytest.approx(100.0)
    view.set_active_tool(ToolType.BEZIER)
    tool = view.tool_manager.active_tool
    for point in (QPointF(0, 0), QPointF(300, 300), QPointF(600, 0)):
        tool.mouse_press(_click(), point)
    tool.key_press(MagicMock(**{"key.return_value": Qt.Key.Key_Return}))
    assert manager.undo_depth == depth + 2
    (curve,) = [i for i in window.canvas_scene.items() if isinstance(i, BezierItem)]
    assert curve.anchor_count == 3


def test_cancelling_an_empty_new_text_leaves_no_undo_entry(window: GardenPlannerApp) -> None:
    """The text defect of #818 was already fixed by #827/#909; this keeps it fixed."""
    view, manager = window.canvas_view, _manager(window)
    depth = manager.undo_depth
    view.set_active_tool(ToolType.TEXT)
    tool = view.tool_manager.active_tool
    tool.mouse_press(_click(), QPointF(500, 500))
    tool.cancel()  # Esc with nothing typed
    assert manager.undo_depth == depth
    assert not manager.can_undo or manager.undo_description != "Create text"
    assert not [i for i in window.canvas_scene.items() if isinstance(i, TextItem)]


def test_the_fillet_and_chamfer_tools_run_the_operations(window: GardenPlannerApp) -> None:
    from open_garden_planner.config.settings import get_settings as settings

    view, manager = window.canvas_view, _manager(window)
    square = _polygon(window, 1000, 1000)
    other = _polygon(window, 2000, 1000)
    before = _plan(window)
    depth = manager.undo_depth
    last = (settings().fillet_last_radius_cm, settings().chamfer_last_distance_cm)

    view.set_active_tool(ToolType.FILLET)
    fillet = view.tool_manager.active_tool
    fillet._radius = 20.0
    fillet.mouse_press(_click(), QPointF(1100, 1100))
    assert manager.undo_depth == depth + 1
    assert manager.undo_description == "Fillet corner"
    rounded = window.canvas_scene.find_item_by_id(square.item_id)  # the id is kept
    assert rounded is not None and rounded is not square and rounded.polygon().count() > 5

    view.set_active_tool(ToolType.CHAMFER)
    chamfer = view.tool_manager.active_tool
    chamfer._distance = 20.0
    chamfer.mouse_press(_click(), QPointF(2100, 1000))
    assert manager.undo_depth == depth + 2
    assert manager.undo_description == "Chamfer corner"
    assert (settings().fillet_last_radius_cm, settings().chamfer_last_distance_cm) == last, (
        "the click writes no 'last value' (only the prompt does)")
    manager.undo()
    manager.undo()
    assert _plan(window) == before
    assert other.scene() is window.canvas_scene


def test_the_offset_tool_copies_with_one_undo_step(window: GardenPlannerApp) -> None:
    view, manager = window.canvas_view, _manager(window)
    rect = _rect(window, 1000, 1000, 400, 200)
    rect.setSelected(True)
    depth = manager.undo_depth
    view.set_active_tool(ToolType.OFFSET)
    tool = view.tool_manager.active_tool
    tool.mouse_press(_click(), QPointF(1200, 1230))  # 30 cm below the bottom edge: outward
    assert manager.undo_depth == depth + 1
    copies = [i for i in window.canvas_scene.items()
              if isinstance(i, RectangleItem) and i is not rect]
    assert len(copies) == 1
    # the tool measures the distance by sampling the outline, so 30 cm is approximate
    assert copies[0].rect().width() == pytest.approx(460.0, abs=5.0)
    manager.undo()
    assert not [i for i in window.canvas_scene.items()
                if isinstance(i, RectangleItem) and i is not rect]


def test_the_split_tool_cuts_with_one_undo_step(window: GardenPlannerApp) -> None:
    view, manager = window.canvas_view, _manager(window)
    rect = _rect(window, 1000, 1000, 400, 200)
    before = _plan(window)
    depth = manager.undo_depth
    view.set_active_tool(ToolType.SPLIT)
    tool = view.tool_manager.active_tool
    tool.mouse_press(_click(), QPointF(1200, 900))
    tool.mouse_press(_click(), QPointF(1200, 1300))
    assert manager.undo_depth == depth + 1
    assert rect.scene() is None
    assert len([i for i in window.canvas_scene.items()
                if isinstance(i, (RectangleItem, PolygonItem))]) == 2
    manager.undo()
    assert _plan(window) == before


def test_a_curve_handle_drag_is_one_undo_step_through_the_operations_layer(
    window: GardenPlannerApp,
) -> None:
    from open_garden_planner.ui.operations import geometry as ops

    ctx = window.canvas_view.operation_context
    item_id = ops.create_arc(
        ctx, start_x=600.0, start_y=500.0, through_x=500.0, through_y=600.0,
        end_x=400.0, end_y=500.0)["item_id"]
    (arc,) = [i for i in window.canvas_scene.items() if isinstance(i, ArcItem)]
    manager = _manager(window)
    depth = manager.undo_depth
    old = arc._capture_geometry()
    arc._begin_curve_edit()
    arc._restore_geometry(("arc", 500.0, 500.0, 100.0, 0.0, 90.0, 570.0, 570.0))  # the drag
    arc._end_curve_edit()
    assert manager.undo_depth == depth + 1
    assert manager.undo_description == "Reshape curve"
    manager.undo()
    assert arc._capture_geometry() == old
    assert str(arc.item_id) == item_id
