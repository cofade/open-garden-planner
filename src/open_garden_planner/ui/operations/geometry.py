"""Geometry operations (US-D2.2/D2.6, #813): the bodies behind the CAD tools.

Resize and rotate go through ``ui.canvas.geometry_apply``, the apply path the
Properties panel and every drag-release handler share; the vertex writes build their
commands there too. Each write is one undo step. Since #825 resize, rotate and the
vertex writes accept a constrained object under the GUI's rules
(``ui.operations.constrained``; ADR-036 addendum of #825), and resize and rotate accept
a member of a group (the drill-down, FR-DRILL-02); ``set_curve_geometry`` still refuses
a constrained curve.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from open_garden_planner.core.object_properties import indefinite_article
from open_garden_planner.core.operations import OperationRefused, operation
from open_garden_planner.ui.operations.resolve import (
    item_center,
    item_constraints,
    object_type_name,
    require_unconstrained,
    require_unique_items,
    resolve_item,
    resolve_read_item,
)

if TYPE_CHECKING:
    from open_garden_planner.core.commands import Command
    from open_garden_planner.ui.operations.context import OpContext


@operation(domain="geometry", effect="read", gate="open")
def get_geometry(ctx: OpContext, *, item_id: str) -> dict[str, Any]:
    """Main-thread body of the unauthenticated ``get_geometry`` read."""
    from open_garden_planner.ui.canvas.geometry_inspect import describe_geometry

    item = resolve_read_item(ctx, item_id, include_curves=True, allow_group_member=True)
    require_unique_items(ctx, [item], action="get_geometry")
    center = item_center(ctx, item)
    constraints = item_constraints(ctx, item)
    return describe_geometry(
        item,
        center=center,
        constraints=constraints,
    )


def _panel_resize_command(
    item: Any,
    *,
    width: float | None,
    height: float | None,
    radius: float | None,
) -> tuple[dict[str, Any], dict[str, Any], Command]:
    """Build the Properties panel's numeric-entry resize command (#1255).

    The panel keeps its long-standing anchor policy: round items hold their centre,
    rectangles and ellipses grow from their local origin. This helper is shared with
    ``resize_object(panel_edit=True)`` so the panel's numeric fields and the agent's
    tool run the same geometry and command code.
    """
    import math

    from open_garden_planner.core.commands import ResizeItemCommand
    from open_garden_planner.ui.canvas.geometry_apply import (
        apply_rect_like_geometry,
        build_circle_resize,
        build_rect_resize,
        is_round_like,
    )

    if is_round_like(item):
        diameter = (radius * 2.0) if radius is not None else width
        if diameter is None or not math.isfinite(diameter) or diameter <= 0:
            raise ValueError("a round item needs a positive diameter")
        old_geometry, new_geometry = build_circle_resize(item, diameter)
    else:
        current = item.rect()
        new_width = current.width() if width is None else width
        new_height = current.height() if height is None else height
        if not (
            math.isfinite(new_width)
            and math.isfinite(new_height)
            and new_width > 0
            and new_height > 0
        ):
            raise ValueError("a box item needs positive width and height")
        old_geometry, new_geometry = build_rect_resize(item, new_width, new_height)
    command = ResizeItemCommand(
        item, old_geometry, new_geometry, apply_rect_like_geometry
    )
    return old_geometry, new_geometry, command


def _finish_panel_resize(
    item: Any,
    new_geometry: dict[str, Any],
    command: Command,
    *,
    command_manager: Any,
    scene: Any,
    solve: bool,
) -> None:
    """Apply the panel's live resize and register its one step (#1255)."""
    from open_garden_planner.ui.canvas.geometry_apply import apply_rect_like_geometry

    apply_rect_like_geometry(item, new_geometry)
    if scene is None:
        if command_manager is not None:
            command_manager.register_applied(command)
        return
    if solve:
        from open_garden_planner.ui.operations.constrained import (
            register_live_edit_with_solve,
        )

        register_live_edit_with_solve(command_manager, scene, item, command)
    elif command_manager is not None:
        command_manager.register_applied(command)
    update = getattr(scene, "update", None)
    if callable(update):
        update()


def resize_detached_item(
    item: Any,
    *,
    width: float | None,
    height: float | None,
    radius: float | None,
    command_manager: Any = None,
) -> None:
    """Resize a loose panel item (not in a plan scene) through the shared builder.

    The Properties panel tests and a panel built on its own can show an item in no
    scene; there is no operation context to resolve it through, so the same builders
    and ``ResizeItemCommand`` the operation uses run directly (#1255).
    """
    _old, new_geometry, command = _panel_resize_command(
        item, width=width, height=height, radius=radius
    )
    _finish_panel_resize(
        item,
        new_geometry,
        command,
        command_manager=command_manager,
        scene=None,
        solve=False,
    )


