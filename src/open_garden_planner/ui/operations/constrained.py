"""Agent edits of constrained objects and group members, under the GUI's rules (#825).

Until #825 every geometry tool refused an object that takes part in a constraint, and
every tool refused a member of a group. The GUI refuses neither outright, so an agent now
may do what a user may do, under the same rules (ADR-036 addendum of #825; the GUI's
behaviour is pinned in ``tests/integration/test_constrained_gui_matrix.py``):

* the change is made, the edited objects are held still, the affected component of the
  constraint graph is solved with the committed solve (``CanvasView.constraint_solve``,
  ``APPLY_TOLERANCE_CM``), and the change plus every move the solver made are ONE undo
  step (:func:`plan_constrained`);
* the request is refused, with nothing changed, when the GUI refuses it (a FIXED object,
  a blocking constraint on a resize or a rotation), when the solver does not converge, or
  when a constraint that held before the call would not hold after it;
* a constraint that reaches into a group is refused (the GUI's solver treats a member's
  group-local position as a scene position, a defect the matrix pins).

The refusals are checked on a trial: the change and the solver's moves are applied
directly, checked with the Constraints panel's own test (``constraint_satisfied``), and
reverted to the exact positions they started from. Only then does the one command run
through the stack, so a refusal leaves the plan, the undo stack and the redo stack as
they were.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from uuid import UUID

from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.ui.operations.resolve import item_center, item_uuid

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from open_garden_planner.core.commands import Command
    from open_garden_planner.core.constraints import Constraint
    from open_garden_planner.ui.operations.context import OpContext


def component_ids(ctx: OpContext, items: Iterable[Any]) -> set[UUID]:
    """The ids of every object in the constraint components ``items`` (and anything a
    group among them holds) belong to. Empty when none of them is constrained."""
    from open_garden_planner.ui.canvas.items.group_item import selection_tree

    graph = ctx.scene.constraint_graph
    ids: set[UUID] = set()
    for item in selection_tree(list(items)):
        uid = item_uuid(item)
        if uid is not None and uid not in ids and graph.get_item_constraints(uid):
            ids |= graph.get_connected_component(uid)
    return ids


def component_constraints(ctx: OpContext, scope: set[UUID]) -> list[Constraint]:
    """Every constraint with an anchor on an object of ``scope``."""
    out = []
    for constraint in ctx.scene.constraint_graph.constraints.values():
        anchors = [constraint.anchor_a, constraint.anchor_b, constraint.anchor_c]
        if any(anchor is not None and anchor.item_id in scope for anchor in anchors):
            out.append(constraint)
    return out


def _scope_items(ctx: OpContext, scope: set[UUID]) -> list[Any]:
    return [item for item in ctx.scene.items() if item_uuid(item) in scope]


def fixed_constraint(ctx: OpContext, item: Any) -> Constraint | None:
    """The FIXED constraint that locks ``item`` in place, or ``None``."""
    from open_garden_planner.core.constraints import ConstraintType

    uid = item_uuid(item)
    for constraint in ctx.scene.constraint_graph.constraints.values():
        if (
            constraint.constraint_type == ConstraintType.FIXED
            and constraint.anchor_a.item_id == uid
        ):
            return constraint
    return None


def require_not_fixed(ctx: OpContext, items: Iterable[Any], tool: str) -> None:
    """Refuse (``fixed``) when any of ``items`` is locked in place: the GUI cannot move,
    turn or reshape a locked object either (the arrow keys skip it, the Properties panel
    and the rotation and vertex handles refuse it)."""
    for item in items:
        constraint = fixed_constraint(ctx, item)
        if constraint is not None:
            subject = str(item_uuid(item))
            raise OperationRefused(
                "fixed",
                f"{subject} is locked in place (FIXED constraint {constraint.constraint_id}), "
                f"so {tool} cannot change it, as the app cannot. "
                f"unlock_object_position(item_id={subject!r}) frees it (one undo step).",
            )


def require_outside_groups(ctx: OpContext, scope: set[UUID], tool: str) -> None:
    """Refuse (``constrained_group_member``) a constraint that reaches into a group.

    The solver places objects by ``pos()``, which for a group member is in the group's
    frame, not the scene's; the GUI's nudge moves such a partner to the wrong place
    (pinned in the GUI matrix). An agent is refused instead of copying the defect.
    """
    from open_garden_planner.ui.canvas.items.group_item import GroupItem

    for item in _scope_items(ctx, scope):
        if isinstance(item.parentItem(), GroupItem):
            raise OperationRefused(
                "constrained_group_member",
                f"{item_uuid(item)} is a member of a group and takes part in a geometric "
                f"constraint that {tool} would have to solve; a constraint that reaches "
                "into a group cannot be solved by an agent's edit. list_constraints shows "
                "it; remove_constraints(constraint_ids=[...]) removes it, one undo step.",
            )


def blocking_constraint_sentence(constraint: Constraint) -> str:
    """``TYPE/id`` of a constraint, as the refusal sentences name it."""
    return f"{constraint.constraint_type.name}/{constraint.constraint_id}"


def centres(ctx: OpContext, items: Iterable[Any]) -> dict[Any, tuple[float, float]]:
    """Each item's centre as the read tools report it, keyed by the item."""
    return {item: item_center(ctx, item) for item in items}


