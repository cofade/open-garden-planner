"""Parity scenarios: objects (``agent_api/tools/objects.py``)."""

from __future__ import annotations

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import (
    bed,
    constrained_pair,
    grouped_pair,
    locked_group,
    locked_partner,
    locked_rect,
    make,
    new_layer,
    plant,
    polygon,
    rectangle,
)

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


def _journal_pin(h: Harness, bag: Bag) -> None:
    """A journal pin made by the add_journal_note tool; ``bag["pin"]`` is its object id (#820)."""
    bag["pin"] = h.setup("add_journal_note", {"x": 400.0, "y": 300.0, "text": "Frogs"})["pin_id"]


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


def _check_partner_moved(h: Harness, bag: Bag, result: Result) -> None:
    """#825: the constraint partner followed and is listed with its old and new centre."""
    rows = {row["item_id"]: row for row in result.value()["moved_objects"]}
    partner = rows[bag["b"]]
    assert (partner["old_x"], partner["old_y"]) != (partner["new_x"], partner["new_y"]), rows
    assert bag["a"] in rows, rows


def _check_member_got(h: Harness, bag: Bag, result: Result) -> None:
    geometry = h.setup("get_geometry", {"item_id": bag["a"]})
    value = result.value()
    assert value["item_id"] == bag["a"], value
    assert abs(value["center_x_cm"] - geometry["center_x_cm"]) < 1e-6, (value, geometry)
    assert abs(value["center_y_cm"] - geometry["center_y_cm"]) < 1e-6, (value, geometry)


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


def _ids_on_the_plan(h: Harness) -> set[str]:
    rows = h.setup("list_objects", {})
    return {row["item_id"] for row in rows}


def _check_bed_and_plants_deleted(h: Harness, bag: Bag, result: Result) -> None:
    """#1252: ``delete_contained_plants=True`` takes the bed AND the plant in one step.

    The generic harness already proved one push and that one undo restores the plan
    exactly; this says WHICH objects the step took, so a delete that silently kept the
    plant (the default behaviour) cannot pass under the new flag.
    """
    present = _ids_on_the_plan(h)
    assert bag["bed"] not in present, "the bed survived the delete"
    assert bag["plant"] not in present, "delete_contained_plants=true left the plant behind"


def _bed_with_a_locked_plant(h: Harness, bag: Bag) -> None:
    """A bed holding a plant on a LOCKED second layer (#1252's refusal path).

    Deleting the plants with the bed would delete a plant the lock protects, which
    ``require_deleted_children_unlocked`` must refuse before anything changes.
    """
    bed(h, bag)
    plant(h, bag)
    plant_layer = new_layer(h, bag, "plant_layer", name="Plants")
    h.setup("set_objects_layer", {"item_ids": [bag["plant"]], "layer_id": plant_layer})
    h.setup("set_layer_property", {"layer_id": plant_layer, "locked": True})


def _check_bed_deleted_plant_kept(h: Harness, bag: Bag, result: Result) -> None:
    """The DEFAULT answer (#1252): the bed goes, the plant stays, the link is dropped.

    The harness's generic assertions cannot see this: a delete that silently flipped
    the default to "delete the plants too" would still be one push and still undo.
    """
    present = _ids_on_the_plan(h)
    assert bag["bed"] not in present, "the bed survived the delete"
    assert bag["plant"] in present, "the default must KEEP the contained plant"
    rows = {row["item_id"]: row for row in h.setup("list_objects", {})}
    assert rows[bag["plant"]].get("parent_bed_id") in (None, ""), (
        "the kept plant is still linked to the deleted bed"
    )


# --- site measurements and heights (#1043): reads of the snapshot -------------


def _turned_polygon(h: Harness, bag: Bag) -> None:
    """The 200 x 150 cm polygon of ``_common.polygon`` turned 90 degrees about its centre
    (200, 175): it then spans x 125..275 and y 75..275, so (200, 85) lies inside only
    if the measurement reads the turned outline (the snapshot's ``scene_points``)."""
    polygon(h, bag)
    h.setup("rotate_object", {"item_id": bag["poly"], "angle": 90.0, "relative": False})


def _fence(h: Harness, bag: Bag) -> None:
    make(h, bag, "line", object_type="FENCE", points=[[0.0, 0.0], [300.0, 400.0], [600.0, 400.0]])


