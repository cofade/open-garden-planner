"""Base mixin for garden canvas items.

Bed-specific feature pattern
----------------------------
Bed-capable shapes (RectangleItem, PolygonItem, EllipseItem, CircleItem) share
a small set of context-menu actions: grid toggle, soil test, pest/disease log,
succession plan. To avoid divergence — historically each new bed feature was
hand-copied into each shape and one shape was always forgotten — the menu
construction and action dispatch live HERE on the mixin. Shape items must call
``build_bed_context_menu`` and ``dispatch_bed_action`` from their
``contextMenuEvent``. A parametrised regression test enforces that every
bed-capable shape exposes all bed actions
(`tests/integration/test_bed_context_menu.py`). See also ADR-017 and
`docs/08-crosscutting-concepts/` § 8.12.
"""

import contextlib
import logging
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QCoreApplication, QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QAction,
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PyQt6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsPixmapItem,
    QGraphicsSimpleTextItem,
    QGraphicsTextItem,
    QStyleOptionGraphicsItem,
    QWidget,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from PyQt6.QtWidgets import QMenu

from open_garden_planner.core.fill_patterns import FillPattern, FillTransform
from open_garden_planner.core.measurement_display import area_text
from open_garden_planner.core.object_types import ObjectType, StrokeStyle
from open_garden_planner.core.stacking import ArrangeMode
from open_garden_planner.ui.canvas.items.halo_text import (
    LABEL_LAYOUT_CHANGES,
    label_text,
    note_label_changed,
)
from open_garden_planner.ui.canvas.layout_font import device_independent
from open_garden_planner.ui.operations.binding import bind_action, declare_key

#: A bed's planting grid when its metadata names none: off, 30 cm cells. The
#: property applicator restores these on the undo of a never-set value (#816).
DEFAULT_GRID_ENABLED = False
DEFAULT_GRID_SPACING_CM = 30.0


@dataclass(slots=True)
class BedMenuActions:
    """Container for the bed-specific QActions added to a shape's context menu.

    All four fields are ``None`` when the shape is not a bed type; otherwise
    populated by ``GardenItemMixin.build_bed_context_menu``.
    """

    toggle_grid: QAction | None = None
    add_soil_test: QAction | None = None
    log_pest_disease: QAction | None = None
    log_harvest: QAction | None = None
    plan_succession: QAction | None = None


class LockBadgeItem(QGraphicsSimpleTextItem):
    """Padlock badge shown on an item carrying a FIXED constraint (#552).

    A dedicated type so overlay-hiding code (export) can recognise it and keep
    the glyph out of PNG / SVG / PDF output.
    """


class SunBadgeItem(QGraphicsPixmapItem):
    """Sun-mismatch badge on a plant (``ui.sun_exposure_coordinator``).

    A dedicated type for the same reason as ``LockBadgeItem``: the export seam
    recognises a diagnostic badge by its type and keeps it out of a picture of
    the plan (#786).

    The badge lies on the plan and is scaled with its plant (four tenths of the
    footprint), so a pixmap of a fixed pixel size is the wrong picture of it at
    every zoom but one: the 24-pixel one it had was enlarged 19 times on a
    1.1 m plant at 400 %. ``set_icon`` names the icon instead and ``paint``
    draws it for the painter (``ui.icons.paint_icon``, §8.9.14). The pixmap
    stays what gives the item its size: 24 units a side.
    """

    def __init__(self, parent: QGraphicsItem | None = None) -> None:
        super().__init__(parent)
        self._icon_name: str | None = None

    def set_icon(self, name: str | None) -> None:
        """Name the themed icon the badge shows (``None``: its pixmap as it is)."""
        if name != self._icon_name:
            self._icon_name = name
            self.update()

    def paint(
        self,
        painter: QPainter | None,
        option: QStyleOptionGraphicsItem | None,
        widget: QWidget | None = None,
    ) -> None:
        if painter is None:
            return
        if self._icon_name is not None:
            from open_garden_planner.core.legibility import halo_for
            from open_garden_planner.ui.icons import has_icon, paint_icon
            from open_garden_planner.ui.theme import current_colors

            size = self.pixmap().deviceIndependentSize()
            icon_rect = QRectF(self.offset(), size)
            if (
                self._icon_name == "sun_warning"
                and not icon_rect.isEmpty()
                and has_icon(self._icon_name)
            ):
                # #852: a contrasting backing under the warning triangle only, so
                # its accent-green ink reads on green foliage in both light and dark
                # themes (light halo behind dark green, dark halo behind light green).
                # The asset stays on the theme's accent sentinel, the sun's middle
                # stays transparent, and the backing stays strictly inside icon_rect.
                # has_icon + a non-empty rect is the badge's path; paint_icon's
                # own 24 px success and 0 px failure are pinned by
                # test_sun_badge_sharpness. A target it cannot paint still falls
                # back to the pixmap over this backing.
                accent = QColor(current_colors()["accent"])
                halo_rgb = halo_for((accent.red(), accent.green(), accent.blue()))
                backing = QColor(halo_rgb[0], halo_rgb[1], halo_rgb[2], 235)

                def point(x: float, y: float) -> QPointF:
                    return QPointF(
                        icon_rect.left() + x / 24.0 * icon_rect.width(),
                        icon_rect.top() + y / 24.0 * icon_rect.height(),
                    )

                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                pen = QPen(backing, 0.8)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.setBrush(backing)
                # Symmetric around x=17.0 matching sun_warning.svg (M17 10l6 12H11z),
                # inset inside 0..24 so the 0.8-unit round stroke never escapes boundingRect.
                painter.drawPolygon(
                    QPolygonF([point(17.0, 9.6), point(23.2, 22.4), point(10.8, 22.4)])
                )
                painter.restore()
            if paint_icon(painter, self._icon_name, icon_rect):
                return
        super().paint(painter, option, widget)


class GuildBadgeItem(QGraphicsEllipseItem):
    """Missing-guild-role badge on a guild's centre plant (``ui.guild_coordinator``).

    A dedicated type so the export seam can keep it out of a picture (#786).
    """


