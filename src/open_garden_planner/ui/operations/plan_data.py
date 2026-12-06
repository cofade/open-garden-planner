"""Plan-data operations (#821, ADR-084): task status, propagation dates, crop rotation,
amendment preferences and the shopping list.

Five kinds of project data used to be written by the views and dialogs straight into
``ProjectManager``: no command, so no undo. Each now has one command (``core/commands.py``)
and one or two operations here; the Tasks tab, the planting calendar, the Crop Rotation
panel, the Amendment Plan and the Shopping List dialogs call them, and so do the MCP
tools of ``agent_api/tools/plan_data.py``. One call is one undo step.

The reads reuse what the GUI itself reads (``ShoppingListService.build``,
``group_amendments``, the Tasks tab's generators); nothing is rebuilt by hand.
"""

from __future__ import annotations

import datetime
import logging
import math
from typing import TYPE_CHECKING, Any

from open_garden_planner.core.agent.plan_data_schema import OMITTED
from open_garden_planner.core.operations import OperationRefused, operation
from open_garden_planner.core.sim_clock import plan_day_of
from open_garden_planner.ui.operations import garden
from open_garden_planner.ui.operations import records as record_ops
from open_garden_planner.ui.operations.context import OpContext

if TYPE_CHECKING:
    from collections.abc import Sequence

    from open_garden_planner.models.crop_rotation import CropRotationHistory, PlantingRecord

logger = logging.getLogger(__name__)


# -- shared pieces ---------------------------------------------------------------


def plan_day(ctx: OpContext) -> datetime.date:
    """The plan's current day: what the Tasks tab marks a task done on (#859).

    The app's clock when the context has one (it also honours a tour's held date); the
    scene's own day, or the wall date for a bare scene, otherwise.
    """
    try:
        return ctx.plan_date()
    except AttributeError:
        return plan_day_of(ctx.scene)


def _refresh_tasks_view(ctx: OpContext) -> None:
    """Re-list the Tasks tab (debounced), as every task write does (never the calendar's
    heavy ``refresh``: the project's own signals already schedule that)."""
    try:
        view = ctx.tasks_view
    except AttributeError:
        return
    if view is not None and hasattr(view, "schedule_refresh"):
        view.schedule_refresh()


def _iso_date(value: object, field: str) -> datetime.date:
    """Parse an ISO ``YYYY-MM-DD`` date, or refuse naming the field."""
    if isinstance(value, str):
        try:
            return datetime.date.fromisoformat(value.strip())
        except ValueError:
            pass
    raise OperationRefused(
        "invalid_date", f"{field}={value!r} is not an ISO date. Use YYYY-MM-DD."
    )


# -- task status -----------------------------------------------------------------

TASK_STATUSES = ("done", "snoozed", "dismissed", "open")


def _task_id_year(task_id: str) -> int | None:
    """The year a calendar-style task id (``<species_key>:<task_type>:<year>``) ends in."""
    tail = task_id.rsplit(":", 1)[-1]
    if tail.isdigit() and 1900 <= int(tail) <= 2200:
        return int(tail)
    return None


def find_task(ctx: OpContext, task_id: str, today: datetime.date) -> tuple[str, bool] | None:
    """``(source, dismissible)`` of the task with this id, or ``None`` when there is none.

    A manual task is answered from the stored list (it cannot be dismissed: the Tasks tab
    offers Edit and Delete instead). A generated task is looked for in the tasks the
    engine derives for the year before, the year of and the year after the plan day, and
    for the year its own id names: the same generators the Tasks tab and ``get_tasks``
    run, so every id either reports is found.
    """
    from open_garden_planner.services.task_generator import generate_for_date_window

    if task_id in ctx.project_manager.manual_tasks:
        return "manual", False
    first = datetime.date(today.year - 1, 1, 1)
    last = datetime.date(today.year + 1, 12, 31)
    # A live frost alert is dated on the wall clock, not the plan's day (#859).
    wall = datetime.date.today()
    for year in (_task_id_year(task_id), wall.year if abs(wall.year - today.year) > 1 else None):
        if year is not None:
            first = min(first, datetime.date(year, 1, 1))
            last = max(last, datetime.date(year, 12, 31))
    state = garden.build_task_state(ctx, today, actionable_only=False)
    for task in generate_for_date_window(state, first, last):
        if task.task_id == task_id:
            return task.source, task.dismissible
    return None


