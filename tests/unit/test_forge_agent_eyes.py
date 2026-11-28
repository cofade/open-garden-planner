"""#736: an agent's camera gets its own plant detail, UPGRADE ONLY (ADR-034 addendum).

``ForgeWorker.agent_eyes`` lets plants near an agent's camera take the detail that camera
asks for; no plant is ever made coarser than the view's own camera (or a tour's flight)
would have it. Before #736 an agent's close shot from elsewhere had the view camera's
coarse detail (measured in #736: a mean of 2.27 to 17 levels against the view moved
there).
"""

from __future__ import annotations

from open_garden_planner.core.plant_art import SpriteRef
from open_garden_planner.core.plant_forge import LOD0, LOD1, LOD2, ForgeCache
from open_garden_planner.core.scene3d import RecordingSink
from open_garden_planner.ui.view3d.forge_worker import ForgeWorker
from tests.unit.test_plant_forge_l31 import _tree_record

CAMERA = (20000.0, 20000.0, 170.0)


def _worker_with(*positions: tuple[str, float, float]) -> tuple[ForgeWorker, list]:
    sink = RecordingSink()
    worker = ForgeWorker(sink, cache=ForgeCache(max_entries=16))
    ref = SpriteRef("species", "apple_tree")
    records = [_tree_record(ref, item_id=item, east_cm=east, north_cm=north)
               for item, east, north in positions]
    sink.begin()
    for record in records:
        sink.add(record.item_id, (), record.transform, record.material)
    sink.commit()
    worker.submit_snapshot(records, camera_pos=CAMERA)
    worker.drain()
    return worker, records


def _lods(worker: ForgeWorker) -> dict[str, int]:
    return {key: state[1] for key, state in worker._applied_state.items()}


def test_a_plant_near_the_agents_camera_gains_detail_and_none_loses_any() -> None:
    worker, _records = _worker_with(("near_agent", 9000.0, 0.0), ("near_view", 19800.0, 19800.0),
                                    ("far", 0.0, 9000.0))
    before = _lods(worker)
    assert before == {"near_agent": LOD2, "near_view": LOD0, "far": LOD2}
    worker.agent_eyes([(9000.0, -500.0, 100.0)])
    assert worker.pending_count == 1, "only the plant the agent's camera is near"
    worker.drain()
    after = _lods(worker)
    assert after["near_agent"] == LOD0
    assert all(after[key] <= before[key] for key in before), "upgrade only: nothing coarser"
    # the view's camera moves away: the plant near it goes coarser by the NORMAL pass, and
    # the agent's eye keeps its own plant fine
    worker.update_camera((40000.0, 40000.0, 170.0))
    worker.drain()
    assert _lods(worker) == {"near_agent": LOD0, "near_view": LOD2, "far": LOD2}


def test_an_eye_between_two_distances_takes_the_finer_of_view_and_agent() -> None:
    worker, _records = _worker_with(("tree", 9000.0, 0.0))
    worker.agent_eyes([(30000.0, 30000.0, 100.0)])   # farther than the view: changes nothing
    assert worker.pending_count == 0
    assert _lods(worker)["tree"] == LOD2
    worker.agent_eyes([(9000.0, 2000.0, 100.0)])      # mid distance
    worker.drain()
    assert _lods(worker)["tree"] in (LOD0, LOD1)


def test_the_agent_done_the_normal_lod_pass_tidies_up() -> None:
    worker, _records = _worker_with(("tree", 9000.0, 0.0))
    worker.agent_eyes([(9000.0, -500.0, 100.0)])
    worker.drain()
    assert _lods(worker)["tree"] == LOD0 and worker.agent_eyes_set
    worker.agent_eyes(None)
    assert not worker.agent_eyes_set
    worker.drain()
    assert _lods(worker)["tree"] == LOD2


def test_the_same_eyes_again_requeue_nothing() -> None:
    worker, _records = _worker_with(("tree", 9000.0, 0.0))
    worker.agent_eyes([(9000.0, -500.0, 100.0)])
    worker.drain()
    generation = worker._generation
    worker.agent_eyes([(9000.0, -500.0, 100.0)])
    assert worker._generation == generation and worker.pending_count == 0
