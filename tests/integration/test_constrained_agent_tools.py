"""The agent's geometry tools on constrained objects follow the GUI's rules (#825).

Each tool is driven through its operation on the cases of ``constrained_cases`` and
compared with what the GUI path did on the same case (``test_constrained_gui_matrix``):
where the GUI allows the change, the tool makes it as ONE undo step that lists every
object it changed, every constraint holds afterwards and one undo restores the plan
exactly; where the GUI refuses, the tool refuses and changes nothing, the redo stack
included.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.operations import objects as object_ops
from open_garden_planner.ui.operations import selection as selection_ops
from open_garden_planner.ui.operations.context import OpContext
from tests.integration.constrained_cases import (
    SETUPS,
    all_satisfied,
    build_case,
    changes,
    deformable_partner,
    grouped_partner,
    nudge,
    poses,
)
from tests.integration.test_constrained_gui_matrix import EXPECTED, assert_changes


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view,
                                     _project_manager=ProjectManager()))


def plan_state(ctx: OpContext) -> Any:
    """Everything a refusal must leave alone: geometry, constraints, both stacks."""
    shapes = []
    for item in ctx.scene.items():
        if getattr(item, "item_id", None) is None:
            continue
        geometry: Any = None
        if hasattr(item, "polygon"):
            geometry = tuple((p.x(), p.y()) for p in item.polygon())
        elif hasattr(item, "rect"):
            r = item.rect()
            geometry = (r.x(), r.y(), r.width(), r.height())
        shapes.append((str(item.item_id), item.pos().x(), item.pos().y(),
                       item.rotation(), geometry))
    manager = ctx.command_manager
    return (sorted(shapes), ctx.scene.constraint_graph.to_list(),
            manager.undo_depth, len(manager._redo_stack))


def refuses(ctx: OpContext, code: str, call: Any) -> OperationRefused:
    before = plan_state(ctx)
    with pytest.raises(OperationRefused) as caught:
        call()
    assert caught.value.code == code, caught.value
    assert plan_state(ctx) == before
    return caught.value


def with_redo(ctx: OpContext, items: dict[str, Any]) -> None:
    """Put one step on the redo stack, so a refusal is seen to leave it alone."""
    object_ops.move_object(ctx, item_id=str(items["C"].item_id), dx=10.0, dy=0.0)
    ctx.command_manager.undo()


def moved_ids(result: dict[str, Any]) -> set[str]:
    return {row["item_id"] for row in result["moved_objects"]
            if (row["old_x"], row["old_y"]) != (row["new_x"], row["new_y"])}


# --------------------------------------------------------------------------- moves

MOVE_TOOLS = ("move_object", "set_object_position", "move_objects")


def move(ctx: OpContext, tool: str, item: Any, dx: float) -> dict[str, Any]:
    item_id = str(item.item_id)
    if tool == "move_object":
        return object_ops.move_object(ctx, item_id=item_id, dx=dx, dy=0.0)
    if tool == "move_objects":
        return selection_ops.move_objects(ctx, item_ids=[item_id], dx=dx, dy=0.0)
    from open_garden_planner.ui.operations.resolve import item_center

    x, y = item_center(ctx, item)
    return object_ops.set_object_position(ctx, item_id=item_id, x=x + dx, y=y)


@pytest.mark.parametrize("kind", [k for k in SETUPS if k != "FIXED"])
@pytest.mark.parametrize("tool", MOVE_TOOLS)
def test_a_move_follows_the_nudge(ctx: OpContext, tool: str, kind: str) -> None:
    """The arrow-key row of the GUI matrix, through the agent's move tools."""
    items = build_case(ctx, kind)
    before, depth = poses(items), ctx.command_manager.undo_depth
    result = move(ctx, tool, items["A"], 50.0)
    expected, _steps, _satisfied, _restores = EXPECTED[("nudge", kind)]
    assert_changes(changes(before, poses(items)), expected, rotation=False)
    assert ctx.command_manager.undo_depth == depth + 1
    assert all_satisfied(ctx)
    names = {str(item.item_id): name for name, item in items.items()}
    assert {names[i] for i in moved_ids(result)} == set(expected)
    ctx.command_manager.undo()
    assert poses(items) == before


@pytest.mark.parametrize("tool", MOVE_TOOLS)
def test_a_locked_object_is_refused(ctx: OpContext, tool: str) -> None:
    items = build_case(ctx, "FIXED")
    with_redo(ctx, items)
    refusal = refuses(ctx, "fixed", lambda: move(ctx, tool, items["A"], 50.0))
    assert "unlock_object_position" in str(refusal)


