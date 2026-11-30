"""Measure #475: one tile's paint time and tile-border differences against the canvas.

Run: ``python -m tests.integration.ground_bake_border_measure`` (needs the worktree's
``src`` on the path). Prints the issue's two tables. CPU only - no 3D engine.
"""

from __future__ import annotations

import gc
import sys
import time
from typing import Any

import numpy as np
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication

from open_garden_planner.core.item_look import adopt_pen
from open_garden_planner.core.object_types import ObjectType, PathFenceStyle, StrokeStyle
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items import CircleItem, PolygonItem, PolylineItem
from open_garden_planner.ui.view3d.ground_bake import GroundBaker
from tests.integration.ground_bake_support import Bake, TimedBaker, canvas_render, canvas_rgb

PLAN_W, PLAN_D = 1100.0, 700.0  # 3 x 2 tiles at 1 px/cm


def border_cases() -> dict[str, Any]:
    """The issue's three tile-border cases, each a fresh scene."""

    def line(style: Any) -> CanvasScene:
        scene = CanvasScene(width_cm=PLAN_W, height_cm=PLAN_D)
        item = PolylineItem([QPointF(23.3, 41.7), QPointF(611.9, 377.2), QPointF(1077.4, 655.8)],
                            object_type=ObjectType.PATH, path_fence_style=PathFenceStyle.NONE)
        pen = item.pen()
        pen.setWidthF(1.0)
        pen.setColor(QColor(20, 60, 160))
        if style is not None:
            pen.setStyle(style)
        adopt_pen(item, pen)
        scene.addItem(item)
        return scene

    def circle() -> CanvasScene:
        scene = CanvasScene(width_cm=PLAN_W, height_cm=PLAN_D)
        item = CircleItem(520.0, 250.0, 110.0, object_type=ObjectType.POND_POOL)
        pen = item.pen()
        pen.setColor(QColor(20, 60, 160))
        pen.setWidthF(7.5)
        pen.setStyle(StrokeStyle.DASHED.to_qt_pen_style())
        adopt_pen(item, pen)
        scene.addItem(item)
        return scene

    return {"1 px solid line across six tiles": lambda: line(None),
            "1 px dashed line": lambda: line(StrokeStyle.DASHED.to_qt_pen_style()),
            "dashed circle of 110 cm across a border": circle}


def border_difference(scene: CanvasScene) -> tuple[int, int, float]:
    bake = Bake(scene, baker=GroundBaker(bare_rgb=canvas_rgb(), budget_s=None, surface_outlines=True))
    bake.step()
    delta = np.abs(bake.image()[..., :3] - canvas_render(scene, bake.grid)[..., :3]).max(axis=2)
    return int((delta > 8).sum()), int(delta.max()), float(np.abs(
        bake.image()[..., :3] - canvas_render(scene, bake.grid)[..., :3]).mean())


def comb(vertices: int, x: float = 20.0, y: float = 20.0, side: float = 470.0) -> list[QPointF]:
    """A COMB inside one tile: every tooth crosses every scanline of it."""
    teeth = vertices // 4
    step = side / teeth
    points: list[QPointF] = []
    for k in range(teeth):
        left = x + k * step
        points += [QPointF(left, y), QPointF(left, y + side), QPointF(left + step * 0.5, y + side),
                   QPointF(left + step * 0.5, y)]
    return points


def gravel_zigzag(points: int, x0: float) -> PolylineItem:
    """A gravel path of ``points`` points folded into one tile."""
    line = [QPointF(x0 + 400.0 * (k % 2), 30.0 + 440.0 * k / (points - 1)) for k in range(points)]
    item = PolylineItem(line, object_type=ObjectType.PATH, path_fence_style=PathFenceStyle.GRAVEL_PATH)
    pen = item.pen()
    pen.setWidthF(20.0)
    adopt_pen(item, pen)
    return item


def time_cases() -> dict[str, Any]:
    def gravel() -> CanvasScene:
        scene = CanvasScene(width_cm=500.0, height_cm=500.0)  # ONE tile
        scene.addItem(gravel_zigzag(16_384, 40.0))
        scene.addItem(gravel_zigzag(16_384, 60.0))
        return scene

    def combed(translucent: bool) -> CanvasScene:
        scene = CanvasScene(width_cm=500.0, height_cm=500.0)
        item = PolygonItem(comb(16_384), object_type=ObjectType.LAWN)
        if translucent:
            item.setOpacity(0.5)
        scene.addItem(item)
        return scene

    return {"two gravel paths of 16,384 points": gravel,
            "ONE comb polygon of 16,384 vertices": lambda: combed(False),
            "ONE comb polygon, translucent": lambda: combed(True)}


def pass_times(scene: CanvasScene, collector: dict[str, float] | None = None
               ) -> tuple[list[float], int]:
    """The product's baker (budget on): the time of every ``bake`` call - the pass's
    painting, without the snapshot around it - until nothing is pending.

    #1094: the objects alive before the bake are collected once and then frozen out of
    Python's cyclic collector for the passes. Under ``pytest tests/ -m perf`` they are
    the whole collected suite - about 900,000 objects for 27,864 items - and ONE full
    collection over them measured 163 to 514 ms on the dev box (Windows) and 208 to
    246 ms in WSL Ubuntu. Unfrozen, such a collection is charged to whichever pass
    crosses the collector's threshold. The app has no such heap. The bake's own objects
    are still collected as usual: only the older objects are left out.

    ``collector``, when given, receives what the collector did: ``collect_ms`` (the
    collection before the passes, untimed), ``frozen`` (objects left out) and
    ``full_collections`` (generation-2 collections during the passes)."""
    baker = TimedBaker()
    bake = Bake(scene, baker=baker)
    started = time.perf_counter()
    gc.collect()
    collect_ms = (time.perf_counter() - started) * 1000.0
    gc.freeze()
    full_before = gc.get_stats()[2]["collections"]
    try:
        bake.step()
        bake.finish()
    finally:
        full_during = gc.get_stats()[2]["collections"] - full_before
        if collector is not None:
            collector.update(collect_ms=collect_ms, frozen=float(gc.get_freeze_count()),
                             full_collections=float(full_during))
        gc.unfreeze()
    times = [ms / 1000.0 for ms in baker.milliseconds]
    return times, len(times)


def main() -> None:
    _app = QApplication.instance() or QApplication(sys.argv)
    only = sys.argv[1] if len(sys.argv) > 1 else "all"
    if only in ("all", "border"):
        print("| Case | Pixels > 8 | Largest | Mean |")
        for name, make in border_cases().items():
            count, worst, mean = border_difference(make())
            print(f"| {name} | {count} | {worst} | {mean:.4f} |", flush=True)
    if only in ("all", "time"):
        print("| In the tile | longest pass | passes | total |")
        for name, make in time_cases().items():
            times, passes = pass_times(make())
            print(f"| {name} | {max(times) * 1000:.1f} ms | {passes} | {sum(times):.2f} s |", flush=True)


if __name__ == "__main__":
    main()
