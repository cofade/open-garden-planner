"""#972: a plan in flower, in triangles and on the engine.

#940 counted a plant's flowers by its crown's surface and capped them at 0.4 of the
LOD's budget whatever the plant: the bundled plans' plant triangles at LOD0 grew from
281k to 393k (cottage garden), 354k to 580k (food forest) and 466k to 607k (wildlife
garden) - built and uploaded all year, drawn a few weeks. A plant's flowers are now
capped by its own wood and foliage (``accents.flower_triangle_cap``). Measured at LOD0,
every plant forged, on the dev box (2026-11-28):

===============  ===========  ======  =========================  =========
plan             before #940  #940    #972 + #974 (flowers)      ceiling
===============  ===========  ======  =========================  =========
spring garden    347k         310k    287k (135k, the cloud)     296k
cottage garden   281k         393k    357k (101k)                368k
food forest      354k         580k    463k (157k)                477k
wildlife garden  466k         607k    544k (116k)                560k
===============  ===========  ======  =========================  =========

At LOD1: 121k -> 112k, 144k -> 133k, 218k -> 176k, 235k -> 203k.

#1243 replaced the LOD0 bulb flower patch with sculpted tulip/crocus cups and daffodil
trumpets, and the #1233-#1237 shoot-attached crowns, detailed wood and leaf templates:
measured at LOD0 against origin/master (8e64bda7), the bundled plans grew spring-garden
424,294 -> 435,970 (+2.75%), cottage-garden 360,638 -> 360,638 (0%), food-forest
462,910 -> 497,326 (+7.44%) and wildlife-garden 548,972 -> 567,092 (+3.30%). The growth
is accepted as the cost of the detailed wood and gapped crowns while every per-plant
25,000 / 6,000 / 800 cap holds and the live presentation p95 stays within the #1229
target; the ceilings below are the measured totals plus ~3 % headroom. The structure is
exact here (a plan's flowers never exceed its wood and foliage by the stated share); the
totals are ceilings. The engine case (``perf`` marker) draws the wildlife garden on its
showcase day in bloom and out of it, same camera.
"""

from __future__ import annotations

import collections
import json
import subprocess
import sys
from pathlib import Path

import pytest

from open_garden_planner.core.plant_art import PLANT_KINDS
from open_garden_planner.core.plant_forge import LOD0, PART_FOLIAGE, PART_WOOD, forge_record
from open_garden_planner.core.plant_forge.accents import FLOWER_PART
from tests.example_specs import SPECS
from tests.integration.quick3d_render_support import render_alone

#: A plan's plant triangles at LOD0, every plant forged (a ceiling: the measured total and
#: roughly 2-3 % headroom), and the most its flowers may be of its wood and foliage.
PLAN_CEILINGS = {
    # #1233-#1237: measured 2026-12-22 by this test's own _plan_triangles after the
    # final fixes: spring 435,970 (272,398 flowers on 162,324 wood+leaf), cottage
    # 360,638, food-forest 497,326, wildlife 567,092. Ceilings keep ~3 % headroom
    # over those measured totals (accepted scene growth is recorded in the module
    # docstring and ADR-064 addendum 14).
    "spring-garden": (449_000, 1.90),
    "cottage-garden": (368_000, 0.45),
    "food-forest": (512_000, 0.58),
    "wildlife-garden": (584_000, 0.32),
}


def _plan_triangles(qtbot, slug: str) -> collections.Counter[str]:
    from open_garden_planner.core import ProjectManager
    from open_garden_planner.services.example_library import BUNDLED_EXAMPLES
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.view3d.snapshot import snapshot_records

    scene, manager = CanvasScene(), ProjectManager()
    manager.load(scene, BUNDLED_EXAMPLES / f"{slug}.ogp", as_template=True)
    try:
        counts: collections.Counter[str] = collections.Counter()
        for record in snapshot_records(scene, SPECS[slug].day).values():
            if record.kind in PLANT_KINDS:
                for part in forge_record(record, lod=LOD0, cache=None):
                    counts[part.name] += part.mesh.triangle_count
        return counts
    finally:
        scene.clear()


@pytest.mark.parametrize("slug", sorted(PLAN_CEILINGS))
def test_a_plan_in_flower_stays_within_its_triangles(qtbot, slug: str) -> None:
    ceiling, flower_share = PLAN_CEILINGS[slug]
    counts = _plan_triangles(qtbot, slug)
    own = counts[PART_WOOD] + counts[PART_FOLIAGE]
    assert sum(counts.values()) <= ceiling, dict(counts)
    assert counts[FLOWER_PART] <= flower_share * own, dict(counts)


#: In bloom the flowers are drawn; out of bloom they collapse in the vertex stage. The
#: frame in bloom may cost at most this many times the frame out of it.
BLOOM_FRAME_RATIO_MAX = 1.5


@render_alone("perf: asserts a frame-time ratio")
@pytest.mark.perf
def test_a_garden_in_flower_costs_the_engine_little_more_than_out_of_flower(tmp_path) -> None:
    from tests.integration.quick3d_render_support import (
        REPO,
        artifact_path,
        driver_messages,
        render_env,
        render_tier_skip_reason,
    )

    reason = render_tier_skip_reason()
    if reason:
        pytest.skip(reason)
    driver = Path(__file__).with_name("plant_forge_bloom_perf_driver.py")
    proc = subprocess.run([sys.executable, str(driver), str(tmp_path)],
                          cwd=REPO, env=render_env(tmp_path, share_cache=False), capture_output=True,
                          text=True, timeout=600)
    assert proc.returncode == 0, proc.stdout[-1500:] + proc.stderr[-3000:]
    result = json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))
    result["qt"] = driver_messages(proc.stderr)
    assert result["qt"]["counts"]["error"] == 0, result["qt"]
    kept = artifact_path("plant-forge-bloom-cost.json")
    if kept is not None:
        kept.write_text(json.dumps(result, indent=2), encoding="utf-8")
    assert result["plants_in_bloom"] >= 20, result
    assert result["ratio"] <= BLOOM_FRAME_RATIO_MAX, result
