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


def pin_foliage_spread(
    parts: tuple[MeshPart, ...], *, leaves: int = 4, leaf_limit: int | None = None,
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
    protected reference crown's spread.
    """
    index = next((i for i, part in enumerate(parts) if part.name == PART_FOLIAGE), None)
    if index is None:
        return parts
    mesh = parts[index].mesh
    if mesh.vertex_count == 0 or mesh.vertex_count % 4 != 0:
        return parts
    pos = mesh.positions.astype(np.float64).reshape(-1, 4, 3)
    nrm = mesh.normals.astype(np.float64).reshape(-1, 4, 3)
    radius = np.hypot(pos[..., 0], pos[..., 1]).max(axis=1)
    order = np.argsort(radius)[::-1]
    if leaf_limit is not None:
        order = order[order < max(0, int(leaf_limit))]
    chosen = [int(i) for i in order[:leaves] if radius[i] > 1e-6]
    if len(chosen) < leaves:
        return parts
    points, normals = pos.copy(), nrm.copy()
    for leaf, axis in zip(chosen, (0.0, math.pi, 0.5 * math.pi, -0.5 * math.pi),
                          strict=True):
        verts = points[leaf]
        farthest = int(np.argmax(np.hypot(verts[:, 0], verts[:, 1])))
        angle = math.atan2(float(verts[farthest, 1]), float(verts[farthest, 0]))
        delta = axis - angle
        if abs(delta) < 1e-12:
            continue
        c, s = math.cos(delta), math.sin(delta)
        x, y = verts[:, 0].copy(), verts[:, 1].copy()
        verts[:, 0] = x * c - y * s
        verts[:, 1] = x * s + y * c
        nx, ny = normals[leaf][:, 0].copy(), normals[leaf][:, 1].copy()
        normals[leaf][:, 0] = nx * c - ny * s
        normals[leaf][:, 1] = nx * s + ny * c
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
    keeping a short basal rosette stem vertical under its shifted leaf bases."""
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
        # Smoothly blend horizontal centring above ground so trunk base doesn't jump
        # off-centre. With ``smooth_collar`` every part follows the same eased blend so
        # a conifer's low boughs stay attached to the wood that carries them.
        if (name == PART_WOOD or smooth_collar) and collar_share > 0.0:
            collar = np.clip(p[:, 2] / max(float(height_cm) * collar_share, 1e-3), 0.0, 1.0)
            if smooth_collar:
                collar = collar * collar * (3.0 - 2.0 * collar)
            p[:, 0] = (p[:, 0] - cx * collar) * sxy
            p[:, 1] = (p[:, 1] - cy * collar) * sxy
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

        scaled_nrm = normalize_vec(geo.nrm * inv_scale[None, :]).astype(np.float32)
        if mat == "vc":
            geo.nrm = _fix_vc_flat_normals(geo.pos, scaled_nrm, geo.tri)
        else:
            geo.nrm = scaled_nrm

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
