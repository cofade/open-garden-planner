"""Hours-of-sun heatmap: QImage rasterizer, worker thread, overlay (US-E4).

ADR-037 route 1: each daylight sample's shadow polygons are painted into a
monochrome ``QImage`` at grid resolution and accumulated with numpy.
``QImage`` painting is documented thread-safe off the GUI thread (unlike
``QPixmap``) — pinned by the 2-thread smoke test in
``tests/integration/test_sun_heatmap.py`` before anything relies on it; the
worker touches ONLY ``QImage``.

Threading shape copies ``_WeatherFetchWorker`` (§8.20 / weather_widget):
a ``QThread`` subclass whose inputs are plain-data snapshots (never live
QGraphicsItems) and whose results arrive via signals on the GUI thread.
The heatmap is recompute-ON-DEMAND (a button), never wired to
``scene.changed`` — it costs seconds, not milliseconds.

What is shown with the map (#794):

- the hours on the even contours are ``SunMapLabelItem``s: object labels in
  every respect but their owner (``items.halo_text.PlanLabelItem``), so they
  have the one halo, are painted after every item and are left out where two
  labels would touch (§8.9.15). They are placed where their contour is in the
  open: a place a plant or an object stands on is passed over for the nearest
  free one along the line, and a line that is covered all the way has no label;
- the key (``sun_legend``): the canvas view draws it over the viewport, and
  ``SunMapLegendItem`` carries it into a picture of the plan.

Grid/row convention is ``core/shade_aggregation``'s: row 0 = SOUTH edge.
A ``QGraphicsPixmapItem`` placed at the grid origin draws row *r* at scene
y ``y0 + r·cell``; the view's Y-flip then renders larger scene-y (north)
higher on screen — no extra flip anywhere (§8.20), pinned by the §8.19
pixel-band integration test.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from datetime import date
from typing import Any, cast

import numpy as np
from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, QThread, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PyQt6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QStyleOptionGraphicsItem,
    QWidget,
)

from open_garden_planner.core.heatmap_render import (
    build_sun_lut,
    hour_is_labelled,
    hour_levels,
    iso_segments,
    label_candidates_along,
    ramp_index,
    smooth_field,
    stitch_segments,
    sun_fraction,
    sun_legend,
)
from open_garden_planner.core.label_layout import LABEL_MIN_OWNER_PX
from open_garden_planner.core.shade_aggregation import (
    GRID_CELL_CM,
    SAMPLE_STEP_MINUTES,
    CountingRaster,
    HeatmapGrid,
    IdentifiedCaster,
    SunExposureResult,
    SunHoursMap,
    SunReceiver,
    compute_sun_exposure,
    daylight_samples,
)
from open_garden_planner.core.shadow_geometry import Polygon

from .items.halo_text import PlanLabelItem
from .sun_exposure_snapshot import ExposureSnapshot, collect_exposure_snapshot
from .sun_legend import SunLegendKey, SunMapLegendItem

#: Above the background image (−1000), the ground surfaces (a lawn, a path, an
#: in-ground bed: ``canvas_scene.GROUND_Z_RANGE``) and the shadow overlay (−500),
#: below every other layer item (≥ 0): the map lies ON the ground. Contour lines sit
#: just above the fill, still behind what stands on it. Their hour labels are painted
#: by the scene's label pass, after every item (§8.9.15); the z they have only
#: orders them among the scene's items.
_HEATMAP_Z = -450.0
_CONTOUR_Z = -449.0
_LABEL_Z = -448.0
#: The key of the map in a picture of the plan: above everything in it.
_LEGEND_Z = 20_000.0

# Dark cool ink for the topographic hour lines and their labels; the labels' halo
# follows from the ink (``items.halo_text``).
_CONTOUR_COLOR = QColor(24, 30, 54, 205)
_LABEL_TEXT_COLOR = QColor(18, 22, 42)

# Hour labels are distributed along each contour COMPONENT: ~one per
# _LABEL_SPACING_CM of arc, skipping any within _LABEL_MIN_DIST_CM of an
# already-placed label (dedups nested/parallel rings). ``placed`` accumulates
# across ALL hour levels, so a level whose every candidate falls near a lower
# level's label can end up unlabelled — acceptable, since an adjacent label
# always names a nearby line. A per-component "force at least one label" rule
# was removed after manual testing (it produced "14 h 14 h 14 h" clutter); do
# not reinstate it.
_LABEL_SPACING_CM = 500.0
_LABEL_MIN_DIST_CM = 160.0
#: #852: a label keeps this much more clear of an object than its own box. The
#: place is chosen for a 1100 px plan; zoomed out up to 1.3x the fixed-pixel
#: label covers more of the plan, and this margin keeps it off an object's edge.
_LABEL_SAFETY = 1.3

#: The width (pixels) of the window a plan is taken to be shown in when a label's
#: place is chosen. A label has its size in pixels and its place in the plan, so
#: how much of the plan it covers depends on the zoom; the place is chosen for the
#: zoom at which the whole plan fits such a window, where a plan is looked at as a
#: whole. Zoomed in further the label covers less and is clear all the more.
_NOMINAL_VIEW_PX = 1100.0
#: How far (pixels, at that zoom) a label stays from the plan's edge: the width of
#: the canvas rulers, which lie over the edge of a fitted plan.
_EDGE_MARGIN_PX = 20.0
#: The raster of what stands on the plan (``StandingMask``): cells per cell of the
#: map along each axis, and the most cells it may have.
_MASK_CELLS_PER_MAP_CELL = 4
_MASK_MAX_CELLS = 4_000_000

# Cool→warm sun ramp LUT (single source of truth, core/heatmap_render). ARGB32
# is B,G,R,A on little-endian, so keep a reordered copy for direct pixel packing
# (lossless RGBA in QImage; QPixmap.fromImage premultiplies once on upload).
_SUN_LUT_BGRA = build_sun_lut()[:, [2, 1, 0, 3]].copy()


def rasterize_polygons_qimage(
    polygons: list[Polygon], grid: HeatmapGrid
) -> np.ndarray:
    """Paint shadow polygons into a grid-resolution mask (True = shaded).

    Runs on the worker thread — QImage only. Odd-even fill matches the
    shadow overlay's rule (union holes stay sunny).
    """
    image = QImage(grid.cols, grid.rows, QImage.Format.Format_Grayscale8)
    image.fill(0)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255))
        painter.scale(1.0 / grid.cell_cm, 1.0 / grid.cell_cm)
        painter.translate(-grid.x0_cm, -grid.y0_cm)
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.OddEvenFill)
        for polygon in polygons:
            path.addPolygon(QPolygonF([QPointF(x, y) for x, y in polygon]))
            path.closeSubpath()
        painter.drawPath(path)
    finally:
        painter.end()
    pointer = image.bits()
    if pointer is None:  # an image Qt could not allocate (typed Optional since PyQt6 6.12)
        raise MemoryError("the heatmap mask could not be allocated")
    pointer.setsize(image.sizeInBytes())
    raw = np.frombuffer(pointer, np.uint8).reshape(
        grid.rows, image.bytesPerLine()
    )[:, : grid.cols]
    return (raw > 127).copy()


#: #855: the painter-edge probes. A polygon whose edge (or 90-degree corner) passes
#: through a cell CENTRE may be filled by QPainter's top-left rule while the strict
#: point-in-polygon rule excludes it (or vice versa). Painting the same paths shifted by
#: a few hundredths of a pixel in all four DIAGONAL directions and comparing the cell
#: counts marks those cells; the core resolves them with ``points_in_polygons``. The
#: diagonals catch horizontal and vertical edges as well as a corner on a cell centre,
#: which four cardinal probes miss (senior review round 2, #855). The shift is larger
#: than Qt's fixed-point grid (1/64 px) and far smaller than a cell (0.05 px of 10 cm =
#: 0.5 mm).
_COUNT_SHIFT_PX = 0.05
_COUNT_SHIFTS = (
    (_COUNT_SHIFT_PX, _COUNT_SHIFT_PX),
    (_COUNT_SHIFT_PX, -_COUNT_SHIFT_PX),
    (-_COUNT_SHIFT_PX, _COUNT_SHIFT_PX),
    (-_COUNT_SHIFT_PX, -_COUNT_SHIFT_PX),
)


def _count_paths(batch: Sequence[list[Polygon]]) -> list[QPainterPath]:
    """The odd-even paths of one caster batch, built once for all five shifts (#855)."""
    paths: list[QPainterPath] = []
    for polygons in batch:
        if not polygons:
            continue
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.OddEvenFill)
        for polygon in polygons:
            path.addPolygon(QPolygonF([QPointF(x, y) for x, y in polygon]))
            path.closeSubpath()
        paths.append(path)
    return paths