class SuccessionBadgeItem(QGraphicsItem):
    """The crops that follow in a bed, as a small tag in the bed's corner (US-12.8).

    **It is content of the plan** (#836): which crop comes next is what a
    succession plan says, and a picture of the plan carries it. So it is not
    hidden by the export seam; it is drawn to the picture's scale instead.

    * ``ItemIgnoresTransformations``: a constant size on screen, upright under
      the view's Y-flip. Its anchor (the item's position) is the bed's corner.
    * **Sized by its font, and by nothing else.** Every measure is a share of
      the font's line height, so an export that gives the constant-size text
      its size for the output (``scene_rendering.retarget_constant_size_text``,
      through ``font()`` / ``setFont()``) scales the whole tag with it.
    * **Its text is drawn with a font sized in pixels** (``layout_font``,
      PF-CAN-59). A font in points is resolved by each painter for its own
      device: on a 1200-dpi printer the 7 pt text was 117 pixels tall in rows
      of 13, three crop names overprinting one another.
    * **Painted in the scene's label pass**, after every item
      (``plan_labels.LabelPass``): a child item is drawn with its
      bed, so the plants growing in the bed used to cover it. The pass also
      decides whether it has room (``core.label_layout.badge_has_room``): on a
      plan zoomed far out a tag of constant size is larger than its bed. In a
      scene that runs no label pass it paints itself.
    """

    #: The canvas font size, points: smaller than an object's name (10 pt).
    SCREEN_POINT_SIZE = 7
    # Shares of the font's line height (12 px at the canvas size).
    _PADDING = 5.0 / 12.0
    _ROW_GAP = 1.0 / 12.0
    _RADIUS = 4.0 / 12.0
    #: Distance from the bed's corner, in the same unit.
    _MARGIN = 4.0 / 12.0
    _BG = QColor(46, 125, 50, 215)
    _COLOR_CURRENT = QColor(255, 255, 255)
    _COLOR_FUTURE = QColor(225, 240, 225)
    _COLOR_OVERFLOW = QColor(190, 210, 190)

    def __init__(self, parent: QGraphicsItem) -> None:
        super().__init__(parent)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        self.setZValue(50)  # above bed paint, below selection handles
        self._lines: list[tuple[str, bool]] = []
        self._max_rows: int = 4
        self._font = QFont()
        self._font.setPointSize(self.SCREEN_POINT_SIZE)
        self._cached_w: float = 0.0
        self._cached_h: float = 0.0
        self._line_h: float = 0.0
        self._ascent: float = 0.0

    def font(self) -> QFont:
        """The font the tag is sized by (an export retargets it, PF-CAN-08)."""
        return QFont(self._font)

    def setFont(self, font: QFont) -> None:
        """Size the tag for *font*: every measure follows its line height."""
        self.prepareGeometryChange()
        self._font = QFont(font)
        self._recompute_size()
        self.update()
        note_label_changed(self)

    def set_lines(self, lines: list[tuple[str, bool]]) -> None:
        """Set the crops the tag names, each as a label shows a name
        (``label_text``): a crop's name comes from the plan's species data, and
        the tag measures and draws every row by hand at every paint."""
        lines = [(label_text(name), current) for name, current in lines]
        if lines == self._lines:
            return
        self.prepareGeometryChange()
        self._lines = lines
        self._recompute_size()
        self.update()
        note_label_changed(self)

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value: Any) -> Any:
        # The scene keeps what its label pass shows between paints, and hiding
        # a tag that ignores transformations emits no ``changed``.
        if change in LABEL_LAYOUT_CHANGES:
            note_label_changed(self)
        return super().itemChange(change, value)

    def _rendered_rows(self) -> list[tuple[str, bool, bool]]:
        """Return (text, is_current, is_overflow) for each row that will be drawn."""
        visible = self._lines[: self._max_rows]
        rendered: list[tuple[str, bool, bool]] = [
            (("▶ " if cur else "→ ") + name, cur, False) for name, cur in visible
        ]
        remainder = len(self._lines) - len(visible)
        if remainder > 0:
            more = QCoreApplication.translate("SuccessionBadgeItem", "+{count} more")
            rendered.append((more.format(count=remainder), False, True))
        return rendered

    def _paint_fonts(self) -> tuple[QFont, QFont]:
        """(regular, bold) in pixels: one size on a screen, a picture and a printer."""
        regular = device_independent(self._font)
        bold = QFont(regular)
        bold.setBold(True)
        return regular, bold

    def _fallback_fonts(self, regular: QFont) -> tuple[QFont, QFont]:
        """Generic SVG fallback fonts at the exact same pixel size (#1029).

        ``QSvgGenerator`` writes the font's generic fallback (``svg_export`` decides
        which one from the family: serif, monospace or sans-serif), and
        ``QSvgRenderer`` substitutes it. Measuring that same family's metrics — not
        always sans-serif — prevents text overflow in SVG viewers without a guessed
        multiplier, including a serif or fixed-pitch label font.
        """
        from open_garden_planner.services.svg_export import generic_font_family

        family = generic_font_family(regular.family())
        hints = {
            "serif": QFont.StyleHint.Serif,
            "monospace": QFont.StyleHint.Monospace,
            "sans-serif": QFont.StyleHint.SansSerif,
        }
        fb_reg = QFont(family)
        fb_reg.setStyleHint(hints[family])
        if regular.pixelSize() > 0:
            fb_reg.setPixelSize(regular.pixelSize())
        elif regular.pointSizeF() > 0:
            fb_reg.setPointSizeF(regular.pointSizeF())
        fb_bold = QFont(fb_reg)
        fb_bold.setBold(True)
        return fb_reg, fb_bold

    def _recompute_size(self) -> None:
        rendered = self._rendered_rows()
        if not rendered:
            self._cached_w = 0.0
            self._cached_h = 0.0
            return
        regular, bold = self._paint_fonts()
        fb_reg, fb_bold = self._fallback_fonts(regular)
        fm = QFontMetricsF(regular)
        fm_bold = QFontMetricsF(bold)
        fm_fb = QFontMetricsF(fb_reg)
        fm_fb_bold = QFontMetricsF(fb_bold)
        self._line_h = max(fm.height(), fm_fb.height())
        self._ascent = max(fm.ascent(), fm_fb.ascent())
        max_w = max(
            max(
                (fm_bold if cur else fm).horizontalAdvance(text),
                (fm_fb_bold if cur else fm_fb).horizontalAdvance(text),
            )
            for text, cur, _ in rendered
        )
        padding = self._PADDING * self._line_h
        self._cached_w = max_w + padding * 2
        self._cached_h = (
            len(rendered) * self._line_h
            + (len(rendered) - 1) * self._ROW_GAP * self._line_h
            + padding * 2
        )

    def boundingRect(self) -> QRectF:
        if not self._lines:
            return QRectF(0.0, 0.0, 0.0, 0.0)
        # Up and to the right of the anchor, which is the bed's visual
        # bottom-left corner: the tag lies inside the bed.
        margin = self._MARGIN * self._line_h
        return QRectF(margin, -self._cached_h - margin, self._cached_w, self._cached_h)

    def shape(self) -> QPainterPath:
        """Nothing: the tag takes no click, like every label of the plan
        (``PlanLabelItem``). Where it is painted it lies on its bed, which
        takes the click; where the pass leaves it out it reaches past a bed
        too small for it and must not cover the plan there."""
        return QPainterPath()

    def paint(
        self,
        painter: QPainter,
        option: "QStyleOptionGraphicsItem",  # noqa: ARG002
        widget: "QWidget | None" = None,  # noqa: ARG002
    ) -> None:
        # In a CanvasScene the label pass paints it, above the plants (#836).
        if getattr(self.scene(), "paints_plan_labels", False):
            return
        self.paint_badge(painter)

    def paint_badge(self, painter: QPainter) -> None:
        """Draw the tag in its own (pixel) coordinates."""
        if not self._lines:
            return
        rect = self.boundingRect()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(self._BG)
        painter.setPen(Qt.PenStyle.NoPen)
        radius = self._RADIUS * self._line_h
        painter.drawRoundedRect(rect, radius, radius)
        regular, bold = self._paint_fonts()
        padding = self._PADDING * self._line_h
        x = rect.left() + padding
        y = rect.top() + padding + self._ascent
        for text, is_current, is_overflow in self._rendered_rows():
            painter.setFont(bold if is_current else regular)
            if is_overflow:
                colour = self._COLOR_OVERFLOW
            elif is_current:
                colour = self._COLOR_CURRENT
            else:
                colour = self._COLOR_FUTURE
            painter.setPen(QPen(colour))
            painter.drawText(QPointF(x, y), text)
            y += self._line_h * (1.0 + self._ROW_GAP)
        painter.restore()

    def paint_indicator(self, painter: QPainter) -> None:
        """A crop-following arrow when the full upright tag has no room."""
        # The retained placement maps the full tag bounds onto a square. Paint
        # in device coordinates so even a very long crop name cannot squash
        # the arrow's stroke or its aspect ratio.
        rect = painter.worldTransform().mapRect(self.boundingRect())
        painter.save()
        painter.resetTransform()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._BG)
        painter.drawRoundedRect(rect, rect.height() * 0.2, rect.height() * 0.2)
        pen = QPen(self._COLOR_CURRENT, rect.height() * 0.12)
        painter.setPen(pen)
        mid = rect.center()
        left = QPointF(rect.left() + rect.width() * 0.2, mid.y())
        right = QPointF(rect.right() - rect.width() * 0.2, mid.y())
        painter.drawLine(left, right)
        painter.drawLine(right, QPointF(right.x() - rect.width() * 0.2,
                                       mid.y() - rect.height() * 0.25))
        painter.drawLine(right, QPointF(right.x() - rect.width() * 0.2,
                                       mid.y() + rect.height() * 0.25))
        painter.restore()

    def paint_signature(self) -> tuple[str, tuple[tuple[str, bool, bool], ...]]:
        """The bounded rows actually painted, including translated overflow text."""
        return self._font.key(), tuple(self._rendered_rows())


# ── Performance: Caching and Level of Detail (LOD, issue #409) ──────


def enable_device_coordinate_cache(item: QGraphicsItem) -> None:
    """Enable DeviceCoordinateCache for static items to speed up repaints."""
    item.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)


def disable_cache(item: QGraphicsItem) -> None:
    """Disable caching (NoCache) on this item."""
    item.setCacheMode(QGraphicsItem.CacheMode.NoCache)


def is_interactive_paint(item: object, widget: QWidget | None) -> bool:
    """Whether a paint call is the live canvas painting, not an offscreen render.

    "Interactive" is NOT ``widget is not None``: Qt passes ``widget = 0`` for
    every **cached** paint, and every unselected canvas item is
    ``DeviceCoordinateCache``, so a widget test is never true for the paints the
    user's canvas actually runs. The discriminator is the item's **cache mode** —
    every export, report, print and agent render path disables caches first, so
    those stay full detail, while the cached canvas degrades.

    The predicate classifies *which paint is this*; it never decides how much
    detail to draw. It serves the #472 polygon paint bound and the #450
    styled-path viewport clip. There is no general level-of-detail pass any
    more: the #409 low-zoom flat fill was removed in #503, measured to buy
    nothing.

    The ``widget is not None`` half stays as robustness for a cache-disabled item
    painted by a real widget; ``TestIsInteractivePaint`` pins both halves. The
    full reachability history — this idiom shipped wrong twice — is in
    ``docs/11-risks-and-technical-debt/`` PF-CAN-20, not here.

    A capped whole-scene thumbnail keeps cache modes but is explicitly not
    interactive. A polyline separately applies its outline bound to thumbnails;
    a polygon retains its previous full-detail thumbnail fill (#847, #848).
    """
    from .path_style_paint import current_render_walk_cap

    # A small whole-scene render retains device cache modes (#847). Those
    # modes no longer identify its consumer: a long polygon must still keep
    # its filled thumbnail, rather than use the canvas-only outline.
    if current_render_walk_cap() is not None:
        return False
    return widget is not None or (
        isinstance(item, QGraphicsItem)
        and item.cacheMode() != QGraphicsItem.CacheMode.NoCache
    )


def handle_selection_change_for_cache(
    item: QGraphicsItem, change: QGraphicsItem.GraphicsItemChange, value: Any
) -> None:
    """Toggle DeviceCoordinateCache on/off based on selection state.

    Selected items disable cache so that selection handles, rotation,
    and live interactions do not exhibit caching artifacts or handle ghosting.
    Deselected items re-enable DeviceCoordinateCache for fast repaints.
    """
    if change in (
        QGraphicsItem.GraphicsItemChange.ItemSelectedChange,
        QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged,
    ):
        if value:
            disable_cache(item)
        else:
            enable_device_coordinate_cache(item)


# ── The plan revision (ADR-060 decision 5; ``CanvasScene.note_plan_changed``) ──

_CHANGE = QGraphicsItem.GraphicsItemChange
#: What Qt tells an item AFTER the fact, and what makes it a different plan: where it
#: is, how it is turned and scaled, whether it is shown, how it is stacked, whose child
#: it is. (Position and transform notices need ``ItemSendsGeometryChanges``, which
#: every garden item sets.) A selection, a hover, a flag, an opacity are not here: they
#: repaint the canvas and leave the plan as it was.
_OVERLAY_TRANSFORM_CHANGES = frozenset({
    _CHANGE.ItemPositionHasChanged,
    _CHANGE.ItemTransformHasChanged,
    _CHANGE.ItemRotationHasChanged,
    _CHANGE.ItemScaleHasChanged,
    _CHANGE.ItemTransformOriginPointHasChanged,
    _CHANGE.ItemZValueHasChanged,
    _CHANGE.ItemParentHasChanged,
})
PLAN_CHANGES = _OVERLAY_TRANSFORM_CHANGES | {_CHANGE.ItemVisibleHasChanged}
#: Where an item keeps, between Qt's two visibility notices, whether it WAS visible.
_VISIBLE_BEFORE = "_plan_visible_before_change"


def note_plan_changed(scene: Any) -> None:
    """Tell ``scene`` that its plan changed — if it is a scene that keeps a plan
    revision (a plain ``QGraphicsScene``, or none at all, is told nothing)."""
    note = getattr(scene, "note_plan_changed", None)
    if note is not None:
        note()


