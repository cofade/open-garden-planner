"""Parity scenarios: constraints and the position lock (``agent_api/tools/constraints.py``).

``add_constraint`` has one successful call per creatable constraint type (the main
call and its variants, #819), plus the shapes one undo step most easily gets wrong:
a rectangle resized by EDGE_LENGTH or EQUAL, an object turned by PARALLEL, a polygon
deformed by an intra-object PARALLEL, two adjacent polygon edges that become ANGLE 90,
and a conflict replaced in the same step.
"""

from __future__ import annotations

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import constrained_pair, make, rectangle

UNKNOWN = "00000000-0000-0000-0000-000000000000"


def _pair(h: Harness, bag: Bag) -> None:
    rectangle(h, bag, "a", x=300.0, y=300.0)
    rectangle(h, bag, "b", x=700.0, y=300.0)


def _three(h: Harness, bag: Bag) -> None:
    _pair(h, bag)
    rectangle(h, bag, "c", x=700.0, y=800.0)


def _turned_pair(h: Harness, bag: Bag) -> None:
    _pair(h, bag)
    h.setup("rotate_object", {"item_id": bag["b"], "angle": 30.0})


def _unequal_pair(h: Harness, bag: Bag) -> None:
    rectangle(h, bag, "a", x=300.0, y=300.0)
    make(h, bag, "b", object_type="GENERIC_RECTANGLE", x=800.0, y=300.0, width=320.0,
         height=100.0)


def _rect_and_circle(h: Harness, bag: Bag) -> None:
    rectangle(h, bag, "a", x=300.0, y=300.0)
    make(h, bag, "circle", object_type="GENERIC_CIRCLE", x=900.0, y=300.0, radius=100.0)


def _trapezoid(h: Harness, bag: Bag) -> None:
    # Edge 1 runs (400,100)->(350,250) and edge 3 (100,250)->(100,100): not parallel.
    make(h, bag, "poly", object_type="GENERIC_POLYGON",
         points=[[100.0, 100.0], [400.0, 100.0], [350.0, 250.0], [100.0, 250.0]])


def _conflicting(h: Harness, bag: Bag) -> None:
    """``a`` is held 400 cm east-west from a locked ``b``; ``c`` stands elsewhere, so a
    horizontal symmetry of ``a`` with ``c`` (same x) contradicts the existing distance."""
    _pair(h, bag)
    rectangle(h, bag, "c", x=1000.0, y=800.0)
    bag["held"] = h.setup("add_constraint", {
        "constraint_type": "HORIZONTAL_DISTANCE", "a_item_id": bag["a"],
        "b_item_id": bag["b"], "value": 400.0,
    })["constraint_id"]
    h.setup("lock_object_position", {"item_id": bag["b"]})


def _locked(h: Harness, bag: Bag) -> None:
    rectangle(h, bag, "rect")
    h.setup("lock_object_position", {"item_id": bag["rect"]})


def _two_constraints(h: Harness, bag: Bag) -> None:
    constrained_pair(h, bag)
    bag["second"] = h.setup("add_constraint", {
        "constraint_type": "HORIZONTAL", "a_item_id": bag["a"], "b_item_id": bag["b"],
    })["constraint_id"]


def _pair_args(kind: str, **extra: object) -> object:
    return lambda bag: {"constraint_type": kind, "a_item_id": bag["a"],
                        "b_item_id": bag["b"], **extra}


