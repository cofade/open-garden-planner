"""Parity scenarios: layers (``agent_api/tools/layers.py``)."""

from __future__ import annotations

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import bed, layer_ids, new_layer, plant, rectangle

UNKNOWN = "00000000-0000-0000-0000-000000000000"


def _two_layers(h: Harness, bag: Bag) -> None:
    new_layer(h, bag)
    bag["layers"] = layer_ids(h)


def _object_and_layer(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)
    new_layer(h, bag, name="Paths")
    bag["first"] = layer_ids(h)[-1]


def _garden_on_first_layer(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    plant(h, bag)
    new_layer(h, bag, name="Paths")
    bag["first"] = layer_ids(h)[-1]


def _only_layer(h: Harness, bag: Bag) -> None:
    bag["only"] = layer_ids(h)[0]


def _check_list(h: Harness, bag: Bag, result: Result) -> None:
    layers = result.value()
    assert len(layers) == 2 and layers[0]["layer_id"] == bag["layer"]


def _check_active(h: Harness, bag: Bag, result: Result) -> None:
    assert str(h.scene.active_layer.id) == bag["first"]


def _check_order(h: Harness, bag: Bag, result: Result) -> None:
    assert layer_ids(h) == bag["layers"][::-1]


SCENARIOS: dict[str, Scenario] = {
    "list_layers": Scenario(call={}, setup=_two_layers, check=_check_list),
    "create_layer": Scenario(
        call={"name": "Vegetables"},
        refusals=(Refusal({"name": "   "}, "at least one character"),),
    ),
    "rename_layer": Scenario(
        setup=_two_layers,
        call=lambda bag: {"layer_id": bag["layer"], "name": "Herbs"},
        refusals=(
            Refusal(lambda bag: {"layer_id": bag["layer"], "name": "Beds"}, "already"),
            Refusal({"layer_id": UNKNOWN, "name": "Herbs"}, "No layer with id"),
        ),
    ),
    "delete_layer": Scenario(
        setup=_object_and_layer,
        call=lambda bag: {"layer_id": bag["first"]},
        variants=(
            Variant(lambda bag: {"layer_id": bag["first"]}, setup=_garden_on_first_layer),
        ),
        refusals=(
            Refusal(lambda bag: {"layer_id": bag["only"]}, "only", setup=_only_layer),
            Refusal({"layer_id": UNKNOWN}, "No layer with id"),
        ),
    ),
    "set_active_layer": Scenario(
        setup=_object_and_layer,
        call=lambda bag: {"layer_id": bag["first"]},
        check=_check_active,
        refusals=(Refusal({"layer_id": UNKNOWN}, "No layer with id"),),
    ),
    "set_layer_property": Scenario(
        setup=_two_layers,
        call=lambda bag: {"layer_id": bag["layer"], "opacity": 0.5},
        variants=(
            Variant(lambda bag: {"layer_id": bag["layer"], "locked": True}),
            Variant(lambda bag: {"layer_id": bag["layer"], "visible": False}),
        ),
        refusals=(
            Refusal(lambda bag: {"layer_id": bag["layer"]}, "nothing to change"),
            Refusal(
                lambda bag: {"layer_id": bag["layer"], "visible": False, "opacity": 0.5},
                "exactly ONE",
            ),
            Refusal(lambda bag: {"layer_id": bag["layer"], "opacity": 2.0}, "opacity"),
        ),
    ),
    "reorder_layers": Scenario(
        setup=_two_layers,
        # list_layers lists top first; reorder_layers takes bottom to top, so the
        # listed order handed back unchanged turns the stack over.
        call=lambda bag: {"layer_ids": bag["layers"]},
        check=_check_order,
        refusals=(
            Refusal(lambda bag: {"layer_ids": bag["layers"][::-1]}, "already"),
            Refusal(lambda bag: {"layer_ids": bag["layers"][:1]}, "must list EVERY layer"),
        ),
    ),
    "set_object_layer": Scenario(
        setup=_object_and_layer,
        call=lambda bag: {"item_id": bag["rect"], "layer_id": bag["layer"]},
        variants=(
            Variant(lambda bag: {"item_id": bag["bed"], "layer_id": bag["layer"]},
                    setup=_garden_on_first_layer),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["rect"], "layer_id": bag["first"]}, "already"),
            Refusal(lambda bag: {"item_id": UNKNOWN, "layer_id": bag["layer"]}, "No object with id"),
        ),
    ),
}
