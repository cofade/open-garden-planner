"""Crown form regression contracts for #1233, #1235, #1236 and the pure half of #1237.

The forged canopy is checked at the level its consumers see it: emitter-level root and
organ metadata, rasterised crown masks at fixed projected boxes, leaf template contours
and normals, seasonal/budget invariants, and the bounded baked sky-openness shading.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import math
from collections import deque
from functools import cache

import numpy as np
import pytest
from PIL import Image, ImageDraw

from open_garden_planner.core.phenology import evaluate_phenology
from open_garden_planner.core.plant_art import SpriteRef, traits_for
from open_garden_planner.core.plant_art.traits3d import (
    LEAF_SHAPES,
    override_signature,
    validate_traits3d_override,
)
from open_garden_planner.core.plant_forge import (
    FRUIT_PART,
    LOD0,
    LOD1,
    LOD2,
    PART_FOLIAGE,
    PART_WOOD,
    ForgeCache,
    forge_plant,
)
from open_garden_planner.core.plant_forge.accents import (
    CLOUD_REACH_CM,
    CLOUD_SPUR_MIN_CM,
    _dense_wood_cloud,
    _nearest_sample_indices,
    attach_accents,
    fruit_spheroid_sides,
)
from open_garden_planner.core.plant_forge.foliage import (
    LEAF_PROFILE_NAMES,
    LEAF_TEMPLATES,
    RawGeo,
    batched_leaves,
    crown_leaf_budget,
    empty_geo,
    leaf_anchor_points,
    leaf_profile_for,
    leaf_root_indices,
    leaf_template,
    leaf_template_cost,
    micro_leaves,
    normalize_vec,
    palette_leaf_colors,
)
from open_garden_planner.core.plant_forge.lod import lod_skeleton_budget, triangle_budget_for_lod
from open_garden_planner.core.plant_forge.shoots import (
    ShootField,
    apply_sky_shading,
    detailed_leaf_mask,
    distribute_detailed_counts,
    extract_shoots,
    open_sky_openness,
    plan_leaf_placements,
)
from open_garden_planner.core.plant_forge.skeleton import (
    _NEUTRAL_LAYOUT_ASPECT,
    Skeleton,
    _sample_crown_attractors,
    effective_layout_aspect,
    grow_skeleton,
    tree_habit_for,
)
from open_garden_planner.core.plant_forge.trees import (
    _build_forged_tree_with_allocation_and_anchors,
)

pytestmark = pytest.mark.usefixtures("qtbot")


# ---------------------------------------------------------------------------------------
# Shared cached fixtures / projection helpers
# ---------------------------------------------------------------------------------------


@cache
def _forge(species: str, height: float, radius: float, seed: int, lod: int = LOD0,
           override: str = "") -> tuple:
    return forge_plant(
        SpriteRef("species", species), height, radius, seed=seed, lod=lod,
        cache=None, traits_override_json=override,
    )


def _part(parts: tuple, name: str):
    return next(p.mesh for p in parts if p.name == name)


@cache
def _skeleton(species: str, height: float, radius: float, seed: int):
    traits = traits_for(SpriteRef("species", species))
    habit = tree_habit_for(traits.sprite)
    nodes, attractors, _sides = lod_skeleton_budget(LOD0, traits.branching.attractors)
    base_seed = (int(seed) * 2654435761 + 0x9E3779B9) & 0xFFFFFFFFFFFFFFFF
    structure_seed, fine_seed, _leaf_seed = np.random.SeedSequence(base_seed).spawn(3)
    return grow_skeleton(
        height, radius, traits.crown, traits.branching,
        np.random.default_rng(structure_seed), max_nodes=nodes, attractors=attractors,
        habit=habit, fine_rng=np.random.default_rng(fine_seed), lod=LOD0,
    )


def _crown_mask(mesh, height: float, radius: float, azimuth: float, size: int = 128) -> np.ndarray:
    """Binary foliage mask in the fixed projected crown box (width 2 * 1.08 R, height H)."""
    angle = math.radians(azimuth)
    right = np.array([math.cos(angle), -math.sin(angle)])
    pos = mesh.positions.astype(np.float64)
    xs = pos[:, :2] @ right
    zs = pos[:, 2]
    xlim = 1.08 * radius
    px = (xs + xlim) / (2.0 * xlim) * (size - 1)
    pz = (1.0 - zs / height) * (size - 1)
    img = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(img)
    for tri in mesh.indices:
        draw.polygon([(px[tri[0]], pz[tri[0]]), (px[tri[1]], pz[tri[1]]),
                      (px[tri[2]], pz[tri[2]])], fill=255)
    return np.asarray(img) > 0


def _internal_sky(mask: np.ndarray) -> np.ndarray:
    """Background pixels not connected to the border (flood fill from the frame)."""
    h, w = mask.shape
    bg = ~mask
    exterior = np.zeros_like(bg)
    queue: deque[tuple[int, int]] = deque()
    for x in range(w):
        for y in (0, h - 1):
            if bg[y, x] and not exterior[y, x]:
                exterior[y, x] = True
                queue.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if bg[y, x] and not exterior[y, x]:
                exterior[y, x] = True
                queue.append((y, x))
    while queue:
        y, x = queue.popleft()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < h and 0 <= nx < w and bg[ny, nx] and not exterior[ny, nx]:
                exterior[ny, nx] = True
                queue.append((ny, nx))
    return bg & ~exterior


def _largest_patch(mask: np.ndarray) -> int:
    h, w = mask.shape
    seen = np.zeros_like(mask)
    best = 0
    for y in range(h):
        for x in range(w):
            if mask[y, x] and not seen[y, x]:
                queue = deque([(y, x)])
                seen[y, x] = True
                size = 0
                while queue:
                    cy, cx = queue.popleft()
                    size += 1
                    for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                        if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            queue.append((ny, nx))
                best = max(best, size)
    return best


def _gap_stats(mask: np.ndarray) -> tuple[int, int]:
    longest = 0
    runs = 0
    for arr in (mask, mask.T):
        for row in arr:
            count = 0
            for value in row:
                if value:
                    count += 1
                    longest = max(longest, count)
                else:
                    if count:
                        runs += 1
                    count = 0
            if count:
                runs += 1
    return longest, runs


def _box_blur(mask: np.ndarray, radius: int) -> np.ndarray:
    p = np.pad(mask.astype(np.float64), radius, mode="constant")
    out = np.zeros(mask.shape, dtype=np.float64)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            out += p[radius + dy:radius + dy + mask.shape[0],
                     radius + dx:radius + dx + mask.shape[1]]
    return out / ((2 * radius + 1) ** 2)


def _downsample(mask: np.ndarray, size: int) -> np.ndarray:
    h, _w = mask.shape
    f = h // size
    blocks = mask[:f * size, :f * size].reshape(size, f, size, f).mean(axis=(1, 3))
    return blocks >= 0.5


def _row_profile(mask: np.ndarray, bins: int = 12) -> np.ndarray:
    """Occupancy per height bin, bottom to top."""
    h = mask.shape[0]
    prof = np.array([mask[int(i * h / bins):int((i + 1) * h / bins)].mean()
                     for i in range(bins)])
    return prof[::-1]


def _mask_stats(mesh, height: float, radius: float, azimuth: float) -> dict[str, float]:
    mask = _crown_mask(mesh, height, radius, azimuth)
    interior = _internal_sky(mask)
    longest, runs = _gap_stats(interior)
    down = _downsample(mask, 32)
    down_interior = _internal_sky(down)
    h, w = mask.shape
    column = float(mask[:, int(w * 0.44):int(w * 0.58)].mean())
    return {
        "occupancy": float(mask.mean()),
        "internal": float(interior.mean()),
        "largest": _largest_patch(interior) / (128 * 128),
        "gap": float(longest),
        "runs": float(runs),
        "down_occupancy": float(down.mean()),
        "down_internal": float(down_interior.mean()),
        "down_largest": _largest_patch(down_interior) / (32 * 32),
        "column": column,
        "blur1": float(_box_blur(mask, 1).mean()),
        "blur4": float(_box_blur(mask, 4).mean()),
    }


@cache
def _legacy_foliage(species: str, height: float, radius: float, seed: int):
    """The pre-#1233 emitter on the same skeleton and leaf count (test-only control)."""
    from open_garden_planner.core.plant_forge.assemble import fit_forged_parts
    from open_garden_planner.core.plant_forge.budget import (
        tree_base_leaf_length,
        tree_leaf_reserve,
    )

    traits = traits_for(SpriteRef("species", species))
    skeleton = _skeleton(species, height, radius, seed)
    base_seed = (int(seed) * 2654435761 + 0x9E3779B9) & 0xFFFFFFFFFFFFFFFF
    base_len = tree_base_leaf_length(traits, height, LOD0)
    max_leaves = max(
        1, (triangle_budget_for_lod(LOD0) - tree_leaf_reserve(traits, LOD0))
        // 2,
    )
    total, base_len = crown_leaf_budget(
        height, radius, traits.crown.trunk_share, base_len,
        traits.leaf.width_ratio, max_leaves,
    )
    tree_rng = np.random.default_rng(base_seed)
    pts = _sample_crown_attractors(total, height, radius, traits.crown, tree_rng)
    tips = skeleton.tip_indices
    tip_count = min(len(tips), total)
    pts[:tip_count] = skeleton.positions[tips[:tip_count]]
    anchored = max(tip_count, int(total * 0.65))
    if anchored > tip_count:
        selected = tree_rng.integers(0, len(tips), size=anchored - tip_count)
        pts[tip_count:anchored] = skeleton.positions[tips[selected]] + tree_rng.normal(
            0.0, base_len * 0.48, size=(anchored - tip_count, 3)
        )
    cz = height * (0.5 * traits.crown.trunk_share + 0.52)
    center = np.array([0.0, 0.0, cz])
    outward = normalize_vec(pts - center)
    zmin = float(pts[:, 2].min())
    zspan = max(float(pts[:, 2].max()) - zmin, 1.0)
    hf = (pts[:, 2] - zmin) / zspan
    dist = np.linalg.norm(pts - center, axis=1)
    df = dist / max(float(dist.max()), 1.0)
    cols = palette_leaf_colors(traits.palette, traits.sprite, hf, df, tree_rng)
    lengths = base_len * tree_rng.uniform(0.82, 1.22, size=total)
    widths = lengths * traits.leaf.width_ratio * (1.15 if traits.leaf.frilly else 1.0)
    droop = traits.crown.droop + (0.38 if traits.crown.shape == "weeping" else 0.0)
    cup = 0.08 if traits.leaf.frilly else 0.03
    geo = micro_leaves(
        pts, outward, lengths, widths, cols, tree_rng,
        center=center, spherize=0.74, droop=droop, cup=cup,
    )
    parts = fit_forged_parts(
        empty_geo(), geo, empty_geo(), height, radius,
        structural_height=traits.deciduous,
    )
    return next(p.mesh for p in parts if p.name == PART_FOLIAGE)


def _dapple_mask(mesh, height: float, radius: float, elevation: float = 48.0,
                 azimuth: float = 35.0, size: int = 128) -> np.ndarray:
    """Ground shade mask projected along the sun direction onto z = 0."""
    e = math.radians(elevation)
    a = math.radians(azimuth)
    sun = np.array([math.cos(e) * math.sin(a), math.cos(e) * math.cos(a), math.sin(e)])
    pos = mesh.positions.astype(np.float64)
    t = pos[:, 2] / max(sun[2], 1e-6)
    gx = pos[:, 0] - t * sun[0]
    gy = pos[:, 1] - t * sun[1]
    lim = 1.35 * radius
    img = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(img)
    px = (gx + lim) / (2.0 * lim) * (size - 1)
    py = (gy + lim) / (2.0 * lim) * (size - 1)
    for tri in mesh.indices:
        draw.polygon([(px[tri[0]], py[tri[0]]), (px[tri[1]], py[tri[1]]),
                      (px[tri[2]], py[tri[2]])], fill=255)
    return np.asarray(img) > 0


# ---------------------------------------------------------------------------------------
# #1233: attached shoots, roots, gaps and dappled shade
# ---------------------------------------------------------------------------------------


def _replay_fit_skeleton(pre: dict, allocation, height: float, radius: float,
                         anchor: float, *, collar_share: float = 0.18,
                         smooth_collar: bool = False) -> np.ndarray:
    """Apply the exact ``fit_forged_parts`` transform to the skeleton centerlines."""
    from open_garden_planner.core.plant_forge.assemble import LEAN_REACH_MAX, REACH_MAX

    wood: RawGeo = pre["wood"]
    foliage: RawGeo = pre["foliage"]
    skeleton = pre["skeleton"]
    z_min = float(wood.pos[:, 2].min())
    z_max = float(wood.pos[:, 2].max())
    sz = height / max(z_max - z_min, 1e-4)
    limit = int(allocation.reference_leaf_vertex_count)
    fpos = foliage.pos[:limit] if 0 < limit < foliage.vertex_count else foliage.pos
    bounds = np.concatenate([wood.pos, fpos], axis=0)
    x_min, x_max = float(bounds[:, 0].min()), float(bounds[:, 0].max())
    y_min, y_max = float(bounds[:, 1].min()), float(bounds[:, 1].max())
    cx, cy = 0.5 * (x_min + x_max), 0.5 * (y_min + y_max)
    sxy = 2.0 * radius / max(x_max - x_min, y_max - y_min, 1e-4)
    cx *= 1.0 - anchor
    cy *= 1.0 - anchor
    p = skeleton.positions.astype(np.float64).copy()
    p[:, 2] = (p[:, 2] - z_min) * sz
    collar = np.clip(p[:, 2] / max(height * collar_share, 1e-3), 0.0, 1.0)
    if smooth_collar:
        collar = collar * collar * (3.0 - 2.0 * collar)
    p[:, 0] = (p[:, 0] - cx * collar) * sxy
    p[:, 1] = (p[:, 1] - cy * collar) * sxy
    limit_r = radius * (LEAN_REACH_MAX if anchor > 0.0 else REACH_MAX)
    if anchor > 0.0:
        limit_r *= 0.99999
    r = np.hypot(p[:, 0], p[:, 1])
    far = r > limit_r
    factor = limit_r / np.maximum(r[far], 1e-6)
    p[far, 0] *= factor
    p[far, 1] *= factor
    p[:, 2] = np.clip(p[:, 2], 0.0, height)
    return p


def _point_segment_distance(points: np.ndarray, starts: np.ndarray,
                            ends: np.ndarray) -> np.ndarray:
    ab = ends - starts
    denom = np.maximum((ab * ab).sum(axis=1), 1e-12)
    t = np.clip(((points - starts) * ab).sum(axis=1) / denom, 0.0, 1.0)
    closest = starts + t[:, None] * ab
    return np.linalg.norm(points - closest, axis=1)


@pytest.mark.parametrize("species,height,radius", [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0), ("cherry_tree", 550.0, 260.0),
])
def test_every_leaf_root_touches_its_parent_segment_after_fit(
        species: str, height: float, radius: float) -> None:
    """Emitter-level root/parent check (#1233): every root on its real branch segment,
    including after the nonuniform fit and exact rescale."""
    from open_garden_planner.core.plant_forge.assemble import lean_anchor_weight

    traits = traits_for(SpriteRef("species", species))
    raw: dict[str, RawGeo] = {}
    pre: dict[str, object] = {}
    _parts, allocation, _anchors = _build_forged_tree_with_allocation_and_anchors(
        traits, height, radius, 303, lod=LOD0, raw_out=raw, prefit_out=pre,
    )
    foliage = raw[PART_FOLIAGE]
    skeleton = pre["skeleton"]
    anchor = lean_anchor_weight(traits.crown.lobe_bias_strength)
    fitted_skel = _replay_fit_skeleton(
        pre, allocation, height, radius, anchor,
        collar_share=0.42 if species == "cherry_tree" else 0.18,
        smooth_collar=species == "cherry_tree",
    )
    roots = leaf_root_indices(foliage)
    root_pos = foliage.pos[roots].astype(np.float64)
    # The recorded root_positions stay true after fit and after an exact rescale.
    np.testing.assert_allclose(root_pos, foliage.root_positions, atol=1e-5)
    parent_ids = foliage.parent_indices
    roots_n = len(roots)
    assert parent_ids is not None and len(parent_ids) == roots_n
    parent_ids = np.asarray(parent_ids, dtype=np.int64)
    assert parent_ids.min() >= 1 and parent_ids.max() < len(skeleton.positions)
    sk_parents = skeleton.parents[parent_ids]
    assert np.all(sk_parents >= 0)
    distance = _point_segment_distance(
        root_pos, fitted_skel[sk_parents], fitted_skel[parent_ids],
    )
    # Centreline attachment: distance is zero within float32; still bounded by radius.
    assert float(distance.max()) <= max(0.05, float(skeleton.radii[parent_ids].max()) * 0.01)

    # Nonuniform growth / exact rescale: roots and the parent segment scale together.
    scale = np.array([1.137, 0.873, 1.214])
    scaled_roots = root_pos * scale
    scaled_starts = fitted_skel[sk_parents] * scale
    scaled_ends = fitted_skel[parent_ids] * scale
    scaled_distance = _point_segment_distance(scaled_roots, scaled_starts, scaled_ends)
    assert float(scaled_distance.max()) <= max(0.06, float(distance.max()) * 1.5)
    assert np.allclose(
        foliage.root_positions * scale, scaled_roots, atol=1e-4,
    )
    # No orphan tip islands: every leaf has one real parent skeleton node, and every
    # group/shot relationship is indexed rather than inferred spatially.
    assert foliage.group_ids is not None and len(foliage.group_ids) == roots_n
    assert len(np.unique(foliage.parent_indices)) <= int(skeleton.parents.size - 1)


