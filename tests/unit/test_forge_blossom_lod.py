"""A blossom tree in bloom keeps its full detail to 24 m (#971, the 3D backlog package's 3D review).

At LOD1 a plant's flowers get only the triangles its wood and foliage leave
(``accents.attach_accents``), so a cherry's blossom cloud became a green crown with
~50 cm discs. The spring garden's own stored orbit passes its trees at 12.4-22.9 m, so at
the 18 m threshold the cloud popped twice a loop. A plant whose flowers stand on its wood
(``Traits3D.flowers_on_wood``) now keeps LOD0 to ``BLOSSOM_LOD0_MAX_DISTANCE_CM`` while it
blooms - by a bloom band (``blossom_reach_held``), which moves the switch to visible bloom
and holds it through a scrub inside the band - for the view's camera and an agent's alike. A
recorded flight takes the blossom reach for every such plant, bloom or not: a date tour
regrows under fixed eyes, and a reach that followed the bloom swapped the crown twice in
a year lapse (senior review round 2).
"""

from __future__ import annotations

import datetime

import pytest

from open_garden_planner.core.plant_art import SpriteRef, traits_for
from open_garden_planner.core.plant_forge import (
    BLOSSOM_LOD0_MAX_DISTANCE_CM,
    LOD0,
    LOD0_MAX_DISTANCE_CM,
    LOD1,
    ForgeCache,
)
from open_garden_planner.core.plant_forge.lod import (
    BLOSSOM_BLOOM_ENTER,
    BLOSSOM_BLOOM_LEAVE,
    LOD_HOLD_BAND,
    blossom_reach_held,
    select_lod,
    select_lod_held,
)
from open_garden_planner.core.scene3d import RecordingSink
from open_garden_planner.ui.view3d.forge_worker import ForgeWorker
from tests.unit.test_plant_forge_l31 import _tree_record

HEIGHT_CM = 420.0
EYE_Z = HEIGHT_CM * 0.5
#: inside the blossom reach, outside the ordinary one and its hold band (19.8 m)
BETWEEN_CM = 2_150.0


def _bloom_and_bare(stem: str) -> tuple[datetime.date, datetime.date]:
    """A date the species blooms on and one it does not, from its own phenology."""
    worker = ForgeWorker(RecordingSink(), cache=ForgeCache(max_entries=4))
    record = _tree_record(SpriteRef("species", stem), HEIGHT_CM, item_id="probe")
    worker.submit_snapshot([record], camera_pos=(0.0, 0.0, EYE_Z),
                           plan_date=datetime.date(2026, 1, 1))
    in_bloom = bare = None
    for day in range(0, 365, 3):
        date = datetime.date(2026, 1, 1) + datetime.timedelta(days=day)
        bloom = worker.scrub_date(date)["probe"].bloom
        if bloom >= 0.5 and in_bloom is None:
            in_bloom = date
        if bloom == 0.0 and date.month in (7, 8) and bare is None:
            bare = date
    worker.shutdown()
    assert in_bloom is not None and bare is not None, stem
    return in_bloom, bare


def _lod_at(stem: str, date: datetime.date, east_cm: float, **camera: object) -> int:
    sink = RecordingSink()
    worker = ForgeWorker(sink, cache=ForgeCache(max_entries=16))
    record = _tree_record(SpriteRef("species", stem), HEIGHT_CM, item_id="tree")
    sink.begin()
    sink.add(record.item_id, (), record.transform, record.material)
    sink.commit()
    worker.submit_snapshot([record], camera_pos=(east_cm, 0.0, EYE_Z), plan_date=date)
    if "agent" in camera:
        worker.agent_eyes(camera["agent"])
    if "flight" in camera:
        worker.fly_path(camera["flight"])
    worker.drain()
    lod = worker._applied_state["tree"][1]
    worker.shutdown()
    return lod


