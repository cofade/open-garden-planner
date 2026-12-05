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

from PyQt6.QtCore import QPointF

from open_garden_planner.core import array_layout
from open_garden_planner.core.commands import (
    ArrayAlongPathCommand,
    CircularArrayCommand,
    GridArrayCommand,
    LinearArrayCommand,
)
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
    resolve_ids,
    resolve_item,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from uuid import UUID

    from open_garden_planner.core.commands import Command
    from open_garden_planner.ui.operations.context import OpContext


# --------------------------------------------------------------------------- shared helpers


def _item_list(
    ctx: OpContext,
    item_ids: Any,
    *,
    tool: str,
    resolver: Callable[[OpContext, str], Any] | None = None,
) -> list[Any]:
    """Resolve a list of object ids through the ONE shared list rule, ``resolve_ids``.

    Two spellings of one UUID are one object (``repeated_id``); the codes are the same in
    every list tool of every domain (package-2 review). Arcs, bezier curves and helper
    lines and circles are found too, as the GUI's selection takes them; a body that
    cannot handle a kind refuses it by its own code (``not_mirrorable``, ...).
    """
    return resolve_ids(ctx, item_ids, tool=tool, resolver=resolver, include_curves=True)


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


def effective_layer_id(scene: Any, record: dict[str, Any]) -> UUID | None:
    """The layer a copied record's item will land on.

    The SAVED layer when it still resolves; the active layer when the id is missing,
    stale or from another plan (the one rule ``restore_layer_id`` applies and the paste
    preflight checks, #1174 review P0).
    """
    import contextlib
    from uuid import UUID

    layer_id_str = record.get("layer_id")
    resolved: UUID | None = None
    if layer_id_str:
        with contextlib.suppress(ValueError, TypeError):
            candidate = UUID(str(layer_id_str))
            if scene is not None and scene.get_layer_by_id(candidate) is not None:
                resolved = candidate
    if resolved is None and scene is not None and scene.active_layer is not None:
        resolved = scene.active_layer.id
    return resolved


def restore_layer_id(
    scene: Any, item: Any, record: dict[str, Any], *, check_locked: bool = True
) -> None:
    """Apply a copied record's EFFECTIVE layer onto ``item``, or refuse a locked one.

    The id can outlive its source: pasting after File > New (fresh layer ids), or into
    another plan, leaves an id that no longer resolves. Applying it blindly would give
    the copy a dangling ``layer_id`` (invisible to the layer's visibility and lock, and
    written to disk as an orphan). It is applied only when it still resolves in
    ``scene``; otherwise the active layer, else none.

    ``check_locked`` is Paste's guard (the owner's decision of 2026-12-02): Duplicate
    keeps its old behaviour, so its copy builder passes ``check_locked=False``. When it
    is on, ``layer_locked`` refuses an EFFECTIVE destination layer that is locked:
    checking only the recorded id let a stale id fall back onto a locked active layer
    (#1174 review P0).
    """
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    if not isinstance(item, GardenItemMixin):
        return
    resolved = effective_layer_id(scene, record)
    if check_locked and resolved is not None:
        layer = scene.get_layer_by_id(resolved)
        if layer is not None and layer.locked:
            raise OperationRefused(
                "layer_locked",
                f"The layer {layer.name!r} is locked; unlock it with "
                "set_layer_property(layer_id, locked=False) before pasting objects.",
            )
    item.layer_id = resolved


