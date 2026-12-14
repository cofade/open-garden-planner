"""Phase 2 of an action that uses the network: the fetch itself (#834, ADR-084).

An action that leaves the computer works in three phases (the ``ogp-agent-parity``
skill, "Actions that use the network or take long"):

1. **prepare**, on the Qt main thread: an operation validates the request, reads the
   settings and builds one of the request objects below (the API keys travel inside
   it, never as a bare string in a result);
2. **fetch**, OFF the main thread: one of the functions below. Nothing from Qt is
   touched here, and every failure becomes a :class:`NetworkFetchError` whose message
   is this module's own sentence, never the text of an HTTP library's exception (that
   text can hold the request URL, and the URL can hold the key);
3. **apply**, on the main thread: a second operation applies the answer.

The companion panel and the Agent API's tools run the same functions. The Search Plant
Database dialog and the satellite map picker still call the same clients directly
(``PlantAPIManager.search``/``get_by_id``, ``google_maps_service.fetch_bbox``), which the
functions here wrap: one client per service, two call sites for those two fetches.

Qt-free and socket-free: the requests go through the existing clients
(``services/plant_api/``, ``services/google_maps_service.py``), which are the modules
``tests/unit/test_privacy_inventory.py`` lists; this module opens no connection itself.
"""

from __future__ import annotations

import io
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from open_garden_planner.models.plant_data import PlantSpeciesData
    from open_garden_planner.services.google_maps_service import BoundingBox
    from open_garden_planner.services.plant_api.manager import PlantAPIManager
    from open_garden_planner.services.plant_api.permapeople_client import PermapeopleClient

logger = logging.getLogger(__name__)

#: The online plant databases, by the names ``PlantSpeciesData.data_source`` carries.
ONLINE_PLANT_SOURCES: tuple[str, ...] = ("trefle", "perenual", "permapeople")

#: The longest a text field taken from a provider's answer may be in a result.
_MAX_TEXT = 200


class NetworkFetchError(Exception):
    """A fetch that failed; ``str()`` is a sentence safe to show an agent or a user.

    Args:
        code: A short stable key (``"fetch_failed"``, ``"no_such_plant"``, ...).
        message: This module's own English sentence. It never contains an exception's
            text from a lower layer, so it cannot carry a key or a request URL.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _clean_text(value: Any) -> str:
    """A provider's text field as a short plain string (the answer is untrusted)."""
    if value is None:
        return ""
    text = str(value).strip()
    return text[:_MAX_TEXT]


def _clean_number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


# ------------------------------------------------------------------ plant search


@dataclass(frozen=True)
class PlantSearchRequest:
    """What an online plant search needs, built on the main thread (phase 1).

    ``manager`` carries the credentials read from Preferences; it is never returned to
    an agent and its ``repr`` names no key.
    """

    manager: PlantAPIManager = field(repr=False)
    query: str
    limit: int
    configured_sources: tuple[str, ...]


def plant_match(
    record: PlantSpeciesData,
    *,
    regions: Sequence[str] = (),
    region_match: bool | None = None,
) -> dict[str, Any]:
    """One search hit as a plain dict: where it came from and the id to apply it by.

    ``regions`` and ``region_match`` are the catalogue record's advisory region
    metadata (ADR-091): the ids the record is scoped to (empty when unscoped) and
    whether it lists the plan's region (None when the plan has no region). Online
    results carry no catalogue regions, so their defaults are empty and None.
    """
    return {
        "source": _clean_text(record.data_source).lower(),
        "plant_id": _clean_text(record.source_id),
        "scientific_name": _clean_text(record.scientific_name),
        "common_name": _clean_text(record.common_name),
        "family": _clean_text(record.family),
        "max_height_cm": _clean_number(record.max_height_cm),
        "max_spread_cm": _clean_number(record.max_spread_cm),
        "regions": list(regions),
        "region_match": region_match,
    }


