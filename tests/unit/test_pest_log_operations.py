"""``list_pest_logs`` / ``add_pest_log`` / ``edit_pest_log`` / ``delete_pest_log`` (#820).

Each write is ONE undo step that one undo restores exactly; each refusal leaves the
plan, the undo stack and the disk untouched.
"""

from __future__ import annotations

import datetime

from pathlib import Path
from typing import Any

import pytest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.models.pest_log import ENTRY_TYPES, SEVERITIES, PestLogRecord
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.garden import (
    add_pest_log,
    delete_pest_log,
    edit_pest_log,
    list_pest_logs,
)
from tests.records_helpers import (
    PLAN_DATE,
    add_bed,
    add_plant,
    make_context,
    save_plan,
    write_image,
)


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
        "target_id": target, "name": "Aphids", "entry_type": "pest", "severity": "low",
        "date": None, "treatment": "", "notes": "", "resolved": False, "photo_file": None,
    }
    args.update(over)
    return add_pest_log(ctx, **args)


def _edit(ctx: OpContext, target: str, record_id: str, **over: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "target_id": target, "record_id": record_id, "name": None, "entry_type": None,
        "severity": None, "date": None, "treatment": None, "notes": None, "resolved": None,
        "photo_file": None, "remove_photo": False,
    }
    args.update(over)
    return edit_pest_log(ctx, **args)


def _state(ctx: OpContext) -> tuple[Any, int]:
    return ctx.project_manager.pest_logs, ctx.command_manager.undo_depth


def test_the_specs() -> None:
    for name, effect in (("list_pest_logs", "read"), ("add_pest_log", "plan_write"),
                         ("edit_pest_log", "plan_write"), ("delete_pest_log", "plan_write")):
        spec = OPERATIONS[name]
        assert (spec.domain, spec.effect) == ("garden", effect)
    assert OPERATIONS["add_pest_log"].gate == "write_token"
    assert OPERATIONS["add_pest_log"].undo == "one_step"
    assert OPERATIONS["list_pest_logs"].undo == "not_undoable"


def test_the_fixed_choices_are_the_dialogs_combo_values(qtbot: Any) -> None:
    from open_garden_planner.ui.dialogs.pest_log_dialog import PestLogDialog

    dialog = PestLogDialog()
    qtbot.addWidget(dialog)
    types = tuple(dialog._type_combo.itemData(i) for i in range(dialog._type_combo.count()))
    levels = tuple(dialog._severity_combo.itemData(i) for i in range(dialog._severity_combo.count()))
    assert types == ENTRY_TYPES
    assert levels == SEVERITIES


@pytest.mark.parametrize(
    "object_type",
    [ObjectType.GARDEN_BED, ObjectType.RAISED_BED, ObjectType.CONTAINER, ObjectType.TRELLIS],
)
def test_add_on_every_kind_of_bed_is_one_undo_step(ctx: OpContext, object_type: ObjectType) -> None:
    target = add_bed(ctx, object_type)
    before, depth = _state(ctx)
    result = _add(ctx, target, name="  Aphids ", severity="medium", entry_type="pest",
                  treatment="Neem", notes="north end", resolved=True, date="2026-05-01")
    assert result["action"] == "add_pest_log"
    assert result["target_id"] == target
    assert result["undo_description"] == "Add pest/disease log"
    assert ctx.command_manager.undo_depth == depth + 1
    stored = ctx.project_manager.get_pest_log_history(target).records
    assert [(r.id, r.name, r.severity, r.treatment, r.notes, r.resolved, r.date) for r in stored] == [
        (result["record_id"], "Aphids", "medium", "Neem", "north end", True, "2026-05-01")
    ]
    ctx.command_manager.undo()
    assert ctx.project_manager.pest_logs == before
    ctx.command_manager.redo()
    assert ctx.project_manager.get_pest_log_history(target).records[0].id == result["record_id"]


def test_add_on_a_plant_defaults_the_date_to_today_as_the_dialog_does(ctx: OpContext) -> None:
    target = add_plant(ctx)
    _add(ctx, target, entry_type="disease")
    record = ctx.project_manager.get_pest_log_history(target).records[0]
    assert record.date == TODAY.isoformat() != PLAN_DATE.isoformat()
    assert record.entry_type == "disease"


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"name": ""}, "empty_name"),
        ({"name": "   "}, "empty_name"),
        ({"entry_type": "weed"}, "unknown_entry_type"),
        ({"severity": "severe"}, "unknown_severity"),
        ({"date": "May 1st"}, None),
        ({"date": "2026-13-40"}, None),
        ({"resolved": "yes"}, "not_a_flag"),
        ({"notes": 5}, "not_text"),
        ({"target_id": "not-a-uuid"}, "invalid_id"),
        ({"target_id": "00000000-0000-0000-0000-000000000000"}, "unknown_target"),
        ({"photo_file": "relative.png"}, "plan_not_saved"),
    ],
)
def test_add_refusals_change_nothing(ctx: OpContext, over: dict[str, Any], code: str | None) -> None:
    bed = add_bed(ctx)
    over = {"target_id": bed} | over
    before = _state(ctx)
    with pytest.raises(ValueError) as refused:
        _add(ctx, over.pop("target_id"), **over)
    if code is not None:
        assert isinstance(refused.value, OperationRefused)
        assert refused.value.code == code
    assert _state(ctx) == before


