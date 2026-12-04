"""The guild operations: templates, and guilds in the plan (#822, ADR-084).

A guild template is a JSON file, bundled with the app (read only) or the user's own in the
app's data folder; saving one is an app-wide write that is not on the undo stack
(``save_guild_template``). A guild in the plan is plants carrying ``metadata["guild"]``:
inserting one, adding a plant to one and removing a plant from one are each ONE undo step
(``insert_guild``, ``add_to_guild``, ``remove_from_guild``), built from the commands the
Insert Guild dialog and the right-click entries always used (``core/guild_commands.py``).

The dialogs keep their questions (which template, which guild and role); each answer is a
parameter here. Nothing in this module opens a window or reads the selection.
"""

from __future__ import annotations

import math
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from PyQt6.QtCore import QPointF

from open_garden_planner.core.guild_commands import (
    GuildMembershipCommand,
    guild_members,
    guild_plant_bounds,
    prepare_guild,
    remove_membership,
)
from open_garden_planner.core.object_types import is_plant_type
from open_garden_planner.core.operations import OperationRefused, operation
from open_garden_planner.models.guild import GuildTemplate
from open_garden_planner.models.guild_errors import GuildValidationError, validated_function
from open_garden_planner.models.plant_data import PlantFunction
from open_garden_planner.ui.operations.libraries import APP_DATA_REASON, species_record

if TYPE_CHECKING:
    from open_garden_planner.ui.operations.context import OpContext

#: What an agent should do about a validation error of ``prepare_guild``, by its code.
_HINTS = {
    "name": "Pass a non-empty name for the guild instance.",
    "unresolved_centre": "Pass centre_species, a catalogue species key (see garden://species).",
    "centre_function": "Choose a centre_species that records the function the template needs.",
    "centre_species": "The template needs a specific centre species; see list_guild_templates.",
    "unresolved": "Pass selections with a catalogue species key for each role that fails.",
    "member_function": "Choose a species whose recorded functions include the role's function.",
    "layer": "Unlock and show the plants' layers first (set_layer_property).",
    "bounds": "Choose x and y further inside the plan, or a template with a smaller radius.",
    "centre": "existing_centre_id must be a plant of the open plan.",
    "occupied": "Remove the plant from its guild first (remove_from_guild).",
}


def _refusal(error: GuildValidationError) -> OperationRefused:
    hint = _HINTS.get(error.code, "See list_guild_templates for the template's roles.")
    return OperationRefused(error.code, f"{error}. {hint}")


def _without_paths(text: str, library: Any) -> str:
    """``text`` with the template folders taken out (a loader's OSError names them)."""
    for folder in (library.user_dir, library.bundled_dir):
        text = text.replace(str(folder), "<templates>").replace(
            Path(folder).as_posix(), "<templates>"
        )
    return text


# -- templates -------------------------------------------------------------------------


@operation(domain="guilds", effect="read", gate="write_token")
def list_guild_templates(ctx: OpContext) -> dict[str, Any]:
    """Every guild template, bundled and the user's own, and the user files that failed."""
    library = ctx.guild_library()
    templates = []
    for template in library.templates.values():
        record = template.to_dict()
        templates.append(
            {
                "template_id": record.pop("id"),
                **record,
                "bundled": template.id not in library.user_paths,
            }
        )
    return {
        "templates": templates,
        "errors": [
            {"file": name, "reason": _without_paths(reason, library)}
            for name, reason in library.errors
        ],
    }


#: The refusal codes ``save_guild_template`` raises literally; the template editor maps
#: each to its own text (``tests/unit/test_gui_refusal_messages.py``). A
#: ``GuildValidationError`` code cannot reach the editor: it validates the template
#: itself before it saves.
SAVE_TEMPLATE_CODES = frozenset({
    "invalid_template", "bundled_template", "template_exists", "unresolved_centre",
    "unresolved", "member_function", "save_failed",
})


@operation(domain="guilds", effect="app_data", gate="write_token", undo="not_undoable",
           reason=APP_DATA_REASON)
