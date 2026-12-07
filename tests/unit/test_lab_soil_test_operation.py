"""``record_lab_soil_test`` / ``edit_lab_soil_test`` (#1169), and the one ppm table.

The dialog's laboratory mode and the two tools must build the same
``SoilTestRecord(mode="lab")``: both read ``models.soil_test.LAB_PPM_FIELDS``,
which a drift test pins against the record's own fields and the dialog's spin
boxes. Every refusal leaves the plan and the undo depth unchanged.
"""

from __future__ import annotations

from dataclasses import fields
from typing import Any, cast

import pytest

from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.models.soil_test import (
    LAB_PPM_FIELDS,
    LAB_PPM_KEYS,
    LAB_PPM_RANGE,
    SoilTestRecord,
)
from open_garden_planner.ui.dialogs import SoilTestDialog
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.garden import (
    edit_lab_soil_test,
    list_soil_tests,
    record_lab_soil_test,
    record_soil_test,
)
from tests.records_helpers import add_bed, make_context

UNKNOWN = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    return make_context(qtbot)


def _record(ctx: OpContext, bed: str | None, **over: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "bed_id": bed,
        "date": "2026-04-01",
        "ppm": {"n_ppm": 40.0, "p_ppm": 12.5},
        "ph": 6.4,
        "n_level": None,
        "p_level": None,
        "k_level": None,
        "ca_level": None,
        "mg_level": None,
        "s_level": None,
        "soil_texture": "loamy",
        "notes": "lab report",
    }
    args.update(over)
    return record_lab_soil_test(ctx, **args)


def _edit(ctx: OpContext, record_id: str, bed: str | None, **over: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "record_id": record_id,
        "bed_id": bed,
        "ppm": {"n_ppm": 40.0, "p_ppm": 12.5},
        "ph": 6.4,
        "soil_texture": "loamy",
        "date": None,
        "notes": "lab report",
    }
    args.update(over)
    return edit_lab_soil_test(ctx, **args)


def _state(ctx: OpContext) -> tuple[Any, int]:
    return ctx.project_manager.soil_tests, ctx.command_manager.undo_depth


def _refresh_counts(ctx: OpContext) -> tuple[int, int]:
    """The stand-in calendar/Tasks refresh counters (``tests.records_helpers``)."""
    refreshes = cast(Any, ctx).refreshes
    return int(refreshes.calendar), int(refreshes.tasks)



def _first_id(ctx: OpContext, target: str) -> str:
    return str(ctx.soil_service.get_history(target).records[0].id)


def test_the_specs() -> None:
    for name in ("record_lab_soil_test", "edit_lab_soil_test"):
        spec = OPERATIONS[name]
        assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
            "garden", "plan_write", "write_token", "one_step")


def test_the_ppm_table_is_the_records_and_the_dialogs(qtbot: Any) -> None:
    """The one table cannot drift from the record's ppm fields or the dialog's spins."""
    model_fields = tuple(f.name for f in fields(SoilTestRecord) if f.name.endswith("_ppm"))
    assert model_fields == LAB_PPM_KEYS
    assert tuple(key for _nutrient, key in LAB_PPM_FIELDS) == LAB_PPM_KEYS
    dialog = SoilTestDialog()
    qtbot.addWidget(dialog)
    assert tuple(dialog._ppm_spins) == LAB_PPM_KEYS
    for spin in dialog._ppm_spins.values():
        assert (spin.minimum(), spin.maximum()) == LAB_PPM_RANGE


def test_the_dialog_stores_every_ppm_field(qtbot: Any) -> None:
    dialog = SoilTestDialog()
    qtbot.addWidget(dialog)
    ppm = {key: float(index + 1) for index, key in enumerate(LAB_PPM_KEYS)}
    dialog.set_values(mode="lab", date="2026-04-01", ppm=ppm)
    record = dialog.result_record()
    assert record.mode == "lab"
    for key, value in ppm.items():
        assert getattr(record, key) == value


def test_the_dialog_preserves_untouched_stored_readings(qtbot: Any) -> None:
    """A one-decimal widget cannot rewrite a measured 0.0 or a 12.345 on a notes edit."""
    record = SoilTestRecord(
        date="2026-04-01", ph=6.45, n_ppm=0.0, p_ppm=12.345, mode="lab", notes="old")
    dialog = SoilTestDialog(existing_latest=record, edit_mode=True)
    qtbot.addWidget(dialog)
    dialog.set_values(notes="revised")
    result = dialog.result_record()
    assert (result.n_ppm, result.p_ppm, result.ph, result.notes) == (
        0.0, 12.345, 6.45, "revised")
    dialog._ppm_spins["p_ppm"].setValue(13.7)
    changed = dialog.result_record()
    assert (changed.n_ppm, changed.p_ppm, changed.ph) == (0.0, 13.7, 6.45)


