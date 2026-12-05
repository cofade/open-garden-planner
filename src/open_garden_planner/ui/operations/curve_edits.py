"""Bodies of the curve, helper-geometry and text operations (#818, ADR-084 addendum).

``ui/operations/geometry.py`` declares the operations; the work lives here so that the
GUI tools (arc, bezier, construction line and circle) and the curve handles call the
same code an agent's tool reaches. Nothing here reads the selection or opens a window.

Frames: every point is in the SCENE frame (centimetres, +y north); a curve stores its
geometry in the item's own local frame, so a point is mapped with ``mapFromScene``
before it is stored (a moved item keeps its local frame).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QCoreApplication, QPointF

from open_garden_planner.core.agent import cad_edits
from open_garden_planner.core.cad_geometry import arc_from_three_points
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.ui.operations.resolve import creation_target_layer

if TYPE_CHECKING:
    from open_garden_planner.core.commands import Command, CommandManager
    from open_garden_planner.ui.operations.context import OpContext

#: ``ArcItem`` refuses a radius below this (``arc_item._ARC_MIN_RADIUS``).
MIN_ARC_RADIUS_CM = 0.5

#: Every refusal code ``create_construction_line`` raises ("invalid_value" is a bad
#: number, a ``ValueError`` without a code); the Construction Line tool maps each.
CONSTRUCTION_LINE_CODES = frozenset({"too_short", "invalid_value"})
#: The same for ``create_construction_circle`` and the Construction Circle tool.
CONSTRUCTION_CIRCLE_CODES = frozenset({"radius_too_small", "invalid_value"})


def canvas_size(ctx: OpContext) -> tuple[float, float]:
    rect = ctx.scene.canvas_rect
    return float(rect.width()), float(rect.height())


def _point(ctx: OpContext, x: Any, y: Any, names: tuple[str, str]) -> tuple[float, float]:
    width, height = canvas_size(ctx)
    return cad_edits.point(x, y, fields=names, canvas_width_cm=width, canvas_height_cm=height)


def _create(ctx: OpContext, item: Any, label: str) -> Command:
    """Execute the ONE step that puts ``item`` on the plan."""
    from open_garden_planner.core.commands import CreateItemCommand

    command = CreateItemCommand(ctx.scene, item, label)
    ctx.command_manager.execute(command)
    return command


# ---------------------------------------------------------------------------
# Construction geometry
# ---------------------------------------------------------------------------


def create_construction_line(
    ctx: OpContext, *, x1: Any, y1: Any, x2: Any, y2: Any
) -> dict[str, Any]:
    from open_garden_planner.ui.canvas.items.construction_item import ConstructionLineItem

    start = _point(ctx, x1, y1, ("x1", "y1"))
    end = _point(ctx, x2, y2, ("x2", "y2"))
    length = cad_edits.distance_between(start, end)
    if not length > cad_edits.MIN_LENGTH_CM:
        raise OperationRefused(
            "too_short",
            f"The helper line would be {length:g} cm long; it must be longer than "
            f"{cad_edits.MIN_LENGTH_CM:g} cm. Move the two points further apart.",
        )
    item = ConstructionLineItem(QPointF(*start), QPointF(*end))
    command = _create(ctx, item, "construction_line")
    return {
        "action": "create_construction_line",
        "undo_description": command.english_description,
        "item_id": str(item.item_id),
        "kind": "construction_line",
        "length_cm": length,
    }


def create_construction_circle(
    ctx: OpContext, *, x: Any, y: Any, radius_cm: Any
) -> dict[str, Any]:
    from open_garden_planner.ui.canvas.items.construction_item import ConstructionCircleItem

    centre = _point(ctx, x, y, ("x", "y"))
    radius = cad_edits.number(radius_cm, "radius_cm")
    if not radius > cad_edits.MIN_LENGTH_CM:
        raise OperationRefused(
            "radius_too_small",
            f"radius_cm is {radius:g}; a helper circle needs a radius of more than "
            f"{cad_edits.MIN_LENGTH_CM:g} cm.",
        )
    width, height = canvas_size(ctx)
    cad_edits.length_in_range(
        radius, "radius_cm", low=cad_edits.MIN_LENGTH_CM, high=max(width, height) * 4.0
    )
    item = ConstructionCircleItem(centre[0], centre[1], radius)
    command = _create(ctx, item, "construction_circle")
    return {
        "action": "create_construction_circle",
        "undo_description": command.english_description,
        "item_id": str(item.item_id),
        "kind": "construction_circle",
        "radius_cm": radius,
    }


# ---------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------


def create_text(
    ctx: OpContext, *, x: Any, y: Any, text: Any, font_size_cm: Any = None
) -> dict[str, Any]:
    from open_garden_planner.core.object_properties import MAX_FONT_HEIGHT_CM, MIN_FONT_HEIGHT_CM
    from open_garden_planner.ui.canvas.items.text_item import TextItem

    position = _point(ctx, x, y, ("x", "y"))
    if not isinstance(text, str) or not text.strip():
        raise OperationRefused(
            "empty_text",
            "text must not be empty. Pass the words to show on the plan.",
        )
    stored_size: float | None = None
    if font_size_cm is not None:
        height = cad_edits.length_in_range(
            font_size_cm, "font_size_cm", low=MIN_FONT_HEIGHT_CM, high=MAX_FONT_HEIGHT_CM
        )
        stored_size = TextItem.font_size_for_em_height(height)
    layer = creation_target_layer(ctx)
    item = TextItem(
        position[0],
        position[1],
        content=text,
        layer_id=layer.id if layer is not None else None,
    )
    if stored_size is not None:
        item.font_size = stored_size
    command = _create(ctx, item, "text")
    return {
        "action": "create_text",
        "undo_description": command.english_description,
        "item_id": str(item.item_id),
        "kind": "text",
        "text": item.content,
        "font_size_cm": float(item.em_height_cm),
    }


# ---------------------------------------------------------------------------
# Arc
# ---------------------------------------------------------------------------


def solve_arc(
    start: QPointF, through: QPointF, end: QPointF
) -> tuple[QPointF, float, float, float]:
    """``(centre, radius, start_deg, span_deg)`` of the arc, or a refusal.

    ``arc_from_three_points`` takes (start, through, end): the SAME order the GUI tool
    passes (its third click is the through point).
    """
    solved = arc_from_three_points(start, through, end)
    if solved is None:
        # The collinearity test is absolute (twice the triangle's area), so three points
        # on a very small circle pass it too. A triangle that is not flat (by its shape,
        # scale-free) is a circle too small to draw, not a line (dogfood I).
        ab = math.hypot(through.x() - start.x(), through.y() - start.y())
        bc = math.hypot(end.x() - through.x(), end.y() - through.y())
        ca = math.hypot(start.x() - end.x(), start.y() - end.y())
        cross = abs(
            (through.x() - start.x()) * (end.y() - start.y())
            - (through.y() - start.y()) * (end.x() - start.x())
        )
        if ab > 0 and bc > 0 and ca > 0 and cross / max(ab * ca, ab * bc, bc * ca) > 1e-3:
            radius = ab * bc * ca / (2.0 * cross)  # the circumradius
            if radius < MIN_ARC_RADIUS_CM:
                raise OperationRefused(
                    "arc_too_small",
                    f"That arc would have a radius of {radius:.3g} cm; the smallest is "
                    f"{MIN_ARC_RADIUS_CM:g} cm. Move the points further apart.",
                )
        raise OperationRefused(
            "collinear",
            "The three points lie on one straight line, so no arc passes through them. "
            "To draw a straight line, create a polyline instead: create_object with "
            "object_type FENCE (or PATH) and the two end points in 'points'.",
        )
    center, radius, start_deg, span_deg = solved
    if radius < MIN_ARC_RADIUS_CM:
        raise OperationRefused(
            "arc_too_small",
            f"That arc would have a radius of {radius:g} cm; the smallest is "
            f"{MIN_ARC_RADIUS_CM:g} cm. Move the points further apart.",
        )
    return center, radius, start_deg, span_deg


def create_arc(
    ctx: OpContext,
    *,
    start_x: Any,
    start_y: Any,
    through_x: Any,
    through_y: Any,
    end_x: Any,
    end_y: Any,
) -> dict[str, Any]:
    from open_garden_planner.ui.canvas.items.arc_item import ArcItem

    start = QPointF(*_point(ctx, start_x, start_y, ("start_x", "start_y")))
    through = QPointF(*_point(ctx, through_x, through_y, ("through_x", "through_y")))
    end = QPointF(*_point(ctx, end_x, end_y, ("end_x", "end_y")))
    center, radius, start_deg, span_deg = solve_arc(start, through, end)
    layer = creation_target_layer(ctx)
    item = ArcItem(
        center=center,
        radius=radius,
        start_deg=start_deg,
        span_deg=span_deg,
        layer_id=layer.id if layer is not None else None,
        through=through,  # keep the bulge point: the handles edit around it
    )
    command = _create(ctx, item, "arc")
    return {
        "action": "create_arc",
        "undo_description": command.english_description,
        "item_id": str(item.item_id),
        "kind": "arc",
        "radius_cm": float(radius),
        "span_deg": float(span_deg),
    }


# ---------------------------------------------------------------------------
# Bezier
# ---------------------------------------------------------------------------


def _same(a: QPointF, b: QPointF, eps: float = 1e-6) -> bool:
    return abs(a.x() - b.x()) <= eps and abs(a.y() - b.y()) <= eps


def smooth_click_only_anchors(
    anchors: list[QPointF], handles_in: list[QPointF], handles_out: list[QPointF]
) -> None:
    """Give every anchor whose two handles still sit ON it a smooth tangent (in place).

    The bezier tool's own smoothing, moved here so a click-only curve is smoothed by one
    function whoever draws it. Interior anchors get a symmetric Catmull-Rom tangent
    (``out = anchor + (next - prev) / 6``, ``in = anchor - (next - prev) / 6``); the two
    ends get a handle one third of the way to their neighbour. An anchor with a handle
    away from it keeps the tangent it was given.
    """
    n = len(anchors)
    for i in range(n):
        anchor = anchors[i]
        if not (_same(handles_out[i], anchor) and _same(handles_in[i], anchor)):
            continue
        if 0 < i < n - 1:
            prev_pt, next_pt = anchors[i - 1], anchors[i + 1]
            tx = (next_pt.x() - prev_pt.x()) / 6.0
            ty = (next_pt.y() - prev_pt.y()) / 6.0
            handles_out[i] = QPointF(anchor.x() + tx, anchor.y() + ty)
            handles_in[i] = QPointF(anchor.x() - tx, anchor.y() - ty)
        elif i == 0 and n >= 2:
            next_pt = anchors[1]
            handles_out[i] = QPointF(
                anchor.x() + (next_pt.x() - anchor.x()) / 3.0,
                anchor.y() + (next_pt.y() - anchor.y()) / 3.0,
            )
        else:
            prev_pt = anchors[i - 1]
            handles_in[i] = QPointF(
                anchor.x() + (prev_pt.x() - anchor.x()) / 3.0,
                anchor.y() + (prev_pt.y() - anchor.y()) / 3.0,
            )


def _bezier_points(
    ctx: OpContext, anchors: Any, handles_in: Any, handles_out: Any
) -> tuple[list[QPointF], list[QPointF], list[QPointF]]:
    width, height = canvas_size(ctx)
    clean_anchors = cad_edits.point_list(
        anchors,
        field="anchors",
        minimum=2,
        canvas_width_cm=width,
        canvas_height_cm=height,
    )
    assert clean_anchors is not None
    count = len(clean_anchors)
    parsed: dict[str, list[tuple[float, float]] | None] = {}
    for name, value in (("handles_in", handles_in), ("handles_out", handles_out)):
        parsed[name] = cad_edits.point_list(
            value,
            field=name,
            minimum=0,
            canvas_width_cm=width,
            canvas_height_cm=height,
            allow_none=True,
        )
        got = parsed[name]
        if got is not None and len(got) != count:
            raise OperationRefused(
                "handle_count",
                f"{name} has {len(got)} points but anchors has {count}. Give one handle "
                "per anchor (a handle equal to its anchor means 'no tangent'), or leave "
                f"{name} out to get the automatic smoothing.",
            )
    anchor_points = [QPointF(x, y) for x, y in clean_anchors]
    ins_raw, outs_raw = parsed["handles_in"], parsed["handles_out"]
    ins = [QPointF(x, y) for x, y in ins_raw] if ins_raw is not None else [
        QPointF(p) for p in anchor_points
    ]
    outs = [QPointF(x, y) for x, y in outs_raw] if outs_raw is not None else [
        QPointF(p) for p in anchor_points
    ]
    return anchor_points, ins, outs


def create_bezier(
    ctx: OpContext, *, anchors: Any, handles_in: Any = None, handles_out: Any = None
) -> dict[str, Any]:
    from open_garden_planner.ui.canvas.items.bezier_item import BezierItem

    anchor_points, ins, outs = _bezier_points(ctx, anchors, handles_in, handles_out)
    if all(_same(anchor_points[0], p) for p in anchor_points):
        raise OperationRefused(
            "degenerate",
            "Every anchor is at the same point, so the curve would have no length. "
            "Give at least two anchors at different places.",
        )
    smooth_click_only_anchors(anchor_points, ins, outs)
    layer = creation_target_layer(ctx)
    item = BezierItem(
        anchors=anchor_points,
        handles_in=ins,
        handles_out=outs,
        layer_id=layer.id if layer is not None else None,
    )
    command = _create(ctx, item, "bezier")
    return {
        "action": "create_bezier",
        "undo_description": command.english_description,
        "item_id": str(item.item_id),
        "kind": "bezier",
        "anchor_count": len(anchor_points),
    }


# ---------------------------------------------------------------------------
# set_curve_geometry
# ---------------------------------------------------------------------------


def curve_kind(item: Any) -> str | None:
    from open_garden_planner.ui.canvas.items.arc_item import ArcItem
    from open_garden_planner.ui.canvas.items.bezier_item import BezierItem

    if isinstance(item, ArcItem):
        return "arc"
    if isinstance(item, BezierItem):
        return "bezier"
    return None


def _local(item: Any, x: float, y: float) -> QPointF:
    local: QPointF = item.mapFromScene(QPointF(x, y))
    return local


def build_curve_state(
    ctx: OpContext,
    item: Any,
    *,
    start: Any,
    through: Any,
    end: Any,
    anchors: Any,
    handles_in: Any,
    handles_out: Any,
) -> tuple[Any, dict[str, Any]]:
    """The item's new geometry snapshot (``_capture_geometry`` shape), or a refusal.

    Validates everything and changes nothing. Returns ``(state, facts)``.
    """
    kind = curve_kind(item)
    if kind == "arc":
        extras = [
            name
            for name, value in (
                ("anchors", anchors),
                ("handles_in", handles_in),
                ("handles_out", handles_out),
            )
            if value is not None
        ]
        if extras:
            raise OperationRefused(
                "wrong_parameters",
                f"This object is an arc, which is reshaped with start, through and end; "
                f"remove {', '.join(extras)}.",
            )
        missing = [
            name for name, value in (("start", start), ("through", through), ("end", end))
            if value is None
        ]
        if missing:
            raise OperationRefused(
                "missing_parameters",
                f"An arc needs start, through and end (each [x, y] in scene cm); "
                f"missing: {', '.join(missing)}.",
            )
        points = []
        for name, value in (("start", start), ("through", through), ("end", end)):
            if not isinstance(value, (list, tuple)) or len(value) != 2:
                raise OperationRefused(
                    "invalid_point", f"{name} must be an [x, y] pair in scene cm, got {value!r}."
                )
            points.append(_point(ctx, value[0], value[1], (f"{name}[0]", f"{name}[1]")))
        local = [_local(item, x, y) for x, y in points]
        center, radius, start_deg, span_deg = solve_arc(local[0], local[1], local[2])
        arc_state: tuple[Any, ...] = (
            "arc", center.x(), center.y(), float(radius), float(start_deg),
            float(span_deg), local[1].x(), local[1].y(),
        )
        return arc_state, {"radius_cm": float(radius), "span_deg": float(span_deg)}

    given = [
        name for name, value in (("start", start), ("through", through), ("end", end))
        if value is not None
    ]
    if given:
        raise OperationRefused(
            "wrong_parameters",
            f"This object is a bezier curve, which is reshaped with anchors, handles_in and "
            f"handles_out; remove {', '.join(given)}.",
        )
    if anchors is None or handles_in is None or handles_out is None:
        raise OperationRefused(
            "missing_parameters",
            "A bezier curve is reshaped with all of anchors, handles_in and handles_out "
            "(one [x, y] per anchor each). Read the current ones with get_geometry, change "
            "what you need and pass all three back.",
        )
    anchor_points, ins, outs = _bezier_points(ctx, anchors, handles_in, handles_out)
    # The curve stores its points in the item's local frame.
    def to_local(points: list[QPointF]) -> tuple[tuple[float, float], ...]:
        mapped = (item.mapFromScene(point) for point in points)
        return tuple((p.x(), p.y()) for p in mapped)

    state: tuple[Any, ...] = (
        "bezier", to_local(anchor_points), to_local(ins), to_local(outs)
    )
    return state, {"anchor_count": len(anchor_points)}


def set_curve_geometry(
    ctx: OpContext,
    item: Any,
    state: Any,
) -> Command:
    """Replace the curve's geometry in ONE undo step; return the command."""
    from open_garden_planner.core.commands import SetCurveGeometryCommand

    old = item._capture_geometry()
    if _same_state(old, state):
        raise OperationRefused(
            "unchanged",
            "The curve already has exactly that geometry; nothing to change.",
        )
    command = SetCurveGeometryCommand(item, old, state)
    ctx.command_manager.execute(command)
    return command


