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
    NO_DETAIL_DEMAND,
    DetailDemand,
    ForgeAllocation,
    canopy_wood_detail_spare,
    has_far_crop,
    plan_forge_allocation,
    tree_base_leaf_length,
    tree_leaf_reserve,
)
from .foliage import (
    LEAF_TEMPLATES,
    LEAF_TRIANGLES,
    LEAF_VERTICES,
    REFERENCE_LEAF_TRIANGLES,
    RawGeo,
    batched_leaves,
    concat_geo,
    crown_leaf_budget,
    empty_geo,
    leaf_anchor_points,
    leaf_profile_for_traits,
    leaf_template,
    leaf_template_cost,
    palette_leaf_colors,
)
from .lod import LOD0, LOD1, LOD2, lod_skeleton_budget, triangle_budget_for_lod, validate_lod
from .shoots import (
    apply_sky_shading,
    extract_shoots,
    open_sky_openness,
    plan_leaf_placements,
)
from .skeleton import Skeleton, grow_skeleton, tree_habit_for
from .tube import limb_tubes


def bark_linear_rgba(branching: BranchingTraits) -> tuple[float, float, float, float]:
    """Return linear RGBA colour for ``branching`` (`bark_color` × `bark_shade`)."""
    r, g, b = srgb_to_linear(branching.bark_color)[:3]
    shade = float(branching.bark_shade)
    return (float(r) * shade, float(g) * shade, float(b) * shade, 1.0)


def bark_style_for(sprite: object) -> str:
    """Private circumferential bark family of a resolved canopy sprite (#1234)."""
    name = getattr(sprite, "name", "")
    if name == "oak":
        return "oak"
    if name == "birch":
        return "birch"
    return "generic"


#: The recipe keys that give a canopy a far crop (#948) and its predicate live in
#: ``budget`` and are re-exported here so the canopy sweep and callers keep one rule.


