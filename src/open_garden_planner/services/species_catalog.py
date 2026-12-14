"""Complete offline catalog shared by search, filters and guild authoring."""

from typing import Any

from open_garden_planner.models.plant_data import PlantSpeciesData, species_key
from open_garden_planner.services import plant_library
from open_garden_planner.services.bundled_species_db import get_species_db
from open_garden_planner.services.permaculture import matches_traits


def offline_catalog(
    library: plant_library.PlantLibrary | None = None,
) -> dict[str, dict[str, Any]]:
    """Return bundled and custom snapshots, keyed by each record's canonical identity.

    ``library`` is the custom plants to merge in; the app-wide library when omitted. An
    operation passes the one its context holds, so a test can inject a temporary one.

    A custom-library entry ALWAYS carries its library key: ``data_source="custom"`` and
    ``source_id=<key>`` are stamped here even when the stored record is a legacy one
    without embedded provenance (``PlantLibrary._load`` accepts those). Without that, a
    search result looked bundled and Ctrl+K applied it through the generic assignment
    path instead of ``apply_custom_species`` (#1168)."""
    records = dict(get_species_db())
    for plant_id, species in (library or plant_library.get_plant_library()).get_all_plants():
        record = species.to_dict()
        record["data_source"] = "custom"
        record["source_id"] = plant_id
        records[species_key(record)] = record
    return records


def search_offline(text: str = "", *, layers: set[str] | None = None,
                   functions: set[str] | None = None, limit: int | None = None,
                   plan_region: str | None = None, my_region_only: bool = False,
                   library: plant_library.PlantLibrary | None = None) -> list[PlantSpeciesData]:
    """Filter the entire catalog before imposing a presentation limit.

    ``library`` is the custom plants to search (``offline_catalog``'s); the app-wide
    library when omitted. ``plan_region`` and ``my_region_only`` apply the same one
    visibility rule as the gallery and the Agent API (#1250, ADR-091)."""
    from open_garden_planner.core.plant_regions import is_region_visible

    records: list[PlantSpeciesData] = []
    for record in offline_catalog(library).values():
        if not is_region_visible(
            record.get("regions"), plan_region, my_region_only
        ):
            continue
        if matches_traits(record, text, layers=layers, functions=functions):
            records.append(PlantSpeciesData.from_dict(record))
    return records if limit is None else records[:limit]