def _same_state(a: Any, b: Any, eps: float = 1e-9) -> bool:
    if isinstance(a, (tuple, list)) and isinstance(b, (tuple, list)):
        return len(a) == len(b) and all(_same_state(x, y, eps) for x, y in zip(a, b, strict=True))
    if isinstance(a, float) or isinstance(b, float):
        return isinstance(a, (int, float)) and isinstance(b, (int, float)) and math.isclose(
            a, b, abs_tol=eps
        )
    return bool(a == b)


def register_curve_edit(
    scene: Any, command_manager: CommandManager, item: Any, old_state: Any, new_state: Any
) -> None:
    """Record a handle drag that the item has ALREADY applied live: one undo step.

    The drag-release path of ``CurveEditMixin`` calls this instead of constructing the
    command itself, so the construction is in the operations layer with the agent's
    ``set_curve_geometry`` (which builds the same ``SetCurveGeometryCommand`` and
    executes it).
    """
    from open_garden_planner.core.commands import (
        SetCurveGeometryCommand,
        register_applied_with_membership,
    )

    command = SetCurveGeometryCommand(item, old_state, new_state)
    register_applied_with_membership(scene, command_manager, command, item)


# ---------------------------------------------------------------------------
# Reference points (#666, ADR-080; #826 group A)
# ---------------------------------------------------------------------------