@operation(domain="geometry", effect="plan_write", gate="write_token")
def resize_object(
    ctx: OpContext,
    *,
    item_id: str,
    width: float | None,
    height: float | None,
    radius: float | None,
    panel_edit: bool = False,
) -> dict[str, Any]:
    """Main-thread body of ``resize_object`` — one undoable step (US-D2.2).

    Goes through ``ui.canvas.geometry_apply``, the canonical apply path the
    properties panel's numeric-entry branches and each item's drag-release
    handler now share. That extraction is the load-bearing half of this
    story: before it, every caller carried its own ``apply_func`` closure
    and the copies had already drifted (the panel's never re-pinned
    ``transformOriginPoint``, so a rotated item jumped — see section 11.4).
    A third copy for the agent would have been a third chance to drift.

    ``panel_edit`` is the Properties panel's own reach (#1255): it keeps the panel's
    live-edit semantics (top-left anchoring for boxes, the looser constrained path and
    its single-step live solve). It is deliberately not in ``GUI_ONLY_KWARGS`` (
    adding a keyword there needs the owner's allow-list label, #1177 P2 #5), so the
    guard is
    ``tests/unit/test_agent_parity_tools.py::test_no_tool_passes_the_panel_only_resize_keyword``.
    The panel path's result reports ``moved_objects: []``: the live-constraint solve
    rides in the registered step and the panel does not consume a partner list, while
    the agent path reports every follower it moved.

    Anchor policy: **the object's scene centre is preserved**, for every
    type. ``create_object`` and every read tool speak in centres, so it is
    the only rule an agent can reason about without knowing an item's
    internal anchor — and it is achieved by passing ``keep_center=True`` to
    the shared builder, not by a second code path.

    Refuses (raises) rather than guessing: a vertex-backed object
    (polygon/polyline — US-D2.6's vertex tools own those), a dimension that
    doesn't fit the shape, a missing dimension, a non-finite/non-positive
    or implausible extent, and what the resize handle refuses on a
    constrained object (#825: ``require_constrained_edit``,
    ``require_resizable``). ``resolve_item`` supplies the shared
    journal-pin / locked-layer refusals; a group member is accepted.
    """
    from open_garden_planner.core.agent import edits
    from open_garden_planner.core.commands import ResizeItemCommand
    from open_garden_planner.ui.canvas.geometry_apply import (
        apply_rect_like_geometry,
        build_circle_resize,
        build_rect_resize,
        is_resizable_rect_like,
        is_round_like,
    )
    from open_garden_planner.ui.operations.constrained import (
        centres,
        moved_objects,
        unique,
    )


    item = resolve_item(ctx, item_id, allow_group_member=True, include_curves=True)
    if panel_edit:
        _old, new_geometry, command = _panel_resize_command(
            item, width=width, height=height, radius=radius
        )
        _finish_panel_resize(
            item,
            new_geometry,
            command,
            command_manager=ctx.command_manager,
            scene=ctx.scene,
            solve=True,
        )
        cx, cy = item_center(ctx, item)
        rect = item.rect()
        is_round = is_round_like(item)
        return {
            "item_id": item_id,
            "action": "resize",
            "undo_description": command.english_description,
            "x": cx,
            "y": cy,
            "width": None if is_round else rect.width(),
            "height": None if is_round else rect.height(),
            "radius": (rect.width() / 2.0) if is_round else None,
            "moved_objects": [],
        }
    type_name = object_type_name(item)
    from open_garden_planner.ui.canvas.items.construction_item import (
        ConstructionCircleItem,
    )

    # A permanent kind restriction must be named BEFORE the edit preflight: a locked
    # arc must hear that it cannot be resized at all, not "unlock it first" (#1131).
    if not is_resizable_rect_like(item) or isinstance(item, ConstructionCircleItem):
        # A polygon/polyline has a different geometry model; curves use set_curve_geometry;
        # a text label, construction helper or group has no width/height box at all (#1131).
        if type_name in ("arc", "bezier"):
            hint = "Curves (arc/bezier) are reshaped with set_curve_geometry."
        elif type_name in ("construction_line", "construction_circle"):
            hint = (
                "Construction helpers cannot be resized in place - move them with "
                "move_object/set_object_position, or replace them with delete_object and "
                "create_construction_line/create_construction_circle."
            )
        else:
            hint = (
                "Polygons can be scaled in one step with scale_polygon (or edited per vertex "
                "with get_geometry and set_vertex); polylines use set_vertex; "
                "a group is resized by addressing its members individually."
            )
        raise ValueError(
            f"{item_id} is {indefinite_article(type_name)} {type_name} (vertex-backed or "
            f"non-box geometry), which has no width/height box, so resize_object cannot "
            f"resize it. {hint}"
        )

    constrained = require_constrained_edit(ctx, item, item_id, "resize_object")
    if constrained:
        require_resizable(item, item_id)

    # Same predicate the builders use internally — see is_round_like.
    is_round = is_round_like(item)
    current_rect = item.rect()
    canvas_rect = ctx.scene.canvas_rect
    new_width, new_height = edits.validate_resize_request(
        object_type=type_name,
        is_round=is_round,
        current_width=current_rect.width(),
        current_height=current_rect.height(),
        canvas_width_cm=canvas_rect.width(),
        canvas_height_cm=canvas_rect.height(),
        width=width,
        height=height,
        radius=radius,
    )

    if is_round:
        old_geometry, new_geometry = build_circle_resize(
            item, new_width, keep_center=True
        )
    else:
        old_geometry, new_geometry = build_rect_resize(
            item, new_width, new_height, keep_center=True
        )

    partner_resizes = (
        equal_partner_resizes(ctx, item, old_geometry, new_geometry) if constrained else []
    )
    cmd: Command = ResizeItemCommand(
        item, old_geometry, new_geometry, apply_rect_like_geometry,
        partner_resizes=partner_resizes or None,
    )
    changed = [item, *(partner for partner, *_rest in partner_resizes)]
    followers: list[Any] = []
    if constrained:
        cmd, followers = solve_constrained_edit(ctx, cmd, changed, "resize_object")
    before = centres(ctx, unique([*changed, *followers]))
    ctx.command_manager.execute(cmd)

    cx, cy = item_center(ctx, item)
    return {
        "item_id": item_id,
        "action": "resize",
        "undo_description": cmd.english_description,
        "x": cx,
        "y": cy,
        "width": None if is_round else new_width,
        "height": None if is_round else new_height,
        "radius": (new_width / 2.0) if is_round else None,
        "moved_objects": moved_objects(ctx, before),
    }


_SCALE_POLYGON_ANCHORS = (
    "center",
    "top_left",
    "top_center",
    "top_right",
    "middle_left",
    "middle_right",
    "bottom_left",
    "bottom_center",
    "bottom_right",
)


