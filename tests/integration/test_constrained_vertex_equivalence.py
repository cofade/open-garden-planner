"""The vertex tools and set_species end where the GUI ends, constrained cases included.

Issue #825's acceptance criterion: "the same change made through the GUI path and
through the tool ends in the same geometry". Each test makes one change the way the
user does, records every object's geometry and the constraints, undoes it, makes the
same change through the operation the agent's tool runs, and compares everything.

* ``set_vertex``: vertex edit mode, a real mouse drag of the vertex handle in the
  viewport. The drag projects the cursor onto what the constraints allow with every
  other object held still (``CanvasScene.project_vertex_drag``), and the release
  applies the solver's vertex corrections (``apply_vertex_release_corrections``).
  So in the GUI a constraint partner NEVER follows a vertex: a held vertex is bent.
  The tool therefore does the same and refuses a target the GUI would bend
  (``vertex_not_feasible``); it is compared at the point the drag reached.
* ``add_vertex``: a click on an edge's midpoint handle in vertex edit mode.
* ``delete_vertex``: the vertex handle's context menu runs ``_delete_vertex``. The
  menu itself (``QMenu.exec``) blocks a headless test, so the test calls the method its
  "Delete Vertex" action calls.
* ``set_species``: the Plant Details panel's species assignment
  (``PlantDatabasePanel._apply_species_to_item``, what Load and Create Custom Plant run).

Not compared, because the GUI path does not exist: vertex editing of a group member (a
group child's double-click and context menu go to its group, and the agent refuses it).

GUI defect pinned here (ADR-036 addendum of #825): the species assignment ignores
constraints (an EQUAL partner keeps its size, so the EQUAL breaks; the agent refuses).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtTest import QTest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, PolygonItem
from open_garden_planner.ui.canvas.items.vertex_handles import MidpointHandle, VertexHandle
from open_garden_planner.ui.constraint_presentation import constraint_satisfied
from open_garden_planner.ui.operations import constraints as constraint_ops
from open_garden_planner.ui.operations import garden as garden_ops
from open_garden_planner.ui.operations import geometry as geometry_ops
from open_garden_planner.ui.operations.context import OpContext
from tests.integration.constrained_cases import rect


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    view.resize(1000, 800)
    view.show()
    qtbot.waitExposed(view)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view,
                                     _project_manager=ProjectManager()))


def plan(ctx: OpContext) -> Any:
    """Every object's geometry and the constraints, as the file would save them."""
    snap = ProjectManager().snapshot_dict(ctx.scene)
    return snap.get("objects"), snap.get("constraints")


def same(gui: Any, agent: Any) -> None:
    """Equal plans; numbers to 1e-6 cm (a drag's and a call's last bits may differ).

    The set_vertex cases are chosen so the comparison is exact to that: ``set_vertex``
    applies the release corrections down to the solver's noise floor, while the GUI's
    drag drops those under 0.01 cm per axis (up to about 0.014 cm), so a case with such
    a correction could differ in that band. Each case asserts it has no correction at
    all (:func:`assert_no_release_corrections`).
    """
    if isinstance(gui, dict):
        assert set(gui) == set(agent), (gui, agent)
        for key in gui:
            same(gui[key], agent[key])
    elif isinstance(gui, list):
        assert len(gui) == len(agent), (gui, agent)
        for g, a in zip(gui, agent, strict=True):
            same(g, a)
    elif isinstance(gui, float):
        assert gui == pytest.approx(agent, abs=1e-6)
    else:
        assert gui == agent


def assert_no_release_corrections(ctx: OpContext, poly: Any, index: int) -> None:
    """The release solve of a vertex edit corrects nothing here, at ANY size: the shape
    has one constrained vertex, so it is not deformable and the solve has no vertex to
    correct. (The call is the agent's own: with nothing to correct it changes nothing.)"""
    assert ctx.view.apply_vertex_release_corrections(poly, index, drop_below=0.0) == []


def all_satisfied(ctx: OpContext) -> bool:
    graph = ctx.scene.constraint_graph
    return all(constraint_satisfied(ctx.scene, c) for c in graph.constraints.values())


def square(ctx: OpContext, x: float = 1000.0, y: float = 1000.0) -> Any:
    poly = PolygonItem([QPointF(0, 0), QPointF(300, 0), QPointF(300, 300), QPointF(0, 300)],
                       layer_id=ctx.scene.active_layer.id)
    poly.setPos(x, y)
    ctx.scene.addItem(poly)
    return poly


def vertex_scene(poly: Any, index: int) -> QPointF:
    return QPointF(poly.mapToScene(poly.polygon().at(index)))