def _paint_count_batch(
    paths: Sequence[QPainterPath], grid: HeatmapGrid, image: QImage,
    shift_px: tuple[float, float],
) -> np.ndarray:
    """Paint one batch's odd-even paths additively at ``shift_px``; return the counts."""
    image.fill(0)
    painter = QPainter(image)
    sx, sy = shift_px
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 1, 255))
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        painter.scale(1.0 / grid.cell_cm, 1.0 / grid.cell_cm)
        painter.translate(-grid.x0_cm + sx * grid.cell_cm, -grid.y0_cm + sy * grid.cell_cm)
        for path in paths:
            painter.drawPath(path)
    finally:
        painter.end()
    pointer = image.bits()
    if pointer is None:
        raise MemoryError("the heatmap counting mask could not be allocated")
    pointer.setsize(image.sizeInBytes())
    raw = np.frombuffer(cast(Any, pointer), np.uint8).reshape(
        grid.rows, image.bytesPerLine() // 4, 4
    )[:, : grid.cols, 0]
    return raw.copy()   # the image buffer is reused for the next shift


def count_rasterize_polygons_qimage(
    groups: Sequence[list[Polygon]], grid: HeatmapGrid
) -> CountingRaster:
    """Count how many caster polygon groups cover each grid cell (#855).

    Paints each caster's odd-even path additively (``CompositionMode_Plus``)
    with unit value ``1`` into an ARGB32 image in batches of up to 255 casters
    so the 8-bit channel never saturates. Runs on the worker thread (QImage only).
    Also recounts the batch at four sub-pixel shifts and returns the cells whose
    count changed: those are the painter-boundary cells the core resolves exactly.
    """
    counts = np.zeros((grid.rows, grid.cols), dtype=np.int32)
    boundary = np.zeros((grid.rows, grid.cols), dtype=bool)
    if not groups:
        return CountingRaster(counts, boundary)
    batch_size = 255
    image = QImage(grid.cols, grid.rows, QImage.Format.Format_ARGB32_Premultiplied)
    for start in range(0, len(groups), batch_size):
        batch = groups[start : start + batch_size]
        paths = _count_paths(batch)
        batch_counts = _paint_count_batch(paths, grid, image, (0.0, 0.0))
        counts += batch_counts
        for shift in _COUNT_SHIFTS:
            boundary |= batch_counts != _paint_count_batch(paths, grid, image, shift)
    return CountingRaster(counts, boundary)


#: #852: the fill is interpolated this many sub-cells per grid cell. A 10 cm
#: cell drawn at 400 % is otherwise one large flat blob; two sub-cells per axis
#: keep the colour transition smooth without turning the overlay into a texture.
HEATMAP_UPSAMPLE = 2


def _bilinear_fraction(fraction: np.ndarray, factor: int) -> np.ndarray:
    """``fraction`` resampled to ``factor`` sub-cells per axis, covering the grid.

    The output has exactly ``rows * factor`` by ``cols * factor`` samples, each
    at the CENTRE of its own sub-cell, so the caller places it at the grid's
    origin with a scale of one sub-cell (the controller does). Including the
    outer half-cell matters: an image of cell centres alone left the outer
    quarter cell of the map unpainted. Edge rows/columns are extended, never
    filled with zero, which also covers a single-row or single-column grid.
    """
    rows, cols = fraction.shape
    if factor <= 1 or rows == 0 or cols == 0:
        return fraction
    out_rows = rows * factor
    out_cols = cols * factor
    # Sub-cell centre k sits at (k + 0.5) / factor - 0.5 in cell-index space.
    y = (np.arange(out_rows, dtype=float) + 0.5) / factor - 0.5
    x = (np.arange(out_cols, dtype=float) + 0.5) / factor - 0.5
    y = np.clip(y, 0.0, rows - 1.0)
    x = np.clip(x, 0.0, cols - 1.0)
    y0 = np.floor(y).astype(np.intp)
    x0 = np.floor(x).astype(np.intp)
    y1 = np.minimum(y0 + 1, rows - 1)
    x1 = np.minimum(x0 + 1, cols - 1)
    wy = (y - y0)[:, None]
    wx = (x - x0)[None, :]
    top = fraction[y0][:, x0] * (1.0 - wx) + fraction[y0][:, x1] * wx
    bottom = fraction[y1][:, x0] * (1.0 - wx) + fraction[y1][:, x1] * wx
    return np.asarray(top * (1.0 - wy) + bottom * wy, dtype=np.float32)