@pytest.mark.parametrize("tool", MOVE_TOOLS)
def test_a_partner_locked_in_place_makes_the_move_unsatisfiable(
    ctx: OpContext, tool: str
) -> None:
    """A DISTANCE to a locked partner cannot hold after a move: the GUI's nudge commits
    the broken relation; the agent is refused, with nothing changed."""
    from open_garden_planner.ui.operations import constraints as constraint_ops

    items = build_case(ctx, "DISTANCE")
    constraint_ops.lock_object_position(ctx, item_id=str(items["B"].item_id))
    with_redo(ctx, items)
    refuses(ctx, "constraints_unsatisfiable", lambda: move(ctx, tool, items["A"], 50.0))


@pytest.mark.parametrize("tool", MOVE_TOOLS)
def test_a_constraint_into_a_turned_group_is_refused(ctx: OpContext, tool: str) -> None:
    """The GUI moves such a partner in the wrong frame (the matrix); the agent refuses."""
    a, _b, _group = grouped_partner(ctx)
    refuses(ctx, "constrained_group_member", lambda: move(ctx, tool, a, 50.0))


def test_a_group_with_a_constrained_member_is_refused(ctx: OpContext) -> None:
    _a, _b, group = grouped_partner(ctx)
    for call in (
        lambda: object_ops.move_object(ctx, item_id=str(group.item_id), dx=50.0, dy=0.0),
        lambda: selection_ops.move_objects(
            ctx, item_ids=[str(group.item_id)], dx=50.0, dy=0.0),
    ):
        refuses(ctx, "constrained_group_member", call)


@pytest.mark.parametrize("tool", MOVE_TOOLS)
def test_a_deformable_partner_follows_with_its_vertices(ctx: OpContext, tool: str) -> None:
    """The GUI's nudge drops these vertex corrections (the matrix); the agent keeps
    them, in the same one undo step."""
    a, poly = deformable_partner(ctx)
    vertices = [QPointF(p) for p in poly.polygon()]
    pos = QPointF(poly.pos())
    depth = ctx.command_manager.undo_depth
    result = move(ctx, tool, a, 50.0)
    assert all_satisfied(ctx)
    assert ctx.command_manager.undo_depth == depth + 1
    assert str(poly.item_id) in {row["item_id"] for row in result["moved_objects"]}
    ctx.command_manager.undo()
    assert [QPointF(p) for p in poly.polygon()] == vertices and poly.pos() == pos


def test_the_agent_move_ends_where_the_nudge_ends(ctx: OpContext, qtbot: Any) -> None:
    """Equivalence: the same 50 cm east through the arrow key and through move_object."""
    gui_items = build_case(ctx, "COINCIDENT")
    nudge(ctx, gui_items["A"])
    gui = poses(gui_items)
    ctx.command_manager.undo()
    object_ops.move_object(ctx, item_id=str(gui_items["A"].item_id), dx=50.0, dy=0.0)
    agent = poses(gui_items)
    for name in gui:
        assert all(abs(g - a) <= 0.05 for g, a in zip(gui[name], agent[name], strict=True))


# --------------------------------------------------------------------------- resize

#: The resize handle's rule (``_has_blocking_constraints``): these types allow it.
RESIZABLE = ("HORIZONTAL", "VERTICAL", "EQUAL", "PARALLEL")


@pytest.mark.parametrize("kind", RESIZABLE)
def test_a_resize_follows_the_handle(ctx: OpContext, kind: str) -> None:
    from open_garden_planner.ui.operations import geometry as geometry_ops

    items = build_case(ctx, kind)
    before, depth = poses(items), ctx.command_manager.undo_depth
    width = items["A"].rect().width() + 50.0
    result = geometry_ops.resize_object(
        ctx, item_id=str(items["A"].item_id), width=width, height=None, radius=None)
    assert items["A"].rect().width() == pytest.approx(width)
    if kind == "EQUAL":
        # The EQUAL partner is resized along, centre held, in the same step.
        assert items["B"].rect().width() == pytest.approx(width)
        assert str(items["B"].item_id) in {r["item_id"] for r in result["moved_objects"]}
    assert ctx.command_manager.undo_depth == depth + 1
    assert all_satisfied(ctx)
    ctx.command_manager.undo()
    assert poses(items) == before