def enter_vertex_mode(ctx: OpContext, poly: Any) -> None:
    ctx.scene.clearSelection()
    poly.setSelected(True)
    poly.enter_vertex_edit_mode()
    ctx.view.centerOn(poly)


def drag_vertex(ctx: OpContext, poly: Any, index: int, target: QPointF) -> None:
    """Drag the vertex handle to ``target`` with the mouse, as the user does."""
    enter_vertex_mode(ctx, poly)
    handle = next(child for child in poly.childItems()
                  if isinstance(child, VertexHandle) and child.vertex_index == index)
    viewport = ctx.view.viewport()
    start = ctx.view.mapFromScene(handle.scenePos())
    end = ctx.view.mapFromScene(target)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    QTest.mouseMove(viewport, end)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       end)
    poly.exit_vertex_edit_mode()


def corner_pinned_square(ctx: OpContext) -> tuple[Any, Any]:
    """A square whose corner 1 is held 400 cm from a rectangle's centre (DISTANCE on a
    vertex anchor): the corner may slide along that circle, nowhere else."""
    poly = square(ctx)
    other = rect(ctx, 1600.0, 900.0, 200.0, 100.0)
    corner = vertex_scene(poly, 1)
    centre = other.mapToScene(other.rect().center())
    distance = ((corner.x() - centre.x()) ** 2 + (corner.y() - centre.y()) ** 2) ** 0.5
    constraint_ops.add_constraint(
        ctx, constraint_type="DISTANCE", a_item_id=str(poly.item_id), a_anchor_type="CORNER",
        a_anchor_index=1, b_item_id=str(other.item_id), value=distance)
    assert all_satisfied(ctx)
    return poly, other


# --------------------------------------------------------------------------- set_vertex


def test_set_vertex_on_a_held_corner_ends_where_the_drag_ends(ctx: OpContext) -> None:
    """The drag pulls corner 1 off its DISTANCE circle: the GUI bends it back onto the
    circle and the partner stays. The tool given the point the drag reached ends in the
    same plan; the tool given the raw cursor point is refused with nothing changed."""
    poly, _other = corner_pinned_square(ctx)
    start = vertex_scene(poly, 1)
    cursor = QPointF(start.x() + 60.0, start.y() + 80.0)
    before = plan(ctx)
    drag_vertex(ctx, poly, 1, cursor)
    gui = plan(ctx)
    reached = vertex_scene(poly, 1)
    assert gui != before, "the drag moved the corner"
    assert all_satisfied(ctx)
    ctx.command_manager.undo()
    same(plan(ctx), before)

    raw = ctx.view.mapToScene(ctx.view.mapFromScene(cursor))  # the pixel the drag used
    assert ((raw.x() - reached.x()) ** 2 + (raw.y() - reached.y()) ** 2) ** 0.5 > 10.0, (
        "the GUI bent the corner back onto its circle")
    with pytest.raises(OperationRefused) as caught:
        geometry_ops.set_vertex(ctx, item_id=str(poly.item_id), index=1,
                                x=raw.x(), y=raw.y())
    assert caught.value.code == "vertex_not_feasible"
    same(plan(ctx), before)
    geometry_ops.set_vertex(ctx, item_id=str(poly.item_id), index=1,
                            x=reached.x(), y=reached.y())
    same(plan(ctx), gui)
    assert_no_release_corrections(ctx, poly, 1)


def test_set_vertex_on_a_free_corner_of_a_constrained_shape_matches_the_drag(
    ctx: OpContext
) -> None:
    """A corner no constraint holds moves freely in both paths; the held one stays."""
    poly, _other = corner_pinned_square(ctx)
    start = vertex_scene(poly, 3)
    before = plan(ctx)
    drag_vertex(ctx, poly, 3, QPointF(start.x() - 50.0, start.y() + 40.0))
    gui, reached = plan(ctx), vertex_scene(poly, 3)
    ctx.command_manager.undo()
    same(plan(ctx), before)
    geometry_ops.set_vertex(ctx, item_id=str(poly.item_id), index=3,
                            x=reached.x(), y=reached.y())
    same(plan(ctx), gui)
    assert_no_release_corrections(ctx, poly, 3)
    assert all_satisfied(ctx)


# --------------------------------------------------------------------------- add_vertex


