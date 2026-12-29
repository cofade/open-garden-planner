"""Seasonal 3D accent builders for Plant Forge: fruits, blossoms, umbels, pods, and tubers (Phase 17 L3.5, #387).

Builds 3D geometry (`PART_ACCENTS`) from the 2D recipe feature keys in
`core.plant_art.recipes` (`fruit`, `fruit2`, `flowers`, `clusters`, `puffs`,
`umbels`, `pods`, `bulb`) plus spring `blossom_spec` on fruiting trees and shrubs.
All colours are derived strictly from `core.plant_art` (`FRUITS`, `FLOWERS`,
`PALETTES`) in linear light, with `WHITE_BARK_SHADE = 0.7` applied to bright
white petals/umbels so low winter/spring sun never clips.

Flowers (#940) stand as ``Traits3D.flower`` says: a crown's are as many as cover its
share of the crown's surface (``blossom_count``), on the crown's outer shell; a bulb's
and a stemmed flower's own builders place theirs (``flowers_geo``). Every petal is
double-sided with bent normals, so a flower shows from above and below.

Qt-free: standard library + NumPy only.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any, Final

import numpy as np

from ..plant_art import FLOWERS, FRUITS, PALETTES, WHITE_BARK_SHADE, recipe_for
from ..plant_art.traits3d import FlowerTraits, Traits3D
from ..scene3d.color import srgb_to_linear
from ..scene3d.mesh import MeshPart
from .assemble import PART_FOLIAGE, PART_WOOD, REACH_MAX, _fix_vc_flat_normals
from .budget import (
    _CLUSTER_BODY_SIDES,
    _CLUSTER_FLORET_SIDES,
    _CLUSTER_FLORETS,
    CLOUD_SHELL_SHARE,
    CLUSTER_CM_PER_RECIPE_RADIUS,
    CLUSTER_COVER,
    FLOWER_BUDGET_RESERVE,
    FLOWER_BUDGET_SHARE,
    FLOWER_CLOUD_BUDGET_SHARE,
    FLOWER_ENLARGE_MAX,
    FLOWER_PART,
    FLOWER_SHARE_DEFAULT,
    FLOWER_SHARE_OF_PLANT,
    FLOWER_TRIANGLES_FLOOR,
    FRUIT_PART,
    PETALS_MAX_LOD0,
    PETALS_MAX_LOD1,
    SEASONAL_PARTS,
    SMALL_FLOWER_WEDGE_CM,
    TUBER_PART,
    TWIG_TRIANGLES,
    AccentAllocation,
    BulbFlowerLayout,
    ForgeAllocation,
    _cluster_count,
    _crown_flower_count,
    blossom_count,
    bulb_flower_layout,
    bulb_unit_geometry,
    cluster_form,
    cluster_triangles,
    cluster_vertices,
    flower_lod_form,
    flower_triangle_cap,
    flower_triangles,
    flower_vertices,
    fruit_layout,
    fruit_spec_units,
    fruit_spheroid_sides,
    plan_accent_family,
    pod_spec_units,
    pod_tube_sides,
    puff_spec_units,
    puff_tube_sides,
    sculpted_bulb_kind,
    tuber_spheroid_sides,
    umbel_floret_sides,
    umbel_ray_count_per_umbel,
    umbel_ray_sides,
    umbel_spec_units,
)
from .foliage import RawGeo, concat_geo, empty_geo, normalize_vec
from .lod import LOD0, LOD2, triangle_budget_for_lod, validate_lod
from .trees import bark_linear_rgba
from .tube import frustum_tubes

ACCENT_FAMILIES: Final[frozenset[str]] = frozenset(
    {"fruits", "blossoms", "umbels", "pods", "tubers"}
)


def _seed_rng(seed: int, salt: int) -> np.random.Generator:
    mixed = (int(seed) * 2654435761 + int(salt) * 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF
    return np.random.default_rng(mixed)


def _hex_to_linear_rgb(hex_color: str) -> np.ndarray:
    """Convert `#rrggbb` to linear-light RGB float32, shading bright whites by `WHITE_BARK_SHADE`."""
    r, g, b = srgb_to_linear(hex_color)[:3]
    arr = np.array([float(r), float(g), float(b)], dtype=np.float64)
    # Apply WHITE_BARK_SHADE (0.7) to near-white petals/umbels so direct sunlight never clips
    if float(np.max(arr)) > 0.78 and float(np.min(arr)) > 0.62:
        arr *= WHITE_BARK_SHADE
    return np.clip(arr, 0.02, 0.88).astype(np.float32)


def _select_crown_anchors(
    anchor_points: np.ndarray | None,
    count: int,
    height_cm: float,
    radius_cm: float,
    rng: np.random.Generator,
    *,
    z_range: tuple[float, float] = (0.35, 0.92),
    radial_range: tuple[float, float] = (0.45, 0.92),
    contraction: float = 0.92,
) -> np.ndarray:
    """Pick `count` well-distributed 3D anchor points on the outer crown/foliage."""
    if count <= 0:
        return np.zeros((0, 3), dtype=np.float64)

    if anchor_points is not None and len(anchor_points) >= 4:
        pts = np.asarray(anchor_points, dtype=np.float64)
        z_min_want = height_cm * z_range[0]
        z_max_want = height_cm * z_range[1]
        r_xy = np.hypot(pts[:, 0], pts[:, 1])
        r_min_want = radius_cm * radial_range[0] * 0.65
        mask = (pts[:, 2] >= z_min_want) & (pts[:, 2] <= z_max_want) & (r_xy >= r_min_want)
        candidates = pts[mask]
        if len(candidates) < count:
            candidates = pts
        # Stratify by azimuth sector so accents spread evenly around the plant
        az = np.arctan2(candidates[:, 1], candidates[:, 0])
        order = np.argsort(az)
        candidates = candidates[order]
        indices = np.linspace(0, len(candidates) - 1, count, dtype=np.int64)
        jitter = rng.integers(-max(1, len(candidates) // (count * 3 + 1)), max(2, len(candidates) // (count * 3 + 1)), size=count)
        indices = np.clip(indices + jitter, 0, len(candidates) - 1)
        chosen: np.ndarray = np.asarray(candidates[indices], dtype=np.float64).copy()
        # Pull slightly inward so accent geometry never breaches REACH_MAX * radius_cm
        # (fruit keeps the fitted root position: contraction 1.0, #1233-1237).
        chosen[:, 0] *= contraction
        chosen[:, 1] *= contraction
        chosen[:, 2] = np.clip(chosen[:, 2], height_cm * 0.06, height_cm * 0.95)
        return chosen

    # Procedural fallback when no foliage anchor cloud is provided
    idx = np.arange(count, dtype=np.float64)
    az = float(rng.uniform(0.0, 2.0 * math.pi)) + idx * (2.0 * math.pi / max(count, 1)) + rng.uniform(-0.28, 0.28, size=count)
    r = radius_cm * rng.uniform(radial_range[0], radial_range[1], size=count)
    z = height_cm * rng.uniform(z_range[0], z_range[1], size=count)
    return np.column_stack([np.cos(az) * r, np.sin(az) * r, z])


def _spheroids_geo(
    centers: np.ndarray,
    radii_xy: np.ndarray,
    radii_z: np.ndarray,
    color_top: np.ndarray,
    color_mid: np.ndarray,
    color_bot: np.ndarray,
    *,
    sides: int = 6,
) -> RawGeo:
    """Build low-poly closed spheroids (2 rings + top/bottom poles = `4 * sides` tris each)."""
    n = len(centers)
    if n == 0:
        return empty_geo()

    s = max(int(sides), 4)
    angles = np.linspace(0.0, 2.0 * math.pi, s, endpoint=False, dtype=np.float64)
    ca = np.cos(angles)
    sa = np.sin(angles)

    # 2 + 2*s vertices per spheroid:
    # 0: bottom pole (z = -rz)
    # 1..s: lower ring (z = -0.38 * rz, r = 0.88 * rxy)
    # s+1..2s: upper ring (z = +0.38 * rz, r = 0.88 * rxy)
    # 2s+1: top pole (z = +rz)
    v_per = 2 * s + 2
    local = np.zeros((v_per, 3), dtype=np.float64)
    local[0] = [0.0, 0.0, -1.0]
    local[1 : 1 + s, 0] = 0.88 * ca
    local[1 : 1 + s, 1] = 0.88 * sa
    local[1 : 1 + s, 2] = -0.38
    local[1 + s : 1 + 2 * s, 0] = 0.88 * ca
    local[1 + s : 1 + 2 * s, 1] = 0.88 * sa
    local[1 + s : 1 + 2 * s, 2] = 0.38
    local[2 * s + 1] = [0.0, 0.0, 1.0]

    local_nrm = normalize_vec(local)

    # Scale per instance: (N, v_per, 3)
    scale = np.stack([radii_xy, radii_xy, radii_z], axis=-1)[:, None, :]
    pos = (centers[:, None, :] + local[None, :, :] * scale).reshape(-1, 3).astype(np.float32)
    inv_scale = 1.0 / np.maximum(scale, 1e-4)
    nrm = normalize_vec((local_nrm[None, :, :] * inv_scale).reshape(-1, 3)).astype(np.float32)

    # Colours per vertex ring
    c_bot = np.asarray(color_bot, dtype=np.float32)
    c_mid = np.asarray(color_mid, dtype=np.float32)
    c_top = np.asarray(color_top, dtype=np.float32)
    c_low = (0.55 * c_mid + 0.45 * c_bot).astype(np.float32)
    c_high = (0.65 * c_top + 0.35 * c_mid).astype(np.float32)

    col_single = np.ones((v_per, 4), dtype=np.float32)
    col_single[0, :3] = c_bot
    col_single[1 : 1 + s, :3] = c_low
    col_single[1 + s : 1 + 2 * s, :3] = c_high
    col_single[2 * s + 1, :3] = c_top
    col = np.tile(col_single, (n, 1))

    # Triangles per spheroid (4 * s)
    base_tris: list[tuple[int, int, int]] = []
    top_idx = 2 * s + 1
    for i in range(s):
        nxt = (i + 1) % s
        l0 = 1 + i
        l1 = 1 + nxt
        u0 = 1 + s + i
        u1 = 1 + s + nxt
        # Bottom fan (outward CCW seen from outside below)
        base_tris.append((0, l1, l0))
        # Middle belt
        base_tris.append((l0, l1, u1))
        base_tris.append((l0, u1, u0))
        # Top fan
        base_tris.append((u0, u1, top_idx))

    t_single = np.asarray(base_tris, dtype=np.uint32)  # (4*s, 3)
    offsets = (np.arange(n, dtype=np.uint32) * v_per)[:, None, None]
    tri = (t_single[None, :, :] + offsets).reshape(-1, 3)
    uv = np.zeros((len(pos), 2), dtype=np.float32)
    return RawGeo(pos=pos, nrm=nrm, col=col, uv=uv, tri=tri)


#: Tomato and sweet pepper fruit phases lie in [0, FRUIT_PHASE_SPAN) of the ripeness
#: progress ramp: fruit fills in one by one over the first 30 % of the 0.55 -> 1.0 ramp
#: (#1311), so the crop reads as full from ripeness ~0.685 onward instead of trickling
#: in through the whole harvest.  Other fruit species keep the full 0..1 ramp (#973).
FRUIT_PHASE_SPAN: Final[float] = 0.30


def build_fruit_accents(
    fruit_spec: Mapping[str, Any],
    height_cm: float,
    radius_cm: float,
    rng: np.random.Generator,
    *,
    lod: int = LOD0,
    anchor_points: np.ndarray | None = None,
    root_points: np.ndarray | None = None,
    max_units: int | None = None,
    phase_span: float = 1.0,
    plant_scale_floor: float = 0.35,
) -> RawGeo:
    """Build 3D fruit spheroids/clusters from a recipe `fruit` or `fruit2` mapping.

    ``max_units`` caps the emitted complete fruit spheroids in the same order; the
    pure planner and this emitter share ``fruit_layout`` / ``fruit_spec_units``.
    ``root_points`` are the fitted foliage roots one per logical leaf: a canopy's
    near fruit hangs on those actual supports (not leaf tips), keeps full horizontal
    reach (no 0.92 contraction) and stays within half a fruit radius of its support
    (#1233-1237: the floating cherry in the grazing view). ``plant_scale_floor`` is
    the minimum canopy scale applied to the modelled fruit size; default 0.35 keeps
    the legacy size on shrubs/vines, only tomato and pepper pass 1.0 (#1311)."""
    if lod == LOD2:
        return empty_geo()

    kind = str(fruit_spec.get("kind", "apple"))
    hl_hex, mid_hex, dark_hex = FRUITS.get(kind, FRUITS["apple"])
    c_top = _hex_to_linear_rgb(hl_hex)
    c_mid = _hex_to_linear_rgb(mid_hex)
    c_bot = _hex_to_linear_rgb(dark_hex)

    total_clusters, items_per_cluster = fruit_layout(fruit_spec, lod)
    total_units = fruit_spec_units(fruit_spec, lod)
    n_fruits = total_units if max_units is None else max(0, min(total_units, int(max_units)))
    if n_fruits <= 0:
        return empty_geo()

    size_pair = fruit_spec.get("size", (3.0, 3.8))
    ref_size = 0.5 * (float(size_pair[0]) + float(size_pair[1])) if isinstance(size_pair, Sequence) and len(size_pair) >= 2 else 3.2
    # #1311: tomato and pepper keep their modelled fruit size on a small herbaceous
    # plant; scaling with the canopy made a tomato's 5 cm fruit a 2.5 cm marble no
    # viewer could read. Berry shrubs and vines keep the legacy 0.35 floor so their
    # bunches and berries do not inflate with the crop rule.
    plant_scale = max(min(height_cm, radius_cm * 2.0) / 140.0, plant_scale_floor)
    fruit_r = np.clip(ref_size * 0.72 * plant_scale, 0.9, max(radius_cm * 0.16, 1.5))

    is_ground_vine = kind in ("pumpkin", "butternut")
    z_range = (0.06, 0.30) if is_ground_vine else (0.32, 0.84)
    use_roots = root_points is not None and len(root_points) >= 4
    anchors = _select_crown_anchors(
        root_points if use_roots else anchor_points,
        total_clusters,
        height_cm,
        radius_cm,
        rng,
        z_range=z_range,
        radial_range=(0.45, 0.88),
        contraction=1.0 if use_roots else 0.92,
    )

    # A grape bunch hangs: berries stacked down a cone that narrows to its tip (#940)
    hanging_bunch = kind == "grape"
    offsets_list: list[np.ndarray] = []
    for _a_pt in anchors:
        for k in range(items_per_cluster):
            if hanging_bunch:
                depth = k / max(items_per_cluster - 1, 1)
                offset = rng.normal(0.0, fruit_r * 0.8 * (1.0 - 0.65 * depth), size=3)
                offset[2] = -fruit_r * 3.4 * depth
            else:
                offset = rng.normal(0.0, fruit_r * 0.65, size=3) if k > 0 else np.zeros(3)
            # Hang slightly below twig/foliage node
            offset[2] -= fruit_r * 0.55
            offsets_list.append(offset)

    offsets = np.asarray(offsets_list, dtype=np.float64)[:n_fruits]
    r_xy = fruit_r * rng.uniform(0.88, 1.14, size=n_fruits)
    # Pear, fig, lemon, olive, eggplant, butternut and a sweet pepper are elongated
    # vertically; a tomato is slightly oblate and a pumpkin flat (#1311).
    aspect_z = (
        1.32 if kind in ("pear", "fig", "lemon", "olive", "eggplant", "butternut")
        else 1.18 if kind == "pepper"
        # #1311: the two latitude rings sit at 0.88 of the equatorial radius, so the
        # fitted silhouette is z/x = aspect_z / 0.88 (the 3D review measured a tall
        # 1.045 egg at 0.92); 0.78 renders a genuinely oblate tomato (z/x = 0.886).
        else 0.78 if kind in ("tomato", "pumpkin")
        else 1.02
    )
    r_z = r_xy * aspect_z
    supports = np.repeat(anchors, items_per_cluster, axis=0)[:n_fruits]
    if use_roots:
        # Tree fruit stays on its supporting shoot: never more than half a fruit
        # radius from the fitted leaf root (no detached sky fruit).  This uses each
        # fruit's actual horizontal/vertical radius so every spheroid overlaps it.
        max_offset = 0.5 * np.minimum(r_xy, r_z)
        off_norm = np.linalg.norm(offsets, axis=1)
        scale = np.where(
            off_norm > max_offset,
            max_offset / np.maximum(off_norm, 1e-12),
            1.0,
        )
        offsets = offsets * scale[:, None]
    centers = supports + offsets
    n_fruits = len(centers)
    sides = fruit_spheroid_sides(lod)
    # #973: each fruit has its own phase, so the part fades in fruit by fruit as its
    # ripeness rises instead of every apple appearing on the harvest window's first day.
    # #1311: tomato and sweet pepper phases span only the first FRUIT_PHASE_SPAN of the
    # ripeness ramp, so the crop fills in over the ramp's first third while the 2D layer
    # already shows full fruit (ripeness > 0.55) - by mid-window the 3D crown reads as
    # full as the 2D one instead of showing ten of twenty-eight fruit in July.  Fruit
    # trees keep the full ramp (phase_span 1.0), so an apple still ripens gradually.
    phase = rng.random(n_fruits) * max(float(phase_span), 0.0)
    return with_phase(_spheroids_geo(centers, r_xy, r_z, c_top, c_mid, c_bot, sides=sides), phase)


#: How far a petal's tip rises along its flower's facing, per unit of ``cup`` and of the
#: flower's radius (#940): a cup of 1.15 is a tulip's goblet, 1.5 times as deep as wide.
PETAL_RISE_PER_CUP: Final[float] = 1.3
#: A petal's width as a share of the ring it stands on, so that the petals of a flower
#: close into one coloured disc (or goblet) instead of a thin star (#940).
PETAL_RING_SHARE: Final[float] = 0.88
#: A petal's normals lean to the sky by this much (a unit normal plus this up) and out
#: from its flower's centre by ``PETAL_SPREAD_BEND`` per unit of radius: a petal is
#: thin, and seen from below it shows the sun through it, not a black back (#940).
PETAL_SKY_BEND: Final[float] = 0.8
PETAL_SPREAD_BEND: Final[float] = 0.35
#: A bulb's flower whose cup reaches this is a goblet (tulip 1.15, crocus 1.0): its tepals
#: lean to the sky by only this share of ``PETAL_SKY_BEND`` and their outside keeps its
#: own normal (a crown's goblets - a magnolia's, seen from below - stay thin sheets).
GOBLET_CUP: Final[float] = 0.8
GOBLET_SKY_SHARE: Final[float] = 0.25
#: A wedge flower (one triangle a petal) shades as ONE disc (#974): every petal takes the
#: flower's facing for its normal, not its own face's, bent out along the petal by this
#: much per unit of radius - a gentle dome. Each wedge petal's own normal drew a spur as
#: a faceted pinwheel, "shredded paper" from 3 m.
WEDGE_DOME_BEND: Final[float] = 0.15
#: ... and its wedges overlap at their tips (a closed ring at 0.88 left a dark slit between
#: every two wedges, the pinwheel itself, #974 round 1): a wedge flower is one disc.
WEDGE_RING_SHARE: Final[float] = 1.2
#: A tepal (a magnolia's: ``FlowerTraits.tepal``) is a spoon, not a fan (#974): widest at
#: this share of its length, as wide there as this share of the ring it stands on (the
#: tepals of a goblet overlap), to a rounded point; its edges curl in toward the flower's
#: axis by ``TEPAL_CURL`` of its half-width. A fan-shaped petal - narrow at its foot,
#: widest at a straight tip - read as a paper fan from 3 m.
TEPAL_WIDEST_AT: Final[float] = 0.55
TEPAL_RING_SHARE: Final[float] = 1.25
TEPAL_CURL: Final[float] = 0.35
#: How far a petal's tip turns from the petal's colour to its light tip colour - the 2D
#: sprite's mix for a double flower's inner ring (``generate_plant_sprites.flower_head``);
#: a flower may set its own (``FlowerTraits.tip_light``).
PETAL_TIP_LIGHT: Final[float] = 0.45
#: Petals drawn per flower at LOD0 (quads) and LOD1 (one triangle each, single whorl).
#: `PETALS_MAX_LOD0`, `PETALS_MAX_LOD1` and the flower budget constants are
#: re-exported from ``budget`` (shared with the pure planner, #1232).
#: A cluster (a lilac's panicle, a rhododendron's truss, a pelargonium's umbel) is 0.6 of
#: its recipe radius and its plant's clusters cover this share of the crown (#940, review 2).
#: A shrub that flowers on bare wood ties each flower to its nearest wood with a twig at
#: LOD0 (#940, review 2): three sides (6 triangles), paid from its flowers' budget.
#: ... 0.12 cm at its root (was 0.2: from 3 m the twigs read as dark spoke bursts, #974),
#: in the colour of a young shoot (``young_shoot_linear_rgba``), not the old bark's.
TWIG_RADIUS_CM: Final[float] = 0.12
#: A young shoot's colour: this share of the way from the plant's bark to the olive
#: palette's mid leaf colour (``PALETTES["olive"]["b1"]``) - a forsythia's this year's
#: wood is olive, not the grey-brown of its old stems (#974).
YOUNG_SHOOT_OLIVE: Final[float] = 0.85


def young_shoot_linear_rgba(traits: Traits3D) -> tuple[float, float, float, float]:
    """The linear colour of a young shoot of ``traits``' plant (#974): its bark turned
    ``YOUNG_SHOOT_OLIVE`` of the way to the olive palette's mid green."""
    bark = np.asarray(bark_linear_rgba(traits.branching)[:3], dtype=np.float64)
    olive = np.asarray(srgb_to_linear(PALETTES["olive"]["b1"])[:3], dtype=np.float64)
    r, g, b = bark + YOUNG_SHOOT_OLIVE * (olive - bark)
    return float(r), float(g), float(b), 1.0


def _frame_for(axis: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Two unit vectors ``(t, b)`` with ``(t, b, axis)`` right-handed, per row of ``axis``."""
    helper = np.zeros_like(axis)
    polar = np.abs(axis[:, 2]) >= 0.92
    helper[polar, 0] = 1.0
    helper[~polar, 2] = 1.0
    tangent = normalize_vec(np.cross(helper, axis))
    bitangent = normalize_vec(np.cross(axis, tangent))
    return tangent, bitangent


#: A flower's phase lies in [0, FLOWER_PHASE_MAX): the engine opens a plant's flowers in
#: phase order as its bloom rises and fades them as it falls (``qml/screen.vert``).
FLOWER_PHASE_MAX: Final[float] = 0.999


def with_phase(geo: RawGeo, phase: np.ndarray) -> RawGeo:
    """``geo`` - ``len(phase)`` equal blocks of vertices, one a flower or fruit - with each
    block's UV.y set to its own phase (#940, review 2; fruit #973; the channel's meaning:
    ``core.scene3d.mesh.UV_CONTRACT``). While a plant's bloom (or a fruit's ripeness
    progress) is below 1 the engine collapses every item whose phase is not below it, in
    every pass, its shadow too: flowers open and fruit ripens one by one instead of a
    whole crown popping or dithering.

    Raises ``ValueError`` when the vertices do not split into one block per phase (#971):
    the geometry used to come back unphased, and every flower opened on the first day."""
    if geo.vertex_count == 0 or len(phase) == 0:
        return geo
    if geo.vertex_count % len(phase):
        raise ValueError(f"with_phase: {geo.vertex_count} vertices do not split into "
                         f"{len(phase)} equal blocks, one per phase")
    geo.uv = geo.uv.copy()
    geo.uv[:, 1] = np.repeat(np.asarray(phase, dtype=np.float32), geo.vertex_count // len(phase))
    return geo


def _oriented_spheroids_geo(
    centers: np.ndarray,
    axes: np.ndarray,
    radii_xy: np.ndarray,
    radii_axis: np.ndarray,
    color_top: np.ndarray,
    color_mid: np.ndarray,
    color_bot: np.ndarray,
    *,
    sides: int,
) -> RawGeo:
    """``_spheroids_geo`` with each spheroid's pole turned from +z to its row of ``axes``."""
    geo = _spheroids_geo(np.zeros_like(centers), radii_xy, radii_axis, color_top, color_mid,
                         color_bot, sides=sides)
    if geo.vertex_count == 0:
        return geo
    per = geo.vertex_count // len(centers)
    tangent, bitangent = _frame_for(axes)
    basis = np.stack([tangent, bitangent, axes], axis=1)            # (N, 3 local, 3 world)
    local = geo.pos.astype(np.float64).reshape(len(centers), per, 3)
    geo.pos = (np.einsum("npk,nkw->npw", local, basis) + centers[:, None, :]).reshape(-1, 3).astype(np.float32)
    local_n = geo.nrm.astype(np.float64).reshape(len(centers), per, 3)
    geo.nrm = normalize_vec(np.einsum("npk,nkw->npw", local_n, basis).reshape(-1, 3)).astype(np.float32)
    return geo


def _petals_geo(
    centers: np.ndarray,
    facing: np.ndarray,
    radii: np.ndarray,
    n_petals: int,
    cup: float,
    petal: np.ndarray,
    light: np.ndarray,
    rng: np.random.Generator,
    *,
    quad: bool,
    tip_light: float = 0.45,
    goblet: bool = False,
    phase: np.ndarray | None = None,
    tepal: bool = False,
    ring_share: float = PETAL_RING_SHARE,
) -> RawGeo:
    """One whorl of petals round each flower, DOUBLE-SIDED: every petal twice, once
    wound to face its flower's ``facing`` (the inside of the cup: ``petal`` at the base
    to ``light`` at the tip) and once wound away from it (the petal's back). The plant's
    ``vc`` material culls back faces, so a single-sided petal vanishes from half the
    world - before #940 every petal faced the ground and no flower showed from above.

    A petal widens from its base to a blunt tip that closes the ring with its
    neighbours (``PETAL_RING_SHARE``), so a flower reads as one disc or goblet, not a
    spiky star. ``quad``: two triangles (a fan-shaped petal); else one (a wedge).
    Its normals are BENT, like the foliage's: toward the sky (``PETAL_SKY_BEND``) and
    out along the petal from its flower's centre, and both faces take the front's: a
    thin petal seen from below takes the sun through it, lit like its upper side,
    instead of the black (then dark violet) of a face turned from the light; bent along
    the petal only, so its two halves shade alike (a bend across it drew pinwheels).
    ``tip_light``: how far the tip turns toward the light colour; ``ring_share``: how much
    of the ring the petals' tips span (a crown's wedges overlap). ``tepal`` (with ``quad``):
    a spoon-shaped, in-curled tepal instead of a fan (``TEPAL_WIDEST_AT``, #974)."""
    n = len(centers)
    p = max(int(n_petals), 3)
    if n == 0:
        return empty_geo()
    tangent, bitangent = _frame_for(facing)
    turn = rng.uniform(0.0, 2.0 * math.pi, size=(n, 1))
    angle = turn + 2.0 * math.pi * np.arange(p)[None, :] / p + rng.uniform(-0.08, 0.08, size=(n, p))
    ca, sa = np.cos(angle)[..., None], np.sin(angle)[..., None]          # (n, p, 1)
    radial = ca * tangent[:, None, :] + sa * bitangent[:, None, :]       # (n, p, 3)
    side = -sa * tangent[:, None, :] + ca * bitangent[:, None, :]
    up = facing[:, None, :]
    r = radii[:, None, None]
    c = centers[:, None, :]
    rise = PETAL_RISE_PER_CUP * float(cup) * r
    tip_w = ring_share * 2.0 * math.pi * r / p                            # closes the ring
    base = c + radial * (0.10 * r)
    tip = c + radial * r + up * rise
    # the 2D flower: a petal of `petal` with a light tip over about a third of it
    tip_col = petal + float(tip_light) * (light - petal)
    if quad and tepal:
        # base, the widest point either side (curled in toward the axis), the rounded tip
        widest = base + TEPAL_WIDEST_AT * (tip - base)
        ring_r = np.linalg.norm(widest - c - ((widest - c) * up).sum(axis=-1, keepdims=True) * up,
                                axis=-1, keepdims=True)
        half = 0.5 * TEPAL_RING_SHARE * 2.0 * math.pi * ring_r / p
        inward = radial * (TEPAL_CURL * half)
        mid_col = petal + 0.5 * float(tip_light) * (light - petal)
        corners = [base, widest - side * half - inward, tip, widest + side * half - inward]
        front_tri = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.uint32)   # wound to face +facing
        front_col = [petal * 0.92, mid_col, tip_col, mid_col]
        back_col = [petal * 0.82, petal * 0.9, petal * 0.95, petal * 0.9]
    elif quad:
        corners = [base - side * (0.12 * tip_w), tip - side * (0.5 * tip_w),
                   tip + side * (0.5 * tip_w), base + side * (0.12 * tip_w)]
        front_tri = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.uint32)   # wound to face +facing
        front_col = [petal * 0.92, tip_col, tip_col, petal * 0.92]
        back_col = [petal * 0.82, petal * 0.95, petal * 0.95, petal * 0.82]
    else:
        corners = [base, tip - side * (0.5 * tip_w), tip + side * (0.5 * tip_w)]
        front_tri = np.array([[0, 1, 2]], dtype=np.uint32)
        front_col = [petal * 0.92, tip_col, tip_col]
        back_col = [petal * 0.82, petal * 0.95, petal * 0.95]
    k = len(corners)
    v = np.stack(corners, axis=2)                                         # (n, p, k, 3)
    # the face's winding normal; a deep cup can tip a petal past its flower's plane, so
    # each front face is wound toward +facing
    face_n = normalize_vec(np.cross(v[:, :, front_tri[0, 1]] - v[:, :, 0],
                                    v[:, :, front_tri[0, 2]] - v[:, :, 0]))
    if quad and tepal:   # the plane of its midrib, so both curled halves shade alike
        face_n = normalize_vec(np.cross(tip - base, side))
    wrong = (face_n * up).sum(axis=-1) < 0.0                              # (n, p)
    face_n = np.where(wrong[..., None], -face_n, face_n)
    tri_one = np.where(wrong.reshape(-1, 1, 1), front_tri[:, ::-1][None], front_tri[None])
    offsets = (np.arange(n * p, dtype=np.uint32) * k)[:, None, None]
    front = (tri_one + offsets).reshape(-1, 3).astype(np.uint32)
    pts = v.reshape(-1, 3)
    count = len(pts)
    back = (front[:, ::-1] + count).astype(np.uint32)

    # a bulb's goblet stands to the sky and is seen from its side: its steep tepals lean
    # to the sky less, and their outside keeps its own normal (a crocus goblet lit like a
    # lawn read pale lilac, +12 degrees off its purple); an open petal is a thin sheet
    sky = np.array([0.0, 0.0, PETAL_SKY_BEND * (GOBLET_SKY_SHARE if goblet else 1.0)])
    along = radial[:, :, None, :]
    reach = ((v - c[:, :, None, :]) * along).sum(axis=-1, keepdims=True) / r[:, :, None, :]
    if quad or goblet:
        spread = PETAL_SPREAD_BEND * reach * along
        base_n = face_n[:, :, None, :]
    else:   # a wedge flower: one domed disc (#974)
        spread = WEDGE_DOME_BEND * reach * along
        base_n = np.broadcast_to(up[:, :, None, :], v.shape)
    n_front = normalize_vec(base_n + sky + spread).reshape(-1, 3)
    n_back = (normalize_vec(-face_n[:, :, None, :] + sky + spread).reshape(-1, 3) if goblet
              else n_front)

    col_front = np.ones((k, 4), dtype=np.float32)
    col_back = np.ones((k, 4), dtype=np.float32)
    col_front[:, :3] = np.asarray(front_col, dtype=np.float32)
    col_back[:, :3] = np.asarray(back_col, dtype=np.float32)
    col = np.concatenate([np.tile(col_front, (n * p, 1)), np.tile(col_back, (n * p, 1))])
    pos = np.concatenate([pts, pts]).astype(np.float32)
    nrm = np.concatenate([n_front, n_back]).astype(np.float32)
    uv = np.zeros((len(pos), 2), dtype=np.float32)
    if phase is not None:
        uv[:, 1] = np.tile(np.repeat(np.asarray(phase, dtype=np.float32), p * k), 2)
    return RawGeo(pos=pos, nrm=nrm, col=col, uv=uv, tri=np.concatenate([front, back]))