@pytest.mark.parametrize(("kind", "code"), [
    ("DISTANCE", "blocked_by_constraint"), ("COINCIDENT", "blocked_by_constraint"),
    ("ANGLE", "blocked_by_constraint"), ("FIXED", "fixed"),
])
def test_a_resize_the_handle_refuses_is_refused(ctx: OpContext, kind: str, code: str) -> None:
    from open_garden_planner.ui.operations import geometry as geometry_ops

    items = build_case(ctx, kind)
    with_redo(ctx, items)
    refusal = refuses(ctx, code, lambda: geometry_ops.resize_object(
        ctx, item_id=str(items["A"].item_id), width=300.0, height=None, radius=None))
    assert "remove_constraints" in str(refusal) or "unlock_object_position" in str(refusal)


def test_the_far_arm_of_an_angle_is_not_resized(ctx: OpContext) -> None:
    """Weak spot 3 of #825: ``_has_blocking_constraints`` ignored an ANGLE's third
    anchor, so the handle resized C and broke the angle. Both paths refuse it now."""
    from open_garden_planner.ui.canvas.items.handle_geometry import _has_blocking_constraints
    from open_garden_planner.ui.operations import geometry as geometry_ops

    items = build_case(ctx, "ANGLE")
    assert _has_blocking_constraints(items["C"])
    refuses(ctx, "blocked_by_constraint", lambda: geometry_ops.resize_object(
        ctx, item_id=str(items["C"].item_id), width=300.0, height=None, radius=None))


# --------------------------------------------------------------------------- rotate

@pytest.mark.parametrize("kind", ["DISTANCE", "HORIZONTAL", "VERTICAL", "COINCIDENT",
                                  "EQUAL", "ANGLE"])
def test_a_rotation_follows_the_handle(ctx: OpContext, kind: str) -> None:
    """The rotation row of the GUI matrix, through rotate_object (30 degrees)."""
    from open_garden_planner.ui.operations import geometry as geometry_ops

    items = build_case(ctx, kind)
    before, depth = poses(items), ctx.command_manager.undo_depth
    result = geometry_ops.rotate_object(
        ctx, item_id=str(items["A"].item_id), angle=30.0, relative=True)
    expected, _steps, _satisfied, _restores = EXPECTED[("rotation", kind)]
    # The GUI's drag turned about 30.3 degrees, so its partner moved a little further.
    assert_changes(changes(before, poses(items)), expected, rotation=True)
    assert ctx.command_manager.undo_depth == depth + 1
    assert all_satisfied(ctx)
    names = {str(item.item_id): name for name, item in items.items()}
    assert {names[i] for i in moved_ids(result)} <= set(expected)
    ctx.command_manager.undo()
    assert poses(items) == before


@pytest.mark.parametrize(("kind", "code"), [
    ("PARALLEL", "blocked_by_constraint"), ("FIXED", "fixed"),
])
def test_a_rotation_the_handle_refuses_is_refused(
    ctx: OpContext, kind: str, code: str
) -> None:
    from open_garden_planner.ui.operations import geometry as geometry_ops

    items = build_case(ctx, kind)
    with_redo(ctx, items)
    refuses(ctx, code, lambda: geometry_ops.rotate_object(
        ctx, item_id=str(items["A"].item_id), angle=30.0, relative=True))


@pytest.mark.parametrize("start_angle", [0.0, 35.0])
def test_a_rotation_the_solver_cannot_satisfy_changes_nothing(
    ctx: OpContext, start_angle: float
) -> None:
    """COINCIDENT corners with a LOCKED partner: a turn moves A's corner off B's, and B
    may not follow, so the call is refused with the plan and both stacks untouched."""
    from open_garden_planner.ui.operations import constraints as constraint_ops
    from open_garden_planner.ui.operations import geometry as geometry_ops

    items = build_case(ctx, "COINCIDENT")
    if start_angle:
        geometry_ops.rotate_object(ctx, item_id=str(items["A"].item_id), angle=start_angle,
                                   relative=False)
    constraint_ops.lock_object_position(ctx, item_id=str(items["B"].item_id))
    with_redo(ctx, items)
    refuses(ctx, "constraints_unsatisfiable", lambda: geometry_ops.rotate_object(
        ctx, item_id=str(items["A"].item_id), angle=30.0, relative=True))


# --------------------------------------------------------------------------- vertices

