"""Forged herbaceous archetypes for Plant Forge (Phase 17 L3.3, #387):
rosettes, grasses, pinnate/feathery leaves, alliums, heads, ground covers, and flowers.

Handles ``"rosette"``, ``"grass"``, ``"feathery"``, ``"allium"``, ``"head"``,
``"ground"``, and ``"flower"`` recipes across ``LOD0`` (≤ 25k tris), ``LOD1``
(≤ 6k tris), and ``LOD2`` (≤ 800 tris).

Qt-free: standard library + NumPy only.
"""

from __future__ import annotations

import math

import numpy as np

from ..plant_art import PALETTES, recipe_for
from ..plant_art.traits3d import RosetteTraits, Traits3D
from ..scene3d.color import srgb_to_linear
from ..scene3d.mesh import MeshPart
from .accents import (
    FLOWER_PART,
    FLOWER_PHASE_MAX,
    PETAL_RISE_PER_CUP,
    bulb_flower_facings,
    far_flower_tint,
    far_patches_geo,
    flower_accent_colour,
    flower_part,
    flowers_geo,
    sculpted_bulb_units_geo,
    with_phase,
)
from .assemble import PART_WOOD, fit_forged_parts
from .budget import bulb_unit_geometry, sculpted_bulb_kind
from .foliage import (
    RawGeo,
    concat_geo,
    crown_leaf_budget,
    empty_geo,
    micro_leaves,
    normalize_vec,
    palette_leaf_colors,
)
from .lod import LOD0, LOD1, LOD2, triangle_budget_for_lod, validate_lod
from .trees import bark_linear_rgba
from .tube import frustum_tubes

GOLDEN_ANGLE: float = math.pi * (3.0 - math.sqrt(5.0))


#: How far a pinned leaf may turn off its plan axis (rad): within it the leaf's tip stays
#: inside REACH_MAX once the fit has scaled the box to the canopy (cos 0.15 = 0.989).
_AXIS_PIN_JITTER: float = 0.15


def _pin_spread_to_axes(azimuths: np.ndarray, reaches: np.ndarray, rng: np.random.Generator) -> None:
    """Turn the last four leaves (the outermost) onto the plan's four axes at the
    clump's longest reach, in place (#940). The fit scales the clump's BOX to the canopy
    diameter and then pulls every vertex beyond ``REACH_MAX`` back onto the circle: with
    a few leaves the box's extremes sit on diagonals, the pull takes them in, and the
    clump came out at 0.87 of its spread (a daffodil at LOD2). Leaves along the axes
    hold the box's extremes where the pull never reaches."""
    k = min(4, len(azimuths))
    azimuths[-k:] = np.arange(k) * (math.pi / 2.0) + rng.uniform(-_AXIS_PIN_JITTER, _AXIS_PIN_JITTER, size=k)
    reaches[-k:] = float(reaches.max())


def _seed_rng(seed: int, salt: int) -> np.random.Generator:
    mixed = ((int(seed) * 2654435761) ^ salt) & 0xFFFFFFFFFFFFFFFF
    return np.random.default_rng(mixed)


def _curved_blades_geo(
    origins: np.ndarray,
    azimuths: np.ndarray,
    reaches: np.ndarray,
    peak_z: np.ndarray,
    tip_z: np.ndarray,
    base_widths: np.ndarray,
    tip_width_ratio: float,
    segs: int,
    colors_per_blade: np.ndarray,
    rng: np.random.Generator,
    *,
    center: np.ndarray,
    cup: float = 0.08,
) -> RawGeo:
    """Build multi-segment arched/cupped blades ``(B, segs)`` as a single ``RawGeo``."""
    b = len(origins)
    if b == 0:
        return empty_geo()

    s_Count = max(int(segs), 2)
    t = np.linspace(0.0, 1.0, s_Count + 1, dtype=np.float64)[None, :]  # (1, S+1)

    cos_az = np.cos(azimuths)[:, None]
    sin_az = np.sin(azimuths)[:, None]
    horiz_r = reaches[:, None] * (t**0.92)

    # Quadratic Bezier arch in Z from origin_z through peak_z to tip_z
    z0 = origins[:, 2:3]
    zp = peak_z[:, None]
    zt = tip_z[:, None]
    z_curve = ((1.0 - t) ** 2) * z0 + 2.0 * (1.0 - t) * t * zp + (t**2) * zt

    cx = origins[:, 0:1] + cos_az * horiz_r
    cy = origins[:, 1:2] + sin_az * horiz_r
    cz = np.maximum(z_curve, 0.0)

    # Width envelope along blade: widens slightly in mid-blade then tapers to tip
    w_env = np.sin(t * math.pi * 0.85) * (1.0 - tip_width_ratio) + tip_width_ratio * (1.0 - 0.6 * t)
    w_env[:, 0] = 0.45
    half_w = 0.5 * base_widths[:, None] * w_env

    side_x = -sin_az
    side_y = cos_az
    cup_dz = half_w * float(cup)

    # Left and right rails along each blade: (B, S+1, 2, 3)
    left = np.stack([cx + side_x * half_w, cy + side_y * half_w, cz + cup_dz], axis=-1)
    right = np.stack([cx - side_x * half_w, cy - side_y * half_w, cz + cup_dz], axis=-1)
    verts = np.stack([left, right], axis=2).reshape(-1, 3).astype(np.float32)

    # Spherized outward normals
    nrm = normalize_vec(verts.astype(np.float64) - center[None, :])
    nrm[:, 2] = np.maximum(nrm[:, 2], 0.15)
    nrm = normalize_vec(nrm).astype(np.float32)

    v_per_blade = 2 * (s_Count + 1)
    cols = np.repeat(colors_per_blade.astype(np.float32), v_per_blade, axis=0)
    # Brighten blade tips slightly
    ring_t = np.repeat(np.linspace(0.92, 1.06, s_Count + 1, dtype=np.float32), 2)
    shade_t = np.tile(ring_t, b)[:, None]
    cols[:, :3] = np.clip(cols[:, :3] * shade_t, 0.0, 1.0)

    z_max = max(float(np.max(verts[:, 2])), 1.0)
    wind = np.clip(verts[:, 2:3] / z_max, 0.0, 1.0).astype(np.float32)
    phases = np.repeat(rng.random((b, 1), dtype=np.float32), v_per_blade, axis=0)
    uv = np.concatenate([wind, phases], axis=1)

    # Triangles per blade segment: 2 vertices per step -> quad [2*k, 2*k+1, 2*k+3, 2*k+2]
    k_idx = np.arange(s_Count, dtype=np.uint32)
    i0 = 2 * k_idx
    i1 = 2 * k_idx + 1
    i2 = 2 * (k_idx + 1)
    i3 = 2 * (k_idx + 1) + 1
    blade_tris = np.concatenate(
        [np.stack([i0, i1, i3], axis=1), np.stack([i0, i3, i2], axis=1)],
        axis=0,
    )  # (2*S, 3)
    offsets = (np.arange(b, dtype=np.uint32) * v_per_blade)[:, None, None]
    tri = (blade_tris[None, :, :] + offsets).reshape(-1, 3)
    return RawGeo(pos=verts, nrm=nrm, col=cols, uv=uv, tri=tri)


