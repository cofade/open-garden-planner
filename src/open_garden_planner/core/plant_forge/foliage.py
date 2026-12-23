"""Foliage micro-leaf geometry and 2D-palette colour synthesis for Plant Forge (Phase 17 L3.1, #387).

All geometry is plain NumPy in the SCENE frame (x = East, y = North, z = up, cm).
No alpha cards: leaves are 4-vertex / 2-triangle (or 6-vertex / 4-triangle lobed/cupped)
geometric micro-leaves with normals spherized toward the crown centre so crowns shade as
cohesive volumes, and ``uv.u`` carrying wind sway weight ``0..1`` while ``uv.v`` carries
the per-leaf wind phase ``0..1``.

Qt-free: standard library + NumPy only.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from ..plant_art import DEFAULT_PALETTE, PALETTES, SpriteRef, has_recipe, recipe_for
from ..scene3d.builders.plants import FOLIAGE_TIP_WEIGHT
from ..scene3d.mesh import Mesh

#: The original coarse leaf template: one diamond leaf is 4 vertices / 2 triangles (#1232).
#: ``REFERENCE_LEAF_TRIANGLES`` stays fixed for baseline crown estimates; a later leaf
#: template may raise ``LEAF_TRIANGLES`` without changing that baseline count.
REFERENCE_LEAF_TRIANGLES: int = 2
LEAF_TRIANGLES: int = REFERENCE_LEAF_TRIANGLES
LEAF_VERTICES: int = 4


def crown_surface_cm2(height_cm: float, radius_cm: float, trunk_share: float) -> float:
    """The crown's outer surface (cm²): the ellipsoid of the plant's radius and of half
    the height above its clear trunk, by Knud Thomsen's approximation (p=1.6075).
    Leaves (``crown_leaf_budget``) and flowers (``accents.blossom_count``) count by it."""
    rz = max(height_cm * (1.0 - trunk_share) * 0.5, 1.0)
    p = 1.6075
    return float(4.0 * math.pi * ((radius_cm**(2*p) + 2*(radius_cm*rz)**p) / 3)**(1/p))


def crown_leaf_budget(
    height_cm: float, radius_cm: float, trunk_share: float,
    leaf_length: float, width_ratio: float, max_leaves: int,
) -> tuple[int, float]:
    """Preserve 1.6 crown-surface areas of leaves within a triangle budget.

    The crown's surface is ``crown_surface_cm2``.
    A diamond leaf has area length*width/2. Prefer more leaves, then enlarge
    them when a distant LOD cannot afford the count; never thin the crown.
    """
    surface = crown_surface_cm2(height_cm, radius_cm, trunk_share)
    target = 1.6 * surface
    leaf_area = 0.5 * leaf_length**2 * width_ratio
    wanted = max(1, math.ceil(target / max(leaf_area, 1e-6)))
    count = min(wanted, max(1, max_leaves))
    length = max(leaf_length, math.sqrt(2.0 * target / (count * width_ratio)))
    return count, length


def crown_leaf_area_cm2(count: int, length_cm: float, width_ratio: float) -> float:
    """Planned diamond-leaf area (cm²) for ``count`` leaves of ``length_cm``."""
    return max(0, int(count)) * 0.5 * max(float(length_cm), 0.0) ** 2 * max(
        float(width_ratio), 0.0
    )


@dataclass
class RawGeo:
    """Mutable scene-frame triangle mesh buffers before final ``MeshPart`` assembly.

    ``root_vertex_indices`` / ``root_positions`` / ``leaf_vertex_offsets`` are optional
    logical-organ metadata used by the canopy emitter and its attachment tests (#1233,
    #1236).  They are never uploaded to the GPU: ``to_mesh`` ignores them and the final
    ``MeshPart`` keeps only the documented vertex arrays.
    """

    pos: np.ndarray  # (V, 3) float32
    nrm: np.ndarray  # (V, 3) float32
    col: np.ndarray  # (V, 4) float32 linear RGBA
    uv: np.ndarray   # (V, 2) float32
    tri: np.ndarray  # (T, 3) uint32
    root_vertex_indices: np.ndarray | None = None  # (L,) int64, vertex index of each organ root
    root_positions: np.ndarray | None = None       # (L, 3) float32, pre-fit local root positions
    parent_indices: np.ndarray | None = None       # (L,) int64, caller-defined parent/shoot id
    template_ids: np.ndarray | None = None         # (L,) int16, template index per organ
    leaf_vertex_offsets: np.ndarray | None = None  # (L + 1,) int64, CSR vertex offsets
    group_ids: np.ndarray | None = None            # (L,) int64, limb/spray group per organ
    detailed_wood: bool = False                    # #1234 fitted-normal/winding marker (LOD0/1)

    @property
    def vertex_count(self) -> int:
        return int(len(self.pos))

    @property
    def triangle_count(self) -> int:
        return int(len(self.tri))

    def copy(self) -> RawGeo:
        return RawGeo(
            self.pos.copy(),
            self.nrm.copy(),
            self.col.copy(),
            self.uv.copy(),
            self.tri.copy(),
            None if self.root_vertex_indices is None else self.root_vertex_indices.copy(),
            None if self.root_positions is None else self.root_positions.copy(),
            None if self.parent_indices is None else self.parent_indices.copy(),
            None if self.template_ids is None else self.template_ids.copy(),
            None if self.leaf_vertex_offsets is None else self.leaf_vertex_offsets.copy(),
            None if self.group_ids is None else self.group_ids.copy(),
            self.detailed_wood,
        )

    def to_mesh(self) -> Mesh:
        return Mesh.from_arrays(self.pos, self.nrm, self.col, self.uv, self.tri)


def empty_geo() -> RawGeo:
    """Return an empty ``RawGeo``."""
    return RawGeo(
        np.zeros((0, 3), dtype=np.float32),
        np.zeros((0, 3), dtype=np.float32),
        np.zeros((0, 4), dtype=np.float32),
        np.zeros((0, 2), dtype=np.float32),
        np.zeros((0, 3), dtype=np.uint32),
    )


def concat_geo(parts: Sequence[RawGeo]) -> RawGeo:
    """Concatenate non-empty ``RawGeo`` parts into a single ``RawGeo``."""
    non_empty = [p for p in parts if p.vertex_count > 0 and p.triangle_count > 0]
    if not non_empty:
        return empty_geo()
    if len(non_empty) == 1:
        return non_empty[0].copy()
    offsets = np.cumsum([0] + [p.vertex_count for p in non_empty[:-1]], dtype=np.uint32)
    out = RawGeo(
        pos=np.concatenate([p.pos for p in non_empty], axis=0).astype(np.float32, copy=False),
        nrm=np.concatenate([p.nrm for p in non_empty], axis=0).astype(np.float32, copy=False),
        col=np.concatenate([p.col for p in non_empty], axis=0).astype(np.float32, copy=False),
        uv=np.concatenate([p.uv for p in non_empty], axis=0).astype(np.float32, copy=False),
        tri=np.concatenate(
            [p.tri + offset for p, offset in zip(non_empty, offsets, strict=True)],
            axis=0,
        ).astype(np.uint32, copy=False),
        detailed_wood=any(p.detailed_wood for p in non_empty),
    )
    # Logical organ metadata survives a lossless concat; mixed old/new parts drop it.
    if all(p.leaf_vertex_offsets is not None and p.root_vertex_indices is not None
           and p.root_positions is not None and p.template_ids is not None
           for p in non_empty):
        v_offsets = np.cumsum([0] + [p.vertex_count for p in non_empty], dtype=np.int64)
        combined_offsets: list[int] = []
        for p, offset in zip(non_empty, v_offsets[:-1], strict=True):
            assert p.leaf_vertex_offsets is not None
            local = p.leaf_vertex_offsets.astype(np.int64)
            if not combined_offsets:
                combined_offsets.extend(int(v) for v in local)
            else:
                combined_offsets.extend(int(v) + int(offset) for v in local[1:])
        starts = np.asarray(combined_offsets, dtype=np.int64)
        out.leaf_vertex_offsets = starts
        root_chunks = []
        for p, offset in zip(non_empty, v_offsets[:-1], strict=True):
            assert p.root_vertex_indices is not None
            root_chunks.append(p.root_vertex_indices + int(offset))
        out.root_vertex_indices = np.concatenate(root_chunks)
        out.root_positions = np.concatenate([p.root_positions for p in non_empty], axis=0)
        out.template_ids = np.concatenate([p.template_ids for p in non_empty])
        if all(p.parent_indices is not None for p in non_empty):
            out.parent_indices = np.concatenate([p.parent_indices for p in non_empty])
        if all(p.group_ids is not None for p in non_empty):
            out.group_ids = np.concatenate([p.group_ids for p in non_empty])
    return out


def _row_norms(v: np.ndarray) -> np.ndarray:
    """Euclidean row norms for the canopy batch emitter's float64 arrays.

    The explicit three-term sum avoids BLAS dispatch inside ``batched_leaves``
    (#1233-#1237) but can differ from ``np.linalg.norm`` by an ulp, so the
    shared ``normalize_vec`` keeps ``np.linalg.norm`` for byte-identical control
    paths.
    """
    arr = np.asarray(v)
    if arr.dtype == np.float64 and arr.ndim >= 1 and arr.shape[-1] == 3:
        return np.asarray(np.sqrt(
            arr[..., 0] * arr[..., 0]
            + arr[..., 1] * arr[..., 1]
            + arr[..., 2] * arr[..., 2]
        ))[..., None]
    return np.asarray(np.linalg.norm(arr, axis=-1, keepdims=True))


def normalize_vec(v: np.ndarray) -> np.ndarray:
    """Normalise row vectors ``(..., 3)`` safely."""
    norm = np.linalg.norm(v, axis=-1, keepdims=True)
    return np.asarray(v / np.maximum(norm, 1e-9), dtype=np.float64)


def _srgb_hex_to_rgb01(hex_str: str) -> np.ndarray:
    h = hex_str.lstrip("#")
    return np.array([int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)], dtype=np.float64) / 255.0


def _srgb01_to_linear(srgb: np.ndarray) -> np.ndarray:
    return np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)


def palette_leaf_colors(
    palette_name: str,
    sprite: SpriteRef | None,
    height_frac: np.ndarray,
    depth_frac: np.ndarray,
    rng: np.random.Generator,
) -> np.ndarray:
    """Synthesise linear RGBA colours ``(N, 4)`` anchored to the 2D sprite palette.

    Mixes palette anchors in sRGB (matching SVG linear/radial gradients) with
    mean tip weight ``FOLIAGE_TIP_WEIGHT[archetype]``, then converts to linear
    light so the mean sRGB foliage hue stays within 10° of the 2D sprite across
    all 130 recipes.
    """
    pal = PALETTES.get(palette_name, PALETTES[DEFAULT_PALETTE])
    t0 = _srgb_hex_to_rgb01(pal["t0"])
    t1 = _srgb_hex_to_rgb01(pal["t1"])
    b0 = _srgb_hex_to_rgb01(pal["b0"])
    b1 = _srgb_hex_to_rgb01(pal["b1"])

    n = len(height_frac)
    if n == 0:
        return np.zeros((0, 4), dtype=np.float32)

    archetype = (
        str(recipe_for(sprite).get("a", "canopy"))
        if sprite is not None and has_recipe(sprite)
        else "canopy"
    )
    target_tip = float(FOLIAGE_TIP_WEIGHT.get(archetype, 0.43))

    hf = np.clip(np.asarray(height_frac, dtype=np.float64), 0.0, 1.0)
    df = np.clip(np.asarray(depth_frac, dtype=np.float64), 0.0, 1.0)
    exposure = 0.5 * hf + 0.5 * df
    tip = np.clip(target_tip + 0.65 * (exposure - float(exposure.mean())), 0.0, 1.0)
    tip = np.clip(tip + (target_tip - float(tip.mean())), 0.0, 1.0)[:, None]

    tone = rng.uniform(0.15, 0.85, size=(n, 1))
    base_srgb = b0[None, :] + (b1 - b0)[None, :] * tone
    tip_srgb = t0[None, :] + (t1 - t0)[None, :] * tone
    srgb = base_srgb + (tip_srgb - base_srgb) * tip

    # Hue-neutral value shade in sRGB (stays within [40..240]/255 albedo range and preserves hue)
    shade = (0.86 + 0.14 * df)[:, None] * rng.uniform(0.96, 1.04, size=(n, 1))
    shade /= max(float(shade.mean()), 1e-6)
    srgb = np.clip(srgb * np.clip(shade, 0.82, 1.08), 42.0 / 255.0, 235.0 / 255.0)
    lin = np.clip(_srgb01_to_linear(srgb), 0.0, 1.0)

    out = np.ones((n, 4), dtype=np.float32)
    out[:, :3] = lin.astype(np.float32)
    return out


def micro_leaves(
    positions: np.ndarray,
    outward: np.ndarray,
    length: np.ndarray | float,
    width: np.ndarray | float,
    colors: np.ndarray,
    rng: np.random.Generator,
    *,
    center: np.ndarray | None = None,
    spherize: float = 0.72,
    droop: float = 0.15,
    cup: float = 0.0,
) -> RawGeo:
    """Build 4-vertex / 2-triangle diamond/ovate micro-leaves at ``positions``.

    Normals are blended toward ``positions - center`` (normal spherization) so
    canopies shade smoothly while keeping individual leaf silhouettes.
    """
    pts = np.asarray(positions, dtype=np.float64).reshape(-1, 3)
    k = len(pts)
    if k == 0:
        return empty_geo()

    out = np.asarray(outward, dtype=np.float64).reshape(k, 3)
    n0 = normalize_vec(out + rng.normal(0.0, 0.28, size=(k, 3)))
    rnd = normalize_vec(rng.normal(0.0, 1.0, size=(k, 3)))
    along = normalize_vec(rnd - (rnd * n0).sum(axis=1, keepdims=True) * n0)
    along = normalize_vec(along - np.array([0.0, 0.0, float(droop)], dtype=np.float64))
    side = normalize_vec(np.cross(along, n0))

    ln = np.broadcast_to(np.asarray(length, dtype=np.float64).reshape(-1), (k,))[:, None]
    wd = np.broadcast_to(np.asarray(width, dtype=np.float64).reshape(-1), (k,))[:, None]

    v0 = pts
    mid = pts + along * (ln * 0.46) + n0 * (ln * float(cup))
    v1 = mid + side * (wd * 0.5)
    v2 = pts + along * ln
    v3 = mid - side * (wd * 0.5)

    # Ensure every leaf triangle's winding matches its outward normal n0
    cross = np.cross(v1 - v0, v2 - v0)
    flip = (cross * n0).sum(axis=1) < 0.0
    if np.any(flip):
        v1_f = v1[flip].copy()
        v1[flip] = v3[flip]
        v3[flip] = v1_f

    pos = np.stack([v0, v1, v2, v3], axis=1).reshape(-1, 3).astype(np.float32)

    if center is not None and spherize > 0.0:
        c = np.asarray(center, dtype=np.float64).reshape(1, 3)
        radial = normalize_vec(pts - c)
        # Keep spherized normal in the same hemisphere as the triangle winding normal
        same_hemi = (radial * n0).sum(axis=1, keepdims=True) >= 0.0
        radial = np.where(same_hemi, radial, n0)
        n = normalize_vec(n0 * (1.0 - float(spherize)) + radial * float(spherize))
    else:
        n = n0
    nrm = np.repeat(n.astype(np.float32), 4, axis=0)

    cols = np.repeat(np.asarray(colors, dtype=np.float32).reshape(k, 4), 4, axis=0)
    tip_mask = (np.arange(len(cols)) % 4) == 2
    cols[tip_mask, :3] = np.minimum(cols[tip_mask, :3] * 1.05, 1.0)

    z_max = max(float(pts[:, 2].max()), 1.0)
    wind_weight = np.clip(pts[:, 2:3] / z_max, 0.0, 1.0).astype(np.float32)
    phase = rng.random((k, 1), dtype=np.float32)
    uv = np.concatenate([np.repeat(wind_weight, 4, axis=0), np.repeat(phase, 4, axis=0)], axis=1)

    quad = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.uint32)
    tri = (quad[None, :, :] + (np.arange(k, dtype=np.uint32) * 4)[:, None, None]).reshape(-1, 3)
    return RawGeo(pos=pos, nrm=nrm, col=cols, uv=uv, tri=tri)


# ── #1236: batched recipe-driven leaf templates ───────────────────────────────

#: Registered canopy leaf profiles (compact topology tables built once below).
LEAF_PROFILE_NAMES: tuple[str, ...] = (
    "diamond", "ovate", "cordate", "cupped", "strap", "lobed", "maple", "pinnate",
)

#: Recipe leaf shape -> template profile. Unknown shapes fall back to the diamond.
PROFILE_BY_SHAPE: dict[str, str] = {
    "diamond": "diamond",
    "ovate": "ovate",
    "cordate": "cordate",
    "cupped": "cupped",
    "strap": "strap",
    "needle": "diamond",
    "lobed": "lobed",
    "maple": "maple",
    "frond": "pinnate",
    "pinnate": "pinnate",
}


@dataclass(frozen=True, slots=True)
class LeafTemplate:
    """One compact local leaf topology (base-to-tip y in 0..1, side x in -0.5..0.5)."""

    name: str
    vertices: np.ndarray       # (V, 3) local x(side), y(tip), z(normal)
    normals: np.ndarray        # (V, 3) local bent normals derived from the folded faces
    triangles: np.ndarray      # (T, 3) uint32, counter-clockwise from +z
    color_factors: np.ndarray  # (V,) subtle base-to-tip / vein contrast multipliers
    area_ratio: float          # projected XY polygon area / (0.5 * length * width)
    root_index: int = 0
    leaflet_ranges: tuple[tuple[int, int], ...] = ()

    @property
    def triangle_count(self) -> int:
        return int(len(self.triangles))

    @property
    def vertex_count(self) -> int:
        return int(len(self.vertices))

    @property
    def area_scale(self) -> float:
        """Length/width multiplier preserving the reference diamond's projected area."""
        return float(1.0 / math.sqrt(max(self.area_ratio, 1e-6)))


def _make_leaf_template(
    name: str,
    vertices: Sequence[Sequence[float]],
    triangles: Sequence[Sequence[int]],
    *,
    veins: Sequence[int] = (),
    root_index: int = 0,
    leaflet_ranges: tuple[tuple[int, int], ...] = (),
) -> LeafTemplate:
    verts = np.asarray(vertices, dtype=np.float64).reshape(-1, 3)
    tris = np.asarray(triangles, dtype=np.int64).reshape(-1, 3).copy()
    if len(tris):
        a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
        cross = np.cross(b - a, c - a)
        # Winding follows the local +normal; swap any triangle facing away.
        flip = cross[:, 2] < 0.0
        if np.any(flip):
            tmp = tris[flip, 1].copy()
            tris[flip, 1] = tris[flip, 2]
            tris[flip, 2] = tmp
        # Drop exact degenerates defensively (all authored templates are non-degenerate).
        a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
        area2 = np.linalg.norm(np.cross(b - a, c - a), axis=1)
        keep = area2 > 1e-12
        if not np.all(keep):
            tris = tris[keep]
    else:
        tris = np.zeros((0, 3), dtype=np.int64)

    # Area-weighted smooth normals from the folded faces, ensuring +z hemisphere.
    normals = np.zeros_like(verts)
    if len(tris):
        a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
        fn = np.cross(b - a, c - a)
        fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-12)
        for corner in range(3):
            np.add.at(normals, tris[:, corner], fn)
    nlen = np.linalg.norm(normals, axis=1)
    normals[nlen < 1e-9] = (0.0, 0.0, 1.0)
    normals = normalize_vec(normals)
    # Keep every stored normal in the leaf's front hemisphere.
    neg = normals[:, 2] < 0.0
    if np.any(neg):
        normals[neg] = (0.0, 0.0, 1.0)

    if len(tris):
        a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
        area = float(np.abs(np.cross(b - a, c - a)[:, 2]).sum() * 0.5)
    else:
        area = 0.0
    area_ratio = area / 0.5  # reference diamond local area at length=width=1

    y = np.clip(verts[:, 1], 0.0, 1.0)
    factors = 0.965 + 0.055 * y
    vein_set = {int(v) for v in veins}
    for i in range(len(verts)):
        if i in vein_set:
            factors[i] += 0.025
        elif i == root_index:
            factors[i] = min(factors[i], 0.965)
    factors = np.clip(factors, 0.955, 1.038)
    return LeafTemplate(
        name=name,
        vertices=verts.astype(np.float64),
        normals=normals.astype(np.float64),
        triangles=tris.astype(np.uint32),
        color_factors=factors.astype(np.float64),
        area_ratio=float(max(area_ratio, 1e-6)),
        root_index=int(root_index),
        leaflet_ranges=leaflet_ranges,
    )


def _diamond_leaflet(
    bx: float, by: float, dx: float, dy: float, length: float, width: float,
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Four local vertices and two triangles of one diamond leaflet (root first)."""
    mag = max(math.hypot(dx, dy), 1e-9)
    ux, uy = dx / mag, dy / mag
    px, py = -uy, ux
    v0 = (bx, by, 0.0)
    midx, midy = bx + ux * length * 0.46, by + uy * length * 0.46
    v1 = (midx + px * width * 0.5, midy + py * width * 0.5, 0.0)
    v2 = (bx + ux * length, by + uy * length, 0.0)
    v3 = (midx - px * width * 0.5, midy - py * width * 0.5, 0.0)
    return [v0, v1, v2, v3], [(0, 1, 2), (0, 2, 3)]


def _build_leaf_templates() -> dict[str, LeafTemplate]:
    templates: dict[str, LeafTemplate] = {}

    # Existing cheap diamond (2 tris / 4 verts): the fallback used at LOD2 and for
    # unsupported shape names.
    templates["diamond"] = _make_leaf_template(
        "diamond",
        [(0.0, 0.0, 0.0), (0.5, 0.46, 0.0), (0.0, 1.0, 0.0), (-0.5, 0.46, 0.0)],
        [(0, 1, 2), (0, 2, 3)],
        veins=(0, 2),
    )

    # Tapered ovate outline: two folded blade rows widest near the lower third
    # with a raised centre rib (8 tris / 8 verts).
    templates["ovate"] = _make_leaf_template(
        "ovate",
        [(0.0, 0.0, 0.0),
         (-0.30, 0.24, 0.0), (0.0, 0.24, 0.06), (0.30, 0.24, 0.0),
         (-0.50, 0.50, 0.0), (0.0, 0.50, 0.14), (0.50, 0.50, 0.0),
         (0.0, 1.0, 0.0)],
        [(0, 1, 2), (0, 2, 3),
         (1, 4, 5), (1, 5, 2), (3, 2, 5), (3, 5, 6),
         (4, 7, 5), (6, 5, 7)],
        veins=(0, 2, 5, 7),
    )

    # Cordate: a broader heart-shaped base fan with a raised midrib.
    templates["cordate"] = _make_leaf_template(
        "cordate",
        [(0.0, 0.0, 0.0), (0.46, 0.11, 0.0), (0.5, 0.46, 0.0),
         (0.0, 0.44, 0.14), (0.0, 1.0, 0.0), (-0.5, 0.46, 0.0), (-0.46, 0.11, 0.0)],
        [(0, 1, 3), (1, 2, 3), (2, 4, 3), (4, 5, 3), (5, 6, 3), (6, 0, 3)],
        veins=(0, 3, 4),
    )

    # Cupped: deeper concave cross-section with raised edges and a central crease.
    templates["cupped"] = _make_leaf_template(
        "cupped",
        [(0.0, 0.0, 0.0), (0.5, 0.42, 0.07), (-0.5, 0.42, 0.07),
         (0.0, 0.48, 0.23), (0.0, 1.0, 0.03)],
        [(0, 1, 3), (0, 3, 2), (1, 4, 3), (3, 4, 2)],
        veins=(0, 3, 4),
    )

    # Strap: long folded ribbon whose tip curves sideways.
    templates["strap"] = _make_leaf_template(
        "strap",
        [(0.0, 0.0, 0.0),
         (0.5, 0.35, 0.0), (0.0, 0.35, 0.08), (-0.5, 0.35, 0.0),
         (0.62, 0.69, 0.0), (0.12, 0.69, 0.12), (-0.38, 0.69, 0.0),
         (0.30, 1.0, 0.0)],
        [(0, 1, 2), (0, 2, 3),
         (1, 4, 5), (1, 5, 2), (2, 5, 6), (2, 6, 3),
         (4, 7, 5), (5, 7, 6)],
        veins=(0, 2, 5),
    )

    # Oak lobed outline: broad rounded lobes separated by real notches, folded on a
    # raised midrib (16 tris / 14 verts, within the prototype 10-18 range).
    lobed_rows = (
        # (y, half_width, centre_z)
        (0.22, 0.28, 0.11),
        (0.44, 0.13, 0.09),
        (0.68, 0.28, 0.12),
        (0.88, 0.10, 0.07),
    )
    lobed_v: list[tuple[float, float, float]] = [(0.0, 0.0, 0.0)]
    lobed_t: list[tuple[int, int, int]] = []
    row_ids: list[tuple[int, int, int]] = []
    for y, hw, cz in lobed_rows:
        li = len(lobed_v)
        lobed_v.extend([(hw, y, 0.0), (0.0, y, cz), (-hw, y, 0.0)])
        row_ids.append((li, li + 1, li + 2))
    tip_i = len(lobed_v)
    lobed_v.append((0.0, 1.0, 0.0))
    # Root fan into the first lobe row.
    r0, c0, l0 = row_ids[0]
    lobed_t.extend([(0, r0, c0), (0, c0, l0)])
    for (r_prev, c_prev, l_prev), (r_next, c_next, l_next) in zip(
        row_ids[:-1], row_ids[1:], strict=True
    ):
        lobed_t.extend([
            (r_prev, r_next, c_next), (r_prev, c_next, c_prev),
            (l_prev, c_prev, c_next), (l_prev, c_next, l_next),
        ])
    r_last, c_last, l_last = row_ids[-1]
    lobed_t.extend([(r_last, tip_i, c_last), (l_last, c_last, tip_i)])
    lobed_veins = tuple(i for row in row_ids for i in (row[1],)) + (tip_i,)
    templates["lobed"] = _make_leaf_template(
        "lobed", lobed_v, lobed_t, veins=lobed_veins,
    )

    # Japanese-maple radial pointed lobes around the petiole base (10 tris / 12 verts).
    maple_spec = (
        (88.0, 0.24, 0.02), (76.0, 0.66, 0.03), (58.0, 0.28, 0.07),
        (38.0, 0.82, 0.01), (18.0, 0.38, 0.08), (0.0, 1.0, 0.04),
        (-18.0, 0.38, 0.08), (-38.0, 0.82, 0.01), (-58.0, 0.28, 0.07),
        (-76.0, 0.66, 0.03), (-88.0, 0.24, 0.02),
    )
    maple_v: list[tuple[float, float, float]] = [(0.0, 0.0, 0.0)]
    for angle_deg, radius, z in maple_spec:
        a = math.radians(angle_deg)
        maple_v.append((math.sin(a) * radius + 0.0, math.cos(a) * radius, z))
    maple_t = [(0, i, i + 1) for i in range(1, len(maple_v) - 1)]
    templates["maple"] = _make_leaf_template(
        "maple", maple_v, maple_t, veins=(0, 6),
    )

    # Pinnate walnut-like compound leaf: a short rachis, two opposed leaflet pairs and
    # a terminal blade, all one logical organ sharing its phase (12 tris / 24 verts).
    pin_v: list[tuple[float, float, float]] = [
        (0.0, 0.0, 0.0), (0.025, 0.39, 0.0), (0.0, 0.78, 0.02), (-0.025, 0.39, 0.0),
    ]
    pin_t: list[tuple[int, int, int]] = [(0, 1, 2), (0, 2, 3)]
    # Only the five blade leaflets are listed as leaflet ranges; the rachis is the
    # first four vertices (0..3) of the shared organ.
    ranges: list[tuple[int, int]] = []
    for py, side_len, ang_deg, blade_w in ((0.28, 0.30, 65.0, 0.15), (0.53, 0.27, 60.0, 0.14)):
        a = math.radians(ang_deg)
        for sx in (1.0, -1.0):
            start = len(pin_v)
            dx, dy = sx * math.sin(a), math.cos(a) * 0.36
            leaf_v, leaf_t = _diamond_leaflet(
                0.0, py, dx, dy, side_len, blade_w,
            )
            pin_v.extend(leaf_v)
            pin_t.extend((a0 + start, b0 + start, c0 + start) for a0, b0, c0 in leaf_t)
            ranges.append((start, start + 4))
    start = len(pin_v)
    leaf_v, leaf_t = _diamond_leaflet(0.0, 0.72, 0.0, 1.0, 0.28, 0.34)
    pin_v.extend(leaf_v)
    pin_t.extend((a0 + start, b0 + start, c0 + start) for a0, b0, c0 in leaf_t)
    ranges.append((start, start + 4))
    templates["pinnate"] = _make_leaf_template(
        "pinnate", pin_v, pin_t, veins=(0, 2, 4, 8, 16, 20),
        leaflet_ranges=tuple(ranges),
    )
    return templates


LEAF_TEMPLATES: dict[str, LeafTemplate] = _build_leaf_templates()
_PROFILE_IDS: dict[str, int] = {name: i for i, name in enumerate(LEAF_PROFILE_NAMES)}
_ID_TO_TEMPLATE: tuple[LeafTemplate, ...] = tuple(
    LEAF_TEMPLATES[name] for name in LEAF_PROFILE_NAMES
)
_TEMPLATE_VERTEX_COUNTS: np.ndarray = np.asarray(
    [tpl.vertex_count for tpl in _ID_TO_TEMPLATE], dtype=np.int64
)
_TEMPLATE_TRI_COUNTS: np.ndarray = np.asarray(
    [tpl.triangle_count for tpl in _ID_TO_TEMPLATE], dtype=np.int64
)
_TEMPLATE_ROOT_INDICES: np.ndarray = np.asarray(
    [tpl.root_index for tpl in _ID_TO_TEMPLATE], dtype=np.int64
)
_SHAPE_TO_ID: dict[str, int] = {
    shape: _PROFILE_IDS[profile] for shape, profile in PROFILE_BY_SHAPE.items()
}


def leaf_profile_for(sprite: SpriteRef | None, shape: str) -> str:
    """Resolve the private template profile of ``shape`` for a canopy sprite (#1236).

    The recipe value is never rewritten; this only picks geometry. A maple's ``lobed``
    recipe gets radial pointed divisions while an oak's gets rounded lobes. Unknown or
    unsupported registered names fall back to the cheap diamond.
    """
    if shape == "lobed" and sprite is not None and sprite.name in ("maple", "japanese_maple"):
        return "maple"
    return PROFILE_BY_SHAPE.get(str(shape), "diamond")


def leaf_profile_for_traits(traits: object) -> str:
    """The template profile for a resolved ``Traits3D`` object."""
    sprite = getattr(traits, "sprite", None)
    leaf = getattr(traits, "leaf", None)
    shape = getattr(leaf, "shape", "diamond") if leaf is not None else "diamond"
    return leaf_profile_for(sprite if isinstance(sprite, SpriteRef) else None, str(shape))


def leaf_template(profile: str) -> LeafTemplate:
    """Template table for ``profile`` (unknown names: diamond fallback)."""
    return LEAF_TEMPLATES.get(profile, LEAF_TEMPLATES["diamond"])


def leaf_profile_id(profile: str) -> int:
    """Numeric template id for ``profile`` (unknown names: diamond id)."""
    return _PROFILE_IDS.get(str(profile), 0)


def leaf_template_cost(profile: str) -> tuple[int, int]:
    """``(triangles, vertices)`` per leaf organ for ``profile``."""
    tpl = leaf_template(profile)
    return tpl.triangle_count, tpl.vertex_count


def leaf_template_area_scale(profile: str) -> float:
    """Scale preserving the reference diamond's projected area for ``profile``."""
    return leaf_template(profile).area_scale


def leaf_root_indices(geo: RawGeo) -> np.ndarray:
    """Logical root vertex indices of a foliage buffer.

    Mixed-topology canopy buffers carry explicit ``root_vertex_indices`` (#1236). Older
    buffers produced by :func:`micro_leaves` keep their four-vertex diamond convention.
    """
    if geo.root_vertex_indices is not None:
        return geo.root_vertex_indices
    if geo.vertex_count % 4 == 0:
        return np.arange(0, geo.vertex_count, 4, dtype=np.int64)
    return np.zeros((0,), dtype=np.int64)


def leaf_anchor_points(geo: RawGeo) -> np.ndarray:
    """One representative surface point per logical leaf organ (#1236).

    Accent anchors used to sample every foliage vertex; with mixed leaf topologies a
    detailed leaf would carry several times the vertices of a coarse diamond and draw
    seasonal units unfairly.  This picks each organ's tip (the vertex farthest from its
    root), so every leaf contributes exactly one anchor regardless of template vertex
    count.  Legacy four-vertex diamonds without metadata use their third vertex (the tip).
    """
    if geo.vertex_count == 0:
        return np.zeros((0, 3), dtype=np.float64)
    pos = geo.pos.astype(np.float64)
    offsets = geo.leaf_vertex_offsets
    roots = geo.root_vertex_indices
    if offsets is None or roots is None:
        if geo.vertex_count % LEAF_VERTICES == 0:
            return pos[2::LEAF_VERTICES].copy()
        return pos.copy()
    offsets = np.asarray(offsets, dtype=np.int64).reshape(-1)
    roots = np.asarray(roots, dtype=np.int64).reshape(-1)
    if (
        len(offsets) < 2 or offsets[0] != 0
        or int(offsets[-1]) != len(pos)
        or np.any(np.diff(offsets) <= 0)
        or len(roots) != len(offsets) - 1
        or int(roots.min()) < 0 or int(roots.max()) >= len(pos)
    ):
        return pos[2::LEAF_VERTICES].copy() if len(pos) % LEAF_VERTICES == 0 else pos.copy()
    organ_idx = np.repeat(np.arange(len(roots), dtype=np.int64), np.diff(offsets))
    root_xyz = pos[roots[organ_idx]]
    diff = pos - root_xyz
    d2 = diff[:, 0] * diff[:, 0] + diff[:, 1] * diff[:, 1] + diff[:, 2] * diff[:, 2]
    starts = offsets[:-1]
    group_max = np.maximum.reduceat(d2, starts)
    equal = d2 == group_max[organ_idx]
    candidate = np.where(equal, np.arange(len(pos), dtype=np.int64), -1)
    picks = np.maximum.reduceat(candidate, starts)
    return pos[picks].copy()


def _safe_unit(vectors: np.ndarray, fallback: np.ndarray) -> np.ndarray:
    arr = np.asarray(vectors)
    n = _row_norms(arr)
    out = np.asarray(arr / np.maximum(n, 1e-12))
    if n.size == 0 or np.any(n <= 1e-9):
        out = np.asarray(np.where(n > 1e-9, out, fallback))
    return out


def batched_leaves(
    base: np.ndarray,
    tip_axis: np.ndarray,
    side: np.ndarray,
    normal: np.ndarray,
    length: np.ndarray | float,
    width: np.ndarray | float,
    colors: np.ndarray,
    phase: np.ndarray,
    shape: str | Sequence[str] = "diamond",
    *,
    profiles: Sequence[str] | None = None,
    profile_ids: Sequence[int] | np.ndarray | None = None,
    spherize: float = 0.35,
    sway_weight: np.ndarray | float | None = None,
    parent_indices: np.ndarray | None = None,
    group_ids: np.ndarray | None = None,
) -> RawGeo:
    """Emit a batch of folded, mixed-shape leaf organs in one vectorised pass (#1236).

    ``base`` is the root point of each leaf (the first vertex of every emitted organ),
    ``tip_axis``, ``side`` and ``normal`` its local frame, ``length``/``width`` its full
    size, ``colors`` its linear RGBA and ``phase`` its wind/season phase.  ``shape`` may
    be one string for the whole batch or one value per leaf; ``profiles`` overrides the
    shape-to-profile mapping (for a maple's radial ``lobed`` profile).  Unknown shapes
    fall back to the cheap diamond.  All vertices of one organ share UV.x (sway weight)
    and UV.y (phase).  Template **projected area** is available through
    :func:`leaf_template_area_scale`; this emitter honours the exact length/width you
    pass so callers can apply the area-preserving scale themselves.
    """
    pts = np.asarray(base, dtype=np.float64).reshape(-1, 3)
    k = len(pts)
    if k == 0:
        return empty_geo()

    tip_in = np.asarray(tip_axis, dtype=np.float64).reshape(k, 3)
    side_in = np.asarray(side, dtype=np.float64).reshape(k, 3)
    nrm_in = np.asarray(normal, dtype=np.float64).reshape(k, 3)
    ln = np.broadcast_to(np.asarray(length, dtype=np.float64).reshape(-1), (k,))
    # A scalar length/width broadcasts; allow one-element arrays too.
    if ln.size == 1:
        ln = np.full(k, float(ln[0]), dtype=np.float64)
    wd = np.broadcast_to(np.asarray(width, dtype=np.float64).reshape(-1), (k,))
    if wd.size == 1:
        wd = np.full(k, float(wd[0]), dtype=np.float64)
    cols_in = np.asarray(colors, dtype=np.float64).reshape(k, 4)
    ph = np.broadcast_to(np.asarray(phase, dtype=np.float64).reshape(-1), (k,))
    if ph.size == 1:
        ph = np.full(k, float(ph[0]), dtype=np.float64)

    if profile_ids is not None:
        prof_arr = np.asarray(profile_ids, dtype=np.int16).reshape(-1)
        if len(prof_arr) == 1 and k > 1:
            prof_ids = np.full(k, int(prof_arr[0]), dtype=np.int16)
        elif len(prof_arr) != k:
            raise ValueError(f"leaf profile id count {len(prof_arr)} != leaf count {k}")
        else:
            prof_ids = prof_arr
    elif profiles is not None:
        prof_list = list(profiles)
        if not all(type(p) is str for p in prof_list):
            prof_list = [str(p) for p in prof_list]
        if len(prof_list) == 1 and k > 1:
            prof_ids = np.full(k, _PROFILE_IDS.get(prof_list[0], 0), dtype=np.int16)
        elif len(prof_list) != k:
            raise ValueError(f"leaf shape/profile count {len(prof_list)} != leaf count {k}")
        else:
            get_id = _PROFILE_IDS.get
            prof_ids = np.asarray([get_id(p, 0) for p in prof_list], dtype=np.int16)
    elif isinstance(shape, str):
        prof_ids = np.full(k, _SHAPE_TO_ID.get(shape, 0), dtype=np.int16)
    else:
        shape_list = list(shape)
        if not all(type(s) is str for s in shape_list):
            shape_list = [str(s) for s in shape_list]
        if len(shape_list) == 1 and k > 1:
            prof_ids = np.full(k, _SHAPE_TO_ID.get(shape_list[0], 0), dtype=np.int16)
        elif len(shape_list) != k:
            raise ValueError(f"leaf shape/profile count {len(shape_list)} != leaf count {k}")
        else:
            get_shape = _SHAPE_TO_ID.get
            prof_ids = np.asarray([get_shape(s, 0) for s in shape_list], dtype=np.int16)

    # Orthonormal, right-handed local frames: x=side, y=tip, z=normal, x × y = z.
    tip = _safe_unit(tip_in, np.array([0.0, 0.0, 1.0]))
    n_hint = _safe_unit(nrm_in, np.array([0.0, 1.0, 0.0]))
    side_raw = side_in - (side_in * tip).sum(axis=1, keepdims=True) * tip
    side_fallback = np.cross(tip, n_hint)
    side_u = _safe_unit(side_raw, _safe_unit(side_fallback, np.array([1.0, 0.0, 0.0])))
    z_basis = _safe_unit(np.cross(side_u, tip), _safe_unit(n_hint, np.array([0.0, 0.0, 1.0])))
    # Keep the caller's normal hemisphere; if side was reversed, flip it so x × y = z.
    flip_side = (z_basis * n_hint).sum(axis=1) < 0.0
    if np.any(flip_side):
        side_u[flip_side] = -side_u[flip_side]
        z_basis = _safe_unit(np.cross(side_u, tip), z_basis)
    spray_n = _safe_unit(n_hint, z_basis)
    # Never let the spray normal oppose the leaf's front face.
    oppose = (spray_n * z_basis).sum(axis=1) < 0.0
    if np.any(oppose):
        spray_n[oppose] = z_basis[oppose]

    # Per-leaf template counts and output vertex/triangle ranges (input leaf order).
    v_counts = _TEMPLATE_VERTEX_COUNTS[prof_ids]
    t_counts = _TEMPLATE_TRI_COUNTS[prof_ids]
    v_offsets = np.empty(k + 1, dtype=np.int64)
    v_offsets[0] = 0
    np.cumsum(v_counts, out=v_offsets[1:])
    t_offsets = np.empty(k + 1, dtype=np.int64)
    t_offsets[0] = 0
    np.cumsum(t_counts, out=t_offsets[1:])
    total_v = int(v_offsets[-1])
    total_t = int(t_offsets[-1])

    pos = np.zeros((total_v, 3), dtype=np.float32)
    nrm = np.zeros((total_v, 3), dtype=np.float32)
    col = np.zeros((total_v, 4), dtype=np.float32)
    tri = np.zeros((total_t, 3), dtype=np.uint32)

    if sway_weight is None:
        z_max = max(float(pts[:, 2].max()), 1.0)
        sway = np.clip(pts[:, 2] / z_max, 0.0, 1.0)
    else:
        sw = np.broadcast_to(np.asarray(sway_weight, dtype=np.float64).reshape(-1), (k,))
        if sw.size == 1:
            sw = np.full(k, float(sw[0]), dtype=np.float64)
        sway = np.clip(sw, 0.0, 1.0)
    phase_f = np.clip(ph, 0.0, 0.999999).astype(np.float32)
    # Every vertex of one organ shares UV.x (sway weight) and UV.y (phase); build
    # those two channels once for all leaves instead of scattering per profile group.
    leaf_of_vertex = np.repeat(np.arange(k, dtype=np.int64), v_counts)
    uv = np.empty((total_v, 2), dtype=np.float32)
    uv[:, 0] = sway[leaf_of_vertex]
    uv[:, 1] = phase_f[leaf_of_vertex]

    # Group by template profile (a handful of unique values; never per-leaf Python).
    order = np.argsort(prof_ids)
    sorted_ids = prof_ids[order]
    boundaries = np.flatnonzero(np.r_[True, sorted_ids[1:] != sorted_ids[:-1], True])
    blend = float(np.clip(spherize, 0.0, 1.0))
    for start, stop in zip(boundaries[:-1], boundaries[1:], strict=True):
        ids = order[int(start):int(stop)]
        profile_id = int(prof_ids[int(ids[0])])
        tpl = _ID_TO_TEMPLATE[profile_id]
        M, Vt, Tt = len(ids), tpl.vertex_count, tpl.triangle_count
        starts = v_offsets[ids]  # (M,)
        slot = starts[:, None] + np.arange(Vt, dtype=np.int64)[None, :]  # (M, Vt)

        lv = tpl.vertices  # (Vt, 3)
        sx = lv[None, :, 0] * wd[ids, None]
        sy = lv[None, :, 1] * ln[ids, None]
        sz = lv[None, :, 2] * wd[ids, None]
        p = (pts[ids, None, :]
             + side_u[ids, None, :] * sx[..., None]
             + tip[ids, None, :] * sy[..., None]
             + z_basis[ids, None, :] * sz[..., None])
        pos[slot.reshape(-1)] = p.reshape(-1, 3).astype(np.float32)

        # Local bent normals across the fold, restrained toward the local spray.
        ln_local = tpl.normals  # (Vt, 3)
        side_i = side_u[ids, None, :]
        tip_i = tip[ids, None, :]
        z_i = z_basis[ids, None, :]
        wn = (side_i * ln_local[None, :, 0, None]
              + tip_i * ln_local[None, :, 1, None]
              + z_i * ln_local[None, :, 2, None])
        mixed = (1.0 - blend) * wn
        mixed += blend * spray_n[ids, None, :]
        mixed = _safe_unit(mixed, z_i)
        # A blended normal must stay in the front hemisphere of the folded face.
        front = (mixed[..., 0] * z_i[..., 0]
                 + mixed[..., 1] * z_i[..., 1]
                 + mixed[..., 2] * z_i[..., 2])[..., None]
        bad_front = front <= 0.05
        if np.any(bad_front):
            mixed = np.where(bad_front, _safe_unit(wn, z_i), mixed)
        nrm[slot.reshape(-1)] = mixed.reshape(-1, 3).astype(np.float32)

        # Subtle linear base-to-tip / vein contrast, clipped to palette luma bounds.
        factors = tpl.color_factors[None, :, None]
        rgb = cols_in[ids, None, :3] * factors
        np.clip(rgb, _LEAF_LINEAR_MIN, _LEAF_LINEAR_MAX, out=rgb)
        c = np.ones((M, Vt, 4), dtype=np.float32)
        c[..., :3] = rgb
        col[slot.reshape(-1)] = c.reshape(-1, 4)

        ts = t_offsets[ids]
        tri_slots = ts[:, None] + np.arange(Tt, dtype=np.int64)[None, :]
        tri_group = tpl.triangles[None, :, :].astype(np.int64) + starts[:, None, None]
        tri[tri_slots.reshape(-1)] = tri_group.reshape(-1, 3).astype(np.uint32)

    out = RawGeo(pos=pos, nrm=nrm, col=col, uv=uv, tri=tri)
    out.leaf_vertex_offsets = v_offsets
    out.root_vertex_indices = v_offsets[:-1] + _TEMPLATE_ROOT_INDICES[prof_ids]
    out.root_positions = pts.astype(np.float32)
    out.template_ids = prof_ids.copy()
    if parent_indices is not None:
        out.parent_indices = np.asarray(parent_indices, dtype=np.int64).reshape(k).copy()
    if group_ids is not None:
        out.group_ids = np.asarray(group_ids, dtype=np.int64).reshape(k).copy()
    return out


# Linear-light palette luma bounds corresponding to the existing sRGB 40..240 gate
# (a small safety margin keeps vertex contrast inside [41..238]/255 sRGB).
_LEAF_LINEAR_MIN = float(_srgb01_to_linear(np.array([41.0 / 255.0]))[0])
_LEAF_LINEAR_MAX = float(_srgb01_to_linear(np.array([238.0 / 255.0]))[0])


__all__ = [
    "LEAF_PROFILE_NAMES",
    "LEAF_TEMPLATES",
    "LEAF_TRIANGLES",
    "LEAF_VERTICES",
    "PROFILE_BY_SHAPE",
    "REFERENCE_LEAF_TRIANGLES",
    "LeafTemplate",
    "RawGeo",
    "batched_leaves",
    "concat_geo",
    "crown_leaf_area_cm2",
    "crown_leaf_budget",
    "crown_surface_cm2",
    "empty_geo",
    "leaf_anchor_points",
    "leaf_profile_for",
    "leaf_profile_for_traits",
    "leaf_profile_id",
    "leaf_root_indices",
    "leaf_template",
    "leaf_template_area_scale",
    "leaf_template_cost",
    "micro_leaves",
    "normalize_vec",
    "palette_leaf_colors",
]
