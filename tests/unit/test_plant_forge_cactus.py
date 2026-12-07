"""The cactus form of the Plant Forge (#1196).

The cactus recipe is a rosette with the 2D flag ``barrel=True``. Before this fix the
forge followed the recipe's archetype letter alone, so eye level showed a mound of
broad leaves — the user's manual-test finding on PR #1196. These tests pin the one
form that replaces it: a ribbed barrel (a plant as wide as it is tall) or a ribbed
column with opposite arm pairs, pale areoles and spines, no leaf rosette and no
seasonal claim. The 2D sprite and its ``"rosette"`` letter do not change.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from open_garden_planner.core.plant_art import (
    ARCHETYPES,
    CATEGORIES,
    SPECIES,
    SpriteRef,
    recipe_for,
    traits_for,
)
from open_garden_planner.core.plant_forge import (
    LOD0,
    LOD0_TRIANGLE_BUDGET,
    LOD1,
    LOD1_TRIANGLE_BUDGET,
    LOD2,
    LOD2_TRIANGLE_BUDGET,
    PART_FOLIAGE,
    PART_WOOD,
    forge_plant,
    forge_record,
    plan_cactus,
    silhouette_iou,
)
from open_garden_planner.core.scene3d import (
    Material,
    Params,
    Record,
    Transform,
    verify_builder,
)

CACTUS = SpriteRef("species", "cactus")


def _circle_ring(radius_cm: float, n: int = 32) -> tuple[tuple[float, float], ...]:
    return tuple(
        (radius_cm * math.cos(2.0 * math.pi * i / n), radius_cm * math.sin(2.0 * math.pi * i / n))
        for i in range(n)
    )


def _record(height_cm: float, radius_cm: float) -> Record:
    return Record(
        item_id="cactus-record",
        kind="PERENNIAL",
        name="cactus",
        shape="circle",
        footprints=(_circle_ring(radius_cm),),
        height_cm=height_cm,
        transform=Transform(),
        material=Material(key="plant"),
        params=Params(
            {
                "sprite_species": "Prickly Pear",
                "plant_category": "",
                "radius_cm": radius_cm,
                "seed": 101,
            }
        ),
    )


def _parts(height_cm: float, radius_cm: float, lod: int = LOD0, seed: int = 101):
    return forge_plant(CACTUS, height_cm, radius_cm, seed=seed, lod=lod, cache=None)


class TestTheCactusForm:
    def test_the_barrel_recipe_is_the_only_cactus(self) -> None:
        recipe = recipe_for(CACTUS)
        assert recipe["a"] == "rosette" and recipe.get("barrel") is True
        assert traits_for(CACTUS).archetype == "cactus"

        others = [SpriteRef("species", name) for name in SPECIES if name != "cactus"] + [
            SpriteRef("categories", name) for name in CATEGORIES
        ]
        assert all(traits_for(sprite).archetype in ARCHETYPES for sprite in others)
        assert all(traits_for(sprite).archetype != "cactus" for sprite in others)

    def test_a_barrel_is_armless_and_a_column_carries_opposite_pairs(self) -> None:
        barrel = plan_cactus(100.0, 50.0, np.random.default_rng(7))
        assert not barrel.tall
        assert barrel.arms == ()

        prickly = plan_cactus(500.0, 200.0, np.random.default_rng(7))
        assert prickly.tall   # a column profile, with the pair below
        assert len(prickly.arms) == 2
        first, second = prickly.arms
        assert (second.azimuth - first.azimuth) % (2.0 * math.pi) == pytest.approx(math.pi)
        assert first.length_cm == pytest.approx(second.length_cm)
        assert first.radius_cm == pytest.approx(second.radius_cm)
        assert first.tilt == pytest.approx(second.tilt)

        saguaro = plan_cactus(1500.0, 75.0, np.random.default_rng(7))
        assert saguaro.tall
        assert len(saguaro.arms) in (2, 4)
        for index in range(0, len(saguaro.arms), 2):
            first, second = saguaro.arms[index], saguaro.arms[index + 1]
            assert (second.azimuth - first.azimuth) % (2.0 * math.pi) == pytest.approx(math.pi)
            assert first.length_cm == pytest.approx(second.length_cm)

    @pytest.mark.parametrize(
        ("height_cm", "radius_cm"),
        [(500.0, 200.0), (100.0, 50.0), (1500.0, 75.0)],
        ids=["prickly-pear", "golden-barrel", "saguaro"],
    )
    def test_dimensional_truth_and_verify_builder(
        self, height_cm: float, radius_cm: float
    ) -> None:
        parts = verify_builder(forge_record, _record(height_cm, radius_cm), height_tolerance=0.03)
        names = {part.name for part in parts}
        assert names == {PART_FOLIAGE}   # a cactus body is green from the ground up
        assert PART_WOOD not in names

        all_pos = np.concatenate([part.mesh.positions for part in parts], axis=0)
        assert float(all_pos[:, 2].min()) == pytest.approx(0.0, abs=1e-4)
        assert float(all_pos[:, 2].max()) == pytest.approx(height_cm, rel=0.03)
        span = max(float(np.ptp(all_pos[:, 0])), float(np.ptp(all_pos[:, 1])))
        assert span == pytest.approx(2.0 * radius_cm, rel=0.10)

    @pytest.mark.parametrize(
        ("height_cm", "radius_cm"),
        [(500.0, 200.0), (100.0, 50.0), (1500.0, 75.0)],
        ids=["prickly-pear", "golden-barrel", "saguaro"],
    )
    def test_lod_triangle_caps_and_ordering(self, height_cm: float, radius_cm: float) -> None:
        counts = [
            sum(part.mesh.triangle_count for part in _parts(height_cm, radius_cm, lod))
            for lod in (LOD0, LOD1, LOD2)
        ]
        assert 0 < counts[2] <= LOD2_TRIANGLE_BUDGET == 800
        assert counts[2] < counts[1] <= LOD1_TRIANGLE_BUDGET == 6_000
        assert counts[1] < counts[0] <= LOD0_TRIANGLE_BUDGET == 25_000

    def test_the_ribs_are_geometry_not_paint(self) -> None:
        height_cm, radius_cm = 500.0, 200.0
        positions = np.concatenate([p.mesh.positions for p in _parts(height_cm, radius_cm)], axis=0)
        # The fit may shorten the body by a per-mille if a crown spine overshoots the
        # top, so find the ring in a band rather than at an exact z.
        ring = positions[np.abs(positions[:, 2] - 0.45 * height_cm) < 0.015 * height_cm]
        # The body's ring, without the arms that may cross this height.
        radii = np.hypot(ring[:, 0], ring[:, 1])
        body = radii[radii < 0.90 * radius_cm]
        assert body.size > 20
        assert float(body.max() / body.min()) > 1.12

    def test_a_basal_pup_never_lifts_the_barrel(self) -> None:
        """The shared fit lifts the plant to its lowest vertex: a pup below z = 0
        would leave the main barrel standing in the air (review 4, P1)."""
        def plan_for(seed: int):
            mixed = ((seed * 2654435761) ^ 0x1196CA27) & 0xFFFFFFFFFFFFFFFF
            return plan_cactus(100.0, 100.0, np.random.default_rng(mixed))

        seed = next(seed for seed in range(64) if plan_for(seed).arms)
        for arm in plan_for(seed).arms:
            # The arm's widest ring is its lowest point when tilted; the rib crest
            # adds 8.5 %.
            lowest = arm.z_cm - 1.085 * arm.radius_cm * math.sin(arm.tilt)
            assert lowest >= 1.0 - 1e-6
        parts = forge_plant(CACTUS, 100.0, 100.0, seed=seed, lod=LOD0, cache=None)
        z = np.concatenate([part.mesh.positions[:, 2] for part in parts])
        assert float(z.min()) == pytest.approx(0.0, abs=1e-4)
        # The pup is clear (above), so every ground vertex is the main body's own
        # bottom ring plus cap (44 + 45 at LOD0); a lifted barrel would leave only
        # the pup's clipped sole down there.
        assert int(np.count_nonzero(z < 1e-3)) >= 40

    def test_a_cactus_makes_no_seasonal_claim(self) -> None:
        traits = traits_for(CACTUS)
        assert traits.deciduous is False
        assert traits.bloom_months == ()
        assert traits.fruit_months == ()
        assert traits.flower is None
        names = {part.name for part in _parts(500.0, 200.0)}
        assert names == {PART_FOLIAGE}

    def test_seeds_change_a_columns_silhouette(self) -> None:
        for height_cm, radius_cm in ((500.0, 200.0), (1500.0, 75.0)):
            first = _parts(height_cm, radius_cm, seed=101)
            second = _parts(height_cm, radius_cm, seed=202)
            iou = silhouette_iou(first, second, height_cm, radius_cm)
            assert iou < 0.95, f"{height_cm}x{radius_cm}: silhouette IoU {iou:.4f} >= 0.95"
