"""Shared helpers for the plant database panel and search dialog.

Two responsibilities:

  * Assigning a database species to an existing plant item, used by both the
    plant database panel (Load Custom / Create Custom) and the Plants-menu
    species search so that every "assign species to an existing plant" path
    behaves identically (issue #213): writes ``metadata['plant_species']``;
    resizes the drawn footprint so its diameter equals the species'
    ``max_spread_cm`` (the visible change the issue requires) — silently,
    unless a manual ``spacing_radius_cm`` override conflicts, in which case
    the user is prompted to apply the database values or keep their custom
    ones; records a single undoable step (``ApplySpeciesCommand``).
  * ``plant_source_label()``, a translated human-readable label for where a
    plant record's data came from — shared by the search dialog's results
    list and the panel's "Data Source" tooltip (issue #297) so the two
    can't independently drift out of translation sync.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QGraphicsItem, QMessageBox, QWidget

from open_garden_planner.core.commands import ApplySpeciesCommand
from open_garden_planner.core.plant_art.resolve import species_name_for_record
from open_garden_planner.core.plant_sizing import db_spacing_radius_cm

# Spacing radii within this many cm are treated as equal (avoids prompting on
# float round-trip noise).
_SPACING_EPSILON_CM = 1e-6


def _plant_kind(plant_item: QGraphicsItem) -> str:
    """The item's plant kind as the resolver names it ("TREE", "SHRUB",
    "PERENNIAL") - empty for an item that is not a plant."""
    object_type = getattr(plant_item, "object_type", None)
    return object_type.name if object_type is not None else ""


def _plant_category_name(plant_item: QGraphicsItem) -> str | None:
    """The item's plant category as the resolver names it, or None."""
    category = getattr(plant_item, "plant_category", None)
    return category.name if category is not None else None


def _tr(text: str) -> str:
    # Keep the same context the strings are registered under in
    # scripts/fill_translations.py so translations resolve.
    return QCoreApplication.translate("PlantDatabasePanel", text)


def plant_source_label(data_source: str | None) -> str:
    """Translated, human-readable label for where a plant record's data came
    from -- shared by the search dialog's results list and the properties
    panel's "Data Source" tooltip so the two can never drift apart the way
    they did before (#297 manual-test follow-up: both independently called
    ``.title()`` on the raw ``data_source`` string, which is correct for a
    provider's proper noun -- "Trefle", "Perenual", "Permapeople" -- but
    leaks untranslated English for the two internal source ids this app
    itself controls the wording of, "custom" and "bundled").

    Args:
        data_source: The raw ``PlantSpeciesData.data_source`` value. Typed
            ``str | None``, not just ``str``: `PlantSpeciesData.from_dict()`
            reads it via ``data.get("data_source", "")``, whose default only
            applies when the key is absent -- a present-but-null JSON value
            (the same trap issue #296 already fixed twice elsewhere) yields
            ``None`` here, not an empty string.

    Returns:
        A translated label: "Custom Plant", "Bundled", "Unknown source", or
        the provider name title-cased ("Trefle", "Perenual", "Permapeople").
    """
    if not data_source:
        return _tr("Unknown source")
    if data_source == "custom":
        return _tr("Custom Plant")
    if data_source == "bundled":
        return _tr("Bundled")
    return data_source.title()


def plant_source_license(data_source: str | None) -> str:
    """Translated licence/attribution line for a plant record's data source.

    Shown in the Plant Details panel under the source label so the user can
    see the licence of the data they are viewing. Returns an empty string
    for sources that do not require attribution (custom, bundled).

    Args:
        data_source: The raw ``PlantSpeciesData.data_source`` value.

    Returns:
        A translated licence line, or empty string if no attribution needed.
    """
    if not data_source or data_source in ("custom", "bundled"):
        return ""
    if data_source == "permapeople":
        return _tr("Data: {source} · CC BY-SA 4.0").format(
            source=data_source.title()
        )
    if data_source == "trefle":
        return _tr("Data: {source} · attribution required").format(
            source=data_source.title()
        )
    if data_source == "perenual":
        return _tr("Data: {source} · free for personal/commercial use").format(
            source=data_source.title()
        )
    return ""


def confirm_apply_database_values(parent: QWidget | None) -> bool:
    """Prompt whether to overwrite a differing manual override with the DB value.

    Returns True to apply database values (clear the override), False to keep the
    user's custom value.
    """
    msg = QMessageBox(parent)
    msg.setWindowTitle(_tr("Apply Database Values"))
    msg.setText(
        _tr(
            "This plant has custom values that differ from the database. "
            "Apply the database values?"
        )
    )
    apply_btn = msg.addButton(
        _tr("Apply database values"), QMessageBox.ButtonRole.AcceptRole
    )
    msg.addButton(_tr("Keep custom values"), QMessageBox.ButtonRole.RejectRole)
    msg.setDefaultButton(apply_btn)
    msg.exec()
    return msg.clickedButton() is apply_btn


def species_override_conflicts(plant_item: QGraphicsItem, species_dict: dict[str, Any]) -> bool:
    """Whether assigning ``species_dict`` raises the "apply the database values?" question.

    True when the plant has a manual ``spacing_radius_cm`` override that disagrees with
    the spacing the database gives. A GUI asks its question BEFORE it runs an operation
    and passes the answer as ``apply_database_size`` (#834); this is the same test
    :func:`build_species_command` makes.
    """
    db_radius = db_spacing_radius_cm(species_dict)
    old_override = getattr(plant_item, "spacing_radius_cm", None)
    return (
        db_radius is not None
        and old_override is not None
        and abs(old_override - db_radius) > _SPACING_EPSILON_CM
    )


