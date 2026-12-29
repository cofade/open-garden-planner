"""#940: flowers that show in 3D.

The rules pinned here: a crown's flowers are counted by its surface, never a fixed
number; a bulb's flowers stand on scapes above its leaves; every petal shows from both
sides; a plant that flowers before or with its leaves carries fewer of them while it
flowers, and exactly its usual leaves outside its bloom window; the flowers keep their
2D colours; and every flowering species holds the truth gates at every LOD.
"""

from __future__ import annotations

import colorsys
import datetime
import math
from dataclasses import replace

import numpy as np
import pytest

from open_garden_planner.core.phenology import BLOOM_RAMP_DAYS, evaluate_phenology, seasonal_month
from open_garden_planner.core.plant_art import (
    CATEGORY_TRAITS,
    FLOWERS,
    SPECIES_TRAITS,
    SpriteRef,
    traits_for,
)
from open_garden_planner.core.plant_art.traits3d import FLOWER_HABITS
from open_garden_planner.core.plant_forge import (
    LOD0,
    LOD1,
    LOD2,
    PART_FOLIAGE,
    PART_WOOD,
    forge_plant,
    triangle_budget_for_lod,
)
from open_garden_planner.core.plant_forge.accents import (
    CROWN_SHELL,
    FLOWER_PART,
    FLOWER_PHASE_MAX,
    blossom_count,
    bulb_flower_facings,
    bulb_flower_layout,
    bulb_unit_geometry,
    crown_flower_anchors,
    flower_triangles,
    flowers_geo,
    sculpted_bulb_kind,
    sculpted_bulb_units_geo,
)
from open_garden_planner.core.plant_forge.foliage import crown_surface_cm2
from open_garden_planner.core.plant_forge.herbaceous import (
    BULB_FLOWERS_MAX,
    BULB_LEAF_TOP,
    BULB_NECK,
    bulb_flower_count,
)
from open_garden_planner.core.plant_forge.trees import bark_linear_rgba

FLOWERING: tuple[SpriteRef, ...] = tuple(
    SpriteRef(group, name)
    for group, table in (("species", SPECIES_TRAITS), ("categories", CATEGORY_TRAITS))
    for name, traits in sorted(table.items())
    if traits.flower is not None
)
BULBS: tuple[SpriteRef, ...] = tuple(
    s for s in FLOWERING if traits_for(s).flower.habit == "scape"  # type: ignore[union-attr]
)
PRECOCIOUS = ("magnolia", "forsythia", "peach_tree", "plum_tree", "cherry_tree")


def _part(parts, name: str):
    return next(p.mesh for p in parts if p.name == name)


def _flower_count(sprite: SpriteRef, height: float, radius: float, lod: int = LOD0) -> float:
    parts = forge_plant(sprite, height, radius, seed=101, lod=lod, cache=None)
    flower = traits_for(sprite).flower
    assert flower is not None
    return _part(parts, FLOWER_PART).triangle_count / flower_triangles(flower, lod)


def test_every_flower_has_a_habit_its_archetype_builds() -> None:
    """A bulb (grass) stands on scapes, a stemmed flower carries heads, every other
    flowering plant spreads its flowers on its crown; clusters, puffs and umbels have none."""
    habit_of = {"grass": "scape", "flower": "head"}
    for sprite in FLOWERING:
        traits = traits_for(sprite)
        assert traits.flower is not None and traits.flower.habit in FLOWER_HABITS
        assert traits.flower.habit == habit_of.get(traits.archetype, "crown"), sprite
        assert traits.flower.radius_cm > 0.0 and 0.0 < traits.flower.cover <= 0.5, sprite
    for name in ("lilac", "lavender", "dill", "rhododendron"):
        assert traits_for(SpriteRef("species", name)).flower is None


