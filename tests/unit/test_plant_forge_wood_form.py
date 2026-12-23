"""Wood-form regression contracts for #1234: flare, fork collars, bark and fit normals."""

from __future__ import annotations

from functools import cache

import numpy as np
import pytest

from open_garden_planner.core.plant_art import SpriteRef, traits_for
from open_garden_planner.core.plant_art.traits3d import (
    override_signature,
    validate_traits3d_override,
)
from open_garden_planner.core.plant_forge import LOD0, LOD1, LOD2, forge_plant
from open_garden_planner.core.plant_forge.lod import lod_skeleton_budget
from open_garden_planner.core.plant_forge.skeleton import (
    Skeleton,
    grow_skeleton,
    tree_habit_for,
)
from open_garden_planner.core.plant_forge.trees import bark_linear_rgba, bark_style_for
from open_garden_planner.core.plant_forge.tube import _legacy_macro_tubes, limb_tubes

pytestmark = pytest.mark.usefixtures("qtbot")


def _luma(rgba: np.ndarray) -> np.ndarray:
    return rgba[..., 0] * 0.2126 + rgba[..., 1] * 0.7152 + rgba[..., 2] * 0.0722


def _straight_trunk(length_cm: float = 420.0, spacing_cm: float = 10.0) -> Skeleton:
    n = int(round(length_cm / spacing_cm)) + 1
    z = np.linspace(0.0, length_cm, n)
    pos = np.column_stack([np.zeros(n), np.zeros(n), z])
    radii = np.linspace(22.0, 4.0, n)
    cont = np.arange(1, n + 1, dtype=np.int32)
    cont[-1] = -1
    return Skeleton(
        positions=pos, parents=np.r_[-1, np.arange(0, n - 1)].astype(np.int32),
        radii=radii, order=np.zeros(n, np.int32),
        tip_indices=np.array([n - 1], np.int32), continuation=cont,
    )


def _fork_skeleton(scale_radii: float = 1.0) -> Skeleton:
    pos = np.array([
        [0, 0, 0], [0, 0, 60], [0, 0, 120], [0, 0, 180],
        [35, 0, 120], [55, 10, 155], [60, 15, 190],
    ], dtype=np.float64)
    parents = np.array([-1, 0, 1, 2, 2, 4, 5], np.int32)
    radii = np.array([28, 21, 16, 12, 10, 7, 4], dtype=np.float64) * scale_radii
    order = np.array([0, 0, 0, 0, 1, 1, 1], np.int32)
    cont = np.array([1, 2, 3, -1, 5, 6, -1], np.int32)
    return Skeleton(
        positions=pos, parents=parents, radii=radii, order=order,
        tip_indices=np.array([3, 6], np.int32), continuation=cont,
    )


def _ring_radii(pos: np.ndarray, ring: int, sides: int) -> np.ndarray:
    pts = pos[ring * sides:(ring + 1) * sides].astype(np.float64)
    centre = pts.mean(axis=0)
    return np.hypot(pts[:, 0] - centre[0], pts[:, 1] - centre[1])


@cache
def _real_species_parts(species: str, height: float, radius: float, lod: int = LOD0):
    return forge_plant(
        SpriteRef("species", species), height, radius, seed=303, lod=lod, cache=None,
    )


