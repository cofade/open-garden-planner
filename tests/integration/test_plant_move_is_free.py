"""A plant's spacing ring never limits where it can be moved (canvas-edge clamp).

A plant could not be dragged next to a fence that stands at the plan's edge: the
canvas clamp used ``sceneBoundingRect()``, which includes the spacing ring, so a
plant whose ring crossed the plan edge was shoved back by the ring's radius (#1044,
PF-CAN-80). Every move surface now clamps by the geometric frame
(``scene_frame_rect``): the drag, the arrow-key nudge, Align, and the typed X/Y of the
Properties panel; the Agent API's twin is pinned in ``test_agent_api_writes``.
"""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtTest import QTest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.tools import ToolType
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem


@pytest.fixture()
def shown(qtbot):
    scene = CanvasScene(1500, 1200)
    view = CanvasView(scene)
    qtbot.addWidget(view)
    view.resize(900, 640)
    view.show()
    qtbot.waitExposed(view)
    view.set_snap_enabled(False)
    view.set_object_snap_enabled(False)
    view.set_zoom(1)
    view.set_active_tool(ToolType.SELECT)
    return view, scene


def _centre(item) -> QPointF:
    return item.mapToScene(item.rect().center())


def _drag(view, item, target: QPointF) -> None:
    view.centerOn(_centre(item))
    start = view.mapFromScene(_centre(item))
    end = view.mapFromScene(target)
    QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=start)
    for i in range(1, 6):
        QTest.mouseMove(view.viewport(), QPoint(start.x() + (end.x() - start.x()) * i // 5, start.y() + (end.y() - start.y()) * i // 5))
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=end)


# (spread, target x): with no species spread the plant's own sprite is the only overflow, so
# the target sits 5 cm nearer the edge, where that overflow alone decides on the old code.
@pytest.mark.parametrize(("spread", "target_x"), [(None, 1445.0), (800, 1425.0)])
def test_drag_plant_against_fence_at_plan_edge(shown, spread, target_x):
    view, scene = shown
    fence = RectangleItem(1480, 300, 20, 600, object_type=ObjectType.FENCE)
    scene.addItem(fence)
    plant = CircleItem(1200, 600, 50, object_type=ObjectType.TREE)
    if spread:
        plant.metadata["plant_species"] = {"max_spread_cm": spread}
    scene.addItem(plant)
    scene.set_spacing_circles_visible(True)
    plant.setSelected(True)
    target = QPointF(target_x, 600.0)  # the plant's body is at (or within 5 cm of) the fence
    _drag(view, plant, target)
    assert _centre(plant).x() == pytest.approx(target.x(), abs=1.5)
    assert _centre(plant).y() == pytest.approx(target.y(), abs=1.5)
    manager = scene.get_command_manager()
    manager.undo()
    assert _centre(plant).x() == pytest.approx(1200.0, abs=1.5)
    manager.redo()
    assert _centre(plant).x() == pytest.approx(target.x(), abs=1.5)


def test_plant_cannot_leave_the_plan_by_its_body(shown):
    view, scene = shown
    plant = CircleItem(1200, 600, 50, object_type=ObjectType.TREE)
    plant.metadata["plant_species"] = {"max_spread_cm": 800}
    scene.addItem(plant)
    plant.setSelected(True)
    _drag(view, plant, QPointF(1490.0, 600.0))
    assert _centre(plant).x() == pytest.approx(1450.0, abs=1.5)  # body flush to the edge


def _frame_right(item) -> float:
    from open_garden_planner.core.item_geometry import scene_frame_rect

    return scene_frame_rect(item).right()


def test_arrow_key_nudge_lands_the_ringed_plant_flush(shown):
    view, scene = shown
    plant = CircleItem(1445, 600, 50, object_type=ObjectType.TREE)  # body 5 cm from the edge
    plant.metadata["plant_species"] = {"max_spread_cm": 800}
    scene.addItem(plant)
    scene.set_spacing_circles_visible(True)
    plant.setSelected(True)
    assert _frame_right(plant) == pytest.approx(1495.0, abs=0.5)
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Right)
    assert _frame_right(plant) == pytest.approx(1500.0, abs=0.5)  # flush, not shoved back
    scene.get_command_manager().undo()
    assert _frame_right(plant) == pytest.approx(1495.0, abs=0.5)


def test_align_right_lands_the_ringed_plant_flush_with_the_fence(shown):
    from open_garden_planner.core.alignment import AlignMode

    view, scene = shown
    fence = RectangleItem(1480, 300, 20, 600, object_type=ObjectType.FENCE)  # right edge = plan edge
    plant = CircleItem(1200, 600, 50, object_type=ObjectType.TREE)
    plant.metadata["plant_species"] = {"max_spread_cm": 800}
    scene.addItem(fence)
    scene.addItem(plant)
    scene.set_spacing_circles_visible(True)
    fence.setSelected(True)
    plant.setSelected(True)
    view.align_selected(AlignMode.RIGHT)
    assert _frame_right(plant) == pytest.approx(1500.0, abs=0.5)


def test_typed_x_next_to_the_edge_is_not_held_back_by_the_ring(shown, qtbot):
    from PyQt6.QtWidgets import QDoubleSpinBox

    from open_garden_planner.core.item_geometry import scene_frame_rect
    from open_garden_planner.ui.panels.properties_panel import PropertiesPanel

    view, scene = shown
    plant = CircleItem(1200, 600, 50, object_type=ObjectType.TREE)
    plant.metadata["plant_species"] = {"max_spread_cm": 800}
    scene.addItem(plant)
    scene.set_spacing_circles_visible(True)
    manager = scene.get_command_manager()
    panel = PropertiesPanel(manager)
    qtbot.addWidget(panel)
    panel.set_selected_items([plant])

    # Locate the real Position X spin box in the form (#1119).
    x_spin = next(
        s for s in panel.findChildren(QDoubleSpinBox) if s.prefix() == "X: "
    )
    frame = scene_frame_rect(plant)
    # Datum check: Position X matches the geometric frame left (1150), not the
    # spacing-ring boundingRect left (800).
    assert x_spin.value() == pytest.approx(frame.left(), abs=0.5)
    assert panel._position_xy(plant) == pytest.approx(
        (frame.left(), frame.top()), abs=0.5
    )

    # Type an X past the right edge (1480 > max 1400) while focused: must clamp
    # flush to 1500 AND write 1400 back to the focused field (#1119 review).
    panel.show()
    qtbot.waitExposed(panel)
    x_spin.setFocus()
    x_spin.setValue(1480.0)
    assert _frame_right(plant) == pytest.approx(1500.0, abs=0.5)
    assert scene_frame_rect(plant).left() == pytest.approx(1400.0, abs=0.5)
    assert x_spin.value() == pytest.approx(1400.0, abs=0.5)

    # A second attempt past the same edge (delta == 0) must still restore 1400.
    x_spin.setValue(1490.0)
    assert scene_frame_rect(plant).left() == pytest.approx(1400.0, abs=0.5)
    assert x_spin.value() == pytest.approx(1400.0, abs=0.5)

    # Type an X past the left edge (-50 < 0): must clamp flush to 0 even though
    # the 800 cm spacing ring extends to -350, and restore 0 in the field.
    x_spin.setValue(-50.0)
    assert scene_frame_rect(plant).left() == pytest.approx(0.0, abs=0.5)
    assert x_spin.value() == pytest.approx(0.0, abs=0.5)