#: A crown's flower at most this wide (radius, cm) draws wedge petals at LOD0 too (#972).
#: `flower_lod_form`, `flower_triangles`, `blossom_count` are shared from ``budget``.
#: `flower_triangles` already accounts for the wedge form and the disc.


def flowers_geo(
    flower: FlowerTraits,
    spec: str,
    centers: np.ndarray,
    facing: np.ndarray,
    radii: np.ndarray,
    rng: np.random.Generator,
    *,
    lod: int,
    phase: np.ndarray | None = None,
) -> RawGeo:
    """Flowers of ``flower``'s form at ``centers``, each turned to its row of ``facing``,
    in the colours of ``FLOWERS[spec]`` (the 2D table): petals, a second inner whorl for
    a double flower, and its centre - each flower carrying its ``phase`` (``with_phase``;
    drawn here when not given)."""
    if len(centers) == 0:
        return empty_geo()
    if phase is None:
        phase = rng.random(len(centers)) * FLOWER_PHASE_MAX
    outer_hex, light_hex, center_hex = FLOWERS.get(spec, FLOWERS["white"])
    c_outer = _hex_to_linear_rgb(outer_hex) * np.float32(flower.shade)
    c_light = _hex_to_linear_rgb(light_hex) * np.float32(flower.shade)
    c_center = _hex_to_linear_rgb(center_hex)
    petals, quad, double, disc_sides = flower_lod_form(flower, lod)
    facing = normalize_vec(np.asarray(facing, dtype=np.float64))
    centers = np.asarray(centers, dtype=np.float64)
    radii = np.asarray(radii, dtype=np.float64)
    # a magnolia's tepal goblet stays a thin sheet lit like its inside: with its outside's
    # own normal it went dark mauve on its shade side (hue 245, #974 round 1)
    goblet = flower.habit == "scape" and flower.cup >= GOBLET_CUP
    # a crown's wedge flower overlaps its wedges into one disc (#974); a bulb's flower sits
    # inside its plant's fit, where wider petals would shrink the clump
    ring = WEDGE_RING_SHARE if (not quad and flower.habit == "crown") else PETAL_RING_SHARE
    geos = [_petals_geo(centers, facing, radii, petals, flower.cup, c_outer, c_light, rng,
                        quad=quad, tip_light=flower.tip_light, goblet=goblet, phase=phase,
                        tepal=flower.tepal, ring_share=ring)]
    if double:
        # the inner whorl: smaller and deeper, in the 2D sprite's inner colour
        inner = c_outer + PETAL_TIP_LIGHT * (c_light - c_outer)
        geos.append(_petals_geo(centers + facing * (0.06 * radii[:, None]), facing, radii * 0.66,
                                petals, flower.cup + 0.35, inner, c_light, rng, quad=quad,
                                tip_light=flower.tip_light, phase=phase))
    if flower.disc_radius > 0.0:
        disc_r = np.maximum(radii * flower.disc_radius, 0.3)
        depth = np.maximum(radii * flower.disc_depth, 0.2)
        geos.append(with_phase(_oriented_spheroids_geo(
            centers + facing * (0.5 * depth[:, None]), facing, disc_r, depth,
            c_center, c_center * 0.85, c_center * 0.65, sides=disc_sides,
        ), phase))
    return concat_geo(geos)


