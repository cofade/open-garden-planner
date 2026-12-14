"""The plan's plant region and the ONE regional-visibility rule (ADR-091, FR-PLANT-27).

Qt-free, plain values in and out. Every surface that lists or searches plant records
(the catalogue, the gallery, search and the Agent API) calls the predicates here
instead of writing a second filter.

The model
---------

* A plant record may carry an informational ``regions`` list of region ids (empty
  when unscoped). Records without a region stay unbadged and are never filtered out.
* A plan's region lives in its ``location`` dict as two additive keys,
  ``region`` (a known region id, or absent when unset) and ``region_source``
  (``derived``, ``user`` or ``unset``). An old location dict without those keys is
  an unset region and keeps its exact old shape.
* A region is advisory. With the "my region only" filter OFF every record is
  visible; with it ON only records whose ``regions`` contain the plan's region and
  unscoped records remain. A scoped record that does not match the plan's region
  carries its region as an informational badge; a matching record does not.
* ``region_match`` is true only when the plan has a region that the record lists.

Derivation is deliberately narrow: :func:`derive_region` answers only where the
coordinates fall inside a conservative polygon of the low-elevation Arizona lower
desert. It never guesses from a USDA hardiness zone (a zone does not distinguish
the low desert), never guesses outside that polygon, and is never called at load
time for a template or a bundled example (that is a UI/load rule).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

# --------------------------------------------------------------------------- keys

#: Location-dict keys; additive, so an old location without them is unchanged.
REGION_KEY = "region"
REGION_SOURCE_KEY = "region_source"

# --------------------------------------------------------------------------- regions

#: The only region id known today. Adding a region means adding its id here (and its
#: display name in the UI); an unknown id is refused by every writer.
ARIZONA_LOWER_DESERT = "arizona_lower_desert"
KNOWN_REGIONS: tuple[str, ...] = (ARIZONA_LOWER_DESERT,)
#: Alias used by plan-location callers.
REGIONS = KNOWN_REGIONS

# --------------------------------------------------------------------------- sources

REGION_SOURCE_DERIVED = "derived"
REGION_SOURCE_USER = "user"
REGION_SOURCE_UNSET = "unset"
REGION_SOURCES: tuple[str, ...] = (
    REGION_SOURCE_DERIVED,
    REGION_SOURCE_USER,
    REGION_SOURCE_UNSET,
)

# --------------------------------------------------------------------------- derivation

#: Conservative (latitude, longitude) polygon, degrees, for the Arizona lower desert.
#: It covers the low-elevation Sonoran Desert valleys of southwestern and south-central
#: Arizona: the Yuma / lower Colorado River valley (inside the state's west border, so
#: Blythe, California is outside), Ajo / Gila Bend, the Organ Pipe / Lukeville border,
#: the Phoenix metro, Casa Grande / Florence and the Tucson metro. It deliberately
#: excludes higher-elevation desert and woodland (Prescott, Flagstaff, Payson, Globe,
#: Benson, Sierra Vista, Nogales), the Mojave desert to the north-west and the rest of
#: California and Mexico. That is the narrow, reliable match ADR-091 asks for: outside
#: this polygon :func:`derive_region` returns ``None`` ("unknown"), never a guess.
LOW_DESERT_POLYGON: tuple[tuple[float, float], ...] = (
    (31.70, -114.92),  # south-west: border west of San Luis / Lukeville
    (31.70, -111.05),  # south-central: Green Valley corridor, eastward to the Tucson basin
    (32.00, -110.45),  # east of Tucson / Vail, excluding Benson
    (32.60, -110.50),  # east side of the Tucson basin
    (33.05, -110.75),  # east of Casa Grande / Florence, excluding Globe
    (33.60, -111.10),  # east of Apache Junction / Fountain Hills
    (34.00, -111.80),  # north edge of the Phoenix metro (Anthem / New River)
    (34.00, -114.50),  # north-west: latitude limit below Parker and Lake Havasu
    (33.60, -114.53),  # west side of the Colorado River near Blythe (excluded)
    (32.75, -114.75),  # west side near Yuma
)


def _inside_polygon(latitude: float, longitude: float, polygon: tuple[tuple[float, float], ...]) -> bool:
    """Point-in-polygon test (inclusive boundary) for (latitude, longitude) vertices."""
    inside = False
    count = len(polygon)
    for index in range(count):
        lat_a, lon_a = polygon[index]
        lat_b, lon_b = polygon[(index + 1) % count]
        # On-segment counts as inside, so a point exactly on the documented edge is not
        # decided by floating-point ray-casting luck.
        cross = (lat_b - lat_a) * (longitude - lon_a) - (lon_b - lon_a) * (latitude - lat_a)
        if abs(cross) <= 1e-12 and (
            min(lat_a, lat_b) - 1e-12 <= latitude <= max(lat_a, lat_b) + 1e-12
            and min(lon_a, lon_b) - 1e-12 <= longitude <= max(lon_a, lon_b) + 1e-12
        ):
            return True
        if (lat_a > latitude) != (lat_b > latitude):
            lon_cross = lon_a + (latitude - lat_a) * (lon_b - lon_a) / (lat_b - lat_a)
            if longitude < lon_cross:
                inside = not inside
    return inside


def derive_region(latitude: Any, longitude: Any) -> str | None:
    """The reliably derived region id for these coordinates, or ``None``.

    Deliberately coordinate-only and narrow: the low-desert polygon in
    :data:`LOW_DESERT_POLYGON` sets :data:`ARIZONA_LOWER_DESERT`; every other place,
    an out-of-range coordinate or a non-number returns ``None`` (leave the plan's
    region unset and show "unknown"; never guess from a hardiness zone).
    """
    if isinstance(latitude, bool) or isinstance(longitude, bool):
        return None
    if not isinstance(latitude, (int, float)) or not isinstance(longitude, (int, float)):
        return None
    lat = float(latitude)
    lon = float(longitude)
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    if _inside_polygon(lat, lon, LOW_DESERT_POLYGON):
        return ARIZONA_LOWER_DESERT
    return None


# --------------------------------------------------------------------------- values


def _clean_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    return text or None


def _known_region(value: Any) -> str | None:
    region = _clean_id(value)
    return region if region in KNOWN_REGIONS else None


def normalise_region_source(value: Any) -> str:
    """One of ``derived``, ``user`` or ``unset``; an absent or unknown value is ``unset``."""
    source = _clean_id(value)
    return source if source in REGION_SOURCES else REGION_SOURCE_UNSET


def region_of(location: Mapping[str, Any] | None) -> str | None:
    """The plan's stored region id, or ``None`` when unset/absent/not a known region.

    A location without the additive ``region`` key reads as unset. A hand-edited
    unknown id also reads as unset, so every surface sees one known vocabulary.
    """
    if not isinstance(location, Mapping):
        return None
    return _known_region(location.get(REGION_KEY))


def region_source_of(location: Mapping[str, Any] | None) -> str:
    """The plan's region provenance (normalised); ``unset`` when no region is set."""
    if region_of(location) is None:
        return REGION_SOURCE_UNSET
    assert isinstance(location, Mapping)
    return normalise_region_source(location.get(REGION_SOURCE_KEY))


