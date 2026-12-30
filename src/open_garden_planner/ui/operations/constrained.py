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
from open_garden_planner.ui.operations.resolve import item_center, item_is_locked, item_uuid

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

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
    frame, not the scene's; the GUI's own nudge solver moved such a partner to the wrong
    place. Since #826 group B the arrow-key nudge is ``move_objects`` and is refused too
    (pinned in the GUI matrix); the drag and the Properties panel still solve as before.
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


def centres(
    ctx: OpContext, items: Iterable[Any]
) -> dict[Any, tuple[float, float, float, float]]:
    """Each item's centre as the read tools report it, and its scene position, keyed by
    the item (``moved_objects`` reads the position to report a pure translation)."""
    out: dict[Any, tuple[float, float, float, float]] = {}
    for item in items:
        x, y = item_center(ctx, item)
        scene_pos = item.scenePos()
        out[item] = (x, y, scene_pos.x(), scene_pos.y())
    return out


def moved_objects(
    ctx: OpContext,
    before: dict[Any, tuple[float, float, float, float]],
    *,
    translated: Iterable[Any] = (),
) -> list[dict[str, Any]]:
    """Every object of ``before`` with its old and new centre (scene cm), in order.

    An item of ``translated`` was only moved (a move's own objects): its new centre is
    its old one plus its scene displacement, with no second serialization (a bed with
    two thousand plants moves without serializing each plant twice).
    """
    moved_only = {id(item) for item in translated}
    out: list[dict[str, Any]] = []
    for item, (old_x, old_y, sx, sy) in before.items():
        uid = item_uuid(item)
        if uid is None:
            continue
        if id(item) in moved_only:
            scene_pos = item.scenePos()
            new_x, new_y = old_x + scene_pos.x() - sx, old_y + scene_pos.y() - sy
        else:
            new_x, new_y = item_center(ctx, item)
        out.append({
            "item_id": str(uid),
            "old_x": old_x, "old_y": old_y, "new_x": new_x, "new_y": new_y,
        })
    return out


def unique(items: Iterable[Any]) -> list[Any]:
    """``items`` once each, in order (identity, linear time)."""
    seen: set[int] = set()
    out: list[Any] = []
    for item in items:
        if id(item) not in seen:
            seen.add(id(item))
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
    """Position, turn and outline of an item: what a lock must keep and what a trial's
    restore must give back."""
    rect = item.rect() if callable(getattr(item, "rect", None)) else None
    polygon = item.polygon() if callable(getattr(item, "polygon", None)) else None
    points = getattr(item, "points", None) if polygon is None else None
    return (
        (item.pos().x(), item.pos().y()), item.rotation(),
        (rect.x(), rect.y(), rect.width(), rect.height()) if rect is not None else None,
        tuple((p.x(), p.y()) for p in polygon) if polygon is not None else None,
        tuple((p.x(), p.y()) for p in points) if isinstance(points, list) else None,
    )


#: How far a restored coordinate may lie from its snapshot (cm): float noise only.
POSE_EPS_CM = 1e-9


def capture_state(item: Any) -> dict[str, Any]:
    """What a trial's restore writes back for one item: its pose, outline and turn."""
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QPolygonF

    from open_garden_planner.ui.canvas.geometry_apply import (
        capture_rect_like_geometry,
        is_resizable_rect_like,
    )

    polygon = item.polygon() if callable(getattr(item, "polygon", None)) else None
    points = getattr(item, "points", None) if polygon is None else None
    return {
        "pose": item_pose(item),
        "pos": QPointF(item.pos()),
        "rotation": float(item.rotation()),
        "rect": capture_rect_like_geometry(item) if is_resizable_rect_like(item) else None,
        "polygon": QPolygonF(polygon) if polygon is not None else None,
        "points": [QPointF(p) for p in points] if isinstance(points, list) else None,
    }


