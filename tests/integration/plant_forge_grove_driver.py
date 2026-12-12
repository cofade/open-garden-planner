"""Real-engine evidence for #1225: a dense mature palm grove at the plan's overview.

An 8x8 grove of 30.5 m date palms at 16 m spacing, selected by the production
``ForgeWorker`` from a camera 60 m above its centre (46-91 m to the palms' midpoints),
then rendered from a three-quarter view that shows the whole grove. Writes ``result.json``
(the LODs, the triangle total, grab times) and three PNGs beside it.

The review's concern: the old 40 % LOD0 reach gave 64 palms full detail (1.4 M
triangles). The rule now keeps LOD1 for this overview (64 x the 6,000 budget at most).
"""

from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

import numpy as np


def main(out: Path) -> int:
    from open_garden_planner.core.plant_forge import ForgeCache
    from open_garden_planner.core.scene3d import (
        GroundSpec,
        Material,
        Params,
        Record,
        SunState,
        Transform,
    )
    from open_garden_planner.core.scene3d.builders import production_registry
    from open_garden_planner.core.scene3d.sync import SceneSync
    from open_garden_planner.ui.view3d.forge_worker import ForgeWorker
    from open_garden_planner.ui.view3d.quick3d.adapter import Quick3DSink
    from open_garden_planner.ui.view3d.quick3d.host import Quick3DHost
    from open_garden_planner.ui.view3d.quick3d.offscreen import ensure_application
    from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

    _app = ensure_application()
    out.mkdir(parents=True, exist_ok=True)
    height_cm, radius_cm = 3_050.0, 762.0
    select_eye = (0.0, 0.0, 6_000.0)
    shot_eye = (0.0, -11_313.7, 11_313.7)
    target = (0.0, 0.0, height_cm * 0.5)
    records: dict[str, Record] = {}
    for index, east in enumerate(range(-5_600, 5_601, 1_600)):
        for north_index, north in enumerate(range(-5_600, 5_601, 1_600)):
            item_id = f"palm-{index}-{north_index}"
            records[item_id] = Record(
                item_id=item_id,
                kind="TREE",
                name="Date Palm",
                shape="circle",
                footprints=(((-radius_cm, -radius_cm), (radius_cm, -radius_cm),
                             (radius_cm, radius_cm), (-radius_cm, radius_cm)),),
                transform=Transform(float(east), float(north), 0.0, 0.0),
                height_cm=height_cm,
                material=Material("plant"),
                params=Params({
                    "seed": item_id,
                    "radius_cm": radius_cm,
                    "sprite_species": "Date Palm",
                    "plant_category": "palm",
                }),
            )
    ground = GroundSpec(12_000.0, 12_000.0)
    sun = SunState(elevation_deg=45.0, azimuth_deg=225.0)
    host = Quick3DHost((1280, 720))
    sink = Quick3DSink(host)
    scene = SceneSync(sink, production_registry())
    worker = ForgeWorker(sink, cache=ForgeCache())
    result: dict[str, object] = {"plants": len(records)}
    try:
        scene.apply(records, ground=ground, sun=sun)
        host.show()
        worker.submit_snapshot(records.values(), camera_pos=select_eye)
        worker.drain()
        result["lods"] = sorted({state[1] for state in worker._applied_state.values()})
        result["applied_plants"] = len(worker._applied_state)
        result["applied_ids_match"] = set(worker._applied_state) == set(records)
        per_item = [
            (float(record.transform.east_cm), float(record.transform.north_cm),
             sum(part.mesh.triangle_count for part in sink.item(record.item_id).parts))
            for record in records.values()
        ]
        result["triangles"] = sum(count for _, _, count in per_item)
        result["triangles_per_item"] = sorted(count for _, _, count in per_item)
        result["items_with_parts"] = sum(1 for _, _, count in per_item if count)
        result["render_items"] = len(sink.item_ids())
        result["host_parts"] = host.part_count()
        result["distance_range_cm"] = [
            min(math.dist(select_eye, (east, north, height_cm * 0.5))
                for east, north, _ in per_item),
            max(math.dist(select_eye, (east, north, height_cm * 0.5))
                for east, north, _ in per_item),
        ]
        host.set_shot(PerspectiveShot(eye=shot_eye, target=target))
        grabs: list[float] = []
        for frame in range(3):
            assert host.wait_ready(120.0), "the grove never became ready"
            started = time.perf_counter()
            image = host.grab(f"grove{frame}")
            grabs.append((time.perf_counter() - started) * 1000.0)
            image.save(str(out / f"grove{frame}.png"))
        result["grab_ms"] = grabs
        result["grab_ms_median"] = float(np.median(grabs))
        (out / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    finally:
        worker.shutdown()
        host.close()
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scripts.quiet_windows import keep_windows_behind

    keep_windows_behind()
    raise SystemExit(main(Path(sys.argv[1])))
