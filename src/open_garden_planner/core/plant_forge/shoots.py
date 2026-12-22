"""Shoot-attached canopy foliage planning for Plant Forge (#1233, #1235, #1237).

The old broadleaf emitter scattered a part of its crown in a sampled envelope,
independent of the drawn wood.  This module turns a grown ``Skeleton`` into a compact
array of candidate shoots (each a final branch segment with a stable primary-limb id,
parent segment, endpoint, tangent, order and length) and puts every leaf root onto one
of those segments.  Everything is local centimetres, Z up, deterministic, and free of
camera, sunlight or frame state.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

import numpy as np

from ..plant_art.traits3d import CrownTraits
from .foliage import _LEAF_LINEAR_MAX, _LEAF_LINEAR_MIN, normalize_vec
from .skeleton import Skeleton, TreeHabit

#: Above this tangent verticality a deterministic fallback side axis is used.
_VERTICAL_EPS: Final[float] = 1e-4


def _safe_frame(tangents: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return right-handed perpendicular ``(side, up_perp)`` arrays for tangents."""
    t = normalize_vec(tangents)
    up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    side = np.cross(t, up)
    n = np.linalg.norm(side, axis=1, keepdims=True)
    near_vertical = n[:, 0] < _VERTICAL_EPS
    if np.any(near_vertical):
        side[near_vertical] = np.cross(
            t[near_vertical], np.array([1.0, 0.0, 0.0], dtype=np.float64)
        )
        n = np.linalg.norm(side, axis=1, keepdims=True)
        still = n[:, 0] < _VERTICAL_EPS
        if np.any(still):
            side[still] = np.cross(
                t[still], np.array([0.0, 1.0, 0.0], dtype=np.float64)
            )
            n = np.linalg.norm(side, axis=1, keepdims=True)
    side = side / np.maximum(n, 1e-9)
    up_perp = np.cross(side, t)
    up_perp = normalize_vec(up_perp)
    flip = up_perp[:, 2] < 0.0
    if np.any(flip):
        up_perp[flip] = -up_perp[flip]
        side[flip] = -side[flip]
    return side, up_perp


@dataclass(frozen=True)
class ShootField:
    """Compact array of candidate leafy shoots built from final skeleton segments.

    Each row is one final segment ``parent -> child``. ``parent_segment`` is the
    child node index identifying the segment; ``branch_id`` is the primary limb this
    segment belongs to and is shared with LOD1 for the normalized habit plans.
    """

    base: np.ndarray             # (S, 3) segment start (cm, local Z-up)
    endpoint: np.ndarray         # (S, 3) segment end
    tangent: np.ndarray          # (S, 3) unit tangent
    side: np.ndarray             # (S, 3) perpendicular frame axis
    up: np.ndarray               # (S, 3) perpendicular upward-ish axis
    length: np.ndarray           # (S,) cm
    branch_id: np.ndarray        # (S,) int32 primary limb id
    parent_segment: np.ndarray   # (S,) int32 child skeleton node id
    base_param: np.ndarray       # (S,) float64 start parameter (0)
    order: np.ndarray            # (S,) int32 branch order
    terminal: np.ndarray         # (S,) bool true skeleton terminal segment
    exposure: np.ndarray         # (S,) float64 relative crown exposure
    score: np.ndarray            # (S,) float64 deterministic ranking score

    @property
    def count(self) -> int:
        return int(len(self.base))


@dataclass(frozen=True)
class LeafPlacement:
    """Every leaf root and frame on actual branch segments (#1233)."""

    base: np.ndarray            # (N, 3) root point on the parent segment centreline
    tip_axis: np.ndarray        # (N, 3) leaf growth axis
    side: np.ndarray            # (N, 3) leaf side frame
    normal: np.ndarray          # (N, 3) coherent spray normal
    shoot_index: np.ndarray     # (N,) int64 index into ShootField
    branch_id: np.ndarray       # (N,) int64 primary limb
    parent_segment: np.ndarray  # (N,) int64 child skeleton node id of the segment
    parameter: np.ndarray       # (N,) float64 along the parent segment
    exposure: np.ndarray        # (N,) float64 shoot exposure
    terminal: np.ndarray        # (N,) bool on a true terminal segment
    rank_score: np.ndarray      # (N,) float64 stable detail ranking
    phase: np.ndarray           # (N,) coherent per-shoot wind phase

    @property
    def count(self) -> int:
        return int(len(self.base))


