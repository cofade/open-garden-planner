"""A blossom tree in bloom keeps its full detail to 24 m (#971, the 3D backlog package's 3D review).

At LOD1 a plant's flowers get only the triangles its wood and foliage leave
(``accents.attach_accents``), so a cherry's blossom cloud became a green crown with
~50 cm discs. The spring garden's own stored orbit passes its trees at 12.4-22.9 m, so at
the 18 m threshold the cloud popped twice a loop. A plant whose flowers stand on its wood
(``Traits3D.flowers_on_wood``) now keeps LOD0 to ``BLOSSOM_LOD0_MAX_DISTANCE_CM`` while it
blooms, by the view's camera, a recorded flight and an agent's camera alike.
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
from open_garden_planner.core.plant_forge.lod import LOD_HOLD_BAND, select_lod, select_lod_held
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
    in_bloom, _bare = _bloom_and_bare("cherry_tree")
    far = 4_000.0
    assert _lod_at("cherry_tree", in_bloom, far) == LOD1
    assert _lod_at("cherry_tree", in_bloom, far, flight=[(BETWEEN_CM, 0.0, EYE_Z)]) == LOD0
    assert _lod_at("cherry_tree", in_bloom, far, agent=[(BETWEEN_CM, 0.0, EYE_Z)]) == LOD0
