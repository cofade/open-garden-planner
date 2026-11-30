"""``list_harvest_records`` / ``add_harvest_record`` / ``edit_harvest_record`` /
``delete_harvest_record`` (#820): one undo step each, the species derived as the dialog
derives it, the linked journal note kept in step, every refusal changing nothing."""

from __future__ import annotations

import datetime

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from open_garden_planner.core.harvest_units import UNIT_CHOICES, stored_unit_key
from open_garden_planner.core.object_types import ObjectType, get_translated_display_name
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.garden import (
    add_harvest_record,
    delete_harvest_record,
    edit_harvest_record,
    list_harvest_records,
)
from open_garden_planner.ui.operations.records import harvest_species_for_target
from tests.records_helpers import (
    PLAN_DATE,
    add_bed,
    add_plant,
    make_context,
    save_plan,
    write_image,
)

TOMATO = {"scientific_name": "Solanum lycopersicum", "common_name": "Tomato"}


#: "Today" for the record tools, pinned apart from the plan date: an add without a date
#: takes TODAY, as the dialogs do (package-2 review), not the plan date.
TODAY = datetime.date(2026, 11, 30)


@pytest.fixture(autouse=True)
def _pinned_today(monkeypatch: pytest.MonkeyPatch) -> None:
    from open_garden_planner.ui.operations import garden

    monkeypatch.setattr(garden, "_today", lambda: TODAY)


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    return make_context(qtbot)


def _add(ctx: OpContext, target: str, **over: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "target_id": target, "quantity": 2.0, "unit": "kg", "date": None, "quality": "",
        "notes": "", "photo_file": None,
    }
    args.update(over)
    return add_harvest_record(ctx, **args)


def _edit(ctx: OpContext, target: str, record_id: str, **over: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "target_id": target, "record_id": record_id, "quantity": None, "unit": None,
        "date": None, "quality": None, "notes": None, "photo_file": None, "remove_photo": False,
    }
    args.update(over)
    return edit_harvest_record(ctx, **args)


def _state(ctx: OpContext) -> tuple[Any, Any, int]:
    pm = ctx.project_manager
    return pm.harvest_logs, pm.garden_journal_notes, ctx.command_manager.undo_depth


def test_the_specs() -> None:
    assert OPERATIONS["list_harvest_records"].effect == "read"
    for name in ("add_harvest_record", "edit_harvest_record", "delete_harvest_record"):
        spec = OPERATIONS[name]
        assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
            "garden", "plan_write", "write_token", "one_step")


def test_add_is_one_undo_step_with_the_species_and_the_linked_note(ctx: OpContext) -> None:
    plant = add_plant(ctx, TOMATO)
    before = _state(ctx)
    result = _add(ctx, plant, quantity=2, unit="kg", quality="sweet", date="2026-06-01")
    assert result["action"] == "add_harvest_record"
    assert result["undo_description"] == "Add harvest entry"
    assert result["target_id"] == plant
    history = ctx.project_manager.get_harvest_history(plant)
    assert (history.species_key, history.species_name) == ("solanum lycopersicum", "Tomato")
    record = history.records[0]
    assert (record.id, record.quantity, record.unit, record.quality, record.date) == (
        result["record_id"], 2.0, "kg", "sweet", "2026-06-01")
    note = ctx.project_manager.get_journal_note(record.journal_note_id)
    assert note is not None and note.tags == ["harvest"] and "Tomato" in note.text
    assert ctx.command_manager.undo_depth == before[2] + 1
    ctx.command_manager.undo()
    assert _state(ctx) == before, "one undo removes the entry AND its journal note"
    ctx.command_manager.redo()
    assert ctx.project_manager.get_harvest_history(plant).records[0].id == result["record_id"]


def test_the_species_of_a_bed_falls_back_to_its_name_then_its_type(ctx: OpContext) -> None:
    named = add_bed(ctx)
    ctx.scene.find_item_by_id(UUID(named)).name = "South bed"
    unnamed = add_bed(ctx, ObjectType.GARDEN_BED)
    # the function is the dialog's own: the name it is handed, else the type's name
    assert harvest_species_for_target(ctx, named, "Dialog name") == ("", "Dialog name")
    assert harvest_species_for_target(ctx, unnamed, "") == (
        "", get_translated_display_name(ObjectType.GARDEN_BED))
    # the tool hands it the target's own name
    _add(ctx, named)
    assert ctx.project_manager.get_harvest_history(named).species_name == "South bed"


def test_the_date_defaults_to_today_and_a_second_entry_keeps_the_species(
    ctx: OpContext,
) -> None:
    plant = add_plant(ctx, TOMATO)
    _add(ctx, plant)
    _add(ctx, plant, quantity=1.5, unit="lb")
    history = ctx.project_manager.get_harvest_history(plant)
    assert [r.date for r in history.records] == [TODAY.isoformat()] * 2
    assert [r.unit for r in history.records] == ["kg", "lb"]
    assert history.species_name == "Tomato"


