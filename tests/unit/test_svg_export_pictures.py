"""A vector export must not carry bitmap detail no printer can show (#850).

``core.raster_resolution.raster_level`` rounds the painter's scale UP to a power
of two so one pixmap serves a whole zoom level. Right for a canvas, wasteful for
an export: on a page whose scale falls just above the previous level the file
carries 1.3-1.7x the pixels a viewer can see (measured on the bundled examples).
``services/svg_export._fit_picture`` cuts each picture to its own device size —
and only down, never up, so a shadow feather keeps its pixels.
"""

from __future__ import annotations

import base64
import re
from pathlib import Path

import numpy as np
import pytest
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QPen, QPixmap, QTransform

from open_garden_planner.services.svg_export import (
    _fit_picture,
    _PixmapOp,
    _State,
    write_svg,
)


def _state(scale: float = 1.0, rotation_deg: float = 0.0) -> _State:
    transform = QTransform.fromScale(scale, scale)
    if rotation_deg:
        transform = QTransform().rotate(rotation_deg) * transform
    return _State(
        transform=transform,
        pen=QPen(Qt.PenStyle.NoPen),
        brush=QBrush(Qt.BrushStyle.NoBrush),
        brush_origin=QPointF(),
        opacity=1.0,
        clip=None,
    )