def test_the_rule_is_a_reach_only_lod0_moves() -> None:
    assert BLOSSOM_LOD0_MAX_DISTANCE_CM == 2_400.0 > LOD0_MAX_DISTANCE_CM * (1.0 + LOD_HOLD_BAND)
    for distance in range(0, 6_000, 25):
        d = float(distance)
        wide = select_lod(d, lod0_max_cm=BLOSSOM_LOD0_MAX_DISTANCE_CM)
        assert wide <= select_lod(d), "a longer reach never makes a plant coarser"
        assert (wide == LOD0) == (d <= BLOSSOM_LOD0_MAX_DISTANCE_CM)
        if d > BLOSSOM_LOD0_MAX_DISTANCE_CM:
            assert wide == select_lod(d), "LOD1 and LOD2 keep their thresholds"
        for previous in (None, 0, 1, 2):
            held = select_lod_held(d, previous, lod0_max_cm=BLOSSOM_LOD0_MAX_DISTANCE_CM)
            assert held <= wide
            assert select_lod_held(d, held, lod0_max_cm=BLOSSOM_LOD0_MAX_DISTANCE_CM) == held


@pytest.mark.parametrize("stem", ["cherry_tree", "plum_tree", "magnolia"])
def test_a_tree_whose_flowers_stand_on_its_wood_keeps_lod0_while_it_blooms(stem: str) -> None:
    assert traits_for(SpriteRef("species", stem)).flowers_on_wood
    in_bloom, bare = _bloom_and_bare(stem)
    assert _lod_at(stem, in_bloom, BETWEEN_CM) == LOD0
    assert _lod_at(stem, bare, BETWEEN_CM) == LOD1, "out of bloom it is an ordinary tree"
    assert _lod_at(stem, in_bloom, BLOSSOM_LOD0_MAX_DISTANCE_CM * (1.0 + LOD_HOLD_BAND) * 1.05) == LOD1


def test_a_tree_that_flowers_among_its_leaves_keeps_the_ordinary_reach() -> None:
    """Apple and pear flower among unfolding leaves: LOD1 keeps their crown, and the
    longer reach would only cost triangles."""
    assert not traits_for(SpriteRef("species", "apple_tree")).flowers_on_wood
    in_bloom, _bare = _bloom_and_bare("apple_tree")
    assert _lod_at("apple_tree", in_bloom, BETWEEN_CM) == LOD1


def test_a_flight_and_an_agent_take_the_same_reach() -> None:
    in_bloom, bare = _bloom_and_bare("cherry_tree")
    far = 4_000.0
    assert _lod_at("cherry_tree", in_bloom, far) == LOD1
    assert _lod_at("cherry_tree", in_bloom, far, flight=[(BETWEEN_CM, 0.0, EYE_Z)]) == LOD0
    assert _lod_at("cherry_tree", in_bloom, far, agent=[(BETWEEN_CM, 0.0, EYE_Z)]) == LOD0
    # a flight's reach does not follow the bloom: bare, it keeps the blossom reach too
    assert _lod_at("cherry_tree", bare, far, flight=[(BETWEEN_CM, 0.0, EYE_Z)]) == LOD0
    assert _lod_at("apple_tree", in_bloom, far, flight=[(BETWEEN_CM, 0.0, EYE_Z)]) == LOD1


def test_the_bloom_band_takes_the_reach_late_and_gives_it_up_late() -> None:
    assert 0.0 < BLOSSOM_BLOOM_LEAVE < BLOSSOM_BLOOM_ENTER < 0.5
    for previous in (None, False, True):
        assert blossom_reach_held(BLOSSOM_BLOOM_ENTER, previous) is True
        assert blossom_reach_held(BLOSSOM_BLOOM_LEAVE * 0.99, previous) is False
        between = (BLOSSOM_BLOOM_LEAVE + BLOSSOM_BLOOM_ENTER) / 2.0
        assert blossom_reach_held(between, previous) is bool(previous)
        for bloom in (0.0, 0.01, 0.05, 0.1, 0.15, 0.9):
            once = blossom_reach_held(bloom, previous)
            assert blossom_reach_held(bloom, once) == once


class _CountingSink(RecordingSink):
    def __init__(self) -> None:
        super().__init__()
        self.swaps = 0

    def replace_geometry(self, item_id, parts):
        self.swaps += 1
        return super().replace_geometry(item_id, parts)


