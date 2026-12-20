"""End-to-end integration tests for Phase 17 L3 "Plant Forge" (#387).

Exercises the complete pipeline:
- Live `CanvasScene` items (trees, shrubs, perennials, trellises, fences) ->
  `snapshot_records` -> `SceneSync` / `ForgeWorker` -> `RecordingSink`;
- All 13 plant archetypes forged from the shared 2D recipe table (`core.plant_art`);
- Climber support resolution (`TRELLIS` parent -> nearest `FENCE`/`PERGOLA` <= 50 cm -> bean poles);
- `ForgeWorker` priority ordering (`visible plants first, latest wins`) and LOD switching;
- Seasonal phenology date scrubbing (`core.phenology`) across Northern and Southern hemispheres;
- L3.6 cold-vs-warm build latency verification confirming in-memory `ForgeCache` suffices without disk cache.
"""

from __future__ import annotations

import datetime
import time
from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.object_height import standing_base_cm
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.plant_art import ARCHETYPES, CATEGORIES, SPECIES, SpriteRef
from open_garden_planner.core.plant_forge import (
    LOD0,
    LOD1,
    PARAM_CLIMBER_SUPPORT,
    PART_FOLIAGE,
    PART_WOOD,
    SEASONAL_PARTS,
    SUPPORT_BEAN_POLES,
    SUPPORT_FENCE,
    SUPPORT_TRELLIS,
    ForgeCache,
    enrich_climber_records,
    forge_plant,
    register_forged_plants,
)
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.core.scene3d import RecordingSink, SceneSync
from open_garden_planner.core.scene3d.builders import production_registry
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.geometry import resize_object
from open_garden_planner.ui.operations.properties import set_object_height
from open_garden_planner.ui.view3d.forge_worker import ForgeWorker
from open_garden_planner.ui.view3d.snapshot import snapshot_records


def _add_plant_circle(
    scene: CanvasScene,
    object_type: ObjectType,
    scene_x: float,
    scene_y: float,
    radius_cm: float,
    height_cm: float,
    species_name: str,
    *,
    parent_bed_id: str | None = None,
) -> CircleItem:
    item = CircleItem(
        scene_x,
        scene_y,
        radius_cm,
        object_type=object_type,
        metadata={
            "height_cm": height_cm,
            "plant_species": {"common_name": species_name},
        },
    )
    item.plant_species = species_name
    if parent_bed_id is not None:
        item.parent_bed_id = parent_bed_id
    scene.addItem(item)
    return item


class _FixedDateContext(OpContext):
    """App-free operation context with a fixed plan date."""

    def plan_date(self) -> datetime.date:
        return datetime.date(2026, 6, 15)


def _rosette_leaf_clearances(
    scene: CanvasScene,
    plants: dict[str, CircleItem],
    bed: RectangleItem,
    at_date: datetime.date,
) -> dict[str, tuple[Any, float, float, float]]:
    """Forge every plant at LOD0 and return (record, local leaf min z, world leaf
    min z, soil surface cm) per species."""
    records = snapshot_records(scene, at_date)
    sink = RecordingSink()
    registry = production_registry()
    register_forged_plants(registry, lod=LOD0)
    sync = SceneSync(sink, registry, validate=True)
    sync.apply(records)
    assert len(sync.failures) == 0
    soil = float(standing_base_cm(bed.object_type, bed.metadata, at_date=at_date))
    result: dict[str, tuple[Any, float, float, float]] = {}
    for species, item in plants.items():
        record = records[str(item.item_id)]
        parts = sink.item(str(item.item_id)).parts
        foliage = next(p.mesh for p in parts if p.name == PART_FOLIAGE)
        local_min = min(float(z) for z in foliage.positions[:, 2])
        world_min = float(record.transform.base_cm) + local_min
        result[species] = (record, local_min, world_min, soil)
    return result