def _rosette_blades_geo(
    origins: np.ndarray,
    azimuths: np.ndarray,
    reaches: np.ndarray,
    peak_z: np.ndarray,
    tip_z: np.ndarray,
    base_widths: np.ndarray,
    stalk_shares: np.ndarray,
    tip_returns: np.ndarray,
    cups: np.ndarray,
    rolls: np.ndarray,
    wavinesses: np.ndarray,
    rib_widths: np.ndarray,
    tip_width_ratio: float,
    segs: int,
    colors: np.ndarray,
    rib_colors: np.ndarray,
    phases: np.ndarray,
    center: np.ndarray,
) -> RawGeo:
    """Rosette-only leaf strip with a centre rib and two side rails (#1238).

    Each longitudinal step is two quads (four triangles: left-centre and
    centre-right), so one blade is ``4 * segs`` triangles. The path rises from its
    basal origin along the petiole (``stalk_shares``), arches out by ``reaches`` and
    may return inward at the tip (``tip_returns``: the closed cabbage heart). The
    cross-section carries a continuous signed ``cup`` and ``roll`` along the blade and
    edge waviness from ``wavinesses``; normals come from the actual strip geometry.
    Vertex colours tint the centre rail toward the rib colour while staying in the
    palette's linear range. ``phases`` is one wind phase per blade, carried on every
    vertex of that blade."""
    b = len(origins)
    if b == 0:
        return empty_geo()
    n_steps = max(int(segs), 2)
    s = np.linspace(0.0, 1.0, n_steps + 1, dtype=np.float64)[None, :]  # (1, S+1)
    cos_az = np.cos(azimuths)[:, None]
    sin_az = np.sin(azimuths)[:, None]

    # Petiole first, then the blade: radial progress stays near the base while the
    # stalk share runs, then sweeps to the reach and returns inward by tip_returns.
    stalk = np.clip(stalk_shares[:, None], 0.0, 0.55)
    u = np.clip((s - stalk) / np.maximum(1.0 - stalk, 1e-4), 0.0, 1.0)
    pre = np.where(stalk > 1e-4, np.clip(s / np.maximum(stalk, 1e-4), 0.0, 1.0), 0.0)
    radial_prog = 0.22 * pre + 0.78 * (u ** 0.92)
    return_gate = np.clip((s - 0.45) / 0.55, 0.0, 1.0) ** 2
    radial_prog = radial_prog * (
        1.0 - np.clip(tip_returns[:, None], 0.0, 0.95) * return_gate
    )
    radial = reaches[:, None] * radial_prog
    px = origins[:, 0:1] + cos_az * radial
    py = origins[:, 1:2] + sin_az * radial
    z0 = origins[:, 2:3]
    zp = peak_z[:, None]
    zt = tip_z[:, None]
    pz = np.maximum((1.0 - s) ** 2 * z0 + 2.0 * (1.0 - s) * s * zp + (s ** 2) * zt, 0.0)
    spine = np.stack([px, py, pz], axis=-1)  # (B, S+1, 3)

    tangent = np.gradient(spine, axis=1)
    t_len = np.linalg.norm(tangent, axis=-1, keepdims=True)
    fallback = np.stack(
        [cos_az * np.ones_like(s), sin_az * np.ones_like(s), np.zeros_like(s * cos_az)],
        axis=-1,
    )
    tangent = np.where(t_len > 1e-9, tangent / np.maximum(t_len, 1e-9), fallback)
    side0 = np.stack(
        [
            -sin_az * np.ones_like(s),
            cos_az * np.ones_like(s),
            np.zeros_like(s * cos_az),
        ],
        axis=-1,
    )
    side = side0 - tangent * (side0 * tangent).sum(axis=-1, keepdims=True)
    s_len = np.linalg.norm(side, axis=-1, keepdims=True)
    side = np.where(s_len > 1e-9, side / np.maximum(s_len, 1e-9), side0)
    up = normalize_vec(np.cross(tangent, side))

    # Signed roll twists the cross-section continuously from root to tip.
    roll_angle = rolls[:, None] * (0.20 + 0.80 * s)
    ca = np.cos(roll_angle)[..., None]
    sa = np.sin(roll_angle)[..., None]
    side_r = side * ca + up * sa
    up_r = -side * sa + up * ca

    # Width envelope: narrow petiole, then a broad rounded blade. The rise is a
    # half-cosine to the widest shoulder at u = 0.5 and the fall rounds off to
    # ``tip_width_ratio`` of full width at u = 1, so the tip is a rounded leaf edge
    # rather than a spike; ``blade_env`` still localises the margin waves away from
    # the petiole and tip.
    u_clip = np.clip(u, 0.0, 1.0)
    blade_env = np.sin(u_clip * math.pi) ** 0.78
    stalk_ratio = np.clip(0.12 * rib_widths, 0.06, 0.30)[:, None]
    tip_ratio = float(np.clip(tip_width_ratio, 0.05, 0.95))
    rise = 0.5 - 0.5 * np.cos(math.pi * np.clip(u_clip * 2.0, 0.0, 1.0))
    fall = 0.5 + 0.5 * np.cos(math.pi * np.clip((u_clip - 0.5) * 2.0, 0.0, 1.0))
    blade_curve = np.where(
        u_clip <= 0.5,
        rise ** 0.74,
        tip_ratio + (1.0 - tip_ratio) * fall ** 0.85,
    )
    width_factor = stalk_ratio + (1.0 - stalk_ratio) * blade_curve
    wave = wavinesses[:, None]
    phase = phases[:, None]
    width_factor = width_factor * (
        1.0 + 0.30 * wave * np.sin(2.0 * math.pi * 2.0 * s + phase) * blade_env
    )
    half_w = 0.5 * base_widths[:, None] * width_factor

    # Signed cup (edges above or below the centre rib) plus curled margin wave.
    cup_s = cups[:, None] * (0.72 + 0.28 * np.cos(math.pi * s))
    edge_curl = (
        wave
        * half_w
        * (
            0.50 * np.sin(2.0 * math.pi * 2.4 * s + phase)
            + 0.22 * np.sin(2.0 * math.pi * 5.1 * s + 2.0 * phase)
        )
        * blade_env
    )
    edge_lift = cup_s * half_w + edge_curl
    rib_raise = 0.025 * rib_widths[:, None] * base_widths[:, None] * blade_env

    left = spine + side_r * half_w[..., None] + up_r * edge_lift[..., None]
    mid = spine + up_r * rib_raise[..., None]
    right = spine - side_r * half_w[..., None] + up_r * edge_lift[..., None]
    # Round every tip organically: the two outer corner rails pull back along the
    # blade tangent while the centre rib keeps its reach (#1238).
    tip_pull = 0.35 * half_w[:, -1, None] * tangent[:, -1, :]
    left[:, -1, :] -= tip_pull
    right[:, -1, :] -= tip_pull
    rails = np.stack([left, mid, right], axis=2)  # (B, S+1, 3, 3)
    verts = rails.reshape(-1, 3).astype(np.float32)

    # Triangle winding: left half then right half of each longitudinal step.
    k = np.arange(n_steps, dtype=np.uint32)
    l0, c0, r0 = 3 * k, 3 * k + 1, 3 * k + 2
    l1, c1, r1 = 3 * (k + 1), 3 * (k + 1) + 1, 3 * (k + 1) + 2
    local_tris = np.concatenate(
        [
            np.stack([l0, c0, c1], axis=1),
            np.stack([l0, c1, l1], axis=1),
            np.stack([c0, r0, r1], axis=1),
            np.stack([c0, r1, c1], axis=1),
        ],
        axis=0,
    ).astype(np.uint32)  # (4*S, 3)
    v_per_blade = 3 * (n_steps + 1)
    offsets = (np.arange(b, dtype=np.uint32) * v_per_blade)[:, None, None]
    tri = (local_tris[None, :, :] + offsets).reshape(-1, 3)

    # Colours: leaf rails, rib-tinted centre rail, shaded along the blade.
    shade = np.linspace(0.90, 1.06, n_steps + 1, dtype=np.float64)[None, :, None]
    cols = np.empty((b, n_steps + 1, 3, 4), dtype=np.float32)
    leaf_rgb = np.clip(
        colors[:, None, None, :3].astype(np.float64) * shade[..., None], 0.0, 1.0
    )
    rib_rgb = np.clip(
        rib_colors[:, None, None, :3].astype(np.float64) * shade[..., None], 0.0, 1.0
    )
    cols[:, :, 0, :3] = leaf_rgb[:, :, 0]
    cols[:, :, 1, :3] = rib_rgb[:, :, 0]
    cols[:, :, 2, :3] = leaf_rgb[:, :, 0]
    cols[..., 3] = 1.0
    col = cols.reshape(-1, 4).astype(np.float32)

    # Local geometric normals (area-weighted face normals), bent slightly upward.
    v64 = verts.astype(np.float64)
    p0 = v64[tri[:, 0]]
    p1 = v64[tri[:, 1]]
    p2 = v64[tri[:, 2]]
    cross = np.cross(p1 - p0, p2 - p0)
    nrm_acc = np.zeros_like(v64)
    for corner in range(3):
        np.add.at(nrm_acc, tri[:, corner], cross)
    n_len = np.linalg.norm(nrm_acc, axis=-1, keepdims=True)
    sphere = normalize_vec(v64 - center[None, :])
    nrm = np.where(n_len > 1e-12, nrm_acc / np.maximum(n_len, 1e-12), sphere)
    # Orient each blade consistently away from the plant centre.
    blade_dot = np.einsum(
        "bik,bk->b", nrm.reshape(b, v_per_blade, 3), normalize_vec(spine.mean(axis=1) - center[None, :])
    )
    nrm = nrm.reshape(b, v_per_blade, 3) * np.where(blade_dot < 0.0, -1.0, 1.0)[:, None, None]
    nrm = normalize_vec(nrm.reshape(-1, 3) + 0.12 * np.array([0.0, 0.0, 1.0]))

    z_max = max(float(verts[:, 2].max()), 1.0)
    wind = np.clip(verts[:, 2:3] / z_max, 0.0, 1.0)
    phase_uv = np.repeat(phases.astype(np.float32), v_per_blade)
    uv = np.concatenate([wind, phase_uv[:, None]], axis=1).astype(np.float32)
    return RawGeo(pos=verts, nrm=nrm.astype(np.float32), col=col, uv=uv, tri=tri)


def _rosette_rib_colors(
    traits: Traits3D,
    rosette: RosetteTraits,
    leaf_cols: np.ndarray,
) -> np.ndarray:
    """Per-blade rib colours: explicit recipe ``rib_color`` or a palette light tint.

    The tint stays within the recipe palette's anchors (``t1``) so the foliage hue and
    albedo gates hold for every rosette."""
    rib_cols = leaf_cols.copy()
    palette = PALETTES.get(traits.palette, {})
    light_hex = palette.get("t1")
    if rosette.rib_color is not None:
        rib_lin = srgb_to_linear(rosette.rib_color).astype(np.float64)
        # The rib is one vertex in three of the foliage buffer, so its colour is
        # interpolated across a soft central band; a 24% blend keeps that band
        # readable while the mean foliage hue still stays inside the recipe
        # palette's anchor band (the #1238 hue gate).
        blended = 0.24 * rib_lin[None, :] + 0.76 * leaf_cols[:, :3]
    elif isinstance(light_hex, str) and len(light_hex) == 7 and light_hex.startswith("#"):
        light_lin = srgb_to_linear(light_hex).astype(np.float64)
        blended = 0.45 * light_lin[None, :] + 0.55 * leaf_cols[:, :3]
    else:
        blended = np.clip(leaf_cols[:, :3] * 1.08, 0.0, 1.0)
    rib_cols[:, :3] = np.clip(blended, 0.0, 1.0).astype(np.float32)
    rib_cols[:, 3] = 1.0
    return rib_cols


