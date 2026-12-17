"""Developer-only Plant Forge equal-size shot set (#1230, part of #1229).

A still-shot companion to ``scripts/render_beauty_board.py`` for judging plant
shape, silhouette and colour side by side. Every recipe in a run is built at one
``(height_cm, radius_cm, seed)``; the same camera fit (derived only from that
nominal size, never from the mesh), plan date, sun, preset and plain backdrop are
kept across builds. Three views are saved:

* ``above``   orthographic top-down, whole plant fitted with margin;
* ``path``    a person's eye height (165 cm) from a fixed azimuth;
* ``45deg``   a 45-degree elevation view from the same azimuth.

Each result saves the colour frame against the plain backdrop, a silhouette mask
(frame difference against the empty backdrop), and a fixed crop of a branch/leaf
region (the crop rectangle is a fixed fraction of the nominal projected bounds,
so it is identical across builds even when the mesh changes). Every row records
the recipe and item IDs, sun, date/time, preset, actual LOD, nonzero forged count,
camera digest and background digest. Output must be outside the checkout.

    venv/Scripts/python.exe scripts/render_plant_forge_shots.py \
        --out "$env:TEMP/forge-shots-trees" \
        --recipes species/birch,species/oak,species/cherry_tree,species/apple_tree,species/willow,species/japanese_maple \
        --height 420 --radius 180 --seed 303 --size 640x480 --preset high

    # Vegetable-bed silhouette check (equal 35 cm x 20 cm, seed 7):
    venv/Scripts/python.exe scripts/render_plant_forge_shots.py \
        --out "$env:TEMP/forge-shots-veg" \
        --recipes species/cabbage,species/kale,species/lettuce,species/chard \
        --height 35 --radius 20 --seed 7

The full image set is a developer artifact (keep it outside the checkout). The
numeric summary lives in ``quality/forge-control/summary-v1.json``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
for _entry in (str(REPO / "src"), str(HERE), str(REPO)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

import script_isolation  # noqa: E402

if __name__ == "__main__":
    script_isolation.isolate_profile()

import board_probes as probes  # noqa: E402
import forge_control  # noqa: E402

from open_garden_planner.core.plant_art import (  # noqa: E402
    CATEGORIES,
    CATEGORY_SPRITES,
    SPECIES,
    SpriteRef,
    traits_for,
)
from open_garden_planner.core.scene3d import (  # noqa: E402
    Material,
    Params,
    Record,
    SunState,
    Transform,
)
from open_garden_planner.core.scene3d.builders import production_registry  # noqa: E402
from open_garden_planner.core.scene3d.look import PRESETS, look_for  # noqa: E402

DEFAULT_RECIPES: tuple[str, ...] = (
    "species/birch",
    "species/oak",
    "species/cherry_tree",
    "species/apple_tree",
    "species/willow",
    "species/japanese_maple",
)
VIEWS: tuple[str, ...] = ("above", "path", "45deg")
FOV_DEG = 40.0
MARGIN_FRACTION = 0.08
PATH_EYE_CM = 165.0
CAMERA_AZIMUTH_DEG = 210.0
DEFAULT_DATE = "2026-06-21"
DEFAULT_TIME_UTC = "2026-06-21T11:00:00+00:00"
DEFAULT_SUN_ELEV = 40.0
DEFAULT_SUN_AZ = 220.0
DEFAULT_LATITUDE_DEG = 52.0
#: The board's ``forge_scene_plants`` still forces LOD0 for every still frame.
BOARD_LOD_POLICY = "LOD0: offscreen.forge_scene_plants forces LOD0 for still frames"
BOARD_ACTUAL_LOD = 0


def parse_recipes(spec: str) -> list[SpriteRef]:
    """Parse ``species/birch,categories/rose`` (or ``all``) into recipe refs."""
    text = str(spec).strip()
    if not text:
        raise ValueError("--recipes must name at least one recipe or 'all'")
    if text == "all":
        return [
            SpriteRef(group, name)
            for group, names in (("species", SPECIES), ("categories", CATEGORIES))
            for name in sorted(names)
        ]
    refs: list[SpriteRef] = []
    for item in text.split(","):
        token = item.strip()
        if not token:
            continue
        if "/" not in token:
            raise ValueError(f"recipe {token!r} must be GROUP/NAME, e.g. species/birch")
        group, name = token.split("/", 1)
        table = {"species": SPECIES, "categories": CATEGORIES}.get(group)
        if table is None:
            raise ValueError(f"unknown recipe group {group!r}; choose species or categories")
        if name not in table:
            raise ValueError(f"unknown {group} recipe {name!r}")
        ref = SpriteRef(group, name)
        if ref not in refs:
            refs.append(ref)
    if not refs:
        raise ValueError("--recipes selected no recipes")
    return refs


def recipe_label(ref: SpriteRef) -> str:
    return f"{ref.group}/{ref.name}"


def _category_enum(stem: str) -> str:
    for enum_name, sprite in CATEGORY_SPRITES.items():
        if sprite == stem:
            return enum_name
    raise ValueError(f"no category object-type name for {stem!r}")


def _plant_kind(ref: SpriteRef) -> str:
    archetype = traits_for(ref).archetype
    if archetype in ("canopy", "conifer", "palm"):
        return "TREE"
    if archetype in ("mound", "hedge", "cactus"):
        return "SHRUB"
    return "PERENNIAL"


def plant_record(
    ref: SpriteRef,
    height_cm: float,
    radius_cm: float,
    *,
    seed: int,
) -> Record:
    """One production-shaped plant record for ``ref`` at the common control size."""
    label = recipe_label(ref)
    n = 32
    ring = tuple(
        (radius_cm * math.cos(2.0 * math.pi * k / n),
         radius_cm * math.sin(2.0 * math.pi * k / n))
        for k in range(n)
    )
    params: dict[str, Any] = {
        "seed": seed,
        "radius_cm": radius_cm,
    }
    if ref.group == "species":
        params["sprite_species"] = ref.name
        params["plant_category"] = None
    else:
        params["sprite_species"] = ""
        params["plant_category"] = _category_enum(ref.name)
    return Record(
        item_id=label,
        kind=_plant_kind(ref),
        name=ref.name,
        shape="circle",
        footprints=(ring,),
        height_cm=height_cm,
        transform=Transform(east_cm=0.0, north_cm=0.0),
        material=Material("plant"),
        params=Params(params),
    )


def nominal_box_corners(height_cm: float, radius_cm: float) -> np.ndarray:
    """A conservative plant box (1.10 x radius, 0..height) used only for framing."""
    reach = float(radius_cm) * 1.10
    return np.asarray(
        [
            (sx * reach, sy * reach, z)
            for sx in (-1.0, 1.0)
            for sy in (-1.0, 1.0)
            for z in (0.0, float(height_cm))
        ],
        dtype=np.float64,
    )


def _projected_bounds_perspective(
    eye: tuple[float, float, float],
    target: tuple[float, float, float],
    corners: np.ndarray,
    size: tuple[int, int],
) -> tuple[bool, float, float, float, float]:
    camera = probes.Pinhole(eye, target, FOV_DEG, size)
    px, py, front = camera.project(corners)
    if not front.all():
        return False, math.inf, -math.inf, math.inf, -math.inf
    return True, float(px.min()), float(py.min()), float(px.max()), float(py.max())


def _fits(
    bounds: tuple[bool, float, float, float, float],
    size: tuple[int, int],
    margin_fraction: float,
) -> bool:
    ok, x0, y0, x1, y1 = bounds
    if not ok:
        return False
    mx = size[0] * margin_fraction
    my = size[1] * margin_fraction
    return bool(x0 >= mx and x1 <= size[0] - mx and y0 >= my and y1 <= size[1] - my)


def _fit_perspective_distance(
    eye_at: Any,
    target: tuple[float, float, float],
    corners: np.ndarray,
    size: tuple[int, int],
    margin_fraction: float,
) -> float:
    low = 1.0
    high = max(2.0, float(np.linalg.norm(corners.max(axis=0) - corners.min(axis=0))))
    while high < 1.0e8:
        if _fits(_projected_bounds_perspective(eye_at(high), target, corners, size), size, margin_fraction):
            break
        low = high
        high *= 2.0
    else:
        raise ValueError("could not frame the nominal plant box with the requested margin")
    for _ in range(60):
        mid = 0.5 * (low + high)
        if _fits(_projected_bounds_perspective(eye_at(mid), target, corners, size), size, margin_fraction):
            high = mid
        else:
            low = mid
    return high


def _crop_box(
    view: str,
    bbox: tuple[float, float, float, float],
    size: tuple[int, int],
) -> list[int]:
    """A fixed crop rectangle derived only from the nominal projected bounds."""
    x0, y0, x1, y1 = bbox
    width, height = max(x1 - x0, 1.0), max(y1 - y0, 1.0)
    if view == "above":
        cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
    else:
        # Upper right of the fitted plant: a branch/leaf detail region.
        cx, cy = x0 + 0.64 * width, y0 + 0.32 * height
    side = max(24.0, round(0.30 * min(width, height)))
    half = side * 0.5
    left = max(0, int(round(cx - half)))
    top = max(0, int(round(cy - half)))
    right = min(size[0], int(round(cx + half)))
    bottom = min(size[1], int(round(cy + half)))
    if right - left < 8 or bottom - top < 8:
        raise ValueError(f"{view}: crop box collapsed to {(left, top, right, bottom)}")
    return [left, top, right, bottom]


def fit_camera(
    view: str,
    height_cm: float,
    radius_cm: float,
    size: tuple[int, int],
    *,
    margin_fraction: float = MARGIN_FRACTION,
    azimuth_deg: float = CAMERA_AZIMUTH_DEG,
) -> dict[str, Any]:
    """Deterministic camera and fixed crop for an equal-size plant shot.

    Uses only the nominal ``(height_cm, radius_cm)``, the view and the frame size,
    never any built mesh: base and candidate builds get identical cameras, crops,
    sun and backdrop.
    """
    if view not in VIEWS:
        raise ValueError(f"unknown shot view {view!r}; choose from {list(VIEWS)}")
    corners = nominal_box_corners(height_cm, radius_cm)
    target = (0.0, 0.0, float(height_cm) * 0.5)
    azimuth = math.radians(azimuth_deg)
    direction_xy = (math.sin(azimuth), math.cos(azimuth))
    if view == "above":
        reach = float(radius_cm) * 1.10
        available = min(size[0], size[1]) * (1.0 - 2.0 * margin_fraction)
        px_per_cm = available / (2.0 * reach)
        half = reach * px_per_cm
        bbox = (
            size[0] * 0.5 - half,
            size[1] * 0.5 - half,
            size[0] * 0.5 + half,
            size[1] * 0.5 + half,
        )
        return {
            "view": view,
            "kind": "top_down",
            "center": [0.0, 0.0],
            "px_per_cm": round(px_per_cm, 6),
            "size": [int(size[0]), int(size[1])],
            "margin_fraction": float(margin_fraction),
            "nominal_bbox_px": [round(v, 3) for v in bbox],
            "crop_box": _crop_box(view, bbox, size),
            "target": list(target),
            "fov_deg": None,
            "eye": None,
            "distance_cm": None,
        }

    if view == "path":
        def eye_at(distance: float) -> tuple[float, float, float]:
            return (
                float(direction_xy[0] * distance),
                float(direction_xy[1] * distance),
                PATH_EYE_CM,
            )

        distance = _fit_perspective_distance(
            eye_at, target, corners, size, margin_fraction
        )
        eye = eye_at(distance)
        elevation_deg = math.degrees(
            math.atan2(PATH_EYE_CM - target[2], distance)
        )
    else:  # 45deg
        elevation = math.radians(45.0)
        cos_e, sin_e = math.cos(elevation), math.sin(elevation)

        def eye_at(distance: float) -> tuple[float, float, float]:
            return (
                float(target[0] + distance * cos_e * direction_xy[0]),
                float(target[1] + distance * cos_e * direction_xy[1]),
                float(target[2] + distance * sin_e),
            )

        distance = _fit_perspective_distance(
            eye_at, target, corners, size, margin_fraction
        )
        eye = eye_at(distance)
        elevation_deg = 45.0

    ok, x0, y0, x1, y1 = _projected_bounds_perspective(eye, target, corners, size)
    if not ok:
        raise ValueError(f"{view}: nominal plant box lies behind the fitted camera")
    bbox = (x0, y0, x1, y1)
    return {
        "view": view,
        "kind": "perspective",
        "eye": [round(float(v), 4) for v in eye],
        "target": [round(float(v), 4) for v in target],
        "fov_deg": FOV_DEG,
        "distance_cm": round(float(distance), 4),
        "elevation_deg": round(float(elevation_deg), 4),
        "azimuth_deg": float(azimuth_deg),
        "size": [int(size[0]), int(size[1])],
        "margin_fraction": float(margin_fraction),
        "nominal_bbox_px": [round(float(v), 3) for v in bbox],
        "crop_box": _crop_box(view, bbox, size),
    }


def camera_shot(camera: dict[str, Any]) -> Any:
    """Turn a fitted camera dictionary into the engine's shot type."""
    from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot, TopDownShot

    if camera["kind"] == "top_down":
        return TopDownShot(
            center=(float(camera["center"][0]), float(camera["center"][1])),
            px_per_cm=float(camera["px_per_cm"]),
        )
    eye = camera["eye"]
    target = camera["target"]
    return PerspectiveShot(
        eye=(float(eye[0]), float(eye[1]), float(eye[2])),
        target=(float(target[0]), float(target[1]), float(target[2])),
        fov_deg=float(camera["fov_deg"]),
    )


