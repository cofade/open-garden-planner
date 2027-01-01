"""The real snapshot → SceneSync relief clip path with contextual cut-outs.

3D review of #1343 (3D-003): a 20 × 10 m SAND court with 96 circular 60-vertex
MOSS islands at the cut-out cap rebuilt synchronously after moving one island;
the fixed relief clipping prepares cut-out paths and boundary rings once and
filters them per ridge strip, so the single cut-out edit rebuilds only the court
and does bounded clipping work.
"""

from __future__ import annotations

import math
from typing import Any

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QColor, QPolygonF

from open_garden_planner.core.fill_patterns import FillPattern
from open_garden_planner.core.item_look import fill_brush
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.scene3d import RecordingSink, SceneSync
from open_garden_planner.core.scene3d.builders import production_registry
from open_garden_planner.core.scene3d.context import with_context
from open_garden_planner.core.shadow_geometry import ReliefCutouts
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from open_garden_planner.ui.view3d.snapshot import snapshot_records


def test_a_sand_court_with_96_moss_islands_rebuilds_once_with_bounded_clip_work(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    width, height = 2000.0, 1000.0
    scene = CanvasScene(width_cm=width + 200.0, height_cm=height + 200.0)
    court = RectangleItem(100.0, 100.0, width, height,
                          object_type=ObjectType.TERRACE_PATIO,
                          layer_id=scene.active_layer.id)
    court.fill_pattern = FillPattern.SAND
    court.fill_color = QColor(210, 195, 160)
    court.setBrush(fill_brush(court, court.fill_color))
    scene.addItem(court)
    col_count, row_count = 12, 8
    dx, dy = width / (col_count + 1), height / (row_count + 1)
    radius = min(dx, dy) * 0.18
    islands: list[PolygonItem] = []
    for index in range(96):
        cx = 100.0 + dx * (index % col_count + 1)
        cy = 100.0 + dy * (index // col_count + 1)
        points = [QPointF(cx + radius * math.cos(2.0 * math.pi * k / 60),
                          cy + radius * math.sin(2.0 * math.pi * k / 60))
                  for k in range(60)]
        island = PolygonItem(QPolygonF(points), object_type=ObjectType.LAWN,
                             layer_id=scene.active_layer.id)
        island.fill_pattern = FillPattern.MOSS
        island.fill_color = QColor(75, 99, 55)
        island.setBrush(fill_brush(island, island.fill_color))
        scene.addItem(island)
        islands.append(island)

    records = snapshot_records(scene)
    with_context(records)
    court_id = str(court.item_id)
    cutouts = records[court_id].params.get("lawn_cutouts", ())
    assert len(cutouts) == 96
    assert sum(len(ring) for ring in cutouts) == 5760

    registry = production_registry()
    sink = RecordingSink()
    sync = SceneSync(sink, registry)
    sync.apply(records)
    builds = sync.build_count
    islands[0].setPos(islands[0].pos() + QPointF(1.0, 0.0))
    after = snapshot_records(scene)
    with_context(after)
    assert after[court_id].params.get("lawn_cutouts") != cutouts

    added: list[int] = []
    real_add = ReliefCutouts.add_candidates

    def counting_add(self: object, clipper: object, rows: tuple[float, float],
                     y_padding: float) -> int:
        count = real_add(self, clipper, rows, y_padding)  # type: ignore[arg-type]
        added.append(count)
        return count

    monkeypatch.setattr(ReliefCutouts, "add_candidates", counting_add)
    sync.apply(after)
    assert sync.build_count == builds + 1, "only the court relief rebuilds"
    assert len(added) > 100
    assert sum(added) <= 4 * len(added)
    assert max(added) <= col_count
    assert sum(added) < len(cutouts) * len(added) // 10
    fresh_sink = RecordingSink()
    SceneSync(fresh_sink, registry).apply(after)
    assert sink.state() == fresh_sink.state()


@pytest.mark.parametrize("width,height", [(2000.0, 1000.0), (12900.0, 3000.0)])
def test_a_sand_court_with_96_nested_moss_ellipses_unions_cutouts_and_bounds_clip_work(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch, width: float, height: float,
) -> None:
    """3D-003 round 3: 96 NESTED elliptical masks overlap every strip's row
    interval, so the spaced-island row filter cannot help. The masks are unioned
    once per build: the arrangement collapses to the outer ellipse, one clip path
    per strip instead of 96, with the same excluded region."""
    scene = CanvasScene(width_cm=width + 200.0, height_cm=height + 200.0)
    court = RectangleItem(100.0, 100.0, width, height,
                          object_type=ObjectType.TERRACE_PATIO,
                          layer_id=scene.active_layer.id)
    court.fill_pattern = FillPattern.SAND
    court.fill_color = QColor(210, 195, 160)
    court.setBrush(fill_brush(court, court.fill_color))
    scene.addItem(court)
    islands: list[PolygonItem] = []
    for index in range(96):
        rx = 0.45 * width * (1.0 - 0.002 * index)
        ry = 0.30 * height * (1.0 - 0.002 * index)
        cx, cy = 100.0 + width / 2.0, 100.0 + height / 2.0
        points = [QPointF(cx + rx * math.cos(2.0 * math.pi * k / 62),
                          cy + ry * math.sin(2.0 * math.pi * k / 62))
                  for k in range(62)]
        island = PolygonItem(QPolygonF(points), object_type=ObjectType.LAWN,
                             layer_id=scene.active_layer.id)
        island.fill_pattern = FillPattern.MOSS
        island.fill_color = QColor(75, 99, 55)
        island.setBrush(fill_brush(island, island.fill_color))
        scene.addItem(island)
        islands.append(island)

    records = snapshot_records(scene)
    with_context(records)
    court_id = str(court.item_id)
    cutouts = records[court_id].params.get("lawn_cutouts", ())
    assert len(cutouts) == 96
    assert sum(len(ring) for ring in cutouts) == 5952
    assert len(ReliefCutouts(cutouts)) == 1, "96 nested masks union to the outer ellipse"

    registry = production_registry()
    sink = RecordingSink()
    sync = SceneSync(sink, registry)
    sync.apply(records)
    builds = sync.build_count
    islands[0].setPos(islands[0].pos() + QPointF(1.0, 0.0))
    after = snapshot_records(scene)
    with_context(after)
    assert after[court_id].params.get("lawn_cutouts") != cutouts

    added: list[int] = []
    real_add = ReliefCutouts.add_candidates

    def counting_add(self: object, clipper: object, rows: tuple[float, float],
                     y_padding: float) -> int:
        count = real_add(self, clipper, rows, y_padding)  # type: ignore[arg-type]
        added.append(count)
        return count

    monkeypatch.setattr(ReliefCutouts, "add_candidates", counting_add)
    sync.apply(after)
    assert sync.build_count == builds + 1, "only the court relief rebuilds"
    assert len(added) > 100
    assert max(added) <= 1, "one union path meets a strip, not 96 nested masks"
    assert sum(added) <= len(added)
    fresh_sink = RecordingSink()
    SceneSync(fresh_sink, registry).apply(after)
    assert sink.state() == fresh_sink.state()
