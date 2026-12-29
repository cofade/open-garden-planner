"""Seamless rotation-minimising limb tubes and frustum primitives for Plant Forge
(Phase 17 L3.1, #387; trunk form, fork collars and bark #1234).

``limb_tubes`` traces continuation chains from the skeleton and sweeps a closed
``sides``-gon cross-section along each chain using parallel transport, so consecutive
branch segments share a single vertex ring at every joint without seams or twist.
The detailed LOD0/LOD1 path adds a restrained asymmetric root flare, substantial fork
collars, sparse extra rings from the spare budget (#1232) and stable circumferential
bark variation.  LOD2 keeps the original coarse outline byte-for-byte.

Qt-free: standard library + NumPy only.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

from .foliage import RawGeo, concat_geo, empty_geo, normalize_vec
from .lod import LOD0, LOD2
from .skeleton import FINE_TWIG_ORDER, Skeleton

#: #1234 birch sunlight guard: linear RGB cap on every wood vertex (the pale bark
#: otherwise clips white under noon and 10-degree raking light) and a smooth lower
#: order-zero trunk multiplier easing from the floor to 1.0 across the given height
#: shares. Rechecked across seeds/sizes by ``test_plant_forge_wood_form.py``.
_BIRCH_LINEAR_CAP = 0.47
_BIRCH_TRUNK_FADE_FLOOR = 0.60
_BIRCH_FADE_START = 0.45
_BIRCH_FADE_END = 0.60


def _initial_frame(tangent: Sequence[float]) -> tuple[float, float, float, float, float, float]:
    """Return scalar orthonormal ``(ux, uy, uz, vx, vy, vz)`` frame for ``tangent``."""
    tx, ty, tz = float(tangent[0]), float(tangent[1]), float(tangent[2])
    if abs(tx) > 0.85:
        rx, ry, rz = 0.0, 1.0, 0.0
    else:
        rx, ry, rz = 1.0, 0.0, 0.0
    ux = ty * rz - tz * ry
    uy = tz * rx - tx * rz
    uz = tx * ry - ty * rx
    un = math.sqrt(ux * ux + uy * uy + uz * uz)
    if un < 1e-12:
        un = 1e-12
    ux, uy, uz = ux / un, uy / un, uz / un
    vx = ty * uz - tz * uy
    vy = tz * ux - tx * uz
    vz = tx * uy - ty * ux
    vn = math.sqrt(vx * vx + vy * vy + vz * vz)
    if vn < 1e-12:
        vn = 1e-12
    return ux, uy, uz, vx / vn, vy / vn, vz / vn


def _transport_frame(
    u: np.ndarray,
    v: np.ndarray,
    t_prev: np.ndarray,
    t_next: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Parallel-transport ``(u, v)`` from ``t_prev`` to ``t_next`` (twist-free)."""
    axis = np.cross(t_prev, t_next)
    sin_a = float(np.linalg.norm(axis))
    cos_a = float(np.clip(np.dot(t_prev, t_next), -1.0, 1.0))
    if sin_a < 1e-7:
        if cos_a < 0.0:
            return -u, -v
        return u, v
    axis /= sin_a
    u_new = u * cos_a + np.cross(axis, u) * sin_a + axis * float(np.dot(axis, u)) * (1.0 - cos_a)
    u_new -= t_next * float(np.dot(u_new, t_next))
    u_new /= max(float(np.linalg.norm(u_new)), 1e-12)
    v_new = np.cross(t_next, u_new)
    v_new /= max(float(np.linalg.norm(v_new)), 1e-12)
    return u_new, v_new


def _transport_frames_all(
    tan_rows: Sequence[Sequence[float]],
    chain_ranges: Sequence[tuple[int, int]],
) -> tuple[np.ndarray, np.ndarray]:
    """Parallel-transport frames along every chain of ring tangents (twist-free).

    Scalar loop over the handful of rings per chain; avoids thousands of tiny
    ``np.cross`` dispatches on the hot LOD0 wood path (#1234).  Rows are converted
    to Python floats once so each ring step stays plain scalar arithmetic, and one
    pair of row lists is converted back to arrays once for all chains.
    """
    u_rows: list[tuple[float, float, float]] = []
    v_rows: list[tuple[float, float, float]] = []
    u_append = u_rows.append
    v_append = v_rows.append
    for start, count in chain_ranges:
        ux, uy, uz, vx, vy, vz = _initial_frame(tan_rows[start])
        u_append((ux, uy, uz))
        v_append((vx, vy, vz))
        tx, ty, tz = tan_rows[start]
        for offset in range(1, count):
            nx, ny, nz = tan_rows[start + offset]
            ax = ty * nz - tz * ny
            ay = tz * nx - tx * nz
            az = tx * ny - ty * nx
            sin_a = math.sqrt(ax * ax + ay * ay + az * az)
            cos_a = tx * nx + ty * ny + tz * nz
            if cos_a < -1.0:
                cos_a = -1.0
            elif cos_a > 1.0:
                cos_a = 1.0
            if sin_a < 1e-7:
                if cos_a < 0.0:
                    ux, uy, uz = -ux, -uy, -uz
                    vx, vy, vz = -vx, -vy, -vz
            else:
                dot_au = ax * ux + ay * uy + az * uz
                k = (1.0 - cos_a) / (sin_a * sin_a)
                nux = ux * cos_a + (ay * uz - az * uy) + ax * dot_au * k
                nuy = uy * cos_a + (az * ux - ax * uz) + ay * dot_au * k
                nuz = uz * cos_a + (ax * uy - ay * ux) + az * dot_au * k
                dot_n = nux * nx + nuy * ny + nuz * nz
                nux -= nx * dot_n
                nuy -= ny * dot_n
                nuz -= nz * dot_n
                un = math.sqrt(nux * nux + nuy * nuy + nuz * nuz)
                if un < 1e-12:
                    un = 1e-12
                nux /= un
                nuy /= un
                nuz /= un
                vx = ny * nuz - nz * nuy
                vy = nz * nux - nx * nuz
                vz = nx * nuy - ny * nux
                vn = math.sqrt(vx * vx + vy * vy + vz * vz)
                if vn < 1e-12:
                    vn = 1e-12
                vx /= vn
                vy /= vn
                vz /= vn
                ux, uy, uz = nux, nuy, nuz
            u_append((ux, uy, uz))
            v_append((vx, vy, vz))
            tx, ty, tz = nx, ny, nz
    return (
        np.asarray(u_rows, dtype=np.float64),
        np.asarray(v_rows, dtype=np.float64),
    )