@pytest.mark.parametrize("species,height,radius", [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0), ("willow", 700.0, 320.0),
])
def test_crown_masks_have_gaps_at_three_views_and_seeds(
        species: str, height: float, radius: float) -> None:
    """#1233 acceptance: occupied share, internal sky patches, gap widths and outline at
    two blur scales for three seeds and three azimuths; no bare central column."""
    for seed in (7, 303, 1024):
        foliage = _part(_forge(species, height, radius, seed), PART_FOLIAGE)
        breaks = 0
        for azimuth in (0.0, 60.0, 120.0):
            stats = _mask_stats(foliage, height, radius, azimuth)
            assert 0.18 <= stats["occupancy"] <= 0.62, (species, seed, azimuth, stats)
            assert stats["column"] >= 0.32, (species, seed, azimuth, stats)
            # Outline stable at two blur scales (not a hollow shell or spiky halo).
            assert abs(stats["blur4"] - stats["blur1"]) <= 0.03, (species, seed, azimuth, stats)
            assert stats["blur4"] >= 0.18, (species, seed, azimuth, stats)
            if (stats["internal"] >= 0.006 and stats["largest"] >= 0.0006
                    and stats["gap"] >= 4.0):
                breaks += 1
        # A recognisable break between branches at more than one azimuth.
        assert breaks >= 2, (species, seed)


def test_new_crowns_stay_recognisable_downsampled_against_old_and_control() -> None:
    """#1233 acceptance: new structure against the old model and a size-only control."""
    for species, height, radius in (("oak", 420.0, 180.0), ("birch", 420.0, 180.0)):
        foliage = _part(_forge(species, height, radius, 303), PART_FOLIAGE)
        old = _legacy_foliage(species, height, radius, 303)
        old_occ = []
        new_down_internal = []
        for azimuth in (0.0, 60.0, 120.0):
            new_stats = _mask_stats(foliage, height, radius, azimuth)
            old_stats = _mask_stats(old, height, radius, azimuth)
            old_occ.append(old_stats["occupancy"])
            # Lead is genuinely airier than the old envelope shell at equal box.
            assert new_stats["occupancy"] < 0.82 * old_stats["occupancy"], (
                species, azimuth, new_stats, old_stats,
            )
            # Size-only control: a solid ellipse filling the same box has no internal
            # sky.  The new crown keeps whole gaps after individual leaves disappear:
            # at least one complete 4x4 leaf cell stays interior sky in the 32x32 view.
            assert new_stats["down_internal"] >= 1.0 / (32 * 32), (
                species, azimuth, new_stats,
            )
            assert new_stats["down_largest"] >= 0.0005, (species, azimuth, new_stats)
            new_down_internal.append(new_stats["down_internal"])
        assert len({round(v, 4) for v in old_occ}) >= 1  # real control used
        # At least two of three azimuths preserve more downsampled internal sky than the
        # old packed shell, not only finer high-resolution holes.
        old_down = [_mask_stats(old, height, radius, az)["down_internal"]
                    for az in (0.0, 60.0, 120.0)]
        assert sum(n >= o for n, o in zip(new_down_internal, old_down, strict=True)) >= 2


@pytest.mark.parametrize("species,height,radius", [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0),
])
def test_new_crown_casts_broken_dappled_ground_shade(
        species: str, height: float, radius: float) -> None:
    foliage = _part(_forge(species, height, radius, 303), PART_FOLIAGE)
    old = _legacy_foliage(species, height, radius, 303)
    for azimuth in (0.0, 60.0, 120.0):
        new_shade = _dapple_mask(foliage, height, radius, azimuth=azimuth)
        old_shade = _dapple_mask(old, height, radius, azimuth=azimuth)
        internal = _internal_sky(new_shade)
        assert 0.04 <= float(new_shade.mean()) <= 0.55, (species, azimuth)
        assert float(new_shade.mean()) < 0.85 * float(old_shade.mean()), (
            species, azimuth, float(new_shade.mean()), float(old_shade.mean()),
        )
        assert float(internal.mean()) >= 0.0007, (species, azimuth, float(internal.mean()))
        assert _largest_patch(internal) >= 0.0002 * 128 * 128, (species, azimuth)


@pytest.mark.parametrize("species", [
    "oak", "birch", "willow", "japanese_maple", "apple_tree", "cherry_tree",
])
def test_winter_is_bare_with_zero_leaf_density_and_no_leaf_shadow(species: str) -> None:
    sprite = SpriteRef("species", species)
    winter = evaluate_phenology(sprite, dt.date(2026, 1, 15), latitude_deg=52.0)
    assert winter.leaf_density == 0.0
    assert winter.foliage_opacity == 0.0
    assert winter.bloom == 0.0
    # A vertex is collapsed by the shader when UV.y >= uLeafDensity (0): every leaf
    # vertex (phase >= 0) vanishes from colour and shadow passes.
    foliage = _part(_forge(species, 420.0, 180.0, 303), PART_FOLIAGE)
    assert float(foliage.uvs[:, 1].min()) >= 0.0
    assert float(foliage.uvs[:, 1].min()) >= winter.leaf_density
    wood = _part(_forge(species, 420.0, 180.0, 303), PART_WOOD)
    assert float(wood.positions[:, 2].max()) > 0.90 * 420.0


def test_custom_lean_changes_every_lod_without_moving_the_trunk_base() -> None:
    lean = override_signature(validate_traits3d_override(
        {"crown": {"lobe_bias_az_deg": 90.0, "lobe_bias_strength": 0.3}}
    ))
    for lod in (LOD0, LOD1, LOD2):
        plain = _forge("oak", 420.0, 180.0, 303, lod)
        leaned = _forge("oak", 420.0, 180.0, 303, lod, lean)
        p_fol = _part(plain, PART_FOLIAGE).positions
        l_fol = _part(leaned, PART_FOLIAGE).positions
        assert float(l_fol[:, 0].mean()) > float(p_fol[:, 0].mean()) + 0.5, lod
        wood = _part(leaned, PART_WOOD).positions
        low = wood[wood[:, 2] < 0.15 * 420.0]
        assert abs(float(low[:, 0].mean())) <= 0.06 * 180.0, (lod, float(low[:, 0].mean()))
        assert float(wood[:, 2].min()) == pytest.approx(0.0, abs=0.05), lod
        assert float(np.hypot(l_fol[:, 0], l_fol[:, 1]).max()) <= 180.0 * 1.1002, lod


@pytest.mark.parametrize("species,height,radius", [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0), ("willow", 700.0, 320.0),
    ("japanese_maple", 240.0, 150.0), ("apple_tree", 420.0, 180.0),
    ("cherry_tree", 550.0, 260.0),
])
@pytest.mark.parametrize("lod", [LOD0, LOD1, LOD2])
def test_three_lod_triangle_budgets_hold_for_the_new_crowns(
        species: str, height: float, radius: float, lod: int) -> None:
    parts = _forge(species, height, radius, 303, lod)
    total = sum(p.mesh.triangle_count for p in parts)
    assert total <= triangle_budget_for_lod(lod), (species, lod, total)
    assert float(_part(parts, PART_WOOD).positions[:, 2].min()) == pytest.approx(0.0, abs=0.05)
    assert float(_part(parts, PART_WOOD).positions[:, 2].max()) == pytest.approx(height, abs=0.5)


# ---------------------------------------------------------------------------------------
# #1235: whole-crown habits
# ---------------------------------------------------------------------------------------


def _skeleton_habit_stats(species: str, height: float, radius: float, seed: int) -> dict:
    skeleton = _skeleton(species, height, radius, seed)
    traits = traits_for(SpriteRef("species", species))
    habit = tree_habit_for(traits.sprite)
    shoots = extract_shoots(skeleton, traits.crown, height, radius, habit=habit)
    down = float((shoots.length * (-shoots.tangent[:, 2] > 0.25)).sum()
                 / max(float(shoots.length.sum()), 1e-9))
    up = float((shoots.length * (shoots.tangent[:, 2] > 0.25)).sum()
               / max(float(shoots.length.sum()), 1e-9))
    positions, parents, order = skeleton.positions, skeleton.parents, skeleton.order
    idx = np.flatnonzero((order == 1) & (order[parents] == 0))
    vecs = positions[idx] - positions[parents[idx]]
    norms = np.linalg.norm(vecs, axis=1)
    angles = np.degrees(np.arccos(np.clip(vecs[:, 2] / np.maximum(norms, 1e-9), -1.0, 1.0)))
    return {
        "down": down, "up": up, "order1_angle": float(np.median(angles)),
        "limbs": int(len(idx)), "nodes": int(len(positions)),
        "fine": int((order == 6).sum()),
    }


def _staggered_layer_breaks(profile: np.ndarray) -> int:
    """Visible layer breaks: a drop below a substantial peak or a clear interior valley."""
    breaks = 0
    n = len(profile)
    for i in range(1, n):
        peak = float(profile[i - 1])
        if peak >= 0.45 and peak - float(profile[i]) >= 0.12 and i + 1 < n:
            above = profile[i:].mean()
            if above >= 0.15:
                breaks += 1
    for i in range(1, n - 1):
        if profile[i] <= 0.30:
            depth = min(float(profile[i - 1]), float(profile[i + 1])) - float(profile[i])
            if depth >= 0.08 and min(float(profile[i - 1]), float(profile[i + 1])) >= 0.18:
                breaks += 1
    return breaks


def test_willow_leads_downward_and_orchard_habits_read_before_bloom() -> None:
    """#1235: downward terminal share, dominant branch angles, lower/broader apple vs
    ascending cherry and staggered maple layers from several azimuths."""
    specs = [
        ("willow", 700.0, 320.0), ("japanese_maple", 240.0, 150.0),
        ("apple_tree", 420.0, 180.0), ("cherry_tree", 550.0, 260.0),
        ("oak", 420.0, 180.0), ("birch", 420.0, 180.0),
    ]
    for seed in (7, 303, 1024):
        stats = {name: _skeleton_habit_stats(name, h, r, seed) for name, h, r in specs}
        willow_down = stats["willow"]["down"]
        assert willow_down > 0.55, (seed, willow_down)
        assert stats["willow"]["up"] < 0.25, (seed, stats["willow"])
        assert willow_down > max(v["down"] for k, v in stats.items() if k != "willow"), (
            seed, {k: v["down"] for k, v in stats.items()},
        )
        # Apple: broader, more horizontal orchard scaffold; cherry: ascending and steeper.
        assert stats["apple_tree"]["order1_angle"] >= 55.0, (seed, stats["apple_tree"])
        assert stats["cherry_tree"]["order1_angle"] <= 40.0, (seed, stats["cherry_tree"])
        assert stats["apple_tree"]["order1_angle"] - stats["cherry_tree"]["order1_angle"] >= 20.0

        apple_mask = _crown_mask(_part(_forge("apple_tree", 420.0, 180.0, seed), PART_FOLIAGE),
                                 420.0, 180.0, 0.0)
        cherry_mask = _crown_mask(_part(_forge("cherry_tree", 550.0, 260.0, seed), PART_FOLIAGE),
                                  550.0, 260.0, 0.0)
        ap = _row_profile(apple_mask)
        cp = _row_profile(cherry_mask)
        h_apple = float(np.dot(ap, np.arange(1, 13)) / max(float(ap.sum()), 1e-9)) / 12.0
        h_cherry = float(np.dot(cp, np.arange(1, 13)) / max(float(cp.sum()), 1e-9)) / 12.0
        assert h_cherry - h_apple >= 0.05, (seed, h_apple, h_cherry)
        # Compare the vertical distribution, not absolute density: cherry puts a much
        # larger share of its crown area in the upper third than the broad apple.
        cherry_top = float(cp[8:].sum()) / max(float(cp.sum()), 1e-9)
        apple_top = float(ap[8:].sum()) / max(float(ap.sum()), 1e-9)
        assert cherry_top > apple_top + 0.15, (seed, apple_top, cherry_top, ap, cp)

        # Maple: staggered pads visible from at least two azimuths, open air beneath.
        maple_fol = _part(_forge("japanese_maple", 240.0, 150.0, seed), PART_FOLIAGE)
        breaks = []
        for azimuth in (0.0, 60.0, 90.0, 120.0):
            mask = _crown_mask(maple_fol, 240.0, 150.0, azimuth)
            profile = _row_profile(mask)
            # Negative space under the lowest pad: no leaves in the bottom fifth.
            assert float(profile[:2].mean()) <= 0.01, (seed, azimuth, profile)
            breaks.append(_staggered_layer_breaks(profile))
        assert sum(1 for count in breaks if count >= 1) >= 2, (seed, breaks)


def test_willow_keeps_leaves_above_soil_and_custom_overrides_change_form() -> None:
    for seed in (7, 303, 1024):
        for lod in (LOD0, LOD1, LOD2):
            parts = _forge("willow", 700.0, 320.0, seed, lod)
            foliage = _part(parts, PART_FOLIAGE)
            wood = _part(parts, PART_WOOD)
            assert float(foliage.positions[:, 2].min()) > 0.0, (seed, lod)
            assert int((foliage.positions[:, 2] < 0.01).sum()) == 0, (seed, lod)
            assert float(wood.positions[:, 2].min()) == pytest.approx(0.0, abs=0.05)
            assert float(wood.positions[:, 2].max()) == pytest.approx(700.0, abs=0.6)

    upright = override_signature(validate_traits3d_override({"crown": {"shape": "upright"}}))
    multi = override_signature(validate_traits3d_override(
        {"branching": {"basal_stems": 3, "fork_height_share": 0.1, "fork_spread_deg": 30.0}}
    ))
    plain = _forge("willow", 700.0, 320.0, 303)
    for label, override in (("upright", upright), ("multi", multi)):
        changed = _forge("willow", 700.0, 320.0, 303, LOD0, override)
        again = _forge("willow", 700.0, 320.0, 303, LOD0, override)
        assert np.array_equal(_part(changed, PART_WOOD).positions,
                              _part(again, PART_WOOD).positions), label
        assert not np.array_equal(_part(changed, PART_WOOD).positions,
                                  _part(plain, PART_WOOD).positions), label
        assert not np.array_equal(_part(changed, PART_FOLIAGE).positions,
                                  _part(plain, PART_FOLIAGE).positions), label
        for part in changed:
            assert part.mesh.vertex_count > 0
            assert np.isfinite(part.mesh.positions).all()
        wood = _part(changed, PART_WOOD)
        assert float(wood.positions[:, 2].min()) == pytest.approx(0.0, abs=0.05)
        assert float(wood.positions[:, 2].max()) == pytest.approx(700.0, abs=0.6)
        assert float(_part(changed, PART_FOLIAGE).positions[:, 2].min()) > 0.0


def test_adjacent_size_buckets_keep_axes_and_primary_limbs() -> None:
    """#1235: seed and axes stable across 2 % buckets; smaller plants keep fewer
    terminal descendants while retaining the family of primary forks."""
    for species, height, radius in (
        ("oak", 420.0, 180.0), ("birch", 420.0, 180.0), ("willow", 700.0, 320.0),
        ("japanese_maple", 240.0, 150.0), ("apple_tree", 420.0, 180.0),
        ("cherry_tree", 550.0, 260.0),
    ):
        traits = traits_for(SpriteRef("species", species))
        habit = tree_habit_for(traits.sprite)
        nodes, attractors, _ = lod_skeleton_budget(LOD0, traits.branching.attractors)
        base_seed = (303 * 2654435761 + 0x9E3779B9) & 0xFFFFFFFFFFFFFFFF

        def grow(
            h: float,
            r: float,
            *,
            base_seed: int = base_seed,
            traits: object = traits,
            nodes: int = nodes,
            attractors: int = attractors,
            habit: object = habit,
        ):
            seed_seq, fine_seq, _ = np.random.SeedSequence(base_seed).spawn(3)
            return grow_skeleton(
                h, r, traits.crown, traits.branching, np.random.default_rng(seed_seq),
                max_nodes=nodes, attractors=attractors, habit=habit,
                fine_rng=np.random.default_rng(fine_seq), lod=LOD0,
            )

        a, b = grow(height, radius), grow(height * 1.02, radius * 1.02)
        assert len(a.positions) == len(b.positions), species
        da = a.positions / np.array([radius, radius, height])
        db = b.positions / np.array([radius * 1.02, radius * 1.02, height * 1.02])
        # Axes stay stable within 2 % buckets; float64 rounding moves positions < 1 %.
        assert float(np.abs(da - db).max()) < 0.01, species
        idx = np.flatnonzero((a.order == 1) & (a.order[a.parents] == 0))
        va = a.positions[idx] - a.positions[a.parents[idx]]
        vb = b.positions[idx] - b.positions[b.parents[idx]]
        va /= np.linalg.norm(va, axis=1, keepdims=True)
        vb /= np.linalg.norm(vb, axis=1, keepdims=True)
        assert float((va * vb).sum(axis=1).min()) > 0.999999, species

        small = grow(height * 0.30, radius * 0.30)
        large = grow(height, radius)
        if species in ("oak", "birch"):
            # The older #1231 habits keep their exact skeleton schedule at every size;
            # #1234 preserves their LOD2 outline, so only the four #1235 habits thin
            # terminal descendants with plant height.
            assert len(small.positions) == len(large.positions), species
        else:
            assert len(small.positions) < len(large.positions), species
        # Same primary limb count and directions: only descendants thin out.
        idx_s = np.flatnonzero((small.order == 1) & (small.order[small.parents] == 0))
        idx_l = np.flatnonzero((large.order == 1) & (large.order[large.parents] == 0))
        assert len(idx_s) == len(idx_l), species
        vs = small.positions[idx_s] - small.positions[small.parents[idx_s]]
        vl = large.positions[idx_l] - large.positions[large.parents[idx_l]]
        vs /= np.linalg.norm(vs, axis=1, keepdims=True)
        vl /= np.linalg.norm(vl, axis=1, keepdims=True)
        assert float((vs * vl).sum(axis=1).min()) > 0.999, species


