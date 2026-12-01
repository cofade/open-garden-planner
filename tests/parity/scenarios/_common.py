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


# --- #825: constrained objects and group members ----------------------------------


def locked_rect(h: Harness, bag: Bag) -> None:
    """A rectangle locked in place (a FIXED constraint), ``bag["rect"]``."""
    rectangle(h, bag)
    h.setup("lock_object_position", {"item_id": bag["rect"]})


def locked_partner(h: Harness, bag: Bag) -> None:
    """``constrained_pair`` with ``b`` locked: a move of ``a`` cannot keep the distance."""
    constrained_pair(h, bag)
    h.setup("lock_object_position", {"item_id": bag["b"]})


def equal_pair(h: Harness, bag: Bag) -> None:
    """Two rectangles of one width held EQUAL by their top edges (``a`` and ``b``)."""
    rectangle(h, bag, "a", x=300.0, y=300.0)
    rectangle(h, bag, "b", x=700.0, y=300.0)
    h.setup("add_constraint", {
        "constraint_type": "EQUAL", "a_item_id": bag["a"], "a_anchor_type": "EDGE_TOP",
        "b_item_id": bag["b"], "b_anchor_type": "EDGE_TOP",
    })


def coincident_pair(h: Harness, bag: Bag) -> None:
    """``a``'s corner 1 on ``b``'s corner 0: a turn of ``a`` carries ``b`` along."""
    rectangle(h, bag, "a", x=300.0, y=300.0)
    rectangle(h, bag, "b", x=700.0, y=300.0)
    h.setup("add_constraint", {
        "constraint_type": "COINCIDENT", "a_item_id": bag["a"], "a_anchor_type": "CORNER",
        "a_anchor_index": 1, "b_item_id": bag["b"], "b_anchor_type": "CORNER",
        "b_anchor_index": 0,
    })


def parallel_pair(h: Harness, bag: Bag) -> None:
    """``a``'s top edge PARALLEL to ``b``'s: the rotation handle refuses to turn ``a``."""
    rectangle(h, bag, "a", x=300.0, y=300.0)
    rectangle(h, bag, "b", x=700.0, y=300.0)
    h.setup("add_constraint", {
        "constraint_type": "PARALLEL", "a_item_id": bag["a"], "a_anchor_type": "EDGE_TOP",
        "b_item_id": bag["b"], "b_anchor_type": "EDGE_TOP",
    })


def held_polygon(h: Harness, bag: Bag) -> None:
    """A polygon (``poly``) whose centre is held 600 cm from a rectangle (``rect``)."""
    polygon(h, bag)
    rectangle(h, bag, "rect", x=800.0, y=175.0)
    hold_distance(h, bag["poly"], bag["rect"])


def corner_held_polygon(h: Harness, bag: Bag) -> None:
    """A polygon (``poly``) whose corner 0 is held HORIZONTAL to a rectangle's centre
    (``rect``): a write to another vertex keeps it, a move of corner 0 off its line is
    one the GUI's vertex drag would bend."""
    polygon(h, bag)
    rectangle(h, bag, "rect", x=800.0, y=100.0)
    h.setup("add_constraint", {
        "constraint_type": "HORIZONTAL", "a_item_id": bag["poly"], "a_anchor_type": "CORNER",
        "a_anchor_index": 0, "b_item_id": bag["rect"],
    })


def grouped_pair(h: Harness, bag: Bag) -> None:
    """A table (``a``) and a bench plant (``bench``) grouped (``group``), the group turned
    20 degrees: the members' own edits (the drill-down) happen in a turned frame."""
    rectangle(h, bag, "a", x=300.0, y=300.0)
    plant(h, bag, "bench", x=600.0, y=320.0)
    grouped = h.setup("group_objects", {"item_ids": [bag["a"], bag["bench"]]})
    bag["group"] = grouped["created_ids"][0]
    h.setup("rotate_object", {"item_id": bag["group"], "angle": 20.0})


def locked_group(h: Harness, bag: Bag) -> None:
    """``grouped_pair`` with the group locked: a member may not move (FR-DRILL-02)."""
    grouped_pair(h, bag)
    h.setup("lock_object_position", {"item_id": bag["group"]})