class TestPlantForgeEndToEndIntegration:
    """End-to-end integration workflow from CanvasScene through snapshot_records, SceneSync, and ForgeWorker."""

    def test_canvas_scene_to_forged_3d_scene_sync(self, qtbot: object) -> None:
        _ = qtbot
        scene = CanvasScene(2000, 2000)

        # Representative species covering all major families + seasonal accents
        _add_plant_circle(scene, ObjectType.TREE, 300.0, 300.0, 160.0, 400.0, "apple_tree")
        _add_plant_circle(scene, ObjectType.TREE, 700.0, 300.0, 140.0, 480.0, "pine")
        _add_plant_circle(scene, ObjectType.SHRUB, 300.0, 700.0, 65.0, 150.0, "lilac")
        _add_plant_circle(scene, ObjectType.PERENNIAL, 550.0, 700.0, 35.0, 140.0, "sunflower")
        _add_plant_circle(scene, ObjectType.PERENNIAL, 750.0, 700.0, 22.0, 35.0, "radish")
        _add_plant_circle(scene, ObjectType.PERENNIAL, 950.0, 700.0, 28.0, 65.0, "dill")

        records = snapshot_records(scene, datetime.date(2026, 6, 15))
        assert len(records) == 6

        sink = RecordingSink()
        registry = production_registry()
        register_forged_plants(registry, lod=LOD1)
        sync = SceneSync(sink, registry, validate=True)

        diff = sync.apply(records)
        assert len(diff.added) == 6
        assert len(sync.failures) == 0
        assert sink.state() == sync.expected_state()

        for item_id in records:
            parts = sink.item(item_id).parts
            names = {p.name for p in parts}
            assert PART_WOOD in names
            assert PART_FOLIAGE in names

        # Apple tree, lilac, sunflower, radish, dill all have seasonal accents at LOD1
        apple_id = next(k for k, r in records.items() if r.params.get("sprite_species") == "apple_tree")
        assert SEASONAL_PARTS & {p.name for p in sink.item(apple_id).parts}

    def test_rosette_raised_bed_edits_and_undo_keep_leaves_above_soil(
        self, qtbot: Any
    ) -> None:
        """#1238: a repeated row of the four rosettes in a real raised bed keeps every
        outer leaf at or above the soil surface through height/radius measurement edits
        and their undos, through the operations and the forged 3D snapshot path."""
        _ = qtbot
        scene = CanvasScene(2000, 1200)
        view = CanvasView(scene=scene)
        qtbot.addWidget(view)
        ctx = _FixedDateContext(SimpleNamespace(
            canvas_scene=scene, canvas_view=view, _project_manager=ProjectManager()))
        at_date = ctx.plan_date()
        bed = RectangleItem(
            100.0, 100.0, 800.0, 300.0,
            object_type=ObjectType.RAISED_BED,
            metadata={"object_height_cm": 40.0},
        )
        scene.addItem(bed)
        # species, initial height/radius, edited height/radius
        specs = (
            ("cabbage", 80.0, 40.0, 110.0, 46.0),
            ("lettuce", 35.0, 20.0, 55.0, 26.0),
            ("kale", 100.0, 35.0, 120.0, 42.0),
            ("chard", 45.0, 25.0, 65.0, 30.0),
        )
        plants: dict[str, CircleItem] = {}
        for index, (species, height, radius, _edit_h, _edit_r) in enumerate(specs):
            item = CircleItem(
                200.0 + 180.0 * index,
                250.0,
                radius,
                object_type=ObjectType.PERENNIAL,
                metadata={
                    "object_height_cm": height,
                    "plant_species": {"common_name": species},
                },
            )
            item.plant_species = species
            item.parent_bed_id = str(bed.item_id)
            scene.addItem(item)
            plants[species] = item

        initial = _rosette_leaf_clearances(scene, plants, bed, at_date)
        for species, height, radius, _edit_h, _edit_r in specs:
            rec, _local, world_min, soil = initial[species]
            assert rec.transform.base_cm == pytest.approx(soil)
            assert rec.height_cm == pytest.approx(height)
            assert rec.params["radius_cm"] == pytest.approx(radius)
            assert world_min >= soil - 1e-3

        def assert_all_clear(result: dict[str, tuple[Any, float, float, float]]) -> None:
            for name in plants:
                _rec, local_min, world_min, soil = result[name]
                assert local_min >= -1e-4, (name, local_min)
                assert world_min >= soil - 1e-3, (name, world_min, soil)

        for species, height, radius, edit_h, edit_r in specs:
            item = plants[species]
            item_id = str(item.item_id)
            changed = set_object_height(ctx, item_id=item_id, height_cm=edit_h)
            assert changed["changed"] is True
            resized = resize_object(
                ctx, item_id=item_id, width=None, height=None, radius=edit_r
            )
            assert resized["radius"] == pytest.approx(edit_r)
            edited = _rosette_leaf_clearances(scene, plants, bed, at_date)
            assert edited[species][0].height_cm == pytest.approx(edit_h)
            assert edited[species][0].params["radius_cm"] == pytest.approx(edit_r)
            assert_all_clear(edited)

            ctx.command_manager.undo()
            radius_undone = _rosette_leaf_clearances(scene, plants, bed, at_date)
            assert radius_undone[species][0].height_cm == pytest.approx(edit_h)
            assert radius_undone[species][0].params["radius_cm"] == pytest.approx(radius)
            assert_all_clear(radius_undone)

            ctx.command_manager.undo()
            both_undone = _rosette_leaf_clearances(scene, plants, bed, at_date)
            assert both_undone[species][0].height_cm == pytest.approx(height)
            assert both_undone[species][0].params["radius_cm"] == pytest.approx(radius)
            assert_all_clear(both_undone)
        scene.clear()

    def test_climber_support_end_to_end_on_canvas(self, qtbot: object) -> None:
        _ = qtbot
        scene = CanvasScene(2000, 2000)

        # 1. Trellis parent with linked clematis
        trellis = RectangleItem(
            100.0,
            190.0,
            160.0,
            20.0,
            object_type=ObjectType.TRELLIS,
            metadata={"height_cm": 200.0},
        )
        scene.addItem(trellis)
        clematis = _add_plant_circle(
            scene,
            ObjectType.SHRUB,
            180.0,
            200.0,
            40.0,
            190.0,
            "clematis",
            parent_bed_id=str(trellis.item_id),
        )

        # 2. Fence with nearby jasmine (within 50 cm)
        fence = PolylineItem(
            [QPointF(400.0, 600.0), QPointF(800.0, 600.0)],
            object_type=ObjectType.FENCE,
        )
        fence.metadata["height_cm"] = 180.0
        scene.addItem(fence)
        jasmine = _add_plant_circle(
            scene,
            ObjectType.SHRUB,
            600.0,
            660.0,  # 60 cm from fence centre, radius 40 cm -> ~15 cm gap <= 50 cm
            40.0,
            175.0,
            "jasmine",
        )

        # 3. Standalone bean climber far from structures -> bean poles
        bean = _add_plant_circle(
            scene,
            ObjectType.PERENNIAL,
            1400.0,
            1400.0,
            35.0,
            180.0,
            "bean",
        )

        raw_records = snapshot_records(scene, datetime.date(2026, 7, 1))
        enriched = {r.item_id: r for r in enrich_climber_records(raw_records.values())}

        assert enriched[str(clematis.item_id)].params[PARAM_CLIMBER_SUPPORT][0] == SUPPORT_TRELLIS
        assert enriched[str(jasmine.item_id)].params[PARAM_CLIMBER_SUPPORT][0] == SUPPORT_FENCE
        assert enriched[str(bean.item_id)].params[PARAM_CLIMBER_SUPPORT][0] == SUPPORT_BEAN_POLES

    def test_forge_worker_progressive_upgrade_and_phenology_scrub(self, qtbot: object) -> None:
        _ = qtbot
        scene = CanvasScene(2000, 2000)

        p_near = _add_plant_circle(scene, ObjectType.TREE, 200.0, 250.0, 150.0, 380.0, "cherry_tree")
        p_far = _add_plant_circle(scene, ObjectType.TREE, 200.0, 1600.0, 150.0, 380.0, "oak")
        p_ever = _add_plant_circle(scene, ObjectType.TREE, 600.0, 400.0, 130.0, 450.0, "spruce")

        records = snapshot_records(scene, datetime.date(2026, 5, 10))
        sink = RecordingSink()
        sync = SceneSync(sink, production_registry())
        sync.apply(records)

        seasons = []
        worker = ForgeWorker(sink, cache=ForgeCache(max_entries=32), season_sink=seasons.append)
        near_rec = records[str(p_near.item_id)]
        worker.submit_snapshot(
            records.values(),
            camera_pos=(near_rec.transform.east_cm, near_rec.transform.north_cm, 170.0),
            camera_forward=(0.0, -1.0, 0.0),
        )

        order = worker.pending_order()
        assert order[0] == str(p_near.item_id)
        upgraded = worker.drain()
        assert len(upgraded) == 3

        # Scrub across winter and summer in both hemispheres without rebuilding geometry
        uploads_before = len([c for c in sink.calls if c.op == "replace_geometry"])
        winter_nh = worker.scrub_date(datetime.date(2026, 1, 15), latitude_deg=52.0)
        winter_sh = worker.scrub_date(datetime.date(2026, 7, 15), latitude_deg=-35.0)
        uploads_after = len([c for c in sink.calls if c.op == "replace_geometry"])

        assert uploads_after == uploads_before
        assert winter_nh[str(p_near.item_id)].leaf_density == 0.0
        assert winter_nh[str(p_far.item_id)].leaf_density == 0.0
        assert winter_nh[str(p_ever.item_id)].leaf_density == 1.0
        assert winter_sh[str(p_near.item_id)].leaf_density == 0.0
        assert winter_sh[str(p_ever.item_id)].leaf_density == 1.0

        # A snapshot date changes shader values on the existing Models; static
        # geometry and upload count do not depend on the season.
        near_parts = sink.item(str(p_near.item_id)).parts
        worker.submit_snapshot(
            records.values(),
            camera_pos=(near_rec.transform.east_cm, near_rec.transform.north_cm, 170.0),
            plan_date=datetime.date(2026, 1, 15),
            latitude_deg=52.0,
        )
        worker.drain()
        ever_winter_parts = {p.name for p in sink.item(str(p_ever.item_id)).parts}
        assert sink.item(str(p_near.item_id)).parts is near_parts
        assert seasons[-1][str(p_near.item_id)].leaf_density == 0.0
        assert seasons[-1][str(p_ever.item_id)].leaf_density == 1.0
        assert len([c for c in sink.calls if c.op == "replace_geometry"]) == uploads_before
        assert PART_FOLIAGE in ever_winter_parts

    def test_a_completion_that_crosses_a_sink_reset_is_dropped(self, qtbot: object) -> None:
        """#718: a reset forgets every Model; an in-flight forge completion then has
        nothing to replace. It must be dropped, not raised on — raising it livelocked
        the workspace (clear the queue, reset, queue again, fail again)."""
        _ = qtbot
        scene = CanvasScene(2000, 2000)
        plant = _add_plant_circle(scene, ObjectType.TREE, 200.0, 250.0, 150.0, 380.0, "cherry_tree")
        records = snapshot_records(scene, datetime.date(2026, 7, 1))
        sink = RecordingSink()
        sync = SceneSync(sink, production_registry())
        sync.apply(records)
        worker = ForgeWorker(sink, cache=ForgeCache(max_entries=32))
        worker.submit_snapshot(records.values())
        item_id = str(plant.item_id)
        job = worker._pending[item_id]
        sync.reset()                                  # a document switch, a recovery
        assert worker.apply_completed(item_id, job.geometry_sig, job.lod, ()) is False
        assert sink.item_ids() == (), "nothing was replaced on the cleared sink"

    def test_l36_all_13_archetypes_and_cache_hits(self) -> None:
        """L3.6 gate: verify all 13 archetypes build cleanly and populate/hit the LRU cache."""
        cache = ForgeCache(max_entries=256)
        rep_by_arch: dict[str, SpriteRef] = {}
        for name, rec in sorted(SPECIES.items()):
            rep_by_arch.setdefault(str(rec["a"]), SpriteRef("species", name))
        for name, rec in sorted(CATEGORIES.items()):
            rep_by_arch.setdefault(str(rec["a"]), SpriteRef("categories", name))

        assert set(rep_by_arch.keys()) == ARCHETYPES

        for sprite in rep_by_arch.values():
            parts = forge_plant(sprite, 160.0, 65.0, seed=77, lod=LOD0, cache=cache)
            assert len(parts) >= 2
            for part in parts:
                part.validate()

        for sprite in rep_by_arch.values():
            parts = forge_plant(sprite, 160.0, 65.0, seed=77, lod=LOD0, cache=cache)
            assert len(parts) >= 2

        assert cache.hits == len(ARCHETYPES)

    @pytest.mark.perf
    def test_l36_all_13_archetypes_and_cache_latency_budget(self) -> None:
        """L3.6 gate: all 13 archetypes build cleanly; a warm cache hit scales the bucket
        mesh to the exact size (#973), so the 13-archetype warm budget is 15 ms, still far
        below one cold build of the set."""
        cache = ForgeCache(max_entries=256)
        rep_by_arch: dict[str, SpriteRef] = {}
        for name, rec in sorted(SPECIES.items()):
            rep_by_arch.setdefault(str(rec["a"]), SpriteRef("species", name))
        for name, rec in sorted(CATEGORIES.items()):
            rep_by_arch.setdefault(str(rec["a"]), SpriteRef("categories", name))

        assert set(rep_by_arch.keys()) == ARCHETYPES

        t_cold_start = time.perf_counter()
        for sprite in rep_by_arch.values():
            parts = forge_plant(sprite, 160.0, 65.0, seed=77, lod=LOD0, cache=cache)
            assert len(parts) >= 2
            for part in parts:
                part.validate()
        cold_ms = (time.perf_counter() - t_cold_start) * 1000.0

        t_warm_start = time.perf_counter()
        for sprite in rep_by_arch.values():
            parts = forge_plant(sprite, 160.0, 65.0, seed=77, lod=LOD0, cache=cache)
            assert len(parts) >= 2
        warm_ms = (time.perf_counter() - t_warm_start) * 1000.0

        # Cold build of all 13 archetypes at LOD0 well under 1.5s; a warm hit now also
        # scales the bucket mesh to the exact size (#973): 15 ms for 13, measured 5-6 ms.
        assert cold_ms < 1500.0
        assert warm_ms < 15.0
        assert cache.hits == len(ARCHETYPES)
