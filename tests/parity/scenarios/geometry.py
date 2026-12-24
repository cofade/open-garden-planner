"""Parity scenarios: geometry (``agent_api/tools/geometry.py``)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import (
    bed,
    coincident_pair,
    constrained_pair,
    corner_held_polygon,
    equal_pair,
    grouped_pair,
    held_polygon,
    locked_rect,
    make,
    parallel_pair,
    plant,
    polygon,
    rectangle,
)

UNKNOWN = "00000000-0000-0000-0000-000000000000"
NO_OBJECT = f"No object with id {UNKNOWN}"


def _rect(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)


def _shapes(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)
    polygon(h, bag)


def _bed_with_plant(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    plant(h, bag)


def _polyline(h: Harness, bag: Bag) -> None:
    make(h, bag, "line", object_type="FENCE",
         points=[[0.0, 0.0], [300.0, 200.0], [600.0, 0.0]])


def _moved(result: Result) -> dict[str, Any]:
    return {row["item_id"]: row for row in result.value()["moved_objects"]}


def _changed(row: dict[str, Any]) -> bool:
    return bool((row["old_x"], row["old_y"]) != (row["new_x"], row["new_y"]))


def _equal_polygon(h: Harness, bag: Bag) -> None:
    polygon(h, bag)
    rectangle(h, bag, "b", x=700.0)
    h.setup("add_constraint", {
        "constraint_type": "EQUAL", "a_item_id": bag["poly"],
        "a_anchor_type": "EDGE_BOTTOM", "a_anchor_index": 0,
        "b_item_id": bag["b"], "b_anchor_type": "EDGE_TOP",
    })


def _check_equal_followed(h: Harness, bag: Bag, result: Result) -> None:
    """#825: the EQUAL partner was resized along and is listed."""
    assert bag["b"] in _moved(result), _moved(result)
    width = h.setup("get_object", {"item_id": bag["b"]})["width_cm"]
    assert abs(width - 260.0) < 1e-6, width


def _check_scene_angle(h: Harness, bag: Bag, result: Result) -> None:
    assert abs(result.value()["rotation_deg"] - 40.0) < 1e-6, result.value()
    geometry = h.setup("get_geometry", {"item_id": bag["a"]})
    assert abs(geometry["rotation_deg"] - 40.0) < 1e-6, geometry


def _check_b_followed(h: Harness, bag: Bag, result: Result) -> None:
    assert _changed(_moved(result)[bag["b"]]), _moved(result)


