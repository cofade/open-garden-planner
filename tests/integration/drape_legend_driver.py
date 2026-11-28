"""Render-tier driver of #808: the hours-of-sun drape through the tone curve.

One child process, the real engine: a decking-coloured slab on the plan ground, seen in
perspective under the High noon look, bare, under an OPAQUE drape of the ramp's colour at
a sun share of 0.25 (what the picture makes of an overlay colour), and under the drape as
the app draws it. Writes ``<out>/result.json`` and every frame as PNG. Run by
``test_drape_legend_render.py``; by hand::

    venv/Scripts/python.exe tests/integration/drape_legend_driver.py <out> [<qml dir>]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

#: the deck's albedo: lit by the High noon look it reads about as the board plan's decking
#: does (209, 181, 136); the board's own decking colour read 254 in red here - clipped
DECK_RGBA = (150, 125, 90, 255)
SHARE = 0.25


def main(out: Path, qml_dir: Path | None = None) -> int:
    from PyQt6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication(sys.argv)
    from open_garden_planner.core.heatmap_render import build_sun_lut
    from open_garden_planner.core.scene3d import (
        GroundSpec,
        Material,
        Params,
        Record,
        SunState,
        Transform,
    )
    from open_garden_planner.core.scene3d.drape import sun_hours_drape
    from open_garden_planner.core.scene3d.look import look_for
    from open_garden_planner.core.shade_aggregation import HeatmapGrid
    from open_garden_planner.ui.view3d.quick3d import selftest
    from open_garden_planner.ui.view3d.quick3d.offscreen import render_records
    from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

    out.mkdir(parents=True, exist_ok=True)
    size = (320, 240)
    width, depth = 800.0, 600.0
    ground = GroundSpec(width, depth)
    sun = SunState(elevation_deg=60.0, azimuth_deg=180.0)
    look = look_for(sun, "high")
    view = PerspectiveShot(eye=(400.0, -200.0, 500.0), target=(400.0, 300.0, 0.0), fov_deg=40.0)
    half_w, half_d = 300.0, 200.0
    deck = Record(item_id="deck", kind="SELFTEST", shape="rectangle",
                  footprints=(((-half_w, -half_d), (half_w, -half_d), (half_w, half_d),
                               (-half_w, half_d)),),
                  transform=Transform(east_cm=400.0, north_cm=300.0),
                  material=Material("SELFTEST", fill_rgba=DECK_RGBA), height_cm=2.0,
                  params=Params({"seed": "deck", "material_kind": "vc"}))
    grid = HeatmapGrid(0.0, 0.0, 50.0, cols=16, rows=12)
    minutes = np.full((12, 16), SHARE * 600.0)
    lut = build_sun_lut()
    opaque = lut.copy()
    opaque[:, 3] = 255
    legend = lut[int(round(SHARE * (len(lut) - 1)))]
    result: dict[str, object] = {"legend": [int(v) for v in legend[:3]],
                                 "legend_alpha": float(legend[3]) / 255.0, "qt_errors": 0}

    def frame(name: str, overlays: dict | None) -> np.ndarray:
        rendered = render_records({"deck": deck}, shot=view, sun=sun, ground=ground, size=size,
                                  registry=selftest.registry(), look=look, overlays=overlays,
                                  qml_dir=qml_dir)
        rendered.image.save(str(out / f"{name}.png"))
        result["qt_errors"] = int(result["qt_errors"]) + int(
            rendered.qt.get("counts", {}).get("error", 0))
        return rendered.rgba()[..., :3].astype(np.float64)

    def centre(rgb: np.ndarray) -> list[float]:
        h, w = rgb.shape[:2]
        patch = rgb[int(h * 0.45):int(h * 0.55), int(w * 0.40):int(w * 0.60)]
        return [float(v) for v in patch.reshape(-1, 3).mean(axis=0)]

    result["bare"] = centre(frame("bare", None))
    result["opaque"] = centre(frame("opaque", {"drape": sun_hours_drape(minutes, grid, 600.0, opaque)}))
    result["drape"] = centre(frame("drape", {"drape": sun_hours_drape(minutes, grid, 600.0, lut)}))
    # the fit was made at noon's exposure (0.85): the same opaque drape under the night look
    # (exposure 2.4) - is the curve's gain the exposure's, or the curve's own?
    sun = SunState(elevation_deg=-12.0, azimuth_deg=320.0)
    look = look_for(sun, "high")
    result["night_exposure"] = float(look.mood.exposure)
    result["opaque_night"] = centre(frame("opaque_night", {"drape": sun_hours_drape(minutes, grid, 600.0, opaque)}))
    (out / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scripts.quiet_windows import keep_windows_behind

    keep_windows_behind()  # run by hand: no start-up hook did this
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else None))
