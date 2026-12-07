"""The forged cactus (#1196): a ribbed barrel or column, never a leaf rosette.

The 2D ``cactus`` recipe is a rosette with ``barrel=True`` — a ribbed disc seen from
above. Until #1196 the forge read only the recipe's archetype letter, so eye level
showed a mound of broad leaves: a plant the plan called a cactus and 3D did not.
The barrel flag now selects this form (``traits3d`` gives it the archetype
``"cactus"``); the 2D sprite is unchanged.

One form covers the bundled cacti: a barrel for a plant about as wide as it is tall
(Golden Barrel), a column with side arms for a tall one (Prickly Pear, Saguaro).
Ribs come from the recipe's ``n_out``; pale areoles and spines sit on the crests.
Colours come only from the sprite's palette plus the 2D table's white for the
spines, and the builder makes no seasonal claim (no flower, no fruit).

Qt-free: numpy and the plant-forge helpers only.
"""

from __future__ import annotations

import math
from typing import Final, NamedTuple

import numpy as np

from ..plant_art import FLOWERS, recipe_for
from ..plant_art.traits3d import Traits3D
from ..scene3d.color import srgb_to_linear
from ..scene3d.mesh import MeshPart
from .assemble import fit_forged_parts
from .foliage import RawGeo, concat_geo, empty_geo, normalize_vec, palette_leaf_colors
from .lod import LOD0, LOD1, LOD2, validate_lod

#: The 2D ``n_out`` of a barrel recipe is its rib count (11); a mesh clamps it.
_MIN_RIBS: Final[int] = 8
_MAX_RIBS: Final[int] = 16

#: Crest-to-groove depth as a fraction of the body's radius (the difference is 2× this).
_RIB_DEPTH: Final[float] = 0.085

#: The body's profile: ``z`` as a share of the height, radius as a share of ``body_r``,
#: from the ground to the rim of the top cap. A barrel swells and closes over; a column
#: stays near its width to the shoulders.
_PROFILE_T: Final[tuple[float, ...]] = (0.0, 0.05, 0.14, 0.28, 0.45, 0.62, 0.78, 0.90, 0.955, 0.985)
_BARREL_R: Final[tuple[float, ...]] = (0.56, 0.72, 0.88, 0.98, 1.0, 0.99, 0.93, 0.82, 0.66, 0.44)
_COLUMN_R: Final[tuple[float, ...]] = (0.66, 0.80, 0.92, 0.99, 1.0, 1.0, 0.99, 0.94, 0.82, 0.52)

#: Ring z-fractions and circumference segments per rib, per LOD. The form stays the
#: same; a distant cactus loses rings, segments and every spine, never its ribs.
_RINGS: Final[dict[int, tuple[float, ...]]] = {
    LOD0: _PROFILE_T,
    LOD1: (0.0, 0.05, 0.28, 0.62, 0.90, 0.985),
    LOD2: (0.0, 0.14, 0.45, 0.78, 0.985),
}
_SEGMENTS_PER_RIB: Final[dict[int, int]] = {LOD0: 4, LOD1: 3, LOD2: 2}
_ARM_SEGMENTS_PER_RIB: Final[dict[int, int]] = {LOD0: 2, LOD1: 2, LOD2: 1}
_ARM_RINGS: Final[dict[int, tuple[float, ...]]] = {
    LOD0: (0.0, 0.12, 0.30, 0.50, 0.70, 0.86, 0.955, 0.985),
    LOD1: (0.0, 0.20, 0.45, 0.70, 0.90, 0.985),
    LOD2: (0.0, 0.35, 0.70, 0.985),
}

#: Spikes per areole and the areole rings that carry them, per LOD.
_SPIKES_PER_AREOLES: Final[dict[int, int]] = {LOD0: 3, LOD1: 2, LOD2: 0}
_BODY_AREOLES_RINGS: Final[dict[int, tuple[int, ...]]] = {LOD0: (2, 4, 6, 8, -1), LOD1: (2, 4, -1)}
_ARM_AREOLES_RINGS: Final[dict[int, tuple[int, ...]]] = {LOD0: (2, 5, -1), LOD1: (2, -1)}

