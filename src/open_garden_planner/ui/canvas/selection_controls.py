"""The two operations that ARE the selection: read it and set it by id (#824, ADR-084).

``ui/operations`` never reads or writes the selection (``tests/unit/test_ui_operations_
contract.py``): an operation that acts on objects receives their ids. ``get_selection`` and
``set_selection`` are the exception by their purpose, so the selection accessors live HERE,
in the canvas package, and only ``ui/operations/view_state.py`` may import this module
(a test pins that). Setting is built from the pieces of ``select_by_id``, the one path from
ids to the canvas selection (``click_target``: a member selects its outermost group;
``is_selectable``: an object on a locked layer stays unselected; ``replace_selection``), and
adds the answer an agent needs: what ended up selected, and why an id did not. It resolves
every id from ONE pass over the scene, because ``select_by_ids`` rescans the scene for each
id, which is quadratic for a long list.

Nothing here is an undo step: a selection is not part of the plan.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from PyQt6.QtWidgets import QGraphicsItem

from open_garden_planner.ui.canvas.select_by_id import (
    click_target,
    is_selectable,
    replace_selection,
)

#: The reasons an id was named and not selected.
NOT_FOUND = "not_found"
LOCKED_LAYER = "locked_layer"
NOT_SELECTABLE = "not_selectable"


@dataclass
class SelectionOutcome:
    """What ``select_ids`` did.

    Attributes:
        selected: The canvas items that are selected now, in the order of the ids that
            named them.
        skipped: ``(requested id, reason)`` for each id that selected nothing.
        substituted: ``(requested id, selected group id)`` for each id whose object is a
            group member: selecting it selects the outermost group.
    """

    selected: list[QGraphicsItem] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    substituted: list[tuple[str, str]] = field(default_factory=list)


def _id_text(item: Any) -> str:
    return str(getattr(item, "item_id", ""))


def selected_item_ids(scene: Any) -> list[str]:
    """The ids of the selected canvas objects, sorted, each once."""
    return sorted({_id_text(item) for item in scene.selectedItems() if _id_text(item)})


def select_ids(scene: Any, item_ids: list[str]) -> SelectionOutcome:
    """Make the objects named by ``item_ids`` (canonical UUID text) the selection.

    An empty list clears the selection. Ids that name nothing selectable are skipped with
    a reason, and when NO id selects anything the selection is cleared, so what the
    result says is selected is the whole selection, never "the old one plus nothing".
    """
    outcome = SelectionOutcome()
    if not item_ids:
        replace_selection(scene, [])
        return outcome
    by_id: dict[str, QGraphicsItem] = {}
    for item in scene.items():
        text = _id_text(item)
        if text:
            by_id.setdefault(text.lower(), item)
    chosen: dict[int, QGraphicsItem] = {}
    for requested in item_ids:
        item = by_id.get(requested.lower())
        if item is None:
            outcome.skipped.append((requested, NOT_FOUND))
            continue
        target = click_target(item)
        if not is_selectable(target):
            outcome.skipped.append((requested, _why_not_selectable(scene, target)))
            continue
        if target is not item:
            outcome.substituted.append((requested, _id_text(target)))
        chosen.setdefault(id(target), target)
    outcome.selected = list(chosen.values())
    replace_selection(scene, outcome.selected)  # an empty list clears
    return outcome


def _why_not_selectable(scene: Any, item: QGraphicsItem) -> str:
    layer_id = getattr(item, "layer_id", None)
    if layer_id:
        try:
            layer = scene.get_layer_by_id(layer_id)
        except (RuntimeError, ValueError):
            layer = None
        if layer is not None and getattr(layer, "locked", False):
            return LOCKED_LAYER
    return NOT_SELECTABLE


def canonical_id(text: str) -> str | None:
    """The canonical (lower-case, dashed) UUID text, or ``None`` when ``text`` is none."""
    try:
        return str(UUID(text))
    except (ValueError, AttributeError, TypeError):
        return None
