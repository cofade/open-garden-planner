"""Unit tests for the one plant-region visibility rule (#1250, ADR-091)."""

from __future__ import annotations

import math

import pytest

from open_garden_planner.core.plant_regions import (
    ARIZONA_LOWER_DESERT,
    KNOWN_REGIONS,
    REGION_SOURCES,
    REGIONS,
    badge_regions,
    derive_region,
    is_region_visible,
    normalise_record_regions,
    plan_region,
    region_match,
    region_matches,
    region_of,
    region_source_of,
    region_visible,
)


def test_constants() -> None:
    assert ARIZONA_LOWER_DESERT == "arizona_lower_desert"
    assert KNOWN_REGIONS == (ARIZONA_LOWER_DESERT,)
    assert REGIONS == KNOWN_REGIONS
    assert REGION_SOURCES == ("derived", "user", "unset")


@pytest.mark.parametrize(
    ("lat", "lon"),
    [
        (33.45, -112.07),  # Phoenix
        (32.22, -110.97),  # Tucson
        (32.69, -114.61),  # Yuma
    ],
)
def test_derive_region_inside_the_low_desert(lat: float, lon: float) -> None:
    assert derive_region(lat, lon) == ARIZONA_LOWER_DESERT


@pytest.mark.parametrize(
    ("lat", "lon"),
    [
        (35.20, -111.65),  # Flagstaff
        (34.54, -112.47),  # Prescott
        (40.71, -74.01),  # New York
        (math.nan, -112.0),
        (33.0, math.inf),
        (None, -112.0),
        (True, -112.0),
        ("x", -112.0),
    ],
)
def test_derive_region_outside_or_invalid_is_none(lat: object, lon: object) -> None:
    assert derive_region(lat, lon) is None


def test_plan_region_reads_and_normalises_the_location() -> None:
    assert plan_region(None) == (None, "unset")
    assert plan_region({}) == (None, "unset")
    assert plan_region({"region": ARIZONA_LOWER_DESERT, "region_source": "user"}) == (
        ARIZONA_LOWER_DESERT,
        "user",
    )
    # A hand-edited unknown id is unset, never a second vocabulary.
    assert plan_region({"region": "moon", "region_source": "user"}) == (None, "unset")
    assert region_of({"region": ARIZONA_LOWER_DESERT}) == ARIZONA_LOWER_DESERT
    assert region_source_of({"region": ARIZONA_LOWER_DESERT, "region_source": "derived"}) == "derived"
    assert region_source_of({"region_source": "user"}) == "unset"


def test_record_regions_are_deduplicated_and_tolerant() -> None:
    assert normalise_record_regions(None) == ()
    assert normalise_record_regions("") == ()
    assert normalise_record_regions([ARIZONA_LOWER_DESERT, ARIZONA_LOWER_DESERT, ""]) == (
        ARIZONA_LOWER_DESERT,
    )
    assert normalise_record_regions([" moon "]) == ("moon",)


@pytest.mark.parametrize(
    ("record_regions", "plan", "filter_on", "expected"),
    [
        ((), None, False, True),
        ((), None, True, True),
        (None, None, True, True),
        ((ARIZONA_LOWER_DESERT,), None, False, True),
        ((ARIZONA_LOWER_DESERT,), None, True, False),
        ((ARIZONA_LOWER_DESERT,), ARIZONA_LOWER_DESERT, True, True),
        ((ARIZONA_LOWER_DESERT,), "moon", True, False),
    ],
)
def test_region_visibility_truth_table(
    record_regions: object, plan: str | None, filter_on: bool, expected: bool
) -> None:
    assert is_region_visible(record_regions, plan, filter_on) is expected
    assert region_visible(record_regions, plan, filter_on) is expected


def test_region_matches() -> None:
    assert region_matches((ARIZONA_LOWER_DESERT,), ARIZONA_LOWER_DESERT) is True
    assert region_matches((), ARIZONA_LOWER_DESERT) is False
    assert region_matches((ARIZONA_LOWER_DESERT,), None) is False
    assert region_match((ARIZONA_LOWER_DESERT,), ARIZONA_LOWER_DESERT) is True
    assert region_match((), None) is None


def test_badge_regions() -> None:
    assert badge_regions((), None) == ()
    assert badge_regions((ARIZONA_LOWER_DESERT,), ARIZONA_LOWER_DESERT) == ()
    assert badge_regions((ARIZONA_LOWER_DESERT,), None) == (ARIZONA_LOWER_DESERT,)
    assert badge_regions((ARIZONA_LOWER_DESERT, ARIZONA_LOWER_DESERT), None) == (
        ARIZONA_LOWER_DESERT,
    )
