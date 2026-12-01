"""The 3D remote control's render driver reads its photo back without a crash (#835).

``view3d_control_driver.py`` read the saved 1080p photo with a chained
``image.convertToFormat(...).constBits().asstring(...)``: the converted QImage was a
temporary, freed as soon as ``constBits()`` returned, and ``asstring`` then read freed
memory. On the render tier that was an access violation (exit 0xC0000005) before
``result.json`` was written. The read needs no GPU, so it is pinned here, in a child
process: a native crash fails this test instead of taking the test run down.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from PyQt6.QtGui import QColor, QImage

REPO = Path(__file__).resolve().parents[2]

_CHILD = """
import json, sys
from pathlib import Path
from PyQt6.QtGui import QGuiApplication
app = QGuiApplication(sys.argv[:1])
from tests.integration.view3d_control_driver import read_photo
print(json.dumps([read_photo(Path(p)) for p in sys.argv[1:]]))
"""


def _png(path: Path, *, flat: bool) -> Path:
    image = QImage(1920, 1080, QImage.Format.Format_ARGB32)
    image.fill(QColor(128, 128, 128))   # "flat": every channel of every pixel alike
    if not flat:
        for x in range(0, 1920, 7):
            image.setPixelColor(x, x % 1080, QColor(250, 250, 250))
    assert image.save(str(path))
    return path


def test_the_driver_reads_a_1080p_photo_back_in_a_child_without_crashing(
        qtbot, tmp_path: Path) -> None:
    detailed = _png(tmp_path / "detailed.png", flat=False)
    flat = _png(tmp_path / "flat.png", flat=True)
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen",
           "PYTHONPATH": os.pathsep.join([str(REPO / "src"), str(REPO)])}
    proc = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", _CHILD, str(detailed), str(flat),
         str(tmp_path / "missing.png")],
        env=env, cwd=REPO, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, f"exit {proc.returncode}\n{proc.stderr[-3000:]}"
    answers = json.loads(proc.stdout.strip().splitlines()[-1])
    assert answers == [{"size": [1920, 1080], "flat": False},
                       {"size": [1920, 1080], "flat": True},
                       {"size": [0, 0], "flat": True}]
