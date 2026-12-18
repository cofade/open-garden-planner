"""Unit tests for Plant Forge L3.3: rosettes, grasses, pinnate/feathery leaves, alliums, heads, ground covers, and flowers (#387)."""

from __future__ import annotations

import colorsys
import hashlib
import math
import time
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image, ImageDraw

from open_garden_planner.core.plant_art import (
    CATEGORIES,
    PALETTES,
    SPECIES,
    SpriteRef,
    palette_key,
    recipe_for,
    traits_for,
)
from open_garden_planner.core.plant_art.traits3d import RosetteTraits, traits_with_override_json
from open_garden_planner.core.plant_forge import (
    LOD0,
    LOD0_TRIANGLE_BUDGET,
    LOD1,
    LOD1_TRIANGLE_BUDGET,
    LOD2,
    LOD2_TRIANGLE_BUDGET,
    PART_FOLIAGE,
    PART_WOOD,
    build_forged_rosette,
    forge_plant,
    forge_record,
    silhouette_iou,
)
from open_garden_planner.core.plant_forge.herbaceous import _rosette_blades_geo
from open_garden_planner.core.scene3d import (
    Material,
    Params,
    Record,
    Transform,
    verify_builder,
)

L33_ARCHETYPES = frozenset({"rosette", "grass", "feathery", "allium", "head", "ground", "flower"})

#: The cactus recipe's ``a`` is still ``"rosette"`` (the 2D sprite generator draws its
#: ribbed disc from it), but its 3D form is the forge's own cactus (#1196): a ribbed
#: body with areoles, not this family's leaves. Its gate is
#: ``tests/unit/test_plant_forge_cactus.py``.
L33_SPRITES: tuple[SpriteRef, ...] = tuple(
    [SpriteRef("species", k) for k, r in sorted(SPECIES.items())
     if r["a"] in L33_ARCHETYPES and not r.get("barrel")]
    + [SpriteRef("categories", k) for k, r in sorted(CATEGORIES.items())
       if r["a"] in L33_ARCHETYPES and not r.get("barrel")]
)


def _circle_ring(radius_cm: float, n: int = 32) -> tuple[tuple[float, float], ...]:
    return tuple(
        (radius_cm * math.cos(2.0 * math.pi * i / n), radius_cm * math.sin(2.0 * math.pi * i / n))
        for i in range(n)
    )


def _size_for_archetype(archetype: str) -> tuple[float, float]:
    if archetype == "rosette":
        return 35.0, 22.0
    if archetype == "grass":
        return 110.0, 40.0
    if archetype == "feathery":
        return 65.0, 30.0
    if archetype == "allium":
        return 60.0, 18.0
    if archetype == "head":
        return 55.0, 30.0
    if archetype == "ground":
        return 22.0, 45.0
    return 140.0, 35.0


def _linear_to_srgb01(lin: np.ndarray) -> np.ndarray:
    c = np.clip(lin, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * (c ** (1.0 / 2.4)) - 0.055)


def _hue_deg(rgb01: np.ndarray) -> float:
    h, _s, _v = colorsys.rgb_to_hsv(float(rgb01[0]), float(rgb01[1]), float(rgb01[2]))
    return h * 360.0


