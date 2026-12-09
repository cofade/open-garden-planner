"""Space-colonisation broadleaf tree builder for Plant Forge (Phase 17 L3.1, #387).

Handles all ``"canopy"`` recipes (15 species + 4 category fallbacks) across
``LOD0`` (≤ 25k tris), ``LOD1`` (≤ 6k tris), and ``LOD2`` (≤ 800 tris).

Qt-free: standard library + NumPy only.
"""

from __future__ import annotations

from typing import Final

import numpy as np

from ..plant_art import recipe_for
from ..plant_art.traits3d import BranchingTraits, Traits3D
from ..scene3d.color import srgb_to_linear
from ..scene3d.mesh import MeshPart
from .assemble import (
    LEAN_REACH_MAX,
    REACH_MAX,
    fit_forged_parts,
    lean_anchor_weight,
    pin_foliage_spread,
)
from .foliage import (
    RawGeo,
    crown_leaf_budget,
    empty_geo,
    micro_leaves,
    normalize_vec,
    palette_leaf_colors,
)
from .lod import LOD0, LOD1, LOD2, lod_skeleton_budget, triangle_budget_for_lod, validate_lod
from .skeleton import Skeleton, _sample_crown_attractors, grow_skeleton
from .tube import limb_tubes


def bark_linear_rgba(branching: BranchingTraits) -> tuple[float, float, float, float]:
    """Return linear RGBA colour for ``branching`` (`bark_color` × `bark_shade`)."""
    r, g, b = srgb_to_linear(branching.bark_color)[:3]
    shade = float(branching.bark_shade)
    return (float(r) * shade, float(g) * shade, float(b) * shade, 1.0)


#: The recipe keys that give a canopy a far crop (#948). Keep in step with
#: ``accents._far_accent_colour``; the canopy sweep test calls this predicate and compares
#: its answer to the forged parts, so a one-sided change fails.
FAR_CROP_KEYS: Final[tuple[str, ...]] = (
    "fruit", "fruit2", "flowers", "clusters", "puffs", "umbels",
)


def has_far_crop(traits: Traits3D) -> bool:
    """Whether the plant has a crop ``build_far_accents`` will draw at LOD2 (#948)."""
    recipe = recipe_for(traits.sprite)
    return any(key in recipe for key in FAR_CROP_KEYS)


