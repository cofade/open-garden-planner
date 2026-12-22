"""Unit tests for Plant Forge L3.1: core pipeline, broadleaf trees, LODs, golden meshes, and ForgeWorker (#387)."""

from __future__ import annotations

import ast
import colorsys
import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from open_garden_planner.core.plant_art import (
    CATEGORIES,
    PALETTES,
    SPECIES,
    WHITE_BARK_SHADE,
    SpriteRef,
    palette_key,
    recipe_for,
)
from open_garden_planner.core.plant_forge import (
    LOD0,
    LOD0_MAX_DISTANCE_CM,
    LOD0_TRIANGLE_BUDGET,
    LOD1,
    LOD1_MAX_DISTANCE_CM,
    LOD1_TRIANGLE_BUDGET,
    LOD2,
    LOD2_TRIANGLE_BUDGET,
    PART_FOLIAGE,
    PART_WOOD,
    ForgeCache,
    forge_plant,
    forge_record,
    forge_species_plant,
    select_lod,
    silhouette_iou,
)
from open_garden_planner.core.scene3d import (
    Material,
    Params,
    Record,
    RecordingSink,
    Transform,
    verify_builder,
)
from open_garden_planner.ui.view3d.forge_worker import ForgeWorker

REPO_ROOT = Path(__file__).resolve().parents[2]
FORGE_DIR = REPO_ROOT / "src" / "open_garden_planner" / "core" / "plant_forge"
GOLDEN_PATH = REPO_ROOT / "tests" / "fixtures" / "plant_forge" / "forged_trees_golden.json"

CANOPY_SPRITES: tuple[SpriteRef, ...] = tuple(
    [SpriteRef("species", k) for k, r in sorted(SPECIES.items()) if r["a"] == "canopy"]
    + [SpriteRef("categories", k) for k, r in sorted(CATEGORIES.items()) if r["a"] == "canopy"]
)


def _circle_ring(radius_cm: float, n: int = 32) -> tuple[tuple[float, float], ...]:
    return tuple(
        (radius_cm * math.cos(2.0 * math.pi * i / n), radius_cm * math.sin(2.0 * math.pi * i / n))
        for i in range(n)
    )


def _tree_record(
    sprite: SpriteRef,
    height_cm: float = 420.0,
    radius_cm: float = 180.0,
    *,
    item_id: str = "tree-1",
    seed: int = 101,
    east_cm: float = 0.0,
    north_cm: float = 0.0,
) -> Record:
    return Record(
        item_id=item_id,
        kind="TREE",
        name=sprite.name,
        shape="circle",
        footprints=(_circle_ring(radius_cm),),
        height_cm=height_cm,
        transform=Transform(east_cm=east_cm, north_cm=north_cm),
        material=Material(key="tree"),
        params=Params(
            {
                "sprite_species": sprite.name if sprite.group == "species" else "",
                "plant_category": sprite.name if sprite.group == "categories" else "round_deciduous",
                "radius_cm": radius_cm,
                "seed": seed,
            }
        ),
    )


def _linear_to_srgb01(lin: np.ndarray) -> np.ndarray:
    c = np.clip(lin, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * (c ** (1.0 / 2.4)) - 0.055)


def _hue_deg(rgb01: np.ndarray) -> float:
    h, _s, _v = colorsys.rgb_to_hsv(float(rgb01[0]), float(rgb01[1]), float(rgb01[2]))
    return h * 360.0


@pytest.mark.guard
class TestPlantForgeArchitecture:
    """Verify core/plant_forge stays strictly Qt-free."""

    def test_plant_forge_package_is_qt_free(self) -> None:
        py_files = sorted(FORGE_DIR.glob("*.py"))
        assert len(py_files) >= 7
        forbidden = {"PyQt6", "PySide6", "shiboken6"}
        for path in py_files:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        assert top not in forbidden, f"{path.name} imports {alias.name}"
                elif isinstance(node, ast.ImportFrom) and node.module:
                    parts = node.module.split(".")
                    assert not (set(parts) & forbidden), f"{path.name} imports {node.module}"
                    assert "ui" not in parts, f"{path.name} imports UI module {node.module}"


