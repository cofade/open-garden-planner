"""What a bed's type change costs when it re-decides its plants' links (round-6 review of #832).

Scenario: 200 garden beds with 10 linked plants each (2200 items). Turning 20 of the
beds into plain rectangles lets their 200 plants go in the same undo step
(``ChangeObjectTypeCommand``'s ``BedMembershipChange``); undo links them back. The
first version re-decided EVERY plant of the plan per bed and re-derived the layer's
stacking per relink: 21 s for the change and 22.6 s for its undo, against 0.09 s for a
type change that touches no bed. Now only the bed's own plants are re-decided, each
undo and reconcile resolves ids through one index, and a batch re-derives each layer's
z once: measured 2.5 times the non-bed change.

The bound is a RATIO of two medians taken alternately in the same process, never
seconds (#509: this machine's absolute timings drift by half with no code change).
"""

from __future__ import annotations

import gc
import statistics
import time
from collections.abc import Callable

import pytest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from open_garden_planner.ui.operations.properties import run_object_type_change

#: Twenty beds turned into shapes and back (with their 200 plants let go and relinked)
#: may cost this many times twenty shapes turned into tables and back. Measured 2.5 to
#: 2.54; the first version was about 400. 15 leaves room for a busy machine and none for
#: a change that re-decides the whole plan per bed.
BED_TYPE_CHANGE_RATIO = 15.0

#: Scene-walking parent lookups (``find_item_by_id``) a 20-bed change, undo, redo and
#: undo may make. Measured 0 with the batch id index; 400 without it (restore alone, measured).
MAX_SCENE_LOOKUPS = 0


def _median_s(run: Callable[[], None], count: int = 5) -> float:
    gc.collect()
    run()  # warm-up
    times: list[float] = []
    for _ in range(count):
        started = time.perf_counter()
        run()
        times.append(time.perf_counter() - started)
    return statistics.median(times)


@pytest.mark.perf
def test_a_bed_type_change_costs_its_own_plants_not_the_plan(qtbot) -> None:
    scene = CanvasScene(width_cm=30000, height_cm=30000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    beds = []
    for i in range(20):
        for j in range(10):
            bed = RectangleItem(x=i * 1000.0, y=j * 1000.0, width=800.0, height=800.0,
                                object_type=ObjectType.GARDEN_BED)
            scene.addItem(bed)
            beds.append(bed)
            for k in range(10):
                plant = CircleItem(i * 1000.0 + 50.0 + k * 70.0, j * 1000.0 + 400.0, 3.0,
                                   object_type=ObjectType.PERENNIAL)
                scene.addItem(plant)
                bed.add_child_id(plant.item_id)
                plant.parent_bed_id = bed.item_id
    shapes = []
    for i in range(20):
        shape = RectangleItem(x=i * 1000.0, y=20000.0, width=100.0, height=100.0,
                              object_type=ObjectType.GENERIC_RECTANGLE)
        scene.addItem(shape)
        shapes.append(shape)
    manager = view.command_manager
    chosen = beds[:20]
    first_plant = next(i for i in scene.items() if i.item_id in chosen[0].child_item_ids)

    def beds_round_trip() -> None:
        run_object_type_change(manager, chosen, ObjectType.GENERIC_RECTANGLE)
        manager.undo()

    def shapes_round_trip() -> None:
        run_object_type_change(manager, shapes, ObjectType.TABLE_RECTANGULAR)
        manager.undo()

    # The count that holds on any machine (round-7 review): with the id index, a
    # change, its undo and its redo look no parent up by walking the scene. Without
    # it, each of the 200 relinks walks all 2220 items (find_item_by_id), several
    # times per relink.
    calls = 0
    original = CanvasScene.find_item_by_id

    def counting(self: CanvasScene, item_id: object) -> object:
        nonlocal calls
        calls += 1
        return original(self, item_id)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(CanvasScene, "find_item_by_id", counting)
        run_object_type_change(manager, chosen, ObjectType.GENERIC_RECTANGLE)
        assert first_plant.parent_bed_id is None, "the change lets the bed's plants go"
        manager.undo()
        assert first_plant.parent_bed_id == chosen[0].item_id
        manager.redo()
        manager.undo()
    assert calls <= MAX_SCENE_LOOKUPS, (
        f"a 20-bed change, undo, redo and undo looked {calls} parents up by walking the "
        f"scene (bound {MAX_SCENE_LOOKUPS}): the batch id index is not being used"
    )

    ratios: list[float] = []
    for _ in range(3):  # alternately: drift hits both arms alike
        bed_s = _median_s(beds_round_trip)
        shape_s = _median_s(shapes_round_trip)
        ratios.append(bed_s / shape_s)
    ratio = statistics.median(ratios)
    assert ratio < BED_TYPE_CHANGE_RATIO, (
        f"a 20-bed type change and undo cost {ratio:.1f} times a 20-shape one "
        f"(bound {BED_TYPE_CHANGE_RATIO}); readings {[round(r, 2) for r in ratios]}"
    )
