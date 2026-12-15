"""Plan-region persistence and validation in the location dict (#1250, ADR-091)."""

from __future__ import annotations

from typing import Any

import pytest

from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.plan_setup import (
    build_location,
    location_params,
    location_view,
)
from open_garden_planner.core.plant_regions import (
    ARIZONA_LOWER_DESERT,
    REGION_KEY,
    REGION_SOURCE_KEY,
    normalise_region_source,
    plan_region,
)
from open_garden_planner.core.project import FILE_VERSION, ProjectManager
from open_garden_planner.models.plant_data import PlantSpeciesData
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene

BERLIN = {
    "latitude": 52.52,
    "longitude": 13.405,
    "elevation_m": 34.0,
    "last_spring_frost": "05-10",
    "first_fall_frost": "10-15",
    "hardiness_zone": "7b",
    "timezone": "Europe/Berlin",
}
BERLIN_LOCATION = {
    "latitude": 52.52,
    "longitude": 13.405,
    "elevation_m": 34.0,
    "frost_dates": {
        "last_spring_frost": "05-10",
        "first_fall_frost": "10-15",
        "hardiness_zone": "7b",
    },
    "timezone": "Europe/Berlin",
}
PHOENIX = {"latitude": 33.4484, "longitude": -112.074}


def _refused(code: str, **kwargs: Any) -> OperationRefused:
    with pytest.raises(OperationRefused) as caught:
        build_location(**kwargs)
    assert caught.value.code == code, caught.value.message
    return caught.value


# --------------------------------------------------------------------------- validation


@pytest.mark.parametrize(
    ("code", "kwargs"),
    [
        ("unknown_region", {"region": "moon"}),
        ("unknown_region", {"region": "moon", "region_source": "unset"}),
        ("unknown_region", {"region": 3}),
        ("unknown_region", {"region": "  ", "region_source": "user"}),
        ("unknown_region", {"region_source": "user"}),
        ("invalid_region_source", {"region_source": "guessed"}),
        ("invalid_region_source", {"region": ARIZONA_LOWER_DESERT, "region_source": "usda"}),
        ("invalid_region_source", {"region_source": 1}),
        ("invalid_region_source", {"region": ARIZONA_LOWER_DESERT, "region_source": "USER"}),
    ],
)
def test_build_location_validates_region_and_source(
    code: str, kwargs: dict[str, Any]
) -> None:
    _refused(code, **PHOENIX, **kwargs)


def test_all_three_region_sources_are_accepted() -> None:
    derived = build_location(
        **PHOENIX, region=ARIZONA_LOWER_DESERT, region_source="derived"
    )
    assert (derived[REGION_KEY], derived[REGION_SOURCE_KEY]) == (
        ARIZONA_LOWER_DESERT,
        "derived",
    )
    user = build_location(**PHOENIX, region=ARIZONA_LOWER_DESERT, region_source="user")
    assert (user[REGION_KEY], user[REGION_SOURCE_KEY]) == (ARIZONA_LOWER_DESERT, "user")
    unset = build_location(**PHOENIX, region_source="unset")
    assert REGION_KEY not in unset and unset[REGION_SOURCE_KEY] == "unset"
    # An explicit region with no source is a user choice; omitted args derive.
    implicit_user = build_location(**PHOENIX, region=ARIZONA_LOWER_DESERT)
    assert (implicit_user[REGION_KEY], implicit_user[REGION_SOURCE_KEY]) == (
        ARIZONA_LOWER_DESERT,
        "user",
    )
    derived_default = build_location(**PHOENIX)
    assert plan_region(derived_default) == (ARIZONA_LOWER_DESERT, "derived")


def test_normalise_region_source_is_tolerant_on_read() -> None:
    assert normalise_region_source(None) == "unset"
    assert normalise_region_source("") == "unset"
    assert normalise_region_source("derived") == "derived"
    assert normalise_region_source(" User ") == "user"
    assert normalise_region_source("guessed") == "unset"


# --------------------------------------------------------------------------- legacy shape


