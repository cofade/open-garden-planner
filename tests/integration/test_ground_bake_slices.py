"""#475: one ground tile is bounded in time, and hairlines and dashed outlines are the
canvas's across tile borders.

Counts, not clocks (§8.10.10): a clock that advances a second a reading and a budget of
zero make every pass ONE slice — a record, or one band of an expensive record — and what
is pinned is what each pass painted and that the finished tiles are one unbudgeted bake,
bit for bit. The one real-clock reading is a ``perf`` test.

The table of the issue, measured with ``tests/integration/ground_bake_border_measure.py``
before the change (pixels off the canvas by more than 8 of 255): a 1 px dashed line 664,
a dashed circle of 110 cm across a border 720, a 1 px solid line up to 855; one pass
over a tile under ONE comb polygon of 16,384 vertices 1.86 s.
"""

from __future__ import annotations

import random
from typing import Any

import numpy as np
import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QColor

from open_garden_planner.core.fill_patterns import FillPattern, create_pattern_brush
from open_garden_planner.core.item_look import adopt_pen
from open_garden_planner.core.object_types import ObjectType, PathFenceStyle
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items import PolygonItem, PolylineItem
from open_garden_planner.ui.view3d.ground_bake import BAND_MIN_COST, GroundBaker
from tests.integration.ground_bake_border_measure import (
    border_cases,
    border_difference,
    comb,
    gravel_zigzag,
    pass_times,
    time_cases,
)
from tests.integration.ground_bake_support import Bake


class Ticks:
    """A clock that advances one second every time it is read: a budget of 0 is spent
    after the first slice of every pass."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        self.now += 1.0
        return self.now


# ── tile borders: hairlines and dashed outlines are the canvas's ──────────────


@pytest.mark.parametrize("case", sorted(border_cases()))
def test_the_issues_border_cases_are_the_canvas_bit_for_bit(qtbot: Any, case: str) -> None:
    """Before: 664 px (dashed hairline) and 720 px (dashed circle) by more than 8 of 255,
    largest 225 and 55. A record that crosses a tile border with a pen up to a pixel wide
    or a dashed pen is painted on a device that holds all of it on the plan."""
    count, worst, mean = border_difference(border_cases()[case]())
    assert (count, worst, mean) == (0, 0, 0.0)


@pytest.mark.parametrize("width", [1.0, 0.5])
def test_random_hairlines_across_six_tiles_are_the_canvas(qtbot: Any, width: float) -> None:
    """A solid hairline is stepped by Qt from where its device clips it: before, one of
    these six random lines of each width differed in 855 and 117 px by more than 8."""
    rng = random.Random(4)
    for _trial in range(6):
        scene = CanvasScene(width_cm=1100.0, height_cm=700.0)
        points = [QPointF(rng.uniform(0, 1100), rng.uniform(0, 700)) for _ in range(4)]
        item = PolylineItem(points, object_type=ObjectType.PATH, path_fence_style=PathFenceStyle.NONE)
        pen = item.pen()
        pen.setWidthF(width)
        pen.setColor(QColor(20, 60, 160))
        adopt_pen(item, pen)
        scene.addItem(item)
        assert border_difference(scene)[:2] == (0, 0)


def test_a_hairline_too_large_for_a_whole_device_is_cut_to_the_tile(
        qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The bound: a record whose box is beyond ``WHOLE_DEVICE_MAX_PIXELS`` is painted in
    the tile as before - no device of its size is made."""
    from open_garden_planner.ui.view3d import ground_bake

    monkeypatch.setattr(ground_bake, "WHOLE_DEVICE_MAX_PIXELS", 1000)
    scene = border_cases()["1 px dashed line"]()
    bake = Bake(scene, baker=GroundBaker(budget_s=None))
    bake.step()
    assert bake.baker.whole_devices == 0 and bake.baker.records_painted == 6


# ── time: a tile is painted in slices ────────────────────────────────────────


def _one_tile_scene(*items: Any) -> CanvasScene:
    scene = CanvasScene(width_cm=500.0, height_cm=500.0)  # ONE tile
    for item in items:
        scene.addItem(item)
    return scene