class TestL31BroadleafTreesAndBudgets:
    """Truth, LOD budgets, no-clones, and palette hue gates across all 19 canopy recipes."""

    @pytest.mark.parametrize("sprite", CANOPY_SPRITES, ids=lambda s: f"{s.group}/{s.name}")
    def test_dimensional_truth_and_verify_builder(self, sprite: SpriteRef) -> None:
        rec = _tree_record(sprite, height_cm=420.0, radius_cm=180.0, seed=101)
        parts = verify_builder(forge_record, rec, height_tolerance=0.03)
        part_names = {p.name for p in parts}
        assert PART_WOOD in part_names
        assert PART_FOLIAGE in part_names

        all_pos = np.concatenate([p.mesh.positions for p in parts], axis=0)
        z_min = float(all_pos[:, 2].min())
        z_max = float(all_pos[:, 2].max())
        span_x = float(all_pos[:, 0].max() - all_pos[:, 0].min())
        span_y = float(all_pos[:, 1].max() - all_pos[:, 1].min())
        max_span = max(span_x, span_y)

        assert z_min == pytest.approx(0.0, abs=1e-4)
        # Height within ±3 % gate
        assert abs(z_max - 420.0) <= 0.03 * 420.0
        # Spread within ±10 % gate
        assert abs(max_span - 360.0) <= 0.10 * 360.0

        # Wind sway convention: wood uv == 0, foliage uv.x rises from 0 to 1
        for p in parts:
            if p.name == PART_WOOD:
                assert float(np.abs(p.mesh.uvs).max()) == 0.0
            elif p.name == PART_FOLIAGE:
                assert float(p.mesh.uvs[:, 0].max()) == pytest.approx(1.0, abs=0.02)
                assert float(p.mesh.uvs[:, 1].min()) >= 0.0
                assert float(p.mesh.uvs[:, 1].max()) < 1.0

    @pytest.mark.parametrize("sprite", CANOPY_SPRITES, ids=lambda s: f"{s.group}/{s.name}")
    def test_lod_triangle_caps_and_ordering(self, sprite: SpriteRef) -> None:
        p0 = forge_plant(sprite, 420.0, 180.0, seed=101, lod=LOD0, cache=None)
        p1 = forge_plant(sprite, 420.0, 180.0, seed=101, lod=LOD1, cache=None)
        p2 = forge_plant(sprite, 420.0, 180.0, seed=101, lod=LOD2, cache=None)

        t0 = sum(p.mesh.triangle_count for p in p0)
        t1 = sum(p.mesh.triangle_count for p in p1)
        t2 = sum(p.mesh.triangle_count for p in p2)

        assert 0 < t2 <= LOD2_TRIANGLE_BUDGET == 800
        assert t2 < t1 <= LOD1_TRIANGLE_BUDGET == 6_000
        assert t1 < t0 <= LOD0_TRIANGLE_BUDGET == 25_000

    @pytest.mark.parametrize("sprite", CANOPY_SPRITES, ids=lambda s: f"{s.group}/{s.name}")
    def test_no_clones_across_seeds(self, sprite: SpriteRef) -> None:
        p_a = forge_plant(sprite, 420.0, 180.0, seed=101, lod=LOD0, cache=None)
        p_b = forge_plant(sprite, 420.0, 180.0, seed=202, lod=LOD0, cache=None)
        iou = silhouette_iou(p_a, p_b, 420.0, 180.0)
        assert iou < 0.95, f"{sprite}: silhouette IoU {iou:.4f} >= 0.95"

    @pytest.mark.parametrize("sprite", CANOPY_SPRITES, ids=lambda s: f"{s.group}/{s.name}")
    def test_foliage_hue_and_albedo_match_2d_palette(self, sprite: SpriteRef) -> None:
        parts = forge_plant(sprite, 420.0, 180.0, seed=101, lod=LOD0, cache=None)
        foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
        srgb = _linear_to_srgb01(foliage.colors[:, :3].astype(np.float64))

        # Albedo range [40..240] in 0..255 sRGB luma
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
        anchor_offsets = [(h - centre + 180.0) % 360.0 - 180.0 for h in anchor_hues]
        mean_hue = _hue_deg(srgb.mean(axis=0))
        mean_offset = (mean_hue - centre + 180.0) % 360.0 - 180.0
        assert min(anchor_offsets) - 5.0 <= mean_offset <= max(anchor_offsets) + 5.0

    def test_birch_white_bark_uses_shade_guard(self) -> None:
        parts = forge_plant(SpriteRef("species", "birch"), 500.0, 180.0, seed=7, lod=LOD0, cache=None)
        wood = next(p.mesh for p in parts if p.name == PART_WOOD)
        assert pytest.approx(0.7) == WHITE_BARK_SHADE
        # Shaded birch bark in linear light must stay well below 1.0 so low sun never clips
        assert float(wood.colors[:, :3].max()) <= 0.65

    def test_select_lod_distance_thresholds(self) -> None:
        # The floors for a plant of unknown (zero) height; ``lod_reaches`` moves them out
        # for a plant large on screen (#1209, tests/unit/test_plant_forge_lod.py).
        assert select_lod(0.0) == LOD0
        assert select_lod(LOD0_MAX_DISTANCE_CM) == LOD0
        assert select_lod(LOD0_MAX_DISTANCE_CM + 1.0) == LOD1
        assert select_lod(LOD1_MAX_DISTANCE_CM) == LOD1
        assert select_lod(LOD1_MAX_DISTANCE_CM + 1.0) == LOD2

    def test_forge_species_plant_resolves_whole_word(self) -> None:
        parts = forge_species_plant(
            "TREE",
            "Apple Tree",
            "Malus domestica",
            "fruit_tree",
            height_cm=380.0,
            radius_cm=160.0,
            seed=42,
            lod=LOD0,
            cache=None,
        )
        assert any(p.name == PART_FOLIAGE for p in parts)


class TestL31GoldenMeshesAndPerformance:
    """Verify the 40 golden tree meshes (10 species × 2 seeds × 2 stages) and ≤ 150 ms median."""

    def test_40_golden_tree_meshes_match(self) -> None:
        payload = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
        assert payload["count"] == 40
        entries = payload["entries"]
        assert len(entries) == 40

        for entry in entries:
            ref = SpriteRef("species", entry["species"])
            parts = forge_plant(
                ref,
                float(entry["height_cm"]),
                float(entry["radius_cm"]),
                seed=int(entry["seed"]),
                lod=LOD0,
                cache=None,
            )
            assert len(parts) == len(entry["parts"])
            for p, expected in zip(parts, entry["parts"], strict=True):
                m = p.mesh
                bmin, bmax = m.bounds()
                idx_sha = hashlib.sha256(m.indices.tobytes()).hexdigest()[:16]
                assert p.name == expected["name"]
                assert p.material_kind == expected["material_kind"]
                assert m.vertex_count == expected["vertex_count"]
                assert m.triangle_count == expected["triangle_count"]
                assert idx_sha == expected["indices_sha16"]
                np.testing.assert_allclose(bmin, expected["bounds_min"], atol=1e-3)
                np.testing.assert_allclose(bmax, expected["bounds_max"], atol=1e-3)
                np.testing.assert_allclose(m.positions.mean(axis=0), expected["mean_pos"], atol=1e-3)
                np.testing.assert_allclose(m.colors.mean(axis=0), expected["mean_col"], atol=1e-4)

    @pytest.mark.perf
    def test_median_build_time_under_150ms(self) -> None:
        durations_ms: list[float] = []
        for ref in CANOPY_SPRITES:
            t0 = time.perf_counter()
            forge_plant(ref, 420.0, 180.0, seed=303, lod=LOD0, cache=None)
            t1 = time.perf_counter()
            durations_ms.append((t1 - t0) * 1000.0)
        median_ms = float(np.median(durations_ms))
        assert median_ms <= 150.0, f"Median cold build time {median_ms:.2f} ms > 150 ms"


