"""Vector SVG export through a recorded display list (#787).

``QSvgGenerator`` is not a faithful serializer of painter state. Measured on
Qt 6.12:

* a brush's own transform (a roof's mirrored tiles, a per-object pattern angle
  or scale) is dropped — the pattern is written without ``patternTransform``;
* a pixmap's source rectangle is ignored;
* painter clips are dropped in the default SVG Tiny 1.2 mode; in SVG 1.1 mode a
  clip that is the intersection of two clips is written as a one-unit staircase
  (``QPainter.clipPath()`` falls back to an integer region), and
  ``QSvgRenderer`` ignores ``clip-path`` altogether.

So the scene is not painted into the generator directly. It is painted into a
recording paint engine, which keeps every draw call with the painter state it
was made under — including the exact clip as a path. The recording is then
replayed into the generator with the three things it cannot express rewritten
as things it can:

* a clipped fill is written as the fill's outline intersected with the clip —
  plain geometry, no clip needed;
* a clipped stroke inside a rectangular clip is written as its centre line cut
  to the clip and stroked; a stroke that grazes the clip edge, has an untouched
  non-flat cap or a non-uniform transform keeps the exact filled outline;
* a brush transform is moved into the world transform, which the generator
  does write.

Only a clipped picture or a clipped piece of text keeps a real ``<clipPath>``
(written exactly, in SVG 1.1 mode). Every painter is covered because the
recorder sits below ``QPainter``: nothing in an item's ``paint`` has to know it
is being exported.
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import (
    QBrush,
    QFont,
    QFontDatabase,
    QGuiApplication,
    QImage,
    QPaintDevice,
    QPaintEngine,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPixmap,
    QPolygonF,
    QTransform,
)
from PyQt6.QtSvg import QSvgGenerator

_LOG = logging.getLogger(__name__)

#: User units per inch of an exported SVG. A drawing is written at print
#: resolution, so a picture rasterised for the painter's scale (a plant sprite,
#: a texture tile) is as sharp in the SVG as in a 300-dpi PNG, and a
#: constant-pixel-size label or hairline is the size it has there.
SVG_UNITS_PER_INCH = 300

#: The finest a picture may be embedded: one bitmap pixel per user unit, i.e.
#: 300 dpi — the resolution the drawing is written at (``SVG_UNITS_PER_INCH``).
#:
#: The canvas rasterises a sprite at ``core.raster_resolution.raster_level``,
#: which rounds the painter's scale UP to a power of two so one pixmap serves a
#: whole zoom level. Right for a canvas, wasteful for a print file: measured on
#: the bundled examples at a 30 cm page (#850), the level sat above the page's own
#: scale, so every plant sprite carried 1.33-1.37x the pixels that page shows in
#: the family garden, 1.26-1.69x in the food forest, and 1.00-1.13x (nearly
#: nothing to cut) in the raised bed and the balcony. A picture is fitted to this
#: ratio before it is written; a shadow feather, already one pixel per unit, is
#: untouched.
PICTURE_PIXELS_PER_UNIT = 1.0

_FALLBACK_LOGICAL_DPI = 96.0
_EPSILON = 1e-6
#: Transform kinds that keep an axis-aligned rectangle axis-aligned.
_AXIS_ALIGNED = frozenset({
    QTransform.TransformationType.TxNone,
    QTransform.TransformationType.TxTranslate,
    QTransform.TransformationType.TxScale,
})

#: Font families that are serif; every other proportional family falls back to
#: ``sans-serif`` and every fixed-pitch one to ``monospace``.
_SERIF_FAMILIES = frozenset({
    "times new roman", "times", "georgia", "cambria", "garamond", "palatino",
    "palatino linotype", "book antiqua", "constantia", "dejavu serif",
    "liberation serif", "noto serif", "baskerville", "didot",
})
#: A family is fixed-pitch when the font database says so, or — where the
#: family is not installed — when its name does.
_MONOSPACE_WORDS = ("mono", "courier", "consolas", "typewriter")


def logical_dpi() -> float:
    """The resolution Qt lays text out at when no paint device is given."""
    screen = QGuiApplication.primaryScreen()
    if screen is None:
        return _FALLBACK_LOGICAL_DPI
    dpi = float(screen.logicalDotsPerInchY())
    return dpi if dpi > 0 else _FALLBACK_LOGICAL_DPI


# ---------------------------------------------------------------------------
# Recording
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Clip:
    """A clip in device coordinates; ``rect`` is set when it is a plain rectangle."""

    path: QPainterPath
    rect: QRectF | None

    def contains(self, bounds: QRectF) -> bool:
        if self.rect is not None:
            grown = self.rect.adjusted(-_EPSILON, -_EPSILON, _EPSILON, _EPSILON)
            return grown.contains(bounds)
        return bool(self.path.contains(bounds))


@dataclass(frozen=True)
class _State:
    transform: QTransform
    pen: QPen
    brush: QBrush
    brush_origin: QPointF
    opacity: float
    clip: _Clip | None


@dataclass(frozen=True)
class _ShapeOp:
    state: _State
    path: QPainterPath
    fillable: bool


@dataclass(frozen=True)
class _PixmapOp:
    state: _State
    target: QRectF
    pixmap: QPixmap


@dataclass(frozen=True)
class _TextOp:
    state: _State
    position: QPointF
    text: str
    font: QFont
    bounds: QRectF


def _rect_of(path: QPainterPath) -> QRectF | None:
    """*path* as a rectangle, or None when it is any other shape."""
    count = path.elementCount()
    if count not in (4, 5):
        return None
    points = [path.elementAt(index) for index in range(count)]
    if any(point.isCurveTo() for point in points):
        return None
    if count == 5 and (abs(points[0].x - points[4].x) > _EPSILON
                       or abs(points[0].y - points[4].y) > _EPSILON):
        return None
    corners = points[:4]
    for first, second in zip(corners, corners[1:] + corners[:1], strict=True):
        if abs(first.x - second.x) > _EPSILON and abs(first.y - second.y) > _EPSILON:
            return None
    bounds = path.boundingRect()
    return bounds if bounds.width() > 0 and bounds.height() > 0 else None


def _intersect(first: _Clip | None, second: _Clip) -> _Clip:
    """The intersection of two clips, exact whenever one is a rectangle around the other."""
    if first is None:
        return second
    if first.rect is not None and second.rect is not None:
        both = first.rect.intersected(second.rect)
        path = QPainterPath()
        path.addRect(both)
        return _Clip(path, both)
    if first.contains(second.path.boundingRect()):
        return second
    if second.contains(first.path.boundingRect()):
        return first
    return _Clip(first.path.intersected(second.path), None)


class _RecordingEngine(QPaintEngine):
    """Keeps every draw call together with the painter state it was made under."""

    # What ``QSvgGenerator``'s own engine declares: QPainter then prepares the
    # same calls for the recorder as it would for the generator.
    _FEATURES = (
        QPaintEngine.PaintEngineFeature.AllFeatures
        & ~QPaintEngine.PaintEngineFeature.PerspectiveTransform
        & ~QPaintEngine.PaintEngineFeature.ConicalGradientFill
        & ~QPaintEngine.PaintEngineFeature.PorterDuff
    )

    def __init__(self) -> None:
        super().__init__(self._FEATURES)
        self.ops: list[_ShapeOp | _PixmapOp | _TextOp] = []
        self._reset()

    def _reset(self) -> None:
        self._transform = QTransform()
        self._pen = QPen(Qt.PenStyle.NoPen)
        self._brush = QBrush(Qt.BrushStyle.NoBrush)
        self._brush_origin = QPointF()
        self._opacity = 1.0
        self._clips: list[_Clip] = []
        self._clip_enabled = False
        self._snapshot: _State | None = None

    # -- QPaintEngine ------------------------------------------------------

    def begin(self, _device: QPaintDevice | None) -> bool:
        self.ops = []
        self._reset()
        return True

    def end(self) -> bool:
        return True

    def type(self) -> QPaintEngine.Type:
        return QPaintEngine.Type.User

    def updateState(self, state: Any) -> None:
        dirty = QPaintEngine.DirtyFlag
        flags = state.state()
        self._snapshot = None
        if flags & dirty.DirtyTransform:
            self._transform = QTransform(state.transform())
        if flags & dirty.DirtyPen:
            self._pen = QPen(state.pen())
        if flags & dirty.DirtyBrush:
            self._brush = QBrush(state.brush())
        if flags & dirty.DirtyBrushOrigin:
            self._brush_origin = QPointF(state.brushOrigin())
        if flags & dirty.DirtyOpacity:
            self._opacity = float(state.opacity())
        if flags & (dirty.DirtyClipPath | dirty.DirtyClipRegion):
            self._update_clip(state, bool(flags & dirty.DirtyClipPath))
        if flags & dirty.DirtyClipEnabled:
            self._clip_enabled = bool(state.isClipEnabled())

    def _update_clip(self, state: Any, is_path: bool) -> None:
        operation = state.clipOperation()
        if operation == Qt.ClipOperation.NoClip:
            self._clips = []
            self._clip_enabled = False
            return
        if is_path:
            local = QPainterPath(state.clipPath())
        else:
            local = QPainterPath()
            local.addRegion(state.clipRegion())
        # The transform that came with THIS clip: on QPainter.restore() the
        # saved clips are replayed, each with the matrix it was set under.
        matrix = QTransform(state.transform())
        path = matrix.map(local)
        rect = _rect_of(path) if matrix.type() in _AXIS_ALIGNED else None
        clip = _Clip(path, rect)
        if operation == Qt.ClipOperation.ReplaceClip:
            self._clips = [clip]
        else:
            self._clips.append(clip)
        self._clip_enabled = True

    def drawPath(self, path: QPainterPath) -> None:
        self.ops.append(_ShapeOp(self._state(), QPainterPath(path), True))

    def drawPolygon(self, points: Any, mode: QPaintEngine.PolygonDrawMode) -> None:
        polygon = QPolygonF([QPointF(point) for point in points])
        if polygon.isEmpty():
            return
        path = QPainterPath()
        path.addPolygon(polygon)
        if mode == QPaintEngine.PolygonDrawMode.PolylineMode:
            self.ops.append(_ShapeOp(self._state(), path, False))
            return
        path.closeSubpath()
        if mode == QPaintEngine.PolygonDrawMode.WindingMode:
            path.setFillRule(Qt.FillRule.WindingFill)
        self.ops.append(_ShapeOp(self._state(), path, True))

    def drawPixmap(self, target: QRectF, pixmap: QPixmap, source: QRectF) -> None:
        whole = QRectF(0, 0, pixmap.width(), pixmap.height())
        # QSvgGenerator ignores a source rectangle: hand it the cut-out itself.
        picture = QPixmap(pixmap) if source == whole else pixmap.copy(source.toAlignedRect())
        self.ops.append(_PixmapOp(self._state(), QRectF(target), picture))

    def drawImage(self, target: QRectF, image: QImage, source: QRectF, _flags: Any = None) -> None:
        self.drawPixmap(target, QPixmap.fromImage(image), source)

    def drawTextItem(self, position: QPointF, item: Any) -> None:
        text = item.text()
        if not text:
            return
        bounds = QRectF(position.x(), position.y() - item.ascent(),
                        item.width(), item.ascent() + item.descent())
        self.ops.append(_TextOp(self._state(), QPointF(position), text, QFont(item.font()), bounds))

    # -- state -------------------------------------------------------------

    def _state(self) -> _State:
        if self._snapshot is None:
            clip: _Clip | None = None
            if self._clip_enabled:
                for one in self._clips:
                    clip = _intersect(clip, one)
            self._snapshot = _State(
                QTransform(self._transform), QPen(self._pen), QBrush(self._brush),
                QPointF(self._brush_origin), self._opacity, clip,
            )
        return self._snapshot


class _RecordingDevice(QPaintDevice):
    """A paint device of *width* x *height* units that records what is painted on it."""

    def __init__(self, width: float, height: float, units_per_inch: float) -> None:
        super().__init__()
        self._width = width
        self._height = height
        self._units_per_inch = units_per_inch
        self._dpi = round(logical_dpi())
        self.engine = _RecordingEngine()

    def paintEngine(self) -> QPaintEngine:
        return self.engine

    def metric(self, metric: QPaintDevice.PaintDeviceMetric) -> int:
        kind = QPaintDevice.PaintDeviceMetric
        if metric == kind.PdmWidth:
            return max(1, round(self._width))
        if metric == kind.PdmHeight:
            return max(1, round(self._height))
        if metric == kind.PdmWidthMM:
            return max(1, round(self._width / self._units_per_inch * 25.4))
        if metric == kind.PdmHeightMM:
            return max(1, round(self._height / self._units_per_inch * 25.4))
        # Logical resolution as a QImage has it: text is laid out for it.
        if metric in (kind.PdmDpiX, kind.PdmDpiY, kind.PdmPhysicalDpiX, kind.PdmPhysicalDpiY):
            return self._dpi
        if metric == kind.PdmDepth:
            return 32
        if metric == kind.PdmNumColors:
            return 2**24
        if metric == kind.PdmDevicePixelRatio:
            return 1
        if metric == kind.PdmDevicePixelRatioScaled:
            return int(QPaintDevice.devicePixelRatioFScale())
        return super().metric(metric)


# ---------------------------------------------------------------------------
# Replay
# ---------------------------------------------------------------------------

def _has_own_frame(brush: QBrush, origin: QPointF) -> bool:
    """True when *brush* paints in a frame of its own that the generator drops."""
    if brush.style() in (Qt.BrushStyle.NoBrush, Qt.BrushStyle.SolidPattern):
        return False
    return not brush.transform().isIdentity() or not origin.isNull()


def _replay_fill(painter: QPainter, state: _State, path: QPainterPath) -> None:
    brush, clip = state.brush, state.clip
    clipped = clip is not None and not clip.contains(state.transform.mapRect(path.boundingRect()))
    world = state.transform
    if _has_own_frame(brush, state.brush_origin):
        world = brush.transform() * QTransform.fromTranslate(
            state.brush_origin.x(), state.brush_origin.y()) * state.transform
        brush = QBrush(brush)
        brush.setTransform(QTransform())
    elif not clipped:
        painter.setWorldTransform(world)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(brush)
        painter.drawPath(path)
        return
    outline = state.transform.map(path)
    if clipped and clip is not None:
        outline = outline.intersected(clip.path)
    if outline.isEmpty():
        return
    inverse, invertible = world.inverted()
    if not invertible:
        return
    painter.setWorldTransform(world)
    painter.setBrushOrigin(QPointF())
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(brush)
    painter.drawPath(inverse.map(outline))


def _cosmetic_to_device_pen(pen: QPen, cosmetic_scale: float) -> QPen:
    """Convert a screen-pixel cosmetic pen to a non-cosmetic SVG-unit pen (#851)."""
    device_pen = QPen(pen)
    device_pen.setCosmetic(False)
    width_px = pen.widthF() if pen.widthF() > 0.0 else 1.0
    device_pen.setWidthF(width_px * cosmetic_scale)
    return device_pen


def _split_subpaths(path: QPainterPath) -> list[QPainterPath]:
    """Split *path* into individual subpaths starting at each ``MoveToElement`` (#1029)."""
    count = path.elementCount()
    if count == 0:
        return []
    subpaths: list[QPainterPath] = []
    current: QPainterPath | None = None
    i = 0
    while i < count:
        el = path.elementAt(i)
        if el.type == QPainterPath.ElementType.MoveToElement:
            if current is not None and current.elementCount() > 0:
                subpaths.append(current)
            current = QPainterPath()
            current.moveTo(el.x, el.y)
            i += 1
        elif el.type == QPainterPath.ElementType.LineToElement:
            if current is None:
                current = QPainterPath()
                current.moveTo(el.x, el.y)
            else:
                current.lineTo(el.x, el.y)
            i += 1
        elif el.type == QPainterPath.ElementType.CurveToElement and i + 2 < count:
            c1 = path.elementAt(i + 1)
            c2 = path.elementAt(i + 2)
            if current is None:
                current = QPainterPath()
            current.cubicTo(el.x, el.y, c1.x, c1.y, c2.x, c2.y)
            i += 3
        else:
            i += 1
    if current is not None and current.elementCount() > 0:
        subpaths.append(current)
    return subpaths


def _clip_axis_aligned_segment(
    mapped: QPainterPath,
    clip_rect: QRectF,
    half_w: float,
    *,
    flat_cap: bool = True,
) -> tuple[float, float, float, float] | None:
    """Clip a single straight horizontal/vertical segment to *clip_rect* with exact coverage (#1029).

    Returns ``(x1, y1, x2, y2)`` when the clipped stroke with ``FlatCap`` is
    pixel-identical to ``createStroke().intersected(clip_rect)``; returns ``None``
    when the subpath is curved, oblique, multi-segment, runs within ``half_w``
    of the parallel clip edge, or has an untouched non-``FlatCap`` endpoint
    inside the clip (so the caller falls back to the exact outline fill and
    preserves the interior cap).
    """
    if mapped.elementCount() != 2:
        return None
    e0, e1 = mapped.elementAt(0), mapped.elementAt(1)
    if (
        e0.type != QPainterPath.ElementType.MoveToElement
        or e1.type != QPainterPath.ElementType.LineToElement
    ):
        return None
    x0, y0, x1, y1 = float(e0.x), float(e0.y), float(e1.x), float(e1.y)
    left, right = clip_rect.left(), clip_rect.right()
    top, bottom = clip_rect.top(), clip_rect.bottom()
    if abs(y0 - y1) <= _EPSILON:
        y = 0.5 * (y0 + y1)
        if y - half_w < top - _EPSILON or y + half_w > bottom + _EPSILON:
            return None
        lo, hi = (x0, x1) if x0 <= x1 else (x1, x0)
        lo_clipped = lo < left - _EPSILON
        hi_clipped = hi > right + _EPSILON
        if not flat_cap and (not lo_clipped or not hi_clipped):
            return None
        clo, chi = max(lo, left), min(hi, right)
        if chi <= clo + _EPSILON:
            return None
        return (clo, y, chi, y) if x0 <= x1 else (chi, y, clo, y)
    if abs(x0 - x1) <= _EPSILON:
        x = 0.5 * (x0 + x1)
        if x - half_w < left - _EPSILON or x + half_w > right + _EPSILON:
            return None
        lo, hi = (y0, y1) if y0 <= y1 else (y1, y0)
        lo_clipped = lo < top - _EPSILON
        hi_clipped = hi > bottom + _EPSILON
        if not flat_cap and (not lo_clipped or not hi_clipped):
            return None
        clo, chi = max(lo, top), min(hi, bottom)
        if chi <= clo + _EPSILON:
            return None
        return (x, clo, x, chi) if y0 <= y1 else (x, chi, x, clo)
    return None


def _stroke_half_width(pen: QPen, transform: QTransform, cosmetic_scale: float) -> float:
    if pen.isCosmetic():
        width_px = pen.widthF() if pen.widthF() > 0.0 else 1.0
        return 0.5 * width_px * cosmetic_scale
    scale = max(
        math.hypot(transform.m11(), transform.m12()),
        math.hypot(transform.m21(), transform.m22()),
    )
    width = pen.widthF() if pen.widthF() > 0.0 else 1.0
    return 0.5 * width * scale


def _draw_editable_stroke(
    painter: QPainter, state: _State, path: QPainterPath, cosmetic_scale: float
) -> None:
    pen = state.pen
    if pen.isCosmetic():
        painter.setWorldTransform(QTransform())
        painter.setPen(_cosmetic_to_device_pen(pen, cosmetic_scale))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(state.transform.map(path))
        return
    painter.setWorldTransform(state.transform)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)


