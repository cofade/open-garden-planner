"""Tests for the additive counting-raster weighted shade path (issue #855)."""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np
import pytest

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
    assert int(counts.counts[5, 5]) == 300
    assert int(counts.counts[0, 0]) == 0
    assert not bool(counts.boundary[5, 5])


def test_counting_path_resolves_boundary_cells_to_the_weighted_map(qtbot: Any) -> None:
    """#855: a cell centre on a shadow polygon edge is painted by QPainter's fill
    rule and excluded by the strict rule; the counting path flags it, resolves it
    with exact geometry and matches the weighted map cell for cell."""
    from open_garden_planner.core.shade_aggregation import _counting_sun_factor

    grid = HeatmapGrid.for_rect(0.0, 0.0, 120.0, 120.0, cell_cm=10.0)
    casters = [
        # footprint edge x = 5/15 puts the swept shadow's vertical edge exactly on
        # grid column 1's centre (x = 15) at low suns
        IdentifiedCaster(
            "edge-rect",
            (((5.0, 5.0), (15.0, 5.0), (15.0, 35.0), (5.0, 35.0)),),
            height_cm=80.0, transmittance=0.75,
        ),
        IdentifiedCaster(
            "rotated",
            ((((50.0, 50.0), (90.0, 55.0), (84.0, 85.0), (44.0, 80.0)),)),
            height_cm=120.0, transmittance=0.5,
        ),
        IdentifiedCaster(
            "opaque",
            (((20.0, 0.0), (40.0, 0.0), (40.0, 20.0), (20.0, 20.0)),),
            height_cm=60.0,
        ),
    ]
    grouped = [
        GroupedCaster(c.footprints, c.height_cm, c.base_cm, transmittance=c.transmittance)
        for c in casters
    ]
    for elevation, azimuth in ((10.0, 100.0), (35.0, 200.0)):
        weighted = compute_weighted_shadows(grouped, elevation, azimuth)
        assert weighted is not None
        expected = _weighted_sun_factor(weighted, grid, rasterize_polygons_qimage)
        union, owned = compute_grouped_shadows(grouped, elevation, azimuth)
        raster = count_rasterize_polygons_qimage([owned[0]], grid)
        assert raster.boundary.any(), "the axis-aligned shadow edge must flag its cells"
        actual = _counting_sun_factor(
            casters, owned, elevation, azimuth, grid,
            rasterize_polygons_qimage, count_rasterize_polygons_qimage,
            union_polygons_override=union,
        )
        assert actual is not None
        np.testing.assert_allclose(actual, expected, atol=1e-5)


def test_a_transparent_caster_casts_no_shade(qtbot: Any) -> None:
    """#855: a caster whose explicit transmittance is 1.0 (a gabled greenhouse with
    no frame, FR-SUN-16) casts no shade on the weighted path OR the counting path,
    even when its footprint overlaps a porous caster's shadow edge (senior review
    P0: the unfiltered grouped union lent the transparent caster's union cells a
    neighbour's transmittance, up to 390 minutes of phantom shade)."""
    grid = HeatmapGrid.for_rect(0.0, 0.0, 100.0, 100.0, cell_cm=10.0)
    porous = IdentifiedCaster(
        "porous", (_rect(25.0, 35.0, 25.0, 25.0),), height_cm=100.0, transmittance=0.5)
    transparent = IdentifiedCaster(
        "glass", (_rect(5.0, 15.0, 70.0, 60.0),), height_cm=100.0, transmittance=1.0)
    solid = IdentifiedCaster(
        "house", (_rect(60.0, 20.0, 20.0, 20.0),), height_cm=100.0)

    alone = compute_sun_exposure(
        [porous], (), *BERLIN, MIDSUMMER, grid, rasterize_polygons_qimage, step_minutes=60)
    weighted_glass = compute_sun_exposure(
        [porous, transparent], (), *BERLIN, MIDSUMMER, grid, rasterize_polygons_qimage,
        step_minutes=60)
    counting_alone = compute_sun_exposure(
        [porous], (), *BERLIN, MIDSUMMER, grid, rasterize_polygons_qimage,
        count_rasterize=count_rasterize_polygons_qimage, step_minutes=60)
    counting_glass = compute_sun_exposure(
        [porous, transparent], (), *BERLIN, MIDSUMMER, grid, rasterize_polygons_qimage,
        count_rasterize=count_rasterize_polygons_qimage, step_minutes=60)
    assert alone is not None and weighted_glass is not None
    assert counting_alone is not None and counting_glass is not None
    np.testing.assert_allclose(weighted_glass.minutes, alone.minutes, atol=1e-4)
    np.testing.assert_allclose(counting_alone.minutes, alone.minutes, atol=1e-3)
    np.testing.assert_allclose(counting_glass.minutes, alone.minutes, atol=1e-3)

    # The same overlap at individual suns, with the union of ALL casters passed
    # in as the optimization override (the shape the worker supplies).
    casters = [porous, transparent, solid]
    grouped = [
        GroupedCaster(c.footprints, c.height_cm, c.base_cm, transmittance=c.transmittance)
        for c in casters
    ]
    for elevation, azimuth in ((10.0, 100.0), (25.0, 150.0), (35.0, 200.0), (50.0, 180.0)):
        weighted = compute_weighted_shadows(grouped, elevation, azimuth)
        assert weighted is not None
        expected = _weighted_sun_factor(weighted, grid, rasterize_polygons_qimage)
        union, owned = compute_grouped_shadows(grouped, elevation, azimuth)
        actual = _counting_sun_factor(
            casters, owned, elevation, azimuth, grid,
            rasterize_polygons_qimage, count_rasterize_polygons_qimage,
            union_polygons_override=union,
        )
        assert actual is not None
        np.testing.assert_allclose(actual, expected, atol=1e-5)


