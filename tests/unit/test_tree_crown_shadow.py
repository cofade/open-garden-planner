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
    assert "d.u(*PALM_FROND_TIPS, count)" in inspect.getsource(plants._palm)


def test_a_palm_crown_is_an_ellipsoid_from_its_frond_tips() -> None:
    shell = crown_shadow_shell("TREE", "Windmill Palm", None, 150.0, 500.0)
    low, high = _z_span(shell)
    assert low == pytest.approx(sum(plants.PALM_FROND_TIPS) / 2.0 * 500.0)
    assert high == pytest.approx(500.0)


def test_a_cactus_shades_its_body_from_the_ground() -> None:
    """#1196: a cactus assigned to a tree is a rosette-shaped recipe but a tall body.
    A ground prism shaded the whole footprint all day; its shade is the body's
    ellipsoid from the ground to the top, as the 3D build casts it."""
    shell = crown_shadow_shell("TREE", "Prickly Pear", None, 200.0, 500.0)
    assert shell
    low, high = _z_span(shell)
    assert low == pytest.approx(0.0)
    assert high == pytest.approx(500.0)
    assert _reach(shell) == pytest.approx(0.85 * 200.0)
    # A non-cactus rosette keeps the footprint prism.
    assert crown_shadow_shell("TREE", "Lettuce", None, 20.0, 30.0) == ()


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
        is_plant=True, is_tree=True, roof_convex=True)
    grid = HeatmapGrid.for_rect(700.0, 100.0, 800.0, 800.0, cell_cm=20.0)

    def minutes(casters: list) -> np.ndarray:
        result = compute_sun_exposure(casters, [], 52.52, 13.405, date(2026, 6, 21), grid,
                                      point_rasterizer_reference)
        assert result is not None
        return result.minutes

    as_tree = minutes([bed, tree])
    as_no_plant = minutes([bed, replace(tree, is_plant=False, is_tree=False)])
    assert np.array_equal(as_tree, as_no_plant)


@pytest.mark.parametrize("base", [0.0, 38.0])
@pytest.mark.parametrize("plane", [0.0, 60.0, 250.0])
@pytest.mark.parametrize(("elevation", "azimuth"), [(8.0, 70.0), (35.0, 150.0), (61.0, 180.0),
                                                    (20.0, 290.0)])
def test_the_convex_hull_is_the_union_of_the_projected_triangles(
        base: float, plane: float, elevation: float, azimuth: float) -> None:
    """``roof_convex``'s fast path (PR #1050 review: raw triangles cost a 40-tree plan
    3x) casts the same region as every triangle projected and united — on the ground,
    on a tree's raised soil, and on a raised receiver's plane through the crown."""
    import pyclipper

    from open_garden_planner.core.shadow_geometry import (
        _roof_caster_paths_int,
        _union_int,
        shadow_direction_scene,
    )

    for species in ("Apple Tree", "Spruce"):
        shell = crown_shadow_shell("TREE", species, None, 200.0, 600.0)
        direction = shadow_direction_scene(azimuth)
        exact = _union_int(_roof_caster_paths_int(shell, elevation, direction, base_cm=base,
                                                  receiver_elev_cm=plane))
        fast = _roof_caster_paths_int(shell, elevation, direction, base_cm=base,
                                      receiver_elev_cm=plane, convex=True)
        assert len(fast) == 1 and len(exact) == 1, (species, len(fast), len(exact))
        area_exact = abs(pyclipper.Area(exact[0]))
        clipper = pyclipper.Pyclipper()
        clipper.AddPath(exact[0], pyclipper.PT_SUBJECT, True)
        clipper.AddPath(fast[0], pyclipper.PT_CLIP, True)
        xor = clipper.Execute(pyclipper.CT_XOR, pyclipper.PFT_NONZERO, pyclipper.PFT_NONZERO)
        # the same region up to the integer grid's rounding along the outline
        assert sum(abs(pyclipper.Area(path)) for path in xor) < 1e-4 * area_exact, species