@operation(domain="geometry", effect="plan_write", gate="write_token")
def scale_polygon(
    ctx: OpContext,
    *,
    item_id: str,
    new_width_cm: float | None = None,
    new_height_cm: float | None = None,
    anchor: str = "center",
) -> dict[str, Any]:
    """Scale a polygon's bounding box in ONE undo step (#1171, ADR-084).

    Pushes the same ``ResizeItemCommand`` with ``polygon_resize_apply`` that a
    GUI resize-handle drag registers in ``PolygonItem._on_resize_end``.
    """
    import math

    from open_garden_planner.core.commands import (
        CompoundCommand,
        ReconcileBedMembershipCommand,
        ResizeItemCommand,
    )
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.canvas.items.polygon_item import (
        PolygonItem,
        polygon_resize_apply,
    )
    from open_garden_planner.ui.canvas.items.resize_handle import MINIMUM_SIZE_CM
    from open_garden_planner.ui.operations.constrained import (
        centres,
        moved_objects,
        unique,
    )

    item = resolve_item(ctx, item_id, allow_group_member=True, include_curves=True)
    if not isinstance(item, PolygonItem):
        type_name = object_type_name(item)
        raise OperationRefused(
            "not_a_polygon",
            f"{item_id} is {indefinite_article(type_name)} {type_name}, not a polygon. "
            "Use resize_object for rectangles/circles or set_vertex for polylines.",
        )

    constrained = require_constrained_edit(ctx, item, item_id, "scale_polygon")
    if constrained:
        require_resizable(item, item_id)

    if not isinstance(anchor, str) or anchor not in _SCALE_POLYGON_ANCHORS:
        raise OperationRefused(
            "invalid_anchor",
            f"anchor must be one of {', '.join(_SCALE_POLYGON_ANCHORS)}, not {anchor!r}.",
        )
    if new_width_cm is None and new_height_cm is None:
        raise OperationRefused(
            "missing_dimension",
            "Pass at least one of new_width_cm or new_height_cm.",
        )

    init_poly = item.polygon()
    init_rect = init_poly.boundingRect()
    init_pos = item.pos()
    canvas_rect = ctx.scene.canvas_rect

    target_w = init_rect.width() if new_width_cm is None else new_width_cm
    target_h = init_rect.height() if new_height_cm is None else new_height_cm
    for label, val, limit in (
        ("new_width_cm", target_w, max(canvas_rect.width() * 2.0, 100_000.0)),
        ("new_height_cm", target_h, max(canvas_rect.height() * 2.0, 100_000.0)),
    ):
        if (
            not isinstance(val, (int, float))
            or isinstance(val, bool)
            or not math.isfinite(val)
            or val < MINIMUM_SIZE_CM
            or val > limit
        ):
            raise OperationRefused(
                "invalid_dimension",
                f"{label} must be between {MINIMUM_SIZE_CM:g} and {limit:g} cm.",
            )

    w = float(target_w)
    h = float(target_h)
    if abs(w - init_rect.width()) < 1e-6 and abs(h - init_rect.height()) < 1e-6:
        raise OperationRefused(
            "unchanged",
            f"Polygon {item_id} is already {w:.1f} x {h:.1f} cm; nothing to change.",
        )

    if anchor in ("top_right", "middle_right", "bottom_right"):
        pos_dx = init_rect.width() - w
    elif anchor in ("center", "top_center", "bottom_center"):
        pos_dx = (init_rect.width() - w) / 2.0
    else:
        pos_dx = 0.0

    if anchor in ("bottom_left", "bottom_center", "bottom_right"):
        pos_dy = init_rect.height() - h
    elif anchor in ("center", "middle_left", "middle_right"):
        pos_dy = (init_rect.height() - h) / 2.0
    else:
        pos_dy = 0.0

    rad = math.radians(item.rotation())
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    scene_pos_dx = pos_dx * cos_a - pos_dy * sin_a
    scene_pos_dy = pos_dx * sin_a + pos_dy * cos_a

    scale_x = w / init_rect.width() if init_rect.width() > 0 else 1.0
    scale_y = h / init_rect.height() if init_rect.height() > 0 else 1.0

    old_vertices = [
        {"x": init_poly.at(i).x(), "y": init_poly.at(i).y()}
        for i in range(init_poly.count())
    ]
    new_vertices = [
        {
            "x": init_rect.x() + (init_poly.at(i).x() - init_rect.x()) * scale_x,
            "y": init_rect.y() + (init_poly.at(i).y() - init_rect.y()) * scale_y,
        }
        for i in range(init_poly.count())
    ]
    old_geometry = {
        "vertices": old_vertices,
        "pos_x": init_pos.x(),
        "pos_y": init_pos.y(),
    }
    new_geometry = {
        "vertices": new_vertices,
        "pos_x": init_pos.x() + scene_pos_dx,
        "pos_y": init_pos.y() + scene_pos_dy,
    }

    resize_cmd = ResizeItemCommand(item, old_geometry, new_geometry, polygon_resize_apply)
    reconcile = ReconcileBedMembershipCommand(ctx.scene, focus_parents={item.item_id})
    final_cmd: Any = CompoundCommand([resize_cmd, reconcile])
    followers: list[Any] = []
    if constrained:
        final_cmd, followers = solve_constrained_edit(ctx, final_cmd, [item], "scale_polygon")
    before = centres(ctx, unique([item, *followers]))
    ctx.command_manager.execute(final_cmd)

    cx, cy = item_center(ctx, item)
    return {
        "item_id": item_id,
        "action": "resize",
        "undo_description": resize_cmd.english_description,
        "x": cx,
        "y": cy,
        "width": w,
        "height": h,
        "radius": None,
        "moved_objects": moved_objects(ctx, before),
    }


def require_constrained_edit(ctx: OpContext, item: Any, item_id: str, tool: str) -> bool:
    """The shared preflight of a geometry write on one object (#825); ``True`` when the
    object is constrained, so the write must solve its partners.

    Refused: a group member when it or a group around it is constrained (the drill-down
    does not move such a member either, and the solver cannot place a member), and a
    FIXED object (the GUI's handles refuse it).
    """
    from open_garden_planner.ui.canvas.items.group_item import constrained_in_group_frame
    from open_garden_planner.ui.operations.constrained import require_not_fixed

    if constrained_in_group_frame(ctx.scene.constraint_graph, item):
        raise OperationRefused(
            "constrained_group_member",
            f"{item_id} is a member of a group, and it or a group around it takes part in "
            f"a geometric constraint, so {tool} cannot change it: the constraint is "
            "solved in the plan's frame, not the group's. Remove the constraint with "
            "remove_constraints, or edit the whole group.",
        )
    if not item_constraints(ctx, item):
        return False
    require_not_fixed(ctx, [item], tool)
    return True


def require_resizable(item: Any, item_id: str) -> None:
    """Refuse (``blocked_by_constraint``) the resize the app's resize handle refuses."""
    from open_garden_planner.ui.canvas.items.handle_geometry import blocking_scale_constraints
    from open_garden_planner.ui.operations.constrained import blocking_constraint_sentence

    blocking = blocking_scale_constraints(item)
    if blocking:
        raise OperationRefused(
            "blocked_by_constraint",
            f"{item_id} takes part in constraint {blocking_constraint_sentence(blocking[0])}"
            + (f" (+{len(blocking) - 1} more)" if len(blocking) > 1 else "")
            + ", which a resize would break; the app's resize handle refuses it too (only "
            "HORIZONTAL, VERTICAL, PARALLEL, PERPENDICULAR and EQUAL constraints let an "
            "object be resized). remove_constraints(constraint_ids=[...]) removes it, one "
            "undo step.",
        )


def equal_partner_resizes(
    ctx: OpContext, item: Any, old_geometry: dict[str, Any], new_geometry: dict[str, Any]
) -> list[tuple[Any, Any, Any, Any]]:
    """The EQUAL partners a resize carries, as ``ResizeItemCommand.partner_resizes``.

    The resize handle's own rule (``_capture_equal_partner_pre_states`` and
    ``_apply_equal_propagation_live``, every EQUAL-connected object however many hops
    away): the resize is applied on trial, the partners follow live, their new sizes are
    read, and everything is put back exactly as it was.
    """
    from open_garden_planner.core.tools.constraint_tool import (
        _apply_equal_propagation_live,
        _capture_equal_partner_pre_states,
    )
    from open_garden_planner.ui.canvas.geometry_apply import (
        apply_rect_like_geometry,
        capture_rect_like_geometry,
    )
    from open_garden_planner.ui.constraint_solving import build_equal_resize_fn

    scene = ctx.scene
    pre_states = _capture_equal_partner_pre_states(item, scene)
    if not pre_states:
        return []
    saved = [(partner, capture_rect_like_geometry(partner), partner.pos())
             for partner, *_rest in pre_states]
    apply_rect_like_geometry(item, new_geometry)
    resizes = []
    try:
        _apply_equal_propagation_live(item, scene)
        for partner, old_size, apply_fn, anchor_type in pre_states:
            new_size, _fn = build_equal_resize_fn(partner, anchor_type)
            if new_size is not None and new_size != old_size:
                resizes.append((partner, old_size, new_size, apply_fn))
    finally:
        for partner, geometry, position in reversed(saved):
            apply_rect_like_geometry(partner, geometry)
            if partner.pos() != position:
                partner.setPos(position)
        apply_rect_like_geometry(item, old_geometry)
    return resizes


