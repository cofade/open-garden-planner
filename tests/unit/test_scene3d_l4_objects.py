"""The L4 object builders (Phase 17 L4.3 / L4.4, #388) — Qt-free.

Issue #388's truth gate for every builder: "decoration ≤ footprint + 10 cm; top =
resolved height". Held here over a matrix of sizes and heights for all 24 kinds of
``OBJECT_KINDS`` (``verify_builder`` with a 10 cm plan margin, the top to 1 %),
plus what the gate does not see: each object stands the way its 2D sprite is
drawn (the sprite's top edge is the item's local +y), every kind has a default height
it is built at and casts with (owner, L4's second manual pass), glass and water cast
none, every colour is a 2D table's, and a footprint kilometres wide still makes a
bounded mesh.
"""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pytest

from open_garden_planner.core.object_height import DEFAULT_HEIGHTS_CM
from open_garden_planner.core.scene3d import (
    BuilderContractError,
    Record,
    prism_mesh,
    verify_builder,
)
from open_garden_planner.core.scene3d.builders import (
    OBJECT_KINDS,
    OBJECT_TRIANGLE_BUDGET,
    furniture,
    lights,
    palette,
    play,
    production_registry,
    structures,
    triangle_budget,
    utility,
)
from open_garden_planner.core.scene3d.builders.common import BuiltBuilder
from open_garden_planner.core.scene3d.builders.kit import MAX_REPEATS, object_box
from open_garden_planner.core.scene3d.color import srgb8_to_linear
from tests.unit.scene3d_builder_cases import (
    BENT_PATH,
    CLOSED_PATH,
    STRAIGHT_PATH,
    circle_record,
    line_record,
    polygon_record,
    rectangle,
    turned,
)

REGISTRY = production_registry()

#: The kinds drawn with the circle tool (their footprint is a circle).
ROUND: dict[str, list[float]] = {
    "TABLE_ROUND": [50.0, 30.0, 80.0], "PARASOL": [150.0, 60.0, 220.0], "BBQ_GRILL": [40.0, 25.0, 60.0],
    "FIRE_PIT": [50.0, 30.0, 90.0], "PLANTER_POT": [25.0, 12.0, 50.0], "TRAMPOLINE": [150.0, 90.0, 220.0],
    "RAIN_BARREL": [30.0, 20.0, 45.0], "WATER_TAP": [10.0, 6.0, 15.0], "BIRD_BATH": [25.0, 15.0, 40.0],
    "GARDEN_LIGHT": [20.0, 12.0, 35.0],                                  # L5.4 (#389)
}
#: The rectangle kinds, each with its sprite's own size first.
BOXED: dict[str, list[tuple[float, float]]] = {
    "TABLE_RECTANGULAR": [(150, 100), (60, 60), (300, 90)], "CHAIR": [(50, 50), (40, 60), (80, 80)],
    "BENCH": [(180, 60), (120, 45), (300, 70)], "LOUNGER": [(70, 190), (60, 160), (90, 220)],
    "PICNIC_TABLE": [(180, 150), (120, 120), (240, 180)], "SANDBOX": [(150, 150), (100, 80), (300, 200)],
    "HOT_TUB": [(220, 220), (180, 200), (300, 240)], "SWING": [(200, 150), (150, 120), (300, 200)],
    "HAMMOCK": [(300, 120), (250, 100), (400, 150)], "COMPOST_BIN": [(100, 100), (80, 120), (300, 100)],
    "COLD_FRAME": [(120, 60), (100, 80), (200, 100)], "WHEELBARROW": [(60, 140), (50, 120), (80, 160)],
    "PERGOLA": [(300, 300), (400, 250), (150, 150)], "TRELLIS": [(200, 20), (30, 200), (300, 60)],
    "GREENHOUSE": [(300, 200), (200, 300), (500, 300)],
}
#: The kinds drawn with the line tool: a string of lights (L5.4, #389 — a line since the
#: owner's manual test). Their record is a polyline's: the centre line in ``path``.
LINES: dict[str, list[tuple[tuple[float, float], ...]]] = {
    "STRING_LIGHTS": [STRAIGHT_PATH, BENT_PATH, CLOSED_PATH],
}
HEIGHTS: list[float | None] = [None, 30.0, 75.0, 250.0]


