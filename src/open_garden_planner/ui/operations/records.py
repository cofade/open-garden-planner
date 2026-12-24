"""The record helpers of the garden records operations (#820, ADR-084).

Soil tests, pest and disease logs, harvest entries and journal notes are written by
dialogs (a whole record in one hand) and by the Agent API (flat values in the other).
This module is the ONE place that constructs the twelve record commands and runs the
refreshes around them. Two layers sit on it:

* the **record-level helpers** here (``add_pest_record``, ``edit_soil_record``, ...) take
  a finished record. The GUI handlers call them with the record a dialog built, because a
  dialog may hold what a tool refuses on purpose (a lab-mode soil test, a pest entry
  without a name the user confirmed, a harvest of zero);
* the **operations** in ``ui/operations/garden.py`` take the tool's flat values, refuse
  what an agent must not do, build the record and call the same helpers.

So the commands, their order, the refreshes and the result shape exist once. This module
has no ``@operation`` of its own (an operation must be defined in its domain module).

Nothing here opens a window or reads the selection.
"""

from __future__ import annotations

import dataclasses
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from open_garden_planner.core.operations import AGENT_CALL, OperationRefused
from open_garden_planner.core.record_photos import (
    PHOTO_EXTENSIONS,
    copy_photo_into_project,
    project_directory,
)

if TYPE_CHECKING:
    from open_garden_planner.ui.operations.context import OpContext


# -- shared pieces ---------------------------------------------------------------


def write_result(
    action: str,
    command: Any,
    record_id: str,
    target_id: str | None,
    pin_id: str | None = None,
) -> dict[str, Any]:
    """The plain dict every record write returns (``RecordWriteResult``)."""
    return {
        "action": action,
        "undo_description": command.english_description,
        "record_id": record_id,
        "target_id": target_id,
        "pin_id": pin_id,
    }


def require_text(value: object, field: str) -> str:
    """``value`` as text; anything else is refused with the field's name."""
    if not isinstance(value, str):
        raise OperationRefused("not_text", f"{field} must be text; got {value!r}.")
    return value


def require_flag(value: object, field: str) -> bool:
    """``value`` as a true/false flag; anything else is refused."""
    if not isinstance(value, bool):
        raise OperationRefused("not_a_flag", f"{field} must be true or false; got {value!r}.")
    return value


def require_choice(value: object, field: str, choices: tuple[str, ...]) -> str:
    """``value`` must be one of ``choices`` (a stable English key)."""
    if not isinstance(value, str) or value not in choices:
        raise OperationRefused(
            f"unknown_{field}",
            f"{field}={value!r} is not one of {', '.join(choices)}.",
        )
    return value


def names_by_id(ctx: OpContext) -> dict[str, str]:
    """Item id to the item's name, for every named object of the scene."""
    out: dict[str, str] = {}
    for item in ctx.scene.items():
        item_id = getattr(item, "item_id", None)
        if item_id is None:
            continue
        name = getattr(item, "name", "") or ""
        if name:
            out[str(item_id)] = name
    return out


def canonical_id(target_id: object) -> str:
    """``target_id`` in the form the plan stores it (lower-case UUID text), or a refusal.

    Records are keyed by the target's ``str(item_id)``; an upper-case or braced UUID
    would otherwise miss its own history.
    """
    try:
        return str(UUID(str(target_id)))
    except (ValueError, TypeError, AttributeError):
        raise OperationRefused(
            "invalid_id",
            f"{target_id!r} is not a valid object id. Use the stable UUID from "
            "list_objects or get_object.",
        ) from None


def find_target(ctx: OpContext, target_id: str) -> Any | None:
    """The live scene item with this id, or ``None``; a malformed id is refused."""
    return ctx.scene.find_item_by_id(UUID(canonical_id(target_id)))


def is_record_target(item: Any) -> bool:
    """Whether a pest or harvest entry may be logged on ``item``: a bed, container or
    trellis (``is_plant_parent_type``) or a plant (``is_plant_type``), the objects whose
    context menu offers the dialog."""
    from open_garden_planner.core.object_types import is_plant_parent_type
    from open_garden_planner.core.plant_renderer import is_plant_type

    object_type = getattr(item, "object_type", None)
    return object_type is not None and (
        is_plant_parent_type(object_type) or is_plant_type(object_type)
    )


