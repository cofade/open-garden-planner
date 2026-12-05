"""Agent API tools: plan data the GUI keeps in project settings (#821, ADR-084).

Task status, propagation step dates, crop-rotation records, amendment preferences and
the shopping list. Each write is one operation (``ui/operations/plan_data.py``) the
Tasks tab, the planting calendar, the Crop Rotation panel and the Amendment Plan and
Shopping List dialogs run too, so one call is one undo step.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

import anyio
from pydantic import Field

from open_garden_planner.core.agent.plan_data_schema import (
    OMITTED,
    AmendmentPreferences,
    AmendmentPreferencesResult,
    PlantingRecordsResult,
    PlantingRecordsView,
    PropagationDatesResult,
    PropagationDatesView,
    ShoppingItemResult,
    ShoppingListView,
    TaskStatusResult,
)

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar

# ``list[str] | None = None`` cannot tell an omitted argument from an explicit JSON
# ``null``, and here ``null`` is a real answer ("enable every amendment"). A private,
# JSON-serializable default marks the omission; it never reaches the published schema.
_UNSET_IDS: Any = ["__open_garden_planner_omitted_amendment_ids__"]


def _hide_schema_default(schema: dict[str, Any]) -> None:
    """Keep the omission marker out of the published MCP input schema."""
    schema.pop("default", None)


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the plan-data tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="garden")
    async def list_planting_records(bed_id: str | None = None) -> PlantingRecordsView:
        """List the crop-rotation records: what grew in a bed, in which year and season.

        These are the records of the Crop Rotation panel (the history the rotation
        rules read), NOT the succession plan, which is planned work for this year
        (get_succession_plan). Pass bed_id for one bed, or omit it for every bed's
        records. Newest year first. Read-only; no token required.

        Fails when bed_id is not a valid id, names no object, or names an object that
        has no crop rotation (only a GARDEN_BED, RAISED_BED, GREENHOUSE or COLD_FRAME
        does).

        Args:
            bed_id: Optional bed UUID (from list_objects). Omit it for every bed.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("list_planting_records", bed_id=bed_id)
        )
        return PlantingRecordsView(**result)

    @r.tool(effect="read", gate="open", toolset="garden")
    async def get_amendment_preferences() -> AmendmentPreferences:
        """Read which soil amendments the plan may use, and the organic preference.

        The Amendment Plan and the shopping list's Materials rows are computed from
        the substances allowed here. all_enabled is true while no allowlist is stored
        (every substance is allowed, the default). amendments lists the whole library
        with each substance's amendment_id, English name, group and whether it is
        enabled; pass those ids to set_amendment_preferences. Read-only; no token
        required.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("get_amendment_preferences")
        )
        return AmendmentPreferences(**result)

    @r.tool(effect="read", gate="open", toolset="garden")
    async def get_shopping_list() -> ShoppingListView:
        """Read the shopping list the Shopping List dialog shows.

        One row per plant species placed, per seed packet the project's seed inventory
        lacks, and per material (soil amendments, soil fill, mulch). Each row has the
        stable item_id that set_shopping_item takes, the quantity, the unit price the
        user entered (price_each, null when none) and excluded (true when the user
        ticked "Have": the row stays listed but is left out of grand_total). Names,
        units and notes are display text in the user's UI language; branch on
        item_id. Read-only; no token required.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("get_shopping_list"))
        return ShoppingListView(**result)

    @r.tool(effect="read", gate="open", toolset="garden")
    async def get_propagation_dates(species_key: str | None = None) -> PropagationDatesView:
        """Read stored indoor-propagation date overrides for the plan (read-only).

        Returns every step date override written by set_propagation_dates across all five
        propagation steps (indoor_sow, germination, prick_out, harden_off, transplant),
        including indoor_sow and transplant which get_tasks does not reflect. Returns an
        empty list when no overrides are stored. reset_propagation_dates removes
        only the override for the step it resets.

        Args:
            species_key: Optional species key to filter by (case and surrounding spaces
                normalised); omit to list overrides for every species.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("get_propagation_dates", species_key=species_key)
        )
        return PropagationDatesView(**result)

    if r.writes_active:

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def set_task_status(
            task_id: str,
            status: str,
            snooze_until: str | None = None,
        ) -> TaskStatusResult:
            """Mark a task done, snoozed, dismissed, or open again (one undoable step).

            status 'done' stores the plan's current day as the completion date (what
            the Tasks tab's Done button stores); 'snoozed' hides the task until
            snooze_until; 'dismissed' removes it from the lists; 'open' reopens a
            done or dismissed task and un-snoozes a snoozed one. A done task stays
            listed as done for a week, then is archived. The planting calendar and
            the Tasks tab show the same status.

            Fails, leaving the plan and the undo stack untouched, when task_id names
            no task (use an id from get_tasks or get_task_calendar); status is not
            one of done, snoozed, dismissed, open; status is 'snoozed' without
            snooze_until, or snooze_until is not after the plan's current day (a
            snooze needs a future date); snooze_until is given for another status;
            status is 'dismissed' for a task that cannot be (calendar and propagation
            tasks are part of the schedule, and a manual task is removed with
            delete_manual_task instead; snooze or complete those); or the task
            already has that status.

            ONE call is ONE undo step: a single Ctrl+Z restores the task's previous
            status. This is a write tool and requires the Agent API token.

            Args:
                task_id: The task's id, as get_tasks returns it. A manual task's id is
                    its own; a generated task's looks like 'species:task_type:year'.
                status: 'done', 'snoozed', 'dismissed' or 'open'.
                snooze_until: ISO date YYYY-MM-DD the task comes back on. Required
                    for 'snoozed', refused for every other status.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_task_status",
                    task_id=task_id,
                    status=status,
                    snooze_until=snooze_until,
                )
            )
            return TaskStatusResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def set_propagation_dates(
            species_key: str,
            step_id: str,
            start: str,
            end: str,
        ) -> PropagationDatesResult:
            """Override the dates of one indoor-propagation step of a species.

            Propagation steps (indoor_sow, germination, prick_out, harden_off,
            transplant) are calculated from the species data and the plan's frost
            dates. This pins one step to the dates you give, the way the planting
            calendar's date editor does; a point event (prick_out, transplant) takes
            the same date as start and end. The override is kept as absolute dates
            and no longer follows the frost date; reset_propagation_dates removes it.

            Fails, leaving the plan and the undo stack untouched, when a date is not
            ISO YYYY-MM-DD; end is before start; step_id is not a propagation step;
            no plant of the plan has propagation data for species_key; or the step
            already has exactly those dates.

            ONE call is ONE undo step: a single Ctrl+Z restores the previous dates.
            This is a write tool and requires the Agent API token.

            Args:
                species_key: The species' key, as a propagation task's species_key in
                    get_tasks (case and surrounding spaces are normalised).
                step_id: indoor_sow, germination, prick_out, harden_off or transplant.
                start: ISO date YYYY-MM-DD the step starts.
                end: ISO date YYYY-MM-DD the step ends (not before start).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_propagation_dates",
                    species_key=species_key,
                    step_id=step_id,
                    start=start,
                    end=end,
                )
            )
            return PropagationDatesResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def reset_propagation_dates(
            species_key: str,
            step_id: str,
        ) -> PropagationDatesResult:
            """Remove a propagation step's date override, so its calculated dates apply.

            The reverse of set_propagation_dates, like the Reset button of the
            planting calendar's date editor.

            Fails, leaving the plan and the undo stack untouched, when step_id is not a
            propagation step, no plant of the plan has propagation data for
            species_key, or the step has no override (nothing to reset).

            ONE call is ONE undo step: a single Ctrl+Z puts the override back. This is
            a write tool and requires the Agent API token.

            Args:
                species_key: The species' key, as in set_propagation_dates.
                step_id: indoor_sow, germination, prick_out, harden_off or transplant.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "reset_propagation_dates", species_key=species_key, step_id=step_id
                )
            )
            return PropagationDatesResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def set_planting_records(
            bed_id: str,
            records: list[dict[str, Any]],
        ) -> PlantingRecordsResult:
            """Replace ALL crop-rotation records of one bed.

            This REPLACES the bed's whole record list, the way the Crop Rotation
            panel's Add, Edit and Delete do; it is not an append. Read the bed's
            records first (list_planting_records) and send every record you want to
            keep, with the new or changed ones. An empty list removes them all. The
            records of other beds are not touched. These are the history the rotation
            rules read (a family should not return to a bed within three years); a
            succession plan is separate (set_succession_plan).

            Fails, leaving the plan and the undo stack untouched, when bed_id is not a
            valid id, names no object, or names an object without crop rotation (only
            a GARDEN_BED, RAISED_BED, GREENHOUSE or COLD_FRAME has it); a record has
            neither species_name nor common_name; year is not a whole year 1900-2200;
            season is not spring, summer, fall or winter; nutrient_demand is not heavy,
            medium, light or fixer (or empty); or the bed already has exactly those
            records.

            ONE call is ONE undo step: a single Ctrl+Z restores the previous records.
            This is a write tool and requires the Agent API token.

            Args:
                bed_id: The bed's stable UUID (from list_objects).
                records: The bed's complete record list, each {year, season,
                    species_name, common_name, family, nutrient_demand}: year a
                    whole number; season spring, summer, fall or winter (default
                    spring); species_name the scientific name and common_name the
                    everyday name (at least one); family the botanical family such as
                    'Solanaceae', which the rotation rules compare; nutrient_demand
                    heavy, medium, light or fixer. A record's bed is always bed_id.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_planting_records", bed_id=bed_id, records=records)
            )
            return PlantingRecordsResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def set_amendment_preferences(
            enabled_amendment_ids: Annotated[
                list[str] | None, Field(json_schema_extra=_hide_schema_default)
            ] = _UNSET_IDS,
            prefer_organic: bool | None = None,
        ) -> AmendmentPreferencesResult:
            """Choose which soil amendments the plan may use, and the organic preference.

            The Amendment Plan and the shopping list's Materials rows are computed only
            from the substances allowed here (the "Available amendments" checkboxes of
            the Amendment Plan dialog); prefer_organic makes the calculator pick an
            organic substance when two fix the same deficiency equally well.

            enabled_amendment_ids is the COMPLETE allowlist (not a change): pass a list
            to allow exactly those substances, or null to allow every substance (the
            default). OMIT it to leave the allowlist as it is, and omit prefer_organic
            to leave the flag as it is: both can change in one call. Read the ids from
            get_amendment_preferences.

            Fails, leaving the plan and the undo stack untouched, when an id is not in
            the library, when neither parameter is given, or when nothing would change.

            ONE call is ONE undo step: a single Ctrl+Z restores both values. This is a
            write tool and requires the Agent API token.

            Args:
                enabled_amendment_ids: The ids of the allowed substances, or null for
                    all of them. Omit to keep the current allowlist.
                prefer_organic: True to prefer organic substances on a tie. Omit to
                    keep the current setting.
            """
            ids: Any = OMITTED if enabled_amendment_ids == _UNSET_IDS else enabled_amendment_ids
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_amendment_preferences",
                    enabled_amendment_ids=ids,
                    prefer_organic=prefer_organic,
                )
            )
            return AmendmentPreferencesResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def set_shopping_item(
            item_id: str,
            excluded: bool | None = None,
            price: float | None = None,
            clear_price: bool = False,
        ) -> ShoppingItemResult:
            """Change one shopping-list row: mark it as already owned, and/or set its price.

            excluded=true is the dialog's "Have" tick (the row stays listed but is left
            out of the grand total and the exports); false unticks it. price is the
            unit price in the user's currency, 0 or more; clear_price=true removes it
            (price and clear_price together are refused). Omitted parameters stay as
            they are. Read the rows and their item_id from get_shopping_list.

            Fails, leaving the plan and the undo stack untouched, when item_id is not a
            row of the current list, price is negative or not a finite number, nothing
            is asked for, or the row already is as asked.

            ONE call is ONE undo step: a single Ctrl+Z restores the flag and the price.
            This is a write tool and requires the Agent API token.

            Args:
                item_id: The row's id, from get_shopping_list.
                excluded: True to mark the row as owned, false to unmark it.
                price: Unit price, 0 or more.
                clear_price: True to remove the row's price.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_shopping_item",
                    item_id=item_id,
                    excluded=excluded,
                    price=price,
                    clear_price=clear_price,
                )
            )
            return ShoppingItemResult(**result)
