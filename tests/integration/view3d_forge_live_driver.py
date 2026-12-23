"""Live ``ForgeWorker.update_camera`` LOD sweep driver for #1230 (part of #1229).

A shown Qt Quick 3D host moves a camera along a fixed azimuth from the target
plant's midpoint through BOTH automatic LOD reaches (``lod_reaches(height)``,
past the hold band) and back, one constant-distance camera step at a time. The
production ``ForgeWorker`` (background thread, 256-entry cache) is driven through
``update_camera`` and ``step`` exactly like the live workspace; every step logs:

* the applied LOD of every plant (and the target's LOD),
* cumulative and per-step geometry uploads,
* visible frame gaps between presented frames (plus frames presented per step),
* resident plant/scene mesh bytes (and their peak),
* swap frames (with the LOD transition, distance and uploads).

Scenes/views (``--scenes``, ``--views``):
  family_garden  the bundled family garden, normal and backlit
  bench_small    the board's bench fixture, normal and backlit
  grove          the dense 8x8 mature date-palm grove, normal and backlit

The full output (``result.json`` with every step and final PNGs) is a developer
artifact and must be written outside the checkout. The compact versioned summary
is stored in ``quality/forge-control/summary-v1.json``.

Reproduce (from the repository root, output outside the checkout):

    venv/Scripts/python.exe tests/integration/view3d_forge_live_driver.py \
        --out "$env:TEMP/forge-live" --size 960x540 --preset high --steps-each-way 16

Use ``OGP_FORGE_CONTROL_TREE=<other worktree>`` to import that tree's product code
while this driver coordinates the run (used by scripts/benchmark_forge_control.py).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import platform
import statistics
import sys
import time
import traceback
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
TREE = Path(os.environ.get("OGP_FORGE_CONTROL_TREE") or REPO).resolve()
# TREE's app code first, this checkout's scripts and tests package next.
for _entry in (str(TREE / "src"), str(REPO), str(REPO / "scripts")):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

import script_isolation  # noqa: E402

if __name__ == "__main__":
    script_isolation.isolate_profile()

import forge_control  # noqa: E402

DAY = date(2026, 6, 21)
SCENES: tuple[str, ...] = ("family_garden", "bench_small", "grove")
VIEWS: tuple[str, ...] = ("normal", "backlit")
#: The foliage driver's suns: a high front-lit sun, and the golden-hour backlit sun.
VIEW_SPECS: dict[str, dict[str, Any]] = {
    "normal": {"sun": (40.0, 220.0), "camera_azimuth_deg": 200.0},
    "backlit": {"sun": (15.2, 286.0), "camera_azimuth_deg": 121.0},
}
FOV_DEG = 40.0
WIND_RUNNING = True
TREE_CONTROLS: tuple[tuple[str, float, float], ...] = (
    ("birch", 950.0, 260.0),
    ("oak", 950.0, 400.0),
    ("cherry_tree", 550.0, 260.0),
    ("apple_tree", 420.0, 180.0),
    ("willow", 700.0, 320.0),
    ("japanese_maple", 240.0, 150.0),
)
TREE_SEED = 303
#: The family garden's birch (same prefix as view3d_foliage_driver.SUBJECTS["tree"]).
FAMILY_TARGET_PREFIX = "2d451f98"
#: The dense grove matches tests/integration/plant_forge_grove_driver.py.
GROVE_SIZE, GROVE_RADIUS = 3_050.0, 762.0
GROVE_SPACING = 1_600.0
GROVE_EXTENT = 5_600.0


def _stats_ms(values: Sequence[float]) -> dict[str, Any]:
    if not values:
        return {
            "samples": 0,
            "median": None,
            "p90": None,
            "p95": None,
            "max": None,
            "min": None,
        }
    ordered = sorted(float(v) for v in values)
    return {
        "samples": len(ordered),
        "median": round(statistics.median(ordered), 4),
        "p90": round(ordered[int(0.90 * (len(ordered) - 1))], 4),
        "p95": round(ordered[int(0.95 * (len(ordered) - 1))], 4),
        "max": round(ordered[-1], 4),
        "min": round(ordered[0], 4),
    }


def _timed_host_class() -> type[Any]:
    from open_garden_planner.ui.view3d.quick3d.host import Quick3DHost

    class TimedHost(Quick3DHost):
        """Quick3DHost that records the GUI-thread time of every presented frame."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.frame_times: list[float] = []
            super().__init__(*args, **kwargs)

        def _on_frame_swapped(self) -> None:
            super()._on_frame_swapped()
            self.frame_times.append(time.perf_counter())

    return TimedHost


