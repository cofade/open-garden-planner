"""The 3D remote control on the real engine (#835, ADR-084 addendum) — render tier.

Opt-in (``OGP_RENDER3D=1``; it opens windows on the desktop). The default tier pins every
decision around the tools on a stand-in engine (``test_agent_3d_control.py``); here the
real Qt Quick 3D engine answers the one thing a stand-in cannot: that the operations an agent
calls take a plan that only shows its 2D plan to a running 3D view, take a photo of the size
asked for and record a short tour into a real MP4 file, without the call waiting for it.

    OGP_RENDER3D=1 venv/Scripts/python.exe -m pytest -n 0 tests/integration/test_agent_3d_control_render.py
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

pytestmark = render_tier

DRIVER = REPO / "tests" / "integration" / "view3d_control_driver.py"
TIMEOUT_S = 840


def drive(tmp_path: Path, scenario: str) -> dict[str, Any]:
    out = tmp_path / scenario
    out.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [sys.executable, str(DRIVER), "--out", str(out), "--scenario", scenario, "--limit-s", "780"],
        env=render_env(out), capture_output=True, text=True, timeout=TIMEOUT_S, cwd=REPO)
    keep_artifacts(out, proc)
    result_path = out / "result.json"
    assert result_path.is_file(), f"exit {proc.returncode}\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}"
    result: dict[str, Any] = json.loads(result_path.read_text(encoding="utf-8"))
    assert "failed" not in result, result.get("trace", result.get("failed"))
    assert proc.returncode == 0
    return result


def test_an_agent_opens_3d_switches_an_overlay_saves_a_photo_and_records_a_tour(
        tmp_path: Path) -> None:
    """The issue's acceptance: the mode switch reaches 'running', one analysis switch, one
    photo of the expected pixel size, and a three-second tour that produces a file."""
    from PyQt6 import QtMultimedia  # noqa: F401 - the tier needs the module to read a video back

    result = drive(tmp_path, "control")
    assert result["before"] == {"mode": "plan", "engine_state": "not_started", "blocker": "not_open"}
    assert result["mode"] == "split" and result["tab_after_switch"] == 0, "the Garden Plan tab came back"
    assert result["settled"], "the 3D view reached a state a picture can be taken in"
    assert result["running"] == {"engine_state": "running", "picture_ready": True, "mode": "split"}
    assert result["overlay"] == "shadows" == result["overlay_in_engine"]
    photo = result["photo"]
    assert photo["size"] == [1920, 1080] == photo["reported"] and not photo["flat"], photo
    assert result["returned_at_once"] and result["started"] and result["frames_asked"] == 90
    assert result["during"]["recording"] and result["during"]["recording_to_file"]
    assert result["during"]["blocker"] == "recording" and result["during"]["frames_total"] == 90
    assert result["over"], "the recording ended"
    assert result["last"]["outcome"] == "finished" and result["last"]["frames_written"] == 90
    video = result["video"]
    assert video["size"] == [1280, 720] and video["frames"] == 90 and not video["error"], video
    assert not result["part_left"]