#: The refusal codes ``create_reference_point`` and ``edit_reference_point`` raise; the
#: Reference Point tool and editor map each to a text (``reference_points.refusal_text``).
REFERENCE_POINT_CODES = frozenset({
    "invalid_value", "invalid_name", "unknown_parent", "not_a_parent", "contour_needs_parent",
    "invalid_size_mode", "invalid_size", "invalid_color", "invalid_stroke_width", "no_layer",
    "not_a_reference_point", "position_locked", "constrained_attachment", "unchanged",
    "invalid_id", "unknown_object", "group_member", "journal_pin", "locked_layer",
    "outside_plan",
})


def _point_name(name: Any) -> str:
    if not isinstance(name, str):
        raise OperationRefused("invalid_name", "name must be a text.")
    return name.strip()


def _point_parent(ctx: OpContext, parent_id: Any, item: Any) -> Any:
    """The shape ``parent_id`` names, if a point may be attached to it (the editor's list:
    a top-level rectangle or polygon with a straight edge, or the parent the point has)."""
    from uuid import UUID

    from open_garden_planner.ui.reference_point_model import contour_parents

    try:
        uuid = UUID(str(parent_id))
    except ValueError:
        raise OperationRefused(
            "unknown_parent", f"parent_id {parent_id!r} is not an object id (see list_objects)."
        ) from None
    parent = ctx.scene.find_item_by_id(uuid)
    if parent is None:
        raise OperationRefused("unknown_parent", f"No object with id {parent_id}; see list_objects.")
    held = item.binding_parent if item is not None else None
    if parent is not held and parent not in contour_parents(ctx.scene, item):
        raise OperationRefused(
            "not_a_parent",
            f"{parent_id} cannot own a reference point: only a visible, selectable rectangle "
            "or polygon that is not inside a group can (its straight outline is what the "
            "point keeps to). Leave parent_id out for an independent point.",
        )
    return parent