def search_plants_online(request: PlantSearchRequest) -> dict[str, Any]:
    """Run ``PlantAPIManager.search`` (phase 2) and describe its answer honestly.

    The manager asks the user's custom plant library, then each configured database in
    order (Trefle, Perenual, Permapeople), and STOPS at the first database that returns
    anything: the answer is that one database's, not a merge. ``answered_by`` names it.

    Raises:
        NetworkFetchError: every configured database failed (``fetch_failed``).
    """
    manager = request.manager
    try:
        records = manager.search(request.query, limit=request.limit)
    except Exception:
        # Untrusted input enters here (invariant 14). The exception's text can hold the
        # request URL with the key in it, so it is neither logged nor passed on.
        logger.warning("Online plant search failed in every configured database")
        raise NetworkFetchError(
            "fetch_failed",
            "Every configured plant database failed to answer (offline, a rejected key "
            "or a service outage). Nothing was changed; try again later, or check the "
            "keys in Preferences > Plant APIs.",
        ) from None
    matches: list[dict[str, Any]] = []
    for record in records:
        try:
            matches.append(plant_match(record))
        except Exception:  # a malformed record is skipped, never fatal
            logger.warning("Skipped a malformed plant search result")
    online = [m["source"] for m in matches if m["source"] in ONLINE_PLANT_SOURCES]
    return {
        "query": request.query,
        "answered_by": online[0] if online else None,
        "configured_sources": list(request.configured_sources),
        "failed_sources": [str(s).lower() for s in manager.last_search_failed_sources],
        "results": matches,
    }


@dataclass(frozen=True)
class SpeciesDetailRequest:
    """What fetching one online species needs, built on the main thread (phase 1)."""

    manager: PlantAPIManager = field(repr=False)
    item_id: str
    source: str
    plant_id: str


def fetch_species_detail(request: SpeciesDetailRequest) -> PlantSpeciesData:
    """The full record of one online species (phase 2): ``PlantAPIManager.get_by_id``.

    The record must describe the plant asked for (``source_id == plant_id``, the
    contract ``PlantAPIClient.get_by_id`` documents and the search dialog checks).

    Raises:
        NetworkFetchError: ``detail_unavailable`` (the provider keeps this record behind
            a paid plan), ``wrong_record`` (it answered with another plant) or
            ``fetch_failed``.
    """
    from open_garden_planner.services.plant_api.base import PlantDetailUnavailableError

    try:
        detail = request.manager.get_by_id(request.plant_id, request.source)
    except PlantDetailUnavailableError:
        raise NetworkFetchError(
            "detail_unavailable",
            f"{request.source} has no detail record for plant {request.plant_id!r} on "
            "this account's plan; nothing was changed. Pick another result.",
        ) from None
    except Exception:
        logger.warning("Fetching species details from %s failed", request.source)
        raise NetworkFetchError(
            "fetch_failed",
            f"{request.source} did not return plant {request.plant_id!r} (offline, a "
            "rejected key, an unknown id or a service outage). Nothing was changed; check "
            "the id with search_plants_online and try again.",
        ) from None
    if _clean_text(getattr(detail, "source_id", "")) != request.plant_id:
        raise NetworkFetchError(
            "wrong_record",
            f"{request.source} answered with a different plant than {request.plant_id!r}; "
            "nothing was changed.",
        )
    return detail


# ------------------------------------------------------------------ companions


@dataclass(frozen=True)
class CompanionRequest:
    """What a Permapeople companion fetch needs, built on the main thread (phase 1).

    ``cached`` holds the cached answer when one was found (and ``force`` was off); the
    fetch is then skipped. ``client`` carries the Permapeople credentials.
    """

    species_name: str
    cached: list[dict[str, Any]] | None
    client: PermapeopleClient | None = field(default=None, repr=False)


def fetch_permapeople_companions(request: CompanionRequest) -> list[dict[str, Any]]:
    """The companion relationships Permapeople lists for a species (phase 2).

    The same two requests the companion panel always made: find the plant
    (``search(name, limit=1)``), then read its companions.

    Raises:
        NetworkFetchError: ``no_such_plant`` (Permapeople has no plant of that name) or
            ``fetch_failed``.
    """
    if request.cached is not None:
        return list(request.cached)
    client = request.client
    if client is None:  # phase 1 refuses this; a guard, not a path
        raise NetworkFetchError("not_configured", "Permapeople is not configured.")
    try:
        results = client.search(request.species_name, limit=1)
        plant_id = _clean_text(results[0].source_id) if results else ""
        if not plant_id:
            raise NetworkFetchError(
                "no_such_plant",
                f"Permapeople has no plant named {request.species_name!r}; nothing was "
                "changed. Try the scientific name.",
            )
        companions = client.get_companions(plant_id)
    except NetworkFetchError:
        raise
    except Exception:
        logger.warning("Fetching companion data from Permapeople failed")
        raise NetworkFetchError(
            "fetch_failed",
            "Permapeople did not answer (offline, a rejected key or a service outage). "
            "Nothing was changed; try again later.",
        ) from None
    return [dict(c) for c in companions if isinstance(c, dict)]


