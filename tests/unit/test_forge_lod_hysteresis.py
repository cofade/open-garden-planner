"""#808: a plant's level of detail does not flip back and forth at a threshold.

``select_lod`` gives up a level at a plant's own reach: the 18 m / 45 m floors, or
farther for a plant large on screen (#1209). A view camera orbiting a plant that stands
near one of them swapped its mesh on every small move across it - a "pop" each time
(the 3D promo survey, #808). The view's camera now decides with a one-sided band
(``core.plant_forge.lod.select_lod_held``): a plant takes the finer detail at the
nominal threshold and gives it up only beyond ``threshold x (1 + LOD_HOLD_BAND)``. So no
plant is ever coarser than ``select_lod`` says (the oracle of the agent and tour
scenarios), and the band is the camera's own memory: an agent's eyes and a tour's flight
keep their exact, history-free ``select_lod`` and leave nothing held behind them.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from open_garden_planner.core.plant_art import SpriteRef
from open_garden_planner.core.plant_forge import (
    LOD0,
    LOD1,
    LOD2,
    ForgeCache,
)
from open_garden_planner.core.plant_forge.lod import (
    LOD_HOLD_BAND,
    LodSelector,
    lod_reaches,
    select_lod,
    select_lod_held,
)
from open_garden_planner.core.scene3d import Params, RecordingSink
from open_garden_planner.ui.view3d.forge_worker import ForgeWorker
from tests.unit.test_plant_forge_l31 import _tree_record

HEIGHT_CM = 420.0
#: the camera at the height of the plant's centre: its distance is its offset in east
EYE_Z = HEIGHT_CM * 0.5
#: the 4.2 m apple's own reaches: LOD0 18 m, LOD1 max(45 m, 18 x 4.2 m)
LOD0_REACH_CM, LOD1_REACH_CM = lod_reaches(HEIGHT_CM)


class _CountingSink(RecordingSink):
    """A sink that counts the meshes it was given - each one a visible swap."""

    def __init__(self) -> None:
        super().__init__()
        self.swaps = 0

    def replace_geometry(self, item_id, parts):
        self.swaps += 1
        return super().replace_geometry(item_id, parts)


def _worker(east_eye_cm: float) -> tuple[ForgeWorker, _CountingSink]:
    sink = _CountingSink()
    worker = ForgeWorker(sink, cache=ForgeCache(max_entries=16))
    record = _tree_record(SpriteRef("species", "apple_tree"), HEIGHT_CM, item_id="tree")
    sink.begin()
    sink.add(record.item_id, (), record.transform, record.material)
    sink.commit()
    worker.submit_snapshot([record], camera_pos=(east_eye_cm, 0.0, EYE_Z))
    worker.drain()
    sink.swaps = 0
    return worker, sink


def _lod(worker: ForgeWorker) -> int:
    return worker._applied_state["tree"][1]


@pytest.mark.parametrize("threshold", [LOD0_REACH_CM, LOD1_REACH_CM])
def test_a_camera_walking_to_and_fro_across_a_threshold_switches_once(threshold: float) -> None:
    """The survey's case: small camera moves either side of the plant's own reach (18 m
    and max(45 m, 18 x its height)). 20 round trips of +-2 % swapped the mesh 40 times
    before #808; now once - the first crossing in."""
    worker, sink = _worker(threshold * 1.02)
    start = _lod(worker)
    for _ in range(20):
        for distance in (threshold * 0.98, threshold * 1.02):
            worker.update_camera((distance, 0.0, EYE_Z))
            worker.drain()
    assert sink.swaps == 1, f"{sink.swaps} mesh swaps for 20 round trips across {threshold} cm"
    assert _lod(worker) == start - 1, "it took the finer detail at the threshold and kept it"


def test_a_real_crossing_still_switches_both_ways() -> None:
    """The band holds a plant only near the threshold: walking right through it, the
    detail follows the camera in and out."""
    worker, sink = _worker(LOD0_REACH_CM * 1.5)
    assert _lod(worker) == LOD1
    worker.update_camera((LOD0_REACH_CM * 0.9, 0.0, EYE_Z))
    worker.drain()
    assert _lod(worker) == LOD0
    worker.update_camera((LOD0_REACH_CM * (1.0 + LOD_HOLD_BAND) * 1.01, 0.0, EYE_Z))
    worker.drain()
    assert _lod(worker) == LOD1
    worker.update_camera((LOD1_REACH_CM * (1.0 + LOD_HOLD_BAND) * 1.01, 0.0, EYE_Z))
    worker.drain()
    assert _lod(worker) == LOD2
    assert sink.swaps == 3


