"""Bodies of the drawing-board edit operations (#818, ADR-084 addendum of #818).

Trim, extend, split, offset, fillet and chamfer. ``ui/operations/geometry.py`` declares
the operations; the work lives here, and the GUI tools (``core/tools/trim_tool.py``,
``split_tool.py``, ``offset_tool.py``, ``fillet_tool.py``, ``chamfer_tool.py``) reach it
through ``CanvasView.run_operation``: the click and the agent's tool run ONE body, one
undo step, one set of refusals.

Every point is in the SCENE frame (centimetres, +y north). The commands take
item-LOCAL points, so a point is mapped with the item's own ``mapFromScene`` /
``mapToScene``: a moved or rotated item keeps working.
"""

from __future__ import annotations

import importlib.util
import math
from copy import deepcopy
from typing import TYPE_CHECKING, Any, cast

from PyQt6.QtCore import QCoreApplication, QPointF, Qt
from PyQt6.QtGui import QBrush, QPolygonF

from open_garden_planner.core.agent import cad_edits
from open_garden_planner.core.cad_geometry import (
    chamfer_corner,
    fillet_corner,
    interpolate,
    sample_arc_points,
)
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.polygon_limits import MAX_POLYGON_VERTICES
from open_garden_planner.core.tools.corner_edit_base import (
    CornerEditRefusal,
    CornerTarget,
    corner_edit_refusal,
    rebuild_with_corner_replaced,
)
from open_garden_planner.core.tools.offset_tool import (
    LEFT_SIDE,
    RIGHT_SIDE,
    _compute_offset_item,
    _is_offsettable,
)
from open_garden_planner.core.tools.split_tool import evaluate_cut
from open_garden_planner.core.tools.trim_tool import (
    find_ray_intersection,
    find_trim_target,
    polyline_end_ray,
)
from open_garden_planner.ui.operations.resolve import (
    RESOLVE_ITEM_CODES,
    resolve_ids,
    resolve_item,
)

if TYPE_CHECKING:
    from open_garden_planner.core.commands import Command
    from open_garden_planner.ui.operations.context import OpContext


def _point(ctx: OpContext, x: Any, y: Any, names: tuple[str, str]) -> tuple[float, float]:
    rect = ctx.scene.canvas_rect
    return cad_edits.point(
        x, y, fields=names,
        canvas_width_cm=float(rect.width()), canvas_height_cm=float(rect.height()),
    )


def _xy(point: QPointF) -> dict[str, float]:
    return {"x_cm": float(point.x()), "y_cm": float(point.y())}


def _type_name(item: Any) -> str:
    return str(getattr(getattr(item, "object_type", None), "name", "") or type(item).__name__)


def _kind(item: Any) -> str:
    """A reader-friendly name of what an item is, for a refusal sentence."""
    from open_garden_planner.ui.canvas.items import (
        CircleItem,
        EllipseItem,
        PolygonItem,
        PolylineItem,
        RectangleItem,
    )

    for cls, word in (
        (PolylineItem, "polyline"),
        (PolygonItem, "polygon"),
        (RectangleItem, "rectangle"),
        (CircleItem, "circle"),
        (EllipseItem, "ellipse"),
    ):
        if isinstance(item, cls):
            return f"{word} ({_type_name(item)})"
    return _type_name(item)


def _has_constraint(ctx: OpContext, item: Any) -> bool:
    item_id = getattr(item, "item_id", None)
    return item_id is not None and bool(ctx.scene.constraint_graph.has_item_constraint(item_id))


# ---------------------------------------------------------------------------
# Trim
# ---------------------------------------------------------------------------