def _gpu_names() -> list[str]:
    try:
        from open_garden_planner.ui.view3d.quick3d import adapter_info

        enumerator = getattr(adapter_info, "_enum_adapters_dxgi", None)
        if callable(enumerator):
            adapters = enumerator()
            if adapters:
                return [str(description) for description, _flags in adapters]
    except Exception:
        pass
    return []


def _load_plan_scene(path: Path, day: date) -> dict[str, Any]:
    from open_garden_planner.core import ProjectManager
    from open_garden_planner.core.scene3d import GroundSpec
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.view3d.snapshot import snapshot_records

    scene = CanvasScene()
    manager = ProjectManager()
    manager.load(scene, path)
    location = manager.location if isinstance(manager.location, dict) else {}
    latitude = float(location.get("latitude", 52.0) or 52.0)
    frost_dates = location.get("frost_dates")
    records = snapshot_records(scene, day, latitude_deg=latitude)
    rect = scene.sceneRect()
    return {
        "records": records,
        "ground": GroundSpec(float(rect.width()), float(rect.height())),
        "latitude_deg": latitude,
        "frost_dates": frost_dates,
        "scene": scene,
    }


def _grove_scene(day: date) -> dict[str, Any]:
    from open_garden_planner.core.scene3d import (
        GroundSpec,
        Material,
        Params,
        Record,
        Transform,
    )

    records: dict[str, Record] = {}
    ring = (
        (-GROVE_RADIUS, -GROVE_RADIUS),
        (GROVE_RADIUS, -GROVE_RADIUS),
        (GROVE_RADIUS, GROVE_RADIUS),
        (-GROVE_RADIUS, GROVE_RADIUS),
    )
    step = int(2 * GROVE_EXTENT / 7)  # 8 positions: -5600 .. 5600
    positions = [-GROVE_EXTENT + k * step for k in range(8)]
    for i, east in enumerate(positions):
        for j, north in enumerate(positions):
            item_id = f"palm-{i}-{j}"
            records[item_id] = Record(
                item_id=item_id,
                kind="TREE",
                name="Date Palm",
                shape="circle",
                footprints=(ring,),
                transform=Transform(float(east), float(north), 0.0, 0.0),
                height_cm=GROVE_SIZE,
                material=Material("plant"),
                params=Params({
                    "seed": item_id,
                    "radius_cm": GROVE_RADIUS,
                    "sprite_species": "Date Palm",
                    "plant_category": "palm",
                }),
            )
    return {
        "records": records,
        "ground": GroundSpec(12_000.0, 12_000.0),
        "latitude_deg": 52.0,
        "frost_dates": None,
        "scene": None,
    }


def load_scene(name: str, day: date) -> dict[str, Any]:
    if name == "family_garden":
        path = TREE / "src" / "open_garden_planner" / "resources" / "examples" / "family-garden.ogp"
        return _load_plan_scene(path, day)
    if name == "bench_small":
        path = TREE / "tests" / "fixtures" / "plans" / "bench_small.ogp"
        return _load_plan_scene(path, day)
    if name == "grove":
        return _grove_scene(day)
    raise ValueError(f"unknown scene {name!r}; choose from {list(SCENES)}")


def select_target(name: str, records: Mapping[str, Any]) -> str:
    from open_garden_planner.core.plant_art import PLANT_KINDS
    from open_garden_planner.core.plant_forge import resolved_plant_height_cm

    plants = [
        record for record in records.values()
        if record.kind in PLANT_KINDS and resolved_plant_height_cm(record) is not None
    ]
    if not plants:
        raise ValueError(f"{name}: no forgeable plants in the scene")

    def height(record: Any) -> float:
        return float(resolved_plant_height_cm(record) or 0.0)

    if name == "family_garden":
        preferred = [r for r in plants if str(r.item_id).startswith(FAMILY_TARGET_PREFIX)]
        if preferred:
            return max(preferred, key=height).item_id
    if name == "grove":
        return min(
            plants,
            key=lambda r: (
                float(r.transform.east_cm) ** 2 + float(r.transform.north_cm) ** 2,
                str(r.item_id),
            ),
        ).item_id
    return max(plants, key=lambda r: (height(r), str(r.item_id))).item_id


