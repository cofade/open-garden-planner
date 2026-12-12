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
from .tube import cylinder_geo, frustum_tubes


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


#: Golden angle (rad) for spiral phyllotaxis of palm fronds around the crown boot.
_PALM_GOLDEN_ANGLE: Final = 2.399963229728653

#: A tall palm's geometry counts by LOD:
#: (main_fronds, spear_fronds, pinnae_per_side, rachis_segs, rachis_sides,
#:  trunk_rings, trunk_sides, pinna_width_ratio, pinna_mode).
#: LOD0 uses folded 4-tri V-pinnae and dense pairs for crisp, full date-palm feathers;
#: LOD1 uses 2-tri diamonds; LOD2 uses 1-tri serrated rachis-anchored blades and its
#: compact interior crown core inside the 800-tri cap.
_PALM_LOD: Final[dict[int, tuple[int, int, int, int, int, int, int, float, str]]] = {
    LOD0: (48, 9, 42, 8, 4, 38, 8, 0.20, "folded"),
    LOD1: (32, 7, 26, 5, 3, 20, 6, 0.29, "diamond"),
    2: (14, 3, 11, 3, 3, 6, 4, 0.64, "serrated"),
}

#: Radiating interior dark-olive tuft blade counts by LOD.
#: LOD1 no longer carries the tuft (second owner manual test, #1225: 54 large dark blades
#: read as a coarse second crown at plan distance); LOD2 keeps 32 blades for far-distance
#: gap fill, where the palm is a few dozen pixels tall.
_PALM_CORE_BLADES: Final[dict[int, int]] = {
    LOD0: 0,
    LOD1: 0,
    2: 32,
}

#: The #1209 LOD1 tuft's blade count, kept only to replay its random draws so a seed's
#: LOD1 wood stays identical after the tuft removal (#1225 review).
_REMOVED_LOD1_CORE_BLADES: Final = 54

#: Bundled categories/palm default trunk_share (traits3d.py); custom overrides bypass automatic placement.
_PALM_DEFAULT_TRUNK_SHARE: Final = 0.62

#: Longest pinna as a share of canopy radius (0.16-0.18 x radius post-fit; ~1.05 m at r=625, ~1.28 m at r=762).
_PALM_PINNA_REACH: Final = 0.165

#: Dark olive-brown linear RGB for the closed crown boot and clasping frond-base wedges.
_PALM_BOOT_LIN: Final = np.array([0.056, 0.049, 0.028], dtype=np.float64)
_PALM_WEDGE_LIN: Final = np.array([0.078, 0.069, 0.038], dtype=np.float64)


def _palm_trunk_geo(
    trunk_pts: np.ndarray,
    ring_radii: np.ndarray,
    *,
    sides: int,
    stepped: bool,
    bark_rgba: tuple[float, float, float, float],
    rng: np.random.Generator,
) -> RawGeo:
    """Build a ringed palm trunk with alternating leaf-scar relief and banded bark colour.

    Both collar and groove colours are derived directly from ``bark_rgba`` (already
    scaled by ``bark_shade`` in ``bark_linear_rgba``), so the bundled ``BARK_SHINGLE``
    recipe produces weathered grey-brown/tan bark while a custom ``bark_color`` override
    visibly recolours the whole trunk.
    """
    n_rings = len(trunk_pts) - 1
    if n_rings <= 0:
        return empty_geo()

    raw_lin = np.array(bark_rgba[:3], dtype=np.float64)
    ridge_base = np.clip(raw_lin * 1.10, 0.0, 0.92)
    scar_base = np.clip(raw_lin * 0.56, 0.0, 0.65)
    # Gentler contrast on non-stepped (LOD2) trunks so tall coarse segments never look zebra-striped
    if not stepped:
        scar_base = 0.60 * ridge_base + 0.40 * scar_base

    relief = 0.058
    p0_list: list[np.ndarray] = []
    p1_list: list[np.ndarray] = []
    r0_list: list[float] = []
    r1_list: list[float] = []
    seg_cols: list[np.ndarray] = []

    for i in range(n_rings):
        pa = trunk_pts[i]
        pb = trunk_pts[i + 1]
        ra = float(ring_radii[i])
        rb = float(ring_radii[i + 1])
        frac = (i + 0.5) / max(n_rings, 1)
        # Slightly greyer/sun-bleached lower trunk, darker fresher fibrous rings near crown
        weather = 1.07 - 0.20 * frac
        jitter = float(rng.uniform(0.92, 1.08))
        ridge_c = np.clip(ridge_base * weather * jitter, 0.0, 0.95)
        scar_c = np.clip(scar_base * (1.02 - 0.14 * frac) * jitter, 0.0, 0.70)

        if stepped:
            split = 0.74
            pm = pa + (pb - pa) * split
            rm = ra + (rb - ra) * split
            # Broad weathered tan-grey leaf-scar collar flaring outward from groove to lip
            p0_list.append(pa)
            p1_list.append(pm)
            r0_list.append(ra * (1.0 - relief))
            r1_list.append(rm * (1.0 + relief))
            seg_cols.append(ridge_c)
            # Narrow recessed darker step between consecutive leaf scars
            p0_list.append(pm)
            p1_list.append(pb)
            r0_list.append(rm * (1.0 + relief))
            r1_list.append(rb * (1.0 - relief))
            seg_cols.append(scar_c)
        else:
            even = (i % 2) == 0
            p0_list.append(pa)
            p1_list.append(pb)
            r0_list.append(ra * (1.0 - relief if even else 1.0 + relief))
            r1_list.append(rb * (1.0 + relief if even else 1.0 - relief))
            seg_cols.append(ridge_c if even else scar_c)

    p0_arr = np.asarray(p0_list, dtype=np.float64)
    p1_arr = np.asarray(p1_list, dtype=np.float64)
    r0_arr = np.asarray(r0_list, dtype=np.float64)
    r1_arr = np.asarray(r1_list, dtype=np.float64)

    geo = frustum_tubes(
        p0_arr,
        p1_arr,
        r0_arr,
        r1_arr,
        sides=sides,
        color_rgba=(float(ridge_base[0]), float(ridge_base[1]), float(ridge_base[2]), 1.0),
    )
    if geo.vertex_count == 0:
        return geo

    # Recolour each frustum segment and tilt normals to match the true frustum cone slope
    # so the flared rings catch relief shading cleanly.
    s = max(int(sides), 3)
    axis = p1_arr - p0_arr
    lengths = np.linalg.norm(axis, axis=1)
    keep = lengths > 1e-5
    kept_cols = [c for c, ok in zip(seg_cols, keep, strict=True) if ok]
    kept_len = lengths[keep]
    kept_w = axis[keep] / kept_len[:, None]
    kept_dr = r1_arr[keep] - r0_arr[keep]

    m = len(kept_cols)
    v_per_seg = 2 * s
    col = geo.col.copy()
    nrm = geo.nrm.astype(np.float64).reshape(m, v_per_seg, 3)
    slope = np.clip(-kept_dr / np.maximum(kept_len, 1e-4), -0.70, 0.70)
    tilted = normalize_vec(nrm + kept_w[:, None, :] * slope[:, None, None])
    geo.nrm = tilted.reshape(-1, 3).astype(np.float32)

    for idx, c in enumerate(kept_cols):
        start = idx * v_per_seg
        col[start : start + v_per_seg, :3] = c.astype(np.float32)
        if stepped and (idx % 2 == 0):
            # Subtle shadow along the bottom of each collar where the ring steps out
            col[start : start + s, :3] = (c * 0.84).astype(np.float32)
    geo.col = col
    return geo