def trim_object(ctx: OpContext, *, item_id: str, x: Any, y: Any) -> dict[str, Any]:
    from open_garden_planner.core.object_types import is_plant_parent_type
    from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem
    from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem
    from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem

    # Curves and helper geometry are found, so a kind the tool cannot edit is refused by
    # name, not as an unknown id (dogfood B).
    item = resolve_item(ctx, item_id, include_curves=True)
    if not isinstance(item, (PolylineItem, PolygonItem, RectangleItem)):
        raise OperationRefused(
            "not_trimmable",
            f"{item_id} is a {_kind(item)}; only polylines (fences, walls, paths), polygons "
            "and rectangles can be trimmed.",
        )
    if is_plant_parent_type(getattr(item, "object_type", None)):
        raise OperationRefused(
            "plant_parent",
            f"{item_id} is a {_type_name(item)}, a bed or container that plants belong to; "
            "trimming would turn it into an open fence line and orphan its plants and "
            "records. Use split_objects to cut it, or delete_vertex / set_vertex to reshape it.",
        )
    if _has_constraint(ctx, item):
        raise OperationRefused(
            "constrained",
            f"{item_id} participates in a geometric constraint, which a trim would break "
            "(the vertices its anchors name change). Remove the constraint in the app first.",
        )
    px, py = _point(ctx, x, y, ("x", "y"))
    target = find_trim_target(ctx.scene, QPointF(px, py), only_item=item)
    if target is None:
        raise OperationRefused(
            "too_far",
            f"The point ({px:g}, {py:g}) is farther than 10 cm from the outline of {item_id}. "
            "Pass a point ON one of its edges (get_geometry lists the vertices).",
        )
    start = interpolate(target.p1_scene, target.p2_scene, target.t_start)
    end = interpolate(target.p1_scene, target.p2_scene, target.t_end)
    command: Command
    pieces: list[Any]
    if isinstance(item, PolylineItem):
        command, pieces = _trim_polyline(ctx, item, target)
    else:
        command, pieces = _trim_closed(ctx, item, target)
    ctx.command_manager.execute(command)
    ids = [str(piece.item_id) for piece in pieces]
    return {
        "action": "trim_object",
        "undo_description": command.english_description,
        "item_ids": ids,
        "removed_item_ids": [] if item_id in ids else [item_id],
        "object_type": _type_name(pieces[0]) if pieces else None,
        "length_cm": math.hypot(end.x() - start.x(), end.y() - start.y()),
        "removed_from": _xy(start),
        "removed_to": _xy(end),
    }


def _trim_polyline(ctx: OpContext, item: Any, target: Any) -> tuple[Command, list[Any]]:
    from open_garden_planner.core.commands import TrimPolylineCommand
    from open_garden_planner.core.item_look import copy_item_transform, inherit_item_identity

    seg_i = target.seg_index
    pts = item.points  # item-local, copy

    cut_start_local = item.mapFromScene(
        interpolate(target.p1_scene, target.p2_scene, target.t_start)
    )
    cut_end_local = item.mapFromScene(
        interpolate(target.p1_scene, target.p2_scene, target.t_end)
    )

    # Piece A: points from start up to (and including) cut_start
    # (a cut at the very beginning of the segment adds no point)
    piece_a_pts = (
        pts[: seg_i + 1] if target.t_start < 1e-6 else [*pts[: seg_i + 1], cut_start_local]
    )

    # Piece B: points from cut_end to the end
    if target.t_end > 1.0 - 1e-6:
        piece_b_pts = pts[seg_i + 1 :]  # the cut ends at the very end of the segment
    else:
        piece_b_pts = [cut_end_local, *pts[seg_i + 1 :]]

    new_pieces = [item.clone_with_points(p) for p in (piece_a_pts, piece_b_pts) if len(p) >= 2]
    if new_pieces:
        # The first piece continues the original object; the second is new.
        inherit_item_identity(item, new_pieces[0])
        for extra in new_pieces[1:]:
            # The second piece is cut from the source's LOCAL points, so it needs the
            # source's frame as well (a turned fence's second half was left unturned).
            copy_item_transform(item, extra)
        if len(new_pieces) > 1 and hasattr(item, "stack_order"):
            # An unranked item sorts ABOVE every ranked one (None is the top), so a bare
            # clone would jump to the front of the layer. Place the new piece just above
            # its source instead.
            new_pieces[1].stack_order = (item.stack_order or 0) + 1
    return TrimPolylineCommand(ctx.scene, item, new_pieces), new_pieces


