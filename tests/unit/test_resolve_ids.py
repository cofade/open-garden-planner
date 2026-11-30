"""``resolve_ids``: ONE list rule for every multi-object tool (package 2 review, P1.1).

Two spellings of one UUID name ONE object. Before the shared resolver, ``editing`` and
``split_objects`` compared the raw strings, so ``[id, id.upper()]`` passed: a mirror
without a copy left two live objects with one UUID, a split produced overlapping pieces,
and a union of one shape succeeded. Every list tool now refuses it with ``repeated_id``
and leaves the plan and the undo stack untouched.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, PolygonItem
from open_garden_planner.ui.operations import cad_edits, editing, selection
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.resolve import RESOLVE_IDS_CODES, resolve_ids

UNKNOWN = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=3000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view))


def _square(ctx: OpContext, x: float = 1000.0) -> PolygonItem:
    item = PolygonItem(
        vertices=[QPointF(x, 1000), QPointF(x + 400, 1000), QPointF(x + 400, 1200),
                  QPointF(x, 1200)],
        object_type=ObjectType.GENERIC_POLYGON,
    )
    ctx.scene.addItem(item)
    return item


def _plant(ctx: OpContext) -> CircleItem:
    plant = CircleItem(center_x=300, center_y=300, radius=15.0, object_type=ObjectType.PERENNIAL)
    ctx.scene.addItem(plant)
    return plant


def _live_ids(ctx: OpContext) -> list[str]:
    return [str(i.item_id) for i in ctx.scene.items() if getattr(i, "item_id", None) is not None]


AXIS = {"axis_x1": 2000.0, "axis_y1": 0.0, "axis_x2": 2000.0, "axis_y2": 500.0}
LINE = {"x1": 1200.0, "y1": 900.0, "x2": 1200.0, "y2": 1300.0}

#: (name, call) for every list tool of package 2; each call gets the two spellings.
CALLS: list[tuple[str, Callable[[OpContext, list[str]], Any]]] = [
    ("mirror_move", lambda c, ids: editing.mirror_objects(c, item_ids=ids, **AXIS, copy=False)),
    ("mirror_copy", lambda c, ids: editing.mirror_objects(c, item_ids=ids, **AXIS, copy=True)),
    ("duplicate", lambda c, ids: editing.duplicate_objects(c, item_ids=ids)),
    ("copy", lambda c, ids: editing.copy_objects(c, item_ids=ids)),
    ("cut", lambda c, ids: editing.cut_objects(c, item_ids=ids)),
    ("union", lambda c, ids: editing.boolean_objects(c, item_ids=ids, operation="union")),
    ("split", lambda c, ids: cad_edits.split_objects(c, item_ids=ids, **LINE)),
    ("delete", lambda c, ids: selection.delete_objects(c, item_ids=ids)),
    ("move", lambda c, ids: selection.move_objects(c, item_ids=ids, dx=10.0, dy=0.0)),
]


@pytest.mark.parametrize(("name", "call"), CALLS, ids=[name for name, _ in CALLS])
def test_two_spellings_of_one_id_are_one_object_and_refused(
    ctx: OpContext, name: str, call: Callable[[OpContext, list[str]], Any]
) -> None:
    square = _square(ctx)
    text = str(square.item_id)
    before = _live_ids(ctx)
    with pytest.raises(OperationRefused) as refused:
        call(ctx, [text, text.upper()])
    assert refused.value.code == "repeated_id", name
    assert ctx.command_manager.undo_depth == 0
    after = _live_ids(ctx)
    assert sorted(after) == sorted(before)
    assert not [k for k, v in Counter(after).items() if v > 1], "no duplicated UUID"


def test_replace_species_takes_the_same_rule(ctx: OpContext) -> None:
    plant = _plant(ctx)
    text = str(plant.item_id)
    with pytest.raises(OperationRefused) as refused:
        editing.replace_species(ctx, item_ids=[text, text.upper()], species="Spinach")
    assert refused.value.code == "repeated_id"
    assert ctx.command_manager.undo_depth == 0


@pytest.mark.parametrize(
    ("ids", "code"),
    [
        ("not a list", "not_a_list"),
        ([1, 2], "not_a_list"),
        ([], "empty_list"),
        (["nope"], "invalid_id"),
        ([UNKNOWN], "unknown_object"),
    ],
)
def test_one_set_of_codes(ctx: OpContext, ids: Any, code: str) -> None:
    with pytest.raises(OperationRefused) as refused:
        resolve_ids(ctx, ids, tool="t")
    assert refused.value.code == code
    assert code in RESOLVE_IDS_CODES


@pytest.mark.parametrize(("name", "call"), CALLS, ids=[name for name, _ in CALLS])
def test_every_list_tool_refuses_an_empty_list_with_one_code(
    ctx: OpContext, name: str, call: Callable[[OpContext, list[str]], Any]
) -> None:
    with pytest.raises(OperationRefused) as refused:
        call(ctx, [])
    assert refused.value.code == "empty_list", name


def test_braces_and_no_dashes_are_the_same_uuid(ctx: OpContext) -> None:
    square = _square(ctx)
    text = str(square.item_id)
    with pytest.raises(OperationRefused) as refused:
        resolve_ids(ctx, [text, "{" + text + "}", text.replace("-", "")], tool="t")
    assert refused.value.code == "repeated_id"
    assert resolve_ids(ctx, [text.upper()], tool="t") == [square]


def test_the_split_and_boolean_texts_quote_the_real_vertex_limit() -> None:
    """The split refusal and both tool descriptions name ``MAX_POLYGON_VERTICES``, from the
    constant (a description once claimed 1000 while the limit was 16 384)."""
    import inspect

    from open_garden_planner.agent_api.tools import editing as editing_tools
    from open_garden_planner.agent_api.tools import geometry as geometry_tools
    from open_garden_planner.core.polygon_limits import MAX_POLYGON_VERTICES
    from open_garden_planner.ui.canvas.items.polygon_item import (
        MAX_POLYGON_VERTICES as reexported,
    )

    assert reexported == MAX_POLYGON_VERTICES
    assert "{MAX_POLYGON_VERTICES}" in inspect.getsource(cad_edits.split_objects)
    for module in (editing_tools, geometry_tools):
        source = inspect.getsource(module)
        assert "{max_vertices} vertices" in source
        assert "1000 vertices" not in source and "16384" not in source