def _pump_events(worker: Any | None = None, *, max_items: int = 8) -> None:
    from PyQt6.QtCore import QCoreApplication

    QCoreApplication.processEvents()
    if worker is not None:
        worker.step(max_items=max_items)


def _wait_initial_forge(host: Any, worker: Any, plant_ids: Sequence[str],
                        timeout_s: float) -> None:
    deadline = time.perf_counter() + timeout_s
    expected = set(plant_ids)
    while True:
        worker.step(max_items=8)
        if worker.pending_count == 0 and expected <= set(worker._applied_state):
            return
        if time.perf_counter() >= deadline:
            missing = sorted(expected - set(worker._applied_state))
            if missing:
                raise ValueError(f"missing plant(s) after initial forge: {missing}")
            raise TimeoutError(
                f"Plant Forge did not finish initial forge within {timeout_s:.1f}s "
                f"(pending={worker.pending_count})"
            )
        time.sleep(0.001)


def detect_presentation_mode(host: Any) -> str:
    """Return ``"presented"`` if the shown host swaps frames, else ``"readback"``.

    A real visible desktop presents frames continuously while the wind runs;
    when the display is asleep/off (the board's documented case) no frame is
    presented, so the sweep falls back to finished readbacks and labels the
    presentation timing as readback, never as visible frame gaps.
    """
    from PyQt6.QtCore import QCoreApplication

    started_frames = host.frames_presented
    detect_deadline = time.perf_counter() + 1.0
    while time.perf_counter() < detect_deadline:
        QCoreApplication.processEvents()
        if host.frames_presented > started_frames:
            return "presented"
        time.sleep(0.001)
    return "readback"


def _warmup_view(
    host: Any,
    worker: Any,
    presentation_mode: str,
    frames: int,
    timeout_s: float,
) -> None:
    from PyQt6.QtCore import QCoreApplication

    if presentation_mode == "readback":
        for _ in range(frames):
            host.grab("forge-control-warmup")
            worker.step(max_items=8)
            QCoreApplication.processEvents()
        return
    deadline = time.perf_counter() + timeout_s
    start = len(host.frame_times)
    while len(host.frame_times) - start < frames:
        QCoreApplication.processEvents()
        worker.step(max_items=8)
        if time.perf_counter() >= deadline:
            raise TimeoutError(
                f"shown host presented only {len(host.frame_times) - start} of {frames} "
                f"warm-up frames within {timeout_s:.1f}s"
            )
        time.sleep(0.001)


def create_session(size: tuple[int, int], log: Any) -> dict[str, Any]:
    from open_garden_planner.core.plant_forge import ForgeCache
    from open_garden_planner.core.scene3d import SceneSync
    from open_garden_planner.core.scene3d.builders import production_registry
    from open_garden_planner.ui.view3d.quick3d.adapter import Quick3DSink
    from open_garden_planner.ui.view3d.quick3d.offscreen import ensure_application

    ensure_application()
    TimedHost = _timed_host_class()
    host = TimedHost(size, log=log)
    host.show()
    if not host.wait_ready(30.0):
        host.close()
        raise RuntimeError("shown host did not become live")
    host.set_wind_running(True)
    presentation_mode = detect_presentation_mode(host)
    sink = Quick3DSink(host)
    sync = SceneSync(sink, production_registry())
    return {
        "host": host,
        "sink": sink,
        "sync": sync,
        "cache": ForgeCache(max_entries=256),
        "presentation_mode": presentation_mode,
        "size": [int(size[0]), int(size[1])],
    }


