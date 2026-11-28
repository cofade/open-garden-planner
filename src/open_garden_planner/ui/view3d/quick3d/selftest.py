"""The 3D part of the frozen exe's ``--selftest`` (L1.2, ADR-048). Engine loaded in ``run_selftest``.

``main._run_selftest`` calls ``run_selftest()``. It answers one question about
the artifact it runs in: can THIS build render the garden? It

1. imports the Qt Quick bindings (the DLL-load surface a version mismatch
   breaks — the #277 class of failure);
2. loads ``Garden.qml`` and its shaders from the bundle and renders ONE small
   frame without showing a window: a red box on the ground, lit by a known sun,
   and one swatch per material kind, one of them SELECTED — so every shader the
   package ships, the selection ring's included (L1.8), is compiled by the real
   backend;
3. judges the frame: the box is red where our own projection puts it, the
   ground is meadow, the ground north-east of the box is in the box's shadow
   (where ``core/shadow_geometry`` — the 2D overlay's code — says it falls),
   every swatch drew, the ring runs round the selected one. "Not empty" is not
   enough.
4. bakes the plan's ground with the product's ground baker (L1.5): one flat
   lawn, painted into twelve ground tiles over as many passes (a budget of 0 —
   at least one tile a pass), uploaded as textures — and the judge finds the
   lawn's colour where the lawn lies. The frame's look is High, so the tiles are
   drawn by the detail-normal material (L4.5, #388): ``ground.frag`` is compiled
   from the bundle too.
5. shows two analysis overlays of L2 (#386) — a patch of the 2D shadow drape
   (``core.scene3d.drape.shadow_drape``, the product's own builder) on the shade
   layer and a patch on the lines overlay — so ``overlay.vert`` / ``overlay.frag``
   are compiled from the bundle too: the shade must darken the ground towards the
   canvas's shadow blue (it multiplies the frame), the lines patch must be its unlit
   colour;
6. fades four more cubes as X-ray occluders (L2.4) — a built part, a crown, grass
   and a pond — so every screen-door shader (``screen.frag`` / ``.vert``,
   ``foliage_door.frag`` / ``.vert``, ``grass_door.vert``, ``water_door.frag``) is
   compiled from the bundle as well: some, but not most, of each cube's pixels must be
   its colour. The roof swatch is made of masonry (#801), so the built world's detail
   shader (``built_detail.vert`` / ``.frag``, a canvas picture uploaded as a texture) draws
   it: it must still read in its tint.
7. renders a SECOND small frame, the living garden (L5, #389): the same scene in
   perspective on a rainy night with one garden light — so the particle shaders
   (``precipitation.vert`` / ``.frag``, ``ambient.vert`` / ``.frag``) and every lit
   material's point-light path (``POINT_LIGHT`` in the foliage and lawn shaders) are
   compiled from the bundle: the lamp's warm glow must show (``judge_living_frame``).
8. renders the atmosphere sky (L7, #391) twice — Qt 6.12's ``SkyMaterial`` from the
   bundle's ``AtmosphereSky.qml`` and its shader (``atmosphere.frag``), with the cloud noise volume
   uploaded as a 3D texture — looking into the sky at eye height, once clear and once
   under the weather's clouds: the sky must be drawn (not the plain background), and
   the cloudy one must differ from the clear one, which only a cloud raymarch through
   the uploaded volume can do (``judge_atmosphere_frames``). The atmosphere is drawn
   on screen and never lights (the product's way too, PF-E3D-17); here not even the
   painted sky's probe is built (``sky_probe=False``) — a machine without a GPU can
   afford that.

A QML error, a shader that does not compile, a frame that fails the judge or an
exception fails the self-test. So does a hang: a watchdog dumps every thread's
stack into the log and exits with code 1.

It must pass on a machine WITHOUT a GPU: ``release.yml`` runs it on
``windows-latest``, where Direct3D 11 renders on WARP. Nothing here needs more
than 160 x 120 frames, no sky probe, no post effects.

The exit code is the only channel of a windowed exe; the log
(``default_log_path()``: the app's per-user log directory, or ``OGP_SELFTEST_LOG``)
says why, and which graphics adapter rendered.
"""

from __future__ import annotations

import importlib
import os
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Final

import numpy as np
from numpy.typing import NDArray

from open_garden_planner.core.scene3d import (
    BuilderRegistry,
    GroundSpec,
    Material,
    MeshPart,
    MoonState,
    Paint,
    Params,
    Record,
    SunState,
    Transform,
    prism_mesh,
)
from open_garden_planner.core.scene3d.color import srgb8_to_linear
from open_garden_planner.core.scene3d.drape import shadow_drape
from open_garden_planner.core.scene3d.mesh import Mesh
from open_garden_planner.core.scene3d.selection import RING_WIDTH_PX
from open_garden_planner.core.scene3d.sun_path import COMPASS_LIFT_CM, PIN_RGBA

from .runlog import RenderLog, watchdog
from .shots import TopDownShot, top_down_pixel

#: The bindings the engine package needs, in dependency order.
ENGINE_MODULES: Final = ("PyQt6.QtQml", "PyQt6.QtQuick", "PyQt6.QtQuick3D")
#: A hang past this fails the self-test (measured wall times: ADR-048 addendum L1.2).
WATCHDOG_S: Final = 180.0
LOG_NAME: Final = "OpenGardenPlanner-selftest-3d.log"
#: The capture's check (L6): how far the capture may lie from the view, in 8-bit levels. It
#: is the same render of the same scene: 0, measured on Direct3D 11, GPU and WARP.
CAPTURE_MAX_DIFFERENCE: Final = 1
#: The video's check (L6.2): small, and even-sided as 4:2:0 asks.
VIDEO_SIZE: Final = (320, 180)
VIDEO_FRAMES: Final = 8
VIDEO_ATTEMPTS: Final = 2000