class TestL33HerbaceousArchetypes:
    """Verify all 7 herbaceous archetypes (rosette, grass, feathery, allium, head, ground, flower)."""

    def test_l33_recipe_coverage(self) -> None:
        archetypes_seen = {recipe_for(s)["a"] for s in L33_SPRITES}
        assert archetypes_seen == L33_ARCHETYPES
        assert len(L33_SPRITES) == 43   # 44 less the cactus (its own 3D form, #1196)

    @pytest.mark.parametrize("sprite", L33_SPRITES, ids=lambda s: f"{s.group}/{s.name}")
    def test_dimensional_truth_and_verify_builder(self, sprite: SpriteRef) -> None:
        arch = str(recipe_for(sprite)["a"])
        h, r = _size_for_archetype(arch)
        rec = Record(
            item_id=f"{sprite.group}-{sprite.name}",
            kind="PERENNIAL",
            name=sprite.name,
            shape="circle",
            footprints=(_circle_ring(r),),
            height_cm=h,
            transform=Transform(),
            material=Material(key="plant"),
            params=Params(
                {
                    "sprite_species": sprite.name if sprite.group == "species" else "",
                    "plant_category": sprite.name if sprite.group == "categories" else "rosette",
                    "radius_cm": r,
                    "seed": 101,
                }
            ),
        )
        parts = verify_builder(forge_record, rec, height_tolerance=0.03)
        names = {p.name for p in parts}
        assert PART_WOOD in names
        assert PART_FOLIAGE in names

        all_pos = np.concatenate([p.mesh.positions for p in parts], axis=0)
        z_min = float(all_pos[:, 2].min())
        z_max = float(all_pos[:, 2].max())
        span_x = float(all_pos[:, 0].max() - all_pos[:, 0].min())
        span_y = float(all_pos[:, 1].max() - all_pos[:, 1].min())
        max_span = max(span_x, span_y)

        assert z_min == pytest.approx(0.0, abs=1e-4)
        assert abs(z_max - h) <= 0.03 * h
        assert abs(max_span - 2.0 * r) <= 0.10 * (2.0 * r)

    @pytest.mark.parametrize("sprite", L33_SPRITES, ids=lambda s: f"{s.group}/{s.name}")
    def test_lod_triangle_caps_and_ordering(self, sprite: SpriteRef) -> None:
        arch = str(recipe_for(sprite)["a"])
        h, r = _size_for_archetype(arch)
        p0 = forge_plant(sprite, h, r, seed=101, lod=LOD0, cache=None)
        p1 = forge_plant(sprite, h, r, seed=101, lod=LOD1, cache=None)
        p2 = forge_plant(sprite, h, r, seed=101, lod=LOD2, cache=None)

        t0 = sum(p.mesh.triangle_count for p in p0)
        t1 = sum(p.mesh.triangle_count for p in p1)
        t2 = sum(p.mesh.triangle_count for p in p2)

        assert 0 < t2 <= LOD2_TRIANGLE_BUDGET == 800
        assert t2 < t1 <= LOD1_TRIANGLE_BUDGET == 6_000
        assert t1 < t0 <= LOD0_TRIANGLE_BUDGET == 25_000

    @pytest.mark.parametrize("sprite", L33_SPRITES, ids=lambda s: f"{s.group}/{s.name}")
    def test_no_clones_across_seeds(self, sprite: SpriteRef) -> None:
        arch = str(recipe_for(sprite)["a"])
        h, r = _size_for_archetype(arch)
        p_a = forge_plant(sprite, h, r, seed=101, lod=LOD0, cache=None)
        p_b = forge_plant(sprite, h, r, seed=202, lod=LOD0, cache=None)
        iou = silhouette_iou(p_a, p_b, h, r)
        assert iou < 0.95, f"{sprite} ({arch}): silhouette IoU {iou:.4f} >= 0.95"

    @pytest.mark.parametrize("sprite", L33_SPRITES, ids=lambda s: f"{s.group}/{s.name}")
    def test_foliage_hue_and_albedo(self, sprite: SpriteRef) -> None:
        arch = str(recipe_for(sprite)["a"])
        h, r = _size_for_archetype(arch)
        parts = forge_plant(sprite, h, r, seed=101, lod=LOD0, cache=None)
        foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
        srgb = _linear_to_srgb01(foliage.colors[:, :3].astype(np.float64))

        luma = srgb @ np.array([0.2126, 0.7152, 0.0722]) * 255.0
        assert float(luma.min()) >= 40.0
        assert float(luma.max()) <= 240.0

        pal = PALETTES[palette_key(recipe_for(sprite))]
        anchor_hues = [
            _hue_deg(
                np.array(
                    [int(pal[k][1:3], 16), int(pal[k][3:5], 16), int(pal[k][5:7], 16)],
                    dtype=np.float64,
                )
                / 255.0
            )
            for k in ("t0", "t1", "b0", "b1")
        ]
        centre = anchor_hues[0]
        anchor_offsets = [(ah - centre + 180.0) % 360.0 - 180.0 for ah in anchor_hues]
        mean_hue = _hue_deg(srgb.mean(axis=0))
        mean_offset = (mean_hue - centre + 180.0) % 360.0 - 180.0
        assert min(anchor_offsets) - 5.0 <= mean_offset <= max(anchor_offsets) + 5.0

    @pytest.mark.perf
    def test_median_build_time_under_150ms(self) -> None:
        durations_ms: list[float] = []
        for sprite in L33_SPRITES:
            arch = str(recipe_for(sprite)["a"])
            h, r = _size_for_archetype(arch)
            t0 = time.perf_counter()
            forge_plant(sprite, h, r, seed=303, lod=LOD0, cache=None)
            t1 = time.perf_counter()
            durations_ms.append((t1 - t0) * 1000.0)
        median_ms = float(np.median(durations_ms))
        assert median_ms <= 150.0, f"Median cold build time {median_ms:.2f} ms > 150 ms"


