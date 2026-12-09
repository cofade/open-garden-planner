"""Operations: a plant's custom 3D recipe (#1040, ADR-089, FR-RECIPE-05)."""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QCoreApplication

from open_garden_planner.core.operations import OperationRefused, operation
from open_garden_planner.core.plant_art.recipe_catalogue import (
    RECIPE_TARGETS,
    plant_archetype_catalogue,
)
from open_garden_planner.ui.operations.resolve import item_center, resolve_plant

if TYPE_CHECKING:
    from open_garden_planner.ui.operations.context import OpContext



def _species_names(data: Any) -> tuple[str, str]:
    """(scientific, common) names, lower-cased, of a species dict or object."""
    get = data.get if isinstance(data, dict) else lambda k, d="": getattr(data, k, d)
    return (
        str(get("scientific_name", "") or "").strip().lower(),
        str(get("common_name", "") or "").strip().lower(),
    )


def _species_match(a: Any, b: Any) -> bool:
    """Whether two species records name the same species (needs a non-empty name).

    The scientific name decides when both have one, else the common name.
    """
    a_sci, a_common = _species_names(a)
    b_sci, b_common = _species_names(b)
    if a_sci and b_sci:
        return a_sci == b_sci
    return bool(a_common) and a_common == b_common


def _library_writer(
    species: dict[str, Any], new_value: dict[str, Any] | None
) -> tuple[Any, dict[str, Any] | None]:
    """A callback that mirrors a recipe into the custom-library species, and its prior.

    The callback raises ``OperationRefused`` now (before any change) when the library
    has no such species, or several do. The prior value is returned so the caller can
    refuse a request that would change nothing in either place.

    A snapshot that carries custom-library identity (``data_source == "custom"`` and a
    ``source_id``) is resolved by that id: renaming the entry, or giving its old name to
    another entry, cannot redirect the write. Name matching is only the fallback for a
    snapshot without custom-library identity.
    """
    from open_garden_planner.services.plant_library import get_plant_library

    library = get_plant_library()
    source_id = ""
    if str(species.get("data_source") or "") == "custom":
        source_id = str(species.get("source_id") or "").strip()
    if source_id:
        plant = library.get_plant(source_id)
        if plant is None:
            raise OperationRefused(
                "not_in_library",
                f"the custom-library plant {source_id!r} this plant came from no longer "
                "exists; add it to the library again or use target='species'.",
            )
        matches = [(source_id, plant)]
    else:
        # The library keys its entries by their own id, so a snapshot without one is
        # matched by name: the scientific name when both have one, else the common name.
        # An unnamed species can match nothing, and a name shared by several entries is
        # ambiguous - both are refused rather than writing to whichever came first.
        wanted_sci, wanted_common = _species_names(species)
        label = wanted_sci or wanted_common
        if not label:
            raise OperationRefused(
                "no_species_name",
                "the species has no scientific or common name to look up in the custom "
                "plant library; use target='species'.",
            )
        matches = [
            (plant_id, plant)
            for plant_id, plant in library.get_all_plants()
            if _species_match(species, plant)
        ]
        if not matches:
            raise OperationRefused(
                "not_in_library",
                f"no species named {label!r} is in the custom plant library; add it there "
                "first or use target='species'.",
            )
        if len(matches) > 1:
            raise OperationRefused(
                "ambiguous_library_match",
                f"{len(matches)} custom-library species match {label!r} "
                f"({', '.join(sorted(pid for pid, _ in matches))}); rename or remove the "
                "duplicates, or use target='species'.",
            )
    plant_id, plant = matches[0]
    prior = None if plant.traits3d_override is None else dict(plant.traits3d_override)

    def write(applying: bool) -> None:
        # Re-fetch: the user may have edited or removed the entry since the call, and
        # only the recipe is ours to change. Undo restores the LIBRARY's own prior value.
        current = library.get_plant(plant_id)
        if current is None:
            # The entry was deleted after this step was recorded. Refusing keeps the
            # plan and the library together: a redo must not silently change only the
            # plan (nor an undo only the plan), so the command stays on its stack.
            raise OperationRefused(
                "library_entry_gone",
                f"the custom-library plant {plant_id!r} no longer exists; nothing changed.",
            )
        # A copy: the library rolls back to ITS object if the write fails.
        fresh = copy.deepcopy(current)
        value = new_value if applying else prior
        fresh.traits3d_override = None if value is None else dict(value)
        try:
            library.update_plant_checked(plant_id, fresh)
        except OSError as exc:
            # Raised BEFORE the command touches the plan (see SetPlantRecipeCommand), so a
            # failed write leaves plan, library and undo history as they were.
            raise OperationRefused(
                "library_write_failed",
                f"the custom plant library cannot be saved ({exc}); nothing changed.",
            ) from exc

    return write, prior


