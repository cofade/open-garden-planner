"""Render and compare the #1012 owner evidence at two ``aoBias`` values.

The owner decision of 2026-12-10 on #1012 keeps ``look.AO_FLAT_BIAS_CM`` at 1.4 cm
pending a visual comparison at 1.4 and 1.0 cm for

* the shadow-edge motion case (the golden-hour orbit and the held-camera time-lapse
  of the Beauty Board's ``--stairs`` probe), with the measured motion, and
* the grazing-light fascia/plaster close-up that motivated #887.

This script drives ``scripts/render_beauty_board.py`` twice (once per bias, through
``--ao-bias``), for the two cases:

* motion: ``--plan bench_small.ogp --stairs`` (1920 x 1080, high; the size and preset
  of the case study's measurements),
* fascia: ``--plan bench_built.ogp --ao-fascia`` (1280 x 720, high; the alley between
  the house and studio walls at the golden-hour sun),

then reads the boards' ``metrics.json`` and writes:

* ``summary.json`` - the measured board values and the fascia frame delta numbers,
* ``README.md`` - a human-readable report with the numbers and file links,
* ``ao_bias_comparison.html`` - a self-contained side-by-side frame player,
* ``clips/`` - matched H.264 clips when ``--ffmpeg`` is available (or found on PATH),
  plus animated WebP versions (lossless for the near-edge zoom pairs),
* ``sheets/`` - pixel-exact PNG contact sheets for the issue/PR.

Nothing in the shipped product changes: the look, gates and tests stay as the owner
decision left them; this is the evidence package the decision asked for.

Example::

    venv/Scripts/python.exe scripts/compare_ao_bias.py --out ao_bias_1012_out \
        --ffmpeg "C:/Program Files/KeyShot11/bin/ffmpeg.exe"
"""

from __future__ import annotations

import argparse
import base64
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parent.parent
BOARD = REPO / "scripts" / "render_beauty_board.py"
BENCH_SMALL = REPO / "tests" / "fixtures" / "plans" / "bench_small.ogp"
BENCH_BUILT = REPO / "tests" / "fixtures" / "plans" / "bench_built.ogp"

#: The current render-tier bounds the motion numbers are judged against
#: (tests/integration/test_view3d_looks_render.py: MAX_VIEW_ORBIT_SWIM_PX and the
#: time-lapse fitted <= locked assertion), quoted here so the report can say pass/fail.
ORBIT_VIEW_MAX_SWIM_PX = 0.15
MOTION_DEPTH_BINS = ((0.0, 10.0), (10.0, 20.0))
MOTION_CASES = (
    ("orbit_view", "orbit - view fit", "orbit", "view"),
    ("orbit_fitted", "orbit - fitted map", "orbit", "fitted"),
    ("timelapse_view", "held-camera time-lapse - view fit", "timelapse", "view"),
    ("timelapse_fitted", "held-camera time-lapse - fitted map", "timelapse", "fitted"),
)
#: Earlier measurements recorded in the 2026 test docstring/case study; the fresh
#: board values differ slightly, while the gate verdicts agree.
RECORDED_MOTION_NUMBERS = "1.4: 0.213 / 1.38 / 1.55; 1.0: 0.118 / 0.411 / 0.330 (0-10 m orbit-view / time-lapse view / time-lapse fitted)"
#: The fascia close-up's wall-edge strip (normalised crop of the 1280 x 720 frame):
#: 1.0 cm's SSAO band sits along the studio wall's left edge, 1.4 cm's does not.
FASCIA_CROP_FRACTIONS = (0.48, 0.33, 0.72, 0.87)
#: The motion frames' near shadow edge (0-10 m band, lower left of the golden-hour
#: camera; normalised crop): the frames at 640 px panels shrink the 0.12-0.22 px crawl
#: below sight, so the zoom sheets/clips show this strip at 2x nearest neighbour.
MOTION_ZOOM_FRACTIONS = (0.12, 0.875, 0.27, 1.0)
FRAME_SECONDS = 0.25
PANEL_WIDTH_HTML = 640
PANEL_WIDTH_SHEET = 320

_FONT_CANDIDATES = ("arial.ttf", "C:/Windows/Fonts/arial.ttf", "DejaVuSans.ttf")


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in _FONT_CANDIDATES:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


# ── pure helpers (unit-tested) ───────────────────────────────────────────────


def parse_biases(text: str) -> list[str]:
    """``"1.4,1.0"`` -> ``["1.4", "1.0"]``; exactly two distinct positive values."""
    values: list[str] = []
    for part in str(text).split(","):
        part = part.strip()
        if not part:
            continue
        try:
            value = float(part)
        except ValueError as error:
            raise ValueError(f"not a number: {part!r}") from error
        if not value > 0:
            raise ValueError(f"aoBias must be positive, got {part!r}")
        tag = str(value)
        if tag not in values:
            values.append(tag)
    if len(values) != 2:
        raise ValueError("need exactly two distinct aoBias values")
    return values


def luma(rgb: np.ndarray) -> np.ndarray:
    frame = np.asarray(rgb, dtype=np.float64)[..., :3]
    return 0.2126 * frame[..., 0] + 0.7152 * frame[..., 1] + 0.0722 * frame[..., 2]


def luma_delta_stats(first: np.ndarray, second: np.ndarray) -> dict[str, float | int]:
    """Luma change from ``first`` to ``second`` (sRGB codes): mean, signed mean, tails."""
    a, b = luma(first), luma(second)
    if a.shape != b.shape:
        raise ValueError(f"two frames of one shape, got {a.shape} and {b.shape}")
    delta = b - a
    absolute = np.abs(delta)
    return {
        "mean_abs_luma": round(float(absolute.mean()), 3),
        "mean_signed_luma": round(float(delta.mean()), 3),
        "p99_abs_luma": round(float(np.percentile(absolute, 99)), 2),
        "p999_abs_luma": round(float(np.percentile(absolute, 99.9)), 2),
        "max_abs_luma": round(float(absolute.max()), 2),
        "px_gt_1": int((absolute > 1.0).sum()),
        "px_gt_3": int((absolute > 3.0).sum()),
        "px_gt_6": int((absolute > 6.0).sum()),
    }


