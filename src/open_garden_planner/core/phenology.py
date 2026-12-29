"""Seasonal phenology evaluator for the 2D plan and 3D plants (#387, #839).

Computes shader/material values (`leaf_density`, `autumn_color`, `bloom`,
`ripeness`, `snow`, plus linear/sRGB foliage and accent tints) for any plant on
a given `plan_date` and `latitude_deg`:

- **Hemisphere shift**: Southern Hemisphere latitudes (`latitude_deg < 0`) shift
  the seasonal cycle by 6 months (`+182.5` days / `+6` calendar months), so
  deciduous trees are bare in January at `52° N` and in July at `35° S`.
- **Evergreens never bare**: When `traits.deciduous` is `False`, `leaf_density`
  is `1.0` and `autumn_color` is `0.0` on every day of the year in both
  hemispheres.
- **Existence boundary (`#315`)**: Whether a plant exists at all on `plan_date`
  is decided exclusively by `#315` (`core.plan_timeline`); this module only
  evaluates seasonal appearance for existing plants and never hides or removes
  a plant item.
- **60 fps date scrub**: Scrubbing 300 plants across dates updates shader/material
  values without rebuilding meshes (`<= 16 ms` budget).

Qt-free: standard library + NumPy + `core.plant_art` + `core.scene3d` only.
"""

from __future__ import annotations

import calendar
import datetime
import math
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Final

from open_garden_planner.models.plant_data import (
    DEFAULT_FROST_ANCHOR,
    FROST_ANCHOR_FIRST,
    parse_frost_anchor,
)

from .frost_dates import parse_frost
from .plant_art import (
    PALETTES,
    PLANT_KINDS,
    SpriteRef,
    Traits3D,
    recipe_for,
    traits_for,
)
from .plant_art.traits3d import layered_recipe_json, traits_with_override_json
from .scene3d import Record, srgb_to_linear
from .scene3d.builders.plants import plant_sprite
from .scene3d.record import PARAM_CALENDAR_ANCHOR, PARAM_TRAITS3D_OVERRIDE, ParamValue
from .solar import plan_place

#: Default temperate Northern-Hemisphere latitude when a plan has no coordinates set.
DEFAULT_LATITUDE_DEG: Final[float] = 52.0

#: Snow highlight colour in linear light (shaded below 1.0 so low winter sun never clips).
SNOW_LINEAR_RGB: Final[tuple[float, float, float]] = (0.68, 0.71, 0.75)


def _linear_channel_to_srgb8(val: float) -> int:
    c = min(max(float(val), 0.0), 1.0)
    srgb = c * 12.92 if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055
    return int(min(max(round(srgb * 255.0), 0), 255))


def _linear_to_srgb8(rgba: tuple[float, float, float, float]) -> tuple[int, int, int, int]:
    return (
        _linear_channel_to_srgb8(rgba[0]),
        _linear_channel_to_srgb8(rgba[1]),
        _linear_channel_to_srgb8(rgba[2]),
        int(min(max(round(float(rgba[3]) * 255.0), 0), 255)),
    )


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    if edge1 == edge0:
        return 1.0 if x >= edge1 else 0.0
    t = min(max((x - edge0) / (edge1 - edge0), 0.0), 1.0)
    return t * t * (3.0 - 2.0 * t)


def plan_latitude(location: object) -> float:
    """The latitude of ``plan_place`` — or, with no place, ``DEFAULT_LATITUDE_DEG``."""
    place = plan_place(location)
    return place[0] if place is not None else DEFAULT_LATITUDE_DEG


def seasonal_day_of_year(plan_date: datetime.date, latitude_deg: float = DEFAULT_LATITUDE_DEG) -> float:
    """Return 0-based seasonal day-of-year in `[0.0, 365.0)`, shifted by 6 months when `latitude_deg < 0`."""
    doy0 = float(plan_date.timetuple().tm_yday - 1)
    # Normalise leap years onto a 365-day seasonal circle
    is_leap = (plan_date.year % 4 == 0 and plan_date.year % 100 != 0) or (plan_date.year % 400 == 0)
    if is_leap:
        doy0 = doy0 * (365.0 / 366.0)
    if float(latitude_deg) < 0.0:
        doy0 = (doy0 + 182.5) % 365.0
    return doy0


def seasonal_month(plan_date: datetime.date, latitude_deg: float = DEFAULT_LATITUDE_DEG) -> int:
    """Return seasonal month `(1..12)`, shifted by 6 months in the Southern Hemisphere (`latitude_deg < 0`)."""
    m = int(plan_date.month)
    if float(latitude_deg) < 0.0:
        return ((m - 1 + 6) % 12) + 1
    return m


#: #943: a lawn's and the meadow's colour through the year, as an sRGB multiplier on
#: the plan's own grass. The seasonal day is 0 on 1 January (northern hemisphere).
#: A dormant winter is browner and paler, spring fresh and bright, late summer dry;
#: summer proper is exactly the plan's colour (the value every existing board measured).
LAWN_SEASON_TINTS: Final = (
    (0.0, (0.72, 0.63, 0.47)),      # dormant January
    (74.0, (0.80, 0.82, 0.60)),     # March: first growth
    (104.0, (0.91, 1.00, 0.76)),    # mid April: fresh
    (134.0, (1.00, 1.00, 1.00)),    # May: summer
    (242.0, (1.00, 1.00, 1.00)),    # late August
    (272.0, (1.03, 0.94, 0.63)),    # late September: dry
    (303.0, (0.93, 0.79, 0.51)),    # late October: autumn
    (334.0, (0.79, 0.69, 0.51)),    # December: back to dormancy
)