def _picture(size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(QColor("#c03020"))
    return pixmap


def _embedded_pixel_sizes(path) -> list[tuple[int, int]]:
    text = path.read_text(encoding="utf-8")
    sizes = []
    for payload in re.findall(r"base64,([^\"]+)", text):
        header = base64.b64decode(payload[:64])
        sizes.append((int.from_bytes(header[16:20], "big"),
                      int.from_bytes(header[20:24], "big")))
    return sizes


def test_a_picture_finer_than_its_place_is_cut_to_the_export(qtbot, tmp_path) -> None:
    """The wiring: ``write_svg`` fits, so every writer of a file gets the cut."""
    path = tmp_path / "plan.svg"
    op = _PixmapOp(_state(), QRectF(0.0, 0.0, 32.0, 32.0), _picture(128))
    write_svg([op], path, 100.0, 100.0)
    assert _embedded_pixel_sizes(path) == [(32, 32)]


def test_the_device_size_is_taken_through_the_state_transform(qtbot, tmp_path) -> None:
    """A sprite is drawn in plan units; only the transform says how big it lands.

    8 units at a 4x device scale is 32 units of page: a 128-pixel picture is cut to
    32 even though the target rectangle is only 8 wide.
    """
    path = tmp_path / "plan.svg"
    op = _PixmapOp(_state(scale=4.0), QRectF(0.0, 0.0, 8.0, 8.0), _picture(128))
    write_svg([op], path, 100.0, 100.0)
    assert _embedded_pixel_sizes(path) == [(32, 32)]


def test_a_turned_picture_is_measured_by_its_edge_not_its_bounding_box() -> None:
    """A rotation inflates the axis-aligned box but not the picture's own edge.

    Measuring the box (what an AABB does) would let a 30-degree sprite keep its
    oversampling: the box of a 40-unit square at 30 degrees is 54.6 units.
    """
    square = QRectF(0.0, 0.0, 40.0, 40.0)
    turned = _PixmapOp(_state(rotation_deg=30.0), square, _picture(200))
    assert turned.state.transform.mapRect(square).width() > 50.0
    fitted = _fit_picture(turned)
    assert max(fitted.pixmap.width(), fitted.pixmap.height()) == 40


def test_a_picture_already_at_the_export_s_size_is_untouched(qtbot, tmp_path) -> None:
    """A shadow feather is one pixel per unit: nothing is enlarged or re-encoded."""
    path = tmp_path / "plan.svg"
    op = _PixmapOp(_state(), QRectF(0.0, 0.0, 64.0, 64.0), _picture(64))
    same = _fit_picture(op)
    assert same is op
    write_svg([op], path, 100.0, 100.0)
    assert _embedded_pixel_sizes(path) == [(64, 64)]


def test_a_repeated_picture_is_embedded_once_and_placed_twice(qtbot, tmp_path) -> None:
    """#850: a texture tile or a species sprite is written once, drawn by <use>.

    The referenced <image> keeps its own x/y, so the <use> carries only the
    difference; a wrong delta would move the second copy (the balcony's
    regression in the fidelity suite).
    """
    import re

    from PyQt6.QtCore import QRectF
    from PyQt6.QtGui import QColor, QImage, QPainter
    from PyQt6.QtSvg import QSvgRenderer

    path = tmp_path / "repeated.svg"
    picture = _picture(16)
    first = _PixmapOp(_state(), QRectF(0.0, 0.0, 16.0, 16.0), picture)
    second = _PixmapOp(_state(), QRectF(40.0, 0.0, 16.0, 16.0), picture)
    write_svg([first, second], path, 100.0, 100.0)
    text = path.read_text(encoding="utf-8")
    assert len(re.findall(r"base64,", text)) == 1
    uses = re.findall(r"<use\b[^>]*>", text)
    assert len(uses) == 1
    assert 'x="40"' in uses[0]

    image = QImage(100, 100, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    QSvgRenderer(str(path)).render(painter, QRectF(0, 0, 100, 100))
    painter.end()
    assert image.pixelColor(5, 5).name() == "#c03020"
    assert image.pixelColor(45, 5).name() == "#c03020"


def test_distinct_pictures_are_not_merged(qtbot, tmp_path) -> None:
    import re

    path = tmp_path / "distinct.svg"
    red = _PixmapOp(_state(), QRectF(0.0, 0.0, 16.0, 16.0), _picture(16))
    blue_pixmap = QPixmap(16, 16)
    blue_pixmap.fill(QColor("#2040c0"))
    blue = _PixmapOp(_state(), QRectF(40.0, 0.0, 16.0, 16.0), blue_pixmap)
    write_svg([red, blue], path, 100.0, 100.0)
    text = path.read_text(encoding="utf-8")
    assert len(re.findall(r"base64,", text)) == 2
    assert "<use" not in text


def test_a_picture_keeps_its_aspect_ratio() -> None:
    op = _PixmapOp(_state(), QRectF(0.0, 0.0, 40.0, 20.0), _picture(200))
    fitted = _fit_picture(op)
    assert (fitted.pixmap.width(), fitted.pixmap.height()) == (40, 40)


def test_a_non_finite_target_never_aborts_the_export() -> None:
    """A degenerate draw is passed through: the fit is not a reason to fail an export.

    ``math.floor(width * nan)`` raises ``ValueError`` and ``inf`` raises
    ``OverflowError``; a corrupt or emptied target must not take the whole SVG
    export down with it (``core.sprite_raster`` guards the same arithmetic).
    """
    for bad in (float("nan"), float("inf")):
        for target in (QRectF(0.0, 0.0, bad, 10.0), QRectF(0.0, 0.0, 10.0, bad),
                       QRectF(0.0, 0.0, bad, bad)):
            op = _PixmapOp(_state(), target, _picture(64))
            assert _fit_picture(op) is op, (bad, target)
    for target in (QRectF(0.0, 0.0, 0.0, 10.0), QRectF(0.0, 0.0, 10.0, 0.0)):
        op = _PixmapOp(_state(), target, _picture(64))
        assert _fit_picture(op) is op
    flipped = _fit_picture(_PixmapOp(_state(), QRectF(0.0, 0.0, -10.0, 10.0), _picture(64)))
    assert (flipped.pixmap.width(), flipped.pixmap.height()) == (10, 10)
    for bad_scale in (0.0, float("nan"), float("inf")):
        op = _PixmapOp(_state(scale=bad_scale), QRectF(0.0, 0.0, 10.0, 10.0), _picture(64))
        assert _fit_picture(op) is op
    tiny = _PixmapOp(_state(), QRectF(0.0, 0.0, 0.2, 0.2), _picture(64))
    fitted = _fit_picture(tiny)
    assert (fitted.pixmap.width(), fitted.pixmap.height()) == (1, 1)


def test_clipped_axis_aligned_stroke_stays_editable_and_boundary_grazing_keeps_coverage(
    qtbot, tmp_path
) -> None:
    """#1029: clipped grid/glazing lines stay editable strokes; boundary-grazing strokes keep full coverage."""
    from PyQt6.QtCore import QPointF, QRectF, Qt
    from PyQt6.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QPen, QTransform
    from PyQt6.QtSvg import QSvgRenderer

    from open_garden_planner.services.svg_export import _Clip, _ShapeOp, _State

    clip_rect = QRectF(20.0, 20.0, 60.0, 60.0)
    clip_path = QPainterPath()
    clip_path.addRect(clip_rect)
    clip = _Clip(clip_path, clip_rect)

    # Horizontal segment crossing the clip rect cleanly -> editable stroke.
    horiz = QPainterPath()
    horiz.moveTo(0.0, 50.0)
    horiz.lineTo(100.0, 50.0)
    pen = QPen(QColor("#204080"), 4.0)
    state = _State(
        transform=QTransform(),
        pen=pen,
        brush=QBrush(Qt.BrushStyle.NoBrush),
        brush_origin=QPointF(),
        opacity=1.0,
        clip=clip,
    )
    out_svg = tmp_path / "clipped_horiz.svg"
    write_svg([_ShapeOp(state, horiz, fillable=False)], out_svg, 100.0, 100.0)
    svg_text = out_svg.read_text(encoding="utf-8")
    assert 'stroke="#204080"' in svg_text
    assert 'fill="none"' in svg_text

    # Render and verify pixels inside [20, 80] are stroked and outside are white.
    img = QImage(100, 100, QImage.Format.Format_ARGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    QSvgRenderer(str(out_svg)).render(p, QRectF(0, 0, 100, 100))
    p.end()
    assert img.pixelColor(50, 50).name() == "#204080"
    assert img.pixelColor(10, 50).name() == "#ffffff"
    assert img.pixelColor(90, 50).name() == "#ffffff"

    # Segment running right along top edge y=20 (within half_w=2 of clip_rect.top()) ->
    # falls back to outline fill so the inside half [20..22] keeps coverage!
    grazing = QPainterPath()
    grazing.moveTo(0.0, 20.0)
    grazing.lineTo(100.0, 20.0)
    out_graze = tmp_path / "clipped_graze.svg"
    write_svg([_ShapeOp(state, grazing, fillable=False)], out_graze, 100.0, 100.0)
    img2 = QImage(100, 100, QImage.Format.Format_ARGB32)
    img2.fill(QColor("white"))
    p2 = QPainter(img2)
    QSvgRenderer(str(out_graze)).render(p2, QRectF(0, 0, 100, 100))
    p2.end()
    assert img2.pixelColor(50, 21).name() == "#204080"
    assert img2.pixelColor(50, 18).name() == "#ffffff"

    # SquareCap stroke with one end clipped (x=0) and the other ending strictly
    # inside the clip (x=50) must preserve its untouched 4 px square cap (x=50..53).
    sq_pen = QPen(QColor("#204080"), 8.0)
    sq_pen.setCapStyle(Qt.PenCapStyle.SquareCap)
    sq_state = _State(
        transform=QTransform(),
        pen=sq_pen,
        brush=QBrush(Qt.BrushStyle.NoBrush),
        brush_origin=QPointF(),
        opacity=1.0,
        clip=clip,
    )
    mixed = QPainterPath()
    mixed.moveTo(0.0, 50.0)
    mixed.lineTo(50.0, 50.0)
    out_sq = tmp_path / "clipped_square_cap.svg"
    write_svg([_ShapeOp(sq_state, mixed, fillable=False)], out_sq, 100.0, 100.0)
    img3 = QImage(100, 100, QImage.Format.Format_ARGB32)
    img3.fill(QColor("white"))
    p3 = QPainter(img3)
    QSvgRenderer(str(out_sq)).render(p3, QRectF(0, 0, 100, 100))
    p3.end()
    assert img3.pixelColor(52, 50).name() == "#204080"
    assert img3.pixelColor(56, 50).name() == "#ffffff"
    assert img3.pixelColor(10, 50).name() == "#ffffff"


def _line_path(start: tuple[float, float], end: tuple[float, float]):
    from PyQt6.QtGui import QPainterPath

    path = QPainterPath()
    path.moveTo(*start)
    path.lineTo(*end)
    return path


def _curve_path():
    from PyQt6.QtGui import QPainterPath

    path = QPainterPath()
    path.moveTo(0.0, 50.0)
    path.cubicTo(25.0, 0.0, 75.0, 100.0, 100.0, 50.0)
    return path


def _l_polyline():
    from PyQt6.QtGui import QPainterPath

    path = QPainterPath()
    path.moveTo(0.0, 50.0)
    path.lineTo(50.0, 50.0)
    path.lineTo(50.0, 100.0)
    return path


def _closed_rect():
    from PyQt6.QtGui import QPainterPath

    path = QPainterPath()
    path.addRect(10.0, 10.0, 60.0, 60.0)
    return path


def _render_with_qpainter(state, path, size: int):
    from PyQt6.QtGui import QImage, QPainter, QTransform

    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setTransform(state.transform)
    painter.setPen(state.pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)  # these cases are strokes, not fills
    painter.setOpacity(state.opacity)
    if state.clip is not None:
        # The clip is in device coordinates; set it before re-applying the
        # world transform, or a scaled state would clip outside the image.
        painter.setWorldTransform(QTransform())
        painter.setClipPath(state.clip.path, Qt.ClipOperation.ReplaceClip)
        painter.setTransform(state.transform)
    painter.drawPath(path)
    painter.end()
    return image


def _render_svg(path: Path, size: int):
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtSvg import QSvgRenderer

    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    QSvgRenderer(str(path)).render(painter, QRectF(0, 0, size, size))
    painter.end()
    return image


def _pixels(image) -> np.ndarray:
    pointer = image.bits()
    assert pointer is not None
    pointer.setsize(image.sizeInBytes())
    # Own the buffer: a temporary QImage is freed when the caller's expression
    # ends, and a view into its bits would then read freed memory.
    return np.frombuffer(pointer, np.uint8).reshape(
        image.height(), image.width(), 4
    ).copy()


def _grazing_bars():
    from PyQt6.QtGui import QPainterPath

    path = QPainterPath()
    # Its lower half lies inside the clip; the upper half is cut away. Stroking
    # the centre line clipped to the shrunk rectangle would drop it entirely.
    path.moveTo(0.0, 20.5)
    path.lineTo(100.0, 20.5)
    path.moveTo(0.0, 50.0)
    path.lineTo(100.0, 50.0)
    return path


def _outer_grazing_bars():
    from PyQt6.QtGui import QPainterPath

    path = QPainterPath()
    # The centre line is *outside* the clip (y<20) but its stroke's lower half is
    # visible inside it. A check that looks only at the centre line inside the
    # clip skips this bar; the exact outline keeps its inside half.
    path.moveTo(0.0, 19.0)
    path.lineTo(100.0, 19.0)
    path.moveTo(0.0, 50.0)
    path.lineTo(100.0, 50.0)
    return path


def _outer_edge_rect():
    from PyQt6.QtGui import QPainterPath

    # One edge's centre line runs in the outer band; its stroke paints a strip
    # inside the clip. A connected loop must not be kept by a count-only guard.
    path = QPainterPath()
    path.addRect(18.0, 30.0, 40.0, 40.0)
    return path


def _outer_leg_polyline():
    from PyQt6.QtGui import QPainterPath

    path = QPainterPath()
    path.moveTo(0.0, 50.0)
    path.lineTo(50.0, 50.0)
    path.lineTo(50.0, 18.0)
    path.lineTo(100.0, 18.0)
    return path


def _closed_inside_start():
    from PyQt6.QtGui import QPainterPath

    # A closed loop whose start vertex lies inside the shrunk clip; clipping
    # would split the loop there and notch the corner join.
    path = QPainterPath()
    path.addRect(30.0, 30.0, 60.0, 60.0)
    return path


def _closed_triangle(start_x: float):
    from PyQt6.QtGui import QPainterPath

    path = QPainterPath()
    path.moveTo(start_x, 50.0)
    path.lineTo(100.0, 128.0)
    path.lineTo(100.0, -28.0)
    path.closeSubpath()
    return path


def _shallow_oblique():
    # Crosses the clip's top edge at ~3°; the shrunk clip would not start until
    # x≈70, dropping 82% of the visible stroke (measured, #1029).
    return _line_path((10.0, 19.0), (110.0, 24.0))


def _grown(mask: np.ndarray, steps: int) -> np.ndarray:
    """*mask* grown by *steps* pixels in every direction (no SciPy dependency)."""
    grown = mask.copy()
    for _ in range(steps):
        source = grown.copy()
        grown[1:, :] |= source[:-1, :]
        grown[:-1, :] |= source[1:, :]
        grown[:, 1:] |= source[:, :-1]
        grown[:, :-1] |= source[:, 1:]
    return grown


def _dilated(mask: np.ndarray) -> np.ndarray:
    """*mask* grown by two pixels in every direction."""
    return _grown(mask, 2)


def _assert_same_ink(kind: str, reference_mask: np.ndarray,
                     rendered_mask: np.ndarray, inside: np.ndarray) -> None:
    """The rendered ink matches the painter's inside the clip (#1029).

    One place for the three invariants: the reference is not blank, nothing leaks
    outside the clip, and no ink is missing or phantom beyond the accepted bounds
    (the half-stroke end caps and antialiasing).
    """
    assert not (rendered_mask & ~_grown(inside, 1)).any(), kind
    assert reference_mask.sum() > 100, kind  # the reference is not blank
    missing = reference_mask & ~_dilated(rendered_mask)
    extra = rendered_mask & ~_dilated(reference_mask)
    # The accepted endpoint error is at most half a stroke width at each cut
    # end (measured: 16 px of a 354 px dashed stroke), so allow 6% missing ink.
    # A blank image (100%), a dropped grazing bar (>20%) or a shallow cut (82%)
    # still fails by a wide margin; a phantom chord shows up as extra ink.
    assert missing.sum() <= 0.06 * reference_mask.sum(), (
        kind, int(missing.sum()), int(reference_mask.sum())
    )
    assert extra.sum() <= 0.02 * max(int(rendered_mask.sum()), 1), (
        kind, int(extra.sum()), int(rendered_mask.sum())
    )


@pytest.mark.parametrize(
    ("kind", "path_builder", "pen_width", "pen_style", "cap_style", "editable"),
    [
        ("oblique", lambda: _line_path((0.0, 0.0), (100.0, 100.0)),
         4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, True),
        ("curve", _curve_path,
         4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, True),
        ("polyline", _l_polyline,
         4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, True),
        ("closed", _closed_rect,
         4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, True),
        ("dashed_flat", lambda: _line_path((0.0, 0.0), (100.0, 100.0)),
         4.0, Qt.PenStyle.DashLine, Qt.PenCapStyle.FlatCap, True),
        # Qt draws a non-flat cap on every dash/dot; the exact outline keeps it.
        ("dot_square", lambda: _line_path((0.0, 50.0), (100.0, 50.0)),
         8.0, Qt.PenStyle.DotLine, Qt.PenCapStyle.SquareCap, False),
        ("dash_round", lambda: _line_path((0.0, 50.0), (100.0, 50.0)),
         8.0, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap, False),
        ("grazing", _grazing_bars,
         4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, False),
        ("outer_grazing", _outer_grazing_bars,
         4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, False),
        ("outer_grazing_wide", _outer_grazing_bars,
         10.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, False),
        ("outer_edge_rect", _outer_edge_rect,
         10.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, False),
        ("outer_leg_polyline", _outer_leg_polyline,
         10.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, False),
        ("closed_inside_start", _closed_inside_start,
         10.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, False),
        ("closed_seam_inner", lambda: _closed_triangle(22.0),
         10.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, False),
        ("closed_seam_outer", lambda: _closed_triangle(18.0),
         10.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, False),
        ("shallow", _shallow_oblique,
         4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, False),
    ],
)
def test_clipped_centerline_matches_the_painter(
    qtbot, tmp_path: Path, kind: str, path_builder, pen_width: float,
    pen_style, cap_style, editable: bool,
) -> None:
    """#1029: the clipped stroke is the painter's stroke, with no phantom edges.

    A two-spot check missed ``QPainterPath.intersected``'s closing chords and
    clip-border strokes. The reference here is the same path painted by
    ``QPainter`` under the same pen and clip. A per-pixel mean is *not* used:
    a 4 px stroke covers ~3% of the canvas, so a blank image used to pass every
    threshold. Missing ink and phantom ink are masked instead, so a blank render,
    a dropped grazing bar and a stripped dash cap all fail loudly.
    """
    from PyQt6.QtCore import QPointF, QRectF, Qt
    from PyQt6.QtGui import QBrush, QColor, QPainterPath, QPen, QTransform

    from open_garden_planner.services.svg_export import _Clip, _ShapeOp, _State

    bounds = QRectF(20.0, 20.0, 60.0, 60.0)
    clip_path = QPainterPath()
    clip_path.addRect(bounds)
    pen = QPen(QColor("#204080"), pen_width)
    pen.setStyle(pen_style)
    pen.setCapStyle(cap_style)
    state = _State(
        transform=QTransform(),
        pen=pen,
        brush=QBrush(Qt.BrushStyle.NoBrush),
        brush_origin=QPointF(),
        opacity=1.0,
        clip=_Clip(clip_path, bounds),
    )
    path = path_builder()
    out = tmp_path / f"{kind}.svg"
    write_svg([_ShapeOp(state, path, fillable=False)], out, 100.0, 100.0)
    svg = out.read_text(encoding="utf-8")
    if editable:
        assert 'stroke="#204080"' in svg and 'fill="none"' in svg
    else:
        # The safe fallback: the exact filled outline, not a clipped stroke.
        assert 'stroke="#204080"' not in svg
        assert 'fill="#204080"' in svg

    reference_mask = _pixels(_render_with_qpainter(state, path, 100))[..., 3] > 32
    rendered_mask = _pixels(_render_svg(out, 100))[..., 3] > 32
    inside = np.zeros((100, 100), dtype=bool)
    inside[20:80, 20:80] = True

    # The painter's clip is exact; the stroke edge lies on it, so antialiasing
    # may touch one pixel just outside. Nothing may paint beyond that band.
    _assert_same_ink(kind, reference_mask, rendered_mask, inside)


def test_a_scaled_curve_is_flattened_after_the_transform(
    qtbot, tmp_path: Path
) -> None:
    """#1029: flattening a curve in local units at 35x writes coarse chords.

    ``toSubpathPolygons`` without the transform flattens at a ~0.5 local-unit
    tolerance; a 35x export then turns the curve into a handful of long chords
    (measured 31-67% missing/extra ink). Passing the transform flattens in
    device units and matches the painter.
    """
    from PyQt6.QtCore import QPointF, QRectF, Qt
    from PyQt6.QtGui import QBrush, QColor, QPainterPath, QPen, QTransform

    from open_garden_planner.services.svg_export import _Clip, _ShapeOp, _State

    bounds = QRectF(20.0, 20.0, 60.0, 60.0)
    clip_path = QPainterPath()
    clip_path.addRect(bounds)
    state = _State(
        transform=QTransform.fromScale(35.0, 35.0),
        # 4 device px at 35x: the export writes a 4-unit stroke, like the painter.
        pen=QPen(QColor("#204080"), 4.0 / 35.0, Qt.PenStyle.SolidLine),
        brush=QBrush(Qt.BrushStyle.NoBrush),
        brush_origin=QPointF(),
        opacity=1.0,
        clip=_Clip(clip_path, bounds),
    )
    path = QPainterPath()
    path.moveTo(0.2, 1.5)
    path.cubicTo(0.8, 0.6, 2.0, 0.6, 2.5, 1.5)
    out = tmp_path / "scaled-curve.svg"
    write_svg([_ShapeOp(state, path, fillable=False)], out, 100.0, 100.0)
    assert 'stroke="#204080"' in out.read_text(encoding="utf-8")

    reference_mask = _pixels(_render_with_qpainter(state, path, 100))[..., 3] > 32
    rendered_mask = _pixels(_render_svg(out, 100))[..., 3] > 32
    inside = np.zeros((100, 100), dtype=bool)
    inside[20:80, 20:80] = True
    _assert_same_ink("scaled_curve", reference_mask, rendered_mask, inside)


def test_a_zero_scale_transform_falls_back_instead_of_dividing_by_zero(
    qtbot, tmp_path: Path
) -> None:
    """#1029: a singular transform must not reach the dash-offset division.

    ``_is_uniform_transform`` accepts a zero scale, so ``half_w`` is 0 and the
    dashed phase's ``start / width`` would raise. The guard falls back to the
    exact outline, which is empty here.
    """
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QBrush, QColor, QPainterPath, QPen

    from open_garden_planner.services.svg_export import _Clip, _ShapeOp

    bounds = QRectF(20.0, 20.0, 60.0, 60.0)
    clip_path = QPainterPath()
    clip_path.addRect(bounds)
    pen = QPen(QColor("#204080"), 4.0)
    pen.setStyle(Qt.PenStyle.DashLine)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    state = _State(
        transform=QTransform.fromScale(0.0, 0.0),
        pen=pen,
        brush=QBrush(Qt.BrushStyle.NoBrush),
        brush_origin=QPointF(),
        opacity=1.0,
        clip=_Clip(clip_path, bounds),
    )
    out = tmp_path / "zero-scale.svg"
    write_svg(
        [_ShapeOp(state, _line_path((0.0, 50.0), (100.0, 50.0)), fillable=False)],
        out, 100.0, 100.0,
    )
    assert "<svg" in out.read_text(encoding="utf-8")


@pytest.mark.parametrize("alpha", [127, 255])
def test_crossing_clipped_subpaths_preserve_rendered_opacity(qtbot, tmp_path: Path, alpha: int) -> None:
    """#1029: an opaque stroke stays editable and a translucent crossing paints once."""
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QImage, QPainter, QPainterPath
    from PyQt6.QtSvg import QSvgRenderer

    from open_garden_planner.services.svg_export import _Clip, _ShapeOp

    bounds = QRectF(20, 20, 60, 60)
    clip = QPainterPath()
    clip.addRect(bounds)
    pen = QPen(QColor(32, 64, 128, alpha), 8)
    state = _State(
        QTransform(), pen, QBrush(Qt.BrushStyle.NoBrush), QPointF(), 1, _Clip(clip, bounds)
    )
    crossing = QPainterPath()
    crossing.moveTo(0, 50)
    crossing.lineTo(100, 50)
    crossing.moveTo(50, 0)
    crossing.lineTo(50, 100)
    out_svg = tmp_path / "crossing.svg"
    write_svg([_ShapeOp(state, crossing, fillable=False)], out_svg, 100, 100)
    assert ('stroke="#204080"' in out_svg.read_text(encoding="utf-8")) is (alpha == 255)

    renderer = QSvgRenderer(str(out_svg))
    assert renderer.isValid()
    img = QImage(100, 100, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    renderer.render(painter, QRectF(0, 0, 100, 100))
    painter.end()
    assert img.pixelColor(50, 50).alpha() == img.pixelColor(40, 50).alpha() == alpha
    assert img.pixelColor(10, 50).alpha() == 0


@pytest.mark.parametrize(
    ("family", "generic"),
    [("Arial", "sans-serif"), ("Georgia", "serif"), ("Courier New", "monospace")],
)
def test_succession_badge_box_fits_its_generic_fallback_metrics(
    qtbot, tmp_path: Path, family: str, generic: str
) -> None:
    """#1029: SuccessionBadgeItem fits glyphs in the fallback the export writes."""
    from PyQt6.QtCore import QByteArray
    from PyQt6.QtGui import QFont, QFontMetricsF, QImage, QPainter
    from PyQt6.QtSvg import QSvgRenderer

    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.services.svg_export import (
        SVG_UNITS_PER_INCH,
        _RecordingDevice,
        _TextOp,
    )
    from open_garden_planner.ui.canvas.items import RectangleItem
    from open_garden_planner.ui.canvas.items.garden_item import SuccessionBadgeItem

    bed = RectangleItem(0, 0, 500, 500, ObjectType.GARDEN_BED, "Bed")
    badge = SuccessionBadgeItem(bed)
    badge.setFont(QFont(family, badge.SCREEN_POINT_SIZE))
    badge.set_lines([("Early Scarlet Globe Radish", True), ("Butterhead Lettuce", False)])
    regular, _bold = badge._paint_fonts()
    fb_reg, fb_bold = badge._fallback_fonts(regular)
    assert fb_reg.family() == generic, (regular.family(), fb_reg.family(), generic)
    fm_fb = QFontMetricsF(fb_reg)
    fm_fb_bold = QFontMetricsF(fb_bold)
    for text, is_cur, _overflow in badge._rendered_rows():
        fb_width = (fm_fb_bold if is_cur else fm_fb).horizontalAdvance(text)
        assert badge._cached_w >= fb_width + 2.0 * badge._PADDING * badge._line_h - 1e-6

    # Force the generic family at the renderer. Compare with the same pill with
    # no text ops so every changed pixel belongs to a visible glyph.
    br = badge.boundingRect()
    pad = 20.0
    w = int(br.width() + 2 * pad) + 4
    h = int(br.height() + 2 * pad) + 4
    dev = _RecordingDevice(float(w), float(h), SVG_UNITS_PER_INCH)
    p = QPainter()
    assert p.begin(dev)
    p.translate(pad - br.left(), pad - br.top())
    badge.paint_badge(p)
    p.end()
    out_svg = tmp_path / "badge.svg"
    write_svg(dev.engine.ops, out_svg, float(w), float(h))
    pill_svg = tmp_path / "pill.svg"
    write_svg([op for op in dev.engine.ops if not isinstance(op, _TextOp)], pill_svg, w, h)

    generic_svg, replaced = re.subn(
        rb'font-family="[^"]+"', f'font-family="{generic}"'.encode(), out_svg.read_bytes()
    )
    assert replaced > 0

    def render(svg: bytes) -> QImage:
        renderer = QSvgRenderer(QByteArray(svg))
        assert renderer.isValid()
        img = QImage(w, h, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        painter = QPainter(img)
        renderer.render(painter, QRectF(0, 0, w, h))
        painter.end()
        return img

    badge_img = render(generic_svg)
    pill_img = render(pill_svg.read_bytes())
    glyphs = [(x, y) for y in range(h) for x in range(w) if badge_img.pixel(x, y) != pill_img.pixel(x, y)]
    assert glyphs
    assert all(
        pad < x < pad + br.width() - 1
        and pad < y < pad + br.height() - 1
        and pill_img.pixelColor(x, y).alpha() > 0
        for x, y in glyphs
    )