def _trim_closed(ctx: OpContext, item: Any, target: Any) -> tuple[Command, list[Any]]:
    """A trimmed polygon or rectangle becomes an open FENCE line that keeps its id."""
    from open_garden_planner.core.commands import TrimPolygonCommand, TrimRectangleCommand
    from open_garden_planner.core.item_look import adopt_pen, inherit_item_identity
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.core.tools.corner_edit_base import rectangle_corners_local
    from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem
    from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
    from open_garden_planner.ui.canvas.roof_ridge_link import linked_ridge

    seg_i = target.seg_index
    cut_start_local = item.mapFromScene(
        interpolate(target.p1_scene, target.p2_scene, target.t_start)
    )
    cut_end_local = item.mapFromScene(
        interpolate(target.p1_scene, target.p2_scene, target.t_end)
    )
    if isinstance(item, RectangleItem):
        corners = rectangle_corners_local(item)
    else:
        poly = item.polygon()
        corners = [poly.at(j) for j in range(poly.count())]
    n = len(corners)

    # Walk the perimeter from the end of the removed stretch round to its start: EVERY
    # corner once, beginning with the edge's end vertex and ending with its start vertex.
    # A cut point is added only where it is not that vertex (dogfood C: the edge's start
    # corner was skipped and the end vertex doubled when the stretch reached it).
    eps = 1e-6
    piece_pts: list[QPointF] = [] if target.t_end > 1.0 - eps else [cut_end_local]
    piece_pts.extend(corners[(seg_i + 1 + k) % n] for k in range(n))
    if target.t_start > eps:
        piece_pts.append(cut_start_local)

    result = PolylineItem(points=piece_pts, object_type=ObjectType.FENCE)
    adopt_pen(result, item.pen())  # the pen AND the stroke attributes
    result.setBrush(QBrush(Qt.BrushStyle.NoBrush))
    # #668: the trim replaces the shape, so it keeps the source's UUID and garden
    # bookkeeping: plants, garden records and constraints must not point at an item
    # that no longer exists.
    inherit_item_identity(item, result)
    # The replacement is an open fence: a copied HOUSE ridge link would name a ridge
    # that no longer has a closed outline to derive from.
    result.metadata.pop("ridge_item_id", None)
    house_ridge = linked_ridge(item)
    command_class = TrimRectangleCommand if isinstance(item, RectangleItem) else TrimPolygonCommand
    return command_class(ctx.scene, item, result, linked_ridge=house_ridge), [result]


# ---------------------------------------------------------------------------
# Extend
# ---------------------------------------------------------------------------


def extend_object(ctx: OpContext, *, item_id: str, end: Any) -> dict[str, Any]:
    from open_garden_planner.core.commands import ExtendPolylineCommand
    from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem

    if end not in ("start", "end"):
        raise OperationRefused(
            "invalid_end",
            f"end must be 'start' or 'end' (the polyline's first or last point), got {end!r}.",
        )
    # Curves and helper geometry are found, so a kind the tool cannot edit is refused by
    # name, not as an unknown id (dogfood B).
    item = resolve_item(ctx, item_id, include_curves=True)
    if not isinstance(item, PolylineItem):
        raise OperationRefused(
            "not_a_polyline",
            f"{item_id} is a {_kind(item)}; only polylines (fences, walls, paths) can be "
            "extended. Use resize_object or set_vertex for other shapes.",
        )
    if end == "start" and _has_constraint(ctx, item):
        raise OperationRefused(
            "constrained",
            f"{item_id} participates in a geometric constraint, and extending its START "
            "inserts a vertex in front and renumbers the vertices its anchors name. Extend "
            "its other end (end='end'), or remove the constraint in the app first.",
        )
    index = 0 if end == "start" else -1
    origin, direction = polyline_end_ray(item, index)
    destination = find_ray_intersection(ctx.scene, origin, direction, item)
    if destination is None:
        raise OperationRefused(
            "nothing_to_meet",
            f"Nothing lies beyond the {end} of {item_id} in the direction it points, so there "
            "is nothing to extend it to. Place a fence, wall, path, polygon or rectangle "
            "across its line first, or use add_vertex to lengthen it to a chosen point.",
        )
    command = ExtendPolylineCommand(item, index, item.mapFromScene(destination))
    ctx.command_manager.execute(command)
    return {
        "action": "extend_object",
        "undo_description": command.english_description,
        "item_ids": [item_id],
        "vertex_count": len(item.points),
        "length_cm": math.hypot(destination.x() - origin.x(), destination.y() - origin.y()),
        "new_end": _xy(destination),
        "object_type": _type_name(item),
    }