def record_of(kind: str, size: object, height: float | None, *, angle: float = 0.0) -> Record:
    """A record of ``kind``; ``height`` None is a hand-made record without one, which
    the builder builds at the kind's default (the snapshot always writes the height)."""
    if kind in ROUND:
        return circle_record(kind, float(size), height)  # type: ignore[arg-type]
    if kind in LINES:
        return line_record(kind, size, height, width=12.0)  # type: ignore[arg-type]
    w, d = size  # type: ignore[misc]
    return polygon_record(kind, turned(rectangle(w, d), angle) if angle else rectangle(w, d), height,
                          shape="rectangle")


def matrix() -> list[tuple[str, object, float | None]]:
    cases = []
    for kind, sizes in {**ROUND, **BOXED, **LINES}.items():
        for size in sizes:
            for height in HEIGHTS:
                cases.append((kind, size, height))
    return cases


def test_the_matrix_is_every_object_kind() -> None:
    assert set(ROUND) | set(BOXED) | set(LINES) == OBJECT_KINDS
    assert len(OBJECT_KINDS) == 26   # L4's 24 and the garden lights of L5.4 (#389)
    assert (set(furniture.KINDS) | set(play.KINDS) | set(utility.KINDS) | set(structures.KINDS)
            | set(lights.KINDS)) == OBJECT_KINDS


@pytest.mark.parametrize("kind", sorted(OBJECT_KINDS))
@pytest.mark.parametrize("size_cm", [0.1, 0.5, 1.0, 2.0, 3.0])
@pytest.mark.parametrize("height_cm", [0.5, 1.0, 75.0])
def test_tiny_objects_keep_valid_normals_and_their_actual_height(kind, size_cm, height_cm) -> None:
    """#607: a tiny footprint must never turn a lathe's faces inside out."""
    size: object = (size_cm / 2.0 if kind in ROUND
                    else ((0.0, 0.0), (size_cm, 0.0)) if kind in LINES else (size_cm, size_cm))
    record = record_of(kind, size, height_cm)
    parts = verify_builder(REGISTRY.builder_for(kind), record, plan_margin_cm=10.0)
    assert parts
    assert max(float(part.mesh.positions[:, 2].max()) for part in parts) == pytest.approx(height_cm)


@pytest.mark.parametrize(("kind", "size", "height"), matrix(),
                         ids=lambda v: str(v) if not isinstance(v, tuple) else "x".join(map(str, v)))
def test_the_truth_gate_of_issue_388(kind: str, size: object, height: float | None) -> None:
    """Deterministic, geometry-only, valid meshes, the top at the resolved (or
    default) height to 1 %, nothing more than 10 cm beyond the footprint, built
    TO the height (no fit), within the object budget, and something built."""
    record = record_of(kind, size, height)
    builder = REGISTRY.builder_for(kind)
    assert isinstance(builder, BuiltBuilder)
    parts = verify_builder(builder, record, plan_margin_cm=10.0)
    assert parts, "every object kind is built at every size"
    assert builder.fit_scale(record) == pytest.approx(1.0, abs=1e-6)
    top = max(float(part.mesh.positions[:, 2].max()) for part in parts)
    assert top == pytest.approx(builder.height_for(record), rel=1e-4)
    # nothing under the ground: splayed legs' end caps and a low parasol's canopy did
    # (3D review of #388)
    assert min(float(part.mesh.positions[:, 2].min()) for part in parts) >= -0.01  # 0.1 mm
    triangles = sum(part.mesh.triangle_count for part in parts)
    assert triangles <= triangle_budget(record)
    if kind not in LINES:   # a line's budget grows with it (``lights.string_triangle_budget``)
        assert triangle_budget(record) == OBJECT_TRIANGLE_BUDGET


