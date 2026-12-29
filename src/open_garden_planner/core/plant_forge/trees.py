"""Space-colonisation broadleaf tree builder for Plant Forge (Phase 17 L3.1, #387).

Handles all ``"canopy"`` recipes (15 species + 4 category fallbacks) across
``LOD0`` (≤ 25k tris), ``LOD1`` (≤ 6k tris), and ``LOD2`` (≤ 800 tris).

Qt-free: standard library + NumPy only.
"""

from __future__ import annotations

from functools import lru_cache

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
    canopy_crop_wood_budget,
    canopy_ring_budget,
    has_far_crop,
    plan_forge_allocation,
    tree_base_leaf_length,
    tree_leaf_reserve,
)
from .foliage import (
    LEAF_PROFILE_NAMES,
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
    leaf_profile_id,
    leaf_template,
    leaf_template_cost,
    micro_leaves,
    normalize_vec,
    palette_leaf_colors,
)
from .lod import LOD0, LOD1, LOD2, lod_skeleton_budget, triangle_budget_for_lod, validate_lod
from .shoots import (
    apply_sky_shading,
    detailed_leaf_mask,
    extract_shoots,
    open_sky_openness,
    plan_leaf_placements,
)
from .skeleton import (
    _EXTENDED_HABIT_NAMES,
    Skeleton,
    _sample_crown_attractors,
    effective_layout_aspect,
    grow_skeleton,
    tree_habit_for,
)
from .tube import limb_tubes, limb_tubes_counts

#: #1233/#1235: LOD1's coarse diamond leaves on the broad apple crown are enlarged
#: by 10 % in the emitter (never in the shared allocation) so the retained primary
#: and secondary scaffold covers its LOD0 silhouette without spending extra wood
#: or blossom triangles.
_APPLE_LOD1_LEAF_SCALE = 1.10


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