def _draw_clipped_outline(
    painter: QPainter,
    state: _State,
    path: QPainterPath,
    clip: _Clip,
    cosmetic_scale: float,
) -> None:
    pen = state.pen
    if pen.isCosmetic():
        device_pen = _cosmetic_to_device_pen(pen, cosmetic_scale)
        outline = QPainterPathStroker(device_pen).createStroke(state.transform.map(path))
    else:
        outline = state.transform.map(QPainterPathStroker(pen).createStroke(path))
    outline.setFillRule(Qt.FillRule.WindingFill)
    outline = outline.intersected(clip.path)
    if outline.isEmpty():
        return
    painter.setWorldTransform(QTransform())
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(pen.brush())
    painter.drawPath(outline)


def _clip_segment_params(
    p0: QPointF, p1: QPointF, rect: QRectF
) -> tuple[float, float] | None:
    """The parameter interval of ``p0``→``p1`` inside ``rect`` (Liang-Barsky)."""
    dx, dy = p1.x() - p0.x(), p1.y() - p0.y()
    t0, t1 = 0.0, 1.0
    for p, q in (
        (-dx, p0.x() - rect.left()),
        (dx, rect.right() - p0.x()),
        (-dy, p0.y() - rect.top()),
        (dy, rect.bottom() - p0.y()),
    ):
        if abs(p) <= _EPSILON:
            if q < 0.0:
                return None
            continue
        r = q / p
        if p < 0.0:
            t0 = max(t0, r)
        else:
            t1 = min(t1, r)
        if t0 > t1:
            return None
    if t1 - t0 <= _EPSILON:
        return None
    return t0, t1


