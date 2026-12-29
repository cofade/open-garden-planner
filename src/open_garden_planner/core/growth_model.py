"""Qt-free plant growth-over-time model (US-E8 #263; redesigned in #1309).

One growth engine, used everywhere: the 2D canvas sprite/selection/annotations
(``CircleItem``), the 2D shadow overlay and hours-of-sun heatmap
(``footprints.py`` + ``object_height.py``), the 3D view (``snapshot.py``), the
Plant Details panel and the interactive Growth Curve dialog all ask this
module, so no two views can ever disagree.

Mathematical model (#1309, ADR-037 addendum):

* **Two independent curves** — height and canopy spread evolve separately and
  may have independent control points and pruning caps.
* **Control points (``size_observations``)** — chronological ``(date, value)``
  measurements on ``metadata["plant_instance"]``. Legacy plans without
  ``size_observations`` seamlessly use ``(planting_date, current_height_cm /
  current_spread_cm)`` as the initial observation.
* **History (between observations)** — Fritsch-Carlson monotone cubic Hermite
  interpolation (PCHIP): passes smoothly and *exactly* through every control
  point with zero overshoot or undershoot.
* **Forecast (after the last observation)** — anchored Gompertz S-curve::

      y(t) = A * (y_last / A) ** exp(-k_eff * (t - t_last))

  where ``A`` is the biological asymptote (species ``max_height_cm`` /
  ``max_spread_cm``), ``k_nat`` comes from the species' ``growth_rate``
  (``slow`` / ``medium`` / ``fast``), object type and ``days_to_maturity``,
  and ``k_eff`` in ``[0, k_nat]`` is calibrated from observed intervals with
  duration-based shrinkage toward ``k_nat`` (short intervals resist noise;
  pruning drops set segment rate 0 and never extrapolate downward).
* **Pruning / training caps (``target_height_cm``, ``target_spread_cm``)** —
  optional per-instance ceilings. The plant grows along its natural curve
  until reaching the cap and holds flat there (``min(forecast, cap)``), so a
  3 m pruned apple tree reaches 3 m at natural speed while its canopy width
  keeps expanding independently.

All new keys live additively in ``metadata["plant_instance"]`` (no
``FILE_VERSION`` bump).
"""

from __future__ import annotations

import contextlib
import math
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal

#: Maximum valid plant dimension in centimetres (matches panel spinbox).
MAX_GROWTH_SIZE_CM = 10000.0

#: Legacy default maturity horizons kept exported for existing callers.
YEARS_TO_MATURITY_TREE = 10.0
YEARS_TO_MATURITY_DEFAULT = 3.0  # perennials, shrubs, unknown
YEARS_TO_MATURITY_ANNUAL = 150.0 / 365.0  # ≈ a growing season

#: Natural Gompertz rate constants ``(k_height, k_spread)`` per year by
#: ``species["growth_rate"]`` for trees vs. shrubs/perennials. Height peaks
#: slightly earlier than crown spread (forestry allometry).
_TREE_GOMPERTZ_RATES: dict[str, tuple[float, float]] = {
    "fast": (0.32, 0.25),
    "medium": (0.20, 0.15),
    "slow": (0.10, 0.08),
}
_DEFAULT_GOMPERTZ_RATES: dict[str, tuple[float, float]] = {
    "fast": (0.90, 0.75),
    "medium": (0.65, 0.55),
    "slow": (0.40, 0.33),
}

#: Shrinkage prior timescale (years) when calibrating ``k_eff`` from observed
#: control points: ``w = span / (span + tau)``.
_PRIOR_TAU_TREE = 1.0
_PRIOR_TAU_DEFAULT = 0.5
_PRIOR_TAU_ANNUAL = 30.0 / 365.0

#: Gompertz ``k * T`` calibration for annuals so a 5–10 % seedling reaches ~95 %
#: of full size at ``days_to_maturity``.
_ANNUAL_KT = 3.9

#: ``GrowthSample.source`` identifiers.
SAMPLE_OBSERVED = "observed"
SAMPLE_INTERPOLATED = "interpolated"
SAMPLE_FORECAST = "forecast"
SAMPLE_DERIVED = "derived"
SAMPLE_TARGET = "target"
SAMPLE_SPECIES = "species"
SAMPLE_NONE = "none"

Dimension = Literal["height", "spread"]


@dataclass(frozen=True, slots=True)
class GrowthSample:
    """Evaluated dimension at one plan date, with provenance for the UI."""

    value_cm: float | None
    source: str
    calibrated_rate_ratio: float | None = None
    is_capped: bool = False


def _is_number(value: Any) -> bool:
    """True for finite real numbers — bools excluded (mirrors object_height)."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _positive(value: Any) -> float | None:
    """Coerce to a positive finite float, else None (bools rejected)."""
    if not _is_number(value):
        return None
    number = float(value)
    return number if number > 0 else None


def _instance_dict(metadata: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    if not isinstance(metadata, Mapping):
        return None
    instance = metadata.get("plant_instance")
    return instance if isinstance(instance, Mapping) else None


def _instance_value(metadata: Mapping[str, Any] | None, key: str) -> float | None:
    """A positive float from the ``plant_instance`` dict, else None."""
    instance = _instance_dict(metadata)
    if instance is None:
        return None
    return _positive(instance.get(key))


def current_height_from_metadata(metadata: Mapping[str, Any] | None) -> float | None:
    """The plant's user-measured initial/current height (``plant_instance``)."""
    return _instance_value(metadata, "current_height_cm")


