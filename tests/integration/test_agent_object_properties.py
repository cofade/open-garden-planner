"""#816 end to end: the property tools over a real MCP client, and the GUI paths that
share their bodies.

The five tools (``list_object_properties``, ``set_object_properties``,
``change_object_type``, ``get_plant_details``, ``set_plant_details``) are called over
the app's own provider graph (the dispatcher), as an agent calls them. Checked: the
whole property table round-trips (set, list back, one undo, list the old value
again); three objects with two properties are one undo step; a refusal leaves the
plan and the undo stack untouched; values stay centimetres under an imperial display;
a several-line type change is one undo step; a type change resets the style; plant
details are one step. The GUI side: the Properties panel's Type combo and the context
menu's Change Type give the same item as the agent's tool and a freshly drawn item.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.object_properties import BY_KEY
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.unit_preference import UnitProfile, get_unit_preference
from open_garden_planner.core.units import UnitSystem
from open_garden_planner.ui.canvas.items import CircleItem, PolygonItem, PolylineItem, RectangleItem
from open_garden_planner.ui.object_property_apply import list_properties
from open_garden_planner.ui.panels import PropertiesPanel
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN, _run
from tests.unit.test_object_property_apply import CASES, MAKERS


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


def _add(win: GardenPlannerApp, item: Any) -> Any:
    win.canvas_scene.addItem(item)
    return item


def _id(item: Any) -> str:
    return str(item.item_id)


def _mcp(win: GardenPlannerApp, qtbot: Any,
         script: Callable[[Any, dict[str, Any]], Awaitable[None]]) -> dict[str, Any]:
    """Run ``script(session, out)`` against a real server with writes on; return ``out``."""
    server, _ = start_server(win._agent_host.build_dispatcher(), write_token=TOKEN,
                             writes_enabled=True)
    out: dict[str, Any] = {}

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            await script(session, out)

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()
    return out


async def _values(session: Any, item_id: str) -> dict[str, Any]:
    listed = await session.call_tool("list_object_properties", {"item_id": item_id})
    assert not listed.isError, listed.content
    return {row["key"]: row["value"] for row in listed.structuredContent["properties"]}


def test_the_whole_table_round_trips_over_mcp(window: GardenPlannerApp, qtbot: Any) -> None:
    """For every key: set it, list it back, undo ONCE, list the old value again."""
    items = {key: _add(window, MAKERS[CASES[key][0]]()) for key in CASES}
    assert set(CASES) == set(BY_KEY), "every key of the table is exercised"
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    async def script(session: Any, out: dict[str, Any]) -> None:
        for key, (_kind, value, _expected) in CASES.items():
            item_id = _id(items[key])
            old = (await _values(session, item_id))[key]
            ok = await session.call_tool("set_object_properties",
                                         {"item_ids": [item_id], "properties": {key: value}})
            assert not ok.isError, (key, ok.content)
            new = (await _values(session, item_id))[key]
            undone = await session.call_tool("undo", {})
            back = (await _values(session, item_id))[key]
            out[key] = (old, new, back, ok.structuredContent, undone.structuredContent)

    out = _mcp(window, qtbot, script)
    for key, (_kind, value, expected) in CASES.items():
        old, new, back, ok, undone = out[key]
        if expected is None:  # the font height snaps to a whole point
            assert new != old and abs(new - value) < 2.0, key
        else:
            assert new == expected, key
        assert back == old, f"one undo restored {key}"
        label = f"Change {BY_KEY[key].undo_label}"
        assert ok["undo_description"] == label and undone["command_description"] == label, key
    assert manager.undo_depth == depth


def test_three_objects_two_properties_are_one_undo_step(window: GardenPlannerApp,
                                                       qtbot: Any) -> None:
    beds = [_add(window, MAKERS["bed"]()) for _ in range(3)]
    ids = [_id(bed) for bed in beds]
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    async def script(session: Any, out: dict[str, Any]) -> None:
        ok = await session.call_tool("set_object_properties", {
            "item_ids": ids, "properties": {"name": "North", "fill_color": "#2E7D32"}})
        out["ok"] = ok.structuredContent
        out["after"] = [await _values(session, i) for i in ids]

    out = _mcp(window, qtbot, script)
    assert out["ok"]["changed_item_ids"] == ids
    assert [(v["name"], v["fill_color"]) for v in out["after"]] == [("North", "#2E7D32")] * 3
    assert manager.undo_depth == depth + 1
    manager.undo()
    assert [bed.name for bed in beds] == [""] * 3
    assert manager.undo_depth == depth


@pytest.mark.parametrize(("tool", "arguments", "words"), [
    ("set_object_properties", {"properties": {"name": "X", "roof_style": "hip"}}, "roof_style"),
    ("set_object_properties", {"properties": {"name": "X", "stroke_width": 99}}, "stroke_width"),
    ("set_object_properties", {"properties": {"fill_color": "green"}}, "#RRGGBB"),
    ("set_object_properties", {"properties": {"name": ""}}, "nothing was changed"),
    ("change_object_type", {"object_type": "TREE"}, "cannot become TREE"),
    ("change_object_type", {"object_type": "SPACESHIP"}, "no object type"),
])
def test_a_refused_call_changes_nothing(window: GardenPlannerApp, qtbot: Any, tool: str,
                                        arguments: dict[str, Any], words: str) -> None:
    house, bed = _add(window, MAKERS["house"]()), _add(window, MAKERS["bed"]())
    ids = [_id(house), _id(bed)]
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth
    before = [list_properties(house), list_properties(bed)]

    async def script(session: Any, out: dict[str, Any]) -> None:
        out["refused"] = await session.call_tool(tool, {"item_ids": ids, **arguments})

    refused = _mcp(window, qtbot, script)["refused"]
    assert refused.isError and words in refused.content[0].text
    assert [list_properties(house), list_properties(bed)] == before
    assert (house.object_type, bed.object_type) == (ObjectType.HOUSE, ObjectType.RAISED_BED)
    assert manager.undo_depth == depth


def test_values_stay_centimetres_under_an_imperial_display(window: GardenPlannerApp,
                                                          qtbot: Any) -> None:
    preference = get_unit_preference()
    previous = preference.profile
    preference.set_profile(UnitProfile.all(UnitSystem.IMPERIAL))
    try:
        bed = _add(window, MAKERS["bed"]())
        line = _add(window, MAKERS["path"]())

        async def script(session: Any, out: dict[str, Any]) -> None:
            await session.call_tool("set_object_properties", {
                "item_ids": [_id(bed)], "properties": {"soil_depth_cm": 45.72,
                                                       "grid_spacing_cm": 30.48}})
            await session.call_tool("set_object_properties", {
                "item_ids": [_id(line)], "properties": {"stroke_width": 91.44}})
            out["bed"] = await _values(session, _id(bed))
            out["line"] = await _values(session, _id(line))

        out = _mcp(window, qtbot, script)
    finally:
        preference.set_profile(previous)
    assert out["bed"]["soil_depth_cm"] == pytest.approx(45.72)  # 18 in, held in cm
    assert out["bed"]["grid_spacing_cm"] == pytest.approx(30.48)
    assert bed.metadata["soil_depth_cm"] == pytest.approx(45.72)
    assert out["line"]["stroke_width"] == pytest.approx(91.44)


def _line(y: float, object_type: ObjectType = ObjectType.PATH) -> PolylineItem:
    return PolylineItem([QPointF(0, y), QPointF(300, y)], object_type=object_type)


def test_several_lines_change_type_in_one_undo_step(window: GardenPlannerApp, qtbot: Any) -> None:
    lines = [_add(window, _line(y)) for y in (100, 200, 300)]
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    async def script(session: Any, out: dict[str, Any]) -> None:
        ok = await session.call_tool("change_object_type", {
            "item_ids": [_id(x) for x in lines], "object_type": "FENCE"})
        out["ok"] = ok.structuredContent
        undone = await session.call_tool("undo", {})
        out["undone"] = undone.structuredContent

    out = _mcp(window, qtbot, script)
    assert out["ok"]["action"] == "change_object_type"
    assert out["ok"]["changed_item_ids"] == [_id(x) for x in lines]
    assert out["ok"]["relinked_plant_ids"] == []
    assert out["undone"]["command_description"] == "Change type"
    assert [x.object_type for x in lines] == [ObjectType.PATH] * 3, "one undo restored all"
    assert manager.undo_depth == depth


def test_a_bed_type_change_reports_its_relinked_plants_over_mcp(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    """#1135: the agent sees which plants the SAME step re-linked."""
    bed = _add(window, RectangleItem(100.0, 100.0, 300.0, 300.0,
                                     object_type=ObjectType.GARDEN_BED))
    plants = []
    for x in (150.0, 250.0):
        plant = _add(window, CircleItem(x, 200.0, 3.0, object_type=ObjectType.PERENNIAL))
        bed.add_child_id(plant.item_id)
        plant.parent_bed_id = bed.item_id
        plants.append(plant)
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    async def script(session: Any, out: dict[str, Any]) -> None:
        out["ok"] = await session.call_tool("change_object_type", {
            "item_ids": [_id(bed)], "object_type": "GENERIC_RECTANGLE"})
        out["links_after"] = [plant.parent_bed_id for plant in plants]
        undone = await session.call_tool("undo", {})
        out["undone"] = undone.structuredContent

    out = _mcp(window, qtbot, script)
    assert not out["ok"].isError, out["ok"].content
    result = out["ok"].structuredContent
    assert result["changed_item_ids"] == [_id(bed)]
    assert set(result["relinked_plant_ids"]) == {_id(plant) for plant in plants}
    assert out["links_after"] == [None, None]
    assert out["undone"]["command_description"] == "Change type"
    assert [plant.parent_bed_id for plant in plants] == [bed.item_id] * 2
    assert manager.undo_depth == depth