def _clip_polyline_with_distances(
    points: list[QPointF], rect: QRectF
) -> list[tuple[list[QPointF], float, float]]:
    """One open polyline's parts inside ``rect`` with their arc-length interval.

    No closing chord and no clip-border edge. The distances run from the
    polyline's first point, so a caller can keep a dash pattern's phase across
    the pieces (#1029).
    """
    pieces: list[tuple[list[QPointF], float, float]] = []
    current: list[QPointF] = []
    current_start = 0.0
    current_end = 0.0

    def flush() -> None:
        nonlocal current
        if len(current) >= 2:
            pieces.append((current, current_start, current_end))
        current = []

    walk = 0.0
    for p0, p1 in zip(points, points[1:], strict=False):
        dx, dy = p1.x() - p0.x(), p1.y() - p0.y()
        length = math.hypot(dx, dy)
        params = _clip_segment_params(p0, p1, rect)
        if params is None:
            flush()
        else:
            t0, t1 = params
            a = QPointF(p0.x() + t0 * dx, p0.y() + t0 * dy)
            b = QPointF(p0.x() + t1 * dx, p0.y() + t1 * dy)
            if (
                current
                and abs(current[-1].x() - a.x()) <= _EPSILON
                and abs(current[-1].y() - a.y()) <= _EPSILON
            ):
                current.append(b)
                current_end = walk + t1 * length
            else:
                flush()
                current = [a, b]
                current_start = walk + t0 * length
                current_end = walk + t1 * length
        walk += length
    flush()
    return pieces