@operation(domain="plan_data", effect="plan_write", gate="write_token")
def set_task_status(
    ctx: OpContext,
    *,
    task_id: str,
    status: str,
    snooze_until: str | None = None,
) -> dict[str, Any]:
    """Mark a task done, snoozed, dismissed or open again: one ``SetTaskStatusCommand`` (#821).

    The ``set_task_status`` tool runs this body: it checks that the task exists (and may be
    dismissed) and then runs :func:`apply_task_status`, the body the Tasks tab's Done, Snooze,
    Dismiss, Un-snooze and Reopen buttons and the planting calendar's Done toggle run on the
    task they hold (a row of their own list needs no look-up). A done task is stored with the
    plan's current day as its ``done_date``; a snooze is status ``open`` with
    ``snooze_until``; ``open`` clears the stored state.
    """
    today = plan_day(ctx)
    if not isinstance(task_id, str) or not task_id.strip():
        raise OperationRefused(
            "unknown_task", "task_id is empty. Use an id from get_tasks or get_task_calendar."
        )
    _check_status_arguments(status, snooze_until, today)
    found = find_task(ctx, task_id, today)
    if found is None:
        raise OperationRefused(
            "unknown_task",
            f"No task has id {task_id!r}. Read get_tasks or get_task_calendar for the ids "
            "of the plan's tasks.",
        )
    source, dismissible = found
    if status == "dismissed" and not dismissible:
        raise OperationRefused(
            "not_dismissible",
            f"The task {task_id!r} cannot be dismissed"
            + (
                ": a manual task is removed with delete_manual_task."
                if source == "manual"
                else f": a {source} task is part of the schedule. Use status 'snoozed' to "
                "hide it for a while or 'done' once it is finished."
            ),
        )
    return apply_task_status(ctx, task_id, status, snooze_until)


def _check_status_arguments(
    status: object, snooze_until: str | None, today: datetime.date
) -> datetime.date | None:
    """Refuse a bad status or snooze date; the snooze date as a ``date`` (or ``None``)."""
    if not isinstance(status, str) or status not in TASK_STATUSES:
        raise OperationRefused(
            "invalid_status",
            f"status={status!r} is not one of {', '.join(TASK_STATUSES)}.",
        )
    if status != "snoozed":
        if snooze_until is not None:
            raise OperationRefused(
                "unexpected_snooze_until",
                "snooze_until only goes with status 'snoozed'. Leave it out for "
                f"status {status!r}.",
            )
        return None
    if snooze_until is None:
        raise OperationRefused(
            "snooze_until_required",
            "status 'snoozed' needs snooze_until, the ISO date (YYYY-MM-DD) the task "
            "comes back on; it must be after the plan's current day.",
        )
    until = _iso_date(snooze_until, "snooze_until")
    if until <= today:
        raise OperationRefused(
            "snooze_not_future",
            f"snooze_until={until.isoformat()} is not after the plan's current day "
            f"({today.isoformat()}). Pick a later date, or use status 'open' to "
            "un-snooze the task.",
        )
    return until


