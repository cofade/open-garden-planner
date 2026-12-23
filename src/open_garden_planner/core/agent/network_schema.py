"""Result models of the Agent API's network tools (#834, ADR-084).

Their own models, in their own module, so the shared result models in ``schema.py``
(and every other tool's published output schema) stay unchanged. No field of any of
them can hold an API key: the keys never leave the request objects of
``services/network_fetch.py``.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ForecastDay(BaseModel):
    """One day in the planting calendar's forecast table."""

    date: str = Field(description="Local date at the garden, YYYY-MM-DD.")
    max_c: float
    min_c: float
    precipitation_mm: float
    weathercode: int = Field(description="WMO weather interpretation code.")


class ForecastResult(BaseModel):
    """The live weather forecast, independent of the simulated plan date."""

    status: Literal["no_location", "empty", "loading", "failed", "ready"]
    expanded: bool = Field(description="Show the full table when the forecast is available.")
    fresh: bool = Field(description="The returned data was fetched within the last three hours.")
    fetched_at: str | None = Field(description="Original ISO fetch time, including time zone, when ready.")
    days: list[ForecastDay]


class PlantMatch(BaseModel):
    """One plant a search found."""

    source: str = Field(
        description="Where the record comes from: 'trefle', 'perenual' or 'permapeople' (an "
        "online database), 'custom' (the user's custom plants) or 'bundled' (the app's own "
        "species database)."
    )
    plant_id: str = Field(
        description="The record's id in its source; with an online source, pass it and the "
        "source to apply_online_species. Empty for a bundled species (assign that one with "
        "set_species by its scientific name)."
    )
    scientific_name: str = Field(description="The scientific (botanical) name.")
    common_name: str = Field(description="The common name, as the source gives it.")
    family: str = Field(description="The botanical family, or empty.")
    max_height_cm: float | None = Field(description="Mature height in cm, if known.")
    max_spread_cm: float | None = Field(description="Mature spread in cm, if known.")
    regions: list[str] = Field(
        default_factory=list,
        description="The advisory plant region ids the catalogue record is scoped to "
        "(for example 'arizona_lower_desert'); empty when the record is unscoped.",
    )
    region_match: bool | None = Field(
        default=None,
        description="Null when the plan has no region; otherwise true when the record "
        "lists the plan's region and false when it does not. Advisory: it never hides "
        "a result unless the caller passes a region filter.",
    )


class PlantCatalogResult(BaseModel):
    """Result of ``search_plant_catalog``: the offline search."""

    text: str = Field(description="The text searched for.")
    total: int = Field(description="How many plants matched; results holds at most limit.")
    results: list[PlantMatch] = Field(description="The matches, bundled species first.")


class OnlinePlantSearchResult(BaseModel):
    """Result of ``search_plants_online``."""

    query: str = Field(description="The text searched for.")
    answered_by: str | None = Field(
        description="The ONE online database whose results are listed: the search asks the "
        "configured databases in the order trefle, perenual, permapeople and stops at the "
        "first that finds anything. Null when none found anything (results may still hold "
        "the user's custom plants)."
    )
    configured_sources: list[str] = Field(
        description="The online databases that have a key, in the order they are asked."
    )
    failed_sources: list[str] = Field(
        description="Configured databases that failed to answer while another answered."
    )
    results: list[PlantMatch] = Field(
        description="The user's matching custom plants first, then the answering "
        "database's results."
    )


class OnlineSpeciesResult(BaseModel):
    """Result of ``apply_online_species``."""

    action: Literal["apply_online_species"] = Field(description="The mutation performed.")
    item_id: str = Field(description="The plant that got the species.")
    undo_description: str = Field(
        description="What one undo (Ctrl+Z, or the undo tool) reverses: the whole assignment."
    )
    scientific_name: str = Field(description="The species now assigned.")
    common_name: str = Field(description="Its common name, as the source gives it.")
    source: str = Field(description="The database the record came from.")
    x: float = Field(description="The plant's centre x after the change, scene cm.")
    y: float = Field(description="The plant's centre y after the change, scene cm (y north).")


class CompanionEntry(BaseModel):
    """One companion relationship Permapeople lists."""

    plant: str = Field(description="The other plant's name, as Permapeople gives it.")
    type: str = Field(description="'beneficial' or 'antagonistic'.")


class CompanionDataResult(BaseModel):
    """Result of ``fetch_companion_data``."""

    species_name: str = Field(description="The species the data is for.")
    from_cache: bool = Field(
        description="True when the answer came from the local cache and no request was made."
    )
    companion_count: int = Field(description="How many relationships were found.")
    beneficial: int = Field(description="How many of them are beneficial.")
    antagonistic: int = Field(description="How many of them are antagonistic.")
    companions: list[CompanionEntry] = Field(description="The relationships found.")


class SatelliteBackgroundResult(BaseModel):
    """Result of ``load_satellite_background``."""

    action: Literal["load_satellite_background"] = Field(
        description="The mutation performed."
    )
    undo_description: str = Field(
        description="What one undo reverses: the new picture, the removal of the old "
        "background images, the canvas resize and, when one was bound, the georeference, "
        "together."
    )
    canvas_width_cm: float = Field(description="The canvas width now, in cm (the picture's).")
    canvas_height_cm: float = Field(description="The canvas height now, in cm.")
    replaced_images: int = Field(description="How many background images were removed.")
    zoom: int = Field(description="The map zoom level of the picture.")
    tile_grid: list[int] = Field(
        description="[columns, rows] of map requests the picture was stitched from; each "
        "one is a billed request."
    )
    meters_per_pixel: float = Field(description="Ground size of one picture pixel, metres.")
    source: str = Field(description="How the picture was fetched ('google_static_maps').")
    attribution: str = Field(description="The picture's attribution line, kept on the image.")
    georeference_bound: bool = Field(
        description="True when bind_georeference changed the plan's georeference to the "
        "picture's; false when binding was not asked for or already was exactly that one."
    )
    georeference: dict[str, Any] | None = Field(
        description="The plan's georeference after the call (get_georeference's "
        "'georeference'), whether or not this call bound it."
    )


class LocationClimateResult(BaseModel):
    """Result of ``lookup_location_climate`` (#1172)."""

    last_spring_frost: str | None = Field(
        description="Typical last spring frost date (MM-DD), or null for frost-free areas."
    )
    first_fall_frost: str | None = Field(
        description="Typical first fall frost date (MM-DD), or null for frost-free areas."
    )
    hardiness_zone: str | None = Field(
        description="Estimated USDA hardiness zone (e.g. '7b'), or null if unavailable."
    )
    timezone: str | None = Field(
        description="IANA time zone name for the coordinates (e.g. 'Europe/Berlin'), or null."
    )
    source: str = Field(
        description="Where the answer came from ('open_meteo_era5' or 'cached')."
    )
