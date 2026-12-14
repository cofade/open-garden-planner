"""The curve, helper-geometry and text operations of #818 (ADR-084 addendum of #818).

``create_construction_line``, ``create_construction_circle``, ``create_text``,
``create_arc``, ``create_bezier`` and ``set_curve_geometry``: each makes ONE undo step,
refuses before it changes anything, and its geometry is asserted as numbers.
"""

from __future__ import annotations

import json
import math
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.models.layer import Layer
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import (
    ArcItem,
    BezierItem,
    ConstructionCircleItem,
    ConstructionLineItem,
    RectangleItem,
    TextItem,
)
from open_garden_planner.ui.operations import geometry as ops
from open_garden_planner.ui.operations import objects as object_ops
from open_garden_planner.ui.operations.context import OpContext

NAMES = (
    "create_construction_line",
    "create_construction_circle",
    "create_text",
    "create_arc",
    "create_bezier",
    "set_curve_geometry",
)


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    return OpContext(
        SimpleNamespace(canvas_scene=scene, canvas_view=view, _project_manager=ProjectManager())
    )


def _plan(ctx: OpContext) -> str:
    data = ctx.project_manager.snapshot_dict(ctx.scene)
    data.pop("agent_meta", None)
    data.get("metadata", {}).pop("modified", None)
    # Items of equal depth (the helper geometry) come back in scene order, which an
    # undo of a delete may change: the plan is the SET of its objects.
    data["objects"] = sorted(data.get("objects") or [], key=lambda o: json.dumps(o, default=str, sort_keys=True))
    return json.dumps(data, default=str, sort_keys=True)


def _items(ctx: OpContext, kind: type) -> list[Any]:
    return [i for i in ctx.scene.items() if isinstance(i, kind)]


def _unchanged(ctx: OpContext, call: Any, code: str) -> OperationRefused:
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    with pytest.raises(OperationRefused) as refused:
        call()
    assert refused.value.code == code
    assert isinstance(refused.value, ValueError) and str(refused.value)
    assert _plan(ctx) == before
    assert ctx.command_manager.undo_depth == depth
    assert not ctx.command_manager.can_redo
    return refused.value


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


@pytest.mark.parametrize("name", NAMES)
def test_each_is_a_token_gated_plan_write_in_the_geometry_domain(name: str) -> None:
    spec = OPERATIONS[name]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
        "geometry", "plan_write", "write_token", "one_step")


# ------------------------------------------------------------ construction geometry


def test_a_construction_line_is_one_step_with_its_two_points(ctx: OpContext) -> None:
    result = _one_undo_step(
        ctx, lambda: ops.create_construction_line(ctx, x1=100.0, y1=200.0, x2=400.0, y2=600.0)
    )
    (line,) = _items(ctx, ConstructionLineItem)
    assert result["item_id"] == str(line.item_id)
    assert result["kind"] == "construction_line"
    assert result["length_cm"] == pytest.approx(500.0)
    assert (line.p1.x(), line.p1.y(), line.p2.x(), line.p2.y()) == (100.0, 200.0, 400.0, 600.0)


@pytest.mark.parametrize("length", [0.0, 0.3, 0.5])
def test_a_construction_line_must_be_longer_than_half_a_centimetre(
    ctx: OpContext, length: float
) -> None:
    _unchanged(
        ctx,
        lambda: ops.create_construction_line(ctx, x1=100.0, y1=100.0, x2=100.0 + length, y2=100.0),
        "too_short",
    )


@pytest.mark.parametrize("bad", [math.nan, math.inf, "7", None, True])
def test_a_construction_line_refuses_a_value_that_is_not_a_number(
    ctx: OpContext, bad: Any
) -> None:
    before = _plan(ctx)
    with pytest.raises(ValueError, match="x2"):
        ops.create_construction_line(ctx, x1=0.0, y1=0.0, x2=bad, y2=5.0)
    assert _plan(ctx) == before and ctx.command_manager.undo_depth == 0