def test_a_plant_at_50_m_keeps_lod1_where_the_old_floor_dropped_it() -> None:
    """#1209 owner report: a 4.2 m tree at 50 m was LOD2 - the coarse tree the plan kept
    switching to. It now keeps LOD1 to 18 x its height, and only a camera past that (plus
    the hold band) takes LOD2."""
    worker, _sink = _worker(5_000.0)
    assert _lod(worker) == LOD1
    worker.update_camera((LOD1_REACH_CM * (1.0 + LOD_HOLD_BAND) * 1.01, 0.0, EYE_Z))
    worker.drain()
    assert _lod(worker) == LOD2


def test_the_owners_date_palm_at_plan_distance_is_lod1_not_lod2() -> None:
    """#1225: the exact manual-test case. The 30.5 m date palm at 50 m (half the picture)
    was LOD2, whose interior tuft read as a coarse tree crown inside the palm. The worker
    now sizes the reach from the record's own height: LOD0 within 36.6 m, LOD1 at 50 m
    through 300 m, LOD2 only past its 549 m LOD1 reach (and the hold band)."""
    sink = RecordingSink()
    worker = ForgeWorker(sink, cache=ForgeCache(max_entries=4))
    palm = _tree_record(SpriteRef("categories", "palm"), 3_050.0, 762.0, item_id="palm")
    sink.begin()
    sink.add(palm.item_id, (), palm.transform, palm.material)
    sink.commit()
    eye_z = 3_050.0 * 0.5
    worker.submit_snapshot([palm], camera_pos=(3_000.0, 0.0, eye_z))
    worker.drain()
    assert worker._applied_state["palm"][1] == LOD0
    for east, expected in ((5_200.0, LOD1), (15_000.0, LOD1), (30_000.0, LOD1),
                           (65_000.0, LOD2)):
        worker.update_camera((east, 0.0, eye_z))
        worker.drain()
        assert worker._applied_state["palm"][1] == expected, east
    worker.shutdown()


def test_a_date_tour_holds_the_height_it_was_given_so_growth_cannot_swap() -> None:
    """#1225 review, P1: a date tour regrows a plant under fixed eyes. A 3 m tree at 60 m
    is LOD2; grown to 5 m it is LOD1 - and with the LOD reading each frame's height the
    crown swapped mid-recording. The capture freezes the tour's tallest height per plant,
    so the LOD stays put while the geometry grows."""
    sink = RecordingSink()
    worker = ForgeWorker(sink, cache=ForgeCache(max_entries=8))
    record = _tree_record(SpriteRef("species", "apple_tree"), 300.0, item_id="tree")
    sink.begin()
    sink.add(record.item_id, (), record.transform, record.material)
    sink.commit()
    # the control: without a frozen height, growth 3 m -> 5 m crosses LOD2 -> LOD1
    worker.submit_snapshot([record], camera_pos=(6_000.0, 0.0, 150.0))
    worker.drain()
    assert _lod(worker) == LOD2
    worker.submit_snapshot([replace(record, height_cm=500.0)])
    worker.drain()
    assert _lod(worker) == LOD1, "the control must show the swap the flight height prevents"
    # the tour: the capture passes the range's tallest height; every date keeps LOD1
    worker.submit_snapshot([record])
    worker.drain()
    assert _lod(worker) == LOD2
    worker.fly_path([(6_000.0, 0.0, 150.0)], heights_cm={"tree": 500.0})
    worker.drain()
    assert _lod(worker) == LOD1
    for height in (350.0, 420.0, 500.0):
        worker.submit_snapshot([replace(record, height_cm=height)])
        worker.drain()
        assert _lod(worker) == LOD1, height
    worker.fly_path(None)
    worker.drain()
    assert _lod(worker) == LOD1, "after the flight the current height decides"
    worker.shutdown()


def test_a_date_tour_leaves_the_views_own_lod_after_it_ends() -> None:
    """#1225 review round 6, P1: the frozen flight height must not enter the live camera's
    hold-band memory. A 3 m tree at 57 m is LOD2; the flight's 5 m height makes it LOD1.
    After the flight the view must be LOD2 again, not a held LOD1 from the tour."""
    sink = RecordingSink()
    worker = ForgeWorker(sink, cache=ForgeCache(max_entries=8))
    record = _tree_record(SpriteRef("species", "apple_tree"), 300.0, item_id="tree")
    sink.begin()
    sink.add(record.item_id, (), record.transform, record.material)
    sink.commit()
    worker.submit_snapshot([record], camera_pos=(5_700.0, 0.0, 150.0))
    worker.drain()
    assert _lod(worker) == LOD2
    worker.fly_path([(5_700.0, 0.0, 150.0)], heights_cm={"tree": (300.0, 500.0)})
    worker.drain()
    assert _lod(worker) == LOD1
    # a grown date of the tour arrives (the capture's own snapshot): still LOD1, and it
    # must not enter the live camera's memory
    worker.submit_snapshot([replace(record, height_cm=500.0)])
    worker.drain()
    assert _lod(worker) == LOD1
    # the capture restores the clock and admits the restored-date scene BEFORE it ends
    # the flight (workspace_capture._end_flight_after_restore)
    worker.submit_snapshot([record])
    worker.drain()
    assert _lod(worker) == LOD1, "still the flight's pinned detail"
    worker.fly_path(None)
    worker.drain()
    assert _lod(worker) == LOD2, "the tour left its grown date's LOD held in the live camera"
    worker.shutdown()


