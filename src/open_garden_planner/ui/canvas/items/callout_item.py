"""Callout / leader-line annotation item for the garden canvas."""

import math
import uuid
from typing import Any

from PyQt6.QtCore import QCoreApplication, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QTextCursor,
    QTransform,
)
from PyQt6.QtWidgets import (
    QGraphicsItem,
    QGraphicsSceneContextMenuEvent,
    QGraphicsSceneMouseEvent,
    QGraphicsTextItem,
    QMenu,
    QStyleOptionGraphicsItem,
    QWidget,
)

from open_garden_planner.core.angles import is_zero_angle
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.operations.binding import bind_action

from .garden_item import GardenItemMixin
from .resize_handle import RotationHandleMixin
from .text_item import MAX_DISPLAY_TEXT_CHARS, bound_display_text


class _CalloutTextChild(QGraphicsTextItem):
    """Child text item for CalloutItem that routes focus/key events back to the parent."""

    #: The canvas's Esc routing finishes this edit before ending the active
    #: tool (#829).
    is_inline_text_editor = True

    editing_finished = pyqtSignal()

    def focusOutEvent(self, event: Any) -> None:
        parent = self.parentItem()
        if parent is not None:
            parent._on_text_focus_out()
        super().focusOutEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.clearFocus()
            event.accept()
        else:
            super().keyPressEvent(event)