@cache
def _real_species_wood_compare(species: str, height: float, radius: float, seed: int = 303):
    traits = traits_for(SpriteRef("species", species))
    habit = tree_habit_for(traits.sprite)
    nodes, attractors, sides = lod_skeleton_budget(LOD0, traits.branching.attractors)
    base_seed = (seed * 2654435761 + 0x9E3779B9) & 0xFFFFFFFFFFFFFFFF
    structure, fine, _leaf = np.random.SeedSequence(base_seed).spawn(3)
    skeleton = grow_skeleton(
        height, radius, traits.crown, traits.branching,
        np.random.default_rng(structure), max_nodes=nodes, attractors=attractors,
        habit=habit, fine_rng=np.random.default_rng(fine), lod=LOD0,
    )
    colour = bark_linear_rgba(traits.branching)
    style = bark_style_for(traits.sprite)
    detail = limb_tubes(
        skeleton, sides=sides, color_rgba=colour, fine_sides=3, lod=LOD0,
        bark_style=style, ring_budget_tris=0,
    )
    legacy = _legacy_macro_tubes(skeleton, sides=sides, color_rgba=colour)
    # Length of the trunk's continuation chain (with ring_budget 0 it owns the first
    # len(chain) * sides vertices, one ring per node).
    chain = [0]
    cur = 0
    while int(skeleton.continuation[cur]) >= 0:
        cur = int(skeleton.continuation[cur])
        chain.append(cur)
    return skeleton, detail, legacy, len(chain), sides