def _build_floating_lily(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int,
) -> tuple[MeshPart, ...]:
    """A floating water-lily form (#947): flat notched pads on the water plus upright blooms.

    The lily pads are horizontal disc fans (top and bottom faces) at a low height; white
    petal fans and a yellow centre sit on thin stalks up to the plant height. The recipe
    keeps ``a="rosette"`` for the 2D sprite's palette but its ``floating`` mark selects
    this form, so it no longer shares the upright rosette's geometry.
    """
    rng = _seed_rng(seed, 0x17A2F10A)
    if lod == LOD0:
        n_pads, ring_n, n_blooms = 9, 12, 3
        outer_angles = [k * (math.pi / 4.0) for k in range(8)]
    elif lod == LOD1:
        n_pads, ring_n, n_blooms = 6, 9, 2
        outer_angles = [0.0, math.pi / 4.0, math.pi / 2.0, math.pi, 3.0 * math.pi / 2.0]
    else:
        n_pads, ring_n, n_blooms = 5, 7, 2
        outer_angles = [0.0, math.pi / 2.0, math.pi, 3.0 * math.pi / 2.0]

    # Flush with the water surface (the base sits on the pond surface). Keep every
    # pad centre + radius inside the canopy so fit_forged_parts's radial clamp cannot
    # fold an outer pad across its own centre (the review round-3 seed sweep found
    # inverted outer pads at LOD1/LOD2 when the sparse cluster was scaled up to 2R).
    pad_z = 0.14
    centers: list[tuple[float, float]] = [(0.0, 0.0)]
    radii: list[float] = [radius_cm * 0.34 * rng.uniform(0.95, 1.05)]
    outer_dist = radius_cm * 0.78
    for angle in outer_angles:
        theta = angle + rng.uniform(-0.12, 0.12)
        pad_r = radius_cm * 0.20 * rng.uniform(0.86, 1.08)
        centers.append((math.cos(theta) * outer_dist, math.sin(theta) * outer_dist))
        radii.append(pad_r)
    if len(centers) != n_pads:
        raise AssertionError(f"floating lily layout {len(centers)} != {n_pads}")

    pos_parts: list[np.ndarray] = []
    nrm_parts: list[np.ndarray] = []
    col_parts: list[np.ndarray] = []
    uv_parts: list[np.ndarray] = []
    tri_parts: list[np.ndarray] = []
    offset = 0

    def add(positions: np.ndarray, normals: np.ndarray, colors: np.ndarray,
            uvs: np.ndarray, triangles: np.ndarray) -> None:
        nonlocal offset
        pos_parts.append(positions.astype(np.float32))
        nrm_parts.append(normals.astype(np.float32))
        col_parts.append(colors.astype(np.float32))
        uv_parts.append(uvs.astype(np.float32))
        tri_parts.append((triangles + offset).astype(np.uint32))
        offset += len(positions)

    # Flat notched pad fans, one top and one bottom face each.
    for (cx, cy), pad_r in zip(centers, radii, strict=True):
        pad_rx = pad_r
        pad_ry = pad_r * rng.uniform(0.82, 0.92)
        notch = rng.uniform(0.26, 0.42)
        theta0 = rng.uniform(0.0, 2.0 * math.pi)
        ring = np.array([
            [cx + pad_rx * math.cos(theta0 + notch + (2.0 * math.pi - 2.0 * notch) * k / (ring_n - 1)),
             cy + pad_ry * math.sin(theta0 + notch + (2.0 * math.pi - 2.0 * notch) * k / (ring_n - 1))]
            for k in range(ring_n)
        ], dtype=np.float64)
        pad_color = palette_leaf_colors(
            traits.palette, traits.sprite, np.full(1, 0.22),
            np.array([min(1.0, math.hypot(cx, cy) / max(radius_cm, 1e-6))]), rng,
        )[0]
        # One phase for the whole pad (top and bottom faces): foliage.vert collapses
        # a leaf whose UV.y is past uLeafDensity, so every vertex of one pad must
        # share it (UV_CONTRACT, core.scene3d.mesh).
        pad_phase = float(rng.random()) * 0.999
        for face in (1, -1):
            top = face == 1
            z_ring = pad_z + (0.04 if top else -0.05)
            z_center = pad_z + (0.09 if top else -0.03)
            ring3 = np.column_stack([ring, np.full(len(ring), z_ring)])
            centre = np.array([[cx, cy, z_center]])
            verts = np.vstack([ring3, centre])
            nrm = np.tile(np.array([[0.0, 0.0, 1.0 if top else -1.0]]), (len(verts), 1))
            colour = np.tile(pad_color, (len(verts), 1))
            if not top:
                colour[:, :3] *= 0.78
            uv = np.tile(np.array([[0.0, pad_phase]], dtype=np.float32), (len(verts), 1))
            tris = np.array([[k, k + 1, ring_n] for k in range(ring_n - 1)], dtype=np.uint32)
            if not top:
                # The ring runs CCW, so the base fan faces +Z; only the underside
                # reverses it to face its -Z normal.
                tris = tris[:, [0, 2, 1]]
            add(verts, nrm, colour, uv, tris)

    pads_geo = RawGeo(
        pos=np.concatenate(pos_parts), nrm=np.concatenate(nrm_parts),
        col=np.concatenate(col_parts), uv=np.concatenate(uv_parts),
        tri=np.concatenate(tri_parts),
    )

    # White double blooms spread around the cluster on nearly vertical stalks: the
    # shared flower builder gives the double-sided, upward-facing petals and one
    # bloom-phase UV per flower (UV_CONTRACT); the stalk belongs to the flower's phase
    # so it goes out of bloom with its bloom instead of leaving a bare stick.
    flower = traits.flower
    bloom_count = min(n_blooms, len(centers))
    if flower is not None and bloom_count > 0:
        bloom_offsets = {
            1: (22.5,),
            2: (22.5, 202.5),
            3: (22.5, 157.5, 292.5),
        }[bloom_count]
        bloom_heights = (0.90, 0.64, 0.44)
        bloom_centers = np.array([
            [
                math.cos(math.radians(angle)) * radius_cm * 0.48,
                math.sin(math.radians(angle)) * radius_cm * 0.48,
                height_cm * bloom_heights[index],
            ]
            for index, angle in enumerate(bloom_offsets)
        ], dtype=np.float64)
        facing = normalize_vec(
            np.tile(np.array([0.0, 0.0, 1.0]), (bloom_count, 1))
            + rng.normal(0.0, 0.08, size=(bloom_count, 3))
        )
        phase = rng.random(bloom_count) * FLOWER_PHASE_MAX
        flower_radius = min(float(flower.radius_cm), radius_cm * 0.22)
        bloom_radii = np.full(bloom_count, flower_radius, dtype=np.float64)
        blooms_geo = flowers_geo(
            flower, str(traits.blossom_spec or "white"), bloom_centers, facing,
            bloom_radii, rng, lod=lod, phase=phase,
        )
        stalk_geos: list[RawGeo] = []
        stalk_sides = 4 if lod == LOD0 else 3
        stalk_r = max(0.14, radius_cm * 0.005)
        stalk_color = bark_linear_rgba(traits.branching)
        for index in range(bloom_count):
            bx, by, bz = bloom_centers[index]
            start = np.array([bx * 0.92, by * 0.92, 0.0], dtype=np.float64)
            end = np.array([bx, by, bz], dtype=np.float64)
            stalk = frustum_tubes(
                start[None, :], end[None, :], np.array([stalk_r]),
                np.array([stalk_r * 0.65]), sides=stalk_sides,
                color_rgba=stalk_color,
            )
            if stalk.vertex_count:
                stalk = with_phase(stalk, np.array([phase[index]]))
                stalk.uv = stalk.uv.copy()
                stalk.uv[:, 0] = 0.0
                stalk_geos.append(stalk)
        flowers = concat_geo([blooms_geo, *stalk_geos])
    else:
        flowers = empty_geo()

    # One short vertical crown stub hidden underneath the centre pad: it keeps a
    # PART_WOOD piece without horizontal petioles crossing open water or poking
    # through the pad faces.
    stub_r = min(0.6, radius_cm * 0.015)
    wood = frustum_tubes(
        np.array([[0.0, 0.0, 0.0]], dtype=np.float64),
        np.array([[0.0, 0.0, 0.06]], dtype=np.float64),
        np.array([stub_r], dtype=np.float64),
        np.array([stub_r * 0.7], dtype=np.float64),
        sides=4 if lod == LOD0 else 3,
        color_rgba=bark_linear_rgba(traits.branching),
    )
    return fit_forged_parts(wood, pads_geo, flowers, height_cm, radius_cm,
                            preserve_horizontal_frame=True,
                            accents_name=FLOWER_PART)