def _point_look(
    *, size_mode: Any, size: Any, color: Any, stroke_width: Any,
    current: Any,
) -> tuple[str, float, str, float]:
    """The look a request asks for, each value checked; a value not given is ``current``'s
    (a new size mode without a size takes that mode's default size, as the editor does)."""
    from PyQt6.QtGui import QColor

    from open_garden_planner.core import reference_points as ref

    mode = current.size_mode if size_mode is None else size_mode
    if mode not in (ref.SIZE_MODE_PLAN, ref.SIZE_MODE_SCREEN):
        raise OperationRefused(
            "invalid_size_mode",
            f"size_mode must be {ref.SIZE_MODE_PLAN!r} (the symbol is a size on the plan, in "
            f"cm) or {ref.SIZE_MODE_SCREEN!r} (a size on screen, in pixels).",
        )
    if size is None:
        value = current.size if mode == current.size_mode else (
            ref.DEFAULT_SIZE_PX if mode == ref.SIZE_MODE_SCREEN else ref.DEFAULT_SIZE_CM)
    else:
        upper = ref.MAX_SIZE_SCREEN if mode == ref.SIZE_MODE_SCREEN else ref.MAX_SIZE_PLAN
        if (isinstance(size, bool) or not isinstance(size, (int, float))
                or not ref.MIN_SIZE <= float(size) <= upper):
            raise OperationRefused(
                "invalid_size",
                f"size must be a number from {ref.MIN_SIZE:g} to {upper:g} "
                f"({'pixels' if mode == ref.SIZE_MODE_SCREEN else 'cm'}).",
            )
        value = float(size)
    colour = current.color
    if color is not None:
        parsed = QColor(color) if isinstance(color, str) and color.startswith("#") else QColor()
        if not parsed.isValid() or len(color) not in (7, 9):
            raise OperationRefused(
                "invalid_color", f"color must be '#rrggbb' or '#aarrggbb', not {color!r}.")
        if parsed != QColor(current.color):
            colour = color   # stored as given (#rrggbb stays #rrggbb)
    width = current.stroke_width
    if stroke_width is not None:
        if (isinstance(stroke_width, bool) or not isinstance(stroke_width, (int, float))
                or not 0.5 <= float(stroke_width) <= 8.0):
            raise OperationRefused(
                "invalid_stroke_width", "stroke_width must be a number from 0.5 to 8 (pixels).")
        width = float(stroke_width)
    return mode, value, colour, width


