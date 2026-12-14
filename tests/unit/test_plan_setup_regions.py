"""Plan-region persistence through the existing location dict (#1250)."""

from __future__ import annotations

import pytest

from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.plan_setup import (
    build_location,
    location_params,
    location_view,
)
from open_garden_planner.core.plant_regions import ARIZONA_LOWER_DESERT


def _phoenix(**overrides: object) -> dict[str, object]:
    return build_location(
        latitude=33.45,
        longitude=-112.07,
        **overrides,
    )


def test_a_phoenix_location_derives_the_low_desert_region() -> None:
    data = _phoenix()
    assert data["region"] == ARIZONA_LOWER_DESERT
    assert data["region_source"] == "derived"


def test_a_location_outside_the_narrow_box_keeps_the_legacy_shape() -> None:
    data = build_location(latitude=52.52, longitude=13.40)
    assert "region" not in data
    assert "region_source" not in data


def test_an_explicit_user_region_is_stored_with_its_source() -> None:
    data = _phoenix(region=ARIZONA_LOWER_DESERT, region_source="user")
    assert data["region"] == ARIZONA_LOWER_DESERT
    assert data["region_source"] == "user"


def test_an_explicit_unset_region_is_not_derived_again() -> None:
    data = _phoenix(region_source="unset")
    assert "region" not in data
    assert data["region_source"] == "unset"


def test_an_unknown_region_is_refused() -> None:
    with pytest.raises(OperationRefused, match="region"):
        _phoenix(region="moon", region_source="user")


def test_the_location_view_and_params_round_trip_the_region() -> None:
    data = _phoenix(region=ARIZONA_LOWER_DESERT, region_source="user")
    view = location_view(data)
    assert view is not None
    assert view["region"] == ARIZONA_LOWER_DESERT
    assert view["region_source"] == "user"
    params = location_params(data)
    assert params["region"] == ARIZONA_LOWER_DESERT
    assert params["region_source"] == "user"


def test_a_legacy_location_view_does_not_gain_region_keys() -> None:
    data = build_location(latitude=52.52, longitude=13.40)
    view = location_view(data)
    assert view is not None
    assert "region" not in view
    assert "region_source" not in view