def solve_constrained_edit(
    ctx: OpContext, command: Command, changed: list[Any], tool: str
) -> tuple[Command, list[Any]]:
    """``command`` plus the solve of the constraints of ``changed``, as one command.

    ``changed`` are the objects the edit itself places (held still by the solver).
    """
    from open_garden_planner.ui.operations.constrained import (
        component_ids,
        plan_constrained,
        require_outside_groups,
    )

    scope = component_ids(ctx, changed)
    require_outside_groups(ctx, scope, tool)
    pinned = {item.item_id for item in changed}
    return plan_constrained(ctx, command, pinned=pinned, scope=scope, tool=tool)


@operation(domain="geometry", effect="plan_write", gate="write_token")
def rotate_object(ctx: OpContext, *, item_id: str, angle: float, relative: bool) -> dict[str, Any]:
    """Main-thread body of ``rotate_object`` — one undoable step (US-D2.2).

    Uses ``geometry_apply.apply_rotation``, which is exactly what every
    per-item drag-release closure already did: call the item's own
    ``_apply_rotation``. That matters for ``PolygonItem``, which overrides
    it to keep an attached roof ridge on the boundary — reimplementing the
    rotation here would have silently dropped that.

    **Sign convention, measured rather than assumed** (issue #267 is the
    cautionary tale — a plausible-sounding docstring that sent agents the
    wrong way): a positive angle rotates the object COUNTER-CLOCKWISE. An
    object whose long axis points east points north after ``+90``.
    ``tests/unit/test_agent_api_edits.py`` pins this against a real item's
    corner positions, so the test fails if the convention ever inverts.

    Refuses a non-finite or implausibly large angle, and — like every D2
    geometry tool — a constrained object.
    """
    from open_garden_planner.core.agent import edits
    from open_garden_planner.core.angles import is_zero_angle, normalize_angle_deg
    from open_garden_planner.core.commands import RotateItemCommand
    from open_garden_planner.ui.canvas.geometry_apply import apply_rotation
    from open_garden_planner.ui.canvas.items.group_item import GroupItem, group_frame_turn
    from open_garden_planner.ui.operations.constrained import (
        centres,
        moved_objects,
        unique,
    )


    item = resolve_item(ctx, item_id, allow_group_member=True, include_curves=True)

    # The permanent kind restriction comes before the constraint/lock preflight, so a
    # locked arc is not told to unlock itself for an edit it can never take (#1131).
    if not hasattr(item, "_apply_rotation"):
        kind = object_type_name(item)
        if kind in ("arc", "bezier"):
            hint = " Use set_curve_geometry to reshape an arc or bezier."
        elif kind in ("construction_line", "construction_circle"):
            hint = (
                " Move it with move_object/set_object_position, or replace it with "
                "delete_object and create_construction_line/create_construction_circle."
            )
        else:
            hint = ""
        raise ValueError(
            f"{item_id} is {indefinite_article(kind)} {kind}, which cannot be "
            f"rotated.{hint}"
        )

    constrained = require_constrained_edit(ctx, item, item_id, "rotate_object")
    if constrained:
        if isinstance(item, GroupItem):
            # A group's own constraint (its lock aside) is not solved by an agent's
            # turn: the group rotation carries members and followers (#1022).
            require_unconstrained(ctx, item, item_id, "rotate_object")
        require_rotatable(ctx, item, item_id)
    refusal = getattr(item, "rotation_refusal_reason", None)
    if callable(refusal):
        reason = refusal()
        if reason:
            raise ValueError(reason)

    current_angle = float(getattr(item, "rotation_angle", 0.0))
    # The angle an agent speaks is the SCENE angle (#825): a group member's own angle
    # plus its groups' turns, as get_object and get_geometry report it. For a
    # top-level object the frame's turn is 0 and nothing changes.
    frame_turn = group_frame_turn(item)
    scene_angle = edits.validate_rotation(
        angle, relative=relative, current_angle=current_angle + frame_turn
    )
    if is_zero_angle(scene_angle):
        # The same tolerance that decides persistence and Ungroup also
        # canonicalizes the target, so an accepted turn can never leave a
        # sub-tolerance live angle that save would omit (#1022 review).
        scene_angle = 0.0
    new_angle = scene_angle - frame_turn if frame_turn else scene_angle
    if frame_turn and is_zero_angle(new_angle):
        # The stored (group-local) angle follows the same #1022 rule: a sub-tolerance
        # turn is stored as 0, so save and Ungroup agree with what is shown.
        new_angle = 0.0
    if is_zero_angle(new_angle - current_angle):
        # A zero turn must not fix a pivot, reconcile links or add an undo
        # step (#1022 review); the object is already where it was asked.
        # The API reports [0, 360) even when the stored angle is negative.
        normalized = normalize_angle_deg(current_angle + frame_turn)
        cx, cy = item_center(ctx, item)
        return {
            "item_id": item_id,
            "action": "rotate",
            "undo_description": "No change",
            "x": cx,
            "y": cy,
            "rotation_deg": normalized,
            "moved_objects": [],
        }
    if getattr(item, "_rotation_plan_active", False):
        raise ValueError("A group rotation is already in progress.")
    if constrained:
        # The rotation handle's rule (#485): the object turns about its centre and is
        # held there while the solver corrects its partners, in the same step.
        turn: Command = RotateItemCommand(item, current_angle, new_angle, apply_rotation)
        turn, partners = solve_constrained_edit(ctx, turn, [item], "rotate_object")
        before = centres(ctx, unique([item, *partners]))
        ctx.command_manager.execute(turn)
        cx, cy = item_center(ctx, item)
        return {
            "item_id": item_id,
            "action": "rotate",
            "undo_description": turn.english_description,
            "x": cx,
            "y": cy,
            "rotation_deg": scene_angle,
            "moved_objects": moved_objects(ctx, before),
        }
    plan = getattr(item, "begin_rotation_plan", None)
    finish = getattr(item, "finish_rotation_plan", None)
    planned = False
    try:
        if callable(plan):
            plan()
            planned = True
        ensure = getattr(item, "ensure_rotation_pivot", None)
        if callable(ensure):
            # Fix the pivot before the command records both states; the
            # command's redo must not recompute it (#1022 review).
            ensure()
        followers = getattr(item, "rotation_follower_snapshots", None)
        snapshots = followers(new_angle) if callable(followers) else None
        cmd = RotateItemCommand(
            item,
            current_angle,
            new_angle,
            apply_rotation,
            followers=snapshots,
        )
        before = centres(ctx, unique([item, *(row[0] for row in snapshots or [])]))
        ctx.command_manager.execute(cmd)
    finally:
        if planned and callable(finish):
            finish()

    cx, cy = item_center(ctx, item)
    return {
        "item_id": item_id,
        "action": "rotate",
        "undo_description": cmd.english_description,
        "x": cx,
        "y": cy,
        "rotation_deg": scene_angle,
        "moved_objects": moved_objects(ctx, before),
    }


