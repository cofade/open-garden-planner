"""The 2D picture of a greenhouse (#768) — glass plus aluminium glazing bars.

A glasshouse is a first-class building now: its plan is the item's own polygon
(a rectangle or a free outline), its glass is the ``GLASS`` fill pattern, and
this module draws the frame over it — the bars the 3D builder puts at every
glazing bay (``core.greenhouse.bay_count``), two rails parallel to the ridge at
half the roof's reach on each side, and the anodised-aluminium ridge cap itself.

The ridge is the plan's ridge: the linked ``ROOF_RIDGE`` when the item has one,
else ``core.roof_ridge``'s canonical long-axis line. The caller supplies it in
the item's local frame (the canvas and every export paint through the same
one), so a rotated glasshouse's bars turn with it.
"""

from __future__ import annotations

import math
from typing import Final

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PyQt6.QtWidgets import QGraphicsItem

from open_garden_planner.core.greenhouse import (
    RIDGE_ALUMINIUM_HEX,
    RIDGE_ALUMINIUM_SHADOW_HEX,
    bay_count,
)
from open_garden_planner.core.roof_ridge import compute_roof_ridge_endpoints
from open_garden_planner.core.roof_style import FLAT, HIP, SHED, roof_style
from open_garden_planner.core.scene3d.builders.primitives import ccw_ring
from open_garden_planner.core.scene3d.builders.roofs import MAX_HIP_CORNERS, hip_plan, is_convex
from open_garden_planner.core.scene3d.polygon import is_buildable_region
from open_garden_planner.ui.canvas.roof_ridge_link import ridge_points_local

#: Anodised aluminium (#768): the bar's body and its shadowed edge.
ALUMINIUM: Final = QColor(RIDGE_ALUMINIUM_HEX)
ALUMINIUM_DARK: Final = QColor(RIDGE_ALUMINIUM_SHADOW_HEX)
#: A bar's width as a share of the outline's shorter side, held to a readable band.
BAR_SHARE: Final = 0.018
BAR_MIN_CM: Final = 0.7
BAR_MAX_CM: Final = 3.2


def _ridge_of(polygon: QPolygonF) -> tuple[QPointF, QPointF] | None:
    """The plan's ridge in the polygon's own frame (the canonical long axis)."""
    if polygon.count() < 3:
        return None
    first, second = compute_roof_ridge_endpoints(polygon, QPointF(0.0, 0.0))
    return QPointF(first), QPointF(second)


