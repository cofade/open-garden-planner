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
    from collections.abc import Iterable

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


def plan_constrained(
    ctx: OpContext,
    primary: Command,
    *,
    pinned: set[UUID],
    scope: set[UUID],
    tool: str,
) -> tuple[Command, list[Any]]:
    """``primary`` and the constraint solve it asks for as ONE command, or refuse.

    ``pinned`` are the objects the edit placed (the solver holds them still, the CAD
    rule of the nudge and the rotation handle); ``scope`` is the constraint component to
    solve. Returns the command to execute (``primary`` alone when the solver moves
    nothing, else one ``CompoundCommand`` named after it) and the objects the solver
    moves. Nothing is left changed: the caller executes the command.

    Raises ``OperationRefused`` (nothing changed, both stacks untouched):
    ``constraints_unsatisfiable`` when the solver does not converge, and
    ``constraint_broken`` when a constraint that held before the edit would not hold after
    it (the Constraints panel's own test, ``constraint_satisfied``).
    """
    from open_garden_planner.core.commands import CompoundCommand, ConstraintFollowCommand
    from open_garden_planner.ui.constraint_presentation import constraint_satisfied

    scene = ctx.scene
    held = [c for c in component_constraints(ctx, scope) if constraint_satisfied(scene, c)]
    # Every addressable item's position, so the trial is reverted bit-exactly whatever
    # the commands' own undo does with floating-point deltas.
    saved = [(item, item.pos()) for item in scene.items() if item_uuid(item) is not None]
    follow: ConstraintFollowCommand | None = None
    refusal: OperationRefused | None = None
    primary.execute()
    try:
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
            if moves or vertex_moves:
                follow = ConstraintFollowCommand(moves, vertex_moves)
                follow.execute()
            broken = [c for c in held if not constraint_satisfied(scene, c)]
            if broken:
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
    return final, (follow.moved_items if follow is not None else [])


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
