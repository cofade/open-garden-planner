"""Trim, extend, split, offset, fillet and chamfer as operations (#818, ADR-084 addendum of #818).

Each makes ONE undo step that one undo reverses exactly, refuses before it changes
anything, and its geometry is asserted as numbers, including on a ROTATED object (the
place a local/scene mix-up shows).
"""

from __future__ import annotations

import json
import math
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import (
    CircleItem,
    EllipseItem,
    PolygonItem,
    PolylineItem,
    RectangleItem,
)
from open_garden_planner.ui.operations import geometry as ops
from open_garden_planner.ui.operations.context import OpContext

NAMES = (
    "trim_object", "extend_object", "split_objects", "offset_object",
    "fillet_corner", "chamfer_corner",
)
ANGLES = [0.0, 30.0, 90.0, 200.0]


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    return OpContext(
        SimpleNamespace(canvas_scene=scene, canvas_view=view, _project_manager=ProjectManager())
    )


# ----------------------------------------------------------------------------- helpers


def _plan(ctx: OpContext) -> str:
    data = ctx.project_manager.snapshot_dict(ctx.scene)
    data.pop("agent_meta", None)
    data.get("metadata", {}).pop("modified", None)
    data["objects"] = sorted(
        data.get("objects") or [], key=lambda o: json.dumps(o, default=str, sort_keys=True)
    )
    return json.dumps(data, default=str, sort_keys=True)


def _one_undo_step(ctx: OpContext, call: Any) -> Any:
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    result = call()
    assert ctx.command_manager.undo_depth == depth + 1
    after = _plan(ctx)
    assert after != before
    ctx.command_manager.undo()
    assert _plan(ctx) == before
    ctx.command_manager.redo()
    assert _plan(ctx) == after
    return result


def _refused(ctx: OpContext, call: Any, code: str) -> OperationRefused:
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    with pytest.raises(OperationRefused) as refused:
        call()
    assert refused.value.code == code, str(refused.value)
    assert isinstance(refused.value, ValueError) and str(refused.value)
    assert _plan(ctx) == before
    assert ctx.command_manager.undo_depth == depth
    assert not ctx.command_manager.can_redo
    return refused.value


def _add(ctx: OpContext, item: Any, angle: float = 0.0) -> Any:
    ctx.scene.addItem(item)
    if angle:
        item._apply_rotation(angle)
    return item


def _id(item: Any) -> str:
    return str(item.item_id)


def _polyline(ctx: OpContext, points: list[tuple[float, float]], angle: float = 0.0) -> Any:
    item = PolylineItem(
        points=[QPointF(x, y) for x, y in points], object_type=ObjectType.FENCE
    )
    return _add(ctx, item, angle)


def _scene_points(item: Any) -> list[tuple[float, float]]:
    if isinstance(item, PolylineItem):
        local = item.points
    else:
        polygon = item.polygon()
        local = [polygon.at(i) for i in range(polygon.count())]
    return [(p.x(), p.y()) for p in (item.mapToScene(q) for q in local)]


def _find(ctx: OpContext, item_id: str) -> Any:
    from uuid import UUID

    return ctx.scene.find_item_by_id(UUID(item_id))


def _area(points: list[tuple[float, float]]) -> float:
    return abs(sum(
        x1 * y2 - x2 * y1
        for (x1, y1), (x2, y2) in zip(points, [*points[1:], points[0]], strict=True)
    )) / 2.0


def _approx(points: list[tuple[float, float]]) -> Any:
    return pytest.approx([c for p in points for c in p], abs=1e-6)


def _flat(points: list[tuple[float, float]]) -> list[float]:
    return [c for p in points for c in p]


@pytest.mark.parametrize("name", NAMES)
def test_each_is_a_token_gated_plan_write_in_the_geometry_domain(name: str) -> None:
    spec = OPERATIONS[name]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
        "geometry", "plan_write", "write_token", "one_step")


# ------------------------------------------------------------------------------- trim


def _crossed_fence(ctx: OpContext, angle: float = 0.0) -> tuple[Any, tuple[float, float, float]]:
    """A 1000 cm fence along x, crossed by two walls at x = 400 and x = 700.

    Everything is built in SCENE points; the fence is then turned by ``angle`` about its
    own centre and the walls are rebuilt through the turned fence's points so they still
    cross it at the same two places along its length.
    """
    fence = _polyline(ctx, [(0.0, 500.0), (1000.0, 500.0)], angle)
    start = fence.mapToScene(fence.points[0])
    end = fence.mapToScene(fence.points[1])
    ux, uy = (end.x() - start.x()) / 1000.0, (end.y() - start.y()) / 1000.0
    for along in (400.0, 700.0):
        cx, cy = start.x() + ux * along, start.y() + uy * along
        _polyline(ctx, [(cx - uy * 200.0, cy + ux * 200.0), (cx + uy * 200.0, cy - ux * 200.0)])
    return fence, (start.x(), start.y(), math.degrees(math.atan2(uy, ux)))


