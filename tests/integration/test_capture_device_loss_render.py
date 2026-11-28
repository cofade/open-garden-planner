"""#809 on the real engine — render tier (``OGP_RENDER3D=1``; it opens a window behind
the others).

A capture during whose frame Qt reports a lost graphics device is ``CaptureIncomplete``,
never a picture; the host takes pictures again afterwards and counts the reset. The loss
is SIMULATED: Qt's own ``sceneGraphInvalidated`` signal, emitted inside the frame through
the host's real queued connection (``capture_device_loss_child.py`` says why a real one
is not forced here).

    OGP_RENDER3D=1 venv/Scripts/python.exe -m pytest -n 0 tests/integration/test_capture_device_loss_render.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from tests.integration.quick3d_render_support import REPO, render_env, render_tier

pytestmark = render_tier

CHILD = REPO / "tests" / "integration" / "capture_device_loss_child.py"


def test_a_capture_across_a_reported_device_loss_is_refused_and_the_host_goes_on(tmp_path: Path) -> None:
    proc = subprocess.run([sys.executable, str(CHILD)], env=render_env(tmp_path), cwd=REPO,
                          capture_output=True, text=True, timeout=600, check=False)
    assert proc.returncode == 0, proc.stderr[-3000:]
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    if "skipped" in result:
        return
    assert result["ready"] and result["ready_again"]
    assert result["control"] == [320, 180]
    assert str(result["lost"]).startswith("CaptureIncomplete"), result["lost"]
    assert result["resets"] == 1 and result["health_resets"] == 1
    assert result["after"] == [320, 180]