# ── the scene: plain data, so the judge and the unit tests share it ──────────

SIZE: Final = (160, 120)                   # logical pixels
_CENTER: Final = (200.0, 150.0)            # the middle of the 400 x 300 cm plan rectangle
SHOT: Final = TopDownShot(center=_CENTER, px_per_cm=0.4)
GROUND: Final = GroundSpec(width_cm=400.0, depth_cm=300.0)
SUN: Final = SunState(elevation_deg=45.0, azimuth_deg=225.0)   # in the south-west: shadows fall NE
BOX_TINT: Final = (230, 20, 20, 255)
SWATCH_TINT: Final = (200, 60, 40, 255)
#: Every material kind but the box's own ``vc``, west to east.
SWATCH_KINDS: Final = ("roof", "foliage", "grass", "glass", "water")
#: The surface the roof swatch is made of (#801): a picture laid by its faces' planes, so the
#: built world's detail shader is compiled from the bundle and drawn in the swatch's tint.
DETAIL_SWATCH_SURFACE: Final = "masonry"
_KIND_PARAM: Final = "material_kind"
#: The flat lawn the ground baker paints: a colour no other part of the frame has.
LAWN_TINT: Final = (40, 70, 220, 255)
#: The ground's tiles: 128 px at 1 px/cm over the 400 x 300 cm plan — 4 x 3 tiles, and
#: with a time budget of 0 one tile a pass at least: the upload of many tiles AND the
#: multi-pass path, in a frame that renders in milliseconds.
GROUND_TILE_PX: Final = 128
GROUND_TILES: Final = 12

#: The swatch the self-test selects: its ring is the one frame the ring's shader
#: (``ring.vert`` / ``ring.frag``) draws before a release.
SELECTED: Final = ("roof",)
#: At least this share of the ring's band must be ring-coloured. Measured 2026-10-19 with
#: ``run_selftest`` (the path of ``--selftest``): 1.00 on the GPU (Direct3D 11, RTX 4070)
#: and 1.00 on WARP ("Microsoft Basic Render Driver"); a ring drawn behind its swatch
#: fails the bound (``tests/integration/test_quick3d_selftest.py``). Half is the bound.
RING_SHARE: Final = 0.5


@dataclass(frozen=True, slots=True)
class Region:
    """An axis-aligned patch of the plan the judge samples (scene cm)."""

    east_cm: float
    north_cm: float
    width_cm: float
    depth_cm: float


def _at(east: float, north: float, width: float, depth: float) -> Region:
    return Region(_CENTER[0] + east, _CENTER[1] + north, width, depth)


def _ring(width: float, depth: float) -> tuple[tuple[float, float], ...]:
    half_w, half_d = width / 2.0, depth / 2.0
    return ((-half_w, -half_d), (half_w, -half_d), (half_w, half_d), (-half_w, half_d))


_BOX: Final = _at(0.0, 20.0, 100.0, 100.0)           # footprint of the 100 cm cube
_LAWN: Final = _at(-150.0, 125.0, 60.0, 30.0)        # in the lit north-west corner, flat
_SWATCH_SIDE: Final = 40.0
_SWATCHES: Final = {kind: _at(-150.0 + 75.0 * index, -105.0, _SWATCH_SIDE, _SWATCH_SIDE)
                    for index, kind in enumerate(SWATCH_KINDS)}

#: The footprint the selection ring runs round.
RING_REGION: Final = _SWATCHES[SELECTED[0]]
#: The analysis overlays' patches (L2): in the east, clear of the box's shadow. Measured
#: 2026-10-24 (RTX 4070 and WARP alike): lit ground rgb(25, 73, 11), the shade over it
#: rgb(15, 45, 10) — luma 0.62 of the ground's (the top-down frame is linear: that is the
#: multiplier itself), blue/green 0.22 against 0.15 —
#: and the lines patch rgb(171, 9, 90), the pin's colour in linear light. A shade that
#: brightened the ground (a blend that let the window's white through read
#: rgb(79, 107, 75)) fails, and so does a missing one.
DRAPE_PATCH: Final = _at(165.0, 0.0, 40.0, 40.0)
LINES_PATCH: Final = _at(165.0, 80.0, 30.0, 30.0)
#: The cubes drawn as X-ray occluders (screen doors of ``XRAY_OPACITY``), one per
#: screen-door shader: low (10 cm), in the lit west between the swatches and the lit
#: ground, clear of every other item and of each other's shadows (pinned by
#: ``tests/unit/test_quick3d_selftest.py``: the first placement overlapped a swatch,
#: whose pixels read 39 % and 53 %). Measured 2026-10-24: 25 % of each
#: cube's sampled pixels in its colour, GPU and WARP alike.
FADED_CUBES: Final = {"screen": (_at(-170.0, -55.0, 24.0, 24.0), "vc"),
                      "screen_foliage": (_at(-130.0, -55.0, 24.0, 24.0), "foliage"),
                      "screen_grass": (_at(-170.0, -15.0, 24.0, 24.0), "grass"),
                      "screen_water": (_at(-130.0, -15.0, 24.0, 24.0), "water")}