def _is_uniform_transform(transform: QTransform) -> bool:
    """Whether the transform scales both axes alike (including rotation and reflection)."""
    a, b, c, d = transform.m11(), transform.m12(), transform.m21(), transform.m22()
    return (
        abs((a * a + b * b) - (c * c + d * d)) <= _EPSILON
        and abs(a * c + b * d) <= _EPSILON
    )


#: How far the shrunk clip may cut along the centre line before the flat cap's
#: missing wedge stops being a small endpoint error, in half stroke widths.
#: Measured on the export's own strokes: a 45° cut loses ~3% of the stroke, a
#: 20° cut ~5%, and a 3° cut 82% — the shallow case must keep the outline.
_MAX_CUT_REACH = 3.0


def _draw_clipped_centerline(
    painter: QPainter,
    state: _State,
    path: QPainterPath,
    clip: _Clip,
    half_w: float,
) -> bool:
    """Stroke ``path`` clipped to a rectangular clip, keeping it an editable stroke.

    The centre line is clipped as a 1-D path against the clip shrunk by half the
    stroke width: each line segment is cut by Liang–Barsky and each curve is
    flattened to the same polyline before that. Only original pieces inside the
    rectangle are emitted — no closing chord and no stroke along the clip's border,
    which ``QPainterPath.intersected`` would add because it treats both paths as
    filled regions. An oblique or curved cut ends in a flat cap rather than the
    outline's exact angled edge: the issue's accepted "small endpoint error". A
    non-solid pen keeps its dash pattern, and its phase is carried from the
    original subpath's start.

    Returns False when the accepted error would not be small — a subpath that
    grazes either half of the border band (the flat cap would drop it entirely),
    a subpath that leaves and re-enters the band, or a cut that runs more than
    ``_MAX_CUT_REACH`` half-widths along the edge (a shallow crossing, measured
    at 82% of the stroke lost at ~3°) — and the caller falls back to the exact
    outline. Also returns False when no rectangle or no uniform scale is
    available, for a non-solid pen whose cap style is not flat (Qt draws that cap
    on every dash and dot), or for a non-solid brush.
    """
    rect = clip.rect
    if rect is None:
        return False
    if not (state.pen.isCosmetic() or _is_uniform_transform(state.transform)):
        return False
    if half_w <= _EPSILON:
        return False
    if state.pen.brush().style() != Qt.BrushStyle.SolidPattern:
        # The brush would lose its own frame when the world transform is reset.
        return False
    if (
        state.pen.style() != Qt.PenStyle.SolidLine
        and state.pen.capStyle() != Qt.PenCapStyle.FlatCap
    ):
        # Qt draws capStyle() on both ends of EVERY dash and dot; forcing a flat
        # cap would strip it (measured: 39% of a square-capped dot line lost).
        # The exact outline keeps the dashes and their caps.
        return False
    inner = rect.adjusted(half_w, half_w, -half_w, -half_w)
    if inner.width() <= _EPSILON or inner.height() <= _EPSILON:
        return False
    # A stroke paints ink inside `rect` whenever its centre line enters `outer`.
    # Looking only at `rect` would silently skip a bar whose centre line runs in
    # the band just outside the edge while its inside half is visible (#1029).
    outer = rect.adjusted(-half_w, -half_w, half_w, half_w)
    seam = outer.adjusted(-_EPSILON, -_EPSILON, _EPSILON, _EPSILON)
    if state.pen.capStyle() != Qt.PenCapStyle.FlatCap:
        # A round or square cap on an endpoint the clip does not touch would be
        # lost by stroking the clipped centre line; the exact outline keeps it.
        for subpath in _split_subpaths(path):
            mapped_sub = state.transform.map(subpath)
            if mapped_sub.elementCount() == 0:
                continue
            for endpoint in (mapped_sub.elementAt(0),
                             mapped_sub.elementAt(mapped_sub.elementCount() - 1)):
                if inner.contains(QPointF(endpoint.x, endpoint.y)):
                    return False
    reach_limit = _MAX_CUT_REACH * half_w
    pieces: list[tuple[list[QPointF], float]] = []
    for polygon in path.toSubpathPolygons(state.transform):
        mapped_points = [polygon[index] for index in range(len(polygon))]
        closed = (
            len(mapped_points) > 2
            and abs(mapped_points[0].x() - mapped_points[-1].x()) <= _EPSILON
            and abs(mapped_points[0].y() - mapped_points[-1].y()) <= _EPSILON
        )
        if closed and seam.contains(mapped_points[0]):
            # Clipping splits the loop at its start vertex, so the flat caps of
            # the two pieces notch that corner join (measured 6-24% lost). The
            # exact outline keeps the join.
            return False
        inside_outer = _clip_polyline_with_distances(mapped_points, outer)
        if not inside_outer:
            continue
        inside_rect = _clip_polyline_with_distances(mapped_points, rect)
        inside_inner = _clip_polyline_with_distances(mapped_points, inner)
        for _outer_piece, outer_start, outer_end in inside_outer:
            rect_matches = [
                (rect_piece, rect_start, rect_end)
                for rect_piece, rect_start, rect_end in inside_rect
                if rect_start >= outer_start - _EPSILON
                and rect_end <= outer_end + _EPSILON
            ]
            inner_matches = [
                (inner_piece, inner_start, inner_end)
                for inner_piece, inner_start, inner_end in inside_inner
                if inner_start >= outer_start - _EPSILON
                and inner_end <= outer_end + _EPSILON
            ]
            if len(rect_matches) != 1 or len(inner_matches) != 1:
                # This visible part of the subpath has no exactly-one centre-line
                # piece inside the shrunk clip: it lies wholly in one of the
                # half-width bands, or the line leaves and re-enters the band.
                # Stroking would drop ink; the exact outline keeps it.
                return False
            _rect_piece, rect_start, rect_end = rect_matches[0]
            inner_piece, inner_start, inner_end = inner_matches[0]
            if (
                rect_start - outer_start > reach_limit + _EPSILON
                or inner_start - rect_start > reach_limit + _EPSILON
                or rect_end - inner_end > reach_limit + _EPSILON
                or outer_end - rect_end > reach_limit + _EPSILON
            ):
                # A shallow cut spends far too long in either half of the border
                # band; the missing wedge is no longer a small endpoint error.
                # All four distances are checked so a leg running along the outer
                # band (a connected L-polyline or rectangle edge) cannot pass.
                return False
            pieces.append((inner_piece, inner_start))
    if not pieces:
        return False
    device_pen = QPen(state.pen)
    device_pen.setCosmetic(False)
    device_pen.setWidthF(2.0 * half_w)
    # The cut ends are flat; a round/square cap belongs to an untouched endpoint
    # inside the clip, and those rare paths fall back to the exact outline.
    device_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    painter.setWorldTransform(QTransform())
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if state.pen.style() == Qt.PenStyle.SolidLine:
        clipped = QPainterPath()
        for piece, _start in pieces:
            clipped.moveTo(piece[0])
            for point in piece[1:]:
                clipped.lineTo(point)
        painter.setPen(device_pen)
        painter.drawPath(clipped)
        return True
    # A dash pattern runs continuously along the original subpath. Each clipped
    # piece starts that far into the pattern, so carry the phase instead of
    # restarting every dash at the clip edge (measured: 60% of the dashes were
    # out of phase when the offset was dropped, #1029).
    width = 2.0 * half_w
    base_offset = state.pen.dashOffset()
    for piece, start in pieces:
        piece_path = QPainterPath()
        piece_path.moveTo(piece[0])
        for point in piece[1:]:
            piece_path.lineTo(point)
        device_pen.setDashOffset(base_offset + start / width)
        painter.setPen(device_pen)
        painter.drawPath(piece_path)
    return True