def test_the_gate_catches_a_builder_that_reaches_too_far() -> None:
    """Positive control: the same footprint with a mesh grown 20 cm past it fails."""
    record = record_of("TABLE_RECTANGULAR", (150.0, 100.0), 75.0)

    def grown(rec: Record) -> tuple:
        parts = REGISTRY.build(rec)
        part = parts[0]
        positions = part.mesh.positions.astype(np.float64)
        positions[:, :2] *= 1.3
        from open_garden_planner.core.scene3d import Mesh

        mesh = Mesh.from_arrays(positions, part.mesh.normals, part.mesh.colors, part.mesh.uvs, part.mesh.indices)
        return (dataclasses.replace(part, mesh=mesh),)

    with pytest.raises(BuilderContractError, match="outside a footprint"):
        verify_builder(grown, record, plan_margin_cm=10.0)


# ── heights: the plan's, else the kind's default ─────────────────────────────


def test_every_object_kind_has_a_default_height() -> None:
    """Every object kind has a default height in the 2D resolver (owner, L4's second
    manual pass: "doesn't make sense that a parasol doesn't have a height, while a
    trampoline has it"); there is no second, 3D-only table."""
    assert set(DEFAULT_HEIGHTS_CM) >= OBJECT_KINDS


@pytest.mark.parametrize("kind", sorted(OBJECT_KINDS))
def test_a_record_without_a_height_is_built_at_the_default_and_casts(kind: str) -> None:
    """A hand-made record without a height is built at the kind's default and casts,
    as one that carries the default does."""
    sizes = ROUND.get(kind) or BOXED.get(kind) or LINES[kind]
    parts = REGISTRY.build(record_of(kind, sizes[0], None))
    assert parts and any(part.casts_shadow for part in parts)
    top = max(float(part.mesh.positions[:, 2].max()) for part in parts)
    assert top == pytest.approx(DEFAULT_HEIGHTS_CM[kind], rel=1e-4)


# ── glass and water ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(("kind", "size", "material"), [
    ("GREENHOUSE", (300.0, 200.0), "glass"), ("COLD_FRAME", (120.0, 60.0), "glass"),
    ("HOT_TUB", (220.0, 220.0), "water"), ("BIRD_BATH", 25.0, "water"),
])
def test_glass_and_water_cast_no_shadow(kind: str, size: object, material: str) -> None:
    parts = REGISTRY.build(record_of(kind, size, 150.0))
    special = [part for part in parts if part.material_kind == material]
    assert special and not any(part.casts_shadow for part in special)
    assert any(part.casts_shadow for part in parts if part.material_kind == "vc")


def test_the_greenhouse_glass_is_the_items_colour() -> None:
    """The 2D greenhouse is a GLASS fill in the item's colour: the 3D glass is tinted."""
    (glass,) = [part for part in REGISTRY.build(record_of("GREENHOUSE", (300.0, 200.0), 220.0))
                if part.material_kind == "glass"]
    assert glass.tinted and np.all(glass.mesh.colors == 1.0)


# ── the sprite's side up ─────────────────────────────────────────────────────


def _mesh_points(kind: str, size: object, height: float = 120.0) -> np.ndarray:
    parts = REGISTRY.build(record_of(kind, size, height))
    return np.concatenate([part.mesh.positions.astype(np.float64) for part in parts])


def _highest(points: np.ndarray, share: float = 0.97) -> np.ndarray:
    top = points[:, 2].max()
    selected: np.ndarray = points[points[:, 2] >= share * top]
    return selected


@pytest.mark.parametrize(("kind", "size"), [("CHAIR", (50.0, 50.0)), ("BENCH", (180.0, 60.0)),
                                            ("LOUNGER", (70.0, 190.0))])
def test_a_seat_s_back_is_on_the_sprite_s_top_edge(kind: str, size: tuple[float, float]) -> None:
    """The chair's back, the bench's backrest and the lounger's head end are drawn at
    the top of their sprites — the item's local +y — so the highest part is there."""
    points = _mesh_points(kind, size, 85.0)
    assert float(_highest(points)[:, 1].mean()) > 0.25 * size[1]


def test_a_wheelbarrow_s_wheel_is_at_the_sprite_s_top_and_its_handles_at_the_bottom() -> None:
    points = _mesh_points("WHEELBARROW", (60.0, 140.0), 60.0)
    low = points[points[:, 2] < 5.0]  # what touches the ground: the tyre and the legs
    assert float(low[:, 1].max()) > 40.0  # the wheel, near the top edge
    handles = points[(points[:, 1] < -40.0)]
    assert len(handles) and float(handles[:, 2].max()) > 30.0  # the grips, up at the bottom end