def _empty_shoot_field() -> ShootField:
    e3 = np.zeros((0, 3), dtype=np.float64)
    ef = np.zeros((0,), dtype=np.float64)
    ei = np.zeros((0,), dtype=np.int32)
    eb = np.zeros((0,), dtype=bool)
    return ShootField(e3, e3, e3, e3, e3, ef, ei, ei, ef, ei, eb, ef, ef)


def extract_shoots(
    skeleton: Skeleton,
    crown: CrownTraits,
    height_cm: float,
    radius_cm: float,
    *,
    habit: TreeHabit | None = None,
) -> ShootField:
    """Build the candidate shoot array from the final skeleton segments (#1233)."""
    pos = np.asarray(skeleton.positions, dtype=np.float64)
    parent = np.asarray(skeleton.parents, dtype=np.int64)
    order = np.asarray(skeleton.order, dtype=np.int64)
    n = len(pos)
    if n < 2:
        return _empty_shoot_field()

    has_child = np.zeros(n, dtype=bool)
    has_child[parent[1:]] = True

    # Primary limb id: the first order>=1 child of the trunk gets an id in skeleton
    # node order; descendants inherit it, so LOD0/LOD1 work on the same limbs.
    limb_of = np.zeros(n, dtype=np.int32)
    next_limb = 1
    for i in range(1, n):
        p = int(parent[i])
        if order[p] == 0 and order[i] >= 1 and limb_of[p] == 0 and limb_of[i] == 0:
            limb_of[i] = next_limb
            next_limb += 1
        else:
            limb_of[i] = limb_of[p] if limb_of[p] != 0 else 0

    min_z = max(height_cm * 0.04, height_cm * min(float(crown.trunk_share) * 0.65, 0.16))
    trunk_leaf_z = height_cm * max(float(crown.trunk_share) * 0.75, 0.28)
    selected: list[int] = []
    for i in range(1, n):
        p = int(parent[i])
        # A true terminal is always a candidate so no woody tip is left bare.
        if not has_child[i] and order[i] >= 1:
            selected.append(i)
        elif order[i] >= 1:
            if float(pos[i, 2]) >= min_z or float(pos[p, 2]) >= min_z:
                selected.append(i)
        elif float(pos[i, 2]) >= trunk_leaf_z:
            # The upper leader carries its crown top; never the bare lower trunk.
            selected.append(i)
    if not selected:
        selected = list(range(1, n))

    child = np.asarray(selected, dtype=np.int64)
    pnode = parent[child]
    base = pos[pnode]
    endpoint = pos[child]
    vec = endpoint - base
    length = np.linalg.norm(vec, axis=1)
    keep = length > 1e-6
    child, pnode, base, endpoint, vec, length = (
        child[keep], pnode[keep], base[keep], endpoint[keep], vec[keep], length[keep]
    )
    if len(child) == 0:
        return _empty_shoot_field()
    tangent = normalize_vec(vec)
    side, up = _safe_frame(tangent)
    order_s = order[child].astype(np.int32)
    branch_id = limb_of[child].astype(np.int32)
    terminal = ~has_child[child]
    mid = base + vec * 0.5
    z_lo = float(mid[:, 2].min()) if len(mid) else 0.0
    z_hi = float(mid[:, 2].max()) if len(mid) else height_cm
    z_span = max(z_hi - z_lo, 1.0)
    r_norm = np.clip(np.hypot(mid[:, 0], mid[:, 1]) / max(radius_cm, 1e-6), 0.0, 1.25)
    z_norm = np.clip((mid[:, 2] - z_lo) / z_span, 0.0, 1.0)
    if habit is not None and habit.name == "japanese_maple":
        # Every staggered lateral pad carries its own fan; do not let the upper
        # tiers starve the low ones of leaves (#1235).
        exposure = np.clip(0.24 + 0.58 * r_norm + 0.10 * z_norm + 0.12 * terminal, 0.0, 1.4)
    else:
        exposure = np.clip(0.24 + 0.46 * r_norm + 0.30 * z_norm + 0.12 * terminal, 0.0, 1.4)
    score = length * (0.18 + exposure**2.1) * np.where(terminal, 1.65, 0.78)
    if habit is not None and habit.name == "birch":
        score *= np.where(terminal, 1.25, 1.0)
    return ShootField(
        base=base, endpoint=endpoint, tangent=tangent, side=side, up=up,
        length=length, branch_id=branch_id,
        parent_segment=child.astype(np.int32),
        base_param=np.zeros(len(child), dtype=np.float64),
        order=order_s, terminal=terminal, exposure=exposure, score=score,
    )