def test_record_writes_the_lab_record_in_one_undo_step_and_refreshes(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    before = _state(ctx)
    calendar, tasks = _refresh_counts(ctx)
    result = _record(ctx, bed)
    assert (result["action"], result["undo_description"]) == (
        "record_lab_soil_test", "Add soil test")
    assert result["target_id"] == bed and result["record_id"]
    assert ctx.command_manager.undo_depth == before[1] + 1
    record = ctx.soil_service.get_history(bed).records[0]
    assert record.mode == "lab"
    assert (record.date, record.ph, record.n_ppm, record.p_ppm) == (
        "2026-04-01", 6.4, 40.0, 12.5)
    assert (record.n_level, record.p_level, record.soil_texture, record.notes) == (
        None, None, "loamy", "lab report")
    assert _refresh_counts(ctx) == (calendar + 1, tasks + 1)
    ctx.command_manager.undo()
    assert _state(ctx) == before
    ctx.command_manager.redo()
    assert ctx.project_manager.soil_tests != before[0]


def test_the_agent_record_is_the_dialogs_lab_record(qtbot: Any, ctx: OpContext) -> None:
    """The acceptance equivalence: same input, same record (id aside)."""
    bed = add_bed(ctx)
    dialog = SoilTestDialog(target_id=bed)
    qtbot.addWidget(dialog)
    dialog.set_values(
        mode="lab",
        date="2026-04-01",
        ph=6.4,
        ppm={"n_ppm": 40.0, "p_ppm": 12.5, "s_ppm": 8.0},
        soil_texture="loamy",
        notes="lab report",
    )
    from_dialog = dialog.result_record()
    _record(
        ctx,
        bed,
        ppm={"n_ppm": 40.0, "p_ppm": 12.5, "s_ppm": 8.0},
    )
    from_agent = ctx.soil_service.get_history(bed).records[0]
    agent_dict = from_agent.to_dict()
    dialog_dict = from_dialog.to_dict()
    agent_dict.pop("id")
    dialog_dict.pop("id")
    assert agent_dict == dialog_dict


def test_record_carries_the_dialogs_hidden_kit_levels(ctx: OpContext) -> None:
    """The dialog's Kit page can hold readings when the user switches to Lab."""
    bed = add_bed(ctx)
    _record(ctx, bed, n_level=2, k_level=3, ppm={"ca_ppm": 900.0})
    record = ctx.soil_service.get_history(bed).records[0]
    assert (record.n_level, record.k_level, record.ca_ppm) == (2, 3, 900.0)


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"ppm": {}}, "empty_ppm"),
        ({"ppm": {"nitrogen": 1.0}}, "unknown_ppm_key"),
        ({"ppm": {"n_ppm": -1.0}}, "invalid_ppm_value"),
        ({"ppm": {"n_ppm": 100000.1}}, "invalid_ppm_value"),
        ({"ppm": {"n_ppm": "40"}}, "invalid_ppm_value"),
        ({"ppm": {"n_ppm": True}}, "invalid_ppm_value"),
        ({"ppm": {"n_ppm": float("nan")}}, "invalid_ppm_value"),
        ({"ppm": {"n_ppm": float("inf")}}, "invalid_ppm_value"),
        ({"date": "1800-01-01"}, "date_out_of_range"),
        ({"date": "2999-12-31"}, None),  # inside the plan range: accepted
        ({"date": "2026-13-01"}, "invalid_date"),
        ({"date": ""}, "invalid_date"),
        ({"date": None}, "invalid_date"),
        ({"ph": 15.0}, "invalid_ph"),
        ({"ph": float("nan")}, "invalid_ph"),
        ({"n_level": 40}, "invalid_level"),
        ({"soil_texture": "swampy"}, "unknown_soil_texture"),
        ({"notes": 5}, "not_text"),
        ({"bed_id": UNKNOWN}, "unknown_bed"),
        ({"bed_id": "not-an-id"}, "invalid_bed_id"),
    ],
)
def test_record_refusals_change_nothing(
    ctx: OpContext, over: dict[str, Any], code: str | None
) -> None:
    bed = add_bed(ctx)
    before = _state(ctx)
    if code is None:
        _record(ctx, bed, **over)
        assert ctx.command_manager.undo_depth == before[1] + 1
        return
    with pytest.raises(OperationRefused) as refused:
        _record(ctx, bed, **over)
    assert refused.value.code == code
    assert _state(ctx) == before