def _palm_crown_boot_geo(
    origin: np.ndarray,
    trunk_top_r: float,
    boot_h: float,
    *,
    sides: int,
    n_wedges: int,
    bark_shade: float,
    base_az: float,
    rng: np.random.Generator,
) -> RawGeo:
    """Build a short, dark olive-brown closed crown boot with clasping frond-base wedges.

    Lives in ``PART_WOOD`` (matte bark surface, never a bright green open cup). Tapers
    closed at the top with a cap so neither top nor bottom views see a hollow flowerpot.
    """
    shade = max(float(bark_shade), 0.2)
    boot_values = np.clip(_PALM_BOOT_LIN * shade, 0.015, 0.40)
    wedge_values = np.clip(_PALM_WEDGE_LIN * shade, 0.018, 0.45)
    boot_c = (float(boot_values[0]), float(boot_values[1]), float(boot_values[2]), 1.0)
    wedge_c = (float(wedge_values[0]), float(wedge_values[1]), float(wedge_values[2]), 1.0)

    ox, oy, oz = float(origin[0]), float(origin[1]), float(origin[2])
    r_base = trunk_top_r * 1.04
    r_belly = trunk_top_r * 1.50
    r_top = trunk_top_r * 0.50
    z_overlap = oz - min(boot_h * 0.12, trunk_top_r * 0.8)
    z_mid = oz + boot_h * 0.44
    z_top = oz + boot_h

    parts: list[RawGeo] = []
    if sides <= 4:
        # Tight LOD2: single closed spindle capped at both ends (no open rim from below)
        parts.append(
            cylinder_geo(
                (ox, oy, z_overlap),
                (ox, oy, z_top),
                r_belly * 0.94,
                r_top,
                sides=sides,
                color_rgba=boot_c,
                cap_top=True,
                cap_bottom=True,
            )
        )
    else:
        parts.append(
            cylinder_geo(
                (ox, oy, z_overlap),
                (ox, oy, z_mid),
                r_base,
                r_belly,
                sides=sides,
                color_rgba=boot_c,
                cap_top=False,
                cap_bottom=True,
            )
        )
        parts.append(
            cylinder_geo(
                (ox, oy, z_mid),
                (ox, oy, z_top),
                r_belly,
                r_top,
                sides=sides,
                color_rgba=boot_c,
                cap_top=True,
                cap_bottom=False,
            )
        )

    # Overlapping woody frond-base stubs clasping the boot from bottom to upper shoulder
    for wi in range(n_wedges):
        w_az = base_az + wi * _PALM_GOLDEN_ANGLE + float(rng.uniform(-0.18, 0.18))
        frac = (wi + 0.5) / max(n_wedges, 1)
        wz0 = oz + boot_h * (0.04 + 0.72 * frac)
        w_len = boot_h * float(rng.uniform(0.24, 0.38))
        w_out = r_belly * float(rng.uniform(1.08, 1.34))
        p0 = (
            ox + math.cos(w_az) * trunk_top_r * 0.45,
            oy + math.sin(w_az) * trunk_top_r * 0.45,
            wz0,
        )
        p1 = (
            ox + math.cos(w_az) * w_out,
            oy + math.sin(w_az) * w_out,
            wz0 + w_len * float(rng.uniform(0.30, 0.75)),
        )
        wr = max(trunk_top_r * 0.36, 0.6)
        parts.append(
            cylinder_geo(
                p0,
                p1,
                wr,
                wr * 0.40,
                sides=4,
                color_rgba=wedge_c,
                cap_top=True,
            )
        )

    return concat_geo(parts)