def require_rotatable(ctx: OpContext, item: Any, item_id: str) -> None:
    """Refuse (``blocked_by_constraint``) the turn the app's rotation handle refuses: an
    object with a PARALLEL or PERPENDICULAR constraint to another object."""
    from open_garden_planner.core.constraints import ConstraintType
    from open_garden_planner.ui.operations.constrained import blocking_constraint_sentence

    graph = ctx.scene.constraint_graph
    if not graph.has_interobject_rotation_constraint(item.item_id):
        return
    blocking = next(
        c for c in item_constraints(ctx, item)
        if c.constraint_type in (ConstraintType.PARALLEL, ConstraintType.PERPENDICULAR)
        and c.anchor_a.item_id != c.anchor_b.item_id
    )
    raise OperationRefused(
        "blocked_by_constraint",
        f"{item_id} takes part in constraint {blocking_constraint_sentence(blocking)} with "
        "another object, which a turn would break; the app's rotation handle refuses it "
        "too. remove_constraints(constraint_ids=[...]) removes it, one undo step.",
    )


#: The refusal codes the vertex handles can meet: the menus (Insert Before/After,
#: Delete Vertex, Add Vertex Here run ``add_vertex`` / ``delete_vertex``, #826 group B),
#: the midpoint click and the vertex drag release (``set_vertex``, #1257);
#: ``vertex_handles.vertex_menu_refusal_messages`` maps each to a translated text.
VERTEX_MENU_CODES = frozenset({
    "invalid_id", "unknown_object", "group_member", "journal_pin", "locked_layer",
    "duplicate_uuid", "constrained_group_member", "fixed", "not_vertex_editable",
    "vertex_limit", "invalid_index", "invalid_vertex_count", "unknown_vertex_operation",
    "index_out_of_range", "too_few_vertices", "invalid_point", "constraint_broken",
    "constraints_unsatisfiable", "constraint_unverifiable", "unchanged",
    "vertex_not_feasible",
})

#: The refusal codes ``set_curve_geometry`` can meet from a curve handle release
#: (#1257); ``vertex_handles.curve_handle_refusal_messages`` maps each to a text.
CURVE_GEOMETRY_CODES = frozenset({
    "invalid_id", "unknown_object", "group_member", "journal_pin", "locked_layer",
    "duplicate_uuid", "not_a_curve", "constrained", "invalid_value",
    "wrong_parameters", "missing_parameters", "invalid_point", "arc_too_small",
    "collinear", "handle_count", "unchanged",
})


def resolve_vertex_item(ctx: OpContext, item_id: str, tool_name: str) -> Any:
    """Resolve a writable vertex-backed item; refuse a locked (FIXED) one (#825).

    A constrained shape is accepted: :func:`execute_vertex_command` holds the shape
    still and solves its partners. A group member is still refused (the drill-down
    offers no vertex editing).
    """
    from open_garden_planner.ui.canvas.geometry_apply import is_vertex_editable

    item = resolve_item(ctx, item_id, include_curves=True)
    require_unique_items(ctx, [item], action=tool_name)
    # The permanent kind restriction comes before the lock/constraint preflight, so a
    # locked arc is not told to unlock itself for an edit it can never take (#1131).
    if not is_vertex_editable(item):
        kind = object_type_name(item)
        if kind in ("arc", "bezier"):
            hint = "use set_curve_geometry for arcs and beziers."
        elif kind in ("construction_line", "construction_circle"):
            hint = (
                "move construction helpers with move_object/set_object_position, or "
                "replace them with delete_object and create_construction_line/create_construction_circle."
            )
        else:
            hint = "use resize_object for rect-backed shapes."
        raise OperationRefused(
            "not_vertex_editable",
            f"{item_id} is {indefinite_article(kind)} {kind}, which is not "
            f"a vertex-backed shape. set_vertex/add_vertex/delete_vertex only "
            f"edit polygon and polyline items; {hint}",
        )
    require_constrained_edit(ctx, item, item_id, tool_name)
    return item


def validate_vertex_point(ctx: OpContext, x: float, y: float) -> tuple[float, float]:
    """A vertex target in the scene; a bad one is ``invalid_point`` (the agent's text)."""
    from open_garden_planner.core.agent import edits

    canvas = ctx.scene.canvas_rect
    try:
        return edits.validate_scene_point(
            x,
            y,
            canvas_width_cm=canvas.width(),
            canvas_height_cm=canvas.height(),
        )
    except OperationRefused:
        raise
    except ValueError as error:  # the shared creation checks carry no code
        raise OperationRefused("invalid_point", str(error)) from None


@operation(domain="geometry", effect="plan_write", gate="write_token")
def set_vertex(ctx: OpContext, *, item_id: str, index: int, x: float, y: float) -> dict[str, Any]:
    from PyQt6.QtCore import QPointF

    from open_garden_planner.core.agent import edits
    from open_garden_planner.ui.canvas.geometry_apply import (
        build_move_vertex_command,
        local_vertex_for_scene,
    )

    item = resolve_vertex_item(ctx, item_id, "set_vertex")
    count = int(item._get_vertex_count())
    edits.validate_vertex_index(index, vertex_count=count, operation="set")
    target_x, target_y = validate_vertex_point(ctx, x, y)
    old_local = QPointF(item._get_vertex_position(index))
    new_local = local_vertex_for_scene(item, index, target_x, target_y)
    if new_local == old_local:
        raise OperationRefused(
            "unchanged",
            f"vertex {index} of {item_id} is already at "
            f"({target_x:g}, {target_y:g}); nothing to change."
        )
    if item_constraints(ctx, item):
        require_feasible_vertex(ctx, item, item_id, index, target_x, target_y)
    command = build_move_vertex_command(item, index, old_local, new_local)
    report: list[dict[str, Any]] = []
    command = execute_vertex_command(
        ctx, item, command, "set_vertex", report, moved_vertex=index
    )
    actual = item.mapToScene(item._get_vertex_position(index))
    return vertex_result(
        ctx,
        item,
        item_id,
        action="set_vertex",
        command=command,
        index=index,
        actual=actual,
        moved=report,
    )