def _legacy_lod2_foliage(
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
    """Unmodified far-crown proxy: four-vertex micro-leaves around real tips (#1234).

    Keeping LOD2 on its shipped builder preserves the exact coarse outline and the
    ``oak_lod2_exact`` buffer baseline while near crowns use shoot-attached templates.
    """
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


@lru_cache(maxsize=1)
def _leaf_template_pad() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Padded local template coordinates ``(x, y, z, valid)`` by profile id."""
    n_profiles = len(LEAF_PROFILE_NAMES)
    width = max(len(LEAF_TEMPLATES[name].vertices) for name in LEAF_PROFILE_NAMES)
    xs = np.zeros((n_profiles, width), dtype=np.float64)
    ys = np.zeros((n_profiles, width), dtype=np.float64)
    zs = np.zeros((n_profiles, width), dtype=np.float64)
    valid = np.zeros((n_profiles, width), dtype=bool)
    for pid, name in enumerate(LEAF_PROFILE_NAMES):
        verts = np.asarray(LEAF_TEMPLATES[name].vertices, dtype=np.float64)
        k = len(verts)
        if k == 0:
            continue
        xs[pid, :k], ys[pid, :k], zs[pid, :k] = verts[:, 0], verts[:, 1], verts[:, 2]
        valid[pid, :k] = True
    return xs, ys, zs, valid


def _leaf_template_rise(
    tip: np.ndarray,
    side: np.ndarray,
    normal: np.ndarray,
    lengths: np.ndarray,
    widths: np.ndarray,
    profile_ids: np.ndarray,
) -> np.ndarray:
    """Highest vertex rise above its root for each whole leaf organ (#1233-1237)."""
    xs_pad, ys_pad, zs_pad, valid_pad = _leaf_template_pad()
    pids = np.asarray(profile_ids, dtype=np.int64)
    xs, ys, zs, valid = (
        xs_pad[pids], ys_pad[pids], zs_pad[pids], valid_pad[pids]
    )
    rise = (
        tip[:, None, 2] * ys * lengths[:, None]
        + side[:, None, 2] * xs * widths[:, None]
        + normal[:, None, 2] * zs * widths[:, None]
    )
    return np.asarray(np.where(valid, rise, -np.inf).max(axis=1))


def _redirect_top_leaf_frames(
    base: np.ndarray,
    tip: np.ndarray,
    side: np.ndarray,
    normal: np.ndarray,
    lengths: np.ndarray,
    widths: np.ndarray,
    profile_ids: np.ndarray,
    wood_z_bounds: tuple[float, float] | None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Turn whole leaf organs sideways when their rise fills the headroom (#1233-1237).

    The actual template vertices of every organ are projected: when the highest
    vertex's rise exceeds 95 % of the remaining headroom to the raw wood top, the
    whole leaf is turned down to the same horizontal azimuth (80 % headroom max)
    with the blade's normal projected from the sky-facing hemisphere.  This keeps
    the leaf's width horizontal and its folded normals coherent instead of leaving
    a vertical blade for the final fit clamp to flatten.  The structural height
    stays authoritative; the final clamp remains a safety bound.
    """
    if wood_z_bounds is None or len(base) == 0:
        return tip, side, normal
    z_top = float(wood_z_bounds[1])
    headroom = np.maximum(z_top - base[:, 2], 0.0)
    current_rise = _leaf_template_rise(
        tip, side, normal, lengths, widths, profile_ids,
    )
    over = current_rise > 0.95 * headroom
    if not np.any(over):
        return tip, side, normal
    idx = np.flatnonzero(over)
    horiz = tip[idx, :2]
    hn = np.linalg.norm(horiz, axis=1)
    fallback = side[idx, :2]
    fn = np.linalg.norm(fallback, axis=1)
    radial = base[idx, :2]
    rn = np.linalg.norm(radial, axis=1)
    # Preserve each leaf's horizontal azimuth; vertical/degenerate axes take its
    # side frame, then its root's radial direction, then +X.
    dirs = horiz / np.maximum(hn, 1e-9)[:, None]
    dirs = np.where(
        (hn > 1e-6)[:, None],
        dirs,
        np.where(
            (fn > 1e-6)[:, None],
            fallback / np.maximum(fn, 1e-9)[:, None],
            np.where(
                (rn > 1e-6)[:, None],
                radial / np.maximum(rn, 1e-9)[:, None],
                np.array([1.0, 0.0], dtype=np.float64)[None, :],
            ),
        ),
    )
    # The blade normal keeps the original sky/underside hemisphere.
    sign = np.where(normal[idx, 2] < 0.0, -1.0, 1.0)
    xs_pad, ys_pad, zs_pad, valid_pad = _leaf_template_pad()
    pids = np.asarray(profile_ids, dtype=np.int64)[idx]
    ys_p = ys_pad[pids]
    zs_p = zs_pad[pids]
    valid_p = valid_pad[pids]
    lens = lengths[idx]
    wids = widths[idx]
    targets = 0.80 * headroom[idx]

    def rise_at(tz: np.ndarray) -> np.ndarray:
        sqrt = np.sqrt(np.maximum(1.0 - tz * tz, 0.0))
        rise = (
            tz[:, None] * ys_p * lens[:, None]
            + (sign * sqrt)[:, None] * zs_p * wids[:, None]
        )
        return np.asarray(np.where(valid_p, rise, -np.inf).max(axis=1))

    # The horizontal plane (tz=0) is the usual turn; search the largest tz whose
    # whole organ (tip rise plus folded blade) stays inside the 80 % target.
    high = np.minimum(tip[idx, 2], 0.92)
    low = np.full_like(high, -0.98)
    high_ok = rise_at(high) <= targets
    lo = low.copy()
    hi = high.copy()
    for _ in range(28):
        mid = 0.5 * (lo + hi)
        ok = rise_at(mid) <= targets
        lo = np.where(ok, mid, lo)
        hi = np.where(ok, hi, mid)
    tz = np.where(high_ok, high, lo)
    sqrt = np.sqrt(np.maximum(1.0 - tz * tz, 0.0))
    new_tip = np.column_stack([dirs[:, 0] * sqrt, dirs[:, 1] * sqrt, tz])
    new_tip = new_tip / np.maximum(
        np.linalg.norm(new_tip, axis=1, keepdims=True), 1e-9,
    )
    new_normal = np.column_stack([
        -sign * tz * dirs[:, 0],
        -sign * tz * dirs[:, 1],
        sign * sqrt,
    ])
    new_normal = new_normal / np.maximum(
        np.linalg.norm(new_normal, axis=1, keepdims=True), 1e-9,
    )
    new_side = np.cross(new_tip, new_normal)
    new_side = new_side / np.maximum(
        np.linalg.norm(new_side, axis=1, keepdims=True), 1e-9,
    )
    tip_out = tip.copy()
    side_out = side.copy()
    normal_out = normal.copy()
    tip_out[idx] = new_tip
    side_out[idx] = new_side
    normal_out[idx] = new_normal
    return tip_out, side_out, normal_out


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
    wood_z_bounds: tuple[float, float] | None = None,
) -> RawGeo:
    """Shoot-attached canopy foliage with batched recipe leaf templates (#1233/#1236).

    Every leaf root is placed on a real skeleton segment by ``shoots``; no leaf is
    scattered in empty air.  The protected reference crown is emitted first with the
    first rng stream, then any discretionary extra leaves as a second call so a higher
    demand never moves the baseline crown (#1232).  LOD2 keeps the unmodified legacy
    four-vertex proxy so the far outline and pinned baseline do not drift (#1234).
    """
    habit = tree_habit_for(traits.sprite)
    if int(lod) >= LOD2 and habit.name not in _EXTENDED_HABIT_NAMES:
        return _legacy_lod2_foliage(
            skeleton, traits, height_cm, radius_cm, rng, int(lod), wood_tris,
            planned_leaf_count=planned_leaf_count,
            planned_leaf_length=planned_leaf_length,
            reference_leaf_count=reference_leaf_count,
            envelope_scale=envelope_scale,
            anchored_jitter_scale=anchored_jitter_scale,
        )
    del envelope_scale
    del anchored_jitter_scale
    apple_lod1_leaf_scale = (
        _APPLE_LOD1_LEAF_SCALE if (lod == LOD1 and habit.name == "apple") else 1.0
    )
    tips = skeleton.tip_indices
    if len(tips) == 0:
        return empty_geo()

    if allocation is not None:
        total_leaves = max(0, int(allocation.leaf_count))
        reference_count = allocation.reference_leaf_count
        baseline_target = int(allocation.baseline_leaf_count) or int(reference_count)
        baseline_count = max(0, min(total_leaves, baseline_target))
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

    blade_chord_cm = tree_base_leaf_length(traits, height_cm, lod) * float(
        traits.leaf.width_ratio
    )
    shoots = extract_shoots(
        skeleton, traits.crown, height_cm, radius_cm, habit=habit,
        blade_chord_cm=blade_chord_cm,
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
            if baseline_count > 0:
                density = float(np.clip(count / float(baseline_count), 0.0, 1.0))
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
            detail_mask = detailed_leaf_mask(placement, shoots, n_detail)
            area_scale = np.where(detail_mask, tpl.area_scale, 1.0)
            profile_ids_arr = np.zeros(n, dtype=np.int16)
            profile_ids_arr[detail_mask] = leaf_profile_id(profile_name)
        else:
            area_scale = np.ones(n, dtype=np.float64)
            profile_ids_arr = np.zeros(n, dtype=np.int16)

        length_var = rng.uniform(0.82, 1.22, size=n)
        lengths = leaf_length * apple_lod1_leaf_scale * length_var * area_scale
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
        tip_axis, side_axis, normal_axis = _redirect_top_leaf_frames(
            pts, placement.tip_axis, placement.side, placement.normal,
            lengths, widths, profile_ids_arr, wood_z_bounds,
        )
        return batched_leaves(
            pts,
            tip_axis,
            side_axis,
            normal_axis,
            lengths,
            widths,
            colors,
            placement.phase,
            profile_ids=profile_ids_arr,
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
    wood_z_bounds: tuple[float, float] | None = None,
) -> RawGeo:
    return _build_tree_foliage_impl(
        skeleton, traits, height_cm, radius_cm, rng, lod, wood_tris,
        planned_leaf_count=planned_leaf_count,
        planned_leaf_length=planned_leaf_length,
        reference_leaf_count=reference_leaf_count,
        envelope_scale=envelope_scale,
        anchored_jitter_scale=anchored_jitter_scale,
        allocation=allocation,
        wood_z_bounds=wood_z_bounds,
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
    root_out: dict[str, np.ndarray] | None = None,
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
    # #1310: the crop wood ceiling and the extra-ring allowance are planned against
    # the wider of the measured crown and the habit's canonical frame. Both budgets
    # shrink as the crown widens, so the maximum is the conservative value: a crown no
    # wider than the habit's canonical aspect plans in the canonical (height-only)
    # frame, so an independent radius bucket cannot flip a ring/crop threshold; a wider
    # measured crown keeps its own tighter measured budget and still funds its larger
    # blossom/fruit cloud (#1233/#1237, 550x260 and 300x150). Neutral species stay
    # measured. The skeleton itself always grew in the canonical aspect frame
    # (`layout_radius`); the turn-angle scale below must use that frame unconditionally
    # so wide and neutral crowns do not flip collar/bend rings across buckets. A
    # multi-stem override takes the neutral path, so resolve the effective frame with
    # the same helper `grow_skeleton` uses.
    layout_aspect, uses_neutral_layout = effective_layout_aspect(habit, traits.branching)
    layout_radius = height_cm * layout_aspect
    budget_radius = (
        radius_cm if uses_neutral_layout else max(radius_cm, layout_radius)
    )
    wood_budget = (
        canopy_crop_wood_budget(traits, height_cm, budget_radius, lod=lod)
        if not uses_neutral_layout and habit.name == "apple" else None
    )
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
        wood_triangle_budget=wood_budget,
    )
    bark_rgba = bark_linear_rgba(traits.branching)
    style = bark_style_for(traits.sprite)
    ring_budget = 0
    if lod == LOD0:
        # #1234: extra trunk/fork/bend rings spend at most half of the #1232 spare
        # allowance and never evict the baseline seasonal units planned against the
        # un-raised wood cost (#1232/#1235).  Count the un-raised wood analytically
        # and sweep once with the allowance instead of building the same tubes twice.
        base_wood_tris, base_wood_verts = limb_tubes_counts(
            skeleton, sides=limb_sides, fine_sides=3,
        )
        ring_budget = canopy_ring_budget(
            traits, height_cm, budget_radius, lod=lod,
            wood_triangles=base_wood_tris,
            wood_vertices=base_wood_verts,
            sides=limb_sides,
        )
        if ring_budget < 2 * max(int(limb_sides), 3):
            ring_budget = 0
    wood = limb_tubes(
        skeleton,
        sides=limb_sides,
        color_rgba=bark_rgba,
        fine_sides=3,
        lod=lod,
        bark_style=style,
        ring_budget_tris=ring_budget,
        angle_xy_scale=(
            layout_radius / radius_cm if radius_cm > 0.0 else 1.0
        ),
    )
    accent_geo = accents if accents is not None else empty_geo()
    wood_z_bounds = (
        (float(wood.pos[:, 2].min()), float(wood.pos[:, 2].max()))
        if wood.vertex_count > 0 else None
    )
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
        envelope_scale=(
            0.80 if (not habit.is_neutral() and lod == LOD2 and habit.name == "birch") else 1.0
        ),
        anchored_jitter_scale=(
            0.65 if (not habit.is_neutral() and lod == LOD2 and habit.name == "birch") else 1.0
        ),
        wood_z_bounds=wood_z_bounds,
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
        # #1233-1237: the sweet cherry's stronger trunk/twig lean eases over 0.42H
        # with a smoothstep collar (wood and every attached leaf root alike).
        collar_share=0.42 if habit.name == "cherry" else 0.18,
        smooth_collar=habit.name == "cherry",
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
            if (
                fitted_foliage.leaf_vertex_offsets is None
                and fitted_foliage.vertex_count % 4 == 0
                and fitted_foliage.triangle_count == fitted_foliage.vertex_count // 2
            ):
                # The unchanged far proxy is four-vertex diamonds; expose the same
                # logical root/organ metadata as the near templates after the fit and
                # spread pin so pinning and the legacy buffers stay byte-identical
                # (#1233/#1234/#1236).
                k = fitted_foliage.vertex_count // 4
                offsets = np.arange(0, 4 * k + 1, 4, dtype=np.int64)
                fitted_foliage.leaf_vertex_offsets = offsets
                fitted_foliage.root_vertex_indices = offsets[:-1].copy()
                fitted_foliage.template_ids = np.zeros(k, dtype=np.int16)
            roots = fitted_foliage.root_vertex_indices
            if roots is not None and len(roots) and int(roots.max()) < len(fitted_foliage.pos):
                fitted_foliage.root_positions = fitted_foliage.pos[roots].copy()
            if raw_out is not None:
                raw_out["foliage"] = fitted_foliage.copy()
    baseline_leaves = (
        int(allocation.baseline_leaf_count) or int(allocation.reference_leaf_count)
    )
    reference_anchors = (
        leaf_anchor_points(fitted_foliage)[:baseline_leaves]
        if fitted_foliage is not None else np.zeros((0, 3), dtype=np.float64)
    )
    if root_out is not None:
        if (
            fitted_foliage is not None
            and fitted_foliage.root_positions is not None
            and len(fitted_foliage.root_positions)
        ):
            roots = np.asarray(fitted_foliage.root_positions, dtype=np.float64)
        else:
            roots = np.zeros((0, 3), dtype=np.float64)
        root_out["root_anchors"] = roots[:baseline_leaves].copy()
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
