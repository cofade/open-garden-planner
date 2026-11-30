"""Set-up helpers shared by the parity scenario modules (G5, #814).

Every helper reaches the plan through a real tool call (``Harness.setup``), so a
scenario's starting state is one an agent could have built.
"""

from __future__ import annotations

from typing import Any

from tests.parity.harness import Harness

Bag = dict[str, Any]


def layer_ids(h: Harness) -> list[str]:
    """The plan's layer ids, top of the stack first (``list_layers``)."""
    return [layer["layer_id"] for layer in h.setup("list_layers")]


def new_layer(h: Harness, bag: Bag, key: str = "layer", name: str = "Beds") -> str:
    layer_id = h.setup("create_layer", {"name": name})["layer_id"]
    bag[key] = layer_id
    return str(layer_id)


def make(h: Harness, bag: Bag, key: str, **args: Any) -> str:
    """Create an object with ``create_object``; store its id in ``bag[key]``."""
    item_id = h.setup("create_object", args)["item_id"]
    bag[key] = item_id
    return str(item_id)


def bed(h: Harness, bag: Bag, key: str = "bed", x: float = 500.0, y: float = 500.0) -> str:
    return make(h, bag, key, object_type="RAISED_BED", x=x, y=y, width=300.0, height=200.0)


def plant(
    h: Harness, bag: Bag, key: str = "plant", species: str = "Tomato",
    x: float = 500.0, y: float = 500.0,
) -> str:
    return make(h, bag, key, object_type="PERENNIAL", x=x, y=y, radius=20.0, species=species)


def rectangle(h: Harness, bag: Bag, key: str = "rect", x: float = 300.0, y: float = 300.0) -> str:
    return make(h, bag, key, object_type="GENERIC_RECTANGLE", x=x, y=y, width=200.0, height=100.0)


def constrained_pair(h: Harness, bag: Bag) -> None:
    """Two rectangles held 400 cm apart by a distance constraint (``bag["a"]``, ``bag["b"]``,
    the constraint's id in ``bag["constraint"]``).

    Made with ``add_constraint`` (#819), the tool an agent would use. The centres are
    already 400 cm apart, so nothing moves: the set-up is the two rectangles as created
    plus the constraint, which ``snapshot_dict`` reports and every undo assertion compares.
    """
    rectangle(h, bag, "a", x=300.0, y=300.0)
    rectangle(h, bag, "b", x=700.0, y=300.0)
    added = h.setup("add_constraint", {
        "constraint_type": "DISTANCE", "a_item_id": bag["a"], "b_item_id": bag["b"],
        "value": 400.0,
    })
    assert added["moved_item_ids"] == [], "the pair was set up to need no move"
    bag["constraint"] = added["constraint_id"]
    assert h.plan().get("constraints"), "the constraint is not in the snapshot"


def hold_distance(h: Harness, a: str, b: str) -> str:
    """A DISTANCE constraint between the centres of ``a`` and ``b`` at the distance they
    already have, made with ``add_constraint`` (#819) so nothing moves; its id."""
    measured = h.setup("measure_distance", {"id_a": a, "id_b": b})
    added = h.setup("add_constraint", {
        "constraint_type": "DISTANCE", "a_item_id": a, "b_item_id": b,
        "value": measured["distance_cm"],
    })
    assert added["moved_item_ids"] == [], "the constraint was set up to need no move"
    return str(added["constraint_id"])


def polygon(h: Harness, bag: Bag, key: str = "poly") -> str:
    return make(
        h, bag, key, object_type="GENERIC_POLYGON",
        points=[[100.0, 100.0], [300.0, 100.0], [300.0, 250.0], [100.0, 250.0]],
    )