def save_rgb(path: Path, rgb: np.ndarray) -> None:
    from PyQt6.QtGui import QImage

    values = np.ascontiguousarray(rgb, dtype=np.uint8)
    height, width = values.shape[:2]
    image = QImage(
        values.data,
        width,
        height,
        3 * width,
        QImage.Format.Format_RGB888,
    ).copy()
    if not image.save(str(path)):
        raise RuntimeError(f"could not write {path}")


def silhouette_from_frames(colour: np.ndarray, background: np.ndarray) -> np.ndarray:
    """Boolean subject mask: pixels that differ from the empty plain backdrop."""
    difference = np.abs(colour.astype(np.int16) - background.astype(np.int16))
    return difference.max(axis=2) > 6


def output_outside_checkout(out: Path) -> None:
    resolved = out.resolve()
    if resolved.is_relative_to(REPO.resolve()):
        raise ValueError(f"--out must be outside the checkout ({REPO}); got {out}")


def _freeze_digest(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def _render_args(records: dict[str, Record], camera: dict[str, Any], *,
                 sun: SunState, look: Any, day: date, latitude_deg: float,
                 size: tuple[int, int], software: bool) -> dict[str, Any]:
    return {
        "records": records,
        "shot": camera_shot(camera),
        "sun": sun,
        "ground": None,
        "size": size,
        "registry": production_registry(),
        "look": look,
        "plant_date": day,
        "latitude_deg": latitude_deg,
        "show_meadow": False,
        "sky_light": False,
        "prefer_software": software,
        "graphics_info": True,
    }


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="render_plant_forge_shots.py",
        allow_abbrev=False,
        description="Render developer equal-size Plant Forge silhouette/colour shots.",
    )
    parser.add_argument("--out", type=Path, required=True,
                        help="output directory, outside the checkout")
    parser.add_argument("--recipes", default=",".join(DEFAULT_RECIPES),
                        help="comma-separated GROUP/NAME recipes, or 'all'")
    parser.add_argument("--height", type=float, default=420.0, help="common height cm")
    parser.add_argument("--radius", type=float, default=180.0, help="common radius cm")
    parser.add_argument("--seed", type=int, default=303, help="common recipe seed")
    parser.add_argument("--views", default=",".join(VIEWS),
                        help="comma-separated subset of above,path,45deg")
    parser.add_argument("--size", default="640x480", help="WIDTHxHEIGHT")
    parser.add_argument("--preset", default="high")
    parser.add_argument("--date", default=DEFAULT_DATE, help="plan date YYYY-MM-DD")
    parser.add_argument("--time-utc", default=DEFAULT_TIME_UTC)
    parser.add_argument("--sun-elev", type=float, default=DEFAULT_SUN_ELEV)
    parser.add_argument("--sun-az", type=float, default=DEFAULT_SUN_AZ)
    parser.add_argument("--latitude", type=float, default=DEFAULT_LATITUDE_DEG)
    parser.add_argument("--software", action="store_true",
                        help="use the software adapter (no sky; plain backdrop stays)")
    return parser.parse_args(argv)