#: Quantisation grid (in seasonal days) shared by lawn and meadow (#943 / PF-L3D-38):
#: 4-day steps move all three RGB channels together (<= 65 transitions across a full
#: 365-day year, so >82 % of daily steps trigger zero ground tile re-bakes or meadow
#: uniform churn). The steepest tint step is ~5.6 luma levels; in the render tier's
#: 24-frame DST window the steepest whole-frame step is 3.36, under the 4.0 bound.
#: Summer holds exact (1.0, 1.0, 1.0), and lawn and meadow stay bit-identical on
#: every date.
LAWN_TINT_STEP_DAYS: Final[float] = 4.0


def _tint_at_seasonal_day(day: float) -> tuple[float, float, float]:
    points = LAWN_SEASON_TINTS
    for index, (start, first) in enumerate(points):
        end, second = points[(index + 1) % len(points)]
        span = (end - start) if index + 1 < len(points) else (365.0 - start + end)
        reached = (day - start) if index + 1 < len(points) else (
            day - start if day >= start else 365.0 - start + day)
        if 0.0 <= reached <= span:
            share = reached / span if span > 0.0 else 0.0
            return tuple(round(a + (b - a) * share, 5)  # type: ignore[return-value]
                         for a, b in zip(first, second, strict=True))
    return (1.0, 1.0, 1.0)


def seasonal_ground_tint(plan_date: datetime.date,
                         latitude_deg: float = DEFAULT_LATITUDE_DEG,
                         *,
                         step_days: float = LAWN_TINT_STEP_DAYS) -> tuple[float, float, float]:
    """The lawn and meadow colour multiplier on ``plan_date`` (#943).

    Linear in the seasonal day between the keyframes above, wrapping across New Year;
    the Southern Hemisphere uses the same broadleaf seasons six months later.
    By default (``step_days=LAWN_TINT_STEP_DAYS``), non-summer days snap to one shared
    4-day grid so both baked lawns and the open-ground meadow stay bit-identical
    while year playback avoids daily tile re-bakes; summer stays exact ``(1, 1, 1)``.
    """
    day = seasonal_day_of_year(plan_date, latitude_deg)
    exact = _tint_at_seasonal_day(day)
    if step_days <= 0.0 or exact == (1.0, 1.0, 1.0):
        return exact
    snapped = (round(day / step_days) * step_days) % 365.0
    return _tint_at_seasonal_day(snapped)


@lru_cache(maxsize=64)
def _palette_autumn_multiplier(summer_pal_name: str, autumn_pal_name: str) -> tuple[float, float, float]:
    """Compute linear-light RGB multiplier that shifts `summer_pal_name` toward `autumn_pal_name`."""
    s_pal = PALETTES.get(summer_pal_name, PALETTES["fresh"])
    a_pal = PALETTES.get(autumn_pal_name, PALETTES["autumn"])

    sr0, sg0, sb0 = srgb_to_linear(s_pal["t0"])[:3]
    sr1, sg1, sb1 = srgb_to_linear(s_pal["b1"])[:3]
    ar0, ag0, ab0 = srgb_to_linear(a_pal["t0"])[:3]
    ar1, ag1, ab1 = srgb_to_linear(a_pal["b1"])[:3]

    s_mean = (0.5 * (sr0 + sr1), 0.5 * (sg0 + sg1), 0.5 * (sb0 + sb1))
    a_mean = (0.5 * (ar0 + ar1), 0.5 * (ag0 + ag1), 0.5 * (ab0 + ab1))

    if summer_pal_name == autumn_pal_name:
        # Warm golden-amber boost when the base palette is already `autumn` or `redleaf`
        return (1.15, 0.86, 0.62)

    mr = min(max(a_mean[0] / max(s_mean[0], 0.03), 0.35), 2.10)
    mg = min(max(a_mean[1] / max(s_mean[1], 0.03), 0.35), 1.60)
    mb = min(max(a_mean[2] / max(s_mean[2], 0.03), 0.25), 1.35)
    return (float(mr), float(mg), float(mb))


@lru_cache(maxsize=64)
def _palette_anchors(summer_pal_name: str, autumn_pal_name: str) -> tuple[
        tuple[float, float, float], ...]:
    """The summer and autumn palettes' dark and light linear anchors (#941).

    In ``PALETTES`` (``plant_forge/foliage.py``), ``b0`` is the darkest base colour
    and ``t1`` is the lightest tip colour (``luma(b0) < luma(t1)`` for every palette).
    The shader maps each leaf's position between the summer anchors onto the autumn
    anchors, so every leaf keeps its own tone inside the palette's ramp instead of
    taking one clamped channel multiplier.
    """
    def pair(name: str) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        palette = PALETTES.get(name, PALETTES["fresh"])
        dark = tuple(float(channel) for channel in srgb_to_linear(palette["b0"])[:3])
        light = tuple(float(channel) for channel in srgb_to_linear(palette["t1"])[:3])
        return dark, light  # type: ignore[return-value]

    summer_dark, summer_light = pair(summer_pal_name)
    autumn_dark, autumn_light = pair(autumn_pal_name)
    return summer_dark, summer_light, autumn_dark, autumn_light


