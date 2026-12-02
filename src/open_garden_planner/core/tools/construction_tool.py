"""Construction geometry drawing tools.

Construction lines and circles are helper geometry that guide placement
but are excluded from exports and prints.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import QT_TR_NOOP, QCoreApplication, QLineF, QPointF, Qt
from PyQt6.QtGui import QBrush, QColor, QKeyEvent, QMouseEvent, QPen
from PyQt6.QtWidgets import QGraphicsEllipseItem, QGraphicsLineItem

from open_garden_planner.core.tools.refusal_messages import message_for

from .base_tool import BaseTool, ToolType
from .preview_z import PREVIEW_Z_LINE

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_view import CanvasView

_PREVIEW_COLOR = QColor(30, 130, 220, 150)


class ConstructionLineTool(BaseTool):
    """Tool for drawing construction line segments.

    Click first endpoint, then second endpoint to create a dashed
    light-blue construction line.

    Usage:
        - First click: set start point
        - Second click: finish line
        - Escape: cancel
    """

    tool_type = ToolType.CONSTRUCTION_LINE
    display_name = QT_TR_NOOP("Construction Line")
    shortcut = ""
    cursor = Qt.CursorShape.CrossCursor

    def _translated_name(self) -> str:
        return QCoreApplication.translate("ConstructionLineTool", "Construction Line")

    def __init__(self, view: CanvasView) -> None:
        super().__init__(view)
        self._start: QPointF | None = None
        self._preview: QGraphicsLineItem | None = None

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False

        snapped = self._view.snap_point(scene_pos)

        if self._start is None:
            # First click: record start point and create preview
            self._start = snapped
            self._preview = QGraphicsLineItem(
                QLineF(self._start, self._start)
            )
            pen = QPen(_PREVIEW_COLOR, 1.2, Qt.PenStyle.DashLine)
            self._preview.setPen(pen)
            self._preview.setZValue(PREVIEW_Z_LINE)
            self._view.scene().addItem(self._preview)
        else:
            # Second click: finalize the line
            self._finish(snapped)

        return True

    def mouse_move(self, _event: QMouseEvent, scene_pos: QPointF) -> bool:
        if self._start is None or self._preview is None:
            return False
        snapped = self._view.snap_point(scene_pos)
        self._preview.setLine(QLineF(self._start, snapped))
        return True

    def mouse_release(self, _event: QMouseEvent, _scene_pos: QPointF) -> bool:
        return False

    def key_press(self, event: QKeyEvent) -> bool:
        from open_garden_planner.ui.operations.binding import declare_key

        if event.key() == declare_key(
            "ConstructionLineTool.key_press",
            Qt.Key.Key_Escape,
            view_only="Cancels the construction line draft; nothing was added to the plan yet.",
        ) and self._start is not None:
            self.cancel()
            return True
        return False

    def cancel(self) -> None:
        if self._preview is not None:
            self._view.scene().removeItem(self._preview)
            self._preview = None
        self._start = None

    @property
    def last_point(self) -> QPointF | None:
        return QPointF(self._start) if self._start is not None else None

    def commit_typed_coordinate(self, point: QPointF) -> bool:
        if self._start is None:
            self._start = QPointF(point)
            self._preview = QGraphicsLineItem(QLineF(self._start, self._start))
            self._preview.setPen(QPen(_PREVIEW_COLOR, 1.2, Qt.PenStyle.DashLine))
            self._preview.setZValue(PREVIEW_Z_LINE)
            self._view.scene().addItem(self._preview)
            return True
        self._finish(QPointF(point))
        return True

    def _finish(self, end: QPointF) -> None:
        if self._preview is not None:
            self._view.scene().removeItem(self._preview)
            self._preview = None

        if self._start is not None and QLineF(self._start, end).length() > 0.5:
            # The same operation the agent's create_construction_line runs (#818). A
            # refusal is shown, never raised out of the mouse handler (a Qt slot).
            try:
                self._view.run_operation(
                    "create_construction_line",
                    x1=self._start.x(),
                    y1=self._start.y(),
                    x2=end.x(),
                    y2=end.y(),
                )
            except ValueError as refused:
                self._view.set_status_message(
                    message_for(construction_refusal_messages(), refused)
                )

        self._start = None


class ConstructionCircleTool(BaseTool):
    """Tool for drawing construction circles.

    First click sets the center, second click sets the radius.

    Usage:
        - First click: set center
        - Second click: finish circle
        - Escape: cancel
    """

    tool_type = ToolType.CONSTRUCTION_CIRCLE
    display_name = QT_TR_NOOP("Construction Circle")
    shortcut = ""
    cursor = Qt.CursorShape.CrossCursor

    def _translated_name(self) -> str:
        return QCoreApplication.translate("ConstructionCircleTool", "Construction Circle")

    def __init__(self, view: CanvasView) -> None:
        super().__init__(view)
        self._center: QPointF | None = None
        self._preview: QGraphicsEllipseItem | None = None

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False

        snapped = self._view.snap_point(scene_pos)

        if self._center is None:
            self._center = snapped
            self._preview = QGraphicsEllipseItem(
                snapped.x(), snapped.y(), 0, 0
            )
            pen = QPen(_PREVIEW_COLOR, 1.2, Qt.PenStyle.DashLine)
            self._preview.setPen(pen)
            self._preview.setBrush(QBrush(Qt.BrushStyle.NoBrush))
            self._preview.setZValue(PREVIEW_Z_LINE)
            self._view.scene().addItem(self._preview)
        else:
            self._finish(snapped)

        return True

    def mouse_move(self, _event: QMouseEvent, scene_pos: QPointF) -> bool:
        if self._center is None or self._preview is None:
            return False
        snapped = self._view.snap_point(scene_pos)
        radius = QLineF(self._center, snapped).length()
        self._preview.setRect(
            self._center.x() - radius,
            self._center.y() - radius,
            radius * 2,
            radius * 2,
        )
        return True

    def mouse_release(self, _event: QMouseEvent, _scene_pos: QPointF) -> bool:
        return False

    def key_press(self, event: QKeyEvent) -> bool:
        from open_garden_planner.ui.operations.binding import declare_key

        if event.key() == declare_key(
            "ConstructionCircleTool.key_press",
            Qt.Key.Key_Escape,
            view_only="Cancels the construction circle draft; nothing was added to the plan yet.",
        ) and self._center is not None:
            self.cancel()
            return True
        return False

    def cancel(self) -> None:
        if self._preview is not None:
            self._view.scene().removeItem(self._preview)
            self._preview = None
        self._center = None

    @property
    def last_point(self) -> QPointF | None:
        return QPointF(self._center) if self._center is not None else None

    def commit_typed_coordinate(self, point: QPointF) -> bool:
        if self._center is None:
            self._center = QPointF(point)
            self._preview = QGraphicsEllipseItem(point.x(), point.y(), 0, 0)
            self._preview.setPen(QPen(_PREVIEW_COLOR, 1.2, Qt.PenStyle.DashLine))
            self._preview.setBrush(QBrush(Qt.BrushStyle.NoBrush))
            self._preview.setZValue(PREVIEW_Z_LINE)
            self._view.scene().addItem(self._preview)
            return True
        self._finish(QPointF(point))
        return True

    def _finish(self, rim: QPointF) -> None:
        if self._preview is not None:
            self._view.scene().removeItem(self._preview)
            self._preview = None

        if self._center is not None:
            radius = QLineF(self._center, rim).length()
            if radius > 0.5:
                # The same operation the agent's create_construction_circle runs (#818).
                try:
                    self._view.run_operation(
                        "create_construction_circle",
                        x=self._center.x(),
                        y=self._center.y(),
                        radius_cm=radius,
                    )
                except ValueError as refused:
                    self._view.set_status_message(
                        message_for(construction_refusal_messages(), refused)
                    )

        self._center = None


def construction_refusal_messages() -> dict[str, str]:
    """The status text for every code of ``curve_edits.CONSTRUCTION_LINE_CODES`` and
    ``CONSTRUCTION_CIRCLE_CODES``."""
    from PyQt6.QtCore import QCoreApplication

    from open_garden_planner.core.tools.refusal_messages import common_messages

    return {
        **common_messages(),
        "too_short": QCoreApplication.translate(
            "ConstructionTool", "The helper line is too short"
        ),
        "radius_too_small": QCoreApplication.translate(
            "ConstructionTool", "The helper circle is too small"
        ),
    }