def test_a_construction_circle_is_one_step_with_centre_and_radius(ctx: OpContext) -> None:
    result = _one_undo_step(
        ctx, lambda: ops.create_construction_circle(ctx, x=700.0, y=500.0, radius_cm=300.0)
    )
    (circle,) = _items(ctx, ConstructionCircleItem)
    assert result["item_id"] == str(circle.item_id)
    assert result["radius_cm"] == 300.0
    assert (circle.center.x(), circle.center.y(), circle.radius) == (700.0, 500.0, 300.0)


@pytest.mark.parametrize("radius", [0.0, -3.0, 0.5])
def test_a_construction_circle_radius_must_exceed_half_a_centimetre(
    ctx: OpContext, radius: float
) -> None:
    _unchanged(
        ctx,
        lambda: ops.create_construction_circle(ctx, x=10.0, y=10.0, radius_cm=radius),
        "radius_too_small",
    )


def test_a_construction_circle_refuses_an_absurd_radius(ctx: OpContext) -> None:
    before = _plan(ctx)
    with pytest.raises(ValueError, match="radius_cm"):
        ops.create_construction_circle(ctx, x=10.0, y=10.0, radius_cm=1e9)
    assert _plan(ctx) == before and ctx.command_manager.undo_depth == 0


def test_helper_geometry_can_be_found_read_and_deleted_by_id(ctx: OpContext) -> None:
    line = ops.create_construction_line(ctx, x1=0.0, y1=0.0, x2=100.0, y2=0.0)["item_id"]
    circle = ops.create_construction_circle(ctx, x=50.0, y=50.0, radius_cm=20.0)["item_id"]
    geometry = ops.get_geometry(ctx, item_id=line)
    assert geometry["type"] == "construction_line"
    for item_id in (line, circle):
        before_delete = _plan(ctx)
        depth = ctx.command_manager.undo_depth
        result = object_ops.delete_object(ctx, item_id=item_id)
        assert result["action"] == "delete"
        assert ctx.command_manager.undo_depth == depth + 1
        assert item_id not in _plan(ctx)
        ctx.command_manager.undo()
        assert _plan(ctx) == before_delete


# ----------------------------------------------------------------------------- text


def test_a_text_note_hangs_south_of_its_anchor_and_is_one_step(ctx: OpContext) -> None:
    result = _one_undo_step(ctx, lambda: ops.create_text(ctx, x=400.0, y=600.0, text="Compost"))
    (note,) = _items(ctx, TextItem)
    assert result["item_id"] == str(note.item_id)
    assert (result["kind"], result["text"]) == ("text", "Compost")
    assert note.content == "Compost"
    box = note.sceneBoundingRect()
    # (x, y) is the NORTH-WEST corner: the box spans y below it (scene y grows north).
    assert box.top() == pytest.approx(600.0 - box.height(), abs=8.0)
    assert box.bottom() == pytest.approx(600.0, abs=8.0)
    assert box.left() == pytest.approx(400.0, abs=8.0)


def test_a_text_note_takes_a_font_height_in_plan_centimetres(ctx: OpContext) -> None:
    result = ops.create_text(ctx, x=100.0, y=900.0, text="Big", font_size_cm=100.0)
    (note,) = _items(ctx, TextItem)
    # whole points: the stored size snaps, and the result reports what was stored
    assert note.em_height_cm == pytest.approx(100.0, abs=2.0)
    assert result["font_size_cm"] == pytest.approx(note.em_height_cm)


def test_a_text_note_without_a_size_has_the_default_font(ctx: OpContext) -> None:
    ops.create_text(ctx, x=100.0, y=900.0, text="Default")
    (note,) = _items(ctx, TextItem)
    assert note.font_size == 1.0
    assert note.em_height_cm == 37.0


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_a_text_note_with_no_words_is_refused(ctx: OpContext, text: str) -> None:
    _unchanged(ctx, lambda: ops.create_text(ctx, x=1.0, y=1.0, text=text), "empty_text")


@pytest.mark.parametrize("size", [0.5, 3.9, 5000.0])
def test_a_text_font_height_outside_the_property_range_is_refused(
    ctx: OpContext, size: float
) -> None:
    before = _plan(ctx)
    with pytest.raises(ValueError, match="font_size_cm"):
        ops.create_text(ctx, x=1.0, y=1.0, text="x", font_size_cm=size)
    assert _plan(ctx) == before and ctx.command_manager.undo_depth == 0