def apply_task_status(
    ctx: OpContext, task_id: str, status: str, snooze_until: str | None = None
) -> dict[str, Any]:
    """Store ``status`` for a task the caller already holds: one undo step.

    Refuses a bad status or snooze date and a status the task already has ("unchanged"; the
    GUI then does nothing, silently). It does not look the task up: the Tasks tab and the
    calendar call it with a task of their own list.
    """
    from open_garden_planner.core.commands import SetTaskStatusCommand
    from open_garden_planner.services.task_status import effective_status

    today = plan_day(ctx)
    until = _check_status_arguments(status, snooze_until, today)
    current = ctx.project_manager.task_states.get(task_id)
    effective = effective_status(current, today)
    stored = (current or {}).get("status")
    if (
        (status == "done" and stored == "done")
        or (status == "dismissed" and effective == "dismissed")
        or (status == "open" and effective == "open")
        or (
            status == "snoozed"
            and effective == "snoozed"
            and until is not None
            and (current or {}).get("snooze_until") == until.isoformat()
        )
    ):
        raise OperationRefused(
            "unchanged",
            f"The task {task_id!r} already has the status {status!r}; nothing to change.",
        )

    done_date = today.isoformat() if status == "done" else None
    cmd = SetTaskStatusCommand(
        ctx.project_manager,
        task_id,
        "open" if status == "snoozed" else status,
        done_date=done_date,
        snooze_until=until.isoformat() if until is not None else None,
    )
    ctx.command_manager.execute(cmd)
    _refresh_tasks_view(ctx)
    return {
        "action": "set_task_status",
        "undo_description": cmd.english_description,
        "task_id": task_id,
        "status": status,
        "done_date": done_date,
        "snooze_until": until.isoformat() if until is not None else None,
    }


# -- propagation dates -------------------------------------------------------------


def _require_propagation_target(ctx: OpContext, species_key: object, step_id: str) -> str:
    """The stored (trimmed, lower-case) species key, or a refusal naming what is unknown."""
    from open_garden_planner.models.propagation import STEP_IDS

    if not isinstance(species_key, str) or not species_key.strip():
        raise OperationRefused(
            "unknown_species",
            "species_key is empty. Use the species_key of a propagation task from get_tasks.",
        )
    key = species_key.strip().lower()
    if step_id not in STEP_IDS:
        raise OperationRefused(
            "unknown_step",
            f"step_id={step_id!r} is not a propagation step. Use one of "
            f"{', '.join(STEP_IDS)}.",
        )
    today = plan_day(ctx)
    state = garden.build_task_state(ctx, today, actionable_only=False)
    if key not in {str(k).strip().lower() for k in state.propagation_species}:
        raise OperationRefused(
            "unknown_species",
            f"No plant of the plan has propagation data for the species {species_key!r}. "
            "Use the species_key of a propagation task from get_tasks (source 'propagation').",
        )
    return key


def apply_propagation_steps(
    ctx: OpContext,
    species_key: str,
    writes: Sequence[tuple[str, str | None, str | None]],
    *,
    action: str = "set_propagation_dates",
) -> dict[str, Any]:
    """Store or remove the date overrides of several steps of one species in ONE undo step.

    The planting calendar's date editor calls this with the species and steps it shows (no
    look-up needed); the two operations below first check the species and the step.
    ``writes`` is ``[(step_id, start_iso, end_iso)]``; ``(step_id, None, None)`` removes the
    step's override. ``set_propagation_dates`` and ``reset_propagation_dates`` pass one step;
    the planting calendar's date editor passes a whole gesture (its batch is all or nothing
    and one undo step). Steps whose override already is what is asked are left out, and a
    request that changes nothing is refused ("unchanged" / "no_override").
    """
    from open_garden_planner.core.commands import SetPropagationOverrideCommand

    if not isinstance(species_key, str) or not species_key.strip():
        raise OperationRefused(
            "unknown_species",
            "species_key is empty. Use the species_key of a propagation task from get_tasks.",
        )
    cleaned: list[tuple[str, str | None, str | None]] = []
    for step_id, start, end in writes:
        if start is None and end is None:
            cleaned.append((step_id, None, None))
            continue
        first = _iso_date(start, "start")
        last = _iso_date(end, "end")
        if last < first:
            raise OperationRefused(
                "inverted_dates",
                f"end={last.isoformat()} is before start={first.isoformat()}. A propagation "
                "step cannot end before it starts.",
            )
        cleaned.append((step_id, first.isoformat(), last.isoformat()))
    key = species_key.strip().lower()
    stored = ctx.project_manager.propagation_overrides.get(key, {})
    changing: list[tuple[str, str | None, str | None]] = []
    for step_id, start, end in cleaned:
        current = stored.get(step_id) if isinstance(stored.get(step_id), dict) else None
        if start is None:
            if current is not None:
                changing.append((step_id, None, None))
        elif current is None or (current.get("start"), current.get("end")) != (start, end):
            changing.append((step_id, start, end))
    if not changing:
        if all(start is None for _step, start, _end in cleaned):
            raise OperationRefused(
                "no_override",
                f"The species {species_key!r} has no stored dates for that step, so there is "
                "nothing to reset: the calculated dates already apply.",
            )
        raise OperationRefused(
            "unchanged",
            "The step already has exactly those dates; nothing to change.",
        )
    cmd = SetPropagationOverrideCommand(ctx.project_manager, key, changing)
    ctx.command_manager.execute(cmd)
    step_id, start, end = changing[-1]
    return {
        "action": action,
        "undo_description": cmd.english_description,
        "species_key": key,
        "step_id": step_id,
        "start": start,
        "end": end,
    }