def build_heatmap_image(
    sun_minutes: np.ndarray, daylight_minutes: float
) -> QImage:
    """Continuous cool→warm ARGB image, interpolated inside each grid cell (#852).

    Each cell's sun-minutes are normalized against the day's daylight duration
    and mapped through the shared sun ramp LUT (single source of truth for the
    tints). ``HEATMAP_UPSAMPLE`` sub-cells per axis make a 10 cm cell read as a
    smooth colour field at 400 % instead of a flat blotch.
    """
    fraction = np.asarray(
        _bilinear_fraction(sun_fraction(sun_minutes, daylight_minutes), HEATMAP_UPSAMPLE),
        dtype=np.float32,
    )
    bgra = _SUN_LUT_BGRA[ramp_index(fraction, _SUN_LUT_BGRA.shape[0])]  # (rows, cols, 4) B,G,R,A
    rows, cols = fraction.shape
    image = QImage(
        bgra.tobytes(), cols, rows, cols * 4, QImage.Format.Format_ARGB32
    )
    return image.copy()  # detach from the temporary buffer


class SunMapLabelItem(PlanLabelItem):
    """The hours on a contour of the map: an object label with no object.

    Runtime-only like the contour it names. It joins the plan's label pass
    (``ui.canvas.plan_labels``) with the weight of the smallest object that
    still gets a label, after every object's own: where the two would touch,
    the object's name stays and the hour is left out.
    """

    free_extent_px = LABEL_MIN_OWNER_PX

    def __init__(self, text: str) -> None:
        super().__init__(text, None, rank=2)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        font = QFont()
        font.setPointSize(9)
        font.setBold(True)
        self.setFont(font)
        self.setBrush(_LABEL_TEXT_COLOR)
        self.setZValue(_LABEL_Z)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)


def _paint_contour_lines(
    item: QGraphicsItem,
    painter: QPainter,
    lines: list[tuple[QPainterPath, QPen]],
    widget: QWidget | None,
) -> None:
    """Stroke contour paths on ``item``: note clip (#934) and export DPI (#851).

    The one paint body of a single contour line and of the layer that holds every
    line of a map (#852). ``widget is None`` means a non-interactive paint (an
    export or a print), where a cosmetic pen would shrink to a hairline; the pen
    is then sized in scene units to the export DPI ratio.
    """
    covers = getattr(item.scene(), "annotation_covers", None)
    painter.save()
    try:
        if covers is not None:
            # #852: the clip is only built when a note's room can reach this
            # item. Mapping the plan-wide note path and subtracting it for every
            # line on every repaint was most of the map's repaint cost.
            notes = covers()
            if not notes.isEmpty() and notes.boundingRect().intersects(
                item.sceneBoundingRect()
            ):
                clip_path = QPainterPath()
                clip_path.addRect(item.boundingRect())
                clip_path = clip_path.subtracted(item.mapFromScene(notes))
                painter.setClipPath(clip_path, Qt.ClipOperation.IntersectClip)

        dpi_scale = 1.0
        if widget is None:
            from open_garden_planner.services.svg_export import logical_dpi

            base_dpi = max(SunContourItem._BASE_DPI, logical_dpi())
            scene = item.scene()
            export_dpi = getattr(scene, "_export_dpi", None) if scene is not None else None
            if isinstance(export_dpi, (int, float)) and export_dpi > base_dpi:
                dpi_scale = float(export_dpi) / base_dpi
            else:
                device = painter.device()
                if device is not None and device.logicalDpiX() > base_dpi:
                    dpi_scale = float(device.logicalDpiX()) / base_dpi
        world_scale = 1.0
        if dpi_scale > 1.0:
            world = painter.worldTransform()
            world_scale = max(
                math.hypot(world.m11(), world.m12()),
                math.hypot(world.m21(), world.m22()),
            )
            if not (math.isfinite(world_scale) and world_scale > 0.0):
                dpi_scale = 1.0
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for path, pen in lines:
            if dpi_scale > 1.0:
                pen = QPen(pen)
                pen.setCosmetic(False)
                pen.setWidthF((pen.widthF() * dpi_scale) / world_scale)
            painter.setPen(pen)
            painter.drawPath(path)
    finally:
        painter.restore()


class SunContourItem(QGraphicsPathItem):
    """Contour line that clips around authored notes (#934) and scales to export DPI (#851).

    On the interactive canvas (96 dpi), draws with a cosmetic pen (``1.6`` px
    on even hours, ``0.7`` px on odd hours). In high-DPI exports (300-dpi PNG,
    PDF, print) where a raw cosmetic pen would shrink into a faint hairline,
    switches to a non-cosmetic scene-unit pen sized to the export DPI ratio so
    PNG, SVG (scaled via ``svg_export.py``), and screen match.
    """

    _BASE_DPI = 96.0

    def __init__(
        self,
        path: QPainterPath,
        base_width_px: float = 1.6,
    ) -> None:
        super().__init__(path)
        pen = QPen(_CONTOUR_COLOR)
        pen.setCosmetic(True)  # crisp, ~constant width at any zoom
        pen.setWidthF(base_width_px)
        self.setPen(pen)

    def boundingRect(self) -> QRectF:
        return super().boundingRect().adjusted(-2.0, -2.0, 2.0, 2.0)

    def paint(
        self,
        painter: QPainter | None,
        option: QStyleOptionGraphicsItem | None,  # noqa: ARG002 - Qt's signature
        widget: QWidget | None = None,
    ) -> None:
        if painter is not None:
            _paint_contour_lines(self, painter, [(self.path(), self.pen())], widget)


