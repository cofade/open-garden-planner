"""Water plants (#947): the pond-edge reed and the floating water lily.

The species share the ordinary species pipeline: a recipe in ``core/plant_art``,
a generated 2D sprite, a bundled species record and the same recipe-driven 3D
form as every other plant. These tests pin the records, the name resolution, the
2D sprite generation and the deterministic forged geometry at realistic sizes
(a tall, slender cattail clump and a low, spreading water lily with pads and
flowers).
"""

from __future__ import annotations

import importlib.util
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pytest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.plant_art import (
    FLOWERS,
    SPECIES,
    SpriteRef,
    resolve_recipe,
    resolve_sprite,
    traits_for,
)
from open_garden_planner.core.plant_art.resolve import species_name_for_record
from open_garden_planner.core.plant_forge import (
    LOD0,
    LOD1,
    LOD2,
    PART_FOLIAGE,
    PART_WOOD,
    build_silhouette,
    forge_plant,
)
from open_garden_planner.core.plant_forge.accents import FLOWER_PART
from open_garden_planner.core.plant_renderer import (
    _resolve_svg_path,
    clear_plant_cache,
    render_plant_pixmap,
)
from open_garden_planner.services.bundled_species_db import lookup_species

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "generate_plant_sprites.py"
SPECIES_DIR = REPO / "src" / "open_garden_planner" / "resources" / "plants" / "species"

CATTAIL = SpriteRef("species", "cattail")
WATER_LILY = SpriteRef("species", "water_lily")

#: Names that must reach each new species sprite. Common, scientific and alias forms.
NAMES_TO_SPRITE: tuple[tuple[str, str], ...] = (
    ("Cattail", "cattail"),
    ("Broadleaf Cattail", "cattail"),
    ("Reedmace", "cattail"),
    ("Typha", "cattail"),
    ("Typha latifolia", "cattail"),
    ("Water Lily", "water_lily"),
    ("White Water Lily", "water_lily"),
    ("European White Water Lily", "water_lily"),
    ("Nymphaea", "water_lily"),
    ("Nymphaea alba", "water_lily"),
)

REQUIRED_RECORD_FIELDS = (
    "scientific_name", "common_name", "family", "genus", "cycle", "growth_rate",
    "flower_type", "pollination_type", "min_height_cm", "max_height_cm",
    "min_spread_cm", "max_spread_cm", "sun_requirement", "water_needs",
    "hardiness_zone_min", "hardiness_zone_max", "ph_min", "ph_max", "edible",
    "edible_parts", "data_source", "frost_tolerance", "nutrient_demand",
    "n_demand", "p_demand", "k_demand", "permaculture_layer", "functions",
)

