"""Operations of the actions that use the network (#834, ADR-084).

Three things the app fetches from the internet on a user's request: an online plant
search and the species it applies, a plant's companions from Permapeople, and a
satellite picture as the plan's background. Each works in three phases (the
``ogp-agent-parity`` skill, "Actions that use the network or take long"):

1. a ``prepare_*`` operation, on the Qt main thread: it validates the request, reads the
   keys from the settings and returns a request object from
   ``services/network_fetch.py`` (the key travels inside it; no result shows it);
2. the fetch, OFF the main thread: a function of ``services/network_fetch.py``, run by
   the tool handler's worker thread or the GUI's thread pool;
3. an apply operation, on the main thread, that checks again what it is about to change
   (the user may have edited the plan meanwhile) and applies the answer as ONE undo step
   (or declares why it pushes none).

``search_plant_catalog`` is the offline first step of the same Search Plant Database
dialog: the bundled species and the user's custom plants, no network.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from open_garden_planner.core.operations import OperationRefused, operation
from open_garden_planner.ui.operations.resolve import (
    item_center,
    refresh_soil_mismatches,
    require_unconstrained,
    resolve_plant,
)

if TYPE_CHECKING:
    from open_garden_planner.ui.operations.context import OpContext

#: Why a ``prepare_*`` operation pushes no undo step.
PREPARE_REASON = (
    "It validates a network request and reads the keys from the settings; it changes "
    "nothing. The fetch runs off the main thread after it."
)
#: Why storing companion data pushes no undo step.
COMPANION_REASON = (
    "It fills the app-wide Permapeople companion cache, which is not part of the plan "
    "and has no undo history."
)
#: Where the user enters the keys (the Preferences tab's English name).
SETTINGS_PAGE = "Preferences > Online services"

#: The most results a catalog search returns.
MAX_CATALOG_LIMIT = 200
#: The most results an online search asks for.
MAX_ONLINE_LIMIT = 50
#: The highest latitude Web Mercator (and so Google's static maps) can show.
MAX_MERCATOR_LAT = 85.05112878
#: The smallest side of a satellite area in degrees: the map picker's own limit.
MIN_AREA_DEGREES = 1e-6

#: The refusal codes of the species apply, for the GUI's status text.
APPLY_SPECIES_CODES = frozenset({
    "invalid_species", "not_a_bool", "not_a_plant", "unchanged",
    "invalid_id", "unknown_object", "group_member", "journal_pin", "locked_layer",
    "constrained",
})
#: The refusal codes of the satellite apply, for the GUI's status text.
SATELLITE_CODES = frozenset({
    "invalid_image", "invalid_area_size", "plan_changed", "georeference_exists",
})


def _text(value: Any, name: str, code: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise OperationRefused(code, f"{name} must be a non-empty text.")
    return value.strip()


def _limit(value: Any, highest: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= highest:
        raise OperationRefused(
            "invalid_limit", f"limit must be a whole number from 1 to {highest}."
        )
    return value


# ------------------------------------------------------------- calendar forecast


@operation(
    domain="network", effect="network", gate="write_token", undo="not_undoable",
    reason="Only the calendar display and the weather service cache change.",
)
def weather_forecast(
    ctx: OpContext, *, refresh: bool = False, expanded: bool | None = None,
) -> dict[str, Any]:
    """Run the calendar controls and report their shared forecast without waiting for I/O."""
    if not isinstance(refresh, bool) or (expanded is not None and not isinstance(expanded, bool)):
        raise OperationRefused("not_a_bool", "Use true or false for refresh and expanded.")
    widget = ctx.calendar_view._weather
    holder = widget.holder
    if holder is None:
        raise OperationRefused("unavailable", "Wait for the planting calendar to finish loading.")
    if refresh and holder.place() is None:
        raise OperationRefused("no_location", "Use set_garden_location before refreshing the forecast.")
    if not refresh and expanded is not None and expanded == widget.expanded:
        raise OperationRefused("unchanged", "The forecast table is already in that state.")
    if expanded is not None:
        widget.set_expanded(expanded)
    if refresh:
        widget.refresh()
    status = holder.status()
    forecast = holder.forecast() if status == "ready" else None
    return {
        "status": status,
        "expanded": widget.expanded,
        "fresh": forecast is not None and forecast.is_fresh(),
        "fetched_at": forecast.fetched_at if forecast else None,
        "days": [day.to_dict() for day in forecast.days] if forecast else [],
    }


# ------------------------------------------------------------------ plant search


@operation(domain="network", effect="read", gate="open")
def search_plant_catalog(
    ctx: OpContext, *, text: str, limit: int = 20, region: str | None = None
) -> dict[str, Any]:
    """Search the bundled species and the user's custom plants, offline (#834).

    The first step of Plants > Search Plant Database, which searches offline before it
    offers an online search (``species_catalog.search_offline``). Matches the text in
    scientific names, common names and aliases.

    ``region`` is an optional opt-in filter, off by default (ADR-091, FR-AGENT-112):
    when given, only records scoped to that known region and unscoped records remain,
    through the same ``is_region_visible`` rule as the UI's "my region only" filter.
    An unknown region is refused. Each result carries the catalogue record's
    ``regions`` and whether it matches the plan's own region (``region_match``; None
    when the plan has no region). Neither the plan's region nor ``region`` is carried
    into ``PlantSpeciesData``.
    """
    from open_garden_planner.core.plant_regions import (
        KNOWN_REGIONS,
        normalise_record_regions,
        region_match,
        region_of,
    )
    from open_garden_planner.models.plant_data import species_key
    from open_garden_planner.services.network_fetch import plant_match
    from open_garden_planner.services.species_catalog import (
        offline_catalog,
        search_offline,
    )

    query = _text(text, "text", "empty_text")
    count = _limit(limit, MAX_CATALOG_LIMIT)
    region_filter: str | None = None
    if region is not None:
        if not isinstance(region, str) or region.strip() not in KNOWN_REGIONS:
            raise OperationRefused(
                "unknown_region",
                f"region must be one of {', '.join(KNOWN_REGIONS)}, got {region!r}.",
            )
        region_filter = region.strip()
    # The context's custom plants (the app's library, or the one a test injects).
    raw_records = offline_catalog(ctx.plant_library)
    records = search_offline(
        query,
        library=ctx.plant_library,
        plan_region=region_filter,
        my_region_only=region_filter is not None,
    )
    plan_region = region_of(ctx.project_manager.location)
    results: list[dict[str, Any]] = []
    for record in records[:count]:
        raw = raw_records.get(species_key(record.to_dict()), {})
        raw_regions = raw.get("regions")
        results.append(plant_match(
            record,
            regions=list(normalise_record_regions(raw_regions)),
            region_match=region_match(raw_regions, plan_region),
        ))
    return {"text": query, "total": len(records), "results": results}


@operation(
    domain="network", effect="network", gate="write_token",
    undo="not_undoable", reason=PREPARE_REASON,
)
def prepare_plant_search(
    ctx: OpContext, *, query: str, limit: int = 10
) -> dict[str, Any]:
    """Phase 1 of ``search_plants_online``: the search text and the configured databases.

    Refuses when no online plant database has a key (``PlantAPIManager.search`` would
    otherwise answer an empty list, indistinguishable from "no match").
    """
    del ctx
    from open_garden_planner.services.network_fetch import PlantSearchRequest
    from open_garden_planner.services.plant_api.manager import PlantAPIManager

    text = _text(query, "query", "empty_query")
    count = _limit(limit, MAX_ONLINE_LIMIT)
    manager = PlantAPIManager.from_settings()
    configured = tuple(manager.configured_sources)
    if not configured:
        raise OperationRefused(
            "not_configured",
            "No online plant database is configured (Trefle, Perenual or Permapeople). "
            f"Ask the user to add a key in {SETTINGS_PAGE}; search_plant_catalog "
            "searches the bundled species and custom plants without one.",
        )
    return {"request": PlantSearchRequest(manager, text, count, configured)}


def require_species_target(
    ctx: OpContext, item_id: str, *, allow_constrained: bool = False,
    allow_group_member: bool = False,
) -> Any:
    """The plant a species is applied to: a plant, editable, without a constraint.

    A species assignment resizes the plant's footprint, so it clears the same
    constraint gate ``set_species`` and ``resize_object`` do. The GUI asks it before its
    "apply the database values?" question, so a plant that cannot take the species is
    refused before the user is asked anything. ``allow_constrained`` is the Plant
    Details panel's alone (#826): its Load and Create Custom Plant always applied a
    record to a constrained plant, and still do; ``allow_group_member`` likewise, for a
    plant drilled into in its group (FR-DRILL-02, as ``set_species`` allows).
    """
    item = resolve_plant(
        ctx, item_id, "apply_online_species", allow_group_member=allow_group_member
    )
    if not allow_constrained:
        require_unconstrained(ctx, item, item_id, "apply_online_species")
    return item


@operation(
    domain="network", effect="network", gate="write_token",
    undo="not_undoable", reason=PREPARE_REASON,
)
def prepare_online_species(
    ctx: OpContext, *, item_id: str, source: str, plant_id: str
) -> dict[str, Any]:
    """Phase 1 of ``apply_online_species``: check the plant and the database first.

    Every refusal the apply would make about the plant is made here too, before a
    request spends the user's quota.
    """
    from open_garden_planner.services.network_fetch import (
        ONLINE_PLANT_SOURCES,
        SpeciesDetailRequest,
    )
    from open_garden_planner.services.plant_api.manager import PlantAPIManager

    require_species_target(ctx, item_id)
    name = source.strip().lower() if isinstance(source, str) else ""
    if name not in ONLINE_PLANT_SOURCES:
        raise OperationRefused(
            "not_online_source",
            f"source must be one of {', '.join(ONLINE_PLANT_SOURCES)} (the 'source' of a "
            f"search_plants_online result), not {source!r}. A bundled species is "
            "assigned with set_species.",
        )
    ident = _text(plant_id, "plant_id", "empty_plant_id")
    manager = PlantAPIManager.from_settings()
    if not manager.is_source_configured(name):
        raise OperationRefused(
            "not_configured",
            f"The {name} plant database is not configured. Ask the user to add its key "
            f"in {SETTINGS_PAGE}.",
        )
    return {"request": SpeciesDetailRequest(manager, item_id, name, ident)}


@operation(domain="network", effect="plan_write", gate="write_token")
def apply_species_record(
    ctx: OpContext,
    *,
    item_id: str,
    species: dict[str, Any],
    apply_database_size: bool = True,
    allow_constrained: bool = False,
    allow_group_member: bool = False,
) -> dict[str, Any]:
    """Give a plant a species record (an online or a catalog one): one undo step.

    Phase 3 of ``apply_online_species`` and the body of Plants > Search Plant Database's
    OK. The record is merged with the bundled planting calendar
    (``merge_calendar_data``) and assigned through ``build_species_command``, the same
    command ``set_species`` runs: the plant's species data, its species name (its
    picture) and its footprint, which adopts the species' mature spread.
    ``apply_database_size`` answers the question the GUI asks when the plant has a
    manual spacing override that disagrees with the database: true applies the
    database values, false keeps the user's.

    Refuses when the plant is gone or no longer a plant (the user may have changed the
    plan during the fetch), when it is locked or constrained, and when applying it
    would change nothing (the same record and footprint).

    ``allow_constrained`` is GUI-only; the agent's tool never passes it: Load and Create
    Custom Plant in Plant Details give a constrained plant the record as they always did
    (a species change resizes the footprint, which the agent is refused).
    ``allow_group_member`` is GUI-only; the agent's tool never passes it: the same entries
    reach a member of a group the user drilled into (FR-DRILL-02).
    ``core.operations.GUI_ONLY_KWARGS`` lists both and gate G4 fails a tool that passes one.
    """
    from open_garden_planner.services.bundled_species_db import merge_calendar_data
    from open_garden_planner.ui.plant_species_assignment import build_species_command

    if not isinstance(species, dict) or not (
        str(species.get("scientific_name") or "").strip()
        or str(species.get("common_name") or "").strip()
    ):
        raise OperationRefused(
            "invalid_species", "species must be a species record with a scientific or common name."
        )
    if not isinstance(apply_database_size, bool):
        raise OperationRefused("not_a_bool", "apply_database_size must be true or false.")
    item = require_species_target(
        ctx, item_id, allow_constrained=allow_constrained,
        allow_group_member=allow_group_member,
    )
    merged = merge_calendar_data(dict(species))
    command = build_species_command(item, merged, confirm=lambda: apply_database_size)
    # The same record again still applies when it would reset a resized footprint (the
    # dialog always allowed that); only a call that changes nothing at all is refused.
    if not command.changes_anything():
        raise OperationRefused(
            "unchanged", f"{item_id} already has exactly this species record; nothing to change."
        )
    ctx.command_manager.execute(command)
    refresh_soil_mismatches(ctx)
    cx, cy = item_center(ctx, item)
    return {
        "action": "apply_online_species",
        "item_id": item_id,
        "undo_description": command.english_description,
        "scientific_name": str(merged.get("scientific_name") or ""),
        "common_name": str(merged.get("common_name") or ""),
        "source": str(merged.get("data_source") or ""),
        "x": cx,
        "y": cy,
    }


# ------------------------------------------------------------------ companions


@operation(
    domain="network", effect="network", gate="write_token",
    undo="not_undoable", reason=PREPARE_REASON,
)
def prepare_companion_fetch(
    ctx: OpContext, *, species_name: str, force: bool = False
) -> dict[str, Any]:
    """Phase 1 of a companion fetch: the cached answer, or a configured Permapeople client.

    The companion panel's order: the cache first (unless ``force``), then the
    credentials. A cached answer needs no key and no request.
    """
    del ctx
    from open_garden_planner.services.companion_cache import get_cached_companions
    from open_garden_planner.services.network_fetch import CompanionRequest
    from open_garden_planner.services.plant_api.permapeople_client import PermapeopleClient

    name = _text(species_name, "species_name", "empty_species")
    if not isinstance(force, bool):
        raise OperationRefused("not_a_bool", "force must be true or false.")
    if not force:
        cached = get_cached_companions(name)
        if cached is not None:
            return {"request": CompanionRequest(name, list(cached))}
    client = PermapeopleClient.from_settings()
    if not client.is_configured():
        raise OperationRefused(
            "not_configured",
            "Permapeople is not configured. Ask the user to add the Permapeople key id "
            f"and secret in {SETTINGS_PAGE}.",
        )
    return {"request": CompanionRequest(name, None, client)}


@operation(
    domain="network", effect="app_data", gate="write_token",
    undo="not_undoable", reason=COMPANION_REASON,
)
def store_companion_data(
    ctx: OpContext,
    *,
    species_name: str,
    companions: list[dict[str, Any]],
    from_cache: bool,
) -> dict[str, Any]:
    """Phase 3 of a companion fetch: keep the answer and show it.

    ``CompanionPlantingService.add_provider_companions`` writes the cache file and adds
    the relationships to the companion rules; the companion panel is then refreshed.
    An empty answer stores nothing, as the panel always did.
    """
    name = _text(species_name, "species_name", "empty_species")
    if not isinstance(companions, list) or not all(isinstance(c, dict) for c in companions):
        raise OperationRefused("invalid_companions", "companions must be a list of objects.")
    if companions:
        ctx.companion_service.add_provider_companions(name, companions)
    ctx.refresh_companion_panel()
    listed = [
        {"plant": str(c.get("plant_b") or ""), "type": str(c.get("type") or "beneficial")}
        for c in companions
        if c.get("plant_b")
    ]
    return {
        "species_name": name,
        "from_cache": bool(from_cache),
        "companion_count": len(listed),
        "beneficial": sum(1 for c in listed if c["type"] != "antagonistic"),
        "antagonistic": sum(1 for c in listed if c["type"] == "antagonistic"),
        "companions": listed,
    }


# ------------------------------------------------------------------ satellite


def _require_georeference_consent(ctx: OpContext, replace_georeference: Any) -> None:
    """Refuse a satellite import that would replace the plan's georeference unasked.

    The import binds the plan's georeference to the picture (#1041). File > Load
    Satellite Background asks the user first when the plan already has one; the answer
    arrives here as ``replace_georeference``, and an agent passes it explicitly. Only
    ``True`` is consent.
    """
    if ctx.project_manager.georeference is not None and replace_georeference is not True:
        raise OperationRefused(
            "georeference_exists",
            "The plan already has a georeference, and a satellite import replaces it with "
            "the picture's location. Ask the user, then call again with "
            "replace_georeference=true (or clear_georeference first); nothing changed.",
        )


def _degrees(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise OperationRefused("invalid_area", f"{name} must be a finite number of degrees.")
    return float(value)


@operation(
    domain="network", effect="network", gate="write_token",
    undo="not_undoable", reason=PREPARE_REASON,
)
def prepare_satellite_background(
    ctx: OpContext,
    *,
    north: float,
    west: float,
    south: float,
    east: float,
    bind_georeference: bool = False,
    replace_georeference: bool = False,
) -> dict[str, Any]:
    """Phase 1 of ``load_satellite_background``: check the area and find the key.

    The area must be a real rectangle (each side above the map picker's 1e-6 degree
    limit), inside Web Mercator's latitudes, not crossing the 180th meridian, and its
    picture must give a canvas the plan can have (``validate_canvas_size``): the canvas
    is resized to the picture. With ``bind_georeference`` a plan that already has a
    georeference needs ``replace_georeference=True`` (``georeference_exists``). All
    checked before a request is billed. Without ``bind_georeference`` the import leaves
    the plan's georeference alone, exactly as the tool did before #1041.
    """
    from open_garden_planner.core.plan_io import (
        MAX_CANVAS_CM,
        MIN_CANVAS_CM,
        PlanValidationError,
        validate_canvas_size,
    )
    from open_garden_planner.services.google_maps_service import (
        BoundingBox,
        bbox_size_m,
        resolve_api_key,
    )
    from open_garden_planner.services.network_fetch import SatelliteRequest

    n, w, s, e = (_degrees(north, "north"), _degrees(west, "west"),
                  _degrees(south, "south"), _degrees(east, "east"))
    if bind_georeference:
        _require_georeference_consent(ctx, replace_georeference)
    if not (s >= -MAX_MERCATOR_LAT and n <= MAX_MERCATOR_LAT):
        raise OperationRefused(
            "invalid_area",
            f"north and south must lie between -{MAX_MERCATOR_LAT} and {MAX_MERCATOR_LAT} "
            "degrees latitude.",
        )
    if not (w >= -180.0 and e <= 180.0):
        raise OperationRefused(
            "invalid_area", "west and east must lie between -180 and 180 degrees longitude."
        )
    if n - s < MIN_AREA_DEGREES or e - w < MIN_AREA_DEGREES:
        raise OperationRefused(
            "invalid_area",
            "north must be north of south and east east of west (an area that crosses the "
            "180th meridian is not supported), each by more than 0.000001 degrees.",
        )
    bbox = BoundingBox(nw_lat=n, nw_lng=w, se_lat=s, se_lng=e)
    width_m, height_m = bbox_size_m(bbox)
    try:
        validate_canvas_size(width_m * 100.0, height_m * 100.0)
    except PlanValidationError:
        raise OperationRefused(
            "invalid_area_size",
            f"The area is about {width_m:.1f} m x {height_m:.1f} m; the canvas is resized "
            f"to it, and each side must be from {MIN_CANVAS_CM / 100:g} m to "
            f"{MAX_CANVAS_CM / 100:g} m. Choose a smaller or larger area.",
        ) from None
    key = resolve_api_key()
    if not key:
        raise OperationRefused(
            "no_key",
            f"No Google Maps API key is set. Ask the user to add one in {SETTINGS_PAGE} "
            "(or OGP_GOOGLE_MAPS_KEY in the .env file).",
        )
    return {
        "request": SatelliteRequest(bbox, key),
        "width_m": width_m,
        "height_m": height_m,
        # The plan the picture is for: phase 3 refuses another one (plan_changed).
        "document_generation": ctx.scene.document_generation,
    }


@operation(
    domain="network", effect="network", gate="write_token",
    undo="not_undoable", reason=PREPARE_REASON,
)
def prepare_address_lookup(
    ctx: OpContext | None, *, address: str, api_key: str = ""
) -> dict[str, Any]:
    """Phase 1 of the Set Georeference address lookup (#1041, ADR-088).

    GUI only, with no MCP tool: it checks the user's consent, validates the address and
    resolves the Google key into a ``repr=False`` request for the dialog's worker. No
    HTTP request runs here; the worker calls ``geocoding_service.geocode_address``. An
    assistant must not be able to send a street address or spend Geocoding quota.
    """
    del ctx
    from open_garden_planner.config.settings import get_settings
    from open_garden_planner.services.geocoding_service import (
        MAX_ADDRESS_CHARS,
        AddressLookupRequest,
    )
    from open_garden_planner.services.google_maps_service import resolve_api_key

    text = _text(address, "address", "blank")
    if len(text) > MAX_ADDRESS_CHARS:
        raise OperationRefused("too_long", "The address is too long.")
    if not get_settings().geocoding_enabled:
        raise OperationRefused("turned_off", "Address lookup is turned off in Preferences.")
    key = api_key.strip() or resolve_api_key()
    if not key:
        raise OperationRefused(
            "no_key",
            f"No Google Maps API key is set. Ask the user to add one in {SETTINGS_PAGE} "
            "(or OGP_GOOGLE_MAPS_KEY in the .env file).",
        )
    return {"request": AddressLookupRequest(address=text, api_key=key)}


def _satellite_georeference(ctx: OpContext, item: Any) -> Any:
    """The georeference command binding a new satellite picture, or None when the plan
    already has exactly that georeference.

    The binding uses the PICTURE's own rectangle, not the item's selectable bounding
    rectangle (Qt pads that by half a pixel per side). The picture is north-up, so its
    centre (lat, lon) is the anchor; the values come from
    ``core.georeference.georeference_from_satellite`` and the command from the one
    builder ``set_georeference`` uses, with ``north_lock``. That function also derives
    the two scales from the picture's bounding box, so the picture's corners keep their
    true lat/lon. A picture without usable bounds is refused before anything changes.
    """
    from PyQt6.QtCore import QRectF

    from open_garden_planner.core.georeference import (
        GeoreferenceError,
        georeference_from_satellite,
    )
    from open_garden_planner.ui.operations.plan import georeference_command

    pm = ctx.project_manager
    try:
        pixmap_rect = QRectF(item.pixmap().rect())
        centre = item.mapToScene(pixmap_rect.center())
        anchor = georeference_from_satellite(
            item.geo_metadata or {}, centre.x(), centre.y(),
            north_angle_deg=pm.north_angle_deg,
            scene_width_cm=pixmap_rect.width() / item.scale_factor,
            scene_height_cm=pixmap_rect.height() / item.scale_factor,
        )
    except GeoreferenceError:
        raise OperationRefused(
            "invalid_image",
            "The fetched satellite picture has no usable bounds; nothing changed.",
        ) from None
    try:
        command = georeference_command(
            ctx,
            origin_lat=anchor.origin_lat,
            origin_lon=anchor.origin_lon,
            origin_x_cm=anchor.origin_x_cm,
            origin_y_cm=anchor.origin_y_cm,
            cm_per_meter_x=anchor.cm_per_meter_x,
            cm_per_meter_y=anchor.cm_per_meter_y,
            rotation_deg=anchor.rotation_deg,
            north_lock=True,
        )
    except OperationRefused:
        raise OperationRefused(
            "invalid_image",
            "The fetched satellite picture has no usable bounds; nothing changed.",
        ) from None
    if command.new_georeference == pm.georeference:
        return None
    return command


@operation(domain="network", effect="plan_write", gate="write_token", timeout_s=30.0)
def apply_satellite_background(
    ctx: OpContext,
    *,
    image: Any,
    document_generation: int | None = None,
    bind_georeference: bool = False,
    replace_georeference: bool = False,
) -> dict[str, Any]:
    """Phase 3 of a satellite import: replace the background and resize the canvas.

    ``image`` is a ``network_fetch.SatelliteImage`` (the fetched picture, PNG-encoded off
    the main thread). Every background image of the plan is removed, the new one is
    added centred, carrying its geo-reference and attribution, and the canvas takes the
    picture's size: ONE ``CompoundCommand`` of #833's own commands (``DeleteItemsCommand``
    for the old images, ``ResizeCanvasCommand``, ``CreateItemCommand`` for the new one),
    so one undo brings the old images and the old canvas size back. The decode of a
    large mosaic can take seconds, hence the longer main-thread wait.

    ``document_generation`` is the scene's ``document_generation`` when the request was
    made (phase 1, or when the GUI's picker opened): a plan opened or started during the
    fetch is refused (``plan_changed``) instead of receiving another plan's picture. The
    picture's real size is checked against the canvas limits too (a stitched mosaic can
    overshoot the requested area), so the plan stays loadable.

    With ``bind_georeference`` the plan's georeference is bound to the picture in the
    SAME compound, from File > Load Satellite Background and from the agent's
    ``load_satellite_background`` alike: the picture's corners keep their WGS84 positions,
    ``rotation_deg`` cancels the plan's north and the binding is locked to that north,
    built by ``plan.georeference_command`` exactly as
    ``set_georeference(..., north_lock=True)`` builds it. One undo then brings back the
    old images, the old canvas size and the previous georeference (#1041, ADR-086). A
    plan that already has a georeference is refused (``georeference_exists``) unless
    ``replace_georeference`` is True: the GUI's answer to its "Update georeference?"
    question, or the agent's explicit argument. Without ``bind_georeference`` the import
    leaves the plan's georeference untouched, which is the tool's pre-#1041 contract.
    """
    from datetime import UTC, datetime

    from PyQt6.QtCore import QCoreApplication

    from open_garden_planner.core.commands import (
        CompoundCommand,
        CreateItemCommand,
        DeleteItemsCommand,
    )
    from open_garden_planner.core.plan_io import (
        MAX_CANVAS_CM,
        MIN_CANVAS_CM,
        PlanValidationError,
        validate_canvas_size,
    )
    from open_garden_planner.core.plan_setup_commands import ResizeCanvasCommand
    from open_garden_planner.services.network_fetch import SatelliteImage
    from open_garden_planner.ui.canvas.items import BackgroundImageItem

    scene = ctx.scene
    if document_generation is not None and document_generation != scene.document_generation:
        raise OperationRefused(
            "plan_changed",
            "Another plan was opened or started while the picture was fetched; nothing "
            "changed. Call load_satellite_background again for the plan open now.",
        )
    # Again here: a georeference may have been set while the picture was fetched.
    if bind_georeference:
        _require_georeference_consent(ctx, replace_georeference)
    if not isinstance(image, SatelliteImage) or not image.png_bytes:
        raise OperationRefused("invalid_image", "image must be a fetched satellite picture.")
    try:
        item = BackgroundImageItem.from_fetch_result(
            image_path=f"google_satellite_z{image.zoom}.png",
            png_bytes=image.png_bytes,
            meters_per_pixel=image.meters_per_pixel,
            bbox_nw=image.nw,
            bbox_se=image.se,
            zoom=image.zoom,
            source=image.source,
            attribution=image.attribution,
            fetched_at=datetime.now(UTC).isoformat(timespec="seconds"),
        )
        rect = item.boundingRect()
        width_cm = rect.width() / item.scale_factor
        height_cm = rect.height() / item.scale_factor
    except Exception:  # the picture is network data (invariant 14)
        raise OperationRefused(
            "invalid_image", "The fetched satellite picture could not be decoded; nothing changed."
        ) from None
    if not (math.isfinite(width_cm) and math.isfinite(height_cm)
            and width_cm > 0 and height_cm > 0):
        raise OperationRefused(
            "invalid_image", "The fetched satellite picture has no usable size; nothing changed."
        )
    try:
        validate_canvas_size(width_cm, height_cm)
    except PlanValidationError:
        raise OperationRefused(
            "invalid_area_size",
            f"The fetched picture covers about {width_cm / 100:.1f} m x {height_cm / 100:.1f} m; "
            f"the canvas is resized to it, and each side must be from {MIN_CANVAS_CM / 100:g} m "
            f"to {MAX_CANVAS_CM / 100:g} m. Nothing changed; choose a smaller area.",
        ) from None
    # Image scene size = local pixels / scale_factor (px per cm). The transform origin is
    # the local centre, so the scene centre after setPos(pos) is pos + half the LOCAL
    # size, whatever the scale.
    item.setPos(width_cm / 2 - rect.width() / 2, height_cm / 2 - rect.height() / 2)
    # Built (and refused) before anything changes, the calibration stop included.
    georeference = _satellite_georeference(ctx, item) if bind_georeference else None
    old_images: list[Any] = [i for i in scene.items() if isinstance(i, BackgroundImageItem)]
    # An image being calibrated is about to go: stop the calibration first, as
    # remove_background_image does.
    if scene.is_calibrating and getattr(scene, "_calibration_image", None) in old_images:
        scene.cancel_calibration()
    parts: list[Any] = []
    if old_images:
        parts.append(DeleteItemsCommand(scene, old_images))
    parts.append(ResizeCanvasCommand(scene, width_cm, height_cm))
    parts.append(
        CreateItemCommand(
            scene,
            item,
            QCoreApplication.translate("Commands", "background image"),
            english_item_type="background image",
        )
    )
    if georeference is not None:
        parts.append(georeference)
    command = CompoundCommand(
        parts,
        description=QCoreApplication.translate("Commands", "Load satellite background"),
        english_description="Load satellite background",
    )
    ctx.command_manager.execute(command)
    pm = ctx.project_manager
    return {
        "georeference_bound": georeference is not None,
        "georeference": None if pm.georeference is None else pm.georeference.to_dict(),
        "action": "load_satellite_background",
        "undo_description": command.english_description,
        "canvas_width_cm": width_cm,
        "canvas_height_cm": height_cm,
        "replaced_images": len(old_images),
        "zoom": image.zoom,
        "tile_grid": list(image.tile_grid),
        "meters_per_pixel": image.meters_per_pixel,
        "source": image.source,
        "attribution": image.attribution,
    }


@operation(
    domain="network", effect="network", gate="write_token",
    undo="not_undoable", reason=PREPARE_REASON,
)
def prepare_location_climate(
    ctx: OpContext, *, latitude: float, longitude: float
) -> dict[str, Any]:
    """Phase 1 of ``lookup_location_climate`` (#1172): validate GPS coordinates."""
    import math

    from open_garden_planner.services.network_fetch import ClimateLookupRequest

    del ctx
    if (
        not isinstance(latitude, (int, float))
        or isinstance(latitude, bool)
        or not math.isfinite(latitude)
        or not (-90.0 <= latitude <= 90.0)
    ):
        raise OperationRefused(
            "invalid_latitude",
            "latitude must be a finite number between -90 and 90 degrees.",
        )
    if (
        not isinstance(longitude, (int, float))
        or isinstance(longitude, bool)
        or not math.isfinite(longitude)
        or not (-180.0 <= longitude <= 180.0)
    ):
        raise OperationRefused(
            "invalid_longitude",
            "longitude must be a finite number between -180 and 180 degrees.",
        )
    return {
        "request": ClimateLookupRequest(latitude=float(latitude), longitude=float(longitude))
    }
