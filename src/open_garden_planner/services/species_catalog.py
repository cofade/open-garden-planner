"""Complete offline catalog shared by search, filters and guild authoring."""

from typing import Any

from open_garden_planner.models.plant_data import PlantSpeciesData, species_key
from open_garden_planner.services import plant_library
from open_garden_planner.services.bundled_species_db import get_species_db
from open_garden_planner.services.permaculture import matches_traits


def offline_catalog(
    library: plant_library.PlantLibrary | None = None,
) -> dict[str, dict[str, Any]]:
    """Return bundled and custom snapshots; custom keys remain provider identities.

    ``library`` is the custom plants to merge in; the app-wide library when omitted. An
    operation passes the one its context holds, so a test can inject a temporary one."""
    records = dict(get_species_db())
    for _, species in (library or plant_library.get_plant_library()).get_all_plants():
        records[species_key(species.to_dict())] = species.to_dict()
    return records


def search_offline(text: str = "", *, layers: set[str] | None = None,
                   functions: set[str] | None = None, limit: int | None = None,
                   library: plant_library.PlantLibrary | None = None) -> list[PlantSpeciesData]:
    """Filter the entire catalog before imposing a presentation limit.

    ``library`` is the custom plants to search (``offline_catalog``'s); the app-wide
    library when omitted."""
    records = [PlantSpeciesData.from_dict(r) for r in offline_catalog(library).values()
               if matches_traits(r, text, layers=layers, functions=functions)]
    return records if limit is None else records[:limit]