def test_an_undated_flight_keeps_the_bands_hysteresis_after_it_ends() -> None:
    """#1225 review round 9, P1: a camera-only tour moves no date, so no restore snapshot
    is due; ending it must leave the view's hold band working at once."""
    worker, _sink = _worker(1_900.0)
    assert _lod(worker) == LOD1
    worker.fly_path([(1_900.0, 0.0, EYE_Z)])
    worker.drain()
    worker.fly_path(None)
    worker.drain()
    worker.update_camera((1_700.0, 0.0, EYE_Z))
    worker.drain()
    assert _lod(worker) == LOD0
    worker.update_camera((1_900.0, 0.0, EYE_Z))
    worker.drain()
    assert _lod(worker) == LOD0, "an undated flight disabled the live hold band"
    worker.shutdown()


def test_a_flight_does_not_prune_the_live_blossom_hold() -> None:
    """#1225 review round 9, P1: a date tour can omit a plant outside its planting window;
    pruning must not erase the live blossom hold the owner's date had taken."""
    from tests.unit.test_forge_blossom_lod import _bloom_days

    bare, inside, past = _bloom_days("cherry_tree")
    sink = RecordingSink()
    worker = ForgeWorker(sink, cache=ForgeCache(max_entries=8))
    record = _tree_record(SpriteRef("species", "cherry_tree"), 420.0, item_id="tree")
    sink.begin()
    sink.add(record.item_id, (), record.transform, record.material)
    sink.commit()
    eye_z = 210.0
    worker.submit_snapshot([record], camera_pos=(2_200.0, 0.0, eye_z), plan_date=past)
    worker.drain()
    assert _lod(worker) == LOD0
    worker.submit_snapshot([record], camera_pos=(2_200.0, 0.0, eye_z), plan_date=inside)
    worker.drain()
    assert _lod(worker) == LOD0, "the band keeps the 24 m reach inside the bloom band"
    worker.fly_path([(2_200.0, 0.0, eye_z)])
    worker.drain()
    worker.submit_snapshot([], plan_date=bare)        # the tour's outside-window frame
    worker.drain()
    worker.submit_snapshot([record], camera_pos=(2_200.0, 0.0, eye_z), plan_date=inside)
    worker.drain()
    assert _lod(worker) == LOD0
    worker.fly_path(None)
    worker.drain()
    worker.submit_snapshot([record], camera_pos=(2_200.0, 0.0, eye_z), plan_date=inside)
    worker.drain()
    assert _lod(worker) == LOD0, "the flight pruned the live blossom hold"
    worker.shutdown()


def test_a_flights_bloom_does_not_write_the_live_blossom_band() -> None:
    """#1225 review round 8, P1: a tour's bloom dates must not take the blossom reach in
    the live memory. A 4.2 m cherry at 22 m is LOD1 below the bloom band; a 0.20 flight
    frame would take the 24 m reach and, without the guard, keep LOD0 after it."""
    sel = LodSelector()
    def at(bloom: float, *, record_camera: bool = True) -> int:
        return sel.select(
            "cherry", 2_200.0, (0.0, 0.0, 0.0),
            blossoms_on_wood=True, bloom=bloom, height_cm=420.0,
            record_camera=record_camera,
        )
    assert at(0.10) == LOD1
    assert at(0.20, record_camera=False) == LOD0
    assert at(0.10) == LOD1, "the flight's bloom was written into the live blossom band"


def test_a_flight_measures_from_the_closest_midpoint_of_its_height_span() -> None:
    """#1225 review round 7, P2: a 3 m tree that grows to 9 m has its midpoint between
    1.5 m and 4.5 m. An eye 17.98 m away horizontally at 3 m is 18.04 m from the young
    midpoint and 18.04 m from the grown one, but 17.98 m from the 3 m midpoint inside the
    span - and that intermediate frame is LOD0. The flight clamps each eye's height into
    the span and keeps the tallest height for the reach."""
    sink = RecordingSink()
    worker = ForgeWorker(sink, cache=ForgeCache(max_entries=8))
    record = _tree_record(SpriteRef("species", "apple_tree"), 300.0, item_id="tree")
    sink.begin()
    sink.add(record.item_id, (), record.transform, record.material)
    sink.commit()
    worker.submit_snapshot([record], camera_pos=(20_000.0, 0.0, 300.0))
    worker.drain()
    assert _lod(worker) == LOD2
    worker.fly_path([(1_798.0, 0.0, 300.0)], heights_cm={"tree": (300.0, 900.0)})
    worker.drain()
    assert _lod(worker) == LOD0, "the span's own 3 m midpoint is the nearest point"
    worker.shutdown()