def _textured_ring() -> PolygonItem:
    """A lawn of 4,096 vertices with a turned brick texture."""
    import math

    ring = [QPointF(250.0 + (200.0 + 25.0 * math.sin(11.0 * a)) * math.cos(a),
                    250.0 + (200.0 + 25.0 * math.sin(11.0 * a)) * math.sin(a))
            for a in (2.0 * math.pi * k / 4096 for k in range(4096))]
    item = PolygonItem(ring, object_type=ObjectType.TERRACE_PATIO)
    item.fill_pattern = FillPattern.BRICK
    item.fill_color = QColor(180, 70, 50)
    item.setBrush(create_pattern_brush(FillPattern.BRICK, item.fill_color))
    return item


def _wide_line() -> PolylineItem:
    line = [QPointF(30.0 + 440.0 * (k % 2), 30.0 + 440.0 * k / 4095) for k in range(4096)]
    item = PolylineItem(line, object_type=ObjectType.PATH, path_fence_style=PathFenceStyle.NONE)
    pen = item.pen()
    pen.setWidthF(3.0)
    adopt_pen(item, pen)
    return item


BANDED = {
    "comb": lambda: _one_tile_scene(PolygonItem(comb(16_384), object_type=ObjectType.LAWN)),
    "comb, translucent": lambda: _translucent(PolygonItem(comb(16_384), object_type=ObjectType.LAWN)),
    "gravel path": lambda: _one_tile_scene(gravel_zigzag(16_384, 40.0)),
    "turned textured lawn": lambda: _turned(_textured_ring()),
    "wide plain line": lambda: _one_tile_scene(_wide_line()),
}


def _translucent(item: Any) -> CanvasScene:
    scene = _one_tile_scene(item)
    item.setOpacity(0.5)
    return scene


def _turned(item: Any) -> CanvasScene:
    scene = _one_tile_scene(item)
    item._apply_rotation(33.0)
    return scene


@pytest.mark.parametrize("case", sorted(BANDED))
def test_an_expensive_record_is_painted_in_bands_and_is_the_whole_bit_for_bit(
        qtbot: Any, case: str) -> None:
    """A spent budget: every pass ONE slice — the record's paint recorded once, then one
    band of rows a pass — and the finished tile is one unbudgeted paint of it, bit for
    bit. Until it is finished the sink keeps the tile it had: never half a picture."""
    scene = BANDED[case]()
    reference = Bake(scene, baker=GroundBaker(budget_s=None))
    reference.step()
    baker = GroundBaker(budget_s=0.0, clock=Ticks())
    bake = Bake(scene, baker=baker)
    bake.step()
    record = next(iter(bake.records.values()))
    from open_garden_planner.ui.view3d.ground_bake import _cost

    assert _cost(record) >= BAND_MIN_COST
    first = bake.tiles[0]
    assert np.all(np.frombuffer(first.pixels, np.uint8).reshape(-1, 4)[:, 3] == 0)  # bare
    passes = 0
    while bake.sync.ground_pending:
        bands = baker.bands_painted
        bake.sync.continue_ground()
        passes += 1
        assert baker.bands_painted - bands <= 1  # one slice a pass
        if bake.sync.ground_pending:
            assert bake.tiles[0] is first  # the half-painted tile is not handed out
    assert passes >= 3 and baker.bands_painted >= 2
    assert bake.tiles[0].pixels == reference.tiles[0].pixels


def test_a_tile_whose_record_changes_mid_paint_starts_over(qtbot: Any) -> None:
    """The half-painted tile belongs to the records it was started with: an edit drops
    it, and the finished tile is the new record's."""
    item = PolygonItem(comb(16_384), object_type=ObjectType.LAWN)
    scene = _one_tile_scene(item)
    baker = GroundBaker(budget_s=0.0, clock=Ticks())
    bake = Bake(scene, baker=baker)
    bake.step()
    for _ in range(4):
        bake.sync.continue_ground()
    assert bake.sync.ground_pending and baker._jobs  # half painted
    item.setOpacity(0.4)
    bake.step()
    bake.finish()
    reference = Bake(scene, baker=GroundBaker(budget_s=None))
    reference.step()
    assert bake.tiles[0].pixels == reference.tiles[0].pixels
    assert not baker._jobs