@operation(domain="plan_data", effect="read", gate="open")
def get_propagation_dates(
    ctx: OpContext, *, species_key: str | None = None
) -> dict[str, Any]:
    """Read stored propagation date overrides for all species or one species (#1141)."""
    from open_garden_planner.models.propagation import STEP_IDS

    filter_key: str | None = None
    if species_key is not None:
        if not isinstance(species_key, str) or not species_key.strip():
            raise OperationRefused(
                "unknown_species",
                "species_key must be a non-empty string or omitted to read all overrides.",
            )
        filter_key = species_key.strip().lower()

    step_rank = {sid: idx for idx, sid in enumerate(STEP_IDS)}
    overrides: list[dict[str, str]] = []
    for raw_key, steps in sorted(ctx.project_manager.propagation_overrides.items()):
        norm_key = str(raw_key).strip().lower()
        if filter_key is not None and norm_key != filter_key:
            continue
        if not isinstance(steps, dict):
            continue
        for step_id, dates in sorted(
            steps.items(), key=lambda pair: (step_rank.get(str(pair[0]), 99), str(pair[0]))
        ):
            if not isinstance(dates, dict):
                continue
            start = dates.get("start")
            end = dates.get("end")
            if isinstance(start, str) and isinstance(end, str):
                overrides.append(
                    {
                        "species_key": norm_key,
                        "step_id": str(step_id),
                        "start": start,
                        "end": end,
                    }
                )
    return {"species_key": filter_key, "overrides": overrides}


@operation(domain="plan_data", effect="plan_write", gate="write_token")
def set_propagation_dates(
    ctx: OpContext, *, species_key: str, step_id: str, start: str, end: str
) -> dict[str, Any]:
    """Override the dates of one propagation step: one ``SetPropagationOverrideCommand`` (#821)."""
    _require_propagation_target(ctx, species_key, step_id)
    return apply_propagation_steps(ctx, species_key, [(step_id, start, end)])


@operation(domain="plan_data", effect="plan_write", gate="write_token")
def reset_propagation_dates(ctx: OpContext, *, species_key: str, step_id: str) -> dict[str, Any]:
    """Remove a step's override so its calculated dates apply again (one undo step)."""
    _require_propagation_target(ctx, species_key, step_id)
    return apply_propagation_steps(
        ctx, species_key, [(step_id, None, None)], action="reset_propagation_dates"
    )


# -- crop rotation -----------------------------------------------------------------


def is_crop_rotation_bed(item: object) -> bool:
    """Whether a canvas item is a bed/area the crop-rotation record keeps a history for.

    The rule the Crop Rotation panel and the bed indicators have always used (it moved
    here from ``GardenPlannerApp._is_bed_item``): garden bed, raised bed, greenhouse and
    cold frame. It is NOT ``is_bed_type`` (the soil rule): containers and wall planters
    have soil but no rotation, a greenhouse has rotation.
    """
    from open_garden_planner.core.object_types import ObjectType

    return getattr(item, "object_type", None) in (
        ObjectType.GARDEN_BED,
        ObjectType.RAISED_BED,
        ObjectType.GREENHOUSE,
        ObjectType.COLD_FRAME,
    )