def map_autumn_leaves(
    colors_linear: object,
    state: PhenologyState,
) -> tuple[tuple[float, float, float], ...]:
    """Apply the foliage shader's exact two-anchor autumn ramp and snow tint (#941, #895).

    ``colors_linear`` is any sequence/array of linear ``(r, g, b)`` tuples. Used by
    falling leaves (``core/scene3d/particles.py``) and tests so CPU leaf colours match
    ``foliage.frag`` without drift.
    """
    def _luma(rgb: tuple[float, float, float]) -> float:
        return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]

    low = _luma(state.summer_dark_linear)
    high = max(_luma(state.summer_light_linear), low + 1e-4)
    span = high - low
    ad = state.autumn_dark_linear
    al = state.autumn_light_linear
    mix = state.autumn_color
    sr, sg, sb = state.foliage_snow_tint_linear
    out: list[tuple[float, float, float]] = []
    for row in colors_linear:  # type: ignore[attr-defined]
        r, g, b = float(row[0]), float(row[1]), float(row[2])
        tone = min(max((_luma((r, g, b)) - low) / span, 0.0), 1.0)
        ar = ad[0] + (al[0] - ad[0]) * tone
        ag = ad[1] + (al[1] - ad[1]) * tone
        ab = ad[2] + (al[2] - ad[2]) * tone
        mr = (r + (ar - r) * mix) * sr
        mg = (g + (ag - g) * mix) * sg
        mb = (b + (ab - b) * mix) * sb
        out.append((mr, mg, mb))
    return tuple(out)


@dataclass(frozen=True, slots=True)
class PhenologyState:
    """Evaluated seasonal shader and material parameters for one plant on a date."""

    leaf_density: float
    autumn_color: float
    autumn_tint_linear: tuple[float, float, float]
    bloom: float
    ripeness: float
    snow: float
    foliage_tint_linear: tuple[float, float, float]
    foliage_tint_rgba: tuple[int, int, int, int]
    accent_opacity: float
    accent_tint_linear: tuple[float, float, float]
    accent_tint_rgba: tuple[int, int, int, int]
    #: #941: the two ANCHORS of a crown's seasonal ramp, linear. The shader maps each
    #: leaf's summer tone from the summer pair onto the autumn pair, instead of applying
    #: one multiplier that leaves dark leaves olive and light ones salmon.
    summer_dark_linear: tuple[float, float, float] = (0.0, 0.0, 0.0)
    summer_light_linear: tuple[float, float, float] = (1.0, 1.0, 1.0)
    autumn_dark_linear: tuple[float, float, float] = (0.0, 0.0, 0.0)
    autumn_light_linear: tuple[float, float, float] = (1.0, 1.0, 1.0)
    #: #941: the multiplier the foliage SHADER and falling leaves still apply (snow dust
    #: only): the autumn hue comes from the two anchors (``foliage.frag`` and
    #: ``map_autumn_leaves``), so the legacy ``foliage_tint_linear`` multiplier is kept
    #: only for backwards-compatible inspection and is never applied to leaves.
    foliage_snow_tint_linear: tuple[float, float, float] = (1.0, 1.0, 1.0)

    @property
    def autumn_mix(self) -> float:
        """Alias for `autumn_color` (`0.0 .. 1.0`)."""
        return self.autumn_color

    @property
    def foliage_opacity(self) -> float:
        """Screen-door opacity (`uOpacity` / `fade`) for `PART_FOLIAGE`."""
        return self.leaf_density

    def shader_values(self) -> dict[str, float | tuple[float, float, float]]:
        """Return shader uniform dictionary for `PART_FOLIAGE` and `PART_ACCENTS`."""
        return {
            "leaf_density": self.leaf_density,
            "autumn_color": self.autumn_color,
            "autumn_tint_linear": self.autumn_tint_linear,
            "bloom": self.bloom,
            "ripeness": self.ripeness,
            "snow": self.snow,
            "uOpacity": self.leaf_density,
            "uTint": self.foliage_snow_tint_linear,
            "uAutumn": self.autumn_color,
            "uSummerDark": self.summer_dark_linear,
            "uSummerLight": self.summer_light_linear,
            "uAutumnDark": self.autumn_dark_linear,
            "uAutumnLight": self.autumn_light_linear,
            "accent_uOpacity": self.accent_opacity,
            "accent_uTint": self.accent_tint_linear,
        }


def _month_window_weight(
    plan_date: datetime.date,
    latitude_deg: float,
    months_nh: tuple[int, ...],
    *,
    ramp_from: float = 1.0,
) -> float:
    """Evaluate `[0.0 .. 1.0]` weight for `plan_date` against Northern-Hemisphere `months_nh`."""
    if not months_nh:
        return 0.0
    s_month = seasonal_month(plan_date, latitude_deg)
    if s_month not in months_nh:
        return 0.0
    if len(months_nh) == 1 or ramp_from >= 1.0:
        return 1.0
    idx = months_nh.index(s_month)
    day_frac = min(max((plan_date.day - 1) / 30.0, 0.0), 1.0)
    progress = (idx + day_frac) / max(len(months_nh), 1)
    return float(min(max(ramp_from + (1.0 - ramp_from) * progress, 0.0), 1.0))


#: Flowers open over this many days at the start of their bloom window and fade over as
#: many at its end (#940, review 2): the window's months are whole, a plant's flowering is
#: not - a step on the 1st of the month popped a whole tree in or out of flower.
BLOOM_RAMP_DAYS: Final[float] = 10.0
#: A spring bulb's leaves come up and die back over this many days at each end of its
#: ``Traits3D.leaf_months`` (#963): a step on the 1st of a month would pop a whole
#: clump of straps in or out.
BULB_LEAF_RAMP_DAYS: Final[float] = 14.0
#: Ripeness starts here on a harvest window's first day (the rest of the 0..1 scale is
#: the window's progress). The 3D fruit fade uses the same floor in ``Garden.qml``; a
#: cross-language test pins the two together.
RIPENESS_PROGRESS_FROM: Final[float] = 0.55
#: A month's mean length, for the whole months of a window before and after the current.
_MEAN_MONTH_DAYS: Final[float] = 365.25 / 12.0


