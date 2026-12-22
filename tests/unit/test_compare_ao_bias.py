"""The #1012 aoBias comparison script's pure helpers and assembly (no GPU)."""

from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image
from scripts import compare_ao_bias as compare


def test_parse_biases_requires_exactly_two_distinct_positive_values() -> None:
    assert compare.parse_biases("1.4, 1.0") == ["1.4", "1.0"]
    assert compare.parse_biases("1.4,1.0,1.4") == ["1.4", "1.0"]
    for text in ("", "1.4", "1.4,1.4", "1.4,1.0,0.8", "1.4,abc", "1.4,0", "-1,1.0"):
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
    assert compare.motion_zoom_box((1920, 1080)) == (230, 945, 518, 1080)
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


@pytest.mark.guard
def test_orbit_swim_bound_matches_the_render_tier_gate() -> None:
    gate_file = (Path(__file__).resolve().parents[2] / "tests" / "integration"
                 / "test_view3d_looks_render.py")
    match = re.search(r"^MAX_VIEW_ORBIT_SWIM_PX\s*=\s*([0-9.]+)",
                      gate_file.read_text(encoding="utf-8"), re.MULTILINE)
    assert match is not None
    assert float(match.group(1)) == compare.ORBIT_VIEW_MAX_SWIM_PX


def test_near_edge_zoom_duplicates_each_pixel_into_a_2x2_block() -> None:
    source = np.arange(4 * 12 * 3, dtype=np.uint8).reshape(4, 12, 3)
    zoomed = compare.near_edge_zoom(Image.fromarray(source, "RGB"), (2, 1, 8, 4))
    pixels = np.asarray(zoomed)
    assert zoomed.size == (12, 6)
    assert np.array_equal(pixels[:, 0::2], pixels[:, 1::2])
    assert np.array_equal(pixels[0::2], pixels[1::2])


def test_lossless_data_url_round_trips_pixels_exactly() -> None:
    source = np.arange(8 * 12 * 3, dtype=np.uint8).reshape(8, 12, 3)
    url = compare._data_url(Image.fromarray(source, "RGB"), panel_width=12, lossless=True)
    assert url.startswith("data:image/webp;base64,")
    with Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))) as decoded:
        assert np.array_equal(np.asarray(decoded.convert("RGB")), source)


def test_save_animated_writes_lossless_webp_without_gif(tmp_path: Path) -> None:
    first = Image.fromarray(np.arange(4 * 6 * 3, dtype=np.uint8).reshape(4, 6, 3), "RGB")
    second = Image.fromarray(np.full((4, 6, 3), 77, dtype=np.uint8), "RGB")
    paths = compare.save_animated([first, second], tmp_path / "clip", lossless=True)
    assert [path.name for path in paths] == ["clip.webp"]
    assert not (tmp_path / "clip.gif").exists()
    with Image.open(paths[0]) as clip:
        assert clip.n_frames == 2
        assert np.array_equal(np.asarray(clip.convert("RGB")),
                              np.asarray(first))


def test_reuse_rejects_a_board_with_a_different_size(tmp_path: Path) -> None:
    (tmp_path / "metrics.json").write_text(json.dumps({
        "status": "ok", "size": "64x36", "ao_bias": 1.4,
        "qt_messages": {"counts": {"error": 0}},
    }), encoding="utf-8")
    with pytest.raises(RuntimeError, match="stale board run"):
        compare.run_board(tmp_path, compare.BENCH_SMALL, [], reuse=True, aobias="1.4",
                          expected_size="99x99", timeout_s=1, watchdog_s=1)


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
    payload = {"status": "ok", "size": "64x36", "total_s": 1.0, "ao_bias": bias,
               "qt_messages": {"counts": {"error": 0}},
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

    assert summary["board_runs_reused"] is True
    assert summary["files"]["report"] == "README.md"
    assert summary["runs"]["motion_1.4"]["status"] == "ok"
    assert summary["runs"]["motion_1.4"]["size"] == "64x36"
    assert summary["runs"]["fascia_1.0"]["status"] == "ok"
    for name in ("README.md", "summary.json", "ao_bias_comparison.html"):
        assert (out / name).is_file()
    assert not (out / "report.md").exists()
    report = (out / "README.md").read_text(encoding="utf-8")
    assert "Shadow-edge motion" in report and "Grazing-light fascia" in report
    assert "FAIL" in report and "PASS" in report
    assert "wall strip" in report and "worst-frame pixels > 3 luma" in report
    assert "reconstruction on `bench_built.ogp`" in report
    assert "fresh RTX 4070 measurements" in report
    assert "board runs reused via `--reuse`: yes" in report
    for name in ("motion_high_orbit_view.png", "motion_high_timelapse_fitted.png",
                 "motion_zoom_high_orbit_view.png", "fascia_high.png", "fascia_zoom_high.png"):
        assert (out / "sheets" / name).is_file()
    for stem in ("motion_high_orbit_view", "motion_high_orbit_fitted",
                 "motion_high_timelapse_view", "motion_high_timelapse_fitted",
                 "motion_zoom_high_orbit_view", "fascia_high"):
        assert (out / "clips" / f"{stem}.webp").is_file()
        assert not (out / "clips" / f"{stem}.gif").exists()
    assert not list((out / "clips").glob("*.gif"))
    # The zoom clip keeps the unresampled 2x crop: (10x5)*2 = 20x10 panels,
    # side by side + 8 px gap, + 28 px label bar = 48 x 38 (not resized to 640).
    with Image.open(out / "clips" / "motion_zoom_high_orbit_view.webp") as zoom_clip:
        assert zoom_clip.size == (48, 38)
        pixels = np.asarray(zoom_clip.convert("RGB"))
        assert np.array_equal(pixels[28:, :20], np.full((10, 20, 3), 120, dtype=np.uint8))
    html = (out / "ao_bias_comparison.html").read_text(encoding="utf-8")
    assert "aoBias comparison - issue #1012" in html and "data:image/webp;base64," in html
    assert "wall-edge strip, native size" in html
    assert "style=\"width: 20px\"" in html  # unresampled zoom card display width
    assert len(re.findall(r'data-play="(\d+)"', html)) == 10
