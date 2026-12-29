"""The plant's own calendar snapshot drives its rendered fruit season (#387)."""

import datetime as dt

import numpy as np
import pytest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.phenology import evaluate_phenology_for_records
from open_garden_planner.services.task_generator import (
    PlanState,
    PlantRowInput,
    generate_for_date_window,
)
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from open_garden_planner.ui.view3d.snapshot import snapshot_records


@pytest.mark.parametrize("frost,day", [("09-20", dt.date(2027, 1, 1)),
                                      ("02-29", dt.date(2027, 6, 7))])
def test_instance_harvest_and_task_calendar_agree_across_years(qtbot, frost, day):
    scene = CanvasScene(1000, 1000)
    item = CircleItem(200, 200, 30, object_type=ObjectType.PERENNIAL, metadata={
        "height_cm": 150,
        "plant_species": {"common_name": "Tomato", "harvest_start": 10, "harvest_end": 20},
    })
    item.plant_species = "Tomato"
    scene.addItem(item)
    row = PlantRowInput("Tomato", "tomato", harvest_start=10, harvest_end=20)
    from open_garden_planner.core.frost_dates import parse_frost
    for date in (day - dt.timedelta(days=80), day, day + dt.timedelta(days=80)):
        records = snapshot_records(scene, date)
        record = records[str(item.item_id)]
        assert record.params["harvest_start"] == 10
        assert record.params["harvest_end"] == 20
        state = evaluate_phenology_for_records(
            tuple(records.values()), date, frost_dates={"last_spring_frost": frost},
        )[str(item.item_id)]
        plan = PlanState(date, date.year, last_frost=parse_frost(frost, date.year),
                         last_frost_mmdd=frost, plant_rows=(row,), actionable_only=False)
        tasks = generate_for_date_window(plan, date, date)
        harvesting = any(task.task_type == "harvest" for task in tasks)
        if harvesting:
            assert state.ripeness > 0
        else:
            # #1311: a fruiting annual keeps fully ripe fruit after its harvest window
            # through its fruit months (no first fall frost is supplied here); before
            # the window or outside those months it is unripe.
            assert state.ripeness in (0.0, 1.0), (date, state.ripeness)
            if state.ripeness > 0:
                from open_garden_planner.core.plant_art import SpriteRef, traits_for
                assert date.month in traits_for(SpriteRef("species", "tomato")).fruit_months


def test_the_bundled_rhododendron_flowers_in_may_the_spring_example_s_own_month(
    qtbot,
) -> None:
    """#964, end to end: bundled record → item metadata → sprite → traits → phenology.

    The spring example shows *Rhododendron ponticum* on 18 April, and the bundled
    record names the ponticum, whose bloom is May-June. The plant is dropped through
    the production path (``populate_item_species_metadata`` reads the bundled JSON),
    so the record, its new ``frost_hardy_bloom`` field and the sprite resolution are
    all exercised as the app exercises them.
    """
    from open_garden_planner.core.plant_art import traits_for
    from open_garden_planner.core.scene3d.builders.plants import plant_sprite
    from open_garden_planner.services.bundled_species_db import populate_item_species_metadata

    scene = CanvasScene(1000, 1000)
    item = CircleItem(300, 300, 80, object_type=ObjectType.SHRUB, metadata={"height_cm": 150})
    scene.addItem(item)
    assert populate_item_species_metadata(item, "Rhododendron ponticum") is True
    item.plant_species = "Rhododendron"
    assert item.metadata["plant_species"]["frost_hardy_bloom"] is True

    sprite = plant_sprite(snapshot_records(scene, dt.date(2026, 4, 18))[str(item.item_id)])
    assert sprite is not None and sprite.name == "rhododendron"
    assert traits_for(sprite).bloom_months == (5, 6)
    assert traits_for(sprite).frost_hardy_bloom is True

    for day, expected in ((dt.date(2026, 4, 18), 0.0), (dt.date(2026, 5, 20), 1.0)):
        state = evaluate_phenology_for_records(
            tuple(snapshot_records(scene, day).values()),
            day,
            frost_dates={"last_spring_frost": "05-15", "first_fall_frost": "10-15"},
        )[str(item.item_id)]
        assert state.bloom == expected, day