def _measure_creation_lookup() -> dict[str, Any]:
    from open_garden_planner.core.plant_art import SpriteRef
    from open_garden_planner.core.plant_forge import ForgeCache, forge_plant

    controls = [(SpriteRef("species", name), h, r) for name, h, r in TREE_CONTROLS]
    cold: list[float] = []
    for ref, height, radius in controls:
        for lod in (0, 1, 2):
            for _ in range(2):
                started = time.perf_counter()
                forge_plant(ref, height, radius, seed=TREE_SEED, lod=lod, cache=None)
                cold.append((time.perf_counter() - started) * 1000.0)
    cache = ForgeCache(max_entries=256)
    for ref, height, radius in controls:
        for lod in (0, 1, 2):
            forge_plant(ref, height, radius, seed=TREE_SEED, lod=lod, cache=cache)
    warm: list[float] = []
    for _ in range(5):
        for ref, height, radius in controls:
            for lod in (0, 1, 2):
                started = time.perf_counter()
                forge_plant(ref, height, radius, seed=TREE_SEED, lod=lod, cache=cache)
                warm.append((time.perf_counter() - started) * 1000.0)
    return {
        "recipes": [f"species/{name}" for name, _h, _r in TREE_CONTROLS],
        "seed": TREE_SEED,
        "lods": [0, 1, 2],
        "creation_cold_ms": _stats_ms(cold),
        "lookup_warm_ms": _stats_ms(warm),
        "creation_cold_samples_ms": [round(v, 4) for v in cold],
        "lookup_warm_samples_ms": [round(v, 4) for v in warm],
    }