#: Spine colour: the 2D tables' white (``FLOWERS["white"][0]``, the neutral the birch
#: bark shares), shaded. It makes no flower claim — a spine is structure.
_SPINE_RGB: Final[np.ndarray] = srgb_to_linear(FLOWERS["white"][0])


class CactusArm(NamedTuple):
    """One side lobe or basal pup in the plant's own frame (cm, radians)."""

    z_cm: float
    azimuth: float
    tilt: float
    length_cm: float
    radius_cm: float


class CactusForm(NamedTuple):
    """What one cactus is made of: a body and the arms that read at eye level."""

    tall: bool
    body_radius_cm: float
    arms: tuple[CactusArm, ...]


def plan_cactus(height_cm: float, radius_cm: float, rng: np.random.Generator) -> CactusForm:
    """The art intent, before any vertex: a barrel is armless, a column carries arms.

    The plan's spread is a canopy diameter, not a trunk: a tall cactus' body is a
    share of it and its arms reach toward the circle, so a Saguaro is a slender
    column rather than a 15 m barrel. The form splits at height <= 2.1 x radius
    (1.05 x the spread); a barrel gets at most one basal pup at its foot.

    Side arms come in OPPOSITE pairs of equal reach. The forge's fit scales the
    bounding box to the canopy diameter and then holds every foliage vertex inside
    ``REACH_MAX``; a lone arm makes the box lopsided, so the fit would pull its tip
    back and shrink the plant by several percent. A pair reaches the same radius on
    both sides, which is exactly what the box and the plan's circle describe — the
    same reason a saguaro with an arm on each side is the iconic form.
    """
    ratio = float(height_cm) / max(float(radius_cm), 1e-6)
    if ratio <= 2.1:
        body_radius = radius_cm * 0.92
        barrel = True
        pairs = 0
    elif ratio <= 4.8:
        body_radius = radius_cm * 0.72
        barrel = False
        pairs = 1
    else:
        body_radius = radius_cm * 0.50
        barrel = False
        pairs = int(rng.integers(1, 3))
    arms: list[CactusArm] = []

    if barrel:
        if ratio <= 1.4 and int(rng.integers(0, 2)):
            tilt = math.radians(55.0 + 10.0 * float(rng.uniform(0.0, 1.0)))
            length = height_cm * (0.14 + 0.04 * float(rng.uniform(0.0, 1.0)))
            arm_radius = body_radius * (0.22 + 0.05 * float(rng.uniform(0.0, 1.0)))
            # A conservative bound on the pup's lowest point when tilted: the widest
            # ring's lower side can reach (1 + _RIB_DEPTH) x arm radius below the
            # base (that ring itself sits above the base, so the real lowest is
            # higher). Keep the whole pup clear of the ground: the shared fit lifts
            # the WHOLE plant to its lowest vertex, so a pup below z = 0 would leave
            # the main barrel standing in the air.
            z_cm = height_cm * 0.05
            lowest = z_cm - (1.0 + _RIB_DEPTH) * arm_radius * math.sin(tilt)
            z_cm += max(0.0, 1.0 - lowest)
            arms.append(CactusArm(
                z_cm, float(rng.uniform(0.0, 2.0 * math.pi)), tilt, length, arm_radius,
            ))
    else:
        for pair in range(pairs):
            azimuth = 0.0 if pair == 0 else math.pi / 2.0
            tilt = math.radians(38.0 + 10.0 * float(rng.uniform(0.0, 1.0)))
            first = height_cm * (0.32 + 0.20 * float(rng.uniform(0.0, 1.0)))
            second = first + height_cm * (0.06 + 0.10 * float(rng.uniform(0.0, 1.0))) * (
                1.0 if float(rng.uniform(0.0, 1.0)) < 0.5 else -1.0
            )
            second = min(max(second, height_cm * 0.28), height_cm * 0.62)
            if body_radius >= radius_cm * 0.60:
                tilt = math.radians(42.0 + 10.0 * float(rng.uniform(0.0, 1.0)))
                length = min(0.38 * height_cm, 2.0 * radius_cm)
                arm_radius = body_radius * (0.34 + 0.04 * float(rng.uniform(0.0, 1.0)))
            else:
                length = min(0.28 * height_cm, 1.2 * radius_cm)
                arm_radius = body_radius * (0.42 + 0.04 * float(rng.uniform(0.0, 1.0)))
            # Never let a side arm become the plant's top: the body owns it.
            length = min(
                length,
                max((0.88 * height_cm - max(first, second)) / max(math.cos(tilt), 1e-3), 0.0),
            )
            arms.append(CactusArm(first, azimuth, tilt, length, arm_radius))
            arms.append(CactusArm(second, azimuth + math.pi, tilt, length, arm_radius))
    return CactusForm(not barrel, body_radius, tuple(arms))


