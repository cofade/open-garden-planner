"""The crown a tree's 2D shade is cast from (PR #1050, owner's manual test).

A prism from the ground shaded the ground under every crown all day; the shell is
the crown on a bare trunk, shaped by the tree's own 3D archetype.
"""
from __future__ import annotations

import inspect

import pytest

from open_garden_planner.core.scene3d.builders import plants
from open_garden_planner.core.scene3d.builders.plants import (
    CANOPY_CROWN_BASE,
    CONIFER_FOOT,
    crown_shadow_shell,
)


def _z_span(shell: tuple) -> tuple[float, float]:
    zs = [z for triangle in shell for _x, _y, z in triangle]
    return min(zs), max(zs)


def _reach(shell: tuple) -> float:
    return max((x * x + y * y) ** 0.5 for triangle in shell for x, y, _z in triangle)


@pytest.mark.parametrize("species", ["Apple Tree", "Birch", "Cherry Tree", ""])
def test_a_deciduous_crown_is_an_ellipsoid_over_a_bare_trunk(species: str) -> None:
    shell = crown_shadow_shell("TREE", species, None, 200.0, 600.0)
    assert shell, species
    low, high = _z_span(shell)
    assert low == pytest.approx(sum(CANOPY_CROWN_BASE) / 2.0 * 600.0)
    assert high == pytest.approx(600.0)
    assert _reach(shell) == pytest.approx(200.0)


def test_a_conifer_crown_is_a_cone_from_its_foot() -> None:
    shell = crown_shadow_shell("TREE", "Spruce", None, 120.0, 800.0)
    low, high = _z_span(shell)
    assert low == pytest.approx(CONIFER_FOOT * 800.0)
    assert high == pytest.approx(800.0)
    # the apex is one point on the axis, the rim the full radius at the foot
    tops = {(x, y) for triangle in shell for x, y, z in triangle if z == pytest.approx(800.0)}
    assert tops == {(0.0, 0.0)}
    assert _reach(shell) == pytest.approx(120.0)


@pytest.mark.parametrize(("radius", "height"), [(0.0, 600.0), (200.0, 0.0),
                                                (float("nan"), 600.0), (200.0, float("inf"))])
def test_no_shell_for_a_size_that_is_not_one(radius: float, height: float) -> None:
    assert crown_shadow_shell("TREE", "Apple Tree", None, radius, height) == ()


def test_a_plant_that_is_not_a_tree_archetype_keeps_its_prism() -> None:
    assert crown_shadow_shell("SHRUB", "Lavender", None, 30.0, 60.0) == ()


def test_the_shell_reads_the_builders_own_crown_numbers() -> None:
    """Drift guard: the deciduous and conifer builders start their crowns at the
    constants the shell reads, so a builder change cannot leave the 2D shade behind."""
    assert "d.uf(*CANOPY_CROWN_BASE)" in inspect.getsource(plants._canopy)
    assert "CONIFER_FOOT * h" in inspect.getsource(plants._conifer)
    assert "PALM_CROWN * h" in inspect.getsource(plants._palm)


def test_a_tree_in_a_raised_bed_spares_nothing_in_the_map() -> None:
    """Senior review (Gemini, round 7): a tree standing in a raised bed must not spare
    the bed in the cells under its overhanging crown - that erased the bed's shadow
    on open ground around it. A tree's cells are the ground: the map equals the one
    of the same tree that is no plant at all."""
    from dataclasses import replace
    from datetime import date

    import numpy as np

    from open_garden_planner.core.shade_aggregation import (
        HeatmapGrid,
        IdentifiedCaster,
        compute_sun_exposure,
        point_rasterizer_reference,
    )
    from open_garden_planner.core.shadow_geometry import circle_footprint

    bed = IdentifiedCaster("bed", (((1000.0, 400.0), (1200.0, 400.0), (1200.0, 520.0),
                                    (1000.0, 520.0)),), 40.0, holds_plants=True)
    shell = crown_shadow_shell("TREE", "Apple Tree", None, 200.0, 600.0)
    tree = IdentifiedCaster(
        "tree", (tuple(circle_footprint(1100.0, 460.0, 200.0)),), 600.0, 38.0,
        roof_triangles=tuple(tuple((x + 1100.0, y + 460.0, z) for x, y, z in t) for t in shell),
        is_plant=True, is_tree=True)
    grid = HeatmapGrid.for_rect(700.0, 100.0, 800.0, 800.0, cell_cm=20.0)

    def minutes(casters: list) -> np.ndarray:
        result = compute_sun_exposure(casters, [], 52.52, 13.405, date(2026, 6, 21), grid,
                                      point_rasterizer_reference)
        assert result is not None
        return result.minutes

    as_tree = minutes([bed, tree])
    as_no_plant = minutes([bed, replace(tree, is_plant=False, is_tree=False)])
    assert np.array_equal(as_tree, as_no_plant)