def _fine_twig_tubes(
    skeleton: Skeleton,
    macro_end: int,
    *,
    sides: int,
    color_rgba: tuple[float, float, float, float],
    bark_style: str = "generic",
) -> RawGeo:
    """Frustum tubes for the second-pass fine twigs appended after ``macro_end``."""
    n_nodes = len(skeleton.positions)
    if macro_end >= n_nodes:
        return empty_geo()
    chains: list[list[int]] = []
    for start in range(macro_end, n_nodes):
        p = int(skeleton.parents[start])
        if p >= macro_end and int(skeleton.continuation[p]) == start:
            continue
        chain = [p, start] if p >= 0 else [start]
        cur = start
        while True:
            nxt = int(skeleton.continuation[cur])
            if nxt < macro_end or nxt < 0 or nxt in chain:
                break
            chain.append(nxt)
            cur = nxt
        if len(chain) >= 2:
            chains.append(chain)
    if not chains:
        return empty_geo()
    p0_list: list[np.ndarray] = []
    p1_list: list[np.ndarray] = []
    r0_list: list[float] = []
    r1_list: list[float] = []
    for chain in chains:
        for a, b in zip(chain[:-1], chain[1:], strict=True):
            p0_list.append(skeleton.positions[a])
            p1_list.append(skeleton.positions[b])
            r0_list.append(float(skeleton.radii[a]))
            r1_list.append(float(skeleton.radii[b]))
    geo = frustum_tubes(
        np.asarray(p0_list, dtype=np.float64),
        np.asarray(p1_list, dtype=np.float64),
        np.asarray(r0_list, dtype=np.float64),
        np.asarray(r1_list, dtype=np.float64),
        sides=sides,
        color_rgba=color_rgba,
    )
    if geo.vertex_count == 0:
        return geo
    z_max = max(float(skeleton.positions[:, 2].max()), 1.0)
    z_frac = np.clip(geo.pos[:, 2].astype(np.float64) / z_max, 0.0, 1.0)
    ord_frac = min(FINE_TWIG_ORDER / 4.0, 1.0)
    shade = (0.84 + 0.16 * z_frac) * (0.86 + 0.14 * ord_frac)
    base_col = np.asarray(color_rgba, dtype=np.float32)
    geo.col = geo.col.copy()
    rgb = np.clip(
        base_col[None, :3].astype(np.float64) * shade[:, None], 0.0, 1.0
    )
    if bark_style == "birch":
        rgb = np.minimum(rgb, _BIRCH_LINEAR_CAP)
    geo.col[:, :3] = rgb.astype(np.float32)
    geo.col[:, 3] = base_col[3]
    return geo


def _legacy_macro_tubes(
    skeleton: Skeleton,
    *,
    sides: int,
    color_rgba: tuple[float, float, float, float],
) -> RawGeo:
    """Original constant-ring tube sweep, retained for the untouched LOD2 outline."""
    n_nodes = len(skeleton.positions)
    if n_nodes < 2:
        return empty_geo()
    s = max(int(sides), 3)
    angles = np.linspace(0.0, 2.0 * math.pi, s, endpoint=False, dtype=np.float64)
    cos_a = np.cos(angles)[:, None]
    sin_a = np.sin(angles)[:, None]

    visited_as_child = np.zeros(n_nodes, dtype=bool)
    visited_as_child[0] = True
    chains: list[tuple[list[int], bool]] = []
    for start in range(n_nodes):
        if start > 0 and visited_as_child[start]:
            continue
        p = int(skeleton.parents[start])
        chain = [p, start] if p >= 0 else [start]
        if start > 0:
            visited_as_child[start] = True
        cur = start
        while True:
            nxt = int(skeleton.continuation[cur])
            if nxt < 0 or visited_as_child[nxt]:
                break
            visited_as_child[nxt] = True
            chain.append(nxt)
            cur = nxt
        if len(chain) >= 2:
            chains.append((chain, start > 0))
    if not chains:
        return empty_geo()

    total_rings = sum(len(c) for c, _side in chains)
    total_segs = sum(len(c) - 1 for c, _side in chains)
    tri = np.zeros((total_segs * s * 2, 3), dtype=np.uint32)
    base_col = np.asarray(color_rgba, dtype=np.float32)
    z_max = max(float(skeleton.positions[:, 2].max()), 1.0)
    ring_idx = np.arange(s, dtype=np.uint32)
    next_ring_idx = (ring_idx + 1) % s
    v_cursor = 0
    t_cursor = 0
    ring_node_indices: list[int] = []
    ring_radii_list: list[np.ndarray] = []
    ring_tangents_list: list[np.ndarray] = []
    ring_refs_list: list[np.ndarray] = []

    for chain, is_side in chains:
        m = len(chain)
        ring_node_indices.extend(chain)
        chain_radii = skeleton.radii[chain].astype(np.float64).copy()
        if is_side:
            chain_radii[0] = min(
                float(chain_radii[0]), float(skeleton.radii[chain[1]]) * 1.15
            )
        ring_radii_list.append(chain_radii)
        chain_pts = skeleton.positions[chain]
        seg_vecs = chain_pts[1:] - chain_pts[:-1]
        seg_tangents = normalize_vec(seg_vecs)
        tangents = np.empty((m, 3), dtype=np.float64)
        tangents[0] = seg_tangents[0]
        tangents[-1] = seg_tangents[-1]
        if m > 2:
            tangents[1:-1] = normalize_vec(seg_tangents[:-1] + seg_tangents[1:])
        ring_tangents_list.append(tangents)
        max_abs_x = float(np.abs(tangents[:, 0]).max())
        max_abs_y = float(np.abs(tangents[:, 1]).max())
        ref = np.array(
            [0.0, 1.0, 0.0] if max_abs_x > max_abs_y else [1.0, 0.0, 0.0],
            dtype=np.float64,
        )
        ring_refs_list.append(np.broadcast_to(ref[None, :], (m, 3)))
        for k in range(m - 1):
            b0 = np.uint32(v_cursor + k * s)
            b1 = np.uint32(v_cursor + (k + 1) * s)
            t0 = slice(t_cursor, t_cursor + s)
            t1 = slice(t_cursor + s, t_cursor + 2 * s)
            tri[t0, 0] = b0 + ring_idx
            tri[t0, 1] = b0 + next_ring_idx
            tri[t0, 2] = b1 + next_ring_idx
            tri[t1, 0] = b0 + ring_idx
            tri[t1, 1] = b1 + next_ring_idx
            tri[t1, 2] = b1 + ring_idx
            t_cursor += 2 * s
        v_cursor += m * s

    node_idx_arr = np.asarray(ring_node_indices, dtype=np.int32)
    all_tangents = np.concatenate(ring_tangents_list, axis=0)
    all_refs = np.concatenate(ring_refs_list, axis=0)
    u_all = normalize_vec(np.cross(all_tangents, all_refs))
    v_all = normalize_vec(np.cross(all_tangents, u_all))
    radial_all = cos_a[None, :, :] * u_all[:, None, :] + sin_a[None, :, :] * v_all[:, None, :]
    centers_all = skeleton.positions[node_idx_arr]
    radii_all = np.concatenate(ring_radii_list, axis=0)
    orders_all = skeleton.order[node_idx_arr]
    pos = (centers_all[:, None, :] + radii_all[:, None, None] * radial_all).reshape(-1, 3).astype(np.float32)
    nrm = radial_all.reshape(-1, 3).astype(np.float32)
    z_frac = np.clip(centers_all[:, 2] / z_max, 0.0, 1.0)
    ord_frac = np.minimum(orders_all.astype(np.float64) / 4.0, 1.0)
    shade = ((0.84 + 0.16 * z_frac) * (0.86 + 0.14 * ord_frac)).astype(np.float32)
    ring_cols = np.empty((total_rings, 4), dtype=np.float32)
    ring_cols[:, :3] = np.clip(base_col[None, :3] * shade[:, None], 0.0, 1.0)
    ring_cols[:, 3] = base_col[3]
    col = np.repeat(ring_cols, s, axis=0)
    sway = (z_frac * ord_frac * 0.45).astype(np.float32)
    uv = np.zeros((total_rings * s, 2), dtype=np.float32)
    uv[:, 0] = np.repeat(sway, s)
    return RawGeo(pos=pos, nrm=nrm, col=col, uv=uv, tri=tri)


