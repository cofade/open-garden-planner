"""Parity scenarios: copy and repeat, mirror, boolean, find, replace (``agent_api/tools/editing.py``)."""

from __future__ import annotations

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import bed, make, plant, rectangle

UNKNOWN = "00000000-0000-0000-0000-000000000000"
NO_OBJECT = f"No object with id {UNKNOWN}"


def _rect(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)


def _bed_with_plant(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    plant(h, bag)


def _house(h: Harness, bag: Bag) -> None:
    make(h, bag, "house", object_type="HOUSE", x=1500.0, y=1500.0, width=800.0, height=600.0)


def _empty_clipboard(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)
    h.view._clipboard = []


def _copied_rect(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)
    h.setup("copy_objects", {"item_ids": [bag["rect"]]})


def _copied_house(h: Harness, bag: Bag) -> None:
    _house(h, bag)
    h.setup("copy_objects", {"item_ids": [bag["house"]]})


def _copied_bed(h: Harness, bag: Bag) -> None:
    _bed_with_plant(h, bag)
    h.setup("copy_objects", {"item_ids": [bag["bed"]]})


def _new_ids_exist(h: Harness, bag: Bag, result: Result, expected: int) -> None:
    ids = result.value()["item_ids"]
    assert len(ids) == expected == result.value()["count"]
    present = {str(item.item_id) for item in h.scene.items() if hasattr(item, "item_id")}
    assert set(ids) <= present and not set(ids) & {bag.get("rect"), bag.get("bed")}


def _check_one_copy(h: Harness, bag: Bag, result: Result) -> None:
    _new_ids_exist(h, bag, result, 1)


def _check_bed_and_plant(h: Harness, bag: Bag, result: Result) -> None:
    _new_ids_exist(h, bag, result, 2)


def _check_stored_one(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["stored"] == 1 and len(h.view._clipboard) == 1


def _check_stored_two(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["stored"] == 2 and len(h.view._clipboard) == 2


def _check_cut(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["stored"] == 1 and len(h.view._clipboard) == 1
    assert bag["rect"] not in {str(i.item_id) for i in h.scene.items() if hasattr(i, "item_id")}


def _check_cut_bed(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["stored"] == 2
    left = {str(i.item_id) for i in h.scene.items() if hasattr(i, "item_id")}
    assert bag["bed"] not in left and bag["plant"] not in left


SCENARIOS: dict[str, Scenario] = {
    "duplicate_objects": Scenario(
        setup=_rect,
        call=lambda bag: {"item_ids": [bag["rect"]], "dx": 50.0, "dy": -50.0},
        check=_check_one_copy,
        variants=(
            Variant(lambda bag: {"item_ids": [bag["bed"]], "dx": 1000.0, "dy": 0.0},
                    setup=_bed_with_plant, check=_check_bed_and_plant),
            Variant(lambda bag: {"item_ids": [bag["house"]]}, setup=_house),
        ),
        refusals=(
            Refusal({"item_ids": [UNKNOWN]}, NO_OBJECT, redo=True),
            Refusal({"item_ids": []}, "item_ids is empty"),
            Refusal(lambda bag: {"item_ids": [bag["rect"], bag["rect"]]},
                    "names the same object more than once", setup=_rect),
        ),
    ),
    "copy_objects": Scenario(
        setup=_rect,
        call=lambda bag: {"item_ids": [bag["rect"]]},
        check=_check_stored_one,
        variants=(
            Variant(lambda bag: {"item_ids": [bag["bed"]]},
                    setup=_bed_with_plant, check=_check_stored_two),
        ),
        refusals=(
            Refusal({"item_ids": [UNKNOWN]}, NO_OBJECT, redo=True),
            Refusal({"item_ids": []}, "item_ids is empty"),
        ),
    ),
    "cut_objects": Scenario(
        setup=_rect,
        call=lambda bag: {"item_ids": [bag["rect"]]},
        check=_check_cut,
        variants=(
            Variant(lambda bag: {"item_ids": [bag["bed"]], "contained_plants": "delete"},
                    setup=_bed_with_plant, check=_check_cut_bed),
            Variant(lambda bag: {"item_ids": [bag["bed"]], "contained_plants": "keep"},
                    setup=_bed_with_plant),
        ),
        refusals=(
            Refusal({"item_ids": [UNKNOWN]}, NO_OBJECT, redo=True),
            Refusal(lambda bag: {"item_ids": [bag["rect"]], "contained_plants": "all"},
                    "contained_plants must be 'keep' or 'delete'", setup=_rect),
        ),
    ),
    "paste_objects": Scenario(
        setup=_copied_rect,
        call={"dx": 100.0, "dy": 40.0},
        check=_check_one_copy,
        variants=(
            Variant({"dx": 1000.0, "dy": 0.0}, setup=_copied_bed, check=_check_bed_and_plant),
            Variant({}, setup=_copied_house),
        ),
        refusals=(
            Refusal({}, "The clipboard is empty", setup=_empty_clipboard, redo=True),
        ),
    ),
}
