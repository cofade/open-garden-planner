"""Unit tests for #1029 SVG export clipped-stroke editability and badge typeface sizing."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtGui import QFont, QFontMetricsF, QPainterPath

from open_garden_planner.services.svg_export import _clip_polyline_to_rect
from open_garden_planner.ui.canvas.items.garden_item import SuccessionBadgeItem
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem


def test_clip_polyline_to_rect_clips_straight_segments_and_rejects_curves() -> None:
    rect = QRectF(0.0, 0.0, 100.0, 50.0)
    line_path = QPainterPath()
    line_path.moveTo(-50.0, 25.0)
    line_path.lineTo(150.0, 25.0)
    clipped = _clip_polyline_to_rect(line_path, rect)
    assert clipped is not None
    assert not clipped.isEmpty()
    bounds = clipped.boundingRect()
    assert bounds.left() == 0.0
    assert bounds.right() == 100.0
    assert bounds.top() == 25.0

    # Segment completely outside clips to empty path
    outside = QPainterPath()
    outside.moveTo(-50.0, 80.0)
    outside.lineTo(150.0, 80.0)
    empty = _clip_polyline_to_rect(outside, rect)
    assert empty is not None
    assert empty.isEmpty()

    # Path with a cubic curve returns None so caller uses filled-outline fallback
    curved = QPainterPath()
    curved.moveTo(0.0, 0.0)
    curved.cubicTo(QPointF(20.0, 50.0), QPointF(80.0, 50.0), QPointF(100.0, 0.0))
    assert _clip_polyline_to_rect(curved, rect) is None


def test_succession_badge_box_fits_generic_sans_serif_fallback(qtbot: Any) -> None:
    bed = RectangleItem(0, 0, 300, 200)
    badge = SuccessionBadgeItem(bed)
    badge.set_lines([("Tomatoes & Basil", True), ("Winter Spinach", False)])
    regular, bold = badge._paint_fonts()
    fallback_bold = QFont("sans-serif")
    fallback_bold.setPixelSize(regular.pixelSize())
    fallback_bold.setBold(True)
    fb_width = QFontMetricsF(fallback_bold).horizontalAdvance("▶ Tomatoes & Basil")
    padding = badge._PADDING * badge._line_h
    assert badge._cached_w >= fb_width + padding * 2 - 1e-6