def _month_run_days(
    plan_date: datetime.date, latitude_deg: float, months_nh: tuple[int, ...],
) -> tuple[float, float] | None:
    """``(days since, days until)`` the run of consecutive window months holding
    ``plan_date`` began / ends (cyclic: a December runs into January); None outside the
    window; both infinite for a window of all twelve months."""
    months = set(months_nh)
    s_month = seasonal_month(plan_date, latitude_deg)
    if s_month not in months:
        return None
    if len(months) >= 12:
        return math.inf, math.inf
    before = after = 0
    while ((s_month - 2 - before) % 12) + 1 in months:
        before += 1
    while ((s_month + after) % 12) + 1 in months:
        after += 1
    month_days = calendar.monthrange(plan_date.year, plan_date.month)[1]
    return (before * _MEAN_MONTH_DAYS + (plan_date.day - 1),
            after * _MEAN_MONTH_DAYS + (month_days - plan_date.day))


def _bloom_weight(plan_date: datetime.date, latitude_deg: float, months_nh: tuple[int, ...]) -> float:
    """``0..1``: 1 inside the bloom window, opening over its first ``BLOOM_RAMP_DAYS``
    and fading over its last (a gap in the months closes one run and opens the next)."""
    run = _month_run_days(plan_date, latitude_deg, months_nh)
    if run is None:
        return 0.0
    since, until = run
    return (_smoothstep(0.0, BLOOM_RAMP_DAYS, since + 0.5)
            * _smoothstep(0.0, BLOOM_RAMP_DAYS, until + 0.5))


def _month_window_progress(
    plan_date: datetime.date, latitude_deg: float, months_nh: tuple[int, ...],
) -> float:
    """How far ``plan_date`` lies through the window ``months_nh`` (0 its first day, 1
    its end) — the same month and day arithmetic as ``_month_window_weight``. Outside the
    window: 1.0. The window's months are taken in their listed order (no year wrap)."""
    s_month = seasonal_month(plan_date, latitude_deg)
    if s_month not in months_nh:
        return 1.0
    day_frac = min(max((plan_date.day - 1) / 30.0, 0.0), 1.0)
    return float(min((months_nh.index(s_month) + day_frac) / len(months_nh), 1.0))


#: The share of a precocious bloomer's bloom window after which its leaves unfold
#: (#940): held at ``Traits3D.bloom_leaf_density`` before it, at the season's own
#: density at the window's end — so the leaves never jump when the flowers go.
BLOOM_LEAF_UNFOLD_FROM: Final[float] = 0.75


def _frost_window(frost_dates: Mapping[str, object] | None) -> tuple[str | None, str | None]:
    if not frost_dates:
        return None, None
    spring = frost_dates.get("last_spring_frost")
    fall = frost_dates.get("first_fall_frost")
    return (spring if isinstance(spring, str) else None, fall if isinstance(fall, str) else None)


def season_params(metadata: Mapping[str, object], *, plant: bool = True) -> dict[str, ParamValue]:
    """Transient snapshot inputs shared by a canvas sprite and the 3D record."""
    params: dict[str, ParamValue] = {}
    species = metadata.get("plant_species")
    if isinstance(species, dict):
        for field in ("harvest_start", "harvest_end"):
            value = species.get(field)
            if (isinstance(value, (int, float)) and not isinstance(value, bool)
                    and -sys.float_info.max <= value <= sys.float_info.max):
                params[field] = value
        if species.get("anchor") == FROST_ANCHOR_FIRST:
            params[PARAM_CALENDAR_ANCHOR] = FROST_ANCHOR_FIRST
    if plant:
        instance = metadata.get("plant_instance")
        species_raw = species.get("traits3d_override") if isinstance(species, dict) else None
        instance_raw = instance.get("traits3d_override") if isinstance(instance, dict) else None
        if species_raw is not None or instance_raw is not None:
            recipe = layered_recipe_json(species_raw, instance_raw)
            if recipe:
                params[PARAM_TRAITS3D_OVERRIDE] = recipe
    return params


def _record_harvest(params: Mapping[str, object]) -> tuple[float, float] | None:
    values = [params.get(key) for key in ("harvest_start", "harvest_end")]
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
           for v in values):
        return float(values[0]), float(values[1])  # type: ignore[arg-type]
    return None


def _record_harvest_anchor(params: Mapping[str, object]) -> str:
    """The record's frost anchor from its transient snapshot param (default last_frost)."""
    raw = params.get(PARAM_CALENDAR_ANCHOR)
    try:
        return parse_frost_anchor(raw)
    except ValueError:
        return DEFAULT_FROST_ANCHOR


def _inside_frost_free_season(day: datetime.date, spring: str | None, fall: str | None) -> bool:
    start, end = parse_frost(spring, day.year), parse_frost(fall, day.year)
    if start is None or end is None:
        return True  # Missing/invalid inputs cannot make an analytical seasonal claim.
    if start <= end:
        return start <= day <= end
    return day >= start or day <= end