def distribute_leaf_counts(shoots: ShootField, leaf_count: int) -> np.ndarray:
    """Deterministic whole-leaf counts per shoot (#1233).

    Every terminal receives a leaf first, then every viable shoot one where the
    budget allows; the remaining crown is divided by exposed length and relative
    crown position using a largest-remainder split (no RNG, stable across LODs).
    """
    s = shoots.count
    counts = np.zeros(s, dtype=np.int64)
    total = max(0, int(leaf_count))
    if s == 0 or total == 0:
        return counts
    if total < s:
        priority = (shoots.terminal.astype(np.float64) * 1e6
                    + shoots.exposure * 1e3 + shoots.length)
        chosen = np.argsort(-priority, kind="stable")[:total]
        counts[chosen] = 1
        return counts

    counts[:] = 1
    remaining = total - s
    if remaining <= 0:
        return counts
    weights = shoots.length * (0.10 + shoots.exposure**2.4) * np.where(
        shoots.terminal, 1.55, 0.72
    )
    weights = np.maximum(weights, 1e-9)
    quota = remaining * weights / float(weights.sum())
    extra = np.floor(quota).astype(np.int64)
    leftover = remaining - int(extra.sum())
    if leftover > 0:
        remainders = quota - extra
        order = np.lexsort((np.arange(s), -remainders))
        extra[order[:leftover]] += 1
    counts += extra
    return counts


def _empty_placement() -> LeafPlacement:
    e3 = np.zeros((0, 3), dtype=np.float64)
    ef = np.zeros((0,), dtype=np.float64)
    eb = np.zeros((0,), dtype=bool)
    ei = np.zeros((0,), dtype=np.int64)
    return LeafPlacement(e3, e3, e3, e3, ei, ei, ei, ef, ef, eb, ef, ef)