def require_record_target(ctx: OpContext, target_id: str, what: str) -> Any:
    """The live bed or plant ``what`` (a pest entry, a harvest) is logged on, or a refusal."""
    item = find_target(ctx, target_id)
    if item is None:
        raise OperationRefused(
            "unknown_target",
            f"No object with id {target_id} exists in this plan. Read list_objects for "
            f"the beds and plants a {what} can be logged on.",
        )
    if not is_record_target(item):
        raise OperationRefused(
            "not_a_record_target",
            f"{target_id} is a {getattr(getattr(item, 'object_type', None), 'name', 'object')}, "
            f"not a bed, container, trellis or plant, so a {what} cannot be logged on it.",
        )
    return item


def newest_first(records: list[Any]) -> list[Any]:
    """Records by date, newest first; of equal dates the one added last comes first."""
    order = sorted(range(len(records)), key=lambda i: (records[i].date, i), reverse=True)
    return [records[i] for i in order]


def find_record(records: list[Any], record_id: str) -> Any | None:
    """The record with this id (an exact match), or ``None``."""
    return next((r for r in records if r.id == record_id), None)


# -- photos ----------------------------------------------------------------------


#: Every code the photo half of a record write can raise (:func:`attach_photo` too):
#: the dialogs' Attach Photo maps each to a text (``refusal_messages.photo_messages``).
PHOTO_CODES = frozenset({
    "invalid_photo", "plan_not_saved", "photo_not_found", "not_an_image", "photo_copy_failed",
})


def _require_local_plan_for_an_agent(project_manager: Any) -> None:
    """Refuse an agent's photo write when the plan (or its folder) is on another computer.

    The plan's folder is the photo destination. ``project_directory`` resolves the plan
    path, so this check must run BEFORE it: an agent call must not make the app probe a
    remote share (#1175 review). The GUI's own Attach Photo skips it: the owner picked
    the plan's location.
    """
    if not AGENT_CALL.get():
        return
    current = getattr(project_manager, "current_file", None)
    if current is None:
        return
    from open_garden_planner.services.agent.paths import PathRefused, check_agent_path

    try:
        check_agent_path(str(current))
        check_agent_path(str(Path(str(current)).parent))
    except PathRefused as refused:
        raise OperationRefused(refused.code, str(refused)) from None


def check_photo_file(ctx: OpContext, photo_file: object) -> Path:
    """Validate a photo an agent names; nothing is copied yet (:func:`check_photo_source`)."""
    return check_photo_source(ctx.project_manager, photo_file)


def check_photo_source(project_manager: Any, photo_file: object) -> Path:
    """Validate a photo an agent names, or the dialogs' Attach Photo picks; nothing is
    copied yet.

    Refused when the plan has never been saved (the dialog disables its button for the
    same reason: the copy goes next to the plan), when the path is not an existing file,
    or when it is not an image the pickers offer (the extension AND the image reader
    must agree: a copy of ``id_rsa.png`` is not a photo). A relative path is taken from
    the plan's folder, like every other path a tool takes (#1175).
    """
    from PyQt6.QtGui import QImageReader

    from open_garden_planner.services.agent.paths import PathRefused, resolve_plan_relative

    if not isinstance(photo_file, str) or not photo_file.strip():
        raise OperationRefused(
            "invalid_photo", "photo_file must be the path of an image file."
        )
    current = getattr(project_manager, "current_file", None)
    if current is None:
        raise OperationRefused(
            "plan_not_saved",
            "A photo is copied into a folder next to the plan, so save the plan first "
            "with save_plan, then retry.",
        )
    # The destination is the plan's folder; check it before project_directory resolves
    # the plan path (#1175 review).
    _require_local_plan_for_an_agent(project_manager)
    try:
        source = resolve_plan_relative(photo_file, project_manager=project_manager)
    except PathRefused as refused:
        raise OperationRefused(refused.code, str(refused)) from None
    folder = project_directory(current)
    if folder is None:
        raise OperationRefused(
            "plan_not_saved",
            "A photo is copied into a folder next to the plan, so save the plan first "
            "with save_plan, then retry.",
        )
    if AGENT_CALL.get():
        from open_garden_planner.services.agent.paths import check_agent_path

        try:
            check_agent_path(str(folder))
        except PathRefused as refused:
            raise OperationRefused(refused.code, str(refused)) from None
    if not source.is_file():
        raise OperationRefused("photo_not_found", f"No file at {photo_file!r}.")
    shown = ", ".join(PHOTO_EXTENSIONS)
    if source.suffix.lower() not in PHOTO_EXTENSIONS or not QImageReader(str(source)).canRead():
        raise OperationRefused(
            "not_an_image", f"{photo_file!r} is not an image the app can read ({shown})."
        )
    return source