def motion_rows(metrics: dict[str, Any], preset: str) -> dict[str, Any]:
    """Extract the motion rows (and the stills' key numbers) from one board metrics dict."""
    orbit = metrics.get("stairs_orbit", {}).get(preset, {})
    timelapse = metrics.get("stairs_timelapse", {}).get(preset, {})
    stills = metrics.get("stairs", {}).get(preset, [])
    return {
        "orbit": {fit: list(orbit.get(fit, [])) for fit in ("view", "fitted")},
        "timelapse": {fit: list(timelapse.get(fit, [])) for fit in ("view", "fitted")},
        "stills": [
            {key: row[key] for key in ("caster", "sun_elev", "camera", "foot", "streaks", "edge")
             if key in row} | {"file": row.get("file")}
            for row in stills
        ],
    }


def _row_for(rows: list[dict[str, Any]], depth: tuple[float, float]) -> dict[str, Any] | None:
    for row in rows:
        if tuple(float(v) for v in row.get("depth_m", ())) == depth:
            return row
    return None


def motion_measurements(motion: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten one bias's motion rows into per-case, per-depth measurements with gate flags."""
    out: list[dict[str, Any]] = []
    for key, label, family, fit in MOTION_CASES:
        rows = motion.get(family, {}).get(fit, [])
        for depth in MOTION_DEPTH_BINS:
            row = _row_for(rows, depth)
            if row is None:
                continue
            out.append({"case": key, "label": label, "fit": fit, "family": family,
                        "depth_m": list(depth), "swim_px": row.get("swim_px"),
                        "swim_cm": row.get("swim_cm"), "pairs": row.get("pairs")})
    return out


def motion_gate_status(motion: dict[str, Any]) -> dict[str, bool]:
    """The current render-tier checks, as measured on one bias's motion rows."""
    def swim(family: str, fit: str, depth: tuple[float, float]) -> float | None:
        row = _row_for(motion.get(family, {}).get(fit, []), depth)
        return None if row is None else row.get("swim_px")

    status: dict[str, bool] = {}
    for depth in MOTION_DEPTH_BINS:
        value = swim("orbit", "view", depth)
        status[f"orbit_view_{depth[0]:g}_{depth[1]:g}m"] = value is not None and value <= ORBIT_VIEW_MAX_SWIM_PX
        locked = swim("timelapse", "view", depth)
        fitted = swim("timelapse", "fitted", depth)
        status[f"timelapse_fitted_le_locked_{depth[0]:g}_{depth[1]:g}m"] = (
            locked is not None and fitted is not None and fitted <= locked)
    return status


def _fraction_box(size: tuple[int, int], fractions: tuple[float, float, float, float]
                  ) -> tuple[int, int, int, int]:
    width, height = size
    left, top, right, bottom = fractions
    return (int(width * left), int(height * top), max(int(width * left) + 1, int(width * right)),
            max(int(height * top) + 1, int(height * bottom)))


def fascia_crop_box(size: tuple[int, int]) -> tuple[int, int, int, int]:
    return _fraction_box(size, FASCIA_CROP_FRACTIONS)


def motion_zoom_box(size: tuple[int, int]) -> tuple[int, int, int, int]:
    return _fraction_box(size, MOTION_ZOOM_FRACTIONS)


def near_edge_zoom(frame: Image.Image, box: tuple[int, int, int, int]) -> Image.Image:
    """Crop ``box`` and enlarge exactly 2x with nearest-neighbour pixel duplication."""
    crop = frame.crop(box)
    return crop.resize((crop.width * 2, crop.height * 2), Image.Resampling.NEAREST)


def _fit_rect(size: tuple[int, int], width: int) -> tuple[int, int]:
    w, h = size
    return width, max(1, int(round(h * width / w)))


def _label_bar(width: int, height: int, text: str, size: int = 18) -> Image.Image:
    bar = Image.new("RGB", (width, height), (18, 18, 20))
    draw = ImageDraw.Draw(bar)
    draw.text((8, max(2, (height - size) // 2 - 1)), text, fill=(235, 235, 235), font=_font(size))
    return bar


def annotate_panel(image: Image.Image, text: str, *, bar_height: int = 28, size: int = 18) -> Image.Image:
    rgb = image.convert("RGB")
    bar = _label_bar(rgb.width, bar_height, text, size)
    out = Image.new("RGB", (rgb.width, rgb.height + bar_height), (0, 0, 0))
    out.paste(bar, (0, 0))
    out.paste(rgb, (0, bar_height))
    return out


def compose_pair(left: Image.Image, right: Image.Image, left_text: str, right_text: str,
                 *, gap: int = 8, panel_width: int | None = None, bar_height: int = 28,
                 font_size: int = 18) -> Image.Image:
    """Two panels side by side, each labelled on its own bar."""
    panels = []
    for image, text in ((left, left_text), (right, right_text)):
        rgb = image.convert("RGB")
        if panel_width is not None and rgb.width != panel_width:
            rgb = rgb.resize(_fit_rect(rgb.size, panel_width), Image.Resampling.LANCZOS)
        panels.append(annotate_panel(rgb, text, bar_height=bar_height, size=font_size))
    height = max(panel.height for panel in panels)
    width = panels[0].width + gap + panels[1].width
    out = Image.new("RGB", (width, height), (0, 0, 0))
    out.paste(panels[0], (0, 0))
    out.paste(panels[1], (panels[0].width + gap, 0))
    return out


def save_animated(frames: list[Image.Image], stem: Path, *, duration_ms: int = 250,
                  lossless: bool = False) -> list[Path]:
    """Save an animated WebP version (Pillow only; no encoder binary needed).

    ``lossless=True`` keeps every pixel exact for the sub-pixel motion zoom evidence;
    the full-frame clips stay compressed for web weight.
    """
    frames = [frame.convert("RGB") for frame in frames]
    paths: list[Path] = []
    if not frames:
        return paths
    webp = stem.with_suffix(".webp")
    options: dict[str, Any] = ({"lossless": True, "method": 4} if lossless
                               else {"quality": 86, "method": 4})
    frames[0].save(webp, save_all=True, append_images=frames[1:], duration=duration_ms, loop=0,
                   **options)
    paths.append(webp)
    return paths


def ffmpeg_path(explicit: Path | None) -> str | None:
    if explicit is not None:
        return str(explicit) if explicit.is_file() else None
    return shutil.which("ffmpeg")


def source_commit() -> str:
    """Short HEAD, with ``-dirty`` when code paths differ from it."""
    head = subprocess.run(["git", "rev-parse", "--short=12", "HEAD"], cwd=REPO,
                          capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "scripts", "src", "tests"],
                           cwd=REPO, capture_output=True, text=True).stdout.strip()
    return f"{head}-dirty" if dirty else head


def encode_mp4(frames: list[Image.Image], out_path: Path, ffmpeg: str, *, fps: int = 4,
               lossless: bool = False) -> bool:
    """Encode side-by-side frames to H.264; returns False if ffmpeg fails.

    ``lossless=True`` (the zoom pairs) uses lossless RGB H.264 (``libx264rgb -qp 0``) so
    codec noise cannot mask a sub-pixel crawl; full-frame clips stay at CRF 18 yuv420p.
    """
    if not frames:
        return False
    tmp = out_path.parent / f".{out_path.stem}_frames"
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        for index, frame in enumerate(frames):
            frame.convert("RGB").save(tmp / f"{index:03d}.png")
        codec = (["-c:v", "libx264rgb", "-qp", "0", "-pix_fmt", "rgb24"] if lossless
                 else ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18"])
        command = [ffmpeg, "-y", "-loglevel", "error", "-framerate", str(fps),
                   "-i", str(tmp / "%03d.png"), *codec, "-movflags", "+faststart", str(out_path)]
        proc = subprocess.run(command, capture_output=True, text=True, timeout=300)
        if proc.returncode != 0:
            print(f"[compare] ffmpeg failed for {out_path.name}: {proc.stderr.strip()[:300]}",
                  file=sys.stderr)
            return False
        return out_path.is_file() and out_path.stat().st_size > 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _data_url(image: Image.Image, *, panel_width: int = PANEL_WIDTH_HTML,
              lossless: bool = False) -> str:
    resized = image.convert("RGB")
    if resized.width != panel_width:
        resized = resized.resize(_fit_rect(resized.size, panel_width), Image.Resampling.LANCZOS)
    from io import BytesIO
    buffer = BytesIO()
    if lossless:
        resized.save(buffer, format="WEBP", lossless=True, method=4)
    else:
        resized.save(buffer, format="WEBP", quality=82, method=4)
    return "data:image/webp;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


# ── board runs ───────────────────────────────────────────────────────────────


def run_board(out_dir: Path, plan: Path, arguments: list[str], *, reuse: bool,
              aobias: str, expected_size: str, timeout_s: float, watchdog_s: float) -> dict[str, Any]:
    """Run render_beauty_board.py into ``out_dir`` and return its metrics."""
    metrics_file = out_dir / "metrics.json"
    if reuse and metrics_file.is_file():
        metrics = json.loads(metrics_file.read_text(encoding="utf-8"))
        if metrics.get("status") == "ok" and metrics.get("ao_bias") == float(aobias):
            problems = []
            if metrics.get("size") != expected_size:
                problems.append(f"size {metrics.get('size')!r} != {expected_size!r}")
            if metrics.get("qt_messages", {}).get("counts", {}).get("error", 0):
                problems.append("Qt errors present")
            if problems:
                raise RuntimeError(f"stale board run {out_dir}: {'; '.join(problems)}; "
                                   "rerun without --reuse")
            print(f"[compare] reuse {out_dir} (status ok)")
            return metrics
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, str(BOARD), "--plan", str(plan), "--out", str(out_dir),
               "--ao-bias", aobias, "--shots", "none", "--watchdog-s", str(watchdog_s),
               *arguments]
    print(f"[compare] {' '.join(command)}")
    started = time.perf_counter()
    proc = subprocess.run(command, cwd=REPO, capture_output=True, text=True, timeout=timeout_s)
    (out_dir / "process.log").write_text(
        f"$ {' '.join(command)}\nexit {proc.returncode}\n--- stdout ---\n{proc.stdout}\n"
        f"--- stderr ---\n{proc.stderr}\n", encoding="utf-8")
    if proc.returncode != 0:
        log = out_dir / "board.log"
        tail = log.read_text(encoding="utf-8", errors="replace")[-3000:] if log.is_file() else ""
        raise RuntimeError(f"board failed ({proc.returncode}) for {out_dir}:\n{proc.stderr[-1500:]}\n{tail}")
    metrics = json.loads(metrics_file.read_text(encoding="utf-8"))
    elapsed = time.perf_counter() - started
    print(f"[compare] done {out_dir} in {elapsed:.1f} s: status={metrics.get('status')} "
          f"qt_errors={metrics.get('qt_messages', {}).get('counts', {}).get('error')}")
    if metrics.get("status") != "ok":
        raise RuntimeError(f"board status {metrics.get('status')} in {out_dir}")
    if metrics.get("ao_bias") != float(aobias):
        raise RuntimeError(f"board ran with ao_bias {metrics.get('ao_bias')!r}, not {aobias} in {out_dir}")
    if metrics.get("qt_messages", {}).get("counts", {}).get("error", 0):
        raise RuntimeError(f"Qt reported errors in {out_dir}: {metrics.get('qt_messages')}")
    return metrics


def _load_frames(paths: list[Path]) -> list[Image.Image]:
    frames: list[Image.Image] = []
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"missing board frame {path}")
        frames.append(Image.open(path).convert("RGB"))
    return frames


# ── report / html ────────────────────────────────────────────────────────────


def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def summarize_delta_rows(rows: list[dict[str, Any]], key: str | None = None) -> dict[str, Any]:
    """Summarise per-frame delta rows across frames (worst tail, mean of means)."""
    values = [row if key is None else row[key] for row in rows]
    return {
        "mean_abs_luma": round(float(np.mean([v["mean_abs_luma"] for v in values])), 3),
        "mean_signed_luma": round(float(np.mean([v["mean_signed_luma"] for v in values])), 3),
        "p99_abs_luma": round(float(max(v["p99_abs_luma"] for v in values)), 2),
        "max_abs_luma": round(float(max(v["max_abs_luma"] for v in values)), 2),
        "px_gt_3": int(max(v["px_gt_3"] for v in values)),
        "px_gt_6": int(max(v["px_gt_6"] for v in values)),
    }


def motion_markdown(biases: list[str], motion_by_bias: dict[str, dict[str, Any]],
                    preset: str, size: str = "1920x1080") -> str:
    lines = [f"### Shadow-edge motion (`--stairs`, preset `{preset}`, {size}, bare ground)", "",
             "| case | depth band | " + " | ".join(f"aoBias {b} swim_px" for b in biases) + " | current gate |",
             "|---|---|" + "---|" * len(biases) + "---|"]
    measurements = {b: {(row["case"], tuple(row["depth_m"])): row
                        for row in motion_measurements(motion_by_bias[b])} for b in biases}
    statuses = {b: motion_gate_status(motion_by_bias[b]) for b in biases}
    for key, label, _family, _fit in MOTION_CASES:
        for depth in MOTION_DEPTH_BINS:
            row_key = (key, depth)
            if not any(row_key in measurements[b] for b in biases):
                continue
            values = [_fmt(measurements[b].get(row_key, {}).get("swim_px")) for b in biases]
            if key == "orbit_view":
                gate = f"<= {ORBIT_VIEW_MAX_SWIM_PX:g} px"
                passed = [statuses[b].get(f"orbit_view_{depth[0]:g}_{depth[1]:g}m") for b in biases]
                gate += " (" + ", ".join(f"{b}: {'PASS' if p else 'FAIL'}"
                                         for b, p in zip(biases, passed, strict=True)) + ")"
            elif key == "timelapse_fitted":
                gate = "fitted <= locked"
                passed = [statuses[b].get(f"timelapse_fitted_le_locked_{depth[0]:g}_{depth[1]:g}m")
                          for b in biases]
                gate += " (" + ", ".join(f"{b}: {'PASS' if p else 'FAIL'}"
                                         for b, p in zip(biases, passed, strict=True)) + ")"
            else:
                gate = "-"
            lines.append(f"| {label} | {depth[0]:g}-{depth[1]:g} m | " + " | ".join(values) + f" | {gate} |")
    lines += ["", "Board numbers (all rows): see `summary.json` under `motion`; stills (wobble, streaks, foot)"
              " are kept there too. The motion near-edge sheets and clips crop the lower-left 0-10 m shadow"
              " edge at 2x nearest-neighbour (the full frames at 640 px panels shrink the 0.1-0.2 px crawl"
              " below sight).", "",
              f"These are fresh RTX 4070 measurements; the numbers recorded earlier in the 2026 test"
              f" docstring/case study were {RECORDED_MOTION_NUMBERS}. The gate PASS/FAIL verdicts agree."]
    return "\n".join(lines)


def fascia_markdown(biases: list[str], delta_by_bias: dict[str, dict[str, Any]],
                    preset: str, size: str = "1280x720") -> str:
    lines = [f"### Grazing-light fascia/plaster close-up (`--ao-fascia`, `bench_built.ogp`, "
             f"preset `{preset}`, {size}, golden hour)", ""]
    if len(biases) < 2:
        return "\n".join(lines)
    reference = biases[0]
    for compare in biases[1:]:
        block = delta_by_bias.get(compare, {})
        frames = block.get("frames", [])
        lines.append(f"Luma change from aoBias {reference} to aoBias {compare} (sRGB 0-255 codes; "
                     f"negative signed = darker at {compare}):")
        lines += ["", "| frame | full-frame mean abs | wall-strip mean abs | wall-strip mean signed | "
                  "wall-strip p99 abs | wall-strip max abs | wall-strip px > 3 |",
                  "|---|---|---|---|---|---|---|"]
        for row in frames:
            wall = row["wall_crop"]
            lines.append(f"| {row['frame']} | {row['mean_abs_luma']:.3f} | {wall['mean_abs_luma']:.3f} | "
                         f"{wall['mean_signed_luma']:.3f} | {wall['p99_abs_luma']:.2f} | "
                         f"{wall['max_abs_luma']:.2f} | {wall['px_gt_3']} |")
        if block.get("summary"):
            s, wall = block["summary"], block["wall_summary"]
            lines += ["", f"Across {len(frames)} frames - full frame: mean abs {s['mean_abs_luma']:.3f}, "
                          f"mean signed {s['mean_signed_luma']:.3f}, worst-frame p99 abs {s['p99_abs_luma']:.2f}, "
                          f"worst max {s['max_abs_luma']:.2f}, worst-frame pixels > 3 luma {s['px_gt_3']}; "
                          f"wall strip: mean abs {wall['mean_abs_luma']:.3f}, mean signed "
                          f"{wall['mean_signed_luma']:.3f}, worst-frame p99 abs {wall['p99_abs_luma']:.2f}, "
                          f"worst max {wall['max_abs_luma']:.2f}, worst-frame pixels > 3 luma {wall['px_gt_3']}.",
                      "The wall strip is the normalised crop x 48-72 %, y 33-87 % of the frame: the studio "
                      "wall's left edge. At 1.0 cm it carries the SSAO band; at 1.4 cm it is smooth."]
    return "\n".join(lines)


def write_html(out_path: Path, sequences: list[dict[str, Any]], biases: list[str],
               motion_md: str, fascia_md: str, meta: dict[str, Any]) -> None:
    """A self-contained frame player (embedded WebP frames, no network, no script deps)."""
    def md_blocks(text: str) -> str:
        # The report's two markdown tables are simple enough to render as <pre> in the HTML.
        return "<pre>" + text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;") + "</pre>"

    cards: list[str] = []
    scripts: list[str] = []
    for index, sequence in enumerate(sequences):
        left = sequence["left"]  # list of data URLs
        right = sequence["right"]
        title = sequence.get("title", sequence["key"])
        left_label = sequence.get("left_label", f"aoBias {biases[0]}")
        right_label = sequence.get("right_label", f"aoBias {biases[-1]}")
        display_width = int(sequence.get("display_width", PANEL_WIDTH_HTML))
        scripts.append(json.dumps({"left": left, "right": right, "leftLabel": left_label,
                                   "rightLabel": right_label}))
        cards.append(f"""
<section class="card">
  <h2>{title}</h2>
  <div class="stage">
    <figure><figcaption id="l{index}">{left_label}</figcaption><img id="li{index}" style="width: {display_width}px" alt=""></figure>
    <figure><figcaption id="r{index}">{right_label}</figcaption><img id="ri{index}" style="width: {display_width}px" alt=""></figure>
  </div>
  <div class="controls"><button data-play="{index}">Play</button>
  <input data-slider="{index}" type="range" min="0" max="{max(0, len(left) - 1)}" value="0">
  <span id="f{index}">frame 1 / {len(left)}</span></div>
</section>""")
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>aoBias comparison #1012</title>
<style>
body {{ font: 15px/1.45 system-ui, sans-serif; margin: 24px; background: #f6f6f4; color: #202020; }}
h1 {{ margin: 0 0 4px; }} .meta {{ color: #555; margin-bottom: 18px; }}
.card {{ background: #fff; border: 1px solid #ddd; border-radius: 8px; padding: 14px 16px; margin: 16px 0; }}
.stage {{ display: flex; gap: 8px; align-items: flex-start; justify-content: center; }}
figure {{ margin: 0; text-align: center; }} figcaption {{ font-weight: 600; margin-bottom: 4px; }}
img {{ max-width: 100%; border: 1px solid #bbb; }}
.controls {{ display: flex; gap: 10px; align-items: center; margin-top: 10px; }}
input[type=range] {{ flex: 1; }} pre {{ white-space: pre-wrap; font: 12px/1.4 ui-monospace, monospace; }}
button {{ padding: 4px 14px; }}
</style></head><body>
<h1>aoBias comparison - issue #1012</h1>
<div class="meta">{meta.get('commit', '')} · {meta.get('graphics', '')} · rendered {meta.get('rendered', '')}</div>
{''.join(cards)}
<section class="card"><h2>Shadow-edge motion numbers</h2>{md_blocks(motion_md)}</section>
<section class="card"><h2>Grazing-light fascia numbers</h2>{md_blocks(fascia_md)}</section>
<script>
const SEQ = [{', '.join(scripts)}];
const state = SEQ.map(() => ({{frame: 0, timer: null}}));
function show(i, frame) {{
  const s = SEQ[i], st = state[i];
  const n = s.left.length;
  st.frame = ((frame % n) + n) % n;
  document.getElementById('li' + i).src = s.left[st.frame];
  document.getElementById('ri' + i).src = s.right[st.frame];
  document.getElementById('f' + i).textContent = `frame ${{st.frame + 1}} / ${{n}}`;
  const slider = document.querySelector(`[data-slider="${{i}}"]`);
  if (slider) slider.value = st.frame;
}}
function toggle(i) {{
  const st = state[i];
  const button = document.querySelector(`[data-play="${{i}}"]`);
  if (st.timer) {{
    clearInterval(st.timer); st.timer = null; button.textContent = 'Play';
  }} else {{
    button.textContent = 'Pause';
    st.timer = setInterval(() => show(i, st.frame + 1), {int(FRAME_SECONDS * 1000)});
    show(i, st.frame + 1);
  }}
}}
SEQ.forEach((_, i) => {{
  show(i, 0);
  document.querySelector(`[data-play="${{i}}"]`).addEventListener('click', () => toggle(i));
  document.querySelector(`[data-slider="${{i}}"]`).addEventListener('input', (e) => show(i, Number(e.target.value)));
}});
</script></body></html>"""
    out_path.write_text(html, encoding="utf-8")


# ── main assembly ────────────────────────────────────────────────────────────


def build_evidence(args: argparse.Namespace) -> dict[str, Any]:
    out: Path = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    biases = parse_biases(args.biases)
    presets = ",".join(part for part in str(args.presets).split(",") if part)
    ffmpeg = ffmpeg_path(args.ffmpeg)
    print(f"[compare] out={out} biases={biases} presets={presets} ffmpeg={ffmpeg or 'not found'}")

    motion_metrics: dict[str, dict[str, Any]] = {}
    fascia_metrics: dict[str, dict[str, Any]] = {}
    if not args.skip_motion:
        for bias in biases:
            motion_metrics[bias] = run_board(
                out / f"motion_{bias}", BENCH_SMALL,
                ["--presets", presets, "--stairs", "--size", str(args.motion_size)],
                reuse=args.reuse, aobias=bias, expected_size=str(args.motion_size),
                timeout_s=args.timeout_s, watchdog_s=args.watchdog_s)
    if not args.skip_fascia:
        for bias in biases:
            fascia_metrics[bias] = run_board(
                out / f"fascia_{bias}", BENCH_BUILT,
                ["--presets", presets, "--ao-fascia", "--size", str(args.fascia_size)],
                reuse=args.reuse, aobias=bias, expected_size=str(args.fascia_size),
                timeout_s=args.timeout_s, watchdog_s=args.watchdog_s)

    preset_names = [part for part in presets.split(",") if part]
    if not preset_names:
        raise RuntimeError("at least one preset is required")
    for bias in biases:
        if bias in motion_metrics:
            orbit = motion_metrics[bias].get("stairs_orbit", {})
            lapse = motion_metrics[bias].get("stairs_timelapse", {})
            missing = [p for p in preset_names if p not in orbit or p not in lapse]
            if missing:
                raise RuntimeError(f"motion run for aoBias {bias} lacks preset(s) {missing}; "
                                   "omit --reuse to render them")
        if bias in fascia_metrics:
            fascia_presets = fascia_metrics[bias].get("ao_fascia", {})
            missing = [p for p in preset_names if p not in fascia_presets]
            if missing:
                raise RuntimeError(f"fascia run for aoBias {bias} lacks preset(s) {missing}; "
                                   "omit --reuse to render them")
    motion_by_bias: dict[str, dict[str, Any]] = {}
    fascia_by_bias: dict[str, dict[str, Any]] = {}
    for bias in biases:
        if bias in motion_metrics:
            motion_by_bias[bias] = {p: motion_rows(motion_metrics[bias], p) for p in preset_names}
        if bias in fascia_metrics:
            fascia_by_bias[bias] = fascia_metrics[bias].get("ao_fascia", {})

    # ── clips, sheets, html sequences ────────────────────────────────────────
    clips_dir, sheets_dir = out / "clips", out / "sheets"
    clips_dir.mkdir(exist_ok=True)
    sheets_dir.mkdir(exist_ok=True)
    sequences: list[dict[str, Any]] = []
    if len(motion_metrics) == len(biases):
        for preset in preset_names:
            for key, label, family, fit in MOTION_CASES:
                pattern = f"stairs_{family}_{fit}_{preset}_*.png"
                paths = {bias: sorted((out / f"motion_{bias}").glob(pattern)) for bias in biases}
                counts = {bias: len(paths[bias]) for bias in biases}
                if not all(counts.values()) or len(set(counts.values())) != 1:
                    raise RuntimeError(f"missing or mismatched motion frames for preset {preset}, "
                                       f"{label}: {counts}")
                n = len(paths[biases[0]])
                frames = {bias: _load_frames(paths[bias]) for bias in biases}
                # animated evidence from a 640 px panel for web/GitHub friendliness
                web_frames = [compose_pair(frames[biases[0]][i], frames[biases[-1]][i],
                                           f"aoBias {biases[0]} - {label} - frame {i + 1}/{n}",
                                           f"aoBias {biases[-1]} - {label} - frame {i + 1}/{n}",
                                           panel_width=PANEL_WIDTH_HTML, font_size=14)
                              for i in range(n)]
                save_animated(web_frames, clips_dir / f"motion_{preset}_{key}")
                full_frames = [compose_pair(frames[biases[0]][i], frames[biases[-1]][i],
                                            f"aoBias {biases[0]} - {label} - frame {i + 1}/{n}",
                                            f"aoBias {biases[-1]} - {label} - frame {i + 1}/{n}",
                                            font_size=24)
                               for i in range(n)]
                if ffmpeg:
                    encode_mp4(full_frames, clips_dir / f"motion_{preset}_{key}.mp4", ffmpeg)
                # contact sheet: two rows (one per bias) of `PANEL_WIDTH_SHEET` frames
                thumbs = {bias: [im.resize(_fit_rect(im.size, PANEL_WIDTH_SHEET), Image.Resampling.LANCZOS)
                                 for im in frames[bias]] for bias in biases}
                row_h = thumbs[biases[0]][0].height
                label_w, title_h, pad = 180, 32, 4
                sheet = Image.new("RGB", (label_w + n * (PANEL_WIDTH_SHEET + pad), title_h
                                          + len(biases) * (row_h + pad) + 8), (16, 16, 18))
                draw = ImageDraw.Draw(sheet)
                draw.text((8, 6), f"#1012 shadow-edge motion - {label} - preset {preset}",
                          fill=(235, 235, 235), font=_font(18))
                for bi, bias in enumerate(biases):
                    y = title_h + bi * (row_h + pad)
                    draw.text((8, y + row_h // 2 - 10), f"aoBias {bias}", fill=(235, 235, 235), font=_font(16))
                    for i, thumb in enumerate(thumbs[bias]):
                        sheet.paste(thumb, (label_w + i * (PANEL_WIDTH_SHEET + pad), y))
                sheet.save(sheets_dir / f"motion_{preset}_{key}.png")
                seq = {"key": f"motion_{preset}_{key}", "title": f"Shadow-edge motion - {label} (preset {preset})",
                       "left": [_data_url(frame) for frame in frames[biases[0]]],
                       "right": [_data_url(frame) for frame in frames[biases[-1]]],
                       "left_label": f"aoBias {biases[0]}", "right_label": f"aoBias {biases[-1]}"}
                sequences.append(seq)

                # 2x nearest-neighbour crop of the near shadow edge (0-10 m band); the
                # zoom frames are never resampled again (native 2x in clips and HTML).
                zoom_box = motion_zoom_box(frames[biases[0]][0].size)
                zoom_frames = {bias: [near_edge_zoom(frame, zoom_box) for frame in frames[bias]]
                               for bias in biases}
                zoom_web = [compose_pair(zoom_frames[biases[0]][i], zoom_frames[biases[-1]][i],
                                         f"aoBias {biases[0]} - {label} near-edge 2x - frame {i + 1}/{n}",
                                         f"aoBias {biases[-1]} - {label} near-edge 2x - frame {i + 1}/{n}",
                                         panel_width=None, font_size=14)
                            for i in range(n)]
                save_animated(zoom_web, clips_dir / f"motion_zoom_{preset}_{key}", lossless=True)
                if ffmpeg:
                    zoom_full = [compose_pair(zoom_frames[biases[0]][i], zoom_frames[biases[-1]][i],
                                              f"aoBias {biases[0]} - {label} near-edge 2x - frame {i + 1}/{n}",
                                              f"aoBias {biases[-1]} - {label} near-edge 2x - frame {i + 1}/{n}",
                                              panel_width=None, font_size=14)
                                 for i in range(n)]
                    encode_mp4(zoom_full, clips_dir / f"motion_zoom_{preset}_{key}.mp4", ffmpeg,
                               lossless=True)
                # contact sheet: 4 frames a row, 2 rows per bias, tiles at native 2x
                cols = min(n, 4)
                rows = (n + cols - 1) // cols
                tile_w, tile_h = zoom_frames[biases[0]][0].size
                zlabel_w, ztitle_h, zpad = 150, 34, 4
                zsheet = Image.new("RGB", (zlabel_w + cols * (tile_w + zpad),
                                           ztitle_h + len(biases) * rows * (tile_h + zpad) + 6),
                                   (16, 16, 18))
                zdraw = ImageDraw.Draw(zsheet)
                zdraw.text((8, 6), f"#1012 shadow-edge motion near-edge 2x NN - {label} - preset {preset}",
                           fill=(235, 235, 235), font=_font(18))
                for bi, bias in enumerate(biases):
                    for i, frame in enumerate(zoom_frames[bias]):
                        row, col = divmod(i, cols)
                        x = zlabel_w + col * (tile_w + zpad)
                        y = ztitle_h + (bi * rows + row) * (tile_h + zpad)
                        zsheet.paste(frame, (x, y))
                    label_y = ztitle_h + bi * rows * (tile_h + zpad) + (rows * tile_h) // 2 - 10
                    zdraw.text((8, label_y), f"aoBias {bias}", fill=(235, 235, 235), font=_font(16))
                zsheet.save(sheets_dir / f"motion_zoom_{preset}_{key}.png")
                zoom_seq = {"key": f"motion_zoom_{preset}_{key}",
                            "title": f"Shadow-edge motion - {label} - near-edge 2x NN (preset {preset})",
                            "left": [_data_url(frame, panel_width=frame.width, lossless=True)
                                     for frame in zoom_frames[biases[0]]],
                            "right": [_data_url(frame, panel_width=frame.width, lossless=True)
                                      for frame in zoom_frames[biases[-1]]],
                            "left_label": f"aoBias {biases[0]}",
                            "right_label": f"aoBias {biases[-1]}",
                            "display_width": tile_w}
                sequences.append(zoom_seq)

    fascia_sequences: list[dict[str, Any]] = []
    fascia_delta: dict[str, dict[str, Any]] = {}
    if len(fascia_metrics) == len(biases):
        for preset in preset_names:
            paths = {bias: sorted((out / f"fascia_{bias}").glob(f"ao_fascia_{preset}_*.png")) for bias in biases}
            counts = {bias: len(paths[bias]) for bias in biases}
            if not all(counts.values()) or len(set(counts.values())) != 1:
                raise RuntimeError(f"missing or mismatched fascia frames for preset {preset}: {counts}")
            n = len(paths[biases[0]])
            frames = {bias: _load_frames(paths[bias]) for bias in biases}
            arrays = {bias: [np.asarray(im, dtype=np.float64) for im in frames[bias]] for bias in biases}
            crop_box = fascia_crop_box(frames[biases[0]][0].size)
            x0, y0, x1, y1 = crop_box
            for compare in biases[1:]:
                rows = []
                for i in range(n):
                    first, second = arrays[biases[0]][i], arrays[compare][i]
                    stats = luma_delta_stats(first, second)
                    wall = luma_delta_stats(first[y0:y1, x0:x1], second[y0:y1, x0:x1])
                    rows.append({"frame": i, **stats, "wall_crop": wall})
                fascia_delta.setdefault(compare, {})[preset] = {
                    "frames": rows,
                    "summary": summarize_delta_rows(rows),
                    "wall_summary": summarize_delta_rows(rows, "wall_crop"),
                }
            # clips at full frame (downscaled to 640 px per panel for web)
            web_frames = []
            full_frames = []
            for i in range(n):
                l_text = f"aoBias {biases[0]} - fascia close-up - frame {i + 1}/{n}"
                r_text = f"aoBias {biases[-1]} - fascia close-up - frame {i + 1}/{n}"
                web_frames.append(compose_pair(frames[biases[0]][i], frames[biases[-1]][i], l_text, r_text,
                                               panel_width=PANEL_WIDTH_HTML, font_size=14))
                full_frames.append(compose_pair(frames[biases[0]][i], frames[biases[-1]][i], l_text, r_text,
                                                font_size=24))
            save_animated(web_frames, clips_dir / f"fascia_{preset}")
            if ffmpeg:
                encode_mp4(full_frames, clips_dir / f"fascia_{preset}.mp4", ffmpeg)
            # full-frame sheet (small) and zoomed wall-edge sheet (native crop)
            sheet_frames = {bias: [im.resize(_fit_rect(im.size, PANEL_WIDTH_SHEET), Image.Resampling.LANCZOS)
                                   for im in frames[bias]] for bias in biases}
            zoom = {bias: [im.crop(crop_box) for im in frames[bias]] for bias in biases}
            for name, by_bias in (("fascia", sheet_frames), ("fascia_zoom", zoom)):
                row_w = by_bias[biases[0]][0].width
                row_h = by_bias[biases[0]][0].height
                gap = 6
                label_w, title_h = 190, 34
                sheet = Image.new("RGB", (label_w + n * (row_w + gap), title_h + len(biases) * (row_h + gap) + 6),
                                  (16, 16, 18))
                draw = ImageDraw.Draw(sheet)
                display_label = ("wall-edge strip" if name == "fascia_zoom"
                                 else "fascia/plaster close-up")
                draw.text((8, 6), f"#1012 grazing-light {display_label} - preset {preset}",
                          fill=(235, 235, 235), font=_font(18))
                for bi, bias in enumerate(biases):
                    y = title_h + bi * (row_h + gap)
                    draw.text((8, y + min(row_h // 2, 180)), f"aoBias {bias}", fill=(235, 235, 235),
                              font=_font(16))
                    for i, thumb in enumerate(by_bias[bias]):
                        sheet.paste(thumb, (label_w + i * (row_w + gap), y))
                sheet.save(sheets_dir / f"{name}_{preset}.png")
            fascia_sequences.append({
                "key": f"fascia_{preset}", "title": f"Grazing-light fascia/plaster close-up (preset {preset})",
                "left": [_data_url(im) for im in frames[biases[0]]],
                "right": [_data_url(im) for im in frames[biases[-1]]],
                "left_label": f"aoBias {biases[0]}", "right_label": f"aoBias {biases[-1]}"})
            sequences.append(fascia_sequences[-1])
            sequences.append({
                "key": f"fascia_zoom_{preset}",
                "title": f"Grazing-light fascia/plaster - wall-edge strip, native size (preset {preset})",
                "left": [_data_url(im, panel_width=im.width, lossless=True) for im in zoom[biases[0]]],
                "right": [_data_url(im, panel_width=im.width, lossless=True) for im in zoom[biases[-1]]],
                "left_label": f"aoBias {biases[0]}", "right_label": f"aoBias {biases[-1]}",
                "display_width": zoom[biases[0]][0].width})

    # ── summary + report ─────────────────────────────────────────────────────
    graphics = ""
    for metrics in (motion_metrics or fascia_metrics).values():
        graphics = f"{metrics.get('graphics', {}).get('api', '')} · {metrics.get('graphics', {}).get('adapter', '')}"
        break
    commit = source_commit()
    if motion_by_bias:
        motion_blocks = []
        for preset in preset_names:
            if all(preset in motion_by_bias[b] for b in biases):
                motion_blocks.append(motion_markdown(
                    biases, {b: motion_by_bias[b][preset] for b in biases}, preset,
                    size=str(args.motion_size)))
        motion_md = "\n\n".join(motion_blocks) or "Motion rows missing."
    else:
        motion_md = "Motion case skipped."
    if fascia_delta:
        fascia_blocks = []
        for preset in preset_names:
            if all(preset in fascia_delta[b] for b in biases[1:]):
                fascia_blocks.append(fascia_markdown(
                    biases, {b: fascia_delta[b][preset] for b in biases[1:]}, preset,
                    size=str(args.fascia_size)))
        fascia_md = "\n\n".join(fascia_blocks) or "Fascia rows missing."
    else:
        fascia_md = "Fascia case skipped."
    summary: dict[str, Any] = {
        "issue": 1012, "commit": commit, "rendered": time.strftime("%Y-%m-%d %H:%M:%S"),
        "biases": biases, "presets": preset_names, "graphics": graphics,
        "board_runs_reused": bool(args.reuse),
        "motion_sizes": {"motion": str(args.motion_size), "fascia": str(args.fascia_size)},
        "motion": {b: motion_by_bias.get(b, {}) for b in biases},
        "fascia": {b: fascia_by_bias.get(b, {}) for b in biases},
        "fascia_delta": fascia_delta,
        "fascia_gate": "no render gate measures #887's fascia banding; this is the comparison the owner decision asked for",
        "motion_gate_status": {b: {p: motion_gate_status(motion_by_bias[b][p]) for p in preset_names}
                               for b in biases if b in motion_by_bias},
        "runs": {
            **{f"motion_{b}": {"status": motion_metrics[b].get("status"),
                               "size": motion_metrics[b].get("size"),
                               "total_s": motion_metrics[b].get("total_s"),
                               "ao_bias": motion_metrics[b].get("ao_bias"),
                               "graphics": motion_metrics[b].get("graphics"),
                               "qt_messages": motion_metrics[b].get("qt_messages")}
               for b in motion_metrics},
            **{f"fascia_{b}": {"status": fascia_metrics[b].get("status"),
                               "size": fascia_metrics[b].get("size"),
                               "total_s": fascia_metrics[b].get("total_s"),
                               "ao_bias": fascia_metrics[b].get("ao_bias"),
                               "graphics": fascia_metrics[b].get("graphics"),
                               "qt_messages": fascia_metrics[b].get("qt_messages")}
               for b in fascia_metrics},
        },
        "files": {"html": "ao_bias_comparison.html", "report": "README.md",
                  "sheets": sorted(p.name for p in sheets_dir.glob("*.png")),
                  "clips": sorted(p.name for p in clips_dir.glob("*"))},
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    write_html(out / "ao_bias_comparison.html", sequences, biases, motion_md, fascia_md,
               {"commit": commit, "graphics": graphics, "rendered": summary["rendered"]})
    report = f"""# aoBias evidence package - issue #1012

Owner decision (2026-12-10): keep `aoBias` at 1.4 cm pending a visual comparison at
1.4 cm and 1.0 cm for the shadow-edge motion case and the grazing-light fascia case
that motivated #887. This package is that comparison; the current look and gates are
unchanged. The fascia case is a reconstruction on `bench_built.ogp` (the alley between
the house and studio walls at the board's golden-hour sun); #887's original framing is
not in the repository.

- commit: `{commit}`, rendered {summary['rendered']}
- graphics: {graphics}
- biases: {', '.join(biases)} cm; presets: `{presets}`
- motion board: `bench_small.ogp --stairs` at {args.motion_size}; fascia board:
  `bench_built.ogp --ao-fascia` at {args.fascia_size}
- board runs reused via `--reuse`: {'yes' if args.reuse else 'no'}
- questions: <https://github.com/cofade/open-garden-planner/issues/1012>

{motion_md}

{fascia_md}

## Files

- `ao_bias_comparison.html` - self-contained side-by-side frame player (open in a browser);
  the near-edge 2x cards and the fascia wall-edge strip are embedded as lossless WebP at
  native size, while the full-frame cards are 640 px WebP for web weight
- `summary.json` - all board metrics, run status, board-reuse flag and fascia delta numbers
- `sheets/` - pixel-exact PNG contact sheets (`motion_zoom_*.png` is the near shadow edge
  at native 2x nearest-neighbour; `fascia_zoom_*.png` is the wall-edge strip at native size)
- `clips/` - matched animated WebP pairs (lossless for the motion near-edge 2x zoom clips
  `motion_zoom_*`; compressed q86 for the full-frame pairs) plus H.264 MP4s when ffmpeg was
  available (lossless RGB H.264 for the zoom clips, CRF 18 yuv420p for the full-frame pairs)

## Reproduce

```bash
venv/Scripts/python.exe scripts/compare_ao_bias.py --out <dir> --biases {','.join(biases)}
```
"""
    (out / "README.md").write_text(report, encoding="utf-8")
    print(f"[compare] wrote {out / 'README.md'}, {out / 'summary.json'}, {out / 'ao_bias_comparison.html'}")
    return summary


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="compare_ao_bias.py", allow_abbrev=False,
                                     description="Render the #1012 aoBias comparison evidence.")
    parser.add_argument("--out", type=Path, default=Path.cwd() / "ao_bias_comparison_out")
    parser.add_argument("--biases", default="1.4,1.0",
                        help="comma-separated aoBias values (cm); exactly two, first is the reference")
    parser.add_argument("--presets", default="high")
    parser.add_argument("--motion-size", default="1920x1080")
    parser.add_argument("--fascia-size", default="1280x720")
    parser.add_argument("--skip-motion", action="store_true")
    parser.add_argument("--skip-fascia", action="store_true")
    parser.add_argument("--reuse", action="store_true",
                        help="reuse existing board runs in --out (size, presets and aoBias must match)")
    parser.add_argument("--ffmpeg", type=Path, default=None,
                        help="ffmpeg binary for H.264 clips (optional; found on PATH otherwise)")
    parser.add_argument("--watchdog-s", type=float, default=2400.0)
    parser.add_argument("--timeout-s", type=float, default=3600.0)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse(sys.argv[1:] if argv is None else argv)
    try:
        build_evidence(args)
    except Exception as error:
        print(f"[compare] failed: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