def execute_vertex_command(
    ctx: OpContext,
    item: Any,
    command: Command,
    tool: str = "set_vertex",
    report: list[dict[str, Any]] | None = None,
    moved_vertex: int | None = None,
) -> Command:
    """Execute one agent vertex write, membership corrections in the same step.

    Agent ``set_vertex`` / ``add_vertex`` / ``delete_vertex`` reshape a bed
    or trellis directly (no drag-release handler), so the membership the
    geometry decides must ride in the SAME undo entry (#443 (i)). The
    returned command is what the response reports.

    A constrained shape (#825) gets exactly what the GUI's vertex editing does: a
    moved vertex (``moved_vertex``) is followed by the corrections a vertex drag's
    release applies (``CanvasView.apply_vertex_release_corrections``: the component
    solved, vertex corrections only, intra-object PARALLEL re-aligned), recorded in the
    same step; an inserted or deleted vertex is followed by nothing (the GUI renumbers
    the anchors and solves nothing). Partner OBJECTS never move, as in the GUI, where
    every other object is held still. ``set_vertex`` has already refused a target the
    constraints do not allow (``vertex_not_feasible``); here a result that would break
    a constraint that held is refused. ``report`` receives every object the write
    changed, with its old and new centre.
    """
    from open_garden_planner.core.commands import (
        CompoundCommand,
        ReconcileBedMembershipCommand,
    )
    from open_garden_planner.core.object_types import is_plant_parent_type
    from open_garden_planner.ui.canvas.items import GardenItemMixin
    from open_garden_planner.ui.operations.constrained import (
        centres,
        moved_objects,
        unique,
    )

    manager = ctx.command_manager
    if isinstance(item, GardenItemMixin) and is_plant_parent_type(item.object_type):
        reconcile = ReconcileBedMembershipCommand(
            ctx.scene, focus_parents={item.item_id}
        )
        command = CompoundCommand([command, reconcile])
    partners: list[Any] = []
    if item_constraints(ctx, item):
        command, partners = plan_vertex_edit(ctx, item, command, tool, moved_vertex)
    before = centres(ctx, unique([item, *partners]))
    manager.execute(command)
    if report is not None:
        report.extend(moved_objects(ctx, before))
    return command


def plan_vertex_edit(
    ctx: OpContext, item: Any, command: Command, tool: str, moved_vertex: int | None
) -> tuple[Command, list[Any]]:
    """A constrained shape's vertex write as the GUI's vertex editing makes it (#825)."""
    from open_garden_planner.core.commands import MultiVertexMoveCommand
    from open_garden_planner.ui.operations.constrained import (
        component_ids,
        plan_constrained,
        require_outside_groups,
    )

    scope = component_ids(ctx, [item])
    require_outside_groups(ctx, scope, tool)
    shapes: list[Any] = []

    def release() -> Command | None:
        if moved_vertex is None:
            return None
        # Every correction, however small: the after-check has no margin (#825).
        corrections = ctx.view.apply_vertex_release_corrections(
            item, moved_vertex, drop_below=0.0
        )
        if not corrections:
            return None
        shapes.extend(shape for shape, *_rest in corrections if shape is not item)
        return MultiVertexMoveCommand(corrections)

    final, _followers = plan_constrained(
        ctx, command, pinned={item.item_id}, scope=scope, tool=tool, follow_up=release
    )
    return final, shapes


def require_feasible_vertex(
    ctx: OpContext, item: Any, item_id: str, index: int, x: float, y: float
) -> None:
    """Refuse (``vertex_not_feasible``) a target the constraints on the vertex do not
    allow. The GUI's vertex drag projects the cursor onto the feasible set with every
    other object held still (``CanvasScene.project_vertex_drag``); the agent asked for
    an exact point, so a target the projection would move is refused, never bent."""
    import math

    from PyQt6.QtCore import QPointF

    from open_garden_planner.ui.operations.constrained import blocking_constraint_sentence

    projected = ctx.scene.project_vertex_drag(item, index, QPointF(x, y))
    if math.hypot(projected.x() - x, projected.y() - y) <= FEASIBLE_VERTEX_CM:
        return
    touching = [
        c for c in item_constraints(ctx, item)
        if any(anchor is not None and anchor.item_id == item.item_id
               and anchor.anchor_index == index
               and anchor.anchor_type.name in ("CORNER", "ENDPOINT")
               for anchor in (c.anchor_a, c.anchor_b, c.anchor_c))
    ]
    named = f" ({blocking_constraint_sentence(touching[0])})" if touching else ""
    raise OperationRefused(
        "vertex_not_feasible",
        f"Vertex {index} of {item_id} cannot go to ({x:g}, {y:g}): a constraint on it"
        f"{named} holds it, and the nearest point it allows is "
        f"({projected.x():.2f}, {projected.y():.2f}); the app's vertex editing would "
        "move it there instead. Ask for that point, or remove the constraint with "
        "remove_constraints(constraint_ids=[...]) first. Nothing changed.",
    )


#: How far a requested vertex target may lie from the point the constraints allow (cm).
FEASIBLE_VERTEX_CM = 0.01


@operation(domain="geometry", effect="plan_write", gate="write_token")
def add_vertex(ctx: OpContext, *, item_id: str, index: int, x: float, y: float) -> dict[str, Any]:
    from PyQt6.QtCore import QPointF

    from open_garden_planner.core.agent import edits
    from open_garden_planner.ui.canvas.geometry_apply import (
        build_add_vertex_command,
    )

    item = resolve_vertex_item(ctx, item_id, "add_vertex")
    count = int(item._get_vertex_count())
    from open_garden_planner.ui.canvas.items.polygon_item import MAX_POLYGON_VERTICES

    if count >= MAX_POLYGON_VERTICES:
        raise OperationRefused(
            "vertex_limit",
            f"Cannot add vertex to {item_id}: item already has {count} vertices (limit is {MAX_POLYGON_VERTICES})."
        )
    edits.validate_vertex_index(index, vertex_count=count, operation="add")
    target_x, target_y = validate_vertex_point(ctx, x, y)
    local = item.mapFromScene(QPointF(target_x, target_y))
    command = build_add_vertex_command(item, index, local)
    report: list[dict[str, Any]] = []
    command = execute_vertex_command(ctx, item, command, "add_vertex", report)
    actual = item.mapToScene(item._get_vertex_position(index))
    return vertex_result(
        ctx,
        item,
        item_id,
        action="add_vertex",
        command=command,
        index=index,
        actual=actual,
        moved=report,
    )


