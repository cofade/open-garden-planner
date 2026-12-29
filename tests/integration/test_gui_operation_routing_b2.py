"""Group B of #826, area B2: the Properties panel, the Plant Details panel and the canvas
items' menus run the agent's operations.

Each GUI path is driven in a real ``GardenPlannerApp`` and checked twice: the plan
changes as before, in ONE undo step, and the operation the agent's tool runs is the
one that ran (a spy on the module attribute the GUI reaches it through). The new
``set_objects_layer`` tool is also driven through a real MCP client.
"""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtWidgets import QCheckBox, QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.models.layer import Layer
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
    win.canvas_scene.add_layer(Layer(name="Paths"))
    try:
        yield win
    finally:
        win._stop_agent_api()


def _layer(win: GardenPlannerApp, name: str) -> Layer:
    return next(layer for layer in win.canvas_scene.layers if layer.name == name)


def _add(win: GardenPlannerApp, item: Any, layer: Layer) -> Any:
    item.layer_id = layer.id
    win.canvas_scene.addItem(item)
    return item


def _spy(monkeypatch: pytest.MonkeyPatch, module: Any, name: str) -> list[dict[str, Any]]:
    """Record every call of ``module.name`` (the operation) and run it."""
    calls: list[dict[str, Any]] = []
    real = getattr(module, name)

    def spy(ctx: Any, **params: Any) -> Any:
        calls.append(params)
        return real(ctx, **params)

    monkeypatch.setattr(module, name, spy)
    return calls