def build_tree_foliage_from_skeleton(
    skeleton: Skeleton,
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    rng: np.random.Generator,
    lod: int,
    wood_tris: int,
) -> RawGeo:
    """Spawn micro-leaf clusters around ``skeleton.tip_indices`` within ``lod``'s triangle budget."""
    tips = skeleton.tip_indices
    if len(tips) == 0:
        return empty_geo()

    # #948 a cropping canopy spends 64 triangles on its far crop's patches; a canopy with
    # no crop keeps the old 16 and its full foliage.
    reserve = 512 if lod == LOD0 else (128 if lod == LOD1 else (64 if has_far_crop(traits) else 16))
    max_leaves = max(1, (triangle_budget_for_lod(lod) - wood_tris - reserve) // 2)
    leaf_scale = 1.0 if lod == LOD0 else (1.6 if lod == LOD1 else 3.3)
    scale_factor = max(height_cm / 320.0, 0.35) * leaf_scale
    base_len = max(traits.leaf.length_cm * scale_factor * 1.45, 2.2)
    total_leaves, base_len = crown_leaf_budget(
        height_cm, radius_cm, traits.crown.trunk_share, base_len,
        traits.leaf.width_ratio, max_leaves,
    )
    # A tall crown can have very few terminal twigs. Sampling its seeded lobe
    # envelope prevents those few tips becoming isolated leaf pom-poms.
    leaf_pts = _sample_crown_attractors(total_leaves, height_cm, radius_cm, traits.crown, rng)
    # The silhouette's lobes must also cover the actual woody skeleton. A
    # separate random envelope alone can leave whole lateral twigs exposed.
    # Include every affordable tip exactly once, then surround those tips with
    # distributed leaves while retaining a third of the broad crown envelope.
    tip_count = min(len(tips), total_leaves)
    leaf_pts[:tip_count] = skeleton.positions[tips[:tip_count]]
    anchored = max(tip_count, int(total_leaves * 0.65))
    if anchored > tip_count:
        selected = rng.integers(0, len(tips), size=anchored - tip_count)
        leaf_pts[tip_count:anchored] = skeleton.positions[tips[selected]] + rng.normal(
            0.0, base_len * 0.48, size=(anchored - tip_count, 3),
        )

    crown_z = height_cm * (0.5 * traits.crown.trunk_share + 0.52)
    crown_center = np.array([0.0, 0.0, crown_z], dtype=np.float64)
    outward = normalize_vec(leaf_pts - crown_center[None, :])

    # Height and radial depth fractions for palette gradient + interior AO
    z_min = float(np.min(leaf_pts[:, 2]))
    z_span = max(float(np.max(leaf_pts[:, 2])) - z_min, 1.0)
    height_frac = (leaf_pts[:, 2] - z_min) / z_span
    dist_c = np.linalg.norm(leaf_pts - crown_center[None, :], axis=1)
    depth_frac = dist_c / max(float(np.max(dist_c)), 1.0)

    colors = palette_leaf_colors(
        traits.palette,
        traits.sprite,
        height_frac,
        depth_frac,
        rng,
    )

    lengths = base_len * rng.uniform(0.82, 1.22, size=total_leaves)
    widths = lengths * traits.leaf.width_ratio * (1.15 if traits.leaf.frilly else 1.0)

    droop = traits.crown.droop + (0.38 if traits.crown.shape == "weeping" else 0.0)
    return micro_leaves(
        leaf_pts,
        outward,
        lengths,
        widths,
        colors,
        rng,
        center=crown_center,
        spherize=0.74,
        droop=droop,
        cup=0.08 if traits.leaf.frilly else 0.03,
    )

def build_forged_tree(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
) -> tuple[MeshPart, ...]:
    """Build a forged broadleaf tree (`PART_WOOD`, `PART_FOLIAGE`, optional `PART_ACCENTS`)."""
    validate_lod(lod)
    rng = np.random.default_rng((int(seed) * 2654435761 + 0x9E3779B9) & 0xFFFFFFFFFFFFFFFF)
    max_nodes, attr_count, limb_sides = lod_skeleton_budget(lod, traits.branching.attractors)

    skeleton = grow_skeleton(
        height_cm,
        radius_cm,
        traits.crown,
        traits.branching,
        rng,
        max_nodes=max_nodes,
        attractors=attr_count,
    )
    wood = limb_tubes(
        skeleton,
        sides=limb_sides,
        color_rgba=bark_linear_rgba(traits.branching),
    )
    accent_geo = accents if accents is not None else empty_geo()
    foliage = build_tree_foliage_from_skeleton(
        skeleton,
        traits,
        height_cm,
        radius_cm,
        rng,
        lod,
        wood.triangle_count + accent_geo.triangle_count,
    )
    anchor = lean_anchor_weight(traits.crown.lobe_bias_strength)
    parts = fit_forged_parts(wood, foliage, accent_geo, height_cm, radius_cm,
                             structural_height=traits.deciduous,
                             anchor_weight=anchor,
                             reach_max=LEAN_REACH_MAX if anchor > 0.0 else REACH_MAX)
    # #970: a sparse far crown's box sits on diagonals; four leaves on the axes hold
    # its spread. Only LOD2 (beyond 45 m) is sparse enough to lose it, and at that
    # distance a leaf turned about the trunk is not seen.
    return pin_foliage_spread(parts) if lod == LOD2 else parts


__all__ = [
    "FAR_CROP_KEYS",
    "bark_linear_rgba",
    "build_forged_tree",
    "build_tree_foliage_from_skeleton",
    "has_far_crop",
]