def _require_recorded_layers_unlocked(
    scene: Any, records: list[dict[str, Any]]
) -> None:
    """Refuse a copied record whose SAVED layer still resolves to a locked layer (#1174).

    The first half of the paste check, run before anything is deserialized: a copy of
    an arc, a bezier or a shape from a locked layer keeps that layer, so it must not be
    pasted. The other half is :func:`restore_layer_id`: a missing or stale id falls back
    to the active layer, which can be locked too, and only the deserialized item knows
    whether it takes a layer. Both refuse with ``layer_locked`` (the owner's decision of
    2026-12-02) and never reroute a copy to another layer.
    """
    import contextlib
    from uuid import UUID

    for record in records:
        layer = None
        layer_id = record.get("layer_id")
        if layer_id:
            with contextlib.suppress(ValueError, TypeError):
                layer = scene.get_layer_by_id(UUID(str(layer_id)))
        if layer is not None and layer.locked:
            raise OperationRefused(
                "layer_locked",
                f"The layer {layer.name!r} is locked; unlock it with "
                "set_layer_property(layer_id, locked=False) before pasting objects.",
            )
        _require_recorded_layers_unlocked(scene, record.get("children") or [])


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
    *,
    check_locked: bool,
) -> CopiesOutcome:
    """Build the objects of ``records`` offset by ``(dx, dy)`` and add them as ONE step.

    New ids everywhere (links among the copied objects are remapped through the whole
    tree, links to objects that were not copied are dropped), each copy's layer restored,
    a fresh roof ridge built for every copied house, then one ``CreateItemsCommand``.

    ``check_locked`` is Paste's locked-destination guard; Duplicate passes False so the
    owner's Paste-only decision does not change its behaviour (#1174 round-2 review).
    """
    from open_garden_planner.core.commands import CreateItemsCommand

    scene = ctx.scene
    if check_locked:
        _require_recorded_layers_unlocked(scene, records)
    new_ids = _new_item_ids(records)
    created_items: list[Any] = []
    for record in records:
        # Offset the geometry, then strip the ids so new UUIDs are minted (AUD-002).
        copy = _strip_item_ids(_offset_item_dict(record, dx, dy), new_ids)
        item = _deserialize(copy)
        if item:
            restore_layer_id(scene, item, copy, check_locked=check_locked)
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
    return _create_copies(ctx, records, dx, dy, "duplicated objects", check_locked=False)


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
    items = _item_list(ctx, item_ids, tool="duplicate_objects")
    _require_copyable(items, "duplicate_objects")
    outcome = duplicate_items(ctx, items, dx, dy)
    return {
        "action": "duplicate_objects",
        "item_ids": _ids_of(outcome.items),
        "count": len(outcome.items),
        "undo_description": outcome.command.english_description,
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
    items = _item_list(ctx, item_ids, tool="copy_objects")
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
    from open_garden_planner.ui.operations.objects import delete_contained_plants_answer

    delete_plants = delete_contained_plants_answer(contained_plants)
    items = _item_list(ctx, item_ids, tool="cut_objects")
    outcome = cut_items(ctx, items, delete_contained_plants=delete_plants)
    command = outcome.command
    return {
        "action": "cut_objects",
        "stored": outcome.stored,
        "dropped": outcome.dropped,
        "undo_description": command.english_description if command is not None else None,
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
    return _create_copies(ctx, records, dx, dy, "pasted objects", check_locked=True)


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
        "undo_description": outcome.command.english_description,
    }


# --------------------------------------------------------------------------- arrays

#: Every refusal code the four array bodies raise (``linear_array_items`` ...); the GUI's
#: array actions map each to a status text (``tests/unit/test_gui_refusal_messages.py``).
ARRAY_CODES = frozenset({
    "out_of_range", "not_copyable", "nothing_created", "not_constrainable", "single_cell",
    "count_or_spacing", "offsets_overlap", "path_not_polyline", "path_is_item",
    "path_has_no_length", "too_many_copies", "clamped_constraints",
})


def _whole_number(name: str, value: Any, bounds: tuple[int, int]) -> int:
    low, high = bounds
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise OperationRefused(
            "out_of_range", f"{name} must be a whole number from {low} to {high}; got {value!r}."
        )
    return value


def _number_in(name: str, value: Any, bounds: tuple[float, float], unit: str = "") -> float:
    low, high = bounds
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise OperationRefused(
            "out_of_range",
            f"{name} must be a number from {low:g} to {high:g}{unit}; got {value!r}.",
        )
    return float(value)


def _array_record(source: Any, tool: str) -> dict[str, Any]:
    """The serialized source of an array, or a refusal that names it."""
    record = _serialize(source)
    if record is None or not array_layout.can_shift_record(record):
        raise OperationRefused(
            "not_copyable",
            f"{tool} cannot repeat {_describe(source)}: that kind of object has no position "
            "an array can offset. Use a rectangle, circle, ellipse, polygon, polyline, "
            "text or similar shape.",
        )
    return record


def _array_copies(
    ctx: OpContext,
    record: dict[str, Any],
    offsets: list[array_layout.Offset],
    *,
    clamp: bool,
) -> list[Any]:
    """One new (not yet added) item per offset: the record moved, its ids stripped.

    Each copy is kept on the canvas by ``array_layout.shift_record`` (per copy, by kind)
    unless ``clamp`` is false (the array along a path)."""
    from open_garden_planner.ui.guild_copy import copy_guild_records

    scene = ctx.scene
    canvas = (scene.width_cm, scene.height_cm) if clamp else None
    items: list[Any] = []
    for dx, dy in offsets:
        moved = array_layout.shift_record(record, dx, dy, canvas_size=canvas)
        item = _deserialize(_strip_item_ids(copy_guild_records(scene, [moved])[0]))
        if item:
            items.append(item)
    if not items:
        raise OperationRefused(
            "nothing_created", "None of the copies could be built; nothing was added."
        )
    return items


def _refuse_clamped_constraints(
    ctx: OpContext, record: dict[str, Any], offsets: list[array_layout.Offset], tool: str
) -> None:
    """Refuse distance constraints when the canvas edge moves any copy.

    ``array_layout.shift_record`` keeps each copy on the canvas, so a copy past the edge
    sits nearer its neighbour than the spacing; a constraint of the spacing between them
    would be violated from the moment it is made. Without constraints the clamp stays.
    """
    from open_garden_planner.ui.canvas.geometry_apply import GEOMETRY_ROUNDTRIP_EPS_CM

    canvas = (ctx.scene.width_cm, ctx.scene.height_cm)
    for dx, dy in offsets:
        free = array_layout.record_origin(
            array_layout.shift_record(record, dx, dy, canvas_size=None)
        )
        kept = array_layout.record_origin(
            array_layout.shift_record(record, dx, dy, canvas_size=canvas)
        )
        if math.hypot(free[0] - kept[0], free[1] - kept[1]) > GEOMETRY_ROUNDTRIP_EPS_CM:
            raise OperationRefused(
                "clamped_constraints",
                f"{tool}: at least one copy would lie past the canvas edge and is pushed "
                "back onto the canvas, so its distance constraint could not hold. Pass "
                "create_constraints=false, or a smaller spacing or count.",
            )


def _center_pair(a: Any, b: Any, distance: float) -> tuple[Any, Any, float]:
    from open_garden_planner.core.constraints import AnchorRef
    from open_garden_planner.core.measure_snapper import AnchorType

    return (
        AnchorRef(item_id=a.item_id, anchor_type=AnchorType.CENTER),
        AnchorRef(item_id=b.item_id, anchor_type=AnchorType.CENTER),
        distance,
    )


def _is_garden_item(item: Any) -> bool:
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    return isinstance(item, GardenItemMixin)


def _require_constrainable(source: Any, create_constraints: bool, tool: str) -> None:
    if create_constraints and not _is_garden_item(source):
        raise OperationRefused(
            "not_constrainable",
            f"{tool} cannot add distance constraints to {_describe(source)}; "
            "pass create_constraints=false.",
        )


def _run_array(
    ctx: OpContext,
    cls: Any,
    new_items: list[Any],
    pairs: list[tuple[Any, Any, float]] | None,
) -> CopiesOutcome:
    if pairs is not None:
        # The graph is read now: opening a plan replaces it.
        command = cls(
            ctx.scene,
            new_items,
            constraint_pairs=pairs,
            graph=ctx.scene.constraint_graph if pairs else None,
        )
    else:
        command = cls(ctx.scene, new_items)
    ctx.command_manager.execute(command)
    return CopiesOutcome(items=new_items, command=command, constraints_added=len(pairs or []))


def linear_array_items(
    ctx: OpContext,
    source: Any,
    *,
    count: int,
    spacing_cm: float,
    angle_deg: float,
    create_constraints: bool,
) -> CopiesOutcome:
    """A linear array of ``source``: ``count - 1`` copies, ``spacing_cm`` apart, as ONE step.

    The body of the Linear Array dialog and of ``create_linear_array``. ``count`` includes
    the original. Angle 0 is east and it grows CLOCKWISE on the plan (90 = south, 180 =
    west, 270 = north). With ``create_constraints`` each consecutive pair, the original
    first, gets a centre-to-centre distance constraint of ``spacing_cm``.
    """
    count = _whole_number("count", count, array_layout.LINEAR_COUNT)
    spacing = _number_in("spacing_cm", spacing_cm, array_layout.LINEAR_SPACING_CM, " cm")
    angle = _number_in("angle_deg", angle_deg, array_layout.ANGLE_DEG, " degrees")
    _require_constrainable(source, create_constraints, "create_linear_array")
    record = _array_record(source, "create_linear_array")
    offsets = array_layout.linear_offsets(count, spacing, angle)
    if create_constraints:
        _refuse_clamped_constraints(ctx, record, offsets, "create_linear_array")
    items = _array_copies(ctx, record, offsets, clamp=True)
    pairs = None
    if create_constraints:
        chain = [source, *items]
        pairs = [
            _center_pair(a, b, spacing)
            for a, b in zip(chain, chain[1:], strict=False)
            if _is_garden_item(a) and _is_garden_item(b)
        ]
    return _run_array(ctx, LinearArrayCommand, items, pairs)


def grid_array_items(
    ctx: OpContext,
    source: Any,
    *,
    rows: int,
    cols: int,
    row_spacing_cm: float,
    col_spacing_cm: float,
    create_constraints: bool,
) -> CopiesOutcome:
    """A ``rows`` by ``cols`` grid of ``source`` (the original is one cell) as ONE step.

    Columns run east, rows run SOUTH (down the plan); the original is the north-west cell.
    With ``create_constraints`` every horizontal and vertical neighbour pair gets a
    centre-to-centre distance constraint of the column or row spacing.
    """
    rows = _whole_number("rows", rows, array_layout.GRID_COUNT)
    cols = _whole_number("cols", cols, array_layout.GRID_COUNT)
    row_spacing = _number_in("row_spacing_cm", row_spacing_cm, array_layout.GRID_SPACING_CM, " cm")
    col_spacing = _number_in("col_spacing_cm", col_spacing_cm, array_layout.GRID_SPACING_CM, " cm")
    if rows * cols == 1:
        raise OperationRefused(
            "single_cell",
            "A 1 by 1 grid has no copies; raise rows or cols to at least 2 in one of them.",
        )
    _require_constrainable(source, create_constraints, "create_grid_array")
    record = _array_record(source, "create_grid_array")
    cells = array_layout.grid_array_offsets(rows, cols, row_spacing, col_spacing)
    offsets = [(dx, dy) for _r, _c, dx, dy in cells]
    if create_constraints:
        _refuse_clamped_constraints(ctx, record, offsets, "create_grid_array")
    items = _array_copies(ctx, record, offsets, clamp=True)
    pairs = None
    if create_constraints:
        # ``items`` follows ``cells`` one to one (a copy is never left out).
        placed = {(r, c): item for (r, c, _dx, _dy), item in zip(cells, items, strict=False)}
        placed[(0, 0)] = source
        pairs = []
        for r in range(rows):
            for c in range(cols):
                here = placed.get((r, c))
                if here is None or not _is_garden_item(here):
                    continue
                right = placed.get((r, c + 1))
                if right is not None and _is_garden_item(right):
                    pairs.append(_center_pair(here, right, col_spacing))
                below = placed.get((r + 1, c))
                if below is not None and _is_garden_item(below):
                    pairs.append(_center_pair(here, below, row_spacing))
    return _run_array(ctx, GridArrayCommand, items, pairs)


def circular_array_items(
    ctx: OpContext,
    source: Any,
    *,
    count: int,
    radius_cm: float,
    start_angle_deg: float,
    sweep_angle_deg: float,
) -> CopiesOutcome:
    """A circular array of ``source``: ``count - 1`` copies on a circle, as ONE step.

    The ORIGINAL sits on the circle at ``start_angle_deg``, so the circle's centre is one
    radius from the original, on the opposite side. Angle 0 is east and it grows CLOCKWISE
    on the plan. A 360 degree sweep spaces the ``count`` objects evenly all round; a
    smaller sweep puts the first and the last object on its two ends.
    """
    count = _whole_number("count", count, array_layout.CIRCULAR_COUNT)
    radius = _number_in("radius_cm", radius_cm, array_layout.CIRCULAR_RADIUS_CM, " cm")
    start = _number_in("start_angle_deg", start_angle_deg, array_layout.ANGLE_DEG, " degrees")
    sweep = _number_in("sweep_angle_deg", sweep_angle_deg, array_layout.SWEEP_DEG, " degrees")
    record = _array_record(source, "create_circular_array")
    items = _array_copies(
        ctx, record, array_layout.circular_offsets(count, radius, start, sweep), clamp=True
    )
    return _run_array(ctx, CircularArrayCommand, items, None)


def path_array_items(
    ctx: OpContext,
    source: Any,
    path_item: Any,
    *,
    count: int | None,
    spacing_cm: float | None,
    start_offset_pct: float,
    end_offset_pct: float,
    follow_tangent: bool,
) -> CopiesOutcome:
    """Copies of ``source`` spread along ``path_item`` (a polyline), as ONE step.

    The original stays where it is; ``count`` copies land from ``start_offset_pct`` to
    ``100 - end_offset_pct`` of the path's length, spread evenly by arc length (the first
    and the last on the two ends of that stretch), each centred on its path point. With
    ``spacing_cm`` instead, ``count`` is ``max(2, floor(usable / spacing) + 1)`` and the
    copies are still spread evenly over the whole stretch, so the gap is
    ``usable / (count - 1)``: equal to the spacing when it divides the stretch, otherwise
    somewhat larger (the dialog's long-standing rule, kept for GUI parity; ADR-084
    addendum of #832). This is the one array whose copies are NOT kept on the
    canvas. With ``follow_tangent`` each copy turns to the path's direction there.
    """
    from PyQt6.QtGui import QPainterPath

    from open_garden_planner.core.path_sampling import sample_points_along_path
    from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem

    if (count is None) == (spacing_cm is None):
        raise OperationRefused(
            "count_or_spacing",
            "Pass exactly one of count (how many copies) or spacing_cm (the distance "
            "between copies); got " + ("both." if count is not None else "neither."),
        )
    start_pct = _number_in(
        "start_offset_pct", start_offset_pct, array_layout.PATH_OFFSET_PCT, " %"
    )
    end_pct = _number_in("end_offset_pct", end_offset_pct, array_layout.PATH_OFFSET_PCT, " %")
    if start_pct + end_pct >= 100.0:
        raise OperationRefused(
            "offsets_overlap",
            "start_offset_pct and end_offset_pct together must be below 100, or no part of "
            "the path is left to place copies on.",
        )
    if count is not None:
        count = _whole_number("count", count, array_layout.PATH_COUNT)
    if spacing_cm is not None:
        spacing_cm = _number_in("spacing_cm", spacing_cm, array_layout.PATH_SPACING_CM, " cm")
    if not isinstance(path_item, PolylineItem):
        raise OperationRefused(
            "path_not_polyline",
            f"path_id must name a polyline, but {_describe(path_item)} is not one. Draw the "
            "path with the polyline tool (create_object with object_type PATH, FENCE or WALL and points).",
        )
    if path_item is source:
        raise OperationRefused(
            "path_is_item",
            "item_id and path_id name the same object; the path cannot be its own copy.",
        )
    record = _array_record(source, "create_array_along_path")

    # The path in scene coordinates: the polyline's own vertices, joined by straight
    # lines. (Re-sampling it into 200 chords cut every corner: a 1500 cm L-shaped path
    # measured about 1498 cm, so a spacing gave one copy too few and the copies sat
    # about 2 cm off, dogfood E.)
    scene_path = QPainterPath()
    for i, local_point in enumerate(path_item.points):
        scene_point = path_item.mapToScene(local_point)
        if i == 0:
            scene_path.moveTo(scene_point)
        else:
            scene_path.lineTo(scene_point)
    total = scene_path.length()
    if total < 1e-6:
        raise OperationRefused(
            "path_has_no_length", "The path has no length; draw a longer polyline."
        )
    if spacing_cm is not None:
        count = array_layout.path_copy_count(total, start_pct, end_pct, spacing_cm)
        if count > array_layout.PATH_MAX_COPIES:
            raise OperationRefused(
                "too_many_copies",
                f"A spacing of {spacing_cm:g} cm would place {count} copies along this path; "
                f"the limit is {array_layout.PATH_MAX_COPIES}. Raise spacing_cm or pass count.",
            )
    assert count is not None
    points = sample_points_along_path(
        scene_path, count, start_pct / 100.0, 1.0 - end_pct / 100.0, follow_tangent
    )
    if not points:
        raise OperationRefused("nothing_created", "No copies fit on the usable part of the path.")
    src_x, src_y = array_layout.record_origin(record)
    items = _array_copies(
        ctx, record, [(pt.x() - src_x, pt.y() - src_y) for pt, _angle in points], clamp=False
    )
    if follow_tangent:
        for item, (_pt, angle) in zip(items, points, strict=False):
            # Turn about the item's visual centre so it stays centred on the path point.
            item.setTransformOriginPoint(item.boundingRect().center())
            item.setRotation(-angle)
    return _run_array(ctx, ArrayAlongPathCommand, items, None)


def _array_result(action: str, outcome: CopiesOutcome) -> dict[str, Any]:
    return {
        "action": action,
        "item_ids": _ids_of(outcome.items),
        "count": len(outcome.items),
        "undo_description": outcome.command.english_description,
        "constraints_added": outcome.constraints_added,
    }


@operation(domain="editing", effect="plan_write", gate="write_token")
def create_linear_array(
    ctx: OpContext,
    *,
    item_id: str,
    count: int,
    spacing_cm: float,
    angle_deg: float = 0.0,
    create_constraints: bool = False,
) -> dict[str, Any]:
    """A linear array of one object as ONE undo step: the Linear Array dialog's operation."""
    source = resolve_item(ctx, item_id, include_curves=True)
    outcome = linear_array_items(
        ctx, source, count=count, spacing_cm=spacing_cm, angle_deg=angle_deg,
        create_constraints=create_constraints,
    )
    return _array_result("create_linear_array", outcome)


@operation(domain="editing", effect="plan_write", gate="write_token")
def create_grid_array(
    ctx: OpContext,
    *,
    item_id: str,
    rows: int,
    cols: int,
    row_spacing_cm: float,
    col_spacing_cm: float,
    create_constraints: bool = False,
) -> dict[str, Any]:
    """A grid array of one object as ONE undo step: the Grid Array dialog's operation."""
    source = resolve_item(ctx, item_id, include_curves=True)
    outcome = grid_array_items(
        ctx, source, rows=rows, cols=cols, row_spacing_cm=row_spacing_cm,
        col_spacing_cm=col_spacing_cm, create_constraints=create_constraints,
    )
    return _array_result("create_grid_array", outcome)


@operation(domain="editing", effect="plan_write", gate="write_token")
def create_circular_array(
    ctx: OpContext,
    *,
    item_id: str,
    count: int,
    radius_cm: float,
    start_angle_deg: float = 0.0,
    sweep_angle_deg: float = 360.0,
) -> dict[str, Any]:
    """A circular array of one object as ONE undo step: the Circular Array dialog's operation."""
    source = resolve_item(ctx, item_id, include_curves=True)
    outcome = circular_array_items(
        ctx, source, count=count, radius_cm=radius_cm, start_angle_deg=start_angle_deg,
        sweep_angle_deg=sweep_angle_deg,
    )
    return _array_result("create_circular_array", outcome)


@operation(domain="editing", effect="plan_write", gate="write_token")
def create_array_along_path(
    ctx: OpContext,
    *,
    item_id: str,
    path_id: str,
    count: int | None = None,
    spacing_cm: float | None = None,
    start_offset_pct: float = 0.0,
    end_offset_pct: float = 0.0,
    follow_tangent: bool = False,
) -> dict[str, Any]:
    """Copies of one object along a polyline as ONE undo step: the dialog's operation."""
    source = resolve_item(ctx, item_id, include_curves=True)
    path_item = resolve_item(ctx, path_id, include_curves=True)
    outcome = path_array_items(
        ctx, source, path_item, count=count, spacing_cm=spacing_cm,
        start_offset_pct=start_offset_pct, end_offset_pct=end_offset_pct,
        follow_tangent=follow_tangent,
    )
    return _array_result("create_array_along_path", outcome)


# --------------------------------------------------------------------------- mirror


_MIN_AXIS_LENGTH_CM = 1e-6

#: Every refusal code the shared mirror body (:func:`mirror_items`) raises; the Mirror tool
#: maps each to a status text (``tests/unit/test_gui_refusal_messages.py``).
MIRROR_CODES = frozenset({"axis_has_no_length", "constrained", "not_mirrorable", "nothing_mirrored"})


def _not_mirrorable(items: list[Any]) -> OperationRefused:
    names = ", ".join(_describe(item) for item in items)
    return OperationRefused(
        "not_mirrorable",
        f"mirror_objects cannot mirror {names}. Only polylines, polygons, circles, "
        "rectangles, ellipses, arcs and Bezier curves can be mirrored (plants of a bed "
        "come along with the bed); leave the others out of item_ids.",
    )


@dataclass
class MirrorOutcome:
    """What a mirror put into the plan: the reflected objects and what was left out."""

    items: list[Any]
    command: Command
    skipped: int = 0
    had_constraints: bool = False


def mirror_items(
    ctx: OpContext,
    sources: list[Any],
    axis: tuple[float, float, float, float],
    *,
    copy: bool,
    skip_unsupported: bool,
) -> MirrorOutcome:
    """Reflect ``sources`` across the line ``(x1, y1)`` to ``(x2, y2)`` as ONE undo step.

    The body of the Mirror tool and of ``mirror_objects``. ``copy`` keeps the originals and
    adds the reflections (links to a copied bed are remapped, the copies carry no
    constraints); otherwise each original is replaced by its reflection, which keeps its id,
    so its constraints and links stay bound. The reflections are kept on the canvas as one
    block. ``skip_unsupported`` leaves out a shape the reflection cannot build (the GUI
    reports it); without it such a shape refuses the whole call.

    A MOVE (``copy`` false) of a source that takes part in a geometric constraint is
    refused (``constrained``): the reflection keeps the id, so the constraint stays bound
    while the geometry changes under it without the live solver. Every sibling geometry
    write refuses the same until #825; a copy carries no constraint and is allowed.

    Raises:
        OperationRefused: a zero-length axis, a constrained source of a move, a shape that
            cannot be mirrored (unless skipped), or nothing left to mirror.
    """
    from open_garden_planner.core.commands import MirrorItemsCommand
    from open_garden_planner.core.mirror_geometry import (
        build_mirrored_item,
        remap_parent_links,
        stamp_identity,
    )
    from open_garden_planner.ui.operations.resolve import (
        clamp_items_to_canvas,
        require_unconstrained_items,
    )

    ax, ay, bx, by = axis
    if math.hypot(bx - ax, by - ay) < _MIN_AXIS_LENGTH_CM:
        raise OperationRefused(
            "axis_has_no_length",
            "The mirror axis has no length: its two points are the same. Give two different "
            "points, for example (axis_x1, axis_y1) = (500, 0) and (axis_x2, axis_y2) = "
            "(500, 1000) for a north-south line at x = 500.",
        )
    if not copy:
        require_unconstrained_items(ctx, sources, tool="mirror_objects")
    a, b = QPointF(ax, ay), QPointF(bx, by)
    graph = ctx.scene.constraint_graph
    mirrored: list[Any] = []
    kept: list[Any] = []
    unsupported: list[Any] = []
    had_constraints = False
    for src in sources:
        new_item = build_mirrored_item(src, a, b)
        if new_item is None:
            unsupported.append(src)
            continue
        if not copy:
            stamp_identity(new_item, src)
        mirrored.append(new_item)
        kept.append(src)
        if getattr(src, "item_id", None) is not None and graph.get_item_constraints(src.item_id):
            had_constraints = True
    if unsupported and not skip_unsupported:
        raise _not_mirrorable(unsupported)
    if not mirrored:
        raise OperationRefused("nothing_mirrored", "Nothing to mirror: no object can be mirrored.")
    if copy:
        remap_parent_links(kept, mirrored)
    # The axis can place a reflection partly or fully outside: shift the whole set back
    # together, keeping its arrangement (like array and drag clamping).
    clamp_items_to_canvas(ctx, mirrored)
    command = MirrorItemsCommand(ctx.scene, kept, mirrored, copy)
    ctx.command_manager.execute(command)
    return MirrorOutcome(
        items=mirrored,
        command=command,
        skipped=len(unsupported),
        had_constraints=had_constraints,
    )



@operation(domain="editing", effect="plan_write", gate="write_token")
def mirror_objects(
    ctx: OpContext,
    *,
    item_ids: list[str],
    axis_x1: float,
    axis_y1: float,
    axis_x2: float,
    axis_y2: float,
    copy: bool = True,
) -> dict[str, Any]:
    """Reflect objects across a line as ONE undo step: the Mirror tool's operation.

    ``copy`` is the tool's Copy or Move answer. The plants of a mirrored bed are reflected
    with it.
    """
    from open_garden_planner.core.mirror_geometry import is_mirrorable, with_bed_children

    axis = (
        _finite("axis_x1", axis_x1), _finite("axis_y1", axis_y1),
        _finite("axis_x2", axis_x2), _finite("axis_y2", axis_y2),
    )
    if not isinstance(copy, bool):
        raise OperationRefused("not_a_bool", "copy must be true (keep the originals) or false.")
    items = _item_list(ctx, item_ids, tool="mirror_objects")
    unsupported = [item for item in items if not is_mirrorable(item)]
    if unsupported:
        raise _not_mirrorable(unsupported)
    outcome = mirror_items(
        ctx, with_bed_children(ctx.scene, items), axis, copy=copy, skip_unsupported=False
    )
    return {
        "action": "mirror_objects",
        "item_ids": _ids_of(outcome.items),
        "count": len(outcome.items),
        "undo_description": outcome.command.english_description,
        "skipped": 0,
    }


# --------------------------------------------------------------------------- boolean


#: The causes that the GUI reports with its one sentence "Boolean operations refuse plants,
#: linked objects, constraints, and locked layers". The agent gets each cause on its own.
BOOLEAN_LINKED_CODES = frozenset({
    "plant", "sprite", "linked_to_bed", "has_children", "group_member", "constrained",
    "locked_layer", "linked_data", "tracking_records",
})
BOOLEAN_OPERATIONS = ("union", "intersect", "subtract")


class BooleanRefused(OperationRefused):
    """A refusal of ``boolean_objects`` with the numbers the GUI's sentence needs."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(code, message)
        self.details = details


@dataclass
class BooleanPlan:
    """A boolean that was validated and computed but not applied: the preview."""

    operation: str
    items: list[Any]
    result_polygon: Any


@dataclass
class BooleanOutcome:
    """The polygon a boolean put in the place of its inputs."""

    result: Any
    command: Command
    removed: list[Any]


def plan_boolean(ctx: OpContext, items: list[Any], operation: str) -> BooleanPlan:
    """Validate ``items`` and compute the result of ``operation`` without changing anything.

    The first half of Boolean > Union / Intersect / Subtract and of ``boolean_objects``; the
    GUI shows the result as a preview and asks, then calls :func:`apply_boolean`. ``items``
    is ORDERED: ``subtract`` cuts the second shape out of the first. Union accepts shapes
    that only touch (a fence line of beds laid edge to edge); intersect and subtract need a
    real overlap, because their result is ambiguous for a contact-only pair (#550).

    Raises:
        BooleanRefused: every cause has its own code and sentence.
    """
    from open_garden_planner.core.object_types import is_plant_type
    from open_garden_planner.core.shape_boolean import (
        all_paths_connected,
        boolean_intersect,
        boolean_subtract,
        item_to_painter_path,
        path_has_hole,
        paths_overlap,
        union_outline_many,
    )
    from open_garden_planner.ui.canvas.items import GardenItemMixin
    from open_garden_planner.ui.canvas.items.polygon_item import MAX_POLYGON_VERTICES

    if operation not in BOOLEAN_OPERATIONS:
        raise BooleanRefused(
            "bad_operation",
            f'operation must be "union", "intersect" or "subtract"; got {operation!r}.',
        )
    if len(items) < 2 or (operation != "union" and len(items) != 2):
        raise BooleanRefused(
            "wrong_count",
            "union needs two or more shapes in item_ids; intersect and subtract need exactly "
            "two (subtract cuts the second out of the first).",
        )

    # Refuse before anything is touched: a linked subject would lose its botanical
    # identity, a constrained one would silently break the relation, and a sprite's
    # picture cannot survive flattening to a polygon.
    scene = ctx.scene
    try:
        manager = ctx.project_manager
    except AttributeError:  # a bare context (the operation unit tests) holds no records
        manager = None
    for item in items:
        if not isinstance(item, GardenItemMixin):
            continue
        who = _describe(item)
        layer = scene.get_layer_by_id(item.layer_id) if item.layer_id else None
        if is_plant_type(item.object_type):
            raise BooleanRefused(
                "plant",
                f"{who} is a plant; combining it would destroy its botanical identity. "
                "Leave plants out of item_ids.",
            )
        if item.paints_sprite:
            raise BooleanRefused(
                "sprite",
                f"{who} is drawn with a picture that cannot survive being flattened into a "
                "polygon. Use plain shapes (generic polygon, rectangle, circle, ellipse).",
            )
        if item.parent_bed_id is not None:
            raise BooleanRefused(
                "linked_to_bed",
                f"{who} is linked to a bed; combining it would break the link. Leave it out "
                "or unlink it first with set_parent_bed(item_id, bed_id=None).",
            )
        if item.has_children:
            raise BooleanRefused(
                "has_children",
                f"{who} holds plants or other linked children; combining it would orphan "
                "them. Leave it out of item_ids.",
            )
        if item.parentItem() is not None:  # type: ignore[attr-defined]
            raise BooleanRefused(
                "group_member",
                f"{who} is a member of a group; combine the shapes outside the group.",
            )
        if item.item_id is not None and scene.constraint_graph.get_item_constraints(item.item_id):
            raise BooleanRefused(
                "constrained",
                f"{who} has geometric constraints; combining it would silently break them. "
                "get_geometry lists them; remove them in the app first.",
            )
        if layer is not None and layer.locked:
            raise BooleanRefused(
                "locked_layer",
                f"{who} is on a locked layer; unlock it with "
                "set_layer_property(layer_id, locked=False) first.",
            )
        for key in ("plant_species", "guild", "ridge_item_id"):
            if key in item.metadata:
                raise BooleanRefused(
                    "linked_data",
                    f"{who} carries {key} data (a species, guild or roof-ridge link) that a "
                    "combined polygon cannot keep. Leave it out of item_ids.",
                )
        if manager is not None and item.item_id is not None and manager.has_item_references(
            item.item_id
        ):
            # The split refuses the same (``split_refusal_code``): the result is a NEW
            # polygon, so records keyed by this id would be orphaned.
            raise BooleanRefused(
                "tracking_records",
                f"{who} has garden records (soil tests, pest or harvest logs, succession, "
                "crop rotation or task links) that refer to it, and the combined polygon "
                "cannot keep them. Leave it out of item_ids.",
            )

    # A union produces ONE item, so every subject must already agree on the layer it will
    # live on (Qt does not define selectedItems() order, so picking one would move objects
    # across layers unannounced).
    layer_ids = {
        getattr(item, "layer_id", None) for item in items if isinstance(item, GardenItemMixin)
    }
    if len(layer_ids) > 1:
        raise BooleanRefused(
            "different_layers",
            "The shapes are on different layers; boolean operations need them on one layer. "
            "Move them to one layer first with set_object_layer.",
        )
    # Whose opaque data wins when two subjects disagree is a product decision: refuse.
    payloads = [item.metadata for item in items if isinstance(item, GardenItemMixin) and item.metadata]
    if payloads and any(payload != payloads[0] for payload in payloads[1:]):
        raise BooleanRefused(
            "different_data",
            "The shapes carry different data (their metadata differ); keep them separate or "
            "make their data consistent first.",
        )

    paths = [item_to_painter_path(item) for item in items]
    for item, path in zip(items, paths, strict=True):
        if path is None:
            raise BooleanRefused(
                "not_closed",
                f"{_describe(item)} is not a closed shape; boolean operations need polygons, "
                "rectangles, circles or ellipses.",
            )
    checked = [path for path in paths if path is not None]

    if operation == "union":
        if not all_paths_connected(checked):
            raise BooleanRefused(
                "not_connected",
                "The shapes must touch or overlap to be united; they form separate islands.",
            )
        # ONE union pass: its contour answers the hole test and its flattened polygon is
        # the result (#550 review).
        union = union_outline_many(checked)
        result_poly = None
        if union is not None:
            result_path, result_poly = union
            if path_has_hole(result_path):
                raise BooleanRefused(
                    "has_hole",
                    "The united outline would contain a hole; keep the shapes separate.",
                )
    else:
        if not paths_overlap(checked[0], checked[1]):
            raise BooleanRefused(
                "no_overlap",
                f"The shapes must overlap for {operation}; these two only touch or are apart.",
            )
        if operation == "intersect":
            result_poly = boolean_intersect(checked[0], checked[1])
        else:
            # A shape strictly inside the other would cut a HOLE, which one polygon
            # cannot hold: it came out as a keyhole with a zero-width bridge (dogfood H).
            if path_has_hole(checked[0].subtracted(checked[1]).simplified()):
                raise BooleanRefused(
                    "has_hole",
                    "The second shape lies inside the first, so subtracting it would leave "
                    "a hole, which a polygon cannot have; keep the shapes separate or let "
                    "the second shape reach the first one's edge.",
                )
            result_poly = boolean_subtract(checked[0], checked[1])

    if result_poly is None:
        raise BooleanRefused(
            "empty_result",
            f"The {operation} of these shapes is empty; there is nothing to create.",
            operation=operation,
        )
    # A flattening can multiply the vertex count of curved inputs; the plan loader refuses
    # a polygon above MAX_POLYGON_VERTICES, so an over-cap result would be created, saved
    # and then silently dropped on reopen (#550).
    if result_poly.count() > MAX_POLYGON_VERTICES:
        raise BooleanRefused(
            "too_many_vertices",
            f"The result would have {result_poly.count()} vertices; the plan supports at most "
            f"{MAX_POLYGON_VERTICES}. Keep the shapes separate.",
            count=result_poly.count(),
            limit=MAX_POLYGON_VERTICES,
        )
    return BooleanPlan(operation=operation, items=list(items), result_polygon=result_poly)


def apply_boolean(ctx: OpContext, plan: BooleanPlan) -> BooleanOutcome:
    """Replace the inputs of ``plan`` by its one result polygon as ONE undo step.

    The result carries the appearance of its source (the first input with metadata, else the
    first input, through the one look-copy path) and a copy of that metadata, so it survives
    save and reopen.
    """
    from copy import deepcopy

    from open_garden_planner.core.commands import BooleanShapeCommand
    from open_garden_planner.core.item_look import copy_visual_style
    from open_garden_planner.core.object_types import get_valid_types_for_shape
    from open_garden_planner.ui.canvas.items import GardenItemMixin
    from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem

    items = plan.items
    result_item = PolygonItem.from_polygon(plan.result_polygon)
    source = next(
        (item for item in items if isinstance(item, GardenItemMixin) and item.metadata),
        items[0],
    )
    if isinstance(source, GardenItemMixin):
        if source.object_type in get_valid_types_for_shape("polygon"):
            result_item.object_type = source.object_type
        result_item.name = source.name
        result_item.layer_id = source.layer_id
        result_item.metadata.update(deepcopy(source.metadata))
        copy_visual_style(source, result_item)
        result_item.update()

    command = BooleanShapeCommand(
        ctx.scene, items[0], items[1], result_item, plan.operation, additional_items=items[2:]
    )
    ctx.command_manager.execute(command)
    return BooleanOutcome(result=result_item, command=command, removed=list(items))


@operation(domain="editing", effect="plan_write", gate="write_token")
def boolean_objects(ctx: OpContext, *, item_ids: list[str], operation: str) -> dict[str, Any]:
    """Combine closed shapes into one polygon as ONE undo step, without the GUI's preview.

    ``operation`` is "union" (two or more shapes), "intersect" or "subtract" (exactly two;
    the FIRST id minus the SECOND, in the order given). The GUI orders its selection by
    stacking order, bottom first.
    """
    items = _item_list(ctx, item_ids, tool="boolean_objects")
    plan = plan_boolean(ctx, items, operation)
    outcome = apply_boolean(ctx, plan)
    return {
        "action": "boolean_objects",
        "operation": operation,
        "item_id": str(outcome.result.item_id),
        "removed_item_ids": _ids_of(outcome.removed),
        "vertex_count": plan.result_polygon.count(),
        "undo_description": outcome.command.english_description,
    }


# --------------------------------------------------------------------------- replace species


@dataclass
class ReplaceSpeciesOutcome:
    """What a species replacement changed and what it left alone."""

    changed: list[Any]
    skipped: list[Any]
    command: Command
    species_key: str


def lookup_bundled_species(species: Any) -> dict[str, Any]:
    """The bundled-database record for ``species`` (scientific name, common name or alias),
    merged with its calendar data, exactly as ``set_species`` resolves it.

    Raises:
        OperationRefused: no species of that name is in the bundled database.
    """
    from open_garden_planner.services.bundled_species_db import (
        lookup_species,
        merge_calendar_data,
    )

    record = lookup_species(species) if isinstance(species, str) and species.strip() else None
    if record is None:
        raise OperationRefused(
            "unknown_species",
            f"No species named {species!r} in the bundled database. Read the "
            "garden://species resource for the full list (scientific names, common names "
            "and aliases all match).",
        )
    return merge_calendar_data(dict(record))


def replace_species_items(
    ctx: OpContext,
    plants: list[Any],
    species_dict: dict[str, Any],
    *,
    apply_database_size: bool,
) -> ReplaceSpeciesOutcome:
    """Assign ``species_dict`` to every plant of ``plants`` as ONE undo step.

    The body of Find & Replace's "Replace species" and of ``replace_species``. Each plant
    gets the species through the same command ``set_species`` uses
    (``plant_species_assignment.build_species_command``), joined in one compound step. A
    plant that already has the species is left alone; ``apply_database_size`` is the
    answer to the "keep or apply the database values" question a conflicting manual
    spacing override raises (it is NOT a "do not resize" switch: without a conflicting
    override a plant's footprint always adopts the species' size).

    Raises:
        OperationRefused: every plant already has that species.
    """
    from copy import deepcopy

    from open_garden_planner.core.commands import CompoundCommand
    from open_garden_planner.ui.operations.resolve import refresh_soil_mismatches
    from open_garden_planner.ui.plant_species_assignment import build_species_command

    resolved = species_dict.get("scientific_name")
    changed: list[Any] = []
    skipped: list[Any] = []
    for plant in plants:
        current = plant.metadata.get("plant_species")
        if isinstance(current, dict) and resolved and current.get("scientific_name") == resolved:
            skipped.append(plant)
        else:
            changed.append(plant)
    if not changed:
        raise OperationRefused(
            "unchanged",
            f"Every one of these plants already has the species {resolved!r}; nothing to change.",
        )
    # Commands copy the plant's state when they are built, so they are built right here,
    # in the order they run, immediately before the one execute.
    commands = [
        build_species_command(
            plant, deepcopy(species_dict), confirm=lambda: apply_database_size
        )
        for plant in changed
    ]
    command = commands[0] if len(commands) == 1 else CompoundCommand(commands)
    ctx.command_manager.execute(command)
    refresh_soil_mismatches(ctx)
    return ReplaceSpeciesOutcome(
        changed=changed,
        skipped=skipped,
        command=command,
        species_key=str(resolved or species_dict.get("common_name") or ""),
    )


@operation(domain="editing", effect="plan_write", gate="write_token")
def replace_species(
    ctx: OpContext,
    *,
    item_ids: list[str],
    species: str,
    apply_database_size: bool = False,
) -> dict[str, Any]:
    """Give every listed plant a species from the bundled database as ONE undo step.

    The same assignment ``set_species`` makes (the species data, the plant's own species
    name so its picture changes, and its footprint), for many plants in one step.
    ``apply_database_size`` answers ``set_species``'s question about a manual spacing
    override that conflicts with the database: false keeps the user's value. A plant that
    already has the species is left alone and reported.
    """
    from open_garden_planner.ui.operations.resolve import (
        require_unconstrained_items,
        resolve_plant,
    )

    if not isinstance(apply_database_size, bool):
        raise OperationRefused(
            "not_a_bool", "apply_database_size must be true or false."
        )
    plants = _item_list(
        ctx,
        item_ids,
        tool="replace_species",
        resolver=lambda ctx_, item_id: resolve_plant(ctx_, item_id, "replace_species"),
    )
    # Assigning a species RESIZES the footprint, so it clears the constraint gate (the
    # shared multi-object preflight, code ``constrained``).
    require_unconstrained_items(ctx, plants, tool="replace_species")
    species_dict = lookup_bundled_species(species)
    outcome = replace_species_items(
        ctx, plants, species_dict, apply_database_size=apply_database_size
    )
    return {
        "action": "replace_species",
        "species_key": outcome.species_key,
        "item_ids": _ids_of(outcome.changed),
        "skipped_item_ids": _ids_of(outcome.skipped),
        "undo_description": outcome.command.english_description,
    }