def _frost_season_ramp(day: datetime.date, spring: str | None, fall: str | None) -> float:
    """``0..1``: how far a TENDER plant's flowering is allowed on ``day`` by the plan's
    frost-free season (#971): 0 outside it, opening over the ``BLOOM_RAMP_DAYS`` after the
    last spring frost and fading over those before the first fall frost - as its bloom
    window's own ends do. A step on the frost day popped whole plants in or out of flower.
    A season that runs over New Year (a southern plan) is measured across it. Unreadable
    dates make no claim: 1."""
    start, end = parse_frost(spring, day.year), parse_frost(fall, day.year)
    if start is None or end is None:
        return 1.0
    since: float
    until: float
    if start <= end:
        if not start <= day <= end:
            return 0.0
        since, until = (day - start).days, (end - day).days
    elif day >= start:
        following = parse_frost(fall, day.year + 1) if day.year < datetime.MAXYEAR else None
        since = (day - start).days
        until = (following - day).days if following is not None else math.inf
    elif day <= end:
        preceding = parse_frost(spring, day.year - 1) if day.year > datetime.MINYEAR else None
        since = (day - preceding).days if preceding is not None else math.inf
        until = (end - day).days
    else:
        return 0.0
    return (_smoothstep(0.0, BLOOM_RAMP_DAYS, since + 0.5)
            * _smoothstep(0.0, BLOOM_RAMP_DAYS, until + 0.5))


def _seasonal_month_run_end(
    day: datetime.date, fruit_months: tuple[int, ...], lat_q: float,
) -> datetime.date | None:
    """Last date of the consecutive seasonal-month run containing ``day`` (#1311)."""
    months = set(fruit_months)
    if seasonal_month(day, lat_q) not in months:
        return None
    year, month = day.year, day.month
    seen = 1
    while seen < 12:
        if month == 12:
            if year >= datetime.MAXYEAR:
                return datetime.date.max
            next_year, next_month = year + 1, 1
        else:
            next_year, next_month = year, month + 1
        if seasonal_month(datetime.date(next_year, next_month, 1), lat_q) not in months:
            break
        year, month = next_year, next_month
        seen += 1
    if seen == 12:
        return datetime.date.max
    return datetime.date(year, month, calendar.monthrange(year, month)[1])


def _own_fall_frost(
    anchor_frost: datetime.date, fall_mmdd: str,
) -> datetime.date | None:
    """First fall frost of the cycle opened by ``anchor_frost`` (next year in the south)."""
    for year in (anchor_frost.year, anchor_frost.year + 1):
        if year > datetime.MAXYEAR:
            break
        fall = parse_frost(fall_mmdd, year)
        if fall is not None and fall >= anchor_frost:
            return fall
    return None


def _cycle_hold_end(
    anchor_year: int,
    after_end: datetime.date,
    frost_mmdd: str,
    fall_mmdd: str,
    fruit_months: tuple[int, ...],
    lat_q: float,
    next_start: datetime.date | None,
) -> datetime.date | None:
    """Last date a fruiting annual's post-window ripeness hold may show (#1311).

    The hold belongs to the ended cycle alone: its own first fall frost when the plan
    has one (never next season's frost), else the end of the consecutive ``fruit_months``
    run containing ``after_end``. It never reaches the next window's start.
    """
    if next_start is None or after_end >= next_start:
        return None
    hold_end: datetime.date | None
    if fall_mmdd and parse_frost(fall_mmdd, 2000) is not None:
        anchor_frost = parse_frost(frost_mmdd, anchor_year)
        fall = (_own_fall_frost(anchor_frost, fall_mmdd)
                if anchor_frost is not None else None)
        if fall is None or fall <= after_end:
            return None
        hold_end = fall
    else:
        hold_end = _seasonal_month_run_end(after_end, fruit_months, lat_q)
        if hold_end is None:
            return None
    return min(hold_end, next_start - datetime.timedelta(days=1))


@lru_cache(maxsize=4096)
def _harvest_ripeness(
    day: datetime.date,
    weeks: tuple[float, float],
    frost_mmdd: str,
    fall_mmdd: str = "",
    fruit_months: tuple[int, ...] = (),
    lat_q: float = DEFAULT_LATITUDE_DEG,
) -> float:
    # Derive every possible anchor year from the offsets, including multi-year
    # establishment windows and those that cross New Year (task generator #414).
    lo, hi = weeks
    if not (math.isfinite(lo * 7) and math.isfinite(hi * 7)) or lo > hi:
        return 0.0
    # Recorded week offsets can be arbitrarily large. Outside datetime's range
    # no representable frost anchor can produce a window for this date.
    earliest = day.toordinal() - math.ceil(hi * 7)
    latest = day.toordinal() - math.floor(lo * 7)
    if latest < 1 or earliest > datetime.date.max.toordinal():
        return 0.0
    first = datetime.date.fromordinal(max(1, earliest)).year
    last = datetime.date.fromordinal(min(datetime.date.max.toordinal(), latest)).year
    after_end: datetime.date | None = None
    after_anchor_year: int | None = None
    # #1311 review: an ended window can lie up to `hi` weeks behind `day` with its
    # frost anchor in the previous calendar year (a southern frost cycle wraps New
    # Year), so scan one anchor year earlier than the earliest active-window anchor.
    for year in range(max(datetime.MINYEAR, first - 1), last + 1):
        frost = parse_frost(frost_mmdd, year)
        if frost is None:
            continue
        try:
            start = frost + datetime.timedelta(weeks=lo)
            end = frost + datetime.timedelta(weeks=hi)
        except OverflowError:
            continue
        if start <= day <= end:
            share = (day - start).days / max((end - start).days, 1)
            return RIPENESS_PROGRESS_FROM + (1.0 - RIPENESS_PROGRESS_FROM) * share
        if end < day and (after_end is None or end > after_end):
            after_end = end
            after_anchor_year = year
    if after_end is None or after_anchor_year is None or not (fall_mmdd or fruit_months):
        return 0.0
    # #1311: a fruiting annual's ripe crop stays on the plant after its harvest
    # window ends - until that cycle's own first fall frost when the plan has one,
    # else through the last consecutive fruit month of the same seasonal run. It
    # never runs into the next spring's harvest window. A window can span more than
    # a year, so a later anchor's start can still precede after_end.
    next_start: datetime.date | None = None
    span_years = max(1, int(math.ceil(max(0.0, hi - lo) / 52.0)) + 1)
    stop_year = min(datetime.MAXYEAR, after_anchor_year + span_years)
    for year in range(after_anchor_year + 1, stop_year + 1):
        frost = parse_frost(frost_mmdd, year)
        if frost is None:
            continue
        try:
            start = frost + datetime.timedelta(weeks=lo)
        except OverflowError:
            continue
        if start > after_end and (next_start is None or start < next_start):
            next_start = start
    if next_start is None or day >= next_start:
        return 0.0
    hold_end = _cycle_hold_end(
        after_anchor_year, after_end, frost_mmdd, fall_mmdd, fruit_months, lat_q, next_start,
    )
    return 1.0 if hold_end is not None and day <= hold_end else 0.0