@operation(domain="geometry", effect="plan_write", gate="write_token")
def delete_vertex(ctx: OpContext, *, item_id: str, index: int) -> dict[str, Any]:
    from open_garden_planner.core.agent import edits
    from open_garden_planner.ui.canvas.geometry_apply import (
        build_delete_vertex_command,
    )

    item = resolve_vertex_item(ctx, item_id, "delete_vertex")
    count = int(item._get_vertex_count())
    edits.validate_vertex_index(
        index,
        vertex_count=count,
        operation="delete",
        minimum_count=int(item._get_minimum_vertex_count()),
    )
    deleted = item.mapToScene(item._get_vertex_position(index))
    command = build_delete_vertex_command(item, index)
    report: list[dict[str, Any]] = []
    command = execute_vertex_command(ctx, item, command, "delete_vertex", report)
    return vertex_result(
        ctx,
        item,
        item_id,
        action="delete_vertex",
        command=command,
        index=index,
        actual=deleted,
        moved=report,
    )


def vertex_result(
    ctx: OpContext,
    item: Any,
    item_id: str,
    *,
    action: str,
    command: Any,
    index: int,
    actual: Any,
    moved: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cx, cy = item_center(ctx, item)
    return {
        "item_id": item_id,
        "action": action,
        "undo_description": command.english_description,
        "x": cx,
        "y": cy,
        "vertex_index": index,
        "vertex_x_cm": float(actual.x()),
        "vertex_y_cm": float(actual.y()),
        "vertex_count": int(item._get_vertex_count()),
        "moved_objects": list(moved or []),
    }


# ---------------------------------------------------------------------------
# Curves, helper geometry and text (#818, ADR-084 addendum of #818)
#
# The bodies live in ``curve_edits``; each operation here is the declaration the GUI
# tool and the MCP tool both reach by name.
# ---------------------------------------------------------------------------


@operation(domain="geometry", effect="plan_write", gate="write_token")
def create_construction_line(
    ctx: OpContext, *, x1: float, y1: float, x2: float, y2: float
) -> dict[str, Any]:
    """Draw one helper (construction) line between two scene points: ONE undo step.

    The same line the Construction Line tool draws: a dashed light-blue segment that is
    not printed or exported. It sits on no layer (a helper has none). Refuses a line not
    longer than 0.5 cm, the tool's own limit.
    """
    from open_garden_planner.ui.operations import curve_edits

    return curve_edits.create_construction_line(ctx, x1=x1, y1=y1, x2=x2, y2=y2)


@operation(domain="geometry", effect="plan_write", gate="write_token")
def create_reference_point(
    ctx: OpContext,
    *,
    x: float,
    y: float,
    name: str = "",
    parent_id: str | None = None,
    on_contour: bool = False,
    size_mode: str | None = None,
    size: float | None = None,
    color: str | None = None,
    stroke_width: float | None = None,
) -> dict[str, Any]:
    """Place one reference point (a survey datum): ONE undo step (#666, #826).

    The Reference Point tool's placement, its dialog's answer being the parameters: the
    ordinary ``GENERIC_CIRCLE`` record with ``metadata.reference_point`` (ADR-080), on the
    parent's layer or the active one (the top visible unlocked one when that is locked).
    ``parent_id`` binds it to a rectangle's or polygon's outline through
    ``reference_point_parent_id`` (never ``parent_bed_id``); with ``on_contour`` the point
    is put on that outline and kept there.
    """
    from open_garden_planner.ui.operations import curve_edits

    return curve_edits.create_reference_point(
        ctx, x=x, y=y, name=name, parent_id=parent_id, on_contour=on_contour,
        size_mode=size_mode, size=size, color=color, stroke_width=stroke_width,
    )


@operation(domain="geometry", effect="plan_write", gate="write_token")
def edit_reference_point(
    ctx: OpContext,
    *,
    item_id: str,
    name: str | None = None,
    parent_id: str | None = None,
    on_contour: bool | None = None,
    size_mode: str | None = None,
    size: float | None = None,
    color: str | None = None,
    stroke_width: float | None = None,
) -> dict[str, Any]:
    """Change a reference point's name, binding and look: ONE undo step (#666, #826).

    The reference point editor's step (double-click a point). Only what is given changes;
    ``parent_id=""`` makes the point independent. A new binding to an outline moves the
    point onto it, as the editor does.
    """
    from open_garden_planner.ui.operations import curve_edits

    return curve_edits.edit_reference_point(
        ctx, item_id=item_id, name=name, parent_id=parent_id, on_contour=on_contour,
        size_mode=size_mode, size=size, color=color, stroke_width=stroke_width,
    )


@operation(domain="geometry", effect="plan_write", gate="write_token")
def create_construction_circle(
    ctx: OpContext, *, x: float, y: float, radius_cm: float
) -> dict[str, Any]:
    """Draw one helper (construction) circle: ONE undo step. Radius must exceed 0.5 cm."""
    from open_garden_planner.ui.operations import curve_edits

    return curve_edits.create_construction_circle(ctx, x=x, y=y, radius_cm=radius_cm)


@operation(domain="geometry", effect="plan_write", gate="write_token")
def create_text(
    ctx: OpContext, *, x: float, y: float, text: str, font_size_cm: float | None = None
) -> dict[str, Any]:
    """Place one text note with its words already in it: ONE undo step.

    The Text tool places an EMPTY note and lets the user type into it (its own
    placement-then-edit gesture, which stays in the GUI); this is the typed-in-one-go
    form, built by the same ``TextItem`` constructor. Refuses empty text.
    """
    from open_garden_planner.ui.operations import curve_edits

    return curve_edits.create_text(ctx, x=x, y=y, text=text, font_size_cm=font_size_cm)


@operation(domain="geometry", effect="plan_write", gate="write_token")
def create_arc(
    ctx: OpContext,
    *,
    start_x: float,
    start_y: float,
    through_x: float,
    through_y: float,
    end_x: float,
    end_y: float,
) -> dict[str, Any]:
    """Draw a circular arc from a start point to an end point through a third point.

    ONE undo step. The arc goes on the active layer. Refuses three points on one line
    (no circle passes through them) and a radius under 0.5 cm.
    """
    from open_garden_planner.ui.operations import curve_edits

    return curve_edits.create_arc(
        ctx,
        start_x=start_x,
        start_y=start_y,
        through_x=through_x,
        through_y=through_y,
        end_x=end_x,
        end_y=end_y,
    )


@operation(domain="geometry", effect="plan_write", gate="write_token")
def create_bezier(
    ctx: OpContext,
    *,
    anchors: list[list[float]],
    handles_in: list[list[float]] | None = None,
    handles_out: list[list[float]] | None = None,
) -> dict[str, Any]:
    """Draw a multi-segment cubic bezier curve on the active layer: ONE undo step.

    An anchor whose two handles lie ON it is smoothed with the Bezier tool's own
    tangents; an anchor with a handle away from it keeps the tangent it was given.
    """
    from open_garden_planner.ui.operations import curve_edits

    return curve_edits.create_bezier(
        ctx, anchors=anchors, handles_in=handles_in, handles_out=handles_out
    )


@operation(domain="geometry", effect="plan_write", gate="write_token")
def set_curve_geometry(
    ctx: OpContext,
    *,
    item_id: str,
    start: list[float] | None = None,
    through: list[float] | None = None,
    end: list[float] | None = None,
    anchors: list[list[float]] | None = None,
    handles_in: list[list[float]] | None = None,
    handles_out: list[list[float]] | None = None,
) -> dict[str, Any]:
    """Replace an arc's or a bezier curve's geometry: ONE ``SetCurveGeometryCommand``.

    The item keeps its id, layer and look. An arc is given by ``start``, ``through`` and
    ``end``; a bezier curve by ``anchors``, ``handles_in`` and ``handles_out``. Refuses
    any other object, a constrained curve (the GUI's live solver is not emulated, as for
    every geometry write), invalid geometry and a request that changes nothing.
    """
    from open_garden_planner.ui.operations import curve_edits

    item = resolve_item(ctx, item_id, include_curves=True)
    require_unique_items(ctx, [item], action="set_curve_geometry")
    kind = curve_edits.curve_kind(item)
    if kind is None:
        raise OperationRefused(
            "not_a_curve",
            f"{item_id} is a {object_type_name(item)}, not an arc or a bezier curve, so "
            "set_curve_geometry does not apply. Polygon and polyline vertices are moved "
            "with set_vertex; a rectangle or circle with resize_object.",
        )
    require_unconstrained(ctx, item, item_id, "set_curve_geometry")
    state, facts = curve_edits.build_curve_state(
        ctx,
        item,
        start=start,
        through=through,
        end=end,
        anchors=anchors,
        handles_in=handles_in,
        handles_out=handles_out,
    )
    command = curve_edits.set_curve_geometry(ctx, item, state)
    return {
        "action": "set_curve_geometry",
        "undo_description": command.english_description,
        "item_id": item_id,
        "kind": kind,
        **facts,
    }


# ---------------------------------------------------------------------------
# Trim, extend, split, offset, fillet and chamfer (#818, ADR-084 addendum of #818)
#
# Declarations only: the bodies are in ``cad_edits``, which the GUI tools reach through
# ``CanvasView.run_operation`` as well.
# ---------------------------------------------------------------------------


@operation(domain="geometry", effect="plan_write", gate="write_token")
def trim_object(ctx: OpContext, *, item_id: str, x: float, y: float) -> dict[str, Any]:
    """Remove the stretch of an outline nearest a point: ONE undo step.

    The Trim tool's click. The stretch is the part of the NEAREST edge (within 10 cm of the
    point) that lies between its crossings with every other outline in the plan, or the
    whole edge when nothing crosses it. A polyline may fall into two pieces (the first keeps
    the id); a polygon or rectangle becomes an open fence line that keeps its id.
    """
    from open_garden_planner.ui.operations import cad_edits

    return cad_edits.trim_object(ctx, item_id=item_id, x=x, y=y)


@operation(domain="geometry", effect="plan_write", gate="write_token")
def extend_object(ctx: OpContext, *, item_id: str, end: str) -> dict[str, Any]:
    """Grow one end of a polyline along its own direction to the next outline: ONE undo step.

    The Extend tool's click. ``end`` is ``"start"`` or ``"end"``. Refuses anything but a
    polyline, a constrained polyline's START (the new vertex renumbers its anchors) and an
    end with nothing in its way.
    """
    from open_garden_planner.ui.operations import cad_edits

    return cad_edits.extend_object(ctx, item_id=item_id, end=end)


@operation(domain="geometry", effect="plan_write", gate="write_token")
def split_objects(
    ctx: OpContext, *, item_ids: list[str], x1: float, y1: float, x2: float, y2: float
) -> dict[str, Any]:
    """Cut the listed closed shapes along one line: ONE undo step for all of them.

    The Split tool's gesture scoped to the named shapes. All or nothing: a shape the line
    does not cross, or that cannot be split, refuses the whole call.
    """
    from open_garden_planner.ui.operations import cad_edits

    return cad_edits.split_objects(ctx, item_ids=item_ids, x1=x1, y1=y1, x2=x2, y2=y2)


@operation(domain="geometry", effect="plan_write", gate="write_token")
def offset_object(
    ctx: OpContext, *, item_id: str, distance_cm: float, direction: str
) -> dict[str, Any]:
    """Add a parallel copy of one shape at a distance: ONE undo step.

    The Offset tool's click with a typed distance. The source stays; the copy is a new
    object. ``direction`` is ``outward`` or ``inward`` for a closed shape and ``left`` or
    ``right`` for a polyline.
    """
    from open_garden_planner.ui.operations import cad_edits

    return cad_edits.offset_object(
        ctx, item_id=item_id, distance_cm=distance_cm, direction=direction
    )


@operation(domain="geometry", effect="plan_write", gate="write_token")
def fillet_corner(
    ctx: OpContext, *, item_id: str, vertex_index: int, radius_cm: float
) -> dict[str, Any]:
    """Round one corner of a polyline, polygon or rectangle: ONE undo step.

    The Fillet tool's click with a typed radius; it writes no "last radius" setting (that
    memory belongs to the tool's prompt). The shape keeps its id; a rectangle becomes a
    polygon.
    """
    from open_garden_planner.ui.operations import cad_edits

    return cad_edits.corner_edit(
        ctx, kind="fillet", item_id=item_id, vertex_index=vertex_index, value=radius_cm
    )


@operation(domain="geometry", effect="plan_write", gate="write_token")
def chamfer_corner(
    ctx: OpContext, *, item_id: str, vertex_index: int, distance_cm: float
) -> dict[str, Any]:
    """Bevel one corner of a polyline, polygon or rectangle: ONE undo step.

    The Chamfer tool's click with a typed distance; it writes no "last distance" setting.
    The shape keeps its id; a rectangle becomes a polygon.
    """
    from open_garden_planner.ui.operations import cad_edits

    return cad_edits.corner_edit(
        ctx, kind="chamfer", item_id=item_id, vertex_index=vertex_index, value=distance_cm
    )