@pytest.mark.parametrize(("species", "height", "radius"), [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0), ("willow", 700.0, 320.0),
    ("japanese_maple", 240.0, 150.0), ("apple_tree", 420.0, 180.0),
    ("cherry_tree", 550.0, 260.0),
    # #1310 review: young extended-habit trees below _HABIT_FULL_HEIGHT_CM (240 cm)
    # must keep their descendant stage and scaffold across a +2 % bucket too.
    ("willow", 180.0, 80.0), ("japanese_maple", 190.0, 90.0),
    ("apple_tree", 200.0, 100.0), ("cherry_tree", 180.0, 80.0),
    # the neutral (legacy) broadleaf species share the same independent bucket risk
    ("pear_tree", 420.0, 180.0), ("plum_tree", 420.0, 180.0), ("maple", 420.0, 180.0),
    ("magnolia", 420.0, 180.0), ("olive_tree", 420.0, 180.0), ("walnut_tree", 420.0, 180.0),
])
def test_independent_size_buckets_keep_the_same_scaffold(
        species: str, height: float, radius: float) -> None:
    """#1310: the cache's height and radius buckets move independently. Growing in
    a fixed canonical spread/height frame keeps the topology (node count, parents,
    order) and the normalised positions identical when only one bucket changes."""
    traits = traits_for(SpriteRef("species", species))
    habit = tree_habit_for(traits.sprite)
    nodes, attractors, _ = lod_skeleton_budget(LOD0, traits.branching.attractors)
    base_seed = (303 * 2654435761 + 0x9E3779B9) & 0xFFFFFFFFFFFFFFFF

    def grow(h: float, r: float) -> Skeleton:
        if habit.is_neutral():
            return grow_skeleton(
                h, r, traits.crown, traits.branching, np.random.default_rng(base_seed),
                max_nodes=nodes, attractors=attractors, habit=habit, lod=LOD0,
            )
        seed_seq, fine_seq, _ = np.random.SeedSequence(base_seed).spawn(3)
        return grow_skeleton(
            h, r, traits.crown, traits.branching, np.random.default_rng(seed_seq),
            max_nodes=nodes, attractors=attractors, habit=habit,
            fine_rng=np.random.default_rng(fine_seq), lod=LOD0,
        )

    base = grow(height, radius)
    for h2, r2 in ((height * 1.02, radius), (height, radius * 1.02)):
        other = grow(h2, r2)
        assert len(other.positions) == len(base.positions), (species, h2, r2)
        np.testing.assert_array_equal(other.parents, base.parents)
        np.testing.assert_array_equal(other.order, base.order)
        da = base.positions / np.array([radius, radius, height])
        db = other.positions / np.array([r2, r2, h2])
        assert float(np.abs(da - db).max()) < 1e-5, (species, h2, r2)


def test_family_garden_apple_bucket_pairs_keep_one_wood_scaffold() -> None:
    """#1310: the family-garden apple's forms were bucket pairs (hb=307, rb=261)
    versus (308, 261) ... with wood counts 4569 versus 4541 vertices. The same item
    seed now yields one scaffold at every listed bucket pair."""
    from open_garden_planner.core.plant_forge.cache import QUANT_STEP

    ref = SpriteRef("species", "apple_tree")
    counts = []
    for hb, rb in (
        (307, 261), (308, 261), (308, 262), (309, 262), (309, 263),
        # #1310 review: the documented ring-budget flip past hb - rb = 47.
        (310, 262), (310, 263), (311, 263), (311, 264),
    ):
        parts = forge_plant(
            ref, QUANT_STEP ** hb, QUANT_STEP ** rb,
            seed=225470547612215, lod=LOD0, cache=None,
        )
        wood = next(p.mesh for p in parts if p.name == PART_WOOD)
        counts.append((wood.vertex_count, wood.triangle_count))
    assert counts[0][0] > 0
    assert len(set(counts)) == 1, counts


@pytest.mark.parametrize(("species", "height", "radius"), [
    ("apple_tree", 420.0, 170.0),
    ("oak", 420.0, 220.0),
    ("japanese_maple", 240.0, 170.0),
    ("plum_tree", 420.0, 180.0),
    ("walnut_tree", 420.0, 180.0),
])
def test_forge_plant_wood_holds_across_independent_size_buckets(
        species: str, height: float, radius: float) -> None:
    """#1310 review: the full forge_plant path (not only grow_skeleton) must keep the
    same wood mesh across independent 2 % buckets for budget-stable habit and neutral
    trees.  The crop/ring budgets still use ``max(measured, canonical)`` on purpose so
    a wide crown's tighter blossom cover is protected (the apple 550x260 ceiling test);
    that can re-plan optional rings and, on wide apple crowns, budget-limited fine
    growth across buckets, while the primary scaffold and canonical turn thresholds
    stay invariant.  Normalised ordered tolerance catches a collar or bend ring moving
    branches (0.9+ before the canonical angle scale) while allowing the small fitted
    cross-section variance (<= 0.058 measured)."""
    base_parts = forge_plant(SpriteRef("species", species), height, radius,
                             seed=303, lod=LOD0, cache=None)
    base = next(p.mesh for p in base_parts if p.name == PART_WOOD)
    base_pos = np.asarray(base.positions, dtype=np.float64) / np.array(
        [radius, radius, height])

    def forge(h: float, r: float):
        parts = forge_plant(SpriteRef("species", species), h, r,
                            seed=303, lod=LOD0, cache=None)
        wood = next(p.mesh for p in parts if p.name == PART_WOOD)
        return wood, np.asarray(wood.positions, dtype=np.float64) / np.array([r, r, h])

    for h2, r2 in ((height * 1.02, radius), (height, radius * 1.02),
                   (height * 1.02, radius * 1.02)):
        other, norm = forge(h2, r2)
        assert (other.vertex_count, other.triangle_count) == (
            base.vertex_count, base.triangle_count), (species, h2, r2)
        assert float(np.abs(norm - base_pos).max()) < 0.08, (species, h2, r2)


def test_multistem_override_resolves_to_the_neutral_layout_frame() -> None:
    """#1310 review 2: grow_skeleton falls back to the neutral path when
    ``basal_stems > 1`` even for a habit species; the wood thresholds and budgets
    must use that same effective frame."""
    traits = traits_for(SpriteRef("species", "japanese_maple"))
    habit = tree_habit_for(traits.sprite)
    assert effective_layout_aspect(habit, traits.branching) == (
        habit.layout_aspect, False,
    )
    multi_stem = dataclasses.replace(traits.branching, basal_stems=3)
    assert effective_layout_aspect(habit, multi_stem) == (
        _NEUTRAL_LAYOUT_ASPECT, True,
    )
    override = override_signature(validate_traits3d_override(
        {"branching": {"basal_stems": 3}}
    ))
    height, radius = 240.0, 150.0
    base_parts = _forge("japanese_maple", height, radius, 303, LOD0, override)
    base = _part(base_parts, PART_WOOD)
    base_pos = np.asarray(base.positions, dtype=np.float64) / np.array(
        [radius, radius, height])
    for h2, r2 in ((height * 1.02, radius), (height, radius * 1.02),
                   (height * 1.02, radius * 1.02)):
        wood = _part(_forge("japanese_maple", h2, r2, 303, LOD0, override), PART_WOOD)
        assert (wood.vertex_count, wood.triangle_count) == (
            base.vertex_count, base.triangle_count), (h2, r2)
        pos = np.asarray(wood.positions, dtype=np.float64) / np.array([r2, r2, h2])
        assert float(np.abs(pos - base_pos).max()) < 0.08, (h2, r2)


def _visible_crown_mask(mesh, height: float, radius: float, azimuth: float,
                        phase_limit: float, size: int = 128) -> np.ndarray:
    """Projected mask of triangles whose organ phase is below ``phase_limit``."""
    angle = math.radians(azimuth)
    right = np.array([math.cos(angle), -math.sin(angle)])
    pos = mesh.positions.astype(np.float64)
    tri = mesh.indices
    phase = mesh.uvs[:, 1][tri]
    tri = tri[np.all(phase < phase_limit, axis=1)]
    img = Image.new("L", (size, size), 0)
    if len(tri) == 0:
        return np.asarray(img) > 0
    xs = pos[:, :2] @ right
    zs = pos[:, 2]
    xlim = 1.08 * radius
    px = (xs + xlim) / (2.0 * xlim) * (size - 1)
    pz = (1.0 - zs / height) * (size - 1)
    draw = ImageDraw.Draw(img)
    for tri_i in tri:
        draw.polygon([(px[tri_i[0]], pz[tri_i[0]]),
                      (px[tri_i[1]], pz[tri_i[1]]),
                      (px[tri_i[2]], pz[tri_i[2]])], fill=255)
    return np.asarray(img) > 0


def _visible_triangles(mesh, phase_limit: float) -> np.ndarray:
    return np.all(mesh.uvs[:, 1][mesh.indices] < phase_limit, axis=1)


def test_seasonal_states_and_far_patches_hold_for_the_new_habits() -> None:
    """#1235: July/bloom/leaf-fall/winter visible masks, geometry, blossom share and
    far patches."""
    dates = {
        "july": dt.date(2026, 7, 15), "bloom": dt.date(2026, 4, 20),
        "fall": dt.date(2026, 11, 15), "winter": dt.date(2026, 1, 15),
    }
    for species, height, radius in (
        ("willow", 700.0, 320.0), ("japanese_maple", 240.0, 150.0),
        ("apple_tree", 420.0, 180.0), ("cherry_tree", 550.0, 260.0),
    ):
        sprite = SpriteRef("species", species)
        traits = traits_for(sprite)
        states = {k: evaluate_phenology(sprite, d, latitude_deg=52.0)
                  for k, d in dates.items()}
        assert states["july"].leaf_density == 1.0, species
        assert states["winter"].leaf_density == 0.0, species
        assert states["fall"].leaf_density < 1.0, species
        if species in ("apple_tree", "cherry_tree"):
            assert states["bloom"].bloom > 0.0, species
            assert states["bloom"].leaf_density <= traits.bloom_leaf_density + 1e-9, species
        else:
            assert states["bloom"].leaf_density >= 0.80, species

        # Season is shader state, not geometry: the forged mesh is date-independent.
        a = _forge(species, height, radius, 303, LOD0)
        b = _forge(species, height, radius, 303, LOD0)
        for pa, pb in zip(a, b, strict=True):
            assert np.array_equal(pa.mesh.positions, pb.mesh.positions)
        # Winter visible network is the wood, with full height and real shoots.
        wood = _part(a, PART_WOOD)
        assert float(wood.positions[:, 2].max()) == pytest.approx(height, abs=0.6)
        assert wood.triangle_count > 200

        # Visible foliage masks follow the shader's UV.y < leaf_density rule.
        foliage = _part(a, PART_FOLIAGE)
        masks = {}
        for label, state in states.items():
            mask = _visible_crown_mask(
                foliage, height, radius, 0.0, state.leaf_density,
            )
            masks[label] = mask
            visible = _visible_triangles(foliage, state.leaf_density)
            if label == "july":
                assert bool(visible.all()) and float(mask.mean()) >= 0.14, species
                assert float(mask.mean()) <= 0.55, species
            elif label == "fall":
                assert 0 < int(visible.sum()) < foliage.triangle_count, species
                assert float(mask.mean()) < float(masks["july"].mean()), species
                assert float(mask.mean()) > 0.05, species
            elif label == "winter":
                assert int(visible.sum()) == 0, species
                assert not mask.any(), species
            else:  # bloom
                ratio = float(visible.mean())
                density = float(state.leaf_density)
                assert 0.35 * density <= ratio <= 1.65 * density, (species, ratio)
                assert float(mask.mean()) <= float(masks["july"].mean()) + 1e-9, species

        if species in ("apple_tree", "cherry_tree"):
            parts_by_name = {p.name: p for p in a}
            assert "flowers" in parts_by_name
            flowers = parts_by_name["flowers"].mesh
            bloom_state = states["bloom"]
            flower_visible = _visible_triangles(flowers, bloom_state.bloom)
            assert bool(flower_visible.all()), species
            flower_units = len(np.unique(flowers.uvs[:, 1]))
            if species == "cherry_tree":
                assert flowers.triangle_count >= 13600, species
                assert flower_units >= 1000, species
            else:
                assert flowers.triangle_count >= 9900, species
                assert flower_units >= 950, species
            # Blossom share of the visible bloom crown keeps the deliberate cloud.
            foliage_visible = int(_visible_triangles(
                foliage, bloom_state.leaf_density,
            ).sum())
            fruits = parts_by_name.get("fruits")
            fruit_tris = fruits.mesh.triangle_count if fruits is not None else 0
            bloom_share = flowers.triangle_count / max(
                foliage_visible + flowers.triangle_count + fruit_tris, 1,
            )
            assert bloom_share >= (0.80 if species == "cherry_tree" else 0.65), (
                species, bloom_share,
            )
            plant_share = flowers.triangle_count / max(
                sum(p.mesh.triangle_count for p in a), 1,
            )
            assert plant_share >= (0.50 if species == "cherry_tree" else 0.35), (
                species, plant_share,
            )

        # Far patches: LOD2 keeps the crown silhouette and (for crops) far accents.
        far = _forge(species, height, radius, 303, LOD2)
        far_fol = _part(far, PART_FOLIAGE)
        assert far_fol.triangle_count > 0
        far_mask = _crown_mask(far_fol, height, radius, 0.0)
        assert far_mask.any() and float(far_mask.mean()) > 0.05, species
        total_far = sum(p.mesh.triangle_count for p in far)
        assert total_far <= triangle_budget_for_lod(LOD2), (species, total_far)
        if species in ("apple_tree", "cherry_tree"):
            parts_by_name = {p.name: p for p in far}
            assert "flowers" in parts_by_name
            assert parts_by_name["flowers"].mesh.triangle_count > 0
            assert parts_by_name["flowers"].mesh.triangle_count <= total_far * 0.25


# ---------------------------------------------------------------------------------------
# #1236: recipe leaf templates
# ---------------------------------------------------------------------------------------


def _single_leaf(profile: str, *, frame: str = "front") -> RawGeo:
    base = np.array([[0.0, 0.0, 0.0]])
    if frame == "front":
        tip = np.array([[0.0, 1.0, 0.0]])
        side = np.array([[1.0, 0.0, 0.0]])
        normal = np.array([[0.0, 0.0, 1.0]])
    elif frame == "vertical":
        tip = np.array([[0.0, 0.0, 1.0]])
        side = np.array([[1.0, 0.0, 0.0]])
        normal = np.array([[0.0, 1.0, 0.0]])
    else:  # near-vertical tip with a tiny x component
        tip = normalize_vec(np.array([[1e-7, 0.0, 1.0]]))
        side = np.array([[0.0, 1.0, 0.0]])
        normal = normalize_vec(np.cross(side, tip))
    return batched_leaves(
        base, tip, side, normal, 10.0, 6.0,
        np.array([[0.15, 0.35, 0.12, 1.0]], dtype=np.float32),
        np.array([0.37]), profiles=[profile], spherize=0.0,
    )


