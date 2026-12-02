"""``create_reference_point`` and ``edit_reference_point`` (#826 group A; #666, ADR-080).

For each: the registry spec, the success path as exactly ONE undo step that one undo
reverses, and every refusal with the plan and the undo depth untouched. A reference point
is the ``GENERIC_CIRCLE`` record plus ``metadata.reference_point``; its binding is
``reference_point_parent_id``, never ``parent_bed_id``.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core import reference_points as ref
from open_garden_planner.core.constraints import ConstraintType
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.models.layer import Layer
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem, ReferencePointItem
from open_garden_planner.ui.operations import geometry as ops
from open_garden_planner.ui.operations.context import OpContext


@pytest.fixture
def rig(qtbot: Any) -> tuple[OpContext, RectangleItem]:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene)
    qtbot.addWidget(view)
    bed = RectangleItem(100, 100, 400, 200, object_type=ObjectType.GENERIC_RECTANGLE)
    scene.addItem(bed)
    return view.operation_context, bed


def _points(ctx: OpContext) -> list[dict[str, Any]]:
    """Every reference point as it is saved."""
    return sorted(
        (
            {"name": item.name, "pos": (item.pos().x(), item.pos().y()),
             "metadata": dict(item.metadata), "layer": item.layer_id}
            for item in ctx.scene.items() if ref.is_reference_point(item)
        ),
        key=repr,
    )


def _refuses(ctx: OpContext, code: str, call: Any, **params: Any) -> None:
    depth, before = ctx.command_manager.undo_depth, _points(ctx)
    with pytest.raises(OperationRefused) as caught:
        call(ctx, **params)
    assert caught.value.code == code, caught.value.message
    assert ctx.command_manager.undo_depth == depth
    assert _points(ctx) == before


def _one_step(ctx: OpContext, call: Any, **params: Any) -> dict[str, Any]:
    manager = ctx.command_manager
    depth, before = manager.undo_depth, _points(ctx)
    result = call(ctx, **params)
    after = _points(ctx)
    assert manager.undo_depth == depth + 1
    assert result["undo_description"] == manager.undo_description
    manager.undo()
    assert _points(ctx) == before
    manager.redo()
    assert _points(ctx) == after
    return result


def _item(ctx: OpContext, item_id: str) -> Any:
    return ctx.scene.find_item_by_id(UUID(item_id))


@pytest.mark.parametrize("name", ["create_reference_point", "edit_reference_point"])
def test_the_registered_specs(name: str) -> None:
    spec = OPERATIONS[name]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
        "geometry", "plan_write", "write_token", "one_step")


# ── create ────────────────────────────────────────────────────────────────────────────


def test_create_an_independent_point_is_one_step(rig: Any) -> None:
    ctx, _bed = rig
    result = _one_step(ctx, ops.create_reference_point, x=240.0, y=180.0, name=" Stake A ")
    point = _item(ctx, result["item_id"])
    assert isinstance(point, ReferencePointItem)
    assert point.object_type == ObjectType.GENERIC_CIRCLE
    assert point.name == "Stake A"
    assert (result["x"], result["y"], result["parent_id"]) == (240.0, 180.0, None)
    assert point.metadata == ref.build_metadata()
    assert point.layer_id == ctx.scene.active_layer.id


def test_create_on_an_outline_projects_and_binds_without_a_bed_link(rig: Any) -> None:
    ctx, bed = rig
    result = _one_step(ctx, ops.create_reference_point, x=300.0, y=102.0,
                       parent_id=str(bed.item_id), on_contour=True, size_mode="screen_px",
                       color="#ff0000", stroke_width=3)
    point = _item(ctx, result["item_id"])
    assert (result["x"], result["y"]) == (300.0, 100.0), "on the edge, not 2 cm off it"
    assert ref.parent_id(point.metadata) == bed.item_id and ref.on_contour(point.metadata)
    assert point.parent_bed_id is None, "a datum is never a bed member (ADR-080)"
    assert ref.size_value(point.metadata) == ref.DEFAULT_SIZE_PX
    assert point.metadata[ref.COLOR] == "#ff0000", "stored as the agent gave it"


def test_create_lands_on_the_top_open_layer_when_the_active_one_is_locked(rig: Any) -> None:
    ctx, _bed = rig
    scene = ctx.scene
    scene.active_layer.locked = True
    spare = Layer(name="Spare")
    scene.add_layer(spare)
    result = ops.create_reference_point(ctx, x=10.0, y=10.0)
    assert _item(ctx, result["item_id"]).layer_id == spare.id
    for layer in scene.layers:
        layer.locked = True
    _refuses(ctx, "no_layer", ops.create_reference_point, x=10.0, y=10.0)


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"x": float("nan"), "y": 0.0}, "invalid_value"),
        ({"x": 1e9, "y": 0.0}, "invalid_value"),
        ({"x": 0.0, "y": 0.0, "name": 5}, "invalid_name"),
        ({"x": 0.0, "y": 0.0, "on_contour": True}, "contour_needs_parent"),
        ({"x": 0.0, "y": 0.0, "on_contour": "yes"}, "invalid_value"),
        ({"x": 0.0, "y": 0.0, "parent_id": "nope"}, "unknown_parent"),
        ({"x": 0.0, "y": 0.0, "parent_id": "00000000-0000-0000-0000-000000000000"},
         "unknown_parent"),
        ({"x": 0.0, "y": 0.0, "size_mode": "mm"}, "invalid_size_mode"),
        ({"x": 0.0, "y": 0.0, "size": 101}, "invalid_size"),
        ({"x": 0.0, "y": 0.0, "size_mode": "screen_px", "size": 65}, "invalid_size"),
        ({"x": 0.0, "y": 0.0, "color": "teal"}, "invalid_color"),
        ({"x": 0.0, "y": 0.0, "color": "#12345"}, "invalid_color"),
        ({"x": 0.0, "y": 0.0, "stroke_width": 9}, "invalid_stroke_width"),
    ],
)
def test_create_refusals(rig: Any, params: dict[str, Any], code: str) -> None:
    ctx, _bed = rig
    _refuses(ctx, code, ops.create_reference_point, **params)


def test_create_refuses_a_parent_that_has_no_straight_outline(rig: Any) -> None:
    ctx, _bed = rig
    disc = CircleItem(800, 800, 50)
    ctx.scene.addItem(disc)
    _refuses(ctx, "not_a_parent", ops.create_reference_point, x=0.0, y=0.0,
             parent_id=str(disc.item_id))


# ── edit ──────────────────────────────────────────────────────────────────────────────


def _placed(ctx: OpContext, **params: Any) -> str:
    return str(ops.create_reference_point(ctx, **{"x": 300.0, "y": 150.0, **params})["item_id"])


def test_edit_changes_only_what_is_given(rig: Any) -> None:
    ctx, _bed = rig
    item_id = _placed(ctx, name="A", color="#00ff00")
    _one_step(ctx, ops.edit_reference_point, item_id=item_id, name="B", size=10)
    point = _item(ctx, item_id)
    assert (point.name, ref.size_value(point.metadata)) == ("B", 10.0)
    assert point.metadata[ref.COLOR] == "#00ff00", "the colour is kept, as it was given"


def test_edit_attaches_to_an_outline_moves_onto_it_and_detaches(rig: Any) -> None:
    ctx, bed = rig
    item_id = _placed(ctx, y=104.0)
    result = _one_step(ctx, ops.edit_reference_point, item_id=item_id,
                       parent_id=str(bed.item_id), on_contour=True)
    assert (result["x"], result["y"]) == (300.0, 100.0)
    result = _one_step(ctx, ops.edit_reference_point, item_id=item_id, parent_id="")
    assert result["parent_id"] is None and result["on_contour"] is False
    assert (result["x"], result["y"]) == (300.0, 100.0), "detaching moves nothing"


def test_a_new_size_mode_without_a_size_takes_its_default(rig: Any) -> None:
    ctx, _bed = rig
    item_id = _placed(ctx)
    ops.edit_reference_point(ctx, item_id=item_id, size_mode="screen_px")
    assert ref.size_value(_item(ctx, item_id).metadata) == ref.DEFAULT_SIZE_PX


def test_edit_refusals(rig: Any) -> None:
    ctx, bed = rig
    item_id = _placed(ctx, color="#168c9e")
    _refuses(ctx, "unchanged", ops.edit_reference_point, item_id=item_id, name="",
             color="#ff168c9e")
    _refuses(ctx, "contour_needs_parent", ops.edit_reference_point, item_id=item_id,
             on_contour=True)
    _refuses(ctx, "invalid_size", ops.edit_reference_point, item_id=item_id, size=0.5)
    _refuses(ctx, "not_a_reference_point", ops.edit_reference_point,
             item_id=str(bed.item_id), name="X")
    _refuses(ctx, "invalid_id", ops.edit_reference_point, item_id="nope", name="X")


def test_edit_refuses_a_binding_change_of_a_point_locked_in_place(rig: Any) -> None:
    from open_garden_planner.ui.operations.constraints import lock_object_position

    ctx, bed = rig
    item_id = _placed(ctx)
    lock_object_position(ctx, item_id=item_id)
    _refuses(ctx, "position_locked", ops.edit_reference_point, item_id=item_id,
             parent_id=str(bed.item_id))
    _one_step(ctx, ops.edit_reference_point, item_id=item_id, name="Still editable")


def test_edit_refuses_a_parent_for_a_constrained_point(rig: Any) -> None:
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    ctx, bed = rig
    item_id = _placed(ctx)
    other = _placed(ctx, x=900.0)
    ctx.scene.constraint_graph.add_constraint(
        AnchorRef(UUID(item_id), AnchorType.CENTER), AnchorRef(UUID(other), AnchorType.CENTER),
        600.0, constraint_type=ConstraintType.DISTANCE)
    _refuses(ctx, "constrained_attachment", ops.edit_reference_point, item_id=item_id,
             parent_id=str(bed.item_id))


def test_a_locked_point_whose_parent_is_gone_can_still_be_renamed(rig: Any) -> None:
    """The editor hands a locked point's binding back as it is, a deleted parent's id
    included; that is the binding the point has, not a new parent to check."""
    from open_garden_planner.ui.operations.constraints import lock_object_position

    ctx, bed = rig
    item_id = _placed(ctx, parent_id=str(bed.item_id))
    lock_object_position(ctx, item_id=item_id)
    ctx.scene.removeItem(bed)
    _one_step(ctx, ops.edit_reference_point, item_id=item_id, name="Renamed",
              parent_id=str(bed.item_id))
    assert ref.parent_id(_item(ctx, item_id).metadata) == bed.item_id


def test_a_point_inside_a_group_is_edited_as_the_editor_does(rig: Any) -> None:
    from open_garden_planner.ui.operations.selection import group_objects

    ctx, bed = rig
    first, second = _placed(ctx), _placed(ctx, x=600.0)
    group_objects(ctx, item_ids=[first, second])
    _one_step(ctx, ops.edit_reference_point, item_id=first, name="In a group", size=12)
    assert _item(ctx, first).name == "In a group"


def test_edit_refuses_a_point_on_a_locked_layer(rig: Any) -> None:
    ctx, _bed = rig
    item_id = _placed(ctx)
    ctx.scene.get_layer_by_id(_item(ctx, item_id).layer_id).locked = True
    _refuses(ctx, "locked_layer", ops.edit_reference_point, item_id=item_id, name="X")
    assert QPointF(300, 150) == _item(ctx, item_id).pos()