@pytest.mark.parametrize("bark_style", ["oak", "birch", "generic"])
def test_synthetic_trunk_flare_profile_bark_variation_and_lod2_bytes(
        bark_style: str) -> None:
    """#1234: root-to-trunk width profile, ring colour variance and slow vertical
    correlation on a controlled trunk; LOD0/LOD1 carry the detail and LOD2 is the
    unmodified legacy sweep, byte for byte."""
    skeleton = _straight_trunk()
    sides = 8
    legacy = _legacy_macro_tubes(skeleton, sides=sides, color_rgba=(0.12, 0.08, 0.05, 1.0))
    detail0 = limb_tubes(
        skeleton, sides=sides, color_rgba=(0.12, 0.08, 0.05, 1.0),
        lod=LOD0, bark_style=bark_style, ring_budget_tris=0,
    )
    detail1 = limb_tubes(
        skeleton, sides=sides, color_rgba=(0.12, 0.08, 0.05, 1.0),
        lod=LOD1, bark_style=bark_style, ring_budget_tris=0,
    )
    lod2 = limb_tubes(
        skeleton, sides=sides, color_rgba=(0.12, 0.08, 0.05, 1.0),
        lod=LOD2, bark_style=bark_style, ring_budget_tris=10_000,
    )
    for field in ("pos", "nrm", "col", "uv", "tri"):
        assert np.array_equal(getattr(lod2, field), getattr(legacy, field)), (bark_style, field)
    assert limb_tubes(
        skeleton, sides=sides, color_rgba=(0.12, 0.08, 0.05, 1.0),
        bark_style=bark_style, ring_budget_tris=10_000,
    ).pos.tobytes() == lod2.pos.tobytes()

    n = len(skeleton.positions)
    root0, root1, root_legacy = (
        _ring_radii(detail0.pos, 0, sides),
        _ring_radii(detail1.pos, 0, sides),
        _ring_radii(legacy.pos, 0, sides),
    )
    assert root0.mean() >= 1.15 * root_legacy.mean()
    assert root1.mean() >= 1.05 * root_legacy.mean()
    assert root0.mean() < 1.35 * root_legacy.mean()  # restrained
    assert root0.mean() > root1.mean() > root_legacy.mean()
    # Asymmetric ridges at the root that taper out up the trunk.
    assert root0.max() / max(root0.min(), 1e-9) >= 1.04
    assert root1.max() / max(root1.min(), 1e-9) >= 1.02
    high = _ring_radii(detail0.pos, n - 1, sides)
    assert abs(float(high.mean() / skeleton.radii[-1]) - 1.0) <= 0.02
    # The root's ridges are stronger than the residual bark relief far up the trunk.
    assert root0.max() / max(root0.min(), 1e-9) > high.max() / max(high.min(), 1e-9)
    # Mean radius decays with height: a root flare, not a uniformly fat trunk.
    means = [_ring_radii(detail0.pos, r, sides).mean() for r in (0, 1, 3, 10)]
    assert means[0] > means[1] > means[2] > means[3]

    def colour_stats(geo):
        cols = geo.col.reshape(n, sides, 4).astype(np.float64)
        lum = _luma(cols)
        ring_mean = lum.mean(axis=1)
        cv = float((lum.std(axis=1) / np.maximum(ring_mean, 1e-9)).mean())
        norm = lum / np.maximum(ring_mean[:, None], 1e-9)
        corr = [
            float(np.corrcoef(norm[i], norm[i + 1])[0, 1])
            for i in range(n - 1)
            if np.std(norm[i]) > 1e-9 and np.std(norm[i + 1]) > 1e-9
        ]
        return cols, lum, cv, float(np.nanmean(corr)) if corr else float("nan")

    legacy_cols, legacy_lum, legacy_cv, _ = colour_stats(legacy)
    cols0, lum0, cv0, corr0 = colour_stats(detail0)
    cols1, lum1, cv1, _ = colour_stats(detail1)
    assert legacy_cv == pytest.approx(0.0, abs=1e-9)
    # Species bark variation with an untouched generic control; LOD1 is calmer.
    if bark_style == "oak":
        assert cv0 >= 0.04 and cv1 >= 0.02
    elif bark_style == "birch":
        assert cv0 >= 0.03 and cv1 >= 0.015
    else:
        assert 0.005 <= cv0 <= 0.03
    if bark_style in ("oak", "birch"):
        assert cv0 > cv1 > legacy_cv
    else:
        assert cv0 > cv1 > legacy_cv
    assert corr0 >= 0.5  # slow along the limb, not salt-and-pepper noise
    # Palette mean retained relative to the legacy sweep. Birch's lower order-zero
    # trunk carries a raking-light guard (#1233-1237): a 0.60 multiplier fading
    # linearly to 1.0 between 0.45 H and 0.60 H. That deliberately lowers the mean
    # over a bare all-trunk synthetic skeleton to 0.80 x legacy while every upper
    # trunk ring (>= 0.60 H) is identical to the legacy sweep.
    if bark_style == "birch":
        legacy_rings = legacy_cols[..., :3].mean(axis=(1, 2))
        new_rings = cols0[..., :3].mean(axis=(1, 2))
        ratios = new_rings / legacy_rings
        assert ratios[0] == pytest.approx(0.60, abs=0.02)
        assert ratios[-1] == pytest.approx(1.0, abs=0.02)
        assert np.all(np.diff(ratios[3:-3]) >= -0.02)  # smooth upward fade
        low = skeleton.positions[:, 2] <= 0.45 * skeleton.positions[:, 2].max()
        high = skeleton.positions[:, 2] >= 0.60 * skeleton.positions[:, 2].max()
        np.testing.assert_allclose(
            cols0[low, :, :3].mean(axis=(1, 2)),
            0.60 * legacy_cols[low, :, :3].mean(axis=(1, 2)),
            rtol=0.03,
        )
        np.testing.assert_allclose(
            cols0[high, :, :3].mean(axis=(1, 2)),
            legacy_cols[high, :, :3].mean(axis=(1, 2)),
            rtol=0.02,
        )
        assert np.allclose(
            cols0[..., :3].mean(axis=(0, 1)),
            legacy_cols[..., :3].mean(axis=(0, 1)) * ratios.mean(),
            rtol=0.03,
        )
    else:
        assert np.allclose(cols0[..., :3].mean(axis=(0, 1)),
                           legacy_cols[..., :3].mean(axis=(0, 1)),
                           rtol=0.05)
    # No white clipping at noon (linear gate) and no pitch-black vertices.
    assert float(cols0[..., :3].max()) <= 0.80
    assert float(cols0[..., :3].min()) >= 0.005
    # No rapid zebra bands along a fixed angular column: very few local extrema over 4 m.
    column = lum0[:, 0]
    extrema = sum(
        1 for i in range(1, n - 1)
        if (column[i] - column[i - 1]) * (column[i + 1] - column[i]) < 0.0
        and abs(column[i] - 0.5 * (column[i - 1] + column[i + 1])) > 1e-5
    )
    assert extrema <= 6, (bark_style, extrema)
    # Deterministic and unit-length shading normals.
    again = limb_tubes(
        skeleton, sides=sides, color_rgba=(0.12, 0.08, 0.05, 1.0),
        lod=LOD0, bark_style=bark_style, ring_budget_tris=0,
    )
    for field in ("pos", "nrm", "col", "uv", "tri"):
        assert np.array_equal(getattr(detail0, field), getattr(again, field))
    norm_len = np.linalg.norm(detail0.nrm.astype(np.float64), axis=1)
    assert np.allclose(norm_len, 1.0, atol=1e-4)