class SunContourLayerItem(QGraphicsPathItem):
    """Every hour line of one map in ONE item, so one device cache serves them (#852).

    Ten to twenty separate path items each cached the whole plan at the view's
    resolution and were blitted one by one on every repaint; one layer is one
    pixmap and one blit. The paths and their two pen widths are the same ones
    ``SunContourItem`` draws; its paint body is shared through
    ``_paint_contour_lines``.
    """

    def __init__(self) -> None:
        super().__init__()
        self._lines: list[tuple[QPainterPath, QPen]] = []
        self._bounds = QRectF()

    def add_line(self, path: QPainterPath, width_px: float) -> None:
        """Add one contour; call before the layer enters a scene."""
        pen = QPen(_CONTOUR_COLOR)
        pen.setCosmetic(True)  # crisp, ~constant width at any zoom
        pen.setWidthF(width_px)
        self._lines.append((path, pen))
        self._bounds = self._bounds.united(path.boundingRect())

    def boundingRect(self) -> QRectF:
        if self._bounds.isEmpty():
            return QRectF()
        return self._bounds.adjusted(-2.0, -2.0, 2.0, 2.0)

    def paint(
        self,
        painter: QPainter | None,
        option: QStyleOptionGraphicsItem | None,  # noqa: ARG002 - Qt's signature
        widget: QWidget | None = None,
    ) -> None:
        if painter is not None and self._lines:
            _paint_contour_lines(self, painter, self._lines, widget)

    def paint_on_ground(self, painter: QPainter, _item: QGraphicsItem) -> None:
        """Paint the hour lines on a ground surface above the layer (#1031).

        Same body as the item's own paint: the painter is already in this
        layer's frame (its paths are scene cm) and clipped to the surface.
        """
        if self._lines:
            _paint_contour_lines(self, painter, self._lines, None)


class StandingMask:
    """Where something stands on the plan: a raster of every drawn object that
    stands on the ground (``canvas_scene.is_standing_object``, what it covers:
    ``grid_cover_path``) — what a label of the map keeps clear of.

    Painted once when the map is built. Asking the scene for each place a
    label might take cost 0.6 s on the food-forest example; the raster costs a
    few milliseconds and a place is a slice of it. Its cells are a quarter of
    the map's (2.5 cm), so that "touches a cell" is "touches the place" to
    within what a label's own margin allows, and a fence a few centimetres
    wide is not lost between two cells; a very large plan gets coarser cells
    (``_MASK_MAX_CELLS``).
    """

    def __init__(self, scene: QGraphicsScene, grid: HeatmapGrid) -> None:
        from .canvas_scene import collect_standing_covers

        width_cm, height_cm = grid.cols * grid.cell_cm, grid.rows * grid.cell_cm
        finest = grid.cell_cm / _MASK_CELLS_PER_MAP_CELL
        fits = math.sqrt(max(width_cm * height_cm, 1.0) / _MASK_MAX_CELLS)
        self._cell_cm = max(finest, fits)
        self._x0, self._y0 = grid.x0_cm, grid.y0_cm
        columns = max(1, math.ceil(width_cm / self._cell_cm))
        rows = max(1, math.ceil(height_cm / self._cell_cm))
        image = QImage(columns, rows, QImage.Format.Format_Grayscale8)
        image.fill(0)
        painter = QPainter(image)
        try:
            # antialiased, and any coverage counts: a cell an object only
            # touches is taken
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.scale(1.0 / self._cell_cm, 1.0 / self._cell_cm)
            painter.translate(-self._x0, -self._y0)
            white = QColor(255, 255, 255)
            for _bounds, covered in collect_standing_covers(scene):
                painter.fillPath(covered, white)
        finally:
            painter.end()
        pointer = image.constBits()
        if pointer is None:
            raise MemoryError("the raster of what stands on the plan could not be allocated")
        raw: np.ndarray = np.frombuffer(
            pointer.asstring(image.sizeInBytes()), dtype=np.uint8
        ).reshape(rows, image.bytesPerLine())[:, :columns]
        self._taken = raw > 0

    def covers(self, area: QRectF) -> bool:
        """Whether a standing object covers part of ``area`` (scene cm)."""
        rows, columns = self._taken.shape
        left = max(0, math.floor((area.left() - self._x0) / self._cell_cm))
        right = min(columns, math.ceil((area.right() - self._x0) / self._cell_cm))
        low = max(0, math.floor((area.top() - self._y0) / self._cell_cm))
        high = min(rows, math.ceil((area.bottom() - self._y0) / self._cell_cm))
        return bool(self._taken[low:high, left:right].any())


class SunHeatmapOverlayItem(QGraphicsPixmapItem):
    """Marker subclass — runtime-only, never serialized (not in the
    ``project._serialize_item`` whitelist; pinned by test)."""

    def __init__(self) -> None:
        super().__init__()
        self.setZValue(_HEATMAP_Z)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        # #852: bilinear upsampling inside each 10 cm cell plus smooth scaling of
        # the QPixmap (stored premultiplied by Qt on upload) keeps 400 % zoom
        # free of 10 cm blotches and nearest-neighbor stair-step blocks. The
        # overlay bitmap's own draw adds ~0.5 ms on family-garden at fit zoom
        # (rebuilding the image when the map changes is separate); contour and
        # label repaint overhead stays tracked on #852.
        self.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        # #1123: cache the smooth-scaled heatmap at device coordinates so
        # repaints at constant zoom blit 1:1 instead of re-running software
        # bilinear resampling across the whole viewport every frame.
        self.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)

    def paint_on_ground(self, painter: QPainter, _item: QGraphicsItem) -> None:
        """Paint the map on a ground surface drawn above the overlay (#1031).

        The caller (``CanvasScene.paint_ground_overlays``) has set the painter to
        this item's frame and clipped it to the surface's cover. A bed grouped
        with a solid is lifted above the map; it paints the overlapping part of
        the map itself, exactly as if it had stayed on the ground.
        """
        pixmap = self.pixmap()
        if pixmap.isNull():
            return
        painter.save()
        try:
            if self.transformationMode() == Qt.TransformationMode.SmoothTransformation:
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            opacity = self.opacity()
            if opacity < 1.0:
                painter.setOpacity(painter.opacity() * opacity)
            painter.drawPixmap(self.offset(), pixmap)
        finally:
            painter.restore()