def current_spread_from_metadata(metadata: Mapping[str, Any] | None) -> float | None:
    """The plant's user-measured initial/current canopy spread (``plant_instance``).

    Honours the legacy ``current_diameter_cm`` alias, like
    ``PlantInstance.from_dict`` / the CSV export / the shopping list.
    """
    value = _instance_value(metadata, "current_spread_cm")
    if value is None:
        value = _instance_value(metadata, "current_diameter_cm")
    return value


def target_height_from_metadata(metadata: Mapping[str, Any] | None) -> float | None:
    """The plant's optional per-instance pruning/target height cap (cm)."""
    return _instance_value(metadata, "target_height_cm")


def target_spread_from_metadata(metadata: Mapping[str, Any] | None) -> float | None:
    """The plant's optional per-instance pruning/target spread cap (cm)."""
    return _instance_value(metadata, "target_spread_cm")


def effective_target_height_cm(
    species: Mapping[str, Any] | None, metadata: Mapping[str, Any] | None
) -> float | None:
    """Effective mature/pruned target height (pruning cap if set, else species max)."""
    cap = target_height_from_metadata(metadata)
    if cap is not None:
        return cap
    if isinstance(species, Mapping):
        return _positive(species.get("max_height_cm"))
    return None


def effective_target_spread_cm(
    species: Mapping[str, Any] | None, metadata: Mapping[str, Any] | None
) -> float | None:
    """Effective mature/pruned target canopy spread (pruning cap if set, else species max)."""
    cap = target_spread_from_metadata(metadata)
    if cap is not None:
        return cap
    if isinstance(species, Mapping):
        return _positive(species.get("max_spread_cm"))
    return None


def _parse_iso_date(value: Any) -> date | None:
    # datetime subclasses date, so narrow it FIRST — otherwise a datetime
    # would flow through and `at_date - planted` raises TypeError.
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        with contextlib.suppress(ValueError):
            return date.fromisoformat(value[:10])
    return None


def planting_date_from_metadata(metadata: Mapping[str, Any] | None) -> date | None:
    """The plant's planting date from the existing ``plant_instance`` dict."""
    instance = _instance_dict(metadata)
    if instance is None:
        return None
    return _parse_iso_date(instance.get("planting_date"))


