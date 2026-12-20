"""Space-colonisation broadleaf tree builder for Plant Forge (Phase 17 L3.1, #387).

Handles all ``"canopy"`` recipes (15 species + 4 category fallbacks) across
``LOD0`` (≤ 25k tris), ``LOD1`` (≤ 6k tris), and ``LOD2`` (≤ 800 tris).

Qt-free: standard library + NumPy only.
"""

from __future__ import annotations

import numpy as np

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
from .budget import (
    FAR_CROP_KEYS,
    DetailDemand,
    ForgeAllocation,
    has_far_crop,
    plan_forge_allocation,
    tree_base_leaf_length,
    tree_leaf_reserve,
)
from .foliage import (
    LEAF_TRIANGLES,
    LEAF_VERTICES,
    REFERENCE_LEAF_TRIANGLES,
    RawGeo,
    concat_geo,
    crown_leaf_budget,
    empty_geo,
    micro_leaves,
    normalize_vec,
    palette_leaf_colors,
)
from .lod import LOD0, LOD2, lod_skeleton_budget, triangle_budget_for_lod, validate_lod
from .skeleton import Skeleton, _sample_crown_attractors, grow_skeleton, tree_habit_for
from .tube import limb_tubes


def bark_linear_rgba(branching: BranchingTraits) -> tuple[float, float, float, float]:
    """Return linear RGBA colour for ``branching`` (`bark_color` × `bark_shade`)."""
    r, g, b = srgb_to_linear(branching.bark_color)[:3]
    shade = float(branching.bark_shade)
    return (float(r) * shade, float(g) * shade, float(b) * shade, 1.0)


#: The recipe keys that give a canopy a far crop (#948) and its predicate live in
#: ``budget`` and are re-exported here so the canopy sweep and callers keep one rule.


def build_tree_foliage_from_skeleton(
    skeleton: Skeleton,
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    rng: np.random.Generator,
    lod: int,
    wood_tris: int,
    *,
    planned_leaf_count: int | None = None,
    planned_leaf_length: float | None = None,
    reference_leaf_count: int | None = None,
    envelope_scale: float = 1.0,
    anchored_jitter_scale: float = 1.0,
) -> RawGeo:
    """Spawn micro-leaf clusters around ``skeleton.tip_indices`` within ``lod``'s triangle budget.

    With ``planned_leaf_count``/``planned_leaf_length`` from the immutable allocation, the
    reference crown leaves are emitted first with the original draw order and only the
    extra complete leaves allowed by spare capacity are appended (#1232)."""
    tips = skeleton.tip_indices
    if len(tips) == 0:
        return empty_geo()

    if planned_leaf_count is None or planned_leaf_length is None:
        # #948 a cropping canopy spends 64 triangles on its far crop's patches; a canopy with
        # no crop keeps the old 16 and its full foliage.
        reserve = tree_leaf_reserve(traits, lod)
        max_leaves = max(1, (triangle_budget_for_lod(lod) - wood_tris - reserve)
                         // REFERENCE_LEAF_TRIANGLES)
        base_len = tree_base_leaf_length(traits, height_cm, lod)
        total_leaves, base_len = crown_leaf_budget(
            height_cm, radius_cm, traits.crown.trunk_share, base_len,
            traits.leaf.width_ratio, max_leaves,
        )
    else:
        total_leaves = max(0, int(planned_leaf_count))
        base_len = float(planned_leaf_length)
    if total_leaves == 0:
        return empty_geo()

    crown_z = height_cm * (0.5 * traits.crown.trunk_share + 0.52)
    crown_center = np.array([0.0, 0.0, crown_z], dtype=np.float64)
    droop = traits.crown.droop + (0.38 if traits.crown.shape == "weeping" else 0.0)
    cup = 0.08 if traits.leaf.frilly else 0.03

    def emit(count: int, leaf_length: float) -> RawGeo:
        # A tall crown can have very few terminal twigs. Sampling its seeded lobe
        # envelope prevents those few tips becoming isolated leaf pom-poms.
        leaf_pts = _sample_crown_attractors(count, height_cm, radius_cm, traits.crown, rng)
        if envelope_scale != 1.0:
            # A far narrow habit carries large leaf patches at LOD2: tighten the sampled
            # envelope so the span fit does not shrink leaf coverage (#1231).
            leaf_pts[:, 0] *= float(envelope_scale)
            leaf_pts[:, 1] *= float(envelope_scale)
        # The silhouette's lobes must also cover the actual woody skeleton. A
        # separate random envelope alone can leave whole lateral twigs exposed.
        # Include every affordable tip exactly once, then surround those tips with
        # distributed leaves while retaining a third of the broad crown envelope.
        tip_count = min(len(tips), count)
        leaf_pts[:tip_count] = skeleton.positions[tips[:tip_count]]
        anchored = max(tip_count, int(count * 0.65))
        if anchored > tip_count:
            selected = rng.integers(0, len(tips), size=anchored - tip_count)
            leaf_pts[tip_count:anchored] = skeleton.positions[tips[selected]] + rng.normal(
                0.0, leaf_length * 0.48 * float(anchored_jitter_scale),
                size=(anchored - tip_count, 3),
            )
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

        lengths = leaf_length * rng.uniform(0.82, 1.22, size=count)
        widths = lengths * traits.leaf.width_ratio * (1.15 if traits.leaf.frilly else 1.0)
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
            cup=cup,
        )

    baseline = total_leaves
    if reference_leaf_count is not None:
        baseline = max(0, min(total_leaves, int(reference_leaf_count)))
    if baseline == total_leaves:
        return emit(total_leaves, base_len)
    base_geo = emit(baseline, base_len) if baseline > 0 else empty_geo()
    extra_geo = emit(total_leaves - baseline, base_len)
    return concat_geo([base_geo, extra_geo])