def announce_plan_change(
    item: QGraphicsItem, change: QGraphicsItem.GraphicsItemChange, value: Any
) -> None:
    """Move the scene's plan revision when ``change`` changed the plan.

    An item that enters or leaves a scene is announced from ``ItemSceneChange`` —
    the one notice in which Qt still knows BOTH scenes (``item.scene()`` is the old
    one, ``value`` the new): each is told. Qt sends no notice for an item it
    destroys with its scene; ``CanvasScene.clear()`` announces that itself.

    "Shown" needs a second look. One turn of the event loop after an item was
    added, Qt POLISHES it and tells it ``ItemVisibleChange`` / ``ItemVisibleHasChanged``
    (true) although it was visible all along (``QGraphicsScene``'s ``_q_polishItems``)
    — measured: every added item cost a second whole-plan pass, a turn late. Only the
    pre-change notice can still say what the item WAS, so it is remembered there and
    a "change" to what it was already is not announced.
    """
    if change == _CHANGE.ItemVisibleChange:
        vars(item)[_VISIBLE_BEFORE] = item.isVisible()
        return
    if change == _CHANGE.ItemVisibleHasChanged:
        before = vars(item).pop(_VISIBLE_BEFORE, None)
        if before is bool(value):
            return  # Qt's polish: shown, and it was
        if getattr(item.scene(), "_applying_timeline_visibility", False):
            return  # presence follows the clock; no plan content was edited
    if change in PLAN_CHANGES:
        note_plan_changed(item.scene())
    elif change == _CHANGE.ItemSceneChange:
        note_plan_changed(item.scene())
        note_plan_changed(value)


def handle_item_change(
    item: QGraphicsItem, change: QGraphicsItem.GraphicsItemChange, value: Any
) -> None:
    """THE hook every garden item's ``itemChange`` calls first, with what Qt gave it.

    Two things no item may forget, in one place so that a new item type cannot
    forget one of them: the paint cache follows the selection, and the scene's plan
    revision moves when the plan changed (pinned by a census of ``ui/canvas/items``).
    """
    handle_selection_change_for_cache(item, change, value)
    announce_plan_change(item, change, value)
    if change in _OVERLAY_TRANSFORM_CHANGES:
        refresh = getattr(item.scene(), "refresh_ground_overlays", None)
        if refresh is not None:
            refresh(item)


_log = logging.getLogger(__name__)


class PositionLockMixin:
    """Shared FIXED constraint actions and derived badge for every canvas item."""

    # ── FIXED constraint lock (issue #552) ──────────────────────────

    def is_position_locked(self) -> bool:
        """Return True when this item carries a FIXED constraint."""
        try:
            from open_garden_planner.ui.canvas.items.resize_handle import (
                _is_item_fixed,
            )

            return bool(_is_item_fixed(self))  # type: ignore[arg-type]
        except Exception:
            return False

    def refresh_lock_badge(self) -> None:
        """Show or hide the padlock badge for a FIXED constraint.

        The badge is a child ``QGraphicsSimpleTextItem`` with
        ``ItemIgnoresTransformations`` so it stays upright in the Y-flipped
        canvas frame. Positioned at the item's top-left in scene coordinates.
        """
        try:
            from PyQt6.QtWidgets import QGraphicsItem

            locked = self.is_position_locked()
            badge = getattr(self, "_lock_badge_item", None)
            if not locked:
                if badge is not None:
                    with contextlib.suppress(Exception):
                        # Remove scene ownership before detaching the child;
                        # hiding alone retains one badge per lock cycle.
                        with contextlib.suppress(Exception):
                            badge.setVisible(False)
                        scene = badge.scene()
                        if scene is not None:
                            scene.removeItem(badge)
                        badge.setParentItem(None)
                    self._lock_badge_item = None
                    if hasattr(self, "update"):
                        self.update()
                return
            if badge is None:
                badge = LockBadgeItem("🔒", self)  # type: ignore[call-overload]
                with contextlib.suppress(Exception):
                    badge.setFlag(
                        QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations
                    )
                with contextlib.suppress(Exception):
                    badge.setZValue(60)
                self._lock_badge_item = badge
            with contextlib.suppress(Exception):
                rect = self.boundingRect()  # type: ignore[attr-defined]
                badge.setPos(rect.topLeft())
            with contextlib.suppress(Exception):
                badge.setVisible(True)
                if hasattr(self, "update"):
                    self.update()
        except Exception:
            pass

    def build_lock_context_menu(self, menu: "QMenu") -> Any:
        """Add Lock/Unlock position entry; returns the created action or None."""
        try:
            from PyQt6.QtWidgets import QGraphicsItem as _QGI

            # The entry runs the same operations as the agent's tools (#819).
            if self.is_position_locked():
                action = bind_action(
                    QCoreApplication.translate("GardenItem", "Unlock position"),
                    op="unlock_object_position",
                    parent=menu,
                )
            else:
                action = bind_action(
                    QCoreApplication.translate("GardenItem", "Lock position"),
                    op="lock_object_position",
                    parent=menu,
                )
            menu.addAction(action)
            try:
                scene = self.scene() if isinstance(self, _QGI) else None
                locked_layer = False
                if scene is not None and hasattr(scene, "is_layer_locked"):
                    try:
                        layer_id = getattr(self, "layer_id", None)
                        locked_layer = bool(scene.is_layer_locked(layer_id))
                    except Exception:
                        locked_layer = False
                if action is not None:
                    action.setEnabled(not locked_layer)
            except Exception:
                pass
            return action
        except Exception:
            return None

    def dispatch_lock_action(self, action: Any, lock_action: Any) -> bool:
        """Run the Lock/Unlock menu action through the shared operations (#819).

        Lock is ``ui.operations.constraints.lock_item`` (the agent's
        ``lock_object_position`` body), with the view's conflict question around it;
        unlock is ``unlock_object_position``. Each is one undo step.
        """
        if action is None or lock_action is None or action is not lock_action:
            return False
        try:
            scene = getattr(self, "scene", lambda: None)()
            if scene is None or not hasattr(scene, "constraint_graph"):
                return False
            layer_id = getattr(self, "layer_id", None)
            if hasattr(scene, "is_layer_locked") and scene.is_layer_locked(layer_id):
                return True
            views = scene.views()
            view = views[0] if views else None
            item_id = getattr(self, "item_id", None)
            if item_id is None or view is None:
                return False
            from open_garden_planner.ui.operations.constraints import (
                lock_item,
                unlock_object_position,
            )

            if self.is_position_locked():
                refused = view.run_constraint_operation(
                    unlock_object_position, item_id=str(item_id)
                )
            else:
                refused = view.run_constraint_operation(lock_item, item=self)
            if refused is not None:
                # Nothing changed and no step was pushed; never raised out of a menu.
                _log.info("Lock position not changed: %s", refused)
                return True

            with contextlib.suppress(Exception):
                self.refresh_lock_badge()
            # No manual selectionChanged.emit: the lock/unlock command moves
            # the undo stack, whose stack_changed already drives the deferred
            # panel refresh (application.py). Hand-firing a Qt-owned signal
            # would bypass that discipline.
            return True
        except Exception:
            return False