def test_summer_flowering_and_winter_keep_one_forged_shape(qtbot) -> None:
    """#1232: the real calendar changes bloom/leaf phase uniforms, never the forged shape
    or the canopy budget allocation of a plant."""
    from open_garden_planner.core.phenology import evaluate_phenology
    from open_garden_planner.core.plant_art import SpriteRef, traits_for
    from open_garden_planner.core.plant_forge import (
        LOD0,
        PART_WOOD,
        forge_record,
        plan_forge_allocation,
        resolved_plant_height_cm,
    )

    sprite = SpriteRef("species", "cherry_tree")
    flowering = None
    for offset in range(365):
        day = dt.date(2027, 1, 1) + dt.timedelta(days=offset)
        if evaluate_phenology(sprite, day, latitude_deg=50.0).bloom >= 0.999:
            flowering = day
            break
    assert flowering is not None
    dates = [dt.date(2027, 7, 15), flowering, dt.date(2027, 12, 15)]

    scene = CanvasScene(1000, 1000)
    item = CircleItem(
        500, 500, 130, object_type=ObjectType.TREE,
        metadata={"height_cm": 420.0, "plant_species": {"common_name": "cherry_tree"}},
    )
    item.plant_species = "cherry_tree"
    scene.addItem(item)
    try:
        shapes = []
        states = []
        allocations = []
        for day in dates:
            record = snapshot_records(scene, day)[str(item.item_id)]
            states.append(
                evaluate_phenology_for_records((record,), day, latitude_deg=50.0)[str(item.item_id)]
            )
            parts = forge_record(record, lod=LOD0, cache=None)
            shapes.append(parts)
            wood = next(p.mesh for p in parts if p.name == PART_WOOD)
            height_cm = resolved_plant_height_cm(record)
            assert height_cm is not None
            allocations.append(plan_forge_allocation(
                traits_for(sprite),
                float(height_cm),
                float(record.params["radius_cm"]),
                lod=LOD0,
                wood_triangles=wood.triangle_count,
                wood_vertices=wood.vertex_count,
            ))
        assert states[0].bloom == 0.0 and states[2].bloom == 0.0
        assert states[1].bloom >= 0.999
        assert states[0].leaf_density == 1.0 and states[2].leaf_density == 0.0
        reference = shapes[0]
        assert {p.name for p in reference} >= {PART_WOOD, "foliage", "flowers", "fruits"}
        for parts in shapes[1:]:
            assert [p.name for p in parts] == [p.name for p in reference]
            for part, base in zip(parts, reference, strict=True):
                assert part.mesh.triangle_count == base.mesh.triangle_count
                for field in ("positions", "normals", "colors", "uvs", "indices"):
                    np.testing.assert_array_equal(
                        getattr(part.mesh, field), getattr(base.mesh, field),
                    )
        assert allocations[0] == allocations[1] == allocations[2]
        assert allocations[0].total_planned_triangles <= allocations[0].budget
    finally:
        scene.clear()


@pytest.mark.parametrize("species,height,radius", [
    ("willow", 700.0, 320.0), ("japanese_maple", 240.0, 150.0),
    ("apple_tree", 420.0, 180.0), ("cherry_tree", 550.0, 260.0),
])
def test_new_habits_survive_a_real_calendar_pass(
        qtbot, species: str, height: float, radius: float) -> None:
    """#1235: through the real scene snapshot and phenology evaluation, the date drives
    only seasonal state - the forged habit, wood height and budget allocation stay one
    shape from bare winter through bloom and full July foliage back to winter."""
    from open_garden_planner.core.plant_art import SpriteRef, traits_for
    from open_garden_planner.core.plant_forge import (
        LOD0,
        PART_WOOD,
        forge_record,
        plan_forge_allocation,
        resolved_plant_height_cm,
    )

    sprite = SpriteRef("species", species)
    dates = [dt.date(2027, 1, 15), dt.date(2027, 4, 20), dt.date(2027, 7, 15),
             dt.date(2027, 12, 15)]
    scene = CanvasScene(1000, 1000)
    item = CircleItem(
        500, 500, radius * 0.5, object_type=ObjectType.TREE,
        metadata={"height_cm": height, "plant_species": {"common_name": species}},
    )
    item.plant_species = species
    scene.addItem(item)
    try:
        shapes = []
        states = []
        allocations = []
        actual_height = 0.0
        actual_radius = 0.0
        for day in dates:
            record = snapshot_records(scene, day)[str(item.item_id)]
            states.append(
                evaluate_phenology_for_records((record,), day, latitude_deg=50.0)[str(item.item_id)]
            )
            resolved = resolved_plant_height_cm(record)
            assert resolved is not None
            actual_height = float(resolved)
            actual_radius = float(record.params["radius_cm"])
            parts = forge_record(record, lod=LOD0, cache=None)
            shapes.append(parts)
            wood = next(p.mesh for p in parts if p.name == PART_WOOD)
            assert float(wood.positions[:, 2].min()) == pytest.approx(0.0, abs=0.1)
            assert float(wood.positions[:, 2].max()) == pytest.approx(actual_height, abs=2.0)
            allocations.append(plan_forge_allocation(
                traits_for(sprite), actual_height, actual_radius, lod=LOD0,
                wood_triangles=wood.triangle_count, wood_vertices=wood.vertex_count,
            ))
        assert states[0].leaf_density == 0.0 and states[-1].leaf_density == 0.0
        assert states[2].leaf_density == 1.0
        if species in ("apple_tree", "cherry_tree"):
            assert states[1].bloom > 0.0
            assert states[1].leaf_density <= traits_for(sprite).bloom_leaf_density + 1e-9
        reference = shapes[0]
        assert {p.name for p in reference} >= {PART_WOOD, "foliage"}
        for parts in shapes[1:]:
            assert [p.name for p in parts] == [p.name for p in reference]
            for part, base in zip(parts, reference, strict=True):
                assert part.mesh.triangle_count == base.mesh.triangle_count
                for field in ("positions", "normals", "colors", "uvs", "indices"):
                    np.testing.assert_array_equal(
                        getattr(part.mesh, field), getattr(base.mesh, field),
                    )
        assert allocations[0] == allocations[1] == allocations[2] == allocations[3]
        assert allocations[0].total_planned_triangles <= allocations[0].budget
    finally:
        scene.clear()