def moved_objects(
    ctx: OpContext, before: dict[Any, tuple[float, float]]
) -> list[dict[str, Any]]:
    """Every object of ``before`` with its old and new centre (scene cm), in order."""
    out: list[dict[str, Any]] = []
    for item, (old_x, old_y) in before.items():
        uid = item_uuid(item)
        if uid is None:
            continue
        new_x, new_y = item_center(ctx, item)
        out.append({
            "item_id": str(uid),
            "old_x": old_x, "old_y": old_y, "new_x": new_x, "new_y": new_y,
        })
    return out


def unique(items: Iterable[Any]) -> list[Any]:
    """``items`` once each, in order."""
    out: list[Any] = []
    for item in items:
        if not any(item is seen for seen in out):
            out.append(item)
    return out


def require_solvable(ctx: OpContext, constraints: list[Constraint], tool: str) -> None:
    """Refuse (``constraint_unverifiable``) a component with a constraint on an object
    the solver does not place: the solve and the GUI's nudge leave such an object where it
    is (the solve only moves garden objects and helper lines), and the Constraints panel's
    test cannot always read its anchors, so the relation could break unseen."""
    from open_garden_planner.ui.canvas.items import GardenItemMixin
    from open_garden_planner.ui.canvas.items.construction_item import (
        ConstructionCircleItem,
        ConstructionLineItem,
    )

    kinds = (GardenItemMixin, ConstructionLineItem, ConstructionCircleItem)
    solvable = {
        uid for item in ctx.scene.items()
        if isinstance(item, kinds) and (uid := item_uuid(item)) is not None
    }
    for constraint in constraints:
        for anchor in (constraint.anchor_a, constraint.anchor_b, constraint.anchor_c):
            if anchor is not None and anchor.item_id not in solvable:
                raise OperationRefused(
                    "constraint_unverifiable",
                    f"Constraint {blocking_constraint_sentence(constraint)} holds "
                    f"{anchor.item_id}, an arc, a bezier curve or a missing object that the "
                    f"solver does not move, so {tool} could not keep it. Remove it with "
                    "remove_constraints(constraint_ids=[...]) first (one undo step).",
                )


def locked_poses(ctx: OpContext) -> dict[Any, tuple[Any, ...]]:
    """The pose of every object locked in place (a FIXED constraint), keyed by item."""
    from open_garden_planner.core.constraints import ConstraintType

    locked_ids = {
        c.anchor_a.item_id for c in ctx.scene.constraint_graph.constraints.values()
        if c.constraint_type == ConstraintType.FIXED
    }
    return {
        item: item_pose(item) for item in ctx.scene.items()
        if item_uuid(item) in locked_ids
    }


def item_pose(item: Any) -> tuple[Any, ...]:
    """Position, turn and outline of an item: what a lock must keep."""
    rect = item.rect() if callable(getattr(item, "rect", None)) else None
    polygon = item.polygon() if callable(getattr(item, "polygon", None)) else None
    return (
        (item.pos().x(), item.pos().y()), item.rotation(),
        (rect.x(), rect.y(), rect.width(), rect.height()) if rect is not None else None,
        tuple((p.x(), p.y()) for p in polygon) if polygon is not None else None,
    )


