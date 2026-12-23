"""Part assembly, dimensional truth fitting, and silhouette IoU for Plant Forge (Phase 17 L3.1, #387).

Every forged plant is fitted so that:
- its base sits at ``z = 0.0``;
- its maximum height is ``height_cm`` (within the ±3 % gate — exact to float32);
- its horizontal spread matches ``2 * radius_cm`` (within the ±10 % gate);
- no vertex exceeds ``REACH_MAX * radius_cm`` from the item origin (so
  ``verify_builder``'s plan-overreach check passes on every plant size).

Qt-free: standard library + NumPy only.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import replace
from typing import Final

import numpy as np

from ..scene3d.materials import BARK_SURFACE
from ..scene3d.mesh import Mesh, MeshPart
from .budget import SEASONAL_PARTS
from .foliage import RawGeo, normalize_vec

PART_WOOD: Final[str] = "wood"
PART_FOLIAGE: Final[str] = "foliage"
PART_ACCENTS: Final[str] = "accents"

REACH_MAX: Final[float] = 1.04
#: The radial envelope FR-3D-PLANT-02 allows a plant (10 % beyond the canopy radius).
#: A leaning crown is fitted to its full planned diameter, so its shifted far side needs
#: this envelope instead of the tighter 4 % every centred fit holds (#1040 review).
LEAN_REACH_MAX: Final[float] = 1.10

#: The recipe lean strength at which the trunk base is fully anchored at the origin (#1040).
LEAN_ANCHOR_FULL: Final[float] = 0.1


def lean_anchor_weight(lean_strength: float) -> float:
    """``fit_forged_parts``'s ``anchor_weight`` for a recipe's canopy lean: 0 (no lean) rising
    linearly to 1 at ``LEAN_ANCHOR_FULL``, so the trunk base's offset is continuous in the
    lean while the crown keeps its diameter."""
    return min(max(float(lean_strength) / LEAN_ANCHOR_FULL, 0.0), 1.0)


def _row_cross(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Row-wise cross product without NumPy's general-axis dispatch overhead."""
    return np.stack(
        (
            a[:, 1] * b[:, 2] - a[:, 2] * b[:, 1],
            a[:, 2] * b[:, 0] - a[:, 0] * b[:, 2],
            a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0],
        ),
        axis=1,
    )


def _best_front_normal(faces: np.ndarray, current: np.ndarray) -> np.ndarray:
    """Unit direction maximizing the minimum dot with all incident unit faces.

    Folded leaf templates stretched by the crown fit can leave a vertex between
    two nearly opposing faces; the fast nudge loop can then stall.  The optimal
    direction is the normalized sum of the active face normals (at most three in
    3D), so enumerate the small active subsets for the few offending vertices.
    """
    k = len(faces)
    if k == 0:
        return current
    best_n = current
    best_m = float((faces @ current).min())
    candidates: list[np.ndarray] = []
    total = faces.sum(axis=0)
    if float(total @ total) > 1e-18:
        candidates.append(total / math.sqrt(float(total @ total)))
    for i in range(k):
        candidates.append(faces[i])
    for i in range(k):
        for j in range(i + 1, k):
            s = faces[i] + faces[j]
            n2 = float(s @ s)
            if n2 > 1e-18:
                candidates.append(s / math.sqrt(n2))
    if k >= 3:
        for i in range(k):
            for j in range(i + 1, k):
                for j3 in range(j + 1, k):
                    a = faces[[i, j, j3]]
                    # Solve a x = 1, then normalize: equal dot on three active faces.
                    det = float(np.linalg.det(a))
                    if abs(det) < 1e-9:
                        continue
                    x = np.linalg.solve(a, np.ones(3, dtype=np.float64))
                    xn = math.sqrt(float(x @ x))
                    if xn > 1e-12:
                        candidates.append(x / xn)
    for n in candidates:
        m = float((faces @ n).min())
        if m > best_m + 1e-12 or (
            abs(m - best_m) <= 1e-12 and float(n @ current) > float(best_n @ current)
        ):
            best_m = m
            best_n = n
    return best_n