def build_forged_tree_with_allocation(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
    detail_demand: DetailDemand | None = None,
) -> tuple[tuple[MeshPart, ...], ForgeAllocation]:
    """Build a forged broadleaf tree and return its local immutable budget allocation."""
    validate_lod(lod)
    if detail_demand is not None and (
        detail_demand.leaf_triangles != LEAF_TRIANGLES
        or detail_demand.leaf_fallback_triangles != REFERENCE_LEAF_TRIANGLES
    ):
        raise ValueError(
            "the current leaf emitter draws the reference coarse leaf template; "
            "changed leaf template costs are planner-only until that template ships"
        )
    base_seed = (int(seed) * 2654435761 + 0x9E3779B9) & 0xFFFFFFFFFFFFFFFF
    base_rng = np.random.default_rng(base_seed)
    habit = tree_habit_for(traits.sprite)
    if habit.is_neutral():
        rng = base_rng
        fine_rng = None
        foliage_rng = base_rng
    else:
        # Separate streams for structure, fine growth and later leaves (#1231).
        structure_seed, fine_seed, leaf_seed = np.random.SeedSequence(base_seed).spawn(3)
        rng = np.random.default_rng(structure_seed)
        fine_rng = np.random.default_rng(fine_seed)
        foliage_rng = np.random.default_rng(leaf_seed)
    max_nodes, attr_count, limb_sides = lod_skeleton_budget(lod, traits.branching.attractors)

    skeleton = grow_skeleton(
        height_cm,
        radius_cm,
        traits.crown,
        traits.branching,
        rng,
        max_nodes=max_nodes,
        attractors=attr_count,
        habit=habit,
        fine_rng=fine_rng,
        lod=lod,
    )
    wood = limb_tubes(
        skeleton,
        sides=limb_sides,
        color_rgba=bark_linear_rgba(traits.branching),
        fine_sides=3,
    )
    accent_geo = accents if accents is not None else empty_geo()
    wood_tris = wood.triangle_count + accent_geo.triangle_count
    allocation = plan_forge_allocation(
        traits,
        height_cm,
        radius_cm,
        lod=lod,
        wood_triangles=wood_tris,
        wood_vertices=wood.vertex_count + accent_geo.vertex_count,
        detail_demand=detail_demand,
    )
    foliage = build_tree_foliage_from_skeleton(
        skeleton,
        traits,
        height_cm,
        radius_cm,
        foliage_rng,
        lod,
        wood_tris,
        planned_leaf_count=allocation.leaf_count,
        planned_leaf_length=allocation.reference_leaf_length_cm,
        reference_leaf_count=allocation.reference_leaf_count,
        envelope_scale=0.80 if (not habit.is_neutral() and lod == LOD2 and habit.name == "birch") else 1.0,
        anchored_jitter_scale=0.65 if (not habit.is_neutral() and lod == LOD2 and habit.name == "birch") else 1.0,
    )
    anchor = lean_anchor_weight(traits.crown.lobe_bias_strength)
    reference_vertices = allocation.reference_leaf_count * LEAF_VERTICES
    parts = fit_forged_parts(wood, foliage, accent_geo, height_cm, radius_cm,
                             structural_height=traits.deciduous,
                             anchor_weight=anchor,
                             reach_max=LEAN_REACH_MAX if anchor > 0.0 else REACH_MAX,
                             frame_vertices=reference_vertices)
    # #970: a sparse far crown's box sits on diagonals; four leaves on the axes hold
    # its spread. Only LOD2 (beyond 45 m) is sparse enough to lose it, and at that
    # distance a leaf turned about the trunk is not seen. #1232 pins only the
    # protected reference crown's leaves so extra detail never moves its spread.
    final_parts = (pin_foliage_spread(parts, leaf_limit=allocation.reference_leaf_count)
                   if lod == LOD2 else parts)
    return final_parts, allocation


def build_forged_tree(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
    detail_demand: DetailDemand | None = None,
) -> tuple[MeshPart, ...]:
    """Build a forged broadleaf tree (`PART_WOOD`, `PART_FOLIAGE`, optional `PART_ACCENTS`)."""
    parts, _allocation = build_forged_tree_with_allocation(
        traits, height_cm, radius_cm, seed, lod=lod, accents=accents,
        detail_demand=detail_demand,
    )
    return parts


__all__ = [
    "FAR_CROP_KEYS",
    "bark_linear_rgba",
    "build_forged_tree",
    "build_forged_tree_with_allocation",
    "build_tree_foliage_from_skeleton",
    "has_far_crop",
]