def test_a_location_without_a_region_keeps_the_exact_old_shape() -> None:
    data = build_location(**BERLIN)
    assert data == BERLIN_LOCATION
    assert REGION_KEY not in data and REGION_SOURCE_KEY not in data
    view = location_view(data)
    assert view == BERLIN
    assert REGION_KEY not in view and REGION_SOURCE_KEY not in view


def test_no_region_is_guessed_from_a_hardiness_zone() -> None:
    # Flagstaff and Berlin are outside the narrow low-desert polygon; even a warm
    # hardiness-zone label they should not normally have must not create a region.
    flagstaff = build_location(
        latitude=35.1983,
        longitude=-111.6513,
        hardiness_zone="9b",
    )
    assert REGION_KEY not in flagstaff and REGION_SOURCE_KEY not in flagstaff
    berlin = build_location(**{**BERLIN, "hardiness_zone": "9b"})
    assert REGION_KEY not in berlin and REGION_SOURCE_KEY not in berlin


def test_location_params_and_view_carry_the_region_keys() -> None:
    data = build_location(
        **PHOENIX, region=ARIZONA_LOWER_DESERT, region_source="user"
    )
    view = location_view(data)
    assert view is not None
    assert (view[REGION_KEY], view[REGION_SOURCE_KEY]) == (
        ARIZONA_LOWER_DESERT,
        "user",
    )
    params = location_params(data)
    assert (params[REGION_KEY], params[REGION_SOURCE_KEY]) == (
        ARIZONA_LOWER_DESERT,
        "user",
    )


def test_explicit_unset_location_view_and_params_keep_the_unset_source() -> None:
    data = build_location(**PHOENIX, region_source="unset")
    view = location_view(data)
    assert view is not None
    assert view[REGION_KEY] is None and view[REGION_SOURCE_KEY] == "unset"
    params = location_params(data)
    assert params[REGION_KEY] is None and params[REGION_SOURCE_KEY] == "unset"


# --------------------------------------------------------------------------- save / reopen


def test_region_override_survives_save_and_reopen(qtbot: Any, tmp_path: Any) -> None:
    assert FILE_VERSION == "1.4", "plan region is additive; no file-format bump"
    scene = CanvasScene()
    pm = ProjectManager()
    stored = build_location(
        **PHOENIX, region=ARIZONA_LOWER_DESERT, region_source="user"
    )
    pm.set_location(stored)
    target = tmp_path / "region.ogp"
    pm.save(scene, target)

    reopened_scene = CanvasScene()
    reopened = ProjectManager()
    reopened.load(reopened_scene, target)
    assert reopened.location == stored
    assert reopened.location[REGION_KEY] == ARIZONA_LOWER_DESERT
    assert reopened.location[REGION_SOURCE_KEY] == "user"
    assert location_view(reopened.location) == {
        **location_view(stored),
        REGION_KEY: ARIZONA_LOWER_DESERT,
        REGION_SOURCE_KEY: "user",
    }


def test_explicit_unset_survives_save_and_reopen(qtbot: Any, tmp_path: Any) -> None:
    scene = CanvasScene()
    pm = ProjectManager()
    stored = build_location(**PHOENIX, region_source="unset")
    pm.set_location(stored)
    target = tmp_path / "unset.ogp"
    pm.save(scene, target)

    reopened = ProjectManager()
    reopened.load(CanvasScene(), target)
    assert reopened.location == stored
    assert plan_region(reopened.location) == (None, "unset")


# --------------------------------------------------------------------------- snapshot


def test_plant_species_snapshot_does_not_gain_regions() -> None:
    species = PlantSpeciesData("Lactuca sativa", "Lettuce")
    assert not hasattr(species, "regions")
    assert "regions" not in species.to_dict()
    record = species.to_dict()
    record["regions"] = [ARIZONA_LOWER_DESERT]
    revived = PlantSpeciesData.from_dict(record)
    assert not hasattr(revived, "regions")
    assert "regions" not in revived.to_dict()