def raw_observations_from_metadata(
    metadata: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    """Return validated, date-sorted observation entries from ``plant_instance``.

    Malformed entries are skipped safely (untrusted-file resilience). Duplicate
    dates merge so the later entry wins per dimension.
    """
    instance = _instance_dict(metadata)
    if instance is None:
        return []
    raw = instance.get("size_observations")
    if not isinstance(raw, list):
        return []
    by_date: dict[date, dict[str, Any]] = {}
    for entry in raw:
        if not isinstance(entry, Mapping):
            continue
        obs_date = _parse_iso_date(entry.get("date"))
        if obs_date is None:
            continue
        h = _positive(entry.get("height_cm"))
        w = _positive(entry.get("spread_cm"))
        if h is None and w is None:
            continue
        merged = by_date.setdefault(obs_date, {"date": obs_date.isoformat()})
        if h is not None:
            merged["height_cm"] = h
        if w is not None:
            merged["spread_cm"] = w
    return [by_date[d] for d in sorted(by_date)]


def observations_for_dimension(
    metadata: Mapping[str, Any] | None,
    dimension: Dimension,
) -> list[tuple[date, float]]:
    """Chronological ``(date, cm)`` control points for ``height`` or ``spread``.

    Merges ``size_observations`` with the legacy ``(planting_date,
    current_height_cm / current_spread_cm)`` anchor when no observation on
    ``planting_date`` already carries that dimension.
    """
    key = "height_cm" if dimension == "height" else "spread_cm"
    points: dict[date, float] = {}
    for entry in raw_observations_from_metadata(metadata):
        val = _positive(entry.get(key))
        obs_date = _parse_iso_date(entry.get("date"))
        if obs_date is not None and val is not None:
            points[obs_date] = val
    planted = planting_date_from_metadata(metadata)
    if planted is not None and planted not in points:
        legacy = (
            current_height_from_metadata(metadata)
            if dimension == "height"
            else current_spread_from_metadata(metadata)
        )
        if legacy is not None:
            points[planted] = legacy
    return sorted(points.items())


def all_observations(metadata: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Full chronological observation list including the legacy planting anchor."""
    by_date: dict[date, dict[str, Any]] = {}
    for d, h in observations_for_dimension(metadata, "height"):
        by_date.setdefault(d, {"date": d.isoformat()})["height_cm"] = h
    for d, w in observations_for_dimension(metadata, "spread"):
        by_date.setdefault(d, {"date": d.isoformat()})["spread_cm"] = w
    return [by_date[d] for d in sorted(by_date)]


def has_growth_observations(metadata: Mapping[str, Any] | None) -> bool:
    """True when the plant has at least one dated height or spread observation."""
    return bool(
        observations_for_dimension(metadata, "height")
        or observations_for_dimension(metadata, "spread")
    )


def _derive_from_other(
    other_current: float | None,
    other_max: Any,
    this_max: Any,
) -> float | None:
    """Scale ``this_max`` by how far along its range the OTHER dimension is.

    Users measure one field far more often than both (a shrub's spread is
    easier to eyeball than its height). Without this, the unmeasured
    dimension stays at the species maximum and the plant renders as a
    nonsense shape — an 8 m pole 1 m wide, or a 1.5 m pancake 6 m across.
    Proportional is the neutral assumption in the absence of data.
    """
    high_other = _positive(other_max)
    high_this = _positive(this_max)
    if other_current is None or high_other is None or high_this is None:
        return None
    return high_this * min(1.0, other_current / high_other)


def effective_observations_for_dimension(
    species: Mapping[str, Any] | None,
    metadata: Mapping[str, Any] | None,
    dimension: Dimension,
) -> tuple[list[tuple[date, float]], bool]:
    """Control points for ``dimension``, else proportionally derived from the other.

    Returns ``(points, is_derived)``.
    """
    direct = observations_for_dimension(metadata, dimension)
    if direct:
        return direct, False
    if not isinstance(species, Mapping):
        return [], False
    other_dim: Dimension = "spread" if dimension == "height" else "height"
    other_points = observations_for_dimension(metadata, other_dim)
    if not other_points:
        return [], False
    other_max = species.get("max_spread_cm" if other_dim == "spread" else "max_height_cm")
    this_max = species.get("max_height_cm" if dimension == "height" else "max_spread_cm")
    derived: list[tuple[date, float]] = []
    for obs_date, val in other_points:
        est = _derive_from_other(val, other_max, this_max)
        if est is not None and est > 0:
            derived.append((obs_date, est))
    return derived, bool(derived)


def effective_current_height_cm(
    species: Mapping[str, Any], metadata: Mapping[str, Any] | None
) -> float | None:
    """The plant's undated current height — latest observation/measured, else implied."""
    obs = observations_for_dimension(metadata, "height")
    if obs:
        return obs[-1][1]
    measured = current_height_from_metadata(metadata)
    if measured is not None:
        return measured
    other_obs = observations_for_dimension(metadata, "spread")
    other_val = other_obs[-1][1] if other_obs else current_spread_from_metadata(metadata)
    return _derive_from_other(
        other_val,
        species.get("max_spread_cm"),
        species.get("max_height_cm"),
    )


def effective_current_spread_cm(
    species: Mapping[str, Any], metadata: Mapping[str, Any] | None
) -> float | None:
    """The plant's undated current spread — latest observation/measured, else implied."""
    obs = observations_for_dimension(metadata, "spread")
    if obs:
        return obs[-1][1]
    measured = current_spread_from_metadata(metadata)
    if measured is not None:
        return measured
    other_obs = observations_for_dimension(metadata, "height")
    other_val = other_obs[-1][1] if other_obs else current_height_from_metadata(metadata)
    return _derive_from_other(
        other_val,
        species.get("max_height_cm"),
        species.get("max_spread_cm"),
    )


def stamp_default_planting_date(
    metadata: dict[str, Any] | None, today: date
) -> None:
    """Default a fresh plant's planting date to ``today`` (US-E8).

    Writes ``metadata["plant_instance"]["planting_date"]`` (ISO) only when
    absent, so growth-over-time engages for newly placed plants without the
    user opening the Plant Details panel. Never overwrites a user-set or
    loaded date; idempotent. Called ONLY at fresh-creation sites — never on
    file load, which must preserve saved metadata verbatim.
    """
    if metadata is None:
        return
    instance = metadata.setdefault("plant_instance", {})
    if not isinstance(instance, dict):
        return
    if not instance.get("planting_date"):
        instance["planting_date"] = today.isoformat()


def _is_annual_species(species: Mapping[str, Any], object_type_name: str = "") -> bool:
    if object_type_name == "TREE":
        return False
    days_min = species.get("days_to_maturity_min")
    days_max = species.get("days_to_maturity_max")
    if any(_positive(d) is not None for d in (days_min, days_max)):
        return True
    cycle = str(species.get("cycle", "")).lower()
    return "annual" in cycle and "perennial" not in cycle


def years_to_maturity(
    species: Mapping[str, Any], object_type_name: str = ""
) -> float:
    """Species maturity horizon in years (retained for annuals & display)."""
    days_min = species.get("days_to_maturity_min")
    days_max = species.get("days_to_maturity_max")
    days: list[float] = [
        val for d in (days_min, days_max) if (val := _positive(d)) is not None
    ]
    # days_to_maturity is days to HARVEST, not days to full size. For a tree
    # that would grow an 8 m specimen in a single season, so trees always use
    # woody rates.
    if days and object_type_name != "TREE":
        return max(sum(days) / len(days) / 365.0, 1.0 / 365.0)
    if object_type_name == "TREE":
        return YEARS_TO_MATURITY_TREE
    cycle = str(species.get("cycle", "")).lower()
    if "annual" in cycle and "perennial" not in cycle:
        return YEARS_TO_MATURITY_ANNUAL
    return YEARS_TO_MATURITY_DEFAULT


def natural_gompertz_rate(
    species: Mapping[str, Any],
    dimension: Dimension,
    object_type_name: str = "",
) -> float:
    """Natural Gompertz rate ``k_nat`` (yr⁻¹) for a species and dimension."""
    if _is_annual_species(species, object_type_name):
        horizon = years_to_maturity(species, object_type_name)
        return _ANNUAL_KT / max(horizon, 1.0 / 365.0)
    rate_key = str(species.get("growth_rate", "") or "").strip().lower()
    table = _TREE_GOMPERTZ_RATES if object_type_name == "TREE" else _DEFAULT_GOMPERTZ_RATES
    k_h, k_w = table.get(rate_key, table["medium"])
    return k_h if dimension == "height" else k_w


def _prior_tau_years(species: Mapping[str, Any], object_type_name: str = "") -> float:
    if object_type_name == "TREE":
        return _PRIOR_TAU_TREE
    if _is_annual_species(species, object_type_name):
        return _PRIOR_TAU_ANNUAL
    return _PRIOR_TAU_DEFAULT


def growth_fraction(
    planted: date | None, at_date: date, maturity_years: float
) -> float | None:
    """Legacy linear clamp(years since planting / years to maturity, 0, 1)."""
    if planted is None or maturity_years <= 0:
        return None
    years = (at_date - planted).days / 365.0
    return max(0.0, min(1.0, years / maturity_years))


def _pchip_eval(xs: list[float], ys: list[float], x: float) -> float:
    """Fritsch-Carlson monotone cubic Hermite interpolation (zero overshoot).

    ``xs`` must be strictly increasing and ``xs[0] <= x <= xs[-1]``.
    """
    n = len(xs)
    if n == 1:
        return ys[0]
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    if n == 2:
        t = (x - xs[0]) / (xs[1] - xs[0])
        return ys[0] + (ys[1] - ys[0]) * t

    hs = [xs[i + 1] - xs[i] for i in range(n - 1)]
    deltas = [(ys[i + 1] - ys[i]) / hs[i] for i in range(n - 1)]

    d = [0.0] * n
    for i in range(1, n - 1):
        if deltas[i - 1] * deltas[i] > 0.0:
            w1 = 2.0 * hs[i] + hs[i - 1]
            w2 = hs[i] + 2.0 * hs[i - 1]
            d[i] = (w1 + w2) / (w1 / deltas[i - 1] + w2 / deltas[i])
        else:
            d[i] = 0.0

    # Non-centered three-point endpoint derivatives, shape-clamped.
    d0 = ((2.0 * hs[0] + hs[1]) * deltas[0] - hs[0] * deltas[1]) / (hs[0] + hs[1])
    if d0 * deltas[0] <= 0.0:
        d0 = 0.0
    elif deltas[0] * deltas[1] <= 0.0 and abs(d0) > 3.0 * abs(deltas[0]):
        d0 = 3.0 * deltas[0]
    d[0] = d0

    dn = (
        (2.0 * hs[-1] + hs[-2]) * deltas[-1] - hs[-1] * deltas[-2]
    ) / (hs[-1] + hs[-2])
    if dn * deltas[-1] <= 0.0:
        dn = 0.0
    elif deltas[-1] * deltas[-2] <= 0.0 and abs(dn) > 3.0 * abs(deltas[-1]):
        dn = 3.0 * deltas[-1]
    d[-1] = dn

    # Locate segment containing x.
    idx = 0
    for i in range(n - 1):
        if xs[i] <= x <= xs[i + 1]:
            idx = i
            break
    h = hs[idx]
    t = (x - xs[idx]) / h
    t2 = t * t
    t3 = t2 * t
    h00 = 2.0 * t3 - 3.0 * t2 + 1.0
    h10 = t3 - 2.0 * t2 + t
    h01 = -2.0 * t3 + 3.0 * t2
    h11 = t3 - t2
    val = h00 * ys[idx] + h10 * h * d[idx] + h01 * ys[idx + 1] + h11 * h * d[idx + 1]
    lo, hi = min(ys[idx], ys[idx + 1]), max(ys[idx], ys[idx + 1])
    return max(lo, min(hi, val))


def _gompertz_step(
    y0: float, asymptote: float, k: float, dt_years: float
) -> float:
    """Evaluate anchored Gompertz ``A * (y0 / A) ** exp(-k * dt)`` without overflow."""
    if y0 <= 0.0:
        return 0.0
    if y0 >= asymptote or k <= 0.0 or dt_years == 0.0:
        return y0
    ratio = y0 / asymptote
    arg = -k * dt_years
    if dt_years > 0.0:
        # exp(-15) < 3.1e-7 -> ratio ** exp(arg) is indistinguishable from 1.0.
        if arg < -15.0:
            return asymptote
        exponent = math.exp(arg)
        if exponent < 1e-6:
            return asymptote
        val = asymptote * (ratio ** exponent)
        return asymptote if asymptote - val < 1e-3 else val
    # Back-projection (dt_years < 0): stays strictly positive and below y0.
    floor_cm = min(y0, max(5.0, 0.02 * asymptote))
    # Bound the log-argument BEFORE math.exp() so long horizons on fast annuals
    # can never raise OverflowError (exp(4.0) > 54.6).
    if arg > 4.0:
        return floor_cm
    exponent = math.exp(arg)
    if exponent > 50.0:
        return floor_cm
    val = float(asymptote * (ratio ** exponent))
    return max(floor_cm, min(y0, val))


def _calibrate_rate(
    points: list[tuple[date, float]],
    asymptote: float,
    k_nat: float,
    tau_prior: float,
) -> tuple[float, float]:
    """Calibrate ``k_eff`` in ``[0, k_nat]`` from observed control points.

    Returns ``(k_eff, rate_ratio)`` where ``rate_ratio = k_eff / k_nat``.
    """
    if len(points) < 2 or k_nat <= 0.0:
        return k_nat, 1.0

    weighted_sum = 0.0
    weight_total = 0.0
    for i in range(len(points) - 1):
        d0, y0 = points[i]
        d1, y1 = points[i + 1]
        dt = (d1 - d0).days / 365.0
        if dt <= 0.0:
            continue
        if y1 <= y0:
            # Pruning drop or stagnation: observed growth rate is 0.
            k_seg = 0.0
        elif y0 >= asymptote or y1 >= asymptote:
            # Already at/beyond asymptote: cannot infer sub-asymptotic rate.
            continue
        else:
            u0 = math.log(asymptote / y0)
            u1 = math.log(asymptote / y1)
            if u0 <= 0.0 or u1 <= 0.0 or u1 >= u0:
                k_seg = 0.0
            else:
                k_seg = -math.log(u1 / u0) / dt
                k_seg = max(0.0, min(k_nat, k_seg))
        recency_weight = dt * (1.0 + i)
        weighted_sum += recency_weight * k_seg
        weight_total += recency_weight

    if weight_total <= 0.0:
        return k_nat, 1.0

    k_obs = max(0.0, min(k_nat, weighted_sum / weight_total))
    span_years = max(0.0, (points[-1][0] - points[0][0]).days / 365.0)
    shrinkage = span_years / (span_years + tau_prior) if tau_prior > 0.0 else 1.0
    k_eff = (1.0 - shrinkage) * k_nat + shrinkage * k_obs
    k_eff = max(0.0, min(k_nat, k_eff))
    return k_eff, (k_eff / k_nat if k_nat > 0.0 else 1.0)


def _cap_and_asymptote(
    species: Mapping[str, Any] | None,
    metadata: Mapping[str, Any] | None,
    dimension: Dimension,
) -> tuple[float | None, float | None]:
    """Return ``(asymptote_cm, pruning_cap_cm)`` for one dimension."""
    sp_max = (
        _positive(species.get("max_height_cm" if dimension == "height" else "max_spread_cm"))
        if isinstance(species, Mapping)
        else None
    )
    cap = (
        target_height_from_metadata(metadata)
        if dimension == "height"
        else target_spread_from_metadata(metadata)
    )
    if sp_max is not None and cap is not None:
        return max(sp_max, cap), cap
    if sp_max is not None:
        return sp_max, None
    if cap is not None:
        return cap, cap
    return None, None


def evaluate_growth_dimension(
    species: Mapping[str, Any] | None,
    metadata: Mapping[str, Any] | None,
    at_date: date,
    dimension: Dimension,
    object_type_name: str = "",
) -> GrowthSample:
    """Evaluate one dimension's growth curve at ``at_date`` with provenance.

    When the plant has no observations for either dimension, returns the static
    cap/species fallback (``SAMPLE_TARGET`` / ``SAMPLE_SPECIES`` /
    ``SAMPLE_NONE``) — note that ``grown_height_cm`` / ``grown_spread_cm``
    return ``None`` in that static case so callers can distinguish active
    timeline growth from static sizing.
    """
    asymptote, cap = _cap_and_asymptote(species, metadata, dimension)
    points, is_derived = effective_observations_for_dimension(species, metadata, dimension)
    if not points:
        if cap is not None:
            return GrowthSample(cap, SAMPLE_TARGET, is_capped=True)
        if asymptote is not None:
            return GrowthSample(asymptote, SAMPLE_SPECIES)
        return GrowthSample(None, SAMPLE_NONE)

    species_map = species if isinstance(species, Mapping) else {}
    k_nat = natural_gompertz_rate(species_map, dimension, object_type_name)
    tau_prior = _prior_tau_years(species_map, object_type_name)
    k_eff, rate_ratio = (
        _calibrate_rate(points, asymptote, k_nat, tau_prior)
        if asymptote is not None
        else (0.0, 1.0)
    )

    # Exact hit on an observation date.
    for obs_date, obs_val in points:
        if obs_date == at_date:
            src = SAMPLE_DERIVED if is_derived else SAMPLE_OBSERVED
            return GrowthSample(obs_val, src, calibrated_rate_ratio=rate_ratio)

    first_date, first_val = points[0]
    last_date, last_val = points[-1]

    # Before the earliest observation.
    if at_date < first_date:
        planted = planting_date_from_metadata(metadata)
        if (
            planted is not None
            and planted < first_date
            and asymptote is not None
        ):
            clamped_day = max(at_date, planted)
            dt_years = (clamped_day - first_date).days / 365.0
            val = _gompertz_step(first_val, asymptote, k_nat, dt_years)
            src = SAMPLE_DERIVED if is_derived else SAMPLE_FORECAST
            return GrowthSample(val, src, calibrated_rate_ratio=rate_ratio)
        src = SAMPLE_DERIVED if is_derived else SAMPLE_FORECAST
        return GrowthSample(first_val, src, calibrated_rate_ratio=rate_ratio)

    # Between two observations: Fritsch-Carlson PCHIP.
    if at_date < last_date:
        origin = first_date
        xs = [(d - origin).days / 365.0 for d, _ in points]
        ys = [v for _, v in points]
        x = (at_date - origin).days / 365.0
        val = _pchip_eval(xs, ys, x)
        src = SAMPLE_DERIVED if is_derived else SAMPLE_INTERPOLATED
        return GrowthSample(val, src, calibrated_rate_ratio=rate_ratio)

    # After the last observation: calibrated Gompertz forecast + optional cap.
    if asymptote is None:
        src = SAMPLE_DERIVED if is_derived else SAMPLE_FORECAST
        return GrowthSample(last_val, src, calibrated_rate_ratio=rate_ratio)

    dt_years = (at_date - last_date).days / 365.0
    val = _gompertz_step(last_val, asymptote, k_eff, dt_years)
    is_capped = False
    if cap is not None and last_val <= cap and val >= cap:
        val = cap
        is_capped = True
    src = SAMPLE_DERIVED if is_derived else SAMPLE_FORECAST
    return GrowthSample(
        val,
        src,
        calibrated_rate_ratio=rate_ratio,
        is_capped=is_capped,
    )


def _grown_dimension(
    species: Mapping[str, Any] | None,
    metadata: Mapping[str, Any] | None,
    at_date: date,
    dimension: Dimension,
    object_type_name: str,
) -> float | None:
    """Return the active growth-curve value, or ``None`` when growth is inactive."""
    points, _derived = effective_observations_for_dimension(species, metadata, dimension)
    if not points:
        return None
    asymptote, _cap = _cap_and_asymptote(species, metadata, dimension)
    # Without a biological/pruned asymptote a single point cannot project a curve
    # (static SOURCE_CURRENT handles it), whereas 2+ dated points still interpolate.
    if asymptote is None and len(points) < 2:
        return None
    return evaluate_growth_dimension(
        species, metadata, at_date, dimension, object_type_name
    ).value_cm


@dataclass(frozen=True, slots=True)
class ResolvedPlantSize:
    """Unified plant size at a plan date — THE single source for 2D, 3D, shadows and panels."""

    height_cm: float | None
    spread_cm: float | None
    height_source: str
    spread_source: str
    growth_driven: bool
    spread_locked_by_details: bool
    height_sample: GrowthSample | None = None
    spread_sample: GrowthSample | None = None


def resolve_plant_display_size(
    species: Mapping[str, Any] | None,
    metadata: Mapping[str, Any] | None,
    at_date: date | None,
    object_type_name: str = "",
    *,
    fallback_spread_cm: float | None = None,
) -> ResolvedPlantSize:
    """Resolve effective display height, spread, provenance and editability in one place.

    Every visual and panel consumer (2D ``CircleItem``, 2D/3D ``footprints.py``,
    ``PropertiesPanel``, ``PlantDatabasePanel``) reads this function so 2D, 3D,
    shadows and Plant Details never disagree.
    """
    sp = species if isinstance(species, Mapping) else {}
    h_sample: GrowthSample | None = None
    w_sample: GrowthSample | None = None
    grown_h: float | None = None
    grown_w: float | None = None

    if at_date is not None:
        h_sample = evaluate_growth_dimension(sp, metadata, at_date, "height", object_type_name)
        w_sample = evaluate_growth_dimension(sp, metadata, at_date, "spread", object_type_name)
        grown_h = grown_height_cm(sp, metadata, at_date, object_type_name)
        grown_w = grown_spread_cm(sp, metadata, at_date, object_type_name)

    growth_driven = grown_h is not None or grown_w is not None

    # Height resolution
    if grown_h is not None and h_sample is not None:
        height_cm: float | None = grown_h
        height_source = h_sample.source
    else:
        static_h = effective_current_height_cm(sp, metadata)
        if static_h is not None:
            height_cm = static_h
            height_source = (
                SAMPLE_OBSERVED
                if (
                    observations_for_dimension(metadata, "height")
                    or current_height_from_metadata(metadata) is not None
                )
                else SAMPLE_DERIVED
            )
        else:
            cap_h = target_height_from_metadata(metadata)
            if cap_h is not None:
                height_cm = cap_h
                height_source = SAMPLE_TARGET
            else:
                sp_h = _positive(sp.get("max_height_cm"))
                height_cm = sp_h
                height_source = SAMPLE_SPECIES if sp_h is not None else SAMPLE_NONE

    # Spread resolution
    if grown_w is not None and w_sample is not None:
        spread_cm: float | None = grown_w
        spread_source = w_sample.source
        spread_locked = True
    else:
        static_w = effective_current_spread_cm(sp, metadata)
        if static_w is not None:
            spread_cm = static_w
            spread_source = (
                SAMPLE_OBSERVED
                if (
                    observations_for_dimension(metadata, "spread")
                    or current_spread_from_metadata(metadata) is not None
                )
                else SAMPLE_DERIVED
            )
            spread_locked = True
        else:
            cap_w = target_spread_from_metadata(metadata)
            if cap_w is not None:
                spread_cm = cap_w
                spread_source = SAMPLE_TARGET
                spread_locked = True
            else:
                sp_w = _positive(sp.get("max_spread_cm"))
                spread_cm = fallback_spread_cm if fallback_spread_cm is not None else sp_w
                spread_source = SAMPLE_SPECIES if sp_w is not None else SAMPLE_NONE
                spread_locked = False

    return ResolvedPlantSize(
        height_cm=height_cm,
        spread_cm=spread_cm,
        height_source=height_source,
        spread_source=spread_source,
        growth_driven=growth_driven,
        spread_locked_by_details=spread_locked,
        height_sample=h_sample,
        spread_sample=w_sample,
    )


def normalize_plant_instance_growth(
    instance: Mapping[str, Any] | None,
    *,
    explicit_observations: bool = False,
    explicit_current_height: bool = False,
    explicit_current_spread: bool = False,
) -> dict[str, Any]:
    """Normalize ``planting_date``, ``size_observations`` and legacy ``current_*`` together.

    Shared by the Plant Details panel, Growth Curve dialog and MCP write path so
    ``size_observations`` on ``planting_date`` and ``current_height_cm`` /
    ``current_spread_cm`` can never contradict each other.
    """
    result = deepcopy(dict(instance or {}))
    planted = _parse_iso_date(result.get("planting_date"))
    raw_list = result.get("size_observations")
    has_obs_list = isinstance(raw_list, list)
    obs = raw_observations_from_metadata({"plant_instance": result}) if has_obs_list else []
    by_date: dict[date, dict[str, Any]] = {}
    for entry in obs:
        d = _parse_iso_date(entry.get("date"))
        if d is not None:
            by_date[d] = dict(entry)

    # When explicit current_* values were edited on a plant that also carries
    # planting_date + size_observations, mirror them into the planting-date row.
    if planted is not None and (has_obs_list or explicit_observations):
        if explicit_current_height:
            ch = _positive(result.get("current_height_cm"))
            row = by_date.setdefault(planted, {"date": planted.isoformat()})
            if ch is None:
                row.pop("height_cm", None)
            else:
                row["height_cm"] = ch
            if "height_cm" not in row and "spread_cm" not in row:
                by_date.pop(planted, None)
        if explicit_current_spread:
            cw = _positive(result.get("current_spread_cm"))
            if cw is None:
                cw = _positive(result.get("current_diameter_cm"))
            row = by_date.setdefault(planted, {"date": planted.isoformat()})
            if cw is None:
                row.pop("spread_cm", None)
            else:
                row["spread_cm"] = cw
            if "height_cm" not in row and "spread_cm" not in row:
                by_date.pop(planted, None)

        ordered = [by_date[d] for d in sorted(by_date)]
        if ordered:
            result["size_observations"] = ordered
        else:
            result.pop("size_observations", None)

        # Mirror the planting-date observation back into legacy current_* so
        # legacy readers and curve readers always agree.
        planted_row = by_date.get(planted)
        if planted_row is not None:
            if "height_cm" in planted_row:
                result["current_height_cm"] = planted_row["height_cm"]
            elif explicit_observations and not explicit_current_height:
                result.pop("current_height_cm", None)
            if "spread_cm" in planted_row:
                result["current_spread_cm"] = planted_row["spread_cm"]
                result.pop("current_diameter_cm", None)
            elif explicit_observations and not explicit_current_spread:
                result.pop("current_spread_cm", None)
                result.pop("current_diameter_cm", None)
        elif explicit_observations:
            if not explicit_current_height:
                result.pop("current_height_cm", None)
            if not explicit_current_spread:
                result.pop("current_spread_cm", None)
                result.pop("current_diameter_cm", None)
    elif has_obs_list:
        ordered = [by_date[d] for d in sorted(by_date)]
        if ordered:
            result["size_observations"] = ordered
        else:
            result.pop("size_observations", None)
    return result


def grown_height_cm(
    species: Mapping[str, Any] | None,
    metadata: Mapping[str, Any] | None,
    at_date: date,
    object_type_name: str = "",
) -> float | None:
    """Date-projected height from the plant's growth curve, or None if inactive."""
    return _grown_dimension(species, metadata, at_date, "height", object_type_name)


def grown_spread_cm(
    species: Mapping[str, Any] | None,
    metadata: Mapping[str, Any] | None,
    at_date: date,
    object_type_name: str = "",
) -> float | None:
    """Date-projected canopy spread from the plant's growth curve, or None if inactive."""
    return _grown_dimension(species, metadata, at_date, "spread", object_type_name)


def growth_share(
    metadata: Mapping[str, Any] | None,
    at_date: date,
    object_type_name: str = "",
) -> float | None:
    """How far along its growth a plant is at ``at_date`` (0..1) — or None when
    the plant does not grow on the timeline (3D info card, Phase 17 L2.3).

    Returns ``0.0`` on or before the planting/first-observation date and rises
    along the plant's calibrated Gompertz curve toward ``1.0`` at the mature
    asymptote (or per-plant pruning cap).
    """
    species = (metadata or {}).get("plant_species")
    if not isinstance(species, Mapping):
        return None
    h = grown_height_cm(species, metadata, at_date, object_type_name)
    w = grown_spread_cm(species, metadata, at_date, object_type_name)
    if h is None and w is None:
        return None
    planted = planting_date_from_metadata(metadata)
    if planted is not None and at_date <= planted:
        return 0.0
    ratios: list[float] = []
    dim_vals: tuple[tuple[Dimension, float | None], ...] = (("height", h), ("spread", w))
    for dim, val in dim_vals:
        if val is None:
            continue
        pts, _derived = effective_observations_for_dimension(species, metadata, dim)
        if not pts:
            continue
        start_date, start_val = pts[0]
        if at_date <= start_date:
            ratios.append(0.0)
            continue
        asym, cap = _cap_and_asymptote(species, metadata, dim)
        goal = cap if cap is not None else asym
        if goal is None or goal <= 0.0:
            continue
        if start_val >= goal:
            ratios.append(1.0)
        else:
            ratios.append(max(0.0, min(1.0, (val - start_val) / (goal - start_val))))
    if not ratios:
        return None
    return sum(ratios) / len(ratios)


def sample_growth_curve(
    species: Mapping[str, Any] | None,
    metadata: Mapping[str, Any] | None,
    start_date: date,
    end_date: date,
    dimension: Dimension,
    object_type_name: str = "",
    steps: int = 60,
    *,
    natural_reference: bool = False,
) -> list[tuple[date, float]]:
    """Sample ``(date, cm)`` pairs across ``[start_date, end_date]`` for plotting.

    Includes every observation date in range so the polyline hits control points
    without rounding lag. When ``natural_reference=True``, strips later
    observations and pruning caps so the UI can draw the pale biological
    reference curve behind the user's edited curve.
    """
    if end_date < start_date:
        start_date, end_date = end_date, start_date

    eval_meta: Mapping[str, Any] | None = metadata
    if natural_reference:
        points, _derived = effective_observations_for_dimension(species, metadata, dimension)
        ref_inst: dict[str, Any] = {}
        planted = planting_date_from_metadata(metadata)
        if planted is not None:
            ref_inst["planting_date"] = planted.isoformat()
        if points:
            d0, v0 = points[0]
            key = "height_cm" if dimension == "height" else "spread_cm"
            ref_inst["size_observations"] = [{"date": d0.isoformat(), key: v0}]
        eval_meta = {"plant_instance": ref_inst}

    total_days = max(1, (end_date - start_date).days)
    dates_set: set[date] = {start_date, end_date}
    count = max(2, steps)
    for i in range(1, count):
        offset = round(total_days * i / count)
        dates_set.add(start_date + timedelta(days=offset))
    for obs_date, _ in observations_for_dimension(eval_meta, dimension):
        if start_date <= obs_date <= end_date:
            dates_set.add(obs_date)

    samples: list[tuple[date, float]] = []
    for day in sorted(dates_set):
        sample = evaluate_growth_dimension(
            species, eval_meta, day, dimension, object_type_name
        )
        if sample.value_cm is not None:
            samples.append((day, sample.value_cm))
    return samples


def default_horizon_years(
    species: Mapping[str, Any] | None, object_type_name: str = ""
) -> float:
    """Sensible default chart horizon (years) for the curve preview & dialog."""
    species_map = species if isinstance(species, Mapping) else {}
    if _is_annual_species(species_map, object_type_name):
        return max(0.5, min(1.0, years_to_maturity(species_map, object_type_name) * 1.4))
    rate = str(species_map.get("growth_rate", "") or "").strip().lower()
    if object_type_name == "TREE":
        if rate == "slow":
            return 25.0
        if rate == "fast":
            return 10.0
        return 15.0
    if rate == "slow":
        return 8.0
    return 5.0


def upsert_observation(
    instance: Mapping[str, Any] | None,
    obs_date: date,
    *,
    height_cm: float | None = None,
    spread_cm: float | None = None,
    set_height: bool = False,
    set_spread: bool = False,
) -> dict[str, Any]:
    """Return a fresh ``plant_instance`` dict with ``obs_date`` updated.

    Pass ``set_height=True`` / ``set_spread=True`` to update (or clear when
    ``None``) that dimension on ``obs_date``. Materialises the legacy
    ``(planting_date, current_*)`` anchor into ``size_observations`` when a
    second date is added so history is never lost, and keeps ``current_*`` in
    sync with the planting-date entry.
    """
    result = deepcopy(dict(instance or {}))
    planted = _parse_iso_date(result.get("planting_date"))
    entries = all_observations({"plant_instance": result})
    by_date: dict[date, dict[str, Any]] = {}
    for entry in entries:
        d = _parse_iso_date(entry.get("date"))
        if d is not None:
            by_date[d] = dict(entry)

    row = by_date.setdefault(obs_date, {"date": obs_date.isoformat()})
    if set_height:
        h = _positive(height_cm)
        if h is None:
            row.pop("height_cm", None)
        else:
            row["height_cm"] = h
    if set_spread:
        w = _positive(spread_cm)
        if w is None:
            row.pop("spread_cm", None)
        else:
            row["spread_cm"] = w

    if "height_cm" not in row and "spread_cm" not in row:
        by_date.pop(obs_date, None)

    ordered = [by_date[d] for d in sorted(by_date)]
    if ordered:
        result["size_observations"] = ordered
    else:
        result.pop("size_observations", None)

    # Keep legacy current_* synced with the planting-date observation (or
    # clear them if the planting-date observation was removed).
    if planted is not None and obs_date == planted:
        planted_row = by_date.get(planted)
        if set_height:
            if planted_row and "height_cm" in planted_row:
                result["current_height_cm"] = planted_row["height_cm"]
            else:
                result.pop("current_height_cm", None)
        if set_spread:
            if planted_row and "spread_cm" in planted_row:
                result["current_spread_cm"] = planted_row["spread_cm"]
            else:
                result.pop("current_spread_cm", None)
                result.pop("current_diameter_cm", None)
    elif not ordered:
        result.pop("current_height_cm", None)
        result.pop("current_spread_cm", None)
        result.pop("current_diameter_cm", None)
    return result


def remove_observation(
    instance: Mapping[str, Any] | None,
    obs_date: date,
    *,
    dimension: Dimension | None = None,
) -> dict[str, Any]:
    """Return a fresh ``plant_instance`` dict with ``obs_date`` (or one dimension) removed."""
    return upsert_observation(
        instance,
        obs_date,
        height_cm=None,
        spread_cm=None,
        set_height=(dimension in (None, "height")),
        set_spread=(dimension in (None, "spread")),
    )