def create_reference_point(
    ctx: OpContext, *, x: Any, y: Any, name: Any = "", parent_id: Any = None,
    on_contour: Any = False, size_mode: Any = None, size: Any = None, color: Any = None,
    stroke_width: Any = None,
) -> dict[str, Any]:
    """Place one reference point: ONE ``CreateItemCommand``. The Reference Point tool's
    placement, after its dialog."""
    from open_garden_planner.core.agent.creates import require_reachable_position
    from open_garden_planner.core.commands import CreateItemCommand
    from open_garden_planner.ui.canvas.items.reference_point_item import (
        ReferencePointItem,
        nearest_contour_position,
    )
    from open_garden_planner.ui.reference_point_model import PointProperties, usable_layer

    try:
        px, py = cad_edits.number(x, "x"), cad_edits.number(y, "y")
    except ValueError as error:   # not a finite number
        raise OperationRefused("invalid_value", str(error)) from None
    width, height = canvas_size(ctx)
    try:
        require_reachable_position(px, py, width, height)
    except ValueError as error:   # more than one plan width or height outside the plan
        raise OperationRefused("outside_plan", str(error)) from None
    position = QPointF(px, py)
    text = _point_name(name)
    if not isinstance(on_contour, bool):
        raise OperationRefused("invalid_value", "on_contour must be true or false.")
    parent = None if parent_id is None else _point_parent(ctx, parent_id, None)
    if on_contour and parent is None:
        raise OperationRefused(
            "contour_needs_parent",
            "on_contour keeps a point on its parent's outline: pass parent_id too, or leave "
            "on_contour false.",
        )
    mode, value, colour, width = _point_look(
        size_mode=size_mode, size=size, color=color, stroke_width=stroke_width,
        current=PointProperties(""))
    layer = usable_layer(ctx.scene, parent)
    if layer is None:
        raise OperationRefused(
            "no_layer",
            "Every layer is locked or hidden; unlock or show one with set_layer_property "
            "first.",
        )
    if on_contour and parent is not None:
        projection = nearest_contour_position(parent, position)
        if projection is not None:
            position = projection[0]
    options = PointProperties(
        name=text, parent_id=parent.item_id if parent is not None else None,
        on_contour=on_contour, size_mode=mode, size=value, color=colour, stroke_width=width,
    )
    item = ReferencePointItem(
        position.x(), position.y(), value / 2.0, name=text,
        metadata=options.to_metadata(), layer_id=layer.id,
    )
    command = CreateItemCommand(
        ctx.scene,
        item,
        QCoreApplication.translate("Commands", "reference point"),
        english_item_type="reference point",
    )
    ctx.command_manager.execute(command)
    return _point_result("create_reference_point", command, item)


