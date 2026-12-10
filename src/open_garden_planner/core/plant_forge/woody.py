"""Forged conifers (tiered whorls), palms (ringed trunk + pinnate fronds), shrubs, and leaf-hull hedges (Phase 17 L3.2, #387).

Handles ``"conifer"``, ``"palm"``, ``"mound"``, and ``"hedge"`` recipes across
``LOD0`` (≤ 25k tris), ``LOD1`` (≤ 6k tris), and ``LOD2`` (≤ 800 tris).

Qt-free: standard library + NumPy only.
"""

from __future__ import annotations

import math
from typing import Final

import numpy as np

from ..plant_art.traits3d import Traits3D
from ..scene3d.mesh import MeshPart
from .assemble import fit_forged_parts
from .foliage import (
    RawGeo,
    concat_geo,
    crown_leaf_budget,
    empty_geo,
    micro_leaves,
    normalize_vec,
    palette_leaf_colors,
)
from .lod import LOD0, LOD1, triangle_budget_for_lod, validate_lod
from .trees import bark_linear_rgba
from .tube import frustum_tubes


def _seed_rng(seed: int, salt: int) -> np.random.Generator:
    mixed = ((int(seed) * 2654435761) ^ salt) & 0xFFFFFFFFFFFFFFFF
    return np.random.default_rng(mixed)


