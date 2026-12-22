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

import numpy as np

from .foliage import RawGeo, concat_geo, empty_geo, normalize_vec
from .lod import LOD0, LOD2
from .skeleton import FINE_TWIG_ORDER, Skeleton


def _initial_frame(tangent: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return an orthonormal ``(u, v)`` frame perpendicular to unit vector ``tangent``."""
    ref = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    if abs(float(tangent[0])) > 0.85:
        ref = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    u = np.cross(tangent, ref)
    u /= max(float(np.linalg.norm(u)), 1e-12)
    v = np.cross(tangent, u)
    v /= max(float(np.linalg.norm(v)), 1e-12)
    return u, v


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


def _fine_twig_tubes(
    skeleton: Skeleton,
    macro_end: int,
    *,
    sides: int,
    color_rgba: tuple[float, float, float, float],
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
    geo.col[:, :3] = np.clip(
        base_col[None, :3].astype(np.float64) * shade[:, None], 0.0, 1.0
    ).astype(np.float32)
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


def _recompute_normals(pos: np.ndarray, tri: np.ndarray, fallback: np.ndarray) -> np.ndarray:
    """Area-weighted vertex normals from the final deformed triangles (#1234)."""
    p = np.asarray(pos, dtype=np.float64)
    t = np.asarray(tri, dtype=np.int64).reshape(-1, 3)
    acc = np.zeros_like(p)
    if len(t):
        cross = np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])
        for corner in range(3):
            np.add.at(acc, t[:, corner], cross)
    length = np.linalg.norm(acc, axis=1, keepdims=True)
    good = length[:, 0] > 1e-12
    out = np.array(fallback, dtype=np.float64, copy=True)
    out[good] = acc[good] / np.maximum(length[good], 1e-12)
    out = normalize_vec(out)
    return out.astype(np.float32)


