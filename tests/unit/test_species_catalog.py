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