@lru_cache(maxsize=4096)
def _evaluate_cached(
    sprite: SpriteRef,
    plan_date: datetime.date,
    lat_q: float,
    last_frost: datetime.date | None,
    snow_q: float | None,
    frost_window: tuple[str | None, str | None] = (None, None),
    harvest_override: tuple[float, float] | None = None,
    traits_override_json: str = "",
    harvest_anchor: str = DEFAULT_FROST_ANCHOR,
) -> PhenologyState:
    traits = traits_with_override_json(traits_for(sprite), traits_override_json)
    recipe = recipe_for(sprite)
    has_fruit_or_pod = "fruit" in recipe or "fruit2" in recipe or "pods" in recipe
    doy = seasonal_day_of_year(plan_date, lat_q)
    s_month = seasonal_month(plan_date, lat_q)

    # 1. Leaf density & autumn colour (Evergreens never bare; deciduous bare in winter;
    #    a spring bulb follows its own leaf window and is gone by July, #963)
    if traits.leaf_months:
        run = _month_run_days(plan_date, lat_q, traits.leaf_months)
        if run is None:
            leaf_density = 0.0
        else:
            since, until = run
            leaf_density = (_smoothstep(0.0, BULB_LEAF_RAMP_DAYS, since + 0.5)
                            * _smoothstep(0.0, BULB_LEAF_RAMP_DAYS, until + 0.5))
        autumn_color = 0.0
    elif not traits.deciduous:
        leaf_density = 1.0
        autumn_color = 0.0
    else:
        # Winter bare: Dec 1 (doy >= 334) through end of Feb (doy < 60), covering Jan (52 N) & Jul (35 S)
        if s_month in (12, 1, 2) or doy < 60.0 or doy >= 334.0:
            leaf_density = 0.0
        elif doy < 115.0:
            # Spring budburst ramp (March - mid April)
            leaf_density = _smoothstep(60.0, 115.0, doy)
        elif doy <= 285.0:
            # Full summer canopy (late April - mid October)
            leaf_density = 1.0
        else:
            # Autumn leaf drop (mid October - November 30)
            leaf_density = 1.0 - _smoothstep(285.0, 334.0, doy)

        if 258.0 <= doy < 334.0 and s_month in (9, 10, 11):
            autumn_color = _smoothstep(258.0, 295.0, doy)
        else:
            autumn_color = 0.0

    autumn_mult = _palette_autumn_multiplier(traits.palette, traits.autumn_palette)
    summer_dark, summer_light, autumn_dark, autumn_light = _palette_anchors(
        traits.palette, traits.autumn_palette)

    # 2. Bloom (0..1)
    bloom = _bloom_weight(plan_date, lat_q, traits.bloom_months)

    # 3. Ripeness (0..1)
    harvest_weeks = harvest_override if harvest_override is not None else traits.harvest_weeks
    if harvest_anchor == FROST_ANCHOR_FIRST and harvest_override is None:
        # A first-frost record without its own harvest offset must not borrow the
        # sprite's last-frost default window and measure it from the first frost.
        harvest_weeks = None
    if harvest_anchor == FROST_ANCHOR_FIRST:
        # A first-frost window measures from the plan's first fall frost only; with
        # none it is absent, never silently measured from the last spring frost.
        frost_mmdd = frost_window[1]
    else:
        frost_mmdd = frost_window[0] or (last_frost.strftime("%m-%d") if last_frost else None)
    annual_fruiting = (
        harvest_anchor != FROST_ANCHOR_FIRST
        and traits.harvest_weeks is not None
        and has_fruit_or_pod
    )
    if frost_mmdd and harvest_weeks is not None:
        # Calendar frost dates already describe local seasons. Do not apply the
        # hemisphere phase shift to them again, or round windows to whole months.
        ripeness = _harvest_ripeness(
            plan_date,
            harvest_weeks,
            frost_mmdd,
            frost_window[1] if annual_fruiting and frost_window[1] else "",
            traits.fruit_months if annual_fruiting else (),
            lat_q,
        )
        # A perennial's fruit ripens in its own months (#940): its record's frost-anchored
        # window holds only inside them. An annual's months ARE that window (it carries
        # ``harvest_weeks``); a vine's window 18 weeks after a February frost is June.
        if (traits.harvest_weeks is None and traits.fruit_months
                and s_month not in traits.fruit_months):
            ripeness = 0.0
    elif harvest_weeks is not None and harvest_anchor == FROST_ANCHOR_FIRST:
        ripeness = 0.0
    else:
        ripeness = _month_window_weight(plan_date, lat_q, traits.fruit_months,
                                        ramp_from=RIPENESS_PROGRESS_FROM)
    # Outside the plan's frost-free season a TENDER plant does not flower: it is planted
    # out after the last frost. A hardy one flowers by its own months — crocus and
    # daffodil before the last frost, asters after the first (#940). Inside it, a tender
    # plant's bloom opens over the days after the last frost and fades over those before
    # the first, as at its window's own ends (#971): no step on the frost day.
    if frost_window[0] and frost_window[1]:
        if not traits.frost_hardy_bloom:
            # the lower of the two ramps, not their product: a window ending as the
            # first frost comes would fade twice as steeply
            bloom = min(bloom, _frost_season_ramp(plan_date, *frost_window))
        if ((harvest_weeks is None or annual_fruiting)
                and not _inside_frost_free_season(plan_date, *frost_window)):
            ripeness = 0.0

    # A plant that flowers before or with its leaves (magnolia, forsythia, plum, cherry)
    # carries only its bloom share of them from budburst until it has flowered, so that
    # April reads as blossom and not as July (#940); its leaves unfold over the window's
    # last quarter. Held from budburst, not from the window's first day: a cherry's
    # leaves dropped from 0.54 on 31 March to 0.18 on 1 April (review 2).
    if traits.deciduous and traits.bloom_leaf_density < 1.0 and traits.bloom_months:
        if s_month in traits.bloom_months:
            unfold = _smoothstep(BLOOM_LEAF_UNFOLD_FROM, 1.0,
                                 _month_window_progress(plan_date, lat_q, traits.bloom_months))
            held = traits.bloom_leaf_density + (1.0 - traits.bloom_leaf_density) * unfold
            leaf_density = min(leaf_density, held)
        elif s_month < traits.bloom_months[0]:
            leaf_density = min(leaf_density, traits.bloom_leaf_density)

    # 4. Snow (0..1)
    if snow_q is not None:
        snow = min(max(float(snow_q), 0.0), 1.0)
    else:
        abs_lat = abs(float(lat_q))
        if abs_lat >= 40.0 and s_month in (12, 1, 2):
            lat_factor = min(max((abs_lat - 40.0) / 25.0, 0.0), 1.0)
            month_peak = 1.0 if s_month == 1 else 0.65
            snow = round(lat_factor * month_peak * 0.55, 4)
        else:
            snow = 0.0

    # 5. Effective foliage linear tint (1.0 -> autumn_mult -> snow dust)
    ft_r = 1.0 + autumn_color * (autumn_mult[0] - 1.0)
    ft_g = 1.0 + autumn_color * (autumn_mult[1] - 1.0)
    ft_b = 1.0 + autumn_color * (autumn_mult[2] - 1.0)
    # The shader maps the autumn hue from the anchors; it must NOT receive the autumn
    # multiplier as well (#941). It still takes the snow dust, exactly as summer does.
    st_r, st_g, st_b = 1.0, 1.0, 1.0
    if snow > 0.0:
        ft_r = ft_r * (1.0 - 0.45 * snow) + SNOW_LINEAR_RGB[0] * (0.45 * snow)
        ft_g = ft_g * (1.0 - 0.45 * snow) + SNOW_LINEAR_RGB[1] * (0.45 * snow)
        ft_b = ft_b * (1.0 - 0.45 * snow) + SNOW_LINEAR_RGB[2] * (0.45 * snow)
        st_r = st_r * (1.0 - 0.45 * snow) + SNOW_LINEAR_RGB[0] * (0.45 * snow)
        st_g = st_g * (1.0 - 0.45 * snow) + SNOW_LINEAR_RGB[1] * (0.45 * snow)
        st_b = st_b * (1.0 - 0.45 * snow) + SNOW_LINEAR_RGB[2] * (0.45 * snow)

    foliage_tint_linear = (
        round(min(max(ft_r, 0.05), 2.1), 5),
        round(min(max(ft_g, 0.05), 2.1), 5),
        round(min(max(ft_b, 0.05), 2.1), 5),
    )
    foliage_snow_tint_linear = (
        round(min(max(st_r, 0.05), 2.1), 5),
        round(min(max(st_g, 0.05), 2.1), 5),
        round(min(max(st_b, 0.05), 2.1), 5),
    )
    foliage_tint_rgba = _linear_to_srgb8((*foliage_tint_linear, 1.0))

    # 6. Accent opacity & tint (`PART_ACCENTS`)
    has_bulb = "bulb" in recipe
    has_blossom_or_umbel = (
        "flowers" in recipe
        or "clusters" in recipe
        or "puffs" in recipe
        or "umbels" in recipe
        or traits.blossom_spec is not None
    )

    if has_bulb:
        accent_opacity = max(leaf_density, ripeness, 0.65)
    elif has_fruit_or_pod and has_blossom_or_umbel:
        accent_opacity = max(bloom, ripeness)
    elif has_fruit_or_pod:
        accent_opacity = ripeness
    elif has_blossom_or_umbel:
        accent_opacity = bloom
    else:
        accent_opacity = 1.0

    # Unripe fruits tint slightly greener when ripeness is early (`0 < ripeness < 1`)
    if has_fruit_or_pod and 0.0 < ripeness < 0.95:
        unripe_mix = 1.0 - ripeness
        at_r = 1.0 - 0.25 * unripe_mix
        at_g = 1.0
        at_b = 1.0 - 0.20 * unripe_mix
    else:
        at_r, at_g, at_b = 1.0, 1.0, 1.0

    accent_tint_linear = (round(at_r, 5), round(at_g, 5), round(at_b, 5))
    accent_tint_rgba = _linear_to_srgb8((*accent_tint_linear, 1.0))

    return PhenologyState(
        leaf_density=round(float(leaf_density), 5),
        autumn_color=round(float(autumn_color), 5),
        autumn_tint_linear=autumn_mult,
        bloom=round(float(bloom), 5),
        ripeness=round(float(ripeness), 5),
        snow=round(float(snow), 5),
        foliage_tint_linear=foliage_tint_linear,
        foliage_tint_rgba=foliage_tint_rgba,
        accent_opacity=round(float(accent_opacity), 5),
        accent_tint_linear=accent_tint_linear,
        accent_tint_rgba=accent_tint_rgba,
        summer_dark_linear=summer_dark,
        summer_light_linear=summer_light,
        autumn_dark_linear=autumn_dark,
        autumn_light_linear=autumn_light,
        foliage_snow_tint_linear=foliage_snow_tint_linear,
    )