def crop_rotation_history(rotation_data: object) -> CropRotationHistory:
    """The readable records of a stored rotation dict as a history (an unreadable row is
    skipped, as the app's own rebuild does)."""
    from open_garden_planner.models.crop_rotation import CropRotationHistory

    if not rotation_data or not isinstance(rotation_data, dict):
        return CropRotationHistory()
    rows = rotation_data.get("records", [])
    parsed = [garden._read_crop_rotation_record(raw) for raw in rows] if isinstance(rows, list) else []
    return CropRotationHistory(records=[rec for rec in parsed if rec is not None])


def _record_row(record: PlantingRecord, names: dict[str, str]) -> dict[str, Any]:
    return {
        "bed_id": record.area_id,
        "bed_name": names.get(record.area_id),
        "year": record.year,
        "season": record.season,
        "species_name": record.species_name,
        "common_name": record.common_name,
        "family": record.family,
        "nutrient_demand": record.nutrient_demand,
    }


def _require_rotation_bed(ctx: OpContext, bed_id: object) -> str:
    """The bed's id as the plan stores it, or a refusal (unknown id, not a rotation bed)."""
    canonical = record_ops.canonical_id(bed_id)
    item = record_ops.find_target(ctx, canonical)
    if item is None:
        raise OperationRefused(
            "unknown_bed",
            f"No object with id {bed_id} exists in this plan. Read list_objects for the beds.",
        )
    if not is_crop_rotation_bed(item):
        raise OperationRefused(
            "not_a_rotation_bed",
            f"{bed_id} is a {getattr(getattr(item, 'object_type', None), 'name', 'object')}. "
            "Crop rotation is recorded for a GARDEN_BED, RAISED_BED, GREENHOUSE or COLD_FRAME.",
        )
    return canonical


@operation(domain="plan_data", effect="read", gate="open")
def list_planting_records(ctx: OpContext, *, bed_id: str | None = None) -> dict[str, Any]:
    """The crop-rotation records of one bed, or of every bed (#821)."""
    canonical = _require_rotation_bed(ctx, bed_id) if bed_id is not None else None
    names = record_ops.names_by_id(ctx)
    history = crop_rotation_history(ctx.project_manager.crop_rotation)
    if canonical is not None:
        rows = history.get_records_for_area(canonical)
    else:
        rows = []
        for area in dict.fromkeys(r.area_id for r in history.records):
            rows.extend(history.get_records_for_area(area))
    return {"bed_id": canonical, "records": [_record_row(r, names) for r in rows]}


def _read_planting_record(raw: object, index: int, bed: str) -> Any:
    """One agent-supplied record as a ``PlantingRecord`` of ``bed``, or a refusal."""
    from open_garden_planner.models.crop_rotation import (
        NUTRIENT_DEMANDS,
        SEASONS,
        PlantingRecord,
    )

    where = f"records[{index}]"
    if not isinstance(raw, dict):
        raise OperationRefused(
            "invalid_record",
            f"{where} must be an object {{year, season, species_name, common_name, family, "
            "nutrient_demand}}.",
        )
    year = raw.get("year")
    if isinstance(year, bool) or not isinstance(year, int) or not 1900 <= year <= 2200:
        raise OperationRefused(
            "invalid_year", f"{where}.year={year!r} must be a whole year between 1900 and 2200."
        )
    season = raw.get("season", "spring")
    if not isinstance(season, str) or season not in SEASONS:
        raise OperationRefused(
            "invalid_season", f"{where}.season={season!r} is not one of {', '.join(SEASONS)}."
        )
    demand = raw.get("nutrient_demand", "")
    if not isinstance(demand, str) or (demand != "" and demand not in NUTRIENT_DEMANDS):
        raise OperationRefused(
            "invalid_demand",
            f"{where}.nutrient_demand={demand!r} is not one of {', '.join(NUTRIENT_DEMANDS)} "
            "(or empty when it is not recorded).",
        )
    texts: dict[str, str] = {}
    for field in ("species_name", "common_name", "family"):
        value = raw.get(field, "")
        if not isinstance(value, str):
            raise OperationRefused(
                "invalid_record", f"{where}.{field} must be text; got {value!r}."
            )
        texts[field] = value.strip()
    if not texts["species_name"] and not texts["common_name"]:
        raise OperationRefused(
            "empty_record",
            f"{where} names no crop. Give species_name or common_name (the Add record "
            "dialog refuses the same).",
        )
    return PlantingRecord(
        year=year, season=season, nutrient_demand=demand, area_id=bed, **texts
    )