def _started(stem: str, date: datetime.date, east_cm: float) -> tuple[ForgeWorker, _CountingSink, object]:
    sink = _CountingSink()
    worker = ForgeWorker(sink, cache=ForgeCache(max_entries=32))
    record = _tree_record(SpriteRef("species", stem), HEIGHT_CM, item_id="tree")
    sink.begin()
    sink.add(record.item_id, (), record.transform, record.material)
    sink.commit()
    worker.submit_snapshot([record], camera_pos=(east_cm, 0.0, EYE_Z), plan_date=date)
    worker.drain()
    sink.swaps = 0
    return worker, sink, record


def test_a_date_tour_never_swaps_a_blossom_tree_in_mid_flight() -> None:
    """The senior review's probe: a flight eye 21.5 m from a cherry, the date stepped
    through a year as a recorded year lapse regrows its plants (``submit_snapshot`` under
    fixed eyes). The reach that followed the bloom popped the crown 1 -> 0 at 0.7 % bloom
    and 0 -> 1 when it ended."""
    start = datetime.date(2026, 1, 1)
    worker, sink, record = _started("cherry_tree", start, 4_000.0)
    worker.fly_path([(BETWEEN_CM, 0.0, EYE_Z)])
    worker.drain()
    sink.swaps = 0
    for day in range(0, 365, 2):
        worker.submit_snapshot([record], plan_date=start + datetime.timedelta(days=day))
        worker.drain()
    assert sink.swaps == 0, f"{sink.swaps} swaps in mid-flight"
    worker.shutdown()


def _bloom_days(stem: str) -> tuple[datetime.date, datetime.date, datetime.date]:
    """The last bare day, the first day inside the band and the first day past its entry."""
    probe = ForgeWorker(RecordingSink(), cache=ForgeCache(max_entries=4))
    rec = _tree_record(SpriteRef("species", stem), HEIGHT_CM, item_id="probe")
    probe.submit_snapshot([rec], camera_pos=(0.0, 0.0, EYE_Z), plan_date=datetime.date(2026, 1, 1))
    bare = inside = past = None
    for day in range(0, 200):
        date = datetime.date(2026, 1, 1) + datetime.timedelta(days=day)
        bloom = probe.scrub_date(date)["probe"].bloom
        if bloom == 0.0 and inside is None:
            bare = date
        elif BLOSSOM_BLOOM_LEAVE <= bloom < BLOSSOM_BLOOM_ENTER and bare is not None and inside is None:
            inside = date
        elif bloom >= BLOSSOM_BLOOM_ENTER and inside is not None:
            past = date
            break
    probe.shutdown()
    assert bare is not None and inside is not None and past is not None, stem
    return bare, inside, past


def _scrub_swaps(stem: str, first: datetime.date, second: datetime.date) -> int:
    worker, sink, record = _started(stem, first, BETWEEN_CM)
    for crossing in range(10):
        date = second if crossing % 2 == 0 else first
        worker.submit_snapshot([record], camera_pos=(BETWEEN_CM + crossing, 0.0, EYE_Z),
                               plan_date=date)
        worker.drain()
    worker.shutdown()
    return sink.swaps


def test_the_bloom_band_moves_the_switch_to_visible_bloom_and_keeps_it_inside_the_band() -> None:
    """Scrubbed to and fro with the camera nudged each time (10 crossings). The first rule,
    ``bloom > 0``, swapped at every crossing between a bare day and the bloom's first
    percents. Now a bare <-> in-band scrub never takes the reach (the switch moved to
    visible bloom), and an in-band <-> open scrub takes it once and keeps it (the band's
    memory, ``_blossom_held``). A scrub across the WHOLE band still swaps at each
    crossing, as a reach that follows the bloom must (senior review round 3)."""
    bare, inside, past = _bloom_days("cherry_tree")
    assert _scrub_swaps("cherry_tree", bare, inside) == 0, "the switch is at visible bloom"
    assert _scrub_swaps("cherry_tree", inside, past) == 1, "taken once, held inside the band"