@pytest.mark.parametrize("unit", UNIT_CHOICES)
def test_every_offered_unit_is_stored_as_its_key(ctx: OpContext, unit: str) -> None:
    bed = add_bed(ctx)
    _add(ctx, bed, unit=unit)
    assert ctx.project_manager.get_harvest_history(bed).records[0].unit == unit


def test_a_custom_unit_is_kept_as_typed_and_the_dialog_uses_the_same_rule() -> None:
    assert stored_unit_key("crates") == "crates"
    assert stored_unit_key("  kg ") == "kg"
    assert stored_unit_key("Bund", "bunch") == "Bund"  # a typed label that is not the item's own
    assert stored_unit_key("bunch", "bunch") == "bunch"


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"quantity": 0}, "invalid_quantity"),
        ({"quantity": -1.0}, "invalid_quantity"),
        ({"quantity": float("nan")}, "invalid_quantity"),
        ({"quantity": float("inf")}, "invalid_quantity"),
        ({"quantity": True}, "invalid_quantity"),
        ({"quantity": "2"}, "invalid_quantity"),
        ({"unit": ""}, "empty_unit"),
        ({"unit": "   "}, "empty_unit"),
        ({"unit": 3}, "not_text"),
        ({"date": "yesterday"}, None),
        ({"quality": None}, "not_text"),
        ({"target_id": "x"}, "invalid_id"),
        ({"target_id": "00000000-0000-0000-0000-000000000000"}, "unknown_target"),
        ({"photo_file": "/nowhere/x.png"}, "plan_not_saved"),
    ],
)
def test_add_refusals_change_nothing(ctx: OpContext, over: dict[str, Any], code: str | None) -> None:
    bed = add_bed(ctx)
    before = _state(ctx)
    target = over.pop("target_id", bed)
    with pytest.raises(ValueError) as refused:
        _add(ctx, target, **over)
    if code is not None:
        assert isinstance(refused.value, OperationRefused) and refused.value.code == code
    assert _state(ctx) == before


def test_a_shape_that_is_neither_bed_nor_plant_is_refused(ctx: OpContext) -> None:
    shed = add_bed(ctx, ObjectType.GENERIC_RECTANGLE)
    with pytest.raises(OperationRefused) as refused:
        _add(ctx, shed)
    assert refused.value.code == "not_a_record_target"


def test_a_photo_goes_to_harvest_photos_and_a_refusal_leaves_no_file(
    ctx: OpContext, tmp_path: Path
) -> None:
    bed = add_bed(ctx)
    folder = save_plan(ctx, tmp_path / "plan")
    folder.mkdir()
    image = write_image(tmp_path / "crop.png")
    with pytest.raises(OperationRefused):
        _add(ctx, bed, quantity=0, photo_file=str(image))
    assert not (folder / "harvest_photos").exists()
    _add(ctx, bed, photo_file=str(image))
    stored = ctx.project_manager.get_harvest_history(bed).records[0].photo_path
    assert stored and stored.startswith("harvest_photos/") and (folder / stored).is_file()


def test_edit_changes_the_given_fields_and_the_note_in_one_step(ctx: OpContext) -> None:
    plant = add_plant(ctx, TOMATO)
    added = _add(ctx, plant, quantity=2, date="2026-06-01", notes="keep")
    before = _state(ctx)
    result = _edit(ctx, plant, added["record_id"], quantity=3.5, date="2026-06-02")
    assert result["undo_description"] == "Edit harvest entry"
    assert ctx.command_manager.undo_depth == before[2] + 1
    record = ctx.project_manager.get_harvest_history(plant).records[0]
    assert (record.quantity, record.date, record.notes, record.unit) == (3.5, "2026-06-02", "keep", "kg")
    note = ctx.project_manager.get_journal_note(record.journal_note_id)
    assert note.date == "2026-06-02" and "3.5" in note.text
    ctx.command_manager.undo()
    assert _state(ctx) == before


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({}, "nothing_to_change"),
        ({"quantity": 2.0}, "unchanged"),
        ({"quantity": 2.0, "unit": "kg", "notes": ""}, "unchanged"),
        ({"quantity": 0}, "invalid_quantity"),
        ({"unit": ""}, "empty_unit"),
        ({"date": "x"}, None),
        ({"remove_photo": True}, "no_photo"),
        ({"remove_photo": True, "photo_file": "/x.png"}, "photo_conflict"),
    ],
)
def test_edit_refusals_change_nothing(ctx: OpContext, over: dict[str, Any], code: str | None) -> None:
    bed = add_bed(ctx)
    added = _add(ctx, bed)
    before = _state(ctx)
    with pytest.raises(ValueError) as refused:
        _edit(ctx, bed, added["record_id"], **over)
    if code is not None:
        assert refused.value.code == code  # type: ignore[attr-defined]
    assert _state(ctx) == before