def _palm_crown_core_geo(
    boot_z0: float,
    boot_h: float,
    radius_cm: float,
    trunk_top_r: float,
    *,
    n_blades: int,
    traits: Traits3D,
    base_az: float,
    rng: np.random.Generator,
) -> RawGeo:
    """Build a dark-olive interior radiating tuft of foliage blades for LOD2.

    Unlike a smooth convex sphere (which catches sunlight like a solid green ball),
    crossed radiating dark-olive blades anchored inside the crown boot's inscribed
    radius (``<= 0.32 x trunk_top_r``) break up light like shadowed inner palm leaves
    while filling far-distance crown gaps inside ``2 * n_blades`` triangles (64 at LOD2).
    """
    if n_blades <= 0 or radius_cm <= 1e-3:
        return empty_geo()

    idx = np.arange(n_blades, dtype=np.float64)
    frac = (idx + 0.5) / n_blades
    az = base_az + idx * _PALM_GOLDEN_ANGLE + rng.uniform(-0.22, 0.22, size=n_blades)
    # Fan elevations from hanging lower skirt (-0.55 rad) up through rising crown (+1.15 rad)
    elev = -0.55 + 1.70 * frac + rng.uniform(-0.14, 0.14, size=n_blades)
    cos_e = np.cos(elev)
    sin_e = np.sin(elev)

    # Socket every tuft blade root strictly inside the boot's inscribed radius so no
    # core blade floats outside the boot at any height or LOD (4-gon top inradius is
    # 0.50 * cos(pi/4) = 0.354 x trunk_top_r).
    z_attach = boot_z0 + boot_h * (0.08 + 0.86 * frac)
    r_attach = trunk_top_r * rng.uniform(0.10, 0.32, size=n_blades)
    bases = np.column_stack([r_attach * np.cos(az), r_attach * np.sin(az), z_attach])
    dirs = normalize_vec(np.column_stack([cos_e * np.cos(az), cos_e * np.sin(az), sin_e]))

    lengths = radius_cm * rng.uniform(0.32, 0.46, size=n_blades)
    widths = lengths * rng.uniform(0.32, 0.44, size=n_blades)

    # Build crossed diamond blades oriented cleanly along their radial direction
    up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    side = np.cross(dirs, np.broadcast_to(up, dirs.shape))
    flat = np.linalg.norm(side, axis=1) < 1e-5
    if np.any(flat):
        side[flat] = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    side = normalize_vec(side)
    blade_n = normalize_vec(np.cross(dirs, side))
    # Roll alternating blades +/- 40 deg around their long axis so they read dense from every angle
    roll = np.where((np.arange(n_blades) % 2) == 0, 0.65, -0.65) + rng.uniform(-0.2, 0.2, size=n_blades)
    cr = np.cos(roll)[:, None]
    sr = np.sin(roll)[:, None]
    wing = side * cr + blade_n * sr
    nrm_dir = normalize_vec(blade_n * cr - side * sr)

    ln = lengths[:, None]
    wd = widths[:, None]
    v0 = bases
    mid = bases + dirs * (ln * 0.46)
    v1 = mid + wing * (wd * 0.5)
    v2 = bases + dirs * ln - up * (ln * 0.14)
    v3 = mid - wing * (wd * 0.5)

    # Ensure CCW winding matches nrm_dir
    cross = np.cross(v3 - v0, v2 - v0)
    flip = (cross * nrm_dir).sum(axis=1) < 0.0
    if np.any(flip):
        tmp = v1[flip].copy()
        v1[flip] = v3[flip]
        v3[flip] = tmp

    pos = np.stack([v0, v1, v2, v3], axis=1).reshape(-1, 3).astype(np.float32)
    nrm = np.repeat(nrm_dir.astype(np.float32), 4, axis=0)

    # Deep shadowed interior olive (hue-true, safely above sRGB luma 40)
    hf = np.clip(0.05 + 0.25 * frac, 0.05, 0.32)
    df = np.full(n_blades, 0.14, dtype=np.float64)
    col_in = palette_leaf_colors(traits.palette, traits.sprite, hf, df, rng)
    col_in[:, :3] = np.clip(col_in[:, :3] * 0.72, 0.032, 0.48).astype(np.float32)
    col = np.repeat(col_in, 4, axis=0)

    uv = np.zeros((4 * n_blades, 2), dtype=np.float32)
    quad = np.array([[0, 3, 2], [0, 2, 1]], dtype=np.uint32)
    tri = (quad[None, :, :] + (np.arange(n_blades, dtype=np.uint32) * 4)[:, None, None]).reshape(-1, 3)
    return RawGeo(pos=pos, nrm=nrm, col=col, uv=uv, tri=tri)