def _build_tree_foliage_impl(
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
    allocation: ForgeAllocation | None = None,
    leaf_profile: str = "diamond",
    reference_detailed_count: int = 0,
    extra_detailed_count: int = 0,
) -> RawGeo:
    """Shoot-attached canopy foliage with batched recipe leaf templates (#1233/#1236).

    Every leaf root is placed on a real skeleton segment by ``shoots``; no leaf is
    scattered in empty air.  The protected reference crown is emitted first with the
    first rng stream, then any discretionary extra leaves as a second call so a higher
    demand never moves the baseline crown (#1232).
    """
    del envelope_scale
    del anchored_jitter_scale
    tips = skeleton.tip_indices
    if len(tips) == 0:
        return empty_geo()

    if allocation is not None:
        total_leaves = max(0, int(allocation.leaf_count))
        reference_count = allocation.reference_leaf_count
        baseline_count = max(0, min(total_leaves, int(reference_count)))
        base_len = float(allocation.reference_leaf_length_cm)
        leaf_profile = allocation.leaf_profile
        reference_detailed_count = allocation.reference_detailed_leaf_count
        extra_detailed_count = allocation.extra_detailed_leaf_count
    elif planned_leaf_count is None or planned_leaf_length is None:
        reserve = tree_leaf_reserve(traits, lod)
        max_leaves = max(
            1,
            (triangle_budget_for_lod(lod) - wood_tris - reserve)
            // REFERENCE_LEAF_TRIANGLES,
        )
        base_len = tree_base_leaf_length(traits, height_cm, lod)
        total_leaves, base_len = crown_leaf_budget(
            height_cm, radius_cm, traits.crown.trunk_share, base_len,
            traits.leaf.width_ratio, max_leaves,
        )
        baseline_count = total_leaves
        reference_count = total_leaves
    else:
        total_leaves = max(0, int(planned_leaf_count))
        base_len = float(planned_leaf_length)
        reference_count = (
            total_leaves if reference_leaf_count is None
            else max(0, int(reference_leaf_count))
        )
        baseline_count = max(0, min(total_leaves, reference_count))

    if total_leaves == 0:
        return empty_geo()

    habit = tree_habit_for(traits.sprite)
    shoots = extract_shoots(
        skeleton, traits.crown, height_cm, radius_cm, habit=habit,
    )

    crown_z = height_cm * (0.5 * traits.crown.trunk_share + 0.52)
    crown_center = np.array([0.0, 0.0, crown_z], dtype=np.float64)

    def emit(count: int, detailed_target: int, leaf_length: float) -> RawGeo:
        if count <= 0:
            return empty_geo()
        placement = plan_leaf_placements(
            shoots, count, height_cm, radius_cm, rng,
            crown=traits.crown, habit=habit,
        )
        n = placement.count
        if n == 0:
            return empty_geo()

        pts = placement.base
        z_min = float(np.min(pts[:, 2]))
        z_span = max(float(np.max(pts[:, 2])) - z_min, 1.0)
        height_frac = (pts[:, 2] - z_min) / z_span
        dist_c = np.linalg.norm(pts - crown_center[None, :], axis=1)
        depth_frac = dist_c / max(float(np.max(dist_c)), 1.0)
        colors = palette_leaf_colors(
            traits.palette, traits.sprite, height_frac, depth_frac, rng,
        )
        # #1237: restrained baked depth from the bounded shoot occupancy grid, scaled by
        # crown density and static sparse-flower leaf density.  It stays in linear vertex
        # colour only; sparse states soften instead of blackening.
        sky_strength = 0.08 if lod == LOD0 else (0.04 if lod == LOD1 else 0.0)
        if sky_strength > 0.0 and n > 1:
            sky_open = open_sky_openness(pts, placement.shoot_index)
            density = 1.0
            if reference_count > 0:
                density = float(np.clip(count / float(reference_count), 0.0, 1.0))
            bloom_density = getattr(traits, "bloom_leaf_density", 1.0)
            sparse = float(np.clip(float(bloom_density), 0.0, 1.0))
            density *= sparse
            if density > 0.0:
                colors = apply_sky_shading(
                    colors, sky_open, strength=sky_strength, density=density,
                )

        n_detail = max(0, min(n, int(detailed_target)))
        profile_name = (
            leaf_profile
            if n_detail > 0 and leaf_profile in LEAF_TEMPLATES
            and leaf_profile != "diamond"
            else "diamond"
        )
        if profile_name != "diamond":
            tpl = leaf_template(profile_name)
            rank_order = np.lexsort((np.arange(n), -placement.rank_score))
            detail_mask = np.zeros(n, dtype=bool)
            detail_mask[rank_order[:n_detail]] = True
            area_scale = np.where(detail_mask, tpl.area_scale, 1.0)
            profiles_arr = np.full(n, "diamond", dtype=object)
            profiles_arr[detail_mask] = profile_name
            profile_list = profiles_arr.tolist()
        else:
            area_scale = np.ones(n, dtype=np.float64)
            profile_list = ["diamond"] * n

        length_var = rng.uniform(0.82, 1.22, size=n)
        lengths = leaf_length * length_var * area_scale
        # Never let a low hanging willow/leaf strand pass below local soil; shorten the
        # offending leaves before emission so they are not flattened at z = 0 (#1235).
        tip_z = pts[:, 2] + placement.tip_axis[:, 2] * lengths
        margin = max(0.05, 0.0005 * float(height_cm))
        bad = tip_z < margin
        if np.any(bad):
            down = np.maximum(-placement.tip_axis[:, 2], 1e-6)
            safe_len = np.maximum((pts[:, 2] - margin) / down, 0.10 * lengths)
            lengths = np.where(bad, np.minimum(lengths, safe_len), lengths)
        widths = lengths * traits.leaf.width_ratio * (1.15 if traits.leaf.frilly else 1.0)
        return batched_leaves(
            pts,
            placement.tip_axis,
            placement.side,
            placement.normal,
            lengths,
            widths,
            colors,
            placement.phase,
            profiles=profile_list,
            spherize=0.38,
            parent_indices=placement.parent_segment,
            group_ids=placement.branch_id,
        )

    if baseline_count <= 0:
        return emit(total_leaves, reference_detailed_count + extra_detailed_count, base_len)
    if baseline_count >= total_leaves:
        return emit(total_leaves, reference_detailed_count, base_len)
    base_geo = emit(baseline_count, reference_detailed_count, base_len)
    extra_geo = emit(total_leaves - baseline_count, extra_detailed_count, base_len)
    return concat_geo([base_geo, extra_geo])


# Public name keeps the documented signature; extra keyword arguments are optional.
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
    allocation: ForgeAllocation | None = None,
) -> RawGeo:
    return _build_tree_foliage_impl(
        skeleton, traits, height_cm, radius_cm, rng, lod, wood_tris,
        planned_leaf_count=planned_leaf_count,
        planned_leaf_length=planned_leaf_length,
        reference_leaf_count=reference_leaf_count,
        envelope_scale=envelope_scale,
        anchored_jitter_scale=anchored_jitter_scale,
        allocation=allocation,
    )


def _validate_detail_demand(traits: Traits3D, lod: int, demand: DetailDemand) -> None:
    """Refuse a template cost the resolved leaf emitter cannot draw (#1232/#1236)."""
    if demand == NO_DETAIL_DEMAND or demand.leaf_triangles == LEAF_TRIANGLES:
        return
    recipe_profile = leaf_profile_for_traits(traits) if lod == LOD0 else "diamond"
    expected_template = (
        leaf_template_cost(recipe_profile)[0] if lod == LOD0 else LEAF_TRIANGLES
    )
    if (
        lod != LOD0
        or demand.leaf_triangles != expected_template
        or demand.leaf_fallback_triangles != REFERENCE_LEAF_TRIANGLES
    ):
        raise ValueError(
            "the current leaf emitter draws the resolved recipe leaf template; "
            "changed leaf template costs must match that template at LOD0"
        )


