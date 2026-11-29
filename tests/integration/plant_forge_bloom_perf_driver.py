"""What a garden in flower costs the engine (#972): the wildlife garden on its showcase day.

Every plant is forged at LOD0 (the forge worker's path, ``forge_scene_plants``) and the
same camera - the plan's stored orbit start - is drawn with the plants' seasons as the
day has them (in bloom) and with every bloom set to 0 (the flowers collapse; their
buffers stay uploaded, as they do all year). The cost of a finished new frame is read
back for both, strictly alternating, so a GPU shared with something else loads both
alike. The driver writes ``result.json``: the medians, their ratio, and the plan's plant
triangles by part.
"""

from __future__ import annotations

import collections
import datetime
import json
import statistics
import sys
import time
from dataclasses import replace
from pathlib import Path

PLAN = "wildlife-garden"
#: Rounds of (in bloom, out of bloom); frames read back per side and round.
ROUNDS = 5
FRAMES = 6


def main(out: Path) -> int:
    from open_garden_planner.core import ProjectManager
    from open_garden_planner.core.camera_tours import load_tours
    from open_garden_planner.core.phenology import evaluate_phenology_for_records
    from open_garden_planner.core.plant_art import PLANT_KINDS
    from open_garden_planner.core.plant_forge import LOD0, forge_record
    from open_garden_planner.core.scene3d import GroundSpec, SunState
    from open_garden_planner.core.scene3d.builders import production_registry
    from open_garden_planner.core.scene3d.sync import SceneSync
    from open_garden_planner.core.solar import solar_position
    from open_garden_planner.services.example_library import BUNDLED_EXAMPLES
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.view3d.quick3d.adapter import Quick3DSink
    from open_garden_planner.ui.view3d.quick3d.host import Quick3DHost
    from open_garden_planner.ui.view3d.quick3d.offscreen import (
        ensure_application,
        forge_scene_plants,
    )
    from open_garden_planner.ui.view3d.snapshot import snapshot_records
    from tests.example_specs import SPECS

    _app = ensure_application()
    out.mkdir(parents=True, exist_ok=True)
    path = BUNDLED_EXAMPLES / f"{PLAN}.ogp"
    scene, manager = CanvasScene(), ProjectManager()
    manager.load(scene, path, as_template=True)
    place = manager.location
    day: datetime.date = SPECS[PLAN].day
    when = datetime.datetime.combine(day, datetime.time(10, 0), tzinfo=datetime.UTC)
    sun = SunState.from_solar_position(solar_position(place["latitude"], place["longitude"], when))
    records = snapshot_records(scene, day, latitude_deg=place["latitude"])
    tours, _ = load_tours(json.loads(path.read_text(encoding="utf-8")).get("camera_tours"))
    orbit = next(t for t in tours if t.orbit is not None).orbit
    key = orbit.at(0.0)
    result: dict[str, object] = {"plan": PLAN, "day": day.isoformat()}

    triangles: collections.Counter[str] = collections.Counter()
    for record in records.values():
        if record.kind in PLANT_KINDS:
            for part in forge_record(record, lod=LOD0, cache=None):
                triangles[part.name] += part.mesh.triangle_count
    result["plant_triangles"] = dict(triangles)

    host = Quick3DHost((1280, 720))
    sink = Quick3DSink(host)
    sync = SceneSync(sink, production_registry())
    try:
        sync.apply(records, sun=sun, ground=GroundSpec(scene.width_cm, scene.height_cm))
        forge_scene_plants(sink, host, records, plant_date=day, latitude_deg=place["latitude"],
                           frost_dates=place.get("frost_dates"))
        seasons = evaluate_phenology_for_records(tuple(records.values()), day,
                                                 latitude_deg=place["latitude"],
                                                 frost_dates=place.get("frost_dates"))
        result["plants_in_bloom"] = sum(1 for s in seasons.values() if s.bloom >= 0.5)
        closed = {item: replace(state, bloom=0.0) for item, state in seasons.items()}
        host.show()

        def cost(states) -> list[float]:
            host.set_plant_seasons(states)
            host.set_camera(key.eye, key.target, key.fov_deg)
            assert host.wait_ready(60.0)
            host.grab("settle")
            samples = []
            for index in range(FRAMES):
                east, north, up = key.eye
                host.set_camera((east + 0.01 * (index % 2 + 1), north, up), key.target, key.fov_deg)
                started = time.perf_counter()
                host.grab("frame_cost")
                samples.append((time.perf_counter() - started) * 1000.0)
            return samples

        bloom_ms: list[float] = []
        closed_ms: list[float] = []
        cost(seasons)                       # warm both pipelines once
        cost(closed)
        for _ in range(ROUNDS):
            bloom_ms.append(statistics.median(cost(seasons)))
            closed_ms.append(statistics.median(cost(closed)))
        host.set_plant_seasons(seasons)
        host.set_camera(key.eye, key.target, key.fov_deg)
        host.grab("bloom").save(str(out / "bloom.png"))
        # the median round: one quiet round of a GPU shared with something else read
        # 11.1 ms against 12.7-13.4 for the other four (dev box, 2026-11-28)
        result["in_bloom_ms"] = round(statistics.median(bloom_ms), 2)
        result["out_of_bloom_ms"] = round(statistics.median(closed_ms), 2)
        result["in_bloom_rounds_ms"] = [round(v, 2) for v in bloom_ms]
        result["out_of_bloom_rounds_ms"] = [round(v, 2) for v in closed_ms]
        result["ratio"] = round(statistics.median(bloom_ms) / max(statistics.median(closed_ms), 1e-6), 3)
        result["qt"] = None
        (out / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    finally:
        host.close()
        scene.clear()
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scripts.quiet_windows import keep_windows_behind

    keep_windows_behind()
    raise SystemExit(main(Path(sys.argv[1])))