def test_add_vertex_matches_the_midpoint_click(ctx: OpContext) -> None:
    """An edge's midpoint handle inserts a vertex before the held corner; the anchor is
    renumbered (TD-007) and nothing else moves, in both paths."""
    poly, _other = corner_pinned_square(ctx)
    a, b = vertex_scene(poly, 0), vertex_scene(poly, 1)
    midpoint = QPointF((a.x() + b.x()) / 2.0, (a.y() + b.y()) / 2.0)
    before = plan(ctx)
    enter_vertex_mode(ctx, poly)
    handle = next(child for child in poly.childItems()
                  if isinstance(child, MidpointHandle) and child._edge_index == 0)
    QTest.mouseClick(ctx.view.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, ctx.view.mapFromScene(handle.scenePos()))
    poly.exit_vertex_edit_mode()
    gui = plan(ctx)
    assert poly._get_vertex_count() == 5
    assert all_satisfied(ctx)
    ctx.command_manager.undo()
    same(plan(ctx), before)
    geometry_ops.add_vertex(ctx, item_id=str(poly.item_id), index=1,
                            x=midpoint.x(), y=midpoint.y())
    same(plan(ctx), gui)


# --------------------------------------------------------------------------- delete_vertex


@pytest.mark.parametrize("index", [1, 3])
def test_delete_vertex_matches_the_handles_delete(ctx: OpContext, index: int) -> None:
    """Deleting the held corner drops its DISTANCE (the anchor vanished); deleting
    another corner renumbers the held one. Same plan through both paths."""
    poly, _other = corner_pinned_square(ctx)
    before = plan(ctx)
    enter_vertex_mode(ctx, poly)
    poly._delete_vertex(index)  # the "Delete Vertex" action of the handle's menu
    poly.exit_vertex_edit_mode()
    gui = plan(ctx)
    ctx.command_manager.undo()
    same(plan(ctx), before)
    geometry_ops.delete_vertex(ctx, item_id=str(poly.item_id), index=index)
    same(plan(ctx), gui)
    assert all_satisfied(ctx)


# --------------------------------------------------------------------------- set_species


def plants(ctx: OpContext) -> tuple[Any, Any]:
    from open_garden_planner.core.commands import CreateItemCommand

    first = CircleItem(1000.0, 1000.0, 20.0, object_type=ObjectType.PERENNIAL,
                       layer_id=ctx.scene.active_layer.id)
    second = CircleItem(1400.0, 1000.0, 20.0, object_type=ObjectType.PERENNIAL,
                        layer_id=ctx.scene.active_layer.id)
    for plant in (first, second):
        ctx.command_manager.execute(CreateItemCommand(ctx.scene, plant, "plant"))
    return first, second


def gui_species(qtbot: Any, plant: Any, name: str) -> None:
    from open_garden_planner.services.bundled_species_db import (
        lookup_species,
        merge_calendar_data,
    )
    from open_garden_planner.ui.panels.plant_database_panel import PlantDatabasePanel

    panel = PlantDatabasePanel()
    qtbot.addWidget(panel)
    record = lookup_species(name)
    assert record is not None
    panel._apply_species_to_item(plant, merge_calendar_data(dict(record)))


def test_set_species_matches_the_plant_details_panel(ctx: OpContext, qtbot: Any) -> None:
    """A plant HORIZONTAL to another by their centres takes a larger species: the centre
    holds, so the constraint holds; same plan through both paths."""
    first, second = plants(ctx)
    constraint_ops.add_constraint(ctx, constraint_type="HORIZONTAL",
                                  a_item_id=str(first.item_id), b_item_id=str(second.item_id))
    before = plan(ctx)
    gui_species(qtbot, first, "Zucchini")
    gui = plan(ctx)
    assert first.radius == pytest.approx(90.0)
    ctx.command_manager.undo()
    same(plan(ctx), before)
    garden_ops.set_species(ctx, item_id=str(first.item_id), species="Zucchini",
                           apply_database_size=True)
    same(plan(ctx), gui)
    assert all_satisfied(ctx)


def test_set_species_with_an_equal_partner(ctx: OpContext, qtbot: Any) -> None:
    """GUI defect pinned: the Plant Details panel resizes the plant and leaves its EQUAL
    partner as it was, so the EQUAL breaks. The tool does not copy the break: it refuses
    (resize_object resizes the pair together), with nothing changed."""
    first, second = plants(ctx)
    constraint_ops.add_constraint(
        ctx, constraint_type="EQUAL", a_item_id=str(first.item_id), a_anchor_type="EDGE_TOP",
        b_item_id=str(second.item_id), b_anchor_type="EDGE_TOP")
    assert all_satisfied(ctx)
    before = plan(ctx)
    gui_species(qtbot, first, "Zucchini")
    assert first.radius == pytest.approx(90.0)
    assert second.radius == pytest.approx(20.0), "the GUI leaves the EQUAL partner"
    assert not all_satisfied(ctx), "the GUI breaks the EQUAL"
    ctx.command_manager.undo()
    same(plan(ctx), before)
    with pytest.raises(OperationRefused) as caught:
        garden_ops.set_species(ctx, item_id=str(first.item_id), species="Zucchini",
                               apply_database_size=True)
    assert caught.value.code == "blocked_by_constraint"
    same(plan(ctx), before)
