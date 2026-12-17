"""Indexed triangle meshes for the 3D pipeline — plain numpy (Phase 17 L1.1).

A ``Mesh`` is what a builder returns and an engine sink uploads. Frame:
SCENE-frame AXES (x = East, y = North, z = up, centimetres) about the ITEM-LOCAL
origin — the record's ``Transform`` poses it, the engine adapter maps it to the
engine frame once (``frame.scene_to_engine_points``). A mesh therefore never
contains an item's scene position, which is what lets a move re-pose a Model
instead of rebuilding it.

Vertex attributes (the L0 spike's layout, ``ogp-3d-renderer`` §3):

=========  =======  ========  ==============================================
positions  float32  (n, 3)    centimetres
normals    float32  (n, 3)    unit length
colors     float32  (n, 4)    LINEAR RGBA (never sRGB — ``color.srgb_to_linear``)
uvs        float32  (n, 2)    builder-defined; a plant part's: ``UV_CONTRACT``
indices    uint32   (m, 3)    one row per triangle, counter-clockwise from outside
=========  =======  ========  ==============================================

Port map from the L0 spike's ``meshes.MeshData`` (deleted in L1.10; L1.6 / L1.7 port builders with a
rename): ``MeshData`` → ``Mesh``; ``uv`` → ``uvs``; flat ``indices`` (M,) →
``(m, 3)``, and ``Mesh.from_arrays`` accepts either; ``MeshData.concat`` →
``Mesh.merge``; ``meshes.translated(mesh, x, y, z)`` → ``mesh.translated(x, y,
z)``; ``meshes.normal_vs_winding`` → ``normal_vs_winding`` (same instrument);
``MeshData.empty`` / ``bounds`` / ``vertex_count`` / ``triangle_count`` keep
their names. New: ``validate()``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final

import numpy as np
from numpy.typing import ArrayLike, NDArray

from .materials import SURFACES

#: Material kinds a part can ask the sink for — the L0 spike's set (its scene file's,
#: frozen in ``tests/data/l0_spike_reference.json`` when L1.10 deleted the spike).
#: ``vc`` = plain vertex colour.
MATERIAL_KINDS: Final[frozenset[str]] = frozenset(
    {"vc", "roof", "foliage", "grass", "glass", "water"}
)
#: Kinds whose material takes the item's fill picture (#628 follow-up): ``vc`` as
#: its base colour map, ``water`` as the raised pool's own water (``uFill``).
FILL_TEXTURE_KINDS: Final[frozenset[str]] = frozenset({"vc", "roof", "water"})
#: Kinds shaded with bent (spherized) normals by design — exempt from the
#: "a flat face stores its winding normal" rule (``ogp-lush-cinematic`` §2).
BENT_NORMAL_KINDS: Final[frozenset[str]] = frozenset({"foliage", "grass"})

#: What a plant part's ``uvs`` carry, per part (``MeshPart.name``) or material kind - the
#: ONE statement of a contract that builders write and the shaders read (#971; before it
#: was held by comments in three files). ``(u, v)``. A file that writes or reads a plant
#: part's UV.y names ``UV_CONTRACT``.
#:
#: - leaves (``foliage``, a lawn's or bulb's blades ``grass``): ``u`` the sway weight, 0 at
#:   the ground and 1 at the plant's top; ``v`` the leaf's phase in [0, 1) - its flutter's
#:   phase (``qml/foliage.vert``, ``core.scene3d.wind``) AND the order the leaves go in as
#:   the season thins them (a leaf whose ``v`` is not below ``uLeafDensity`` collapses).
#: - ``flowers``: ``u`` 0; ``v`` the flower's BLOOM phase in [0, 1), one value for every
#:   vertex of one flower (petals, centre, twig, scape, cluster): while the plant's bloom
#:   is below 1 a flower whose ``v`` is not below it collapses, in every pass, its shadow
#:   too (``plant_forge.accents.with_phase``; ``qml/screen.vert``, ``qml/flower_door.vert``).
#: - ``fruits``: ``u`` 0; ``v`` the fruit's RIPENING phase, the same rule against the
#:   part's season opacity (#973).
#: - wood, built parts: unused by the plant shaders (wood does not flutter).
UV_CONTRACT: Final[dict[str, tuple[str, str]]] = {
    "foliage": ("sway weight: 0 at the ground, 1 at the top",
                "leaf phase in [0, 1): flutter phase, and the order leaves thin by uLeafDensity"),
    "grass": ("sway weight: 0 at the ground, 1 at the top",
              "blade phase in [0, 1): sway phase, and the order blades thin by uLeafDensity"),
    "flowers": ("0", "bloom phase in [0, 1): a flower collapses while the bloom is not above it"),
    "fruits": ("0", "ripening phase in [0, 1): a fruit collapses while ripening is not above it"),
}

#: A flat face's stored normal must agree with its winding normal to this dot.
FLAT_NORMAL_MIN_DOT: Final = 0.99
#: ``|normal| - 1`` may be at most this (float32 normalisation is ~1e-7).
UNIT_NORMAL_TOLERANCE: Final = 1e-3

_SPEC: Final[tuple[tuple[str, type, int], ...]] = (
    ("positions", np.float32, 3),
    ("normals", np.float32, 3),
    ("colors", np.float32, 4),
    ("uvs", np.float32, 2),
)


class MeshError(ValueError):
    """A mesh that must not reach the engine; the message names the defect."""


def _f32(values: ArrayLike, width: int) -> NDArray[np.float32]:
    # Always a private copy, and read-only FOR GOOD: its memory is an immutable ``bytes``
    # object, so ``setflags(write=True)`` is refused on the array and on its ``base``. A
    # read-only flag on a view of a writeable array (what this was) can be switched back on
    # by whoever holds the array — and a builder that shares arrays between meshes (the
    # plant builder's remembered shapes) would then hand out the damage with every later mesh.
    data = np.ascontiguousarray(values, dtype=np.float32).tobytes()
    return np.frombuffer(data, dtype=np.float32).reshape(-1, width)


def _u32(values: ArrayLike) -> NDArray[np.uint32]:
    data = np.ascontiguousarray(values, dtype=np.uint32).tobytes()   # as ``_f32``
    return np.frombuffer(data, dtype=np.uint32).reshape(-1, 3)


@dataclass(frozen=True, eq=False)
class Mesh:
    """Indexed triangle mesh in the item-local frame (module docstring)."""

    positions: NDArray[np.float32]
    normals: NDArray[np.float32]
    colors: NDArray[np.float32]
    uvs: NDArray[np.float32]
    indices: NDArray[np.uint32]

    @staticmethod
    def from_arrays(
        positions: ArrayLike, normals: ArrayLike, colors: ArrayLike, uvs: ArrayLike,
        indices: ArrayLike,
    ) -> Mesh:
        """Build a mesh from anything array-like: dtypes are coerced, attributes
        reshaped to (n, k), indices (flat or (m, 3)) to (m, 3), all read-only.
        Shapes that do not fit raise ``ValueError`` here, and so does a value that
        is not finite once it is float32 (``MeshError``) — 1e300 is a finite
        float64 and an infinite float32, and a sink that does not validate would
        hand it to the engine. Everything else about the content is judged by
        ``validate()``."""
        with np.errstate(over="ignore"):  # a float64 beyond float32 becomes inf — refused below
            mesh = Mesh(_f32(positions, 3), _f32(normals, 3), _f32(colors, 4), _f32(uvs, 2),
                        _u32(indices))
        return mesh.require_finite()

    def require_finite(self) -> Mesh:
        """``self``, or ``MeshError`` when a position, normal, colour or uv is not
        finite — what ``from_arrays`` and ``merge`` hold every mesh they hand out to."""
        for name, _dtype, _width in _SPEC:
            if not np.isfinite(getattr(self, name)).all():
                raise MeshError(
                    f"non-finite values in {name} once they are float32 (a NaN, an infinity, or "
                    "a number beyond 3.4e38): a mesh never holds one"
                )
        return self

    @staticmethod
    def empty() -> Mesh:
        return _EMPTY

    @staticmethod
    def merge(meshes: Sequence[Mesh]) -> Mesh:
        """Concatenate meshes into one (static batching); empty ones are skipped.
        What comes out is finite, whatever went in — also when ONE part goes in
        and comes out as it is (a mesh made by hand can hold what
        ``from_arrays`` refuses)."""
        parts = [m for m in meshes if m.vertex_count]
        if not parts:
            return _EMPTY
        if len(parts) == 1:
            return parts[0].require_finite()
        offsets = np.cumsum([0] + [m.vertex_count for m in parts[:-1]])
        return Mesh.from_arrays(
            np.concatenate([m.positions for m in parts]),
            np.concatenate([m.normals for m in parts]),
            np.concatenate([m.colors for m in parts]),
            np.concatenate([m.uvs for m in parts]),
            np.concatenate([m.indices.astype(np.int64) + int(o)
                            for m, o in zip(parts, offsets, strict=True)]),
        )

    @property
    def vertex_count(self) -> int:
        return int(len(self.positions))

    @property
    def triangle_count(self) -> int:
        return int(len(self.indices))

    def bounds(self) -> tuple[NDArray[np.float32], NDArray[np.float32]]:
        """``(min xyz, max xyz)`` of the vertices."""
        if not self.vertex_count:
            raise MeshError("an empty mesh has no bounds")
        return self.positions.min(axis=0), self.positions.max(axis=0)

    def translated(self, dx: float, dy: float, dz: float) -> Mesh:
        """A copy moved WITHIN the item-local frame (a part of an item — never the
        item's scene position: that is the record's transform)."""
        offset = np.array([dx, dy, dz], dtype=np.float32)
        return Mesh.from_arrays(self.positions + offset, self.normals, self.colors, self.uvs,
                                self.indices)

    def scaled(self, sx: float, sy: float, sz: float) -> Mesh:
        """A copy scaled about the item-local origin (#973): a forged mesh made at the
        cache's 2 % bucket is stretched to the exact height and spread. Normals take
        the inverse transpose (a non-uniform scale would otherwise tilt them); colours,
        uvs and indices are shared unchanged. The identity returns ``self``."""
        if (sx, sy, sz) == (1.0, 1.0, 1.0):
            return self
        positions = self.positions.astype(np.float64) * np.array([sx, sy, sz])
        normals = self.normals.astype(np.float64) / np.array([sx, sy, sz])
        normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
        data = np.ascontiguousarray(positions, dtype=np.float32).tobytes()
        nrm = np.ascontiguousarray(normals, dtype=np.float32).tobytes()
        return Mesh(
            np.frombuffer(data, dtype=np.float32).reshape(-1, 3),
            np.frombuffer(nrm, dtype=np.float32).reshape(-1, 3),
            self.colors, self.uvs, self.indices,
        ).require_finite()

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Mesh):
            return NotImplemented
        return self is other or all(
            np.array_equal(getattr(self, name), getattr(other, name))
            for name in ("positions", "normals", "colors", "uvs", "indices")
        )

    def validate(self, *, check_winding: bool = True) -> None:
        """Raise ``MeshError`` naming the first defect; return None for a sound mesh.

        Checked, in this order: dtypes; shapes (attributes (n, k) with one n,
        indices (m, 3)); finite values; index bounds; unit normals; and — unless
        ``check_winding`` is False (bent-normal foliage and grass) — that every
        FLAT face (three identical vertex normals) stores its winding normal to
        ``FLAT_NORMAL_MIN_DOT``: a face wound to look one way and lit from
        another is how L0 lit the wrong roof slope. Degenerate (zero-area)
        triangles have no winding normal and are skipped.
        """
        count = len(self.positions)
        for name, dtype, width in _SPEC:
            array = getattr(self, name)
            if array.dtype != dtype:
                raise MeshError(f"{name} must be {np.dtype(dtype).name}, got {array.dtype.name}")
            if array.shape != (count, width):
                raise MeshError(
                    f"{name} must have shape {(count, width)} (one row per vertex), got {array.shape}"
                )
        if self.indices.dtype != np.uint32:
            raise MeshError(f"indices must be uint32, got {self.indices.dtype.name}")
        if self.indices.ndim != 2 or self.indices.shape[1] != 3:
            raise MeshError(f"indices must have shape (m, 3), got {self.indices.shape}")
        for name, _dtype, _width in _SPEC:
            if not np.isfinite(getattr(self, name)).all():
                raise MeshError(f"non-finite values in {name}")
        if len(self.indices) and int(self.indices.max()) >= count:
            raise MeshError(f"index {int(self.indices.max())} out of bounds for {count} vertices")
        if count:
            lengths = np.linalg.norm(self.normals.astype(np.float64), axis=1)
            worst = int(np.abs(lengths - 1.0).argmax())
            if abs(float(lengths[worst]) - 1.0) > UNIT_NORMAL_TOLERANCE:
                raise MeshError(
                    f"normals must be unit length: vertex {worst} has length {float(lengths[worst])!r}"
                )
        if check_winding and len(self.indices):
            dots, flat = normal_vs_winding(self)
            if flat.any() and float(dots[flat].min()) < FLAT_NORMAL_MIN_DOT:
                worst = int(np.flatnonzero(flat)[dots[flat].argmin()])
                raise MeshError(
                    f"flat face (non-degenerate triangle {worst}) stores a normal that is not its "
                    f"winding normal: dot {float(dots[worst])!r} < {FLAT_NORMAL_MIN_DOT}"
                )


_EMPTY: Final = Mesh.from_arrays(
    np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 4)), np.zeros((0, 2)), np.zeros((0, 3))
)


def normal_vs_winding(mesh: Mesh) -> tuple[NDArray[np.float64], NDArray[np.bool_]]:
    """Per non-degenerate triangle: (stored normal · winding normal, is-flat mask).

    The flat-normal gate's instrument, ported from the spike. A triangle is
    *flat-shaded* when its three stored vertex normals are identical — how every
    flat builder emits faces; its stored normal must then equal the winding
    normal (dot ≥ 0.99). Smooth triangles (interpolated normals) report the dot
    of their mean normal.
    """
    tri = mesh.indices.reshape(-1, 3)
    p = mesh.positions.astype(np.float64)
    cross = np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]])
    area2 = np.linalg.norm(cross, axis=1)
    keep = area2 > 1e-6
    winding = cross[keep] / area2[keep, None]
    n = mesh.normals.astype(np.float64)[tri[keep]]  # (T, 3 vertices, 3)
    flat = np.abs(n - n[:, :1]).max(axis=(1, 2)) < 1e-6
    stored = n.mean(axis=1)
    stored /= np.maximum(np.linalg.norm(stored, axis=1, keepdims=True), 1e-12)
    return (stored * winding).sum(axis=1), flat


@dataclass(frozen=True)
class MeshPart:
    """One mesh of an item plus how the sink shows it.

    ``material_kind``: one of ``MATERIAL_KINDS``. ``casts_shadow``: False for
    glass, water and ground detail; whatever else is built casts (L4's owner
    pass). ``tinted``: the sink multiplies the vertex colours with the
    item's ``Material.tint_linear()`` — the builder leaves them neutral (white,
    or a shading weight), so a recolour reaches the engine as
    ``update_material`` and never rebuilds this mesh. ``name`` labels the part
    ("walls", "roof") for logs and tests.

    ``ground_detail`` (Phase 17 L4, ADR-065): the part is RELIEF on a surface the
    ground bake paints — the stones of a stepping-stone path, the kerb of a
    terrace, a lawn's blades, a pond's water. Such a part does not make its item a
    solid (``SceneSync.solid_ids``): the bake keeps painting the item's 2D picture
    under it. It is never picked (a click on a path or a lawn reaches the ground,
    as before L4) and casts no shadow — the plan gives a surface no height.

    ``fill_texture`` (#628 follow-up): the part shows the item's own FILL as the
    canvas paints it - its fill pattern textured by its fill colour, or that
    colour alone when the fill is SOLID. A ground surface given a height is no
    longer painted by the ground bake (it is a solid), so without this the owner
    saw a lawn turn into a flat green slab and a soil bed into a brown one. The
    sink supplies the picture from ``core.fill_patterns`` and never bakes it into
    the mesh, so a recolour or a pattern change is a material update. Not
    ``tinted`` (the picture already carries the colour) and only for the parts
    whose material takes a picture: ``"vc"`` and ``"roof"`` (``baseColorMap``), and ``"water"``
    (``uFill``: a raised pool keeps the plan's water, #627's manual pass; a ground
    pond's water is a ``ground_detail`` part that paints its own 1 cm water surface
    over the bake, #1273).

    ``surface`` (#803): what the part is MADE of — a key of
    ``core.scene3d.materials.SURFACES`` (its roughness, specular amount and detail
    picture). Empty: not decided here; the engine shows it as
    ``materials.DEFAULT_SURFACE`` (a plant's wood, a raised surface's sides).
    ``surface_runs``: a part made of SEVERAL surfaces — a trampoline's rubber mat,
    plastic pad and steel frame — lists them as (surface, triangle count), its
    triangles ordered run by run (``builders.common.with_surfaces`` reads them from
    the palette). The part stays ONE part for everything that reads parts (its name,
    shadow, pick, height); the engine draws one Model per run (``surface_pieces``),
    because a Model has one material. A part has a ``surface`` or ``surface_runs``,
    never both.
    """

    mesh: Mesh
    material_kind: str = "vc"
    casts_shadow: bool = True
    tinted: bool = False
    name: str = ""
    ground_detail: bool = False
    fill_texture: bool = False
    surface: str = ""
    surface_runs: tuple[tuple[str, int], ...] = ()

    def __post_init__(self) -> None:
        if self.material_kind not in MATERIAL_KINDS:
            raise ValueError(
                f"unknown material_kind {self.material_kind!r}; expected one of {sorted(MATERIAL_KINDS)}"
            )
        names = [self.surface] if self.surface else [name for name, _count in self.surface_runs]
        unknown = [name for name in names if name not in SURFACES]
        if unknown:
            raise ValueError(f"unknown surface {unknown[0]!r}; expected one of {sorted(SURFACES)}")
        if self.surface_runs:
            if self.surface:
                raise ValueError("a part names one surface or its surface runs, not both")
            counts = [count for _name, count in self.surface_runs]
            if min(counts) <= 0 or sum(counts) != self.mesh.triangle_count:
                raise ValueError(f"surface runs {counts} do not cover the part's "
                                 f"{self.mesh.triangle_count} triangles")
        if self.ground_detail and self.casts_shadow:
            raise ValueError(
                "a ground_detail part casts no shadow: it is relief on a surface the plan "
                "gives no height (pass casts_shadow=False)"
            )
        if self.fill_texture:
            if self.material_kind not in FILL_TEXTURE_KINDS:
                raise ValueError(f"a fill_texture part must be one of {sorted(FILL_TEXTURE_KINDS)}: "
                                 "only those materials take a picture")
            if self.tinted:
                raise ValueError("a fill_texture part is not tinted: its picture already carries "
                                 "the item's fill colour")
            # #1273: a ground pond's water is relief on the baked ground AND shows the
            # plan's water picture (it stands 1 cm over the paint it covers and is never
            # picked, like every ground_detail part); other kinds stand above the bake.
            if self.ground_detail and self.material_kind != "water":
                raise ValueError("a fill_texture part is not ground detail: it stands above the "
                                 "baked ground")

    def validate(self) -> None:
        """``Mesh.validate`` with the winding rule this part's kind is held to."""
        self.mesh.validate(check_winding=self.material_kind not in BENT_NORMAL_KINDS)


def triangles_subset(mesh: Mesh, first: int, count: int) -> Mesh:
    """Triangles ``first`` .. ``first + count`` of ``mesh`` with only the vertices they
    use, in their order (a vertex two runs share is copied into both)."""
    indices = mesh.indices[first:first + count]
    used, inverse = np.unique(indices, return_inverse=True)
    return Mesh.from_arrays(mesh.positions[used], mesh.normals[used], mesh.colors[used],
                            mesh.uvs[used], inverse.reshape(-1, 3).astype(np.uint32))


def surface_pieces(part: MeshPart) -> tuple[MeshPart, ...]:
    """What the engine draws of ``part``: the part itself, or — for a part of several
    surfaces — one part per surface run, each with its run's triangles, its surface and
    every other field of the part (#803). One material per Model."""
    if not part.surface_runs:
        return (part,)
    pieces: list[MeshPart] = []
    first = 0
    for name, count in part.surface_runs:
        pieces.append(replace(part, mesh=triangles_subset(part.mesh, first, count),
                              surface=name, surface_runs=()))
        first += count
    return tuple(pieces)
