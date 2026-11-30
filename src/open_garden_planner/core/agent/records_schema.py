"""Agent API shapes for the garden records: soil tests, pest and disease logs, harvests
and journal notes (#820, ADR-084).

Like ``schema.py`` these are a contract for agents, decoupled from the ``.ogp`` format.
Field descriptions are English on purpose (agents read them). Every machine value
(``entry_type``, ``severity``, ``unit``, ``soil_texture``, ``mode``) is a stable English
key, never a translated label.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class RecordWriteResult(BaseModel):
    """Outcome of a write on a soil, pest, harvest or journal record."""

    action: str = Field(
        description="The tool that ran, for example 'add_pest_log' or 'delete_soil_test'."
    )
    undo_description: str = Field(
        description="The label of the ONE undo step the call pushed (the command's own "
        "label, in the user's language), for example 'Add pest/disease log'."
    )
    record_id: str = Field(
        description="Id of the record the call added, changed or deleted. For the journal "
        "tools it is the note id."
    )
    target_id: str | None = Field(
        default=None,
        description="Id of the bed or plant the record belongs to; 'global' for the "
        "plan-wide soil test; null for a journal note (a note belongs to no object).",
    )
    pin_id: str | None = Field(
        default=None,
        description="Journal tools only: the id of the note's pin on the canvas, the id "
        "move_object and set_object_position take. Null for every other record.",
    )


class PestLogEntry(BaseModel):
    """One pest or disease entry."""

    record_id: str = Field(description="Stable id of the entry; edit and delete take it.")
    target_id: str = Field(description="Id of the bed or plant the entry was logged on.")
    target_name: str = Field(
        description="That object's name if it is still in the plan and has one, else ''."
    )
    date: str = Field(description="ISO date 'YYYY-MM-DD'.")
    entry_type: str = Field(description="'pest' or 'disease'.")
    name: str = Field(description="What it is, for example 'Aphids' or 'Powdery mildew'.")
    severity: str = Field(description="'low', 'medium' or 'high'.")
    treatment: str = Field(description="The treatment applied, or ''.")
    notes: str = Field(description="Free text, or ''.")
    photo_path: str | None = Field(
        default=None,
        description="The attached photo, relative to the plan's folder, or null.",
    )
    resolved: bool = Field(description="True once the issue is resolved.")


class PestLogListView(BaseModel):
    """Pest and disease entries, newest first."""

    target_id: str | None = Field(
        description="The target the list was asked for; null for the whole plan."
    )
    records: list[PestLogEntry] = Field(description="Newest first (date, then insertion).")


class HarvestEntry(BaseModel):
    """One harvest entry."""

    record_id: str = Field(description="Stable id of the entry; edit and delete take it.")
    target_id: str = Field(description="Id of the bed or plant the harvest was logged on.")
    target_name: str = Field(
        description="That object's name if it is still in the plan and has one, else ''."
    )
    species_key: str = Field(
        description="The species key cached when the first entry was logged on the target "
        "(the key the yield totals group by), or ''."
    )
    species_name: str = Field(description="The species name cached with it, or ''.")
    date: str = Field(description="ISO date 'YYYY-MM-DD'.")
    quantity: float = Field(description="Amount harvested, 0 or more.")
    unit: str = Field(
        description="The stable unit key as stored ('kg', 'g', 'lb', 'oz', 'pcs', 'bunch', "
        "'L' or custom text). Totals never add two different units."
    )
    quality: str = Field(description="Free text, or ''.")
    notes: str = Field(description="Free text, or ''.")
    photo_path: str | None = Field(
        default=None,
        description="The attached photo, relative to the plan's folder, or null.",
    )
    journal_note_id: str | None = Field(
        default=None,
        description="Id of the pin-less journal note the app keeps for this harvest, or null.",
    )


class HarvestListView(BaseModel):
    """Harvest entries, newest first."""

    target_id: str | None = Field(
        description="The target the list was asked for; null for the whole plan."
    )
    records: list[HarvestEntry] = Field(description="Newest first (date, then insertion).")


class SoilTestEntry(BaseModel):
    """One soil test."""

    record_id: str = Field(description="Stable id of the test; edit and delete take it.")
    date: str = Field(description="ISO date 'YYYY-MM-DD'.")
    mode: str = Field(
        description="'kit' (Rapitest categorical readings) or 'lab' (ppm values). "
        "edit_soil_test refuses a 'lab' test."
    )
    ph: float | None = Field(default=None, description="Measured pH, or null if not entered.")
    n_level: int | None = Field(default=None, description="Nitrogen kit level 0-4, or null.")
    p_level: int | None = Field(default=None, description="Phosphorus kit level 0-4, or null.")
    k_level: int | None = Field(default=None, description="Potassium kit level 1-4, or null.")
    ca_level: int | None = Field(default=None, description="Calcium kit level 0-2, or null.")
    mg_level: int | None = Field(default=None, description="Magnesium kit level 0-2, or null.")
    s_level: int | None = Field(default=None, description="Sulfur kit level 0-2, or null.")
    soil_texture: str | None = Field(
        default=None,
        description="'sandy', 'loamy', 'clayey' or 'compacted', or null if unknown.",
    )
    notes: str = Field(description="Free text, or ''.")
    n_ppm: float | None = Field(default=None, description="Lab nitrogen in ppm, or null.")
    p_ppm: float | None = Field(default=None, description="Lab phosphorus in ppm, or null.")
    k_ppm: float | None = Field(default=None, description="Lab potassium in ppm, or null.")
    ca_ppm: float | None = Field(default=None, description="Lab calcium in ppm, or null.")
    mg_ppm: float | None = Field(default=None, description="Lab magnesium in ppm, or null.")
    s_ppm: float | None = Field(default=None, description="Lab sulfur in ppm, or null.")


class SoilTestListView(BaseModel):
    """The soil tests of one bed or of the plan-wide default, newest first."""

    bed_id: str | None = Field(
        description="The bed asked for; null for the plan-wide default."
    )
    is_plan_default: bool = Field(
        description="True when these are the plan-wide default tests."
    )
    records: list[SoilTestEntry] = Field(description="Newest first (date, then insertion).")


class JournalNoteEntry(BaseModel):
    """One garden journal note."""

    note_id: str = Field(description="Stable id of the note; edit_journal_note takes it.")
    date: str = Field(description="ISO date 'YYYY-MM-DD'.")
    text: str = Field(description="The note's text.")
    tags: list[str] = Field(
        description="Tags; the app tags the pin-less note of a harvest entry 'harvest'."
    )
    photo_path: str | None = Field(
        default=None,
        description="The attached photo, relative to the plan's folder, or null.",
    )
    has_pin: bool = Field(
        description="False for a note without a pin: the one the app keeps for a harvest "
        "entry. It is edited and deleted through its harvest entry."
    )
    pin_id: str | None = Field(
        default=None,
        description="The pin's object id (what move_object takes), or null without a pin.",
    )
    x: float | None = Field(
        default=None,
        description="The pin's CURRENT x in scene cm (east is larger), or null without a pin.",
    )
    y: float | None = Field(
        default=None,
        description="The pin's CURRENT y in scene cm (north is larger), or null without a pin.",
    )


class JournalNoteListView(BaseModel):
    """Every journal note, newest first."""

    notes: list[JournalNoteEntry] = Field(description="Newest first (date, then insertion).")