class HeatmapWorker(QThread):
    """Computes one day's heatmap off the GUI thread (plain-data inputs)."""

    progress = pyqtSignal(int, int)
    success = pyqtSignal(object)  # np.ndarray sun-minutes

    def __init__(
        self,
        casters: list[IdentifiedCaster],
        lat_deg: float,
        lon_deg: float,
        day: date,
        grid: HeatmapGrid,
        parent: QObject | None = None,
        *, receivers: tuple[SunReceiver, ...] = (),
        include_sample_masks: bool = False,
        north_angle_deg: float = 0.0,
    ) -> None:
        super().__init__(parent)
        self._casters = casters
        self._receivers = receivers
        self._lat = lat_deg
        self._lon = lon_deg
        self._day = day
        self._grid = grid
        self._include_sample_masks = include_sample_masks
        self._north_angle_deg = north_angle_deg
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:  # worker thread
        # #855: porous plans count per transmittance group instead of building the
        # O(N^2) pairwise clipper partition; boundary cells are resolved exactly in
        # the core, so the map matches the weighted path cell for cell (pinned in
        # tests/integration/test_open_frame_shade.py and test_counting_shade_raster.py).
        result = compute_sun_exposure(
            self._casters,
            self._receivers,
            self._lat,
            self._lon,
            self._day,
            self._grid,
            rasterize_polygons_qimage,
            count_rasterize=count_rasterize_polygons_qimage,
            include_sample_masks=self._include_sample_masks,
            north_angle_deg=self._north_angle_deg,
            progress=lambda done, total: self.progress.emit(done, total),
            should_cancel=lambda: self._cancelled,
        )
        if result is not None and not self._cancelled:
            self.success.emit(result)


# NOTE on the sampling window: ``daylight_samples`` walks the UTC civil day.
# Far from Greenwich that window is offset against the local day, but over
# any 24 h UTC window the sun still completes one full diurnal arc, so
# per-cell daily totals are preserved to within day-to-day declination
# drift — do NOT "fix" this into a local-day loop.