class TestForgeCacheAndWorker:
    """Verify ForgeCache LRU behaviour and ForgeWorker visible-first + latest-wins ordering."""

    def test_forge_cache_lru_eviction(self) -> None:
        from open_garden_planner.core.plant_forge import make_cache_key

        cache = ForgeCache(max_entries=2)
        ref = SpriteRef("species", "oak")
        forge_plant(ref, 400.0, 180.0, seed=1, lod=LOD2, cache=cache)
        forge_plant(ref, 400.0, 180.0, seed=2, lod=LOD2, cache=cache)
        assert len(cache) == 2
        assert cache.misses == 2
        # Hit seed=1 so seed=2 becomes LRU
        forge_plant(ref, 400.0, 180.0, seed=1, lod=LOD2, cache=cache)
        assert cache.hits == 1
        # Adding seed=3 evicts seed=2
        forge_plant(ref, 400.0, 180.0, seed=3, lod=LOD2, cache=cache)
        assert len(cache) == 2
        assert cache.get(make_cache_key("species", "oak", 2, LOD2, 400.0, 180.0)) is None
        assert cache.get(make_cache_key("species", "oak", 1, LOD2, 400.0, 180.0)) is not None

    def test_a_growing_tree_is_forged_per_size_bucket_not_per_day(self) -> None:
        """#973: a year time-lapse moves a tree's height by centimetres a day. The cache
        keeps one forged shape for a 2 % size bucket and stretches it to the day's exact
        height, so 365 days need a few dozen builds, and every day still shows its own
        size (height and scale exact; spread within the pin's 1.04 of the diameter)."""
        cache = ForgeCache(max_entries=128)
        ref = SpriteRef("species", "cherry_tree")
        truth_missed = 0
        for day in range(365):
            t = day / 364.0
            height = 300.0 * (1.0 + 0.9 * t)
            radius = height * 0.4
            parts = forge_plant(ref, height, radius, seed=7, lod=LOD2, cache=cache)
            top = max(float(p.mesh.positions[:, 2].max()) for p in parts if p.mesh.vertex_count)
            if abs(top - height) > 0.5:
                truth_missed += 1
            xy = np.concatenate([p.mesh.positions[:, :2] for p in parts if p.mesh.vertex_count])
            span = max(np.ptp(xy[:, 0]), np.ptp(xy[:, 1]))
            assert abs(span - 2.0 * radius) <= 0.10 * 2.0 * radius, day
        assert truth_missed == 0
        # h and r bucket independently, so the pair changes about twice per dimension
        # step: ~65 shapes for a 90 % season, against 365 reforges before #973.
        assert cache.misses <= 70, f"{cache.misses} reforges for a season of daily growth"
        assert cache.hits >= 295

    def test_a_growing_fence_climber_keeps_one_cache_entry(self) -> None:
        """#973 review: the support signature carried `distance_cm`, derived from the exact
        canopy radius, so a growing fence-trained climber was reforged every day. The key
        and the built support now use the same 2 %-of-radius bucket; the support's geometry
        still keys it, and the contact error is at most half a bucket step."""
        support = {
            "kind": "fence", "azimuth_deg": 0.0, "distance_cm": 10.0,
            "segment_cm": (-100.0, 90.0, 100.0, 90.0),
            "width_cm": 10.0, "height_cm": 180.0, "base_cm": 0.0,
        }
        cache = ForgeCache(max_entries=8)
        ref = SpriteRef("species", "jasmine")
        forge_plant(ref, 180.0, 180.0, seed=7, lod=LOD2, cache=cache, support=support)
        assert cache.misses == 1
        # 12.5 cm is near the far edge of the same 2 % bucket (step 3.58 cm at r=180.5).
        forge_plant(ref, 180.0, 180.5, seed=7, lod=LOD2, cache=cache,
                    support={**support, "distance_cm": 12.5})
        assert cache.misses == 1, "a 2.5 cm support-distance change rebuilt the climber"
        forge_plant(ref, 180.0, 180.5, seed=7, lod=LOD2, cache=cache,
                    support={**support, "segment_cm": (-100.0, 90.0, 100.0, 95.0)})
        assert cache.misses == 2, "a different support geometry must rebuild"

    def test_a_flown_path_decides_a_plants_detail_until_the_camera_takes_over_again(self) -> None:
        """A recording's frames show the detail the view would from there (L6, 3D review)."""
        sink = RecordingSink()
        worker = ForgeWorker(sink, cache=ForgeCache(max_entries=16))
        ref = SpriteRef("species", "apple_tree")
        near_the_flight = _tree_record(ref, item_id="a", east_cm=9000.0, north_cm=0.0)
        away_from_it = _tree_record(ref, item_id="b", east_cm=0.0, north_cm=9000.0)
        sink.begin()
        for record in (near_the_flight, away_from_it):
            sink.add(record.item_id, (), record.transform, record.material)
        sink.commit()
        camera = (20000.0, 20000.0, 170.0)
        worker.submit_snapshot([near_the_flight, away_from_it], camera_pos=camera)
        worker.drain()
        assert {key: state[1] for key, state in worker._applied_state.items()} == {"a": LOD2, "b": LOD2}

        worker.fly_path([(30000.0, 0.0, 100.0), (9000.0, -500.0, 100.0), (30000.0, 500.0, 100.0)])
        assert worker.pending_count == 1, "only what the flight passes"
        worker.drain()
        assert worker._applied_state["a"][1] == LOD0 and worker._applied_state["b"][1] == LOD2

        worker.update_camera(camera)
        assert worker.pending_count == 0, "a camera on the move changes nothing while it flies"
        worker.submit_snapshot([near_the_flight, away_from_it], camera_pos=camera)
        assert worker.pending_count == 0, "nor does a regrowth of the same plants"

        worker.fly_path(None)
        worker.drain()
        assert worker._applied_state["a"][1] == LOD2

    def test_ending_a_flight_drops_that_flights_in_flight_build(self) -> None:
        """A build the flight started must not land after the camera is back: nothing would
        re-queue that plant, so it stayed at the flight's fine detail until the camera moved
        (#738)."""
        from concurrent.futures import Future
        from typing import Any, cast

        sink = RecordingSink()
        worker = ForgeWorker(sink, cache=ForgeCache(max_entries=16))
        ref = SpriteRef("species", "apple_tree")
        record = _tree_record(ref, item_id="a", east_cm=9000.0, north_cm=0.0)
        sink.begin()
        sink.add(record.item_id, (), record.transform, record.material)
        sink.commit()
        camera = (20000.0, 20000.0, 170.0)
        worker.submit_snapshot([record], camera_pos=camera)
        worker.drain()
        assert worker._applied_state["a"][1] == LOD2

        worker.fly_path([(9000.0, -500.0, 100.0)])
        job = worker._pending.pop("a")          # the step that starts this build
        assert job.lod == LOD0
        done: Future[tuple[object, ...]] = Future()
        done.set_result(())
        worker._flight = (job, worker._epoch, done)   # type: ignore[assignment]
        worker._executor = cast(Any, object())        # only to reach the background path

        worker.fly_path(None)
        assert len(worker._pending) == 0, "the camera already has this plant at LOD2"
        worker.step()
        assert worker._flight is None
        assert worker._applied_state["a"][1] == LOD2, "the flight's fine build did not land"

    def test_forge_worker_orders_visible_plants_first(self) -> None:
        sink = RecordingSink()
        worker = ForgeWorker(sink, cache=ForgeCache(max_entries=16))

        # Camera at origin looking North (+Y):
        # - behind_close is at (0, -200) -> behind camera (dist 200)
        # - front_far is at (0, +900) -> in front of camera (dist 900)
        # - front_near is at (0, +300) -> in front of camera (dist 300)
        ref = SpriteRef("species", "apple_tree")
        r_behind = _tree_record(ref, item_id="behind_close", east_cm=0.0, north_cm=-200.0)
        r_far = _tree_record(ref, item_id="front_far", east_cm=0.0, north_cm=900.0)
        r_near = _tree_record(ref, item_id="front_near", east_cm=0.0, north_cm=300.0)

        sink.begin()
        for r in (r_behind, r_far, r_near):
            sink.add(r.item_id, (), r.transform, r.material)
        sink.commit()

        worker.submit_snapshot(
            [r_behind, r_far, r_near],
            camera_pos=(0.0, 0.0, 170.0),
            camera_forward=(0.0, 1.0, 0.0),
            force_lod=LOD2,
        )
        assert worker.pending_order() == ["front_near", "front_far", "behind_close"]

        upgraded_first = worker.step(max_items=1)
        assert upgraded_first == ["front_near"]
        upgraded_rest = worker.drain()
        assert upgraded_rest == ["front_far", "behind_close"]
        assert worker.pending_count == 0

    def test_forge_worker_latest_wins_supersedes_stale_records_and_completions(self) -> None:
        sink = RecordingSink()
        worker = ForgeWorker(sink, cache=ForgeCache(max_entries=16))
        ref = SpriteRef("species", "oak")

        r_v1 = _tree_record(ref, height_cm=300.0, radius_cm=140.0, item_id="oak-1", seed=10)
        r_v2 = _tree_record(ref, height_cm=480.0, radius_cm=210.0, item_id="oak-1", seed=10)

        sink.begin()
        sink.add("oak-1", (), r_v1.transform, r_v1.material)
        sink.commit()

        worker.submit_record(r_v1, lod=LOD2)
        stale_sig = r_v1.geometry_sig
        stale_parts = forge_record(r_v1, lod=LOD2, cache=None)

        # Supersede with v2 before v1 finishes
        worker.submit_record(r_v2, lod=LOD2)
        assert worker.pending_count == 1

        # Late completion of v1 must be rejected ("latest wins")
        assert worker.apply_completed("oak-1", stale_sig, LOD2, stale_parts) is False
        assert sink.item("oak-1").parts == ()

        # Stepping worker now builds and applies v2 (height 480 cm)
        assert worker.step(max_items=1) == ["oak-1"]
        applied_parts = sink.item("oak-1").parts
        assert len(applied_parts) > 0
        top_z = max(float(p.mesh.positions[:, 2].max()) for p in applied_parts)
        assert top_z == pytest.approx(480.0, rel=0.01)

    def test_prepare_for_sync_never_downgrades_forged_tree_on_warm_or_cold_growth(self) -> None:
        """#995: once a plant is forged, growth updates prepared for SceneSync keep a forged
        mesh on screen — from the warm 2 % bucket in ForgeCache when inside the bucket, or by
        stretching the last forged mesh when crossing into a cold bucket while queueing the
        background refinement."""
        cache = ForgeCache(max_entries=16)
        sink = RecordingSink()
        worker = ForgeWorker(sink, cache=cache)
        ref = SpriteRef("species", "cherry_tree")

        r0 = _tree_record(ref, height_cm=300.0, radius_cm=120.0, item_id="cherry-1", seed=17)
        sink.begin()
        sink.add("cherry-1", (), r0.transform, r0.material)
        sink.commit()

        worker.submit_snapshot([r0], force_lod=LOD2)
        assert worker.drain() == ["cherry-1"]
        initial_wood = next(p.mesh for p in sink.item("cherry-1").parts if p.name == PART_WOOD)
        assert initial_wood.vertex_count > 100

        # 1. Growth within the same 2 % bucket: warm cache hit, no background queue churn.
        r_same_bucket = _tree_record(ref, height_cm=300.8, radius_cm=120.3, item_id="cherry-1", seed=17)
        prepared_same = worker.prepare_for_sync({"cherry-1": r_same_bucket}, ("cherry-1",))
        assert "cherry-1" in prepared_same
        wood_same = next(p.mesh for p in prepared_same["cherry-1"] if p.name == PART_WOOD)
        assert wood_same.vertex_count == initial_wood.vertex_count
        top_same = max(float(p.mesh.positions[:, 2].max()) for p in prepared_same["cherry-1"])
        assert top_same == pytest.approx(300.8, abs=0.5)
        worker.invalidate(["cherry-1"])
        worker.submit_snapshot([r_same_bucket], force_lod=LOD2)
        assert worker.pending_count == 0, "warm bucket hit prepared in sync must not re-queue"

        # 2. Growth into a cold 2 % bucket: stretches the last forged mesh immediately and
        # queues the new bucket for background synthesis (never drops to v0 silhouette).
        r_cold_bucket = _tree_record(ref, height_cm=360.0, radius_cm=144.0, item_id="cherry-1", seed=17)
        prepared_cold = worker.prepare_for_sync({"cherry-1": r_cold_bucket}, ("cherry-1",))
        assert "cherry-1" in prepared_cold
        wood_cold = next(p.mesh for p in prepared_cold["cherry-1"] if p.name == PART_WOOD)
        assert wood_cold.vertex_count == initial_wood.vertex_count
        top_cold = max(float(p.mesh.positions[:, 2].max()) for p in prepared_cold["cherry-1"])
        assert top_cold == pytest.approx(360.0, abs=0.5)
        worker.invalidate(["cherry-1"])
        worker.submit_snapshot([r_cold_bucket], force_lod=LOD2)
        assert worker.pending_count == 1, "cold bucket miss still queues background refinement"
        assert worker.drain() == ["cherry-1"]
        assert worker.pending_count == 0