def _chain_list(skeleton: Skeleton) -> list[tuple[list[int], bool]]:
    n_nodes = len(skeleton.positions)
    visited = np.zeros(n_nodes, dtype=bool)
    visited[0] = True
    chains: list[tuple[list[int], bool]] = []
    for start in range(n_nodes):
        if start > 0 and visited[start]:
            continue
        p = int(skeleton.parents[start])
        chain = [p, start] if p >= 0 else [start]
        if start > 0:
            visited[start] = True
        cur = start
        while True:
            nxt = int(skeleton.continuation[cur])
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
) -> RawGeo:
    """LOD0/LOD1 wood: root flare, fork collars, bark variation and budgeted rings."""
    pos_nodes = np.asarray(skeleton.positions, dtype=np.float64)
    radii_nodes = np.asarray(skeleton.radii, dtype=np.float64)
    order_nodes = np.asarray(skeleton.order, dtype=np.int64)
    parent_nodes = np.asarray(skeleton.parents, dtype=np.int64)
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
        p = int(parent_nodes[start])
        if p < 0 or order_nodes[start] < 1 or order_nodes[start] > 2:
            continue
        r_child = float(radii_nodes[start])
        r_parent = float(radii_nodes[p])
        if r_child < min_fork_radius or r_child < 0.22 * max(r_parent, 1e-9):
            continue
        incoming = (
            pos_nodes[p] - pos_nodes[int(parent_nodes[p])]
            if parent_nodes[p] >= 0
            else np.array([0.0, 0.0, 1.0])
        )
        inc_n = float(np.linalg.norm(incoming))
        child_vec = pos_nodes[start] - pos_nodes[p]
        child_n = float(np.linalg.norm(child_vec))
        if inc_n < 1e-9 or child_n < 1e-9:
            continue
        incoming /= inc_n
        child_dir = child_vec / child_n
        turn = math.degrees(math.acos(float(np.clip(np.dot(incoming, child_dir), -1.0, 1.0))))
        if turn < 14.0:
            continue
        # Project the child axis perpendicular to the incoming parent axis.
        perp = child_dir - float(np.dot(child_dir, incoming)) * incoming
        pn = float(np.linalg.norm(perp))
        if pn < 1e-6:
            continue
        perp /= pn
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
        key=lambda item: (-float(radii_nodes[chains[item[0]][0][item[1] + 1]]), item),
    )

    # --- bend candidates (minimum turn and radius rule) ---
    bend_candidates: list[tuple[int, int, float]] = []
    for ci, (chain, _is_side) in enumerate(chains):
        pts = pos_nodes[chain]
        m = len(chain)
        if m < 3:
            continue
        seg = normalize_vec(pts[1:] - pts[:-1])
        for k in range(1, m - 1):
            node = chain[k]
            if order_nodes[node] > 2:
                continue
            if float(radii_nodes[node]) < max(0.008 * height_est, 0.2):
                continue
            turn = math.degrees(math.acos(float(np.clip(np.dot(seg[k - 1], seg[k]), -1.0, 1.0))))
            if turn >= 20.0 and k < m - 1:
                # Extra ring at the midpoint of the outgoing segment of a large bend.
                bend_candidates.append((ci, k, 0.5))
    bend_candidates = sorted(set(bend_candidates))

    # --- minimal rings for the root span and substantial fork collars ---
    root_chain_idx: int | None = None
    for ci, (chain, is_side) in enumerate(chains):
        if not is_side and chain and chain[0] == 0:
            root_chain_idx = ci
            break
    allowed_rings = max(0, int(ring_budget_tris)) // max(2 * s, 1) if lods0 else 0
    extra_map: dict[tuple[int, int], list[tuple[float, str]]] = {}
    used_rings = 0
    if allowed_rings > 0 and root_chain_idx is not None:
        chain_len = len(chains[root_chain_idx][0])
        if chain_len >= 2:
            for t in (0.24, 0.54):
                if used_rings < allowed_rings:
                    extra_map.setdefault((root_chain_idx, 0), []).append((t, "root"))
                    used_rings += 1
    for ci, seg_i, t in fork_candidates:
        if used_rings >= allowed_rings:
            break
        extra_map.setdefault((ci, seg_i), []).append((t, "collar"))
        used_rings += 1
    for ci, seg_i, t in bend_candidates:
        if used_rings >= allowed_rings:
            break
        key = (ci, seg_i)
        if key in extra_map:
            continue
        extra_map[key] = [(t, "bend")]
        used_rings += 1

    # --- inspect skeleton rings and build per-chain ring lists ---
    all_pos: list[np.ndarray] = []
    all_nrm: list[np.ndarray] = []
    all_col: list[np.ndarray] = []
    all_uv: list[np.ndarray] = []
    all_tri: list[np.ndarray] = []
    v_cursor = 0

    # Stable phases for bark patches per chain.
    for ci, (chain, is_side) in enumerate(chains):
        m = len(chain)
        chain_pts = pos_nodes[chain]
        chain_radii = radii_nodes[chain].copy()
        if is_side:
            child = chain[1]
            base_root = min(float(chain_radii[0]), float(radii_nodes[child]) * 1.15)
            chain_radii[0] = base_root * child_root_boost.get(child, 1.0)
        seg_vecs = chain_pts[1:] - chain_pts[:-1]
        seg_len = np.linalg.norm(seg_vecs, axis=1)
        seg_tan = normalize_vec(seg_vecs)
        tangents = np.empty((m, 3), dtype=np.float64)
        tangents[0] = seg_tan[0]
        tangents[-1] = seg_tan[-1]
        if m > 2:
            tangents[1:-1] = normalize_vec(seg_tan[:-1] + seg_tan[1:])
        cum_dist = np.concatenate([[0.0], np.cumsum(seg_len)])
        is_root_chain = root_chain_idx == ci

        # Entries: (center, tangent, raw_radius, chain_dist, order, node_id or -1,
        #           root_dist or None, collar_nudge list, kind)
        entries: list[tuple[np.ndarray, np.ndarray, float, float, int, int, float | None,
                            list[tuple[np.ndarray, float]], str]] = []
        original_radii = radii_nodes[chain].copy()
        for k in range(m):
            node = chain[k]
            node_extras = sorted(
                extra_map.get((ci, k), []), key=lambda item: float(item[0])
            ) if k < m - 1 else []
            root_dist = float(cum_dist[k]) if is_root_chain else None
            nudges = fork_nudges.get(node, [])
            entries.append((
                chain_pts[k].copy(), tangents[k].copy(),
                float(chain_radii[k]), float(cum_dist[k]), int(order_nodes[node]),
                int(node), root_dist, list(nudges), "node",
            ))
            if k < m - 1:
                a, b = chain_pts[k], chain_pts[k + 1]
                ta, tb = tangents[k], tangents[k + 1]
                for t, kind in node_extras:
                    c = (1.0 - t) * a + t * b
                    tan = normalize_vec(
                        ((1.0 - t) * ta + t * tb)[None, :]
                    )[0]
                    if kind == "collar":
                        # Blend the boosted child-root thickness toward the first node.
                        r0 = chain_radii[k]
                        r1 = chain_radii[k + 1]
                        raw_r = (1.0 - t) * r0 + t * r1
                    else:
                        r0 = original_radii[k]
                        r1 = original_radii[k + 1]
                        raw_r = (1.0 - t) * r0 + t * r1
                        if kind == "bend":
                            raw_r *= 1.015
                    dist = float(cum_dist[k] + t * seg_len[k])
                    entries.append((
                        c, tan, float(raw_r), dist,
                        int(order_nodes[chain[k + 1]]), int(chain[k + 1]),
                        dist if is_root_chain else None, [], kind,
                    ))

        # Frames, radial directions and deformed positions for this chain.
        ring_tan = np.asarray([e[1] for e in entries], dtype=np.float64)
        ring_cent = np.asarray([e[0] for e in entries], dtype=np.float64)
        ring_raw_r = np.asarray([e[2] for e in entries], dtype=np.float64)
        ring_dist = np.asarray([e[3] for e in entries], dtype=np.float64)
        ring_order = np.asarray([e[4] for e in entries], dtype=np.int64)
        ring_root_dist = np.asarray(
            [np.nan if e[6] is None else float(e[6]) for e in entries], dtype=np.float64
        )
        # Parallel-transport the frame continuously along the limb.  A fixed reference
        # per chain flips or twists rings at sharp bends, folding triangles (#1234).
        ring_u = np.empty_like(ring_tan)
        ring_v = np.empty_like(ring_tan)
        ring_u[0], ring_v[0] = _initial_frame(ring_tan[0])
        for ri in range(1, len(entries)):
            ring_u[ri], ring_v[ri] = _transport_frame(
                ring_u[ri - 1], ring_v[ri - 1], ring_tan[ri - 1], ring_tan[ri]
            )
        radial = (
            cos_a[None, :, None] * ring_u[:, None, :]
            + sin_a[None, :, None] * ring_v[:, None, :]
        )

        # Geometry radius factor for root flare, fork collars and oak relief.
        radius_factor = np.ones((len(entries), s), dtype=np.float64)
        if is_root_chain:
            ring_root_offsets = np.where(
                np.isnan(ring_root_dist), 0.0, ring_root_dist
            )[:, None]
            flare_w = np.exp(-ring_root_offsets / max(0.060 * height_est, 1e-3))
            flare_amp = 0.22 if lods0 else 0.11
            phase1 = 0.6 + float(radii_nodes[0]) * 0.7
            ridge = (0.07 * np.cos(3.0 * angles[None, :] + phase1)
                     + 0.035 * np.cos(5.0 * angles[None, :] + 1.9 * phase1))
            ridge = ridge - ridge.mean(axis=1, keepdims=True)
            radius_factor *= (1.0 + flare_amp * flare_w) * (1.0 + flare_w * ridge)
        # Fork collar bulges on the parent node ring.
        for ri, entry in enumerate(entries):
            nudges = entry[7]
            if not nudges:
                continue
            r_hat = radial[ri]  # (s, 3)
            boost = np.zeros(s, dtype=np.float64)
            for direction, amp in nudges:
                dot = np.clip(r_hat @ direction, 0.0, None)
                boost += amp * (dot ** 2.2)
            radius_factor[ri] *= 1.0 + np.clip(boost, 0.0, 0.45)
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
            ph = 0.45 * ci + 0.010 * ring_dist[:, None] + 0.30 * np.sin(
                ring_dist[:, None] * 0.018 + ci
            )
            if bark_style == "oak":
                relief_pat = (
                    0.55 * np.cos(3.0 * angles[None, :] + ph)
                    + 0.30 * np.cos(5.0 * angles[None, :] + 1.7 * ph)
                    + 0.15 * np.cos(2.0 * angles[None, :] - 0.4 * ph)
                )
                crease = np.clip(np.cos(3.0 * angles[None, :] + ph + 0.8), 0.0, 1.0) ** 10
                relief_pat = relief_pat - 0.6 * crease
            elif bark_style == "birch":
                band_phase = (
                    ring_dist[:, None] * 0.010
                    + 0.85 * np.sin(ring_dist[:, None] * 0.004 + ci * 1.3)
                    + 0.55 * np.sin(angles[None, :] + ci * 0.7)
                )
                relief_pat = np.sin(
                    band_phase + 0.35 * np.sin(
                        2.0 * angles[None, :] + ring_dist[:, None] * 0.012
                    )
                )
            else:
                relief_pat = np.cos(
                    2.0 * angles[None, :] + 0.03 * ring_dist[:, None] + ci * 0.9
                )
                relief_pat = relief_pat + 0.5 * np.cos(
                    3.0 * angles[None, :] - 0.02 * ring_dist[:, None]
                )
            relief_pat = relief_pat - relief_pat.mean(axis=1, keepdims=True)
            radius_factor *= 1.0 + relief_amp[:, None] * relief_pat

        # Keep each ring's centroid exactly on its centreline despite asymmetry.
        offsets = radial * (ring_raw_r[:, None] * radius_factor)[:, :, None]
        offsets = offsets - offsets.mean(axis=1, keepdims=True)
        ring_pos = ring_cent[:, None, :] + offsets
        if is_root_chain:
            # The lowest ring terminates exactly on local soil.
            ring_pos[0, :, 2] = ring_cent[0, 2]
        # Tilted socket rings of low forks/stems must not dip below local soil (#1234).
        ring_pos[:, :, 2] = np.maximum(ring_pos[:, :, 2], 0.0)

        # --- colour: palette mean retained, slow circumferential bark variation ---
        z_frac = np.clip(ring_cent[:, 2] / max(float(pos_nodes[:, 2].max()), 1.0), 0.0, 1.0)
        ord_frac = np.minimum(ring_order.astype(np.float64) / 4.0, 1.0)
        base_shade = (0.84 + 0.16 * z_frac) * (0.86 + 0.14 * ord_frac)
        theta = angles[None, :]
        rs = ring_dist[:, None]
        if bark_style == "oak":
            phase = 0.45 * ci + 0.010 * rs + 0.30 * np.sin(rs * 0.018 + ci)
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
                + 0.85 * np.sin(rs * 0.004 + ci * 1.3)
                + 0.55 * np.sin(theta + ci * 0.7)
            )
            band = np.sin(
                band_phase + 0.35 * np.sin(2.0 * theta + rs * 0.008)
            )
            anchor = np.cos(2.0 * theta + ci + 0.012 * rs)
            mark = np.clip(
                np.sin(rs * 0.016 + 1.4 * theta + ci * 2.1) - 0.78, 0.0, 1.0
            ) / 0.22
            raw = 0.060 * band + 0.020 * anchor - 0.11 * mark
            if is_side:
                junction = np.clip(np.cos(theta + ci * 1.9), 0.0, 1.0) ** 6
                raw = raw - 0.09 * junction
        else:
            raw = (
                0.015 * np.cos(2.0 * theta + 0.03 * rs + ci * 0.9)
                + 0.008 * np.cos(3.0 * theta - 0.02 * rs)
            )
        raw = raw - raw.mean(axis=1, keepdims=True)
        var = np.clip(thick_w[:, None] * raw * (0.6 if lod != LOD0 else 1.0), -0.22, 0.18)
        ring_cols = np.empty((len(entries), s, 4), dtype=np.float64)
        base_rgb = np.asarray(color_rgba[:3], dtype=np.float64)
        ring_cols[..., :3] = np.clip(
            base_rgb[None, None, :] * (base_shade[:, None] * (1.0 + var))[..., None],
            0.0, 1.0,
        )
        ring_cols[..., 3] = float(color_rgba[3])
        if bark_style == "birch":
            # Keep sunlit birch below the noon clipping guard (#1234 / #940): measured
            # at 3 m on the RTX 4070, the 0.52 cap holds the lit trunk crop at 249 sRGB
            # max (no pixel >= 252) and stays within 2 % of the legacy palette mean.
            ring_cols[..., :3] = np.minimum(ring_cols[..., :3], 0.52)
        col_chain = ring_cols.reshape(-1, 4).astype(np.float32)

        # UV: wood's fit path zeroes these; keep the legacy sway weight contract here.
        sway = (z_frac * ord_frac * 0.45).astype(np.float32)
        uv_chain = np.zeros((len(entries) * s, 2), dtype=np.float32)
        uv_chain[:, 0] = np.repeat(sway, s)

        # Triangles for this chain.
        m_rings = len(entries)
        ring_idx = np.arange(s, dtype=np.uint32)
        next_ring_idx = (ring_idx + 1) % s
        tris: list[np.ndarray] = []
        for k in range(m_rings - 1):
            b0 = np.uint32(k * s)
            b1 = np.uint32((k + 1) * s)
            t0 = np.stack([b0 + ring_idx, b0 + next_ring_idx, b1 + next_ring_idx], axis=1)
            t1 = np.stack([b0 + ring_idx, b1 + next_ring_idx, b1 + ring_idx], axis=1)
            tris.append(np.concatenate([t0, t1], axis=0))
        tri_chain = (
            np.concatenate(tris, axis=0) if tris else np.zeros((0, 3), dtype=np.uint32)
        )
        flat_pos = ring_pos.reshape(-1, 3).astype(np.float32)
        fallback_n = radial.reshape(-1, 3).astype(np.float32)
        if len(tri_chain):
            # A sharp bend can fold the inside of a cross-section; orient every face
            # outward relative to the sweep's radial reference, then reconcile any
            # sliver face with the recomputed vertex normals so winding is consistent
            # with the shading normals (#1234).
            p64 = ring_pos.reshape(-1, 3).astype(np.float64)
            t64 = tri_chain.astype(np.int64)
            face_n = np.cross(
                p64[t64[:, 1]] - p64[t64[:, 0]],
                p64[t64[:, 2]] - p64[t64[:, 0]],
            )
            reference_n = radial.reshape(-1, 3)[t64].mean(axis=1)
            flip = (face_n * reference_n).sum(axis=1) < 0.0
            if np.any(flip):
                tri_chain = tri_chain.copy()
                tri_chain[flip, 1], tri_chain[flip, 2] = (
                    tri_chain[flip, 2].copy(), tri_chain[flip, 1].copy()
                )
        flat_nrm = _recompute_normals(flat_pos, tri_chain, fallback_n)
        if len(tri_chain):
            p64 = ring_pos.reshape(-1, 3).astype(np.float64)
            t64 = tri_chain.astype(np.int64)
            for _ in range(3):
                face_n = np.cross(
                    p64[t64[:, 1]] - p64[t64[:, 0]],
                    p64[t64[:, 2]] - p64[t64[:, 0]],
                )
                mean_n = flat_nrm.astype(np.float64)[t64].mean(axis=1)
                bad = (face_n * mean_n).sum(axis=1) < 0.0
                if not np.any(bad):
                    break
                tri_chain = tri_chain.copy()
                tri_chain[bad, 1], tri_chain[bad, 2] = (
                    tri_chain[bad, 2].copy(), tri_chain[bad, 1].copy()
                )
                flat_nrm = _recompute_normals(flat_pos, tri_chain, fallback_n)
        all_pos.append(flat_pos)
        all_nrm.append(flat_nrm)
        all_col.append(col_chain)
        all_uv.append(uv_chain)
        all_tri.append(tri_chain.astype(np.uint32) + np.uint32(v_cursor))
        v_cursor += len(flat_pos)

    pos = np.concatenate(all_pos, axis=0).astype(np.float32)
    nrm = np.concatenate(all_nrm, axis=0).astype(np.float32)
    col = np.concatenate(all_col, axis=0).astype(np.float32)
    uv = np.concatenate(all_uv, axis=0).astype(np.float32)
    tri = np.concatenate(all_tri, axis=0).astype(np.uint32)
    return RawGeo(pos=pos, nrm=nrm, col=col, uv=uv, tri=tri, detailed_wood=True)


def limb_tubes(
    skeleton: Skeleton,
    *,
    sides: int = 7,
    color_rgba: tuple[float, float, float, float],
    fine_sides: int | None = None,
    lod: int = LOD2,
    bark_style: str = "generic",
    ring_budget_tris: int = 0,
) -> RawGeo:
    """Build seamless tubular wood geometry for ``skeleton``.

    Continuation chains share vertex rings across joints; side branches socket cleanly
    into their parent node's position and radius.  When ``fine_sides`` is given,
    second-pass fine twigs (``order >= FINE_TWIG_ORDER``) are drawn with that many
    sides (#1231).  ``lod`` defaults to the unmodified coarse LOD2 outline for direct
    callers; the tree builder passes the real level.  At LOD0/LOD1 the detailed path
    shapes a restrained asymmetric root flare, collars substantial forks, and adds
    stable circumferential bark variation; LOD0 spends at most ``ring_budget_tris``
    spare triangles on extra rings (#1234).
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
            )
        else:
            base = empty_geo()
        fine = _fine_twig_tubes(
            skeleton,
            macro_end,
            sides=max(int(fine_sides), 3),
            color_rgba=color_rgba,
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
]