def test_a_cheap_record_is_one_slice_and_not_banded(qtbot: Any) -> None:
    scene = _one_tile_scene(PolygonItem([QPointF(10, 10), QPointF(400, 30), QPointF(200, 420)],
                                        object_type=ObjectType.LAWN))
    baker = GroundBaker(budget_s=0.0, clock=Ticks())
    bake = Bake(scene, baker=baker)
    bake.step()
    assert not bake.sync.ground_pending and baker.bands_painted == 0


@pytest.mark.perf
def test_one_pass_over_a_comb_holds_the_gui_thread_for_the_budget_and_one_slice(
        qtbot: Any, capsys: pytest.CaptureFixture[str]) -> None:
    """Real clock (perf). Before: ONE pass of 1.86 s under a comb polygon of 16,384
    vertices. Now each pass is the budget plus one slice; the longest is the first —
    the admission and the recording of the record (measured 22 to 47 ms) — and every
    later pass is the budget plus one band (median 11.7 to 12.2 ms on the dev box and
    in WSL Ubuntu, 10.4 and 12.6 ms on CI).

    #1094: CI read a first pass of 547 and 586 ms while every later pass stayed near
    12 ms. ``pass_times`` now runs the passes with the objects that existed before the
    bake frozen out of Python's cyclic collector: in a ``pytest tests/ -m perf``
    process that is the collected suite, about 900,000 objects, and one full collection
    over them costs 163 to 514 ms here. The readings, with what the collector did, are
    printed in every serial run's log."""
    collector: dict[str, float] = {}
    times, passes = pass_times(time_cases()["ONE comb polygon of 16,384 vertices"](), collector)
    shown = [round(t * 1000.0, 1) for t in times]
    later = sorted(times[1:])
    with capsys.disabled():   # in every serial (-n 0) run's log: the readings #1094 needs
        print(f"\ncomb bake: {passes} passes; first {times[0] * 1000.0:.1f} ms, later median "
              f"{later[len(later) // 2] * 1000.0:.1f} ms, max {later[-1] * 1000.0:.1f} ms; "
              f"collection before {collector['collect_ms']:.1f} ms over "
              f"{collector['frozen']:.0f} frozen objects, "
              f"{collector['full_collections']:.0f} full collections during the passes")
    assert passes > 10
    # The longest of ~160 passes on a shared CI runner: 0.271 s once on ubuntu-24.04 (30 ms
    # here), so one scheduler stall decides it. The bound keeps the 1.86 s pass out by 3.7x;
    # the median below is what says each pass is the budget plus one slice.
    assert max(times) < 0.5, shown
    assert later[len(later) // 2] < 0.05, shown


def test_on_a_coarse_grid_an_ordinary_pen_is_a_hairline_and_still_the_canvas(qtbot: Any) -> None:
    """A plan above 16.7 million cm² is baked at ½ px/cm (§8.29.5 limit 5): there a 2 cm
    pen is a pixel wide, so it is stroked by Qt's cosmetic stroker, and a dashed outline
    of a lawn crosses tiles - both painted on their whole-record device, the canvas's
    pixels."""
    from open_garden_planner.ui.canvas.items import CircleItem

    scene = CanvasScene(width_cm=6000.0, height_cm=3000.0)   # 1.8e7 cm²: ½ px/cm
    # (a line across the whole 60 x 30 m plan has a box of 4.2 Mpx at ½ px/cm, above
    # WHOLE_DEVICE_MAX_PIXELS: it is cut to the tile, measured 3,145 px off by at most 6)
    line = PolylineItem([QPointF(40.0, 70.0), QPointF(1500.0, 900.0), QPointF(3000.0, 1700.0)],
                        object_type=ObjectType.PATH, path_fence_style=PathFenceStyle.NONE)
    pen = line.pen()
    pen.setWidthF(2.0)
    pen.setColor(QColor(20, 60, 160))
    adopt_pen(line, pen)
    pond = CircleItem(1024.0, 1024.0, 300.0, object_type=ObjectType.POND_POOL)
    pond_pen = pond.pen()
    pond_pen.setWidthF(6.0)
    from open_garden_planner.core.object_types import StrokeStyle

    pond_pen.setStyle(StrokeStyle.DASHED.to_qt_pen_style())
    adopt_pen(pond, pond_pen)
    scene.addItem(line)
    scene.addItem(pond)
    count, worst, _mean = border_difference(scene)
    assert (count, worst) == (0, 0)
