"""Polyline drawing tool for fences, walls, and paths."""

from typing import TYPE_CHECKING

from PyQt6.QtCore import QT_TR_NOOP, QCoreApplication, QPointF, Qt
from PyQt6.QtGui import QBrush, QColor, QKeyEvent, QMouseEvent, QPainterPath, QPen
from PyQt6.QtWidgets import QGraphicsEllipseItem, QGraphicsPathItem

from open_garden_planner.core.object_types import ObjectType

from .base_tool import BaseTool, ToolType
from .preview_z import PREVIEW_Z_HANDLE, PREVIEW_Z_LINE

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_view import CanvasView


class PolylineTool(BaseTool):
    """Tool for drawing polylines (open paths) by clicking vertices.

    Usage:
        - Click to add vertices
        - Double-click or press Enter to finish
        - Press Escape to cancel
        - Press Backspace to remove last vertex
    """

    tool_type = ToolType.FENCE
    display_name = QT_TR_NOOP("Polyline")
    shortcut = ""  # Will be set by specific instances
    cursor = Qt.CursorShape.CrossCursor

    VERTEX_MARKER_SIZE = 8.0

    def _translated_name(self) -> str:
        return QCoreApplication.translate("PolylineTool", "Polyline")

    def __init__(
        self,
        view: "CanvasView",
        object_type: ObjectType = ObjectType.FENCE,
    ) -> None:
        """Initialize the polyline tool.

        Args:
            view: The canvas view
            object_type: Type of property object to create
        """
        super().__init__(view)
        self._object_type = object_type
        self._points: list[QPointF] = []
        # Per-vertex snap context (Package B follow-up) — parallel to
        # _points; each entry is the SnapCandidate that produced the
        # vertex, or None for a free-placed click. Passed to the
        # `create_object` operation on finalization (#1259), which turns
        # them into constraints in the same undo step.
        self._snap_contexts: list[object | None] = []
        self._preview_path: QGraphicsPathItem | None = None
        self._vertex_markers: list[QGraphicsEllipseItem] = []
        self._is_drawing = False

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        """Add vertex on left click."""
        if event.button() != Qt.MouseButton.LeftButton:
            return False

        # Snap the position to grid if enabled
        snapped_pos = self._view.snap_point(scene_pos)

        # Capture the click-time snap candidate before any further
        # mouse movement clears it; this drives the auto-constraint
        # emitter on finalization.
        self._snap_contexts.append(self._view.current_snap_candidate)

        # Add point
        self._points.append(snapped_pos)
        self._add_vertex_marker(snapped_pos)

        if not self._is_drawing:
            self._is_drawing = True
            self._create_preview_path()

        self._update_preview_path(snapped_pos)
        return True

    def mouse_move(self, _event: QMouseEvent, scene_pos: QPointF) -> bool:
        """Update rubber band line while drawing."""
        if not self._is_drawing or not self._points:
            return False

        # Snap the position to grid if enabled
        snapped_pos = self._view.snap_point(scene_pos)
        self._update_preview_path(snapped_pos)
        return True

    def mouse_release(self, _event: QMouseEvent, _scene_pos: QPointF) -> bool:
        """Mouse release - no action needed for polyline."""
        return False

    def mouse_double_click(self, _event: QMouseEvent, _scene_pos: QPointF) -> bool:
        """Finish polyline on double-click."""
        if self._is_drawing and len(self._points) >= 2:
            self._finish_polyline()
            return True
        return False

    def key_press(self, event: QKeyEvent) -> bool:
        """Handle keyboard input."""
        from open_garden_planner.ui.operations.binding import declare_key

        if event.key() == declare_key(
            "PolylineTool.key_press",
            Qt.Key.Key_Escape,
            view_only="Cancels the polyline draft; nothing was added to the plan yet.",
        ) and self._is_drawing:
            self.cancel()
            return True
        if (
            event.key() in (
                # The gesture finishes through `create_object` since #1259, so the key
                # declares that operation (gate G7) instead of being a counted site.
                declare_key("PolylineTool.key_press", Qt.Key.Key_Return, op="create_object"),
                declare_key("PolylineTool.key_press", Qt.Key.Key_Enter, op="create_object"),
            )
            and self._is_drawing
            and len(self._points) >= 2
        ):
            self._finish_polyline()
            return True
        if event.key() == declare_key(
            "PolylineTool.key_press",
            Qt.Key.Key_Backspace,
            view_only="Removes the draft's last point; nothing was added to the plan yet.",
        ) and self._is_drawing and self._points:
            self._remove_last_point()
            return True
        return False

    def cancel(self) -> None:
        """Cancel current drawing operation."""
        self._cleanup_preview()
        self._reset_state()

    @property
    def last_point(self) -> QPointF | None:
        """Anchor for relative/polar typed input."""
        if self._points:
            return QPointF(self._points[-1])
        return None

    def commit_typed_coordinate(self, point: QPointF) -> bool:
        """Add a vertex at ``point`` exactly (no grid snap)."""
        self._points.append(QPointF(point))
        # Typed coordinates aren't snapped — record None so the indices
        # of _points and _snap_contexts stay aligned.
        self._snap_contexts.append(None)
        self._add_vertex_marker(point)
        if not self._is_drawing:
            self._is_drawing = True
            self._create_preview_path()
        self._update_preview_path(point)
        return True

    def _reset_state(self) -> None:
        """Reset tool state."""
        self._points = []
        self._snap_contexts = []
        self._preview_path = None
        self._vertex_markers = []
        self._is_drawing = False

    def _create_preview_path(self) -> None:
        """Create preview path item."""
        self._preview_path = QGraphicsPathItem()
        self._preview_path.setPen(QPen(QColor(0, 100, 255), 2, Qt.PenStyle.DashLine))
        self._preview_path.setZValue(PREVIEW_Z_LINE)
        self._view.scene().addItem(self._preview_path)

    def _add_vertex_marker(self, pos: QPointF) -> None:
        """Add visual marker at vertex position."""
        size = self.VERTEX_MARKER_SIZE / self._view.zoom_factor
        marker = QGraphicsEllipseItem(
            pos.x() - size / 2,
            pos.y() - size / 2,
            size,
            size,
        )
        marker.setPen(QPen(QColor(0, 100, 255), 1))
        marker.setBrush(QBrush(QColor(0, 100, 255)))
        marker.setZValue(PREVIEW_Z_HANDLE)
        self._view.scene().addItem(marker)
        self._vertex_markers.append(marker)

    def _update_preview_path(self, cursor_pos: QPointF) -> None:
        """Update the preview path to show current polyline + rubber band."""
        if not self._preview_path or not self._points:
            return

        path = QPainterPath()
        path.moveTo(self._points[0])

        # Draw all segments
        for point in self._points[1:]:
            path.lineTo(point)

        # Add rubber band to cursor
        path.lineTo(cursor_pos)

        self._preview_path.setPath(path)

    def _remove_last_point(self) -> None:
        """Remove the last added point."""
        if self._points:
            self._points.pop()
        if self._snap_contexts:
            self._snap_contexts.pop()
        if self._vertex_markers:
            marker = self._vertex_markers.pop()
            self._view.scene().removeItem(marker)

        # Update preview
        if self._points:
            self._update_preview_path(self._points[-1])
        else:
            self.cancel()

    def _finish_polyline(self) -> None:
        """Finalize the polyline, through the ``create_object`` operation (#1259).

        The polyline and the constraints its snaps emitted are ONE undo step because
        the operation builds both. Two things this method must keep doing: reset the
        tool whatever happened (a stale point list draws the next polyline from the
        previous one's vertices), and say WHY a refusal happened — the operation's
        codes map to translated texts, as the nudge's status table does, so the lock
        message is not swallowed by a generic one.
        """
        self._cleanup_preview()

        try:
            if len(self._points) >= 2:
                from open_garden_planner.core.operations import OperationRefused
                from open_garden_planner.ui.operations.objects import create_object

                # The operation is the ONE path the agent's tool also runs. It raises
                # OperationRefused for a plan refusal and plain ValueError for a shape
                # it cannot build (a degenerate point list, a failed load), so both are
                # caught here: an exception escaping a Qt slot ends the app.
                create_object(
                    self._view.operation_context,
                    object_type=self._object_type.name,
                    x=None,
                    y=None,
                    width=None,
                    height=None,
                    radius=None,
                    name=None,
                    species=None,
                    points=[[point.x(), point.y()] for point in self._points],
                    snap_contexts=list(self._snap_contexts),
                )
        except OperationRefused as refused:
            self._view.set_status_message(self._refusal_text(refused.code))
        except ValueError:
            self._view.set_status_message(self._generic_refusal_text())
        finally:
            self._reset_state()

    def _refusal_text(self, code: str) -> str:
        """The status text for a refusal code ``create_object`` raised.

        Only ``locked_layer`` has a text of its own, matching the polygon tool's, so a
        locked active layer reads the same whichever tool the user armed. Every other
        code gets the generic sentence; the operation's own English sentence names tools
        and never goes to the GUI (section 8.19, "A refusal in the GUI").
        """
        if code == "locked_layer":
            return QCoreApplication.translate(
                "PolylineTool", "The active layer is locked; unlock it before drawing."
            )
        return self._generic_refusal_text()

    def _generic_refusal_text(self) -> str:
        """The one sentence for a shape this tool could not hand to the operation."""
        return QCoreApplication.translate(
            "PolylineTool", "Could not draw the polyline here."
        )

    def _cleanup_preview(self) -> None:
        """Remove all preview items from scene."""
        if self._preview_path:
            self._view.scene().removeItem(self._preview_path)
        for marker in self._vertex_markers:
            self._view.scene().removeItem(marker)
