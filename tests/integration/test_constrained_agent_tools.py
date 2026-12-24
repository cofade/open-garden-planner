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

def test_a_vertex_held_by_a_partner_is_refused_not_bent(ctx: OpContext) -> None:
    """The GUI's vertex drag holds every other object still and projects the cursor onto
    the point the constraint allows (here: A's corner, so the vertex cannot move). The
    agent asked for an exact point: refused with the nearest allowed point named, never
    bent, never pulling the partner along (test_constrained_vertex_equivalence)."""
    from open_garden_planner.ui.operations import geometry as geometry_ops

    a, poly = deformable_partner(ctx)
    vertex = poly.mapToScene(poly.polygon().at(0))
    with_redo(ctx, {"C": a})
    refusal = refuses(ctx, "vertex_not_feasible", lambda: geometry_ops.set_vertex(
        ctx, item_id=str(poly.item_id), index=0, x=vertex.x() - 40.0, y=vertex.y()))
    assert "COINCIDENT" in str(refusal)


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
    # The vertex is held by its COINCIDENT and the edge length: the GUI would bend it.
    refuses(ctx, "vertex_not_feasible", lambda: geometry_ops.set_vertex(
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
    FIXED, and the global gate also counts pairs the edit holds still): the trial measures
    every held constraint's own residual before and after, and one the solve leaves out
    of tolerance refuses the call with the plan and both stacks untouched. The measure is
    forced here, so the refusal path itself is pinned."""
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
    measured = {"calls": 0}
    real = constraint_presentation.constraint_residual

    def flaky(scene: Any, constraint: Any) -> float | None:
        # The first measure (before the trial) is truthful; every later one is 5 cm off.
        measured["calls"] += 1
        return real(scene, constraint) if measured["calls"] == 1 else 5.0

    monkeypatch.setattr(constraint_presentation, "constraint_residual", flaky)
    with pytest.raises(OperationRefused) as caught:
        calls[tool]()
    assert caught.value.code == "constraints_unsatisfiable"
    assert "HORIZONTAL" in str(caught.value)
    assert plan_state(ctx) == before


# --------------------------------------------------------------------------- the other types

#: The constraint types the GUI matrix does not drive, each as its add_constraint
#: anchors: (role, object, anchor type, index), and a value.
OTHER_TYPES: dict[str, tuple[list[tuple[str, str, str, int]], float | None]] = {
    "EDGE_LENGTH": ([("a", "A", "EDGE_TOP", 0)], 200.0),
    "HORIZONTAL_DISTANCE": ([("a", "A", "CENTER", 0), ("b", "B", "CENTER", 0)], 500.0),
    "VERTICAL_DISTANCE": ([("a", "A", "CENTER", 0), ("b", "B", "CENTER", 0)], 300.0),
    "SYMMETRY_HORIZONTAL": ([("a", "A", "CENTER", 0), ("b", "B", "CENTER", 0)], None),
    "SYMMETRY_VERTICAL": ([("a", "A", "CENTER", 0), ("b", "B", "CENTER", 0)], None),
    "PERPENDICULAR": ([("a", "A", "EDGE_TOP", 0), ("b", "B", "EDGE_LEFT", 0)], None),
    "POINT_ON_EDGE": ([("a", "A", "CORNER", 1), ("b", "B", "CORNER", 0),
                       ("c", "B", "CORNER", 1)], None),
    "POINT_ON_CIRCLE": ([("a", "A", "CENTER", 0), ("b", "P", "CENTER", 0)], None),
}


def other_case(ctx: OpContext, kind: str) -> tuple[dict[str, Any], Any]:
    from open_garden_planner.ui.canvas.items import CircleItem
    from open_garden_planner.ui.operations import constraints as constraint_ops
    from tests.integration.constrained_cases import rect

    items = {"A": rect(ctx, 1000.0, 1000.0, 200.0, 100.0),
             "B": rect(ctx, 1500.0, 1300.0, 200.0, 100.0)}
    circle = CircleItem(1700.0, 900.0, 250.0, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(circle)
    items["P"] = circle
    anchors, value = OTHER_TYPES[kind]
    params: dict[str, Any] = {"constraint_type": kind}
    for role, name, anchor_type, index in anchors:
        params.update({f"{role}_item_id": str(items[name].item_id),
                       f"{role}_anchor_type": anchor_type, f"{role}_anchor_index": index})
    if value is not None:
        params["value"] = value
    added = constraint_ops.add_constraint(ctx, **params)
    graph = ctx.scene.constraint_graph
    return items, graph.constraints[__import__("uuid").UUID(added["constraint_id"])]


def symmetric(constraint: Any, items: dict[str, Any]) -> bool:
    """SYMMETRY_* by hand, at 0.1 cm (finer than the panel's 1 cm test, #1126)."""
    a = items["A"].mapToScene(items["A"].rect().center())
    b = items["B"].mapToScene(items["B"].rect().center())
    axis = constraint.target_distance
    if constraint.constraint_type.name == "SYMMETRY_HORIZONTAL":
        return abs(b.x() - a.x()) < 0.1 and abs(a.y() + b.y() - 2 * axis) < 0.1
    return abs(b.y() - a.y()) < 0.1 and abs(a.x() + b.x() - 2 * axis) < 0.1


@pytest.mark.parametrize("kind", list(OTHER_TYPES))
@pytest.mark.parametrize("tool", ["move_object", "rotate_object"])
def test_the_other_constraint_types_hold_or_refuse(ctx: OpContext, tool: str, kind: str) -> None:
    """Every constraint type the tools now accept either still holds after the call (by the
    panel's test, by hand for SYMMETRY) as ONE step, or is refused with nothing changed."""
    from open_garden_planner.ui.operations import geometry as geometry_ops

    items, constraint = other_case(ctx, kind)
    item_id = str(items["A"].item_id)
    before, depth = plan_state(ctx), ctx.command_manager.undo_depth
    try:
        if tool == "move_object":
            object_ops.move_object(ctx, item_id=item_id, dx=50.0, dy=20.0)
        else:
            geometry_ops.rotate_object(ctx, item_id=item_id, angle=20.0, relative=True)
    except OperationRefused as refused:
        assert refused.code in OUTCOMES[(tool, kind)], refused
        assert plan_state(ctx) == before
        return
    assert "ok" in OUTCOMES[(tool, kind)], f"{tool} {kind} succeeded"
    assert ctx.command_manager.undo_depth == depth + 1
    if kind.startswith("SYMMETRY"):
        assert symmetric(constraint, items)
    else:
        assert all_satisfied(ctx)
    after = plan_state(ctx)
    ctx.command_manager.undo()
    assert plan_state(ctx)[:2] == before[:2]
    ctx.command_manager.redo()
    assert plan_state(ctx)[:2] == after[:2], "one redo gives back the plan after the call"


#: What each (tool, type) does: "ok" (the constraint holds after one step) or a code.
OUTCOMES: dict[tuple[str, str], set[str]] = {
    (tool, kind): {"ok"} for tool in ("move_object", "rotate_object") for kind in OTHER_TYPES
}
# The rotation handle refuses an inter-object PERPENDICULAR, and so does rotate_object.
OUTCOMES[("rotate_object", "PERPENDICULAR")] = {"blocked_by_constraint"}


@pytest.mark.parametrize("tool", MOVE_TOOLS)
def test_a_constraint_on_an_object_the_solver_cannot_place_is_refused(
    ctx: OpContext, tool: str
) -> None:
    """A constraint whose partner is not a garden object or a helper line (a record a
    hand-edited or old file left, naming a missing object): the solver cannot place the
    partner and the panel cannot read it, so the relation would break unseen. Refused
    with nothing changed. (A constraint cannot be ATTACHED to an arc or a bezier curve;
    only a lock addresses one, alone in its component.)"""
    import uuid

    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType
    from tests.integration.constrained_cases import rect

    a = rect(ctx, 1000.0, 1000.0, 200.0, 100.0)
    ctx.scene.constraint_graph.add_constraint(
        AnchorRef(a.item_id, AnchorType.CENTER), AnchorRef(uuid.uuid4(), AnchorType.CENTER),
        300.0)
    refuses(ctx, "constraint_unverifiable", lambda: move(ctx, tool, a, 50.0))


@pytest.mark.parametrize("chain", [False, True], ids=("direct", "transitive"))
def test_equal_resize_protects_a_partner_on_a_locked_layer(ctx: OpContext, chain: bool) -> None:
    from open_garden_planner.models.layer import Layer
    from open_garden_planner.ui.canvas.items.resize_handle import HandlePosition, ResizeHandle
    from open_garden_planner.ui.operations.constraints import add_constraint
    from open_garden_planner.ui.operations.geometry import resize_object
    from tests.integration.constrained_cases import rect

    items = build_case(ctx, "EQUAL")
    a, b = items["A"], items["B"]
    partner = b
    if chain:
        partner = rect(ctx, 2000, 1000, 200, 100)
        add_constraint(
            ctx, constraint_type="EQUAL",
            a_item_id=str(b.item_id), a_anchor_type="EDGE_TOP", a_anchor_index=0,
            b_item_id=str(partner.item_id), b_anchor_type="EDGE_TOP", b_anchor_index=0,
        )
    locked = Layer(name="Protected")
    ctx.scene.add_layer(locked)
    partner.layer_id = locked.id
    ctx.scene.update_layer_lock(locked.id, True)
    with_redo(ctx, items)
    refuses(ctx, "locked_layer", lambda: resize_object(
        ctx, item_id=str(a.item_id), width=360.0, height=None, radius=None))

    a.setSelected(True)
    handle = next(h for h in a.childItems() if isinstance(h, ResizeHandle)
                  and h.handle_position == HandlePosition.MIDDLE_RIGHT)
    before = plan_state(ctx)
    start = handle.scenePos()
    assert handle.begin_drag(start)
    handle.apply_drag(start + QPointF(60, 0))
    assert plan_state(ctx) == before
    handle.end_drag()
    assert plan_state(ctx) == before

    # EQUAL relates widths only. Changing A's height leaves B completely alone.
    resize_object(ctx, item_id=str(a.item_id), width=None, height=150.0, radius=None)
    assert a.rect().height() == 150 and b.rect().height() == 100


def test_a_locked_equal_partner_refuses_the_resize(ctx: OpContext) -> None:
    """The resize handle resizes an EQUAL partner along; a partner locked in place must
    not change, so resize_object refuses (a FIXED always reads as satisfied)."""
    from open_garden_planner.ui.operations import constraints as constraint_ops
    from open_garden_planner.ui.operations import geometry as geometry_ops

    items = build_case(ctx, "EQUAL")
    constraint_ops.lock_object_position(ctx, item_id=str(items["B"].item_id))
    with_redo(ctx, items)
    refusal = refuses(ctx, "fixed", lambda: geometry_ops.resize_object(
        ctx, item_id=str(items["A"].item_id), width=360.0, height=None, radius=None))
    assert str(items["B"].item_id) in str(refusal)


# --------------------------------------------------------------------------- TD-007

def _square(ctx: OpContext) -> Any:
    from open_garden_planner.ui.canvas.items import PolygonItem

    poly = PolygonItem([QPointF(0, 0), QPointF(300, 0), QPointF(300, 300), QPointF(0, 300)],
                       layer_id=ctx.scene.active_layer.id)
    poly.setPos(1000.0, 1000.0)
    ctx.scene.addItem(poly)
    return poly


@pytest.mark.parametrize("locked", [False, True])
def test_equal_polygon_handle_restores_or_records_both_items(ctx: OpContext, locked: bool) -> None:
    from open_garden_planner.models.layer import Layer
    from open_garden_planner.ui.canvas.items.resize_handle import HandlePosition, ResizeHandle
    from open_garden_planner.ui.operations.constraints import add_constraint, list_anchors
    from open_garden_planner.ui.operations.geometry import scale_polygon
    from tests.integration.constrained_cases import rect

    poly = _square(ctx)
    partner = rect(ctx, 2000, 1000, 300, 100)
    anchors = list_anchors(ctx, item_id=str(poly.item_id))["anchors"]
    edge = next(a for a in anchors if a["anchor_type"].startswith("EDGE")
                and a["anchor_index"] == 0)
    add_constraint(
        ctx, constraint_type="EQUAL",
        a_item_id=str(poly.item_id), a_anchor_type=edge["anchor_type"], a_anchor_index=0,
        b_item_id=str(partner.item_id), b_anchor_type="EDGE_TOP", b_anchor_index=0,
    )
    if locked:
        layer = Layer(name="Protected")
        ctx.scene.add_layer(layer)
        partner.layer_id = layer.id
        ctx.scene.update_layer_lock(layer.id, True)

    def scale() -> dict[str, Any]:
        return scale_polygon(ctx, item_id=str(poly.item_id), new_width_cm=360.0, anchor="middle_left")

    poly.setSelected(True)
    handle = next(h for h in poly.childItems() if isinstance(h, ResizeHandle)
                  and h.handle_position == HandlePosition.MIDDLE_RIGHT)
    before = plan_state(ctx)
    start = handle.scenePos()
    assert handle.begin_drag(start)
    handle.apply_drag(start + QPointF(60, 0))
    if locked:
        assert plan_state(ctx) == before
        assert not poly._dimension_display.isVisible()
    handle.end_drag()
    if locked:
        assert plan_state(ctx) == before
        refuses(ctx, "locked_layer", scale)
        # A rotation changes the mapped edge length only by roundoff. No
        # partner resize is required, so the layer lock must not reject it.
        from open_garden_planner.core.tools.constraint_tool import _apply_equal_propagation_live

        for angle in (17.0, 37.0, 53.0):
            poly.setRotation(angle)
            _apply_equal_propagation_live(poly, ctx.scene)
            assert partner.rect().width() == 300
        return
    assert partner.rect().width() == 360
    assert partner.rect().width() == pytest.approx(poly.polygon().boundingRect().width())
    after = plan_state(ctx)
    ctx.command_manager.undo()
    assert plan_state(ctx)[:2] == before[:2]
    ctx.command_manager.redo()
    assert plan_state(ctx) == after
    ctx.command_manager.undo()
    result = scale()
    assert {obj["item_id"] for obj in result["moved_objects"]} == {
        str(poly.item_id), str(partner.item_id),
    }
    assert plan_state(ctx) == after
    ctx.command_manager.undo()
    assert plan_state(ctx)[:2] == before[:2]
    ctx.command_manager.redo()
    assert plan_state(ctx) == after


def _holds_or_refused(ctx: OpContext, call: Any, *, expect: str) -> None:
    """``expect`` "ok": one step, every constraint holds, one undo restores the plan;
    one redo gives back the post-call plan; otherwise the refusal code, with the plan
    and both stacks untouched."""
    before, depth = plan_state(ctx), ctx.command_manager.undo_depth
    if expect != "ok":
        with pytest.raises(OperationRefused) as caught:
            call()
        assert caught.value.code == expect, caught.value
        assert plan_state(ctx) == before
        return
    call()
    assert ctx.command_manager.undo_depth == depth + 1
    assert all_satisfied(ctx)
    after = plan_state(ctx)
    ctx.command_manager.undo()
    assert plan_state(ctx)[:2] == before[:2]
    ctx.command_manager.redo()
    assert plan_state(ctx)[:2] == after[:2], "one redo gives back the plan after the call"
    assert all_satisfied(ctx)


def test_an_edge_length_survives_its_edge_turning_past_45_degrees(ctx: OpContext) -> None:
    """TD-007: a polygon edge's anchor KIND follows its direction (EDGE_TOP becomes a
    side edge when it turns past 45 degrees); the constraint is found by its index, so a
    set_vertex that turns the edge but keeps its length leaves the EDGE_LENGTH holding."""
    import math

    from open_garden_planner.ui.operations import constraints as constraint_ops
    from open_garden_planner.ui.operations import geometry as geometry_ops

    poly = _square(ctx)
    anchors = constraint_ops.list_anchors(ctx, item_id=str(poly.item_id))["anchors"]
    edge = next(a for a in anchors if a["anchor_type"].startswith("EDGE")
                and a["anchor_index"] == 0)
    constraint_ops.add_constraint(
        ctx, constraint_type="EDGE_LENGTH", a_item_id=str(poly.item_id),
        a_anchor_type=edge["anchor_type"], a_anchor_index=0, value=300.0)
    start = poly.mapToScene(poly.polygon().at(0))
    angle = math.radians(60.0)
    target = (start.x() + 300.0 * math.cos(angle), start.y() + 300.0 * math.sin(angle))
    _holds_or_refused(ctx, lambda: geometry_ops.set_vertex(
        ctx, item_id=str(poly.item_id), index=1, x=target[0], y=target[1]), expect="ok")


def test_a_vertex_added_before_an_anchored_corner_keeps_the_constraint(ctx: OpContext) -> None:
    """TD-007: inserting a vertex renumbers the corners after it; AddVertexCommand moves
    the constraint's anchor index along, so the COINCIDENT keeps its corner."""
    from open_garden_planner.ui.operations import constraints as constraint_ops
    from open_garden_planner.ui.operations import geometry as geometry_ops
    from tests.integration.constrained_cases import rect

    poly = _square(ctx)
    a = rect(ctx, 1500.0, 1300.0, 200.0, 100.0)
    constraint_ops.add_constraint(
        ctx, constraint_type="COINCIDENT", a_item_id=str(a.item_id), a_anchor_type="CORNER",
        a_anchor_index=0, b_item_id=str(poly.item_id), b_anchor_type="CORNER",
        b_anchor_index=2)
    assert all_satisfied(ctx)
    _holds_or_refused(ctx, lambda: geometry_ops.add_vertex(
        ctx, item_id=str(poly.item_id), index=1, x=1150.0, y=950.0), expect="ok")


def test_deleting_an_anchored_corner_drops_its_constraint(ctx: OpContext) -> None:
    """TD-007: deleting the very corner a COINCIDENT holds drops that constraint in the
    same step, as the GUI's Delete Vertex does (``apply_vertex_delete``); one undo
    restores the vertex and the constraint."""
    from open_garden_planner.ui.operations import constraints as constraint_ops
    from open_garden_planner.ui.operations import geometry as geometry_ops
    from tests.integration.constrained_cases import rect

    poly = _square(ctx)
    a = rect(ctx, 1500.0, 1300.0, 200.0, 100.0)
    constraint_ops.add_constraint(
        ctx, constraint_type="COINCIDENT", a_item_id=str(a.item_id), a_anchor_type="CORNER",
        a_anchor_index=0, b_item_id=str(poly.item_id), b_anchor_type="CORNER",
        b_anchor_index=2)
    before = plan_state(ctx)
    geometry_ops.delete_vertex(ctx, item_id=str(poly.item_id), index=2)
    assert ctx.scene.constraint_graph.constraints == {}
    ctx.command_manager.undo()
    assert plan_state(ctx)[:3] == before[:3]


@pytest.mark.parametrize("shape", ["circle", "rectangle"])
@pytest.mark.parametrize("locked", [False, True])
def test_the_agent_resize_sizes_an_equal_pair_as_the_handle_does(
    ctx: OpContext, shape: str, locked: bool,
) -> None:
    """Equivalence: the right-edge resize handle dragged 60 cm and resize_object to the
    same width end with the same sizes for A and its EQUAL partner, and one undo each.
    (The handle holds the opposite edge and the tool the centre, so positions differ by
    design; the sizes the constraint is about agree.)"""
    from open_garden_planner.models.layer import Layer
    from open_garden_planner.ui.canvas.items import CircleItem
    from open_garden_planner.ui.canvas.items.resize_handle import HandlePosition, ResizeHandle
    from open_garden_planner.ui.operations import geometry as geometry_ops
    from open_garden_planner.ui.operations.constraints import add_constraint

    if shape == "circle":
        a = CircleItem(1000, 1000, 100, layer_id=ctx.scene.active_layer.id)
        b = CircleItem(2000, 1000, 100, layer_id=ctx.scene.active_layer.id)
        ctx.scene.addItem(a)
        ctx.scene.addItem(b)
        add_constraint(
            ctx, constraint_type="EQUAL",
            a_item_id=str(a.item_id), a_anchor_type="EDGE_TOP", a_anchor_index=0,
            b_item_id=str(b.item_id), b_anchor_type="EDGE_TOP", b_anchor_index=0,
        )
    else:
        items = build_case(ctx, "EQUAL")
        a, b = items["A"], items["B"]
    if locked:
        layer = Layer(name="Protected")
        ctx.scene.add_layer(layer)
        b.layer_id = layer.id
        ctx.scene.update_layer_lock(layer.id, True)

    def resize() -> dict[str, Any]:
        return geometry_ops.resize_object(
            ctx, item_id=str(a.item_id), width=260 if shape == "rectangle" else None,
            height=None, radius=130 if shape == "circle" else None,
        )

    a.setSelected(True)
    handle = next(child for child in a.childItems() if isinstance(child, ResizeHandle)
                  and child.handle_position == HandlePosition.MIDDLE_RIGHT)
    start = handle.scenePos()
    before = plan_state(ctx)
    assert handle.begin_drag(start)
    handle.apply_drag(start + QPointF(60.0, 0.0))
    if locked:
        assert plan_state(ctx) == before
    handle.end_drag()
    if locked:
        assert plan_state(ctx) == before
        refuses(ctx, "locked_layer", resize)
        return

    for path in ("handle", "operation"):
        if path == "operation":
            result = resize()
            assert {obj["item_id"] for obj in result["moved_objects"]} == {
                str(a.item_id), str(b.item_id),
            }
        assert (a.rect().width(), b.rect().width()) == (260, 260)
        assert all_satisfied(ctx)
        after = plan_state(ctx)
        assert after[2] == before[2] + 1
        ctx.command_manager.undo()
        assert plan_state(ctx)[:3] == before[:3]
        ctx.command_manager.redo()
        assert plan_state(ctx) == after
        ctx.command_manager.undo()


def test_the_agent_rotation_ends_where_the_handle_ends(ctx: OpContext, qtbot: Any) -> None:
    """Equivalence: the rotation handle's drag and rotate_object to the angle the drag
    reached end with the partner in the same place (to the live solver's 1 cm)."""
    from open_garden_planner.ui.operations import geometry as geometry_ops
    from tests.integration.constrained_cases import rotate

    items = build_case(ctx, "COINCIDENT")
    start_angle = float(items["A"].rotation_angle)
    rotate(ctx, items["A"], qtbot)
    gui = poses(items)
    reached = float(items["A"].rotation_angle)
    assert abs(reached - start_angle) > 10.0
    ctx.command_manager.undo()
    geometry_ops.rotate_object(ctx, item_id=str(items["A"].item_id), angle=reached,
                               relative=False)
    agent = poses(items)
    for name in gui:
        assert all(abs(g - x) <= 1.0 for g, x in zip(gui[name], agent[name], strict=True)), (
            name, gui[name], agent[name])


# --------------------------------------------------------------------------- review round 1

def _spike(ctx: OpContext) -> Any:
    """A pentagon whose vertex 1 is a spike below the square: deleting it shrinks the
    box, so the centre moves."""
    from open_garden_planner.ui.canvas.items import PolygonItem

    poly = PolygonItem([QPointF(0, 0), QPointF(150, -100), QPointF(300, 0),
                        QPointF(300, 300), QPointF(0, 300)],
                       layer_id=ctx.scene.active_layer.id)
    poly.setPos(1000.0, 1000.0)
    ctx.scene.addItem(poly)
    return poly


def _held_to(ctx: OpContext, poly: Any, kind: str = "DISTANCE") -> Any:
    """A rectangle whose centre is held to the polygon's centre by ``kind``, as drawn."""
    from open_garden_planner.ui.operations import constraints as constraint_ops
    from tests.integration.constrained_cases import rect

    other = rect(ctx, 1700.0, 1100.0, 200.0, 100.0)
    params: dict[str, Any] = {"constraint_type": kind, "a_item_id": str(poly.item_id),
                              "b_item_id": str(other.item_id)}
    if kind == "DISTANCE":
        anchors = {a["anchor_type"]: a for a in constraint_ops.list_anchors(
            ctx, item_id=str(poly.item_id))["anchors"]}
        assert "CENTER" in anchors
        params["value"] = 650.0
    constraint_ops.add_constraint(ctx, **params)
    return other


def test_a_refused_vertex_delete_keeps_the_constraint_order(ctx: OpContext) -> None:
    """Review P1-1: deleting vertex 1 drops the EDGE_LENGTH of edge 0 and moves the centre
    off its DISTANCE, so the call is refused. The trial's undo re-adds the dropped
    constraint; it must come back at its place, or the saved constraint list changes
    although "nothing changed"."""
    from open_garden_planner.ui.operations import constraints as constraint_ops
    from open_garden_planner.ui.operations import geometry as geometry_ops

    poly = _spike(ctx)
    anchors = constraint_ops.list_anchors(ctx, item_id=str(poly.item_id))["anchors"]
    edge = next(a for a in anchors if a["anchor_type"].startswith("EDGE")
                and a["anchor_index"] == 0)
    length = (150.0 ** 2 + 100.0 ** 2) ** 0.5
    constraint_ops.add_constraint(
        ctx, constraint_type="EDGE_LENGTH", a_item_id=str(poly.item_id),
        a_anchor_type=edge["anchor_type"], a_anchor_index=0, value=length)
    _held_to(ctx, poly)
    assert all_satisfied(ctx)
    with_redo(ctx, {"C": poly})
    refuses(ctx, "constraint_broken", lambda: geometry_ops.delete_vertex(
        ctx, item_id=str(poly.item_id), index=1))


def test_the_gui_vertex_delete_undo_keeps_the_constraint_order(ctx: OpContext) -> None:
    """The GUI's Delete Vertex now runs ``delete_vertex`` (#1257): a deletion that drops
    its own edge constraint succeeds in one step, and undo gives back the saved
    constraint list exactly."""
    from open_garden_planner.ui.operations import constraints as constraint_ops

    poly = _spike(ctx)
    anchors = constraint_ops.list_anchors(ctx, item_id=str(poly.item_id))["anchors"]
    edge = next(a for a in anchors if a["anchor_type"].startswith("EDGE")
                and a["anchor_index"] == 0)
    constraint_ops.add_constraint(
        ctx, constraint_type="EDGE_LENGTH", a_item_id=str(poly.item_id),
        a_anchor_type=edge["anchor_type"], a_anchor_index=0, value=180.0)
    before = ctx.scene.constraint_graph.to_list()
    depth = ctx.command_manager.undo_depth
    poly._delete_vertex(1)
    assert ctx.command_manager.undo_depth == depth + 1
    assert len(ctx.scene.constraint_graph.to_list()) == len(before) - 1
    ctx.command_manager.undo()
    assert ctx.scene.constraint_graph.to_list() == before
    ctx.command_manager.redo()
    assert len(ctx.scene.constraint_graph.to_list()) == len(before) - 1


def test_the_gui_vertex_delete_refuses_a_constraint_breaking_drop_like_the_tool(
    ctx: OpContext,
) -> None:
    """#1257: the GUI handle and ``delete_vertex`` share one body, so a deletion that
    would break the surviving DISTANCE is refused on both paths, changing nothing."""
    from open_garden_planner.ui.operations import constraints as constraint_ops

    poly = _spike(ctx)
    anchors = constraint_ops.list_anchors(ctx, item_id=str(poly.item_id))["anchors"]
    edge = next(a for a in anchors if a["anchor_type"].startswith("EDGE")
                and a["anchor_index"] == 0)
    constraint_ops.add_constraint(
        ctx, constraint_type="EDGE_LENGTH", a_item_id=str(poly.item_id),
        a_anchor_type=edge["anchor_type"], a_anchor_index=0, value=180.0)
    _held_to(ctx, poly)
    before = plan_state(ctx)
    poly._delete_vertex(1)
    assert plan_state(ctx) == before


@pytest.mark.parametrize("tool", ["move_objects", "move_object"])
def test_a_constraint_slightly_off_does_not_block_a_move(ctx: OpContext, tool: str) -> None:
    """Review P1-2: a DISTANCE 0.2 cm off (as a live drag leaves it; the panel shows it
    held) between two objects moved together, and a self EDGE_LENGTH 0.3 cm off, are not
    made worse by the move, so it goes through. The old global convergence gate refused
    it because it counted those residuals."""
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType
    from tests.integration.constrained_cases import rect

    a = rect(ctx, 1000.0, 1000.0, 200.0, 100.0)
    b = rect(ctx, 1500.0, 1000.0, 200.0, 100.0)
    graph = ctx.scene.constraint_graph
    graph.add_constraint(AnchorRef(a.item_id, AnchorType.CENTER),
                         AnchorRef(b.item_id, AnchorType.CENTER), 500.2)
    from open_garden_planner.ui.operations import constraints as constraint_ops

    added = constraint_ops.add_constraint(
        ctx, constraint_type="EDGE_LENGTH", a_item_id=str(a.item_id),
        a_anchor_type="EDGE_TOP", value=200.0)
    graph.constraints[__import__("uuid").UUID(added["constraint_id"])].target_distance = 200.3
    assert all_satisfied(ctx)
    depth = ctx.command_manager.undo_depth
    if tool == "move_objects":
        selection_ops.move_objects(ctx, item_ids=[str(a.item_id), str(b.item_id)],
                                   dx=30.0, dy=10.0)
    else:
        b_before = QPointF(b.pos())
        object_ops.move_object(ctx, item_id=str(a.item_id), dx=30.0, dy=10.0)
        assert b.pos() != b_before, "the partner followed"
    assert ctx.command_manager.undo_depth == depth + 1
    assert all_satisfied(ctx)


@pytest.mark.parametrize("kind", ["SYMMETRY_VERTICAL", "DISTANCE"])
def test_a_vertex_insert_that_shifts_a_held_relation_is_refused(
    ctx: OpContext, kind: str
) -> None:
    """Review P1-3: the vertex writes are judged at the committed precision for every
    type: an insertion that moves the shape's centre breaks a SYMMETRY by 0.8 cm (which the
    panel's 1 cm test would still paint as held) and shifts a DISTANCE by less than the panel's 1 cm (which it
    would still paint as held). Both are refused with nothing changed."""
    from open_garden_planner.ui.operations import geometry as geometry_ops

    poly = square_poly(ctx)
    _held_to(ctx, poly, kind)
    start = poly.mapToScene(poly.polygon().at(1))
    with_redo(ctx, {"C": poly})
    # A vertex 1.6 cm outside the right edge: the box grows by 1.6 cm, the centre by 0.8.
    refuses(ctx, "constraint_broken", lambda: geometry_ops.add_vertex(
        ctx, item_id=str(poly.item_id), index=2, x=start.x() + 1.6, y=start.y() + 150.0))


def square_poly(ctx: OpContext) -> Any:
    from open_garden_planner.ui.canvas.items import PolygonItem

    poly = PolygonItem([QPointF(0, 0), QPointF(300, 0), QPointF(300, 300), QPointF(0, 300)],
                       layer_id=ctx.scene.active_layer.id)
    poly.setPos(1000.0, 1000.0)
    ctx.scene.addItem(poly)
    return poly


def test_an_error_in_the_solve_leaves_the_plan_as_it_was(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review P2: the trial is exception-safe: an error after the edit was applied puts
    the plan back (and propagates) instead of leaving half an edit behind."""
    items = build_case(ctx, "DISTANCE")
    before = plan_state(ctx)

    def broken(*_a: Any, **_k: Any) -> Any:
        raise ZeroDivisionError("solver exploded")

    monkeypatch.setattr(ctx.view, "constraint_solve", broken)
    with pytest.raises(ZeroDivisionError):
        object_ops.move_object(ctx, item_id=str(items["A"].item_id), dx=30.0, dy=0.0)
    assert plan_state(ctx) == before


@pytest.mark.parametrize("gui", [False, True])
def test_vertex_release_does_not_correct_a_locked_follower(ctx: OpContext, gui: bool) -> None:
    from open_garden_planner.models.layer import Layer
    from open_garden_planner.ui.canvas.items.vertex_handles import commit_vertex_drag
    from open_garden_planner.ui.operations.constraints import add_constraint
    from open_garden_planner.ui.operations.geometry import set_vertex
    from tests.integration.constrained_cases import rect

    source, follower = square_poly(ctx), square_poly(ctx)
    follower.setPos(1300, 1000)
    anchor = rect(ctx, 1100, 1300, 200, 100)
    for index, other in ((0, source), (3, anchor)):
        add_constraint(ctx, constraint_type="COINCIDENT", a_item_id=str(follower.item_id),
                       a_anchor_type="CORNER", a_anchor_index=index, b_item_id=str(other.item_id),
                       b_anchor_type="CORNER", b_anchor_index=1)
    # A sub-centimetre residual left by a prior drag is inside the live tolerance.
    follower._move_vertex_to(0, follower._get_vertex_position(0) + QPointF(0.4, 0))
    layer = Layer(name="Protected")
    ctx.scene.add_layer(layer)
    follower.layer_id = layer.id
    ctx.scene.update_layer_lock(layer.id, True)
    before = plan_state(ctx)
    old = QPointF(source._get_vertex_position(2))
    new = old + QPointF(20, 0)
    if gui:
        source._move_vertex_to(2, new)
        commit_vertex_drag(source, 2, old, new)
    else:
        point = source.mapToScene(new)
        refuses(ctx, "locked_layer", lambda: set_vertex(
            ctx, item_id=str(source.item_id), index=2, x=point.x(), y=point.y(),
        ))
    assert plan_state(ctx) == before


def test_a_release_correction_error_leaves_no_vertex_corrected(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review P2: an error after the release corrections were applied restores every
    vertex (the shared helper the GUI drag uses too) and the set_vertex trial restores
    the edit."""
    from open_garden_planner.ui.operations import geometry as geometry_ops

    poly = square_poly(ctx)
    _held_to(ctx, poly, "HORIZONTAL")
    before = plan_state(ctx)

    def broken(*_a: Any, **_k: Any) -> None:
        raise ZeroDivisionError("re-alignment exploded")

    monkeypatch.setattr(ctx.view._drag_constraints, "_reenforce_parallel_after_vertex_move",
                        broken)
    monkeypatch.setattr(ctx.view, "_reenforce_parallel_after_vertex_move", broken)
    vertex = poly.mapToScene(poly.polygon().at(2))
    with pytest.raises(ZeroDivisionError):
        geometry_ops.set_vertex(ctx, item_id=str(poly.item_id), index=2,
                                x=vertex.x() + 20.0, y=vertex.y())
    assert plan_state(ctx) == before


def test_a_trial_that_does_not_restore_fails_loudly(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review smell: the trial's restore checks itself; an undo that leaves a turn behind
    raises, AFTER the snapshot was written back: the plan left behind is the plan
    before the call, and nothing is on the undo stack (review round 2)."""
    from open_garden_planner.core.commands import RotateItemCommand
    from open_garden_planner.ui.operations import geometry as geometry_ops

    items = build_case(ctx, "COINCIDENT")
    with_redo(ctx, items)
    before = plan_state(ctx)
    monkeypatch.setattr(RotateItemCommand, "undo", lambda _self: None)
    with pytest.raises(RuntimeError, match="did not restore the plan exactly"):
        geometry_ops.rotate_object(ctx, item_id=str(items["A"].item_id), angle=30.0,
                                   relative=True)
    assert plan_state(ctx) == before


def test_an_error_in_the_trial_is_not_masked_by_the_restore_check(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review round 2: an error already on its way out of the trial propagates as
    itself, even when the undo also left drift (the drift is a note on it), and the
    plan is written back."""
    from open_garden_planner.core.commands import RotateItemCommand
    from open_garden_planner.ui.operations import geometry as geometry_ops

    items = build_case(ctx, "COINCIDENT")
    before = plan_state(ctx)
    monkeypatch.setattr(RotateItemCommand, "undo", lambda _self: None)

    def broken(*_a: Any, **_k: Any) -> Any:
        raise ZeroDivisionError("solver exploded")

    monkeypatch.setattr(ctx.view, "constraint_solve", broken)
    with pytest.raises(ZeroDivisionError) as caught:
        geometry_ops.rotate_object(ctx, item_id=str(items["A"].item_id), angle=30.0,
                                   relative=True)
    assert any("did not restore the plan exactly" in note
               for note in getattr(caught.value, "__notes__", []))
    assert plan_state(ctx) == before


def _house_with_hand_moved_ridge(ctx: OpContext) -> tuple[Any, Any, Any]:
    """A HOUSE whose linked ridge endpoint the owner dragged by hand, held 500 cm from
    a shed by a DISTANCE between their centres."""
    from open_garden_planner.ui.canvas.roof_ridge_link import linked_ridge
    from open_garden_planner.ui.operations import constraints as constraint_ops
    from tests.integration.constrained_cases import rect

    created = object_ops.create_object(
        ctx, object_type="HOUSE", x=1200.0, y=1200.0, width=600.0, height=400.0,
        radius=None, name=None, species=None)
    house = ctx.scene.find_item_by_id(__import__("uuid").UUID(created["item_id"]))
    ridge = linked_ridge(house)
    assert ridge is not None
    shed = rect(ctx, 1950.0, 1150.0, 200.0, 100.0)
    constraint_ops.add_constraint(
        ctx, constraint_type="DISTANCE", a_item_id=str(house.item_id),
        b_item_id=str(shed.item_id), value=800.0)
    assert all_satisfied(ctx)
    # The hand drag comes last: any edit of the house re-derives the ridge.
    end = ridge.mapToScene(ridge.points[1])
    ridge._move_vertex_to(1, ridge.mapFromScene(QPointF(end.x(), end.y() + 80.0)))
    assert ridge.mapToScene(ridge.points[1]) != end, "the ridge was dragged by hand"
    return house, ridge, shed


def test_a_constrained_house_with_a_hand_moved_ridge_turns_as_in_the_gui(
    ctx: OpContext,
) -> None:
    """Review round 2, P1: the trial's undo re-derives the ridge (the hand-dragged end
    is not sticky), which the first self-check took for drift and raised on, leaving the
    ridge changed with no undo entry. The ridge is now written back with the poses; the
    agent's turn succeeds and ends with the ridge, house and shed the GUI's rotation
    command gives."""
    from open_garden_planner.core.commands import RotateItemCommand
    from open_garden_planner.ui.canvas.geometry_apply import apply_rotation
    from open_garden_planner.ui.operations import geometry as geometry_ops

    house, ridge, _shed = _house_with_hand_moved_ridge(ctx)
    hand_moved = [QPointF(p) for p in ridge.points]
    before = plan_state(ctx)
    result = geometry_ops.rotate_object(ctx, item_id=str(house.item_id), angle=10.0,
                                        relative=True)
    assert result["rotation_deg"] == pytest.approx(10.0)
    assert all_satisfied(ctx)
    agent = plan_state(ctx)[0]
    agent_ridge = [QPointF(p) for p in ridge.points]
    ctx.command_manager.undo()
    # The GUI's own rotation of the house alone: the ridge is re-derived the same way.
    gui_turn = RotateItemCommand(house, float(house.rotation_angle), 10.0, apply_rotation)
    gui_turn.execute()
    assert [QPointF(p) for p in ridge.points] == agent_ridge
    gui_turn.undo()
    assert plan_state(ctx)[1:3] == before[1:3]
    assert hand_moved != agent_ridge, "a turn re-derives the hand-moved ridge, as in the GUI"
    assert agent, "the agent's plan was recorded"


# --------------------------------------------------------------------------- review round 3

def _residuals(ctx: OpContext) -> list[float]:
    from open_garden_planner.ui.constraint_presentation import constraint_residual

    graph = ctx.scene.constraint_graph
    return [constraint_residual(ctx.scene, c) or 0.0 for c in graph.constraints.values()]


def test_a_partner_correction_under_a_hundredth_is_applied(ctx: OpContext) -> None:
    """Review round 3: the GUI's solve drops a move no longer than 0.01 cm on each axis;
    the agent's solve drops nothing, so a DISTANCE partner follows even a 0.008 cm move
    (listed, one step) and the relation is held to the solve's own 0.05 cm."""
    from open_garden_planner.core.constraints import APPLY_TOLERANCE_CM

    items = build_case(ctx, "DISTANCE")
    b_before = QPointF(items["B"].pos())
    result = object_ops.move_object(ctx, item_id=str(items["A"].item_id), dx=0.008, dy=0.0)
    assert items["B"].pos().x() - b_before.x() == pytest.approx(0.008, abs=1e-6)
    assert str(items["B"].item_id) in moved_ids(result)
    assert max(_residuals(ctx)) <= APPLY_TOLERANCE_CM


def test_an_angle_whose_far_correction_is_under_a_hundredth_is_accepted(
    ctx: OpContext,
) -> None:
    """Review round 3: a 0.005 cm move of A across the arm AB of a 90 degree ANGLE turns
    that arm by about 0.0006 degrees, which the solve corrects with moves under 0.01 cm.
    The GUI drops them; the agent applies them, so the angle is held to the solve's stop
    and the move is accepted (round 2's margin refused or passed it by chance)."""
    from open_garden_planner.core.constraints import APPLY_TOLERANCE_CM

    items = build_case(ctx, "ANGLE")
    depth = ctx.command_manager.undo_depth
    object_ops.move_object(ctx, item_id=str(items["A"].item_id), dx=0.0, dy=0.005)
    assert ctx.command_manager.undo_depth == depth + 1
    assert max(_residuals(ctx)) <= APPLY_TOLERANCE_CM


def test_a_move_that_collapses_an_angle_arm_is_refused(ctx: OpContext) -> None:
    """#1127 meets #825: a move that lands A on the ANGLE's vertex B (locked in place)
    collapses the arm BA, an angle with no defined value. The solver's residual counts a
    collapsed arm as never feasible (1e6), so the held ANGLE is broken after the trial
    and the move is refused with nothing changed, the redo stack included."""
    from open_garden_planner.ui.operations import constraints as constraint_ops
    from open_garden_planner.ui.operations.resolve import item_center

    items = build_case(ctx, "ANGLE")
    constraint_ops.lock_object_position(ctx, item_id=str(items["B"].item_id))
    with_redo(ctx, items)
    ax, ay = item_center(ctx, items["A"])
    bx, by = item_center(ctx, items["B"])
    refuses(ctx, "constraints_unsatisfiable", lambda: object_ops.move_object(
        ctx, item_id=str(items["A"].item_id), dx=bx - ax, dy=by - ay))


def test_a_constraint_on_a_rebuilt_ridge_refuses_the_edit(ctx: OpContext) -> None:
    """A ridge linked to the building an edit changes is rebuilt with it, so a constraint
    on the ridge itself is judged like the component's: turning the house would break
    the ridge's HORIZONTAL, so the call is refused (``constraint_broken``, naming that
    constraint and remove_constraints) with the plan and both stacks as they were, the
    hand-dragged ridge end included. A RuntimeError is kept for a restore that fails."""
    from open_garden_planner.ui.operations import constraints as constraint_ops
    from open_garden_planner.ui.operations import geometry as geometry_ops
    from tests.integration.constrained_cases import rect

    house, ridge, _shed = _house_with_hand_moved_ridge(ctx)
    marker = rect(ctx, 600.0, 400.0, 100.0, 100.0)
    end = ridge.mapToScene(ridge.points[0])
    marker.setPos(marker.pos() + QPointF(0.0, end.y() - marker.mapToScene(
        marker.rect().center()).y()))
    added = constraint_ops.add_constraint(
        ctx, constraint_type="HORIZONTAL", a_item_id=str(ridge.item_id),
        a_anchor_type="ENDPOINT", a_anchor_index=0, b_item_id=str(marker.item_id))
    with_redo(ctx, {"C": marker})
    refusal = refuses(ctx, "constraint_broken", lambda: geometry_ops.rotate_object(
        ctx, item_id=str(house.item_id), angle=10.0, relative=True))
    assert added["constraint_id"] in str(refusal) and "remove_constraints" in str(refusal)


def test_a_failing_follow_undo_still_undoes_the_edit(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review round 3: each undo of the trial runs on its own, so a follow-up whose undo
    raises does not skip the edit's undo; the plan is written back and the failure is
    reported loudly, chained to the undo's error."""
    from open_garden_planner.core.commands import ConstraintFollowCommand

    items = build_case(ctx, "DISTANCE")
    before = plan_state(ctx)

    def broken(_self: Any) -> None:
        raise ZeroDivisionError("follow undo exploded")

    monkeypatch.setattr(ConstraintFollowCommand, "undo", broken)
    with pytest.raises(RuntimeError, match="an undo failed") as caught:
        object_ops.move_object(ctx, item_id=str(items["A"].item_id), dx=30.0, dy=0.0)
    assert isinstance(caught.value.__cause__, ZeroDivisionError)
    assert plan_state(ctx) == before


def test_a_failing_restore_does_not_mask_the_error_in_flight(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review round 3: when the restore itself fails while another error is leaving the
    trial, the original error propagates, with the restore's failure as a note."""
    from open_garden_planner.ui.operations import constrained

    items = build_case(ctx, "DISTANCE")

    def solver_error(*_a: Any, **_k: Any) -> Any:
        raise ZeroDivisionError("solver exploded")

    def restore_error(*_a: Any, **_k: Any) -> str:
        raise KeyError("restore exploded")

    monkeypatch.setattr(ctx.view, "constraint_solve", solver_error)
    monkeypatch.setattr(constrained, "restore_trial", restore_error)
    with pytest.raises(ZeroDivisionError) as caught:
        object_ops.move_object(ctx, item_id=str(items["A"].item_id), dx=30.0, dy=0.0)
    assert any("could not be restored" in note for note in caught.value.__notes__)


def test_a_failing_restore_carries_the_undo_errors(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the restore itself fails with no other error leaving the trial, the
    restore's error propagates and carries every undo failure as a note."""
    from open_garden_planner.core.commands import ConstraintFollowCommand
    from open_garden_planner.ui.operations import constrained

    items = build_case(ctx, "DISTANCE")

    def undo_error(_self: Any) -> None:
        raise ZeroDivisionError("follow undo exploded")

    def restore_error(*_a: Any, **_k: Any) -> str:
        raise KeyError("restore exploded")

    monkeypatch.setattr(ConstraintFollowCommand, "undo", undo_error)
    monkeypatch.setattr(constrained, "restore_trial", restore_error)
    with pytest.raises(KeyError) as caught:
        object_ops.move_object(ctx, item_id=str(items["A"].item_id), dx=30.0, dy=0.0)
    assert any("follow undo exploded" in note for note in caught.value.__notes__)


# --------------------------------------------------------------------------- set_species

def _fresh_plants(ctx: OpContext, kind: str) -> tuple[Any, Any]:
    """Two plants that never had a species, A held to B by ``kind`` through centres."""
    from open_garden_planner.core.commands import CreateItemCommand
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import CircleItem
    from open_garden_planner.ui.operations import constraints as constraint_ops

    first = CircleItem(1000.0, 1000.0, 20.0, object_type=ObjectType.PERENNIAL,
                       layer_id=ctx.scene.active_layer.id)
    second = CircleItem(1400.0 if kind == "HORIZONTAL" else 1000.0,
                        1000.0 if kind == "HORIZONTAL" else 1400.0, 20.0,
                        object_type=ObjectType.PERENNIAL, layer_id=ctx.scene.active_layer.id)
    for plant in (first, second):
        ctx.command_manager.execute(CreateItemCommand(ctx.scene, plant, "plant"))
    constraint_ops.add_constraint(ctx, constraint_type=kind, a_item_id=str(first.item_id),
                                  b_item_id=str(second.item_id))
    assert first.metadata.get("plant_species") is None
    return first, second


@pytest.mark.parametrize("database_size", [True, False])
@pytest.mark.parametrize("kind", ["HORIZONTAL", "VERTICAL"])
def test_set_species_on_a_fresh_h_or_v_constrained_plant(
    ctx: OpContext, kind: str, database_size: bool
) -> None:
    """Dogfood of #825 at 5c6976c4: a species on a fresh plant held HORIZONTAL or
    VERTICAL to another failed with "the trial of set_species did not restore the plan
    exactly". It is a resize the constraint allows: one undo step, the constraint holds,
    one undo restores the plan exactly."""
    from open_garden_planner.ui.operations import garden as garden_ops

    first, _second = _fresh_plants(ctx, kind)
    before, depth = plan_state(ctx), ctx.command_manager.undo_depth
    garden_ops.set_species(ctx, item_id=str(first.item_id), species="Solanum lycopersicum",
                           apply_database_size=database_size)
    assert first.metadata.get("plant_species") is not None
    assert ctx.command_manager.undo_depth == depth + 1
    assert all_satisfied(ctx)
    after = plan_state(ctx)
    ctx.command_manager.undo()
    assert plan_state(ctx)[:2] == before[:2]
    ctx.command_manager.redo()
    assert plan_state(ctx)[:2] == after[:2], "one redo gives back the plan after the call"
    assert all_satisfied(ctx)


@pytest.mark.parametrize("kind", ["HORIZONTAL", "VERTICAL"])
def test_set_species_moves_a_partner_held_to_the_plants_edge(ctx: OpContext, kind: str) -> None:
    """A species that grows a fresh plant moves its top (or right) edge; a partner held
    HORIZONTAL (or VERTICAL) to that edge follows in the same step, and one undo puts
    the plant and the partner back exactly."""
    from open_garden_planner.core.commands import CreateItemCommand
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.items import CircleItem
    from open_garden_planner.ui.operations import constraints as constraint_ops
    from open_garden_planner.ui.operations import garden as garden_ops
    from tests.integration.constrained_cases import rect

    plant = CircleItem(1000.0, 1000.0, 20.0, object_type=ObjectType.PERENNIAL,
                       layer_id=ctx.scene.active_layer.id)
    ctx.command_manager.execute(CreateItemCommand(ctx.scene, plant, "plant"))
    partner = rect(ctx, 1600.0, 1300.0, 200.0, 100.0)
    edge = "EDGE_TOP" if kind == "HORIZONTAL" else "EDGE_RIGHT"
    constraint_ops.add_constraint(
        ctx, constraint_type=kind, a_item_id=str(partner.item_id),
        b_item_id=str(plant.item_id), b_anchor_type=edge)
    assert all_satisfied(ctx)
    before, depth = plan_state(ctx), ctx.command_manager.undo_depth
    partner_before = QPointF(partner.pos())
    result = garden_ops.set_species(ctx, item_id=str(plant.item_id),
                                    species="Solanum lycopersicum", apply_database_size=True)
    assert plant.radius == pytest.approx(45.0)
    assert partner.pos() != partner_before, "the partner followed the plant's edge"
    assert str(partner.item_id) in moved_ids(result)
    assert ctx.command_manager.undo_depth == depth + 1
    assert all_satisfied(ctx)
    after = plan_state(ctx)
    ctx.command_manager.undo()
    assert plan_state(ctx)[:2] == before[:2]
    ctx.command_manager.redo()
    assert plan_state(ctx)[:2] == after[:2], "one redo gives back the plant and partner"
    assert all_satisfied(ctx)


def test_the_gui_species_undo_is_exact(ctx: OpContext, qtbot: Any) -> None:
    """The Plant Details panel's species assignment, undone once, gives back the plant's
    exact stored pose (rect and position), not only the same picture (GUI fix of #825:
    the undo left a fresh plant's footprint in the centred form)."""
    from open_garden_planner.core.commands import CreateItemCommand
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.services.bundled_species_db import (
        lookup_species,
        merge_calendar_data,
    )
    from open_garden_planner.ui.canvas.items import CircleItem
    from tests.species_helpers import assign_species

    plant = CircleItem(1000.0, 1000.0, 20.0, object_type=ObjectType.PERENNIAL,
                       layer_id=ctx.scene.active_layer.id)
    ctx.command_manager.execute(CreateItemCommand(ctx.scene, plant, "plant"))
    before = plan_state(ctx)
    record = lookup_species("Solanum lycopersicum")
    assert record is not None
    assign_species(plant, merge_calendar_data(dict(record)))
    assert plant.radius == pytest.approx(45.0)
    after = plan_state(ctx)
    ctx.command_manager.undo()
    assert plan_state(ctx)[:2] == before[:2]
    ctx.command_manager.redo()
    assert plan_state(ctx)[:2] == after[:2], "one redo gives back the plan after the call"
