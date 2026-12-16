"""Rectangle drawing tool."""

from typing import TYPE_CHECKING

from PyQt6.QtCore import QT_TR_NOOP, QCoreApplication, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QKeyEvent, QMouseEvent, QPen
from PyQt6.QtWidgets import QGraphicsRectItem

from open_garden_planner.core.object_types import ObjectType

from .base_tool import BaseTool, ToolType
from .preview_z import PREVIEW_Z_FILL

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_view import CanvasView


class RectangleTool(BaseTool):
    """Tool for drawing axis-aligned rectangles.

    Usage:
        - Click and drag to draw rectangle
        - Hold Shift while dragging to constrain to square
        - Press Escape to cancel
    """

    tool_type = ToolType.RECTANGLE
    display_name = QT_TR_NOOP("Rectangle")
    shortcut = "R"
    cursor = Qt.CursorShape.CrossCursor

    def _translated_name(self) -> str:
        return QCoreApplication.translate("RectangleTool", "Rectangle")

    def __init__(
        self,
        view: "CanvasView",
        object_type: ObjectType = ObjectType.GENERIC_RECTANGLE,
    ) -> None:
        """Initialize the rectangle tool.

        Args:
            view: The canvas view
            object_type: Type of property object to create
        """
        super().__init__(view)
        self._object_type = object_type
        self._start_point: QPointF | None = None
        self._preview_item: QGraphicsRectItem | None = None
        self._is_drawing = False

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        """Start drawing rectangle on left click.

        If a typed-coordinate commit already placed the first corner,
        treat this click as the second corner (finalize), otherwise
        start a new rectangle.  Without this branch, a typed first
        corner followed by a clicked corner would leak the previous
        preview into the scene.
        """
        if event.button() != Qt.MouseButton.LeftButton:
            return False

        if self._is_drawing and self._start_point is not None:
            # Typed first corner already opened the preview.  Reuse the
            # normal release path so Shift (square constraint) modifier
            # is honoured even after a typed start.
            return self.mouse_release(event, scene_pos)

        # Snap the start point to grid if enabled
        self._start_point = self._view.snap_point(scene_pos)
        self._is_drawing = True

        # Create preview rectangle
        self._preview_item = QGraphicsRectItem()
        self._preview_item.setPen(QPen(QColor(0, 100, 255), 1, Qt.PenStyle.DashLine))
        self._preview_item.setBrush(QBrush(QColor(100, 100, 255, 50)))
        self._preview_item.setZValue(PREVIEW_Z_FILL)
        self._view.scene().addItem(self._preview_item)

        return True

    def mouse_move(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        """Update preview rectangle while dragging."""
        if not self._is_drawing or not self._preview_item:
            return False

        # Snap the end point to grid if enabled
        snapped_pos = self._view.snap_point(scene_pos)
        rect = self._calculate_rect(self._start_point, snapped_pos, event)
        self._preview_item.setRect(rect)

        return True

    def mouse_release(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        """Finalize rectangle on mouse release."""
        if not self._is_drawing or event.button() != Qt.MouseButton.LeftButton:
            return False

        # Remove preview
        if self._preview_item:
            self._view.scene().removeItem(self._preview_item)
            self._preview_item = None

        # Snap the end point to grid if enabled
        snapped_pos = self._view.snap_point(scene_pos)
        # Create final rectangle if it has area
        rect = self._calculate_rect(self._start_point, snapped_pos, event)
        if rect.width() > 1 and rect.height() > 1:  # Minimum size
            self._create_rectangle(rect)

        self._reset_state()
        return True

    def _create_rectangle(self, rect: QRectF) -> None:
        """Create the finished rectangle through ``create_object`` (#1258)."""
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.objects import create_object

        from .base_tool import creation_failure_text, creation_refusal_text

        try:
            create_object(
                self._view.operation_context,
                object_type=self._object_type.name,
                x=rect.center().x(),
                y=rect.center().y(),
                width=rect.width(),
                height=rect.height(),
                radius=None,
                name=None,
                species=None,
                item_type="rectangle",
            )
        except OperationRefused as refused:
            text = creation_refusal_text(refused.code)
            if text:
                self._view.set_status_message(text)
        except ValueError as error:
            self._view.set_status_message(creation_failure_text("RectangleTool", error))

    def key_press(self, event: QKeyEvent) -> bool:
        """Handle Escape to cancel drawing."""
        from open_garden_planner.ui.operations.binding import declare_key

        if event.key() == declare_key(
            "RectangleTool.key_press",
            Qt.Key.Key_Escape,
            view_only="Cancels the rectangle draft; nothing was added to the plan yet.",
        ) and self._is_drawing:
            self.cancel()
            return True
        return False

    def cancel(self) -> None:
        """Cancel current drawing operation."""
        if self._preview_item:
            self._view.scene().removeItem(self._preview_item)
            self._preview_item = None
        self._reset_state()

    @property
    def last_point(self) -> QPointF | None:
        """First corner is the anchor for the second typed point."""
        if self._is_drawing and self._start_point is not None:
            return QPointF(self._start_point)
        return None

    def commit_typed_coordinate(self, point: QPointF) -> bool:
        """First call sets the start corner, second finalizes the rectangle."""
        if not self._is_drawing:
            self._start_point = QPointF(point)
            self._is_drawing = True
            self._preview_item = QGraphicsRectItem()
            self._preview_item.setPen(
                QPen(QColor(0, 100, 255), 1, Qt.PenStyle.DashLine)
            )
            self._preview_item.setBrush(QBrush(QColor(100, 100, 255, 50)))
            self._preview_item.setZValue(PREVIEW_Z_FILL)
            self._view.scene().addItem(self._preview_item)
            return True
        start = self._start_point
        if start is None:
            return False
        x = min(start.x(), point.x())
        y = min(start.y(), point.y())
        w = abs(point.x() - start.x())
        h = abs(point.y() - start.y())
        if self._preview_item:
            self._view.scene().removeItem(self._preview_item)
            self._preview_item = None
        if w > 1 and h > 1:
            self._create_rectangle(QRectF(x, y, w, h))
        self._reset_state()
        return True

    def _reset_state(self) -> None:
        """Reset tool state."""
        self._start_point = None
        self._preview_item = None
        self._is_drawing = False

    def _calculate_rect(
        self,
        start: QPointF,
        end: QPointF,
        event: QMouseEvent,
    ) -> QRectF:
        """Calculate rectangle, with Shift for square constraint."""
        width = end.x() - start.x()
        height = end.y() - start.y()

        # Shift key constrains to square
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            size = max(abs(width), abs(height))
            width = size if width >= 0 else -size
            height = size if height >= 0 else -size

        # Normalize to positive width/height
        x = min(start.x(), start.x() + width)
        y = min(start.y(), start.y() + height)

        return QRectF(x, y, abs(width), abs(height))
