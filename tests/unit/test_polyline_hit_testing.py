"""Regression tests for open-polyline hit-testing (#1266).

An open PATH polyline that loops around a polygon must only hit-test its
visible stroke. ``QGraphicsPathItem.shape()`` fills an open subpath (closing
its end back to the start), which made a polygon inside the loop unreachable.
"""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem
from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem


def _loop_points() -> list[QPointF]:
    return [
        QPointF(0.0, 0.0),
        QPointF(300.0, 0.0),
        QPointF(300.0, 300.0),
        QPointF(0.0, 300.0),
        QPointF(0.0, 80.0),
    ]


def test_open_polyline_does_not_hit_test_the_area_it_encloses(qtbot: Any) -> None:
    assert qtbot is not None
    item = PolylineItem(_loop_points(), ObjectType.PATH)
    inside = item.mapFromScene(QPointF(150.0, 150.0))
    on_stroke = item.mapFromScene(QPointF(150.0, 0.0))
    shape = item.shape()
    assert not shape.contains(inside), "the enclosed interior must not hit-test as the path"
    assert shape.contains(on_stroke), "the visible stroke must still hit-test"
    assert not shape.isEmpty()


def test_closed_polyline_interior_is_also_not_part_of_the_stroke(qtbot: Any) -> None:
    points = [
        QPointF(0.0, 0.0),
        QPointF(300.0, 0.0),
        QPointF(300.0, 300.0),
        QPointF(0.0, 300.0),
        QPointF(0.0, 0.0),
    ]
    assert qtbot is not None
    item = PolylineItem(points, ObjectType.FENCE)
    assert not item.shape().contains(item.mapFromScene(QPointF(150.0, 150.0)))
    assert item.shape().contains(item.mapFromScene(QPointF(150.0, 0.0)))


def test_painted_path_style_and_string_light_reach_hit_tests(qtbot: Any) -> None:
    """The hit area includes the line's visible style reach, not only its pen width."""
    from open_garden_planner.core.object_types import PathFenceStyle
    from open_garden_planner.ui.canvas.items.path_style_paint import (
        STYLES_PAINTED,
        style_paint_reach,
    )
    from open_garden_planner.ui.canvas.items.string_lights_paint import reach as lights_reach

    assert qtbot is not None
    points = [QPointF(0.0, 0.0), QPointF(300.0, 0.0)]
    plain = PolylineItem(points, ObjectType.PATH)
    pen = plain.pen()
    pen.setWidthF(4.0)
    plain.setPen(pen)
    assert plain.shape().boundingRect().height() == pytest.approx(4.0)
    assert not plain.shape().contains(QPointF(150.0, 8.0))

    style = PathFenceStyle.METAL_FENCE
    assert style in STYLES_PAINTED
    styled = PolylineItem(points, ObjectType.PATH, path_fence_style=style)
    reach = style_paint_reach(styled.pen().widthF())
    assert reach > styled.pen().widthF() / 2.0
    assert styled.shape().boundingRect().height() >= 2.0 * reach - 1e-6
    assert styled.shape().contains(QPointF(150.0, 8.0)), "the style reach must hit-test"
    assert not styled.shape().contains(QPointF(150.0, reach + 5.0))

    lights = PolylineItem(points, ObjectType.STRING_LIGHTS)
    lights_reach_cm = lights_reach(lights.pen().widthF())
    assert lights_reach_cm > 0.0
    assert lights.shape().boundingRect().height() >= 2.0 * lights_reach_cm - 1e-6
    assert lights.shape().contains(QPointF(150.0, lights_reach_cm - 1.0))
    assert not lights.shape().contains(QPointF(150.0, lights_reach_cm + 5.0))


@pytest.mark.parametrize("pen_width", [0.0, 0.5, 1.0])
def test_shape_stays_inside_bounding_rect_for_sub_centimetre_pens(
    pen_width: float,
) -> None:
    """The hit shape and the bounding rect use the same effective stroke width."""
    points = [QPointF(0.0, 0.0), QPointF(300.0, 0.0)]
    for object_type in (ObjectType.PATH, ObjectType.STRING_LIGHTS):
        item = PolylineItem(points, object_type)
        pen = item.pen()
        pen.setWidthF(pen_width)
        item.setPen(pen)
        bounds = item.boundingRect()
        shape_bounds = item.shape().boundingRect()
        assert shape_bounds.left() >= bounds.left() - 1e-6, object_type
        assert shape_bounds.right() <= bounds.right() + 1e-6, object_type
        assert shape_bounds.top() >= bounds.top() - 1e-6, object_type
        assert shape_bounds.bottom() <= bounds.bottom() + 1e-6, object_type


def test_polygon_inside_the_loop_is_the_item_at_the_centre(qtbot: Any) -> None:
    """The owner's manual case: double-clicking the polygon must not select the path."""
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.canvas_view import CanvasView

    scene = CanvasScene()
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    path = PolylineItem(_loop_points(), ObjectType.PATH)
    polygon = PolygonItem(
        [QPointF(80.0, 80.0), QPointF(220.0, 80.0), QPointF(220.0, 220.0), QPointF(80.0, 220.0)],
        ObjectType.GENERIC_POLYGON,
    )
    # Add the polygon FIRST, then the path: the later-added path sits above it in
    # z-order, so the view's hit must pass through the path's shape to reach the polygon.
    scene.addItem(polygon)
    scene.addItem(path)
    view.resize(500, 500)
    view.show()
    view.centerOn(QPointF(150.0, 150.0))
    point = view.mapFromScene(QPointF(150.0, 150.0))
    hit = view.itemAt(point)
    assert hit is polygon or (hit is not None and hit.parentItem() is polygon)