def test_a_plant_whose_own_type_changes_can_be_relinked_over_mcp(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    """#1135 review: the three id lists are not disjoint; the wire carries the overlap."""
    container = _add(window, CircleItem(200.0, 200.0, 150.0,
                                        object_type=ObjectType.CONTAINER_ROUND))
    tree = _add(window, CircleItem(200.0, 200.0, 80.0, object_type=ObjectType.TREE))
    container.add_child_id(tree.item_id)
    tree.parent_bed_id = container.item_id

    async def script(session: Any, out: dict[str, Any]) -> None:
        out["ok"] = await session.call_tool("change_object_type", {
            "item_ids": [_id(container), _id(tree)], "object_type": "PERENNIAL"})
        out["link_after"] = tree.parent_bed_id

    out = _mcp(window, qtbot, script)
    assert not out["ok"].isError, out["ok"].content
    result = out["ok"].structuredContent
    assert result["item_ids"] == [_id(container), _id(tree)]
    assert set(result["changed_item_ids"]) == {_id(container), _id(tree)}
    assert result["relinked_plant_ids"] == [_id(tree)]
    assert out["link_after"] is None


def _polygon(object_type: ObjectType) -> PolygonItem:
    return PolygonItem([QPointF(0, 0), QPointF(400, 0), QPointF(400, 300), QPointF(0, 300)],
                       object_type=object_type)


def test_a_lawn_becomes_a_terrace_with_the_terrace_style(window: GardenPlannerApp,
                                                        qtbot: Any) -> None:
    """Manual test 7 of the issue: the style resets to the terrace default."""
    lawn = _add(window, _polygon(ObjectType.LAWN))
    lawn_look = list_properties(lawn)

    async def script(session: Any, out: dict[str, Any]) -> None:
        await session.call_tool("set_object_properties", {
            "item_ids": [_id(lawn)], "properties": {"fill_color": "#FF00FF"}})
        out["ok"] = await session.call_tool("change_object_type", {
            "item_ids": [_id(lawn)], "object_type": "TERRACE_PATIO"})
        out["after"] = await _values(session, _id(lawn))

    out = _mcp(window, qtbot, script)
    assert not out["ok"].isError
    terrace = {row["key"]: row["value"] for row in list_properties(_polygon(ObjectType.TERRACE_PATIO))}
    for key in ("fill_color", "fill_pattern", "stroke_color", "stroke_width", "stroke_style"):
        assert out["after"][key] == terrace[key], key
    window.canvas_view.command_manager.undo()
    assert lawn.object_type is ObjectType.LAWN
    assert {r["key"]: r["value"] for r in list_properties(lawn)}["fill_color"] == "#FF00FF"
    window.canvas_view.command_manager.undo()
    assert list_properties(lawn) == lawn_look


def test_plant_details_over_mcp_are_one_undo_step(window: GardenPlannerApp, qtbot: Any) -> None:
    tree = _add(window, CircleItem(500, 500, 80, object_type=ObjectType.TREE))
    tree.metadata["plant_species"] = {"common_name": "Apple"}
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    async def script(session: Any, out: dict[str, Any]) -> None:
        out["before"] = (await session.call_tool(
            "get_plant_details", {"item_id": _id(tree)})).structuredContent
        out["ok"] = await session.call_tool("set_plant_details", {
            "item_id": _id(tree), "details": {
                "variety_cultivar": "Cox", "notes": "prune in March",
                "planting_date": "2026-03-01", "functions": ["pollinator_attractor"]}})
        out["species"] = await session.call_tool("set_plant_details", {
            "item_id": _id(tree), "details": {"common_name": "Pear"}})
        out["after"] = (await session.call_tool(
            "get_plant_details", {"item_id": _id(tree)})).structuredContent

    out = _mcp(window, qtbot, script)
    assert not out["ok"].isError, out["ok"].content
    assert out["after"]["instance"]["variety_cultivar"] == "Cox"
    assert out["after"]["dates"]["planting_date"] == "2026-03-01"
    assert out["after"]["traits"]["functions"] == ["pollinator_attractor"]
    assert out["species"].isError and "not a plant detail" in out["species"].content[0].text
    assert manager.undo_depth == depth + 1
    manager.undo()
    assert tree.metadata.get("plant_instance", {}) == {}
    assert tree.metadata["plant_species"] == {"common_name": "Apple"}


# ── the GUI paths share the bodies ──────────────────────────────────────────


def _with_roof(object_type: ObjectType) -> RectangleItem:
    item = RectangleItem(0, 0, 300, 200, object_type=object_type)
    item.metadata["roof_style"] = "gable"
    item._setup_styling()  # as the roof_style write does
    return item


def _look(item: Any) -> tuple[Any, ...]:
    return (item.object_type, item.pen(), item.brush().style(), item.brush().color(),
            item.fill_color, item.fill_pattern, item.stroke_color, item.stroke_width)


@pytest.mark.parametrize(("make", "target"), [
    (lambda: RectangleItem(0, 0, 200, 100), ObjectType.BENCH),       # a sprite-painted type
    (lambda: CircleItem(100, 100, 50), ObjectType.TREE),             # a sprite-painted plant
    (lambda: RectangleItem(0, 0, 200, 100), ObjectType.RAISED_BED),
    (lambda: _polygon(ObjectType.LAWN), ObjectType.TERRACE_PATIO),
    # a TOOL_SHED with an explicit roof paints its pen and fill (rectangle_item's
    # explicit_tool_shed), a sprite otherwise: both directions
    (lambda: _with_roof(ObjectType.GARAGE_SHED), ObjectType.TOOL_SHED),
    (lambda: _with_roof(ObjectType.TOOL_SHED), ObjectType.GARAGE_SHED),
])
def test_panel_menu_and_agent_give_the_same_item(window: GardenPlannerApp, qtbot: Any,
                                                 make: Callable[[], Any],
                                                 target: ObjectType) -> None:
    """Decision of #816: the panel's Type combo runs the agent's body, so it no longer
    leaves a solid brush and pen on a sprite-painted type; the panel, the context
    menu, the tool and a freshly drawn item agree."""
    from open_garden_planner.ui.operations.properties import change_object_type

    panel_item, menu_item, agent_item = (_add(window, make()) for _ in range(3))
    panel = PropertiesPanel(command_manager=window.canvas_view.command_manager)
    qtbot.addWidget(panel)
    panel.set_selected_items([panel_item])
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    panel._on_property_changed(panel_item, "object_type", target)
    menu_item._dispatch_change_type(target)
    change_object_type(window._agent_host.op_context, item_ids=[_id(agent_item)],
                       object_type=target.name)

    fresh = make()
    fresh.object_type = target
    fresh.fill_color, fresh.fill_pattern = None, None
    fresh.stroke_color, fresh.stroke_width, fresh.stroke_style = None, None, None
    fresh._setup_styling()
    assert _look(panel_item) == _look(menu_item) == _look(agent_item)
    assert (panel_item.pen(), panel_item.brush().style()) == (fresh.pen(), fresh.brush().style())
    if target is ObjectType.TOOL_SHED:  # with its explicit roof: a painted outline
        assert panel_item.pen().style() != Qt.PenStyle.NoPen
    assert manager.undo_depth == depth + 3, "one step each"
    qtbot.wait(1)  # the panel's deferred refresh
