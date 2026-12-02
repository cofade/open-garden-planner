"""``set_objects_layer``: several objects onto one layer as ONE undo step (#826).

The canvas context menu's Move to Layer moves the whole selection in one step; the
Properties panel's Layer field and the item Properties dialog move one object. All
three run this operation; the GUI alone may move onto a locked layer (``onto_locked``).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.models.layer import Layer
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.layers import (
    move_items_to_layer,
    set_object_layer,
    set_objects_layer,
)


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene()
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    scene.add_layer(Layer(name="Paths"))
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view))


def _layers(ctx: OpContext) -> tuple[Layer, Layer]:
    first = next(layer for layer in ctx.scene.layers if layer.name != "Paths")
    paths = next(layer for layer in ctx.scene.layers if layer.name == "Paths")
    return first, paths


def _on(ctx: OpContext, item: Any, layer: Layer) -> Any:
    item.layer_id = layer.id
    ctx.scene.addItem(item)
    return item


def test_it_is_registered_as_a_token_gated_plan_write() -> None:
    spec = OPERATIONS["set_objects_layer"]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
        "layers", "plan_write", "write_token", "one_step")
    assert spec.params[:2] == ("item_ids", "layer_id")


def test_several_objects_move_in_one_step_and_one_undo_restores_them(
    ctx: OpContext,
) -> None:
    first, paths = _layers(ctx)
    a = _on(ctx, RectangleItem(0, 0, 100, 100), first)
    b = _on(ctx, RectangleItem(300, 0, 100, 100), first)
    manager = ctx.command_manager
    depth = manager.undo_depth

    result = set_objects_layer(
        ctx, item_ids=[str(a.item_id), str(b.item_id)], layer_id=str(paths.id)
    )

    assert (a.layer_id, b.layer_id) == (paths.id, paths.id)
    assert result["changed_item_ids"] == [str(a.item_id), str(b.item_id)]
    assert manager.undo_depth == depth + 1
    manager.undo()
    assert (a.layer_id, b.layer_id) == (first.id, first.id)


def test_an_object_already_there_is_left_out_of_the_change(ctx: OpContext) -> None:
    first, paths = _layers(ctx)
    a = _on(ctx, RectangleItem(0, 0, 100, 100), first)
    b = _on(ctx, RectangleItem(300, 0, 100, 100), paths)

    result = set_objects_layer(
        ctx, item_ids=[str(a.item_id), str(b.item_id)], layer_id=str(paths.id)
    )

    assert result["changed_item_ids"] == [str(a.item_id)]
    ctx.command_manager.undo()
    assert (a.layer_id, b.layer_id) == (first.id, paths.id)


def _refused(ctx: OpContext, code: str, **params: Any) -> None:
    depth = ctx.command_manager.undo_depth
    with pytest.raises(OperationRefused) as caught:
        set_objects_layer(ctx, **params)
    assert caught.value.code == code
    assert ctx.command_manager.undo_depth == depth


def test_every_refusal_changes_nothing(ctx: OpContext) -> None:
    first, paths = _layers(ctx)
    a = _on(ctx, RectangleItem(0, 0, 100, 100), first)
    _refused(ctx, "unchanged", item_ids=[str(a.item_id)], layer_id=str(first.id))
    _refused(ctx, "repeated_id", item_ids=[str(a.item_id)] * 2, layer_id=str(paths.id))
    _refused(ctx, "empty_list", item_ids=[], layer_id=str(paths.id))
    from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem

    pin = _on(ctx, JournalPinItem(50.0, 50.0, note_id="n1"), first)
    _refused(ctx, "journal_pin", item_ids=[str(pin.item_id)], layer_id=str(paths.id))
    paths.locked = True
    _refused(ctx, "locked_layer", item_ids=[str(a.item_id)], layer_id=str(paths.id))
    assert a.layer_id == first.id


def test_the_gui_may_move_onto_a_locked_layer(ctx: OpContext) -> None:
    """The menu and the panel list every layer, a locked one too (``onto_locked``)."""
    first, paths = _layers(ctx)
    paths.locked = True
    a = _on(ctx, RectangleItem(0, 0, 100, 100), first)

    set_objects_layer(ctx, item_ids=[str(a.item_id)], layer_id=str(paths.id), onto_locked=True)

    assert a.layer_id == paths.id


def test_set_object_layer_refusals_carry_codes_and_the_same_text(ctx: OpContext) -> None:
    """The two code-less ValueErrors became OperationRefused; the agent's text is the same."""
    first, paths = _layers(ctx)
    a = _on(ctx, RectangleItem(0, 0, 100, 100), first)
    with pytest.raises(OperationRefused) as caught:
        set_object_layer(ctx, item_id=str(a.item_id), layer_id=str(first.id))
    assert caught.value.code == "unchanged"
    assert str(caught.value) == f"{a.item_id} is already on layer {first.name!r}; nothing to do."
    paths.locked = True
    with pytest.raises(OperationRefused) as caught:
        set_object_layer(ctx, item_id=str(a.item_id), layer_id=str(paths.id))
    assert caught.value.code == "locked_layer"
    assert str(caught.value) == (
        "The target layer 'Paths' is locked; objects cannot be moved onto a locked "
        "layer. Unlock it first with set_layer_property(layer_id, locked=False)."
    )


def test_the_gui_helper_moves_a_selection_in_one_step(ctx: OpContext) -> None:
    first, paths = _layers(ctx)
    a = _on(ctx, RectangleItem(0, 0, 100, 100), first)
    tree = _on(ctx, CircleItem(500, 500, 30, object_type=ObjectType.TREE), first)
    manager = ctx.scene.views()[0].command_manager
    depth = manager.undo_depth

    assert move_items_to_layer(None, [a, tree], paths.id)

    assert (a.layer_id, tree.layer_id) == (paths.id, paths.id)
    assert manager.undo_depth == depth + 1
    assert not move_items_to_layer(None, [a, tree], paths.id), "nothing left to move"
    assert manager.undo_depth == depth + 1