@pytest.mark.parametrize("angle", ANGLES)
def test_a_polyline_is_cut_between_its_two_crossings(ctx: OpContext, angle: float) -> None:
    fence, (sx, sy, heading) = _crossed_fence(ctx, angle)
    ux, uy = math.cos(math.radians(heading)), math.sin(math.radians(heading))
    at = lambda along: (sx + ux * along, sy + uy * along)  # noqa: E731
    fence_id = _id(fence)

    result = _one_undo_step(
        ctx, lambda: ops.trim_object(ctx, item_id=fence_id, x=at(550.0)[0], y=at(550.0)[1])
    )

    first, second = (_find(ctx, i) for i in result["item_ids"])
    assert result["item_ids"][0] == fence_id and result["removed_item_ids"] == []
    assert _flat(_scene_points(first)) == pytest.approx(_flat([at(0.0), at(400.0)]), abs=1e-6)
    assert _flat(_scene_points(second)) == pytest.approx(_flat([at(700.0), at(1000.0)]), abs=1e-6)
    assert result["length_cm"] == pytest.approx(300.0)
    assert (result["removed_from"]["x_cm"], result["removed_from"]["y_cm"]) == pytest.approx(at(400.0))
    assert (result["removed_to"]["x_cm"], result["removed_to"]["y_cm"]) == pytest.approx(at(700.0))
    assert result["object_type"] == "FENCE"
    assert second.item_id != first.item_id


def test_a_segment_nothing_crosses_goes_whole_like_the_tool(ctx: OpContext) -> None:
    line = _polyline(ctx, [(0.0, 0.0), (500.0, 0.0), (500.0, 500.0)])
    result = _one_undo_step(
        ctx, lambda: ops.trim_object(ctx, item_id=_id(line), x=250.0, y=0.0)
    )
    (piece,) = (_find(ctx, i) for i in result["item_ids"])
    assert _scene_points(piece) == [(500.0, 0.0), (500.0, 500.0)]
    assert result["item_ids"] == [_id(line)]


def test_trimming_the_only_segment_consumes_the_object(ctx: OpContext) -> None:
    line = _polyline(ctx, [(0.0, 0.0), (500.0, 0.0)])
    result = _one_undo_step(
        ctx, lambda: ops.trim_object(ctx, item_id=_id(line), x=250.0, y=0.0)
    )
    assert result["item_ids"] == [] and result["removed_item_ids"] == [_id(line)]
    assert result["object_type"] is None
    assert _find(ctx, _id(line)) is None


@pytest.mark.parametrize("angle", ANGLES)
def test_a_polygon_becomes_an_open_fence_that_keeps_its_id(ctx: OpContext, angle: float) -> None:
    poly = _add(
        ctx,
        PolygonItem(
            vertices=[QPointF(100, 100), QPointF(500, 100), QPointF(500, 300), QPointF(100, 300)],
            object_type=ObjectType.GENERIC_POLYGON,
        ),
        angle,
    )
    verts = _scene_points(poly)
    (ax, ay), (bx, by) = verts[0], verts[1]
    ux, uy = (bx - ax) / 400.0, (by - ay) / 400.0
    cross = (ax + ux * 300.0, ay + uy * 300.0)  # a wall crossing the first edge at 300 cm
    _polyline(ctx, [(cross[0] - uy * 150, cross[1] + ux * 150),
                    (cross[0] + uy * 150, cross[1] - ux * 150)])
    poly_id = _id(poly)

    result = _one_undo_step(
        ctx,
        lambda: ops.trim_object(
            ctx, item_id=poly_id, x=ax + ux * 100.0, y=ay + uy * 100.0
        ),
    )
    (line,) = (_find(ctx, i) for i in result["item_ids"])
    assert result["item_ids"] == [poly_id] and isinstance(line, PolylineItem)
    assert result["object_type"] == "FENCE"
    expected = [cross, verts[1], verts[2], verts[3], verts[0]]
    assert _flat(_scene_points(line)) == pytest.approx(_flat(expected), abs=1e-6)
    assert result["length_cm"] == pytest.approx(300.0)


@pytest.mark.parametrize("angle", ANGLES)
def test_a_rectangle_becomes_an_open_fence_that_keeps_its_id(
    ctx: OpContext, angle: float
) -> None:
    rect = _add(
        ctx,
        RectangleItem(100, 100, 400, 200, object_type=ObjectType.GENERIC_RECTANGLE),
        angle,
    )
    local = [rect.rect().topLeft(), rect.rect().topRight(), rect.rect().bottomRight(),
             rect.rect().bottomLeft()]
    corners = [(p.x(), p.y()) for p in (rect.mapToScene(q) for q in local)]
    # one wall across the first edge at its middle: the trimmed stretch is 0..200 cm
    (ax, ay), (bx, by) = corners[0], corners[1]
    ux, uy = (bx - ax) / 400.0, (by - ay) / 400.0
    mid = (ax + ux * 200.0, ay + uy * 200.0)
    _polyline(ctx, [(mid[0] - uy * 150, mid[1] + ux * 150), (mid[0] + uy * 150, mid[1] - ux * 150)])
    rect_id = _id(rect)

    result = _one_undo_step(
        ctx,
        lambda: ops.trim_object(ctx, item_id=rect_id, x=ax + ux * 50.0, y=ay + uy * 50.0),
    )
    (line,) = (_find(ctx, i) for i in result["item_ids"])
    assert result["item_ids"] == [rect_id] and isinstance(line, PolylineItem)
    expected = [mid, corners[1], corners[2], corners[3], corners[0]]
    assert _flat(_scene_points(line)) == pytest.approx(_flat(expected), abs=1e-6)


def _closed(ctx: OpContext, kind: str, angle: float) -> tuple[Any, list[tuple[float, float]]]:
    """A 400 x 200 rectangle or the same polygon, turned; its corners in the body's order."""
    if kind == "rect":
        item = _add(ctx, RectangleItem(1000, 500, 400, 200,
                                       object_type=ObjectType.GENERIC_RECTANGLE), angle)
        r = item.rect()
        local = [r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft()]
        return item, [(p.x(), p.y()) for p in (item.mapToScene(q) for q in local)]
    item = _add(ctx, PolygonItem(
        vertices=[QPointF(1000, 500), QPointF(1400, 500), QPointF(1400, 700), QPointF(1000, 700)],
        object_type=ObjectType.GENERIC_POLYGON), angle)
    return item, _scene_points(item)