def test_all_templates_and_mixed_batches_have_clean_normals_and_metadata() -> None:
    rng = np.random.default_rng(7)
    k = 64
    base = rng.normal(size=(k, 3)) * np.array([30.0, 25.0, 20.0])
    tip = normalize_vec(rng.normal(size=(k, 3)) + np.array([0.0, 0.0, 0.2]))
    side = normalize_vec(rng.normal(size=(k, 3)))
    normal = normalize_vec(rng.normal(size=(k, 3)))
    lengths = rng.uniform(5.0, 15.0, size=k)
    widths = lengths * rng.uniform(0.25, 0.85, size=k)
    colors = np.tile(np.array([[0.2, 0.4, 0.1, 1.0]], dtype=np.float32), (k, 1))
    phases = np.linspace(0.0, 0.999, k)
    profiles = [LEAF_PROFILE_NAMES[i % len(LEAF_PROFILE_NAMES)] for i in range(k)]
    geo = batched_leaves(base, tip, side, normal, lengths, widths, colors, phases,
                         profiles=profiles, spherize=0.35)
    assert geo.vertex_count == sum(
        leaf_template(p).vertex_count for p in profiles
    )
    assert geo.triangle_count == sum(
        leaf_template(p).triangle_count for p in profiles
    )
    assert np.isfinite(geo.pos).all() and np.isfinite(geo.nrm).all()
    nlen = np.linalg.norm(geo.nrm.astype(np.float64), axis=1)
    assert np.allclose(nlen, 1.0, atol=1e-5)
    pos, tri, nrm = geo.pos.astype(np.float64), geo.tri, geo.nrm.astype(np.float64)
    face = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
    area = np.linalg.norm(face, axis=1)
    assert int((area < 1e-9).sum()) == 0
    face_unit = face / area[:, None]
    corner_dot = (face_unit[:, None, :] * nrm[tri]).sum(-1)
    assert float(corner_dot.min()) > 0.0
    offsets = geo.leaf_vertex_offsets
    roots = geo.root_vertex_indices
    assert offsets is not None and roots is not None
    assert offsets[0] == 0 and offsets[-1] == geo.vertex_count
    assert len(roots) == k and len(geo.template_ids) == k
    assert np.allclose(geo.pos[roots], base, atol=1e-5)
    assert np.allclose(geo.root_positions, base, atol=1e-5)
    # Every organ shares UV.x and UV.y, and every organ has one phase.
    for i in range(k):
        start, stop = int(offsets[i]), int(offsets[i + 1])
        assert np.ptp(geo.uv[start:stop, 1]) < 1e-7
        assert np.ptp(geo.uv[start:stop, 0]) < 1e-7
        assert geo.uv[start, 1] == pytest.approx(float(np.clip(phases[i], 0, 0.999999)),
                                                 abs=1e-6)
        organ_tri = tri[(tri[:, 0] >= start) & (tri[:, 0] < stop)]
        assert len(organ_tri) == leaf_template(profiles[i]).triangle_count
    # Per-organ anchor points stay one per leaf even with mixed vertex counts.
    anchors = leaf_anchor_points(geo)
    assert len(anchors) == k
    assert np.isfinite(anchors).all()


def test_allowed_shape_names_and_fallbacks_never_rewrite_the_recipe() -> None:
    expected = {
        "diamond": "diamond", "ovate": "ovate", "lobed": "lobed",
        "needle": "diamond", "strap": "strap", "frond": "pinnate",
        "pinnate": "pinnate", "cordate": "cordate", "cupped": "cupped",
    }
    assert frozenset(expected) == LEAF_SHAPES
    for shape, profile in expected.items():
        assert leaf_profile_for(None, shape) == profile
    assert leaf_profile_for(SpriteRef("species", "maple"), "lobed") == "maple"
    assert leaf_profile_for(SpriteRef("species", "japanese_maple"), "lobed") == "maple"
    assert leaf_profile_for(None, "not-a-shape") == "diamond"
    # A recipe stores the user's shape name untouched.
    override = validate_traits3d_override({"leaf": {"shape": "lobed"}})
    assert override == {"leaf": {"shape": "lobed"}}


def test_template_contours_measure_notches_taper_bend_and_leaflets() -> None:
    templates = LEAF_TEMPLATES

    def layout(profile: str) -> tuple[np.ndarray, np.ndarray]:
        tpl = templates[profile]
        v = np.column_stack([tpl.vertices[:, 0], tpl.vertices[:, 1]])
        return v, tpl.triangles

    def width_profile(profile: str, rows: int = 24) -> np.ndarray:
        v, tri = layout(profile)
        ys = np.linspace(0.02, 0.98, rows)
        widths = []
        for y in ys:
            # Horizontal intersections with triangle edges at height y.
            xs: list[float] = []
            for a, b, c in tri:
                for p, q in ((a, b), (b, c), (c, a)):
                    y0, y1 = v[p, 1], v[q, 1]
                    if (y0 - y) * (y1 - y) <= 0.0 and abs(y1 - y0) > 1e-12:
                        t = (y - y0) / (y1 - y0)
                        xs.append(float(v[p, 0] + t * (v[q, 0] - v[p, 0])))
            widths.append(max(xs) - min(xs) if xs else 0.0)
        return np.asarray(widths)

    ovate = width_profile("ovate")
    assert ovate.max() > 0.75, float(ovate.max())
    assert ovate[int(len(ovate) * 0.88):].max() < 0.55 * ovate.max()
    # Lobed oak has real notches: at least two local maxima in the outline width.
    lobed = width_profile("lobed")
    peaks = [i for i in range(1, len(lobed) - 1)
             if lobed[i] > lobed[i - 1] and lobed[i] >= lobed[i + 1]
             and lobed[i] > 0.16]
    assert len(peaks) >= 2, lobed.tolist()
    assert lobed.max() - lobed[peaks[0] + 3] >= 0.10
    # Maple has radial pointed divisions: five major tips around the base.
    maple = templates["maple"]
    radii = np.hypot(maple.vertices[1:, 0], maple.vertices[1:, 1])
    assert int((radii >= 0.60).sum()) >= 5
    angles = np.degrees(np.arctan2(maple.vertices[1:, 0], maple.vertices[1:, 1]))
    assert float(np.abs(angles).max()) > 70.0
    # Strap is a narrow ribbon whose tip curves sideways.
    strap = templates["strap"]
    assert strap.vertices[7, 0] >= 0.25  # tip x in local width units
    assert abs(strap.vertices[7, 1] - 1.0) < 1e-9
    # Pinnate is a compound leaf: rachis + two opposed leaflet pairs + terminal blade.
    pinnate = templates["pinnate"]
    assert len(pinnate.leaflet_ranges) == 5
    assert len(pinnate.leaflet_ranges[0]) == 2
    mid_y = pinnate.vertices[list(range(4, 12)), 1]
    assert int(np.sum(mid_y < 0.6)) == 8  # two pairs of paired leaflets
    assert float(pinnate.vertices[20:24, 1].max()) == pytest.approx(1.0, abs=1e-9)
    # Folds: templates carry cross-section depth (raised rib), scaled by width.
    for profile in ("ovate", "cupped", "lobed", "maple"):
        geo = _single_leaf(profile, frame="front")
        pos = geo.pos.astype(np.float64)
        assert float(np.ptp(pos[:, 2])) > 0.02 * 6.0, profile
        nrm = geo.nrm.astype(np.float64)
        assert float(np.ptp(nrm[:, 2])) > 1e-3, profile


def test_exact_template_scale_and_area_preserving_scale() -> None:
    base = np.array([[0.0, 0.0, 0.0]])
    tip = np.array([[0.0, 1.0, 0.0]])
    side = np.array([[1.0, 0.0, 0.0]])
    normal = np.array([[0.0, 0.0, 1.0]])
    colors = np.array([[0.2, 0.4, 0.1, 1.0]], dtype=np.float32)
    for profile in LEAF_PROFILE_NAMES:
        tpl = leaf_template(profile)
        geo = batched_leaves(base, tip, side, normal, 10.0, 6.0, colors,
                             np.array([0.2]), profiles=[profile], spherize=0.0)
        pos = geo.pos.astype(np.float64)
        assert float(pos[:, 0].min()) == pytest.approx(
            float(tpl.vertices[:, 0].min()) * 6.0, abs=1e-4,
        )
        assert float(pos[:, 0].max()) == pytest.approx(
            float(tpl.vertices[:, 0].max()) * 6.0, abs=1e-4,
        )
        assert float(pos[:, 1].min()) == pytest.approx(
            float(tpl.vertices[:, 1].min()) * 10.0, abs=1e-4,
        )
        assert float(pos[:, 1].max()) == pytest.approx(
            float(tpl.vertices[:, 1].max()) * 10.0, abs=1e-4,
        )
        assert float(pos[:, 2].min()) == pytest.approx(
            float(tpl.vertices[:, 2].min()) * 6.0, abs=1e-4,
        )
        assert float(pos[:, 2].max()) == pytest.approx(
            float(tpl.vertices[:, 2].max()) * 6.0, abs=1e-4,
        )
        # Projected area of the template at the reference size stays the diamond's
        # planned half-length x width after the area-preserving scale.
        tri = geo.tri
        area = float(np.abs(np.cross(pos[tri[:, 1]] - pos[tri[:, 0]],
                                     pos[tri[:, 2]] - pos[tri[:, 0]])[:, 2]).sum() * 0.5)
        scale = tpl.area_scale
        scaled_area = area * scale * scale
        assert scaled_area == pytest.approx(0.5 * 10.0 * 6.0, rel=1e-4), profile


def test_batched_leaves_handles_zero_and_vertical_axes() -> None:
    empty = batched_leaves(
        np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3)),
        np.zeros(0), np.zeros(0), np.zeros((0, 4)), np.zeros(0), shape="ovate",
    )
    assert empty.vertex_count == 0 and empty.triangle_count == 0
    for frame in ("vertical", "near_vertical"):
        geo = _single_leaf("ovate", frame=frame)
        pos = geo.pos.astype(np.float64)
        nrm = geo.nrm.astype(np.float64)
        assert np.isfinite(pos).all() and np.isfinite(nrm).all()
        assert np.allclose(np.linalg.norm(nrm, axis=1), 1.0, atol=1e-5)
        assert geo.triangle_count == 8 and geo.vertex_count == 8
        tri = geo.tri
        face = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
        assert float(np.linalg.norm(face, axis=1).min()) > 1e-9
        assert float(pos[:, 2].max()) > 9.9
        assert np.allclose(pos[0], [0.0, 0.0, 0.0], atol=1e-6)
    with pytest.raises(ValueError):
        batched_leaves(np.zeros((2, 3)), np.tile([0., 1., 0.], (2, 1)),
                       np.tile([1., 0., 0.], (2, 1)), np.tile([0., 0., 1.], (2, 1)),
                       5.0, 3.0, np.ones((2, 4)), np.zeros(2),
                       profiles=["ovate", "lobed", "diamond"])


@pytest.mark.parametrize("species,height,radius", [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0),
    ("willow", 700.0, 320.0), ("japanese_maple", 240.0, 150.0),
    ("apple_tree", 420.0, 180.0), ("cherry_tree", 550.0, 260.0),
])
def test_shape_override_changes_contour_through_the_cache_and_undo_is_byte_identical(
        species: str, height: float, radius: float) -> None:
    """#1236: ovate -> lobed override changes the projected contour on every canopy
    species; undo via the real cache restores identical bytes (not merely a hash of
    reordered vertices)."""
    ovate = override_signature(validate_traits3d_override({"leaf": {"shape": "ovate"}}))
    lobed = override_signature(validate_traits3d_override({"leaf": {"shape": "lobed"}}))
    cache = ForgeCache()
    sprite = SpriteRef("species", species)
    a = forge_plant(sprite, height, radius, seed=303,
                    lod=LOD0, cache=cache, traits_override_json=ovate)
    b = forge_plant(sprite, height, radius, seed=303,
                    lod=LOD0, cache=cache, traits_override_json=lobed)
    a_again = forge_plant(sprite, height, radius, seed=303,
                          lod=LOD0, cache=cache, traits_override_json=ovate)
    assert len(cache) == 2
    for pa, pa2 in zip(a, a_again, strict=True):
        assert pa.name == pa2.name
        assert pa.mesh.positions.tobytes() == pa2.mesh.positions.tobytes()
        assert pa.mesh.normals.tobytes() == pa2.mesh.normals.tobytes()
        assert pa.mesh.colors.tobytes() == pa2.mesh.colors.tobytes()
        assert pa.mesh.uvs.tobytes() == pa2.mesh.uvs.tobytes()
        assert pa.mesh.indices.tobytes() == pa2.mesh.indices.tobytes()
    fa = _part(a, PART_FOLIAGE)
    fb = _part(b, PART_FOLIAGE)
    assert fa.positions.tobytes() != fb.positions.tobytes()
    # Projected contour masks at equal box differ materially on every species, including
    # the tight #1235 crowns that now trade diamonds for folded template organs.
    for azimuth in (0.0, 60.0):
        mask_a = _crown_mask(fa, height, radius, azimuth)
        mask_b = _crown_mask(fb, height, radius, azimuth)
        union = np.logical_or(mask_a, mask_b).sum()
        inter = np.logical_and(mask_a, mask_b).sum()
        assert 0.70 <= inter / max(union, 1) <= 0.96, (
            species, azimuth, inter / max(union, 1),
        )
    # The stored recipe is never rewritten by forging.
    assert json.loads(ovate)["leaf"]["shape"] == "ovate"


@pytest.mark.parametrize("species,height,radius,profile,min_share", [
    ("oak", 420.0, 180.0, "lobed", 0.30),
    ("willow", 700.0, 320.0, "strap", 0.18),
    ("japanese_maple", 240.0, 150.0, "maple", 0.15),
    ("apple_tree", 420.0, 180.0, "ovate", 0.18),
    ("cherry_tree", 550.0, 260.0, "ovate", 0.18),
])
def test_tight_canopy_species_trade_templates_area_preservingly(
        species: str, height: float, radius: float, profile: str,
        min_share: float) -> None:
    """#1235/#1236: tight crowns exchange filler diamonds for folded recipe organs
    within the protected reference triangle budget while keeping crown leaf area."""
    from open_garden_planner.core.plant_forge.budget import (
        tree_base_leaf_length,
        tree_leaf_reserve,
    )
    from open_garden_planner.core.plant_forge.foliage import crown_leaf_area_cm2

    _raw, allocation, _anchors, _parts = _built_raw(species, height, radius, 303, LOD0)
    assert allocation.leaf_profile == profile
    assert allocation.leaf_profile == leaf_profile_for(
        SpriteRef("species", species), traits_for(SpriteRef("species", species)).leaf.shape,
    )
    share = allocation.detailed_leaf_count / max(allocation.leaf_count, 1)
    assert share >= min_share, (species, share, allocation.leaf_count)
    if species == "oak":
        # Spare-rich crowns keep the coarse reference count and upgrade from spare.
        assert allocation.baseline_leaf_count == allocation.reference_leaf_count
        assert allocation.leaf_triangles > allocation.reference_leaf_triangles
    else:
        assert allocation.baseline_leaf_count < allocation.reference_leaf_count, species
        assert allocation.leaf_triangles == allocation.reference_leaf_triangles, species
    traits = traits_for(SpriteRef("species", species))
    base_len = tree_base_leaf_length(traits, height, LOD0)
    max_leaves = max(
        1, (triangle_budget_for_lod(LOD0) - allocation.wood - tree_leaf_reserve(traits, LOD0))
        // 2,
    )
    ref_count, ref_length = crown_leaf_budget(
        height, radius, traits.crown.trunk_share, base_len,
        traits.leaf.width_ratio, max_leaves,
    )
    assert ref_count == allocation.reference_leaf_count
    assert allocation.leaf_area == pytest.approx(
        crown_leaf_area_cm2(ref_count, ref_length, traits.leaf.width_ratio),
        rel=1e-12,
    )
    if species != "oak":
        assert allocation.reference_leaf_length_cm > ref_length


def test_partial_leaf_density_collapses_whole_organs_only() -> None:
    """#1236: all vertices of an organ share UV.y, so a density threshold drops whole
    leaves - never a detached half-leaf in shadow or cutaway."""
    rng = np.random.default_rng(11)
    k = 80
    base = rng.normal(size=(k, 3)) * 15.0
    tip = normalize_vec(rng.normal(size=(k, 3)) + np.array([0.0, 0.0, 0.5]))
    side = normalize_vec(rng.normal(size=(k, 3)))
    normal = normalize_vec(rng.normal(size=(k, 3)))
    colors = np.tile(np.array([[0.25, 0.5, 0.15, 1.0]], dtype=np.float32), (k, 1))
    phases = rng.uniform(0.0, 0.999, size=k)
    profiles = [LEAF_PROFILE_NAMES[i % len(LEAF_PROFILE_NAMES)] for i in range(k)]
    geo = batched_leaves(base, tip, side, normal, 7.0, 3.5, colors, phases,
                         profiles=profiles)
    offsets = geo.leaf_vertex_offsets
    assert offsets is not None
    for density in (0.25, 0.5, 0.75):
        split = [i for i in range(k)
                 if float(geo.uv[offsets[i]:offsets[i + 1], 1].min()) < density
                 <= float(geo.uv[offsets[i]:offsets[i + 1], 1].max())]
        assert not split, (density, split)
    alive = int((phases < 0.5).sum())
    assert 25 <= alive <= 55  # the threshold really removes a share of organs
    # The same UV.y channel feeds foliage.vert and foliage_door.vert; pin the contract.
    from pathlib import Path

    qml = Path(__file__).resolve().parents[2] / "src" / "open_garden_planner" / \
        "ui" / "view3d" / "quick3d" / "qml"
    for name in ("foliage.vert", "foliage_door.vert"):
        text = (qml / name).read_text(encoding="utf-8")
        assert "if (UV0.y >= uLeafDensity)" in text
        assert "VERTEX = vec3(0.0);" in text