def _habit_tree_traits(species: str) -> Any:
    from open_garden_planner.core.plant_art import traits_for

    return traits_for(SpriteRef("species", species))


def _habit_skeleton(
    species: str, height: float, radius: float, seed: int, lod: int
) -> Any:
    from open_garden_planner.core.plant_forge.lod import lod_skeleton_budget
    from open_garden_planner.core.plant_forge.skeleton import grow_skeleton, tree_habit_for

    traits = _habit_tree_traits(species)
    base = (seed * 2654435761 + 0x9E3779B9) & 0xFFFFFFFFFFFFFFFF
    structure, fine, _leaf = np.random.SeedSequence(base).spawn(3)
    max_nodes, attractors, _sides = lod_skeleton_budget(lod, traits.branching.attractors)
    return grow_skeleton(
        height,
        radius,
        traits.crown,
        traits.branching,
        np.random.default_rng(structure),
        max_nodes=max_nodes,
        attractors=attractors,
        habit=tree_habit_for(traits.sprite),
        fine_rng=np.random.default_rng(fine),
        lod=lod,
    )


def _habit_terminal_slopes(skeleton: Any) -> np.ndarray:
    pos = skeleton.positions
    parent = skeleton.parents
    has_child = np.zeros(len(pos), dtype=bool)
    has_child[parent[1:]] = True
    slopes = []
    for ti in np.flatnonzero(~has_child):
        p = int(parent[ti])
        if p >= 0:
            d = pos[ti] - pos[p]
            length = float(np.linalg.norm(d))
            if length > 1e-9:
                slopes.append(float(d[2] / length))
    return np.asarray(slopes, dtype=np.float64)