def _face_cross(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Row-wise cross product without NumPy's general-axis dispatch overhead."""
    return np.stack(
        (
            a[:, 1] * b[:, 2] - a[:, 2] * b[:, 1],
            a[:, 2] * b[:, 0] - a[:, 0] * b[:, 2],
            a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0],
        ),
        axis=1,
    )


def _recompute_normals_from(
    p: np.ndarray, t: np.ndarray, fallback: np.ndarray
) -> np.ndarray:
    """Area-weighted vertex normals from prepared float64 positions / int64 triangles."""
    acc = np.zeros_like(p)
    if len(t):
        cross = _face_cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])
        flat = t.ravel()
        weights = np.repeat(cross, 3, axis=0)
        n_verts = len(p)
        for axis in range(3):
            acc[:, axis] = np.bincount(
                flat, weights=weights[:, axis], minlength=n_verts
            )
    length = np.sqrt(acc[:, 0] * acc[:, 0] + acc[:, 1] * acc[:, 1] + acc[:, 2] * acc[:, 2])
    good = length > 1e-12
    out = np.array(fallback, dtype=np.float64, copy=True)
    out[good] = acc[good] / length[good, None]
    norm = np.sqrt(out[:, 0] * out[:, 0] + out[:, 1] * out[:, 1] + out[:, 2] * out[:, 2])
    out = out / np.maximum(norm, 1e-9)[:, None]
    return out.astype(np.float32)


def _recompute_normals(pos: np.ndarray, tri: np.ndarray, fallback: np.ndarray) -> np.ndarray:
    """Area-weighted vertex normals from the final deformed triangles (#1234)."""
    p = np.asarray(pos, dtype=np.float64)
    t = np.asarray(tri, dtype=np.int64).reshape(-1, 3)
    return _recompute_normals_from(p, t, fallback)


def _chain_list(skeleton: Skeleton) -> list[tuple[list[int], bool]]:
    n_nodes = len(skeleton.positions)
    parents = skeleton.parents.tolist()
    cont = skeleton.continuation.tolist()
    visited = [False] * n_nodes
    visited[0] = True
    chains: list[tuple[list[int], bool]] = []
    for start in range(n_nodes):
        if start > 0 and visited[start]:
            continue
        p = parents[start]
        chain = [p, start] if p >= 0 else [start]
        if start > 0:
            visited[start] = True
        cur = start
        while True:
            nxt = cont[cur]
            if nxt < 0 or visited[nxt]:
                break
            visited[nxt] = True
            chain.append(nxt)
            cur = nxt
        if len(chain) >= 2:
            chains.append((chain, start > 0))
    return chains