def _plan_species_command(
    ctx: OpContext, item_id: str, item: Any, clean: dict[str, Any] | None
) -> tuple[Any, str]:
    """``plan_species`` target: every plant of ``item``'s species on the plan, ONE command."""
    from open_garden_planner.core.commands import CompoundCommand, SetPlantRecipeCommand
    from open_garden_planner.core.plant_renderer import is_plant_type
    from open_garden_planner.ui.canvas.items import GardenItemMixin
    from open_garden_planner.ui.operations.resolve import resolve_plant_item

    species = item.metadata.get("plant_species")
    if not isinstance(species, dict) or not any(_species_names(species)):
        raise OperationRefused(
            "no_species_name",
            f"{item_id} has no named species record to match other plants by; call "
            "set_species first or use target='instance'.",
        )
    commands: list[Any] = []
    for other in ctx.scene.items():
        if not isinstance(other, GardenItemMixin) or not is_plant_type(other.object_type):
            continue
        theirs = other.metadata.get("plant_species")
        if not isinstance(theirs, dict) or not _species_match(species, theirs):
            continue
        # Preflight EVERY matching plant in the walk, with the same checks the single
        # targets run: one locked layer or group member must refuse the whole compound
        # edit, not be silently skipped (the caller asked for every plant of the
        # species). The object is already in hand, so no second scene lookup.
        resolve_plant_item(ctx, other, str(other.item_id), "set_plant_recipe")
        if clean == (theirs.get("traits3d_override") or None):
            continue
        commands.append(SetPlantRecipeCommand(other, clean, target="species"))
    if not commands:
        raise OperationRefused(
            "unchanged", "every matching plant already has this recipe; nothing to change."
        )
    description = QCoreApplication.translate("Commands", "Set plant 3D recipe")
    return CompoundCommand(commands, description), "Set plant 3D recipe"


@operation(domain="recipes", effect="read", gate="open")
def list_plant_archetypes(ctx: OpContext) -> dict[str, Any]:  # noqa: ARG001
    """What a custom 3D plant recipe may contain: archetypes, valid keys, bounds, examples."""
    return plant_archetype_catalogue()


@operation(domain="recipes", effect="plan_write", gate="write_token")
def set_plant_recipe(
    ctx: OpContext, *, item_id: str, recipe: dict[str, Any] | None, target: str
) -> dict[str, Any]:
    """Set (or clear) a plant's custom 3D recipe - ONE undoable ``SetPlantRecipeCommand``.

    The recipe is validated strictly (``traits3d.validate_traits3d_override``) before any
    state is touched. It is an appearance edit: it changes no footprint, so unlike
    ``set_species`` it needs no constraint gate, but it shares ``resolve_plant``, which
    refuses a non-plant, a group member, a journal pin and an item on a locked layer.
    ``library`` additionally mirrors the recipe into the matching custom-library species
    inside the same command, so Ctrl+Z restores both.
    """
    from open_garden_planner.core.commands import SetPlantRecipeCommand
    from open_garden_planner.core.plant_art.traits3d import validate_traits3d_override

    if target not in RECIPE_TARGETS:
        raise OperationRefused(
            "invalid_target", f"target must be one of {list(RECIPE_TARGETS)}, got {target!r}"
        )
    try:
        clean = validate_traits3d_override(recipe)
    except ValueError as exc:  # names the offending field
        raise OperationRefused("invalid_recipe", str(exc)) from None
    item = resolve_plant(ctx, item_id, "set_plant_recipe")

    if target == "plan_species":
        command, undo_description = _plan_species_command(ctx, item_id, item, clean)
    else:
        command_target = "instance" if target == "instance" else "species"
        if command_target == "species" and not isinstance(
            item.metadata.get("plant_species"), dict
        ):
            raise OperationRefused(
                "no_species",
                f"{item_id} has no species record to hold a recipe; call set_species first "
                "or use target='instance'.",
            )
        container = item.metadata.get(
            "plant_instance" if command_target == "instance" else "plant_species"
        )
        current = container.get("traits3d_override") if isinstance(container, dict) else None
        on_apply = None
        library_current: dict[str, Any] | None = None
        if target == "library":
            on_apply, library_current = _library_writer(item.metadata["plant_species"], clean)
            # Both records are the operation's output: refuse when both already match, so
            # an identical request never rewrites the library or pushes an empty step.
            if clean == (current or None) and clean == (library_current or None):
                raise OperationRefused(
                    "unchanged", f"{item_id} and its library record already have this recipe."
                )
        elif clean == (current or None):
            raise OperationRefused(
                "unchanged", f"{item_id} already has this recipe; nothing to change."
            )
        command = SetPlantRecipeCommand(item, clean, target=command_target, on_apply=on_apply)
        undo_description = "Set plant 3D recipe"
    ctx.command_manager.execute(command)
    cx, cy = item_center(ctx, item)
    return {
        "item_id": item_id,
        "action": "set_plant_recipe",
        "undo_description": undo_description,
        "x": cx,
        "y": cy,
    }