def _check_added(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["constraint_type"] == "DISTANCE"
    assert value["moved_item_ids"] == [bag["a"]]  # a is constrained to b: a moves
    listed = h.setup("list_constraints", {})["constraints"]
    assert [c["constraint_id"] for c in listed] == [value["constraint_id"]]
    assert listed[0]["satisfied"] is True


def _check_replaced(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["removed_constraint_ids"] == [bag["held"]]


def _check_list(h: Harness, bag: Bag, result: Result) -> None:
    (listed,) = result.value()["constraints"]
    assert listed["constraint_id"] == bag["constraint"]
    assert listed["satisfied"] is True


def _check_anchors(h: Harness, bag: Bag, result: Result) -> None:
    anchors = {(a["anchor_type"], a["anchor_index"]): a for a in result.value()["anchors"]}
    assert len(anchors) == 9
    # A rectangle's local "top" is its SOUTH edge on the plan (y grows north).
    assert anchors[("EDGE_TOP", 0)]["compass"] == "south"
    assert anchors[("CORNER", 0)]["compass"] == "south-west"
    assert anchors[("CENTER", 0)]["compass"] is None


def _check_removed_all(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["removed_constraint_ids"] == [bag["constraint"], bag["second"]]
    assert h.setup("list_constraints", {})["constraints"] == []


SCENARIOS: dict[str, Scenario] = {
    "list_constraints": Scenario(
        setup=constrained_pair,
        call={},
        check=_check_list,
        refusals=(Refusal({"item_id": UNKNOWN}, f"No object with id {UNKNOWN}"),),
    ),
    "list_anchors": Scenario(
        setup=lambda h, bag: rectangle(h, bag),
        call=lambda bag: {"item_id": bag["rect"]},
        check=_check_anchors,
        refusals=(Refusal({"item_id": "not-a-uuid"}, "Not a valid object id"),),
    ),
    "add_constraint": Scenario(
        setup=_pair,
        call=_pair_args("DISTANCE", value=250.0),
        check=_check_added,
        variants=(
            Variant(_pair_args("HORIZONTAL"), setup=_turned_pair),
            Variant(lambda bag: {"constraint_type": "VERTICAL", "a_item_id": bag["a"],
                                 "b_item_id": bag["c"]}, setup=_three),
            Variant(_pair_args("HORIZONTAL_DISTANCE", value=250.0), setup=_pair),
            Variant(lambda bag: {"constraint_type": "VERTICAL_DISTANCE",
                                 "a_item_id": bag["a"], "b_item_id": bag["c"],
                                 "value": 300.0}, setup=_three),
            Variant(_pair_args("COINCIDENT", a_anchor_type="CORNER", a_anchor_index=1,
                               b_anchor_type="CORNER", b_anchor_index=0), setup=_pair),
            Variant(lambda bag: {"constraint_type": "POINT_ON_EDGE", "a_item_id": bag["a"],
                                 "b_item_id": bag["c"], "b_anchor_type": "CORNER",
                                 "b_anchor_index": 0, "c_item_id": bag["c"],
                                 "c_anchor_type": "CORNER", "c_anchor_index": 1},
                    setup=_three),
            Variant(lambda bag: {"constraint_type": "POINT_ON_CIRCLE", "a_item_id": bag["a"],
                                 "b_item_id": bag["circle"]}, setup=_rect_and_circle),
            Variant(lambda bag: {"constraint_type": "ANGLE", "a_item_id": bag["a"],
                                 "b_item_id": bag["b"], "c_item_id": bag["c"],
                                 "value": 60.0}, setup=_three),
            Variant(lambda bag: {"constraint_type": "SYMMETRY_HORIZONTAL",
                                 "a_item_id": bag["a"], "b_item_id": bag["c"]},
                    setup=_three),
            Variant(lambda bag: {"constraint_type": "SYMMETRY_VERTICAL",
                                 "a_item_id": bag["a"], "b_item_id": bag["c"]},
                    setup=_three),
            # A rectangle's edge length resizes it (the edge-length tool's path) ...
            Variant(lambda bag: {"constraint_type": "EDGE_LENGTH", "a_item_id": bag["a"],
                                 "a_anchor_type": "EDGE_TOP", "value": 250.0},
                    setup=_pair),
            # ... a polygon's is solved by moving a vertex; the edge is named by index.
            Variant(lambda bag: {"constraint_type": "EDGE_LENGTH", "a_item_id": bag["poly"],
                                 "a_anchor_type": "EDGE_BOTTOM", "a_anchor_index": 0,
                                 "value": 250.0}, setup=_trapezoid),
            Variant(_pair_args("EQUAL", a_anchor_type="EDGE_TOP", b_anchor_type="EDGE_TOP"),
                    setup=_unequal_pair),
            Variant(_pair_args("PARALLEL", a_anchor_type="EDGE_TOP", b_anchor_type="EDGE_TOP"),
                    setup=_turned_pair),
            Variant(_pair_args("PERPENDICULAR", a_anchor_type="EDGE_TOP",
                               b_anchor_type="EDGE_TOP"), setup=_turned_pair),
            # Two non-adjacent edges of one polygon: a vertex moves.
            Variant(lambda bag: {"constraint_type": "PARALLEL", "a_item_id": bag["poly"],
                                 "a_anchor_type": "EDGE_LEFT", "a_anchor_index": 3,
                                 "b_item_id": bag["poly"], "b_anchor_type": "EDGE_LEFT",
                                 "b_anchor_index": 1}, setup=_trapezoid),
            # Two adjacent edges of one polygon made perpendicular: ANGLE 90.
            Variant(lambda bag: {"constraint_type": "PERPENDICULAR", "a_item_id": bag["poly"],
                                 "a_anchor_type": "EDGE_BOTTOM", "a_anchor_index": 0,
                                 "b_item_id": bag["poly"], "b_anchor_type": "EDGE_RIGHT",
                                 "b_anchor_index": 1}, setup=_trapezoid),
            Variant(lambda bag: {"constraint_type": "FIXED", "a_item_id": bag["a"]},
                    setup=_pair),
            # Override: the conflicting constraint goes in the same undo step.
            Variant(lambda bag: {"constraint_type": "SYMMETRY_HORIZONTAL",
                                 "a_item_id": bag["a"], "b_item_id": bag["c"],
                                 "replace_conflicting": True},
                    setup=_conflicting, check=_check_replaced),
        ),
        refusals=(
            Refusal(_pair_args("TANGENT"), "is only emitted by drawing a polyline", redo=True),
            Refusal(_pair_args("DISTANCE"), "DISTANCE needs a value in centimetres"),
            Refusal(_pair_args("HORIZONTAL", value=5.0), "HORIZONTAL takes no value"),
            Refusal(_pair_args("DISTANCE", value=250.0, b_anchor_type="CORNER",
                               b_anchor_index=7), "has no CORNER anchor with index 7"),
            Refusal(lambda bag: {"constraint_type": "DISTANCE", "a_item_id": bag["a"],
                                 "b_item_id": bag["a"], "value": 100.0},
                    "are the same anchor"),
            Refusal(lambda bag: {"constraint_type": "EDGE_LENGTH", "a_item_id": bag["a"],
                                 "value": 100.0},
                    "must be an EDGE_TOP/EDGE_BOTTOM/EDGE_LEFT/EDGE_RIGHT anchor"),
            Refusal(lambda bag: {"constraint_type": "SYMMETRY_HORIZONTAL",
                                 "a_item_id": bag["a"], "b_item_id": bag["c"]},
                    "conflicts with existing constraints", setup=_conflicting),
            Refusal(lambda bag: {"constraint_type": "FIXED", "a_item_id": bag["rect"]},
                    "position is already locked", setup=_locked),
            # The rectangle is resized on trial, then refused: the probe restores it.
            Refusal(lambda bag: {"constraint_type": "EDGE_LENGTH", "a_item_id": bag["rect"],
                                 "a_anchor_type": "EDGE_TOP", "value": 320.0},
                    "conflicts with the rectangle's lock", setup=_locked),
        ),
    ),
    "edit_constraint_value": Scenario(
        setup=constrained_pair,
        call=lambda bag: {"constraint_id": bag["constraint"], "value": 550.0},
        refusals=(
            Refusal(lambda bag: {"constraint_id": bag["constraint"], "value": 400.0},
                    "already has that value", redo=True),
            Refusal({"constraint_id": UNKNOWN, "value": 100.0}, "No constraint with id"),
            Refusal(lambda bag: {"constraint_id": bag["second"], "value": 100.0},
                    "has no editable value", setup=_two_constraints),
        ),
    ),
    "remove_constraints": Scenario(
        setup=_two_constraints,
        call={"all": True},
        check=_check_removed_all,
        variants=(
            Variant(lambda bag: {"constraint_ids": [bag["second"]]}, setup=_two_constraints),
        ),
        refusals=(
            Refusal({"constraint_ids": []}, "Name the constraints to remove"),
            Refusal(lambda bag: {"constraint_ids": [bag["constraint"]], "all": True},
                    "or all=true, not both", redo=True),
            Refusal(lambda bag: {"constraint_ids": [bag["constraint"], bag["constraint"]]},
                    "is listed twice"),
        ),
    ),
    "lock_object_position": Scenario(
        setup=lambda h, bag: rectangle(h, bag),
        call=lambda bag: {"item_id": bag["rect"]},
        refusals=(
            Refusal(lambda bag: {"item_id": bag["rect"]}, "position is already locked",
                    setup=_locked, redo=True),
            Refusal({"item_id": UNKNOWN}, f"No object with id {UNKNOWN}"),
        ),
    ),
    "unlock_object_position": Scenario(
        setup=_locked,
        call=lambda bag: {"item_id": bag["rect"]},
        refusals=(
            Refusal(lambda bag: {"item_id": bag["rect"]}, "position is not locked",
                    setup=lambda h, bag: rectangle(h, bag), redo=True),
        ),
    ),
}
