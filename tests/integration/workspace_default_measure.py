"""The measuring scenarios of the default flip (Phase 17 L1.9) — from source only.

Not a test module. ``workspace_gate_hook.py`` looks a scenario up here when it is
neither one of its own nor one of ``workspace_gate_measure.py``'s; each runs INSIDE
the real app (the product's ``main()``, a throw-away settings store) on the GUI thread
and reports through ``hook.step``. Judged in ``test_view3d_default_render.py``.

- ``budget`` — the app's start with 3D never opened (time to the first turn of the
  event loop with the window built; what of the engine is imported: nothing), the
  first switch to 3D (to the first PRESENTED frame, and to the first finished
  readback), memory after the first frame and after 100 edits (committed memory
  and the process's dedicated GPU memory, medians of three readings — private bytes
  swing by 100 MB and more within a run, L1.8), and the pipeline's own cost per
  edit (the whole-plan snapshot and the apply, from the pass reports).
- ``date_playback`` — #531: an arrow key held in the date field (a step every
  33 ms) while 3D shows a plan with dated plants; committed and GPU memory every
  five seconds, how many regrowths the steps cost.

Measuring rules as in ``workspace_gate_measure.py``: a frame is a finished readback,
taken only where it is the measured thing, never inside a memory loop.
"""

from __future__ import annotations

import gc
import statistics
import sys
import time
from collections.abc import Iterator
from datetime import date, timedelta
from typing import Any

import workspace_gate_hook as hook  # the runner's module: already imported, first
import workspace_gate_measure as measure

step = hook.step
facts = hook.workspace_facts

#: Module prefixes that ARE the engine: none of them may be loaded before 3D is asked for.
ENGINE_PREFIXES = ("PyQt6.QtQuick", "PyQt6.QtQml", "PyQt6.QtQuickWidgets", "PyQt6.QtQuick3D",
                   "open_garden_planner.ui.view3d.quick3d")


def engine_modules() -> list[str]:
    return sorted(name for name in sys.modules if name.startswith(ENGINE_PREFIXES))


def _memory(readings: int = 3) -> dict[str, Any]:
    """Medians of ``readings`` readings 200 ms apart (private bytes swing — L1.8)."""
    private: list[float] = []
    gpu: list[float] = []
    for index in range(readings):
        if index:
            measure._pump(200)
        gc.collect()
        private.append(measure.private_mb())
        reading = measure.gpu_dedicated_mb()
        if reading.get("available"):
            gpu.append(float(reading["process_dedicated_mb"]))
    return {"private_mb": round(statistics.median(private), 1),
            "private_mb_readings": [round(value, 1) for value in private],
            "gpu_dedicated_mb": round(statistics.median(gpu), 1) if gpu else None}


def scenario_budget(window: Any, args: dict[str, Any]) -> Iterator[Any]:
    """The budget rows of L1.9 (module docstring), one process, in order."""
    step("before_3d", engine=engine_modules(), modules=len(sys.modules),
         started_s=round(time.time() - hook._state["started"], 3), **facts(window))
    memory_before = _memory()
    workspace = window._workspace
    clicked = time.perf_counter()
    window._view3d_action.trigger()             # View -> "3D View": Split (L1.9)
    yield hook._running(window)
    first_frame_s = time.perf_counter() - clicked
    host = workspace.host
    ready = host.wait_ready(measure.OPEN_WAIT_S) if host is not None else False
    grab_ms, _image = measure._grab(host) if ready else (float("nan"), None)
    first_readback_s = time.perf_counter() - clicked
    yield hook._settled(window)
    yield 1500                                  # the first frames settle; the look builds its sky
    controller = workspace.controller
    step("opened", first_frame_s=round(first_frame_s, 3),
         first_readback_s=round(first_readback_s, 3), grab_ms=round(grab_ms, 1),
         memory_before_3d=memory_before, memory_after_open=_memory(),
         engine=len(engine_modules()), **facts(window))
    reports: list[Any] = []
    controller.applied.connect(reports.append)
    script = measure._edits(window, int(args.get("edits", 100)))
    for _kind, edit in script:
        edit()
        measure._pump_until(lambda: controller.idle, 5.0)
        measure._pump(10)
    yield hook._settled(window)
    yield 1000
    controller.applied.disconnect(reports.append)
    passes = [report for report in reports if report.snapshot]
    step("edited", edits=len(script), passes=len(passes),
         snapshot_ms=measure._summary([report.snapshot_ms for report in passes] or [0.0]),
         apply_ms=measure._summary([report.apply_ms for report in passes] or [0.0]),
         memory_after_edits=_memory(),
         cache_releases=getattr(host, "cache_releases", None), **facts(window))
    yield 100