# ---------------------------------------------------------------------------
# Split
# ---------------------------------------------------------------------------

#: Why a shape cannot be split, in English, by ``CanvasView.split_refusal_code``'s codes.
SPLIT_REFUSALS: dict[str, str] = {
    "not_closed_shape": "only closed shapes (polygon, rectangle, circle, ellipse) can be split",
    "not_in_plan": "it is no longer in this plan",
    "grouped": "it is inside a group; address it after ungrouping",
    "no_outline": "it has no closed outline to split",
    "locked_layer": "it is on a locked layer; unlock the layer first",
    "constrained": "it participates in a geometric constraint",
    "plant_or_linked": "plants and objects linked to a bed cannot be split",
    "ridge_locked_layer": "its roof ridge is on a locked layer",
    "links": "it carries species or guild links that a split cannot preserve",
    "no_polygon_form": "its object type has no polygonal form to split into",
    "tracking_records": "garden records (soil, pests, harvest, journal) refer to it and a "
    "split cannot preserve them",
}


def make_split_piece(source: Any, polygon: QPolygonF) -> Any:
    """Build one unsaved piece that keeps the source's frame and look.

    A piece that is an axis-parallel rectangle in the source's frame keeps the source's
    shape CLASS when that class is valid for a rectangle: a straight cut of a raised bed
    gives two raised beds with their wooden frame (#828). A diagonal cut, or a type with
    no rectangular form, keeps the polygon path.
    """
    from open_garden_planner.core.item_look import (
        adopt_rebuilt_type,
        copy_visual_style,
        paints_sprite,
    )
    from open_garden_planner.core.object_types import ObjectType, get_valid_types_for_shape
    from open_garden_planner.core.shape_split import axis_parallel_rect, polygon_type_for_split
    from open_garden_planner.ui.canvas.items import PolygonItem, RectangleItem

    source_type: ObjectType | None = getattr(source, "object_type", None)
    rectangle = axis_parallel_rect(polygon)
    # Only a type that is valid on a rectangle but NOT on a polygon would lose its look
    # on the polygon path: the raised bed's wooden frame and the hedge section's picture.
    # A house or a generic rectangle already keeps its identity as a polygon (#828).
    keeps_rectangle = (
        rectangle is not None
        and paints_sprite(source)
        and source_type in get_valid_types_for_shape("rectangle")
        and source_type not in get_valid_types_for_shape("polygon")
    )
    polygon_type: ObjectType | None = None
    item: Any
    if keeps_rectangle:
        assert rectangle is not None
        item = RectangleItem(*rectangle, object_type=cast(ObjectType, source_type))
    else:
        item = PolygonItem.from_polygon(QPolygonF(polygon))
        polygon_type = polygon_type_for_split(source_type)
        if polygon_type is not None:
            item.object_type = polygon_type
    # Work in the source's local frame so the material keeps its orientation and the
    # source's rotation is reproduced exactly.
    item._apply_rotation(source.rotation())
    centre = item.transformOriginPoint()
    item.setPos(source.mapToScene(centre) - centre)
    item.name = getattr(source, "name", "")
    item.label_visible = getattr(source, "label_visible", True)
    item.area_label_visible = getattr(source, "area_label_visible", False)
    item.layer_id = getattr(source, "layer_id", None)
    item.stack_order = getattr(source, "stack_order", None)
    metadata = getattr(source, "metadata", None)
    if metadata:
        item.metadata.update(deepcopy(metadata))
    # The source's roof ridge leaves with the source; ``SplitShapeCommand`` builds every
    # piece its own, so no piece may name the old one.
    item.metadata.pop("ridge_item_id", None)
    copy_visual_style(source, item)
    if not keeps_rectangle:
        # A piece whose type had to change stands as tall as its source (the 40 cm of a
        # raised bed is a type default a garden bed lacks). A sprite cannot be drawn on a
        # free-form outline and its stored fill was never on screen, so such a piece takes
        # its new type's pattern (soil) instead of going flat brown.
        adopt_rebuilt_type(item, source_type, polygon_type, keep_fill=not paints_sprite(source))
    item._setup_styling()
    return item


