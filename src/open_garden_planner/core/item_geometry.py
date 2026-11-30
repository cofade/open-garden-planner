"""Object frames shared by editing, snapping and alignment.

Paint bounds include diagnostic decorations. They must not decide where an
object aligns, snaps or receives its editing decorations.
"""

from typing import Any

from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QPainterPath
from PyQt6.QtWidgets import QGraphicsEllipseItem, QGraphicsItem, QGraphicsItemGroup


def selection_frame_rect(item: QGraphicsItem) -> QRectF:
    """Return the object's own outline bounds in its local coordinates."""
    if isinstance(item, QGraphicsItemGroup):
        result = QRectF()
        children = item.childItems()
        # Garden groups can also own a name label; only document members count.
        members = [child for child in children if hasattr(child, "item_id")]
        for child in members or children:
            result = result.united(child.mapRectToParent(selection_frame_rect(child)))
        return result
    rect_fn = getattr(item, "rect", None)
    if callable(rect_fn):
        return QRectF(rect_fn())
    polygon_fn = getattr(item, "polygon", None)
    if callable(polygon_fn):
        return QRectF(polygon_fn().boundingRect())
    return item.boundingRect()


def scene_frame_rect(item: QGraphicsItem) -> QRectF:
    """Return the axis-aligned object frame in scene coordinates."""
    return item.mapRectToScene(selection_frame_rect(item))


def scene_frame_tuple(item: QGraphicsItem) -> tuple[float, float, float, float]:
    """``(left, top, right, bottom)`` of the object frame in scene coordinates.

    The form ``core/canvas_bounds`` takes: every clamp (drag, nudge, align, typed X/Y and
    the Agent API) builds its rectangles through this one helper.
    """
    rect = scene_frame_rect(item)
    return (rect.left(), rect.top(), rect.right(), rect.bottom())


def scene_vertices(item: QGraphicsItem) -> list[tuple[float, float]] | None:
    """The scene-frame vertices of a polygon or polyline item, from Qt's own ``mapToScene``.

    Qt turns an item about ``boundingRect().center()`` (which includes the pen), so the
    vertices' scene position after a rotation cannot be derived from the stored points
    without repeating Qt's pivot; asking Qt is exact. ``None`` for any other item.
    """
    from PyQt6.QtCore import QPointF

    polygon = getattr(item, "polygon", None)
    if callable(polygon):
        local = polygon()
        points = [local.at(i) for i in range(local.count())]
    else:
        raw = getattr(item, "points", None)
        if not isinstance(raw, (list, tuple)):
            return None
        points = [QPointF(p) for p in raw]
    mapped = [item.mapToScene(p) for p in points]
    return [(p.x(), p.y()) for p in mapped]


def attach_scene_vertices(snapshot: dict[str, Any], scene: object) -> None:
    """Give each top-level polygon and polyline of ``snapshot`` its ``scene_points``.

    ``scene`` is the live scene the snapshot was taken from (it must offer ``find_item_by_id``);
    the vertices come from :func:`scene_vertices`. Group members keep their stored points: their
    frame is the group's. The site-measurement tools measure ``scene_points`` as given.
    """
    from uuid import UUID

    for obj in snapshot.get("objects") or []:
        if obj.get("type") not in ("polygon", "polyline"):
            continue
        try:
            item = scene.find_item_by_id(UUID(str(obj.get("item_id"))))  # type: ignore[attr-defined]
        except (ValueError, TypeError):
            continue
        if item is None or item.parentItem() is not None:
            continue
        vertices = scene_vertices(item)
        if vertices is not None and len(vertices) == len(obj.get("points") or []):
            obj["scene_points"] = [{"x": x, "y": y} for x, y in vertices]


def object_outline(item: QGraphicsItem) -> QPainterPath:
    """The filled geometric outline, without a pen or diagnostic decorations."""
    path = QPainterPath()
    polygon = getattr(item, "polygon", None)
    if callable(polygon):
        path.addPolygon(polygon())
        path.closeSubpath()
    elif isinstance(item, QGraphicsEllipseItem):
        path.addEllipse(item.rect())
    else:
        path.addRect(selection_frame_rect(item))
    return path
