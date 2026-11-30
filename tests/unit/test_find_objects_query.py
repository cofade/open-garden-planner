"""``find_objects``: the Find & Replace panel's search over a plan snapshot (#832).

The matching rules are ``core/item_search.py``'s, which the panel uses on live items too.
"""

from __future__ import annotations

from typing import Any

import pytest

from open_garden_planner.core import item_search
from open_garden_planner.core.agent import queries

LAYER_A = "11111111-1111-1111-1111-111111111111"
LAYER_B = "22222222-2222-2222-2222-222222222222"


def _obj(item_id: str, name: str, object_type: str, layer: str, species: str | None = None,
         present: bool = True) -> dict[str, Any]:
    record: dict[str, Any] = {
        "item_id": item_id, "type": "circle", "name": name, "object_type": object_type,
        "layer_id": layer, "center_x": 10.0, "center_y": 10.0, "radius": 5.0,
        "present": present,
    }
    if species is not None:
        record["metadata"] = {"plant_species": {"common_name": species}}
    return record


@pytest.fixture
def snapshot() -> dict[str, Any]:
    return {
        "canvas": {"width": 1000.0, "height": 1000.0},
        "layers": [{"id": LAYER_A, "name": "Beds"}, {"id": LAYER_B, "name": "Herbs"}],
        "objects": [
            _obj("a", "Row of Lettuce", "PERENNIAL", LAYER_A, "Lettuce"),
            _obj("b", "Spinach patch", "PERENNIAL", LAYER_B, "Spinach"),
            _obj("c", "North bed", "RAISED_BED", LAYER_A),
            _obj("d", "Old lettuce", "PERENNIAL", LAYER_A, "Lettuce", present=False),
        ],
    }


def _ids(found: list[Any]) -> list[str]:
    return [ref.item_id for ref in found]


def test_each_criterion_alone(snapshot: dict[str, Any]) -> None:
    assert _ids(queries.find_objects(snapshot, name_contains="PATCH")) == ["b"]
    assert _ids(queries.find_objects(snapshot, object_type="RAISED_BED")) == ["c"]
    assert _ids(queries.find_objects(snapshot, object_type="raised_bed")) == ["c"]
    assert _ids(queries.find_objects(snapshot, layer=LAYER_B)) == ["b"]
    assert _ids(queries.find_objects(snapshot, layer="Herbs")) == ["b"]
    assert _ids(queries.find_objects(snapshot, species_contains="lettuce")) == ["a"]


def test_criteria_combine_with_and(snapshot: dict[str, Any]) -> None:
    assert _ids(queries.find_objects(snapshot, object_type="PERENNIAL", layer="Beds")) == ["a"]
    assert queries.find_objects(snapshot, name_contains="bed", species_contains="lettuce") == []


def test_an_object_not_on_the_plan_that_day_is_not_found(snapshot: dict[str, Any]) -> None:
    assert "d" not in _ids(queries.find_objects(snapshot, name_contains="lettuce"))
    assert _ids(queries.find_objects(snapshot, name_contains="lettuce")) == ["a"]


def test_the_result_is_the_list_objects_summary(snapshot: dict[str, Any]) -> None:
    (ref,) = queries.find_objects(snapshot, name_contains="North")
    listed = {r.item_id: r for r in queries.list_objects(snapshot)}  # type: ignore[union-attr]
    assert ref == listed["c"]
    assert ref.layer_name == "Beds"


@pytest.mark.parametrize("empty", [{}, {"name_contains": ""}, {"name_contains": "  ", "layer": ""}])
def test_no_criterion_is_refused(snapshot: dict[str, Any], empty: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="at least one of"):
        queries.find_objects(snapshot, **empty)


def test_nothing_found_is_an_empty_list(snapshot: dict[str, Any]) -> None:
    assert queries.find_objects(snapshot, name_contains="zucchini") == []


def test_the_shared_predicates() -> None:
    assert item_search.name_matches("Tomato Row", "tomato") and item_search.name_matches("x", "")
    assert not item_search.name_matches(None, "a") and item_search.name_matches(None, None)
    assert item_search.type_matches("TREE", "TREE") and not item_search.type_matches("TREE", "tree")
    assert item_search.type_matches("TREE", None)
    assert item_search.species_text({"plant_species": {"common_name": "Basil"}}) == "Basil"
    assert item_search.species_text({"plant_species": "Mint"}) == "Mint"
    assert item_search.species_text(None) == "" and item_search.species_text({}) == ""
    assert item_search.species_matches({"plant_species": "Mint"}, "min")
    assert not item_search.species_matches({}, "min")


def test_an_unknown_object_type_is_refused_with_the_valid_names(snapshot: dict[str, Any]) -> None:
    """Dogfood I: an unknown type returned [] as if nothing matched."""
    with pytest.raises(ValueError, match="RAISED_BED") as refused:
        queries.find_objects(snapshot, object_type="RAISED_BEDS")
    assert "RAISED_BEDS" in str(refused.value)


def test_an_unknown_layer_is_refused_with_the_plans_layers(snapshot: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="Beds") as refused:
        queries.find_objects(snapshot, layer="Shrubs")
    assert "Herbs" in str(refused.value) and LAYER_A in str(refused.value)


def test_a_known_type_or_layer_with_no_match_is_still_an_empty_list(
    snapshot: dict[str, Any],
) -> None:
    assert queries.find_objects(snapshot, object_type="TREE") == []
    assert queries.find_objects(snapshot, layer="Herbs", object_type="RAISED_BED") == []
    assert len(queries.find_objects(snapshot, object_type="raised_bed")) == 1