def _detailed_limb_tubes(
    skeleton: Skeleton,
    *,
    sides: int,
    color_rgba: tuple[float, float, float, float],
    lod: int,
    bark_style: str,
    ring_budget_tris: int,
    angle_xy_scale: float = 1.0,
) -> RawGeo:
    """LOD0/LOD1 wood: root flare, fork collars, bark variation and budgeted rings.

    One batched pass builds every ring of every chain into flat arrays (#1234), so
    the per-chain Python overhead does not dominate the hot cold-forge path.
    ``angle_xy_scale`` multiplies the x/y direction components for the fork/bend
    turn-angle thresholds only: a tree built in its canonical layout frame and
    stretched to a measured spread must pass ``layout_radius / radius_cm`` so it
    selects the same collar/bend rings in every independent radius bucket (#1310).
    It is never tied to the crop/ring budget radius.
    """
    pos_nodes = np.asarray(skeleton.positions, dtype=np.float64)
    radii_nodes = np.asarray(skeleton.radii, dtype=np.float64)
    order_nodes = np.asarray(skeleton.order, dtype=np.int64)
    parent_nodes = np.asarray(skeleton.parents, dtype=np.int64)
    pos_rows = pos_nodes.tolist()
    radii_rows = radii_nodes.tolist()
    order_rows = order_nodes.tolist()
    parent_rows = parent_nodes.tolist()
    n_nodes = len(pos_nodes)
    if n_nodes < 2:
        return empty_geo()
    s = max(int(sides), 3)
    angles = np.linspace(0.0, 2.0 * math.pi, s, endpoint=False, dtype=np.float64)
    cos_a = np.cos(angles)
    sin_a = np.sin(angles)
    height_est = max(float(pos_nodes[:, 2].max()), 1.0)
    max_radius = max(float(radii_nodes.max()), 1e-6)
    lods0 = lod == LOD0

    chains = _chain_list(skeleton)
    if not chains:
        return empty_geo()
    chain_node_lookup: dict[int, tuple[int, int]] = {}
    for ci, (chain, _is_side) in enumerate(chains):
        for k, node in enumerate(chain):
            if node == chain[0] and k == 0:
                continue
            chain_node_lookup[node] = (ci, k)

    # --- substantial forks: parent-node bulge + child-root collar + candidate ring ---
    min_fork_radius = max(0.008 * height_est, 0.2)
    fork_nudges: dict[int, list[tuple[np.ndarray, float]]] = {}
    child_root_boost: dict[int, float] = {}
    fork_candidates: list[tuple[int, int, float]] = []
    for start in range(1, n_nodes):
        p = parent_rows[start]
        if p < 0 or order_rows[start] < 1 or order_rows[start] > 2:
            continue
        r_child = radii_rows[start]
        r_parent = radii_rows[p]
        if r_child < min_fork_radius or r_child < 0.22 * max(r_parent, 1e-9):
            continue
        px, py, pz = pos_rows[p]
        if parent_rows[p] >= 0:
            qx, qy, qz = pos_rows[parent_rows[p]]
            ix, iy, iz = px - qx, py - qy, pz - qz
        else:
            ix, iy, iz = 0.0, 0.0, 1.0
        inc_n = math.sqrt(ix * ix + iy * iy + iz * iz)
        sx, sy, sz = pos_rows[start]
        cx, cy, cz = sx - px, sy - py, sz - pz
        child_n = math.sqrt(cx * cx + cy * cy + cz * cz)
        if inc_n < 1e-9 or child_n < 1e-9:
            continue
        kix, kiy, kiz = ix * angle_xy_scale, iy * angle_xy_scale, iz
        kcx, kcy, kcz = cx * angle_xy_scale, cy * angle_xy_scale, cz
        k_in = math.sqrt(kix * kix + kiy * kiy + kiz * kiz)
        k_ch = math.sqrt(kcx * kcx + kcy * kcy + kcz * kcz)
        if k_in < 1e-9 or k_ch < 1e-9:
            continue
        ix /= inc_n
        iy /= inc_n
        iz /= inc_n
        cx /= child_n
        cy /= child_n
        cz /= child_n
        dot = (kix * kcx + kiy * kcy + kiz * kcz) / (k_in * k_ch)
        dot = -1.0 if dot < -1.0 else (1.0 if dot > 1.0 else dot)
        turn = math.degrees(math.acos(dot))
        if turn < 14.0:
            continue
        # Project the child axis perpendicular to the incoming parent axis.
        pd = ix * cx + iy * cy + iz * cz
        pxp, pyp, pzp = cx - pd * ix, cy - pd * iy, cz - pd * iz
        pn = math.sqrt(pxp * pxp + pyp * pyp + pzp * pzp)
        if pn < 1e-6:
            continue
        inv_pn = 1.0 / pn
        perp = np.array([pxp * inv_pn, pyp * inv_pn, pzp * inv_pn], dtype=np.float64)
        ratio = float(np.clip(r_child / max(r_parent, 1e-9), 0.0, 1.0))
        bulge_amp = (0.28 if lods0 else 0.12) * ratio * min(1.0, turn / 45.0)
        fork_nudges.setdefault(p, []).append((perp, float(bulge_amp)))
        child_root_boost[start] = 1.0 + (0.14 if lods0 else 0.06) * min(1.0, turn / 45.0)
        loc = chain_node_lookup.get(start)
        if loc is not None and loc[1] >= 1:
            fork_candidates.append((loc[0], loc[1] - 1, 0.34))
    # Keep fork collar extra rings in a stable, structural-importance order.
    fork_candidates = sorted(
        set(fork_candidates),
        key=lambda item: (-radii_rows[chains[item[0]][0][item[1] + 1]], item),
    )

    # --- minimal rings for the root span and substantial fork collars ---
    root_chain_idx: int | None = None
    for ci, (chain, is_side) in enumerate(chains):
        if not is_side and chain and chain[0] == 0:
            root_chain_idx = ci
            break
    allowed_rings = max(0, int(ring_budget_tris)) // max(2 * s, 1) if lods0 else 0
    extra_by_chain: list[dict[int, list[tuple[float, str]]]] = [{} for _ in chains]
    used_rings = 0
    if allowed_rings > 0 and root_chain_idx is not None:
        chain_len = len(chains[root_chain_idx][0])
        if chain_len >= 2:
            for t in (0.24, 0.54):
                if used_rings < allowed_rings:
                    extra_by_chain[root_chain_idx].setdefault(0, []).append((t, "root"))
                    used_rings += 1
    for ci, seg_i, t in fork_candidates:
        if used_rings >= allowed_rings:
            break
        extra_by_chain[ci].setdefault(seg_i, []).append((t, "collar"))
        used_rings += 1

    # --- flatten all chain rings into scalar columns, then vectorise the geometry ---
    entry_cent: list[Sequence[float]] = []
    entry_tan: list[Sequence[float]] = []
    entry_raw_r: list[float] = []
    entry_dist: list[float] = []
    entry_order: list[int] = []
    entry_chain: list[int] = []
    entry_root_dist: list[float] = []
    entry_is_side: list[bool] = []
    nudge_entries: list[tuple[int, list[tuple[np.ndarray, float]]]] = []
    chain_ranges: list[tuple[int, int]] = []
    ring_cursor = 0
    root_first_ring = -1
    chain_nudges: list[dict[int, list[tuple[np.ndarray, float]]]] = []
    for chain, _is_side in chains:
        found: dict[int, list[tuple[np.ndarray, float]]] = {}
        if fork_nudges:
            for k, node in enumerate(chain):
                nudges = fork_nudges.get(node)
                if nudges:
                    found[k] = nudges
        chain_nudges.append(found)

    chain_lengths = [len(chain) for chain, _side in chains]
    chain_offsets = np.zeros(len(chains) + 1, dtype=np.int64)
    np.cumsum(chain_lengths, out=chain_offsets[1:])
    total_base_rings = int(chain_offsets[-1])
    flat_idx = np.asarray(
        [node for chain, _side in chains for node in chain], dtype=np.int64
    )
    all_pts = pos_nodes[flat_idx]
    orig_all = radii_nodes[flat_idx]
    all_radii = orig_all.copy()
    all_orders = order_nodes[flat_idx]
    for ci, (chain, is_side) in enumerate(chains):
        if is_side:
            s0 = int(chain_offsets[ci])
            child = chain[1]
            base_root = min(float(all_radii[s0]), float(radii_rows[child]) * 1.15)
            all_radii[s0] = base_root * child_root_boost.get(child, 1.0)

    # Chain tangents and cumulative distances are identical arithmetic to the old
    # per-chain NumPy blocks, but one batched pass replaces ~20 tiny dispatches per
    # chain on the cold-forge path.
    has_next = np.ones(total_base_rings, dtype=bool)
    has_next[chain_offsets[1:] - 1] = False
    seg_from = np.flatnonzero(has_next)
    seg_to = seg_from + 1
    seg_vecs = all_pts[seg_to] - all_pts[seg_from]
    seg_len = np.sqrt(
        seg_vecs[:, 0] * seg_vecs[:, 0]
        + seg_vecs[:, 1] * seg_vecs[:, 1]
        + seg_vecs[:, 2] * seg_vecs[:, 2]
    )
    seg_safe = np.maximum(seg_len, 1e-9)
    seg_tan = seg_vecs / seg_safe[:, None]
    n_segs = len(seg_from)
    out_seg = np.full(total_base_rings, -1, dtype=np.int64)
    in_seg = np.full(total_base_rings, -1, dtype=np.int64)
    seg_ar = np.arange(n_segs, dtype=np.int64)
    out_seg[seg_from] = seg_ar
    in_seg[seg_to] = seg_ar
    tangents = np.empty((total_base_rings, 3), dtype=np.float64)
    first_mask = in_seg < 0
    last_mask = out_seg < 0
    tangents[first_mask] = seg_tan[out_seg[first_mask]]
    tangents[last_mask] = seg_tan[in_seg[last_mask]]
    interior = (in_seg >= 0) & (out_seg >= 0)
    if np.any(interior):
        mid = seg_tan[in_seg[interior]] + seg_tan[out_seg[interior]]
        mn = np.sqrt(
            mid[:, 0] * mid[:, 0]
            + mid[:, 1] * mid[:, 1]
            + mid[:, 2] * mid[:, 2]
        )
        tangents[interior] = mid / np.maximum(mn, 1e-9)[:, None]
    seg_len_rows = seg_len.tolist()
    cum_rows = [0.0] * total_base_rings
    seg_cursor = 0
    for ci, m in enumerate(chain_lengths):
        s0 = int(chain_offsets[ci])
        total = 0.0
        for k in range(m - 1):
            total += seg_len_rows[seg_cursor + k]
            cum_rows[s0 + k + 1] = total
        seg_cursor += m - 1
    pts_all_l = all_pts.tolist()
    tan_all_l = tangents.tolist()
    rad_all_l = all_radii.tolist()
    ord_all_l = all_orders.tolist()
    orig_all_l = orig_all.tolist()
    seg_tan_rows: list[list[float]] | None = None

    for ci, (chain, is_side) in enumerate(chains):
        m = len(chain)
        chain_start = ring_cursor
        s0 = int(chain_offsets[ci])
        seg_base = s0 - ci
        is_root_chain = root_chain_idx == ci
        if is_root_chain:
            root_first_ring = ring_cursor
        pts_l = pts_all_l[s0:s0 + m]
        tan_l = tan_all_l[s0:s0 + m]
        rad_l = rad_all_l[s0:s0 + m]
        cum_l = cum_rows[s0:s0 + m]
        ord_l = ord_all_l[s0:s0 + m]
        chain_extras = extra_by_chain[ci]
        if lods0 and used_rings < allowed_rings and m >= 3:
            # Extra ring at the midpoint of the outgoing segment of a large bend.
            # Candidates are consumed in (chain, segment) order, the same order the
            # old standalone sorted candidate list used, so ring allocation is stable.
            if seg_tan_rows is None:
                seg_tan_rows = seg_tan.tolist()
            for k in range(1, m - 1):
                if used_rings >= allowed_rings:
                    break
                node = chain[k]
                if order_rows[node] > 2:
                    continue
                if radii_rows[node] < min_fork_radius:
                    continue
                d0 = seg_tan_rows[seg_base + k - 1]
                d1 = seg_tan_rows[seg_base + k]
                if angle_xy_scale != 1.0:
                    d0x = d0[0] * angle_xy_scale
                    d0y = d0[1] * angle_xy_scale
                    d0z = d0[2]
                    d1x = d1[0] * angle_xy_scale
                    d1y = d1[1] * angle_xy_scale
                    d1z = d1[2]
                    n0 = math.sqrt(d0x * d0x + d0y * d0y + d0z * d0z)
                    n1 = math.sqrt(d1x * d1x + d1y * d1y + d1z * d1z)
                    if n0 > 1e-12 and n1 > 1e-12:
                        dot = (d0x * d1x + d0y * d1y + d0z * d1z) / (n0 * n1)
                    else:
                        dot = 1.0
                else:
                    dot = d0[0] * d1[0] + d0[1] * d1[1] + d0[2] * d1[2]
                dot = -1.0 if dot < -1.0 else (1.0 if dot > 1.0 else dot)
                turn = math.degrees(math.acos(dot))
                if turn >= 20.0 and k not in chain_extras:
                    chain_extras[k] = [(0.5, "bend")]
                    used_rings += 1
        if not chain_extras:
            # Fast path: no interpolated rings in this chain.  Python's list.extend
            # flattens the row lists in C instead of ten per-point append calls.
            entry_cent.extend(pts_l)
            entry_tan.extend(tan_l)
            entry_raw_r.extend(rad_l)
            entry_dist.extend(cum_l)
            entry_order.extend(ord_l)
            entry_chain.extend([ci] * m)
            entry_is_side.extend([is_side] * m)
            if is_root_chain:
                entry_root_dist.extend(cum_l)
            else:
                entry_root_dist.extend([math.nan] * m)
            for k, nudges in chain_nudges[ci].items():
                nudge_entries.append((chain_start + k, nudges))
            ring_cursor += m
            chain_ranges.append((chain_start, ring_cursor - chain_start))
            continue
        orig_l = orig_all_l[s0:s0 + m]
        seg_len_l = seg_len_rows[seg_base:seg_base + m - 1]
        cent_append = entry_cent.append
        tan_append = entry_tan.append
        raw_append = entry_raw_r.append
        dist_append = entry_dist.append
        order_append = entry_order.append
        chain_append = entry_chain.append
        root_append = entry_root_dist.append
        side_append = entry_is_side.append
        for k in range(m):
            node = chain[k]
            extras = chain_extras.get(k) if k < m - 1 else None
            node_extras = sorted(extras, key=lambda item: float(item[0])) if extras else ()
            root_dist = cum_l[k] if is_root_chain else math.nan
            cent_append(pts_l[k])
            tan_append(tan_l[k])
            raw_append(rad_l[k])
            dist_append(cum_l[k])
            order_append(ord_l[k])
            chain_append(ci)
            root_append(root_dist)
            nudges = fork_nudges.get(node)
            if nudges:
                nudge_entries.append((ring_cursor, nudges))
            side_append(is_side)
            ring_cursor += 1
            if k < m - 1:
                ax, ay, az = pts_l[k]
                bx, by, bz = pts_l[k + 1]
                tax, tay, taz = tan_l[k]
                tbx, tby, tbz = tan_l[k + 1]
                for t, kind in node_extras:
                    cx = (1.0 - t) * ax + t * bx
                    cy = (1.0 - t) * ay + t * by
                    cz = (1.0 - t) * az + t * bz
                    ux = (1.0 - t) * tax + t * tbx
                    uy = (1.0 - t) * tay + t * tby
                    uz = (1.0 - t) * taz + t * tbz
                    un = math.sqrt(ux * ux + uy * uy + uz * uz)
                    if un < 1e-9:
                        ux, uy, uz = tbx, tby, tbz
                    else:
                        ux, uy, uz = ux / un, uy / un, uz / un
                    if kind == "collar":
                        # Blend the boosted child-root thickness toward the first node.
                        raw_r = (1.0 - t) * rad_l[k] + t * rad_l[k + 1]
                    else:
                        raw_r = (1.0 - t) * orig_l[k] + t * orig_l[k + 1]
                        if kind == "bend":
                            raw_r *= 1.015
                    dist = cum_l[k] + t * seg_len_l[k]
                    cent_append((cx, cy, cz))
                    tan_append((ux, uy, uz))
                    raw_append(raw_r)
                    dist_append(dist)
                    order_append(ord_l[k + 1])
                    chain_append(ci)
                    root_append(dist if is_root_chain else math.nan)
                    side_append(is_side)
                    ring_cursor += 1
        chain_ranges.append((chain_start, ring_cursor - chain_start))

    ring_cent = np.asarray(entry_cent, dtype=np.float64).reshape(-1, 3)
    ring_tan = np.asarray(entry_tan, dtype=np.float64).reshape(-1, 3)
    ring_raw_r = np.asarray(entry_raw_r, dtype=np.float64)
    ring_dist = np.asarray(entry_dist, dtype=np.float64)
    ring_order = np.asarray(entry_order, dtype=np.int64)
    ci_all = np.asarray(entry_chain, dtype=np.int64)
    ring_root_dist = np.asarray(entry_root_dist, dtype=np.float64)
    is_side_all = np.asarray(entry_is_side, dtype=bool)
    n_rings = ring_cursor

    # Parallel-transport each chain's frame; chains are short, the vector work is one batch.
    ring_u, ring_v = _transport_frames_all(ring_tan.tolist(), chain_ranges)
    radial = (
        cos_a[None, :, None] * ring_u[:, None, :]
        + sin_a[None, :, None] * ring_v[:, None, :]
    )

    radius_factor = np.ones((n_rings, s), dtype=np.float64)
    is_root = ~np.isnan(ring_root_dist)
    if np.any(is_root):
        root_offsets = np.where(is_root, ring_root_dist, 0.0)
        flare_w = np.exp(-root_offsets / max(0.060 * height_est, 1e-3))
        flare_amp = 0.22 if lods0 else 0.11
        phase1 = 0.6 + float(radii_nodes[0]) * 0.7
        ridge = (0.07 * np.cos(3.0 * angles + phase1)
                 + 0.035 * np.cos(5.0 * angles + 1.9 * phase1))
        ridge = ridge - ridge.mean()
        factor = ((1.0 + flare_amp * flare_w)[:, None]
                  * (1.0 + flare_w[:, None] * ridge[None, :]))
        radius_factor = np.where(is_root[:, None], factor, radius_factor)
    # Fork collar bulges on the parent node ring.
    for ri, nudges in nudge_entries:
        r_hat = radial[ri]
        boost = np.zeros(s, dtype=np.float64)
        for direction, amp in nudges:
            dot = np.maximum(r_hat @ direction, 0.0)
            boost += amp * (dot ** 2.2)
        radius_factor[ri] *= 1.0 + np.minimum(boost, 0.45)
    # Thin branches carry almost no angular/radial relief.
    thick_w = np.clip(
        (ring_raw_r - 0.08 * max_radius) / max(0.25 * max_radius, 1e-9), 0.0, 1.0
    )
    if bark_style == "oak":
        relief_amp = (0.026 if lods0 else 0.011) * thick_w
    elif bark_style == "birch":
        relief_amp = (0.006 if lods0 else 0.0) * thick_w
    else:
        relief_amp = (0.003 if lods0 else 0.0) * thick_w
    if np.any(relief_amp > 0.0):
        theta = angles[None, :]
        rs = ring_dist[:, None]
        ci_col = ci_all[:, None]
        ph = 0.45 * ci_col + 0.010 * rs + 0.30 * np.sin(rs * 0.018 + ci_col)
        if bark_style == "oak":
            relief_pat = (
                0.55 * np.cos(3.0 * theta + ph)
                + 0.30 * np.cos(5.0 * theta + 1.7 * ph)
                + 0.15 * np.cos(2.0 * theta - 0.4 * ph)
            )
            crease = np.clip(np.cos(3.0 * theta + ph + 0.8), 0.0, 1.0) ** 10
            relief_pat = relief_pat - 0.6 * crease
        elif bark_style == "birch":
            band_phase = (
                rs * 0.010
                + 0.85 * np.sin(rs * 0.004 + ci_col * 1.3)
                + 0.55 * np.sin(theta + ci_col * 0.7)
            )
            relief_pat = np.sin(
                band_phase + 0.35 * np.sin(2.0 * theta + rs * 0.012)
            )
        else:
            relief_pat = np.cos(2.0 * theta + 0.03 * rs + ci_col * 0.9)
            relief_pat = relief_pat + 0.5 * np.cos(3.0 * theta - 0.02 * rs)
        relief_pat = relief_pat - relief_pat.mean(axis=1, keepdims=True)
        radius_factor *= 1.0 + relief_amp[:, None] * relief_pat

    # Keep each ring's centroid exactly on its centreline despite asymmetry.
    offsets = radial * (ring_raw_r[:, None] * radius_factor)[:, :, None]
    offsets = offsets - offsets.mean(axis=1, keepdims=True)
    ring_pos = ring_cent[:, None, :] + offsets
    if root_first_ring >= 0:
        # The lowest ring terminates exactly on local soil.
        ring_pos[root_first_ring, :, 2] = ring_cent[root_first_ring, 2]
    # Tilted socket rings of low forks/stems must not dip below local soil (#1234).
    ring_pos[:, :, 2] = np.maximum(ring_pos[:, :, 2], 0.0)

    # --- colour: palette mean retained, slow circumferential bark variation ---
    z_max = max(float(pos_nodes[:, 2].max()), 1.0)
    z_frac = np.clip(ring_cent[:, 2] / z_max, 0.0, 1.0)
    ord_frac = np.minimum(ring_order.astype(np.float64) / 4.0, 1.0)
    base_shade = (0.84 + 0.16 * z_frac) * (0.86 + 0.14 * ord_frac)
    theta = angles[None, :]
    rs = ring_dist[:, None]
    ci_col = ci_all[:, None]
    if bark_style == "oak":
        phase = 0.45 * ci_col + 0.010 * rs + 0.30 * np.sin(rs * 0.018 + ci_col)
        ridge = (
            0.55 * np.cos(3.0 * theta + phase)
            + 0.30 * np.cos(5.0 * theta + 1.7 * phase)
            + 0.15 * np.cos(2.0 * theta - 0.4 * phase)
        )
        crease = np.clip(np.cos(3.0 * theta + phase + 0.8), 0.0, 1.0) ** 10
        raw = 0.11 * ridge - 0.20 * crease
    elif bark_style == "birch":
        # Slow broken bands + sparse marks; at branch roots an angular darker mark
        # breaks the ring without a zebra stripe (#1234).
        band_phase = (
            rs * 0.010
            + 0.85 * np.sin(rs * 0.004 + ci_col * 1.3)
            + 0.55 * np.sin(theta + ci_col * 0.7)
        )
        band = np.sin(
            band_phase + 0.35 * np.sin(2.0 * theta + rs * 0.008)
        )
        anchor = np.cos(2.0 * theta + ci_col + 0.012 * rs)
        mark = np.clip(
            np.sin(rs * 0.016 + 1.4 * theta + ci_col * 2.1) - 0.78, 0.0, 1.0
        ) / 0.22
        raw = 0.060 * band + 0.020 * anchor - 0.16 * mark
        if np.any(is_side_all):
            junction = np.clip(np.cos(theta + ci_col * 1.9), 0.0, 1.0) ** 6
            raw = raw - 0.09 * junction * is_side_all[:, None]
    else:
        raw = (
            0.015 * np.cos(2.0 * theta + 0.03 * rs + ci_col * 0.9)
            + 0.008 * np.cos(3.0 * theta - 0.02 * rs)
        )
    raw = raw - raw.mean(axis=1, keepdims=True)
    var = np.clip(thick_w[:, None] * raw * (0.6 if lod != LOD0 else 1.0), -0.22, 0.18)
    ring_cols = np.empty((n_rings, s, 4), dtype=np.float64)
    base_rgb = np.asarray(color_rgba[:3], dtype=np.float64)
    ring_cols[..., :3] = np.clip(
        base_rgb[None, None, :] * (base_shade[:, None] * (1.0 + var))[..., None],
        0.0, 1.0,
    )
    ring_cols[..., 3] = float(color_rgba[3])
    if bark_style == "birch":
        # Keep sunlit birch below the white-clipping guard at noon and in low raking
        # light (#1234 / #940): the linear cap keeps both the 3 m noon crop and
        # the 10-degree close-up below clipping while staying inside the 10 % palette
        # mean tolerance (worst -9.62 % red / -6.42 % green / -1.10 % blue across
        # seeds 7/303/1024 and sizes).
        ring_cols[..., :3] = np.minimum(ring_cols[..., :3], _BIRCH_LINEAR_CAP)
        # The lower order-zero trunk also darkens smoothly from 0.60 at <= 0.45H to
        # 1.0 at >= 0.60H: raking sunlight on the exposed pale stem no longer clips
        # outside the fixed measurement box (#1233-1237).
        trunk_rings = ring_order == 0
        if np.any(trunk_rings):
            z_share = ring_cent[:, 2] / max(height_est, 1e-9)
            fade = np.clip(
                (z_share - _BIRCH_FADE_START) / (_BIRCH_FADE_END - _BIRCH_FADE_START),
                0.0, 1.0,
            )
            multiplier = _BIRCH_TRUNK_FADE_FLOOR + (1.0 - _BIRCH_TRUNK_FADE_FLOOR) * fade
            ring_cols[trunk_rings, :, :3] *= multiplier[trunk_rings, None, None]
    col = ring_cols.reshape(-1, 4).astype(np.float32)

    # UV: wood's fit path zeroes these; keep the legacy sway weight contract here.
    sway = (z_frac * ord_frac * 0.45).astype(np.float32)
    uv = np.zeros((n_rings * s, 2), dtype=np.float32)
    uv[:, 0] = np.repeat(sway, s)

    ring_idx = np.arange(s, dtype=np.uint32)
    next_ring_idx = (ring_idx + 1) % s
    seg_starts: list[int] = []
    for start, count in chain_ranges:
        if count >= 2:
            seg_starts.extend(range(start, start + count - 1))
    if not seg_starts:
        return empty_geo()
    seg_start = np.asarray(seg_starts, dtype=np.int64)
    b0 = (seg_start * s)[:, None]
    b1 = b0 + s
    base_ring = ring_idx[None, :]
    next_ring = next_ring_idx[None, :]
    t0 = np.stack([b0 + base_ring, b0 + next_ring, b1 + next_ring], axis=2)
    t1 = np.stack([b0 + base_ring, b1 + next_ring, b1 + base_ring], axis=2)
    tri = np.stack([t0, t1], axis=1).reshape(-1, 3).astype(np.uint32)

    flat_pos = ring_pos.reshape(-1, 3).astype(np.float32)
    fallback_n = radial.reshape(-1, 3).astype(np.float32)
    t64 = tri.astype(np.int64)
    p64 = ring_pos.reshape(-1, 3).astype(np.float64)
    flat_p64 = flat_pos.astype(np.float64)
    # A sharp bend can fold the inside of a cross-section; orient every face
    # outward relative to the sweep's radial reference, then reconcile any
    # sliver face with the recomputed vertex normals so winding is consistent
    # with the shading normals (#1234).
    face_n = _face_cross(p64[t64[:, 1]] - p64[t64[:, 0]],
                         p64[t64[:, 2]] - p64[t64[:, 0]])
    ref_n = radial.reshape(-1, 3)[t64]
    reference_n = (ref_n[:, 0] + ref_n[:, 1] + ref_n[:, 2]) / 3.0
    flip = (
        face_n[:, 0] * reference_n[:, 0]
        + face_n[:, 1] * reference_n[:, 1]
        + face_n[:, 2] * reference_n[:, 2]
    ) < 0.0
    if np.any(flip):
        tri = tri.copy()
        tri[flip, 1], tri[flip, 2] = tri[flip, 2].copy(), tri[flip, 1].copy()
        face_n[flip] = -face_n[flip]
        t64 = tri.astype(np.int64)
    flat_nrm = _recompute_normals_from(flat_p64, t64, fallback_n)
    for _ in range(3):
        nrm_tri = flat_nrm.astype(np.float64)[t64]
        mean_n = (nrm_tri[:, 0] + nrm_tri[:, 1] + nrm_tri[:, 2]) / 3.0
        bad = (
            face_n[:, 0] * mean_n[:, 0]
            + face_n[:, 1] * mean_n[:, 1]
            + face_n[:, 2] * mean_n[:, 2]
        ) < 0.0
        if not np.any(bad):
            break
        tri = tri.copy()
        tri[bad, 1], tri[bad, 2] = tri[bad, 2].copy(), tri[bad, 1].copy()
        face_n[bad] = -face_n[bad]
        t64 = tri.astype(np.int64)
        flat_nrm = _recompute_normals_from(flat_p64, t64, fallback_n)
    return RawGeo(pos=flat_pos, nrm=flat_nrm, col=col, uv=uv, tri=tri, detailed_wood=True)


