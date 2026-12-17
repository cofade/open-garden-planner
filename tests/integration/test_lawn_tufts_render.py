"""Lawn blades gather into tufts without changing the rendered lawn (#1246) - render tier.

Opt-in (``OGP_RENDER3D=1``). The driver (``lawn_tufts_render_driver.py``) renders two
paired runs on a real engine from its own synthetic 10 x 8 m plan with one planted lawn:
production (the ordinary cached sward) and control (``surfaces._tufts`` neutralised, the
same roots and drawn values ungrouped). Both render ten 640 x 360 High-preset frames of a
ten-second low grazing move (25 cm a frame) and measure the lawn directly through a mask
of the lawn rectangle on the camera's ground hits:

- still luma, luma spread and mean local std over ~108,000 planted lawn pixels;
- temporal flicker of fixed lawn points seen in three frames running
  (``board_probes.track_luma`` / ``temporal_noise``): zigzag RMS and mean step;
- the seam at the lawn's east edge: the largest adjacent luma step across a 120 cm ground
  profile straddling the boundary;
- moving cost: the per-frame host open median and total render seconds (recorded, not
  gated as a timing assertion; cached-move cost is separately unchanged and pinned by the
  unit test, and the live pan bound is ``test_view3d_workspace_render.py``).

Measured on RTX 4070 / D3D11, 2026-12-16: still mean luma 197.449 vs 197.466, local std
10.942 vs 10.953, zigzag RMS 2.440 vs 2.413, mean step 2.683 vs 2.666, seam max step
4.582 vs 4.901. The bounds below let grouping stay within 15 % of the ungrouped shimmer
and seam while requiring the lawn to remain visibly textured and unchanged in mean luma.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from tests.integration.quick3d_render_support import (
    REPO,
    keep_artifacts,
    render_env,
    render_tier,
)

pytestmark = [*render_tier]

DRIVER = Path(__file__).resolve().with_name("lawn_tufts_render_driver.py")
TIMEOUT_S = 600


def _run(arm: str, out: Path) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
    out.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [sys.executable, str(DRIVER), "--out", str(out), "--arm", arm],
        env=render_env(out), capture_output=True, text=True, timeout=TIMEOUT_S, cwd=REPO,
    )
    file = out / "result.json"
    result = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
    keep_artifacts(out, proc)
    return proc, result


def _ok(proc: subprocess.CompletedProcess[str], result: dict[str, Any], arm: str) -> None:
    assert proc.returncode == 0 and result.get("status") == "ok", (
        arm, proc.returncode, result, proc.stderr[-1500:], proc.stdout[-1500:]
    )
    assert result["qt"]["errors"] == [] and result["qt"]["warnings"] == [], result["qt"]


def test_lawn_tufts_keep_still_luma_seam_and_shimmer_within_bounds(tmp_path: Path) -> None:
    prod_proc, prod = _run("production", tmp_path / "production")
    _ok(prod_proc, prod, "production")
    control_proc, control = _run("control", tmp_path / "control")
    _ok(control_proc, control, "control")

    still_p, still_c = prod["still_lawn"], control["still_lawn"]
    assert still_p["pixels"] == still_c["pixels"] > 50_000, (still_p, still_c)
    assert still_p["local_std"] > 5.0, still_p
    assert abs(still_p["luma_mean"] - still_c["luma_mean"]) <= 0.5, (still_p, still_c)
    assert abs(still_p["luma_std"] - still_c["luma_std"]) <= 0.25, (still_p, still_c)
    assert still_p["local_std"] >= still_c["local_std"] * 0.95, (still_p, still_c)

    track_p, track_c = prod["track"], control["track"]
    assert track_p["points"] >= 3000 and track_c["points"] == track_p["points"]
    assert track_p["zigzag_rms"] <= track_c["zigzag_rms"] * 1.15 + 0.05, (track_p, track_c)
    assert track_p["step_mean"] <= track_c["step_mean"] * 1.15 + 0.05, (track_p, track_c)

    seam_p, seam_c = prod["seam"], control["seam"]
    assert seam_p["max_step"] <= seam_c["max_step"] * 1.15 + 0.25, (seam_p, seam_c)
    assert prod["graphics"] and prod["graphics"].get("api"), prod["graphics"]