# ----------------------------------------------- #1238: rosette leaf whorls

PILOT_SPECIES: tuple[str, ...] = ("cabbage", "lettuce", "kale", "chard")
#: The 17 shared rosettes = the 16 land species + the ``vegetable`` category; the
#: floating water lily has its own builder and the cactus is its own ribbed form.
SHARED_ROSETTES: tuple[SpriteRef, ...] = tuple(
    [SpriteRef("species", k) for k, r in sorted(SPECIES.items())
     if r["a"] == "rosette" and not r.get("barrel") and not r.get("floating")]
    + [SpriteRef("categories", "vegetable")]
)


def _rosette_lod_counts(traits: object, lod: int) -> tuple[int, int, int]:
    """``(n_blades, segs, n_micro)`` mirroring ``build_forged_rosette`` for strip checks."""
    rosette = getattr(traits, "rosette", None) or RosetteTraits()
    pilot = rosette.profile in ("closed_heart", "open_whorl", "upright_ribbed", "ruffled")
    outer_cue = rosette.outer_count if rosette.outer_count is not None else 12
    scale = min(max(outer_cue / 12.0, 0.75), 1.35)
    density = float(getattr(rosette, "blade_density", 1.0))
    if lod == LOD0:
        base, segs = (46, 7) if pilot else (42, 5)
    elif lod == LOD1:
        base, segs = (26, 5) if pilot else (24, 4)
    else:
        base, segs = (12, 3)
    return max(8, round(base * density * scale)), segs, 0


def _silhouette(parts: tuple, *, grid: int = 160, oblique: bool = False) -> np.ndarray:
    foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
    pos = foliage.positions.astype(np.float64)
    if oblique:
        angle = math.radians(35.0)
        c, s = math.cos(angle), math.sin(angle)
        pts = np.column_stack([pos[:, 0], pos[:, 2] * c + pos[:, 1] * s])
    else:
        pts = pos[:, [0, 1]]
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    span = max(float((hi - lo).max()), 1e-9)
    mid = 0.5 * (lo + hi)
    norm = (pts - (mid - span / 2.0)) / span
    image = Image.new("1", (grid, grid))
    draw = ImageDraw.Draw(image)
    xy = np.column_stack([norm[:, 0] * (grid - 1), (1.0 - norm[:, 1]) * (grid - 1)])
    for tri in foliage.indices:
        draw.polygon([tuple(xy[int(i)]) for i in tri], fill=1)
    return np.asarray(image, dtype=bool)


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    return float((a & b).sum()) / max(int((a | b).sum()), 1)


def _boundary_variation(mask: np.ndarray) -> float:
    h, w = mask.shape
    yy, xx = np.mgrid[0:h, 0:w]
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    ang = np.arctan2(-(yy - cy), xx - cx)
    rad = np.hypot(xx - cx, yy - cy)
    bins = np.linspace(-math.pi, math.pi, 73)
    outer = []
    for lo, hi in zip(bins[:-1], bins[1:], strict=True):
        sel = mask & (ang >= lo) & (ang < hi)
        if np.any(sel):
            outer.append(float(rad[sel].max()))
    arr = np.asarray(outer)
    return float(arr.std() / max(float(arr.mean()), 1e-9))


def _blade_widths(mesh: object, n_blades: int, segs: int) -> np.ndarray:
    pos = mesh.positions.astype(np.float64)
    assert len(pos) == n_blades * (segs + 1) * 3
    arr = pos.reshape(n_blades, segs + 1, 3, 3)
    left, right = arr[:, :, 0], arr[:, :, 2]
    return np.linalg.norm(left - right, axis=-1)


