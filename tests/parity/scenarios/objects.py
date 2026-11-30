"""Parity scenarios: objects (``agent_api/tools/objects.py``)."""

from __future__ import annotations

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario
from tests.parity.scenarios._common import bed, plant, rectangle

UNKNOWN = "00000000-0000-0000-0000-000000000000"
NO_OBJECT = "No object with id"


def _rect(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)


def _bed_with_plant(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    plant(h, bag)


def _two_overlapping(h: Harness, bag: Bag) -> None:
    rectangle(h, bag, "below", x=300.0, y=300.0)
    rectangle(h, bag, "above", x=320.0, y=320.0)


def _ids(result: Result) -> set[str]:
    value = result.value()
    rows = value if isinstance(value, list) else value.get("objects", [])
    return {row.get("item_id") or row.get("id") for row in rows}


def _check_lists_both(h: Harness, bag: Bag, result: Result) -> None:
    assert {bag["bed"], bag["plant"]} <= _ids(result)


def _check_plant_listed(h: Harness, bag: Bag, result: Result) -> None:
    assert bag["plant"] in _ids(result)


def _check_got(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["item_id"] == bag["plant"]


def _check_nearest(h: Harness, bag: Bag, result: Result) -> None:
    assert bag["plant"] in _ids(result)


def _check_distance(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value() is not None


def _check_created(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["action"] == "create"


SCENARIOS: dict[str, Scenario] = {
    "list_objects": Scenario(call={}, setup=_bed_with_plant, check=_check_lists_both),
    "get_object": Scenario(
        setup=_bed_with_plant,
        call=lambda bag: {"item_id": bag["plant"]},
        check=_check_got,
    ),
    "objects_in_region": Scenario(
        setup=_bed_with_plant,
        call={"x": 300.0, "y": 300.0, "width": 400.0, "height": 400.0},
        check=_check_lists_both,
    ),
    "objects_in": Scenario(
        setup=_bed_with_plant,
        call=lambda bag: {"parent_id": bag["bed"]},
        check=_check_plant_listed,
    ),
    "plants_in_bed": Scenario(
        setup=_bed_with_plant,
        call=lambda bag: {"bed_id": bag["bed"]},
        check=_check_plant_listed,
    ),
    "nearest_objects": Scenario(
        setup=_bed_with_plant, call={"x": 500.0, "y": 500.0, "k": 2}, check=_check_nearest
    ),
    "measure_distance": Scenario(
        setup=_two_overlapping,
        call=lambda bag: {"id_a": bag["below"], "id_b": bag["above"]},
        check=_check_distance,
    ),
    "create_object": Scenario(
        call={"object_type": "TREE", "x": 800.0, "y": 600.0, "radius": 45.0},
        check=_check_created,
        refusals=(Refusal({"object_type": "NO_SUCH_TYPE", "x": 1.0, "y": 1.0}, "NO_SUCH_TYPE"),),
    ),
    "move_object": Scenario(
        setup=_rect,
        call=lambda bag: {"item_id": bag["rect"], "dx": 50.0, "dy": -20.0},
        refusals=(Refusal({"item_id": UNKNOWN, "dx": 1.0, "dy": 1.0}, NO_OBJECT),),
    ),
    "set_object_position": Scenario(
        setup=_rect,
        call=lambda bag: {"item_id": bag["rect"], "x": 700.0, "y": 400.0},
        refusals=(Refusal({"item_id": UNKNOWN, "x": 1.0, "y": 1.0}, NO_OBJECT),),
    ),
    "delete_object": Scenario(
        setup=_bed_with_plant,
        call=lambda bag: {"item_id": bag["bed"]},
        refusals=(Refusal({"item_id": UNKNOWN}, NO_OBJECT),),
    ),
    "arrange_object": Scenario(
        setup=_two_overlapping,
        call=lambda bag: {"item_id": bag["below"], "action": "bring_to_front"},
        refusals=(
            Refusal(lambda bag: {"item_id": bag["below"], "action": "sideways"}, "sideways"),
            Refusal({"item_id": UNKNOWN, "action": "bring_to_front"}, NO_OBJECT),
        ),
    ),
}