@pytest.mark.parametrize("species,height,radius", [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0), ("apple_tree", 420.0, 180.0),
])
def test_three_woody_species_hold_flare_palette_mean_and_slow_bark(
        species: str, height: float, radius: float) -> None:
    """#1234 acceptance at real skeleton dimensions: oak and birch have their bark
    families; apple_tree is the generic-bark control. Each keeps the legacy palette mean
    and shows a clear root flare compared with the legacy sweep on the same skeleton."""
    skeleton, detail, legacy, chain_len, sides = _real_species_wood_compare(
        species, height, radius,
    )
    assert bark_style_for(SpriteRef("species", species)) == (
        "oak" if species == "oak" else "birch" if species == "birch" else "generic"
    )
    root_new = _ring_radii(detail.pos, 0, sides)
    root_old = _ring_radii(legacy.pos, 0, sides)
    assert root_new.mean() / root_old.mean() == pytest.approx(1.22, abs=0.05)
    assert root_new.max() / max(root_new.min(), 1e-9) >= 1.05
    assert root_old.max() / max(root_old.min(), 1e-9) == pytest.approx(1.0, abs=1e-4)
    # The next ring is narrower: a profile, not a uniform thick tube.
    assert _ring_radii(detail.pos, 1, sides).mean() < root_new.mean()

    cols = detail.col[:chain_len * sides].reshape(chain_len, sides, 4).astype(np.float64)
    lum = _luma(cols)
    ring_mean = lum.mean(axis=1)
    cv = float((lum.std(axis=1) / np.maximum(ring_mean, 1e-9)).mean())
    norm = lum / np.maximum(ring_mean[:, None], 1e-9)
    corrs = [
        float(np.corrcoef(norm[i], norm[i + 1])[0, 1])
        for i in range(chain_len - 1)
        if np.std(norm[i]) > 1e-9 and np.std(norm[i + 1]) > 1e-9
    ]
    assert cv >= (0.025 if species == "oak" else 0.020 if species == "birch" else 0.004)
    assert float(np.mean(corrs)) >= 0.35, (species, np.mean(corrs))
    old_mean = legacy.col[..., :3].astype(np.float64).mean(axis=0)
    new_mean = detail.col[..., :3].astype(np.float64).mean(axis=0)
    # Birch's 0.47 linear cap and 0.16 dark-mark bands trade up to ~9.7 % of the
    # red-channel mean (worst 950x400 seed 7: -9.62 %, green -6.42 %, blue -0.75 %;
    # 420x180 seed 303 -8.13 % / -5.09 % / -1.06 %: measured 0.4635/0.4604/0.4247 vs
    # legacy 0.5045/0.4850/0.4293) for keeping every wood vertex below white
    # clipping in noon and 10-degree raking light. A cap bounds the red mean, so the shift
    # is arithmetic, not an accident; oak and the generic control keep the tighter 2 % pin.
    mean_tol = 0.10 if species == "birch" else 0.02
    assert np.allclose(new_mean, old_mean, rtol=mean_tol), (
        species, new_mean, old_mean,
    )
    # Same part structure, material kind and matte bark surface are pinned on the full plant.
    assert float(detail.col[..., :3].max()) < 0.90


