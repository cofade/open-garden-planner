"""``create_plant_grid`` (#826 group A): the Plant Grid tool's commit as an operation.

The registry spec, the grid as exactly ONE undo step (grouped or not) that one undo
reverses, the frame (the tool's own transform, counter-clockwise in the Y-up scene),
bed links through the scene's one decision, and every refusal with the plan untouched.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QTransform

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.core.plant_grid import cell_centers
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import GroupItem, RectangleItem
from open_garden_planner.ui.operations import garden as ops
from open_garden_planner.ui.operations.context import OpContext

GRID: dict[str, Any] = {
    "species": "Tomato", "x": 500.0, "y": 400.0, "rows": 2, "columns": 3,
    "width_cm": 300.0, "height_cm": 200.0,
}


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=2000, height_cm=1500)
    view = CanvasView(scene)
    qtbot.addWidget(view)
    return view.operation_context


def _centre(item: Any) -> QPointF:
    return item.mapToScene(item.rect().center())


def _plants(ctx: OpContext) -> list[tuple[float, float, Any, Any]]:
    """Every plant's centre, bed link and Qt parent kind, sorted."""
    from open_garden_planner.core.object_types import is_plant_type

    return sorted(
        (
            round(_centre(item).x(), 6), round(_centre(item).y(), 6),
            str(getattr(item, "parent_bed_id", None)), type(item.parentItem()).__name__,
        )
        for item in ctx.scene.items()
        if is_plant_type(getattr(item, "object_type", None))
    )


def _refuses(ctx: OpContext, code: str, **params: Any) -> None:
    depth, before = ctx.command_manager.undo_depth, _plants(ctx)
    with pytest.raises(OperationRefused) as caught:
        ops.create_plant_grid(ctx, **params)
    assert caught.value.code == code, caught.value.message
    assert ctx.command_manager.undo_depth == depth
    assert _plants(ctx) == before


def _one_step(ctx: OpContext, **params: Any) -> dict[str, Any]:
    manager = ctx.command_manager
    depth, before = manager.undo_depth, _plants(ctx)
    result = ops.create_plant_grid(ctx, **params)
    after = _plants(ctx)
    assert manager.undo_depth == depth + 1
    assert result["undo_description"] == manager.undo_description
    manager.undo()
    assert _plants(ctx) == before
    manager.redo()
    assert _plants(ctx) == after
    return result


def test_the_registered_spec() -> None:
    spec = OPERATIONS["create_plant_grid"]
    assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
        "garden", "plan_write", "write_token", "one_step")
    assert spec.timeout_s == 30.0, "up to 400 plants on the main thread"


def test_a_grid_is_one_step_in_row_order_from_the_south_west(ctx: OpContext) -> None:
    result = _one_step(ctx, **GRID)
    assert len(result["item_ids"]) == 6 and result["group_id"] is None
    assert result["species_name"] == "Tomato"
    centres = [_centre(ctx.scene.find_item_by_id(UUID(i))) for i in result["item_ids"]]
    assert [(p.x(), p.y()) for p in centres] == [
        (400.0, 350.0), (500.0, 350.0), (600.0, 350.0),
        (400.0, 450.0), (500.0, 450.0), (600.0, 450.0),
    ]


@pytest.mark.parametrize("angle", [27.0, 90.0, -142.0, 725.0])
def test_the_turn_is_the_tools_own_frame(ctx: OpContext, angle: float) -> None:
    """Pinned against ``PlantGridTool._transform`` (translate, then rotate): a positive
    angle turns east toward north in the Y-up scene."""
    result = ops.create_plant_grid(ctx, **GRID, rotation_deg=angle)
    tool = QTransform().translate(500.0, 400.0).rotate(angle)
    expected = [tool.map(QPointF(x, y)) for x, y in cell_centers(2, 3, 300.0, 200.0)]
    got = [_centre(ctx.scene.find_item_by_id(UUID(i))) for i in result["item_ids"]]
    assert [(round(p.x(), 9), round(p.y(), 9)) for p in got] == [
        (round(p.x(), 9), round(p.y(), 9)) for p in expected]
    if angle == 90.0:
        first, second = got[0], got[1]
        assert abs(second.x() - first.x()) < 1e-9 and second.y() > first.y(), "east -> north"


def test_a_grouped_grid_is_still_one_step(ctx: OpContext) -> None:
    result = _one_step(ctx, **GRID, group=True)
    group = ctx.scene.find_item_by_id(UUID(result["group_id"]))
    assert isinstance(group, GroupItem)
    assert {str(child.item_id) for child in group.childItems()} == set(result["item_ids"])


def test_plants_in_a_bed_are_linked_to_it(ctx: OpContext) -> None:
    bed = RectangleItem(300, 300, 250, 200, object_type=ObjectType.RAISED_BED)
    ctx.scene.addItem(bed)
    result = _one_step(ctx, **GRID)
    links = result["parent_bed_ids"]
    assert links.count(str(bed.item_id)) == 4, "the four centres inside the bed"
    assert links.count(None) == 2


def test_a_species_record_from_the_search_dialog_is_used_as_it_is(ctx: OpContext) -> None:
    record = {"common_name": "Online Bean", "scientific_name": "Phaseolus online",
              "max_height_cm": 50}
    grid = {key: value for key, value in GRID.items() if key != "species"}
    result = ops.create_plant_grid(ctx, **grid, species_record=record, diameter_cm=40.0)
    plant = ctx.scene.find_item_by_id(UUID(result["item_ids"][0]))
    assert plant.metadata["plant_species"]["scientific_name"] == "Phaseolus online"
    assert plant.rect().width() == pytest.approx(40.0)


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"species": "Not A Plant"}, "unknown_species"),
        ({"species": None, "species_record": {"max_height_cm": 5}}, "invalid_species"),
        ({"species_record": {"common_name": "Bean"}}, "invalid_species"),   # both given
        ({"species": None}, "invalid_species"),                              # neither
        ({"rows": 0}, "invalid_count"),
        ({"columns": 21}, "invalid_count"),
        ({"rows": 2.0}, "invalid_count"),
        ({"width_cm": 1.0}, "invalid_size"),
        ({"height_cm": float("nan")}, "invalid_size"),
        ({"rotation_deg": float("inf")}, "invalid_value"),
        ({"diameter_cm": 6000.0}, "invalid_diameter"),
        ({"x": 1950.0}, "outside_plan"),
        ({"group": "yes"}, "invalid_value"),
        ({"rows": 1, "columns": 1, "group": True}, "group_needs_two"),
    ],
)
def test_refusals(ctx: OpContext, changes: dict[str, Any], code: str) -> None:
    _refuses(ctx, code, **{**GRID, **changes})


def test_a_locked_layer_is_refused_before_any_question(ctx: OpContext) -> None:
    ctx.scene.active_layer.locked = True
    _refuses(ctx, "locked_layer", **GRID)
    with pytest.raises(OperationRefused) as caught:
        ops.prepare_plant_grid(ctx, **GRID)   # what the tool runs before it asks
    assert caught.value.code == "locked_layer"


def test_prepare_changes_nothing(ctx: OpContext) -> None:
    plan = ops.prepare_plant_grid(ctx, **GRID)
    assert len(plan["positions"]) == 6 and ctx.command_manager.undo_depth == 0
    assert _plants(ctx) == []