def evaluate_phenology(
    plant: Traits3D | SpriteRef | Record,
    plan_date: datetime.date,
    *,
    latitude_deg: float = DEFAULT_LATITUDE_DEG,
    last_frost: datetime.date | None = None,
    snow_override: float | None = None,
    frost_dates: Mapping[str, object] | None = None,
) -> PhenologyState:
    """Evaluate `PhenologyState` for `plant` (`Traits3D`, `SpriteRef`, or `Record`) on `plan_date`."""
    if isinstance(plant, Traits3D):
        sprite = plant.sprite
    elif isinstance(plant, SpriteRef):
        sprite = plant
    elif isinstance(plant, Record):
        resolved = plant_sprite(plant)
        sprite = resolved if resolved is not None else SpriteRef("categories", "round_deciduous")
    else:
        raise TypeError(f"Expected Traits3D, SpriteRef, or Record, got {type(plant).__name__}")

    return evaluate_sprite_phenology(
        sprite, plant.params if isinstance(plant, Record) else {}, plan_date,
        latitude_deg=latitude_deg, last_frost=last_frost, snow_override=snow_override,
        frost_dates=frost_dates,
    )


def evaluate_sprite_phenology(
    sprite: SpriteRef, params: Mapping[str, object], plan_date: datetime.date, *,
    latitude_deg: float = DEFAULT_LATITUDE_DEG,
    last_frost: datetime.date | None = None,
    snow_override: float | None = None,
    frost_dates: Mapping[str, object] | None = None,
) -> PhenologyState:
    """Evaluate the same sprite with or without a full geometry record."""
    lat_q = round(float(latitude_deg), 2) if math.isfinite(latitude_deg) else DEFAULT_LATITUDE_DEG
    snow_q = round(float(snow_override), 3) if snow_override is not None else None
    frost_window = _frost_window(frost_dates)
    override = _record_harvest(params)
    harvest_anchor = _record_harvest_anchor(params)
    raw = params.get(PARAM_TRAITS3D_OVERRIDE)
    recipe_json = raw if isinstance(raw, str) else ""
    return _evaluate_cached(
        sprite, plan_date, lat_q, last_frost, snow_q, frost_window, override, recipe_json,
        harvest_anchor,
    )