def _habit_strong_lateral_fraction(skeleton: Any) -> float:
    pos = skeleton.positions
    parent = skeleton.parents
    order = skeleton.order
    edges = pos[1:] - pos[parent[1:]]
    lengths = np.linalg.norm(edges, axis=1)
    horizontal = np.hypot(edges[:, 0], edges[:, 1]) / np.maximum(lengths, 1e-9)
    lateral = (order[1:] >= 1) & (order[1:] <= 2)
    return float((horizontal[lateral] >= 0.65).mean())


class TestL31TreeHabits:
    """#1231: oak and birch branch habits, fine twigs and LOD rules."""

    def test_habit_records_are_private_immutable_and_keyed_by_resolved_sprite(self) -> None:
        from dataclasses import FrozenInstanceError

        from open_garden_planner.core.plant_forge.skeleton import (
            APPLE_HABIT,
            BIRCH_HABIT,
            CHERRY_HABIT,
            JAPANESE_MAPLE_HABIT,
            NEUTRAL_HABIT,
            OAK_HABIT,
            WILLOW_HABIT,
            tree_habit_for,
        )

        assert tree_habit_for(SpriteRef("species", "oak")) is OAK_HABIT
        assert tree_habit_for(SpriteRef("species", "birch")) is BIRCH_HABIT
        assert tree_habit_for(SpriteRef("species", "willow")) is WILLOW_HABIT
        assert tree_habit_for(SpriteRef("species", "japanese_maple")) is JAPANESE_MAPLE_HABIT
        assert tree_habit_for(SpriteRef("species", "apple_tree")) is APPLE_HABIT
        assert tree_habit_for(SpriteRef("species", "cherry_tree")) is CHERRY_HABIT
        assert tree_habit_for(SpriteRef("species", "pear_tree")) is NEUTRAL_HABIT
        assert tree_habit_for(SpriteRef("categories", "round_deciduous")) is NEUTRAL_HABIT
        assert tree_habit_for(None) is NEUTRAL_HABIT
        # #1235: the orchard and ornamental habits read differently in bare wood.
        assert CHERRY_HABIT.leader_persistence > APPLE_HABIT.leader_persistence
        assert CHERRY_HABIT.lateral_angle_deg < APPLE_HABIT.lateral_angle_deg
        assert WILLOW_HABIT.end_droop_deg > 0.0
        assert JAPANESE_MAPLE_HABIT.end_droop_deg < 0.0
        with pytest.raises(FrozenInstanceError):
            OAK_HABIT.name = "maple"  # type: ignore[misc]
        # Visual interpretation: oak reaches wider and bears heavier, lifting limbs;
        # birch keeps one dominant axis and lets its ends hang.
        assert OAK_HABIT.lateral_angle_deg > BIRCH_HABIT.lateral_angle_deg
        assert BIRCH_HABIT.leader_persistence > OAK_HABIT.leader_persistence
        assert OAK_HABIT.end_droop_deg < 0.0 < BIRCH_HABIT.end_droop_deg
        assert (
            OAK_HABIT.fork_height_band[1] - OAK_HABIT.fork_height_band[0]
            > BIRCH_HABIT.fork_height_band[1] - BIRCH_HABIT.fork_height_band[0]
        )

    @pytest.mark.parametrize("seed", [7, 303, 1024])
    def test_oak_primary_plan_has_a_wider_strong_lateral_band(self, seed: int) -> None:
        from open_garden_planner.core.plant_forge.skeleton import (
            _build_primary_plan,
            tree_habit_for,
        )

        def band(species: str) -> tuple[float, int, tuple[float, float, float]]:
            traits = _habit_tree_traits(species)
            habit = tree_habit_for(traits.sprite)
            limbs = _build_primary_plan(
                habit, 950.0, 400.0, traits.crown, traits.branching,
                np.random.default_rng(seed), (0.0, 0.0),
            )
            zs = [
                float(lb.points[0, 2])
                for lb in limbs
                if lb.order == 1 and lb.role == "lateral"
            ]
            return max(zs) - min(zs), len(zs), habit.child_counts

        oak_band, oak_limbs, oak_children = band("oak")
        birch_band, birch_limbs, birch_children = band("birch")
        assert oak_band > birch_band
        assert oak_limbs > birch_limbs
        # Oak carries more strong lateral subdivisions than birch at the same orders.
        assert sum(oak_children[1:3]) > sum(birch_children[1:3])

    @pytest.mark.parametrize("seed", [7, 303, 1024])
    @pytest.mark.parametrize("lod", [0, 1])
    def test_birch_terminals_droop_more_than_oak_in_each_seed(
        self, seed: int, lod: int
    ) -> None:
        oak = _habit_skeleton("oak", 950.0, 400.0, seed, lod)
        birch = _habit_skeleton("birch", 950.0, 400.0, seed, lod)
        oak_down = float((_habit_terminal_slopes(oak) < -0.15).mean())
        birch_down = float((_habit_terminal_slopes(birch) < -0.15).mean())
        assert birch_down > oak_down, (seed, lod, oak_down, birch_down)
        assert _habit_strong_lateral_fraction(oak) > _habit_strong_lateral_fraction(birch)

    @pytest.mark.parametrize("species,height,radius", [("oak", 950.0, 400.0), ("birch", 929.0, 148.0)])
    @pytest.mark.parametrize("lod", [0, 1, 2])
    def test_habit_skeletons_are_rooted_acyclic_with_thickest_continuation(
        self, species: str, height: float, radius: float, lod: int
    ) -> None:
        from open_garden_planner.core.plant_forge.lod import lod_skeleton_budget

        cap = max(lod_skeleton_budget(lod, _habit_tree_traits(species).branching.attractors)[0], 32)
        for seed in (7, 303, 1024):
            sk = _habit_skeleton(species, height, radius, seed, lod)
            n = len(sk.positions)
            assert 0 < n <= cap
            assert sk.parents[0] == -1
            assert np.all(sk.parents[1:] >= 0)
            assert np.all(sk.parents[1:] < np.arange(1, n))
            assert np.all(np.isfinite(sk.positions))
            assert np.all(np.isfinite(sk.radii)) and np.all(sk.radii > 0.0)
            children: list[list[int]] = [[] for _ in range(n)]
            for i in range(1, n):
                children[int(sk.parents[i])].append(i)
            edge_lengths = np.linalg.norm(sk.positions[1:] - sk.positions[sk.parents[1:]], axis=1)
            assert float(edge_lengths.min()) > 1e-6
            # A child never jumps thicker than its parent; a fork's continuation
            # is its thickest child (so the main axis reads thicker than offshoots).
            assert np.all(sk.radii[sk.parents[1:]] >= sk.radii[1:] - 1e-9)
            for p, kids in enumerate(children):
                if not kids:
                    continue
                top = max(float(sk.radii[k]) for k in kids)
                cont = int(sk.continuation[p])
                assert cont in kids
                assert float(sk.radii[cont]) == pytest.approx(top, abs=1e-9)
            # All nodes reach the single root.
            seen = np.zeros(n, dtype=bool)
            stack = [0]
            while stack:
                node = stack.pop()
                seen[node] = True
                stack.extend(children[node])
            assert bool(seen.all())
            assert float(sk.positions[:, 2].min()) >= 0.0
            assert float(sk.positions[:, 2].max()) <= height + 1e-6

    @pytest.mark.parametrize("lod", [0, 1, 2])
    def test_habit_skeleton_survives_a_tiny_node_cap(self, lod: int) -> None:
        """#1231 review P1: a primary plan larger than a tiny max_nodes must not raise
        a broadcast ValueError and must stay a rooted, finite, positive-radius tree."""
        from open_garden_planner.core.plant_forge.skeleton import OAK_HABIT, grow_skeleton

        traits = _habit_tree_traits("oak")
        for max_nodes in (32, 40):
            sk = grow_skeleton(
                400.0,
                200.0,
                traits.crown,
                traits.branching,
                np.random.default_rng(7),
                max_nodes=max_nodes,
                habit=OAK_HABIT,
                lod=lod,
            )
            pos, parents, radii = sk.positions, sk.parents, sk.radii
            n = len(pos)
            assert n > 0
            assert parents[0] == -1
            assert np.all(parents[1:] >= 0)
            assert np.all(parents[1:] < np.arange(1, n))
            assert np.all(np.isfinite(pos))
            assert np.all(np.isfinite(radii)) and np.all(radii > 0.0)
            edge_lengths = np.linalg.norm(pos[1:] - pos[parents[1:]], axis=1)
            assert float(edge_lengths.min()) > 1e-6
            assert float(pos[:, 2].min()) >= 0.0
            assert float(pos[:, 2].max()) <= 400.0 + 1e-6
            children: list[list[int]] = [[] for _ in range(n)]
            for i in range(1, n):
                children[int(parents[i])].append(i)
            seen = np.zeros(n, dtype=bool)
            stack = [0]
            while stack:
                node = stack.pop()
                seen[node] = True
                stack.extend(children[node])
            assert bool(seen.all())

    @pytest.mark.parametrize("seed", [7, 303, 1024])
    def test_birch_leader_apex_tapers_into_fine_twigs(self, seed: int) -> None:
        """#1231 P2: the leader tip is thin and takes the first fine-twig pass."""
        from open_garden_planner.core.plant_forge.skeleton import FINE_TWIG_ORDER

        sk = _habit_skeleton("birch", 950.0, 400.0, seed, 0)
        lead = np.flatnonzero(sk.order == 0)
        top = int(lead[np.argmax(sk.positions[lead, 2])])
        assert 2.0 * float(sk.radii[top]) < 5.5
        children = np.flatnonzero(sk.parents == top)
        assert len(children) > 0
        assert bool((sk.order[children] == FINE_TWIG_ORDER).any())

    def test_side_branch_socket_ring_is_capped_to_the_child_radius(self) -> None:
        """#1231 P2: a side-branch root ring never flares to the parent's full radius."""
        from open_garden_planner.core.plant_forge.skeleton import Skeleton
        from open_garden_planner.core.plant_forge.tube import limb_tubes

        skeleton = Skeleton(
            positions=np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 100.0], [40.0, 0.0, 30.0]]),
            parents=np.array([-1, 0, 0], dtype=np.int32),
            radii=np.array([5.0, 4.0, 1.0], dtype=np.float64),
            order=np.array([0, 0, 1], dtype=np.int32),
            tip_indices=np.array([2], dtype=np.int32),
            continuation=np.array([1, -1, -1], dtype=np.int32),
        )
        geo = limb_tubes(skeleton, sides=6, color_rgba=(0.2, 0.1, 0.05, 1.0))
        # Root chain [0, 1] uses two rings (12 vertices); the side chain [0, 2] opens next.
        side_root_ring = geo.pos[12:18].astype(np.float64)
        radius = np.linalg.norm(side_root_ring, axis=1).mean()
        assert float(radius) == pytest.approx(1.15, abs=1e-4)

    @pytest.mark.parametrize("species", ["oak", "birch"])
    @pytest.mark.parametrize("seed", [7, 303, 1024])
    def test_mature_principal_limbs_subdivide_beyond_every_limb(
        self, species: str, seed: int
    ) -> None:
        from open_garden_planner.core.plant_forge.skeleton import FINE_TWIG_ORDER

        sk = _habit_skeleton(species, 950.0, 400.0, seed, 0)
        pos, parent, order = sk.positions, sk.parents, sk.order
        n = len(pos)
        max_order = order.astype(int).copy()
        for i in range(n - 1, 0, -1):
            p = int(parent[i])
            max_order[p] = max(max_order[p], max_order[i])
        principal = [
            i
            for i in range(1, n)
            if order[int(parent[i])] == 0 and order[i] == 1
        ]
        assert principal
        assert all(max_order[i] >= 2 for i in principal)
        assert all(max_order[i] >= 3 for i in principal)
        assert int(max(order)) == FINE_TWIG_ORDER
        fine = np.flatnonzero(order == FINE_TWIG_ORDER)
        assert len(fine) > 0
        for i in fine:
            p = int(parent[i])
            assert sk.radii[i] < sk.radii[p]
            d = pos[i] - pos[p]
            assert float(np.linalg.norm(d)) > 0.0

    @pytest.mark.parametrize("species", ["oak", "birch"])
    @pytest.mark.parametrize("seed", [7, 303])
    def test_fine_pass_keeps_macro_radii_and_charges_spare_capacity(
        self, species: str, seed: int, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from open_garden_planner.core.plant_forge import skeleton as skmod
        from open_garden_planner.core.plant_forge.budget import plan_forge_allocation
        from open_garden_planner.core.plant_forge.lod import lod_skeleton_budget
        from open_garden_planner.core.plant_forge.skeleton import (
            FINE_TWIG_ORDER,
            grow_skeleton,
            tree_habit_for,
        )
        from open_garden_planner.core.plant_forge.trees import bark_linear_rgba
        from open_garden_planner.core.plant_forge.tube import limb_tubes

        traits = _habit_tree_traits(species)
        height, radius = 950.0, 400.0
        base = (seed * 2654435761 + 0x9E3779B9) & 0xFFFFFFFFFFFFFFFF
        structure, fine, _leaf = np.random.SeedSequence(base).spawn(3)
        max_nodes, attractors, sides = lod_skeleton_budget(0, traits.branching.attractors)
        kwargs = {
            "max_nodes": max_nodes,
            "attractors": attractors,
            "habit": tree_habit_for(traits.sprite),
            "fine_rng": np.random.default_rng(fine),
            "lod": 0,
        }
        sk = grow_skeleton(height, radius, traits.crown, traits.branching,
                           np.random.default_rng(structure), **kwargs)
        # A no-pass control: same macro capacity and streams, zero spare triangle room.
        original_budget = skmod.triangle_budget_for_lod
        monkeypatch.setattr(skmod, "triangle_budget_for_lod", lambda _lod: 0)
        control = grow_skeleton(height, radius, traits.crown, traits.branching,
                                np.random.default_rng(structure), **kwargs)
        monkeypatch.setattr(skmod, "triangle_budget_for_lod", original_budget)
        m = len(control.positions)
        assert FINE_TWIG_ORDER not in {int(o) for o in control.order}
        assert len(sk.positions) > m
        assert int((sk.order[m:] == FINE_TWIG_ORDER).sum()) == len(sk.positions) - m
        np.testing.assert_array_equal(sk.positions[:m], control.positions)
        np.testing.assert_array_equal(sk.parents[:m], control.parents)
        np.testing.assert_array_equal(sk.radii[:m], control.radii)
        assert float(sk.radii[0]) == pytest.approx(float(control.radii[0]), rel=1e-12)
        # Fine runs stay short (<= half a macro step), taper, and fit the node cap.
        step = max(height * 0.048, 1.5)
        fine_ids = np.flatnonzero(sk.order == FINE_TWIG_ORDER)
        assert len(fine_ids) <= max_nodes - m
        max_len = max(
            float(np.linalg.norm(sk.positions[i] - sk.positions[int(sk.parents[i])]))
            for i in fine_ids
        )
        assert max_len <= 0.5 * step + 1e-6
        roots = [int(i) for i in fine_ids if int(sk.parents[int(sk.parents[i])]) < m or sk.order[int(sk.parents[i])] != FINE_TWIG_ORDER]
        assert len(roots) >= 2
        wood = limb_tubes(sk, sides=sides, color_rgba=bark_linear_rgba(traits.branching), fine_sides=3)
        control_wood = limb_tubes(control, sides=sides,
                                  color_rgba=bark_linear_rgba(traits.branching), fine_sides=3)
        assert wood.triangle_count > control_wood.triangle_count
        allocation = plan_forge_allocation(
            traits, height, radius, lod=0, wood_triangles=wood.triangle_count,
            wood_vertices=wood.vertex_count,
        )
        assert allocation.wood == wood.triangle_count
        assert allocation.total_planned_triangles <= LOD0_TRIANGLE_BUDGET
        assert allocation.leaf_count > 0

    @pytest.mark.parametrize("species", ["oak", "birch"])
    @pytest.mark.parametrize("seed", [7, 303, 1024])
    def test_primary_fork_directions_are_shared_across_lods(self, species: str, seed: int) -> None:
        def directions(lod: int) -> np.ndarray:
            sk = _habit_skeleton(species, 950.0, 400.0, seed, lod)
            pos, parent, order = sk.positions, sk.parents, sk.order
            dirs = []
            for i in range(1, len(pos)):
                p = int(parent[i])
                if order[p] == 0 and order[i] == 1:
                    d = pos[i] - pos[p]
                    dirs.append(d / float(np.linalg.norm(d)))
            return np.asarray(dirs)

        d0 = directions(0)
        assert len(d0) > 0
        for lod in (1, 2):
            other = directions(lod)
            assert len(other) == len(d0)
            np.testing.assert_allclose(
                np.sort(other, axis=0), np.sort(d0, axis=0), atol=1e-12
            )

    @pytest.mark.parametrize("species", ["oak", "birch"])
    def test_structure_and_fine_seed_streams_are_independent(self, species: str) -> None:
        from open_garden_planner.core.plant_forge.lod import lod_skeleton_budget
        from open_garden_planner.core.plant_forge.skeleton import (
            FINE_TWIG_ORDER,
            grow_skeleton,
            tree_habit_for,
        )

        traits = _habit_tree_traits(species)
        max_nodes, attractors, _sides = lod_skeleton_budget(0, traits.branching.attractors)
        habit = tree_habit_for(traits.sprite)
        a = grow_skeleton(
            950.0, 400.0, traits.crown, traits.branching, np.random.default_rng(11),
            max_nodes=max_nodes, attractors=attractors, habit=habit,
            fine_rng=np.random.default_rng(22), lod=0,
        )
        same = grow_skeleton(
            950.0, 400.0, traits.crown, traits.branching, np.random.default_rng(11),
            max_nodes=max_nodes, attractors=attractors, habit=habit,
            fine_rng=np.random.default_rng(22), lod=0,
        )
        other_fine = grow_skeleton(
            950.0, 400.0, traits.crown, traits.branching, np.random.default_rng(11),
            max_nodes=max_nodes, attractors=attractors, habit=habit,
            fine_rng=np.random.default_rng(33), lod=0,
        )
        np.testing.assert_array_equal(a.positions, same.positions)
        np.testing.assert_array_equal(a.radii, same.radii)
        macro = int((a.order != FINE_TWIG_ORDER).sum())
        np.testing.assert_array_equal(a.positions[:macro], other_fine.positions[:macro])
        np.testing.assert_array_equal(a.radii[:macro], other_fine.radii[:macro])
        fine_a = a.positions[a.order == FINE_TWIG_ORDER]
        fine_b = other_fine.positions[other_fine.order == FINE_TWIG_ORDER]
        assert len(fine_a) > 0 and len(fine_b) > 0
        assert not (fine_a.shape == fine_b.shape and np.array_equal(fine_a, fine_b))

    @pytest.mark.parametrize("species", ["oak", "birch"])
    @pytest.mark.parametrize("lod", [0, 1, 2])
    def test_habit_forge_is_deterministic_cached_and_uncached_across_levels(
        self, species: str, lod: int
    ) -> None:
        from open_garden_planner.core.plant_forge.cache import quantised_size_cm

        ref = SpriteRef("species", species)
        # At bucket-centred dimensions the cached build uses the exact same size.
        height = quantised_size_cm(420.0)
        radius = quantised_size_cm(180.0)
        plain = forge_plant(ref, height, radius, seed=7, lod=lod, cache=None)
        again = forge_plant(ref, height, radius, seed=7, lod=lod, cache=None)
        cache = ForgeCache()
        cached = forge_plant(ref, height, radius, seed=7, lod=lod, cache=cache)
        hit = forge_plant(ref, height, radius, seed=7, lod=lod, cache=cache)
        assert cache.hits >= 1
        for parts in (again, cached, hit):
            assert [p.name for p in parts] == [p.name for p in plain]
            for a, b in zip(parts, plain, strict=True):
                for field in ("positions", "normals", "colors", "uvs", "indices"):
                    np.testing.assert_array_equal(
                        getattr(a.mesh, field), getattr(b.mesh, field)
                    )

    def test_neutral_control_and_five_stem_override_stay_on_the_legacy_path(self) -> None:
        from open_garden_planner.core.plant_art.traits3d import BranchingTraits, CrownTraits
        from open_garden_planner.core.plant_forge.lod import lod_skeleton_budget
        from open_garden_planner.core.plant_forge.skeleton import (
            NEUTRAL_HABIT,
            OAK_HABIT,
            grow_skeleton,
            tree_habit_for,
        )

        pear = _habit_tree_traits("pear_tree")
        assert tree_habit_for(pear.sprite) is NEUTRAL_HABIT
        max_nodes, attractors, _sides = lod_skeleton_budget(0, pear.branching.attractors)
        neutral = grow_skeleton(
            420.0, 180.0, pear.crown, pear.branching, np.random.default_rng(5),
            max_nodes=max_nodes, attractors=attractors, lod=0,
        )
        explicit = grow_skeleton(
            420.0, 180.0, pear.crown, pear.branching, np.random.default_rng(5),
            max_nodes=max_nodes, attractors=attractors, habit=NEUTRAL_HABIT, lod=0,
        )
        np.testing.assert_array_equal(neutral.positions, explicit.positions)
        np.testing.assert_array_equal(neutral.radii, explicit.radii)
        np.testing.assert_array_equal(neutral.parents, explicit.parents)

        # A five-stem override is authoritative: the habit pass never runs for it.
        crown = CrownTraits("vase", trunk_share=0.45)
        five = BranchingTraits(basal_stems=5, fork_height_share=0.2, fork_spread_deg=55.0)
        legacy = grow_skeleton(
            600.0, 250.0, crown, five, np.random.default_rng(9),
            max_nodes=32, attractors=16, lod=2,
        )
        habit_but_five = grow_skeleton(
            600.0, 250.0, crown, five, np.random.default_rng(9),
            max_nodes=32, attractors=16, habit=OAK_HABIT, lod=2,
        )
        np.testing.assert_array_equal(legacy.positions, habit_but_five.positions)
        np.testing.assert_array_equal(legacy.radii, habit_but_five.radii)
        child_counts = np.bincount(legacy.parents[legacy.parents >= 0], minlength=len(legacy.parents))
        assert int(child_counts.max()) >= 5

    @pytest.mark.parametrize("seed", [7, 303, 1024])
    def test_crown_share_and_lean_stay_authoritative_in_the_habit_path(self, seed: int) -> None:
        from dataclasses import replace

        from open_garden_planner.core.plant_forge.lod import lod_skeleton_budget
        from open_garden_planner.core.plant_forge.skeleton import (
            grow_skeleton,
            tree_habit_for,
        )

        traits = _habit_tree_traits("oak")
        habit = tree_habit_for(traits.sprite)
        max_nodes, attractors, _sides = lod_skeleton_budget(0, traits.branching.attractors)
        high = replace(traits.crown, trunk_share=0.55)
        sk_high = grow_skeleton(
            600.0, 250.0, high, traits.branching, np.random.default_rng(seed),
            max_nodes=max_nodes, attractors=attractors, habit=habit, lod=0,
        )
        pos, parent, order = sk_high.positions, sk_high.parents, sk_high.order
        attach_z = [
            float(pos[int(parent[i]), 2]) / 600.0
            for i in range(1, len(pos))
            if order[int(parent[i])] == 0 and order[i] == 1
        ]
        assert attach_z and min(attach_z) >= 0.54

        leaning = replace(traits.crown, lobe_bias_az_deg=90.0, lobe_bias_strength=0.3)
        plain = grow_skeleton(
            600.0, 250.0, traits.crown, traits.branching, np.random.default_rng(seed),
            max_nodes=max_nodes, attractors=attractors, habit=habit, lod=0,
        )
        east = grow_skeleton(
            600.0, 250.0, leaning, traits.branching, np.random.default_rng(seed),
            max_nodes=max_nodes, attractors=attractors, habit=habit, lod=0,
        )
        tips_plain = plain.positions[plain.tip_indices]
        tips_east = east.positions[east.tip_indices]
        assert float(tips_east[:, 0].mean()) > float(tips_plain[:, 0].mean()) + 5.0
        assert float(np.hypot(*east.positions[:, :2].T).max()) <= 250.0 * 1.10