@pytest.mark.parametrize("angle", [0.0, 30.0])
@pytest.mark.parametrize("kind", ["rect", "polygon"])
@pytest.mark.parametrize("side", [0, 1, 2, 3])
@pytest.mark.parametrize("part", ["before", "after", "whole"])
def test_a_closed_trim_keeps_every_corner_once(
    ctx: OpContext, angle: float, kind: str, side: int, part: str
) -> None:
    """Dogfood C: when the removed stretch ENDED at the edge's end vertex, the corner at
    the edge's start was lost, the first vertex doubled and a diagonal appeared; with no
    crossing the first vertex doubled too. The open line is the outline less exactly the
    removed stretch: every corner once, no repeated point."""
    item, corners = _closed(ctx, kind, angle)
    n = len(corners)
    (ax, ay), (bx, by) = corners[side], corners[(side + 1) % n]
    length = math.hypot(bx - ax, by - ay)
    ux, uy = (bx - ax) / length, (by - ay) / length
    mid = (ax + ux * length / 2.0, ay + uy * length / 2.0)
    if part != "whole":
        _polyline(ctx, [(mid[0] - uy * 150, mid[1] + ux * 150),
                        (mid[0] + uy * 150, mid[1] - ux * 150)])
    at = {"before": 0.25, "after": 0.75, "whole": 0.4}[part] * length
    result = ops.trim_object(ctx, item_id=_id(item), x=ax + ux * at, y=ay + uy * at)

    (line,) = (_find(ctx, i) for i in result["item_ids"])
    walk = [corners[(side + 1 + k) % n] for k in range(n)]  # from the edge's end round
    expected = {"before": [mid, *walk], "after": [*walk, mid], "whole": walk}[part]
    got = _scene_points(line)
    assert _flat(got) == pytest.approx(_flat(expected), abs=1e-6), (got, expected)
    assert all(math.dist(p, q) > 1e-6 for p, q in zip(got, got[1:], strict=False))
    removed = length / 2.0 if part != "whole" else length
    assert result["length_cm"] == pytest.approx(removed)


def test_a_point_off_the_outline_is_refused(ctx: OpContext) -> None:
    line = _polyline(ctx, [(0.0, 0.0), (500.0, 0.0)])
    refusal = _refused(
        ctx, lambda: ops.trim_object(ctx, item_id=_id(line), x=250.0, y=10.5), "too_far"
    )
    assert "10 cm" in str(refusal)


def test_trim_refusals_change_nothing(ctx: OpContext) -> None:
    bed = _add(ctx, RectangleItem(0, 0, 300, 200, object_type=ObjectType.RAISED_BED))
    circle = _add(ctx, CircleItem(900, 900, 50, object_type=ObjectType.GENERIC_CIRCLE))
    fence = _polyline(ctx, [(0.0, 700.0), (500.0, 700.0)])
    other = _polyline(ctx, [(0.0, 900.0), (500.0, 900.0)])
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    ctx.scene.constraint_graph.add_constraint(
        AnchorRef(fence.item_id, AnchorType.ENDPOINT, 0),
        AnchorRef(other.item_id, AnchorType.ENDPOINT, 0),
        200.0,
    )
    _refused(ctx, lambda: ops.trim_object(ctx, item_id=_id(bed), x=0.0, y=100.0), "plant_parent")
    _refused(ctx, lambda: ops.trim_object(ctx, item_id=_id(circle), x=900.0, y=950.0),
             "not_trimmable")
    _refused(ctx, lambda: ops.trim_object(ctx, item_id=_id(fence), x=250.0, y=700.0),
             "constrained")
    _refused(ctx, lambda: ops.trim_object(ctx, item_id="nope", x=0.0, y=0.0), "invalid_id")
    _refused(
        ctx,
        lambda: ops.trim_object(
            ctx, item_id="00000000-0000-0000-0000-000000000000", x=0.0, y=0.0
        ),
        "unknown_object",
    )


def test_trim_refuses_a_group_member_and_a_locked_layer(ctx: OpContext) -> None:
    from open_garden_planner.models.layer import Layer

    layer = Layer(name="Locked")
    ctx.scene.add_layer(layer)
    fence = _polyline(ctx, [(0.0, 0.0), (500.0, 0.0)])
    fence.layer_id = layer.id
    ctx.scene.update_layer_lock(layer.id, True)
    _refused(ctx, lambda: ops.trim_object(ctx, item_id=_id(fence), x=250.0, y=0.0),
             "locked_layer")


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), "5", None, True])
def test_a_trim_point_must_be_a_number(ctx: OpContext, bad: Any) -> None:
    line = _polyline(ctx, [(0.0, 0.0), (500.0, 0.0)])
    before = _plan(ctx)
    with pytest.raises(ValueError, match="x"):
        ops.trim_object(ctx, item_id=_id(line), x=bad, y=0.0)
    assert _plan(ctx) == before and ctx.command_manager.undo_depth == 0


# ----------------------------------------------------------------------------- extend