def _body_radius_at(height_frac: float, body_radius_cm: float, tall: bool) -> float:
    radii = _COLUMN_R if tall else _BARREL_R
    return body_radius_cm * float(np.interp(height_frac, _PROFILE_T, radii))


def _ribbed(
    traits: Traits3D,
    *,
    height_cm: float,
    radius_cm: float,
    tall: bool,
    ribs: int,
    segments_per_rib: int,
    ring_fracs: tuple[float, ...],
    rng: np.random.Generator,
    areole_rings: tuple[int, ...],
) -> tuple[RawGeo, np.ndarray, np.ndarray]:
    """One closed ribbed body; returns it with its areole points and normals.

    The body is a lathe of the profile with a ``cos(ribs · θ)`` radial modulation;
    the modulation's crests are the mesh's own columns, so an areole sits exactly on
    a rib. Caps are fans; the top rim is a ring of areoles too — the cactus' crown.
    """
    theta0 = float(rng.uniform(0.0, 2.0 * math.pi))
    segments = ribs * segments_per_rib
    theta = theta0 + np.arange(segments) * (2.0 * math.pi / segments)
    modulation = 1.0 + _RIB_DEPTH * np.cos(ribs * (theta - theta0))

    radii = np.interp(np.asarray(ring_fracs), _PROFILE_T, _COLUMN_R if tall else _BARREL_R)
    ring_r = radius_cm * radii[:, None] * modulation[None, :]          # (K, S)
    z = height_cm * np.asarray(ring_fracs)[:, None]

    cos_t, sin_t = np.cos(theta)[None, :], np.sin(theta)[None, :]
    pos = np.stack(
        [ring_r * cos_t, ring_r * sin_t, np.broadcast_to(z, ring_r.shape)], axis=-1
    ).astype(np.float64)                                              # (K, S, 3)

    # Normals from the grid's central differences; a rib crest's normal is radial.
    d_theta = np.roll(pos, -1, axis=1) - np.roll(pos, 1, axis=1)
    d_z = np.empty_like(pos)
    d_z[1:-1] = pos[2:] - pos[:-2]
    d_z[0] = pos[1] - pos[0]
    d_z[-1] = pos[-1] - pos[-2]
    nrm = np.cross(d_theta, d_z)
    outward = nrm[..., 0] * pos[..., 0] + nrm[..., 1] * pos[..., 1]
    nrm[outward < 0.0] *= -1.0
    nrm = normalize_vec(nrm)

    # Colours: the sprite's palette from dark at the foot to light at the crown, with
    # the grooves a shade darker than the crests (the geometry alone is subtle at 4 m).
    height_frac = 0.55 * np.clip(
        pos[..., 2] / max(height_cm, 1e-6), 0.0, 1.0
    ).reshape(-1)
    rib_frac = (0.5 + 0.5 * np.cos(ribs * (theta - theta0)))[None, :].repeat(len(ring_fracs), axis=0)
    colours = palette_leaf_colors(traits.palette, traits.sprite, height_frac, rib_frac.reshape(-1), rng)
    # A cactus stays dark between its ribs: the crest catches the light, the groove
    # does not. Without this a large smooth body reads as a pale balloon.
    colours[:, :3] *= (0.74 + 0.22 * rib_frac.reshape(-1))[:, None]
    colours[:, :3] = np.clip(colours[:, :3], 0.0, 1.0)

    # The wall: two triangles per quad, wound outward.
    k = np.arange(len(ring_fracs) - 1)[:, None]
    j = np.arange(segments)[None, :]
    nxt = (j + 1) % segments
    a, b = k * segments + j, k * segments + nxt
    c, d = (k + 1) * segments + nxt, (k + 1) * segments + j
    wall = np.concatenate(
        [np.stack([a, b, c], axis=-1).reshape(-1, 3), np.stack([a, c, d], axis=-1).reshape(-1, 3)]
    ).astype(np.uint32)

    # Caps: duplicated rims so each keeps its own normal; the top is the crown.
    rim_top = pos[-1].astype(np.float32)
    rim_n_top = nrm[-1].astype(np.float32)
    apex = np.array([0.0, 0.0, float(height_cm)], dtype=np.float32)[None, :]
    top_cap = _cap(rim_top, rim_n_top, apex, np.array([0.0, 0.0, 1.0], dtype=np.float32),
                   colours.reshape(len(ring_fracs), segments, 4)[-1], up=True)
    rim_bottom = pos[0].astype(np.float32)
    rim_n_bottom = nrm[0].astype(np.float32)
    base = np.array([0.0, 0.0, 0.0], dtype=np.float32)[None, :]
    bottom_cap = _cap(rim_bottom, rim_n_bottom, base, np.array([0.0, 0.0, -1.0], dtype=np.float32),
                      colours.reshape(len(ring_fracs), segments, 4)[0], up=False)

    geo = RawGeo(
        pos=np.concatenate([pos.reshape(-1, 3), top_cap.pos, bottom_cap.pos]).astype(np.float32),
        nrm=np.concatenate([nrm.reshape(-1, 3), top_cap.nrm, bottom_cap.nrm]).astype(np.float32),
        col=np.concatenate([colours.astype(np.float32), top_cap.col, bottom_cap.col]),
        uv=np.zeros((len(pos.reshape(-1, 3)) + top_cap.vertex_count + bottom_cap.vertex_count, 2),
                    dtype=np.float32),
        tri=np.concatenate([
            wall,
            top_cap.tri + len(pos.reshape(-1, 3)),
            bottom_cap.tri + len(pos.reshape(-1, 3)) + top_cap.vertex_count,
        ]).astype(np.uint32),
    )

    crest = (np.arange(ribs) * segments_per_rib) % segments
    points: list[np.ndarray] = []
    normals: list[np.ndarray] = []
    for index in areole_rings:
        ring = index % len(ring_fracs)
        points.append(pos[ring, crest])
        normals.append(nrm[ring, crest])
    if not points:
        return geo, np.zeros((0, 3), dtype=np.float64), np.zeros((0, 3), dtype=np.float64)
    return geo, np.concatenate(points, axis=0), np.concatenate(normals, axis=0)