def test_record_refuses_a_soil_less_object(ctx: OpContext) -> None:
    from open_garden_planner.core.object_types import ObjectType

    trellis = add_bed(ctx, ObjectType.TRELLIS)
    before = _state(ctx)
    with pytest.raises(OperationRefused) as refused:
        _record(ctx, trellis)
    assert refused.value.code == "not_a_bed"
    assert _state(ctx) == before


def test_record_refuses_a_ppm_that_is_not_a_mapping(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    before = _state(ctx)
    with pytest.raises(OperationRefused) as refused:
        _record(ctx, bed, ppm=cast(Any, ["n_ppm"]))
    assert refused.value.code == "ppm_not_a_mapping"
    assert _state(ctx) == before


def test_record_on_the_plan_default(ctx: OpContext) -> None:
    result = _record(ctx, None)
    assert result["target_id"] == "global"
    assert ctx.soil_service.get_history("global").records[0].mode == "lab"


def test_a_non_canonical_uuid_spelling_reaches_the_same_record(ctx: OpContext) -> None:
    """Record, list and edit resolve the target the same way (#1169 review)."""
    bed = add_bed(ctx)
    result = _record(ctx, bed.upper())
    assert result["target_id"] == bed  # stored under the canonical spelling
    listed = list_soil_tests(ctx, bed_id=bed.upper())
    assert [r["record_id"] for r in listed["records"]] == [result["record_id"]]
    _edit(ctx, result["record_id"], bed.upper(), ppm={"n_ppm": 55.0})
    assert ctx.soil_service.get_history(bed).records[0].n_ppm == 55.0


def test_edit_changes_one_ppm_value_and_undo_restores_it(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    _record(ctx, bed)
    record_id = _first_id(ctx, bed)
    before = _state(ctx)
    result = _edit(ctx, record_id, bed, ppm={"n_ppm": 55.0, "p_ppm": 12.5})
    assert (result["action"], result["record_id"]) == ("edit_lab_soil_test", record_id)
    assert result["undo_description"] == "Edit soil test"
    assert ctx.command_manager.undo_depth == before[1] + 1
    record = ctx.soil_service.get_history(bed).records[0]
    assert (record.id, record.date, record.n_ppm) == (record_id, "2026-04-01", 55.0)
    ctx.command_manager.undo()
    assert _state(ctx) == before
    assert ctx.soil_service.get_history(bed).records[0].n_ppm == 40.0
    ctx.command_manager.redo()
    assert ctx.soil_service.get_history(bed).records[0].n_ppm == 55.0


def test_edit_replaces_the_readings_and_moves_the_date(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    _record(ctx, bed)
    record_id = _first_id(ctx, bed)
    _edit(
        ctx,
        record_id,
        bed,
        ppm={"k_ppm": 180.0},
        ph=None,
        soil_texture="clayey",
        date="2026-05-01",
        notes=None,
    )
    record = ctx.soil_service.get_history(bed).records[0]
    assert (record.date, record.n_ppm, record.p_ppm, record.k_ppm) == (
        "2026-05-01", None, None, 180.0)
    assert (record.ph, record.soil_texture, record.notes) == (None, "clayey", "")


def test_edit_keeps_the_kit_levels_and_the_id(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    _record(ctx, bed, n_level=2, k_level=3)
    record_id = _first_id(ctx, bed)
    _edit(ctx, record_id, bed, ppm={"n_ppm": 41.0})
    record = ctx.soil_service.get_history(bed).records[0]
    assert (record.id, record.n_level, record.k_level) == (record_id, 2, 3)


def test_a_lab_edit_can_carry_changed_kit_levels(ctx: OpContext) -> None:
    """The History dialog's kit page changes ride the same validation and undo step."""
    bed = add_bed(ctx)
    _record(ctx, bed, n_level=2, k_level=3)
    record_id = _first_id(ctx, bed)
    before = _state(ctx)
    _edit(
        ctx, record_id, bed,
        kit_levels={
            "n_level": 4, "p_level": None, "k_level": 3,
            "ca_level": None, "mg_level": None, "s_level": None,
        },
    )
    record = ctx.soil_service.get_history(bed).records[0]
    assert (record.mode, record.n_ppm, record.n_level, record.k_level) == (
        "lab", 40.0, 4, 3)
    assert ctx.command_manager.undo_depth == before[1] + 1
    ctx.command_manager.undo()
    assert _state(ctx) == before
    assert ctx.soil_service.get_history(bed).records[0].n_level == 2


def test_edit_of_the_plan_default_lab_test(ctx: OpContext) -> None:
    _record(ctx, None)
    result = _edit(ctx, _first_id(ctx, "global"), None, ppm={"n_ppm": 50.0})
    assert result["target_id"] == "global"
    assert ctx.soil_service.get_history("global").records[0].n_ppm == 50.0


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"ppm": {}}, "empty_ppm"),
        ({"ppm": {"nitrogen": 1.0}}, "unknown_ppm_key"),
        ({"ppm": {"n_ppm": -1.0}}, "invalid_ppm_value"),
        ({"ppm": {"n_ppm": "40"}}, "invalid_ppm_value"),
        ({"ppm": {"n_ppm": 40.0, "p_ppm": 12.5}}, "unchanged"),
        ({"date": "1800-01-01"}, "date_out_of_range"),
        ({"date": "2026-13-01"}, "invalid_date"),
        ({"date": ""}, "empty_date"),
        ({"ph": 15.0}, "invalid_ph"),
        ({"soil_texture": "swampy"}, "unknown_soil_texture"),
        ({"notes": 5}, "not_text"),
        ({"bed_id": UNKNOWN}, "unknown_bed"),
    ],
)
def test_edit_refusals_change_nothing(
    ctx: OpContext, over: dict[str, Any], code: str
) -> None:
    bed = add_bed(ctx)
    _record(ctx, bed)
    record_id = _first_id(ctx, bed)
    before = _state(ctx)
    with pytest.raises(OperationRefused) as refused:
        _edit(ctx, record_id, bed, **over)
    assert refused.value.code == code
    assert _state(ctx) == before


