"""Garden operations (US-D2.3, US-D3.1-D3.4, #813): the bodies behind the garden tools.

Companions, succession plans, tasks, soil tests, species and bed links. The reads
curate the plan through ``services/agent/domain.py`` (the Agent API's wire schema);
each write runs the one command the GUI's own dialog or panel runs, one undo step.
"""

from __future__ import annotations

import contextlib
import datetime
import logging
from typing import TYPE_CHECKING, Any, NoReturn, cast
from uuid import UUID

from PyQt6.QtCore import QCoreApplication

from open_garden_planner.core.operations import OperationRefused, operation
from open_garden_planner.services.agent.domain import LAB_SOIL_READING_CODES
from open_garden_planner.services.soil_service import SoilService
from open_garden_planner.ui.operations.resolve import (
    item_center,
    item_constraints,
    object_type_name,
    refresh_soil_mismatches,
    resolve_item,
    resolve_plant,
)

if TYPE_CHECKING:
    from open_garden_planner.ui.operations.context import OpContext

logger = logging.getLogger(__name__)

#: Every refusal code the laboratory soil-test operations raise (#1169): the builder's
#: reading checks, the target resolution and the record edit's own. The Soil Test
#: dialog's Save maps each to a translated status text.
LAB_SOIL_CODES: frozenset[str] = LAB_SOIL_READING_CODES | frozenset({
    "invalid_bed_id",
    "unknown_bed",
    "not_a_bed",
    "record_not_found",
    "unchanged",
    "unknown_level_key",
    "empty_date",
    "date_out_of_range",
    "date_in_future",
    "stale_record",
    "lab_record",
    "not_lab_record",
    "invalid_kit_reading",
})


def _entry_species_names(entry: dict[str, Any]) -> list[str]:
    """Every name an entry can be resolved by, machine key FIRST.

    ``species_key`` is the machine contract and ``common_name`` is display text
    (that is how the curated schema documents them, and what
    ``set_succession_plan`` validates). An earlier version preferred
    ``common_name``; since the validator never checks it, an agent could store
    ``{species_key: "solanum lycopersicum", common_name: "Cabbage"}`` and the
    rotation filter would then exclude the WRONG family - Brassicaceae instead
    of Solanaceae. Key first, display name only as the fallback for a
    free-text slot.
    """
    names: list[str] = []
    for field in ("species_key", "common_name", "scientific_name"):
        value = str(entry.get(field, "") or "").strip()
        if value and value not in names:
            names.append(value)
    return names