def _macro_counts(skeleton: Skeleton, *, sides: int) -> tuple[int, int]:
    """Triangle and vertex counts of ``limb_tubes`` for one macro skeleton, no fine twigs."""
    n_nodes = len(skeleton.positions)
    if n_nodes < 2:
        return 0, 0
    chains = _chain_list(skeleton)
    if not chains:
        return 0, 0
    s = max(int(sides), 3)
    rings = sum(len(chain) for chain, _side in chains)
    segs = rings - len(chains)
    return segs * 2 * s, rings * s


def _fine_counts(skeleton: Skeleton, macro_end: int, *, sides: int) -> tuple[int, int]:
    """Triangle and vertex counts of ``_fine_twig_tubes`` (kept frustum segments)."""
    n_nodes = len(skeleton.positions)
    if macro_end >= n_nodes:
        return 0, 0
    parents = skeleton.parents.tolist()
    cont = skeleton.continuation.tolist()
    chains: list[list[int]] = []
    for start in range(macro_end, n_nodes):
        p = parents[start]
        if p >= macro_end and cont[p] == start:
            continue
        chain = [p, start] if p >= 0 else [start]
        cur = start
        while True:
            nxt = cont[cur]
            if nxt < macro_end or nxt < 0 or nxt in chain:
                break
            chain.append(nxt)
            cur = nxt
        if len(chain) >= 2:
            chains.append(chain)
    if not chains:
        return 0, 0
    s = max(int(sides), 3)
    kept = 0
    pos = skeleton.positions.tolist()
    for chain in chains:
        for a, b in zip(chain[:-1], chain[1:], strict=True):
            pa = pos[a]
            pb = pos[b]
            dx = pb[0] - pa[0]
            dy = pb[1] - pa[1]
            dz = pb[2] - pa[2]
            if math.sqrt(dx * dx + dy * dy + dz * dz) > 1e-5:
                kept += 1
    return kept * 2 * s, kept * 2 * s


