"""Agent API prompts: read-and-advise briefs composed from live plan data.

The text of each brief is built by ``agent_api/prompts.py``; the handlers here
gather the data and hand it over. A plain ``str`` return reaches the client as one
user message.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import anyio

from open_garden_planner.agent_api import prompts as agent_prompts
from open_garden_planner.agent_api.diagnostics import diagnostics_from_records
from open_garden_planner.core.agent import queries
from open_garden_planner.core.agent.mapping import plan_summary_from_snapshot
from open_garden_planner.core.agent.schema import (
    AmendmentPlanView,
    CompatibleSet,
    ObjectDetail,
    ObjectRef,
    SoilMismatchBedsView,
    SoilStatusListView,
    SuccessionGap,
    SuccessionPlanView,
    SuccessionSuggestion,
    TaskCalendarView,
    TaskListView,
)
from open_garden_planner.services.bundled_species_db import get_species_db

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import AgentProviders
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: AgentProviders) -> None:
    """Register the prompts on ``r``."""

    @r.prompt(name="audit-plan")
    async def audit_plan() -> str:
        """Summarise the plan's layout + diagnostics and suggest improvements."""
        # Two separate main-thread hops (benign TOCTOU): this is read-only
        # advisory text, not an atomic action — unlike render's single-hop
        # region+layers+encode, a snapshot/diagnostics pair drifting by one
        # scene edit between hops has no correctness consequence here.
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        records = await anyio.to_thread.run_sync(lambda: providers.call("diagnostics"))
        return agent_prompts.render_audit_plan_prompt(
            plan_summary_from_snapshot(snapshot), diagnostics_from_records(records)
        )

    @r.prompt(name="describe-garden")
    async def describe_garden() -> str:
        """A narrative description of the garden plan for a human or agent."""
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return agent_prompts.render_describe_garden_prompt(
            plan_summary_from_snapshot(snapshot),
            # Without raw=True the curated ObjectRef list.
            cast("list[ObjectRef]", queries.list_objects(snapshot)),
        )

    @r.prompt(name="plan-polyculture-bed")
    async def plan_polyculture_bed(bed_id: str) -> str:
        """Plan a polyculture bed using compatible sets (US-D3.1).

        Finds compatible sets among the bed's current plants plus common
        companions, then asks the agent to choose the best set.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        # Find the bed and its plants
        bed_obj = queries.get_object(snapshot, bed_id)
        existing_plants: list[str] = []
        if bed_obj and hasattr(bed_obj, "child_item_ids"):
            for child_id in bed_obj.child_item_ids:
                # Without raw=True the curated ObjectDetail (or None).
                child = cast("ObjectDetail | None", queries.get_object(snapshot, child_id))
                # species_NAME, not species_key: ObjectDetail.species_key is
                # populated from the top-level `plant_species` ATTRIBUTE, which
                # only a gallery-picked plant has — a plant assigned by species
                # search, or by the agent's own set_species tool, stores the
                # record in metadata and leaves the attribute unset, so
                # species_key is None. queries._species_name covers both cases
                # and is exactly what this needs (P1-2). Reading species_key
                # here silently dropped every search-assigned plant, so a bed
                # of them rendered as empty AND the corn/tomato antagonism this
                # prompt exists to surface was never reported.
                if child is not None:
                    name = child.species_name or child.species_key
                    if name:
                        existing_plants.append(name)

        # Rank sets by bed coverage and surface conflicts. NOT
        # find_compatible_sets(must_include=existing_plants) — that returns
        # nothing unless the bed already is a complete clique (P0-2), and then
        # the prompt advises "add more species", which cannot help.
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("find_sets_for_bed", bed_plants=existing_plants, size=3)
        )

        return agent_prompts.render_plan_polyculture_bed_prompt(
            bed_id,
            [CompatibleSet(**s) for s in result["sets"]],
            result["bed_plants"],
            result["conflicts"],
            result["uncovered"],
            result["searched_size"],
        )

    @r.prompt(name="plan-succession")
    async def plan_succession(bed_id: str) -> str:
        """Compose a full-season succession brief for one bed (US-D3.2).

        Gathers the bed's current plan, its uncovered windows, and ranked
        candidates for the first open window, then asks the agent for a complete
        slot list it can write back with set_succession_plan.
        """
        plan_raw = await anyio.to_thread.run_sync(
            lambda: providers.call("get_succession_plan", bed_id=bed_id, year=None, today=None)
        )
        plan = SuccessionPlanView(**plan_raw)
        gaps = [
            SuccessionGap(**g)
            for g in await anyio.to_thread.run_sync(
                lambda: providers.call("find_succession_gaps", bed_id=bed_id, year=None, today=None)
            )
        ]

        suggestions: list[SuccessionSuggestion] = []
        if gaps:
            first = gaps[0]
            names = [record.get("common_name", "") for record in get_species_db().values()]
            suggestions = [
                SuccessionSuggestion(**s)
                for s in await anyio.to_thread.run_sync(
                    lambda: providers.call(
                        "suggest_succession",
                        bed_id=bed_id,
                        gap_start=first.start_date,
                        gap_end=first.end_date,
                        candidates=names,
                    )
                )
            ]

        return agent_prompts.render_plan_succession_prompt(
            bed_id, plan, gaps, suggestions
        )

    @r.prompt(name="plan-my-week")
    async def plan_my_week(today: str | None = None) -> str:
        """Compose a prioritised seven-day garden brief (US-D3.3).

        Gathers the current task window, the month-bucketed overview, the plan
        summary and the open diagnostics, then asks for the coming week ranked
        by what is time-critical.

        When the plan has no geo-location there are no frost dates and no
        calendar tasks; the brief says so explicitly rather than presenting an
        empty week.

        Args:
            today: ISO reference date. Defaults to the plan's simulated date (or
                the real current date if no plan date is active); pass an explicit
                ISO date to override or render a reproducible brief (#724).
        """
        if today is None:
            plan_date = getattr(providers, "plan_date", None)
            if plan_date is not None:
                today = await anyio.to_thread.run_sync(plan_date)
            if not today:
                import datetime

                today = datetime.date.today().isoformat()

        task_raw = await anyio.to_thread.run_sync(
            lambda: providers.call(
                "get_tasks",
                from_date=None,
                to_date=None,
                source=None,
                bed_id=None,
                species_key=None,
                include_dismissed=None,
                today=today,
            )
        )
        task_list = TaskListView(**task_raw)
        calendar = TaskCalendarView(
            **await anyio.to_thread.run_sync(
                lambda: providers.call("get_task_calendar", year=None, today=today)
            )
        )
        # Two separate hops (benign TOCTOU), exactly as `audit-plan` does: this is
        # read-only advisory text, so a snapshot drifting by one scene edit
        # between hops has no correctness consequence here.
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        records = await anyio.to_thread.run_sync(lambda: providers.call("diagnostics"))
        return agent_prompts.render_plan_my_week_prompt(
            task_list,
            calendar,
            plan_summary_from_snapshot(snapshot),
            diagnostics_from_records(records),
        )

    @r.prompt(name="plan-soil-amendments")
    async def plan_soil_amendments(bed_id: str) -> str:
        """Compose a prioritised soil-amendment brief for one bed (US-D3.4).

        Gathers the bed's effective soil record, its amendment recommendations,
        the plants that disagree with that soil and what is growing there, then
        asks for a prioritised amendment plan with timing.

        An untested bed yields a brief that asks for a test. It is never
        presented as healthy.
        """
        status = SoilStatusListView(
            **await anyio.to_thread.run_sync(
                lambda: providers.call("get_soil_status", bed_id=bed_id, today=None)
            )
        ).beds[0]
        plan = AmendmentPlanView(
            **await anyio.to_thread.run_sync(
                lambda: providers.call("recommend_amendments", bed_id=bed_id, today=None)
            )
        )
        mismatches = SoilMismatchBedsView(
            **await anyio.to_thread.run_sync(
                lambda: providers.call("get_soil_mismatches", bed_id=bed_id, today=None)
            )
        ).beds[bed_id]
        # "What is growing here" comes from the snapshot + queries, the same
        # path `plan-polyculture-bed` uses. `child.species_name or
        # child.species_key`, because ObjectDetail.species_key is populated only
        # from the top-level attribute a gallery-picked plant carries — a
        # search-assigned or agent-assigned plant keeps its record in metadata
        # and leaves the attribute unset.
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        planted: list[str] = []
        bed_obj = queries.get_object(snapshot, bed_id)
        if bed_obj is not None:
            for child_id in getattr(bed_obj, "child_item_ids", ()) or ():
                child = cast("ObjectDetail | None", queries.get_object(snapshot, child_id))
                if child is None:
                    continue
                name = child.species_name or child.species_key
                if name:
                    planted.append(name)
        return agent_prompts.render_plan_soil_amendments_prompt(
            status, plan, mismatches, planted
        )