def test_a_corner_on_a_cell_centre_is_still_resolved_by_exact_geometry(qtbot: Any) -> None:
    """#855 senior review round 2: a 90-degree opaque corner on a grid cell centre inside
    a porous caster's shadow was missed by the four cardinal shifts (QPainter returned 0
    at the centre and all four probes), losing the opaque shadow (+213.75 min); the four
    diagonal probes flag the cell and exact geometry resolves it."""
    grid = HeatmapGrid.for_rect(0.0, 0.0, 120.0, 120.0, cell_cm=10.0)

    def rect(x: float, y: float, w: float, h: float) -> tuple[tuple[float, float], ...]:
        return ((x, y), (x + w, y), (x + w, y + h), (x, y + h))

    casters = [
        IdentifiedCaster("pergola", (rect(45.0, 5.0, 30.0, 30.0),), height_cm=200.0,
                         transmittance=0.75),
        # its lower-left corner (55.0, 15.0) is the centre of grid cell (row 1, col 5)
        IdentifiedCaster("shed", (rect(55.0, 15.0, 20.0, 20.0),), height_cm=200.0),
    ]
    weighted = compute_sun_exposure(
        casters, (), *BERLIN, MIDSUMMER, grid, rasterize_polygons_qimage, step_minutes=15)
    counted = compute_sun_exposure(
        casters, (), *BERLIN, MIDSUMMER, grid, rasterize_polygons_qimage,
        count_rasterize=count_rasterize_polygons_qimage, step_minutes=15)
    assert weighted is not None and counted is not None
    assert float(counted.minutes[1, 5]) == pytest.approx(45.0)
    np.testing.assert_allclose(counted.minutes, weighted.minutes, atol=1e-3)


def test_counting_path_resolves_every_union_pixel_the_counts_missed(qtbot: Any) -> None:
    """#855 senior review P1: a reference counting rasterizer has no boundary mask,
    and a painter's fill rule can miss a cell inside the union; those cells must be
    resolved by exact geometry instead of staying at full sun inside the union."""
    grid = HeatmapGrid.for_rect(0.0, 0.0, 120.0, 120.0, cell_cm=10.0)
    casters = [
        IdentifiedCaster(
            "edge-rect",
            (((5.0, 5.0), (15.0, 5.0), (15.0, 35.0), (5.0, 35.0)),),
            height_cm=80.0, transmittance=0.75,
        ),
        IdentifiedCaster(
            "rotated",
            ((((50.0, 50.0), (90.0, 55.0), (84.0, 85.0), (44.0, 80.0)),)),
            height_cm=120.0, transmittance=0.5,
        ),
        IdentifiedCaster(
            "opaque",
            (((20.0, 0.0), (40.0, 0.0), (40.0, 20.0), (20.0, 20.0)),),
            height_cm=60.0,
        ),
    ]
    grouped = [
        GroupedCaster(c.footprints, c.height_cm, c.base_cm, transmittance=c.transmittance)
        for c in casters
    ]
    for elevation, azimuth in ((10.0, 100.0), (35.0, 200.0)):
        weighted = compute_weighted_shadows(grouped, elevation, azimuth)
        assert weighted is not None
        expected = _weighted_sun_factor(weighted, grid, rasterize_polygons_qimage)
        union, owned = compute_grouped_shadows(grouped, elevation, azimuth)
        actual = _counting_sun_factor(
            casters, owned, elevation, azimuth, grid,
            rasterize_polygons_qimage, count_rasterizer_reference,
            union_polygons_override=union,
        )
        assert actual is not None
        np.testing.assert_allclose(actual, expected, atol=1e-5)


def test_many_lights_at_grazing_sun_match_the_weighted_map_without_the_partition(
    qtbot: Any, monkeypatch: Any
) -> None:
    """#855: hundreds of garden lights at a grazing sun count per group instead of
    the pairwise partition, and give the weighted path's map cell for cell."""
    from open_garden_planner.core import shade_aggregation

    grid = HeatmapGrid.for_rect(0.0, 0.0, 1000.0, 1000.0, cell_cm=20.0)
    casters = [
        IdentifiedCaster(
            f"light-{i}",
            # off the grid lines, so the map equality is about the algorithm and not
            # about a cell centre lying exactly on a footprint edge (pinned separately)
            (_rect(37.0 + (i % 20) * 45.0, 41.0 + (i // 20) * 45.0, 12.0, 12.0),),
            height_cm=80.0, transmittance=0.75,
        )
        for i in range(120)
    ]
    grouped = [
        GroupedCaster(c.footprints, c.height_cm, c.base_cm, transmittance=c.transmittance)
        for c in casters
    ]
    weighted = compute_weighted_shadows(grouped, 10.0, 100.0)
    assert weighted is not None
    expected = _weighted_sun_factor(weighted, grid, rasterize_polygons_qimage)

    def fail(*_args, **_kwargs):
        raise AssertionError("the pairwise partition must not run")

    monkeypatch.setattr(shade_aggregation, "compute_weighted_shadows", fail)
    result = compute_sun_exposure(
        casters, (), *BERLIN, MIDSUMMER, grid, rasterize_polygons_qimage,
        count_rasterize=count_rasterize_polygons_qimage, step_minutes=15,
    )
    assert result is not None
    # compare a single sample directly (the day loop uses the same factor function)
    union, owned = compute_grouped_shadows(grouped, 10.0, 100.0)
    actual = _counting_sun_factor(
        casters, owned, 10.0, 100.0, grid,
        rasterize_polygons_qimage, count_rasterize_polygons_qimage,
        union_polygons_override=union,
    )
    assert actual is not None
    np.testing.assert_allclose(actual, expected, atol=1e-5)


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