def _cap(
    rim: np.ndarray,
    rim_normals: np.ndarray,
    centre: np.ndarray,
    centre_normal: np.ndarray,
    rim_colours: np.ndarray,
    *,
    up: bool,
) -> RawGeo:
    """A triangle fan closing a lathe: ``rim`` S positions around ``centre``."""
    segments = len(rim)
    apex = np.broadcast_to(centre, (1, 3))
    pos = np.concatenate([rim, apex], axis=0).astype(np.float32)
    nrm = np.concatenate(
        [rim_normals * 0.65 + centre_normal[None, :] * 0.35,
         centre_normal[None, :]], axis=0
    )
    nrm = normalize_vec(nrm).astype(np.float32)
    col = np.concatenate([rim_colours, rim_colours[:1]], axis=0).astype(np.float32)
    index = np.arange(segments, dtype=np.uint32)
    nxt = (index + 1) % segments
    apex_index = np.full(segments, segments, dtype=np.uint32)
    if up:
        tri = np.stack([index, nxt, apex_index], axis=1)
    else:
        tri = np.stack([nxt, index, apex_index], axis=1)
    return RawGeo(pos=pos, nrm=nrm, col=col, uv=np.zeros((len(pos), 2), dtype=np.float32), tri=tri)


def _areole_dots(
    points: np.ndarray,
    normals: np.ndarray,
    *,
    radius_cm: float,
    colour: np.ndarray,
) -> RawGeo:
    """Pale discs on the surface, one per areole: the rib's dotted line at a distance."""
    if len(points) == 0 or radius_cm <= 0.0:
        return empty_geo()
    centre = np.asarray(points, dtype=np.float64)
    n = normalize_vec(np.asarray(normals, dtype=np.float64))
    up = np.array([0.0, 0.0, 1.0])
    tangent = np.cross(n, up[None, :])
    weak = np.linalg.norm(tangent, axis=1) < 1e-4
    tangent[weak] = np.cross(n[weak], np.array([1.0, 0.0, 0.0]))
    tangent = normalize_vec(tangent)
    bitangent = normalize_vec(np.cross(n, tangent))
    lift = n * (0.4 * radius_cm)
    v0 = centre + lift + tangent * radius_cm
    v1 = centre + lift + bitangent * radius_cm
    v2 = centre + lift - tangent * radius_cm
    v3 = centre + lift - bitangent * radius_cm
    # Each areole's four corners stay together: the triangle indices below count
    # 4 vertices per areole, so concatenating corner-major would draw webs between
    # neighbouring areoles instead of four small diamonds.
    pos = np.stack([v0, v1, v2, v3], axis=1).reshape(-1, 3).astype(np.float32)
    nrm = np.repeat(n.astype(np.float32), 4, axis=0)
    col = np.broadcast_to(np.asarray(colour, dtype=np.float32)[None, :], (4 * len(centre), 4)).copy()
    count = len(centre)
    index = np.arange(count, dtype=np.uint32) * 4
    tri = np.concatenate([
        np.stack([index, index + 1, index + 2], axis=1),
        np.stack([index, index + 2, index + 3], axis=1),
    ]).astype(np.uint32)
    return RawGeo(pos=pos, nrm=nrm, col=col, uv=np.zeros((len(pos), 2), dtype=np.float32), tri=tri)