def plan_photo_change(
    ctx: OpContext,
    photo_file: str | None,
    remove_photo: object,
    current_photo_path: str | None,
    changes: dict[str, Any],
) -> Path | None:
    """The photo half of an edit: the checked source to copy, or ``None``.

    ``remove_photo`` drops the stored reference (the file stays on disk, as the dialog's
    Remove button does) by writing ``photo_path=None`` into ``changes``. A photo and a
    removal together contradict each other and are refused.
    """
    remove = require_flag(remove_photo, "remove_photo")
    if remove and photo_file is not None:
        raise OperationRefused(
            "photo_conflict", "Pass photo_file to replace the photo, or remove_photo, not both."
        )
    if remove:
        if current_photo_path is None:
            raise OperationRefused("no_photo", "The record has no photo to remove.")
        changes["photo_path"] = None
        return None
    return None if photo_file is None else check_photo_file(ctx, photo_file)


def store_photo(ctx: OpContext, source: Path, kind: str) -> str:
    """Copy a checked photo next to the plan; return the stored (relative) path.

    The LAST step of an operation, after every refusal, so a refused call leaves no file.
    """
    return store_photo_for(ctx.project_manager, source, kind)


def attach_photo(project_manager: Any, photo_file: str, kind: str) -> str:
    """The photo half of ``add_pest_log``, ``add_harvest_record`` and ``add_journal_note``
    (and their edits), run by the dialogs' Attach Photo (#826 group B): check the picked
    file and copy it next to the plan; return the stored (relative) path. The dialog
    puts that path in its record, which the operation then stores; a refusal copies
    nothing."""
    return store_photo_for(project_manager, check_photo_source(project_manager, photo_file), kind)


def store_photo_for(project_manager: Any, source: Path, kind: str) -> str:
    """:func:`store_photo`'s body, given the plan's project manager."""
    current = getattr(project_manager, "current_file", None)
    if current is None:
        raise OperationRefused("plan_not_saved", "Save the plan first with save_plan.")
    # The copy destination is the plan's folder; check it before project_directory
    # resolves the plan path (#1175 review).
    _require_local_plan_for_an_agent(project_manager)
    folder = project_directory(current)
    if folder is None:  # unreachable after check_photo_file; kept as a refusal, not a crash
        raise OperationRefused("plan_not_saved", "Save the plan first with save_plan.")
    if AGENT_CALL.get():
        from open_garden_planner.services.agent.paths import PathRefused, check_agent_path

        try:
            check_agent_path(str(folder))
        except PathRefused as refused:
            raise OperationRefused(refused.code, str(refused)) from None
    try:
        return copy_photo_into_project(folder, source, kind)
    except OSError as exc:
        raise OperationRefused(
            "photo_copy_failed", f"The photo could not be copied next to the plan: {exc}"
        ) from exc


# -- pest and disease ------------------------------------------------------------


def add_pest_record(ctx: OpContext, target_id: str, record: Any) -> dict[str, Any]:
    """Execute one ``AddPestLogCommand``; the dialog and ``add_pest_log`` both land here."""
    from open_garden_planner.core.commands import AddPestLogCommand

    command = AddPestLogCommand(ctx.project_manager, target_id, record)
    ctx.command_manager.execute(command)
    return write_result("add_pest_log", command, record.id, target_id)