class GardenItemMixin(PositionLockMixin):
    """Mixin providing common functionality for garden items.

    Provides:
        - Unique identifier (UUID)
        - Object type classification
        - Name/label
        - Layer assignment
        - Extensible metadata
        - Painted drop shadows (lightweight, no offscreen buffer)
    """

    # Painted-shadow parameters (scene-coordinate units).
    # Y offset is negative so the shadow appears *below* the item on screen
    # (the view applies a Y-flip).
    SHADOW_OFFSET_X: float = 3.0
    SHADOW_OFFSET_Y: float = -3.0
    SHADOW_COLOR = QColor(0, 0, 0, 40)

    def __init__(
        self,
        object_type: ObjectType | None = None,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        fill_pattern: FillPattern | None = None,
        fill_color: Any = None,  # QColor, but avoiding import
        stroke_color: Any = None,  # QColor, but avoiding import
        stroke_width: float | None = None,
        stroke_style: StrokeStyle | None = None,
        layer_id: uuid.UUID | None = None,
    ) -> None:
        """Initialize the garden item mixin.

        Args:
            object_type: Type of property object (optional)
            name: Optional name/label for the object
            metadata: Optional metadata dictionary
            fill_pattern: Fill pattern (optional, defaults to pattern from object type)
            fill_color: Base fill color (optional, used with patterns)
            stroke_color: Stroke/outline color (optional)
            stroke_width: Stroke/outline width (optional)
            stroke_style: Stroke/outline style (optional)
            layer_id: Layer ID this item belongs to (optional)
        """
        self._item_id = uuid.uuid4()
        self._object_type = object_type
        self._name = name
        self._metadata = metadata or {}
        self._fill_pattern = fill_pattern
        self._fill_color = fill_color  # Store base color for serialization
        # Per-object pattern angle/scale/offset (issue #665). The identity is
        # never serialized, so an old plan loads with no visible change.
        self._fill_transform = FillTransform()
        self._stroke_color = stroke_color
        self._stroke_width = stroke_width
        self._stroke_style = stroke_style
        self._layer_id = layer_id
        self._stack_order: int | None = None  # Sparse rank within layer_id (issue #338)
        self._label_visible = True  # Per-object label visibility
        self._global_labels_visible = True  # Global label visibility (set by scene)
        self._shadows_enabled = True  # Painted shadow on/off
        self._companion_highlight: str | None = None  # "beneficial" | "antagonistic" | None
        self._antagonist_warning: bool = False  # Permanent badge: antagonist nearby
        self._rotation_status: str | None = None  # "good" | "suboptimal" | "violation" | None
        self._parent_bed_id: uuid.UUID | None = None  # Parent bed UUID (plant→bed)
        self._child_item_ids: list[uuid.UUID] = []  # Child plant UUIDs (bed→plants)
        self._spacing_radius_cm: float | None = None  # User-override spacing radius (cm)
        self._frost_protection_needed: bool | None = None  # Per-plant frost override (US-12.2)
        self._spacing_overlap: str | None = None  # "overlap" | "ideal" | None
        # The neighbours an "overlap" plant is too close to: (scene x, scene y, radius cm)
        self._spacing_conflicts: tuple[tuple[float, float, float], ...] = ()
        self._spacing_conflict_place: tuple[float, float] | None = None
        self._soil_mismatch_level: str | None = None  # "warning" | "critical" | None (US-12.10d)
        self._capacity_overrun: bool = False  # Container over capacity badge (US-C3)
        # US-12.8: succession-plan badge state. List of (common_name, is_current)
        # tuples in chronological order; rendered upright via SuccessionBadgeItem.
        self._succession_lines: list[tuple[str, bool]] = []
        self._succession_badge_item: SuccessionBadgeItem | None = None
        self._spacing_circles_visible: bool = True  # Global toggle from scene
        self._grid_enabled: bool = self._metadata.get("grid_enabled", DEFAULT_GRID_ENABLED)
        self._grid_spacing: float = self._metadata.get("grid_spacing", DEFAULT_GRID_SPACING_CM)
        self._grid_visible_in_export: bool = self._metadata.get(
            "grid_visible_in_export", False,
        )
        self._area_label_visible: bool = False
        self._area_label_item: QGraphicsSimpleTextItem | None = None
        self._label_item: QGraphicsSimpleTextItem | None = None
        self._edit_label_item: QGraphicsTextItem | None = None
        self._label_edit_start_time: float = 0.0
        self._lock_badge_item: QGraphicsSimpleTextItem | None = None

    def normalize_context_menu_selection(self) -> None:
        """Make an unselected right-clicked item the selection (issue #674).

        A menu built from ``scene.selectedItems()`` must describe what the user
        is about to act on. Five shapes cleared and selected themselves before
        this helper existed; the other item types did not, so right-clicking an
        unselected object beside a selected group could offer Group for a
        selection the user never picked. Every item menu now calls this first.
        """
        if not isinstance(self, QGraphicsItem):
            return
        from .group_menu import normalize_context_menu_selection

        normalize_context_menu_selection(self)

    def build_group_context_menu(self, menu: "QMenu") -> Any:
        """Add Group / Ungroup for the current selection (issue #674)."""
        from .group_menu import GroupMenuActions, build_group_context_menu

        if not isinstance(self, QGraphicsItem):
            return GroupMenuActions()
        return build_group_context_menu(menu, self)

    def dispatch_group_action(self, action: Any, actions: Any) -> bool:
        """Run a Group/Ungroup entry on the whole selection via the view."""
        if action is None or actions is None:
            return False
        scene = self.scene() if isinstance(self, QGraphicsItem) else None
        return bool(actions.dispatch(action, scene))

    # ── Performance: Caching and Level of Detail (LOD, issue #409) ──────

    def enable_device_coordinate_cache(self) -> None:
        """Enable DeviceCoordinateCache for static items to speed up repaints."""
        if isinstance(self, QGraphicsItem):
            enable_device_coordinate_cache(self)

    def disable_cache(self) -> None:
        """Disable caching (NoCache) on this item."""
        if isinstance(self, QGraphicsItem):
            disable_cache(self)

    def handle_selection_change_for_cache(
        self, change: QGraphicsItem.GraphicsItemChange, value: Any
    ) -> None:
        """Toggle DeviceCoordinateCache on/off based on selection state.

        Selected items disable cache so that selection handles, rotation,
        and live interactions do not exhibit caching artifacts or handle ghosting.
        Deselected items re-enable DeviceCoordinateCache for fast repaints.
        """
        if isinstance(self, QGraphicsItem):
            handle_selection_change_for_cache(self, change, value)

    def handle_item_change(
        self, change: QGraphicsItem.GraphicsItemChange, value: Any
    ) -> None:
        """What every garden item's ``itemChange`` does first (module function
        ``handle_item_change``): the paint cache follows the selection, and the
        scene's plan revision moves when the plan changed."""
        if isinstance(self, QGraphicsItem):
            handle_item_change(self, change, value)

    @property
    def item_id(self) -> uuid.UUID:
        """Unique identifier for this item."""
        return self._item_id

    @property
    def item_id_str(self) -> str:
        """String representation of item ID."""
        return str(self._item_id)

    @property
    def object_type(self) -> ObjectType | None:
        """Type of property object."""
        return self._object_type

    @object_type.setter
    def object_type(self, value: ObjectType | None) -> None:
        """Set the object type.

        What an object IS decides whether it stands on the plan or is ground
        under the grid (``canvas_scene.on_ground``), so the scene is told that
        what it keeps for painting is stale. Not a plan change of its own: the
        command that changes a type announces that (ADR-060).
        """
        self._object_type = value
        if isinstance(self, QGraphicsItem):
            note_label_changed(self)

    @property
    def name(self) -> str:
        """Name/label of the object."""
        return self._name

    @name.setter
    def name(self, value: str) -> None:
        """Set the name/label."""
        self._name = value
        self._update_label()

    @property
    def metadata(self) -> dict[str, Any]:
        """Extensible metadata dictionary."""
        return self._metadata

    @property
    def fill_pattern(self) -> FillPattern | None:
        """Fill pattern for this item."""
        return self._fill_pattern

    @fill_pattern.setter
    def fill_pattern(self, value: FillPattern | None) -> None:
        """Set the fill pattern."""
        self._fill_pattern = value

    @property
    def fill_transform(self) -> FillTransform:
        """The pattern's angle/scale/offset (issue #665); identity by default."""
        return self._fill_transform

    @fill_transform.setter
    def fill_transform(self, value: FillTransform | None) -> None:
        self._fill_transform = value if value is not None else FillTransform()

    @property
    def fill_color(self) -> Any | None:  # QColor, but avoiding import
        """Base fill color for this item."""
        return self._fill_color

    @fill_color.setter
    def fill_color(self, value: Any) -> None:  # QColor, but avoiding import
        """Set the base fill color."""
        self._fill_color = value

    @property
    def stroke_color(self) -> Any | None:  # QColor, but avoiding import
        """Stroke/outline color for this item."""
        return self._stroke_color

    @stroke_color.setter
    def stroke_color(self, value: Any) -> None:  # QColor, but avoiding import
        """Set the stroke/outline color."""
        self._stroke_color = value

    @property
    def stroke_width(self) -> float | None:
        """Stroke/outline width for this item."""
        return self._stroke_width

    @stroke_width.setter
    def stroke_width(self, value: float) -> None:
        """Set the stroke/outline width."""
        self._stroke_width = value

    @property
    def stroke_style(self) -> StrokeStyle | None:
        """Stroke/outline style for this item."""
        return self._stroke_style

    @stroke_style.setter
    def stroke_style(self, value: StrokeStyle | None) -> None:
        """Set the stroke/outline style."""
        self._stroke_style = value

    @property
    def paints_sprite(self) -> bool:
        """Whether the item's picture is a sprite and not its brush and pen.

        False here; a furniture rectangle and a plant or furniture circle say
        True. Such an item's pen says nothing about what is painted, so
        ``core.item_look`` neither writes its stroke attributes from the pen
        nor holds the two against each other.
        """
        return False

    @property
    def layer_id(self) -> uuid.UUID | None:
        """Layer ID this item belongs to."""
        return self._layer_id

    @layer_id.setter
    def layer_id(self, value: uuid.UUID | None) -> None:
        """Set the layer ID."""
        self._layer_id = value

    @property
    def stack_order(self) -> int | None:
        """Sparse sort-key rank within this item's layer (issue #338).

        ``None`` means "not yet ranked" — the scene derives its z-value from
        the normalized position and treats an unranked item as sorting to
        the top of its layer's band. Only ``CanvasScene.addItem`` (for a
        never-ranked item), ``MoveToLayerCommand``, ``ArrangeItemsCommand``,
        and the post-load renumber (``CanvasScene._end_suspend_z_refresh``
        with ``renumber=True``, used by ``ProjectManager.load``) write this
        value; every other code path only reads it.
        """
        return self._stack_order

    @stack_order.setter
    def stack_order(self, value: int | None) -> None:
        """Set the sparse rank. See :attr:`stack_order` for who may call this."""
        self._stack_order = value

    @property
    def shadows_enabled(self) -> bool:
        """Whether painted shadow is enabled for this item."""
        return self._shadows_enabled

    @shadows_enabled.setter
    def shadows_enabled(self, value: bool) -> None:
        """Toggle painted shadow and trigger geometry/repaint update."""
        if value == self._shadows_enabled:
            return
        self._shadows_enabled = value
        if hasattr(self, 'prepareGeometryChange'):
            self.prepareGeometryChange()
        if hasattr(self, 'update'):
            self.update()

    def grid_cover_path(self) -> "QPainterPath":
        """The part of the plan this object covers, in item coordinates.

        The canvas grid is not drawn over it (``CanvasView._draw_grid``) and
        the hours on the sun map's contours keep clear of it. Both FILL this
        path, so it is bounded like the item's own picture: an outline above
        the paint bound of #472 answers with an empty path
        (``PolygonItem.grid_cover_path``, ``PolylineItem.grid_cover_path``).
        """
        return self.shape()  # type: ignore[attr-defined,no-any-return]

    def paint_ground_overlays(self, painter: QPainter) -> None:
        """Paint the sun-study overlays on this surface when it is drawn above
        them (#1031).

        A ground surface normally sits below the shadow and sun-map overlays
        (``canvas_scene.GROUND_Z_RANGE``). A group paints in one z slot, so a
        surface grouped with a solid sits above them; it then paints them on
        itself, clipped to its cover, in its own paint — exactly on the soil,
        under whatever stands on it. A surface still below them does nothing.
        """
        scene = self.scene()  # type: ignore[attr-defined]
        paint = getattr(scene, "paint_ground_overlays", None)
        if paint is not None:
            paint(self, painter)

    def has_diagnostic_decoration(self) -> bool:
        """Whether a diagnostic flag that this item paints is set right now."""
        return bool(
            self._spacing_overlap is not None
            or self._companion_highlight is not None
            or self._antagonist_warning
            or self._rotation_status is not None
            or self._soil_mismatch_level is not None
            or self._capacity_overrun
        )

    def _diagnostics_painted(self) -> bool:
        """Whether this item may paint its diagnostic decorations.

        False while the scene has them switched off for a picture of the plan
        (``CanvasScene.set_diagnostic_overlays_visible``). An item outside a
        ``CanvasScene`` paints them as before.
        """
        scene = self.scene() if hasattr(self, "scene") else None
        return bool(getattr(scene, "diagnostic_overlays_visible", True))

    @property
    def companion_highlight(self) -> str | None:
        """Current companion highlight type: 'beneficial', 'antagonistic', or None."""
        return self._companion_highlight

    @property
    def antagonist_warning(self) -> bool:
        """Whether this plant has an antagonist neighbour within the companion radius."""
        return self._antagonist_warning

    def set_antagonist_warning(self, has_warning: bool) -> None:
        """Show or hide the permanent antagonist warning badge.

        Args:
            has_warning: True to show a warning triangle; False to hide it.
        """
        if self._antagonist_warning == has_warning:
            return
        self._antagonist_warning = has_warning
        if hasattr(self, 'prepareGeometryChange'):
            self.prepareGeometryChange()
        if hasattr(self, 'update'):
            self.update()

    @property
    def capacity_overrun(self) -> bool:
        """Whether this container's plants overflow its footprint (US-C3)."""
        return self._capacity_overrun

    def set_capacity_overrun(self, overrun: bool) -> None:
        """Show or hide the container capacity-overrun badge.

        Args:
            overrun: True when the combined plant footprint exceeds the
                container footprint; draws a warning badge.
        """
        if self._capacity_overrun == overrun:
            return
        self._capacity_overrun = overrun
        # The badge paints strictly inside boundingRect() (inset top-left), so a
        # repaint suffices — no geometry invalidation needed (unlike the
        # antagonist badge, which can extend the bounds).
        if hasattr(self, 'update'):
            self.update()

    def set_companion_highlight(self, highlight_type: str | None) -> None:
        """Set or clear the companion planting highlight for this item.

        Args:
            highlight_type: "beneficial", "antagonistic", or None to clear.
        """
        if self._companion_highlight == highlight_type:
            return
        self._companion_highlight = highlight_type
        if hasattr(self, 'prepareGeometryChange'):
            self.prepareGeometryChange()
        if hasattr(self, 'update'):
            self.update()

    @property
    def soil_mismatch_level(self) -> str | None:
        """Current soil/pH mismatch level: 'warning', 'critical', or None (US-12.10d).

        Read-only accessor for the runtime flag drawn by
        :meth:`_draw_soil_mismatch_border`; consumed by the Agent API's
        ``get_diagnostics`` to report the same warning the canvas shows.
        """
        return self._soil_mismatch_level

    @property
    def rotation_status(self) -> str | None:
        """Current crop rotation status: 'good', 'suboptimal', 'violation', or None."""
        return self._rotation_status

    def set_rotation_status(self, status: str | None) -> None:
        """Set or clear the crop rotation status indicator for this item.

        Args:
            status: "good", "suboptimal", "violation", or None to clear.
        """
        if self._rotation_status == status:
            return
        self._rotation_status = status
        if hasattr(self, 'prepareGeometryChange'):
            self.prepareGeometryChange()
        if hasattr(self, 'update'):
            self.update()

    def set_succession_indicator(
        self, lines: list[tuple[str, bool]] | None
    ) -> None:
        """Set the succession-planting badge content (US-12.8).

        Args:
            lines: List of ``(common_name, is_current)`` tuples in chronological
                order. ``None`` or empty list clears the badge.

        The badge is a child ``SuccessionBadgeItem`` with
        ``ItemIgnoresTransformations``; in a ``CanvasScene`` the label pass
        paints it, above the plants of the bed (#836).
        """
        new_lines = list(lines) if lines else []
        if new_lines == self._succession_lines:
            return
        self._succession_lines = new_lines
        if not new_lines:
            if self._succession_badge_item is not None:
                self._succession_badge_item.setVisible(False)
            return
        badge = self._ensure_succession_badge_item()
        if badge is None:
            return
        badge.set_lines(new_lines)
        badge.setVisible(True)
        self._position_succession_badge()

    def _ensure_succession_badge_item(self) -> "SuccessionBadgeItem | None":
        """Lazily create the badge child graphics item."""
        if self._succession_badge_item is not None:
            return self._succession_badge_item
        if not isinstance(self, QGraphicsItem):
            return None
        self._succession_badge_item = SuccessionBadgeItem(self)
        return self._succession_badge_item

    def _position_succession_badge(self) -> None:
        """Anchor the badge at the visual bottom-left corner of the bed's outline.

        The view applies ``scale(zoom, -zoom)`` so smaller scene-Y maps to a
        higher screen-Y (visual bottom). Anchoring at the outline's ``top()``
        therefore puts the badge at the visual bottom; its own bounding rect
        extends up and into the bed, a margin of its own (in pixels) away from
        the corner. The outline, not ``boundingRect()`` — that also holds the
        drop shadow (PF-CAN-51). Called with ``_position_label`` on every
        change of the outline: until #836 the badge stayed where the corner had
        been when the plan was set.
        """
        if self._succession_badge_item is None or not hasattr(self, "boundingRect"):
            return
        from .handle_geometry import selection_frame_rect

        frame = selection_frame_rect(self)  # type: ignore[arg-type]
        self._succession_badge_item.setPos(frame.left(), frame.top())

    def build_bed_context_menu(
        self,
        menu: "QMenu",
        *,
        grid_enabled: bool,
        supports_grid: bool = True,
        supports_soil: bool = True,
    ) -> BedMenuActions:
        """Add the standard plant-parent menu items to ``menu``.

        Single source of truth for the bed-style actions across all shape items.
        Callers must guard with ``is_plant_parent_type(self.object_type)``. Pass
        ``supports_grid=False`` for round/vertical shapes and
        ``supports_soil=False`` for non-soil parents (the trellis, US-C3b) — the
        latter omits the soil-test action while keeping pest/harvest/succession,
        which are meaningful for climbing crops. The returned ``BedMenuActions``
        is then passed to ``dispatch_bed_action`` after ``menu.exec()`` to
        dispatch whichever action the user picked.
        """
        actions = BedMenuActions()
        menu.addSeparator()
        if supports_grid:
            label = (
                QCoreApplication.translate("BedActions", "Hide Grid")
                if grid_enabled
                else QCoreApplication.translate("BedActions", "Show Grid")
            )
            grid_action = bind_action(label, op="set_object_properties", parent=menu)
            menu.addAction(grid_action)
            actions.toggle_grid = grid_action
        if supports_soil:
            # The dialog's answer is recorded by record_soil_test's body (add_soil_record).
            soil_action = bind_action(
                QCoreApplication.translate("BedActions", "Add soil test…"),
                op="record_soil_test", parent=menu,
            )
            menu.addAction(soil_action)
            actions.add_soil_test = soil_action
        pest_action = bind_action(
            QCoreApplication.translate("BedActions", "Log Pest/Disease…"),
            op="add_pest_log", parent=menu,
        )
        menu.addAction(pest_action)
        actions.log_pest_disease = pest_action
        harvest_action = bind_action(
            QCoreApplication.translate("BedActions", "Log Harvest…"),
            op="add_harvest_record", parent=menu,
        )
        menu.addAction(harvest_action)
        actions.log_harvest = harvest_action
        # The dialog's answer is the set_succession_plan operation's (the app's handler).
        succession_action = bind_action(
            QCoreApplication.translate("BedActions", "Plan Succession…"),
            op="set_succession_plan", parent=menu,
        )
        menu.addAction(succession_action)
        actions.plan_succession = succession_action
        return actions

    def dispatch_bed_action(
        self, action: QAction | None, actions: BedMenuActions
    ) -> bool:
        """Handle a bed-specific menu action; return True if it was handled.

        Shape items call this after ``menu.exec()`` to route bed actions to
        the canvas view. Returns ``False`` for non-bed actions so the caller
        can continue its own elif chain.
        """
        if action is None:
            return False
        scene = getattr(self, "scene", lambda: None)()
        if scene is None:
            return False
        if action is actions.toggle_grid and actions.toggle_grid is not None:
            # one undo step: the agent's set_object_properties (#816, #826)
            from open_garden_planner.ui.operations.properties import edit_item_properties

            edit_item_properties(None, self, {"grid_enabled": not self._grid_enabled})
            scene.selectionChanged.emit()
            return True
        views = scene.views()
        if not views:
            return False
        view = views[0]
        if action is actions.add_soil_test and actions.add_soil_test is not None:
            if hasattr(view, "request_soil_test"):
                view.request_soil_test(str(self.item_id), self.name)
            return True
        if action is actions.log_pest_disease and actions.log_pest_disease is not None:
            if hasattr(view, "request_pest_log"):
                view.request_pest_log(str(self.item_id), self.name)
            return True
        if action is actions.log_harvest and actions.log_harvest is not None:
            if hasattr(view, "request_harvest_log"):
                view.request_harvest_log(str(self.item_id), self.name)
            return True
        if action is actions.plan_succession and actions.plan_succession is not None:
            if hasattr(view, "request_succession_plan"):
                view.request_succession_plan(str(self.item_id), self.name)
            return True
        return False

    @property
    def spacing_radius_cm(self) -> float | None:
        """User-override spacing radius in cm, or None for automatic."""
        return self._spacing_radius_cm

    @spacing_radius_cm.setter
    def spacing_radius_cm(self, value: float | None) -> None:
        """Set the user-override spacing radius."""
        self._spacing_radius_cm = value
        if hasattr(self, 'prepareGeometryChange'):
            self.prepareGeometryChange()
        if hasattr(self, 'update'):
            self.update()

    @property
    def frost_protection_needed(self) -> bool | None:
        """Per-plant frost protection override, or None to use DB default."""
        return self._frost_protection_needed

    @frost_protection_needed.setter
    def frost_protection_needed(self, value: bool | None) -> None:
        """Set per-plant frost protection override."""
        self._frost_protection_needed = value

    @property
    def spacing_overlap(self) -> str | None:
        """Current spacing overlap status: 'overlap', 'ideal', or None."""
        return self._spacing_overlap

    @property
    def spacing_conflicts(self) -> tuple[tuple[float, float, float], ...]:
        """The neighbours this plant is too close to: ``(scene_x, scene_y, radius_cm)``."""
        return self._spacing_conflicts

    def set_spacing_overlap(
        self,
        overlap_type: str | None,
        conflicts: "Iterable[tuple[float, float, float]]" = (),
    ) -> None:
        """Set or clear the spacing overlap indicator.

        Args:
            overlap_type: "overlap", "ideal", or None to clear.
            conflicts: For "overlap", the spacing circle of every neighbour
                this plant is too close to, as ``(scene_x, scene_y,
                radius_cm)``. The ring is drawn only where it lies inside one
                of them (#786), so the mark sits on the crowded spot.
        """
        conflicts = tuple(sorted(conflicts)) if overlap_type == "overlap" else ()
        # Where the arcs sit depends on where this plant stands too, and a
        # cached item is not repainted by a move: the place is part of the key.
        place: tuple[float, float] | None = None
        if conflicts and hasattr(self, "rect") and hasattr(self, "mapToScene"):
            centre = self.mapToScene(self.rect().center())
            place = (centre.x(), centre.y())
        if (
            self._spacing_overlap == overlap_type
            and self._spacing_conflicts == conflicts
            and self._spacing_conflict_place == place
        ):
            return
        self._spacing_overlap = overlap_type
        self._spacing_conflicts = conflicts
        self._spacing_conflict_place = place
        self._refresh_spacing_cache_mode()
        if hasattr(self, 'prepareGeometryChange'):
            self.prepareGeometryChange()
        if hasattr(self, 'update'):
            self.update()

    @property
    def spacing_circles_visible(self) -> bool:
        """Whether spacing circles are globally visible."""
        return self._spacing_circles_visible

    @spacing_circles_visible.setter
    def spacing_circles_visible(self, value: bool) -> None:
        """Set global spacing circle visibility."""
        if self._spacing_circles_visible == value:
            return
        self._spacing_circles_visible = value
        self._refresh_spacing_cache_mode()
        if hasattr(self, 'prepareGeometryChange'):
            self.prepareGeometryChange()
        if hasattr(self, 'update'):
            self.update()

    def _refresh_spacing_cache_mode(self) -> None:
        if (isinstance(self, QGraphicsItem) and not self.isSelected()
                and hasattr(self, "_needs_live_spacing_paint")):
            enable_device_coordinate_cache(self)

    def effective_spacing_radius(self) -> float | None:
        """Return the spacing radius in cm, or None if no data available.

        Priority: user override > target_spread_cm/2 (pruning cap) > max_spread_cm/2
        from plant database. Returns None when no real spacing data exists (no circle drawn).

        Delegates to the single sizing resolver (``core.plant_sizing``) so the
        precedence lives in one place (#218, #1309).
        """
        from open_garden_planner.core.plant_sizing import sizing_for_item

        return sizing_for_item(self).effective_spacing_radius_cm

    # ── Grid overlay properties ──────────────────────────────────

    @property
    def grid_enabled(self) -> bool:
        """Whether the interior grid overlay is shown."""
        return self._grid_enabled

    @grid_enabled.setter
    def grid_enabled(self, value: bool) -> None:
        if self._grid_enabled == value:
            return
        self._grid_enabled = value
        self._metadata["grid_enabled"] = value
        if hasattr(self, "update"):
            self.update()

    @property
    def grid_spacing(self) -> float:
        """Grid cell size in cm."""
        return self._grid_spacing

    @grid_spacing.setter
    def grid_spacing(self, value: float) -> None:
        if self._grid_spacing == value:
            return
        self._grid_spacing = max(1.0, value)
        self._metadata["grid_spacing"] = self._grid_spacing
        if hasattr(self, "update"):
            self.update()

    @property
    def grid_visible_in_export(self) -> bool:
        """Whether the grid appears in PDF / image exports."""
        return self._grid_visible_in_export

    @grid_visible_in_export.setter
    def grid_visible_in_export(self, value: bool) -> None:
        self._grid_visible_in_export = value
        self._metadata["grid_visible_in_export"] = value

    # ── Parent-bed relationship ────────────────────────────────

    @property
    def parent_bed_id(self) -> uuid.UUID | None:
        """UUID of the parent bed this item belongs to, or None."""
        return self._parent_bed_id

    @parent_bed_id.setter
    def parent_bed_id(self, value: uuid.UUID | None) -> None:
        """Set the parent bed UUID."""
        self._parent_bed_id = value

    @property
    def child_item_ids(self) -> list[uuid.UUID]:
        """List of child item UUIDs (copy)."""
        return list(self._child_item_ids)

    @property
    def has_children(self) -> bool:
        """Whether this item has any child items."""
        return bool(self._child_item_ids)

    def add_child_id(self, child_id: uuid.UUID) -> None:
        """Add a child item UUID if not already present."""
        if child_id not in self._child_item_ids:
            self._child_item_ids.append(child_id)

    def remove_child_id(self, child_id: uuid.UUID) -> None:
        """Remove a child item UUID (no error if absent)."""
        with contextlib.suppress(ValueError):
            self._child_item_ids.remove(child_id)

    def _shadow_margin(self) -> float:
        """Extra margin to add to bounding rect for painted shadow.

        Returns:
            Margin in scene units (0 when shadows are disabled).
        """
        if not self._shadows_enabled:
            return 0.0
        return max(abs(self.SHADOW_OFFSET_X), abs(self.SHADOW_OFFSET_Y))

    @property
    def label_visible(self) -> bool:
        """Whether the label is visible for this object."""
        return self._label_visible

    @label_visible.setter
    def label_visible(self, value: bool) -> None:
        """Set per-object label visibility."""
        self._label_visible = value
        self._update_label()

    def set_metadata(self, key: str, value: Any) -> None:
        """Set a metadata value.

        Args:
            key: Metadata key
            value: Metadata value
        """
        self._metadata[key] = value

    def get_metadata(self, key: str, default: Any = None) -> Any:
        """Get a metadata value.

        Args:
            key: Metadata key
            default: Default value if key not found

        Returns:
            Metadata value or default
        """
        return self._metadata.get(key, default)

    def _get_display_label_text(self) -> str:
        """Get the text that should be displayed in the label.

        Returns:
            The custom name, or empty string if not set
        """
        return self._name

    def _should_show_label(self) -> bool:
        """Determine if the label should be visible.

        Returns:
            True if the label should be shown
        """
        return self._global_labels_visible and self._label_visible

    def _create_label(self) -> None:
        """Create the label text item if it doesn't exist."""
        if self._label_item is None:
            # Create label as a child item
            # TYPE_CHECKING guard to help type checker understand self has QGraphicsItem methods
            if not hasattr(self, 'boundingRect'):
                return

            text = self._get_display_label_text()
            if not text:
                return

            from .halo_text import PlanLabelItem

            # A haloed label, centred on the item and painted above every
            # object by the scene's label pass (#793, ``halo_text``).
            self._label_item = PlanLabelItem(text, self)

            # Configure label appearance
            font = QFont("Arial", 10)
            font.setBold(True)
            self._label_item.setFont(font)
            self._label_item.setBrush(QColor(0, 0, 0))  # Black text

            # Make the label ignore transformations so it stays readable at any zoom
            self._label_item.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations)

            # Position the label
            self._position_label()

    def _remove_label(self) -> None:
        """Remove the label item from the scene and detach it."""
        if self._label_item is not None:
            label = self._label_item
            self._label_item = None
            scene = label.scene()
            if scene is not None:
                scene.removeItem(label)
            label.setParentItem(None)

    def _update_label(self) -> None:
        """Update or create label based on current state."""
        text = self._get_display_label_text()
        should_show = self._should_show_label() and bool(text)

        if should_show:
            if self._label_item is None:
                self._create_label()
            else:
                self._label_item.setText(text)
                self._label_item.show()
                self._position_label()
        else:
            # Hide or remove label
            if self._label_item is not None:
                if not self._should_show_label():
                    # Just hide, don't remove (so it can be shown again)
                    self._label_item.hide()
                else:
                    # No text, remove entirely
                    self._remove_label()
        # Keep area label below updated name label position
        if self._area_label_item is not None:
            self._position_area_label()

    def set_global_labels_visible(self, visible: bool) -> None:
        """Set global label visibility (called by scene toggle).

        Args:
            visible: Whether labels should be globally visible
        """
        self._global_labels_visible = visible
        self._update_label()

    def _label_anchor(self) -> QPointF:
        """Where the item's labels hang: the centre of its own outline.

        The outline, not ``boundingRect()``: a warning badge or a spacing ring
        widens the bounding rect to one side and would drag the label along.
        """
        from .handle_geometry import selection_frame_rect

        return selection_frame_rect(self).center()  # type: ignore[arg-type]

    def _position_label(self) -> None:
        """Hang the label on the centre of the item.

        The label ignores the view's transformations, so its size is in screen
        pixels while this position is in plan units. It therefore centres
        itself on the position (``PlanLabelItem``): an offset of half its size
        applied here, as before #793, was right at one zoom only and put the
        text below and beside the centre at every other.

        Every shape calls this when its outline changed, so the succession
        badge, which hangs on the outline's corner, is placed here too.
        """
        self._position_succession_badge()
        if self._label_item is None:
            return

        # TYPE_CHECKING guard to help type checker
        if not hasattr(self, 'boundingRect'):
            return

        self._label_item.setPos(self._label_anchor())

    def initialize_label(self) -> None:
        """Initialize the label after the item is fully constructed.

        This should be called by subclasses after they complete their initialization.
        """
        if self._should_show_label() and self._get_display_label_text():
            self._create_label()

    # ── Area label ───────────────────────────────────────────────

    @property
    def area_label_visible(self) -> bool:
        """Whether the area label is shown for this item."""
        return self._area_label_visible

    @area_label_visible.setter
    def area_label_visible(self, value: bool) -> None:
        """Toggle the area label and trigger a repaint."""
        self._area_label_visible = value
        self._update_area_label()

    def toggle_area_label(self) -> None:
        """The context menu's Show Area: one undo step (it is saved, #816).

        The agent's ``set_object_properties`` (#826)."""
        from open_garden_planner.ui.operations.properties import edit_item_properties

        edit_item_properties(None, self, {"area_label_visible": not self._area_label_visible})

    def _draw_soil_mismatch_border(self, painter: Any) -> None:
        """Draw 4px amber/red border when a soil-plant mismatch exists (US-12.10d).

        Called from each shape item's paint() after the rotation border.
        Uses self.shape() so it works for rect, polygon, and circle without overrides.
        """
        if self._soil_mismatch_level is None or not self._diagnostics_painted():
            return
        _colors = {
            "warning": QColor(255, 160, 0, 220),  # Amber
            "critical": QColor(210, 40, 40, 220),  # Red
        }
        color = _colors.get(self._soil_mismatch_level)
        if color is None:
            return
        pen = QPen(color)
        pen.setWidthF(4.0)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        painter.save()
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        # Polygon items: stroke the underlying polygon directly. self.shape()
        # for a QGraphicsPolygonItem returns the *stroke envelope*, so drawing
        # it produces an uneven double-line and a thin closing segment
        # (US-12.10/F2.6a follow-up). drawPolygon uses the raw vertex list and
        # produces a uniform stroke on every edge.
        polygon_fn = getattr(self, "polygon", None)
        if callable(polygon_fn):
            poly = polygon_fn()
            if not poly.isEmpty():
                painter.drawPolygon(poly)
                painter.restore()
                return
        # Rect / circle / ellipse: shape() returns a closed outline path.
        painter.drawPath(self.shape())  # type: ignore[attr-defined]
        painter.restore()

    #: Crop-rotation status ink, one source for every bed shape (US-12.10f, #842).
    ROTATION_STATUS_COLORS = {
        "good": QColor(46, 125, 50, 160),        # Green
        "suboptimal": QColor(245, 127, 23, 160),  # Amber
        "violation": QColor(198, 40, 40, 160),    # Red
    }

    def _draw_rotation_status_border(self, painter: Any, path: QPainterPath) -> None:
        """Draw the crop-rotation status as a 4 px inner outline (#842).

        Every bed shape draws the same ink from the same source. *path* is the
        shape's own outline: rectangle and ellipse pass an outline inset by the
        historical 2 cm gap, a polygon passes its raw vertex path (its
        ``shape()`` is the stroke envelope, which would draw an uneven
        double-line).
        """
        if self._rotation_status is None or not self._diagnostics_painted():
            return
        color = self.ROTATION_STATUS_COLORS.get(self._rotation_status)
        if color is None:
            return
        pen = QPen(color)
        pen.setWidthF(4.0)
        pen.setJoinStyle(Qt.PenJoinStyle.BevelJoin)
        painter.save()
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.restore()

    def _draw_capacity_badge(self, painter: Any) -> None:
        """Draw a red warning triangle when a container is over capacity (US-C3).

        Placed at the visual top-left of the geometric outline so it does not collide
        with the antagonist/spacing badges (which sit top-right on plants).
        Reuses the bar+dot "!" convention so no text is drawn (text would render
        upside-down on the Y-flipped canvas, see §8.14).
        """
        if not self._capacity_overrun or not self._diagnostics_painted():
            return
        # Guard against a stale flag after Change Type (CONTAINER → generic):
        # _update_container_capacity only clears the flag for items that are
        # still containers, so gate the actual draw on the live type.
        from open_garden_planner.core.object_types import is_container_type

        if not is_container_type(self.object_type):
            return
        from open_garden_planner.core.item_geometry import selection_frame_rect

        rect = selection_frame_rect(self)  # type: ignore[arg-type]
        s = min(rect.width(), rect.height()) * 0.28
        if s <= 0:
            return
        s = min(s, 18.0)
        h = s * 0.866
        # Visual top-left: small x, large y (positive Y = visually up on the flip).
        cx = rect.left() + s * 0.7
        cy = rect.bottom() - s * 0.7
        triangle = [
            QPointF(cx, cy + h * 0.55),
            QPointF(cx + s * 0.5, cy - h * 0.45),
            QPointF(cx - s * 0.5, cy - h * 0.45),
        ]
        painter.save()
        painter.setBrush(QColor(210, 40, 40, 235))
        warn_pen = QPen(QColor(120, 20, 20, 235))
        warn_pen.setWidthF(s * 0.08)
        painter.setPen(warn_pen)
        painter.drawPolygon(*triangle)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 245))
        bar_w = s * 0.09
        bar_h = s * 0.27
        bar_bot = cy + h * 0.07
        painter.drawRect(QRectF(cx - bar_w / 2, bar_bot, bar_w, bar_h))
        dot_r = bar_w * 0.75
        painter.drawEllipse(QPointF(cx, bar_bot - dot_r * 2.2), dot_r, dot_r)
        painter.restore()

    def _compute_area_cm2(self) -> float | None:
        """Return the area in cm². Override in concrete shape items."""
        return None


    def refresh_measurement_text(self) -> None:
        """Refresh retained labels/handle tooltips without changing plan geometry."""
        self._update_area_label()
        # These mixin hooks move only the existing editing decorations. The
        # polygon/polyline hook also refreshes a dense outline's handle tips.
        for name in ("_update_vertex_handles", "_update_rect_corner_handles", "_update_circle_annotations"):
            refresh = getattr(self, name, None)
            if refresh is not None:
                refresh()

    def _update_area_label(self) -> None:
        """Create, update, or remove the area label child item."""
        if not self._area_label_visible or not hasattr(self, "boundingRect"):
            if self._area_label_item is not None:
                label = self._area_label_item
                self._area_label_item = None
                s = label.scene()
                if s is not None:
                    s.removeItem(label)
                label.setParentItem(None)
            return
        area = self._compute_area_cm2()
        if area is None:
            return
        text = area_text(area)
        if self._area_label_item is None:
            from .halo_text import PlanLabelItem

            self._area_label_item = PlanLabelItem(text, self, rank=1)
            font = QFont("Arial", 8)
            font.setItalic(True)
            self._area_label_item.setFont(font)
            self._area_label_item.setBrush(QColor(60, 60, 60))
            self._area_label_item.setFlag(
                QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations
            )
        else:
            self._area_label_item.setText(text)
        self._position_area_label()

    def _position_area_label(self) -> None:
        """Position area label centred horizontally, just below name label."""
        if self._area_label_item is None or not hasattr(self, "boundingRect"):
            return
        self._area_label_item.setPos(self._label_anchor())
        # Under the name label while that is shown too: the label works out the
        # step itself, in screen pixels like its size (``HaloTextItem.stack_under``).
        stack_under = getattr(self._area_label_item, "stack_under", None)
        if stack_under is not None:
            stack_under(self._label_item)

    def start_label_edit(self) -> None:
        """Start inline editing of the label."""
        # Hide the static label
        if self._label_item is not None:
            self._label_item.hide()

        # Bound the inline editor to the same single-line cap as PlanLabelItem so
        # a hostile/huge object name (e.g. 1M chars) never stalls Qt's text
        # layout (#873). Remember the initial bounded text so an untouched
        # close does not overwrite the full stored self._name.
        from .halo_text import label_text

        initial_text = label_text(self._name)
        self._edit_label_initial_text = initial_text

        # Create editable text item if it doesn't exist
        if self._edit_label_item is None:
            # TYPE_CHECKING guard
            if not hasattr(self, 'boundingRect'):
                return

            # Create a custom QGraphicsTextItem subclass for handling events
            class EditableLabel(QGraphicsTextItem):
                #: The canvas's Esc routing finishes this edit before ending the
                #: active tool (#829). An explicit marker replaces the former
                #: ``hasattr(focus, "toPlainText")`` guess.
                is_inline_text_editor = True

                def __init__(self, text: str, parent: Any) -> None:
                    super().__init__(text, parent)
                    self.parent_item = parent

                def paint(self, painter: Any, option: Any, widget: Any = None) -> None:
                    """Override paint to remove the dashed focus border."""
                    from PyQt6.QtWidgets import QStyle
                    # Remove the focus state to prevent dashed border
                    option.state &= ~QStyle.StateFlag.State_HasFocus
                    super().paint(painter, option, widget)

                def focusOutEvent(self, event: Any) -> None:
                    """Handle focus loss - commit changes."""
                    import time
                    start_time = getattr(self.parent_item, '_label_edit_start_time', 0)
                    guard_ok = self.isVisible() and time.monotonic() - start_time < 0.2
                    super().focusOutEvent(event)
                    parent = self.parent_item
                    if guard_ok:
                        from PyQt6.QtCore import Qt as _Qt
                        from PyQt6.QtCore import QTimer
                        _self = self
                        _parent_ref = parent
                        def _refocus() -> None:
                            if not _self.isVisible():
                                return
                            import time as _t
                            _parent_ref._label_edit_start_time = _t.monotonic()
                            _self.setFocus(_Qt.FocusReason.OtherFocusReason)
                        QTimer.singleShot(0, _refocus)
                        return
                    if hasattr(parent, '_finish_label_edit'):
                        parent._finish_label_edit()

                def keyPressEvent(self, event: Any) -> None:
                    """Handle key presses - Enter/Escape to finish editing."""
                    from PyQt6.QtCore import Qt
                    if event.key() in (
                        declare_key(
                            "GardenItemMixin.start_label_edit.EditableLabel.keyPressEvent",
                            Qt.Key.Key_Return, op="set_object_properties",
                        ),
                        declare_key(
                            "GardenItemMixin.start_label_edit.EditableLabel.keyPressEvent",
                            Qt.Key.Key_Enter, op="set_object_properties",
                        ),
                    ):
                        if hasattr(self.parent_item, '_finish_label_edit'):
                            self.parent_item._finish_label_edit()
                        self.clearFocus()
                        event.accept()
                    elif event.key() == declare_key(
                        "GardenItemMixin.start_label_edit.EditableLabel.keyPressEvent",
                        Qt.Key.Key_Escape,
                        view_only="Cancels the label edit; nothing is written.",
                    ):
                        if hasattr(self.parent_item, '_cancel_label_edit'):
                            self.parent_item._cancel_label_edit()
                        self.clearFocus()
                        event.accept()
                    else:
                        super().keyPressEvent(event)

            self._edit_label_item = EditableLabel(initial_text, self)

            # Configure appearance to match the static label exactly
            font = QFont("Arial", 10)
            font.setBold(True)
            self._edit_label_item.setDefaultTextColor(QColor(0, 0, 0))
            self._edit_label_item.setFont(font)

            # Remove ALL margins and padding to match QGraphicsSimpleTextItem
            from PyQt6.QtGui import QTextFrameFormat
            doc = self._edit_label_item.document()
            doc.setDocumentMargin(0)  # Critical: remove document margins

            frame_format = QTextFrameFormat()
            frame_format.setBorder(0)
            frame_format.setMargin(0)
            frame_format.setPadding(0)
            doc.rootFrame().setFrameFormat(frame_format)

            # Make it editable
            self._edit_label_item.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)

            # Make it ignore transformations like the static label
            self._edit_label_item.setFlag(QGraphicsTextItem.GraphicsItemFlag.ItemIgnoresTransformations)

            # Position it exactly where the static label is
            self._reposition_edit_label()

            # Connect signal to reposition as text changes
            self._edit_label_item.document().contentsChanged.connect(self._reposition_edit_label)
        else:
            self._edit_label_item.setPlainText(initial_text)
            self._edit_label_item.show()

        # Defer focus so Qt finishes processing the triggering mouse event first.
        # Without the timer, the final MouseButtonRelease from the double-click
        # resets the scene's focus item before the editor can accept keystrokes.
        from PyQt6.QtCore import QTimer
        _item = self._edit_label_item
        _parent = self

        def _give_focus() -> None:
            if _item is None:
                return
            import time
            _parent._label_edit_start_time = time.monotonic()
            _item.setFocus(Qt.FocusReason.OtherFocusReason)
            _cursor = _item.textCursor()
            _cursor.select(_cursor.SelectionType.Document)
            _item.setTextCursor(_cursor)

        QTimer.singleShot(0, _give_focus)

    def _reposition_edit_label(self) -> None:
        """Reposition the edit label as text changes size."""
        if self._edit_label_item is None or not hasattr(self, 'boundingRect'):
            return

        # Centred on the item like the static label. The editor ignores the
        # view's transformations too, so the half-size shift is its OWN
        # transform (screen pixels), not part of its position (plan units).
        from PyQt6.QtGui import QTransform

        label_bounds = self._edit_label_item.boundingRect()
        self._edit_label_item.setPos(self._label_anchor())
        self._edit_label_item.setTransform(
            QTransform.fromTranslate(-label_bounds.width() / 2.0, -label_bounds.height() / 2.0)
        )

    def _finish_label_edit(self) -> None:
        """Finish editing the label and save changes."""
        if self._edit_label_item is None or not self._edit_label_item.isVisible():
            return
        raw_text = self._edit_label_item.toPlainText()
        self._edit_label_item.hide()
        initial_text = getattr(self, "_edit_label_initial_text", None)
        if initial_text is not None and raw_text == initial_text:
            # Unchanged inline editor must not overwrite a clipped/multiline name (#873).
            if self._label_item is not None:
                self._label_item.show()
            return
        # one undo step: the agent's set_object_properties (#816, #826)
        from open_garden_planner.ui.operations.properties import edit_item_properties

        edit_item_properties(None, self, {"name": raw_text.strip()})
        if self._label_item is not None:
            self._label_item.show()

    def _cancel_label_edit(self) -> None:
        """Cancel editing the label without saving changes."""
        if self._edit_label_item is None:
            return
        self._edit_label_item.hide()
        if self._label_item is not None:
            self._label_item.show()

    # ------------------------------------------------------------------
    # Layer-assignment helpers (shared by all item context menus)
    # ------------------------------------------------------------------

    def _build_move_to_layer_menu(self, parent_menu: "QMenu") -> "QMenu | None":
        """Append a 'Move to Layer' submenu to *parent_menu* and return it.

        Returns ``None`` when there is only one layer (nothing to move to) or
        when the item has no scene, in which case nothing is added to the menu.
        """
        from PyQt6.QtCore import QCoreApplication
        from PyQt6.QtWidgets import QMenu

        if self.parentItem() is not None:  # type: ignore[attr-defined]
            # A group member stays on its group's layer (#771).
            return None
        scene = self.scene()  # type: ignore[attr-defined]
        if not scene or not hasattr(scene, "layers"):
            return None
        layers = scene.layers
        if len(layers) <= 1:
            return None
        label = QCoreApplication.translate("GardenItemMixin", "Move to Layer")
        layer_menu: QMenu = parent_menu.addMenu(label)
        for layer in layers:
            if layer.id != self._layer_id:
                action = bind_action(layer.name, op="set_objects_layer", parent=layer_menu)
                layer_menu.addAction(action)
                action.setData(layer.id)
        return layer_menu

    def _dispatch_move_to_layer(self, target_layer_id: "uuid.UUID") -> None:
        """Move all selected items (or just *self*) to *target_layer_id*.

        The agent's ``set_objects_layer`` (#826): one undoable
        :class:`MoveToLayerCommand` step. The menu lists every other layer, a
        locked one too, as it always did (``onto_locked``).
        """
        from open_garden_planner.ui.operations.layers import move_items_to_layer

        if self.parentItem() is not None:  # type: ignore[attr-defined]
            # A group member stays on its group's layer (#771).
            return
        scene = self.scene()  # type: ignore[attr-defined]
        if not scene:
            return
        selected = [i for i in scene.selectedItems() if hasattr(i, "layer_id")]
        move_items_to_layer(None, selected if selected else [self], target_layer_id)

    # ------------------------------------------------------------------
    # Stacking-order helpers (shared by all item context menus, issue #338)
    # ------------------------------------------------------------------

    def _build_arrange_menu(self, parent_menu: "QMenu") -> "QMenu":
        """Append an 'Arrange' submenu to *parent_menu* and return it.

        Unlike ``_build_move_to_layer_menu`` this is always built — stacking
        order is meaningful for every layered item, even with a single layer.
        """
        from PyQt6.QtCore import QCoreApplication
        from PyQt6.QtWidgets import QMenu

        from open_garden_planner.ui.icons import get_icon

        label = QCoreApplication.translate("ArrangeActions", "Arrange")
        arrange_menu: QMenu = parent_menu.addMenu(label)
        submenu_icon = get_icon("arrange")
        if submenu_icon is not None:
            arrange_menu.setIcon(submenu_icon)

        entries = (
            (
                ArrangeMode.BRING_TO_FRONT,
                QCoreApplication.translate("ArrangeActions", "Bring to Front"),
                "arrange_front",
            ),
            (
                ArrangeMode.BRING_FORWARD,
                QCoreApplication.translate("ArrangeActions", "Bring Forward"),
                "arrange_forward",
            ),
            (
                ArrangeMode.SEND_BACKWARD,
                QCoreApplication.translate("ArrangeActions", "Send Backward"),
                "arrange_backward",
            ),
            (
                ArrangeMode.SEND_TO_BACK,
                QCoreApplication.translate("ArrangeActions", "Send to Back"),
                "arrange_back",
            ),
        )
        for mode, text, icon_name in entries:
            action = bind_action(text, op="arrange_objects", parent=arrange_menu)
            arrange_menu.addAction(action)
            action.setData(mode)
            icon = get_icon(icon_name)
            if icon is not None:
                action.setIcon(icon)
        return arrange_menu

    def _dispatch_arrange(self, mode: ArrangeMode) -> None:
        """Arrange the selected items (or just *self*) within their layer(s).

        Same selection-or-self rule as ``_dispatch_move_to_layer`` — and,
        like it, must NEVER mutate the live scene selection as a side effect
        (review round 2, P2: the old version cleared the selection and
        selected *self* just so ``CanvasView.arrange_selected`` — which
        re-reads ``scene.selectedItems()`` itself rather than taking items as
        an argument — would have something to act on).

        When the selection is non-empty, delegate to
        ``CanvasView.arrange_selected`` so that method stays the ONE place
        that writes the arrange status messages (see ``ui/canvas/arrange.py``
        — never duplicate those strings here). When nothing is selected,
        *self* is the target: build and execute directly instead of forcing
        a selection change through the view just to make it act on *self*.
        The direct path is also what a unit test without a ``CanvasView``
        falls into.
        """
        scene = self.scene()  # type: ignore[attr-defined]
        if not scene:
            return
        selected = [i for i in scene.selectedItems() if hasattr(i, "layer_id")]

        if selected:
            view = next(
                (v for v in scene.views() if hasattr(v, "arrange_selected")), None
            )
            if view is not None:
                view.arrange_selected(mode)
                return

        # The body arrange_objects and every arrange surface share (#817, #826).
        from open_garden_planner.ui.operations.context import item_context
        from open_garden_planner.ui.operations.selection import arrange_items

        items = selected or [self]
        context = item_context(None, self)
        if context is None:
            return
        cmd = arrange_items(context, items, mode).command
        if cmd is None:
            return  # no-op refusal: outcome messages live only in CanvasView.arrange_selected
        status_view = next(
            (v for v in scene.views() if hasattr(v, "set_status_message")), None
        )
        if status_view is not None:
            status_view.set_status_message(cmd.description)

    # ------------------------------------------------------------------
    # Type-change helpers (shared by all item context menus)
    # ------------------------------------------------------------------

    def _build_change_type_menu(
        self,
        parent_menu: "QMenu",
        valid_types: list,
    ) -> "QMenu | None":
        """Append a 'Change Type' submenu to *parent_menu* and return it.

        Returns ``None`` when the item has no ``object_type`` attribute or
        the valid-types list is empty, in which case nothing is added.
        """
        from PyQt6.QtCore import QCoreApplication
        from PyQt6.QtWidgets import QMenu

        from open_garden_planner.core.object_types import get_translated_display_name

        if not hasattr(self, "object_type") or not valid_types:
            return None
        label = QCoreApplication.translate("GardenItemMixin", "Change Type")
        type_menu: QMenu = parent_menu.addMenu(label)
        current = self.object_type
        for obj_type in valid_types:
            action = bind_action(
                get_translated_display_name(obj_type),
                op="change_object_type",
                parent=type_menu,
            )
            type_menu.addAction(action)
            action.setData(obj_type)
            action.setCheckable(True)
            action.setChecked(obj_type == current)
        return type_menu

    def _dispatch_change_type(self, new_type: object) -> None:
        """Apply an object-type change with full undo support.

        The change and its style are one :class:`ChangeObjectTypeCommand` (which
        also creates a HOUSE's linked ridge, #690), or ONE compound step for a
        same-class multi-selection, lines included, which take the new type's
        line look. The body is the agent's ``change_object_type`` body
        (``ui/operations/properties.run_object_type_change``, #816), so the menu
        and the agent have the same result and the same undo granularity
        (ADR-084). Only items of the same concrete class as *self* are affected
        (safe for mixed multi-selections).
        """
        from open_garden_planner.core.object_properties import PropertyRefused
        from open_garden_planner.ui.operations.properties import run_object_type_change

        scene = self.scene()  # type: ignore[attr-defined]
        if not scene:
            return
        selected = [
            i
            for i in scene.selectedItems()
            if type(i) is type(self) and hasattr(i, "object_type")
        ]
        items = selected if selected else [self]

        # One gesture, one undo step (invariant 4), lines included (#816: a
        # several-line change was one step per line before, #545 had kept that).
        manager = getattr(scene, "_command_manager", None) or None
        # PropertyRefused: every item already has that type: no step, no message
        with contextlib.suppress(PropertyRefused):
            run_object_type_change(manager, items, new_type)  # type: ignore[arg-type]

        # Refresh the properties panel by re-emitting the selection signal
        scene.selectionChanged.emit()