def _lookup_entry_species(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Resolve a succession entry to a bundled species record, or None."""
    from open_garden_planner.services.bundled_species_db import lookup_species

    for name in _entry_species_names(entry):
        found = lookup_species(name)
        if found is not None:
            return found
    return None


def _read_crop_rotation_record(raw: object) -> Any:
    """Deserialize one `crop_rotation` row, or return None if it is unusable.

    A ``.ogp`` is untrusted input (architecture invariant 14), so the catch is
    deliberately broad rather than an enumerated list of exception families: a
    previous version listed four types and still let a row through, because
    `PlantingRecord.from_dict` only does `data["year"]` and never type-checks it.
    A STRING or None year then survives deserialization and raises `TypeError`
    later, inside `get_records_for_area`'s sort - i.e. outside the loop that
    was supposed to protect it, and inside a Qt signal handler whose own guard
    catches only `RuntimeError`. That is an uncaught exception in the event
    loop, the `qFatal()`/abort shape #366 recorded.

    So the row is validated, not just parsed: `year` must really be an int.
    """
    from open_garden_planner.models.crop_rotation import PlantingRecord

    try:
        if not isinstance(raw, dict):
            raise TypeError(f"a crop rotation row is not an object: {type(raw).__name__}")
        record = PlantingRecord.from_dict(raw)
        if not isinstance(record.year, int) or isinstance(record.year, bool):
            raise ValueError(f"year is not an int: {record.year!r}")
        return record
    except Exception:
        logger.warning(
            "Skipping an unreadable crop-rotation record; crop rotation "
            "indicators and the family cooldown stay incomplete until it is fixed"
        )
        return None


def _parse_agent_date(
    value: str | None,
    fallback: datetime.date,
    field: str,
) -> datetime.date:
    """Parse an agent-supplied ISO date, falling back when omitted.

    Agent read tools that answer "what is current" accept an injected date so
    the answer is reproducible and testable — a suite that pins "today"
    silently rots the day after it is written, and an agent that cannot name the
    date it reasoned about cannot explain its own answer. Omitting the field
    still means "today"; supplying a malformed one is refused rather than
    quietly ignored, because a wrong reference date produces a confidently wrong
    current_entry.
    """

    if value is None or value == "":
        return fallback
    try:
        return datetime.date.fromisoformat(str(value))
    except ValueError:
        raise ValueError(
            f"{field}={value!r} is not an ISO date. Use YYYY-MM-DD."
        ) from None


def _today() -> datetime.date:
    """Today's local date: the default date of a new soil, pest, harvest or journal record.

    The record dialogs default to ``date.today()`` (the issue's "default today"), not to
    the plan's simulated date, and the tools do the same (package-2 review). A seam so the
    tests can pin "today" apart from the plan date.
    """
    return datetime.date.today()


def _edit_date(value: str, field: str) -> str:
    """The ISO date an EDIT sets: ``None`` is "keep" (handled by the caller), and an empty
    text is refused instead of silently becoming some default (package-2 review)."""
    from open_garden_planner.core.operations import OperationRefused

    if isinstance(value, str) and not value.strip():
        raise OperationRefused(
            "empty_date",
            f"{field} is empty. Pass a date as YYYY-MM-DD, or leave {field} out to keep "
            "the record's date.",
        )
    return _parse_agent_date(value, _today(), field).isoformat()


@operation(domain="garden", effect="read", gate="open")
def suggest_companions(
    ctx: OpContext,
    *,
    species_key: str,
    exclude_antagonists_of: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Suggest companion plants for a species (US-D3.1, read-only)."""
    from open_garden_planner.config.settings import active_language
    from open_garden_planner.services.agent.domain import suggest_companions_for_agent

    # Resolve the language on the main thread, beside the other settings reads
    # the operation bodies perform.
    language = active_language()
    return [
        s.model_dump()
        for s in suggest_companions_for_agent(
            ctx.companion_service,
            species_key,
            exclude_antagonists_of=exclude_antagonists_of,
            language=language,
        )
    ]


@operation(domain="garden", effect="read", gate="open")
def find_compatible_sets(
    ctx: OpContext,
    *,
    candidates: list[str],
    size: int = 3,
    must_include: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Find mutually compatible sets of plants (US-D3.1, read-only)."""
    from open_garden_planner.services.agent.domain import find_compatible_sets_for_agent

    return [
        s.model_dump()
        for s in find_compatible_sets_for_agent(
            ctx.companion_service,
            candidates,
            size=size,
            must_include=must_include,
        )
    ]


@operation(domain="garden", effect="read", gate="open")
def find_sets_for_bed(ctx: OpContext, *, bed_plants: list[str], size: int = 3) -> dict[str, Any]:
    """Rank compatible sets by bed coverage (US-D3.1, read-only)."""
    from open_garden_planner.services.companion_sets import find_sets_for_bed

    return find_sets_for_bed(ctx.companion_service, bed_plants, size=size)


@operation(domain="garden", effect="read", gate="open")
def check_placement(
    ctx: OpContext,
    *,
    species_key: str,
    bed_id: str,
    bed_plants: list[str] | None = None,
) -> dict[str, Any]:
    """Main-thread body of the read-only MCP ``check_placement`` tool.

    Resolves the bed's own plants when the caller did not supply them, so
    an unknown ``bed_id`` is reported as such instead of looking like an
    empty bed (P1-5).

    Bed membership in this codebase is the ``parent_bed_id`` PROPERTY on
    ``GardenItem`` — NOT Qt item parenting. ``bed.childItems()`` returns
    ``[]`` for every real bed (``setParentItem`` is used only for label
    items), so the first version of this silently reported every bed as
    empty and answered ``overall="neutral"`` for a bed whose real answer
    was ``"critical"`` — a fabricated clean result, the exact failure class
    this tool exists to avoid. Membership is read the way
    ``queries.plants_in_bed`` does, and ``bed_exists`` is resolved
    UNCONDITIONALLY so supplying ``bed_plants`` cannot bypass the
    existence check.
    """
    from open_garden_planner.core.object_types import is_plant_parent_type
    from open_garden_planner.services.agent.domain import check_placement_for_agent

    bed_exists: bool | None = None
    try:
        target_id = UUID(bed_id)
    except (ValueError, TypeError, AttributeError):
        target_id = None

    resolved = bed_plants
    if target_id is not None:
        bed = ctx.scene.find_item_by_id(target_id)
        # Existence is NOT enough: a plant's own id, or a shape's, also
        # resolves. Reporting "neutral" for a non-bed says "I inspected
        # this bed's plants and none relate" about an object that is not a
        # bed — the same fabrication ADR-045's honesty invariant forbids,
        # and the published contract says an id that names no bed is
        # `unknown_bed`. `is_plant_parent_type` is the codebase's own
        # predicate for "can hold plants" and covers every bed type plus
        # TRELLIS.
        if bed is None or not is_plant_parent_type(
            getattr(bed, "object_type", None)
        ):
            bed_exists = False
        else:
            bed_exists = True
            if resolved is None:
                resolved = bed_species_keys(ctx, target_id)
    else:
        bed_exists = False

    if resolved is None and bed_exists is not False:
        # Bed exists but we could not enumerate it — say so rather than
        # implying the bed is empty.
        bed_exists = None

    return check_placement_for_agent(
        ctx.companion_service,
        species_key,
        bed_id,
        bed_plants=resolved,
        bed_exists=bed_exists,
    ).model_dump()


def bed_species_keys(ctx: OpContext, bed_id: UUID) -> list[str] | None:
    """Species keys of the plants linked to ``bed_id``.

    Reads the ``parent_bed_id`` PROPERTY, which is how this codebase
    records bed membership (``queries.plants_in_bed`` does the same, and
    ``canvas_scene``/``commands`` maintain it). Returns ``None`` only if
    the scene cannot be walked at all, so the caller can tell "the bed is
    empty" apart from "I could not look".
    """
    try:
        items = list(ctx.scene.items())
    except Exception:
        return None

    out: list[str] = []
    for item in items:
        if not ctx.scene.is_present(item):
            continue
        if getattr(item, "parent_bed_id", None) != bed_id:
            continue
        # Delegate to the SHARED resolver rather than re-implementing the
        # precedence. This was attribute-first while
        # `_companion_species_name` and `queries._species_name` are
        # metadata-first, so on a plant where both are set and DISAGREE
        # (a gallery drop sets both; a later species-search assignment
        # overwrites only the metadata) the agent resolved the stale
        # attribute and found zero relationships while the panel found real
        # ones. One resolver, one answer (the same divergence class ADR-045's
        # addendum is about).
        name = ctx.companion_species_name(item)
        if name:
            out.append(str(name).lower())
    return out


def resolve_soil_bed(ctx: OpContext, bed_id: str) -> Any:
    """Resolve ``bed_id`` to a soil-capable canvas item, or raise.

    Succession planning attaches to a BED, so this uses ``is_bed_type``
    (soil-capable: GARDEN_BED, RAISED_BED, CONTAINER, CONTAINER_ROUND,
    WALL_PLANTER) rather than the looser ``is_plant_parent_type`` that
    ``check_placement`` uses. A TRELLIS is a plant parent but holds no soil,
    so a succession plan on one is refused rather than silently accepted —
    the difference is deliberate and commented so it is not "corrected" later.
    """
    from open_garden_planner.core.object_types import is_bed_type

    try:
        target = UUID(bed_id)
    except (ValueError, TypeError, AttributeError):
        raise OperationRefused(
            "invalid_bed_id",
            f"{bed_id!r} is not a valid bed id. Use the stable UUID from "
            "list_objects or get_object."
        ) from None

    item = ctx.scene.find_item_by_id(target)
    if item is None:
        raise OperationRefused(
            "unknown_bed",
            f"No object with id {bed_id!r} exists in this plan. Read "
            "list_objects for the beds it contains."
        )
    if not is_bed_type(getattr(item, "object_type", None)):
        raise OperationRefused(
            "not_a_bed",
            f"{bed_id!r} is a "
            f"{getattr(item, 'object_type', None)} — succession planning "
            "needs a soil-capable bed (GARDEN_BED, RAISED_BED, CONTAINER, "
            "CONTAINER_ROUND or WALL_PLANTER)."
        )
    return item


def succession_plan_raw(ctx: OpContext, bed_id: str) -> dict[str, Any] | None:
    """The bed's raw succession plan dict, or None when it has no plan."""
    return ctx.project_manager.succession_plans.get(bed_id)


@operation(domain="garden", effect="read", gate="open")
def get_succession_plan(
    ctx: OpContext,
    *,
    bed_id: str,
    year: int | None,
    today: str | None,
) -> dict[str, Any]:
    """Main-thread body of the read-only ``get_succession_plan`` tool."""

    from open_garden_planner.services.agent.domain import get_succession_plan_for_agent

    resolve_soil_bed(ctx, bed_id)
    reference = _parse_agent_date(today, datetime.date.today(), "today")
    view = get_succession_plan_for_agent(
        succession_plan_raw(ctx, bed_id),
        bed_id,
        year=year,
        today=reference,
        location=ctx.project_manager.location,
    )
    return view.model_dump()


@operation(domain="garden", effect="read", gate="open")
def find_succession_gaps(
    ctx: OpContext,
    *,
    bed_id: str,
    year: int | None,
    today: str | None,
) -> list[dict[str, Any]]:
    """Main-thread body of the read-only ``find_succession_gaps`` tool."""

    from open_garden_planner.services.agent.domain import find_succession_gaps_for_agent

    resolve_soil_bed(ctx, bed_id)
    reference = _parse_agent_date(today, datetime.date.today(), "today")
    return [
        gap.model_dump()
        for gap in find_succession_gaps_for_agent(
            succession_plan_raw(ctx, bed_id),
            year=year,
            today=reference,
            location=ctx.project_manager.location,
        )
    ]


@operation(domain="garden", effect="read", gate="open")
def suggest_succession(
    ctx: OpContext,
    *,
    bed_id: str,
    gap_start: str,
    gap_end: str,
    candidates: list[str] | None,
) -> list[dict[str, Any]]:
    """Main-thread body of the read-only ``suggest_succession`` tool."""
    from open_garden_planner.services.agent.domain import suggest_succession_for_agent

    resolve_soil_bed(ctx, bed_id)
    plan_raw = succession_plan_raw(ctx, bed_id)
    records = species_records(candidates)
    within = plan_families_before(plan_raw, gap_start)
    avoid = rotation_avoid_families(ctx, bed_id)
    neighbours = concurrent_species_keys(plan_raw, gap_start, gap_end)

    return [
        s.model_dump()
        for s in suggest_succession_for_agent(
            candidates=records,
            gap_start=gap_start,
            gap_end=gap_end,
            avoid_families=avoid,
            within_plan_families=within,
            neighbour_keys=neighbours,
            service=ctx.companion_service,
        )
    ]


def species_records(candidates: list[str] | None) -> list[dict[str, Any]]:
    """Resolve species names/keys to bundled species records.

    An unresolvable name yields NO record rather than a blank placeholder, so
    it cannot be suggested as a crop with no family and no maturity.
    """

    names = candidates or []
    from open_garden_planner.services.bundled_species_db import lookup_species

    records: list[dict[str, Any]] = []
    for name in names:
        found = lookup_species(str(name))
        if found is not None:
            records.append(dict(found))
    return records


def plan_families_before(plan_raw: dict[str, Any] | None,
    gap_start: str,
) -> list[str]:
    """Botanical families the bed already plans BEFORE a gap starts.

    Succession is several crops in ONE season, which is why
    ``CropRotationService.check_plant_placement`` cannot answer this: it
    compares a candidate only against ``records[0]``, the single most recent
    planting record, and therefore cannot see "tomato after the garlic entry
    three slots ago". Succession entries also never enter the rotation
    history (only the Crop Rotation panel writes those). So the within-plan
    rule is computed here, from the plan itself, and the cross-YEAR rule is
    still delegated to the service by ``rotation_avoid_families``.
    """
    from open_garden_planner.services.agent.domain import parse_iso_date

    if not plan_raw:
        return []
    start = parse_iso_date(gap_start)
    families: list[str] = []
    for entry in plan_raw.get("entries", []):
        entry_start = parse_iso_date(str(entry.get("start_date", "")))
        if start is None or entry_start is None or entry_start >= start:
            continue
        found = _lookup_entry_species(entry)
        if found is not None and found.get("family"):
            families.append(str(found["family"]))
    return families


def rotation_avoid_families(ctx: OpContext, bed_id: str) -> list[str]:
    """Cross-year family cooldown from the existing rotation service.

    Reuses ``CropRotationService.get_recommendation`` verbatim — the 3-year
    same-family rule is its job and is already Qt-free. With no recorded
    history it reports UNKNOWN and no families to avoid, which correctly
    constrains nothing.
    """
    from open_garden_planner.models.crop_rotation import CropRotationHistory, PlantingRecord
    from open_garden_planner.services.crop_rotation_service import CropRotationService

    # One malformed record must not silently disable the cooldown for
    # EVERY bed, which a comprehension plus a broad catch did: a record
    # missing `year` raised and returned [] for the whole garden.
    records: list[PlantingRecord] = [
        rec
        for rec in (
            _read_crop_rotation_record(raw)
            for raw in ctx.project_manager.crop_rotation.get("records", [])
        )
        if rec is not None
    ]
    service = CropRotationService(CropRotationHistory(records=records))
    return list(service.get_recommendation(bed_id).avoid_families)


def concurrent_species_keys(plan_raw: dict[str, Any] | None,
    gap_start: str,
    gap_end: str,
) -> list[str]:
    """Species planted in the plan OVERLAPPING a gap — the antagonism peers."""
    from open_garden_planner.services.agent.domain import parse_iso_date

    if not plan_raw:
        return []
    start = parse_iso_date(gap_start)
    end = parse_iso_date(gap_end)
    if start is None or end is None:
        return []
    keys: list[str] = []
    for entry in plan_raw.get("entries", []):
        entry_start = parse_iso_date(str(entry.get("start_date", "")))
        entry_end = parse_iso_date(str(entry.get("end_date", "")))
        if entry_start is None or entry_end is None:
            continue
        if entry_start <= end and entry_end >= start:
            keys.extend(_entry_species_names(entry))
    return keys


#: ``set_succession_plan``'s ``plan`` when the dialog's result is not given.
DIALOG_PLAN_NOT_GIVEN: Any = object()


@operation(domain="garden", effect="plan_write", gate="write_token")
def set_succession_plan(
    ctx: OpContext,
    *,
    bed_id: str,
    entries: list[dict[str, Any]] | None,
    year: int | None,
    plan: Any = DIALOG_PLAN_NOT_GIVEN,
) -> dict[str, Any]:
    """Main-thread body of the token-gated ``set_succession_plan`` tool.

    ``plan`` is the Succession Plan dialog's (GUI-only; the agent's tool never passes
    it): the ``SuccessionPlan`` the dialog built, or ``None`` to delete the plan. The
    dialog checks its own entries and offers names outside the species roster, which the
    agent's entry builder refuses, so its result is stored as it is (#826 group B);
    ``entries`` and ``year`` are then ignored.

    Validation happens BEFORE the command is built, so a refused call never
    touches ``ProjectManager.succession_plans`` and never pushes onto the
    undo stack — the refusal path is asserted, not assumed.

    Mirrors ``_open_succession_plan_dialog``'s orchestration exactly: one
    ``SetSuccessionPlanCommand`` executed through the shared CommandManager.
    The canvas succession badge is refreshed by the already-wired
    ``succession_plans_changed`` signal chain, not by a duplicated call here.

    ``plan`` is GUI-only: ``core.operations.GUI_ONLY_KWARGS`` lists it and gate G4 fails a
    tool that passes one.
    """

    from open_garden_planner.core.agent.schema import WriteResult
    from open_garden_planner.core.commands import SetSuccessionPlanCommand
    from open_garden_planner.services.agent.domain import (
        SuccessionPlanError,
        build_succession_plan_for_agent,
    )

    if plan is not DIALOG_PLAN_NOT_GIVEN:
        # The dialog is offered on every plant parent (a trellis too, through the bed
        # menu's is_plant_parent_type), as it always was: only the bed's presence counts.
        try:
            resolve_soil_bed(ctx, bed_id)
        except OperationRefused as refused:
            if refused.code != "not_a_bed":
                raise
        dialog_cmd = SetSuccessionPlanCommand(ctx.project_manager, bed_id, plan)
        ctx.command_manager.execute(dialog_cmd)
        return WriteResult(
            action="set_succession_plan", undo_description=dialog_cmd.english_description,
        ).model_dump()

    resolve_soil_bed(ctx, bed_id)

    resolved_year = year or datetime.date.today().year
    if resolved_year < 1900 or resolved_year > 2200:
        raise ValueError(
            f"year {resolved_year} is out of range; pass a four-digit year."
        )

    known = known_species_keys(ctx)
    if not known:
        logger.warning(
            "Species roster unavailable; succession writes will accept any "
            "species_key, so the rotation and companion checks cannot run "
            "on them."
        )

    try:
        plan = build_succession_plan_for_agent(
            entries,
            bed_id,
            resolved_year,
            known_species_keys=known or None,
        )
    except SuccessionPlanError as exc:
        raise ValueError(str(exc)) from exc

    cmd = SetSuccessionPlanCommand(ctx.project_manager, bed_id, plan)
    ctx.command_manager.execute(cmd)
    return WriteResult(
        action="set_succession_plan",
        undo_description=(
            "Delete succession plan"
            if plan is None
            else f"Set succession plan ({len(plan.entries)} entries)"
        ),
    ).model_dump()


def build_task_state(
    ctx: OpContext,
    today: datetime.date,
    *,
    year: int | None = None,
    actionable_only: bool = True,
) -> Any:
    """Build the shared ``PlanState`` with an injected reference date.

    One snapshot per tool call, exactly as the Tasks tab builds it, so an
    agent and the user's own task list can never describe different tasks
    from different inputs. ``today`` is threaded through
    ``build_plan_state`` rather than read here, which is what makes the
    whole answer reproducible.
    """
    from open_garden_planner.services.task_generator import build_plan_state

    return build_plan_state(
        ctx.scene,
        ctx.project_manager,
        ctx.frost_alerts,
        ctx.soil_service,
        today=today,
        year=year,
        actionable_only=actionable_only,
        include_propagation=True,
        # A live frost alert keeps its real-world reference day (#859), the
        # same rule the GUI surfaces use.
        weather_today=datetime.date.today(),
    )


def reference_date(today: str | None) -> datetime.date:
    """Parse the tool's injected reference date, defaulting to the wall clock."""

    return _parse_agent_date(today, datetime.date.today(), "today")


@operation(domain="garden", effect="read", gate="open")
def get_tasks(
    ctx: OpContext,
    *,
    from_date: str | None,
    to_date: str | None,
    source: str | None,
    bed_id: str | None,
    species_key: str | None,
    include_dismissed: bool,
    today: str | None,
) -> dict[str, Any]:
    """Main-thread body of the read-only ``get_tasks`` tool."""

    from open_garden_planner.services.agent.domain import (
        TASK_SOURCES,
        get_tasks_for_agent,
    )
    from open_garden_planner.services.task_generator import generate_for_date_window

    if source is not None and source not in TASK_SOURCES:
        raise ValueError(
            f"source={source!r} is not a task source. Use one of: "
            f"{', '.join(TASK_SOURCES)}."
        )
    if bed_id is not None:
        resolve_soil_bed(ctx, bed_id)

    reference = reference_date(today)
    start = (
        _parse_agent_date(from_date, reference - datetime.timedelta(days=30), "from_date")
        if from_date
        else None
    )
    end = (
        _parse_agent_date(to_date, reference + datetime.timedelta(days=30), "to_date")
        if to_date
        else None
    )

    state = build_task_state(
        ctx,
        reference, actionable_only=from_date is None and to_date is None,
    )
    view = get_tasks_for_agent(
        generate_for_date_window(
            state,
            start or reference - datetime.timedelta(days=30),
            end or reference + datetime.timedelta(days=30),
        ),
        today=reference,
        task_states=ctx.project_manager.task_states,
        from_date=start,
        to_date=end,
        source=source,
        bed_id=bed_id,
        species_key=species_key,
        include_dismissed=include_dismissed,
        has_frost_dates=state.last_frost is not None or state.first_frost is not None,
    )
    return view.model_dump()


@operation(domain="garden", effect="read", gate="open")
def get_task_calendar(ctx: OpContext, *, year: int | None, today: str | None) -> dict[str, Any]:
    """Main-thread body of the read-only ``get_task_calendar`` tool."""

    from open_garden_planner.services.agent.domain import get_task_calendar_for_agent
    from open_garden_planner.services.task_generator import generate_for_date_window

    reference = reference_date(today)
    if year is not None and (year < 1900 or year > 2200):
        raise ValueError(f"year {year} is out of range; pass a four-digit year.")
    state = build_task_state(ctx, reference, year=year, actionable_only=False)
    view = get_task_calendar_for_agent(
        generate_for_date_window(
            state, datetime.date(state.year, 1, 1), datetime.date(state.year, 12, 31),
        ),
        today=reference,
        year=year,
        task_states=ctx.project_manager.task_states,
        has_frost_dates=state.last_frost is not None or state.first_frost is not None,
    )
    return view.model_dump()


@operation(domain="garden", effect="plan_write", gate="write_token")
def add_manual_task(
    ctx: OpContext,
    *,
    title: str,
    date: str | None = None,
    notes: str | None = None,
    bed_id: str | None = None,
    task_id: str | None = None,
    allow_untitled: bool = False,
) -> dict[str, Any]:
    """File or edit one manual task (US-D3.3, token-gated write).

    ``allow_untitled`` is the Tasks tab's (GUI-only; the agent's tool never passes it):
    its dialog has always saved a task with an empty title (#826 group B).

    ``allow_untitled`` is GUI-only: ``core.operations.GUI_ONLY_KWARGS`` lists it and gate G4
    fails a tool that passes one.
    """
    return manual_task(ctx, title, date, notes, bed_id, task_id, adding=task_id is None,
                       allow_untitled=allow_untitled)


@operation(domain="garden", effect="plan_write", gate="write_token")
def edit_manual_task(
    ctx: OpContext,
    *,
    title: str,
    date: str | None = None,
    notes: str | None = None,
    bed_id: str | None = None,
    task_id: str | None = None,
    allow_untitled: bool = False,
) -> dict[str, Any]:
    """Edit one manual task (US-D3.3, token-gated write).

    Shares one body with ``add_manual_task``: the only difference is which
    command runs, and a separate body would be a second validation path.
    ``allow_untitled`` is the Tasks tab's, as for ``add_manual_task``.

    ``allow_untitled`` is GUI-only: ``core.operations.GUI_ONLY_KWARGS`` lists it and gate G4
    fails a tool that passes one.
    """
    return manual_task(ctx, title, date, notes, bed_id, task_id, adding=False,
                       allow_untitled=allow_untitled)


def manual_task(
    ctx: OpContext,
    title: str,
    date: str | None,
    notes: str | None,
    bed_id: str | None,
    task_id: str | None,
    *,
    adding: bool,
    allow_untitled: bool = False,
) -> dict[str, Any]:
    """Main-thread body of ``add_manual_task`` / ``edit_manual_task``.

    Validation happens BEFORE the command is built, so a refused call never
    touches ``ProjectManager.manual_tasks`` and never pushes onto the undo
    stack. One command either way, so one call is exactly one undo step.
    """

    from open_garden_planner.core.agent.schema import ManualTaskResult
    from open_garden_planner.core.commands import (
        AddManualTaskCommand,
        EditManualTaskCommand,
    )
    from open_garden_planner.models.task import ManualTask

    clean_title = (title or "").strip()
    if not clean_title and not allow_untitled:
        raise OperationRefused("empty_title", "title is required and must not be empty.")

    resolved_date = ""
    if date:
        try:
            resolved_date = _parse_agent_date(
                date, datetime.date.today(), "date"
            ).isoformat()
        except ValueError as error:
            raise OperationRefused("invalid_date", str(error)) from None

    if bed_id is not None:
        resolve_soil_bed(ctx, bed_id)

    if not adding:
        if not task_id:
            raise OperationRefused("task_id_required", "task_id is required to edit a task.")
        if task_id not in ctx.project_manager.manual_tasks:
            refuse_generated_task(task_id)

    task = ManualTask(
        date=resolved_date,
        title=clean_title,
        notes=notes or "",
        bed_id=bed_id,
    )
    if task_id:
        task.id = task_id

    cmd = (
        AddManualTaskCommand(ctx.project_manager, task)
        if adding
        else EditManualTaskCommand(ctx.project_manager, task)
    )
    ctx.command_manager.execute(cmd)
    ctx.tasks_view.schedule_refresh()
    return ManualTaskResult(
        task_id=task.id,
        title=task.title,
        date=task.date,
    ).model_dump()


#: The refusal codes the Tasks tab's add, edit and delete can meet; ``TasksView`` maps
#: each to a text (#826 group B).
MANUAL_TASK_CODES = frozenset({
    "empty_title", "invalid_date", "task_id_required", "unknown_task", "invalid_bed_id",
    "unknown_bed", "not_a_bed",
})


def refuse_generated_task(task_id: str) -> NoReturn:
    """Refuse a non-manual task id, naming why (US-D3.3).

    Raised when an id is not in ``manual_tasks``. The id is then either a
    generated task — which is derived state, rebuilt from the plan on every
    call, so editing or deleting it would be silently undone by the next
    read — or simply unknown. Both are refusals, and the message says which
    is which rather than pretending to know.
    """
    from open_garden_planner.services.agent.domain import TASK_SOURCES

    raise OperationRefused(
        "unknown_task",
        f"No manual task has id {task_id!r}. Generated tasks "
        f"({', '.join(s for s in TASK_SOURCES if s != 'manual')}) are "
        "derived from the plan and are rebuilt on every read, so they cannot "
        "be edited or deleted — editing one would be undone by the next "
        "call. Use add_manual_task for new work, and dismiss or complete "
        "this task in the Tasks tab."
    )


@operation(domain="garden", effect="plan_write", gate="write_token")
def delete_manual_task(ctx: OpContext, *, task_id: str) -> dict[str, Any]:
    """Main-thread body of the token-gated ``delete_manual_task`` tool."""
    from open_garden_planner.core.agent.schema import ManualTaskResult
    from open_garden_planner.core.commands import DeleteManualTaskCommand

    # `manual_tasks` stores ManualTask.to_dict() values, not objects.
    existing = ctx.project_manager.manual_tasks.get(task_id)
    if existing is None:
        refuse_generated_task(task_id)

    ctx.command_manager.execute(
        DeleteManualTaskCommand(ctx.project_manager, task_id)
    )
    ctx.tasks_view.schedule_refresh()
    return ManualTaskResult(
        task_id=task_id,
        title=cast(Any, existing).get("title", ""),
        date=cast(Any, existing).get("date", ""),
        deleted=True,
    ).model_dump()


def global_target_id() -> str:
    """The plan-wide soil-test target id (the GUI's 'global' default)."""
    from open_garden_planner.services.soil_service import GLOBAL_TARGET_ID

    return GLOBAL_TARGET_ID


def soil_target(ctx: OpContext, bed_id: str | None) -> tuple[str, str, bool]:
    """Resolve ``bed_id`` to a soil-test target id, its label, and a flag.

    Returns ``(target_id, display_name, is_global)``. ``bed_id=None`` means
    the plan-wide default, the same target the GUI's context menu offers.
    Anything else must be a soil-capable bed: a TRELLIS is a plant parent
    but holds no soil, so it is refused here for soil reads exactly as it is
    for a succession plan.
    """
    from open_garden_planner.services.soil_service import GLOBAL_TARGET_ID

    if bed_id is None:
        return GLOBAL_TARGET_ID, QCoreApplication.translate("GardenPlannerApp", "Plan-wide default"), True
    item = resolve_soil_bed(ctx, bed_id)
    name = getattr(item, "name", "") or str(bed_id)
    return bed_id, name, False


@operation(domain="garden", effect="read", gate="open")
def get_soil_status(ctx: OpContext, *, bed_id: str | None, today: str | None) -> dict[str, Any]:
    """Main-thread body of the read-only ``get_soil_status`` tool."""
    from open_garden_planner.services.agent.domain import _soil_status_from

    reference = reference_date(today)
    if bed_id is not None:
        targets = [soil_target(ctx, bed_id)]
    else:
        targets = [
            soil_target(ctx, item_id)
            for item_id in soil_bed_ids(ctx)
        ]

    payload: dict[str, Any] = {"beds": []}
    for target_id, name, _is_global in targets:
        record, source, history = effective_soil(ctx, target_id)
        view = _soil_status_from(
            bed_id=target_id,
            bed_name=name,
            record=record,
            record_source=source,
            history=history,
            today=reference,
            health_level=SoilService.health_level,
            is_test_overdue=SoilService.is_test_overdue,
        )
        payload["beds"].append(view.model_dump())
    return payload


def effective_soil(ctx: OpContext, target_id: str) -> tuple[Any, str, Any]:
    """The service's effective record, provenance and matching history."""
    return ctx.soil_service.get_effective_record_with_source(target_id)


def soil_bed_ids(ctx: OpContext) -> list[str]:
    """Every soil-capable bed id in the plan, sorted."""
    from open_garden_planner.core.object_types import is_bed_type

    ids = [
        str(cast(Any, item).item_id)
        for item in ctx.scene.items()
        if is_bed_type(getattr(item, "object_type", None))
    ]
    return sorted(ids)


@operation(domain="garden", effect="read", gate="open")
def recommend_amendments(ctx: OpContext, *, bed_id: str, today: str | None) -> dict[str, Any]:
    """Main-thread body of the read-only ``recommend_amendments`` tool."""
    from open_garden_planner.config.settings import active_language
    from open_garden_planner.services.agent.domain import (
        recommend_amendments_for_agent,
    )

    reference = reference_date(today)
    target_id, _name, _is_global = soil_target(ctx, bed_id)
    record, _source, _history = effective_soil(ctx, target_id)
    recs = SoilService.calculate_amendments(
        record,
        bed_area_m2=(
            ctx.lookup_bed_area_m2(target_id)
            if target_id != global_target_id()
            else 0.0
        ),
    )
    view = recommend_amendments_for_agent(
        bed_id=target_id,
        record=record,
        today=reference,
        recommendations=recs,
        language=active_language(),
    )
    return view.model_dump()


@operation(domain="garden", effect="read", gate="open")
def get_soil_mismatches(ctx: OpContext, *, bed_id: str | None, today: str | None) -> dict[str, Any]:
    """Main-thread body of the read-only ``get_soil_mismatches`` tool.

    Builds the per-bed species lists the same way the canvas overlay does
    (``child.metadata['plant_species']`` -> ``PlantSpeciesData.from_dict``),
    so the agent's disagreements and the user's red/amber borders come from
    one set of records rather than two lookups that can drift.
    """
    from open_garden_planner.models.plant_data import PlantSpeciesData
    from open_garden_planner.services.agent.domain import (
        get_soil_mismatches_for_agent,
    )

    reference = reference_date(today)
    wanted: set[str] = (
        {soil_target(ctx, bed_id)[0]} if bed_id is not None else set(soil_bed_ids(ctx))
    )

    all_items = list(ctx.scene.items())
    by_bed: dict[str, Any] = {}
    for item in all_items:
        target_id = str(getattr(item, "item_id", ""))
        if target_id not in wanted:
            continue
        record, _source, _history = effective_soil(ctx, target_id)
        if record is None:
            by_bed[target_id] = get_soil_mismatches_for_agent(
                bed_id=target_id,
                today=reference,
                details=[],
                coverage="no_soil_test",
            ).model_dump()
            continue
        child_ids = {str(c) for c in getattr(item, "_child_item_ids", []) or []}
        specs: list[Any] = []
        for child in all_items:
            if str(getattr(child, "item_id", "")) not in child_ids:
                continue
            ps_dict = (getattr(child, "metadata", None) or {}).get("plant_species")
            if isinstance(ps_dict, dict) and ps_dict:
                with contextlib.suppress(Exception):
                    specs.append(PlantSpeciesData.from_dict(ps_dict))
        by_bed[target_id] = get_soil_mismatches_for_agent(
            bed_id=target_id,
            today=reference,
            details=SoilService.get_mismatch_details(record, specs),
        ).model_dump()

    tested = sum(b["coverage"] == "ok" for b in by_bed.values())
    coverage = (
        "no_beds" if not by_bed else
        "no_soil_test" if not tested else
        "ok" if tested == len(by_bed) else "partial_soil_tests"
    )
    return {
        "coverage": coverage,
        "today": reference.isoformat(),
        "beds": dict(sorted(by_bed.items())),
    }


@operation(domain="garden", effect="plan_write", gate="write_token")
def record_soil_test(
    ctx: OpContext,
    *,
    bed_id: str | None,
    ph: float | None,
    n_level: int | None,
    p_level: int | None,
    k_level: int | None,
    ca_level: int | None,
    mg_level: int | None,
    s_level: int | None,
    soil_texture: str | None,
    test_date: str | None,
    notes: str | None,
) -> dict[str, Any]:
    """Main-thread body of the token-gated ``record_soil_test`` tool.

    Validation runs BEFORE the command is built, so a refused call leaves
    ``ProjectManager.soil_tests`` and the undo stack untouched — asserted in
    the tests, not assumed.

    Mirrors the GUI's soil-test orchestration: one ``AddSoilTestCommand``
    through the shared CommandManager, then the same three refreshes the
    dialog path performs, so the canvas mismatch borders, the seasonal
    badges and the dashboard all agree with the new reading.
    """

    from open_garden_planner.core.agent.schema import WriteResult
    from open_garden_planner.services.agent.domain import (
        SoilTestError,
        build_soil_record_for_agent,
    )
    from open_garden_planner.ui.operations.records import add_soil_record

    target_id, _name, _is_global = soil_target(ctx, bed_id)
    try:
        record = build_soil_record_for_agent(
            ph=ph,
            n_level=n_level,
            p_level=p_level,
            k_level=k_level,
            ca_level=ca_level,
            mg_level=mg_level,
            s_level=s_level,
            soil_texture=soil_texture,
            test_date=test_date,
            notes=notes,
            today=datetime.date.today(),
        )
    except SoilTestError as exc:
        raise ValueError(str(exc)) from exc

    # The one soil-add path (the Soil Test dialog's OK runs it too): the command, then
    # the overlay, mismatch, badge, calendar and Tasks refreshes (#820).
    command = add_soil_record(ctx, target_id, record)
    return WriteResult(
        action="record_soil_test",
        # The command's own label, as get_history shows it (it said "Remove soil test").
        undo_description=command.english_description,
    ).model_dump()


@operation(domain="garden", effect="plan_write", gate="write_token")
def record_lab_soil_test(
    ctx: OpContext,
    *,
    bed_id: str | None,
    date: str,
    ppm: dict[str, float],
    ph: float | None,
    n_level: int | None,
    p_level: int | None,
    k_level: int | None,
    ca_level: int | None,
    mg_level: int | None,
    s_level: int | None,
    soil_texture: str | None,
    notes: str | None,
) -> dict[str, Any]:
    """Main-thread body of the token-gated ``record_lab_soil_test`` tool (#1169).

    Builds the same ``SoilTestRecord(mode="lab")`` the Soil Test dialog's Lab mode
    builds for the same input (``build_lab_soil_record_for_agent``, over the shared
    ``models.soil_test.LAB_PPM_FIELDS`` table), then runs the one soil-add path the
    dialog runs: one ``AddSoilTestCommand`` and the same five refreshes.

    The optional kit levels are the readings a lab record is paired with (an agent may pass
    them); the dialog's new lab entry sends none, so no hidden Kit value is stored.

    Validation runs BEFORE the command is built, so a refused call leaves
    ``ProjectManager.soil_tests`` and the undo stack untouched.
    """
    from open_garden_planner.services.agent.domain import (
        LabSoilTestError,
        build_lab_soil_record_for_agent,
    )
    from open_garden_planner.ui.operations import records

    target_id = _record_soil_target(ctx, bed_id)
    if not isinstance(date, str) or not date.strip():
        raise OperationRefused(
            "invalid_date", "date is required: pass the sample date as YYYY-MM-DD."
        )
    try:
        record = build_lab_soil_record_for_agent(
            ppm=ppm,
            date=date,
            ph=ph,
            n_level=n_level,
            p_level=p_level,
            k_level=k_level,
            ca_level=ca_level,
            mg_level=mg_level,
            s_level=s_level,
            soil_texture=soil_texture,
            notes=notes,
        )
    except LabSoilTestError as exc:
        raise OperationRefused(exc.code, str(exc)) from exc

    command = records.add_soil_record(ctx, target_id, record)
    return records.write_result(
        "record_lab_soil_test", command, record.id, target_id
    )


@operation(domain="garden", effect="read", gate="open")
def get_plant_lists(ctx: OpContext) -> list[dict[str, Any]]:
    del ctx
    from open_garden_planner.models.plant_lists import get_plant_list_store

    store = get_plant_list_store()
    result: list[dict[str, Any]] = []
    for pl in store.all_lists():
        result.append(
            {
                "id": pl.id,
                "name": pl.name,
                "description": pl.description,
                "entries": [
                    {
                        "id": entry.id,
                        "species_key": entry.species_key,
                        "common_name": entry.species.common_name
                        if entry.species
                        else "",
                        "scientific_name": entry.species.scientific_name
                        if entry.species
                        else "",
                        "note": entry.note,
                        "added_at": entry.added_at,
                    }
                    for entry in pl.entries
                ],
            }
        )
    return result


def known_species_keys(ctx: OpContext) -> set[str]:
    """Every canonical species key this plan accepts: bundled DB + placed plants.

    The write validator needs KEYS, so this derives them directly with the
    canonical ``species_key()`` (ADR-016) instead of collecting names and
    re-resolving them.

    That distinction is the whole point for placed plants. A Permapeople or
    custom species has a ``source_id`` that is its canonical key, and its
    name resolves to NOTHING in the bundled DB - so an earlier version that
    pushed placed-plant names back through ``lookup_species`` got None for
    every one of them. The roster then missed them and ``set_succession_plan``
    refused a species the app had just shown the agent, while the sibling
    tool ``set_species`` accepted it. Three agents disagreeing about the same
    plant is worse than any one of them being wrong.
    """
    from open_garden_planner.models.plant_data import species_key
    from open_garden_planner.services.bundled_species_db import get_species_db

    keys: set[str] = set()

    def _add(record: object) -> None:
        if not isinstance(record, dict):
            return
        key = species_key(record)
        if key and key != "_unknown":
            keys.add(key)

    try:
        for record in get_species_db().values():
            _add(record)
    except Exception:
        # that fails a write; without the bundled roster the species check is
        # skipped rather than turned into a blanket refusal. The placed-plant
        # pass below still runs.
        logger.warning("Could not enumerate bundled species for validation")

    try:
        for item in ctx.scene.items():
            meta = getattr(item, "metadata", None)
            species = (meta or {}).get("plant_species")
            _add(species)
    except Exception:
        logger.warning("Could not enumerate placed plants for validation")

    return keys


@operation(domain="garden", effect="plan_write", gate="write_token")
def set_species(
    ctx: OpContext,
    *,
    item_id: str,
    species: str | None,
    apply_database_size: bool,
) -> dict[str, Any]:
    """Main-thread body of ``set_species`` — one undoable step (US-D2.3).

    Builds the command with ``ui.plant_species_assignment.build_species_command``,
    the builder issue #213 extracted so the plant-database panel and the
    Plants-menu species search behave identically (both run
    ``apply_species_record`` on it since #834/#826) — building an
    ``ApplySpeciesCommand`` here would have been another definition of "assign a
    species".

    That helper resizes the drawn footprint so its diameter equals the
    species' ``max_spread_cm``, silently, unless a manual
    ``spacing_radius_cm`` override disagrees — in which case the GUI shows
    a two-button dialog. ``apply_database_size`` is the agent's answer to
    that dialog: ``True`` applies the database values (clearing the
    override), ``False`` keeps the user's custom ones. **It is not a
    general "don't resize" switch** — without a conflicting override the
    footprint always adopts the database size, exactly as it does in the
    app.

    Deliberate asymmetry with ``create_object`` (recorded in ADR-036's
    D2.3 addendum): creation sizes a new plant from the gallery defaults,
    because ``radius`` is an explicit creation parameter and having a
    species silently overrule it would make the two arguments fight. An
    agent that wants a database-sized new plant calls ``create_object``
    and then ``set_species`` — two documented steps, not a gap.

    Clearing (``species=None``) goes through the same command with
    ``new_species=None`` and leaves the footprint alone: there is no
    database size to adopt, and shrinking a plant the user drew because
    its label was removed would be surprising.
    """
    from open_garden_planner.core.commands import ApplySpeciesCommand
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.services.bundled_species_db import (
        lookup_species,
        merge_calendar_data,
    )
    from open_garden_planner.ui.operations.constrained import (
        centres,
        moved_objects,
        unique,
    )
    from open_garden_planner.ui.operations.geometry import (
        require_constrained_edit,
        require_resizable,
        solve_constrained_edit,
    )
    from open_garden_planner.ui.plant_species_assignment import build_species_command

    item = resolve_plant(ctx, item_id, "set_species", allow_group_member=True)
    # Assigning a species RESIZES the footprint (to max_spread_cm), so this
    # is a geometry mutation and must clear the same gate resize_object
    # does. Without this an agent refused by resize_object could get the
    # resize through set_species instead — the perimeter with a door in it
    # that the US-D2.2 senior review found. Since #825 that gate is the resize
    # handle's rule, not a blanket refusal of a constrained plant.
    constrained = False
    if species is not None:
        constrained = require_constrained_edit(ctx, item, item_id, "set_species")

    current = item.metadata.get("plant_species")
    if species is None:
        old_species = current
        if not isinstance(old_species, dict):
            raise ValueError(
                f"{item_id} has no species to clear; nothing to change."
            )
        cmd = ApplySpeciesCommand(
            item,
            old_species,  # a dict — the guard above raised otherwise
            None,
            getattr(item, "spacing_radius_cm", None),
            getattr(item, "spacing_radius_cm", None),
            None,
            None,
            old_species_name=getattr(item, "plant_species", "") or "",  # the name it had
            new_species_name="",                     # ... and the name it has now
        )
        before = centres(ctx, [item])
        ctx.command_manager.execute(cmd)
        refresh_soil_mismatches(ctx)
        resulting_key = None
        undo_description = cmd.english_description
    else:
        record = lookup_species(species)
        if record is None:
            raise ValueError(
                f"No species named {species!r} in the bundled database. "
                "Read the garden://species resource for the full list "
                "(scientific names, common names and aliases all match)."
            )
        species_dict = merge_calendar_data(dict(record))
        # Re-assigning the species a plant already has is a no-op that would
        # still push an undo step — the same lie set_parent_bed refuses.
        # Compared on the canonical key, so "Tomato" and its scientific name
        # are recognised as the same request.
        resolved = species_dict.get("scientific_name")
        if (
            isinstance(current, dict)
            and resolved
            and current.get("scientific_name") == resolved
        ):
            raise ValueError(
                f"{item_id} already has species {resolved!r}; nothing to "
                "change."
            )
        if constrained:
            command = build_species_command(
                item, species_dict, confirm=lambda: apply_database_size
            )
            if command.resizes_footprint:
                require_resizable(item, item_id)
                if any(c.constraint_type.name == "EQUAL" for c in item_constraints(ctx, item)):
                    raise OperationRefused(
                        "blocked_by_constraint",
                        f"{item_id} has an EQUAL constraint, and a species resizes the "
                        "plant without resizing its EQUAL partner. Resize it with "
                        "resize_object (the partner follows), or remove the constraint "
                        "with remove_constraints first.",
                    )
                species_command, partners = solve_constrained_edit(
                    ctx, command, [item], "set_species"
                )
            else:
                species_command, partners = command, []
            before = centres(ctx, unique([item, *partners]))
            ctx.command_manager.execute(species_command)
            refresh_soil_mismatches(ctx)
        else:
            before = centres(ctx, [item])
            ctx.command_manager.execute(
                build_species_command(item, species_dict, confirm=lambda: apply_database_size)
            )
            refresh_soil_mismatches(ctx)
        resulting_key = species_dict.get("scientific_name") or species
        # Stable English label for the Agent API (#1112); matches ApplySpeciesCommand.english_description.
        undo_description = "Apply species data"

    cx, cy = item_center(ctx, item)
    return {
        "item_id": item_id,
        "action": "set_species",
        "undo_description": undo_description,
        "x": cx,
        "y": cy,
        "species_key": resulting_key,
        "moved_objects": moved_objects(ctx, before),
    }


@operation(domain="garden", effect="plan_write", gate="write_token")
def set_parent_bed(
    ctx: OpContext, *, item_id: str, bed_id: str | None, allow_group_member: bool = False
) -> dict[str, Any]:
    """Main-thread body of ``set_parent_bed`` — one undoable step (US-D2.3).

    ``allow_group_member`` is the Properties panel's alone (the agent's tool never
    passes it): the panel's Unlink button is shown for a plant drilled into in its
    group too (FR-DRILL-02), and unlinks it as it always did (#826).

    A **link change only** — the plant does not move. ``move_object`` is
    the implicit path (crossing a boundary reparents); this is the explicit
    one, and it is the only way to reach a state the GUI can reach but no
    agent could: a plant already sitting inside a bed that was drawn around
    it, and therefore never linked.

    **It deliberately does not require the plant to be geometrically inside
    the bed.** The app's own properties-panel Link action does not either,
    and refusing would make the tool useless for exactly the case it exists
    for. ``link_is_geometric`` in the result says whether the link and the
    geometry agree, so an agent can notice and tell the user.

    ``SetParentBedCommand`` handles the rest of the contract itself: its
    ``set_parent_link`` mutator removes the child id from the old bed and
    adds it to the new one, and it calls ``trigger_soil_mismatch_refresh``
    because parent-link mutations do not fire ``QGraphicsScene.changed``
    (#173). z is derived from the normalized stacking order (issue #338), so
    no explicit elevation or z snapshot is taken or restored.

    ``allow_group_member`` is GUI-only: ``core.operations.GUI_ONLY_KWARGS`` lists it and gate
    G4 fails a tool that passes one.
    """

    from open_garden_planner.core.agent import edits
    from open_garden_planner.core.commands import SetParentBedCommand
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.canvas.footprints import centre_is_inside

    plant = resolve_plant(
        ctx, item_id, "set_parent_bed", allow_group_member=allow_group_member
    )
    old_parent_id = plant.parent_bed_id

    new_parent_id: UUID | None = None
    link_is_geometric: bool | None = None
    if bed_id is not None:
        bed = resolve_item(ctx, bed_id)
        edits.require_plant_parent_type(
            object_type_name(bed), bed_id
        )
        new_parent_id = bed.item_id
        # Containment asks the app's ONE link point (bed_membership_point =
        # standing_point since #443), so this answer agrees with where the
        # sun study and the 3D scene stand the plant: a badge, a highlight
        # or a selection ring cannot move it. Note it is deliberately NOT
        # resolve.item_center's serialised-geometry centre: that one exists so
        # a reported x/y matches the read tools.
        link_is_geometric = centre_is_inside(plant, bed)

    if new_parent_id == old_parent_id:
        where = "already unlinked" if bed_id is None else f"already linked to {bed_id}"
        raise OperationRefused("unchanged", f"{item_id} is {where}; nothing to change.")

    cmd = SetParentBedCommand(
        ctx.scene, plant, old_parent_id, new_parent_id
    )
    ctx.command_manager.execute(cmd)

    cx, cy = item_center(ctx, plant)
    return {
        "item_id": item_id,
        "action": "set_parent_bed",
        "undo_description": cmd.english_description,
        "x": cx,
        "y": cy,
        "bed_membership_changed": True,
        "new_parent_bed_id": str(new_parent_id) if new_parent_id else None,
        "link_is_geometric": link_is_geometric,
    }


# -- garden records (#820): pest and disease, harvest, soil, journal -----------------
#
# Each operation takes the tool's flat values, refuses what an agent must not do and calls
# the record-level helper of ``ui/operations/records.py`` that the dialogs call as well.


@operation(domain="garden", effect="read", gate="open")
def list_pest_logs(ctx: OpContext, *, target_id: str | None) -> dict[str, Any]:
    """Main-thread body of the read-only ``list_pest_logs`` tool (#820)."""
    from open_garden_planner.ui.operations import records

    canonical = None if target_id is None else records.canonical_id(target_id)
    if canonical is not None:
        records.require_known_log_target(
            ctx, canonical, ctx.project_manager.pest_logs, "pest or disease entry"
        )
    return {"target_id": canonical, "records": records.pest_entries(ctx, canonical)}


@operation(domain="garden", effect="plan_write", gate="write_token")
def add_pest_log(
    ctx: OpContext,
    *,
    target_id: str,
    name: str,
    entry_type: str,
    severity: str,
    date: str | None,
    treatment: str,
    notes: str,
    resolved: bool,
    photo_file: str | None,
) -> dict[str, Any]:
    """Main-thread body of the token-gated ``add_pest_log`` tool (#820).

    Everything is checked BEFORE the photo is copied and the command built, so a refused
    call leaves the plan, the undo stack and the disk untouched. The empty name the
    dialog lets a user confirm is refused here: an agent has no one to confirm with.
    """
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.models.pest_log import ENTRY_TYPES, SEVERITIES, PestLogRecord
    from open_garden_planner.ui.operations import records

    item = records.require_record_target(ctx, target_id, "pest or disease entry")
    clean_name = records.require_text(name, "name").strip()
    if not clean_name:
        raise OperationRefused(
            "empty_name",
            "name must say what was seen, for example 'Aphids' or 'Powdery mildew'.",
        )
    kind = records.require_choice(entry_type, "entry_type", ENTRY_TYPES)
    level = records.require_choice(severity, "severity", SEVERITIES)
    date_text = _parse_agent_date(date, _today(), "date").isoformat()
    treatment_text = records.require_text(treatment, "treatment")
    notes_text = records.require_text(notes, "notes")
    solved = records.require_flag(resolved, "resolved")
    photo = None if photo_file is None else records.check_photo_file(ctx, photo_file)
    photo_path = None if photo is None else records.store_photo(ctx, photo, "pest")
    record = PestLogRecord(
        date=date_text, entry_type=kind, name=clean_name, severity=level,
        treatment=treatment_text, notes=notes_text, photo_path=photo_path, resolved=solved,
    )
    return records.add_pest_record(ctx, str(item.item_id), record)


@operation(domain="garden", effect="plan_write", gate="write_token")
def edit_pest_log(
    ctx: OpContext,
    *,
    target_id: str,
    record_id: str,
    name: str | None,
    entry_type: str | None,
    severity: str | None,
    date: str | None,
    treatment: str | None,
    notes: str | None,
    resolved: bool | None,
    photo_file: str | None,
    remove_photo: bool,
) -> dict[str, Any]:
    """Main-thread body of the token-gated ``edit_pest_log`` tool (#820).

    Only the fields that are given change; the record keeps its id. A call that changes
    nothing is refused, so no undo step is empty. The entry is found in the STORED history
    of the target, so an entry on a plant that has since been deleted can still be edited.
    """
    import dataclasses

    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.models.pest_log import ENTRY_TYPES, SEVERITIES
    from open_garden_planner.ui.operations import records

    target = records.canonical_id(target_id)
    existing = records.find_record(
        ctx.project_manager.get_pest_log_history(target).records, record_id
    )
    if existing is None:
        raise records.no_pest_record(target, record_id)
    changes: dict[str, Any] = {}
    if name is not None:
        clean_name = records.require_text(name, "name").strip()
        if not clean_name:
            raise OperationRefused(
                "empty_name", "name must say what was seen, for example 'Aphids'."
            )
        changes["name"] = clean_name
    if entry_type is not None:
        changes["entry_type"] = records.require_choice(entry_type, "entry_type", ENTRY_TYPES)
    if severity is not None:
        changes["severity"] = records.require_choice(severity, "severity", SEVERITIES)
    if date is not None:
        changes["date"] = _edit_date(date, "date")
    if treatment is not None:
        changes["treatment"] = records.require_text(treatment, "treatment")
    if notes is not None:
        changes["notes"] = records.require_text(notes, "notes")
    if resolved is not None:
        changes["resolved"] = records.require_flag(resolved, "resolved")
    photo = records.plan_photo_change(ctx, photo_file, remove_photo, existing.photo_path, changes)
    if not changes and photo is None:
        raise OperationRefused(
            "nothing_to_change",
            "Pass at least one field to change (name, entry_type, severity, date, "
            "treatment, notes, resolved, photo_file or remove_photo).",
        )
    changed = dataclasses.replace(existing, **changes)
    if photo is None and changed == existing:
        raise OperationRefused(
            "unchanged", "The entry already has those values; nothing to change."
        )
    if photo is not None:
        changed = dataclasses.replace(changed, photo_path=records.store_photo(ctx, photo, "pest"))
    return records.edit_pest_record(ctx, target, changed)


@operation(domain="garden", effect="plan_write", gate="write_token")
def delete_pest_log(ctx: OpContext, *, target_id: str, record_id: str) -> dict[str, Any]:
    """Main-thread body of the token-gated ``delete_pest_log`` tool (#820).

    Also what the dialog's History tab runs after its own confirmation question."""
    from open_garden_planner.ui.operations import records

    return records.delete_pest_record(ctx, records.canonical_id(target_id), record_id)


@operation(domain="garden", effect="read", gate="open")
def list_harvest_records(ctx: OpContext, *, target_id: str | None) -> dict[str, Any]:
    """Main-thread body of the read-only ``list_harvest_records`` tool (#820)."""
    from open_garden_planner.ui.operations import records

    canonical = None if target_id is None else records.canonical_id(target_id)
    if canonical is not None:
        records.require_known_log_target(
            ctx, canonical, ctx.project_manager.harvest_logs, "harvest entry"
        )
    return {"target_id": canonical, "records": records.harvest_entries(ctx, canonical)}


@operation(domain="garden", effect="plan_write", gate="write_token")
def add_harvest_record(
    ctx: OpContext,
    *,
    target_id: str,
    quantity: float,
    unit: str,
    date: str | None,
    quality: str,
    notes: str,
    photo_file: str | None,
) -> dict[str, Any]:
    """Main-thread body of the token-gated ``add_harvest_record`` tool (#820).

    The species is derived exactly as the harvest dialog derives it
    (``records.harvest_species_for_target``), and the command makes the harvest's
    pin-less journal note, so one undo removes both. A quantity of zero, which the
    dialog lets a user confirm, is refused here.
    """
    from open_garden_planner.core.harvest_units import agent_unit_key
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.models.harvest_log import HarvestRecord
    from open_garden_planner.ui.operations import records

    item = records.require_record_target(ctx, target_id, "harvest entry")
    amount = records.require_finite_quantity(quantity)
    unit_text = records.require_text(unit, "unit").strip()
    if not unit_text:
        raise OperationRefused(
            "empty_unit", "unit must name what the quantity is counted in, for example 'kg'."
        )
    date_text = _parse_agent_date(date, _today(), "date").isoformat()
    quality_text = records.require_text(quality, "quality")
    notes_text = records.require_text(notes, "notes")
    photo = None if photo_file is None else records.check_photo_file(ctx, photo_file)
    photo_path = None if photo is None else records.store_photo(ctx, photo, "harvest")
    record = HarvestRecord(
        date=date_text, quantity=amount, unit=agent_unit_key(unit_text), quality=quality_text,
        notes=notes_text, photo_path=photo_path,
    )
    return records.add_harvest_record(ctx, str(item.item_id), record)


@operation(domain="garden", effect="plan_write", gate="write_token")
def edit_harvest_record(
    ctx: OpContext,
    *,
    target_id: str,
    record_id: str,
    quantity: float | None,
    unit: str | None,
    date: str | None,
    quality: str | None,
    notes: str | None,
    photo_file: str | None,
    remove_photo: bool,
) -> dict[str, Any]:
    """Main-thread body of the token-gated ``edit_harvest_record`` tool (#820).

    Only the fields given change. The command keeps the harvest's journal note in step
    (its date and its summary text), inside the same undo step.
    """
    import dataclasses

    from open_garden_planner.core.harvest_units import agent_unit_key
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.operations import records

    target = records.canonical_id(target_id)
    existing = records.find_record(
        ctx.project_manager.get_harvest_history(target).records, record_id
    )
    if existing is None:
        raise records.no_harvest_record(target, record_id)
    changes: dict[str, Any] = {}
    if quantity is not None:
        changes["quantity"] = records.require_finite_quantity(quantity)
    if unit is not None:
        unit_text = records.require_text(unit, "unit").strip()
        if not unit_text:
            raise OperationRefused(
                "empty_unit", "unit must name what the quantity is counted in, for example 'kg'."
            )
        changes["unit"] = agent_unit_key(unit_text)
    if date is not None:
        changes["date"] = _edit_date(date, "date")
    if quality is not None:
        changes["quality"] = records.require_text(quality, "quality")
    if notes is not None:
        changes["notes"] = records.require_text(notes, "notes")
    photo = records.plan_photo_change(ctx, photo_file, remove_photo, existing.photo_path, changes)
    if not changes and photo is None:
        raise OperationRefused(
            "nothing_to_change",
            "Pass at least one field to change (quantity, unit, date, quality, notes, "
            "photo_file or remove_photo).",
        )
    changed = dataclasses.replace(existing, **changes)
    if photo is None and changed == existing:
        raise OperationRefused(
            "unchanged", "The entry already has those values; nothing to change."
        )
    if photo is not None:
        changed = dataclasses.replace(
            changed, photo_path=records.store_photo(ctx, photo, "harvest")
        )
    return records.edit_harvest_record(ctx, target, changed)


@operation(domain="garden", effect="plan_write", gate="write_token")
def delete_harvest_record(ctx: OpContext, *, target_id: str, record_id: str) -> dict[str, Any]:
    """Main-thread body of the token-gated ``delete_harvest_record`` tool (#820).

    Also what the dialog's History tab runs after its own confirmation question. The
    command removes the harvest's journal note with it; one undo brings both back."""
    from open_garden_planner.ui.operations import records

    return records.delete_harvest_record(ctx, records.canonical_id(target_id), record_id)


def _record_soil_target(ctx: OpContext, bed_id: str | None) -> str:
    """The soil-test target id in the form the plan stores it: ``"global"`` or the bed's
    lower-case UUID (``soil_target`` refuses an unknown or soil-less object first)."""
    target_id, _name, is_global = soil_target(ctx, bed_id)
    if is_global:
        return target_id
    canonical = str(UUID(target_id))
    # ``record_soil_test`` stores under the id as the agent wrote it, so a test recorded
    # with an upper-case id sits under that spelling: stay reachable (it is unchanged).
    stored = ctx.project_manager.soil_tests
    return target_id if canonical not in stored and target_id in stored else canonical


@operation(domain="garden", effect="read", gate="open")
def list_soil_tests(ctx: OpContext, *, bed_id: str | None) -> dict[str, Any]:
    """Main-thread body of the read-only ``list_soil_tests`` tool (#820)."""
    from open_garden_planner.ui.operations import records

    target_id = _record_soil_target(ctx, bed_id)
    return {
        "bed_id": None if bed_id is None else target_id,
        "is_plan_default": bed_id is None,
        "records": records.soil_entries(ctx, target_id),
    }


@operation(domain="garden", effect="plan_write", gate="write_token")
def edit_soil_test(
    ctx: OpContext,
    *,
    record_id: str,
    bed_id: str | None,
    ph: float | None,
    n_level: int | None,
    p_level: int | None,
    k_level: int | None,
    ca_level: int | None,
    mg_level: int | None,
    s_level: int | None,
    soil_texture: str | None,
    test_date: str | None,
    notes: str | None,
) -> dict[str, Any]:
    """Main-thread body of the token-gated ``edit_soil_test`` tool (#820).

    REPLACES the kit readings, the texture and the notes of one record with the values
    given (a value left out is cleared, as when the test was recorded); the date stays
    unless ``test_date`` is given. The checks are ``record_soil_test``'s own
    (``build_soil_record_for_agent``). A laboratory test is refused: its ppm values are
    edited with ``edit_lab_soil_test`` (#1169), and the one explicit way to turn it into a
    kit test is ``convert_lab_soil_test_to_kit`` (#1190).
    """
    return _replace_with_kit_record(
        ctx, record_id=record_id, bed_id=bed_id, ph=ph, n_level=n_level, p_level=p_level,
        k_level=k_level, ca_level=ca_level, mg_level=mg_level, s_level=s_level,
        soil_texture=soil_texture, test_date=test_date, notes=notes, converting=False,
    )


@operation(domain="garden", effect="plan_write", gate="write_token")
def convert_lab_soil_test_to_kit(
    ctx: OpContext,
    *,
    record_id: str,
    bed_id: str | None,
    ph: float | None,
    n_level: int | None,
    p_level: int | None,
    k_level: int | None,
    ca_level: int | None,
    mg_level: int | None,
    s_level: int | None,
    soil_texture: str | None,
    test_date: str | None,
    notes: str | None,
) -> dict[str, Any]:
    """Main-thread body of the token-gated ``convert_lab_soil_test_to_kit`` tool (#1190).

    The one explicit way to turn a laboratory soil test into a kit test: the record's
    ppm readings are DISCARDED and the record is replaced, in one undo step, by the kit
    readings given (the checks are ``record_soil_test``'s own, so a conversion with no
    reading is refused). The id stays, and so does the date unless ``test_date`` is given.
    A test that is not a laboratory test is refused (``edit_soil_test`` edits a kit test).
    The Soil Test dialog's History editor runs this same body when its Save turns a
    laboratory record into a kit one.
    """
    return _replace_with_kit_record(
        ctx, record_id=record_id, bed_id=bed_id, ph=ph, n_level=n_level, p_level=p_level,
        k_level=k_level, ca_level=ca_level, mg_level=mg_level, s_level=s_level,
        soil_texture=soil_texture, test_date=test_date, notes=notes, converting=True,
    )


def _replace_with_kit_record(
    ctx: OpContext,
    *,
    record_id: str,
    bed_id: str | None,
    ph: float | None,
    n_level: int | None,
    p_level: int | None,
    k_level: int | None,
    ca_level: int | None,
    mg_level: int | None,
    s_level: int | None,
    soil_texture: str | None,
    test_date: str | None,
    notes: str | None,
    converting: bool,
) -> dict[str, Any]:
    """Replace one record with kit readings; ``converting`` is the lab -> kit conversion.

    When ``converting=False`` (``edit_soil_test``), refuses any record whose mode is
    ``"lab"`` or that carries any ``*_ppm`` reading so stored laboratory values are
    never silently dropped, and preserves the existing ``*_ppm`` fields on the
    replacement. When ``converting=True`` (``convert_lab_soil_test_to_kit``), requires
    ``existing.mode == "lab"`` and discards all ``*_ppm`` values.
    """
    import dataclasses

    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.services.agent.domain import (
        SoilTestError,
        build_soil_record_for_agent,
    )
    from open_garden_planner.ui.operations import records

    target_id = _record_soil_target(ctx, bed_id)
    existing = records.find_record(ctx.soil_service.get_history(target_id).records, record_id)
    if existing is None:
        raise records.no_soil_record(target_id, record_id)
    if test_date is not None:
        parsed_date = datetime.date.fromisoformat(_edit_date(test_date, "test_date"))
        if parsed_date > _today():
            raise OperationRefused(
                "date_in_future",
                f"test_date={test_date} is in the future (today is {_today().isoformat()}); "
                "a soil test cannot be recorded in the future.",
            )
        if converting:
            # The conversion is new (#1190): an explicit date must be one the plan can
            # hold. The shared _edit_date parser keeps the other record edits' contract.
            from open_garden_planner.core.sim_clock import MAX_PLAN_DATE, MIN_PLAN_DATE

            if not MIN_PLAN_DATE <= parsed_date <= MAX_PLAN_DATE:
                raise OperationRefused(
                    "date_out_of_range",
                    f"test_date={test_date!r} is outside the plan's supported range "
                    f"{MIN_PLAN_DATE.isoformat()} to {MAX_PLAN_DATE.isoformat()}.",
                )
    # The stored ``mode`` says what the record is (#1190); a record from before the key
    # was given its mode when it was loaded.
    if converting and existing.mode != "lab":
        raise OperationRefused(
            "not_lab_record",
            "This soil test is not a laboratory test (mode 'kit'); edit_soil_test edits "
            "its kit readings. convert_lab_soil_test_to_kit only converts a laboratory test.",
        )
    has_ppm = any(
        getattr(existing, f"{name}_ppm", None) is not None
        for name in ("n", "p", "k", "ca", "mg", "s")
    )
    if not converting and (existing.mode == "lab" or has_ppm):
        raise OperationRefused(
            "lab_record",
            "This soil test was entered from a laboratory report (mode 'lab'). Its ppm "
            "values are edited with edit_lab_soil_test; edit_soil_test only changes kit "
            "readings. To turn it into a kit test, use convert_lab_soil_test_to_kit "
            "(the ppm readings are discarded); to replace it, delete_soil_test it and "
            "record it again.",
        )
    try:
        built = build_soil_record_for_agent(
            ph=ph, n_level=n_level, p_level=p_level, k_level=k_level, ca_level=ca_level,
            mg_level=mg_level, s_level=s_level, soil_texture=soil_texture,
            test_date=test_date, notes=notes, today=_today(),
        )
    except SoilTestError as exc:
        if converting:  # the dialog shows this one translated, by its own code
            raise OperationRefused("invalid_kit_reading", str(exc)) from exc
        raise ValueError(str(exc)) from exc
    if converting:
        replacement = dataclasses.replace(
            built,
            id=existing.id,
            date=built.date if test_date else existing.date,
        )
    else:
        replacement = dataclasses.replace(
            built,
            id=existing.id,
            date=built.date if test_date else existing.date,
            n_ppm=existing.n_ppm,
            p_ppm=existing.p_ppm,
            k_ppm=existing.k_ppm,
            ca_ppm=existing.ca_ppm,
            mg_ppm=existing.mg_ppm,
            s_ppm=existing.s_ppm,
        )
    if replacement.to_dict() == existing.to_dict():
        raise OperationRefused(
            "unchanged", "The soil test already has those values; nothing to change."
        )
    return records.edit_soil_record(
        ctx, target_id, replacement,
        action="convert_lab_soil_test_to_kit" if converting else "edit_soil_test",
    )


@operation(domain="garden", effect="plan_write", gate="write_token")
def edit_lab_soil_test(
    ctx: OpContext,
    *,
    record_id: str,
    bed_id: str | None,
    ppm: dict[str, float],
    ph: float | None,
    soil_texture: str | None,
    date: str | None,
    notes: str | None,
    kit_levels: dict[str, int | None] | None = None,
) -> dict[str, Any]:
    """Main-thread body of the token-gated ``edit_lab_soil_test`` tool (#1169).

    REPLACES the laboratory readings of one record with the ``ppm`` set given (a
    nutrient left out is cleared), and with it the pH, texture and notes; the date
    stays unless ``date`` is given. It is ``edit_soil_test``'s counterpart: that one
    REFUSES a lab record, this one writes the laboratory fields. A Rapitest kit
    record is converted to a laboratory record when a non-empty ``ppm`` is given
    (the dialog's mode switch does this through the same body); with no reading the
    conversion is refused (``empty_ppm``).

    ``kit_levels`` is GUI-only (:data:`core.operations.GUI_ONLY_KWARGS`): the Soil
    Test dialog's History editor passes its kit levels when editing an existing
    laboratory record (so paired levels can be edited) and all ``None`` when
    converting a kit record to laboratory. Left out, a laboratory record's paired
    kit levels are kept, while a kit record converted to laboratory stores no kit
    levels.

    A request that changes nothing is refused (``unchanged``) and no undo step is
    pushed. ONE call is ONE undo step (``EditSoilTestCommand``) plus the same
    refreshes as the dialog.
    """
    import dataclasses

    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.services.agent.domain import (
        LabSoilTestError,
        build_lab_soil_record_for_agent,
    )
    from open_garden_planner.ui.operations import records

    level_fields = ("n_level", "p_level", "k_level", "ca_level", "mg_level", "s_level")
    target_id = _record_soil_target(ctx, bed_id)
    existing = records.find_record(ctx.soil_service.get_history(target_id).records, record_id)
    if existing is None:
        raise records.no_soil_record(target_id, record_id)
    if kit_levels is None:
        if existing.mode == "lab":
            chosen_levels: dict[str, int | None] = {
                name: getattr(existing, name) for name in level_fields
            }
        else:
            chosen_levels = dict.fromkeys(level_fields)
    else:
        unknown = sorted(set(kit_levels) - set(level_fields))
        if unknown:
            raise OperationRefused(
                "unknown_level_key",
                f"kit_levels has the unknown key {unknown[0]!r}. Use only "
                f"{', '.join(level_fields)}.",
            )
        chosen_levels = {name: kit_levels.get(name) for name in level_fields}
    if date is not None and (not isinstance(date, str) or not date.strip()):
        raise OperationRefused(
            "empty_date",
            "date is empty. Pass a date as YYYY-MM-DD, or leave date out to keep "
            "the record's date.",
        )
    try:
        built = build_lab_soil_record_for_agent(
            ppm=ppm,
            date=date,
            ph=ph,
            n_level=chosen_levels["n_level"],
            p_level=chosen_levels["p_level"],
            k_level=chosen_levels["k_level"],
            ca_level=chosen_levels["ca_level"],
            mg_level=chosen_levels["mg_level"],
            s_level=chosen_levels["s_level"],
            soil_texture=soil_texture,
            notes=notes,
        )
    except LabSoilTestError as exc:
        raise OperationRefused(exc.code, str(exc)) from exc
    replacement = dataclasses.replace(
        built,
        id=existing.id,
        date=built.date if date else existing.date,
    )
    if replacement.to_dict() == existing.to_dict():
        raise OperationRefused(
            "unchanged", "The laboratory soil test already has those values; nothing to change."
        )
    return records.edit_soil_record(
        ctx, target_id, replacement, action="edit_lab_soil_test"
    )


@operation(domain="garden", effect="plan_write", gate="write_token")
def delete_soil_test(ctx: OpContext, *, record_id: str, bed_id: str | None) -> dict[str, Any]:
    """Main-thread body of the token-gated ``delete_soil_test`` tool (#820).

    Also what the Soil Test dialog's History tab runs after its own confirmation."""
    from open_garden_planner.ui.operations import records

    return records.delete_soil_record(ctx, _record_soil_target(ctx, bed_id), record_id)


@operation(domain="garden", effect="read", gate="open")
def list_journal_notes(ctx: OpContext) -> dict[str, Any]:
    """Main-thread body of the read-only ``list_journal_notes`` tool (#820).

    A pin's position is read from the LIVE pin: the note's own ``scene_x``/``scene_y`` are
    copied from the pin only when the plan is saved."""
    from open_garden_planner.ui.operations import records

    return {"notes": records.journal_entries(ctx)}


@operation(domain="garden", effect="plan_write", gate="write_token")
def add_journal_note(
    ctx: OpContext,
    *,
    x: float,
    y: float,
    text: str,
    date: str | None,
    photo_file: str | None,
) -> dict[str, Any]:
    """Main-thread body of the token-gated ``add_journal_note`` tool (#820).

    One ``AddJournalNoteCommand`` creates the pin on the active layer and stores the note.
    Everything is checked before the photo is copied and the command built."""
    from PyQt6.QtCore import QPointF

    from open_garden_planner.core.agent import edits
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.models.journal_note import JournalNote
    from open_garden_planner.ui.operations import records
    from open_garden_planner.ui.operations.resolve import creation_target_layer

    canvas = ctx.scene.canvas_rect
    px, py = edits.validate_scene_point(
        x, y, canvas_width_cm=canvas.width(), canvas_height_cm=canvas.height()
    )
    if not canvas.contains(QPointF(px, py)):
        raise OperationRefused(
            "outside_canvas",
            f"({px:g}, {py:g}) is outside the canvas, which spans x 0 to "
            f"{canvas.width():g} and y 0 to {canvas.height():g} cm (y grows to the north). "
            "Pass a point on the plan.",
        )
    body = records.require_text(text, "text").rstrip()
    if not body.strip():
        raise OperationRefused("empty_text", "text must say what the note is about.")
    date_text = _parse_agent_date(date, _today(), "date").isoformat()
    try:
        creation_target_layer(ctx)  # a locked active layer refuses before the photo is copied
    except ValueError as exc:
        raise OperationRefused("locked_layer", str(exc)) from exc
    photo = None if photo_file is None else records.check_photo_file(ctx, photo_file)
    photo_path = None if photo is None else records.store_photo(ctx, photo, "journal")
    note = JournalNote(
        date=date_text, text=body, photo_path=photo_path, scene_x=px, scene_y=py
    )
    return records.add_journal_note(ctx, note)


@operation(domain="garden", effect="plan_write", gate="write_token")
def edit_journal_note(
    ctx: OpContext,
    *,
    note_id: str,
    text: str | None,
    date: str | None,
    photo_file: str | None,
    remove_photo: bool,
) -> dict[str, Any]:
    """Main-thread body of the token-gated ``edit_journal_note`` tool (#820).

    Only the fields given change; the note keeps its id, tags and place. A call that
    changes nothing is refused."""
    import dataclasses

    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.operations import records

    existing = ctx.project_manager.get_journal_note(records.require_text(note_id, "note_id"))
    if existing is None:
        raise records.no_journal_note(note_id)
    changes: dict[str, Any] = {}
    if text is not None:
        body = records.require_text(text, "text").rstrip()
        if not body.strip():
            raise OperationRefused("empty_text", "text must say what the note is about.")
        changes["text"] = body
    if date is not None:
        changes["date"] = _edit_date(date, "date")
    photo = records.plan_photo_change(ctx, photo_file, remove_photo, existing.photo_path, changes)
    if not changes and photo is None:
        raise OperationRefused(
            "nothing_to_change",
            "Pass at least one field to change (text, date, photo_file or remove_photo).",
        )
    changed = dataclasses.replace(existing, **changes)
    if photo is None and changed == existing:
        raise OperationRefused("unchanged", "The note already has those values; nothing to change.")
    if photo is not None:
        changed = dataclasses.replace(
            changed, photo_path=records.store_photo(ctx, photo, "journal")
        )
    return records.edit_journal_note(ctx, changed)


@operation(domain="garden", effect="plan_write", gate="write_token")
def delete_journal_note(ctx: OpContext, *, note_id: str) -> dict[str, Any]:
    """Main-thread body of the token-gated ``delete_journal_note`` tool (#820).

    One ``DeleteJournalNoteCommand`` removes the note and its pin. The main window's
    delete runs it after its own confirmation question."""
    from open_garden_planner.ui.operations import records

    return records.delete_journal_pin_note(ctx, records.require_text(note_id, "note_id"))


# --------------------------------------------------------------------------- plant grid


#: The refusal codes of ``create_plant_grid`` (and of ``prepare_plant_grid``, which the
#: Plant Grid tool runs before it asks its group question); the tool maps each to a text.
PLANT_GRID_CODES = frozenset({
    "unknown_species", "invalid_species", "invalid_count", "invalid_size", "invalid_value",
    "invalid_diameter", "outside_plan", "locked_layer", "group_needs_two",
})


def grid_plant_diameter(species: dict[str, Any]) -> tuple[float, bool]:
    """The footprint a grid gives each plant of ``species`` until the user sets one: the
    species' drop diameter in the grid's limits (100 cm when it has none), and whether
    that is not the species' own value (then it is passed on as a drawn footprint)."""
    import math

    from open_garden_planner.core.plant_grid import MAX_PLANT_DIAMETER_CM, MIN_SPAN_CM
    from open_garden_planner.core.plant_sizing import species_drop_diameter_cm
    from open_garden_planner.ui.plant_creation import species_object_type

    diameter = species_drop_diameter_cm(species, species_object_type(species).name)
    used = (max(MIN_SPAN_CM, min(MAX_PLANT_DIAMETER_CM, diameter))
            if math.isfinite(diameter) else 100.0)
    return used, used != diameter


def _grid_species(ctx: OpContext, species: Any, species_record_: Any) -> dict[str, Any]:
    """The grid's species record: ``species``, a catalogue key, common name or alias (the
    agent's way, merged with the planting calendar), or ``species_record_``, the record the
    GUI's search dialog chose (online ones too), used as it is. Exactly one is given."""
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.services.bundled_species_db import merge_calendar_data
    from open_garden_planner.ui.operations.libraries import species_record

    if (species is None) == (species_record_ is None):
        raise OperationRefused(
            "invalid_species", "Pass the species as a catalogue key or name (species).")
    if species_record_ is not None:
        if not isinstance(species_record_, dict) or not (
                str(species_record_.get("scientific_name") or "").strip()
                or str(species_record_.get("common_name") or "").strip()):
            raise OperationRefused(
                "invalid_species", "species_record must have a scientific or common name.")
        return dict(species_record_)
    record = species_record(ctx, species) if isinstance(species, str) else None
    if record is None:
        raise OperationRefused(
            "unknown_species",
            f"No species {species!r} in the plant catalogue (the bundled species and the "
            "user's custom plants). Search it with search_plant_catalog and pass its "
            "species_key or common name.",
        )
    return merge_calendar_data(record.to_dict())


def _grid_number(value: Any, name: str, low: float, high: float, code: str) -> float:
    import math

    from open_garden_planner.core.operations import OperationRefused

    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(float(value)) or not low <= float(value) <= high):
        raise OperationRefused(code, f"{name} must be a number from {low:g} to {high:g}.")
    return float(value)


def prepare_plant_grid(
    ctx: OpContext,
    *,
    species: str | None = None,
    species_record: dict[str, Any] | None = None,
    x: Any,
    y: Any,
    rows: Any,
    columns: Any,
    width_cm: Any,
    height_cm: Any,
    rotation_deg: Any = 0.0,
    diameter_cm: Any = None,
    group: Any = False,
) -> dict[str, Any]:
    """Check a grid request and work out its plants; change nothing.

    The first half of ``create_plant_grid``, and what the Plant Grid tool runs before it
    asks whether to group the plants, so a refusal comes before that question. Returns the
    species record, the plant centres (scene frame) and the footprint to pass on."""
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QTransform

    from open_garden_planner.config.settings import AppSettings
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.core.plant_grid import (
        MAX_PLANT_DIAMETER_CM,
        MAX_SPAN_CM,
        MIN_SPAN_CM,
        cell_centers,
    )

    record = _grid_species(ctx, species, species_record)
    counts = []
    for name, value in (("rows", rows), ("columns", columns)):
        if (isinstance(value, bool) or not isinstance(value, int)
                or not 1 <= value <= AppSettings.PLANT_GRID_MAX_SIDE):
            raise OperationRefused(
                "invalid_count",
                f"{name} must be a whole number from 1 to {AppSettings.PLANT_GRID_MAX_SIDE}.")
        counts.append(value)
    width = _grid_number(width_cm, "width_cm", MIN_SPAN_CM, MAX_SPAN_CM, "invalid_size")
    height = _grid_number(height_cm, "height_cm", MIN_SPAN_CM, MAX_SPAN_CM, "invalid_size")
    cx = _grid_number(x, "x", -MAX_SPAN_CM, 2 * MAX_SPAN_CM, "invalid_value")
    cy = _grid_number(y, "y", -MAX_SPAN_CM, 2 * MAX_SPAN_CM, "invalid_value")
    # Any finite turn: the tool's rotate handle adds up turns without wrapping them.
    angle = _grid_number(rotation_deg, "rotation_deg", -1e6, 1e6, "invalid_value")
    if diameter_cm is None:
        diameter, explicit = grid_plant_diameter(record)
    else:
        diameter = _grid_number(diameter_cm, "diameter_cm", MIN_SPAN_CM, MAX_PLANT_DIAMETER_CM,
                                "invalid_diameter")
        explicit = True
    if not isinstance(group, bool):
        raise OperationRefused("invalid_value", "group must be true or false.")
    if group and counts[0] * counts[1] < 2:
        raise OperationRefused(
            "group_needs_two", "A group needs at least two plants; pass group=false.")
    # The tool's own frame (``PlantGridTool._transform``): the grid's centre, turned
    # counter-clockwise by the angle in the scene's Y-up frame.
    transform = QTransform().translate(cx, cy).rotate(angle)
    positions = [
        transform.map(QPointF(px, py))
        for px, py in cell_centers(counts[0], counts[1], width, height)
    ]
    from open_garden_planner.core.permaculture_commands import placement_layer

    # The layer ``build_plant`` puts the plants on (the species' food-forest layer or the
    # active one): a locked one is refused here, before the tool's group question.
    layer = placement_layer(ctx.scene, record, bool(ctx.view.auto_assign_permaculture_layers))
    if layer is not None and layer.locked:
        raise OperationRefused(
            "locked_layer",
            f"The plants would land on the locked layer {layer.name!r}; unlock it with "
            "set_layer_property(layer_id, locked=False) or make another layer active.",
        )
    canvas = ctx.scene.canvas_rect
    outside = [point for point in positions if not canvas.contains(point)]
    if outside:
        raise OperationRefused(
            "outside_plan",
            f"{len(outside)} of the {len(positions)} plant centres lie outside the plan "
            f"(0..{canvas.width():g} cm east, 0..{canvas.height():g} cm north). Move or "
            "shrink the grid.",
        )
    return {
        "species": record,
        "positions": positions,
        "diameter_cm": diameter if explicit else None,
        "group": group,
    }


@operation(domain="garden", effect="plan_write", gate="write_token", timeout_s=30.0)
def create_plant_grid(
    ctx: OpContext,
    *,
    species: str | None = None,
    species_record: dict[str, Any] | None = None,
    x: float,
    y: float,
    rows: int,
    columns: int,
    width_cm: float,
    height_cm: float,
    rotation_deg: float = 0.0,
    diameter_cm: float | None = None,
    group: bool = False,
) -> dict[str, Any]:
    """Plant a grid of one species: ONE undo step (the Plant Grid tool's commit, #1005).

    ``rows`` x ``columns`` plants at the centres of the cells of a ``width_cm`` x
    ``height_cm`` rectangle centred on (``x``, ``y``) and turned ``rotation_deg``
    counter-clockwise (``core/plant_grid.py`` owns the cells). ``species`` is a catalogue
    key or name (the tool's only way); the Plant Grid tool passes the record its search
    dialog chose as ``species_record`` instead (an online one too). One
    ``CreateItemsCommand``, whose bed-membership reconcile links each plant to the bed it
    stands in (``CanvasScene.decide_plant_link``); with ``group`` a ``GroupCommand`` joins
    them in the same step (a ``CompoundCommand``).

    ``species_record`` is GUI-only: ``core.operations.GUI_ONLY_KWARGS`` lists it and gate G4
    fails a tool that passes one.
    """
    from open_garden_planner.core.commands import (
        CompoundCommand,
        CreateItemsCommand,
        GroupCommand,
    )
    from open_garden_planner.models.plant_data import species_key
    from open_garden_planner.ui.plant_creation import build_species_plant

    plan = prepare_plant_grid(
        ctx, species=species, species_record=species_record, x=x, y=y, rows=rows,
        columns=columns, width_cm=width_cm,
        height_cm=height_cm, rotation_deg=rotation_deg, diameter_cm=diameter_cm, group=group,
    )
    # the view asks the plan, as a single drop does (False for a bare view)
    auto_assign = bool(ctx.view.auto_assign_permaculture_layers)
    items: list[Any] = [
        build_species_plant(ctx.scene, position, plan["species"],
                            diameter_cm=plan["diameter_cm"], auto_assign=auto_assign)
        for position in plan["positions"]
    ]
    create = CreateItemsCommand(
        ctx.scene,
        items,
        QCoreApplication.translate("PlantGridTool", "plants"),
        english_item_type="plants",
    )
    command = CompoundCommand([create, GroupCommand(ctx.scene, items)]) if group else create
    ctx.command_manager.execute(command)
    parent = items[0].parentItem() if group else None
    record = plan["species"]
    return {
        "action": "create_plant_grid",
        "undo_description": command.english_description,
        "item_ids": [str(item.item_id) for item in items],
        "group_id": str(parent.item_id) if parent is not None else None,
        "species_key": species_key(record) or None,
        "species_name": str(record.get("common_name") or record.get("scientific_name") or ""),
        "parent_bed_ids": [
            str(item.parent_bed_id) if item.parent_bed_id is not None else None
            for item in items
        ],
    }