def test_text_on_a_locked_active_layer_is_refused(ctx: OpContext) -> None:
    layer = Layer(name="Locked")
    ctx.scene.add_layer(layer)
    ctx.scene.set_active_layer(layer)
    ctx.scene.update_layer_lock(layer.id, True)
    before = _plan(ctx)
    with pytest.raises(ValueError, match="locked"):
        ops.create_text(ctx, x=1.0, y=1.0, text="x")
    assert _plan(ctx) == before and ctx.command_manager.undo_depth == 0


# ----------------------------------------------------------------------------- arc


def test_an_arc_has_the_circle_through_its_three_points(ctx: OpContext) -> None:
    # A quarter circle of radius 100 about (500, 500): (600,500) -> (500,600) -> (400,500)
    # is a half circle counter-clockwise through the north point.
    result = _one_undo_step(
        ctx,
        lambda: ops.create_arc(
            ctx,
            start_x=600.0, start_y=500.0,
            through_x=500.0, through_y=600.0,
            end_x=400.0, end_y=500.0,
        ),
    )
    (arc,) = _items(ctx, ArcItem)
    assert result["item_id"] == str(arc.item_id)
    assert result["radius_cm"] == pytest.approx(100.0)
    assert result["span_deg"] == pytest.approx(180.0)
    assert (arc.center.x(), arc.center.y()) == pytest.approx((500.0, 500.0))
    assert arc.radius == pytest.approx(100.0)
    assert arc.start_deg == pytest.approx(0.0)
    assert arc.span_deg == pytest.approx(180.0)
    assert (arc.start_point().x(), arc.start_point().y()) == pytest.approx((600.0, 500.0))
    assert (arc.end_point().x(), arc.end_point().y()) == pytest.approx((400.0, 500.0))
    assert (arc.through_point().x(), arc.through_point().y()) == pytest.approx((500.0, 600.0))


def test_an_arc_through_the_south_sweeps_clockwise(ctx: OpContext) -> None:
    result = ops.create_arc(
        ctx, start_x=600.0, start_y=500.0, through_x=500.0, through_y=400.0,
        end_x=400.0, end_y=500.0,
    )
    assert result["span_deg"] == pytest.approx(-180.0)


def test_an_arc_goes_on_the_active_layer(ctx: OpContext) -> None:
    layer = Layer(name="Curves")
    ctx.scene.add_layer(layer)
    ctx.scene.set_active_layer(layer)
    ops.create_arc(ctx, start_x=0.0, start_y=0.0, through_x=50.0, through_y=60.0,
                   end_x=100.0, end_y=0.0)
    (arc,) = _items(ctx, ArcItem)
    assert arc.layer_id == layer.id


def test_three_points_on_a_line_make_no_arc(ctx: OpContext) -> None:
    refusal = _unchanged(
        ctx,
        lambda: ops.create_arc(
            ctx, start_x=0.0, start_y=0.0, through_x=50.0, through_y=0.0,
            end_x=100.0, end_y=0.0,
        ),
        "collinear",
    )
    assert "create_object" in str(refusal)


def test_a_tiny_arc_is_refused(ctx: OpContext) -> None:
    _unchanged(
        ctx,
        lambda: ops.create_arc(
            # an equilateral triangle on a circle of radius 0.49 cm
            ctx, start_x=-0.4244, start_y=-0.245, through_x=0.0, through_y=0.49,
            end_x=0.4244, end_y=-0.245,
        ),
        "arc_too_small",
    )


@pytest.mark.parametrize("radius", [0.2, 0.05])
def test_a_very_small_arc_is_too_small_not_collinear(ctx: OpContext, radius: float) -> None:
    """Dogfood I: three points on a circle far below 0.5 cm were reported as lying on
    one straight line (the collinearity test is absolute, so a tiny triangle passed it).
    They are refused with the arc's own size message."""
    import math

    pts = [(radius * math.cos(math.radians(a)), radius * math.sin(math.radians(a)))
           for a in (210.0, 90.0, 330.0)]
    refusal = _unchanged(
        ctx,
        lambda: ops.create_arc(ctx, start_x=pts[0][0], start_y=pts[0][1],
                               through_x=pts[1][0], through_y=pts[1][1],
                               end_x=pts[2][0], end_y=pts[2][1]),
        "arc_too_small",
    )
    assert "straight line" not in str(refusal)