@pytest.mark.parametrize("height,radius", [
    (420.0, 180.0), (950.0, 400.0), (300.0, 150.0),
])
def test_birch_cap_fade_and_palette_margin_hold_across_seeds_and_sizes(
        height: float, radius: float) -> None:
    """#1233-1237: the birch lower-trunk raking guard (0.60 eased multiplier through
    0.45 H, fading to 1.0 by 0.60 H), 0.47 cap and 0.16 dark marks keep the
    white-clipping guard while staying inside the documented 10 % real-species
    palette-mean tolerance at three seeds and sizes (worst -9.62 % red / -6.42 %
    green / -1.10 % blue across 950x400, 420x180 and 300x150)."""
    for seed in (7, 303, 1024):
        skeleton, detail, legacy, chain_len, sides = _real_species_wood_compare(
            "birch", height, radius, seed,
        )
        assert chain_len > 8
        new_mean = detail.col[..., :3].astype(np.float64).mean(axis=0)
        old_mean = legacy.col[..., :3].astype(np.float64).mean(axis=0)
        ratio = new_mean / old_mean
        assert np.all(ratio <= 1.0), (seed, ratio)
        assert 0.90 <= float(ratio[0]) <= 0.93, (seed, ratio)
        assert 0.93 <= float(ratio[1]) <= 0.96, (seed, ratio)
        assert 0.98 <= float(ratio[2]) <= 1.00, (seed, ratio)
        assert np.allclose(new_mean, old_mean, rtol=0.10), (seed, new_mean, old_mean)
        # No birch wood vertex reaches the 0.47 linear cap.
        assert float(detail.col[..., :3].max()) <= 0.47 + 1e-6
        # The bottom trunk ring is visibly darkened from the legacy bark colour.
        bottom_new = detail.col[:sides, :3].astype(np.float64).mean()
        bottom_old = legacy.col[:sides, :3].astype(np.float64).mean()
        assert bottom_new <= 0.62 * bottom_old, (seed, bottom_new, bottom_old)


def test_fork_collars_socket_inside_parent_and_extra_rings_are_lod0_only() -> None:
    """#1234: coarse rings socket inside the parent without cracks, the parent bulges
    towards the child, collars blend out, and extra rings obey the ring budget at LOD0
    only."""
    skeleton = _fork_skeleton()
    sides = 8
    colour = (0.2, 0.1, 0.05, 1.0)
    coarse0 = limb_tubes(skeleton, sides=sides, color_rgba=colour, lod=LOD0,
                         bark_style="oak", ring_budget_tris=0)
    coarse1 = limb_tubes(skeleton, sides=sides, color_rgba=colour, lod=LOD1,
                         bark_style="oak", ring_budget_tris=0)
    legacy = _legacy_macro_tubes(skeleton, sides=sides, color_rgba=colour)

    for geo, bulge_floor in ((coarse0, 1.08), (coarse1, 1.03)):
        # Chain 0 (nodes 0,1,2,3) owns rings 0..3; chain 1's ring 0 sockets at node 2.
        child = geo.pos[4 * sides:5 * sides].astype(np.float64)
        child_centre = child.mean(axis=0)
        np.testing.assert_allclose(child_centre, skeleton.positions[2], atol=1e-4)
        parent = geo.pos[2 * sides:3 * sides].astype(np.float64)
        parent_centre = parent.mean(axis=0)
        np.testing.assert_allclose(parent_centre, skeleton.positions[2], atol=1e-4)
        parent_r = np.hypot(parent[:, 0] - parent_centre[0], parent[:, 1] - parent_centre[1])
        child_r = np.hypot(child[:, 0] - parent_centre[0], child[:, 1] - parent_centre[1])
        # Whole socket ring stays inside the parent cross-section (no daylight crack).
        assert float(child_r.max()) < float(parent_r.min())
        assert float(parent_r.max()) >= bulge_floor * skeleton.radii[2]
        # Localised to the child side: opposite rim stays near the raw radius.
        assert float(parent_r.min()) <= 1.04 * skeleton.radii[2]
        # Uninvolved neighbouring rings stay round (no bulge on every ring).
        above = _ring_radii(geo.pos, 3, sides)
        assert float(above.max() / above.min()) <= 1.05
        unit = geo.nrm.astype(np.float64)
        assert np.allclose(np.linalg.norm(unit, axis=1), 1.0, atol=1e-4)
        t = geo.tri.reshape(-1, 3).astype(np.int64)
        p = geo.pos.astype(np.float64)
        face = np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])
        mean_n = unit[t].mean(axis=1)
        dots = (face * mean_n).sum(axis=1)
        assert float(dots.min()) > 0.0
    # The legacy coarse path has a perfectly circular fork ring and no collar boost.
    leg_parent = legacy.pos[2 * sides:3 * sides].astype(np.float64)
    leg_centre = leg_parent.mean(axis=0)
    leg_r = np.hypot(leg_parent[:, 0] - leg_centre[0], leg_parent[:, 1] - leg_centre[1])
    assert float(leg_r.max() / leg_r.min()) == pytest.approx(1.0, abs=1e-4)

    # Budgeted extra rings: at LOD0 only, root and the substantial fork receive rings.
    budgeted = limb_tubes(skeleton, sides=sides, color_rgba=colour, lod=LOD0,
                          bark_style="oak", ring_budget_tris=400)
    assert budgeted.vertex_count > coarse0.vertex_count
    added_rings = (budgeted.vertex_count - coarse0.vertex_count) // sides
    assert added_rings >= 3
    assert budgeted.triangle_count - coarse0.triangle_count == added_rings * 2 * sides
    assert budgeted.triangle_count - coarse0.triangle_count <= 400
    # A smaller budget buys fewer rings and never exceeds the allowance.
    small = limb_tubes(skeleton, sides=sides, color_rgba=colour, lod=LOD0,
                       bark_style="oak", ring_budget_tris=2 * sides)
    assert small.triangle_count - coarse0.triangle_count == 2 * sides
    # LOD1 never spends extra rings, whatever the budget says.
    lod1_budgeted = limb_tubes(skeleton, sides=sides, color_rgba=colour, lod=LOD1,
                               bark_style="oak", ring_budget_tris=400)
    for field in ("pos", "nrm", "col", "uv", "tri"):
        assert np.array_equal(getattr(coarse1, field), getattr(lod1_budgeted, field))