def save_guild_template(
    ctx: OpContext, *, template: dict[str, Any], replace_existing: bool = False
) -> dict[str, Any]:
    """Save a USER guild template (the editor's Save).

    ``template`` is the template's own fields (``id``, ``version``, ``name``, ``centre``,
    ``roles`` ...). The editor's checks are made here, before anything is written: the
    template is valid, the id is not a bundled template's, the centre and every suggested
    species are in the catalogue and record the function their role needs."""
    library = ctx.guild_library()
    try:
        checked = GuildTemplate.from_dict(template)
    except GuildValidationError as error:
        raise OperationRefused(error.code, f"{error}.") from None
    except Exception as exc:  # a template is untrusted input (invariant 14)
        raise OperationRefused(
            "invalid_template", f"The template is not valid ({type(exc).__name__}: {exc})."
        ) from None
    if checked.id in library.templates and checked.id not in library.user_paths:
        raise OperationRefused(
            "bundled_template",
            f"{checked.id!r} is a bundled template and cannot be changed. Save your own "
            "template under a new id (list_guild_templates shows the ids in use).",
        )
    if checked.id in library.user_paths and not replace_existing:
        raise OperationRefused(
            "template_exists",
            f"A template with the id {checked.id!r} already exists. Pass "
            "replace_existing=True to overwrite it, or choose a new id.",
        )
    from open_garden_planner.services.species_catalog import offline_catalog

    catalog = offline_catalog(ctx.plant_library)
    if not checked.centre.startswith("function:") and checked.centre not in catalog:
        raise OperationRefused(
            "unresolved_centre",
            f"The centre species {checked.centre!r} is not in the catalogue. Use a key from "
            "the garden://species resource, a custom plant's id, or 'function:<function>'.",
        )
    for role in checked.roles:
        if not role.suggested_species:
            raise OperationRefused(
                "unresolved",
                f"The role {role.function!r} has no suggested species; give at least one.",
            )
        for key in role.suggested_species:
            if key not in catalog or role.function not in catalog[key].get("functions", []):
                raise OperationRefused(
                    "member_function",
                    f"{key!r} is not a catalogue species that records the function "
                    f"{role.function!r}; choose another suggested species for that role.",
                )
    # Asked BEFORE the save: afterwards a new template is in user_paths too.
    existed = checked.id in library.user_paths
    try:
        library.save(checked)
    except OSError as exc:
        raise OperationRefused(
            "save_failed",
            f"The template could not be written ({exc.__class__.__name__}); nothing was changed.",
        ) from None
    return {
        "action": "save_guild_template",
        "template_id": checked.id,
        "detail": "replaced" if existed else "saved",
    }


# -- guilds in the plan -----------------------------------------------------------------


def _plants(ctx: OpContext) -> list[Any]:
    return [
        item
        for item in ctx.scene.items()
        if hasattr(item, "object_type") and is_plant_type(item.object_type)
        and ctx.scene.is_present(item)
    ]


def _top_level_id(item: Any) -> str:
    root = item
    while root.parentItem() is not None and hasattr(root.parentItem(), "item_id"):
        root = root.parentItem()
    return str(root.item_id)


@operation(domain="guilds", effect="read", gate="open")
def list_guilds(ctx: OpContext) -> dict[str, Any]:
    """Every guild in the plan, computed now (the panel's list is debounced)."""
    from open_garden_planner.models.plant_data import species_key
    from open_garden_planner.services.guild_service import compute_guilds

    plants = _plants(ctx)
    by_id = {str(item.item_id): item for item in plants}
    snapshots = [
        {
            "item_id": str(item.item_id),
            "guild": deepcopy(item.metadata.get("guild")),
            "functions": deepcopy(item.metadata["plant_species"].get("functions", []))
            if isinstance(item.metadata.get("plant_species"), dict)
            else [],
        }
        for item in plants
    ]
    statuses, _errors = compute_guilds(snapshots)
    guilds = []
    for status in statuses:
        centre = by_id[status.centre_id]
        centre_point = centre.mapToScene(guild_plant_bounds(centre).center())
        members = []
        for member_id in status.member_ids:
            item = by_id[member_id]
            species = item.metadata.get("plant_species")
            members.append(
                {
                    "item_id": member_id,
                    "top_level_id": _top_level_id(item),
                    "role": item.metadata["guild"]["role"],
                    "species_key": species_key(
                        {k: str(species.get(k) or "") for k in ("source_id", "scientific_name",
                                                                "common_name")}
                    ) if isinstance(species, dict) else "",
                    "name": getattr(item, "name", "") or "",
                }
            )
        members.sort(key=lambda m: (m["role"] != "centre", m["role"], m["item_id"]))
        guilds.append(
            {
                "guild_id": status.guild_id,
                "name": status.name,
                "template_id": centre.metadata["guild"]["template"]["id"],
                "centre_id": status.centre_id,
                "centre": [centre_point.x(), centre_point.y()],
                "members": members,
                "missing": dict(status.missing),
                "complete": not status.missing,
            }
        )
    guilds.sort(key=lambda g: (g["name"], g["guild_id"]))
    return {"guilds": guilds}