# --------------------------------------------------------------------------- bezier


def _pts(points: list[QPointF]) -> list[tuple[float, float]]:
    return [(p.x(), p.y()) for p in points]


def test_a_bezier_without_handles_is_smoothed_like_the_tool(ctx: OpContext) -> None:
    anchors = [[0.0, 0.0], [300.0, 300.0], [600.0, 0.0]]
    result = _one_undo_step(ctx, lambda: ops.create_bezier(ctx, anchors=anchors))
    (curve,) = _items(ctx, BezierItem)
    assert result["item_id"] == str(curve.item_id)
    assert result["anchor_count"] == 3
    assert _pts(curve.anchors) == [(0.0, 0.0), (300.0, 300.0), (600.0, 0.0)]
    # ends: a handle one third of the way to the neighbour; the middle: Catmull-Rom
    # (next - prev) / 6 = (600, 0) / 6 = (100, 0)
    assert _pts(curve.handles_out)[0] == pytest.approx((100.0, 100.0))
    assert _pts(curve.handles_in)[2] == pytest.approx((500.0, 100.0))
    assert _pts(curve.handles_out)[1] == pytest.approx((400.0, 300.0))
    assert _pts(curve.handles_in)[1] == pytest.approx((200.0, 300.0))


def test_explicit_handles_are_kept_and_unset_anchors_are_still_smoothed(ctx: OpContext) -> None:
    anchors = [[0.0, 0.0], [300.0, 0.0], [600.0, 0.0]]
    ins = [[0.0, 0.0], [250.0, 40.0], [600.0, 0.0]]
    outs = [[0.0, 0.0], [350.0, -40.0], [600.0, 0.0]]
    ops.create_bezier(ctx, anchors=anchors, handles_in=ins, handles_out=outs)
    (curve,) = _items(ctx, BezierItem)
    assert _pts(curve.handles_in)[1] == (250.0, 40.0)
    assert _pts(curve.handles_out)[1] == (350.0, -40.0)
    assert _pts(curve.handles_out)[0] == pytest.approx((100.0, 0.0))  # smoothed end


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"anchors": [[0.0, 0.0], [5.0, 5.0]], "handles_in": [[0.0, 0.0]]}, "handle_count"),
        ({"anchors": [[0.0, 0.0], [5.0, 5.0]], "handles_out": [[0.0, 0.0]] * 3}, "handle_count"),
        ({"anchors": [[7.0, 7.0], [7.0, 7.0]]}, "degenerate"),
    ],
)
def test_a_bezier_refusal_changes_nothing(
    ctx: OpContext, kwargs: dict[str, Any], code: str
) -> None:
    _unchanged(ctx, lambda: ops.create_bezier(ctx, **kwargs), code)


@pytest.mark.parametrize(
    "anchors", [[[0.0, 0.0]], [], "no", [[0.0, 0.0], [1.0]], [[0.0, 0.0], [math.nan, 1.0]]]
)
def test_a_bezier_needs_two_valid_anchors(ctx: OpContext, anchors: Any) -> None:
    before = _plan(ctx)
    with pytest.raises(ValueError):
        ops.create_bezier(ctx, anchors=anchors)
    assert _plan(ctx) == before and ctx.command_manager.undo_depth == 0


# --------------------------------------------------------------- set_curve_geometry


def _arc(ctx: OpContext) -> str:
    return str(
        ops.create_arc(
            ctx, start_x=600.0, start_y=500.0, through_x=500.0, through_y=600.0,
            end_x=400.0, end_y=500.0,
        )["item_id"]
    )


def test_an_arc_is_reshaped_through_three_scene_points_in_one_step(ctx: OpContext) -> None:
    item_id = _arc(ctx)
    result = _one_undo_step(
        ctx,
        lambda: ops.set_curve_geometry(
            ctx, item_id=item_id, start=[1000.0, 1000.0], through=[1100.0, 1100.0],
            end=[1200.0, 1000.0],
        ),
    )
    (arc,) = _items(ctx, ArcItem)
    assert result["item_id"] == item_id and str(arc.item_id) == item_id
    assert result["kind"] == "arc"
    assert (arc.start_point().x(), arc.start_point().y()) == pytest.approx((1000.0, 1000.0))
    assert (arc.end_point().x(), arc.end_point().y()) == pytest.approx((1200.0, 1000.0))
    assert (arc.through_point().x(), arc.through_point().y()) == pytest.approx((1100.0, 1100.0))