FADED: Final = tuple(FADED_CUBES)
#: The share of a faded cube's sampled pixels in its colour must lie in this range: a
#: cube drawn whole (no screen door: all of them) or not at all fails.
FADED_SHARE: Final = (0.08, 0.5)
FORGE_PATCH: Final = Region(285.0, 105.0, 20.0, 20.0)
#: The living frame (point 7): a perspective view from the south of the plan's middle,
#: a rainy night (the moon's key, rain, the lamps on) and one garden light in the lit
#: ground west of the box — its glow (a bulb particle) and its point light.
LIVING_EYE: Final = (_CENTER[0] - 60.0, _CENTER[1] - 420.0, 260.0)
LIVING_TARGET: Final = (_CENTER[0], _CENTER[1], 20.0)
#: #806: the night's key is the plan's own moon - here a full one, high in the south (the
#: spike's fixed moon, which lit every night before), so the frame keeps its key light
LIVING_SUN: Final = SunState(elevation_deg=-14.0, azimuth_deg=320.0,
                             moon=MoonState(38.0, 165.0, 1.0))
LIVING_LAMP: Final = (_CENTER[0] - 60.0, _CENTER[1] - 40.0, 90.0)
#: At least this many pixels of the lamp's warm glow (red and green bright, blue well
#: below green). Nothing else in a rainy night frame is that warm and that bright.
LIVING_GLOW_PIXELS: Final = 4
#: The atmosphere frames (point 8): at eye height south of the plan, looking north and
#: up into the sky, a sun in the south-west at 35° (behind and beside the camera), first
#: clear and then under ``ATMOSPHERE_CLOUD`` of the weather's cloud.
ATMOSPHERE_EYE: Final = (_CENTER[0], _CENTER[1] - 500.0, 160.0)
ATMOSPHERE_TARGET: Final = (_CENTER[0], _CENTER[1] + 500.0, 520.0)
ATMOSPHERE_SUN: Final = SunState(elevation_deg=35.0, azimuth_deg=200.0)
ATMOSPHERE_CLOUD: Final = 0.7
#: The sky band the judge reads: the top rows of the frame, all of it above the haze band.
ATMOSPHERE_SKY_ROWS: Final = 0.25
#: The clear sky's band must lie at least this far (mean absolute sRGB difference) from
#: the plain background a frame without a sky shows, and the cloudy band this far from
#: the clear one. Measured 2026-11-03 with ``_render_atmosphere`` (the path of
#: ``--selftest``), with the sky's own exposure (PF-E3D-17): 81.4 and 24.5 on the GPU
#: (Direct3D 11, RTX 4070) and on WARP. The bounds are a quarter of the first build's 44.3
#: and 28.1, and still sit far under what a working sky gives.
ATMOSPHERE_MIN_SKY_DIFF: Final = 11.0
ATMOSPHERE_MIN_CLOUD_DIFF: Final = 7.0

#: Where the judge looks. Each patch lies well inside what it samples; the shadow
#: patch is inside the analytic 2D shadow of the box for ``SUN`` and outside the
#: box (pinned by ``tests/unit/test_quick3d_selftest.py``).
REGIONS: Final[dict[str, Region]] = {
    "box": _at(0.0, 20.0, 50.0, 50.0),
    "lit ground": _at(-150.0, 60.0, 40.0, 60.0),
    "shadow": _at(60.0, 85.0, 15.0, 15.0),
    "lawn": _at(-150.0, 125.0, 30.0, 14.0),
    "shade": Region(DRAPE_PATCH.east_cm, DRAPE_PATCH.north_cm, 20.0, 20.0),
    "lines": Region(LINES_PATCH.east_cm, LINES_PATCH.north_cm, 14.0, 14.0),
    "forge": FORGE_PATCH,
    **{item_id: Region(patch.east_cm, patch.north_cm, 14.0, 14.0)
       for item_id, (patch, _kind) in FADED_CUBES.items()},
    **{kind: Region(region.east_cm, region.north_cm, 20.0, 20.0)
       for kind, region in _SWATCHES.items()},
}


def _item(item_id: str, footprint: Region, height: float, tint: tuple[int, int, int, int],
          kind: str) -> Record:
    return Record(
        item_id=item_id, kind="SELFTEST", shape="rectangle",
        footprints=(_ring(footprint.width_cm, footprint.depth_cm),),
        transform=Transform(east_cm=footprint.east_cm, north_cm=footprint.north_cm),
        material=Material("SELFTEST", fill_rgba=tint), height_cm=height,
        params=Params({"seed": item_id, _KIND_PARAM: kind}),
    )


def _lawn() -> Record:
    """A FLAT item — no height, no solid: the ground baker paints it."""
    return Record(
        item_id="lawn", kind="LAWN", shape="rectangle",
        footprints=(_ring(_LAWN.width_cm, _LAWN.depth_cm),),
        transform=Transform(east_cm=_LAWN.east_cm, north_cm=_LAWN.north_cm),
        material=Material("LAWN", fill_rgba=LAWN_TINT, paint=Paint()),
        params=Params({"seed": "lawn"}),
    )


