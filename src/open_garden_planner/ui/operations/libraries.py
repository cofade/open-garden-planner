"""The operations on the libraries the app keeps outside the plan (#822, ADR-084).

Plant lists and the favourites, the seed inventory and the custom plants live in the
app's data folder, are shared by every plan and are NOT on the undo stack. Each action a
user can take on them is one operation here, which the panel, the tab or the dialog and
the MCP tool both call, so the stores are written from this module only (gate G2).

Every write is declared ``effect="app_data"`` and ``undo="not_undoable"``: it pushes no
command, and a refusal leaves the store (and the file behind it) as it was. The stores
come from the context (``ctx.plant_list_store``, ``ctx.seed_inventory``,
``ctx.plant_library``), never from a ``get_...()`` accessor, so a test injects one.
The one plan write here is :func:`apply_custom_species` (#1168): it assigns a library
record to a placed plant, which IS one undo step (``effect="plan_write"``).

The helpers that a GUI handler needs to build an operation's argument
(:func:`plant_species_of_item`, :func:`species_record`) are public, so the panel and the
operation answer "which species does this plant have" the same way.

Nothing here opens a window or reads the selection.
"""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import datetime
import json
import uuid
from enum import Enum
from typing import TYPE_CHECKING, Any, cast

from open_garden_planner.core.operations import OperationRefused, operation
from open_garden_planner.core.plant_renderer import is_plant_type
from open_garden_planner.models.plant_data import (
    FlowerType,
    GrowthRate,
    PermacultureLayer,
    PlantCycle,
    PlantFunction,
    PlantSpeciesData,
    PollinationType,
    SunRequirement,
    WaterNeeds,
)
from open_garden_planner.models.seed_inventory import SeedPacket, get_viability_db
from open_garden_planner.ui.operations.resolve import resolve_read_item

if TYPE_CHECKING:
    from open_garden_planner.core.commands import PlantSpeciesEditCommand
    from open_garden_planner.models.plant_lists import PlantList, PlantListEntry
    from open_garden_planner.ui.operations.context import OpContext

#: Why every write here pushes no undo step.
APP_DATA_REASON = (
    "An app-wide library, not part of the plan: it lives in the app's data folder, is shared "
    "by every plan and is not on the undo stack. Reverse a call with the matching tool."
)

#: The most characters of free text one field takes. A guard against a runaway agent, far
#: above anything a person types.
MAX_NAME = 2000
MAX_TEXT = 100_000
#: The longest plant list JSON ``import_plant_list`` reads (characters) by default, which is
#: what the Plant Lists panel's Import uses: a list the app exports runs 2,000-2,850
#: characters per entry, so this is room for about 1,750 species. A caller behind a smaller
#: bound (the MCP tool, whose transport answers HTTP 413 over a 4 MiB body) passes
#: ``max_chars``; that bound is the tool layer's, not this operation's.
MAX_IMPORT_CHARS = 5_000_000

#: The refusal codes ``apply_custom_species`` adds to the species-apply ones, for the GUI's
#: status text.
APPLY_CUSTOM_SPECIES_CODES = frozenset({"unknown_plant", "unchanged"})

# -- shared pieces --------------------------------------------------------------------


def _text(value: object, field: str, *, limit: int = MAX_TEXT) -> str:
    """A stripped string of at most ``limit`` characters, or a refusal naming the field."""
    if not isinstance(value, str):
        raise OperationRefused("not_text", f"{field} must be text, not {type(value).__name__}.")
    text = value.strip()
    if len(text) > limit:
        raise OperationRefused("too_long", f"{field} is {len(text)} characters; the limit is {limit}.")
    return text