def test_edit_and_delete_of_a_missing_entry_are_refused(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    _add(ctx, bed)
    before = _state(ctx)
    for call in (lambda: _edit(ctx, bed, "nope", quantity=3),
                 lambda: delete_harvest_record(ctx, target_id=bed, record_id="nope")):
        with pytest.raises(OperationRefused) as refused:
            call()
        assert refused.value.code == "record_not_found"
    assert _state(ctx) == before


def test_deleting_the_last_entry_drops_the_history_and_the_note_and_undo_restores_both(
    ctx: OpContext,
) -> None:
    plant = add_plant(ctx, TOMATO)
    added = _add(ctx, plant)
    other = _add(ctx, add_plant(ctx))
    notes_before = ctx.project_manager.garden_journal_notes
    assert len(notes_before) == 2
    before = _state(ctx)
    result = delete_harvest_record(ctx, target_id=plant, record_id=added["record_id"])
    assert result["undo_description"] == "Delete harvest entry"
    assert plant not in ctx.project_manager.harvest_logs
    assert len(ctx.project_manager.garden_journal_notes) == 1
    assert other["record_id"]
    ctx.command_manager.undo()
    assert _state(ctx) == before


def test_list_is_newest_first_with_the_cached_species(ctx: OpContext) -> None:
    plant = add_plant(ctx, TOMATO)
    bed = add_bed(ctx)
    _add(ctx, plant, date="2026-05-01")
    _add(ctx, plant, date="2026-06-01", quantity=4)
    _add(ctx, bed, date="2026-07-01", unit="pcs")
    everything = list_harvest_records(ctx, target_id=None)
    assert [r["date"] for r in everything["records"]] == ["2026-07-01", "2026-06-01", "2026-05-01"]
    one = list_harvest_records(ctx, target_id=plant)
    assert {r["species_name"] for r in one["records"]} == {"Tomato"}
    assert one["records"][0]["journal_note_id"]
    with pytest.raises(OperationRefused):
        list_harvest_records(ctx, target_id="00000000-0000-0000-0000-000000000000")


def test_save_and_reload_keeps_the_entries_and_their_notes(ctx: OpContext, tmp_path: Path) -> None:
    from open_garden_planner.core.project import ProjectManager

    plant = add_plant(ctx, TOMATO)
    added = _add(ctx, plant, quantity=2.5, unit="bunch", quality="fine")
    path = tmp_path / "plan.ogp"
    ctx.project_manager.save(ctx.scene, path)
    reloaded = ProjectManager()
    reloaded.load(ctx.scene, path)
    history = reloaded.get_harvest_history(plant)
    record = history.records[0]
    assert (record.id, record.quantity, record.unit, record.quality) == (
        added["record_id"], 2.5, "bunch", "fine")
    assert history.species_name == "Tomato"
    assert reloaded.get_journal_note(record.journal_note_id) is not None


def test_edit_refuses_an_empty_date(ctx: OpContext) -> None:
    plant = add_plant(ctx, TOMATO)
    record_id = _add(ctx, plant)["record_id"]
    before = (ctx.project_manager.harvest_logs, ctx.command_manager.undo_depth)
    with pytest.raises(OperationRefused) as refused:
        _edit(ctx, plant, record_id, date="")
    assert refused.value.code == "empty_date"
    assert (ctx.project_manager.harvest_logs, ctx.command_manager.undo_depth) == before


@pytest.mark.parametrize("ui_labels", ["en", "de"])
def test_an_agent_unit_maps_to_one_key_whatever_the_ui_language(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch, ui_labels: str
) -> None:
    """The agent's unit is read without the UI language (package-2 review): its canonical
    keys (also the English labels) map to themselves in any case; a word in another
    language is custom text, stored as typed under every UI language."""
    from open_garden_planner.core import harvest_units

    german = {"pcs": "Stk.", "bunch": "Bund"}
    if ui_labels == "de":
        monkeypatch.setattr(harvest_units, "harvest_unit_label",
                            lambda unit: german.get(unit, unit))
    plant = add_plant(ctx, TOMATO)
    for given, stored in (("bunch", "bunch"), ("Bunch", "bunch"), ("PCS", "pcs"),
                          ("Bund", "Bund"), ("crates", "crates")):
        _add(ctx, plant, unit=given)
        assert ctx.project_manager.get_harvest_history(plant).records[-1].unit == stored, given