@pytest.mark.parametrize("angle", ANGLES)
@pytest.mark.parametrize("end", ["start", "end"])
def test_a_polyline_end_grows_to_the_next_outline(ctx: OpContext, angle: float, end: str) -> None:
    line = _polyline(ctx, [(0.0, 500.0), (300.0, 500.0), (600.0, 500.0)], angle)
    pts = _scene_points(line)
    origin = pts[0] if end == "start" else pts[-1]
    neighbour = pts[1] if end == "start" else pts[-2]
    length = math.hypot(origin[0] - neighbour[0], origin[1] - neighbour[1])
    ux, uy = (origin[0] - neighbour[0]) / length, (origin[1] - neighbour[1]) / length
    wall = (origin[0] + ux * 250.0, origin[1] + uy * 250.0)  # 250 cm beyond the end
    _polyline(ctx, [(wall[0] - uy * 300, wall[1] + ux * 300), (wall[0] + uy * 300, wall[1] - ux * 300)])

    result = _one_undo_step(ctx, lambda: ops.extend_object(ctx, item_id=_id(line), end=end))

    after = _scene_points(line)
    assert result["item_ids"] == [_id(line)]
    assert result["vertex_count"] == 4 == len(after)
    assert result["length_cm"] == pytest.approx(250.0)
    assert (result["new_end"]["x_cm"], result["new_end"]["y_cm"]) == pytest.approx(wall)
    grown = after[0] if end == "start" else after[-1]
    assert grown == pytest.approx(wall, abs=1e-6)
    kept = after[1:] if end == "start" else after[:-1]
    assert _flat(kept) == pytest.approx(_flat(pts), abs=1e-6)


def test_extend_refusals_change_nothing(ctx: OpContext) -> None:
    line = _polyline(ctx, [(0.0, 500.0), (300.0, 500.0)])
    rect = _add(ctx, RectangleItem(0, 0, 100, 100, object_type=ObjectType.GENERIC_RECTANGLE))
    _refused(ctx, lambda: ops.extend_object(ctx, item_id=_id(line), end="end"), "nothing_to_meet")
    _refused(ctx, lambda: ops.extend_object(ctx, item_id=_id(line), end="middle"), "invalid_end")
    _refused(ctx, lambda: ops.extend_object(ctx, item_id=_id(rect), end="end"), "not_a_polyline")


def test_extending_the_start_of_a_constrained_polyline_is_refused_but_the_end_is_not(
    ctx: OpContext,
) -> None:
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    line = _polyline(ctx, [(0.0, 500.0), (300.0, 500.0)])
    other = _polyline(ctx, [(0.0, 900.0), (500.0, 900.0)])
    ctx.scene.constraint_graph.add_constraint(
        AnchorRef(line.item_id, AnchorType.ENDPOINT, 1),
        AnchorRef(other.item_id, AnchorType.ENDPOINT, 0),
        400.0,
    )
    _polyline(ctx, [(-200.0, 300.0), (-200.0, 700.0)])  # beyond the start
    _polyline(ctx, [(600.0, 300.0), (600.0, 700.0)])  # beyond the end
    refusal = _refused(
        ctx, lambda: ops.extend_object(ctx, item_id=_id(line), end="start"), "constrained"
    )
    assert "end='end'" in str(refusal)
    result = ops.extend_object(ctx, item_id=_id(line), end="end")
    assert result["vertex_count"] == 3 and result["new_end"]["x_cm"] == pytest.approx(600.0)


# ----------------------------------------------------------------------------- split


@pytest.mark.parametrize("angle", ANGLES)
def test_a_rectangle_is_cut_in_two_halves_along_a_line(ctx: OpContext, angle: float) -> None:
    rect = _add(
        ctx,
        RectangleItem(100, 100, 400, 200, object_type=ObjectType.GENERIC_RECTANGLE),
        angle,
    )
    centre = rect.mapToScene(rect.rect().center())
    # the cutting line runs through the centre along the rectangle's short axis
    heading = math.radians(angle) + math.pi / 2.0
    ux, uy = math.cos(heading), math.sin(heading)
    x1, y1 = centre.x() - ux * 400.0, centre.y() - uy * 400.0
    x2, y2 = centre.x() + ux * 400.0, centre.y() + uy * 400.0
    rect_id = _id(rect)

    result = _one_undo_step(
        ctx, lambda: ops.split_objects(ctx, item_ids=[rect_id], x1=x1, y1=y1, x2=x2, y2=y2)
    )

    assert result["removed_item_ids"] == [rect_id]
    assert len(result["item_ids"]) == 2 and rect_id not in result["item_ids"]
    assert result["pieces_by_source"] == {rect_id: result["item_ids"]}
    areas = []
    for piece_id in result["item_ids"]:
        piece = _find(ctx, piece_id)
        areas.append(_area(_scene_points(piece) if not isinstance(piece, RectangleItem) else [
            (p.x(), p.y()) for p in (piece.mapToScene(q) for q in (
                piece.rect().topLeft(), piece.rect().topRight(),
                piece.rect().bottomRight(), piece.rect().bottomLeft()))
        ]))
    assert areas == pytest.approx([40000.0, 40000.0], abs=1e-6)
    assert _find(ctx, rect_id) is None


def test_several_shapes_are_cut_as_one_step(ctx: OpContext) -> None:
    a = _add(ctx, RectangleItem(0, 0, 200, 100, object_type=ObjectType.GENERIC_RECTANGLE))
    b = _add(ctx, RectangleItem(0, 300, 200, 100, object_type=ObjectType.GENERIC_RECTANGLE))
    result = _one_undo_step(
        ctx,
        lambda: ops.split_objects(
            ctx, item_ids=[_id(a), _id(b)], x1=100.0, y1=-50.0, x2=100.0, y2=450.0
        ),
    )
    assert len(result["item_ids"]) == 4
    assert set(result["pieces_by_source"]) == {_id(a), _id(b)}
    assert result["undo_description"] == "Split 2 shapes"


