"""``reorder_layers``: the operation's validation and its one undo step (#813).

The operation takes the COMPLETE new order, bottom to top, and refuses anything else
before it changes anything (the plan and the undo stack untouched).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.models.layer import Layer
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.layers import reorder_layers


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene()
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    for name in ("Middle", "Top"):
        scene.add_layer(Layer(name=name))
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view))


def _bottom_to_top(ctx: OpContext) -> list[str]:
    return [str(layer.id) for layer in reversed(ctx.scene.layers)]


def test_it_is_registered_as_a_token_gated_plan_write() -> None:
    spec = OPERATIONS["reorder_layers"]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
        "layers", "plan_write", "write_token", "one_step")
    assert spec.params == ("layer_ids",)


def test_the_new_order_is_bottom_to_top_and_one_undo_step(ctx: OpContext) -> None:
    before = _bottom_to_top(ctx)
    assert len(before) == 3
    manager = ctx.command_manager
    depth = manager.undo_depth
    wanted = list(reversed(before))  # top layer to the bottom, and so on

    result = reorder_layers(ctx, layer_ids=wanted)

    assert _bottom_to_top(ctx) == wanted
    assert str(ctx.scene.layers[-1].id) == wanted[0], "the first id is the bottom layer"
    assert result == {"action": "reorder_layers", "undo_description": "Reorder layers",
                      "layer_ids": wanted}
    assert manager.undo_depth == depth + 1
    manager.undo()
    assert _bottom_to_top(ctx) == before


@pytest.mark.parametrize(
    ("make", "code"),
    [
        (lambda ids: ids, "unchanged"),
        (lambda ids: ids[:-1], "incomplete"),
        (lambda ids: [*ids, ids[0]], "repeated_id"),
        (lambda ids: [*ids[:-1], "00000000-0000-0000-0000-000000000000"], "unknown_layer"),
        (lambda ids: [*ids[:-1], "not-a-uuid"], "invalid_id"),
        (lambda _ids: "a string", "not_a_list"),
    ],
)
def test_a_refusal_changes_nothing(ctx: OpContext, make: Any, code: str) -> None:
    before = _bottom_to_top(ctx)
    depth = ctx.command_manager.undo_depth
    with pytest.raises(OperationRefused) as refused:
        reorder_layers(ctx, layer_ids=make(list(before)))
    assert refused.value.code == code
    assert isinstance(refused.value, ValueError) and str(refused.value)
    assert _bottom_to_top(ctx) == before
    assert ctx.command_manager.undo_depth == depth
