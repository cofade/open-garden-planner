"""Parity scenarios: copy and repeat, mirror, boolean, find, replace (``agent_api/tools/editing.py``)."""

from __future__ import annotations

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import bed, make, plant, polygon, rectangle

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


def _path_and_lamp(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)
    make(h, bag, "path", object_type="PATH", points=[[300.0, 800.0], [1100.0, 800.0]])


def _check_new(expected: int):  # type: ignore[no-untyped-def]
    def check(h: Harness, bag: Bag, result: Result) -> None:
        _new_ids_exist(h, bag, result, expected)

    return check


def _check_constraints(expected: int):  # type: ignore[no-untyped-def]
    def check(h: Harness, bag: Bag, result: Result) -> None:
        assert result.value()["constraints_added"] == expected
        assert len(h.plan().get("constraints", [])) == expected

    return check


def _text_object(h: Harness, bag: Bag) -> None:
    make(h, bag, "label", object_type="GENERIC_CALLOUT", x=500.0, y=500.0, text="Label")


AXIS = {"axis_x1": 1500.0, "axis_y1": 0.0, "axis_x2": 1500.0, "axis_y2": 500.0}


def _poly(h: Harness, bag: Bag) -> None:
    polygon(h, bag)


def _two_overlapping(h: Harness, bag: Bag) -> None:
    rectangle(h, bag, "a", x=300.0, y=300.0)
    rectangle(h, bag, "b", x=400.0, y=300.0)


def _three_in_a_row(h: Harness, bag: Bag) -> None:
    _two_overlapping(h, bag)
    rectangle(h, bag, "c", x=500.0, y=300.0)


def _two_apart(h: Harness, bag: Bag) -> None:
    rectangle(h, bag, "a", x=300.0, y=300.0)
    rectangle(h, bag, "b", x=1500.0, y=300.0)


def _rect_and_plant(h: Harness, bag: Bag) -> None:
    rectangle(h, bag, "a", x=300.0, y=300.0)
    plant(h, bag, x=350.0, y=350.0)