@pytest.mark.parametrize("angle", [0.0, 37.0, 90.0, 180.0])
def test_a_moved_and_rotated_arc_is_reshaped_in_scene_points(
    ctx: OpContext, angle: float
) -> None:
    item_id = _arc(ctx)
    (arc,) = _items(ctx, ArcItem)
    arc.setPos(120.0, -80.0)
    arc.setRotation(angle)
    wanted = ([800.0, 700.0], [900.0, 800.0], [1000.0, 700.0])
    ops.set_curve_geometry(ctx, item_id=item_id, start=wanted[0], through=wanted[1],
                           end=wanted[2])
    got = (arc.start_point(), arc.through_point(), arc.end_point())
    for point, expected in zip(got, wanted, strict=True):
        assert (point.x(), point.y()) == pytest.approx(tuple(expected), abs=1e-6)
    ctx.command_manager.undo()
    start = arc.start_point()
    assert (start.x(), start.y()) != pytest.approx((800.0, 700.0))


def test_a_bezier_is_reshaped_and_keeps_its_id(ctx: OpContext) -> None:
    item_id = str(ops.create_bezier(ctx, anchors=[[0.0, 0.0], [300.0, 300.0]])["item_id"])
    result = _one_undo_step(
        ctx,
        lambda: ops.set_curve_geometry(
            ctx, item_id=item_id,
            anchors=[[10.0, 10.0], [310.0, 20.0], [610.0, 30.0]],
            handles_in=[[10.0, 10.0], [260.0, 20.0], [560.0, 30.0]],
            handles_out=[[60.0, 10.0], [360.0, 20.0], [610.0, 30.0]],
        ),
    )
    (curve,) = _items(ctx, BezierItem)
    assert result["anchor_count"] == 3 and str(curve.item_id) == item_id
    assert _pts(curve.anchors) == [(10.0, 10.0), (310.0, 20.0), (610.0, 30.0)]
    assert _pts(curve.handles_in) == [(10.0, 10.0), (260.0, 20.0), (560.0, 30.0)]
    assert _pts(curve.handles_out) == [(60.0, 10.0), (360.0, 20.0), (610.0, 30.0)]


def test_a_moved_bezier_is_reshaped_in_scene_points(ctx: OpContext) -> None:
    item_id = str(ops.create_bezier(ctx, anchors=[[0.0, 0.0], [300.0, 300.0]])["item_id"])
    (curve,) = _items(ctx, BezierItem)
    curve.setPos(50.0, 70.0)
    anchors = [[100.0, 100.0], [400.0, 100.0]]
    ops.set_curve_geometry(ctx, item_id=item_id, anchors=anchors, handles_in=anchors,
                           handles_out=anchors)
    scene_anchors = [curve.mapToScene(p) for p in curve.anchors]
    assert [c for p in scene_anchors for c in (p.x(), p.y())] == pytest.approx(
        [100.0, 100.0, 400.0, 100.0]
    )


def test_the_same_geometry_again_is_refused(ctx: OpContext) -> None:
    item_id = _arc(ctx)
    _unchanged(
        ctx,
        lambda: ops.set_curve_geometry(
            ctx, item_id=item_id, start=[600.0, 500.0], through=[500.0, 600.0],
            end=[400.0, 500.0],
        ),
        "unchanged",
    )