def plan_leaf_placements(
    shoots: ShootField,
    leaf_count: int,
    height_cm: float,
    radius_cm: float,
    rng: np.random.Generator,
    *,
    crown: CrownTraits,
    habit: TreeHabit | None,
) -> LeafPlacement:
    """Place every leaf root on a shoot centreline and build coherent leaf frames."""
    del radius_cm
    counts = distribute_leaf_counts(shoots, leaf_count)
    total = int(counts.sum())
    if total == 0:
        return _empty_placement()

    shoot_idx = np.repeat(np.arange(shoots.count, dtype=np.int64), counts)
    params = np.empty(total, dtype=np.float64)
    cursor = 0
    for si in np.flatnonzero(counts):
        c = int(counts[si])
        if c == 1:
            params[cursor] = 1.0 if shoots.terminal[si] else 0.72
        else:
            lo = 0.20 if shoots.terminal[si] else 0.16
            vals = np.linspace(lo, 1.0, c, dtype=np.float64)
            if not shoots.terminal[si]:
                vals = vals * 0.92
            params[cursor:cursor + c] = vals
        cursor += c

    base = (shoots.base[shoot_idx]
            + (shoots.endpoint[shoot_idx] - shoots.base[shoot_idx]) * params[:, None])
    tangent = shoots.tangent[shoot_idx]
    side = shoots.side[shoot_idx]
    up = shoots.up[shoot_idx]
    parent_segment = shoots.parent_segment[shoot_idx]
    branch_id = shoots.branch_id[shoot_idx]

    # A stable per-shoot phase and coherent limb tilt; never camera/sun dependent.
    phase_raw = (branch_id.astype(np.float64) * 2.399963229728653
                 + parent_segment.astype(np.float64) * 0.713521
                 + shoots.exposure[shoot_idx] * 1.7)
    phase = np.mod(phase_raw, 1.0)
    local_index = np.concatenate([np.arange(int(c), dtype=np.float64)
                                  for c in counts if c > 0])
    div_sign = np.where((local_index % 2.0) == 0.0, 1.0, -1.0)

    crown_center = np.array(
        [0.0, 0.0, height_cm * (0.30 + 0.5 * float(crown.trunk_share))],
        dtype=np.float64,
    )
    radial = base[:, :2] - crown_center[None, :2]
    rn = np.linalg.norm(radial, axis=1, keepdims=True)
    safe_rad = np.where(
        rn > 1e-6,
        radial / np.maximum(rn, 1e-9),
        side[:, :2],
    )
    horiz_out = normalize_vec(np.column_stack([safe_rad[:, 0], safe_rad[:, 1],
                                                np.zeros(total)]))
    out = horiz_out - (horiz_out * tangent).sum(axis=1, keepdims=True) * tangent
    out = normalize_vec(np.where(
        np.linalg.norm(out, axis=1, keepdims=True) > 1e-5, out, up
    ))
    up_vec = np.array([0.0, 0.0, 1.0], dtype=np.float64)[None, :]

    profile = habit.name if (habit is not None and not habit.is_neutral()) else "neutral"
    weeping = crown.shape == "weeping" and profile == "willow"
    jitter = rng.normal(0.0, 0.10, size=(total, 3))
    tilt_group = np.cos(phase)[:, None] * side + 0.65 * np.sin(phase)[:, None] * up
    # Crown droop is authoritative for every profile so custom recipe overrides always
    # change the forged canopy, not only the skeleton (#1235).
    droop = float(np.clip(crown.droop, 0.0, 1.0))
    weeping_extra = (
        0.0 if (crown.shape == "weeping" and profile == "willow")
        else (0.34 if crown.shape == "weeping" else 0.0)
    )

    if profile == "willow" and weeping:
        # Hanging curtains follow the real descending arm; alternate side leaves.
        div = side * (0.28 * div_sign[:, None]) + up * (0.10 * div_sign[:, None])
        hang = 0.88 * droop
        tip = (tangent * 0.55 - up_vec * hang
               + horiz_out * 0.18 + div + jitter * 0.65)
        leaf_n = normalize_vec(horiz_out * 0.72 + up_vec * 0.42 + jitter * 0.55)
    elif profile == "japanese_maple":
        # Staggered lateral fans: horizontal pads with ascending fine ends.
        div = side * (0.42 * div_sign[:, None])
        lift = 0.16 - 0.45 * droop
        tip = (tangent * 0.58 + horiz_out * 0.42 + div
               + up_vec * lift + jitter * 0.7)
        leaf_n = normalize_vec(horiz_out * 0.42 + up_vec * 0.80 + jitter * 0.5)
    elif profile == "apple":
        # Broad irregular orchard scaffold; alternating outward fruiting sprays.
        div = side * (0.38 * div_sign[:, None])
        lift = 0.04 - 0.45 * droop - weeping_extra
        tip = (tangent * 0.66 + horiz_out * 0.46 + div
               + up_vec * lift + jitter * 0.85)
        leaf_n = normalize_vec(horiz_out * 0.50 + up_vec * 0.68 + jitter * 0.5)
    elif profile == "cherry":
        # More ascending than apple; terminal runs lift before bloom too.
        div = side * (0.32 * div_sign[:, None])
        lift = 0.25 - 0.45 * droop - weeping_extra
        tip = (tangent * 0.62 + horiz_out * 0.36 + div
               + up_vec * lift + jitter * 0.8)
        leaf_n = normalize_vec(horiz_out * 0.42 + up_vec * 0.75 + jitter * 0.5)
    elif profile == "oak":
        # Broad fans with irregular scallops and strong lateral reach.
        div = side * (0.46 * div_sign[:, None])
        lift = 0.10 - 0.50 * droop - weeping_extra
        tip = (tangent * 0.74 + horiz_out * 0.34 + div
               + up_vec * lift + jitter * 0.85)
        leaf_n = normalize_vec(horiz_out * 0.46 + up_vec * 0.72 + jitter * 0.5)
    elif profile == "birch":
        # Transparent hanging sprays; the habitual droop is already in the skeleton.
        div = side * (0.26 * div_sign[:, None])
        lift = -0.12 - 0.55 * droop - weeping_extra
        tip = (tangent * 0.78 + horiz_out * 0.20 + div
               + up_vec * lift + jitter * 0.7)
        leaf_n = normalize_vec(horiz_out * 0.58 + up_vec * 0.58 + jitter * 0.5)
    else:
        div = side * (0.36 * div_sign[:, None])
        lift = 0.12 - 0.45 * droop - weeping_extra
        tip = (tangent * 0.72 + horiz_out * 0.36 + div
               + up_vec * lift + jitter * 0.85)
        leaf_n = normalize_vec(horiz_out * 0.50 + up_vec * 0.68 + jitter * 0.5)

    tip_axis = normalize_vec(tip + 0.10 * tilt_group)
    normal = normalize_vec(leaf_n)
    leaf_side = normalize_vec(np.cross(tip_axis, normal))
    rank_score = (shoots.exposure[shoot_idx].astype(np.float64)
                  + 0.18 * shoots.terminal[shoot_idx].astype(np.float64)
                  + 0.12 * params)
    return LeafPlacement(
        base=base.astype(np.float64),
        tip_axis=tip_axis.astype(np.float64),
        side=leaf_side.astype(np.float64),
        normal=normal.astype(np.float64),
        shoot_index=shoot_idx.astype(np.int64),
        branch_id=branch_id.astype(np.int64),
        parent_segment=parent_segment.astype(np.int64),
        parameter=params.astype(np.float64),
        exposure=shoots.exposure[shoot_idx].astype(np.float64),
        terminal=shoots.terminal[shoot_idx].astype(bool),
        rank_score=rank_score.astype(np.float64),
        phase=phase.astype(np.float64),
    )