def _pinnae_geo(
    bases: np.ndarray,
    directions: np.ndarray,
    frond_ups: np.ndarray,
    tangents: np.ndarray,
    lengths: np.ndarray,
    widths: np.ndarray,
    colors: np.ndarray,
    root_normals: np.ndarray,
    *,
    mode: str = "folded",
) -> RawGeo:
    """A pinnate frond's pinnae: folded V-blades (LOD0), slim diamonds (LOD1), or serrated plumes (LOD2).

    ``bases`` sit on a rachis, ``directions`` point out and 40-50 deg forward along the
    rachis in a V, and ``frond_ups`` orient the leaflet blade dorsally.
    - ``"folded"`` (LOD0): 5 vertices / 4 triangles folded along the central midrib with
      a gentle tip droop.
    - ``"diamond"`` (LOD1): 4 vertices / 2 triangles.
    - ``"serrated"`` (LOD2): 3 vertices / 1 triangle rooted along the rachis tangent,
      forming a continuous serrated palm feather blade inside the 800-tri budget.
    ``root_normals`` match the rachis at each root and ``uv.y = 0`` matches the rachis
    flutter phase so every leaflet stays locked to its stem under wind.
    """
    k = len(bases)
    if k == 0:
        return empty_geo()

    d = normalize_vec(directions)
    f_up = normalize_vec(frond_ups)
    wing = np.cross(f_up, d)
    flat = np.linalg.norm(wing, axis=1) < 1e-5
    if np.any(flat):
        fallback = np.broadcast_to(np.array([0.0, 0.0, 1.0], dtype=np.float64), d.shape)
        wing[flat] = np.cross(fallback[flat], d[flat])
        still_flat = np.linalg.norm(wing, axis=1) < 1e-5
        if np.any(still_flat):
            wing[still_flat] = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    wing = normalize_vec(wing)
    leaf_n = normalize_vec(np.cross(d, wing))

    world_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    ln = np.asarray(lengths, dtype=np.float64)[:, None]
    wd = np.asarray(widths, dtype=np.float64)[:, None]
    half_w = wd * 0.5
    col_in = np.asarray(colors, dtype=np.float32)

    if mode == "folded":
        # 5-vertex / 4-triangle V-folded pinna: v0=base, v1=mid-crease, v2=+wing, v3=-wing, v4=tip
        mid_arch = bases + d * (ln * 0.45) + leaf_n * (ln * 0.045)
        v0 = bases
        v1 = mid_arch - leaf_n * (wd * 0.14)
        v2 = mid_arch + wing * half_w + leaf_n * (wd * 0.12)
        v3 = mid_arch - wing * half_w + leaf_n * (wd * 0.12)
        v4 = bases + d * ln - world_up * (ln * 0.11)

        pos = np.stack([v0, v1, v2, v3, v4], axis=1).reshape(-1, 3).astype(np.float32)

        n_left = normalize_vec(np.cross(v1 - v0, v2 - v0))
        n_right = normalize_vec(np.cross(v3 - v0, v1 - v0))
        n_tip = normalize_vec(leaf_n + d * 0.22)
        nrm_stack = np.stack(
            [
                np.asarray(root_normals, dtype=np.float64),
                leaf_n,
                n_left,
                n_right,
                n_tip,
            ],
            axis=1,
        )
        nrm = nrm_stack.reshape(-1, 3).astype(np.float32)

        col = np.repeat(col_in, 5, axis=0)
        # Subtle shadow at the base near the rachis and slight sun highlight at the tip
        col[0::5, :3] = np.maximum(col[0::5, :3] * 0.90, 0.025)
        col[4::5, :3] = np.minimum(col[4::5, :3] * 1.06, 1.0)

        uv = np.zeros((5 * k, 2), dtype=np.float32)
        template = np.array([[0, 1, 2], [1, 4, 2], [0, 3, 1], [1, 3, 4]], dtype=np.uint32)
        tri = (template[None, :, :] + (np.arange(k, dtype=np.uint32) * 5)[:, None, None]).reshape(-1, 3)
        return RawGeo(pos=pos, nrm=nrm, col=col, uv=uv, tri=tri)

    if mode == "serrated":
        # 3-vertex / 1-triangle serrated feather blade anchored along the rachis tangent
        t_dir = normalize_vec(tangents)
        v0 = bases - t_dir * (wd * 0.55)
        v1 = bases + t_dir * (wd * 0.55)
        v2 = bases + d * ln - world_up * (ln * 0.11)
        cross = np.cross(v1 - v0, v2 - v0)
        flip = (cross * f_up).sum(axis=1) < 0.0
        if np.any(flip):
            tmp = v0[flip].copy()
            v0[flip] = v1[flip]
            v1[flip] = tmp
        pos = np.stack([v0, v1, v2], axis=1).reshape(-1, 3).astype(np.float32)
        face = normalize_vec(np.cross(v1 - v0, v2 - v0))
        rn = np.asarray(root_normals, dtype=np.float64)
        nrm = np.stack([rn, rn, face], axis=1).reshape(-1, 3).astype(np.float32)
        col = np.repeat(col_in, 3, axis=0)
        col[2::3, :3] = np.minimum(col[2::3, :3] * 1.05, 1.0)
        uv = np.zeros((3 * k, 2), dtype=np.float32)
        tri = (np.arange(k, dtype=np.uint32) * 3)[:, None] + np.array([[0, 1, 2]], dtype=np.uint32)
        return RawGeo(pos=pos, nrm=nrm, col=col, uv=uv, tri=tri)

    # 4-vertex / 2-triangle slim diamond pinna for LOD1
    mid = bases + d * (ln * 0.45) + leaf_n * (ln * 0.055)
    v0 = bases
    v1 = mid + wing * half_w
    v2 = bases + d * ln - world_up * (ln * 0.11)
    v3 = mid - wing * half_w
    pos = np.stack([v0, v1, v2, v3], axis=1).reshape(-1, 3).astype(np.float32)

    face = normalize_vec(np.cross(v3 - v0, v2 - v0))
    face = np.where((face * leaf_n).sum(axis=1, keepdims=True) < 0.0, -face, face)
    nrm = np.repeat(face.astype(np.float32), 4, axis=0)
    nrm[0::4] = np.asarray(root_normals, dtype=np.float32)

    col = np.repeat(col_in, 4, axis=0)
    col[0::4, :3] = np.maximum(col[0::4, :3] * 0.92, 0.025)
    col[2::4, :3] = np.minimum(col[2::4, :3] * 1.05, 1.0)

    uv = np.zeros((4 * k, 2), dtype=np.float32)
    quad = np.array([[0, 3, 2], [0, 2, 1]], dtype=np.uint32)
    tri = (quad[None, :, :] + (np.arange(k, dtype=np.uint32) * 4)[:, None, None]).reshape(-1, 3)
    return RawGeo(pos=pos, nrm=nrm, col=col, uv=uv, tri=tri)