def _parse_size(text: str) -> tuple[int, int]:
    try:
        width_s, height_s = str(text).lower().split("x", 1)
        width, height = int(width_s), int(height_s)
    except ValueError as error:
        raise ValueError(f"--size must be WIDTHxHEIGHT, got {text!r}") from error
    if width < 64 or height < 64 or width > 4096 or height > 4096:
        raise ValueError(f"--size out of range 64..4096: {text!r}")
    return width, height


def main(argv: list[str] | None = None) -> int:
    script_isolation.isolate()
    args = _parse(sys.argv[1:] if argv is None else argv)
    try:
        output_outside_checkout(args.out)
        size = _parse_size(args.size)
        recipes = parse_recipes(args.recipes)
        views = [v for v in str(args.views).split(",") if v]
        bad_views = [v for v in views if v not in VIEWS]
        if bad_views or not views:
            raise ValueError(f"unknown views {bad_views}; choose from {list(VIEWS)}")
        if args.height <= 0 or args.radius <= 0:
            raise ValueError("--height and --radius must be positive")
        day = date.fromisoformat(args.date)
        if args.preset not in PRESETS:
            raise ValueError(f"unknown preset {args.preset!r}; choose from {list(PRESETS)}")
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    from open_garden_planner.ui.view3d.quick3d import offscreen
    from open_garden_planner.ui.view3d.quick3d.offscreen import image_rgba, render_records
    from open_garden_planner.ui.view3d.quick3d.runlog import RenderLog

    log = RenderLog(out / "shots.log")
    offscreen.ensure_application()
    sun = SunState(elevation_deg=float(args.sun_elev), azimuth_deg=float(args.sun_az))
    look = look_for(sun, args.preset)
    cameras = {
        view: fit_camera(view, args.height, args.radius, size)
        for view in views
    }
    camera_digests = {view: _freeze_digest(camera) for view, camera in cameras.items()}
    backgrounds: dict[str, np.ndarray] = {}
    background_digests: dict[str, str] = {}
    for view in views:
        frame = render_records(
            **_render_args({}, cameras[view], sun=sun, look=look, day=day,
                            latitude_deg=args.latitude, size=size, software=args.software),
            log=log,
        )
        rgb = image_rgba(frame.image)[..., :3].copy()
        backgrounds[view] = rgb
        background_digests[view] = hashlib.sha256(rgb.tobytes()).hexdigest()[:16]
        save_rgb(out / f"background_{view}.png", rgb)

    rows: list[dict[str, Any]] = []
    expected_ids = [recipe_label(ref) for ref in recipes]
    for ref in recipes:
        label = recipe_label(ref)
        record = plant_record(ref, args.height, args.radius, seed=args.seed)
        slug = label.replace("/", "_")
        for view in views:
            camera = cameras[view]
            frame = render_records(
                **_render_args({record.item_id: record}, camera, sun=sun, look=look,
                                day=day, latitude_deg=args.latitude, size=size,
                                software=args.software),
                log=log,
            )
            colour = image_rgba(frame.image)[..., :3].copy()
            background = backgrounds[view]
            mask = silhouette_from_frames(colour, background)
            mask_info = forge_control.mask_metrics(mask)
            silhouette = np.where(mask[..., None], 255, 0).astype(np.uint8)
            silhouette = np.repeat(silhouette, 3, axis=2)
            left, top, right, bottom = camera["crop_box"]
            colour_file = f"{slug}_{view}_colour.png"
            silhouette_file = f"{slug}_{view}_silhouette.png"
            crop_file = f"{slug}_{view}_crop.png"
            crop_silhouette_file = f"{slug}_{view}_crop_silhouette.png"
            save_rgb(out / colour_file, colour)
            save_rgb(out / silhouette_file, silhouette)
            save_rgb(out / crop_file, colour[top:bottom, left:right])
            save_rgb(out / crop_silhouette_file, silhouette[top:bottom, left:right])
            row = {
                "recipe": label,
                "item_id": record.item_id,
                "archetype": traits_for(ref).archetype,
                "view": view,
                "height_cm": float(args.height),
                "radius_cm": float(args.radius),
                "seed": int(args.seed),
                "date": day.isoformat(),
                "build_date": day.isoformat(),
                "time_utc": args.time_utc,
                "sun": {
                    "elevation_deg": float(args.sun_elev),
                    "azimuth_deg": float(args.sun_az),
                },
                "preset": args.preset,
                "size": [int(size[0]), int(size[1])],
                "actual_lod": BOARD_ACTUAL_LOD,
                "lod_policy": BOARD_LOD_POLICY,
                "forged_plants": int(frame.forged_plants),
                "known_plant_count": 1,
                "camera": camera,
                "camera_digest": camera_digests[view],
                "background_digest": background_digests[view],
                "mask": mask_info,
                "crop_box": list(camera["crop_box"]),
                "colour_file": colour_file,
                "silhouette_file": silhouette_file,
                "crop_file": crop_file,
                "crop_silhouette_file": crop_silhouette_file,
                "graphics_api": frame.graphics_api,
                "adapter": frame.adapter,
                "open_ms": round(float(frame.open_ms), 2),
                "label": (
                    f"{label} | {view} | LOD{BOARD_ACTUAL_LOD} (board-forced) | "
                    f"forged={int(frame.forged_plants)} | {day.isoformat()} | "
                    f"sun {args.sun_elev:g}/{args.sun_az:g} | {args.preset}"
                ),
            }
            rows.append(row)

    # Every view must contain every requested plant with nonzero forged geometry.
    for view in views:
        view_rows = [row for row in rows if row["view"] == view]
        forge_control.validate_shot_rows(
            view_rows,
            expected_ids=expected_ids,
            expected_date=day,
        )
    results = {
        "schema_version": 1,
        "tool": "render_plant_forge_shots",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "config": {
            "recipes": expected_ids,
            "height_cm": float(args.height),
            "radius_cm": float(args.radius),
            "seed": int(args.seed),
            "views": views,
            "size": [int(size[0]), int(size[1])],
            "preset": args.preset,
            "date": day.isoformat(),
            "time_utc": args.time_utc,
            "sun": {
                "elevation_deg": float(args.sun_elev),
                "azimuth_deg": float(args.sun_az),
            },
            "background": "plain: ground=None, show_meadow=False, sky_light=False",
            "actual_lod": BOARD_ACTUAL_LOD,
            "lod_policy": BOARD_LOD_POLICY,
            "software": bool(args.software),
        },
        "cameras": cameras,
        "camera_digests": camera_digests,
        "background_digests": background_digests,
        "results": rows,
        "requested_result_count": len(recipes) * len(views),
    }
    if len(rows) != results["requested_result_count"]:
        raise RuntimeError(
            f"wrote {len(rows)} rows for {results['requested_result_count']} recipe/view pairs"
        )
    (out / "results.json").write_text(
        json.dumps(results, indent=2) + "\n", encoding="utf-8"
    )
    log("done", rows=len(rows), recipes=len(recipes), views=len(views))
    log.close()
    print(json.dumps({
        "out": str(out),
        "recipes": len(recipes),
        "views": views,
        "rows": len(rows),
        "config": results["config"],
        "camera_digests": camera_digests,
        "background_digests": background_digests,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