# ── #1237: bounded crown openness from a fixed shoot grid ────────────────────


#: Fixed grid resolution per axis for the baked canopy openness (no pairwise search).
OPEN_SKY_GRID: Final[int] = 12
#: Bounded steps and directions sampled from each shoot group.
OPEN_SKY_STEPS: Final[int] = 6
#: Directions: above, then four horizontal sides (all component magnitudes 1).
OPEN_SKY_DIRECTIONS: Final[np.ndarray] = np.asarray(
    [
        [0.0, 0.0, 1.0],
        [1.0, 0.0, 0.0],
        [-1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0],
        [0.0, -1.0, 0.0],
    ],
    dtype=np.float64,
)


def open_sky_openness(
    points: np.ndarray,
    group_ids: np.ndarray,
    *,
    grid_size: int = OPEN_SKY_GRID,
    steps: int = OPEN_SKY_STEPS,
) -> np.ndarray:
    """Bounded open-sky fraction per point/group from a fixed occupancy grid (#1237).

    ``points`` are local leaf/shoot roots.  The crown's bounds in a principal-axis frame
    fill a ``grid_size`` cube of occupied samples; each group (a shoot) casts a handful
    of fixed rays (up and four horizontal sides) through that grid, so the cost is a
    bounded lookup, never a pairwise leaf or per-frame search.  Returns values in
    ``[0, 1]``: 1 is open air, 0 deeply enclosed.  Empty input returns an empty array;
    a degenerate extent has no blocker beyond the origin so it is open.  The mapping is
    translation invariant and consistent under arbitrary yaw rotations about Z."""
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    n = len(pts)
    if n == 0:
        return np.zeros(0, dtype=np.float64)
    groups = np.asarray(group_ids, dtype=np.int64).reshape(-1)
    if len(groups) != n:
        raise ValueError("group_ids must have one entry per point")
    # A tiny flat crown gets no invented self-occlusion.
    if float((pts.max(axis=0) - pts.min(axis=0)).max()) <= 1e-5:
        return np.ones(n, dtype=np.float64)
    grid = max(int(grid_size), 3)
    steps = max(int(steps), 1)

    # Rotation consistency: align the horizontal grid with the crown's principal
    # horizontal axis.  A global yaw rotates both the points and this frame, while the
    # 5 symmetric sample directions make axis sign/swap irrelevant.
    mean_xy = pts[:, :2].mean(axis=0)
    rel_xy = pts[:, :2] - mean_xy[None, :]
    cov = rel_xy.T @ rel_xy / max(float(n), 1.0)
    try:
        eigvals, eigvecs = np.linalg.eigh(cov)
        axis = eigvecs[:, int(np.argmax(eigvals))]
    except np.linalg.LinAlgError:
        axis = np.array([1.0, 0.0], dtype=np.float64)
    ax_len = float(np.hypot(axis[0], axis[1]))
    if ax_len < 1e-12 or not math.isfinite(ax_len):
        axis = np.array([1.0, 0.0], dtype=np.float64)
    else:
        axis = axis / ax_len
    perp = np.array([-axis[1], axis[0]], dtype=np.float64)
    local_xy = np.column_stack(
        [rel_xy @ axis, rel_xy @ perp]
    )
    local = np.column_stack([local_xy, pts[:, 2]])
    lo = local.min(axis=0)
    hi = local.max(axis=0)
    center = 0.5 * (lo + hi)
    half = np.maximum(0.5 * (hi - lo), 1e-6)
    u_norm = (local - center) / half  # [-1, 1] per non-degenerate axis

    # Occupancy: count points per voxel, then a smooth bounded density.
    grid_pos = (u_norm + 1.0) * 0.5 * grid  # continuous grid coordinate
    idx = np.clip(np.floor(grid_pos).astype(np.int64), 0, grid - 1)
    occ = np.zeros((grid, grid, grid), dtype=np.float64)
    np.add.at(occ, (idx[:, 0], idx[:, 1], idx[:, 2]), 1.0)
    occ = occ / max(float(occ.max()), 1.0)
    # Soften one voxel once so a ray is not all-or-nothing; deterministic.
    if grid >= 3:
        padded = np.pad(occ, 1, mode="constant")
        occ = (
            0.55 * padded[1:-1, 1:-1, 1:-1]
            + 0.1125 * (
                padded[:-2, 1:-1, 1:-1] + padded[2:, 1:-1, 1:-1]
                + padded[1:-1, :-2, 1:-1] + padded[1:-1, 2:, 1:-1]
                + padded[1:-1, 1:-1, :-2] + padded[1:-1, 1:-1, 2:]
            )
        )

    # One representative sample per group: the centroid of its member points.
    unique_groups, inverse = np.unique(groups, return_inverse=True)
    counts = np.bincount(inverse, minlength=len(unique_groups)).astype(np.float64)
    reps = np.zeros((len(unique_groups), 3), dtype=np.float64)
    for axis_i in range(3):
        reps[:, axis_i] = np.bincount(
            inverse, weights=local[:, axis_i], minlength=len(unique_groups)
        ) / counts
    rep_norm = (reps - center) / half
    rep_pos = (rep_norm + 1.0) * 0.5 * grid  # continuous grid coordinates

    dirs = OPEN_SKY_DIRECTIONS
    # Start beyond the shoot's own occupied voxel and its immediate neighbours, so a
    # leaf on the outer shell is not shadowed by the leaf beside it (#1237).
    inner = min(3.0 / grid, 1.0)
    distances = np.linspace(inner, 1.0, steps, dtype=np.float64)
    # One normalized unit (half-extent) spans half the grid cells along an axis.
    offsets = dirs[None, None, :, :] * (
        distances[None, :, None, None] * (0.5 * grid)
    )
    samples = rep_pos[:, None, None, :] + offsets  # (G, steps, 5, 3)
    in_bounds = np.all((samples >= 0.0) & (samples < grid), axis=-1)
    sample_idx = np.clip(np.floor(samples).astype(np.int64), 0, grid - 1)
    hit = occ[sample_idx[..., 0], sample_idx[..., 1], sample_idx[..., 2]]
    hit = np.where(in_bounds, hit, 0.0)
    # Mean occupancy along each direction, then weight above slightly over the sides.
    direction_block = hit.mean(axis=1)  # (G, 5)
    weights = np.array([0.28, 0.18, 0.18, 0.18, 0.18], dtype=np.float64)
    blockage = np.clip(direction_block @ weights, 0.0, 1.0)
    group_open = np.clip(1.0 - blockage, 0.0, 1.0)
    return np.asarray(group_open[inverse], dtype=np.float64)