def plan_region(location: Mapping[str, Any] | None) -> tuple[str | None, str]:
    """The plan's ``(region, region_source)``; a compatibility helper for callers."""
    return region_of(location), region_source_of(location)


def normalise_record_regions(record_regions: Any) -> tuple[str, ...]:
    """A record's ``regions`` metadata as canonical, de-duplicated ids in order.

    Empty/absent metadata, a malformed value or a non-string entry yields no region
    (unscoped), never an error: a hand-edited or online record stays visible/unbadged.
    """
    if record_regions is None:
        return ()
    if isinstance(record_regions, str):
        entries: tuple[Any, ...] = (record_regions,)
    elif isinstance(record_regions, Iterable) and not isinstance(record_regions, (bytes, Mapping)):
        entries = tuple(record_regions)
    else:
        return ()
    result: list[str] = []
    for entry in entries:
        region = _clean_id(entry)
        if region is not None and region not in result:
            result.append(region)
    return tuple(result)


# --------------------------------------------------------------------------- the one rule


def region_matches(record_regions: Any, plan_region: Any) -> bool:
    """True only when the plan has a known region and the record lists that region."""
    region = _known_region(plan_region)
    if region is None:
        return False
    return region in normalise_record_regions(record_regions)


def is_region_visible(record_regions: Any, plan_region: Any, my_region_only: bool) -> bool:
    """The single visibility rule: may this record show under these region settings?

    * The filter off: every record is visible.
    * The filter on: an unscoped record (no ``regions``) stays visible; a scoped
      record is visible only when it matches the plan's region. With no plan region
      no scoped record matches, so only unscoped records remain.
    """
    if not my_region_only:
        return True
    if not normalise_record_regions(record_regions):
        return True
    return region_matches(record_regions, plan_region)


def badge_regions(record_regions: Any, plan_region: Any) -> tuple[str, ...]:
    """Region ids to badge on this record: its regions, unless they match the plan.

    Unscoped records are always unbadged (``()``). A matching record is unbadged.
    A scoped record that does not match the plan's region (including when the plan
    region is unset) returns its regions, in record order, as informational badges.
    """
    regions = normalise_record_regions(record_regions)
    if not regions:
        return ()
    if region_matches(regions, plan_region):
        return ()
    return regions


def region_visible(
    record_regions: Any, plan_region: Any, my_region_only: bool = False
) -> bool:
    """Compatibility alias for the one visibility rule."""
    return is_region_visible(record_regions, plan_region, my_region_only)


def region_match(record_regions: Any, plan_region: Any) -> bool | None:
    """``None`` when the plan region is unset, else whether the record matches."""
    if _known_region(plan_region) is None:
        return None
    return region_matches(record_regions, plan_region)
