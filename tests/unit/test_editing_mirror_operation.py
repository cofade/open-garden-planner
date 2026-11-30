"""``mirror_objects``: the operation behind the Mirror tool (#832).

Copy keeps the originals and adds reflections; Move replaces each original by a reflection
that KEEPS its id. Each success is one undo step; each refusal changes nothing.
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
    RectangleItem,
    TextItem,
)
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.editing import mirror_objects

AXIS = {"axis_x1": 1000.0, "axis_y1": 0.0, "axis_x2": 1000.0, "axis_y2": 500.0}
UNKNOWN = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=2000, height_cm=2000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view))


def _poly(ctx: OpContext) -> PolygonItem:
    item = PolygonItem(vertices=[QPointF(200, 200), QPointF(300, 200), QPointF(300, 260)],
                       object_type=ObjectType.GENERIC_POLYGON)
    ctx.scene.addItem(item)
    return item


def _find(ctx: OpContext, item_id: str) -> Any:
    return ctx.scene.find_item_by_id(UUID(item_id))


def _xs(item: PolygonItem) -> list[float]:
    return sorted(round(item.mapToScene(p).x(), 2) for p in item.polygon())


def _depth(ctx: OpContext) -> int:
    return int(ctx.command_manager.undo_depth)


def _count(ctx: OpContext) -> int:
    return len([i for i in ctx.scene.items() if hasattr(i, "item_id")])


def test_registered_as_a_token_gated_plan_write() -> None:
    spec = OPERATIONS["mirror_objects"]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
        "editing", "plan_write", "write_token", "one_step")


def test_copy_adds_the_reflection_west_to_east_and_keeps_the_original(ctx: OpContext) -> None:
    source = _poly(ctx)
    depth = _depth(ctx)
    result = mirror_objects(ctx, item_ids=[str(source.item_id)], **AXIS, copy=True)

    (new_id,) = result["item_ids"]
    assert new_id != str(source.item_id)
    assert _xs(_find(ctx, new_id)) == [1700.0, 1700.0, 1800.0], "x -> 2000 - x, west to east"
    assert _xs(source) == [200.0, 300.0, 300.0], "the original is untouched"
    assert _depth(ctx) == depth + 1
    ctx.command_manager.undo()
    assert _find(ctx, new_id) is None and _count(ctx) == 1


def test_move_keeps_the_id_and_one_undo_restores_the_original(ctx: OpContext) -> None:
    source = _poly(ctx)
    sid = str(source.item_id)
    result = mirror_objects(ctx, item_ids=[sid], **AXIS, copy=False)
    assert result["item_ids"] == [sid]
    moved = _find(ctx, sid)
    assert moved is not source and _xs(moved) == [1700.0, 1700.0, 1800.0]
    assert source.scene() is None
    assert _count(ctx) == 1
    ctx.command_manager.undo()
    assert _find(ctx, sid) is source and _xs(source) == [200.0, 300.0, 300.0]


def test_a_diagonal_axis_reflects_a_circle_about_the_line(ctx: OpContext) -> None:
    circle = CircleItem(center_x=300.0, center_y=100.0, radius=20.0,
                        object_type=ObjectType.GENERIC_CIRCLE)
    ctx.scene.addItem(circle)
    # the line y = x swaps the coordinates: (300, 100) -> (100, 300)
    result = mirror_objects(ctx, item_ids=[str(circle.item_id)], axis_x1=0.0, axis_y1=0.0,
                            axis_x2=500.0, axis_y2=500.0)
    c = _find(ctx, result["item_ids"][0]).sceneBoundingRect().center()
    assert (round(c.x(), 1), round(c.y(), 1)) == (100.0, 300.0)


def test_a_bed_is_mirrored_with_its_plants_and_the_copy_is_relinked(ctx: OpContext) -> None:
    bed = RectangleItem(x=200.0, y=200.0, width=200.0, height=100.0,
                        object_type=ObjectType.RAISED_BED, name="Bed")
    ctx.scene.addItem(bed)
    plant = CircleItem(center_x=250.0, center_y=250.0, radius=15.0,
                       object_type=ObjectType.PERENNIAL, name="Basil")
    ctx.scene.addItem(plant)
    bed.add_child_id(plant.item_id)
    plant.parent_bed_id = bed.item_id
    depth = _depth(ctx)

    result = mirror_objects(ctx, item_ids=[str(bed.item_id)], **AXIS, copy=True)

    assert result["count"] == 2 and _depth(ctx) == depth + 1
    new = [_find(ctx, i) for i in result["item_ids"]]
    new_bed = next(i for i in new if i.object_type is ObjectType.RAISED_BED)
    new_plant = next(i for i in new if i.object_type is ObjectType.PERENNIAL)
    assert new_plant.parent_bed_id == new_bed.item_id
    assert plant.parent_bed_id == bed.item_id


def test_a_constrained_object_is_copied_unconstrained_but_not_moved(
    ctx: OpContext,
) -> None:
    """A copy carries no constraint, so it may be made. A MOVE reflects an object whose
    constraints stay bound by id but whose geometry changes under them, without the live
    solver: refused (``constrained``), as every sibling geometry write is until #825
    (package-2 review P1.3)."""
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    a = _poly(ctx)
    b = RectangleItem(x=600.0, y=200.0, width=40.0, height=30.0,
                      object_type=ObjectType.GENERIC_RECTANGLE)
    ctx.scene.addItem(b)
    graph = ctx.scene.constraint_graph
    graph.add_constraint(AnchorRef(a.item_id, AnchorType.CENTER),
                         AnchorRef(b.item_id, AnchorType.CENTER), 300.0)
    mirror_objects(ctx, item_ids=[str(a.item_id)], **AXIS, copy=True)
    assert len(graph.get_item_constraints(a.item_id)) == 1
    depth, xs = ctx.command_manager.undo_depth, _xs(a)

    with pytest.raises(OperationRefused) as refused:
        mirror_objects(ctx, item_ids=[str(a.item_id)], **AXIS, copy=False)
    assert refused.value.code == "constrained"
    assert "get_geometry" in str(refused.value)
    assert ctx.command_manager.undo_depth == depth and _xs(a) == xs
    assert a.scene() is ctx.scene


def test_a_move_is_refused_when_a_carried_plant_is_constrained(ctx: OpContext) -> None:
    """The plants of a mirrored bed are reflected with it, so their constraints count."""
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType
    from open_garden_planner.ui.canvas.items import CircleItem, PolygonItem

    bed = PolygonItem(
        vertices=[QPointF(100, 100), QPointF(300, 100), QPointF(300, 300), QPointF(100, 300)],
        object_type=ObjectType.GARDEN_BED,
    )
    plant = CircleItem(200, 200, 10, object_type=ObjectType.PERENNIAL)
    other = CircleItem(900, 900, 10, object_type=ObjectType.PERENNIAL)
    for item in (bed, plant, other):
        ctx.scene.addItem(item)
    plant.parent_bed_id = bed.item_id
    bed.add_child_id(plant.item_id)
    ctx.scene.constraint_graph.add_constraint(
        AnchorRef(plant.item_id, AnchorType.CENTER), AnchorRef(other.item_id, AnchorType.CENTER),
        990.0)
    with pytest.raises(OperationRefused) as refused:
        mirror_objects(ctx, item_ids=[str(bed.item_id)], **AXIS, copy=False)
    assert refused.value.code == "constrained"
    assert ctx.command_manager.undo_depth == 0


def test_the_reflection_is_kept_on_the_canvas(ctx: OpContext) -> None:
    source = _poly(ctx)
    # an axis far outside the canvas: x = 5000 puts the reflection near x = 9700
    result = mirror_objects(ctx, item_ids=[str(source.item_id)], axis_x1=5000.0, axis_y1=0.0,
                            axis_x2=5000.0, axis_y2=100.0)
    assert max(_xs(_find(ctx, result["item_ids"][0]))) <= 2000.0


@pytest.mark.parametrize(
    ("args", "code"),
    [
        ({"axis_x1": 5.0, "axis_y1": 5.0, "axis_x2": 5.0, "axis_y2": 5.0}, "axis_has_no_length"),
        ({"axis_x1": float("nan"), "axis_y1": 0.0, "axis_x2": 1.0, "axis_y2": 1.0},
         "not_a_number"),
        ({**AXIS, "copy": "yes"}, "not_a_bool"),
        ({**AXIS, "item_ids": []}, "empty_list"),
    ],
)
def test_a_refusal_changes_nothing(ctx: OpContext, args: dict[str, Any], code: str) -> None:
    source = _poly(ctx)
    depth, count = _depth(ctx), _count(ctx)
    call = {"item_ids": [str(source.item_id)], **AXIS, **args}
    with pytest.raises(OperationRefused) as refused:
        mirror_objects(ctx, **call)
    assert refused.value.code == code
    assert (_depth(ctx), _count(ctx)) == (depth, count)
    assert _xs(source) == [200.0, 300.0, 300.0]


def test_a_kind_that_cannot_be_mirrored_is_named_and_nothing_changes(ctx: OpContext) -> None:
    source = _poly(ctx)
    text = TextItem(100.0, 100.0, "Label")
    ctx.scene.addItem(text)
    depth, count = _depth(ctx), _count(ctx)
    with pytest.raises(OperationRefused) as refused:
        mirror_objects(ctx, item_ids=[str(source.item_id), str(text.item_id)], **AXIS)
    assert refused.value.code == "not_mirrorable"
    assert (_depth(ctx), _count(ctx)) == (depth, count)


def test_a_roof_ridge_cannot_be_mirrored(ctx: OpContext) -> None:
    from open_garden_planner.ui.canvas.roof_ridge_link import build_linked_ridge

    house = RectangleItem(x=500.0, y=500.0, width=300.0, height=200.0,
                          object_type=ObjectType.HOUSE)
    ctx.scene.addItem(house)
    ridge = build_linked_ridge(house, None)
    ctx.scene.addItem(ridge)
    with pytest.raises(OperationRefused, match="mirror_objects cannot mirror"):
        mirror_objects(ctx, item_ids=[str(ridge.item_id)], **AXIS)
    assert _depth(ctx) == 0


def test_an_unknown_id_is_refused(ctx: OpContext) -> None:
    with pytest.raises(ValueError, match="No object with id"):
        mirror_objects(ctx, item_ids=[UNKNOWN], **AXIS)
    assert _depth(ctx) == 0