class SunHeatmapController(QObject):
    """Owns the heatmap worker + overlay. Recompute on demand only."""

    started = pyqtSignal()
    progress = pyqtSignal(int, int)
    #: bool = success (False: cancelled / no location)
    finished = pyqtSignal(bool)
    exposure_changed = pyqtSignal()
    #: The map the canvas shows changed (Phase 17 L2.1, #386): a ``SunHoursMap`` when
    #: a computed map was published, None when the shown map went away (``clear``).
    #: The 3D drape listens here; ``result()`` answers the same question at any time.
    computed = pyqtSignal(object)

    def __init__(
        self,
        scene: QGraphicsScene,
        location_provider: Callable[[], dict[str, Any] | None],
        parent: QObject | None = None,
        *,
        north_provider: Callable[[], float] | None = None,
    ) -> None:
        super().__init__(parent)
        self._scene = scene
        self._location_provider = location_provider
        self._north_provider = north_provider or (lambda: 0.0)
        self.include_sample_masks: bool = False
        self._overlay: SunHeatmapOverlayItem | None = None
        self._contour_layer: SunContourLayerItem | None = None
        self._worker: HeatmapWorker | None = None
        self._grid: HeatmapGrid | None = None
        self._computed_day: date | None = None
        self._document_generation = 0
        self._result_wanted = False
        self._success_seen = False
        self.snapshot: ExposureSnapshot | None = None
        # The published map can remain visible while a different snapshot runs.
        self.displayed_snapshot: ExposureSnapshot | None = None
        self.displayed_receiver_minutes: dict[str, float] = {}
        self.receiver_minutes: dict[str, float] = {}
        self.exposure_reason = "absent"
        #: Test instrument — number of worker launches.
        self.run_count = 0
        #: Last computed minutes grid (tests / future tooltips).
        self.last_minutes: np.ndarray | None = None
        #: Grid of the last launch (cell lookup for tests / tooltips).
        self.last_grid: HeatmapGrid | None = None
        #: Runtime-only contour lines + hour labels (rebuilt on each success).
        self._contour_items: list[QGraphicsItem] = []
        #: Full daylight duration (min) of the last launched day — ramp scale.
        self._daylight_minutes: float = 0.0
        #: The map the overlay shows, as plain data (``result()``); None: none shown.
        self._shown: SunHoursMap | None = None
        #: The key of the shown map in a picture of the plan (``sun_legend``).
        self._legend_item: SunMapLegendItem | None = None
        #: The cached contour layer and the state its note clip was built from:
        #: a change in the notes (not any other edit) invalidates the cache (#852).
        self._contour_note_path = QPainterPath()
        self._contour_paint_rev: int | None = None
        self._scene.changed.connect(self._on_contour_scene_changed)

    # ── public API ─────────────────────────────────────────────

    @property
    def is_running(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    @property
    def result_pending(self) -> bool:
        """A launched compute whose result has not reached the GUI thread yet.

        Wider than ``is_running``: ``QThread.isRunning()`` turns False as soon
        as ``run()`` returns, while its ``success`` / ``finished`` are still
        queued for the GUI thread. A stale-rule check that only asks
        ``is_running`` misses that window and lets a stale map paint (L1.0
        senior review). Cleared in ``_on_worker_finished``.
        """
        return self._worker is not None

    @property
    def computed_day(self) -> date | None:
        return self._computed_day

    def result(self) -> SunHoursMap | None:
        """The map the canvas shows, as plain data — None while none is shown (Phase 17
        L2.1, #386). The SAME map: a stale one that ``invalidate_exposure`` leaves on
        screen as a preview is still the result until it is cleared or replaced; the
        3D drape lays exactly this on the ground, and the 3D probe reads its cells."""
        return self._shown

    def heatmap_visible(self) -> bool:
        overlay = self._alive_overlay()
        return overlay is not None and overlay.isVisible()

    def legend_key(self) -> SunLegendKey | None:
        """The key of the map the canvas shows — None while none is shown, and for
        a day without daylight. A map left on screen as a preview keeps its key,
        with the day it is the map of."""
        shown = self._shown
        if shown is None or not self.heatmap_visible():
            return None
        legend = sun_legend(shown.daylight_minutes)
        return None if legend is None else SunLegendKey(legend, shown.day)

    def run_for_day(self, day: date, cell_cm: float = GRID_CELL_CM) -> bool:
        """Snapshot the scene and launch the worker. False if it can't run
        (no location / a previous launch's result still pending — incl. a
        just-cancelled worker winding down, and a worker whose ``run()``
        returned while its signals are still queued; the button re-enables on
        its ``finished``). Asking ``is_running`` alone accepted a second launch
        in that queued window, and the first worker's ``finished`` then
        ``deleteLater``-ed the RUNNING second one: a Qt fatal abort, measured
        in the L1.0 senior review (unreachable from the busy-disabled button)."""
        if self.result_pending:
            return False
        location = self._location_provider()
        latitude = location.get("latitude") if isinstance(location, dict) else None
        longitude = location.get("longitude") if isinstance(location, dict) else None
        if latitude is None or longitude is None:
            return False
        width = getattr(self._scene, "width_cm", None)
        height = getattr(self._scene, "height_cm", None)
        if width is None or height is None:  # plain QGraphicsScene fallback
            rect = self._scene.sceneRect()
            x0, y0, w, h = rect.x(), rect.y(), rect.width(), rect.height()
        else:
            x0, y0, w, h = 0.0, 0.0, float(width), float(height)
        grid = HeatmapGrid.for_rect(x0, y0, w, h, cell_cm)
        north = float(self._north_provider())
        # Ramp ceiling = the worker's maximum possible accumulation. MUST use
        # the same (lat, lon, day, step) compute_heatmap samples with, or a
        # fully-sunny cell won't reach fraction 1.0 (they agree by construction
        # today: both use SAMPLE_STEP_MINUTES).
        self._daylight_minutes = float(
            len(daylight_samples(latitude, longitude, day, north_angle_deg=north))
            * SAMPLE_STEP_MINUTES
        )
        # US-E8: the heatmap sees the same date-projected plant sizes as the
        # shadow overlay and the 3D view — one growth timeline everywhere, keyed
        # on the plan's LOCAL date (L1.0's sim clock; the app passes
        # ``clock.plan_date``). Before L1.0 the overlay used the instant's UTC
        # date, which named a different day after local midnight east of UTC.
        snapshot = collect_exposure_snapshot(self._scene, location, day, north)
        x0, y0, w, h = snapshot.bounds
        receivers = tuple(receiver for receiver in snapshot.receivers
                          if x0 <= receiver.x_cm < x0 + w and y0 <= receiver.y_cm < y0 + h)
        worker = HeatmapWorker(
            list(snapshot.casters), latitude, longitude, day, grid, self,
            receivers=receivers, include_sample_masks=self.include_sample_masks,
            north_angle_deg=snapshot.north_angle_deg,
        )
        worker.progress.connect(self.progress)
        worker.success.connect(self._on_success)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        self.snapshot = snapshot
        self.receiver_minutes = {}
        self.exposure_reason = "computing"
        self._grid = grid
        self.last_grid = grid
        self._computed_day = day
        self._document_generation = getattr(self._scene, "document_generation", 0)
        self._success_seen = False
        self._result_wanted = True
        self.run_count += 1
        worker.start()
        self.started.emit()
        self.exposure_changed.emit()
        return True

    def clear(self) -> None:
        """Hide the overlay AND drop any in-flight compute.

        Cancelling matters: on a large canvas the compute takes seconds, and
        a date change / sim-off mid-compute must not let ``_on_success``
        paint an orphaned or stale-day map afterwards (senior-review P1).
        There is no result caching, so a cancelled compute buys nothing.
        """
        self._result_wanted = False
        self._success_seen = False
        self.last_minutes = None
        self.last_grid = None
        self.snapshot = None
        self.displayed_snapshot = None
        self.displayed_receiver_minutes = {}
        self.receiver_minutes = {}
        self.exposure_reason = "absent"
        self.cancel()
        overlay = self._alive_overlay()
        if overlay is not None:
            overlay.setVisible(False)
        self._clear_contours()
        self._refresh_ground_overlays()
        self.exposure_changed.emit()
        if self._shown is not None:
            self._shown = None
            self._sync_legend_item()
            self.computed.emit(None)

    def set_exposure_hint(self, text: str) -> None:
        overlay = self._alive_overlay()
        if overlay is not None and overlay.toolTip() != text:
            overlay.setToolTip(text)

    def suspend_measurements(self) -> None:
        """Withdraw badges immediately while debounced inputs are unverified."""
        if self.exposure_reason != "stale":
            self.receiver_minutes = {}
            self.exposure_reason = "stale"
            self.exposure_changed.emit()

    def restore_displayed_measurements(self) -> None:
        """Reuse the completed result after an unchanged exposure snapshot."""
        self.receiver_minutes = dict(self.displayed_receiver_minutes)
        self.exposure_reason = "ready"
        self.exposure_changed.emit()

    def invalidate_exposure(self) -> None:
        """Leave a shown overlay as a snapshot; stop publishing stale measurements."""
        self._result_wanted = False
        self._success_seen = False
        self.cancel()
        self.suspend_measurements()

    def cancel(self) -> None:
        if self._worker is not None:
            self._worker.cancel()

    def shutdown(self, timeout_ms: int = 3000) -> None:
        """Cancel + join the worker; detach & retain if still running on timeout
        so deferred-delete teardown never destroys a live QThread (#230, #1072)."""
        worker = self._worker
        self._worker = None
        if worker is not None:
            import contextlib

            from open_garden_planner.core.worker_lifecycle import retain_worker_until_finished

            worker.cancel()
            with contextlib.suppress(AttributeError, TypeError, RuntimeError):
                worker.progress.disconnect()
            with contextlib.suppress(AttributeError, TypeError, RuntimeError):
                worker.success.disconnect()
            with contextlib.suppress(AttributeError, TypeError, RuntimeError):
                worker.finished.disconnect()
            worker.setParent(None)
            if worker.isRunning():
                worker.wait(timeout_ms)
                if worker.isRunning():
                    retain_worker_until_finished(worker)

    # ── internals ──────────────────────────────────────────────

    def _on_success(self, result: SunExposureResult | np.ndarray) -> None:  # GUI thread
        grid = self._grid
        # A clear() may land between the worker's success emission and this
        # queued slot — the result is no longer wanted, don't paint it.
        if (grid is None or self._computed_day is None or not self._result_wanted
                or self._document_generation != getattr(self._scene, "document_generation", 0)):
            return
        if self.snapshot != collect_exposure_snapshot(
            self._scene, self._location_provider(), self._computed_day,
            float(self._north_provider()),
        ):
            self.invalidate_exposure()
            return
        # ndarray compatibility for existing controlled-worker tests; production
        # always emits a SunExposureResult.
        minutes = result.minutes if isinstance(result, SunExposureResult) else result
        self.receiver_minutes = dict(result.receiver_minutes) if isinstance(result, SunExposureResult) else {}
        self.displayed_receiver_minutes = dict(self.receiver_minutes)
        self.last_minutes = minutes
        image = build_heatmap_image(minutes, self._daylight_minutes)
        overlay = self._ensure_overlay()
        overlay.setPixmap(QPixmap.fromImage(image))
        # #852: the image is interpolated HEATMAP_UPSAMPLE sub-cells per axis,
        # each sample at its own sub-cell's centre, so the image covers the
        # whole grid from its origin.
        overlay.setScale(grid.cell_cm / HEATMAP_UPSAMPLE)
        overlay.setPos(grid.x0_cm, grid.y0_cm)
        overlay.setVisible(True)
        self._rebuild_contours(minutes, grid)
        self._refresh_ground_overlays()
        self._success_seen = True
        self.displayed_snapshot = self.snapshot
        self.exposure_reason = "ready"
        self.exposure_changed.emit()
        full = result if isinstance(result, SunExposureResult) else None
        self._shown = SunHoursMap(
            self._computed_day,
            grid,
            minutes,
            self._daylight_minutes,
            SAMPLE_STEP_MINUTES,
            full.samples if full is not None else (),
            full.sample_shade if full is not None else None,
            full.sample_transmittance if full is not None else None,
        )
        self._sync_legend_item()
        self.computed.emit(self._shown)

    def _on_worker_finished(self) -> None:  # GUI thread
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.deleteLater()
        if self.exposure_reason == "computing":
            self.exposure_reason = "cancelled"
            self.exposure_changed.emit()
        self.finished.emit(bool(getattr(self, "_success_seen", False)))

    def _alive_overlay(self) -> SunHeatmapOverlayItem | None:
        overlay = self._overlay
        if overlay is None:
            return None
        try:
            if overlay.scene() is not self._scene:
                self._overlay = None
                return None
        except RuntimeError:  # C++ object deleted by scene.clear()
            self._overlay = None
            return None
        return overlay

    def _ensure_overlay(self) -> SunHeatmapOverlayItem:
        overlay = self._alive_overlay()
        if overlay is None:
            overlay = SunHeatmapOverlayItem()
            self._scene.addItem(overlay)
            self._overlay = overlay
            register = getattr(self._scene, "register_ground_overlay", None)
            if register is not None:
                register(overlay)
        return overlay

    def _refresh_ground_overlays(self) -> None:
        """The map changed: repaint the surfaces drawn above it (#1031)."""
        refresh = getattr(self._scene, "refresh_ground_overlays", None)
        if refresh is not None:
            refresh()

    # ── the key in a picture of the plan ────────────────────

    def _alive_legend_item(self) -> SunMapLegendItem | None:
        item = self._legend_item
        if item is None:
            return None
        try:
            if item.scene() is not self._scene:
                self._legend_item = None
                return None
        except RuntimeError:  # C++ object deleted by scene.clear()
            self._legend_item = None
            return None
        return item

    def _sync_legend_item(self) -> None:
        """Keep ``SunMapLegendItem`` to the shown map: there while a map is
        shown, with that map's key, at the plan's south-west corner."""
        key = self.legend_key()
        item = self._alive_legend_item()
        if key is None:
            if item is not None:
                self._scene.removeItem(item)
            self._legend_item = None
            return
        if item is None:
            ground = getattr(self._scene, "CANVAS_COLOR", None)
            item = SunMapLegendItem(key, ground if isinstance(ground, QColor) else QColor("white"))
            item.setZValue(_LEGEND_Z)
            self._scene.addItem(item)
            self._legend_item = item
        else:
            item.set_legend_key(key)
        grid = self._shown.grid if self._shown is not None else None
        if grid is not None:
            item.setPos(grid.x0_cm, grid.y0_cm)

    # ── contour lines + hour labels ─────────────────────────

    def _grid_to_scene(
        self, point: tuple[float, float], grid: HeatmapGrid
    ) -> tuple[float, float]:
        """Grid (col, row) → scene cm, at the cell CENTRE (matches the raster)."""
        col, row = point
        return (
            grid.x0_cm + (col + 0.5) * grid.cell_cm,
            grid.y0_cm + (row + 0.5) * grid.cell_cm,
        )

    def _clear_contours(self) -> None:
        self._contour_layer = None
        self._contour_note_path = QPainterPath()
        self._contour_paint_rev = None
        for item in self._contour_items:
            try:
                scene = item.scene()
            except RuntimeError:  # C++ object already deleted by scene.clear()
                continue
            if scene is not None:
                unregister = getattr(scene, "unregister_ground_overlay", None)
                if unregister is not None:
                    unregister(item)
                scene.removeItem(item)
        self._contour_items = []

    def _rebuild_contours(
        self, minutes: np.ndarray, grid: HeatmapGrid
    ) -> None:
        """Draw one topographic line per whole hour of sun; labels on even hours.

        Runtime-only ``QGraphicsPathItem`` / ``SunMapLabelItem`` — not
        ``GardenItemMixin``, so ``project._serialize_item_core`` drops them. The
        lines' negative z keeps them behind what stands on the ground (above the
        ground surfaces, ``canvas_scene.GROUND_Z_RANGE``); the labels are painted
        after every item and are placed where no object stands.
        """
        self._clear_contours()
        # Contour on a softened copy so the hour lines are smooth curves, not
        # grid-aligned staircases; the fill still uses the raw minutes. Levels
        # come from the FIELD's max (not raw), so they match what's contoured:
        # the blur can flatten a sharp 1-cell peak below its own top hour.
        field = smooth_field(minutes, passes=2)
        max_minutes = float(field.max()) if field.size else 0.0
        placed_labels: list[QRectF] = []
        standing = StandingMask(self._scene, grid)
        # #852: every hour line of the map lives in one device-cached layer. The
        # line set is static between two map computations; one cache turns a
        # repaint into one blit, and Qt rebuilds it on a zoom or an export scale.
        layer = SunContourLayerItem()
        layer.setZValue(_CONTOUR_Z)
        layer.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        for threshold in hour_levels(max_minutes):
            segments = iso_segments(field, threshold)
            if not segments:
                continue
            hour = threshold // 60
            even = hour_is_labelled(hour)
            # The marching-squares segments are joined into polylines for the
            # labels (one walk, not two), but the pen's path stays in segments: a
            # cosmetic stroke of one long, self-overlapping component costs
            # several times a set of two-point subpaths (measured 34 vs 9 ms).
            polylines = stitch_segments(segments)
            path = QPainterPath()
            for start, end in segments:
                sx, sy = self._grid_to_scene(start, grid)
                ex, ey = self._grid_to_scene(end, grid)
                path.moveTo(sx, sy)
                path.lineTo(ex, ey)
            layer.add_line(path, 1.6 if even else 0.7)
            if even:
                self._label_contour(hour, polylines, grid, placed_labels, standing)
        # #852: always cached, notes or not — most bundled examples carry an
        # authored note, and leaving those uncached skipped the gain. The clip is
        # part of the cached picture; a note added, moved or deleted after the map
        # invalidates the cache (`_on_contour_scene_changed`).
        notes = getattr(self._scene, "annotation_covers", None)
        self._contour_note_path = notes() if notes is not None else QPainterPath()
        layer.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
        self._scene.addItem(layer)
        self._contour_items.append(layer)
        self._contour_layer = layer
        register = getattr(self._scene, "register_ground_overlay", None)
        if register is not None:
            register(layer)
        # Seeded AFTER the items are added: a label or layer that enters the scene
        # moves the paint revision, and the first echo must not invalidate the cache.
        self._contour_paint_rev = getattr(self._scene, "paint_revision", None)

    def _on_contour_scene_changed(self) -> None:
        """Invalidate the cached contour layer when the note clip has moved.

        A plan without notes changes on every drag; its contours do not, so its
        cache stays. ``QGraphicsItem.update()`` itself makes the scene emit
        ``changed``, so the paint revision is the echo guard: an echo at the same
        revision returns before any work. The note path is compared, not merely
        its emptiness, so an unrelated edit on a plan with a note keeps the cache
        and a moved note re-caches.
        """
        layer = self._contour_layer
        if layer is None:
            return
        paint_rev = getattr(self._scene, "paint_revision", None)
        if paint_rev is not None and paint_rev == self._contour_paint_rev:
            return
        self._contour_paint_rev = paint_rev
        notes = getattr(self._scene, "annotation_covers", None)
        current = notes() if notes is not None else QPainterPath()
        if current == self._contour_note_path:
            return
        self._contour_note_path = current
        try:
            if layer.scene() is not None:
                layer.update()
                self._refresh_ground_overlays()
        except RuntimeError:   # the C++ item is already gone
            self._contour_layer = None

    def _label_contour(
        self,
        hour: int,
        polylines: list[list[tuple[float, float]]],
        grid: HeatmapGrid,
        placed: list[QRectF],
        standing: StandingMask,
    ) -> None:
        """Distribute '{n} h' labels along each contour COMPONENT, where the
        contour is in the open (``standing``).

        Labels are spaced by arc length and skip any spot where their box would
        touch an already-placed label's box, or whose centre is within
        ``_LABEL_MIN_DIST_CM`` of an already-placed label — so labels stay
        separated both ALONG a line and ACROSS nested/parallel rings, with no
        exceptions (an isolated loop still gets one, since its candidates aren't
        near any other label). The box, not only the centre distance, decides: a
        plan wide enough makes a label's place-box wider than the minimum
        distance, and centre-only checks then let neighbouring contour levels
        stack (#1008). ``placed`` carries the boxes across all levels so nothing
        collides. No forced per-component label: a component whose candidates
        are all crowded out already has a label right beside it, and forcing one
        there was exactly what packed '14 h 14 h 14 h' onto a jagged edge
        (manual-test finding).
        """
        text = self.tr("{n} h").format(n=hour)
        # what the label covers of the plan at the zoom its place is chosen for
        # (``_NOMINAL_VIEW_PX``): half its width and height, in centimetres
        longer_side = max(grid.cols, grid.rows) * grid.cell_cm
        cm_per_px = max(longer_side, 1.0) / _NOMINAL_VIEW_PX
        box = SunMapLabelItem(text).boundingRect()
        half_w = box.width() / 2.0 * cm_per_px * _LABEL_SAFETY
        half_h = box.height() / 2.0 * cm_per_px * _LABEL_SAFETY
        spacing = _LABEL_SPACING_CM / grid.cell_cm  # contour is in grid units
        step = max(half_w, grid.cell_cm) / grid.cell_cm
        edge = _EDGE_MARGIN_PX * cm_per_px
        plan = QRectF(
            grid.x0_cm, grid.y0_cm, grid.cols * grid.cell_cm, grid.rows * grid.cell_cm
        ).adjusted(edge, edge, -edge, -edge)
        for polyline in polylines:
            for places in label_candidates_along(polyline, spacing, step):
                for point in places:
                    sx, sy = self._grid_to_scene(point, grid)
                    area = QRectF(sx - half_w, sy - half_h, 2.0 * half_w, 2.0 * half_h)
                    if not plan.contains(area):
                        continue  # at the plan's edge: under a ruler, or cut by a picture's frame
                    if standing.covers(area):
                        continue  # something stands here: the next place along the line
                    if any(area.intersects(other) for other in placed):
                        continue  # another hour's box already stands here (#1008)
                    if self._nearest_label_dist(sx, sy, placed) < _LABEL_MIN_DIST_CM:
                        continue
                    self._add_label(text, sx, sy)
                    placed.append(area)
                    break

    @staticmethod
    def _nearest_label_dist(
        x: float, y: float, placed: list[QRectF]
    ) -> float:
        if not placed:
            return float("inf")
        return min(math.hypot(x - area.center().x(), y - area.center().y()) for area in placed)

    def _add_label(self, text: str, sx: float, sy: float) -> None:
        """One hour label, centred on its place on the contour."""
        item = SunMapLabelItem(text)
        item.setPos(sx, sy)
        self._scene.addItem(item)
        self._contour_items.append(item)
