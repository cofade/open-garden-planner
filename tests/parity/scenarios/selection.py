"""Parity scenarios: several objects at once (``agent_api/tools/selection.py``, #817)."""

from __future__ import annotations

from uuid import UUID

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import (
    bed,
    constrained_pair,
    hold_distance,
    locked_partner,
    locked_rect,
    make,
    plant,
    rectangle,
)

UNKNOWN = "00000000-0000-0000-0000-000000000000"
NO_OBJECT = f"No object with id {UNKNOWN}"


def _three(h: Harness, bag: Bag) -> None:
    """Three rectangles in a row, none at the same height, listed west to east."""
    rectangle(h, bag, "a", x=300.0, y=300.0)
    rectangle(h, bag, "b", x=700.0, y=500.0)
    rectangle(h, bag, "c", x=1300.0, y=900.0)


def _two(h: Harness, bag: Bag) -> None:
    rectangle(h, bag, "a", x=300.0, y=300.0)
    rectangle(h, bag, "b", x=700.0, y=500.0)


def _four_in_two_groups(h: Harness, bag: Bag) -> None:
    for key, x in (("a", 300.0), ("b", 700.0), ("c", 1100.0), ("d", 1500.0)):
        rectangle(h, bag, key, x=x, y=400.0)
    bag["g1"] = h.setup("group_objects", {"item_ids": [bag["a"], bag["b"]]})["created_ids"][0]
    bag["g2"] = h.setup("group_objects", {"item_ids": [bag["c"], bag["d"]]})["created_ids"][0]


def _one_group(h: Harness, bag: Bag) -> None:
    _two(h, bag)
    # listed east first: neither the order of the ids nor of creation is the scene's order
    bag["g1"] = h.setup("group_objects", {"item_ids": [bag["b"], bag["a"]]})["created_ids"][0]


def _group_on_another_layer(h: Harness, bag: Bag) -> None:
    """Two objects on two layers; the group puts both on the first listed one's layer."""
    _two(h, bag)
    layer = h.setup("create_layer", {"name": "Other"})["layer_id"]
    bag["other_layer"] = layer
    h.setup("set_object_layer", {"item_id": bag["b"], "layer_id": layer})


def _house_and_rect(h: Harness, bag: Bag) -> None:
    make(h, bag, "house", object_type="HOUSE", x=1500.0, y=1500.0, width=800.0, height=600.0)
    rectangle(h, bag, "a", x=300.0, y=300.0)