def split_objects(
    ctx: OpContext, *, item_ids: Any, x1: Any, y1: Any, x2: Any, y2: Any
) -> dict[str, Any]:
    from open_garden_planner.core.commands import (
        CompoundCommand,
        ReconcileBedMembershipCommand,
        SplitShapeCommand,
    )
    from open_garden_planner.core.shape_split import segment_crosses_item

    # The ONE list rule (two spellings of one UUID are one object; package-2 review).
    items = resolve_ids(ctx, item_ids, tool="split_objects", include_curves=True)
    start = QPointF(*_point(ctx, x1, y1, ("x1", "y1")))
    end = QPointF(*_point(ctx, x2, y2, ("x2", "y2")))
    if math.hypot(end.x() - start.x(), end.y() - start.y()) <= 0.0:
        raise OperationRefused(
            "no_line", "The two points of the cutting line are the same; give two different points."
        )

    # Validate EVERY shape before any is cut: a cut is all or nothing for one call.
    planned: list[tuple[Any, str, list[QPolygonF]]] = []
    for item_id, item in zip(item_ids, items, strict=True):
        code = ctx.view.split_refusal_code(item)
        if code is not None:
            raise OperationRefused(
                f"split_{code}", f"{item_id} cannot be split: {SPLIT_REFUSALS[code]}."
            )
        if not segment_crosses_item(item, start, end):
            raise OperationRefused(
                "line_misses",
                f"The line from ({start.x():g}, {start.y():g}) to ({end.x():g}, {end.y():g}) "
                f"does not cross {item_id}. The line must pass through the shape's outline "
                "(a line that only touches a corner or an edge is not a crossing); the cut "
                "then runs along the line's infinite extension.",
            )
        polygons, problem, most = evaluate_cut(item, start, end)
        if problem == "too_small":
            raise OperationRefused(
                "piece_too_small",
                f"Cutting {item_id} along that line would leave a piece too small to keep. "
                "Move the line away from the edge.",
            )
        if problem == "too_many_vertices":
            raise OperationRefused(
                "too_many_vertices",
                f"Cutting {item_id} would give a piece of {most} vertices; the plan supports "
                f"at most {MAX_POLYGON_VERTICES} per shape. Use a simpler cut.",
            )
        planned.append((item, item_id, polygons))

    splits = [
        (item, item_id, [make_split_piece(item, polygon) for polygon in polygons])
        for item, item_id, polygons in planned
    ]
    commands: list[Command] = [
        SplitShapeCommand(ctx.scene, item, pieces) for item, _item_id, pieces in splits
    ]
    # A bed with plants is splittable: re-home every linked plant to the piece its
    # standing point falls in, inside the SAME undo step (#664). The command captures
    # the links BEFORE the sources disappear.
    parent_ids = {
        item.item_id
        for item, _item_id, _pieces in splits
        if getattr(item, "has_children", False) and getattr(item, "item_id", None) is not None
    }
    if parent_ids:
        commands.append(ReconcileBedMembershipCommand(ctx.scene, focus_parents=parent_ids))
    command: Command = (
        commands[0]
        if len(commands) == 1
        else CompoundCommand(
            commands,
            commands[0].description
            if len(splits) == 1
            else QCoreApplication.translate("SplitShapeTool", "Split {count} shapes").format(
                count=len(splits)
            ),
            english_description=(
                commands[0].english_description
                if len(splits) == 1
                else f"Split {len(splits)} shapes"
            ),
        )
    )
    ctx.command_manager.execute(command)
    by_source = {
        item_id: [str(piece.item_id) for piece in pieces] for _item, item_id, pieces in splits
    }
    pieces_first = splits[0][2][0]
    return {
        "action": "split_objects",
        "undo_description": command.english_description,
        "item_ids": [piece_id for ids in by_source.values() for piece_id in ids],
        "removed_item_ids": list(item_ids),
        "pieces_by_source": by_source,
        "object_type": _type_name(pieces_first),
    }


