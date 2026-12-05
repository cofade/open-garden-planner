"""Agent API result models for the plan-data tools (#821, ADR-084).

Task status, propagation dates, crop-rotation records, amendment preferences and the
shopping list. Their own module and their own models, so the shared
``WriteResult`` (and every other write tool's published output schema) stays
unchanged; ``core/agent/records_schema.py`` set the precedent (#820).

Qt-free and import-light: the operations (``ui/operations/plan_data.py``) and the
tools (``agent_api/tools/plan_data.py``) both read it.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class _Omitted:
    """The type of :data:`OMITTED`."""

    def __repr__(self) -> str:
        return "OMITTED"


#: "The caller did not say": the default of an operation parameter whose ``None`` is a
#: real answer. ``set_amendment_preferences(enabled_amendment_ids=None)`` means "enable
#: every amendment", so "leave the list alone" needs a value of its own. The tool maps
#: its own omission to this object; the object never reaches a published schema.
OMITTED = _Omitted()


class TaskStatusResult(BaseModel):
    """Result of ``set_task_status``."""

    action: Literal["set_task_status"] = Field(description="The mutation performed.")
    undo_description: str = Field(
        description="What one undo (Ctrl+Z, or the undo tool) reverses: the status change."
    )
    task_id: str = Field(description="The task's id, echoed back.")
    status: Literal["done", "snoozed", "dismissed", "open"] = Field(
        description="The status the task now has."
    )
    done_date: str | None = Field(
        description="ISO date stored with a done task (the plan's current day); else null."
    )
    snooze_until: str | None = Field(
        description="ISO date a snoozed task comes back on; else null."
    )


class PropagationDateOverride(BaseModel):
    """One stored propagation step date override (#1141)."""

    species_key: str = Field(description="Stored species key (trimmed and lower-cased).")
    step_id: str = Field(
        description="Propagation step: indoor_sow, germination, prick_out, harden_off or transplant."
    )
    start: str = Field(description="Stored ISO start date (YYYY-MM-DD).")
    end: str = Field(description="Stored ISO end date (YYYY-MM-DD).")


class PropagationDatesView(BaseModel):
    """Result of ``get_propagation_dates`` (#1141)."""

    species_key: str | None = Field(
        description="The species filter requested (normalised), or null when all species are listed."
    )
    overrides: list[PropagationDateOverride] = Field(
        description="Stored propagation date overrides, sorted by species_key and step order."
    )


class PropagationDatesResult(BaseModel):
    """Result of ``set_propagation_dates`` and ``reset_propagation_dates``."""

    action: Literal["set_propagation_dates", "reset_propagation_dates"] = Field(
        description="The mutation performed."
    )
    undo_description: str = Field(description="What one undo reverses.")
    species_key: str = Field(
        description="The species key as stored (trimmed and lower-cased)."
    )
    step_id: str = Field(description="The propagation step, echoed back.")
    start: str | None = Field(
        description="The stored ISO start date; null after a reset (calculated dates apply)."
    )
    end: str | None = Field(
        description="The stored ISO end date; null after a reset (calculated dates apply)."
    )


class PlantingRecordRow(BaseModel):
    """One crop-rotation record: what grew in a bed, in which year and season."""

    bed_id: str = Field(description="The bed's stable UUID.")
    bed_name: str | None = Field(
        description="The bed's name, or null when it has none or no longer exists."
    )
    year: int = Field(description="Calendar year of the planting.")
    season: str = Field(description="spring, summer, fall or winter.")
    species_name: str = Field(description="Scientific name of the crop (may be empty).")
    common_name: str = Field(description="Common name of the crop (may be empty).")
    family: str = Field(description="Botanical family, e.g. Solanaceae (may be empty).")
    nutrient_demand: str = Field(
        description="heavy, medium, light or fixer; empty when not recorded."
    )


class PlantingRecordsView(BaseModel):
    """Result of ``list_planting_records``."""

    bed_id: str | None = Field(
        description="The bed that was asked for, or null when every bed was listed."
    )
    records: list[PlantingRecordRow] = Field(
        description="Newest year first; within a year in season order spring to winter."
    )


class PlantingRecordsResult(BaseModel):
    """Result of ``set_planting_records``."""

    action: Literal["set_planting_records"] = Field(description="The mutation performed.")
    undo_description: str = Field(description="What one undo reverses.")
    bed_id: str = Field(description="The bed, as the plan stores its id.")
    removed: int = Field(description="How many records the bed had before.")
    added: int = Field(description="How many records the bed has now.")
    records: list[PlantingRecordRow] = Field(
        description="The bed's records now, in the order list_planting_records gives."
    )


class AmendmentRow(BaseModel):
    """One substance of the bundled amendment library."""

    amendment_id: str = Field(description="The substance's stable id.")
    name: str = Field(description="English display name.")
    group: Literal["organic", "mineral", "structural"] = Field(
        description="The section of the Amendment Plan dialog the substance is listed in."
    )
    organic: bool = Field(description="Whether the substance is organic.")
    enabled: bool = Field(description="Whether the plan currently allows it.")


class AmendmentPreferences(BaseModel):
    """Result of ``get_amendment_preferences``."""

    all_enabled: bool = Field(
        description="True when no allowlist is stored: every substance is allowed (the "
        "default of a new plan)."
    )
    enabled_amendment_ids: list[str] = Field(
        description="The ids of the substances the plan allows now (every id when "
        "all_enabled)."
    )
    prefer_organic: bool = Field(
        description="Whether the calculator prefers an organic substance on a tie."
    )
    amendments: list[AmendmentRow] = Field(
        description="The whole library, in the order of the Amendment Plan dialog."
    )


class AmendmentPreferencesResult(AmendmentPreferences):
    """Result of ``set_amendment_preferences``: the preferences now in force."""

    action: Literal["set_amendment_preferences"] = Field(description="The mutation performed.")
    undo_description: str = Field(description="What one undo reverses.")


class ShoppingRow(BaseModel):
    """One row of the Shopping List dialog."""

    item_id: str = Field(description="The row's stable id (plant:..., seed:..., amendment:...).")
    category: Literal["plants", "seeds", "materials"] = Field(
        description="The dialog's section."
    )
    name: str = Field(description="Display text in the user's current UI language.")
    quantity: float = Field(description="How many (or how much) the plan needs.")
    unit: str = Field(description="Unit text of the quantity (display text, translated).")
    size: str = Field(description="Size note of a plant row, or empty.")
    notes: str = Field(description="Extra text, e.g. the beds an amendment goes to.")
    price_each: float | None = Field(description="The unit price the user entered, or null.")
    total_cost: float | None = Field(description="price_each x quantity, or null.")
    excluded: bool = Field(
        description="True when the user ticked 'Have' (already owned): the row stays "
        "listed but is left out of totals and exports."
    )


class ShoppingListView(BaseModel):
    """Result of ``get_shopping_list``."""

    items: list[ShoppingRow] = Field(description="Plants, then seeds, then materials.")
    grand_total: float | None = Field(
        description="Sum of total_cost over the priced rows that are not excluded; null "
        "when no such row has a price."
    )


class ShoppingItemResult(BaseModel):
    """Result of ``set_shopping_item``."""

    action: Literal["set_shopping_item"] = Field(description="The mutation performed.")
    undo_description: str = Field(description="What one undo reverses.")
    item_id: str = Field(description="The row, echoed back.")
    excluded: bool = Field(description="Whether the row is marked as already owned now.")
    price_each: float | None = Field(description="The row's unit price now, or null.")
