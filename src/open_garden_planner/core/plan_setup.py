"""Qt-free rules for the plan's own settings: location, guides, background images, seasons.

The operations in ``ui/operations/plan_setup.py`` (#833, ADR-084) validate with these
functions, and the GUI dialogs reach the same rules through those operations, so there is
one copy of each rule. Every refusal is an :class:`~open_garden_planner.core.operations.OperationRefused`
whose sentence tells an agent what to do instead.

Nothing here touches the scene or the project; the functions take plain values and
return plain values.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from open_garden_planner.core.frost_dates import is_valid_frost_date
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.plan_time import LOCATION_TIMEZONE_KEY, plan_timezone
from open_garden_planner.core.plant_regions import (
    REGION_SOURCE_DERIVED,
    REGION_SOURCE_UNSET,
    REGION_SOURCE_USER,
    REGION_SOURCES,
    REGIONS,
    derive_region,
    plan_region,
)
from open_garden_planner.core.solar import plan_place

#: Distinguishes "argument not supplied" from an explicit ``None`` (derive vs unset).
_NOT_SUPPLIED: Any = object()

# --------------------------------------------------------------------------- location

#: The elevation range of the Set Garden Location dialog, in metres. The dialog stores
#: ``-9999`` for "not set", so a real elevation is strictly above it.
ELEVATION_MIN_M = -9998.0
ELEVATION_MAX_M = 9000.0
#: The longest hardiness-zone text accepted ("7b", "Zone 8a"); the zone is a label.
ZONE_MAX_CHARS = 64

LOCATION_FIELDS = (
    "latitude",
    "longitude",
    "elevation_m",
    "last_spring_frost",
    "first_fall_frost",
    "hardiness_zone",
    "timezone",
)


def check_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise OperationRefused("invalid_number", f"{name} must be a number, got {value!r}.")
    try:
        number = float(value)
    except OverflowError:
        raise OperationRefused("invalid_number", f"{name} is too large.") from None
    if not math.isfinite(number):
        raise OperationRefused("invalid_number", f"{name} must be a finite number.")
    return number


def _frost(value: Any, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise OperationRefused("invalid_frost_date", f"{name} must be text in 'MM-DD' form.")
    text = value.strip()
    if not text:
        return None
    if not is_valid_frost_date(text):
        raise OperationRefused(
            "invalid_frost_date",
            f"{name} {text!r} is not a calendar date in 'MM-DD' form (for example '05-10'). "
            "Use a real month and day; '02-29' is accepted, '02-30' is not.",
        )
    return text


def build_location(
    *,
    latitude: Any,
    longitude: Any,
    elevation_m: Any = None,
    last_spring_frost: Any = None,
    first_fall_frost: Any = None,
    hardiness_zone: Any = None,
    timezone: Any = None,
    region: Any = _NOT_SUPPLIED,
    region_source: Any = _NOT_SUPPLIED,
    current: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The plan's location dict for these values, checked; the same shape the dialog writes.

    ``current`` is the stored location: a time-zone name that is already stored stays
    acceptable even if this machine does not know it (the dialog keeps such a zone too).

    ``region`` and ``region_source`` are the additive plan-region keys (ADR-091,
    FR-PLANT-27). With both omitted, a narrow coordinate match derives a region
    (``region_source: derived``); an explicit region is stored with ``user`` unless a
    source is given; ``region_source: unset`` stores no region and is not derived on
    reopen. A legacy location with no region keys keeps its exact old shape.

    Raises:
        OperationRefused: a value is out of range or not of the right kind.
    """
    lat = check_number(latitude, "latitude")
    lon = check_number(longitude, "longitude")
    if not -90.0 <= lat <= 90.0:
        raise OperationRefused(
            "latitude_out_of_range", f"latitude must be between -90 and 90 (north positive), got {lat}."
        )
    if not -180.0 <= lon <= 180.0:
        raise OperationRefused(
            "longitude_out_of_range",
            f"longitude must be between -180 and 180 (east positive), got {lon}.",
        )
    data: dict[str, Any] = {"latitude": lat, "longitude": lon}
    if elevation_m is not None:
        elevation = check_number(elevation_m, "elevation_m")
        if not ELEVATION_MIN_M <= elevation <= ELEVATION_MAX_M:
            raise OperationRefused(
                "elevation_out_of_range",
                f"elevation_m must be between {ELEVATION_MIN_M:.0f} and {ELEVATION_MAX_M:.0f} "
                f"metres, got {elevation}. Leave it out when the elevation is not known.",
            )
        data["elevation_m"] = elevation
    frost: dict[str, Any] = {}
    spring = _frost(last_spring_frost, "last_spring_frost")
    fall = _frost(first_fall_frost, "first_fall_frost")
    if spring:
        frost["last_spring_frost"] = spring
    if fall:
        frost["first_fall_frost"] = fall
    if hardiness_zone is not None:
        if not isinstance(hardiness_zone, str):
            raise OperationRefused("invalid_zone", "hardiness_zone must be text such as '7b'.")
        zone = hardiness_zone.strip()
        if len(zone) > ZONE_MAX_CHARS:
            raise OperationRefused(
                "invalid_zone", f"hardiness_zone is limited to {ZONE_MAX_CHARS} characters."
            )
        if zone:
            frost["hardiness_zone"] = zone
    if frost:
        data["frost_dates"] = frost
    if timezone is not None:
        if not isinstance(timezone, str):
            raise OperationRefused(
                "unknown_timezone", "timezone must be an IANA name such as 'Europe/Berlin'."
            )
        name = timezone.strip()
        if name:
            stored = (current or {}).get(LOCATION_TIMEZONE_KEY)
            if name != stored and plan_timezone({LOCATION_TIMEZONE_KEY: name}) is None:
                raise OperationRefused(
                    "unknown_timezone",
                    f"{name!r} is not a known time zone. Use an IANA name such as "
                    "'Europe/Berlin', or leave timezone out to follow this computer's zone.",
                )
            data[LOCATION_TIMEZONE_KEY] = name
    if (
        region_source not in (_NOT_SUPPLIED, None)
        and region_source not in REGION_SOURCES
    ):
        raise OperationRefused(
            "invalid_region_source",
            f"region_source must be 'derived', 'user' or 'unset', got {region_source!r}.",
        )
    source = None if region_source in (_NOT_SUPPLIED, None) else region_source
    supplied_region = None if region is _NOT_SUPPLIED else region
    if supplied_region is not None and (
        not isinstance(supplied_region, str) or supplied_region.strip() not in REGIONS
    ):
        # Validate a supplied id even when the source is 'unset': an unknown id is
        # never silently accepted, whichever branch stores the result.
        raise OperationRefused(
            "unknown_region",
            f"region must be one of {', '.join(REGIONS)}, got {supplied_region!r}.",
        )
    if source == REGION_SOURCE_UNSET:
        # Explicitly unset: persist only the source so a save/reopen keeps it unset
        # and no derivation is applied to this location.
        data["region_source"] = REGION_SOURCE_UNSET
    else:
        chosen: str | None
        if supplied_region is not None:
            chosen = supplied_region.strip()
            chosen_source = source or REGION_SOURCE_USER
        else:
            if source == REGION_SOURCE_USER:
                raise OperationRefused(
                    "unknown_region",
                    f"region is required when region_source is 'user'; known regions: "
                    f"{', '.join(REGIONS)}.",
                )
            chosen = derive_region(lat, lon)
            chosen_source = REGION_SOURCE_DERIVED
        if chosen is not None:
            data["region"] = chosen
            data["region_source"] = chosen_source
    return data


