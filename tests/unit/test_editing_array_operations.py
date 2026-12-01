"""The four array operations: directions on a real scene, clamping, constraints, refusals (#832).

Every success is ONE undo step that one undo reverses; every refusal leaves the plan and
the undo stack untouched. The directions are pinned in compass words: the scene is y NORTH,
so south (down the plan) is a lower y.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import (
    CircleItem,
    PolygonItem,
    PolylineItem,
    RectangleItem,
)
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.editing import (
    create_array_along_path,
    create_circular_array,
    create_grid_array,
    create_linear_array,
)

UNKNOWN = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=2000, height_cm=2000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view))


def _rect(ctx: OpContext, x: float = 1000.0, y: float = 1000.0) -> RectangleItem:
    item = RectangleItem(x=x, y=y, width=40.0, height=30.0,
                         object_type=ObjectType.GENERIC_RECTANGLE, name="Source")
    ctx.scene.addItem(item)
    return item


def _find(ctx: OpContext, item_id: str) -> Any:
    return ctx.scene.find_item_by_id(UUID(item_id))


def _centre(item: Any) -> tuple[float, float]:
    c = item.sceneBoundingRect().center()
    return round(c.x(), 2), round(c.y(), 2)


def _centres(ctx: OpContext, result: dict[str, Any]) -> list[tuple[float, float]]:
    return [_centre(_find(ctx, i)) for i in result["item_ids"]]


def _depth(ctx: OpContext) -> int:
    return int(ctx.command_manager.undo_depth)


def _count(ctx: OpContext) -> int:
    return len([i for i in ctx.scene.items() if hasattr(i, "item_id")])


def test_the_registered_specs() -> None:
    for name in ("create_linear_array", "create_grid_array", "create_circular_array",
                 "create_array_along_path"):
        spec = OPERATIONS[name]
        assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
            "editing", "plan_write", "write_token", "one_step")


@pytest.mark.parametrize(
    ("angle", "step"),
    [(0.0, (100.0, 0.0)), (90.0, (0.0, -100.0)), (180.0, (-100.0, 0.0)), (270.0, (0.0, 100.0))],
)
def test_linear_array_directions_east_south_west_north(
    ctx: OpContext, angle: float, step: tuple[float, float]
) -> None:
    source = _rect(ctx)
    x0, y0 = _centre(source)
    depth = _depth(ctx)
    result = create_linear_array(ctx, item_id=str(source.item_id), count=3, spacing_cm=100.0,
                                 angle_deg=angle)
    assert result["count"] == 2 and result["constraints_added"] == 0
    assert _centres(ctx, result) == [
        (round(x0 + step[0], 2), round(y0 + step[1], 2)),
        (round(x0 + 2 * step[0], 2), round(y0 + 2 * step[1], 2)),
    ]
    assert _depth(ctx) == depth + 1
    ctx.command_manager.undo()
    assert _count(ctx) == 1 and source.scene() is ctx.scene


@pytest.mark.parametrize("count", [2, 5, 100])
def test_linear_array_makes_count_minus_one_copies(ctx: OpContext, count: int) -> None:
    source = _rect(ctx, 100.0, 1000.0)
    result = create_linear_array(ctx, item_id=str(source.item_id), count=count, spacing_cm=5.0)
    assert result["count"] == count - 1 and _count(ctx) == count


def test_linear_array_with_constraints_is_still_one_step(ctx: OpContext) -> None:
    source = _rect(ctx)
    depth = _depth(ctx)
    result = create_linear_array(ctx, item_id=str(source.item_id), count=4, spacing_cm=80.0,
                                 create_constraints=True)
    assert result["constraints_added"] == 3, "source-copy1, copy1-copy2, copy2-copy3"
    assert _depth(ctx) == depth + 1
    assert len(ctx.scene.constraint_graph.get_item_constraints(source.item_id)) == 1
    ctx.command_manager.undo()
    assert ctx.scene.constraint_graph.get_item_constraints(source.item_id) == []
    assert _count(ctx) == 1


def test_grid_array_columns_run_east_and_rows_run_south(ctx: OpContext) -> None:
    source = _rect(ctx)
    x0, y0 = _centre(source)
    depth = _depth(ctx)
    result = create_grid_array(ctx, item_id=str(source.item_id), rows=3, cols=4,
                               row_spacing_cm=60.0, col_spacing_cm=60.0)
    assert result["count"] == 11, "3 by 4 less the original"
    got = set(_centres(ctx, result))
    expected = {
        (round(x0 + 60.0 * c, 2), round(y0 - 60.0 * r, 2))
        for r in range(3) for c in range(4) if (r, c) != (0, 0)
    }
    assert got == expected
    assert _depth(ctx) == depth + 1
    ctx.command_manager.undo()
    assert _count(ctx) == 1


def test_grid_array_constraints_join_neighbours(ctx: OpContext) -> None:
    source = _rect(ctx)
    result = create_grid_array(ctx, item_id=str(source.item_id), rows=2, cols=3,
                               row_spacing_cm=70.0, col_spacing_cm=90.0, create_constraints=True)
    assert result["constraints_added"] == 7, "4 horizontal and 3 vertical neighbour pairs"
    ctx.command_manager.undo()
    assert ctx.scene.constraint_graph.get_item_constraints(source.item_id) == []


def test_circular_array_places_the_original_on_the_circle(ctx: OpContext) -> None:
    source = _rect(ctx)
    x0, y0 = _centre(source)
    r = 100.0
    result = create_circular_array(ctx, item_id=str(source.item_id), count=4, radius_cm=r)
    # Start angle 0: the original is the circle's EAST point, its centre is r to the WEST;
    # the copies follow CLOCKWISE: south, west, north point of that circle.
    cx, cy = x0 - r, y0
    assert _centres(ctx, result) == [(cx, cy - r), (cx - r, cy), (cx, cy + r)]
    ctx.command_manager.undo()
    assert _count(ctx) == 1


def test_circular_array_start_angle_and_sweep(ctx: OpContext) -> None:
    source = _rect(ctx)
    x0, y0 = _centre(source)
    r = 100.0
    # start 90 = the original is the SOUTH point; centre r NORTH of it; a 180 sweep ends on
    # the opposite (west -> north) side: with count 3 the copies sit at west and north.
    result = create_circular_array(ctx, item_id=str(source.item_id), count=3, radius_cm=r,
                                   start_angle_deg=90.0, sweep_angle_deg=180.0)
    cx, cy = x0, y0 + r
    assert _centres(ctx, result) == [(cx - r, cy), (cx, cy + r)]


def _polyline(ctx: OpContext, points: list[tuple[float, float]]) -> PolylineItem:
    path = PolylineItem([QPointF(x, y) for x, y in points], object_type=ObjectType.PATH)
    ctx.scene.addItem(path)
    return path


def test_array_along_a_path_by_count_includes_both_ends(ctx: OpContext) -> None:
    source = _rect(ctx, 100.0, 100.0)
    path = _polyline(ctx, [(200.0, 500.0), (1000.0, 500.0)])
    depth = _depth(ctx)
    result = create_array_along_path(ctx, item_id=str(source.item_id),
                                     path_id=str(path.item_id), count=5)
    assert _centres(ctx, result) == [(200.0, 500.0), (400.0, 500.0), (600.0, 500.0),
                                     (800.0, 500.0), (1000.0, 500.0)]
    assert _depth(ctx) == depth + 1
    assert _centre(source) == (120.0, 115.0), "the original does not move"
    ctx.command_manager.undo()
    assert _count(ctx) == 2


def test_array_along_a_path_by_spacing_and_offsets(ctx: OpContext) -> None:
    source = _rect(ctx, 100.0, 100.0)
    path = _polyline(ctx, [(200.0, 500.0), (1000.0, 500.0)])
    result = create_array_along_path(ctx, item_id=str(source.item_id),
                                     path_id=str(path.item_id), spacing_cm=100.0,
                                     start_offset_pct=25.0, end_offset_pct=25.0)
    # 800 long, the middle 400: 400 / 100 + 1 = 5 copies from x=400 to x=800
    xs = [c[0] for c in _centres(ctx, result)]
    assert xs == [400.0, 500.0, 600.0, 700.0, 800.0]


def test_array_along_a_path_follows_the_tangent(ctx: OpContext) -> None:
    source = _rect(ctx, 100.0, 100.0)
    path = _polyline(ctx, [(200.0, 500.0), (200.0, 900.0)])  # runs NORTH
    result = create_array_along_path(ctx, item_id=str(source.item_id),
                                     path_id=str(path.item_id), count=2, follow_tangent=True)
    turned = [_find(ctx, i).rotation() for i in result["item_ids"]]
    assert all(abs(angle - turned[0]) < 1e-6 for angle in turned)
    # Qt rotates clockwise in item coordinates, which the canvas draws mirrored: a copy
    # that was pointing east and now points NORTH carries a rotation of 90 (= -270).
    assert abs(turned[0] % 360.0 - 90.0) < 1e-6


def test_array_along_a_path_is_not_kept_on_the_canvas(ctx: OpContext) -> None:
    source = _rect(ctx, 100.0, 100.0)
    path = _polyline(ctx, [(1500.0, 500.0), (3500.0, 500.0)])  # leaves the 2000 wide canvas
    result = create_array_along_path(ctx, item_id=str(source.item_id),
                                     path_id=str(path.item_id), count=3)
    assert [c[0] for c in _centres(ctx, result)] == [1500.0, 2500.0, 3500.0]


def test_the_other_arrays_are_kept_on_the_canvas(ctx: OpContext) -> None:
    source = _rect(ctx, 1900.0, 1000.0)
    result = create_linear_array(ctx, item_id=str(source.item_id), count=3, spacing_cm=500.0)
    assert [c[0] for c in _centres(ctx, result)] == [1980.0, 1980.0], "pushed back to the edge"


def test_clamping_follows_the_kind_circle_by_radius_polygon_as_a_block(ctx: OpContext) -> None:
    circle = CircleItem(center_x=1950.0, center_y=1000.0, radius=30.0,
                        object_type=ObjectType.GENERIC_CIRCLE)
    ctx.scene.addItem(circle)
    result = create_linear_array(ctx, item_id=str(circle.item_id), count=2, spacing_cm=500.0)
    assert _centres(ctx, result) == [(1970.0, 1000.0)]

    polygon = PolygonItem(vertices=[QPointF(1900, 1000), QPointF(1960, 1000), QPointF(1960, 1040)])
    ctx.scene.addItem(polygon)
    result = create_linear_array(ctx, item_id=str(polygon.item_id), count=2, spacing_cm=500.0)
    moved = _find(ctx, result["item_ids"][0])
    box = moved.mapToScene(moved.polygon()).boundingRect()
    assert round(box.right(), 2) == 2000.0 and round(box.width(), 2) == 60.0


@pytest.mark.parametrize(
    ("tool", "args", "code"),
    [
        (create_linear_array, {"count": 1, "spacing_cm": 100.0}, "out_of_range"),
        (create_linear_array, {"count": 101, "spacing_cm": 100.0}, "out_of_range"),
        (create_linear_array, {"count": 3, "spacing_cm": 0.5}, "out_of_range"),
        (create_linear_array, {"count": 3, "spacing_cm": 100.0, "angle_deg": 360.0}, "out_of_range"),
        (create_linear_array, {"count": 3, "spacing_cm": 100.0, "angle_deg": -1.0}, "out_of_range"),
        (create_linear_array, {"count": 3.5, "spacing_cm": 100.0}, "out_of_range"),
        (create_linear_array, {"count": True, "spacing_cm": 100.0}, "out_of_range"),
        (create_linear_array, {"count": 3, "spacing_cm": float("nan")}, "out_of_range"),
        (create_grid_array, {"rows": 1, "cols": 1, "row_spacing_cm": 50.0,
                             "col_spacing_cm": 50.0}, "single_cell"),
        (create_grid_array, {"rows": 0, "cols": 3, "row_spacing_cm": 50.0,
                             "col_spacing_cm": 50.0}, "out_of_range"),
        (create_grid_array, {"rows": 2, "cols": 101, "row_spacing_cm": 50.0,
                             "col_spacing_cm": 50.0}, "out_of_range"),
        (create_grid_array, {"rows": 2, "cols": 2, "row_spacing_cm": 100001.0,
                             "col_spacing_cm": 50.0}, "out_of_range"),
        (create_circular_array, {"count": 1, "radius_cm": 50.0}, "out_of_range"),
        (create_circular_array, {"count": 361, "radius_cm": 50.0}, "out_of_range"),
        (create_circular_array, {"count": 4, "radius_cm": 0.0}, "out_of_range"),
        (create_circular_array, {"count": 4, "radius_cm": 50.0, "sweep_angle_deg": 0.5},
         "out_of_range"),
        (create_circular_array, {"count": 4, "radius_cm": 50.0, "sweep_angle_deg": 361.0},
         "out_of_range"),
        (create_circular_array, {"count": 4, "radius_cm": 50.0, "start_angle_deg": 360.0},
         "out_of_range"),
    ],
)
def test_out_of_range_values_are_refused_and_change_nothing(
    ctx: OpContext, tool: Any, args: dict[str, Any], code: str
) -> None:
    source = _rect(ctx)
    depth, count = _depth(ctx), _count(ctx)
    with pytest.raises(OperationRefused) as refused:
        tool(ctx, item_id=str(source.item_id), **args)
    assert refused.value.code == code and str(refused.value)
    assert (_depth(ctx), _count(ctx)) == (depth, count)


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"count": 3, "spacing_cm": 50.0}, "count_or_spacing"),
        ({}, "count_or_spacing"),
        ({"count": 1}, "out_of_range"),
        ({"count": 101}, "out_of_range"),
        ({"spacing_cm": 0.5}, "out_of_range"),
        ({"spacing_cm": 10001.0}, "out_of_range"),
        ({"count": 3, "start_offset_pct": 100.0}, "out_of_range"),
        ({"count": 3, "start_offset_pct": 60.0, "end_offset_pct": 40.0}, "offsets_overlap"),
        ({"spacing_cm": 1.0}, "too_many_copies"),
    ],
)
def test_array_along_a_path_refusals(ctx: OpContext, kwargs: dict[str, Any], code: str) -> None:
    source = _rect(ctx, 100.0, 100.0)
    path = _polyline(ctx, [(0.0, 500.0), (1990.0, 500.0)])
    depth, count = _depth(ctx), _count(ctx)
    with pytest.raises(OperationRefused) as refused:
        create_array_along_path(ctx, item_id=str(source.item_id), path_id=str(path.item_id),
                                **kwargs)
    assert refused.value.code == code
    assert (_depth(ctx), _count(ctx)) == (depth, count)


def test_the_path_must_be_a_polyline_and_not_the_item_itself(ctx: OpContext) -> None:
    source = _rect(ctx, 100.0, 100.0)
    other = _rect(ctx, 500.0, 500.0)
    path = _polyline(ctx, [(0.0, 500.0), (900.0, 500.0)])
    depth = _depth(ctx)
    with pytest.raises(OperationRefused, match="is not one") as refused:
        create_array_along_path(ctx, item_id=str(source.item_id), path_id=str(other.item_id),
                                count=3)
    assert refused.value.code == "path_not_polyline"
    with pytest.raises(OperationRefused) as same:
        create_array_along_path(ctx, item_id=str(path.item_id), path_id=str(path.item_id),
                                count=3)
    assert same.value.code == "path_is_item"
    assert _depth(ctx) == depth


@pytest.mark.parametrize("tool", [create_linear_array, create_grid_array, create_circular_array])
def test_an_unknown_object_is_refused(ctx: OpContext, tool: Any) -> None:
    args = {"count": 3, "spacing_cm": 50.0, "radius_cm": 50.0, "rows": 2, "cols": 2,
            "row_spacing_cm": 50.0, "col_spacing_cm": 50.0}
    import inspect

    wanted = {k: v for k, v in args.items() if k in inspect.signature(tool).parameters}
    with pytest.raises(ValueError, match="No object with id"):
        tool(ctx, item_id=UNKNOWN, **wanted)
    assert _depth(ctx) == 0


def test_a_locked_layer_source_is_refused(ctx: OpContext) -> None:
    from open_garden_planner.models.layer import Layer

    layer = Layer(name="Locked")
    ctx.scene.add_layer(layer)
    source = _rect(ctx)
    source.layer_id = layer.id
    layer.locked = True
    with pytest.raises(ValueError, match="locked layer"):
        create_linear_array(ctx, item_id=str(source.item_id), count=3, spacing_cm=50.0)
    assert _depth(ctx) == 0


@pytest.mark.parametrize("tool, kwargs", [
    (create_linear_array, {"count": 5, "spacing_cm": 500.0, "create_constraints": True}),
    (create_grid_array, {"rows": 2, "cols": 4, "row_spacing_cm": 100.0,
                         "col_spacing_cm": 500.0, "create_constraints": True}),
])
def test_constraints_are_refused_when_a_copy_is_clamped(
    ctx: OpContext, tool: Any, kwargs: dict[str, Any]
) -> None:
    """A copy pushed back by the canvas edge sits nearer than the spacing, so its distance
    constraint would be violated from the start: refused, nothing changes."""
    source = _rect(ctx, x=1500.0, y=1000.0)
    with pytest.raises(OperationRefused) as refused:
        tool(ctx, item_id=str(source.item_id), **kwargs)
    assert refused.value.code == "clamped_constraints"
    assert ctx.command_manager.undo_depth == 0
    assert not ctx.scene.constraint_graph.constraints
    # Without constraints the clamped array is allowed (the copies are kept on the canvas).
    tool(ctx, item_id=str(source.item_id), **{**kwargs, "create_constraints": False})
    assert ctx.command_manager.undo_depth == 1


@pytest.mark.parametrize("angle", [0.0, 30.0])
def test_a_path_with_a_corner_is_measured_exactly(ctx: OpContext, angle: float) -> None:
    """Dogfood E: the path was re-sampled into 200 chords, which cut its corners: a
    1500 cm L-shaped path measured about 1498 cm, spacing 500 gave 3 copies instead of
    the 1500 / 500 + 1 = 4, and the copies sat about 2 cm off. The polyline's own
    vertices are the path now, also when the polyline is turned."""
    source = _rect(ctx, 100.0, 100.0)
    path = _polyline(ctx, [(500.0, 500.0), (1500.0, 500.0), (1500.0, 1000.0)])
    if angle:
        path.setTransformOriginPoint(QPointF(1000.0, 750.0))
        path.setRotation(angle)
    corners = [path.mapToScene(p) for p in path.points]
    result = create_array_along_path(ctx, item_id=str(source.item_id),
                                     path_id=str(path.item_id), spacing_cm=500.0)
    assert result["count"] == 4
    expected = sorted((round(p.x(), 2), round(p.y(), 2)) for p in (
        corners[0], QPointF((corners[0].x() + corners[1].x()) / 2,
                            (corners[0].y() + corners[1].y()) / 2),
        corners[1], corners[2]))
    got = sorted(_centres(ctx, result))
    assert [c for pt in got for c in pt] == pytest.approx(
        [c for pt in expected for c in pt], abs=0.02)


def _array_of_bed(ctx: OpContext, how: str, bed: RectangleItem) -> dict[str, Any]:
    """One copy of ``bed`` laid 10 cm east of it, over it, by each array."""
    cx, cy = _centre(bed)
    bed_id = str(bed.item_id)
    if how == "linear":
        return create_linear_array(ctx, item_id=bed_id, count=2, spacing_cm=10.0)
    if how == "grid":
        return create_grid_array(ctx, item_id=bed_id, rows=1, cols=2, row_spacing_cm=10.0,
                                 col_spacing_cm=10.0)
    if how == "circular":
        # The original sits on the circle at 0 degrees, the copy opposite: 2 radii west.
        return create_circular_array(ctx, item_id=bed_id, count=2, radius_cm=5.0)
    path = _polyline(ctx, [(cx + 10.0, cy), (cx + 20.0, cy)])
    return create_array_along_path(ctx, item_id=bed_id, path_id=str(path.item_id), count=2)


@pytest.mark.parametrize("how", ["linear", "grid", "circular", "path"])
@pytest.mark.parametrize("side", [300.0, 60.0, 30.0])
def test_an_array_copy_over_a_bed_takes_none_of_its_plants(
    ctx: OpContext, how: str, side: float
) -> None:
    """The mirror copy's theft (an equal copy over its original took the original's
    plants) applies to every copy that lands over a bed: an equal copy takes nothing, on
    the first run and on redo, and undo leaves the original's children in their order."""
    bed = RectangleItem(x=1000.0, y=1000.0, width=side, height=side,
                        object_type=ObjectType.RAISED_BED, name="Bed")
    ctx.scene.addItem(bed)
    cx, cy = _centre(bed)
    plants = []
    for fx in (-0.27, 0.0, 0.27):
        plant = CircleItem(center_x=cx + fx * side, center_y=cy, radius=min(15.0, side / 10.0),
                           object_type=ObjectType.PERENNIAL, name="Basil")
        ctx.scene.addItem(plant)
        bed.add_child_id(plant.item_id)
        plant.parent_bed_id = bed.item_id
        plants.append(plant)
    before = bed.child_item_ids

    result = _array_of_bed(ctx, how, bed)
    copies = [_find(ctx, i) for i in result["item_ids"]]
    assert copies and all(c.object_type is ObjectType.RAISED_BED for c in copies)

    def links_hold() -> None:
        assert [p.parent_bed_id for p in plants] == [bed.item_id] * 3
        assert bed.child_item_ids == before
        assert all(c.child_item_ids == [] for c in copies)

    links_hold()
    ctx.command_manager.undo()
    assert bed.child_item_ids == before
    ctx.command_manager.redo()
    links_hold()