# ------------------------------------------------------------------ satellite


@dataclass(frozen=True)
class SatelliteRequest:
    """What a satellite fetch needs, built on the main thread (phase 1)."""

    bbox: BoundingBox
    api_key: str = field(repr=False)


@dataclass(frozen=True)
class SatelliteImage:
    """A fetched satellite picture, encoded off the main thread for phase 3.

    The PNG encode of a stitched mosaic takes long enough that it belongs in phase 2;
    phase 3 only decodes it into the canvas item.
    """

    png_bytes: bytes = field(repr=False)
    meters_per_pixel: float
    zoom: int
    nw: tuple[float, float]
    se: tuple[float, float]
    tile_grid: tuple[int, int]
    source: str
    attribution: str


def encode_satellite_image(result: Any) -> SatelliteImage:
    """A ``google_maps_service.FetchResult`` as a :class:`SatelliteImage` (PNG bytes)."""
    buffer = io.BytesIO()
    result.image.save(buffer, format="PNG")
    bbox = result.bbox
    return SatelliteImage(
        png_bytes=buffer.getvalue(),
        meters_per_pixel=float(result.meters_per_pixel),
        zoom=int(result.zoom),
        nw=(float(bbox.nw_lat), float(bbox.nw_lng)),
        se=(float(bbox.se_lat), float(bbox.se_lng)),
        tile_grid=(int(result.tile_grid[0]), int(result.tile_grid[1])),
        source=str(result.source),
        attribution=str(result.attribution or ""),
    )


def fetch_satellite_image(
    request: SatelliteRequest, cancel_check: Callable[[], bool] | None = None
) -> SatelliteImage:
    """Fetch the satellite picture of ``request.bbox`` and encode it (phase 2).

    ``cancel_check`` is polled between tiles (``fetch_bbox``), so a timed-out tool call
    or the app closing stops a mosaic instead of fetching the rest of it.

    Raises:
        NetworkFetchError: ``cancelled`` or ``fetch_failed``.
    """
    from open_garden_planner.services.google_maps_service import FetchCancelled, fetch_bbox

    try:
        result = fetch_bbox(request.bbox, api_key=request.api_key, cancel_check=cancel_check)
        return encode_satellite_image(result)
    except FetchCancelled:
        raise NetworkFetchError(
            "cancelled", "The satellite fetch was cancelled; nothing was changed."
        ) from None
    except Exception:
        logger.warning("Fetching the satellite picture failed")
        raise NetworkFetchError(
            "fetch_failed",
            "Google Maps did not return the satellite picture (offline, a rejected or "
            "restricted key, or a service outage). Nothing was changed.",
        ) from None


@dataclass(frozen=True)
class ClimateLookupRequest:
    """Phase 1 output for ``lookup_location_climate`` (#1172)."""

    latitude: float
    longitude: float


def lookup_climate_frost_data(latitude: float, longitude: float) -> Any:
    """Shared climate lookup for both ``LocationDialog`` and ``lookup_location_climate`` (#1172)."""
    from open_garden_planner.services.climate_service import get_climate_service

    return get_climate_service().lookup_frost_dates(latitude, longitude)


def fetch_location_climate(request: ClimateLookupRequest) -> dict[str, Any]:
    """Fetch frost dates, hardiness zone and time zone for coordinates (phase 2, #1172).

    Raises:
        NetworkFetchError: ``fetch_failed`` with a fixed sentence (no lower-layer text).
    """
    try:
        data = lookup_climate_frost_data(request.latitude, request.longitude)
    except Exception:
        logger.warning("Climate lookup failed for (%.4f, %.4f)", request.latitude, request.longitude)
        raise NetworkFetchError(
            "fetch_failed",
            "Could not look up frost dates and climate data for those coordinates "
            "(offline or Open-Meteo service unavailable).",
        ) from None
    return {
        "last_spring_frost": data.last_spring_frost,
        "first_fall_frost": data.first_fall_frost,
        "hardiness_zone": data.hardiness_zone,
        "timezone": data.timezone,
        "source": str(data.data_source or "open_meteo_era5"),
    }
