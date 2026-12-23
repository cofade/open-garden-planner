"""#1232: protect blossom, fruit and crown mass before allocating extra detail.

The reference crown and every baseline complete seasonal unit keep their triangles
before discretionary leaf or structural detail may spend spare capacity.  Seasonal
geometry is unchanged at peak and partial phase under injected unit demand, budgets
stay integer and non-negative at every LOD and seed, and unit boundaries are whole.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from typing import Any

import numpy as np
import pytest

from open_garden_planner.core.plant_art import (
    CATEGORY_TRAITS,
    SPECIES_TRAITS,
    SpriteRef,
    traits_for,
)
from open_garden_planner.core.plant_art.traits3d import (
    override_signature,
    traits_with_override_json,
    validate_traits3d_override,
)
from open_garden_planner.core.plant_forge import (
    DEFAULT_FORGE_CACHE,
    LOD0,
    LOD1,
    LOD2,
    PART_FOLIAGE,
    PART_WOOD,
    SEASONAL_PARTS,
    DetailDemand,
    ForgeAllocation,
    ForgeCache,
    diagnose_forge_plant,
    forge_plant,
    plan_forge_allocation,
)
from open_garden_planner.core.plant_forge.accents import (
    FLOWER_PART,
    FRUIT_PART,
    build_accents,
)
from open_garden_planner.core.plant_forge.budget import (
    crown_flower_tied_count,
    crown_flower_twig_shares,
    flower_triangles,
    has_far_crop,
    plan_accent_family,
    tree_base_leaf_length,
    tree_leaf_reserve,
)
from open_garden_planner.core.plant_forge.foliage import (
    LEAF_TRIANGLES,
    LEAF_VERTICES,
    REFERENCE_LEAF_TRIANGLES,
    crown_leaf_area_cm2,
    crown_leaf_budget,
)
from open_garden_planner.core.plant_forge.lod import triangle_budget_for_lod

CANOPIES: tuple[SpriteRef, ...] = tuple(
    SpriteRef(group, name)
    for group, table in (("species", SPECIES_TRAITS), ("categories", CATEGORY_TRAITS))
    for name, traits in sorted(table.items())
    if traits.archetype == "canopy"
)
CROP_CANOPIES: tuple[SpriteRef, ...] = tuple(
    sprite for sprite in CANOPIES if traits_for(sprite).flower is not None or has_far_crop(traits_for(sprite))
)
LEAN = override_signature(validate_traits3d_override({
    "crown": {"lobe_bias_az_deg": 225.0, "lobe_bias_strength": 0.3},
}))
FORK = override_signature(validate_traits3d_override({
    "crown": {"shape": "vase", "trunk_share": 0.34,
              "lobe_bias_az_deg": 225.0, "lobe_bias_strength": 0.25},
    "branching": {"basal_stems": 2, "fork_height_share": 0.18,
                  "fork_spread_deg": 34.0, "gnarl": 0.16},
}))


def _mesh(parts: tuple[Any, ...], name: str) -> Any | None:
    part = next((p for p in parts if p.name == name), None)
    return None if part is None else part.mesh


def _visible_triangles(mesh: Any, season: float) -> np.ndarray:
    """Boolean mask of triangles whose unit phase is below ``season`` (screen.vert's rule)."""
    return np.all(mesh.uvs[:, 1][mesh.indices] < season, axis=1)


def _raster_mask(mesh: Any, season: float, height: float, radius: float, grid: int = 64) -> np.ndarray:
    mask = np.zeros((grid, grid), dtype=bool)
    if mesh is None:
        return mask
    visible = _visible_triangles(mesh, season)
    tri = mesh.indices[visible]
    if len(tri) == 0:
        return mask
    pos = mesh.positions.astype(np.float64)[tri]
    mask_bary = ((0.6, 0.2, 0.2), (0.2, 0.6, 0.2), (0.2, 0.2, 0.6), (1 / 3, 1 / 3, 1 / 3))
    xs_parts = []
    zs_parts = []
    for a, b, c in mask_bary:
        q = pos[:, 0, :] * a + pos[:, 1, :] * b + pos[:, 2, :] * c
        xs_parts.append(q[:, 0])
        zs_parts.append(q[:, 2])
    xs = np.concatenate(xs_parts)
    zs = np.concatenate(zs_parts)
    ix = np.clip(((xs + radius) / (2.0 * radius) * grid).astype(np.int64), 0, grid - 1)
    iz = np.clip((zs / height * grid).astype(np.int64), 0, grid - 1)
    mask[iz, ix] = True
    return mask


def _components(mask: np.ndarray) -> int:
    work = mask.copy()
    height, width = work.shape
    count = 0
    for y in range(height):
        for x in range(width):
            if not work[y, x]:
                continue
            count += 1
            stack = [(y, x)]
            work[y, x] = False
            while stack:
                cy, cx = stack.pop()
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < height and 0 <= nx < width and work[ny, nx]:
                            work[ny, nx] = False
                            stack.append((ny, nx))
    return count


def _seasonal_metrics(parts: tuple[Any, ...], height: float, radius: float, season: float) -> dict[str, Any]:
    flowers = _mesh(parts, FLOWER_PART)
    fruits = _mesh(parts, FRUIT_PART)
    mask = _raster_mask(flowers, season, height, radius)
    colour = [0.0, 0.0, 0.0]
    flower_units = 0
    if flowers is not None:
        visible = _visible_triangles(flowers, season)
        if np.any(visible):
            tri = flowers.indices[visible]
            colour = flowers.colors[tri, :3].astype(np.float64).mean(axis=(0, 1)).tolist()
            flower_units = len(np.unique(flowers.uvs[:, 1][np.unique(tri.ravel())]))
    fruit_units = 0
    if fruits is not None:
        visible = _visible_triangles(fruits, season)
        if np.any(visible):
            tri = fruits.indices[visible]
            fruit_units = len(np.unique(fruits.uvs[:, 1][np.unique(tri.ravel())]))
    return {
        "area": int(mask.sum()),
        "coverage": float(mask.mean()),
        "components": _components(mask),
        "colour": colour,
        "flower_units": flower_units,
        "fruit_units": fruit_units,
    }


def _assert_whole_phase_triangles(parts: tuple[Any, ...]) -> None:
    for part in parts:
        if part.name not in (FRUIT_PART, FLOWER_PART):
            continue
        mesh = part.mesh
        if mesh.triangle_count == 0:
            continue
        assert np.isfinite(mesh.positions).all()
        assert int(mesh.indices.max()) < mesh.vertex_count
        tri_phase = mesh.uvs[:, 1][mesh.indices]
        assert np.all(tri_phase == tri_phase[:, :1]), part.name


# ── the issue's measured cherry and injected demand at three scales ─────────────

def test_a_higher_demand_never_evicts_the_baseline_seasonal_family() -> None:
    sprite = SpriteRef("species", "cherry_tree")
    traits = traits_for(sprite)
    height, radius, seed = 550.0, 260.0, 303
    baseline = forge_plant(sprite, height, radius, seed=seed, lod=LOD0, cache=None)
    base_counts = {p.name: p.mesh.triangle_count for p in baseline}
    assert base_counts == {"wood": 3636, "foliage": 7186, "fruits": 480, "flowers": 13624}
    wood = _mesh(baseline, PART_WOOD)
    assert wood is not None
    base_alloc = plan_forge_allocation(
        traits, height, radius, lod=LOD0,
        wood_triangles=wood.triangle_count, wood_vertices=wood.vertex_count,
    )
    assert base_alloc.reference_leaf_count == 3593
    assert base_alloc.reference_leaf_triangles == 7186
    # #1235/#1236: the tight cherry trades filler diamonds for half-budget folded
    # ovate leaves and keeps the planned crown area; the reference formula is intact.
    assert base_alloc.baseline_leaf_count == base_alloc.leaf_count == 2246
    assert base_alloc.detailed_leaf_count == 449
    assert base_alloc.leaf_profile == "ovate"
    assert base_alloc.leaf_triangles == 7186
    base_len = tree_base_leaf_length(traits, height, LOD0)
    reference_count, reference_length = crown_leaf_budget(
        height, radius, traits.crown.trunk_share, base_len,
        traits.leaf.width_ratio,
        max(1, (triangle_budget_for_lod(LOD0) - wood.triangle_count - tree_leaf_reserve(traits, LOD0))
            // LEAF_TRIANGLES),
    )
    assert reference_count == 3593
    assert base_alloc.leaf_area == pytest.approx(
        crown_leaf_area_cm2(reference_count, reference_length, traits.leaf.width_ratio),
        rel=1e-12,
    )
    assert base_alloc.discretionary_triangles == 74
    assert base_alloc.accent_units("fruit") == 20
    assert base_alloc.accent_units("crown_flowers") == 1048
    # #974 flower cloud: the baseline crown remains hundreds of enlarged blossoms.
    flower = traits.flower
    assert flower is not None
    flower_entry = next(e for e in base_alloc.accents if e.kind == "crown_flowers")
    assert flower_entry.units >= 400
    assert flower_entry.radius_cm > flower.radius_cm
    assert flower_entry.triangles == base_counts[FLOWER_PART]
    assert base_alloc.estimated_vertex_bytes > 0

    base_metrics = {
        season: _seasonal_metrics(baseline, height, radius, season)
        for season in (1.0, 0.5)
    }
    max_leaves = max(1, (triangle_budget_for_lod(LOD0) - wood.triangle_count - 512) // LEAF_TRIANGLES)
    base_len = tree_base_leaf_length(traits, height, LOD0)
    demands = []
    for scale in (1.0, 0.8, 0.5):
        requested, _length = crown_leaf_budget(
            height, radius, traits.crown.trunk_share, base_len * scale,
            traits.leaf.width_ratio, max_leaves,
        )
        demands.append(DetailDemand(extra_leaf_units=max(0, requested - base_alloc.reference_leaf_count)))
    assert demands[0].extra_leaf_units == 0
    assert demands[1].extra_leaf_units > 0 and demands[2].extra_leaf_units > demands[1].extra_leaf_units
    demands.append(DetailDemand(extra_leaf_units=1_000_000))

    for demand in demands:
        parts = forge_plant(
            sprite, height, radius, seed=seed, lod=LOD0, cache=None,
            detail_demand=demand,
        )
        allocation = plan_forge_allocation(
            traits, height, radius, lod=LOD0,
            wood_triangles=wood.triangle_count, wood_vertices=wood.vertex_count,
            detail_demand=demand,
        )
        assert isinstance(allocation, ForgeAllocation)
        assert sum(p.mesh.triangle_count for p in parts) <= triangle_budget_for_lod(LOD0)
        assert allocation.total_planned_triangles <= allocation.budget
        assert allocation.discretionary_triangles >= 0
        assert allocation.leaf_area >= 0.0
        assert allocation.estimated_vertex_bytes >= 0
        # Seasonal families are identical to the original, at peak and partial phase.
        for name in (FLOWER_PART, FRUIT_PART):
            base_part = _mesh(baseline, name)
            demanded = _mesh(parts, name)
            assert base_part is not None and demanded is not None
            assert demanded.triangle_count == base_part.triangle_count
            np.testing.assert_array_equal(demanded.positions, base_part.positions)
            np.testing.assert_array_equal(demanded.colors, base_part.colors)
            np.testing.assert_array_equal(demanded.uvs, base_part.uvs)
            np.testing.assert_array_equal(demanded.indices, base_part.indices)
        assert allocation.summary_units() == base_alloc.summary_units()
        for entry, base_entry in zip(allocation.accents, base_alloc.accents, strict=True):
            assert entry.units == base_entry.units
            assert entry.triangles == base_entry.triangles
            assert entry.radius_cm == pytest.approx(base_entry.radius_cm)
        # Higher demand only adds spare whole leaves; the baseline crown is untouched.
        extra_leaves = allocation.leaf_count - base_alloc.baseline_leaf_count
        assert extra_leaves >= 0
        spare = allocation.discretionary_triangles + extra_leaves * LEAF_TRIANGLES
        assert spare <= base_alloc.discretionary_triangles
        assert allocation.leaf_count >= base_alloc.baseline_leaf_count
        assert allocation.leaf_area >= base_alloc.leaf_area
        baseline_foliage = _mesh(baseline, PART_FOLIAGE)
        demanded_foliage = _mesh(parts, PART_FOLIAGE)
        assert baseline_foliage is not None and demanded_foliage is not None
        prefix = allocation.reference_leaf_vertex_count
        np.testing.assert_array_equal(
            demanded_foliage.positions[:prefix], baseline_foliage.positions[:prefix]
        )
        np.testing.assert_array_equal(
            demanded_foliage.colors[:prefix], baseline_foliage.colors[:prefix]
        )
        np.testing.assert_array_equal(
            demanded_foliage.uvs[:prefix], baseline_foliage.uvs[:prefix]
        )
        # Peak and partial blooms keep the same mask, coverage, fruit and connected units.
        for season in (1.0, 0.5):
            metrics = _seasonal_metrics(parts, height, radius, season)
            assert metrics["area"] == base_metrics[season]["area"]
            assert metrics["coverage"] == base_metrics[season]["coverage"]
            assert metrics["components"] == base_metrics[season]["components"]
            np.testing.assert_allclose(metrics["colour"], base_metrics[season]["colour"], atol=1e-12)
            assert metrics["flower_units"] == base_metrics[season]["flower_units"]
            assert metrics["fruit_units"] == base_metrics[season]["fruit_units"]


@pytest.mark.parametrize("sprite", CROP_CANOPIES, ids=lambda s: f"{s.group}/{s.name}")
def test_every_canopy_baseline_crop_survives_high_demand(sprite: SpriteRef) -> None:
    height, radius = 420.0, 180.0
    base = forge_plant(sprite, height, radius, seed=7, lod=LOD0, cache=None)
    demand = forge_plant(
        sprite, height, radius, seed=7, lod=LOD0, cache=None,
        detail_demand=DetailDemand(extra_leaf_units=1_000_000),
    )
    base_accents = {p.name: p.mesh for p in base if p.name in SEASONAL_PARTS}
    demand_accents = {p.name: p.mesh for p in demand if p.name in SEASONAL_PARTS}
    assert set(base_accents) == set(demand_accents)
    for name, mesh in base_accents.items():
        other = demand_accents[name]
        assert other.triangle_count == mesh.triangle_count
        np.testing.assert_array_equal(other.positions, mesh.positions)
        np.testing.assert_array_equal(other.uvs, mesh.uvs)
        np.testing.assert_array_equal(other.indices, mesh.indices)
    _assert_whole_phase_triangles(demand)
    assert sum(p.mesh.triangle_count for p in demand) <= triangle_budget_for_lod(LOD0)


@pytest.mark.parametrize("height,radius,lod,wood_ceiling,min_flowers,fruit_units", [
    (550.0, 260.0, LOD0, 6858, 993, 16),
    (420.0, 180.0, LOD1, 1666, 194, 8),
    (529.0, 195.0, LOD1, 1358, 233, 8),
    (300.0, 150.0, LOD0, 6222, 993, 16),
])
def test_apple_crop_wood_ceiling_keeps_attainable_blossom_cover(
        height: float, radius: float, lod: int, wood_ceiling: int,
        min_flowers: int, fruit_units: int) -> None:
    """#1233-1237: the broad apple scaffold grows optional descendants only inside the
    allocation-derived wood ceiling, keeping the protected blossom cloud and fruit at
    every measured size and seed (the review's 550x260 L0, 420x180 L1, 529x195 L1 and
    the smaller 300x150 L0)."""
    sprite = SpriteRef("species", "apple_tree")
    traits = traits_for(sprite)
    assert traits.flower is not None
    for seed in (7, 303, 1024):
        diag = diagnose_forge_plant(sprite, height, radius, seed=seed, lod=lod)
        emitted = diag.emitted_by_part()
        assert emitted["wood"] <= wood_ceiling, (
            height, radius, lod, seed, emitted["wood"],
        )
        assert emitted["wood"] == diag.allocation.wood
        flowers = sum(e.units for e in diag.allocation.accents if e.kind == "crown_flowers")
        fruits = sum(e.units for e in diag.allocation.accents if e.kind == "fruit")
        assert flowers >= min_flowers, (height, radius, lod, seed, flowers)
        assert fruits == fruit_units, (height, radius, lod, seed, fruits)
        assert emitted["flowers"] == flowers * flower_triangles(traits.flower, lod)
        assert diag.planned_by_part() == emitted
        assert sum(emitted.values()) <= triangle_budget_for_lod(lod)


def test_lod2_far_cue_and_the_64_vs_16_reserve_are_kept_under_demand() -> None:
    cherry = SpriteRef("species", "cherry_tree")
    base = forge_plant(cherry, 420.0, 180.0, seed=7, lod=LOD2, cache=None)
    asked = forge_plant(
        cherry, 420.0, 180.0, seed=7, lod=LOD2, cache=None,
        detail_demand=DetailDemand(extra_leaf_units=1_000_000),
    )
    assert has_far_crop(traits_for(cherry))
    assert tree_leaf_reserve(traits_for(cherry), LOD2) == 64
    base_far = {p.name: p.mesh for p in base if p.name in (FLOWER_PART, FRUIT_PART)}
    asked_far = {p.name: p.mesh for p in asked if p.name in (FLOWER_PART, FRUIT_PART)}
    assert set(base_far) == set(asked_far) == {FLOWER_PART, FRUIT_PART}
    for name, mesh in base_far.items():
        other = asked_far[name]
        assert other.triangle_count == mesh.triangle_count
        np.testing.assert_array_equal(other.positions, mesh.positions)
        np.testing.assert_array_equal(other.colors, mesh.colors)
        np.testing.assert_array_equal(other.uvs, mesh.uvs)
    assert sum(p.mesh.triangle_count for p in asked) <= triangle_budget_for_lod(LOD2)

    birch = SpriteRef("species", "birch")
    assert not has_far_crop(traits_for(birch))
    assert tree_leaf_reserve(traits_for(birch), LOD2) == 16
    birch_parts = forge_plant(birch, 420.0, 180.0, seed=7, lod=LOD2, cache=None)
    wood = _mesh(birch_parts, PART_WOOD)
    assert wood is not None
    alloc = plan_forge_allocation(
        traits_for(birch), 420.0, 180.0, lod=LOD2,
        wood_triangles=wood.triangle_count, wood_vertices=wood.vertex_count,
        detail_demand=DetailDemand(extra_leaf_units=1_000_000),
    )
    assert alloc.reserved_triangles == 16
    assert not any(e.kind.startswith("far_") for e in alloc.accents)
    assert alloc.total_planned_triangles + alloc.discretionary_triangles == triangle_budget_for_lod(LOD2)


# ── full canopy sweep ─────────────────────────────────────────────────────────

SWEEP_CASES: tuple[tuple[SpriteRef, float, float, str], ...] = tuple(
    (sprite, 420.0, 180.0, "") for sprite in CANOPIES
) + (
    (SpriteRef("species", "willow"), 700.0, 320.0, ""),
    (SpriteRef("species", "birch"), 950.0, 260.0, ""),
    (SpriteRef("species", "japanese_maple"), 240.0, 150.0, ""),
    (SpriteRef("species", "oak"), 600.0, 250.0, LEAN),
    (SpriteRef("species", "oak"), 600.0, 250.0, FORK),
)


@pytest.mark.parametrize(
    ("sprite", "height", "radius", "recipe"),
    SWEEP_CASES,
    ids=lambda value: value.name if isinstance(value, SpriteRef) else str(value),
)
def test_canopy_sweep_holds_every_budget_and_whole_unit(
    sprite: SpriteRef, height: float, radius: float, recipe: str,
) -> None:
    for lod in (LOD0, LOD1, LOD2):
        budget = triangle_budget_for_lod(lod)
        for seed in (7, 303, 1024):
            for demand in (DetailDemand(), DetailDemand(extra_leaf_units=1_000_000)):
                parts = forge_plant(
                    sprite, height, radius, seed=seed, lod=lod, cache=None,
                    traits_override_json=recipe, detail_demand=demand,
                )
                total = sum(p.mesh.triangle_count for p in parts)
                assert total <= budget, (sprite, lod, seed, total)
                _assert_whole_phase_triangles(parts)
                wood = _mesh(parts, PART_WOOD)
                foliage = _mesh(parts, PART_FOLIAGE)
                assert wood is not None and foliage is not None
                overridden = traits_with_override_json(traits_for(sprite), recipe)
                alloc = plan_forge_allocation(
                    overridden, height, radius, lod=lod,
                    wood_triangles=wood.triangle_count, wood_vertices=wood.vertex_count,
                    detail_demand=demand,
                )
                assert alloc.budget == budget
                assert alloc.total_planned_triangles <= budget
                assert alloc.total_planned_triangles + alloc.discretionary_triangles <= budget
                assert alloc.discretionary_triangles >= 0
                assert alloc.leaf_count >= 0 and alloc.leaf_area >= 0.0
                assert alloc.structural_sprays >= 0 and alloc.reserved_triangles >= 0
                assert alloc.estimated_vertex_bytes >= 0
                for entry in alloc.accents:
                    assert entry.units >= 0 and entry.triangles >= 0
                    assert entry.vertices >= 0
                assert foliage.triangle_count == alloc.leaf_triangles
                planned_by_part: dict[str, int] = {}
                if alloc.wood:
                    planned_by_part["wood"] = alloc.wood
                if alloc.leaf_triangles:
                    planned_by_part["foliage"] = alloc.leaf_triangles
                for entry in alloc.accents:
                    if entry.triangles:
                        planned_by_part[entry.family] = (
                            planned_by_part.get(entry.family, 0) + entry.triangles
                        )
                emitted_by_part = {p.name: p.mesh.triangle_count for p in parts}
                assert emitted_by_part == planned_by_part


# ── whole-unit boundaries and one triangle under the next unit ───────────────

@pytest.mark.parametrize(("sprite", "height", "radius", "family", "kind"), [
    (SpriteRef("species", "apple_tree"), 420.0, 180.0, FRUIT_PART, "fruit"),
    (SpriteRef("species", "bean"), 60.0, 30.0, FRUIT_PART, "pods"),
    (SpriteRef("species", "cilantro"), 50.0, 25.0, FLOWER_PART, "umbels"),
    (SpriteRef("species", "lilac"), 243.0, 88.2, FLOWER_PART, "clusters"),
    (SpriteRef("species", "lavender"), 60.0, 35.0, FLOWER_PART, "puffs"),
    (SpriteRef("species", "beet"), 35.0, 15.0, "tubers", "tubers"),
])
def test_one_triangle_under_the_next_complete_unit_never_emits_a_partial_unit(
    sprite: SpriteRef, height: float, radius: float, family: str, kind: str,
) -> None:
    traits = traits_for(sprite)
    full = plan_accent_family(
        traits, height, radius, lod=LOD0, family=family,
        max_tris=triangle_budget_for_lod(LOD0), plant_tris=None,
    )
    entry = next(e for e in full if e.kind == kind)
    unit = entry.unit_triangles
    assert unit > 0 and entry.support_triangles == 0
    if entry.requested_units >= 4:
        keep = 3
        budget = (keep + 1) * unit - 1
    elif entry.requested_units >= 2:
        keep = 1
        budget = 2 * unit - 1
    else:
        keep = 0
        budget = unit - 1
    entries = plan_accent_family(
        traits, height, radius, lod=LOD0, family=family,
        max_tris=budget, plant_tris=None,
    )
    planned = next(e for e in entries if e.kind == kind)
    assert planned.units == keep
    assert planned.triangles == keep * unit
    assert planned.triangles <= budget
    assert all(e.triangles >= 0 and e.units >= 0 for e in entries)
    geo = build_accents(
        traits, height, radius, seed=11, lod=LOD0, family=family,
        max_tris=budget, planned=entries,
    )
    assert geo.triangle_count == keep * unit
    if keep > 0:
        phases = geo.uv[:, 1][geo.tri]
        assert np.all(phases == phases[:, :1])
        if kind != "tubers":
            assert len(np.unique(geo.uv[:, 1])) == keep


def test_crown_flower_budget_stops_on_complete_units() -> None:
    sprite = SpriteRef("species", "cherry_tree")
    traits = traits_for(sprite)
    height, radius = 550.0, 260.0
    forged = forge_plant(sprite, height, radius, seed=303, lod=LOD0, cache=None)
    wood = _mesh(forged, PART_WOOD)
    foliage = _mesh(forged, PART_FOLIAGE)
    assert wood is not None and foliage is not None
    baseline_entries = plan_accent_family(
        traits, height, radius, lod=LOD0, family=FLOWER_PART,
        max_tris=13694, plant_tris=wood.triangle_count + foliage.triangle_count,
    )
    crown = next(e for e in baseline_entries if e.kind == "crown_flowers")
    flower = traits.flower
    assert flower is not None
    on_wood, twigs, shell_share, _share = crown_flower_twig_shares(
        traits, flower, LOD0, wood_present=True, anchors_present=True,
    )
    total = crown.units
    full_cost = (
        total * flower_triangles(flower, LOD0)
        + crown_flower_tied_count(total, LOD0, on_wood=on_wood, twigs=twigs,
                                   shell_share=shell_share) * 6
    )
    entries = plan_accent_family(
        traits, height, radius, lod=LOD0, family=FLOWER_PART,
        max_tris=full_cost - 1, plant_tris=wood.triangle_count + foliage.triangle_count,
    )
    planned = next(e for e in entries if e.kind == "crown_flowers")
    assert planned.units < total
    assert planned.triangles <= full_cost - 1
    tied = crown_flower_tied_count(
        planned.units, LOD0, on_wood=on_wood, twigs=twigs, shell_share=shell_share,
    )
    assert planned.triangles == planned.units * flower_triangles(flower, LOD0) + tied * 6
    geo = build_accents(
        traits, height, radius, seed=303, lod=LOD0, family=FLOWER_PART,
        anchor_points=foliage.positions, wood=(wood.positions, wood.indices),
        max_tris=full_cost - 1, planned=entries,
    )
    assert geo.triangle_count == planned.triangles
    phases = geo.uv[:, 1][geo.tri]
    assert np.all(phases == phases[:, :1])


def test_whole_units_preserve_crop_order_for_multiple_accent_families() -> None:
    traits = traits_for(SpriteRef("species", "pepper"))
    entries = plan_accent_family(
        traits, 80.0, 40.0, lod=LOD0, family=FRUIT_PART,
        max_tris=triangle_budget_for_lod(LOD0), plant_tris=None,
    )
    kinds = [entry.kind for entry in entries]
    assert kinds == ["fruit", "fruit2"]
    assert [entry.units for entry in entries] == [entry.requested_units for entry in entries]
    # One fruit's cost under the first kind drops only the tail unit of that kind and
    # keeps the existing crop order (fruit before fruit2).
    unit = entries[0].unit_triangles
    capped = plan_accent_family(
        traits, 80.0, 40.0, lod=LOD0, family=FRUIT_PART,
        max_tris=unit * 3 - 1, plant_tris=None,
    )
    assert [entry.kind for entry in capped] == kinds
    assert capped[0].units == 2
    assert capped[1].units == 0
    assert sum(entry.triangles for entry in capped) == unit * 2


# ── immutable allocation, template independence, diagnostics, caching ────────

def test_reference_crown_is_independent_of_a_heavier_leaf_template() -> None:
    cherry = traits_for(SpriteRef("species", "cherry_tree"))
    base = plan_forge_allocation(
        cherry, 550.0, 260.0, lod=LOD0, wood_triangles=3640, wood_vertices=2296,
    )
    detailed = plan_forge_allocation(
        cherry, 550.0, 260.0, lod=LOD0, wood_triangles=3640, wood_vertices=2296,
        detail_demand=DetailDemand(leaf_triangles=4, leaf_fallback_triangles=2),
    )
    assert REFERENCE_LEAF_TRIANGLES == 2
    assert detailed.reference_leaf_count == base.reference_leaf_count == 3593
    assert detailed.reference_leaf_triangles == base.reference_leaf_triangles == 7186
    # The current emitter only draws the reference template; a planner-only template
    # cost is refused at the forge boundary rather than silently under-emitting.
    with pytest.raises(ValueError, match="leaf emitter"):
        forge_plant(
            SpriteRef("species", "cherry_tree"), 550.0, 260.0, seed=303, lod=LOD0,
            cache=None, detail_demand=DetailDemand(leaf_triangles=4, leaf_fallback_triangles=2),
        )
    # The default LOD0 recipe uses the area-preserving trade: 449 folded ovate organs
    # plus 1,797 filler diamonds emit the same 7,186 reference triangles and crown area.
    assert base.leaf_count == base.baseline_leaf_count == 2246
    assert base.detailed_leaf_count == 449
    assert base.leaf_triangles == 7186
    assert base.leaf_profile == "ovate"
    assert base.reference_leaf_length_cm > tree_base_leaf_length(cherry, 550.0, LOD0)
    # An explicit changed-template demand keeps the original #1232 planner arithmetic.
    assert detailed.leaf_count == detailed.reference_leaf_count == 3593
    assert detailed.detailed_leaf_count == 35          # 70 spare / 2 extra triangles
    assert detailed.leaf_triangles == 7186 + 35 * 2
    assert detailed.total_planned_triangles == 25000
    assert detailed.discretionary_triangles == 0
    # One triangle short of the next detailed upgrade: cheaper complete leaves remain,
    # the upgrade is skipped whole, and one triangle stays discretionary.
    odd = plan_forge_allocation(
        cherry, 550.0, 260.0, lod=LOD0, wood_triangles=3640, wood_vertices=2296,
        detail_demand=DetailDemand(
            leaf_triangles=4, leaf_fallback_triangles=2,
            structural_spray_units=1, structural_spray_triangles=1,
        ),
    )
    assert odd.reference_leaf_count == 3593
    assert odd.structural_sprays == 1
    assert odd.detailed_leaf_count == 34
    assert odd.leaf_triangles == 7186 + 34 * 2
    assert odd.discretionary_triangles == 1
    assert odd.total_planned_triangles + odd.discretionary_triangles == 25000
    # With only one spare triangle no extra complete leaf can fit: skip the upgrade.
    skipped = plan_forge_allocation(
        cherry, 550.0, 260.0, lod=LOD0, wood_triangles=3640, wood_vertices=2296,
        detail_demand=DetailDemand(
            extra_leaf_units=10, leaf_triangles=4, leaf_fallback_triangles=2,
            structural_spray_units=1, structural_spray_triangles=1,
        ),
    )
    assert skipped.leaf_count == skipped.reference_leaf_count
    assert skipped.discretionary_triangles == 1


def test_extra_leaf_units_use_detailed_or_fallback_whole_units() -> None:
    from open_garden_planner.core.plant_forge.foliage import (
        REFERENCE_LEAF_TRIANGLES,
        leaf_template_cost,
    )

    oak = traits_for(SpriteRef("species", "oak"))
    parts = forge_plant(SpriteRef("species", "oak"), 420.0, 180.0, seed=7, lod=LOD0, cache=None)
    wood = _mesh(parts, PART_WOOD)
    assert wood is not None
    base = plan_forge_allocation(
        oak, 420.0, 180.0, lod=LOD0,
        wood_triangles=wood.triangle_count, wood_vertices=wood.vertex_count,
    )
    # The default painter now spends most spare on the recipe's lobed outline; add
    # that back to recover the pre-detail spare capacity for the planner-only 4/2
    # template arithmetic below (#1232 / #1236).
    recipe_tris, _ = leaf_template_cost(base.leaf_profile)
    spare = (
        base.discretionary_triangles
        + base.detailed_leaf_count * (recipe_tris - REFERENCE_LEAF_TRIANGLES)
    )
    ref_count = base.reference_leaf_count
    remaining_after_upgrade = spare - ref_count * 2
    assert remaining_after_upgrade > 20 and ref_count > 0
    # Fewer than the max complete coarse units: every requested extra leaf gets the
    # detailed 4-triangle template while it fits.
    few = plan_forge_allocation(
        oak, 420.0, 180.0, lod=LOD0,
        wood_triangles=wood.triangle_count, wood_vertices=wood.vertex_count,
        detail_demand=DetailDemand(
            extra_leaf_units=5, leaf_triangles=4, leaf_fallback_triangles=2,
        ),
    )
    assert few.leaf_count == ref_count + 5
    assert few.detailed_leaf_count == ref_count + 5
    assert few.leaf_triangles == base.reference_leaf_triangles + ref_count * 2 + 5 * 4
    # A request one extra coarse unit past the detailed budget falls back to cheaper
    # complete leaves; there is never a partial leaf triangle.
    max_coarse = remaining_after_upgrade // 2
    fallback = plan_forge_allocation(
        oak, 420.0, 180.0, lod=LOD0,
        wood_triangles=wood.triangle_count, wood_vertices=wood.vertex_count,
        detail_demand=DetailDemand(
            extra_leaf_units=max_coarse, leaf_triangles=4, leaf_fallback_triangles=2,
        ),
    )
    assert fallback.leaf_count == ref_count + max_coarse
    assert fallback.detailed_leaf_count == ref_count
    assert fallback.leaf_triangles == (
        base.reference_leaf_triangles + ref_count * 2 + max_coarse * 2
    )
    assert fallback.total_planned_triangles + fallback.discretionary_triangles == 25000


def test_structural_sprays_are_complete_units_from_spare_only() -> None:
    cherry = traits_for(SpriteRef("species", "cherry_tree"))
    alloc = plan_forge_allocation(
        cherry, 550.0, 260.0, lod=LOD0, wood_triangles=3640, wood_vertices=2296,
        detail_demand=DetailDemand(
            structural_spray_units=3, structural_spray_triangles=23,
        ),
    )
    assert alloc.structural_spray_units == 3
    assert alloc.structural_sprays == 69
    assert alloc.discretionary_triangles == 1
    assert alloc.total_planned_triangles + alloc.discretionary_triangles == 25000
    one_short = plan_forge_allocation(
        cherry, 550.0, 260.0, lod=LOD0, wood_triangles=3640, wood_vertices=2296,
        detail_demand=DetailDemand(
            structural_spray_units=2, structural_spray_triangles=69,
        ),
    )
    assert one_short.structural_spray_units == 1
    assert one_short.structural_sprays == 69
    assert one_short.discretionary_triangles == 1


def test_diagnostics_expose_planned_and_emitted_counts_without_cache_mutation() -> None:
    sprite = SpriteRef("species", "cherry_tree")
    cache = ForgeCache(max_entries=8)
    cached_base = forge_plant(sprite, 550.0, 260.0, seed=303, lod=LOD0, cache=cache)
    assert len(cache) == 1
    default_cache_len = len(DEFAULT_FORGE_CACHE)
    base = forge_plant(sprite, 550.0, 260.0, seed=303, lod=LOD0, cache=None)

    diag = diagnose_forge_plant(sprite, 550.0, 260.0, seed=303, lod=LOD0)
    assert diag.planned_by_part() == diag.emitted_by_part() == {
        p.name: p.mesh.triangle_count for p in base
    }
    assert diag.emitted_leaves == diag.allocation.leaf_count == 2246
    assert diag.allocation.detailed_leaf_count == 449
    assert diag.allocation.summary_units() == (("fruit", 20), ("crown_flowers", 1048))
    assert len(cache) == 1
    assert len(DEFAULT_FORGE_CACHE) == default_cache_len
    with pytest.raises(FrozenInstanceError):
        diag.allocation.wood = 1
    with pytest.raises(FrozenInstanceError):
        diag.allocation.accents[0].units = 1

    demand = DetailDemand(extra_leaf_units=1_000_000)
    diag_demand = diagnose_forge_plant(
        sprite, 550.0, 260.0, seed=303, lod=LOD0, detail_demand=demand,
    )
    assert diag_demand.planned_by_part() == diag_demand.emitted_by_part()
    assert diag_demand.emitted_leaves == diag_demand.allocation.leaf_count
    assert diag_demand.allocation.leaf_count > diag_demand.allocation.baseline_leaf_count
    assert diag_demand.allocation.summary_units() == diag.allocation.summary_units()
    assert len(cache) == 1
    assert len(DEFAULT_FORGE_CACHE) == default_cache_len

    # The demand's cache key is distinct from the baseline entry and keeps it untouched.
    demand_cached = forge_plant(sprite, 550.0, 260.0, seed=303, lod=LOD0, cache=cache,
                                detail_demand=demand)
    assert len(cache) == 2
    again = forge_plant(sprite, 550.0, 260.0, seed=303, lod=LOD0, cache=cache)
    assert [p.name for p in again] == [p.name for p in cached_base]
    for before, after in zip(cached_base, again, strict=True):
        assert before.mesh.triangle_count == after.mesh.triangle_count
        np.testing.assert_array_equal(before.mesh.positions, after.mesh.positions)
    assert sum(p.mesh.triangle_count for p in demand_cached) > sum(
        p.mesh.triangle_count for p in cached_base
    )


@pytest.mark.parametrize("species,height,radius", [
    ("lavender", 60.0, 35.0), ("tulip", 50.0, 20.0), ("tomato", 120.0, 60.0),
])
def test_diagnostics_emitted_leaves_follow_actual_non_canopy_geometry(
        species: str, height: float, radius: float) -> None:
    """#1236: non-canopy archetypes keep four-vertex leaves, so emitted leaves come
    from the actual foliage vertex buffer, not the canopy planner formula."""
    sprite = SpriteRef("species", species)
    diag = diagnose_forge_plant(sprite, height, radius, seed=11, lod=LOD0)
    parts = forge_plant(sprite, height, radius, seed=11, lod=LOD0, cache=None)
    foliage = _mesh(parts, PART_FOLIAGE)
    assert foliage is not None
    actual = foliage.vertex_count // LEAF_VERTICES
    assert actual > 0
    assert diag.emitted_leaves == actual
    assert diag.emitted_by_part() == {p.name: p.mesh.triangle_count for p in parts}
    # The canopy planner formula would have reported thousands for these small plants.
    assert diag.allocation.leaf_count != actual


def test_diagnostics_count_actual_mixed_template_and_override_organs() -> None:
    """#1236: canopy diagnostics count emitted template organs, including the
    area-preserving trade and an ovate override with extra demand."""
    sprite = SpriteRef("species", "cherry_tree")
    diag = diagnose_forge_plant(sprite, 550.0, 260.0, seed=303, lod=LOD0)
    assert diag.emitted_leaves == diag.allocation.leaf_count == 2246
    assert diag.emitted_leaves < diag.allocation.reference_leaf_count
    assert diag.allocation.detailed_leaf_count == 449

    override = override_signature(validate_traits3d_override({"leaf": {"shape": "ovate"}}))
    extra = DetailDemand(extra_leaf_units=10)
    diag_override = diagnose_forge_plant(
        sprite, 550.0, 260.0, seed=303, lod=LOD0,
        traits_override_json=override, detail_demand=extra,
    )
    assert diag_override.emitted_leaves == diag_override.allocation.leaf_count
    assert diag_override.emitted_leaves > diag_override.allocation.baseline_leaf_count
    assert diag_override.planned_by_part() == diag_override.emitted_by_part()


def test_planner_is_pure_and_forge_plans_once(monkeypatch: pytest.MonkeyPatch) -> None:
    from open_garden_planner.core.plant_forge import trees as trees_module

    sprite = SpriteRef("species", "cherry_tree")
    calls = {"plan": 0, "skeleton": 0, "leaves": 0}
    original_plan = trees_module.plan_forge_allocation

    def plan_spy(*args: Any, **kwargs: Any) -> ForgeAllocation:
        calls["plan"] += 1
        return original_plan(*args, **kwargs)

    original_skeleton = trees_module.grow_skeleton

    def skeleton_spy(*args: Any, **kwargs: Any) -> Any:
        calls["skeleton"] += 1
        return original_skeleton(*args, **kwargs)

    original_leaves = trees_module.batched_leaves

    def leaves_spy(*args: Any, **kwargs: Any) -> Any:
        calls["leaves"] += 1
        return original_leaves(*args, **kwargs)

    monkeypatch.setattr(trees_module, "plan_forge_allocation", plan_spy)
    monkeypatch.setattr(trees_module, "grow_skeleton", skeleton_spy)
    monkeypatch.setattr(trees_module, "batched_leaves", leaves_spy)
    forge_plant(
        sprite, 550.0, 260.0, seed=303, lod=LOD0, cache=None,
        detail_demand=DetailDemand(extra_leaf_units=2021),
    )
    assert calls == {"plan": 1, "skeleton": 1, "leaves": 2}

    def no_random(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("planner must not draw random numbers")

    monkeypatch.setattr(np.random, "default_rng", no_random)
    alloc = plan_forge_allocation(
        traits_for(sprite), 550.0, 260.0, lod=LOD0,
        wood_triangles=3640, wood_vertices=2296,
        detail_demand=DetailDemand(extra_leaf_units=10),
    )
    assert alloc.total_planned_triangles <= alloc.budget


def test_include_accents_false_keeps_the_structural_cache_convention() -> None:
    sprite = SpriteRef("species", "cherry_tree")
    cache = ForgeCache(max_entries=8)
    full = forge_plant(sprite, 550.0, 260.0, seed=303, lod=LOD0, cache=cache)
    structural = forge_plant(
        sprite, 550.0, 260.0, seed=303, lod=LOD0, cache=cache, include_accents=False,
    )
    assert len(cache) == 2
    assert not ({p.name for p in structural} & SEASONAL_PARTS)
    assert {p.name for p in full} & SEASONAL_PARTS
    for name in (PART_WOOD, PART_FOLIAGE):
        a = _mesh(full, name)
        b = _mesh(structural, name)
        assert a is not None and b is not None
        np.testing.assert_array_equal(a.positions, b.positions)
        np.testing.assert_array_equal(a.normals, b.normals)
        np.testing.assert_array_equal(a.colors, b.colors)
        np.testing.assert_array_equal(a.uvs, b.uvs)
        np.testing.assert_array_equal(a.indices, b.indices)

    demand = DetailDemand(extra_leaf_units=1_000_000)
    full_d = forge_plant(sprite, 550.0, 260.0, seed=303, lod=LOD0, cache=None,
                         detail_demand=demand)
    structural_d = forge_plant(
        sprite, 550.0, 260.0, seed=303, lod=LOD0, cache=None,
        include_accents=False, detail_demand=demand,
    )
    assert not ({p.name for p in structural_d} & SEASONAL_PARTS)
    for name in (PART_WOOD, PART_FOLIAGE):
        a = _mesh(full_d, name)
        b = _mesh(structural_d, name)
        assert a is not None and b is not None
        np.testing.assert_array_equal(a.positions, b.positions)
        np.testing.assert_array_equal(a.indices, b.indices)
    assert _mesh(structural_d, PART_FOLIAGE).triangle_count > _mesh(
        structural, PART_FOLIAGE
    ).triangle_count


def test_detail_demand_values_must_be_non_negative_and_complete() -> None:
    with pytest.raises(ValueError):
        DetailDemand(extra_leaf_units=-1)
    with pytest.raises(ValueError):
        DetailDemand(leaf_triangles=1)
    with pytest.raises(ValueError):
        DetailDemand(leaf_triangles=2, leaf_fallback_triangles=4)
    with pytest.raises(ValueError):
        DetailDemand(structural_spray_units=-1, structural_spray_triangles=1)
    with pytest.raises(TypeError):
        bad: Any = "lots"
        plan_forge_allocation(
            traits_for(SpriteRef("species", "cherry_tree")), 550.0, 260.0,
            lod=LOD0, wood_triangles=3640, detail_demand=bad,
        )