@pytest.mark.parametrize("with_pot", [False, True])
def test_an_array_of_a_grouped_bed_links_its_copied_plant(ctx: OpContext, with_pot: bool) -> None:
    """An array copies a GROUP too. Its copied plant was not tracked (only top-level items
    were), so it stood in the copied bed linked to nothing. It now takes the smallest
    parent holding its point (#443): the copied bed, or a smaller pot lying there; one
    undo takes the link back."""
    from open_garden_planner.ui.canvas.items import GroupItem

    scene, view = ctx.scene, ctx.view
    bed = RectangleItem(x=500.0, y=500.0, width=300.0, height=300.0,
                        object_type=ObjectType.RAISED_BED)
    scene.addItem(bed)
    plant = CircleItem(710.0, 710.0, 3.0, object_type=ObjectType.PERENNIAL)
    scene.addItem(plant)
    bed.add_child_id(plant.item_id)
    plant.parent_bed_id = bed.item_id
    pot = None
    if with_pot:
        pot = CircleItem(1710.0, 710.0, 20.0, object_type=ObjectType.CONTAINER_ROUND)
        scene.addItem(pot)
    scene.clearSelection()
    bed.setSelected(True)
    plant.setSelected(True)
    view.group_selected()
    group = next(i for i in scene.items() if isinstance(i, GroupItem) and i.parentItem() is None)
    result = create_linear_array(ctx, item_id=str(group.item_id), count=2, spacing_cm=1000.0)
    kids = _find(ctx, result["item_ids"][0]).childItems()
    new_bed = next(c for c in kids if getattr(c, "object_type", None) is ObjectType.RAISED_BED)
    new_plant = next(c for c in kids if getattr(c, "object_type", None) is ObjectType.PERENNIAL)
    holder = pot if pot is not None else new_bed
    assert new_plant.parent_bed_id == holder.item_id
    assert holder.child_item_ids == [new_plant.item_id]
    assert plant.parent_bed_id == bed.item_id and bed.child_item_ids == [plant.item_id]
    ctx.command_manager.undo()
    if pot is not None:
        assert pot.child_item_ids == []
    assert bed.child_item_ids == [plant.item_id]