def replace_bed_records(
    ctx: OpContext, bed_id: str, new_records: Sequence[PlantingRecord]
) -> dict[str, Any]:
    """Make ``new_records`` the whole record list of one bed, in ONE undo step.

    Built from the plan's CURRENT stored rows right before the command is made: every row
    of another bed, and every row that cannot be read (nobody sees it, so nobody can
    resend it), is kept exactly as it is. A list that equals the bed's readable rows is
    refused ("unchanged"). Shared by ``set_planting_records``
    (which first checks that the bed exists and has a rotation) and the Crop Rotation
    panel's Add, Edit and Delete (which hold the selected bed).
    """
    from open_garden_planner.core.commands import SetCropRotationCommand

    canonical = record_ops.canonical_id(bed_id)
    current = ctx.project_manager.crop_rotation
    rows = current.get("records", [])
    rows = list(rows) if isinstance(rows, list) else []

    # Each stored row with the record it reads as (None when it cannot be read).
    parsed = [(raw, garden._read_crop_rotation_record(raw)) for raw in rows]

    def _replaced(raw: object, rec: Any) -> bool:
        """A readable row of THIS bed: the rows the new list replaces."""
        return rec is not None and isinstance(raw, dict) and str(raw.get("area_id", "")) == canonical

    old_bed = [rec.to_dict() for raw, rec in parsed if _replaced(raw, rec)]
    new_rows = [rec.to_dict() for rec in new_records]
    for row in new_rows:
        row["area_id"] = canonical
    if new_rows == old_bed:
        raise OperationRefused(
            "unchanged", "The bed already has exactly those records; nothing to change."
        )
    updated = dict(current)
    updated["records"] = [raw for raw, rec in parsed if not _replaced(raw, rec)] + new_rows
    cmd = SetCropRotationCommand(ctx.project_manager, updated)
    ctx.command_manager.execute(cmd)
    history = crop_rotation_history(ctx.project_manager.crop_rotation)
    names = record_ops.names_by_id(ctx)
    return {
        "action": "set_planting_records",
        "undo_description": cmd.english_description,
        "bed_id": canonical,
        "removed": len(old_bed),
        "added": len(new_rows),
        "records": [_record_row(r, names) for r in history.get_records_for_area(canonical)],
    }


@operation(domain="plan_data", effect="plan_write", gate="write_token")
def set_planting_records(
    ctx: OpContext, *, bed_id: str, records: list[dict[str, Any]]
) -> dict[str, Any]:
    """Replace ALL crop-rotation records of one bed: one ``SetCropRotationCommand`` (#821)."""
    canonical = _require_rotation_bed(ctx, bed_id)
    if not isinstance(records, list):
        raise OperationRefused(
            "not_a_list", "records must be a list of record objects (an empty list removes them)."
        )
    parsed = [_read_planting_record(raw, i, canonical) for i, raw in enumerate(records)]
    return replace_bed_records(ctx, canonical, parsed)


# -- amendment preferences -----------------------------------------------------------


def _library() -> list[tuple[str, Any]]:
    """The bundled amendment library, in the Amendment Plan dialog's order."""
    from open_garden_planner.services.amendment_loader import (
        get_default_loader,
        group_amendments,
    )

    try:
        amendments = get_default_loader().get_amendments()
    except Exception:  # the dialog degrades to an empty library the same way
        logger.warning("The amendment library could not be read", exc_info=True)
        return []
    return [(group, a) for group, members in group_amendments(amendments).items() for a in members]