def _spines(
    points: np.ndarray,
    normals: np.ndarray,
    *,
    length_cm: float,
    per_areole: int,
    rng: np.random.Generator,
) -> RawGeo:
    """Splayed spine triangles: pale needles on every areole.

    The foliage material renders both faces, so one triangle per needle is visible
    from either side; three of them splay a third of a turn apart, which reads as a
    star from any side. (The ``vc`` material would cull a lone triangle; this is not
    that material.)
    """
    if per_areole <= 0 or len(points) == 0:
        return empty_geo()
    points = np.asarray(points, dtype=np.float64)
    normals = normalize_vec(np.asarray(normals, dtype=np.float64))
    radial = np.stack([normals[:, 0], normals[:, 1], np.zeros(len(normals))], axis=1)
    degenerate = np.linalg.norm(radial, axis=1) < 1e-6
    radial[degenerate] = np.array([1.0, 0.0, 0.0])
    tangent = normalize_vec(np.cross(normals, radial))
    bitangent = normalize_vec(np.cross(normals, tangent))

    count = len(points) * per_areole
    base = np.repeat(points, per_areole, axis=0)
    outward = np.repeat(normals, per_areole, axis=0)
    t1 = np.repeat(tangent, per_areole, axis=0)
    t2 = np.repeat(bitangent, per_areole, axis=0)
    angles = (np.arange(per_areole)[None, :] * (2.0 * math.pi / per_areole)
              + rng.uniform(-0.35, 0.35, size=(len(points), per_areole))).reshape(-1)
    # Splay: mostly along the areole's normal, a third of the way around it, tilted up.
    direction = normalize_vec(
        outward * 0.86
        + (t1 * np.cos(angles)[:, None] + t2 * np.sin(angles)[:, None]) * 0.52
        + np.array([0.0, 0.0, 0.16])
    )
    length = length_cm * rng.uniform(0.72, 1.18, size=count)[:, None]
    width = length * 0.09
    side = normalize_vec(t1 - direction * (t1 * direction).sum(axis=1, keepdims=True))
    weak = np.linalg.norm(side, axis=1) < 1e-6
    side[weak] = normalize_vec(t2[weak] - direction[weak] * (t2[weak] * direction[weak]).sum(axis=1)[:, None])

    v0 = base + side * (width * 0.5)
    v1 = base - side * (width * 0.5)
    v2 = base + direction * length
    face = normalize_vec(np.cross(v1 - v0, v2 - v0))
    flip = (face * direction).sum(axis=1) < 0.0
    if np.any(flip):
        v0[flip], v1[flip] = v1[flip], v0[flip]
        face[flip] *= -1.0

    # ONE triangle per spine: the foliage material renders both faces. A second,
    # opposite-wound copy would be the same pixels at rest but the wind's flutter runs
    # along the vertex normal, so the two copies would move apart in animation.
    front = np.stack([v0, v1, v2], axis=1).reshape(-1, 3)
    pos = front.astype(np.float32)
    nrm = np.repeat(face.astype(np.float32), 3, axis=0)
    spine_colour = np.concatenate([
        _SPINE_RGB * rng.uniform(0.82, 1.0, size=(count, 1)),
        np.ones((count, 1)),
    ], axis=1).astype(np.float32)
    col = np.repeat(spine_colour, 3, axis=0)
    tri = np.arange(count * 3, dtype=np.uint32).reshape(-1, 3)
    return RawGeo(pos=pos, nrm=nrm.astype(np.float32), col=col,
                  uv=np.zeros((len(pos), 2), dtype=np.float32), tri=tri)