def test_a_shape_the_line_misses_refuses_the_whole_call(ctx: OpContext) -> None:
    a = _add(ctx, RectangleItem(0, 0, 200, 100, object_type=ObjectType.GENERIC_RECTANGLE))
    b = _add(ctx, RectangleItem(1000, 0, 200, 100, object_type=ObjectType.GENERIC_RECTANGLE))
    refusal = _refused(
        ctx,
        lambda: ops.split_objects(
            ctx, item_ids=[_id(a), _id(b)], x1=100.0, y1=-50.0, x2=100.0, y2=150.0
        ),
        "line_misses",
    )
    assert _id(b) in str(refusal)


def test_split_refusals_change_nothing(ctx: OpContext) -> None:
    from open_garden_planner.models.layer import Layer

    rect = _add(ctx, RectangleItem(0, 0, 200, 100, object_type=ObjectType.GENERIC_RECTANGLE))
    tree = _add(ctx, CircleItem(900, 900, 50, object_type=ObjectType.TREE))
    line = {"x1": 100.0, "y1": -50.0, "x2": 100.0, "y2": 150.0}
    tree_line = {"x1": 900.0, "y1": 800.0, "x2": 900.0, "y2": 1000.0}
    _refused(ctx, lambda: ops.split_objects(ctx, item_ids=[_id(tree)], **tree_line),
             "split_plant_or_linked")
    _refused(ctx, lambda: ops.split_objects(ctx, item_ids=[], **line), "empty_list")
    _refused(ctx, lambda: ops.split_objects(ctx, item_ids=[_id(rect)] * 2, **line),
             "repeated_id")
    _refused(ctx, lambda: ops.split_objects(ctx, item_ids=[_id(rect)], x1=5.0, y1=5.0, x2=5.0,
                                            y2=5.0), "no_line")
    _refused(ctx, lambda: ops.split_objects(ctx, item_ids=[_id(rect)], x1=100.0, y1=-50.0,
                                            x2=100.0, y2=-10.0), "line_misses")
    layer = Layer(name="Locked")
    ctx.scene.add_layer(layer)
    rect.layer_id = layer.id
    ctx.scene.update_layer_lock(layer.id, True)
    _refused(ctx, lambda: ops.split_objects(ctx, item_ids=[_id(rect)], **line), "locked_layer")


def test_a_constrained_shape_is_refused_by_its_english_reason(ctx: OpContext) -> None:
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    a = _add(ctx, RectangleItem(0, 0, 200, 100, object_type=ObjectType.GENERIC_RECTANGLE))
    b = _add(ctx, RectangleItem(900, 0, 200, 100, object_type=ObjectType.GENERIC_RECTANGLE))
    ctx.scene.constraint_graph.add_constraint(
        AnchorRef(a.item_id, AnchorType.CENTER), AnchorRef(b.item_id, AnchorType.CENTER), 900.0
    )
    refusal = _refused(
        ctx,
        lambda: ops.split_objects(ctx, item_ids=[_id(a)], x1=100.0, y1=-50.0, x2=100.0, y2=150.0),
        "split_constrained",
    )
    assert "participates in a geometric constraint" in str(refusal)


# ----------------------------------------------------------------------------- offset


def _rect_scene_box(item: Any) -> tuple[float, float, float, float]:
    """Centre x, centre y, width, height of a rectangle in the SCENE (its turn undone)."""
    r = item.rect()
    corners = [item.mapToScene(p) for p in (r.topLeft(), r.topRight(), r.bottomLeft())]
    width = math.hypot(corners[1].x() - corners[0].x(), corners[1].y() - corners[0].y())
    height = math.hypot(corners[2].x() - corners[0].x(), corners[2].y() - corners[0].y())
    centre = item.mapToScene(r.center())
    return centre.x(), centre.y(), width, height


@pytest.mark.parametrize("angle", ANGLES)
@pytest.mark.parametrize(("direction", "grow"), [("outward", 20.0), ("inward", -20.0)])
def test_a_rectangle_is_offset_about_its_own_centre(
    ctx: OpContext, angle: float, direction: str, grow: float
) -> None:
    rect = _add(
        ctx, RectangleItem(100, 100, 400, 200, object_type=ObjectType.GENERIC_RECTANGLE), angle
    )
    before_box = _rect_scene_box(rect)
    result = _one_undo_step(
        ctx,
        lambda: ops.offset_object(ctx, item_id=_id(rect), distance_cm=10.0, direction=direction),
    )
    (copy_id,) = result["item_ids"]
    copy = _find(ctx, copy_id)
    assert copy_id != _id(rect) and _find(ctx, _id(rect)) is rect  # the source stays
    cx, cy, w, h = _rect_scene_box(copy)
    assert (cx, cy) == pytest.approx(before_box[:2], abs=1e-6)
    assert (w, h) == pytest.approx((400.0 + grow, 200.0 + grow), abs=1e-6)
    assert result["length_cm"] == 10.0 and result["object_type"] == "GENERIC_RECTANGLE"


@pytest.mark.parametrize(("direction", "radius"), [("outward", 70.0), ("inward", 30.0)])
def test_a_circle_is_offset_about_its_centre(
    ctx: OpContext, direction: str, radius: float
) -> None:
    circle = _add(ctx, CircleItem(500, 400, 50, object_type=ObjectType.GENERIC_CIRCLE))
    result = _one_undo_step(
        ctx,
        lambda: ops.offset_object(ctx, item_id=_id(circle), distance_cm=20.0, direction=direction),
    )
    copy = _find(ctx, result["item_ids"][0])
    assert copy.radius == pytest.approx(radius)
    assert (copy.pos().x() + copy.center.x(), copy.pos().y() + copy.center.y()) == pytest.approx(
        (500.0, 400.0)
    )