def test_move_to_layer_moves_the_selection_in_one_step_onto_a_locked_layer_too(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.operations import layers

    calls = _spy(monkeypatch, layers, "set_objects_layer")
    paths = _layer(window, "Paths")
    first = next(layer for layer in window.canvas_scene.layers if layer is not paths)
    a = _add(window, RectangleItem(0, 0, 100, 100), first)
    b = _add(window, RectangleItem(300, 0, 100, 100), first)
    a.setSelected(True)
    b.setSelected(True)
    paths.locked = True  # the menu lists a locked layer too, as it always did
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    a._dispatch_move_to_layer(paths.id)

    assert (a.layer_id, b.layer_id) == (paths.id, paths.id)
    assert manager.undo_depth == depth + 1
    assert calls and calls[0]["onto_locked"] is True
    assert sorted(calls[0]["item_ids"]) == sorted([str(a.item_id), str(b.item_id)])
    manager.undo()
    assert (a.layer_id, b.layer_id) == (first.id, first.id)


def test_the_panels_label_field_runs_set_object_properties(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.operations import properties

    calls = _spy(monkeypatch, properties, "set_object_properties")
    bed = _add(window, RectangleItem(0, 0, 200, 100, object_type=ObjectType.GARDEN_BED),
               window.canvas_scene.active_layer)
    panel = window.properties_panel
    panel.set_selected_items([bed])
    box = next(b for b in panel.findChildren(QCheckBox) if b.text() == "Show label on canvas")
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth
    was = bed.label_visible

    box.setChecked(not was)

    assert bed.label_visible is (not was)
    assert manager.undo_depth == depth + 1
    assert calls == [{"item_ids": [str(bed.item_id)], "properties": {"label_visible": not was}}]
    manager.undo()
    assert bed.label_visible is was


def test_show_area_runs_set_object_properties(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.operations import properties

    calls = _spy(monkeypatch, properties, "set_object_properties")
    rect = _add(window, RectangleItem(0, 0, 200, 100), window.canvas_scene.active_layer)
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    rect.toggle_area_label()

    assert rect.area_label_visible is True
    assert manager.undo_depth == depth + 1
    assert calls[0]["properties"] == {"area_label_visible": True}


def test_unlink_runs_set_parent_bed(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PyQt6.QtWidgets import QPushButton

    from open_garden_planner.ui.operations import garden

    calls = _spy(monkeypatch, garden, "set_parent_bed")
    layer = window.canvas_scene.active_layer
    bed = _add(window, RectangleItem(0, 0, 400, 400, object_type=ObjectType.GARDEN_BED), layer)
    tree = _add(window, CircleItem(200, 200, 20, object_type=ObjectType.PERENNIAL), layer)
    garden.set_parent_bed(window._agent_host.op_context, item_id=str(tree.item_id),
                          bed_id=str(bed.item_id))
    calls.clear()
    panel = window.properties_panel
    panel.set_selected_items([tree])
    unlink = next(b for b in panel.findChildren(QPushButton) if b.text() == "Unlink")
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    unlink.click()

    assert tree.parent_bed_id is None
    assert manager.undo_depth == depth + 1
    assert calls[0]["bed_id"] is None
    manager.undo()
    assert tree.parent_bed_id == bed.item_id


def test_a_spin_drag_of_current_height_is_one_step_through_set_plant_details(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Policy 4 (#826): each tick runs the operation; the ticks of one drag merge."""
    from open_garden_planner.ui.operations import properties

    calls = _spy(monkeypatch, properties, "set_plant_details")
    tree = _add(window, CircleItem(200, 200, 20, object_type=ObjectType.SHRUB),
                window.canvas_scene.active_layer)
    tree.setSelected(True)
    window._update_plant_database_panel()
    panel = window.plant_database_panel
    panel.set_selected_items([tree])
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    from open_garden_planner.core.growth_model import observations_for_dimension

    for value in (10.0, 11.0, 12.0):
        panel.current_height_spin.setValue(value)

    assert observations_for_dimension(tree.metadata, "height")[-1][1] == 12.0
    assert "current_height_cm" not in tree.metadata.get("plant_instance", {})
    assert len(calls) == 3
    assert manager.undo_depth == depth + 1, "the three ticks are one undo step"
    manager.undo()
    assert not observations_for_dimension(tree.metadata, "height")
    manager.redo()  # the folded step redoes the whole drag: its last value
    assert observations_for_dimension(tree.metadata, "height")[-1][1] == 12.0


def test_set_objects_layer_over_mcp_is_one_undo_step(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    paths = _layer(window, "Paths")
    first = next(layer for layer in window.canvas_scene.layers if layer is not paths)
    a = _add(window, RectangleItem(0, 0, 100, 100), first)
    b = _add(window, RectangleItem(300, 0, 100, 100), first)
    ids = [str(a.item_id), str(b.item_id)]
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
            ok = await session.call_tool(
                "set_objects_layer", {"item_ids": ids, "layer_id": str(paths.id)})
            body.ok = ok.structuredContent  # type: ignore[attr-defined]
            again = await session.call_tool(
                "set_objects_layer", {"item_ids": ids, "layer_id": str(paths.id)})
            body.again = again  # type: ignore[attr-defined]
            undone = await session.call_tool("undo", {})
            body.undone = undone.structuredContent  # type: ignore[attr-defined]

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert body.ok["action"] == "set_objects_layer"  # type: ignore[attr-defined]
    assert body.ok["changed_item_ids"] == ids  # type: ignore[attr-defined]
    again = body.again  # type: ignore[attr-defined]
    assert again.isError and "already on layer" in again.content[0].text
    assert (a.layer_id, b.layer_id) == (first.id, first.id), "one undo restored both"
    assert manager.undo_depth == depth


def test_the_vertex_menu_runs_add_vertex_and_delete_vertex(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PyQt6.QtCore import QPointF

    from open_garden_planner.ui.canvas.items import PolygonItem
    from open_garden_planner.ui.canvas.items.vertex_handles import run_vertex_operation
    from open_garden_planner.ui.operations import geometry

    added = _spy(monkeypatch, geometry, "add_vertex")
    deleted = _spy(monkeypatch, geometry, "delete_vertex")
    poly = _add(window, PolygonItem([QPointF(0, 0), QPointF(200, 0), QPointF(200, 200),
                                     QPointF(0, 200)]), window.canvas_scene.active_layer)
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    run_vertex_operation(poly, "add_vertex", edge=0, at=QPointF(100, 0))  # Insert After v0

    assert poly._get_vertex_count() == 5
    assert poly.mapToScene(poly._get_vertex_position(1)) == poly.mapToScene(QPointF(100, 0))
    assert added and added[0]["index"] == 1
    run_vertex_operation(poly, "delete_vertex", index=1)
    assert poly._get_vertex_count() == 4 and deleted[0]["index"] == 1
    assert manager.undo_depth == depth + 2
    manager.undo()
    manager.undo()
    assert poly._get_vertex_count() == 4


def test_load_custom_plant_reaches_a_drilled_down_member(window: GardenPlannerApp) -> None:
    """A group member plant takes a species record from the panel, as it always did."""
    from open_garden_planner.services.bundled_species_db import lookup_species
    from open_garden_planner.ui.operations.libraries import save_custom_plant
    from open_garden_planner.ui.operations.selection import group_items

    layer = window.canvas_scene.active_layer
    plant = _add(window, CircleItem(200, 200, 20, object_type=ObjectType.PERENNIAL), layer)
    other = _add(window, RectangleItem(400, 400, 50, 50), layer)
    group_items(window._agent_host.op_context, [plant, other])
    assert plant.parentItem() is not None
    record = lookup_species("Zucchini")
    assert record is not None
    plant_id = save_custom_plant(
        window._agent_host.op_context, fields=dict(record), trusted=True
    )["plant_id"]
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    assert window.plant_database_panel._apply_species_to_item(plant, plant_id)

    assert plant.metadata["plant_species"]["scientific_name"] == record["scientific_name"]
    assert plant.metadata["plant_species"]["source_id"] == plant_id
    assert manager.undo_depth == depth + 1


def test_move_to_layer_carries_a_selected_journal_pin_along(window: GardenPlannerApp) -> None:
    from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem
    from open_garden_planner.ui.operations.layers import move_items_to_layer

    paths = _layer(window, "Paths")
    first = next(layer for layer in window.canvas_scene.layers if layer is not paths)
    rect = _add(window, RectangleItem(0, 0, 100, 100), first)
    pin = _add(window, JournalPinItem(50.0, 50.0, note_id="n1"), first)

    assert move_items_to_layer(None, [rect, pin], paths.id)

    assert (rect.layer_id, pin.layer_id) == (paths.id, paths.id)


def test_grouping_a_constrained_selection_reports_status_not_an_error(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1145: Ctrl+G on a constrained object refuses in the status bar, not the excepthook."""
    from open_garden_planner.ui.operations import constraints as constraint_ops

    scene = window.canvas_scene
    layer = _layer(window, "Paths")
    a = _add(window, RectangleItem(100.0, 100.0, 200.0, 100.0), layer)
    b = _add(window, RectangleItem(500.0, 100.0, 200.0, 100.0), layer)
    c = _add(window, RectangleItem(900.0, 100.0, 200.0, 100.0), layer)
    ctx = window._agent_host.op_context
    constraint_ops.add_constraint(
        ctx,
        constraint_type="HORIZONTAL",
        a_item_id=str(a.item_id),
        a_anchor_type="CENTER",
        b_item_id=str(b.item_id),
        b_anchor_type="CENTER",
    )
    depth = ctx.command_manager.undo_depth
    messages: list[str] = []
    view = window.canvas_view
    monkeypatch.setattr(view, "set_status_message", messages.append)

    scene.clearSelection()
    a.setSelected(True)
    c.setSelected(True)
    view.group_selected()

    assert messages, "the refusal must be a status-bar message"
    assert "constraint" in messages[-1].lower()
    assert a.parentItem() is None and c.parentItem() is None
    assert ctx.command_manager.undo_depth == depth