def build_forged_conifer(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
) -> tuple[MeshPart, ...]:
    """Forge a conifer with central trunk, tiered branch whorls, and needle sprays."""
    validate_lod(lod)
    rng = _seed_rng(seed, 0xC041FE12)

    if lod == LOD0:
        n_tiers = 9 if traits.crown.shape != "columnar" else 11
        branches_per_tier = 6
        needles_per_branch = 26
        sides = 6
    elif lod == LOD1:
        n_tiers = 6
        branches_per_tier = 5
        needles_per_branch = 12
        sides = 5
    else:
        n_tiers = 4
        branches_per_tier = 2
        needles_per_branch = 4
        sides = 4

    trunk_share = max(traits.crown.trunk_share, 0.10)
    crown_height = height_cm * (0.95 - trunk_share)
    # A fixed nine tiers leaves metre-long gaps in a tall/narrow spruce.
    # Preserve the cone's vertical continuity without changing its dimensions.
    n_tiers = max(n_tiers, min(32, math.ceil(crown_height / max(radius_cm * 0.35, 1.0))))
    tier_step_cm = crown_height / max(n_tiers - 1, 1)
    lean_az = float(rng.uniform(0.0, 2.0 * math.pi))
    lean_r = float(rng.uniform(0.05, 0.16)) * radius_cm
    apex_xy = np.array([math.cos(lean_az) * lean_r, math.sin(lean_az) * lean_r], dtype=np.float64)

    # Trunk segments + tiered whorl branches
    p0_list: list[np.ndarray] = []
    p1_list: list[np.ndarray] = []
    r0_list: list[float] = []
    r1_list: list[float] = []

    trunk_r0 = max(height_cm * traits.branching.trunk_base_ratio * 1.35, radius_cm * 0.08, 1.2)
    trunk_segs = 5 if lod == LOD0 else 3
    z_vals = np.linspace(0.0, height_cm * 0.94, trunk_segs + 1)
    for i in range(trunk_segs):
        t0 = i / trunk_segs
        t1 = (i + 1) / trunk_segs
        xy0 = apex_xy * (t0**1.3)
        xy1 = apex_xy * (t1**1.3)
        p0_list.append(np.array([xy0[0], xy0[1], z_vals[i]], dtype=np.float64))
        p1_list.append(np.array([xy1[0], xy1[1], z_vals[i + 1]], dtype=np.float64))
        r0_list.append(trunk_r0 * (1.0 - 0.82 * t0))
        r1_list.append(trunk_r0 * (1.0 - 0.82 * t1))

    # Seed-perturbed tier heights so two conifers have distinct tier silhouettes
    base_t = np.linspace(0.0, 1.0, n_tiers)
    jitter_share = 0.18 / max(n_tiers - 1, 1)
    tier_t = np.clip(base_t + rng.uniform(-jitter_share, jitter_share, size=n_tiers), 0.0, 1.0)
    tier_t.sort()
    tier_t[0] = 0.0
    tier_t[-1] = 1.0

    # Seed-specific asymmetric dominant bough azimuth
    dom_az = float(rng.uniform(0.0, 2.0 * math.pi))
    gap_tier = int(rng.integers(1, max(2, n_tiers - 1)))

    leaf_anchors: list[np.ndarray] = []
    leaf_dirs: list[np.ndarray] = []

    for ti, frac in enumerate(tier_t):
        z_tier = height_cm * (trunk_share + (0.95 - trunk_share) * frac)
        if traits.crown.shape == "umbrella":
            # #960: broad through the crown, a flat-topped head - the Scots pine's
            # silhouette, never a spruce's tapering cone.
            shoulder = min(frac / 0.80, 1.0)
            env = (0.75 + 0.25 * math.sin(shoulder * math.pi / 2.0)) * (
                1.0 - 0.30 * max(frac - 0.80, 0.0) / 0.20)
        elif traits.crown.shape == "columnar":
            env = (0.55 + 0.45 * math.sin(frac * math.pi * 0.88)) * (1.0 - 0.35 * frac)
        elif traits.crown.shape in ("spreading", "flat"):
            env = 0.65 + 0.35 * (1.0 - 0.45 * frac)
        else:
            env = (1.0 - 0.78 * (frac**0.92)) * (0.85 + 0.15 * math.sin(frac * math.pi))

        if ti == gap_tier:
            env *= 0.68
        tier_reach = max(radius_cm * env, radius_cm * 0.16)
        trunk_xy = apex_xy * ((z_tier / max(height_cm, 1.0)) ** 1.3)

        az_base = np.linspace(0.0, 2.0 * math.pi, branches_per_tier, endpoint=False)
        az_tier = az_base + float(rng.uniform(0.0, 2.0 * math.pi)) + rng.uniform(
            -0.25, 0.25, size=branches_per_tier
        )
        for b_az in az_tier:
            asym = 1.0 + 0.32 * math.cos(float(b_az) - dom_az)
            b_len = tier_reach * asym * float(rng.uniform(0.74, 1.12))
            droop_dz = -b_len * (traits.crown.droop * 0.55 - 0.18 * frac)
            start = np.array([trunk_xy[0], trunk_xy[1], z_tier], dtype=np.float64)
            end = np.array(
                [
                    trunk_xy[0] + math.cos(float(b_az)) * b_len,
                    trunk_xy[1] + math.sin(float(b_az)) * b_len,
                    max(height_cm * 0.05, z_tier + droop_dz),
                ],
                dtype=np.float64,
            )
            br0 = max(trunk_r0 * 0.28 * (1.0 - 0.6 * frac), 0.35)
            # #960 review: the needle spray covers the branch to its tip; the wooden
            # branch stops at 85 % so no bare brown spoke shows outside the spray.
            wood_end = start + (end - start) * 0.85
            p0_list.append(start)
            p1_list.append(wood_end)
            r0_list.append(br0)
            r1_list.append(br0 * 0.28)

            # Distribute needle spray centres from near the trunk to the branch tip.
            s_steps = np.linspace(0.05, 1.0, needles_per_branch)[:, None]
            pts = start[None, :] * (1.0 - s_steps) + end[None, :] * s_steps
            jitter = rng.normal(0.0, b_len * 0.12, size=(needles_per_branch, 3))
            jitter[:, 2] = rng.normal(
                0.0, max(b_len * 0.066, tier_step_cm * 0.25), size=needles_per_branch,
            )
            pts = pts + jitter
            leaf_anchors.append(pts)
            b_dir = normalize_vec((end - start)[None, :])[0]
            leaf_dirs.append(np.repeat(b_dir[None, :], needles_per_branch, axis=0))

    # Apex leader spray so the top reaches height_cm cleanly
    leader_pts = np.column_stack(
        [
            apex_xy[0] + rng.normal(0.0, radius_cm * 0.08, size=10),
            apex_xy[1] + rng.normal(0.0, radius_cm * 0.08, size=10),
            np.linspace(height_cm * 0.88, height_cm, 10),
        ]
    )
    leaf_anchors.append(leader_pts)
    leaf_dirs.append(np.tile(np.array([[0.0, 0.0, 1.0]], dtype=np.float64), (10, 1)))

    wood = frustum_tubes(
        np.asarray(p0_list),
        np.asarray(p1_list),
        np.asarray(r0_list),
        np.asarray(r1_list),
        sides=sides,
        color_rgba=bark_linear_rgba(traits.branching),
    )

    all_leaf_pts = np.concatenate(leaf_anchors, axis=0)
    all_leaf_dirs = np.concatenate(leaf_dirs, axis=0)
    accent_geo = accents if accents is not None else empty_geo()

    budget_leaves = max((triangle_budget_for_lod(lod) - wood.triangle_count - accent_geo.triangle_count - 16) // 2, 32)
    lod_scale = 1.0 if lod == LOD0 else (1.5 if lod == LOD1 else 2.4)
    if traits.crown.shape == "umbrella":
        # #960 review: the pine's own short, narrow needle, not the generic crown-area
        # budget's broad blade. `crown_leaf_budget` still keeps the crown covered.
        base_length = max(traits.leaf.length_cm * lod_scale, 2.5)
        width_ratio = max(traits.leaf.width_ratio, 0.18)
    else:
        base_length = max(min(height_cm, radius_cm * 2.2) * 0.075 * lod_scale, 2.5)
        width_ratio = max(traits.leaf.width_ratio, 0.32)
    leaf_count, base_length = crown_leaf_budget(
        height_cm, radius_cm, trunk_share, base_length, width_ratio, budget_leaves,
    )
    sel = rng.integers(0, len(all_leaf_pts), size=leaf_count)
    all_leaf_pts = all_leaf_pts[sel] + rng.normal(
        0.0, min(height_cm, radius_cm * 2) * 0.025, size=(leaf_count, 3),
    )
    all_leaf_dirs = all_leaf_dirs[sel]

    crown_center = np.array([0.0, 0.0, height_cm * 0.48], dtype=np.float64)
    outward = normalize_vec(0.65 * all_leaf_dirs + 0.35 * normalize_vec(all_leaf_pts - crown_center[None, :]))

    z_min = float(all_leaf_pts[:, 2].min())
    height_frac = (all_leaf_pts[:, 2] - z_min) / max(float(all_leaf_pts[:, 2].max()) - z_min, 1.0)
    radial_dist = np.hypot(all_leaf_pts[:, 0], all_leaf_pts[:, 1])
    depth_frac = radial_dist / max(float(radial_dist.max()), 1.0)
    colors = palette_leaf_colors(traits.palette, traits.sprite, height_frac, depth_frac, rng)

    # Radial fitting trims the broad sprays; retain cover after that fit.
    needle_len = (base_length * 1.12) * rng.uniform(0.8, 1.25, size=len(all_leaf_pts))
    needle_wid = needle_len * width_ratio

    foliage = micro_leaves(
        all_leaf_pts,
        outward,
        needle_len,
        needle_wid,
        colors,
        rng,
        center=crown_center,
        spherize=0.68,
        droop=traits.crown.droop,
        cup=0.05,
    )
    return fit_forged_parts(wood, foliage, accent_geo, height_cm, radius_cm,
                            structural_height=traits.deciduous)


#: A tall palm's frond counts by LOD: (fronds, pinnae per side, rachis segments,
#: rachis sides, trunk rings, trunk sides). The crown is many small pinnate fronds,
#: never the handful of big leaf cards #1209 reported.
_PALM_LOD: Final[dict[int, tuple[int, int, int, int, int, int]]] = {
    LOD0: (30, 20, 6, 4, 26, 8),
    1: (20, 12, 4, 3, 12, 6),
    2: (12, 7, 3, 3, 6, 4),
}

#: The frond's pinnae are this share of the plant's radius long at their longest, and
#: this share of their length wide: narrow feathers, not broad leaf cards.
_PALM_PINNA_REACH: Final = 0.17
_PALM_PINNA_WIDTH: Final = 0.17


def _pinnae_geo(
    bases: np.ndarray,
    directions: np.ndarray,
    lengths: np.ndarray,
    widths: np.ndarray,
    colors: np.ndarray,
    wind_u: np.ndarray,
    root_normals: np.ndarray,
) -> RawGeo:
    """A pinnate frond's pinnae: one narrow, slightly folded quad each.

    ``bases`` sit on a rachis, ``directions`` point out of it (the V of the feather),
    and the quad's long axis follows the direction. ``micro_leaves`` turns its long
    axis randomly around the outward normal, which is right for a canopy and wrong
    for a feather: these are diamond pinnae with a known axis. ``wind_u`` is the
    rachis's own wind weight at the root, and ``root_normals`` the rachis's radial
    normal there, so the shader's body sway and flutter move the root with its stem
    (a root with its own phase or a leaf-face normal pulls off the stem, #1209 review).
    """
    k = len(bases)
    if k == 0:
        return empty_geo()
    d = normalize_vec(directions)
    up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    side = np.cross(d, np.broadcast_to(up, d.shape))
    flat = np.linalg.norm(side, axis=1) < 1e-6
    if np.any(flat):
        side[flat] = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    side = normalize_vec(side)
    leaf_n = normalize_vec(np.cross(d, side))
    down = leaf_n[:, 2] < 0.0
    if np.any(down):
        side[down] = -side[down]
        leaf_n = normalize_vec(np.cross(d, side))

    half_w = (widths * 0.5)[:, None]
    mid = bases + d * (lengths * 0.46)[:, None] + leaf_n * (lengths * 0.055)[:, None]
    tip = bases + d * (lengths * 0.98)[:, None] - up * (lengths * 0.025)[:, None]
    v0 = bases
    v1 = mid + side * half_w
    v2 = tip
    v3 = mid - side * half_w
    pos = np.stack([v0, v1, v2, v3], axis=1).reshape(-1, 3).astype(np.float32)

    face = normalize_vec(np.cross(v1 - v0, v2 - v0))
    face = np.where((face * leaf_n).sum(axis=1, keepdims=True) < 0.0, -face, face)
    nrm = np.repeat(face.astype(np.float32), 4, axis=0)
    # the root carries the rachis's radial normal: its flutter is the tube's
    nrm[0::4] = np.asarray(root_normals, dtype=np.float32)
    col = np.repeat(np.asarray(colors, dtype=np.float32), 4, axis=0)
    # the tip catches a little more light, as a leaf does
    col[2::4, :3] = np.minimum(col[2::4, :3] * 1.05, 1.0)
    u = np.clip(np.asarray(wind_u, dtype=np.float32).reshape(-1), 0.0, 1.0)
    uv = np.stack([np.repeat(u, 4), np.zeros(4 * k, dtype=np.float32)], axis=1)
    quad = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.uint32)
    tri = (quad[None, :, :] + (np.arange(k, dtype=np.uint32) * 4)[:, None, None]).reshape(-1, 3)
    return RawGeo(pos=pos, nrm=nrm, col=col, uv=uv, tri=tri)