def test_a_constrained_vertex_moves_its_partner_in_one_step(ctx: OpContext) -> None:
    from open_garden_planner.ui.operations import geometry as geometry_ops

    a, poly = deformable_partner(ctx)
    vertex = poly.mapToScene(poly.polygon().at(0))
    a_pos, depth = QPointF(a.pos()), ctx.command_manager.undo_depth
    result = geometry_ops.set_vertex(ctx, item_id=str(poly.item_id), index=0,
                                     x=vertex.x() - 40.0, y=vertex.y())
    assert result["vertex_x_cm"] == pytest.approx(vertex.x() - 40.0)
    assert a.pos().x() == pytest.approx(a_pos.x() - 40.0, abs=0.05)
    assert str(a.item_id) in moved_ids(result)
    assert all_satisfied(ctx) and ctx.command_manager.undo_depth == depth + 1
    ctx.command_manager.undo()
    assert a.pos() == a_pos


def test_a_vertex_write_that_breaks_an_edge_length_is_refused(ctx: OpContext) -> None:
    from open_garden_planner.ui.operations import constraints as constraint_ops
    from open_garden_planner.ui.operations import geometry as geometry_ops

    a, poly = deformable_partner(ctx)
    constraint_ops.add_constraint(
        ctx, constraint_type="EDGE_LENGTH", a_item_id=str(poly.item_id),
        a_anchor_type="EDGE_RIGHT", a_anchor_index=1, value=300.0)
    assert all_satisfied(ctx)
    vertex = poly.mapToScene(poly.polygon().at(2))
    with_redo(ctx, {"C": a})
    # The shape is held where it was asked, so its own edge length cannot be restored.
    refuses(ctx, "constraints_unsatisfiable", lambda: geometry_ops.set_vertex(
        ctx, item_id=str(poly.item_id), index=2, x=vertex.x(), y=vertex.y() + 80.0))


@pytest.mark.parametrize("tool", ["set_vertex", "add_vertex", "delete_vertex"])
def test_a_locked_shape_refuses_every_vertex_write(ctx: OpContext, tool: str) -> None:
    from open_garden_planner.ui.operations import constraints as constraint_ops
    from open_garden_planner.ui.operations import geometry as geometry_ops

    _a, poly = deformable_partner(ctx)
    constraint_ops.lock_object_position(ctx, item_id=str(poly.item_id))
    item_id = str(poly.item_id)
    calls = {
        "set_vertex": lambda: geometry_ops.set_vertex(ctx, item_id=item_id, index=1,
                                                      x=1600.0, y=1000.0),
        "add_vertex": lambda: geometry_ops.add_vertex(ctx, item_id=item_id, index=1,
                                                      x=1400.0, y=900.0),
        "delete_vertex": lambda: geometry_ops.delete_vertex(ctx, item_id=item_id, index=1),
    }
    refuses(ctx, "fixed", calls[tool])


# --------------------------------------------------------------------------- the post-check

@pytest.mark.parametrize("tool", ["move_object", "rotate_object", "resize_object"])
def test_a_constraint_the_solve_would_break_refuses_with_nothing_changed(
    ctx: OpContext, tool: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Convergence is not satisfaction (Newton skips PARALLEL, PERPENDICULAR, EQUAL and
    FIXED): the trial asks the Constraints panel's own test of every constraint that held,
    and a broken one refuses the call with the plan and both stacks untouched. The test
    is forced here, so the refusal path itself is pinned."""
    from open_garden_planner.ui import constraint_presentation
    from open_garden_planner.ui.operations import geometry as geometry_ops

    items = build_case(ctx, "HORIZONTAL")
    with_redo(ctx, items)
    calls = {
        "move_object": lambda: object_ops.move_object(
            ctx, item_id=str(items["A"].item_id), dx=10.0, dy=0.0),
        "rotate_object": lambda: geometry_ops.rotate_object(
            ctx, item_id=str(items["A"].item_id), angle=20.0, relative=True),
        "resize_object": lambda: geometry_ops.resize_object(
            ctx, item_id=str(items["A"].item_id), width=260.0, height=None, radius=None),
    }
    before = plan_state(ctx)
    held = {"calls": 0}
    real = constraint_presentation.constraint_satisfied

    def flaky(scene: Any, constraint: Any) -> bool:
        # The first ask (before the trial) is truthful; every later one says "broken".
        held["calls"] += 1
        return real(scene, constraint) if held["calls"] == 1 else False

    monkeypatch.setattr(constraint_presentation, "constraint_satisfied", flaky)
    with pytest.raises(OperationRefused) as caught:
        calls[tool]()
    assert caught.value.code == "constraint_broken"
    assert "HORIZONTAL" in str(caught.value)
    assert plan_state(ctx) == before