# ---------------------------------------------------------------------------
# Offset
# ---------------------------------------------------------------------------


def offset_object(
    ctx: OpContext, *, item_id: str, distance_cm: Any, direction: Any
) -> dict[str, Any]:
    from open_garden_planner.core.commands import CreateItemCommand, CreateItemsCommand
    from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem
    from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem
    from open_garden_planner.ui.canvas.roof_ridge_link import build_copy_ridges

    # Curves and helper geometry are found, so a kind the tool cannot edit is refused by
    # name, not as an unknown id (dogfood B).
    item = resolve_item(ctx, item_id, include_curves=True)
    if not _is_offsettable(item):
        raise OperationRefused(
            "not_offsettable",
            f"{item_id} is a {_kind(item)}; only rectangles, circles, ellipses, polygons and "
            "polylines can be offset.",
        )
    distance = cad_edits.number(distance_cm, "distance_cm")
    if distance < cad_edits.MIN_LENGTH_CM:
        raise OperationRefused(
            "too_small",
            f"distance_cm is {distance:g}; an offset must be at least "
            f"{cad_edits.MIN_LENGTH_CM:g} cm.",
        )
    canvas = ctx.scene.canvas_rect
    cad_edits.length_in_range(
        distance, "distance_cm", low=cad_edits.MIN_LENGTH_CM,
        high=max(canvas.width(), canvas.height()) * 4.0,
    )
    is_line = isinstance(item, PolylineItem)
    allowed = ("left", "right") if is_line else ("outward", "inward")
    if direction not in allowed:
        raise OperationRefused(
            "wrong_direction",
            f"direction {direction!r} does not fit {item_id}, a {_kind(item)}; "
            + (
                "an open polyline has no inside, so use 'left' or 'right' (as seen walking "
                "from its first point to its last)."
                if is_line
                else "a closed shape is offset 'outward' or 'inward'."
            ),
        )
    if isinstance(item, PolygonItem) and importlib.util.find_spec("pyclipper") is None:
        raise OperationRefused(
            "needs_pyclipper",
            "Offsetting a polygon needs the optional package pyclipper, which is not installed "
            "in this copy of the app. Rectangles, circles, ellipses and polylines can still be "
            "offset.",
        )
    if is_line:
        result = _compute_offset_item(
            item, distance, False, side=LEFT_SIDE if direction == "left" else RIGHT_SIDE
        )
    else:
        result = _compute_offset_item(item, distance, direction == "inward")
    if result is None:
        raise OperationRefused(
            "empty_result",
            f"An {direction} offset of {distance:g} cm leaves nothing of {item_id}. Use a "
            "smaller distance.",
        )
    ridges = build_copy_ridges([result])
    command: Command = (
        CreateItemsCommand(ctx.scene, [result, *ridges], "offset")
        if ridges
        else CreateItemCommand(ctx.scene, result, "offset")
    )
    ctx.command_manager.execute(command)
    return {
        "action": "offset_object",
        "undo_description": command.english_description,
        "item_ids": [str(cast(Any, result).item_id)],
        "object_type": _type_name(result),
        "length_cm": distance,
    }


