"""The offline species catalog carries a custom-library entry's own key (#1168).

A legacy or hand-edited custom-library record may lack ``data_source``/``source_id``;
the catalog must still hand the search a custom record stamped with the library key, or
Ctrl+K cannot route it to ``apply_custom_species``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from open_garden_planner.models.plant_data import PlantSpeciesData
from open_garden_planner.services.plant_library import PlantLibrary
from open_garden_planner.services.species_catalog import offline_catalog, search_offline
from tests.library_helpers import make_libraries


@pytest.fixture()
def legacy_plant_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[PlantLibrary, str]:
    libs = make_libraries(tmp_path / "data", monkeypatch)
    plant_id = libs.plants.add_plant(
        PlantSpeciesData(scientific_name="Legacy mint", common_name="Legacy mint",
                         max_spread_cm=80.0)
    )
    stored = libs.plants.get_plant(plant_id)
    assert stored is not None
    # What a legacy file loads as: the library key exists, the record carries no
    # embedded provenance (PlantLibrary._load does not stamp it).
    stored.data_source = ""
    stored.source_id = ""
    return libs.plants, plant_id


def test_a_legacy_entry_is_stamped_with_its_library_key(
    legacy_plant_id: tuple[PlantLibrary, str],
) -> None:
    library, plant_id = legacy_plant_id
    record = offline_catalog(library)[plant_id.lower()]
    assert (record["data_source"], record["source_id"]) == ("custom", plant_id)


def test_the_offline_search_result_carries_the_library_key(
    legacy_plant_id: tuple[PlantLibrary, str],
) -> None:
    library, plant_id = legacy_plant_id
    found = search_offline("Legacy", library=library)
    assert len(found) == 1, [p.common_name for p in found]
    assert (found[0].data_source, found[0].source_id) == ("custom", plant_id)


def test_the_region_filter_is_off_by_default_and_keeps_scoped_records() -> None:
    found = search_offline("Okra")
    assert found, "the bundled scoped record is still found with the filter off"


def test_the_region_filter_keeps_matching_and_unscoped_records() -> None:
    from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT

    matching = search_offline(
        "Okra", plan_region=ARIZONA_LOWER_DESERT, my_region_only=True
    )
    assert matching, "a matching scoped record stays visible"
    assert search_offline(
        "Okra", plan_region="another_region", my_region_only=True
    ) == []
    # A temperate/unscoped record is never filtered out as foreign.
    assert search_offline(
        "Tomato", plan_region="another_region", my_region_only=True
    )


def test_region_filter_off_returns_the_full_list_in_order() -> None:
    from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT
    from open_garden_planner.services.bundled_species_db import lookup_species

    baseline = [p.scientific_name for p in search_offline("")]
    assert baseline
    assert [
        p.scientific_name
        for p in search_offline(
            "", plan_region=ARIZONA_LOWER_DESERT, my_region_only=False
        )
    ] == baseline
    assert [
        p.scientific_name for p in search_offline("", plan_region=None, my_region_only=False)
    ] == baseline
    records = [lookup_species(name) or {} for name in baseline]
    assert any(record.get("regions") for record in records)
    assert any(not record.get("regions") for record in records)


def test_region_filter_on_hides_only_foreign_scoped_records() -> None:
    from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT
    from open_garden_planner.services.bundled_species_db import lookup_species

    baseline = search_offline("")
    unscoped = [
        p.scientific_name
        for p in baseline
        if not (lookup_species(p.scientific_name) or {}).get("regions")
    ]
    assert unscoped and len(unscoped) < len(baseline)
    assert [
        p.scientific_name
        for p in search_offline(
            "", plan_region=ARIZONA_LOWER_DESERT, my_region_only=True
        )
    ] == [p.scientific_name for p in baseline]
    assert [
        p.scientific_name for p in search_offline("", plan_region=None, my_region_only=True)
    ] == unscoped
    assert [
        p.scientific_name
        for p in search_offline("", plan_region="other_region", my_region_only=True)
    ] == unscoped