def _place(
    geo: RawGeo,
    points: np.ndarray,
    normals: np.ndarray,
    base: np.ndarray,
    azimuth: float,
    tilt: float,
) -> tuple[RawGeo, np.ndarray, np.ndarray]:
    """Map a local +z body onto an arm at ``base`` leaning by ``tilt`` toward ``azimuth``."""
    direction = np.array([math.cos(azimuth) * math.sin(tilt),
                          math.sin(azimuth) * math.sin(tilt),
                          math.cos(tilt)], dtype=np.float64)
    tangent = np.array([-math.sin(azimuth), math.cos(azimuth), 0.0], dtype=np.float64)
    bitangent = np.cross(direction, tangent)

    def rotated(vectors: np.ndarray) -> np.ndarray:
        v = np.asarray(vectors, dtype=np.float64)
        return (v[:, 0:1] * tangent[None, :]
                + v[:, 1:2] * bitangent[None, :]
                + v[:, 2:3] * direction[None, :])

    pos = rotated(geo.pos) + base[None, :]
    nrm = rotated(geo.nrm)
    return (
        RawGeo(pos=pos.astype(np.float32), nrm=normalize_vec(nrm).astype(np.float32),
               col=geo.col.copy(), uv=geo.uv.copy(), tri=geo.tri.copy()),
        rotated(points) + base[None, :],
        normalize_vec(rotated(normals)),
    )


