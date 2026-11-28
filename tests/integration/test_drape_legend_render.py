"""The hours-of-sun drape reads as its legend through the tone curve (#808) - render tier.

Qt blends a translucent material in scene-linear light before its filmic tone curve, and
the curve lifts an unlit colour: an opaque drape at a sun share of 0.25 read
(63, 122, 189) for its legend (52, 88, 141) on the board's noon shot, and a sunlit deck
under the drape turned lavender (Lab a* +4..+7 with b* -5..-7) where the 2D map's own
composite is a slate blue. ``overlay.frag`` now writes the radiance whose picture is the
legend colour and covers a quarter more (ADR-063 addendum). The truth view keeps the plain
blend (``test_view3d_analysis_render.py``).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from tests.integration.quick3d_render_support import REPO, render_env, render_tier

pytestmark = render_tier
DRIVER = Path(__file__).with_name("drape_legend_driver.py")


def _lab(rgb: list[float]) -> np.ndarray:
    c = np.asarray(rgb, dtype=np.float64) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = lin @ m.T / np.array([0.9505, 1.0, 1.089])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16.0 / 116.0)
    return np.array([116.0 * f[1] - 16.0, 500.0 * (f[0] - f[1]), 200.0 * (f[1] - f[2])])


@pytest.fixture(scope="module")
def measured(tmp_path_factory: pytest.TempPathFactory) -> dict:
    out = tmp_path_factory.mktemp("drape_legend")
    proc = subprocess.run(
        [sys.executable, str(DRIVER), str(out)], env=render_env(out), capture_output=True,
        text=True, timeout=600, cwd=REPO)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-3000:]
    data = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert data["qt_errors"] == 0, "a shader or QML error: the frames are not the scene"
    return data


def test_an_opaque_drape_shows_its_legend_colour(measured: dict) -> None:
    """Before #808 the picture made (63, 122, 189) of the legend (52, 88, 141)."""
    shown, legend = measured["opaque"], measured["legend"]
    assert max(abs(s - v) for s, v in zip(shown, legend, strict=True)) <= 12.0, (shown, legend)


def test_decking_under_the_drape_reads_as_the_2d_maps_composite(measured: dict) -> None:
    """The 2D map lays its colour over the deck in sRGB; the 3D drape now lands within
    10 Lab units of that composite (8.0; the plain blend read 14.0 on this slab, lavender)."""
    alpha, legend, bare = measured["legend_alpha"], measured["legend"], measured["bare"]
    composite = [(1.0 - alpha) * b + alpha * v for b, v in zip(bare, legend, strict=True)]
    distance = float(np.linalg.norm(_lab(measured["drape"]) - _lab(composite)))
    assert distance <= 10.0, (measured["drape"], composite, distance)