def test_thin_twigs_get_no_collars_or_extra_ring_budget() -> None:
    """#1234: below the minimum-fork radius rule only the root's own rings are added."""
    skeleton = _fork_skeleton(scale_radii=0.04)
    sides = 8
    colour = (0.2, 0.1, 0.05, 1.0)
    coarse = limb_tubes(skeleton, sides=sides, color_rgba=colour, lod=LOD0,
                        bark_style="oak", ring_budget_tris=0)
    rich = limb_tubes(skeleton, sides=sides, color_rgba=colour, lod=LOD0,
                      bark_style="oak", ring_budget_tris=4000)
    added_rings = (rich.vertex_count - coarse.vertex_count) // sides
    # Root chain spends its two root rings; no fork/bend candidate is eligible.
    assert added_rings == 2
    assert rich.triangle_count - coarse.triangle_count == 2 * 2 * sides


def test_detailed_wood_fit_normals_winding_and_bottom_centre_survive_controls() -> None:
    """#1234: finite unit normals, consistent winding and bottom centre at every control,
    including a leaning recipe and five basal stems; the fit shear is included."""
    lean = override_signature(validate_traits3d_override(
        {"crown": {"lobe_bias_az_deg": 90.0, "lobe_bias_strength": 0.3}}
    ))
    five = override_signature(validate_traits3d_override(
        {"branching": {"basal_stems": 5, "fork_height_share": 0.0, "fork_spread_deg": 55.0}}
    ))
    cases = [
        ("full", 420.0, 180.0, ""),
        ("short", 190.0, 85.0, ""),
        ("leaning", 420.0, 180.0, lean),
        ("five", 420.0, 180.0, five),
    ]
    for label, height, radius, override in cases:
        for lod in (LOD0, LOD1):
            parts = forge_plant(
                SpriteRef("species", "oak"), height, radius, seed=303, lod=lod,
                cache=None, traits_override_json=override,
            )
            wood = next(p.mesh for p in parts if p.name == "wood")
            pos = wood.positions.astype(np.float64)
            nrm = wood.normals.astype(np.float64)
            assert np.isfinite(pos).all() and np.isfinite(nrm).all(), (label, lod)
            assert np.allclose(np.linalg.norm(nrm, axis=1), 1.0, atol=1e-4), (label, lod)
            tri = wood.indices.reshape(-1, 3).astype(np.int64)
            face = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
            area = np.linalg.norm(face, axis=1)
            assert int((area > 1e-8).sum()) > 0
            good = area > 1e-8
            dots = (face[good] * nrm[tri[good]].mean(axis=1)).sum(axis=1) / (
                area[good] * np.linalg.norm(nrm[tri[good]].mean(axis=1), axis=1)
            )
            assert float(np.min(dots)) > 0.0, (label, lod, float(np.min(dots)))
            assert float(pos[:, 2].min()) == pytest.approx(0.0, abs=0.05), (label, lod)
            assert float(pos[:, 2].max()) == pytest.approx(height, abs=0.6), (label, lod)
            # The first ring (trunk base) is centred on the origin and exactly at soil.
            sides = lod_skeleton_budget(lod, traits_for(SpriteRef("species", "oak")).branching.attractors)[2]
            base_ring = pos[:sides]
            assert float(base_ring[:, 2].max()) <= 1e-4, (label, lod)
            assert abs(float(base_ring[:, 0].mean())) <= 0.05, (label, lod)
            assert abs(float(base_ring[:, 1].mean())) <= 0.05, (label, lod)