def records() -> dict[str, Record]:
    """The self-test scene: the box, one low swatch per other material kind, and a
    flat lawn on the ground."""
    scene = {"box": _item("box", _BOX, 100.0, BOX_TINT, "vc")}
    for item_id, (patch, kind) in FADED_CUBES.items():
        scene[item_id] = _item(item_id, patch, 10.0, BOX_TINT if kind == "vc" else SWATCH_TINT, kind)
    for kind, region in _SWATCHES.items():
        scene[kind] = _item(kind, region, 30.0, SWATCH_TINT, kind)
    scene["lawn"] = _lawn()
    scene["forge"] = Record(
        item_id="forge", kind="TREE", shape="circle", footprints=(_ring(30.0, 30.0),),
        transform=Transform(east_cm=FORGE_PATCH.east_cm, north_cm=FORGE_PATCH.north_cm),
        material=Material("TREE"), height_cm=25.0,
        params=Params({"seed": "forge", "radius_cm": 15.0, "sprite_species": "birch"}),
    )
    return scene


def _corners(region: Region) -> list[tuple[float, float]]:
    half_w, half_d = region.width_cm / 2.0, region.depth_cm / 2.0
    return [(region.east_cm - half_w, region.north_cm - half_d),
            (region.east_cm + half_w, region.north_cm - half_d),
            (region.east_cm + half_w, region.north_cm + half_d),
            (region.east_cm - half_w, region.north_cm + half_d)]


def overlays() -> dict[str, Mesh]:
    """The analysis overlays the self-test shows (module docstring, point 5): the 2D
    shadow drape through the product's builder on the shade layer, the lines as one
    flat patch in the pin's colour."""
    corners = _corners(LINES_PATCH)
    lines = Mesh.from_arrays(
        [(x, y, COMPASS_LIFT_CM) for x, y in corners], [(0.0, 0.0, 1.0)] * 4,
        [srgb8_to_linear(PIN_RGBA)] * 4, [(0.0, 0.0)] * 4, [(0, 1, 2), (0, 2, 3)])
    return {"shade": shadow_drape([_corners(DRAPE_PATCH)], GROUND.width_cm, GROUND.depth_cm),
            "lines": lines}


def _builder(record: Record) -> tuple[MeshPart, ...]:
    kind = str(record.params[_KIND_PARAM])
    height = record.height_cm if record.height_cm is not None else 0.0
    # the roof swatch carries a wall's picture (#801): built_detail.vert / .frag from the bundle
    surface = DETAIL_SWATCH_SURFACE if record.item_id == "roof" else ""
    return (MeshPart(prism_mesh(record.footprints, height), kind,
                     casts_shadow=kind not in ("glass", "water"), tinted=True, name=kind,
                     surface=surface),)


def registry() -> BuilderRegistry:
    """Builds each self-test item as a tinted prism in the material kind it names."""
    out = BuilderRegistry()
    out.register("SELFTEST", _builder)
    return out


# ── the judge: a pure function of the pixels ─────────────────────────────────


def _patch(rgba: NDArray[np.uint8], region: Region, ratio: float) -> NDArray[np.float64]:
    """The region's pixels, ``(n, 3)``."""
    height, width = rgba.shape[:2]
    left, top = top_down_pixel(region.east_cm - region.width_cm / 2,
                               region.north_cm + region.depth_cm / 2, SHOT, (width, height), ratio)
    right, bottom = top_down_pixel(region.east_cm + region.width_cm / 2,
                                   region.north_cm - region.depth_cm / 2, SHOT, (width, height), ratio)
    patch = rgba[int(np.ceil(top)):int(np.floor(bottom)), int(np.ceil(left)):int(np.floor(right)), :3]
    pixels: NDArray[np.float64] = patch.reshape(-1, 3).astype(np.float64)
    return pixels


def _mean(rgba: NDArray[np.uint8], region: Region, ratio: float) -> NDArray[np.float64]:
    mean: NDArray[np.float64] = _patch(rgba, region, ratio).mean(axis=0)
    return mean


def _tinted_share(rgba: NDArray[np.uint8], region: Region, ratio: float) -> float:
    """The share of the region's pixels in a red tint (the box's and the swatches' —
    the swatch test, per pixel)."""
    pixels = _patch(rgba, region, ratio)
    red, green, blue = pixels[:, 0], pixels[:, 1], pixels[:, 2]
    return float(((red > 40) & (red > 2 * green) & (red > 2 * blue)).mean()) if len(pixels) else 0.0


def ring_band(shape: tuple[int, ...], ratio: float) -> NDArray[np.bool_]:
    """The pixels the selection ring covers: ``RING_WIDTH_PX`` outside the footprint of
    ``RING_REGION``, by OUR projection (an ``(height, width)`` mask)."""
    height, width = shape[:2]
    region = RING_REGION
    left, top = top_down_pixel(region.east_cm - region.width_cm / 2,
                               region.north_cm + region.depth_cm / 2, SHOT, (width, height), ratio)
    right, bottom = top_down_pixel(region.east_cm + region.width_cm / 2,
                                   region.north_cm - region.depth_cm / 2, SHOT, (width, height), ratio)
    band = RING_WIDTH_PX * ratio
    rows, columns = np.mgrid[0:height, 0:width]
    x, y = columns + 0.5, rows + 0.5
    outer = (x >= left - band) & (x <= right + band) & (y >= top - band) & (y <= bottom + band)
    inner = (x > left) & (x < right) & (y > top) & (y < bottom)
    mask: NDArray[np.bool_] = outer & ~inner
    return mask


def _ring_share(rgba: NDArray[np.uint8], ratio: float) -> float:
    """The share of the ring's band that is in the ring's colour: blue well above red
    and green (nothing else in the self-test scene is)."""
    band = ring_band(rgba.shape, ratio)
    rgb = rgba[..., :3].astype(np.int32)
    blue = (rgb[..., 2] > rgb[..., 0] + 40) & (rgb[..., 2] > rgb[..., 1] + 20)
    return float(blue[band].mean()) if band.any() else 0.0


