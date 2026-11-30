"""Geometry operations (US-D2.2/D2.6, #813): the bodies behind the CAD tools.

Resize and rotate go through ``ui.canvas.geometry_apply``, the apply path the
Properties panel and every drag-release handler share; the vertex writes build their
commands there too. Each write is one undo step, and every geometry write refuses a
constrained object (ADR-036) until issue #825 replaces that rule.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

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

    item = resolve_read_item(ctx, item_id, include_curves=True)
    require_unique_items(ctx, [item], action="get_geometry")
    center = item_center(ctx, item)
    constraints = item_constraints(ctx, item)
    return describe_geometry(
        item,
        center=center,
        constraints=constraints,
    )


@operation(domain="geometry", effect="plan_write", gate="write_token")
def resize_object(
    ctx: OpContext,
    *,
    item_id: str,
    width: float | None,
    height: float | None,
    radius: float | None,
) -> dict[str, Any]:
    """Main-thread body of ``resize_object`` — one undoable step (US-D2.2).

    Goes through ``ui.canvas.geometry_apply``, the canonical apply path the
    properties panel's numeric-entry branches and each item's drag-release
    handler now share. That extraction is the load-bearing half of this
    story: before it, every caller carried its own ``apply_func`` closure
    and the copies had already drifted (the panel's never re-pinned
    ``transformOriginPoint``, so a rotated item jumped — see section 11.4).
    A third copy for the agent would have been a third chance to drift.

    Anchor policy: **the object's scene centre is preserved**, for every
    type. ``create_object`` and every read tool speak in centres, so it is
    the only rule an agent can reason about without knowing an item's
    internal anchor — and it is achieved by passing ``keep_center=True`` to
    the shared builder, not by a second code path.

    Refuses (raises) rather than guessing: a vertex-backed object
    (polygon/polyline — US-D2.6's vertex tools own those), a dimension that
    doesn't fit the shape, a missing dimension, a non-finite/non-positive
    or implausible extent, and — like every D2 geometry tool — a
    constrained object. ``_resolve_agent_item`` supplies the shared
    group-member / journal-pin / locked-layer refusals.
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

    item = resolve_item(ctx, item_id)
    type_name = object_type_name(item)
    require_unconstrained(ctx, item, item_id, "resize_object")

    if not is_resizable_rect_like(item):
        # A polygon/polyline has a different geometry model; a text label or
        # group has no width/height box at all. Name the applicable path
        # without implying a tool exists for every non-rect-backed item.
        raise ValueError(
            f"{item_id} is a {type_name}, which has no width/height box, so "
            "resize_object cannot resize it. Polygons and polylines are "
            "vertex-backed — use get_geometry and set_vertex; a group is "
            "resized by addressing its members individually."
        )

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

    cmd = ResizeItemCommand(
        item, old_geometry, new_geometry, apply_rect_like_geometry
    )
    ctx.command_manager.execute(cmd)

    cx, cy = item_center(ctx, item)
    return {
        "item_id": item_id,
        "action": "resize",
        "undo_description": cmd.description,
        "x": cx,
        "y": cy,
        "width": None if is_round else new_width,
        "height": None if is_round else new_height,
        "radius": (new_width / 2.0) if is_round else None,
    }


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

    item = resolve_item(ctx, item_id)
    require_unconstrained(ctx, item, item_id, "rotate_object")
    refusal = getattr(item, "rotation_refusal_reason", None)
    if callable(refusal):
        reason = refusal()
        if reason:
            raise ValueError(reason)

    current_angle = float(getattr(item, "rotation_angle", 0.0))
    if not hasattr(item, "_apply_rotation"):
        raise ValueError(
            f"{item_id} is a "
            f"{object_type_name(item)}, which cannot be "
            "rotated."
        )
    new_angle = edits.validate_rotation(
        angle, relative=relative, current_angle=current_angle
    )
    if is_zero_angle(new_angle):
        # The same tolerance that decides persistence and Ungroup also
        # canonicalizes the target, so an accepted turn can never leave a
        # sub-tolerance live angle that save would omit (#1022 review).
        new_angle = 0.0
    if is_zero_angle(new_angle - current_angle):
        # A zero turn must not fix a pivot, reconcile links or add an undo
        # step (#1022 review); the object is already where it was asked.
        # The API reports [0, 360) even when the stored angle is negative.
        normalized = normalize_angle_deg(current_angle)
        cx, cy = item_center(ctx, item)
        return {
            "item_id": item_id,
            "action": "rotate",
            "undo_description": "No change",
            "x": cx,
            "y": cy,
            "rotation_deg": normalized,
        }
    if getattr(item, "_rotation_plan_active", False):
        raise ValueError("A group rotation is already in progress.")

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
        cmd = RotateItemCommand(
            item,
            current_angle,
            new_angle,
            apply_rotation,
            followers=followers(new_angle) if callable(followers) else None,
        )
        ctx.command_manager.execute(cmd)
    finally:
        if planned and callable(finish):
            finish()

    cx, cy = item_center(ctx, item)
    return {
        "item_id": item_id,
        "action": "rotate",
        "undo_description": cmd.description,
        "x": cx,
        "y": cy,
        "rotation_deg": new_angle,
    }


def resolve_vertex_item(ctx: OpContext, item_id: str, tool_name: str) -> Any:
    """Resolve a writable vertex-backed item and clear the D2 geometry gate."""
    from open_garden_planner.ui.canvas.geometry_apply import is_vertex_editable

    item = resolve_item(ctx, item_id)
    require_unique_items(ctx, [item], action=tool_name)
    require_unconstrained(ctx, item, item_id, tool_name)
    if not is_vertex_editable(item):
        raise ValueError(
            f"{item_id} is a {object_type_name(item)}, which is not "
            "a vertex-backed shape. set_vertex/add_vertex/delete_vertex only "
            "edit polygon and polyline items; use resize_object for "
            "rect-backed shapes."
        )
    return item


def validate_vertex_point(ctx: OpContext, x: float, y: float) -> tuple[float, float]:
    from open_garden_planner.core.agent import edits

    canvas = ctx.scene.canvas_rect
    return edits.validate_scene_point(
        x,
        y,
        canvas_width_cm=canvas.width(),
        canvas_height_cm=canvas.height(),
    )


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
        raise ValueError(
            f"vertex {index} of {item_id} is already at "
            f"({target_x:g}, {target_y:g}); nothing to change."
        )
    command = build_move_vertex_command(item, index, old_local, new_local)
    command = execute_vertex_command(ctx, item, command)
    actual = item.mapToScene(item._get_vertex_position(index))
    return vertex_result(
        ctx,
        item,
        item_id,
        action="set_vertex",
        command=command,
        index=index,
        actual=actual,
    )


def execute_vertex_command(ctx: OpContext, item: Any, command: Command) -> Command:
    """Execute one agent vertex write, membership corrections in the same step.

    Agent ``set_vertex`` / ``add_vertex`` / ``delete_vertex`` reshape a bed
    or trellis directly (no drag-release handler), so the membership the
    geometry decides must ride in the SAME undo entry (#443 (i)). The
    returned command is what the response reports.
    """
    from open_garden_planner.core.commands import (
        CompoundCommand,
        ReconcileBedMembershipCommand,
    )
    from open_garden_planner.core.object_types import is_plant_parent_type
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    manager = ctx.command_manager
    if isinstance(item, GardenItemMixin) and is_plant_parent_type(item.object_type):
        reconcile = ReconcileBedMembershipCommand(
            ctx.scene, focus_parents={item.item_id}
        )
        final: Command = CompoundCommand(
            [command, reconcile], command.description
        )
        manager.execute(final)
        return final
    manager.execute(command)
    return command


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
        raise ValueError(
            f"Cannot add vertex to {item_id}: item already has {count} vertices (limit is {MAX_POLYGON_VERTICES})."
        )
    edits.validate_vertex_index(index, vertex_count=count, operation="add")
    target_x, target_y = validate_vertex_point(ctx, x, y)
    local = item.mapFromScene(QPointF(target_x, target_y))
    command = build_add_vertex_command(item, index, local)
    command = execute_vertex_command(ctx, item, command)
    actual = item.mapToScene(item._get_vertex_position(index))
    return vertex_result(
        ctx,
        item,
        item_id,
        action="add_vertex",
        command=command,
        index=index,
        actual=actual,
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
    command = execute_vertex_command(ctx, item, command)
    return vertex_result(
        ctx,
        item,
        item_id,
        action="delete_vertex",
        command=command,
        index=index,
        actual=deleted,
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
) -> dict[str, Any]:
    cx, cy = item_center(ctx, item)
    return {
        "item_id": item_id,
        "action": action,
        "undo_description": command.description,
        "x": cx,
        "y": cy,
        "vertex_index": index,
        "vertex_x_cm": float(actual.x()),
        "vertex_y_cm": float(actual.y()),
        "vertex_count": int(item._get_vertex_count()),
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
        "undo_description": command.description,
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
