"""Agent API tools: the actions that use the network (#834, ADR-084).

The online plant search and the species it applies, the Permapeople companion data and
the satellite background, plus the offline catalog search the same Search Plant
Database dialog starts with. The calendar's forecast uses its existing background
worker and returns immediately. The other network tools work in three phases: a ``prepare_*``
operation on the main thread (validation and the keys, which stay inside the request
object), the fetch in a worker thread under one deadline (``agent_api/network.py``),
then an apply operation on the main thread that checks the plan again.

Every network tool is a write-token tool, the searches included: a call may send
coordinates or spend API quota (a satellite fetch can be billed), so only a client the user
has allowed to edit may make one (ADR-084 #834 addendum). No result and no error text
contains a key.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio
from pydantic import StrictBool

from open_garden_planner.agent_api import network as _network
from open_garden_planner.core.agent.network_schema import (
    CompanionDataResult,
    ForecastResult,
    LocationClimateResult,
    OnlinePlantSearchResult,
    OnlineSpeciesResult,
    PlantCatalogResult,
    SatelliteBackgroundResult,
)
from open_garden_planner.services import network_fetch

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the network tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="library")
    async def search_plant_catalog(
        text: str, limit: int = 20, region: str | None = None
    ) -> PlantCatalogResult:
        """Search the app's bundled species and the user's custom plants (offline).

        The first step of Plants > Search Plant Database: no network, no key, no
        quota. The text is matched against scientific names, common names and
        aliases. A bundled result is assigned to a plant with set_species by its
        scientific_name; for plants the catalog does not know, search_plants_online
        asks the online databases.

        Each result carries the catalogue record's advisory region metadata: regions
        (empty when the record is unscoped) and region_match (null when the plan has
        no region, otherwise whether the record lists the plan's region).

        The region filter is opt-in and off by default: leave region out (or null)
        and every matching record is returned, exactly as before. When region is
        given, only records scoped to that region are returned, plus every unscoped
        record: a record without regions is never filtered out. The result set is
        the same as the UI's "my region only" filter for that region. The value is
        a known region id such as 'arizona_lower_desert', the same value the plan's
        location carries in its region field (read it with get_garden_location).

        Fails if text is empty, limit is outside 1 to 200, or region is not a known
        region id.

        Args:
            text: What to look for (part of a scientific or common name).
            limit: The most results to return (1 to 200); total reports how many
                matched.
            region: Optional region id to filter by; omit it (null) to keep the
                filter off and return every matching record.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call(
                "search_plant_catalog", text=text, limit=limit, region=region
            )
        )
        return PlantCatalogResult(**result)

    if r.writes_active:

        @r.tool(effect="network", gate="write_token", toolset="garden",
                additive=False, idempotent=False)
        async def weather_forecast(
            refresh: StrictBool = False, expanded: StrictBool | None = None,
        ) -> ForecastResult:
            """Read the planting calendar's weather forecast or operate its two controls.

            With no arguments this reads the held forecast without making a request.
            When ready, returns all table rows (up to 16 days) in Celsius and mm.
            Check fresh and fetched_at before relying on them. Other states return no
            rows. For no_location set the garden location first. For empty or failed
            request a refresh. While loading, poll this tool with no arguments.
            Requires the write token even to poll. No plan change or undo step.

            Args:
                refresh: Start or join the calendar's background fetch and return
                    immediately. May send the garden coordinates to Open-Meteo or
                    use the three-hour disk cache. Fails without a garden location.
                expanded: Show or hide the full table when available, without
                    switching tabs. Omit to keep the current setting. An unchanged
                    setting without a refresh is refused.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("weather_forecast", refresh=refresh, expanded=expanded)
            )
            return ForecastResult(**result)

        @r.tool(effect="network", gate="write_token", toolset="library",
                additive=True, idempotent=False)
        async def search_plants_online(query: str, limit: int = 10) -> OnlinePlantSearchResult:
            """Search the online plant databases the user has keys for (Trefle, Perenual,
            Permapeople). Changes nothing in the plan.

            The request leaves this computer and spends the user's API quota, which is
            why this tool needs the write token. The user's matching custom plants are
            listed first. Then the configured databases are asked in the order trefle,
            perenual, permapeople, and the search STOPS at the first one that finds
            anything: the results are that ONE database's (answered_by), not a merge.
            failed_sources lists databases that failed while another answered.

            Apply a result to a plant with apply_online_species(item_id, source,
            plant_id). Try search_plant_catalog first: it is offline and free.

            Fails if the query is empty, if limit is outside 1 to 50, if no online
            database has a key (the user adds keys in Preferences > Online services;
            no tool can read or set them), if every configured database fails, or if
            the search takes longer than 60 seconds.

            Args:
                query: A common or scientific plant name.
                limit: The most results to return (1 to 50).
            """
            prepared = await anyio.to_thread.run_sync(
                lambda: providers.call("prepare_plant_search", query=query, limit=limit)
            )
            request = prepared["request"]
            found = await _network.fetch_off_main(
                lambda _cancelled: network_fetch.search_plants_online(request),
                timeout_s=_network.PLANT_FETCH_TIMEOUT_S,
                what="The online plant search",
            )
            return OnlinePlantSearchResult(**found)

        @r.tool(effect="network", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def apply_online_species(
            item_id: str,
            source: str,
            plant_id: str,
            apply_database_size: bool = True,
        ) -> OnlineSpeciesResult:
            """Give a plant the species record of an online search result (one undoable
            step).

            The plant's full record is fetched from the online database (a request that
            spends the user's quota), merged with the app's planting calendar, and
            assigned as the Search Plant Database dialog assigns it: the plant's species
            data, its species name and picture, and its footprint, which adopts the
            species' mature spread. If the plant has a manual spacing override that
            disagrees with the database, apply_database_size decides it: true applies
            the database values, false keeps the user's.

            Because the footprint is resized, this fails on a plant with a geometric
            constraint, as resize_object does. It also fails if the object is not a
            plant (TREE, SHRUB, PERENNIAL), is on a locked layer, is a group member, or
            was removed while the record was fetched; if source is not trefle, perenual
            or permapeople (a bundled species is assigned with set_species), or that
            database has no key; if the database has no such record or does not answer
            within 60 seconds; or if the plant already has exactly this record and its
            footprint (re-applying it resets a footprint resized by hand). A
            refused call changes nothing.

            One Ctrl+Z (or the undo tool) undoes the whole assignment.

            Args:
                item_id: The plant's stable UUID (from list_objects or get_object).
                source: The 'source' of a search_plants_online result.
                plant_id: The 'plant_id' of that result.
                apply_database_size: How to settle a conflicting manual spacing
                    override, as described above.
            """
            prepared = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "prepare_online_species",
                    item_id=item_id,
                    source=source,
                    plant_id=plant_id,
                )
            )
            request = prepared["request"]
            detail = await _network.fetch_off_main(
                lambda _cancelled: network_fetch.fetch_species_detail(request),
                timeout_s=_network.PLANT_FETCH_TIMEOUT_S,
                what="Fetching the species record",
            )
            species = detail.to_dict()
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "apply_species_record",
                    item_id=item_id,
                    species=species,
                    apply_database_size=apply_database_size,
                )
            )
            return OnlineSpeciesResult(**result)

        @r.tool(effect="network", gate="write_token", toolset="library",
                additive=False, idempotent=False)
        async def fetch_companion_data(
            species_name: str, force: bool = False
        ) -> CompanionDataResult:
            """Fetch a species' companion plants from Permapeople into the app's companion
            data, as the Companion Planting panel's Fetch and Refresh buttons do.

            A cached answer is used when there is one (from_cache is then true and no
            request is made); force=true fetches again and replaces the cached answer.
            The relationships found join the companion rules the app checks plans with
            (companion warnings, the Companion Planting panel). Permapeople's data is
            CC BY-SA 4.0. A fetch spends the user's Permapeople quota.

            Not an undo step: the data goes into the app-wide companion cache, not into
            the plan.

            Fails if species_name is empty, if Permapeople has no key (the user adds
            the key id and secret in Preferences > Online services; no tool can read or
            set them), if Permapeople has no plant of that name, or if it does not
            answer within 60 seconds.

            Args:
                species_name: The plant's scientific name (a common name works when
                    Permapeople knows it).
                force: True to fetch again even when a cached answer exists.
            """
            prepared = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "prepare_companion_fetch", species_name=species_name, force=force
                )
            )
            request = prepared["request"]
            companions = await _network.fetch_off_main(
                lambda _cancelled: network_fetch.fetch_permapeople_companions(request),
                timeout_s=_network.PLANT_FETCH_TIMEOUT_S,
                what="The Permapeople companion fetch",
            )
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "store_companion_data",
                    species_name=request.species_name,
                    companions=companions,
                    from_cache=request.cached is not None,
                )
            )
            return CompanionDataResult(**result)

        @r.tool(effect="network", gate="write_token", toolset="core",
                additive=False, idempotent=False)
        async def load_satellite_background(
            north: float,
            west: float,
            south: float,
            east: float,
            bind_georeference: StrictBool = False,
            replace_georeference: StrictBool = False,
        ) -> SatelliteBackgroundResult:
            """Load a Google Maps satellite picture of an area as the plan's background
            (one undoable step), as File > Load Satellite Background does.

            It REPLACES every existing background image, and it RESIZES THE CANVAS to
            the picture's true size (objects are not moved; one outside the new canvas
            stays where it is). Each call fetches from Google Maps with the user's key
            and MAY BE BILLED to the user's Google account: a large area is stitched
            from up to nine requests (tile_grid). Ask the user before calling it.

            The area is given in WGS84 degrees: north and south are latitudes (north >
            south), west and east longitudes (east > west; an area across the 180th
            meridian is not supported). Each side of the area must be from 0.5 m to
            1000 m, the canvas limits. The picture keeps its attribution line.

            With bind_georeference=true it ALSO BINDS THE PLAN'S GEOREFERENCE to the
            picture, as the menu does: the picture's corners keep their lat/lon, the
            binding is north-locked, and it joins the import's one undo step. When the
            plan already has a georeference such a call is refused before anything is
            fetched unless replace_georeference is true: ask the user first, as the menu
            does. Without bind_georeference (the default) the plan's georeference is left
            exactly as it was, which is this tool's behavior before #1041.

            Fails if no Google Maps key is set (the user adds one in Preferences >
            Online services; no tool can read or set it), if the area is invalid or of
            the wrong size, if binding is asked for while the plan has a georeference and
            replace_georeference is not true, if the fetch fails or takes longer than 120
            seconds. A refused or failed call changes nothing.

            One Ctrl+Z (or the undo tool) brings back the previous background images
            and the previous canvas size; when bound, the previous georeference too.

            Args:
                north: Latitude of the area's north edge, degrees.
                west: Longitude of its west edge, degrees.
                south: Latitude of its south edge, degrees.
                east: Longitude of its east edge, degrees.
                bind_georeference: True to bind the plan's georeference to the picture
                    (the menu's behavior); false leaves it untouched.
                replace_georeference: With bind_georeference, True to replace the plan's
                    existing georeference with the picture's (the user agreed).
            """
            prepared = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "prepare_satellite_background",
                    north=north,
                    west=west,
                    south=south,
                    east=east,
                    bind_georeference=bind_georeference,
                    replace_georeference=replace_georeference,
                )
            )
            request = prepared["request"]
            image = await _network.fetch_off_main(
                lambda cancelled: network_fetch.fetch_satellite_image(request, cancelled),
                timeout_s=_network.SATELLITE_FETCH_TIMEOUT_S,
                what="The satellite fetch",
            )
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "apply_satellite_background",
                    image=image,
                    document_generation=prepared["document_generation"],
                    bind_georeference=bind_georeference,
                    replace_georeference=replace_georeference,
                )
            )
            return SatelliteBackgroundResult(**result)

        @r.tool(effect="network", gate="write_token", toolset="garden",
                additive=True, idempotent=False)
        async def lookup_location_climate(
            latitude: float,
            longitude: float,
        ) -> LocationClimateResult:
            """Look up frost dates, USDA hardiness zone and time zone for GPS coordinates.

            Queries Open-Meteo ERA5 (or the local climate cache) using the same lookup
            as the Location dialog's 'Lookup from Coordinates' button. Changes nothing
            in the plan; pass the returned values to ``set_garden_location`` to apply them.

            Fails if latitude is outside [-90, 90], longitude is outside [-180, 180],
            or the climate service cannot be reached.

            Args:
                latitude: Latitude in decimal degrees (-90 to 90).
                longitude: Longitude in decimal degrees (-180 to 180).
            """
            prepared = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "prepare_location_climate",
                    latitude=latitude,
                    longitude=longitude,
                )
            )
            request = prepared["request"]
            found = await _network.fetch_off_main(
                lambda _cancelled: network_fetch.fetch_location_climate(request),
                timeout_s=_network.PLANT_FETCH_TIMEOUT_S,
                what="The climate lookup",
            )
            return LocationClimateResult(**found)
