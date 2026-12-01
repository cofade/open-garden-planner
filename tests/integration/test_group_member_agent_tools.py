"""A member of a group follows the drill-down's rules through the agent tools (#825).

The GUI edits one member of a group through the drill-down focus (ADR-075, FR-DRILL-02):
it may be moved, resized and rotated inside its group and its appearance, species and
notes edited; its layer cannot change, Cut and Delete are refused, and a member that is
(or whose group is) constrained does not move. The agent's tools follow the same list:

=====================  ======================================================
may (a member)         move_object, set_object_position, resize_object,
                       rotate_object, set_species, set_object_properties,
                       set_plant_details; get_object, get_geometry,
                       list_object_properties, get_plant_details read it
may not                delete_object, set_object_layer, the vertex writes, and
                       every other write; a constrained member; a member of a
                       scaled group
=====================  ======================================================

Each allowed write is one undo step and leaves the member in its group; the cases run
in a group that is offset, turned and nested, where a frame mistake would show.
"""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.agent import queries
from open_garden_planner.core.commands import RotateItemCommand
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.geometry_apply import apply_rotation
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from open_garden_planner.ui.operations import constraints as constraint_ops
from open_garden_planner.ui.operations import garden as garden_ops
from open_garden_planner.ui.operations import geometry as geometry_ops
from open_garden_planner.ui.operations import layers as layer_ops
from open_garden_planner.ui.operations import objects as object_ops
from open_garden_planner.ui.operations import properties as property_ops
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.resolve import item_center
from open_garden_planner.ui.operations.selection import group_items


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view,
                                     _project_manager=ProjectManager()))


def _rect(ctx: OpContext, x: float, y: float, w: float = 200.0, h: float = 100.0) -> Any:
    item = RectangleItem(0, 0, w, h, layer_id=ctx.scene.active_layer.id)
    item.setPos(x, y)
    item.setTransformOriginPoint(item.rect().center())
    ctx.scene.addItem(item)
    return item