RECORDS = (
    ("Typha latifolia", "Broadleaf Cattail", "cattail"),
    ("Nymphaea alba", "Water Lily", "water_lily"),
)


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("generate_plant_sprites_for_water_plants",
                                                  SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _arrays(parts: Sequence[Any]) -> list[tuple[str, np.ndarray, np.ndarray, np.ndarray]]:
    return [
        (part.name, part.mesh.positions.copy(), part.mesh.indices.copy(),
         part.mesh.colors.copy())
        for part in parts
    ]


class TestWaterPlantSpeciesRecords:
    @pytest.mark.parametrize(("scientific", "common", "stem"), RECORDS)
    def test_record_is_complete_and_bundled(
        self, scientific: str, common: str, stem: str
    ) -> None:
        record = lookup_species(scientific)
        assert record is not None
        assert record["scientific_name"] == scientific
        assert record["common_name"] == common
        for field in REQUIRED_RECORD_FIELDS:
            assert field in record, f"{scientific}: missing {field}"
        assert record["data_source"] == "bundled"
        assert record["cycle"] == "perennial"
        assert record["sun_requirement"] == "full_sun"
        assert record["water_needs"] == "high"
        assert record["frost_tolerance"] == "hardy"
        assert record["ph_min"] < record["ph_max"]
        assert record["min_height_cm"] < record["max_height_cm"]
        assert record["min_spread_cm"] < record["max_spread_cm"]
        assert record["hardiness_zone_min"] < record["hardiness_zone_max"]
        assert record["nutrient_demand"] in {"light", "medium", "heavy", "fixer"}
        for key in ("n_demand", "p_demand", "k_demand"):
            assert record[key] in {"low", "medium", "high", "fixer"}
        assert record["permaculture_layer"] != "unknown"
        assert isinstance(record["functions"], list)
        # The non-regional curated records carry no Arizona-only keys.
        for key in ("regions", "uncertain_fields", "notes"):
            assert key not in record, f"{scientific}: unexpected {key}"
        assert record["aliases"]
        assert lookup_species(common) == record
        for alias in record["aliases"]:
            assert lookup_species(alias) == record
        assert resolve_sprite("PERENNIAL", common) == SpriteRef("species", stem)

    def test_cattail_is_tall_and_slender_and_water_lily_is_low_and_spreading(self) -> None:
        cattail = lookup_species("Typha latifolia")
        assert cattail is not None
        assert cattail["max_height_cm"] >= 150.0
        assert cattail["max_height_cm"] / cattail["max_spread_cm"] >= 3.0
        assert cattail["edible"] is True

        lily = lookup_species("Nymphaea alba")
        assert lily is not None
        assert lily["max_height_cm"] <= 20.0
        assert lily["max_spread_cm"] >= 80.0
        assert lily["max_height_cm"] / lily["max_spread_cm"] <= 0.25


class TestWaterPlantResolution:
    @pytest.mark.parametrize(("name", "stem"), NAMES_TO_SPRITE)
    def test_name_resolves_to_its_own_species_sprite(self, name: str, stem: str) -> None:
        for kind in ("TREE", "SHRUB", "PERENNIAL"):
            assert resolve_sprite(kind, name) == SpriteRef("species", stem), (name, kind)
        resolved = resolve_recipe("PERENNIAL", name, None)
        assert resolved is not None
        sprite, recipe = resolved
        assert sprite == SpriteRef("species", stem)
        assert recipe is SPECIES[stem]

    def test_water_and_true_lily_names_do_not_capture_each_other(self) -> None:
        assert resolve_sprite("PERENNIAL", "Lily") == SpriteRef("species", "lily")
        assert resolve_sprite("PERENNIAL", "Water Lily") == WATER_LILY
        assert resolve_sprite("TREE", "Water Aloe") not in (WATER_LILY, SpriteRef("species", "lily"))
        assert resolve_sprite("TREE", "Water Aloe") == SpriteRef("categories", "round_deciduous")

    @pytest.mark.parametrize("common", ("Broadleaf Cattail", "Water Lily"))
    def test_record_name_keeps_the_water_plant_sprite(self, common: str) -> None:
        record = lookup_species(common)
        assert record is not None
        chosen = species_name_for_record(record, "PERENNIAL")
        assert resolve_sprite("PERENNIAL", chosen) in (CATTAIL, WATER_LILY)
        assert resolve_sprite("PERENNIAL", chosen) == resolve_sprite("PERENNIAL", common)

    def test_recipes_reuse_the_shared_archetypes(self) -> None:
        assert SPECIES["cattail"]["a"] == "grass"
        assert SPECIES["water_lily"]["a"] in {"rosette", "ground"}
        # #947: the floating mark gives the lily its own 2D and 3D form, not the
        # upright garden rosette's blades.
        assert SPECIES["water_lily"].get("floating") is True
        assert not SPECIES["lettuce"].get("floating")
        flowers = SPECIES["water_lily"]["flowers"]
        assert isinstance(flowers, dict)
        assert flowers["spec"] in {"white", "pink"}
        assert flowers["spec"] in FLOWERS

    def test_traits_carry_the_reed_and_the_floating_flower(self) -> None:
        reed = traits_for(CATTAIL)
        assert reed.archetype == "grass"
        assert reed.flower is None

        lily = traits_for(WATER_LILY)
        assert lily.archetype == "rosette"
        assert lily.flower is not None
        assert lily.flower.habit == "crown"
        assert lily.blossom_spec == "white"
        assert lily.bloom_months == (6, 7, 8)
        assert lily.frost_hardy_bloom is False


class TestWaterPlantSpriteArt:
    @pytest.mark.guard
    def test_generated_sprites_are_deterministic_and_match_the_shipped_files(self) -> None:
        generator = _load_generator()
        generated = generator.generate_all()
        for stem in ("cattail", "water_lily"):
            path = SPECIES_DIR / f"{stem}.svg"
            text = generated[path]
            assert text == generator.build_sprite(stem, SPECIES[stem])
            assert path.read_text(encoding="utf-8") == text

    @pytest.mark.parametrize(("name", "stem"), [("Cattail", "cattail"),
                                               ("Water Lily", "water_lily")])
    def test_both_views_resolve_the_new_species(
        self, qtbot: object, name: str, stem: str
    ) -> None:
        clear_plant_cache()
        try:
            path = _resolve_svg_path(ObjectType.PERENNIAL, name, None)
            assert path is not None
            assert (path.parent.name, path.stem) == ("species", stem)
            pixmap = render_plant_pixmap(
                ObjectType.PERENNIAL, diameter=64.0, item_id=f"water-{stem}",
                species=name,
            )
            assert pixmap is not None and not pixmap.isNull()
        finally:
            clear_plant_cache()


class TestWaterPlant3D:
    @pytest.mark.parametrize("lod", [LOD0, LOD1, LOD2])
    def test_the_reed_is_a_deterministic_tall_slender_clump(self, lod: int) -> None:
        height, radius = 190.0, 28.0
        first = forge_plant(CATTAIL, height, radius, seed=7, lod=lod, cache=None)
        second = forge_plant(CATTAIL, height, radius, seed=7, lod=lod, cache=None)
        assert [part.name for part in first] == [part.name for part in second]
        for a, b in zip(first, second, strict=True):
            assert a.name == b.name
            assert np.array_equal(a.mesh.positions, b.mesh.positions)
            assert np.array_equal(a.mesh.indices, b.mesh.indices)
            assert np.array_equal(a.mesh.colors, b.mesh.colors)

        names = {part.name for part in first}
        assert PART_WOOD in names and PART_FOLIAGE in names
        assert FLOWER_PART not in names
        pos = np.concatenate([part.mesh.positions for part in first])
        assert float(pos[:, 2].min()) == pytest.approx(0.0, abs=1e-4)
        assert float(pos[:, 2].max()) == pytest.approx(height, rel=0.03)
        span = max(float(np.ptp(pos[:, 0])), float(np.ptp(pos[:, 1])))
        assert span == pytest.approx(2.0 * radius, rel=0.10)
        assert height / radius > 5.0

    @pytest.mark.parametrize("lod", [LOD0, LOD1, LOD2])
    def test_the_water_lily_is_a_deterministic_low_spreading_pad_cluster(
        self, lod: int
    ) -> None:
        height, radius = 12.0, 45.0
        first = forge_plant(WATER_LILY, height, radius, seed=7, lod=lod, cache=None)
        second = forge_plant(WATER_LILY, height, radius, seed=7, lod=lod, cache=None)
        assert [part.name for part in first] == [part.name for part in second]
        for a, b in zip(first, second, strict=True):
            assert a.name == b.name
            assert np.array_equal(a.mesh.positions, b.mesh.positions)
            assert np.array_equal(a.mesh.indices, b.mesh.indices)
            assert np.array_equal(a.mesh.colors, b.mesh.colors)

        names = {part.name for part in first}
        assert PART_FOLIAGE in names and FLOWER_PART in names
        all_pos = np.concatenate([part.mesh.positions for part in first])
        assert float(all_pos[:, 2].min()) == pytest.approx(0.0, abs=1e-4)
        assert float(all_pos[:, 2].max()) == pytest.approx(height, rel=0.03)
        span = max(float(np.ptp(all_pos[:, 0])), float(np.ptp(all_pos[:, 1])))
        assert span == pytest.approx(2.0 * radius, rel=0.10)
        assert height / radius < 0.5

        flowers = next(part for part in first if part.name == FLOWER_PART)
        assert flowers.mesh.triangle_count > 0
        flower_pos = flowers.mesh.positions
        assert float(flower_pos[:, 2].max()) <= height + 1e-3
        # The stalk roots start at the water base (z = 0); blooms and petals rise.
        assert float(flower_pos[:, 2].min()) >= 0.0
        if lod in (LOD0, LOD1):
            assert len(np.unique(flowers.mesh.uvs[:, 1])) > 1

    @pytest.mark.parametrize(("lod", "pads", "blooms"), [(LOD0, 9, 3), (LOD1, 6, 2), (LOD2, 5, 2)])
    def test_the_floating_form_is_flat_notched_pads_and_differs_from_a_rosette(
        self, lod: int, pads: int, blooms: int
    ) -> None:
        from open_garden_planner.core.scene3d.mesh import normal_vs_winding

        height, radius = 12.0, 45.0
        lily = forge_plant(WATER_LILY, height, radius, seed=7, lod=lod, cache=None)
        rosette = forge_plant(
            SpriteRef("species", "lettuce"), height, radius,
            seed=7, lod=lod, cache=None,
        )
        lily_foliage = next(part for part in lily if part.name == PART_FOLIAGE)
        rosette_foliage = next(part for part in rosette if part.name == PART_FOLIAGE)
        # Same nominal size and seed, different form: the lily no longer shares the
        # generic upright rosette's foliage geometry (#947).
        assert not np.array_equal(
            lily_foliage.mesh.positions, rosette_foliage.mesh.positions
        )
        # The pads are horizontal discs at the water surface: low z spread and
        # face normals along +/-z, unlike a rosette's upright curved blades. With
        # the base on the pond water surface the pads sit just above it, not a
        # twelfth of the plant's height in the air.
        pad_positions = lily_foliage.mesh.positions
        assert float(np.ptp(pad_positions[:, 2])) < height * 0.08
        assert float(np.max(pad_positions[:, 2])) < height * 0.08
        pad_normals = np.abs(lily_foliage.mesh.normals[:, 2])
        assert float(pad_normals.min()) > 0.8
        # Every flat pad face winds with its stored normal (review round 2 caught
        # the top faces wound backwards) and every pad has one shared leaf phase
        # in UV.y (foliage.vert collapses leaves by UV.y; UV_CONTRACT).
        pad_dots, pad_flat = normal_vs_winding(lily_foliage.mesh)
        assert int(pad_flat.sum()) == lily_foliage.mesh.triangle_count
        assert float(pad_dots.min()) > 0.99
        pad_tri = lily_foliage.mesh.indices
        pad_uv = lily_foliage.mesh.uvs.astype(np.float64)
        assert float(np.ptp(pad_uv[pad_tri][:, :, 1], axis=1).max()) < 1e-6
        assert len(np.unique(np.round(pad_uv[:, 1], 6))) == pads
        # The water-lily flowers stand on stalks above the pads, with upward-facing,
        # double-sided white petals (the round-2 bug had every petal down and
        # back-face culled), one bloom phase per complete flower and UV.x = 0.
        flowers = next(part for part in lily if part.name == FLOWER_PART)
        assert float(flowers.mesh.positions[:, 2].max()) > float(
            pad_positions[:, 2].max()
        )
        flower_tri = flowers.mesh.indices
        flower_uv = flowers.mesh.uvs.astype(np.float64)
        assert float(np.abs(flower_uv[:, 0]).max()) < 1e-6
        assert float(np.ptp(flower_uv[flower_tri][:, :, 1], axis=1).max()) < 1e-6
        assert float(flower_uv[:, 1].min()) >= 0.0 and float(flower_uv[:, 1].max()) < 1.0
        assert len(np.unique(np.round(flower_uv[:, 1], 6))) == blooms
        white = flowers.mesh.colors[:, 2] > 0.4
        assert int(white.sum()) > 0, "the white petals must exist"
        assert float(flowers.mesh.normals[white, 2].mean()) > 0.5, (
            "the white petals' stored normals must face the sky"
        )
        flower_dots, _ = normal_vs_winding(flowers.mesh)
        white_tri = white[flower_tri].all(axis=1)
        assert int((flower_dots[white_tri] > 0.5).sum()) > 0, (
            "upward-facing white-petal triangles must be wound to be visible from above"
        )

    @pytest.mark.parametrize("lod", [LOD0, LOD1, LOD2])
    def test_every_seed_keeps_pad_faces_outward_and_inside_the_canopy(
        self, lod: int
    ) -> None:
        """Review round 3: sparse LOD1/LOD2 layouts must never be clamped folded."""
        from open_garden_planner.core.scene3d.mesh import normal_vs_winding

        height, radius = 12.0, 45.0
        for seed in range(64):
            parts = forge_plant(WATER_LILY, height, radius, seed=seed, lod=lod, cache=None)
            foliage = next(part for part in parts if part.name == PART_FOLIAGE)
            dots, flat = normal_vs_winding(foliage.mesh)
            assert int(flat.sum()) == foliage.mesh.triangle_count
            assert float(dots.min()) > 0.99, (seed, float(dots.min()))
            radial = np.hypot(
                foliage.mesh.positions[:, 0].astype(np.float64),
                foliage.mesh.positions[:, 1].astype(np.float64),
            )
            assert float(radial.max()) <= radius * 1.04 + 1e-4, seed
            positions = foliage.mesh.positions
            span = max(float(np.ptp(positions[:, 0])), float(np.ptp(positions[:, 1])))
            assert span == pytest.approx(2.0 * radius, rel=0.10), seed

    def test_the_silhouettes_are_deterministic_too(self) -> None:
        for stem, height, radius in (("cattail", 190.0, 28.0),
                                     ("water_lily", 12.0, 45.0)):
            first = build_silhouette(SPECIES[stem], 11, height, radius)
            second = build_silhouette(SPECIES[stem], 11, height, radius)
            assert [part.name for part in first] == [part.name for part in second]
            for a, b in zip(first, second, strict=True):
                assert np.array_equal(a.mesh.positions, b.mesh.positions)
                assert np.array_equal(a.mesh.indices, b.mesh.indices)

    def test_different_seeds_reshape_the_forged_plants(self) -> None:
        for sprite, height, radius in ((CATTAIL, 190.0, 28.0),
                                       (WATER_LILY, 12.0, 45.0)):
            first = _arrays(forge_plant(sprite, height, radius, seed=7, lod=LOD0,
                                        cache=None))
            second = _arrays(forge_plant(sprite, height, radius, seed=8, lod=LOD0,
                                         cache=None))
            assert [row[0] for row in first] == [row[0] for row in second]
            assert any(
                not np.array_equal(a[1], b[1])
                for a, b in zip(first, second, strict=True)
            )
