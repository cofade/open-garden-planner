"""Constraints and the position lock end to end (#819).

* Over a real MCP client against a production-wired ``GardenPlannerApp``: the agent
  adds, lists, edits, locks, unlocks and removes constraints; a refusal changes
  nothing; one undo reverses each write.
* The GUI runs the same bodies: the Constraints panel's "delete all" is ONE undo
  step, Override in the conflict dialog is undone together with the new constraint,
  and the "Lock position" entry is one step each way.
* A constraint the agent creates is byte-identical, in the saved file and in the
  geometry it leaves, to the same constraint drawn with the GUI tool
  (``tests/data/constraint_gesture_golden.json`` was recorded from the tools before
  the extraction).
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.constraints import ConstraintType
from open_garden_planner.core.measure_snapper import AnchorType, get_anchor_points
from open_garden_planner.ui.canvas.items import RectangleItem
from open_garden_planner.ui.operations import constraints as ops
from open_garden_planner.ui.operations.context import OpContext
from tests.agent_api_helpers import start_server
from tests.constraint_tool_helpers import (
    SCENARIOS,
    anchor,
    click,
    items_for,
    modal_choices,
    selected_points,
)
from tests.integration.test_agent_api_writes import TOKEN, _run
from tests.integration.test_constraint_gesture_golden import CASES, GOLDEN, _record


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


def _rect(win: GardenPlannerApp, x: float, y: float) -> RectangleItem:
    item = RectangleItem(0, 0, 200, 100)
    item.setPos(x, y)
    item.layer_id = win.canvas_scene.active_layer.id
    win.canvas_scene.addItem(item)
    return item


def _saved(win: GardenPlannerApp) -> list[dict[str, Any]]:
    return win.canvas_scene.constraint_graph.to_list()


# --------------------------------------------------------------------------- MCP


def test_the_agent_constrains_edits_locks_and_removes(window: GardenPlannerApp, qtbot: Any) -> None:
    a, b = _rect(window, 200, 250), _rect(window, 600, 250)
    ids = {"a": str(a.item_id), "b": str(b.item_id)}
    manager = window.canvas_view.command_manager
    server, _ = start_server(window._agent_host.build_dispatcher(), write_token=TOKEN,
                             writes_enabled=True)
    seen: dict[str, Any] = {}

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()

            async def call(name: str, args: dict[str, Any]) -> Any:
                return await session.call_tool(name, args)

            seen["anchors"] = (await call("list_anchors", {"item_id": ids["a"]})).structuredContent
            added = await call("add_constraint", {
                "constraint_type": "DISTANCE", "a_item_id": ids["a"],
                "b_item_id": ids["b"], "value": 250.0})
            seen["added"] = added.structuredContent
            seen["listed"] = (await call("list_constraints", {})).structuredContent
            seen["refused"] = await call("add_constraint", {
                "constraint_type": "TANGENT", "a_item_id": ids["a"], "b_item_id": ids["b"]})
            cid = seen["added"]["constraint_id"]
            seen["edited"] = (await call("edit_constraint_value", {
                "constraint_id": cid, "value": 300.0})).structuredContent
            seen["locked"] = (await call("lock_object_position",
                                         {"item_id": ids["b"]})).structuredContent
            seen["relock"] = await call("lock_object_position", {"item_id": ids["b"]})
            seen["removed"] = (await call("remove_constraints",
                                          {"all": True})).structuredContent
            seen["undone"] = (await call("undo", {})).structuredContent
            seen["unlocked"] = (await call("unlock_object_position",
                                           {"item_id": ids["b"]})).structuredContent

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    assert len(seen["anchors"]["anchors"]) == 9
    added = seen["added"]
    assert added["action"] == "add_constraint" and added["moved_item_ids"] == [ids["a"]]
    (listed,) = seen["listed"]["constraints"]
    assert listed["constraint_id"] == added["constraint_id"] and listed["satisfied"] is True
    refused = seen["refused"]
    assert refused.isError and "TANGENT takes anchors a and b and c" in refused.content[0].text
    assert seen["edited"]["value"] == 300.0
    assert seen["locked"]["action"] == "lock_object_position"
    assert seen["relock"].isError and "already locked" in seen["relock"].content[0].text
    assert len(seen["removed"]["removed_constraint_ids"]) == 2
    # One undo brought both back; unlock then removed the lock alone.
    assert seen["undone"]["command_description"] == "Remove constraint"
    assert seen["unlocked"]["constraint_id"] == seen["locked"]["constraint_id"]
    (remaining,) = window.canvas_scene.constraint_graph.constraints.values()
    assert str(remaining.constraint_id) == added["constraint_id"]
    assert remaining.target_distance == 300.0
    manager.undo()  # the unlock: the lock is back
    assert b.is_position_locked()


def _constrained_bed_with_locked_crop(window: GardenPlannerApp) -> tuple[Any, RectangleItem, str]:
    from open_garden_planner.models.layer import Layer
    from tests.integration.test_agent_selection_editing import planted_bed

    bed, plant = planted_bed(window)
    target = _rect(window, 600, 100)
    layer = Layer(name="Locked crop")
    window.canvas_scene.add_layer(layer)
    plant.layer_id = layer.id
    window.canvas_scene.update_layer_lock(layer.id, True)
    held = ops.add_constraint(window.canvas_view.operation_context, constraint_type="HORIZONTAL_DISTANCE",
                              a_item_id=str(bed.item_id), b_item_id=str(target.item_id), value=500)
    return bed, target, held["constraint_id"]


def test_size_field_rolls_back_when_the_solver_would_carry_a_locked_plant(
    window: GardenPlannerApp, qtbot: Any,
) -> None:
    from PyQt6.QtWidgets import QDoubleSpinBox

    from open_garden_planner.ui.panels.properties_panel import PropertiesPanel
    from tests.integration.test_agent_selection_editing import centres

    _bed, target, _cid = _constrained_bed_with_locked_crop(window)
    view = window.canvas_view
    panel = PropertiesPanel(command_manager=view.command_manager)
    qtbot.addWidget(panel)
    panel.set_selected_items([target])
    width = next(s for s in panel.findChildren(QDoubleSpinBox) if s.prefix() == "W: ")
    said: list[str] = []
    view.status_message.connect(said.append)
    before = centres(window), target.rect(), view.command_manager.undo_depth
    width.setValue(350.0)
    assert (centres(window), target.rect(), view.command_manager.undo_depth) == before
    assert width.value() == 200.0
    assert said == [view.nudge_refusal_messages()["carries_locked"]]


@pytest.mark.parametrize("route", ["mcp", "gui"])
def test_constraints_cannot_carry_a_plant_on_a_locked_layer(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch, route: str,
) -> None:
    """A bed can be constrained in place, but neither a new relation nor a dimension
    edit may carry a locked plant. Both the graph and both stacks must survive refusal.
    """
    from open_garden_planner.core.tools.constraint_tool import DistanceInputDialog
    from tests.integration.test_agent_selection_editing import call_tools, centres, text

    bed, _target, cid = _constrained_bed_with_locked_crop(window)
    other = _rect(window, 900, 600)
    view = window.canvas_view
    manager = view.command_manager

    def state() -> tuple[Any, ...]:
        return (_saved(window), centres(window), tuple(bed.child_item_ids),
                manager.undo_depth, manager.redo_depth)

    before = state()
    if route == "mcp":
        results = call_tools(window, qtbot, [
            ("add_constraint", {"constraint_type": "HORIZONTAL", "a_item_id": str(bed.item_id),
                                "b_item_id": str(other.item_id)}),
            ("edit_constraint_value", {"constraint_id": cid, "value": 400}),
        ])
        assert all(r.isError and "Locked crop" in text(r) for r in results)
    else:
        said: list[str] = []
        view.status_message.connect(said.append)
        view.apply_constraint(ConstraintType.HORIZONTAL, anchor(bed, AnchorType.CENTER),
                              anchor(other, AnchorType.CENTER))
        assert state() == before
        monkeypatch.setattr(DistanceInputDialog, "exec", lambda _self: True)
        monkeypatch.setattr(DistanceInputDialog, "distance_cm", lambda _self: 400.0)
        view._edit_constraint_distance(UUID(cid))
        assert said == [view.nudge_refusal_messages()["carries_locked"]] * 2
    assert state() == before


def test_the_agent_reads_a_curves_anchors_and_gets_a_reason_for_its_constraint(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    """The live re-dogfood's repro over the wire: ``list_anchors`` on an arc said "No
    object with id". It lists the arc's CENTER and ENDPOINT 0/1 and a Bezier curve's
    (empty) anchors; a constraint on a curve is refused with the reason (the app's tools
    do not attach constraints to curves), and the curve can still be locked."""
    rect = _rect(window, 1200, 800)
    server, _ = start_server(window._agent_host.build_dispatcher(), write_token=TOKEN,
                             writes_enabled=True)
    seen: dict[str, Any] = {}

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()

            async def call(name: str, args: dict[str, Any]) -> Any:
                return await session.call_tool(name, args)

            arc = (await call("create_arc", {
                "start_x": 500, "start_y": 500, "through_x": 700, "through_y": 700,
                "end_x": 900, "end_y": 500})).structuredContent["item_id"]
            curve = (await call("create_bezier", {
                "anchors": [[100, 100], [300, 200], [500, 100]]})).structuredContent["item_id"]
            seen["arc"] = (await call("list_anchors", {"item_id": arc})).structuredContent
            seen["bezier"] = (await call("list_anchors", {"item_id": curve})).structuredContent
            seen["refused"] = await call("add_constraint", {
                "constraint_type": "COINCIDENT", "a_item_id": arc,
                "a_anchor_type": "ENDPOINT", "a_anchor_index": 1,
                "b_item_id": str(rect.item_id), "b_anchor_type": "CORNER",
                "b_anchor_index": 0})
            seen["locked"] = (await call("lock_object_position",
                                         {"item_id": arc})).structuredContent

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()

    kinds = [(a["anchor_type"], a["anchor_index"]) for a in seen["arc"]["anchors"]]
    assert kinds == [("CENTER", 0), ("ENDPOINT", 0), ("ENDPOINT", 1)]
    assert seen["bezier"]["anchors"] == []
    refused = seen["refused"]
    assert refused.isError
    assert "is a curve" in refused.content[0].text
    assert "No object" not in refused.content[0].text
    assert seen["locked"]["action"] == "lock_object_position"
    (only,) = window.canvas_scene.constraint_graph.constraints.values()
    assert only.constraint_type is ConstraintType.FIXED


# --------------------------------------------------------------------------- GUI


def test_the_panels_delete_all_is_one_undo_step(window: GardenPlannerApp) -> None:
    a, b, c = _rect(window, 200, 250), _rect(window, 600, 250), _rect(window, 600, 700)
    ctx = window._agent_host.op_context
    ops.add_constraint(ctx, constraint_type="DISTANCE", a_item_id=str(a.item_id),
                       b_item_id=str(b.item_id), value=400.0)
    ops.add_constraint(ctx, constraint_type="VERTICAL", a_item_id=str(b.item_id),
                       b_item_id=str(c.item_id))
    ops.add_constraint(ctx, constraint_type="FIXED", a_item_id=str(c.item_id))
    panel = window.constraints_panel
    panel.refresh()
    before = _saved(window)
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    panel.delete_all_button.click()

    assert _saved(window) == []
    assert manager.undo_depth == depth + 1
    manager.undo()
    assert _saved(window) == before, "one undo restores every constraint, in order"


def test_a_rows_delete_button_removes_that_constraint(window: GardenPlannerApp) -> None:
    a, b = _rect(window, 200, 250), _rect(window, 600, 250)
    cid = ops.add_constraint(window._agent_host.op_context, constraint_type="DISTANCE",
                             a_item_id=str(a.item_id), b_item_id=str(b.item_id),
                             value=400.0)["constraint_id"]
    panel = window.constraints_panel
    panel.refresh()
    row = panel._list.itemWidget(panel._list.item(0))
    depth = window.canvas_view.command_manager.undo_depth
    row._delete_btn.click()
    assert UUID(cid) not in window.canvas_scene.constraint_graph.constraints
    assert window.canvas_view.command_manager.undo_depth == depth + 1


def test_override_in_the_conflict_dialog_is_undone_with_the_new_constraint(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.dialogs.constraint_conflict_dialog import (
        ConstraintConflictDialog,
    )

    a, b, c = _rect(window, 200, 250), _rect(window, 600, 250), _rect(window, 900, 700)
    ctx = window._agent_host.op_context
    held = ops.add_constraint(ctx, constraint_type="HORIZONTAL_DISTANCE",
                              a_item_id=str(a.item_id), b_item_id=str(b.item_id),
                              value=400.0)["constraint_id"]
    ops.lock_object_position(ctx, item_id=str(b.item_id))
    asked: list[Any] = []

    def override_all(rows: Any, parent: Any = None) -> list[Any]:
        asked.append(rows)
        return [cid for cid, _label in rows]

    monkeypatch.setattr(ConstraintConflictDialog, "ask", staticmethod(override_all))
    before = _saved(window)
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth

    def centre(item: Any) -> Any:
        return next(p for p in get_anchor_points(item) if p.anchor_type == AnchorType.CENTER)

    # The symmetry tool's call (its gesture ends here), with the dialog answered.
    assert window.canvas_view.apply_constraint(
        ConstraintType.SYMMETRY_HORIZONTAL, centre(a), centre(c)) is None

    assert [str(cid) for cid, _label in asked[0]] == [held]
    assert UUID(held) not in window.canvas_scene.constraint_graph.constraints
    assert manager.undo_depth == depth + 1, "the override and the constraint: one step"
    manager.undo()
    assert _saved(window) == before, "one Ctrl+Z: the old constraint back, the new gone"


def test_the_lock_menu_entry_is_one_step_each_way(window: GardenPlannerApp) -> None:
    from PyQt6.QtWidgets import QMenu

    rect = _rect(window, 200, 250)
    manager = window.canvas_view.command_manager
    depth = manager.undo_depth
    menu = QMenu()
    action = rect.build_lock_context_menu(menu)
    assert action.text() == "Lock position"
    assert action.property("ogp_operation") == "lock_object_position"
    assert rect.dispatch_lock_action(action, action)
    assert rect.is_position_locked() and manager.undo_depth == depth + 1
    menu2 = QMenu()
    unlock = rect.build_lock_context_menu(menu2)
    assert unlock.property("ogp_operation") == "unlock_object_position"
    assert rect.dispatch_lock_action(unlock, unlock)
    assert not rect.is_position_locked() and manager.undo_depth == depth + 2


# --------------------------------------------------------------------------- GUI = agent


def _agent_args(name: str, items: list[Any], axis: str) -> dict[str, Any]:
    """The add_constraint call that names what the gesture picked."""
    picked = selected_points(name, items)
    kind = SCENARIOS[name][1]
    if name == "symmetry" and axis == "V":
        kind = type(kind).SYMMETRY_VERTICAL
    args: dict[str, Any] = {"constraint_type": kind.name}
    for role, point in zip("abc", picked, strict=False):
        args[f"{role}_item_id"] = str(point.item.item_id)
        args[f"{role}_anchor_type"] = point.anchor_type.name
        args[f"{role}_anchor_index"] = point.anchor_index
    if name in {"distance", "horizontal_distance", "vertical_distance", "edge_length"}:
        args["value"] = 250.0
    if name == "angle":
        args["value"] = 60.0
    return args


@pytest.mark.parametrize(("name", "rotation", "axis"), CASES)
def test_the_agent_makes_what_the_gui_tool_makes(
    canvas: Any, monkeypatch: pytest.MonkeyPatch, name: str, rotation: int, axis: str
) -> None:
    """Byte-identical saved constraint and identical geometry (the #819 round trip)."""
    modal_choices(monkeypatch, axis=axis)
    items = items_for(canvas, rotation)
    ctx = OpContext(SimpleNamespace(canvas_scene=canvas.scene(), canvas_view=canvas))
    args = _agent_args(name, items, axis)

    ops.add_constraint(ctx, **args)

    (constraint,) = canvas.scene().constraint_graph.constraints.values()
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))[f"{name}/{rotation}/{axis}"]
    assert _record(items, constraint) == golden
    assert canvas.command_manager.undo_depth == 1


