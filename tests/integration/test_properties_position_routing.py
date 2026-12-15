"""#1255: the Properties panel's Position fields run ``set_object_position``.

The panel and the tool share one implementation: the field edits the geometric
frame's top-left (``frame="geometric_top_left"``), and a move is ONE undo step
that carries a bed's plants, relinks a plant and solves constraints exactly as a
drag or the nudge does.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import QDoubleSpinBox

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.objects import set_object_position
from open_garden_planner.ui.panels.properties_panel import PropertiesPanel


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view))


def _drive_panel(
    panel: PropertiesPanel, item: Any, x: float, y: float
) -> tuple[QDoubleSpinBox, QDoubleSpinBox]:
    x_spin, y_spin = QDoubleSpinBox(), QDoubleSpinBox()
    for spin in (x_spin, y_spin):
        spin.setRange(-1e6, 1e6)
        spin.setDecimals(3)
    x_spin.setValue(x)
    y_spin.setValue(y)
    panel._on_position_changed(item, x_spin, y_spin)
    return x_spin, y_spin


def test_operation_top_left_frame_moves_and_undoes_in_one_step(ctx: OpContext) -> None:
    from open_garden_planner.core.item_geometry import scene_frame_rect

    item = RectangleItem(100.0, 200.0, 80.0, 40.0, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(item)
    old = scene_frame_rect(item).topLeft()
    depth = ctx.command_manager.undo_depth
    result = set_object_position(
        ctx, item_id=str(item.item_id), x=old.x() + 50.0, y=old.y() - 25.0,
        frame="geometric_top_left",
    )
    new = scene_frame_rect(item).topLeft()
    assert new.x() == pytest.approx(old.x() + 50.0)
    assert new.y() == pytest.approx(old.y() - 25.0)
    assert result["action"] == "set_position"
    assert ctx.command_manager.undo_depth == depth + 1
    ctx.command_manager.undo()
    assert scene_frame_rect(item).topLeft() == old
    ctx.command_manager.redo()
    assert scene_frame_rect(item).topLeft() == new


def test_operation_refuses_an_unknown_frame_and_writes_nothing(ctx: OpContext) -> None:
    from open_garden_planner.core.operations import OperationRefused

    item = RectangleItem(100.0, 200.0, 80.0, 40.0, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(item)
    depth = ctx.command_manager.undo_depth
    with pytest.raises(OperationRefused) as refused:
        set_object_position(
            ctx, item_id=str(item.item_id), x=200.0, y=300.0, frame="somewhere_else"
        )
    assert refused.value.code == "bad_frame"
    assert ctx.command_manager.undo_depth == depth


def test_operation_top_left_unchanged_is_refused_without_a_step(ctx: OpContext) -> None:
    from open_garden_planner.core.item_geometry import scene_frame_rect
    from open_garden_planner.core.operations import OperationRefused

    item = RectangleItem(100.0, 200.0, 80.0, 40.0, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(item)
    old = scene_frame_rect(item).topLeft()
    depth = ctx.command_manager.undo_depth
    with pytest.raises(OperationRefused) as refused:
        set_object_position(
            ctx, item_id=str(item.item_id), x=old.x(), y=old.y(),
            frame="geometric_top_left",
        )
    assert refused.value.code == "unchanged"
    assert ctx.command_manager.undo_depth == depth


def test_panel_position_carries_a_beds_plants_in_one_step(ctx: OpContext, qtbot: Any) -> None:
    bed = RectangleItem(
        100.0, 100.0, 400.0, 300.0, object_type=ObjectType.GARDEN_BED,
        layer_id=ctx.scene.active_layer.id,
    )
    ctx.scene.addItem(bed)
    plant = CircleItem(200.0, 200.0, 20.0, ObjectType.TREE, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(plant)
    from open_garden_planner.ui.operations.garden import set_parent_bed

    set_parent_bed(ctx, item_id=str(plant.item_id), bed_id=str(bed.item_id))
    assert plant.parent_bed_id == bed.item_id
    panel = PropertiesPanel(command_manager=ctx.command_manager)
    qtbot.addWidget(panel)
    x, y = panel._position_xy(bed)
    plant_before = QPointF(plant.pos())
    depth = ctx.command_manager.undo_depth
    _drive_panel(panel, bed, x + 50.0, y)
    assert panel._position_xy(bed)[0] == pytest.approx(x + 50.0)
    assert plant.pos().x() == pytest.approx(plant_before.x() + 50.0)
    assert plant.pos().y() == pytest.approx(plant_before.y())
    assert ctx.command_manager.undo_depth == depth + 1
    ctx.command_manager.undo()
    assert panel._position_xy(bed) == pytest.approx((x, y))
    assert plant.pos() == plant_before


def test_panel_field_and_operation_give_the_same_outcome(ctx: OpContext, qtbot: Any) -> None:
    from open_garden_planner.core.item_geometry import scene_frame_rect

    item = RectangleItem(100.0, 200.0, 80.0, 40.0, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(item)
    panel = PropertiesPanel(command_manager=ctx.command_manager)
    qtbot.addWidget(panel)
    x, y = panel._position_xy(item)
    _drive_panel(panel, item, x + 40.0, y + 30.0)
    panel_top_left = scene_frame_rect(item).topLeft()

    ctx.command_manager.undo()
    depth = ctx.command_manager.undo_depth
    set_object_position(
        ctx, item_id=str(item.item_id), x=x + 40.0, y=y + 30.0,
        frame="geometric_top_left",
    )
    assert ctx.command_manager.undo_depth == depth + 1
    assert scene_frame_rect(item).topLeft() == panel_top_left


def test_panel_fixed_refusal_keeps_text_and_pushes_nothing(ctx: OpContext, qtbot: Any) -> None:
    from open_garden_planner.ui.operations.constraints import lock_object_position

    item = RectangleItem(100.0, 200.0, 80.0, 40.0, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(item)
    lock_object_position(ctx, item_id=str(item.item_id))
    panel = PropertiesPanel(command_manager=ctx.command_manager)
    qtbot.addWidget(panel)
    said: list[str] = []
    ctx.view.status_message.connect(said.append)
    x, y = panel._position_xy(item)
    depth = ctx.command_manager.undo_depth
    x_spin, y_spin = _drive_panel(panel, item, x + 50.0, y)
    assert ctx.command_manager.undo_depth == depth
    assert panel._position_xy(item) == pytest.approx((x, y))
    assert x_spin.value() == pytest.approx(x)
    assert said == ["Locked in place: unlock to move (Fix in place constraint)."]