class CalloutItem(RotationHandleMixin, GardenItemMixin, QGraphicsItem):
    """Callout annotation: leader line with arrowhead pointing at a target + text box.

    The item is positioned at the arrow tip (scene pos = target point).
    _box_offset is the text box top-left relative to the arrow tip.
    """

    _ARROW_SIZE: float = 10.0
    _BOX_PADDING: float = 4.0
    _BOX_RADIUS: float = 3.0
    _MIN_BOX_WIDTH: float = 80.0
    _FONT_FAMILY: str = "Arial"
    _FONT_SIZE_PT: int = 10

    def __init__(
        self,
        target: QPointF,
        box_offset: QPointF,
        content: str = "",
        layer_id: uuid.UUID | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        GardenItemMixin.__init__(
            self,
            object_type=ObjectType.GENERIC_CALLOUT,
            layer_id=layer_id,
            metadata=metadata,
        )
        QGraphicsItem.__init__(self)
        self.init_rotation_handle()

        self._box_offset: QPointF = box_offset
        self._content: str = content
        self._editing: bool = False
        self._edit_initial_display_text: str | None = None

        # Child text item with Y-flip (same trick as TextItem for the canvas Y-axis flip)
        self._text_child = _CalloutTextChild(bound_display_text(content), self)
        self._text_child.setTransform(QTransform().scale(1.0, -1.0))
        font = QFont(self._FONT_FAMILY, self._FONT_SIZE_PT)
        # Scaled with the plan like a text note: design metrics (see TextItem).
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        self._text_child.setFont(font)
        self._text_child.setDefaultTextColor(QColor(0, 0, 0))
        self._text_child.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self._text_child.document().setDocumentMargin(0)
        self._update_text_pos()

        self.setPos(target)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.enable_device_coordinate_cache()
        # ItemIsFocusable intentionally NOT set: the text child holds scene focus
        # during editing; granting focus to the parent caused focusOutEvent to fire
        # immediately when start_editing() transferred focus to the child.

    # ── Properties ───────────────────────────────────────────────

    @property
    def content(self) -> str:
        return self._content

    @content.setter
    def content(self, value: str) -> None:
        self._content = value
        self._text_child.setPlainText(bound_display_text(value))
        self._update_text_pos()

    @property
    def box_offset(self) -> QPointF:
        return QPointF(self._box_offset)

    # ── Geometry ─────────────────────────────────────────────────

    def _text_box_rect(self) -> QRectF:
        """Return the text box QRectF in item-local coords (includes padding)."""
        tr = self._text_child.boundingRect()
        p = self._BOX_PADDING
        return QRectF(
            self._box_offset.x() - p,
            self._box_offset.y() - p,
            max(self._MIN_BOX_WIDTH, tr.width()) + 2 * p,
            tr.height() + 2 * p,
        )

    def boundingRect(self) -> QRectF:
        # Union of: arrowhead area + leader line + text box
        arrow_pad = self._ARROW_SIZE
        origin_rect = QRectF(-arrow_pad, -arrow_pad, 2 * arrow_pad, 2 * arrow_pad)
        box = self._text_box_rect()
        # Include leader line
        line_rect = QRectF(
            min(0.0, self._box_offset.x()),
            min(0.0, self._box_offset.y()),
            abs(self._box_offset.x()),
            abs(self._box_offset.y()),
        ).normalized()
        result = origin_rect.united(box).united(line_rect)
        m = self._shadow_margin()
        if m > 0:
            result = result.adjusted(-m, -m, m, m)
        return result

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(self.boundingRect())
        return path

    def _update_text_pos(self) -> None:
        """Place the text child at _box_offset (compensating for Y-flip)."""
        tr = self._text_child.boundingRect()
        # With scale(1,-1) the text child's local (0,0) is its top-left when unflipped,
        # but after the Y-flip it maps to bottom-left. Adjust y so the visible top of
        # the text box aligns with _box_offset.y.
        self._text_child.setPos(
            self._box_offset.x(),
            self._box_offset.y() + tr.height(),
        )

    # ── Painting ──────────────────────────────────────────────────

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,  # noqa: ARG002
    ) -> None:
        from PyQt6.QtWidgets import QStyle

        painter.save()

        # Leader line
        pen = QPen(QColor(30, 30, 30), 1.5)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.drawLine(QPointF(0, 0), self._box_offset)

        # Arrowhead (filled triangle at origin pointing toward box)
        dx = self._box_offset.x()
        dy = self._box_offset.y()
        length = math.hypot(dx, dy)
        if length > 1e-6:
            ux = dx / length
            uy = dy / length
        else:
            ux, uy = 1.0, 0.0
        size = self._ARROW_SIZE
        # base of arrow = one ARROW_SIZE step along leader from origin
        base_x = ux * size
        base_y = uy * size
        # perpendicular
        perp_x = -uy * size * 0.4
        perp_y = ux * size * 0.4
        arrow = QPolygonF([
            QPointF(0, 0),
            QPointF(base_x + perp_x, base_y + perp_y),
            QPointF(base_x - perp_x, base_y - perp_y),
        ])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(30, 30, 30)))
        painter.drawPolygon(arrow)

        # Text box background (rounded rect)
        box = self._text_box_rect()
        painter.setBrush(QBrush(QColor(255, 255, 255, 220)))
        box_pen = QPen(QColor(120, 120, 120), 1.0)
        box_pen.setCosmetic(True)
        painter.setPen(box_pen)
        painter.drawRoundedRect(box, self._BOX_RADIUS, self._BOX_RADIUS)

        # Selection indicator
        if option.state & QStyle.StateFlag.State_Selected and not self._editing:
            sel_pen = QPen(QColor(0, 100, 255), 1, Qt.PenStyle.DashLine)
            sel_pen.setCosmetic(True)
            painter.setPen(sel_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.boundingRect())

        painter.restore()

    # ── Editing ───────────────────────────────────────────────────

    def start_editing(self, *, undoable: bool = True) -> None:
        """Enter inline text editing mode.

        ``undoable``: the finished edit is one undo step ("Change text content",
        #816); the placing tool passes ``False`` (see ``TextItem.start_editing``).
        """
        if not self._editing:
            # a second double-click while editing keeps the edit's own rule and
            # start (a placement's editor stays part of the placement)
            self._edit_undoable = undoable
            self._edit_initial_content = self._content
        self._editing = True
        self._edit_initial_display_text = self._text_child.toPlainText()
        self._text_child.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        # Restore widget focus to the canvas view so key events reach the scene
        # (e.g. after a context menu stole keyboard focus from the view).
        scene = self.scene()
        if scene:
            for view in scene.views():
                view.setFocus()
                break
        self._text_child.setFocus(Qt.FocusReason.MouseFocusReason)
        cursor = self._text_child.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        self._text_child.setTextCursor(cursor)
        self.update()

    @property
    def editing_finished(self) -> Any:
        """The child owns the Qt signal because the callout is a QGraphicsItem."""
        return self._text_child.editing_finished

    def _on_text_focus_out(self) -> None:
        """Called by _CalloutTextChild.focusOutEvent when the text child loses focus."""
        if self._editing:
            self._commit_edit()

    def _commit_edit(self) -> None:
        if not self._editing:
            return
        self._editing = False
        edited = self._text_child.toPlainText()
        if (
            self._edit_initial_display_text is None
            or edited != self._edit_initial_display_text
        ):
            self._content = edited
            if len(edited) > MAX_DISPLAY_TEXT_CHARS:
                self._text_child.setPlainText(bound_display_text(edited))
                self._update_text_pos()
            if getattr(self, "_edit_undoable", False):
                from open_garden_planner.ui.object_property_apply import register_live_edit

                register_live_edit(self, "text_content", edited, self._edit_initial_content)
        self._edit_initial_display_text = None
        self._text_child.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        cursor = self._text_child.textCursor()
        cursor.clearSelection()
        self._text_child.setTextCursor(cursor)
        self.update()
        self._text_child.editing_finished.emit()

    def finish_editing(self) -> None:
        """Commit the typed text and leave edit mode (idempotent).

        The cancellation seam the tool calls before deciding whether an empty
        callout may be withdrawn; ``content`` is only current after this (#904).
        """
        self._commit_edit()

    # ── Qt events ─────────────────────────────────────────────────

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.start_editing()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event: QGraphicsSceneContextMenuEvent) -> None:
        self.normalize_context_menu_selection()
        _ = QCoreApplication.translate
        menu = QMenu()
        group_actions = self.build_group_context_menu(menu)
        if group_actions.offered:
            menu.addSeparator()
        edit_action = bind_action(
            _("CalloutItem", "Edit Text"),
            view_only="Starts editing the callout's text; the edit's end is what writes.",
            parent=menu,
        )
        menu.addAction(edit_action)
        move_layer_menu = self._build_move_to_layer_menu(menu)
        # Arrange submenu (Bring to Front / Forward / Send Backward / Back)
        arrange_menu = self._build_arrange_menu(menu)
        menu.addSeparator()
        delete_action = bind_action(_("CalloutItem", "Delete"), op="delete_objects", parent=menu)
        menu.addAction(delete_action)
        chosen = menu.exec(event.screenPos())
        if self.dispatch_group_action(chosen, group_actions):
            return
        if chosen == edit_action:
            self.start_editing()
        elif chosen == delete_action:
            scene = self.scene()
            if scene:
                self.setSelected(True)
                from .common_menu import dispatch_delete_selection

                dispatch_delete_selection(scene)
        elif move_layer_menu and chosen and chosen.parent() is move_layer_menu:
            self._dispatch_move_to_layer(chosen.data())
        elif arrange_menu and chosen and chosen.parent() is arrange_menu:
            self._dispatch_arrange(chosen.data())

    def itemChange(
        self, change: QGraphicsItem.GraphicsItemChange, value: Any
    ) -> Any:
        self.handle_item_change(change, value)
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            if value:
                self.show_rotation_handle()
            else:
                self.hide_rotation_handle()
        elif change == QGraphicsItem.GraphicsItemChange.ItemSceneChange and value is None:
            self.remove_rotation_handle()
        return super().itemChange(change, value)

    # ── Serialization ─────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        # Qt's addToGroup folds a compensation into the item transform; the
        # serialized target is the pre-rotation origin in the parent frame,
        # exactly as the loader reconstructs it (#1022).
        base = self.transform()
        target = self.pos() + QPointF(base.dx(), base.dy())
        data: dict[str, Any] = {
            "type": "callout",
            "item_id": str(self.item_id),
            "target_x": target.x(),
            "target_y": target.y(),
            "box_dx": self._box_offset.x(),
            "box_dy": self._box_offset.y(),
            "content": self._content,
        }
        rect = self.boundingRect()
        if not is_zero_angle(self.rotation_angle) or self.parentItem() is not None:
            data["bounds"] = {
                "x": rect.x(),
                "y": rect.y(),
                "width": rect.width(),
                "height": rect.height(),
            }
            origin = self.transformOriginPoint()
            data["transform_origin"] = {"x": origin.x(), "y": origin.y()}
        if self._name:
            data["name"] = self._name
        if self._layer_id is not None:
            data["layer_id"] = str(self._layer_id)
        if self._metadata:
            data["metadata"] = self._metadata
        if hasattr(self, "rotation_angle") and not is_zero_angle(self.rotation_angle):
            data["rotation_angle"] = self.rotation_angle
        return data

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CalloutItem":
        import contextlib

        layer_id = None
        if "layer_id" in d:
            with contextlib.suppress(ValueError, AttributeError):
                layer_id = uuid.UUID(d["layer_id"])
        item = cls(
            target=QPointF(d.get("target_x", 0.0), d.get("target_y", 0.0)),
            box_offset=QPointF(d.get("box_dx", 80.0), d.get("box_dy", -60.0)),
            content=d.get("content", ""),
            layer_id=layer_id,
            metadata=d.get("metadata"),
        )
        if "item_id" in d:
            with contextlib.suppress(ValueError, TypeError, AttributeError):
                item._item_id = uuid.UUID(d["item_id"])
        if "name" in d:
            item._name = d["name"]
        if "rotation_angle" in d:
            item._apply_rotation(d["rotation_angle"])
        origin = d.get("transform_origin")
        if isinstance(origin, dict):
            with contextlib.suppress(ValueError, TypeError):
                item.setTransformOriginPoint(
                    QPointF(float(origin.get("x", 0.0)), float(origin.get("y", 0.0)))
                )
        return item