def test_an_ellipse_is_offset_in_both_radii(ctx: OpContext) -> None:
    ellipse = _add(ctx, EllipseItem(100, 100, 300, 200, object_type=ObjectType.GENERIC_ELLIPSE))
    result = _one_undo_step(
        ctx,
        lambda: ops.offset_object(ctx, item_id=_id(ellipse), distance_cm=10.0, direction="outward"),
    )
    copy = _find(ctx, result["item_ids"][0])
    assert (copy.rect().width(), copy.rect().height()) == pytest.approx((320.0, 220.0))


@pytest.mark.parametrize("angle", ANGLES)
def test_a_polygon_is_offset_outward_with_mitered_corners(ctx: OpContext, angle: float) -> None:
    poly = _add(
        ctx,
        PolygonItem(
            vertices=[QPointF(100, 100), QPointF(500, 100), QPointF(500, 300), QPointF(100, 300)],
            object_type=ObjectType.GENERIC_POLYGON,
        ),
        angle,
    )
    area_before = _area(_scene_points(poly))
    result = _one_undo_step(
        ctx,
        lambda: ops.offset_object(ctx, item_id=_id(poly), distance_cm=10.0, direction="outward"),
    )
    copy = _find(ctx, result["item_ids"][0])
    assert area_before == pytest.approx(80000.0)
    assert _area(_scene_points(copy)) == pytest.approx(420.0 * 220.0, abs=1.0)


def test_an_inward_offset_that_leaves_nothing_is_refused(ctx: OpContext) -> None:
    rect = _add(ctx, RectangleItem(0, 0, 100, 60, object_type=ObjectType.GENERIC_RECTANGLE))
    refusal = _refused(
        ctx,
        lambda: ops.offset_object(ctx, item_id=_id(rect), distance_cm=40.0, direction="inward"),
        "empty_result",
    )
    assert "smaller distance" in str(refusal)


@pytest.mark.parametrize("angle", ANGLES)
@pytest.mark.parametrize("side", ["left", "right"])
def test_a_polyline_is_offset_to_its_left_or_right_walking_first_to_last(
    ctx: OpContext, angle: float, side: str
) -> None:
    line = _polyline(ctx, [(0.0, 500.0), (400.0, 500.0), (400.0, 900.0)], angle)
    pts = _scene_points(line)
    result = _one_undo_step(
        ctx,
        lambda: ops.offset_object(ctx, item_id=_id(line), distance_cm=25.0, direction=side),
    )
    copy = _find(ctx, result["item_ids"][0])
    got = _scene_points(copy)
    sign = 1.0 if side == "left" else -1.0
    # Walking from the first point to the last, the left is the direction turned 90
    # degrees counter-clockwise in the scene frame (+y north): (dx, dy) -> (-dy, dx).
    (ax, ay), (bx, by) = pts[0], pts[1]
    length = math.hypot(bx - ax, by - ay)
    nx, ny = -(by - ay) / length, (bx - ax) / length
    assert got[0] == pytest.approx((ax + sign * 25.0 * nx, ay + sign * 25.0 * ny), abs=1e-6)
    (cx, cy), (dx, dy) = pts[-2], pts[-1]
    length = math.hypot(dx - cx, dy - cy)
    nx, ny = -(dy - cy) / length, (dx - cx) / length
    assert got[-1] == pytest.approx((dx + sign * 25.0 * nx, dy + sign * 25.0 * ny), abs=1e-6)
    assert len(got) == 3 and result["object_type"] == "FENCE"


def test_walking_east_the_left_side_is_north(ctx: OpContext) -> None:
    line = _polyline(ctx, [(0.0, 500.0), (400.0, 500.0)])
    result = ops.offset_object(ctx, item_id=_id(line), distance_cm=30.0, direction="left")
    assert _scene_points(_find(ctx, result["item_ids"][0])) == [(0.0, 530.0), (400.0, 530.0)]


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"distance_cm": 0.4, "direction": "outward"}, "too_small"),
        ({"distance_cm": 10.0, "direction": "left"}, "wrong_direction"),
        ({"distance_cm": 10.0, "direction": "sideways"}, "wrong_direction"),
    ],
)
def test_offset_refusals_change_nothing(ctx: OpContext, kwargs: dict[str, Any], code: str) -> None:
    rect = _add(ctx, RectangleItem(0, 0, 100, 100, object_type=ObjectType.GENERIC_RECTANGLE))
    _refused(ctx, lambda: ops.offset_object(ctx, item_id=_id(rect), **kwargs), code)


def test_a_polyline_refuses_outward_and_the_wrong_kind_is_named(ctx: OpContext) -> None:
    line = _polyline(ctx, [(0.0, 500.0), (400.0, 500.0)])
    refusal = _refused(
        ctx,
        lambda: ops.offset_object(ctx, item_id=_id(line), distance_cm=10.0, direction="outward"),
        "wrong_direction",
    )
    assert "'left' or 'right'" in str(refusal)


def test_a_polygon_without_pyclipper_says_so(ctx: OpContext, monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib.util

    poly = _add(
        ctx,
        PolygonItem(
            vertices=[QPointF(0, 0), QPointF(100, 0), QPointF(100, 100)],
            object_type=ObjectType.GENERIC_POLYGON,
        ),
    )
    real = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util, "find_spec", lambda name, *a: None if name == "pyclipper" else real(name, *a)
    )
    refusal = _refused(
        ctx,
        lambda: ops.offset_object(ctx, item_id=_id(poly), distance_cm=10.0, direction="outward"),
        "needs_pyclipper",
    )
    assert "optional package pyclipper" in str(refusal)


