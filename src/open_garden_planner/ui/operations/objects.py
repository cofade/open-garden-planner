"""Object operations (US-D2.0/D2.1/D2.5, #338, #813): create, move, delete, arrange.

``create_object`` builds the item with the file loader's own factory and runs the
same orchestration as the GUI's gallery drop; the move bodies share child
propagation, the canvas clamp and bed-membership reconciliation; ``arrange_object``
goes through ``ui.canvas.arrange.build_arrange_command``, the seam every arrange
surface shares. Each write is one undo step.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, cast

from open_garden_planner.core.operations import operation
from open_garden_planner.ui.operations.resolve import (
    clamp_items_to_canvas,
    creation_target_layer,
    document_items,
    item_center,
    item_constraints,
    item_uuid,
    linked_roof_ridge,
    require_unconstrained,
    require_unique_items,
    resolve_item,
)

if TYPE_CHECKING:
    from open_garden_planner.core.commands import Command
    from open_garden_planner.ui.operations.context import OpContext


@operation(domain="objects", effect="plan_write", gate="write_token")
def create_object(
    ctx: OpContext,
    *,
    object_type: str,
    x: float | None,
    y: float | None,
    width: float | None,
    height: float | None,
    radius: float | None,
    name: str | None,
    species: str | None,
    points: list[list[float]] | None = None,
    text: str | None = None,
    box_dx: float | None = None,
    box_dy: float | None = None,
) -> dict[str, Any]:
    """Create one supported object — one undoable step (US-D2.1/D2.5).

    Mirrors the GUI's own creation orchestration, not merely
    ``CreateItemCommand``. The gallery-drop path in ``CanvasView`` does five
    things in order, and skipping any of them ships a subtly broken object:
    build the item, apply the species, auto-populate its species metadata
    from the bundled DB (so the plant-detail panel and US-12.10d
    soil-mismatch warnings light up without a manual "Suchen"), stamp
    the plan date as planting date (US-E8/F4 — OUTSIDE the species guard,
    so a placeholder that gains a species later is not left permanently
    undated, which would break the growth model), and assign the active
    layer. While a camera tour moves the clock, the stamp is the OWNER's
    held date, not the frame being rendered (issue #730, ``_agent_plan_date``).

    The item itself is built by ``_deserialize_item_core`` — the file
    loader's own factory — so an agent-created object is constructed by
    exactly the code path a loaded one is.

    Bed membership needs no work here: ``CreateItemCommand.execute`` already
    calls ``_auto_parent_plant``, which links a plant to the smallest bed
    containing it (and ``undo`` calls ``_detach_from_parent``). So the link
    is established *inside* the single create step — unlike ``move_object``,
    which must reconcile explicitly because ``MoveItemsCommand`` has no such
    hook. This is therefore ALWAYS exactly one undo step. The resulting
    parent, if any, is reported back as ``new_parent_bed_id``.

    Refuses (raises) rather than guessing: an unsupported type, a dimension
    that doesn't fit the type's shape, a non-finite or non-positive extent
    (all in the Qt-free ``creates`` module), or a locked active layer — the
    GUI can't draw onto a locked layer either.
    """

    from open_garden_planner.core.agent import creates
    from open_garden_planner.core.commands import CreateItemCommand, CreateItemsCommand
    from open_garden_planner.core.growth_model import stamp_default_planting_date

    if species and not creates.is_plant_type_name(object_type):
        # The only silent-ignore an otherwise loud tool would have had.
        raise ValueError(
            f"{object_type} is not a plant, so it cannot take a species "
            f"({species!r}). Drop the 'species' argument, or create a "
            "TREE/SHRUB/PERENNIAL instead."
        )

    canvas_rect = ctx.scene.canvas_rect
    spec = creates.build_create_dict(
        object_type=object_type,
        x=x,
        y=y,
        canvas_width_cm=canvas_rect.width(),
        canvas_height_cm=canvas_rect.height(),
        width=width,
        height=height,
        radius=radius,
        name=name,
        points=points,
        text=text,
        box_dx=box_dx,
        box_dy=box_dy,
    )

    active_layer = creation_target_layer(ctx)
    if active_layer is not None:
        spec["layer_id"] = str(active_layer.id)

    item = ctx.project_manager._deserialize_item_core(spec)
    if item is None:
        raise ValueError(f"Could not build a {object_type} from those parameters.")

    if creates.is_plant_type_name(object_type):
        if species:
            from open_garden_planner.services.bundled_species_db import (
                populate_item_species_metadata,
            )

            cast(Any, item).plant_species = species
            populate_item_species_metadata(item, species)
        # US-E8: every new plant is dated, species or not (see docstring).
        stamp_default_planting_date(cast(Any, item).metadata, ctx.plan_date())

    linked_items: list[Any] = []
    from open_garden_planner.core.roof_style import is_ridge_bearing_kind

    if is_ridge_bearing_kind(object_type):  # HOUSE, GREENHOUSE (#768)
        from open_garden_planner.ui.canvas.roof_ridge_link import (
            build_linked_ridge,
        )

        # One construction path with the polygon tool and a type change:
        # `build_linked_ridge` computes the canonical geometry in the item's
        # local frame, maps it through the item's transform and links both
        # metadata ends. CreateItemsCommand still makes the building and its
        # ridge one atomic undo step.
        ridge = build_linked_ridge(item, getattr(item, "layer_id", None))
        if ridge is None:
            raise ValueError(f"Could not build the {object_type} roof ridge.")
        linked_items.append(ridge)

    items = [item, *linked_items]
    # Clamp the whole creation group onto the canvas (issue #380). The GUI
    # clamps every object it draws; before this an agent could create one
    # entirely off-plan and it became invisible and unselectable. `creates`
    # stays Qt-free — the clamp is applied here, where the live bounding
    # rects are available, and uses the same shared math the GUI drag path
    # does (core/canvas_bounds).
    clamp_items_to_canvas(ctx, items)

    if linked_items:
        create_cmd: Command = CreateItemsCommand(ctx.scene, items, "objects")
    else:
        create_cmd = CreateItemCommand(ctx.scene, item)
    ctx.command_manager.execute(create_cmd)

    # Read back whatever _auto_parent_plant established inside the command.
    # (See _agent_creation_target_layer for what creation validates; the
    # shape/size/position half lives in the Qt-free agent_api.creates.)
    parent_bed_id = getattr(item, "parent_bed_id", None)

    cx, cy = item_center(ctx, item)
    return {
        "item_id": str(cast(Any, item).item_id),
        "action": "create",
        "undo_description": create_cmd.description,
        "x": cx,
        "y": cy,
        # False by definition for create: the link (if any) happened inside
        # the one create step, not as a separate second one.
        "bed_membership_changed": False,
        "new_parent_bed_id": str(parent_bed_id) if parent_bed_id else None,
        "linked_items_created": len(linked_items),
    }


@operation(domain="objects", effect="plan_write", gate="write_token")
def move_object(ctx: OpContext, *, item_id: str, dx: float, dy: float) -> dict[str, Any]:
    """Main-thread body of ``move_object`` (US-D2.0)."""
    from PyQt6.QtCore import QPointF

    item = resolve_item(ctx, item_id)
    return apply_object_move(
        ctx,
        item,
        item_id,
        QPointF(float(dx), float(dy)),
        action="move",
    )


@operation(domain="objects", effect="plan_write", gate="write_token")
def set_object_position(ctx: OpContext, *, item_id: str, x: float, y: float) -> dict[str, Any]:
    """Main-thread body of ``set_object_position`` (US-D2.6)."""

    from PyQt6.QtCore import QPointF

    from open_garden_planner.core.agent import edits
    from open_garden_planner.ui.canvas.geometry_apply import (
        GEOMETRY_ROUNDTRIP_EPS_CM,
    )

    canvas = ctx.scene.canvas_rect
    target_x, target_y = edits.validate_scene_point(
        x,
        y,
        canvas_width_cm=canvas.width(),
        canvas_height_cm=canvas.height(),
    )
    item = resolve_item(ctx, item_id)
    require_unique_items(ctx, [item], action="set_object_position")
    current_x, current_y = item_center(ctx, item)
    delta = QPointF(target_x - current_x, target_y - current_y)
    item_deltas = move_item_deltas(ctx, item, delta)
    preflight_object_move(ctx, item_deltas, item_id, "set_object_position")
    if math.hypot(target_x - current_x, target_y - current_y) <= (
        GEOMETRY_ROUNDTRIP_EPS_CM
    ):
        raise ValueError(
            f"{item_id} is already centred at ({current_x:g}, {current_y:g}); "
            "nothing to change."
        )
    return apply_object_move(
        ctx,
        item,
        item_id,
        delta,
        action="set_position",
        item_deltas=item_deltas,
    )


def preflight_object_move(
    ctx: OpContext,
    item_deltas: list[tuple[Any, Any]],
    item_id: str,
    tool_name: str,
) -> None:
    """Refuse the complete move graph before any command can be executed."""
    for constrained_item, _ in item_deltas:
        constrained_id = getattr(constrained_item, "item_id", None)
        subject_id = str(constrained_id) if constrained_id is not None else item_id
        require_unconstrained(
            ctx,
            constrained_item,
            subject_id,
            tool_name,
        )


def apply_object_move(
    ctx: OpContext,
    item: Any,
    item_id: str,
    delta: Any,
    *,
    action: str,
    item_deltas: list[tuple[Any, Any]] | None = None,
) -> dict[str, Any]:
    """Apply the complete GUI move orchestration for one resolved item.

    ``move_object`` and ``set_object_position`` differ only in how they
    derive ``delta``. Both therefore share child propagation, constraint
    preflight, command selection, and bed-membership reconciliation. A plant
    crossing a bed boundary runs as one CompoundCommand (move + link);
    every move is one undo step (issue #635).
    """
    from open_garden_planner.core.commands import AlignItemsCommand, MoveItemsCommand

    if item_deltas is None:
        item_deltas = move_item_deltas(ctx, item, delta)
        constraint_tool_name = (
            "set_object_position" if action == "set_position" else "move_object"
        )
        preflight_object_move(
            ctx,
            item_deltas, item_id, constraint_tool_name
        )

    # Clamp the move so the whole group stays on the canvas (issue #380) —
    # the GUI clamps drags and nudges; the agent path did not, so it could
    # push an object entirely off-plan in one call. Shared math with the GUI
    # (core/canvas_bounds). Background images are exempt, as in the GUI.
    from PyQt6.QtCore import QPointF as _QPointF

    from open_garden_planner.core.canvas_bounds import clamp_delta_within_canvas
    from open_garden_planner.ui.canvas.items import BackgroundImageItem

    canvas = ctx.scene.canvas_rect
    clampable_rects = [
        (
            moved_item.sceneBoundingRect().left(),
            moved_item.sceneBoundingRect().top(),
            moved_item.sceneBoundingRect().right(),
            moved_item.sceneBoundingRect().bottom(),
        )
        for moved_item, _ in item_deltas
        if not isinstance(moved_item, BackgroundImageItem)
    ]
    clamped_dx, clamped_dy = clamp_delta_within_canvas(
        clampable_rects,
        delta.x(),
        delta.y(),
        canvas.width(),
        canvas.height(),
    )
    # A NON-ZERO requested move that the clamp erases entirely is a no-op, not
    # a move. Without this it still executed a MoveItemsCommand that changed
    # nothing but pushed a dead undo step — a Ctrl+Z that visibly does nothing
    # (issue #380 review). Refuse instead, matching the existing unclamped
    # no-op guard in _do_agent_set_object_position, so the stack stays
    # untouched.
    #
    # A requested delta that is ALREADY zero is deliberately left alone: it is
    # a legal call that re-reads and returns the current centre (an existing
    # test relies on `move_object(0, 0)` reporting the read-layer centre for a
    # badge-bearing plant). Only a request the clamp *canceled* is refused.
    from open_garden_planner.ui.canvas.geometry_apply import (
        GEOMETRY_ROUNDTRIP_EPS_CM,
    )

    requested_was_nonzero = (
        abs(delta.x()) > GEOMETRY_ROUNDTRIP_EPS_CM
        or abs(delta.y()) > GEOMETRY_ROUNDTRIP_EPS_CM
    )
    clamp_erased_the_move = (
        abs(clamped_dx) <= GEOMETRY_ROUNDTRIP_EPS_CM
        and abs(clamped_dy) <= GEOMETRY_ROUNDTRIP_EPS_CM
    )
    if requested_was_nonzero and clamp_erased_the_move:
        raise ValueError(
            f"{item_id} (with anything it carries) is already at the canvas "
            "edge; the requested move was clamped to no displacement. "
            "Nothing to change."
        )
    if clamped_dx != delta.x() or clamped_dy != delta.y():
        item_deltas = [
            (moved_item, _QPointF(clamped_dx, clamped_dy))
            for moved_item, _ in item_deltas
        ]
        delta = _QPointF(clamped_dx, clamped_dy)

    reparented, new_parent_bed_id, link_cmd = (
        reconcile_bed_membership_command(ctx, item, delta=delta)
    )

    if len(item_deltas) == 1:
        move_cmd: Command = MoveItemsCommand([item], delta)
    else:
        from PyQt6.QtCore import QCoreApplication

        move_cmd = AlignItemsCommand(
            item_deltas,
            QCoreApplication.translate("Commands", "Move item"),
            delta_frame="scene",
        )
    if link_cmd is not None:
        from open_garden_planner.core.commands import CompoundCommand

        final_cmd: Command = CompoundCommand([move_cmd, link_cmd], move_cmd.description)
    else:
        final_cmd = move_cmd
    ctx.command_manager.execute(final_cmd)
    cx, cy = item_center(ctx, item)
    return {
        "item_id": item_id,
        "action": action,
        "undo_description": final_cmd.description,
        "x": cx,
        "y": cy,
        "children_moved": len(item_deltas) - 1,
        "bed_membership_changed": reparented,
        "new_parent_bed_id": new_parent_bed_id,
    }


def move_item_deltas(ctx: OpContext, item: Any, delta: Any) -> list[tuple[Any, Any]]:
    """``(item, delta)`` pairs for one move: the item plus every contained
    plant, uniformly offset — the release-time equivalent of
    ``CanvasView._propagate_bed_children_during_drag``. A plain plant/shape
    with no children returns just itself.

    Keep constrained children in this proposed payload: preflight must
    refuse the whole agent operation if any child has a constraint.
    Filtering before preflight would silently relax that safety contract.
    """
    from open_garden_planner.core.object_types import is_plant_parent_type
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    item_deltas: list[tuple[Any, Any]] = [(item, delta)]
    if isinstance(item, GardenItemMixin) and is_plant_parent_type(item.object_type):
        for child_id in item.child_item_ids:
            child = ctx.scene.find_item_by_id(child_id)
            if child is not None:
                item_deltas.append((child, delta))
    return item_deltas


def reconcile_bed_membership_command(
    ctx: OpContext,
    item: Any,
    *,
    delta: Any | None = None,
) -> tuple[bool, str | None, Command | None]:
    """Evaluate bed membership for a plant item, returning (changed, new_parent_id, command).

    The command is NOT executed here. If delta is given, membership is evaluated
    at the target position (item centre + delta); otherwise at the item's current position.
    """
    from open_garden_planner.core.commands import SetParentBedCommand
    from open_garden_planner.core.plant_renderer import is_plant_type
    from open_garden_planner.ui.canvas.footprints import bed_membership_point
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    if not isinstance(item, GardenItemMixin) or not is_plant_type(item.object_type):
        return False, None, None

    plant_center = bed_membership_point(item)
    if delta is not None:
        plant_center = plant_center + delta

    current_parent_id = item.parent_bed_id
    new_bed = ctx.scene.find_smallest_bed_containing(plant_center)
    new_parent_id = (
        new_bed.item_id
        if new_bed is not None and isinstance(new_bed, GardenItemMixin)
        else None
    )
    if new_parent_id == current_parent_id:
        return False, None, None

    cmd = SetParentBedCommand(
        ctx.scene, cast(Any, item), current_parent_id, new_parent_id
    )
    return True, str(new_parent_id) if new_parent_id is not None else None, cmd


@operation(domain="objects", effect="plan_write", gate="write_token")
def delete_object(ctx: OpContext, *, item_id: str) -> dict[str, Any]:
    """Main-thread body of ``delete_object``.

    Mirrors ``CanvasView._delete_selected_items``, not just
    ``DeleteItemsCommand`` in isolation: that method also (a) removes any
    constraint referencing the deleted item — left alone, the constraint
    graph would keep a dangling reference to a UUID no longer in the
    scene — and (b) deletes a HOUSE's linked roof ridge (a
    metadata-``ridge_item_id`` association, not a Qt-child or bed
    relationship), which would otherwise be orphaned. Contained plants are
    detached (not deleted) by ``DeleteItemsCommand`` itself, matching the
    GUI's "Keep plants" choice — the only sensible default for a
    single-object programmatic delete, which can't prompt.
    """
    from open_garden_planner.core.commands import (
        CompoundCommand,
        DeleteItemsCommand,
        DeleteJournalNoteCommand,
        RemoveConstraintCommand,
    )
    from open_garden_planner.ui.canvas.items.group_item import selection_tree
    from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem

    item = resolve_item(ctx, item_id)
    linked_ridge = linked_roof_ridge(item)
    targets = [item, *linked_ridge]
    require_unique_items(ctx, targets)
    target_ids = {
        item_uuid(candidate) for candidate in targets
    }

    all_members = selection_tree([item, *linked_ridge])
    # A group's children can own constraints too; the GUI delete walks the
    # same subtree, so the two receipts cannot disagree (round-7 review P1).
    constraints: list[Any] = []
    for member in all_members:
        if getattr(member, "item_id", None) is None:
            continue
        for constraint in item_constraints(ctx, member):
            if constraint not in constraints:
                constraints.append(constraint)
    for constraint in constraints:
        ctx.command_manager.execute(
            RemoveConstraintCommand(ctx.scene.constraint_graph, constraint)
        )

    # A group containing journal pins must prune their note records in the same
    # undo step as the items themselves (issue #740), matching CanvasView.
    note_commands: list[Any] = []
    for member in all_members:
        if isinstance(member, JournalPinItem):
            note_commands.append(
                DeleteJournalNoteCommand(
                    ctx.project_manager,
                    ctx.scene,
                    member,
                    remove_pin=member.parentItem() is None,
                )
            )

    cmd: Any = DeleteItemsCommand(ctx.scene, targets)
    if note_commands:
        cmd = CompoundCommand([cmd, *note_commands])
    ctx.command_manager.execute(cmd)
    # The response is a completion receipt, not merely a command queued on
    # the main thread.  Check every serialized UUID, not just the Python
    # wrappers we passed to DeleteItemsCommand: a cross-class duplicate
    # could otherwise survive and make a successful reply a lie.
    remaining = [
        candidate
        for candidate in document_items(ctx)
        if item_uuid(candidate) in target_ids
    ]
    if remaining:
        raise RuntimeError(
            "delete_object left a live document object with a target UUID; "
            "the operation was not reported as successful."
        )
    return {
        "item_id": item_id,
        "action": "delete",
        "undo_description": cmd.description,
        "linked_items_deleted": len(linked_ridge),
        "constraints_removed": len(constraints),
    }


@operation(domain="objects", effect="plan_write", gate="write_token")
def arrange_object(ctx: OpContext, *, item_id: str, action: str) -> dict[str, Any]:
    """Main-thread body of ``arrange_object`` — one undoable step (#338).

    Routes through ``ui.canvas.arrange.build_arrange_command`` — the ONE
    apply seam every arrange surface shares (Edit menu, context menu,
    Properties panel buttons, and this tool). That seam already carries a
    bed's contained plants along as one block and clamps a plant so it can
    never sit below its own bed; duplicating that logic here instead of
    calling the seam would be exactly the kind of second implementation
    the seam exists to prevent (see ``ui/canvas/arrange.py``'s docstring).

    ``_resolve_agent_item`` supplies the shared group-member / journal-pin
    / locked-layer refusals. On top of those, this refuses (raises)
    whenever the arrange gesture would be a no-op: already at the
    front/back of the layer, or no overlapping object to step past for
    bring_forward/send_backward — mirroring the ``set_parent_bed``
    no-op precedent rather than silently reporting success for nothing.
    """
    from open_garden_planner.core.stacking import ArrangeMode, ArrangeOutcome
    from open_garden_planner.ui.canvas.arrange import build_arrange_command

    try:
        mode = ArrangeMode(action)
    except ValueError as exc:
        allowed = ", ".join(m.value for m in ArrangeMode)
        raise ValueError(
            f"{action!r} is not a valid arrange action; must be one of "
            f"{allowed}."
        ) from exc

    item = resolve_item(ctx, item_id)

    cmd, outcome = build_arrange_command(ctx.scene, [item], mode)
    if cmd is None:
        messages = {
            ArrangeOutcome.ALREADY_AT_FRONT: (
                f"{item_id} is already at the front of its layer; "
                "nothing to change."
            ),
            ArrangeOutcome.ALREADY_AT_BACK: (
                f"{item_id} is already at the back of its layer; "
                "nothing to change."
            ),
            ArrangeOutcome.NO_OVERLAP_ABOVE: (
                f"{item_id} has no overlapping object in front of it in "
                "its layer; nothing to change."
            ),
            ArrangeOutcome.NO_OVERLAP_BELOW: (
                f"{item_id} has no overlapping object behind it in its "
                "layer; nothing to change."
            ),
            ArrangeOutcome.NOTHING_SELECTED: (
                f"{item_id} is not on an arrangeable layer; nothing to "
                "change."
            ),
        }
        raise ValueError(messages[outcome])

    ctx.command_manager.execute(cmd)

    cx, cy = item_center(ctx, item)
    # Reuse the EXACT same derivation the read tools (get_object/
    # list_objects) use for ObjectRef.stack_index, instead of a second,
    # independent one over the live scene -- the two could otherwise
    # silently drift apart (issue #338 review round 2, P1-3). See
    # agent_api.queries.get_object / _stack_indices.
    from open_garden_planner.core.agent import queries

    snapshot = ctx.project_manager.snapshot_dict(
        ctx.scene, as_of_date=ctx.plan_date())
    detail = queries.get_object(snapshot, item_id)
    stack_index = cast(Any, detail).stack_index if detail is not None else None
    return {
        "item_id": item_id,
        "action": "arrange",
        "undo_description": cmd.description,
        "x": cx,
        "y": cy,
        "stack_index": stack_index,
    }