def test_a_tree_without_a_stored_height_uses_the_forge_estimate_for_its_reach() -> None:
    """#1225 review, P2a: a record with no height forges at the 4 m tree estimate, so its
    LOD reach must use that same number - scoring it as 0 m kept LOD2 at 50 m."""
    sink = RecordingSink()
    worker = ForgeWorker(sink, cache=ForgeCache(max_entries=4))
    record = _tree_record(SpriteRef("species", "apple_tree"), 420.0, item_id="tree")
    record = replace(
        record,
        height_cm=None,
        params=Params({**record.params, "estimated_height_cm": 400.0}),
    )
    sink.begin()
    sink.add(record.item_id, (), record.transform, record.material)
    sink.commit()
    worker.submit_snapshot([record], camera_pos=(5_000.0, 0.0, 200.0))
    worker.drain()
    assert _lod(worker) == LOD1, "the estimated 4 m tree keeps LOD1 to 72 m"
    worker.shutdown()



def test_the_held_detail_is_never_coarser_than_the_threshold_rule() -> None:
    """One-sided: anything ``select_lod`` would make finer becomes finer at once."""
    for height in (0.0, 3_050.0):
        for previous in (None, LOD0, LOD1, LOD2):
            for distance in range(0, 60_000, 250):
                held = select_lod_held(float(distance), previous, height_cm=height)
                assert held <= select_lod(float(distance), height_cm=height), (
                    height, distance, previous,
                )
                assert held >= select_lod(
                    float(distance) / (1.0 + LOD_HOLD_BAND), height_cm=height
                ), (height, distance, previous)


def test_the_hold_is_idempotent() -> None:
    """``_score_record`` runs from ``prepare_for_sync`` and ``submit_record`` alike: asking
    twice with the same camera gives the same answer."""
    for height in (0.0, 3_050.0):
        for previous in (None, LOD0, LOD1, LOD2):
            for distance in range(0, 60_000, 250):
                once = select_lod_held(float(distance), previous, height_cm=height)
                assert select_lod_held(float(distance), once, height_cm=height) == once


def test_an_agents_upgrade_is_not_held_by_the_band() -> None:
    """A plant at 19 m is held at LOD0 only if the VIEW took it there. An agent's close eye
    made it LOD0; when the agent is done the view's own camera decides - LOD1 at 19 m - and
    the band does not keep the agent's detail (#736: tidied up by the normal pass)."""
    worker, _sink = _worker(LOD0_REACH_CM * 1.06)
    assert _lod(worker) == LOD1
    worker.agent_eyes([(200.0, 0.0, EYE_Z)])
    worker.drain()
    assert _lod(worker) == LOD0
    worker.agent_eyes(None)
    worker.drain()
    assert _lod(worker) == LOD1


def test_a_flights_detail_is_not_held_by_the_band() -> None:
    """The same for a recorded tour (``fly_path``): its frames take the exact rule from the
    flight's eyes, and after it the plant returns to the view's own detail."""
    worker, _sink = _worker(LOD0_REACH_CM * 1.06)
    worker.fly_path([(200.0, 0.0, EYE_Z), (LOD0_REACH_CM * 1.06, 0.0, EYE_Z)])
    worker.drain()
    assert _lod(worker) == LOD0
    worker.fly_path(None)
    worker.drain()
    assert _lod(worker) == LOD1


def test_a_flight_takes_the_exact_rule_not_the_views_band() -> None:
    """A tour's frames do not depend on where the view's camera was before it: a flight
    that stays at 19 m from the plant gives LOD1 even if the view held LOD0 there."""
    worker, _sink = _worker(LOD0_REACH_CM * 0.9)
    worker.update_camera((LOD0_REACH_CM * 1.06, 0.0, EYE_Z))
    worker.drain()
    assert _lod(worker) == LOD0, "the view holds it in the band"
    worker.fly_path([(LOD0_REACH_CM * 1.06, 0.0, EYE_Z)])
    worker.drain()
    assert _lod(worker) == LOD1
    worker.fly_path(None)
    worker.drain()
    assert _lod(worker) == LOD0, "back to what the view held"


def test_a_forced_lod_ignores_the_band() -> None:
    worker, _sink = _worker(LOD0_REACH_CM * 0.9)
    worker.update_camera((LOD0_REACH_CM * 1.06, 0.0, EYE_Z), force_lod=LOD2)
    worker.drain()
    assert _lod(worker) == LOD2
