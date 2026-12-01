"""``boolean_objects``: union, intersect and subtract as an operation (#832).

Subtract is ``item_ids[0]`` minus ``item_ids[1]``: the order given decides. Every refusal has
its OWN code and sentence (the GUI maps the eight "linked" causes onto its one old sentence)
and leaves the plan and the undo stack untouched.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.models.layer import Layer
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, PolygonItem, RectangleItem
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.editing import (
    BOOLEAN_LINKED_CODES,
    BooleanRefused,
    boolean_objects,
)


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=3000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view))


def _rect(ctx: OpContext, x: float, y: float, w: float = 200.0, h: float = 100.0,
          name: str = "R") -> RectangleItem:
    item = RectangleItem(x=x, y=y, width=w, height=h,
                         object_type=ObjectType.GENERIC_RECTANGLE, name=name)
    ctx.scene.addItem(item)
    return item


def _ids(*items: Any) -> list[str]:
    return [str(i.item_id) for i in items]


def _depth(ctx: OpContext) -> int:
    return int(ctx.command_manager.undo_depth)


def _count(ctx: OpContext) -> int:
    return len([i for i in ctx.scene.items() if hasattr(i, "item_id")])


def _area(item: PolygonItem) -> float:
    pts = [item.mapToScene(p) for p in item.polygon()]
    total = 0.0
    for a, b in zip(pts, [*pts[1:], pts[0]], strict=True):
        total += a.x() * b.y() - b.x() * a.y()
    return abs(total) / 2.0


def _find(ctx: OpContext, item_id: str) -> Any:
    return ctx.scene.find_item_by_id(UUID(item_id))


def test_registered_as_a_token_gated_plan_write() -> None:
    spec = OPERATIONS["boolean_objects"]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
        "editing", "plan_write", "write_token", "one_step")


def test_union_replaces_the_shapes_by_one_polygon_and_one_undo_restores_them(
    ctx: OpContext,
) -> None:
    a, b = _rect(ctx, 100, 100), _rect(ctx, 250, 100)
    depth = _depth(ctx)
    result = boolean_objects(ctx, item_ids=_ids(a, b), operation="union")

    assert result["action"] == "boolean_objects" and result["operation"] == "union"
    assert result["removed_item_ids"] == _ids(a, b)
    merged = _find(ctx, result["item_id"])
    assert isinstance(merged, PolygonItem) and round(_area(merged)) == 350 * 100
    assert a.scene() is None and b.scene() is None and _count(ctx) == 1
    assert _depth(ctx) == depth + 1
    ctx.command_manager.undo()
    assert a.scene() is ctx.scene and b.scene() is ctx.scene and merged.scene() is None


def test_union_accepts_three_shapes_and_shapes_that_only_touch(ctx: OpContext) -> None:
    a, b, c = _rect(ctx, 100, 100), _rect(ctx, 300, 100), _rect(ctx, 500, 100)
    result = boolean_objects(ctx, item_ids=_ids(a, b, c), operation="union")
    assert round(_area(_find(ctx, result["item_id"]))) == 600 * 100


def test_intersect_keeps_the_common_part(ctx: OpContext) -> None:
    a, b = _rect(ctx, 100, 100), _rect(ctx, 250, 100)
    result = boolean_objects(ctx, item_ids=_ids(a, b), operation="intersect")
    assert round(_area(_find(ctx, result["item_id"]))) == 50 * 100


def test_subtracting_a_shape_that_covers_the_first_leaves_nothing(ctx: OpContext) -> None:
    big = _rect(ctx, 100, 100, 400, 100, "Big")
    small = _rect(ctx, 250, 100, 100, 100, "Small")
    with pytest.raises(BooleanRefused) as refused:
        boolean_objects(ctx, item_ids=_ids(small, big), operation="subtract")
    assert refused.value.code == "empty_result" and _count(ctx) == 2


def test_subtract_order_changes_which_shape_remains(ctx: OpContext) -> None:
    a = _rect(ctx, 100, 100, 200, 100, "A")
    b = _rect(ctx, 200, 100, 200, 100, "B")
    ab = boolean_objects(ctx, item_ids=_ids(a, b), operation="subtract")
    left = _find(ctx, ab["item_id"])
    xs = sorted(round(left.mapToScene(p).x()) for p in left.polygon())
    assert xs[0] == 100 and xs[-1] == 200, "A minus B keeps the west part of A"
    ctx.command_manager.undo()
    ba = boolean_objects(ctx, item_ids=_ids(b, a), operation="subtract")
    right = _find(ctx, ba["item_id"])
    xs = sorted(round(right.mapToScene(p).x()) for p in right.polygon())
    assert xs[0] == 300 and xs[-1] == 400, "B minus A keeps the east part of B"


def test_the_result_takes_the_layer_name_and_metadata_of_the_first_shape_with_metadata(
    ctx: OpContext,
) -> None:
    layer = Layer(name="Beds")
    ctx.scene.add_layer(layer)
    a = _rect(ctx, 100, 100, name="Plain")
    b = _rect(ctx, 250, 100, name="Tagged")
    for item in (a, b):
        item.layer_id = layer.id
    b.metadata["note"] = "kept"
    result = boolean_objects(ctx, item_ids=_ids(a, b), operation="union")
    merged = _find(ctx, result["item_id"])
    assert merged.name == "Tagged" and merged.layer_id == layer.id
    assert merged.metadata == {"note": "kept"} and merged.metadata is not b.metadata


def _refusal(ctx: OpContext, item_ids: list[str], operation: str = "union") -> OperationRefused:
    depth, count = _depth(ctx), _count(ctx)
    with pytest.raises(OperationRefused) as refused:
        boolean_objects(ctx, item_ids=item_ids, operation=operation)
    assert (_depth(ctx), _count(ctx)) == (depth, count), "the plan and the undo stack are untouched"
    assert str(refused.value)
    return refused.value


def test_the_operation_and_the_count_are_checked(ctx: OpContext) -> None:
    a, b, c = _rect(ctx, 100, 100), _rect(ctx, 250, 100), _rect(ctx, 400, 100)
    assert _refusal(ctx, _ids(a, b), "xor").code == "bad_operation"
    assert _refusal(ctx, _ids(a, b, c), "subtract").code == "wrong_count"
    assert _refusal(ctx, _ids(a, b, c), "intersect").code == "wrong_count"
    assert _refusal(ctx, _ids(a), "union").code == "wrong_count"


def test_each_cause_has_its_own_code_and_sentence(ctx: OpContext) -> None:
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    other = _rect(ctx, 250, 100)
    seen: dict[str, str] = {}

    plant = CircleItem(center_x=200.0, center_y=150.0, radius=30.0,
                       object_type=ObjectType.PERENNIAL, name="Basil")
    ctx.scene.addItem(plant)
    seen["plant"] = str(_refusal(ctx, _ids(plant, other)))

    linked = _rect(ctx, 100, 100, name="Linked")
    linked.parent_bed_id = other.item_id
    seen["linked_to_bed"] = str(_refusal(ctx, _ids(linked, other)))
    linked.parent_bed_id = None

    holder = _rect(ctx, 100, 100, name="Holder")
    holder.add_child_id(plant.item_id)
    seen["has_children"] = str(_refusal(ctx, _ids(holder, other)))
    holder.remove_child_id(plant.item_id)

    tagged = _rect(ctx, 100, 100, name="Tagged")
    tagged.metadata["guild"] = {"guild_id": "x"}
    seen["linked_data"] = str(_refusal(ctx, _ids(tagged, other)))
    del tagged.metadata["guild"]

    constrained = _rect(ctx, 100, 100, name="Constrained")
    ctx.scene.constraint_graph.add_constraint(
        AnchorRef(constrained.item_id, AnchorType.CENTER),
        AnchorRef(other.item_id, AnchorType.CENTER), 200.0)
    seen["constrained"] = str(_refusal(ctx, _ids(constrained, other)))

    assert len(set(seen.values())) == len(seen), "no two causes share a sentence"
    codes = {
        "plant": "plant", "linked_to_bed": "linked_to_bed", "has_children": "has_children",
        "linked_data": "linked_data", "constrained": "constrained",
    }
    assert set(codes) == set(seen) and set(codes.values()) <= BOOLEAN_LINKED_CODES


def test_locked_layer_different_layers_and_different_data(ctx: OpContext) -> None:
    one, two = Layer(name="One"), Layer(name="Two")
    ctx.scene.add_layer(one)
    ctx.scene.add_layer(two)
    a, b = _rect(ctx, 100, 100), _rect(ctx, 250, 100)
    a.layer_id, b.layer_id = one.id, two.id
    assert _refusal(ctx, _ids(a, b)).code == "different_layers"
    b.layer_id = one.id
    a.metadata["k"], b.metadata["k"] = 1, 2
    assert _refusal(ctx, _ids(a, b)).code == "different_data"
    b.metadata["k"] = 1
    boolean_objects(ctx, item_ids=_ids(a, b), operation="union")  # equal data is fine
    ctx.command_manager.undo()
    one.locked = True
    with pytest.raises(ValueError, match="locked layer"):
        boolean_objects(ctx, item_ids=_ids(a, b), operation="union")


def test_geometry_refusals(ctx: OpContext) -> None:
    far = _rect(ctx, 100, 100), _rect(ctx, 800, 100)
    assert _refusal(ctx, _ids(*far), "union").code == "not_connected"
    assert _refusal(ctx, _ids(*far), "intersect").code == "no_overlap"
    touching = _rect(ctx, 100, 400), _rect(ctx, 300, 400)
    assert _refusal(ctx, _ids(*touching), "intersect").code == "no_overlap"
    boolean_objects(ctx, item_ids=_ids(*touching), operation="union")  # touching unions fine


def test_a_union_with_a_hole_is_refused(ctx: OpContext) -> None:
    ring = [_rect(ctx, 100, 100, 300, 100), _rect(ctx, 100, 400, 300, 100),
            _rect(ctx, 100, 100, 100, 400), _rect(ctx, 300, 100, 100, 400)]
    assert _refusal(ctx, _ids(*ring)).code == "has_hole"


def test_a_shape_that_is_not_closed_is_refused(ctx: OpContext) -> None:
    from PyQt6.QtCore import QPointF

    from open_garden_planner.ui.canvas.items import PolylineItem

    a = _rect(ctx, 100, 100)
    line = PolylineItem([QPointF(150, 100), QPointF(500, 100)], object_type=ObjectType.PATH)
    ctx.scene.addItem(line)
    assert _refusal(ctx, _ids(a, line)).code == "not_closed"


def test_the_vertex_cap_is_refused_with_its_numbers(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.ui.canvas.items import polygon_item

    a, b = _rect(ctx, 100, 100), _rect(ctx, 250, 100)
    monkeypatch.setattr(polygon_item, "MAX_POLYGON_VERTICES", 3)
    refused = _refusal(ctx, _ids(a, b))
    assert refused.code == "too_many_vertices"
    assert refused.details["limit"] == 3 and refused.details["count"] > 3


def test_an_unknown_id_and_a_repeated_id_are_refused(ctx: OpContext) -> None:
    a = _rect(ctx, 100, 100)
    with pytest.raises(ValueError, match="No object with id"):
        boolean_objects(ctx, item_ids=[str(a.item_id), "00000000-0000-0000-0000-000000000000"],
                        operation="union")
    assert _refusal(ctx, _ids(a, a)).code == "repeated_id"


def test_a_shape_drawn_with_a_picture_is_refused_as_a_sprite(ctx: OpContext) -> None:
    shed = RectangleItem(x=100.0, y=100.0, width=200.0, height=100.0,
                         object_type=ObjectType.RAISED_BED, name="Bed")
    ctx.scene.addItem(shed)
    other = _rect(ctx, 250, 100)
    assert shed.paints_sprite
    assert _refusal(ctx, _ids(shed, other)).code == "sprite"


def test_the_shared_body_refuses_a_group_member_by_itself(ctx: OpContext) -> None:
    from open_garden_planner.core.commands import GroupCommand
    from open_garden_planner.ui.operations.editing import plan_boolean

    a, b, c = _rect(ctx, 100, 100), _rect(ctx, 250, 100), _rect(ctx, 400, 100)
    ctx.command_manager.execute(GroupCommand(ctx.scene, [a, b]))
    with pytest.raises(BooleanRefused) as refused:
        plan_boolean(ctx, [a, c], "union")  # the window can hand the body a member
    assert refused.value.code == "group_member"


@pytest.mark.parametrize("operation", ["union", "intersect", "subtract"])
def test_a_shape_with_garden_records_is_refused_as_split_refuses_it(
    qtbot: Any, operation: str
) -> None:
    """A boolean replaces its inputs by a new polygon, so soil, pest or harvest records
    keyed by an input's id would be orphaned (package-2 review): refused, as the split
    refuses it (``tracking_records``)."""
    from open_garden_planner.core.project import ProjectManager

    scene = CanvasScene(width_cm=3000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    manager = ProjectManager()
    ctx = OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view,
                                    _project_manager=manager))
    a, b = _rect(ctx, 100, 100), _rect(ctx, 200, 150)
    manager._soil_tests[str(b.item_id)] = {"records": []}
    before = _count(ctx)
    with pytest.raises(OperationRefused) as refused:
        boolean_objects(ctx, item_ids=_ids(a, b), operation=operation)
    assert refused.value.code == "tracking_records"
    assert _depth(ctx) == 0 and _count(ctx) == before


def test_subtracting_a_shape_inside_the_other_would_leave_a_hole_and_is_refused(
    ctx: OpContext,
) -> None:
    """Dogfood H: the result was an 11-vertex keyhole polygon with a zero-width bridge.
    A polygon cannot have a hole, so the subtract is refused, as a union with a hole is."""
    outer = _rect(ctx, 100, 100, 400, 300)
    inner = _rect(ctx, 200, 200, 100, 100)
    before = _count(ctx)
    with pytest.raises(OperationRefused) as refused:
        boolean_objects(ctx, item_ids=_ids(outer, inner), operation="subtract")
    assert refused.value.code == "has_hole"
    assert _depth(ctx) == 0 and _count(ctx) == before
    # A notch that reaches the edge is no hole and still works.
    notch = _rect(ctx, 450, 200, 100, 100)
    boolean_objects(ctx, item_ids=_ids(outer, notch), operation="subtract")
    assert _depth(ctx) == 1