def _check_area(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert abs(value["area_cm2"] - 30000.0) < 1.0, value
    assert abs(value["perimeter_cm"] - 700.0) < 0.1, value
    # the snapshot operation carries Qt's mapped vertices (#1043): the turned outline
    raw = h.setup("get_object", {"item_id": bag["poly"], "raw": True})
    xs = sorted(round(p["x"]) for p in raw["scene_points"])
    assert xs == [125, 125, 275, 275], raw["scene_points"]


def _check_length(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert abs(value["length_cm"] - 800.0) < 0.1 and value["closed"] is False, value


def _check_clearance(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    # "below" spans x 200..400 and "above" x 220..420: they overlap
    assert value["overlaps"] is True and value["distance_cm"] == 0.0, value


def _check_points(h: Harness, bag: Bag, result: Result) -> None:
    assert abs(result.value()["distance_cm"] - 500.0) < 1e-6


def _check_path(h: Harness, bag: Bag, result: Result) -> None:
    assert abs(result.value()["total_cm"] - 200.0) < 1e-6


def _check_inside_turned(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["inside"] is True and value["distance_cm"] == 0.0, value


def _check_extents(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["object_count"] >= 2


def _check_house_height(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["height_cm"] == 450.0 and value["source"] == "default", value


def _check_heights(h: Harness, bag: Bag, result: Result) -> None:
    rows = result.value()
    assert rows and rows[0]["item_id"] == bag["house"], rows


def _check_pin_at_target(h: Harness, bag: Bag, result: Result) -> None:
    """The result and list_journal_notes agree on the pin's place, exactly."""
    value = result.value()
    note = h.setup("list_journal_notes")["notes"][0]
    assert (value["x"], value["y"]) == (note["x"], note["y"]) == (1234.5, 678.25)


SCENARIOS: dict[str, Scenario] = {
    "list_objects": Scenario(call={}, setup=_bed_with_plant, check=_check_lists_both),
    "get_object": Scenario(
        setup=_bed_with_plant,
        call=lambda bag: {"item_id": bag["plant"]},
        check=_check_got,
        # #825: a member of a group is read too, its centre in the scene frame
        variants=(Variant(lambda bag: {"item_id": bag["a"]}, setup=grouped_pair,
                          check=_check_member_got),),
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
            # a journal pin moves like any object (#820): one step, and one undo restores it
            Variant(lambda bag: {"item_id": bag["pin"], "dx": 60.0, "dy": -40.0},
                    setup=_journal_pin),
            # #825: the partner follows in the same step, as the arrow keys move it
            Variant(lambda bag: {"item_id": bag["a"], "dx": 10.0, "dy": 30.0},
                    setup=constrained_pair, check=_check_partner_moved),
            # #825: a member of a turned group moves inside it (the drill-down)
            Variant(lambda bag: {"item_id": bag["a"], "dx": 25.0, "dy": -15.0},
                    setup=grouped_pair),
        ),
        refusals=(
            Refusal({"item_id": UNKNOWN, "dx": 1.0, "dy": 1.0}, NO_OBJECT),
            Refusal(lambda bag: {"item_id": bag["rect"], "dx": 10.0, "dy": 0.0},
                    "is locked in place (FIXED constraint", setup=locked_rect),
            Refusal(lambda bag: {"item_id": bag["a"], "dx": 10.0, "dy": 30.0},
                    "the solver could not restore constraint", setup=locked_partner),
            Refusal(lambda bag: {"item_id": bag["a"], "dx": 10.0, "dy": 0.0},
                    "or a group around it takes part in", setup=locked_group),
        ),
    ),
    "set_object_position": Scenario(
        setup=_rect,
        call=lambda bag: {"item_id": bag["rect"], "x": 700.0, "y": 400.0},
        variants=(
            Variant(lambda bag: {"item_id": bag["bed"], "x": 900.0, "y": 900.0},
                    setup=_bed_with_plant),
            Variant(lambda bag: {"item_id": bag["pin"], "x": 1234.5, "y": 678.25},
                    setup=_journal_pin, check=_check_pin_at_target),
            Variant(lambda bag: {"item_id": bag["a"], "x": 350.0, "y": 600.0},
                    setup=constrained_pair, check=_check_partner_moved),
            Variant(lambda bag: {"item_id": bag["a"], "x": 380.0, "y": 280.0},
                    setup=grouped_pair),
        ),
        refusals=(
            Refusal({"item_id": UNKNOWN, "x": 1.0, "y": 1.0}, NO_OBJECT),
            Refusal(lambda bag: {"item_id": bag["rect"], "x": 900.0, "y": 900.0},
                    "is locked in place (FIXED constraint", setup=locked_rect),
        ),
    ),
    "delete_object": Scenario(
        setup=_bed_with_plant,
        call=lambda bag: {"item_id": bag["bed"]},
        # The DEFAULT answer: the bed goes, the plant stays and is detached. Without
        # this check a silent flip of the default would still pass (one push, undo
        # restores), which is exactly the regression #1252 closes.
        check=_check_bed_deleted_plant_kept,
        variants=(
            Variant(lambda bag: {"item_id": bag["plant"]}, setup=_bed_with_plant),
            Variant(lambda bag: {"item_id": bag["house"]}, setup=_house),
            Variant(lambda bag: {"item_id": bag["poly"]}, setup=_shapes),
            # #813's owner decision: the delete and its constraints are ONE undo step.
            Variant(lambda bag: {"item_id": bag["a"]}, setup=constrained_pair),
            # #1252: the answer stated explicitly, the same contract as the default.
            Variant(
                lambda bag: {"item_id": bag["bed"], "delete_contained_plants": False},
                setup=_bed_with_plant,
                check=_check_bed_deleted_plant_kept,
            ),
            # #1252: the GUI's "Delete bed and plants" answer, reachable by the tool.
            Variant(
                lambda bag: {"item_id": bag["bed"], "delete_contained_plants": True},
                setup=_bed_with_plant,
                check=_check_bed_and_plants_deleted,
            ),
        ),
        refusals=(
            Refusal({"item_id": UNKNOWN}, NO_OBJECT),
            # #1252: the flag must not reach a plant the lock protects. The refusal is
            # the delete path's own sentence, and the harness proves the plan, both
            # stacks and the pushes are unchanged.
            Refusal(
                lambda bag: {"item_id": bag["bed"], "delete_contained_plants": True},
                "or choose to keep the plants",
                setup=_bed_with_a_locked_plant,
            ),
        ),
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
    "measure_area": Scenario(
        setup=_turned_polygon,
        call=lambda bag: {"item_id": bag["poly"]},
        check=_check_area,
    ),
    "measure_length": Scenario(
        setup=_fence, call=lambda bag: {"item_id": bag["line"]}, check=_check_length
    ),
    "measure_clearance": Scenario(
        setup=_two_overlapping,
        call=lambda bag: {"id_a": bag["below"], "id_b": bag["above"]},
        check=_check_clearance,
        refusals=(
            Refusal(lambda bag: {"id_a": bag["below"], "id_b": "boundary"},
                    "this plan has no boundary object"),
        ),
    ),
    "measure_points": Scenario(
        call={"a": {"x_cm": 0.0, "y_cm": 0.0}, "b": {"x_cm": 300.0, "y_cm": 400.0}},
        check=_check_points,
        refusals=(
            Refusal({"a": {"lat": 52.5, "lon": 13.4}, "b": {"x_cm": 0.0, "y_cm": 0.0}},
                    "{lat, lon} points are not supported yet"),
        ),
    ),
    "measure_path": Scenario(
        call={"points": [{"x_cm": 0.0, "y_cm": 0.0}, {"x_cm": 100.0, "y_cm": 0.0},
                         {"x_cm": 100.0, "y_cm": 100.0}]},
        check=_check_path,
        refusals=(
            Refusal({"points": [{"x_cm": 0.0, "y_cm": 0.0}]}, "a path needs 2 to 200 points"),
        ),
    ),
    "measure_to_object": Scenario(
        setup=_turned_polygon,
        call=lambda bag: {"point": {"x_cm": 200.0, "y_cm": 85.0}, "item_id": bag["poly"]},
        check=_check_inside_turned,
        refusals=(
            Refusal(lambda bag: {"point": {"x_cm": 1e9, "y_cm": 0.0}, "item_id": bag["poly"]},
                    "cm (100 km) from the plan origin"),
        ),
    ),
    "site_extents": Scenario(call={}, setup=_bed_with_plant, check=_check_extents),
    "get_object_height": Scenario(
        setup=_house, call=lambda bag: {"item_id": bag["house"]}, check=_check_house_height
    ),
    "list_object_heights": Scenario(
        setup=_house,
        call={"limit": 5},
        check=_check_heights,
        refusals=(Refusal({"limit": 0}, "limit must be an integer from 1 to 200"),),
    ),
    "place_plant": Scenario(
        call={"x": 400.0, "y": 400.0, "object_type": "PERENNIAL", "species": "Tomato"},
        check=lambda _h, _bag, result: assert_place_plant(result),
        refusals=(
            Refusal({"x": -50.0, "y": 400.0}, "outside the plan bounds"),
            Refusal({"x": 400.0, "y": 400.0, "diameter_cm": -10.0}, "positive finite number"),
        ),
    ),
}


def assert_place_plant(result: Result) -> None:
    value = result.value()
    assert value["action"] == "create" and value["item_id"]