def _luma(rgb: NDArray[np.float64]) -> float:
    return float(0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2])


def _shown(rgb: NDArray[np.float64]) -> str:
    return f"rgb({rgb[0]:.0f}, {rgb[1]:.0f}, {rgb[2]:.0f})"


def judge_living_frame(rgba: NDArray[np.uint8]) -> list[str]:
    """What is wrong with the living frame (point 7) — an empty list for a good one: the
    garden light's glow must show as warm, bright pixels."""
    rgb = rgba[..., :3].astype(np.int32)
    warm = (rgb[..., 0] >= 170) & (rgb[..., 1] >= 110) & (rgb[..., 2] + 30 < rgb[..., 1])
    count = int(warm.sum())
    if count < LIVING_GLOW_PIXELS:
        return [f"the living frame shows {count} warm lamp-glow pixels, expected at least "
                f"{LIVING_GLOW_PIXELS}: the ambient particles or the lamp did not draw"]
    return []


def _sky_band(rgba: NDArray[np.uint8]) -> NDArray[np.float64]:
    rows = max(1, int(round(rgba.shape[0] * ATMOSPHERE_SKY_ROWS)))
    return rgba[:rows, :, :3].astype(np.float64)


def judge_atmosphere_frames(plain: NDArray[np.uint8], clear: NDArray[np.uint8],
                            cloudy: NDArray[np.uint8]) -> list[str]:
    """What is wrong with the atmosphere frames (point 8) — an empty list for good ones.
    ``plain``: the same view without a sky (the plain background), the oracle for "the
    sky was not drawn"."""
    problems: list[str] = []
    sky, clouds = _sky_band(clear), _sky_band(cloudy)
    mean = sky.reshape(-1, 3).mean(axis=0)
    if _luma(mean) < 20.0:
        problems.append(f"the atmosphere sky is black ({_shown(mean)}): its shader drew nothing")
    off_plain = float(np.abs(sky - _sky_band(plain)).mean())
    if off_plain < ATMOSPHERE_MIN_SKY_DIFF:
        problems.append(f"the atmosphere sky is the plain background ({_shown(mean)}, "
                        f"{off_plain:.1f} from it): the SkyMaterial was not drawn")
    cloud_diff = float(np.abs(clouds - sky).mean())
    if cloud_diff < ATMOSPHERE_MIN_CLOUD_DIFF:
        problems.append(f"the cloudy sky equals the clear one ({cloud_diff:.1f} apart): the "
                        "cloud raymarch or its noise volume did not reach the GPU")
    return problems


def judge_frame(rgba: NDArray[np.uint8], device_pixel_ratio: float = 1.0) -> list[str]:
    """What is wrong with a self-test frame — an empty list for a good one.

    ``rgba``: ``(height, width, 4)``, row 0 on top, the top-down view of
    ``records()`` under ``SUN`` (un-tone-mapped: a pixel is linear radiance).
    """
    height, width = rgba.shape[:2]
    expected = (round(SIZE[0] * device_pixel_ratio), round(SIZE[1] * device_pixel_ratio))
    if (width, height) != expected:
        return [f"the frame is {width}x{height}, expected {expected[0]}x{expected[1]}"]
    problems: list[str] = []
    lit = _mean(rgba, REGIONS["lit ground"], device_pixel_ratio)
    if not (lit[1] > 30 and lit[1] > 1.5 * lit[0] and lit[1] > 1.5 * lit[2]):
        problems.append(f"the ground is not lit meadow: {_shown(lit)}")
    box = _mean(rgba, REGIONS["box"], device_pixel_ratio)
    if not (box[0] > 120 and box[0] > 3 * box[1] and box[0] > 3 * box[2]):
        problems.append(f"the box is not there in its lit colour: {_shown(box)}")
    shadow = _mean(rgba, REGIONS["shadow"], device_pixel_ratio)
    if not _luma(shadow) < 0.75 * _luma(lit):
        problems.append("the shadow is missing: the ground north-east of the box is as bright "
                        f"as the lit ground ({_shown(shadow)} vs {_shown(lit)})")
    for kind in SWATCH_KINDS:
        swatch = _mean(rgba, REGIONS[kind], device_pixel_ratio)
        if kind == "glass":  # it blends: judged by not being bare ground
            if float(np.abs(swatch - lit).max()) <= 10:
                problems.append(f"the glass swatch did not draw: {_shown(swatch)}")
        elif not (swatch[0] > 40 and swatch[0] > 2 * swatch[1] and swatch[0] > 2 * swatch[2]):
            problems.append(f"the {kind} swatch did not draw in its tint: {_shown(swatch)}")
    lawn = _mean(rgba, REGIONS["lawn"], device_pixel_ratio)
    if not (lawn[2] > 40 and lawn[2] > 1.5 * lawn[0] and lawn[2] > 1.5 * lawn[1]):
        problems.append(f"the baked ground does not show the lawn: {_shown(lawn)}")
    shade = _mean(rgba, REGIONS["shade"], device_pixel_ratio)
    if not (_luma(shade) < 0.85 * _luma(lit)
            and shade[2] / max(shade[1], 1.0) > 1.05 * lit[2] / max(lit[1], 1.0)):
        problems.append(f"the shadow drape did not darken the ground towards its blue: "
                        f"{_shown(shade)} vs the lit ground {_shown(lit)}")
    for item_id, (_cube, kind) in FADED_CUBES.items():
        share = _tinted_share(rgba, REGIONS[item_id], device_pixel_ratio)
        if not FADED_SHARE[0] <= share <= FADED_SHARE[1]:
            problems.append(f"the faded {kind} cube is not a screen door: {share:.0%} of its "
                            f"pixels are its colour (expected {FADED_SHARE[0]:.0%}-"
                            f"{FADED_SHARE[1]:.0%})")
    lines = _mean(rgba, REGIONS["lines"], device_pixel_ratio)
    if not (lines[0] > 1.5 * lines[1] and lines[2] > 1.5 * lines[1] and lines[0] > 60):
        problems.append(f"the lines overlay did not draw in its colour: {_shown(lines)}")
    share = _ring_share(rgba, device_pixel_ratio)
    if share < RING_SHARE:
        problems.append(f"the selection ring did not draw round the {SELECTED[0]} swatch: "
                        f"{share:.0%} of its band is in the ring's colour")
    pixels = _patch(rgba, FORGE_PATCH, device_pixel_ratio)
    if float((np.max(np.abs(pixels - lit), axis=1) > 10.0).mean()) < 0.15:
        problems.append("the forged tree did not draw: its patch is bare ground")
    return problems