def build_species_command(
    plant_item: QGraphicsItem,
    species_dict: dict[str, Any],
    *,
    confirm: Callable[[], bool] | None = None,
) -> ApplySpeciesCommand:
    """The command that assigns ``species_dict`` to ``plant_item``, built but NOT run.

    The first half of :func:`apply_species_to_item`: it reads the plant's current state
    and decides the footprint, and hands back the ``ApplySpeciesCommand`` so a caller that
    changes many plants (``replace_species``, Find & Replace) can join the commands into
    ONE undo step. The command copies the plant's state when it is built, so build it
    right before it runs.

    Args:
        plant_item: The plant item to update (CircleItem).
        species_dict: The species record to assign (already merged via
            ``merge_calendar_data``).
        confirm: Callable returning True to apply database values when a manual
            ``spacing_radius_cm`` override conflicts with the database. Required
            for the prompt to fire; when None a conflicting override is preserved.

    The drawn footprint is resized so its diameter equals the species'
    ``max_spread_cm`` - silently in the common case (no conflicting manual
    spacing override). Only a manual override that disagrees with the database
    triggers the prompt: "apply" clears the override and resizes the footprint;
    "keep" preserves both the override and the placed size. Either way
    ``metadata['plant_species']`` is updated, and so is the item's own species
    STRING - the name the sprite resolver reads, so that the plant is drawn
    with the species' sprite and not with the one it happened to be drawn with
    (#445). The neighbour-collision *overlap* indicator is recomputed
    separately by the main window's ``_update_spacing_overlaps`` on the
    resulting ``scene.changed`` - it is not re-flagged here.
    """
    old_species = None
    existing = plant_item.metadata.get("plant_species")  # type: ignore[attr-defined]
    if isinstance(existing, dict):
        old_species = existing

    old_override = getattr(plant_item, "spacing_radius_cm", None)
    old_radius = getattr(plant_item, "radius", None)

    # The item's own species STRING is what the sprite resolver reads (#445).
    # The assignment has to write it, or the plant keeps the sprite it was
    # drawn with - in 2D and in 3D alike - while carrying the new species' data.
    old_name = getattr(plant_item, "plant_species", "") or ""
    new_name = species_name_for_record(
        species_dict,
        _plant_kind(plant_item),
        _plant_category_name(plant_item),
    )

    # Footprint radius / spacing radius the database would yield. The drawn
    # circle's diameter should equal max_spread_cm, so both derive from
    # max_spread_cm / 2 (resolved by the single sizing helper, #218).
    db_radius = db_spacing_radius_cm(species_dict)

    # Default: leave the placed footprint and the override untouched.
    new_override = old_override
    new_radius = old_radius

    # A manual spacing override that disagrees with the database is the only
    # "custom value" we ask about (the footprint resize itself is silent).
    override_conflicts = species_override_conflicts(plant_item, species_dict)

    if db_radius is not None:
        if override_conflicts:
            # Ask before discarding the manual override. "Keep" leaves the
            # override and the placed footprint exactly as they are.
            if confirm is not None and confirm():
                new_radius = db_radius  # drawn circle adopts the real plant size
                new_override = None  # let the database spacing cascade win
        else:
            # No conflicting override → silently adopt the database footprint.
            new_radius = db_radius

    from open_garden_planner.ui.canvas.geometry_apply import (
        apply_rect_like_geometry,
        capture_rect_like_geometry,
        is_resizable_rect_like,
    )

    return ApplySpeciesCommand(
        plant_item,
        old_species,
        species_dict,
        old_override,
        new_override,
        old_radius,
        new_radius,
        old_species_name=old_name,
        new_species_name=new_name,
        # Undo writes the footprint back exactly, rect and position (#825).
        old_geometry=(
            capture_rect_like_geometry(plant_item) if is_resizable_rect_like(plant_item)
            else None
        ),
        apply_geometry=apply_rect_like_geometry,
    )


def apply_species_to_item(
    plant_item: QGraphicsItem,
    species_dict: dict[str, Any],
    *,
    confirm: Callable[[], bool] | None = None,
) -> None:
    """Assign ``species_dict`` to ``plant_item`` (undoable + repaints canvas).

    Args:
        plant_item: The plant item to update (CircleItem).
        species_dict: The species record to assign (already merged via
            ``merge_calendar_data``).
        confirm: Callable returning True to apply database values when a manual
            ``spacing_radius_cm`` override conflicts with the database. Required
            for the prompt to fire; when None a conflicting override is preserved.

    One undo step: the agent's ``apply_species_record`` (#826), whose command
    :func:`build_species_command` builds (the footprint, the override, the species
    string). The question is asked before the operation runs, and only when the
    override conflicts. A record the plant already has exactly changes nothing.
    A plant in no plan's scene (a loose item a test builds) takes the command
    directly: no plan holds it.

    Raises:
        OperationRefused: the operation refused the plant (locked, grouped, ...);
            nothing has been changed.
    """
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.operations.context import in_plan_scene, item_context
    from open_garden_planner.ui.operations.network import apply_species_record

    if not in_plan_scene(plant_item):
        build_species_command(plant_item, species_dict, confirm=confirm).execute()
        return
    context = item_context(None, plant_item)
    if context is None:  # pragma: no cover - an item in a plan's scene has a context
        return
    apply_database_size = True
    if species_override_conflicts(plant_item, species_dict):
        apply_database_size = confirm is not None and confirm()
    try:
        apply_species_record(
            context,
            item_id=str(plant_item.item_id),  # type: ignore[attr-defined]
            species=dict(species_dict),
            apply_database_size=apply_database_size,
            # as the helper always applied it: a constrained plant, a drilled-down member
            allow_constrained=True,
            allow_group_member=True,
        )
    except OperationRefused as refused:
        if refused.code != "unchanged":
            raise