def evaluate_phenology_batch(
    plants: Sequence[Traits3D | SpriteRef | Record],
    plan_date: datetime.date,
    *,
    latitude_deg: float = DEFAULT_LATITUDE_DEG,
    last_frost: datetime.date | None = None,
    snow_override: float | None = None,
    frost_dates: Mapping[str, object] | None = None,
) -> list[PhenologyState]:
    """Evaluate `PhenologyState` for a batch of plants (`<= 16 ms` for 300 plants)."""
    return [evaluate_phenology(
        plant, plan_date, latitude_deg=latitude_deg, last_frost=last_frost,
        snow_override=snow_override, frost_dates=frost_dates,
    ) for plant in plants]


def evaluate_phenology_for_records(
    records: Sequence[Record],
    plan_date: datetime.date,
    *,
    latitude_deg: float = DEFAULT_LATITUDE_DEG,
    last_frost: datetime.date | None = None,
    snow_override: float | None = None,
    frost_dates: Mapping[str, object] | None = None,
) -> dict[str, PhenologyState]:
    """Evaluate `{item_id: PhenologyState}` for all plant records in `records`."""
    return {rec.item_id: evaluate_phenology(
        rec, plan_date, latitude_deg=latitude_deg, last_frost=last_frost,
        snow_override=snow_override, frost_dates=frost_dates,
    ) for rec in records if rec.kind in PLANT_KINDS}


__all__ = [
    "BLOOM_LEAF_UNFOLD_FROM",
    "BLOOM_RAMP_DAYS",
    "BULB_LEAF_RAMP_DAYS",
    "DEFAULT_LATITUDE_DEG",
    "LAWN_SEASON_TINTS",
    "LAWN_TINT_STEP_DAYS",
    "RIPENESS_PROGRESS_FROM",
    "map_autumn_leaves",
    "plan_latitude",
    "seasonal_ground_tint",
    "SNOW_LINEAR_RGB",
    "PhenologyState",
    "evaluate_phenology",
    "evaluate_sprite_phenology",
    "season_params",
    "evaluate_phenology_batch",
    "evaluate_phenology_for_records",
    "seasonal_day_of_year",
    "seasonal_month",
]