def edit_pest_record(ctx: OpContext, target_id: str, record: Any) -> dict[str, Any]:
    """Execute one ``EditPestLogCommand`` replacing the record with the same id."""
    from open_garden_planner.core.commands import EditPestLogCommand

    if find_record(ctx.project_manager.get_pest_log_history(target_id).records, record.id) is None:
        raise no_pest_record(target_id, record.id)
    command = EditPestLogCommand(ctx.project_manager, target_id, record)
    ctx.command_manager.execute(command)
    return write_result("edit_pest_log", command, record.id, target_id)


def delete_pest_record(ctx: OpContext, target_id: str, record_id: str) -> dict[str, Any]:
    """Execute one ``DeletePestLogCommand``."""
    from open_garden_planner.core.commands import DeletePestLogCommand

    if find_record(ctx.project_manager.get_pest_log_history(target_id).records, record_id) is None:
        raise no_pest_record(target_id, record_id)
    command = DeletePestLogCommand(ctx.project_manager, target_id, record_id)
    ctx.command_manager.execute(command)
    return write_result("delete_pest_log", command, record_id, target_id)


def no_pest_record(target_id: str, record_id: str) -> OperationRefused:
    return OperationRefused(
        "record_not_found",
        f"{target_id} has no pest or disease entry with id {record_id}. Use "
        "list_pest_logs for the entries and their ids.",
    )


def pest_entries(ctx: OpContext, target_id: str | None) -> list[dict[str, Any]]:
    """The entries of one target, or of the whole plan, newest first."""
    names = names_by_id(ctx)
    stored = ctx.project_manager.pest_logs
    targets = [target_id] if target_id is not None else sorted(stored)
    rows: list[Any] = []
    for tid in targets:
        for record in ctx.project_manager.get_pest_log_history(tid).records:
            rows.append((tid, record))
    rows = [rows[i] for i in sorted(range(len(rows)), key=lambda i: (rows[i][1].date, i), reverse=True)]
    return [
        {
            "record_id": r.id,
            "target_id": tid,
            "target_name": names.get(tid, ""),
            "date": r.date,
            "entry_type": r.entry_type,
            "name": r.name,
            "severity": r.severity,
            "treatment": r.treatment,
            "notes": r.notes,
            "photo_path": r.photo_path,
            "resolved": r.resolved,
        }
        for tid, r in rows
    ]


def require_known_log_target(ctx: OpContext, target_id: str, stored: dict[str, Any], what: str) -> None:
    """A list asked for one target: it must be a live bed or plant, or have stored entries
    (a harvest history outlives its plant, so a deleted plant's entries stay readable)."""
    if target_id in stored:
        return
    require_record_target(ctx, target_id, what)


# -- harvest ---------------------------------------------------------------------


def harvest_species_for_target(
    ctx: OpContext, target_id: str, display_name: str = ""
) -> tuple[str, str]:
    """``(species_key, species_name)`` cached on a harvest history.

    Reads the target item's ``plant_species`` metadata; falls back to the display name,
    then to the item's localized object-type name (e.g. "Bed") so an unnamed bed or
    plant never caches an empty name (which would surface as the internal
    ``target:<uuid>`` key on the dashboard). Moved here from the main window (#820): the
    harvest dialog and ``add_harvest_record`` derive the species by this one function.
    """
    from open_garden_planner.core.object_types import get_translated_display_name
    from open_garden_planner.models.plant_data import species_key as species_key_of

    species: dict[str, Any] = {}
    type_fallback = ""
    for item in ctx.scene.items():
        if str(getattr(item, "item_id", "")) == target_id:
            meta = getattr(item, "metadata", {}) or {}
            species = meta.get("plant_species", {}) or {}
            object_type = getattr(item, "object_type", None)
            if object_type is not None:
                try:
                    type_fallback = get_translated_display_name(object_type)
                except Exception:
                    type_fallback = ""
            break
    key = species_key_of(species) if species else ""
    name = (
        species.get("common_name")
        or species.get("scientific_name")
        or display_name
        or type_fallback
    )
    return key, name


