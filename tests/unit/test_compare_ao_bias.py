"""The #1012 aoBias comparison script's pure helpers and assembly (no GPU)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image
from scripts import compare_ao_bias as compare


def test_parse_biases_requires_two_distinct_positive_values() -> None:
    assert compare.parse_biases("1.4, 1.0") == ["1.4", "1.0"]
    assert compare.parse_biases("1.4,1.0,1.4") == ["1.4", "1.0"]
    for text in ("", "1.4", "1.4,1.4", "1.4,abc", "1.4,0", "-1,1.0"):
        with pytest.raises(ValueError):
            compare.parse_biases(text)


def test_luma_delta_stats_reports_signed_and_absolute_change() -> None:
    first = np.zeros((2, 2, 3), dtype=np.float64)
    second = np.full((2, 2, 3), 10.0, dtype=np.float64)
    stats = compare.luma_delta_stats(first, second)
    assert stats["mean_abs_luma"] == pytest.approx(10.0, abs=1e-3)
    assert stats["mean_signed_luma"] == pytest.approx(10.0, abs=1e-3)
    assert stats["max_abs_luma"] == pytest.approx(10.0, abs=1e-3)
    assert stats["px_gt_6"] == 4
    with pytest.raises(ValueError):
        compare.luma_delta_stats(first, np.zeros((1, 1, 3)))


def _row(px: float, low: float = 0.0, high: float = 10.0) -> dict[str, Any]:
    return {"depth_m": [low, high], "swim_px": px, "swim_cm": px * 2, "pairs": 400}


def _motion(orbit_view: float, orbit_fitted: float, locked: float, fitted: float) -> dict[str, Any]:
    return {
        "orbit": {"view": [_row(orbit_view), _row(orbit_view + 0.01, 10.0, 20.0)],
                  "fitted": [_row(orbit_fitted), _row(orbit_fitted + 0.01, 10.0, 20.0)]},
        "timelapse": {"view": [_row(locked), _row(locked + 0.01, 10.0, 20.0)],
                      "fitted": [_row(fitted), _row(fitted + 0.01, 10.0, 20.0)]},
        "stills": [],
    }


def test_motion_gate_status_and_markdown_follow_the_render_tier_bounds() -> None:
    failing = _motion(0.213, 0.30, 1.38, 1.55)
    passing = _motion(0.118, 0.20, 0.411, 0.330)
    failing_status = compare.motion_gate_status(failing)
    passing_status = compare.motion_gate_status(passing)
    assert failing_status["orbit_view_0_10m"] is False
    assert failing_status["timelapse_fitted_le_locked_0_10m"] is False
    assert passing_status["orbit_view_0_10m"] is True
    assert passing_status["timelapse_fitted_le_locked_0_10m"] is True
    text = compare.motion_markdown(["1.4", "1.0"], {"1.4": failing, "1.0": passing}, "high")
    assert "0.213" in text and "0.118" in text
    assert "1.4: FAIL" in text and "1.0: PASS" in text
    assert "1920x1080" in text


def test_fascia_crop_box_and_summary_keep_the_wall_strip() -> None:
    assert compare.fascia_crop_box((1280, 720)) == (614, 237, 921, 626)
    assert compare.motion_zoom_box((1920, 1080)) == (172, 874, 768, 1080)
    rows = [
        {"frame": 0, "mean_abs_luma": 0.4, "mean_signed_luma": -0.2, "p99_abs_luma": 4.0,
         "max_abs_luma": 6.0, "px_gt_3": 10, "px_gt_6": 1,
         "wall_crop": {"mean_abs_luma": 2.0, "mean_signed_luma": -1.5, "p99_abs_luma": 7.0,
                       "max_abs_luma": 9.0, "px_gt_3": 50, "px_gt_6": 4}},
        {"frame": 1, "mean_abs_luma": 0.6, "mean_signed_luma": -0.3, "p99_abs_luma": 5.0,
         "max_abs_luma": 7.0, "px_gt_3": 20, "px_gt_6": 2,
         "wall_crop": {"mean_abs_luma": 2.5, "mean_signed_luma": -2.0, "p99_abs_luma": 8.0,
                       "max_abs_luma": 10.0, "px_gt_3": 60, "px_gt_6": 5}},
    ]
    summary = compare.summarize_delta_rows(rows)
    wall = compare.summarize_delta_rows(rows, "wall_crop")
    assert summary["mean_abs_luma"] == pytest.approx(0.5)
    assert summary["p99_abs_luma"] == 5.0 and summary["px_gt_3"] == 20
    assert wall["mean_abs_luma"] == pytest.approx(2.25)
    assert wall["mean_signed_luma"] == pytest.approx(-1.75)
    assert wall["max_abs_luma"] == 10.0 and wall["px_gt_6"] == 5


def _write_frame(path: Path, value: int, size: tuple[int, int] = (64, 36)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.full((size[1], size[0], 3), value, dtype=np.uint8)).save(path)


def _write_board(
    out: Path,
    subdir: str,
    bias: float,
    metrics: dict[str, Any],
    frame_colors: dict[str, tuple[int, int]],
) -> None:
    folder = out / subdir
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"status": "ok", "ao_bias": bias, "qt_messages": {"counts": {"error": 0}},
               "graphics": {"api": "Direct3D11", "adapter": "Test GPU"}, **metrics}
    (folder / "metrics.json").write_text(json.dumps(payload), encoding="utf-8")
    for stem, (first, second) in frame_colors.items():
        _write_frame(folder / f"{stem}_00.png", first)
        _write_frame(folder / f"{stem}_01.png", second)


def test_build_evidence_assembles_report_summary_sheets_and_clips(tmp_path: Path) -> None:
    out = tmp_path / "evidence"
    motion_frames = {
        "stairs_orbit_view_high": (120, 122),
        "stairs_orbit_fitted_high": (120, 122),
        "stairs_timelapse_view_high": (120, 122),
        "stairs_timelapse_fitted_high": (120, 122),
    }
    fascia_frames_14 = {"ao_fascia_high": (120, 112)}
    fascia_frames_10 = {"ao_fascia_high": (128, 120)}

    def motion_metrics(values: tuple[float, float, float, float]) -> dict[str, Any]:
        motion = _motion(*values)
        return {"stairs": {"high": []},
                "stairs_orbit": {"high": motion["orbit"]},
                "stairs_timelapse": {"high": motion["timelapse"]}}

    _write_board(out, "motion_1.4", 1.4, motion_metrics((0.213, 0.3, 1.38, 1.55)), motion_frames)
    _write_board(out, "motion_1.0", 1.0, motion_metrics((0.118, 0.2, 0.411, 0.33)), motion_frames)
    fascia_metrics = {"ao_fascia": {"sun_elev": 15.23, "sun_az": 288.8, "frames": 2,
                                    "step_cm": 10.0, "fov_deg": 38.0, "high": [{"step": 0}, {"step": 1}]}}
    _write_board(out, "fascia_1.4", 1.4, fascia_metrics, fascia_frames_14)
    _write_board(out, "fascia_1.0", 1.0, fascia_metrics, fascia_frames_10)

    args = compare._parse([
        "--out", str(out), "--presets", "high", "--reuse", "--motion-size", "64x36",
        "--fascia-size", "64x36", "--ffmpeg", str(tmp_path / "no-ffmpeg.exe")])
    summary = compare.build_evidence(args)

    assert summary["biases"] == ["1.4", "1.0"]
    status = summary["motion_gate_status"]
    assert status["1.4"]["high"]["orbit_view_0_10m"] is False
    assert status["1.0"]["high"]["orbit_view_0_10m"] is True
    assert status["1.4"]["high"]["timelapse_fitted_le_locked_0_10m"] is False
    assert status["1.0"]["high"]["timelapse_fitted_le_locked_0_10m"] is True
    delta = summary["fascia_delta"]["1.0"]["high"]
    assert delta["summary"]["mean_abs_luma"] == pytest.approx(8.0, abs=0.01)
    assert delta["wall_summary"]["mean_abs_luma"] == pytest.approx(8.0, abs=0.01)
    assert delta["wall_summary"]["mean_signed_luma"] == pytest.approx(8.0, abs=0.01)

    for name in ("report.md", "summary.json", "ao_bias_comparison.html"):
        assert (out / name).is_file()
    report = (out / "report.md").read_text(encoding="utf-8")
    assert "Shadow-edge motion" in report and "Grazing-light fascia" in report
    assert "FAIL" in report and "PASS" in report
    assert "wall strip" in report
    for name in ("motion_high_orbit_view.png", "motion_high_timelapse_fitted.png",
                 "motion_zoom_high_orbit_view.png", "fascia_high.png", "fascia_zoom_high.png"):
        assert (out / "sheets" / name).is_file()
    for stem in ("motion_high_orbit_view", "motion_high_orbit_fitted",
                 "motion_high_timelapse_view", "motion_high_timelapse_fitted",
                 "motion_zoom_high_orbit_view", "fascia_high"):
        assert (out / "clips" / f"{stem}.webp").is_file()
        assert (out / "clips" / f"{stem}.gif").is_file()
    html = (out / "ao_bias_comparison.html").read_text(encoding="utf-8")
    assert "aoBias comparison - issue #1012" in html and "data:image/webp;base64," in html