def test_a_raised_receiver_at_a_crowns_rounded_top_is_not_under_a_prism() -> None:
    """PR #1050 review (P1): with nothing of the shell above a raised receiver's plane
    (here the top rounds to the receiver's height) the tree shades nothing there; it
    must not fall back to its footprint prism, an all-day disc."""
    from datetime import date

    from open_garden_planner.core.shade_aggregation import (
        HeatmapGrid,
        IdentifiedCaster,
        SunReceiver,
        compute_sun_exposure,
        point_rasterizer_reference,
    )
    from open_garden_planner.core.shadow_geometry import circle_footprint

    height = 100.0004
    shell = crown_shadow_shell("TREE", "Apple Tree", None, 200.0, height)
    tree = IdentifiedCaster(
        "tree", (tuple(circle_footprint(0.0, 0.0, 200.0)),), height,
        roof_triangles=shell, is_plant=True, is_tree=True, roof_convex=True)
    grid = HeatmapGrid.for_rect(-300.0, -300.0, 600.0, 600.0, cell_cm=50.0)
    receiver = SunReceiver("raised", 0.0, 100.0, elevation_cm=100.0)
    result = compute_sun_exposure([tree], [receiver], 52.52, 13.405, date(2026, 6, 21), grid,
                                  point_rasterizer_reference)
    assert result is not None
    open_sky = float(result.minutes.max())
    assert dict(result.receiver_minutes)["raised"] == pytest.approx(open_sky)


def test_the_weighted_path_casts_a_convex_shell_as_its_triangles_united() -> None:
    """``compute_weighted_shadows`` reads ``roof_convex`` too (the overlay's path), also
    beside a porous caster: the same shade as the shell's triangles, one ring."""
    import pyclipper

    from open_garden_planner.core.shade_aggregation import IdentifiedCaster
    from open_garden_planner.core.shadow_geometry import (
        circle_footprint,
        compute_weighted_shadows,
    )

    shell = crown_shadow_shell("TREE", "Apple Tree", None, 200.0, 600.0)
    footprint = (tuple(circle_footprint(0.0, 0.0, 200.0)),)
    hedge = IdentifiedCaster("hedge", (((400.0, -50.0), (900.0, -50.0), (900.0, 50.0),
                                        (400.0, 50.0)),), 150.0, transmittance=0.5)
    areas = []
    for convex in (True, False):
        tree = IdentifiedCaster("tree", footprint, 600.0, roof_triangles=shell,
                                is_plant=True, is_tree=True, roof_convex=convex)
        result = compute_weighted_shadows([tree, hedge], 35.0, 150.0)
        assert result is not None
        owned, _through = result.owned_shadows[0]
        assert owned
        areas.append(sum(abs(pyclipper.Area([(round(x * 1000), round(y * 1000)) for x, y in ring]))
                         for ring in owned))
    assert areas[0] == pytest.approx(areas[1], rel=1e-6)


def test_a_flat_shell_casts_nothing_rather_than_a_sliver() -> None:
    """Degenerate input to the hull: collinear corners have no area, so no ring."""
    from open_garden_planner.core.shadow_geometry import (
        _roof_caster_paths_int,
        shadow_direction_scene,
    )

    flat = (((0.0, 0.0, 100.0), (100.0, 0.0, 100.0), (200.0, 0.0, 100.0)),)
    assert _roof_caster_paths_int(flat, 35.0, shadow_direction_scene(180.0), convex=True) == []


def test_a_tree_that_is_no_circle_keeps_its_prism_and_the_plant_rule(qtbot) -> None:
    """A TREE drawn as a rectangle has no crown shell (3D builds it as a prism too):
    no roof triangles, and it is no ``is_tree`` - #830's sparing applies to it."""
    from datetime import date

    from open_garden_planner.core.object_height import METADATA_KEY
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
    from open_garden_planner.ui.canvas.sun_shadow_controller import collect_identified_casters

    scene = CanvasScene(2000.0, 2000.0)
    tree = RectangleItem(500.0, 500.0, 300.0, 300.0, object_type=ObjectType.TREE)
    tree.metadata[METADATA_KEY] = 600.0
    scene.addItem(tree)
    (caster,) = [c for c in collect_identified_casters(scene, date(2026, 6, 21))
                 if c.item_id == str(tree.item_id)]
    assert caster.roof_triangles == () and not caster.is_tree and not caster.roof_convex
    assert caster.is_plant
