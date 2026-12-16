"""Minimap / overview panel widget for quick navigation.

Displays a scaled-down thumbnail of the entire garden plan with a
viewport rectangle showing the current visible area. Supports
click-to-pan and drag-to-navigate.

The widget is parented to the QGraphicsView (the scroll area, NOT its
viewport) so that panning/scrolling the scene does not move the overlay.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QBrush, QColor, QMouseEvent, QPainter, QPen, QPixmap, QTransform
from PyQt6.QtWidgets import QGraphicsItem, QWidget

from open_garden_planner.ui.operations.binding import bind_signal, declare_event

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.canvas_view import CanvasView

# Widget dimensions
MINIMAP_WIDTH = 240
MINIMAP_HEIGHT = 160
MARGIN = 12

# Visual style
_BG_COLOR = QColor(40, 40, 40, 215)
_BORDER_COLOR = QColor(100, 100, 100, 180)
_VIEWPORT_STROKE = QColor(50, 100, 255, 180)
_VIEWPORT_FILL = QColor(50, 100, 255, 30)
_VIEWPORT_STROKE_WIDTH = 2.0

# Throttle interval (ms) — max ~10 fps
_UPDATE_INTERVAL_MS = 100

# Overlay items (resize/rotation/vertex handles) must use zValue >= this.
# Layer-based garden items use z_order * 100 (max ~900 for 9 layers), so
# this constant leaves a safe gap and lets the minimap filter only real overlays.
_OVERLAY_Z_MIN = 10_000


class MinimapWidget(QWidget):
    """Semi-transparent minimap overlay for canvas navigation.

    Parented to the QGraphicsView itself (not its viewport) so that
    scrolling/panning does not move the overlay.
    """

    def __init__(
        self,
        canvas_view: CanvasView,
        canvas_scene: CanvasScene,
        parent: QWidget | None = None,
    ) -> None:
        # Parent to the QGraphicsView (scroll area) — NOT the viewport.
        # Viewport children scroll with scene content; view children stay put.
        super().__init__(parent or canvas_view)
        self._canvas_view = canvas_view
        self._canvas_scene = canvas_scene
        self._thumbnail: QPixmap | None = None
        # Content area within the minimap after aspect-ratio letterboxing.
        # Stored in displayed (post-Y-flip) coordinates.
        self._render_rect = QRectF(0, 0, MINIMAP_WIDTH, MINIMAP_HEIGHT)
        self._dragging = False
        self._drag_offset_x = 0.0
        self._drag_offset_y = 0.0
        self._enabled = True
        # Scene rects the minimap itself dirtied by hiding/restoring overlay
        # items around its last render — see `_on_scene_changed` (issue #305).
        self._self_dirty_rects: list[QRectF] = []
        # Items hidden by opacity instead of a flag carry the opacity to put
        # back in the pair `_hide_overlay_items` returns (#829, PF-CAN-48).

        # Size is updated in _do_update() to match canvas aspect ratio
        self.resize(MINIMAP_WIDTH, MINIMAP_HEIGHT)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setCursor(Qt.CursorShape.ArrowCursor)

        # Throttle timer
        self._update_timer = QTimer(self)
        self._update_timer.setSingleShot(True)
        self._update_timer.setInterval(_UPDATE_INTERVAL_MS)
        self._update_timer.timeout.connect(self._do_update)

        # A viewport change moves the frame; only a scene change renders.
        canvas_view.zoom_changed.connect(self._on_viewport_changed)
        bind_signal(
            canvas_view.horizontalScrollBar().valueChanged,
            self._on_viewport_changed,
            view_only="Follows the canvas scroll position in the minimap.",
        )
        bind_signal(
            canvas_view.verticalScrollBar().valueChanged,
            self._on_viewport_changed,
            view_only="Follows the canvas scroll position in the minimap.",
        )
        canvas_scene.changed.connect(self._on_scene_changed)

        # Install event filter on the *view* to catch resize, and on its
        # viewport too: a scrollbar that appears when the plan is zoomed in
        # shrinks the viewport without resizing the view, and the minimap then
        # sat a scrollbar's height too low, inside the scale bar's band (#793).
        canvas_view.installEventFilter(self)
        viewport = canvas_view.viewport()
        if viewport is not None:
            viewport.installEventFilter(self)

        # Defer initial position until after the window is fully laid out
        QTimer.singleShot(0, self._reposition)
        self._schedule_update()
        self.raise_()
        self.show()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_visible(self, visible: bool) -> None:
        """Toggle minimap visibility."""
        self._enabled = visible
        if visible:
            self._schedule_update()
            self.show()
            self.raise_()
        else:
            self.hide()

    def is_enabled(self) -> bool:
        """Return whether the minimap is logically enabled."""
        return self._enabled

    # ------------------------------------------------------------------
    # Positioning
    # ------------------------------------------------------------------

    def _reposition(self) -> None:
        """Move widget to bottom-right corner of the viewport.

        Clears the scale bar which is drawn at the bottom-right of the
        viewport. Uses viewport().geometry() to stay above the scrollbar.
        """
        from open_garden_planner.ui.canvas.canvas_view import CanvasView

        vp = self._canvas_view.viewport().geometry()
        sb = CanvasView.SCALE_BAR_RESERVED_PX if self._canvas_view.scale_bar_visible else 0
        x = vp.right() - self.width() - MARGIN
        y = vp.bottom() - self.height() - MARGIN - sb
        self.move(max(vp.left(), x), max(vp.top(), y))
        self.raise_()

    def eventFilter(self, obj: object, event: QEvent) -> bool:
        """Reposition minimap when the view is resized."""
        if event.type() == QEvent.Type.Resize and (
            obj is self._canvas_view or obj is self._canvas_view.viewport()
        ):
            self._reposition()
            self._schedule_update()
        return False

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _schedule_update(self, *_args: object) -> None:
        """Schedule a throttled thumbnail re-render."""
        if not self._update_timer.isActive():
            self._update_timer.start()

    def _on_viewport_changed(self, *_args: object) -> None:
        """The view was panned or zoomed: move the viewport frame.

        The thumbnail is the whole plan and does not depend on the view, so it
        is not rendered again. A scene edit refreshes the thumbnail, using
        Qt's separate device cache without dropping the viewport's (#847).
        """
        if not self._enabled:
            return
        if self._thumbnail is None:
            self._schedule_update()  # nothing to frame yet
            return
        # The view's scroll bars also move while the view is torn down.
        with contextlib.suppress(RuntimeError):
            self._check_auto_hide()
            self.update()

    def _on_scene_changed(self, rects: list[QRectF]) -> None:
        """`scene.changed` slot — ignore the changes the minimap caused itself.

        Hiding/restoring overlay items in `_do_update` makes the scene emit
        `changed` (asynchronously, after the render returned). Treating those
        as real changes re-rendered the whole scene ~10x/s forever while
        idle (issue #305). The emission carries only rects, so the check is
        content-based: an emission is self-inflicted iff every rect lies
        inside the union of the overlay items we hid (an empty rect list is
        Qt's trailing no-op emission — measured: every genuine mutation
        carries at least one rect). Anything else — a real change that
        happens to share the same event-loop turn included — schedules a
        render as before. No timing window, nothing genuine is dropped.
        """
        if not rects:
            return
        if self._self_dirty_rects and all(
            any(own.contains(r) for own in self._self_dirty_rects) for r in rects
        ):
            return
        # A genuine change: the next render records fresh rects; stale ones
        # from a render whose emissions are already consumed must not filter
        # anything that arrives before then.
        self._self_dirty_rects = []
        self._schedule_update()

    def _do_update(self) -> None:
        """Render the scene into a thumbnail pixmap.

        Resizes the widget to match the canvas aspect ratio (within the max
        minimap dimensions) so there are no gray letterbox bars.

        Screen-space overlay items (measure/constraint labels, dimension
        handles) are hidden during rendering so only garden plan content shows.

        The scene uses Y-down coordinates; the view applies a Y-flip so that
        Y increases upward. We flip the thumbnail vertically to match.
        """
        # A toggled-off minimap (View menu) must not keep rendering the whole
        # scene into a pixmap nobody can see. It stays subscribed to
        # `scene.changed`; without this guard it still re-rendered on every
        # change while hidden (measured: 20 item additions -> 5 full renders
        # with the widget off). set_visible(True) schedules a fresh render, so
        # nothing is stale when it comes back. Issue #305 follow-up — the
        # reporter wasn't sure whether they had left the minimap on or off.
        if not self._enabled:
            return
        if getattr(self._canvas_view, "is_interacting", False):
            with contextlib.suppress(RuntimeError):
                self._update_timer.start()
            return

        canvas_rect = self._canvas_scene.canvas_rect
        if canvas_rect.isEmpty():
            return

        # Resize widget to match canvas aspect ratio (no letterboxing)
        canvas_aspect = canvas_rect.width() / canvas_rect.height()
        if canvas_aspect > MINIMAP_WIDTH / MINIMAP_HEIGHT:
            w, h = MINIMAP_WIDTH, max(1, int(MINIMAP_WIDTH / canvas_aspect))
        else:
            h, w = MINIMAP_HEIGHT, max(1, int(MINIMAP_HEIGHT * canvas_aspect))
        if self.width() != w or self.height() != h:
            self.setFixedSize(w, h)
            self._reposition()

        # _render_rect always fills the full widget (no offset)
        self._render_rect = QRectF(0, 0, w, h)

        pixmap = QPixmap(w, h)
        pixmap.fill(Qt.GlobalColor.transparent)

        # Hiding/restoring overlay items dirties their scene rects; remember
        # them so `_on_scene_changed` can recognise the resulting (queued)
        # `changed` emissions as our own and not re-render forever (#305).
        # Measured (Qt 6.11): only *transformable* items emit `changed` on
        # setVisible(); `ItemIgnoresTransformations` items (every handle,
        # label and badge in this app) emit nothing — so only the former are
        # recorded, which keeps the filter's blind spot to the curve-edit
        # connector lines. A slightly inflated copy absorbs the
        # anti-aliasing margin Qt adds to the dirty rect it reports.
        hidden: list[tuple[QGraphicsItem, float | None]] = []
        ignore_flag = QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations
        painter = QPainter()
        had_suppress = hasattr(self._canvas_scene, "_suppress_label_pass")
        prev_suppress = getattr(self._canvas_scene, "_suppress_label_pass", False)
        if had_suppress:
            self._canvas_scene._suppress_label_pass = True
        try:
            self._hide_overlay_items(hidden)
            self._self_dirty_rects = [
                item.sceneBoundingRect().adjusted(-1, -1, 1, 1)
                for item, _restore in hidden
                if not (
                    getattr(item, "_ignores_transformations", False)
                    or (item.flags() & ignore_flag)
                )
            ]
            painter.begin(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            # Qt keeps a separate device cache for this painter. Switching cache
            # modes discards the live viewport's picture (#847). The render cap
            # also tells styled paths to use their whole-item thumbnail clip.
            from open_garden_planner.ui.canvas.items.path_style_paint import (
                temporary_walk_cap,
            )

            with temporary_walk_cap(), self._canvas_scene.suppress_diagnostic_paint():
                self._canvas_scene.render(painter, QRectF(0, 0, w, h), canvas_rect)
        finally:
            # Whatever the render did: no live painter on the pixmap, and no
            # item left suppressed or transparent.
            if had_suppress:
                self._canvas_scene._suppress_label_pass = prev_suppress
            if painter.isActive():
                painter.end()
            self._restore_overlay_items(hidden)

        # Flip vertically to match the view's Y-flip transform
        self._thumbnail = pixmap.transformed(QTransform().scale(1, -1))
        self._check_auto_hide()
        self.update()

    def _hide_overlay_items(
        self, hidden: list[tuple[QGraphicsItem, float | None]] | None = None
    ) -> list[tuple[QGraphicsItem, float | None]]:
        """Suppress screen-space and tool-overlay items before thumbnail render.

        Uses ``ItemHasNoContents`` rather than ``setVisible(False)``: Qt
        deselects an item when it is hidden, and this widget re-renders every
        100 ms while the scene changes - a selected journal pin lost its
        selection on the next thumbnail, and re-selecting after every render
        would have made the selection flicker (manual test 4 of PR #713).
        The flag suppresses paint without changing visibility, selection or
        the plan revision.

        One kind of item must not have a flag touched at all: a
        non-selectable descendant of a *selected group* - the handles of a
        drilled-down member (#771). ``QGraphicsItem.isSelected`` answers for
        the group there, and ``setFlags`` deselects any item that reports
        selected without being selectable, which unselects the whole group
        (measured, Qt 6.12; PF-CAN-48). Those items are made fully transparent
        for the render instead: opacity has no selection side effect.

        Returns one ``(item, restore_opacity)`` pair per suppressed item.
        ``restore_opacity`` is ``None`` for the flag path and the previous
        opacity for the transparent path, so the caller carries everything the
        restore needs (#829; there is no side dictionary to fall out of sync).
        A caller that must restore even when this loop raises passes its own
        ``hidden`` list, which is filled as the items are suppressed.
        """
        if hidden is None:
            hidden = []
        ignore_flag = QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations
        no_contents = QGraphicsItem.GraphicsItemFlag.ItemHasNoContents
        selectable = QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
        # Never suppress the scene's current focus item — it may be an active
        # inline text editor (EditableLabel). Doing so would close the editor.
        from open_garden_planner.ui.canvas.items.halo_text import PlanLabelItem

        paints_plan_labels = getattr(self._canvas_scene, "paints_plan_labels", False)
        focus_item = self._canvas_scene.focusItem()
        for item in self._canvas_scene.items():
            if item is focus_item:
                continue
            if paints_plan_labels and isinstance(item, PlanLabelItem):
                # Painted only by LabelPass (suppressed in _do_update); leaving its
                # ItemHasNoContents flag untouched avoids scene.changed loops (#919).
                continue
            flags = item.flags()
            ignores = getattr(item, "_ignores_transformations", False) or bool(flags & ignore_flag)
            if item.isVisible() and not (flags & no_contents) and (
                ignores or item.zValue() >= _OVERLAY_Z_MIN
            ):
                if not (flags & selectable) and item.isSelected():
                    opacity = item.opacity()
                    if opacity > 0.0:
                        item.setOpacity(0.0)
                        hidden.append((item, opacity))
                    continue
                item.setFlag(no_contents, True)
                hidden.append((item, None))
        return hidden

    def _restore_overlay_items(
        self, hidden: list[tuple[QGraphicsItem, float | None]]
    ) -> None:
        """Restore items suppressed before thumbnail render."""
        no_contents = QGraphicsItem.GraphicsItemFlag.ItemHasNoContents
        for item, restore_opacity in hidden:
            if restore_opacity is None:
                item.setFlag(no_contents, False)
            else:
                item.setOpacity(restore_opacity)

    def paintEvent(self, _event: object) -> None:
        """Draw the minimap thumbnail, border, and viewport rectangle."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Background
        painter.setPen(QPen(_BORDER_COLOR, 1.0))
        painter.setBrush(QBrush(_BG_COLOR))
        painter.drawRect(0, 0, self.width() - 1, self.height() - 1)

        # Thumbnail
        if self._thumbnail is not None:
            painter.drawPixmap(0, 0, self._thumbnail)

        # Viewport rectangle
        vp_rect = self._viewport_rect_on_minimap()
        if vp_rect is not None:
            painter.setPen(QPen(_VIEWPORT_STROKE, _VIEWPORT_STROKE_WIDTH))
            painter.setBrush(QBrush(_VIEWPORT_FILL))
            painter.drawRect(vp_rect)

        painter.end()

    # ------------------------------------------------------------------
    # Coordinate mapping
    # ------------------------------------------------------------------

    def _viewport_rect_on_minimap(self) -> QRectF | None:
        """Map the current visible viewport area to minimap coordinates."""
        canvas_rect = self._canvas_scene.canvas_rect
        if canvas_rect.isEmpty():
            return None

        view = self._canvas_view
        vp = view.viewport().rect()

        # Get visible scene rect (handling Y-flip swap)
        tl = view.mapToScene(vp.topLeft())
        br = view.mapToScene(vp.bottomRight())
        min_x = min(tl.x(), br.x())
        max_x = max(tl.x(), br.x())
        min_y = min(tl.y(), br.y())
        max_y = max(tl.y(), br.y())

        rr = self._render_rect
        sx = rr.width() / canvas_rect.width()
        sy = rr.height() / canvas_rect.height()

        # X maps directly within render rect
        rx = rr.x() + (min_x - canvas_rect.x()) * sx
        rw = (max_x - min_x) * sx

        # Y is inverted within render rect: rr.top() = scene max_y visually
        ry = rr.y() + (canvas_rect.height() - (max_y - canvas_rect.y())) * sy
        rh = (max_y - min_y) * sy

        # Clamp to render rect bounds
        rx = max(rr.x(), min(rx, rr.right()))
        ry = max(rr.y(), min(ry, rr.bottom()))
        rw = min(rw, rr.right() - rx)
        rh = min(rh, rr.bottom() - ry)

        return QRectF(rx, ry, rw, rh)

    def _minimap_to_scene(self, x: float, y: float) -> tuple[float, float]:
        """Convert minimap pixel coordinates to scene coordinates."""
        canvas_rect = self._canvas_scene.canvas_rect
        rr = self._render_rect
        sx = canvas_rect.x() + ((x - rr.x()) / rr.width()) * canvas_rect.width()
        # Invert Y within render rect: rr.top() → scene max Y
        sy = canvas_rect.y() + canvas_rect.height() * (1.0 - (y - rr.y()) / rr.height())
        return sx, sy

    # ------------------------------------------------------------------
    # Mouse interaction
    # ------------------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Click to pan or start dragging the viewport rectangle."""
        declare_event("MinimapWidget.mousePressEvent",
                      view_only="pans the canvas by centring the view; no plan data changes")
        if event.button() != Qt.MouseButton.LeftButton:
            return

        pos = event.position()
        vp_rect = self._viewport_rect_on_minimap()

        if vp_rect is not None and vp_rect.contains(pos):
            # Start dragging the viewport rectangle
            self._dragging = True
            self._drag_offset_x = pos.x() - vp_rect.center().x()
            self._drag_offset_y = pos.y() - vp_rect.center().y()
        else:
            # Click-to-pan: center view on clicked point
            sx, sy = self._minimap_to_scene(pos.x(), pos.y())
            self._canvas_view.centerOn(QPointF(sx, sy))

        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Drag the viewport rectangle to navigate."""
        if self._dragging:
            pos = event.position()
            cx = pos.x() - self._drag_offset_x
            cy = pos.y() - self._drag_offset_y
            sx, sy = self._minimap_to_scene(cx, cy)
            self._canvas_view.centerOn(QPointF(sx, sy))
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """End viewport rectangle drag."""
        declare_event("MinimapWidget.mouseReleaseEvent",
                      view_only="ends the minimap viewport drag; no plan data changes")
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            event.accept()

    # ------------------------------------------------------------------
    # Auto-hide
    # ------------------------------------------------------------------

    def _check_auto_hide(self) -> None:
        """Hide minimap when entire plan fits in view."""
        if not self._enabled:
            return

        canvas_rect = self._canvas_scene.canvas_rect
        if canvas_rect.isEmpty():
            self.hide()
            return

        view = self._canvas_view
        vp = view.viewport().rect()
        tl = view.mapToScene(vp.topLeft())
        br = view.mapToScene(vp.bottomRight())
        min_x = min(tl.x(), br.x())
        max_x = max(tl.x(), br.x())
        min_y = min(tl.y(), br.y())
        max_y = max(tl.y(), br.y())
        visible = QRectF(min_x, min_y, max_x - min_x, max_y - min_y)

        if visible.contains(canvas_rect):
            self.hide()
        else:
            self.show()