def add_harvest_record(
    ctx: OpContext, target_id: str, record: Any, display_name: str = ""
) -> dict[str, Any]:
    """Execute one ``AddHarvestRecordCommand``, the species derived as the dialog does.

    ``display_name`` is the dialog's name for the target; omitted, the target's own name.
    The command sets ``record.journal_note_id`` and creates the linked pin-less note.
    """
    from open_garden_planner.core.commands import AddHarvestRecordCommand

    name = display_name or names_by_id(ctx).get(target_id, "")
    species_key, species_name = harvest_species_for_target(ctx, target_id, name)
    command = AddHarvestRecordCommand(
        ctx.project_manager, target_id, record,
        species_key=species_key, species_name=species_name,
    )
    ctx.command_manager.execute(command)
    return write_result("add_harvest_record", command, record.id, target_id)


def edit_harvest_record(ctx: OpContext, target_id: str, record: Any) -> dict[str, Any]:
    """Execute one ``EditHarvestRecordCommand`` (it keeps the linked note in step)."""
    from open_garden_planner.core.commands import EditHarvestRecordCommand

    if find_record(ctx.project_manager.get_harvest_history(target_id).records, record.id) is None:
        raise no_harvest_record(target_id, record.id)
    command = EditHarvestRecordCommand(ctx.project_manager, target_id, record)
    ctx.command_manager.execute(command)
    return write_result("edit_harvest_record", command, record.id, target_id)


def delete_harvest_record(ctx: OpContext, target_id: str, record_id: str) -> dict[str, Any]:
    """Execute one ``DeleteHarvestRecordCommand`` (it removes the linked note as well)."""
    from open_garden_planner.core.commands import DeleteHarvestRecordCommand

    if find_record(ctx.project_manager.get_harvest_history(target_id).records, record_id) is None:
        raise no_harvest_record(target_id, record_id)
    command = DeleteHarvestRecordCommand(ctx.project_manager, target_id, record_id)
    ctx.command_manager.execute(command)
    return write_result("delete_harvest_record", command, record_id, target_id)


def no_harvest_record(target_id: str, record_id: str) -> OperationRefused:
    return OperationRefused(
        "record_not_found",
        f"{target_id} has no harvest entry with id {record_id}. Use "
        "list_harvest_records for the entries and their ids.",
    )


def harvest_entries(ctx: OpContext, target_id: str | None) -> list[dict[str, Any]]:
    """The harvest entries of one target, or of the whole plan, newest first."""
    names = names_by_id(ctx)
    stored = ctx.project_manager.harvest_logs
    targets = [target_id] if target_id is not None else sorted(stored)
    rows: list[Any] = []
    for tid in targets:
        history = ctx.project_manager.get_harvest_history(tid)
        for record in history.records:
            rows.append((tid, history, record))
    rows = [rows[i] for i in sorted(range(len(rows)), key=lambda i: (rows[i][2].date, i), reverse=True)]
    return [
        {
            "record_id": r.id,
            "target_id": tid,
            "target_name": names.get(tid, ""),
            "species_key": h.species_key,
            "species_name": h.species_name,
            "date": r.date,
            "quantity": r.quantity,
            "unit": r.unit,
            "quality": r.quality,
            "notes": r.notes,
            "photo_path": r.photo_path,
            "journal_note_id": r.journal_note_id,
        }
        for tid, h, r in rows
    ]