def _point_result(action: str, command: Any, item: Any) -> dict[str, Any]:
    from open_garden_planner.core import reference_points as ref

    centre = item.scenePos()   # pos() is the point's one anchor (ADR-080)
    parent = ref.parent_id(item.metadata)
    return {
        "action": action,
        "undo_description": command.english_description,
        "item_id": str(item.item_id),
        "x": float(centre.x()),
        "y": float(centre.y()),
        "parent_id": str(parent) if parent is not None else None,
        "on_contour": ref.on_contour(item.metadata),
    }


def edit_reference_point(
    ctx: OpContext, *, item_id: Any, name: Any = None, parent_id: Any = None,
    on_contour: Any = None, size_mode: Any = None, size: Any = None, color: Any = None,
    stroke_width: Any = None,
) -> dict[str, Any]:
    """Change a reference point's name, binding and look: ONE ``ChangePropertyCommand``
    (the editor's own step, ``reference_point_model.point_edit_command``). A value not
    given is kept; ``parent_id`` ``""`` makes the point independent."""
    from open_garden_planner.core import reference_points as ref
    from open_garden_planner.ui.canvas.items.reference_point_item import nearest_contour_position
    from open_garden_planner.ui.operations.resolve import resolve_item
    from open_garden_planner.ui.reference_point_model import (
        PointProperties,
        has_geometric_constraint,
        point_edit_command,
    )

    # A point inside a group is edited as the editor edits it (a double-click in the
    # drill-down); the shared checks still refuse a locked layer and a scaled group.
    item = resolve_item(ctx, item_id, allow_group_member=True)
    if not ref.is_reference_point(item):
        raise OperationRefused(
            "not_a_reference_point",
            f"{item_id} is not a reference point; set_object_properties edits other objects.",
        )
    previous = PointProperties.from_item(item)
    text = previous.name if name is None else _point_name(name)
    if on_contour is not None and not isinstance(on_contour, bool):
        raise OperationRefused("invalid_value", "on_contour must be true or false.")
    if parent_id is None or (previous.parent_id is not None
                             and parent_id == str(previous.parent_id)):
        # The binding it has, even when that parent is gone (a locked point keeps it).
        parent_uuid = previous.parent_id
    elif parent_id == "":
        parent_uuid = None
    else:
        parent_uuid = _point_parent(ctx, parent_id, item).item_id
    contour = (previous.on_contour if on_contour is None else on_contour) and parent_uuid is not None
    if on_contour is True and parent_uuid is None:
        raise OperationRefused(
            "contour_needs_parent",
            "on_contour keeps a point on its parent's outline: the point has no parent; "
            "pass parent_id too.",
        )
    binding_changes = (parent_uuid, contour) != (previous.parent_id, previous.on_contour)
    if binding_changes and item.is_position_locked():
        raise OperationRefused(
            "position_locked",
            f"{item_id} is locked in place; its parent and outline binding cannot change. "
            "Unlock it first with unlock_object_position.",
        )
    if (parent_uuid is not None and parent_uuid != previous.parent_id
            and has_geometric_constraint(item)):
        raise OperationRefused(
            "constrained_attachment",
            f"{item_id} takes part in a geometric constraint; a reference point is either "
            "attached to a parent or constrained. Remove its constraints first "
            "(remove_constraints).",
        )
    mode, value, colour, width = _point_look(
        size_mode=size_mode, size=size, color=color, stroke_width=stroke_width,
        current=previous)
    options = PointProperties(
        name=text, parent_id=parent_uuid, on_contour=contour, size_mode=mode, size=value,
        color=colour, stroke_width=width,
    )
    position = item.scenePos()   # pos() is the point's one anchor (ADR-080)
    if contour and parent_uuid is not None and (
        parent_uuid != previous.parent_id or not previous.on_contour
    ):
        parent = ctx.scene.find_item_by_id(parent_uuid)
        projection = nearest_contour_position(parent, position) if parent is not None else None
        if projection is not None:
            position = projection[0]
    command = point_edit_command(item, options, position)
    if command is None:
        raise OperationRefused(
            "unchanged", f"Reference point {item_id} already looks and sits exactly so; "
            "nothing to change.")
    ctx.command_manager.execute(command)
    return _point_result("edit_reference_point", command, item)
