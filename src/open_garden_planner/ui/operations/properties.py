"""Property operations (#816): the object property table, type change and plant details.

The bodies behind ``list_object_properties``, ``set_object_properties``,
``change_object_type``, ``get_plant_details`` and ``set_plant_details``. Each is a
thin wrapper: it resolves the agent's ids with the shared refusal rules
(``resolve.py``) and hands the items to the ONE builder the GUI uses too:

- ``ui/object_property_apply.apply_object_properties`` (every Properties panel edit
  builds its command from the same table, ``core/object_properties.py``);
- :func:`run_object_type_change` here, which the Properties panel's Type combo and
  the canvas context menu's Change Type call with the selection;
- ``ui/plant_details_apply.plant_details_command`` (the Plant Details panel's
  instance edit uses the same rule).

The GUI runs the same operations (#826): the Properties panel's fields, the canvas
items' menu toggles and the Plant Details panel's fields call
:func:`edit_item_properties` and :func:`edit_plant_details`, which pass the item's
id to ``set_object_properties`` / ``set_plant_details`` with the app's context. The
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
    resolve_item,
    resolve_plant,
    resolve_read_item,
)
from open_garden_planner.ui.plant_details_apply import plant_details_command, read_plant_details

if TYPE_CHECKING:
    from open_garden_planner.core.commands import Command, CommandManager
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


def _relinked_ids(command: Command) -> list[str]:
    """The plants whose bed link the type-change command's membership step changed (#1135).

    Unlike ``_changed_ids`` this walks past parts that have no membership: a compound
    type change can join parts that name an item but carry no ``BedMembershipChange``.
    The plants are read AFTER execution: the command builds its membership on the first
    execute.
    """
    from open_garden_planner.core.commands import ChangeObjectTypeCommand, CompoundCommand

    parts = command.commands if isinstance(command, CompoundCommand) else (command,)
    plants = [
        plant
        for part in parts
        if isinstance(part, ChangeObjectTypeCommand)
        for plant in part.relinked_plants
    ]
    return _ids(plants)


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
    if context is None:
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
    if context is None:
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
    A change that makes an object a plant-parent or stops it being one also
    re-decides bed links in the same step; ``relinked_plant_ids`` names the plants
    whose link that changed (#1135).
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
        "relinked_plant_ids": _relinked_ids(command),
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

    Species fields are not accepted here: save the edited record with
    ``save_custom_plant`` and apply it with ``apply_custom_species`` (#1168), or choose a
    bundled species with ``set_species``. A plant's species changes only by applying a
    library record.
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
    if info is None:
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
