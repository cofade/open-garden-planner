"""Object operations (US-D2.0/D2.1/D2.5, #338, #813): create, move, delete, arrange.

``create_object`` builds the item with the file loader's own factory and runs the
same orchestration as the GUI's gallery drop; the move bodies share child
propagation, the canvas clamp and bed-membership reconciliation; ``arrange_object``
goes through ``ui.canvas.arrange.build_arrange_command``, the seam every arrange
surface shares. Each write is one undo step.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, cast

from open_garden_planner.core.operations import OperationRefused, operation
from open_garden_planner.ui.operations.resolve import (
    clamp_items_to_canvas,
    creation_target_layer,
    document_items,
    item_center,
    item_constraints,
    item_is_locked,
    item_uuid,
    linked_roof_ridge,
    object_type_name,
    require_unique_items,
    resolve_item,
)

if TYPE_CHECKING:
    from open_garden_planner.core.commands import Command
    from open_garden_planner.ui.operations.context import OpContext


@operation(domain="objects", effect="read", gate="open")
def list_creatable_types(ctx: OpContext) -> list[dict[str, Any]]:
    """Every object type ``create_object`` accepts or refuses, with its contract.

    A read of the static, Qt-free roster in ``core.agent.creates``; it touches
    neither the plan nor ``ctx``. It is an operation all the same, so the tool runs
    through the dispatcher like every other tool (ADR-084 #813 addendum).
    """
    del ctx
    from open_garden_planner.core.agent.creates import (
        list_creatable_types as creatable_roster,
    )

    return creatable_roster()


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
    gallery_category: str | None = None,
    item_type: str | None = None,
    snap_contexts: list[Any] | None = None,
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
    held date, not the frame being rendered (issue #730, ``OpContext.plan_date``).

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

    ``snap_contexts`` is the drawing tools' own reach and no tool passes it: the
    ``SnapCandidate | None`` list a PolylineTool collected while drawing, one entry
    per vertex. With it, the constraints those snaps emitted ride in the create
    step's ONE undo step (#1259) instead of following it as extra stack entries. It
    is listed in ``core.operations.GUI_ONLY_KWARGS`` (#1176 P1-10), so G4 refuses a
    tool that passes it and the sibling test
    `tests/unit/test_agent_parity_tools.py::test_no_tool_passes_the_polyline_only_snap_contexts`
    guards heuristics too.

    ``gallery_category`` and ``item_type`` are the drawing tools' own reach (#1258):
    the gallery category a CircleTool picked and the tool's undo label ("rectangle",
    "circle", "ellipse", "polygon", "polyline"). No tool passes either; both are
    listed in ``GUI_ONLY_KWARGS``. ``gallery_category`` is the GUI-only name so it
    cannot be confused with ``place_plant``'s agent-facing ``plant_category``.
    Every shape drawing tool commits through this operation (#1258), with the
    house's ridge and a plant's auto-assigned permaculture layer inside the one step.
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
        if gallery_category:
            from open_garden_planner.core.plant_renderer import PlantCategory

            try:
                category = PlantCategory[gallery_category.upper()]
            except KeyError as error:
                raise ValueError(
                    f"Unknown gallery_category {gallery_category!r}."
                ) from error
            cast(Any, item).plant_category = category
        if species:
            from open_garden_planner.services.bundled_species_db import (
                populate_item_species_metadata,
            )

            cast(Any, item).plant_species = species
            populate_item_species_metadata(item, species)
        # US-E8: every new plant is dated, species or not (see docstring).
        stamp_default_planting_date(cast(Any, item).metadata, ctx.plan_date())
        # A plant the GUI draws may auto-assign to its permaculture layer; the same
        # rule as build_plant, so routing CircleTool through create_object keeps it
        # (#1258, pinned by test_permaculture_manual_regressions).
        from open_garden_planner.core.permaculture_commands import placement_layer

        layer = placement_layer(
            ctx.scene,
            cast(Any, item).metadata.get("plant_species", {}),
            bool(getattr(ctx.view, "auto_assign_permaculture_layers", False)),
        )
        if layer is not None:
            cast(Any, item).layer_id = layer.id

    linked_items: list[Any] = []
    from open_garden_planner.core.roof_style import is_ridge_bearing_kind

    if is_ridge_bearing_kind(object_type):  # HOUSE, GARAGE_SHED, TOOL_SHED, GREENHOUSE (#768, #1318)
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
    #
    # A DRAWN polyline is NOT clamped (#1259). The clamp moves `item.pos()`, which
    # drags every scene vertex with it: a fence snapped to the canvas edge jumped
    # 8.17 cm inward and violated the POINT_ON_EDGE constraint the same gesture had
    # just emitted (measured on `6c3381f`, in SCENE coordinates - the local `points`
    # never move, which is why the first measurement of this missed it). Master's
    # `PolylineTool` never clamped either, so skipping it here preserves that.
    if snap_contexts is None:
        clamp_items_to_canvas(ctx, items)

    constraints: list[Any] = []
    if snap_contexts is not None:
        # #1259: a drawn polyline and the constraints its snaps emitted are ONE
        # gesture, so they are ONE undo step. `commands_for_polyline` builds the
        # AddConstraintCommands without running them; the create runs first, the
        # constraints after it, and the compound undoes in reverse.
        from open_garden_planner.core.auto_constraint import commands_for_polyline

        constraints = commands_for_polyline(ctx.view, item, snap_contexts)

    if linked_items:
        create_cmd: Command = CreateItemsCommand(ctx.scene, items, "objects")
    elif snap_contexts is not None:
        # The same Edit > Undo label `CanvasView.add_item(item, "polyline")` gave it
        # before the tool ran through this operation.
        create_cmd = CreateItemCommand(ctx.scene, item, item_type or "polyline")
    else:
        create_cmd = CreateItemCommand(ctx.scene, item, item_type or "item")
    if constraints:
        from open_garden_planner.core.commands import CompoundCommand

        create_cmd = CompoundCommand(
            [create_cmd, *constraints],
            create_cmd.description,
            english_description=create_cmd.english_description,
        )
    ctx.command_manager.execute(create_cmd)
    if constraints:
        view = ctx.view
        if hasattr(view, "update_dimension_lines"):
            # The snapped geometry already satisfies every emitted constraint; a
            # solve here would only risk moving geometry off the undo stack.
            view.update_dimension_lines()

    # Read back whatever _auto_parent_plant established inside the command.
    # (See resolve.creation_target_layer for what creation validates; the
    # shape/size/position half lives in the Qt-free core.agent.creates.)
    parent_bed_id = getattr(item, "parent_bed_id", None)

    cx, cy = item_center(ctx, item)
    return {
        "item_id": str(cast(Any, item).item_id),
        "action": "create",
        "undo_description": create_cmd.english_description,
        "x": cx,
        "y": cy,
        # False by definition for create: the link (if any) happened inside
        # the one create step, not as a separate second one.
        "bed_membership_changed": False,
        "new_parent_bed_id": str(parent_bed_id) if parent_bed_id else None,
        "linked_items_created": len(linked_items),
    }


@operation(domain="objects", effect="plan_write", gate="write_token")
def move_object(
    ctx: OpContext,
    *,
    item_id: str,
    dx: float,
    dy: float,
    clamp_to_canvas: bool = True,
) -> dict[str, Any]:
    """Main-thread body of ``move_object`` (US-D2.0).

    ``clamp_to_canvas=False`` is the drill-down drag's own reach (#1256): a member
    inside a rotated group can have a scene bounding box partly past the canvas edge
    and its scene delta must still be applied as asked. It is listed in
    ``core.operations.GUI_ONLY_KWARGS`` (#1176 P1-10), so G4 refuses a tool that
    passes it, and guarded by
    ``test_no_tool_passes_the_panel_only_resize_keyword``'s sibling test.
    """
    from PyQt6.QtCore import QPointF

    item = resolve_item(
        ctx, item_id, allow_journal_pin=True, allow_group_member=True, include_curves=True
    )
    return apply_object_move(
        ctx,
        item,
        item_id,
        QPointF(float(dx), float(dy)),
        action="move",
        clamp_to_canvas=clamp_to_canvas,
    )


#: Every refusal code ``set_object_position`` (and the shared move helpers it calls)
#: can raise; the GUI maps the ones it can reach and ``test_gui_refusal_messages`` pins it.
SET_OBJECT_POSITION_CODES = frozenset({
    "bad_frame", "invalid_position", "unchanged", "fixed", "carries_locked",
    "constrained_group_member", "constraint_unverifiable", "constraints_unsatisfiable",
    "constraint_broken", "invalid_id", "unknown_object", "group_member", "journal_pin",
    "locked_layer", "duplicate_uuid",
})


@operation(domain="objects", effect="plan_write", gate="write_token")
def set_object_position(
    ctx: OpContext,
    *,
    item_id: str,
    x: float,
    y: float,
    frame: str = "center",
) -> dict[str, Any]:
    """Main-thread body of ``set_object_position`` (US-D2.6).

    ``frame="center"`` places the object's centre at scene ``(x, y)`` (the agent's
    tool). ``frame="geometric_top_left"`` is the Properties panel's Position field:
    it places the top-left corner of the geometric frame (CAD bottom-left) at
    scene ``(x, y)``, moving with the same shared body as a drag or move_object —
    carrying a bed's plants, relinking a plant and solving constraints in one step
    (#1255).
    """

    from PyQt6.QtCore import QPointF

    from open_garden_planner.core.agent import edits
    from open_garden_planner.ui.canvas.geometry_apply import (
        GEOMETRY_ROUNDTRIP_EPS_CM,
    )

    if frame not in ("center", "geometric_top_left"):
        raise OperationRefused(
            "bad_frame",
            f"frame must be 'center' or 'geometric_top_left', not {frame!r}. "
            "Nothing was changed.",
        )
    canvas = ctx.scene.canvas_rect
    item = resolve_item(
        ctx, item_id, allow_journal_pin=True, allow_group_member=True, include_curves=True
    )
    require_unique_items(ctx, [item], action="set_object_position")
    if frame == "center":
        target_x, target_y = edits.validate_scene_point(
            x,
            y,
            canvas_width_cm=canvas.width(),
            canvas_height_cm=canvas.height(),
        )
        current_x, current_y = item_center(ctx, item)
        dx, dy = target_x - current_x, target_y - current_y
    else:
        # The panel's Position field edits the geometric frame's top-left in scene
        # coordinates; move the same shared path by the scene delta that lands it
        # there (clamped below by apply_object_move, as the panel always did).
        if not (isinstance(x, (int, float)) and isinstance(y, (int, float))):
            raise OperationRefused(
                "invalid_position", "x and y must be finite numbers. Nothing was changed."
            )
        from open_garden_planner.core.item_geometry import scene_frame_rect

        if not (math.isfinite(float(x)) and math.isfinite(float(y))):
            raise OperationRefused(
                "invalid_position", "x and y must be finite numbers. Nothing was changed."
            )
        old_left, old_top = scene_frame_rect(item).topLeft().x(), scene_frame_rect(item).topLeft().y()
        dx, dy = float(x) - old_left, float(y) - old_top
    delta = QPointF(dx, dy)
    item_deltas = move_item_deltas(ctx, item, delta)
    preflight_object_move(ctx, item_deltas, item_id, "set_object_position")
    if math.hypot(dx, dy) <= GEOMETRY_ROUNDTRIP_EPS_CM:
        if frame == "center":
            raise ValueError(
                f"{item_id} is already centred at ({current_x:g}, {current_y:g}); "
                "nothing to change."
            )
        raise OperationRefused(
            "unchanged", f"{item_id} is already at that position; nothing to change."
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
) -> set[Any]:
    """Refuse a move the GUI would not make, before any command runs (#825).

    Returns the constraint component the move must solve (empty when nothing moved is
    constrained). A constrained object moves as the arrow-key nudge moves it: held
    still while its partners follow (``constrained.plan_constrained``). Refused: a
    FIXED object (the nudge skips it, the Properties panel refuses it), a constraint
    that reaches into a group, and a group member when the member or any group around
    it is constrained (``drill_down_movement_reason``, FR-DRILL-02).
    """
    from open_garden_planner.ui.canvas.items.group_item import constrained_in_group_frame
    from open_garden_planner.ui.operations.constrained import (
        component_ids,
        require_not_fixed,
        require_outside_groups,
    )

    items = [moved for moved, _ in item_deltas]
    graph = ctx.scene.constraint_graph
    if any(constrained_in_group_frame(graph, moved) for moved in items):
        raise OperationRefused(
            "constrained_group_member",
            f"{item_id} is a member of a group, and it or a group around it takes part in "
            f"a geometric constraint, so {tool_name} cannot move it, as the app cannot "
            "move a focused member then. Remove the constraint with remove_constraints, "
            "or move the whole group instead.",
        )
    require_not_fixed(ctx, items, tool_name)
    scope = component_ids(ctx, items)
    if scope:
        require_outside_groups(ctx, scope, tool_name)
    return scope


def apply_object_move(
    ctx: OpContext,
    item: Any,
    item_id: str,
    delta: Any,
    *,
    action: str,
    item_deltas: list[tuple[Any, Any]] | None = None,
    clamp_to_canvas: bool = True,
) -> dict[str, Any]:
    """Apply the complete GUI move orchestration for one resolved item.

    ``move_object`` and ``set_object_position`` differ only in how they
    derive ``delta``. Both therefore share child propagation, constraint
    preflight, command selection, and bed-membership reconciliation. A plant
    crossing a bed boundary runs as one CompoundCommand (move + link);
    every move is one undo step (issue #635).
    """
    tool_name = "set_object_position" if action == "set_position" else "move_object"
    if item_deltas is None:
        item_deltas = move_item_deltas(ctx, item, delta)
    scope = preflight_object_move(ctx, item_deltas, item_id, tool_name)

    # Clamp the move so the whole group stays on the canvas (issue #380) —
    # the GUI clamps drags and nudges; the agent path did not, so it could
    # push an object entirely off-plan in one call. Shared math with the GUI
    # (core/canvas_bounds). Background images are exempt, as in the GUI.
    from PyQt6.QtCore import QPointF as _QPointF

    from open_garden_planner.core.canvas_bounds import clamp_delta_within_canvas
    from open_garden_planner.ui.canvas.items import BackgroundImageItem

    canvas = ctx.scene.canvas_rect
    clampable_rects = [
        clamp_frame(moved_item)
        for moved_item, _ in item_deltas
        if not isinstance(moved_item, BackgroundImageItem)
    ]
    clamped_dx, clamped_dy = (
        clamp_delta_within_canvas(
            clampable_rects,
            delta.x(),
            delta.y(),
            canvas.width(),
            canvas.height(),
        )
        if clamp_to_canvas
        else (delta.x(), delta.y())
    )
    # A NON-ZERO requested move that the clamp erases entirely is a no-op, not
    # a move. Without this it still executed a MoveItemsCommand that changed
    # nothing but pushed a dead undo step — a Ctrl+Z that visibly does nothing
    # (issue #380 review). Refuse instead, matching the existing unclamped
    # no-op guard in set_object_position, so the stack stays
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

    from PyQt6.QtCore import QCoreApplication

    from open_garden_planner.ui.operations.constrained import (
        centres,
        moved_objects,
        plan_constrained,
        unique,
    )

    final_cmd = move_command(
        item_deltas,
        delta_frame="scene",
        uniform=len(item_deltas) == 1,
        description=QCoreApplication.translate("Commands", "Move item"),
        english_description="Move item",
        links=[link_cmd] if link_cmd is not None else [],
    )
    moved_items = [moved for moved, _ in item_deltas]
    followers: list[Any] = []
    if scope:
        # The arrow-key nudge's rule: the moved objects are held still, their partners
        # follow, and the move and the partners' moves are one undo step (#825).
        pinned = {uid for moved in moved_items if (uid := item_uuid(moved)) is not None}
        final_cmd, followers = plan_constrained(
            ctx, final_cmd, pinned=pinned, scope=scope, tool=tool_name
        )
    before = centres(ctx, unique([*moved_items, *followers]))
    ctx.command_manager.execute(final_cmd)
    rows = moved_objects(ctx, before, translated=moved_items)
    # The moved object's row is the first; its new centre is the result's x/y.
    cx, cy = rows[0]["new_x"], rows[0]["new_y"]
    return {
        "item_id": item_id,
        "action": action,
        "undo_description": final_cmd.english_description,
        "x": cx,
        "y": cy,
        "children_moved": len(item_deltas) - 1,
        "bed_membership_changed": reparented,
        "new_parent_bed_id": new_parent_bed_id,
        "moved_objects": rows,
    }


def clamp_frame(item: Any) -> tuple[float, float, float, float]:
    """The scene rectangle the canvas clamp keeps inside the plan for ``item``.

    A journal pin is a point: its tip, ``pos()``. Its bounding rect is in screen pixels
    (it ignores transformations), so the frame every other object uses would be wrong."""
    from open_garden_planner.core.item_geometry import scene_frame_tuple
    from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem

    if isinstance(item, JournalPinItem):
        return (item.pos().x(), item.pos().y(), item.pos().x(), item.pos().y())
    return scene_frame_tuple(item)


def move_item_deltas(ctx: OpContext, item: Any, delta: Any) -> list[tuple[Any, Any]]:
    """``(item, delta)`` pairs for one move: the item plus every contained
    plant, uniformly offset — the release-time equivalent of
    ``CanvasView._propagate_bed_children_during_drag``. A plain plant/shape
    with no children returns just itself.

    A plant with constraints of its own is left out, as the arrow-key nudge and
    the drag leave it (``bed_child_has_constraints``): the solver places it, when
    it is in the moved objects' component (#825; before #825 it was kept so that
    the agent's preflight refused the whole move).
    """
    from open_garden_planner.core.object_types import is_plant_parent_type
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    item_deltas: list[tuple[Any, Any]] = [(item, delta)]
    # A group can HOLD the bed: MoveItemsCommand's expand_with_bed_children walks
    # into groups, so the preflight must too (#1174 review P0).
    require_carried_children_unlocked(ctx, [item], moved={item})
    if isinstance(item, GardenItemMixin) and is_plant_parent_type(item.object_type):
        for child in contained_plants(ctx.scene, item, moved={item}, skip_constrained=True):
            item_deltas.append((child, delta))
    return item_deltas


def contained_plants(
    scene: Any, parent: Any, *, moved: set[Any], skip_constrained: bool
) -> Iterator[Any]:
    """The linked plants that follow a moved bed, container or trellis (#813).

    The ONE answer the drag, the arrow-key nudge and the agent's moves share. A
    plant a Qt ancestor already carries (a group move) is left out, or it would move
    twice (#1001's review). ``skip_constrained``: the GUI leaves a plant with its own
    constraints where the solver puts it (``bed_child_has_constraints``); the agent
    keeps it, so its preflight refuses the whole move instead. A generator: each
    child is tested against ``moved`` as the caller has grown it so far, as the loops
    it replaced did.
    """
    from open_garden_planner.core.commands import (
        bed_child_has_constraints,
        carried_by_moved_item,
    )

    for child_id in parent.child_item_ids:
        child = scene.find_item_by_id(child_id)
        if child is None or carried_by_moved_item(child, moved):
            continue
        if skip_constrained and bed_child_has_constraints(scene, child_id):
            continue
        yield child


def _child_lock_message(
    ctx: OpContext, parent: Any, child: Any, *, verb: str, advice: str
) -> str:
    """The sentence that names the parent, the child and the locked layer (#1174)."""
    layer_id = getattr(child, "layer_id", None)
    layer = ctx.scene.get_layer_by_id(layer_id) if layer_id is not None else None
    layer_name = getattr(layer, "name", "")
    parent_name = getattr(parent, "name", "") or object_type_name(parent)
    child_name = getattr(child, "name", "") or object_type_name(child)
    return (
        f"Cannot {verb} {parent_name}: it holds {child_name} on the locked layer "
        f"{layer_name!r}. {advice}"
    )


def require_carried_children_unlocked(
    ctx: OpContext,
    parents: Sequence[Any],
    *,
    moved: set[Any],
    skip_constrained: bool = True,
) -> None:
    """Refuse a move that would carry a child on a locked layer (#1174, option A).

    The one rule ``move_object``, ``set_object_position``, ``move_objects`` and the
    canvas's mouse drag share: moving a bed, container or trellis carries the plants it
    holds, and the lock protects them too. Refused before any command runs, with
    ``carries_locked`` naming the plant and the layer. ``moved`` and
    ``skip_constrained`` are :func:`contained_plants`' own: a child a listed ancestor
    already carries (a group move) and a child with its own constraints are not carried.
    """
    from open_garden_planner.core.commands import iter_plant_parents

    for parent in iter_plant_parents(list(parents)):
        for child in contained_plants(
            ctx.scene, parent, moved=moved, skip_constrained=skip_constrained
        ):
            if item_is_locked(ctx, child):
                raise OperationRefused(
                    "carries_locked",
                    _child_lock_message(
                        ctx, parent, child, verb="move", advice="Unlock the layer first."
                    ),
                )


def require_deleted_children_unlocked(
    ctx: OpContext, items: Sequence[Any], selected_ids: set[Any]
) -> None:
    """Refuse a delete-with-plants that would remove a plant on a locked layer (#1174).

    ``items`` is the delete's selection, ``selected_ids`` the ids already listed (those
    were resolved and are not on a locked layer). The "keep" answer never reaches this:
    it detaches the plants and leaves them in the plan, which the lock permits.
    """
    from open_garden_planner.core.commands import iter_plant_parents

    for parent in iter_plant_parents(list(items)):
        if not parent.has_children:
            continue
        for child_id in parent.child_item_ids:
            if child_id in selected_ids:
                continue
            child = ctx.scene.find_item_by_id(child_id)
            if child is not None and item_is_locked(ctx, child):
                raise OperationRefused(
                    "contains_locked",
                    _child_lock_message(
                        ctx,
                        parent,
                        child,
                        verb="delete",
                        advice="Unlock the layer first, or choose to keep the plants.",
                    ),
                )


def bed_link_change(
    scene: Any, item: Any, *, delta: Any | None = None, context: Any | None = None
) -> tuple[Any, Any] | None:
    """The bed link a plant's position asks for: ``(old_parent_id, new_parent_id)`` (#813).

    The ONE re-link decision of a move, shared by the GUI drag (asked where the drag
    left the plant) and the agent's moves (asked at the target: the plant's link
    point plus ``delta``). The point is ``bed_membership_point`` (the standing point
    since #443), so the link agrees with where the sun study and the 3D scene stand
    the plant. ``None`` for a non-plant or when the link would not change.
    ``context``: one ``scene.plant_link_context()`` for a loop of decisions (a drag
    release over a selection), so the scene is walked once, not once per plant.
    """
    from open_garden_planner.core.plant_renderer import is_plant_type
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    if not isinstance(item, GardenItemMixin) or not is_plant_type(item.object_type):
        return None

    current_parent_id = item.parent_bed_id
    # The one decision every command's reconcile asks too: smallest wins, an exact tie
    # keeps the current bed, so an equal bed over the plant (a mirror or array copy)
    # does not take it on the next nudge.
    new_parent_id = scene.plant_link_target(
        item, current_parent_id, context=context, delta=delta
    )
    if new_parent_id == current_parent_id:
        return None
    return current_parent_id, new_parent_id


def bed_link_command(
    scene: Any, item: Any, *, delta: Any | None = None, context: Any | None = None
) -> Command | None:
    """:func:`bed_link_change` as a ``SetParentBedCommand`` - NOT run; ``None`` if no change."""
    from open_garden_planner.core.commands import SetParentBedCommand

    change = bed_link_change(scene, item, delta=delta, context=context)
    if change is None:
        return None
    return SetParentBedCommand(scene, cast(Any, item), *change)


def move_command(
    item_deltas: list[tuple[Any, Any]],
    *,
    delta_frame: Literal["scene", "local"],
    uniform: bool,
    description: str | None = None,
    english_description: str | None = None,
    links: Sequence[Command] = (),
    vertex_moves: Sequence[tuple[Any, int, Any, Any]] = (),
    rotations: Sequence[tuple[Any, float, float, Any]] = (),
    rotation_children: Sequence[tuple[Any, Any, Any, float, float]] | None = None,
    exclude_children: set[int] | None = None,
) -> Command:
    """ONE undo step for a move: the command the drag, the nudge and the agent build.

    ``uniform``: every item moves by the same delta and nothing else rides along, so
    a ``MoveItemsCommand`` says it; otherwise an ``AlignItemsCommand`` carries each
    item's own delta under ``description``. Bed-link commands decided for the same
    gesture (``bed_link_command``) ride in one ``CompoundCommand`` named after the
    move, so the first Ctrl+Z does not undo only the link (#627). The same
    step records the drag solver's local vertex corrections (#826) and rigid rotations
    (#1317). ``item_deltas`` may be empty when rotations/vertex moves/links are the
    whole edit (a solver-rotated item that stayed at its start position).
    ``delta_frame`` names the frame of the deltas: ``scene`` (a scene displacement) or
    ``local`` (parent-relative, PF-CAN-70).
    """
    from open_garden_planner.core.commands import (
        AlignItemsCommand,
        CompoundCommand,
        MoveItemsCommand,
        MultiRotationCommand,
        MultiVertexMoveCommand,
    )

    parts: list[Command] = []
    if item_deltas:
        if uniform:
            parts.append(
                MoveItemsCommand(
                    [item for item, _delta in item_deltas],
                    item_deltas[0][1],
                    delta_frame=delta_frame,
                    exclude_children=exclude_children,
                )
            )
        else:
            parts.append(
                AlignItemsCommand(
                    item_deltas,
                    description,
                    english_description=english_description,
                    delta_frame=delta_frame,
                    exclude_children=exclude_children,
                )
            )
    if rotations or rotation_children:
        parts.append(
            MultiRotationCommand(
                list(rotations),
                children=list(rotation_children) if rotation_children is not None else None,
            )
        )
    if vertex_moves:
        parts.append(MultiVertexMoveCommand(list(vertex_moves)))
    parts.extend(links)
    if not parts:
        return AlignItemsCommand(
            [],
            description,
            english_description=english_description,
            delta_frame=delta_frame,
        )
    if len(parts) == 1:
        return parts[0]
    command = parts[0]
    return CompoundCommand(
        parts,
        description if not item_deltas and description is not None else command.description,
        english_description=(
            english_description
            if not item_deltas and english_description is not None
            else command.english_description
        ),
    )


def execute_combined(
    ctx: OpContext,
    commands: Sequence[Command],
    *,
    description: str | None = None,
    english_description: str | None = None,
) -> None:
    """Run several commands as ONE undo step: the lone one itself, else a ``CompoundCommand``."""
    from open_garden_planner.core.commands import CompoundCommand

    command = commands[0]
    if len(commands) > 1:
        command = CompoundCommand(
            list(commands),
            description if description is not None else command.description,
            english_description=(
                english_description
                if english_description is not None
                else command.english_description
            ),
        )
    ctx.command_manager.execute(command)


def reconcile_bed_membership_command(
    ctx: OpContext,
    item: Any,
    *,
    delta: Any | None = None,
) -> tuple[bool, str | None, Command | None]:
    """Evaluate bed membership for a plant item, returning (changed, new_parent_id, command).

    The command is NOT executed here. If delta is given, membership is evaluated
    at the target position (item centre + delta); otherwise at the item's current
    position. The decision is :func:`bed_link_change`'s, the one the GUI drag asks.
    """
    change = bed_link_change(ctx.scene, item, delta=delta)
    if change is None:
        return False, None, None
    cmd = bed_link_command(ctx.scene, item, delta=delta)
    if cmd is None:
        return False, None, None
    new_parent_id = change[1]
    return True, str(new_parent_id) if new_parent_id is not None else None, cmd


@dataclass(frozen=True)
class DeleteOutcome:
    """What :func:`delete_items` removed, in its ONE undo step.

    Attributes:
        command: The one command that ran: the bare ``DeleteItemsCommand`` when
            nothing else rides with it, else a ``CompoundCommand`` named after the
            delete. ``None`` when there was nothing to delete.
        deleted: The items ``DeleteItemsCommand`` removed (the selection, the plants
            it took along, the linked roof ridges; top-level journal pins go through
            their note command instead).
        ridges: The linked roof ridges it added to the selection.
        constraints: Every constraint it removed (each item's subtree is walked).
        pins: The journal pins whose notes it pruned.
    """

    command: Command | None
    deleted: list[Any]
    ridges: list[Any]
    constraints: list[Any]
    pins: list[Any]


#: The answers to the GUI's "Delete Bed" question ("Keep plants", "Delete bed and
#: plants"), as ``delete_objects`` (#817) and ``cut_objects`` (#832) take them.
CONTAINED_PLANT_ANSWERS = ("keep", "delete")


def delete_contained_plants_answer(contained_plants: str) -> bool:
    """``delete_items``' ``delete_contained_plants`` for a tool's ``contained_plants``.

    One reading of the answer for every tool whose body is :func:`delete_items`.

    Raises:
        OperationRefused: ``bad_contained_plants`` for anything but ``"keep"``/``"delete"``.
    """
    if contained_plants not in CONTAINED_PLANT_ANSWERS:
        raise OperationRefused(
            "bad_contained_plants",
            f"contained_plants must be 'keep' or 'delete', not {contained_plants!r}.",
        )
    return contained_plants == "delete"


def delete_items(
    ctx: OpContext,
    items: list[Any],
    *,
    delete_contained_plants: bool = False,
    note_commands: Callable[[list[Any]], list[Command]] | None = None,
) -> DeleteOutcome:
    """Delete ``items`` as ONE undo step: the body the GUI delete and ``delete_object`` share.

    One Ctrl+Z restores every item, its contained plants' links, its linked roof
    ridges, every constraint that referenced any of them (with their original ids)
    and every journal note it pruned (ADR-084, the owner's decision of 2026-11-09:
    before #813 each constraint removal was an undo step of its own).

    The caller decides who may be deleted (the agent refuses a locked layer, a group
    member and a journal pin; the GUI deletes its selection). This decides what goes
    WITH them:

    * ``delete_contained_plants``: the answer to the GUI's question "The selected
      bed(s) contain plants" - ``True`` is "Delete bed and plants", ``False`` is
      "Keep plants" (``DeleteItemsCommand`` detaches them and re-links them on undo);
    * a HOUSE's (or greenhouse's) linked roof ridge, walking a group's subtree, so a
      grouped house does not leave its ridge behind; the validated lookup never
      takes another house's ridge;
    * every constraint on any item of the deleted subtrees, removed first inside the
      same step, so the graph keeps no anchor to a UUID no longer in the scene;
    * the note record of every journal pin in the subtrees (issue #740). The commands
      come from ``note_commands`` (the view passes the app's factory) or, without
      one, are built from ``ctx.project_manager``.

    Commands copy state when they are constructed, so they are built here in the
    order they run, immediately before the one ``execute``.
    """
    from open_garden_planner.core.commands import (
        CompoundCommand,
        DeleteItemsCommand,
        DeleteJournalNoteCommand,
        RemoveConstraintCommand,
        iter_plant_parents,
    )
    from open_garden_planner.ui.canvas.items.group_item import selection_tree
    from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem
    from open_garden_planner.ui.canvas.roof_ridge_link import linked_ridges_under

    scene = ctx.scene
    selected = list(items)
    selected_ids = {item_uuid(item) for item in selected} - {None}

    if delete_contained_plants:
        require_deleted_children_unlocked(ctx, selected, selected_ids)
        for parent in iter_plant_parents(list(selected)):
            if not parent.has_children:
                continue
            for child_id in parent.child_item_ids:
                if child_id in selected_ids:
                    continue
                child = scene.find_item_by_id(child_id)
                if child is not None:
                    selected.append(child)
                    selected_ids.add(child_id)

    ridges: list[Any] = []
    for root in list(selected):
        # A group's HOUSE is a child, not a selected sibling: walk the tree or
        # deleting the group leaves the ridge behind.
        for ridge in linked_ridges_under(root):
            ridge_id = item_uuid(ridge)
            if ridge_id not in selected_ids:
                selected.append(ridge)
                ridges.append(ridge)
                selected_ids.add(ridge_id)

    # A group's child can own a constraint the top-level selection no longer
    # names (round-7 review P1): walk every subtree.
    tree = selection_tree(selected)
    constraints: list[Any] = []
    for member in tree:
        if getattr(member, "item_id", None) is None:
            continue
        for constraint in item_constraints(ctx, member):
            if constraint not in constraints:
                constraints.append(constraint)

    pins = [member for member in tree if isinstance(member, JournalPinItem)]
    deleted = [item for item in selected if not isinstance(item, JournalPinItem)]

    # Built in the order they run: constraints first (their items must still be
    # in the scene), then the delete, then the notes. The graph is read from the
    # scene now: opening a plan replaces it.
    graph = scene.constraint_graph
    # The graph finds an item's constraints through a set, whose order changes from run
    # to run. Newest first, so that the undo (which re-adds in reverse) puts them back in
    # the graph's own order and one undo restores the plan exactly.
    position = {cid: n for n, cid in enumerate(graph.constraints)}
    constraints.sort(key=lambda c: position.get(c.constraint_id, len(position)), reverse=True)
    commands: list[Command] = [RemoveConstraintCommand(graph, c) for c in constraints]
    delete_command: Command | None = DeleteItemsCommand(scene, deleted) if deleted else None
    if delete_command is not None:
        commands.append(delete_command)
    if pins:
        if note_commands is not None:
            commands.extend(note_commands(pins))
        else:
            commands.extend(
                DeleteJournalNoteCommand(
                    ctx.project_manager, scene, pin, remove_pin=pin.parentItem() is None
                )
                for pin in pins
            )

    command: Command | None
    if not commands:
        command = None
    elif len(commands) == 1:
        command = commands[0]
    else:
        command = CompoundCommand(
            commands,
            delete_command.description if delete_command is not None else None,
            english_description=delete_command.english_description if delete_command is not None else None,
        )
    if command is not None:
        ctx.command_manager.execute(command)
    return DeleteOutcome(command=command, deleted=deleted, ridges=ridges,
                         constraints=constraints, pins=pins)


@operation(domain="objects", effect="plan_write", gate="write_token")
def delete_object(
    ctx: OpContext, *, item_id: str, delete_contained_plants: bool = False
) -> dict[str, Any]:
    """Delete one object, its linked roof ridge and its constraints, as ONE undo step.

    The body is :func:`delete_items`, the same one the GUI's Delete key runs, so the
    two cannot drift. Before it: the agent's refusals (``resolve_item``: a group
    member, a journal pin, a locked layer) and the duplicate-UUID guard over the
    object and its ridge. ``delete_contained_plants`` is the answer the GUI asks in a
    dialog; the default is "Keep plants" (contained plants are detached, not
    deleted), the only sensible default for a programmatic delete that cannot ask.
    """
    item = resolve_item(ctx, item_id, include_curves=True)
    targets = [item, *linked_roof_ridge(item)]
    require_unique_items(ctx, targets)
    target_ids = {item_uuid(candidate) for candidate in targets}

    outcome = delete_items(ctx, [item], delete_contained_plants=delete_contained_plants)
    # The response is a completion receipt, not merely a command queued on
    # the main thread.  Check every serialized UUID, not just the Python
    # wrappers we passed to DeleteItemsCommand: a cross-class duplicate
    # could otherwise survive and make a successful reply a lie.
    remaining = [
        candidate
        for candidate in document_items(ctx)
        if item_uuid(candidate) in target_ids
    ]
    if remaining or outcome.command is None:
        raise RuntimeError(
            "delete_object left a live document object with a target UUID; "
            "the operation was not reported as successful."
        )
    return {
        "item_id": item_id,
        "action": "delete",
        "undo_description": outcome.command.english_description,
        "linked_items_deleted": len(outcome.ridges),
        "constraints_removed": len(outcome.constraints),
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
    from open_garden_planner.ui.canvas.items.construction_item import (
        ConstructionCircleItem,
        ConstructionLineItem,
    )

    try:
        mode = ArrangeMode(action)
    except ValueError as exc:
        allowed = ", ".join(m.value for m in ArrangeMode)
        raise ValueError(
            f"{action!r} is not a valid arrange action; must be one of "
            f"{allowed}."
        ) from exc

    item = resolve_item(ctx, item_id, include_curves=True)
    if isinstance(item, (ConstructionLineItem, ConstructionCircleItem)):
        raise ValueError(
            f"{item_id} is a {object_type_name(item)}. Construction helpers carry no layer "
            "to arrange within. Use move_object to change its position."
        )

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
                f"{item_id} is not on an arrangeable layer; nothing to change."
            ),
        }
        raise ValueError(messages[outcome])

    ctx.command_manager.execute(cmd)

    cx, cy = item_center(ctx, item)
    # Reuse the EXACT same derivation the read tools (get_object/
    # list_objects) use for ObjectRef.stack_index, instead of a second,
    # independent one over the live scene -- the two could otherwise
    # silently drift apart (issue #338 review round 2, P1-3). See
    # core.agent.queries.get_object / _stack_indices.
    from open_garden_planner.core.agent import queries

    snapshot = ctx.project_manager.snapshot_dict(
        ctx.scene, as_of_date=ctx.plan_date())
    detail = queries.get_object(snapshot, item_id)
    stack_index = cast(Any, detail).stack_index if detail is not None else None
    return {
        "item_id": item_id,
        "action": "arrange",
        "undo_description": cmd.english_description,
        "x": cx,
        "y": cy,
        "stack_index": stack_index,
    }


_PLACE_PLANT_TYPES = ("TREE", "SHRUB", "PERENNIAL")


@operation(domain="objects", effect="plan_write", gate="write_token")
def place_plant(
    ctx: OpContext,
    *,
    x: float,
    y: float,
    object_type: str = "PERENNIAL",
    species: str | None = None,
    diameter_cm: float | None = None,
    plant_category: str | None = None,
    species_record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Place a single plant at (``x``, ``y``) in ONE undo step (#1179, ADR-084).

    Shared canonical path for gallery drops, Plant Lists drops and the ``place_plant``
    MCP tool. ``species_record`` is GUI-only (``core.operations.GUI_ONLY_KWARGS``).
    """
    import math

    from PyQt6.QtCore import QPointF

    from open_garden_planner.core.commands import CreateItemCommand
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.core.plant_renderer import PlantCategory
    from open_garden_planner.core.plant_sizing import species_drop_diameter_cm
    from open_garden_planner.services.bundled_species_db import lookup_species
    from open_garden_planner.ui.plant_creation import build_plant

    if not isinstance(x, (int, float)) or isinstance(x, bool) or not math.isfinite(x):
        raise OperationRefused("invalid_position", "x must be a finite number in scene cm.")
    if not isinstance(y, (int, float)) or isinstance(y, bool) or not math.isfinite(y):
        raise OperationRefused("invalid_position", "y must be a finite number in scene cm.")
    if not isinstance(object_type, str) or object_type.upper() not in _PLACE_PLANT_TYPES:
        raise OperationRefused(
            "invalid_type",
            f"object_type must be one of {', '.join(_PLACE_PLANT_TYPES)}, not {object_type!r}.",
        )
    obj_type = ObjectType[object_type.upper()]

    rect = ctx.scene.canvas_rect
    if not rect.contains(QPointF(float(x), float(y))):
        raise OperationRefused(
            "outside_plan",
            f"({x}, {y}) is outside the plan bounds "
            f"(0..{rect.width():.0f} cm x 0..{rect.height():.0f} cm).",
        )

    cat_enum: PlantCategory | None = None
    if plant_category is not None:
        if not isinstance(plant_category, str):
            raise OperationRefused("invalid_category", "plant_category must be a PlantCategory name.")
        try:
            cat_enum = PlantCategory[plant_category.upper()]
        except KeyError:
            raise OperationRefused(
                "invalid_category",
                f"Unknown plant_category {plant_category!r}.",
            ) from None

    if diameter_cm is not None and (
        not isinstance(diameter_cm, (int, float))
        or isinstance(diameter_cm, bool)
        or not math.isfinite(diameter_cm)
        or diameter_cm <= 0
        or diameter_cm > 5000
    ):
        raise OperationRefused(
            "invalid_diameter",
            "diameter_cm must be a positive finite number up to 5000 cm.",
        )

    active_layer = getattr(ctx.scene, "active_layer", None)
    if active_layer is not None and getattr(active_layer, "locked", False):
        raise OperationRefused(
            "locked_layer",
            f"Active layer {active_layer.name!r} is locked; unlock it or choose another layer.",
        )

    resolved_species_dict: dict[str, Any] | None = (
        dict(species_record) if isinstance(species_record, dict) else None
    )
    raw_species_name = species if isinstance(species, str) else ""
    lookup_name = raw_species_name.strip()
    if resolved_species_dict is None and lookup_name:
        found = lookup_species(lookup_name)
        if found is not None:
            resolved_species_dict = dict(found)
    resolved_species_name = raw_species_name
    if not raw_species_name and resolved_species_dict is not None:
        resolved_species_name = str(
            resolved_species_dict.get("common_name")
            or resolved_species_dict.get("scientific_name")
            or ""
        )

    final_diameter = (
        float(diameter_cm)
        if diameter_cm is not None
        else float(species_drop_diameter_cm(resolved_species_dict, obj_type.name))
    )

    auto_assign = bool(getattr(ctx.view, "auto_assign_permaculture_layers", False))
    item = build_plant(
        ctx.scene,
        QPointF(float(x), float(y)),
        obj_type,
        final_diameter / 2.0,
        species_name=resolved_species_name,
        plant_category=cat_enum,
        species_dict=resolved_species_dict,
        auto_assign=auto_assign,
    )
    cmd = CreateItemCommand(ctx.scene, item)
    ctx.command_manager.execute(cmd)

    parent_bed_id = getattr(item, "parent_bed_id", None)
    cx, cy = item_center(ctx, item)
    return {
        "item_id": str(item.item_id),
        "action": "create",
        "undo_description": cmd.english_description,
        "x": cx,
        "y": cy,
        "bed_membership_changed": False,
        "new_parent_bed_id": str(parent_bed_id) if parent_bed_id else None,
        "linked_items_created": 0,
    }