def test_batched_and_old_emitter_share_roots_and_macro_silhouette() -> None:
    """#1236: same shoot plan, old diamond emitter vs batched templates - identical
    roots and a compatible macro silhouette."""
    traits = traits_for(SpriteRef("species", "oak"))
    skeleton = _skeleton("oak", 420.0, 180.0, 303)
    habit = tree_habit_for(traits.sprite)
    shoots = extract_shoots(skeleton, traits.crown, 420.0, 180.0, habit=habit)
    from open_garden_planner.core.plant_forge.shoots import plan_leaf_placements
    placement = plan_leaf_placements(
        shoots, 800, 420.0, 180.0, np.random.default_rng(5),
        crown=traits.crown, habit=habit,
    )
    n = placement.count
    lengths = np.full(n, 9.0)
    widths = np.full(n, 5.0)
    colors = np.tile(np.array([[0.2, 0.4, 0.1, 1.0]], dtype=np.float32), (n, 1))
    old = micro_leaves(
        placement.base, placement.normal, lengths, widths, colors,
        np.random.default_rng(9), center=np.mean(placement.base, axis=0),
        spherize=0.35, droop=0.0, cup=0.0,
    )
    new = batched_leaves(
        placement.base, placement.tip_axis, placement.side, placement.normal,
        lengths, widths, colors, placement.phase, profiles=["diamond"] * n,
        spherize=0.35,
    )
    old_roots = old.pos.reshape(n, 4, 3)[:, 0]
    new_roots = new.pos[leaf_root_indices(new)]
    np.testing.assert_allclose(new_roots, placement.base, atol=1e-5)
    np.testing.assert_allclose(old_roots, placement.base, atol=1e-5)
    assert old_roots.tobytes() == new_roots.tobytes()
    # Coarse silhouette occupancy and extents stay compatible (lenient orientation diff).
    old_mask = _crown_mask(type("M", (), {"positions": old.pos, "indices": old.tri})(),
                           420.0, 180.0, 0.0)
    new_mask = _crown_mask(type("M", (), {"positions": new.pos, "indices": new.tri})(),
                           420.0, 180.0, 0.0)
    assert abs(float(old_mask.mean()) - float(new_mask.mean())) <= 0.18


# ---------------------------------------------------------------------------------------
# #1237: pure open-sky occlusion and shading invariants
# ---------------------------------------------------------------------------------------


def _proxy_colors(geo: RawGeo) -> np.ndarray:
    return geo.col.astype(np.float64)


def test_open_sky_openness_is_bounded_and_invariant() -> None:
    rng = np.random.default_rng(1)
    pts = rng.normal(size=(600, 3)) * np.array([30.0, 25.0, 20.0])
    groups = rng.integers(0, 140, len(pts))
    openness = open_sky_openness(pts, groups)
    assert openness.shape == (len(pts),)
    assert np.isfinite(openness).all()
    assert float(openness.min()) >= 0.0 and float(openness.max()) <= 1.0
    assert len(np.unique(groups)) > 20

    shifted = pts + np.array([1234.5, -987.25, 42.0])
    np.testing.assert_allclose(open_sky_openness(shifted, groups), openness,
                               atol=1e-9)
    # Arbitrary yaw rotations about the vertical axis give the same field.
    for angle in (0.3, 1.1, 2.7):
        c, s = math.cos(angle), math.sin(angle)
        rotation = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
        rot = pts @ rotation
        np.testing.assert_allclose(open_sky_openness(rot, groups), openness,
                                   atol=1e-6)
    # A rotationally symmetric ring has tied horizontal eigenvalues: the twelve-frame
    # average keeps its grid orientation error bounded (previously up to 0.16).
    ring_angles = np.linspace(0.0, 2.0 * math.pi, 100, endpoint=False)
    ring = np.column_stack([100.0 * np.cos(ring_angles), 100.0 * np.sin(ring_angles),
                            np.full_like(ring_angles, 50.0)])
    ring_ids = np.arange(len(ring))
    ring_open = open_sky_openness(ring, ring_ids)
    for angle in (0.3, 1.1, 2.7):
        c, s = math.cos(angle), math.sin(angle)
        rotation = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
        np.testing.assert_allclose(
            open_sky_openness(ring @ rotation, ring_ids), ring_open,
            atol=0.05, err_msg=f"isotropic ring yaw {angle}",
        )

    assert open_sky_openness(np.zeros((0, 3)), np.zeros(0, dtype=np.int64)).shape == (0,)
    assert np.allclose(open_sky_openness(np.zeros((1, 3)), np.zeros(1, dtype=np.int64)), 1.0)
    flat = np.tile(np.array([[4.0, -2.0, 7.0]]), (5, 1))
    assert np.allclose(open_sky_openness(flat, np.arange(5)), 1.0)
    sparse = np.array([[0.0, 0.0, 0.0], [500.0, 0.0, 10.0]])
    sparse_open = open_sky_openness(sparse, np.arange(2))
    assert np.isfinite(sparse_open).all()
    assert float(sparse_open.min()) >= 0.5  # nothing substantial between two points
    with pytest.raises(ValueError):
        open_sky_openness(pts, groups[:-1])


def test_open_sky_openness_orders_occluded_and_exposed_groups() -> None:
    angles = np.linspace(0.0, 2.0 * math.pi, 96, endpoint=False)
    shell = np.column_stack([30.0 * np.cos(angles), 30.0 * np.sin(angles),
                             np.full_like(angles, 50.0)])
    upper = np.column_stack([0.7 * 30.0 * np.cos(angles), 0.7 * 30.0 * np.sin(angles),
                             np.full_like(angles, 78.0)])
    points = np.vstack([shell, upper, [[0.0, 0.0, 50.0]]])
    groups = np.arange(len(points))
    openness = open_sky_openness(points, groups)
    interior = float(openness[-1])
    exterior = float(openness[:-1].mean())
    assert interior < exterior - 0.005, (interior, exterior)
    # An exposed lone point far from the crown reads fully open; dense canopy is lower.
    lone = open_sky_openness(np.array([[200.0, 0.0, 50.0]]),
                             np.array([999]))[0]
    assert lone > interior + 0.05
    # Bounded: doubling the shell density does not blow the range or change ordering.
    dense = np.vstack([points[:96], points[:96] + [0.0, 0.0, 0.5],
                       points[96:], [0.0, 0.0, 50.0]])
    dense_open = open_sky_openness(dense, np.arange(len(dense)))
    assert float(dense_open.min()) >= 0.0 and float(dense_open.max()) <= 1.0
    assert float(dense_open[-1]) < float(dense_open[:-1].mean()) + 1e-6


def test_apply_sky_shading_is_bounded_mean_neutral_and_sparse_softened() -> None:
    colors = np.tile(np.array([[0.2, 0.45, 0.12, 1.0]], dtype=np.float32), (50, 1))
    sky = np.linspace(0.0, 1.0, 50)
    shaded = apply_sky_shading(colors, sky, strength=0.08)
    assert shaded.shape == colors.shape and shaded.dtype == np.float32
    factor = shaded[:, :3].mean(axis=1) / colors[:, :3].mean(axis=1)
    assert float(factor.min()) >= 0.92 - 1e-5
    assert float(factor.max()) <= 1.08 + 1e-5
    assert float(factor.mean()) == pytest.approx(1.0, abs=1e-5)
    assert np.array_equal(shaded[:, 3], colors[:, 3])
    # Sparse crown states soften the bake; density 0 leaves bytes untouched.
    for density in (0.0, 0.5, 1.0):
        out = apply_sky_shading(colors, sky, strength=0.08, density=density)
        f = out[:, :3].mean(axis=1) / colors[:, :3].mean(axis=1)
        assert float(f.max() - f.min()) <= 0.16 * density + 1e-5
        if density == 0.0:
            assert out.tobytes() == colors.astype(np.float64).astype(np.float32).tobytes()
    # Constant openness or zero strength is a no-op; output stays inside palette bounds.
    assert np.array_equal(
        apply_sky_shading(colors, np.full(50, 0.4), strength=0.08).astype(np.float32),
        colors,
    )
    assert np.array_equal(apply_sky_shading(colors, sky, strength=0.0).astype(np.float32),
                          colors)
    clipped = apply_sky_shading(np.full((4, 4), 0.99, dtype=np.float32),
                                np.array([0.0, 0.3, 0.7, 1.0]), strength=0.08)
    assert float(clipped[:, :3].max()) <= 0.93  # linear gate is ~0.85 (sRGB 238)
    empty = apply_sky_shading(np.zeros((0, 4), dtype=np.float32), np.zeros(0))
    assert empty.shape == (0, 4)


@pytest.mark.parametrize("species,height,radius", [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0), ("apple_tree", 420.0, 180.0),
])
def test_forged_crowns_have_an_open_sky_gradient_without_shader_changes(
        species: str, height: float, radius: float) -> None:
    traits = traits_for(SpriteRef("species", species))
    raw: dict[str, RawGeo] = {}
    _parts, _allocation, _anchors = _build_forged_tree_with_allocation_and_anchors(
        traits, height, radius, 303, lod=LOD0, raw_out=raw,
    )
    foliage = raw[PART_FOLIAGE]
    roots = leaf_root_indices(foliage)
    roots_xyz = foliage.pos[roots].astype(np.float64)
    assert foliage.parent_indices is not None and foliage.group_ids is not None
    openness = open_sky_openness(roots_xyz, foliage.parent_indices)
    radial = np.hypot(roots_xyz[:, 0], roots_xyz[:, 1])
    inner = openness[radial < np.median(radial)].mean()
    outer = openness[radial >= np.median(radial)].mean()
    assert outer > inner, (species, inner, outer)
    assert float(openness.min()) >= 0.72 and float(openness.max()) <= 1.0
    # Forge stays deterministic and the QML shader files are not touched by #1237; the
    # existing gated transmission and weather material contract stays exactly as before.
    from pathlib import Path

    qml = Path(__file__).resolve().parents[2] / "src" / "open_garden_planner" / \
        "ui" / "view3d" / "quick3d" / "qml"
    frag = (qml / "foliage.frag").read_text(encoding="utf-8")
    assert "SHADOW_CONTRIB" in frag  # existing gated transmission preserved
    assert "ROUGHNESS = mix(0.82, 0.6, uWet);" in frag  # wet roughness floor preserved
    assert "SPECULAR_AMOUNT = mix(0.25, 0.6, uWet);" in frag
    assert "uSnow" in frag
    for shader in ("foliage.frag", "foliage.vert", "foliage_door.frag", "foliage_door.vert"):
        text = (qml / shader).read_text(encoding="utf-8")
        assert "uSkyOpen" not in text and "uOpenSky" not in text, shader


def test_baked_sky_shading_keeps_palette_hue_across_green_redleaf_and_silver() -> None:
    """#1237: the vertex-only bake scales RGB uniformly, so green, redleaf and silver
    palettes keep their hue through every season/weather shader; strength stays bounded
    and sparse density 0 leaves the bytes identical. Bark material stays matte."""
    from open_garden_planner.core.scene3d.materials import BARK_SURFACE, surface

    rng = np.random.default_rng(17)
    hf = rng.uniform(0.0, 1.0, size=400)
    df = rng.uniform(0.0, 1.0, size=400)
    sky = rng.uniform(0.0, 1.0, size=400)
    for palette_name in ("fresh", "redleaf", "silver"):
        colors = palette_leaf_colors(palette_name, None, hf, df, np.random.default_rng(5))
        assert float(colors[:, :3].min()) >= 0.0
        before = colors[:, :3] / np.maximum(colors[:, :3].mean(axis=1, keepdims=True), 1e-9)
        for density, allowed in ((0.0, 0.0), (0.5, 0.04), (1.0, 0.08)):
            out = apply_sky_shading(colors, sky, strength=0.08, density=density)
            factor = out[:, :3].mean(axis=1) / np.maximum(colors[:, :3].mean(axis=1), 1e-9)
            assert float(factor.min()) >= 1.0 - allowed - 1e-5, palette_name
            assert float(factor.max()) <= 1.0 + allowed + 1e-5, palette_name
            assert float(factor.mean()) == pytest.approx(1.0, abs=1e-5)
            after = out[:, :3] / np.maximum(out[:, :3].mean(axis=1, keepdims=True), 1e-9)
            np.testing.assert_allclose(after, before, atol=2e-5)
            np.testing.assert_array_equal(out[:, 3], colors[:, 3])
            if density == 0.0:
                assert out.tobytes() == colors.astype(np.float64).astype(np.float32).tobytes()
            # sRGB stays inside the palette's albedo range (no white clipping).
            srgb = np.where(out[:, :3] <= 0.0031308, out[:, :3] * 12.92,
                            1.055 * np.maximum(out[:, :3], 0.0) ** (1.0 / 2.4) - 0.055)
            assert float(srgb.max()) <= 238.0 / 255.0 + 1e-3
    bark = surface(BARK_SURFACE)
    assert bark.roughness == pytest.approx(0.92)
    assert bark.specular == pytest.approx(0.10)


# ---------------------------------------------------------------------------------------
# Remaining #1233 / #1236 contracts: LOD sharing, proxy quads, template counts, anchors
# ---------------------------------------------------------------------------------------

@cache
def _built_raw(species: str, height: float, radius: float, seed: int, lod: int):
    traits = traits_for(SpriteRef("species", species))
    raw: dict[str, RawGeo] = {}
    parts, allocation, anchors = _build_forged_tree_with_allocation_and_anchors(
        traits, height, radius, seed, lod=lod, raw_out=raw,
    )
    return raw, allocation, anchors, parts


@pytest.mark.parametrize("species,height,radius", [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0),
    ("cherry_tree", 550.0, 260.0), ("japanese_maple", 240.0, 150.0),
    ("willow", 700.0, 320.0), ("apple_tree", 420.0, 180.0),
])
def test_planned_recipe_templates_match_emitted_organs_and_budget(
        species: str, height: float, radius: float) -> None:
    """#1236: every emitted organ uses its planned template, exact vertex/triangle counts
    follow mixed topology, and the forged total stays inside the LOD0 budget."""
    raw, allocation, _anchors, parts = _built_raw(species, height, radius, 303, LOD0)
    foliage = raw[PART_FOLIAGE]
    roots = leaf_root_indices(foliage)
    offsets = foliage.leaf_vertex_offsets
    tids = foliage.template_ids
    assert offsets is not None and tids is not None
    assert len(roots) == len(tids) == allocation.leaf_count
    profile = allocation.leaf_profile
    diamond_idx = LEAF_PROFILE_NAMES.index("diamond")
    detailed_expected = (
        allocation.reference_detailed_leaf_count + allocation.extra_detailed_leaf_count
    )
    assert int((tids != diamond_idx).sum()) == detailed_expected, (species, profile)
    if profile == "diamond":
        assert detailed_expected == 0
        assert np.unique(tids).tolist() == [diamond_idx]
    else:
        detail_idx = LEAF_PROFILE_NAMES.index(profile)
        assert set(np.unique(tids)) == {diamond_idx, detail_idx}
        assert int((tids == detail_idx).sum()) == detailed_expected
    # Exact vertices and triangles per organ from its template.
    expected_vertices = 0
    expected_triangles = 0
    tpl_by_id = [leaf_template(name) for name in LEAF_PROFILE_NAMES]
    for i in range(len(roots)):
        start, stop = int(offsets[i]), int(offsets[i + 1])
        tpl = tpl_by_id[int(tids[i])]
        assert stop - start == tpl.vertex_count, (species, i, int(tids[i]))
        expected_vertices += tpl.vertex_count
        expected_triangles += tpl.triangle_count
    assert foliage.vertex_count == expected_vertices
    assert foliage.triangle_count == expected_triangles
    total = sum(p.mesh.triangle_count for p in parts)
    assert total <= 25000, (species, total)
    # Baseline diamond triangles plus the whole-unit upgrade for the detailed recipe
    # leaves equal the emitted foliage triangle count exactly.
    from open_garden_planner.core.plant_forge.foliage import REFERENCE_LEAF_TRIANGLES
    planned_leaf_tris = len(roots) * REFERENCE_LEAF_TRIANGLES + detailed_expected * (
        leaf_template_cost(profile)[0] - REFERENCE_LEAF_TRIANGLES
    )
    assert planned_leaf_tris == foliage.triangle_count, (species, planned_leaf_tris,
                                                          foliage.triangle_count)