@pytest.mark.parametrize(("kind", "size", "low_z"), [
    ("BBQ_GRILL", 40.0, 30.0), ("RAIN_BARREL", 30.0, 0.0), ("WATER_TAP", 10.0, 40.0),
])
def test_a_round_object_s_side_part_points_to_the_sprite_s_right(kind: str, size: float, low_z: float) -> None:
    """The grill's shelf, the barrel's tap and spout and the tap's spout are on the
    sprite's right — the item's +x: the mesh reaches further east than west there."""
    points = _mesh_points(kind, size, 90.0)
    band = points[points[:, 2] >= low_z]
    assert float(band[:, 0].max()) > -float(band[:, 0].min()) + 0.05 * size


def test_a_cold_frame_is_high_at_the_back() -> None:
    """Hinges at the sprite's top edge: the back (+y) is the high side of the lid."""
    points = _mesh_points("COLD_FRAME", (120.0, 60.0), 45.0)
    back = points[points[:, 1] > 25.0]
    front = points[points[:, 1] < -25.0]
    assert float(back[:, 2].max()) == pytest.approx(45.0, rel=1e-4)
    assert float(front[:, 2].max()) < 0.75 * 45.0


# ── colours ──────────────────────────────────────────────────────────────────


PALETTE_LINEAR = np.array([srgb8_to_linear(entry.rgba8)[:3] for entry in palette.ALL])


@pytest.mark.parametrize("kind", sorted(OBJECT_KINDS))
def test_every_colour_is_a_2d_table_entry_or_a_shade_of_the_item_s(kind: str) -> None:
    """Untinted parts take every vertex colour from the palette (the sprites'
    ``MATERIALS``); tinted parts carry a grey shading weight of at most 1 that the
    sink multiplies with the item's own colour."""
    sizes = ROUND.get(kind) or BOXED.get(kind) or LINES[kind]
    for part in REGISTRY.build(record_of(kind, sizes[0], 150.0)):
        colors = part.mesh.colors.astype(np.float64)
        assert np.all(colors[:, 3] == 1.0)
        if part.tinted:
            assert np.allclose(colors[:, 0], colors[:, 1]) and np.allclose(colors[:, 1], colors[:, 2])
            assert float(colors[:, :3].max()) <= 1.0 + 1e-6
            continue
        distance = np.abs(colors[:, None, :3] - PALETTE_LINEAR[None, :, :]).max(axis=2).min(axis=1)
        assert float(distance.max()) < 1e-5, f"{part.name}: a colour in no 2D table"


# ── footprints that are not a box, and plans kilometres wide ─────────────────


def test_a_polygon_that_is_not_its_box_is_the_plain_block() -> None:
    """A table typed onto an L-shaped polygon: the object box cannot be honest about
    it, the plain block of its footprint is."""
    from tests.unit.scene3d_builder_cases import L_SHAPE

    record = polygon_record("TABLE_RECTANGULAR", L_SHAPE, 75.0)
    assert object_box(record) is None
    (block,) = REGISTRY.build(record)
    assert block.mesh == prism_mesh(record.footprints, record.height_cm, record.holes)


@pytest.mark.parametrize("kind", sorted(OBJECT_KINDS))
def test_a_footprint_of_nine_kilometres_is_still_a_bounded_mesh(kind: str) -> None:
    """``MAX_REPEATS``: staves, slats, bays and lattice bars are spaced wider rather
    than made in their millions."""
    assert MAX_REPEATS == 240
    for size, height in ((900_000.0, 300.0), (300.0, 900_000.0)):
        if kind in LINES:   # 9 km of string: two posts, ``MAX_BULBS_PER_STRING`` bulbs spaced far apart
            record = line_record(kind, ((0.0, 0.0), (size, 0.0)), height, width=12.0)
            triangles = sum(part.mesh.triangle_count for part in REGISTRY.build(record))
            assert triangles <= triangle_budget(record) <= 20_000, (kind, size, height, triangles)
            continue
        record = (circle_record(kind, size / 2.0, height) if kind in ROUND
                  else polygon_record(kind, rectangle(size, size / 3.0), height, shape="rectangle"))
        triangles = sum(part.mesh.triangle_count for part in REGISTRY.build(record))
        assert triangles <= OBJECT_TRIANGLE_BUDGET, (kind, size, height, triangles)


