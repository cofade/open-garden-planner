"""A small garden vignette for the empty conversation, drawn in theme colours."""

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPaintEvent, QPen
from PyQt6.QtWidgets import QWidget

from open_garden_planner.ui.icons import paint_icon
from open_garden_planner.ui.theme import current_colors


class Garden(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(100)

    def paintEvent(self, _event: QPaintEvent | None) -> None:
        colors = current_colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        sky = QPainterPath()
        sky.addRoundedRect(QRectF(self.rect()), 16, 16)
        painter.setClipPath(sky, Qt.ClipOperation.IntersectClip)
        painter.fillPath(sky, QColor(colors["section_header"]))
        painter.translate(self.width() / 2, 0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors["warning"]))
        painter.drawEllipse(QPointF(64, 34), 18, 18)
        for x, y, token in ((90, 51, "selection"), (-80, 66, "accent")):
            painter.setBrush(QColor(colors[token]))
            painter.drawEllipse(QPointF(x, y + 90), self.width() + 70, 90)
        for x, y, size, icon in ((-107, 33, 40, "tree"), (-64, 44, 28, "flower"),
                                 (-26, 22, 56, "seedling"), (91, 28, 46, "tree")):
            paint_icon(painter, icon, QRectF(x, y, size, size), colors["text_primary"])
        painter.setPen(QPen(QColor(colors["accent_text"]), 1.5))
        for x in range(-120, 140, 24):
            painter.drawLine(x, 90, x - 3, 85)
            painter.drawLine(x, 90, x + 3, 83)
        painter.end()
