"""Space-colonisation branching skeleton and pipe-model radii for Plant Forge (Phase 17 L3.1, #387).

Algorithm (Runions et al. 2007, adapted for fast NumPy execution):
1. Sample ``attractors`` points inside a seed-perturbed multi-lobe crown volume
   above ``trunk_share * height_cm``.
2. Grow the main trunk from ``(base_x, base_y, 0)`` up to the crown base with
   seed-driven lean and primary scaffold forks so every seed produces a genuinely
   distinct silhouette (IoU < 0.95).
3. Iteratively associate each active attractor with its nearest skeleton node
   within ``influence_radius`` (maintained incrementally via ``d2_min`` so each
   growth step touches only newly grown nodes), average normalized pull vectors
   plus phototropism/gravitropism (`up_bias`) and seed jitter, and spawn new nodes
   at ``step_cm`` distance.
4. Prune attractors within ``kill_radius`` of any skeleton node.
5. Compute branch radii bottom-up with the pipe model (`r_parent^p = sum(r_child^p)`).

Qt-free: standard library + NumPy only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

import numpy as np

from ..plant_art.resolve import SpriteRef
from ..plant_art.traits3d import CROWN_BOUNDS, BranchingTraits, CrownTraits
from .foliage import normalize_vec
from .lod import LOD0, LOD2, triangle_budget_for_lod

#: Farthest a recipe's canopy lean moves the crown, as a share of the crown radius
#: (#1040). The fit keeps the planned diameter (span fit) and uses FR-3D-PLANT-02's 10 %
#: radial envelope for a leaning crown, so a shift of this size leaves the far side at
#: 1.10 r and the diameter intact. A larger shift would put the far side outside the
#: envelope; it would not make the crown wider.
LEAN_OFFSET_SHARE: Final[float] = 0.10
#: The recipe strength (``CROWN_BOUNDS['lobe_bias_strength']``'s upper bound) at which
#: the lean reaches ``LEAN_OFFSET_SHARE``. Kept next to the bound so a validator change
#: is caught by the drift test.
LEAN_STRENGTH_FULL: Final[float] = CROWN_BOUNDS["lobe_bias_strength"][1]

#: Branch order marking a fine second-pass twig (#1231). Macro growth caps order at 5;
#: order 6 is only ever written by the local fine pass and is drawn with fewer sides.
FINE_TWIG_ORDER: Final[int] = 6

#: Golden angle in radians used to stagger lateral azimuths around a parent limb.
_GOLDEN_ANGLE: Final[float] = 2.399963229728653


@dataclass(frozen=True, slots=True)
class TreeHabit:
    """Immutable branch habit of a resolved canopy sprite (#1231).

    The record is keyed by the resolved sprite and never serialized: custom recipes
    only carry the existing crown/branching fields. The visual interpretation fields
    below shape the primary branch plan; the plan's own measurements (``trunk_share``,
    ``crown.shape``, ``crown.lobe_bias_*``, basal stem count and fork spread) stay
    authoritative because the plan reads them from the resolved traits.

    - ``leader_persistence``: 0..1. Higher values keep one dominant upright axis and
      thinner terminal twigs; lower values let the leader split into co-dominant
      ascending forks near the top.
    - ``fork_height_band``: ``(lo, hi)`` share of the crown span (above
      ``crown.trunk_share``) where the main lateral limbs fork off the leader.
    - ``lateral_angle_deg``: primary lateral angle from vertical (and the base angle
      from the parent tangent for every higher order).
    - ``widen_per_order_deg``: how much more the lateral angle widens with each branch
      order beyond the principal limb.
    - ``end_droop_deg``: signed terminal slope in degrees: positive droops toward the
      ground (pendent terminal runs), negative lifts ascending ends.
    - ``bend_correlation``: 0..1, how much a segment keeps the previous bend direction.
    - ``offshoot_scale``: child limb length share of its parent limb.
    - ``child_counts``: children per parent order (index 0 = trunk, unused).
    - ``leader_extra_forks``: co-dominant ascending forks sharing the leader's top.
    - ``fine_ends``: ranked true terminal ends that receive the LOD0 second pass.
    """

    name: str
    leader_persistence: float
    fork_height_band: tuple[float, float]
    lateral_angle_deg: float
    widen_per_order_deg: float
    end_droop_deg: float
    bend_correlation: float
    main_limbs: int
    offshoot_scale: float
    plan_orders: int
    child_counts: tuple[int, ...]
    leader_extra_forks: int
    fine_ends: int

    def is_neutral(self) -> bool:
        return self.name == "neutral"


NEUTRAL_HABIT: Final[TreeHabit] = TreeHabit(
    name="neutral",
    leader_persistence=0.0,
    fork_height_band=(0.0, 0.0),
    lateral_angle_deg=45.0,
    widen_per_order_deg=0.0,
    end_droop_deg=0.0,
    bend_correlation=0.0,
    main_limbs=0,
    offshoot_scale=1.0,
    plan_orders=0,
    child_counts=(),
    leader_extra_forks=0,
    fine_ends=0,
)

#: English oak: substantial limbs reach sideways from staggered forks, then turn into
#: ascending subdivided ends; a persistent leader keeps the crown from becoming a
#: starburst. Birch: a lighter upright axis with narrow offshoots whose terminal runs
#: turn pendent; one co-leader shares the top so the stand stays legible in winter.
OAK_HABIT: Final[TreeHabit] = TreeHabit(
    name="oak",
    leader_persistence=0.55,
    fork_height_band=(0.02, 0.68),
    lateral_angle_deg=66.0,
    widen_per_order_deg=8.0,
    end_droop_deg=-34.0,
    bend_correlation=0.74,
    main_limbs=5,
    offshoot_scale=0.56,
    plan_orders=3,
    child_counts=(0, 3, 2, 0),
    leader_extra_forks=2,
    fine_ends=30,
)

BIRCH_HABIT: Final[TreeHabit] = TreeHabit(
    name="birch",
    leader_persistence=0.86,
    fork_height_band=(0.08, 0.52),
    lateral_angle_deg=34.0,
    widen_per_order_deg=5.0,
    end_droop_deg=42.0,
    bend_correlation=0.60,
    main_limbs=4,
    offshoot_scale=0.44,
    plan_orders=3,
    child_counts=(0, 3, 1, 0),
    leader_extra_forks=1,
    fine_ends=28,
)

#: Weeping willow: low-persistence broad arms leave the trunk outward and arch down
#: in uneven hanging curtains; terminal runs keep descending until above the soil.
WILLOW_HABIT: Final[TreeHabit] = TreeHabit(
    name="willow",
    leader_persistence=0.28,
    fork_height_band=(0.0, 0.58),
    lateral_angle_deg=58.0,
    widen_per_order_deg=10.0,
    end_droop_deg=58.0,
    bend_correlation=0.86,
    main_limbs=5,
    offshoot_scale=0.62,
    plan_orders=3,
    child_counts=(0, 3, 2, 0),
    leader_extra_forks=1,
    fine_ends=34,
)

#: Japanese maple: builds low and wide, splits into staggered lateral fans with
#: alternating dominant directions and fine ascending ends above open air.
JAPANESE_MAPLE_HABIT: Final[TreeHabit] = TreeHabit(
    name="japanese_maple",
    leader_persistence=0.35,
    fork_height_band=(0.0, 0.64),
    lateral_angle_deg=74.0,
    widen_per_order_deg=4.0,
    end_droop_deg=-26.0,
    bend_correlation=0.62,
    main_limbs=4,
    offshoot_scale=0.50,
    plan_orders=3,
    child_counts=(0, 3, 2, 0),
    leader_extra_forks=2,
    fine_ends=30,
)

#: Apple: a broad irregular orchard scaffold with short lateral fruiting spurs.
APPLE_HABIT: Final[TreeHabit] = TreeHabit(
    name="apple",
    leader_persistence=0.25,
    fork_height_band=(0.0, 0.80),
    lateral_angle_deg=67.0,
    widen_per_order_deg=8.0,
    end_droop_deg=-4.0,
    bend_correlation=0.60,
    main_limbs=5,
    offshoot_scale=0.44,
    plan_orders=3,
    child_counts=(0, 3, 2, 0),
    leader_extra_forks=1,
    fine_ends=28,
)

#: Sweet cherry: more ascending, steeper forks and lifted terminal ends than apple.
CHERRY_HABIT: Final[TreeHabit] = TreeHabit(
    name="cherry",
    leader_persistence=0.72,
    fork_height_band=(0.10, 0.52),
    lateral_angle_deg=30.0,
    widen_per_order_deg=4.0,
    end_droop_deg=-24.0,
    bend_correlation=0.68,
    main_limbs=4,
    offshoot_scale=0.48,
    plan_orders=3,
    child_counts=(0, 3, 1, 0),
    leader_extra_forks=2,
    fine_ends=28,
)

_TREE_HABITS: Final[dict[tuple[str, str], TreeHabit]] = {
    ("species", "oak"): OAK_HABIT,
    ("species", "birch"): BIRCH_HABIT,
    ("species", "willow"): WILLOW_HABIT,
    ("species", "japanese_maple"): JAPANESE_MAPLE_HABIT,
    ("species", "apple_tree"): APPLE_HABIT,
    ("species", "cherry_tree"): CHERRY_HABIT,
}


def tree_habit_for(sprite: SpriteRef | None) -> TreeHabit:
    """Return the private immutable habit for a resolved sprite, neutral otherwise."""
    if sprite is None:
        return NEUTRAL_HABIT
    return _TREE_HABITS.get((sprite.group, sprite.name), NEUTRAL_HABIT)


@dataclass(frozen=True)
class Skeleton:
    """Directed tree graph of 3D skeleton nodes in the item-local scene frame (cm)."""

    positions: np.ndarray     # (N, 3) float64
    parents: np.ndarray       # (N,) int32, -1 for root(s)
    radii: np.ndarray         # (N,) float64
    order: np.ndarray         # (N,) int32, 0 = trunk
    tip_indices: np.ndarray   # (K,) int32, terminal or high-order nodes
    continuation: np.ndarray  # (N,) int32, primary child index or -1


def _sample_crown_attractors(
    count: int,
    height_cm: float,
    radius_cm: float,
    crown: CrownTraits,
    rng: np.random.Generator,
) -> np.ndarray:
    """Sample ``count`` attractors inside a seed-specific multi-lobe crown."""
    z0 = height_cm * crown.trunk_share
    crown_h = max(height_cm - z0, height_cm * 0.25)
    rz = max(crown_h * 0.5, 2.0)
    cz = z0 + rz
    rx = max(radius_cm * 0.92, 2.0)
    ry = max(radius_cm * 0.92 * crown.aspect_xy, 2.0)

    # Seed-specific sub-lobes (5..7 lobes) give each tree seed a distinct crown outline
    n_lobes = int(rng.integers(5, 8))
    lobe_az = np.linspace(0.0, 2.0 * math.pi, n_lobes, endpoint=False) + rng.uniform(
        -0.38, 0.38, size=n_lobes
    )
    lobe_polar = rng.uniform(0.32, 0.72, size=n_lobes)
    lobe_z = rng.uniform(-0.42, 0.52, size=n_lobes)
    # Force one strong high lobe and one wide side lobe per seed for organic asymmetry
    top_idx = int(rng.integers(0, n_lobes))
    lobe_z[top_idx] = rng.uniform(0.35, 0.62)
    lobe_polar[top_idx] = rng.uniform(0.15, 0.45)
    side_idx = (top_idx + int(rng.integers(1, n_lobes))) % n_lobes
    lobe_polar[side_idx] = rng.uniform(0.55, 0.78)
    lobe_z[side_idx] = rng.uniform(-0.25, 0.25)

    lobe_centers = np.column_stack(
        [
            rx * lobe_polar * np.cos(lobe_az),
            ry * lobe_polar * np.sin(lobe_az),
            cz + rz * lobe_z,
        ]
    )
    lobe_radii = np.column_stack(
        [
            rx * rng.uniform(0.36, 0.58, size=n_lobes),
            ry * rng.uniform(0.36, 0.58, size=n_lobes),
            rz * rng.uniform(0.38, 0.62, size=n_lobes),
        ]
    )
    lobe_weights = rng.uniform(0.6, 1.5, size=n_lobes)
    lobe_weights /= lobe_weights.sum()

    chosen = rng.choice(n_lobes, size=count, p=lobe_weights)
    u = rng.normal(0.0, 1.0, size=(count, 3))
    u = normalize_vec(u)
    # Bias toward outer shell of each lobe where sunlight reaches leaves
    r = rng.uniform(0.22, 1.0, size=(count, 1)) ** (1.0 / 2.4)
    local = u * r * lobe_radii[chosen]
    pts = lobe_centers[chosen] + local

    # Shape envelope modulation
    rel_z = np.clip((pts[:, 2] - z0) / max(crown_h, 1.0), 0.0, 1.0)
    if crown.shape == "columnar":
        envelope = 0.55 + 0.45 * np.sin(rel_z * math.pi)
        pts[:, 0] *= envelope * 0.72
        pts[:, 1] *= envelope * 0.72
    elif crown.shape == "vase":
        envelope = 0.45 + 0.68 * (rel_z**0.75)
        pts[:, 0] *= envelope
        pts[:, 1] *= envelope
    elif crown.shape == "weeping":
        envelope = 0.62 + 0.52 * (1.0 - 0.45 * rel_z)
        pts[:, 0] *= envelope
        pts[:, 1] *= envelope
        pts[:, 2] -= 0.12 * crown_h * (np.hypot(pts[:, 0], pts[:, 1]) / max(rx, 1.0))
    elif crown.shape == "umbrella":
        pts[:, 2] = z0 + crown_h * (0.52 + 0.48 * rel_z * 0.65)
        envelope = 0.58 + 0.55 * (rel_z**0.5)
        pts[:, 0] *= envelope
        pts[:, 1] *= envelope

    if crown.lobe_bias_strength > 0.0:
        # A canopy that leans to one side (growing away from a wall): shift the whole
        # attractor cloud towards the compass-free scene azimuth (0 = +y, clockwise).
        # The shift is capped at LEAN_OFFSET_SHARE of the radius, whatever the strength,
        # so the crown can keep its full diameter inside the plan circle (#1040).
        # No rng is drawn, so a symmetric crown keeps its exact seed-driven outline.
        share = min(crown.lobe_bias_strength, LEAN_STRENGTH_FULL) / LEAN_STRENGTH_FULL
        shift = LEAN_OFFSET_SHARE * share
        bias = math.radians(crown.lobe_bias_az_deg)
        pts[:, 0] += math.sin(bias) * rx * shift
        pts[:, 1] += math.cos(bias) * ry * shift

    pts[:, 2] = np.clip(pts[:, 2], max(z0 * 0.65, height_cm * 0.14), height_cm)
    return pts


def _seed_forked_base(
    pos: np.ndarray,
    parent: np.ndarray,
    order: np.ndarray,
    dirs: np.ndarray,
    cap: int,
    rng: np.random.Generator,
    height_cm: float,
    crown: CrownTraits,
    branching: BranchingTraits,
    step: float,
    trunk_base_xy: tuple[float, float],
) -> int:
    """Seed a multi-stem / forked base: one shared column, then ``basal_stems`` stems.

    ``fork_height_share`` is where the split starts (0 = at the soil line, a bush);
    each stem leans out ``fork_spread_deg`` from vertical and carries its own primary
    scaffold limbs. Returns the node count. Only used when ``basal_stems > 1`` - the
    single-trunk path is untouched so the bundled recipes stay byte-identical.
    """
    stems = max(2, min(int(branching.basal_stems), 5))
    trunk_top_z = height_cm * max(crown.trunk_share, 0.18)
    split_z = min(height_cm * float(branching.fork_height_share), trunk_top_z * 0.95)

    pos[0] = [trunk_base_xy[0], trunk_base_xy[1], 0.0]
    dirs[0] = [0.0, 0.0, 1.0]
    n = 1
    if split_z > step * 0.5:
        col_steps = max(2, min(8, int(round(split_z / step))))
        dz = split_z / col_steps
        for _i in range(col_steps):
            if n >= cap:
                break
            wobble = rng.normal(0.0, step * 0.05, size=2)
            nxt = pos[n - 1] + np.array([wobble[0], wobble[1], dz])
            nxt[2] = max(nxt[2], pos[n - 1, 2] + dz * 0.5)
            pos[n] = nxt
            parent[n] = n - 1
            order[n] = 0
            dirs[n] = normalize_vec((pos[n] - pos[n - 1])[None, :])[0]
            n += 1
    split_node = n - 1

    per_stem = max(2, int(rng.integers(2, 4)))
    remain_z = max(trunk_top_z - float(pos[split_node, 2]), step)
    requested_steps = max(2, min(8, int(round(remain_z / step))))
    # Reserve at least one node for EVERY arm and the scaffold nodes before spending the
    # budget: at LOD2 (32 slots) a 5-stem ground-level fork must not let the first arms
    # eat the budget and leave the fifth with no node (#1040 review).
    available = max(cap - n, 0)
    arm_steps = max(0, min(requested_steps, (available - per_stem * stems) // stems))
    if arm_steps < 1:
        arm_steps = 1 if available >= stems else 0
        per_stem = max(0, (available - arm_steps * stems) // max(stems, 1))
    dz_arm = remain_z / max(arm_steps, 1)
    radial = dz_arm * math.tan(math.radians(float(branching.fork_spread_deg)))
    az0 = float(rng.uniform(0.0, 2.0 * math.pi))
    stem_az = az0 + np.linspace(0.0, 2.0 * math.pi, stems, endpoint=False) + rng.uniform(
        -0.25, 0.25, size=stems
    )
    collars: list[int] = []
    for s_az in stem_az:
        prev = split_node
        for _k in range(arm_steps):
            if n >= cap:
                break
            wobble = rng.normal(0.0, step * 0.06, size=2)
            nxt = pos[prev] + np.array([
                math.cos(float(s_az)) * radial + wobble[0],
                math.sin(float(s_az)) * radial + wobble[1],
                dz_arm,
            ])
            nxt[2] = max(nxt[2], pos[prev, 2] + dz_arm * 0.5)
            pos[n] = nxt
            parent[n] = prev
            order[n] = 0
            dirs[n] = normalize_vec((pos[n] - pos[prev])[None, :])[0]
            prev = n
            n += 1
        collars.append(prev)

    for collar in collars:
        scaf_az = np.linspace(0.0, 2.0 * math.pi, per_stem, endpoint=False) + rng.uniform(
            -0.42, 0.42, size=per_stem
        )
        for k in range(per_stem):
            if n >= cap:
                break
            elev = float(rng.uniform(0.32, 0.72))
            d = normalize_vec(np.array([[
                math.cos(scaf_az[k]) * math.cos(elev),
                math.sin(scaf_az[k]) * math.cos(elev),
                math.sin(elev),
            ]]))[0]
            pos[n] = pos[collar] + d * step
            parent[n] = collar
            order[n] = 1
            dirs[n] = d
            n += 1
    return n


@dataclass(slots=True)
class _PlanLimb:
    """One curved limb of the bounded primary branch plan (#1231)."""

    limb_id: int
    parent_limb: int
    attach_index: int
    order: int
    role: str
    points: np.ndarray
    length_cm: float
    importance: float = 0.0


def _lateral_basis(tangent: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return a right-handed ``(side, up_perp)`` frame perpendicular to ``tangent``."""
    up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    side = np.cross(tangent, up)
    n = float(np.linalg.norm(side))
    if n < 1e-4:
        side = np.cross(tangent, np.array([1.0, 0.0, 0.0], dtype=np.float64))
        n = float(np.linalg.norm(side))
        if n < 1e-4:
            side = np.array([0.0, 1.0, 0.0], dtype=np.float64)
            n = 1.0
    side = side / n
    up_perp = np.cross(side, tangent)
    up_perp /= max(float(np.linalg.norm(up_perp)), 1e-9)
    if float(np.dot(up_perp, up)) < 0.0:
        up_perp = -up_perp
        side = -side
    return side, up_perp


def _lateral_limits(habit: TreeHabit, radius_cm: float) -> tuple[float, float]:
    """Horizontal reach caps for plan points and growing/fine tips (#1231).

    The tall narrow birch has little plan radius relative to its leaf length, so its
    branches stop well inside the crown diameter; the spreading oak can use nearly the
    whole radius before fitting.
    """
    if habit.name == "birch":
        return radius_cm * 0.80, radius_cm * 0.90
    if habit.name == "oak":
        return radius_cm * 0.95, radius_cm * 1.02
    if habit.name == "willow":
        return radius_cm * 1.00, radius_cm * 1.00
    if habit.name == "cherry":
        return radius_cm * 0.86, radius_cm * 0.92
    if habit.name == "apple":
        return radius_cm * 0.96, radius_cm * 1.00
    if habit.name == "japanese_maple":
        return radius_cm * 0.98, radius_cm * 1.00
    return radius_cm, radius_cm


#: Plant height (cm) at which a habit grows its full descendant budget, and the
#: minimum share a short measured plant keeps (#1235).  A smaller tree keeps the same
#: primary forks but fewer terminal descendants; the cap scales linearly between.
_HABIT_FULL_HEIGHT_CM: Final[float] = 240.0
_HABIT_MIN_SIZE_COMPLEXITY: Final[float] = 0.40


def _habit_size_complexity(height_cm: float) -> float:
    """Smooth descendant-budget share for a measured canopy height (#1235)."""
    return float(min(max(float(height_cm) / _HABIT_FULL_HEIGHT_CM,
                         _HABIT_MIN_SIZE_COMPLEXITY), 1.0))


def _limit_radius(
    points: np.ndarray, base_xy: np.ndarray, max_rad: float
) -> np.ndarray:
    """Clamp horizontal reach around ``base_xy`` to ``max_rad`` (in place)."""
    dx = points[:, 0] - base_xy[0]
    dy = points[:, 1] - base_xy[1]
    r = np.hypot(dx, dy)
    over = r > max_rad
    if np.any(over):
        f = max_rad / np.maximum(r[over], 1e-9)
        points[over, 0] = base_xy[0] + dx[over] * f
        points[over, 1] = base_xy[1] + dy[over] * f
    return points


def _crown_reach_factor(shape: str, frac: float) -> float:
    """Crown-envelope reach factor at height fraction ``frac`` of the crown (#1231)."""
    f = min(max(float(frac), 0.0), 1.0)
    if shape in ("spreading", "flat"):
        return 0.88 - 0.22 * f + 0.14 * math.sin(math.pi * f)
    if shape in ("columnar",):
        return 0.48 + 0.40 * math.sin(math.pi * f)
    if shape in ("vase",):
        return float(0.48 + 0.50 * (f**0.75))
    if shape in ("weeping",):
        return 0.62 + 0.36 * (1.0 - 0.35 * f)
    return 0.56 + 0.42 * math.sin(math.pi * (0.16 + 0.72 * f))


def _limb_tangent(points: np.ndarray, idx: int) -> np.ndarray:
    """Unit tangent of a limb polyline at point ``idx``."""
    k = len(points)
    if k < 2:
        return np.array([0.0, 0.0, 1.0], dtype=np.float64)
    i0 = max(int(idx) - 1, 0)
    i1 = min(int(idx) + 1, k - 1)
    if i1 == i0:
        i1 = min(i0 + 1, k - 1)
    v = points[i1] - points[i0]
    n = float(np.linalg.norm(v))
    if n < 1e-9:
        v = points[min(int(idx) + 1, k - 1)] - points[int(idx)]
        n = float(np.linalg.norm(v))
    if n < 1e-9:
        return np.array([0.0, 0.0, 1.0], dtype=np.float64)
    return np.asarray(v / n, dtype=np.float64)


def _grow_limb(
    origin: np.ndarray,
    d0: np.ndarray,
    length_cm: float,
    step_cm: float,
    tip_z: float,
    habit: TreeHabit,
    height_cm: float,
    rng: np.random.Generator,
    *,
    min_segments: int = 2,
    max_segments: int = 12,
    bend_gain: float = 1.0,
) -> np.ndarray:
    """Grow one curved limb polyline: interpolated bend then smaller tip changes (#1231)."""
    n_seg = int(round(max(length_cm, 1e-3) / max(step_cm, 1e-6)))
    n_seg = max(min_segments, min(max_segments, n_seg))
    seg_len = max(length_cm, 1e-3) / n_seg
    d0 = normalize_vec(np.asarray(d0, dtype=np.float64)[None, :])[0]
    h = d0.copy()
    h[2] = 0.0
    hn = float(np.linalg.norm(h))
    if hn < 1e-4:
        az = float(rng.uniform(0.0, 2.0 * math.pi))
        h = np.array([math.cos(az), math.sin(az), 0.0], dtype=np.float64)
    else:
        h = h / hn
    drift = float(rng.uniform(-0.38, 0.38))
    c, s = math.cos(drift), math.sin(drift)
    hx = h[0] * c - h[1] * s
    hy = h[0] * s + h[1] * c
    tz = float(np.clip(tip_z, -0.92, 0.92))
    h_scale = math.sqrt(max(1.0 - tz * tz, 0.0))
    tip = normalize_vec(
        np.array([[hx * h_scale, hy * h_scale, tz]], dtype=np.float64)
    )[0]
    corr = float(np.clip(habit.bend_correlation, 0.0, 0.98))
    bend_state = rng.normal(0.0, 1.0, size=2)
    # Fixed draw count per limb: changing the number of interpolated segments with a
    # 2 % size bucket never shifts the seed stream of the following limbs (#1235).
    bend_draws = rng.normal(0.0, 1.0, size=(max_segments, 2))
    amp0 = math.radians(9.0) * bend_gain
    points = np.empty((n_seg + 1, 3), dtype=np.float64)
    points[0] = origin
    p = origin.copy()
    willow = habit.name == "willow"
    min_z = height_cm * (0.08 if willow else 0.025)
    max_z = height_cm * 0.992
    for k in range(n_seg):
        f = (k + 1) / n_seg
        w = f**1.15
        base = (1.0 - w) * d0 + w * tip
        bn = float(np.linalg.norm(base))
        d = base / bn if bn > 1e-9 else tip
        side, up_perp = _lateral_basis(d)
        if corr > 0.0:
            rv = bend_draws[k]
            bend_state = corr * bend_state + math.sqrt(max(1.0 - corr * corr, 0.0)) * rv
        else:
            bend_state = bend_draws[k]
        # Smaller directional changes toward the tip; the final segment keeps the
        # habit's terminal slope so terminal runs read clearly.
        amp = amp0 * max(1.0 - 0.68 * f, 0.25)
        if k == n_seg - 1:
            amp *= 0.45
        d = d + amp * (bend_state[0] * side + bend_state[1] * up_perp)
        dn = float(np.linalg.norm(d))
        d = d / dn if dn > 1e-9 else tip
        p = p + d * seg_len
        p[2] = min(max(float(p[2]), min_z), max_z)
        if habit.name == "japanese_maple" and 0.0 <= tip_z <= 0.2:
            # Each lateral fan stays a thin horizontal pad: limit vertical wander to a
            # few centimetres so the staggered layers keep open air between them (#1235).
            expected_z = float(origin[2]) + seg_len * n_seg * tip_z * f
            band = max(seg_len * n_seg * 0.035, 1.0)
            p[2] = min(max(float(p[2]), expected_z - band), expected_z + band)
        points[k + 1] = p
    return points


def _pick_attach_indices(n_points: int, count: int, rng: np.random.Generator) -> list[int]:
    """Staggered interior attachment indices along a limb polyline (#1231)."""
    if count <= 0 or n_points < 3:
        return []
    interior = np.arange(1, n_points - 1, dtype=np.int64)
    take = min(int(count), len(interior))
    if take <= 0:
        return []
    if take == 1:
        idx = int(round(float(rng.uniform(0.22, 0.78)) * (len(interior) - 1)))
        return [int(interior[idx])]
    edges = np.linspace(0.0, float(len(interior) - 1), take + 1)
    vals: list[float] = []
    for j in range(take):
        span = edges[j + 1] - edges[j]
        lo = edges[j] + (0.18 if j > 0 else 0.0) * span
        hi = edges[j + 1] - (0.18 if j < take - 1 else 0.0) * span
        vals.append(float(rng.uniform(lo, hi)))
    picked = sorted(
        {int(interior[min(max(int(round(v)), 0), len(interior) - 1)]) for v in vals}
    )
    pool = [int(v) for v in interior]
    while len(picked) < take:
        remaining = [v for v in pool if v not in picked]
        if not remaining:
            break
        pick = remaining[int(rng.integers(0, len(remaining)))]
        picked.append(pick)
        picked.sort()
    return picked


def _build_primary_plan(
    habit: TreeHabit,
    height_cm: float,
    radius_cm: float,
    crown: CrownTraits,
    branching: BranchingTraits,
    rng: np.random.Generator,
    trunk_base_xy: tuple[float, float],
) -> list[_PlanLimb]:
    """Build the bounded primary branch plan in normalized coordinates (#1231).

    The plan stores every point normalized as ``(x / radius, y / radius, z / height)``.
    All structure draws happen here, before LOD-specific attraction and with their own
    seed stream; the same normalized plan serves every LOD.
    """
    step_cm = max(height_cm * 0.048, 1.5)
    trunk_share = max(float(crown.trunk_share), 0.18)
    crown_h = max(height_cm - height_cm * trunk_share, step_cm * 2.0)
    top_z = height_cm * 0.965
    plan_rad_limit, _growth_rad_limit = _lateral_limits(habit, radius_cm)
    plan_bend = 0.55 + 4.0 * float(branching.gnarl)

    # --- leader curve: seed lean + smooth gentle bend + authoritative crown lean ---
    lean_angle = float(rng.uniform(0.0, 2.0 * math.pi))
    lean_mag = float(rng.uniform(0.03, 0.14)) * min(radius_cm, height_cm * 0.22)
    lean_xy = np.array([math.cos(lean_angle), math.sin(lean_angle)]) * lean_mag
    w1 = normalize_vec(
        np.array([[rng.normal(0.0, 1.0), rng.normal(0.0, 1.0), 0.0]], dtype=np.float64)
    )[0][:2]
    w2 = normalize_vec(
        np.array([[rng.normal(0.0, 1.0), rng.normal(0.0, 1.0), 0.0]], dtype=np.float64)
    )[0][:2]
    f1 = float(rng.uniform(0.8, 1.6))
    f2 = float(rng.uniform(2.2, 3.6))
    p1 = float(rng.uniform(0.0, 2.0 * math.pi))
    p2 = float(rng.uniform(0.0, 2.0 * math.pi))
    wobble_amp = radius_cm * 0.042 * (1.0 - 0.45 * habit.leader_persistence)
    base_xy = np.asarray(trunk_base_xy, dtype=np.float64)
    bias_share = (
        min(max(crown.lobe_bias_strength, 0.0), LEAN_STRENGTH_FULL) / LEAN_STRENGTH_FULL
    )
    bias_rad = math.radians(crown.lobe_bias_az_deg)
    bias_xy = np.array(
        [math.sin(bias_rad) * max(radius_cm * 0.92, 2.0),
         math.cos(bias_rad) * max(radius_cm * 0.92 * crown.aspect_xy, 2.0)],
        dtype=np.float64,
    ) * (LEAN_OFFSET_SHARE * bias_share)

    def leader_xy(z: float) -> np.ndarray:
        frac = min(max(z / max(height_cm, 1e-6), 0.0), 1.0)
        wob = wobble_amp * (frac**1.1) * (
            w1 * math.sin(math.pi * f1 * frac + p1)
            + 0.45 * w2 * math.sin(math.pi * f2 * frac + p2)
        )
        # The recipe's canopy lean shifts the scaffold too, so a leaning crown keeps
        # its planned reach on every seed (#1040); attractors add the same bias below.
        return np.asarray(
            base_xy + (lean_xy + 0.5 * bias_xy) * (frac**1.35) + wob, dtype=np.float64
        )

    # --- staggered main fork heights (crown share, above trunk_share) ---
    band_lo = trunk_share + (1.0 - trunk_share) * float(habit.fork_height_band[0])
    band_hi = trunk_share + (1.0 - trunk_share) * float(habit.fork_height_band[1])
    band_hi = min(max(band_hi, band_lo + 0.02), 0.90)
    n_main = max(int(habit.main_limbs), 1)
    edges = np.linspace(band_lo, band_hi, n_main + 1)
    main_zs: list[float] = []
    for i in range(n_main):
        span = edges[i + 1] - edges[i]
        lo = edges[i] + 0.18 * span
        hi = edges[i + 1] - 0.18 * span
        main_zs.append(float(rng.uniform(lo, max(hi, lo + 1e-4))) * height_cm)
    upper_base = max(0.76 + 0.05 * habit.leader_persistence, band_hi + 0.035)
    upper_zs: list[float] = []
    for i in range(max(int(habit.leader_extra_forks), 0)):
        frac = upper_base + 0.075 * i + float(rng.uniform(-0.015, 0.018))
        upper_zs.append(min(max(frac, band_hi + 0.03), 0.90) * height_cm)
    attach_zs = sorted(round(float(z), 6) for z in [*main_zs, *upper_zs])

    # Trunk stations: regular macro step + exact fork stations (regular stations near
    # a fork are dropped so no two nodes bunch together).
    attach_arr = np.asarray(attach_zs, dtype=np.float64)
    regular = np.arange(step_cm, top_z, step_cm)
    if len(attach_arr):
        keep_regular = [
            float(z) for z in regular if float(np.min(np.abs(attach_arr - z))) > 0.28 * step_cm
        ]
    else:
        keep_regular = [float(z) for z in regular]
    raw_zs = sorted([0.0, *keep_regular, *attach_zs, top_z])
    tower_zs = [raw_zs[0]]
    for z in raw_zs[1:]:
        if z - tower_zs[-1] > 1e-4:
            tower_zs.append(z)
    trunk_pts = np.empty((len(tower_zs), 3), dtype=np.float64)
    for i, z in enumerate(tower_zs):
        xy = leader_xy(z)
        trunk_pts[i] = [xy[0], xy[1], z]
    trunk_index = {
        round(z, 3): int(np.argmin(np.abs(np.asarray(tower_zs) - z))) for z in attach_zs
    }
    trunk_len = float(np.linalg.norm(np.diff(trunk_pts, axis=0), axis=1).sum())
    limbs: list[_PlanLimb] = [
        _PlanLimb(
            limb_id=0,
            parent_limb=-1,
            attach_index=-1,
            order=0,
            role="leader",
            points=trunk_pts,
            length_cm=trunk_len,
        )
    ]

    def add_limb(
        parent: _PlanLimb,
        attach_index: int,
        order: int,
        role: str,
        pts: np.ndarray,
    ) -> _PlanLimb:
        _limit_radius(pts, base_xy, plan_rad_limit)
        seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
        limb = _PlanLimb(
            limb_id=len(limbs),
            parent_limb=parent.limb_id,
            attach_index=int(attach_index),
            order=order,
            role=role,
            points=pts,
            length_cm=float(seg.sum()),
        )
        limbs.append(limb)
        return limb

    # --- main lateral limbs: unequal forks, golden-angle azimuths, curved limbs ---
    az0 = float(rng.uniform(0.0, 2.0 * math.pi))
    # A custom non-weeping override on a weeping-habit species takes the crown shape
    # seriously: no forced pendent terminal slope or low-soil droop (#1235).
    pendent_habit = not (habit.name == "willow" and crown.shape != "weeping")
    effective_droop = habit.end_droop_deg if pendent_habit else 0.0
    terminal_droop_z = math.sin(math.radians(-effective_droop))
    # A Japanese maple's lateral fans stay nearly level so each fork keeps its own
    # layer; only the short fine ends (and top forks) turn upward (#1235).
    limb_tip_z = 0.10 if habit.name == "japanese_maple" else terminal_droop_z
    for i, z_attach in enumerate(main_zs):
        z_key = round(float(z_attach), 6)
        attach_idx = trunk_index[round(z_key, 3)]
        frac = (z_attach / height_cm - trunk_share) / max(1.0 - trunk_share, 1e-6)
        reach_factor = _crown_reach_factor(crown.shape, frac)
        reach = radius_cm * reach_factor * float(rng.uniform(0.74, 1.04))
        theta_deg = habit.lateral_angle_deg + float(rng.uniform(-6.0, 6.0))
        theta = math.radians(theta_deg)
        length = reach / max(math.sin(theta), 0.45)
        length = min(length, crown_h * 0.80)
        length = max(length, step_cm * 2.2)
        az = az0 + i * _GOLDEN_ANGLE + float(rng.uniform(-0.32, 0.32))
        t_trunk = _limb_tangent(trunk_pts, attach_idx)
        radial = np.array([math.cos(az), math.sin(az), 0.0], dtype=np.float64)
        r_perp = radial - float(np.dot(radial, t_trunk)) * t_trunk
        rn = float(np.linalg.norm(r_perp))
        if rn < 1e-4:
            r_perp = _lateral_basis(t_trunk)[0]
            rn = 1.0
        r_perp = r_perp / rn
        d0 = math.cos(theta) * t_trunk + math.sin(theta) * r_perp
        pts = _grow_limb(
            trunk_pts[attach_idx],
            d0,
            length,
            step_cm,
            limb_tip_z,
            habit,
            height_cm,
            rng,
            min_segments=3,
            max_segments=12,
            bend_gain=plan_bend,
        )
        add_limb(limbs[0], attach_idx, 1, "lateral", pts)

    # --- upper co-dominant leader forks: persistence decides how many share the top ---
    if habit.name == "oak":
        upper_tip_z = 0.62
    elif habit.name == "willow" and pendent_habit:
        upper_tip_z = 0.56
    elif habit.name == "japanese_maple":
        upper_tip_z = 0.68
    else:
        upper_tip_z = 0.80
    for i, z_attach in enumerate(upper_zs):
        attach_idx = trunk_index[round(float(z_attach), 3)]
        az = az0 + (n_main + i) * _GOLDEN_ANGLE + float(rng.uniform(-0.5, 0.5))
        if habit.name == "oak":
            theta_deg = float(rng.uniform(24.0, 35.0))
        elif habit.name == "willow" and pendent_habit:
            theta_deg = float(rng.uniform(30.0, 42.0))
        elif habit.name == "japanese_maple":
            theta_deg = float(rng.uniform(26.0, 40.0))
        else:
            theta_deg = float(rng.uniform(12.0, 20.0))
        theta = math.radians(theta_deg)
        remaining = max(top_z - z_attach, step_cm * 2.0)
        length = remaining / max(upper_tip_z, 0.45) * float(rng.uniform(0.82, 1.0))
        t_trunk = _limb_tangent(trunk_pts, attach_idx)
        radial = np.array([math.cos(az), math.sin(az), 0.0], dtype=np.float64)
        r_perp = radial - float(np.dot(radial, t_trunk)) * t_trunk
        rn = float(np.linalg.norm(r_perp))
        if rn < 1e-4:
            r_perp = _lateral_basis(t_trunk)[0]
            rn = 1.0
        r_perp = r_perp / rn
        d0 = math.cos(theta) * t_trunk + math.sin(theta) * r_perp
        pts = _grow_limb(
            trunk_pts[attach_idx],
            d0,
            length,
            step_cm,
            upper_tip_z,
            habit,
            height_cm,
            rng,
            min_segments=2,
            max_segments=8,
            bend_gain=0.8 * plan_bend,
        )
        add_limb(limbs[0], attach_idx, 1, "leader_fork", pts)

    # --- finer orders from the primary plan: two orders beyond the principal limbs ---
    for current_order in range(1, int(habit.plan_orders)):
        parents = [lb for lb in limbs if lb.order == current_order]
        count = int(habit.child_counts[current_order]) if current_order < len(habit.child_counts) else 0
        if count <= 0:
            continue
        for parent in parents:
            n_pts = len(parent.points)
            attach_ids = _pick_attach_indices(n_pts, count, rng)
            if not attach_ids:
                continue
            child_order = current_order + 1
            theta_deg = (
                habit.lateral_angle_deg + habit.widen_per_order_deg * current_order
            )
            if habit.name == "apple":
                # Short fruiting laterals follow their parent axis more closely.
                theta_deg = max(
                    32.0,
                    habit.lateral_angle_deg * 0.72 + habit.widen_per_order_deg * current_order,
                )
            elif habit.name == "cherry":
                theta_deg = max(
                    24.0,
                    habit.lateral_angle_deg * 0.82 + habit.widen_per_order_deg * current_order,
                )
            theta = math.radians(theta_deg)
            for ci, attach_idx in enumerate(attach_ids):
                base_t = parent.points[attach_idx]
                d_parent = _limb_tangent(parent.points, attach_idx)
                side, up_perp = _lateral_basis(d_parent)
                frac_phi = (ci * 0.61803398875 + parent.limb_id * 0.381966) % 1.0
                if habit.name == "japanese_maple":
                    # Alternate the dominant fan direction along each layer, keeping
                    # offshoots nearly sideways so a pad stays a thin layer (#1235).
                    sign = 1.0 if ((parent.limb_id + ci) % 2 == 0) else -1.0
                    phi = sign * (0.5 * math.pi + float(rng.uniform(-0.26, 0.26)))
                else:
                    phi = (-1.15 + 2.30 * frac_phi) + float(rng.uniform(-0.22, 0.22))
                lat = math.cos(phi) * up_perp + math.sin(phi) * side
                d0 = normalize_vec(
                    (math.cos(theta) * d_parent + math.sin(theta) * lat)[None, :]
                )[0]
                child_len = (
                    parent.length_cm
                    * habit.offshoot_scale
                    * float(rng.uniform(0.76, 1.24))
                )
                child_len = max(child_len, step_cm * 0.9)
                pts = _grow_limb(
                    base_t,
                    d0,
                    child_len,
                    step_cm,
                    limb_tip_z,
                    habit,
                    height_cm,
                    rng,
                    min_segments=2,
                    max_segments=8,
                    bend_gain=(0.8 if child_order >= 3 else 1.0) * plan_bend,
                )
                add_limb(parent, attach_idx, child_order, "lateral", pts)

    # Normalize the plan points; importance is the subtree's total limb length.
    inv = np.array([1.0 / max(radius_cm, 1e-6), 1.0 / max(radius_cm, 1e-6),
                    1.0 / max(height_cm, 1e-6)], dtype=np.float64)
    for lb in limbs:
        lb.points = np.ascontiguousarray(lb.points * inv[None, :], dtype=np.float64)
        lb.importance = float(lb.length_cm)
    for lb in reversed(limbs[1:]):
        if lb.parent_limb >= 0:
            limbs[lb.parent_limb].importance += lb.importance
    return limbs


def _instantiate_plan(
    limbs: list[_PlanLimb],
    habit: TreeHabit,
    lod: int,
    plan_cap: int,
    height_cm: float,
    radius_cm: float,
) -> tuple[
    np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray
]:
    """Map the normalized plan to one LOD's macro skeleton arrays (#1231)."""
    n_limbs = len(limbs)
    selected = [False] * n_limbs
    selected[0] = True
    for i, lb in enumerate(limbs):
        if lb.order <= 1:
            selected[i] = True

    def kept_indices(i: int, ids: list[int]) -> list[int]:
        lb = limbs[i]
        k = len(lb.points)
        if i == 0:
            if lod == LOD2:
                keep = {0, k - 1}
                for child_id in ids:
                    child = limbs[child_id]
                    if child.parent_limb == 0:
                        keep.add(child.attach_index)
                return sorted(keep)
            return list(range(k))
        if lb.order <= 1 and lod == LOD2:
            return sorted({1, k - 1}) if k > 1 else []
        return list(range(k))

    def cost(ids: list[int]) -> int:
        total = 0
        for i in ids:
            kept = kept_indices(i, ids)
            total += len(kept) if i == 0 else len([k for k in kept if k > 0])
        return total

    base_ids = [i for i, ok in enumerate(selected) if ok]
    base_cost = cost(base_ids)
    target_cap = max(int(plan_cap), base_cost)
    if lod == LOD0:
        candidates = [i for i in range(1, n_limbs) if limbs[i].order >= 2]
    elif lod == 1:
        candidates = [i for i in range(1, n_limbs) if limbs[i].order == 2]
    else:
        candidates = []
    ordered = sorted(candidates, key=lambda i: (-limbs[i].importance, i))
    if lod == 1:
        # Thin by subtree importance at distance, but keep at least one finer-order
        # child on every principal limb before adding a second child anywhere.
        first_by_parent: dict[int, int] = {}
        for i in ordered:
            parent = limbs[i].parent_limb
            if parent >= 0 and parent not in first_by_parent:
                first_by_parent[parent] = i
        reserved = list(first_by_parent.values())
        ordered = reserved + [i for i in ordered if i not in set(reserved)]
    for i in ordered:
        parent = limbs[i].parent_limb
        if parent >= 0 and not selected[parent]:
            continue
        trial = [j for j, ok in enumerate(selected) if ok] + [i]
        if cost(trial) <= target_cap:
            selected[i] = True

    selected_ids = [i for i, ok in enumerate(selected) if ok]
    kept_by_limb = {i: kept_indices(i, selected_ids) for i in selected_ids}
    scale = np.array([radius_cm, radius_cm, height_cm], dtype=np.float64)
    pos_list: list[np.ndarray] = []
    parent_list: list[int] = []
    order_list: list[int] = []
    dirs_list: list[np.ndarray] = []
    role_list: list[int] = []
    cont_list: list[int] = []
    maps: dict[int, dict[int, int]] = {}
    up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    for i in selected_ids:
        lb = limbs[i]
        kept = kept_by_limb[i]
        pts_cm = lb.points * scale[None, :]
        mapping: dict[int, int] = {}
        if i == 0:
            first_k = kept[0]
            pos_list.append(pts_cm[first_k].copy())
            parent_list.append(-1)
            order_list.append(0)
            dirs_list.append(up.copy())
            role_list.append(0)
            cont_list.append(-1)
            mapping[first_k] = 0
            prev_node = 0
            for k in kept[1:]:
                nidx = len(pos_list)
                pos_list.append(pts_cm[k].copy())
                parent_list.append(prev_node)
                order_list.append(0)
                d = pts_cm[k] - pos_list[prev_node]
                dn = float(np.linalg.norm(d))
                dirs_list.append(d / dn if dn > 1e-9 else up.copy())
                role_list.append(0)
                cont_list.append(-1)
                cont_list[prev_node] = nidx
                mapping[k] = nidx
                prev_node = nidx
        else:
            parent_node = maps[lb.parent_limb][lb.attach_index]
            prev_node = parent_node
            role_flag = 0 if lb.role == "leader" else (2 if lb.role == "leader_fork" else 1)
            first = True
            for k in kept:
                if k == 0:
                    continue
                nidx = len(pos_list)
                pos_list.append(pts_cm[k].copy())
                parent_list.append(prev_node)
                order_list.append(int(lb.order))
                d = pts_cm[k] - pos_list[prev_node]
                dn = float(np.linalg.norm(d))
                dirs_list.append(d / dn if dn > 1e-9 else up.copy())
                role_list.append(role_flag)
                cont_list.append(-1)
                if not first:
                    cont_list[prev_node] = nidx
                mapping[k] = nidx
                prev_node = nidx
                first = False
        maps[i] = mapping
    del habit
    return (
        np.asarray(pos_list, dtype=np.float64),
        np.asarray(parent_list, dtype=np.int32),
        np.asarray(order_list, dtype=np.int32),
        np.asarray(dirs_list, dtype=np.float64),
        np.asarray(role_list, dtype=np.int32),
        np.asarray(cont_list, dtype=np.int32),
    )


def _grow_habit_skeleton(
    height_cm: float,
    radius_cm: float,
    crown: CrownTraits,
    branching: BranchingTraits,
    rng: np.random.Generator,
    *,
    max_nodes: int,
    attractors: int | None,
    trunk_base_xy: tuple[float, float],
    habit: TreeHabit,
    fine_rng: np.random.Generator | None,
    lod: int,
) -> Skeleton:
    """Habit-driven skeleton for the resolved broadleaf tree species (#1231, #1235)."""
    # #1235: a smaller measured plant keeps the same primary forks but fewer terminal
    # descendants.  The primary plan runs first with the unchanged seed stream, then
    # attractors, node cap and fine ends all scale smoothly with height.
    size_share = _habit_size_complexity(height_cm)
    base_attr = attractors if attractors is not None else branching.attractors
    num_attr = max(12, int(round(base_attr * size_share)))
    if habit.name == "japanese_maple":
        # Keep the layered fans legible: fewer filler attractors, leaving the fine
        # ends to detail the pad edges (#1235).
        num_attr = max(12, int(round(num_attr * 0.45)))
    cap = max(int(round(max(max_nodes, 32) * size_share)), 32)
    fine_ends = (
        max(1, int(round(habit.fine_ends * size_share))) if habit.fine_ends > 0 else 0
    )
    step = max(height_cm * 0.048, 1.5)
    up_vec = np.array([0.0, 0.0, 1.0], dtype=np.float64)

    limbs = _build_primary_plan(
        habit, height_cm, radius_cm, crown, branching, rng, trunk_base_xy
    )
    plan_rad_limit, lateral_limit = _lateral_limits(habit, radius_cm)
    base_xy = np.asarray(trunk_base_xy, dtype=np.float64)
    if lod == LOD2 and habit.name == "birch":
        # The far birch crown carries large leaf patches: keep the same plan and
        # coarse fork directions but a slightly narrower scaffold at LOD2 so the
        # span fit retains leaf coverage (#1231).
        plan_rad_limit = radius_cm * 0.68
        lateral_limit = radius_cm * 0.70
    fine_reserve = 0
    if lod == LOD0 and fine_ends > 0:
        fine_reserve = min(int(fine_ends) * 6, cap // 4)
    if lod == LOD0:
        macro_cap = cap - fine_reserve
        plan_cap = macro_cap
    else:
        macro_cap = cap
        plan_cap = max(0, cap - max(4, cap // 4))

    pos0, parent0, order0, dirs0, role0, plan_cont0 = _instantiate_plan(
        limbs, habit, lod, plan_cap, height_cm, radius_cm
    )
    if lod == LOD2 and habit.name == "birch":
        _limit_radius(pos0, base_xy, plan_rad_limit)
        for i in range(1, len(pos0)):
            d = pos0[i] - pos0[int(parent0[i])]
            dn = float(np.linalg.norm(d))
            if dn > 1e-9:
                dirs0[i] = d / dn
    n = len(pos0)
    if n > cap:
        # _instantiate_plan keeps the bounded primary scaffold as the minimum plan;
        # when a caller's max_nodes is below its size, grow the working buffer so
        # the plan is neither truncated nor broadcast into a smaller array (#1231).
        cap = n
    pos = np.zeros((cap, 3), dtype=np.float64)
    parent = np.full(cap, -1, dtype=np.int32)
    order = np.zeros(cap, dtype=np.int32)
    dirs = np.zeros((cap, 3), dtype=np.float64)
    role = np.ones(cap, dtype=np.int32)
    plan_cont = np.full(cap, -1, dtype=np.int32)
    pos[:n] = pos0
    parent[:n] = parent0
    order[:n] = order0
    dirs[:n] = dirs0
    role[:n] = role0
    plan_cont[:n] = plan_cont0

    # Space colonisation grows finer tips from the planned scaffold.
    attr = _sample_crown_attractors(num_attr, height_cm, radius_cm, crown, rng)
    active = np.ones(len(attr), dtype=bool)
    kill_r2 = max(step * 1.45, step * 1.15) ** 2
    influence_r2 = max(height_cm * 0.34, step * 3.5) ** 2
    if len(attr):
        diff0 = attr[:, None, :] - pos[None, :n, :]
        d2_0 = (diff0 * diff0).sum(axis=2)
        nearest_node = d2_0.argmin(axis=1).astype(np.int32)
        d2_min = d2_0[np.arange(len(attr)), nearest_node]
        active &= d2_min > kill_r2
    else:
        nearest_node = np.zeros(0, dtype=np.int32)
        d2_min = np.zeros(0, dtype=np.float64)

    max_iters = 56
    for _ in range(max_iters):
        if n >= macro_cap or not np.any(active):
            break
        act_idx = np.flatnonzero(active)
        in_range = d2_min[act_idx] <= influence_r2
        if not np.any(in_range):
            break
        valid_attr = act_idx[in_range]
        winners = nearest_node[valid_attr]
        vecs = attr[valid_attr] - pos[winners]
        dists = np.sqrt(np.maximum(d2_min[valid_attr], 1e-12))[:, None]
        unit_vecs = vecs / dists
        unique_parents, inv = np.unique(winners, return_inverse=True)
        sums = np.zeros((len(unique_parents), 3), dtype=np.float64)
        np.add.at(sums, inv, unit_vecs)
        child_counts = np.bincount(parent[1:n], minlength=n)
        old_n = n
        for p_idx, pull in zip(unique_parents, sums, strict=True):
            if n >= macro_cap:
                break
            p_i = int(p_idx)
            if order[p_i] == 0:
                # The planned limbs own every trunk fork; colonisation extends them
                # with finer orders instead of sprouting extra rods from the trunk.
                continue
            pull_dir = normalize_vec(pull[None, :])[0]
            jitter = rng.normal(0.0, branching.gnarl, size=3)
            raw_dir = (
                0.32 * dirs[p_i]
                + 0.68 * pull_dir
                + branching.apical_bias * up_vec
                + jitter
            )
            if habit.name == "japanese_maple":
                # Lateral fans grow sideways; the short fine ends lift separately.
                raw_dir[2] *= 0.22
            if crown.shape == "weeping" and order[p_i] >= 2 and habit.name != "willow":
                raw_dir[2] -= 0.35
            pendent_tips = (
                habit.end_droop_deg > 0.0
                and not (habit.name == "willow" and crown.shape != "weeping")
            )
            if pendent_tips and order[p_i] >= 1:
                # Pendent terminal habit continues into the finer grown tips.  Birch and
                # willow turn strongly; apple's slight terminal droop stays gentle so its
                # broad orchard scaffold does not read as weeping (#1231, #1235).
                droop_gain = min(
                    1.0,
                    abs(math.sin(math.radians(max(habit.end_droop_deg, 0.0)))) / 0.6,
                )
                raw_dir[2] -= 0.55 * droop_gain * min(
                    1.0, 0.5 + 0.35 * float(order[p_i])
                )
            elif (
                habit.name == "cherry"
                and habit.end_droop_deg < 0.0
                and order[p_i] >= 1
            ):
                # Ascending fine ends (Japanese maple, cherry) keep their lifted
                # terminal tendency; oak's #1231 path stays unchanged.
                raw_dir[2] += 0.50 * min(
                    1.0, 0.5 + 0.35 * float(order[p_i])
                ) * (-math.sin(math.radians(habit.end_droop_deg)))
            new_dir = normalize_vec(raw_dir[None, :])[0]
            new_pos = pos[p_i] + new_dir * step
            new_pos[2] = max(
                new_pos[2], height_cm * (0.08 if habit.name == "willow" else 0.05)
            )
            dx = float(new_pos[0] - base_xy[0])
            dy = float(new_pos[1] - base_xy[1])
            rr = math.hypot(dx, dy)
            if rr > lateral_limit:
                f = lateral_limit / max(rr, 1e-9)
                new_pos[0] = base_xy[0] + dx * f
                new_pos[1] = base_xy[1] + dy * f
            pos[n] = new_pos
            parent[n] = p_i
            order[n] = min(order[p_i] + (1 if child_counts[p_i] > 0 else 0), 5)
            dirs[n] = new_dir
            role[n] = 1
            child_counts[p_i] += 1
            n += 1
        if n == old_n:
            break
        act_idx = np.flatnonzero(active)
        new_diff = attr[act_idx, None, :] - pos[None, old_n:n, :]
        new_d2 = (new_diff * new_diff).sum(axis=2)
        best_local = new_d2.argmin(axis=1)
        best_d2 = new_d2[np.arange(len(act_idx)), best_local]
        improved = best_d2 < d2_min[act_idx]
        if np.any(improved):
            imp_attr = act_idx[improved]
            d2_min[imp_attr] = best_d2[improved]
            nearest_node[imp_attr] = old_n + best_local[improved]
            active[imp_attr] = d2_min[imp_attr] > kill_r2

    parent = parent[:n].copy()
    order = order[:n].copy()
    dirs = dirs[:n].copy()
    role = role[:n].copy()
    plan_cont = plan_cont[:n].copy()

    # Macro pipe-model radii + continuation, computed before the fine pass so the
    # second pass cannot inflate the trunk (#1231).
    tip_r = max(height_cm * branching.trunk_base_ratio * 0.16, 0.35)
    power = max(branching.pipe_exponent, 1.8)
    accum = np.full(n, tip_r**power, dtype=np.float64)
    has_child = np.zeros(n, dtype=bool)
    has_child[parent[1:]] = True
    leader_terms = (~has_child) & (role == 0)
    accum[leader_terms] *= 1.0 + 0.6 * habit.leader_persistence
    continuation = np.full(n, -1, dtype=np.int32)
    best_child_weight = np.full(n, -1.0, dtype=np.float64)
    for i in range(n - 1, 0, -1):
        p_i = int(parent[i])
        if p_i >= 0:
            has_child[p_i] = True
            accum[p_i] += accum[i]
            align = max(0.1, float(np.dot(dirs[p_i], dirs[i])))
            weight = accum[i] * (0.65 + 0.35 * align)
            if weight > best_child_weight[p_i]:
                best_child_weight[p_i] = weight
                continuation[p_i] = i
    radii = accum ** (1.0 / power)
    # The visible continuation of a fork is its thickest child, so the main axis never
    # reads thinner than a side branch (#1231). A planned continuation keeps the tie.
    child_lists: list[list[int]] = [[] for _ in range(n)]
    for i in range(1, n):
        child_lists[int(parent[i])].append(i)
    for p_i in range(n):
        kids = child_lists[p_i]
        if not kids:
            continue
        top_r = max(radii[k] for k in kids)
        planned = int(plan_cont[p_i])
        if planned in kids and radii[planned] >= top_r - 1e-9:
            continuation[p_i] = planned
        else:
            continuation[p_i] = max(kids, key=lambda k: radii[k])
    max_trunk_r = max(height_cm * 0.055, radius_cm * 0.18, tip_r * 2.5)
    if radii[0] > max_trunk_r:
        scale_r = (max_trunk_r - tip_r) / max(radii[0] - tip_r, 1e-6)
        radii = tip_r + (radii - tip_r) * scale_r
    radii[0] *= 1.18

    # Local second pass: split ranked true terminal ends into short tapered twigs.
    if lod == LOD0 and fine_ends > 0 and n < cap:
        path_len = np.zeros(n, dtype=np.float64)
        for i in range(1, n):
            p_i = int(parent[i])
            path_len[i] = path_len[p_i] + float(np.linalg.norm(pos[i] - pos[p_i]))
        terms = np.flatnonzero(~has_child)
        if len(terms):
            radial = np.hypot(pos[:n, 0], pos[:n, 1]) / max(radius_cm, 1e-6)
            zfrac = pos[:n, 2] / max(height_cm, 1e-6)
            score = path_len + 0.35 * height_cm * np.clip(radial, 0.0, 2.0) + 0.15 * height_cm * zfrac
            ranked = terms[np.lexsort((terms, -score[terms]))]
            # The leader apex always takes the first fine-twig pass, so the crown
            # top tapers into twigs instead of ending in a blunt stub (#1231).
            leader_terms = np.flatnonzero((~has_child) & (role == 0))
            if len(leader_terms):
                leader_apex = int(leader_terms[np.argmax(pos[leader_terms, 2])])
                ranked = np.concatenate(
                    ([leader_apex], ranked[ranked != leader_apex])
                )
            base_wood_tris = 2 * 7 * max(n - 1, 0)
            tri_spare = triangle_budget_for_lod(lod) - base_wood_tris - 12000
            max_fine_nodes = min(cap - n, max(0, tri_spare // 6))
            frng = (
                fine_rng
                if fine_rng is not None
                else np.random.default_rng(int(rng.integers(0, 2**63 - 1)))
            )
            radii_all = np.zeros(cap, dtype=np.float64)
            radii_all[:n] = radii
            cont_all = np.full(cap, -1, dtype=np.int32)
            cont_all[:n] = continuation
            parent_cap = np.full(cap, -1, dtype=np.int32)
            parent_cap[:n] = parent
            parent = parent_cap
            order_cap = np.zeros(cap, dtype=np.int32)
            order_cap[:n] = order
            order = order_cap
            dirs_cap = np.zeros((cap, 3), dtype=np.float64)
            dirs_cap[:n] = dirs
            dirs = dirs_cap
            role_cap = np.ones(cap, dtype=np.int32)
            role_cap[:n] = role
            role = role_cap
            fine_pendent = (
                habit.end_droop_deg > 0.0
                and not (habit.name == "willow" and crown.shape != "weeping")
            )
            fine_droop_deg = habit.end_droop_deg if fine_pendent else 0.0
            tip_target_z = float(
                np.clip(math.sin(math.radians(-fine_droop_deg)), -0.85, 0.85)
            )
            drop_bias = up_vec * (tip_target_z * 0.35)
            started = n
            for end_rank, term in enumerate(ranked):
                if end_rank >= fine_ends or n >= cap:
                    break
                if n - started >= max_fine_nodes or cap - n < 4:
                    break
                in_dir = dirs[int(term)]
                side, up_perp = _lateral_basis(in_dir)
                phi0 = float(frng.uniform(0.0, 2.0 * math.pi))
                for run_i in range(2):
                    n_seg = 2 + int(frng.integers(0, 2))
                    if cap - n < n_seg or n - started + n_seg > max_fine_nodes:
                        break
                    phi = (
                        phi0
                        + run_i * (math.pi * 0.85 + float(frng.uniform(-0.35, 0.35)))
                        + float(frng.uniform(-0.25, 0.25))
                    )
                    theta = math.radians(float(frng.uniform(24.0, 52.0)))
                    lat = math.cos(phi) * up_perp + math.sin(phi) * side
                    d0 = normalize_vec(
                        (
                            math.cos(theta) * in_dir
                            + math.sin(theta) * lat
                            + drop_bias
                        )[None, :]
                    )[0]
                    h = d0.copy()
                    h[2] = 0.0
                    hn = float(np.linalg.norm(h))
                    if hn < 1e-4:
                        h = side.copy()
                        hn = max(float(np.linalg.norm(h)), 1e-9)
                    h = h / hn
                    drift = float(frng.uniform(-0.45, 0.45))
                    c, s = math.cos(drift), math.sin(drift)
                    hx = h[0] * c - h[1] * s
                    hy = h[0] * s + h[1] * c
                    h_scale = math.sqrt(max(1.0 - tip_target_z * tip_target_z, 0.0))
                    tip = normalize_vec(
                        np.array([[hx * h_scale, hy * h_scale, tip_target_z]], dtype=np.float64)
                    )[0]
                    corr = float(np.clip(habit.bend_correlation * 0.8, 0.0, 0.95))
                    bend_state = frng.normal(0.0, 1.0, size=2)
                    amp0 = math.radians(10.0)
                    prev_idx = int(term)
                    r_parent = float(radii_all[int(term)])
                    p = pos[int(term)].copy()
                    for k in range(n_seg):
                        f = (k + 1) / n_seg
                        w = f**1.15
                        base = (1.0 - w) * d0 + w * tip
                        bn = float(np.linalg.norm(base))
                        d = base / bn if bn > 1e-9 else tip
                        b_side, b_up = _lateral_basis(d)
                        rv = frng.normal(0.0, 1.0, size=2)
                        bend_state = (
                            corr * bend_state
                            + math.sqrt(max(1.0 - corr * corr, 0.0)) * rv
                        )
                        amp = amp0 * max(1.0 - 0.65 * f, 0.25)
                        if k == n_seg - 1:
                            amp *= 0.45
                        d = d + amp * (bend_state[0] * b_side + bend_state[1] * b_up)
                        dn = float(np.linalg.norm(d))
                        d = d / dn if dn > 1e-9 else tip
                        seg_len = step * float(frng.uniform(0.2, 0.5))
                        p = p + d * seg_len
                        p[2] = min(
                            max(
                                float(p[2]),
                                height_cm * (0.085 if habit.name == "willow" else 0.02),
                            ),
                            height_cm * 0.992,
                        )
                        dx = float(p[0] - base_xy[0])
                        dy = float(p[1] - base_xy[1])
                        rr = math.hypot(dx, dy)
                        if rr > lateral_limit:
                            f = lateral_limit / max(rr, 1e-9)
                            p[0] = base_xy[0] + dx * f
                            p[1] = base_xy[1] + dy * f
                        idx_new = n
                        pos[n] = p
                        parent[n] = prev_idx
                        order[n] = FINE_TWIG_ORDER
                        dirs[n] = d
                        role[n] = 1
                        radii_all[n] = max(r_parent * (0.58 ** (k + 1)), 0.05)
                        cont_all[n] = -1
                        if cont_all[prev_idx] < 0:
                            cont_all[prev_idx] = idx_new
                        prev_idx = idx_new
                        n += 1
            radii = radii_all[:n].copy()
            continuation = cont_all[:n].copy()
            has_child = np.zeros(n, dtype=bool)
            has_child[parent[1:n]] = True

    pos = pos[:n].copy()
    parent = parent[:n].copy()
    order = order[:n].copy()
    # A recipe's canopy lean shears the finished scaffold with height, so the crown
    # leans toward the bias azimuth on every seed without moving the trunk base (#1040).
    if crown.lobe_bias_strength > 0.0:
        share = min(crown.lobe_bias_strength, LEAN_STRENGTH_FULL) / LEAN_STRENGTH_FULL
        bias_rad = math.radians(crown.lobe_bias_az_deg)
        lean_vec = np.array(
            [math.sin(bias_rad) * max(radius_cm * 0.92, 2.0),
             math.cos(bias_rad) * max(radius_cm * 0.92 * crown.aspect_xy, 2.0)],
            dtype=np.float64,
        ) * (LEAN_OFFSET_SHARE * share * 2.0)
        frac = np.clip(pos[:, 2] / max(height_cm, 1e-6), 0.0, 1.0)
        pos[:, 0] += lean_vec[0] * frac
        pos[:, 1] += lean_vec[1] * frac
    radii = np.asarray(radii, dtype=np.float64)
    continuation = np.asarray(continuation, dtype=np.int32)
    if len(has_child) != n:
        has_child = np.zeros(n, dtype=bool)
        has_child[parent[1:]] = True
    terminals = np.flatnonzero(~has_child).astype(np.int32)
    high_internal = np.flatnonzero(has_child & (order >= 2)).astype(np.int32)
    tips = np.concatenate([terminals, high_internal]).astype(np.int32)
    if len(tips) == 0:
        tips = np.arange(max(0, n - 4), n, dtype=np.int32)
    return Skeleton(
        positions=pos,
        parents=parent,
        radii=radii,
        order=order,
        tip_indices=tips,
        continuation=continuation,
    )


def grow_skeleton(
    height_cm: float,
    radius_cm: float,
    crown: CrownTraits,
    branching: BranchingTraits,
    rng: np.random.Generator,
    *,
    max_nodes: int = 650,
    attractors: int | None = None,
    trunk_base_xy: tuple[float, float] = (0.0, 0.0),
    habit: TreeHabit | None = None,
    fine_rng: np.random.Generator | None = None,
    lod: int = LOD0,
) -> Skeleton:
    """Grow a space-colonisation skeleton for a tree or woody shrub."""
    if habit is not None and not habit.is_neutral() and int(branching.basal_stems) <= 1:
        return _grow_habit_skeleton(
            height_cm,
            radius_cm,
            crown,
            branching,
            rng,
            max_nodes=max_nodes,
            attractors=attractors,
            trunk_base_xy=trunk_base_xy,
            habit=habit,
            fine_rng=fine_rng,
            lod=lod,
        )
    num_attr = attractors if attractors is not None else branching.attractors
    attr = _sample_crown_attractors(num_attr, height_cm, radius_cm, crown, rng)
    active = np.ones(len(attr), dtype=bool)

    step = max(height_cm * 0.048, 1.5)
    kill_r2 = max(step * 1.45, step * 1.15) ** 2
    influence_r2 = max(height_cm * 0.34, step * 3.5) ** 2

    cap = max(max_nodes, 32)
    pos = np.zeros((cap, 3), dtype=np.float64)
    parent = np.full(cap, -1, dtype=np.int32)
    order = np.zeros(cap, dtype=np.int32)
    dirs = np.zeros((cap, 3), dtype=np.float64)

    stems = max(1, min(int(branching.basal_stems), 5))
    if stems > 1:
        n = _seed_forked_base(
            pos, parent, order, dirs, cap, rng, height_cm, crown, branching, step, trunk_base_xy,
        )
    else:
        # 1. Grow trunk from base to crown base with subtle seed-dependent lean
        trunk_top_z = height_cm * max(crown.trunk_share, 0.18)
        trunk_steps = max(3, min(14, int(round(trunk_top_z / step))))
        lean_angle = float(rng.uniform(0.0, 2.0 * math.pi))
        lean_mag = float(rng.uniform(0.03, 0.14)) * min(radius_cm, height_cm * 0.22)
        lean_dx = math.cos(lean_angle) * lean_mag / trunk_steps
        lean_dy = math.sin(lean_angle) * lean_mag / trunk_steps
        dz = trunk_top_z / trunk_steps

        pos[0] = [trunk_base_xy[0], trunk_base_xy[1], 0.0]
        dirs[0] = [0.0, 0.0, 1.0]
        n = 1
        for _i in range(1, trunk_steps + 1):
            if n >= cap:
                break
            wobble = rng.normal(0.0, step * 0.05, size=2)
            nxt = pos[n - 1] + np.array([lean_dx + wobble[0], lean_dy + wobble[1], dz])
            nxt[2] = max(nxt[2], pos[n - 1, 2] + dz * 0.5)
            pos[n] = nxt
            parent[n] = n - 1
            order[n] = 0
            dirs[n] = normalize_vec((pos[n] - pos[n - 1])[None, :])[0]
            n += 1

        # 2. Seed primary scaffold limbs at the crown collar so branches reach all lobes
        collar_idx = n - 1
        n_scaffold = int(rng.integers(3, 6))
        scaf_az = np.linspace(0.0, 2.0 * math.pi, n_scaffold, endpoint=False) + rng.uniform(
            -0.42, 0.42, size=n_scaffold
        )
        for k in range(n_scaffold):
            if n >= cap:
                break
            elev = float(rng.uniform(0.32, 0.72))
            d = normalize_vec(
                np.array(
                    [[math.cos(scaf_az[k]) * math.cos(elev), math.sin(scaf_az[k]) * math.cos(elev), math.sin(elev)]]
                )
            )[0]
            spawn_parent = max(1, collar_idx - int(rng.integers(0, min(2, collar_idx))))
            pos[n] = pos[spawn_parent] + d * step
            parent[n] = spawn_parent
            order[n] = 1
            dirs[n] = d
            n += 1

    # Incremental nearest-node tables for active attractors
    diff0 = attr[:, None, :] - pos[None, :n, :]
    d2_0 = (diff0 * diff0).sum(axis=2)
    nearest_node = d2_0.argmin(axis=1).astype(np.int32)
    d2_min = d2_0[np.arange(len(attr)), nearest_node]
    active &= d2_min > kill_r2

    up_vec = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    max_iters = 56
    for _ in range(max_iters):
        if n >= cap or not np.any(active):
            break
        act_idx = np.flatnonzero(active)
        in_range = d2_min[act_idx] <= influence_r2
        if not np.any(in_range):
            break

        valid_attr = act_idx[in_range]
        winners = nearest_node[valid_attr]
        vecs = attr[valid_attr] - pos[winners]
        dists = np.sqrt(np.maximum(d2_min[valid_attr], 1e-12))[:, None]
        unit_vecs = vecs / dists

        unique_parents, inv = np.unique(winners, return_inverse=True)
        sums = np.zeros((len(unique_parents), 3), dtype=np.float64)
        np.add.at(sums, inv, unit_vecs)

        child_counts = np.bincount(parent[1:n], minlength=n)
        old_n = n
        for p_idx, pull in zip(unique_parents, sums, strict=True):
            if n >= cap:
                break
            p_i = int(p_idx)
            pull_dir = normalize_vec(pull[None, :])[0]
            # Blend parent inertia, attractor pull, tropism, and seed jitter
            jitter = rng.normal(0.0, branching.gnarl, size=3)
            raw_dir = (
                0.32 * dirs[p_i]
                + 0.68 * pull_dir
                + branching.apical_bias * up_vec
                + jitter
            )
            if crown.shape == "weeping" and order[p_i] >= 2:
                raw_dir[2] -= 0.35
            new_dir = normalize_vec(raw_dir[None, :])[0]
            new_pos = pos[p_i] + new_dir * step
            new_pos[2] = max(new_pos[2], height_cm * 0.05)

            pos[n] = new_pos
            parent[n] = p_i
            is_fork = child_counts[p_i] > 0
            order[n] = min(order[p_i] + (1 if is_fork else 0), 5)
            dirs[n] = new_dir
            child_counts[p_i] += 1
            n += 1

        if n == old_n:
            break

        # Incremental distance update against only the newly added nodes [old_n:n]
        act_idx = np.flatnonzero(active)
        new_diff = attr[act_idx, None, :] - pos[None, old_n:n, :]
        new_d2 = (new_diff * new_diff).sum(axis=2)
        best_local = new_d2.argmin(axis=1)
        best_d2 = new_d2[np.arange(len(act_idx)), best_local]
        improved = best_d2 < d2_min[act_idx]
        if np.any(improved):
            imp_attr = act_idx[improved]
            d2_min[imp_attr] = best_d2[improved]
            nearest_node[imp_attr] = old_n + best_local[improved]
            active[imp_attr] = d2_min[imp_attr] > kill_r2

    pos = pos[:n]
    parent = parent[:n]
    order = order[:n]
    dirs = dirs[:n]

    # 3. Pipe-model radius propagation + continuation child selection
    tip_r = max(height_cm * branching.trunk_base_ratio * 0.16, 0.35)
    power = max(branching.pipe_exponent, 1.8)
    accum = np.full(n, tip_r**power, dtype=np.float64)
    has_child = np.zeros(n, dtype=bool)
    continuation = np.full(n, -1, dtype=np.int32)
    best_child_weight = np.full(n, -1.0, dtype=np.float64)

    for i in range(n - 1, 0, -1):
        p_i = int(parent[i])
        if p_i >= 0:
            has_child[p_i] = True
            accum[p_i] += accum[i]
            # Prefer straightest, thickest child as continuation of the limb
            align = max(0.1, float(np.dot(dirs[p_i], dirs[i])))
            weight = accum[i] * (0.65 + 0.35 * align)
            if weight > best_child_weight[p_i]:
                best_child_weight[p_i] = weight
                continuation[p_i] = i

    radii = accum ** (1.0 / power)
    max_trunk_r = max(height_cm * 0.055, radius_cm * 0.18, tip_r * 2.5)
    if radii[0] > max_trunk_r:
        scale = (max_trunk_r - tip_r) / max(radii[0] - tip_r, 1e-6)
        radii = tip_r + (radii - tip_r) * scale
    # Subtle root flare at base node
    radii[0] *= 1.18

    tips = np.flatnonzero(~has_child | (order >= 2)).astype(np.int32)
    if len(tips) == 0:
        tips = np.arange(max(0, n - 4), n, dtype=np.int32)

    return Skeleton(
        positions=pos,
        parents=parent,
        radii=radii,
        order=order,
        tip_indices=tips,
        continuation=continuation,
    )


__all__ = [
    "APPLE_HABIT",
    "BIRCH_HABIT",
    "CHERRY_HABIT",
    "FINE_TWIG_ORDER",
    "JAPANESE_MAPLE_HABIT",
    "NEUTRAL_HABIT",
    "OAK_HABIT",
    "Skeleton",
    "TreeHabit",
    "WILLOW_HABIT",
    "grow_skeleton",
    "tree_habit_for",
]