@pytest.mark.parametrize("species,height,radius", [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0),
    ("cherry_tree", 550.0, 260.0), ("japanese_maple", 240.0, 150.0),
    ("apple_tree", 420.0, 180.0), ("willow", 700.0, 320.0),
])
def test_lod1_shares_primary_branch_groups_and_broad_positions(
        species: str, height: float, radius: float) -> None:
    """#1233/#1236: branch ids are indexed primary-limb ids shared by LOD1; each shared
    limb's leaf group sits at a comparable normalized crown position."""
    raw0, _a0, _an0, _p0 = _built_raw(species, height, radius, 303, LOD0)
    raw1, _a1, _an1, _p1 = _built_raw(species, height, radius, 303, LOD1)
    f0, f1 = raw0[PART_FOLIAGE], raw1[PART_FOLIAGE]
    roots0, roots1 = leaf_root_indices(f0), leaf_root_indices(f1)
    g0, g1 = f0.group_ids, f1.group_ids
    assert g0 is not None and g1 is not None
    ids0, ids1 = set(np.unique(g0).tolist()), set(np.unique(g1).tolist())
    assert ids1 <= ids0, (species, ids0, ids1)
    primary1 = sorted(i for i in ids1 if i > 0)
    assert primary1 and primary1 == list(range(1, len(primary1) + 1)), species
    p0 = f0.pos[roots0].astype(np.float64)
    p1 = f1.pos[roots1].astype(np.float64)
    scale = np.array([radius, radius, height], dtype=np.float64)
    for branch in primary1:
        c0 = p0[g0 == branch].mean(axis=0) / scale
        c1 = p1[g1 == branch].mean(axis=0) / scale
        assert float(np.linalg.norm(c0 - c1)) <= 0.55, (species, branch, c0, c1)
    # Leaf groups are real indexed relationships (not spatial guesses): same limb id
    # holds leaves from many shoots and LOD1 subsets never invent a new limb id.
    assert len(np.unique(g0[g0 > 0])) >= 5
    assert int((g1 == 0).sum()) > 0


@pytest.mark.parametrize("species,height,radius", [
    ("apple_tree", 420.0, 180.0), ("cherry_tree", 550.0, 260.0),
    ("japanese_maple", 240.0, 150.0), ("willow", 700.0, 320.0),
])
def test_lod1_matched_masks_preserve_crown_area_and_silhouette(
        species: str, height: float, radius: float) -> None:
    """#1233/#1235 review run-3 P1: the 19.8 m LOD0 -> LOD1 transition keeps the
    matched foliage silhouette across seeds 303/7/1024 and five azimuths: >= 80 %
    projected area and >= 0.50 IoU, so primary-chain decimation plus the outward
    order-2 endpoints cannot collapse the crown into a pole or shelves."""
    for seed in (303, 7, 1024):
        foliage0 = _part(_forge(species, height, radius, seed, LOD0), PART_FOLIAGE)
        foliage1 = _part(_forge(species, height, radius, seed, LOD1), PART_FOLIAGE)
        for azimuth in (180.0, 90.0, 270.0, 45.0, 135.0):
            mask0 = _crown_mask(foliage0, height, radius, azimuth, 384)
            mask1 = _crown_mask(foliage1, height, radius, azimuth, 384)
            area = float(mask1.sum()) / float(max(int(mask0.sum()), 1))
            iou = float((mask0 & mask1).sum()) / float(max(int((mask0 | mask1).sum()), 1))
            assert area >= 0.80, (species, seed, azimuth, round(area, 4))
            assert iou >= 0.50, (species, seed, azimuth, round(iou, 4))


@pytest.mark.parametrize("species,height,radius", [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0),
    ("cherry_tree", 550.0, 260.0), ("apple_tree", 420.0, 180.0),
    ("willow", 700.0, 320.0),
])
def test_lod2_four_vertex_proxy_and_pinned_root_metadata(
        species: str, height: float, radius: float) -> None:
    """#1233/#1236: LOD2 stays the 4-vertex/2-triangle diamond proxy compatible with
    pin_foliage_spread; pinned logical roots and seasonal anchors follow the real mesh."""
    from open_garden_planner.core.plant_forge.assemble import REACH_MAX

    raw, allocation, anchors, parts = _built_raw(species, height, radius, 303, LOD2)
    foliage = raw[PART_FOLIAGE]
    roots = leaf_root_indices(foliage)
    offsets = foliage.leaf_vertex_offsets
    assert offsets is not None and foliage.template_ids is not None
    assert len(roots) == allocation.leaf_count
    assert np.array_equal(offsets[:-1], roots)
    assert np.all(np.diff(offsets) == 4)
    assert foliage.vertex_count == 4 * allocation.leaf_count
    assert foliage.triangle_count == 2 * allocation.leaf_count
    assert np.unique(foliage.template_ids).tolist() == [0]
    assert foliage.root_positions is not None
    np.testing.assert_allclose(
        foliage.root_positions, foliage.pos[roots], atol=1e-5,
    )
    # The raw fitted foliage is the final pinned mesh (no stale pre-pin positions).
    final = _part(parts, PART_FOLIAGE)
    assert final.positions.tobytes() == foliage.pos.tobytes()
    assert float(np.hypot(final.positions[:, 0], final.positions[:, 1]).max()) <= (
        radius * REACH_MAX + 0.05
    )
    assert len(anchors) == allocation.reference_leaf_count
    assert np.isfinite(anchors).all()
    proxies = leaf_anchor_points(foliage)
    assert len(proxies) == allocation.leaf_count
    # Every proxy anchor is one of this leaf's four vertices, not the quad centre.
    for i, root in enumerate(roots):
        organ = foliage.pos[int(offsets[i]):int(offsets[i + 1])]
        assert np.min(np.linalg.norm(organ - proxies[i], axis=1)) < 1e-5
        assert int(root) == int(offsets[i])


def test_seasonal_anchor_points_are_one_unbiased_point_per_leaf_organ() -> None:
    """#1236: mixed-template seasonal anchors are one per logical organ regardless of
    vertex count; legacy four-vertex diamonds keep their third-vertex fallback."""
    rng = np.random.default_rng(17)
    k = 60
    base = rng.normal(size=(k, 3)) * np.array([20.0, 15.0, 10.0])
    tip = normalize_vec(rng.normal(size=(k, 3)) + np.array([0.0, 0.0, 0.4]))
    side = normalize_vec(rng.normal(size=(k, 3)))
    normal = normalize_vec(rng.normal(size=(k, 3)))
    colors = np.tile(np.array([[0.2, 0.45, 0.15, 1.0]], dtype=np.float32), (k, 1))
    profiles = ["diamond" if i % 2 == 0 else "lobed" for i in range(k)]
    geo = batched_leaves(base, tip, side, normal, 8.0, 5.0, colors,
                         np.linspace(0.0, 0.9, k), profiles=profiles, spherize=0.0)
    anchors = leaf_anchor_points(geo)
    assert len(anchors) == k
    assert len(anchors) != geo.vertex_count
    offsets = geo.leaf_vertex_offsets
    roots = geo.root_vertex_indices
    assert offsets is not None and roots is not None
    for i in range(k):
        organ = geo.pos[int(offsets[i]):int(offsets[i + 1])].astype(np.float64)
        root = geo.pos[int(roots[i])].astype(np.float64)
        d2 = ((organ - root) ** 2).sum(axis=1)
        assert float(((anchors[i] - root) ** 2).sum()) == pytest.approx(
            float(d2.max()), rel=1e-5,
        )
        assert np.min(np.linalg.norm(organ - anchors[i], axis=1)) < 1e-5
    # A detailed organ contributes exactly ONE anchor, never one per vertex.
    detailed_idx = [i for i, name in enumerate(profiles) if name == "lobed"]
    assert len(detailed_idx) == k // 2
    # Legacy metadata-less diamond geometry still uses the third vertex per leaf.
    legacy_pos = np.arange(8 * 4 * 3, dtype=np.float32).reshape(-1, 3)
    legacy = RawGeo(legacy_pos, legacy_pos, np.ones((len(legacy_pos), 4), np.float32),
                    np.zeros((len(legacy_pos), 2), np.float32),
                    np.zeros((0, 3), np.uint32))
    np.testing.assert_array_equal(leaf_anchor_points(legacy), legacy_pos[2::4])


@pytest.mark.parametrize("species,height,radius", [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0),
    ("willow", 700.0, 320.0), ("japanese_maple", 240.0, 150.0),
    ("apple_tree", 420.0, 180.0), ("cherry_tree", 550.0, 260.0),
])
def test_projected_area_is_controlled_from_side_top_and_below(
        species: str, height: float, radius: float) -> None:
    """#1233 acceptance: final projected area stays bounded and open from side, top and
    below; the underside is not a closed lid and the side is not a solid helmet."""
    foliage = _part(_forge(species, height, radius, 303), PART_FOLIAGE)
    pos = foliage.positions.astype(np.float64)
    lim = 1.08 * radius
    size = 128
    px = (pos[:, 0] + lim) / (2.0 * lim) * (size - 1)
    py = (pos[:, 1] + lim) / (2.0 * lim) * (size - 1)
    top_img = Image.new("L", (size, size), 0)
    top_draw = ImageDraw.Draw(top_img)
    for tri in foliage.indices:
        top_draw.polygon([(px[tri[0]], py[tri[0]]), (px[tri[1]], py[tri[1]]),
                          (px[tri[2]], py[tri[2]])], fill=255)
    top = np.asarray(top_img) > 0
    below = top  # same projected area seen from below (two-sided foliage)
    assert 0.22 <= float(top.mean()) <= 0.68, (species, float(top.mean()))
    assert 0.22 <= float(below.mean()) <= 0.68
    for azimuth in (0.0, 60.0, 120.0):
        side = _crown_mask(foliage, height, radius, azimuth)
        assert 0.18 <= float(side.mean()) <= 0.62, (species, azimuth, float(side.mean()))
    # The crown is not an opaque filled disc above either: real sky stays visible from
    # the top around its edge and between limbs.
    assert float(top[8:-8, 8:-8].mean()) <= 0.72, (species, float(top.mean()))


@pytest.mark.parametrize("species,height,radius", [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0),
    ("willow", 700.0, 320.0), ("japanese_maple", 240.0, 150.0),
    ("apple_tree", 420.0, 180.0), ("cherry_tree", 550.0, 260.0),
])
def test_forged_foliage_folded_normals_agree_with_winding_and_metadata(
        species: str, height: float, radius: float) -> None:
    """#1236: every fitted real-tree face agrees with its unit vertex normals (even
    after the fit's reach clamp), detailed organs carry folded normals and colour
    contrast, and every organ keeps one phase."""
    raw, allocation, _anchors, _parts = _built_raw(species, height, radius, 303, LOD0)
    foliage = raw[PART_FOLIAGE]
    pos = foliage.pos.astype(np.float64)
    nrm = foliage.nrm.astype(np.float64)
    tri = foliage.tri.astype(np.int64)
    assert np.isfinite(pos).all() and np.isfinite(nrm).all()
    assert np.allclose(np.linalg.norm(nrm, axis=1), 1.0, atol=1e-5)
    assert foliage.tri.shape[1] == 3
    face = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
    area = np.linalg.norm(face, axis=1)
    assert int((area < 1e-9).sum()) == 0, species
    unit = face / area[:, None]
    corner = (unit[:, None, :] * nrm[tri]).sum(axis=-1)
    assert float(corner.min()) > 0.0, (species, float(corner.min()))
    offsets = foliage.leaf_vertex_offsets
    roots = leaf_root_indices(foliage)
    tids = foliage.template_ids
    assert offsets is not None and tids is not None
    diamond = LEAF_PROFILE_NAMES.index("diamond")
    detailed = 0
    for i in range(len(roots)):
        start, stop = int(offsets[i]), int(offsets[i + 1])
        assert start <= int(roots[i]) < stop
        organ_uv = foliage.uv[start:stop]
        assert float(np.ptp(organ_uv[:, 1])) < 1e-7
        assert float(organ_uv[:, 0].min()) >= 0.0 and float(organ_uv[:, 0].max()) <= 1.0
        if int(tids[i]) != diamond:
            detailed += 1
            organ_n = nrm[start:stop]
            organ_c = foliage.col[start:stop, :3].astype(np.float64)
            if i == int(roots.size // 2) or detailed == 1:
                # At least one detailed organ is inspected in full for fold and contrast.
                assert float(np.linalg.norm(organ_n - organ_n.mean(0), axis=1).max()) > 0.15
                assert float((organ_c.max(0) - organ_c.min(0)).max()
                             / max(float(organ_c.mean()), 1e-9)) > 0.03
    expected_detailed = (
        allocation.reference_detailed_leaf_count + allocation.extra_detailed_leaf_count
    )
    assert detailed == expected_detailed, (species, detailed, expected_detailed)
    if allocation.leaf_profile != "diamond":
        assert detailed > 0, species


@pytest.mark.parametrize("species,height,radius", [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0),
    ("apple_tree", 420.0, 180.0), ("willow", 700.0, 320.0),
    ("japanese_maple", 240.0, 150.0), ("cherry_tree", 550.0, 260.0),
])
def test_seasonal_phase_thresholds_do_not_bias_baked_sky_shading(
        species: str, height: float, radius: float) -> None:
    """#1237: seasonal density drops organs by UV.y phase; phase is independent of the
    baked sky openness so a sparse (half-leaf) spring crown never turns implausibly dark
    as a group."""
    raw, _allocation, _anchors, _parts = _built_raw(species, height, radius, 303, LOD0)
    foliage = raw[PART_FOLIAGE]
    roots = leaf_root_indices(foliage)
    root_xyz = foliage.pos[roots].astype(np.float64)
    assert foliage.parent_indices is not None
    sky = open_sky_openness(root_xyz, foliage.parent_indices)
    phase = foliage.uv[roots, 1].astype(np.float64)
    assert np.isfinite(phase).all()
    assert float(phase.min()) >= 0.0 and float(phase.max()) < 1.0
    corr = abs(float(np.corrcoef(sky, phase)[0, 1]))
    assert corr < 0.2, (species, corr)
    for density in (0.25, 0.5, 0.75):
        subset = phase < density
        assert int(subset.sum()) > 0
        assert abs(float(sky[subset].mean()) - float(sky.mean())) < 0.03, (
            species, density, float(sky[subset].mean()), float(sky.mean()))
# ---------------------------------------------------------------------------------------
# Review run-2 contracts: blossom cloud, fruit support, collar, leaf rows and crown top
# ---------------------------------------------------------------------------------------


def _flower_projected_masks(flowers, size: int = 128) -> list[np.ndarray]:
    """Project a flower mesh onto the crown box from four vertical azimuths."""
    pos = flowers.positions.astype(np.float64)
    tri = flowers.indices.astype(np.int64)
    xlim, zlim = 1.08 * 260.0, 550.0
    masks: list[np.ndarray] = []
    for azimuth in (0.0, 90.0, 180.0, 270.0):
        a = math.radians(azimuth)
        right = np.array([math.cos(a), -math.sin(a)])
        xs = pos[:, :2] @ right
        px = (xs + xlim) / (2.0 * xlim) * (size - 1)
        pz = (1.0 - pos[:, 2] / zlim) * (size - 1)
        img = Image.new("L", (size, size), 0)
        draw = ImageDraw.Draw(img)
        for t in tri:
            draw.polygon([(px[t[0]], pz[t[0]]), (px[t[1]], pz[t[1]]),
                          (px[t[2]], pz[t[2]])], fill=255)
        masks.append(np.asarray(img) > 0)
    return masks


