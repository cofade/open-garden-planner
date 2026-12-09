"""Plant details as one request: instance fields, lifetime dates, traits (#816).

The Plant Details panel edits three groups of a plant's data, each through its
own command:

- the **instance fields** in ``metadata["plant_instance"]``
  (``PlantInstanceEditCommand``: the whole dict is replaced, an empty value
  removes the key);
- the **lifetime dates** ``planting_date`` / ``removal_date`` in the same dict
  (``object_property_apply.lifetime_date_command``: checked against the plan's
  date range and against each other);
- the **traits** ``permaculture_layer`` / ``functions`` in the plant's species
  snapshot (``object_property_apply.trait_command``; never the machine-wide
  library).

:func:`plant_details_command` validates a request over all three first and
builds ONE command, the step the #816 operation ``set_plant_details`` executes.
:func:`plant_instance_command` is the panel's single-field instance edit, the same
rule. Species FIELDS (name, spread, ...) are not edited here: the panel writes the
app-wide plant library first, which cannot be undone; that decision moved to #822.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from open_garden_planner.core.commands import Command, CompoundCommand, PlantInstanceEditCommand
from open_garden_planner.core.object_properties import PropertyRefused
from open_garden_planner.core.object_types import is_plant_type
from open_garden_planner.ui.object_property_apply import (
    DATE_LABELS,
    TRAIT_VALUES,
    instance_state,
    lifetime_date_command,
    plant_instance,
    trait_command,
)

__all__ = [
    "DATE_FIELDS",
    "INSTANCE_FIELDS",
    "TRAIT_FIELDS",
    "plant_details_command",
    "plant_instance_command",
    "read_plant_details",
]

#: The instance fields and their value kind.
INSTANCE_FIELDS: dict[str, str] = {
    "variety_cultivar": "text",
    "current_height_cm": "size",
    "current_spread_cm": "size",
    "notes": "text",
    "custom_fields": "text_map",
    "seed_packet_id": "text",
}
#: The lifetime dates (ISO ``YYYY-MM-DD`` text, ``None`` clears).
DATE_FIELDS: tuple[str, ...] = tuple(DATE_LABELS)
#: The traits of the species snapshot.
TRAIT_FIELDS: tuple[str, ...] = tuple(TRAIT_VALUES)

#: The panel's spin-box limit for a measured height or spread, in cm.
MAX_SIZE_CM = 10000.0


def _require_plant(item: Any) -> None:
    if not is_plant_type(getattr(item, "object_type", None)) or not isinstance(
        getattr(item, "metadata", None), dict
    ):
        raise PropertyRefused("not_applicable", "Only a tree, shrub or perennial has plant details.")


def _normalise_instance_value(key: str, value: Any) -> Any:
    """The value as the panel stores it; ``None`` removes the key."""
    kind = INSTANCE_FIELDS.get(key)
    if kind is None:
        raise PropertyRefused(
            "unknown_property",
            f"{key!r} is not a plant detail; use one of "
            f"{', '.join([*INSTANCE_FIELDS, *DATE_FIELDS, *TRAIT_FIELDS])}.",
        )
    if value is None or value == "":
        return None
    if kind == "text":
        if not isinstance(value, str):
            raise PropertyRefused("invalid_value", f"{key} must be text.")
        return value
    if kind == "size":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise PropertyRefused("invalid_value", f"{key} must be a number of cm or null.")
        if not 0 <= value <= MAX_SIZE_CM:
            raise PropertyRefused("out_of_range", f"{key} must be from 0 to 10000 cm or null.")
        return float(value) if value > 0 else None  # 0 = not measured, as in the panel
    if not isinstance(value, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in value.items()
    ):
        raise PropertyRefused("invalid_value", f"{key} must be a map of text to text.")
    return dict(value) if value else None


def _instance_with(
    item: Any, changes: Mapping[str, Any]
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """The instance before (``None`` when the plant has no dict there, so the undo
    puts back what was: no key, or ``null``) and after ``changes``."""
    old = plant_instance(item.metadata) if instance_state(item.metadata) == "dict" else None
    new = dict(old or {})
    for key, value in changes.items():
        if value is None:
            new.pop(key, None)
        else:
            new[key] = value
    return old, new


def _instance_edit(item: Any, changes: Mapping[str, Any]) -> tuple[Command | None, dict[str, Any]]:
    """The one ``PlantInstanceEditCommand`` builder (``None`` when nothing changes),
    and the instance dict as it will be after it."""
    old, new = _instance_with(item, changes)
    if new == (old or {}):
        return None, new
    null = instance_state(item.metadata) == "other"
    return PlantInstanceEditCommand(item, old, new, old_null=null), new


def plant_instance_command(item: Any, key: str, value: Any) -> Command | None:
    """One instance field (the panel's edit); ``None`` when nothing changes."""
    command, _new = _instance_edit(item, {key: _normalise_instance_value(key, value)})
    return command


def read_plant_details(item: Any) -> dict[str, Any]:
    """Instance fields, dates, traits and the species snapshot of one plant."""
    _require_plant(item)
    instance = plant_instance(item.metadata)
    species = item.metadata.get("plant_species")
    species = species if isinstance(species, dict) else {}
    from open_garden_planner.core.plant_art.recipe_edit import read_plant_recipe

    return {
        "instance": {key: instance.get(key) for key in INSTANCE_FIELDS},
        "dates": {key: instance.get(key) for key in DATE_FIELDS},
        "traits": {
            "permaculture_layer": species.get("permaculture_layer", "unknown"),
            "functions": list(species.get("functions", [])),
        },
        "species": dict(species),
        # the 3D recipe the panel's section shows: stored overrides + the effective one
        "recipe": read_plant_recipe(item),
    }


def plant_details_command(item: Any, values: Mapping[str, Any]) -> Command:
    """ONE command for instance fields, dates and traits; nothing is changed here.

    Every key and value is checked first (dates against the plan's range and
    against each other, as they will be after the request); a request that
    changes nothing is refused.

    Raises:
        PropertyRefused: ``not_applicable``, ``no_properties``,
            ``unknown_property``, ``invalid_value``, ``out_of_range``,
            ``unchanged``.
    """
    _require_plant(item)
    if not values:
        raise PropertyRefused("no_properties", "Name at least one plant detail to set.")
    if any(key in values for key in TRAIT_FIELDS) and not isinstance(
        item.metadata.get("plant_species"), dict
    ):
        # the traits live on the species snapshot; without one there is nowhere to
        # write them (trait_command would answer "no change", a misleading refusal)
        raise PropertyRefused(
            "not_applicable",
            "This plant has no species data yet, so it has no traits; give it a species "
            "with set_species first.",
        )
    instance_changes = {
        key: _normalise_instance_value(key, value)
        for key, value in values.items() if key not in DATE_FIELDS and key not in TRAIT_FIELDS
    }
    instance_command, new = _instance_edit(item, instance_changes)
    commands: list[Command] = [] if instance_command is None else [instance_command]
    # each date is checked against the instance as it will be after this request
    # an empty text removes a date, as it removes an instance field
    dates = {key: (None if values[key] == "" else values[key])
             for key in DATE_FIELDS if key in values}
    after = dict(new)
    after.update({key: value for key, value in dates.items() if value is not None})
    for key in [k for k, v in dates.items() if v is None]:
        after.pop(key, None)
    for key, value in dates.items():
        command = lifetime_date_command(item, key, value, instance=after)
        if command is not None:
            commands.append(command)
    for key in TRAIT_FIELDS:
        if key in values:
            command = trait_command(item, key, values[key])
            if command is not None:
                commands.append(command)
    if not commands:
        raise PropertyRefused("unchanged", "The plant already has these details; nothing was changed.")
    return commands[0] if len(commands) == 1 else CompoundCommand(commands)