@pytest.mark.parametrize("species,height,radius", [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0),
    ("apple_tree", 420.0, 180.0), ("cherry_tree", 550.0, 260.0),
    ("willow", 700.0, 320.0), ("japanese_maple", 240.0, 150.0),
])
def test_wood_parts_materials_and_budget_are_preserved(
        species: str, height: float, radius: float) -> None:
    from open_garden_planner.core.scene3d.materials import BARK_SURFACE, SURFACES

    parts = _real_species_parts(species, height, radius, LOD0)
    wood_parts = [p for p in parts if p.name == "wood"]
    assert len(wood_parts) == 1
    wood = wood_parts[0]
    assert wood.material_kind == "vc" and wood.surface == BARK_SURFACE and wood.casts_shadow
    assert {p.name for p in parts} >= {"wood", "foliage"}
    for part in parts:
        assert part.name != "wood" or part.material_kind != "foliage"
    bark = SURFACES[BARK_SURFACE]
    assert 0.85 <= bark.roughness <= 0.95 and bark.specular <= 0.15
    assert bark.specular < SURFACES["matte"].specular if "matte" in SURFACES else True
    # Total triangles stay within the #1229 budget at every LOD; LOD0 wood repairs its
    # fit normals while LOD2 remains the legacy coarse path.
    for lod, cap in ((LOD0, 25000), (LOD1, 6000), (LOD2, 800)):
        built = _real_species_parts(species, height, radius, lod)
        total = sum(p.mesh.triangle_count for p in built)
        assert total <= cap, (species, lod, total)
        w = next(p.mesh for p in built if p.name == "wood")
        assert w.vertex_count > 0 and w.triangle_count > 0
    # Deterministic byte-for-byte and combined cost measured (kept below sanity ceiling).
    again = _real_species_parts(species, height, radius, LOD0)
    for pa, pb in zip(parts, again, strict=True):
        assert pa.mesh.positions.tobytes() == pb.mesh.positions.tobytes()
        assert pa.mesh.normals.tobytes() == pb.mesh.normals.tobytes()
        assert pa.mesh.colors.tobytes() == pb.mesh.colors.tobytes()
        assert pa.mesh.uvs.tobytes() == pb.mesh.uvs.tobytes()
        assert pa.mesh.indices.tobytes() == pb.mesh.indices.tobytes()
    total_bytes = sum(
        arr.nbytes for part in parts for arr in (
            part.mesh.positions, part.mesh.normals, part.mesh.colors,
            part.mesh.uvs, part.mesh.indices,
        )
    )
    assert 100_000 < total_bytes < 12_000_000, (species, total_bytes)


