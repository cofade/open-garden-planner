"""#1249 end-to-end: a first-frost-anchored species through canvas, tasks and 3D.

A placed plant's species snapshot declares ``anchor: first_frost``. The plan's
location has a last spring frost and (optionally) a first fall frost. The task
engine and the 3D phenology both measure the harvest window from the plan's
first-fall frost only; when the plan has no first-frost date the window is
absent, never measured from the last frost.
"""

from __future__ import annotations

import datetime

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.phenology import evaluate_phenology_for_records
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.services.task_generator import (
    build_plan_state,
    generate_calendar_tasks,
)
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from open_garden_planner.ui.view3d.snapshot import snapshot_records

DAY = datetime.date(2026, 11, 1)


def _scene() -> CanvasScene:
    scene = CanvasScene(1000, 1000)
    item = CircleItem(200, 200, 30, object_type=ObjectType.PERENNIAL, metadata={
        "height_cm": 120,
        "plant_species": {
            "scientific_name": "Desertus x",
            "common_name": "Desert X",
            "anchor": "first_frost",
            "harvest_start": 2,
            "harvest_end": 4,
        },
    })
    item.plant_species = "Desert X"
    scene.addItem(item)
    return scene


def _state(scene: CanvasScene, *, with_first_frost: bool):
    pm = ProjectManager()
    frost = {"last_spring_frost": "04-15"}
    if with_first_frost:
        frost["first_fall_frost"] = "10-15"
    pm.set_location({"latitude": 33.45, "longitude": -112.07, "frost_dates": frost})
    return build_plan_state(
        scene, pm, today=DAY, year=DAY.year, actionable_only=False,
    )


def test_first_frost_species_snapshot_drives_tasks_and_3d_only_with_first_frost(qtbot) -> None:
    scene = _scene()

    with_first = _state(scene, with_first_frost=True)
    assert with_first.plant_rows[0].anchor == "first_frost"
    assert [(t.task_type, t.start_date, t.end_date)
            for t in generate_calendar_tasks(with_first)] == [
        ("harvest", datetime.date(2026, 10, 29), datetime.date(2026, 11, 12)),
    ]
    without = _state(scene, with_first_frost=False)
    assert without.first_frost is None
    assert generate_calendar_tasks(without) == []

    records = snapshot_records(scene, DAY)
    record = next(iter(records.values()))
    assert record.params["calendar_anchor"] == "first_frost"
    assert record.params["harvest_start"] == 2
    assert record.params["harvest_end"] == 4

    ripe = evaluate_phenology_for_records(
        tuple(records.values()), DAY,
        frost_dates={"last_spring_frost": "04-15", "first_fall_frost": "10-15"},
    )[record.item_id]
    assert ripe.ripeness > 0.0
    absent = evaluate_phenology_for_records(
        tuple(records.values()), DAY,
        frost_dates={"last_spring_frost": "04-15"},
    )[record.item_id]
    assert absent.ripeness == 0.0
