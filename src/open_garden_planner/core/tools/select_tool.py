"""Selection tool for selecting and manipulating items."""

from typing import TYPE_CHECKING

from PyQt6.QtCore import QT_TR_NOOP, QCoreApplication, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QMouseEvent, QPen
from PyQt6.QtWidgets import QGraphicsItem, QGraphicsRectItem

from .base_tool import BaseTool, ToolType
from .preview_z import PREVIEW_Z_FILL

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_view import CanvasView


class SelectTool(BaseTool):
    """Tool for selecting items on the canvas.

    Hit-tests on the raw cursor; never receives a snapped scene_pos.

    Features:
        - Click to select single item
        - Shift+click or Ctrl+click to add/remove from selection
        - Box selection with AutoCAD convention:
          - Left→right (enclosing): select only fully contained items
          - Right→left (crossing): select items that touch the box
    """

    tool_type = ToolType.SELECT
    display_name = QT_TR_NOOP("Select")
    shortcut = "V"
    cursor = Qt.CursorShape.ArrowCursor
    skip_anchor_snap = True  # Selection hit-test needs raw cursor position.

    # Box selection colors
    ENCLOSING_COLOR = QColor(0, 120, 215)  # Blue for left-to-right
    CROSSING_COLOR = QColor(0, 180, 0)  # Green for right-to-left

    def _translated_name(self) -> str:
        return QCoreApplication.translate("SelectTool", "Select")

    def __init__(self, view: "CanvasView") -> None:
        """Initialize the select tool."""
        super().__init__(view)
        self._box_start: QPointF | None = None
        self._box_item: QGraphicsRectItem | None = None
        self._is_box_selecting = False
        self._pending_drill_target: QGraphicsItem | None = None
        self._pending_drill_press_pos: QPointF | None = None
        self._pending_box_start: QPointF | None = None
        self._pending_box_press_pos: QPointF | None = None

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        """Handle mouse press - start box selection if clicking on empty area."""
        if event.button() != Qt.MouseButton.LeftButton:
            return False

        self._pending_drill_target = None
        self._pending_drill_press_pos = None
        self._pending_box_start = None
        self._pending_box_press_pos = None

        multi_held = event.modifiers() & (
            Qt.KeyboardModifier.ShiftModifier
            | Qt.KeyboardModifier.ControlModifier
        )

        # A second click inside an already-selected group drills into the
        # member under the cursor (#771). A modifier click keeps its usual
        # multi-select meaning; a handle/label hit returns None here and the
        # normal gesture continues.
        if not multi_held:
            drill_target = self._view.drill_target_at(scene_pos)
            if isinstance(drill_target, QGraphicsItem):
                if self._view.drill_down_item is drill_target:
                    # A press on the already-focused member starts its own
                    # body drag. Qt would drag the whole group instead.
                    self._view.begin_drill_down_drag(drill_target, scene_pos)
                    return True
                # Defer entering drill-down until mouse release so pressing and
                # dragging on a selected group drags the whole group as one unit;
                # only a stationary click drills into the member.
                self._pending_drill_target = drill_target
                self._pending_drill_press_pos = QPointF(event.position())
                return False
            if self._view.group_drill_should_end_on_press(scene_pos) is True:
                # A click elsewhere in the group (or outside it) returns the
                # group to its normal one-unit selection.
                self._view.end_group_drill_down()

        # Editing handles must win over top-level constraint overlays (#1319):
        # the overlay is above the polygon's subtree in QGraphicsScene.itemAt,
        # but its vertex handle is drawn above and owns the press.  Use the
        # view's stack walk; any real handle press goes straight to Qt so the
        # handle keeps its grab and the SelectTool never arms box-select.
        handle_at = getattr(self._view, "drag_handle_at", None)
        if callable(handle_at):
            handle = handle_at(scene_pos)
            if isinstance(handle, QGraphicsItem):
                return False

        # Check if clicking on an item. The selectable-under walk finds items
        # that itemAt misses under the Y-flipped view (manual test, 4).
        from open_garden_planner.ui.canvas.items.resize_handle import DRAG_HANDLE_TYPES

        item = self._view.scene().itemAt(scene_pos, self._view.transform())
        if not isinstance(item, DRAG_HANDLE_TYPES):
            selectable = self._selectable_under(scene_pos)
            if selectable is not None:
                item = selectable

        if item is not None:
            # Shift+click and Ctrl+click both toggle multi-select (#522). The
            # app's own toggle path is what makes a pin stay selected when the
            # next Ctrl+click lands on another object; Qt's default press
            # replaces the selection for Ctrl.
            if multi_held:
                # Editing controls need the press even though they are not
                # selectable. Let Qt establish their grab before the view's
                # drag recovery handles later moves (#522 review regression).
                if isinstance(item, DRAG_HANDLE_TYPES):
                    return False
                # Multi-click picks the SELECTABLE item under the cursor: the
                # topmost one, or - when the topmost is not selectable (an item
                # on a locked layer, a badge, a label) - the first selectable one
                # beneath it. Without the see-through, a Shift+click on a locked
                # item fell through to a normal click and REPLACED the selection
                # instead of toggling it (#522).
                target = self._selectable_under(scene_pos)
                if target is not None:
                    if target.parentItem() is not None:
                        # A group member enters the selection only through a
                        # drill-down click, never by Shift/Ctrl toggling it
                        # beside unrelated top-level items (#771).
                        return False
                    target.setSelected(not target.isSelected())
                    return True
                # Nothing selectable under the cursor: the click goes through as
                # it did before, so a locked item with nothing behind it clears
                # the selection - the canvas's own rule, and the one the 3D
                # selection bridge copies.
                return False
            if not isinstance(item, DRAG_HANDLE_TYPES):
                top_item = item
                parent = top_item.parentItem()
                while isinstance(parent, QGraphicsItem):
                    top_item = parent
                    parent = top_item.parentItem()
                is_locked_or_immovable = (
                    getattr(top_item, "is_position_locked", lambda: False)()
                    or not bool(
                        top_item.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                    )
                    or not bool(
                        top_item.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
                    )
                )
                if is_locked_or_immovable and self._view.drill_down_item is None:
                    self._pending_box_start = QPointF(scene_pos)
                    self._pending_box_press_pos = QPointF(event.position())
            # Normal click - let QGraphicsView handle it
            return False

        # Clicking on empty area - start box selection
        self._box_start = scene_pos
        self._is_box_selecting = True

        # Clear selection unless Shift is held. Ctrl+click on empty canvas
        # keeps the canvas's measured rule: it clears (the 3D selection bridge
        # reproduces that rule), while Ctrl+click on an item toggles it above.
        if not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self._view.scene().clearSelection()

        return False  # Still let view process for proper event handling

    def _selectable_under(self, scene_pos: QPointF) -> QGraphicsItem | None:
        """The SELECTABLE item under the cursor, or None.

        The topmost item at the point, unless it is not selectable - an item on
        a locked layer, a badge, a label - in which case the first selectable
        one beneath it. ``QGraphicsScene.items`` returns the items at a point in
        descending stacking order, so the first selectable one is the one the
        user means.
        """
        scene = self._view.scene()
        if scene is None:
            return None
        for candidate in scene.items(scene_pos):
            if candidate.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsSelectable:
                return candidate
        return None

    def mouse_move(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        """Handle mouse move - update box selection rubber band."""
        if (
            self._pending_drill_target is not None
            and self._pending_drill_press_pos is not None
            and (event.position() - self._pending_drill_press_pos).manhattanLength() > 4.0
        ):
            self._pending_drill_target = None
            self._pending_drill_press_pos = None

        if (
            not self._is_box_selecting
            and self._pending_box_start is not None
            and self._pending_box_press_pos is not None
            and bool(event.buttons() & Qt.MouseButton.LeftButton)
            and (event.position() - self._pending_box_press_pos).manhattanLength() > 4.0
        ):
            self._box_start = self._pending_box_start
            self._pending_box_start = None
            self._pending_box_press_pos = None
            self._is_box_selecting = True
            self._release_scene_mouse_grabber()
            if not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                scene = self._view.scene()
                if scene is not None:
                    scene.clearSelection()

        if not self._is_box_selecting or self._box_start is None:
            return False

        # Determine selection direction
        is_left_to_right = scene_pos.x() >= self._box_start.x()

        # Create or update rubber band
        rect = self._make_rect(self._box_start, scene_pos)

        if self._box_item is None:
            self._box_item = QGraphicsRectItem()
            self._box_item.setZValue(PREVIEW_Z_FILL)
            self._view.scene().addItem(self._box_item)

        self._box_item.setRect(rect)

        # Style based on direction
        if is_left_to_right:
            # Enclosing selection - solid border, light fill
            pen = QPen(self.ENCLOSING_COLOR, 1)
            pen.setCosmetic(True)
            brush = QBrush(QColor(self.ENCLOSING_COLOR.red(),
                                   self.ENCLOSING_COLOR.green(),
                                   self.ENCLOSING_COLOR.blue(), 30))
        else:
            # Crossing selection - dashed border, light fill
            pen = QPen(self.CROSSING_COLOR, 1, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            brush = QBrush(QColor(self.CROSSING_COLOR.red(),
                                   self.CROSSING_COLOR.green(),
                                   self.CROSSING_COLOR.blue(), 30))

        self._box_item.setPen(pen)
        self._box_item.setBrush(brush)

        return True  # We handled it

    def mouse_release(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        """Handle mouse release - complete box selection."""
        if not self._is_box_selecting or event.button() != Qt.MouseButton.LeftButton:
            if event.button() == Qt.MouseButton.LeftButton:
                self._pending_box_start = None
                self._pending_box_press_pos = None
            return False

        if self._box_start is not None:
            # Determine selection mode
            is_left_to_right = scene_pos.x() >= self._box_start.x()
            rect = self._make_rect(self._box_start, scene_pos)

            # Only select if box has some size
            if rect.width() > 2 and rect.height() > 2:
                self._select_items_in_box(rect, is_left_to_right, event)

        # Clean up
        self._cleanup_box()

        return True

    def finish_pending_drill_down(self, event: QMouseEvent, dragged: bool) -> None:
        """Enter group drill-down if a press on a group member stayed stationary."""
        target = self._pending_drill_target
        press_pos = self._pending_drill_press_pos
        self._pending_drill_target = None
        self._pending_drill_press_pos = None
        if (
            target is None
            or dragged
            or event.button() != Qt.MouseButton.LeftButton
        ):
            return
        if (
            press_pos is not None
            and (event.position() - press_pos).manhattanLength() > 4.0
        ):
            return
        if target.scene() is self._view.scene():
            self._view.begin_group_drill_down(target)

    def cancel(self) -> None:
        """Cancel box selection."""
        self._cleanup_box()

    def _release_scene_mouse_grabber(self) -> None:
        """Release any item mouse grabber when box selection takes over the drag."""
        scene = self._view.scene()
        grabber = scene.mouseGrabberItem() if scene is not None else None
        if isinstance(grabber, QGraphicsItem):
            grabber.ungrabMouse()
        drag_starts = getattr(self._view, "_drag_start_positions", None)
        if isinstance(drag_starts, dict):
            drag_starts.clear()
        thaw = getattr(self._view, "_thaw_fixed_drag_items", None)
        if callable(thaw):
            thaw()

    def _cleanup_box(self) -> None:
        """Remove box selection visuals and reset state."""
        self._release_scene_mouse_grabber()
        if self._box_item is not None:
            self._view.scene().removeItem(self._box_item)
            self._box_item = None
        self._box_start = None
        self._is_box_selecting = False
        self._pending_drill_target = None
        self._pending_drill_press_pos = None
        self._pending_box_start = None
        self._pending_box_press_pos = None

    def _make_rect(self, p1: QPointF, p2: QPointF) -> QRectF:
        """Create a normalized rectangle from two points."""
        x = min(p1.x(), p2.x())
        y = min(p1.y(), p2.y())
        w = abs(p2.x() - p1.x())
        h = abs(p2.y() - p1.y())
        return QRectF(x, y, w, h)

    def _select_items_in_box(
        self,
        rect: QRectF,
        enclosing: bool,
        event: QMouseEvent,
    ) -> None:
        """Select items based on box and selection mode.

        Args:
            rect: The selection rectangle
            enclosing: If True, only select fully enclosed items.
                      If False, select items that intersect (crossing).
            event: Mouse event (to check for Shift modifier)
        """
        add_to_selection = event.modifiers() & Qt.KeyboardModifier.ShiftModifier

        # Get all items in the scene
        scene = self._view.scene()

        for item in scene.items():
            if not item.isVisible():
                continue
            # Skip non-selectable, position-locked items, and our own box item
            if not (item.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsSelectable):
                continue
            if getattr(item, "is_position_locked", lambda: False)():
                continue
            if item is self._box_item:
                continue

            item_rect = item.sceneBoundingRect()

            # Enclosing mode: fully inside. Crossing mode: intersects.
            should_select = (
                rect.contains(item_rect) if enclosing else rect.intersects(item_rect)
            )

            if should_select:
                if add_to_selection:
                    # Toggle selection
                    item.setSelected(not item.isSelected())
                else:
                    item.setSelected(True)
