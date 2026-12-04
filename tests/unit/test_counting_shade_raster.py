"""Tests for the additive counting-raster weighted shade path (issue #855)."""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np

from open_garden_planner.core.shade_aggregation import (
    HeatmapGrid,
    IdentifiedCaster,
    _counting_sun_factor,
    _weighted_sun_factor,
    compute_sun_exposure,
    count_rasterizer_reference,
    point_rasterizer_reference,
)
from open_garden_planner.core.shadow_geometry import (
    GroupedCaster,
    compute_grouped_shadows,
    compute_weighted_shadows,
)
from open_garden_planner.ui.canvas.sun_heatmap import (
    count_rasterize_polygons_qimage,
    rasterize_polygons_qimage,
)

BERLIN = (52.52, 13.405)
MIDSUMMER = date(2026, 6, 21)


def _rect(x: float, y: float, w: float, h: float) -> tuple[tuple[float, float], ...]:
    return ((x, y), (x + w, y), (x + w, y + h), (x, y + h))


def test_counting_sun_factor_matches_weighted_partition_on_overlapping_casters() -> None:
    grid = HeatmapGrid.for_rect(0.0, 0.0, 1000.0, 1000.0, cell_cm=20.0)
    casters = [
        IdentifiedCaster("p1", (_rect(100, 100, 200, 200),), height_cm=200.0, transmittance=0.5),
        IdentifiedCaster("p2", (_rect(200, 150, 200, 200),), height_cm=200.0, transmittance=0.5),
        IdentifiedCaster("p3", (_rect(150, 200, 200, 200),), height_cm=200.0, transmittance=0.7),
        IdentifiedCaster("wall", (_rect(500, 100, 100, 300),), height_cm=250.0, transmittance=0.0),
        IdentifiedCaster("wall2", (_rect(550, 120, 100, 300),), height_cm=250.0, transmittance=0.0),
    ]
    grouped = [
        GroupedCaster(c.footprints, c.height_cm, c.base_cm, transmittance=c.transmittance)
        for c in casters
    ]
    weighted = compute_weighted_shadows(grouped, 25.0, 150.0)
    assert weighted is not None
    expected = _weighted_sun_factor(weighted, grid, point_rasterizer_reference)

    grouped_res = compute_grouped_shadows(grouped, 25.0, 150.0)
    assert grouped_res is not None
    _union, owned = grouped_res
    actual = _counting_sun_factor(
        casters,
        owned,
        25.0,
        150.0,
        grid,
        point_rasterizer_reference,
        count_rasterizer_reference,
    )
    np.testing.assert_allclose(actual, expected, atol=1e-5)


def test_compute_sun_exposure_matches_with_and_without_counting_rasterizer() -> None:
    grid = HeatmapGrid.for_rect(0.0, 0.0, 800.0, 800.0, cell_cm=25.0)
    casters = [
        IdentifiedCaster("a", (_rect(200, 200, 150, 150),), height_cm=180.0, transmittance=0.6),
        IdentifiedCaster("b", (_rect(260, 220, 150, 150),), height_cm=180.0, transmittance=0.6),
        IdentifiedCaster("c", (_rect(450, 200, 80, 200),), height_cm=200.0, transmittance=0.0),
    ]
    baseline = compute_sun_exposure(
        casters, (), *BERLIN, MIDSUMMER, grid, point_rasterizer_reference, step_minutes=60
    )
    counting = compute_sun_exposure(
        casters,
        (),
        *BERLIN,
        MIDSUMMER,
        grid,
        point_rasterizer_reference,
        count_rasterize=count_rasterizer_reference,
        step_minutes=60,
    )
    assert baseline is not None and counting is not None
    np.testing.assert_allclose(counting.minutes, baseline.minutes, atol=1e-3)


def test_qimage_counting_rasterizer_handles_more_than_255_overlapping_casters(qtbot: Any) -> None:
    grid = HeatmapGrid.for_rect(0.0, 0.0, 100.0, 100.0, cell_cm=10.0)
    poly = [list(_rect(20.0, 20.0, 60.0, 60.0))]
    groups = [poly for _ in range(300)]
    counts = count_rasterize_polygons_qimage(groups, grid)
    assert int(counts[5, 5]) == 300
    assert int(counts[0, 0]) == 0


def test_qimage_counting_path_handles_many_lights_at_grazing_sun(qtbot: Any) -> None:
    """500 garden lights at 4 deg grazing sun avoid pairwise clipper partitioning (#855)."""
    grid = HeatmapGrid.for_rect(0.0, 0.0, 2000.0, 2000.0, cell_cm=20.0)
    casters = [
        IdentifiedCaster(
            f"light-{i}",
            (_rect(50.0 + (i % 25) * 70.0, 50.0 + (i // 25) * 70.0, 15.0, 15.0),),
            height_cm=80.0,
            transmittance=0.75,
        )
        for i in range(500)
    ]
    grouped = [
        GroupedCaster(c.footprints, c.height_cm, c.base_cm, transmittance=c.transmittance)
        for c in casters
    ]
    shadows = compute_grouped_shadows(grouped, 4.0, 100.0)
    assert shadows is not None
    _union, owned = shadows
    factor = _counting_sun_factor(
        casters,
        owned,
        4.0,
        100.0,
        grid,
        rasterize_polygons_qimage,
        count_rasterize_polygons_qimage,
    )
    assert factor.shape == (grid.rows, grid.cols)
    assert float(factor.min()) < 0.75  # overlapping grazing shadows compound multiplicatively
    assert float(factor.max()) == 1.0
