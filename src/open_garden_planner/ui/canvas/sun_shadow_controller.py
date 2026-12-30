"""Runtime-only solar shadow overlay for the canvas (US-E3, #258).

Owns the sun & shade simulation state: the sim instant (UTC), the enabled
flag, and one runtime-only ``QGraphicsPathItem`` overlay holding the unioned
shadow path of every item with an effective height (US-E2 resolver).

Design constraints (campaign fences):

- Shadows are PRECOMPUTED here — never in ``paint()``. Scene changes are
  debounced (150 ms, the companion/spacing precedent) and a snapshot key
  (sun position + caster geometry) skips rebuilds when nothing relevant
  changed — this also breaks the feedback loop where the overlay's own
  ``setPath`` re-fires ``QGraphicsScene.changed``.
- The overlay is NEVER serialized: ``project._serialize_item`` whitelists
  item classes, and the integration test pins that a save/load round-trip
  carries no overlay (the #219 lesson: runtime visuals must not perturb
  save-time geometry).
- The overlay is CLIPPED to the canvas bounds (a long shadow is cut off at
  the garden edge, never spilling onto the grey area outside) and painted
  with a soft, effect-free outward feather (``shadow_feather``, a smooth
  falloff since #793); at night (sun below the horizon) the whole canvas is
  shaded rather than the shadows vanishing.
- While the hours-of-sun map is shown the overlay is NOT painted
  (``set_map_shown``, #794). The map lies above it and is translucent, so the
  shadow of one instant showed through and read as fewer hours of sun. The
  shadows are still solved and published: the 3D drape and every other reader
  of ``drape_polygons()`` must not notice.
- All math happens in scene cm via the Qt-free ``core/shadow_geometry``;
  scene +y is already North — there is NO extra Y-flip here (§8.20).
- The sim moment is NOT owned here (Phase 17 L1.0, ADR-053): the controller
  reads the one ``core/sim_clock.SimClock`` — ``utc`` for the sun,
  ``plan_date`` (the toolbar's LOCAL day) for growth — and recomputes on its
  ``instant_changed``. The app passes its clock; a standalone controller
  (tests) makes a private one.
- Timer starts are guarded with ``contextlib.suppress(RuntimeError)`` — the
  #230 teardown trap (a ``scene.changed`` slot firing into a half-torn-down
  C++ timer aborts the interpreter in CI).
"""

from __future__ import annotations

import contextlib
import math
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date, datetime
from functools import lru_cache
from typing import Any, NamedTuple, cast

from PyQt6.QtCore import QObject, QPointF, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QTransform,
)
from PyQt6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsScene,
    QStyleOptionGraphicsItem,
    QWidget,
)

from open_garden_planner.core.object_height import (
    casts_2d_shadow,
    effective_height_cm,
    is_open_frame,
)
from open_garden_planner.core.object_types import PathFenceStyle, is_plant_type
from open_garden_planner.core.roof_style import (
    BUILDING_KINDS,
    is_ridge_bearing_kind,
    roof_overhang_cm,
    roof_pitch_deg,
    roof_style,
)
from open_garden_planner.core.scene3d import (
    PARAM_RIDGE,
    ccw,
    is_buildable_region,
    local_frame,
    pose_point,
    quantize_cm,
    ring_area,
)
from open_garden_planner.core.scene3d.builders.buildings import pitched_roof_triangles
from open_garden_planner.core.scene3d.builders.fences import POROUS_FENCE_STYLES
from open_garden_planner.core.scene3d.builders.furniture import parasol_canopy_bounds
from open_garden_planner.core.scene3d.builders.lines import DEFAULT_SOLID
from open_garden_planner.core.scene3d.builders.open_frames import (
    glasshouse_frame_triangles,
    open_frame_triangles,
)
from open_garden_planner.core.scene3d.record import (
    PARAM_ROOF_OVERHANG,
    PARAM_ROOF_PITCH,
    PARAM_ROOF_STYLE,
)
from open_garden_planner.core.shade_aggregation import IdentifiedCaster
from open_garden_planner.core.shadow_geometry import (
    MIN_SUN_ELEVATION_DEG,
    OpenFrame,
    Point,
    Polygon,
    ShadowCaster,
    Triangle3D,
    WeightedShadowRegion,
    base_offset_cm,
    circle_footprint,
    compute_scene_shadows,
    compute_weighted_shadows,
    shadow_direction_scene,
    shadow_polygon,
    shadow_region,
)
from open_garden_planner.core.sim_clock import SimChange, SimClock
from open_garden_planner.core.solar import scene_azimuth, solar_position
from open_garden_planner.core.sprite_raster import device_bounds
from open_garden_planner.ui.sim_clock_subscription import connect_qobject

from .footprints import (
    OUTLINE_CIRCLE,
    OUTLINE_POLYGON,
    OUTLINE_POLYLINE,
    OUTLINE_RECTANGLE,
    ItemLookup,
    footprints_can_self_cross,
    holds_plants,
    item_base_cm,
    item_footprints,
    item_outline,
)
from .items.polyline_item import PolylineItem
from .shadow_feather import FEATHER_REACH_CM, ToneRegion, paint_feather

# Simulation states (stable identifiers — user-visible hints live in the app).
STATE_DISABLED = "disabled"
STATE_NO_LOCATION = "no_location"
STATE_NIGHT = "night"
STATE_ACTIVE = "active"

# Above the background image (-1000) and the ground surfaces (a lawn, a path, an
# in-ground bed: ``canvas_scene.GROUND_Z_RANGE``), below every other layer item
# (>= 0): a shadow lies ON the ground, under what casts it.
_OVERLAY_Z = -500.0

# Semi-transparent cool grey-blue — reads as shade over any ground color.
# Slightly deeper + more opaque than the first cut (manual-test feedback).
_SHADOW_COLOR = QColor(30, 41, 66, 110)

# Effect-free soft edge (the scene deliberately avoids QGraphicsEffect): a
# smooth falloff from the shade's own tone to nothing, painted only OUTSIDE the
# shadow's own fill so the interior stays flat (``shadow_feather``, #793). The
# overlay's bounding rectangle leaves this much room for it, in scene cm: the
# falloff's reach, and as much again for the cells its enlargement runs over.
_FEATHER_MARGIN_CM = 2.0 * FEATHER_REACH_CM

_DEBOUNCE_MS = 150

# While a timeline scrub or playback is under way, defer the soft-edge pass
# until steps pause for this long (#846). Slightly above playback STEP_MS (200)
# so animation frames do not re-feather between ticks.
_SCRUB_SETTLE_MS = 260
_SCRUB_WINDOW_NS = 500_000_000

# While a zoom is under way the overlay shows the picture of its last
# rasterisation, scaled; it is rasterised for the new zoom once this long has
# passed without another zoom step (#784).
_SETTLE_MS = 120

# The longest side (device pixels) of the picture kept for that: 16 MB at most.
# A larger overlay is painted directly, exact, and what is kept for the next
# zoom is a picture of it reduced to this side (``_keep_stand_in``): a 4K
# viewport and a 150 % display are above it at fit. Zoomed in far, where the
# device shows only part of the overlay and a rasterisation is cheap, nothing
# is kept and every step is rasterised, as before.
_PICTURE_MAX_SIDE = 2048

# How far the kept picture may be enlarged to stand in for a rasterisation.
# Past it the picture is a blur, and the rasterisation is cheap: zoomed in that
# far little of the shadow is in view (family garden, the overlay's share of a
# zoom step: 60-130 ms at fit, 25-45 ms at 4 times fit, 6-13 ms at 8 times).
_PICTURE_MAX_ENLARGEMENT = 4.0

# Only the currently held rasterised scale matches ``_picture`` and Qt's
# ``DeviceCoordinateCache``, so returning to a prior zoom also steps through
# the stand-in picture first and settles on the timer (#846).
_SETTLED_SCALES = 1


def _enlargement(kept: tuple[float, ...], now: tuple[float, ...]) -> float:
    """How many times larger a picture rasterised at the device scale ``kept``
    is shown at ``now`` (both axis-aligned: ``(m11, m12, m21, m22)``)."""
    across = abs(now[0]) / abs(kept[0]) if kept[0] else math.inf
    along = abs(now[3]) / abs(kept[3]) if kept[3] else math.inf
    return max(across, along)