def limb_tubes_counts(
    skeleton: Skeleton,
    *,
    sides: int = 7,
    fine_sides: int | None = None,
) -> tuple[int, int]:
    """Return ``(triangles, vertices)`` that ``limb_tubes(..., ring_budget_tris=0)`` emits.

    Lets the builder ask the budget planner for a ring allowance before paying for a
    first tube sweep (#1234).  Counts the same chains and kept fine segments as the
    geometry path, without allocating buffers.
    """
    n_nodes = len(skeleton.positions)
    if n_nodes < 2:
        return 0, 0
    has_fine = False
    if fine_sides is not None and skeleton.order.size:
        has_fine = bool(np.any(skeleton.order >= FINE_TWIG_ORDER))
    if fine_sides is not None and has_fine:
        macro_end = int(np.argmax(skeleton.order >= FINE_TWIG_ORDER))
        if macro_end >= 2:
            macro_cont = skeleton.continuation[:macro_end].copy()
            macro_cont[macro_cont >= macro_end] = -1
            macro = Skeleton(
                positions=skeleton.positions[:macro_end],
                parents=skeleton.parents[:macro_end],
                radii=skeleton.radii[:macro_end],
                order=skeleton.order[:macro_end],
                tip_indices=np.zeros(0, dtype=np.int32),
                continuation=macro_cont,
            )
            base_t, base_v = _macro_counts(macro, sides=sides)
        else:
            base_t, base_v = 0, 0
        fine_t, fine_v = _fine_counts(skeleton, macro_end, sides=max(int(fine_sides), 3))
        if base_v == 0:
            return fine_t, fine_v
        if fine_v == 0:
            return base_t, base_v
        return base_t + fine_t, base_v + fine_v
    return _macro_counts(skeleton, sides=sides)