def poses_match(a: Any, b: Any) -> bool:
    """Two ``item_pose`` values equal to ``POSE_EPS_CM`` (degrees too)."""
    if isinstance(a, tuple) and isinstance(b, tuple):
        return len(a) == len(b) and all(poses_match(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= POSE_EPS_CM
    return bool(a == b)


def edited_ridges(scene: Any, edited: set[UUID]) -> list[Any]:
    """The roof ridges linked to an owner the edit changes (``edited``: its scope and its
    pinned objects). Rebuilding the owner re-derives such a ridge (ADR-046), on the
    edit and on its undo, so a hand-dragged end does not survive either; nothing else
    moves a ridge. The link resolves both ways (``linked_ridge``)."""
    from open_garden_planner.ui.canvas.roof_ridge_link import linked_ridge

    ridges: list[Any] = []
    for owner in scene.items():
        if item_uuid(owner) not in edited:
            continue
        ridge = linked_ridge(owner)
        if ridge is not None and all(ridge is not seen for seen in ridges):
            ridges.append(ridge)
    return ridges


def ridge_constraints(ctx: OpContext, ridges: list[Any], known: list[Any]) -> list[Any]:
    """The constraints on ``ridges`` that are not already among ``known``."""
    graph = ctx.scene.constraint_graph
    known_ids = {c.constraint_id for c in known}
    out: list[Any] = []
    for ridge in ridges:
        uid = item_uuid(ridge)
        for constraint in graph.get_item_constraints(uid) if uid is not None else []:
            if constraint.constraint_id not in known_ids:
                known_ids.add(constraint.constraint_id)
                out.append(constraint)
    return out


def restore_trial(
    scene: Any,
    items: list[Any],
    states: list[dict[str, Any]],
    graph_before: list[Any],
    derived: list[Any] | None = None,
) -> str:
    """Write every captured state back; return what the undo had left wrong ('' when
    nothing), measured BEFORE the write-back, plus anything still wrong after it.

    Every item whose pose differs is written back, so the plan is the snapshot when
    this returns. A polyline (a house's linked ridge) is written back LAST, because
    restoring its house re-derives it. A linked roof ridge is DERIVED geometry
    (ADR-046): an undo legitimately re-derives it, dropping a hand-dragged endpoint
    (that edit is not sticky), so the difference of a ridge in ``derived`` (the ridges
    of the objects the edit changes, :func:`edited_ridges`) is restored silently and
    not reported; every other difference means a command's undo did not restore what its
    execute changed, and is reported (the caller raises).
    """
    from open_garden_planner.ui.canvas.geometry_apply import apply_rect_like_geometry

    graph = scene.constraint_graph
    pairs = list(zip(items, states, strict=True))
    exempt = {id(ridge) for ridge in derived or []}
    undo_drift = [
        item for item, state in pairs
        if id(item) not in exempt and not poses_match(item_pose(item), state["pose"])
    ]
    graph_drift = graph.to_list() != graph_before
    if graph_drift:
        graph.replace_from_list(graph_before)
    ordered = [p for p in pairs if p[1]["points"] is None] + [
        p for p in pairs if p[1]["points"] is not None
    ]
    for item, state in ordered:
        if poses_match(item_pose(item), state["pose"]):
            continue
        if state["rect"] is not None:
            apply_rect_like_geometry(item, state["rect"])
        if state["polygon"] is not None and callable(getattr(item, "setPolygon", None)):
            item.setPolygon(state["polygon"])
        if state["points"] is not None and callable(getattr(item, "_rebuild_path", None)):
            item._points = [type(p)(p) for p in state["points"]]
            item._rebuild_path()
        if abs(item.rotation() - state["rotation"]) > POSE_EPS_CM:
            item.setRotation(state["rotation"])
            if hasattr(item, "_rotation_angle"):
                item._rotation_angle = state["rotation"]
        if item.pos() != state["pos"]:
            item.setPos(state["pos"])
    left = [
        item for item, state in pairs if not poses_match(item_pose(item), state["pose"])
    ]
    problems = []
    if undo_drift:
        problems.append(f"the undo left {len(undo_drift)} object(s) changed")
    if graph_drift:
        problems.append("the undo left the constraints changed")
    if left:
        problems.append(f"{len(left)} object(s) could not be written back")
    if graph.to_list() != graph_before:
        problems.append("the constraints could not be written back")
    return ", ".join(problems)


def require_solver_moves_unlocked(
    ctx: OpContext,
    moves: Sequence[tuple[Any, ...]],
    vertex_moves: Sequence[tuple[Any, ...]],
    rotations: Sequence[tuple[Any, ...]] = (),
) -> None:
    """Guard the solver's actual changes, including followers outside the selection.

    Only translations carry a bed's plants. Check against the graph that will be
    committed, since an override can remove a child's own constraint.
    """
    from open_garden_planner.ui.operations.objects import require_carried_children_unlocked

    for changes in (moves, vertex_moves, rotations):
        for item, *_ in changes:
            if item_is_locked(ctx, item):
                raise OperationRefused(
                    "locked_layer",
                    f"The constraint would change {item_uuid(item)} on a locked layer. "
                    "Unlock the layer first (set_layer_property). Nothing was changed.",
                )
    movers = [item for item, _old, _new in moves]
    rotated = [item for item, *_rest in rotations]
    require_carried_children_unlocked(
        ctx, [*movers, *rotated], moved={*movers, *rotated}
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
    it has ALREADY applied, or ``None``; it must leave nothing applied when it raises.

    The rule: every constraint of the component, and of every roof ridge linked to an
    object the edit changes (the edit rebuilds such a ridge), is measured with
    :func:`constraint_residual` (all types, SYMMETRY included) before and after the
    trial. A constraint that HELD before (within ``APPLY_TOLERANCE_CM``, or satisfied
    by the Constraints panel's own test) must
    afterwards be within the larger of ``APPLY_TOLERANCE_CM`` and its residual before,
    plus the solver's noise floor (``FLOAT_EPS``): a held relation may not get worse.
    Nothing is dropped beyond that floor (the solve runs with ``drop_below=0``), so no
    other margin is needed. A constraint that was already broken, or that the edit
    itself removed (a deleted vertex drops the constraints of its anchor, as in the
    GUI), is not judged. The solver's global convergence is not a criterion: it also
    counts pre-existing violations and pairs the edit holds still.

    Raises ``OperationRefused`` (nothing changed, both stacks untouched):
    ``constraint_unverifiable`` when a constraint of the component holds an object the
    solver does not place; ``fixed`` when the edit (an EQUAL partner's resize) would
    change an object locked in place; ``constraints_unsatisfiable`` when a held
    constraint is out of tolerance after the component solve (the solver could not
    restore it); ``constraint_broken`` when the GUI path of a vertex write (which
    solves no partner) would leave a held constraint out of tolerance, or when the edit
    rebuilds a linked ridge whose own constraint would break. The trial's
    restore writes back every item's captured state and the constraint list (whatever
    an undo re-derived), compares the poses to ``POSE_EPS_CM``, and raises
    ``RuntimeError`` if anything still differs, after the write-back; an error already
    in flight is never masked (the drift is added to it as a note).
    """
    from open_garden_planner.core.commands import CompoundCommand, ConstraintFollowCommand

    scene = ctx.scene
    graph = scene.constraint_graph
    constraints = component_constraints(ctx, scope)
    require_solvable(ctx, constraints, tool)
    before = held_residuals(scene, constraints)
    # A ridge linked to an edited owner is rebuilt by the edit: a constraint on it is
    # judged too, though the solve does not place the ridge.
    ridges = edited_ridges(scene, set(scope) | set(pinned))
    on_ridges = ridge_constraints(ctx, ridges, constraints)
    require_solvable(ctx, on_ridges, tool)
    before_ridges = held_residuals(scene, on_ridges)
    locked = locked_poses(ctx)
    items = [item for item in scene.items() if item_uuid(item) is not None]
    # Every addressable item's state, written back after the trial whatever the
    # commands' own undo re-derives (a house's linked ridge, an EQUAL partner's rect
    # rebuilt from its centre, floating-point deltas); the constraint list too.
    states = [capture_state(item) for item in items]
    graph_before = graph.to_list()
    follow: Command | None = None
    refusal: OperationRefused | None = None
    executed = False
    in_flight: BaseException | None = None
    try:
        primary.execute()
        executed = True
        if follow_up is not None:
            follow = follow_up()
        else:
            # Every correction down to the solver's noise floor (the GUI drops those
            # under 0.01 cm), so the after-check needs no margin over the solve's stop.
            moves, vertex_moves, rotations, _converged = ctx.view.constraint_solve(
                extra_pinned=set(pinned), scope_ids=set(scope), drop_below=0.0
            )
            if moves or vertex_moves or rotations:
                require_solver_moves_unlocked(ctx, moves, vertex_moves, rotations)
                pending = ConstraintFollowCommand(moves, vertex_moves, rotations)
                pending.execute()
                follow = pending
        moved_lock = next(
            (item for item, pose in locked.items() if item_pose(item) != pose), None
        )
        broken = broken_constraints(scene, before)
        broken_ridge = broken_constraints(scene, before_ridges)
        if moved_lock is not None:
            subject = str(item_uuid(moved_lock))
            refusal = OperationRefused(
                "fixed",
                f"This {tool} would change {subject}, which is locked in place (an "
                "EQUAL partner is resized along), so nothing changed. "
                f"unlock_object_position(item_id={subject!r}) frees it (one undo step).",
            )
        elif broken_ridge:
            refusal = OperationRefused(
                "constraint_broken",
                f"This {tool} rebuilds the linked roof ridge of the building it changes, "
                f"which would break the ridge's own constraint "
                f"{blocking_constraint_sentence(broken_ridge[0])}, so nothing changed. "
                "A ridge follows its building; remove the ridge's constraint with "
                "remove_constraints(constraint_ids=[...]) first.",
            )
        elif broken and follow_up is None:
            refusal = OperationRefused(
                "constraints_unsatisfiable",
                f"After this {tool} the solver could not restore constraint "
                f"{blocking_constraint_sentence(broken[0])}"
                + (f" (+{len(broken) - 1} more)" if len(broken) > 1 else "")
                + ", so nothing changed. Choose another value, or remove the constraint "
                "in the way with remove_constraints(constraint_ids=[...]) "
                "(list_constraints shows them).",
            )
        elif broken:
            refusal = OperationRefused(
                "constraint_broken",
                f"This {tool} would break constraint "
                f"{blocking_constraint_sentence(broken[0])}"
                + (f" (+{len(broken) - 1} more)" if len(broken) > 1 else "")
                + ", which the app's vertex editing does not restore, so nothing changed. "
                "Choose another value, or remove the constraint with "
                "remove_constraints(constraint_ids=[...]) first.",
            )
    except BaseException as error:
        in_flight = error
        raise
    finally:
        # Each undo on its own: a failing follow-up undo must not skip the primary's.
        undo_errors: list[BaseException] = []
        for undoable, ran in ((follow, follow is not None), (primary, executed)):
            if not ran or undoable is None:
                continue
            try:
                undoable.undo()
            except Exception as error:
                undo_errors.append(error)
        # Every snapshot is written back before anything is judged or raised.
        try:
            drift = restore_trial(scene, items, states, graph_before, ridges)
        except Exception as error:
            if in_flight is None:
                for undo_error in undo_errors:
                    error.add_note(f"an undo of the trial of {tool} failed: {undo_error!r}")
                raise
            # Never mask the error that is already on its way out.
            in_flight.add_note(f"the trial of {tool} could not be restored: {error!r}")
            drift = ""
        problems = [drift] if drift else []
        problems.extend(f"an undo failed: {error!r}" for error in undo_errors)
        if problems:
            message = (
                f"the trial of {tool} did not restore the plan exactly: "
                f"{'; '.join(problems)} (the snapshot was written back)"
            )
            if in_flight is not None:
                in_flight.add_note(message)
            else:
                raise RuntimeError(message) from (undo_errors[0] if undo_errors else None)
    if refusal is not None:
        raise refusal
    final = primary if follow is None else CompoundCommand(
        [primary, follow],
        primary.description,
        english_description=primary.english_description,
    )
    return final, list(getattr(follow, "moved_items", []))


def held_residuals(scene: Any, constraints: list[Constraint]) -> dict[Any, float]:
    """The residual of every constraint that holds now (#825), keyed by constraint id.

    Held: within ``APPLY_TOLERANCE_CM`` by :func:`constraint_residual`, or satisfied by
    the Constraints panel's coarser test (a relation the user's own live drag left a
    fraction of a centimetre off still counts as held and may not get worse).
    """
    from open_garden_planner.core.constraints import APPLY_TOLERANCE_CM
    from open_garden_planner.ui.constraint_presentation import (
        constraint_residual,
        constraint_satisfied,
    )

    held: dict[Any, float] = {}
    for constraint in constraints:
        residual = constraint_residual(scene, constraint)
        if residual is None:
            continue
        # The panel's test judges SYMMETRY by its axis and alignment since #1126, so
        # every type is held by either measure.
        panel_held = constraint_satisfied(scene, constraint)
        if residual <= APPLY_TOLERANCE_CM or panel_held:
            held[constraint.constraint_id] = residual
    return held


def _noise_allowance() -> float:
    from open_garden_planner.core.constraints import SOLVER_NOISE_FLOOR_CM
    from open_garden_planner.ui.constraint_presentation import ANGLE_RESIDUAL_SCALE

    return SOLVER_NOISE_FLOOR_CM * ANGLE_RESIDUAL_SCALE


#: What a held constraint may exceed ``APPLY_TOLERANCE_CM`` by after an edit: the
#: solver's noise floor (``SOLVER_NOISE_FLOOR_CM``, 1e-6 cm), the only correction the
#: agent's solve does not apply (its solve-move list drops nothing above it), scaled by
#: the angle measure's 100 per unit, so 1e-4 in all. A position is then judged to
#: 1e-4 cm, an ANGLE to 1e-6 rad, a PARALLEL/PERPENDICULAR to 1e-6 degrees.
FLOAT_EPS = _noise_allowance()


def broken_constraints(scene: Any, held: dict[Any, float]) -> list[Constraint]:
    """The held constraints now out of tolerance: farther off than the larger of
    ``APPLY_TOLERANCE_CM`` and their residual before. A constraint gone from the graph
    (removed by the edit itself) is not judged; one whose anchors no longer resolve is."""
    from open_garden_planner.core.constraints import APPLY_TOLERANCE_CM
    from open_garden_planner.ui.constraint_presentation import constraint_residual

    graph = scene.constraint_graph
    out: list[Constraint] = []
    for cid, residual_before in held.items():
        constraint = graph.constraints.get(cid)
        if constraint is None:
            continue
        after = constraint_residual(scene, constraint)
        # "not (after <= limit)": a NaN residual is broken too, never a pass (review r7)
        if after is None or not (after <= max(APPLY_TOLERANCE_CM, residual_before) + FLOAT_EPS):
            out.append(constraint)
    return out


def register_live_edit_with_solve(ctx: OpContext, item: Any, command: Command) -> None:
    """Register an edit already applied live, with the constraint solve it asks for.

    The Properties panel's size fields (#825 step 4): the resize is applied live, then
    the item's constraint component is solved as ``CanvasView.apply_constraint_solver``
    solves it (nothing pinned, the committed tolerance). Before #825 those solver moves
    were not on the undo stack, so one Ctrl+Z restored the size and left the partners
    where the solver put them. Now they ride in the resize's own step
    (``ConstraintFollowCommand``). If the solve would move a locked object, roll back
    the live edit before reporting the refusal.
    """
    from open_garden_planner.core.commands import (
        CompoundCommand,
        ConstraintFollowCommand,
        register_applied_with_membership,
    )

    scene, manager = ctx.scene, ctx.command_manager
    follow: ConstraintFollowCommand | None = None
    graph = getattr(scene, "constraint_graph", None)
    item_id = item_uuid(item)
    if graph is not None and graph.constraints and scene.views() and item_id is not None:
        component = graph.get_connected_component(item_id)
        moves, vertex_moves, rotations = ctx.view._compute_constraint_solve_moves(
            scope_ids=component
        )
        if moves or vertex_moves or rotations:
            try:
                require_solver_moves_unlocked(ctx, moves, vertex_moves, rotations)
            except OperationRefused:
                command.undo()  # The panel applied the resize before solving.
                raise
            follow = ConstraintFollowCommand(moves, vertex_moves, rotations)
            follow.execute()
            scene.update_dimension_lines()
    if follow is None:
        # A bed resized from the panel re-decides its plants in this ONE step (#443).
        register_applied_with_membership(scene, manager, command, item)
        return
    notify = getattr(command, "notify_applied", None)
    if callable(notify):
        notify()
    manager.register_applied(
        CompoundCommand(
            [command, follow],
            command.description,
            english_description=command.english_description,
        )
    )