def test_blossom_count_is_the_crown_surface_over_one_flower() -> None:
    small, r_small = blossom_count(10_000.0, 0.3, 3.5, 10**6, enlarge_max=1.8)
    large, r_large = blossom_count(40_000.0, 0.3, 3.5, 10**6, enlarge_max=1.8)
    assert large == pytest.approx(4 * small, rel=0.01)
    assert r_small == r_large == 3.5
    # a LOD that cannot afford them: fewer, larger flowers, never past the cap
    few, r_few = blossom_count(40_000.0, 0.3, 3.5, large // 2, enlarge_max=1.8)
    assert few == large // 2
    assert r_few == pytest.approx(3.5 * np.sqrt(large / few), rel=0.01)
    fewer, r_fewer = blossom_count(40_000.0, 0.3, 3.5, large // 9, enlarge_max=1.8)
    assert (fewer, r_fewer) == (large // 9, pytest.approx(3.5 * 1.8))
    assert blossom_count(40_000.0, 0.3, 3.5, 0, enlarge_max=1.8)[0] == 0


@pytest.mark.parametrize(
    ("species", "small", "large"),
    [
        ("magnolia", (200.0, 80.0), (300.0, 120.0)),
        ("cherry_tree", (160.0, 50.0), (240.0, 75.0)),
        # #972: a mound's flowers are capped at 0.6 of its own triangles - sizes under it
        ("aster", (30.0, 10.0), (45.0, 15.0)),
        ("rose", (30.0, 10.0), (45.0, 15.0)),
    ],
)
def test_flower_count_scales_with_the_crown_surface(species: str, small, large) -> None:
    sprite = SpriteRef("species", species)
    traits = traits_for(sprite)
    counts = [_flower_count(sprite, *size) for size in (small, large)]
    surfaces = [crown_surface_cm2(*size, traits.crown.trunk_share) for size in (small, large)]
    assert counts[0] >= 3
    assert counts[1] / counts[0] == pytest.approx(surfaces[1] / surfaces[0], rel=0.06)
    for size in (small, large):   # both counts were affordable: none was capped
        parts = forge_plant(sprite, *size, seed=101, lod=LOD0, cache=None)
        assert sum(p.mesh.triangle_count for p in parts) < triangle_budget_for_lod(LOD0) - 200


def test_a_blossom_tree_carries_hundreds_of_flowers() -> None:
    # the spring garden's cherry (529 cm, 195 cm radius): before #940, 12 flowers
    assert _flower_count(SpriteRef("species", "cherry_tree"), 529.0, 195.0) >= 400
    assert _flower_count(SpriteRef("species", "magnolia"), 324.0, 148.0) >= 150


def _nearest_wood_cm(parts, bark: np.ndarray) -> np.ndarray:
    """Per petal vertex, the distance (cm) to the nearest point sampled on the wood - the
    wood part and the twigs (``bark``: their colour) a shrub's flowers part carries."""
    wood = _part(parts, PART_WOOD)
    flowers_mesh = _part(parts, FLOWER_PART)
    colours = np.atleast_2d(bark)
    is_twig = (np.abs(flowers_mesh.colors[:, None, :3] - colours[None, :, :]).max(axis=2) < 1e-4).any(axis=1)
    twig_tri = flowers_mesh.indices[is_twig[flowers_mesh.indices].all(axis=1)]
    tri = np.concatenate([wood.positions.astype(np.float64)[wood.indices],
                          flowers_mesh.positions.astype(np.float64)[twig_tri]])
    rng = np.random.default_rng(0)
    uv = rng.random((len(tri), 6, 2))
    uv = np.where(uv.sum(axis=-1, keepdims=True) > 1.0, 1.0 - uv, uv)
    samples = (tri[:, None, 0] + uv[..., :1] * (tri[:, None, 1] - tri[:, None, 0])
               + uv[..., 1:] * (tri[:, None, 2] - tri[:, None, 0])).reshape(-1, 3)
    samples = np.concatenate([samples, wood.positions.astype(np.float64)])
    flowers = flowers_mesh.positions.astype(np.float64)[~is_twig]
    return _nearest_cm(flowers, samples)


def _nearest_cm(points: np.ndarray, samples: np.ndarray, reach: float = 20.0) -> np.ndarray:
    """Per point, the exact distance to its nearest sample - searched cell by cell (#1058).

    Every point against every sample cost a plum 26 s (31,560 petal vertices x 42,386
    wood and twig samples, seed 7). The points are taken by ``reach``-sized cells; a cell's
    nearest samples are looked for among the samples within ``reach`` of the cell's box,
    widened by a hair so that its rounded bounds cannot cut a sample at exactly ``reach``.
    A nearest sample at ``reach`` or closer lies in that box, so the minimum found there is
    the minimum over all samples, the same float; a point whose minimum there is farther
    (or that found no sample) is searched again over all samples. Points, samples and the
    box are float64 whatever is passed: a float32 bound rounds inward far from the origin."""
    points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    samples = np.asarray(samples, dtype=np.float64).reshape(-1, 3)
    reach = float(reach)
    out = np.full(len(points), np.inf)
    if len(points) == 0 or len(samples) == 0:
        return out
    cells = np.floor(points / reach).astype(np.int64)
    _, group = np.unique(cells, axis=0, return_inverse=True)
    group = group.reshape(-1)
    order = np.argsort(group, kind="stable")
    by_x = np.argsort(samples[:, 0], kind="stable")
    xs = samples[by_x, 0]

    def search(members: np.ndarray, near: np.ndarray) -> None:
        step = max(1, 4_000_000 // max(len(near), 1))     # at most 4 M pairs at a time
        for i in range(0, len(members), step):
            chunk = members[i:i + step]
            d2 = ((points[chunk, None, :] - near[None, :, :]) ** 2).sum(axis=-1)
            out[chunk] = np.sqrt(d2.min(axis=1))

    margin = reach * (1.0 + 1e-9)
    for members in np.split(order, np.flatnonzero(np.diff(group[order])) + 1):
        low = points[members].min(axis=0) - margin
        high = points[members].max(axis=0) + margin
        start = int(np.searchsorted(xs, low[0], side="left"))
        stop = int(np.searchsorted(xs, high[0], side="right"))
        near = samples[by_x[start:stop]]
        near = near[((near[:, 1:] >= low[1:]) & (near[:, 1:] <= high[1:])).all(axis=1)]
        if len(near):
            search(members, near)
    far = np.flatnonzero(out > reach)
    if len(far):
        search(far, samples)
    return out


def test_the_cell_search_finds_what_every_pair_finds() -> None:
    """``_nearest_cm`` against the every-pair search it replaced, bit for bit. The cloud is
    dense (samples about 1 cm apart, a reach of 3 cm), so nearly every point is served by
    its cell's box; two points far beyond the reach find no sample near their cells and
    are searched again over all samples."""
    rng = np.random.default_rng(4)
    grid = np.stack(np.meshgrid(*(np.arange(30.0),) * 2, np.arange(20.0), indexing="ij"), axis=-1)
    samples = grid.reshape(-1, 3) + rng.uniform(-0.4, 0.4, size=(grid.size // 3, 3))
    points = np.concatenate([rng.uniform(0.0, 29.0, size=(2000, 3)) * [1.0, 1.0, 19.0 / 29.0],
                             [[400.0, 0.0, 0.0], [0.0, -350.0, 90.0]]])
    every_pair = np.concatenate([   # 100 points at a time: under 100 MB, not 1.7 GB
        np.sqrt(((chunk[:, None, :] - samples[None, :, :]) ** 2).sum(axis=-1).min(axis=1))
        for chunk in np.split(points, range(100, len(points), 100))])
    found = _nearest_cm(points, samples, reach=3.0)
    assert float(np.mean(every_pair[:-2] <= 3.0)) == 1.0    # the cells' boxes serve them all
    assert float(every_pair[-2:].min()) > 300.0             # these two take the fallback
    np.testing.assert_array_equal(found, every_pair)


def _every_pair_cm(points: np.ndarray, samples: np.ndarray) -> np.ndarray:
    """The reference: every point against every sample, in float64."""
    points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    samples = np.asarray(samples, dtype=np.float64).reshape(-1, 3)
    return np.sqrt(((points[:, None, :] - samples[None, :, :]) ** 2).sum(axis=-1).min(axis=1))


@pytest.mark.parametrize(("points", "samples"), [
    # the box holds a sample, but the nearest lies outside it: retried over all samples
    (np.array([[0.0, 0.0, 0.0]]), np.array([[3.0, 3.0, 3.0], [-4.0, 0.0, 0.0]])),
    # points on and just inside a cell's boundary, samples at exactly the reach
    (np.array([[3.0, 0.0, 0.0], [np.nextafter(3.0, 0.0), 0.0, 0.0], [6.0, 3.0, -3.0]]),
     np.array([[6.0, 0.0, 0.0], [0.0, 0.0, 0.0], [6.0, 6.0, -3.0]])),
    # duplicate samples
    (np.array([[0.0, 0.0, 0.0], [0.5, 0.5, 0.5]]), np.array([[1.0, 0.0, 0.0], [1.0, 0.0, 0.0]])),
    # a tie
    (np.array([[0.0, 0.0, 0.0]]), np.array([[1.0, 0.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 2.5, 0.0]])),
    # negative coordinates
    (np.array([[-7.5, -2.2, -9.1], [-0.1, -0.1, -0.1]]),
     np.array([[-8.0, -2.0, -9.0], [-3.1, 0.0, 0.0], [-50.0, -50.0, -50.0]])),
    # a float32 point far from the origin against float64 samples: a float32 box bound
    # (2**26 + 3 rounds to 2**26) would miss the nearest and return 2.0 without retrying
    (np.array([[2.0**26, 0.0, 0.0]], dtype=np.float32),
     np.array([[2.0**26 + 1.0, 0.0, 0.0], [2.0**26, 2.0, 0.0]])),
], ids=["nearest-outside-a-full-box", "cell-boundary", "duplicates", "tie", "negative",
        "float32-points"])
def test_the_cell_search_on_hand_made_cases(points: np.ndarray, samples: np.ndarray) -> None:
    """Small cases a cloud may never draw, each against the every-pair reference, bit for bit."""
    np.testing.assert_array_equal(_nearest_cm(points, samples, reach=3.0),
                                  _every_pair_cm(points, samples))


def test_the_cell_search_of_no_points_is_empty() -> None:
    found = _nearest_cm(np.zeros((0, 3)), np.ones((4, 3)), reach=3.0)
    assert found.shape == (0,)


@pytest.mark.parametrize(("species", "height", "radius"), [
    ("cherry_tree", 528.9, 195.3), ("magnolia", 324.0, 147.7), ("plum_tree", 352.5, 142.9),
    ("forsythia", 174.0, 76.5),
])
def test_a_precocious_bloomers_flowers_sit_on_its_wood(species: str, height: float, radius: float) -> None:
    """Its leaves are screen-doored down to 6-18 % in bloom, so its flowers stand on its
    twigs, not on leaves that are gone: a cherry's flowers floated a median 26.9 cm from
    any wood, 42.6 % over 30 cm (review 2). A tree's flowers sit on its outer twigs; a
    shrub's (a forsythia's seven stems) each on a twig of its own from its nearest wood."""
    from open_garden_planner.core.plant_forge.accents import young_shoot_linear_rgba

    sprite = SpriteRef("species", species)
    parts = forge_plant(sprite, height, radius, seed=7, lod=LOD0, cache=None)
    traits = traits_for(sprite)
    # a shrub's twigs are young olive shoots, a blossom tree's cloud twigs its bark (#974)
    twigs = np.asarray([young_shoot_linear_rgba(traits)[:3], bark_linear_rgba(traits.branching)[:3]],
                       dtype=np.float32)
    distance = _nearest_wood_cm(parts, twigs)
    assert float(np.median(distance)) < 5.0
    assert float(np.percentile(distance, 90)) < 15.0
    assert float(np.mean(distance > 30.0)) == 0.0


@pytest.mark.parametrize(("species", "height", "radius"), [
    ("lilac", 243.0, 88.2), ("rhododendron", 123.9, 62.0), ("hydrangea", 150.0, 70.0),
    ("geranium", 40.0, 20.0),
])
def test_a_crowns_flower_clusters_follow_its_surface(species: str, height: float, radius: float) -> None:
    """A lilac's panicles, a rhododendron's trusses: as many as cover 0.15 of the crown's
    surface, 0.6 of their recipe radius - not a fixed 10 at a plant-scaled size, which
    left every truss hidden in a green crown (review 2)."""
    from open_garden_planner.core.plant_forge.accents import cluster_form, cluster_triangles

    sprite = SpriteRef("species", species)
    each = cluster_triangles(cluster_form(traits_for(sprite)), LOD0)

    def clusters(h: float, r: float) -> float:
        parts = forge_plant(sprite, h, r, seed=7, lod=LOD0, cache=None)
        assert sum(p.mesh.triangle_count for p in parts) <= triangle_budget_for_lod(LOD0)
        return _part(parts, FLOWER_PART).triangle_count / each

    assert clusters(height, radius) >= 12          # the plan's size: a crown in flower
    # under the cap (#972: a mound's flowers at most 0.6 of its own triangles, 17 clusters)
    low, high = (0.3, 0.45) if species == "geranium" else (0.18, 0.25)
    small, large = (height * low, radius * low), (height * high, radius * high)
    trunk = traits_for(sprite).crown.trunk_share
    want = clusters(*small) * crown_surface_cm2(*large, trunk) / crown_surface_cm2(*small, trunk)
    assert abs(clusters(*large) - want) <= max(1.0, 0.06 * want)   # the count rounds up


@pytest.mark.parametrize(("species", "corners"), [("cosmos", 4), ("cherry_tree", 3)])
def test_petals_are_lit_alike_on_both_faces_and_both_halves(species: str, corners: int) -> None:
    """An open petal's back takes its front's normal (a thin petal lit like one sheet: no
    dark violet undersides) and the normal bends only along the petal (no pinwheel): a
    quad petal (cosmos; the magnolia's tepals are a goblet since #974) and a wedge (a
    cherry's spur blossom)."""
    flower = replace(traits_for(SpriteRef("species", species)).flower, disc_radius=0.0)
    geo = flowers_geo(flower, "pink", np.zeros((3, 3)), np.tile([0.0, 0.0, 1.0], (3, 1)),
                      np.full(3, 4.0), np.random.default_rng(2), lod=LOD0)
    half = len(geo.pos) // 2
    np.testing.assert_allclose(geo.nrm[:half], geo.nrm[half:])
    assert float(geo.nrm[:, 2].min()) > 0.0           # every petal leans to the sky
    petals = geo.nrm[:half].reshape(-1, corners, 3)
    np.testing.assert_allclose(petals[:, 1], petals[:, 2], atol=1e-6)   # the tip's corners
    if corners == 4:
        np.testing.assert_allclose(petals[:, 0], petals[:, 3], atol=1e-6)   # the base's


def test_a_bulbs_goblet_keeps_its_outside_normal_and_the_crocus_its_purple() -> None:
    """A bulb's goblet stands to the sky and is seen from its side: its outside keeps its
    own normal; the crocus's petals are shaded so the filmic curve keeps them purple."""
    crocus = traits_for(SpriteRef("species", "crocus")).flower
    assert crocus.habit == "scape" and crocus.shade < 1.0 and crocus.tip_light < 0.45
    geo = flowers_geo(replace(crocus, disc_radius=0.0), "purple", np.zeros((2, 3)),
                      np.tile([0.0, 0.0, 1.0], (2, 1)), np.full(2, 2.5),
                      np.random.default_rng(3), lod=LOD0)
    half = len(geo.pos) // 2
    assert not np.allclose(geo.nrm[:half], geo.nrm[half:])
    light = np.array([int(FLOWERS["purple"][1][i:i + 2], 16) / 255.0 for i in (1, 3, 5)])
    lin = np.where(light <= 0.04045, light / 12.92, ((light + 0.055) / 1.055) ** 2.4)
    assert float(geo.col[:, :3].max()) <= float(lin.max()) * crocus.shade * 1.01


def test_tomato_and_pepper_blossoms_are_crop_sized_and_low_shaded() -> None:
    """#1311 review: five-petal tomato/pepper blossoms stay smaller than the fruit
    (~2.3 cm / ~2.0 cm fitted) with no enlargement and shade 0.78 so noon sun does
    not clip the yellow/white petals (previously 7.73 cm / 4.78 cm at cover 0.10)."""
    for stem, radius, cover in (("tomato", 1.1, 0.012), ("pepper", 1.0, 0.025)):
        flower = traits_for(SpriteRef("species", stem)).flower
        assert flower is not None, stem
        assert flower.habit == "crown" and flower.petals == 5, stem
        assert flower.radius_cm == pytest.approx(radius) and flower.cover == pytest.approx(cover)
        assert flower.cup == pytest.approx(0.15) and flower.shade == pytest.approx(0.78)


@pytest.mark.parametrize("species", ["apple_tree", "forsythia", "tulip", "lilac", "lavender",
                                     "dill", "sunflower", "rose"])
def test_each_flower_carries_one_phase(species: str) -> None:
    """The engine opens and fades a plant's flowers one by one by their phase (UV.y,
    ``qml/screen.vert``): every vertex of one flower - petals, centre, twig, scape,
    cluster - shares it, phases lie in [0, 1) and spread over it (review 2: a whole crown
    popped in or out of flower, its shadow with it)."""
    parts = forge_plant(SpriteRef("species", species), 150.0, 60.0, seed=7, lod=LOD0, cache=None)
    mesh = _part(parts, FLOWER_PART)
    phase = mesh.uvs[:, 1].astype(np.float64)
    assert float(phase.min()) >= 0.0 and float(phase.max()) < 1.0
    # a triangle never spans two flowers
    tri = phase[mesh.indices]
    assert float(np.abs(tri - tri[:, :1]).max()) == 0.0
    distinct = np.unique(phase)
    assert len(distinct) >= 3 and float(distinct.max() - distinct.min()) > 0.5


def test_crown_flowers_anchor_on_the_outer_shell() -> None:
    rng = np.random.default_rng(3)
    dirs = rng.normal(size=(8000, 3))
    dirs /= np.linalg.norm(dirs, axis=1, keepdims=True)
    cloud = dirs * rng.uniform(0.0, 1.0, size=(8000, 1)) * 100.0   # a crown with leaves inside
    anchors, outward = crown_flower_anchors(cloud, 300, np.random.default_rng(5))
    reach = np.linalg.norm(anchors, axis=1) / 100.0
    assert float(np.median(reach)) > CROWN_SHELL
    assert float(np.median(np.linalg.norm(cloud, axis=1) / 100.0)) < CROWN_SHELL
    assert np.allclose(np.linalg.norm(outward, axis=1), 1.0)


@pytest.mark.parametrize("sprite", BULBS, ids=lambda s: s.name)
@pytest.mark.parametrize(("height", "radius"), [(15.0, 5.0), (50.0, 10.0), (70.0, 10.0)])
@pytest.mark.parametrize("lod", [LOD0, LOD1])
def test_bulb_flowers_stand_on_scapes_above_their_leaves(
    sprite: SpriteRef, height: float, radius: float, lod: int,
) -> None:
    parts = forge_plant(sprite, height, radius, seed=7, lod=lod, cache=None)
    leaves = _part(parts, PART_FOLIAGE)
    flowers = _part(parts, FLOWER_PART)
    leaf_top = float(leaves.positions[:, 2].max())
    assert leaf_top <= BULB_LEAF_TOP * height + 1e-3
    # the part holds the scapes (stem green) and the flowers: every petal above the leaves
    stem = np.asarray(bark_linear_rgba(traits_for(sprite).branching)[:3], dtype=np.float32)
    is_stem = np.abs(flowers.colors[:, :3] - stem).max(axis=1) < 1e-4
    assert is_stem.any() and (~is_stem).any()
    assert float(flowers.positions[~is_stem, 2].min()) > leaf_top
    # the plant's top is a flower's, at its height
    assert float(flowers.positions[:, 2].max()) == pytest.approx(height, abs=1e-3)
    # out of bloom (the flowers part hidden) no bare stalk stands: the wood is the neck
    assert float(_part(parts, PART_WOOD).positions[:, 2].max()) <= BULB_NECK * height * 1.05  # the fit


def test_a_bulb_at_lod2_carries_its_scapes_with_its_flowers() -> None:
    """#971/#948: at LOD2 a bulb's scapes were its wood: a bunch of bare stalks ten months
    a year. They are the flowers' stalks, so they live in the flowers part, whose far
    patches carry the petal colour; out of bloom the part hides and the leaves remain."""
    parts = forge_plant(SpriteRef("species", "tulip"), 70.0, 10.0, seed=7, lod=LOD2, cache=None)
    assert FLOWER_PART in {p.name for p in parts}
    flowers = _part(parts, FLOWER_PART)
    assert float(flowers.positions[:, 2].max()) == pytest.approx(70.0, abs=1e-3)
    leaves = _part(parts, PART_FOLIAGE)
    assert float(leaves.positions[:, 2].max()) <= 0.61 * 70.0
    wood = _part(parts, PART_WOOD)
    assert float(wood.positions[:, 2].max()) <= 0.10 * 70.0


@pytest.mark.parametrize("species", ["tulip", "magnolia", "rose", "cherry_tree", "sunflower"])
@pytest.mark.parametrize("lod", [LOD0, LOD1])
def test_every_petal_shows_from_above_and_below(species: str, lod: int) -> None:
    parts = forge_plant(SpriteRef("species", species), 150.0, 60.0, seed=11, lod=lod, cache=None)
    mesh = _part(parts, FLOWER_PART)
    tri = mesh.positions.astype(np.float64)[mesh.indices]
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area = np.linalg.norm(cross, axis=1)
    facing_up = float(area[cross[:, 2] > 0].sum() / area.sum())
    # before #940 every petal was wound toward the ground: 14 % faced the sky
    assert 0.4 <= facing_up <= 0.6


@pytest.mark.parametrize(
    "sprite",
    [s for s in FLOWERING
     if colorsys.rgb_to_hsv(*(int(FLOWERS[traits_for(s).blossom_spec][0][i:i + 2], 16) / 255.0
                              for i in (1, 3, 5)))[1] > 0.3],
    ids=lambda s: s.name,
)
def test_petals_keep_the_2d_sprite_hue(sprite: SpriteRef) -> None:
    traits = traits_for(sprite)
    flower = replace(traits.flower, disc_radius=0.0)
    spec = str(traits.blossom_spec)
    geo = flowers_geo(flower, spec, np.zeros((6, 3)), np.tile([0.0, 0.0, 1.0], (6, 1)),
                      np.full(6, 3.0), np.random.default_rng(1), lod=LOD0)
    lin = geo.col[:, :3].astype(np.float64).mean(axis=0)
    srgb = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - 0.055)
    hue = colorsys.rgb_to_hsv(*srgb)[0] * 360.0
    want = colorsys.rgb_to_hsv(*(int(FLOWERS[spec][0][i:i + 2], 16) / 255.0 for i in (1, 3, 5)))[0] * 360.0
    assert abs((hue - want + 180.0) % 360.0 - 180.0) <= 10.0


def _days(year: int = 2026):
    day = datetime.date(year, 1, 1)
    while day.year == year:
        yield day
        day += datetime.timedelta(days=1)


@pytest.mark.parametrize("species", PRECOCIOUS)
def test_a_precocious_bloomer_carries_fewer_leaves_in_bloom(species: str) -> None:
    sprite = SpriteRef("species", species)
    traits = traits_for(sprite)
    assert traits.bloom_leaf_density < 0.5
    first = datetime.date(2026, traits.bloom_months[0], 20)
    in_bloom = evaluate_phenology(sprite, first, latitude_deg=50.0)
    summer = evaluate_phenology(sprite, datetime.date(2026, 7, 15), latitude_deg=50.0)
    assert in_bloom.bloom == 1.0
    assert in_bloom.leaf_density <= traits.bloom_leaf_density + 1e-9
    assert summer.leaf_density == 1.0


@pytest.mark.parametrize("species", PRECOCIOUS)
@pytest.mark.parametrize("latitude", [50.0, -35.0])
def test_a_precocious_bloomer_holds_its_leaves_until_it_has_flowered(
    species: str, latitude: float,
) -> None:
    """From budburst until its window opens its leaves stay at its bloom share, through
    the window too until they unfold over its last quarter; after it, the season's own
    (the oak's: the same deciduous year). No day jumps: a cherry's leaves fell from 0.54
    on 31 March to 0.18 on 1 April when the hold began with the window (review 2)."""
    sprite = SpriteRef("species", species)
    oak = SpriteRef("species", "oak")
    traits = traits_for(sprite)
    previous = None
    for day in _days():
        state = evaluate_phenology(sprite, day, latitude_deg=latitude)
        usual = evaluate_phenology(oak, day, latitude_deg=latitude).leaf_density
        month = seasonal_month(day, latitude)
        if month < traits.bloom_months[0]:
            assert state.leaf_density == min(usual, traits.bloom_leaf_density), day
        elif month in traits.bloom_months:
            assert state.leaf_density <= usual, day
        else:
            assert state.leaf_density == usual, day
        if previous is not None:
            assert abs(state.leaf_density - previous) <= 0.1, day
        previous = state.leaf_density


@pytest.mark.parametrize("sprite", [s for s in FLOWERING if traits_for(s).bloom_months]
                         + [SpriteRef("species", n) for n in ("lilac", "lavender", "dill")],
                         ids=lambda s: s.name)
def test_flowers_open_and_fade_over_days_not_overnight(sprite: SpriteRef) -> None:
    """A bloom window's months are whole; a plant's flowering is not. Bloom opens over the
    window's first ``BLOOM_RAMP_DAYS`` and fades over its last, in both hemispheres - a
    whole tree no longer pops in or out of flower on the 1st (review 2)."""
    step = 1.5 / BLOOM_RAMP_DAYS + 1e-6     # a smoothstep's steepest slope
    for latitude in (50.0, -35.0):
        previous = None
        for day in _days():
            bloom = evaluate_phenology(sprite, day, latitude_deg=latitude).bloom
            if previous is not None:
                assert abs(bloom - previous) <= step, (latitude, day)
            previous = bloom
        assert previous is not None


@pytest.mark.parametrize("species", ["lilac", "oak"])
def test_a_plant_that_flowers_among_its_leaves_keeps_them(species: str) -> None:
    sprite = SpriteRef("species", species)
    oak = SpriteRef("species", "oak")
    for day in _days():
        assert (evaluate_phenology(sprite, day).leaf_density
                == evaluate_phenology(oak, day).leaf_density), day


@pytest.mark.parametrize("species", ["tulip", "daffodil", "crocus", "iris", "lily",
                                     "onion", "garlic", "leek", "chives", "corn"])
def test_a_clump_of_blades_keeps_its_spread_on_every_seed(species: str) -> None:
    """A bulb's or an allium's few leaves set its box; the fit's pull onto REACH_MAX took
    a diagonal tip in (a daffodil at LOD2: 0.868 of its spread, an onion 0.847). Four
    leaves along the plan's axes hold it at 2 r on every seed and LOD (#940)."""
    sprite = SpriteRef("species", species)
    for height, radius in ((15.0, 5.0), (50.0, 10.0), (60.0, 7.5)):
        for lod in (LOD0, LOD1, LOD2):
            for seed in range(64):
                parts = forge_plant(sprite, height, radius, seed=seed, lod=lod, cache=None)
                pos = np.concatenate([p.mesh.positions for p in parts]).astype(np.float64)
                span = max(np.ptp(pos[:, 0]), np.ptp(pos[:, 1]))
                assert abs(span - 2.0 * radius) <= 0.10 * 2.0 * radius, (height, lod, seed, span)


@pytest.mark.parametrize(
    "sprite",
    [SpriteRef("species", name) for name in
     ("pear_tree", "plum_tree", "cherry_tree", "jasmine", "clematis", "wisteria",
      "cucumber", "pea", "sunflower")]
    + [SpriteRef("categories", "climbing_plant")],
    ids=lambda s: f"{s.group}/{s.name}",
)
def test_a_sparse_far_crown_keeps_its_spread_on_every_seed(sprite: SpriteRef) -> None:
    """#970: at LOD2 a sparse crown's box sits on diagonals, and the fit's pull onto
    REACH_MAX took it to 0.865-0.893 of its diameter on some seeds (a jasmine seed 50,
    a cucumber seed 50, a sunflower seed 23). Four leaves on the plan's axes hold it."""
    for height, radius in ((150.0, 40.0), (420.0, 180.0), (800.0, 300.0)):
        for seed in range(64):
            parts = forge_plant(sprite, height, radius, seed=seed, lod=LOD2, cache=None)
            pos = np.concatenate([p.mesh.positions for p in parts]).astype(np.float64)
            span = max(np.ptp(pos[:, 0]), np.ptp(pos[:, 1]))
            assert abs(span - 2.0 * radius) <= 0.10 * 2.0 * radius, (
                height, radius, seed, span / (2.0 * radius))


@pytest.mark.parametrize(("species", "families"), [
    ("cherry_tree", {"flowers", "fruits"}),
    ("apple_tree", {"flowers", "fruits"}),
    ("blueberry", {"flowers", "fruits"}),
    ("rose", {"flowers"}),
    ("lavender", {"flowers"}),
    ("jasmine", {"flowers"}),
])
def test_a_far_crown_keeps_its_crop_as_patches(species: str, families: set[str]) -> None:
    """#948: beyond 45 m LOD2 built no accent at all, so a blossoming orchard or a
    ripening berry row lost its crop. A few large patches per family carry the colour,
    inside the LOD2 budget and the plant's own height and reach."""
    height, radius = 420.0, 180.0
    parts = forge_plant(SpriteRef("species", species), height, radius, seed=7,
                        lod=LOD2, cache=None)
    names = {p.name for p in parts}
    assert families <= names, names
    assert sum(p.mesh.triangle_count for p in parts) <= triangle_budget_for_lod(LOD2)
    for family in families:
        mesh = _part(parts, family)
        pos = mesh.positions.astype(np.float64)
        assert pos[:, 2].max() <= height + 1e-3
        assert float(np.hypot(pos[:, 0], pos[:, 1]).max()) <= radius * 1.04 + 1e-3
        # the far representation is a patch cloud, not a substitute LOD0 crop
        assert mesh.triangle_count <= 64


@pytest.mark.parametrize(("species", "colour"), [
    ("rhododendron", "#eeb3d3"),   # its clusters' own light pink, not FLOWERS["pink"]
    ("lilac", "#d0c0f0"),
    ("cherry_tree", "#e88aa8"),    # its flowers recipe's outer pink
])
def test_a_far_crop_takes_the_recipe_s_own_colour(species: str, colour: str) -> None:
    """#948: the far patch is the plant's own flower colour - a clusters plant's recipe
    entry, not the generic `blossom_spec` fallback - lifted ×1.35 (capped 0.9) for a low
    sun, because the cue is not a lit blossom and its shade side read mauve."""
    from open_garden_planner.core.plant_forge.accents import _hex_to_linear_rgb, build_far_accents

    geo = build_far_accents(
        traits_for(SpriteRef("species", species)), 150.0, 60.0,
        np.random.default_rng(3), family="flowers", max_tris=4,
    )
    raw = _hex_to_linear_rgb(colour)
    expected = raw * min(1.35, 0.90 / max(float(raw.max()), 1e-6))
    np.testing.assert_allclose(geo.col[0, :3], expected, atol=1e-5)


@pytest.mark.parametrize("species", ["oak", "birch", "boxwood"])
def test_a_leaf_only_far_crown_gets_no_crop(species: str) -> None:
    parts = forge_plant(SpriteRef("species", species), 420.0, 180.0, seed=7,
                        lod=LOD2, cache=None)
    assert not ({FLOWER_PART, "fruits"} & {p.name for p in parts})


@pytest.mark.parametrize("species", ["tulip", "daffodil", "crocus"])
def test_a_far_bulb_keeps_its_flowers_on_its_scapes(species: str) -> None:
    """#963/#948: a bulb at LOD2 no longer loses its flower colour, and its scapes live
    in the flowers part (they are hidden out of bloom, unlike wood)."""
    parts = forge_plant(SpriteRef("species", species), 30.0, 5.0, seed=7,
                        lod=LOD2, cache=None)
    assert FLOWER_PART in {p.name for p in parts}
    flowers = _part(parts, FLOWER_PART)
    assert flowers.triangle_count > 0
    assert float(flowers.positions[:, 2].max()) == pytest.approx(30.0, abs=0.02)
    # out of bloom the part hides: the leaves are the visible top
    assert float(_part(parts, PART_FOLIAGE).positions[:, 2].max()) <= 0.61 * 30.0


@pytest.mark.parametrize(("species", "foliage_triangles"), [
    ("birch", 536),          # no crop: the full LOD2 leaf budget
    ("willow", 536),
    ("japanese_maple", 536),
    ("oak", 356),            # its crown's own surface cap, unchanged
    ("cherry_tree", 488),    # a crop: 64 triangles reserved (32 per family)
    ("apple_tree", 488),
    ("magnolia", 488),
])
def test_the_lod2_far_reserve_is_paid_only_by_a_cropping_canopy(
        species: str, foliage_triangles: int) -> None:
    """#948 review: a 64-triangle far-crop reserve paid by every canopy took 24 leaves off
    birch, willow and Japanese maple, which have no crop. A leaf-only far canopy keeps the
    old 16 (536 triangles); only a cropping one spends 64 (488)."""
    parts = forge_plant(SpriteRef("species", species), 420.0, 180.0, seed=7,
                        lod=LOD2, cache=None)
    assert _part(parts, PART_FOLIAGE).triangle_count == foliage_triangles
    cropping = any(part.name in (FLOWER_PART, "fruits") for part in parts)
    assert cropping == (foliage_triangles == 488)


CANOPY_SPRITES: tuple[SpriteRef, ...] = tuple(
    [SpriteRef("species", name) for name, traits in SPECIES_TRAITS.items()
     if traits.archetype == "canopy"]
    + [SpriteRef("categories", name) for name, traits in CATEGORY_TRAITS.items()
       if traits.archetype == "canopy"]
)


@pytest.mark.parametrize("sprite", CANOPY_SPRITES, ids=lambda s: f"{s.group}/{s.name}")
def test_every_canopy_with_a_crop_key_gets_a_far_crop(sprite: SpriteRef) -> None:
    """The LOD2 reserve's `has_far_crop` predicate and the far-colour rule are two
    hand-kept pieces; this sweep calls the predicate and compares it to the forged parts."""
    from open_garden_planner.core.plant_forge.trees import has_far_crop

    parts = forge_plant(sprite, 420.0, 180.0, seed=7, lod=LOD2, cache=None)
    has_parts = bool({"flowers", "fruits"} & {part.name for part in parts})
    assert has_far_crop(traits_for(sprite)) == has_parts, (
        sprite.name, [part.name for part in parts])


def test_a_far_sunflower_keeps_its_head() -> None:
    """#948 review: a sunflower's head is a `head`-habit flower, and the LOD2 builder
    returned before placing it, so it vanished beyond 45 m."""
    height, radius = 200.0, 60.0
    parts = forge_plant(SpriteRef("species", "sunflower"), height, radius, seed=7,
                        lod=LOD2, cache=None)
    assert FLOWER_PART in {part.name for part in parts}
    heads = _part(parts, FLOWER_PART)
    assert heads.triangle_count >= 2
    assert float(heads.positions[:, 2].max()) <= height + 1e-3
    assert float(np.hypot(heads.positions[:, 0], heads.positions[:, 1]).max()) <= radius * 1.04 + 1e-3


def test_pods_carry_a_phase_for_their_ripening() -> None:
    """#948 review: pods are fruit-like, but their part had no phase, so every pod
    appeared on the harvest window's first day. Each pod's two tube segments must share
    ONE phase - a split would make the pod appear in halves."""
    parts = forge_plant(SpriteRef("species", "pea"), 60.0, 30.0, seed=7, lod=LOD0, cache=None)
    pods = _part(parts, "fruits")
    phases, counts = np.unique(pods.uvs[:, 1], return_counts=True)
    assert phases.size > 1
    assert np.all(counts == counts[0]), counts          # every phase the same block size
    assert counts[0] > 5, counts                        # two tubes, not one


def test_the_lod2_pin_moves_no_climber_wood() -> None:
    """#970/#948 review: a concrete-supported climber's training frame is its wood; the
    post-fit pin turns only the decorative foliage's four leaves, so the support plane and
    the wood's height must be untouched."""
    from open_garden_planner.core.plant_forge.assemble import pin_foliage_spread

    support = {
        "kind": "fence", "azimuth_deg": 0.0, "distance_cm": 10.0,
        "segment_cm": (-100.0, 90.0, 100.0, 90.0),
        "width_cm": 10.0, "height_cm": 180.0, "base_cm": 0.0,
    }
    parts = forge_plant(SpriteRef("species", "jasmine"), 210.0, 45.0, seed=7,
                        lod=LOD2, cache=None, support=support)
    pinned = pin_foliage_spread(parts)
    assert len(parts) == len(pinned)
    for before, after in zip(parts, pinned, strict=True):
        assert before.name == after.name
        if before.name == PART_WOOD:
            np.testing.assert_array_equal(before.mesh.positions, after.mesh.positions)
        assert before.mesh.triangle_count == after.mesh.triangle_count
        np.testing.assert_allclose(before.mesh.positions[:, 2].max(),
                                   after.mesh.positions[:, 2].max(), atol=1e-4)


@pytest.mark.parametrize("sprite", FLOWERING, ids=lambda s: f"{s.group}/{s.name}")
def test_every_flowering_species_holds_the_truth_gates_at_every_lod(sprite: SpriteRef) -> None:
    for height, radius in ((420.0, 180.0), (90.0, 30.0)):
        for lod in (LOD0, LOD1, LOD2):
            parts = forge_plant(sprite, height, radius, seed=101, lod=lod, cache=None)
            again = forge_plant(sprite, height, radius, seed=101, lod=lod, cache=None)
            pos = np.concatenate([p.mesh.positions for p in parts]).astype(np.float64)
            assert np.isfinite(pos).all()
            assert float(pos[:, 2].min()) == pytest.approx(0.0, abs=1e-3)
            assert abs(float(pos[:, 2].max()) - height) <= 0.03 * height
            span = max(np.ptp(pos[:, 0]), np.ptp(pos[:, 1]))
            assert abs(span - 2.0 * radius) <= 0.10 * 2.0 * radius
            assert sum(p.mesh.triangle_count for p in parts) <= triangle_budget_for_lod(lod)
            for part, twin in zip(parts, again, strict=True):
                part.validate()
                np.testing.assert_allclose(part.mesh.positions, twin.mesh.positions, atol=1e-4)
            if lod == LOD0:   # two seeds, two plants in flower: no clones
                other = forge_plant(sprite, height, radius, seed=202, lod=lod, cache=None)
                mine = _part(parts, FLOWER_PART).positions
                theirs = _part(other, FLOWER_PART).positions
                assert mine.shape != theirs.shape or not np.allclose(mine, theirs, atol=0.5)


# ── #971: the loose ends of #940 ────────────────────────────────────────────────────

def test_with_phase_refuses_a_vertex_count_that_does_not_divide() -> None:
    """#971 (2): ``with_phase`` returned the geometry UNPHASED when its vertex count did
    not split into one block per phase - every flower then opened on the first day."""
    from open_garden_planner.core.plant_forge.accents import with_phase
    from open_garden_planner.core.plant_forge.foliage import RawGeo, empty_geo

    seven = RawGeo(pos=np.zeros((7, 3), np.float32), nrm=np.tile([0.0, 0.0, 1.0], (7, 1)).astype(np.float32),
                   col=np.ones((7, 4), np.float32), uv=np.zeros((7, 2), np.float32),
                   tri=np.array([[0, 1, 2]], np.uint32))
    with pytest.raises(ValueError, match="7 vertices"):
        with_phase(seven, np.array([0.1, 0.5]))
    assert with_phase(empty_geo(), np.array([0.1])).vertex_count == 0
    assert with_phase(seven, np.zeros(0)).vertex_count == 7


@pytest.mark.parametrize("sprite", FLOWERING + tuple(
    SpriteRef("species", n) for n in ("lilac", "lavender", "dill", "chives", "rhododendron")),
    ids=lambda s: s.name)
def test_every_flower_and_far_patch_is_phased_at_every_lod(sprite: SpriteRef) -> None:
    """#971 (2): with ``with_phase`` raising, a builder that hands it a mismatched count
    fails loudly - so every flowering recipe, LOD and size builds, and its flowers part
    carries more than one phase (none open all at once)."""
    for height, radius in ((420.0, 180.0), (90.0, 30.0), (30.0, 12.0)):
        for lod in (LOD0, LOD1, LOD2):
            parts = forge_plant(sprite, height, radius, seed=5, lod=lod, cache=None)
            flowers = [p.mesh for p in parts if p.name == FLOWER_PART]
            if flowers and flowers[0].triangle_count >= 6:
                assert len(np.unique(flowers[0].uvs[:, 1])) > 1, (height, lod)


TENDER_BLOOMERS: tuple[SpriteRef, ...] = tuple(
    SpriteRef(group, name)
    for group, table in (("species", SPECIES_TRAITS), ("categories", CATEGORY_TRAITS))
    for name, traits in sorted(table.items())
    if traits.bloom_months and not traits.frost_hardy_bloom
)
#: A northern plan's frost-free season, and a southern one that runs over New Year.
FROST_PLACES = (
    (50.0, {"last_spring_frost": "05-15", "first_fall_frost": "10-01"}),
    (-35.0, {"last_spring_frost": "10-20", "first_fall_frost": "04-10"}),
)


@pytest.mark.parametrize("sprite", TENDER_BLOOMERS, ids=lambda s: s.name)
def test_a_tender_plant_opens_after_the_last_frost_and_fades_before_the_first(
    sprite: SpriteRef,
) -> None:
    """#971 (5): the frost gate stepped a tender plant's bloom 0 -> 1 on the last-frost
    day (orange, lemon, the fruit-tree and ground-cover categories) and 1 -> 0 on the first
    (marigold, dahlia, cosmos). The bloom now opens over the ``BLOOM_RAMP_DAYS`` after
    the last frost and fades over those before the first - inside the frost-free season
    only (the truth gate: no tender flower outside it), in both hemispheres."""
    from open_garden_planner.core.frost_dates import parse_frost

    step = 1.5 / BLOOM_RAMP_DAYS + 1e-6     # a smoothstep's steepest slope
    for latitude, frost in FROST_PLACES:
        previous = None
        for day in _days():
            bloom = evaluate_phenology(sprite, day, latitude_deg=latitude, frost_dates=frost).bloom
            last = parse_frost(frost["last_spring_frost"], day.year)
            first = parse_frost(frost["first_fall_frost"], day.year)
            assert last is not None and first is not None
            inside = (last <= day <= first) if last <= first else (day >= last or day <= first)
            if not inside:
                assert bloom == 0.0, (latitude, day)
            if previous is not None:
                assert abs(bloom - previous) <= step, (latitude, day, previous, bloom)
            previous = bloom


def test_one_place_states_what_a_plant_parts_uvs_carry() -> None:
    """#971 (3): UV.y is the sway phase of a leaf and the bloom (or ripening) phase of a
    flower (or fruit) - a contract the shaders and builders held by comments in three
    files. ``core.scene3d.mesh.UV_CONTRACT`` states it; every file that writes or reads a
    plant part's UV.y names it."""
    from pathlib import Path

    from open_garden_planner.core.scene3d import mesh

    contract = mesh.UV_CONTRACT
    assert {"foliage", "grass", "flowers", "fruits"} <= set(contract)
    assert "phase" in contract["foliage"][1] and "bloom" in contract["flowers"][1]
    root = Path(mesh.__file__).resolve().parents[2]
    for relative in ("core/plant_forge/accents.py", "core/scene3d/builders/plants.py",
                     "core/scene3d/wind.py", "ui/view3d/quick3d/qml/screen.vert",
                     "ui/view3d/quick3d/qml/foliage.vert", "ui/view3d/quick3d/qml/foliage_door.vert",
                     "ui/view3d/quick3d/qml/grass.vert", "ui/view3d/quick3d/qml/grass_door.vert",
                     "ui/view3d/quick3d/qml/flower_door.vert"):
        assert "UV_CONTRACT" in (root / relative).read_text(encoding="utf-8"), relative


# ── #972: a plant's flowers in proportion to the plant ──────────────────────────────

@pytest.mark.parametrize(("species", "height", "radius", "before"), [
    ("chives", 40.0, 15.0, 5_600), ("cosmos", 420.0, 180.0, 9_932),
    ("chamomile", 30.0, 30.0, 5_160), ("aster", 139.0, 28.0, 9_745), ("lilac", 174.0, 75.0, 9_800),
])
def test_a_small_plant_no_longer_carries_ten_times_its_own_triangles_in_flowers(
    species: str, height: float, radius: float, before: int,
) -> None:
    """#972: flowers were capped at 0.4 of the LOD's budget whatever the plant: a chives
    clump of 492 triangles carried 5,600 of flowers, a cosmos 9,932 on 924 (``before``,
    measured on the code before). Now at most the plant's own wood and foliage times its
    archetype's share, never under the LOD's floor."""
    from open_garden_planner.core.plant_forge.accents import (
        FLOWER_SHARE_OF_PLANT,
        FLOWER_TRIANGLES_FLOOR,
    )

    parts = forge_plant(SpriteRef("species", species), height, radius, seed=3, lod=LOD0, cache=None)
    own = sum(p.mesh.triangle_count for p in parts if p.name in (PART_WOOD, PART_FOLIAGE))
    flowers = _part(parts, FLOWER_PART).triangle_count
    share = FLOWER_SHARE_OF_PLANT[traits_for(SpriteRef("species", species)).archetype]
    assert 0 < flowers <= max(FLOWER_TRIANGLES_FLOOR[LOD0], share * own)
    assert flowers <= 0.5 * before


@pytest.mark.parametrize("sprite", FLOWERING + tuple(
    SpriteRef("species", n) for n in ("lilac", "rhododendron", "hydrangea", "chives", "geranium")),
    ids=lambda s: s.name)
def test_every_plants_flowers_keep_to_its_cap(sprite: SpriteRef) -> None:
    """#972: at LOD0 and LOD1, over three sizes, a plant's crown flowers and clusters stay
    within ``flower_triangle_cap`` of its own wood and foliage; a bulb's and a stemmed
    flower's builders place a bounded few of their own (24 scapes at most)."""
    from open_garden_planner.core.plant_forge.accents import flower_triangle_cap

    traits = traits_for(sprite)
    for height, radius in ((420.0, 180.0), (120.0, 45.0), (35.0, 15.0)):
        for lod in (LOD0, LOD1):
            parts = forge_plant(sprite, height, radius, seed=11, lod=lod, cache=None)
            own = sum(p.mesh.triangle_count for p in parts if p.name in (PART_WOOD, PART_FOLIAGE))
            flowers = sum(p.mesh.triangle_count for p in parts if p.name == FLOWER_PART)
            if traits.flower is not None and traits.flower.habit != "crown":
                assert flowers <= 0.4 * triangle_budget_for_lod(lod), (height, lod)
                continue
            assert flowers <= flower_triangle_cap(traits, lod, own), (height, lod, own, flowers)


def test_a_flower_cloud_keeps_its_share_of_the_budget() -> None:
    """#972 x #974: a plant that flowers before its leaves (the owner's flower cloud:
    cherry, plum, peach, magnolia, forsythia) is not capped by its own wood and foliage -
    in bloom its leaves are a tenth out and its flowers ARE its crown."""
    from open_garden_planner.core.plant_forge.accents import (
        FLOWER_BUDGET_SHARE,
        FLOWER_CLOUD_BUDGET_SHARE,
        flower_triangle_cap,
    )

    for name in PRECOCIOUS:
        traits = traits_for(SpriteRef("species", name))
        assert traits.flowers_on_wood, name
        # a blossom tree is a cloud (#974); the forsythia, a shrub, keeps the 0.4
        share = FLOWER_CLOUD_BUDGET_SHARE if traits.archetype == "canopy" else FLOWER_BUDGET_SHARE
        assert flower_triangle_cap(traits, LOD0, 100) == int(
            share * triangle_budget_for_lod(LOD0)), name
    for name in ("apple_tree", "pear_tree", "lilac"):    # flowering among their leaves
        traits = traits_for(SpriteRef("species", name))
        assert not traits.flowers_on_wood
        assert flower_triangle_cap(traits, LOD0, 100) < FLOWER_BUDGET_SHARE * triangle_budget_for_lod(LOD0)


# ── #974: flowers from close by, and the owner's flower cloud ───────────────────────

def test_a_forsythias_twigs_are_thin_young_olive_shoots() -> None:
    """#974: the twigs that tie a forsythia's flowers to its stems read as dark spoke
    bursts from 3 m - bark-coloured and 0.2 cm. They are young shoots: olive (hue
    between yellow-green and green, lighter than the bark) and at most 0.12 cm."""
    sprite = SpriteRef("species", "forsythia")
    traits = traits_for(sprite)
    parts = forge_plant(sprite, 174.0, 76.5, seed=7, lod=LOD0, cache=None)
    flowers = _part(parts, FLOWER_PART)
    bark = np.asarray(bark_linear_rgba(traits.branching)[:3], dtype=np.float32)
    assert not (np.abs(flowers.colors[:, :3] - bark[None, :]).max(axis=1) < 1e-4).any()
    from open_garden_planner.core.plant_forge.accents import TWIG_RADIUS_CM, young_shoot_linear_rgba

    def linear_to_srgb(v: float) -> float:
        return 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1.0 / 2.4) - 0.055

    shoot = young_shoot_linear_rgba(traits)
    is_twig = np.abs(flowers.colors[:, :3] - np.asarray(shoot[:3], np.float32)[None, :]).max(axis=1) < 1e-4
    assert is_twig.sum() >= 100
    srgb = [linear_to_srgb(v) for v in shoot[:3]]
    hue, _, value = colorsys.rgb_to_hsv(*srgb)
    assert 55.0 <= hue * 360.0 <= 100.0, hue * 360.0
    assert value > max(linear_to_srgb(v) for v in bark)
    assert TWIG_RADIUS_CM <= 0.12


@pytest.mark.parametrize("species", ["cherry_tree", "plum_tree", "currant"])
def test_a_wedge_flower_shades_as_one_disc(species: str) -> None:
    """#974: a fruit tree's spur blossom draws one triangle a petal, and each petal took
    its own face's normal: from 3 m a spur read as a faceted pinwheel or shredded paper.
    A wedge flower shades as ONE gently domed disc - every petal vertex's normal within
    a few degrees of the flower's own - measured on the forged part (after
    ``_clamp_accent_geo`` re-checks the flat faces)."""
    sprite = SpriteRef("species", species)
    parts = forge_plant(sprite, 300.0, 120.0, seed=7, lod=LOD0, cache=None)
    mesh = _part(parts, FLOWER_PART)
    # a cloud flower's bark twig shares its phase: leave the twigs out
    bark = np.asarray(bark_linear_rgba(traits_for(sprite).branching)[:3], dtype=np.float32)
    petal = np.abs(mesh.colors[:, :3] - bark[None, :]).max(axis=1) >= 1e-4
    phase = mesh.uvs[petal, 1]
    normals = mesh.normals[petal].astype(np.float64)
    worst = []
    for value in np.unique(phase)[:60]:
        n = normals[phase == value]
        mean = n.mean(axis=0)
        mean /= np.linalg.norm(mean)
        worst.append(float(np.degrees(np.arccos(np.clip(n @ mean, -1.0, 1.0))).max()))
    assert len(worst) >= 30
    assert float(np.median(worst)) <= 7.0, np.median(worst)     # 13-15 degrees before


@pytest.mark.parametrize(("species", "height", "radius"), [
    ("lilac", 243.0, 88.2), ("rhododendron", 123.9, 62.0), ("geranium", 38.0, 20.0),
])
def test_flower_clusters_stand_in_the_crowns_top_half_and_a_lilacs_are_cones(
    species: str, height: float, radius: float,
) -> None:
    """#974: a lilac's, rhododendron's or pelargonium's clusters read as berry bunches:
    spread over the whole crown's shell, florets of one size round a squat dome. A
    cluster stands in the crown's top half; a lilac's panicle is an upright cone about
    twice as tall as it is wide (one phase = one cluster)."""
    parts = forge_plant(SpriteRef("species", species), height, radius, seed=7, lod=LOD0, cache=None)
    mesh = _part(parts, FLOWER_PART)
    foliage = _part(parts, PART_FOLIAGE).positions
    middle = float(foliage[:, 2].min() + 0.5 * np.ptp(foliage[:, 2]))
    phase, pos = mesh.uvs[:, 1], mesh.positions.astype(np.float64)
    ratios, centres = [], []
    for value in np.unique(phase):
        head = pos[phase == value]
        centre = head.mean(axis=0)
        centres.append(float(centre[2]))
        width = 2.0 * float(np.hypot(*(head[:, :2] - centre[:2]).T).max())
        ratios.append(float(np.ptp(head[:, 2])) / width)
    # before: 35-40 % of the clusters' centres below the crown's middle
    assert float(np.mean(np.asarray(centres) < middle)) == 0.0, (centres, middle)
    if species == "lilac":
        assert 1.5 <= float(np.median(ratios)) <= 2.6, np.median(ratios)


def test_a_magnolias_tepals_are_spoons_curled_into_a_goblet_not_paper_fans() -> None:
    """#974: a magnolia's flowers read as paper fans from 3 m: fan petals, narrow at the
    foot and widest at a straight tip, lit like a sheet. Its tepals are spoons - widest
    past their middle, to a single rounded point - curled in toward the flower's axis,
    lit as a thin sheet like an open petal."""
    flower = replace(traits_for(SpriteRef("species", "magnolia")).flower, disc_radius=0.0)
    assert flower.tepal
    geo = flowers_geo(flower, "pink", np.zeros((1, 3)), np.array([[0.0, 0.0, 1.0]]),
                      np.full(1, 8.0), np.random.default_rng(2), lod=LOD0)
    half = len(geo.pos) // 2
    tepals = geo.pos[:half].reshape(-1, 4, 3).astype(np.float64)      # base, left, tip, right
    for base, left, tip, right in tepals:
        axis = tip - base
        length = float(np.linalg.norm(axis))
        widest = 0.5 * (left + right)
        at = float((widest - base) @ axis) / length ** 2
        assert 0.4 <= at <= 0.7, at                                    # widest past the middle
        assert float(np.linalg.norm(left - right)) >= 0.45 * length    # a spoon, not a strap
        assert np.hypot(*widest[:2]) < np.hypot(*(base + at * axis)[:2])   # its edges curl in
    # a thin sheet lit like its inside (with its outside's own normal the shade side went
    # dark mauve, hue 245 - round 1 of the look)
    np.testing.assert_allclose(geo.nrm[:half], geo.nrm[half:])


def test_the_owners_flower_cloud_shares() -> None:
    """#974, the owner's decision of 2026-11-19: a blossom tree in bloom reads as a flower
    cloud, a little exaggerated on purpose. Its leaves out in bloom (share of leaf area):
    cherry 0.10 (was 0.18), plum 0.08 (0.12), peach 0.07 (0.10), magnolia 0.06 (0.08),
    forsythia 0.05 (0.06); its spurs cover 0.45 of its crown's surface (was 0.30)."""
    shares = {name: traits_for(SpriteRef("species", name)).bloom_leaf_density for name in PRECOCIOUS}
    assert shares == {"magnolia": 0.06, "forsythia": 0.05, "peach_tree": 0.07,
                      "plum_tree": 0.08, "cherry_tree": 0.10}
    for name in ("cherry_tree", "plum_tree", "peach_tree"):
        assert traits_for(SpriteRef("species", name)).flower.cover == 0.45   # type: ignore[union-attr]
    assert traits_for(SpriteRef("species", "apple_tree")).flower.cover == 0.30   # type: ignore[union-attr]


@pytest.mark.parametrize("species", ["apple_tree", "pear_tree"])
def test_apple_and_pear_flower_among_half_their_leaves_on_their_leaves(species: str) -> None:
    """#974: apple and pear flower among leaves still unfolding - at half their leaf area
    while they flower (the owner's suggestion, judged on an A/B), held and unfolded by the
    precocious rule, and with no step of more than 0.1 a day; their flowers stay on the
    crown's leaves (``flowers_on_wood`` is false) and their cap is their own triangles'."""
    sprite = SpriteRef("species", species)
    traits = traits_for(sprite)
    assert traits.bloom_leaf_density == 0.5 and not traits.flowers_on_wood
    assert evaluate_phenology(sprite, datetime.date(2026, 4, 20), latitude_deg=50.0).leaf_density == 0.5
    assert evaluate_phenology(sprite, datetime.date(2026, 7, 15), latitude_deg=50.0).leaf_density == 1.0
    previous = None
    for day in _days():
        density = evaluate_phenology(sprite, day, latitude_deg=50.0).leaf_density
        if previous is not None:
            assert abs(density - previous) <= 0.1, day
        previous = density


# ── #1243: sculpted close-view bulb flowers (tulip, crocus, daffodil) ───────────────

SCULPTED_BULBS: tuple[str, ...] = ("tulip", "crocus", "daffodil")


def _raw_sculpted_flower(
    species: str, *, facing: tuple[float, float, float] | None = None, seed: int = 7,
) -> tuple[object, object, object, np.ndarray]:
    """One raw (unfitted) sculpted LOD0 flower unit at the origin, with its scape."""
    sprite = SpriteRef("species", species)
    flower = traits_for(sprite).flower
    assert flower is not None
    kind = sculpted_bulb_kind(species, flower)
    assert kind == species
    layout = bulb_flower_layout(kind, flower)
    up = (np.array([0.0, 0.0, 1.0]) if facing is None
          else np.asarray(facing, dtype=np.float64) / np.linalg.norm(facing))
    geo = sculpted_bulb_units_geo(
        kind, flower, str(traits_for(sprite).blossom_spec or "white"),
        azimuths=np.array([0.0]), reaches=np.array([0.0]),
        radii=np.array([flower.radius_cm]), facings=up[None, :],
        top_heights=np.array([20.0]), phases=np.array([0.5]),
        rng=np.random.default_rng(seed), radius_cm=10.0, scape_radius=0.3,
        scape_sides=layout.scape_sides, stem_color=(0.2, 0.15, 0.1, 1.0),
    )
    return geo, layout, flower, up


@pytest.mark.parametrize("species", SCULPTED_BULBS)
def test_sculpted_bulb_cost_is_shared_with_generation_tiny_and_max(species: str) -> None:
    """#1243: one whole-unit count helper (both faces, scape and centre) matches every
    generated unit at every LOD, for a tiny one-flower clump and the 24-flower cap."""
    sprite = SpriteRef("species", species)
    traits = traits_for(sprite)
    flower = traits.flower
    assert flower is not None
    kind = sculpted_bulb_kind(species, flower)
    assert kind == species
    layout = bulb_flower_layout(kind, flower)
    if kind == "daffodil":
        assert layout.rings == (flower.petals,) == (6,)
        assert layout.corona_sides == 8 and layout.corona_segments == 3
        assert layout.centre_sides == 8
    else:
        assert layout.rings == (3, 3)
        assert layout.corona_sides == 0 and layout.centre_sides == 4
    assert layout.petal_count == flower.petals == 6
    assert layout.tepal_vertices == 2 * 3 * (layout.tepal_segments + 1)
    assert layout.tepal_triangles == 2 * 4 * layout.tepal_segments
    assert layout.vertices == (
        layout.scape_vertices + layout.petal_count * layout.tepal_vertices
        + layout.centre_vertices
    )
    assert layout.triangles == (
        layout.scape_triangles + layout.petal_count * layout.tepal_triangles
        + layout.centre_triangles
    )
    assert bulb_unit_geometry(kind, flower, LOD0) == (layout.triangles, layout.vertices)
    assert bulb_unit_geometry(kind, flower, LOD1)[0] < layout.triangles

    for height, radius, wanted in ((15.0, 4.0, 1), (60.0, 200.0, BULB_FLOWERS_MAX)):
        assert bulb_flower_count(radius, flower.radius_cm, flower.cover) == wanted
        assert wanted == 1 or wanted == 24
        for lod in (LOD0, LOD1, LOD2):
            parts = forge_plant(sprite, height, radius, seed=7, lod=lod, cache=None)
            flowers = _part(parts, FLOWER_PART)
            unit_tris, unit_verts = bulb_unit_geometry(kind, flower, lod)
            assert flowers.triangle_count == wanted * unit_tris, (lod, wanted)
            assert flowers.vertex_count == wanted * unit_verts, (lod, wanted)
            assert sum(p.mesh.triangle_count for p in parts) <= triangle_budget_for_lod(lod)
            pos = np.concatenate([p.mesh.positions for p in parts]).astype(np.float64)
            assert float(pos[:, 2].min()) == pytest.approx(0.0, abs=1e-3)
            assert abs(float(pos[:, 2].max()) - height) <= 0.03 * height
            assert float(np.hypot(flowers.positions[:, 0], flowers.positions[:, 1]).max()) <= (
                radius * 1.04 + 1e-3
            )
    # one tiny flower unit has exactly the layout topology
    raw = _raw_sculpted_flower(species)[0]
    assert raw.vertex_count == layout.vertices and raw.triangle_count == layout.triangles


def test_sculpted_bulb_over_budget_falls_back_to_old_path() -> None:
    """#1243 review P0: a recipe whose sculpted LOD0 unit cannot fit the plant budget
    falls back to the economical petal patch plus straight scapes, using the same
    shared unit cost to make the decision."""
    from open_garden_planner.core.plant_forge import build_forged_grass
    from open_garden_planner.core.plant_forge.budget import frustum_triangle_count

    sprite = SpriteRef("species", "daffodil")
    base = traits_for(sprite)
    assert base.flower is not None
    custom_flower = replace(base.flower, petals=30)
    custom = replace(base, flower=custom_flower)
    height, radius = 60.0, 200.0
    n = bulb_flower_count(radius, custom_flower.radius_cm, custom_flower.cover)
    assert n == BULB_FLOWERS_MAX == 24
    kind = sculpted_bulb_kind(sprite.name, custom_flower)
    assert kind == "daffodil"
    unit_tris, _unit_verts = bulb_unit_geometry(kind, custom_flower, LOD0, scape_sides=5)
    old_unit = flower_triangles(custom_flower, LOD0) + frustum_triangle_count(1, 5)
    assert unit_tris > old_unit
    parts = build_forged_grass(custom, height, radius, seed=7, lod=LOD0)
    flowers = _part(parts, FLOWER_PART)
    total = sum(p.mesh.triangle_count for p in parts)
    assert flowers.triangle_count == n * old_unit == 1_680
    assert total <= triangle_budget_for_lod(LOD0)
    fixed_cost = total - flowers.triangle_count
    assert fixed_cost > 0
    assert fixed_cost + n * unit_tris > triangle_budget_for_lod(LOD0)


@pytest.mark.parametrize("species", ["tulip", "crocus"])
def test_goblet_two_staggered_overlapping_rings_and_signed_cross_section(species: str) -> None:
    """#1243: two staggered rings of overlapping curved tepals, signed cup depth with a
    centre ridge, widening middle, and a rim that curls in (tulip) or opens (crocus)."""
    geo, layout, flower, _up = _raw_sculpted_flower(species)
    arr = geo.pos.astype(np.float64).reshape(layout.vertices, 3)
    base = arr[:layout.scape_vertices][-layout.scape_sides:].mean(axis=0)
    segs = layout.tepal_segments
    v_face = 3 * (segs + 1)
    mid = segs // 2
    assert layout.rings == (3, 3)
    widths_by_ring: list[np.ndarray] = []
    centres_by_ring: list[list[float]] = []
    top_by_ring: list[float] = []
    tip_ratios: list[float] = []
    for ring_index, n_petals in enumerate(layout.rings):
        first = 0 if ring_index == 0 else layout.rings[0]
        sector = 2.0 * math.pi / n_petals
        petal_widths: list[np.ndarray] = []
        petal_centres: list[float] = []
        for p in range(first, first + n_petals):
            start = layout.scape_vertices + p * layout.tepal_vertices
            front = arr[start:start + v_face].reshape(segs + 1, 3, 3)
            rel = front - base
            radial = np.hypot(rel[..., 0], rel[..., 1])
            angles = np.arctan2(rel[..., 1], rel[..., 0])
            width = np.abs((angles[:, 2] - angles[:, 0] + math.pi) % (2.0 * math.pi) - math.pi)
            petal_widths.append(width)
            assert float(radial[mid, 1] - 0.5 * (radial[mid, 0] + radial[mid, 2])) > (
                0.02 * flower.radius_cm
            ), (species, ring_index, p)   # centre ridge + cupped edges, signed positive
            assert radial[mid, 1] > radial[mid, 0] and radial[mid, 1] > radial[mid, 2]
            petal_centres.append(float(angles[mid, 1]))
            profile = radial[:, 1]
            tip_ratios.append(float(profile[-1] / profile.max()))
            if species == "tulip":
                assert profile[-1] < 0.99 * profile.max()   # rim curls inward
            else:
                assert profile[-1] > 1.05 * profile[mid]    # rim opens outward
            assert profile[-1] > 0.0
            top_by_ring.append(float(front[:, 1, 2].max()))
        mean_width = np.mean(np.stack(petal_widths), axis=0)
        assert float(mean_width.max()) > sector   # neighbours overlap in angle
        assert float(mean_width[0]) < 0.55 * float(mean_width.max())  # narrow foot
        assert float(mean_width[-1]) < 0.75 * float(mean_width.max())  # tapered tip
        widths_by_ring.append(mean_width)
        centres_by_ring.append(sorted(c % (2.0 * math.pi) for c in petal_centres))
    # outer ring wider, inner ring taller and staggered half a sector
    assert float(widths_by_ring[0].max()) > 1.05 * float(widths_by_ring[1].max())
    outer_top = top_by_ring[:3]
    inner_top = top_by_ring[3:]
    assert float(np.mean(inner_top)) > float(np.mean(outer_top))
    half_sector = math.pi / 3.0
    for centre in centres_by_ring[1]:
        distance = min(
            abs((centre - outer - half_sector + math.pi) % (2.0 * math.pi) - math.pi)
            for outer in centres_by_ring[0]
        )
        assert distance < math.radians(9.0), distance
    # seeded opening varies the rim a little, deterministically
    other = _raw_sculpted_flower(species, seed=19)[0]
    other_arr = other.pos.astype(np.float64).reshape(layout.vertices, 3)
    p0 = arr[layout.scape_vertices:layout.scape_vertices + v_face].reshape(segs + 1, 3, 3)
    p1 = other_arr[layout.scape_vertices:layout.scape_vertices + v_face].reshape(segs + 1, 3, 3)
    r0 = np.hypot(*(p0[:, 1, :2] - base[:2]).T)
    r1 = np.hypot(*(p1[:, 1, :2] - base[:2]).T)
    assert abs(float(r0.max() - r1.max())) > 0.01
    again = _raw_sculpted_flower(species)[0]
    np.testing.assert_array_equal(geo.pos, again.pos)
    assert not np.array_equal(geo.pos, other.pos)


def test_daffodil_open_trumpet_and_bent_scape_attachment() -> None:
    """#1243: the daffodil's hollow trumpet opens and flares above the petal plane; its
    upper scape bends into the face axis and its top ring is exactly the flower base."""
    facing = np.array([0.94, 0.12, 0.32])
    facing /= np.linalg.norm(facing)
    geo, layout, flower, up = _raw_sculpted_flower("daffodil", facing=tuple(facing))
    arr = geo.pos.astype(np.float64).reshape(layout.vertices, 3)
    nrm = geo.nrm.astype(np.float64).reshape(layout.vertices, 3)
    base = arr[:layout.scape_vertices][-layout.scape_sides:].mean(axis=0)
    top_ring = arr[layout.scape_vertices - layout.scape_sides:layout.scape_vertices]
    np.testing.assert_allclose((top_ring - base) @ up, 0.0, atol=1e-5)
    assert np.allclose(np.linalg.norm(top_ring - base, axis=1), 0.3 * 0.78, atol=1e-5)
    # scape root and middle ring: the quadratic bends gently towards the face axis;
    # the daffodil's horizontal trumpet meets the stalk over one smooth arc (#1243 P1).
    root = arr[:layout.scape_sides].mean(axis=0)
    middle = arr[layout.scape_sides:2 * layout.scape_sides].mean(axis=0)
    offset = middle - 0.5 * (root + base)
    assert float(np.linalg.norm(offset)) > 0.02 * float(np.linalg.norm(base - root))
    u_root = middle - root
    u_top = base - middle
    u_root /= np.linalg.norm(u_root)
    u_top /= np.linalg.norm(u_top)
    elbow_deg = math.degrees(math.acos(float(np.clip(u_root @ u_top, -1.0, 1.0))))
    assert elbow_deg < 20.0, elbow_deg
    assert float(np.linalg.norm((middle - root) - np.dot(middle - root, base - root) /
                                np.dot(base - root, base - root) * (base - root))) < 2.5
    assert float(root[2]) < float(base[2]) and float(base[2] - root[2]) > 1.0

    petals_start = layout.scape_vertices
    corona_start = petals_start + layout.petal_count * layout.tepal_vertices
    sides = layout.corona_sides
    wall_n = sides * (layout.corona_segments + 1)
    outer = arr[corona_start:corona_start + wall_n].reshape(-1, sides, 3)
    inner_start = corona_start + wall_n
    inner_nrm = nrm[inner_start:inner_start + wall_n].reshape(-1, sides, 3)
    floor_start = inner_start + wall_n
    floor = arr[floor_start:floor_start + sides + 1]
    cap = arr[floor_start + sides + 1:floor_start + 2 * (sides + 1)]
    depth = flower.radius_cm * flower.disc_depth
    cap_centre = cap[sides]
    expected_base = cap_centre + up * (0.035 * depth)
    np.testing.assert_allclose(base, expected_base, atol=1e-5)   # centre-to-scape attachment
    rel = outer - base
    proj = rel @ up
    radial_vec = rel - proj[..., None] * up[None, None, :]
    radii = np.linalg.norm(radial_vec, axis=-1).mean(axis=1)
    heights = proj.mean(axis=1)
    assert radii[-1] > 2.0 * radii[0]          # flared mouth over a short throat
    assert heights[-1] > heights[0] + 0.4 * flower.radius_cm
    assert float(heights[-1]) == pytest.approx(0.98 * depth, abs=0.03)
    petal_pts = arr[petals_start:corona_start]
    petal_proj = (petal_pts - base) @ up
    assert float(heights[-1]) > float(petal_proj.max()) + 0.25 * flower.radius_cm
    # inner wall faces the hollow centre; the cavity along the axis is empty
    unit_radial = radial_vec / np.maximum(
        np.linalg.norm(radial_vec, axis=-1, keepdims=True), 1e-12
    )
    assert float(np.mean((inner_nrm * unit_radial).sum(axis=-1))) < -0.2
    floor_h = float((floor[sides] - base) @ up)
    head = arr[petals_start:]
    rel_h = head - base
    proj_h = rel_h @ up
    radial_h = np.linalg.norm(rel_h - proj_h[:, None] * up[None, :], axis=1)
    cavity = (proj_h > floor_h + 0.08 * depth) & (proj_h < 0.92 * depth)
    assert np.all(radial_h[cavity] > 0.30 * radii[0])
    # centre ridge and petal edges: soft forward cup depth
    segs = layout.tepal_segments
    v_face = 3 * (segs + 1)
    front = arr[petals_start:petals_start + v_face].reshape(segs + 1, 3, 3)
    proj_p = (front - base) @ up
    assert np.all(proj_p[1:-1, 1] > proj_p[1:-1, 0])
    assert np.all(proj_p[1:-1, 1] > proj_p[1:-1, 2])


@pytest.mark.parametrize("species", SCULPTED_BULBS)
def test_sculpted_bulb_phase_winding_colours_and_normals(species: str) -> None:
    """#1243: one phase covers a flower's scape, both faces and centre; petals are
    double-sided; colours stay in the plant palette gate; normals are bent unit vectors."""
    sprite = SpriteRef("species", species)
    traits = traits_for(sprite)
    flower = traits.flower
    assert flower is not None
    kind = sculpted_bulb_kind(species, flower)
    assert kind == species
    layout = bulb_flower_layout(kind, flower)
    n = bulb_flower_count(10.0, flower.radius_cm, flower.cover)
    parts = forge_plant(sprite, 50.0, 10.0, seed=7, lod=LOD0, cache=None)
    flowers = _part(parts, FLOWER_PART)
    phase = flowers.uvs[:, 1]
    tri_phase = phase[flowers.indices]
    assert float(np.abs(tri_phase - tri_phase[:, :1]).max()) == 0.0
    assert float(np.abs(flowers.uvs[:, 0]).max()) == 0.0
    assert float(phase.min()) >= 0.0 and float(phase.max()) < 1.0
    blocks = phase.reshape(n, layout.vertices)
    np.testing.assert_allclose(blocks, np.broadcast_to(blocks[:, :1], blocks.shape), atol=1e-6)
    assert len(np.unique(np.round(blocks[:, 0], 5))) >= 3
    assert float(blocks[:, 0].max() - blocks[:, 0].min()) > 0.5

    raw = forge_plant(sprite, 50.0, 10.0, seed=7, lod=LOD0, cache=None)
    raw_flowers = _part(raw, FLOWER_PART)
    colours = raw_flowers.colors.astype(np.float64).reshape(n, layout.vertices, 4)
    head_cols = colours[:, layout.scape_vertices:, :3]
    assert float(head_cols.min()) >= 0.019
    assert float(head_cols.max()) <= 0.90 + 1e-6
    norms = np.linalg.norm(raw_flowers.normals.astype(np.float64), axis=1)
    np.testing.assert_allclose(norms, 1.0, atol=1e-3)
    # head triangles face with their vertex normals (no black backs), both windings show
    tri = raw_flowers.indices
    offsets = tri % layout.vertices
    head_tri = tri[(offsets >= layout.scape_vertices).all(axis=1)]
    assert len(head_tri) > 0
    pts = raw_flowers.positions.astype(np.float64)
    cross = np.cross(pts[head_tri[:, 1]] - pts[head_tri[:, 0]],
                     pts[head_tri[:, 2]] - pts[head_tri[:, 0]])
    area = np.linalg.norm(cross, axis=1)
    normal_geo = cross / np.maximum(area[:, None], 1e-12)
    avg_n = raw_flowers.normals.astype(np.float64)[head_tri].mean(axis=1)
    avg_n /= np.maximum(np.linalg.norm(avg_n, axis=1, keepdims=True), 1e-12)
    dots = (normal_geo * avg_n).sum(axis=1)
    assert float(np.mean(dots)) > 0.5 and float(dots.min()) > 0.1

    # raw single flower: every petal front face has its reversed twin (two-sided winding)
    geo, layout1, flower1, _up = _raw_sculpted_flower(species)
    raw_pos = geo.pos.astype(np.float64)
    raw_tri = geo.tri
    groups: dict[tuple, list[tuple[int, int, int]]] = {}
    rounded = np.round(raw_pos, 5)
    for a, b, c in raw_tri:
        key = tuple(sorted((tuple(rounded[a]), tuple(rounded[b]), tuple(rounded[c]))))
        groups.setdefault(key, []).append((int(a), int(b), int(c)))
    paired = 0
    for triples in groups.values():
        if len(triples) < 2:
            continue
        coords = [tuple(rounded[i]) for i in triples[0]]
        if any(
            [tuple(rounded[i]) for i in triple] == coords[::-1]
            for triple in triples[1:]
        ):
            paired += len(triples) // 2
    petal_pairs = layout1.petal_count * (layout1.tepal_triangles // 2)
    wall_pairs = (2 * layout1.corona_sides * layout1.corona_segments
                  if layout1.corona_sides > 0 else 0)
    assert paired >= petal_pairs + wall_pairs, (paired, petal_pairs, wall_pairs)
    # linear colour gradient along each front tepal's centre rail
    segs = layout1.tepal_segments
    v_face = 3 * (segs + 1)
    for p in range(layout1.petal_count):
        start = layout1.scape_vertices + p * layout1.tepal_vertices
        col = geo.col[start:start + v_face].astype(np.float64).reshape(segs + 1, 3, 4)
        centre_luma = col[:, 1, :3] @ np.array([0.2126, 0.7152, 0.0722])
        assert float(centre_luma[-1]) > float(centre_luma[0]) + 0.005
        assert float(np.ptp(centre_luma)) > 0.01


@pytest.mark.parametrize("species", SCULPTED_BULBS)
def test_sculpted_bulb_facing_lod1_match_units_and_bounds(species: str, monkeypatch) -> None:
    """#1243: coherent facing, identical LOD0/LOD1 facing, the cheaper LOD1 layout,
    the LOD2 colour cue, measured top, residual neck and strap leaves clearly lower."""
    from open_garden_planner.core.plant_forge import herbaceous as hb

    sprite = SpriteRef("species", species)
    traits = traits_for(sprite)
    flower = traits.flower
    assert flower is not None
    kind = sculpted_bulb_kind(species, flower)
    assert kind == species
    layout = bulb_flower_layout(kind, flower)

    az = np.linspace(0.0, 2.0 * math.pi, 12, endpoint=False)
    facings = bulb_flower_facings(kind, flower, az, np.random.default_rng(7))
    again = bulb_flower_facings(kind, flower, az, np.random.default_rng(7))
    np.testing.assert_allclose(facings, again, atol=1e-12)
    np.testing.assert_allclose(np.linalg.norm(facings, axis=1), 1.0, atol=1e-6)
    out = np.column_stack([np.cos(az), np.sin(az), np.zeros(len(az))])
    if kind == "daffodil":
        assert float(np.mean((facings * out).sum(axis=1))) > 0.75
        assert 0.05 <= float(facings[:, 2].mean()) <= 0.35
    else:
        assert float(facings[:, 2].min()) > 0.90
        mean_xy = facings[:, :2].mean(axis=0)
        assert float(np.linalg.norm(mean_xy)) > 0.05   # clump leans together

    captured: list[np.ndarray] = []
    lod1_facing: list[np.ndarray] = []
    real_facings = hb.bulb_flower_facings
    real_flowers = hb.flowers_geo

    def spy_facings(kind_, flower_, az_, rng_):
        arr = real_facings(kind_, flower_, az_, rng_)
        captured.append(np.asarray(arr).copy())
        return arr

    def spy_flowers(flower_, spec_, centers_, facing_, radii_, rng_, *, lod=0, phase=None):
        lod1_facing.append(np.asarray(facing_).copy())
        return real_flowers(flower_, spec_, centers_, facing_, radii_, rng_, lod=lod, phase=phase)

    monkeypatch.setattr(hb, "bulb_flower_facings", spy_facings)
    monkeypatch.setattr(hb, "flowers_geo", spy_flowers)
    height, radius, seed = 50.0, 10.0, 7
    parts = {
        lod: forge_plant(sprite, height, radius, seed=seed, lod=lod, cache=None)
        for lod in (LOD0, LOD1, LOD2)
    }
    assert len(captured) == 2 and len(lod1_facing) == 1
    np.testing.assert_allclose(captured[0], captured[1], atol=1e-6)
    np.testing.assert_allclose(lod1_facing[0], captured[1], atol=1e-6)
    n = bulb_flower_count(radius, flower.radius_cm, flower.cover)
    for lod in (LOD0, LOD1, LOD2):
        unit_tris, unit_verts = bulb_unit_geometry(kind, flower, lod)
        fl = _part(parts[lod], FLOWER_PART)
        assert fl.triangle_count == n * unit_tris
        assert fl.vertex_count == n * unit_verts
        pos = np.concatenate([p.mesh.positions for p in parts[lod]]).astype(np.float64)
        assert float(pos[:, 2].min()) == pytest.approx(0.0, abs=1e-3)
        assert float(pos[:, 2].max()) == pytest.approx(height, abs=1e-3)
        span = max(float(np.ptp(pos[:, 0])), float(np.ptp(pos[:, 1])))
        assert abs(span - 2.0 * radius) <= 0.10 * 2.0 * radius
        leaves = _part(parts[lod], PART_FOLIAGE)
        leaf_top = float(leaves.positions[:, 2].max())
        assert 0.40 * height <= leaf_top <= BULB_LEAF_TOP * height + 1e-3
        wood = _part(parts[lod], PART_WOOD)
        if lod == LOD2:
            assert float(wood.positions[:, 2].max()) <= 0.10 * height
        else:
            assert float(wood.positions[:, 2].max()) <= BULB_NECK * height * 1.05
    # the scapes live in the flowers part, coloured as stems; the wood is only the neck
    stem = np.asarray(bark_linear_rgba(traits.branching)[:3], dtype=np.float32)
    fl0 = _part(parts[LOD0], FLOWER_PART)
    is_stem = np.abs(fl0.colors[:, :3] - stem[None, :]).max(axis=1) < 1e-4
    assert int(is_stem.sum()) >= n * layout.scape_vertices
    assert _part(parts[LOD0], PART_WOOD).vertex_count == 2 * layout.scape_sides
    # LOD2 keeps its far colour cue inside the flowers part
    assert _part(parts[LOD2], FLOWER_PART).triangle_count == n * bulb_unit_geometry(
        kind, flower, LOD2
    )[0]
    # bullet: LOD0 unit heights are staggered; one tallest flower holds the measured top
    blocks = fl0.positions.astype(np.float64).reshape(n, layout.vertices, 3)
    tops = blocks[:, :, 2].max(axis=1)
    assert float(tops.max()) == pytest.approx(height, abs=1e-3)
    if n > 1:
        assert int(np.sum(tops >= height - 1e-2)) == 1
        assert float(tops.min()) < height * 0.99


def test_crocus_is_short_and_grounded_within_the_users_dimensions() -> None:
    """#1243: the crocus cup is a short goblet (tulip is a deeper one), its flower stays
    small against a 15 cm clump, and every vertex is grounded and inside the plan size."""
    results = {}
    for species in ("crocus", "tulip"):
        geo, layout, flower, _up = _raw_sculpted_flower(species)
        head = geo.pos.astype(np.float64)[layout.scape_vertices:]
        extent = float(head[:, 2].max() - head[:, 2].min())
        results[species] = (extent, flower.radius_cm)
        parts = forge_plant(SpriteRef("species", species), 15.0, 4.0, seed=7,
                            lod=LOD0, cache=None)
        fl = _part(parts, FLOWER_PART)
        pos = fl.positions.astype(np.float64)
        assert float(pos[:, 2].min()) >= -1e-4
        assert float(pos[:, 2].max()) == pytest.approx(15.0, abs=1e-3)
        assert float(np.hypot(pos[:, 0], pos[:, 1]).max()) <= 4.0 * 1.04 + 1e-3
    assert results["crocus"][0] <= 1.15 * results["crocus"][1]
    assert results["tulip"][0] >= 1.40 * results["tulip"][1]
    crocus = forge_plant(SpriteRef("species", "crocus"), 15.0, 4.0, seed=7,
                         lod=LOD0, cache=None)
    crocus_fl = _part(crocus, FLOWER_PART).positions.astype(np.float64)
    _, _, crocus_flower, _ = _raw_sculpted_flower("crocus")
    layout = bulb_flower_layout("crocus", crocus_flower)
    crocus_head = crocus_fl.reshape(-1, layout.vertices, 3)[0, layout.scape_vertices:]
    assert float(np.ptp(crocus_head[:, 2])) <= 0.22 * 15.0


def _bulb_stage_dates(sprite: SpriteRef, latitude: float) -> dict[str, datetime.date]:
    """The six seasonal stages for a spring bulb from the shared phenology."""
    days = list(_days())
    states = {day: evaluate_phenology(sprite, day, latitude_deg=latitude) for day in days}
    bloom_days = [day for day in days if states[day].bloom > 0.0]
    full_days = [day for day in bloom_days if states[day].bloom >= 1.0 - 1e-9]
    leaf_days = [day for day in days if states[day].leaf_density >= 0.99]
    after_full = full_days[-1]
    return {
        "dormant": leaf_days[0] - datetime.timedelta(days=30),
        "first_bloom": bloom_days[0],
        "half_bloom": min(bloom_days, key=lambda d: abs(states[d].bloom - 0.5)),
        "full_bloom": full_days[len(full_days) // 2],
        "foliage_only": next(
            day for day in days
            if day > after_full and states[day].bloom == 0.0 and states[day].leaf_density >= 0.99
        ),
        "late_summer": leaf_days[-1] + datetime.timedelta(days=25),
    }


@pytest.mark.parametrize("species", SCULPTED_BULBS)
@pytest.mark.parametrize("latitude", [50.0, -35.0])
def test_sculpted_bulbs_hold_their_seasonal_stages_at_every_lod(
    species: str, latitude: float,
) -> None:
    """#1243: dormant, first bloom, half, full, foliage-only and late summer in both
    hemispheres; the shape is the seasonless forged one at every LOD. Out of bloom no
    bare scape exists anywhere: scapes live in the flowers part with one phase per
    flower, wood is only the residual neck, and the leaf-only plant stands at 40-60% of
    its height inside the 14-day fade."""
    sprite = SpriteRef("species", species)
    traits = traits_for(sprite)
    flower = traits.flower
    assert flower is not None
    kind = sculpted_bulb_kind(species, flower)
    assert kind == species
    stages = _bulb_stage_dates(sprite, latitude)
    state = {name: evaluate_phenology(sprite, day, latitude_deg=latitude)
             for name, day in stages.items()}
    assert state["dormant"].leaf_density == 0.0 and state["dormant"].bloom == 0.0
    assert 0.0 < state["first_bloom"].bloom < 0.5
    assert 0.25 <= state["half_bloom"].bloom <= 0.75
    assert state["full_bloom"].bloom == 1.0
    assert state["foliage_only"].bloom == 0.0 and state["foliage_only"].leaf_density >= 0.99
    assert state["late_summer"].leaf_density == 0.0 and state["late_summer"].bloom == 0.0
    # southern season is the same season six months later
    if latitude < 0:
        north = _bulb_stage_dates(sprite, -latitude)
        assert stages["first_bloom"].month != north["first_bloom"].month

    height, radius = 45.0, 9.0
    sides_by_lod = {LOD0: 5, LOD1: 4, LOD2: 4}
    for lod in (LOD0, LOD1, LOD2):
        parts = forge_plant(sprite, height, radius, seed=7, lod=lod, cache=None)
        leaves = _part(parts, PART_FOLIAGE)
        flowers = _part(parts, FLOWER_PART)
        wood = _part(parts, PART_WOOD)
        leaf_top = float(leaves.positions[:, 2].max())
        assert 0.40 * height <= leaf_top <= BULB_LEAF_TOP * height + 1e-3, (lod, leaf_top)
        assert float(flowers.positions[:, 2].max()) == pytest.approx(height, abs=1e-3)
        # the residual neck: short, grounded, and the whole of the wood
        assert 0.02 * height <= float(wood.positions[:, 2].max())
        if lod == LOD2:
            assert float(wood.positions[:, 2].max()) <= 0.10 * height
        else:
            assert float(wood.positions[:, 2].max()) <= BULB_NECK * height * 1.05
        assert float(wood.positions[:, 2].min()) <= 0.02 * height
        assert wood.vertex_count == 2 * sides_by_lod[lod]
        assert leaf_top > 2.0 * float(wood.positions[:, 2].max())
        # no permanent stalk: scapes are in the flowers part and carry a phase < 1,
        # so hiding the flowers part out of bloom leaves no stick standing.
        phases = flowers.uvs[:, 1]
        assert float(phases.min()) >= 0.0 and float(phases.max()) <= FLOWER_PHASE_MAX
        tri_phase = phases[flowers.indices]
        assert float(np.abs(tri_phase - tri_phase[:, :1]).max()) == 0.0
        stem = np.asarray(bark_linear_rgba(traits.branching)[:3], dtype=np.float32)
        is_stem = np.abs(flowers.colors[:, :3] - stem[None, :]).max(axis=1) < 1e-4
        n = bulb_flower_count(radius, flower.radius_cm, flower.cover)
        assert int(is_stem.sum()) >= n * 5
        assert float(flowers.positions[is_stem, 2].min()) >= 0.0
        # the same forged shape serves every seasonal stage
        again = forge_plant(sprite, height, radius, seed=7, lod=lod, cache=None)
        assert _part(again, FLOWER_PART).triangle_count == flowers.triangle_count
        assert np.array_equal(_part(again, FLOWER_PART).positions, flowers.positions)