def test_a_shape_that_is_neither_bed_nor_plant_is_refused(ctx: OpContext) -> None:
    shed = add_bed(ctx, ObjectType.GENERIC_RECTANGLE)
    before = _state(ctx)
    with pytest.raises(OperationRefused) as refused:
        _add(ctx, shed)
    assert refused.value.code == "not_a_record_target"
    assert _state(ctx) == before


def test_a_photo_is_copied_next_to_the_saved_plan(ctx: OpContext, tmp_path: Path) -> None:
    bed = add_bed(ctx)
    folder = save_plan(ctx, tmp_path / "plan")
    folder.mkdir()
    image = write_image(tmp_path / "leaf.png")
    result = _add(ctx, bed, photo_file=str(image))
    stored = ctx.project_manager.get_pest_log_history(bed).records[0].photo_path
    assert stored is not None
    assert stored.startswith("pest_photos/") and stored.endswith("_leaf.png")
    assert (folder / stored).is_file()
    assert result["record_id"]


@pytest.mark.parametrize("bad", ["missing", "text", "notimage"])
def test_a_refused_photo_leaves_no_file_and_no_step(ctx: OpContext, tmp_path: Path, bad: str) -> None:
    bed = add_bed(ctx)
    folder = save_plan(ctx, tmp_path / "plan")
    folder.mkdir()
    text = tmp_path / "notes.txt"
    text.write_text("hello", encoding="utf-8")
    fake = tmp_path / "fake.png"
    fake.write_text("not a png", encoding="utf-8")
    photo = {"missing": str(tmp_path / "gone.png"), "text": str(text), "notimage": str(fake)}[bad]
    before = _state(ctx)
    with pytest.raises(OperationRefused):
        _add(ctx, bed, photo_file=photo)
    assert _state(ctx) == before
    assert not (folder / "pest_photos").exists()


def test_a_name_refusal_does_not_copy_the_photo(ctx: OpContext, tmp_path: Path) -> None:
    bed = add_bed(ctx)
    folder = save_plan(ctx, tmp_path / "plan")
    folder.mkdir()
    image = write_image(tmp_path / "leaf.png")
    with pytest.raises(OperationRefused):
        _add(ctx, bed, name="", photo_file=str(image))
    assert not (folder / "pest_photos").exists()


