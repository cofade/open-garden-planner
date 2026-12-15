"""Regression tests for open-polyline hit-testing (#1266).

An open PATH polyline that loops around a polygon must only hit-test its
visible stroke. ``QGraphicsPathItem.shape()`` fills an open subpath (closing
its end back to the start), which made a polygon inside the loop unreachable.
"""

from __future__ import annotations

from typing import Any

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
    scene.addItem(path)
    scene.addItem(polygon)
    view.resize(500, 500)
    view.show()
    view.centerOn(QPointF(150.0, 150.0))
    point = view.mapFromScene(QPointF(150.0, 150.0))
    hit = view.itemAt(point)
    assert hit is polygon or (hit is not None and hit.parentItem() is polygon)
