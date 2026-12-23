"""The engine-side half of the FOLIAGE render tier (#800 wind, #805 leaf stripes) — not a
test module.

``test_view3d_foliage_render.py`` starts this file with a real window system: the family
garden on a SHOWN host with its forged plants and a sky, pictures through
``Quick3DHost.capture`` — the tour's path, whose wind clock is computed per frame
(``core.camera_path``: ``WIND_START_S + index / fps``), so a frame index is a picture.

    python tests/integration/view3d_foliage_driver.py --out <dir> --scenario <name> [--arg k=v …]

The driver only DOES engine things and writes raw answers to ``result.json`` (and frames
as PNGs); the tests judge. It installs no Qt message handler (it shows windows).

Scenarios:

``sequence``  for a tree (the 9.5 m birch, about 11 m out), a shrub (the 1.7 m lilac,
              5 m) and a herb (a 60 cm basil, 3 m): the subject's own pixels (the frame
              against the subject drawn as an empty screen door), the frame at rest
              (clock 0), and ``seconds`` of frames at each of ``fps`` from the tour's
              wind start. Per frame the translation of the plant's upper part against
              the first frame (Lucas-Kanade on its own pixels) and the mean change of
              its pixels from the frame before; the same frame index twice. Argument
              ``qml``: a scene directory to load instead of the package's (the tests'
              copy whose sway is multiplied by 0).
``shadow``    the birch from above at a 35° sun in a wind ``gain`` x the look's: the
              ground beside the crown at two clock values — its shadow must move with it.
``stripes``   #805: the cherry's crown backlit at golden hour on ``presets``: the stripe
              share inside its flat leaves (``stripe_share``) in the look, with ambient
              occlusion off (the floor) and, the control, with the look's AO bias at 0.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import platform
import sys
import time
import traceback
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

REPO = Path(__file__).resolve().parents[2]
if __name__ == "__main__":  # run as a script: make this checkout's code importable
    for entry in (str(REPO / "src"), str(REPO)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    from scripts.quiet_windows import keep_windows_behind

    keep_windows_behind()  # run by hand: no start-up hook did this

PLAN = REPO / "src" / "open_garden_planner" / "resources" / "examples" / "family-garden.ogp"
DAY = date(2026, 6, 21)
#: The tour's wind start (``core.camera_path.WIND_START_S``): the sway is in full swing.
WIND_START_S = 10.0
#: The camera's sun: behind the camera, high enough to light the crowns from the front.
SUN = (40.0, 220.0)
#: subject: (item id prefix, distance cm, eye height cm, camera azimuth from the plant,
#: aim at this share of the plant's height, vertical field of view)
SUBJECTS: dict[str, tuple[str, float, float, float, float, float]] = {
    "tree": ("2d451f98", 1100.0, 250.0, 200.0, 0.62, 46.0),     # birch, 9.5 m
    "shrub": ("b79009a0", 500.0, 170.0, 110.0, 0.55, 40.0),     # lilac, 1.74 m
    "herb": ("77305f4c", 300.0, 160.0, 200.0, 0.5, 40.0),       # basil, 60 cm (raised bed)
}
#: The upper share of a plant's pixels the sway is read on (the top moves most).
TOP_SHARE = 0.45


class Context:
    def __init__(self, out: Path, log: Any, arguments: dict[str, str]) -> None:
        self.out, self.log, self.arguments = out, log, arguments

    def save(self, name: str, pixels: np.ndarray) -> str:
        from PyQt6.QtGui import QImage

        height, width = pixels.shape[:2]
        image = QImage(np.ascontiguousarray(pixels).data, width, height, 3 * width,
                       QImage.Format.Format_RGB888).copy()
        path = self.out / f"{name}.png"
        if not image.save(str(path)):
            raise RuntimeError(f"could not write {path}")
        return path.name


class Garden:
    """The family garden on a shown host, its plants forged, its sky built."""

    def __init__(self, ctx: Context, size: tuple[int, int], preset: str,
                 sun: tuple[float, float] = SUN, wind_gain: float = 1.0) -> None:
        from open_garden_planner.core import ProjectManager
        from open_garden_planner.core.phenology import evaluate_phenology_for_records
        from open_garden_planner.core.plant_forge import ForgeCache
        from open_garden_planner.core.scene3d import GroundSpec, SceneSync, SunState
        from open_garden_planner.core.scene3d.builders import production_registry
        from open_garden_planner.core.scene3d.look import look_for
        from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
        from open_garden_planner.ui.view3d.forge_worker import ForgeWorker
        from open_garden_planner.ui.view3d.quick3d.adapter import Quick3DSink
        from open_garden_planner.ui.view3d.quick3d.host import Quick3DHost
        from open_garden_planner.ui.view3d.snapshot import snapshot_records

        self.size = size
        scene = CanvasScene()
        manager = ProjectManager()
        manager.load(scene, PLAN)
        rect = scene.sceneRect()
        latitude = float((manager.location or {}).get("latitude", 52.52))
        self.records = snapshot_records(scene, DAY)
        seasons = evaluate_phenology_for_records(tuple(self.records.values()), DAY,
                                                 latitude_deg=latitude)
        qml = ctx.arguments.get("qml")
        self.host = Quick3DHost((640, 360), log=ctx.log, **({"qml_dir": Path(qml)} if qml else {}))
        self.host.show()
        if not self.host.wait_ready(20.0):
            state = self.host.state.value
            self.host.close()
            raise RuntimeError(f"the shown host did not become live (state {state})")
        sink = Quick3DSink(self.host)
        sync = SceneSync(sink, production_registry())
        sun_state = SunState(*sun)
        sync.apply(self.records, sun=sun_state, ground=GroundSpec(float(rect.width()), float(rect.height())))
        self.host.set_plant_seasons(seasons)
        worker = ForgeWorker(sink, cache=ForgeCache(), season_sink=self.host.set_plant_seasons)
        worker.submit_snapshot(self.records.values(), plan_date=DAY, latitude_deg=latitude)
        worker.drain()
        worker.shutdown()
        look = look_for(sun_state, preset)
        if wind_gain != 1.0:
            look = replace(look, wind_strength=look.wind_strength * wind_gain)
        self.look = look
        self.host.set_look(look)
        if not self.host.is_software_adapter():
            self.host.set_sky(look.sky)

    def record(self, prefix: str) -> Any:
        return next(record for item_id, record in self.records.items() if item_id.startswith(prefix))

    def camera(self, subject: str) -> tuple[tuple[float, float, float], tuple[float, float, float], float]:
        prefix, distance, eye_height, azimuth, aim, fov = SUBJECTS[subject]
        record = self.record(prefix)
        t, height = record.transform, float(record.height_cm)
        a = math.radians(azimuth)
        eye = (t.east_cm + distance * math.sin(a), t.north_cm + distance * math.cos(a),
               t.base_cm + eye_height)
        return eye, (t.east_cm, t.north_cm, t.base_cm + aim * height), fov

    def capture(self, camera: Any, wind_s: float) -> np.ndarray:
        from open_garden_planner.ui.view3d.quick3d.offscreen import image_rgba
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        if self.host._camera_scene is None:  # noqa: SLF001 - a capture needs a camera to put back
            self.host.set_camera(*camera)
        image = self.host.capture(self.size, PerspectiveShot(*camera), wind_time_s=wind_s)
        return np.asarray(image_rgba(image)[..., :3])

    def mask(self, prefix: str, camera: Any) -> np.ndarray:
        """The subject's own pixels: the frame against the subject as an empty screen door
        (which keeps its shadow, so the mask holds the plant and nothing it casts)."""
        full = self.capture(camera, 0.0)
        self.host.set_faded_items({self.record(prefix).item_id}, 0.0)
        faded = self.capture(camera, 0.0)
        self.host.set_faded_items(set(), 1.0)
        return np.abs(full.astype(np.int16) - faded.astype(np.int16)).max(axis=2) > 10

    def close(self) -> bool:
        from PyQt6 import sip
        from PyQt6.QtCore import QCoreApplication, QEvent

        view = self.host._view  # noqa: SLF001 - the native window must die, not just the Python host
        self.host.close()
        # Run deferred Qt destruction while the app, watchdog and diagnostics
        # are still alive, before Python starts tearing down the process (#893).
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        QCoreApplication.processEvents()
        if not sip.isdeleted(view):
            raise RuntimeError("the foliage capture window survived deferred deletion")
        return True


def luma(rgb: np.ndarray) -> np.ndarray:
    p = rgb.astype(np.float32)
    return np.asarray(0.299 * p[..., 0] + 0.587 * p[..., 1] + 0.114 * p[..., 2], dtype=np.float64)


def linear_luma(rgb: np.ndarray) -> np.ndarray:
    """Rec. 709 linear luminance from an sRGB 8-bit frame (#1237)."""
    c = rgb.astype(np.float64) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return lin[..., 0] * 0.2126 + lin[..., 1] * 0.7152 + lin[..., 2] * 0.0722


def _erode(mask: np.ndarray, steps: int = 1) -> np.ndarray:
    """8-neighbour binary erosion by ``steps`` pixels (false outside the frame)."""
    out = mask.astype(bool).copy()
    for _ in range(max(0, int(steps))):
        p = np.pad(out, 1, mode="constant", constant_values=False)
        nxt = p[1:-1, 1:-1].copy()
        for dy in (0, 1, 2):
            for dx in (0, 1, 2):
                nxt &= p[dy:dy + out.shape[0], dx:dx + out.shape[1]]
        out = nxt
    return out


def mask_stats(rgb: np.ndarray, mask: np.ndarray, rim_steps: int = 3) -> dict[str, Any]:
    """Fixed-view linear-luminance statistics of a masked region (#1237)."""
    m = mask.astype(bool)
    lum = linear_luma(rgb)
    total = int(m.sum())
    if total == 0:
        return {"mask_px": 0}
    vals = lum[m]
    interior = _erode(m, rim_steps)
    if int(interior.sum()) < max(24, total // 20):
        interior = _erode(m, 1)
    rim = m & ~interior
    clipped = (rgb.astype(np.int16).max(axis=-1) >= 252)
    high = float(np.percentile(vals, 90))
    low = float(np.percentile(vals, 10))
    out: dict[str, Any] = {
        "mask_px": total,
        "luma_mean": round(float(vals.mean()), 5),
        "luma_std": round(float(vals.std()), 5),
        "contrast": round(high - low, 5),
        "clipped": round(float(clipped[m].mean()), 5),
        "rim_px": int(rim.sum()),
        "interior_px": int(interior.sum()),
    }
    if int(rim.sum()):
        out["rim_luma"] = round(float(lum[rim].mean()), 5)
    if int(interior.sum()):
        out["interior_luma"] = round(float(lum[interior].mean()), 5)
    return out


def _box(a: np.ndarray) -> np.ndarray:
    pad = np.pad(a, 1, mode="edge")
    return sum(pad[dy:dy + a.shape[0], dx:dx + a.shape[1]] for dy in range(3) for dx in range(3)) / 9.0


def _bilinear(img: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    h, w = img.shape
    x = np.clip(x, 0, w - 1.001)
    y = np.clip(y, 0, h - 1.001)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - x0, y - y0
    return ((1 - fx) * (1 - fy) * img[y0, x0] + fx * (1 - fy) * img[y0, x0 + 1]
            + (1 - fx) * fy * img[y0 + 1, x0] + fx * fy * img[y0 + 1, x0 + 1])


def translation(ref: np.ndarray, cur: np.ndarray, mask: np.ndarray) -> tuple[float, float]:
    """The (dx, dy) in px that maps ``ref`` onto ``cur`` over ``mask``: iterative
    Lucas-Kanade on lightly blurred luma — the dominant motion of those pixels."""
    a, b = _box(ref), _box(cur)
    gy, gx = np.gradient(a)
    ys, xs = np.nonzero(mask)
    gxm, gym = gx[ys, xs], gy[ys, xs]
    m = np.array([[np.sum(gxm * gxm), np.sum(gxm * gym)], [np.sum(gxm * gym), np.sum(gym * gym)]])
    inverse = np.linalg.inv(m)
    dx = dy = 0.0
    for _ in range(12):
        error = _bilinear(b, xs + dx, ys + dy) - a[ys, xs]
        step = inverse @ np.array([np.sum(gxm * error), np.sum(gym * error)])
        dx, dy = dx - float(step[0]), dy - float(step[1])
        if abs(step[0]) + abs(step[1]) < 1e-4:
            break
    return dx, dy


def scenario_sequence(ctx: Context) -> dict[str, Any]:
    width, height = (int(v) for v in ctx.arguments.get("size", "640x360").split("x"))
    seconds = float(ctx.arguments.get("seconds", "2"))
    rates = [int(v) for v in ctx.arguments.get("fps", "30,60").split(",")]
    subjects = ctx.arguments.get("subjects", "tree,herb").split(",")
    garden = Garden(ctx, (width, height), ctx.arguments.get("preset", "medium"))
    out: dict[str, Any] = {"size": [width, height], "seconds": seconds, "rates": rates,
                           "api": garden.host.graphics_api(), "software": garden.host.is_software_adapter()}
    try:
        for subject in subjects:
            camera = garden.camera(subject)
            prefix = SUBJECTS[subject][0]
            record = garden.record(prefix)
            mask = garden.mask(prefix, camera)
            ys = np.nonzero(mask)[0]
            top = mask.copy()
            top[int(ys.min() + TOP_SHARE * (ys.max() - ys.min())):, :] = False
            rest = garden.capture(camera, 0.0)
            row: dict[str, Any] = {
                "camera": camera, "height_cm": float(record.height_cm),
                "distance_cm": math.dist(camera[0], camera[1]), "fov_deg": camera[2],
                "mask_px": int(mask.sum()), "top_px": int(top.sum()),
                "rest": ctx.save(f"{subject}_rest", rest), "rest_digest": int(rest.astype(np.int64).sum()),
            }
            first = garden.capture(camera, WIND_START_S + 17 / 30.0)
            garden.capture(camera, WIND_START_S + 1.0)
            again = garden.capture(camera, WIND_START_S + 17 / 30.0)
            row["repeat_max_diff"] = int(np.abs(first.astype(np.int16) - again.astype(np.int16)).max())
            for fps in rates:
                # one frame at a time against the first and the one before (a sequence of
                # 1080p frames held at once would cost hundreds of MB on a shared machine)
                first_luma = previous = luma(garden.capture(camera, WIND_START_S))
                moves, change = [(0.0, 0.0)], []
                for index in range(1, int(round(seconds * fps)) + 1):
                    frame = luma(garden.capture(camera, WIND_START_S + index / fps))
                    moves.append(translation(first_luma, frame, top))
                    change.append(float(np.abs(frame - previous)[mask].mean()))
                    previous = frame
                row[f"fps{fps}"] = {"dx": [round(m[0], 4) for m in moves], "dy": [round(m[1], 4) for m in moves],
                                    "change": [round(c, 4) for c in change]}
            out[subject] = row
            ctx.log("sequence", subject=subject, mask=row["mask_px"], repeat=row["repeat_max_diff"])
    finally:
        out["window_destroyed"] = garden.close()
    return out


def scenario_shadow(ctx: Context) -> dict[str, Any]:
    """The birch's shadow seen from above at a 35° sun in a wind ``gain`` x the look's:
    every plant's own pixels masked out (each drawn as an empty screen door, which keeps
    its shadow), the ground changes between two clock values only if the shadow pass sways
    the crowns as the colour pass does. Argument ``qml``: the tests' control copy whose
    shadow pass skips the sway."""
    from open_garden_planner.core.plant_art import PLANT_KINDS

    gain = float(ctx.arguments.get("gain", "20"))
    garden = Garden(ctx, (640, 360), ctx.arguments.get("preset", "medium"), sun=(35.0, 180.0),
                    wind_gain=gain)
    try:
        t = garden.record(SUBJECTS["tree"][0]).transform
        # the shadow of the birch's crown (3 - 9.5 m) at a 35° sun from the south falls
        # 4 - 14 m north of its trunk: the camera looks down on it from the south
        camera = ((t.east_cm, t.north_cm - 300.0, 1500.0), (t.east_cm, t.north_cm + 800.0, 0.0), 50.0)
        full = garden.capture(camera, 0.0)
        plants = {item_id for item_id, record in garden.records.items() if record.kind in PLANT_KINDS}
        garden.host.set_faded_items(plants, 0.0)
        empty = garden.capture(camera, 0.0)
        garden.host.set_faded_items(set(), 1.0)
        mask = np.abs(full.astype(np.int16) - empty.astype(np.int16)).max(axis=2) > 6
        grown = mask.copy()       # two pixels round every plant: its edge moves too
        for axis in (0, 1):
            for shift in (-2, -1, 1, 2):
                grown |= np.roll(mask, shift, axis=axis)
        frames = {wind: garden.capture(camera, wind) for wind in (11.0, 12.3)}
        out: dict[str, Any] = {"gain": gain, "plant_px": int(grown.sum()),
                               "rest": ctx.save("shadow_rest", full)}
        for wind, frame in frames.items():
            diff = np.abs(frame.astype(np.int16) - full.astype(np.int16)).max(axis=2)
            out[f"t{wind}"] = {"ground_changed_px": int(((diff > 12) & ~grown).sum()),
                               "plants_changed_px": int(((diff > 12) & grown).sum()),
                               "file": ctx.save(f"shadow_{wind}", frame)}
        return out
    finally:
        garden.close()


#: Where a flat leaf's interior has no edge: the luma range of its 5 x 5 neighbourhood.
STRIPE_EDGE = 14.0
#: The backlit crown of #805: the family garden's cherry, the board's golden-hour sun.
STRIPE_SUBJECT, STRIPE_SUN = "8e0b1e77", (15.2, 286.0)


def _box_range(a: np.ndarray, r: int) -> np.ndarray:
    pad = np.pad(a, r, mode="edge")
    windows = [pad[dy:dy + a.shape[0], dx:dx + a.shape[1]] for dy in range(2 * r + 1)
               for dx in range(2 * r + 1)]
    return np.max(windows, axis=0) - np.min(windows, axis=0)


def stripe_share(rgb: np.ndarray, mask: np.ndarray) -> float:
    """A flat-shaded micro-leaf is ONE colour over its interior (the Low preset shows it):
    the share of interior pixels (no edge in their 5 x 5 neighbourhood) whose luma leaves
    its 3 x 3 mean by more than 1.5 levels — ambient occlusion's diagonal bands (#805)."""
    lum = luma(rgb)
    interior = (_box_range(lum, 2) <= STRIPE_EDGE) & mask
    residual = np.abs(lum - _box(lum))[interior]
    return float((residual > 1.5).mean())


def scenario_stripes(ctx: Context) -> dict[str, Any]:
    width, height = (int(v) for v in ctx.arguments.get("size", "1280x720").split("x"))
    presets = ctx.arguments.get("presets", "high,ultra").split(",")
    garden = Garden(ctx, (width, height), presets[0], sun=STRIPE_SUN)
    out: dict[str, Any] = {"size": [width, height]}
    try:
        from open_garden_planner.core.scene3d import SunState
        from open_garden_planner.core.scene3d.look import look_for

        record = garden.record(STRIPE_SUBJECT)
        t, plant = record.transform, float(record.height_cm)
        distance = max(500.0, 1.15 * plant)

        def view_camera(azimuth_deg: float) -> tuple[Any, ...]:
            a = math.radians(azimuth_deg)
            return ((t.east_cm + distance * math.sin(a), t.north_cm + distance * math.cos(a),
                     t.base_cm + 0.35 * plant),
                    (t.east_cm, t.north_cm, t.base_cm + 0.62 * plant), 40.0)

        cameras = {
            "back": view_camera(STRIPE_SUN[1] + 180.0 + 15.0),   # looking INTO the sun
            "front": view_camera(STRIPE_SUN[1] + 15.0),          # sun behind the camera
            "grazing": view_camera(STRIPE_SUN[1] + 90.0 + 15.0),  # sun from the side
        }
        camera = cameras["back"]
        masks = {name: garden.mask(STRIPE_SUBJECT, cam) for name, cam in cameras.items()}
        mask = masks["back"]
        bounds = {}
        for name, vm in masks.items():
            ys, xs = np.nonzero(vm)
            bounds[name] = (slice(ys.min(), ys.max() + 1), slice(xs.min(), xs.max() + 1))
        root = garden.host._root   # noqa: SLF001 - the probe's two overrides, put back by set_look
        for preset in presets:
            look = look_for(SunState(*STRIPE_SUN), preset)
            row: dict[str, Any] = {"ao_bias_cm": look.atmosphere.ao_bias_cm}
            frames: dict[str, np.ndarray] = {}
            for label in ("look", "no_ao", "bias0"):
                garden.host.set_look(look)
                if label == "no_ao":
                    root.setProperty("ambientOcclusion", False)
                elif label == "bias0":
                    root.setProperty("aoBias", 0.0)
                frame = garden.capture(camera, 0.0)
                frames[label] = frame
                row[label] = round(stripe_share(frame, mask), 4)
                ctx.save(f"stripes_{preset}_{label}", frame[bounds["back"]])
            garden.host.set_look(look)
            # #1237: front, grazing and back light with AO on and disabled; fixed-view
            # linear luminance, contrast, clipped pixels and leaf-free control.
            views: dict[str, Any] = {}
            back_views: dict[str, Any] = {}
            for label in ("look", "no_ao"):
                stats = mask_stats(frames[label], mask)
                stats["stripe"] = round(stripe_share(frames[label], mask), 4)
                back_views[label] = stats
            views["back"] = back_views
            for name in ("front", "grazing"):
                cam, vm = cameras[name], masks[name]
                per_label: dict[str, Any] = {}
                for label in ("look", "no_ao"):
                    garden.host.set_look(look)
                    if label == "no_ao":
                        root.setProperty("ambientOcclusion", False)
                    frame = garden.capture(cam, 0.0)
                    stats = mask_stats(frame, vm)
                    stats["stripe"] = round(stripe_share(frame, vm), 4)
                    per_label[label] = stats
                    ctx.save(f"stripes_{preset}_{name}_{label}", frame[bounds[name]])
                garden.host.set_look(look)
                views[name] = per_label
            for name in ("back", "front", "grazing"):
                garden.host.set_look(look)
                garden.host.set_faded_items({record.item_id}, 0.0)
                free = garden.capture(cameras[name], 0.0)
                garden.host.set_faded_items(set(), 1.0)
                views[name]["leaf_free"] = mask_stats(free, masks[name])
                if name == "back":
                    ctx.save(f"stripes_leaf_free_{preset}", free[bounds[name]])
            garden.host.set_look(look)
            row["views"] = views
            out[preset] = row
            ctx.log("stripes", preset=preset, **{k: v for k, v in row.items()
                                                 if k not in ("ao_bias_cm", "views")})
    finally:
        garden.close()
    return out


#: #1237 probe: a single forged sunflower... no: a single forged tree under a low sun,
#: plus an opaque wall on the sun side that can be shown or removed.
CROWN_PROBE_SPECIES, CROWN_PROBE_PRESET = "cherry_tree", "high"
CROWN_PROBE_HEIGHT, CROWN_PROBE_RADIUS, CROWN_PROBE_SEED = 420.0, 180.0, 7
CROWN_PROBE_SUN = (18.0, 180.0)                 # low sun from the south
CROWN_PROBE_CENTER = (1500.0, 1500.0)           # middle of the 3000 x 3000 ground
CROWN_PROBE_WALL_NORTH = -230.0                 # south of the tree
CROWN_PROBE_WALL_HEIGHT, CROWN_PROBE_WALL_WIDTH = 600.0, 800.0


def _circle_mask(shape: tuple[int, int], cx: float, cy: float, r: float) -> np.ndarray:
    yy, xx = np.ogrid[:shape[0], :shape[1]]
    return (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r


def scenario_crown_probe(ctx: Context) -> dict[str, Any]:
    """#1237: lit rim leaf, the same leaf behind an opaque blocker, an interior group, a
    leaf-free control, night, wind, cutaway and a slow orbit at pane and capture sizes."""
    from open_garden_planner.core.phenology import evaluate_phenology
    from open_garden_planner.core.plant_art import SpriteRef, traits_for
    from open_garden_planner.core.plant_forge import forge_plant
    from open_garden_planner.core.plant_forge.foliage import leaf_root_indices
    from open_garden_planner.core.plant_forge.shoots import open_sky_openness
    from open_garden_planner.core.plant_forge.trees import (
        _build_forged_tree_with_allocation_and_anchors,
    )
    from open_garden_planner.core.scene3d import (
        GroundSpec,
        Material,
        MeshPart,
        SceneSync,
        SunState,
        Transform,
        prism_mesh,
    )
    from open_garden_planner.core.scene3d.builders import production_registry
    from open_garden_planner.core.scene3d.look import look_for
    from open_garden_planner.ui.view3d.quick3d.adapter import Quick3DSink
    from open_garden_planner.ui.view3d.quick3d.host import Quick3DHost
    from open_garden_planner.ui.view3d.quick3d.offscreen import image_rgba
    from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

    width, height = (int(v) for v in ctx.arguments.get("size", "960x540").split("x"))
    preset = ctx.arguments.get("preset", CROWN_PROBE_PRESET)
    species = ctx.arguments.get("species", CROWN_PROBE_SPECIES)
    cx, cy = CROWN_PROBE_CENTER
    out: dict[str, Any] = {"size": [width, height], "species": species}
    host = Quick3DHost((width, height), log=ctx.log, **(
        {"qml_dir": Path(ctx.arguments["qml"])} if "qml" in ctx.arguments else {}))
    host.show()
    if not host.wait_ready(20.0):
        state = host.state.value
        host.close()
        raise RuntimeError(f"the crown probe host did not become live (state {state})")
    sink = Quick3DSink(host)
    sync = SceneSync(sink, production_registry())
    sun_state = SunState(*CROWN_PROBE_SUN)
    sync.apply({}, sun=sun_state, ground=GroundSpec(3000.0, 3000.0))
    look = look_for(sun_state, preset)
    host.set_look(look)
    if not host.is_software_adapter():
        host.set_sky(look.sky)
    try:
        sprite = SpriteRef("species", species)
        traits = traits_for(sprite)
        raw: dict[str, Any] = {}
        _build_forged_tree_with_allocation_and_anchors(
            traits, CROWN_PROBE_HEIGHT, CROWN_PROBE_RADIUS, CROWN_PROBE_SEED,
            lod=0, raw_out=raw,
        )
        started = time.perf_counter()
        parts = forge_plant(sprite, CROWN_PROBE_HEIGHT, CROWN_PROBE_RADIUS,
                            seed=CROWN_PROBE_SEED, lod=0, cache=None, include_accents=False)
        out["forge_seconds"] = round(time.perf_counter() - started, 4)
        out["triangles"] = sum(p.mesh.triangle_count for p in parts)
        sink.begin()
        sink.add("tree", parts, Transform(east_cm=cx, north_cm=cy), Material("plant"))
        sink.commit()
        host.set_plant_seasons({"tree": evaluate_phenology(sprite, DAY)})

        foliage = raw["foliage"]
        roots = leaf_root_indices(foliage)
        root_pos = foliage.pos[roots].astype(np.float64)
        groups = foliage.group_ids.astype(np.int64)
        parent = (foliage.parent_indices if foliage.parent_indices is not None else groups)
        openness = open_sky_openness(root_pos, parent.astype(np.int64))

        def shot_for(azimuth_deg: float) -> PerspectiveShot:
            a = math.radians(azimuth_deg)
            distance = 720.0
            return PerspectiveShot(
                eye=(cx + distance * math.sin(a), cy + distance * math.cos(a), 195.0),
                target=(cx, cy, 235.0), fov_deg=40.0,
            )

        # Camera north of the tree looking south into the sun (backlit).
        back_shot = shot_for(0.0)
        host.set_shot(back_shot)

        def grab(shot: PerspectiveShot | None = None, wind_s: float = 0.0,
                 size: tuple[int, int] | None = None) -> np.ndarray:
            if shot is not None:
                host.set_shot(shot)
            image = host.capture(size or (width, height), wind_time_s=wind_s)
            return np.asarray(image_rgba(image)[..., :3])

        def tree_mask(shot: PerspectiveShot | None = None,
                      size: tuple[int, int] | None = None) -> np.ndarray:
            if shot is not None:
                host.set_shot(shot)
            full = grab(size=size)
            host.set_faded_items({"tree"}, 0.0)
            free = grab(size=size)
            host.set_faded_items(set(), 1.0)
            return np.abs(full.astype(np.int16) - free.astype(np.int16)).max(axis=2) > 10

        wall_part = MeshPart(
            prism_mesh((((-CROWN_PROBE_WALL_WIDTH / 2, -10.0), (CROWN_PROBE_WALL_WIDTH / 2, -10.0),
                         (CROWN_PROBE_WALL_WIDTH / 2, 10.0), (-CROWN_PROBE_WALL_WIDTH / 2, 10.0)),),
                       CROWN_PROBE_WALL_HEIGHT),
            "vc", casts_shadow=True, tinted=True, name="blocker",
        )
        wall_material = Material("SHED", fill_rgba=(145, 138, 128, 255))

        def set_wall(present: bool) -> None:
            sink.begin()
            if "blocker" in sink.item_ids():
                sink.remove("blocker")
            if present:
                sink.add("blocker", (wall_part,),
                         Transform(east_cm=cx, north_cm=cy + CROWN_PROBE_WALL_NORTH),
                         wall_material)
            sink.commit()

        def window_mean(frame: np.ndarray, mask: np.ndarray, win: np.ndarray) -> dict[str, Any]:
            m = win & mask
            if int(m.sum()) < 8:
                return {"px": int(m.sum()), "luma": None}
            return {"px": int(m.sum()), "luma": round(float(linear_luma(frame)[m].mean()), 5)}

        # 1) No blocker: full crown stats, mask and group candidates.
        set_wall(False)
        mask_no = tree_mask()
        base = grab()
        out["base"] = mask_stats(base, mask_no)
        out["base"]["file"] = ctx.save("probe_base", base)

        # Project leaf roots and choose an exposed outer group and an interior group.
        projected = np.array([
            host.project(cx + float(p[0]), cy + float(p[1]), float(p[2])) for p in root_pos
        ])
        shape = mask_no.shape
        base_lum = linear_luma(base)
        rim = mask_no & ~_erode(mask_no, 3)
        interior_band = _erode(mask_no, 3)
        candidates: dict[int, dict[str, Any]] = {}
        for g in np.unique(groups):
            sel = groups == g
            if int(sel.sum()) < 6:
                continue
            px = projected[sel]
            mx, my = float(np.median(px[:, 0])), float(np.median(px[:, 1]))
            if not (0 <= mx < shape[1] and 0 <= my < shape[0]):
                continue
            circle = _circle_mask(shape, mx, my, 9.0)
            visible = circle & mask_no
            count = int(visible.sum())
            if count < 30:
                continue
            candidates[int(g)] = {
                "id": int(g), "leaves": int(sel.sum()), "mx": round(mx, 1), "my": round(my, 1),
                "open": round(float(openness[sel].mean()), 4),
                "luma": round(float(base_lum[visible].mean()), 5),
                "rim_share": round(float(rim[visible].mean()), 4),
                "interior_share": round(float(interior_band[visible].mean()), 4),
                "circle": circle, "visible": visible,
                "centroid": root_pos[sel].mean(axis=0),
            }
        out["groups"] = {k: {kk: vv for kk, vv in v.items()
                             if kk not in ("circle", "visible", "centroid")}
                         for k, v in candidates.items()}
        assert candidates, "no visible leaf group"
        # The outer group is an exposed rim group (rim_share > 0.15) with real leaf
        # mass, chosen by its measured base-frame luminance; the interior group is the
        # deepest sheltered group (highest interior_share, at least 20 leaves). This
        # pairs the brightest outer window with the most sheltered inner window after
        # leaf twist/redirected tops changed the group positions (#1233-1237).
        exposed = [g for g in candidates.values() if g["rim_share"] > 0.15 and g["leaves"] >= 30]
        if not exposed:
            exposed = list(candidates.values())
        lit_group = max(exposed, key=lambda g: (g["luma"], g["rim_share"]))
        inner = [g for g in candidates.values() if g["interior_share"] >= 0.9 and g["leaves"] >= 20]
        if not inner:
            inner = [g for g in candidates.values() if g["interior_share"] > 0.45]
        if not inner:
            inner = list(candidates.values())
        interior_group = max(inner, key=lambda g: (g["interior_share"], g["leaves"]))
        out["chosen"] = {"lit_group": lit_group["id"], "interior_group": interior_group["id"]}
        lit_window = _circle_mask(shape, lit_group["mx"], lit_group["my"], 8.0) & mask_no
        interior_window = (
            _circle_mask(shape, interior_group["mx"], interior_group["my"], 8.0) & mask_no
        )
        out["no_blocker"] = {
            "lit": window_mean(base, mask_no, lit_window),
            "interior": window_mean(base, mask_no, interior_window),
            "lit_group": lit_group["id"], "interior_group": interior_group["id"],
        }
        # leaf-free control: the same masked pixels against the sky/ground alone.
        host.set_faded_items({"tree"}, 0.0)
        free = grab()
        host.set_faded_items(set(), 1.0)
        out["leaf_free"] = mask_stats(free, mask_no)
        out["leaf_free"]["window_luma"] = round(
            float(linear_luma(free)[lit_window].mean()), 5
        ) if int(lit_window.sum()) else None
        out["leaf_free"]["file"] = ctx.save("probe_leaf_free", free)

        # 2) The same frame with an opaque wall between the sun and the crown.
        set_wall(True)
        mask_blocked = tree_mask()
        blocked = grab()
        out["blocker"] = mask_stats(blocked, mask_blocked)
        out["blocker"]["mask_agreement"] = round(
            float((mask_blocked & mask_no).sum() / max(1, int(mask_no.sum()))), 4
        )
        out["blocker"]["lit"] = window_mean(blocked, mask_blocked, lit_window)
        out["blocker"]["interior"] = window_mean(blocked, mask_blocked, interior_window)
        out["blocker"]["file"] = ctx.save("probe_blocked", blocked)
        blocked_lum = linear_luma(blocked)
        out["groups_blocked"] = {
            str(g): round(float(blocked_lum[v["visible"] & mask_blocked].mean()), 5)
            for g, v in candidates.items()
            if int((v["visible"] & mask_blocked).sum()) >= 30
        }
        set_wall(False)

        # 3) Cutaway: roofs hidden and the crown as a screen door (foliage_door.frag).
        host.set_roofs_hidden(True)
        host.set_faded_items({"tree"}, 0.5)
        cut = grab()
        out["cutaway"] = mask_stats(cut, mask_no)
        out["cutaway"]["file"] = ctx.save("probe_cutaway", cut)
        host.set_faded_items(set(), 1.0)
        host.set_roofs_hidden(False)

        # 4) Wind: the crown at rest and in full breeze must stay free of sparkle.
        rest = grab(wind_s=0.0)
        wind_rows = {}
        for wind in (WIND_START_S, WIND_START_S + 17 / 30, WIND_START_S + 1.0):
            frame = grab(wind_s=wind)
            stats = mask_stats(frame, mask_no)
            stats["outside_clipped"] = int(
                ((frame.astype(np.int16).max(axis=-1) >= 252) & ~mask_no).sum()
            )
            wind_rows[f"t{wind:.2f}"] = stats
        out["wind"] = {
            "rest": mask_stats(rest, mask_no),
            "frames": wind_rows,
            "file": ctx.save("probe_wind", frame),
        }

        # 5) Night: a moonless night below the horizon; no emissive outline.
        night_sun = SunState(-30.0, 180.0, 0.0, None)
        sync.set_sun(night_sun)
        night_look = look_for(night_sun, preset)
        host.set_look(night_look)
        if not host.is_software_adapter():
            host.set_sky(night_look.sky)
        night_frame = grab()
        out["night"] = mask_stats(night_frame, mask_no)
        host.set_faded_items({"tree"}, 0.0)
        night_free = grab()
        host.set_faded_items(set(), 1.0)
        out["night"]["leaf_free_luma"] = round(
            float(linear_luma(night_free)[mask_no].mean()), 5
        )
        out["night"]["file"] = ctx.save("probe_night", night_frame)
        # restore day for the orbit
        sync.set_sun(sun_state)
        host.set_look(look)
        if not host.is_software_adapter():
            host.set_sky(look.sky)

        # 6) Slow orbit at the pane and the capture size: no swimming or sparkle.
        orbit: dict[str, list[dict[str, Any]]] = {}
        for label, sz in (("pane", (640, 360)), ("capture", (960, 540))):
            rows = []
            for step in range(8):
                az = 45.0 * step
                shot = shot_for(az)
                m = tree_mask(shot, size=sz)
                frame = grab(shot, size=sz)
                st = mask_stats(frame, m)
                st["azimuth_deg"] = az
                rows.append(st)
                if step == 0:
                    ctx.save(f"probe_orbit_{label}", frame)
            orbit[label] = rows
        out["orbit"] = orbit
        out["total_forge_triangles"] = out["triangles"]
        ctx.log("crown_probe", forge_seconds=out["forge_seconds"], **out["base"])
    finally:
        host.close()
    return out


#: #1234 probe: oak and birch trunks at 3 m under a noon sun; fixed lit (south) and
#: shaded (north) views save crops and measure clipping, luminance and ring banding.
BARK_PROBE_SPECIES = ("oak", "birch")
BARK_PROBE_PRESET = "high"
BARK_PROBE_HEIGHT, BARK_PROBE_RADIUS, BARK_PROBE_SEED = 420.0, 180.0, 303
BARK_PROBE_NOON = (65.0, 180.0)
BARK_PROBE_CENTER = (1500.0, 1500.0)
BARK_PROBE_DISTANCE = 300.0


def scenario_bark_probe(ctx: Context) -> dict[str, Any]:
    """#1234: fixed lit and shaded 3 m trunk crops of forged oak and birch at noon."""
    from open_garden_planner.core.phenology import evaluate_phenology
    from open_garden_planner.core.plant_art import SpriteRef
    from open_garden_planner.core.plant_forge import forge_plant
    from open_garden_planner.core.scene3d import (
        GroundSpec,
        Material,
        SceneSync,
        SunState,
        Transform,
    )
    from open_garden_planner.core.scene3d.builders import production_registry
    from open_garden_planner.core.scene3d.look import look_for
    from open_garden_planner.ui.view3d.quick3d.adapter import Quick3DSink
    from open_garden_planner.ui.view3d.quick3d.host import Quick3DHost
    from open_garden_planner.ui.view3d.quick3d.offscreen import image_rgba
    from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

    width, height = (int(v) for v in ctx.arguments.get("size", "960x540").split("x"))
    preset = ctx.arguments.get("preset", BARK_PROBE_PRESET)
    cx, cy = BARK_PROBE_CENTER
    out: dict[str, Any] = {"size": [width, height], "noon_sun": list(BARK_PROBE_NOON)}
    host = Quick3DHost((width, height), log=ctx.log, **(
        {"qml_dir": Path(ctx.arguments["qml"])} if "qml" in ctx.arguments else {}))
    host.show()
    if not host.wait_ready(20.0):
        state = host.state.value
        host.close()
        raise RuntimeError(f"the bark probe host did not become live (state {state})")
    sink = Quick3DSink(host)
    sync = SceneSync(sink, production_registry())
    sun_state = SunState(*BARK_PROBE_NOON)
    sync.apply({}, sun=sun_state, ground=GroundSpec(3000.0, 3000.0))
    look = look_for(sun_state, preset)
    host.set_look(look)
    if not host.is_software_adapter():
        host.set_sky(look.sky)
    try:
        def set_tree(parts: tuple[Any, ...], present: bool = True) -> None:
            sink.begin()
            if "tree" in sink.item_ids():
                sink.remove("tree")
            if present:
                sink.add("tree", parts, Transform(east_cm=cx, north_cm=cy), Material("plant"))
            sink.commit()

        def shot_for(azimuth_deg: float) -> PerspectiveShot:
            a = math.radians(azimuth_deg)
            return PerspectiveShot(
                eye=(cx + BARK_PROBE_DISTANCE * math.sin(a),
                     cy + BARK_PROBE_DISTANCE * math.cos(a), 140.0),
                target=(cx, cy, 120.0), fov_deg=35.0,
            )

        def grab(shot: PerspectiveShot) -> np.ndarray:
            host.set_shot(shot)
            return np.asarray(image_rgba(host.capture((width, height), wind_time_s=0.0))[..., :3])

        def tree_mask(shot: PerspectiveShot) -> np.ndarray:
            full = grab(shot)
            host.set_faded_items({"tree"}, 0.0)
            free = grab(shot)
            host.set_faded_items(set(), 1.0)
            return np.abs(full.astype(np.int16) - free.astype(np.int16)).max(axis=2) > 10

        # The sun stands in the south (azimuth 180): the south camera sees its lit bark,
        # the north camera the shaded side (the same convention as scenario_crown_probe).
        lit_shot, shaded_shot = shot_for(180.0), shot_for(0.0)
        y0, y1 = int(round(0.12 * height)), int(round(0.88 * height))
        x0, x1 = int(round(0.33 * width)), int(round(0.67 * width))
        out["crop_box"] = [x0, y0, x1, y1]
        out["species"] = {}
        for species in BARK_PROBE_SPECIES:
            sprite = SpriteRef("species", species)
            started = time.perf_counter()
            parts = forge_plant(sprite, BARK_PROBE_HEIGHT, BARK_PROBE_RADIUS,
                                seed=BARK_PROBE_SEED, lod=0, cache=None, include_accents=False)
            forge_s = time.perf_counter() - started
            wood_parts = tuple(p for p in parts if p.name == "wood")
            set_tree(parts)
            host.set_plant_seasons({"tree": evaluate_phenology(sprite, DAY)})
            row: dict[str, Any] = {
                "forge_seconds": round(forge_s, 4),
                "triangles": sum(p.mesh.triangle_count for p in parts),
                "wood_triangles": sum(p.mesh.triangle_count for p in wood_parts),
                "views": {},
            }
            for label, shot in (("lit", lit_shot), ("shaded", shaded_shot)):
                frame = grab(shot)
                row["views"][label] = {
                    "full_file": ctx.save(f"bark_{species}_{label}", frame),
                    "crop_file": ctx.save(f"bark_{species}_{label}_crop",
                                          frame[y0:y1, x0:x1]),
                }
            # Measure pure wood (no leaves) inside the same fixed 3 m trunk crop.
            set_tree(wood_parts)
            for label, shot in (("lit", lit_shot), ("shaded", shaded_shot)):
                full_mask = tree_mask(shot)
                full_frame = grab(shot)
                frame = full_frame[y0:y1, x0:x1]
                mask = full_mask[y0:y1, x0:x1]
                stats = mask_stats(frame, mask)
                lum = linear_luma(frame)
                # Row-mean luma down the trunk: slow bark variation versus periodic rings.
                rows = np.array([
                    float(lum[r][mask[r]].mean()) if int(mask[r].sum()) >= 3 else np.nan
                    for r in range(frame.shape[0])
                ])
                valid = np.isfinite(rows)
                values = rows[valid]
                detrended = values - np.convolve(values, np.ones(9) / 9.0, mode="same")
                spectrum = np.abs(np.fft.rfft(detrended - detrended.mean())) ** 2
                band_ratio = 0.0
                if len(spectrum) > 4 and float(spectrum[1:].sum()) > 1e-12:
                    band_ratio = float(spectrum[1:].max() / spectrum[1:].sum())
                self_corr = 1.0
                if len(values) > 12:
                    a, b = values[:-8] - values.mean(), values[8:] - values.mean()
                    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
                    self_corr = float((a * b).sum() / denom) if denom > 1e-12 else 0.0
                stats.update({
                    "file": ctx.save(f"bark_wood_{species}_{label}", full_frame),
                    "crop_file": ctx.save(f"bark_wood_{species}_{label}_crop", frame),
                    "max_luma": round(float(lum[mask].max()), 5),
                    "p999_luma": round(float(np.percentile(lum[mask], 99.9)), 5),
                    "row_band_ratio": round(band_ratio, 4),
                    "row_self_corr": round(self_corr, 4),
                    "row_contrast": round(float(np.std(detrended)), 5),
                })
                row["views"][label].update(stats)
            out["species"][species] = row
            ctx.log("bark_probe", species=species, **row["views"]["lit"])
        # #1233-1237: the 1280x960 10-degree raking close-up (sun 10 deg,
        # azimuth 250) at fixed camera azimuth 180. Separate channel saturation
        # from all-channel white clipping: the expanded trunk box x500-780,
        # y300-750 must stay below 252; full-frame single-channel saturation
        # above row 300 includes sky glare and sunlit upper branches.
        raking_sun = SunState(10.0, 250.0)
        raking_look = look_for(raking_sun, preset)
        sync.set_sun(raking_sun)
        host.set_look(raking_look)
        if not host.is_software_adapter():
            host.set_sky(raking_look.sky)
        raking_shot = PerspectiveShot(
            eye=(cx + BARK_PROBE_DISTANCE * math.sin(math.radians(180.0)),
                 cy + BARK_PROBE_DISTANCE * math.cos(math.radians(180.0)), 110.0),
            target=(cx, cy, 70.0), fov_deg=40.0,
        )
        raking: dict[str, Any] = {
            "sun": [10.0, 250.0], "size": [1280, 960],
            "box": [500, 300, 780, 750], "species": {},
        }
        host.set_shot(raking_shot)
        for species in BARK_PROBE_SPECIES:
            sprite = SpriteRef("species", species)
            parts = forge_plant(sprite, BARK_PROBE_HEIGHT, BARK_PROBE_RADIUS,
                                seed=BARK_PROBE_SEED, lod=0, cache=None,
                                include_accents=False)
            set_tree(parts)
            host.set_plant_seasons({"tree": evaluate_phenology(sprite, DAY)})
            frame = np.asarray(image_rgba(
                host.capture((1280, 960), wind_time_s=0.0))[..., :3])
            box = frame[300:750, 500:780]
            max_ch = frame.astype(np.int16).max(axis=-1)
            min_ch = frame.astype(np.int16).min(axis=-1)
            red = frame[..., 0].astype(np.int16)
            raking["species"][species] = {
                "file": ctx.save(f"bark_{species}_raking", frame),
                "clipped_full": int((max_ch >= 252).sum()),
                "clipped_red_full": int((red >= 254).sum()),
                "clipped_lower": int((max_ch[300:] >= 252).sum()),
                "clipped_box": int((box.astype(np.int16).max(axis=-1) >= 252).sum()),
                "single_channel_box_254": int((box.max(axis=-1) >= 254).sum()),
                "single_channel_full_254": int((max_ch >= 254).sum()),
                "white_box_254": int((box.min(axis=-1) >= 254).sum()),
                "white_full_254": int((min_ch >= 254).sum()),
                "max_box": int(box.max()),
                "max_channel": int(frame.max()),
            }
        out["raking"] = raking
        noon_state = SunState(*BARK_PROBE_NOON)
        noon_look = look_for(noon_state, preset)
        sync.set_sun(noon_state)
        host.set_look(noon_look)
        if not host.is_software_adapter():
            host.set_sky(noon_look.sky)
        set_tree((), present=False)
    finally:
        host.close()
    return out


SCENARIOS: dict[str, Callable[[Context], dict[str, Any]]] = {
    "stripes": scenario_stripes,
    "crown_probe": scenario_crown_probe,
    "bark_probe": scenario_bark_probe,
    "sequence": scenario_sequence,
    "shadow": scenario_shadow,
}


def _isolate(out: Path) -> None:
    """Run by hand — not through the tests' ``isolated_env`` — this file still must not
    touch the developer's data or settings (``quick3d_render_driver.py`` says why)."""
    from tests.integration.quick3d_render_support import ISOLATED_MARK, private_dirs

    if os.environ.get(ISOLATED_MARK) != "1":
        os.environ.update(private_dirs(out / "private"))
    import open_garden_planner.app.settings as app_settings

    app_settings.ORGANIZATION_NAME = "cofade_test"
    app_settings.APPLICATION_NAME = f"Open Garden Planner Foliage Tier {os.getpid()}"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scenario", required=True, choices=sorted(SCENARIOS))
    parser.add_argument("--arg", action="append", default=[], metavar="KEY=VALUE")
    parser.add_argument("--watchdog-s", type=float, default=600.0)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    _isolate(args.out)

    from PyQt6.QtCore import QT_VERSION_STR

    from open_garden_planner.ui.view3d.quick3d import offscreen

    log = offscreen.RenderLog(args.out / "render.log")
    arguments = dict(item.split("=", 1) for item in args.arg)
    result: dict[str, Any] = {"status": "running", "scenario": args.scenario, "arguments": arguments,
                              "platform": platform.platform(), "qt": QT_VERSION_STR}

    def write() -> None:
        (args.out / "result.json").write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")

    code = 0
    started = time.perf_counter()
    try:
        with offscreen.watchdog(args.watchdog_s, log, what=f"the foliage driver ({args.scenario})",
                                supervised=True):
            offscreen.ensure_application()
            log("scenario", name=args.scenario, **arguments)
            print(f"OGPQT|scenario|{args.scenario}", file=sys.stderr, flush=True)
            result["data"] = SCENARIOS[args.scenario](Context(args.out, log, arguments))
            print("OGPQT|scenario|", file=sys.stderr, flush=True)
        result["status"] = "ok"
    except Exception as error:  # noqa: BLE001 - a driver: record it, never lose it
        result["status"] = "error"
        result["error"] = f"{type(error).__name__}: {error}"
        result["traceback"] = traceback.format_exc()
        log("error", error=result["error"])
        code = 2
    finally:
        result["total_s"] = round(time.perf_counter() - started, 2)
        write()
        log("done", status=result["status"], total_s=result["total_s"])
        log.close()
        with contextlib.suppress(Exception):
            import open_garden_planner.app.settings as app_settings

            app_settings.create_qsettings().clear()
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