def limb_tubes(
    skeleton: Skeleton,
    *,
    sides: int = 7,
    color_rgba: tuple[float, float, float, float],
    fine_sides: int | None = None,
    lod: int = LOD2,
    bark_style: str = "generic",
    ring_budget_tris: int = 0,
    angle_xy_scale: float = 1.0,
) -> RawGeo:
    """Build seamless tubular wood geometry for ``skeleton``.

    Continuation chains share vertex rings across joints; side branches socket cleanly
    into their parent node's position and radius.  When ``fine_sides`` is given,
    second-pass fine twigs (``order >= FINE_TWIG_ORDER``) are drawn with that many
    sides (#1231).  ``lod`` defaults to the unmodified coarse LOD2 outline for direct
    callers; the tree builder passes the real level.  At LOD0/LOD1 the detailed path
    shapes a restrained asymmetric root flare, collars substantial forks, and adds
    stable circumferential bark variation; LOD0 spends at most ``ring_budget_tris``
    spare triangles on extra rings (#1234).  ``angle_xy_scale`` is passed to the
    detailed path for canonical-frame fork/bend thresholding (#1310).
    """
    n_nodes = len(skeleton.positions)
    if n_nodes < 2:
        return empty_geo()
    has_fine = False
    if fine_sides is not None and skeleton.order.size:
        has_fine = bool(np.any(skeleton.order >= FINE_TWIG_ORDER))
    if fine_sides is not None and has_fine:
        macro_end = int(np.argmax(skeleton.order >= FINE_TWIG_ORDER))
        if macro_end >= 2:
            macro_cont = skeleton.continuation[:macro_end].copy()
            macro_cont[macro_cont >= macro_end] = -1
            macro = Skeleton(
                positions=skeleton.positions[:macro_end],
                parents=skeleton.parents[:macro_end],
                radii=skeleton.radii[:macro_end],
                order=skeleton.order[:macro_end],
                tip_indices=np.zeros(0, dtype=np.int32),
                continuation=macro_cont,
            )
            base = limb_tubes(
                macro, sides=sides, color_rgba=color_rgba, lod=lod,
                bark_style=bark_style, ring_budget_tris=ring_budget_tris,
                angle_xy_scale=angle_xy_scale,
            )
        else:
            base = empty_geo()
        fine = _fine_twig_tubes(
            skeleton,
            macro_end,
            sides=max(int(fine_sides), 3),
            color_rgba=color_rgba,
            bark_style=bark_style,
        )
        if base.vertex_count == 0:
            return fine
        if fine.vertex_count == 0:
            return base
        return concat_geo([base, fine])

    if int(lod) >= LOD2:
        return _legacy_macro_tubes(skeleton, sides=sides, color_rgba=color_rgba)
    return _detailed_limb_tubes(
        skeleton, sides=sides, color_rgba=color_rgba, lod=int(lod),
        bark_style=bark_style, ring_budget_tris=int(ring_budget_tris),
        angle_xy_scale=float(angle_xy_scale),
    )


