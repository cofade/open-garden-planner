"""Render-tier driver for the #1246 lawn tufts (paired production / control).

Not a test module. ``test_lawn_tufts_render.py`` runs it twice with a real window
system: ``--arm production`` uses the ordinary cached sward, ``--arm control``
neutralises ``surfaces._tufts`` so the same roots/values are drawn ungrouped. It builds
a synthetic 10 x 8 m plan from ``bench_small.ogp`` with one planted lawn (1 x 1 m to
9 x 7 m) - no other geometry - and renders ten 640 x 360 frames of a slow low grazing
move across it at the High preset, writing numbers, not assertions, to ``result.json``.

    python tests/integration/lawn_tufts_render_driver.py --out <dir> --arm production
"""

from __future__ import annotations

import argparse
import copy
import datetime
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

REPO = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    for entry in (str(REPO / "src"), str(REPO / "scripts"), str(REPO)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    import script_isolation

    script_isolation.isolate_profile()

PLAN_SOURCE = REPO / "tests" / "fixtures" / "plans" / "bench_small.ogp"
LAWN = (100.0, 100.0, 900.0, 700.0)
CANVAS = (1000.0, 800.0)
SIZE = (640, 360)
FOV_DEG = 58.0
EYE_FROM = (200.0, 300.0, 120.0)
TARGET_FROM = (700.0, 450.0, 15.0)
STEP_CM = 25.0
FRAMES = 10
WHEN = datetime.datetime(2026, 6, 21, 14, 30, tzinfo=datetime.UTC)
DAY = datetime.date(2026, 6, 21)


def synthetic_plan(out: Path) -> Path:
    """Clone bench_small's layers/location, keeping one 1 x 1 m .. 9 x 7 m lawn."""
    data = json.loads(PLAN_SOURCE.read_text(encoding="utf-8"))
    lawn = next(
        item for item in data["objects"]
        if isinstance(item, dict) and item.get("object_type") == "LAWN"
    )
    lawn = copy.deepcopy(lawn)
    lawn["item_id"] = "00000000-0000-4000-8000-000000000001"
    lawn["name"] = "Lawn"
    lawn["points"] = [
        {"x": LAWN[0], "y": LAWN[1]}, {"x": LAWN[2], "y": LAWN[1]},
        {"x": LAWN[2], "y": LAWN[3]}, {"x": LAWN[0], "y": LAWN[3]},
    ]
    data["canvas"] = {"width": CANVAS[0], "height": CANVAS[1]}
    data["objects"] = [lawn]
    path = out / "lawn_tufts_plan.ogp"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def luma(rgb: np.ndarray) -> np.ndarray:
    return 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]


def measure(out: Path, arm: str) -> dict[str, Any]:
    import script_isolation

    script_isolation.isolate()
    import render_beauty_board as rbb
    from scripts import board_probes as probes

    from open_garden_planner.core.scene3d.builders import production_registry
    from open_garden_planner.ui.view3d.quick3d.runlog import RenderLog
    from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

    if arm == "control":
        from open_garden_planner.core.scene3d.builders import surfaces

        def _identity_tufts(_roots: Any, _rng: Any, heading: Any, height: Any,
                            shade: Any) -> tuple[Any, Any, Any]:
            return heading, height, shade

        surfaces._tufts = _identity_tufts
    plan = synthetic_plan(out)
    log = RenderLog(out / "driver.log")
    args = rbb._parse([
        "--plan", str(plan), "--out", str(out), "--presets", "high",
        "--shots", "none", "--size", f"{SIZE[0]}x{SIZE[1]}",
    ])
    metrics: dict[str, Any] = {"status": "running"}
    board = rbb.run(args, out, log, metrics)
    records = board.records_for(DAY)
    sun = board.sun_at(WHEN)
    look = rbb.look_for(sun, "high")
    frames: list[np.ndarray] = []
    views: list[Any] = []
    opens: list[float] = []
    total_s = 0.0
    for index in range(FRAMES):
        shift = STEP_CM * index
        eye = (EYE_FROM[0] + shift, EYE_FROM[1], EYE_FROM[2])
        target = (TARGET_FROM[0] + shift, TARGET_FROM[1], TARGET_FROM[2])
        started = time.perf_counter()
        rgb, _frame, info = board.frame(
            f"f{index:02d}", records,
            shot=PerspectiveShot(eye, target, FOV_DEG), sun=sun, look=look,
            ground=board.plan_ground(), registry=production_registry(),
            baked=True, size=SIZE,
        )
        total_s += time.perf_counter() - started
        frames.append(np.asarray(rgb, dtype=np.float64))
        views.append(probes.Pinhole(eye, target, FOV_DEG, SIZE))
        opens.append(float(info["open_ms"]))

    def lawn_mask(view: Any, near: float = 60.0, far: float = 700.0) -> np.ndarray:
        east, north, dist = probes.ground_hits(view)
        with np.errstate(invalid="ignore"):
            return (
                (east >= LAWN[0]) & (east <= LAWN[2])
                & (north >= LAWN[1]) & (north <= LAWN[3])
                & np.isfinite(dist) & (dist >= near) & (dist <= far)
            )

    first = frames[0]
    first_luma = luma(first)
    mask = lawn_mask(views[0])
    still = probes.flat_share(first, mask)
    still["luma_mean"] = round(float(first_luma[mask].mean()), 3)
    still["luma_std"] = round(float(first_luma[mask].std()), 3)
    east0, north0, _dist0 = probes.ground_hits(views[0])
    sub = (
        mask
        & ((np.arange(SIZE[1])[:, None] % 4) == 0)
        & ((np.arange(SIZE[0])[None, :] % 4) == 0)
    )
    points = np.column_stack([
        east0[sub], north0[sub], np.zeros(int(sub.sum())),
    ])
    track = probes.track_luma(frames, views, points)
    series = probes.temporal_noise(track)
    seam_points = np.column_stack([
        np.linspace(840.0, 960.0, 25), np.full(25, 400.0), np.zeros(25),
    ])
    seam_luma = [float(v) for v in probes.track_luma(frames[:1], views[:1], seam_points)[0]]
    seam_steps = [abs(seam_luma[i + 1] - seam_luma[i]) for i in range(len(seam_luma) - 1)]
    result = {
        "status": "ok",
        "arm": arm,
        "still_lawn": still,
        "track": series,
        "track_points": int(len(points)),
        "seam": {
            "max_step": round(max(seam_steps), 3),
            "mean_step": round(float(np.mean(seam_steps)), 3),
            "luma": [round(v, 2) for v in seam_luma],
        },
        "open_ms": opens,
        "open_ms_median": round(float(np.median(opens)), 1),
        "total_render_s": round(total_s, 2),
        "graphics": board.metrics.get("graphics"),
        "qt": {"errors": board.qt_errors[:3], "warnings": board.qt_warnings[:3]},
    }
    (out / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    log.close()
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--arm", choices=("production", "control"), required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        measure(args.out, args.arm)
    except Exception as error:  # report; the test judges the exit code
        (args.out / "result.json").write_text(
            json.dumps({"status": "error", "error": f"{type(error).__name__}: {error}"}),
            encoding="utf-8",
        )
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