def build_forged_palm(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
) -> tuple[MeshPart, ...]:
    """Forge a palm with a ringed trunk and a rosette of arching, pinnate fronds.

    #1209: the crown is many feather fronds (a green rachis with a V of narrow
    pinnae), not a handful of broad leaf cards, and the trunk keeps a palm's own
    thickness (a tall palm's trunk is not scaled from its height like a tree's).
    Tall and dwarf/clumping forms share the builder (#949).
    """
    validate_lod(lod)
    rng = _seed_rng(seed, 0x9A13F00D)
    n_fronds, pinnae_per_side, rachis_segs, rachis_sides, trunk_rings, sides = _PALM_LOD[lod]

    # #949: a low, wide palm is a dwarf/clumping form: no tall bare trunk, the fronds
    # rise almost from the ground. The tall form keeps the measured 0.64 trunk share.
    dwarf = height_cm <= 160.0 or radius_cm * 2.0 >= height_cm * 1.5
    trunk_share = 0.08 if dwarf else max(traits.crown.trunk_share, 0.64)
    if dwarf:
        trunk_rings = max(3, trunk_rings // 2)
        n_fronds += 4

    # Seed-specific curved trunk up to the crown shaft
    lean_az = float(rng.uniform(0.0, 2.0 * math.pi))
    lean_mag = float(rng.uniform(0.14 if not dwarf else 0.05,
                                 0.34 if not dwarf else 0.16)) * radius_cm
    shaft_z = height_cm * trunk_share

    t_steps = np.linspace(0.0, 1.0, trunk_rings + 1)
    curve = (t_steps**1.45) * lean_mag
    tx = math.cos(lean_az) * curve
    ty = math.sin(lean_az) * curve
    tz = t_steps * shaft_z
    trunk_pts = np.column_stack([tx, ty, tz])

    # A palm's trunk is slender and its thickness is its own, not a tree's ratio of the
    # height: a 30 m date palm's trunk is about 0.5-0.6 m across, not 2.4 m (#1209).
    # The bundled 0.028 ratio gives the 23.9 cm raw cap (about 30 cm after the fit);
    # a custom recipe scales the whole trunk, so a saved override can thin even a
    # full-width palm (the spread term alone would otherwise pin it to the cap).
    ratio_scale = max(float(traits.branching.trunk_base_ratio), 1e-6) / 0.028
    base_r = min(max(height_cm * 0.010, radius_cm * 0.06, 1.5), 23.9) * ratio_scale
    ring_r = base_r * (1.15 - 0.47 * t_steps)
    # Fine leaf-scar rings: a very small zigzag, never the old bamboo-like segments.
    rib = 0.018 * np.where(np.arange(trunk_rings) % 2 == 0, 1.0, -1.0)
    r0 = ring_r[:-1] * (1.0 + rib)
    r1 = ring_r[1:] * (1.0 - rib)

    wood = frustum_tubes(
        trunk_pts[:-1],
        trunk_pts[1:],
        r0,
        r1,
        sides=sides,
        color_rgba=bark_linear_rgba(traits.branching),
    )

    crown_origin = trunk_pts[-1]
    rachis_color = palette_leaf_colors(
        traits.palette, traits.sprite, np.array([0.75]), np.array([0.5]), rng
    )[0].copy()
    rachis_color[:3] = np.maximum(rachis_color[:3] * 0.72, 0.02)

    frond_parts: list[RawGeo] = []
    pinna_bases: list[np.ndarray] = []
    pinna_dirs: list[np.ndarray] = []
    pinna_len: list[np.ndarray] = []
    pinna_wid: list[np.ndarray] = []
    pinna_hf: list[np.ndarray] = []
    pinna_df: list[np.ndarray] = []
    pinna_uv: list[np.ndarray] = []
    pinna_root_n: list[np.ndarray] = []

    base_az = float(rng.uniform(0.0, 2.0 * math.pi))
    az = base_az + np.linspace(0.0, 2.0 * math.pi, n_fronds, endpoint=False)
    az = az + rng.uniform(-0.16, 0.16, size=n_fronds)
    # Two interleaved whorls: young ascending fronds above, older arching ones below.
    upper = np.arange(n_fronds) % 2 == 0
    if dwarf:
        elev = np.where(upper,
                        rng.uniform(1.05, 1.30, n_fronds),
                        rng.uniform(0.55, 0.90, n_fronds))
        droop = rng.uniform(0.16, 0.26, n_fronds)
    else:
        elev = np.where(upper,
                        rng.uniform(0.72, 1.02, n_fronds),
                        rng.uniform(0.16, 0.50, n_fronds))
        droop = rng.uniform(0.44, 0.60, n_fronds)
    reach = radius_cm * rng.uniform(0.80, 0.98, n_fronds)

    def _frond(f_az: float, f_elev: float, f_reach: float, f_droop: float,
               f_pinnae: int, f_segs: int) -> None:
        horiz = np.array([math.cos(f_az), math.sin(f_az), 0.0], dtype=np.float64)
        side_vec = np.array([-math.sin(f_az), math.cos(f_az), 0.0], dtype=np.float64)
        s = np.linspace(0.0, 1.0, f_segs + 1)
        z = crown_origin[2] + f_reach * (math.sin(f_elev) * s - f_droop * s**1.8)
        pts = np.column_stack([
            crown_origin[0] + horiz[0] * f_reach * s,
            crown_origin[1] + horiz[1] * f_reach * s,
            z,
        ])
        if dwarf:
            pts[:, 2] = np.maximum(pts[:, 2], max(shaft_z * 0.25, 2.0))
        rachis_r = max(base_r * 0.07, 1.1)
        radii = np.linspace(rachis_r, max(rachis_r * 0.22, 0.35), f_segs)
        rachis_zmax = max(float(pts[:, 2].max()), 1.0)
        frond_parts.append(frustum_tubes(
            pts[:-1], pts[1:], radii, radii * 0.9, sides=rachis_sides,
            color_rgba=(float(rachis_color[0]), float(rachis_color[1]),
                        float(rachis_color[2]), 1.0),
        ))
        # Pinnae along the rachis, in the V of a feather
        sp = np.linspace(0.10, 0.93, f_pinnae)
        taper = np.sin(sp * math.pi) ** 0.55
        lengths = max(radius_cm * _PALM_PINNA_REACH * 2.0, 5.0) * taper
        widths = np.maximum(lengths * _PALM_PINNA_WIDTH, 1.2)
        for idx, sv in enumerate(sp):
            # Put the root ON the emitted rachis tube (its polyline chords and its
            # per-segment radius), not on the continuous arch: at LOD2 the two
            # segments cut the chord well inside the arch and a root placed on the
            # arch floats free (#1209 review).
            t = float(np.clip(sv, 1e-6, 1.0))
            pos = t * f_segs
            seg = min(int(pos), f_segs - 1)
            frac = pos - seg
            p = pts[seg] * (1.0 - frac) + pts[seg + 1] * frac
            local_r = radii[seg] * (1.0 - frac) + radii[seg] * 0.9 * frac
            tangent = normalize_vec((pts[seg + 1] - pts[seg])[None, :])[0]
            # Root inside the tube's inradius (0.5 x a 3-gon's radius): the pinna
            # never shows a gap at the stem, even at LOD2's thin tip.
            root_offset = max(local_r * 0.45, 0.08)
            # The rachis tube's own wind weight at the root (frustum_tubes uses
            # z / the frond's z_max x 0.35, phase 0); the pinna shares it so the
            # shader sways root and stem together.
            wind_u = np.array([p[2] / rachis_zmax * 0.35])
            # The flutter is along each vertex's normal; give the root the tube's
            # radial normal so its flutter matches the rachis vertex at that spot
            # (a leaf-face normal would pull it away, #1209 review).
            side_proj = side_vec - tangent * float(np.dot(side_vec, tangent))
            n_radial = normalize_vec(side_proj[None, :])[0]
            for sign in (-1.0, 1.0):
                direction = normalize_vec(
                    (side_vec * (sign * 0.95) + horiz * 0.20 + tangent * 0.30
                     + np.array([0.0, 0.0, 0.22]))[None, :]
                )[0]
                direction = normalize_vec(
                    (direction + rng.normal(0.0, 0.045, size=3))[None, :]
                )[0]
                pinna_bases.append(p + side_vec * (sign * root_offset))
                pinna_dirs.append(direction)
                pinna_len.append(np.array([lengths[idx]]))
                pinna_wid.append(np.array([widths[idx]]))
                pinna_hf.append(np.array([p[2] / max(height_cm, 1.0)]))
                pinna_df.append(np.array([
                    min(math.hypot(p[0] - crown_origin[0], p[1] - crown_origin[1])
                        / max(radius_cm, 1.0), 1.0)
                ]))
                pinna_uv.append(wind_u)
                pinna_root_n.append(n_radial * sign)

    for f_i in range(n_fronds):
        _frond(float(az[f_i]), float(elev[f_i]), float(reach[f_i]),
               float(droop[f_i]), pinnae_per_side, rachis_segs)

    # The spear: a few young, upright fronds close the crown's top (a palm's newest
    # leaves stand up in the middle). They also keep the crown at the plant's height
    # after the fit, rather than letting the bare trunk take the whole height.
    n_spear = 3 if lod == LOD0 else (2 if lod == LOD1 else 1)
    for k in range(n_spear):
        f_az = base_az + 2.0 * math.pi * k / max(n_spear, 1) + float(rng.uniform(-0.3, 0.3))
        _frond(f_az, 1.18 + 0.10 * k, radius_cm * 0.52, 0.10,
               max(3, pinnae_per_side // 2), max(2, rachis_segs - 2))

    # A green crown shaft hides the trunk/frond junction.
    shaft_r = base_r * 1.06
    shaft_col = np.minimum(rachis_color[:3] * np.array([1.15, 1.08, 1.05]), 1.0)
    crown_shaft = frustum_tubes(
        np.array([[crown_origin[0], crown_origin[1], crown_origin[2] - height_cm * 0.025]]),
        np.array([[crown_origin[0], crown_origin[1], crown_origin[2] + height_cm * 0.012]]),
        np.array([shaft_r * 1.12]),
        np.array([shaft_r * 0.72]),
        sides=sides,
        color_rgba=(float(shaft_col[0]), float(shaft_col[1]),
                    float(shaft_col[2]), 1.0),
    )
    frond_parts.append(crown_shaft)

    all_bases = np.stack(pinna_bases, axis=0)
    all_dirs = np.stack(pinna_dirs, axis=0)
    all_len = np.concatenate(pinna_len, axis=0)
    all_wid = np.concatenate(pinna_wid, axis=0)
    all_hf = np.clip(np.concatenate(pinna_hf, axis=0), 0.0, 1.0)
    all_df = np.clip(np.concatenate(pinna_df, axis=0), 0.0, 1.0)
    pinna_colors = palette_leaf_colors(traits.palette, traits.sprite, all_hf, all_df, rng)
    all_uv = np.concatenate(pinna_uv, axis=0)
    all_root_n = np.stack(pinna_root_n, axis=0)
    frond_parts.append(_pinnae_geo(
        all_bases, all_dirs, all_len, all_wid, pinna_colors, all_uv, all_root_n,
    ))
    foliage = concat_geo([part for part in frond_parts if part.vertex_count > 0])
    if dwarf and foliage.vertex_count > 0:
        # Keep every pinna above ground so fit_forged_parts never lifts the trunk off z = 0.
        foliage.pos[:, 2] = np.maximum(foliage.pos[:, 2], 1.0)
    accent_geo = accents if accents is not None else empty_geo()
    return fit_forged_parts(wood, foliage, accent_geo, height_cm, radius_cm,
                            structural_height=traits.deciduous)


def build_forged_shrub(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
) -> tuple[MeshPart, ...]:
    """Forge a multi-stem shrub or bushy mound (`"mound"` archetype)."""
    validate_lod(lod)
    rng = _seed_rng(seed, 0x5B128B01)

    if lod == LOD0:
        n_stems = 7
        segs_per_stem = 4
        leaves_per_lobe = 140
        sides = 5
    elif lod == LOD1:
        n_stems = 6
        segs_per_stem = 3
        leaves_per_lobe = 58
        sides = 4
    else:
        n_stems = 4
        segs_per_stem = 2
        leaves_per_lobe = 18
        sides = 4

    # Seed-specific multi-stem basal branching and asymmetric lobe centres
    stem_az = np.linspace(0.0, 2.0 * math.pi, n_stems, endpoint=False) + float(
        rng.uniform(0.0, 2.0 * math.pi)
    ) + rng.uniform(-0.35, 0.35, size=n_stems)
    stem_reach = radius_cm * rng.uniform(0.32, 0.68, size=n_stems)
    stem_top_z = height_cm * rng.uniform(0.42, 0.78, size=n_stems)
    # Ensure one dominant high lobe and one low side lobe per seed for distinct silhouettes
    tall_idx = int(rng.integers(0, n_stems))
    stem_top_z[tall_idx] = height_cm * float(rng.uniform(0.76, 0.88))
    stem_reach[tall_idx] = radius_cm * float(rng.uniform(0.18, 0.42))
    wide_idx = (tall_idx + int(rng.integers(1, n_stems))) % n_stems
    stem_reach[wide_idx] = radius_cm * float(rng.uniform(0.62, 0.78))
    stem_top_z[wide_idx] = height_cm * float(rng.uniform(0.34, 0.52))

    p0_list: list[np.ndarray] = []
    p1_list: list[np.ndarray] = []
    r0_list: list[float] = []
    r1_list: list[float] = []
    lobe_centers: list[np.ndarray] = []

    base_stem_r = max(height_cm * traits.branching.trunk_base_ratio * 0.9, 0.45)

    for s_i in range(n_stems):
        az = float(stem_az[s_i])
        r_target = float(stem_reach[s_i])
        z_target = float(stem_top_z[s_i])
        cur = np.array(
            [math.cos(az) * radius_cm * 0.06, math.sin(az) * radius_cm * 0.06, 0.0],
            dtype=np.float64,
        )
        for step_i in range(segs_per_stem):
            t1 = (step_i + 1) / segs_per_stem
            wobble = rng.normal(0.0, radius_cm * 0.04, size=2)
            nxt = np.array(
                [
                    math.cos(az) * r_target * (t1**1.15) + wobble[0],
                    math.sin(az) * r_target * (t1**1.15) + wobble[1],
                    z_target * (t1**0.9),
                ],
                dtype=np.float64,
            )
            p0_list.append(cur)
            p1_list.append(nxt)
            r0_list.append(base_stem_r * (1.0 - 0.65 * (step_i / segs_per_stem)))
            r1_list.append(base_stem_r * (1.0 - 0.65 * t1))
            cur = nxt
            if step_i >= segs_per_stem - 2:
                lobe_centers.append(cur.copy())

    wood = frustum_tubes(
        np.asarray(p0_list),
        np.asarray(p1_list),
        np.asarray(r0_list),
        np.asarray(r1_list),
        sides=sides,
        color_rgba=bark_linear_rgba(traits.branching),
    )

    lobe_arr = np.asarray(lobe_centers, dtype=np.float64)
    n_lobes = len(lobe_arr)
    lobe_rx = radius_cm * rng.uniform(0.28, 0.48, size=(n_lobes, 1))
    lobe_rz = height_cm * rng.uniform(0.22, 0.38, size=(n_lobes, 1))

    base_centers = np.repeat(lobe_arr, leaves_per_lobe, axis=0)
    rx_rep = np.repeat(lobe_rx, leaves_per_lobe, axis=0)
    rz_rep = np.repeat(lobe_rz, leaves_per_lobe, axis=0)
    total_leaves = len(base_centers)

    dirs = normalize_vec(rng.normal(0.0, 1.0, size=(total_leaves, 3)))
    shell_r = rng.uniform(0.30, 1.0, size=(total_leaves, 1)) ** 0.55
    offsets = np.column_stack(
        [
            dirs[:, 0:1] * rx_rep * shell_r,
            dirs[:, 1:2] * rx_rep * shell_r,
            dirs[:, 2:3] * rz_rep * shell_r,
        ]
    )
    leaf_pts = base_centers + offsets
    leaf_pts[:, 2] = np.clip(leaf_pts[:, 2], height_cm * 0.04, height_cm)

    crown_center = np.array([0.0, 0.0, height_cm * 0.45], dtype=np.float64)
    outward = normalize_vec(0.6 * dirs + 0.4 * normalize_vec(leaf_pts - crown_center[None, :]))

    z_min = float(np.min(leaf_pts[:, 2]))
    height_frac = (leaf_pts[:, 2] - z_min) / max(float(np.max(leaf_pts[:, 2])) - z_min, 1.0)
    dist_c = np.linalg.norm(leaf_pts - crown_center[None, :], axis=1)
    depth_frac = dist_c / max(float(np.max(dist_c)), 1.0)
    colors = palette_leaf_colors(traits.palette, traits.sprite, height_frac, depth_frac, rng)

    lod_scale = 1.0 if lod == LOD0 else (1.55 if lod == LOD1 else 2.5)
    base_len = max(min(height_cm, radius_cm * 2.0) * 0.095 * traits.leaf.leaf_scale * lod_scale, 1.8)
    lengths = base_len * rng.uniform(0.78, 1.24, size=total_leaves)
    widths = lengths * traits.leaf.width_ratio

    foliage = micro_leaves(
        leaf_pts,
        outward,
        lengths,
        widths,
        colors,
        rng,
        center=crown_center,
        spherize=0.72,
        droop=traits.crown.droop,
        cup=0.07 if traits.leaf.frilly else 0.03,
    )
    accent_geo = accents if accents is not None else empty_geo()
    return fit_forged_parts(wood, foliage, accent_geo, height_cm, radius_cm,
                            structural_height=traits.deciduous)


def build_forged_hedge(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
) -> tuple[MeshPart, ...]:
    """Forge a living hedge unit (`"hedge"` archetype) with woody core and micro-leaf hull."""
    validate_lod(lod)
    rng = _seed_rng(seed, 0x4ED6E123)

    if lod == LOD0:
        n_stems = 5
        n_billows = 8
        leaves_per_billow = 140
        sides = 5
    elif lod == LOD1:
        n_stems = 4
        n_billows = 6
        leaves_per_billow = 65
        sides = 4
    else:
        n_stems = 3
        n_billows = 5
        leaves_per_billow = 22
        sides = 4

    # Interior woody stems rising from ground
    stem_x = np.linspace(-radius_cm * 0.45, radius_cm * 0.45, n_stems) + rng.uniform(
        -radius_cm * 0.08, radius_cm * 0.08, size=n_stems
    )
    stem_y = rng.uniform(-radius_cm * 0.25, radius_cm * 0.25, size=n_stems)
    p0 = np.column_stack([stem_x, stem_y, np.zeros(n_stems)])
    p1 = np.column_stack(
        [
            stem_x + rng.uniform(-radius_cm * 0.12, radius_cm * 0.12, size=n_stems),
            stem_y + rng.uniform(-radius_cm * 0.12, radius_cm * 0.12, size=n_stems),
            height_cm * rng.uniform(0.55, 0.78, size=n_stems),
        ]
    )
    stem_r = max(height_cm * 0.022, 0.6)
    wood = frustum_tubes(
        p0,
        p1,
        np.full(n_stems, stem_r),
        np.full(n_stems, stem_r * 0.45),
        sides=sides,
        color_rgba=bark_linear_rgba(traits.branching),
    )

    # Seed-specific overlapping foliage billows forming a living clipped hedge hull
    b_az = np.linspace(0.0, 2.0 * math.pi, n_billows, endpoint=False) + float(
        rng.uniform(0.0, 2.0 * math.pi)
    ) + rng.uniform(-0.32, 0.32, size=n_billows)
    b_rad = radius_cm * rng.uniform(0.28, 0.64, size=n_billows)
    b_z = height_cm * rng.uniform(0.32, 0.76, size=n_billows)
    # Give one billow a high crest and another a lower shoulder for natural non-clone outline
    crest_i = int(rng.integers(0, n_billows))
    b_z[crest_i] = height_cm * float(rng.uniform(0.75, 0.88))
    b_rad[crest_i] = radius_cm * float(rng.uniform(0.20, 0.45))

    b_centers = np.column_stack([b_rad * np.cos(b_az), b_rad * np.sin(b_az), b_z])
    b_rx = radius_cm * rng.uniform(0.32, 0.52, size=(n_billows, 1))
    b_rz = height_cm * rng.uniform(0.26, 0.44, size=(n_billows, 1))

    centers_rep = np.repeat(b_centers, leaves_per_billow, axis=0)
    rx_rep = np.repeat(b_rx, leaves_per_billow, axis=0)
    rz_rep = np.repeat(b_rz, leaves_per_billow, axis=0)
    total_leaves = len(centers_rep)

    dirs = normalize_vec(rng.normal(0.0, 1.0, size=(total_leaves, 3)))
    # Concentrate leaves on the outer skin of each billow (leaf hull)
    shell = rng.uniform(0.68, 1.04, size=(total_leaves, 1))
    leaf_pts = centers_rep + np.column_stack(
        [dirs[:, 0:1] * rx_rep * shell, dirs[:, 1:2] * rx_rep * shell, dirs[:, 2:3] * rz_rep * shell]
    )
    leaf_pts[:, 2] = np.clip(leaf_pts[:, 2], height_cm * 0.03, height_cm)

    hull_center = np.array([0.0, 0.0, height_cm * 0.48], dtype=np.float64)
    outward = normalize_vec(0.55 * dirs + 0.45 * normalize_vec(leaf_pts - hull_center[None, :]))

    z_min = float(np.min(leaf_pts[:, 2]))
    height_frac = (leaf_pts[:, 2] - z_min) / max(float(np.max(leaf_pts[:, 2])) - z_min, 1.0)
    dist_c = np.linalg.norm(leaf_pts - hull_center[None, :], axis=1)
    depth_frac = dist_c / max(float(np.max(dist_c)), 1.0)
    colors = palette_leaf_colors(traits.palette, traits.sprite, height_frac, depth_frac, rng)

    lod_scale = 1.0 if lod == LOD0 else (1.55 if lod == LOD1 else 2.5)
    base_len = max(min(height_cm, radius_cm * 2.0) * 0.08 * traits.leaf.leaf_scale * lod_scale, 1.6)
    lengths = base_len * rng.uniform(0.82, 1.20, size=total_leaves)
    widths = lengths * traits.leaf.width_ratio

    foliage = micro_leaves(
        leaf_pts,
        outward,
        lengths,
        widths,
        colors,
        rng,
        center=hull_center,
        spherize=0.75,
        droop=0.10,
        cup=0.04,
    )
    accent_geo = accents if accents is not None else empty_geo()
    return fit_forged_parts(wood, foliage, accent_geo, height_cm, radius_cm,
                            structural_height=traits.deciduous)


__all__ = [
    "build_forged_conifer",
    "build_forged_hedge",
    "build_forged_palm",
    "build_forged_shrub",
    "concat_geo",
]
