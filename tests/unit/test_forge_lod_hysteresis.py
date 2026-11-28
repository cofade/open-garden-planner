"""#808: a plant's level of detail does not flip back and forth at a threshold.

``select_lod`` switches at hard 18 m / 45 m. A view camera orbiting a plant that stands
near one of them swapped its mesh on every small move across it - a "pop" each time
(the 3D promo survey, #808). The view's camera now decides with a one-sided band
(``core.plant_forge.lod.select_lod_held``): a plant takes the finer detail at the
nominal threshold and gives it up only beyond ``threshold x (1 + LOD_HOLD_BAND)``. So no
plant is ever coarser than ``select_lod`` says (the oracle of the agent and tour
scenarios), and the band is the camera's own memory: an agent's eyes and a tour's flight
keep their exact, history-free ``select_lod`` and leave nothing held behind them.
"""

from __future__ import annotations

import pytest

from open_garden_planner.core.plant_art import SpriteRef
from open_garden_planner.core.plant_forge import (
    LOD0,
    LOD0_MAX_DISTANCE_CM,
    LOD1,
    LOD1_MAX_DISTANCE_CM,
    LOD2,
    ForgeCache,
)
from open_garden_planner.core.plant_forge.lod import LOD_HOLD_BAND, select_lod, select_lod_held
from open_garden_planner.core.scene3d import RecordingSink
from open_garden_planner.ui.view3d.forge_worker import ForgeWorker
from tests.unit.test_plant_forge_l31 import _tree_record

HEIGHT_CM = 420.0
#: the camera at the height of the plant's centre: its distance is its offset in east
EYE_Z = HEIGHT_CM * 0.5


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


@pytest.mark.parametrize("threshold", [LOD0_MAX_DISTANCE_CM, LOD1_MAX_DISTANCE_CM])
def test_a_camera_walking_to_and_fro_across_a_threshold_switches_once(threshold: float) -> None:
    """The survey's case: small camera moves either side of 18 m (and 45 m). 20 round trips
    of +-2 % swapped the mesh 40 times before #808; now once - the first crossing in."""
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
    worker, sink = _worker(LOD0_MAX_DISTANCE_CM * 1.5)
    assert _lod(worker) == LOD1
    worker.update_camera((LOD0_MAX_DISTANCE_CM * 0.9, 0.0, EYE_Z))
    worker.drain()
    assert _lod(worker) == LOD0
    worker.update_camera((LOD0_MAX_DISTANCE_CM * (1.0 + LOD_HOLD_BAND) * 1.01, 0.0, EYE_Z))
    worker.drain()
    assert _lod(worker) == LOD1
    worker.update_camera((LOD1_MAX_DISTANCE_CM * (1.0 + LOD_HOLD_BAND) * 1.01, 0.0, EYE_Z))
    worker.drain()
    assert _lod(worker) == LOD2
    assert sink.swaps == 3


def test_the_held_detail_is_never_coarser_than_the_threshold_rule() -> None:
    """One-sided: anything ``select_lod`` would make finer becomes finer at once."""
    for previous in (None, LOD0, LOD1, LOD2):
        for distance in range(0, 6_000, 25):
            held = select_lod_held(float(distance), previous)
            assert held <= select_lod(float(distance)), (distance, previous)
            assert held >= select_lod(float(distance) / (1.0 + LOD_HOLD_BAND)), (distance, previous)


def test_the_hold_is_idempotent() -> None:
    """``_score_record`` runs from ``prepare_for_sync`` and ``submit_record`` alike: asking
    twice with the same camera gives the same answer."""
    for previous in (None, LOD0, LOD1, LOD2):
        for distance in range(0, 6_000, 25):
            once = select_lod_held(float(distance), previous)
            assert select_lod_held(float(distance), once) == once


def test_an_agents_upgrade_is_not_held_by_the_band() -> None:
    """A plant at 19 m is held at LOD0 only if the VIEW took it there. An agent's close eye
    made it LOD0; when the agent is done the view's own camera decides - LOD1 at 19 m - and
    the band does not keep the agent's detail (#736: tidied up by the normal pass)."""
    worker, _sink = _worker(LOD0_MAX_DISTANCE_CM * 1.06)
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
    worker, _sink = _worker(LOD0_MAX_DISTANCE_CM * 1.06)
    worker.fly_path([(200.0, 0.0, EYE_Z), (LOD0_MAX_DISTANCE_CM * 1.06, 0.0, EYE_Z)])
    worker.drain()
    assert _lod(worker) == LOD0
    worker.fly_path(None)
    worker.drain()
    assert _lod(worker) == LOD1


def test_a_flight_takes_the_exact_rule_not_the_views_band() -> None:
    """A tour's frames do not depend on where the view's camera was before it: a flight
    that stays at 19 m from the plant gives LOD1 even if the view held LOD0 there."""
    worker, _sink = _worker(LOD0_MAX_DISTANCE_CM * 0.9)
    worker.update_camera((LOD0_MAX_DISTANCE_CM * 1.06, 0.0, EYE_Z))
    worker.drain()
    assert _lod(worker) == LOD0, "the view holds it in the band"
    worker.fly_path([(LOD0_MAX_DISTANCE_CM * 1.06, 0.0, EYE_Z)])
    worker.drain()
    assert _lod(worker) == LOD1
    worker.fly_path(None)
    worker.drain()
    assert _lod(worker) == LOD0, "back to what the view held"


def test_a_forced_lod_ignores_the_band() -> None:
    worker, _sink = _worker(LOD0_MAX_DISTANCE_CM * 0.9)
    worker.update_camera((LOD0_MAX_DISTANCE_CM * 1.06, 0.0, EYE_Z), force_lod=LOD2)
    worker.drain()
    assert _lod(worker) == LOD2
