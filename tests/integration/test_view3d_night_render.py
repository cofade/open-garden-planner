"""The night of the plan's own moon on the real engine (#806) — render tier.

Opt-in (``OGP_RENDER3D=1``; it opens windows on the desktop). The default tier pins the
design GPU-free: the moon's position and phase against published numbers
(``test_lunar.py``), the plan frame, the moonlight, the night sky's data and twilight's
fall (``test_scene3d_night_sky.py``), the lit windows' parts (``test_scene3d_l4_buildings``)
and the switch end to end (``test_windows_lit_at_night.py``). Here the ENGINE answers the
issue's decisions, through the production Beauty Board's ``--night`` phase
(``render_beauty_board.py``, ``NIGHT_CASES``) on the bench plan:

- decision 3: through the board's night camera — where the 3D survey read the meadow at
  (25, 47, 28) under a (15, 26, 28) sky — the open meadow stays under the sky's luma on
  every night, a high full moon included, and a new-moon night is still readable
  (``MIN_MOONLESS_MEADOW``); at eye level too (the horizon camera's 5-40 % sky band
  against its 62-95 % meadow band), since #806's painted-sky horizon curve
  (``NIGHT_SKY_CURVE`` 0.45, mixed through twilight);
- decision 2: the disc shows where the moon is, lit by its phase on the side that faces
  the sun (``lit_share`` against the illuminated fraction; ``lit_towards_sun``); stars
  show on a clear night, fewer under a bright moon;
- decision 4: "windows lit at night" warms the buildings' windows, and nothing else.

    # Windows (Git Bash) - one board at a time
    OGP_RENDER3D=1 venv/Scripts/python.exe -m pytest -n 0 tests/integration/test_view3d_night_render.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

import pytest

from tests.integration.quick3d_render_support import (
    REPO,
    keep_artifacts,
    render_alone,
    render_env,
    render_tier,
)

pytestmark = [
    *render_tier,
    render_alone("renders the Beauty Board's night phase"),
]

BOARD = REPO / "scripts" / "render_beauty_board.py"
TIMEOUT_S = 1500
SIZE = "1280x720"

# ── the bounds, each with what was measured (RTX 4070, High, 1280 x 720) ─────────────
#: Decision 3: the open meadow's mean luma under the sky's, every night. Base (the
#: spike's fixed moon): the meadow 1.5-2.5x the sky (24-46 under 16-20). Branch: 0.21-0.59
#: (4.4-16.9 under 21.5-30.8).
MAX_MEADOW_OVER_SKY = 0.75
#: #806's 2026-12-10 eye-level correction: at eye level (the horizon camera, 1280 x 720
#: high run) the meadow is 0.37-0.95 of the sky's luma across all nine nights (with the
#: day curve 0.09: brighter than the sky on five, 1.2-1.8; at 0.35 the June new moon read
#: 1.01 at 1280 x 720, hence 0.45). The bound asks for strictly under the sky at every
#: night.
MAX_EYE_MEADOW_OVER_SKY = 1.0
#: The readability floor: a new-moon night's open meadow is never black — #953's own
#: definition of black is 3 codes or less. Branch: 4.4 on the December new moon (the
#: season's darkest grass tint; the lawn and the house read clearly), 14.0 in June.
MIN_MOONLESS_MEADOW = 3.5
#: The disc's lit pixels against the illuminated fraction (pixel edges and the
#: terminator's soft band on a ~19 px disc at 20° of field; branch: 0.05-0.09 off).
LIT_SHARE_TOLERANCE = 0.2
#: Stars on a moonless clear night, at least (branch: 371 in the eye-level sky band).
MIN_STARS = 100
#: The lit windows' warm pixels over the dark ones on the board's night camera, whose
#: December view shows three of the house's panes (bare trees): branch 160 against 0 —
#: the bound asks for half of it, so one pane hidden still passes and none lit fails.
MIN_WARM_WINDOW_PIXELS = 80


@pytest.fixture(scope="module")
def night(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    out = tmp_path_factory.mktemp("night")
    proc = subprocess.run(
        [sys.executable, str(BOARD), "--out", str(out), "--presets", "high", "--shots", "none",
         "--night", "--size", SIZE, "--watchdog-s", str(TIMEOUT_S - 60)],
        env=render_env(out), capture_output=True, text=True, timeout=TIMEOUT_S, cwd=REPO)
    keep_artifacts(out, proc)
    file = out / "metrics.json"
    metrics = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
    log = (out / "board.log").read_text(encoding="utf-8", errors="replace")[-2500:] if (
        out / "board.log").is_file() else "<no log>"
    assert proc.returncode == 0 and metrics.get("status") == "ok", (
        f"exit {proc.returncode}\n{proc.stderr[-2000:]}\n{log}")
    assert metrics["qt_messages"]["counts"]["error"] == 0, metrics["qt_messages"]
    assert metrics["qt_messages"]["counts"]["warning"] == 0, metrics["qt_messages"]
    return dict(metrics["night"]["high"])


def _cases(night: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {name: row for name, row in night.items() if name != "windows"}


def test_the_meadow_stays_under_the_sky_every_night(night: dict[str, Any]) -> None:
    for name, row in _cases(night).items():
        survey = row["survey"]
        assert survey["meadow_pixels"] > 20_000, (name, survey)     # the probe saw the meadow
        assert survey["meadow_luma"] < MAX_MEADOW_OVER_SKY * survey["sky_luma"], (name, survey)


def test_at_eye_level_the_meadow_stays_under_the_sky_every_night(night: dict[str, Any]) -> None:
    """#806 owner decision 2026-12-10: the eye-level sky band over the meadow (5-40 % of
    the rows) is brighter than the meadow band (62-95 %) on every reference night."""
    for name, row in _cases(night).items():
        horizon = row["horizon"]
        assert horizon["meadow_luma"] < MAX_EYE_MEADOW_OVER_SKY * horizon["sky_luma"], (
            name, horizon)
        assert horizon["stars"] >= MIN_STARS, (name, horizon)


def test_a_new_moon_night_is_dark_but_readable(night: dict[str, Any]) -> None:
    new, full = night["new_moon"], night["full_high"]
    for moonless in (new, night["new_moon_june"]):
        assert moonless["moon_elev"] < 0.0 and moonless["key_brightness"] == 0.0
        assert moonless["moon_travel"] is None
        assert moonless["survey"]["meadow_luma"] >= MIN_MOONLESS_MEADOW, moonless["survey"]
    assert full["survey"]["meadow_luma"] > new["survey"]["meadow_luma"] + 2.0


def test_the_disc_shows_its_phase_on_the_side_of_the_sun(night: dict[str, Any]) -> None:
    for name, row in _cases(night).items():
        if row["moon_elev"] < 5.0:
            assert "moon" not in row or row["moon_elev"] > 1.0, name
            continue
        moon = row["moon"]
        assert moon["disc_pixels"] > 0, (name, moon)
        assert abs(moon["lit_share"] - row["moon_k"]) < LIT_SHARE_TOLERANCE, (name, moon, row["moon_k"])
        if 0.1 < row["moon_k"] < 0.9:
            assert moon.get("lit_towards_sun") is True, (name, moon)


def test_stars_on_a_clear_night_and_fewer_under_a_bright_moon(night: dict[str, Any]) -> None:
    new, full = night["new_moon"]["horizon"], night["full_high"]["horizon"]
    assert new["stars"] >= MIN_STARS, new
    assert full["star_light"] < new["star_light"], (full, new)


def test_the_moon_turns_with_the_plans_north(night: dict[str, Any]) -> None:
    plain, turned = night["full_high"], night["full_high_north45"]
    assert (plain["moon_elev"], plain["moon_az"]) == (turned["moon_elev"], turned["moon_az"])
    assert plain["moon_travel"] != turned["moon_travel"]


def test_the_southern_moon_stands_in_the_north(night: dict[str, Any]) -> None:
    south = night["sydney_full"]
    assert south["moon_elev"] > 20.0 and south["moon_travel"][1] < 0.0, south   # travels southward


def test_lit_windows_glow_and_dark_ones_do_not(night: dict[str, Any]) -> None:
    windows = night["windows"]
    assert windows["buildings"] >= 1
    assert windows["lit"]["warm_pixels"] > windows["dark"]["warm_pixels"] + MIN_WARM_WINDOW_PIXELS, windows