def run_sweep(
    scene_name: str,
    records: Mapping[str, Any],
    ground: Any,
    target_id: str,
    *,
    day: date,
    latitude_deg: float,
    frost_dates: Mapping[str, object] | None,
    view: str,
    size: tuple[int, int],
    preset: str,
    steps_each_way: int,
    warmup_frames: int,
    warmup_timeout_s: float,
    step_timeout_s: float,
    out: Path,
    log: Any,
    session: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    from PyQt6.QtCore import QCoreApplication

    from open_garden_planner.core.plant_art import PLANT_KINDS
    from open_garden_planner.core.plant_forge import (
        LOD_HOLD_BAND,
        lod_reaches,
        resolved_plant_height_cm,
    )
    from open_garden_planner.core.scene3d import SunState
    from open_garden_planner.core.scene3d.look import look_for
    from open_garden_planner.ui.view3d.forge_worker import ForgeWorker

    if session is None:
        session = create_session(size, log)
    host = session["host"]
    sink = session["sink"]
    sync = session["sync"]
    cache = session["cache"]
    presentation_mode = str(session["presentation_mode"])
    view_spec = VIEW_SPECS[view]
    sun = SunState(
        elevation_deg=float(view_spec["sun"][0]),
        azimuth_deg=float(view_spec["sun"][1]),
    )
    look = look_for(sun, preset)
    target_record = records[target_id]
    height_cm = float(resolved_plant_height_cm(target_record) or 0.0)
    reach0, reach1 = lod_reaches(height_cm)
    start_distance = max(1.0, 0.5 * reach0)
    end_distance = max(
        start_distance + 10.0,
        reach1 * (1.0 + LOD_HOLD_BAND) * 1.03,
    )
    if steps_each_way < 1:
        raise ValueError("steps_each_way must be at least 1")
    step_cm = (end_distance - start_distance) / float(steps_each_way)
    azimuth = math.radians(float(view_spec["camera_azimuth_deg"]))
    dir_x, dir_y = math.sin(azimuth), math.cos(azimuth)
    target_xy = (
        float(target_record.transform.east_cm),
        float(target_record.transform.north_cm),
    )
    target_z = float(target_record.transform.base_cm) + 0.5 * height_cm
    target_point = (target_xy[0], target_xy[1], target_z)

    def eye_at(distance: float) -> tuple[float, float, float]:
        return (
            target_xy[0] + dir_x * distance,
            target_xy[1] + dir_y * distance,
            target_z,
        )

    forward = (-dir_x, -dir_y, 0.0)
    plant_ids = sorted(
        str(record.item_id)
        for record in records.values()
        if record.kind in PLANT_KINDS and resolved_plant_height_cm(record) is not None
    )
    expected = set(plant_ids)
    if target_id not in expected:
        raise ValueError(f"missing plant: target_id={target_id!r} not in scene plants")

    worker: Any = None
    try:
        start_eye = eye_at(start_distance)
        host.set_look(look)
        if not host.is_software_adapter():
            host.set_sky(look.sky)
        host.set_camera(start_eye, target_point, FOV_DEG)
        sync.apply(records, sun=sun, ground=ground)
        worker = ForgeWorker(
            sink,
            cache=cache,
            background=True,
            season_sink=host.set_plant_seasons,
        )
        worker.submit_snapshot(
            records.values(),
            camera_pos=start_eye,
            camera_forward=forward,
            plan_date=day,
            latitude_deg=latitude_deg,
            frost_dates=frost_dates,
        )
        _wait_initial_forge(host, worker, plant_ids, warmup_timeout_s)
        _warmup_view(host, worker, presentation_mode, warmup_frames, warmup_timeout_s)
        # One fresh frame right before the measured sweep establishes the gap baseline.
        QCoreApplication.processEvents()
        worker.step(max_items=8)
        if presentation_mode == "readback":
            host.grab("forge-control-baseline")

        initial_levels = {
            item_id: int(worker._applied_state[item_id][1]) for item_id in plant_ids
        }
        initial_uploads = sink.geometry_uploads
        previous_levels = dict(initial_levels)
        previous_uploads = initial_uploads
        previous_frame_time = (
            host.frame_times[-1] if host.frame_times else time.perf_counter()
        )
        steps: list[dict[str, Any]] = []
        swaps: list[dict[str, Any]] = []
        all_frame_gaps: list[float] = []
        all_readbacks: list[float] = []
        edit_values: list[float] = []
        total_step_values: list[float] = []
        steps_without_frame = 0
        peak_plant_mesh_bytes = 0
        peak_scene_mesh_bytes = 0

        path_rows: list[tuple[str, float]] = [("start", start_distance)]
        path_rows += [
            ("out", start_distance + k * step_cm) for k in range(1, steps_each_way + 1)
        ]
        path_rows += [
            ("back", end_distance - k * step_cm) for k in range(1, steps_each_way + 1)
        ]

        for frame_index, (phase, distance) in enumerate(path_rows):
            eye = eye_at(distance)
            step_started = time.perf_counter()
            worker_work = 0.0
            frames_before = len(host.frame_times)
            if phase != "start":
                host.set_camera(eye, target_point, FOV_DEG)
                host.request_frame()
                t0 = time.perf_counter()
                worker.update_camera(eye, forward, force_lod=None)
                worker_work += (time.perf_counter() - t0) * 1000.0
            deadline = time.perf_counter() + step_timeout_s
            frames_from = frames_before
            readback_ms: float | None = None
            while True:
                QCoreApplication.processEvents()
                t0 = time.perf_counter()
                worker.step(max_items=8)
                worker_work += (time.perf_counter() - t0) * 1000.0
                uploads_now = sink.geometry_uploads
                if uploads_now != previous_uploads:
                    frames_from = len(host.frame_times)
                    previous_uploads = uploads_now
                if worker.pending_count == 0:
                    if presentation_mode == "readback":
                        t_read = time.perf_counter()
                        host.grab("forge-control-step")
                        readback_ms = (time.perf_counter() - t_read) * 1000.0
                        all_readbacks.append(readback_ms)
                        break
                    if len(host.frame_times) > frames_from:
                        break
                if time.perf_counter() >= deadline:
                    raise TimeoutError(
                        f"{scene_name}/{view} step {frame_index} did not present a frame "
                        f"and settle the worker within {step_timeout_s:.1f}s "
                        f"(pending={worker.pending_count})"
                    )
                time.sleep(0.0005)

            new_times = host.frame_times[frames_before:]
            step_gaps: list[float] = []
            if new_times:
                times = [previous_frame_time, *new_times]
                step_gaps = [
                    (after - before) * 1000.0 for before, after in zip(times, times[1:], strict=False)
                ]
                all_frame_gaps.extend(step_gaps)
                previous_frame_time = new_times[-1]
            elif presentation_mode == "presented":
                steps_without_frame += 1
            step_total_ms = (time.perf_counter() - step_started) * 1000.0
            edit_values.append(worker_work)
            total_step_values.append(step_total_ms)

            levels_now = {
                item_id: int(worker._applied_state[item_id][1]) for item_id in plant_ids
            }
            uploads_now = int(sink.geometry_uploads)
            uploads_delta = uploads_now - int(initial_uploads) if frame_index == 0 else (
                uploads_now - int(steps[-1]["uploads"])
            )
            plant_mesh_bytes = int(
                sum(
                    forge_control.mesh_array_bytes(part.mesh)
                    for item_id in plant_ids
                    for part in sink.item(item_id).parts
                )
            )
            scene_mesh_bytes = int(
                sum(
                    forge_control.mesh_array_bytes(part.mesh)
                    for item_id in sink.item_ids()
                    for part in sink.item(item_id).parts
                )
            )
            peak_plant_mesh_bytes = max(peak_plant_mesh_bytes, plant_mesh_bytes)
            peak_scene_mesh_bytes = max(peak_scene_mesh_bytes, scene_mesh_bytes)
            target_lod = int(levels_now[target_id])
            changed_levels = {
                item_id: [previous_levels[item_id], levels_now[item_id]]
                for item_id in plant_ids
                if previous_levels.get(item_id) != levels_now[item_id]
            }
            swap = target_lod != int(previous_levels[target_id]) or uploads_delta > 0
            if swap:
                swaps.append(
                    {
                        "frame": frame_index,
                        "phase": phase,
                        "distance_cm": round(distance, 3),
                        "target_lod": target_lod,
                        "previous_target_lod": int(previous_levels[target_id]),
                        "uploads_delta": int(uploads_delta),
                        "changed_levels": changed_levels,
                    }
                )
            row = {
                "frame": frame_index,
                "phase": phase,
                "distance_cm": round(distance, 4),
                "eye": [round(float(v), 3) for v in eye],
                "target_lod": target_lod,
                "applied_levels": levels_now,
                "uploads": uploads_now,
                "uploads_delta": int(uploads_delta),
                "plant_mesh_bytes": plant_mesh_bytes,
                "scene_mesh_bytes": scene_mesh_bytes,
                "new_frames": len(new_times),
                "frame_gap_max_ms": round(max(step_gaps), 3) if step_gaps else None,
                "frame_gaps_ms": [round(v, 3) for v in step_gaps],
                "readback_ms": round(readback_ms, 3) if readback_ms is not None else None,
                "edit_ms": round(worker_work, 3),
                "step_total_ms": round(step_total_ms, 3),
                "swap": bool(swap),
            }
            steps.append(row)
            previous_levels = levels_now
            log("step", scene=scene_name, view=view, frame=frame_index, leg=phase,
                distance=round(distance, 1), lod=target_lod, uploads=uploads_now,
                frames=len(new_times), readback_ms=row["readback_ms"],
                edit_ms=round(worker_work, 2))

        end_frame_file = None
        with contextlib.suppress(Exception):
            image = host.grab("forge-control-end")
            end_frame_file = f"{scene_name}_{view}_end.png"
            if not image.save(str(out / end_frame_file)):
                end_frame_file = None

        levels_seen = sorted({int(step["target_lod"]) for step in steps})
        if presentation_mode == "presented":
            presentation_stats = _stats_ms(all_frame_gaps)
        else:
            presentation_stats = _stats_ms(all_readbacks)
        summary = {
            "scene": scene_name,
            "view": view,
            "date": day.isoformat(),
            "build_date": day.isoformat(),
            "time_utc": datetime.now(UTC).isoformat(),
            "sun": {
                "elevation_deg": float(sun.elevation_deg),
                "azimuth_deg": float(sun.azimuth_deg),
            },
            "preset": preset,
            "size": [int(size[0]), int(size[1])],
            "camera_azimuth_deg": float(view_spec["camera_azimuth_deg"]),
            "fov_deg": FOV_DEG,
            "wind_running": bool(WIND_RUNNING),
            "wind_strength": float(getattr(look, "wind_strength", 0.0)),
            "ao": bool(look.preset.ambient_occlusion),
            "ao_bias_cm": float(getattr(getattr(look, "atmosphere", None), "ao_bias_cm", 0.0)),
            "presentation_mode": presentation_mode,
            "visible_frame_gap_reason": (
                None if presentation_mode == "presented"
                else "no frame was presented in the 1.0 s detection window "
                     "(display asleep/off); finished readback latency is labelled instead"
            ),
            "plant_ids": plant_ids,
            "plant_count": len(plant_ids),
            "target_id": target_id,
            "target_height_cm": height_cm,
            "lod0_reach_cm": float(reach0),
            "lod1_reach_cm": float(reach1),
            "hold_band": float(LOD_HOLD_BAND),
            "lod_policy_label": (
                f"{target_id}: LOD0 <= {reach0:.0f} cm; LOD1 <= {reach1:.0f} cm "
                f"(hold band {LOD_HOLD_BAND:g}); selected by production "
                "ForgeWorker.update_camera (background, camera sweep)"
            ),
            "start_distance_cm": float(start_distance),
            "end_distance_cm": float(end_distance),
            "speed_cm_per_step": float(step_cm),
            "steps_each_way": int(steps_each_way),
            "warmup_frames": int(warmup_frames),
            "levels_seen": levels_seen,
            "initial_target_lod": int(initial_levels[target_id]),
            "final_target_lod": int(steps[-1]["target_lod"]),
            "swap_frames": [int(s["frame"]) for s in swaps],
            "swaps": swaps,
            "uploads_initial": int(initial_uploads),
            "uploads_final": int(sink.geometry_uploads),
            "uploads_delta": int(sink.geometry_uploads - initial_uploads),
            "peak_plant_mesh_bytes": int(peak_plant_mesh_bytes),
            "peak_scene_mesh_bytes": int(peak_scene_mesh_bytes),
            "presented_frames": int(sum(int(step["new_frames"]) for step in steps)),
            "steps_without_presented_frame": int(steps_without_frame),
            "visible_frame_gaps_ms": _stats_ms(all_frame_gaps) if all_frame_gaps else None,
            "readback_ms": _stats_ms(all_readbacks) if all_readbacks else None,
            "presentation_frame_gap_ms": presentation_stats,
            "presentation_timing_ms": presentation_stats,
            "edit_ms": _stats_ms(edit_values),
            "step_total_ms": _stats_ms(total_step_values),
            "end_frame_file": end_frame_file,
            "graphics_api": host.graphics_api(),
            "software_adapter": bool(host.is_software_adapter()),
            "steps": steps,
        }
        forge_control.validate_live_sweep(
            summary, expected_ids=plant_ids, expected_date=day
        )
        hardware = {
            "platform": platform.platform(),
            "processor": platform.processor() or platform.machine(),
            "machine": platform.machine(),
            "logical_cpus": os.cpu_count(),
            "python": platform.python_version(),
            "qt": __import__("PyQt6.QtCore", fromlist=["QT_VERSION_STR"]).QT_VERSION_STR,
            "graphics_api": host.graphics_api(),
            "software_adapter": bool(host.is_software_adapter()),
            "adapter_names": _gpu_names(),
        }
        return summary, hardware
    finally:
        with contextlib.suppress(Exception):
            if worker is not None:
                worker.shutdown()
        with contextlib.suppress(Exception):
            worker = None


def _parse_size(text: str) -> tuple[int, int]:
    try:
        width_s, height_s = str(text).lower().split("x", 1)
        width, height = int(width_s), int(height_s)
    except ValueError as error:
        raise ValueError(f"--size must be WIDTHxHEIGHT, got {text!r}") from error
    if width < 64 or height < 64:
        raise ValueError(f"--size too small: {text!r}")
    return width, height


def _parse_list(text: str, allowed: Sequence[str], label: str) -> list[str]:
    values = [v.strip() for v in str(text).split(",") if v.strip()]
    bad = [v for v in values if v not in allowed]
    if bad or not values:
        raise ValueError(f"unknown {label} {bad}; choose from {list(allowed)}")
    return values


def _output_outside_checkout(out: Path) -> None:
    if out.resolve().is_relative_to(REPO.resolve()):
        raise ValueError(f"--out must be outside the checkout ({REPO}); got {out}")


def main(argv: list[str] | None = None) -> int:
    script_isolation.isolate()
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scenes", default=",".join(SCENES))
    parser.add_argument("--views", default=",".join(VIEWS))
    parser.add_argument("--size", default="960x540")
    parser.add_argument("--preset", default="high")
    parser.add_argument("--steps-each-way", type=int, default=16)
    parser.add_argument("--warmup-frames", type=int, default=4)
    parser.add_argument("--warmup-timeout-s", type=float, default=60.0)
    # A presented sweep can hit a ~10 s first-reveal pipeline/render stall at the
    # first far LOD swap on D3D11 (measured 7.4-9.6 s on the RTX 4070).  The
    # watchdog only bounds a hung run; it does not alter the recorded gap stats.
    parser.add_argument("--step-timeout-s", type=float, default=30.0)
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        _output_outside_checkout(args.out)
        scenes = _parse_list(args.scenes, SCENES, "scenes")
        views = _parse_list(args.views, VIEWS, "views")
        size = _parse_size(args.size)
        if args.steps_each_way < 1:
            raise ValueError("--steps-each-way must be at least 1")
        if args.warmup_frames < 1:
            raise ValueError("--warmup-frames must be at least 1")
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    from open_garden_planner.ui.view3d.quick3d import offscreen
    from open_garden_planner.ui.view3d.quick3d.runlog import RenderLog

    log = RenderLog(out / "render.log")
    offscreen.ensure_application()
    result: dict[str, Any] = {
        "schema_version": 1,
        "tool": "view3d_forge_live_driver",
        "status": "running",
        "tree": str(TREE),
        "driver_tree": str(REPO),
        "generated_at": datetime.now(UTC).isoformat(),
        "config": {
            "scenes": scenes,
            "views": views,
            "size": list(size),
            "preset": args.preset,
            "steps_each_way": args.steps_each_way,
            "warmup_frames": args.warmup_frames,
        },
    }
    started = time.perf_counter()
    sweeps: list[dict[str, Any]] = []
    session: dict[str, Any] | None = None
    try:
        session = create_session(size, log)
        result["presentation_mode"] = session["presentation_mode"]
        timings = _measure_creation_lookup()
        for scene_name in scenes:
            scene_data = load_scene(scene_name, DAY)
            records = scene_data["records"]
            target_id = select_target(scene_name, records)
            try:
                for view in views:
                    summary, hardware = run_sweep(
                        scene_name,
                        records,
                        scene_data["ground"],
                        target_id,
                        day=DAY,
                        latitude_deg=float(scene_data["latitude_deg"]),
                        frost_dates=scene_data.get("frost_dates"),
                        view=view,
                        size=size,
                        preset=args.preset,
                        steps_each_way=args.steps_each_way,
                        warmup_frames=args.warmup_frames,
                        warmup_timeout_s=args.warmup_timeout_s,
                        step_timeout_s=args.step_timeout_s,
                        out=out,
                        log=log,
                        session=session,
                    )
                    sweeps.append(summary)
                    result["hardware"] = hardware
                    result["sweeps"] = sweeps
                    (out / "result.json").write_text(
                        json.dumps(result, indent=1) + "\n", encoding="utf-8"
                    )
            finally:
                if scene_data.get("scene") is not None:
                    scene_data["scene"].clear()
        all_edit = [float(step["edit_ms"]) for sweep in sweeps for step in sweep["steps"]]
        all_presentation = [
            float(sweep["presentation_timing_ms"]["median"])
            for sweep in sweeps
            if sweep["presentation_timing_ms"]["median"] is not None
        ]
        all_step_totals = [
            float(step["step_total_ms"]) for sweep in sweeps for step in sweep["steps"]
        ]
        all_readbacks = [
            float(sweep["readback_ms"]["median"])
            for sweep in sweeps
            if sweep.get("readback_ms") is not None
            and sweep["readback_ms"]["median"] is not None
        ]
        result["timings"] = {
            **timings,
            "edit_ms": _stats_ms(all_edit),
            "presentation_timing_ms": {
                "per_sweep_medians": [round(v, 4) for v in all_presentation],
                "median_of_sweep_medians": round(statistics.median(all_presentation), 4)
                if all_presentation else None,
                "p95_of_sweep_medians": round(
                    sorted(all_presentation)[int(0.95 * (len(all_presentation) - 1))], 4
                ) if all_presentation else None,
                "modes": sorted({str(sweep.get("presentation_mode")) for sweep in sweeps}),
            },
            "readback_medians_ms": [round(v, 4) for v in all_readbacks],
            "step_total_ms": _stats_ms(all_step_totals),
        }
        result["status"] = "ok"
    except Exception as error:
        result["status"] = "error"
        result["error"] = f"{type(error).__name__}: {error}"
        result["traceback"] = traceback.format_exc()
        log("error", error=result["error"])
        code = 2
    else:
        code = 0
    finally:
        if session is not None:
            with contextlib.suppress(Exception):
                session["host"].close()
        result["total_s"] = round(time.perf_counter() - started, 3)
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
        log("done", status=result["status"], total_s=result["total_s"])
        log.close()
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