# ── running it ───────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Rendered:
    """One self-test frame and what is known about it."""

    rgba: NDArray[np.uint8]
    device_pixel_ratio: float
    graphics_api: str
    adapter: str | None
    open_ms: float
    qt_counts: dict[str, int]
    #: Items whose builder failed (``OffscreenFrame.build_failures``): any is a FAIL.
    build_failures: tuple[str, ...] = ()
    #: Qt messages of the render that arrived on another thread than the one that
    #: rendered (``QtMessages.other_threads``): any is a FAIL — the recorder is only
    #: allowed here because there are none, and a frozen exe is where that must hold.
    other_threads: int = 0
    #: Ground tiles the frame shows, and how many tile paints the baker made for them
    #: (one pass paints at least one): anything but ``GROUND_TILES`` shown is a FAIL.
    ground_tiles: int = 0
    ground_tiles_painted: int = 0
    #: ``(ErrorType, message)`` of a bake that failed: a FAIL.
    ground_failure: tuple[str, str] | None = None
    #: Sky textures built for the frame: any is a FAIL (L1.4). The self-test must pass
    #: on a machine without a GPU, where the light probe of ONE sky costs seconds to a
    #: minute and more (measured: 9-13 s on WARP on the dev box, 40-85 s on a CI
    #: runner) — it renders the plain background and the flat fill, and stays that way.
    sky_builds: int = 0


@dataclass(frozen=True, slots=True)
class SelftestResult:
    ok: bool
    #: ``"  OK   …"`` / ``"  FAIL …"`` lines in the format of ``main._run_selftest``.
    lines: tuple[str, ...]
    log_path: Path


def default_log_path() -> Path:
    """Where the self-test log goes: ``OGP_SELFTEST_LOG`` if set, else the app's ONE
    per-user log directory — beside ``app.log`` and ``crash.log``
    (``core.logging_config.resolve_log_dir``).

    Never the temp directory: on Linux ``/tmp`` is shared between users, and a file
    with a predictable name there can be pre-created or symlinked by another local
    user (CWE-377). The directory hangs on the application's name, which the
    caller must have given Qt first (``main._run_selftest`` does, as ``main`` does
    for the crash log).
    """
    override = os.environ.get("OGP_SELFTEST_LOG")
    if override:
        return Path(override)
    from open_garden_planner.core.logging_config import resolve_log_dir

    return resolve_log_dir() / LOG_NAME


def _render(log: RenderLog, qml_dir: Path | None) -> Rendered:
    from ..ground_bake import GroundBaker
    from .offscreen import render_records  # the engine loads here

    # the PRODUCT's baker, with a budget of 0: one tile a pass at least, so the frame
    # is reached through every pass the workspace would run
    baker = GroundBaker(budget_s=0.0, tile_px=GROUND_TILE_PX)
    frame = render_records(records(), shot=SHOT, sun=SUN, ground=GROUND, size=SIZE,
                           registry=registry(), qml_dir=qml_dir, log=log, graphics_info=True,
                           ground_baker=baker, selected=SELECTED, overlays=overlays(),
                           faded=FADED, plant_date=date(2026, 7, 15))
    return Rendered(frame.rgba(), frame.device_pixel_ratio, frame.graphics_api, frame.adapter,
                    frame.open_ms, dict(frame.qt.get("counts", {})),
                    tuple(f"{item_id}: {error}" for item_id, error in frame.build_failures.items()),
                    int(frame.qt.get("other_threads", 0)),
                    int(frame.ground_tiles), int(baker.tiles_painted), frame.ground_failure,
                    int(frame.sky_builds))


def _render_living(log: RenderLog, qml_dir: Path | None) -> NDArray[np.uint8]:
    """The living frame (module docstring, point 7): no sky (the probe would cost tens of
    seconds on WARP), the plain night background."""
    from open_garden_planner.core.scene3d.particles import Emitter, ambient_buffers
    from open_garden_planner.core.scene3d.weather import living_look

    from .offscreen import render_records
    from .shots import PerspectiveShot

    east, north, up = LIVING_LAMP
    glow = ambient_buffers([Emitter("bulb", "lamp", east, north, up, up, 30.0, 1)])
    frame = render_records(records(), shot=PerspectiveShot(LIVING_EYE, LIVING_TARGET, 50.0),
                           sun=LIVING_SUN, ground=GROUND, size=SIZE, registry=registry(),
                           look=living_look(LIVING_SUN, "low", "rain"), qml_dir=qml_dir, log=log,
                           ambient=glow, lamps=[(east, north, up, 1.0)])
    return frame.rgba()