# ── #1243: sculpted close-view bulb flowers (tulip, crocus, daffodil) ─────────


def bulb_flower_facings(
    kind: str, flower: FlowerTraits, azimuths: np.ndarray, rng: np.random.Generator,
) -> np.ndarray:
    """Coherent clump lean plus a small seeded scatter per flower (#1243).

    Both LOD0 (the sculpted layout) and LOD1 (the economical petal patch) call this
    with the same derived seed stream, so their flowers face the same way. A tulip or
    crocus cup leans about nine degrees with the clump; a daffodil keeps its
    outward-facing trumpet with about six degrees of lean."""
    az = np.asarray(azimuths, dtype=np.float64)
    n = len(az)
    if n == 0:
        return np.zeros((0, 3), dtype=np.float64)
    out = np.column_stack([np.cos(az), np.sin(az), np.zeros(n, dtype=np.float64)])
    up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    tilt_az = float(rng.uniform(0.0, 2.0 * math.pi))
    tilt_mag = 0.16 if kind in ("tulip", "crocus") else 0.10
    tilt = np.array([math.cos(tilt_az), math.sin(tilt_az), 0.0], dtype=np.float64) * tilt_mag
    scatter = rng.normal(0.0, 0.055, size=(n, 3))
    return normalize_vec(
        (1.0 - float(flower.face_up)) * out + float(flower.face_up) * up
        + tilt[None, :] + scatter
    )