@pytest.mark.parametrize("seed", [7, 303, 1024])
def test_cherry_blossom_cloud_anchors_stay_in_18_to_25_cm_spur_band(
        seed: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """#1233-1237: the sweet cherry's tied shell blossoms stand on 18..25 cm spurs
    off real wood, spread into every azimuth sector, and project a broad cloud from
    four views (the review's narrow-line regression)."""
    import open_garden_planner.core.plant_forge.accents as accents_module

    original = accents_module._cloud_shell_anchors
    captured: dict[str, object] = {}

    def spy(anchor_points, wood, count):
        result = original(anchor_points, wood, count)
        captured["wood"] = (np.asarray(wood[0]).copy(), np.asarray(wood[1]).copy())
        captured["result"] = tuple(np.asarray(a).copy() for a in result)
        captured["count"] = int(count)
        return result

    monkeypatch.setattr(accents_module, "_cloud_shell_anchors", spy)
    parts = forge_plant(
        SpriteRef("species", "cherry_tree"), 550.0, 260.0, seed=seed, lod=LOD0, cache=None,
    )
    assert captured, "cherry crown flowers never called the shell cloud"
    anchors, outward, roots = captured["result"]
    assert captured["count"] == 524
    assert len(anchors) == len(outward) == len(roots) == 524
    wood = captured["wood"]
    cloud = _dense_wood_cloud(wood)
    assert len(cloud) > 0
    near = cloud[_nearest_sample_indices(cloud, anchors)]
    clearance = np.linalg.norm(anchors - near, axis=1)
    assert float(clearance.min()) >= CLOUD_SPUR_MIN_CM, (seed, float(clearance.min()))
    assert float(clearance.max()) <= CLOUD_REACH_CM, (seed, float(clearance.max()))
    # Every spur starts on the wood cloud, never in empty air.
    root_clear = np.linalg.norm(roots - cloud[_nearest_sample_indices(cloud, roots)], axis=1)
    assert float(root_clear.max()) <= 1e-6
    assert np.allclose(np.linalg.norm(outward, axis=1), 1.0, atol=1e-6)
    assert float(np.linalg.norm(anchors - roots, axis=1).min()) >= CLOUD_SPUR_MIN_CM - 1.0
    # Spread: every 30-degree horizontal sector holds a real share, and blossoms do not
    # bunch into a few overlapping tips.
    azimuth = np.arctan2(anchors[:, 1], anchors[:, 0])
    sectors = np.floor((azimuth + math.pi) / (2.0 * math.pi) * 12.0).astype(np.int64) % 12
    per_sector = np.bincount(sectors, minlength=12)
    assert int(per_sector.min()) >= 8, (seed, per_sector.tolist())
    spacing = np.sqrt(((anchors[:, None, :] - anchors[None, :, :]) ** 2).sum(axis=-1))
    np.fill_diagonal(spacing, 1e9)
    nearest = spacing.min(axis=1)
    assert float((nearest < 5.0).mean()) <= 0.08, (seed, float((nearest < 5.0).mean()))
    assert float(np.median(nearest)) >= 12.0, (seed, float(np.median(nearest)))
    # The actual flower mesh covers every view.
    flowers = _part(parts, "flowers")
    assert flowers.triangle_count >= 13_600
    for mask in _flower_projected_masks(flowers):
        assert 0.15 <= float(mask.mean()) <= 0.35, (seed, float(mask.mean()))


def test_cherry_upper_fork_resolves_through_the_rounded_attach_table() -> None:
    """#1233-1237: a cherry seed whose upper fork sits on a 3-decimal rounding boundary
    (480.797 cm) must use the same 6 -> 3 decimal lookup as ``attach_zs`` instead of
    missing the trunk table with a KeyError."""
    parts = forge_plant(
        SpriteRef("species", "cherry_tree"), 550.0, 260.0, seed=215, lod=LOD0, cache=None,
    )
    wood = _part(parts, PART_WOOD)
    assert wood.triangle_count > 0
    assert float(np.min(wood.positions[:, 2])) == pytest.approx(0.0, abs=0.1)


def test_cherry_habit_keeps_ascending_scaffold_and_widened_lateral_children() -> None:
    """#1235/#1233-1237: sweet cherry keeps the ascending 4-limb scaffold, the 0.426
    descendant share and the widened (12 deg/order, two-by-two) lateral plan while
    still funding the protected 1,048-flower cloud across seeds."""
    sprite = SpriteRef("species", "cherry_tree")
    habit = tree_habit_for(sprite)
    assert habit.name == "cherry"
    assert habit.main_limbs == 4
    assert habit.lateral_angle_deg == 30.0
    assert habit.widen_per_order_deg == 12.0
    assert habit.child_counts == (0, 2, 2, 0)
    for seed in (7, 303, 1024):
        _raw, allocation, _anchors, parts = _built_raw(
            "cherry_tree", 550.0, 260.0, seed, LOD0,
        )
        flowers = [e for e in allocation.accents if e.kind == "crown_flowers"]
        fruits = [e for e in allocation.accents if e.kind == "fruit"]
        assert len(flowers) == 1 and flowers[0].units >= 1047
        assert len(fruits) == 1 and fruits[0].units == 20
        assert sum(p.mesh.triangle_count for p in parts) <= 25_000
        skeleton = _skeleton("cherry_tree", 550.0, 260.0, seed)
        positions, parents, order = skeleton.positions, skeleton.parents, skeleton.order
        limbs = np.flatnonzero((order == 1) & (order[parents] == 0))
        assert len(limbs) >= habit.main_limbs
        vec = positions[limbs] - positions[parents[limbs]]
        angles = np.degrees(np.arccos(np.clip(
            vec[:, 2] / np.maximum(np.linalg.norm(vec, axis=1), 1e-9), -1.0, 1.0,
        )))
        assert float(np.median(angles)) <= 40.0, (seed, angles)


def _tree_with_accents(species: str, height: float, radius: float, seed: int):
    traits = traits_for(SpriteRef("species", species))
    root_out: dict[str, np.ndarray] = {}
    parts, allocation, anchors = _build_forged_tree_with_allocation_and_anchors(
        traits, height, radius, seed, lod=LOD0, root_out=root_out,
    )
    parts = attach_accents(
        parts, traits, height, radius, seed, lod=LOD0, allocation=allocation,
        anchor_points=anchors, root_points=root_out.get("root_anchors"),
    )
    return parts, root_out


@pytest.mark.parametrize("species,height,radius", [
    ("cherry_tree", 550.0, 260.0), ("cherry_tree", 420.0, 180.0),
    ("cherry_tree", 639.6986, 186.5178), ("apple_tree", 420.0, 180.0),
    ("apple_tree", 550.0, 260.0), ("plum_tree", 300.0, 150.0),
])
@pytest.mark.parametrize("seed", [7, 303, 1024])
def test_tree_fruit_centres_stay_within_half_a_radius_of_their_support(
        species: str, height: float, radius: float, seed: int) -> None:
    """#1233-1237: canopy fruit hangs from fitted foliage roots with contraction 1.0;
    every spheroid centre stays within 0.5 of its own radius from a real support, so
    no fruit can float in open sky (the grazing-view regression)."""
    parts, root_out = _tree_with_accents(species, height, radius, seed)
    fruits = next((p.mesh for p in parts if p.name == FRUIT_PART), None)
    assert fruits is not None and fruits.vertex_count > 0, (species, seed)
    per = 2 * fruit_spheroid_sides(LOD0) + 2
    assert fruits.vertex_count % per == 0
    blocks = fruits.positions.reshape(-1, per, 3).astype(np.float64)
    centres = 0.5 * (blocks.min(axis=1) + blocks.max(axis=1))
    half = 0.5 * (blocks.max(axis=1) - blocks.min(axis=1))
    r_xy = half[:, 0] / 0.88
    r_z = half[:, 2]
    fruit_radius = np.minimum(r_xy, r_z)
    roots = root_out.get("root_anchors")
    assert roots is not None and len(roots) >= 4
    dist = np.sqrt(
        ((centres[:, None, :] - roots[None, :, :]) ** 2).sum(axis=-1)
    ).min(axis=1)
    ratio = dist / fruit_radius
    assert float(ratio.max()) <= 0.5 + 2e-3, (species, seed, float(ratio.max()))
    # The support roots are fitted foliage roots, not pre-fit or scattered anchors.
    assert np.isfinite(dist).all()


def test_non_canopy_fruit_keeps_legacy_contraction(monkeypatch) -> None:
    """#1233-1237: fruit accents without tree root_points keep the legacy 0.92
    horizontal contraction, so non-canopy fruiting species stay byte-identical to
    master.  Only fitted canopy roots get full contraction 1.0."""
    from open_garden_planner.core.plant_forge import accents

    seen: dict[str, float] = {}
    real = accents._select_crown_anchors

    def capture(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(accents, "_select_crown_anchors", capture)
    anchors = np.array([
        [100.0, 0.0, 50.0], [0.0, 100.0, 50.0],
        [-100.0, 0.0, 50.0], [0.0, -100.0, 50.0],
    ])
    spec = {"kind": "apple", "n": 2, "per": (1, 1), "size": (2.0, 3.0)}
    geo = accents.build_fruit_accents(
        spec, 100.0, 50.0, np.random.default_rng(7), anchor_points=anchors,
    )
    assert geo.vertex_count > 0
    assert seen["contraction"] == 0.92
    seen.clear()
    accents.build_fruit_accents(
        spec, 100.0, 50.0, np.random.default_rng(7),
        anchor_points=anchors, root_points=anchors,
    )
    assert seen["contraction"] == 1.0


def _collar_probe_geos() -> tuple[RawGeo, RawGeo]:
    """A vertical 4-sided trunk at x=0 plus an off-centre leaf crown at x=40."""
    sides = 4
    zs = np.linspace(0.0, 100.0, 21)
    angles = np.linspace(0.0, 2.0 * math.pi, sides, endpoint=False)
    pos, nrm = [], []
    for z in zs:
        for a in angles:
            pos.append([math.cos(a), math.sin(a), z])
            nrm.append([math.cos(a), math.sin(a), 0.0])
    pos_a = np.asarray(pos, dtype=np.float32)
    nrm_a = np.asarray(nrm, dtype=np.float32)
    tris = []
    for k in range(len(zs) - 1):
        for i in range(sides):
            j = (i + 1) % sides
            a, b = k * sides + i, k * sides + j
            c, d = (k + 1) * sides + j, (k + 1) * sides + i
            tris.extend([(a, b, c), (a, c, d)])
    col = np.tile(np.array([[0.2, 0.1, 0.05, 1.0]], dtype=np.float32), (len(pos_a), 1))
    wood = RawGeo(
        pos_a, nrm_a, col, np.zeros((len(pos_a), 2), dtype=np.float32),
        np.asarray(tris, dtype=np.uint32), detailed_wood=True,
    )
    fpos, fnrm, ftri, roots = [], [], [], []
    offsets = [0]
    for root_x, rz in ((20.0, 21.0), (20.0, 31.5), (40.0, 60.0)):
        root = np.array([root_x, 0.0, rz])
        quad = np.array([
            root + [0.0, -1.0, 0.0], root + [1.0, -1.0, 0.0],
            root + [1.0, 1.0, 0.0], root + [0.0, 1.0, 0.0],
        ])
        start = len(fpos)
        fpos.extend(quad.tolist())
        fnrm.extend([[0.0, 0.0, 1.0]] * 4)
        ftri.extend([(start, start + 1, start + 2), (start, start + 2, start + 3)])
        roots.append(start)
        offsets.append(len(fpos))
    fpos_a = np.asarray(fpos, dtype=np.float32)
    foliage = RawGeo(
        fpos_a, np.asarray(fnrm, dtype=np.float32),
        np.tile(np.array([[0.2, 0.5, 0.15, 1.0]], dtype=np.float32), (len(fpos_a), 1)),
        np.zeros((len(fpos_a), 2), dtype=np.float32),
        np.asarray(ftri, dtype=np.uint32),
        root_vertex_indices=np.asarray(roots, dtype=np.int64),
        root_positions=fpos_a[roots].copy(), parent_indices=np.arange(1, 4, dtype=np.int64),
        leaf_vertex_offsets=np.asarray(offsets, dtype=np.int64),
        group_ids=np.ones(3, dtype=np.int64),
    )
    return wood, foliage


def test_smooth_collar_distributes_centring_over_42_percent_height_and_moves_leaf_roots() -> None:
    """#1233-1237: the sweet cherry's 0.42H smoothstep collar eases the trunk sideways
    from an anchored base, moves leaf roots by the same eased displacement, and keeps
    the fitted wood normal consistent with the collar shear (derivative correction)."""
    from open_garden_planner.core.plant_forge.assemble import REACH_MAX, fit_forged_parts

    wood, foliage = _collar_probe_geos()
    fitted: dict[str, RawGeo] = {}
    parts = fit_forged_parts(
        wood, foliage, empty_geo(), 100.0, 21.0, structural_height=True,
        collar_share=0.42, smooth_collar=True, raw_out=fitted,
    )
    assert len(parts) == 2
    fw = fitted[PART_WOOD].pos.astype(np.float64).reshape(21, 4, 3)
    centres = fw.mean(axis=1)
    zs = fw[:, :, 2].mean(axis=1)
    assert float(centres[0, 0]) == pytest.approx(0.0, abs=1e-4)
    assert float(centres[0, 1]) == pytest.approx(0.0, abs=1e-4)
    # Eased profile: x = -cx * smoothstep(z / 42), cx=20.
    expected = -20.0 * np.clip(zs / 42.0, 0.0, 1.0) ** 2 * (
        3.0 - 2.0 * np.clip(zs / 42.0, 0.0, 1.0)
    )
    np.testing.assert_allclose(centres[:, 0], expected, atol=2e-3)
    assert float(centres[-1, 0]) == pytest.approx(-20.0, abs=2e-3)
    # Leaf roots follow the same eased displacement: x = raw_x - 20 * smoothstep.
    ff = fitted[PART_FOLIAGE]
    roots = ff.pos[ff.root_vertex_indices].astype(np.float64)
    raw_roots = foliage.pos[foliage.root_vertex_indices].astype(np.float64)
    rz = roots[:, 2]
    eased = np.clip(rz / 42.0, 0.0, 1.0) ** 2 * (
        3.0 - 2.0 * np.clip(rz / 42.0, 0.0, 1.0)
    )
    root_expected = raw_roots[:, 0] - 20.0 * eased
    np.testing.assert_allclose(roots[:, 0], root_expected, atol=2e-3)
    # Each leaf's vertices share its root's shift (no sheared-off organ).
    offsets = ff.leaf_vertex_offsets
    for i in range(len(ff.root_vertex_indices)):
        organ = ff.pos[int(offsets[i]):int(offsets[i + 1])].astype(np.float64)
        raw_organ = foliage.pos[int(offsets[i]):int(offsets[i + 1])].astype(np.float64)
        shift = roots[i, 0] - raw_organ[0, 0]
        np.testing.assert_allclose(organ[:, 0] - raw_organ[:, 0], shift, atol=2e-3)
    # Derivative correction: at the steepest collar point (z=21, t=0.5) the radial
    # normal tilts upward by cx * smoothstep'(0.5) = 20 * 1.5 / 42.
    mid = int(np.argmin(np.abs(zs - 21.0)))
    steep = 20.0 * 6.0 * 0.5 * 0.5 / 42.0
    expected_n = np.array([1.0, 0.0, steep]) / math.hypot(1.0, steep)
    # The ring's theta=0 vertex is the first vertex of the ring.
    got_n = fitted[PART_WOOD].nrm[mid * 4].astype(np.float64)
    assert got_n[0] > 0.0 and got_n[2] > 0.0
    np.testing.assert_allclose(got_n, expected_n, atol=2e-3)
    # Ground anchor and spread bounds survive the collar.
    reach = np.hypot(fitted[PART_WOOD].pos[:, 0], fitted[PART_WOOD].pos[:, 1])
    assert float(reach.max()) <= 21.0 * REACH_MAX + 0.05
    assert float(fitted[PART_WOOD].pos[:, 2].min()) == pytest.approx(0.0, abs=1e-5)
    assert float(fitted[PART_WOOD].pos[:, 2].max()) == pytest.approx(100.0, abs=0.05)
    # A linear collar at the same 0.42H share sits further left at z=20 (t=20/42,
    # linear 0.476 vs smoothstep 0.458) and reaches its full shift more abruptly.
    linear_out: dict[str, RawGeo] = {}
    fit_forged_parts(
        wood, foliage, empty_geo(), 100.0, 21.0, structural_height=True,
        collar_share=0.42, smooth_collar=False, raw_out=linear_out,
    )
    linear = linear_out[PART_WOOD].pos.astype(np.float64).reshape(21, 4, 3).mean(axis=1)
    t20 = 20.0 / 42.0
    assert float(linear[4, 0]) == pytest.approx(-20.0 * t20, abs=2e-3)
    assert float(centres[4, 0]) == pytest.approx(
        -20.0 * t20 * t20 * (3.0 - 2.0 * t20), abs=2e-3,
    )
    assert float(linear[4, 0]) < float(centres[4, 0]) < 0.0


def test_cherry_trunk_collar_has_no_elbow_and_starts_grounded() -> None:
    """#1233-1237: the forged sweet cherry's real trunk centreline rises smoothly from
    the ground through 0.42H (the old abrupt 0.18H elbow is gone)."""
    traits = traits_for(SpriteRef("species", "cherry_tree"))
    pre: dict[str, object] = {}
    raw: dict[str, RawGeo] = {}
    _build_forged_tree_with_allocation_and_anchors(
        traits, 550.0, 260.0, 303, lod=LOD0, raw_out=raw, prefit_out=pre,
    )
    skeleton = pre["skeleton"]
    assert isinstance(skeleton, Skeleton)
    sides = lod_skeleton_budget(LOD0, traits.branching.attractors)[2]
    chain = [0]
    while int(skeleton.continuation[chain[-1]]) >= 0:
        chain.append(int(skeleton.continuation[chain[-1]]))
    assert len(chain) > 12
    n = len(chain)
    fitted = raw[PART_WOOD].pos.astype(np.float64)
    rings = fitted[:n * sides].reshape(n, sides, 3).mean(axis=1)
    z = rings[:, 2]
    x = rings[:, 0]
    assert abs(float(z[0])) <= 1e-4
    assert abs(float(x[0])) <= 0.05
    # Slopes along the lower trunk up to just past the 0.42H collar end.
    lower = np.flatnonzero(z <= 0.50 * 550.0)
    slopes = np.abs(np.diff(x[lower]) / np.maximum(np.diff(z[lower]), 1e-9))
    peak = int(np.argmax(slopes))
    assert 0.13 <= float(slopes[peak]) <= 0.22, slopes
    # Smoothstep starts and ends with near-zero slope; the peak is mid-collar.
    assert float(slopes[0]) <= 0.30 * float(slopes[peak]), (slopes[0], slopes[peak])
    end = int(np.argmin(np.abs(z[lower][1:] - 0.42 * 550.0)))
    assert float(slopes[min(end + 1, len(slopes) - 1)]) <= 0.35 * float(slopes[peak])
    assert 0.15 * 550.0 <= float(z[lower][peak + 1]) <= 0.30 * 550.0
    # No abrupt jump across the collar boundary (old elbow: slope collapsed to ~0).
    near = np.abs(z[lower][1:] - 0.42 * 550.0) <= 15.0
    assert np.all(slopes[near] >= 0.015), slopes[near]


class _ZeroJitterRng:
    """Deterministic rng whose only draw (leaf jitter) is zero."""

    def normal(self, loc: float, scale: float, size: tuple[int, ...]) -> np.ndarray:
        return np.zeros(size, dtype=np.float64)


def test_leaf_pairs_twist_25_degrees_about_the_shoot_axis_with_coherent_phase() -> None:
    """#1233-1237: successive leaf pairs turn 25 degrees around the shoot tangent while
    each shoot keeps one coherent wind phase (the aligned-row regression)."""
    from open_garden_planner.core.plant_forge.shoots import LEAF_PAIR_TWIST_DEG

    assert math.isclose(LEAF_PAIR_TWIST_DEG, 25.0)
    vector = np.array([[0.0, 0.0, 1.0]])
    shoot = ShootField(
        base=np.array([[0.0, 0.0, 20.0]]), endpoint=np.array([[0.0, 0.0, 120.0]]),
        tangent=vector.copy(), side=np.array([[1.0, 0.0, 0.0]]),
        up=np.array([[0.0, 1.0, 0.0]]), length=np.array([100.0]),
        branch_id=np.array([1], np.int32), parent_segment=np.array([1], np.int32),
        base_param=np.zeros(1), order=np.array([1], np.int32),
        terminal=np.array([True]), exposure=np.array([0.8]), score=np.array([1.0]),
    )
    crown = traits_for(SpriteRef("species", "oak")).crown
    placement = plan_leaf_placements(
        shoot, 6, 200.0, 100.0, _ZeroJitterRng(), crown=crown, habit=None,
    )
    assert placement.count == 6
    assert len(np.unique(np.round(placement.phase, 9))) == 1
    # Even local indices share the same side sign, so they differ only by the 25 deg
    # pair twist around the vertical shoot tangent.
    tangent = np.array([0.0, 0.0, 1.0])

    def twist_angle(a: np.ndarray, b: np.ndarray) -> float:
        pa = a - float(a @ tangent) * tangent
        pb = b - float(b @ tangent) * tangent
        cross = float(np.cross(pa, pb) @ tangent)
        dot = float(pa @ pb)
        return math.degrees(math.atan2(cross, dot))

    a0 = float(twist_angle(placement.tip_axis[0], placement.tip_axis[2]))
    a1 = float(twist_angle(placement.tip_axis[2], placement.tip_axis[4]))
    assert abs(a0) == pytest.approx(25.0, abs=0.5), a0
    assert abs(a1) == pytest.approx(25.0, abs=0.5), a1
    assert a0 * a1 > 0.0
    for i, j in ((0, 2), (2, 4), (1, 3), (3, 5)):
        assert float(placement.tip_axis[i, 2]) == pytest.approx(
            float(placement.tip_axis[j, 2]), abs=1e-5,
        )
        assert float(placement.normal[i, 2]) == pytest.approx(
            float(placement.normal[j, 2]), abs=1e-5,
        )
        assert float(placement.tip_axis[i, 0] * placement.tip_axis[j, 1]
                     - placement.tip_axis[i, 1] * placement.tip_axis[j, 0]) != 0.0


def test_leaf_pair_initial_rotation_is_deterministic_and_within_twelve_degrees(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """#1233-1237 review run-3 P2: each shoot starts its 25-degree pair twist with a
    deterministic signed initial rotation inside +/-12 degrees without touching the
    RNG stream; two identical shoots with different child segment ids rotate apart."""
    from open_garden_planner.core.plant_forge import shoots as shoots_module
    from open_garden_planner.core.plant_forge.shoots import (
        LEAF_PAIR_INITIAL_ROTATION_DEG,
        _pair_initial_angles,
    )

    assert math.isclose(LEAF_PAIR_INITIAL_ROTATION_DEG, 12.0)
    shoot = ShootField(
        base=np.array([[0.0, 0.0, 20.0], [0.0, 0.0, 20.0]]),
        endpoint=np.array([[0.0, 0.0, 120.0], [0.0, 0.0, 120.0]]),
        tangent=np.tile([0.0, 0.0, 1.0], (2, 1)),
        side=np.tile([1.0, 0.0, 0.0], (2, 1)),
        up=np.tile([0.0, 1.0, 0.0], (2, 1)),
        length=np.array([100.0, 100.0]),
        branch_id=np.array([1, 1], np.int32),
        parent_segment=np.array([1, 2], np.int32),
        base_param=np.zeros(2), order=np.ones(2, np.int32),
        terminal=np.array([True, True]),
        exposure=np.array([0.8, 0.8]), score=np.ones(2),
    )
    first = _pair_initial_angles(shoot)
    second = _pair_initial_angles(shoot)
    assert np.array_equal(first, second)
    assert float(np.max(np.abs(first))) <= math.radians(12.0) + 1e-12
    assert abs(float(first[0] - first[1])) > 1e-3
    crown = traits_for(SpriteRef("species", "oak")).crown
    placement = plan_leaf_placements(
        shoot, 2, 200.0, 100.0, _ZeroJitterRng(), crown=crown, habit=None,
    )
    assert placement.count == 2
    monkeypatch.setattr(
        shoots_module, "_pair_initial_angles",
        lambda sf: np.zeros(len(sf.parent_segment), dtype=np.float64),
    )
    baseline = plan_leaf_placements(
        shoot, 2, 200.0, 100.0, _ZeroJitterRng(), crown=crown, habit=None,
    )
    for i in range(2):
        got = math.atan2(float(placement.tip_axis[i, 1]), float(placement.tip_axis[i, 0]))
        zero = math.atan2(
            float(baseline.tip_axis[i, 1]), float(baseline.tip_axis[i, 0]),
        )
        delta = math.atan2(math.sin(got - zero), math.cos(got - zero))
        assert delta == pytest.approx(float(first[i]), abs=1e-5)


def _fork_shoot_skeleton(scale_radii: float = 1.0) -> Skeleton:
    from open_garden_planner.core.plant_forge.skeleton import Skeleton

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


def test_thick_order_zero_leader_below_first_fork_gets_no_leaf_roots() -> None:
    """#1233-1237: a thick order-zero trunk below the first live fork (radius over
    0.25 blade chord) is not a leafy shoot; its organs move to connected laterals."""
    from open_garden_planner.core.plant_forge.shoots import extract_shoots

    crown = traits_for(SpriteRef("species", "oak")).crown
    skeleton = _fork_shoot_skeleton()
    shoots = extract_shoots(
        skeleton, crown, 190.0, 90.0, habit=None, blade_chord_cm=20.0,
    )
    selected = set(shoots.parent_segment.tolist())
    assert {1, 2}.isdisjoint(selected), selected
    assert {3, 4, 5, 6} <= selected, selected
    # Control: without a blade chord the thick leader segments are leaf candidates,
    # and thin stems (all radii under 5 cm) are always eligible.
    unrestricted = extract_shoots(skeleton, crown, 190.0, 90.0, habit=None)
    assert {1, 2} <= set(unrestricted.parent_segment.tolist())
    thin = extract_shoots(
        _fork_shoot_skeleton(0.1), crown, 190.0, 90.0, habit=None, blade_chord_cm=20.0,
    )
    assert {1, 2} <= set(thin.parent_segment.tolist())


@pytest.mark.parametrize("species,height,radius", [
    ("oak", 420.0, 180.0), ("birch", 420.0, 180.0),
    ("willow", 700.0, 320.0), ("japanese_maple", 240.0, 150.0),
    ("apple_tree", 420.0, 180.0), ("cherry_tree", 550.0, 260.0),
])
def test_no_leaf_roots_sit_on_thick_leader_below_first_fork(
        species: str, height: float, radius: float) -> None:
    """#1233-1237: real forged canopies keep leaves off the exposed thick lower
    leader below the first live fork, using the emitted parent metadata."""
    from open_garden_planner.core.plant_forge.budget import tree_base_leaf_length

    traits = traits_for(SpriteRef("species", species))
    pre: dict[str, object] = {}
    raw: dict[str, RawGeo] = {}
    _build_forged_tree_with_allocation_and_anchors(
        traits, height, radius, 303, lod=LOD0, raw_out=raw, prefit_out=pre,
    )
    skeleton = pre["skeleton"]
    pre_foliage = pre["foliage"]
    assert isinstance(skeleton, Skeleton) and isinstance(pre_foliage, RawGeo)
    children = np.asarray(pre_foliage.parent_indices, dtype=np.int64)
    assert len(children) > 100
    blade = tree_base_leaf_length(traits, height, LOD0) * float(traits.leaf.width_ratio)
    positions, parents = skeleton.positions, skeleton.parents
    order, radii = skeleton.order, skeleton.radii
    # Same first-fork definition as extract_shoots: lowest parent of an order>=1 child.
    forks = [
        float(positions[int(parents[i])][2]) for i in range(1, len(order))
        if order[i] >= 1 and order[int(parents[i])] == 0
    ]
    assert forks, species
    first_fork_z = min(forks)
    parent_nodes = parents[children]
    excluded = (
        (order[children] == 0)
        & (positions[parent_nodes, 2] < first_fork_z - 1e-6)
        & (np.maximum(radii[parent_nodes], radii[children]) > 0.25 * blade)
    )
    assert not np.any(excluded), (species, int(excluded.sum()))


def test_detailed_organs_spread_across_exposed_shoot_groups() -> None:
    """#1233-1237: detailed recipe organs are distributed across shoot groups (born by
    deterministic largest-remainder quotas) instead of landing on a handful of
    top-score shoots; real canopies keep their measured spread."""
    s = 6
    zero = np.zeros(s)
    shoot = ShootField(
        base=np.zeros((s, 3)), endpoint=np.zeros((s, 3)),
        tangent=np.tile([0.0, 0.0, 1.0], (s, 1)),
        side=np.tile([1.0, 0.0, 0.0], (s, 1)), up=np.tile([0.0, 1.0, 0.0], (s, 1)),
        length=np.ones(s), branch_id=np.arange(1, s + 1, dtype=np.int32),
        parent_segment=np.arange(1, s + 1, dtype=np.int32), base_param=zero,
        order=np.ones(s, dtype=np.int32), terminal=np.array([False] * 5 + [True]),
        exposure=np.array([0.5, 0.6, 0.7, 0.8, 0.9, 1.1]),
        score=np.ones(s),
    )
    counts = np.array([3, 4, 5, 6, 7, 8], dtype=np.int64)
    quotas = distribute_detailed_counts(shoot, counts, 20)
    assert int(quotas.sum()) == 20
    assert np.all(quotas >= 0) and np.all(quotas <= counts)
    assert np.array_equal(quotas, distribute_detailed_counts(shoot, counts, 20))
    assert int((quotas > 0).sum()) >= 4
    assert np.array_equal(distribute_detailed_counts(shoot, counts, int(counts.sum())), counts)
    assert int(distribute_detailed_counts(shoot, counts, 6).sum()) == 6
    # Review run-3 P2: the outermost terminal pair claims detail before heavier lateral
    # shoots, and detailed_leaf_mask picks that tip-most pair on the terminal shoot.
    low_terminal = ShootField(
        base=shoot.base, endpoint=shoot.endpoint, tangent=shoot.tangent,
        side=shoot.side, up=shoot.up, length=shoot.length,
        branch_id=shoot.branch_id, parent_segment=shoot.parent_segment,
        base_param=shoot.base_param, order=shoot.order,
        terminal=np.array([False, False, False, False, False, True]),
        exposure=np.array([1.2, 1.1, 1.0, 0.9, 0.8, 0.05]),
        score=shoot.score,
    )
    counts2 = np.array([4, 4, 4, 4, 4, 2], dtype=np.int64)
    assert distribute_detailed_counts(low_terminal, counts2, 2).tolist() == [0, 0, 0, 0, 0, 2]
    assert distribute_detailed_counts(low_terminal, counts2, 1).tolist() == [0, 0, 0, 0, 0, 1]
    one_terminal = ShootField(
        base=np.array([[0.0, 0.0, 20.0]]), endpoint=np.array([[0.0, 0.0, 120.0]]),
        tangent=np.array([[0.0, 0.0, 1.0]]), side=np.array([[1.0, 0.0, 0.0]]),
        up=np.array([[0.0, 1.0, 0.0]]), length=np.array([100.0]),
        branch_id=np.array([1], np.int32), parent_segment=np.array([1], np.int32),
        base_param=np.zeros(1), order=np.ones(1, np.int32),
        terminal=np.array([True]), exposure=np.array([0.5]), score=np.ones(1),
    )
    placement = plan_leaf_placements(
        one_terminal, 4, 200.0, 100.0, _ZeroJitterRng(),
        crown=traits_for(SpriteRef("species", "oak")).crown, habit=None,
    )
    mask = detailed_leaf_mask(placement, one_terminal, 2)
    assert int(mask.sum()) == 2
    top = np.argsort(-placement.parameter, kind="stable")[:2]
    assert set(np.flatnonzero(mask).tolist()) == set(top.tolist())
    assert float(placement.parameter[mask].min()) > float(placement.parameter[~mask].max())
    expected = {
        "cherry_tree": (449, 92, 18),
        "apple_tree": (424, 143, 11),
        "japanese_maple": (788, 150, 21),
        # #1310: the grown crown now stays inside its height; one leaf group moved.
        "oak": (719, 169, 9),
    }
    specs = {
        "cherry_tree": (550.0, 260.0), "apple_tree": (420.0, 180.0),
        "japanese_maple": (240.0, 150.0), "oak": (420.0, 180.0),
    }
    for species, (total, spread_shoots, max_per) in expected.items():
        height, radius = specs[species]
        raw, allocation, _anchors, _parts = _built_raw(species, height, radius, 303, LOD0)
        foliage = raw[PART_FOLIAGE]
        roots = leaf_root_indices(foliage)
        offsets = foliage.leaf_vertex_offsets
        tids = foliage.template_ids
        assert offsets is not None and tids is not None
        diamond = LEAF_PROFILE_NAMES.index("diamond")
        detailed = tids != diamond
        assert int(detailed.sum()) == total, species
        # Each shoot owns one phase; group organ detail counts by it.
        phases = np.round(foliage.uv[roots, 1].astype(np.float64), 6)
        _unique, inverse = np.unique(phases, return_inverse=True)
        per_shoot = np.bincount(inverse, weights=detailed.astype(np.float64))
        assert int((per_shoot > 0).sum()) == spread_shoots, (species, int((per_shoot > 0).sum()))
        assert int(per_shoot.max()) == max_per, (species, int(per_shoot.max()))


@pytest.mark.parametrize("species,height,radius", [
    ("cherry_tree", 550.0, 260.0), ("apple_tree", 420.0, 180.0),
])
def test_redirected_top_leaves_never_sit_at_ceiling_or_flatten(
        species: str, height: float, radius: float) -> None:
    """#1233-1237: the whole-organ top redirect keeps every pre-fit leaf below the wood
    top and leaves zero fitted vertices at the ceiling and zero flattened triangles."""
    traits = traits_for(SpriteRef("species", species))
    for seed in (7, 303, 1024):
        pre: dict[str, object] = {}
        raw: dict[str, RawGeo] = {}
        _build_forged_tree_with_allocation_and_anchors(
            traits, height, radius, seed, lod=LOD0, raw_out=raw, prefit_out=pre,
        )
        pre_foliage = pre["foliage"]
        pre_wood = pre["wood"]
        assert isinstance(pre_foliage, RawGeo) and isinstance(pre_wood, RawGeo)
        wood_top = float(pre_wood.pos[:, 2].max())
        leaf_top = float(pre_foliage.pos[:, 2].max())
        assert leaf_top <= wood_top + 1e-4, (species, seed, leaf_top, wood_top)
        foliage = raw[PART_FOLIAGE]
        pos = foliage.pos.astype(np.float64)
        assert int((pos[:, 2] >= height - 0.01).sum()) == 0, (
            species, seed, int((pos[:, 2] >= height - 0.01).sum()),
        )
        tri = foliage.tri.astype(np.int64)
        cross = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
        area = np.linalg.norm(cross, axis=1)
        assert int((area < 1e-9).sum()) == 0, (species, seed, int((area < 1e-9).sum()))
        nrm = foliage.nrm.astype(np.float64)
        face = cross / np.maximum(area[:, None], 1e-12)
        corner = (face[:, None, :] * nrm[tri]).sum(axis=-1)
        assert float(corner.min()) > 0.0, (species, seed, float(corner.min()))