def _add_dated_plants(window: Any, count: int) -> list[str]:
    """``count`` apple trees dropped from the gallery (the bundled species: a mature size
    to grow towards) and measured on their planting day — every date step regrows each of
    them (FR-SUN-08). Through the canvas's own ``dropEvent``, as the user drops them."""
    from PyQt6.QtCore import QMimeData, QPointF, Qt
    from PyQt6.QtGui import QDropEvent

    from open_garden_planner.ui.canvas.items.circle_item import CircleItem

    view = window.canvas_view
    ids: list[str] = []
    for index in range(count):
        at = QPointF(300.0 + 150.0 * (index % 10), 300.0 + 200.0 * (index // 10))
        before = {id(item) for item in view.scene().items()}
        mime = QMimeData()
        mime.setText("gallery:TREE:species=apple tree")
        view.dropEvent(QDropEvent(QPointF(view.mapFromScene(at)), Qt.DropAction.CopyAction, mime,
                                  Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        new = [item for item in view.scene().items()
               if isinstance(item, CircleItem) and id(item) not in before]
        assert len(new) == 1, f"the drop made {len(new)} plants"
        new[0].metadata["plant_instance"] = {"planting_date": "2024-04-01",
                                             "current_height_cm": 180.0,
                                             "current_spread_cm": 120.0}
        ids.append(str(new[0].item_id))
    view.scene().note_plan_changed()   # the metadata writes above go round every command
    return ids


#: #1013's ``reload`` arms: how ``BufferGeometry.reload`` reaches the engine.
RELOAD_ARMS = ("real", "skip")


def _arm_reload(arm: str, tally: dict[str, int]) -> None:
    """#1013: wrap ``BufferGeometry.reload`` for the run. ``real`` loads the new buffers
    (the product) and counts how many reloads changed the vertex count; ``skip`` loads
    nothing into Qt (the Python pipeline and the QML season calls run as before, the
    engine sees no new buffer; its vertex counts are compared with the first build's).
    ``tally["bytes"]`` follows the bytes handed to live geometry objects (a destroyed one
    is not subtracted: a regrowth destroys none, a removed item does)."""
    from open_garden_planner.ui.view3d.quick3d import geometry

    if arm not in RELOAD_ARMS:
        raise ValueError(f"reload arm {arm!r} is not one of {RELOAD_ARMS}")
    cls = geometry.BufferGeometry
    original_init, original_reload = cls.__init__, cls.reload

    def held(buffers: Any) -> int:
        return len(buffers.vertex_data) + len(buffers.index_data)

    def init(self: Any, buffers: Any, parent: Any = None) -> None:
        original_init(self, buffers, parent)
        self._measure_bytes = held(buffers)
        tally["bytes"] += self._measure_bytes

    def reload(self: Any, buffers: Any) -> None:
        tally["reloads"] += 1
        if buffers.vertex_count != self.vertex_count:
            tally["resized"] += 1
        if arm == "skip":
            tally["skipped"] += 1
            return
        tally["bytes"] += held(buffers) - getattr(self, "_measure_bytes", 0)
        self._measure_bytes = held(buffers)
        original_reload(self, buffers)

    cls.__init__ = init  # type: ignore[method-assign]
    cls.reload = reload  # type: ignore[method-assign]


def _tally_destroyed(destroyed: dict[str, int]) -> None:
    """#1013: which part sets a ``replace_geometry`` that DESTROYED Models went between -
    ``"old names -> new names"`` per regrowth that left an old Model unused."""
    from open_garden_planner.ui.view3d.quick3d.adapter import Quick3DSink

    original = Quick3DSink.replace_geometry

    def replace_geometry(self: Any, item_id: str, parts: Any) -> None:
        before = self.models_destroyed
        old = sorted(f"{part.name}/{part.material_kind}" for part, _handle
                     in self._items[item_id].handles)
        original(self, item_id, parts)
        if self.models_destroyed > before:
            new = sorted(f"{part.name}/{part.material_kind}" for part, _handle
                         in self._items[item_id].handles)
            key = f"{','.join(old)} -> {','.join(new)}"
            destroyed[key] = destroyed.get(key, 0) + self.models_destroyed - before

    Quick3DSink.replace_geometry = replace_geometry  # type: ignore[method-assign]
    original_remove = Quick3DSink.remove

    def remove(self: Any, item_id: str) -> None:
        names = sorted(f"{part.name}/{part.material_kind}" for part, _handle
                       in self._items[item_id].handles)
        if names:
            key = f"removed: {','.join(names)}"
            destroyed[key] = destroyed.get(key, 0) + len(names)
        original_remove(self, item_id)

    Quick3DSink.remove = remove  # type: ignore[method-assign]


def _python_heap() -> dict[str, Any]:
    """What Python itself holds: pymalloc blocks, gc-tracked objects, and the traced
    bytes when ``tracemalloc`` runs (#1013)."""
    import tracemalloc

    gc.collect()
    found: dict[str, Any] = {"blocks": sys.getallocatedblocks(), "objects": len(gc.get_objects())}
    if tracemalloc.is_tracing():
        found["traced_mb"] = round(tracemalloc.get_traced_memory()[0] / 2**20, 2)
        found["tracemalloc_own_mb"] = round(tracemalloc.get_tracemalloc_memory() / 2**20, 2)
    return found


def _caches(workspace: Any) -> dict[str, Any]:
    """The sizes of the pipeline's bounded caches (#1013: do they fill during a hold?)."""
    import functools

    from open_garden_planner.core.scene3d import sync as scene_sync
    from open_garden_planner.core.scene3d.builders import plants
    from open_garden_planner.ui.view3d import snapshot

    found: dict[str, Any] = {}
    for module in (plants, snapshot, scene_sync):
        for name, value in vars(module).items():
            if isinstance(value, functools._lru_cache_wrapper):
                found[f"{module.__name__.rsplit('.', 1)[-1]}.{name}"] = value.cache_info().currsize
    worker = getattr(workspace, "_forge_worker", None)
    cache = getattr(worker, "_cache", None)
    if cache is not None:
        found["forge_entries"] = len(cache)
        found["forge_mb"] = round(cache.current_bytes / 2**20, 2)
    return found


def _kb_per_step(points: list[tuple[int, float]]) -> float | None:
    """Theil-Sen slope of committed memory against date steps, in kB per step."""
    slopes = [(points[j][1] - points[i][1]) / (points[j][0] - points[i][0])
              for i in range(len(points)) for j in range(i + 1, len(points))
              if points[j][0] > points[i][0]]
    return round(statistics.median(slopes) * 1024.0, 2) if slopes else None


def scenario_date_playback(window: Any, args: dict[str, Any]) -> Iterator[Any]:
    """#531 — ``seconds`` of a held date key, a step every ``step_ms``; ``interval_ms``
    replaces the controller's ``DATE_REGROW_MIN_MS`` for the run (0 = the behaviour
    before L1.9: a regrowth on every step). ``start`` (ISO date) is the first day;
    ``plants=0`` plays the plan as it is (#531: run with a bundled example as the plan).

    #1013's arms (ADR-069 addendum 4): ``reload`` (``RELOAD_ARMS``) chooses what a
    regrowth hands the engine; ``trace`` (frames) runs ``tracemalloc`` over the hold and
    reports its top differences; ``quality`` holds the look at one preset (the default
    ``auto`` may step a preset up during the hold, which allocates render targets once);
    ``prewarm_s`` steps the date that long BEFORE the measured hold, so the bounded caches
    a growing plant fills (the forge cache, the outline memories) have filled further when
    it starts; ``window`` (``"YYYY-MM-DD:YYYY-MM-DD"``) makes the date bounce between two
    days instead of running on, so every cycle shows the same plants again (the trees grow
    with the date: a date running on is new content every day), and a reading is taken
    each time the date is back at the window's first day (``cycles``; ``mb_per_cycle`` is
    their Theil-Sen slope; the reading waits for the view to be idle, so a cycle is a short
    pause in the hold). Run the gate with ``plan=None`` to
    leave out the bench plan, whose 61 plants are planted on 2026-04-15."""
    import tracemalloc

    from open_garden_planner.ui.view3d import sync_controller

    if "interval_ms" in args:
        sync_controller.DATE_REGROW_MIN_MS = int(args["interval_ms"])  # type: ignore[misc]
    reload_arm = str(args.get("reload", "real"))
    tally = {"reloads": 0, "resized": 0, "skipped": 0, "bytes": 0}
    _arm_reload(reload_arm, tally)
    destroyed: dict[str, int] = {}
    _tally_destroyed(destroyed)
    trace_frames = int(args.get("trace", 0))
    hook._enter(window, str(args.get("mode", "split")))
    yield hook._running(window)
    yield hook._settled(window)
    ids = set(_add_dated_plants(window, int(args.get("plants", 20))))
    workspace = window._workspace
    controller = workspace.controller
    clock = window._sim_clock
    first = date.fromisoformat(str(args.get("start", "2025-01-01")))
    look = workspace._look
    presets: list[tuple[float, str]] = []   # (seconds into the measured hold, preset)
    if "quality" in args:
        look.set_quality(str(args["quality"]))
    bounce = None
    if "window" in args:
        low, _, high = str(args["window"]).partition(":")
        bounce = (date.fromisoformat(low), date.fromisoformat(high))
        first = bounce[0]
    clock.set_date(first)
    yield hook._settled(window)
    yield 3000                                  # warm: the first regrowths, the sky, a release
    step_ms = int(args.get("step_ms", 33))
    walk = {"day": first, "ahead": True}

    def next_day() -> date:
        """The next date of the hold: on and on, or bouncing inside ``window``."""
        day, ahead = walk["day"], walk["ahead"]
        if bounce is not None and (day >= bounce[1] if ahead else day <= bounce[0]):
            ahead = not ahead
        day = day + timedelta(days=1 if ahead else -1)
        walk.update(day=day, ahead=ahead)
        return day

    prewarm_s = float(args.get("prewarm_s", 0))
    warmed = time.perf_counter()
    while time.perf_counter() - warmed < prewarm_s:
        clock.set_date(next_day())
        measure._pump(step_ms)
    if prewarm_s:
        yield hook._settled(window)
        yield 2000
    preset_start = look.preset
    hold_from = walk["day"]   # the date before the measured hold's first step
    regrown: list[int] = []

    def count(report: Any) -> None:
        regrown.append(len(ids.intersection(report.changes.geometry)))

    controller.applied.connect(count)
    seconds = float(args.get("seconds", 60))
    from open_garden_planner.ui.view3d.quick3d.ground_tiles import TileTexture

    tiles_before = getattr(TileTexture, "uploads", 0)
    if trace_frames:
        tracemalloc.start(trace_frames)
    caches_start = _caches(workspace)
    heap_start = _python_heap()
    trace_start = tracemalloc.take_snapshot() if trace_frames else None
    tally.update(reloads=0, resized=0, skipped=0)
    destroyed.clear()
    skies_before = workspace.host.sky_builds
    sink = controller.sync.sink
    destroyed_before = getattr(sink, "models_destroyed", 0)
    retired_before = getattr(sink, "items_retired", 0)
    start = _memory()
    curve: list[float] = []
    gpu_curve: list[float | None] = []
    per_step: list[tuple[int, float]] = []   # #1013: (steps, committed MB) about every second
    cycles: list[dict[str, Any]] = []        # a reading each time the date is back at the start
    started = time.perf_counter()

    def preset_moved(preset: str) -> None:
        presets.append((round(time.perf_counter() - started, 1), preset))

    look.preset_changed.connect(preset_moved)
    next_sample = started + 5.0
    next_point = started + 1.0
    steps = 0
    while time.perf_counter() - started < seconds:
        day = next_day()
        clock.set_date(day)
        steps += 1
        measure._pump(step_ms)
        if bounce is not None and day == bounce[0]:
            measure._pump_until(lambda: controller.idle, 5.0)
            reading = _memory()
            cycles.append({"steps": steps, "private_mb": reading["private_mb"],
                           "gpu_mb": reading["gpu_dedicated_mb"],
                           "buffer_mb": round(tally["bytes"] / 2**20, 2),
                           "forge_mb": _caches(workspace).get("forge_mb")})
        if time.perf_counter() >= next_point:
            next_point += 1.0
            per_step.append((steps, measure.private_mb()))
        if time.perf_counter() >= next_sample:
            next_sample += 5.0
            curve.append(round(measure.private_mb(), 2))
            reading = measure.gpu_dedicated_mb()
            gpu_curve.append(reading.get("process_dedicated_mb") if reading.get("available")
                             else None)
    held_s = time.perf_counter() - started
    look.preset_changed.disconnect(preset_moved)
    yield hook._settled(window)
    yield 2000
    controller.applied.disconnect(count)
    end = _memory()
    heap_end = _python_heap()
    top: list[dict[str, Any]] = []
    if trace_start is not None:
        diff = tracemalloc.take_snapshot().compare_to(trace_start, "lineno")
        top = [{"where": str(stat.traceback[0]), "kb": round(stat.size_diff / 1024, 1),
                "count": stat.count_diff} for stat in diff[:15]]
        tracemalloc.stop()
    growth = end["private_mb"] - start["private_mb"]
    half = curve[len(curve) // 2:]
    gpu_values = [value for value in gpu_curve if value is not None]
    step("date_playback", interval_ms=sync_controller.DATE_REGROW_MIN_MS, plants=len(ids),
         # #1013: the arm, and the growth split into Python and the rest
         reload=reload_arm, sky_builds=workspace.host.sky_builds - skies_before,
         quality=look.quality, preset_start=preset_start, preset_changes=presets,
         prewarm_s=prewarm_s, hold_from=str(hold_from),
         window=args.get("window"), cycles=cycles,
         # the bounce's verdict: committed MB per cycle (Theil-Sen over the cycle readings)
         mb_per_cycle=round(measure.theil_sen([c["private_mb"] for c in cycles]), 2)
         if len(cycles) > 2 else None,
         buffer_mb=round(tally["bytes"] / 2**20, 2),
         destroyed_by=sorted(destroyed.items(), key=lambda kv: -kv[1])[:8],
         destroyed_in_hold=getattr(sink, "models_destroyed", 0) - destroyed_before,
         retired_in_hold=getattr(sink, "items_retired", 0) - retired_before,
         trace=trace_frames, reloads=tally["reloads"], reloads_resized=tally["resized"],
         reloads_skipped=tally["skipped"],
         mb_per_step=round(growth / steps, 4) if steps else None,
         # the per-step Theil-Sen slope of the hold's second half (kB per step): a
         # filling cache flattens here, a leak does not
         kb_per_step_second_half=_kb_per_step(per_step[len(per_step) // 2:]),
         kb_per_step=_kb_per_step(per_step),
         points=[(taken, round(mb, 1)) for taken, mb in per_step],
         python_start=heap_start, python_end=heap_end, trace_top=top,
         caches_start=caches_start, caches_end=_caches(workspace),
         steps=steps, held_s=round(held_s, 2),
         regrowth_passes=sum(1 for value in regrown if value),
         models_regrown=sum(regrown), deferrals=controller.date_deferrals,
         light_passes=controller.light_count, start=start, end=end,
         growth_mb=round(end["private_mb"] - start["private_mb"], 1),
         curve_mb=curve, gpu_curve_mb=gpu_curve,
         slope_mb_per_min=round(measure.theil_sen(curve) * 12.0, 2) if len(curve) > 2 else None,
         slope_second_half_mb_per_min=round(measure.theil_sen(half) * 12.0, 2)
         if len(half) > 2 else None,
         gpu_slope_mb_per_min=round(measure.theil_sen(gpu_values) * 12.0, 2)
         if len(gpu_values) > 2 else None,
         cache_releases=getattr(workspace.host, "cache_releases", None),
         # #531: ground tiles uploaded (each one a new Model and texture) and the passes
         # that kept the lawns' colour of an earlier date
         tile_uploads=getattr(TileTexture, "uploads", 0) - tiles_before,
         season_deferrals=getattr(controller, "season_deferrals", None),
         # #531: how the regrowths reached the engine (None: a sink that does not count)
         models_reused=getattr(controller.sync.sink, "models_reused", None),
         models_destroyed=getattr(controller.sync.sink, "models_destroyed", None),
         items_retired=getattr(controller.sync.sink, "items_retired", None),
         shown_date=str(controller._pass_date), clock_date=str(clock.plan_date))
    yield 100


SCENARIOS = {
    "budget": scenario_budget,
    "date_playback": scenario_date_playback,
}