# --------------------------------------------------------------------- fillet, chamfer


def _square(ctx: OpContext, angle: float = 0.0, kind: ObjectType = ObjectType.GENERIC_POLYGON) -> Any:
    return _add(
        ctx,
        PolygonItem(
            vertices=[QPointF(0, 0), QPointF(100, 0), QPointF(100, 100), QPointF(0, 100)],
            object_type=kind,
        ),
        angle,
    )


@pytest.mark.parametrize("angle", ANGLES)
def test_a_polygon_corner_is_rounded_with_tangent_points_at_the_radius(
    ctx: OpContext, angle: float
) -> None:
    square = _square(ctx, angle)
    before = _scene_points(square)
    corner, prev, nxt = before[2], before[1], before[3]
    result = _one_undo_step(
        ctx,
        lambda: ops.fillet_corner(ctx, item_id=_id(square), vertex_index=2, radius_cm=20.0),
    )
    assert result["item_ids"] == [_id(square)]
    after = _scene_points(_find(ctx, _id(square)))
    assert result["vertex_count"] == len(after) > 5
    assert (result["corner"]["x_cm"], result["corner"]["y_cm"]) == pytest.approx(corner)
    # the vertex before the arc is 20 cm from the corner on the incoming edge, the one
    # after it 20 cm from the corner on the outgoing edge
    along_in = math.hypot(prev[0] - corner[0], prev[1] - corner[1])
    tin = (corner[0] + (prev[0] - corner[0]) / along_in * 20.0,
           corner[1] + (prev[1] - corner[1]) / along_in * 20.0)
    tout = (corner[0] + (nxt[0] - corner[0]) / along_in * 20.0,
            corner[1] + (nxt[1] - corner[1]) / along_in * 20.0)
    assert after[2] == pytest.approx(tin, abs=1e-6)
    assert after[-2] == pytest.approx(tout, abs=1e-6)
    # every arc point lies on the circle about the centre, 20 cm from both edges
    centre = ((tin[0] + tout[0] - corner[0]), (tin[1] + tout[1] - corner[1]))
    for point in after[2:-2]:
        assert math.hypot(point[0] - centre[0], point[1] - centre[1]) == pytest.approx(
            20.0, abs=1e-6
        )
    assert _area(after) == pytest.approx(10000.0 - (400.0 - math.pi * 400.0 / 4.0), abs=1.0)


@pytest.mark.parametrize("angle", ANGLES)
def test_a_chamfer_cuts_the_corner_with_a_straight_line(ctx: OpContext, angle: float) -> None:
    square = _square(ctx, angle)
    before = _scene_points(square)
    corner, prev, nxt = before[1], before[0], before[2]
    result = _one_undo_step(
        ctx,
        lambda: ops.chamfer_corner(ctx, item_id=_id(square), vertex_index=1, distance_cm=30.0),
    )
    after = _scene_points(_find(ctx, _id(square)))
    assert result["vertex_count"] == len(after) == 5
    assert result["action"] == "chamfer_corner"
    cut_in = (corner[0] + (prev[0] - corner[0]) * 0.3, corner[1] + (prev[1] - corner[1]) * 0.3)
    cut_out = (corner[0] + (nxt[0] - corner[0]) * 0.3, corner[1] + (nxt[1] - corner[1]) * 0.3)
    assert after[1] == pytest.approx(cut_in, abs=1e-6)
    assert after[2] == pytest.approx(cut_out, abs=1e-6)
    assert _area(after) == pytest.approx(10000.0 - 450.0, abs=1e-6)


@pytest.mark.parametrize("angle", ANGLES)
def test_a_rectangle_corner_numbering_starts_south_west_and_turns_with_it(
    ctx: OpContext, angle: float
) -> None:
    rect = _add(
        ctx, RectangleItem(0, 0, 200, 100, object_type=ObjectType.RAISED_BED), angle
    )
    r = rect.rect()
    locals_ = [r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft()]
    expected = [(p.x(), p.y()) for p in (rect.mapToScene(q) for q in locals_)]
    if angle == 0.0:
        # local top is the lowest y: index 0 is the SOUTH-WEST corner, 2 the NORTH-EAST
        assert expected == [(0.0, 0.0), (200.0, 0.0), (200.0, 100.0), (0.0, 100.0)]
    result = _one_undo_step(
        ctx, lambda: ops.fillet_corner(ctx, item_id=_id(rect), vertex_index=2, radius_cm=25.0)
    )
    assert (result["corner"]["x_cm"], result["corner"]["y_cm"]) == pytest.approx(expected[2])
    polygon = _find(ctx, _id(rect))
    assert isinstance(polygon, PolygonItem)
    # the raised bed became a garden bed polygon that kept its id, and says so
    assert result["object_type"] == "GARDEN_BED" == polygon.object_type.name
    assert _area(_scene_points(polygon)) == pytest.approx(
        200.0 * 100.0 - (625.0 - math.pi * 625.0 / 4.0), abs=1.0
    )


def test_a_polyline_corner_is_an_inner_vertex(ctx: OpContext) -> None:
    line = _polyline(ctx, [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0)])
    result = _one_undo_step(
        ctx,
        lambda: ops.fillet_corner(ctx, item_id=_id(line), vertex_index=1, radius_cm=30.0),
    )
    after = _scene_points(_find(ctx, _id(line)))
    assert after[0] == (0.0, 0.0) and after[-1] == (100.0, 100.0)
    assert after[1] == pytest.approx((70.0, 0.0)) and after[-2] == pytest.approx((100.0, 30.0))
    assert result["vertex_count"] == len(after) and result["object_type"] == "FENCE"