def test_edit_changes_only_the_given_fields_in_one_step(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    added = _add(ctx, bed, treatment="Neem", notes="a", date="2026-05-01")
    before, depth = _state(ctx)
    result = _edit(ctx, bed, added["record_id"], resolved=True)
    assert result["action"] == "edit_pest_log"
    assert result["undo_description"] == "Edit pest/disease log"
    assert ctx.command_manager.undo_depth == depth + 1
    record = ctx.project_manager.get_pest_log_history(bed).records[0]
    assert (record.id, record.resolved, record.treatment, record.notes, record.name) == (
        added["record_id"], True, "Neem", "a", "Aphids")
    ctx.command_manager.undo()
    assert ctx.project_manager.pest_logs == before


def test_edit_can_clear_a_text_field_and_change_every_field(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    added = _add(ctx, bed, treatment="Neem", notes="a")
    _edit(ctx, bed, added["record_id"], name="Mildew", entry_type="disease", severity="high",
          date="2026-07-01", treatment="", notes="b", resolved=True)
    record = ctx.project_manager.get_pest_log_history(bed).records[0]
    assert (record.name, record.entry_type, record.severity, record.date, record.treatment,
            record.notes, record.resolved) == ("Mildew", "disease", "high", "2026-07-01", "", "b", True)


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({}, "nothing_to_change"),
        ({"resolved": False}, "unchanged"),
        ({"name": "Aphids", "severity": "low"}, "unchanged"),
        ({"name": ""}, "empty_name"),
        ({"severity": "extreme"}, "unknown_severity"),
        ({"entry_type": "x"}, "unknown_entry_type"),
        ({"date": "nope"}, None),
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
    for call in (lambda: _edit(ctx, bed, "nope", resolved=True),
                 lambda: delete_pest_log(ctx, target_id=bed, record_id="nope"),
                 lambda: delete_pest_log(ctx, target_id=add_bed(ctx), record_id="nope")):
        with pytest.raises(OperationRefused) as refused:
            call()
        assert refused.value.code == "record_not_found"
    assert ctx.project_manager.pest_logs == before[0]
    assert ctx.command_manager.undo_depth == before[1]


def test_a_photo_can_be_replaced_and_removed(ctx: OpContext, tmp_path: Path) -> None:
    bed = add_bed(ctx)
    folder = save_plan(ctx, tmp_path / "plan")
    folder.mkdir()
    first = write_image(tmp_path / "a.png")
    second = write_image(tmp_path / "b.png")
    added = _add(ctx, bed, photo_file=str(first))
    _edit(ctx, bed, added["record_id"], photo_file=str(second))
    record = ctx.project_manager.get_pest_log_history(bed).records[0]
    assert record.photo_path is not None and record.photo_path.endswith("_b.png")
    _edit(ctx, bed, added["record_id"], remove_photo=True)
    assert ctx.project_manager.get_pest_log_history(bed).records[0].photo_path is None
    ctx.command_manager.undo()
    assert ctx.project_manager.get_pest_log_history(bed).records[0].photo_path == record.photo_path


def test_delete_is_one_undo_step_and_keeps_an_empty_history(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    first = _add(ctx, bed, name="A", date="2026-05-01")
    _add(ctx, bed, name="B", date="2026-05-02")
    before, depth = _state(ctx)
    result = delete_pest_log(ctx, target_id=bed.upper(), record_id=first["record_id"])
    assert result["action"] == "delete_pest_log"
    assert result["undo_description"] == "Delete pest/disease log"
    assert ctx.command_manager.undo_depth == depth + 1
    assert [r.name for r in ctx.project_manager.get_pest_log_history(bed).records] == ["B"]
    ctx.command_manager.undo()
    assert ctx.project_manager.pest_logs == before


def test_list_is_newest_first_and_knows_the_target_name(ctx: OpContext) -> None:
    named = add_bed(ctx)
    ctx.scene.find_item_by_id(__import__("uuid").UUID(named)).name = "South bed"
    plant = add_plant(ctx)
    _add(ctx, named, name="Old", date="2026-04-01")
    _add(ctx, named, name="New", date="2026-06-01")
    _add(ctx, plant, name="Newest", date="2026-06-02")
    everything = list_pest_logs(ctx, target_id=None)
    assert everything["target_id"] is None
    assert [r["name"] for r in everything["records"]] == ["Newest", "New", "Old"]
    one = list_pest_logs(ctx, target_id=named)
    assert [r["name"] for r in one["records"]] == ["New", "Old"]
    assert {r["target_name"] for r in one["records"]} == {"South bed"}


def test_list_of_an_unknown_id_is_refused_but_a_deleted_plants_entries_stay_readable(
    ctx: OpContext,
) -> None:
    plant = add_plant(ctx)
    _add(ctx, plant)
    ctx.scene.removeItem(ctx.scene.find_item_by_id(__import__("uuid").UUID(plant)))
    assert len(list_pest_logs(ctx, target_id=plant)["records"]) == 1
    with pytest.raises(OperationRefused) as refused:
        list_pest_logs(ctx, target_id="00000000-0000-0000-0000-000000000000")
    assert refused.value.code == "unknown_target"
    with pytest.raises(OperationRefused):
        list_pest_logs(ctx, target_id="x")


def test_save_and_reload_keeps_the_entries(ctx: OpContext, tmp_path: Path) -> None:
    from open_garden_planner.core.project import ProjectManager

    bed = add_bed(ctx)
    added = _add(ctx, bed, name="Mildew", entry_type="disease", severity="high", resolved=True)
    path = tmp_path / "plan.ogp"
    ctx.project_manager.save(ctx.scene, path)
    reloaded = ProjectManager()
    reloaded.load(ctx.scene, path)
    record = reloaded.get_pest_log_history(bed).records[0]
    assert isinstance(record, PestLogRecord)
    assert (record.id, record.name, record.entry_type, record.severity, record.resolved) == (
        added["record_id"], "Mildew", "disease", "high", True)


def test_edit_refuses_an_empty_date(ctx: OpContext) -> None:
    """``date=""`` on an edit used to become the plan date silently (package-2 review)."""
    target = add_plant(ctx)
    record_id = _add(ctx, target)["record_id"]
    before = _state(ctx)
    with pytest.raises(OperationRefused) as refused:
        _edit(ctx, target, record_id, date="")
    assert refused.value.code == "empty_date"
    assert _state(ctx) == before