def test_the_golden_cases_cover_every_tool() -> None:
    assert {name for name, _rotation, _axis in CASES} == set(SCENARIOS)


def test_a_gui_gesture_after_an_agent_constraint_sees_it(canvas: Any, monkeypatch: Any) -> None:
    """The two surfaces share one graph: a tool refuses what the agent already fixed."""
    modal_choices(monkeypatch)
    items = items_for(canvas)
    ctx = OpContext(SimpleNamespace(canvas_scene=canvas.scene(), canvas_view=canvas))
    ops.lock_object_position(ctx, item_id=str(items[0].item_id))
    from open_garden_planner.core.tools import constraint_tool as tools

    tool = tools.FixedConstraintTool(canvas)
    click(tool, anchor(items[0], AnchorType.CENTER).point)
    assert len(canvas.scene().constraint_graph.constraints) == 1
    assert canvas.command_manager.undo_depth == 1


def _lockable_items() -> dict[str, Any]:
    from PyQt6.QtCore import QPointF

    from open_garden_planner.ui.canvas.items import ArcItem, BezierItem, CircleItem, TextItem

    return {
        "rectangle": lambda: RectangleItem(0, 0, 200, 100),
        "circle": lambda: CircleItem(500.0, 500.0, 60.0),
        "text": lambda: TextItem(300, 300, content="Lockable"),
        "arc": lambda: ArcItem(QPointF(300.0, 220.0), 80.0, 20.0, 120.0, name="Arc"),
        "bezier": lambda: BezierItem(
            [QPointF(600.0, 120.0), QPointF(700.0, 260.0)],
            [QPointF(570.0, 160.0), QPointF(650.0, 210.0)],
            [QPointF(630.0, 90.0), QPointF(730.0, 280.0)],
            name="Bezier",
        ),
    }


@pytest.mark.parametrize("kind", sorted(_lockable_items()))
def test_every_lock_menu_item_locks_and_unlocks(canvas: Any, kind: str) -> None:
    """Arcs and Bezier curves are PositionLockMixin but not GardenItemMixin: the menu
    and the agent must reach them both ways (a lock that cannot be undone by the
    menu would strand the user)."""
    from PyQt6.QtWidgets import QMenu

    item = _lockable_items()[kind]()
    canvas.scene().addItem(item)
    manager = canvas.command_manager
    lock = item.build_lock_context_menu(QMenu())
    assert item.dispatch_lock_action(lock, lock)
    assert item.is_position_locked() and manager.undo_depth == 1
    unlock = item.build_lock_context_menu(QMenu())
    assert item.dispatch_lock_action(unlock, unlock)
    assert not item.is_position_locked() and manager.undo_depth == 2

    ctx = OpContext(SimpleNamespace(canvas_scene=canvas.scene(), canvas_view=canvas))
    ops.lock_object_position(ctx, item_id=str(item.item_id))
    assert item.is_position_locked()
    ops.unlock_object_position(ctx, item_id=str(item.item_id))
    assert not item.is_position_locked()