def plan_constrained(
    ctx: OpContext,
    primary: Command,
    *,
    pinned: set[UUID],
    scope: set[UUID],
    tool: str,
    follow_up: Callable[[], Command | None] | None = None,
) -> tuple[Command, list[Any]]:
    """``primary`` and the constraint solve it asks for as ONE command, or refuse.

    ``pinned`` are the objects the edit placed (the solver holds them still, the CAD
    rule of the nudge and the rotation handle); ``scope`` is the constraint component to
    solve. Returns the command to execute (``primary`` alone when the solver moves
    nothing, else one ``CompoundCommand`` named after it) and the objects the solver
    moves. Nothing is left changed: the caller executes the command.

    ``follow_up`` replaces the component solve with what the GUI path itself does after
    the edit (the vertex tools: the release corrections of a vertex drag, or nothing
    for an inserted or deleted vertex). It runs after ``primary`` and returns a command
    it has ALREADY applied, or ``None``. A constraint the edit itself removed (a vertex
    deletion drops the constraints of the vanished anchor, as the GUI does) is not
    required to hold.

    Raises ``OperationRefused`` (nothing changed, both stacks untouched):
    ``constraint_unverifiable`` when a constraint of the component holds an object the
    solver does not place (an arc, a bezier curve, a missing object), whose relation could
    neither be kept nor checked; ``constraints_unsatisfiable`` when the solver does not
    converge; ``fixed`` when the edit (an EQUAL partner's resize) would change an object
    locked in place; and ``constraint_broken`` when a constraint that held before the edit
    would not hold after it (the Constraints panel's own test, ``constraint_satisfied``).
    """
    from open_garden_planner.core.commands import CompoundCommand, ConstraintFollowCommand
    from open_garden_planner.ui.constraint_presentation import constraint_satisfied

    scene = ctx.scene
    constraints = component_constraints(ctx, scope)
    require_solvable(ctx, constraints, tool)
    held = [c for c in constraints if constraint_satisfied(scene, c)]
    locked = locked_poses(ctx)
    # Every addressable item's position, so the trial is reverted bit-exactly whatever
    # the commands' own undo does with floating-point deltas.
    saved = [(item, item.pos()) for item in scene.items() if item_uuid(item) is not None]
    follow: Command | None = None
    refusal: OperationRefused | None = None
    primary.execute()
    try:
        moves: list[Any] = []
        vertex_moves: list[Any] = []
        converged = True
        if follow_up is not None:
            applied = follow_up()
        else:
            applied = None
            moves, vertex_moves, converged = ctx.view.constraint_solve(
                extra_pinned=set(pinned), scope_ids=set(scope)
            )
        if not converged:
            refusal = OperationRefused(
                "constraints_unsatisfiable",
                f"The plan's constraints cannot all hold after this {tool} (the solver "
                "did not converge), so nothing changed. Choose another value, or remove "
                "the constraint in the way with remove_constraints (list_constraints shows "
                "them).",
            )
        else:
            if applied is not None:
                follow = applied
            elif moves or vertex_moves:
                follow = ConstraintFollowCommand(moves, vertex_moves)
                follow.execute()
            moved_lock = next(
                (item for item, pose in locked.items() if item_pose(item) != pose), None
            )
            graph = scene.constraint_graph
            broken = [
                c for c in held
                if c.constraint_id in graph.constraints and not constraint_satisfied(scene, c)
            ]
            if moved_lock is not None:
                subject = str(item_uuid(moved_lock))
                refusal = OperationRefused(
                    "fixed",
                    f"This {tool} would change {subject}, which is locked in place (an "
                    "EQUAL partner is resized along), so nothing changed. "
                    f"unlock_object_position(item_id={subject!r}) frees it (one undo step).",
                )
            elif broken:
                refusal = OperationRefused(
                    "constraint_broken",
                    f"This {tool} would break constraint "
                    f"{blocking_constraint_sentence(broken[0])}"
                    + (f" (+{len(broken) - 1} more)" if len(broken) > 1 else "")
                    + ", which the solver cannot restore, so nothing changed. Choose "
                    "another value, or remove the constraint with "
                    "remove_constraints(constraint_ids=[...]) first.",
                )
    finally:
        if follow is not None:
            follow.undo()
        primary.undo()
        for item, position in saved:
            if item.pos() != position:
                item.setPos(position)
    if refusal is not None:
        raise refusal
    final = primary if follow is None else CompoundCommand(
        [primary, follow], primary.description
    )
    return final, list(getattr(follow, "moved_items", []))


def register_live_edit_with_solve(
    manager: Any, scene: Any, item: Any, command: Command
) -> None:
    """Register an edit already applied live, with the constraint solve it asks for.

    The Properties panel's size fields (#825 step 4): the resize is applied live, then
    the item's constraint component is solved as ``CanvasView.apply_constraint_solver``
    solves it (nothing pinned, the committed tolerance). Before #825 those solver moves
    were not on the undo stack, so one Ctrl+Z restored the size and left the partners
    where the solver put them. Now they ride in the resize's own step
    (``ConstraintFollowCommand``). ``manager`` ``None``: the moves are applied, nothing
    is registered (the panel without a command manager, as before).
    """
    from open_garden_planner.core.commands import (
        CompoundCommand,
        ConstraintFollowCommand,
        register_applied_with_membership,
    )

    follow: ConstraintFollowCommand | None = None
    graph = getattr(scene, "constraint_graph", None)
    views = scene.views() if scene is not None else []
    item_id = item_uuid(item)
    if graph is not None and graph.constraints and views and item_id is not None:
        component = graph.get_connected_component(item_id)
        moves, vertex_moves = views[0]._compute_constraint_solve_moves(scope_ids=component)
        if moves or vertex_moves:
            follow = ConstraintFollowCommand(moves, vertex_moves)
            follow.execute()
            scene.update_dimension_lines()
    if manager is None:
        return
    if follow is None:
        # A bed resized from the panel re-decides its plants in this ONE step (#443).
        register_applied_with_membership(scene, manager, command, item)
        return
    notify = getattr(command, "notify_applied", None)
    if callable(notify):
        notify()
    manager.register_applied(CompoundCommand([command, follow], command.description))
