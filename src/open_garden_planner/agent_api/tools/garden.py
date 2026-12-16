"""Agent API tools: garden knowledge and records (US-D2.3, US-D3.1 to US-D3.4).

Companions and planting sets, succession, the task calendar and manual tasks, soil
status and soil tests, and a plant's species and parent bed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

import anyio
from pydantic import StrictFloat, StrictInt

from open_garden_planner.agent_api.registry import doc_values
from open_garden_planner.core.agent.records_schema import (
    HarvestListView,
    JournalNoteListView,
    PestLogListView,
    RecordWriteResult,
    SoilTestListView,
)
from open_garden_planner.core.agent.schema import (
    AmendmentPlanView,
    CompanionSuggestion,
    CompatibleSet,
    EditWriteResult,
    ManualTaskResult,
    PlacementCheck,
    PlantGridResult,
    PlantRecipeResult,
    SoilMismatchBedsView,
    SoilStatusListView,
    SuccessionGap,
    SuccessionPlanView,
    SuccessionSuggestion,
    TaskCalendarView,
    TaskListView,
    WriteResult,
)
from open_garden_planner.services.agent.paths import read_path_rule

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the garden tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="garden")
    async def list_plant_archetypes() -> dict[str, Any]:
        """List what a custom 3D plant recipe may contain (read-only).

        Returns the plant archetypes (canopy tree, mound bush, conifer, palm, ...),
        the valid palette / blossom / bark / crown-shape / leaf-shape keys, and the
        field schema with min, max and default for every numeric recipe field
        (crown, branching including multi-stem and fork settings, leaf), plus worked
        examples (a V-forked leaning tree; a bush-form citrus). Use it to write a valid
        ``recipe`` for set_plant_recipe after studying a photo or botanical description.
        """
        return await anyio.to_thread.run_sync(lambda: providers.call("list_plant_archetypes"))

    @r.tool(effect="read", gate="open", toolset="garden")
    async def suggest_companions(
        species_key: str,
        exclude_antagonists_of: list[str] | None = None,
    ) -> list[CompanionSuggestion]:
        """Suggest companion plants for a species, ranked by benefit (US-D3.1).

        Returns a ranked list of beneficial companions with reasons and
        source attribution. Antagonists of the excluded species are filtered
        out. Read-only; no token required.

        Each suggestion carries `species_key` (a stable machine key) and
        `name` (a DISPLAY STRING in the user's current UI language). Branch on
        `species_key`, never on `name`.

        Args:
            species_key: The species to find companions for (common name,
                scientific name, or alias).
            exclude_antagonists_of: Optional list of species keys whose
                antagonists should be excluded (e.g. plants already in the bed).
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call(
                "suggest_companions",
                species_key=species_key,
                exclude_antagonists_of=exclude_antagonists_of,
            )
        )
        return [CompanionSuggestion(**item) for item in result]

    @r.tool(effect="read", gate="open", toolset="garden")
    async def find_compatible_sets(
        candidates: list[str],
        size: int = 3,
        must_include: list[str] | None = None,
    ) -> list[CompatibleSet]:
        """Find mutually compatible sets of plants among candidates (US-D3.1).

        Uses Bron–Kerbosch over the beneficial companion graph, with
        antagonist edges as hard exclusions. Each set is a maximal clique of
        mutually beneficial, non-antagonistic species. Read-only; no token
        required.

        Args:
            candidates: Species keys to consider. Capped at 60 PLUS anything in
                must_include, which is never dropped by the cap.
            size: Minimum set size, 2–5. This is a FLOOR, not an exact target:
                a request for 4 or 5 legitimately returns nothing when the graph
                has no clique that large.
            must_include: Species keys that must be in every returned set
                (e.g. plants already in the bed). NOTE: requiring a whole bed's
                plants makes the result empty for most real beds — use
                find_sets_for_bed, which ranks by bed coverage instead.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call(
                "find_compatible_sets", candidates=candidates, size=size, must_include=must_include
            )
        )
        return [CompatibleSet(**item) for item in result]

    @r.tool(effect="read", gate="open", toolset="garden")
    async def find_sets_for_bed(bed_plants: list[str], size: int = 3) -> dict[str, Any]:
        """Compatible planting sets for the plants ALREADY in a bed, ranked.

        This is the tool to reach for when the question is "what should I plant
        in this bed?" rather than "which plants go together?". It is NOT
        find_compatible_sets with must_include=bed_plants: maximal-clique search
        only emits maximal sets, so requiring every bed plant to appear in every
        set returns nothing for most real beds (measured: 91% of two-plant beds,
        100% of three-plant beds) — which is exactly the situation the caller is
        trying to resolve.

        Builds a palette from the given plants plus their beneficial companions,
        finds the mutually compatible sets, and ranks them by how many of
        ``bed_plants`` each one already satisfies.

        A bed-internal antagonism is reported in ``conflicts`` and is the only
        thing that blocks keeping everything. ``uncovered`` lists plants in no
        returned set and makes NO claim about why — a plant absent because no
        third mutual partner exists is not a clash.

        Args:
            bed_plants: Species keys of the plants currently in the bed.
            size: Preferred set size, 2–5. The search steps DOWN from this
                rather than returning nothing when no set of exactly this size
                exists; ``searched_size`` reports what was actually used.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("find_sets_for_bed", bed_plants=bed_plants, size=size)
        )
        return {
            "sets": result["sets"],
            "conflicts": result["conflicts"],
            "uncovered": result["uncovered"],
            "bed_plants": result["bed_plants"],
            "searched_size": result["searched_size"],
        }

    @r.tool(effect="read", gate="open", toolset="garden")
    async def check_placement(
        species_key: str,
        bed_id: str,
        bed_plants: list[str] | None = None,
    ) -> PlacementCheck:
        """Check a species against the plants already in a bed (US-D3.1).

        Reports which of the bed's plants are antagonistic or beneficial to the
        species, read from the same companion database the GUI's Companion panel
        uses. Read-only; no token required.

        NOT CHECKED HERE: spacing and soil. Both come back as null on purpose —
        the full diagnostics are available via get_diagnostics, and reporting a
        fabricated True would be worse than reporting nothing.

        Args:
            species_key: The species to check.
            bed_id: The bed to check against. It is RESOLVED, so an id that
                names no bed reports overall='unknown_bed' rather than looking
                like an empty bed.
            bed_plants: Optional override for the bed's contents. Omit it to
                read the bed's real plants from the plan; pass it only to ask
                about a hypothetical arrangement.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call(
                "check_placement", species_key=species_key, bed_id=bed_id, bed_plants=bed_plants
            )
        )
        return PlacementCheck(**result)

    @r.tool(effect="read", gate="open", toolset="garden")
    async def get_succession_plan(
        bed_id: str,
        year: int | None = None,
        today: str | None = None,
    ) -> SuccessionPlanView:
        """A bed's succession plan: what is in it, and what is next (US-D3.2).

        Succession is several sequential crops in ONE bed within a season. This
        returns the bed's slots sorted by date, which slot is running on
        ``today``, which comes next, and the season segments so you can reason
        in seasons rather than raw dates.

        The four season segments are 'early_spring', 'late_spring', 'summer' and
        'fall'. They are frost-relative (computed from the plan's geo-location)
        when the plan HAS one; otherwise they fall back to approximate
        calendar-month boundaries and the response says so twice — check
        ``coverage`` and ``segments_are_fallback`` before treating a segment date
        as authoritative.

        A bed with no plan reports ``has_plan: false``. That is different from an
        empty plan, which reports ``has_plan: true`` with no entries. Read-only;
        no token required.

        Args:
            bed_id: The bed's stable UUID. It must be a soil-capable bed
                (GARDEN_BED, RAISED_BED, CONTAINER, CONTAINER_ROUND or
                WALL_PLANTER) — a TRELLIS is refused, because it holds no soil.
            year: Plan year. Defaults to the stored plan's year, else the
                current year.
            today: ISO 'YYYY-MM-DD' reference date for current_entry/next_entry.
                Defaults to the real today; pass it explicitly to make a
                reasoning step reproducible, and the response echoes it back as
                ``reference_date``.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("get_succession_plan", bed_id=bed_id, year=year, today=today)
        )
        return SuccessionPlanView(**result)

    @r.tool(effect="read", gate="open", toolset="garden")
    async def find_succession_gaps(
        bed_id: str,
        year: int | None = None,
        today: str | None = None,
    ) -> list[SuccessionGap]:
        """When is this bed free? The uncovered ranges of its growing season.

        This is the question you actually want answered ("what can I put in bed 3
        after the garlic comes out in July?"), so it is a tool rather than
        something every client computes differently. Each range carries its
        season label and an inclusive day count, and the ranges are returned in
        season order.

        A slot whose dates are unparseable covers NOTHING, so a malformed entry
        shows up as a gap rather than silently reading as a full bed.

        Feed a range straight into suggest_succession's ``gap_start``/``gap_end``.
        Read-only; no token required.

        Args:
            bed_id: The bed's stable UUID (soil-capable types only).
            year: Plan year; defaults to the stored plan's year.
            today: ISO 'YYYY-MM-DD' reference date, used only to default the plan
                year when ``year`` is omitted. The gaps are a property of the
                plan and the season segments, not of this date, so each gap
                carries no timestamp of its own.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("find_succession_gaps", bed_id=bed_id, year=year, today=today)
        )
        return [SuccessionGap(**item) for item in result]

    @r.tool(effect="read", gate="open", toolset="garden")
    async def suggest_succession(
        bed_id: str,
        gap_start: str,
        gap_end: str,
        candidates: list[str] | None = None,
    ) -> list[SuccessionSuggestion]:
        """Rank crops for one succession gap in this bed.

        Filters candidates two ways, in order: a crop whose botanical family
        the bed already used EARLIER IN THIS PLAN, or whose family is inside the
        3-year crop-rotation cooldown, is excluded; and what survives is ranked by
        whether its days-to-maturity fits the gap. A crop antagonistic to a
        neighbour overlapping the window is excluded too, but see the limit
        noted below before reading anything into that.

        ``candidates`` is a list of species names/keys to consider — leave it out
        and nothing is suggested (an unrestricted search over 118 species would
        be noise). Read the bundled species via the garden://species resource or
        get_object payloads to build the list.

        HONEST LIMITS, so you do not over-read the result:

        * ``fits_window: false`` means the crop is too slow for the gap OR its
          maturity is unknown. It does NOT mean the crop was rejected — check
          ``days_to_maturity`` to tell those apart. An unknown maturity is never
          reported as a fit.
        * An empty list means every candidate was excluded, which is a real
          answer: widen ``candidates`` or shorten the gap.
        * A gap is uncovered BY CONSTRUCTION, so nothing in this bed's own plan
          overlaps it and there is normally no concurrent neighbour to exclude.
          The antagonism filter only bites when a slot from OUTSIDE this plan
          overlaps the window; when none does it excludes nothing, and the
          absence of a rejection is not evidence that a candidate is
          antagonist-free.
        * ``family`` empty means no rotation claim could be made for that crop,
          not that it is rotation-safe.

        The ``reasons`` strings are English and NOT localised (MCP output is an
        English API contract, ADR-033) — they are for a human reading the
        result and must not be parsed. Branch on ``species_key``, ``family``,
        ``days_to_maturity`` and ``fits_window``.

        Read-only; no token required.

        Args:
            bed_id: The bed's stable UUID (soil-capable types only). Supplies
                the plan the exclusions are computed against.
            gap_start: ISO 'YYYY-MM-DD' start of the window to fill — usually a
                range straight from find_succession_gaps.
            gap_end: ISO 'YYYY-MM-DD' end of the window.
            candidates: Species names or keys to consider. Omit for none.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call(
                "suggest_succession",
                bed_id=bed_id, gap_start=gap_start, gap_end=gap_end, candidates=candidates
            )
        )
        return [SuccessionSuggestion(**item) for item in result]

    @r.tool(effect="read", gate="open", toolset="garden")
    async def get_tasks(
        from_date: str | None = None,
        to_date: str | None = None,
        source: str | None = None,
        bed_id: str | None = None,
        species_key: str | None = None,
        include_dismissed: bool = False,
        today: str | None = None,
    ) -> TaskListView:
        """The garden's task calendar for a date window (US-D3.3).

        This is the whole task engine - seven generators over the live plan -
        reachable for the first time. It answers "what should I do this week?".

        Defaults to today +/- 30 days. Pass `today` to make the answer
        reproducible: the same inputs always return the same tasks, and an
        omitted `today` means the real current date.

        The default mirrors the GUI's actionable reminders. An explicit date
        window generates the complete schedule for its calendar years before
        filtering, including past/future tasks with null urgency. Propagation
        uses the GUI's calculator, seed-packet data and stored overrides.

        Each task carries the generator's own fields PLUS two the engine does not
        store: `urgency`, computed at render time from the dates and the
        reference date ('today', 'overdue', 'this_week', 'upcoming', or null when
        not actionable), and `status`, read from the same store the Tasks tab
        uses ('open', 'done', 'snoozed', 'dismissed' or 'archived').

        TWO KINDS OF FIELD, and the difference matters:

        * `task_id`, `task_type` and `source` are stable English machine keys and
          part of this API's contract. Branch on these.
        * `title` and `notes` are DISPLAY STRINGS in the user's current UI
          language, because the generators build them through Qt's translation
          layer. They are NOT part of the English contract. Never parse them,
          and never match on them — under a German UI they are German.

        `coverage` says what the answer is built on:

        * 'full' - the plan has a location, so frost dates exist and the
          calendar and propagation tasks were generated.
        * 'no_frost_dates' - the plan has NO geo-location, so there are no
          frost dates and NO calendar or propagation tasks exist. Every other
          task kind (manual, succession, soil, frost) is still returned. This is
          NOT 'there is nothing to do' — the engine could not compute the
          planting calendar. Say so rather than reporting an empty week.

        Generated tasks cannot be edited or deleted: they are derived state
        rebuilt on every call. Use add_manual_task for new work, and tell the
        user to dismiss or complete a task in the Tasks tab — a status change is
        not an undoable agent write, so it is deliberately not exposed here.

        Read-only; no token required.

        Args:
            from_date: ISO window start. Defaults to `today` minus 30 days.
            to_date: ISO window end. Defaults to `today` plus 30 days.
            source: Keep only this source: 'calendar', 'propagation',
                'succession', 'soil', 'frost' or
                'manual'. Both soil generators use 'soil'; distinguish them
                by task_type ('soil_amendment' or 'soil_mismatch'). An unknown
                value is refused, not ignored.
            bed_id: Keep only tasks linked to this bed.
            species_key: Keep only tasks for this canonical species key.
            include_dismissed: Show dismissed tasks, each with its status.
            today: ISO reference date for urgency and status. Defaults to the
                real current date.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call(
                "get_tasks",
                from_date=from_date,
                to_date=to_date,
                source=source,
                bed_id=bed_id,
                species_key=species_key,
                include_dismissed=include_dismissed,
                today=today,
            )
        )
        return TaskListView(**result)

    @r.tool(effect="read", gate="open", toolset="garden")
    async def get_task_calendar(year: int | None = None, today: str | None = None) -> TaskCalendarView:
        """Month-by-month overview of the task load (US-D3.3).

        Use this first when you want to see how busy the year is before pulling
        the individual tasks — `get_tasks` for the detail, this for the shape.

        A task is counted in EVERY month its window touches, so a three-week
        task spanning a month boundary appears in both. `total` therefore counts
        task-months, not distinct tasks.

        Generates the COMPLETE requested calendar year rather than only today's
        actionable reminders. A cross-year window is clipped to this year;
        urgency still uses `today`, not an invented date in the requested year.

        `actionable` counts the tasks whose urgency is not null — the ones worth
        reading. A task with no urgency is not urgent and is not in that count,
        but it is still in `total` and in `by_urgency` under 'none'.

        `coverage` carries the same meaning as in `get_tasks`: 'no_frost_dates'
        means the plan has no location, so no calendar or propagation tasks could
        be generated. It never means the year is empty.

        As in `get_tasks`, `by_source` and `by_urgency` keys are stable English
        machine keys.

        Read-only; no token required.

        Args:
            year: Four-digit year. Defaults to the reference date's year.
            today: ISO reference date. Defaults to the real current date.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("get_task_calendar", year=year, today=today)
        )
        return TaskCalendarView(**result)

    @r.tool(effect="read", gate="open", toolset="garden")
    async def get_soil_status(bed_id: str | None = None, today: str | None = None) -> SoilStatusListView:
        """One bed's soil readings and what they mean (US-D3.4).

        Answers the question `get_diagnostics` cannot: it tells you a plant
        disagrees with its soil, and this tells you the actual pH and NPK, how
        healthy each is, and when the soil was last tested.

        `record_source` says WHICH record answered, and you must relay it:

        * 'bed' - the bed's own most recent test.
        * 'global' - the PLAN-WIDE default's most recent test, because this bed
          has none of its own. These readings are a plan-wide assumption, not a
          measurement of this bed.
        * 'none' - neither exists; `coverage` is 'no_soil_test'.

        `coverage: 'no_soil_test'` means UNTESTED, never 'the soil is fine'. There
        is no such thing as a passing grade for a missing test.

        `beds` holds one result for the requested bed. Omit `bed_id` to get
        every soil-capable bed in the plan, sorted by UUID. Each result carries
        its own `record_source` and `coverage`; no beds means an empty list.

        `levels` is keyed by the stable nutrient key 'n', 'p', 'k', 'ca', 'mg',
        's'. Each carries the recorded kit level and its derived `health_level`
        ('unknown', 'good', 'fair', 'poor'). A null level means not tested, and
        its health_level is 'unknown' for N/P/K — a gap in the data, not a poor
        reading. Ca/Mg/S carry null health_level because the engine defines no
        rating for those secondaries, even when a kit level was recorded.

        `overall_health_level` is the WORST non-unknown level across pH and the
        N/P/K, and 'unknown' only when all four inputs are unknown. It does not
        rate Ca/Mg/S.

        `is_test_overdue` is the app's own seasonal staleness check. When it is
        true, say the reading is old rather than recommending against it.

        Read-only; no token required.

        Args:
            bed_id: Soil-capable bed UUID, or omit for every bed.
            today: ISO reference date for the overdue check. Defaults to the
                real current date.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("get_soil_status", bed_id=bed_id, today=today)
        )
        return SoilStatusListView(**result)

    @r.tool(effect="read", gate="open", toolset="garden")
    async def recommend_amendments(bed_id: str, today: str | None = None) -> AmendmentPlanView:
        """What to add to this bed's soil, and how much (US-D3.4).

        The engine the GUI's own recommendation dialog uses, returned in full:
        for each amendment, its stable id, the amount in grams for THIS bed, the
        nutrient or property it acts on, and the reading it moves.

        TWO KINDS OF FIELD:

        * `amendment_id`, `target_kind` and `fixes` are stable English machine
          keys. Branch on these.
        * `display_name` is a DISPLAY STRING in the user's current UI language.
          It is NOT part of this API's contract — never match on it.

        `quantity_g` is already scaled to the bed's area, so do not scale it
        again. A recommendation of 0 g means the engine considered the substance
        and decided none is needed; it is not a rounding artefact.

        `coverage: 'no_soil_test'` with an empty list means the bed is UNTESTED,
        not that it needs nothing.

        An empty `recommendations` list with `coverage: 'ok'` means the engine
        recommends no amendment from the readings it can assess. It does not
        prove healthy soil: existing lab ppm readings are not converted to kit
        levels. Check get_soil_status and report unknown readings honestly.

        Read-only; no token required.

        Args:
            bed_id: Soil-capable bed UUID.
            today: ISO reference date. Defaults to the real current date.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("recommend_amendments", bed_id=bed_id, today=today)
        )
        return AmendmentPlanView(**result)

    @r.tool(effect="read", gate="open", toolset="garden")
    async def get_soil_mismatches(bed_id: str | None = None, today: str | None = None) -> SoilMismatchBedsView:
        """Which plants in a bed disagree with its soil, and on what (US-D3.4).

        `get_diagnostics` already reports a soil-mismatch FLAG per bed; this
        returns the individual conflicting plants and the numbers behind those flags. The two agree by
        construction — if they ever disagree, that is a bug worth reporting.

        `reason_codes` are stable English machine keys, and they are what you
        should reason with:

            'ph_low' / 'ph_high'      the soil's pH is outside the plant's range
            'n_high_demand'           the plant is a heavy N feeder and N is low
            'p_high_demand'           the plant is a heavy P feeder and P is low
            'k_high_demand'           the plant is a heavy K feeder and K is low

        `reasons` holds the matching sentences, DISPLAY STRINGS in the user's
        current UI language, paired positionally with `reason_codes`. Never parse
        them — the numbers in them are formatted for a human.

        Note the asymmetry the codes make explicit: a pH mismatch is reported for
        ANY plant whose range the soil falls outside, whereas a nutrient
        mismatch needs BOTH a heavy feeder AND a low reading. A plant absent from
        this list is not necessarily happy — it may simply not have declared a
        requirement that the soil breaks.

        `beds` groups results by bed UUID. Each result has its own `coverage`,
        `total` and `mismatches`. Per-bed `coverage` is 'no_soil_test' when
        neither the bed nor the plan has a record: UNTESTED, not 'no disagreements'.

        Top-level `coverage` is 'no_beds' for an empty plan, 'no_soil_test'
        when all beds are untested, 'partial_soil_tests' when some are untested,
        or 'ok' when every bed has an effective test. It is not a health rating.

        Omit `bed_id` to check every soil-capable bed.

        Read-only; no token required.

        Args:
            bed_id: Soil-capable bed UUID, or omit for every bed.
            today: ISO reference date. Defaults to the real current date.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("get_soil_mismatches", bed_id=bed_id, today=today)
        )
        return SoilMismatchBedsView(**result)

    # [pest] read tools
    @r.tool(effect="read", gate="open", toolset="garden")
    async def list_pest_logs(target_id: str | None = None) -> PestLogListView:
        """List pest and disease log entries, newest first (#820).

        Pass target_id (a bed, container, trellis or plant id) for the entries logged
        on that one object, or omit it for every entry in the plan. Each entry carries
        the `record_id` that edit_pest_log and delete_pest_log take, plus the target's
        id and current name. `entry_type` ('pest' or 'disease') and `severity` ('low',
        'medium' or 'high') are stable English keys; `resolved` is true once the issue
        is dealt with. The entries of an object that was deleted from the plan stay
        readable under its id.

        Fails if target_id is not a valid id, or names neither an object of the plan
        that can carry entries nor an id that has entries.

        Read-only; no token required.

        Args:
            target_id: Bed or plant UUID, or omit for the whole plan.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("list_pest_logs", target_id=target_id)
        )
        return PestLogListView(**result)

    # [harvest] read tools
    @r.tool(effect="read", gate="open", toolset="garden")
    async def list_harvest_records(target_id: str | None = None) -> HarvestListView:
        """List harvest entries, newest first (#820).

        Pass target_id (a bed, container, trellis or plant id) for the entries logged on
        that one object, or omit it for every harvest in the plan. Each entry carries the
        `record_id` that edit_harvest_record and delete_harvest_record take, the target's
        id and current name, and the species the app cached when the first harvest was
        logged on the target (`species_key`, `species_name`: the yield totals group by
        them, so they stay readable after the plant is deleted). `unit` is the stable key
        as stored ('kg', 'g', 'lb', 'oz', 'pcs', 'bunch', 'L' or custom text); totals never
        add two different units. `journal_note_id` is the pin-less journal note the app
        keeps for the harvest (see list_journal_notes).

        Fails if target_id is not a valid id, or names neither an object of the plan that
        can carry entries nor an id that has entries.

        Read-only; no token required.

        Args:
            target_id: Bed or plant UUID, or omit for the whole plan.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("list_harvest_records", target_id=target_id)
        )
        return HarvestListView(**result)

    # [soil] read tools
    @r.tool(effect="read", gate="open", toolset="garden")
    async def list_soil_tests(bed_id: str | None = None) -> SoilTestListView:
        """List the soil tests of one bed, or of the plan-wide default (#820).

        Newest first, each with the `record_id` that edit_soil_test and delete_soil_test
        take, its `mode` and every reading. Omit bed_id for the plan-wide default tests
        (the target the Garden menu's 'Set default soil test' writes); pass a bed id for
        that bed's own tests. Beds without tests of their own are rated from the default
        by get_soil_status; this tool lists only what was recorded on the target you name.

        `mode` is 'kit' (categorical Rapitest levels: n/p/k 0-4, ca/mg/s 0-2) or
        'lab' (the `*_ppm` fields hold the readings). `soil_texture` is 'sandy', 'loamy',
        'clayey', 'compacted' or null. A null reading was not entered.

        Fails if bed_id is not a valid id, is not in the plan, or names an object that
        holds no soil (a TRELLIS is a plant parent but holds no soil).

        Read-only; no token required.

        Args:
            bed_id: Soil-capable bed UUID, or omit for the plan-wide default.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("list_soil_tests", bed_id=bed_id)
        )
        return SoilTestListView(**result)

    # [journal] read tools
    @r.tool(effect="read", gate="open", toolset="garden")
    async def list_journal_notes() -> JournalNoteListView:
        """List the garden journal notes, newest first (#820).

        Every note of the plan with its `note_id`, date, text and tags. A note with a pin
        also carries `pin_id` (the object id move_object and set_object_position take) and
        the pin's CURRENT position `x`, `y` in scene centimetres (a larger y is further
        north): the position a user may just have moved it to, which is the truth between
        saves. A note with `has_pin` false is the one the app keeps for a harvest entry
        (tagged 'harvest'); it has no position, and is edited through that harvest entry
        (list_harvest_records, journal_note_id) rather than deleted on its own.

        Read-only; no token required.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("list_journal_notes"))
        return JournalNoteListView(**result)

    if r.writes_active:

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=False)
        async def set_succession_plan(
            bed_id: str,
            entries: list[dict[str, Any]] | None = None,
            year: int | None = None,
        ) -> WriteResult:
            """Write a bed's succession plan, or delete it (US-D3.2).

            This REPLACES the bed's whole plan for the year, the same way the
            GUI's succession dialog does when you press OK - it is not an append.
            Read the current plan first (get_succession_plan) and send the full
            set of slots you want to keep.

            ONE call is ONE undo step, including a delete, so a single Ctrl+Z (or
            a single ``undo`` call) restores the previous plan exactly. Use
            ``entries: []`` - or omit it - to DELETE the plan.

            Refused, leaving both the plan and the undo stack untouched, when the
            id is unknown or is not a soil-capable bed (a TRELLIS holds no soil);
            two slots overlap in time (one bed cannot grow two crops on the same
            days); a date is not ISO YYYY-MM-DD; a slot ends before it starts; or
            a species_key is in neither the bundled database nor the plan.

            Each slot must end at least one day BEFORE the next one begins. A
            one-day overlap - one slot ending the very day the next starts - is
            refused, because one bed cannot grow two crops on the same day.
            find_succession_gaps already returns windows in exactly that shape:
            consecutive gaps are adjacent, never overlapping, so filling every
            reported gap in order is accepted.
            This is a write tool and requires the Agent API token.

            Args:
                bed_id: The bed's stable UUID. Soil-capable types only.
                entries: The complete slot list, each
                    {species_key, common_name, start_date, end_date, notes} with
                    ISO dates. Send [] to delete the plan. ``common_name`` is
                    display text; the machine contract is ``species_key``.
                year: Plan year. Defaults to the current year.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_succession_plan", bed_id=bed_id, entries=entries, year=year
                )
            )
            return WriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=True, idempotent=False)
        async def add_manual_task(
            title: str,
            date: str | None = None,
            notes: str | None = None,
            bed_id: str | None = None,
        ) -> ManualTaskResult:
            """File one user-authored task (US-D3.3).

            Use this for work the garden engine cannot derive - a reminder to
            order seed, a note to visit a supplier. For anything the engine CAN
            derive (sowing, transplanting, frost, soil work), read get_tasks
            first: the derived tasks already exist and are regenerated on every
            call, so a manual copy of one will drift.

            ONE call is ONE undo step, so a single Ctrl+Z removes it.

            Refused, leaving the task list and the undo stack untouched, when the
            title is empty; `date` is not an ISO YYYY-MM-DD date; or `bed_id` is
            not a bed in this plan.

            This is a write tool and requires the Agent API token.

            Args:
                title: What to do. Required, non-empty.
                date: Optional ISO due date. Omit for an undated task, which
                    always appears in a filtered read.
                notes: Optional detail.
                bed_id: Optional bed UUID to link the task to.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "add_manual_task",
                    title=title, date=date, notes=notes, bed_id=bed_id, task_id=None
                )
            )
            return ManualTaskResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def edit_manual_task(
            task_id: str,
            title: str,
            date: str | None = None,
            notes: str | None = None,
            bed_id: str | None = None,
        ) -> ManualTaskResult:
            """Change one manual task (US-D3.3). ONE undo step.

            Send every field you want the task to have afterwards: this replaces
            the stored values rather than merging into them, so an omitted
            optional field is cleared. Read the task with get_tasks first.

            Refused, leaving the task list and the undo stack untouched, when the
            id is unknown; the task is GENERATED (calendar, propagation,
            succession, soil, amendment, mismatch or frost) rather than manual -
            generated tasks are derived state rebuilt on every call, so editing
            one would be silently undone by the next read; the title is empty; or
            `date` / `bed_id` is invalid.

            This is a write tool and requires the Agent API token.

            Args:
                task_id: The manual task's id, from get_tasks.
                title: The new title. Required, non-empty.
                date: New ISO due date, or omit to make it undated.
                notes: New notes, or omit to clear.
                bed_id: New bed link, or omit to clear.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "edit_manual_task",
                    title=title, date=date, notes=notes, bed_id=bed_id, task_id=task_id
                )
            )
            return ManualTaskResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def delete_manual_task(task_id: str) -> ManualTaskResult:
            """Delete one manual task (US-D3.3). ONE undo step.

            Refused, leaving the task list and the undo stack untouched, when the
            id is unknown or names a GENERATED task. A generated task cannot be
            deleted because it is not stored - it is rebuilt from the plan on
            every call, so deleting it would achieve nothing and would report a
            success that does not survive the next read.

            Dismissal and completion of a task are not done here: use
            set_task_status (done, snoozed, dismissed or open), which is one
            undoable step.

            This is a write tool and requires the Agent API token.

            Args:
                task_id: The manual task's id, from get_tasks.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("delete_manual_task", task_id=task_id)
            )
            return ManualTaskResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=True, idempotent=False)
        async def record_soil_test(
            bed_id: str | None = None,
            ph: StrictFloat | None = None,
            n_level: StrictInt | None = None,
            p_level: StrictInt | None = None,
            k_level: StrictInt | None = None,
            ca_level: StrictInt | None = None,
            mg_level: StrictInt | None = None,
            s_level: StrictInt | None = None,
            soil_texture: str | None = None,
            test_date: str | None = None,
            notes: str | None = None,
        ) -> WriteResult:
            """Record a soil test on the Rapitest KIT scale (US-D3.4).

            The nutrient arguments are CATEGORICAL KIT READINGS, not laboratory
            values. Each nutrient has its own range, and passing a number from
            the wrong one is refused rather than stored:

                n_level, p_level   integers 0-4
                k_level            integer 0-4
                ca_level, mg_level, s_level   integers 0-2

            A lab report in ppm is recorded with record_lab_soil_test.

            ONE call is ONE undo step, so a single Ctrl+Z removes the record.

            Refused, leaving the soil-test store and the undo stack untouched,
            when any level is outside its own range or is not a whole number; pH
            is outside 0.0-14.0 or not finite; `bed_id` is unknown or names an
            object that holds no soil (a TRELLIS is a plant parent but holds no
            soil, so it is refused); `soil_texture` is not one of sandy, loamy,
            clayey, compacted; `test_date` is not ISO YYYY-MM-DD or is in the
            future; or NO reading at all was supplied.

            Pass bed_id=None to record the plan-wide default, the same target the
            GUI offers. get_soil_status then reports that reading as coming from
            the plan rather than from any one bed.

            This is a write tool and requires the Agent API token.

            Args:
                bed_id: Soil-capable bed UUID, or omit for the plan-wide default.
                ph: Measured pH, 0.0-14.0.
                n_level: Nitrogen kit level, 0-4.
                p_level: Phosphorus kit level, 0-4.
                k_level: Potassium kit level, 0-4.
                ca_level: Calcium kit level, 0-2.
                mg_level: Magnesium kit level, 0-2.
                s_level: Sulfur kit level, 0-2.
                soil_texture: One of sandy, loamy, clayey, compacted.
                test_date: ISO date the sample was taken. Defaults to today;
                    a future date is refused.
                notes: Free-text detail.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "record_soil_test",
                    bed_id=bed_id,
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
                )
            )
            return WriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=True, idempotent=False)
        async def record_lab_soil_test(
            date: str,
            ppm: dict[str, StrictFloat],
            bed_id: str | None = None,
            ph: StrictFloat | None = None,
            n_level: StrictInt | None = None,
            p_level: StrictInt | None = None,
            k_level: StrictInt | None = None,
            ca_level: StrictInt | None = None,
            mg_level: StrictInt | None = None,
            s_level: StrictInt | None = None,
            soil_texture: str | None = None,
            notes: str | None = None,
        ) -> RecordWriteResult:
            """Record a laboratory soil test, in parts per million (#1169).

            This is the Agent API's laboratory mode of the Soil Test dialog: one
            record with mode 'lab' that keeps the `*_ppm` readings, exactly as the
            dialog's Lab (ppm) page saves it. The health ratings, amendment
            recommendations and mismatch checks still read the Rapitest kit levels,
            so a laboratory report usually carries no kit levels; `get_soil_status`
            reports such a test as UNKNOWN health until a kit test exists.

            `ppm` is an OBJECT whose keys are the laboratory readings the dialog
            stores - `n_ppm`, `p_ppm`, `k_ppm`, `ca_ppm`, `mg_ppm`, `s_ppm` - and
            whose values are parts per million, 0 or more (the dialog's 0 to 100000
            range). A nutrient you leave out was not measured and stays null; at
            least one reading is required. The kit-level arguments are deliberate
            paired readings (the History editor passes an existing laboratory
            record's levels); the dialog's new Lab entry sends none. An agent may
            pass them to pair a kit assessment; normally omit them.

            ONE call is ONE undo step, so a single Ctrl+Z removes the record.

            Refused, leaving the soil-test store and the undo stack untouched, when
            `ppm` is empty or has a key other than the six above; a ppm value is not
            a finite number or is negative or above 100000; `date` is not an ISO
            YYYY-MM-DD date or is outside the plan's supported range; `ph` is
            outside 0.0-14.0 or not finite; a kit level is outside its own range;
            `soil_texture` is not one of sandy, loamy, clayey, compacted; `bed_id` is
            unknown or names an object that holds no soil (a TRELLIS holds none); or
            `notes` is not text.

            Pass bed_id=None to record the plan-wide default, as in
            record_soil_test. Read the records back with list_soil_tests.

            This is a write tool and requires the Agent API token.

            Args:
                date: ISO date the sample was taken (YYYY-MM-DD).
                ppm: Laboratory readings by key: n_ppm, p_ppm, k_ppm, ca_ppm,
                    mg_ppm, s_ppm. At least one key.
                bed_id: Soil-capable bed UUID, or omit for the plan-wide default.
                ph: Measured pH, 0.0-14.0.
                n_level: Optional Rapitest nitrogen level, 0-4, only if the record
                    also carries kit readings (normally omit).
                p_level: Optional Rapitest phosphorus level, 0-4.
                k_level: Optional Rapitest potassium level, 0-4.
                ca_level: Optional Rapitest calcium level, 0-2.
                mg_level: Optional Rapitest magnesium level, 0-2.
                s_level: Optional Rapitest sulfur level, 0-2.
                soil_texture: One of sandy, loamy, clayey, compacted.
                notes: Free-text detail.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "record_lab_soil_test",
                    bed_id=bed_id,
                    date=date,
                    ppm=ppm,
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
            )
            return RecordWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def set_species(
            item_id: str,
            species: str | None = None,
            apply_database_size: bool = True,
        ) -> EditWriteResult:
            """Assign (or clear) the species of an existing plant.

            The counterpart to create_object's 'species' argument, for plants
            that already exist -- including ones the user drew by hand and
            never named. Assigning a species populates the plant's data, which
            is what makes the plant-detail panel, the planting calendar and the
            soil/pH mismatch warnings light up for it.

            The species name is matched against the app's bundled database by
            scientific name, common name, or alias -- read the garden://species
            resource for the full list. An unknown name is rejected rather than
            guessed at.

            As in the app, the plant's drawn footprint adopts the species' real
            mature size (diameter = max_spread_cm). If the user has set a
            manual spacing override that disagrees with the database, the app
            would ask which to keep; apply_database_size is your answer to that
            question -- True (default) takes the database values, False keeps
            the user's. Note this only decides the conflict: without an
            override the footprint always adopts the database size.

            Pass species=None to clear the species. The footprint is left as
            drawn in that case.

            Because assigning a species resizes the plant's footprint, this
            counts as a geometry change on a constrained plant: a resize the
            constraints forbid fails exactly as resize_object does (a lock, a
            DISTANCE, ...), a plant with an EQUAL constraint is refused (its
            partner would not follow; use resize_object), and partners the
            solver must move follow in the same undo step (moved_objects). A
            species that keeps the size, and clearing a species, are allowed on
            a constrained plant. A plant that is a member of a group can be
            given a species.

            Also fails if the object is not a plant (TREE/SHRUB/PERENNIAL), if
            the species is unknown, if the plant already has that species or has
            no species to clear, if it's a journal pin, or if it's on a locked
            layer.

            Args:
                item_id: The plant's stable UUID (from list_objects/get_object).
                species: Species name -- scientific, common, or a known alias.
                    Omit or pass null to clear the plant's species.
                apply_database_size: How to resolve a conflicting manual
                    spacing override, as described above.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_species",
                    item_id=item_id,
                    species=species,
                    apply_database_size=apply_database_size,
                )
            )
            return EditWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def set_plant_recipe(
            item_id: str,
            recipe: dict[str, Any] | None,
            target: Literal["instance", "species", "plan_species", "library"] = "instance",
        ) -> PlantRecipeResult:
            """Set (or clear) the custom 3D model recipe of one plant.

            Lets you describe a specimen from a photo or a botanical description -- a
            V-forked mesquite, a bush-form citrus instead of a lollipop standard, a
            canopy leaning away from a wall -- and have the 3D view grow it. Call
            list_plant_archetypes first for the valid values and bounds. Send only the
            fields that differ from the species default; crown / branching / leaf merge
            field by field. The recipe is validated strictly (unknown fields, out-of-range
            numbers, NaN/Inf and booleans-as-numbers are rejected) before anything changes.

            target: 'instance' = this plant only; 'species' = THIS plant's own species
            snapshot only (other plants of the species are untouched); 'plan_species' =
            every plant of that species on the plan; 'library' = this plant's species
            snapshot, and also the matching species in the local custom plant library.
            recipe=null clears the target's recipe.

            One undoable step (Ctrl+Z reverses it). Fails if the object is not a plant,
            is on a locked layer, is a group member or journal pin, or if the recipe is
            invalid, or if it changes nothing.

            Args:
                item_id: The plant's stable UUID (from list_objects/get_object).
                recipe: The recipe object, or null to clear.
                target: Where to store it, as described above.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_plant_recipe", item_id=item_id, recipe=recipe, target=target
                )
            )
            return PlantRecipeResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def set_parent_bed(
            item_id: str, bed_id: str | None = None
        ) -> WriteResult:
            """Link a plant to a bed, or detach it -- WITHOUT moving the plant.

            This changes the relationship only; the plant stays exactly where
            it is on the canvas. Use it for the case move_object cannot reach:
            a plant that is already sitting inside a bed but isn't linked to it
            (which happens whenever a bed is drawn around existing plants).
            Linking is what makes the plant count towards the bed's capacity,
            inherit its soil readings, and appear in plants_in_bed.

            The plant does NOT have to be geometrically inside the bed -- the
            app's own Link action doesn't require it either. The result's
            link_is_geometric tells you whether the link and the geometry
            agree, so you can point out a mismatch. (At a bed's edge a
            warning badge on the plant can tip it: the badge moves the tested
            point by 1.8 cm along each axis, about 2.5 cm diagonally -- see
            the field's description.)

            Pass bed_id=None to detach the plant from whatever bed it is in.

            A plant's parent can be a garden bed, raised bed, container, round
            container, wall planter, a TRELLIS, or a POND_POOL. Note a trellis
            or a pond holds plants but has no soil, so a plant on one has no
            soil readings.

            Fails if the object is not a plant, if bed_id names something that
            cannot hold plants, if the plant is already in that state, if
            either object is a journal pin or group member, or if either is on
            a locked layer.

            Args:
                item_id: The plant's stable UUID (from list_objects/get_object).
                bed_id: The target bed's stable UUID, or null to detach.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_parent_bed", item_id=item_id, bed_id=bed_id)
            )
            return WriteResult(**result)

        # [pest] write tools

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=True, idempotent=False, paths=("photo_file",))
        @doc_values(path_rule=read_path_rule())
        async def add_pest_log(
            target_id: str,
            name: str,
            entry_type: str = "pest",
            severity: str = "low",
            date: str | None = None,
            treatment: str = "",
            notes: str = "",
            resolved: bool = False,
            photo_file: str | None = None,
        ) -> RecordWriteResult:
            """Log a pest or disease on a bed, container, trellis or plant (#820).

            The same entry the Pest/Disease Log dialog saves. ONE call is ONE undo step:
            a single Ctrl+Z removes the entry. The entry shows in the bed's or plant's
            dialog and in the Active Pest/Disease Issues panel at once, and is saved
            with the plan.

            `entry_type` is 'pest' or 'disease'; `severity` is 'low', 'medium' or
            'high' (English keys, never translated). `date` is ISO YYYY-MM-DD and
            defaults to today.

            `photo_file` is the path of an image (png, jpg, jpeg, gif, bmp or webp). The
            app COPIES it into a pest_photos folder next to the plan, so the plan must
            have been saved once. Undoing the entry does not delete the copy.

            Refused, leaving the plan, the undo stack and the disk untouched, when
            target_id is not a valid id, is not in the plan, or is not a bed, container,
            trellis or plant; name is empty (the dialog lets a user confirm an empty name,
            an agent may not); entry_type or severity is not one of the values above;
            date is not an ISO date; or photo_file is not a readable image, or the
            plan has never been saved (call save_plan first).

            This is a write tool and requires the Agent API token.

            Args:
                target_id: UUID of the bed or plant (from list_objects).
                name: What was seen, for example 'Aphids'. Required.
                entry_type: 'pest' (default) or 'disease'.
                severity: 'low' (default), 'medium' or 'high'.
                date: ISO date; defaults to today (as the dialog does).
                treatment: Treatment applied, free text.
                notes: Free text.
                resolved: True if the issue is already dealt with.
                photo_file: Optional image to attach. {path_rule}
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "add_pest_log",
                    target_id=target_id,
                    name=name,
                    entry_type=entry_type,
                    severity=severity,
                    date=date,
                    treatment=treatment,
                    notes=notes,
                    resolved=resolved,
                    photo_file=photo_file,
                )
            )
            return RecordWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=False, paths=("photo_file",))
        @doc_values(path_rule=read_path_rule())
        async def edit_pest_log(
            target_id: str,
            record_id: str,
            name: str | None = None,
            entry_type: str | None = None,
            severity: str | None = None,
            date: str | None = None,
            treatment: str | None = None,
            notes: str | None = None,
            resolved: bool | None = None,
            photo_file: str | None = None,
            remove_photo: bool = False,
        ) -> RecordWriteResult:
            """Change fields of one pest or disease entry (#820).

            Only the fields you pass change; every other field, and the entry's id,
            stay as they are. Typical use: pass resolved=True to mark an entry dealt
            with. ONE call is ONE undo step: a single Ctrl+Z restores the entry exactly.

            Values are checked as add_pest_log checks them. photo_file replaces the photo
            with a COPY of that image (the plan must have been saved; the earlier copy
            stays on disk); remove_photo=True drops the reference only (the file stays).
            Passing both is refused. Because a photo is copied again every time, a call
            with photo_file is not idempotent.

            Refused, leaving the plan, the undo stack and the disk untouched, when the
            target has no entry with that record_id (see list_pest_logs); no field is
            passed; every value passed equals the stored one; a value is invalid (see
            add_pest_log); or name is passed empty.

            This is a write tool and requires the Agent API token.

            Args:
                target_id: UUID of the bed or plant the entry was logged on.
                record_id: The entry's record_id from list_pest_logs.
                name: New name, or omit to keep.
                entry_type: 'pest' or 'disease', or omit to keep.
                severity: 'low', 'medium' or 'high', or omit to keep.
                date: ISO date, or omit to keep (an empty text is refused).
                treatment: New treatment text ('' clears it), or omit to keep.
                notes: New notes ('' clears them), or omit to keep.
                resolved: True or False, or omit to keep.
                photo_file: Optional image to attach instead. {path_rule}
                remove_photo: True to detach the photo.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "edit_pest_log",
                    target_id=target_id,
                    record_id=record_id,
                    name=name,
                    entry_type=entry_type,
                    severity=severity,
                    date=date,
                    treatment=treatment,
                    notes=notes,
                    resolved=resolved,
                    photo_file=photo_file,
                    remove_photo=remove_photo,
                )
            )
            return RecordWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def delete_pest_log(target_id: str, record_id: str) -> RecordWriteResult:
            """Delete one pest or disease entry (#820).

            ONE call is ONE undo step: a single Ctrl+Z brings the entry back at its place.
            An attached photo file stays on disk. The dialog's History tab runs the same
            operation after asking the user to confirm; asking is your client's job.

            Refused, leaving the plan and the undo stack untouched, when the target has no
            entry with that record_id (see list_pest_logs). A repeat of the same call is
            therefore refused and changes nothing.

            This is a write tool and requires the Agent API token.

            Args:
                target_id: UUID of the bed or plant the entry was logged on.
                record_id: The entry's record_id from list_pest_logs.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "delete_pest_log", target_id=target_id, record_id=record_id
                )
            )
            return RecordWriteResult(**result)

        # [harvest] write tools

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=True, idempotent=False, paths=("photo_file",))
        @doc_values(path_rule=read_path_rule())
        async def add_harvest_record(
            target_id: str,
            quantity: StrictFloat | StrictInt,
            unit: str = "kg",
            date: str | None = None,
            quality: str = "",
            notes: str = "",
            photo_file: str | None = None,
        ) -> RecordWriteResult:
            """Log a harvest on a bed, container, trellis or plant (#820).

            The same entry the Harvest dialog saves. The species is taken from the target
            exactly as the dialog takes it (the plant's species, else the object's name,
            else its type), so the yield totals group it with the entries typed in the app.
            The app also creates a pin-less journal note for the harvest, tagged 'harvest'.
            ONE call is ONE undo step: a single Ctrl+Z removes the entry and that note.

            `quantity` must be above 0 (to record that nothing was harvested, write no
            entry). `unit` is a free text key; 'kg', 'g', 'lb', 'oz', 'pcs', 'bunch' and
            'L' are the ones the app offers (in any letter case). Any other text, a
            word in another language included, is stored as given, whatever the app's
            language. Totals never add two different units, so use the same unit for
            the same crop. `date` is ISO YYYY-MM-DD and defaults to today.

            `photo_file` is the path of an image (png, jpg, jpeg, gif, bmp or webp); the
            app COPIES it into a harvest_photos folder next to the plan, so the plan must
            have been saved once. Undoing the entry does not delete the copy.

            Refused, leaving the plan, the undo stack and the disk untouched, when
            target_id is not a valid id, is not in the plan, or is not a bed, container,
            trellis or plant; quantity is not a finite number above 0; unit is empty;
            date is not an ISO date; or photo_file is not a readable image, or the
            plan has never been saved (call save_plan first).

            This is a write tool and requires the Agent API token.

            Args:
                target_id: UUID of the bed or plant harvested (from list_objects).
                quantity: Amount harvested, above 0.
                unit: Unit key, default 'kg'.
                date: ISO date; defaults to today (as the dialog does).
                quality: Free text, for example 'excellent, sweet'.
                notes: Free text.
                photo_file: Optional image to attach. {path_rule}
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "add_harvest_record",
                    target_id=target_id,
                    quantity=quantity,
                    unit=unit,
                    date=date,
                    quality=quality,
                    notes=notes,
                    photo_file=photo_file,
                )
            )
            return RecordWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=False, paths=("photo_file",))
        @doc_values(path_rule=read_path_rule())
        async def edit_harvest_record(
            target_id: str,
            record_id: str,
            quantity: StrictFloat | StrictInt | None = None,
            unit: str | None = None,
            date: str | None = None,
            quality: str | None = None,
            notes: str | None = None,
            photo_file: str | None = None,
            remove_photo: bool = False,
        ) -> RecordWriteResult:
            """Change fields of one harvest entry (#820).

            Only the fields you pass change; every other field, and the entry's id, stay as
            they are. The harvest's journal note (its date and its summary text) is updated
            in the same step. ONE call is ONE undo step: a single Ctrl+Z restores the entry
            and the note exactly.

            Values are checked as add_harvest_record checks them. photo_file replaces the
            photo with a COPY of that image (the plan must have been saved; the earlier
            copy stays on disk); remove_photo=True drops the reference only. Passing both
            is refused. Because a photo is copied again every time, a call with photo_file
            is not idempotent.

            Refused, leaving the plan, the undo stack and the disk untouched, when the
            target has no entry with that record_id (see list_harvest_records); no field
            is passed; every value passed equals the stored one; or a value is invalid
            (see add_harvest_record).

            This is a write tool and requires the Agent API token.

            Args:
                target_id: UUID of the bed or plant the entry was logged on.
                record_id: The entry's record_id from list_harvest_records.
                quantity: New amount, above 0, or omit to keep.
                unit: New unit key, or omit to keep.
                date: ISO date, or omit to keep (an empty text is refused).
                quality: New text ('' clears it), or omit to keep.
                notes: New text ('' clears it), or omit to keep.
                photo_file: Optional image to attach instead. {path_rule}
                remove_photo: True to detach the photo.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "edit_harvest_record",
                    target_id=target_id,
                    record_id=record_id,
                    quantity=quantity,
                    unit=unit,
                    date=date,
                    quality=quality,
                    notes=notes,
                    photo_file=photo_file,
                    remove_photo=remove_photo,
                )
            )
            return RecordWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def delete_harvest_record(target_id: str, record_id: str) -> RecordWriteResult:
            """Delete one harvest entry and its journal note (#820).

            ONE call is ONE undo step: a single Ctrl+Z brings back the entry and the
            harvest's journal note. When it was the target's last entry, the target's whole
            harvest history is dropped (as in the app) and undo restores it. An attached
            photo file stays on disk. The dialog's History tab runs the same operation after
            asking the user to confirm; asking is your client's job.

            Refused, leaving the plan and the undo stack untouched, when the target has no
            entry with that record_id (see list_harvest_records). A repeat of the same call
            is therefore refused and changes nothing.

            This is a write tool and requires the Agent API token.

            Args:
                target_id: UUID of the bed or plant the entry was logged on.
                record_id: The entry's record_id from list_harvest_records.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "delete_harvest_record", target_id=target_id, record_id=record_id
                )
            )
            return RecordWriteResult(**result)

        # [soil] write tools

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def edit_soil_test(
            record_id: str,
            bed_id: str | None = None,
            ph: StrictFloat | None = None,
            n_level: StrictInt | None = None,
            p_level: StrictInt | None = None,
            k_level: StrictInt | None = None,
            ca_level: StrictInt | None = None,
            mg_level: StrictInt | None = None,
            s_level: StrictInt | None = None,
            soil_texture: str | None = None,
            test_date: str | None = None,
            notes: str | None = None,
        ) -> RecordWriteResult:
            """Replace the kit readings of one recorded soil test (#820).

            This REPLACES the test's readings, texture and notes with exactly the values you
            pass: a reading you leave out is CLEARED, not kept. To change one value, read
            the test with list_soil_tests and pass every reading you want to keep. The
            test's id stays, and so does its date unless you pass test_date. ONE call is
            ONE undo step: a single Ctrl+Z restores the test exactly. The soil mismatch
            borders, the reminder badges, the planting calendar and the Tasks tab refresh.

            The values are checked as record_soil_test checks them, on the Rapitest KIT
            scale: n_level, p_level 0-4; k_level 0-4; ca_level, mg_level,
            s_level 0-2; ph 0.0-14.0; soil_texture one of sandy, loamy, clayey, compacted;
            test_date ISO YYYY-MM-DD and not in the future; at least one reading. Lab ppm
            values are not accepted.

            Refused, leaving the plan and the undo stack untouched, when the test is not
            found (see list_soil_tests); its mode is 'lab' or it carries any ppm value (a
            test entered from a laboratory report: its ppm values are edited in the Soil
            Test dialog; delete it and record the kit readings instead); a value is
            invalid or test_date is empty; bed_id is unknown or
            names an object that holds no soil; or the values equal the stored ones.

            Pass bed_id=None for a plan-wide default test, as in record_soil_test.

            This is a write tool and requires the Agent API token.

            Args:
                record_id: The test's record_id from list_soil_tests.
                bed_id: Soil-capable bed UUID, or omit for the plan-wide default.
                ph: Measured pH, 0.0-14.0.
                n_level: Nitrogen kit level, 0-4.
                p_level: Phosphorus kit level, 0-4.
                k_level: Potassium kit level, 0-4.
                ca_level: Calcium kit level, 0-2.
                mg_level: Magnesium kit level, 0-2.
                s_level: Sulfur kit level, 0-2.
                soil_texture: sandy, loamy, clayey or compacted.
                test_date: ISO date; omit to keep the test's date (an empty text is refused).
                notes: Free-text detail.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "edit_soil_test",
                    record_id=record_id,
                    bed_id=bed_id,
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
                )
            )
            return RecordWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def convert_lab_soil_test_to_kit(
            record_id: str,
            bed_id: str | None = None,
            ph: StrictFloat | None = None,
            n_level: StrictInt | None = None,
            p_level: StrictInt | None = None,
            k_level: StrictInt | None = None,
            ca_level: StrictInt | None = None,
            mg_level: StrictInt | None = None,
            s_level: StrictInt | None = None,
            soil_texture: str | None = None,
            test_date: str | None = None,
            notes: str | None = None,
        ) -> RecordWriteResult:
            """Turn a laboratory soil test into a kit soil test (#1190).

            The one explicit conversion: the test's ppm readings are DISCARDED and the test
            is REPLACED by exactly the kit readings you pass (a reading you leave out is
            cleared). The test's id stays, and so does its date unless you pass test_date.
            ONE call is ONE undo step: a single Ctrl+Z restores the laboratory test with
            its ppm readings. The Soil Test dialog's History editor runs this same operation
            when its Save turns a laboratory record into a kit one.

            The values are checked as record_soil_test checks them, on the Rapitest KIT
            scale: n_level, p_level, k_level 0-4; ca_level, mg_level, s_level 0-2; ph
            0.0-14.0; soil_texture one of sandy, loamy, clayey, compacted; test_date ISO
            YYYY-MM-DD and not in the future; at least one reading. A supplied test_date
            must also be within the plan's supported range (1971-01-01 to 2999-12-31);
            omit it to keep the stored date.

            Refused, leaving the plan and the undo stack untouched, when the test is not
            found (see list_soil_tests); it is not a laboratory test (use edit_soil_test);
            a value is invalid or test_date is empty; bed_id is unknown or names an object
            that holds no soil. Pass bed_id=None for a plan-wide default test.

            This is a write tool and requires the Agent API token.

            Args:
                record_id: The test's record_id from list_soil_tests.
                bed_id: Soil-capable bed UUID, or omit for the plan-wide default.
                ph: Measured pH, 0.0-14.0.
                n_level: Nitrogen kit level, 0-4.
                p_level: Phosphorus kit level, 0-4.
                k_level: Potassium kit level, 0-4.
                ca_level: Calcium kit level, 0-2.
                mg_level: Magnesium kit level, 0-2.
                s_level: Sulfur kit level, 0-2.
                soil_texture: sandy, loamy, clayey or compacted.
                test_date: ISO date within the plan's supported range; omit to keep the
                    test's date (an empty text is refused).
                notes: Free-text detail.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "convert_lab_soil_test_to_kit",
                    record_id=record_id,
                    bed_id=bed_id,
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
                )
            )
            return RecordWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def edit_lab_soil_test(
            record_id: str,
            ppm: dict[str, StrictFloat],
            bed_id: str | None = None,
            ph: StrictFloat | None = None,
            soil_texture: str | None = None,
            date: str | None = None,
            notes: str | None = None,
        ) -> RecordWriteResult:
            """Replace the laboratory readings of one recorded soil test (#1169).

            The counterpart of edit_soil_test for a laboratory report. It REPLACES
            the record's `*_ppm` readings with exactly the keys you pass: a nutrient
            you leave out is CLEARED, not kept, so read the test with
            list_soil_tests and send every reading you want to keep. `ph` and
            `notes` are replaced too (null clears them); `soil_texture` is replaced
            (null clears it); the date stays unless you pass `date`. A Rapitest kit
            record is converted to a laboratory record by passing a non-empty `ppm`
            (a kit record converted to laboratory stores no kit levels; a laboratory
            record's paired levels are kept); the Soil Test dialog's mode switch runs
            the same conversion. The test's id stays. ONE call is ONE undo step: a single
            Ctrl+Z restores the test exactly. The soil mismatch borders, the reminder
            badges, the planting calendar and the Tasks tab refresh.

            Refused, leaving the plan and the undo stack untouched, when the test is
            not found (see list_soil_tests); a kit record is converted without any
            ppm reading (`ppm` is empty); `ppm` has an unknown key; a ppm value is
            not a finite number or is negative or above 100000; `ph` is outside
            0.0-14.0; `soil_texture` is not one of sandy, loamy, clayey, compacted;
            `date` is empty, not ISO YYYY-MM-DD or outside the plan's supported
            range; bed_id is unknown or names an object that holds no soil; or the
            values equal the stored ones.

            Pass bed_id=None for a plan-wide default test, as in record_soil_test.

            This is a write tool and requires the Agent API token.

            Args:
                record_id: The test's record_id from list_soil_tests.
                ppm: The complete new laboratory readings by key: n_ppm, p_ppm,
                    k_ppm, ca_ppm, mg_ppm, s_ppm. At least one key; a nutrient left
                    out is cleared.
                bed_id: Soil-capable bed UUID, or omit for the plan-wide default.
                ph: Measured pH, 0.0-14.0, or null to clear it.
                soil_texture: sandy, loamy, clayey or compacted, or null to clear it.
                date: ISO date; omit to keep the test's date (an empty text is refused).
                notes: Free-text detail, or null to clear it.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "edit_lab_soil_test",
                    record_id=record_id,
                    bed_id=bed_id,
                    ppm=ppm,
                    ph=ph,
                    soil_texture=soil_texture,
                    date=date,
                    notes=notes,
                )
            )
            return RecordWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def delete_soil_test(
            record_id: str, bed_id: str | None = None
        ) -> RecordWriteResult:
            """Delete one recorded soil test (#820).

            ONE call is ONE undo step: a single Ctrl+Z brings the test back at its place.
            The soil mismatch borders, the reminder badges, the planting calendar and the
            Tasks tab refresh. Works on a kit or a lab test. The Soil Test dialog's History
            tab runs the same operation after asking the user to confirm; asking is your
            client's job.

            Refused, leaving the plan and the undo stack untouched, when the test is not
            found on that bed (see list_soil_tests) or bed_id is unknown or names an object
            that holds no soil. A repeat of the same call is therefore refused and changes
            nothing.

            Pass bed_id=None for a plan-wide default test.

            This is a write tool and requires the Agent API token.

            Args:
                record_id: The test's record_id from list_soil_tests.
                bed_id: Soil-capable bed UUID, or omit for the plan-wide default.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("delete_soil_test", record_id=record_id, bed_id=bed_id)
            )
            return RecordWriteResult(**result)

        # [journal] write tools

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=True, idempotent=False, paths=("photo_file",))
        @doc_values(path_rule=read_path_rule())
        async def add_journal_note(
            x: StrictFloat | StrictInt,
            y: StrictFloat | StrictInt,
            text: str,
            date: str | None = None,
            photo_file: str | None = None,
        ) -> RecordWriteResult:
            """Pin a garden journal note to a place on the plan (#820).

            Creates the note and its map pin on the ACTIVE layer, as the Journal Pin tool
            does. ONE call is ONE undo step: a single Ctrl+Z removes the pin and the note.
            The note shows in the Journal panel at once and is saved with the plan. The
            result carries `record_id` (the note id) and `pin_id`; move the pin later with
            move_object or set_object_position.

            The position is in the plan's scene frame, centimetres: x grows to the east, y
            grows to the NORTH, origin at the south-west corner, the same frame
            list_objects reports. It must lie on the canvas. `date` is ISO YYYY-MM-DD and
            defaults to today.

            `photo_file` is the path of an image (png, jpg, jpeg, gif, bmp or webp); the
            app COPIES it into a journal_photos folder next to the plan, so the plan must
            have been saved once. Undoing the note does not delete the copy.

            Refused, leaving the plan, the undo stack and the disk untouched, when x or y is
            not a finite number or the point is off the canvas; text is empty; date is not
            an ISO date; the active layer is locked (unlock it with set_layer_property or
            make another layer active with set_active_layer); or photo_file is not a
            readable image, or the plan has never been saved (call save_plan first).

            This is a write tool and requires the Agent API token.

            Args:
                x: East coordinate in scene cm, on the canvas.
                y: North coordinate in scene cm (larger is further north), on the canvas.
                text: The note. Required.
                date: ISO date; defaults to today (as the dialog does).
                photo_file: Optional image to attach. {path_rule}
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "add_journal_note", x=x, y=y, text=text, date=date, photo_file=photo_file
                )
            )
            return RecordWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=False, paths=("photo_file",))
        @doc_values(path_rule=read_path_rule())
        async def edit_journal_note(
            note_id: str,
            text: str | None = None,
            date: str | None = None,
            photo_file: str | None = None,
            remove_photo: bool = False,
        ) -> RecordWriteResult:
            """Change the text, date or photo of one journal note (#820).

            Only the fields you pass change; the note keeps its id, tags and place, and its
            pin does not move (move it with move_object). ONE call is ONE undo step: a
            single Ctrl+Z restores the note exactly. The Journal panel refreshes at once.

            photo_file replaces the photo with a COPY of that image (the plan must have been
            saved; the earlier copy stays on disk); remove_photo=True drops the reference
            only. Passing both is refused. Because a photo is copied again every time, a
            call with photo_file is not idempotent. The note the app keeps for a harvest
            entry can be edited here too, but the harvest entry rewrites its text when that
            entry changes.

            Refused, leaving the plan, the undo stack and the disk untouched, when no note
            has that id (see list_journal_notes); no field is passed; every value passed
            equals the stored one; text is passed empty; date is not an ISO date; or the
            photo is invalid (see add_journal_note).

            This is a write tool and requires the Agent API token.

            Args:
                note_id: The note's note_id from list_journal_notes.
                text: New text, or omit to keep.
                date: ISO date, or omit to keep (an empty text is refused).
                photo_file: Optional image to attach instead. {path_rule}
                remove_photo: True to detach the photo.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "edit_journal_note",
                    note_id=note_id,
                    text=text,
                    date=date,
                    photo_file=photo_file,
                    remove_photo=remove_photo,
                )
            )
            return RecordWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def delete_journal_note(note_id: str) -> RecordWriteResult:
            """Delete a journal note together with its pin (#820).

            ONE call is ONE undo step: a single Ctrl+Z brings back the pin and the note. An
            attached photo file stays on disk. The app asks the user to confirm first;
            asking is your client's job.

            Refused, leaving the plan and the undo stack untouched, when no note has that id
            (see list_journal_notes); the note has no pin (it belongs to a harvest entry and
            goes when that entry is deleted: delete_harvest_record); its pin is a member of a
            group (delete_object the group, or ungroup it in the app); or its pin is on a
            locked layer (set_layer_property(layer_id, locked=False) first). A repeat of the
            same call is therefore refused and changes nothing.

            This is a write tool and requires the Agent API token.

            Args:
                note_id: The note's note_id from list_journal_notes.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("delete_journal_note", note_id=note_id)
            )
            return RecordWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=True, idempotent=False)
        async def create_plant_grid(
            species: str,
            x: float,
            y: float,
            rows: StrictInt,
            columns: StrictInt,
            width_cm: float,
            height_cm: float,
            rotation_deg: float = 0.0,
            diameter_cm: float | None = None,
            group: bool = False,
        ) -> PlantGridResult:
            """Plant a grid of one species as the Plant Grid tool does (one undoable step).

            The grid is a width_cm x height_cm rectangle centred on (x, y), in scene
            centimetres with a positive y NORTH. Before its turn, width_cm runs west to east
            and holds the columns, height_cm runs south to north and holds the rows; one
            plant stands at the centre of each cell, so the spacing is width_cm / columns
            by height_cm / rows. rotation_deg turns the whole grid about its centre,
            COUNTER-CLOCKWISE seen with north up (90 makes the columns run south to north).
            Each plant is linked to the bed its centre stands in (as a dropped plant is);
            with group=true the plants are also put in one group. diameter_cm is each
            plant's footprint; leave it out for the species' own size. One Ctrl+Z removes
            the whole grid (and its group).

            Fails, with nothing changed, if the species is not in the plant catalogue
            (search_plant_catalog), if rows or columns is not 1 to 20, if a side is not 2
            to 100000 cm, if rotation_deg is not a finite number, if diameter_cm is not 2
            to 5000, if any plant centre would lie outside the plan, if the plants' layer is
            locked, or if group is true for a single plant.

            Args:
                species: A species_key, common name or alias from the plant catalogue.
                x: The grid's centre, east, in scene cm.
                y: The grid's centre, north, in scene cm.
                rows: Number of rows (along height_cm), 1 to 20.
                columns: Number of columns (along width_cm), 1 to 20.
                width_cm: The grid's width, west to east before the turn.
                height_cm: The grid's height, south to north before the turn.
                rotation_deg: Counter-clockwise turn about the centre, in degrees.
                diameter_cm: Each plant's footprint diameter; default the species' size.
                group: Put all the plants in one group (in the same undo step).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "create_plant_grid", species=species, x=x, y=y, rows=rows,
                    columns=columns, width_cm=width_cm, height_cm=height_cm,
                    rotation_deg=rotation_deg, diameter_cm=diameter_cm, group=group,
                )
            )
            return PlantGridResult(**result)