def location_params(location: Mapping[str, Any]) -> dict[str, Any]:
    """The keyword arguments of ``set_garden_location`` that store ``location`` (the dialog's answer)."""
    frost = location.get("frost_dates")
    frost = frost if isinstance(frost, Mapping) else {}
    return {
        "latitude": location.get("latitude"),
        "longitude": location.get("longitude"),
        "elevation_m": location.get("elevation_m"),
        "last_spring_frost": frost.get("last_spring_frost"),
        "first_fall_frost": frost.get("first_fall_frost"),
        "hardiness_zone": frost.get("hardiness_zone"),
        "timezone": location.get(LOCATION_TIMEZONE_KEY),
        "region": location.get("region"),
        "region_source": location.get("region_source"),
    }


def location_view(location: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """A stored location as the flat dict ``get_garden_location`` returns, or ``None``."""
    if not isinstance(location, Mapping):
        return None
    if plan_place(location) is None:
        return None  # a hand-edited plan whose coordinates are no place reads as none

    def text(value: Any) -> str | None:
        return value if isinstance(value, str) and value else None

    def number(value: Any) -> float | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value) if math.isfinite(float(value)) else None

    params = location_params(location)
    view: dict[str, Any] = {
        "latitude": number(params["latitude"]),
        "longitude": number(params["longitude"]),
        "elevation_m": number(params["elevation_m"]),
        "last_spring_frost": text(params["last_spring_frost"]),
        "first_fall_frost": text(params["first_fall_frost"]),
        "hardiness_zone": text(params["hardiness_zone"]),
        "timezone": text(params["timezone"]),
    }
    # Additive keys, included only when the stored location carries region data, so
    # a legacy location without a region keeps exactly its old dict shape.
    if "region" in location or "region_source" in location:
        region, source = plan_region(location)
        view["region"] = region
        view["region_source"] = source
    return view