def test_a_curve_refusal_changes_nothing(ctx: OpContext) -> None:
    arc_id = _arc(ctx)
    bez_id = str(ops.create_bezier(ctx, anchors=[[0.0, 0.0], [300.0, 300.0]])["item_id"])
    ctx.scene.addItem(RectangleItem(0.0, 0.0, 10.0, 10.0))
    rect = _items(ctx, RectangleItem)[0]
    cases = [
        ({"item_id": str(rect.item_id), "start": [0.0, 0.0], "through": [1.0, 2.0], "end": [3.0, 0.0]},
         "not_a_curve"),
        ({"item_id": arc_id, "start": [0.0, 0.0], "through": [1.0, 0.0], "end": [3.0, 0.0]}, "collinear"),
        ({"item_id": arc_id, "start": [0.0, 0.0], "through": [50.0, 50.0]}, "missing_parameters"),
        ({"item_id": arc_id, "anchors": [[0.0, 0.0], [1.0, 1.0]]}, "wrong_parameters"),
        ({"item_id": bez_id, "start": [0.0, 0.0]}, "wrong_parameters"),
        ({"item_id": bez_id, "anchors": [[0.0, 0.0], [5.0, 5.0]]}, "missing_parameters"),
        ({"item_id": bez_id, "anchors": [[0.0, 0.0], [5.0, 5.0]], "handles_in": [[0.0, 0.0]],
              "handles_out": [[0.0, 0.0], [1.0, 1.0]]}, "handle_count"),
    ]
    for kwargs, code in cases:
        _unchanged(ctx, lambda kwargs=kwargs: ops.set_curve_geometry(ctx, **kwargs), code)


def test_a_missing_or_malformed_curve_id_is_refused(ctx: OpContext) -> None:
    for item_id, match in (
        ("00000000-0000-0000-0000-000000000000", "No object with id"),
        ("nope", "Not a valid object id"),
    ):
        with pytest.raises(ValueError, match=match):
            ops.set_curve_geometry(ctx, item_id=item_id, start=[0.0, 0.0], through=[1.0, 1.0],
                                   end=[2.0, 0.0])


def test_a_constrained_curve_is_refused(ctx: OpContext) -> None:
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    item_id = _arc(ctx)
    other = ops.create_arc(ctx, start_x=0.0, start_y=0.0, through_x=50.0, through_y=60.0,
                           end_x=100.0, end_y=0.0)["item_id"]
    (first,) = [a for a in _items(ctx, ArcItem) if str(a.item_id) == item_id]
    (second,) = [a for a in _items(ctx, ArcItem) if str(a.item_id) == other]
    ctx.scene.constraint_graph.add_constraint(
        AnchorRef(first.item_id, AnchorType.CENTER),
        AnchorRef(second.item_id, AnchorType.CENTER),
        250.0,
    )
    before, depth = _plan(ctx), ctx.command_manager.undo_depth
    with pytest.raises(ValueError, match="does not support constrained objects"):
        ops.set_curve_geometry(ctx, item_id=item_id, start=[0.0, 0.0], through=[10.0, 10.0],
                               end=[20.0, 0.0])
    assert _plan(ctx) == before and ctx.command_manager.undo_depth == depth


def test_get_geometry_now_reads_an_arc_by_id(ctx: OpContext) -> None:
    item_id = _arc(ctx)
    curve = ops.get_geometry(ctx, item_id=item_id)["curve"]
    assert curve["kind"] == "arc"
    assert curve["radius_cm"] == pytest.approx(100.0)
    assert curve["center"] == {"x_cm": pytest.approx(500.0), "y_cm": pytest.approx(500.0)}


def test_a_drag_released_by_the_curve_handles_runs_set_curve_geometry(
    ctx: OpContext,
) -> None:
    """The GUI's drag release runs the tool's ``set_curve_geometry`` (#1257)."""
    item_id = _arc(ctx)
    (arc,) = _items(ctx, ArcItem)
    old = arc._capture_geometry()
    depth = ctx.command_manager.undo_depth
    arc._begin_curve_edit()
    through = 50.0 * math.sqrt(0.5)
    arc._restore_geometry(("arc", 0.0, 0.0, 50.0, 0.0, 90.0, through, through))
    arc._end_curve_edit()
    assert ctx.command_manager.undo_depth == depth + 1
    applied = arc._capture_geometry()
    assert applied != old
    assert applied[1] == pytest.approx(0.0, abs=1e-6)
    assert applied[2] == pytest.approx(0.0, abs=1e-6)
    assert applied[3] == pytest.approx(50.0, abs=1e-6)
    ctx.command_manager.undo()
    assert arc._capture_geometry() == old
    ctx.command_manager.redo()
    assert arc._capture_geometry() == applied
    assert str(arc.item_id) == item_id
