"""#1043 - ``set_object_height`` as an operation (``ui/operations/properties.py``).

Driven without the app, over a scene and a context. A height is the property table's
``object_height_cm`` row (the Properties panel's own command); one call is one undo
step; a value the object already has pushes no step and returns ``changed=False``
(the published tool description); every refusal leaves the plan and the stack alone.
"""

from __future__ import annotations

import datetime
from types import SimpleNamespace
from typing import Any

import pytest

from open_garden_planner.core import object_height as oh
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import GroupItem, RectangleItem, TextItem
from open_garden_planner.ui.operations import properties as ops
from open_garden_planner.ui.operations.context import OpContext


class _Context(OpContext):
    """The app-free context, with a fixed plan date (no SimClock, no workspace)."""

    def plan_date(self) -> datetime.date:
        return datetime.date(2026, 6, 1)


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    return _Context(SimpleNamespace(
        canvas_scene=scene, canvas_view=view, _project_manager=ProjectManager()))


@pytest.fixture
def house(ctx: OpContext) -> RectangleItem:
    item = RectangleItem(300, 900, 800, 600, ObjectType.HOUSE, "House",
                         layer_id=ctx.scene.layers[0].id)
    ctx.scene.addItem(item)
    return item


def _depth(ctx: OpContext) -> int:
    return len(ctx.command_manager._undo_stack)


def test_the_operation_is_registered_as_one_property_write() -> None:
    spec = OPERATIONS["set_object_height"]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
        "properties", "plan_write", "write_token", "one_step")
    assert tuple(spec.params) == ("item_id", "height_cm")


def test_a_height_is_one_undo_step_and_one_undo_restores_it(
    ctx: OpContext, house: RectangleItem
) -> None:
    depth = _depth(ctx)
    result = ops.set_object_height(ctx, item_id=str(house.item_id), height_cm=520.5)
    assert result["changed"] is True and result["undo_description"]
    assert result["explicit_height_cm"] == 520.5  # a fraction is kept as given
    assert (result["height_cm"], result["source"]) == (520.5, "custom")
    assert result["as_of_date"] == "2026-06-01"
    assert _depth(ctx) == depth + 1
    ctx.command_manager.undo()
    assert oh.METADATA_KEY not in house.metadata
    ctx.command_manager.redo()
    assert house.metadata[oh.METADATA_KEY] == 520.5


def test_null_clears_the_height(ctx: OpContext, house: RectangleItem) -> None:
    ops.set_object_height(ctx, item_id=str(house.item_id), height_cm=300)
    result = ops.set_object_height(ctx, item_id=str(house.item_id), height_cm=None)
    assert result["changed"] is True
    assert (result["explicit_height_cm"], result["previous_explicit_height_cm"]) == (None, 300.0)
    assert result["source"] == "default"
    assert oh.METADATA_KEY not in house.metadata


def test_the_value_it_already_has_pushes_no_step(ctx: OpContext, house: RectangleItem) -> None:
    ops.set_object_height(ctx, item_id=str(house.item_id), height_cm=520)
    depth = _depth(ctx)
    result = ops.set_object_height(ctx, item_id=str(house.item_id), height_cm=520)
    assert (result["changed"], result["undo_description"]) == (False, None)
    assert result["height_cm"] == 520.0
    assert _depth(ctx) == depth


@pytest.mark.parametrize("bad", [0, -5, 5000.01, float("nan"), True, "12"])
def test_an_invalid_height_is_refused_and_changes_nothing(
    ctx: OpContext, house: RectangleItem, bad: Any
) -> None:
    depth = _depth(ctx)
    with pytest.raises(OperationRefused) as refused:
        ops.set_object_height(ctx, item_id=str(house.item_id), height_cm=bad)
    assert refused.value.code == "invalid_value"
    assert oh.METADATA_KEY not in house.metadata
    assert _depth(ctx) == depth


def test_an_object_without_a_height_field_is_refused(ctx: OpContext) -> None:
    note = TextItem(300, 300, content="Note")
    ctx.scene.addItem(note)
    depth = _depth(ctx)
    with pytest.raises(OperationRefused, match="which has no vertical height to set"):
        ops.set_object_height(ctx, item_id=str(note.item_id), height_cm=100)
    assert _depth(ctx) == depth


def test_a_group_member_is_refused(ctx: OpContext, house: RectangleItem) -> None:
    other = RectangleItem(2000, 900, 200, 200, ObjectType.GENERIC_RECTANGLE,
                          layer_id=ctx.scene.layers[0].id)
    ctx.scene.addItem(other)
    group = GroupItem()
    ctx.scene.addItem(group)
    group.addToGroup(house)
    group.addToGroup(other)
    with pytest.raises(ValueError, match="member of a group"):
        ops.set_object_height(ctx, item_id=str(house.item_id), height_cm=100)
    assert oh.METADATA_KEY not in house.metadata
