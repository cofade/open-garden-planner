"""Text annotation item for the garden canvas."""

import uuid
from typing import Any, Final

from PyQt6.QtCore import QCoreApplication, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QKeyEvent,
    QPainter,
    QPen,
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

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.plain_text import ELLIPSIS
from open_garden_planner.ui.canvas.layout_font import (
    PLAN_TEXT_DPI,
    layout_pixel_size,
    plan_text_font,
)
from open_garden_planner.ui.operations.binding import bind_action

from .garden_item import GardenItemMixin
from .halo_text import note_label_changed
from .resize_handle import RotationHandleMixin

#: Maximum characters loaded into a canvas text item's Qt QTextDocument (#873).
#: Larger notes (e.g. hostile 1M-char strings) keep full ``_content`` for
#: serialization/properties while bounding Qt's layout and selected-paint cost.
MAX_DISPLAY_TEXT_CHARS: Final = 2_000


def bound_display_text(text: str) -> str:
    """Return *text* capped to ``MAX_DISPLAY_TEXT_CHARS`` for Qt text layout (#873)."""
    if len(text) <= MAX_DISPLAY_TEXT_CHARS:
        return text
    return text[:MAX_DISPLAY_TEXT_CHARS] + ELLIPSIS


class TextItem(RotationHandleMixin, GardenItemMixin, QGraphicsTextItem):
    """A text annotation on the garden canvas.

    Supports free placement, inline editing on double-click,
    configurable font properties, rotation, and serialization.

    **Two numbers describe its size, and they are not the same unit (#836).**

    * ``font_size`` is what the plan file stores. It is the font's point size
      divided by 28.35 (``_CM_TO_PT``), rounded to a whole point: centimetres
      on a 72-dpi sheet at 1:1, which is not a length on the plan. Its meaning
      is frozen: a stored value must draw what it always drew.
    * ``em_height_cm`` is the size the note has on the plan: the font's em in
      plan centimetres. Stored points are resolved at a fixed
      96 pixels per inch and a pixel of the item is a plan centimetre, so a
      stored 1.0 is a 28 pt font with an em of 37 cm (capital letters 27 cm).
      This is what the Properties panel states and takes;
      ``font_size_for_em_height`` converts back.
    """

    #: Points per unit of the stored ``font_size`` (72 / 2.54). The name is
    #: historic: the unit is not a plan centimetre — see the class docstring.
    _CM_TO_PT: float = 72.0 / 2.54
    #: The smallest stored ``font_size`` (a 3 pt font).
    MIN_FONT_SIZE: float = 0.1
    #: Marks the item as an inline text editor for the canvas's Esc routing.
    #: A focused item carrying this attribute finishes its edit on the same Esc
    #: before the view ends the active tool (#829).
    is_inline_text_editor: bool = True

    def __init__(
        self,
        x: float,
        y: float,
        content: str = "",
        font_family: str = "Arial",
        font_size: float = 1.0,
        bold: bool = False,
        italic: bool = False,
        text_color: QColor | None = None,
        layer_id: uuid.UUID | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Initialize the text item.

        Args:
            x: X position in scene coordinates
            y: Y position in scene coordinates
            content: Text content
            font_family: Font family name
            font_size: The stored size: point size / 28.35 (NOT plan
                centimetres — ``em_height_cm`` is). The default 1.0 is 28 pt,
                letters with an em of 37 cm on the plan
            bold: Whether text is bold
            italic: Whether text is italic
            text_color: Text color (defaults to black)
            layer_id: Layer ID this item belongs to
            metadata: Optional metadata dictionary
        """
        GardenItemMixin.__init__(
            self,
            object_type=ObjectType.GENERIC_TEXT,
            layer_id=layer_id,
            metadata=metadata,
        )
        QGraphicsTextItem.__init__(self)
        document = self.document()
        assert document is not None
        document.contentsChanged.connect(self._on_document_contents_changed)

        self.init_rotation_handle()

        if text_color is None:
            text_color = QColor(0, 0, 0)

        self._content = content
        self._font_family = font_family
        self._font_size = font_size  # the stored number: points / 28.35
        self._bold = bold
        self._italic = italic
        self._text_color = text_color
        self._editing = False
        self._edit_initial_display_text: str | None = None

        # Counter-transform for the canvas Y-flip (view applies scale(zoom, -zoom)).
        # Flipping Y locally makes the text appear right-side-up on screen.
        self.setTransform(QTransform().scale(1.0, -1.0))

        self.setPos(x, y)
        self._apply_font()
        self.setPlainText(bound_display_text(content))

        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsFocusable, True)
        self.enable_device_coordinate_cache()

        # Disable text editing until double-clicked
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)

    # ── Font / content properties ────────────────────────────────

    def _on_document_contents_changed(self) -> None:
        """Inline edits change the room a note reserves before they are committed."""
        note_label_changed(self)

    @property
    def content(self) -> str:
        """Text content."""
        return self._content

    @content.setter
    def content(self, value: str) -> None:
        self._content = value
        self.setPlainText(bound_display_text(value))

    @property
    def font_family(self) -> str:
        return self._font_family

    @font_family.setter
    def font_family(self, value: str) -> None:
        self._font_family = value
        self._apply_font()

    @property
    def font_size(self) -> float:
        return self._font_size

    @font_size.setter
    def font_size(self, value: float) -> None:
        self._font_size = max(self.MIN_FONT_SIZE, value)
        self._apply_font()

    @property
    def em_height_cm(self) -> float:
        """The font's em on the plan, in centimetres: the note's real size.

        Read from the font the note is drawn with, so it is true whatever the
        stored number was rounded to.
        """
        return layout_pixel_size(self.font())

    @classmethod
    def font_size_for_em_height(cls, height_cm: float) -> float:
        """The stored ``font_size`` whose font has an em of *height_cm* on the plan.

        Fonts come in whole points, so the nearest one is taken; for a height
        read from ``em_height_cm`` that is the font the note already has.
        """
        return max(cls.MIN_FONT_SIZE, height_cm * 72.0 / PLAN_TEXT_DPI / cls._CM_TO_PT)

    @classmethod
    def em_height_for_font_size(cls, font_size: float) -> float:
        """The em on the plan, in centimetres, of a note stored with *font_size*."""
        return layout_pixel_size(plan_text_font("Arial", cls._points(font_size)))

    @classmethod
    def _points(cls, font_size: float) -> int:
        """The whole point size a stored *font_size* is drawn with."""
        return max(1, round(font_size * cls._CM_TO_PT))

    @property
    def bold(self) -> bool:
        return self._bold

    @bold.setter
    def bold(self, value: bool) -> None:
        self._bold = value
        self._apply_font()

    @property
    def italic(self) -> bool:
        return self._italic

    @italic.setter
    def italic(self, value: bool) -> None:
        self._italic = value
        self._apply_font()

    @property
    def text_color(self) -> QColor:
        return self._text_color

    @text_color.setter
    def text_color(self, value: QColor) -> None:
        self._text_color = value
        self.setDefaultTextColor(value)

    def _apply_font(self) -> None:
        """Apply current font settings (the stored ``font_size`` as whole points)."""
        font = plan_text_font(self._font_family, self._points(self._font_size))
        font.setBold(self._bold)
        font.setItalic(self._italic)
        # A note is laid out once, at its nominal size, and then scaled with the
        # plan — by the zoom, by a 300-dpi export, by an SVG viewer. A hinted
        # font rounds every glyph's advance to a whole pixel of that nominal
        # size, and the scaled-up line shows it ("thy me", "f ictional") and is
        # up to an eighth wider than the same text laid out by an SVG viewer
        # (#789). Design metrics scale without either.
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        self.setFont(font)
        self.setDefaultTextColor(self._text_color)
        note_label_changed(self)

    def plan_label_blocker(self) -> QRectF:
        """Contour labels and object names must not cross an authored text note."""
        return self.boundingRect()

    # ── Editing ──────────────────────────────────────────────────

    editing_finished = pyqtSignal()

    def start_editing(self, *, undoable: bool = True) -> None:
        """Enter inline text editing mode.

        ``undoable``: the finished edit is one undo step ("Change text content",
        #816). The placing tool passes ``False``: a new note's first typing is
        part of its placement, which the tool commits or withdraws as ONE step
        (#827/#909).
        """
        if not self._editing:
            # a second double-click while editing keeps the edit's own rule and
            # start (a placement's editor stays part of the placement)
            self._edit_undoable = undoable
            self._edit_initial_content = self._content
        self._editing = True
        self._edit_initial_display_text = self.toPlainText()
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        cursor = self.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        self.setTextCursor(cursor)

    def finish_editing(self) -> None:
        """Commit the current text and leave edit mode (idempotent).

        ``_content`` is what the plan serializes, and only this syncs it from
        the document. Focus-out is not guaranteed — a tool switch or a click
        that starts the next annotation ends the placement without one — so
        the tool calls this itself when it finishes a note.
        """
        if not self._editing:
            return
        self._editing = False
        edited = self.toPlainText()
        if (
            self._edit_initial_display_text is None
            or edited != self._edit_initial_display_text
        ):
            self._content = edited
            if len(edited) > MAX_DISPLAY_TEXT_CHARS:
                self.setPlainText(bound_display_text(edited))
            if getattr(self, "_edit_undoable", False):
                from open_garden_planner.ui.object_property_apply import register_live_edit

                register_live_edit(self, "text_content", edited, self._edit_initial_content)
        self._edit_initial_display_text = None
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        # Clear selection
        cursor = self.textCursor()
        cursor.clearSelection()
        self.setTextCursor(cursor)
        self.clearFocus()
        self.editing_finished.emit()

    # ── Qt event overrides ───────────────────────────────────────

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        """Double-click enters edit mode."""
        if event.button() == Qt.MouseButton.LeftButton:
            self.start_editing()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        """In edit mode pass to text item; otherwise handle as movable item."""
        if self._editing:
            super().mousePressEvent(event)
        else:
            super().mousePressEvent(event)

    def focusOutEvent(self, event: Any) -> None:
        """Commit text when focus is lost."""
        if self._editing:
            self.finish_editing()
        super().focusOutEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Escape exits edit mode; Enter/Tab pass through while editing."""
        if self._editing and event.key() == Qt.Key.Key_Escape:
            self.finish_editing()
            event.accept()
        else:
            super().keyPressEvent(event)

    def contextMenuEvent(self, event: QGraphicsSceneContextMenuEvent) -> None:
        """Show right-click context menu."""
        self.normalize_context_menu_selection()
        _ = QCoreApplication.translate
        menu = QMenu()

        group_actions = self.build_group_context_menu(menu)
        if group_actions.offered:
            menu.addSeparator()

        edit_action = bind_action(
            _("TextItem", "Edit Text"),
            view_only="Starts editing the text; the edit's end is what writes.",
            parent=menu,
        )
        menu.addAction(edit_action)

        menu.addSeparator()

        # Move to Layer submenu (hidden when project has only one layer)
        move_layer_menu = self._build_move_to_layer_menu(menu)

        # Arrange submenu (Bring to Front / Forward / Send Backward / Back)
        arrange_menu = self._build_arrange_menu(menu)

        menu.addSeparator()
        delete_action = bind_action(_("TextItem", "Delete"), op="delete_objects", parent=menu)
        menu.addAction(delete_action)

        lock_action = self.build_lock_context_menu(menu)
        chosen = menu.exec(event.screenPos())
        if self.dispatch_group_action(chosen, group_actions):
            return
        if self.dispatch_lock_action(chosen, lock_action):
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

    # ── Visual / bounding ────────────────────────────────────────

    def boundingRect(self) -> QRectF:
        """Return bounding rect expanded slightly for visual affordance."""
        base = super().boundingRect()
        m = self._shadow_margin()
        if m > 0:
            base = base.adjusted(-m, -m, m, m)
        return base

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        """Paint with selection indicator when selected."""
        from PyQt6.QtWidgets import QStyle

        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        # Remove focus and selection boxes drawn by Qt (we draw our own cosmetic selection box)
        option.state &= ~(
            QStyle.StateFlag.State_HasFocus | QStyle.StateFlag.State_Selected
        )

        # Draw a thin dashed selection border when selected and not editing
        if is_selected and not self._editing:
            painter.save()
            pen = QPen(QColor(0, 100, 255), 1, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(super().boundingRect())
            painter.restore()

        super().paint(painter, option, widget)

    # ── Selection handle lifecycle ───────────────────────────────

    def itemChange(
        self, change: QGraphicsItem.GraphicsItemChange, value: Any
    ) -> Any:
        """Show/hide rotation handle on selection change."""
        self.handle_item_change(change, value)
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            if value:
                self.show_rotation_handle()
            else:
                self.hide_rotation_handle()
        elif change == QGraphicsItem.GraphicsItemChange.ItemSceneChange and value is None:
            self.remove_rotation_handle()
        return super().itemChange(change, value)