def _amendment_preferences(ctx: OpContext) -> dict[str, Any]:
    pm = ctx.project_manager
    stored = pm.enabled_amendments
    allowed = None if stored is None else set(stored)
    library = _library()
    rows = [
        {
            "amendment_id": a.id,
            "name": a.name,
            "group": group,
            "organic": bool(a.organic),
            "enabled": allowed is None or a.id in allowed,
        }
        for group, a in library
    ]
    return {
        "all_enabled": stored is None,
        "enabled_amendment_ids": [r["amendment_id"] for r in rows if r["enabled"]],
        "prefer_organic": bool(pm.prefer_organic),
        "amendments": rows,
    }


@operation(domain="plan_data", effect="read", gate="open")
def get_amendment_preferences(ctx: OpContext) -> dict[str, Any]:
    """Which amendments the plan allows, the organic preference and the library (#821)."""
    return _amendment_preferences(ctx)


@operation(domain="plan_data", effect="plan_write", gate="write_token")
def set_amendment_preferences(
    ctx: OpContext,
    *,
    enabled_amendment_ids: Any = OMITTED,
    prefer_organic: bool | None = None,
) -> dict[str, Any]:
    """Change the amendment allowlist and/or the organic preference in ONE step (#821).

    ``enabled_amendment_ids`` ``None`` means "every amendment" (the plan's default: no
    allowlist stored); :data:`OMITTED` leaves the list alone, and so does a ``prefer_organic``
    of ``None`` leave the flag alone. The dialog's checkboxes send the list they show; the
    set of every id is stored as ``None``, exactly as the dialog does.
    """
    from open_garden_planner.core.commands import SetAmendmentPreferencesCommand

    pm = ctx.project_manager
    set_enabled = enabled_amendment_ids is not OMITTED
    if not set_enabled and prefer_organic is None:
        raise OperationRefused(
            "nothing_to_change",
            "Pass enabled_amendment_ids (a list, or null for all) and/or prefer_organic.",
        )
    if prefer_organic is not None and not isinstance(prefer_organic, bool):
        raise OperationRefused(
            "not_a_flag", f"prefer_organic must be true or false; got {prefer_organic!r}."
        )
    new_enabled: list[str] | None = None
    if set_enabled and enabled_amendment_ids is not None:
        if not isinstance(enabled_amendment_ids, list) or not all(
            isinstance(i, str) for i in enabled_amendment_ids
        ):
            raise OperationRefused(
                "not_a_list",
                "enabled_amendment_ids must be a list of amendment ids, or null for all.",
            )
        known = {a.id for _group, a in _library()}
        unknown = sorted(set(enabled_amendment_ids) - known)
        if unknown:
            raise OperationRefused(
                "unknown_amendment",
                f"Unknown amendment id {unknown[0]!r}. get_amendment_preferences lists the "
                "ids of the library.",
            )
        # Every id ticked is the default state: stored as None, like the dialog does.
        new_enabled = None if set(enabled_amendment_ids) == known else sorted(set(enabled_amendment_ids))
    changes = False
    if set_enabled and new_enabled != pm.enabled_amendments:
        changes = True
    if prefer_organic is not None and prefer_organic != bool(pm.prefer_organic):
        changes = True
    if not changes:
        raise OperationRefused(
            "unchanged", "The amendment preferences already are as asked; nothing to change."
        )
    cmd = SetAmendmentPreferencesCommand(
        pm,
        set_enabled=set_enabled,
        enabled_ids=new_enabled,
        prefer_organic=prefer_organic,
    )
    ctx.command_manager.execute(cmd)
    result = _amendment_preferences(ctx)
    result["action"] = "set_amendment_preferences"
    result["undo_description"] = cmd.english_description
    return result


# -- shopping list -------------------------------------------------------------------


def shopping_service(ctx: OpContext) -> Any:
    """The service the Shopping List dialog builds its rows with."""
    from open_garden_planner.services.shopping_list_service import ShoppingListService

    return ShoppingListService(
        scene=ctx.scene, soil_service=ctx.soil_service, project_manager=ctx.project_manager
    )


