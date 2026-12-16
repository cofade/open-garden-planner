"""Integration evidence for #1230: the real ForgeWorker.update_camera route.

No GPU is needed: a RecordingSink stands in for the engine scene, and the
production ForgeWorker moves one plant through both automatic LOD reaches and
back. The resulting sweep has the same schema the live driver writes and is
validated by the same fail-closed checks (stuck LOD0, missing plant, date).
"""

from __future__ import annotations

import datetime

import pytest
from scripts import forge_control as fc

from open_garden_planner.core.plant_forge import (
    LOD_HOLD_BAND,
    ForgeCache,
    lod_reaches,
    resolved_plant_height_cm,
)
from open_garden_planner.core.scene3d import (
    Material,
    Params,
    Record,
    RecordingSink,
    Transform,
)
from open_garden_planner.ui.view3d.forge_worker import ForgeWorker

DAY = datetime.date(2026, 6, 21)
HEIGHT_CM, RADIUS_CM = 420.0, 180.0


class _CountingSink(RecordingSink):
    """A RecordingSink that counts geometry replacements (visible mesh swaps)."""

    def __init__(self) -> None:
        super().__init__()
        self.replacements = 0

    def replace_geometry(self, item_id: str, parts: object) -> object:
        self.replacements += 1
        return super().replace_geometry(item_id, parts)


def _tree_record() -> Record:
    radius = RADIUS_CM
    return Record(
        item_id="tree",
        kind="TREE",
        name="Oak",
        shape="circle",
        footprints=(((-radius, -radius), (radius, -radius),
                     (radius, radius), (-radius, radius)),),
        height_cm=HEIGHT_CM,
        transform=Transform(east_cm=0.0, north_cm=0.0),
        material=Material("plant"),
        params=Params({
            "seed": 303,
            "radius_cm": radius,
            "sprite_species": "oak",
        }),
    )


def _sweep_once(worker: ForgeWorker, sink: _CountingSink, record: Record,
                steps_each_way: int = 10) -> dict[str, object]:
    height = float(resolved_plant_height_cm(record) or HEIGHT_CM)
    reach0, reach1 = lod_reaches(height)
    start = 0.5 * reach0
    end = reach1 * (1.0 + LOD_HOLD_BAND) * 1.03
    step_cm = (end - start) / steps_each_way
    target_z = float(record.transform.base_cm) + 0.5 * height
    distances: list[tuple[str, float]] = [("start", start)]
    distances += [("out", start + k * step_cm) for k in range(1, steps_each_way + 1)]
    distances += [("back", end - k * step_cm) for k in range(1, steps_each_way + 1)]
    rows: list[dict[str, object]] = []
    swaps: list[int] = []
    previous_lod: int | None = None
    previous_replacements = sink.replacements
    for frame, (phase, distance) in enumerate(distances):
        eye = (distance, 0.0, target_z)
        forward = (-1.0, 0.0, 0.0)
        worker.update_camera(eye, camera_forward=forward)
        worker.drain()
        lod = int(worker._applied_state[record.item_id][1])
        if previous_lod is not None and lod != previous_lod:
            swaps.append(frame)
        if sink.replacements != previous_replacements:
            if frame not in swaps:
                swaps.append(frame)
            previous_replacements = sink.replacements
        previous_lod = lod
        rows.append({
            "frame": frame,
            "phase": phase,
            "distance_cm": round(distance, 3),
            "target_lod": lod,
            "applied_levels": {record.item_id: lod},
            "uploads": sink.replacements,
            "swap": frame in swaps,
        })
    return {
        "plant_ids": [record.item_id],
        "target_id": record.item_id,
        "date": DAY.isoformat(),
        "build_date": DAY.isoformat(),
        "steps": rows,
        "swap_frames": swaps,
        "levels_seen": sorted({int(row["target_lod"]) for row in rows}),
        "lod0_reach_cm": reach0,
        "lod1_reach_cm": reach1,
        "start_distance_cm": start,
        "end_distance_cm": end,
    }


def test_update_camera_crosses_both_reaches_and_returns_with_stable_repeat() -> None:
    record = _tree_record()
    sink = _CountingSink()
    sink.begin()
    sink.add(record.item_id, (), record.transform, record.material)
    sink.commit()
    worker = ForgeWorker(sink, cache=ForgeCache(max_entries=16))
    try:
        first_lod0, first_lod1 = lod_reaches(HEIGHT_CM)
        start_eye = (0.5 * first_lod0, 0.0, 0.5 * HEIGHT_CM)
        worker.submit_snapshot([record], camera_pos=start_eye, plan_date=DAY)
        worker.drain()
        assert worker._applied_state[record.item_id][1] == 0
        assert worker._applied_state[record.item_id][2] is None

        first = _sweep_once(worker, sink, record)
        fc.validate_live_sweep(first, expected_ids=["tree"], expected_date=DAY)
        assert first["levels_seen"] == [0, 1, 2]
        assert first["steps"][0]["target_lod"] == 0
        assert first["steps"][-1]["target_lod"] == 0
        assert first["swap_frames"], "the real worker must have swapped geometry"
        # Both reaches were crossed outward and inward.
        assert any(step["phase"] == "out" and step["target_lod"] == 1
                   for step in first["steps"])
        assert any(step["phase"] == "out" and step["target_lod"] == 2
                   for step in first["steps"])
        assert any(step["phase"] == "back" and step["target_lod"] == 1
                   for step in first["steps"])

        # Identical input repeated: the applied levels and swap frames are stable.
        second = _sweep_once(worker, sink, record)
        assert [s["target_lod"] for s in second["steps"]] == [
            s["target_lod"] for s in first["steps"]
        ]
        assert second["swap_frames"] == first["swap_frames"]

        # Fail closed: stuck at LOD0, missing plant, mismatched date.
        stuck = dict(first)
        stuck["steps"] = [
            {**step, "target_lod": 0, "applied_levels": {"tree": 0}}
            for step in first["steps"]
        ]
        with pytest.raises(ValueError, match="stuck at LOD0"):
            fc.validate_live_sweep(stuck, expected_ids=["tree"], expected_date=DAY)

        missing = dict(first)
        missing["plant_ids"] = []
        with pytest.raises(ValueError, match="missing plant"):
            fc.validate_live_sweep(missing, expected_ids=["tree"], expected_date=DAY)

        missing_step = dict(first)
        missing_step["steps"] = [
            {**step, "applied_levels": {}} for step in first["steps"]
        ]
        with pytest.raises(ValueError, match="missing plant"):
            fc.validate_live_sweep(missing_step, expected_ids=["tree"], expected_date=DAY)

        wrong_date = dict(first)
        wrong_date["date"] = "2026-12-21"
        with pytest.raises(ValueError, match="mismatched date"):
            fc.validate_live_sweep(wrong_date, expected_ids=["tree"], expected_date=DAY)
    finally:
        worker.shutdown()