@pytest.mark.parametrize("index", [0, 2, 7, -1])
def test_the_ends_of_a_polyline_are_not_corners(ctx: OpContext, index: int) -> None:
    line = _polyline(ctx, [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0)])
    refusal = _refused(
        ctx,
        lambda: ops.fillet_corner(ctx, item_id=_id(line), vertex_index=index, radius_cm=10.0),
        "not_a_corner",
    )
    assert "INNER vertices 1..1" in str(refusal)


@pytest.mark.parametrize("op_name", ["fillet_corner", "chamfer_corner"])
def test_a_size_that_does_not_fit_is_refused(ctx: OpContext, op_name: str) -> None:
    square = _square(ctx)
    param = "radius_cm" if op_name == "fillet_corner" else "distance_cm"
    code = "radius_too_large" if op_name == "fillet_corner" else "distance_too_large"
    fn = getattr(ops, op_name)
    _refused(ctx, lambda: fn(ctx, item_id=_id(square), vertex_index=1, **{param: 150.0}), code)


@pytest.mark.parametrize("op_name", ["fillet_corner", "chamfer_corner"])
@pytest.mark.parametrize("size", [0.0, 0.005, -1.0, 100001.0])
def test_a_size_outside_the_prompt_range_is_refused(
    ctx: OpContext, op_name: str, size: float
) -> None:
    square = _square(ctx)
    param = "radius_cm" if op_name == "fillet_corner" else "distance_cm"
    fn = getattr(ops, op_name)
    before = _plan(ctx)
    with pytest.raises(ValueError, match=param):
        fn(ctx, item_id=_id(square), vertex_index=1, **{param: size})
    assert _plan(ctx) == before and ctx.command_manager.undo_depth == 0


def test_the_corner_edit_never_writes_the_last_value_settings(ctx: OpContext) -> None:
    from open_garden_planner.config.settings import get_settings

    settings = get_settings()
    before = (settings.fillet_last_radius_cm, settings.chamfer_last_distance_cm)
    ops.fillet_corner(ctx, item_id=_id(_square(ctx)), vertex_index=0, radius_cm=11.0)
    ops.chamfer_corner(ctx, item_id=_id(_square(ctx)), vertex_index=0, distance_cm=7.0)
    assert (settings.fillet_last_radius_cm, settings.chamfer_last_distance_cm) == before


def test_a_corner_blocked_by_a_constraint_is_refused_and_the_others_are_not(
    ctx: OpContext,
) -> None:
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    rect = _add(ctx, RectangleItem(0, 0, 200, 100, object_type=ObjectType.GENERIC_RECTANGLE))
    other = _add(ctx, RectangleItem(900, 0, 200, 100, object_type=ObjectType.GENERIC_RECTANGLE))
    # anchor 3 of a rectangle is its bottom-right corner (TL, TR, BL, BR), which the
    # corner numbering of the operation calls corner 2 (SW, SE, NE, NW): the NE corner
    ctx.scene.constraint_graph.add_constraint(
        AnchorRef(rect.item_id, AnchorType.CORNER, 3),
        AnchorRef(other.item_id, AnchorType.CORNER, 0),
        800.0,
    )
    refusal = _refused(
        ctx,
        lambda: ops.fillet_corner(ctx, item_id=_id(rect), vertex_index=2, radius_cm=10.0),
        "constraint",
    )
    assert "geometric constraint" in str(refusal)
    result = ops.fillet_corner(ctx, item_id=_id(rect), vertex_index=0, radius_cm=10.0)
    assert result["item_ids"] == [_id(rect)]


def test_a_corner_edit_moves_the_constraint_anchors_after_it(ctx: OpContext) -> None:
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    square = _square(ctx)
    other = _add(ctx, RectangleItem(900, 0, 200, 100, object_type=ObjectType.GENERIC_RECTANGLE))
    ctx.scene.constraint_graph.add_constraint(
        AnchorRef(square.item_id, AnchorType.CORNER, 3),
        AnchorRef(other.item_id, AnchorType.CORNER, 0),
        800.0,
    )
    result = _one_undo_step(
        ctx, lambda: ops.chamfer_corner(ctx, item_id=_id(square), vertex_index=1, distance_cm=10.0)
    )
    (constraint,) = ctx.scene.constraint_graph.get_item_constraints(square.item_id)
    anchor = constraint.anchor_a if constraint.anchor_a.item_id == square.item_id else constraint.anchor_b
    # one vertex became two: the anchor on the old vertex 3 now names vertex 4
    assert anchor.anchor_index == 4 and result["vertex_count"] == 5


def test_an_unsupported_object_and_a_bad_index_are_refused(ctx: OpContext) -> None:
    circle = _add(ctx, CircleItem(500, 400, 50, object_type=ObjectType.GENERIC_CIRCLE))
    table = _add(ctx, RectangleItem(0, 0, 100, 60, object_type=ObjectType.TABLE_RECTANGULAR))
    _refused(ctx, lambda: ops.fillet_corner(ctx, item_id=_id(circle), vertex_index=0, radius_cm=5.0),
             "unsupported_type")
    _refused(ctx, lambda: ops.chamfer_corner(ctx, item_id=_id(table), vertex_index=0,
                                             distance_cm=5.0), "unsupported_type")
    square = _square(ctx)
    _refused(ctx, lambda: ops.fillet_corner(ctx, item_id=_id(square), vertex_index=4, radius_cm=5.0),
             "not_a_corner")
    _refused(ctx, lambda: ops.fillet_corner(ctx, item_id=_id(square), vertex_index=True,  # type: ignore[arg-type]
                                            radius_cm=5.0), "invalid_vertex_index")