def build_forged_cactus(
    traits: Traits3D,
    height_cm: float,
    radius_cm: float,
    seed: int,
    *,
    lod: int = LOD0,
    accents: RawGeo | None = None,
) -> tuple[MeshPart, ...]:
    """Forge the ``"cactus"`` form: a ribbed body, optional arms, pale areoles."""
    validate_lod(lod)
    mixed = ((int(seed) * 2654435761) ^ 0x1196CA27) & 0xFFFFFFFFFFFFFFFF
    rng = np.random.default_rng(mixed)
    form = plan_cactus(height_cm, radius_cm, rng)
    ribs = int(np.clip(int(recipe_for(traits.sprite).get("n_out", 11)), _MIN_RIBS, _MAX_RIBS))

    body, points, normals = _ribbed(
        traits,
        height_cm=height_cm,
        radius_cm=form.body_radius_cm,
        tall=form.tall,
        ribs=ribs,
        segments_per_rib=_SEGMENTS_PER_RIB[lod],
        ring_fracs=_RINGS[lod],
        rng=rng,
        areole_rings=tuple(
            index % len(_RINGS[lod]) for index in _BODY_AREOLES_RINGS.get(lod, ())
        ),
    )

    pieces = [body]
    all_points = [points]
    all_normals = [normals]
    for arm in form.arms:
        if arm.length_cm <= 1e-3 or arm.radius_cm <= 1e-3:
            continue
        local, arm_points, arm_normals = _ribbed(
            traits,
            height_cm=arm.length_cm,
            radius_cm=arm.radius_cm,
            tall=False,
            ribs=ribs,
            segments_per_rib=_ARM_SEGMENTS_PER_RIB[lod],
            ring_fracs=_ARM_RINGS[lod],
            rng=rng,
            areole_rings=tuple(
                index % len(_ARM_RINGS[lod]) for index in _ARM_AREOLES_RINGS.get(lod, ())
            ),
        )
        radial = _body_radius_at(arm.z_cm / max(height_cm, 1e-6), form.body_radius_cm, form.tall)
        # The base sits well inside the body: its dark bottom cap must never show at
        # the crease where the arm leaves the trunk.
        base = np.array([math.cos(arm.azimuth) * radial * 0.35,
                         math.sin(arm.azimuth) * radial * 0.35,
                         arm.z_cm], dtype=np.float64)
        placed, placed_points, placed_normals = _place(
            local, arm_points, arm_normals, base, arm.azimuth, arm.tilt
        )
        pieces.append(placed)
        all_points.append(placed_points)
        all_normals.append(placed_normals)

    # Arms are children of the plant's frame; the fit centres and scales them with it.
    geo = concat_geo(pieces) if len(pieces) > 1 else pieces[0]
    areoles = np.concatenate(all_points, axis=0)
    areole_normals = np.concatenate(all_normals, axis=0)
    skirt = max(min(height_cm, 2.0 * radius_cm), 1.0)
    grow = 1.0 if lod == LOD0 else 1.3
    dots = _areole_dots(
        areoles,
        areole_normals,
        radius_cm=max(skirt * 0.013, 0.8) * grow if lod != LOD2 else 0.0,
        colour=np.append(_SPINE_RGB * 0.80, 1.0),
    )
    spine_geo = _spines(
        areoles,
        areole_normals,
        length_cm=max(skirt * 0.032, 1.2) * grow,
        per_areole=_SPIKES_PER_AREOLES[lod],
        rng=rng,
    )
    accent_geo = accents if accents is not None else empty_geo()
    foliage = concat_geo([geo, dots, spine_geo])
    # Never hand the shared fit a vertex below the ground: it lifts the WHOLE plant
    # to its lowest one, which would leave the barrel's base in the air (review 4).
    # A pup's or arm's buried sole is clipped here, where it is invisible anyway.
    foliage.pos[:, 2] = np.maximum(foliage.pos[:, 2], 0.0)
    return fit_forged_parts(empty_geo(), foliage, accent_geo, height_cm, radius_cm)


__all__ = ["CactusArm", "CactusForm", "build_forged_cactus", "plan_cactus"]