class TestL33RosetteWhorls:
    """#1238: cupped cabbage, loose lettuce, frilled kale and ribbed chard profiles."""

    def test_profiles_resolve_with_explicit_recipe_cues_first(self) -> None:
        profiles = {
            name: traits_for(SpriteRef("species", name)).rosette
            for name in PILOT_SPECIES
        }
        assert profiles["cabbage"].profile == "closed_heart"
        assert profiles["lettuce"].profile == "open_whorl"
        assert profiles["kale"].profile == "ruffled"
        assert profiles["chard"].profile == "upright_ribbed"
        assert profiles["cabbage"].inner_wrap > profiles["lettuce"].inner_wrap
        assert profiles["kale"].waviness > profiles["cabbage"].waviness
        assert profiles["chard"].stalk_share > profiles["lettuce"].stalk_share
        # Explicit recipe cues override profile defaults (chard rib_width=1.1 over 1.6).
        assert profiles["chard"].rib_color == "#d63b47"
        assert profiles["chard"].rib_width == pytest.approx(1.1)
        assert profiles["kale"].outer_count == 11
        assert profiles["kale"].inner_wrap <= 0.28
        # Fallback: every other shared rosette is neutral with safe cues, and a
        # deterministic per-species whorl salt keeps them visually distinct.
        fallback = traits_for(SpriteRef("species", "spinach")).rosette
        assert fallback is not None and fallback.profile == "neutral"
        vegetable = traits_for(SpriteRef("categories", "vegetable")).rosette
        assert vegetable is not None and vegetable.profile == "neutral"
        assert (fallback.stagger, fallback.cup) != (vegetable.stagger, vegetable.cup)
        assert traits_for(SpriteRef("species", "spinach")).rosette == fallback
        celery = traits_for(SpriteRef("species", "celery")).rosette
        assert celery.rib_color == "#cde8a0" and celery.rib_width == pytest.approx(1.3)
        # Head recipes keep the separate head builder and carry no rosette profile;
        # the cactus's own 3D form and the floating lily are likewise separate.
        for head in ("broccoli", "cauliflower", "artichoke"):
            assert traits_for(SpriteRef("species", head)).archetype == "head"
            assert traits_for(SpriteRef("species", head)).rosette is None
        assert traits_for(SpriteRef("species", "cactus")).rosette is None

    @pytest.mark.parametrize("lod", [LOD0, LOD1, LOD2])
    @pytest.mark.parametrize(
        "height,radius,seed", [(80.0, 40.0, 303), (35.0, 20.0, 7), (100.0, 35.0, 1024)]
    )
    def test_all_17_shared_rosettes_emit_distinct_foliage(
        self, height: float, radius: float, seed: int, lod: int
    ) -> None:
        """#1238: all 17 shared rosettes produce distinct foliage buffers at every LOD."""
        assert len(SHARED_ROSETTES) == 17
        by_digest: dict[str, list[str]] = {}
        for sprite in SHARED_ROSETTES:
            parts = forge_plant(sprite, height, radius, seed=seed, lod=lod, cache=None)
            foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
            digest = hashlib.sha256(foliage.positions.tobytes()).hexdigest()
            by_digest.setdefault(digest, []).append(f"{sprite.group}/{sprite.name}")
        duplicates = [names for names in by_digest.values() if len(names) > 1]
        assert not duplicates, (lod, height, radius, seed, duplicates)

    @pytest.mark.parametrize("sprite", SHARED_ROSETTES, ids=lambda s: f"{s.group}/{s.name}")
    @pytest.mark.parametrize("lod", [LOD0, LOD1, LOD2])
    def test_shared_rosettes_fit_odd_sizes_and_carry_valid_strip_geometry(
        self, sprite: SpriteRef, lod: int
    ) -> None:
        for height, radius in ((35.0, 22.0), (20.0, 45.0), (120.0, 18.0)):
            parts = forge_plant(sprite, height, radius, seed=303, lod=lod, cache=None)
            foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
            all_pos = np.concatenate([p.mesh.positions for p in parts], axis=0)
            assert float(all_pos[:, 2].min()) == pytest.approx(0.0, abs=1e-4)
            assert abs(float(all_pos[:, 2].max()) - height) <= 0.03 * height
            max_span = max(float(np.ptp(all_pos[:, 0])), float(np.ptp(all_pos[:, 1])))
            assert abs(max_span - 2.0 * radius) <= 0.10 * (2.0 * radius)
            # normals and winding/ordering are valid
            assert np.isfinite(foliage.normals).all()
            norms = np.linalg.norm(foliage.normals.astype(np.float64), axis=1)
            np.testing.assert_allclose(norms, 1.0, atol=1e-3)
            assert foliage.indices.dtype == np.uint32
            assert int(foliage.indices.max()) < foliage.vertex_count
            assert foliage.triangle_count > 0
            # one wind phase per blade, constant across its vertices, in [0, 1)
            u, phases = foliage.uvs[:, 0], foliage.uvs[:, 1]
            assert float(u.min()) >= 0.0 and float(u.max()) <= 1.0 + 1e-6
            assert float(phases.min()) >= 0.0 and float(phases.max()) < 1.0
            assert len(np.unique(np.round(phases, 5))) >= 2
            # deterministic across repeat builds; different seed gives different geometry
            again = forge_plant(sprite, height, radius, seed=303, lod=lod, cache=None)
            other = forge_plant(sprite, height, radius, seed=304, lod=lod, cache=None)
            again_mesh = next(p.mesh for p in again if p.name == PART_FOLIAGE)
            other_mesh = next(p.mesh for p in other if p.name == PART_FOLIAGE)
            np.testing.assert_array_equal(foliage.positions, again_mesh.positions)
            assert not np.array_equal(foliage.positions, other_mesh.positions)

    @pytest.mark.parametrize("sprite", SHARED_ROSETTES, ids=lambda s: f"{s.group}/{s.name}")
    @pytest.mark.parametrize("lod", [LOD0, LOD1, LOD2])
    def test_strip_counts_phase_and_basal_connection(
        self, sprite: SpriteRef, lod: int
    ) -> None:
        traits = traits_for(sprite)
        n_blades, segs, n_micro = _rosette_lod_counts(traits, lod)
        parts = build_forged_rosette(traits, 80.0, 40.0, seed=303, lod=lod)
        foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
        # No rosette carries loose diamond filler at any LOD: every vertex belongs
        # to a connected three-rail leaf strip.
        assert n_micro == 0
        blade_verts = n_blades * (segs + 1) * 3
        assert foliage.vertex_count == blade_verts
        assert foliage.triangle_count == n_blades * 4 * segs
        arr = foliage.positions.astype(np.float64)[:blade_verts].reshape(
            n_blades, segs + 1, 3, 3
        )
        phases = foliage.uvs[:blade_verts, 1].reshape(n_blades, segs + 1, 3)
        for blade in range(n_blades):
            assert np.allclose(phases[blade], phases[blade, 0, 0], atol=1e-6)
        base = arr[:, 0, :, :].reshape(-1, 3)
        assert float(base[:, 2].max()) <= 0.10 * 80.0
        assert float(np.hypot(base[:, 0], base[:, 1]).max()) <= 0.45 * 40.0

    @pytest.mark.parametrize("sprite", SHARED_ROSETTES, ids=lambda s: f"{s.group}/{s.name}")
    def test_basal_crown_stem_is_centred_and_low(self, sprite: SpriteRef) -> None:
        """#1238 P1: no bare pedestal or leaning stem pokes out beneath a rosette."""
        traits = traits_for(sprite)
        parts = build_forged_rosette(traits, 40.0, 20.0, seed=7, lod=LOD0)
        wood = next(p.mesh for p in parts if p.name == PART_WOOD)
        foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
        wood_pos = wood.positions.astype(np.float64)
        crown = wood_pos[np.argmax(wood_pos[:, 2])]
        wood_base = wood_pos[np.isclose(wood_pos[:, 2], 0.0, atol=1e-6)][:, :2].mean(axis=0)
        n_blades, segs, _ = _rosette_lod_counts(traits, LOD0)
        blade_pos = foliage.positions.astype(np.float64).reshape(n_blades, segs + 1, 3, 3)
        leaf_bases = blade_pos[:, 0, :, :].reshape(-1, 3)
        base_xy = leaf_bases[:, :2].mean(axis=0)
        assert float(np.hypot(*(crown[:2] - base_xy))) <= 0.10 * 20.0
        assert float(np.hypot(*(wood_base - base_xy))) <= 0.10 * 20.0
        assert float(np.hypot(*(crown[:2] - wood_base))) <= 0.10 * 20.0
        assert float(crown[2]) <= 0.13 * 40.0
        rings = wood_pos.reshape(2, -1, 3)
        base_ring = rings[0].mean(axis=0)
        top_ring = rings[1].mean(axis=0)
        tilt_deg = math.degrees(
            math.atan2(
                float(np.hypot(*(top_ring[:2] - base_ring[:2]))),
                float(top_ring[2] - base_ring[2]),
            )
        )
        assert tilt_deg <= 12.0

    @pytest.mark.parametrize(
        "height,radius,seed", [(80.0, 40.0, 303), (35.0, 20.0, 7), (100.0, 35.0, 1024)]
    )
    def test_equal_palette_top_and_oblique_masks_differ(
        self, height: float, radius: float, seed: int
    ) -> None:
        parts = {}
        for name in PILOT_SPECIES:
            traits = replace(traits_for(SpriteRef("species", name)), palette="fresh")
            parts[name] = build_forged_rosette(traits, height, radius, seed=seed, lod=LOD0)
        top = {name: _silhouette(p, oblique=False) for name, p in parts.items()}
        oblique = {name: _silhouette(p, oblique=True) for name, p in parts.items()}
        for i, a in enumerate(PILOT_SPECIES):
            for b in PILOT_SPECIES[i + 1:]:
                assert _iou(top[a], top[b]) < 0.85, (a, b, "top")
                assert _iou(oblique[a], oblique[b]) < 0.85, (a, b, "oblique")

    @pytest.mark.parametrize(
        "height,radius,seed", [(80.0, 40.0, 303), (35.0, 20.0, 7), (100.0, 35.0, 1024)]
    )
    def test_heart_closure_edge_undulation_petioles_and_ribs(
        self, height: float, radius: float, seed: int
    ) -> None:
        parts = {
            name: forge_plant(
                SpriteRef("species", name), height, radius, seed=seed, lod=LOD0, cache=None
            )
            for name in PILOT_SPECIES
        }
        high_center: dict[str, float] = {}
        edges: dict[str, float] = {}
        stalks: dict[str, float] = {}
        for name, plant in parts.items():
            foliage = next(p.mesh for p in plant if p.name == PART_FOLIAGE)
            pos = foliage.positions.astype(np.float64)
            r = np.hypot(pos[:, 0], pos[:, 1]) / radius
            z = pos[:, 2] / height
            # heart closure: closed cabbage keeps high inner leaves over its core
            high_center[name] = float(((z > 0.75) & (r < 0.35)).mean())
            edges[name] = _boundary_variation(_silhouette(plant))
            traits = traits_for(SpriteRef("species", name))
            rosette = traits.rosette
            assert rosette is not None
            if rosette.profile in ("closed_heart", "open_whorl", "upright_ribbed", "ruffled"):
                n_blades, segs, _ = _rosette_lod_counts(traits, LOD0)
                widths = _blade_widths(foliage, n_blades, segs)
                ratios = widths / np.maximum(widths.max(axis=1, keepdims=True), 1e-9)
                # leading narrow steps before the blade widens: petiole proportion
                stalks[name] = float((~(ratios < 0.35)).argmax(axis=1).mean()) / segs
                # width curve peaks mid-blade and tapers toward the tip
                assert float(ratios[:, segs // 2].mean()) > float(ratios[:, 0].mean())
                assert float(ratios[:, 0].mean()) < float(ratios[:, -1].mean()) + 0.05
        assert high_center["cabbage"] > 1.3 * high_center["lettuce"]
        assert edges["kale"] > 1.05 * edges["cabbage"]
        assert stalks["kale"] > stalks["cabbage"] + 0.10
        assert stalks["chard"] > stalks["cabbage"] + 0.10
        # chard's rib colour is a visible tint on the centre rail, distinct from the sides
        chard = next(p.mesh for p in parts["chard"] if p.name == PART_FOLIAGE)
        traits = traits_for(SpriteRef("species", "chard"))
        n_blades, segs, _ = _rosette_lod_counts(traits, LOD0)
        cols = chard.colors.reshape(n_blades, segs + 1, 3, 4)
        assert not np.allclose(cols[:, :, 1, :3], cols[:, :, 0, :3], atol=1e-4)
        assert not np.allclose(cols[:, :, 1, :3], cols[:, :, 2, :3], atol=1e-4)

    def test_signed_cup_roll_and_width_curve_are_continuous(self) -> None:
        def build(cup: float, roll: float) -> np.ndarray:
            origins = np.array([[0.5, 0.2, 1.0]])
            geo = _rosette_blades_geo(
                origins=origins,
                azimuths=np.array([0.0]),
                reaches=np.array([10.0]),
                peak_z=np.array([11.0]),
                tip_z=np.array([5.0]),
                base_widths=np.array([4.0]),
                stalk_shares=np.array([0.25]),
                tip_returns=np.array([0.0]),
                cups=np.array([cup]),
                rolls=np.array([roll]),
                wavinesses=np.array([0.0]),
                rib_widths=np.array([1.0]),
                tip_width_ratio=0.5,
                segs=6,
                colors=np.array([[0.1, 0.4, 0.1, 1.0]], dtype=np.float32),
                rib_colors=np.array([[0.2, 0.5, 0.2, 1.0]], dtype=np.float32),
                phases=np.array([0.37], dtype=np.float32),
                center=np.array([0.0, 0.0, 3.0]),
            )
            assert geo.vertex_count == 3 * 7
            assert geo.triangle_count == 4 * 6
            assert np.allclose(geo.uv[:, 1], 0.37)
            norms = np.linalg.norm(geo.nrm.astype(np.float64), axis=1)
            np.testing.assert_allclose(norms, 1.0, atol=1e-3)
            return geo.pos.astype(np.float64).reshape(7, 3, 3)

        plus = build(cup=0.4, roll=0.0)
        minus = build(cup=-0.4, roll=0.0)
        plus_depth = 0.5 * (plus[:, 0, 2] + plus[:, 2, 2]) - plus[:, 1, 2]
        minus_depth = 0.5 * (minus[:, 0, 2] + minus[:, 2, 2]) - minus[:, 1, 2]
        assert float(plus_depth[2]) > 0.05
        assert float(minus_depth[2]) < -0.05
        assert float(plus_depth[2]) > float(minus_depth[2])
        # changing width curve: narrow stalk, widest mid-blade, tapered tip
        widths = np.linalg.norm(plus[:, 0, :] - plus[:, 2, :], axis=1)
        assert widths[0] < 0.4 * widths.max()
        assert int(np.argmax(widths)) in (2, 3, 4)
        assert widths[-1] < widths[3]
        # rounded tip: the outer corner rails pull back behind the centre rib tip
        spine = plus[:, 1, :]
        tip_tangent = spine[-1] - spine[-2]
        tip_tangent /= np.linalg.norm(tip_tangent)
        corners_mid = 0.5 * (plus[-1, 0, :] + plus[-1, 2, :])
        assert float((corners_mid - spine[-1]) @ tip_tangent) < -0.1
        # signed roll twists the two edges opposite ways and flips with the sign
        twist_plus = build(cup=0.0, roll=0.4)[3, 0, 2] - build(cup=0.0, roll=0.4)[3, 2, 2]
        twist_minus = build(cup=0.0, roll=-0.4)[3, 0, 2] - build(cup=0.0, roll=-0.4)[3, 2, 2]
        assert abs(twist_plus) > 0.05
        assert twist_plus * twist_minus < 0.0

    def test_custom_recipe_override_and_tuber_path_stay_valid(self) -> None:
        base = traits_for(SpriteRef("categories", "vegetable"))
        wider = traits_with_override_json(
            base, '{"leaf": {"leaf_scale": 1.35, "width_ratio": 0.8}}'
        )
        a = build_forged_rosette(base, 40.0, 24.0, seed=11, lod=LOD0)
        b = build_forged_rosette(wider, 40.0, 24.0, seed=11, lod=LOD0)
        assert a[1].mesh.vertex_count == b[1].mesh.vertex_count
        assert not np.array_equal(a[1].mesh.positions, b[1].mesh.positions)
        # The tuber accent path still attaches and fits on a rosette root vegetable.
        radish = forge_plant(SpriteRef("species", "radish"), 30.0, 16.0, seed=11, lod=LOD0, cache=None)
        names = {p.name for p in radish}
        assert "tubers" in names and PART_FOLIAGE in names and PART_WOOD in names

    def test_control_grass_head_and_bulb_paths_are_unchanged(self, monkeypatch) -> None:
        """#1238 must leave the shared grass, head and bulb foliage paths alone."""
        expected = {
            ("grass", 0): ("wood|60|60|468bd93a02628535|52626c83ec4e7c69|612fb0826d524f14|"
                           "foliage|1264|912|58dd6bb91eda8db5|829572010396c802|deba2e8dcafd9110"),
            ("grass", 1): ("wood|32|32|8decb9677a1c10de|bfebd61986a00af3|cb8668d3075c1ded|"
                           "foliage|480|324|61c97645107d4a5d|0fcc1cacd8d813b2|91a050410d32af7e"),
            ("grass", 2): ("wood|24|24|ae2a5bdbd4a1b456|caa1d0884ff38c55|7f0e5c0cf03060cd|"
                           "foliage|176|116|e3915649a49388c3|9614cc35c38a10c3|6119b941227d508f"),
            ("head", 0): ("wood|12|12|3ef2680d903b30fe|546cc6185e3a9abe|14fd4ac99305fbf7|"
                          "foliage|1280|720|3472f13ec80d31ec|5de8d9796c363dac|b81c290a87d1c673"),
            ("head", 1): ("wood|10|10|61a16cb8ace0fd1e|3edc932c8a99608a|867ab2c2f7a405ab|"
                          "foliage|540|312|7017db1566f915d5|7d5070ee9d9b38e8|e6a7a2487865ddd7"),
            ("head", 2): ("wood|8|8|2b7373cd58381b69|23c691647dabf554|7ad11f4dc1f26fc9|"
                          "foliage|176|104|15d6310881c8e720|601d03c30b6dbe84|eeb32555816e2d38"),
        }
        species = {"grass": "lemongrass", "head": "broccoli"}
        for (label, lod), digest in expected.items():
            parts = forge_plant(
                SpriteRef("species", species[label]), 70.0 if label == "grass" else 55.0,
                25.0 if label == "grass" else 30.0, seed=101, lod=lod, cache=None,
            )
            chunks: list[str] = []
            for part in parts:
                m = part.mesh
                chunks += [
                    part.name, str(m.vertex_count), str(m.triangle_count),
                    hashlib.sha256(m.positions.tobytes()).hexdigest()[:16],
                    hashlib.sha256(m.indices.tobytes()).hexdigest()[:16],
                    hashlib.sha256(m.colors.tobytes()).hexdigest()[:16],
                ]
            assert "|".join(chunks) == digest, (label, lod)
        # The bulb's strap foliage and neck stay untouched; #1243 owns the flowers part
        # (and its top sets the shared fit frame, so pin the raw shared builders here).
        import open_garden_planner.core.plant_forge.herbaceous as hb

        raw: dict[str, object] = {}
        real_fit = hb.fit_forged_parts

        def capture_fit(wood_geo, foliage_geo, accents_geo, *args, **kwargs):
            raw["wood"] = wood_geo
            raw["foliage"] = foliage_geo
            return real_fit(wood_geo, foliage_geo, accents_geo, *args, **kwargs)

        monkeypatch.setattr(hb, "fit_forged_parts", capture_fit)
        forge_plant(SpriteRef("species", "tulip"), 45.0, 8.0, seed=101, lod=LOD0, cache=None)
        raw_wood = raw["wood"]
        raw_foliage = raw["foliage"]
        assert raw_wood.vertex_count == 10 and raw_wood.triangle_count == 10
        assert raw_foliage.vertex_count == 264 and raw_foliage.triangle_count == 220
        assert hashlib.sha256(raw_wood.pos.tobytes()).hexdigest()[:16] == "3d45043947c25088"
        assert hashlib.sha256(raw_wood.col.tobytes()).hexdigest()[:16] == "867ab2c2f7a405ab"
        assert hashlib.sha256(raw_foliage.pos.tobytes()).hexdigest()[:16] == "977e6df54695ee90"
        assert hashlib.sha256(raw_foliage.tri.tobytes()).hexdigest()[:16] == "8c27b155e5a41387"
        assert hashlib.sha256(raw_foliage.col.tobytes()).hexdigest()[:16] == "11898f43f5330866"