def test_root_attached_fork_uses_root_position_not_an_unbound_or_stale_parent() -> None:
    """#1234: a fork whose parent is root node 0 (``parent_rows[0] == -1``) must
    read the root position.  Before the fix the ``px, py, pz`` assignment sat in the
    ``parent_rows[p] >= 0`` branch, so a root-only order-1 fork raised
    ``UnboundLocalError`` and a root fork after an upper fork silently reused the
    previous fork parent's position (senior review P1)."""
    sides = 8
    colour = (0.12, 0.08, 0.05, 1.0)
    base_pos = [[0.0, 0.0, 0.0], [0.0, 0.0, 60.0], [0.0, 0.0, 120.0],
                [0.0, 0.0, 180.0], [42.0, 0.0, 12.0], [55.0, 0.0, 45.0],
                [60.0, 0.0, 80.0]]
    root_only = Skeleton(
        positions=np.array(base_pos, dtype=np.float64),
        parents=np.array([-1, 0, 1, 2, 0, 4, 5], np.int32),
        radii=np.array([28, 21, 16, 12, 10, 7, 4], dtype=np.float64),
        order=np.array([0, 0, 0, 0, 1, 1, 1], np.int32),
        tip_indices=np.array([3, 6], np.int32),
        continuation=np.array([1, 2, 3, -1, 5, 6, -1], np.int32),
    )
    upper_then_root = Skeleton(
        positions=np.array(
            base_pos[:4] + [[35.0, 0.0, 120.0], [55.0, 10.0, 155.0], [60.0, 15.0, 190.0]]
            + base_pos[4:],
            dtype=np.float64,
        ),
        parents=np.array([-1, 0, 1, 2, 2, 4, 5, 0, 7, 8], np.int32),
        radii=np.array([28, 21, 16, 12, 10, 7, 4, 10, 7, 4], dtype=np.float64),
        order=np.array([0, 0, 0, 0, 1, 1, 1, 1, 1, 1], np.int32),
        tip_indices=np.array([3, 6, 9], np.int32),
        continuation=np.array([1, 2, 3, -1, 5, 6, -1, 8, 9, -1], np.int32),
    )
    # Same node table and positions, but the earlier side branch is order 0 so it
    # does not qualify as a fork and never assigns px/py/pz.  The root-attached fork
    # (nodes 7-9) stays at the same indices, keeping per-node ring variation equal.
    skipped_upper_then_root = Skeleton(
        positions=upper_then_root.positions.copy(),
        parents=upper_then_root.parents.copy(),
        radii=upper_then_root.radii.copy(),
        order=np.array([0, 0, 0, 0, 0, 0, 0, 1, 1, 1], np.int32),
        tip_indices=np.array([3, 6, 9], np.int32),
        continuation=upper_then_root.continuation.copy(),
    )
    first = limb_tubes(
        root_only, sides=sides, color_rgba=colour, lod=LOD0,
        bark_style="oak", ring_budget_tris=0,
    )
    second = limb_tubes(
        upper_then_root, sides=sides, color_rgba=colour, lod=LOD0,
        bark_style="oak", ring_budget_tris=0,
    )
    third = limb_tubes(
        skipped_upper_then_root, sides=sides, color_rgba=colour, lod=LOD0,
        bark_style="oak", ring_budget_tris=0,
    )
    for geo in (first, second, third):
        assert geo.vertex_count > 0 and geo.triangle_count > 0
        assert np.isfinite(geo.pos).all() and np.isfinite(geo.nrm).all()
    # Both ten-node skeletons end with the same root-attached fork chain
    # ([0, 7, 8, 9]).  Its geometry must match whether or not an earlier fork ran;
    # a stale parent position from the upper fork would bend it differently.
    tail = 4 * sides
    assert second.pos[-tail:].tobytes() == third.pos[-tail:].tobytes()