def _finite(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise OperationRefused("not_a_number", f"{field} must be a finite number in centimetres.")
    return float(value)


@operation(domain="guilds", effect="plan_write", gate="write_token")
def insert_guild(
    ctx: OpContext,
    *,
    template_id: str,
    name: str,
    x: float | None = None,
    y: float | None = None,
    centre_species: str | None = None,
    existing_centre_id: str | None = None,
    selections: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Insert a guild from a template: the centre plant and its members, ONE undo step.

    The same ``prepare_guild`` the Insert Guild dialog runs checks everything before the
    plan changes (the name, the species, the layers, the canvas bounds); its refusal comes
    back as a sentence. With ``existing_centre_id`` a plant already in the plan is the
    centre and only the members are created around it."""
    library = ctx.guild_library()
    found = library.templates.get(template_id) if isinstance(template_id, str) else None
    if found is None:
        raise OperationRefused(
            "unknown_template",
            f"No guild template has the id {template_id!r}. See list_guild_templates.",
        )
    from open_garden_planner.services.species_catalog import offline_catalog

    catalog = offline_catalog(ctx.plant_library)
    existing: Any = None
    if existing_centre_id is not None:
        try:
            existing = ctx.scene.find_item_by_id(UUID(existing_centre_id))
        except (ValueError, TypeError):
            raise OperationRefused(
                "invalid_id", f"Not a valid object id: {existing_centre_id!r}."
            ) from None
        if existing is None:
            raise OperationRefused(
                "unknown_object", f"No object with id {existing_centre_id}; see list_objects."
            )
        centre_point = QPointF(0.0, 0.0)  # the plant's own position is used
    else:
        if x is None or y is None:
            raise OperationRefused(
                "position_required",
                "Pass x and y (scene centimetres, y grows north) for the centre, or "
                "existing_centre_id.",
            )
        centre_point = QPointF(_finite(x, "x"), _finite(y, "y"))
    choices: dict[str, str] = {}
    if selections is not None:
        if not isinstance(selections, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in selections.items()
        ):
            raise OperationRefused(
                "invalid_selections", "selections must map a role (a function) to a species key."
            )
        choices.update(selections)
    if centre_species is not None:
        choices["centre"] = centre_species
    for role, key in list(choices.items()):
        # An agent says "Apple tree"; the catalogue is keyed by scientific name.
        if key not in catalog:
            record = species_record(ctx, key)
            if record is not None:
                from open_garden_planner.models.plant_data import species_key

                canonical = species_key(record.to_dict())
                if canonical in catalog:
                    choices[role] = canonical
    try:
        command = prepare_guild(
            ctx.scene, found, catalog, name if isinstance(name, str) else "", centre_point,
            selections=choices, existing_centre=existing,
            auto_assign=bool(ctx.project_manager.auto_assign_permaculture_layers),
        )
    except GuildValidationError as error:
        raise _refusal(error) from None
    changes = command.membership.changes
    guild_id = str(changes[0][2]["guild_id"]) if changes[0][2] else ""
    ctx.command_manager.execute(command)
    return {
        "action": "insert_guild",
        "undo_description": command.english_description,
        "guild_id": guild_id,
        "item_ids": [str(item.item_id) for item, _old, _new in changes],
        "dissolved_guild_id": None,
    }


def _guild_plant(ctx: OpContext, item_id: str) -> Any:
    """The plant an id names, for a membership change.

    Like the right-click entries, this works on a plant inside a group (drill-down) and on
    one on a locked layer: a guild link is metadata, not geometry."""
    try:
        uuid = UUID(item_id)
    except (ValueError, TypeError):
        raise OperationRefused("invalid_id", f"Not a valid object id: {item_id!r}.") from None
    item = ctx.scene.find_item_by_id(uuid)
    if item is None:
        raise OperationRefused(
            "unknown_object", f"No object with id {item_id}; see list_objects."
        )
    if not is_plant_type(getattr(item, "object_type", None)):
        from open_garden_planner.ui.operations.resolve import object_type_name

        raise OperationRefused(
            "not_a_plant",
            f"{item_id} is a {object_type_name(item)}, not a plant. Only plants (TREE, "
            "SHRUB, PERENNIAL) belong to guilds.",
        )
    return item


@operation(domain="guilds", effect="plan_write", gate="write_token")
def add_to_guild(ctx: OpContext, *, item_id: str, guild_id: str, role: str) -> dict[str, Any]:
    """Make a plant a member of a guild with an intended role, ONE undo step.

    The right-click "Add to guild" entry: the dialog's two answers are ``guild_id`` and
    ``role``. A plant that is the centre of ANOTHER guild dissolves that guild in the same
    step (every member of it loses its link)."""
    item = _guild_plant(ctx, item_id)
    scene = ctx.scene
    if not isinstance(guild_id, str) or not guild_members(scene, guild_id):
        raise OperationRefused(
            "unknown_guild", f"No guild in the plan has the id {guild_id!r}. See list_guilds."
        )
    try:
        function = validated_function(role)
    except GuildValidationError:
        raise OperationRefused(
            "invalid_role",
            f"{role!r} is not a plant function. Use one of: "
            f"{', '.join(f.value for f in PlantFunction)}.",
        ) from None
    current = item.metadata.get("guild")
    if isinstance(current, dict) and current.get("role") == "centre" and (
        current.get("guild_id") == guild_id
    ):
        raise OperationRefused(
            "own_guild",
            "The plant is the centre of that guild. Remove it from the guild first "
            "(remove_from_guild) to dissolve it.",
        )
    new = {"guild_id": guild_id, "role": function}
    if current == new:
        raise OperationRefused(
            "unchanged", "The plant already has that role in that guild; nothing to change."
        )
    changes: list[tuple[Any, dict[str, Any] | None]] = []
    dissolved: str | None = None
    if isinstance(current, dict) and current.get("role") == "centre":
        dissolved = current.get("guild_id")
        changes = [
            (member, None)
            for member in guild_members(scene, current.get("guild_id", ""))
            if member is not item
        ]
    changes.append((item, new))
    command = GuildMembershipCommand(changes)
    ctx.command_manager.execute(command)
    return {
        "action": "add_to_guild",
        "undo_description": command.english_description,
        "guild_id": guild_id,
        "item_ids": [str(item.item_id)],
        "dissolved_guild_id": dissolved,
    }


@operation(domain="guilds", effect="plan_write", gate="write_token")
def remove_from_guild(ctx: OpContext, *, item_id: str) -> dict[str, Any]:
    """Take a plant out of its guild, ONE undo step.

    The right-click "Remove from guild" entry. Removing the CENTRE dissolves the whole
    guild in the same step: every member loses its link."""
    item = _guild_plant(ctx, item_id)
    guild = item.metadata.get("guild")
    if guild is None:
        raise OperationRefused(
            "not_in_guild", "The plant is in no guild; nothing to remove. See list_guilds."
        )
    command = remove_membership(ctx.scene, item)
    dissolved = guild.get("guild_id") if isinstance(guild, dict) and guild.get("role") == "centre" else None
    ctx.command_manager.execute(command)
    return {
        "action": "remove_from_guild",
        "undo_description": command.english_description,
        "guild_id": None,
        "item_ids": [str(member.item_id) for member, _old, _new in command.changes],
        "dissolved_guild_id": dissolved,
    }