def test_a_turned_object_is_its_turned_mesh() -> None:
    """The rotation is the transform's: a record whose LOCAL rectangle is turned is
    not a box any more (the snapshot never makes one — a rotated item's local frame
    is its own), and is shown as the block rather than a mis-fitted object."""
    record = record_of("BENCH", (180.0, 60.0), 85.0, angle=30.0)
    assert object_box(record) is None
    assert [part.name for part in REGISTRY.build(record)] == ["prism"]


def test_the_seeds_come_from_the_record_and_differ_between_items() -> None:
    """A fire pit's stone tones are seeded by its item id (``params["seed"]``)."""
    first = circle_record("FIRE_PIT", 50.0, 40.0, item_id="pit-1")
    second = circle_record("FIRE_PIT", 50.0, 40.0, item_id="pit-2")
    a = REGISTRY.build(first)[0].mesh.colors
    b = REGISTRY.build(second)[0].mesh.colors
    assert not np.array_equal(a, b)
    assert np.array_equal(a, REGISTRY.build(first)[0].mesh.colors)


def test_round_objects_stay_on_their_circle() -> None:
    """Measured, not assumed: every round object's widest reach from its centre is its
    radius plus at most 10 cm (the trampoline's pad, the parasol's valance)."""
    for kind, sizes in ROUND.items():
        for radius in sizes:
            points = _mesh_points(kind, radius, 150.0)
            reach = float(np.hypot(points[:, 0], points[:, 1]).max())
            assert reach <= radius + 10.0 + 1e-3, (kind, radius, reach)
    assert math.isfinite(reach)


def _crease_of_coincident_normals(mesh: object, crease_deg: float = 30.0) -> float:
    """The largest angle (deg) between the normals of vertices that sit on one point,
    ignoring the deliberate hard edges beyond ``crease_deg``: a flat-banded curve shows
    each band's own normal on both sides of its edge."""
    positions = np.round(mesh.positions.astype(np.float64), 3)  # type: ignore[attr-defined]
    normals = mesh.normals.astype(np.float64)  # type: ignore[attr-defined]
    _keys, group = np.unique(positions, axis=0, return_inverse=True)
    worst = 0.0
    order = np.argsort(group.ravel(), kind="stable")
    bounds = np.flatnonzero(np.diff(group.ravel()[order])) + 1
    for members in np.split(order, bounds):
        if len(members) < 2:
            continue
        cosines = np.clip(normals[members] @ normals[members].T, -1.0, 1.0)
        angles = np.degrees(np.arccos(cosines))
        soft = angles[angles < crease_deg]
        if soft.size:
            worst = max(worst, float(soft.max()))
    return worst


def test_the_kettle_grill_shades_as_one_curve_close_up() -> None:
    """#888: close up the grill's kettle showed facet bands — every ring of its bowl and lid
    profile a hard edge (eight a quarter: 11.25° from band to band). Its profile normals
    are smooth now (``lathe(smooth_deg=...)``); the rim between bowl and lid stays hard.
    Measured on the base: 11.25°; now 0°. The triangle budget still holds."""
    parts = REGISTRY.build(record_of("BBQ_GRILL", 40.0, 95.0))
    body = parts[0].mesh
    assert _crease_of_coincident_normals(body) < 1.0
    assert sum(part.mesh.triangle_count for part in parts) <= OBJECT_TRIANGLE_BUDGET


def test_a_lathe_without_smoothing_keeps_its_hard_profile_edges() -> None:
    """The positive control of the measure above: the default lathe (pots, barrels,
    cylinders) keeps a hard edge at every profile point."""
    from open_garden_planner.core.scene3d.builders.primitives import lathe

    quarter = [(10.0 * math.sin(t), -10.0 * math.cos(t)) for t in np.linspace(0.0, math.pi / 2, 9)]
    assert _crease_of_coincident_normals(lathe(quarter)) > 10.0
    assert _crease_of_coincident_normals(lathe(quarter, smooth_deg=30.0)) < 1.0