def paint_greenhouse(
    painter: QPainter,
    polygon: QPolygonF,
    pen: QPen,
    ridge: tuple[QPointF, QPointF] | None = None,
) -> None:
    """Draw a greenhouse's glazing bars and ridge cap over its already-filled plan.

    The caller fills and strokes the outline (``RectangleItem.paint`` /
    ``PolygonItem.paint`` call this after their normal paint) and supplies the
    linked ridge in the item's LOCAL frame when the plan has one; without it the
    canonical long-axis ridge is used. Nothing is drawn for a degenerate outline.
    """
    if polygon.count() < 3:
        return
    ends = ridge if ridge is not None else _ridge_of(polygon)
    if ends is None:
        return
    p1, p2 = ends
    dx, dy = p2.x() - p1.x(), p2.y() - p1.y()
    length = math.hypot(dx, dy)
    if not math.isfinite(length) or length < 1e-6:
        return
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    mid = QPointF((p1.x() + p2.x()) / 2.0, (p1.y() + p2.y()) / 2.0)

    path = QPainterPath()
    path.addPolygon(polygon)
    path.closeSubpath()
    bounds = path.boundingRect()
    short = min(bounds.width(), bounds.height())
    bar = min(BAR_MAX_CM, max(BAR_MIN_CM, BAR_SHARE * short))
    reach = math.hypot(bounds.width(), bounds.height()) + 10.0

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setClipPath(path, Qt.ClipOperation.IntersectClip)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    def line(centre: QPointF, along_x: float, along_y: float, width: float) -> None:
        painter.setPen(QPen(ALUMINIUM_DARK, width * 1.8))
        painter.drawLine(QPointF(centre.x() - along_x * reach, centre.y() - along_y * reach),
                         QPointF(centre.x() + along_x * reach, centre.y() + along_y * reach))
        painter.setPen(QPen(ALUMINIUM, width))
        painter.drawLine(QPointF(centre.x() - along_x * reach, centre.y() - along_y * reach),
                         QPointF(centre.x() + along_x * reach, centre.y() + along_y * reach))

    # Glazing bars at every bay line, including the two gable ends.
    bays = bay_count(length)
    for index in range(bays + 1):
        t = -length / 2.0 + length * index / bays
        centre = QPointF(mid.x() + ux * t, mid.y() + uy * t)
        line(centre, nx, ny, bar)

    # Two rails parallel to the ridge, half way to each side's farthest edge:
    # the 1/4 and 3/4 lines across the roof.
    signed = [
        (polygon.at(index).x() - mid.x()) * nx + (polygon.at(index).y() - mid.y()) * ny
        for index in range(polygon.count())
    ]
    near, far = min(signed), max(signed)
    for offset in (far / 2.0, near / 2.0):
        centre = QPointF(mid.x() + nx * offset, mid.y() + ny * offset)
        line(centre, ux, uy, bar)

    # The ridge cap: a wider dark edge under a bright anodised body.
    painter.setPen(QPen(ALUMINIUM_DARK, bar * 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawLine(p1, p2)
    painter.setPen(QPen(ALUMINIUM, bar * 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawLine(p1, p2)

    painter.restore()

    # The outline last, above the bars (the caller's own silver pen).
    painter.save()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(pen)
    painter.drawPolygon(polygon)
    painter.restore()


def _polygon_path(polygon: QPolygonF) -> QPainterPath:
    path = QPainterPath()
    path.addPolygon(polygon)
    path.closeSubpath()
    return path


def _bar_width(polygon: QPolygonF) -> float:
    bounds = _polygon_path(polygon).boundingRect()
    return min(BAR_MAX_CM, max(BAR_MIN_CM, BAR_SHARE * min(bounds.width(), bounds.height())))


def _hip_faces(polygon: QPolygonF) -> list[QPolygonF] | None:
    """The 3D builder's hip partition as local polygons, or None for a fallback."""
    if polygon.count() < 3 or polygon.count() > MAX_HIP_CORNERS:
        return None
    points = tuple((point.x(), point.y()) for point in (polygon.at(i) for i in range(polygon.count())))
    if not is_buildable_region(points) or not is_convex(points):
        return None
    plan = hip_plan(ccw_ring(points))
    if not plan.faces:
        return None
    return [QPolygonF([QPointF(x, y) for x, y in face]) for _index, face in plan.faces]


def _paint_outline(painter: QPainter, polygon: QPolygonF, pen: QPen) -> None:
    painter.save()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(pen)
    painter.drawPolygon(polygon)
    painter.restore()


def _paint_hip_seams(painter: QPainter, polygon: QPolygonF, faces: list[QPolygonF], pen: QPen) -> None:
    bar = _bar_width(polygon)
    seams = QPainterPath()
    for face in faces:
        seams.addPolygon(face)
        seams.closeSubpath()
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setClipPath(_polygon_path(polygon), Qt.ClipOperation.IntersectClip)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(ALUMINIUM_DARK, bar * 1.8))
    painter.drawPath(seams)
    painter.setPen(QPen(ALUMINIUM, bar * 0.8))
    painter.drawPath(seams)
    painter.restore()
    _paint_outline(painter, polygon, pen)


def _paint_shed_shade(painter: QPainter, polygon: QPolygonF, pen: QPen) -> None:
    box = polygon.boundingRect()
    high = QPointF(box.center().x(), box.bottom())
    low = QPointF(high.x(), box.top())
    shade = QLinearGradient(high, low)
    tone = pen.color().darker(150)
    tone.setAlpha(0)
    shade.setColorAt(0.0, tone)
    tone.setAlpha(42)
    shade.setColorAt(1.0, tone)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.fillPath(_polygon_path(polygon), QBrush(shade))
    painter.restore()
    _paint_outline(painter, polygon, pen)


def paint_greenhouse_roof(
    painter: QPainter,
    item: QGraphicsItem,
    polygon: QPolygonF,
    ridge: QGraphicsItem | None = None,
) -> None:
    """Draw a greenhouse's roof picture for its chosen style (#1316).

    Automatic and GABLE keep the existing glazing bars and ridge cap; FLAT leaves
    the already-filled glass plan as it is; HIP draws the shared hip seams; SHED
    draws the mono-pitch shade. Both item classes go through this one helper.
    """
    if polygon.count() < 3:
        return
    style = roof_style(getattr(item, "metadata", None))
    pen_fn = getattr(item, "pen", None)
    if not callable(pen_fn):
        return
    pen = pen_fn()
    if style == FLAT:
        return
    if style == SHED:
        _paint_shed_shade(painter, polygon, pen)
        return
    if style == HIP:
        faces = _hip_faces(polygon)
        if faces is not None:
            _paint_hip_seams(painter, polygon, faces, pen)
            return
        # A non-convex or over-budget hip falls back to the gable, as in 3D.
    paint_greenhouse(painter, polygon, pen, ridge_points_local(item, ridge))


__all__ = ["ALUMINIUM", "ALUMINIUM_DARK", "paint_greenhouse", "paint_greenhouse_roof"]