def grouped(ctx: OpContext, *, angle: float, nested: bool) -> dict[str, Any]:
    """A table (rectangle) and a bench (a plant, so it can take a species) in a group
    that is turned by ``angle``; ``nested`` puts that group inside an outer group."""
    table = _rect(ctx, 1000.0, 1000.0)
    bench = CircleItem(1300.0, 1050.0, 30.0, object_type=ObjectType.PERENNIAL,
                       layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(bench)
    inner = group_items(ctx, [table, bench]).group
    if angle:
        ctx.command_manager.execute(RotateItemCommand(inner, 0.0, angle, apply_rotation))
    outer = None
    if nested:
        other = _rect(ctx, 2000.0, 2000.0)
        outer = group_items(ctx, [inner, other]).group
    return {"table": table, "bench": bench, "inner": inner, "outer": outer}


def snapshot(ctx: OpContext) -> dict[str, Any]:
    return ProjectManager().snapshot_dict(ctx.scene)


POSES = [(0.0, False), (25.0, False), (25.0, True)]


@pytest.mark.parametrize(("angle", "nested"), POSES)
def test_reads_address_a_member_in_the_scene_frame(
    ctx: OpContext, angle: float, nested: bool
) -> None:
    case = grouped(ctx, angle=angle, nested=nested)
    member = case["table"]
    qt_centre = member.mapToScene(member.rect().center())
    detail = queries.get_object(snapshot(ctx), str(member.item_id))
    assert detail is not None
    assert detail.center_x_cm == pytest.approx(qt_centre.x(), abs=1e-6)
    assert detail.center_y_cm == pytest.approx(qt_centre.y(), abs=1e-6)
    assert detail.rotation_deg == pytest.approx(angle)
    geometry = geometry_ops.get_geometry(ctx, item_id=str(member.item_id))
    assert geometry["item_id"] == str(member.item_id)
    assert item_center(ctx, member) == pytest.approx((qt_centre.x(), qt_centre.y()))
    assert property_ops.list_object_properties(ctx, item_id=str(member.item_id))


@pytest.mark.parametrize(("angle", "nested"), POSES)
@pytest.mark.parametrize("tool", ["move_object", "set_object_position"])
def test_a_member_moves_inside_its_group(
    ctx: OpContext, tool: str, angle: float, nested: bool
) -> None:
    case = grouped(ctx, angle=angle, nested=nested)
    member, inner = case["table"], case["inner"]
    start, group_pos = item_center(ctx, member), QPointF(inner.pos())
    before, depth = snapshot(ctx), ctx.command_manager.undo_depth
    if tool == "move_object":
        result = object_ops.move_object(ctx, item_id=str(member.item_id), dx=40.0, dy=-30.0)
    else:
        result = object_ops.set_object_position(
            ctx, item_id=str(member.item_id), x=start[0] + 40.0, y=start[1] - 30.0)
    # The member moved by the scene offset asked for, inside its group; the group stayed.
    assert (result["x"], result["y"]) == pytest.approx((start[0] + 40.0, start[1] - 30.0))
    assert item_center(ctx, member) == pytest.approx((start[0] + 40.0, start[1] - 30.0))
    assert member.parentItem() is inner and inner.pos() == group_pos
    assert ctx.command_manager.undo_depth == depth + 1
    ctx.command_manager.undo()
    assert snapshot(ctx)["objects"] == before["objects"]


@pytest.mark.parametrize(("angle", "nested"), POSES)
def test_a_member_is_resized_and_turned_inside_its_group(
    ctx: OpContext, angle: float, nested: bool
) -> None:
    case = grouped(ctx, angle=angle, nested=nested)
    member = case["table"]
    centre = item_center(ctx, member)
    before = snapshot(ctx)
    geometry_ops.resize_object(ctx, item_id=str(member.item_id), width=260.0, height=None,
                               radius=None)
    assert member.rect().width() == pytest.approx(260.0)
    assert item_center(ctx, member) == pytest.approx(centre), "its centre held"
    geometry_ops.rotate_object(ctx, item_id=str(member.item_id), angle=15.0, relative=True)
    assert member.rotation_angle == pytest.approx(15.0)
    assert item_center(ctx, member) == pytest.approx(centre)
    assert member.parentItem() is case["inner"]
    ctx.command_manager.undo()
    ctx.command_manager.undo()
    assert snapshot(ctx)["objects"] == before["objects"]


def test_a_member_takes_a_species_and_a_colour(ctx: OpContext) -> None:
    """Manual test 5 of #825: "make the bench in that group red"."""
    case = grouped(ctx, angle=25.0, nested=False)
    bench = case["bench"]
    depth = ctx.command_manager.undo_depth
    property_ops.set_object_properties(
        ctx, item_ids=[str(bench.item_id)], properties={"fill_color": "#FF0000"})
    garden_ops.set_species(ctx, item_id=str(bench.item_id), species="Tomato",
                           apply_database_size=True)
    property_ops.set_plant_details(ctx, item_id=str(bench.item_id),
                                   details={"notes": "By the table"})
    assert property_ops.get_plant_details(ctx, item_id=str(bench.item_id))
    assert bench.metadata.get("plant_species") is not None
    assert bench.parentItem() is case["inner"]
    assert ctx.command_manager.undo_depth == depth + 3


def refuses(ctx: OpContext, code: str, call: Any) -> str:
    before = (snapshot(ctx)["objects"], ctx.scene.constraint_graph.to_list(),
              ctx.command_manager.undo_depth, len(ctx.command_manager._redo_stack))
    with pytest.raises(OperationRefused) as caught:
        call()
    assert caught.value.code == code, caught.value
    after = (snapshot(ctx)["objects"], ctx.scene.constraint_graph.to_list(),
             ctx.command_manager.undo_depth, len(ctx.command_manager._redo_stack))
    assert after == before
    return str(caught.value)


@pytest.mark.parametrize("nested", [False, True])
def test_what_the_drill_down_refuses_is_refused(ctx: OpContext, nested: bool) -> None:
    from open_garden_planner.models.layer import Layer

    case = grouped(ctx, angle=25.0, nested=nested)
    member = case["table"]
    item_id = str(member.item_id)
    other_layer = Layer(name="Other")
    ctx.scene.add_layer(other_layer)
    refuses(ctx, "group_member", lambda: object_ops.delete_object(ctx, item_id=item_id))
    refuses(ctx, "group_member", lambda: layer_ops.set_object_layer(
        ctx, item_id=item_id, layer_id=str(other_layer.id)))


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("tool", ["move_object", "set_object_position", "resize_object",
                                  "rotate_object"])
def test_a_constrained_member_or_group_is_refused(
    ctx: OpContext, tool: str, nested: bool
) -> None:
    """The drill-down refuses movement of a member whose own id, or its group's, takes
    part in a constraint; the agent refuses it, and the other geometry writes, too."""
    case = grouped(ctx, angle=25.0, nested=nested)
    member = case["table"]
    # The lock is on a GROUP around the member (the outermost one when nested), the
    # case a defect would miss.
    top = case["outer"] if nested else case["inner"]
    constraint_ops.lock_object_position(ctx, item_id=str(top.item_id))
    item_id = str(member.item_id)
    calls = {
        "move_object": lambda: object_ops.move_object(ctx, item_id=item_id, dx=5.0, dy=0.0),
        "set_object_position": lambda: object_ops.set_object_position(
            ctx, item_id=item_id, x=100.0, y=100.0),
        "resize_object": lambda: geometry_ops.resize_object(
            ctx, item_id=item_id, width=250.0, height=None, radius=None),
        "rotate_object": lambda: geometry_ops.rotate_object(
            ctx, item_id=item_id, angle=10.0, relative=True),
    }
    refuses(ctx, "constrained_group_member", calls[tool])


def test_a_member_of_a_scaled_group_is_refused(ctx: OpContext) -> None:
    case = grouped(ctx, angle=0.0, nested=False)
    case["inner"].setScale(1.5)
    refuses(ctx, "group_member", lambda: object_ops.move_object(
        ctx, item_id=str(case["table"].item_id), dx=5.0, dy=0.0))


def test_a_member_vertex_write_is_refused(ctx: OpContext) -> None:
    from open_garden_planner.ui.canvas.items import PolygonItem

    poly = PolygonItem([QPointF(0, 0), QPointF(100, 0), QPointF(50, 80)],
                       layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(poly)
    group_items(ctx, [poly, _rect(ctx, 500.0, 500.0)])
    refuses(ctx, "group_member", lambda: geometry_ops.set_vertex(
        ctx, item_id=str(poly.item_id), index=0, x=10.0, y=10.0))


def test_the_drill_down_and_the_agent_move_a_member_alike(ctx: OpContext) -> None:
    """Equivalence: the arrow key on a drilled-down member and move_object end alike."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QKeyEvent

    case = grouped(ctx, angle=25.0, nested=True)
    member = case["table"]
    view = ctx.view
    ctx.scene.clearSelection()
    case["outer"].setSelected(True)
    view.begin_group_drill_down(member)
    assert view.drill_down_item is member
    start = item_center(ctx, member)
    view._move_selected_items(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))
    gui = item_center(ctx, member)
    ctx.command_manager.undo()
    object_ops.move_object(ctx, item_id=str(member.item_id), dx=gui[0] - start[0],
                           dy=gui[1] - start[1])
    assert item_center(ctx, member) == pytest.approx(gui, abs=1e-6)
    assert math.hypot(gui[0] - start[0], gui[1] - start[1]) > 1.0


@pytest.mark.parametrize(("angle", "nested"), POSES)
def test_the_properties_panel_resizes_a_member_where_it_stands(
    qtbot: Any, ctx: OpContext, angle: float, nested: bool
) -> None:
    """The size fields keep a member's corner where it is (found by #825): the resize's
    anchor was solved in scene coordinates while pos() is in the group's frame, so a
    member of an offset or turned group jumped by its group's offset."""
    from PyQt6.QtWidgets import QDoubleSpinBox

    from open_garden_planner.ui.panels.properties_panel import PropertiesPanel

    case = grouped(ctx, angle=angle, nested=nested)
    member = case["table"]
    corner = member.mapToScene(member.rect().topLeft())
    panel = PropertiesPanel(command_manager=ctx.command_manager)
    qtbot.addWidget(panel)
    width, height = QDoubleSpinBox(), QDoubleSpinBox()
    width.setRange(0, 1e6)
    height.setRange(0, 1e6)
    width.setValue(260.0)
    height.setValue(member.rect().height())
    panel._on_dimension_changed(member, "rect_size", width_spin=width, height_spin=height)
    assert member.rect().width() == pytest.approx(260.0)
    moved = member.mapToScene(member.rect().topLeft())
    assert (moved.x(), moved.y()) == pytest.approx((corner.x(), corner.y()), abs=1e-6)


# --------------------------------------------------------------------------- bed links

def _bed(ctx: OpContext, x: float, y: float) -> Any:
    from open_garden_planner.core.commands import CreateItemCommand

    bed = RectangleItem(0, 0, 400.0, 300.0, object_type=ObjectType.RAISED_BED,
                        layer_id=ctx.scene.active_layer.id)
    bed.setPos(x, y)
    bed.setTransformOriginPoint(bed.rect().center())
    ctx.command_manager.execute(CreateItemCommand(ctx.scene, bed, "bed"))
    return bed


def _plant(ctx: OpContext, x: float, y: float) -> Any:
    from open_garden_planner.core.commands import CreateItemCommand

    plant = CircleItem(x, y, 15.0, object_type=ObjectType.PERENNIAL,
                       layer_id=ctx.scene.active_layer.id)
    ctx.command_manager.execute(CreateItemCommand(ctx.scene, plant, "plant"))
    return plant


def assert_same_plan(gui: Any, agent: Any) -> None:
    """Equal records, links included, numbers to 1e-6 cm (a rotated move's last bits)."""
    if isinstance(gui, dict):
        assert set(gui) == set(agent), (gui, agent)
        for key in gui:
            assert_same_plan(gui[key], agent[key])
    elif isinstance(gui, list):
        assert len(gui) == len(agent), (gui, agent)
        for g, a in zip(gui, agent, strict=True):
            assert_same_plan(g, a)
    elif isinstance(gui, float):
        assert gui == pytest.approx(agent, abs=1e-6)
    else:
        assert gui == agent


def _links(*plants: Any) -> list[Any]:
    return [plant.parent_bed_id for plant in plants]


def _arrow_then_agent(ctx: OpContext, member: Any, steps: int) -> tuple[Any, Any]:
    """Move ``member`` east by ``steps`` arrow presses in the drill-down, read the
    outcome, undo it, and make the same scene move with move_object."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QKeyEvent

    view = ctx.view
    ctx.scene.clearSelection()
    top = member
    while top.parentItem() is not None:
        top = top.parentItem()
    top.setSelected(True)
    view.begin_group_drill_down(member)
    start = item_center(ctx, member)
    for _ in range(steps):
        view._move_selected_items(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Right,
                                            Qt.KeyboardModifier.NoModifier))
    gui = snapshot(ctx)["objects"]
    end = item_center(ctx, member)
    for _ in range(steps):
        ctx.command_manager.undo()
    view._clear_group_drill_down()
    ctx.scene.clearSelection()
    object_ops.move_object(ctx, item_id=str(member.item_id), dx=end[0] - start[0],
                           dy=end[1] - start[1])
    return gui, snapshot(ctx)["objects"]


@pytest.mark.parametrize("angle", [0.0, 25.0])
def test_a_member_plant_crossing_a_bed_relinks_as_the_drill_down_does(
    ctx: OpContext, angle: float
) -> None:
    """A member plant moved into a top-level bed: the agent's move and the drill-down's
    arrow keys end with the same plan, links included; one undo restores the link."""
    bed = _bed(ctx, 1600.0, 900.0)
    case = grouped(ctx, angle=angle, nested=False)
    bench = case["bench"]
    before_links = _links(bench)
    gui, agent = _arrow_then_agent(ctx, bench, steps=8)
    assert_same_plan(gui, agent)
    ctx.command_manager.undo()
    assert _links(bench) == before_links
    assert bed.scene() is ctx.scene


@pytest.mark.parametrize("angle", [0.0, 25.0])
def test_a_member_bed_carries_its_plants_as_the_drill_down_does(
    ctx: OpContext, angle: float
) -> None:
    """A member bed with a linked co-member plant and a linked top-level plant: the
    plants follow once and keep their link, as with the drill-down's arrow keys."""
    from open_garden_planner.ui.operations.selection import group_items

    bed = _bed(ctx, 1000.0, 1000.0)
    inner_plant = _plant(ctx, 1100.0, 1100.0)
    other = _rect(ctx, 1600.0, 1000.0)
    assert inner_plant.parent_bed_id == bed.item_id
    group = group_items(ctx, [bed, inner_plant, other]).group
    if angle:
        ctx.command_manager.execute(RotateItemCommand(group, 0.0, angle, apply_rotation))
    outer_plant = _plant(ctx, *_scene_point(bed, 300.0, 200.0))
    assert outer_plant.parent_bed_id == bed.item_id
    gui, agent = _arrow_then_agent(ctx, bed, steps=2)
    assert_same_plan(gui, agent)
    assert _links(inner_plant, outer_plant) == [bed.item_id, bed.item_id]


def _scene_point(item: Any, x: float, y: float) -> tuple[float, float]:
    point = item.mapToScene(QPointF(x, y))
    return point.x(), point.y()


def test_a_member_plant_keeps_its_place_when_it_takes_a_species(ctx: OpContext) -> None:
    case = grouped(ctx, angle=25.0, nested=True)
    bench = case["bench"]
    centre = item_center(ctx, bench)
    garden_ops.set_species(ctx, item_id=str(bench.item_id), species="Zucchini",
                           apply_database_size=True)
    assert item_center(ctx, bench) == pytest.approx(centre)


@pytest.mark.parametrize(("angle", "nested"), POSES)
def test_a_member_turn_speaks_the_scene_angle(
    ctx: OpContext, angle: float, nested: bool
) -> None:
    """Review P1-4: rotate_object's absolute angle, its rotation_deg, get_geometry and
    get_object all speak the member's angle in the plan's frame (its groups' turns
    included); the stored angle stays the member's own, in its group's frame."""
    case = grouped(ctx, angle=angle, nested=nested)
    member = case["table"]
    item_id = str(member.item_id)
    result = geometry_ops.rotate_object(ctx, item_id=item_id, angle=40.0, relative=False)
    assert result["rotation_deg"] == pytest.approx(40.0)
    assert member.rotation_angle == pytest.approx(40.0 - angle)
    assert geometry_ops.get_geometry(ctx, item_id=item_id)["rotation_deg"] == pytest.approx(40.0)
    detail = queries.get_object(snapshot(ctx), item_id)
    assert detail is not None and detail.rotation_deg == pytest.approx(40.0)
    again = geometry_ops.rotate_object(ctx, item_id=item_id, angle=40.0, relative=False)
    assert again["undo_description"] == "No change"


def test_member_angles_are_reported_in_0_to_360(ctx: OpContext) -> None:
    """Review round 2: a member turned past 0 degrees in the scene reads back in [0, 360)
    from rotate_object, get_geometry and get_object; a scene angle equal to the group's
    turn is stored as exactly 0 (the #1022 zero rule on the stored angle)."""
    case = grouped(ctx, angle=25.0, nested=False)
    member = case["table"]
    item_id = str(member.item_id)
    result = geometry_ops.rotate_object(ctx, item_id=item_id, angle=-30.0, relative=False)
    assert result["rotation_deg"] == pytest.approx(330.0)
    assert geometry_ops.get_geometry(ctx, item_id=item_id)["rotation_deg"] == pytest.approx(
        330.0)
    detail = queries.get_object(snapshot(ctx), item_id)
    assert detail is not None and detail.rotation_deg == pytest.approx(330.0)
    geometry_ops.rotate_object(ctx, item_id=item_id, angle=25.0 + 1e-9, relative=False)
    assert member.rotation_angle == 0.0
