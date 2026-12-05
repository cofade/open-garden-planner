"""Property operations (#816): the object property table, type change and plant details.

The bodies behind ``list_object_properties``, ``set_object_properties``,
``change_object_type``, ``get_plant_details``, ``set_plant_details`` and
``set_plant_species_fields``. Each is a thin wrapper: it resolves the agent's ids with
the shared refusal rules (``resolve.py``) and hands the items to the ONE builder the GUI
uses too:

- ``ui/object_property_apply.apply_object_properties`` (every Properties panel edit
  builds its command from the same table, ``core/object_properties.py``);
- :func:`run_object_type_change` here, which the Properties panel's Type combo and
  the canvas context menu's Change Type call with the selection;
- ``ui/plant_details_apply.plant_details_command`` (the Plant Details panel's
  instance edit uses the same rule);
- :func:`species_fields_command` here (the Plant Details panel's species edit, #1168).

The GUI runs the same operations (#826): the Properties panel's fields, the canvas
items' menu toggles, the Plant Details panel's instance fields and its species fields
call :func:`edit_item_properties`, :func:`edit_plant_details` and
:func:`edit_plant_species_fields`, which pass the item's id to ``set_object_properties``
/ ``set_plant_details`` / ``set_plant_species_fields`` with the app's context. The
Type combo and the context menu's Change Type call :func:`run_object_type_change`
with the selection, the body ``change_object_type`` shares.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

from open_garden_planner.core.object_properties import PropertyRefused, indefinite_article
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OperationRefused, operation
from open_garden_planner.ui.object_property_apply import (
    apply_object_properties,
    list_properties,
    object_type_command,
    valid_object_types,
)
from open_garden_planner.ui.operations.resolve import (
    item_uuid,
    object_type_name,
    refresh_soil_mismatches,
    resolve_item,
    resolve_plant,
    resolve_read_item,
)
from open_garden_planner.ui.plant_details_apply import plant_details_command, read_plant_details

if TYPE_CHECKING:
    from open_garden_planner.core.commands import Command, CommandManager, PlantSpeciesEditCommand
    from open_garden_planner.ui.operations.context import OpContext

_logger = logging.getLogger(__name__)


def _resolve_items(
    ctx: OpContext, item_ids: Any, *, allow_group_member: bool = False
) -> list[Any]:
    """Every id resolved for a write (``resolve_item``'s refusals) before anything is built.

    ``allow_group_member``: ``set_object_properties`` edits a member's own properties as
    the Properties panel does for a drilled-down member (#825, FR-DRILL-02). The table
    has no layer key; a member's layer stays its group's (``set_object_layer`` refuses a
    member)."""
    if not isinstance(item_ids, list) or not all(isinstance(i, str) for i in item_ids):
        raise PropertyRefused(
            "not_a_list", "item_ids must be a list of object id strings (from list_objects)."
        )
    if not item_ids:
        raise PropertyRefused("no_items", "Name at least one object in item_ids.")
    return [
        resolve_item(
            ctx, item_id, allow_group_member=allow_group_member, include_curves=True
        )
        for item_id in item_ids
    ]


def _ids(items: Iterable[Any]) -> list[str]:
    return list(dict.fromkeys(str(item_uuid(item)) for item in items))


def _changed_ids(command: Command) -> list[str]:
    """The objects a built command changes (a compound's parts, or the one).

    The builders return one item-level command per changed object, joined in a
    ``CompoundCommand`` when there are several. Each is one of the commands that
    name their item (``.item``): ``ChangePropertyCommand``,
    ``ChangeObjectTypeCommand`` or ``PlantInstanceEditCommand``.

    Raises:
        TypeError: a part names no item (a builder returned another command);
            a result must not report such a change as "nothing changed".
    """
    from open_garden_planner.core.commands import (
        ChangeObjectTypeCommand,
        ChangePropertyCommand,
        CompoundCommand,
        PlantInstanceEditCommand,
    )

    parts = command.commands if isinstance(command, CompoundCommand) else (command,)
    named = (ChangePropertyCommand, ChangeObjectTypeCommand, PlantInstanceEditCommand)
    items = []
    for part in parts:
        if not isinstance(part, named):
            raise TypeError(f"{type(part).__name__} does not name the item it changes")
        items.append(part.item)
    return _ids(items)


@operation(domain="properties", effect="read", gate="open")
def list_object_properties(ctx: OpContext, *, item_id: str) -> dict[str, Any]:
    """Every property one object has: key, value, type, limits or choices (#816).

    A read: an object on a locked layer can be read (``resolve_read_item``), and so can a
    member of a group, whose properties ``set_object_properties`` writes (#825).
    """
    item = resolve_read_item(ctx, item_id, allow_group_member=True, include_curves=True)
    return {
        "item_id": item_id,
        "object_type": object_type_name(item),
        "properties": list_properties(item),
        "object_types": [t.name for t in valid_object_types(item)],
    }


@operation(domain="properties", effect="plan_write", gate="write_token")
def set_object_properties(
    ctx: OpContext, *, item_ids: list[str], properties: dict[str, Any]
) -> dict[str, Any]:
    """Set table properties on several objects as ONE undo step (#816).

    Every id is resolved and every value validated against the table for every
    object before a command is built (``apply_object_properties``); a refusal
    leaves the plan and the undo stack untouched.
    """
    items = _resolve_items(ctx, item_ids, allow_group_member=True)
    if not isinstance(properties, Mapping) or not all(isinstance(k, str) for k in properties):
        raise PropertyRefused(
            "invalid_value", "properties must be an object of property keys to values."
        )
    command = apply_object_properties(items, properties)
    # read before the change: a raise here must leave the plan unchanged
    changed = _changed_ids(command)
    ctx.command_manager.execute(command)
    return {
        "action": "set_object_properties",
        "undo_description": command.english_description,
        "item_ids": _ids(items),
        "changed_item_ids": changed,
    }


def edit_item_properties(
    widget: Any, item: Any, values: Mapping[str, Any], command_manager: Any = None
) -> bool:
    """A GUI field's edit of ``item``: ``set_object_properties`` as ONE undo step (#826).

    The Properties panel's fields and the canvas items' menu toggles run the agent's
    operation with the app's context (``context.item_context``). Returns ``False``
    when nothing changed: the value already set (``unchanged``) pushes no step and
    shows nothing, as the GUI always did. Every other refusal is one these fields
    cannot produce (they offer valid values, on an object the user could select): it
    is logged, never raised out of a Qt slot.

    An item in no plan's scene (a loose item, or one in a bare ``QGraphicsScene`` that
    a panel built on its own shows) is no plan's object: there is no plan to write, and
    the table's command is applied to it directly, as the panel always did.
    """
    from open_garden_planner.ui.operations.context import in_plan_scene, item_context

    if not in_plan_scene(item):
        try:
            apply_object_properties([item], values).execute()
        except PropertyRefused:
            return False
        return True
    context = item_context(widget, item, command_manager)
    if context is None:  # pragma: no cover - an item with a scene has a context
        return False
    try:
        set_object_properties(context, item_ids=[str(item_uuid(item))], properties=dict(values))
    except OperationRefused as refused:
        if refused.code != "unchanged":
            _logger.warning("Property edit refused: %s", refused)
        return False
    return True


def edit_plant_details(widget: Any, item: Any, details: Mapping[str, Any]) -> bool:
    """A Plant Details panel edit: ``set_plant_details`` as ONE undo step (#826).

    The agent's operation, with the app's context (``context.item_context``): a lifetime
    date, a trait or an instance field. Returns ``False`` when nothing changed: the
    value already set (``unchanged``), or a plant in no plan's scene (no plan holds it;
    the panel never wrote one). Any other refusal is raised (an ``OperationRefused``,
    a ``ValueError``): the caller says what is wrong, as it did before.
    """
    from open_garden_planner.ui.operations.context import in_plan_scene, item_context

    if not in_plan_scene(item):
        return False
    context = item_context(widget, item)
    if context is None:  # pragma: no cover - an item in a plan's scene has a context
        return False
    try:
        set_plant_details(context, item_id=str(item_uuid(item)), details=dict(details))
    except OperationRefused as refused:
        if refused.code == "unchanged":
            return False
        raise
    return True


def run_object_type_change(
    manager: CommandManager | None, items: Iterable[Any], object_type: ObjectType
) -> Command:
    """Change every item's type as ONE undo step: the GUI's and the agent's body.

    The Properties panel's Type combo, the canvas context menu's Change Type and
    ``change_object_type`` all run this. ``manager`` is ``None`` only for an item
    outside a plan's scene (the change is then applied without an undo entry).

    Raises:
        PropertyRefused: ``no_items``, ``not_applicable`` or ``unchanged``
            (``object_type_command``); nothing has been changed.
    """
    command = _type_command(items, object_type)
    _run_type_command(manager, command)
    return command


def _type_command(items: Iterable[Any], object_type: ObjectType) -> Command:
    """``object_type_command``, with a batch of changes refreshing each layer's z ONCE.

    Every bed turned into a plain shape (or back) relinks its plants in the same step,
    and each relink re-derives its layer's stacking; twenty beds did that twenty times
    (round-6 review). ``ZBatchedCompoundCommand`` defers it to the end of the step.
    """
    from open_garden_planner.core.commands import CompoundCommand, ZBatchedCompoundCommand

    items = list(items)
    command = object_type_command(items, object_type)
    if isinstance(command, CompoundCommand):
        scene = next((item.scene() for item in items if item.scene() is not None), None)
        command = ZBatchedCompoundCommand(scene, command.commands)
    return command


def _run_type_command(manager: CommandManager | None, command: Command) -> None:
    """Execute a built type change: one undo step, or applied directly outside a scene."""
    if manager is not None:
        manager.execute(command)
    else:
        command.execute()


@operation(domain="properties", effect="plan_write", gate="write_token")
def change_object_type(
    ctx: OpContext, *, item_ids: list[str], object_type: str
) -> dict[str, Any]:
    """Change the type of several objects as ONE undo step (#816).

    The same body as the GUI's (:func:`run_object_type_change`): a shape's fill and
    stroke reset to the new type's style, a ridge-bearing building gains or loses
    its linked roof ridge in the same step, a line takes the new type's line look.
    """
    items = _resolve_items(ctx, item_ids)
    member = ObjectType.__members__.get(object_type) if isinstance(object_type, str) else None
    if member is None:
        raise PropertyRefused(
            "unknown_type",
            f"There is no object type {object_type!r}; list_object_properties names the "
            "types each object can become (object_types).",
        )
    # the GUI's builder and executor (run_object_type_change), split so the changed
    # ids are read before the change: a raise there must leave the plan unchanged
    command = _type_command(items, member)
    changed = _changed_ids(command)
    _run_type_command(ctx.command_manager, command)
    return {
        "action": "change_object_type",
        "undo_description": command.english_description,
        "item_ids": _ids(items),
        "changed_item_ids": changed,
    }


@operation(domain="properties", effect="read", gate="open")
def get_plant_details(ctx: OpContext, *, item_id: str) -> dict[str, Any]:
    """One plant's instance fields, dates, traits and species snapshot (#816).

    A plant that is a member of a group is read too (#825): its notes are on the
    drill-down's list (FR-DRILL-02), and ``set_plant_details`` writes them.
    """
    item = resolve_read_item(ctx, item_id, allow_group_member=True)
    return {"item_id": item_id, **read_plant_details(item)}


@operation(domain="properties", effect="plan_write", gate="write_token")
def set_plant_details(ctx: OpContext, *, item_id: str, details: dict[str, Any]) -> dict[str, Any]:
    """Set a plant's instance fields, dates and traits as ONE undo step (#816).

    Species fields are not accepted here: they have their own operation,
    ``set_plant_species_fields`` (#1168), which writes the app-wide plant library first
    (no undo reverses that) and then the plant's record and footprint as one step.
    """
    item = resolve_plant(ctx, item_id, "set_plant_details", allow_group_member=True)
    if not isinstance(details, Mapping) or not all(isinstance(k, str) for k in details):
        raise PropertyRefused(
            "invalid_value", "details must be an object of plant detail keys to values."
        )
    command = plant_details_command(item, details)
    ctx.command_manager.execute(command)
    return {
        "action": "set_plant_details",
        "undo_description": command.english_description,
        "item_ids": [item_id],
        "changed_item_ids": [item_id],
    }


def _item_radius(item: Any) -> float | None:
    """The plant's drawn footprint radius in cm, read the panel's way."""
    value = getattr(item, "radius", None)
    try:
        if callable(value):
            return float(value())
        if isinstance(value, (int, float)):
            return float(value)
    except Exception:
        pass
    fallback = getattr(item, "_radius", None)
    return float(fallback) if isinstance(fallback, (int, float)) else None


def _species_edit_fields(old_species: dict[str, Any], fields: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """The whole species record after ``fields``, and which of them really change.

    The base is the plant's current record completed with the model's defaults, exactly as
    the Plant Details panel holds it (``PlantSpeciesData.from_dict``); every value is
    checked with the one table in ``core/plant_species_fields.py``.

    Raises:
        OperationRefused: ``invalid_value`` (a field of the wrong kind or out of range) or
            ``unknown_field``.
    """
    from open_garden_planner.core.plant_species_fields import (
        SPECIES_FIELD_KEYS,
        SPECIES_FIELDS,
        SPECIES_FIELDS_BY_KEY,
        clean_species_value,
    )
    from open_garden_planner.models.plant_data import PlantSpeciesData

    unknown = [key for key in fields if key not in SPECIES_FIELDS_BY_KEY]
    if unknown:
        raise OperationRefused(
            "unknown_field",
            f"{unknown[0]!r} is not an editable species field; the fields are: "
            f"{', '.join(SPECIES_FIELD_KEYS)}.",
        )
    try:
        edited = PlantSpeciesData.from_dict(old_species).to_dict()
    except (KeyError, ValueError, TypeError):
        raise OperationRefused(
            "invalid_value",
            "The plant's species data is incomplete; give it a species with set_species "
            "first.",
        ) from None
    changed: list[str] = []
    for field in SPECIES_FIELDS:
        if field.key not in fields:
            continue
        try:
            value = clean_species_value(field, fields[field.key])
        except ValueError as exc:
            raise OperationRefused("invalid_value", str(exc)) from None
        if edited.get(field.key) != value:
            changed.append(field.key)
        edited[field.key] = value
    return edited, changed


def _species_resize_radii(
    item: Any,
    old_species: dict[str, Any] | None,
    new_species: dict[str, Any],
) -> tuple[float | None, float | None]:
    """Compute (old_radius, new_radius) for a species-dict edit (#558, #1168).

    Precedence: an explicit spacing override, an explicit current/measured
    spread, or a custom footprint (drawn radius != old species size) wins
    and the edit resizes nothing. A cleared max_spread preserves geometry
    rather than collapsing it. Otherwise the footprint diameter follows
    max_spread_cm, preserving center + rotation pivot via
    set_radius_centered.

    When the old species has no max_spread there is no species size to
    conflict with, so the edit adopts the new size even if the drawn
    radius was hand-placed (undoable, and documented here rather than
    silently kept).
    """
    try:
        old_max = (old_species or {}).get("max_spread_cm")
        new_max = new_species.get("max_spread_cm")
    except Exception:
        return None, None
    if new_max == old_max:
        return None, None
    if new_max is None:
        return None, None
    try:
        new_max_f = float(new_max)
    except Exception:
        return None, None
    if not new_max_f > 0:
        return None, None
    try:
        if getattr(item, "spacing_radius_cm", None) is not None:
            return None, None
    except Exception:
        pass
    try:
        instance = getattr(item, "metadata", {}).get("plant_instance", {}) or {}
        if instance.get("current_spread_cm") is not None or instance.get("current_diameter_cm") is not None:
            return None, None
    except Exception:
        pass
    get_radius = getattr(item, "radius", None)
    current_r: float | None = None
    try:
        if callable(get_radius):
            current_r = float(get_radius())
        elif isinstance(get_radius, (int, float)):
            current_r = float(get_radius)
    except Exception:
        current_r = None
    if current_r is None:
        get_r = getattr(item, "_radius", None)
        try:
            current_r = float(get_r) if isinstance(get_r, (int, float)) else None
        except Exception:
            current_r = None
    if current_r is None or not hasattr(item, "set_radius_centered"):
        return None, None
    if old_max is not None:
        try:
            if abs(current_r - float(old_max) / 2.0) > 1.0:
                return None, None
        except Exception:
            return None, None
    new_radius = new_max_f / 2.0
    if abs(new_radius - current_r) < 1e-6:
        return None, None
    return current_r, new_radius


def _write_species_to_library(
    ctx: OpContext, edited: dict[str, Any]
) -> tuple[str | None, str | None]:
    """Save the edited record to the custom-plant library, outside undo (#559, #1168).

    The Plant Details panel's own rule: a custom record is updated in place, and a record
    from an API (or one with no library entry) becomes a new custom plant whose id is
    stamped onto ``edited``. Returns ``(plant_id, "created" | "updated")``.
    """
    from open_garden_planner.ui.operations.libraries import save_custom_plant

    plant_id = str(edited.get("source_id") or "")
    if (
        edited.get("data_source") == "custom"
        and plant_id
        and ctx.plant_library.get_plant(plant_id) is not None
    ):
        result = save_custom_plant(ctx, plant_id=plant_id, fields=edited, trusted=True)
        return str(result["plant_id"]), "updated"
    edited["data_source"] = "custom"
    result = save_custom_plant(ctx, fields=edited, trusted=True)
    new_id = str(result["plant_id"])
    edited["source_id"] = new_id
    return new_id, "created"


def species_fields_command(
    library_ctx: OpContext, item: Any, fields: Mapping[str, Any]
) -> tuple[PlantSpeciesEditCommand, list[str], str | None, str | None]:
    """ONE ``PlantSpeciesEditCommand`` for a species-field edit; nothing is changed here.

    ``library_ctx`` supplies the custom-plant library (and its refresh hook): the app's
    context when the operation runs, ``library_context(widget)`` for the panel's no-plan
    fallback. The library write happens HERE, before the command is built, and is not
    undoable (#559): a failure raises before the plan changes.

    Returns:
        The command, the fields that really change, the custom-library record's id and
        whether it was ``"created"`` or ``"updated"``.

    Raises:
        OperationRefused: ``no_species`` (the plant carries no species record),
            ``unchanged``, ``unknown_field``, ``invalid_value``, and whatever
            ``save_custom_plant`` refuses (for example ``save_failed``).
    """
    from open_garden_planner.core.commands import PlantSpeciesEditCommand
    from open_garden_planner.services.bundled_species_db import merge_calendar_data

    old_species_raw = getattr(item, "metadata", {}).get("plant_species")
    if not isinstance(old_species_raw, dict):
        raise OperationRefused(
            "no_species",
            f"{item_uuid(item)} has no species data yet; give it a species with "
            "set_species first.",
        )
    old_species = dict(old_species_raw)
    edited, changed = _species_edit_fields(old_species, fields)
    if not changed:
        raise OperationRefused(
            "unchanged", f"{item_uuid(item)} already has these species fields; nothing to change."
        )
    plant_id, library_detail = _write_species_to_library(library_ctx, edited)
    new_species = merge_calendar_data(edited)
    # The bundled overlay must not silently discard what was just edited:
    # ``merge_calendar_data`` prioritises the bundled DB, and ``family``/
    # ``nutrient_demand`` are both calendar fields AND form fields. On this edit
    # path the committed values win; the overlay still fills every other calendar
    # field (#559).
    for key in ("family", "nutrient_demand"):
        new_species[key] = edited.get(key)
    old_radius, new_radius = _species_resize_radii(item, old_species, new_species)
    old_spacing = getattr(item, "spacing_radius_cm", None)
    command = PlantSpeciesEditCommand(
        item,
        old_species,
        new_species,
        old_radius=old_radius,
        new_radius=new_radius,
        old_spacing_override=old_spacing,
        new_spacing_override=old_spacing,
    )
    command._cmd_kind = "species"  # type: ignore[attr-defined]
    return command, changed, plant_id, library_detail


def _finish_species_edit(item: Any) -> None:
    """Repaint the plant and tell the plan's derived views it changed (no command)."""
    from open_garden_planner.ui.canvas.items.garden_item import note_plan_changed

    if hasattr(item, "prepareGeometryChange"):
        item.prepareGeometryChange()
    if hasattr(item, "update"):
        item.update()
    note_plan_changed(item.scene())


@operation(domain="properties", effect="plan_write", gate="write_token")
def set_plant_species_fields(
    ctx: OpContext,
    *,
    item_id: str,
    fields: dict[str, Any],
    merge_into_last: bool = False,
) -> dict[str, Any]:
    """Change one placed plant's own species fields as ONE undo step (#1168).

    The fields are the Plant Details panel's species fields (``core/plant_species_fields``):
    common and scientific name, family, cycle, flower type, pollination, sun and water
    needs, maximum height and spread, edibility, hardiness, pH and the nutrient demands.
    The same order as the panel: the custom-plant library record is written first (an
    API-sourced record becomes a custom plant; NOT an undo step, #559), then the plant's
    merged species record and, when the footprint follows the species size, its radius are
    one ``PlantSpeciesEditCommand``.

    ``merge_into_last`` is GUI-only (``core.operations.GUI_ONLY_KWARGS``): a spin drag's
    tick folds into the gesture's first command instead of pushing one step per tick.
    """
    item = resolve_plant(ctx, item_id, "set_plant_species_fields", allow_group_member=True)
    if not isinstance(fields, Mapping):
        raise OperationRefused(
            "invalid_value", "fields must be an object of species field keys to values."
        )
    from open_garden_planner.core.commands import PlantSpeciesEditCommand

    command, changed, plant_id, library_detail = species_fields_command(ctx, item, fields)
    manager = ctx.command_manager
    pending = manager.peek_undo() if merge_into_last else None
    if (
        merge_into_last
        and isinstance(pending, PlantSpeciesEditCommand)
        and getattr(pending, "_cmd_kind", None) == "species"
        and getattr(pending, "_item", None) is item
    ):
        pending.merge_from(command)
    else:
        manager.execute(command)
    _finish_species_edit(item)
    refresh_soil_mismatches(ctx)
    return {
        "action": "set_plant_species_fields",
        "item_id": item_id,
        "undo_description": command.english_description,
        "changed_fields": changed,
        "radius_cm": _item_radius(item),
        "max_spread_cm": item.metadata["plant_species"].get("max_spread_cm"),
        "custom_plant_id": plant_id,
        "custom_plant_detail": library_detail,
    }


def edit_plant_species_fields(
    widget: Any,
    item: Any,
    fields: Mapping[str, Any],
    command_manager: Any = None,
    *,
    merge_into_last: bool = False,
) -> bool:
    """A Plant Details panel species edit: ``set_plant_species_fields`` as ONE undo step.

    Returns ``False`` (nothing pushed, nothing shown) when the edit changes nothing or is
    refused: the panel's widgets offer only valid values on a plant the user could select,
    so a refusal is logged, never raised out of a Qt slot. A plant in no plan's scene (a
    loose item in a test) has no plan to write: its record and footprint are edited
    directly, as the panel always did.
    """
    from open_garden_planner.ui.operations.context import (
        in_plan_scene,
        item_context,
        library_context,
    )

    if not in_plan_scene(item):
        try:
            command, _changed, _plant_id, _detail = species_fields_command(
                library_context(widget), item, fields
            )
        except OperationRefused as refused:
            if refused.code != "unchanged":
                _logger.warning("Plant species edit refused: %s", refused)
            return False
        command.execute()
        _finish_species_edit(item)
        return True
    context = item_context(widget, item, command_manager)
    if context is None:  # pragma: no cover - an item in a plan's scene has a context
        return False
    try:
        set_plant_species_fields(
            context,
            item_id=str(item_uuid(item)),
            fields=dict(fields),
            merge_into_last=merge_into_last,
        )
    except OperationRefused as refused:
        if refused.code != "unchanged":
            _logger.warning("Plant species edit refused: %s", refused)
        return False
    return True


@operation(domain="properties", effect="plan_write", gate="write_token")
def set_object_height(
    ctx: OpContext, *, item_id: str, height_cm: float | None
) -> dict[str, Any]:
    """Set (a number) or clear (``None``) an object's explicit vertical height (#1043).

    The write is the table's ``object_height_cm`` row, the one the Properties panel's
    "Object height" field builds (``property_command``), so undo, redo, the dirty flag
    and the 3D/shadow refresh behave exactly as for a user edit. The value is checked
    first (``core/agent/edits.validate_object_height``): 0 is refused here although the
    panel's 0 means "Auto", so a stray zero cannot silently remove a height.

    A request that changes nothing pushes no undo step and returns ``changed=False``:
    the published tool description promised that before #813, and an existing tool's
    contract is not changed (ADR-084 addendum on ``set_object_height``). The resolved
    height echoed back is read through ``get_object_height``'s own resolver on a fresh
    snapshot, so the two cannot disagree.
    """
    from open_garden_planner.core import object_height as oh
    from open_garden_planner.core.agent import edits, site_queries
    from open_garden_planner.core.object_properties import spec_for
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.object_property_apply import item_facts, property_command

    item = resolve_item(ctx, item_id, include_curves=True)
    try:
        new_value = edits.validate_object_height(height_cm)
    except ValueError as exc:
        raise OperationRefused("invalid_value", str(exc)) from None
    # The table's own rule for the panel's height field (``shows_height_field``
    # on an object with a type and metadata), so the panel and the agent agree.
    if not spec_for("object_height_cm").applies(item_facts(item)):
        kind = object_type_name(item)
        raise OperationRefused(
            "not_applicable",
            f"{item_id} is {indefinite_article(kind)} {kind}, which has no vertical "
            "height to set.",
        )
    old_value = oh.explicit_height_cm(item.metadata)
    command = property_command(item, "object_height_cm", new_value)
    if command is not None:
        ctx.command_manager.execute(command)
    snapshot = ctx.project_manager.snapshot_dict(ctx.scene, as_of_date=ctx.plan_date())
    info = site_queries.get_object_height(snapshot, item_id)
    if info is None:  # pragma: no cover - the item was just resolved
        raise OperationRefused("unknown_id", f"No object with id {item_id}")
    return {
        "item_id": item_id,
        "changed": command is not None,
        "undo_description": command.english_description if command is not None else None,
        "explicit_height_cm": oh.explicit_height_cm(item.metadata),
        "previous_explicit_height_cm": old_value,
        "height_cm": info.height_cm,
        "height_m": info.height_m,
        "source": info.source,
        "as_of_date": info.as_of_date,
    }
