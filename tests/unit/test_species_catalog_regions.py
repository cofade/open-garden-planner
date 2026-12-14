"""Region filtering in the offline species catalogue (#1250, ADR-091)."""

from __future__ import annotations

import pytest

from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT
from open_garden_planner.services import species_catalog


def _records() -> dict[str, dict[str, object]]:
    return {
        "scoped": {
            "scientific_name": "Scoped plant",
            "common_name": "Scoped plant",
            "regions": [ARIZONA_LOWER_DESERT],
        },
        "unscoped": {
            "scientific_name": "Unscoped plant",
            "common_name": "Unscoped plant",
        },
    }


@pytest.fixture(autouse=True)
def _catalogue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        species_catalog, "offline_catalog", lambda *_args, **_kwargs: _records()
    )


def _names(plants: list) -> list[str]:
    return [plant.scientific_name for plant in plants]


def test_filter_off_keeps_every_record_unchanged() -> None:
    assert _names(species_catalog.search_offline()) == ["Scoped plant", "Unscoped plant"]
    assert _names(
        species_catalog.search_offline(
            plan_region=ARIZONA_LOWER_DESERT, my_region_only=False
        )
    ) == ["Scoped plant", "Unscoped plant"]


def test_filter_on_without_a_plan_region_keeps_only_unscoped() -> None:
    assert _names(
        species_catalog.search_offline(plan_region=None, my_region_only=True)
    ) == ["Unscoped plant"]


def test_filter_on_matching_region_keeps_scoped_and_unscoped() -> None:
    assert _names(
        species_catalog.search_offline(
            plan_region=ARIZONA_LOWER_DESERT, my_region_only=True
        )
    ) == ["Scoped plant", "Unscoped plant"]


def test_filter_on_non_matching_region_hides_scoped() -> None:
    assert _names(
        species_catalog.search_offline(plan_region="other_region", my_region_only=True)
    ) == ["Unscoped plant"]


def test_region_filter_runs_before_the_result_limit() -> None:
    filtered = species_catalog.search_offline(
        plan_region=None, my_region_only=True, limit=1
    )
    assert _names(filtered) == ["Unscoped plant"]