# --------------------------------------------------------------------------- guides

#: The most guides one plan may carry. A real plan has a handful.
MAX_GUIDES = 1000
ORIENTATIONS = ("horizontal", "vertical")


def parse_guides(
    raw: Any, width_cm: float, height_cm: float, *, bounded: bool = True
) -> list[tuple[bool, float]]:
    """The ``guides`` argument as ``(is_horizontal, position)`` pairs, checked.

    A horizontal guide's position is a scene y value (north positive, 0 at the south edge),
    a vertical guide's an x value (east positive, 0 at the west edge). ``bounded`` keeps
    every guide on the canvas (``0..height`` and ``0..width``); the GUI places a guide off
    the canvas too (a ruler reaches past the edge), so its call passes ``bounded=False``.

    Raises:
        OperationRefused: not a list, an entry of the wrong shape, an unknown orientation,
            a position that is not a finite number or lies off the canvas, or too many guides.
    """
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise OperationRefused(
            "not_a_list",
            "guides must be a list of {orientation, position_cm} objects (an empty list "
            "removes every guide).",
        )
    if len(raw) > MAX_GUIDES:
        raise OperationRefused("too_many_guides", f"A plan holds at most {MAX_GUIDES} guides.")
    parsed: list[tuple[bool, float]] = []
    for index, entry in enumerate(raw):
        if not isinstance(entry, Mapping):
            raise OperationRefused(
                "invalid_guide",
                f"guides[{index}] must be an object with 'orientation' and 'position_cm'.",
            )
        missing = [key for key in ("orientation", "position_cm") if key not in entry]
        if missing:
            raise OperationRefused(
                "invalid_guide",
                f"guides[{index}] needs both 'orientation' and 'position_cm'; {missing[0]!r} is missing.",
            )
        extra = sorted(set(entry) - {"orientation", "position_cm"})
        if extra:
            raise OperationRefused(
                "invalid_guide",
                f"guides[{index}] has an unknown field {extra[0]!r}; use 'orientation' and "
                "'position_cm' only.",
            )
        orientation = entry.get("orientation")
        if orientation not in ORIENTATIONS:
            raise OperationRefused(
                "invalid_orientation",
                f"guides[{index}].orientation must be 'horizontal' or 'vertical', got {orientation!r}.",
            )
        position = check_number(entry.get("position_cm"), f"guides[{index}].position_cm")
        horizontal = orientation == "horizontal"
        if bounded:
            limit = height_cm if horizontal else width_cm
            if not 0.0 <= position <= limit:
                axis = "y (north)" if horizontal else "x (east)"
                raise OperationRefused(
                    "guide_off_canvas",
                    f"guides[{index}] at {position:g} cm is outside the canvas: a "
                    f"{orientation} guide's position is its {axis} value, between 0 and "
                    f"{limit:g} cm. Resize the canvas first with set_canvas_size, or pick a "
                    "position on the canvas.",
                )
        parsed.append((horizontal, position))
    return parsed


def guide_view(is_horizontal: bool, position: float) -> dict[str, Any]:
    """One guide as the dict ``list_guides`` returns."""
    return {"orientation": "horizontal" if is_horizontal else "vertical", "position_cm": position}


# --------------------------------------------------------------------------- background image

#: The file types the Import Background Image dialog offers.
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")