@pytest.mark.parametrize("species", ["oak", "birch"])
def test_oak_and_birch_habit_survive_a_real_calendar_pass(qtbot, species: str) -> None:
    """#1231: a real December -> June -> December date change keeps one forged habit.

    The shape, habit skeleton and budget allocation stay identical across the year;
    the calendar only drives the leaf-density phase (winter bare, summer full).
    """
    from open_garden_planner.core.plant_art import SpriteRef, traits_for
    from open_garden_planner.core.plant_forge import (
        LOD0,
        PART_WOOD,
        forge_record,
        plan_forge_allocation,
        resolved_plant_height_cm,
    )

    sprite = SpriteRef("species", species)
    dates = [dt.date(2027, 12, 15), dt.date(2027, 6, 15), dt.date(2027, 12, 15)]
    scene = CanvasScene(1000, 1000)
    item = CircleItem(
        500, 500, 160, object_type=ObjectType.TREE,
        metadata={"height_cm": 460.0, "plant_species": {"common_name": species}},
    )
    item.plant_species = species
    scene.addItem(item)
    try:
        shapes = []
        states = []
        allocations = []
        for day in dates:
            record = snapshot_records(scene, day)[str(item.item_id)]
            states.append(
                evaluate_phenology_for_records((record,), day, latitude_deg=50.0)[str(item.item_id)]
            )
            height = resolved_plant_height_cm(record)
            assert height is not None
            radius = float(record.params["radius_cm"])
            parts = forge_record(record, lod=LOD0, cache=None)
            shapes.append(parts)
            wood = next(p.mesh for p in parts if p.name == PART_WOOD)
            assert float(wood.positions[:, 2].min()) == pytest.approx(0.0, abs=0.1)
            assert float(wood.positions[:, 2].max()) == pytest.approx(height, abs=2.0)
            allocations.append(plan_forge_allocation(
                traits_for(sprite), float(height), radius, lod=LOD0,
                wood_triangles=wood.triangle_count, wood_vertices=wood.vertex_count,
            ))
        assert states[0].leaf_density == 0.0 and states[1].leaf_density == 1.0
        assert states[2].leaf_density == 0.0
        reference = shapes[0]
        assert {p.name for p in reference} >= {PART_WOOD, "foliage"}
        for parts in shapes[1:]:
            assert [p.name for p in parts] == [p.name for p in reference]
            for part, base in zip(parts, reference, strict=True):
                assert part.mesh.triangle_count == base.mesh.triangle_count
                for field in ("positions", "normals", "colors", "uvs", "indices"):
                    np.testing.assert_array_equal(
                        getattr(part.mesh, field), getattr(base.mesh, field),
                    )
        assert allocations[0] == allocations[1] == allocations[2]
        assert allocations[0].total_planned_triangles <= allocations[0].budget
    finally:
        scene.clear()