def _check_geometry(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["item_id"] == bag["rect"]


def _arc_args(**over: float) -> dict[str, float]:
    args = {"start_x": 600.0, "start_y": 500.0, "through_x": 500.0, "through_y": 600.0,
            "end_x": 400.0, "end_y": 500.0}
    return {**args, **over}


def _an_arc(h: Harness, bag: Bag) -> None:
    bag["arc"] = h.setup("create_arc", _arc_args())["item_id"]


def _a_bezier(h: Harness, bag: Bag) -> None:
    bag["bezier"] = h.setup(
        "create_bezier", {"anchors": [[0.0, 0.0], [300.0, 300.0], [600.0, 0.0]]}
    )["item_id"]


def _check_kind(kind: str) -> Callable[[Harness, Bag, Result], None]:
    def check(_h: Harness, _bag: Bag, result: Result) -> None:
        assert result.value()["kind"] == kind

    return check


def _fence(h: Harness, bag: Bag, key: str, points: list[list[float]]) -> None:
    make(h, bag, key, object_type="FENCE", points=points)


def _crossed_fence(h: Harness, bag: Bag) -> None:
    _fence(h, bag, "fence", [[100.0, 500.0], [1100.0, 500.0]])
    _fence(h, bag, "w1", [[500.0, 300.0], [500.0, 700.0]])
    _fence(h, bag, "w2", [[800.0, 300.0], [800.0, 700.0]])


def _crossed_polygon(h: Harness, bag: Bag) -> None:
    polygon(h, bag)
    _fence(h, bag, "w1", [[200.0, 0.0], [200.0, 400.0]])


def _crossed_rectangle(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)  # 200 x 100 about (300, 300): west edge x = 200
    _fence(h, bag, "w1", [[300.0, 100.0], [300.0, 500.0]])


def _bed(h: Harness, bag: Bag) -> None:
    bed(h, bag)


def _extendable(h: Harness, bag: Bag) -> None:
    _fence(h, bag, "fence", [[100.0, 500.0], [400.0, 500.0]])
    _fence(h, bag, "wall", [[700.0, 300.0], [700.0, 700.0]])


def _extendable_start(h: Harness, bag: Bag) -> None:
    _fence(h, bag, "fence", [[600.0, 500.0], [900.0, 500.0]])
    _fence(h, bag, "wall", [[300.0, 300.0], [300.0, 700.0]])


def _alone(h: Harness, bag: Bag) -> None:
    _fence(h, bag, "fence", [[100.0, 500.0], [400.0, 500.0]])


def _two_shapes(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)
    rectangle(h, bag, "other", x=300.0, y=700.0)


def _bed_cut(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    plant(h, bag, x=420.0, y=500.0)


def _rect_and_datum(h: Harness, bag: Bag) -> None:
    """The 200 x 100 cm rectangle centred on (300, 300), and a point 20 cm north of it."""
    rectangle(h, bag)
    bag["point"] = h.setup("create_reference_point",
                           {"x": 300.0, "y": 370.0, "name": "Stake A"})["item_id"]


def _check_datum(h: Harness, result: Result, parent: str | None,
                 at: tuple[float, float]) -> None:
    from uuid import UUID

    from open_garden_planner.core import reference_points as ref

    value = result.value()
    assert (value["x"], value["y"]) == at, value
    assert value["parent_id"] == parent
    point = h.scene.find_item_by_id(UUID(value["item_id"]))
    assert point is not None, value
    assert ref.is_reference_point(point), point.metadata
    assert point.parent_bed_id is None


SCENARIOS: dict[str, Scenario] = {
    "get_geometry": Scenario(
        setup=_rect,
        call=lambda bag: {"item_id": bag["rect"]},
        check=_check_geometry,
        variants=(Variant(lambda bag: {"item_id": bag["a"]}, setup=grouped_pair),),
        refusals=(Refusal({"item_id": UNKNOWN}, NO_OBJECT, redo=True),),
    ),
    "resize_object": Scenario(
        setup=_shapes,
        call=lambda bag: {"item_id": bag["rect"], "width": 320.0},
        variants=(
            Variant(lambda bag: {"item_id": bag["bed"], "width": 500.0, "height": 300.0},
                    setup=_bed_with_plant),
            Variant(lambda bag: {"item_id": bag["plant"], "radius": 35.0}, setup=_bed_with_plant),
            # #825: the EQUAL partner is resized along in the same step (the handle's rule)
            Variant(lambda bag: {"item_id": bag["a"], "width": 260.0}, setup=equal_pair,
                    check=_check_equal_followed),
            Variant(lambda bag: {"item_id": bag["a"], "width": 260.0}, setup=grouped_pair),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["poly"], "width": 320.0},
                    "which has no width/height box, so resize_object cannot resize it"),
            Refusal(lambda bag: {"item_id": bag["a"], "width": 320.0},
                    "which a resize would break", setup=constrained_pair),
            Refusal(lambda bag: {"item_id": bag["rect"], "width": 320.0},
                    "is locked in place (FIXED constraint", setup=locked_rect),
            Refusal(lambda bag: {"item_id": bag["rect"], "width": -5.0},
                    "width must be greater than 0, got -5.0"),
        ),
    ),
    "rotate_object": Scenario(
        setup=_rect,
        call=lambda bag: {"item_id": bag["rect"], "angle": 30.0},
        variants=(
            Variant(lambda bag: {"item_id": bag["bed"], "angle": 45.0}, setup=_bed_with_plant),
            Variant(lambda bag: {"item_id": bag["poly"], "angle": 15.0, "relative": True},
                    setup=_shapes),
            # #825: the COINCIDENT partner follows the turned corner in the same step
            Variant(lambda bag: {"item_id": bag["a"], "angle": 30.0}, setup=coincident_pair,
                    check=_check_b_followed),
            Variant(lambda bag: {"item_id": bag["a"], "angle": 10.0, "relative": True},
                    setup=grouped_pair),
            # #825 review: an absolute angle for a member of a turned group is the
            # plan's angle, as get_object and get_geometry report it
            Variant(lambda bag: {"item_id": bag["a"], "angle": 40.0, "relative": False},
                    setup=grouped_pair, check=_check_scene_angle),
        ),
        refusals=(
            Refusal({"item_id": UNKNOWN, "angle": 30.0}, NO_OBJECT),
            Refusal(lambda bag: {"item_id": bag["a"], "angle": 30.0},
                    "which a turn would break", setup=parallel_pair),
        ),
    ),
    "set_vertex": Scenario(
        setup=_shapes,
        call=lambda bag: {"item_id": bag["poly"], "index": 0, "x": 80.0, "y": 90.0},
        # #825: a constrained shape's other vertex moves in one step, as in the GUI
        variants=(Variant(lambda bag: {"item_id": bag["poly"], "index": 2, "x": 360.0,
                                       "y": 300.0}, setup=corner_held_polygon),),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["poly"], "index": 99, "x": 1.0, "y": 1.0},
                    "set vertex index 99 is outside the valid range 0..3"),
            # #825: the GUI's vertex drag would bend a held vertex; the agent is refused
            Refusal(lambda bag: {"item_id": bag["poly"], "index": 0, "x": 100.0, "y": 160.0},
                    "a constraint on it", setup=corner_held_polygon),
            # #825: the GUI never moves a partner after a vertex edit; a DISTANCE to the
            # shape's centre would break
            Refusal(lambda bag: {"item_id": bag["poly"], "index": 2, "x": 360.0, "y": 300.0},
                    "would break constraint", setup=held_polygon),
        ),
    ),
    "add_vertex": Scenario(
        setup=_shapes,
        call=lambda bag: {"item_id": bag["poly"], "index": 1, "x": 200.0, "y": 60.0},
        variants=(
            Variant(lambda bag: {"item_id": bag["line"], "index": 1, "x": 150.0, "y": 150.0},
                    setup=_polyline),
            Variant(lambda bag: {"item_id": bag["poly"], "index": 2, "x": 360.0, "y": 180.0},
                    setup=corner_held_polygon),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["poly"], "index": 99, "x": 1.0, "y": 1.0},
                    "add vertex index 99 is outside the valid range 0..4"),
        ),
    ),
    "delete_vertex": Scenario(
        setup=_shapes,
        call=lambda bag: {"item_id": bag["poly"], "index": 0},
        variants=(
            Variant(lambda bag: {"item_id": bag["line"], "index": 1}, setup=_polyline),
            # a constrained shape loses a vertex in one step (#825)
            Variant(lambda bag: {"item_id": bag["poly"], "index": 2},
                    setup=corner_held_polygon),
        ),
        refusals=(Refusal(lambda bag: {"item_id": bag["poly"], "index": 99},
                          "delete vertex index 99 is outside the valid range 0..3"),),
    ),
    "create_construction_line": Scenario(
        call={"x1": 100.0, "y1": 200.0, "x2": 400.0, "y2": 600.0},
        check=_check_kind("construction_line"),
        refusals=(
            Refusal({"x1": 100.0, "y1": 100.0, "x2": 100.2, "y2": 100.0},
                    "it must be longer than 0.5 cm"),
        ),
    ),
    "create_construction_circle": Scenario(
        call={"x": 700.0, "y": 500.0, "radius_cm": 300.0},
        check=_check_kind("construction_circle"),
        refusals=(
            Refusal({"x": 700.0, "y": 500.0, "radius_cm": 0.4},
                    "needs a radius of more than 0.5 cm"),
        ),
    ),
    "create_text": Scenario(
        call={"x": 400.0, "y": 600.0, "text": "Compost", "font_size_cm": 60.0},
        check=_check_kind("text"),
        refusals=(Refusal({"x": 400.0, "y": 600.0, "text": "  "}, "text must not be empty"),),
    ),
    "create_arc": Scenario(
        call=_arc_args(),
        check=_check_kind("arc"),
        refusals=(
            Refusal(_arc_args(through_y=500.0, through_x=500.0),
                    "lie on one straight line"),
        ),
    ),
    "create_bezier": Scenario(
        call={"anchors": [[0.0, 0.0], [300.0, 300.0], [600.0, 0.0]]},
        check=_check_kind("bezier"),
        variants=(
            Variant({"anchors": [[0.0, 0.0], [600.0, 0.0]],
                     "handles_in": [[0.0, 0.0], [500.0, 80.0]],
                     "handles_out": [[100.0, 80.0], [600.0, 0.0]]}),
        ),
        refusals=(
            Refusal({"anchors": [[0.0, 0.0], [600.0, 0.0]], "handles_in": [[0.0, 0.0]]},
                    "Give one handle per anchor"),
        ),
    ),
    "set_curve_geometry": Scenario(
        setup=_an_arc,
        call=lambda bag: {"item_id": bag["arc"], "start": [1000.0, 1000.0],
                          "through": [1100.0, 1100.0], "end": [1200.0, 1000.0]},
        check=_check_kind("arc"),
        variants=(
            Variant(
                lambda bag: {"item_id": bag["bezier"],
                             "anchors": [[10.0, 10.0], [310.0, 20.0]],
                             "handles_in": [[10.0, 10.0], [260.0, 20.0]],
                             "handles_out": [[60.0, 10.0], [310.0, 20.0]]},
                setup=_a_bezier,
                check=_check_kind("bezier"),
            ),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["rect"], "start": [0.0, 0.0],
                                 "through": [10.0, 10.0], "end": [20.0, 0.0]},
                    "not an arc or a bezier curve", setup=_rect),
            Refusal(lambda bag: {"item_id": bag["arc"], "start": [600.0, 500.0],
                                 "through": [500.0, 600.0], "end": [400.0, 500.0]},
                    "already has exactly that geometry", setup=_an_arc),
        ),
    ),
    "trim_object": Scenario(
        setup=_crossed_fence,
        call=lambda bag: {"item_id": bag["fence"], "x": 650.0, "y": 500.0},
        variants=(
            Variant(lambda bag: {"item_id": bag["poly"], "x": 150.0, "y": 100.0},
                    setup=_crossed_polygon),
            Variant(lambda bag: {"item_id": bag["rect"], "x": 250.0, "y": 250.0},
                    setup=_crossed_rectangle),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["fence"], "x": 650.0, "y": 520.0},
                    "farther than 10 cm from the outline"),
            Refusal(lambda bag: {"item_id": bag["bed"], "x": 350.0, "y": 500.0},
                    "a bed or container that plants belong to", setup=_bed),
        ),
    ),
    "extend_object": Scenario(
        setup=_extendable,
        call=lambda bag: {"item_id": bag["fence"], "end": "end"},
        variants=(
            Variant(lambda bag: {"item_id": bag["fence"], "end": "start"},
                    setup=_extendable_start),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["fence"], "end": "end"},
                    "so there is nothing to extend it to", setup=_alone),
            Refusal(lambda bag: {"item_id": bag["fence"], "end": "middle"},
                    "end must be 'start' or 'end'", setup=_alone),
        ),
    ),
    "split_objects": Scenario(
        setup=_two_shapes,
        call=lambda bag: {"item_ids": [bag["rect"], bag["other"]], "x1": 300.0, "y1": 100.0,
                          "x2": 300.0, "y2": 900.0},
        variants=(
            Variant(lambda bag: {"item_ids": [bag["bed"]], "x1": 450.0, "y1": 300.0,
                                 "x2": 450.0, "y2": 700.0}, setup=_bed_cut),
        ),
        refusals=(
            Refusal(lambda bag: {"item_ids": [bag["rect"], bag["other"]], "x1": 300.0,
                                 "y1": 100.0, "x2": 300.0, "y2": 500.0},
                    "does not cross", setup=_two_shapes, redo=True),
        ),
    ),
    "offset_object": Scenario(
        setup=_rect,
        call=lambda bag: {"item_id": bag["rect"], "distance_cm": 20.0, "direction": "outward"},
        variants=(
            Variant(lambda bag: {"item_id": bag["line"], "distance_cm": 40.0,
                                 "direction": "left"}, setup=_polyline),
            Variant(lambda bag: {"item_id": bag["poly"], "distance_cm": 15.0,
                                 "direction": "outward"}, setup=_shapes),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["rect"], "distance_cm": 0.2,
                                 "direction": "outward"}, "an offset must be at least 0.5 cm"),
            Refusal(lambda bag: {"item_id": bag["rect"], "distance_cm": 20.0,
                                 "direction": "left"}, "a closed shape is offset 'outward'"),
        ),
    ),
    "fillet_corner": Scenario(
        setup=_shapes,
        call=lambda bag: {"item_id": bag["poly"], "vertex_index": 2, "radius_cm": 30.0},
        variants=(
            Variant(lambda bag: {"item_id": bag["rect"], "vertex_index": 2, "radius_cm": 25.0}),
            Variant(lambda bag: {"item_id": bag["bed"], "vertex_index": 2, "radius_cm": 40.0},
                    setup=_bed_with_plant),
            Variant(lambda bag: {"item_id": bag["line"], "vertex_index": 1, "radius_cm": 50.0},
                    setup=_polyline),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["poly"], "vertex_index": 2,
                                 "radius_cm": 5000.0}, "does not fit corner 2"),
            Refusal(lambda bag: {"item_id": bag["poly"], "vertex_index": 9, "radius_cm": 5.0},
                    "is outside 0..3"),
        ),
    ),
    "chamfer_corner": Scenario(
        setup=_shapes,
        call=lambda bag: {"item_id": bag["poly"], "vertex_index": 1, "distance_cm": 30.0},
        variants=(
            Variant(lambda bag: {"item_id": bag["rect"], "vertex_index": 3, "distance_cm": 25.0}),
            Variant(lambda bag: {"item_id": bag["bed"], "vertex_index": 0, "distance_cm": 40.0},
                    setup=_bed_with_plant),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["poly"], "vertex_index": 1,
                                 "distance_cm": 5000.0}, "does not fit corner 1"),
            Refusal(lambda bag: {"item_id": bag["line"], "vertex_index": 0, "distance_cm": 5.0},
                    "corners are its INNER vertices", setup=_polyline),
        ),
    ),
    # #826 group A: a reference point is the GENERIC_CIRCLE record plus its metadata
    "create_reference_point": Scenario(
        call={"x": 700.0, "y": 500.0, "name": "Stake A"},
        check=lambda h, _bag, result: _check_datum(h, result, None, (700.0, 500.0)),
        variants=(
            Variant(lambda bag: {"x": 300.0, "y": 355.0, "parent_id": bag["rect"],
                                 "on_contour": True},
                    setup=_rect,
                    check=lambda h, bag, result: _check_datum(h, result, bag["rect"],
                                                              (300.0, 350.0))),
        ),
        refusals=(
            Refusal({"x": 0.0, "y": 0.0, "on_contour": True}, "pass parent_id too, or"),
            Refusal(lambda bag: {"x": 0.0, "y": 0.0, "parent_id": bag["plant"]},
                    "cannot own a reference point", setup=_bed_with_plant),
        ),
    ),
    "edit_reference_point": Scenario(
        call=lambda bag: {"item_id": bag["point"], "parent_id": bag["rect"],
                          "on_contour": True},
        setup=_rect_and_datum,
        check=lambda h, bag, result: _check_datum(h, result, bag["rect"], (300.0, 350.0)),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["point"], "name": "Stake A"},
                    "already looks and sits exactly so"),
            Refusal(lambda bag: {"item_id": bag["rect"], "name": "X"},
                    "is not a reference point"),
        ),
    ),
    "scale_polygon": Scenario(
        setup=polygon,
        call=lambda bag: {"item_id": bag["poly"], "new_width_cm": 300.0,
                          "new_height_cm": 225.0, "anchor": "center"},
        check=lambda _h, _bag, result: _check_scaled_polygon(result),
        variants=(
            Variant(lambda bag: {"item_id": bag["poly"], "new_width_cm": 260.0,
                                 "anchor": "middle_left"}, setup=_equal_polygon,
                    check=_check_equal_followed),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["rect"], "new_width_cm": 300.0},
                    "not a polygon", setup=_rect),
            Refusal(lambda bag: {"item_id": bag["poly"]},
                    "at least one of new_width_cm or new_height_cm"),
        ),
    ),
}


def _check_scaled_polygon(result: Result) -> None:
    value = result.value()
    assert value["action"] == "resize"
    assert value["width"] == 300.0 and value["height"] == 225.0