def _bulb_flower_palette(
    flower: FlowerTraits, spec: str,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The 2D table's outer, light and centre colours in linear light (#1243)."""
    outer_hex, light_hex, center_hex = FLOWERS.get(spec, FLOWERS["white"])
    shade = float(flower.shade)
    c_outer = _hex_to_linear_rgb(outer_hex).astype(np.float64) * shade
    c_light = _hex_to_linear_rgb(light_hex).astype(np.float64) * shade
    c_center = _hex_to_linear_rgb(center_hex).astype(np.float64)
    return c_outer, c_light, c_center


def _bulb_rgb_clip(rgb: np.ndarray) -> np.ndarray:
    """Keep every flower vertex inside the plant colour gate (0.02 .. 0.90)."""
    return np.asarray(np.clip(rgb, 0.02, 0.90), dtype=np.float32)


def _strip_blocks_geo(
    rails: np.ndarray,
    front_rgb: np.ndarray,
    back_rgb: np.ndarray,
    target_front: np.ndarray,
    axis_up: np.ndarray,
) -> RawGeo:
    """Double-sided three-rail strips, one petal block after another (#1243).

    ``rails`` is ``(P, S+1, 3 rails, 3)`` (left edge, centre ridge, right edge). Each
    petal emits a front block and a back block of ``3 * (S+1)`` vertices; the front
    winding faces ``target_front``, each face carries its own bent normals and linear
    colour gradient, and the back winding is the exact reverse (no culled hole)."""
    p_count, steps, rails_n, _ = rails.shape
    if p_count == 0 or rails_n != 3:
        return empty_geo()
    segs = steps - 1
    v_face = 3 * steps
    pts = rails.reshape(p_count, v_face, 3)
    k = np.arange(segs, dtype=np.int64)
    l0, c0, r0 = 3 * k, 3 * k + 1, 3 * k + 2
    l1, c1, r1 = 3 * (k + 1), 3 * (k + 1) + 1, 3 * (k + 1) + 2
    tri_local = np.concatenate(
        [
            np.stack([l0, c0, c1], axis=1),
            np.stack([l0, c1, l1], axis=1),
            np.stack([c0, r0, r1], axis=1),
            np.stack([c0, r1, c1], axis=1),
        ],
        axis=0,
    )
    q0 = pts[:, tri_local[:, 0]]
    q1 = pts[:, tri_local[:, 1]]
    q2 = pts[:, tri_local[:, 2]]
    cross = np.cross(q1 - q0, q2 - q0)
    flip = (cross.sum(axis=1) * np.asarray(target_front, dtype=np.float64)).sum(axis=-1) < 0.0
    tri_oriented = np.where(
        flip[:, None, None], tri_local[:, ::-1][None, :, :], tri_local[None, :, :]
    )
    ar = np.arange(p_count)[:, None]
    o0 = pts[ar, tri_oriented[:, :, 0]]
    o1 = pts[ar, tri_oriented[:, :, 1]]
    o2 = pts[ar, tri_oriented[:, :, 2]]
    cross_o = np.cross(o1 - o0, o2 - o0)
    vn = np.zeros((p_count * v_face, 3), dtype=np.float64)
    for corner in range(3):
        vi = tri_oriented[:, :, corner]
        flat = (np.broadcast_to(ar, vi.shape) * v_face + vi).reshape(-1)
        np.add.at(vn, flat, cross_o.reshape(-1, 3))
    vn = vn.reshape(p_count, v_face, 3)
    n_len = np.linalg.norm(vn, axis=-1, keepdims=True)
    fallback = np.broadcast_to(np.asarray(target_front, dtype=np.float64)[:, None, :], vn.shape)
    vn = np.where(n_len > 1e-12, vn / np.maximum(n_len, 1e-12), fallback)
    axis = normalize_vec(np.asarray(axis_up, dtype=np.float64).reshape(1, 3))[0]
    world_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    front_n = normalize_vec(vn + 0.30 * axis[None, None, :] + 0.12 * world_up[None, None, :])
    back_n = normalize_vec(-vn + 0.10 * axis[None, None, :] + 0.28 * world_up[None, None, :])
    col_front = np.ones((p_count, v_face, 4), dtype=np.float32)
    col_front[..., :3] = _bulb_rgb_clip(front_rgb.reshape(p_count, v_face, 3))
    col_back = np.ones((p_count, v_face, 4), dtype=np.float32)
    col_back[..., :3] = _bulb_rgb_clip(back_rgb.reshape(p_count, v_face, 3))
    pos = np.empty((p_count, 2, v_face, 3), dtype=np.float32)
    pos[:, 0] = pts
    pos[:, 1] = pts
    nrm = np.empty((p_count, 2, v_face, 3), dtype=np.float32)
    nrm[:, 0] = front_n
    nrm[:, 1] = back_n
    col = np.empty((p_count, 2, v_face, 4), dtype=np.float32)
    col[:, 0] = col_front
    col[:, 1] = col_back
    p_off = (np.arange(p_count, dtype=np.uint32) * np.uint32(2 * v_face))[:, None, None]
    front_tri = tri_oriented.astype(np.uint32) + p_off
    back_tri = tri_oriented[:, :, ::-1].astype(np.uint32) + p_off + np.uint32(v_face)
    tri = np.concatenate([front_tri.reshape(-1, 3), back_tri.reshape(-1, 3)], axis=0)
    uv = np.zeros((p_count * 2 * v_face, 2), dtype=np.float32)
    return RawGeo(
        pos=pos.reshape(-1, 3), nrm=nrm.reshape(-1, 3), col=col.reshape(-1, 4),
        uv=uv, tri=tri,
    )


def _goblet_petal_ring(
    kind: str,
    flower: FlowerTraits,
    r_f: float,
    facing: np.ndarray,
    opening: float,
    ring_index: int,
    n_petals: int,
    ring_count: int,
    turn: float,
    jitter: np.ndarray,
    geometry: BulbFlowerLayout,
    palette: tuple[np.ndarray, np.ndarray, np.ndarray],
) -> RawGeo:
    """One staggered ring of curved goblet tepals (#1243, tulip and crocus)."""
    c_outer, c_light, _ = palette
    segs = geometry.tepal_segments
    t = np.linspace(0.0, 1.0, segs + 1, dtype=np.float64)
    tangent, bitangent = _frame_for(facing[None, :])
    t1, t2 = tangent[0], bitangent[0]
    up = np.asarray(facing, dtype=np.float64)
    sector = 2.0 * math.pi / n_petals
    two_rings = ring_count > 1
    radius_scale = 1.0 if ring_index == 0 else 0.88
    height_scale = 0.94 if (ring_index == 0 and two_rings) else 1.0
    width_scale = 1.06 if (ring_index == 0 and two_rings) else 0.94
    stagger = 0.5 * sector if ring_index > 0 else 0.0
    angles = turn + stagger + 2.0 * math.pi * np.arange(n_petals) / n_petals + jitter
    height = r_f * ((0.45 + 0.60 * flower.cup) if kind == "crocus"
                    else (0.75 + 0.65 * flower.cup))
    widen = np.sin(0.5 * math.pi * np.clip(t / 0.62, 0.0, 1.0)) ** 0.9
    rim_t = np.clip((t - 0.62) / 0.38, 0.0, 1.0)
    rim_gain = -0.42 + 0.78 * opening
    r_mid = r_f * (0.60 + 0.10 * opening)
    r_base = 0.11 * r_f
    radius = r_base + (r_mid - r_base) * widen * (1.0 + rim_gain * rim_t**1.8)
    radius = np.maximum(radius, 0.04 * r_f) * radius_scale
    edge_pull = (
        r_f
        * (
            np.sin(math.pi * t) ** 0.8 * (0.18 * (1.0 - opening) - 0.06 * opening)
            + rim_t**2 * (0.10 * (1.0 - opening) - 0.16 * opening)
        )
        * radius_scale
    )
    r_edge = np.maximum(radius - edge_pull, 0.035 * r_f)
    ridge = 0.045 * r_f * np.sin(math.pi * t) ** 1.2 * radius_scale
    r_centre = radius + ridge
    z = height * height_scale * t
    width_env = np.sin(math.pi * t**0.9) ** 0.65
    half_frac = np.clip(0.17 + 0.46 * width_env, 0.08, 0.70) * width_scale
    half_angle = sector * half_frac
    theta = np.stack(
        [
            angles[:, None] - half_angle[None, :],
            np.broadcast_to(angles[:, None], (n_petals, segs + 1)),
            angles[:, None] + half_angle[None, :],
        ],
        axis=-1,
    )
    radial = np.cos(theta)[..., None] * t1 + np.sin(theta)[..., None] * t2
    radii = np.stack(
        [
            np.broadcast_to(r_edge[None, :], (n_petals, segs + 1)),
            np.broadcast_to(r_centre[None, :], (n_petals, segs + 1)),
            np.broadcast_to(r_edge[None, :], (n_petals, segs + 1)),
        ],
        axis=-1,
    )
    z_rails = np.broadcast_to(z[None, :, None], (n_petals, segs + 1, 3))
    rails = radial * radii[..., None] + up[None, None, None, :] * z_rails[..., None]
    t_col = t**0.95
    base_col = c_outer * 0.88
    tip_col = c_outer + float(flower.tip_light) * (c_light - c_outer)
    grad = base_col[None, :] + (tip_col - base_col)[None, :] * t_col[:, None]
    centre_light = grad + 0.07 * (c_light[None, :] - grad)
    front = np.empty((n_petals, segs + 1, 3, 3), dtype=np.float64)
    front[:, :, 0, :] = (grad * 0.97)[None, :, :]
    front[:, :, 1, :] = centre_light[None, :, :]
    front[:, :, 2, :] = (grad * 0.97)[None, :, :]
    back_base = c_outer * 0.80
    back_tip = np.maximum(tip_col * 0.88, back_base)
    back_grad = back_base[None, :] + (back_tip - back_base)[None, :] * t_col[:, None]
    back = np.empty_like(front)
    back[:, :, 0, :] = back_grad[None, :, :]
    back[:, :, 1, :] = np.clip(back_grad * 1.05, 0.02, 0.90)[None, :, :]
    back[:, :, 2, :] = back_grad[None, :, :]
    mid_dir = np.cos(angles)[:, None] * t1 + np.sin(angles)[:, None] * t2
    target_front = normalize_vec(-mid_dir + 0.78 * up[None, :])
    return _strip_blocks_geo(rails, front, back, target_front, up)


def _goblet_centre_bud(
    r_f: float,
    height: float,
    facing: np.ndarray,
    turn: float,
    sides: int,
    palette: tuple[np.ndarray, np.ndarray, np.ndarray],
) -> RawGeo:
    """Closed centre bud of a tulip or crocus cup (#1243): ring, bottom and top tips."""
    _, c_light, c_center = palette
    tangent, bitangent = _frame_for(facing[None, :])
    t1, t2 = tangent[0], bitangent[0]
    up = np.asarray(facing, dtype=np.float64)
    angles = turn + 2.0 * math.pi * np.arange(sides) / sides
    radial = np.cos(angles)[:, None] * t1 + np.sin(angles)[:, None] * t2
    positions = np.empty((sides + 2, 3), dtype=np.float64)
    positions[:sides] = radial * (0.11 * r_f) + up[None, :] * (0.20 * height)
    positions[sides] = up * (-0.04 * height)
    positions[sides + 1] = up * (0.82 * height)
    tris = []
    for k in range(sides):
        k2 = (k + 1) % sides
        tris.append((sides, k2, k))
        tris.append((sides + 1, k, k2))
    tri_arr = np.asarray(tris, dtype=np.int64)
    pts_tri = positions[tri_arr]
    cross = np.cross(pts_tri[:, 1] - pts_tri[:, 0], pts_tri[:, 2] - pts_tri[:, 0])
    centroids = pts_tri.mean(axis=1)
    axis_pt = up[None, :] * (centroids @ up)[:, None]
    outward = centroids - axis_pt
    flip = (cross * outward).sum(axis=-1) < 0.0
    tri_arr[flip] = tri_arr[flip][:, ::-1]
    pts_tri = positions[tri_arr]
    cross = np.cross(pts_tri[:, 1] - pts_tri[:, 0], pts_tri[:, 2] - pts_tri[:, 0])
    vn = np.zeros_like(positions)
    for corner in range(3):
        np.add.at(vn, tri_arr[:, corner], cross)
    n_len = np.linalg.norm(vn, axis=-1, keepdims=True)
    vn = normalize_vec(np.where(n_len > 1e-12, vn / np.maximum(n_len, 1e-12), up[None, :]))
    vn = normalize_vec(vn + 0.12 * np.array([0.0, 0.0, 1.0])[None, :])
    col = np.ones((sides + 2, 4), dtype=np.float32)
    col[:sides, :3] = _bulb_rgb_clip(c_center[None, :])
    col[sides, :3] = _bulb_rgb_clip(c_center * 0.85)
    col[sides + 1, :3] = _bulb_rgb_clip(c_center + 0.30 * (c_light - c_center))
    return RawGeo(
        pos=positions.astype(np.float32), nrm=vn.astype(np.float32), col=col,
        uv=np.zeros((sides + 2, 2), dtype=np.float32),
        tri=tri_arr.astype(np.uint32).reshape(-1, 3),
    )


def _daffodil_petals_geo(
    flower: FlowerTraits,
    r_f: float,
    facing: np.ndarray,
    turn: float,
    jitter: np.ndarray,
    length_scale: np.ndarray,
    geometry: BulbFlowerLayout,
    palette: tuple[np.ndarray, np.ndarray, np.ndarray],
) -> RawGeo:
    """Six flat, gently cupped daffodil petals around the trumpet (#1243)."""
    c_outer, c_light, _ = palette
    n_petals = geometry.petal_count
    segs = geometry.tepal_segments
    t = np.linspace(0.0, 1.0, segs + 1, dtype=np.float64)
    tangent, bitangent = _frame_for(facing[None, :])
    t1, t2 = tangent[0], bitangent[0]
    up = np.asarray(facing, dtype=np.float64)
    sector = 2.0 * math.pi / n_petals
    angles = turn + 2.0 * math.pi * np.arange(n_petals) / n_petals + jitter
    radius = r_f * length_scale[:, None] * (0.17 + 0.81 * t[None, :] ** 0.9)
    width_env = np.sin(math.pi * t) ** 0.65
    half_frac = 0.22 + 0.40 * width_env
    half_angle = sector * half_frac
    z_plane = r_f * (0.02 + 0.45 * flower.cup * np.sin(math.pi * t) ** 1.1)
    ridge = 0.025 * r_f * np.sin(math.pi * t)
    edge_drop = 0.035 * r_f * np.sin(math.pi * t)
    theta = np.stack(
        [
            angles[:, None] - half_angle[None, :],
            np.broadcast_to(angles[:, None], (n_petals, segs + 1)),
            angles[:, None] + half_angle[None, :],
        ],
        axis=-1,
    )
    radial = np.cos(theta)[..., None] * t1 + np.sin(theta)[..., None] * t2
    radii = np.broadcast_to(radius[..., None], (n_petals, segs + 1, 3))
    z_rails = np.stack(
        [
            np.broadcast_to((z_plane - edge_drop)[None, :], (n_petals, segs + 1)),
            np.broadcast_to((z_plane + ridge)[None, :], (n_petals, segs + 1)),
            np.broadcast_to((z_plane - edge_drop)[None, :], (n_petals, segs + 1)),
        ],
        axis=-1,
    )
    rails = radial * radii[..., None] + up[None, None, None, :] * z_rails[..., None]
    t_col = t**0.95
    base_col = c_outer * 0.90
    tip_col = c_outer + float(flower.tip_light) * (c_light - c_outer)
    grad = base_col[None, :] + (tip_col - base_col)[None, :] * t_col[:, None]
    centre_light = grad + 0.06 * (c_light[None, :] - grad)
    front = np.empty((n_petals, segs + 1, 3, 3), dtype=np.float64)
    front[:, :, 0, :] = (grad * 0.97)[None, :, :]
    front[:, :, 1, :] = centre_light[None, :, :]
    front[:, :, 2, :] = (grad * 0.97)[None, :, :]
    back_base = c_outer * 0.82
    back_tip = np.maximum(tip_col * 0.88, back_base)
    back_grad = back_base[None, :] + (back_tip - back_base)[None, :] * t_col[:, None]
    back = np.empty_like(front)
    back[:, :, 0, :] = back_grad[None, :, :]
    back[:, :, 1, :] = np.clip(back_grad * 1.04, 0.02, 0.90)[None, :, :]
    back[:, :, 2, :] = back_grad[None, :, :]
    target_front = np.broadcast_to(up[None, :], (n_petals, 3))
    return _strip_blocks_geo(rails, front, back, target_front, up)


def _daffodil_corona_geo(
    flower: FlowerTraits,
    r_f: float,
    facing: np.ndarray,
    turn: float,
    opening: float,
    geometry: BulbFlowerLayout,
    palette: tuple[np.ndarray, np.ndarray, np.ndarray],
) -> RawGeo:
    """Hollow double-sided daffodil trumpet with a flared rim, floor and back cap (#1243)."""
    c_outer, c_light, c_center = palette
    sides = geometry.corona_sides
    segs = geometry.corona_segments
    tangent, bitangent = _frame_for(facing[None, :])
    t1, t2 = tangent[0], bitangent[0]
    up = np.asarray(facing, dtype=np.float64)
    angles = turn + 2.0 * math.pi * np.arange(sides) / sides
    radial = np.cos(angles)[:, None] * t1 + np.sin(angles)[:, None] * t2
    depth = max(r_f * float(flower.disc_depth), 0.2)
    mouth = (
        max(r_f * float(flower.disc_radius) * 1.35, 0.30 * r_f)
        * (0.92 + 0.16 * opening)
    )
    throat = max(mouth * 0.36, 0.12 * r_f)
    u = np.linspace(0.0, 1.0, segs + 1)
    rings_r = throat + (mouth - throat) * u**2.2
    rings_z = depth * u - 0.02 * depth
    wall = (
        radial[None, :, :] * rings_r[:, None, None]
        + up[None, None, :] * rings_z[:, None, None]
    )
    wall_pos = wall.reshape(-1, 3)
    k = np.arange(sides, dtype=np.int64)
    k2 = (k + 1) % sides
    tris = []
    for s in range(segs):
        b0, b1 = s * sides, (s + 1) * sides
        tris.append(np.stack([b0 + k, b0 + k2, b1 + k2], axis=1))
        tris.append(np.stack([b0 + k, b1 + k2, b1 + k], axis=1))
    tri_outer = np.concatenate(tris, axis=0)
    pts_o = wall_pos[tri_outer]
    cross_o = np.cross(pts_o[:, 1] - pts_o[:, 0], pts_o[:, 2] - pts_o[:, 0])
    centroids = pts_o.mean(axis=1)
    radial_c = centroids - up[None, :] * (centroids @ up)[:, None]
    flip = (cross_o * radial_c).sum(axis=-1) < 0.0
    tri_outer[flip] = tri_outer[flip][:, ::-1]
    world_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    radial_tiled = np.tile(radial, (segs + 1, 1))
    outer_nrm = normalize_vec(radial_tiled + 0.20 * up[None, :] + 0.10 * world_up[None, :])
    inner_nrm = normalize_vec(-radial_tiled + 0.35 * up[None, :] + 0.18 * world_up[None, :])
    outer_top = (c_outer + 0.42 * (c_light - c_outer)) * 0.92
    outer_grad = (
        (c_outer * 0.92)[None, :]
        + (outer_top - c_outer * 0.92)[None, :] * u[:, None]
    )
    inner_bottom = c_outer + 0.55 * (c_center - c_outer)
    inner_grad = (
        inner_bottom[None, :] + (c_light - inner_bottom)[None, :] * (u**1.1)[:, None]
    )
    outer_col = np.ones((len(wall_pos), 4), dtype=np.float32)
    outer_col[:, :3] = _bulb_rgb_clip(np.repeat(outer_grad, sides, axis=0))
    inner_col = np.ones((len(wall_pos), 4), dtype=np.float32)
    inner_col[:, :3] = _bulb_rgb_clip(np.repeat(inner_grad, sides, axis=0))
    outer_geo = RawGeo(
        pos=wall_pos.astype(np.float32), nrm=outer_nrm.astype(np.float32),
        col=outer_col, uv=np.zeros((len(wall_pos), 2), dtype=np.float32),
        tri=tri_outer.astype(np.uint32),
    )
    inner_geo = RawGeo(
        pos=wall_pos.astype(np.float32), nrm=inner_nrm.astype(np.float32),
        col=inner_col, uv=np.zeros((len(wall_pos), 2), dtype=np.float32),
        tri=tri_outer[:, ::-1].astype(np.uint32),
    )

    def disc(z: float, radius: float, normal_dir: np.ndarray, colour: np.ndarray) -> RawGeo:
        rim = radial * radius + up[None, :] * z
        pos = np.vstack([rim, (up * z)[None, :]])
        centre = sides
        fan = np.array([[centre, int(a), int(b)] for a, b in zip(k, k2, strict=True)],
                       dtype=np.int64)
        pts_f = pos[fan]
        cross_f = np.cross(pts_f[:, 1] - pts_f[:, 0], pts_f[:, 2] - pts_f[:, 0])
        wrong = (cross_f * normal_dir[None, :]).sum(axis=-1) < 0.0
        fan[wrong] = fan[wrong][:, ::-1]
        nrm = normalize_vec(
            np.broadcast_to(
                normalize_vec((normal_dir + 0.15 * world_up)[None, :])[0][None, :],
                pos.shape,
            )
        )
        col = np.ones((len(pos), 4), dtype=np.float32)
        col[:, :3] = _bulb_rgb_clip(colour[None, :])
        return RawGeo(
            pos=pos.astype(np.float32), nrm=nrm.astype(np.float32), col=col,
            uv=np.zeros((len(pos), 2), dtype=np.float32),
            tri=fan.astype(np.uint32).reshape(-1, 3),
        )

    floor = disc(
        depth * 0.07 - 0.02 * depth, throat * 0.95, up,
        c_center + 0.25 * (c_outer - c_center),
    )
    cap = disc(-0.035 * depth, throat * 1.04, -up, c_outer * 0.82)
    return concat_geo([outer_geo, inner_geo, floor, cap])


def _curved_scape_geo(
    root: np.ndarray,
    base: np.ndarray,
    facing: np.ndarray,
    radius: float,
    sides: int,
    color_rgba: tuple[float, float, float, float],
    *,
    bend: float,
) -> RawGeo:
    """Two-segment scape whose top ring is centred on ``base`` and tangent to ``facing``.

    The quadratic Bezier's control point lies ``bend`` of the scape length back along the
    face axis, so the upper scape bends gently into the flower's face axis and its top
    ring sits exactly in the flower's base plane (#1243). The middle ring makes one
    smooth arc for every bulb: no sideways S-bow and no sharp elbow partway up."""
    s = max(int(sides), 3)
    delta = base - root
    dist = float(np.linalg.norm(delta))
    control = base - facing * (bend * dist if dist > 1e-9 else 0.01)
    t = np.array([0.0, 0.5, 1.0], dtype=np.float64)
    centers = (
        ((1.0 - t) ** 2)[:, None] * root[None, :]
        + (2.0 * (1.0 - t) * t)[:, None] * control[None, :]
        + (t**2)[:, None] * base[None, :]
    )
    dvec = (
        2.0 * (1.0 - t)[:, None] * (control - root)[None, :]
        + 2.0 * t[:, None] * (base - control)[None, :]
    )
    t_len = np.linalg.norm(dvec, axis=1, keepdims=True)
    tangents = np.where(t_len > 1e-12, dvec / np.maximum(t_len, 1e-12), facing[None, :])
    radii = radius * np.array([1.0, 0.92, 0.78], dtype=np.float64)
    angles = np.linspace(0.0, 2.0 * math.pi, s, endpoint=False, dtype=np.float64)
    ft, fb = _frame_for(tangents)
    radial = (
        np.cos(angles)[None, :, None] * ft[:, None, :]
        + np.sin(angles)[None, :, None] * fb[:, None, :]
    )
    pos = centers[:, None, :] + radii[:, None, None] * radial
    # A tilted scape root ring dips slightly below the soil; flatten it at ground so
    # the fit frame starts at z = 0 and the shared neck/leaf geometry keeps its fit.
    pos[:, :, 2] = np.maximum(pos[:, :, 2], 0.0)
    nrm = normalize_vec(radial + 0.12 * np.array([0.0, 0.0, 1.0])[None, None, :])
    k = np.arange(s, dtype=np.int64)
    k2 = (k + 1) % s
    t0 = np.stack([k, k2, s + k2], axis=1)
    t1 = np.stack([k, s + k2, s + k], axis=1)
    tri = np.concatenate([t0, t1, t0 + s, t1 + s], axis=0).astype(np.uint32)
    col = np.broadcast_to(
        np.asarray(color_rgba, dtype=np.float32)[None, :], (3 * s, 4)
    ).copy()
    return RawGeo(
        pos=pos.reshape(-1, 3).astype(np.float32), nrm=nrm.reshape(-1, 3).astype(np.float32),
        col=col, uv=np.zeros((3 * s, 2), dtype=np.float32), tri=tri,
    )


def _sculpted_flower_local_geo(
    kind: str,
    flower: FlowerTraits,
    r_f: float,
    facing: np.ndarray,
    opening: float,
    turn: float,
    jitter: np.ndarray,
    length_scale: np.ndarray,
    geometry: BulbFlowerLayout,
    palette: tuple[np.ndarray, np.ndarray, np.ndarray],
) -> RawGeo:
    if kind == "daffodil":
        petals = _daffodil_petals_geo(
            flower, r_f, facing, turn, jitter, length_scale, geometry, palette
        )
        corona = _daffodil_corona_geo(
            flower, r_f, facing, turn, opening, geometry, palette
        )
        return concat_geo([petals, corona])
    petals_geo = []
    offset = 0
    for ring_index, n_petals in enumerate(geometry.rings):
        ring_jitter = jitter[offset:offset + n_petals]
        offset += n_petals
        petals_geo.append(
            _goblet_petal_ring(
                kind, flower, r_f, facing, opening, ring_index, n_petals,
                len(geometry.rings), turn, ring_jitter, geometry, palette,
            )
        )
    height = r_f * ((0.45 + 0.60 * flower.cup) if kind == "crocus"
                    else (0.75 + 0.65 * flower.cup))
    bud = _goblet_centre_bud(r_f, height, facing, turn + 0.5, geometry.centre_sides, palette)
    return concat_geo([*petals_geo, bud])


def sculpted_bulb_units_geo(
    kind: str,
    flower: FlowerTraits,
    spec: str,
    azimuths: np.ndarray,
    reaches: np.ndarray,
    radii: np.ndarray,
    facings: np.ndarray,
    top_heights: np.ndarray,
    phases: np.ndarray,
    rng: np.random.Generator,
    *,
    radius_cm: float,
    scape_radius: float,
    scape_sides: int,
    stem_color: tuple[float, float, float, float],
) -> RawGeo:
    """Build every sculpted LOD0 bulb unit: scape, both petal faces and centre (#1243).

    Each flower is one equal vertex block (``BulbFlowerLayout.vertices``), in flower
    order, starting with its curved scape, so one bloom phase is stamped on the
    complete scape, both faces of every tepal and the centre (UV.y). Each flower's
    highest vertex sits at ``top_heights[i]``; its base is exactly the scape's top ring
    centre and the top ring is tangent to the flower's facing axis."""
    az = np.asarray(azimuths, dtype=np.float64)
    n = len(az)
    if n == 0:
        return empty_geo()
    reaches = np.asarray(reaches, dtype=np.float64)
    radii = np.asarray(radii, dtype=np.float64)
    facings = normalize_vec(np.asarray(facings, dtype=np.float64))
    top_heights = np.asarray(top_heights, dtype=np.float64)
    phases = np.asarray(phases, dtype=np.float64)
    if not (len(reaches) == len(radii) == len(facings) == len(top_heights) == len(phases) == n):
        raise ValueError("sculpted_bulb_units_geo: per-flower arrays must have equal length")
    geometry = bulb_flower_layout(kind, flower, scape_sides=scape_sides)
    palette = _bulb_flower_palette(flower, spec)
    opening_centre = {"tulip": 0.36, "crocus": 0.68, "daffodil": 0.55}[kind]
    openings = np.clip(opening_centre + rng.uniform(-0.12, 0.12, size=n), 0.18, 0.88)
    turns = rng.uniform(0.0, 2.0 * math.pi, size=n)
    jitter = rng.uniform(-0.035, 0.035, size=(n, geometry.petal_count))
    length_scale = 1.0 + rng.uniform(-0.05, 0.05, size=(n, geometry.petal_count))
    parts: list[RawGeo] = []
    for i in range(n):
        facing = facings[i]
        local = _sculpted_flower_local_geo(
            kind, flower, float(radii[i]), facing, float(openings[i]), float(turns[i]),
            jitter[i], length_scale[i], geometry, palette,
        )
        local_max_z = float(local.pos[:, 2].max())
        base = np.array(
            [
                math.cos(float(az[i])) * float(reaches[i]),
                math.sin(float(az[i])) * float(reaches[i]),
                float(top_heights[i]) - local_max_z,
            ],
            dtype=np.float64,
        )
        root = np.array(
            [
                math.cos(float(az[i])) * float(radius_cm) * 0.06,
                math.sin(float(az[i])) * float(radius_cm) * 0.06,
                0.0,
            ],
            dtype=np.float64,
        )
        scape = _curved_scape_geo(
            root, base, facing, float(scape_radius), geometry.scape_sides, stem_color,
            bend=0.08 if kind == "daffodil" else 0.5,
        )
        flower_geo = RawGeo(
            pos=(local.pos.astype(np.float64) + base[None, :]).astype(np.float32),
            nrm=local.nrm.copy(), col=local.col.copy(), uv=local.uv.copy(),
            tri=local.tri.copy(),
        )
        block = concat_geo([scape, flower_geo])
        if block.vertex_count != geometry.vertices or block.triangle_count != geometry.triangles:
            raise AssertionError(
                f"sculpted {kind} unit has {block.vertex_count} vertices / "
                f"{block.triangle_count} triangles, layout says {geometry.vertices} / "
                f"{geometry.triangles}"
            )
        parts.append(block)
    geo = concat_geo(parts)
    if geo.vertex_count != n * geometry.vertices:
        raise AssertionError("sculpted bulb vertex blocks are not equal per flower")
    geo.uv = geo.uv.copy()
    geo.uv[:, 0] = 0.0
    geo.uv[:, 1] = np.repeat(phases.astype(np.float32), geometry.vertices)
    return geo


def _flower_facing(outward: np.ndarray, face_up: float, rng: np.random.Generator) -> np.ndarray:
    """``outward`` turned toward the sky by ``face_up`` (0..1), with a little scatter."""
    up = np.array([0.0, 0.0, 1.0], dtype=np.float64)[None, :]
    turned = (1.0 - float(face_up)) * normalize_vec(outward) + float(face_up) * up
    return normalize_vec(turned + rng.normal(0.0, 0.12, size=outward.shape))


#: The crown's outer shell (#940): a flower anchors on a leaf at least this far out
#: along its direction from the crown's centre, as a share of the farthest leaf there.
CROWN_SHELL: Final[float] = 0.78
#: Direction bins round the crown's centre (azimuth x height) the shell is measured in.
_SHELL_AZIMUTH_BINS: Final[int] = 18
_SHELL_HEIGHT_BINS: Final[int] = 9
#: No flower faces more steeply down than this (z of its outward direction): what
#: hangs under the crown is hidden by it from every camera but a worm's.
_SHELL_LOWEST_Z: Final[float] = -0.55


def _shell_mask(
    points: np.ndarray, frame: np.ndarray, threshold: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """``(in_shell, outward, half)`` of ``points`` in the crown box of ``frame`` (points):
    a point is in the shell when it lies at least ``threshold`` as far out along its
    direction from the box's centre as the farthest point there (18 x 9 direction bins),
    and does not face more steeply down than ``_SHELL_LOWEST_Z``."""
    lo, hi = frame.min(axis=0), frame.max(axis=0)
    centre = 0.5 * (lo + hi)
    half = np.maximum(0.5 * (hi - lo), 1e-3)
    rel = (points - centre) / half                   # the crown as a unit sphere
    dist = np.linalg.norm(rel, axis=1)
    dirs = rel / np.maximum(dist, 1e-9)[:, None]
    az = np.floor((np.arctan2(dirs[:, 1], dirs[:, 0]) + math.pi) / (2.0 * math.pi)
                  * _SHELL_AZIMUTH_BINS).astype(np.int64) % _SHELL_AZIMUTH_BINS
    el = np.clip(np.floor((dirs[:, 2] + 1.0) * 0.5 * _SHELL_HEIGHT_BINS).astype(np.int64),
                 0, _SHELL_HEIGHT_BINS - 1)
    cell = az * _SHELL_HEIGHT_BINS + el
    farthest = np.zeros(_SHELL_AZIMUTH_BINS * _SHELL_HEIGHT_BINS)
    np.maximum.at(farthest, cell, dist)
    shell = (dist >= threshold * farthest[cell]) & (dirs[:, 2] >= _SHELL_LOWEST_Z)
    return shell, normalize_vec(dirs * half[None, :]), half   # outward in the crown's own shape


def crown_flower_anchors(
    points: np.ndarray, count: int, rng: np.random.Generator, *, min_z: float | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """``count`` anchors on the outer shell of the foliage ``points`` and their outward
    directions (#940). A flower inside the crown is hidden by its leaves: the anchors are
    leaves within ``CROWN_SHELL`` of the farthest leaf in their direction from the
    crown's centre (the foliage's bounding-box centre). ``min_z``: none lower (an
    allium's flower heads stand at its top)."""
    pts = np.asarray(points, dtype=np.float64)
    if count <= 0 or len(pts) == 0:
        return np.zeros((0, 3)), np.zeros((0, 3))
    shell, outward_all, half = _shell_mask(pts, pts, CROWN_SHELL)
    if min_z is not None:
        shell &= pts[:, 2] >= min_z
    candidates = np.flatnonzero(shell)
    if len(candidates) == 0:
        candidates = np.arange(len(pts))
    if count <= len(candidates):
        chosen = rng.choice(candidates, size=count, replace=False)
        jitter = np.zeros((count, 3))
    else:
        chosen = rng.choice(candidates, size=count, replace=True)
        jitter = rng.normal(0.0, 0.04, size=(count, 3)) * half[None, :]
    return pts[chosen] + jitter, outward_all[chosen]


#: A plant that flowers before its leaves carries its flowers on its wood, not on leaves
#: the season has screen-doored away (#940, review 2: a cherry's flowers floated a median
#: 27 cm from any wood): on the wood's outer 30 % in the crown's box - its twigs.
WOOD_SHELL: Final[float] = 0.70
#: A blossom TREE's (the owner's flower cloud, #974) puts this share of them on
#: its crown's shell instead, each tied to its nearest wood by a bark twig at LOD0.
#: (`CLOUD_SHELL_SHARE` lives in ``budget`` and is re-exported here.)
#: ... no further from its nearest wood than this (its twig's length).
CLOUD_REACH_CM: Final[float] = 25.0


def wood_flower_anchors(
    positions: np.ndarray,
    indices: np.ndarray,
    count: int,
    rng: np.random.Generator,
    *,
    crown: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """``count`` points ON the wood's outer twigs (``WOOD_SHELL`` of the crown box of
    ``crown``, the foliage's points, else the wood's own) and their outward directions:
    a random point on a random shell triangle, so each flower sits on a twig."""
    pos = np.asarray(positions, dtype=np.float64)
    tri = np.asarray(indices, dtype=np.int64).reshape(-1, 3)
    if count <= 0 or len(tri) == 0:
        return np.zeros((0, 3)), np.zeros((0, 3))
    corners = pos[tri]                                            # (T, 3, 3)
    centroids = corners.mean(axis=1)
    frame = np.asarray(crown, dtype=np.float64) if crown is not None and len(crown) >= 4 else pos
    shell, outward_all, _half = _shell_mask(centroids, frame, WOOD_SHELL)
    candidates = np.flatnonzero(shell)
    if len(candidates) == 0:
        candidates = np.arange(len(tri))
    chosen = rng.choice(candidates, size=count, replace=count > len(candidates))
    u, v = rng.random(count), rng.random(count)
    flip = u + v > 1.0
    u, v = np.where(flip, 1.0 - u, u), np.where(flip, 1.0 - v, v)
    a, b, c = corners[chosen, 0], corners[chosen, 1], corners[chosen, 2]
    return a + u[:, None] * (b - a) + v[:, None] * (c - a), outward_all[chosen]


#: ... and the outer reach of a blossom tree's shell spurs (#1233-1237): blossoms stand
#: on lateral twigs off the crown's wood instead of sticking to the bare branches.
CLOUD_SPUR_MIN_CM: Final[float] = 18.0
_CLOUD_SPUR_TARGET_CM: Final[float] = 22.0
#: Coarse-cloud margins: a dense 80-samples/triangle audit sits up to ~0.5 cm
#: closer than the 12-samples/triangle clearance cloud, so keep the nominal band
#: inside 18..25 cm with room to spare on both ends (#1233-1237).
_CLOUD_CLEARANCE_MIN_CM: Final[float] = CLOUD_SPUR_MIN_CM + 1.0
_CLOUD_SPUR_REACH_CM: Final[float] = CLOUD_REACH_CM - 0.8
_CLOUD_RELAX_ITERATIONS: Final[int] = 12
_CLOUD_FALLBACK_TIPS: Final[int] = 32
_CLOUD_WOOD_SAMPLES_PER_TRIANGLE: Final[int] = 12


def _dense_wood_cloud(wood: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
    """Deterministic dense points over the wood's triangles for blossom clearance.

    Twelve fixed samples per triangle approximate the wood surface to a fraction of a
    centimetre without touching the main forge RNG stream.  A blossom spur must end
    18..25 cm from every piece of wood; the random six-sample lookup is too coarse to
    certify that no other branch crosses the gap (#1233-1237).
    """
    pos = np.asarray(wood[0], dtype=np.float64)
    tri = pos[np.asarray(wood[1], dtype=np.int64).reshape(-1, 3)]
    if len(tri) == 0:
        return np.zeros((0, 3), dtype=np.float64)
    rng = np.random.default_rng(0xC10D5A17)
    uv = rng.random((len(tri), _CLOUD_WOOD_SAMPLES_PER_TRIANGLE, 2))
    uv = np.where(uv.sum(axis=-1, keepdims=True) > 1.0, 1.0 - uv, uv)
    return (tri[:, None, 0] + uv[..., :1] * (tri[:, None, 1] - tri[:, None, 0])
            + uv[..., 1:] * (tri[:, None, 2] - tri[:, None, 0])).reshape(-1, 3)


def _relax_cloud_anchors(
    cloud: np.ndarray,
    anchors: np.ndarray,
    direction: np.ndarray,
    *,
    threshold: float = _CLOUD_CLEARANCE_MIN_CM,
    target: float = _CLOUD_SPUR_TARGET_CM,
    iterations: int = _CLOUD_RELAX_ITERATIONS,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Push anchors out of wood nearer than ``threshold`` to ``target`` cm clearance.

    Returns ``(anchors, roots, dist)`` where the last nearest wood sample/distance is
    for each anchor.  A direction that hits another branch is re-pushed from that
    branch; the caller replaces any anchor that cannot settle in the 18..25 cm band.
    """
    if len(anchors) == 0 or len(cloud) == 0:
        return anchors, np.zeros_like(anchors), np.zeros(len(anchors))
    idx = _nearest_sample_indices(cloud, anchors)
    near = cloud[idx]
    dist = np.linalg.norm(anchors - near, axis=1)
    for _ in range(iterations):
        bad = np.flatnonzero(dist < threshold)
        if len(bad) == 0:
            break
        away = anchors[bad] - near[bad]
        norm = np.linalg.norm(away, axis=1, keepdims=True)
        use = norm[:, 0] > 1e-6
        step = np.where(
            use[:, None], away / np.maximum(norm, 1e-6), direction[bad],
        )
        anchors = anchors.copy()
        anchors[bad] = near[bad] + step * target
        near[bad] = cloud[_nearest_sample_indices(cloud, anchors[bad])]
        dist[bad] = np.linalg.norm(anchors[bad] - near[bad], axis=1)
    return anchors, near, dist


def _cloud_shell_anchors(
    anchor_points: np.ndarray,
    wood: tuple[np.ndarray, np.ndarray],
    count: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """``count`` well-spread blossom spurs on the crown shell, each 18..25 cm off wood.

    A blossom tree's leaf shell can cluster tips along a shoot; sampling those tips
    at random stacks its cloud in narrow lines on the bare branches and lets flowers
    overlap (review run 2 of #1233-1237).  Instead, select leaf tips by farthest-point
    sampling (starting at the top tip), then stand each blossom on an outward spur
    ``CLOUD_REACH_CM`` from the nearest wood.  A dense wood-surface cloud certifies the
    finished anchor clears every branch by at least ``_CLOUD_CLEARANCE_MIN_CM``; any
    spur whose ray passes into another branch is pushed into clear air, or replaced by
    the next spread tip when it cannot settle.  The returned ``outward`` is that spur
    direction so petals face out of the crown; ``roots`` are the spur bases on wood.
    Deterministic; no random directions.
    """
    pts = np.asarray(anchor_points, dtype=np.float64)
    if count <= 0 or len(pts) == 0:
        empty = np.zeros((0, 3), dtype=np.float64)
        return empty, empty, empty
    if len(pts) < count:
        # Degenerate tiny crown: cycle the tips so the caller still receives ``count``.
        reps = int(math.ceil(count / float(len(pts))))
        pts = np.tile(pts, (reps, 1))[:count]
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    center = 0.5 * (lo + hi)
    half = np.maximum(0.5 * (hi - lo), 1e-3)
    total = min(len(pts), count + _CLOUD_FALLBACK_TIPS)
    chosen = np.empty(total, dtype=np.int64)
    # Farthest-point sampling over the leaf tips: evenly spread anchors, no rng order.
    chosen[0] = int(np.argmax(pts[:, 2]))
    best = np.sum((pts - pts[chosen[0]]) ** 2, axis=1)
    for k in range(1, total):
        j = int(np.argmax(best))
        chosen[k] = j
        best = np.minimum(best, np.sum((pts - pts[j]) ** 2, axis=1))
    tips = pts[chosen]
    cloud = _dense_wood_cloud(wood)
    if len(cloud) == 0:
        return tips[:count], np.tile([0.0, 0.0, 1.0], (count, 1)), np.zeros_like(tips[:count])
    root_idx = _nearest_sample_indices(cloud, tips)
    roots = cloud[root_idx]
    vec = tips - roots
    dist = np.linalg.norm(vec, axis=1)
    radial = normalize_vec((tips - center) / half)
    direction = normalize_vec(np.where(
        dist[:, None] > 1e-6, vec / np.maximum(dist, 1e-6)[:, None], radial,
    ))
    proposed = roots + direction * _CLOUD_SPUR_REACH_CM
    anchors, roots, clear = _relax_cloud_anchors(cloud, proposed, direction)
    direction = direction.copy()
    if total > count:
        # Replace any anchor stuck between crossing branches with the next spread tip.
        next_slot = count
        attempts = 0
        while next_slot < total and attempts < 3:
            bad = np.flatnonzero(clear[:count] < _CLOUD_CLEARANCE_MIN_CM)
            if len(bad) == 0:
                break
            for bad_slot in bad:
                if next_slot >= total:
                    break
                new_root = roots[next_slot]
                new_dir = direction[next_slot]
                new_anchor = new_root + new_dir * _CLOUD_SPUR_REACH_CM
                fixed, new_root2, new_clear = _relax_cloud_anchors(
                    cloud, new_anchor[None, :], new_dir[None, :],
                )
                if float(new_clear[0]) >= _CLOUD_CLEARANCE_MIN_CM:
                    anchors[bad_slot] = fixed[0]
                    roots[bad_slot] = new_root2[0]
                    direction[bad_slot] = new_dir
                    clear[bad_slot] = new_clear[0]
                next_slot += 1
            attempts += 1
        bad = np.flatnonzero(clear[:count] < _CLOUD_CLEARANCE_MIN_CM)
        if len(bad):
            # Last resort: move radially outward from the crown centre until in the band.
            radial_world = normalize_vec((anchors[bad] - center) / half)
            anchors[bad] = anchors[bad] + radial_world * (
                _CLOUD_SPUR_TARGET_CM - clear[bad]
            )[:, None]
            anchors[bad], roots[bad], _ = _relax_cloud_anchors(
                cloud, anchors[bad], direction[bad],
            )
            direction[bad] = normalize_vec(anchors[bad] - roots[bad])
    return anchors[:count], direction[:count], roots[:count]


def _crown_flowers_geo(
    traits: Traits3D,
    flower: FlowerTraits,
    height_cm: float,
    radius_cm: float,
    rng: np.random.Generator,
    *,
    lod: int,
    anchor_points: np.ndarray | None,
    max_tris: int | None,
    wood: tuple[np.ndarray, np.ndarray] | None = None,
    plant_tris: int | None = None,
    planned_count: int | None = None,
    planned_radius: float | None = None,
) -> RawGeo:
    """A crown's flowers (#940): as many as cover ``flower.cover`` of the crown's surface
    (``foliage.crown_surface_cm2``), within the LOD's budget, on its outer shell - the
    leaves', or for a plant that flowers before its leaves the outer twigs of ``wood``
    (its positions and triangle indices)."""
    bare_wood = traits.flowers_on_wood and wood is not None and len(wood[1]) > 0
    # a tree's skeleton has twigs enough to carry its flowers; a shrub's few stems do not
    # (a forsythia's flowers along its seven stems read as yellow bottle-brushes), so a
    # shrub that flowers on bare wood keeps its flowers on its crown's shell, each on a
    # twig of its own from the nearest wood, at LOD0
    on_wood = bare_wood and traits.archetype == "canopy"
    twigs = bare_wood and not on_wood and lod == LOD0
    # the owner's flower cloud (#974): a blossom tree's flowers along its branches alone
    # left its crown a skeleton with pink along it; CLOUD_SHELL_SHARE of them stand on the
    # crown's shell (where its spurs' leaves will be), each on a bark twig at LOD0 - a spur
    # blossom's (``wedge``); a magnolia's big goblets stand on its branch tips as they are
    has_shell = anchor_points is not None and len(anchor_points) >= 4
    if planned_count is None:
        count, radius = _crown_flower_count(
            traits, height_cm, radius_cm, lod, budget_tris=max_tris,
            plant_tris=plant_tris, wood_present=wood is not None and len(wood[1]) > 0,
            anchors_present=has_shell,
        )
    else:
        count = max(0, int(planned_count))
        radius = radius_cm if planned_radius is None else float(planned_radius)
    if count == 0:
        return empty_geo()
    shell_share = CLOUD_SHELL_SHARE if on_wood and has_shell and flower.wedge else 0.0
    tied = np.zeros(count, dtype=bool)
    if on_wood:
        assert wood is not None
        n_shell = int(round(shell_share * count))
        anchors, outward = wood_flower_anchors(wood[0], wood[1], count - n_shell, rng,
                                               crown=anchor_points)
        if n_shell:
            assert anchor_points is not None
            shell_at, shell_out, _shell_roots = _cloud_shell_anchors(
                anchor_points, wood, n_shell,
            )
            anchors = np.concatenate([anchors, shell_at])
            outward = np.concatenate([outward, shell_out])
            tied[count - n_shell:] = lod == LOD0
    elif anchor_points is not None and len(anchor_points) >= 4:
        anchors, outward = crown_flower_anchors(anchor_points, count, rng)
    else:
        anchors = _select_crown_anchors(None, count, height_cm, radius_cm, rng,
                                        z_range=(0.42, 0.94), radial_range=(0.40, 0.90))
        crown_c = np.array([0.0, 0.0, height_cm * 0.45], dtype=np.float64)
        outward = normalize_vec(anchors - crown_c[None, :])
    facing = _flower_facing(outward, flower.face_up, rng)
    radii = radius * rng.uniform(0.85, 1.15, size=count)
    # the flower sits on the leaf or twig it anchors on, not inside it
    centers = anchors + outward * (0.35 * radii[:, None])
    phase = rng.random(count) * FLOWER_PHASE_MAX
    geo = flowers_geo(flower, str(traits.blossom_spec or "white"), centers, facing, radii,
                      rng, lod=lod, phase=phase)
    if twigs:
        tied[:] = True
    if not tied.any():
        return geo
    assert wood is not None
    # a shrub's twigs are this year's olive shoots; a tree's carry its bark
    colour = young_shoot_linear_rgba(traits) if twigs else bark_linear_rgba(traits.branching)
    return concat_geo([with_phase(_twigs_to_wood(wood, anchors[tied], colour, rng), phase[tied]), geo])


def _twigs_to_wood(
    wood: tuple[np.ndarray, np.ndarray], tips: np.ndarray,
    colour: tuple[float, float, float, float], rng: np.random.Generator,
) -> RawGeo:
    """A thin twig (``TWIG_TRIANGLES``) to each of ``tips`` from its nearest wood point."""
    return frustum_tubes(_nearest_wood_points(wood, tips, rng), tips,
                         np.full(len(tips), TWIG_RADIUS_CM),
                         np.full(len(tips), TWIG_RADIUS_CM * 0.4), sides=3,
                         color_rgba=colour)


def _brute_nearest_wood(tips: np.ndarray, wood_points: np.ndarray) -> np.ndarray:
    """Exhaustive nearest wood-point lookup (small meshes / fallback)."""
    nearest = np.empty(len(tips), dtype=np.int64)
    w2 = (wood_points * wood_points).sum(axis=1)
    for i in range(0, len(tips), 2048):
        chunk = tips[i:i + 2048]
        d2 = (chunk * chunk).sum(axis=1)[:, None] + w2[None, :] - 2.0 * chunk @ wood_points.T
        nearest[i:i + 2048] = np.argmin(d2, axis=1)
    return nearest


def _nearest_sample_indices(points: np.ndarray, tips: np.ndarray) -> np.ndarray:
    """Index of each of ``tips``'s nearest point in ``points`` (exact over the cloud).

    A padded uniform grid (searched with an expanding radius until the nearest candidate
    is provably inside the searched box) avoids the O(tips x points) matrix.  Shared by
    the wood lookup and the deterministic dense wood cloud used for blossom clearance
    (#1233-1237); the exhaustive brute path handles small meshes identically.
    """
    pts = np.asarray(points, dtype=np.float64)
    tips_arr = np.asarray(tips, dtype=np.float64)
    if len(pts) == 0 or len(tips_arr) == 0:
        return np.zeros(len(tips_arr), dtype=np.int64)
    if len(pts) <= 2048:
        return _brute_nearest_wood(tips_arr, pts)
    lo = pts.min(axis=0)
    hi = pts.max(axis=0)
    extent = float((hi - lo).max())
    n_axis = max(1, int(round(len(pts) ** (1.0 / 3.0))))
    cell = max(extent / n_axis, 1e-6)
    dims = np.maximum(np.floor((hi - lo) / cell).astype(np.int64) + 1, 1)
    nx, ny, nz = int(dims[0]), int(dims[1]), int(dims[2])
    padded_y, padded_z = ny + 2, nz + 2
    wi = np.floor((pts - lo) / cell).astype(np.int64) + 1
    keys = (wi[:, 0] * padded_y + wi[:, 1]) * padded_z + wi[:, 2]
    order = np.argsort(keys)
    keys_s = keys[order]
    bounds = np.flatnonzero(np.r_[True, keys_s[1:] != keys_s[:-1], True])
    starts = bounds[:-1]
    counts = bounds[1:] - bounds[:-1]
    cells = {
        key: (int(start), int(count))
        for key, start, count in zip(
            keys_s[starts].tolist(), starts.tolist(), counts.tolist(), strict=True
        )
    }
    ti = np.floor((tips_arr - lo) / cell).astype(np.int64) + 1
    offset_cache: dict[int, list[int]] = {}

    def offsets_for(radius: int) -> list[int]:
        cached = offset_cache.get(radius)
        if cached is None:
            cached = [
                (dx * padded_y + dy) * padded_z + dz
                for dx in range(-radius, radius + 1)
                for dy in range(-radius, radius + 1)
                for dz in range(-radius, radius + 1)
            ]
            offset_cache[radius] = cached
        return cached

    nearest = np.zeros(len(tips_arr), dtype=np.int64)
    get_cell = cells.get
    max_dim = max(nx, ny, nz)
    for tip_i in range(len(tips_arr)):
        bx, by, bz = int(ti[tip_i, 0]), int(ti[tip_i, 1]), int(ti[tip_i, 2])
        base = (bx * padded_y + by) * padded_z + bz
        radius = 1
        while True:
            chunks: list[np.ndarray] = []
            for off in offsets_for(radius):
                item = get_cell(base + off)
                if item is not None:
                    start, count = item
                    chunks.append(order[start:start + count])
            if chunks:
                cand = chunks[0] if len(chunks) == 1 else np.concatenate(chunks)
                diff = tips_arr[tip_i] - pts[cand]
                d2 = diff[:, 0] * diff[:, 0] + diff[:, 1] * diff[:, 1] + diff[:, 2] * diff[:, 2]
                nearest_k = int(np.argmin(d2))
                if float(d2[nearest_k]) <= (radius * cell) ** 2:
                    nearest[tip_i] = int(cand[nearest_k])
                    break
            radius += 1
            if radius > max_dim:
                nearest[tip_i] = int(_brute_nearest_wood(
                    tips_arr[tip_i:tip_i + 1], pts
                )[0])
                break
    return nearest


def _nearest_wood_points(
    wood: tuple[np.ndarray, np.ndarray], tips: np.ndarray, rng: np.random.Generator,
) -> np.ndarray:
    """For each of ``tips`` the nearest of points spread over the wood's triangles (not
    its ring vertices, where twigs met in starbursts).

    The random samples and their exact nearest neighbour are unchanged from the
    exhaustive reference; a padded uniform grid avoids the O(tips x samples) matrix
    now that detailed wood has thousands of triangles (#1234).
    """
    tri = np.asarray(wood[0], dtype=np.float64)[np.asarray(wood[1], dtype=np.int64).reshape(-1, 3)]
    uv = rng.random((len(tri), 6, 2))
    uv = np.where(uv.sum(axis=-1, keepdims=True) > 1.0, 1.0 - uv, uv)
    wood_points = (tri[:, None, 0] + uv[..., :1] * (tri[:, None, 1] - tri[:, None, 0])
                   + uv[..., 1:] * (tri[:, None, 2] - tri[:, None, 0])).reshape(-1, 3)
    return np.asarray(wood_points[_nearest_sample_indices(wood_points, tips)])


#: Where a cluster may stand: from this share of the crown's height range up (#974).
CLUSTER_CROWN_FROM: Final[float] = 0.5
#: `_CLUSTER_FLORETS`, `_CLUSTER_FLORET_SIDES` and `_CLUSTER_BODY_SIDES` are
#: shared from ``budget`` with the pure unit planner (#1232).
#: A panicle is this many times as tall as it is wide (a lilac's: #974, "an upright cone
#: twice as tall as wide").
PANICLE_HEIGHT_PER_WIDTH: Final[float] = 2.0


def _clusters_geo(
    form: str, anchors: np.ndarray, outward: np.ndarray, cl_r: float, height_cm: float,
    lod: int, colours: tuple[np.ndarray, np.ndarray, np.ndarray], rng: np.random.Generator,
) -> RawGeo:
    """The clusters of ``form`` at ``anchors`` (#974): a body and its florets, one phase a
    cluster; ``cl_r`` is a cluster's half-width. Florets of one size spread round a dome
    read as a bunch of berries (#940's look, the review of #974); a panicle is a cone of
    florets graded small to its tip on a darker tapered body, a truss a dome of
    overlapping florets on a low body - each reads as ONE flower head."""
    light, dark, occ = colours
    n = len(anchors)
    florets = _CLUSTER_FLORETS.get(lod, 4)
    frac = np.arange(florets, dtype=np.float64) / max(florets - 1, 1)
    phase = rng.random(n) * FLOWER_PHASE_MAX
    up = np.array([0.0, 0.0, 1.0])
    if form == "raceme":     # a hanging conical raceme (wisteria), as #940 drew it
        base = anchors + outward * (0.3 * cl_r)
        dz = -cl_r * 1.6 * frac
        spread = cl_r * 0.45 * (1.0 - 0.65 * frac)
        ang = (np.arange(florets) * 2.39996)[None, :] + rng.uniform(-0.3, 0.3, size=(n, florets))
        centres = base[:, None, :] + np.stack(
            [np.cos(ang) * spread, np.sin(ang) * spread, np.broadcast_to(dz, ang.shape)], axis=-1)
        f_r = np.broadcast_to(cl_r * (0.36 - 0.10 * frac), ang.shape).reshape(-1)
        return with_phase(_spheroids_geo(centres.reshape(-1, 3), f_r, f_r * 1.25, light, dark, occ,
                                         sides=_CLUSTER_FLORET_SIDES), np.repeat(phase, florets))
    # the head's axis: up, leaning a little out of the crown
    axis = normalize_vec(up[None, :] + 0.35 * outward)
    tangent, bitangent = _frame_for(axis)
    ang = (np.arange(florets) * 2.39996)[None, :] + rng.uniform(0.0, 2.0 * math.pi, size=(n, 1))
    if form == "panicle":
        tall = PANICLE_HEIGHT_PER_WIDTH * 2.0 * cl_r
        # its foot in the leaves, its tip under the plant's top (the clamp would flatten it)
        foot = anchors - axis * (0.15 * tall)
        foot[:, 2] = np.minimum(foot[:, 2], 0.985 * height_cm - tall * axis[:, 2])
        # a fluffy cone: a body nearly as wide as the panicle, florets on its skin (a thin
        # dark spike with beads read as a mace, #974 round 1)
        along = (0.10 + 0.78 * frac) * tall
        ring = cl_r * 0.62 * (1.0 - 0.80 * frac)
        f_r = cl_r * (0.42 - 0.20 * frac)
        body_c, body_xy, body_z = foot + axis * (0.45 * tall), 0.80 * cl_r, 0.5 * tall
    else:   # a truss: a dome of florets
        foot = anchors + outward * (0.15 * cl_r)
        lift = np.sqrt(np.clip(1.0 - frac, 0.0, 1.0))                # rim to crown of the dome
        along = cl_r * (0.15 + 0.55 * (1.0 - lift))
        ring = cl_r * 0.62 * lift
        f_r = np.full(florets, cl_r * 0.40)
        body_c, body_xy, body_z = foot + axis * (0.20 * cl_r), 0.70 * cl_r, 0.45 * cl_r
    offsets = (np.cos(ang)[..., None] * tangent[:, None, :]
               + np.sin(ang)[..., None] * bitangent[:, None, :])
    centres = (foot[:, None, :] + axis[:, None, :] * along[None, :, None]
               + offsets * np.broadcast_to(ring, (florets,))[None, :, None])
    radii = np.broadcast_to(f_r, (n, florets)).reshape(-1)
    petals = with_phase(_oriented_spheroids_geo(
        centres.reshape(-1, 3), np.repeat(axis, florets, axis=0), radii, radii * 0.9,
        light, 0.5 * (light + dark), dark, sides=_CLUSTER_FLORET_SIDES), np.repeat(phase, florets))
    # the body is the head's mass of florets seen through: the 2D cluster's mid colour
    # on top, its shade below
    body = _oriented_spheroids_geo(body_c, axis, np.full(n, body_xy), np.full(n, body_z),
                                   0.5 * (light + dark), dark, 0.6 * dark + 0.4 * occ,
                                   sides=_CLUSTER_BODY_SIDES.get(lod, 4))
    if form == "panicle":   # taper the body to the panicle's tip: a cone, not an egg
        per = body.vertex_count // n
        rel = body.pos.astype(np.float64).reshape(n, per, 3) - body_c[:, None, :]
        height = (rel * axis[:, None, :]).sum(axis=-1, keepdims=True)
        radial = rel - height * axis[:, None, :]
        taper = 1.0 - 0.75 * np.clip((height / body_z + 1.0) * 0.5, 0.0, 1.0)
        body.pos = (body_c[:, None, :] + height * axis[:, None, :]
                    + radial * taper).reshape(-1, 3).astype(np.float32)
    return concat_geo([with_phase(body, phase), petals])


def build_blossom_accents(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    rng: np.random.Generator,
    *,
    lod: int = LOD0,
    anchor_points: np.ndarray | None = None,
    max_tris: int | None = None,
    wood: tuple[np.ndarray, np.ndarray] | None = None,
    plant_tris: int | None = None,
    planned: Sequence[AccentAllocation] | None = None,
) -> RawGeo:
    """Build 3D blossoms: a crown's flowers (``Traits3D.flower`` with the ``crown`` habit:
    a ``flowers`` recipe or a fruit tree's blossom), ``clusters`` and ``puffs``. A bulb's
    and a stemmed flower's own builders place theirs (``scape`` / ``head``, #940).
    ``max_tris``: the LOD's triangles left for them; ``wood``: the plant's wood (positions,
    triangle indices) a plant that flowers on bare wood carries them on; ``plant_tris``:
    its wood and foliage triangles, which cap its flowers' (``flower_triangle_cap``, #972).
    ``planned``: complete-unit counts from the pure allocation planner (#1232)."""
    if lod == LOD2:
        return empty_geo()

    recipe = recipe_for(traits.sprite)
    geos: list[RawGeo] = []
    by_kind = {entry.kind: entry for entry in planned} if planned is not None else {}

    # 1. A crown's flowers, counted by its surface (#940)
    flower = traits.flower
    if flower is not None and flower.habit == "crown":
        crown_entry = by_kind.get("crown_flowers")
        if planned is None or crown_entry is not None:
            geos.append(_crown_flowers_geo(
                traits, flower, height_cm, radius_cm, rng, lod=lod,
                anchor_points=anchor_points, max_tris=max_tris,
                wood=wood, plant_tris=plant_tris,
                planned_count=None if crown_entry is None else crown_entry.units,
                planned_radius=None if crown_entry is None else crown_entry.radius_cm,
            ))

    # 2. `clusters` (lilac, hydrangea, rhododendron, viburnum, wisteria, chives, geranium):
    # counted by the crown's surface and sized as they really are, like a crown's flowers
    # (#940, review 2: a fixed 10 and the plant-scaled size hid every truss in a crown)
    clusters_dict = recipe.get("clusters")
    if isinstance(clusters_dict, Mapping):
        c_dark = _hex_to_linear_rgb(str(clusters_dict.get("dark", "#8a68c0")))
        c_light = _hex_to_linear_rgb(str(clusters_dict.get("light", "#d0c0f0")))
        c_occ = _hex_to_linear_rgb(str(clusters_dict.get("occ", "#4a2f80")))
        form = cluster_form(traits)
        cluster_entry = by_kind.get("clusters")
        if planned is None or cluster_entry is not None:
            if cluster_entry is None:
                n_clusters, cl_r = _cluster_count(
                    traits, clusters_dict, height_cm, radius_cm, lod,
                    budget_tris=max_tris, plant_tris=plant_tris,
                )
            else:
                n_clusters = cluster_entry.units
                cl_r = cluster_entry.radius_cm
            if n_clusters:
                if anchor_points is not None and len(anchor_points) >= 4:
                    # #974: a truss or a panicle stands at a shoot's tip, in the crown's TOP
                    # half (an allium's flower heads at its top third); spread over the whole
                    # shell they read as berries hung in the leaves
                    z = np.asarray(anchor_points, dtype=np.float64)[:, 2]
                    min_z = (height_cm * 0.65 if traits.archetype == "allium"
                             else float(z.min() + CLUSTER_CROWN_FROM * (z.max() - z.min())))
                    anchors, outward = crown_flower_anchors(anchor_points, n_clusters, rng, min_z=min_z)
                else:
                    anchors = _select_crown_anchors(None, n_clusters, height_cm, radius_cm, rng,
                                                    z_range=(0.55, 0.92), radial_range=(0.45, 0.88))
                    outward = normalize_vec(anchors - np.array([0.0, 0.0, height_cm * 0.45])[None, :])
                geos.append(_clusters_geo(form, anchors, outward, cl_r, height_cm, lod,
                                          (c_light, c_dark, c_occ), rng))

    # 3. `puffs` (lavender flower spikes)
    puffs_dict = recipe.get("puffs")
    if isinstance(puffs_dict, Mapping):
        c_dark = _hex_to_linear_rgb(str(puffs_dict.get("dark", "#6b46ab")))
        c_light = _hex_to_linear_rgb(str(puffs_dict.get("light", "#a98fe0")))
        puff_entry = by_kind.get("puffs")
        n_puffs = (puff_spec_units(puffs_dict, lod) if planned is None
                   else (puff_entry.units if puff_entry is not None else 0))
        if n_puffs > 0:
            anchors = _select_crown_anchors(
                anchor_points,
                n_puffs,
                height_cm,
                radius_cm,
                rng,
                z_range=(0.68, 0.94),
                radial_range=(0.35, 0.88),
            )
            spike_h = max(height_cm * 0.14, 2.2)
            spike_r = max(radius_cm * 0.045, 0.65)
            crown_c = np.array([0.0, 0.0, height_cm * 0.35], dtype=np.float64)
            dirs = normalize_vec(anchors - crown_c[None, :] + np.array([0.0, 0.0, height_cm * 0.6])[None, :])
            p0 = anchors - dirs * (spike_h * 0.35)
            p1 = anchors + dirs * (spike_h * 0.65)
            c_mid = 0.5 * (c_dark + c_light)
            geos.append(with_phase(
                frustum_tubes(
                    p0,
                    p1,
                    np.full(len(anchors), spike_r, dtype=np.float64),
                    np.full(len(anchors), spike_r * 0.45, dtype=np.float64),
                    sides=puff_tube_sides(lod),
                    color_rgba=(float(c_mid[0]), float(c_mid[1]), float(c_mid[2]), 1.0),
                ), rng.random(len(anchors)) * FLOWER_PHASE_MAX,
            ))

    return concat_geo(geos)


def build_umbel_accents(
    umbel_spec: Mapping[str, Any],
    palette_name: str,
    height_cm: float,
    radius_cm: float,
    rng: np.random.Generator,
    *,
    lod: int = LOD0,
    anchor_points: np.ndarray | None = None,
    max_units: int | None = None,
) -> RawGeo:
    """Build 3D compound umbels (`umbels` recipe key: spoke rays + floret discs)."""
    if lod == LOD2:
        return empty_geo()

    c_col = _hex_to_linear_rgb(str(umbel_spec.get("col", "#e8c34a")))
    c_light = _hex_to_linear_rgb(str(umbel_spec.get("light", "#f8e48a")))
    pal = PALETTES.get(palette_name, PALETTES["fresh"])
    c_ray = _hex_to_linear_rgb(pal["b1"])

    n_umbels = umbel_spec_units(umbel_spec, lod)
    if max_units is not None:
        n_umbels = max(0, min(n_umbels, int(max_units)))
    if n_umbels <= 0:
        return empty_geo()
    ref_r = float(umbel_spec.get("radius", 5.0))
    plant_scale = max(min(height_cm, radius_cm * 2.0) / 100.0, 0.32)
    umbel_r = np.clip(ref_r * 0.85 * plant_scale, 1.5, max(radius_cm * 0.24, 2.5))

    anchors = _select_crown_anchors(
        anchor_points,
        n_umbels,
        height_cm,
        radius_cm,
        rng,
        z_range=(0.65, 0.93),
        radial_range=(0.20, 0.82),
    )

    rays_per_umbel = umbel_ray_count_per_umbel(lod) - 1
    ray_sides = umbel_ray_sides()
    ray_p0: list[np.ndarray] = []
    ray_p1: list[np.ndarray] = []
    floret_centers: list[np.ndarray] = []

    for hub in anchors:
        base_hub = hub - np.array([0.0, 0.0, umbel_r * 0.45], dtype=np.float64)
        # Central ray
        ray_p0.append(base_hub)
        ray_p1.append(hub + np.array([0.0, 0.0, umbel_r * 0.12], dtype=np.float64))
        floret_centers.append(hub + np.array([0.0, 0.0, umbel_r * 0.15], dtype=np.float64))
        for r_i in range(rays_per_umbel):
            ang = 2.0 * math.pi * r_i / rays_per_umbel + float(rng.uniform(-0.15, 0.15))
            tip = hub + np.array(
                [math.cos(ang) * umbel_r * 0.78, math.sin(ang) * umbel_r * 0.78, umbel_r * 0.05],
                dtype=np.float64,
            )
            ray_p0.append(base_hub)
            ray_p1.append(tip)
            floret_centers.append(tip)

    ray_r = max(umbel_r * 0.045, 0.18)
    rays_geo = frustum_tubes(
        np.asarray(ray_p0, dtype=np.float64),
        np.asarray(ray_p1, dtype=np.float64),
        np.full(len(ray_p0), ray_r, dtype=np.float64),
        np.full(len(ray_p0), ray_r * 0.7, dtype=np.float64),
        sides=ray_sides,
        color_rgba=(float(c_ray[0]), float(c_ray[1]), float(c_ray[2]), 1.0),
    )

    fc = np.asarray(floret_centers, dtype=np.float64)
    disc_r = np.full(len(fc), max(umbel_r * 0.28, 0.55), dtype=np.float64)
    discs_geo = _spheroids_geo(
        fc,
        disc_r,
        disc_r * 0.42,
        c_light,
        c_col,
        c_col * 0.78,
        sides=umbel_floret_sides(lod),
    )
    # one phase an umbel, its rays and its florets (#940, review 2)
    phase = np.repeat(rng.random(len(anchors)) * FLOWER_PHASE_MAX, rays_per_umbel + 1)
    return concat_geo([with_phase(rays_geo, phase), with_phase(discs_geo, phase)])


def build_pod_accents(
    pod_spec: Mapping[str, Any],
    height_cm: float,
    radius_cm: float,
    rng: np.random.Generator,
    *,
    lod: int = LOD0,
    anchor_points: np.ndarray | None = None,
    upright: bool = False,
    max_units: int | None = None,
) -> RawGeo:
    """Build 3D elongated pods (`pods` recipe key: bean, pea, cucumber, zucchini, okra)."""
    if lod == LOD2:
        return empty_geo()

    c_dark = _hex_to_linear_rgb(str(pod_spec.get("dark", "#3f8226")))
    c_light = _hex_to_linear_rgb(str(pod_spec.get("light", "#9fdf6f")))
    c_mid = 0.55 * c_light + 0.45 * c_dark

    n_pods = pod_spec_units(pod_spec, lod)
    if max_units is not None:
        n_pods = max(0, min(n_pods, int(max_units)))
    if n_pods <= 0:
        return empty_geo()
    ref_len = float(pod_spec.get("length", 8.5))
    plant_scale = max(min(height_cm, radius_cm * 2.0) / 110.0, 0.35)
    pod_len = np.clip(ref_len * 0.85 * plant_scale, 2.2, max(height_cm * 0.18, 3.5))
    pod_r = max(pod_len * 0.12, 0.35)

    anchors = _select_crown_anchors(
        anchor_points,
        n_pods,
        height_cm,
        radius_cm,
        rng,
        z_range=(0.25, 0.82),
        radial_range=(0.35, 0.85),
    )

    p0_list: list[np.ndarray] = []
    p1_list: list[np.ndarray] = []
    r0_list: list[float] = []
    r1_list: list[float] = []

    sign_z = 1.0 if upright else -1.0
    for a_pt in anchors:
        az = math.atan2(float(a_pt[1]), float(a_pt[0])) + float(rng.uniform(-0.4, 0.4))
        curve_xy = np.array([math.cos(az), math.sin(az)], dtype=np.float64) * (pod_len * 0.16)
        mid_pt = a_pt + np.array([curve_xy[0] * 0.5, curve_xy[1] * 0.5, sign_z * pod_len * 0.5], dtype=np.float64)
        tip_pt = a_pt + np.array([curve_xy[0], curve_xy[1], sign_z * pod_len], dtype=np.float64)
        # Upper half of pod (calyx -> belly)
        p0_list.append(a_pt)
        p1_list.append(mid_pt)
        r0_list.append(pod_r * 0.55)
        r1_list.append(pod_r)
        # Lower half of pod (belly -> tapered tip)
        p0_list.append(mid_pt)
        p1_list.append(tip_pt)
        r0_list.append(pod_r)
        r1_list.append(pod_r * 0.28)

    return with_phase(frustum_tubes(
        np.asarray(p0_list, dtype=np.float64),
        np.asarray(p1_list, dtype=np.float64),
        np.asarray(r0_list, dtype=np.float64),
        np.asarray(r1_list, dtype=np.float64),
        sides=pod_tube_sides(lod),
        color_rgba=(float(c_mid[0]), float(c_mid[1]), float(c_mid[2]), 1.0),
    ), rng.random(n_pods))


def build_tuber_accents(
    bulb_spec: Mapping[str, Any],
    height_cm: float,
    radius_cm: float,
    *,
    lod: int = LOD0,
    basal_center: np.ndarray | None = None,
    max_units: int | None = None,
) -> RawGeo:
    """Build a 3D partially emerged root crown / tuber (`bulb` recipe key) at the plant base."""
    if lod == LOD2 or (max_units is not None and max_units <= 0):
        return empty_geo()

    triad = bulb_spec.get("triad", ("#e8c890", "#c89050", "#8a5a24"))
    if isinstance(triad, Sequence) and len(triad) >= 3:
        c_top = _hex_to_linear_rgb(str(triad[0]))
        c_mid = _hex_to_linear_rgb(str(triad[1]))
        c_bot = _hex_to_linear_rgb(str(triad[2]))
    else:
        c_top = _hex_to_linear_rgb("#e8c890")
        c_mid = _hex_to_linear_rgb("#c89050")
        c_bot = _hex_to_linear_rgb("#8a5a24")

    ref_r = float(bulb_spec.get("radius", 6.5))
    tuber_r_xy = np.clip(radius_cm * (ref_r / 28.0), max(radius_cm * 0.14, 1.0), max(radius_cm * 0.34, 2.5))
    tuber_r_z = np.clip(height_cm * 0.11, 0.8, max(height_cm * 0.20, 1.8))

    cx = float(basal_center[0]) if basal_center is not None else 0.0
    cy = float(basal_center[1]) if basal_center is not None else 0.0
    center = np.array([[cx, cy, tuber_r_z * 1.05]], dtype=np.float64)

    return _spheroids_geo(
        center,
        np.array([tuber_r_xy], dtype=np.float64),
        np.array([tuber_r_z], dtype=np.float64),
        c_top,
        c_mid,
        c_bot,
        sides=tuber_spheroid_sides(lod),
    )


def _clamp_accent_geo(geo: RawGeo, height_cm: float, radius_cm: float) -> RawGeo:
    """Clamp accent geometry inside `[0, height_cm]` and `REACH_MAX * radius_cm` with valid `vc` normals."""
    if geo.vertex_count == 0 or geo.triangle_count == 0:
        return empty_geo()

    out = geo.copy()
    p = out.pos.astype(np.float64)
    limit_r = float(radius_cm) * (REACH_MAX - 0.01)
    r = np.hypot(p[:, 0], p[:, 1])
    far = r > limit_r
    if np.any(far):
        factor = limit_r / np.maximum(r[far], 1e-6)
        p[far, 0] *= factor
        p[far, 1] *= factor
    p[:, 2] = np.clip(p[:, 2], 0.01, float(height_cm) * 0.995)
    out.pos = p.astype(np.float32)
    out.uv = out.uv.astype(np.float32).copy()
    out.uv[:, 0] = 0.0          # UV.y keeps each flower's phase (``mesh.UV_CONTRACT``)
    out.nrm = _fix_vc_flat_normals(out.pos, out.nrm, out.tri)
    return out


def flower_part(geo: RawGeo, height_cm: float, radius_cm: float) -> MeshPart:
    """``geo`` - flowers a builder placed in its fitted frame (a sunflower's heads, #940) -
    clamped into the plant's height and reach, as the plant's ``flowers`` part."""
    return MeshPart(mesh=_clamp_accent_geo(geo, height_cm, radius_cm).to_mesh(),
                    material_kind="vc", casts_shadow=True, tinted=False, name=FLOWER_PART)


def build_accents(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int = 0,
    *,
    lod: int = LOD0,
    anchor_points: np.ndarray | None = None,
    root_points: np.ndarray | None = None,
    basal_center: np.ndarray | None = None,
    max_tris: int | None = None,
    family: str | None = None,
    wood: tuple[np.ndarray, np.ndarray] | None = None,
    plant_tris: int | None = None,
    planned: Sequence[AccentAllocation] | None = None,
) -> RawGeo:
    """Build combined seasonal accent geometry (`PART_ACCENTS`) for `traits`. ``plant_tris``:
    the plant's own wood and foliage triangles, which cap its flowers' (#972).
    ``planned``: complete-unit counts from the pure planner (#1232); every emitter shares
    those counts so no prefix triangle cut is made.  ``root_points`` (#1233-1237) are
    one fitted foliage root per logical leaf, used by near-canopy fruit instead of
    the leaf tips in ``anchor_points``."""
    validate_lod(lod)
    if lod == LOD2:
        return empty_geo()

    recipe = recipe_for(traits.sprite)
    rng = _seed_rng(seed, 0xACCE5701)
    if planned is None:
        planned = plan_accent_family(
            traits, height_cm, radius_cm, lod=lod, family=family, max_tris=max_tris,
            plant_tris=plant_tris,
            wood_present=wood is not None and len(wood[1]) > 0,
            anchors_present=anchor_points is not None and len(anchor_points) >= 4,
        )
    relevant = [entry for entry in planned if family is None or entry.family == family]
    by_kind = {entry.kind: entry for entry in relevant}
    parts: list[RawGeo] = []

    # 1. Tubers / root crowns (`bulb`)
    bulb_spec = recipe.get("bulb")
    tuber_entry = by_kind.get("tubers")
    if (isinstance(bulb_spec, Mapping) and family in (None, TUBER_PART)
            and tuber_entry is not None and tuber_entry.units > 0):
        parts.append(
            build_tuber_accents(
                bulb_spec,
                height_cm,
                radius_cm,
                lod=lod,
                basal_center=basal_center,
                max_units=tuber_entry.units,
            )
        )

    # 2. Pods (`pods`)
    pod_spec = recipe.get("pods")
    pod_entry = by_kind.get("pods")
    if (isinstance(pod_spec, Mapping) and family in (None, FRUIT_PART)
            and pod_entry is not None and pod_entry.units > 0):
        parts.append(
            build_pod_accents(
                pod_spec,
                height_cm,
                radius_cm,
                rng,
                lod=lod,
                anchor_points=anchor_points,
                upright=(traits.sprite.name == "okra"),
                max_units=pod_entry.units,
            )
        )

    # 3. Umbels (`umbels`)
    umbel_spec = recipe.get("umbels")
    umbel_entry = by_kind.get("umbels")
    if (isinstance(umbel_spec, Mapping) and family in (None, FLOWER_PART)
            and umbel_entry is not None and umbel_entry.units > 0):
        parts.append(
            build_umbel_accents(
                umbel_spec,
                traits.palette,
                height_cm,
                radius_cm,
                rng,
                lod=lod,
                anchor_points=anchor_points,
                max_units=umbel_entry.units,
            )
        )

    # 4. Fruits (`fruit`, `fruit2`): tomato and sweet pepper fill their fruit over the
    # first FRUIT_PHASE_SPAN of the ripeness ramp; trees keep the full ramp (#973, #1311).
    annual_crop = traits.sprite.name in ("tomato", "pepper")
    for fruit_key in ("fruit", "fruit2"):
        fruit_spec = recipe.get(fruit_key)
        fruit_entry = by_kind.get(fruit_key)
        if (isinstance(fruit_spec, Mapping) and family in (None, FRUIT_PART)
                and fruit_entry is not None and fruit_entry.units > 0):
            parts.append(
                build_fruit_accents(
                    fruit_spec,
                    height_cm,
                    radius_cm,
                    rng,
                    lod=lod,
                    anchor_points=anchor_points,
                    root_points=root_points,
                    max_units=fruit_entry.units,
                    phase_span=FRUIT_PHASE_SPAN if annual_crop else 1.0,
                    plant_scale_floor=1.0 if annual_crop else 0.35,
                )
            )

    # 5. Blossoms (a crown's `flowers` or fruit-tree blossom, `clusters`, `puffs`)
    crown_flower = traits.flower is not None and traits.flower.habit == "crown"
    if family in (None, FLOWER_PART) and (
        crown_flower or "clusters" in recipe or "puffs" in recipe
    ):
        blossom_planned = tuple(
            entry for entry in relevant
            if entry.kind in ("crown_flowers", "clusters", "puffs")
        )
        if blossom_planned:
            parts.append(
                build_blossom_accents(
                    traits,
                    height_cm,
                    radius_cm,
                    rng,
                    lod=lod,
                    anchor_points=anchor_points,
                    max_tris=None,
                    wood=wood,
                    plant_tris=plant_tris,
                    planned=blossom_planned,
                )
            )

    if not parts:
        return empty_geo()

    combined = concat_geo(parts)
    if max_tris is not None and combined.triangle_count > max_tris:
        # The pure planner must have bounded every complete unit; fail loudly rather than
        # arbitrarily cutting a partial flower/cluster/fruit triangle prefix (#1232).
        raise ValueError(
            f"accent plan emitted {combined.triangle_count} triangles over budget {max_tris}"
        )
    return _clamp_accent_geo(combined, height_cm, radius_cm)


def _far_accent_colour(traits: Traits3D, family: str) -> np.ndarray | None:
    """The one colour a far accent patch shows for ``family``, or None when the plant has
    no such accent (#948). Flower colours come from the recipe's own ``flowers``,
    ``clusters``, ``puffs`` or ``umbels`` (the 2D tables), fruit from its ``fruit`` kind."""
    recipe = recipe_for(traits.sprite)
    if family == FLOWER_PART:
        flower = traits.flower
        if flower is not None and flower.habit != "crown":
            return None                       # a bulb's or a stem's own builder places its flowers
        # A clusters/puffs/umbels plant carries its own colour in the recipe; its
        # blossom_spec is only a generic fallback (a rhododendron's "pink" is lighter
        # than its deep-pink trusses).
        for key, fallback in (("clusters", "#d0c0f0"), ("puffs", "#a98fe0")):
            spec_map = recipe.get(key)
            if isinstance(spec_map, Mapping):
                return _hex_to_linear_rgb(str(spec_map.get("light", fallback)))
        umbels = recipe.get("umbels")
        if isinstance(umbels, Mapping):
            return _hex_to_linear_rgb(str(umbels.get("light", "#fae89a")))
        flowers = recipe.get("flowers")
        spec = (str(flowers.get("spec", "white")) if isinstance(flowers, Mapping)
                else traits.blossom_spec)
        if spec:
            return _hex_to_linear_rgb(str(FLOWERS.get(spec, FLOWERS["white"])[0]))
        return None
    if family == FRUIT_PART:
        for key in ("fruit", "fruit2"):
            spec_map = recipe.get(key)
            if isinstance(spec_map, Mapping):
                kind = str(spec_map.get("kind", "apple"))
                return _hex_to_linear_rgb(str(FRUITS.get(kind, FRUITS["apple"])[1]))
    return None


def flower_accent_colour(traits: Traits3D) -> np.ndarray:
    """The light petal colour of a plant's own flower (#948): a bulb's far marker and a
    stemmed flower's, where the flower is placed by its builder rather than a crown."""
    spec = str(traits.blossom_spec or "white")
    return _hex_to_linear_rgb(str(FLOWERS.get(spec, FLOWERS["white"])[0]))


def far_patches_geo(
    centers: np.ndarray,
    outward: np.ndarray,
    size: np.ndarray,
    colour: np.ndarray,
    phase: np.ndarray,
    *,
    double_sided: bool = True,
) -> RawGeo:
    """One triangular patch at each centre, facing ``outward`` (#948).

    A far crown cannot afford individual flowers or fruit: a few triangles a blossom or
    a fruit carry the colour of the crop to a crown 45 m away. A double-sided patch
    shows from any side (a bulb's flower on a scape); a single-sided one keeps the LOD2
    budget for twice as many patches, half of them facing the camera. ``with_phase``
    gives each patch its own open/fade phase."""
    n = len(centers)
    if n == 0:
        return empty_geo()
    normals = normalize_vec(np.asarray(outward, dtype=np.float64))
    up = np.broadcast_to(np.array([0.0, 0.0, 1.0]), normals.shape)
    tangent = np.cross(normals, up)
    bad = np.linalg.norm(tangent, axis=1) < 1e-6
    if np.any(bad):
        tangent[bad] = np.cross(normals[bad], np.array([1.0, 0.0, 0.0]))
    tangent = normalize_vec(tangent)
    bitangent = normalize_vec(np.cross(normals, tangent))
    radius = np.asarray(size, dtype=np.float64).reshape(-1, 1)
    root3 = math.sqrt(3.0) * 0.5
    p0 = centers + tangent * radius
    p1 = centers - 0.5 * tangent * radius + root3 * bitangent * radius
    p2 = centers - 0.5 * tangent * radius - root3 * bitangent * radius
    winding = np.cross(p1 - p0, p2 - p0)
    flip = (winding * normals).sum(axis=1) < 0.0
    if np.any(flip):
        p1[flip], p2[flip] = p2[flip].copy(), p1[flip].copy()
    front = np.stack([p0, p1, p2], axis=1).reshape(-1, 3)
    if double_sided:
        back = np.stack([p2, p1, p0], axis=1).reshape(-1, 3)
        pos = np.concatenate([front, back], axis=0).astype(np.float32)
        nrm = np.repeat(np.concatenate([normals, -normals], axis=0).astype(np.float32), 3, axis=0)
        per_patch = 6
    else:
        pos = front.astype(np.float32)
        nrm = np.repeat(normals.astype(np.float32), 3, axis=0)
        per_patch = 3
    rgba = np.array([*colour, 1.0], dtype=np.float32)
    col = np.tile(rgba, (len(pos), 1))
    indices = (np.arange(n, dtype=np.uint32)[:, None] * per_patch
               + np.arange(per_patch, dtype=np.uint32)[None, :]).reshape(-1, 3)
    geo = RawGeo(pos=pos, nrm=nrm, col=col,
                 uv=np.zeros((len(pos), 2), dtype=np.float32), tri=indices)
    return with_phase(geo, np.asarray(phase, dtype=np.float64))


def _far_marker_anchors(
    points: np.ndarray | None, count: int, height_cm: float, radius_cm: float,
    rng: np.random.Generator,
) -> np.ndarray:
    """``count`` evenly spread points on a crown's outer shell (#948): the farthest
    foliage point in each azimuth sector, pushed a little outward; a synthetic ring
    where the crown has no foliage to sample."""
    z_lo, z_hi = height_cm * 0.30, height_cm * 0.92
    chosen: list[np.ndarray] = []
    pts = np.asarray(points, dtype=np.float64) if points is not None else None
    if pts is not None and len(pts) >= count:
        keep = (pts[:, 2] >= z_lo) & (pts[:, 2] <= z_hi)
        pts = pts[keep] if int(keep.sum()) >= count else pts
        az = np.arctan2(pts[:, 1], pts[:, 0])
        bins = (np.floor((az + math.pi) / (2.0 * math.pi) * count).astype(np.int64)) % count
        for b in range(count):
            index = np.flatnonzero(bins == b)
            if len(index) == 0:
                continue
            far = index[np.argmax(np.hypot(pts[index, 0], pts[index, 1]))]
            chosen.append(pts[far].copy())
    while len(chosen) < count:
        angle = 2.0 * math.pi * (len(chosen) / count) + rng.uniform(-0.2, 0.2)
        chosen.append(np.array([
            math.cos(angle) * radius_cm * 0.92,
            math.sin(angle) * radius_cm * 0.92,
            rng.uniform(z_lo, z_hi),
        ]))
    anchors = np.asarray(chosen[:count], dtype=np.float64)
    radial = np.hypot(anchors[:, 0], anchors[:, 1])
    growth = np.minimum(radius_cm * 1.0 / np.maximum(radial, 1e-6), 1.12)
    anchors[:, 0] *= growth
    anchors[:, 1] *= growth
    return anchors


#: A far flower patch is a colour cue, not a lit blossom: at a low sun its shade side
#: turns mauve under the cool fill (34 % of its pixels at golden hour, #948 review). Lift
#: the petal colour so the cue stays blossom, capped below clipping.
FAR_FLOWER_GAIN: Final = 1.35
FAR_FLOWER_MAX: Final = 0.90


def far_flower_tint(colour: np.ndarray) -> np.ndarray:
    """The far flower cue's colour (#948): the petal colour lifted by up to ×1.35, with a
    HUE-PRESERVING scale so the peak channel reaches at most 0.9 linear. A per-channel
    clamp would push red toward magenta (the exact defect the lift is for) and wash the
    noon bloom toward white; one scale keeps the petal's hue."""
    tint = np.asarray(colour, dtype=np.float64)
    peak = float(tint.max())
    scale = min(FAR_FLOWER_GAIN, FAR_FLOWER_MAX / max(peak, 1e-6))
    return np.clip(tint * scale, 0.0, FAR_FLOWER_MAX)


def build_far_accents(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    rng: np.random.Generator,
    *,
    family: str,
    max_tris: int,
    anchor_points: np.ndarray | None = None,
) -> RawGeo:
    """A far crown's crop as a cloud of colour patches (#948): flowers or fruit beyond
    the distance where LOD2 draws their real geometry. Returns empty when the family does
    not apply or the budget cannot hold one triangle."""
    colour = _far_accent_colour(traits, family)
    if colour is None or max_tris < 1:
        return empty_geo()
    count = min(max_tris, 64)
    anchors = _far_marker_anchors(anchor_points, count, height_cm, radius_cm, rng)
    # A far flower leans its normal to the sky by about 30 degrees, so a low sun still
    # lights it (a flat vertical patch on the shade side read mauve at golden hour,
    # #948 review); a fruit keeps a nearly horizontal normal, like a round berry.
    tilt = 0.6 * radius_cm if family == FLOWER_PART else 0.08 * height_cm
    outward = normalize_vec(np.column_stack([
        anchors[:, 0], anchors[:, 1], np.full(count, tilt),
    ]))
    if family == FLOWER_PART:
        colour = far_flower_tint(colour)
    size = ((0.16 if family == FLOWER_PART else 0.10) * radius_cm
            * rng.uniform(0.80, 1.15, size=count))
    phase = rng.random(count)
    if family == FRUIT_PART and traits.sprite.name in ("tomato", "pepper"):
        phase = phase * FRUIT_PHASE_SPAN
    return far_patches_geo(anchors, outward, size, colour, phase,
                           double_sided=False)


def attach_accents(
    parts: tuple[MeshPart, ...],
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    allocation: ForgeAllocation | None = None,
    anchor_points: np.ndarray | None = None,
    root_points: np.ndarray | None = None,
) -> tuple[MeshPart, ...]:
    """Attach `PART_ACCENTS` to an already-fitted `(wood, foliage)` part tuple without altering them.

    ``allocation``: the canopy's immutable complete-unit plan from
    ``budget.plan_forge_allocation`` (#1232).  When absent (the other archetypes' existing
    path), each family is still planned in complete units against its remaining budget.

    ``anchor_points``: optional one-point-per-leaf crown anchors from
    ``foliage.leaf_anchor_points`` (#1236).  Mixed leaf templates have different vertex
    counts, so sampling raw foliage vertices would favour detailed leaves; a canopy
    builder passes its fitted, reference-crown-only anchors instead.

    ``root_points`` (#1233-1237): the fitted reference-crown leaf roots from the same
    canopy builder; near fruit hangs on these actual supports rather than leaf tips.
    """
    present = {p.name for p in parts} & SEASONAL_PARTS
    if lod == LOD2:
        # #948: no individual flowers or fruit this far; a few large patches carry the
        # crop's colour against the crown rather than losing it altogether.
        foliage_part = next((p for p in parts if p.name == PART_FOLIAGE), None)
        if anchor_points is not None:
            anchors = anchor_points if len(anchor_points) else None
        else:
            anchors = foliage_part.mesh.positions if foliage_part is not None else None
        if anchor_points is None and allocation is not None and anchors is not None:
            # Extra discretionary leaves are appended after the protected reference crown;
            # keep the far crop anchored on that reference cloud (#1232).
            baseline_vertices = getattr(allocation, "reference_leaf_vertex_count", 0)
            if baseline_vertices <= 0:
                baseline_vertices = allocation.reference_leaf_count * allocation.leaf_vertices
            if 0 < baseline_vertices < len(anchors):
                anchors = anchors[:baseline_vertices]
        if allocation is not None:
            far_entries = [
                entry for entry in allocation.accents
                if entry.kind.startswith("far_") and entry.family not in present
            ]
            if not far_entries:
                return parts
            rng = np.random.default_rng((int(seed) * 2654435761 + 0x5F3759DF) & 0xFFFFFFFFFFFFFFFF)
            added: list[MeshPart] = []
            for entry in far_entries:
                geo = build_far_accents(
                    traits, height_cm, radius_cm, rng, family=entry.family,
                    max_tris=entry.units, anchor_points=anchors,
                )
                if geo.triangle_count == 0:
                    continue
                geo = _clamp_accent_geo(geo, height_cm, radius_cm)
                added.append(MeshPart(
                    mesh=geo.to_mesh(), material_kind="vc", casts_shadow=True,
                    tinted=False, name=entry.family,
                ))
            return (*parts, *added)
        used_tris = sum(p.mesh.triangle_count for p in parts)
        remaining = triangle_budget_for_lod(lod) - used_tris
        if remaining < 1:
            return parts
        families = [family for family in (FRUIT_PART, FLOWER_PART)
                    if family not in present and _far_accent_colour(traits, family) is not None]
        if not families:
            return parts
        rng = np.random.default_rng((int(seed) * 2654435761 + 0x5F3759DF) & 0xFFFFFFFFFFFFFFFF)
        each = remaining // len(families)
        added = []
        for family in families:
            geo = build_far_accents(
                traits, height_cm, radius_cm, rng, family=family,
                max_tris=each, anchor_points=anchors,
            )
            if geo.triangle_count == 0:
                continue
            geo = _clamp_accent_geo(geo, height_cm, radius_cm)
            added.append(MeshPart(
                mesh=geo.to_mesh(), material_kind="vc", casts_shadow=True,
                tinted=False, name=family,
            ))
        return (*parts, *added)

    used_tris = sum(p.mesh.triangle_count for p in parts)
    remaining = triangle_budget_for_lod(lod) - used_tris
    if allocation is None and remaining < 24:
        return parts

    foliage_part = next((p for p in parts if p.name == PART_FOLIAGE), None)
    wood_part = next((p for p in parts if p.name == PART_WOOD), None)
    if anchor_points is not None:
        anchors = anchor_points if len(anchor_points) else None
    else:
        anchors = foliage_part.mesh.positions if foliage_part is not None else None
        if allocation is not None and anchors is not None:
            # Keep baseline seasonal placement independent of discretionary extra leaves:
            # the reference crown's vertices stay first in the fitted foliage buffer (#1232).
            baseline_vertices = getattr(allocation, "reference_leaf_vertex_count", 0)
            if baseline_vertices <= 0:
                baseline_vertices = allocation.reference_leaf_count * allocation.leaf_vertices
            if 0 < baseline_vertices < len(anchors):
                anchors = anchors[:baseline_vertices]

    basal_center: np.ndarray | None = None
    if wood_part is not None and wood_part.mesh.vertex_count > 0:
        wpos = wood_part.mesh.positions
        low_mask = wpos[:, 2] <= max(float(height_cm) * 0.15, 2.0)
        if np.any(low_mask):
            basal_center = wpos[low_mask].mean(axis=0).astype(np.float64)

    # #972: the plant's own wood and foliage, which its flowers are capped by
    plant_tris = sum(p.mesh.triangle_count for p in parts if p.name in (PART_WOOD, PART_FOLIAGE))
    added_near: list[MeshPart] = []
    for family in (TUBER_PART, FRUIT_PART, FLOWER_PART):
        if family in present:
            continue
        planned = None
        if allocation is not None:
            planned = tuple(
                entry for entry in allocation.accents if entry.family == family
            )
            if not planned:
                continue
        accent_geo = build_accents(
            traits, height_cm, radius_cm, seed, lod=lod,
            anchor_points=anchors, root_points=root_points, basal_center=basal_center,
            max_tris=allocation.budget if allocation is not None else remaining, family=family,
            wood=(wood_part.mesh.positions, wood_part.mesh.indices) if wood_part is not None else None,
            plant_tris=plant_tris,
            planned=planned,
        )
        if accent_geo.triangle_count == 0:
            continue
        if allocation is None:
            remaining -= accent_geo.triangle_count
        added_near.append(MeshPart(
            mesh=accent_geo.to_mesh(), material_kind="vc", casts_shadow=True,
            tinted=False, name=family,
        ))
    return (*parts, *added_near)



__all__ = [
    "ACCENT_FAMILIES",
    "AccentAllocation",
    "CLOUD_SHELL_SHARE",
    "CLUSTER_CM_PER_RECIPE_RADIUS",
    "CLUSTER_COVER",
    "CROWN_SHELL",
    "FLOWER_BUDGET_RESERVE",
    "FLOWER_BUDGET_SHARE",
    "FLOWER_CLOUD_BUDGET_SHARE",
    "FLOWER_ENLARGE_MAX",
    "FLOWER_PART",
    "FLOWER_SHARE_DEFAULT",
    "FLOWER_SHARE_OF_PLANT",
    "FLOWER_TRIANGLES_FLOOR",
    "FRUIT_PART",
    "ForgeAllocation",
    "PETALS_MAX_LOD0",
    "PETALS_MAX_LOD1",
    "SEASONAL_PARTS",
    "SMALL_FLOWER_WEDGE_CM",
    "TUBER_PART",
    "TWIG_TRIANGLES",
    "attach_accents",
    "blossom_count",
    "build_accents",
    "build_blossom_accents",
    "build_far_accents",
    "build_fruit_accents",
    "FRUIT_PHASE_SPAN",
    "build_pod_accents",
    "build_tuber_accents",
    "build_umbel_accents",
    "bulb_flower_facings",
    "bulb_flower_layout",
    "bulb_unit_geometry",
    "cluster_form",
    "cluster_triangles",
    "cluster_vertices",
    "crown_flower_anchors",
    "far_patches_geo",
    "far_flower_tint",
    "flower_accent_colour",
    "flower_lod_form",
    "flower_part",
    "flower_triangle_cap",
    "flower_triangles",
    "flower_vertices",
    "plan_accent_family",
    "sculpted_bulb_kind",
    "sculpted_bulb_units_geo",
    "wood_flower_anchors",
    "with_phase",
    "young_shoot_linear_rgba",
    "flowers_geo",
]

