"""Parity scenarios: geometry (``agent_api/tools/geometry.py``)."""

from __future__ import annotations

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
}
