"""Operations on SEVERAL objects at once (#817): delete, move, group, ungroup, align,
distribute and arrange.

Each tool is an ``@operation`` that takes a list of ids, resolves them with the shared
agent refusals (a bad id, a group member, a journal pin, a locked layer) and runs a
**shared body** that takes the live items. The GUI methods (``CanvasView.group_selected``
and the others) read the selection, keep their own filter and their own status messages,
and run the SAME shared body on their items; the agent's refusals are the operation's
only addition (the repository's precedent is ``objects.delete_items`` under
``delete_object``, #813). A GUI selection can hold items that have no id to pass
(construction lines, dimension marks) and group members while one is drilled into, so the
bodies take items, not ids.

Every call is exactly ONE undo step and validates everything before it changes anything.
The text a command shows (``"Align left"``, ``"Ungroup {n} groups"``) is translated here
under the context it had before it moved (``Commands`` and ``CanvasView``), so no
translation key moves.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QCoreApplication, QPointF

from open_garden_planner.core.operations import OperationRefused, operation
from open_garden_planner.ui.operations.objects import (
    contained_plants as plants_held_by,
)
from open_garden_planner.ui.operations.objects import (
    delete_contained_plants_answer,
    delete_items,
    move_command,
    require_carried_children_unlocked,
)
from open_garden_planner.ui.operations.resolve import (
    document_items,
    item_constraints,
    item_uuid,
    linked_roof_ridge,
    require_unconstrained_items,
    require_unique_items,
    resolve_ids,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from open_garden_planner.core.alignment import AlignMode, DistributeMode
    from open_garden_planner.core.commands import Command
    from open_garden_planner.core.stacking import ArrangeMode, ArrangeOutcome
    from open_garden_planner.ui.operations.context import OpContext


# --------------------------------------------------------------------------- ids


def resolve_targets(
    ctx: OpContext, ids: Any, *, tool: str, param: str = "item_ids",
    include_curves: bool = True,
) -> list[Any]:
    """The live items ``ids`` name, or raise ``OperationRefused`` with nothing changed.

    The shared list rule of every multi-object tool (``resolve.resolve_ids``). Arcs,
    bezier curves and helper lines and circles are found too (``include_curves``): the
    GUI's selection actions take them, and ``list_objects`` reports their ids (dogfood B).
    """
    return resolve_ids(ctx, ids, tool=tool, param=param, include_curves=include_curves)


def require_unconstrained_all(
    ctx: OpContext, items: list[Any], *, tool: str
) -> None:
    """Refuse when any item, anything it carries or any group member has a constraint.

    The standing rule of every geometry-changing agent tool until #825 (the shared
    ``resolve.require_unconstrained_items``).
    """
    require_unconstrained_items(ctx, items, tool=tool)


def carried_plants(
    ctx: OpContext, items: list[Any], *, skip_constrained: bool = False
) -> list[Any]:
    """The plants that ride along when ``items`` move: those a bed, container or trellis holds.

    The ONE answer the arrow-key nudge and the agent's ``move_objects`` /
    ``align_objects`` / ``distribute_objects`` share (it walks into groups, as the drag does).
    A plant that is listed too, or that a Qt ancestor already carries, moves once and is not
    repeated. ``skip_constrained``: the nudge leaves a plant with a constraint of its own
    where the solver puts it, and since #825 so does the agent's ``move_objects``; align and
    distribute keep it so that their preflight refuses the whole call.
    """
    from open_garden_planner.core.commands import iter_plant_parents

    listed = {id(item) for item in items}
    moved_set = set(items)
    extra: list[Any] = []
    for parent in iter_plant_parents(items):
        for child in plants_held_by(
            ctx.scene, parent, moved=moved_set, skip_constrained=skip_constrained
        ):
            if id(child) not in listed:
                extra.append(child)
                listed.add(id(child))
                moved_set.add(child)
    return extra


def _id_strings(items: list[Any]) -> list[str]:
    return [str(item_id) for item in items if (item_id := item_uuid(item)) is not None]


# ------------------------------------------------------------------------- group


@dataclass(frozen=True)
class GroupOutcome:
    """What :func:`group_items` did: its command and the group it made."""

    command: Command
    group: Any


def group_items(ctx: OpContext, items: list[Any]) -> GroupOutcome:
    """Group ``items`` as ONE undo step: the body Ctrl+G and ``group_objects`` share.

    The caller decides who may be grouped (the GUI's ``groupable_selection``; the agent's
    refusals). The new group takes the layer of the first member that has one, and every
    member, every descendant and every member house's linked roof ridge moves onto that
    layer (#741). The group is created when the command first runs, so its id is read
    from ``command.group`` after the ``execute``.
    """
    from open_garden_planner.core.commands import GroupCommand

    # The other half of #1145's rule: a constrained object must not BECOME a member
    # either, or the group-frame refusal would strand it after the fact.
    for item in items:
        constraints = item_constraints(ctx, item)
        if constraints:
            raise OperationRefused(
                "constrained",
                f"{item.item_id} takes part in a constraint; a constrained object cannot "
                "become a group member. Remove its constraints with remove_constraints "
                "first.",
            )
    command = GroupCommand(ctx.scene, list(items))
    ctx.command_manager.execute(command)
    return GroupOutcome(command=command, group=command.group)


@operation(domain="selection", effect="plan_write", gate="write_token")
def group_objects(ctx: OpContext, *, item_ids: list[str]) -> dict[str, Any]:
    """Group two or more objects into one movable unit, as ONE undo step (#817).

    Refuses (plan and undo stack untouched) a list that does not name at least two
    groupable objects, and an id that names a roof ridge (the GUI drops it silently from
    its selection; an agent is told). The background image has no id (``find_item_by_id``
    never returns it), so no id can name it: ``unknown_object``.
    """
    from open_garden_planner.core.object_types import ObjectType

    items = resolve_targets(ctx, item_ids, tool="group_objects")
    for text, item in zip(item_ids, items, strict=True):
        if getattr(item, "object_type", None) is ObjectType.ROOF_RIDGE:
            raise OperationRefused(
                "roof_ridge",
                f"{text} is a roof ridge, which belongs to its house and cannot be grouped "
                "alone; pass the house's id instead.",
            )
    if len(items) < 2:
        raise OperationRefused(
            "too_few",
            "Grouping needs at least 2 objects; pass two or more ids in item_ids.",
        )
    outcome = group_items(ctx, items)
    group = outcome.group
    layer_id = getattr(group, "layer_id", None)
    return {
        "action": "group_objects",
        "undo_description": outcome.command.english_description,
        "item_ids": _id_strings(items),
        "created_ids": _id_strings([group]),
        "layer_id": str(layer_id) if layer_id is not None else None,
    }


# ----------------------------------------------------------------------- ungroup


@dataclass(frozen=True)
class UngroupOutcome:
    """What :func:`ungroup_groups` did: its command and the members it released."""

    command: Command
    members: list[Any]


def ungroup_groups(ctx: OpContext, groups: list[Any]) -> UngroupOutcome:
    """Dissolve ``groups`` as ONE undo step: the body Ctrl+Shift+G and ``ungroup_objects`` share.

    One group is a plain ``UngroupCommand`` (its undo label unchanged); several are one
    ``CompoundCommand`` "Ungroup {n} groups" (#674). Each group's members end on the
    GROUP's layer (PF-PER-27). Each ``UngroupCommand`` captures its members when it is
    built, so all are built here, right before the one ``execute``. Every group must pass
    ``can_ungroup``; the caller filters (``UngroupCommand`` raises ``ValueError``
    otherwise).
    """
    from open_garden_planner.core.commands import CompoundCommand, UngroupCommand
    from open_garden_planner.ui.canvas.group_poses import document_members

    members = [member for group in groups for member in document_members(group)]
    commands: list[Command] = [UngroupCommand(ctx.scene, group) for group in groups]
    command: Command
    if len(commands) == 1:
        command = commands[0]
    else:
        command = CompoundCommand(
            commands,
            description=QCoreApplication.translate("CanvasView", "Ungroup {n} groups").format(
                n=len(commands)
            ),
            english_description=f"Ungroup {len(commands)} groups",
        )
    ctx.command_manager.execute(command)
    return UngroupOutcome(command=command, members=members)


@operation(domain="selection", effect="plan_write", gate="write_token")
def ungroup_objects(ctx: OpContext, *, group_ids: list[str]) -> dict[str, Any]:
    """Dissolve one or more groups, as ONE undo step (#817).

    Refuses an id that is not a top-level group, and a group with a transform that cannot
    be handed back to its members (``can_ungroup``). Returns the released members.
    """
    from open_garden_planner.ui.canvas.group_poses import can_ungroup
    from open_garden_planner.ui.canvas.items.group_item import GroupItem

    groups = resolve_targets(ctx, group_ids, tool="ungroup_objects", param="group_ids")
    for text, group in zip(group_ids, groups, strict=True):
        if not isinstance(group, GroupItem):
            raise OperationRefused(
                "not_a_group",
                f"{text} is not a group; pass the id of a group (group_objects returns it "
                "in created_ids; list_objects shows groups).",
            )
        if not can_ungroup(group):
            raise OperationRefused(
                "unsupported_transform",
                f"The group {text} has a transform or a member that cannot be handed back "
                "to its members, so it cannot be ungrouped. Leave it grouped and move or "
                "rotate it as a whole.",
            )
    outcome = ungroup_groups(ctx, groups)
    layers = {getattr(group, "layer_id", None) for group in groups}
    layer_id = next(iter(layers)) if len(layers) == 1 else None
    return {
        "action": "ungroup_objects",
        "undo_description": outcome.command.english_description,
        "item_ids": _id_strings(outcome.members),
        "layer_id": str(layer_id) if layer_id is not None else None,
    }


# ----------------------------------------------------------------------- arrange

#: What each non-changing outcome means, for the sentence a refusal carries.
_ARRANGE_REASONS = {
    "already_at_front": "the objects are already at the front of their layer",
    "already_at_back": "the objects are already at the back of their layer",
    "no_overlap_above": "no overlapping object lies in front of them in their layer",
    "no_overlap_below": "no overlapping object lies behind them in their layer",
    "nothing_selected": "none of the objects is on a layer that can be arranged",
}


@dataclass(frozen=True)
class ArrangeResult:
    """What :func:`arrange_items` did: the command it ran, or the outcome that stopped it."""

    command: Command | None
    outcome: ArrangeOutcome


def arrange_items(ctx: OpContext, items: list[Any], mode: ArrangeMode) -> ArrangeResult:
    """Arrange ``items``' stacking order as ONE undo step: the body every arrange surface shares.

    ``ui.canvas.arrange.build_arrange_command`` decides (journal pins, items without a
    layer and items on a locked layer never take part); this runs its command. Nothing
    runs when the outcome is not ``changed``.
    """
    from open_garden_planner.ui.canvas.arrange import build_arrange_command

    command, outcome = build_arrange_command(ctx.scene, items, mode)
    if command is not None:
        ctx.command_manager.execute(command)
    return ArrangeResult(command=command, outcome=outcome)


@operation(domain="selection", effect="plan_write", gate="write_token")
def arrange_objects(ctx: OpContext, *, item_ids: list[str], action: str) -> dict[str, Any]:
    """Change the stacking order of several objects within their layer(s), as ONE step (#817).

    Refuses an unknown ``action`` and any outcome that is not ``changed``; the refusal
    sentence carries the outcome word (``already_at_front`` and so on).
    """
    from open_garden_planner.core.stacking import ArrangeMode

    try:
        mode = ArrangeMode(action)
    except ValueError:
        allowed = ", ".join(m.value for m in ArrangeMode)
        raise OperationRefused(
            "unknown_action",
            f"{action!r} is not a valid arrange action; it must be one of {allowed}.",
        ) from None
    items = resolve_targets(ctx, item_ids, tool="arrange_objects")
    result = arrange_items(ctx, items, mode)
    if result.command is None:
        word = result.outcome.value
        raise OperationRefused(
            word,
            f"Nothing to change ({word}): "
            f"{_ARRANGE_REASONS.get(word, 'the order would not change')}.",
        )
    return {
        "action": "arrange_objects",
        "undo_description": result.command.english_description,
        "item_ids": _id_strings(items),
    }


# ------------------------------------------------------------- align, distribute


def clamp_individual_deltas(
    ctx: OpContext, item_deltas: list[tuple[Any, QPointF]]
) -> list[tuple[Any, QPointF]]:
    """Clamp each item's own delta so that item stays inside the canvas (#380).

    The per-item counterpart of the nudge's one common clamp; the same shared math
    (``core.canvas_bounds``) as every other clamp.
    """
    from open_garden_planner.core.canvas_bounds import clamp_delta_within_canvas
    from open_garden_planner.core.item_geometry import scene_frame_tuple

    canvas = ctx.scene.canvas_rect
    result: list[tuple[Any, QPointF]] = []
    for item, delta in item_deltas:
        dx, dy = clamp_delta_within_canvas(
            [scene_frame_tuple(item)], delta.x(), delta.y(), canvas.width(), canvas.height()
        )
        result.append((item, QPointF(dx, dy)))
    return result


def align_description(mode: AlignMode) -> str:
    """The undo label of an alignment (translated under ``Commands``, as it always was)."""
    labels = {
        "LEFT": QCoreApplication.translate("Commands", "Align left"),
        "RIGHT": QCoreApplication.translate("Commands", "Align right"),
        "TOP": QCoreApplication.translate("Commands", "Align top"),
        "BOTTOM": QCoreApplication.translate("Commands", "Align bottom"),
        "CENTER_H": QCoreApplication.translate("Commands", "Align center horizontally"),
        "CENTER_V": QCoreApplication.translate("Commands", "Align center vertically"),
    }
    return labels.get(mode.name, QCoreApplication.translate("Commands", "Align items"))


def align_english_description(mode: AlignMode) -> str:
    """Stable English undo label of an alignment for Agent API results (#1112)."""
    labels = {
        "LEFT": "Align left",
        "RIGHT": "Align right",
        "TOP": "Align top",
        "BOTTOM": "Align bottom",
        "CENTER_H": "Align center horizontally",
        "CENTER_V": "Align center vertically",
    }
    return labels.get(mode.name, "Align items")


def distribute_description(mode: DistributeMode) -> str:
    """The undo label of a distribution (translated under ``Commands``)."""
    labels = {
        "HORIZONTAL": QCoreApplication.translate("Commands", "Distribute horizontally"),
        "VERTICAL": QCoreApplication.translate("Commands", "Distribute vertically"),
    }
    return labels.get(mode.name, QCoreApplication.translate("Commands", "Distribute items"))


def distribute_english_description(mode: DistributeMode) -> str:
    """Stable English undo label of a distribution for Agent API results (#1112)."""
    labels = {
        "HORIZONTAL": "Distribute horizontally",
        "VERTICAL": "Distribute vertically",
    }
    return labels.get(mode.name, "Distribute items")


def _move_by_deltas(
    ctx: OpContext,
    deltas: list[tuple[Any, QPointF]],
    description: str,
    *,
    english_description: str | None = None,
) -> Command | None:
    """Clamp ``deltas`` per item, drop the ones that move nothing and run the rest as ONE step.

    ``None`` (and nothing run) when no item would move. "Nothing" is the round-trip
    tolerance ``move_objects`` uses (``GEOMETRY_ROUNDTRIP_EPS_CM``), not exact zero: a
    repeated align computes deltas of about 1e-13 cm, which must not become an undo step.
    """
    from open_garden_planner.core.commands import AlignItemsCommand
    from open_garden_planner.ui.canvas.geometry_apply import GEOMETRY_ROUNDTRIP_EPS_CM

    eps = GEOMETRY_ROUNDTRIP_EPS_CM
    clamped = clamp_individual_deltas(ctx, deltas)
    non_zero = [(item, d) for item, d in clamped if abs(d.x()) > eps or abs(d.y()) > eps]
    if not non_zero:
        return None
    movers = [item for item, _ in non_zero]
    require_carried_children_unlocked(ctx, movers, moved=set(movers))
    command = AlignItemsCommand(
        non_zero,
        description,
        english_description=english_description,
        delta_frame="scene",
    )
    ctx.command_manager.execute(command)
    return command


def align_selection(ctx: OpContext, items: list[Any], mode: AlignMode) -> Command | None:
    """Align ``items`` to the bounding box of the whole set as ONE undo step.

    The body the Align menu and ``align_objects`` share. There is no anchor object. Returns
    the command it ran, or ``None`` when nothing would move.
    """
    from open_garden_planner.core.alignment import align_items

    return _move_by_deltas(
        ctx,
        align_items(items, mode),
        align_description(mode),
        english_description=align_english_description(mode),
    )


def distribute_selection(
    ctx: OpContext, items: list[Any], mode: DistributeMode
) -> Command | None:
    """Space ``items``' centres equally as ONE undo step; the outermost two stay put.

    The body the Distribute menu and ``distribute_objects`` share; ``None`` when nothing
    would move.
    """
    from open_garden_planner.core.alignment import distribute_items

    return _move_by_deltas(
        ctx,
        distribute_items(items, mode),
        distribute_description(mode),
        english_description=distribute_english_description(mode),
    )


def _mode(enum_type: Any, name: Any, *, what: str) -> Any:
    names = [member.name for member in enum_type]
    if not isinstance(name, str) or name not in names:
        raise OperationRefused(
            "unknown_mode",
            f"{name!r} is not a valid {what} mode; it must be one of {', '.join(names)}.",
        )
    return enum_type[name]


@operation(domain="selection", effect="plan_write", gate="write_token")
def align_objects(ctx: OpContext, *, item_ids: list[str], mode: str) -> dict[str, Any]:
    """Align two or more objects to the bounding box of the whole set, as ONE step (#817).

    Refuses an unknown ``mode``, fewer than two objects, an object that takes part in a
    constraint (until #825) and a request in which nothing would move.
    """
    from open_garden_planner.core.alignment import AlignMode

    chosen = _mode(AlignMode, mode, what="align")
    items = resolve_targets(ctx, item_ids, tool="align_objects")
    if len(items) < 2:
        raise OperationRefused(
            "too_few", "Aligning needs at least 2 objects; pass two or more ids in item_ids."
        )
    require_unconstrained_all(ctx, [*items, *carried_plants(ctx, items)], tool="align_objects")
    command = align_selection(ctx, items, chosen)
    if command is None:
        raise OperationRefused(
            "unchanged",
            f"The objects are already aligned ({mode}), or the canvas edge keeps them "
            "from moving; nothing to change.",
        )
    return {
        "action": "align_objects",
        "undo_description": command.english_description,
        "item_ids": _id_strings(items),
    }


@operation(domain="selection", effect="plan_write", gate="write_token")
def distribute_objects(ctx: OpContext, *, item_ids: list[str], mode: str) -> dict[str, Any]:
    """Space three or more objects' centres equally, as ONE undo step (#817).

    Refuses an unknown ``mode``, fewer than three objects, an object that takes part in a
    constraint (until #825) and a request in which nothing would move.
    """
    from open_garden_planner.core.alignment import DistributeMode

    chosen = _mode(DistributeMode, mode, what="distribute")
    items = resolve_targets(ctx, item_ids, tool="distribute_objects")
    if len(items) < 3:
        raise OperationRefused(
            "too_few",
            "Distributing needs at least 3 objects; pass three or more ids in item_ids.",
        )
    require_unconstrained_all(
        ctx, [*items, *carried_plants(ctx, items)], tool="distribute_objects"
    )
    command = distribute_selection(ctx, items, chosen)
    if command is None:
        raise OperationRefused(
            "unchanged",
            "The objects' centres are already equally spaced (or share one position), or "
            "the canvas edge keeps them from moving; nothing to change.",
        )
    return {
        "action": "distribute_objects",
        "undo_description": command.english_description,
        "item_ids": _id_strings(items),
    }


# -------------------------------------------------------------------------- move

#: Every code ``move_objects`` can raise, the ones its helpers raise included: the
#: arrow-key nudge maps each to a status text (``CanvasView.nudge_refusal_messages``).
MOVE_OBJECTS_CODES = frozenset({
    "not_a_list", "empty_list", "invalid_id", "repeated_id", "unknown_object", "group_member",
    "journal_pin", "locked_layer", "duplicate_uuid", "bad_offset", "no_offset", "at_edge",
    "fixed", "constrained_group_member", "constraint_unverifiable",
    "constraints_unsatisfiable", "constraint_broken", "carries_locked",
})



@operation(domain="selection", effect="plan_write", gate="write_token")
def move_objects(
    ctx: OpContext,
    *,
    item_ids: list[str],
    dx: float,
    dy: float,
    allow_journal_pins: bool = False,
    riders: Sequence[Any] = (),
) -> dict[str, Any]:
    """Move several objects by one offset, as ONE undo step (#817).

    The arrow-key nudge with an explicit offset: the plants a moved bed, container or
    trellis holds go with it (reported in ``children_moved``), and ONE common delta is
    clamped so the whole set stays on the canvas. A constrained object moves as the nudge
    moves it (#825): the listed objects are held still and their constraint partners
    follow, in the same step (``constrained.plan_constrained``); a plant with
    constraints of its own is not carried, as the nudge does not carry it. Refuses an
    offset that is not a finite number, a FIXED object, a constraint that reaches into a
    group, a solve that cannot keep every constraint, and an offset the canvas clamp
    reduces to nothing.

    Two keywords are the arrow-key nudge's own (#826 group B; the tool never passes
    them): ``allow_journal_pins`` lets a selected journal pin move with the rest, as
    ``move_object`` lets one move, and ``riders`` are selected items without an object
    id (a background image), moved by the same clamped offset in the same step and, as
    in the GUI, left out of the canvas clamp. With riders, ``item_ids`` may be empty.

    ``allow_journal_pins``, ``riders`` are GUI-only: ``core.operations.GUI_ONLY_KWARGS`` lists
    them and gate G4 fails a tool that passes one.
    """
    from open_garden_planner.core.canvas_bounds import clamp_delta_within_canvas
    from open_garden_planner.core.item_geometry import scene_frame_tuple
    from open_garden_planner.ui.canvas.geometry_apply import GEOMETRY_ROUNDTRIP_EPS_CM
    from open_garden_planner.ui.canvas.items import BackgroundImageItem

    for name, value in (("dx", dx), ("dy", dy)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise OperationRefused(
                "bad_offset", f"{name} must be a finite number of centimetres, not {value!r}."
            )
    from open_garden_planner.ui.operations.constrained import (
        centres,
        component_ids,
        moved_objects,
        plan_constrained,
        require_not_fixed,
        require_outside_groups,
        unique,
    )

    if allow_journal_pins:
        from open_garden_planner.ui.operations.resolve import resolve_item

        def pin_or_item(context: OpContext, text: str) -> Any:
            return resolve_item(context, text, include_curves=True, allow_journal_pin=True)

        items = (
            resolve_ids(ctx, item_ids, tool="move_objects", resolver=pin_or_item)
            if item_ids or not riders else []
        )
    else:
        items = resolve_targets(ctx, item_ids, tool="move_objects")

    # Who moves: the objects asked for, plus the plants their beds hold (a plant with
    # its own constraints stays where the solver puts it, as the nudge leaves it).
    extra = carried_plants(ctx, items, skip_constrained=True)
    require_carried_children_unlocked(ctx, items, moved=set(items))
    moved = [*items, *extra]
    require_not_fixed(ctx, moved, "move_objects")
    scope = component_ids(ctx, moved)
    if scope:
        require_outside_groups(ctx, scope, "move_objects")

    canvas = ctx.scene.canvas_rect
    clampable = [scene_frame_tuple(i) for i in moved if not isinstance(i, BackgroundImageItem)]
    clamped_dx, clamped_dy = clamp_delta_within_canvas(
        clampable, float(dx), float(dy), canvas.width(), canvas.height()
    )
    eps = GEOMETRY_ROUNDTRIP_EPS_CM
    if abs(clamped_dx) <= eps and abs(clamped_dy) <= eps:
        if abs(dx) <= eps and abs(dy) <= eps:
            raise OperationRefused(
                "no_offset", "dx and dy are both 0; pass a non-zero offset in centimetres."
            )
        raise OperationRefused(
            "at_edge",
            "The objects (with anything they carry) are already at the canvas edge; the "
            "requested move was clamped to no displacement. Nothing to change.",
        )
    command = move_command(
        [(item, QPointF(clamped_dx, clamped_dy)) for item in [*moved, *riders]],
        delta_frame="scene",
        uniform=True,
    )
    followers: list[Any] = []
    if scope:
        command, followers = plan_constrained(
            ctx, command, pinned={uid for item in moved if (uid := item_uuid(item))},
            scope=scope, tool="move_objects",
        )
    before = centres(ctx, unique([*moved, *followers]))
    ctx.command_manager.execute(command)
    return {
        "action": "move_objects",
        "undo_description": command.english_description,
        "item_ids": _id_strings(items),
        "children_moved": len(extra),
        "moved_objects": moved_objects(ctx, before, translated=moved),
    }


# ------------------------------------------------------------------------ delete


@operation(domain="selection", effect="plan_write", gate="write_token")
def delete_objects(
    ctx: OpContext, *, item_ids: list[str], contained_plants: str = "keep"
) -> dict[str, Any]:
    """Delete several objects, their linked roof ridges and constraints, as ONE step (#817).

    The body is ``objects.delete_items``, the same one the Delete key runs.
    ``contained_plants`` is the answer to the GUI's "Delete Bed" question: ``"keep"`` (the
    default) detaches the plants of a deleted bed, container or trellis and leaves them
    in the plan; ``"delete"`` deletes them too. Undo restores the objects, the links and
    every constraint together.
    """
    from open_garden_planner.ui.canvas.items.group_item import selection_tree

    delete_plants = delete_contained_plants_answer(contained_plants)
    items = resolve_targets(ctx, item_ids, tool="delete_objects", include_curves=True)
    ridges = [ridge for item in items for ridge in linked_roof_ridge(item)]
    try:
        require_unique_items(ctx, [*items, *ridges], action="delete_objects")
    except ValueError as exc:
        raise OperationRefused("duplicate_uuid", str(exc)) from exc
    target_ids = {item_uuid(candidate) for candidate in [*items, *ridges]}

    outcome = delete_items(ctx, items, delete_contained_plants=delete_plants)
    # A completion receipt, as delete_object's: every target UUID is gone from the document.
    remaining = [c for c in document_items(ctx) if item_uuid(c) in target_ids]
    if remaining or outcome.command is None:
        raise RuntimeError(
            "delete_objects left a live document object with a target UUID; "
            "the operation was not reported as successful."
        )
    removed = [m for m in selection_tree(outcome.deleted) if item_uuid(m) is not None]
    return {
        "action": "delete_objects",
        "undo_description": outcome.command.english_description,
        "item_ids": _id_strings(items),
        "deleted_count": len(removed),
        "constraints_removed": len(outcome.constraints),
    }