# ---------------------------------------------------------------------------
# Fillet and chamfer
# ---------------------------------------------------------------------------

#: The code of a refusal without one: a bad number from ``core.agent.cad_edits``
#: (``core.tools.refusal_messages.NO_CODE``).
INVALID_VALUE = "invalid_value"

_CORNER_CODES = RESOLVE_ITEM_CODES | {
    "unsupported_type", "invalid_vertex_index", "not_a_corner", "grouped", "constraint",
    INVALID_VALUE,
}
#: Every refusal code ``fillet_corner`` raises (the Fillet tool maps each to a text).
FILLET_CODES = _CORNER_CODES | {"radius_too_large"}
#: Every refusal code ``chamfer_corner`` raises (the Chamfer tool maps each to a text).
CHAMFER_CODES = _CORNER_CODES | {"distance_too_large"}
#: Every refusal code ``offset_object`` raises (the Offset tool maps each to a text).
OFFSET_CODES = RESOLVE_ITEM_CODES | {
    "not_offsettable", "too_small", "wrong_direction", "needs_pyclipper", "empty_result",
    INVALID_VALUE,
}

_CORNER_REFUSALS: dict[CornerEditRefusal, tuple[str, str]] = {
    CornerEditRefusal.GROUPED: (
        "grouped",
        "it is inside a group; corners are edited on top-level shapes",
    ),
    CornerEditRefusal.UNSUPPORTED_TYPE: (
        "unsupported_type",
        "its object type has no polygonal form (a rectangle becomes a polygon when a "
        "corner is edited)",
    ),
    CornerEditRefusal.CONSTRAINT: (
        "constraint",
        "a geometric constraint is attached to this corner or to its two edges; remove "
        "that constraint in the app first",
    ),
}


def _corner_target(item: Any, item_id: str, vertex_index: Any) -> CornerTarget:
    from open_garden_planner.core.tools.corner_edit_base import _item_corners_scene
    from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem
    from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem
    from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem

    if not isinstance(item, (PolylineItem, PolygonItem, RectangleItem)):
        raise OperationRefused(
            "unsupported_type",
            f"{item_id} is a {_kind(item)}; only polylines, polygons and rectangles have "
            "corners to fillet or chamfer.",
        )
    if isinstance(vertex_index, bool) or not isinstance(vertex_index, int):
        raise OperationRefused(
            "invalid_vertex_index", f"vertex_index must be an integer, got {vertex_index!r}."
        )
    corners = {index: (prev, corner, nxt) for index, prev, corner, nxt in _item_corners_scene(item)}
    if vertex_index not in corners:
        if isinstance(item, PolylineItem):
            count = len(item.points)
            raise OperationRefused(
                "not_a_corner",
                f"vertex_index {vertex_index} is not a corner of {item_id}: a polyline's "
                f"corners are its INNER vertices 1..{count - 2} (its two ends have only one "
                f"edge). Use get_geometry for the vertex numbers.",
            )
        count = 4 if isinstance(item, RectangleItem) else item.polygon().count()
        raise OperationRefused(
            "not_a_corner",
            f"vertex_index {vertex_index} is outside 0..{count - 1} for {item_id}."
            + (
                " A rectangle's corners are numbered 0 south-west, 1 south-east, "
                "2 north-east, 3 north-west before it is rotated, then turn with it."
                if isinstance(item, RectangleItem)
                else ""
            ),
        )
    prev, corner, nxt = corners[vertex_index]
    return CornerTarget(
        item=item,
        vertex_index=vertex_index,
        p_prev_scene=prev,
        p_corner_scene=corner,
        p_next_scene=nxt,
    )