class SunShadowOverlayItem(QGraphicsPathItem):
    """Runtime-only shadow overlay — identifiable by tests, never serialized.

    Not a ``GardenItemMixin``: it must never gain an ``object_type``, join a
    layer, or be picked up by ``project._serialize_item``'s whitelist.

    Painting adds two effect-free niceties (the scene deliberately avoids
    ``QGraphicsEffect`` — see ``canvas_scene``):

    - a HARD clip to the canvas bounds, so a long shadow is simply cut off at
      the garden edge instead of spilling onto the grey outside area;
    - a SOFT outward penumbra: a smooth falloff from the shade's tone at its
      edge to nothing ``FEATHER_REACH_CM`` further out, with the shade itself
      cut out of it, so the interior stays a flat tone (no darker ring) and
      only a feather shows past the edge (``shadow_feather``; until #793 four
      stacked strokes, which showed as four bands from 200 % zoom on). Each
      weighted region is edged at its OWN strength (#698): a porous fence's or
      an open frame's light shade beside a solid's must not wear the solid's
      edge — it read as an outline drawn round the shade.

    Rasterising that is not free (tens of milliseconds on a family garden at
    fit, #784), so it happens once per solve and zoom:

    - the item is ``DeviceCoordinateCache`` like every canvas item: a repaint, a
      pan or another item's update blits the cached picture;
    - a ZOOM invalidates that cache at every step. While steps keep coming the
      item paints the picture of its last rasterisation, scaled (``_picture``),
      and asks ``settle_requested`` for a call to ``settle()`` once they stop;
      then it is rasterised for the new zoom, once. The picture stands in only
      while it is enlarged at most ``_PICTURE_MAX_ENLARGEMENT`` times; zoomed in
      past that the overlay is rasterised at every step, which is cheap there.
      ``exact_paints`` counts the rasterisations.
    - the kept picture is at most ``_PICTURE_MAX_SIDE`` a side. An overlay
      LARGER than that which the device holds whole (a 4K viewport, a 150 %
      display) is painted directly, and a picture of it reduced to that side
      is kept to stand in for the next zoom. It is made when ``settle()`` is
      next called with no zoom under way, not with the rasterisation: a scrub
      of the timeline rasterises at every solve and must not pay for a zoom
      that may never come. A zoom that begins before then makes it at its
      first step. ``stand_in_paints`` counts these.

    An export, a print, the minimap and the Agent API render disable item caches
    first: for them — and for an overlay nobody settles — ``paint`` is the plain
    rasterisation it always was.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setZValue(_OVERLAY_Z)
        self.setPen(QPen(Qt.PenStyle.NoPen))
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        # Rasterised once per solve and zoom, then blitted (#784).
        self.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
        self._clip_rect: QRectF | None = None
        self._cover_clip: QPainterPath | None = None
        self._feathered = False  # there is ground beside the shade to feather
        self._weighted_regions: tuple[WeightedShadowRegion, ...] = ()
        self._region_paths: tuple[tuple[QPainterPath, QColor], ...] = ()
        self._outside_paths: tuple[tuple[QPainterPath, QColor], ...] | None = ()
        #: Asked (by a paint that showed the scaled picture) to call ``settle()``
        #: once the zoom has stopped. The controller sets it; None = never defer.
        self.settle_requested: Callable[[], None] | None = None
        #: Rasterisations of the overlay — the #206-style instrument of #784.
        self.exact_paints = 0
        #: Reduced pictures made of an overlay too large to keep as painted.
        self.stand_in_paints = 0
        #: Such a picture that is owed: the solve, the device transform, the
        #: overlay's rectangle on the device and the zoom it was painted at.
        self._stand_in_due: tuple[int, QTransform, QRect, tuple[float, ...]] | None = None
        #: The solve and zoom the kept picture is a stand-in of, if it is one.
        self._stand_in_of: tuple[int, tuple[float, ...]] | None = None
        self._generation = 0  # what is painted: bumped by every change of it
        self._settled: list[tuple[float, ...]] = []  # zooms rasterised for
        self._pending: tuple[float, ...] | None = None  # the zoom under way
        self._picture: QPixmap | None = None  # the last rasterisation
        self._picture_rect = QRectF()  # ... and the item rect it covers
        self._picture_key: tuple[Any, ...] | None = None
        self._region_tones: tuple[ToneRegion, ...] = ()
        self._feather_deferred = False

    def set_feather_deferred(self, deferred: bool) -> None:
        """Skip the soft-edge pass during rapid timeline scrubbing (#846)."""
        if deferred == self._feather_deferred:
            return
        self._feather_deferred = deferred
        if not deferred:
            self.update()

    def set_clip_rect(self, rect: QRectF | None) -> None:
        """Bound all painting to ``rect`` (the canvas); None = unbounded."""
        new_rect = QRectF(rect) if rect is not None else None
        if new_rect == self._clip_rect:
            return
        self.prepareGeometryChange()
        self._clip_rect = new_rect
        self._generation += 1
        self._rebuild_feather()
        self.update()

    def set_cover_clip(self, clip: QPainterPath | None) -> None:
        """Cut the shade out of bodies that sit BELOW the overlay (#1031).

        The painter clip is in scene coordinates: a rectangle large enough for the
        overlay's feather, with each below-overlay body's cover path subtracted.
        A top-level body is above the overlay and is not in the clip, so its
        pixels stay what they were; a grouped plant in a ground group is in the
        group's z slot below the overlay and keeps its own colours.
        """
        if clip == self._cover_clip:
            return
        self._cover_clip = clip
        self._generation += 1
        self.update()

    def set_shadow_path(self, path: QPainterPath) -> None:
        """Set the shadow path and refresh the cached feather region."""
        self.setPath(path)  # base path + prepareGeometryChange + update
        self._generation += 1
        if path.isEmpty():
            self._weighted_regions = ()
            self._region_paths = ()
            self._region_tones = ()
        self._rebuild_feather()

    def set_weighted_regions(self, regions: Sequence[WeightedShadowRegion]) -> None:
        """Cache pre-partitioned weighted shadow regions for porous/opaque painting."""
        self._weighted_regions = tuple(regions)
        if len(self._weighted_regions) == 1 and abs(self._weighted_regions[0].occlusion - 1.0) < 1e-6:
            self._region_paths = ()
            self._region_tones = ()
            self._generation += 1
            self.update()
            return
        built: list[tuple[QPainterPath, QColor]] = []
        tones: list[ToneRegion] = []
        base_alpha = _SHADOW_COLOR.alpha()
        for reg in self._weighted_regions:
            if not reg.polygons or reg.occlusion <= 0.0:
                continue
            reg_path = QPainterPath()
            reg_path.setFillRule(Qt.FillRule.OddEvenFill)
            for polygon in reg.polygons:
                reg_path.addPolygon(QPolygonF([QPointF(x, y) for x, y in polygon]))
                reg_path.closeSubpath()
            color = QColor(_SHADOW_COLOR)
            color.setAlpha(max(1, min(255, round(base_alpha * reg.occlusion))))
            built.append((reg_path, color))
            tones.append((reg_path, min(1.0, reg.occlusion)))
        self._region_paths = tuple(built)
        self._region_tones = tuple(tones)
        self._generation += 1
        self.update()

    def project_surroundings(
        self, plot: QRectF | None, drop_cm: float, elevation: float, azimuth: float
    ) -> None:
        """Parallel sunlight translates the entire unclipped deck solve by one vector.

        Include the solid plinth's sweep. Remove overlap before painting so, for
        instance, a porous fence never darkens the plinth's full shade twice.
        The plot itself covers this layer when the scene paints its background.
        """
        self._outside_paths = ()
        if plot is None or not drop_cm:
            return
        outline = [(p.x(), p.y()) for p in (
            plot.topLeft(), plot.topRight(), plot.bottomRight(), plot.bottomLeft(),
        )]
        plinth = QPainterPath()
        for polygon in shadow_polygon(outline, drop_cm, elevation, azimuth):
            plinth.addPolygon(QPolygonF([QPointF(x, y) for x, y in polygon]))
            plinth.closeSubpath()
        reach = base_offset_cm(drop_cm, elevation)
        dx, dy = shadow_direction_scene(azimuth)
        regions = self._region_paths if self._paints_regions() else ((self.path(), _SHADOW_COLOR),)
        self._outside_paths = ((plinth, _SHADOW_COLOR),) + tuple(
            (path.translated(dx * reach, dy * reach).subtracted(plinth), color)
            for path, color in regions
        )

    def shade_surroundings_at_night(self) -> None:
        self._outside_paths = None

    def paint_surroundings(self, painter: QPainter, rect: QRectF) -> None:
        """The lower receiver only, behind the plot, with no change to the 3D drape."""
        if self._outside_paths is None:
            painter.fillRect(rect, _SHADOW_COLOR)
            return
        for path, color in self._outside_paths:
            if path.boundingRect().intersects(rect):
                painter.fillPath(path, color)

    def weighted_regions(self) -> tuple[WeightedShadowRegion, ...]:
        """The weighted shadow regions currently painted on the overlay."""
        return self._weighted_regions

    def _paints_regions(self) -> bool:
        """True when the shade is painted region by region: there are weighted regions
        and they are not the one opaque region of a plan without porous casters (that
        one is the shadow path itself, painted as it always was)."""
        return bool(self._region_paths) and not (
            len(self._weighted_regions) == 1
            and abs(self._weighted_regions[0].occlusion - 1.0) < 1e-6
        )

    def _rebuild_feather(self) -> None:
        """Note whether there is ground beside the shade to feather.

        Computed on change, never in ``paint()`` — the recompute-discipline
        rule extends to the overlay's own edge softening. No canvas bounds: no
        feather, as ever. A shade that covers the whole canvas (the night) has
        no edge inside it.
        """
        path = self.path()
        clip = self._clip_rect
        self._feathered = (
            clip is not None
            and not path.isEmpty()
            and not path.contains(clip.adjusted(1.0, 1.0, -1.0, -1.0))
        )

    def boundingRect(self) -> QRectF:
        # Painted area is the shadow path plus its outward feather, all clipped
        # to the canvas — never the unclipped shadow tail that runs past the
        # edge. Report a tight superset so itemsBoundingRect()/fit-to-view stay
        # honest.
        rect = super().boundingRect().adjusted(
            -_FEATHER_MARGIN_CM,
            -_FEATHER_MARGIN_CM,
            _FEATHER_MARGIN_CM,
            _FEATHER_MARGIN_CM,
        )
        if self._clip_rect is not None:
            rect = rect.intersected(self._clip_rect)
        return rect

    def paint(
        self,
        painter: QPainter | None,
        option: QStyleOptionGraphicsItem | None,
        widget: QWidget | None = None,
    ) -> None:
        if painter is None or self.path().isEmpty():
            return
        if self._cover_clip is None:
            self._paint_unclipped(painter, option, widget)
            return
        painter.save()
        try:
            painter.setClipPath(self._cover_clip, Qt.ClipOperation.IntersectClip)
            self._paint_unclipped(painter, option, widget)
        finally:
            painter.restore()

    def paint_on_ground(self, painter: QPainter, _item: QGraphicsItem) -> None:
        """Paint the shade as part of a ground surface drawn ABOVE the overlay (#1031).

        The caller (``CanvasScene.paint_ground_overlays``) has set the painter to
        the overlay's own frame and clipped it to the surface's cover: the shade
        lands on the soil exactly as it does for an ungrouped bed, while what
        stands on the bed is painted later and stays bright. When the overlay
        keeps a current picture (zoomed out, a settled view) that picture is
        blitted; at deep zoom, where the whole overlay is too large to keep, the
        shade is rasterised exact — the same work the overlay itself does per
        zoom step.
        """
        if self.path().isEmpty():
            return
        live = self.settle_requested is not None and self._uses_live_picture()
        if live and not self._feather_deferred:
            to_device = painter.deviceTransform()
            scale = self._picture_scale(to_device)
            if self._stands_in(scale) and self._draw_upright_picture(painter, to_device):
                return
        self._rasterise(painter, feathered=not (live and self._feather_deferred))

    def _paint_unclipped(
        self,
        painter: QPainter,
        _option: QStyleOptionGraphicsItem | None,
        _widget: QWidget | None = None,
    ) -> None:
        settle_requested = self.settle_requested
        if settle_requested is None or not self._uses_live_picture():
            # An export, a print, a capped thumbnail; an overlay nobody settles.
            # A minimap keeps cache modes, but must never read or mutate the
            # live viewport's zoom/stand-in state (#847).
            self._paint_exact(painter, allow_deferred=False)
            return
        if self._feather_deferred:
            self._paint_exact(painter)
            return
        to_device = painter.deviceTransform()
        scale = self._picture_scale(to_device)
        stepping = bool(self._settled) and scale not in self._settled
        if stepping and not self._stands_in(scale):
            self._keep_stand_in()  # a zoom that began before the timer fired
        if stepping and self._stands_in(scale) and self._draw_upright_picture(painter, to_device):
            # A zoom step: the last rasterisation, scaled, until the zoom settles.
            self._pending = scale
            settle_requested()
            return
        if scale in self._settled:
            self._settled.remove(scale)
        self._settled.append(scale)
        del self._settled[:-_SETTLED_SCALES]
        self._paint_and_keep(painter, to_device, scale)

    def _uses_live_picture(self) -> bool:
        from .items.path_style_paint import current_render_walk_cap

        return (
            self.cacheMode() != QGraphicsItem.CacheMode.NoCache
            and current_render_walk_cap() is None
        )

    @staticmethod
    def _picture_scale(to_device: QTransform) -> tuple[float, ...]:
        return (
            round(to_device.m11(), 6),
            round(to_device.m12(), 6),
            round(to_device.m21(), 6),
            round(to_device.m22(), 6),
        )

    def _draw_upright_picture(self, painter: QPainter, to_device: QTransform) -> bool:
        """Blit an already rasterised picture in device pixels, preserving the clip."""
        from_device, invertible = to_device.inverted()
        if not invertible or self._picture is None or self._picture_rect.isEmpty():
            return False
        painter.save()
        try:
            # The canvas Y-flip already went into the picture's rasterisation.
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.setWorldTransform(from_device * painter.worldTransform())
            painter.drawPixmap(
                to_device.mapRect(self._picture_rect),
                self._picture,
                QRectF(self._picture.rect()),
            )
        finally:
            painter.restore()
        return True

    def _stands_in(self, scale: tuple[float, ...]) -> bool:
        """Whether the kept picture may be shown at ``scale``: it is of this
        solve and would be enlarged no more than a picture may be."""
        return (
            self._picture is not None
            and self._picture_key is not None
            and self._picture_key[0] == self._generation
            and _enlargement(self._picture_key[1], scale) <= _PICTURE_MAX_ENLARGEMENT
        )

    def settle(self) -> None:
        """The zoom has stopped: rasterise for it (the next paint does). With
        no zoom under way, make the stand-in that is owed."""
        if self._pending is None:
            self._keep_stand_in()
            return
        if self._pending not in self._settled:
            self._settled.append(self._pending)
            del self._settled[:-_SETTLED_SCALES]
        self._pending = None
        self.update()

    def _paint_and_keep(
        self, painter: QPainter, to_device: QTransform, scale: tuple[float, ...]
    ) -> None:
        """Rasterise the overlay and keep that picture for the next zoom."""
        from_device, invertible = to_device.inverted()
        area = to_device.mapRect(self.boundingRect()).toAlignedRect()
        if (
            not invertible
            or scale[1] != 0.0  # a turned or sheared view: no axis-aligned picture
            or scale[2] != 0.0
            or area.isEmpty()
        ):
            self._paint_exact(painter)
            return
        if max(area.width(), area.height()) > _PICTURE_MAX_SIDE:
            self._paint_exact(painter)
            self._owe_stand_in(painter, to_device, area, scale)
            return
        self._stand_in_due = self._stand_in_of = None
        # The same zoom, moved by whole pixels (a pan's strip of a clipped
        # cache): the picture that is kept IS this rasterisation.
        key = (
            self._generation,
            scale,
            round(to_device.dx() % 1.0, 4),
            round(to_device.dy() % 1.0, 4),
            area.width(),
            area.height(),
        )
        if self._picture is None or self._picture_key != key:
            picture = QPixmap(area.size())
            if picture.isNull():
                self._paint_exact(painter)
                return
            picture.fill(Qt.GlobalColor.transparent)
            picture_painter = QPainter(picture)
            try:
                picture_painter.setTransform(
                    to_device * QTransform.fromTranslate(-area.x(), -area.y())
                )
                self._paint_exact(picture_painter)
            finally:
                picture_painter.end()
            self._picture = picture
            self._picture_key = key
        self._picture_rect = from_device.mapRect(QRectF(area))
        painter.save()
        # device transform = identity (core.sprite_raster does the same): the
        # picture is in device pixels and is laid down unscaled
        painter.setWorldTransform(from_device * painter.worldTransform())
        painter.drawPixmap(area.topLeft(), self._picture)
        painter.restore()

    def _owe_stand_in(
        self, painter: QPainter, to_device: QTransform, area: QRect, scale: tuple[float, ...]
    ) -> None:
        """The overlay was painted directly because it is too large to keep:
        note that a reduced picture of it is owed, and ask for ``settle()``.

        Only where the device holds the whole overlay. Zoomed in far Qt keeps
        the part of it in view; rasterising that is cheap, and a picture of
        the WHOLE overlay would cost more than what it stands in for.
        """
        whole = device_bounds(painter).adjusted(-1.0, -1.0, 1.0, 1.0).contains(QRectF(area))
        if not whole or self.settle_requested is None:
            self._stand_in_due = None
            return
        if self._stand_in_of == (self._generation, scale):
            return  # the same solve and zoom, painted again: it is kept already
        self._stand_in_due = (self._generation, to_device, area, scale)
        self.settle_requested()

    def _keep_stand_in(self) -> None:
        """Make the picture that is owed (``_owe_stand_in``): the overlay
        reduced to ``_PICTURE_MAX_SIDE``, so that it costs a share of a
        rasterisation and its bytes stay within the kept picture's bound."""
        due, self._stand_in_due = self._stand_in_due, None
        if due is None or due[0] != self._generation:
            return
        _generation, to_device, area, scale = due
        from_device, invertible = to_device.inverted()
        shrink = _PICTURE_MAX_SIDE / max(area.width(), area.height())
        width = max(1, round(area.width() * shrink))
        height = max(1, round(area.height() * shrink))
        picture = QPixmap(width, height)
        if not invertible or picture.isNull():
            return
        across, along = width / area.width(), height / area.height()
        picture.fill(Qt.GlobalColor.transparent)
        picture_painter = QPainter(picture)
        try:
            picture_painter.setTransform(
                to_device
                * QTransform.fromTranslate(-area.x(), -area.y())
                * QTransform.fromScale(across, along)
            )
            self._rasterise(picture_painter)
        finally:
            picture_painter.end()
        self.stand_in_paints += 1
        self._picture = picture
        # at the zoom the picture has, so that ``_stands_in`` counts its
        # reduction as enlargement already spent
        self._picture_key = (self._generation, (scale[0] * across, 0.0, 0.0, scale[3] * along))
        self._picture_rect = from_device.mapRect(QRectF(area))
        self._stand_in_of = (self._generation, scale)

    def _paint_exact(self, painter: QPainter, *, allow_deferred: bool = True) -> None:
        """Rasterise the overlay for what ``painter`` shows of it."""
        self.exact_paints += 1
        self._rasterise(painter, feathered=not (allow_deferred and self._feather_deferred))

    def _rasterise(self, painter: QPainter, *, feathered: bool = True) -> None:
        """Paint the overlay: the soft edge, then the core."""
        path = self.path()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Soft outward penumbra — only outside the shadow's own fill area, so
        # the interior stays flat and there is no darker ring at the boundary.
        # Each region's edge starts at its own tone; a boundary two regions
        # share — a fence's shade running into a house's — lies inside the
        # WHOLE shadow and gets no edge at all.
        by_region = self._paints_regions()
        if feathered and self._feathered and self._clip_rect is not None:
            paint_feather(
                painter,
                self.boundingRect(),
                self._clip_rect,
                path,
                self._region_tones if by_region else (),
                _SHADOW_COLOR,
            )
        # Solid core, hard-cut at the canvas boundary.
        painter.save()
        if self._clip_rect is not None:
            painter.setClipRect(self._clip_rect, Qt.ClipOperation.IntersectClip)
        painter.setPen(Qt.PenStyle.NoPen)
        if by_region:
            for reg_path, reg_color in self._region_paths:
                painter.setBrush(QBrush(reg_color))
                painter.drawPath(reg_path)
        else:
            painter.setBrush(QBrush(_SHADOW_COLOR))
            painter.drawPath(path)
        painter.restore()


# The footprint extraction lives in ``ui/canvas/footprints.py`` since Phase 17
# L1.1 (#385) — its public home, shared with the 3D pipeline. (Two private aliases
# here served the Qt 3D view's tests and the L0 spike's; they left with both in L1.10.)


def _shadow_footprints(item: Any, at_date: date | None) -> list[Polygon]:
    """An item's footprint set as the rings its shadow sweep can take (#444).

    ``shadow_region`` repairs a closed stroke's hole and a self-crossing outline;
    both need ``pyclipper`` work, so the walk asks for it only where the extractor
    can have produced one: more than one ring, or the one shape whose outline is
    the user's own vertex order (``footprints.footprints_can_self_cross``). A
    circle's, ellipse's or rectangle's ring is simple by construction and comes
    back untouched — which is what keeps the walk's cost where it was.
    """
    raw = item_footprints(item, at_date)
    if len(raw) > 1 or footprints_can_self_cross(item):
        return shadow_region(raw)
    return raw


def _fence_porosity_info(
    item: Any,
    kind: str,
    metadata: dict[str, Any],
    at_date: date | None,
) -> tuple[str | None, tuple[Point, ...], float]:
    """Extract porous fence style, scene-space centreline points, and stroke width (#440)."""
    if kind not in ("FENCE", "WALL") or not isinstance(item, PolylineItem):
        return None, (), 0.0
    style_enum = getattr(item, "path_fence_style", PathFenceStyle.NONE)
    if style_enum is not PathFenceStyle.NONE:
        raw_style = style_enum.name
    elif metadata.get("fence_panel_style") == "PLAIN":
        raw_style = "PLAIN"
    else:
        raw_style = DEFAULT_SOLID.get(kind, "WOODEN_FENCE")
    if raw_style not in POROUS_FENCE_STYLES:
        return None, (), 0.0
    outline = item_outline(item, at_date)
    if outline is None or outline.shape != OUTLINE_POLYLINE or len(outline.points) < 2:
        return raw_style, (), 0.0
    pts: list[Point] = []
    for lx, ly in outline.points:
        sp = item.mapToScene(QPointF(lx, ly))
        pts.append((float(sp.x()), float(sp.y())))
    return raw_style, tuple(pts), float(outline.width_cm or 1.0)


@lru_cache(maxsize=64)
def _cached_roof_triangles(
    kind: str,
    shape: str,
    local_ring: tuple[tuple[float, float], ...],
    height: float,
    style: str | None,
    pitch: float | None,
    overhang: float | None,
    ridge: tuple[tuple[float, float], tuple[float, float]] | None,
) -> tuple[Triangle3D, ...]:
    """The pitched roof's LOCAL triangles for one geometry, built once (#701).

    A 150-shed plan asked the 3D roof builder for the same shed's mesh 750 times across
    five collections (150 per collection; 600 repeats; 1.37 s of a 5.7 s profile); the
    cache key is the complete geometry, so an edited roof is a new key and never a
    stale hit. The
    triangles stay in the record's local frame — the caller poses them, so the same
    mesh serves every identical shed wherever it stands. 64 entries cover the distinct
    roof shapes of a hand-built plan; each holds one building's triangles (a 16k-vertex
    ring is the most a plan can hold, so the cache is bounded by entries and that cap)."""
    params: dict[str, Any] = {}
    if style is not None:
        params[PARAM_ROOF_STYLE] = style
    if pitch is not None:
        params[PARAM_ROOF_PITCH] = pitch
    if overhang is not None:
        params[PARAM_ROOF_OVERHANG] = overhang
    if ridge is not None:
        params[PARAM_RIDGE] = ridge
    return pitched_roof_triangles(kind, shape, local_ring, height, params=params)


def _local_ridge(
    ridge_item: Any, frame: Any
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """The plan's linked ridge in the item's local frame, or None for no usable
    ridge (the same test the roof-triangle projection makes)."""
    if not isinstance(ridge_item, PolylineItem) or len(ridge_item.points) < 2:
        return None
    p0 = ridge_item.mapToScene(ridge_item.points[0])
    p1 = ridge_item.mapToScene(ridge_item.points[-1])
    e0 = frame.local_from_scene(p0.x(), p0.y())
    e1 = frame.local_from_scene(p1.x(), p1.y())
    if not math.isfinite(e0[0] + e0[1] + e1[0] + e1[1]):
        return None
    return e0, e1


def _building_roof_triangles(
    item: Any,
    kind: str,
    metadata: dict[str, Any],
    height: float,
    ridge_item: Any,
    at_date: date | None,
) -> tuple[Triangle3D, ...]:
    """Extract scene-space pitched-roof triangles for a building caster (#440)."""
    if kind not in BUILDING_KINDS:
        return ()
    outline = item_outline(item, at_date)
    if outline is None or outline.shape not in (OUTLINE_POLYGON, OUTLINE_RECTANGLE):
        return ()
    if len(outline.points) < 3:
        return ()
    matrix = item.sceneTransform()
    frame = local_frame(
        matrix.m11(),
        matrix.m12(),
        matrix.m21(),
        matrix.m22(),
        matrix.dx(),
        matrix.dy(),
        outline.anchor[0],
        outline.anchor[1],
        rotatable=True,
    )
    if not math.isfinite(frame.east_cm + frame.north_cm):
        return ()
    local_ring = ccw(frame.local_ring(outline.points))
    if len(local_ring) < 3 or ring_area(local_ring) == 0.0:
        return ()
    if footprints_can_self_cross(item) and not is_buildable_region(local_ring):
        return ()
    style = roof_style(metadata)
    pitch = roof_pitch_deg(metadata)
    overhang = roof_overhang_cm(metadata)
    ridge: tuple[tuple[float, float], tuple[float, float]] | None = None
    if is_ridge_bearing_kind(kind) and isinstance(ridge_item, PolylineItem) and len(ridge_item.points) >= 2:
        ridge = _local_ridge(ridge_item, frame)
    try:
        local_tris = _cached_roof_triangles(
            kind,
            outline.shape,
            tuple((round(x, 6), round(y, 6)) for x, y in local_ring),
            round(float(height), 6),
            style,
            None if pitch is None else round(float(pitch), 6),
            None if overhang is None else round(float(quantize_cm(overhang)), 6),
            None if ridge is None else ((round(ridge[0][0], 6), round(ridge[0][1], 6)),
                                        (round(ridge[1][0], 6), round(ridge[1][1], 6))),
        )
    except Exception:  # a hostile outline must not take the overlay down (as before)
        return ()
    if not local_tris:
        return ()
    tf = frame.transform(0.0)
    scene_tris: list[Triangle3D] = []
    for v0, v1, v2 in local_tris:
        sx0, sy0 = pose_point(tf, v0[0], v0[1])
        sx1, sy1 = pose_point(tf, v1[0], v1[1])
        sx2, sy2 = pose_point(tf, v2[0], v2[1])
        scene_tris.append(((sx0, sy0, v0[2]), (sx1, sy1, v1[2]), (sx2, sy2, v2[2])))
    return tuple(scene_tris)


@lru_cache(maxsize=128)
def _cached_open_frame(
    kind: str,
    shape: str,
    local_ring: tuple[tuple[float, float], ...],
    radius_cm: float | None,
    height: float,
    rotation_deg: float,
) -> OpenFrame | None:
    """An open frame for one geometry and turn, built once (#698) — the roof cache's
    pattern (#701): the key is the complete geometry, so a resized pergola is a new
    key and never a stale hit. Every identical item gets the very SAME object
    wherever it stands, which is what lets fifty garden lights be weighed once per
    sun position and painted as one region. None is cached too: this footprint is
    no open frame."""
    triangles = open_frame_triangles(kind, shape, local_ring, height, radius_cm=radius_cm)
    return None if triangles is None else OpenFrame(triangles, local_ring, rotation_deg)


@lru_cache(maxsize=64)
def _cached_glasshouse_frame(
    kind: str,
    shape: str,
    local_ring: tuple[tuple[float, float], ...],
    radius_cm: float | None,
    height: float,
    rotation_deg: float,
    ridge: tuple[tuple[float, float], tuple[float, float]] | None = None,
    style: str | None = None,
    pitch: float | None = None,
) -> OpenFrame | None:
    """A greenhouse's frame alone for one geometry, turn, live ridge and roof
    style/pitch (#830, #1316), cached like an open frame. An empty triangle set is
    a real answer — the glass is transparent and this builder has no
    shadow-casting frame — and stays an ``OpenFrame`` so the caster weighs it as
    1.0 instead of falling back to the solid prism. ``ridge`` must be in the local
    frame, as the plan's ridge is."""
    triangles = glasshouse_frame_triangles(
        kind, shape, local_ring, height, radius_cm=radius_cm, ridge=ridge,
        style=style, pitch=pitch,
    )
    if triangles is None:
        return None
    return OpenFrame(triangles, local_ring, rotation_deg)


class _FrameRing(NamedTuple):
    """An item's outline as the frame builders read it: shape, local ring, turn."""

    shape: str
    local_ring: tuple[tuple[float, float], ...]
    radius_cm: float | None
    rotation_deg: float
    frame: Any


def _frame_ring(item: Any, at_date: date | None) -> _FrameRing | None:
    """The item's footprint in its own frame, or None when no frame can be built
    from it (a polyline, a degenerate ring, a self-crossing non-buildable region)."""
    outline = item_outline(item, at_date)
    if outline is None or outline.shape == OUTLINE_POLYLINE:
        return None
    matrix = item.sceneTransform()
    frame = local_frame(
        matrix.m11(), matrix.m12(), matrix.m21(), matrix.m22(), matrix.dx(), matrix.dy(),
        outline.anchor[0], outline.anchor[1], rotatable=outline.shape != OUTLINE_CIRCLE,
    )
    if not math.isfinite(frame.east_cm + frame.north_cm):
        return None
    radius: float | None = None
    if outline.shape == OUTLINE_CIRCLE:
        if outline.radius_cm is None or not math.isfinite(outline.radius_cm) or outline.radius_cm <= 0.0:
            return None
        radius = quantize_cm(outline.radius_cm)
        local_ring = tuple((quantize_cm(x), quantize_cm(y))
                           for x, y in circle_footprint(0.0, 0.0, radius))
    else:
        if len(outline.points) < 3:
            return None
        local_ring = ccw(frame.local_ring(outline.points))
        if len(local_ring) < 3 or ring_area(local_ring) == 0.0:
            return None
        if footprints_can_self_cross(item) and not is_buildable_region(local_ring):
            return None
    return _FrameRing(outline.shape, local_ring, radius, frame.rotation_deg, frame)


def _open_frame(
    item: Any,
    kind: str,
    height: float,
    at_date: date | None,
) -> OpenFrame | None:
    """The solid members of an open-frame caster (#698), or None for a caster that is
    cast as the solid prism: a kind that is no open frame
    (``core.object_height.OPEN_FRAME_TYPE_NAMES``), or an item whose 3D builder has
    no frame for its footprint and builds the plain block — solid in 3D, solid here.

    The members stay in the item's own coordinates, with its turn beside them: the
    coordinates the 3D record gets (``ui/view3d/snapshot._record_of``) — the item's
    scene transform split about its outline's anchor, a circle not turned.
    """
    if not is_open_frame(kind):
        return None
    ring = _frame_ring(item, at_date)
    if ring is None:
        return None
    try:
        return _cached_open_frame(
            kind, ring.shape,
            tuple((round(x, 6), round(y, 6)) for x, y in ring.local_ring),
            ring.radius_cm, round(float(height), 6), ring.rotation_deg,
        )
    except Exception:  # a hostile outline must not take the overlay down (the roofs' rule)
        return None


def _glasshouse_frame(
    item: Any,
    kind: str,
    height: float,
    at_date: date | None,
    ridge_item: Any = None,
) -> OpenFrame | None:
    """A greenhouse's frame-only caster (#830): glass counts as sun, so only its
    aluminium members shade, and they shade exactly as the 3D builder's frame does
    (``core.scene3d.builders.open_frames.glasshouse_frame_triangles``). None means
    the builder casts this footprint as its plain block, so 2D casts it solid.

    ``ridge_item`` is the plan's live ridge: when it is off the box's natural axis
    the 3D builder draws a glass gable roof with no shadow-casting frame, and the
    caster is transparent in 2D too (#830 review). The roof style and pitch
    (#1316) are part of the cache key so an explicit roof is weighed anew."""
    if kind != "GREENHOUSE":
        return None
    ring = _frame_ring(item, at_date)
    if ring is None:
        return None
    ridge = _local_ridge(ridge_item, ring.frame)
    metadata = getattr(item, "metadata", None)
    style = roof_style(metadata)
    pitch = roof_pitch_deg(metadata)
    try:
        return _cached_glasshouse_frame(
            kind, ring.shape,
            tuple((round(x, 6), round(y, 6)) for x, y in ring.local_ring),
            ring.radius_cm, round(float(height), 6), ring.rotation_deg,
            None if ridge is None else (
                (round(ridge[0][0], 6), round(ridge[0][1], 6)),
                (round(ridge[1][0], 6), round(ridge[1][1], 6)),
            ),
            style,
            None if pitch is None else round(float(pitch), 6),
        )
    except Exception:  # a hostile outline must not take the overlay down
        return None


def _plant_crown_triangles(
    item: Any, kind: str, height: float, footprints: tuple[tuple[Point, ...], ...],
    at_date: date | None,
) -> tuple[tuple[Triangle3D, ...], bool]:
    """A plant's shade cast from its crown shell (PR #1050, owner's manual test): the
    shell of its 3D form (``crown_shadow_shell``), placed on the centre of its one
    circular footprint and sized to it, in scene centimetres. Returns the triangles
    and whether the plant is a trunkless cactus (``crown_is_cactus``).

    A prism from the ground shaded the ground under every crown all day — a dark
    disc in the hours-of-sun map; the crown lets a low sun in under it and throws
    its shade away from the trunk, as the 3D view's shadows do. ``()`` keeps the
    prism: a plant the shell table does not list, or one that is not a circle (3D
    builds such a footprint as a prism too).
    """
    from open_garden_planner.core.scene3d.builders.plants import (
        crown_is_cactus,
        crown_shadow_shell,
    )

    species = getattr(item, "plant_species", None)
    category = getattr(item, "plant_category", None)
    species_text = species if isinstance(species, str) else ""
    category_name = getattr(category, "name", None)
    trunkless = crown_is_cactus(kind, species_text, category_name)
    if len(footprints) != 1 or len(footprints[0]) < 3 or not math.isfinite(height):
        return (), trunkless
    outline = item_outline(item, at_date)
    if outline is None or outline.shape != OUTLINE_CIRCLE:
        return (), trunkless
    ring = footprints[0]
    xs = [x for x, _y in ring]
    ys = [y for _x, y in ring]
    # to a millionth of a centimetre, as the shell is: the footprint's sin/cos must not
    # move a ring's first corner between platforms
    cx = round((min(xs) + max(xs)) / 2.0, 6)
    cy = round((min(ys) + max(ys)) / 2.0, 6)
    radius = round(max(math.hypot(x - cx, y - cy) for x, y in ring), 6)
    shell = crown_shadow_shell(kind, species_text, category_name, radius, height)
    placed = cast(
        tuple[Triangle3D, ...],
        tuple(
            tuple((round(x + cx, 6), round(y + cy, 6), z) for x, y, z in triangle)
            for triangle in shell
        ),
    )
    return placed, trunkless


def _raised_parasol(
    item: Any, height: float, base_cm: float, at_date: date | None
) -> tuple[float, float]:
    """A parasol's canopy as the raised slab the owner decided on (#830).

    The prism of before shaded the ground under the canopy all day; the real
    canopy is a solid slab at its own height, so its shade lies away from the pole
    at a low sun. The slab is the canopy's rim band — its lower edge to the rim —
    the geometry the owner's IoU gate was measured with (0.89 / 0.93 / 0.96
    against the 3D model; a slab up to the item's top covers the cone's air and
    falls to 0.53 / 0.70 / 0.84). The thin pole, the cone above the rim and the
    finial are left out, as the decision allows. A footprint the 3D builder does
    not model as the canopy (not a circle) keeps the prism, which is what 3D
    draws for it too.
    """
    outline = item_outline(item, at_date)
    if outline is None or outline.shape != OUTLINE_CIRCLE or outline.radius_cm is None:
        return base_cm, height
    if not math.isfinite(outline.radius_cm) or outline.radius_cm <= 0.0:
        return base_cm, height
    lower, rim, _apex = parasol_canopy_bounds(quantize_cm(outline.radius_cm), height)
    thickness = rim - lower
    if not (
        math.isfinite(lower)
        and math.isfinite(thickness)
        and lower > 0.0
        and thickness > 0.0
    ):
        return base_cm, height
    return base_cm + lower, thickness


_last_identified: tuple[int, date | None, list[IdentifiedCaster]] | None = None


def collect_identified_casters(
    scene: QGraphicsScene,
    at_date: date | None = None,
) -> list[IdentifiedCaster]:
    """THE caster walk: every visible item with an effective height, as one
    ``IdentifiedCaster`` per item — its id, its solid footprints, its height and
    where it stands.

    The shadow overlay, the hours-of-sun heatmap and the per-plant sun estimates
    all come from this walk (``collect_shadow_casters`` flattens it), so they can
    never disagree. Plain-data output — the snapshot shape the heatmap worker
    thread consumes (never live QGraphicsItems). ``at_date`` (US-E8) projects
    dated plants to their grown height AND canopy spread at that date.
    ``item_id`` keeps ownership for own-shadow exclusion (US-F3). ``base_cm``
    (Phase 17 L1.6, ADR-037 addendum) is where the item stands: 0 on the ground,
    the soil surface for a plant in a raised bed or container
    (``footprints.item_base_cm`` — the rule the 3D records use too).

    The footprints are the item's REGION, not its raw ring list: a fence that
    closes on itself hands out an outer ring and a hole, and
    ``core.shadow_geometry.shadow_region`` repairs that (and a self-crossing
    outline) into simple rings here, where the item is still known (#444). A
    hole swept on its own would cast the enclosed garden as a slab.
    ``holds_plants`` marks a soil solid a plant can stand in
    (``core.object_height.is_solid_soil_parent``): the sun estimate spares such
    a solid for a plant inside its outline, because it is under the plant, not
    between it and the sun (#481).

    An OPEN FRAME (``core.object_height.OPEN_FRAME_TYPE_NAMES``: a pergola, a
    trellis, a swing, a hammock, a garden light) is given its solid members as
    ``frame`` here and nowhere else (#698): its prism is then weighted
    by the share of the sun the frame lets through, by every consumer, through
    #440's ``caster_transmittance``.
    """
    global _last_identified
    casters: list[IdentifiedCaster] = []
    items = scene.items()
    lookup = ItemLookup(items)
    for item in items:
        if not item.isVisible():
            continue
        object_type = getattr(item, "object_type", None)
        if object_type is None or not casts_2d_shadow(object_type):
            continue   # a string of lights casts no 2D shadow (L5.4, owner's decision)
        metadata = getattr(item, "metadata", None)
        meta_dict = metadata if isinstance(metadata, dict) else {}
        if meta_dict.get("layout_guide"):
            continue
        height = effective_height_cm(
            object_type, metadata, at_date=at_date
        )
        if height is None:
            continue
        footprints = tuple(
            tuple(footprint)
            for footprint in _shadow_footprints(item, at_date)
            if len(footprint) >= 3)
        if footprints:
            kind = str(getattr(object_type, "name", object_type))
            base_cm = item_base_cm(item, lookup, at_date)
            if kind == "PARASOL":
                # #830: the canopy is a raised slab, not a prism from the ground
                base_cm, height = _raised_parasol(item, height, base_cm, at_date)
            fence_style, fence_points, fence_width_cm = _fence_porosity_info(
                item, kind, meta_dict, at_date
            )
            roof_tris: tuple[Triangle3D, ...] = ()
            trunkless = False
            # The plan's live ridge (one ownership rule for the roof projection,
            # the 3D view and a glasshouse's frame-only caster, #830 review).
            ridge_item = None
            ridge_id = meta_dict.get("ridge_item_id") if is_ridge_bearing_kind(kind) else None
            if ridge_id:
                ridge_item = lookup.get(ridge_id)
                if ridge_item is not None:
                    from open_garden_planner.ui.canvas.roof_ridge_link import (
                        is_owned_ridge,
                    )

                    if not is_owned_ridge(item, ridge_item):
                        ridge_item = None
            if kind in BUILDING_KINDS and len(footprints) == 1:
                roof_tris = _building_roof_triangles(
                    item, kind, meta_dict, height, ridge_item, at_date
                )
            elif is_plant_type(object_type):
                # #1196: a cactus is a trunkless body in ANY plant item — a catalog
                # Golden Barrel is a SHRUB, a cactus assigned to a tomato stays a
                # PERENNIAL. Every OTHER non-tree plant keeps its footprint prism:
                # a canopy/conifer/palm sprite assigned to a shrub or perennial is
                # a raised crown, and the tree-only rule must not turn it into a
                # shell (review round 3).
                roof_tris, trunkless = _plant_crown_triangles(
                    item, kind, height, footprints, at_date
                )
                if kind != "TREE" and not trunkless:
                    roof_tris = ()
            casters.append(IdentifiedCaster(
                str(getattr(item, "item_id", id(item))), footprints, height,
                base_cm,
                holds_plants=holds_plants(item, at_date),
                roof_triangles=roof_tris,
                fence_style=fence_style,
                fence_points=fence_points,
                fence_width_cm=fence_width_cm,
                # an open frame's members weigh its prism (#698), a greenhouse's
                # frame alone is its caster (#830); None: a solid
                frame=(
                    _glasshouse_frame(item, kind, height, at_date, ridge_item)
                    if kind == "GREENHOUSE"
                    else _open_frame(item, kind, height, at_date)
                ),
                is_plant=is_plant_type(object_type),
                # a tree WITH a crown shell (a crown on a trunk); one whose archetype
                # reaches the ground keeps its prism and #830's sparing, as a shrub.
                # A cactus shell is the body from the ground up: it is NOT a tree.
                is_tree=kind == "TREE" and bool(roof_tris) and not trunkless,
                roof_convex=is_plant_type(object_type) and bool(roof_tris),
            ))
    _last_identified = (id(scene), at_date, casters)
    return casters


def collect_shadow_casters(
    scene: QGraphicsScene,
    at_date: date | None = None,
) -> list[ShadowCaster]:
    """The walk's casters as ``ShadowCaster``s — ``(footprint, height_cm,
    base_cm)``, one per solid footprint: what the shadow overlay unions. Derived
    from ``collect_identified_casters``; there is no second walk.

    A ``ShadowCaster`` is the OUTLINE of a shade only: it carries no weight, so a
    porous fence (#440) and an open frame (#698) are solid in this list. Whoever
    needs how DARK a shade is reads the identified casters through
    ``core.shadow_geometry.caster_transmittance`` — as ``recompute_now`` does
    whenever one of them is weighted."""
    return [ShadowCaster(list(footprint), caster.height_cm, caster.base_cm)
            for caster in collect_identified_casters(scene, at_date)
            for footprint in caster.footprints]


class SunShadowController(QObject):
    """Computes and paints the unioned solar shadow overlay.

    ``location_provider`` returns the project's location dict (or None) so
    the controller never holds a stale copy — the same indirection the
    status-bar label uses. ``clock`` is the session's one sim clock (the app
    passes its own); without one the controller makes a private clock.
    """

    state_changed = pyqtSignal(str)
    #: The shadow the overlay paints changed (Phase 17 L2.1, #386): ``drape_polygons()``
    #: has new polygons. The 3D drape listens — it never computes a shadow itself.
    shadows_changed = pyqtSignal()

    def __init__(
        self,
        scene: QGraphicsScene,
        location_provider: Callable[[], dict[str, Any] | None],
        parent: QObject | None = None,
        *,
        clock: SimClock | None = None,
        north_provider: Callable[[], float] | None = None,
    ) -> None:
        super().__init__(parent)
        self._scene = scene
        self._location_provider = location_provider
        self._north_provider = north_provider or (lambda: 0.0)
        self._enabled = False
        self._clock = clock if clock is not None else SimClock()
        # Qt-free channel (ADR-053): like a Qt connection it holds this bound
        # method weakly, so controller → clock → controller is no reference
        # cycle and an unparented controller dies with its last reference.
        # Through ``connect_qobject`` (L1.3): the channel cannot see Qt destroy
        # this object with its parent, and would call into the dead slot.
        connect_qobject(self._clock.instant_changed, self._on_clock_changed)
        self._overlay: SunShadowOverlayItem | None = None
        #: The overlay holds a solve (shadows or the night) that is to be seen.
        #: Not ``overlay.isVisible()``: a shown hours-of-sun map hides the
        #: picture of a solve that is current all the same (``set_map_shown``).
        self._overlay_wanted = False
        self._map_shown = False
        self._canvas_shown = True
        self._drape_wanted = False
        self._solve_deferred = False
        self._state = STATE_DISABLED
        self._last_key: tuple[Any, ...] | None = None
        #: What the overlay paints, as plain polygons (scene cm): the shadows' union,
        #: the whole canvas at night, nothing while it shows nothing.
        self._polygons: tuple[tuple[tuple[float, float], ...], ...] = ()
        #: Weighted shadow regions (with porous fence occlusion weights, #440).
        self._regions: tuple[WeightedShadowRegion, ...] = ()
        #: Effective overlay rebuilds — the #206-style recompute instrument.
        self.recompute_count = 0
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(_DEBOUNCE_MS)
        self._debounce.timeout.connect(self._on_debounce_timeout)
        # After the last step of a zoom the overlay is rasterised for it (#784).
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(_SETTLE_MS)
        self._settle.timeout.connect(self.settle_overlay)
        # After rapid timeline scrubbing stops, rasterise the soft edge (#846).
        self._last_clock_tick_ns = 0
        self._last_caster_walk_ns = 0
        self._last_solved_paint_revision: int | None = None
        self._caster_cache: (
            tuple[
                int,
                date | None,
                list[IdentifiedCaster],
                list[ShadowCaster],
                tuple[Any, ...],
                bool,
            ]
            | None
        ) = None
        self._scrub_settle = QTimer(self)
        self._scrub_settle.setSingleShot(True)
        self._scrub_settle.setInterval(_SCRUB_SETTLE_MS)
        self._scrub_settle.timeout.connect(self._on_scrub_settled)
        scene.changed.connect(self._on_scene_changed)

    # ── public API ─────────────────────────────────────────────

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def state(self) -> str:
        return self._state

    @property
    def clock(self) -> SimClock:
        return self._clock

    @property
    def sim_datetime_utc(self) -> datetime:
        """The sim instant in UTC — read from the clock, never a private copy."""
        return self._clock.utc

    @property
    def map_shown(self) -> bool:
        """Whether an hours-of-sun map is shown over the plan (``set_map_shown``)."""
        return self._map_shown

    def set_map_shown(self, shown: bool) -> None:
        """Tell the controller that the hours-of-sun map is (no longer) shown.

        While it is, the overlay is not painted (#794): the map is the day's
        total and is translucent, and the shadow of one instant under it turns
        a sunny spot's colour into a shadier one's. Only the PICTURE goes:
        state, solves, ``drape_polygons()`` and ``shadows_changed`` are what
        they are without a map, so the 3D view's shadow drape is unaffected.
        """
        if shown == self._map_shown:
            return
        self._map_shown = shown
        overlay = self._alive_overlay()
        if overlay is not None:
            overlay.setVisible(self._overlay_wanted and not shown)
        self._refresh_ground_overlays()

    def _needs_live_solve(self) -> bool:
        """True when the 2D canvas is visible or the 3D ground shows the 2D shadow drape (#996)."""
        return self._canvas_shown or self._drape_wanted

    def set_canvas_shown(self, shown: bool) -> None:
        """Tell the controller whether the 2D canvas is visible (#996).

        In pure 3D mode without the 2D shadow drape, polygon solves on clock/scene ticks
        are deferred until the canvas shows again or ``drape_polygons()`` is asked.
        """
        flag = bool(shown)
        if flag == self._canvas_shown:
            return
        self._canvas_shown = flag
        if self._needs_live_solve() and self._solve_deferred and self._enabled:
            self._solve_deferred = False
            self.recompute_now()

    def set_drape_wanted(self, wanted: bool) -> None:
        """Tell the controller whether the 3D view's 2D-shadow drape is active (#996)."""
        flag = bool(wanted)
        if flag == self._drape_wanted:
            return
        self._drape_wanted = flag
        if self._needs_live_solve() and self._solve_deferred and self._enabled:
            self._solve_deferred = False
            self.recompute_now()

    def drape_polygons(self) -> tuple[tuple[tuple[float, float], ...], ...]:
        """The polygons the overlay paints right now (scene cm; even-odd: outers CCW,
        holes CW) — the union of every caster's shadow, the whole canvas at night,
        nothing while the overlay shows nothing. NOT yet cut at the canvas: the
        overlay clips when it paints, and so does the 3D drape that lays these on the
        ground (Phase 17 L2.1, ``core.scene3d.drape.shadow_drape``)."""
        if self._solve_deferred and self._enabled:
            self._solve_deferred = False
            self.recompute_now()
        return self._polygons

    def drape_regions(self) -> tuple[WeightedShadowRegion, ...]:
        """The weighted shadow regions the overlay paints right now (#440)."""
        if self._solve_deferred and self._enabled:
            self._solve_deferred = False
            self.recompute_now()
        return self._regions

    def _publish(
        self,
        polygons: tuple[tuple[tuple[float, float], ...], ...],
        regions: tuple[WeightedShadowRegion, ...] = (),
    ) -> None:
        if polygons != self._polygons or regions != self._regions:
            self._polygons = polygons
            self._regions = regions
            self.shadows_changed.emit()

    def set_enabled(self, enabled: bool) -> None:
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if enabled:
            self.recompute_now()
        else:
            self._clear_overlay()
            self._set_state(STATE_DISABLED)

    def set_sim_datetime(self, dt: datetime) -> None:
        """Write a timezone-aware instant to the clock (which re-solves the sun).

        Kept for standalone use; in the app the toolbar writes the clock
        directly. An unchanged instant still re-solves, as it always did.
        """
        if dt.tzinfo is None:
            raise ValueError("sim datetime must be timezone-aware")
        if self._clock.set_datetime(dt) is None and self._enabled:
            self.recompute_now()

    def schedule_recompute(self) -> None:
        """Debounced recompute — wire scene/stack change signals here."""
        self._caster_cache = None
        if not self._enabled:
            return
        with contextlib.suppress(RuntimeError):  # #230 teardown guard
            self._debounce.start()

    def _on_debounce_timeout(self) -> None:
        """Run debounced recompute once any active canvas drag finishes."""
        try:
            views = self._scene.views()
        except (RuntimeError, AttributeError):
            views = []
        if any(getattr(v, "is_interacting", False) for v in views):
            with contextlib.suppress(RuntimeError):  # #230 teardown guard
                self._debounce.start()
            return
        if not self._needs_live_solve():
            self._solve_deferred = True
            self._update_solar_state_only()
            return
        self.recompute_now()

    def _update_solar_state_only(self) -> None:
        """Keep ``state_changed`` current while polygon solving is deferred in pure 3D mode (#996)."""
        if not self._enabled:
            return
        location = self._location_provider()
        latitude = location.get("latitude") if isinstance(location, dict) else None
        longitude = location.get("longitude") if isinstance(location, dict) else None
        if latitude is None or longitude is None:
            self._set_state(STATE_NO_LOCATION)
            return
        position = solar_position(latitude, longitude, self._clock.utc)
        if position.elevation_deg < MIN_SUN_ELEVATION_DEG:
            self._set_state(STATE_NIGHT)
        else:
            self._set_state(STATE_ACTIVE)

    def recompute_now(self) -> None:
        """Recompute the overlay immediately (empty states short-circuit)."""
        self._solve_deferred = False
        self._recompute(from_clock=False, scrubbing=False)

    def _recompute(self, *, from_clock: bool, scrubbing: bool) -> None:
        global _last_identified
        if not self._enabled:
            return
        if not from_clock:
            self._caster_cache = None
        location = self._location_provider()
        latitude = location.get("latitude") if isinstance(location, dict) else None
        longitude = location.get("longitude") if isinstance(location, dict) else None
        if latitude is None or longitude is None:
            self._clear_overlay()
            self._set_state(STATE_NO_LOCATION)
            return
        position = solar_position(latitude, longitude, self._clock.utc)
        north = float(self._north_provider())
        position = replace(
            position, azimuth_deg=scene_azimuth(position.azimuth_deg, north)
        )
        canvas_rect = self._canvas_rect()
        drop = getattr(getattr(self._scene, "surroundings", None), "elevation_cm", 0.0)
        if position.elevation_deg < MIN_SUN_ELEVATION_DEG:
            # Night: the whole garden lies in shade — not "no shadow". Fill the
            # canvas rather than clearing it (US-E3 manual-test follow-up).
            self._show_night_overlay(canvas_rect)
            self._set_state(STATE_NIGHT)
            return
        # US-E8: the sim clock doubles as the growth timeline — dated plants
        # cast their date-projected (grown) shadows. L1.0: grown for the plan's
        # LOCAL date (the heatmap's and 3D's), no longer the instant's UTC date.
        plan_date = self._clock.plan_date
        raw_rev = getattr(self._scene, "paint_revision", None)
        paint_rev = raw_rev if isinstance(raw_rev, int) else None
        cached = self._caster_cache
        now_ns = time.monotonic_ns()
        if (
            from_clock
            and paint_rev is not None
            and cached is not None
            and cached[0] == paint_rev
            and (
                cached[1] == plan_date
                or (scrubbing and (now_ns - self._last_caster_walk_ns) < _SCRUB_WINDOW_NS)
            )
        ):
            _rev, _dt, identified, casters, caster_key_part, has_enriched = cached
        else:
            _last_identified = None
            casters = collect_shadow_casters(self._scene, at_date=plan_date)
            self._last_caster_walk_ns = now_ns
            identified = (
                _last_identified[2]
                if _last_identified is not None
                and _last_identified[0] == id(self._scene)
                and _last_identified[1] == plan_date
                else []
            )
            enriched_key = tuple(
                (c.roof_triangles, c.roof_convex, c.fence_style, c.fence_points,
                 c.fence_width_cm, c.transmittance, c.frame)
                for c in identified
            )
            caster_key_part = (
                # the base too: a bed that keeps its footprint but changes what its
                # plants stand on must not be skipped as "nothing changed"
                tuple((tuple(c.footprint), c.height_cm, c.base_cm) for c in casters),
                enriched_key,
            )
            has_enriched = any(
                c.roof_triangles or c.fence_style is not None or c.transmittance is not None
                or c.frame is not None
                for c in identified
            )
            if paint_rev is not None:
                self._caster_cache = (
                    paint_rev, plan_date, identified, casters, caster_key_part, has_enriched
                )
            else:
                self._caster_cache = None
        canvas_key = (
            (round(canvas_rect.width(), 3), round(canvas_rect.height(), 3))
            if canvas_rect is not None
            else None
        )
        key = (
            round(position.elevation_deg, 4),
            round(position.azimuth_deg, 4),
            round(north, 4),
            canvas_key,
            drop,
            caster_key_part,
        )
        if paint_rev is not None:
            self._last_solved_paint_revision = paint_rev
        overlay = self._alive_overlay()
        if key == self._last_key and overlay is not None and self._overlay_wanted:
            overlay.set_cover_clip(self._cover_clip_for(overlay.path()))
            self._set_state(STATE_ACTIVE)
            return
        if has_enriched:
            weighted = compute_weighted_shadows(
                identified, position.elevation_deg, position.azimuth_deg
            )
            assert weighted is not None
            polygons = weighted.union_polygons
            regions = tuple(weighted.weighted_regions)
        else:
            polygons = compute_scene_shadows(
                casters, position.elevation_deg, position.azimuth_deg
            )
            regions = (
                (WeightedShadowRegion(polygons, occlusion=1.0, transmittance=0.0),)
                if polygons
                else ()
            )
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.OddEvenFill)
        for polygon in polygons:
            path.addPolygon(QPolygonF([QPointF(x, y) for x, y in polygon]))
            path.closeSubpath()
        overlay = self._ensure_overlay()
        if not scrubbing:
            with contextlib.suppress(RuntimeError):
                self._scrub_settle.stop()
        overlay.set_feather_deferred(scrubbing)
        overlay.set_clip_rect(canvas_rect)
        overlay.set_cover_clip(self._cover_clip_for(path))
        overlay.set_shadow_path(path)
        overlay.set_weighted_regions(regions)
        overlay.project_surroundings(canvas_rect, drop, position.elevation_deg, position.azimuth_deg)
        self._show(overlay)
        self._refresh_ground_overlays()
        self._last_key = key
        self.recompute_count += 1
        self._publish(
            tuple(tuple((float(x), float(y)) for x, y in polygon) for polygon in polygons),
            regions,
        )
        self._set_state(STATE_ACTIVE)

    # ── internals ──────────────────────────────────────────────

    def _on_scene_changed(self, _regions: list[QRectF] | None = None) -> None:
        # Qt's scene.changed fires asynchronously after our own overlay update;
        # ignore it when CanvasScene.paint_revision has not moved so _debounce
        # never wipes _caster_cache between 200 ms Animate ticks (#846).
        if not self._enabled:
            return
        raw_rev = getattr(self._scene, "paint_revision", None)
        paint_rev = raw_rev if isinstance(raw_rev, int) else None
        if paint_rev is not None and paint_rev == self._last_solved_paint_revision:
            return
        if paint_rev is not None:
            self._caster_cache = None
        with contextlib.suppress(RuntimeError):  # #230 teardown guard
            self._debounce.start()

    def _on_clock_changed(self, _change: SimChange) -> None:
        """Any new sim instant (date or time) moves the sun: re-solve now."""
        if not self._enabled:
            return
        if not self._needs_live_solve():
            self._solve_deferred = True
            self._update_solar_state_only()
            return
        now = time.monotonic_ns()
        scrubbing = (now - self._last_clock_tick_ns) <= _SCRUB_WINDOW_NS
        self._last_clock_tick_ns = now
        self._recompute(from_clock=True, scrubbing=scrubbing)
        if scrubbing:
            with contextlib.suppress(RuntimeError):  # #230 teardown guard
                self._scrub_settle.start()
        else:
            with contextlib.suppress(RuntimeError):
                self._scrub_settle.stop()

    def _on_scrub_settled(self) -> None:
        """Timeline scrubbing paused: refresh any throttled caster growth and rasterise soft edge (#846, #996)."""
        if self._enabled and self._needs_live_solve():
            cached = self._caster_cache
            if cached is not None and cached[1] != self._clock.plan_date:
                self._recompute(from_clock=True, scrubbing=False)
                return
        overlay = self._alive_overlay()
        if overlay is not None:
            overlay.set_feather_deferred(False)
            self._refresh_ground_overlays()

    def _cover_clip_for(self, path: QPainterPath) -> QPainterPath | None:
        """The shade's painter clip: its area minus bodies that sit BELOW it (#1031).

        A top-level plant stands above the overlay and must not change: cutting
        its silhouette out of the shade would leave an unshaded halo on the bed.
        A plant inside a ground group is in the group's z slot below the overlay
        after grouping; without this cut it would darken while every ungrouped
        plant stays bright. Only those below-overlay bodies are cut.
        """
        from .canvas_scene import is_standing_object, scene_item_z

        covers = QPainterPath()
        covers.setFillRule(Qt.FillRule.WindingFill)
        any_cover = False
        try:
            items = list(self._scene.items())
        except RuntimeError:
            return None
        for item in items:
            if not is_standing_object(item) or not hasattr(item, "grid_cover_path"):
                continue
            if scene_item_z(item) >= _OVERLAY_Z:
                continue
            cover = item.grid_cover_path()
            if cover.isEmpty():
                continue
            covers.addPath(item.sceneTransform().map(cover))
            any_cover = True
        if not any_cover:
            return None
        base = path.boundingRect().adjusted(
            -_FEATHER_MARGIN_CM * 4.0,
            -_FEATHER_MARGIN_CM * 4.0,
            _FEATHER_MARGIN_CM * 4.0,
            _FEATHER_MARGIN_CM * 4.0,
        )
        base_path = QPainterPath()
        base_path.addRect(base)
        return base_path.subtracted(covers)

    def _alive_overlay(self) -> SunShadowOverlayItem | None:
        """The overlay if its C++ object still lives in our scene, else None.

        ``scene.clear()`` (project load/new) deletes items wholesale; touching
        the stale wrapper would raise RuntimeError, so probe defensively and
        drop the reference — the next recompute recreates the overlay.
        """
        overlay = self._overlay
        if overlay is None:
            return None
        try:
            if overlay.scene() is not self._scene:
                self._overlay = None
                self._overlay_wanted = False
                return None
        except RuntimeError:  # underlying C++ object deleted by scene.clear()
            self._overlay = None
            self._overlay_wanted = False
            return None
        return overlay

    def _show(self, overlay: SunShadowOverlayItem) -> None:
        """The overlay holds a solve to be seen — unless a map is shown over it."""
        self._overlay_wanted = True
        overlay.setVisible(not self._map_shown)

    def _ensure_overlay(self) -> SunShadowOverlayItem:
        overlay = self._alive_overlay()
        if overlay is None:
            overlay = SunShadowOverlayItem()
            overlay.settle_requested = self._request_settle
            self._scene.addItem(overlay)
            self._overlay = overlay
            register = getattr(self._scene, "register_ground_overlay", None)
            if register is not None:
                register(overlay)
        return overlay

    def _refresh_ground_overlays(self) -> None:
        """A new shade (or one hidden): repaint the surfaces drawn above it (#1031)."""
        if getattr(getattr(self._scene, "surroundings", None), "elevation_cm", 0.0):
            self._scene.update()  # the exterior extends past the overlay item's bounds
        refresh = getattr(self._scene, "refresh_ground_overlays", None)
        if refresh is not None:
            refresh()

    def _request_settle(self) -> None:
        """A zoom step showed the overlay's scaled picture: (re)start the wait."""
        with contextlib.suppress(RuntimeError):  # #230 teardown guard
            self._settle.start()

    def settle_overlay(self) -> None:
        """Rasterise the overlay for the zoom it is shown at now (the settle
        timer's slot; a caller that cannot wait for it calls this)."""
        with contextlib.suppress(RuntimeError):  # #230 teardown guard
            self._scrub_settle.stop()
        overlay = self._alive_overlay()
        if overlay is not None:
            overlay.set_feather_deferred(False)
            overlay.settle()
            self._refresh_ground_overlays()

    def _clear_overlay(self) -> None:
        self._last_key = None
        self._caster_cache = None
        with contextlib.suppress(RuntimeError):
            self._scrub_settle.stop()
        overlay = self._alive_overlay()
        if overlay is not None and self._overlay_wanted:
            overlay.set_feather_deferred(False)
            overlay.set_cover_clip(None)
            overlay.set_shadow_path(QPainterPath())
            overlay.setVisible(False)
        self._overlay_wanted = False
        self._publish(())
        self._refresh_ground_overlays()

    def _canvas_rect(self) -> QRectF | None:
        """The garden canvas bounds in scene cm (None for a plain scene)."""
        rect = getattr(self._scene, "canvas_rect", None)
        return rect if isinstance(rect, QRectF) else None

    def _show_night_overlay(self, canvas_rect: QRectF | None) -> None:
        """Shade the whole canvas — the sun is below the horizon.

        The shadows do not vanish at night; the entire garden is dark. With no
        canvas bounds (a plain scene) there is nothing sensible to fill, so
        fall back to clearing.
        """
        if canvas_rect is None:
            self._clear_overlay()
            return
        night_key = (
            "night",
            round(canvas_rect.width(), 3),
            round(canvas_rect.height(), 3),
        )
        overlay = self._alive_overlay()
        if night_key == self._last_key and overlay is not None and self._overlay_wanted:
            overlay.set_cover_clip(self._cover_clip_for(overlay.path()))
            return
        path = QPainterPath()
        path.addRect(canvas_rect)
        overlay = self._ensure_overlay()
        overlay.set_feather_deferred(False)
        overlay.set_clip_rect(canvas_rect)
        overlay.set_cover_clip(self._cover_clip_for(path))
        overlay.set_shadow_path(path)
        left, top, right, bottom = (canvas_rect.left(), canvas_rect.top(), canvas_rect.right(),
                                    canvas_rect.bottom())
        night_poly = ((left, top), (right, top), (right, bottom), (left, bottom))
        night_regions = (WeightedShadowRegion([list(night_poly)], occlusion=1.0, transmittance=0.0),)
        overlay.set_weighted_regions(night_regions)
        overlay.shade_surroundings_at_night()
        self._show(overlay)
        raw_rev = getattr(self._scene, "paint_revision", None)
        if isinstance(raw_rev, int):
            self._last_solved_paint_revision = raw_rev
        self._last_key = night_key
        self.recompute_count += 1
        self._publish((night_poly,), night_regions)
        self._refresh_ground_overlays()

    def _set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self.state_changed.emit(state)