def test_edit_refuses_a_missing_record_and_converts_a_kit_record(ctx: OpContext) -> None:
    bed = add_bed(ctx)
    record_soil_test(
        ctx, bed_id=bed, ph=6.5, n_level=2, p_level=None, k_level=None,
        ca_level=None, mg_level=None, s_level=None, soil_texture=None,
        test_date="2026-04-01", notes=None,
    )
    kit_id = _first_id(ctx, bed)
    before = _state(ctx)
    with pytest.raises(OperationRefused) as refused:
        _edit(ctx, "nope", bed)
    assert refused.value.code == "record_not_found"
    # A kit record switched to Lab with no reading is refused, not stored empty.
    with pytest.raises(OperationRefused) as refused:
        _edit(ctx, kit_id, bed, ppm={})
    assert refused.value.code == "empty_ppm"
    assert _state(ctx) == before
    # With an explicit reading the same record converts to a lab record (the
    # dialog's Lab mode switch runs this body); kit levels are cleared on conversion.
    _edit(ctx, kit_id, bed, ppm={"n_ppm": 40.0})
    record = ctx.soil_service.get_history(bed).records[0]
    assert (record.id, record.mode, record.n_ppm, record.n_level) == (
        kit_id, "lab", 40.0, None)
    assert ctx.command_manager.undo_depth == before[1] + 1


def test_an_old_kit_record_with_ppm_is_treated_as_lab(ctx: OpContext) -> None:
    """Records from before the mode field: ppm presence is the fallback (package-2 review)."""
    from open_garden_planner.ui.operations.records import add_soil_record

    bed = add_bed(ctx)
    old = SoilTestRecord(date="2026-04-01", ph=6.0, n_level=2, n_ppm=40.0, mode="kit")
    add_soil_record(ctx, bed, old)
    before = _state(ctx)
    _edit(ctx, old.id, bed, ppm={"n_ppm": 55.0}, ph=6.0, soil_texture=None, notes="")
    assert ctx.soil_service.get_history(bed).records[0].n_ppm == 55.0
    assert ctx.command_manager.undo_depth == before[1] + 1


def test_lab_records_survive_save_and_reload(ctx: OpContext, tmp_path: Any) -> None:
    from open_garden_planner.core.project import ProjectManager
    from open_garden_planner.services.soil_service import SoilService

    bed = add_bed(ctx)
    result = _record(ctx, bed, ppm={"n_ppm": 40.0, "s_ppm": 8.0})
    path = tmp_path / "plan.ogp"
    ctx.project_manager.save(ctx.scene, path)
    reloaded = ProjectManager()
    reloaded.load(ctx.scene, path)
    record = SoilService(reloaded).get_history(bed).records[0]
    assert (record.id, record.mode, record.n_ppm, record.s_ppm) == (
        result["record_id"], "lab", 40.0, 8.0)
