"""Parity scenarios: geometry (``agent_api/tools/geometry.py``)."""

from __future__ import annotations

from collections.abc import Callable

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import bed, constrained_pair, make, plant, polygon, rectangle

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


SCENARIOS: dict[str, Scenario] = {
    "get_geometry": Scenario(
        setup=_rect,
        call=lambda bag: {"item_id": bag["rect"]},
        check=_check_geometry,
        refusals=(Refusal({"item_id": UNKNOWN}, NO_OBJECT, redo=True),),
    ),
    "resize_object": Scenario(
        setup=_shapes,
        call=lambda bag: {"item_id": bag["rect"], "width": 320.0},
        variants=(
            Variant(lambda bag: {"item_id": bag["bed"], "width": 500.0, "height": 300.0},
                    setup=_bed_with_plant),
            Variant(lambda bag: {"item_id": bag["plant"], "radius": 35.0}, setup=_bed_with_plant),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["poly"], "width": 320.0},
                    "which has no width/height box, so resize_object cannot resize it"),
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
        ),
        refusals=(
            Refusal({"item_id": UNKNOWN, "angle": 30.0}, NO_OBJECT),
            Refusal(lambda bag: {"item_id": bag["a"], "angle": 30.0},
                    "rotate_object does not support constrained objects",
                    setup=constrained_pair),
        ),
    ),
    "set_vertex": Scenario(
        setup=_shapes,
        call=lambda bag: {"item_id": bag["poly"], "index": 0, "x": 80.0, "y": 90.0},
        refusals=(
            Refusal(lambda bag: {"item_id": bag["poly"], "index": 99, "x": 1.0, "y": 1.0},
                    "set vertex index 99 is outside the valid range 0..3"),
        ),
    ),
    "add_vertex": Scenario(
        setup=_shapes,
        call=lambda bag: {"item_id": bag["poly"], "index": 1, "x": 200.0, "y": 60.0},
        variants=(
            Variant(lambda bag: {"item_id": bag["line"], "index": 1, "x": 150.0, "y": 150.0},
                    setup=_polyline),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["poly"], "index": 99, "x": 1.0, "y": 1.0},
                    "add vertex index 99 is outside the valid range 0..4"),
        ),
    ),
    "delete_vertex": Scenario(
        setup=_shapes,
        call=lambda bag: {"item_id": bag["poly"], "index": 0},
        variants=(Variant(lambda bag: {"item_id": bag["line"], "index": 1}, setup=_polyline),),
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
}