def corner_edit(
    ctx: OpContext,
    *,
    kind: str,
    item_id: str,
    vertex_index: Any,
    value: Any,
) -> dict[str, Any]:
    """Round (``kind='fillet'``) or bevel (``'chamfer'``) one corner: ONE undo step."""
    from open_garden_planner.core.commands import (
        ChamferCornerCommand,
        CompoundCommand,
        FilletCornerCommand,
        ReconcileBedMembershipCommand,
    )

    field = "radius_cm" if kind == "fillet" else "distance_cm"
    # Curves and helper geometry are found, so a kind the tool cannot edit is refused by
    # name, not as an unknown id (dogfood B).
    item = resolve_item(ctx, item_id, include_curves=True)
    target = _corner_target(item, item_id, vertex_index)
    size = cad_edits.length_in_range(
        value, field, low=cad_edits.MIN_CORNER_CM, high=cad_edits.MAX_CORNER_CM
    )
    refusal = corner_edit_refusal(target)
    if refusal is not None:
        code, why = _CORNER_REFUSALS[refusal]
        raise OperationRefused(code, f"Corner {vertex_index} of {item_id} cannot be edited: {why}.")

    if kind == "fillet":
        solved = fillet_corner(
            target.p_prev_scene, target.p_corner_scene, target.p_next_scene, size
        )
        if solved is None:
            raise OperationRefused(
                "radius_too_large",
                f"A radius of {size:g} cm does not fit corner {vertex_index} of {item_id}: "
                "the arc would run past the neighbouring vertex (or the corner is straight). "
                "Use a smaller radius_cm.",
            )
        tin, tout, arc_center, start_deg, span_deg = solved
        radius = math.hypot(tin.x() - arc_center.x(), tin.y() - arc_center.y())
        replacement = [tin, *sample_arc_points(arc_center, radius, start_deg, span_deg), tout]
    else:
        cut = chamfer_corner(
            target.p_prev_scene, target.p_corner_scene, target.p_next_scene, size
        )
        if cut is None:
            raise OperationRefused(
                "distance_too_large",
                f"A distance of {size:g} cm does not fit corner {vertex_index} of {item_id}: "
                "it is longer than one of the two edges (or the corner is straight). Use a "
                "smaller distance_cm.",
            )
        replacement = [cut[0], cut[1]]

    new_host = rebuild_with_corner_replaced(target, replacement)
    if new_host is None:
        code, why = _CORNER_REFUSALS[CornerEditRefusal.UNSUPPORTED_TYPE]
        raise OperationRefused(code, f"Corner {vertex_index} of {item_id} cannot be edited: {why}.")

    command_class = FilletCornerCommand if kind == "fillet" else ChamferCornerCommand
    cmd = command_class(
        scene=ctx.scene,
        original_item=item,
        new_item=new_host,
        vertex_index=target.vertex_index,
        inserted_count=len(replacement),
    )
    # A cut corner changes which plants the bed contains: reconcile the membership in
    # the SAME undo step (#443/PF-CAN-32).
    final: Command = cmd
    if getattr(item, "item_id", None) is not None:
        reconcile = ReconcileBedMembershipCommand(ctx.scene, focus_parents={item.item_id})
        final = CompoundCommand([cmd, reconcile], cmd.description)
    ctx.command_manager.execute(final)

    from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem
    from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem

    count = (
        len(new_host.points) if isinstance(new_host, PolylineItem)
        else new_host.polygon().count() if isinstance(new_host, PolygonItem) else None
    )
    return {
        "action": "fillet_corner" if kind == "fillet" else "chamfer_corner",
        "undo_description": cmd.english_description,
        "item_ids": [str(new_host.item_id)],  # type: ignore[attr-defined]
        "object_type": _type_name(new_host),
        "vertex_count": count,
        "length_cm": size,
        "corner": _xy(target.p_corner_scene),
    }

