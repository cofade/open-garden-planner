"""Parity scenarios: objects (``agent_api/tools/objects.py``)."""

from __future__ import annotations

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import bed, constrained_pair, make, plant, polygon, rectangle

UNKNOWN = "00000000-0000-0000-0000-000000000000"
NO_OBJECT = f"No object with id {UNKNOWN}"


def _rect(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)


def _bed_with_plant(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    plant(h, bag)


def _house(h: Harness, bag: Bag) -> None:
    make(h, bag, "house", object_type="HOUSE", x=1500.0, y=1500.0, width=800.0, height=600.0)


def _shapes(h: Harness, bag: Bag) -> None:
    polygon(h, bag)
    plant(h, bag, x=2000.0, y=2000.0)


def _three_overlapping(h: Harness, bag: Bag) -> None:
    rectangle(h, bag, "below", x=300.0, y=300.0)
    rectangle(h, bag, "middle", x=310.0, y=310.0)
    rectangle(h, bag, "above", x=320.0, y=320.0)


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
        variants=(
            Variant({"object_type": "HOUSE", "x": 900.0, "y": 900.0, "width": 800.0,
                     "height": 600.0}),
            Variant({"object_type": "RAISED_BED", "x": 400.0, "y": 400.0, "width": 300.0,
                     "height": 120.0}),
            Variant({"object_type": "PATH", "points": [[0.0, 0.0], [300.0, 200.0]]}),
            Variant({"object_type": "GENERIC_CALLOUT", "x": 200.0, "y": 200.0, "text": "Look"}),
            Variant({"object_type": "PERENNIAL", "x": 500.0, "y": 500.0, "radius": 20.0,
                     "species": "Basil"}, setup=_bed_with_plant),
        ),
        refusals=(
            Refusal({"object_type": "NO_SUCH_TYPE", "x": 1.0, "y": 1.0},
                    "create_object cannot create 'NO_SUCH_TYPE' — it is not a known creatable",
                    redo=True),
        ),
    ),
    "move_object": Scenario(
        setup=_rect,
        call=lambda bag: {"item_id": bag["rect"], "dx": 50.0, "dy": -20.0},
        variants=(
            Variant(lambda bag: {"item_id": bag["bed"], "dx": 100.0, "dy": 40.0},
                    setup=_bed_with_plant),
            Variant(lambda bag: {"item_id": bag["plant"], "dx": 700.0, "dy": 0.0},
                    setup=_bed_with_plant),
            Variant(lambda bag: {"item_id": bag["house"], "dx": 100.0, "dy": 0.0}, setup=_house),
        ),
        refusals=(
            Refusal({"item_id": UNKNOWN, "dx": 1.0, "dy": 1.0}, NO_OBJECT),
            Refusal(lambda bag: {"item_id": bag["a"], "dx": 10.0, "dy": 0.0},
                    "move_object does not support constrained objects",
                    setup=constrained_pair),
        ),
    ),
    "set_object_position": Scenario(
        setup=_rect,
        call=lambda bag: {"item_id": bag["rect"], "x": 700.0, "y": 400.0},
        variants=(
            Variant(lambda bag: {"item_id": bag["bed"], "x": 900.0, "y": 900.0},
                    setup=_bed_with_plant),
        ),
        refusals=(Refusal({"item_id": UNKNOWN, "x": 1.0, "y": 1.0}, NO_OBJECT),),
    ),
    "delete_object": Scenario(
        setup=_bed_with_plant,
        call=lambda bag: {"item_id": bag["bed"]},
        variants=(
            Variant(lambda bag: {"item_id": bag["plant"]}, setup=_bed_with_plant),
            Variant(lambda bag: {"item_id": bag["house"]}, setup=_house),
            Variant(lambda bag: {"item_id": bag["poly"]}, setup=_shapes),
            # #813's owner decision: the delete and its constraints are ONE undo step.
            Variant(lambda bag: {"item_id": bag["a"]}, setup=constrained_pair),
        ),
        refusals=(Refusal({"item_id": UNKNOWN}, NO_OBJECT),),
    ),
    "arrange_object": Scenario(
        setup=_two_overlapping,
        call=lambda bag: {"item_id": bag["below"], "action": "bring_to_front"},
        variants=(
            Variant(lambda bag: {"item_id": bag["above"], "action": "send_to_back"},
                    setup=_three_overlapping),
            Variant(lambda bag: {"item_id": bag["middle"], "action": "bring_forward"},
                    setup=_three_overlapping),
            Variant(lambda bag: {"item_id": bag["middle"], "action": "send_backward"},
                    setup=_three_overlapping),
        ),
        refusals=(
            # The tool's schema refuses it (action is a Literal), before any operation runs.
            Refusal(lambda bag: {"item_id": bag["below"], "action": "sideways"},
                    "Input should be 'bring_to_front', 'bring_forward', 'send_backward' or "
                    "'send_to_back'"),
            Refusal({"item_id": UNKNOWN, "action": "bring_to_front"}, NO_OBJECT),
        ),
    ),
}
