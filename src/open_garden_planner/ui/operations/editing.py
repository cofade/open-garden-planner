"""Copy, paste, duplicate, arrays, mirror, boolean, find and replace (#832, ADR-084).

Every user action that copies or repeats objects, reflects them, combines shapes or
replaces a species is ONE operation here. Each comes as a pair, the way ``delete_object``
and ``delete_items`` do (``ui/operations/objects.py``):

* a SHARED BODY (``duplicate_items``, ``copy_items``, ``linear_array_items``, ...) that
  takes live scene items and does the work. The canvas calls it with its selection, so
  the GUI keeps every object kind it can copy today (construction lines, arcs, background
  images are not addressable by an agent but are by a selection);
* the OPERATION (``duplicate_objects``, ``copy_objects``, ...) that takes ids, resolves
  them with the agent's refusal rules (a group member, a journal pin, a locked layer),
  checks the values against the ranges of the GUI's dialogs, and calls the body.

Dialogs stay in the GUI: a dialog's answer is a parameter here (the array dialogs' numbers,
the mirror tool's Copy or Move, the boolean preview's confirmation, the Delete Bed question
``contained_plants``). Nothing here reads the selection or opens a window.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from open_garden_planner.core.object_types import is_plant_parent_type
from open_garden_planner.core.operations import OperationRefused, operation
from open_garden_planner.ui.canvas.clipboard_operations import (
    _new_item_ids,
    _normalized_copy_forest,
    _offset_item_dict,
    _strip_item_ids,
    _with_house_ridges,
)
from open_garden_planner.ui.operations.resolve import (
    object_type_name,
    resolve_item,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from open_garden_planner.core.commands import Command
    from open_garden_planner.ui.operations.context import OpContext


# --------------------------------------------------------------------------- shared helpers


def _item_list(ctx: OpContext, item_ids: Any, parameter: str = "item_ids") -> list[Any]:
    """Resolve a list of object ids: not empty, no repeats, each an object a write may touch.

    The list rules are private to this module on purpose: a sibling issue builds its own
    list tools, and one shared resolver for both would couple their refusal sentences.
    """
    if not isinstance(item_ids, list) or not all(isinstance(i, str) for i in item_ids):
        raise OperationRefused(
            "not_a_list",
            f"{parameter} must be a list of object id strings (from list_objects).",
        )
    if not item_ids:
        raise OperationRefused(
            "empty_list", f"{parameter} is empty; pass at least one object id."
        )
    if len(set(item_ids)) != len(item_ids):
        raise OperationRefused(
            "repeated_id", f"{parameter} names the same object more than once; list each id once."
        )
    return [resolve_item(ctx, item_id) for item_id in item_ids]


def _ids_of(items: list[Any]) -> list[str]:
    return [str(item.item_id) for item in items if getattr(item, "item_id", None) is not None]


def _describe(item: Any) -> str:
    """``"<name> (TYPE)"`` for a refusal sentence."""
    name = getattr(item, "name", None) or ""
    kind = object_type_name(item)
    return f"{name!r} ({kind})" if name else kind


def _serialize(item: Any) -> dict[str, Any] | None:
    from open_garden_planner.core.project import ProjectManager

    return ProjectManager._serialize_item(item)


def _deserialize(record: dict[str, Any]) -> Any:
    from open_garden_planner.core.project import ProjectManager

    return ProjectManager._deserialize_item(record)


def _uncopyable(items: list[Any]) -> list[Any]:
    """The items the serializer cannot copy (a group member, or a kind it does not know)."""
    return [item for item in items if _serialize(item) is None]


def _require_copyable(items: list[Any], tool: str) -> None:
    """Refuse, naming each one, when any of ``items`` cannot be serialized."""
    bad = _uncopyable(items)
    if bad:
        names = ", ".join(_describe(item) for item in bad)
        raise OperationRefused(
            "not_copyable",
            f"{tool} cannot copy {names}: that kind of object is not copyable. "
            "Leave it out of item_ids.",
        )


def restore_layer_id(scene: Any, item: Any, record: dict[str, Any]) -> None:
    """Apply a copied record's ``layer_id`` (if any) onto ``item``.

    The id can outlive its source: pasting after File > New (fresh layer ids), or into
    another plan, leaves an id that no longer resolves. Applying it blindly would give
    the copy a dangling ``layer_id`` (invisible to the layer's visibility and lock, and
    written to disk as an orphan). It is applied only when it still resolves in
    ``scene``; otherwise the active layer, else none.
    """
    import contextlib
    from uuid import UUID

    from open_garden_planner.ui.canvas.items import GardenItemMixin

    if not isinstance(item, GardenItemMixin):
        return
    layer_id_str = record.get("layer_id")
    resolved: UUID | None = None
    if layer_id_str:
        with contextlib.suppress(ValueError, TypeError):
            candidate = UUID(layer_id_str)
            if scene is not None and scene.get_layer_by_id(candidate) is not None:
                resolved = candidate
    if resolved is None and scene is not None and scene.active_layer is not None:
        resolved = scene.active_layer.id
    item.layer_id = resolved


def with_plant_children(scene: Any, items: list[Any]) -> list[Any]:
    """``items`` plus the plants of any plant-parent among them, sorted bottom to top.

    The children of a selected bed, container or trellis travel with it (only top-level
    ones: a plant inside a group goes with its group). The sort by stacking order makes a
    paste recreate the same relative order, because ``CreateItemsCommand`` adds items in
    list order and each ``addItem`` ranks a new item above the ones already added (#338).
    """
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    selected = list(items)
    selected_ids = {item.item_id for item in selected if isinstance(item, GardenItemMixin)}
    for item in list(selected):
        if isinstance(item, GardenItemMixin) and is_plant_parent_type(item.object_type):
            for child_id in item.child_item_ids:
                if child_id not in selected_ids:
                    child = scene.find_item_by_id(child_id)
                    if child is not None and child.parentItem() is None:
                        selected.append(child)
                        selected_ids.add(child_id)
    selected.sort(key=lambda item: item.zValue())
    return selected


def _records_of(scene: Any, items: list[Any]) -> tuple[list[dict[str, Any]], int]:
    """The serialized copies of ``items`` (children of plant-parents included) and how
    many of those could not be serialized."""
    records: list[dict[str, Any]] = []
    dropped = 0
    for item in with_plant_children(scene, items):
        record = _serialize(item)
        if record:
            records.append(record)
        else:
            dropped += 1
    return records, dropped


@dataclass
class CopiesOutcome:
    """What a paste, a duplicate or an array put into the plan.

    Attributes:
        items: The new objects the user asked for (a roof ridge built beside a copied
            house is not listed; it is created in the same step).
        command: The one command that ran.
    """

    items: list[Any]
    command: Command
    constraints_added: int = 0
    extra: dict[str, Any] = field(default_factory=dict)


def _create_copies(
    ctx: OpContext,
    records: list[dict[str, Any]],
    dx: float,
    dy: float,
    label: str,
) -> CopiesOutcome:
    """Build the objects of ``records`` offset by ``(dx, dy)`` and add them as ONE step.

    New ids everywhere (links among the copied objects are remapped through the whole
    tree, links to objects that were not copied are dropped), each copy's layer restored,
    a fresh roof ridge built for every copied house, then one ``CreateItemsCommand``.
    """
    from open_garden_planner.core.commands import CreateItemsCommand

    scene = ctx.scene
    new_ids = _new_item_ids(records)
    created_items: list[Any] = []
    for record in records:
        # Offset the geometry, then strip the ids so new UUIDs are minted (AUD-002).
        copy = _strip_item_ids(_offset_item_dict(record, dx, dy), new_ids)
        item = _deserialize(copy)
        if item:
            restore_layer_id(scene, item, copy)
            created_items.append(item)
    if not created_items:
        raise OperationRefused(
            "nothing_created", "None of the copied objects could be rebuilt; nothing was added."
        )
    created = _with_house_ridges(created_items)
    if not created:
        # A lone ROOF_RIDGE is derived geometry and is dropped with its owner link:
        # reporting a paste and pushing an empty step would both lie.
        raise OperationRefused(
            "ridge_only",
            "A roof ridge belongs to its house and cannot be copied alone; copy the house "
            "and its ridge is rebuilt with it.",
        )
    command = CreateItemsCommand(scene, created, label)
    ctx.command_manager.execute(command)
    return CopiesOutcome(items=created_items, command=command)


def _finite(name: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise OperationRefused("not_a_number", f"{name} must be a finite number of centimetres.")
    return float(value)


# --------------------------------------------------------------------------- duplicate


def duplicate_items(ctx: OpContext, items: list[Any], dx: float, dy: float) -> CopiesOutcome:
    """Duplicate ``items`` (and the plants of any bed among them) as ONE undo step.

    The body of Edit > Duplicate and of ``duplicate_objects``. The clipboard is not
    touched. Objects the serializer cannot copy are left out (the GUI's behaviour); the
    agent's operation refuses them first.

    Raises:
        OperationRefused: nothing could be copied.
    """
    from open_garden_planner.ui.guild_copy import copy_guild_records

    records, _dropped = _records_of(ctx.scene, items)
    if not records:
        raise OperationRefused("nothing_copyable", "Nothing to duplicate: none of the objects is copyable.")
    records = _normalized_copy_forest(copy_guild_records(ctx.scene, records))
    return _create_copies(ctx, records, dx, dy, "duplicated objects")


@operation(domain="editing", effect="plan_write", gate="write_token")
def duplicate_objects(
    ctx: OpContext, *, item_ids: list[str], dx: float = 20.0, dy: float = 20.0
) -> dict[str, Any]:
    """Duplicate objects as ONE undo step; the copies sit ``(dx, dy)`` cm from the originals.

    The same steps as Edit > Duplicate (Ctrl+D): new ids, the layer kept, the plants of a
    duplicated bed copied with it and re-linked to the copy, a fresh roof ridge for every
    copied house, guild membership remapped. The in-app clipboard is not touched. The
    offset is NOT cumulative: duplicating twice with the same offset stacks two copies on
    the same spot.
    """
    dx, dy = _finite("dx", dx), _finite("dy", dy)
    items = _item_list(ctx, item_ids)
    _require_copyable(items, "duplicate_objects")
    outcome = duplicate_items(ctx, items, dx, dy)
    return {
        "action": "duplicate_objects",
        "item_ids": _ids_of(outcome.items),
        "count": len(outcome.items),
        "undo_description": outcome.command.description,
    }


# --------------------------------------------------------------------------- copy, cut


@dataclass
class ClipboardOutcome:
    """What copy or cut stored: how many top-level objects and how many were dropped."""

    stored: int
    dropped: int
    command: Command | None = None


def _clipboard_records(ctx: OpContext, items: list[Any]) -> tuple[list[dict[str, Any]], int]:
    records, dropped = _records_of(ctx.scene, items)
    return _normalized_copy_forest(records), dropped


def _store_clipboard(ctx: OpContext, records: list[dict[str, Any]]) -> None:
    from open_garden_planner.ui.guild_copy import scene_guild_member_ids

    view = ctx.view
    view._clipboard_guild_members = scene_guild_member_ids(ctx.scene)
    view._clipboard = records


def copy_items(ctx: OpContext, items: list[Any]) -> ClipboardOutcome:
    """Fill the app's clipboard with ``items`` (and the plants of any bed among them).

    The body of Edit > Copy and of ``copy_objects``. The clipboard is the app's own list,
    not the system clipboard; nothing in the plan changes.

    Raises:
        OperationRefused: nothing was copyable; the clipboard keeps what it held.
    """
    records, dropped = _clipboard_records(ctx, items)
    if not records:
        raise OperationRefused("nothing_copyable", "Nothing to copy: none of the objects is copyable.")
    _store_clipboard(ctx, records)
    return ClipboardOutcome(stored=len(records), dropped=dropped)


@operation(
    domain="editing",
    effect="view",
    gate="write_token",
    undo="not_undoable",
    reason="It fills the in-app clipboard and changes nothing in the plan.",
)
def copy_objects(ctx: OpContext, *, item_ids: list[str]) -> dict[str, Any]:
    """Copy objects into the app's clipboard, exactly as Edit > Copy does.

    The plants of a copied bed, container or trellis travel with it, in stacking order. A
    second call replaces the clipboard. ``paste_objects`` pastes it.
    """
    items = _item_list(ctx, item_ids)
    outcome = copy_items(ctx, items)
    return {
        "action": "copy_objects",
        "stored": outcome.stored,
        "dropped": outcome.dropped,
        "undo_description": None,
    }


def cut_items(
    ctx: OpContext,
    items: list[Any],
    *,
    delete_contained_plants: bool,
    note_commands: Callable[[list[Any]], list[Command]] | None = None,
) -> ClipboardOutcome:
    """Copy ``items`` to the clipboard, then delete them as ONE undo step.

    The body of Edit > Cut and of ``cut_objects``. The records are made before anything
    changes and the clipboard is filled only after the delete went through, so a refusal
    leaves both the plan and the clipboard as they were.
    """
    from open_garden_planner.ui.operations.objects import delete_items

    records, dropped = _clipboard_records(ctx, items)
    if not records:
        raise OperationRefused("nothing_copyable", "Nothing to cut: none of the objects is copyable.")
    outcome = delete_items(
        ctx, items, delete_contained_plants=delete_contained_plants, note_commands=note_commands
    )
    _store_clipboard(ctx, records)
    return ClipboardOutcome(stored=len(records), dropped=dropped, command=outcome.command)


@operation(domain="editing", effect="plan_write", gate="write_token")
def cut_objects(
    ctx: OpContext, *, item_ids: list[str], contained_plants: str = "keep"
) -> dict[str, Any]:
    """Copy objects into the app's clipboard and delete them, as ONE undo step.

    Edit > Cut: the copy of ``copy_objects`` followed by the delete of ``delete_object``
    (the objects' linked roof ridges and constraints go with them, in the same step).
    ``contained_plants`` answers the "Delete Bed" question of the GUI for a bed that holds
    plants: ``"keep"`` detaches the plants and leaves them in the plan, ``"delete"``
    deletes them too. The clipboard holds the bed WITH its plants either way. Undo
    restores the objects; it does not empty the clipboard (a clipboard is not plan data).
    """
    if contained_plants not in ("keep", "delete"):
        raise OperationRefused(
            "bad_contained_plants",
            f"contained_plants must be 'keep' or 'delete', not {contained_plants!r}.",
        )
    items = _item_list(ctx, item_ids)
    outcome = cut_items(ctx, items, delete_contained_plants=contained_plants == "delete")
    command = outcome.command
    return {
        "action": "cut_objects",
        "stored": outcome.stored,
        "dropped": outcome.dropped,
        "undo_description": command.description if command is not None else None,
    }


# --------------------------------------------------------------------------- paste


def paste_clipboard(ctx: OpContext, dx: float, dy: float) -> CopiesOutcome:
    """Paste the app's clipboard offset by ``(dx, dy)`` as ONE undo step.

    The body of Edit > Paste and of ``paste_objects``.

    Raises:
        OperationRefused: the clipboard is empty, or holds only a roof ridge.
    """
    from open_garden_planner.ui.guild_copy import copy_guild_records

    view = ctx.view
    clipboard = getattr(view, "_clipboard", None)
    if not clipboard:
        raise OperationRefused(
            "clipboard_empty",
            "The clipboard is empty. Call copy_objects (or cut_objects) first; the "
            "clipboard is the app's own, not the system clipboard.",
        )
    records = _normalized_copy_forest(
        copy_guild_records(
            ctx.scene, clipboard, getattr(view, "_clipboard_guild_members", None)
        )
    )
    return _create_copies(ctx, records, dx, dy, "pasted objects")


@operation(domain="editing", effect="plan_write", gate="write_token")
def paste_objects(ctx: OpContext, *, dx: float = 20.0, dy: float = 20.0) -> dict[str, Any]:
    """Paste the app's clipboard as ONE undo step, ``(dx, dy)`` cm from where it was copied.

    Edit > Paste: new ids, the layer kept (or the active layer when the copied one is
    gone), plants re-linked to their copied bed, a fresh roof ridge for every copied house.
    The clipboard stays filled, and the offset is NOT cumulative: pasting twice puts both
    copies on the same spot.
    """
    dx, dy = _finite("dx", dx), _finite("dy", dy)
    outcome = paste_clipboard(ctx, dx, dy)
    return {
        "action": "paste_objects",
        "item_ids": _ids_of(outcome.items),
        "count": len(outcome.items),
        "undo_description": outcome.command.description,
    }