def _render_atmosphere(log: RenderLog, qml_dir: Path | None
                       ) -> tuple[NDArray[np.uint8], NDArray[np.uint8], NDArray[np.uint8]]:
    """The atmosphere frames (module docstring, point 8): the view without a sky (the
    judge's oracle for the plain background), then the atmosphere clear and cloudy."""
    from dataclasses import replace

    from open_garden_planner.core.scene3d.look import ATMOSPHERE, look_for

    from .offscreen import render_records
    from .shots import PerspectiveShot

    look = look_for(ATMOSPHERE_SUN, "low")
    shot = PerspectiveShot(ATMOSPHERE_EYE, ATMOSPHERE_TARGET, 50.0)
    frames = []
    for cloud in (None, 0.0, ATMOSPHERE_CLOUD):
        sky = replace(look.sky, model=ATMOSPHERE, cloud=cloud or 0.0)
        frame = render_records({}, shot=shot, sun=ATMOSPHERE_SUN, ground=GROUND, size=SIZE,
                               look=replace(look, sky=sky), qml_dir=qml_dir, log=log,
                               sky_light=cloud is not None, sky_probe=False)
        frames.append(frame.rgba())
    return frames[0], frames[1], frames[2]


def _check_capture(log: RenderLog, qml_dir: Path | None) -> str:
    """The second View3D in a SHOWN window (L6, ADR-072): a capture at the view's size must
    be the view, pixel for pixel. Returns what was seen; raises when it is not. A session
    that cannot show a window at all says so: nothing here is special to the bundle then."""
    from open_garden_planner.core.scene3d import SceneSync

    from .adapter import Quick3DSink
    from .host import EngineError, Quick3DHost
    from .offscreen import ensure_application, image_rgba

    ensure_application()   # a frame above that failed early may not have made one
    host = Quick3DHost(SIZE, qml_dir=qml_dir, log=log)
    try:
        if not host.renders_3d():
            return f"not exercised: the {host.graphics_api()} backend draws no 3D"
        host.show_behind()
        if not host.wait_ready(30.0):
            return "not exercised: no window could be shown in this session"
        sync = SceneSync(Quick3DSink(host), registry())
        sync.apply(records(), sun=SUN, ground=GROUND)
        host.set_camera(LIVING_EYE, LIVING_TARGET, 40.0)
        ratio = host.device_pixel_ratio()
        size = (round(SIZE[0] * ratio), round(SIZE[1] * ratio))
        if not host.wait_ready(5.0):
            return "not exercised: the window did not come back after the scene was loaded"
        seen = image_rgba(host.grab("selftest-view"))
        taken = image_rgba(host.capture(size, label="selftest-capture"))
        if seen.shape != taken.shape:
            raise EngineError(f"a capture of {taken.shape[:2]} for a view of {seen.shape[:2]}")
        difference = int(np.abs(seen[..., :3].astype(np.int16) - taken[..., :3].astype(np.int16)).max())
        if difference > CAPTURE_MAX_DIFFERENCE:
            raise EngineError(f"the capture differs from the view by up to {difference} levels")
        if float(taken[..., :3].astype(np.float64).std()) < 2.0:
            raise EngineError("the capture and the view are one flat colour")
        return f"{size[0]}x{size[1]} equals the view (at most {difference} levels apart)"
    finally:
        host.close()


def _check_video(log: RenderLog, folder: Path) -> str:
    """Eight frames into an MP4 from the bundle's Qt Multimedia and FFmpeg (L6.2, ADR-072):
    lazily loaded like the old 3D view was (#277), so the only proof it works is doing it.
    Written beside the self-test's log, in the user's own folder, and gone afterwards.
    Returns what was written; raises when nothing was."""
    from PyQt6.QtCore import QEventLoop, QTimer
    from PyQt6.QtGui import QColor, QImage

    from ..video_writer import Mp4Writer, best_codec
    from .host import EngineError
    from .offscreen import ensure_application

    ensure_application()
    if best_codec() is None:
        raise EngineError("Qt Multimedia loaded, but it offers no encoder for an MP4 file")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "OpenGardenPlanner-selftest-video.mp4"
    try:
        writer = Mp4Writer(path, VIDEO_SIZE, 30)
        outcome: list[tuple[bool, str]] = []
        writer.finished.connect(lambda ok, message: outcome.append((ok, message)))

        def pump(milliseconds: int) -> None:
            loop = QEventLoop()
            QTimer.singleShot(milliseconds, loop.quit)
            loop.exec()

        writer.start()
        for index in range(VIDEO_FRAMES):
            image = QImage(VIDEO_SIZE[0], VIDEO_SIZE[1], QImage.Format.Format_RGBX8888)
            image.fill(QColor(40 + index * 20, 120, 60))
            for _attempt in range(VIDEO_ATTEMPTS):
                if writer.write(image):
                    break
                pump(5)
            else:
                raise EngineError("the video encoder never took a frame")
        writer.finish()
        for _attempt in range(VIDEO_ATTEMPTS):
            if outcome:
                break
            pump(5)
        if not outcome or not outcome[0][0]:
            raise EngineError(f"the video did not finish: {outcome or 'no answer'}")
        size = path.stat().st_size if path.is_file() else 0
        if size == 0:
            raise EngineError("the video file is empty")
        log("selftest_video", codec=writer.codec, bytes=size)
        return f"{VIDEO_FRAMES} frames into {size} bytes of {writer.codec}"
    finally:
        path.unlink(missing_ok=True)
        path.with_name(f"{path.stem}.part{path.suffix}").unlink(missing_ok=True)