def _bed_plant_and_rect(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    plant(h, bag)
    rectangle(h, bag, "rect", x=1500.0, y=900.0)


def _bed_with_plant(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    plant(h, bag)


def _overlapping(h: Harness, bag: Bag) -> None:
    rectangle(h, bag, "below", x=300.0, y=300.0)
    rectangle(h, bag, "middle", x=310.0, y=310.0)
    rectangle(h, bag, "above", x=320.0, y=320.0)


def _two_constraints(h: Harness, bag: Bag) -> None:
    """Three rectangles; ``a`` is held by one constraint to ``b`` and ``b`` by another to
    ``c``. Deleting ``a`` and ``b`` removes both constraints in the one step."""
    constrained_pair(h, bag)
    rectangle(h, bag, "c", x=1100.0, y=300.0)
    hold_distance(h, bag["b"], bag["c"])


def _constrained_plant_in_bed(h: Harness, bag: Bag) -> None:
    """A bed whose plant is held by a constraint to ``anchor``; ``rect`` and ``free`` have none."""
    _bed_plant_and_rect(h, bag)
    rectangle(h, bag, "anchor", x=2200.0, y=400.0)
    rectangle(h, bag, "free", x=2200.0, y=1400.0)
    hold_distance(h, bag["plant"], bag["anchor"])


def _check_grouped(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["action"] == "group_objects" and len(value["created_ids"]) == 1, value
    assert value["layer_id"], value
    found = {row["item_id"] for row in h.setup("list_objects")}
    assert value["created_ids"][0] in found, "the new group is listed"


def _check_group_layer(h: Harness, bag: Bag, result: Result) -> None:
    """The group takes the layer of the FIRST listed member (``a``, on the default layer)
    and ``b``, which was on another layer, moves onto it."""
    value = result.value()
    assert value["layer_id"] != bag["other_layer"], value
    member = h.scene.find_item_by_id(UUID(bag["b"]))
    assert str(member.layer_id) == value["layer_id"], "b moved onto the first member's layer"


def _check_ungrouped(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert sorted(value["item_ids"]) == sorted([bag["a"], bag["b"]]), value
    assert bag["g1"] not in {row["item_id"] for row in h.setup("list_objects")}


def _check_both_ungrouped(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert len(value["item_ids"]) == 4 and value["undo_description"] == "Ungroup 2 groups", value


def _check_moved(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["action"] == "move_objects" and value["children_moved"] == 1, value
    rows = {row["item_id"]: row for row in h.setup("list_objects")}
    assert rows[bag["plant"]]["center_x_cm"] == 600.0, rows[bag["plant"]]


def _check_deleted_kept(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["deleted_count"] == 1, value
    rows = {row["item_id"] for row in h.setup("list_objects")}
    assert bag["plant"] in rows and bag["bed"] not in rows, "the plant stays"
    assert not h.setup("get_object", {"item_id": bag["plant"]})["parent_bed_id"], "no parent bed"


def _check_deleted_with_plants(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["deleted_count"] == 2, value
    rows = {row["item_id"] for row in h.setup("list_objects")}
    assert not ({bag["bed"], bag["plant"]} & rows), "the plant went with its bed"


def _check_two_constraints_removed(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["constraints_removed"] == 2, result.value()


def _check_aligned_left(h: Harness, bag: Bag, result: Result) -> None:
    rows = {row["item_id"]: row for row in h.setup("list_objects")}
    assert len({rows[bag[key]]["center_x_cm"] for key in "abc"}) == 1, "one common x"


def _check_distributed(h: Harness, bag: Bag, result: Result) -> None:
    rows = {row["item_id"]: row for row in h.setup("list_objects")}
    xs = sorted(rows[bag[key]]["center_x_cm"] for key in "abc")
    assert xs[1] - xs[0] == xs[2] - xs[1], xs


def _check_front(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["action"] == "arrange_objects"


SCENARIOS: dict[str, Scenario] = {
    "group_objects": Scenario(
        setup=_two,
        call=lambda bag: {"item_ids": [bag["b"], bag["a"]]},
        check=_check_grouped,
        variants=(
            Variant(lambda bag: {"item_ids": [bag["a"], bag["b"]]},
                    setup=_group_on_another_layer, check=_check_group_layer),
            Variant(lambda bag: {"item_ids": [bag["house"], bag["a"]]}, setup=_house_and_rect),
        ),
        refusals=(
            Refusal(lambda bag: {"item_ids": [bag["a"]]},
                    "Grouping needs at least 2 objects", setup=_two, redo=True),
            Refusal(lambda bag: {"item_ids": [bag["a"], UNKNOWN]}, NO_OBJECT, setup=_two),
            Refusal(lambda bag: {"item_ids": [bag["a"], bag["a"]]}, "more than once", setup=_two),
            Refusal(lambda bag: {"item_ids": [bag["a"], bag["b"]]}, "is a member of a group",
                    setup=_one_group),
        ),
    ),
    "ungroup_objects": Scenario(
        setup=_one_group,
        call=lambda bag: {"group_ids": [bag["g1"]]},
        check=_check_ungrouped,
        variants=(
            Variant(lambda bag: {"group_ids": [bag["g1"], bag["g2"]]},
                    setup=_four_in_two_groups, check=_check_both_ungrouped),
        ),
        refusals=(
            Refusal(lambda bag: {"group_ids": [bag["a"]]}, "is not a group", setup=_two),
            Refusal({"group_ids": [UNKNOWN]}, NO_OBJECT, setup=_two, redo=True),
            Refusal({"group_ids": []}, "group_ids is empty", setup=_two),
        ),
    ),
    "arrange_objects": Scenario(
        setup=_overlapping,
        call=lambda bag: {"item_ids": [bag["below"], bag["middle"]], "action": "bring_to_front"},
        check=_check_front,
        variants=(
            Variant(lambda bag: {"item_ids": [bag["above"], bag["middle"]],
                                 "action": "send_to_back"}),
            Variant(lambda bag: {"item_ids": [bag["below"], bag["middle"]],
                                 "action": "bring_forward"}),
            Variant(lambda bag: {"item_ids": [bag["above"]], "action": "send_backward"}),
        ),
        refusals=(
            Refusal(lambda bag: {"item_ids": [bag["above"]], "action": "bring_to_front"},
                    "Nothing to change (already_at_front)", redo=True),
            Refusal(lambda bag: {"item_ids": [bag["below"]], "action": "send_to_back"},
                    "Nothing to change (already_at_back)"),
            Refusal(lambda bag: {"item_ids": [bag["below"]], "action": "sideways"},
                    "Input should be 'bring_to_front', 'bring_forward', 'send_backward' or "
                    "'send_to_back'"),
            Refusal({"item_ids": [UNKNOWN], "action": "bring_to_front"}, NO_OBJECT),
        ),
    ),
    "align_objects": Scenario(
        setup=_three,
        call=lambda bag: {"item_ids": [bag["c"], bag["a"], bag["b"]], "mode": "LEFT"},
        check=_check_aligned_left,
        variants=(
            Variant(lambda bag: {"item_ids": [bag["a"], bag["b"], bag["c"]], "mode": "TOP"}),
            Variant(lambda bag: {"item_ids": [bag["a"], bag["b"]], "mode": "CENTER_V"}),
            Variant(lambda bag: {"item_ids": [bag["bed"], bag["rect"]], "mode": "RIGHT"},
                    setup=_bed_plant_and_rect),
        ),
        refusals=(
            Refusal(lambda bag: {"item_ids": [bag["a"]], "mode": "LEFT"},
                    "Aligning needs at least 2 objects", redo=True),
            Refusal(lambda bag: {"item_ids": [bag["a"], bag["b"]], "mode": "UP"},
                    "Input should be 'LEFT', 'RIGHT', 'TOP', 'BOTTOM', 'CENTER_H' or "
                    "'CENTER_V'"),
            Refusal(lambda bag: {"item_ids": [bag["a"], bag["b"]], "mode": "LEFT"},
                    "align_objects does not support constrained objects",
                    setup=constrained_pair),
            Refusal(lambda bag: {"item_ids": [bag["bed"], bag["free"]], "mode": "LEFT"},
                    "align_objects does not support constrained objects",
                    setup=_constrained_plant_in_bed),
        ),
    ),
    "distribute_objects": Scenario(
        setup=_three,
        call=lambda bag: {"item_ids": [bag["c"], bag["a"], bag["b"]], "mode": "HORIZONTAL"},
        check=_check_distributed,
        variants=(
            Variant(lambda bag: {"item_ids": [bag["a"], bag["b"], bag["c"]],
                                 "mode": "VERTICAL"}),
        ),
        refusals=(
            Refusal(lambda bag: {"item_ids": [bag["a"], bag["b"]], "mode": "HORIZONTAL"},
                    "Distributing needs at least 3 objects", redo=True),
            Refusal(lambda bag: {"item_ids": [bag["bed"], bag["free"], bag["rect"]],
                                 "mode": "HORIZONTAL"},
                    "distribute_objects does not support constrained objects",
                    setup=_constrained_plant_in_bed),
            Refusal(lambda bag: {"item_ids": [bag["a"], bag["b"], bag["c"]], "mode": "LEFT"},
                    "Input should be 'HORIZONTAL' or 'VERTICAL'"),
        ),
    ),
    "move_objects": Scenario(
        setup=_bed_plant_and_rect,
        call=lambda bag: {"item_ids": [bag["bed"], bag["rect"]], "dx": 100.0, "dy": 40.0},
        check=_check_moved,
        variants=(
            Variant(lambda bag: {"item_ids": [bag["bed"], bag["plant"]], "dx": -50.0,
                                 "dy": 25.0}),
            Variant(lambda bag: {"item_ids": [bag["a"], bag["b"]], "dx": 700.0, "dy": 0.0},
                    setup=_two),
            Variant(lambda bag: {"item_ids": [bag["house"], bag["a"]], "dx": 100.0, "dy": 0.0},
                    setup=_house_and_rect),
            # #825: a constrained pair moves together; a partner not listed follows
            Variant(lambda bag: {"item_ids": [bag["a"], bag["b"]], "dx": 10.0, "dy": 0.0},
                    setup=constrained_pair),
            Variant(lambda bag: {"item_ids": [bag["a"]], "dx": 10.0, "dy": 30.0},
                    setup=constrained_pair),
            # #825: the plant with its own constraint stays, as the nudge leaves it
            Variant(lambda bag: {"item_ids": [bag["bed"]], "dx": 10.0, "dy": 0.0},
                    setup=_constrained_plant_in_bed),
        ),
        refusals=(
            Refusal({"item_ids": [UNKNOWN], "dx": 1.0, "dy": 1.0}, NO_OBJECT, redo=True),
            Refusal(lambda bag: {"item_ids": [bag["rect"]], "dx": 0.0, "dy": 0.0},
                    "dx and dy are both 0", setup=_bed_plant_and_rect),
            Refusal(lambda bag: {"item_ids": [bag["rect"]], "dx": 10.0, "dy": 0.0},
                    "is locked in place (FIXED constraint", setup=locked_rect),
            Refusal(lambda bag: {"item_ids": [bag["a"]], "dx": 10.0, "dy": 30.0},
                    "the solver could not restore constraint", setup=locked_partner),
        ),
    ),
    "delete_objects": Scenario(
        setup=_bed_with_plant,
        call=lambda bag: {"item_ids": [bag["bed"]]},
        check=_check_deleted_kept,
        variants=(
            Variant(lambda bag: {"item_ids": [bag["bed"]], "contained_plants": "delete"},
                    setup=_bed_with_plant, check=_check_deleted_with_plants),
            Variant(lambda bag: {"item_ids": [bag["house"], bag["a"]]}, setup=_house_and_rect),
            Variant(lambda bag: {"item_ids": [bag["a"], bag["b"]]},
                    setup=_two_constraints, check=_check_two_constraints_removed),
        ),
        refusals=(
            Refusal({"item_ids": [UNKNOWN]}, NO_OBJECT, redo=True),
            Refusal({"item_ids": []}, "item_ids is empty"),
            Refusal(lambda bag: {"item_ids": [bag["bed"]], "contained_plants": "maybe"},
                    "Input should be 'keep' or 'delete'", setup=_bed_with_plant),
        ),
    ),
}