def build_forged_rosette(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
) -> tuple[MeshPart, ...]:
    """Forge a phyllotaxis rosette (`"rosette"` archetype) from real leaf whorls (#1238).

    The resolved :class:`RosetteTraits` picks one habit: a closed cabbage heart whose
    inner broad blades return inward over the core, an open lettuce whorl of soft
    overlapping fans, upright chard with a prominent rib widening to the stalk, or
    ruffled kale with longer lower stalks and curled margins; every other rosette uses
    the neutral profile with its recipe cues (``heart``, ``leaf_scale``, ``rib_color``,
    ``rib_width``, ``n_out``). Each blade is a three-rail strip (centre rib and two
    side rails, four triangles per longitudinal step) with a single wind phase.
    Every rosette is built only from these connected leaf strips at every LOD: no
    scattered diamond filler remains anywhere."""
    validate_lod(lod)
    if recipe_for(traits.sprite).get("floating"):
        return _build_floating_lily(traits, height_cm, radius_cm, seed, lod=lod)
    rng = _seed_rng(seed, 0x1205E77E)
    rosette = traits.rosette if traits.rosette is not None else RosetteTraits()
    is_pilot = rosette.profile in ("closed_heart", "open_whorl", "upright_ribbed", "ruffled")
    outer_cue = rosette.outer_count if rosette.outer_count is not None else 12
    count_scale = min(max(outer_cue / 12.0, 0.75), 1.35)

    if lod == LOD0:
        base_blades = 46 if is_pilot else 42
        segs = 7 if is_pilot else 5
        sides = 5
    elif lod == LOD1:
        base_blades = 26 if is_pilot else 24
        segs = 5 if is_pilot else 4
        sides = 4
    else:
        base_blades = 12
        segs = 3
        sides = 4
    n_blades = max(8, int(round(base_blades * rosette.blade_density * count_scale)))

    # Short centred basal crown stem (`PART_WOOD`): low and nearly upright so it stays
    # buried in the leaf bases instead of poking out beneath kale or chard (#1238).
    lean_az = float(rng.uniform(0.0, 2.0 * math.pi))
    lean_xy = radius_cm * float(rng.uniform(0.01, 0.04))
    crown_top = np.array(
        [math.cos(lean_az) * lean_xy, math.sin(lean_az) * lean_xy, height_cm * 0.10],
        dtype=np.float64,
    )
    stem_r = max(radius_cm * 0.08, 0.6)
    wood = frustum_tubes(
        np.array([[0.0, 0.0, 0.0]], dtype=np.float64),
        crown_top[None, :],
        np.array([stem_r]),
        np.array([stem_r * 0.65]),
        sides=sides,
        color_rgba=bark_linear_rgba(traits.branching),
    )

    # Golden-angle phyllotaxis spiral from the inner heart to spreading outer leaves.
    idx = np.arange(n_blades, dtype=np.float64)
    frac = idx / max(n_blades - 1, 1)
    az0 = float(rng.uniform(0.0, 2.0 * math.pi))
    dom_az = float(rng.uniform(0.0, 2.0 * math.pi))
    phases = rng.random(n_blades)
    whorl = (idx // 5).astype(np.int64)
    whorl_shift = np.where(whorl % 2 == 0, 0.0, rosette.stagger * 0.55)
    az = (
        az0
        + idx * GOLDEN_ANGLE
        + whorl_shift
        + rng.uniform(-0.12, 0.12, size=n_blades)
    )

    asym = 1.0 + rosette.asymmetry * np.cos(az - dom_az)
    reaches = (
        radius_cm
        * (0.36 + 0.64 * (frac ** 0.82))
        * asym
        * rng.uniform(0.86, 1.08, size=n_blades)
    )
    whorl_z = ((whorl % 2) * 2 - 1) * height_cm * 0.010
    origins = np.column_stack(
        [
            np.cos(az) * radius_cm * 0.05 * np.sqrt(frac),
            np.sin(az) * radius_cm * 0.05 * np.sqrt(frac),
            np.maximum(
                height_cm * (0.022 + 0.020 * (1.0 - frac)) + whorl_z,
                height_cm * 0.005,
            ),
        ]
    )
    peak_z = origins[:, 2] + (
        height_cm
        * (0.93 - rosette.arch_drop * (frac ** 0.88))
        * (1.0 + 0.10 * np.sin(az - dom_az) + rng.uniform(-0.04, 0.04, size=n_blades))
    )
    tip_drop = (
        height_cm
        * (0.04 + 0.58 * rosette.arch_drop * (frac ** 1.15))
        * rng.uniform(0.86, 1.12, size=n_blades)
    )
    tip_z = np.maximum(peak_z - tip_drop, origins[:, 2] + height_cm * 0.035)
    base_widths = (
        radius_cm
        * (0.38 + 0.12 * (1.0 - frac))
        * rosette.leaf_width
        * traits.leaf.leaf_scale
        * (traits.leaf.width_ratio / 0.74)
    )
    stalk_shares = np.clip(
        rosette.stalk_share
        * (0.72 + 0.42 * frac)
        * (0.90 + 0.20 * rng.random(n_blades)),
        0.0,
        0.55,
    )
    tip_returns = np.clip(
        rosette.inner_wrap
        * ((1.0 - frac) ** 1.6)
        * (0.90 + 0.15 * rng.random(n_blades)),
        0.0,
        0.92,
    )
    cups = (
        rosette.cup
        * (0.55 + 0.65 * np.cos(1.7 * idx + 0.4))
        * (0.85 + 0.25 * rng.random(n_blades))
    )
    rolls = (
        rosette.roll
        * (0.45 + 0.65 * frac)
        * (0.65 + 0.45 * np.sin(1.3 * idx + 0.8))
        * np.where(idx % 2 == 0, 1.0, -0.75)
    )
    wavinesses = (
        rosette.waviness
        * (0.75 + 0.45 * frac)
        * (0.90 + 0.20 * rng.random(n_blades))
    )
    rib_widths = rosette.rib_width * (0.92 + 0.08 * frac)

    blade_cols = palette_leaf_colors(
        traits.palette, traits.sprite, 1.0 - 0.55 * frac, frac, rng
    )
    rib_cols = _rosette_rib_colors(traits, rosette, blade_cols)
    center = np.array([0.0, 0.0, height_cm * 0.35], dtype=np.float64)
    blades_geo = _rosette_blades_geo(
        origins,
        az,
        reaches,
        peak_z,
        tip_z,
        base_widths,
        stalk_shares,
        tip_returns,
        cups,
        rolls,
        wavinesses,
        rib_widths,
        rosette.tip_width if is_pilot else (0.38 if traits.leaf.narrow else 0.62),
        segs,
        blade_cols,
        rib_cols,
        phases,
        center,
    )

    foliage = blades_geo
    accent_geo = accents if accents is not None else empty_geo()
    # The short basal stem translates rigidly with the centred foliage whorl
    # (`collar_share=0.0` disables the ground-anchored ramp): an asymmetric fan
    # (lettuce, kale) then keeps the stem directly under the leaf bases instead of
    # leaving it off-centre or tilting it into a diagonal kickstand (#1238 review P1).
    return fit_forged_parts(
        wood, foliage, accent_geo, height_cm, radius_cm, collar_share=0.0
    )


def build_forged_grass(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
) -> tuple[MeshPart, ...]:
    """Forge an arching fountain grass / cereal clump (`"grass"` archetype).

    A grass whose crown is a ``vase`` is a clump of woody culms (bamboo, #940):
    ``_forged_culm_clump`` builds it instead of basal blades.
    """
    validate_lod(lod)
    if traits.crown.shape == "vase":
        return _forged_culm_clump(traits, height_cm, radius_cm, seed, lod=lod, accents=accents)
    if traits.flower is not None and traits.flower.habit == "scape":
        return _forged_flowering_bulb(traits, height_cm, radius_cm, seed, lod=lod)
    rng = _seed_rng(seed, 0x612A5501)

    if lod == LOD0:
        n_culms = 6
        n_blades = 56
        segs = 6
        n_plumes = 120
        sides = 5
    elif lod == LOD1:
        n_culms = 4
        n_blades = 28
        segs = 4
        n_plumes = 50
        sides = 4
    else:
        n_culms = 3
        n_blades = 14
        segs = 3
        n_plumes = 16
        sides = 4

    dom_az = float(rng.uniform(0.0, 2.0 * math.pi))
    culm_az = np.linspace(0.0, 2.0 * math.pi, n_culms, endpoint=False) + float(
        rng.uniform(0.0, 2.0 * math.pi)
    ) + rng.uniform(-0.35, 0.35, size=n_culms)
    culm_r = radius_cm * rng.uniform(0.18, 0.52, size=n_culms) * (1.0 + 0.30 * np.cos(culm_az - dom_az))
    culm_z = height_cm * rng.uniform(0.62, 0.96, size=n_culms)
    culm_z[int(rng.integers(0, n_culms))] = height_cm * 0.98

    p0 = np.column_stack([np.cos(culm_az) * radius_cm * 0.08, np.sin(culm_az) * radius_cm * 0.08, np.zeros(n_culms)])
    p1 = np.column_stack([np.cos(culm_az) * culm_r, np.sin(culm_az) * culm_r, culm_z])
    c_rad = max(min(height_cm, radius_cm) * 0.025, 0.35)
    wood = frustum_tubes(
        p0,
        p1,
        np.full(n_culms, c_rad),
        np.full(n_culms, c_rad * 0.4),
        sides=sides,
        color_rgba=bark_linear_rgba(traits.branching),
    )

    idx = np.arange(n_blades, dtype=np.float64)
    frac = idx / max(n_blades - 1, 1)
    az = float(rng.uniform(0.0, 2.0 * math.pi)) + idx * GOLDEN_ANGLE + rng.uniform(-0.22, 0.22, size=n_blades)
    asym = 1.0 + 0.34 * np.cos(az - dom_az)
    reaches = radius_cm * (0.28 + 0.72 * (frac**0.7)) * asym * rng.uniform(0.80, 1.15, size=n_blades)
    peak_z = height_cm * (0.98 - 0.28 * frac) * rng.uniform(0.78, 1.05, size=n_blades)
    tip_z = height_cm * (0.85 - 0.58 * frac) * rng.uniform(0.65, 1.05, size=n_blades)
    widths = max(radius_cm * 0.075, 0.8) * rng.uniform(0.75, 1.25, size=n_blades)

    origins = np.column_stack(
        [
            np.cos(az) * radius_cm * 0.12 * frac,
            np.sin(az) * radius_cm * 0.12 * frac,
            np.zeros(n_blades),
        ]
    )
    blade_cols = palette_leaf_colors(traits.palette, traits.sprite, peak_z / max(height_cm, 1.0), frac, rng)
    center = np.array([0.0, 0.0, height_cm * 0.45], dtype=np.float64)
    blades = _curved_blades_geo(
        origins,
        az,
        reaches,
        peak_z,
        tip_z,
        widths,
        0.14,
        segs,
        blade_cols,
        rng,
        center=center,
        cup=0.04,
    )

    # Upper leaf/plume sprays around the culm tips
    chosen = rng.integers(0, n_culms, size=n_plumes)
    plume_pts = p1[chosen] + rng.normal(0.0, radius_cm * 0.14, size=(n_plumes, 3))
    plume_pts[:, 2] = np.clip(plume_pts[:, 2], height_cm * 0.25, height_cm)
    plume_out = normalize_vec(plume_pts - center[None, :])
    plume_cols = palette_leaf_colors(
        traits.palette,
        traits.sprite,
        plume_pts[:, 2] / max(height_cm, 1.0),
        np.ones(n_plumes) * 0.85,
        rng,
    )
    p_len = max(min(height_cm, radius_cm) * 0.16, 2.0) * rng.uniform(0.8, 1.25, size=n_plumes)
    plumes = micro_leaves(plume_pts, plume_out, p_len, p_len * 0.22, plume_cols, rng, center=center, spherize=0.65, droop=0.25)

    foliage = concat_geo([blades, plumes])
    accent_geo = accents if accents is not None else empty_geo()
    return fit_forged_parts(wood, foliage, accent_geo, height_cm, radius_cm)


#: A flowering bulb's leaves stop at this share of its height; leafless scapes carry
#: its flowers above them to the plant's full height (#940). Before, the blades and
#: the leaf sprays at the culm tips reached the top, and the flowers sat among them.
BULB_LEAF_TOP: float = 0.6
#: A bulb's neck - its wood all year, the scapes going with its flowers - as a share of
#: its height.
BULB_NECK: float = 0.05
#: The most flowers one bulb clump shows (a big drift of one item stays affordable).
BULB_FLOWERS_MAX: int = 24
#: Per LOD: strap leaves, segments per leaf, scape sides.
_BULB_LODS: dict[int, tuple[int, int, int]] = {LOD0: (22, 5, 5), LOD1: (14, 4, 4)}
_BULB_LOD2: tuple[int, int, int] = (8, 3, 4)


def bulb_flower_count(radius_cm: float, flower_radius_cm: float, cover: float) -> int:
    """How many flowers a bulb clump of ``radius_cm`` shows: they cover ``cover`` of its
    ground seen from above (``FlowerTraits.cover``), at least one (#940)."""
    share = cover * (radius_cm / max(flower_radius_cm, 1e-3)) ** 2
    return int(min(max(round(share), 1), BULB_FLOWERS_MAX))


def _forged_flowering_bulb(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int,
) -> tuple[MeshPart, ...]:
    """A flowering bulb (tulip, daffodil, crocus, iris, lily; #940): a tuft of strap
    leaves up to ``BULB_LEAF_TOP`` of its height and one leafless scape per flower, the
    flower on its tip at the top. Scapes and flowers are one ``flowers`` part inside the
    fit, so the plant's top is a flower's and out of bloom the bulb is its leaves on its
    neck (its wood) - at LOD2 too, where each scape carries a far patch of its petal
    colour (#948, #971)."""
    flower = traits.flower
    assert flower is not None
    rng = _seed_rng(seed, 0xB01B5CA9)
    n_blades, segs, sides = _BULB_LODS.get(lod, _BULB_LOD2)
    n_flowers = bulb_flower_count(radius_cm, flower.radius_cm, flower.cover)
    r_f = flower.radius_cm * rng.uniform(0.9, 1.1, size=n_flowers)

    # The scapes: a sunflower-seed spiral inside the clump, each flower its own height
    k = np.arange(n_flowers, dtype=np.float64)
    az = float(rng.uniform(0.0, 2.0 * math.pi)) + k * GOLDEN_ANGLE
    reach = radius_cm * np.minimum(0.15 + 0.5 * np.sqrt((k + 0.5) / n_flowers), 0.75)
    reach = np.maximum(reach - 0.4 * r_f, 0.0) if n_flowers > 1 else reach * 0.0
    # how far a flower stands above its scape's tip (the fit takes the rest)
    rise = r_f * np.maximum(PETAL_RISE_PER_CUP * flower.cup * flower.face_up, 1.0 - flower.face_up)
    height_draws = rng.uniform(0.86, 1.0, size=n_flowers)
    tallest = int(rng.integers(0, n_flowers))
    kind = sculpted_bulb_kind(traits.sprite.name, flower)
    scape_r = max(min(height_cm, radius_cm) * 0.02, 0.22)
    stem_rgba = bark_linear_rgba(traits.branching)

    # the bulb's neck, where its leaves and scapes leave the ground: its wood all year
    neck = frustum_tubes(np.zeros((1, 3)), np.array([[0.0, 0.0, max(height_cm * BULB_NECK, 0.5)]]),
                         np.array([scape_r * 2.4]), np.array([scape_r * 1.6]),
                         sides=sides, color_rgba=stem_rgba)

    # The leaves: broad straps arching from the base, below the flowers
    idx = np.arange(n_blades, dtype=np.float64)
    frac = idx / max(n_blades - 1, 1)
    b_az = float(rng.uniform(0.0, 2.0 * math.pi)) + idx * GOLDEN_ANGLE + rng.uniform(-0.22, 0.22, size=n_blades)
    reaches = radius_cm * (0.35 + 0.65 * (frac ** 0.7)) * rng.uniform(0.80, 1.10, size=n_blades)
    _pin_spread_to_axes(b_az, reaches, rng)
    leaf_top = BULB_LEAF_TOP * height_cm
    peak_z = leaf_top * (1.0 - 0.35 * frac) * rng.uniform(0.80, 1.0, size=n_blades)
    blade_tip_z = leaf_top * (0.75 - 0.55 * frac) * rng.uniform(0.70, 1.0, size=n_blades)
    strap = traits.leaf.length_cm * traits.leaf.width_ratio
    widths = min(strap, radius_cm * 0.35) * rng.uniform(0.80, 1.15, size=n_blades)
    origins = np.column_stack([np.cos(b_az) * radius_cm * 0.1 * frac,
                               np.sin(b_az) * radius_cm * 0.1 * frac, np.zeros(n_blades)])
    cols = palette_leaf_colors(traits.palette, traits.sprite, peak_z / max(height_cm, 1.0), frac, rng)
    center = np.array([0.0, 0.0, leaf_top * 0.5], dtype=np.float64)
    foliage = _curved_blades_geo(origins, b_az, reaches, peak_z, blade_tip_z, widths, 0.30,
                                 segs, cols, rng, center=center, cup=0.10)

    # #1243: the sculpted LOD0 upgrade must fit the whole plant's triangle budget.
    # Share the unit cost helper with the emitter; fall back to the old patch + straight
    # scapes when a custom recipe (e.g. extra petals / a huge clump) cannot fit.
    sculpted_lod0 = False
    if kind is not None and lod == LOD0:
        unit_tris, _unit_verts = bulb_unit_geometry(
            kind, flower, lod, scape_sides=sides
        )
        base_tris = neck.triangle_count + foliage.triangle_count
        sculpted_lod0 = base_tris + n_flowers * unit_tris <= triangle_budget_for_lod(lod)
    if sculpted_lod0:
        # #1243: the new flower owns its height; the tallest flower's top is exactly
        # the plant's planned height (the fit frames wood and foliage on it).
        top_heights = height_cm * height_draws
        top_heights[tallest] = height_cm
        tip_z = top_heights - rise
    else:
        top_heights = np.zeros(0)
        tip_z = (height_cm - rise) * height_draws
        tip_z[tallest] = height_cm - rise[tallest]
    tips = np.column_stack([np.cos(az) * reach, np.sin(az) * reach, tip_z])
    roots = np.column_stack([np.cos(az) * radius_cm * 0.06, np.sin(az) * radius_cm * 0.06,
                             np.zeros(n_flowers)])
    scapes = (
        frustum_tubes(roots, tips, np.full(n_flowers, scape_r), np.full(n_flowers, scape_r * 0.7),
                      sides=sides, color_rgba=stem_rgba)
        if not sculpted_lod0 else empty_geo()
    )

    if lod == LOD2:
        # #971/#948: the scapes are the flowers' stalks, so they go with the flowers
        # out of bloom - a bulb in July was a bunch of bare stalks. Each carries a far
        # patch of its petal colour, a bed cue at distance rather than a single-plant read.
        phase = rng.random(n_flowers) * FLOWER_PHASE_MAX
        outward = normalize_vec(np.column_stack([
            np.cos(az), np.sin(az), np.full(n_flowers, 0.8),
        ]))
        far = far_patches_geo(
            tips, outward,
            np.minimum(np.maximum(2.5 * r_f, 0.12 * height_cm), 0.22 * radius_cm),
            far_flower_tint(flower_accent_colour(traits)), phase,
        )
        return fit_forged_parts(
            neck, foliage, concat_geo([with_phase(scapes, phase), far]),
            height_cm, radius_cm, accents_name=FLOWER_PART,
        )
    if kind is not None:
        # #1243: the sculpted LOD0 flowers and the economical LOD1 patch draw the same
        # facing and phases from this dedicated stream (main rng is foliage's alone).
        flower_rng = _seed_rng(seed, 0xB01F10E5)
        facing = bulb_flower_facings(kind, flower, az, flower_rng)
        phase = flower_rng.random(n_flowers) * FLOWER_PHASE_MAX
        if sculpted_lod0:
            units = sculpted_bulb_units_geo(
                kind, flower, str(traits.blossom_spec or "white"), az, reach, r_f, facing,
                top_heights, phase, flower_rng, radius_cm=radius_cm, scape_radius=scape_r,
                scape_sides=sides, stem_color=stem_rgba,
            )
            return fit_forged_parts(neck, foliage, units, height_cm, radius_cm,
                                    accents_name=FLOWER_PART)
    else:
        out = np.column_stack([np.cos(az), np.sin(az), np.zeros(n_flowers)])
        facing = normalize_vec((1.0 - flower.face_up) * out + flower.face_up * np.array([0.0, 0.0, 1.0])
                               + rng.normal(0.0, 0.10, size=(n_flowers, 3)))
        phase = rng.random(n_flowers) * FLOWER_PHASE_MAX
    flowers = flowers_geo(flower, str(traits.blossom_spec or "white"), tips, facing, r_f, rng,
                          lod=lod, phase=phase)
    # A scape is its flower's stalk: it rises with the flower and goes with it, so ten
    # months a year a bulb is its leaves, not a bunch of bare stalks (#940, review 2).
    return fit_forged_parts(neck, foliage, concat_geo([with_phase(scapes, phase), flowers]),
                            height_cm, radius_cm, accents_name=FLOWER_PART)


#: Per LOD: culms, segments per culm, tube sides, the most leaves.
_CULM_LODS: dict[int, tuple[int, int, int, int]] = {
    LOD0: (40, 6, 5, 4500),
    LOD1: (18, 4, 4, 1800),
}
_CULM_LOD2: tuple[int, int, int, int] = (8, 3, 3, 250)


def _forged_culm_clump(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
) -> tuple[MeshPart, ...]:
    """A clump of slender woody culms that arch outward at the top, leafy in their
    upper part (bamboo, #940) — the grass archetype at 3-4 m.

    The basal-blade fountain of ``build_forged_grass`` stretched to that height is a
    pampas grass of 4 m strap leaves. Here the culms rise from a tight rhizome clump
    (``trunk_share`` of the height bare), lean out and bend over under their leaves
    (``droop``); the leaves are small sprays along the culms, counted by the crown's
    surface (coverage 1.6, ``crown_leaf_budget``). Everything is one vectorised pass.
    """
    rng = _seed_rng(seed, 0x0BA3B000)
    n_culms, segs, sides, max_leaves = _CULM_LODS.get(lod, _CULM_LOD2)

    # Culm feet in the clump, dense toward its middle; each culm leans out along
    # its own azimuth and bends over at the top.
    foot_az = rng.uniform(0.0, 2.0 * math.pi, size=n_culms)
    foot_r = radius_cm * 0.30 * np.sqrt(rng.uniform(0.0, 1.0, size=n_culms))
    lean_az = foot_az + rng.uniform(-0.45, 0.45, size=n_culms)
    tall = rng.uniform(0.62, 1.0, size=n_culms)
    tall[int(rng.integers(0, n_culms))] = 1.0
    # Angle from the vertical along the culm: nearly upright below, arching above.
    lean0 = np.radians(rng.uniform(2.0, 12.0, size=n_culms)) * (0.4 + foot_r / max(radius_cm * 0.3, 1e-6))
    bend = np.radians(rng.uniform(45.0, 80.0, size=n_culms)) * (0.6 + float(traits.crown.droop))
    t = np.linspace(0.0, 1.0, segs + 1)[None, :]
    theta = lean0[:, None] + bend[:, None] * t**2.2
    step = 1.0 / segs
    rise = np.cumsum(np.cos(theta[:, :-1]) * step, axis=1)
    out = np.cumsum(np.sin(theta[:, :-1]) * step, axis=1)
    rise = np.concatenate([np.zeros((n_culms, 1)), rise], axis=1)
    out = np.concatenate([np.zeros((n_culms, 1)), out], axis=1)
    # Scale each culm so its highest point is its own share of the height.
    length = tall * height_cm / np.maximum(rise.max(axis=1), 1e-6)
    z = rise * length[:, None]
    reach = out * length[:, None]
    cx = np.cos(foot_az)[:, None] * foot_r[:, None] + np.cos(lean_az)[:, None] * reach
    cy = np.sin(foot_az)[:, None] * foot_r[:, None] + np.sin(lean_az)[:, None] * reach
    nodes = np.stack([cx, cy, z], axis=-1)                       # (culms, segs + 1, 3)

    culm_r = max(height_cm * 0.0028, 0.4) * rng.uniform(0.8, 1.15, size=n_culms)
    taper = 1.0 - 0.6 * t[0]
    r_nodes = culm_r[:, None] * taper[None, :]
    wood = frustum_tubes(
        nodes[:, :-1].reshape(-1, 3), nodes[:, 1:].reshape(-1, 3),
        r_nodes[:, :-1].reshape(-1), r_nodes[:, 1:].reshape(-1),
        sides=sides, color_rgba=bark_linear_rgba(traits.branching),
    )

    # Leaves on the culms' upper part, as many as cover the crown's surface.
    bare = float(traits.crown.trunk_share)
    base_len = max(traits.leaf.length_cm * max(height_cm / 320.0, 0.35), 2.0)
    total, leaf_len = crown_leaf_budget(height_cm, radius_cm, bare, base_len,
                                        traits.leaf.width_ratio, max_leaves)
    which = rng.integers(0, n_culms, size=total)
    along = bare + (1.0 - bare) * rng.uniform(0.0, 1.0, size=total) ** 0.7
    pos_f = along * segs
    seg_i = np.minimum(pos_f.astype(np.int64), segs - 1)
    frac = (pos_f - seg_i)[:, None]
    anchor = nodes[which, seg_i] * (1.0 - frac) + nodes[which, seg_i + 1] * frac
    spray = leaf_len * 0.9
    jitter = rng.normal(0.0, 1.0, size=(total, 3))
    jitter[:, 2] = -np.abs(jitter[:, 2]) * 0.6                   # sprays hang
    leaf_pts = anchor + normalize_vec(jitter) * (spray * rng.uniform(0.2, 1.0, size=(total, 1)))
    leaf_pts[:, 2] = np.clip(leaf_pts[:, 2], height_cm * bare * 0.8, height_cm)

    center = np.array([0.0, 0.0, height_cm * 0.55], dtype=np.float64)
    radial = leaf_pts - np.array([0.0, 0.0, 1.0]) * leaf_pts[:, 2:3]
    outward = normalize_vec(0.55 * normalize_vec(radial + 1e-6) + 0.45 * normalize_vec(leaf_pts - center))
    colors = palette_leaf_colors(
        traits.palette, traits.sprite, leaf_pts[:, 2] / max(height_cm, 1.0),
        np.hypot(leaf_pts[:, 0], leaf_pts[:, 1]) / max(radius_cm, 1.0), rng,
    )
    lengths = leaf_len * rng.uniform(0.8, 1.2, size=total)
    foliage = micro_leaves(leaf_pts, outward, lengths, lengths * traits.leaf.width_ratio, colors, rng,
                           center=center, spherize=0.62, droop=float(traits.crown.droop), cup=0.04)
    accent_geo = accents if accents is not None else empty_geo()
    return fit_forged_parts(wood, foliage, accent_geo, height_cm, radius_cm)


def build_forged_feathery(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
) -> tuple[MeshPart, ...]:
    """Forge a compound pinnate / feathery herb or fern (`"feathery"` archetype)."""
    validate_lod(lod)
    rng = _seed_rng(seed, 0xFEA74E12)

    if lod == LOD0:
        n_fronds = 14
        pinnae_per_frond = 28
        sides = 5
    elif lod == LOD1:
        n_fronds = 10
        pinnae_per_frond = 14
        sides = 4
    else:
        n_fronds = 6
        pinnae_per_frond = 6
        sides = 4

    dom_az = float(rng.uniform(0.0, 2.0 * math.pi))
    az = np.linspace(0.0, 2.0 * math.pi, n_fronds, endpoint=False) + float(
        rng.uniform(0.0, 2.0 * math.pi)
    ) + rng.uniform(-0.28, 0.28, size=n_fronds)
    asym = 1.0 + 0.32 * np.cos(az - dom_az)
    reaches = radius_cm * rng.uniform(0.62, 1.04, size=n_fronds) * asym
    top_z = height_cm * rng.uniform(0.55, 0.98, size=n_fronds)
    top_z[int(rng.integers(0, n_fronds))] = height_cm

    p0 = np.column_stack([np.cos(az) * radius_cm * 0.05, np.sin(az) * radius_cm * 0.05, np.zeros(n_fronds)])
    p1 = np.column_stack([np.cos(az) * reaches * 0.65, np.sin(az) * reaches * 0.65, top_z * 0.82])
    stem_r = max(min(height_cm, radius_cm) * 0.022, 0.35)
    wood = frustum_tubes(
        p0,
        p1,
        np.full(n_fronds, stem_r),
        np.full(n_fronds, stem_r * 0.38),
        sides=sides,
        color_rgba=bark_linear_rgba(traits.branching),
    )

    pts_list: list[np.ndarray] = []
    hf_list: list[np.ndarray] = []
    df_list: list[np.ndarray] = []

    for i in range(n_fronds):
        f_az = float(az[i])
        f_r = float(reaches[i])
        f_z = float(top_z[i])
        s = np.linspace(0.18, 1.0, pinnae_per_frond)
        horiz = np.array([math.cos(f_az), math.sin(f_az)], dtype=np.float64)
        lat = np.array([-math.sin(f_az), math.cos(f_az)], dtype=np.float64)
        spread_w = f_r * 0.28 * np.sin(s * math.pi * 0.9)
        alt_sign = np.where((np.arange(pinnae_per_frond) % 2) == 0, 1.0, -1.0)
        xy = (
            horiz[None, :] * (f_r * s[:, None])
            + lat[None, :] * (spread_w * alt_sign * rng.uniform(0.4, 1.0, size=pinnae_per_frond))[:, None]
        )
        z = f_z * (1.15 * s - 0.32 * (s**1.7))
        z = np.clip(z, height_cm * 0.04, height_cm)
        pts_list.append(np.column_stack([xy, z]))
        hf_list.append(z / max(height_cm, 1.0))
        df_list.append(s)

    all_pts = np.concatenate(pts_list, axis=0)
    all_hf = np.concatenate(hf_list, axis=0)
    all_df = np.concatenate(df_list, axis=0)
    center = np.array([0.0, 0.0, height_cm * 0.45], dtype=np.float64)
    outward = normalize_vec(all_pts - center[None, :])
    colors = palette_leaf_colors(traits.palette, traits.sprite, all_hf, all_df, rng)

    lod_scale = 1.0 if lod == LOD0 else (1.5 if lod == LOD1 else 2.3)
    p_len = max(min(height_cm, radius_cm * 1.8) * 0.12 * lod_scale, 1.8) * rng.uniform(0.75, 1.25, size=len(all_pts))
    p_wid = p_len * 0.42
    foliage = micro_leaves(all_pts, outward, p_len, p_wid, colors, rng, center=center, spherize=0.68, droop=0.20, cup=0.04)
    accent_geo = accents if accents is not None else empty_geo()
    return fit_forged_parts(wood, foliage, accent_geo, height_cm, radius_cm)


def build_forged_allium(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
) -> tuple[MeshPart, ...]:
    """Forge an allium (`"allium"` archetype) with basal neck, upright tubular blades, and scapes."""
    validate_lod(lod)
    rng = _seed_rng(seed, 0xA1110301)

    if lod == LOD0:
        n_blades = 26
        segs = 5
        n_umbel_leaves = 110
        sides = 6
    elif lod == LOD1:
        n_blades = 16
        segs = 4
        n_umbel_leaves = 48
        sides = 5
    else:
        n_blades = 10
        segs = 3
        n_umbel_leaves = 16
        sides = 4

    dom_az = float(rng.uniform(0.0, 2.0 * math.pi))
    neck_lean = radius_cm * float(rng.uniform(0.08, 0.22))
    neck_top = np.array(
        [math.cos(dom_az) * neck_lean, math.sin(dom_az) * neck_lean, height_cm * 0.36],
        dtype=np.float64,
    )
    neck_r = max(radius_cm * 0.11, 0.7)
    wood = frustum_tubes(
        np.array([[0.0, 0.0, 0.0]], dtype=np.float64),
        neck_top[None, :],
        np.array([neck_r * 1.2]),
        np.array([neck_r * 0.75]),
        sides=sides,
        color_rgba=bark_linear_rgba(traits.branching),
    )

    idx = np.arange(n_blades, dtype=np.float64)
    frac = idx / max(n_blades - 1, 1)
    az = float(rng.uniform(0.0, 2.0 * math.pi)) + idx * GOLDEN_ANGLE + rng.uniform(-0.20, 0.20, size=n_blades)
    asym = 1.0 + 0.32 * np.cos(az - dom_az)
    reaches = radius_cm * (0.25 + 0.75 * (frac**0.8)) * asym * rng.uniform(0.82, 1.15, size=n_blades)
    _pin_spread_to_axes(az, reaches, rng)
    peak_z = height_cm * (0.98 - 0.32 * frac) * rng.uniform(0.82, 1.04, size=n_blades)
    tip_z = height_cm * (0.90 - 0.48 * frac) * rng.uniform(0.75, 1.04, size=n_blades)
    widths = max(radius_cm * 0.095, 0.9) * rng.uniform(0.8, 1.2, size=n_blades)

    origins = np.column_stack(
        [
            np.cos(az) * neck_r * 0.5,
            np.sin(az) * neck_r * 0.5,
            height_cm * 0.08 * (1.0 - 0.5 * frac),
        ]
    )
    blade_cols = palette_leaf_colors(traits.palette, traits.sprite, peak_z / max(height_cm, 1.0), frac, rng)
    center = np.array([0.0, 0.0, height_cm * 0.48], dtype=np.float64)
    blades = _curved_blades_geo(
        origins,
        az,
        reaches,
        peak_z,
        tip_z,
        widths,
        0.18,
        segs,
        blade_cols,
        rng,
        center=center,
        cup=0.16,
    )

    # Upper scape/blade cluster for silhouette fullness
    u_pts = neck_top[None, :] + rng.normal(0.0, radius_cm * 0.24, size=(n_umbel_leaves, 3))
    u_pts[:, 2] = np.clip(height_cm * rng.uniform(0.45, 0.98, size=n_umbel_leaves), height_cm * 0.2, height_cm)
    u_out = normalize_vec(u_pts - center[None, :])
    u_cols = palette_leaf_colors(
        traits.palette,
        traits.sprite,
        u_pts[:, 2] / max(height_cm, 1.0),
        np.hypot(u_pts[:, 0], u_pts[:, 1]) / max(radius_cm, 1.0),
        rng,
    )
    u_len = max(min(height_cm, radius_cm) * 0.16, 1.8) * rng.uniform(0.8, 1.2, size=n_umbel_leaves)
    clusters = micro_leaves(u_pts, u_out, u_len, u_len * 0.28, u_cols, rng, center=center, spherize=0.68, droop=0.12)

    foliage = concat_geo([blades, clusters])
    accent_geo = accents if accents is not None else empty_geo()
    return fit_forged_parts(wood, foliage, accent_geo, height_cm, radius_cm)


def build_forged_head(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
) -> tuple[MeshPart, ...]:
    """Forge a brassica / artichoke head plant (`"head"` archetype) with outer wrapper leaves and central curd/head."""
    validate_lod(lod)
    rng = _seed_rng(seed, 0x4EAD0001)

    if lod == LOD0:
        n_wrappers = 20
        segs = 5
        n_florets = 260
        sides = 6
    elif lod == LOD1:
        n_wrappers = 14
        segs = 4
        n_florets = 100
        sides = 5
    else:
        n_wrappers = 8
        segs = 3
        n_florets = 28
        sides = 4

    dom_az = float(rng.uniform(0.0, 2.0 * math.pi))
    stalk_shift = radius_cm * float(rng.uniform(0.06, 0.18))
    stalk_top = np.array(
        [math.cos(dom_az) * stalk_shift, math.sin(dom_az) * stalk_shift, height_cm * 0.48],
        dtype=np.float64,
    )
    stalk_r = max(radius_cm * 0.12, 0.8)
    wood = frustum_tubes(
        np.array([[0.0, 0.0, 0.0]], dtype=np.float64),
        stalk_top[None, :],
        np.array([stalk_r]),
        np.array([stalk_r * 1.15]),
        sides=sides,
        color_rgba=bark_linear_rgba(traits.branching),
    )

    # Outer cradling wrapper leaves
    idx = np.arange(n_wrappers, dtype=np.float64)
    frac = idx / max(n_wrappers - 1, 1)
    az = float(rng.uniform(0.0, 2.0 * math.pi)) + idx * GOLDEN_ANGLE + rng.uniform(-0.18, 0.18, size=n_wrappers)
    asym = 1.0 + 0.28 * np.cos(az - dom_az)
    reaches = radius_cm * (0.48 + 0.52 * frac) * asym * rng.uniform(0.86, 1.12, size=n_wrappers)
    peak_z = height_cm * (0.88 - 0.32 * frac) * (1.0 + 0.15 * np.sin(az - dom_az))
    tip_z = height_cm * (0.72 - 0.45 * frac) * rng.uniform(0.82, 1.12, size=n_wrappers)
    widths = radius_cm * (0.28 + 0.24 * frac)

    origins = np.column_stack(
        [
            np.cos(az) * stalk_r * 0.6,
            np.sin(az) * stalk_r * 0.6,
            height_cm * 0.16 * (1.0 - 0.5 * frac),
        ]
    )
    w_cols = palette_leaf_colors(traits.palette, traits.sprite, 0.35 + 0.45 * (1.0 - frac), frac, rng)
    center = np.array([0.0, 0.0, height_cm * 0.52], dtype=np.float64)
    wrappers = _curved_blades_geo(
        origins,
        az,
        reaches,
        peak_z,
        tip_z,
        widths,
        0.68,
        segs,
        w_cols,
        rng,
        center=center,
        cup=0.16,
    )

    # Central domed floret head
    recipe = recipe_for(traits.sprite)
    head_scale = float(recipe.get("head_scale", 0.45))
    head_r = radius_cm * max(head_scale, 0.36)
    u = normalize_vec(rng.normal(0.0, 1.0, size=(n_florets, 3)))
    u[:, 2] = np.abs(u[:, 2]) * 0.85 + 0.15
    u = normalize_vec(u)
    shell = rng.uniform(0.65, 1.0, size=(n_florets, 1))
    floret_pts = stalk_top[None, :] + np.column_stack(
        [u[:, 0:1] * head_r * shell, u[:, 1:2] * head_r * shell, u[:, 2:3] * height_cm * 0.46 * shell]
    )
    floret_pts[:, 2] = np.clip(floret_pts[:, 2], height_cm * 0.28, height_cm)
    f_cols = palette_leaf_colors(
        traits.palette,
        traits.sprite,
        floret_pts[:, 2] / max(height_cm, 1.0),
        np.ones(n_florets) * 0.75,
        rng,
    )
    f_len = max(head_r * 0.25, 1.8) * rng.uniform(0.8, 1.25, size=n_florets)
    florets = micro_leaves(floret_pts, u, f_len, f_len * 0.82, f_cols, rng, center=stalk_top, spherize=0.80, droop=0.05, cup=0.10)

    foliage = concat_geo([wrappers, florets])
    accent_geo = accents if accents is not None else empty_geo()
    return fit_forged_parts(wood, foliage, accent_geo, height_cm, radius_cm)


def build_forged_ground(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
) -> tuple[MeshPart, ...]:
    """Forge a creeping ground-cover mat (`"ground"` archetype) with runners and hummocks."""
    validate_lod(lod)
    rng = _seed_rng(seed, 0x612004D1)

    if lod == LOD0:
        n_runners = 6
        n_hummocks = 7
        leaves_per_hummock = 135
        sides = 4
    elif lod == LOD1:
        n_runners = 5
        n_hummocks = 5
        leaves_per_hummock = 65
        sides = 4
    else:
        n_runners = 4
        n_hummocks = 4
        leaves_per_hummock = 22
        sides = 3

    dom_az = float(rng.uniform(0.0, 2.0 * math.pi))
    r_az = np.linspace(0.0, 2.0 * math.pi, n_runners, endpoint=False) + float(
        rng.uniform(0.0, 2.0 * math.pi)
    ) + rng.uniform(-0.35, 0.35, size=n_runners)
    r_len = radius_cm * rng.uniform(0.45, 0.82, size=n_runners) * (1.0 + 0.24 * np.cos(r_az - dom_az))
    p0 = np.zeros((n_runners, 3), dtype=np.float64)
    p0[:, 2] = height_cm * 0.08
    p1 = np.column_stack([np.cos(r_az) * r_len, np.sin(r_az) * r_len, height_cm * rng.uniform(0.18, 0.42, size=n_runners)])
    stem_r = max(height_cm * 0.04, 0.3)
    wood = frustum_tubes(
        p0,
        p1,
        np.full(n_runners, stem_r),
        np.full(n_runners, stem_r * 0.5),
        sides=sides,
        color_rgba=bark_linear_rgba(traits.branching),
    )

    h_az = np.linspace(0.0, 2.0 * math.pi, n_hummocks, endpoint=False) + float(
        rng.uniform(0.0, 2.0 * math.pi)
    ) + rng.uniform(-0.35, 0.35, size=n_hummocks)
    h_dist = radius_cm * rng.uniform(0.18, 0.62, size=n_hummocks)
    h_z = height_cm * rng.uniform(0.28, 0.72, size=n_hummocks)
    peak_i = int(rng.integers(0, n_hummocks))
    h_z[peak_i] = height_cm * float(rng.uniform(0.78, 0.92))
    h_dist[peak_i] = radius_cm * float(rng.uniform(0.12, 0.42))

    h_centers = np.column_stack([h_dist * np.cos(h_az), h_dist * np.sin(h_az), h_z * 0.5])
    h_rx = radius_cm * rng.uniform(0.32, 0.52, size=(n_hummocks, 1))
    h_rz = h_z[:, None] * 0.55

    c_rep = np.repeat(h_centers, leaves_per_hummock, axis=0)
    rx_rep = np.repeat(h_rx, leaves_per_hummock, axis=0)
    rz_rep = np.repeat(h_rz, leaves_per_hummock, axis=0)
    total_leaves = len(c_rep)

    u = normalize_vec(rng.normal(0.0, 1.0, size=(total_leaves, 3)))
    u[:, 2] = np.abs(u[:, 2]) * 0.75 + 0.25
    u = normalize_vec(u)
    shell = rng.uniform(0.45, 1.0, size=(total_leaves, 1)) ** 0.6
    leaf_pts = c_rep + np.column_stack([u[:, 0:1] * rx_rep * shell, u[:, 1:2] * rx_rep * shell, u[:, 2:3] * rz_rep * shell])
    leaf_pts[:, 2] = np.clip(leaf_pts[:, 2], height_cm * 0.04, height_cm)

    center = np.array([0.0, 0.0, height_cm * 0.25], dtype=np.float64)
    outward = normalize_vec(0.65 * u + 0.35 * normalize_vec(leaf_pts - center[None, :]))
    colors = palette_leaf_colors(
        traits.palette,
        traits.sprite,
        leaf_pts[:, 2] / max(height_cm, 1.0),
        np.hypot(leaf_pts[:, 0], leaf_pts[:, 1]) / max(radius_cm, 1.0),
        rng,
    )

    lod_scale = 1.0 if lod == LOD0 else (1.55 if lod == LOD1 else 2.4)
    l_len = max(min(height_cm * 0.45, radius_cm * 0.16) * lod_scale, 1.4) * rng.uniform(0.8, 1.25, size=total_leaves)
    l_wid = l_len * traits.leaf.width_ratio
    foliage = micro_leaves(leaf_pts, outward, l_len, l_wid, colors, rng, center=center, spherize=0.72, droop=0.08, cup=0.05)
    accent_geo = accents if accents is not None else empty_geo()
    return fit_forged_parts(wood, foliage, accent_geo, height_cm, radius_cm)


def build_forged_flower(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
) -> tuple[MeshPart, ...]:
    """Forge a tall/stemmed flower (`"flower"` archetype) with stalk, stem leaves, and crown."""
    validate_lod(lod)
    rng = _seed_rng(seed, 0xF108E123)

    if lod == LOD0:
        n_stems = 5
        stem_segs = 4
        n_stem_leaves = 22
        n_crown_leaves = 190
        sides = 5
    elif lod == LOD1:
        n_stems = 4
        stem_segs = 3
        n_stem_leaves = 14
        n_crown_leaves = 80
        sides = 4
    else:
        n_stems = 3
        stem_segs = 2
        n_stem_leaves = 8
        n_crown_leaves = 24
        sides = 4

    dom_az = float(rng.uniform(0.0, 2.0 * math.pi))
    stem_az = np.linspace(0.0, 2.0 * math.pi, n_stems, endpoint=False) + float(
        rng.uniform(0.0, 2.0 * math.pi)
    ) + rng.uniform(-0.35, 0.35, size=n_stems)
    stem_r_reach = radius_cm * rng.uniform(0.22, 0.65, size=n_stems) * (1.0 + 0.28 * np.cos(stem_az - dom_az))
    stem_top_z = height_cm * rng.uniform(0.58, 0.94, size=n_stems)
    main_idx = int(rng.integers(0, n_stems))
    stem_top_z[main_idx] = height_cm * 0.97
    stem_r_reach[main_idx] = radius_cm * float(rng.uniform(0.12, 0.34))

    p0_list: list[np.ndarray] = []
    p1_list: list[np.ndarray] = []
    r0_list: list[float] = []
    r1_list: list[float] = []
    node_pts: list[np.ndarray] = []
    tip_pts: list[np.ndarray] = []

    base_r = max(min(height_cm, radius_cm * 2.0) * 0.028, 0.45)

    for s_i in range(n_stems):
        az = float(stem_az[s_i])
        rr = float(stem_r_reach[s_i])
        zt = float(stem_top_z[s_i])
        cur = np.array([math.cos(az) * radius_cm * 0.05, math.sin(az) * radius_cm * 0.05, 0.0], dtype=np.float64)
        for k in range(stem_segs):
            t1 = (k + 1) / stem_segs
            nxt = np.array(
                [
                    math.cos(az) * rr * (t1**1.2),
                    math.sin(az) * rr * (t1**1.2),
                    zt * t1,
                ],
                dtype=np.float64,
            )
            p0_list.append(cur)
            p1_list.append(nxt)
            r0_list.append(base_r * (1.0 - 0.55 * (k / stem_segs)))
            r1_list.append(base_r * (1.0 - 0.55 * t1))
            cur = nxt
            node_pts.append(cur.copy())
        tip_pts.append(cur.copy())

    wood = frustum_tubes(
        np.asarray(p0_list),
        np.asarray(p1_list),
        np.asarray(r0_list),
        np.asarray(r1_list),
        sides=sides,
        color_rgba=bark_linear_rgba(traits.branching),
    )

    # Alternating cordate/ovate stem blades + upper leafy calyx whorls
    idx = np.arange(n_stem_leaves, dtype=np.float64)
    frac = idx / max(n_stem_leaves - 1, 1)
    b_az = float(rng.uniform(0.0, 2.0 * math.pi)) + idx * GOLDEN_ANGLE + rng.uniform(-0.20, 0.20, size=n_stem_leaves)
    b_reach = radius_cm * (0.42 + 0.58 * (1.0 - 0.45 * frac)) * (1.0 + 0.25 * np.cos(b_az - dom_az))
    if lod == LOD2:   # #970: the sunflower held 0.881 of its spread at LOD2
        _pin_spread_to_axes(b_az, b_reach, rng)
    node_arr = np.asarray(node_pts, dtype=np.float64)
    chosen_nodes = node_arr[rng.integers(0, len(node_arr), size=n_stem_leaves)]
    b_origins = chosen_nodes.copy()
    b_origins[:, 2] = height_cm * (0.12 + 0.65 * frac)
    b_peak_z = b_origins[:, 2] + height_cm * 0.14
    b_tip_z = b_origins[:, 2] - height_cm * 0.04
    b_widths = radius_cm * (0.22 + 0.16 * (1.0 - frac)) * traits.leaf.width_ratio * 1.3

    b_cols = palette_leaf_colors(traits.palette, traits.sprite, frac, 1.0 - 0.5 * frac, rng)
    center = np.array([0.0, 0.0, height_cm * 0.50], dtype=np.float64)
    stem_blades = _curved_blades_geo(
        b_origins,
        b_az,
        b_reach,
        b_peak_z,
        b_tip_z,
        b_widths,
        0.35,
        3,
        b_cols,
        rng,
        center=center,
        cup=0.08,
    )

    tip_arr = np.asarray(tip_pts, dtype=np.float64)
    c_anchors = tip_arr[rng.integers(0, len(tip_arr), size=n_crown_leaves)]
    c_pts = c_anchors + rng.normal(0.0, radius_cm * 0.24, size=(n_crown_leaves, 3))
    c_pts[:, 2] = np.clip(c_pts[:, 2], height_cm * 0.15, height_cm)
    c_out = normalize_vec(c_pts - center[None, :])
    c_cols = palette_leaf_colors(
        traits.palette,
        traits.sprite,
        c_pts[:, 2] / max(height_cm, 1.0),
        np.hypot(c_pts[:, 0], c_pts[:, 1]) / max(radius_cm, 1.0),
        rng,
    )
    c_len = max(min(height_cm, radius_cm * 2.0) * 0.14, 2.0) * rng.uniform(0.8, 1.25, size=n_crown_leaves)
    crown_micro = micro_leaves(c_pts, c_out, c_len, c_len * traits.leaf.width_ratio, c_cols, rng, center=center, spherize=0.70, droop=0.16)

    foliage = concat_geo([stem_blades, crown_micro])
    accent_geo = accents if accents is not None else empty_geo()
    parts = fit_forged_parts(wood, foliage, accent_geo, height_cm, radius_cm)
    flower = traits.flower
    if flower is None or flower.habit != "head":
        return parts
    # One head on each stem's tip (#940), placed in the fitted frame so the stems and
    # leaves stand exactly as they would without it. A stem is `stem_segs` frustums in a
    # row (`frustum_tubes`: a base ring then a top ring of `sides` vertices each).
    stem_wood = next(p.mesh for p in parts if p.name == PART_WOOD).positions.astype(np.float64)
    rings = stem_wood.reshape(-1, 2, sides, 3)
    tips = rings[(np.arange(n_stems) + 1) * stem_segs - 1, 1].mean(axis=1)
    out = np.column_stack([np.cos(stem_az), np.sin(stem_az), np.zeros(n_stems)])
    facing = normalize_vec((1.0 - flower.face_up) * out + flower.face_up * np.array([0.0, 0.0, 1.0])
                           + rng.normal(0.0, 0.08, size=(n_stems, 3)))
    radii = flower.radius_cm * rng.uniform(0.85, 1.1, size=n_stems)
    if lod == LOD2:
        # #948: a sunflower's head vanished beyond 45 m. A far head is a tilted patch of
        # the petal colour on each stem tip - a cue, not the real disc.
        far = far_patches_geo(
            tips, facing, np.maximum(2.0 * radii, 0.14 * height_cm),
            far_flower_tint(flower_accent_colour(traits)), rng.random(n_stems),
            double_sided=True,
        )
        return (*parts, flower_part(far, height_cm, radius_cm))
    heads = flowers_geo(flower, str(traits.blossom_spec or "white"), tips, facing, radii, rng, lod=lod)
    return (*parts, flower_part(heads, height_cm, radius_cm))


__all__ = [
    "BULB_LEAF_TOP",
    "GOLDEN_ANGLE",
    "bulb_flower_count",
    "build_forged_allium",
    "build_forged_feathery",
    "build_forged_flower",
    "build_forged_grass",
    "build_forged_ground",
    "build_forged_head",
    "build_forged_rosette",
    "srgb_to_linear",
]