def apply_sky_shading(
    colors: np.ndarray,
    sky_open: np.ndarray,
    *,
    strength: float = 0.08,
    density: np.ndarray | float = 1.0,
) -> np.ndarray:
    """Restrained, mean-neutral linear multiplier from per-leaf openness (#1237).

    ``strength`` caps the deviation (initially ±8 %); ``density`` 0..1 softens the
    effect for sparse states so a thin or winter crown never turns implausibly dark.
    The mean multiplier stays 1, and luma is clipped to the palette's linear gate.
    """
    out = np.asarray(colors, dtype=np.float64).copy()
    n = len(out)
    if n == 0:
        return out.astype(np.float32)
    sky = np.clip(np.asarray(sky_open, dtype=np.float64).reshape(n), 0.0, 1.0)
    dens = np.broadcast_to(np.asarray(density, dtype=np.float64).reshape(-1), (n,))
    if dens.size == 1:
        dens = np.full(n, float(dens[0]), dtype=np.float64)
    dens = np.clip(dens, 0.0, 1.0)
    strength = float(np.clip(float(strength), 0.0, 0.25))
    centred = sky - float(sky.mean())
    spread = float(np.max(np.abs(centred))) if n else 0.0
    if spread < 1e-9 or strength <= 0.0:
        return out.astype(np.float32)
    # Use the crown's full openness contrast symmetrically around a mean of 1; the
    # bound is strength (8 % by default).  Density 0 disables the bake entirely.
    relative = centred / spread
    scale = strength * dens
    factor = np.clip(1.0 + scale * relative, 1.0 - strength, 1.0 + strength)
    if n > 1 and float(factor.mean()) > 1e-9:
        # Mean-neutral within the allowed bound, then ensure bounds still hold.
        factor = np.clip(factor / float(factor.mean()), 1.0 - strength, 1.0 + strength)
    out[:, :3] = np.clip(out[:, :3] * factor[:, None], _LEAF_LINEAR_MIN, _LEAF_LINEAR_MAX)
    out[:, 3] = np.asarray(colors, dtype=np.float64)[:, 3]
    return out.astype(np.float32)


__all__ = [
    "LeafPlacement",
    "OPEN_SKY_DIRECTIONS",
    "OPEN_SKY_GRID",
    "OPEN_SKY_STEPS",
    "ShootField",
    "apply_sky_shading",
    "distribute_leaf_counts",
    "extract_shoots",
    "open_sky_openness",
    "plan_leaf_placements",
]