def check_image_path(file_path: Any, *, base_dir: Path | None = None) -> Path:
    """The image file an import names, checked before any image is decoded.

    A relative ``file_path`` is joined to ``base_dir`` (the plan's folder, where the
    GUI's dialogs open), never to the process's working folder (#199). The Import
    Background Image operation resolves the path first (so the agent path policy sees
    the effective path); it then passes an absolute path, for which ``base_dir`` is not
    needed.

    Raises:
        OperationRefused: empty, no such file, not a file, not one of
            :data:`IMAGE_EXTENSIONS`, or a relative path with no base folder.
    """
    if not isinstance(file_path, str) or not file_path.strip():
        raise OperationRefused("no_file", "file_path is required: the path of a png, jpg, jpeg, tif, tiff or bmp image.")
    path = Path(file_path.strip()).expanduser()
    if not path.is_absolute():
        if base_dir is None:
            raise OperationRefused(
                "no_folder",
                "A relative image path needs a base folder; the import resolves it "
                "against the open plan's folder.",
            )
        path = base_dir / path
    if path.suffix.lower() not in IMAGE_EXTENSIONS:
        raise OperationRefused(
            "unsupported_image_type",
            f"{path.name!r} is not a supported image. Use a file ending in "
            f"{', '.join(IMAGE_EXTENSIONS)}.",
        )
    if not path.exists():
        raise OperationRefused("no_such_file", f"No such image file: {path}")
    if not path.is_file():
        raise OperationRefused("not_a_file", f"Not a file: {path}")
    return path


def calibrated_scale_factor(
    scene_distance_cm: float, current_scale_factor: float, real_distance_cm: float
) -> float:
    """The scale factor (image pixels per centimetre) after measuring a known distance.

    The two measured points lie ``scene_distance_cm`` apart in the scene, where the image
    is drawn at ``1 / current_scale_factor`` scene units per pixel, so they are
    ``scene_distance_cm * current_scale_factor`` image pixels apart. The new factor makes
    that many pixels equal ``real_distance_cm``. For an uncalibrated image (factor 1)
    this is the plain ``pixels / centimetres`` the dialog always computed.

    Raises:
        OperationRefused: a distance that is not a finite number above 0, or two points
            that coincide.
    """
    real = check_number(real_distance_cm, "real_distance_cm")
    if real <= 0:
        raise OperationRefused(
            "invalid_distance", "real_distance_cm must be above 0: the real length between the two points."
        )
    if not scene_distance_cm > 0:
        raise OperationRefused(
            "same_points",
            "The two points are the same; give two different points on the image, a known "
            "distance apart.",
        )
    factor = scene_distance_cm * current_scale_factor / real
    if not (math.isfinite(factor) and factor > 0):
        raise OperationRefused(
            "invalid_distance", "These points and this distance give an image scale that cannot be used."
        )
    return factor


# --------------------------------------------------------------------------- seasons

SEASON_YEAR_MIN = 2000
SEASON_YEAR_MAX = 2100


def suggest_season_path(current_file: Path, year: int) -> Path:
    """The season file the Season Manager suggests: next to the plan, ``<name>_<year>.ogp``.

    A trailing ``_<digits>`` of the plan's own name is dropped first, so
    ``MyGarden_2024.ogp`` suggests ``MyGarden_2025.ogp``.
    """
    parts = current_file.stem.rsplit("_", 1)
    base = parts[0] if len(parts) == 2 and parts[1].isdigit() else current_file.stem
    return current_file.parent / f"{base}_{year}.ogp"


def season_entries(
    season_year: int | None, linked: Sequence[Mapping[str, Any]], current_file: Path | None
) -> list[dict[str, Any]]:
    """The plan's linked seasons as ``list_seasons`` reports them, oldest year first.

    A relative link is resolved against the plan's folder, as the Season Manager does.
    """
    entries: list[dict[str, Any]] = []
    for season in linked:
        year = season.get("year")
        file_text = season.get("file") or ""
        resolved: Path | None
        if current_file is not None and file_text and not Path(file_text).is_absolute():
            resolved = current_file.parent / file_text
        else:
            resolved = Path(file_text) if file_text else None
        entries.append(
            {
                "year": year if isinstance(year, int) and not isinstance(year, bool) else None,
                "file": file_text,
                "file_path": str(resolved) if resolved is not None else None,
                "exists": bool(resolved is not None and resolved.exists()),
                "is_current": bool(season_year is not None and year == season_year),
            }
        )
    entries.sort(key=lambda e: (e["year"] is None, e["year"] or 0))
    return entries
