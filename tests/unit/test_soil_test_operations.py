"""``list_soil_tests`` / ``edit_soil_test`` / ``delete_soil_test`` (#820), and the shared
soil record helpers the Soil Test dialog calls (a lab test included)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.models.soil_test import SoilTestRecord
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.garden import (
    delete_soil_test,
    edit_soil_test,
    list_soil_tests,
    record_soil_test,
)
from open_garden_planner.ui.operations.records import add_soil_record, edit_soil_record
from tests.records_helpers import add_bed, make_context


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    context = make_context(qtbot)
    # the view's refresh hooks are real; the calendar and Tasks tab are counting stand-ins
    return context


def _record(ctx: OpContext, bed: str | None, **over: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "bed_id": bed, "ph": 6.5, "n_level": 2, "p_level": None, "k_level": None,
        "ca_level": None, "mg_level": None, "s_level": None, "soil_texture": None,
        "test_date": "2026-04-01", "notes": None,
    }
    args.update(over)
    return record_soil_test(ctx, **args)


def _edit(ctx: OpContext, record_id: str, bed: str | None, **over: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "record_id": record_id, "bed_id": bed, "ph": 6.5, "n_level": 2, "p_level": None,
        "k_level": None, "ca_level": None, "mg_level": None, "s_level": None,
        "soil_texture": None, "test_date": None, "notes": None,
    }
    args.update(over)
    return edit_soil_test(ctx, **args)


def _first_id(ctx: OpContext, target: str) -> str:
    return str(ctx.soil_service.get_history(target).records[0].id)


def _state(ctx: OpContext) -> tuple[Any, int]:
    return ctx.project_manager.soil_tests, ctx.command_manager.undo_depth


def test_the_specs() -> None:
    assert OPERATIONS["list_soil_tests"].effect == "read"
    for name in ("edit_soil_test", "delete_soil_test"):
        spec = OPERATIONS[name]
        assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
            "garden", "plan_write", "write_token", "one_step")


def test_the_existing_record_tool_keeps_its_result_and_its_refreshes(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    result = _record(ctx, bed)
    # the command's own label, as get_history shows it (dogfood I: it said "Remove soil
    # test" for an add, a hard-coded string from the pre-#820 path)
    assert (result["action"], result["undo_description"]) == ("record_soil_test", "Add soil test")
    assert result["undo_description"] == ctx.command_manager.undo_description
    assert (ctx.refreshes.calendar, ctx.refreshes.tasks) == (1, 1)  # type: ignore[attr-defined]


def test_list_is_newest_first_per_bed_and_for_the_plan_default(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    _record(ctx, bed, test_date="2026-03-01", ph=6.0)
    _record(ctx, bed, test_date="2026-05-01", ph=7.0)
    _record(ctx, None, test_date="2026-02-01", ph=5.5)
    listed = list_soil_tests(ctx, bed_id=bed)
    assert listed["bed_id"] == bed and listed["is_plan_default"] is False
    assert [r["ph"] for r in listed["records"]] == [7.0, 6.0]
    assert {r["mode"] for r in listed["records"]} == {"kit"}
    default = list_soil_tests(ctx, bed_id=None)
    assert default["bed_id"] is None and default["is_plan_default"] is True
    assert [r["ph"] for r in default["records"]] == [5.5]


@pytest.mark.parametrize("make", [
    lambda _ctx: "00000000-0000-0000-0000-000000000000",
    lambda ctx: add_bed(ctx, ObjectType.TRELLIS),
    lambda ctx: add_bed(ctx, ObjectType.GENERIC_RECTANGLE),
    lambda _ctx: "not-an-id",
])
def test_list_refuses_an_unknown_or_soil_less_object(ctx: OpContext, make: Any) -> None:
    with pytest.raises(ValueError):
        list_soil_tests(ctx, bed_id=make(ctx))


def test_edit_replaces_the_readings_in_one_undo_step_and_keeps_id_and_date(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    _record(ctx, bed, ph=6.5, n_level=2, p_level=3, soil_texture="loamy", notes="first")
    record_id = _first_id(ctx, bed)
    before = _state(ctx)
    calendar, tasks = ctx.refreshes.calendar, ctx.refreshes.tasks  # type: ignore[attr-defined]
    result = _edit(ctx, record_id, bed, ph=7.1, n_level=1)
    assert result["action"] == "edit_soil_test"
    assert result["undo_description"] == "Edit soil test"
    assert (result["record_id"], result["target_id"]) == (record_id, bed)
    assert ctx.command_manager.undo_depth == before[1] + 1
    record = ctx.soil_service.get_history(bed).records[0]
    assert (record.id, record.date, record.ph, record.n_level) == (record_id, "2026-04-01", 7.1, 1)
    assert (record.p_level, record.soil_texture, record.notes) == (None, None, "")  # cleared
    assert (ctx.refreshes.calendar, ctx.refreshes.tasks) == (calendar + 1, tasks + 1)  # type: ignore[attr-defined]
    ctx.command_manager.undo()
    assert _state(ctx) == before


def test_edit_with_a_new_date_moves_the_date(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    _record(ctx, bed)
    _edit(ctx, _first_id(ctx, bed), bed, test_date="2026-04-15", soil_texture="clayey")
    record = ctx.soil_service.get_history(bed).records[0]
    assert (record.date, record.soil_texture) == ("2026-04-15", "clayey")


def test_edit_of_the_plan_default_test(ctx: OpContext) -> None:
    _record(ctx, None)
    result = _edit(ctx, _first_id(ctx, "global"), None, ph=6.8)
    assert result["target_id"] == "global"
    assert ctx.soil_service.get_history("global").records[0].ph == 6.8


def test_edit_refuses_a_lab_test_and_keeps_its_ppm(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    lab = SoilTestRecord(date="2026-04-01", ph=6.0, n_level=2, n_ppm=40.0, mode="lab")
    add_soil_record(ctx, bed, lab)
    before = _state(ctx)
    with pytest.raises(OperationRefused) as refused:
        _edit(ctx, lab.id, bed, ph=7.0)
    assert refused.value.code == "lab_record"
    assert "laboratory" in str(refused.value)
    assert _state(ctx) == before


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"n_level": 40}, "outside the Rapitest kit scale (0-4)"),
        ({"k_level": 5}, "outside the Rapitest kit scale (0-4)"),
        ({"ph": 15.0}, "outside 0.0-14.0"),
        ({"soil_texture": "swampy"}, "is not one of sandy"),
        ({"test_date": "2999-01-01"}, "is in the future"),
        ({"test_date": "April"}, "is not an ISO date"),
        ({"ph": None, "n_level": None}, "no readings is noise"),
        ({"ph": 6.5, "n_level": 2}, None),  # equals the stored record: unchanged
    ],
)
def test_edit_refusals_change_nothing(ctx: OpContext, over: dict[str, Any], message: str | None) -> None:
    bed = add_bed(ctx)
    _record(ctx, bed)
    record_id = _first_id(ctx, bed)
    before = _state(ctx)
    with pytest.raises(ValueError) as refused:
        _edit(ctx, record_id, bed, **over)
    if message is None:
        assert refused.value.code == "unchanged"  # type: ignore[attr-defined]
    else:
        assert message in str(refused.value)
    assert _state(ctx) == before


def test_edit_and_delete_refuse_a_missing_record_and_a_wrong_bed(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    other = add_bed(ctx)
    _record(ctx, bed)
    record_id = _first_id(ctx, bed)
    before = _state(ctx)
    for call in (lambda: _edit(ctx, "nope", bed),
                 lambda: delete_soil_test(ctx, record_id="nope", bed_id=bed),
                 lambda: delete_soil_test(ctx, record_id=record_id, bed_id=other),
                 lambda: delete_soil_test(ctx, record_id=record_id, bed_id=None)):
        with pytest.raises(OperationRefused) as refused:
            call()
        assert refused.value.code == "record_not_found"
    assert _state(ctx) == before


def test_delete_is_one_undo_step_and_refreshes(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    _record(ctx, bed, test_date="2026-03-01")
    _record(ctx, bed, test_date="2026-04-01", ph=7.0)
    record_id = str(next(r.id for r in ctx.soil_service.get_history(bed).records if r.ph == 7.0))
    before = _state(ctx)
    calendar = ctx.refreshes.calendar  # type: ignore[attr-defined]
    result = delete_soil_test(ctx, record_id=record_id, bed_id=bed.upper())
    assert result["undo_description"] == "Delete soil test"
    assert [r.ph for r in ctx.soil_service.get_history(bed).records] == [6.5]
    assert ctx.command_manager.undo_depth == before[1] + 1
    assert ctx.refreshes.calendar == calendar + 1  # type: ignore[attr-defined]
    ctx.command_manager.undo()
    assert _state(ctx) == before


def test_the_dialogs_edit_path_may_replace_a_lab_test(ctx: OpContext) -> None:
    """The dialog hands the helper a whole record; only the TOOL refuses lab tests."""
    bed = add_bed(ctx)
    lab = SoilTestRecord(date="2026-04-01", ph=6.0, n_level=2, n_ppm=40.0, mode="lab")
    add_soil_record(ctx, bed, lab)
    changed = SoilTestRecord(id=lab.id, date="2026-04-01", ph=6.4, n_level=3, n_ppm=55.0, mode="lab")
    result = edit_soil_record(ctx, bed, changed)
    assert result["undo_description"] == "Edit soil test"
    stored = ctx.soil_service.get_history(bed).records[0]
    assert (stored.ph, stored.n_ppm, stored.mode) == (6.4, 55.0, "lab")
    with pytest.raises(OperationRefused):
        edit_soil_record(ctx, bed, SoilTestRecord(id="ghost"))


def test_save_and_reload_keeps_an_edited_test(ctx: OpContext, tmp_path: Path) -> None:
    from open_garden_planner.core.project import ProjectManager

    bed = add_bed(ctx)
    _record(ctx, bed)
    record_id = _first_id(ctx, bed)
    _edit(ctx, record_id, bed, ph=7.3, k_level=3, soil_texture="sandy", notes="edited")
    path = tmp_path / "plan.ogp"
    ctx.project_manager.save(ctx.scene, path)
    reloaded = ProjectManager()
    reloaded.load(ctx.scene, path)
    from open_garden_planner.services.soil_service import SoilService

    record = SoilService(reloaded).get_history(bed).records[0]
    assert (record.id, record.ph, record.k_level, record.soil_texture, record.notes) == (
        record_id, 7.3, 3, "sandy", "edited")


def test_a_test_recorded_with_an_upper_case_id_is_reachable_by_the_new_tools(ctx: OpContext) -> None:
    """``record_soil_test`` stores under the id as written; the new tools follow it."""
    bed = add_bed(ctx)
    _record(ctx, bed.upper())
    listed = list_soil_tests(ctx, bed_id=bed.upper())
    assert len(listed["records"]) == 1
    result = delete_soil_test(ctx, record_id=listed["records"][0]["record_id"], bed_id=bed.upper())
    assert result["undo_description"] == "Delete soil test"
    assert list_soil_tests(ctx, bed_id=bed.upper())["records"] == []


def test_edit_refuses_a_pre_mode_record_that_carries_ppm(ctx: OpContext) -> None:
    """A stored record with no ``mode`` key and ppm loads as laboratory (#1190), so its
    ppm cannot be contradicted by a kit edit."""
    bed = add_bed(ctx)
    old = SoilTestRecord.from_dict({"date": "2026-04-01", "ph": 6.0, "n_level": 2, "k_ppm": 180.0})
    assert old.mode == "lab"
    add_soil_record(ctx, bed, old)
    before = _state(ctx)
    with pytest.raises(OperationRefused) as refused:
        _edit(ctx, old.id, bed, ph=7.0)
    assert refused.value.code == "lab_record"
    assert _state(ctx) == before


def test_edit_refuses_an_empty_test_date(ctx: OpContext) -> None:
    """An empty date on an EDIT is refused, never read as "keep" or "today"."""
    bed = add_bed(ctx)
    _record(ctx, bed)
    record_id = _first_id(ctx, bed)
    before = _state(ctx)
    with pytest.raises(OperationRefused) as refused:
        _edit(ctx, record_id, bed, ph=7.0, test_date="")
    assert refused.value.code == "empty_date"
    assert _state(ctx) == before


def _convert(ctx: OpContext, record_id: str, bed: str | None, **over: Any) -> dict[str, Any]:
    from open_garden_planner.ui.operations.garden import convert_lab_soil_test_to_kit

    args: dict[str, Any] = {
        "record_id": record_id, "bed_id": bed, "ph": 6.5, "n_level": 2, "p_level": None,
        "k_level": None, "ca_level": None, "mg_level": None, "s_level": None,
        "soil_texture": None, "test_date": None, "notes": None,
    }
    args.update(over)
    return convert_lab_soil_test_to_kit(ctx, **args)


def test_convert_turns_a_lab_record_into_a_kit_record_in_one_undo_step(ctx: OpContext) -> None:
    """#1190: the one explicit conversion; the ppm is discarded, the id and date stay."""
    bed = add_bed(ctx)
    lab = SoilTestRecord(date="2026-04-01", ph=6.0, mode="lab", n_ppm=40.0, n_level=4)
    add_soil_record(ctx, bed, lab)
    before = _state(ctx)
    result = _convert(ctx, lab.id, bed, k_level=0)
    assert result["action"] == "convert_lab_soil_test_to_kit"
    rec = ctx.soil_service.get_history(bed).records[0]
    assert (rec.id, rec.date, rec.mode, rec.n_ppm, rec.n_level, rec.k_level) == (
        lab.id, "2026-04-01", "kit", None, 2, 0)
    assert ctx.command_manager.undo_depth == before[1] + 1
    ctx.command_manager.undo()
    assert ctx.soil_service.get_history(bed).records[0].to_dict() == lab.to_dict()


def test_convert_refuses_what_it_should_leave_alone(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    lab = SoilTestRecord(date="2026-04-01", ph=6.0, mode="lab", n_ppm=40.0)
    kit = SoilTestRecord(date="2026-04-02", ph=6.0, n_level=2)
    add_soil_record(ctx, bed, lab)
    add_soil_record(ctx, bed, kit)
    before = _state(ctx)
    with pytest.raises(OperationRefused) as not_lab:
        _convert(ctx, kit.id, bed)
    assert not_lab.value.code == "not_lab_record"
    with pytest.raises(OperationRefused, match="no readings") as empty:  # kit validator
        _convert(ctx, lab.id, bed, ph=None, n_level=None)
    assert empty.value.code == "invalid_kit_reading"
    with pytest.raises(OperationRefused) as still_lab:  # edit_soil_test keeps its refusal
        _edit(ctx, lab.id, bed)
    assert still_lab.value.code == "lab_record"
    assert _state(ctx) == before