def frustum_tubes(
    p0: np.ndarray,
    p1: np.ndarray,
    r0: np.ndarray,
    r1: np.ndarray,
    *,
    sides: int,
    color_rgba: tuple[float, float, float, float],
) -> RawGeo:
    """Vectorised frustum tubes for arrays of segment endpoints ``p0, p1`` ``(M, 3)``."""
    p0_a = np.asarray(p0, dtype=np.float64).reshape(-1, 3)
    p1_a = np.asarray(p1, dtype=np.float64).reshape(-1, 3)
    axis = p1_a - p0_a
    lengths = np.linalg.norm(axis, axis=1)
    keep = lengths > 1e-5
    if not np.any(keep):
        return empty_geo()

    p0_a = p0_a[keep]
    p1_a = p1_a[keep]
    r0_a = np.broadcast_to(np.asarray(r0, dtype=np.float64), (len(keep),))[keep]
    r1_a = np.broadcast_to(np.asarray(r1, dtype=np.float64), (len(keep),))[keep]
    w = axis[keep] / lengths[keep, None]
    m = len(p0_a)
    s = max(int(sides), 3)

    ref = np.zeros_like(w)
    use_y = np.abs(w[:, 0]) > 0.85
    ref[~use_y, 0] = 1.0
    ref[use_y, 1] = 1.0
    u = normalize_vec(np.cross(w, ref))
    v = normalize_vec(np.cross(w, u))

    angles = np.linspace(0.0, 2.0 * math.pi, s, endpoint=False, dtype=np.float64)
    ca = np.cos(angles)[None, :, None]
    sa = np.sin(angles)[None, :, None]
    radial = ca * u[:, None, :] + sa * v[:, None, :]  # (m, s, 3)

    ring0 = p0_a[:, None, :] + r0_a[:, None, None] * radial
    ring1 = p1_a[:, None, :] + r1_a[:, None, None] * radial
    pos = np.concatenate([ring0, ring1], axis=1).reshape(-1, 3).astype(np.float32)
    nrm = np.concatenate([radial, radial], axis=1).reshape(-1, 3).astype(np.float32)

    col = np.broadcast_to(
        np.asarray(color_rgba, dtype=np.float32)[None, :], (len(pos), 4)
    ).copy()
    z_max = max(float(np.max(pos[:, 2])), 1.0)
    uv = np.zeros((len(pos), 2), dtype=np.float32)
    uv[:, 0] = np.clip(pos[:, 2] / z_max, 0.0, 1.0) * 0.35

    idx = np.arange(s, dtype=np.uint32)
    nxt = (idx + 1) % s
    t0 = np.stack([idx, nxt, s + nxt], axis=1)
    t1 = np.stack([idx, s + nxt, s + idx], axis=1)
    seg_tris = np.concatenate([t0, t1], axis=0)
    offsets = (np.arange(m, dtype=np.uint32) * (2 * s))[:, None, None]
    tri = (seg_tris[None, :, :] + offsets).reshape(-1, 3)
    return RawGeo(pos=pos, nrm=nrm, col=col, uv=uv, tri=tri)


def cylinder_geo(
    base_xyz: tuple[float, float, float],
    top_xyz: tuple[float, float, float],
    r0: float,
    r1: float,
    *,
    sides: int,
    color_rgba: tuple[float, float, float, float],
    cap_top: bool = False,
    cap_bottom: bool = False,
) -> RawGeo:
    """Build a single frustum from ``base_xyz`` to ``top_xyz`` with optional flat end caps."""
    body = frustum_tubes(
        np.asarray([base_xyz], dtype=np.float64),
        np.asarray([top_xyz], dtype=np.float64),
        np.asarray([r0], dtype=np.float64),
        np.asarray([r1], dtype=np.float64),
        sides=sides,
        color_rgba=color_rgba,
    )
    if body.vertex_count == 0 or (not cap_top and not cap_bottom):
        return body

    s = max(int(sides), 3)
    axis = np.asarray(top_xyz, dtype=np.float64) - np.asarray(base_xyz, dtype=np.float64)
    axis_n = normalize_vec(axis[None, :]).astype(np.float32)
    idx = np.arange(s, dtype=np.uint32)
    nxt = (idx + 1) % s
    center_idx = np.full(s, s, dtype=np.uint32)
    cap_col = np.broadcast_to(
        np.asarray(color_rgba, dtype=np.float32)[None, :], (s + 1, 4)
    ).copy()
    cap_uv = np.zeros((s + 1, 2), dtype=np.float32)

    parts: list[RawGeo] = [body]
    if cap_top and r1 > 1e-5:
        top_ring = body.pos[s : 2 * s].copy()
        top_center = np.asarray(top_xyz, dtype=np.float32).reshape(1, 3)
        cap_pos = np.concatenate([top_ring, top_center], axis=0)
        cap_nrm = np.repeat(axis_n, s + 1, axis=0)
        cap_tri = np.stack([idx, nxt, center_idx], axis=1)
        parts.append(RawGeo(pos=cap_pos, nrm=cap_nrm, col=cap_col.copy(), uv=cap_uv.copy(), tri=cap_tri))

    if cap_bottom and r0 > 1e-5:
        bot_ring = body.pos[0:s].copy()
        bot_center = np.asarray(base_xyz, dtype=np.float32).reshape(1, 3)
        cap_pos = np.concatenate([bot_ring, bot_center], axis=0)
        cap_nrm = np.repeat(-axis_n, s + 1, axis=0)
        cap_tri = np.stack([nxt, idx, center_idx], axis=1)
        parts.append(RawGeo(pos=cap_pos, nrm=cap_nrm, col=cap_col.copy(), uv=cap_uv.copy(), tri=cap_tri))

    return concat_geo(parts)


__all__ = [
    "cylinder_geo",
    "frustum_tubes",
    "limb_tubes",
    "limb_tubes_counts",
]
