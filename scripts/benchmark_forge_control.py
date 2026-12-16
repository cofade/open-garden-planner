"""Paired base/candidate benchmark runner for the #1230/#1229 Plant Forge controls.

Runs the live ``ForgeWorker.update_camera`` sweep driver (and its cold creation,
warm lookup, edit and presentation timings) once as a warm-up pair, then at least
five strictly alternating base/candidate pairs on the same adapter and resolution:

    B C B C B C ...  (warm-up pair, then pairs 1..N)

Each arm is a separate process importing the selected tree's product code
(``OGP_FORGE_CONTROL_TREE``) while the driver and plan files come from this
checkout. Full per-run output (``result.json``, steps, frames) stays under
``--out`` outside the checkout; the compact versioned summary and the #1229 cost
table are written to the paths asked for (for example in ``quality/forge-control``).

Reproduce (from the repository root, output outside the checkout):

    venv/Scripts/python.exe scripts/benchmark_forge_control.py \
        --out "$env:TEMP/forge-benchmark" \
        --summary quality/forge-control/summary-v1.json \
        --cost-table-md quality/forge-control/cost-table-v1.md \
        --base-tree <clean base worktree> --candidate-tree <candidate worktree> \
        --pairs 5 --size 960x540 --preset high
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import forge_control  # noqa: E402

DRIVER = REPO / "tests" / "integration" / "view3d_forge_live_driver.py"
RATIO_METRICS: tuple[str, ...] = (
    "creation_cold_p50_ms",
    "creation_cold_p90_ms",
    "lookup_warm_median_ms",
    "edit_p95_ms",
    "presentation_p50_ms",
    "presentation_p95_ms",
    "peak_resident_mesh_bytes",
    "peak_plant_mesh_bytes",
    "swap_count",
    "uploads_delta",
)


def _stats(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"median": None, "min": None, "max": None, "samples": 0}
    return {
        "median": round(statistics.median(values), 4),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
        "samples": len(values),
    }


def _pooled_presentation_values(result: dict[str, Any]) -> list[float]:
    values: list[float] = []
    for sweep in result.get("sweeps", []):
        for step in sweep.get("steps", []):
            if sweep.get("presentation_mode") == "readback":
                value = step.get("readback_ms")
                if value is not None:
                    values.append(float(value))
            else:
                values.extend(float(v) for v in step.get("frame_gaps_ms", []))
    return values


def metrics_from_result(result: dict[str, Any]) -> dict[str, Any]:
    timings = result["timings"]
    sweeps = result.get("sweeps", [])
    presentation = _pooled_presentation_values(result)
    ordered = sorted(presentation)
    p95 = ordered[int(0.95 * (len(ordered) - 1))] if ordered else None
    return {
        "creation_cold_p50_ms": timings["creation_cold_ms"]["median"],
        "creation_cold_p90_ms": timings["creation_cold_ms"]["p90"],
        "lookup_warm_median_ms": timings["lookup_warm_ms"]["median"],
        "edit_p95_ms": timings["edit_ms"]["p95"],
        "presentation_p50_ms": round(statistics.median(ordered), 4) if ordered else None,
        "presentation_p95_ms": round(p95, 4) if p95 is not None else None,
        "presentation_mode": sorted({str(sweep.get("presentation_mode")) for sweep in sweeps}),
        "peak_resident_mesh_bytes": max(
            (int(s["peak_scene_mesh_bytes"]) for s in sweeps), default=0
        ),
        "peak_plant_mesh_bytes": max(
            (int(s["peak_plant_mesh_bytes"]) for s in sweeps), default=0
        ),
        "swap_count": sum(len(s.get("swap_frames", [])) for s in sweeps),
        "uploads_delta": sum(int(s.get("uploads_delta", 0)) for s in sweeps),
        "sweep_count": len(sweeps),
        "presentation_samples": len(presentation),
        "edit_samples": timings["edit_ms"]["samples"],
    }


def compact_sweep(sweep: dict[str, Any]) -> dict[str, Any]:
    return {
        "scene": sweep["scene"],
        "view": sweep["view"],
        "target_id": sweep["target_id"],
        "target_height_cm": sweep["target_height_cm"],
        "lod0_reach_cm": sweep["lod0_reach_cm"],
        "lod1_reach_cm": sweep["lod1_reach_cm"],
        "lod_policy_label": sweep.get("lod_policy_label"),
        "start_distance_cm": sweep["start_distance_cm"],
        "end_distance_cm": sweep["end_distance_cm"],
        "speed_cm_per_step": sweep["speed_cm_per_step"],
        "steps_each_way": sweep["steps_each_way"],
        "levels_seen": sweep["levels_seen"],
        "initial_target_lod": sweep["initial_target_lod"],
        "final_target_lod": sweep["final_target_lod"],
        "swap_frames": sweep["swap_frames"],
        "swap_count": len(sweep.get("swaps", [])),
        "uploads_delta": sweep["uploads_delta"],
        "peak_plant_mesh_bytes": sweep["peak_plant_mesh_bytes"],
        "peak_scene_mesh_bytes": sweep["peak_scene_mesh_bytes"],
        "presentation_mode": sweep["presentation_mode"],
        "visible_frame_gap_reason": sweep.get("visible_frame_gap_reason"),
        "presented_frames": sweep["presented_frames"],
        "steps_without_presented_frame": sweep["steps_without_presented_frame"],
        "edit_ms": sweep["edit_ms"],
        "presentation_timing_ms": sweep["presentation_timing_ms"],
        "visible_frame_gaps_ms": sweep.get("visible_frame_gaps_ms"),
        "readback_ms": sweep.get("readback_ms"),
        "ao": sweep.get("ao"),
        "ao_bias_cm": sweep.get("ao_bias_cm"),
        "wind_running": sweep.get("wind_running"),
        "wind_strength": sweep.get("wind_strength"),
        "sun": sweep.get("sun"),
        "preset": sweep.get("preset"),
        "size": sweep.get("size"),
        "date": sweep.get("date"),
        "build_date": sweep.get("build_date"),
        "end_frame_file": sweep.get("end_frame_file"),
    }


def _run_driver(
    arm: str,
    tree: Path,
    out_dir: Path,
    *,
    scenes: list[str],
    views: list[str],
    size: str,
    preset: str,
    steps_each_way: int,
    timeout_s: float,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["OGP_FORGE_CONTROL_TREE"] = str(tree.resolve())
    command = [
        sys.executable,
        str(DRIVER),
        "--out",
        str(out_dir),
        "--scenes",
        ",".join(scenes),
        "--views",
        ",".join(views),
        "--size",
        size,
        "--preset",
        preset,
        "--steps-each-way",
        str(steps_each_way),
    ]
    started = time.perf_counter()
    proc = subprocess.run(
        command,
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        check=False,
    )
    elapsed = (time.perf_counter() - started) * 1000.0
    (out_dir / "driver.stdout.txt").write_text(proc.stdout, encoding="utf-8")
    (out_dir / "driver.stderr.txt").write_text(proc.stderr, encoding="utf-8")
    result_file = out_dir / "result.json"
    if not result_file.is_file():
        raise RuntimeError(
            f"{arm}: driver produced no result.json (rc={proc.returncode}); "
            f"stderr tail: {proc.stderr[-1500:]}"
        )
    result = json.loads(result_file.read_text(encoding="utf-8"))
    if proc.returncode != 0 or result.get("status") != "ok":
        raise RuntimeError(
            f"{arm}: driver failed (rc={proc.returncode}, status={result.get('status')}): "
            f"{result.get('error', '')}\n{str(result.get('traceback', ''))[-1500:]}"
        )
    result["_driver_elapsed_ms"] = round(elapsed, 2)
    result["_arm"] = arm
    result["_tree"] = str(tree.resolve())
    return result


def _ratio_summary(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"values": [], "median": None, "min": None, "max": None}
    return {
        "values": [round(v, 4) for v in values],
        "median": round(statistics.median(values), 4),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
    }


def _pair_ratios(base_metrics: list[dict[str, Any]],
                 candidate_metrics: list[dict[str, Any]]) -> dict[str, Any]:
    ratios: dict[str, Any] = {}
    for metric in RATIO_METRICS:
        values: list[float] = []
        for base_row, candidate_row in zip(base_metrics, candidate_metrics, strict=True):
            base_value = base_row.get(metric)
            candidate_value = candidate_row.get(metric)
            if base_value is None or candidate_value is None:
                continue
            base_float = float(base_value)
            if base_float == 0.0:
                continue
            values.append(float(candidate_value) / base_float)
        ratios[metric] = _ratio_summary(values)
    return ratios


def _hardware_label(hardware: dict[str, Any]) -> str:
    adapters = hardware.get("adapter_names") or []
    gpu = str(adapters[0]) if adapters else "unknown adapter"
    return f"{hardware.get('processor', 'unknown CPU')} / {gpu}"


def _measured_cost_row(summary: dict[str, Any], candidate_metrics: dict[str, Any],
                       base_metrics: dict[str, Any]) -> dict[str, Any]:
    hardware = summary["hardware"]
    sweeps = summary["sweeps"]["candidate"]
    first = sweeps[0] if sweeps else {}
    modes = sorted({str(s.get("presentation_mode")) for s in sweeps})
    note_parts = ["paired with base/candidate ratios in paired_benchmark"]
    if "readback" in modes:
        note_parts.append(
            "presentation timing is finished readback (display asleep: no visible frame gaps)"
        )
    else:
        note_parts.append("presentation timing is visible frame gaps")
    note_parts.append(
        f"base cold p50/p90 {base_metrics.get('creation_cold_p50_ms')}/"
        f"{base_metrics.get('creation_cold_p90_ms')} ms"
    )
    return forge_control.measured_cost_row(
        hardware=_hardware_label(hardware),
        driver=f"{hardware.get('graphics_api', 'unknown API')} / Qt {hardware.get('qt', '?')}",
        size=f"{summary['protocol']['size'][0]}x{summary['protocol']['size'][1]}",
        wind=f"running (strength {first.get('wind_strength')})",
        ao=f"on (bias {first.get('ao_bias_cm')} cm)",
        cold_creation_p50_ms=float(candidate_metrics["creation_cold_p50_ms"]),
        cold_creation_p90_ms=float(candidate_metrics["creation_cold_p90_ms"]),
        warm_lookup_median_ms=float(candidate_metrics["lookup_warm_median_ms"]),
        edit_p95_ms=float(candidate_metrics["edit_p95_ms"]),
        presentation_gap_p50_ms=float(candidate_metrics["presentation_p50_ms"]),
        presentation_gap_p95_ms=float(candidate_metrics["presentation_p95_ms"]),
        peak_resident_mesh_bytes=int(candidate_metrics["peak_resident_mesh_bytes"]),
        swap_count=int(candidate_metrics["swap_count"]),
        note="; ".join(note_parts),
    )


def _cost_table_rows(summary: dict[str, Any], candidate_metrics: dict[str, Any],
                     base_metrics: dict[str, Any]) -> list[dict[str, Any]]:
    measured = _measured_cost_row(summary, candidate_metrics, base_metrics)
    rows = [measured]
    for label, note in (
        (
            "low-power laptop / integrated GPU (untested)",
            "unknown hardware: not available for this run; #1229 requires measurement on real low-power hardware",
        ),
        (
            "software adapter WARP/llvmpipe (untested)",
            "unknown hardware: compatibility adapter not measured for the live sweep",
        ),
        (
            "other hardware/driver (untested)",
            "unknown hardware: not measured on this machine",
        ),
    ):
        rows.append(
            forge_control.untested_cost_row(
                label,
                driver="unknown",
                size="untested",
                wind="unknown",
                ao="unknown",
                note=note,
            )
        )
    return rows


def _format_cell(value: Any) -> str:
    if value is None:
        return "untested" if False else "—"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value).replace("|", "\\|").replace("\n", " ")


def _cost_table_markdown(rows: list[dict[str, Any]], columns: tuple[str, ...]) -> str:
    lines = [
        "# Plant Forge control cost table (#1229, control #1230)",
        "",
        "Measured row from the paired benchmark summary; unknown hardware rows are explicitly `untested`.",
        "",
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    for row in rows:
        cells = []
        for column in columns:
            value = row.get(column)
            if row.get("status") == "untested":
                cells.append("untested" if value is None else str(value))
            else:
                cells.append(_format_cell(value))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def _check_outside_checkout(path: Path, label: str) -> None:
    if path.resolve().is_relative_to(REPO.resolve()):
        raise ValueError(f"{label} must be outside the checkout ({REPO}); got {path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, required=True,
                        help="full output directory, outside the checkout")
    parser.add_argument("--summary", type=Path, required=True,
                        help="versioned numeric summary JSON path")
    parser.add_argument("--cost-table-md", type=Path, default=None,
                        help="optional Markdown export of the #1229 cost table")
    parser.add_argument("--base-tree", type=Path, default=REPO)
    parser.add_argument("--candidate-tree", type=Path, default=REPO)
    parser.add_argument("--shape-json", type=Path, default=None,
                        help="optional measure_plant_forge_shape.py output to embed")
    parser.add_argument("--recipe-cost-json", type=Path, default=None,
                        help="optional measure_plant_forge.py output to embed")
    parser.add_argument("--shots-json", type=Path, default=None,
                        help="optional render_plant_forge_shots results.json to embed")
    parser.add_argument("--pairs", type=int, default=5)
    parser.add_argument("--warmup-pairs", type=int, default=1)
    parser.add_argument("--scenes", default="family_garden,bench_small,grove")
    parser.add_argument("--views", default="normal,backlit")
    parser.add_argument("--size", default="960x540")
    parser.add_argument("--preset", default="high")
    parser.add_argument("--steps-each-way", type=int, default=16)
    parser.add_argument("--timeout-s", type=float, default=900.0)
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        _check_outside_checkout(args.out, "--out")
        if args.pairs < 5:
            raise ValueError("--pairs must be at least 5 for the #1229 paired protocol")
        if args.warmup_pairs < 0:
            raise ValueError("--warmup-pairs must be >= 0")
        for tree in (args.base_tree, args.candidate_tree):
            if not (tree / "src" / "open_garden_planner").is_dir():
                raise ValueError(f"not a checkout tree: {tree}")
        scenes = [s.strip() for s in args.scenes.split(",") if s.strip()]
        views = [v.strip() for v in args.views.split(",") if v.strip()]
        if not scenes or not views:
            raise ValueError("--scenes and --views must not be empty")
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    trees = {"base": args.base_tree.resolve(), "candidate": args.candidate_tree.resolve()}
    run_records: list[dict[str, Any]] = []
    warmup_dirs: list[str] = []

    def run(arm: str, kind: str, index: int) -> dict[str, Any]:
        run_dir = out / f"{kind}-{index:02d}-{arm}"
        result = _run_driver(
            arm,
            trees[arm],
            run_dir,
            scenes=scenes,
            views=views,
            size=args.size,
            preset=args.preset,
            steps_each_way=args.steps_each_way,
            timeout_s=args.timeout_s,
        )
        return {"arm": arm, "kind": kind, "index": index,
                "run_dir": str(run_dir), "result": result}

    for index in range(args.warmup_pairs):
        for arm in ("base", "candidate"):
            record = run(arm, "warmup", index)
            warmup_dirs.append(record["run_dir"])
            run_records.append(record)

    pair_records: list[dict[str, Any]] = []
    for index in range(args.pairs):
        pair: dict[str, Any] = {"pair": index + 1, "arms": {}}
        for arm in ("base", "candidate"):
            record = run(arm, "pair", index)
            pair_records.append(record)
            pair["arms"][arm] = record

    measured = list(pair_records)
    base_results = [r["result"] for r in measured if r["arm"] == "base"]
    candidate_results = [r["result"] for r in measured if r["arm"] == "candidate"]
    base_metrics = [metrics_from_result(r) for r in base_results]
    candidate_metrics = [metrics_from_result(r) for r in candidate_results]
    arm_summary: dict[str, Any] = {}
    for arm, metrics_list in (("base", base_metrics), ("candidate", candidate_metrics)):
        arm_summary[arm] = {
            metric: _stats([
                float(m[metric]) for m in metrics_list if m.get(metric) is not None
            ])
            for metric in RATIO_METRICS
        }
    ratios = _pair_ratios(base_metrics, candidate_metrics)
    candidate_median = {
        metric: arm_summary["candidate"][metric]["median"] for metric in RATIO_METRICS
    }
    base_median = {
        metric: arm_summary["base"][metric]["median"] for metric in RATIO_METRICS
    }
    hardware = dict(candidate_results[0].get("hardware", {})) if candidate_results else {}
    sweep_summary = {
        "base": [compact_sweep(s) for s in base_results[0].get("sweeps", [])]
        if base_results else [],
        "candidate": [
            compact_sweep(s) for s in candidate_results[0].get("sweeps", [])
        ] if candidate_results else [],
    }
    summary: dict[str, Any] = {
        "schema_version": 1,
        "control": "plant_forge_controls_#1230_for_#1229",
        "generated_at": datetime.now(UTC).isoformat(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "trees": {"base": str(trees["base"]), "candidate": str(trees["candidate"])},
        "protocol": {
            "warmup_pairs": int(args.warmup_pairs),
            "pairs": int(args.pairs),
            "ordering": "base,candidate alternating per pair after unrecorded warm-up pair",
            "same_adapter": hardware.get("graphics_api"),
            "same_resolution": args.size,
            "preset": args.preset,
            "scenes": scenes,
            "views": views,
            "size": [int(v) for v in args.size.lower().split("x")],
            "steps_each_way": int(args.steps_each_way),
            "driver": str(DRIVER.relative_to(REPO).as_posix()),
            "timing_split": "cold creation; warm lookup; edit (worker update_camera + drain/step); presentation (visible gap or readback when display asleep)",
        },
        "hardware": hardware,
        "warmup_run_dirs": warmup_dirs,
        "pair_run_dirs": [r["run_dir"] for r in pair_records],
        "paired_benchmark": {
            "base_samples": base_metrics,
            "candidate_samples": candidate_metrics,
            "arms": arm_summary,
            "pair_ratios": ratios,
            "base_medians": base_median,
            "candidate_medians": candidate_median,
            "uncertainty": {
                "note": "min..max across the paired samples; pair ratios candidate/base",
                "pair_ratio_ranges": {
                    metric: [ratios[metric]["min"], ratios[metric]["max"]]
                    for metric in RATIO_METRICS
                },
            },
        },
        "sweeps": sweep_summary,
        "reproducible_commands": [
            "venv/Scripts/python.exe scripts/measure_plant_forge.py --out \"$env:TEMP/forge-control.json\"",
            "venv/Scripts/python.exe scripts/measure_plant_forge_shape.py --out \"$env:TEMP/forge-shape.json\"",
            "venv/Scripts/python.exe scripts/render_plant_forge_shots.py --out \"$env:TEMP/forge-shots\" --recipes species/birch,species/oak,species/cherry_tree,species/apple_tree,species/willow,species/japanese_maple --height 420 --radius 180 --seed 303 --size 640x480 --preset high",
            "venv/Scripts/python.exe tests/integration/view3d_forge_live_driver.py --out \"$env:TEMP/forge-live\" --size 960x540 --preset high --steps-each-way 16",
            "venv/Scripts/python.exe scripts/benchmark_forge_control.py --out \"$env:TEMP/forge-benchmark\" --summary quality/forge-control/summary-v1.json --cost-table-md quality/forge-control/cost-table-v1.md --base-tree <base worktree> --candidate-tree <candidate worktree> --shape-json \"$env:TEMP/forge-shape.json\" --recipe-cost-json \"$env:TEMP/forge-control.json\" --shots-json \"$env:TEMP/forge-shots/results.json\" --pairs 5 --size 960x540 --preset high --steps-each-way 16",
        ],
    }
    if args.shape_json is not None:
        shape_data = json.loads(args.shape_json.read_text(encoding="utf-8"))
        summary["shape_baseline"] = {
            "source_file": str(args.shape_json),
            **{
                key: shape_data[key]
                for key in (
                    "recipe_count",
                    "archetype_count",
                    "archetypes",
                    "row_count",
                    "cold_build_ms",
                    "controls",
                    "lods",
                    "baseline_observations",
                    "tree_controls",
                )
                if key in shape_data
            },
        }
    if args.recipe_cost_json is not None:
        cost_data = json.loads(args.recipe_cost_json.read_text(encoding="utf-8"))
        summary["recipe_cost_420x180_seed303_lod0"] = {
            "source_file": str(args.recipe_cost_json),
            "summary": cost_data.get("summary"),
            "recipes": len(cost_data.get("recipes", [])),
        }
    if args.shots_json is not None:
        shots_data = json.loads(args.shots_json.read_text(encoding="utf-8"))
        compact_shots = []
        for row in shots_data.get("results", []):
            compact_shots.append(
                {
                    key: row.get(key)
                    for key in (
                        "recipe",
                        "item_id",
                        "archetype",
                        "view",
                        "height_cm",
                        "radius_cm",
                        "seed",
                        "date",
                        "build_date",
                        "time_utc",
                        "sun",
                        "preset",
                        "size",
                        "actual_lod",
                        "lod_policy",
                        "forged_plants",
                        "known_plant_count",
                        "camera_digest",
                        "background_digest",
                        "mask",
                        "crop_box",
                        "colour_file",
                        "silhouette_file",
                        "crop_file",
                        "crop_silhouette_file",
                        "graphics_api",
                        "adapter",
                        "label",
                    )
                }
            )
        summary["shot_set"] = {
            "source_file": str(args.shots_json),
            "schema_version": shots_data.get("schema_version"),
            "tool": shots_data.get("tool"),
            "config": shots_data.get("config"),
            "cameras": shots_data.get("cameras"),
            "camera_digests": shots_data.get("camera_digests"),
            "background_digests": shots_data.get("background_digests"),
            "requested_result_count": shots_data.get("requested_result_count"),
            "rows": compact_shots,
        }
    summary["live_sweep"] = {
        "note": "candidate arm sweep summaries (full step output in pair run directories outside the checkout)",
        "sweeps": sweep_summary["candidate"],
    }
    cost_rows = _cost_table_rows(summary, candidate_median, base_median)
    readback = "readback" in {
        str(s.get("presentation_mode")) for s in sweep_summary["candidate"]
    }
    if readback:
        cost_rows.append(
            forge_control.untested_cost_row(
                "active display: visible frame gaps (untested)",
                driver=f"{hardware.get('graphics_api', 'unknown')} / Qt {hardware.get('qt', '?')}",
                size=args.size,
                wind="running",
                ao="on",
                note="display asleep during this run; no frames presented; readback timing is labelled in the measured row",
            )
        )
    summary["cost_table_columns"] = list(forge_control.COST_TABLE_COLUMNS)
    summary["cost_table"] = cost_rows
    summary["notes"] = [
        "Control measurements only; no product geometry or board code changed.",
        "Original-build baseline observations recorded for later #1229 series issues to change.",
        "Position digests detect clones within one size/seed/LOD comparison; hashes are never visual acceptance.",
        "Presentation timing is visible frame gaps when frames are presented; when the display is asleep/off the driver labels finished-readback latency instead and marks visible frame gaps untested.",
        (
            "Local display presented no frames during this run; real low-power hardware and active-display visible frame gaps remain untested."
            if readback
            else "The active display presented frames during this run; real low-power hardware and the software adapter remain untested."
        ),
        "Manual owner check still required: open a saved plate and the same plant in the pane, confirm the LOD label, trigger a real LOD swap and repeat identical input.",
    ]

    args.summary.parent.mkdir(parents=True, exist_ok=True)
    args.summary.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    if args.cost_table_md is not None:
        args.cost_table_md.parent.mkdir(parents=True, exist_ok=True)
        args.cost_table_md.write_text(
            _cost_table_markdown(cost_rows, forge_control.COST_TABLE_COLUMNS),
            encoding="utf-8",
        )
    brief = {
        "summary": str(args.summary),
        "pairs": int(args.pairs),
        "warmup_pairs": int(args.warmup_pairs),
        "output": str(out),
        "ratios": {metric: ratios[metric]["median"] for metric in RATIO_METRICS},
    }
    print(json.dumps(brief, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