def require_finite_quantity(value: object) -> float:
    """A harvest quantity an agent supplies: a finite number above 0."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise OperationRefused("invalid_quantity", f"quantity={value!r} must be a number.")
    if not math.isfinite(float(value)) or float(value) <= 0:
        raise OperationRefused(
            "invalid_quantity",
            f"quantity={value} must be a finite number above 0. To record that nothing "
            "was harvested, write no entry.",
        )
    return float(value)


# -- soil ------------------------------------------------------------------------


def refresh_after_soil_write(ctx: OpContext) -> None:
    """The refreshes every soil write needs; nothing listens for soil changes by itself.

    The overlay repaint, the mismatch borders and the seasonal badges of the canvas, the
    planting calendar and the Tasks tab (a soil test moves the soil tasks).
    """
    view = ctx.view
    viewport = view.viewport()
    if getattr(view, "soil_overlay_visible", False) and viewport is not None:
        viewport.update()
    view.refresh_soil_mismatches()
    view.refresh_soil_badges()
    ctx.calendar_view.refresh_plan_data()
    ctx.tasks_view.schedule_refresh()


def add_soil_record(ctx: OpContext, target_id: str, record: Any) -> Any:
    """Execute one ``AddSoilTestCommand`` and refresh; returns the command."""
    from open_garden_planner.core.commands import AddSoilTestCommand

    command = AddSoilTestCommand(ctx.project_manager, target_id, record)
    ctx.command_manager.execute(command)
    refresh_after_soil_write(ctx)
    return command


def edit_soil_record(
    ctx: OpContext, target_id: str, record: Any, *, action: str = "edit_soil_test"
) -> dict[str, Any]:
    """Execute one ``EditSoilTestCommand`` and refresh. The dialog's edit lands here with
    the whole record (a lab test included); ``edit_soil_test`` refuses a lab test first,
    ``edit_lab_soil_test`` writes the laboratory fields first (converting a kit record
    when it is given a ppm reading, #1169). ``action`` is the name of
    the operation whose result this is."""
    from open_garden_planner.core.commands import EditSoilTestCommand

    if find_record(ctx.soil_service.get_history(target_id).records, record.id) is None:
        raise no_soil_record(target_id, record.id)
    command = EditSoilTestCommand(ctx.project_manager, target_id, record)
    ctx.command_manager.execute(command)
    refresh_after_soil_write(ctx)
    return write_result(action, command, record.id, target_id)


def delete_soil_record(ctx: OpContext, target_id: str, record_id: str) -> dict[str, Any]:
    """Execute one ``DeleteSoilTestCommand`` and refresh."""
    from open_garden_planner.core.commands import DeleteSoilTestCommand

    if find_record(ctx.soil_service.get_history(target_id).records, record_id) is None:
        raise no_soil_record(target_id, record_id)
    command = DeleteSoilTestCommand(ctx.project_manager, target_id, record_id)
    ctx.command_manager.execute(command)
    refresh_after_soil_write(ctx)
    return write_result("delete_soil_test", command, record_id, target_id)


def no_soil_record(target_id: str, record_id: str) -> OperationRefused:
    return OperationRefused(
        "record_not_found",
        f"{target_id} has no soil test with id {record_id}. Use list_soil_tests for "
        "the tests and their ids.",
    )


def soil_entries(ctx: OpContext, target_id: str) -> list[dict[str, Any]]:
    """The soil tests of one target, newest first."""
    return [
        dataclasses.asdict(r) | {"record_id": r.id}
        for r in newest_first(ctx.soil_service.get_history(target_id).records)
    ]


# -- journal ---------------------------------------------------------------------


def pins_by_note(ctx: OpContext) -> dict[str, Any]:
    """Note id to its live pin, for every pin of the scene."""
    from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem

    return {
        item.note_id: item for item in ctx.scene.items() if isinstance(item, JournalPinItem)
    }


def add_journal_note(ctx: OpContext, note: Any) -> dict[str, Any]:
    """Place a pin for ``note`` at ``(note.scene_x, note.scene_y)`` on the active layer and
    execute the one ``AddJournalNoteCommand``. Refused while the active layer is locked."""
    from open_garden_planner.core.commands import AddJournalNoteCommand
    from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem
    from open_garden_planner.ui.operations.resolve import creation_target_layer

    try:
        layer = creation_target_layer(ctx)
    except ValueError as exc:
        raise OperationRefused("locked_layer", str(exc)) from exc
    pin = JournalPinItem(
        x=note.scene_x,
        y=note.scene_y,
        note_id=note.id,
        layer_id=layer.id if layer is not None else None,
    )
    command = AddJournalNoteCommand(ctx.project_manager, ctx.scene, pin, note)
    ctx.command_manager.execute(command)
    return write_result("add_journal_note", command, note.id, None, str(pin.item_id))


def edit_journal_note(ctx: OpContext, note: Any) -> dict[str, Any]:
    """Execute one ``EditJournalNoteCommand`` for the note with ``note.id``."""
    from open_garden_planner.core.commands import EditJournalNoteCommand

    if ctx.project_manager.get_journal_note(note.id) is None:
        raise no_journal_note(note.id)
    command = EditJournalNoteCommand(ctx.project_manager, note)
    ctx.command_manager.execute(command)
    pin = pins_by_note(ctx).get(note.id)
    return write_result(
        "edit_journal_note", command, note.id, None, str(pin.item_id) if pin else None
    )


def delete_journal_pin_note(ctx: OpContext, note_id: str) -> dict[str, Any]:
    """Execute one ``DeleteJournalNoteCommand``: the note and its pin, as the GUI does.

    Refused for a note without a pin (the harvest entry's own note: it goes with that
    entry), for a pin inside a group and for a pin on a locked layer.
    """
    from open_garden_planner.core.commands import DeleteJournalNoteCommand
    from open_garden_planner.ui.operations.resolve import item_is_locked

    if ctx.project_manager.get_journal_note(note_id) is None:
        raise no_journal_note(note_id)
    pin = pins_by_note(ctx).get(note_id)
    if pin is None:
        raise OperationRefused(
            "no_pin",
            f"The note {note_id} has no pin: it belongs to a harvest entry and goes when "
            "that entry is deleted. Use list_harvest_records (journal_note_id) and "
            "delete_harvest_record.",
        )
    if pin.parentItem() is not None:
        raise OperationRefused(
            "pin_in_group",
            f"The pin of note {note_id} is a member of a group. Delete the group with "
            "delete_object, or ungroup it in the app first.",
        )
    if item_is_locked(ctx, pin):
        raise OperationRefused(
            "locked_layer",
            f"The pin of note {note_id} is on a locked layer. Unlock it with "
            "set_layer_property(layer_id, locked=False), then retry.",
        )
    command = DeleteJournalNoteCommand(ctx.project_manager, ctx.scene, pin)
    ctx.command_manager.execute(command)
    return write_result("delete_journal_note", command, note_id, None, str(pin.item_id))


def journal_delete_commands(ctx: OpContext, note_ids: list[str]) -> list[Any]:
    """The delete commands (built, NOT run) for the canvas's group delete.

    The canvas view wraps these with its item delete in one compound, so a grouped pin
    and its note undo together; ``remove_pin=False`` for a nested pin, whose placement
    the group's own delete owns. Moved here from the main window (#820).
    """
    from open_garden_planner.core.commands import DeleteJournalNoteCommand

    pins = pins_by_note(ctx)
    commands: list[Any] = []
    for note_id in note_ids:
        pin = pins.get(note_id)
        if pin is None:
            continue
        commands.append(
            DeleteJournalNoteCommand(
                ctx.project_manager, ctx.scene, pin, remove_pin=pin.parentItem() is None
            )
        )
    return commands


def no_journal_note(note_id: str) -> OperationRefused:
    return OperationRefused(
        "note_not_found",
        f"No journal note has id {note_id}. Use list_journal_notes for the notes and their ids.",
    )


def journal_entries(ctx: OpContext) -> list[dict[str, Any]]:
    """Every note with its pin's CURRENT position (the pin is the truth between saves)."""
    from open_garden_planner.models.journal_note import JournalNote

    pins = pins_by_note(ctx)
    notes = [JournalNote.from_dict(raw) for raw in ctx.project_manager.garden_journal_notes.values()]
    out = []
    for note in newest_first(notes):
        pin = pins.get(note.id)
        position = pin.scenePos() if pin is not None else None
        out.append(
            {
                "note_id": note.id,
                "date": note.date,
                "text": note.text,
                "tags": list(note.tags),
                "photo_path": note.photo_path,
                "has_pin": pin is not None,
                "pin_id": str(pin.item_id) if pin is not None else None,
                "x": position.x() if position is not None else None,
                "y": position.y() if position is not None else None,
            }
        )
    return out