def _trace_palm_rachis(
    attach: np.ndarray,
    f_az: float,
    f_twist: float,
    elev0: float,
    bend: float,
    power: float,
    arc_len: float,
    f_segs: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Integrate ``theta(s) = elev0 - bend * s**power`` with azimuthal twist into a rachis polyline.

    Returns ``(pts, az_samples)`` of shapes ``(f_segs + 1, 3)`` and ``(f_segs + 1,)``.
    """
    n_sub = max(f_segs * 4, 24)
    ds = 1.0 / n_sub
    s_mid = (np.arange(n_sub, dtype=np.float64) + 0.5) * ds
    theta = elev0 - bend * (s_mid**power)
    az_mid = f_az + f_twist * (s_mid**1.5)
    cos_t = np.cos(theta)
    sin_t = np.sin(theta)

    step = arc_len * ds
    dx = step * cos_t * np.cos(az_mid)
    dy = step * cos_t * np.sin(az_mid)
    dz = step * sin_t

    sub_pts = np.empty((n_sub + 1, 3), dtype=np.float64)
    sub_pts[0] = attach
    sub_pts[1:, 0] = attach[0] + np.cumsum(dx)
    sub_pts[1:, 1] = attach[1] + np.cumsum(dy)
    sub_pts[1:, 2] = attach[2] + np.cumsum(dz)

    idx = np.round(np.linspace(0, n_sub, f_segs + 1)).astype(int)
    s_nodes = np.linspace(0.0, 1.0, f_segs + 1)
    az_nodes = f_az + f_twist * (s_nodes**1.5)
    return sub_pts[idx], az_nodes


def build_forged_palm(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
) -> tuple[MeshPart, ...]:
    """Forge a palm with a ringed grey-tan trunk, closed dark crown boot, and layered pinnate crown.

    #1209: fronds spiral up a short vertical crown boot in interleaved whorls (drooping
    old skirt, wide arching middle, rising young dome, upright central spears) with bare
    petioles and crisp V-angled pinnae, avoiding a flat umbrella or open green cup.
    Tall and dwarf/clumping forms share the builder (#949).
    """
    validate_lod(lod)
    rng = _seed_rng(seed, 0x9A13F00D)
    (
        n_main,
        n_spear,
        pinnae_per_side,
        rachis_segs,
        rachis_sides,
        trunk_rings,
        trunk_sides,
        pinna_w_ratio,
        pinna_mode,
    ) = _PALM_LOD[lod]

    # #949: a low, wide palm is a dwarf/clumping form: no tall bare trunk, fronds rise
    # almost from the ground.
    dwarf = height_cm <= 160.0 or radius_cm * 2.0 >= height_cm * 1.5
    if dwarf:
        trunk_rings = 4 if lod == LOD0 else (3 if lod == LOD1 else 2)
        if lod == LOD0:
            n_main += 4
        elif lod == LOD1:
            n_main += 2

    # Slender palm trunk: 20-24 cm base radius on a 25-30 m date palm, tapering to ~63%
    # at the crown; custom trunk_base_ratio overrides scale it proportionally.
    ratio_scale = max(float(traits.branching.trunk_base_ratio), 1e-6) / 0.028
    base_r = min(max(height_cm * 0.0086, radius_cm * 0.044, 1.5), 21.5) * ratio_scale
    trunk_top_r = base_r * 0.63

    # Crown boot vertical span: 0.08-0.11 x height (~2.2-2.9 m on tested 25-30.5 m date
    # palms, capped at 0.52 x radius for narrow palms like the Mexican Fan Palm).
    if dwarf:
        boot_h = max(height_cm * 0.12, trunk_top_r * 1.6, 3.0)
        boot_z0 = max(height_cm * 0.03, 1.0)
    else:
        boot_h = min(max(height_cm * 0.095, trunk_top_r * 3.0, 10.0), min(300.0, radius_cm * 0.52))
        if abs(float(traits.crown.trunk_share) - _PALM_DEFAULT_TRUNK_SHARE) > 1e-6:
            # Custom saved trunk_share: honour it directly before fitting (clamped to 0.35-0.92 H)
            # and size boot_h to fill the requested crown head so narrow palms also move visibly.
            share = min(max(float(traits.crown.trunk_share), 0.35), 0.92)
            boot_z0 = height_cm * share
            head_room = max(height_cm - boot_z0, trunk_top_r * 3.0)
            boot_h = min(max(boot_h, head_room - radius_cm * 0.62), head_room * 0.72)
        else:
            # Bundled default (0.62): place trunk top around 0.70-0.75 x height on 25-30 m
            # date palms so the crown covers the top 25-30% plus a deep hanging skirt.
            est_crown_above_boot = boot_h + radius_cm * 0.62
            min_boot_z = height_cm * 0.66
            boot_z0 = min(max(height_cm - est_crown_above_boot, min_boot_z), height_cm * 0.90)
            boot_z0 *= float(rng.uniform(0.985, 1.015))

    t_steps = np.linspace(0.0, 1.0, trunk_rings + 1)
    # Slight root flare at very base, tapering smoothly to ~63% at the crown boot
    flare = 0.05 * np.exp(-t_steps * 10.0)
    ring_r = base_r * (1.0 + flare - 0.37 * (t_steps**0.85))
    top_r = float(ring_r[-1])

    # Build the crown first around (0, 0, boot_z0), then recenter it horizontally to
    # exact (0, 0) so fit_forged_parts' 18%-height collar has zero horizontal shift to
    # correct and never introduces a basal kink on any seed or LOD.
    base_az = float(rng.uniform(0.0, 2.0 * math.pi))
    dom_az = float(rng.uniform(0.0, 2.0 * math.pi))

    # Visible olive-green rachis colour derived from the species foliage palette
    rachis_color = palette_leaf_colors(
        traits.palette, traits.sprite, np.array([0.62]), np.array([0.42]), rng
    )[0].copy()
    rachis_color[:3] = np.clip(rachis_color[:3] * np.array([0.84, 0.82, 0.68]), 0.032, 0.90)

    # Tier split along the crown boot: old/skirt -> middle/widest -> young/dome -> spears
    n_old = max(4, round(n_main * 0.31))
    n_mid = max(5, round(n_main * 0.40))
    n_young = max(3, n_main - n_old - n_mid)

    # Pre-build frond parameter list in spiral order from bottom to top of the crown boot
    # (tier_id, z_frac, elev0, bend, power, arc_len, petiole_start, pinnae_n, segs)
    frond_specs: list[tuple[int, float, float, float, float, float, float, int, int]] = []
    if dwarf:
        for i in range(n_old):
            zf = 0.04 + 0.22 * (i / max(n_old - 1, 1))
            frond_specs.append((
                0, zf,
                float(rng.uniform(0.42, 0.68)),
                float(rng.uniform(0.55, 0.82)),
                1.25,
                radius_cm * float(rng.uniform(0.92, 1.06)),
                0.13,
                pinnae_per_side,
                rachis_segs,
            ))
        for i in range(n_mid):
            zf = 0.30 + 0.30 * (i / max(n_mid - 1, 1))
            frond_specs.append((
                1, zf,
                float(rng.uniform(0.74, 1.02)),
                float(rng.uniform(0.45, 0.70)),
                1.25,
                radius_cm * float(rng.uniform(1.02, 1.16)),
                0.14,
                pinnae_per_side,
                rachis_segs,
            ))
        for i in range(n_young):
            zf = 0.64 + 0.22 * (i / max(n_young - 1, 1))
            frond_specs.append((
                2, zf,
                float(rng.uniform(1.04, 1.26)),
                float(rng.uniform(0.24, 0.46)),
                1.20,
                radius_cm * float(rng.uniform(0.82, 0.96)),
                0.12,
                max(5, int(pinnae_per_side * 0.88)),
                rachis_segs,
            ))
    else:
        # Keep wide mid-height palms (e.g. Windmill 480x160, r/h=0.33) with a clear bare
        # trunk (>0.45H) while full-height Date Palms (r/h<=0.28) get the full hanging skirt.
        skirt_scale = min(1.0, 0.28 / max(radius_cm / max(height_cm, 1.0), 1e-4))
        for i in range(n_old):
            zf = 0.00 + 0.25 * (i / max(n_old - 1, 1))
            frond_specs.append((
                0, zf,
                float(rng.uniform(-0.10, 0.15)) + 0.22 * (1.0 - skirt_scale),
                float(rng.uniform(1.50, 1.80)) * (0.72 + 0.28 * skirt_scale),
                1.22,
                radius_cm * float(rng.uniform(1.00, 1.15)),
                0.13,
                pinnae_per_side,
                rachis_segs,
            ))
        for i in range(n_mid):
            zf = 0.30 + 0.32 * (i / max(n_mid - 1, 1))
            frond_specs.append((
                1, zf,
                float(rng.uniform(0.32, 0.66)),
                float(rng.uniform(0.98, 1.28)),
                1.26,
                radius_cm * float(rng.uniform(1.05, 1.20)),
                0.14,
                pinnae_per_side,
                rachis_segs,
            ))
        for i in range(n_young):
            zf = 0.64 + 0.22 * (i / max(n_young - 1, 1))
            frond_specs.append((
                2, zf,
                float(rng.uniform(0.74, 1.16)),
                float(rng.uniform(0.44, 0.76)),
                1.24,
                radius_cm * float(rng.uniform(0.85, 1.00)),
                0.12,
                max(6, int(pinnae_per_side * 0.90)),
                rachis_segs,
            ))

    spear_pinnae = max(5, int(pinnae_per_side * 0.55))
    spear_segs = max(2, rachis_segs - 2)
    for k in range(n_spear):
        zf = 0.85 + 0.15 * (k / max(n_spear - 1, 1))
        frond_specs.append((
            3, zf,
            float(rng.uniform(1.30, 1.50)),
            float(rng.uniform(0.10, 0.30)),
            1.20,
            radius_cm * float(rng.uniform(0.50, 0.65)),
            0.07,
            spear_pinnae,
            spear_segs,
        ))

    frond_parts: list[RawGeo] = []
    pinna_bases_list: list[np.ndarray] = []
    pinna_dirs_list: list[np.ndarray] = []
    pinna_ups_list: list[np.ndarray] = []
    pinna_tan_list: list[np.ndarray] = []
    pinna_len_list: list[np.ndarray] = []
    pinna_wid_list: list[np.ndarray] = []
    pinna_hf_list: list[np.ndarray] = []
    pinna_df_list: list[np.ndarray] = []
    pinna_root_n_list: list[np.ndarray] = []

    max_pinna_len = max(radius_cm * _PALM_PINNA_REACH, 3.0)
    rachis_r0_base = max(base_r * 0.20, radius_cm * 0.0072, 1.3)
    boot_belly_r = top_r * 1.46
    asym_amp = 0.025 if lod == 2 else 0.050

    for idx, (tier_id, zf, elev0, bend, power, arc_len, s_start, f_pinnae, f_segs) in enumerate(
        frond_specs
    ):
        f_az = base_az + idx * _PALM_GOLDEN_ANGLE + float(rng.uniform(-0.10, 0.10))
        # Seed-specific gentle crown asymmetry
        asym = 1.0 + (asym_amp if tier_id < 3 else 0.03) * math.cos(f_az - dom_az)
        arc_len *= asym
        f_twist = float(rng.uniform(-0.20, 0.20)) * (0.5 if tier_id == 3 else 1.0)

        attach_z = boot_z0 + zf * boot_h
        # Socket each petiole firmly inside the crown boot's outer envelope
        attach_r = boot_belly_r * (0.72 if tier_id < 2 else (0.52 if tier_id == 2 else 0.25))
        attach = np.array(
            [math.cos(f_az) * attach_r, math.sin(f_az) * attach_r, attach_z],
            dtype=np.float64,
        )

        pts, az_nodes = _trace_palm_rachis(
            attach, f_az, f_twist, elev0, bend, power, arc_len, f_segs
        )
        # Keep every frond above raw ground (including wide palms with a low custom trunk_share)
        min_frond_z = max(boot_z0 * 0.5, 2.0) if dwarf else 2.0
        pts[:, 2] = np.maximum(pts[:, 2], min_frond_z)

        # Stout petiole tapering smoothly along the rachis so the green spine stays visible
        r0_f = rachis_r0_base * (0.78 if tier_id == 3 else 1.0)
        s_nodes = np.linspace(0.0, 1.0, f_segs + 1)
        node_r = r0_f * (1.0 - 0.80 * (s_nodes**0.85))
        node_r = np.maximum(node_r, 0.35)

        seg_axis = pts[1:] - pts[:-1]
        seg_len = np.linalg.norm(seg_axis, axis=1)
        seg_keep = seg_len > 1e-5
        seg_tan = normalize_vec(seg_axis)
        seg_az = 0.5 * (az_nodes[:-1] + az_nodes[1:])
        seg_side = np.column_stack([-np.sin(seg_az), np.cos(seg_az), np.zeros(f_segs)])
        seg_up = normalize_vec(np.cross(seg_tan, seg_side))
        # Shared dorsal normal per rachis node: adjacent segment rings share the exact joint
        # flutter direction under foliage.vert, while uniform per-ring normals prevent ~1 Hz
        # radial tube inflation/inversion blinking.
        node_up = np.empty((f_segs + 1, 3), dtype=np.float64)
        node_up[0] = seg_up[0]
        node_up[-1] = seg_up[-1]
        if f_segs > 1:
            node_up[1:-1] = normalize_vec(seg_up[:-1] + seg_up[1:])

        rachis_geo = frustum_tubes(
            pts[:-1],
            pts[1:],
            node_r[:-1],
            node_r[1:],
            sides=rachis_sides,
            color_rgba=(
                float(rachis_color[0]),
                float(rachis_color[1]),
                float(rachis_color[2]),
                1.0,
            ),
        )
        if rachis_geo.vertex_count > 0:
            r_s = max(int(rachis_sides), 3)
            m_kept = int(seg_keep.sum())
            n0 = np.broadcast_to(node_up[:-1][seg_keep][:, None, :], (m_kept, r_s, 3))
            n1 = np.broadcast_to(node_up[1:][seg_keep][:, None, :], (m_kept, r_s, 3))
            rachis_geo.nrm = np.concatenate([n0, n1], axis=1).reshape(-1, 3).astype(np.float32)
            rachis_geo.uv[:, 1] = 0.0
            frond_parts.append(rachis_geo)

        # Vectorised pinnae along s in [s_start, 0.96] (bare petiole over the first ~20-23%)
        s_end = 0.96
        sp = np.linspace(s_start, s_end, f_pinnae)
        u_param = (sp - s_start) / max(s_end - s_start, 1e-6)
        # Asymmetric feather envelope peaking around s = 0.50-0.55
        bell = (np.clip(u_param, 1e-4, 1.0) ** 0.55) * (np.clip(1.0 - u_param, 1e-4, 1.0) ** 0.72)
        bell_max = max(float(bell.max()), 1e-6)
        taper = 0.20 + 0.80 * (bell / bell_max)
        # Taper tip sharply on the last pair
        taper[-1] = min(taper[-1], 0.24)

        tier_pinna_scale = 0.78 if tier_id == 3 else (0.94 if tier_id == 0 else 1.0)
        lengths = max_pinna_len * tier_pinna_scale * taper * rng.uniform(0.94, 1.05, size=f_pinnae)
        widths = np.maximum(lengths * pinna_w_ratio, 1.1)

        # Sample bases directly on the emitted rachis chords (no floating pinnae at LOD2)
        pos_f = np.clip(sp, 1e-6, 1.0) * f_segs
        seg_idx = np.minimum(pos_f.astype(int), f_segs - 1)
        seg_frac = (pos_f - seg_idx)[:, None]
        p_on_rachis = pts[seg_idx] * (1.0 - seg_frac) + pts[seg_idx + 1] * seg_frac
        local_r = (node_r[seg_idx] * (1.0 - seg_frac[:, 0]) + node_r[seg_idx + 1] * seg_frac[:, 0])
        tangents = normalize_vec(pts[seg_idx + 1] - pts[seg_idx])

        az_p = az_nodes[seg_idx] * (1.0 - seg_frac[:, 0]) + az_nodes[seg_idx + 1] * seg_frac[:, 0]
        side_v = np.column_stack([-np.sin(az_p), np.cos(az_p), np.zeros(f_pinnae)])
        # Local dorsal-up for blade orientation/lift; pinna root flutter normals interpolate the
        # exact same rachis node normals used by the tube rings so twisted fronds stay locked.
        frond_up = normalize_vec(np.cross(tangents, side_v))
        root_up = normalize_vec(
            node_up[seg_idx] * (1.0 - seg_frac) + node_up[seg_idx + 1] * seg_frac
        )

        root_offset = np.maximum(local_r * 0.45, 0.08)[:, None]

        # Broader outward spread (0.78-0.85) and moderate forward sweep (0.55-0.65) so
        # neighbouring fronds overlap into a lush crown mass while keeping the rachis visible.
        fwd_w = 0.60 if tier_id < 3 else 0.72
        out_w = 0.82 if tier_id < 3 else 0.62
        up_w = 0.30 if tier_id < 3 else 0.28

        # Tier-aware height & radial shading so inner/lower hanging skirt sits in richer shade
        # and upper/outer fronds catch sunlight cleanly.
        tier_hf_bias = {0: -0.24, 1: -0.02, 2: 0.14, 3: 0.24}[tier_id]
        raw_hf = np.clip((p_on_rachis[:, 2] - boot_z0) / max(radius_cm, 1.0) * 0.40 + 0.50 + tier_hf_bias, 0.04, 1.0)
        raw_df = np.clip(
            np.hypot(p_on_rachis[:, 0], p_on_rachis[:, 1]) / max(radius_cm, 1.0),
            0.0,
            1.0,
        )

        for sign in (-1.0, 1.0):
            raw_dir = (
                tangents * fwd_w
                + side_v * (sign * out_w)
                + frond_up * up_w
                + rng.normal(0.0, 0.032, size=(f_pinnae, 3))
            )
            dirs = normalize_vec(raw_dir)
            pinna_bases_list.append(p_on_rachis + side_v * (sign * root_offset))
            pinna_dirs_list.append(dirs)
            pinna_ups_list.append(frond_up)
            pinna_tan_list.append(tangents)
            pinna_len_list.append(lengths)
            pinna_wid_list.append(widths)
            pinna_hf_list.append(raw_hf)
            pinna_df_list.append(raw_df)
            pinna_root_n_list.append(root_up)

    all_bases = np.concatenate(pinna_bases_list, axis=0)
    all_dirs = np.concatenate(pinna_dirs_list, axis=0)
    all_ups = np.concatenate(pinna_ups_list, axis=0)
    all_tan = np.concatenate(pinna_tan_list, axis=0)
    all_len = np.concatenate(pinna_len_list, axis=0)
    all_wid = np.concatenate(pinna_wid_list, axis=0)
    all_hf = np.clip(np.concatenate(pinna_hf_list, axis=0), 0.0, 1.0)
    all_df = np.clip(np.concatenate(pinna_df_list, axis=0), 0.0, 1.0)
    pinna_colors = palette_leaf_colors(traits.palette, traits.sprite, all_hf, all_df, rng)
    all_root_n = np.concatenate(pinna_root_n_list, axis=0)

    frond_parts.append(
        _pinnae_geo(
            all_bases,
            all_dirs,
            all_ups,
            all_tan,
            all_len,
            all_wid,
            pinna_colors,
            all_root_n,
            mode=pinna_mode,
        )
    )
    # Interior dark-olive radiating tuft for LOD2 to fill far-distance gaps inside the fronds
    core_blades = _PALM_CORE_BLADES[lod]
    if core_blades > 0:
        frond_parts.append(
            _palm_crown_core_geo(
                boot_z0,
                boot_h,
                radius_cm,
                top_r,
                n_blades=core_blades,
                traits=traits,
                base_az=base_az,
                rng=rng,
            )
        )
    elif lod == LOD1:
        # Advance the shared generator exactly as the removed tuft did, so the wood is unchanged.
        _palm_crown_core_geo(
            boot_z0,
            boot_h,
            radius_cm,
            top_r,
            n_blades=_REMOVED_LOD1_CORE_BLADES,
            traits=traits,
            base_az=base_az,
            rng=rng,
        )
    foliage = concat_geo([part for part in frond_parts if part.vertex_count > 0])
    if foliage.vertex_count > 0:
        # Keep every frond/pinna vertex above raw ground so fit_forged_parts never lifts the trunk off z = 0.
        foliage.pos[:, 2] = np.maximum(foliage.pos[:, 2], 1.0)

    # Recentre crown horizontally so fit_forged_parts sees cx == 0, cy == 0 and leaves the
    # trunk's smooth curve completely untouched (no 18%-height basal kink at any LOD).
    fcx = 0.5 * (float(foliage.pos[:, 0].min()) + float(foliage.pos[:, 0].max()))
    fcy = 0.5 * (float(foliage.pos[:, 1].min()) + float(foliage.pos[:, 1].max()))
    foliage.pos[:, 0] -= np.float32(fcx)
    foliage.pos[:, 1] -= np.float32(fcy)

    # Gentle, kink-free trunk curve (<= 2% of height) connecting (0, 0, 0) smoothly to the
    # recentred crown boot at (-fcx, -fcy, boot_z0), with a subtle mid-shaft organic bow.
    crown_origin = np.array([-fcx, -fcy, boot_z0], dtype=np.float64)
    bow_az = float(rng.uniform(0.0, 2.0 * math.pi))
    bow_mag = 0.0 if dwarf else min(height_cm * float(rng.uniform(0.003, 0.009)), radius_cm * 0.04)
    tx = crown_origin[0] * (t_steps**1.25) + math.cos(bow_az) * (bow_mag * np.sin(math.pi * t_steps))
    ty = crown_origin[1] * (t_steps**1.25) + math.sin(bow_az) * (bow_mag * np.sin(math.pi * t_steps))
    tz = t_steps * boot_z0
    trunk_pts = np.column_stack([tx, ty, tz])

    bark_rgba = bark_linear_rgba(traits.branching)
    trunk_geo = _palm_trunk_geo(
        trunk_pts,
        ring_r,
        sides=trunk_sides,
        stepped=(not dwarf and lod != 2),
        bark_rgba=bark_rgba,
        rng=rng,
    )
    n_wedges = 0 if (lod == 2 or dwarf) else (14 if lod == LOD0 else 8)
    boot_geo = _palm_crown_boot_geo(
        crown_origin,
        top_r,
        boot_h,
        sides=trunk_sides,
        n_wedges=n_wedges,
        bark_shade=traits.branching.bark_shade,
        base_az=base_az,
        rng=rng,
    )
    wood = concat_geo([trunk_geo, boot_geo])

    accent_geo = accents if accents is not None else empty_geo()
    return fit_forged_parts(
        wood, foliage, accent_geo, height_cm, radius_cm, structural_height=traits.deciduous
    )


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