def _replay_stroke(
    painter: QPainter,
    state: _State,
    path: QPainterPath,
    *,
    cosmetic_scale: float = 1.0,
) -> None:
    pen, clip = state.pen, state.clip
    centre_line = state.transform.mapRect(path.controlPointRect())
    if clip is None or clip.contains(centre_line):
        _draw_editable_stroke(painter, state, path, cosmetic_scale)
        return
    # QSvgRenderer composites intersecting translucent subpaths even when they
    # share one SVG stroke. A filled outline gives the coverage of the original draw.
    subpaths = _split_subpaths(path)
    if len(subpaths) > 1 and (state.opacity < 1.0 or pen.color().alpha() < 255):
        _draw_clipped_outline(painter, state, path, clip, cosmetic_scale)
        return
    can_clip_segment = (
        clip.rect is not None
        and pen.style() == Qt.PenStyle.SolidLine
        and pen.brush().style() == Qt.BrushStyle.SolidPattern
        and (
            pen.isCosmetic()
            or (
                state.transform.type() in _AXIS_ALIGNED
                and abs(abs(state.transform.m11()) - abs(state.transform.m22())) <= _EPSILON
            )
        )
    )
    half_w = _stroke_half_width(pen, state.transform, cosmetic_scale)
    if not can_clip_segment:
        if _draw_clipped_centerline(painter, state, path, clip, half_w):
            return
        _draw_clipped_outline(painter, state, path, clip, cosmetic_scale)
        return
    clip_rect = clip.rect
    assert clip_rect is not None  # can_clip_segment refused a clip without one
    clipped = QPainterPath()
    for sub in subpaths:
        seg = _clip_axis_aligned_segment(
            state.transform.map(sub),
            clip_rect,
            half_w,
            flat_cap=pen.capStyle() == Qt.PenCapStyle.FlatCap,
        )
        if seg is None:
            # An oblique or curved piece: keep the stroke editable with the general
            # centre-line clip instead of falling all the way back to a filled outline.
            if _draw_clipped_centerline(painter, state, path, clip, half_w):
                return
            _draw_clipped_outline(painter, state, path, clip, cosmetic_scale)
            return
        clipped.moveTo(seg[0], seg[1])
        clipped.lineTo(seg[2], seg[3])

    device_pen = QPen(pen)
    device_pen.setCosmetic(False)
    device_pen.setWidthF(2.0 * half_w)
    device_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    painter.setWorldTransform(QTransform())
    painter.setPen(device_pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(clipped)


def _explicit_font(font: QFont) -> QFont:
    """*font* with every property that an SVG states set by hand.

    A font handed out by a text layout (a ``QGraphicsTextItem``'s) can carry no
    record of which of its properties were set. ``QPainter.setFont`` resolves
    such a font against the device's default font and every property is lost:
    measured, a 28 pt Arial note was written as the 9 pt application font.
    Underline and strike-out are left off: they arrive as shapes of their own.
    """
    explicit = QFont()
    explicit.setFamilies(font.families())
    if font.pixelSize() > 0:
        explicit.setPixelSize(font.pixelSize())
    elif font.pointSizeF() > 0:
        explicit.setPointSizeF(font.pointSizeF())
    explicit.setWeight(font.weight())
    explicit.setStyle(font.style())
    if font.letterSpacing() != 0:
        explicit.setLetterSpacing(font.letterSpacingType(), font.letterSpacing())
    return explicit


def _with_clip(painter: QPainter, state: _State, bounds: QRectF) -> bool:
    """Set a real clip for something that cannot be cut to shape; True when one was set."""
    clip = state.clip
    if clip is None or clip.contains(state.transform.mapRect(bounds)):
        return False
    painter.setWorldTransform(QTransform())
    painter.setClipPath(clip.path)
    return True


def _replay(
    ops: list[_ShapeOp | _PixmapOp | _TextOp],
    painter: QPainter,
    *,
    cosmetic_scale: float = 1.0,
) -> None:
    for op in ops:
        state = op.state
        painter.setOpacity(state.opacity)
        if isinstance(op, _ShapeOp):
            fills = op.fillable and state.brush.style() != Qt.BrushStyle.NoBrush
            strokes = state.pen.style() != Qt.PenStyle.NoPen
            plain = (
                not _has_own_frame(state.brush, state.brush_origin)
                and not state.pen.isCosmetic()
                and (state.clip is None
                     or state.clip.contains(state.transform.mapRect(op.path.boundingRect())))
            )
            if plain and op.fillable:
                # Nothing the generator cannot express: one draw, as painted.
                painter.setWorldTransform(state.transform)
                painter.setPen(state.pen)
                painter.setBrush(state.brush)
                painter.drawPath(op.path)
                continue
            if fills:
                _replay_fill(painter, state, op.path)
            if strokes:
                _replay_stroke(painter, state, op.path, cosmetic_scale=cosmetic_scale)
        elif isinstance(op, _PixmapOp):
            clipped = _with_clip(painter, state, op.target)
            painter.setWorldTransform(state.transform)
            painter.drawPixmap(op.target, op.pixmap,
                               QRectF(0, 0, op.pixmap.width(), op.pixmap.height()))
            if clipped:
                painter.setClipping(False)
        else:
            clipped = _with_clip(painter, state, op.bounds)
            painter.setWorldTransform(state.transform)
            painter.setPen(state.pen)
            painter.setFont(_explicit_font(op.font))
            painter.drawText(op.position, op.text)
            if clipped:
                painter.setClipping(False)


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------

def generic_font_family(family: str) -> str:
    """The SVG generic family a font family falls back to (serif, monospace, sans-serif).

    One rule for the export's ``font-family`` fallback and for anything that must
    measure the same fallback before writing (the succession badge, #1029): a
    substituted family measured with a different generic would overflow its box.
    """
    name = family.lower()
    if name in _SERIF_FAMILIES or ("serif" in name and "sans" not in name):
        return "serif"
    if any(word in name for word in _MONOSPACE_WORDS) or QFontDatabase.isFixedPitch(family):
        return "monospace"
    return "sans-serif"


def _fit_picture(op: _PixmapOp) -> _PixmapOp:
    """``op`` with its picture no finer than the export can show (#850).

    The target's two edges are measured through the state the picture was drawn
    under — each axis by the length of the vector the transform maps its unit
    vector onto, so a turned or scaled sprite is measured by its real edge and
    not by a bounding box that a rotation inflates. A picture already at (or
    below) that size is returned untouched: nothing is ever enlarged, so a
    texture tile and a shadow feather keep their pixels.

    A target that is not finite (a corrupt or degenerate draw) is left as it is:
    this function must never be the reason an export aborts.
    """
    transform = op.state.transform
    width = abs(math.hypot(transform.m11(), transform.m12()) * op.target.width())
    height = abs(math.hypot(transform.m21(), transform.m22()) * op.target.height())
    if not (math.isfinite(width) and math.isfinite(height)) or width <= 0.0 or height <= 0.0:
        return op
    limit = max(width, height) * PICTURE_PIXELS_PER_UNIT
    longest = max(op.pixmap.width(), op.pixmap.height())
    if longest <= limit + 0.5:
        return op
    factor = limit / longest
    fitted = op.pixmap.scaled(
        max(1, math.floor(op.pixmap.width() * factor)),
        max(1, math.floor(op.pixmap.height() * factor)),
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    if fitted.isNull():
        return op
    return _PixmapOp(op.state, op.target, fitted)


def _dedupe_picture_uses(text: str) -> str:
    """Write a repeated bitmap once and draw it again with ``<use>`` (#850).

    ``QSvgGenerator`` embeds a base64 picture at every draw, so a raised bed's
    soil tile and a species' sprite were carried once per use (measured on the
    bundled examples: the raised bed wrote 181 pictures of 12 distinct ones).
    The first occurrence keeps its data and gains an id; later occurrences with
    the same payload and geometry become ``<use>`` references. Every SVG
    renderer in the export's target set resolves ``<use>`` (measured in Qt's own
    ``QSvgRenderer``, the renderer the fidelity tests use).
    """
    tag_pattern = re.compile(r"<image\b([^>]*)/>")
    attr_pattern = re.compile(r'([\w:-]+)="([^"]*)"')
    defined: dict[tuple[tuple[str, str], ...], tuple[str, float, float]] = {}
    count = 0

    def number(text: str) -> float:
        try:
            return float(text)
        except (TypeError, ValueError):
            return 0.0

    def show(value: float) -> str:
        return f"{value:g}"

    def replace(match: re.Match[str]) -> str:
        nonlocal count
        body = match.group(1)
        attrs = attr_pattern.findall(body)
        values = dict(attrs)
        href = values.get("xlink:href", "")
        if not href.startswith("data:") or "id" in values:
            return match.group(0)
        # Same picture, same size and rendering hints, different placement.
        key = tuple(sorted(
            (name, value) for name, value in attrs if name not in ("x", "y", "id")
        ))
        known = defined.get(key)
        if known is None:
            count += 1
            name = f"ogp-img-{count}"
            x, y = number(values.get("x", "0")), number(values.get("y", "0"))
            defined[key] = (name, x, y)
            return f'<image id="{name}"{body}/>'
        name, first_x, first_y = known
        # The referenced <image> keeps its own x/y; <use> adds its own
        # translation on top, so carry only the difference.
        return (
            f'<use xlink:href="#{name}" '
            f'x="{show(number(values.get("x", "0")) - first_x)}" '
            f'y="{show(number(values.get("y", "0")) - first_y)}"/>'
        )

    return tag_pattern.sub(replace, text)


def _pin_text_lengths(text: str, text_ops: list[_TextOp]) -> str:
    """Give every SVG ``<text>`` the width Qt laid its glyph run out at (#1029).

    ``QSvgGenerator`` writes the glyph run in the viewer's own font metrics; a
    substituted family can then run wider than the halo the item painted from Qt's
    metrics, so the halo ends early. ``textLength`` + ``lengthAdjust`` make the
    viewer fit the run to the one width both sides share. The order of the
    generator's ``<text>`` elements is the order of the recorded draws.
    """
    remaining = iter(text_ops)
    pattern = re.compile(r"<text\b([^>]*)>")
    if len(pattern.findall(text)) != len(text_ops):
        # The generator did not write one <text> per drawn run (a future Qt may
        # turn some into paths): leave the file alone rather than shifting every
        # later run's width onto the wrong element.
        _LOG.warning("SVG text runs do not pair with text ops; textLength left unset")
        return text

    def annotate(match: re.Match[str]) -> str:
        op = next(remaining, None)
        attrs = match.group(1)
        if op is None or "textLength=" in attrs or op.bounds.width() <= 0.0:
            return match.group(0)
        return (
            f'<text{attrs} textLength="{op.bounds.width():g}" '
            f'lengthAdjust="spacingAndGlyphs">'
        )

    return pattern.sub(annotate, text)


def _finish_svg(
    file_path: Path,
    width_mm: float,
    height_mm: float,
    text_ops: list[_TextOp] | None = None,
) -> None:
    """State the physical size, pin each text run's width and add font fallbacks."""
    text = file_path.read_text(encoding="utf-8")

    def size(match: re.Match[str]) -> str:
        tag = match.group(0)
        tag = re.sub(r'\bwidth="[^"]*"', f'width="{width_mm:.4g}mm"', tag, count=1)
        return re.sub(r'\bheight="[^"]*"', f'height="{height_mm:.4g}mm"', tag, count=1)

    text = re.sub(r"<svg\b[^>]*>", size, text, count=1)

    fallbacks: dict[str, str] = {}

    def family(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in fallbacks:
            fallbacks[name] = generic_font_family(name)
        return f"font-family=\"'{name}', {fallbacks[name]}\""

    text = re.sub(r'font-family="([^",\']+)"', family, text)
    if text_ops:
        text = _pin_text_lengths(text, text_ops)
    text = _dedupe_picture_uses(text)
    file_path.write_text(text, encoding="utf-8")


def record_scene(
    scene: Any,
    source_rect: QRectF,
    width: float,
    height: float,
    units_per_inch: float = SVG_UNITS_PER_INCH,
) -> list[_ShapeOp | _PixmapOp | _TextOp]:
    """Paint *source_rect* of *scene*, Y-up, onto a recorder of *width* x *height* units."""
    device = _RecordingDevice(width, height, units_per_inch)
    painter = QPainter()
    if not painter.begin(device):
        raise ValueError("Failed to start the SVG recording painter")
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.translate(0, height)
        painter.scale(1.0, -1.0)
        scene.render(painter, QRectF(0, 0, width, height), source_rect)
    finally:
        painter.end()
    return device.engine.ops


def write_svg(
    ops: list[_ShapeOp | _PixmapOp | _TextOp],
    file_path: Path,
    width: float,
    height: float,
    *,
    units_per_inch: float = SVG_UNITS_PER_INCH,
    title: str = "",
    description: str = "",
) -> None:
    """Replay a recording into an SVG 1.1 file of *width* x *height* user units.

    Every picture is fitted to the export's own resolution first
    (``_fit_picture``): a vector drawing must not carry bitmap detail no
    printer can show.
    """
    generator = QSvgGenerator(QSvgGenerator.SvgVersion.Svg11)
    generator.setFileName(str(file_path))
    # The resolution text is laid out at, so a font's size in user units is the
    # size its item measured itself with. The physical size is stated below.
    generator.setResolution(round(logical_dpi()))
    generator.setSize(QSize(max(1, round(width)), max(1, round(height))))
    generator.setViewBox(QRectF(0, 0, width, height))
    generator.setTitle(title)
    generator.setDescription(description)

    painter = QPainter()
    if not painter.begin(generator):
        raise ValueError(f"Failed to write SVG to {file_path}")
    try:
        _replay(
            [_fit_picture(op) if isinstance(op, _PixmapOp) else op for op in ops],
            painter,
            cosmetic_scale=units_per_inch / logical_dpi(),
        )
    finally:
        painter.end()
    _finish_svg(
        file_path,
        width / units_per_inch * 25.4,
        height / units_per_inch * 25.4,
        [op for op in ops if isinstance(op, _TextOp)],
    )
