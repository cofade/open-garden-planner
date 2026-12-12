"""Real-engine evidence for #1225: a dense mature palm grove at the plan's overview.

An 8x8 grove of 30.5 m date palms at 16 m spacing, each at the LOD ``select_lod`` picks
for the camera, is rendered through the production sink. Writes ``result.json`` (the LODs,
the triangle total, grab times) and three PNGs beside it.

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
    from open_garden_planner.core.plant_forge import ForgeCache, forge_record
    from open_garden_planner.core.plant_forge.lod import select_lod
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
    from open_garden_planner.ui.view3d.quick3d.adapter import Quick3DSink
    from open_garden_planner.ui.view3d.quick3d.host import Quick3DHost
    from open_garden_planner.ui.view3d.quick3d.offscreen import ensure_application
    from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

    _app = ensure_application()
    out.mkdir(parents=True, exist_ok=True)
    height_cm, radius_cm = 3_050.0, 762.0
    sqrt_two = math.sqrt(2.0)
    eye = (0.0, -16_000.0 / sqrt_two, 16_000.0 / sqrt_two)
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
    cache = ForgeCache()
    result: dict[str, object] = {"plants": len(records)}
    triangles_per_item: list[int] = []
    try:
        scene.apply({}, ground=ground, sun=sun)
        host.set_shot(PerspectiveShot(eye=eye, target=target))
        host.show()
        chosen: list[int] = []
        for item_id, record in records.items():
            centre = (record.transform.east_cm, record.transform.north_cm, height_cm * 0.5)
            lod = select_lod(math.dist(eye, centre), height_cm=height_cm)
            chosen.append(lod)
            parts = forge_record(record, lod=lod, cache=cache)
            sink.begin()
            sink.add(item_id, parts, record.transform, record.material)
            sink.commit()
            triangles_per_item.append(sum(part.mesh.triangle_count for part in parts))
        result["lods"] = sorted(set(chosen))
        result["triangles_per_item"] = triangles_per_item
        result["triangles"] = sum(triangles_per_item)
        result["render_items"] = len(sink.item_ids())
        result["host_parts"] = host.part_count()
        result["distance_range_cm"] = [
            min(math.dist(eye, (r.transform.east_cm, r.transform.north_cm, height_cm * 0.5))
                for r in records.values()),
            max(math.dist(eye, (r.transform.east_cm, r.transform.north_cm, height_cm * 0.5))
                for r in records.values()),
        ]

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
        host.close()
    return 0


if __name__ == "__main__":
    sys.path.insert(0, r"C:\Users\wienh\VSCode\open-garden-planner")
    from scripts.quiet_windows import keep_windows_behind

    keep_windows_behind()
    raise SystemExit(main(Path(sys.argv[1])))