def _check_merged(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    present = {str(item.item_id) for item in h.scene.items() if hasattr(item, "item_id")}
    assert value["item_id"] in present
    assert not set(value["removed_item_ids"]) & present


def _lettuces(h: Harness, bag: Bag) -> None:
    plant(h, bag, "l1", species="Lettuce", x=300.0, y=300.0)
    plant(h, bag, "l2", species="Lettuce", x=900.0, y=300.0)
    plant(h, bag, "t1", species="Tomato", x=1500.0, y=300.0)


def _lettuce_in_bed(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    plant(h, bag, "l1", species="Lettuce", x=550.0, y=550.0)


def _check_found_lettuces(h: Harness, bag: Bag, result: Result) -> None:
    ids = {row["item_id"] for row in result.value()}
    assert ids == {bag["l1"], bag["l2"]}


def _check_replaced(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["species_key"] == "Spinacia oleracea"
    assert set(value["item_ids"]) == {bag["l1"], bag["l2"]} and value["skipped_item_ids"] == []
    for item in h.scene.items():
        if str(getattr(item, "item_id", "")) in value["item_ids"]:
            assert item.metadata["plant_species"]["scientific_name"] == "Spinacia oleracea"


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
    "create_linear_array": Scenario(
        setup=_rect,
        call=lambda bag: {"item_id": bag["rect"], "count": 4, "spacing_cm": 150.0,
                          "angle_deg": 90.0},
        check=_check_new(3),
        variants=(
            Variant(lambda bag: {"item_id": bag["rect"], "count": 3, "spacing_cm": 120.0,
                                 "create_constraints": True},
                    setup=_rect, check=_check_constraints(2)),
            Variant(lambda bag: {"item_id": bag["house"], "count": 2, "spacing_cm": 900.0},
                    setup=_house),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["rect"], "count": 1, "spacing_cm": 100.0},
                    "count must be a whole number from 2 to 100", setup=_rect, redo=True),
            Refusal(lambda bag: {"item_id": bag["rect"], "count": 3, "spacing_cm": 100.0,
                                 "angle_deg": 360.0},
                    "angle_deg must be a number from 0 to 359.9", setup=_rect),
            Refusal({"item_id": UNKNOWN, "count": 3, "spacing_cm": 100.0}, NO_OBJECT),
        ),
    ),
    "create_grid_array": Scenario(
        setup=_rect,
        call=lambda bag: {"item_id": bag["rect"], "rows": 3, "cols": 4,
                          "row_spacing_cm": 160.0, "col_spacing_cm": 260.0},
        check=_check_new(11),
        variants=(
            Variant(lambda bag: {"item_id": bag["rect"], "rows": 2, "cols": 2,
                                 "row_spacing_cm": 150.0, "col_spacing_cm": 250.0,
                                 "create_constraints": True},
                    setup=_rect, check=_check_constraints(4)),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["rect"], "rows": 1, "cols": 1,
                                 "row_spacing_cm": 100.0, "col_spacing_cm": 100.0},
                    "A 1 by 1 grid has no copies", setup=_rect),
            Refusal(lambda bag: {"item_id": bag["rect"], "rows": 2, "cols": 0,
                                 "row_spacing_cm": 100.0, "col_spacing_cm": 100.0},
                    "cols must be a whole number from 1 to 100", setup=_rect),
        ),
    ),
    "create_circular_array": Scenario(
        setup=_rect,
        call=lambda bag: {"item_id": bag["rect"], "count": 6, "radius_cm": 200.0},
        check=_check_new(5),
        variants=(
            Variant(lambda bag: {"item_id": bag["rect"], "count": 4, "radius_cm": 150.0,
                                 "start_angle_deg": 90.0, "sweep_angle_deg": 180.0},
                    setup=_rect, check=_check_new(3)),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["rect"], "count": 4, "radius_cm": 0.0},
                    "radius_cm must be a number from 1 to 100000", setup=_rect),
            Refusal(lambda bag: {"item_id": bag["rect"], "count": 4, "radius_cm": 50.0,
                                 "sweep_angle_deg": 400.0},
                    "sweep_angle_deg must be a number from 1 to 360", setup=_rect),
        ),
    ),
    "create_array_along_path": Scenario(
        setup=_path_and_lamp,
        call=lambda bag: {"item_id": bag["rect"], "path_id": bag["path"], "count": 5},
        check=_check_new(5),
        variants=(
            Variant(lambda bag: {"item_id": bag["rect"], "path_id": bag["path"],
                                 "spacing_cm": 200.0, "start_offset_pct": 10.0,
                                 "follow_tangent": True},
                    setup=_path_and_lamp),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["path"], "path_id": bag["path"], "count": 3},
                    "item_id and path_id name the same object", setup=_path_and_lamp),
            Refusal(lambda bag: {"item_id": bag["path"], "path_id": bag["rect"], "count": 3},
                    "path_id must name a polyline", setup=_path_and_lamp),
            Refusal(lambda bag: {"item_id": bag["rect"], "path_id": bag["path"]},
                    "Pass exactly one of count", setup=_path_and_lamp),
        ),
    ),
    "mirror_objects": Scenario(
        setup=_poly,
        call=lambda bag: {"item_ids": [bag["poly"]], **AXIS, "copy": True},
        check=_check_new(1),
        variants=(
            Variant(lambda bag: {"item_ids": [bag["poly"]], **AXIS, "copy": False}, setup=_poly),
            Variant(lambda bag: {"item_ids": [bag["bed"]], **AXIS, "copy": True},
                    setup=_bed_with_plant, check=_check_bed_and_plant),
            Variant(lambda bag: {"item_ids": [bag["bed"]], **AXIS, "copy": False},
                    setup=_bed_with_plant),
        ),
        refusals=(
            Refusal(lambda bag: {"item_ids": [bag["poly"]], "axis_x1": 5.0, "axis_y1": 5.0,
                                 "axis_x2": 5.0, "axis_y2": 5.0},
                    "The mirror axis has no length", setup=_poly, redo=True),
            Refusal(lambda bag: {"item_ids": [bag["label"]], **AXIS},
                    "mirror_objects cannot mirror", setup=_text_object),
            Refusal({"item_ids": [UNKNOWN], **AXIS}, NO_OBJECT),
        ),
    ),
    "boolean_objects": Scenario(
        setup=_two_overlapping,
        call=lambda bag: {"item_ids": [bag["a"], bag["b"]], "operation": "union"},
        check=_check_merged,
        variants=(
            Variant(lambda bag: {"item_ids": [bag["a"], bag["b"], bag["c"]], "operation": "union"},
                    setup=_three_in_a_row, check=_check_merged),
            Variant(lambda bag: {"item_ids": [bag["a"], bag["b"]], "operation": "intersect"},
                    setup=_two_overlapping),
            Variant(lambda bag: {"item_ids": [bag["b"], bag["a"]], "operation": "subtract"},
                    setup=_two_overlapping),
        ),
        refusals=(
            Refusal(lambda bag: {"item_ids": [bag["a"], bag["b"]], "operation": "union"},
                    "must touch or overlap to be united", setup=_two_apart, redo=True),
            Refusal(lambda bag: {"item_ids": [bag["a"], bag["b"]], "operation": "intersect"},
                    "must overlap for intersect", setup=_two_apart),
            Refusal(lambda bag: {"item_ids": [bag["a"], bag["plant"]], "operation": "union"},
                    "is a plant; combining it would destroy its botanical identity",
                    setup=_rect_and_plant),
            Refusal(lambda bag: {"item_ids": [bag["a"], bag["b"]], "operation": "xor"},
                    "operation must be", setup=_two_overlapping),
            Refusal(lambda bag: {"item_ids": [bag["a"], bag["b"], bag["a"]],
                                 "operation": "union"},
                    "names the same object more than once", setup=_two_overlapping),
        ),
    ),
    "find_objects": Scenario(
        setup=_lettuces,
        call={"species_contains": "lettuce"},
        check=_check_found_lettuces,
        refusals=(
            Refusal({}, "Give at least one of name_contains, object_type, layer or species_contains"),
        ),
    ),
    "replace_species": Scenario(
        setup=_lettuces,
        call=lambda bag: {"item_ids": [bag["l1"], bag["l2"]], "species": "Spinach"},
        check=_check_replaced,
        variants=(
            Variant(lambda bag: {"item_ids": [bag["l1"]], "species": "Tomato",
                                 "apply_database_size": True}, setup=_lettuce_in_bed),
        ),
        refusals=(
            Refusal(lambda bag: {"item_ids": [bag["l1"]], "species": "Moon cheese"},
                    "No species named 'Moon cheese' in the bundled database",
                    setup=_lettuces, redo=True),
            Refusal(lambda bag: {"item_ids": [bag["l1"], bag["l2"]], "species": "Lettuce"},
                    "already has the species", setup=_lettuces),
            Refusal(lambda bag: {"item_ids": [bag["l1"], bag["bed"]], "species": "Spinach"},
                    "not a plant", setup=_lettuce_in_bed),
            Refusal({"item_ids": [UNKNOWN], "species": "Spinach"}, NO_OBJECT),
        ),
    ),
}