def _build_forged_tree_with_allocation_and_anchors(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
    detail_demand: DetailDemand | None = None,
    raw_out: dict[str, RawGeo] | None = None,
    prefit_out: dict[str, object] | None = None,
) -> tuple[tuple[MeshPart, ...], ForgeAllocation, np.ndarray]:
    """Build a broadleaf tree with its allocation and fitted reference leaf anchors.

    ``raw_out`` optionally receives the fitted logical-geometry copies (wood, foliage,
    accents) for root/anchor diagnostics (#1233, #1236).  ``prefit_out`` (private
    diagnostics) receives the skeleton and the pre-fit raw buffers so a test can replay
    the fit transform on the parent skeleton (#1233).
    """
    validate_lod(lod)
    demand = NO_DETAIL_DEMAND if detail_demand is None else detail_demand
    if not isinstance(demand, DetailDemand):
        raise TypeError("detail_demand must be a DetailDemand or None")
    _validate_detail_demand(traits, lod, demand)
    base_seed = (int(seed) * 2654435761 + 0x9E3779B9) & 0xFFFFFFFFFFFFFFFF
    base_rng = np.random.default_rng(base_seed)
    habit = tree_habit_for(traits.sprite)
    if habit.is_neutral():
        rng = base_rng
        fine_rng = None
        foliage_rng = base_rng
    else:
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
    bark_rgba = bark_linear_rgba(traits.branching)
    style = bark_style_for(traits.sprite)
    wood = limb_tubes(
        skeleton,
        sides=limb_sides,
        color_rgba=bark_rgba,
        fine_sides=3,
        lod=lod,
        bark_style=style,
    )
    if lod == LOD0:
        # #1234: extra trunk/fork/bend rings spend at most half of the #1232 spare
        # allowance, after the reference crown and baseline seasonal units are protected.
        wood_spare = canopy_wood_detail_spare(
            traits, height_cm, radius_cm, lod=lod,
            wood_triangles=wood.triangle_count,
            wood_vertices=wood.vertex_count,
        )
        ring_budget = max(0, wood_spare // 2)
        if ring_budget >= 2 * max(int(limb_sides), 3):
            detailed_wood = limb_tubes(
                skeleton,
                sides=limb_sides,
                color_rgba=bark_rgba,
                fine_sides=3,
                lod=lod,
                bark_style=style,
                ring_budget_tris=ring_budget,
            )
            if detailed_wood.triangle_count > wood.triangle_count:
                wood = detailed_wood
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
    foliage = _build_tree_foliage_impl(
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
        allocation=allocation,
    )
    if prefit_out is not None:
        prefit_out["skeleton"] = skeleton
        prefit_out["wood"] = wood.copy()
        prefit_out["foliage"] = foliage.copy()
    anchor = lean_anchor_weight(traits.crown.lobe_bias_strength)
    reference_vertices = allocation.reference_leaf_vertex_count or (
        allocation.reference_leaf_count * LEAF_VERTICES
    )
    fitted_raw: dict[str, RawGeo] = {} if raw_out is None else raw_out
    parts = fit_forged_parts(
        wood, foliage, accent_geo, height_cm, radius_cm,
        structural_height=traits.deciduous,
        anchor_weight=anchor,
        reach_max=LEAN_REACH_MAX if anchor > 0.0 else REACH_MAX,
        frame_vertices=reference_vertices,
        raw_out=fitted_raw,
    )
    # #970 / #1232: pin only the protected reference crown's farthest leaves.
    final_parts = (
        pin_foliage_spread(
            parts,
            leaf_limit=allocation.reference_leaf_count,
            leaf_vertex_offsets=foliage.leaf_vertex_offsets,
        )
        if lod == LOD2 else parts
    )
    fitted_foliage = fitted_raw.get("foliage")
    if fitted_foliage is not None and lod == LOD2:
        # Far-crop anchors must follow the spread-pinned LOD2 proxy, not the pre-pin fit,
        # and the recorded logical roots follow the same final positions (#1233/#1236).
        pinned = next((p.mesh for p in final_parts if p.name == "foliage"), None)
        if pinned is not None and pinned.vertex_count == fitted_foliage.vertex_count:
            fitted_foliage = fitted_foliage.copy()
            fitted_foliage.pos = pinned.positions.copy()
            roots = fitted_foliage.root_vertex_indices
            if roots is not None and len(roots) and int(roots.max()) < len(fitted_foliage.pos):
                fitted_foliage.root_positions = fitted_foliage.pos[roots].copy()
            if raw_out is not None:
                raw_out["foliage"] = fitted_foliage.copy()
    reference_anchors = (
        leaf_anchor_points(fitted_foliage)[:allocation.reference_leaf_count]
        if fitted_foliage is not None else np.zeros((0, 3), dtype=np.float64)
    )
    return final_parts, allocation, reference_anchors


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
    parts, allocation, _anchors = _build_forged_tree_with_allocation_and_anchors(
        traits, height_cm, radius_cm, seed, lod=lod, accents=accents,
        detail_demand=detail_demand,
    )
    return parts, allocation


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
    "bark_style_for",
    "build_forged_tree",
    "build_forged_tree_with_allocation",
    "build_tree_foliage_from_skeleton",
    "has_far_crop",
]