def _number(
    value: object, field: str, low: float, high: float, *, integer: bool = False
) -> float | int:
    """A finite number in ``[low, high]`` (an integer when asked), or a refusal."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise OperationRefused("not_a_number", f"{field} must be a number, not {value!r}.")
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise OperationRefused("not_a_number", f"{field} must be a finite number.")
    if integer and number != int(number):
        raise OperationRefused("not_an_integer", f"{field} must be a whole number, not {value!r}.")
    if not low <= number <= high:
        raise OperationRefused(
            "out_of_range", f"{field} must be between {low:g} and {high:g}, not {number:g}."
        )
    return int(number) if integer else number


def _bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise OperationRefused("not_a_boolean", f"{field} must be true or false, not {value!r}.")
    return value


# -- plant lists -----------------------------------------------------------------------


def _list_view(plant_list: PlantList, favorites_id: str) -> dict[str, Any]:
    return {
        "list_id": plant_list.id,
        "name": plant_list.name,
        "description": plant_list.description,
        "is_favorites": plant_list.id == favorites_id,
        "entries": [
            {
                "entry_id": entry.id,
                "species_key": entry.species_key,
                "common_name": entry.species.common_name if entry.species else "",
                "scientific_name": entry.species.scientific_name if entry.species else "",
                "note": entry.note,
                "added_at": entry.added_at,
            }
            for entry in plant_list.entries
        ],
    }


def species_record(ctx: OpContext, key: str) -> PlantSpeciesData | None:
    """The species a key, a name or an alias names, or ``None``.

    The catalogue is the bundled database plus the custom plants of ``ctx``, looked up
    by canonical key first and then by common name or alias (an agent says "Tomato")."""
    from open_garden_planner.services.bundled_species_db import lookup_species
    from open_garden_planner.services.species_catalog import offline_catalog

    wanted = key.strip().lower()
    if not wanted:
        return None
    catalog = offline_catalog(ctx.plant_library)
    record = catalog.get(wanted)
    if record is None:
        for candidate in catalog.values():
            if wanted in (
                str(candidate.get("source_id", "")).strip().lower(),
                str(candidate.get("common_name", "")).strip().lower(),
            ):
                record = candidate
                break
    if record is None:
        record = lookup_species(key.strip())
    return PlantSpeciesData.from_dict(record) if record else None


def plant_species_of_item(item: Any) -> PlantSpeciesData | None:
    """The species snapshot a placed plant carries, as the Plant Lists panel reads it.

    The plant's own ``metadata["plant_species"]`` first; failing that the name the item
    was dropped with, looked up in the bundled database. ``None`` when it has neither."""
    from open_garden_planner.services.bundled_species_db import lookup_species

    meta = getattr(item, "metadata", None)
    if isinstance(meta, dict) and isinstance(meta.get("plant_species"), dict):
        with contextlib.suppress(Exception):
            return PlantSpeciesData.from_dict(meta["plant_species"])
    name = getattr(item, "plant_species", None)
    if name:
        record = lookup_species(name)
        if record:
            return PlantSpeciesData.from_dict(record)
        return PlantSpeciesData(scientific_name=name, common_name=name)
    return None


def _require_list(ctx: OpContext, list_id: object) -> PlantList:
    if not isinstance(list_id, str) or not list_id.strip():
        raise OperationRefused(
            "unknown_list", "list_id must be the id of a plant list (see list_plant_lists)."
        )
    found = ctx.plant_list_store.get_list(list_id)
    if found is None:
        raise OperationRefused(
            "unknown_list", f"No plant list has the id {list_id!r}. See list_plant_lists."
        )
    return found


def _require_entry(plant_list: PlantList, entry_id: object) -> PlantListEntry:
    for entry in plant_list.entries:
        if entry.id == entry_id:
            return entry
    raise OperationRefused(
        "unknown_entry",
        f"The list {plant_list.name!r} has no entry {entry_id!r}. See list_plant_lists "
        "for its entries.",
    )


def _species_from_argument(species: object) -> PlantSpeciesData:
    """A species record handed in by the GUI (a search result, a plant's snapshot)."""
    if not isinstance(species, dict):
        raise OperationRefused("invalid_species", "species must be a species record (a dict).")
    try:
        return PlantSpeciesData.from_dict(species)
    except Exception as exc:  # the record is foreign data: any defect is a refusal
        raise OperationRefused(
            "invalid_species", f"The species record is not valid: {exc}"
        ) from None


def _species_of_plant(ctx: OpContext, item_id: str, tool: str) -> PlantSpeciesData:
    item = resolve_read_item(ctx, item_id)
    if not is_plant_type(getattr(item, "object_type", None)):
        from open_garden_planner.ui.operations.resolve import object_type_name

        raise OperationRefused(
            "not_a_plant",
            f"{item_id} is a {object_type_name(item)}, not a plant, so {tool} does not apply "
            "to it. Plants are TREE, SHRUB and PERENNIAL objects.",
        )
    found = plant_species_of_item(item)
    if found is None:
        raise OperationRefused(
            "no_species",
            f"The plant {item_id} has no species assigned, so there is nothing to list. "
            "Assign one with set_species first.",
        )
    return found


@operation(domain="libraries", effect="read", gate="open")
def list_plant_lists(ctx: OpContext) -> dict[str, Any]:
    """Every plant list with its entries, the favourites list first."""
    store = ctx.plant_list_store
    return {"lists": [_list_view(pl, store.FAVORITES_ID) for pl in store.all_lists()]}


@operation(domain="libraries", effect="read", gate="open")
def export_plant_list(ctx: OpContext, *, list_id: str) -> dict[str, Any]:
    """The JSON text the Plant Lists panel's Export saves for one list."""
    found = _require_list(ctx, list_id)
    return {
        "list_id": found.id,
        "name": found.name,
        "json_text": ctx.plant_list_store.export_list_to_json(found.id),
    }


@operation(domain="libraries", effect="app_data", gate="write_token", undo="not_undoable",
           reason=APP_DATA_REASON)
def create_plant_list(ctx: OpContext, *, name: str, description: str = "") -> dict[str, Any]:
    """Create an empty plant list."""
    clean = _text(name, "name", limit=MAX_NAME)
    if not clean:
        raise OperationRefused(
            "empty_name", "A plant list needs a name; pass a non-empty name."
        )
    try:
        created = ctx.plant_list_store.create_list(clean, _text(description, "description"))
    except OSError as error:
        import logging

        logging.getLogger(__name__).warning("Plant list save failed: %s", error)
        raise OperationRefused(
            "write_failed",
            f"Could not save plant lists. Check that the folder is writable ({type(error).__name__}).",
        ) from error
    return {"action": "create_plant_list", "list_id": created.id, "detail": ""}


@operation(domain="libraries", effect="app_data", gate="write_token", undo="not_undoable",
           reason=APP_DATA_REASON)
def rename_plant_list(ctx: OpContext, *, list_id: str, name: str) -> dict[str, Any]:
    """Rename a plant list; the favourites list is reserved."""
    store = ctx.plant_list_store
    found = _require_list(ctx, list_id)
    if found.id == store.FAVORITES_ID:
        raise OperationRefused(
            "favorites_reserved",
            "The favourites list cannot be renamed. Rename a list you created instead "
            "(see list_plant_lists).",
        )
    clean = _text(name, "name", limit=MAX_NAME)
    if not clean:
        raise OperationRefused("empty_name", "A plant list needs a name; pass a non-empty name.")
    if clean == found.name:
        raise OperationRefused("unchanged", f"The list is already called {clean!r}; nothing to change.")
    try:
        store.rename_list(found.id, clean)
    except OSError as error:
        import logging

        logging.getLogger(__name__).warning("Plant list save failed: %s", error)
        raise OperationRefused(
            "write_failed",
            f"Could not save plant lists. Check that the folder is writable ({type(error).__name__}).",
        ) from error
    return {"action": "rename_plant_list", "list_id": found.id, "detail": ""}


@operation(domain="libraries", effect="app_data", gate="write_token", undo="not_undoable",
           reason=APP_DATA_REASON)
def delete_plant_list(ctx: OpContext, *, list_id: str) -> dict[str, Any]:
    """Delete a plant list with all its entries; the favourites list is reserved."""
    store = ctx.plant_list_store
    found = _require_list(ctx, list_id)
    if found.id == store.FAVORITES_ID:
        raise OperationRefused(
            "favorites_reserved",
            "The favourites list cannot be deleted. To empty it, remove its entries with "
            "remove_plant_list_entry or set_favorite(favorite=False).",
        )
    try:
        store.delete_list(found.id)
    except OSError as error:
        import logging

        logging.getLogger(__name__).warning("Plant list save failed: %s", error)
        raise OperationRefused(
            "write_failed",
            f"Could not save plant lists. Check that the folder is writable ({type(error).__name__}).",
        ) from error
    return {"action": "delete_plant_list", "list_id": found.id, "detail": ""}


@operation(domain="libraries", effect="app_data", gate="write_token", undo="not_undoable",
           reason=APP_DATA_REASON)
def add_plant_list_entry(
    ctx: OpContext,
    *,
    list_id: str,
    species_key: str | None = None,
    item_id: str | None = None,
    species_record_data: dict[str, Any] | None = None,
    note: str = "",
) -> dict[str, Any]:
    """Add a species to a plant list.

    Exactly one source names the species: ``species_key`` (the catalogue: the bundled
    species and the custom plants), ``item_id`` (a plant in the plan) or
    ``species_record_data`` (a finished species record, which the GUI passes from a
    search result or a plant's snapshot; the agent tool never does, and
    ``species_record_data`` is listed in ``core.operations.GUI_ONLY_KWARGS``)."""
    found = _require_list(ctx, list_id)
    given = [x for x in (species_key, item_id, species_record_data) if x is not None]
    if len(given) != 1:
        raise OperationRefused(
            "one_source",
            "Pass exactly one of species_key (a species from the catalogue) or item_id "
            "(a plant in the plan).",
        )
    clean_note = _text(note, "note")
    if species_key is not None:
        record = species_record(ctx, _text(species_key, "species_key", limit=MAX_NAME))
        if record is None:
            raise OperationRefused(
                "unknown_species",
                f"No species in the catalogue matches {species_key!r}. Use a key from the "
                "garden://species resource or list_custom_plants.",
            )
    elif item_id is not None:
        record = _species_of_plant(ctx, item_id, "add_plant_list_entry")
    else:
        record = _species_from_argument(species_record_data)
    from open_garden_planner.models.plant_lists import _get_species_key

    key = _get_species_key(record)
    for existing in found.entries:
        if existing.species_key == key and existing.species.to_dict() == record.to_dict() and (
            not clean_note or clean_note == existing.note
        ):
            raise OperationRefused(
                "already_listed",
                f"The list {found.name!r} already holds this species with the same data. To "
                "change the entry's note use update_plant_list_entry.",
            )
    try:
        entry = ctx.plant_list_store.add_entry(found.id, record, note=clean_note)
    except OSError as error:
        import logging

        logging.getLogger(__name__).warning("Plant list save failed: %s", error)
        raise OperationRefused(
            "write_failed",
            f"Could not save plant lists. Check that the folder is writable ({type(error).__name__}).",
        ) from error
    if entry is None:
        raise OperationRefused("unknown_list", f"No plant list has the id {list_id!r}.")
    return {"action": "add_plant_list_entry", "list_id": found.id, "entry_id": entry.id, "detail": ""}


@operation(domain="libraries", effect="app_data", gate="write_token", undo="not_undoable",
           reason=APP_DATA_REASON)
def update_plant_list_entry(
    ctx: OpContext,
    *,
    list_id: str,
    entry_id: str,
    note: str | None = None,
    move_to_list_id: str | None = None,
    refresh_from_item_id: str | None = None,
    refresh_species: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Change an entry's note, refresh its species snapshot, and/or move it to another list.

    ``refresh_species`` is the GUI's way (the species record of the selected plant); the
    agent tool passes ``refresh_from_item_id``. Everything is checked before anything
    changes; then the note, the snapshot and the move are applied in that order.

    ``refresh_species`` is GUI-only: ``core.operations.GUI_ONLY_KWARGS`` lists it and gate G4
    fails a tool that passes one.
    """
    store = ctx.plant_list_store
    found = _require_list(ctx, list_id)
    entry = _require_entry(found, entry_id)
    if note is None and move_to_list_id is None and refresh_from_item_id is None and (
        refresh_species is None
    ):
        raise OperationRefused(
            "nothing_to_change",
            "Pass at least one of note, move_to_list_id or refresh_from_item_id.",
        )
    if refresh_from_item_id is not None and refresh_species is not None:
        raise OperationRefused(
            "one_source", "Pass either refresh_from_item_id or a species record, not both."
        )
    new_note = _text(note, "note") if note is not None else None
    new_species: PlantSpeciesData | None = None
    if refresh_from_item_id is not None:
        new_species = _species_of_plant(ctx, refresh_from_item_id, "update_plant_list_entry")
    elif refresh_species is not None:
        new_species = _species_from_argument(refresh_species)
    target = None
    if move_to_list_id is not None:
        target = _require_list(ctx, move_to_list_id)
        if target.id == found.id:
            raise OperationRefused(
                "same_list", "The entry is already in that list; pass another move_to_list_id."
            )
    changes = []
    if new_note is not None and new_note != entry.note:
        changes.append("note")
    if new_species is not None and new_species.to_dict() != entry.species.to_dict():
        changes.append("species")
    if target is not None:
        changes.append("moved")
    if not changes:
        raise OperationRefused(
            "unchanged", "The entry already has that note and species data; nothing to change."
        )
    # Everything was checked: apply note, snapshot and move in ONE atomic save so a
    # write failure leaves both memory and disk untouched (#1148).
    try:
        store.update_entry(
            found.id,
            entry.id,
            note=new_note if "note" in changes else None,
            species=new_species if "species" in changes else None,
            move_to_list_id=target.id if target is not None else None,
        )
    except OSError as error:
        import logging

        logging.getLogger(__name__).warning("Plant list save failed: %s", error)
        raise OperationRefused(
            "write_failed",
            f"Could not save plant lists. Check that the folder is writable ({type(error).__name__}).",
        ) from error
    final_list = target.id if target is not None else found.id
    return {
        "action": "update_plant_list_entry",
        "list_id": final_list,
        "entry_id": entry.id,
        "detail": ", ".join(changes),
    }


@operation(domain="libraries", effect="app_data", gate="write_token", undo="not_undoable",
           reason=APP_DATA_REASON)
def remove_plant_list_entry(ctx: OpContext, *, list_id: str, entry_id: str) -> dict[str, Any]:
    """Remove one entry from a plant list."""
    found = _require_list(ctx, list_id)
    entry = _require_entry(found, entry_id)
    try:
        ctx.plant_list_store.remove_entry(found.id, entry.id)
    except OSError as error:
        import logging

        logging.getLogger(__name__).warning("Plant list save failed: %s", error)
        raise OperationRefused(
            "write_failed",
            f"Could not save plant lists. Check that the folder is writable ({type(error).__name__}).",
        ) from error
    return {"action": "remove_plant_list_entry", "list_id": found.id, "entry_id": entry.id,
            "detail": ""}


@operation(domain="libraries", effect="app_data", gate="write_token", undo="not_undoable",
           reason=APP_DATA_REASON)
def set_favorite(
    ctx: OpContext,
    *,
    favorite: bool,
    species_key: str | None = None,
    species_record_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Put a species on the favourites list, or take it off.

    ``species_key`` names it in the catalogue (or, to unfavourite, by an entry that is
    already a favourite); ``species_record_data`` is the finished record the GUI passes
    (a search result, the Plant Details panel's plant), listed in
    ``core.operations.GUI_ONLY_KWARGS`` so no tool passes it."""
    from open_garden_planner.models.plant_lists import _get_species_key

    store = ctx.plant_list_store
    if not isinstance(favorite, bool):
        raise OperationRefused("not_a_boolean", "favorite must be true or false.")
    if (species_key is None) == (species_record_data is None):
        raise OperationRefused(
            "one_source", "Pass exactly one of species_key or a species record."
        )
    record: PlantSpeciesData | None
    if species_record_data is not None:
        record = _species_from_argument(species_record_data)
    else:
        record = species_record(ctx, _text(species_key, "species_key", limit=MAX_NAME))
        if record is None and not favorite:
            # A favourite that is no longer in the catalogue (an online plant): its own
            # snapshot names it.
            wanted = _get_species_key(_text(species_key, "species_key", limit=MAX_NAME))
            fav = store.get_list(store.FAVORITES_ID)
            for entry in fav.entries if fav else []:
                if entry.species_key == wanted:
                    record = entry.species
                    break
        if record is None:
            raise OperationRefused(
                "unknown_species",
                f"No species in the catalogue or the favourites matches {species_key!r}. Use a "
                "key from the garden://species resource, list_custom_plants or list_plant_lists.",
            )
    now = store.is_favorite(record)
    if now == favorite:
        raise OperationRefused(
            "already_in_state",
            "The species is already a favourite; nothing to change."
            if favorite
            else "The species is not a favourite; nothing to change.",
        )
    try:
        result = store.toggle_favorite(record)
    except OSError as error:
        import logging

        logging.getLogger(__name__).warning("Plant list save failed: %s", error)
        raise OperationRefused(
            "write_failed",
            f"Could not save plant lists. Check that the folder is writable ({type(error).__name__}).",
        ) from error
    return {"action": "set_favorite", "list_id": store.FAVORITES_ID,
            "detail": "favourite" if result else "not a favourite"}


#: The refusal codes ``import_plant_list`` raises; the Plant Lists panel maps each to its
#: own text (``tests/unit/test_gui_refusal_messages.py``).
IMPORT_LIST_CODES = frozenset({"invalid_import", "too_large", "write_failed"})
#: The refusal codes ``export_plant_list`` raises (its list is gone).
EXPORT_LIST_CODES = frozenset({"unknown_list"})


@operation(domain="libraries", effect="app_data", gate="write_token", undo="not_undoable",
           reason=APP_DATA_REASON)
def import_plant_list(
    ctx: OpContext, *, json_text: str, max_chars: int = MAX_IMPORT_CHARS
) -> dict[str, Any]:
    """Import a plant list from the JSON text ``export_plant_list`` returns.

    ``max_chars`` is the longest text taken (default :data:`MAX_IMPORT_CHARS`)."""
    store = ctx.plant_list_store
    if not isinstance(json_text, str) or not json_text.strip():
        raise OperationRefused(
            "invalid_import", "json_text must be the JSON text of an exported plant list."
        )
    if len(json_text) > max_chars:
        raise OperationRefused(
            "too_large", f"json_text is over {max_chars} characters; import a smaller list."
        )
    before = {pl.id for pl in store.all_lists()}
    try:
        imported = store.import_list_from_json(json_text)
    except OSError as exc:
        import logging

        logging.getLogger(__name__).warning("Plant list import save failed: %s", exc)
        raise OperationRefused(
            "write_failed",
            f"Could not save plant lists. Check that the folder is writable ({type(exc).__name__}).",
        ) from exc
    except Exception as exc:  # untrusted input (invariant 14): any failure is a refusal
        # A failure after the list was inserted must not leave it behind in memory.
        for added in [pl for pl in store.all_lists() if pl.id not in before]:
            with contextlib.suppress(Exception):
                store.delete_list(added.id)
        reason = f"{type(exc).__name__}: {str(exc)[:160]}"
        raise OperationRefused(
            "invalid_import",
            f"The text is not a plant list the app can import ({reason}). Pass the "
            "json_text that export_plant_list returned.",
        ) from None
    return {
        "action": "import_plant_list",
        "list_id": imported.id,
        "detail": f"{imported.name!r} with {len(imported.entries)} entries",
    }


# -- the seed inventory ----------------------------------------------------------------

#: The packet fields a save may set, with how each is checked. ``photo_path`` and
#: ``created_date`` are not here: a photo is attached in the app, and the date is a record's.
SEED_TEXT_FIELDS = {
    "species_name": MAX_NAME,
    "variety": MAX_NAME,
    "manufacturer": MAX_NAME,
    "batch_number": MAX_NAME,
    "pre_treatment": MAX_NAME,
    "notes": MAX_TEXT,
}
SEED_NULLABLE = (
    "species_id",
    "germination_temp_min_c",
    "germination_temp_opt_c",
    "germination_temp_max_c",
    "germination_days_min",
    "germination_days_max",
    "light_germinator",
    "stratification_days",
    "viability_shelf_life_override",
)
SEED_FIELDS = (
    *SEED_TEXT_FIELDS,
    "purchase_year",
    "quantity",
    "quantity_unit",
    "cold_stratification",
    *SEED_NULLABLE,
)
#: What the Seed Inventory tab's editor allows, so the tool refuses what the dialog cannot make.
SEED_PURCHASE_YEARS = (1950, 2100)
SEED_MAX_QUANTITY = 9_999_999


def _packet_view(packet: SeedPacket, year: int) -> dict[str, Any]:
    status = packet.viability_status(year, get_viability_db())
    return {
        "packet_id": packet.id,
        "species_id": packet.species_id,
        "species_name": packet.species_name,
        "variety": packet.variety,
        "purchase_year": packet.purchase_year,
        "manufacturer": packet.manufacturer,
        "batch_number": packet.batch_number,
        "quantity": packet.quantity,
        "quantity_unit": packet.quantity_unit,
        "germination_temp_min_c": packet.germination_temp_min_c,
        "germination_temp_opt_c": packet.germination_temp_opt_c,
        "germination_temp_max_c": packet.germination_temp_max_c,
        "germination_days_min": packet.germination_days_min,
        "germination_days_max": packet.germination_days_max,
        "light_germinator": packet.light_germinator,
        "cold_stratification": packet.cold_stratification,
        "stratification_days": packet.stratification_days,
        "pre_treatment": packet.pre_treatment,
        "notes": packet.notes,
        "has_photo": bool(packet.photo_path),
        "created_date": packet.created_date,
        "viability_shelf_life_override": packet.viability_shelf_life_override,
        "viability": status.value,
    }


def _clean_seed_value(name: str, value: object) -> Any:
    if name in SEED_TEXT_FIELDS:
        return _text(value, name, limit=SEED_TEXT_FIELDS[name])
    if name == "species_id":
        return _text(value, name, limit=MAX_NAME) or None
    if name == "purchase_year":
        return _number(value, name, *SEED_PURCHASE_YEARS, integer=True)
    if name == "quantity":
        return float(_number(value, name, 0, SEED_MAX_QUANTITY))
    if name == "quantity_unit":
        if value not in ("seeds", "grams"):
            raise OperationRefused(
                "invalid_unit", f"quantity_unit must be 'seeds' or 'grams', not {value!r}."
            )
        return value
    if name in ("germination_temp_min_c", "germination_temp_opt_c", "germination_temp_max_c"):
        return float(_number(value, name, -20, 60))
    if name in ("germination_days_min", "germination_days_max"):
        return _number(value, name, 0, 365, integer=True)
    if name in ("cold_stratification", "light_germinator"):
        return _bool(value, name)
    if name == "stratification_days":
        return _number(value, name, 1, 365, integer=True)
    if name == "viability_shelf_life_override":
        return _number(value, name, 1, 50, integer=True)
    raise OperationRefused(
        "unknown_field", f"{name} is not a seed packet field."
    )


def _seed_changes(
    fields: Any, clear_fields: Any
) -> tuple[dict[str, Any], list[str]]:
    """The checked values to set and the nullable fields to clear."""
    if not isinstance(fields, dict):
        raise OperationRefused("invalid_fields", "fields must be a dict of packet fields.")
    unknown = sorted(set(fields) - set(SEED_FIELDS))
    if unknown:
        raise OperationRefused(
            "unknown_field",
            f"Not a seed packet field: {unknown[0]!r}. The fields are: {', '.join(SEED_FIELDS)}.",
        )
    clears = list(clear_fields) if clear_fields is not None else []
    if not all(isinstance(name, str) for name in clears):
        raise OperationRefused("invalid_fields", "clear_fields must be a list of field names.")
    bad = [name for name in clears if name not in SEED_NULLABLE]
    if bad:
        raise OperationRefused(
            "not_clearable",
            f"{bad[0]!r} cannot be cleared. Clearable fields: {', '.join(SEED_NULLABLE)}.",
        )
    both = sorted(set(clears) & set(fields))
    if both:
        raise OperationRefused(
            "conflicting_fields", f"{both[0]!r} is both set and cleared; pass it once."
        )
    values = {name: _clean_seed_value(name, value) for name, value in fields.items()
              if value is not None}
    nulled = [name for name, value in fields.items() if value is None]
    bad_null = [name for name in nulled if name not in SEED_NULLABLE]
    if bad_null:
        raise OperationRefused(
            "invalid_value", f"{bad_null[0]} cannot be empty; pass a value for it."
        )
    return values, [*clears, *nulled]


@operation(domain="libraries", effect="read", gate="open")
def list_seed_packets(ctx: OpContext) -> dict[str, Any]:
    """Every seed packet with all its fields, sorted by species name."""
    year = datetime.date.today().year
    return {"packets": [_packet_view(p, year) for p in ctx.seed_inventory.all()]}


@operation(domain="libraries", effect="app_data", gate="write_token", undo="not_undoable",
           reason=APP_DATA_REASON)
def save_seed_packet(
    ctx: OpContext,
    *,
    packet_id: str | None = None,
    fields: dict[str, Any],
    clear_fields: list[str] | None = None,
) -> dict[str, Any]:
    """Add a seed packet, or change fields of one.

    Without ``packet_id`` a packet is added (``species_name`` is required); with one only
    the named ``fields`` change, and ``clear_fields`` empties the nullable ones. "Mark as
    used" is ``quantity=0``. The packet's photo and creation date are never touched."""
    store = ctx.seed_inventory
    values, nulled = _seed_changes(fields, clear_fields)
    existing = store.get(packet_id) if packet_id is not None else None
    if packet_id is not None and existing is None:
        raise OperationRefused(
            "unknown_packet", f"No seed packet has the id {packet_id!r}. See list_seed_packets."
        )
    if existing is None:
        if not values.get("species_name"):
            raise OperationRefused(
                "species_name_required",
                "A new seed packet needs a species_name (for example 'Tomato').",
            )
        values.setdefault("purchase_year", datetime.date.today().year)
        packet = SeedPacket(**{**values, **dict.fromkeys(nulled)})
    else:
        if not values and not nulled:
            raise OperationRefused(
                "nothing_to_change", "Pass at least one field to change in fields or clear_fields."
            )
        if "species_name" in values and not values["species_name"]:
            raise OperationRefused("species_name_required", "species_name cannot be empty.")
        packet = dataclasses.replace(existing, **{**values, **dict.fromkeys(nulled)})
    store.add(packet)
    try:
        store.save()
    except OSError as exc:
        # Put the memory back as it was: a refusal leaves the store untouched.
        if existing is None:
            store.remove(packet.id)
        else:
            store.add(existing)
        raise OperationRefused(
            "save_failed",
            f"The seed inventory could not be written to disk ({exc.__class__.__name__}); "
            "nothing was changed.",
        ) from exc
    ctx.refresh_seed_inventory()
    return {"action": "save_seed_packet", "packet_id": packet.id,
            "detail": "added" if existing is None else "changed"}


@operation(domain="libraries", effect="app_data", gate="write_token", undo="not_undoable",
           reason=APP_DATA_REASON)
def delete_seed_packet(ctx: OpContext, *, packet_id: str) -> dict[str, Any]:
    """Delete a seed packet; plants that were linked to it keep the stale link."""
    store = ctx.seed_inventory
    existing = store.get(packet_id) if isinstance(packet_id, str) else None
    if existing is None:
        raise OperationRefused(
            "unknown_packet", f"No seed packet has the id {packet_id!r}. See list_seed_packets."
        )
    linked = 0
    with contextlib.suppress(AttributeError):  # a detached context has no plan
        for item in ctx.scene.items():
            meta = getattr(item, "metadata", None)
            instance = meta.get("plant_instance") if isinstance(meta, dict) else None
            if isinstance(instance, dict) and instance.get("seed_packet_id") == existing.id:
                linked += 1
    store.remove(existing.id)
    try:
        store.save()
    except OSError as exc:
        store.add(existing)
        raise OperationRefused(
            "save_failed",
            f"The seed inventory could not be written to disk ({exc.__class__.__name__}); "
            "nothing was changed.",
        ) from exc
    ctx.refresh_seed_inventory()
    return {"action": "delete_seed_packet", "packet_id": existing.id,
            "detail": f"{linked} plant(s) in the open plan still name this packet"}


# -- the custom plants -----------------------------------------------------------------

#: Species fields that hold a number, with their ranges.
_PLANT_NUMBERS: dict[str, tuple[float, float, bool]] = {
    "min_height_cm": (0, 100_000, False),
    "max_height_cm": (0, 100_000, False),
    "min_spread_cm": (0, 100_000, False),
    "max_spread_cm": (0, 100_000, False),
    "hardiness_zone_min": (1, 13, True),
    "hardiness_zone_max": (1, 13, True),
    "ph_min": (0, 14, False),
    "ph_max": (0, 14, False),
    "indoor_sow_start": (-60, 60, True),
    "indoor_sow_end": (-60, 60, True),
    "direct_sow_start": (-60, 60, True),
    "direct_sow_end": (-60, 60, True),
    "transplant_start": (-60, 60, True),
    "transplant_end": (-60, 60, True),
    "harvest_start": (-60, 60, True),
    "harvest_end": (-60, 60, True),
    "days_to_germination_min": (0, 1000, True),
    "days_to_germination_max": (0, 1000, True),
    "days_to_maturity_min": (0, 5000, True),
    "days_to_maturity_max": (0, 5000, True),
    "min_germination_temp_c": (-20, 60, False),
    "seed_depth_cm": (0, 100, False),
    "prick_out_after_days": (0, 365, True),
    "harden_off_days": (0, 60, True),
}
#: Species fields that hold one of an enum's values.
_PLANT_ENUMS: dict[str, type] = {
    "cycle": PlantCycle,
    "growth_rate": GrowthRate,
    "permaculture_layer": PermacultureLayer,
    "flower_type": FlowerType,
    "pollination_type": PollinationType,
    "sun_requirement": SunRequirement,
    "water_needs": WaterNeeds,
}
_PLANT_TEXT = (
    "scientific_name", "common_name", "family", "genus", "soil_type", "flower_color",
    "foliage_color", "foliage_texture", "description",
)
_PLANT_BOOLS = ("edible", "flowering")
_PLANT_LISTS = ("functions", "edible_parts")
_PLANT_CHOICES: dict[str, tuple[str, ...]] = {
    "frost_tolerance": ("hardy", "half-hardy", "tender"),
    "nutrient_demand": ("heavy", "medium", "light", "fixer"),
    "n_demand": ("high", "medium", "low", "fixer"),
    "p_demand": ("high", "medium", "low", "fixer"),
    "k_demand": ("high", "medium", "low", "fixer"),
}
#: Species fields only the app sets: provider identity, picture, the raw provider payload,
#: the USDA symbol the importer owns, the calendar frost anchor, and the 3D recipe (an
#: agent sets that through ``set_plant_recipe``, which validates it). A ``trusted=True``
#: GUI save preserves them - for the recipe it keeps the library's current value; an
#: agent save refuses them.
_PLANT_MANAGED = (
    "data_source", "source_id", "slug", "image_url", "thumbnail_url", "raw_data",
    "usda_symbol", "traits3d_override", "anchor",
)
#: Every editable species field (what ``save_custom_plant`` takes).
PLANT_FIELDS = (
    *_PLANT_TEXT, *_PLANT_ENUMS, *_PLANT_BOOLS, *_PLANT_LISTS, *_PLANT_NUMBERS, *_PLANT_CHOICES,
)
#: The nullable species fields (``clear_fields`` may empty them).
PLANT_NULLABLE = (*_PLANT_NUMBERS, *_PLANT_CHOICES)
_PLANT_PAIRS = (
    ("min_height_cm", "max_height_cm"),
    ("min_spread_cm", "max_spread_cm"),
    ("hardiness_zone_min", "hardiness_zone_max"),
    ("ph_min", "ph_max"),
    ("days_to_germination_min", "days_to_germination_max"),
    ("days_to_maturity_min", "days_to_maturity_max"),
)


def _clean_plant_value(name: str, value: object) -> Any:
    if name in _PLANT_TEXT:
        return _text(value, name, limit=MAX_NAME if name != "description" else MAX_TEXT)
    if name in _PLANT_ENUMS:
        enum = _PLANT_ENUMS[name]
        allowed = [member.value for member in cast("type[Enum]", enum)]
        if value not in allowed:
            raise OperationRefused(
                "invalid_value", f"{name} must be one of {', '.join(allowed)}, not {value!r}."
            )
        return value
    if name in _PLANT_BOOLS:
        return _bool(value, name)
    if name == "functions":
        allowed_fn = [member.value for member in PlantFunction]
        if not isinstance(value, list) or any(v not in allowed_fn for v in value):
            raise OperationRefused(
                "invalid_value", f"functions must be a list of: {', '.join(allowed_fn)}."
            )
        return list(dict.fromkeys(value))
    if name == "edible_parts":
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise OperationRefused("invalid_value", "edible_parts must be a list of text.")
        return [v.strip() for v in value if v.strip()]
    if name in _PLANT_NUMBERS:
        low, high, integer = _PLANT_NUMBERS[name]
        return _number(value, name, low, high, integer=integer)
    if name in _PLANT_CHOICES:
        allowed_c = _PLANT_CHOICES[name]
        if value not in allowed_c:
            raise OperationRefused(
                "invalid_value", f"{name} must be one of {', '.join(allowed_c)}, not {value!r}."
            )
        return value
    raise OperationRefused(
        "unknown_field", f"{name} is not a species field."
    )


def _custom_plant_view(plant_id: str, plant: PlantSpeciesData) -> dict[str, Any]:
    return {"plant_id": plant_id, "species": plant.to_dict()}


@operation(domain="libraries", effect="read", gate="open")
def list_custom_plants(ctx: OpContext) -> dict[str, Any]:
    """Every custom plant with its id and fields."""
    return {
        "plants": [_custom_plant_view(pid, plant) for pid, plant in ctx.plant_library.get_all_plants()]
    }


def _plant_changes(
    fields: Any, clear_fields: Any, *, trusted: bool
) -> tuple[dict[str, Any], list[str]]:
    if not isinstance(fields, dict):
        raise OperationRefused("invalid_fields", "fields must be a dict of species fields.")
    allowed = set(PLANT_FIELDS) | (set(_PLANT_MANAGED) if trusted else set())
    unknown = sorted(set(fields) - allowed)
    if unknown:
        raise OperationRefused(
            "unknown_field",
            f"Not an editable species field: {unknown[0]!r}. The fields are: "
            f"{', '.join(PLANT_FIELDS)}.",
        )
    clears = list(clear_fields) if clear_fields is not None else []
    if not all(isinstance(name, str) for name in clears):
        raise OperationRefused("invalid_fields", "clear_fields must be a list of field names.")
    bad = [name for name in clears if name not in PLANT_NULLABLE]
    if bad:
        raise OperationRefused(
            "not_clearable",
            f"{bad[0]!r} cannot be cleared. Clearable fields: {', '.join(PLANT_NULLABLE)}.",
        )
    both = sorted(set(clears) & set(fields))
    if both:
        raise OperationRefused(
            "conflicting_fields", f"{both[0]!r} is both set and cleared; pass it once."
        )
    values: dict[str, Any] = {}
    nulled: list[str] = []
    for name, value in fields.items():
        if name in _PLANT_MANAGED:
            # Defensive: save_custom_plant strips the recipe from a trusted save (the
            # recipe editor owns it), so this branch is for a direct trusted caller;
            # a stored recipe that fell out of bounds never reaches here (loading reads it
            # tolerantly and drops it), but the strict check keeps that invariant.
            if name == "traits3d_override" and value is not None:
                from open_garden_planner.core.plant_art.traits3d import (
                    validate_traits3d_override,
                )

                try:  # the strict check every other writer of a recipe runs
                    value = validate_traits3d_override(value)
                except ValueError as exc:
                    raise OperationRefused("invalid_recipe", str(exc)) from None
            values[name] = value
        elif value is None and name in PLANT_NULLABLE:
            nulled.append(name)
        elif value is None:
            raise OperationRefused(
                "invalid_value", f"{name} cannot be empty; pass a value for it."
            )
        elif trusted:
            # The GUI's own record: the panel's widgets bound it already, and a value a
            # user could save yesterday must still save; ``from_dict`` checks the enums.
            values[name] = value
        else:
            values[name] = _clean_plant_value(name, value)
    return values, [*clears, *nulled]


def _check_pairs(merged: dict[str, Any]) -> None:
    for low, high in _PLANT_PAIRS:
        if merged.get(low) is not None and merged.get(high) is not None and merged[low] > merged[high]:
            raise OperationRefused(
                "range_inverted",
                f"{low} ({merged[low]}) is greater than {high} ({merged[high]}); swap them.",
            )


def _symbol_backs_name(symbol: Any, scientific_name: Any) -> bool:
    """Whether the bundled species under this name is the taxon the symbol belongs to.

    ``usda_symbol`` is import-owned data for a bundled taxon. A custom copy keeps it only
    while its scientific name is that taxon; renaming the copy to another species (or
    editing the name before the first GUI save) drops the old symbol.
    """
    if not isinstance(symbol, str) or not symbol.strip():
        return False
    if not isinstance(scientific_name, str) or not scientific_name.strip():
        return False
    from open_garden_planner.services.bundled_species_db import get_species_entry

    record = get_species_entry(scientific_name)
    if not record:
        return False
    return str(record.get("usda_symbol", "")).strip() == symbol.strip()


@operation(domain="libraries", effect="app_data", gate="write_token", undo="not_undoable",
           reason=APP_DATA_REASON)
def save_custom_plant(
    ctx: OpContext,
    *,
    plant_id: str | None = None,
    fields: dict[str, Any],
    clear_fields: list[str] | None = None,
    trusted: bool = False,
) -> dict[str, Any]:
    """Add a custom plant to the library, or change fields of one.

    Without ``plant_id`` a plant is added (a scientific or a common name is required);
    with one only the named ``fields`` change and ``clear_fields`` empties the nullable
    ones. The library hides a failed disk write, so the plant is read back from the file
    and a mismatch is refused and rolled back. Plants already placed in a plan keep their
    own copy of the species data (the app does not rewrite them).

    ``trusted`` is for the GUI: the Plant Details panel saves the whole record it holds,
    including the provider fields only the app sets. The agent tool never passes it.

    ``trusted`` is GUI-only: ``core.operations.GUI_ONLY_KWARGS`` lists it and gate G4 fails a
    tool that passes one.
    """
    library = ctx.plant_library
    # The 3D recipe is owned by ``set_plant_recipe``, not by this field edit (#1040
    # senior review): a trusted Plant Details save carries the panel's species snapshot,
    # which may predate a library recipe. Keeping the library's current value means an
    # unrelated height edit can never erase it. An untrusted (agent) save must NOT be
    # silently ignored either: it is refused as an unknown field by ``_plant_changes``.
    if trusted and isinstance(fields, dict):
        fields = {key: value for key, value in fields.items() if key != "traits3d_override"}
    values, nulled = _plant_changes(fields, clear_fields, trusted=trusted)
    existing = library.get_plant(plant_id) if plant_id is not None else None
    if plant_id is not None and existing is None:
        raise OperationRefused(
            "unknown_plant", f"No custom plant has the id {plant_id!r}. See list_custom_plants."
        )
    base = existing.to_dict() if existing is not None else PlantSpeciesData(
        scientific_name="", common_name=""
    ).to_dict()
    merged = {**base, **values, **dict.fromkeys(nulled)}
    symbol = merged.get("usda_symbol")
    if symbol and not _symbol_backs_name(symbol, merged.get("scientific_name", "")):
        merged.pop("usda_symbol", None)
    if not trusted:
        if not (merged["scientific_name"] or merged["common_name"]):
            raise OperationRefused(
                "name_required",
                "A custom plant needs a scientific_name or a common_name.",
            )
        _check_pairs(merged)
    try:
        plant = PlantSpeciesData.from_dict(merged)
    except Exception as exc:  # defensive: every field was checked above
        raise OperationRefused("invalid_value", f"The species data is not valid: {exc}") from None
    try:
        json.dumps(plant.to_dict())
    except (TypeError, ValueError):
        # Checked before the library is touched: its writer opens the file for writing first,
        # so a record that fails halfway would leave a truncated file behind.
        raise OperationRefused(
            "invalid_value", "The species data cannot be stored as JSON; check raw_data."
        ) from None
    if existing is None and not plant.source_id:
        plant.source_id = str(uuid.uuid4())  # the id add_plant would give it, known up front
    # A trusted save may carry a provider id that is already a custom plant: that entry is
    # what a rollback must put back, not delete.
    prior = existing or (library.get_plant(plant.source_id) if plant.source_id else None)
    new_id = plant_id or plant.source_id
    save_error: Exception | None = None
    try:
        if existing is None:
            new_id = library.add_plant(plant)
        else:
            assert plant_id is not None
            library.update_plant(plant_id, plant)
        stored = library.get_plant(new_id)
        # What the file holds is compared as JSON: a tuple or an int-valued float in the
        # record must not make an honest write look lost.
        wanted = json.loads(json.dumps(stored.to_dict())) if stored is not None else None
        lost = stored is None or library.stored_record(new_id) != wanted
    except Exception as error:
        # An OSError the library swallowed shows as ``lost`` above; a record that cannot be
        # written as JSON raises here, and is just as unsaved.
        lost = True
        save_error = error
    if lost:
        if prior is not None:
            library.add_plant(prior)
        elif new_id:
            library.remove_plant(new_id)
        raise OperationRefused(
            "save_failed",
            "The custom plant could not be written to disk; nothing was changed.",
        ) from save_error
    ctx.refresh_custom_plants()
    return {"action": "save_custom_plant", "plant_id": new_id,
            "detail": "added" if existing is None else "changed"}


def _item_radius(item: Any) -> float | None:
    """The plant's drawn footprint radius in cm."""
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


def _plant_names(record: dict[str, Any]) -> tuple[str, str]:
    """(scientific, common) names, lower-cased, of a species record."""
    return (
        str(record.get("scientific_name") or "").strip().lower(),
        str(record.get("common_name") or "").strip().lower(),
    )


def _same_plant_identity(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Whether two species records are the same plant (custom id, else names)."""
    a_id = str(a.get("source_id") or "")
    b_id = str(b.get("source_id") or "")
    if a_id and b_id:
        return a_id == b_id
    names = _plant_names(a)
    return bool(names[0] or names[1]) and names == _plant_names(b)


def species_edit_values(
    item: Any, record: dict[str, Any]
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """The plant's species record before and after one library record (field-edit rule).

    The new record is ``merge_calendar_data``'s, with the library record's ``family`` and
    ``nutrient_demand`` kept: the bundled calendar overlay must not silently discard what
    was just edited (#559). This is the Plant Details panel's own rule, now shared with
    ``apply_custom_species``.

    A recipe the plant already carries on its species layer survives an ordinary field
    edit when the library record is the same plant and has no recipe of its own (#1040
    senior review); loading a DIFFERENT custom species does not inherit the old one.
    """
    from open_garden_planner.services.bundled_species_db import merge_calendar_data

    old_raw = getattr(item, "metadata", {}).get("plant_species")
    old = dict(old_raw) if isinstance(old_raw, dict) else None
    new = merge_calendar_data(dict(record))
    for key in ("family", "nutrient_demand"):
        new[key] = record.get(key)
    old_override = (old or {}).get("traits3d_override")
    if (
        old_override
        and record.get("traits3d_override") is None
        and _same_plant_identity(old or {}, record)
    ):
        new["traits3d_override"] = copy.deepcopy(old_override)
    return old, new


def _changed_species_fields(
    old: dict[str, Any] | None, new: dict[str, Any]
) -> list[str]:
    """The editable species fields whose value really changes (the result's list)."""
    return [key for key in PLANT_FIELDS if (old or {}).get(key) != new.get(key)]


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


def custom_species_edit_command(
    item: Any, old_species: dict[str, Any] | None, new_species: dict[str, Any]
) -> PlantSpeciesEditCommand:
    """ONE ``PlantSpeciesEditCommand`` for the field-edit rule (built, not run).

    The panel's field edit and ``apply_custom_species`` share it, so the species dict,
    the plant's species STRING (what the sprite resolver paints) and the footprint
    (``_species_resize_radii``) undo together.
    """
    from open_garden_planner.core.commands import PlantSpeciesEditCommand
    from open_garden_planner.ui.plant_species_assignment import species_display_name

    old_radius, new_radius = _species_resize_radii(item, old_species, new_species)
    old_spacing = getattr(item, "spacing_radius_cm", None)
    # The item's ACTUAL string, verbatim, including "": a loaded legacy plant may carry
    # species metadata and no sprite name, and an undo must restore that exact state
    # (serialization emits no ``plant_species`` field then) — never a derived name.
    old_name = str(getattr(item, "plant_species", "") or "")
    return PlantSpeciesEditCommand(
        item,
        old_species,
        new_species,
        old_radius=old_radius,
        new_radius=new_radius,
        old_spacing_override=old_spacing,
        new_spacing_override=old_spacing,
        old_name=old_name,
        new_name=species_display_name(item, new_species),
    )


@operation(domain="libraries", effect="plan_write", gate="write_token")
def apply_custom_species(
    ctx: OpContext,
    *,
    item_id: str,
    plant_id: str,
    merge_into_last: bool = False,
    allow_constrained: bool = False,
    allow_group_member: bool = False,
) -> dict[str, Any]:
    """Give an existing plant a custom-library species as ONE undo step (#1168).

    The operation is the second half of the app's two-step species edit: the panel (or an
    agent) saves the edited record to the custom-plant library first
    (``save_custom_plant``, NOT undoable, #559), then applies that record here. The plant
    keeps its id, its records and its links; its species data, its species STRING (what
    the 2D and 3D renderers paint) and, when the footprint follows the species size, its
    radius change in one step.

    The rule is the Plant Details panel's field edit, for every caller: the library record
    is merged with the bundled calendar (the edited ``family`` and ``nutrient_demand``
    kept), and the footprint follows ``max_spread_cm`` only when it followed the old
    species size (a manual spacing override or a measured current spread keeps it) — the
    ``PlantSpeciesEditCommand`` path. Load/Create Custom Plant use the same rule, so one
    record cannot be sized two ways.

    ``merge_into_last`` folds a spin drag's tick into the gesture's first command
    (GUI-only). ``allow_constrained`` and ``allow_group_member`` are GUI-only too: the
    panel reached a constrained plant and a drilled-down member, an agent does not.

    Refuses an unknown ``plant_id`` before touching the plan, an item that is not a plant,
    a plant on a locked layer, a constrained plant or group member (the agent), and a
    request that would change nothing.
    """
    from open_garden_planner.core.commands import PlantSpeciesEditCommand
    from open_garden_planner.ui.operations.resolve import (
        item_center,
        refresh_soil_mismatches,
        require_unconstrained,
        resolve_plant,
    )

    plant = ctx.plant_library.get_plant(plant_id) if isinstance(plant_id, str) else None
    if plant is None:
        raise OperationRefused(
            "unknown_plant",
            f"No custom plant has the id {plant_id!r}. See list_custom_plants.",
        )
    item = resolve_plant(
        ctx, item_id, "apply_custom_species", allow_group_member=allow_group_member
    )
    if not allow_constrained:
        require_unconstrained(ctx, item, item_id, "apply_custom_species")
    record = plant.to_dict()
    record["data_source"] = "custom"
    record["source_id"] = plant_id
    old, new = species_edit_values(item, record)
    if old == new:
        raise OperationRefused(
            "unchanged", f"{item_id} already has exactly this species record; nothing to change."
        )
    changed = _changed_species_fields(old, new)
    command = custom_species_edit_command(item, old, new)
    manager = ctx.command_manager
    pending = manager.peek_undo() if merge_into_last else None
    merged = False
    if (
        merge_into_last
        and isinstance(pending, PlantSpeciesEditCommand)
        and getattr(pending, "_item", None) is item
    ):
        pending.merge_from(command)
        merged = True
    else:
        manager.execute(command)
    if merged:
        # A folded tick emits no stack signal; the plan's derived views still need it.
        from open_garden_planner.ui.canvas.items.garden_item import note_plan_changed

        note_plan_changed(item.scene())
    refresh_soil_mismatches(ctx)
    cx, cy = item_center(ctx, item)
    return {
        "action": "apply_custom_species",
        "item_id": item_id,
        "plant_id": plant_id,
        "undo_description": command.english_description,
        "changed_fields": changed,
        "radius_cm": _item_radius(item),
        "max_spread_cm": new.get("max_spread_cm"),
        "scientific_name": str(new.get("scientific_name") or ""),
        "common_name": str(new.get("common_name") or ""),
        "source": "custom",
        "x": cx,
        "y": cy,
    }


@operation(domain="libraries", effect="app_data", gate="write_token", undo="not_undoable",
           reason=APP_DATA_REASON)
def delete_custom_plant(ctx: OpContext, *, plant_id: str) -> dict[str, Any]:
    """Delete a custom plant from the library; plants placed in a plan keep their data."""
    library = ctx.plant_library
    existing = library.get_plant(plant_id) if isinstance(plant_id, str) else None
    if existing is None:
        raise OperationRefused(
            "unknown_plant", f"No custom plant has the id {plant_id!r}. See list_custom_plants."
        )
    try:
        library.remove_plant_checked(plant_id)
    except OSError as error:
        raise OperationRefused(
            "save_failed",
            "The custom plant could not be removed from the file; nothing was changed.",
        ) from error
    if library.stored_record(plant_id) is not None:
        library.add_plant(existing)
        raise OperationRefused(
            "save_failed",
            "The custom plant could not be removed from the file; nothing was changed.",
        )
    ctx.refresh_custom_plants()
    return {"action": "delete_custom_plant", "plant_id": plant_id, "detail": ""}
# -- export / import of the whole user library (#767) ----------------------------------

#: Default file name of an exported user library.
LIBRARY_DEFAULT_EXPORT_FILENAME = "Open Garden Planner Library.ogplib"
#: Suffix of a library archive.
LIBRARY_SUFFIX = ".ogplib"

#: Refusal codes ``export_library`` raises (the File menu maps them to translated text).
LIBRARY_EXPORT_CODES = frozenset({
    "invalid_path", "network_path", "bad_path", "write_failed",
})
#: Refusal codes ``import_library`` raises.
LIBRARY_IMPORT_CODES = frozenset({
    "path_required", "no_such_file", "not_a_file", "bad_path", "invalid_path",
    "network_path", "not_a_library", "library_too_large", "library_unsupported_version",
    "library_invalid", "write_failed",
})

#: Why exporting a library pushes no undo step.
LIBRARY_EXPORT_REASON = "It writes a .ogplib file to disk and does not change the plan or the library."
#: Why importing a library pushes no undo step.
LIBRARY_IMPORT_REASON = (
    "It merges an exported library file into the app-wide libraries, which are not part "
    "of the plan and are not on the undo stack."
)


def _library_path_error(error: Exception) -> OperationRefused:
    """A path refusal from ``services.agent.paths`` as an ``OperationRefused``."""
    code = getattr(error, "code", "bad_path")
    return OperationRefused(code, str(error))


@operation(domain="libraries", effect="file", gate="write_token", undo="not_undoable",
           reason=LIBRARY_EXPORT_REASON)
def export_library(ctx: OpContext, *, file_path: str | None = None) -> dict[str, Any]:
    """Export the user-authored library as one ``.ogplib`` archive (File > Export library).

    Includes custom plants, seed packets, custom companion rules, guild templates, plan
    templates and plant lists. Settings, caches, logs and plans are not included.
    ``file_path`` is the archive path (the ``.ogplib`` suffix is applied when omitted);
    with ``None`` a default name is used next to the open plan, or in Documents.
    Writes a file only; the stores and the plan are unchanged.
    """
    import logging
    from pathlib import Path as _Path

    from open_garden_planner.services.agent.exports import ExportRefused, resolve_export_path
    from open_garden_planner.services.library_transfer import (
        CompanionRuleRecord,
        write_library_archive,
    )
    from open_garden_planner.services.update_checker import get_current_version

    try:
        resolved = resolve_export_path(
            file_path if isinstance(file_path, str) or file_path is None else str(file_path),
            default_filename=LIBRARY_DEFAULT_EXPORT_FILENAME,
            suffix=LIBRARY_SUFFIX,
            project_manager=ctx.project_manager,
        )
    except ExportRefused as error:
        raise _library_path_error(error) from None
    except ValueError as error:
        raise OperationRefused("bad_path", str(error)) from None

    plants = dict(ctx.plant_library.get_all_plants())
    packets = list(ctx.seed_inventory.all())
    rules = [
        CompanionRuleRecord(
            rule.plant_a, rule.plant_b, rule.type, rule.reason, rule.reason_de
        )
        for rule in ctx.companion_service.get_custom_rules()
    ]
    guild_library = ctx.guild_library()
    guilds = [
        guild_library.templates[template_id]
        for template_id in sorted(guild_library.user_paths)
        if template_id in guild_library.templates
    ]
    plan_templates: dict[str, dict[str, Any]] = {}
    try:
        from open_garden_planner.core.plan_io import read_plan
        from open_garden_planner.services.example_library import existing_user_templates_dir

        templates_dir = existing_user_templates_dir()
        if templates_dir is not None:
            for path in sorted(
                templates_dir.glob("*.ogp"), key=lambda item: item.name.casefold()
            ):
                if path.is_file():
                    try:
                        plan_templates[path.name] = read_plan(path)
                    except Exception as error:  # one unreadable template must not block the export
                        logging.getLogger(__name__).warning(
                            "Skipping unreadable plan template %s in library export: %s",
                            _Path(path).name, error,
                        )
    except OSError as error:
        raise OperationRefused(
            "write_failed", f"The library could not be written: {error}"
        ) from error
    plant_lists = list(ctx.plant_list_store.all_lists())
    try:
        counts = write_library_archive(
            resolved,
            plants=plants,
            packets=packets,
            rules=rules,
            guild_templates=guilds,
            plan_templates=plan_templates,
            plant_lists=plant_lists,
            app_version=get_current_version(),
        )
    except OSError as error:
        raise OperationRefused(
            "write_failed", f"The library could not be written: {error}"
        ) from error
    return {
        "file_path": str(resolved),
        "format": "ogplib",
        "counts": counts,
    }


def _merge_plant_lists(ctx: OpContext, archive: Any) -> tuple[int, int]:
    return ctx.plant_list_store._merge_imported_lists(archive.plant_lists)


@operation(domain="libraries", effect="app_data", gate="write_token", undo="not_undoable",
           reason=LIBRARY_IMPORT_REASON)
def import_library(ctx: OpContext, *, file_path: str) -> dict[str, Any]:
    """Merge a ``.ogplib`` library archive (File > Import library) into the user's library.

    The whole archive is validated before anything is written. Import merges and never
    replaces: every existing entry is kept and an imported entry whose id already exists
    is skipped (companion rules by plant pair, plan templates by file name). Returns the
    number added and skipped per store. Not an undo step: the libraries are not part of
    the plan; a call that adds nothing writes nothing.
    """
    import contextlib
    import logging

    from open_garden_planner.services.agent.exports import ExportRefused, resolve_input_path
    from open_garden_planner.services.library_transfer import (
        STORE_KEYS,
        LibraryArchiveError,
        read_library_archive,
    )

    raw_path = file_path if isinstance(file_path, str) else ""
    try:
        resolved = resolve_input_path(raw_path, project_manager=ctx.project_manager)
    except ExportRefused as error:
        raise _library_path_error(error) from None
    except ValueError as error:
        raise OperationRefused("bad_path", str(error)) from None
    try:
        archive = read_library_archive(resolved)
    except LibraryArchiveError as error:
        raise OperationRefused(error.code, str(error)) from None
    except OSError as error:
        raise OperationRefused(
            "library_invalid",
            f"The library file could not be read ({type(error).__name__}).",
        ) from error

    added = dict.fromkeys(STORE_KEYS, 0)
    skipped = dict.fromkeys(STORE_KEYS, 0)
    mutated_any = False
    try:
        # Custom plants: one atomic save for all newly added records.
        a, s = ctx.plant_library._merge_imported_plants(archive.custom_plants)
        added["custom_plants"], skipped["custom_plants"] = a, s
        mutated_any = mutated_any or a > 0

        # Seed inventory.
        seed_store = ctx.seed_inventory
        new_packets = []
        for packet in archive.seed_packets:
            if seed_store.get(packet.id) is not None:
                skipped["seed_inventory"] += 1
            else:
                seed_store.add(packet)
                new_packets.append(packet)
                added["seed_inventory"] += 1
        if new_packets:
            try:
                seed_store.save()
            except OSError:
                for packet in new_packets:
                    seed_store.remove(packet.id)
                raise
            mutated_any = True

        # Custom companion rules (same plant pair kept, including reverse direction).
        rule_dicts = [
            {
                "plant_a": rule.plant_a,
                "plant_b": rule.plant_b,
                "type": rule.type,
                "reason": rule.reason,
                "reason_de": rule.reason_de,
            }
            for rule in archive.companion_rules
        ]
        a, s = ctx.companion_service._merge_imported_rules(rule_dicts)
        added["companion_rules"], skipped["companion_rules"] = a, s
        mutated_any = mutated_any or a > 0

        # User guild templates (bundled and existing user ids are kept).
        guild_library = ctx.guild_library()
        guilds_dir = guild_library.user_dir
        created_guilds_dir = not guilds_dir.is_dir()
        existing_guild_ids = set(guild_library.templates) | set(guild_library.user_paths)
        created_guild_files = []
        try:
            for template in archive.guild_templates:
                if template.id in existing_guild_ids:
                    skipped["guild_templates"] += 1
                    continue
                created = guild_library.save(template)
                created_guild_files.append(created)
                existing_guild_ids.add(template.id)
                added["guild_templates"] += 1
        except OSError:
            for path in created_guild_files:
                with contextlib.suppress(OSError):
                    path.unlink()
            if created_guilds_dir:
                with contextlib.suppress(OSError):
                    guilds_dir.rmdir()
            with contextlib.suppress(Exception):
                guild_library.reload()
            raise
        mutated_any = mutated_any or bool(created_guild_files)

        # User plan templates (existing file names are kept). The templates folder is
        # created only when a new template is actually written, so a no-op repeat
        # import writes nothing (and works on a read-only library).
        from open_garden_planner.core.plan_io import write_plan
        from open_garden_planner.services.example_library import (
            ensure_user_templates_dir,
            existing_user_templates_dir,
        )

        templates_dir = existing_user_templates_dir()
        existing_names = set() if templates_dir is None else {
            path.name.casefold()
            for path in templates_dir.glob("*.ogp")
            if path.is_file()
        }
        created_template_files = []
        created_templates_dir = False
        try:
            for name, plan in archive.plan_templates.items():
                if name.casefold() in existing_names:
                    skipped["plan_templates"] += 1
                    continue
                if templates_dir is None:
                    templates_dir = ensure_user_templates_dir()
                    created_templates_dir = True
                target = templates_dir / name
                write_plan(target, plan)
                created_template_files.append(target)
                existing_names.add(name.casefold())
                added["plan_templates"] += 1
        except OSError:
            for path in created_template_files:
                with contextlib.suppress(OSError):
                    path.unlink()
            if created_templates_dir and templates_dir is not None:
                with contextlib.suppress(OSError):
                    templates_dir.rmdir()
            raise
        mutated_any = mutated_any or bool(created_template_files)

        # Plant lists and favourites (entries of an existing list merged by id/species).
        a, s = _merge_plant_lists(ctx, archive)
        added["plant_lists"], skipped["plant_lists"] = a, s
        mutated_any = mutated_any or a > 0
    except OperationRefused:
        raise
    except OSError as error:
        raise OperationRefused(
            "write_failed",
            f"The library could not be saved: {error}",
        ) from error
    finally:
        if mutated_any:
            ctx.refresh_seed_inventory()
            ctx.refresh_custom_plants()
            ctx.refresh_companion_panel()

    logging.getLogger(__name__).info(
        "Imported library %s: added=%s skipped=%s", resolved.name, added, skipped
    )
    return {
        "action": "import_library",
        "file_path": str(resolved),
        "format": "ogplib",
        "added": added,
        "skipped": skipped,
        "total_added": sum(added.values()),
        "total_skipped": sum(skipped.values()),
    }