def run_selftest(log_path: Path | None = None, *, watchdog_s: float | None = WATCHDOG_S,
                 qml_dir: Path | None = None, log: RenderLog | None = None) -> SelftestResult:
    """Import the engine, render the self-test frame, judge it (module docstring).

    Never raises: every failure becomes a ``FAIL`` line and ``ok=False``. Only a
    watchdog ends the process itself (exit code 1), and says so in the log first.

    Standalone it opens its own log at ``log_path`` (default: ``default_log_path()``)
    and bounds the render with ``watchdog_s``. ``main`` runs the WHOLE ``--selftest``
    under one watchdog and one log: it passes that ``log`` and ``watchdog_s=None``
    (``faulthandler`` has one timer per process — a second one here would replace
    the outer one and cancel it on the way out).
    """
    owns_log = log is None
    if log is None:
        path = log_path if log_path is not None else default_log_path()
        log = RenderLog(path, mirror=False)  # stdout carries the verdict lines, the file the detail
    else:
        path = log.path if log.path is not None else default_log_path()
    lines: list[str] = []
    started = time.perf_counter()

    def say(ok: bool, text: str) -> None:
        lines.append(f"  {'OK  ' if ok else 'FAIL'} {text}")
        log("selftest", line=lines[-1].strip())

    for name in ENGINE_MODULES:
        try:
            importlib.import_module(name)
            say(True, f"import {name}")
        except Exception as exc:  # noqa: BLE001 - report every failure, never abort
            say(False, f"import {name} -> {exc}")
    if all(line.startswith("  OK  ") for line in lines):
        try:
            if watchdog_s is None:  # the caller bounds the whole run
                rendered = _render(log, qml_dir)
                living = _render_living(log, qml_dir)
                plain, clear, cloudy = _render_atmosphere(log, qml_dir)
            else:
                with watchdog(watchdog_s, log, what="the 3D self-test frame"):
                    rendered = _render(log, qml_dir)
                    living = _render_living(log, qml_dir)
                    plain, clear, cloudy = _render_atmosphere(log, qml_dir)
            problems = [f"the builder of {failure} failed: the item has no solid"
                        for failure in rendered.build_failures]
            if rendered.other_threads:
                problems.append(
                    f"{rendered.other_threads} Qt message(s) of the render arrived on another "
                    "thread than the one that rendered: the message recorder is not safe here")
            if rendered.ground_failure is not None:
                problems.append("the ground could not be baked: "
                                f"{rendered.ground_failure[0]}: {rendered.ground_failure[1]}")
            if rendered.ground_tiles != GROUND_TILES:
                problems.append(f"the ground shows {rendered.ground_tiles} tiles, "
                                f"expected {GROUND_TILES}")
            if rendered.sky_builds:
                problems.append(
                    f"the self-test built {rendered.sky_builds} sky texture(s): on a machine "
                    "without a GPU its light probe alone takes longer than the whole test may")
            problems += judge_frame(rendered.rgba, rendered.device_pixel_ratio)
            problems += judge_living_frame(living)
            problems += judge_atmosphere_frames(plain, clear, cloudy)
            where = f"{rendered.graphics_api} / {rendered.adapter or 'adapter unknown'}"
            if problems:
                for problem in problems:
                    say(False, f"Qt Quick 3D frame on {where}: {problem}")
            else:
                height, width = rendered.rgba.shape[:2]
                say(True, f"Qt Quick 3D frame {width}x{height} on {where} in "
                          f"{rendered.open_ms:.0f} ms (Garden.qml, {len(SWATCH_KINDS) + 1} materials, "
                          f"a baked ground of {rendered.ground_tiles} tiles in "
                          f"{rendered.ground_tiles_painted} tile paints, the selection ring, "
                          f"the shade and the lines overlays, four screen doors; a rainy "
                          f"night with a garden light; the atmosphere sky, clear and cloudy)")
        except Exception as exc:  # noqa: BLE001 - a QML or shader error arrives here
            say(False, f"Qt Quick 3D render -> {type(exc).__name__}: {exc}")
        # the director's cut (L6): after the frames above, because a shown window and the
        # message recorder they render under must never meet (qt_messages.py)
        try:
            say(True, f"capture view: {_check_capture(log, qml_dir)}")
        except Exception as exc:  # noqa: BLE001 - report every failure, never abort
            say(False, f"capture view -> {type(exc).__name__}: {exc}")
        try:
            say(True, f"video: {_check_video(log, path.parent)}")
        except Exception as exc:  # noqa: BLE001 - report every failure, never abort
            say(False, f"video -> {type(exc).__name__}: {exc}")
    ok = all(line.startswith("  OK  ") for line in lines)
    log("selftest_done", result="PASS" if ok else "FAIL",
        wall_ms=round((time.perf_counter() - started) * 1000.0))
    if owns_log:
        log.close()
    return SelftestResult(ok, tuple(lines), path)