@operation(domain="plan_data", effect="read", gate="open")
def get_shopping_list(ctx: OpContext) -> dict[str, Any]:
    """The rows the Shopping List dialog shows, with prices and the owned flag (#821)."""
    pm = ctx.project_manager
    rows = []
    total = 0.0
    priced = False
    for item in shopping_service(ctx).build():
        excluded = pm.is_shopping_item_excluded(item.id)
        if not excluded and item.total_cost is not None:
            total += item.total_cost
            priced = True
        rows.append(
            {
                "item_id": item.id,
                "category": item.category.value,
                "name": item.name,
                "quantity": item.quantity,
                "unit": item.unit,
                "size": item.size_descriptor,
                "notes": item.notes,
                "price_each": item.price_each,
                "total_cost": item.total_cost,
                "excluded": excluded,
            }
        )
    return {"items": rows, "grand_total": total if priced else None}


@operation(domain="plan_data", effect="plan_write", gate="write_token")
def set_shopping_item(
    ctx: OpContext,
    *,
    item_id: str,
    excluded: bool | None = None,
    price: float | None = None,
    clear_price: bool = False,
) -> dict[str, Any]:
    """Change one shopping-list row's owned flag and/or price: one ``SetShoppingItemCommand`` (#821).

    The dialog's "Have" checkbox sends ``excluded``; an edited price cell sends ``price``,
    and an emptied (or negative) one sends ``clear_price``.
    """
    if not isinstance(item_id, str) or not item_id:
        raise OperationRefused(
            "unknown_item", "item_id is empty. Use an item_id from get_shopping_list."
        )
    known = {item.id for item in shopping_service(ctx).build()}
    if item_id not in known:
        raise OperationRefused(
            "unknown_item",
            f"No shopping-list item has id {item_id!r}. get_shopping_list lists the ids.",
        )
    return apply_shopping_item(
        ctx, item_id, excluded=excluded, price=price, clear_price=clear_price
    )


def apply_shopping_item(
    ctx: OpContext,
    item_id: str,
    *,
    excluded: bool | None = None,
    price: float | None = None,
    clear_price: bool = False,
) -> dict[str, Any]:
    """Change a row the caller already holds: one ``SetShoppingItemCommand`` (one undo step).

    The Shopping List dialog calls it with the row of its own table; ``set_shopping_item``
    first checks that the id is a row of the current list.
    """
    from open_garden_planner.core.commands import SetShoppingItemCommand

    if excluded is None and price is None and not clear_price:
        raise OperationRefused(
            "nothing_to_change", "Pass excluded and/or price (or clear_price=true)."
        )
    if excluded is not None and not isinstance(excluded, bool):
        raise OperationRefused("not_a_flag", f"excluded must be true or false; got {excluded!r}.")
    if clear_price and price is not None:
        raise OperationRefused(
            "price_conflict", "Pass either price or clear_price=true, not both."
        )
    if price is not None:
        if isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(price):
            raise OperationRefused("invalid_price", f"price={price!r} must be a finite number.")
        if price < 0:
            raise OperationRefused(
                "negative_price",
                f"price={price!r} is negative. Use 0 for free, or clear_price=true to remove "
                "the price.",
            )
    pm = ctx.project_manager
    current_price = pm.shopping_list_prices.get(item_id)
    changes = (
        (excluded is not None and excluded != pm.is_shopping_item_excluded(item_id))
        or (price is not None and (current_price is None or float(price) != current_price))
        or (clear_price and current_price is not None)
    )
    if not changes:
        raise OperationRefused(
            "unchanged", f"The item {item_id!r} already is as asked; nothing to change."
        )
    cmd = SetShoppingItemCommand(
        pm,
        item_id,
        excluded=excluded,
        price=float(price) if price is not None else None,
        clear_price=clear_price,
    )
    ctx.command_manager.execute(cmd)
    return {
        "action": "set_shopping_item",
        "undo_description": cmd.english_description,
        "item_id": item_id,
        "excluded": bool(pm.is_shopping_item_excluded(item_id)),
        "price_each": pm.shopping_list_prices.get(item_id),
    }

