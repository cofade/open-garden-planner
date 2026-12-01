"""Perenual Plant API client implementation."""

import logging
from typing import Any

import requests

from open_garden_planner.models.plant_data import (
    GrowthRate,
    PlantCycle,
    PlantSpeciesData,
    SunRequirement,
    WaterNeeds,
)

from .base import (
    PlantAPIClient,
    PlantAPIError,
    PlantDetailUnavailableError,
    redact_secrets,
)

logger = logging.getLogger(__name__)


class PerenualClient(PlantAPIClient):
    """Client for the Perenual Plant API.

    API Documentation: https://perenual.com/docs/api
    Free tier: access to 10,000+ plant species. The docs advertise
    10,000 requests/day, but the `/species/details/{id}` endpoint's own
    `X-RateLimit-Limit` header measured 100/day live (#297 round 5) --
    unclear whether that's a lower per-endpoint bucket or the docs are
    stale; not re-verified for other endpoints.
    """

    BASE_URL = "https://perenual.com/api"
    API_KEY_ENV_VAR = "PERENUAL_API_KEY"

    def __init__(self, api_key: str | None = None) -> None:
        """Initialize the Perenual client.

        Args:
            api_key: Optional API key. If not provided, will look for
                    PERENUAL_API_KEY environment variable.
        """
        import os

        self._api_key = api_key or os.environ.get(self.API_KEY_ENV_VAR, "")
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": "OpenGardenPlanner/1.0"})

    @property
    def name(self) -> str:
        """Name of the API service.

        Returns:
            Service name
        """
        return "Perenual"

    def search(self, query: str, limit: int = 10) -> list[PlantSpeciesData]:
        """Search for plants by common or scientific name.

        Args:
            query: Search term (plant name or partial name)
            limit: Maximum number of results to return

        Returns:
            List of matching plant species data

        Raises:
            PlantAPIError: If the API request fails
        """
        if not self._api_key:
            raise PlantAPIError(f"{self.name} API key not configured")

        try:
            response = self._session.get(
                f"{self.BASE_URL}/species-list",
                params={"key": self._api_key, "q": query, "page": 1},
                timeout=10,
            )
            response.raise_for_status()
            data = response.json()

            results: list[PlantSpeciesData] = []
            for item in data.get("data", [])[:limit]:
                try:
                    plant_data = self._parse_species(item)
                    results.append(plant_data)
                except Exception as e:
                    logger.warning(f"Failed to parse Perenual plant data: {e}")
                    continue

            return results

        except requests.RequestException as e:
            # The URL in the error text carries the credential: redact it, and do
            # not chain the original (a logged traceback would print it, #834).
            raise PlantAPIError(
                f"{self.name} API request failed: {redact_secrets(str(e), self._api_key)}"
            ) from None

    def get_by_id(self, plant_id: str) -> PlantSpeciesData:
        """Get detailed plant data by Perenual ID.

        Args:
            plant_id: Unique identifier in Perenual's database

        Returns:
            Complete plant species data

        Raises:
            PlantAPIError: If the API request fails or plant not found
        """
        if not self._api_key:
            raise PlantAPIError(f"{self.name} API key not configured")

        try:
            response = self._session.get(
                f"{self.BASE_URL}/species/details/{plant_id}",
                params={"key": self._api_key},
                timeout=10,
            )
            # Perenual's free tier gates some species' detail endpoint behind
            # a paid plan and signals it with a 429 -- live-confirmed (#297
            # round 4): the response body reads "Please Upgrade Plan" and
            # `X-RateLimit-Remaining` stays well above 0, so this specific
            # case is NOT quota exhaustion. Deliberately NOT branching on the
            # remaining-quota header to tell the two apart (round 5
            # discussion): a genuine quota exhaustion is also a 429 the user
            # can't act on, and showing an alarming "Limited Plant Data"
            # warning wouldn't help them either way -- every 429 here means
            # "no richer data available right now", handled identically. A
            # plain `raise_for_status()` would turn this into that alarming
            # warning on every single confirm for a large, entirely ordinary
            # slice of Perenual's free-tier catalog -- distinguish it instead
            # so callers can treat it as "no richer data exists", not a
            # failure.
            if response.status_code == 429:
                raise PlantDetailUnavailableError(
                    f"{self.name} species detail unavailable (HTTP 429, id={plant_id})"
                )
            response.raise_for_status()
            data = response.json()

            return self._parse_species(data)

        except requests.RequestException as e:
            # The URL in the error text carries the credential: redact it, and do
            # not chain the original (a logged traceback would print it, #834).
            raise PlantAPIError(
                f"{self.name} API request failed: {redact_secrets(str(e), self._api_key)}"
            ) from None

    def is_available(self) -> bool:
        """Check if the Perenual API is currently available.

        Returns:
            True if service can be reached, False otherwise
        """
        if not self._api_key:
            return False

        try:
            response = self._session.get(
                f"{self.BASE_URL}/species-list",
                params={"key": self._api_key, "page": 1},
                timeout=5,
            )
            return response.status_code == 200
        except requests.RequestException:
            return False

    def is_configured(self) -> bool:
        """True when an API key is present. See `PlantAPIClient.is_configured()`."""
        return bool(self._api_key)

    def _parse_species(self, data: dict[str, Any]) -> PlantSpeciesData:
        """Parse Perenual API response into PlantSpeciesData.

        Args:
            data: Raw API response data

        Returns:
            Parsed plant species data
        """
        # Extract basic info. Every lookup below is deliberately written as
        # `data.get(key) or default` -- the plain default-arg form only
        # applies when the key is ABSENT, not when it's present with a JSON
        # null (common in Perenual's public dataset for sparse records); the
        # latter used to reach a bare .lower()/.join() and crash the whole
        # record, silently dropping it from search results (#296).
        raw_scientific_name = data.get("scientific_name")
        if isinstance(raw_scientific_name, list):
            scientific_name = raw_scientific_name[0] if raw_scientific_name else "Unknown"
        else:
            scientific_name = raw_scientific_name or "Unknown"
        common_name = data.get("common_name") or "Unknown"

        # Parse cycle (annual, perennial, etc.)
        cycle_str = (data.get("cycle") or "").lower()
        cycle = PlantCycle.UNKNOWN
        if "annual" in cycle_str:
            cycle = PlantCycle.ANNUAL
        elif "biennial" in cycle_str:
            cycle = PlantCycle.BIENNIAL
        elif "perennial" in cycle_str:
            cycle = PlantCycle.PERENNIAL

        # Parse sun requirements. `sunlight` is normally a list, but a
        # premium-gated record returns a bare upsell string instead (#296) --
        # without the isinstance guard, " ".join(str) iterates it character by
        # character instead of raising, silently producing garbage.
        sunlight_raw = data.get("sunlight")
        sun_req = SunRequirement.UNKNOWN
        if isinstance(sunlight_raw, list) and sunlight_raw:
            sunlight_str = " ".join(sunlight_raw).lower()
            if "full sun" in sunlight_str or "full_sun" in sunlight_str:
                sun_req = SunRequirement.FULL_SUN
            elif "part shade" in sunlight_str or "partial" in sunlight_str:
                sun_req = SunRequirement.PARTIAL_SHADE

        # Parse watering needs
        watering = (data.get("watering") or "").lower()
        water_needs = WaterNeeds.UNKNOWN
        if "minimum" in watering or "low" in watering:
            water_needs = WaterNeeds.LOW
        elif "average" in watering or "moderate" in watering:
            water_needs = WaterNeeds.MEDIUM
        elif "frequent" in watering or "high" in watering:
            water_needs = WaterNeeds.HIGH

        # Extract images
        default_image = data.get("default_image", {})
        image_url = ""
        thumbnail_url = ""
        if isinstance(default_image, dict):
            image_url = default_image.get("original_url") or ""
            thumbnail_url = default_image.get("thumbnail") or ""

        # Size information would be extracted here
        # Perenual doesn't provide structured dimensions in free tier
        # Would need detailed endpoint or premium tier for accurate measurements

        return PlantSpeciesData(
            scientific_name=scientific_name,
            common_name=common_name,
            family="",  # Not in basic response
            genus="",  # Not in basic response
            cycle=cycle,
            growth_rate=GrowthRate.UNKNOWN,  # Not available in free tier
            sun_requirement=sun_req,
            water_needs=water_needs,
            image_url=image_url,
            thumbnail_url=thumbnail_url,
            data_source="perenual",
            source_id=str(data.get("id") or ""),
            description=data.get("description") or "",
            flowering=data.get("flowering_season") is not None,
            raw_data=data,
        )