def _fix_vc_flat_normals(pos: np.ndarray, nrm: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """Ensure every flat-shaded triangle in a ``vc`` mesh stores its exact winding normal."""
    out = normalize_vec(nrm.astype(np.float64)).astype(np.float32)
    if len(tri) == 0:
        return out
    t = tri.reshape(-1, 3)
    p = pos.astype(np.float64)
    cross = np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])
    area2 = np.linalg.norm(cross, axis=1)
    keep = area2 > 1e-6
    if not np.any(keep):
        return out
    n_tri = out.astype(np.float64)[t[keep]]
    flat = np.abs(n_tri - n_tri[:, :1]).max(axis=(1, 2)) < 1e-5
    if np.any(flat):
        flat_indices = np.flatnonzero(keep)[flat]
        winding = (cross[flat_indices] / area2[flat_indices, None]).astype(np.float32)
        for f_idx, wn in zip(flat_indices, winding, strict=True):
            out[t[f_idx, 0]] = wn
            out[t[f_idx, 1]] = wn
            out[t[f_idx, 2]] = wn
    return out


def _fix_vc_flat_normals_fast(pos: np.ndarray, nrm: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """Vectorised flat-normal pass for detailed canopy wood (#1234)."""
    out = normalize_vec(nrm.astype(np.float64)).astype(np.float32)
    if len(tri) == 0:
        return out
    t = tri.reshape(-1, 3)
    n0 = out[t[:, 0]]
    n1 = out[t[:, 1]]
    n2 = out[t[:, 2]]
    flat = (
        (np.abs(n1 - n0).max(axis=1) < 1e-5)
        & (np.abs(n2 - n0).max(axis=1) < 1e-5)
    )
    if not np.any(flat):
        return out
    tf = t[flat]
    p = pos.astype(np.float64)
    a = p[tf[:, 1]] - p[tf[:, 0]]
    b = p[tf[:, 2]] - p[tf[:, 0]]
    cx = a[:, 1] * b[:, 2] - a[:, 2] * b[:, 1]
    cy = a[:, 2] * b[:, 0] - a[:, 0] * b[:, 2]
    cz = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
    area2 = np.sqrt(cx * cx + cy * cy + cz * cz)
    keep = area2 > 1e-6
    if not np.any(keep):
        return out
    flat_tri = tf[keep]
    winding = (
        np.stack((cx[keep], cy[keep], cz[keep]), axis=1)
        / area2[keep, None]
    ).astype(np.float32)
    # Fancy assignment resolves repeated indices last-write-wins in ascending
    # triangle order, matching the per-triangle loop this replaced (#1234).
    out[flat_tri.ravel()] = np.repeat(winding, 3, axis=0)
    return out


def pin_foliage_spread(
    parts: tuple[MeshPart, ...], *, leaves: int = 4, leaf_limit: int | None = None,
    leaf_vertex_offsets: np.ndarray | None = None,
) -> tuple[MeshPart, ...]:
    """Rotate the FITTED foliage's outermost micro-leaves onto the plan's four axes (#970).

    The fit scales a plant's box to the canopy diameter and then pulls every vertex
    beyond ``REACH_MAX`` back onto the circle. A sparse far crown (LOD2) whose farthest
    leaves sit on diagonals loses spread to that pull: a jasmine at LOD2 came out at
    0.890 of its diameter, a cucumber at 0.874. Four leaves carry the crown's farthest
    vertices; turning each about the item's axis puts them on +x, -x, +y and -y, so
    the fitted box holds its diameter on every seed.

    Applied AFTER the fit: before it, the larger axis-aligned box would make the fit
    scale every leaf down, and a tall LOD2 birch fell below its foliage-coverage gate.
    Rotation keeps every leaf's size, its colour, its sway weight and the triangle
    count; the whole four-vertex leaf turns about the item's axis, so its base slides
    along the crown (at LOD2 the leaf is decorative, not tied to a drawn twig, and the
    four turned leaves are not seen as detached). A concrete-supported climber's wood and
    support plane are untouched: the pin acts on the foliage part only.

    ``leaf_limit`` (#1232): restrict the four turned leaves to the first ``leaf_limit``
    leaves of the fitted foliage buffer, so appended discretionary leaves never move the
    protected reference crown's spread.  ``leaf_vertex_offsets`` (#1236) carries the
    logical organ boundaries for mixed-topology foliage; without it, four-vertex
    diamonds are assumed (the LOD2 proxy path).
    """
    index = next((i for i, part in enumerate(parts) if part.name == PART_FOLIAGE), None)
    if index is None:
        return parts
    mesh = parts[index].mesh
    if mesh.vertex_count == 0:
        return parts
    if leaf_vertex_offsets is not None:
        offsets = np.asarray(leaf_vertex_offsets, dtype=np.int64).reshape(-1)
        if (
            len(offsets) < 2 or offsets[0] != 0
            or int(offsets[-1]) != mesh.vertex_count or np.any(np.diff(offsets) <= 0)
        ):
            return parts
        starts = offsets[:-1]
        counts = np.diff(offsets)
        n_organs = len(starts)
    else:
        if mesh.vertex_count % 4 != 0:
            return parts
        n_organs = mesh.vertex_count // 4
        starts = np.arange(n_organs, dtype=np.int64) * 4
        counts = np.full(n_organs, 4, dtype=np.int64)
    if n_organs < leaves:
        return parts
    pos = mesh.positions.astype(np.float64)
    nrm = mesh.normals.astype(np.float64)
    # The first vertex of every organ is its root; the organ's farthest XY point
    # defines its spread radius.  Emit per-organ bounds without assuming four verts.
    organ_radius = np.hypot(pos[:, 0], pos[:, 1])
    radius = np.maximum.reduceat(organ_radius, starts).astype(np.float64)
    order = np.argsort(radius)[::-1]
    if leaf_limit is not None:
        order = order[order < max(0, int(leaf_limit))]
    chosen = [int(i) for i in order[:leaves] if radius[i] > 1e-6]
    if len(chosen) < leaves:
        return parts
    points, normals = pos.copy(), nrm.copy()
    for leaf, axis in zip(chosen, (0.0, math.pi, 0.5 * math.pi, -0.5 * math.pi),
                          strict=True):
        s0 = int(starts[leaf])
        s1 = s0 + int(counts[leaf])
        verts = points[s0:s1]
        farthest = int(np.argmax(np.hypot(verts[:, 0], verts[:, 1])))
        angle = math.atan2(float(verts[farthest, 1]), float(verts[farthest, 0]))
        delta = axis - angle
        if abs(delta) < 1e-12:
            continue
        c, s = math.cos(delta), math.sin(delta)
        x, y = verts[:, 0].copy(), verts[:, 1].copy()
        verts[:, 0] = x * c - y * s
        verts[:, 1] = x * s + y * c
        nx, ny = normals[s0:s1, 0].copy(), normals[s0:s1, 1].copy()
        normals[s0:s1, 0] = nx * c - ny * s
        normals[s0:s1, 1] = nx * s + ny * c
    turned = Mesh.from_arrays(
        points.reshape(-1, 3), normalize_vec(normals.reshape(-1, 3)),
        mesh.colors, mesh.uvs, mesh.indices,
    )
    return (*parts[:index], replace(parts[index], mesh=turned), *parts[index + 1:])


def fit_forged_parts(
    wood: RawGeo,
    foliage: RawGeo,
    accents: RawGeo,
    height_cm: float,
    radius_cm: float,
    *,
    structural_height: bool = False,
    preserve_horizontal_frame: bool = False,
    anchor_weight: float = 0.0,
    reach_max: float = REACH_MAX,
    accents_name: str = PART_ACCENTS,
    frame_vertices: int | None = None,
    collar_share: float = 0.18,
    smooth_collar: bool = False,
    raw_out: dict[str, RawGeo] | None = None,
) -> tuple[MeshPart, ...]:
    """Fit ``(wood, foliage, accents)`` to ``height_cm`` and ``radius_cm`` and wrap as ``MeshPart``s.

    ``anchor_weight`` (0..1): how far the bounding-box centre moves to (0, 0) instead of
    centring the crown (a leaning recipe, #1040). 0 is the centred fit, byte-identical to
    a plant with no lean; 1 keeps the trunk base at the origin. The horizontal scale is
    always the span fit, so the crown keeps its planned diameter; only the offset changes.
    Whatever the weight, every vertex stays within ``reach_max`` of ``radius_cm`` from the
    origin (``REACH_MAX`` 4 % for a centred plant; a leaning recipe passes
    ``LEAN_REACH_MAX`` 10 %, FR-3D-PLANT-02's envelope).

    ``accents_name``: the third part's name - ``"flowers"`` when a builder places its own
    flowers inside the fit (a bulb's scapes, a sunflower's heads: #940), so the season
    shows and hides them like any plant's flowers.

    ``frame_vertices`` (#1232): when given, only the first ``frame_vertices`` vertices
    of the foliage part define the fit frame; appended discretionary leaves are still
    transformed and clamped to the frame, so the protected crown and wood keep the exact
    positions they had without extra detail.

    ``collar_share`` (#1242): the height share over which the horizontal centring
    blends from anchored (z = 0) to the crown offset. A conifer spreads this over the
    lower half of the plant with ``smooth_collar``: cubic smoothstep easing (zero
    slope at both ends) applies to wood and foliage alike, so the trunk leaves the
    ground vertically and curves gently into the crown axis without a base dogleg
    while low boughs keep their branch wood exactly aligned. A non-positive
    ``collar_share`` disables the ramp: wood translates rigidly with the foliage,
    keeping a short basal rosette stem vertical under its shifted leaf bases.

    ``raw_out``: optional mapping that receives the fitted ``RawGeo`` copy of each part
    (keyed by part name).  This keeps per-organ metadata (roots, offsets, groups) for
    diagnostics and accent anchoring without changing the public ``MeshPart`` contract."""
    raw_list = [
        (PART_WOOD, "vc", wood),
        (PART_FOLIAGE, "foliage", foliage),
        (accents_name, "vc", accents),
    ]
    non_empty = [(name, mat, g.copy()) for name, mat, g in raw_list if g.vertex_count > 0 and g.triangle_count > 0]
    if not non_empty:
        return ()

    all_pos = np.concatenate([g.pos for _, _, g in non_empty], axis=0)
    if frame_vertices is not None:
        # #1232: discretionary extra leaves appended after the reference crown do not
        # move the fit frame; the protected crown and wood keep their original bounds.
        frame_parts = []
        limit = max(0, int(frame_vertices))
        for name, _mat, geo in non_empty:
            if name == PART_FOLIAGE and 0 < limit < geo.vertex_count:
                frame_parts.append(geo.pos[:limit])
            else:
                frame_parts.append(geo.pos)
        bounds_pos = np.concatenate(frame_parts, axis=0)
    else:
        bounds_pos = all_pos
    z_min = float(bounds_pos[:, 2].min())
    z_max = float(bounds_pos[:, 2].max())
    if structural_height and wood.vertex_count:
        # The structural skeleton owns the common frame. Scaling wood alone
        # moves the twigs away from their leaves and exposes bare summer spikes.
        # Leaves beyond that frame are trimmed at the final ground/top bounds.
        z_min = float(wood.pos[:, 2].min())
        z_max = float(wood.pos[:, 2].max())
    z_span = max(z_max - z_min, 1e-4)
    sz = float(height_cm) / z_span

    # Compute horizontal bounds from upper 85% of plant so crown is centred on (0, 0)
    # while the trunk base stays anchored near (0, 0).
    x_min = float(bounds_pos[:, 0].min())
    x_max = float(bounds_pos[:, 0].max())
    y_min = float(bounds_pos[:, 1].min())
    y_max = float(bounds_pos[:, 1].max())
    cx = 0.5 * (x_min + x_max)
    cy = 0.5 * (y_min + y_max)
    span_x = x_max - x_min
    span_y = y_max - y_min
    xy_span = max(span_x, span_y, 1e-4)
    target_diameter = 2.0 * float(radius_cm)
    sxy = target_diameter / xy_span
    anchor = min(max(float(anchor_weight), 0.0), 1.0)
    if anchor > 0.0:
        # A leaning crown (a recipe's lobe bias): the horizontal scale stays the span fit,
        # so the crown keeps its planned diameter (FR-3D-PLANT-02), and the bounding-box
        # centre moves towards (0, 0) so the trunk base stays at the origin. The source
        # shift is bounded (``skeleton.LEAN_OFFSET_SHARE``) so the far side stays inside
        # the FR's 10 % envelope. Linear in the weight, so a tiny lean changes the fit by
        # a tiny amount.
        cx *= 1.0 - anchor
        cy *= 1.0 - anchor
    if preserve_horizontal_frame:
        # A trained climber already occupies a measured support plane relative
        # to its anchor. Recentering or uniformly scaling it loses that plane.
        cx = cy = 0.0
        sxy = 1.0
    inv_scale = np.array([1.0 / max(sxy, 1e-5), 1.0 / max(sxy, 1e-5), 1.0 / max(sz, 1e-5)], dtype=np.float32)

    # A leaning recipe's measured reach is checked without tolerance, so keep a tiny
    # margin for the float32 rounding of the clamp itself.
    limit_r = float(radius_cm) * float(reach_max) * (0.99999 if anchor > 0.0 else 1.0)
    parts: list[MeshPart] = []

    for name, mat, geo in non_empty:
        p = geo.pos.copy()
        p[:, 2] = (p[:, 2] - z_min) * sz
        collar_deriv: np.ndarray | None = None
        leaf_metadata = (
            name == PART_FOLIAGE and geo.leaf_vertex_offsets is not None
            and geo.root_vertex_indices is not None
        )
        # Smoothly blend horizontal centring above ground so trunk base doesn't jump
        # off-centre. With ``smooth_collar`` every part follows the same eased blend so
        # a conifer's low boughs stay attached to the wood that carries them (#1242).
        # For a canopy with shoot-attached foliage (#1233), each leaf organ follows
        # the exact collar shift of its own root so no low leaf separates from its
        # branch when the wood and crown centre differ; the same eased (smoothstep)
        # root shift applies when the cherry collar spans 0.42H (#1233-1237).
        if (name == PART_WOOD or (smooth_collar and not leaf_metadata)) and collar_share > 0.0:
            raw_collar = p[:, 2] / max(float(height_cm) * collar_share, 1e-3)
            collar = np.clip(raw_collar, 0.0, 1.0)
            slope = ((raw_collar > 0.0) & (raw_collar < 1.0)).astype(np.float64) / max(
                float(height_cm) * collar_share, 1e-3
            )
            if smooth_collar:
                slope = slope * 6.0 * collar * (1.0 - collar)
                collar = collar * collar * (3.0 - 2.0 * collar)
            collar_deriv = slope
            p[:, 0] = (p[:, 0] - cx * collar) * sxy
            p[:, 1] = (p[:, 1] - cy * collar) * sxy
        elif leaf_metadata and collar_share > 0.0:
            offsets = np.asarray(geo.leaf_vertex_offsets, dtype=np.int64).reshape(-1)
            roots = np.asarray(geo.root_vertex_indices, dtype=np.int64).reshape(-1)
            if len(offsets) >= 2 and len(roots) == len(offsets) - 1:
                organ_idx = np.repeat(
                    np.arange(len(roots), dtype=np.int64), np.diff(offsets)
                )
                if len(organ_idx) == len(p):
                    root_z = p[roots, 2]
                    collar_root = np.clip(
                        root_z / max(float(height_cm) * collar_share, 1e-3), 0.0, 1.0
                    )
                    if smooth_collar:
                        collar_root = collar_root * collar_root * (3.0 - 2.0 * collar_root)
                    shift = collar_root[organ_idx]
                    p[:, 0] = (p[:, 0] - cx * shift) * sxy
                    p[:, 1] = (p[:, 1] - cy * shift) * sxy
                else:
                    p[:, 0] = (p[:, 0] - cx) * sxy
                    p[:, 1] = (p[:, 1] - cy) * sxy
            else:
                p[:, 0] = (p[:, 0] - cx) * sxy
                p[:, 1] = (p[:, 1] - cy) * sxy
        else:
            p[:, 0] = (p[:, 0] - cx) * sxy
            p[:, 1] = (p[:, 1] - cy) * sxy

        # Clamp any stray leaf/twig tips outside REACH_MAX * radius_cm
        r = np.hypot(p[:, 0], p[:, 1])
        far = r > limit_r
        if np.any(far):
            factor = limit_r / np.maximum(r[far], 1e-6)
            p[far, 0] *= factor
            p[far, 1] *= factor

        p[:, 2] = np.clip(p[:, 2], 0.0, float(height_cm))
        geo.pos = p.astype(np.float32)
        if (
            name == PART_FOLIAGE and geo.root_vertex_indices is not None
            and len(geo.root_vertex_indices) > 0
        ):
            roots_idx = np.asarray(geo.root_vertex_indices, dtype=np.int64)
            if int(roots_idx.max()) < len(geo.pos):
                geo.root_positions = geo.pos[roots_idx].copy()

        if name == PART_WOOD:
            geo.uv = np.zeros((len(geo.pos), 2), dtype=np.float32)
        else:
            geo.uv = geo.uv.copy()
            # A leaf/blade carries its sway weight in UV.x; a seasonal flower/fruit
            # keeps UV.x = 0 and only its phase in UV.y (core.scene3d.mesh.UV_CONTRACT).
            if name not in SEASONAL_PARTS:
                geo.uv[:, 0] = np.clip(
                    geo.pos[:, 2] / max(float(height_cm), 1e-6), 0.0, 1.0
                )
            geo.uv[:, 1] = np.clip(geo.uv[:, 1], 0.0, 0.999999)

        if name == PART_WOOD and geo.detailed_wood and collar_deriv is not None:
            raw_nrm = geo.nrm.astype(np.float64)
            shear_nrm = raw_nrm * inv_scale[None, :]
            # The trunk collar shears x/y with z; transform normals by the full
            # deformation Jacobian so shaded faces stay consistent with their winding.
            shear_nrm[:, 2] += (
                cx * raw_nrm[:, 0] + cy * raw_nrm[:, 1]
            ) * collar_deriv
            scaled_nrm = normalize_vec(shear_nrm).astype(np.float32)
        else:
            # Keep the legacy float32 multiply before normalize so control paths
            # (palm, grass, head, bulb and non-detailed parts) stay byte-identical.
            scaled_nrm = normalize_vec(geo.nrm * inv_scale[None, :]).astype(np.float32)
        if mat == "vc":
            if geo.detailed_wood:
                geo.nrm = _fix_vc_flat_normals_fast(geo.pos, scaled_nrm, geo.tri)
            else:
                geo.nrm = _fix_vc_flat_normals(geo.pos, scaled_nrm, geo.tri)
        else:
            geo.nrm = scaled_nrm
        if ((name == PART_WOOD and geo.detailed_wood) or (
            name == PART_FOLIAGE and mat == "foliage"
            and geo.leaf_vertex_offsets is not None
        )) and len(geo.tri):
            # #1234/#1236: the fit's reach clamp can compress a far organ anisotropically
            # and flip a sliver face against its shading normal. Reconcile every face's
            # winding with its vertex normals so fold/shadow passes keep one orientation.
            t = geo.tri.reshape(-1, 3)
            p64 = geo.pos.astype(np.float64)
            p0 = p64[t[:, 0]]
            p1 = p64[t[:, 1]]
            p2 = p64[t[:, 2]]
            a = p1 - p0
            b = p2 - p0
            face = np.empty((len(t), 3), dtype=np.float64)
            face[:, 0] = a[:, 1] * b[:, 2] - a[:, 2] * b[:, 1]
            face[:, 1] = a[:, 2] * b[:, 0] - a[:, 0] * b[:, 2]
            face[:, 2] = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
            n_tri = geo.nrm[t]
            mean_n = (n_tri[:, 0] + n_tri[:, 1] + n_tri[:, 2]) / 3.0
            bad = (
                face[:, 0] * mean_n[:, 0]
                + face[:, 1] * mean_n[:, 1]
                + face[:, 2] * mean_n[:, 2]
            ) < 0.0
            flipped = bool(np.any(bad))
            if flipped:
                fixed = t.copy()
                fixed[bad, 1], fixed[bad, 2] = t[bad, 2], t[bad, 1]
                geo.tri = fixed.astype(geo.tri.dtype)
                t = geo.tri.reshape(-1, 3)
                face[bad] = -face[bad]
            if name == PART_FOLIAGE:
                # A compressed sliver can leave one corner's normal in the back
                # hemisphere of its face; nudge only those corners toward the face
                # (#1236 folded normals must agree with winding).  The fitted
                # triangle frame never changes during the normal nudges, so its face
                # cross, area and unit direction are hoisted out of the loop.
                n64 = geo.nrm.astype(np.float64)
                t = geo.tri.reshape(-1, 3).astype(np.int64)
                n_quick = n_tri
                if flipped:
                    n_quick = n_tri.copy()
                    n_quick[bad, 1] = n_tri[bad, 2]
                    n_quick[bad, 2] = n_tri[bad, 1]
                quick_dots = (
                    face[:, 0, None] * n_quick[:, :, 0]
                    + face[:, 1, None] * n_quick[:, :, 1]
                    + face[:, 2, None] * n_quick[:, :, 2]
                )
                if bool(np.all(quick_dots > 1e-9)):
                    # Comfortably front-facing everywhere: the exact unit-face test
                    # below would break on its first pass.  Keep the same final
                    # normalization of the fitted normals.
                    geo.nrm = normalize_vec(n64).astype(np.float32)
                else:
                    area = np.sqrt(
                        face[:, 0] * face[:, 0] + face[:, 1] * face[:, 1]
                        + face[:, 2] * face[:, 2]
                    )
                    valid = area > 1e-9
                    unit = face / np.maximum(area[:, None], 1e-12)
                    u0 = unit[:, None, 0]
                    u1 = unit[:, None, 1]
                    u2 = unit[:, None, 2]
                    u_broadcast = np.broadcast_to(
                        unit[:, None, :], (len(t), 3, 3)
                    )
                    for _iteration in range(3):
                        n_sel = n64[t]
                        dots = (
                            u0 * n_sel[:, :, 0]
                            + u1 * n_sel[:, :, 1]
                            + u2 * n_sel[:, :, 2]
                        )
                        corner_bad = (dots < 0.0) & valid[:, None]
                        if not np.any(corner_bad):
                            break
                        sel = t[corner_bad]
                        weights = u_broadcast[corner_bad]
                        corr = np.empty_like(n64)
                        for axis in range(3):
                            corr[:, axis] = np.bincount(
                                sel.reshape(-1),
                                weights=weights[:, axis],
                                minlength=len(n64),
                            )
                        corr *= 0.5
                        corr += n64
                        n64 = normalize_vec(corr)
                    n_sel = n64[t]
                    dots = (
                        u0 * n_sel[:, :, 0]
                        + u1 * n_sel[:, :, 1]
                        + u2 * n_sel[:, :, 2]
                    )
                    corner_bad = (dots <= 1e-2) & valid[:, None]
                    if np.any(corner_bad):
                        bad_verts = np.unique(t[corner_bad])
                        for vidx in bad_verts:
                            inc = (
                                ((t[:, 0] == vidx) | (t[:, 1] == vidx)
                                 | (t[:, 2] == vidx))
                                & valid
                            )
                            n64[int(vidx)] = _best_front_normal(
                                unit[inc], n64[int(vidx)],
                            )
                    geo.nrm = normalize_vec(n64).astype(np.float32)

        # ``raw_out`` exposes the fitted copies for logical root/anchor diagnostics (#1233,
        # #1236): fitted foliage keeps its organ offsets and updated ``root_positions``.
        if raw_out is not None:
            raw_out[name] = geo.copy()
        parts.append(
            MeshPart(
                mesh=geo.to_mesh(),
                material_kind=mat,
                casts_shadow=True,
                tinted=False,
                name=name,
                # #888: wood is bark (matte); the default surface mirrored the sky
                surface=BARK_SURFACE if name == PART_WOOD else "",
            )
        )

    return tuple(parts)


def _rasterize_projection(
    parts: Sequence[MeshPart],
    axis_h: int,
    radius_cm: float,
    height_cm: float,
    grid_size: int,
) -> np.ndarray:
    """Rasterize triangles of ``parts`` projected onto ``(axis_h, z)`` into a boolean grid."""
    grid = np.zeros((grid_size, grid_size), dtype=bool)
    r_lim = max(float(radius_cm) * 1.05, 1.0)
    h_lim = max(float(height_cm), 1.0)

    # Sample each triangle with a dense barycentric point lattice so both large
    # limb triangles and small micro-leaves register accurately on the silhouette grid.
    u_steps = np.linspace(0.0, 1.0, 7)
    bary: list[tuple[float, float, float]] = []
    for u in u_steps:
        for v in u_steps:
            if u + v <= 1.0 + 1e-6:
                bary.append((u, v, max(0.0, 1.0 - u - v)))
    b_arr = np.asarray(bary, dtype=np.float64)  # (B, 3)

    for part in parts:
        m = part.mesh
        if m.triangle_count == 0:
            continue
        pos = m.positions.astype(np.float64)
        tri = m.indices
        p0 = pos[tri[:, 0]]
        p1 = pos[tri[:, 1]]
        p2 = pos[tri[:, 2]]
        # (T, B, 2)
        hx = (
            b_arr[None, :, 0] * p0[:, None, axis_h]
            + b_arr[None, :, 1] * p1[:, None, axis_h]
            + b_arr[None, :, 2] * p2[:, None, axis_h]
        ).ravel()
        hz = (
            b_arr[None, :, 0] * p0[:, None, 2]
            + b_arr[None, :, 1] * p1[:, None, 2]
            + b_arr[None, :, 2] * p2[:, None, 2]
        ).ravel()

        ix = np.clip(((hx + r_lim) / (2.0 * r_lim) * grid_size).astype(np.int32), 0, grid_size - 1)
        iz = np.clip((hz / h_lim * grid_size).astype(np.int32), 0, grid_size - 1)
        grid[iz, ix] = True

    return grid


def silhouette_iou(
    parts_a: Sequence[MeshPart],
    parts_b: Sequence[MeshPart],
    height_cm: float,
    radius_cm: float,
    *,
    grid_size: int = 64,
) -> float:
    """Compute the mean orthographic silhouette IoU (front XZ + side YZ) between two meshes."""
    ious: list[float] = []
    for axis_h in (0, 1):
        ga = _rasterize_projection(parts_a, axis_h, radius_cm, height_cm, grid_size)
        gb = _rasterize_projection(parts_b, axis_h, radius_cm, height_cm, grid_size)
        inter = int(np.count_nonzero(ga & gb))
        union = int(np.count_nonzero(ga | gb))
        ious.append(inter / max(union, 1))
    return float(sum(ious) / len(ious))


__all__ = [
    "PART_ACCENTS",
    "PART_FOLIAGE",
    "PART_WOOD",
    "LEAN_ANCHOR_FULL",
    "LEAN_REACH_MAX",
    "REACH_MAX",
    "fit_forged_parts",
    "lean_anchor_weight",
    "pin_foliage_spread",
    "silhouette_iou",
]
