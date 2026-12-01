"""Plan-data operations and commands: task status, propagation dates, crop rotation,
amendment preferences and the shopping list (#821, ADR-084).

Each write is exactly ONE undo step and one undo restores the stored data exactly; every
refusal leaves the plan and the undo stack untouched. The MCP tools and the GUI call these
same bodies (``tests/integration/test_agent_plan_data.py``).
"""

from __future__ import annotations

import copy
import datetime
from typing import Any

import pytest

from open_garden_planner.core import ProjectManager
from open_garden_planner.core.agent.plan_data_schema import OMITTED
from open_garden_planner.core.commands import (
    CommandManager,
    SetAmendmentPreferencesCommand,
    SetCropRotationCommand,
    SetPropagationOverrideCommand,
    SetShoppingItemCommand,
    SetTaskStatusCommand,
)
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.models.task import ManualTask
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from open_garden_planner.ui.operations import plan_data
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.plan_data import (
    apply_propagation_steps,
    apply_shopping_item,
    apply_task_status,
    get_amendment_preferences,
    get_shopping_list,
    list_planting_records,
    replace_bed_records,
    reset_propagation_dates,
    set_amendment_preferences,
    set_planting_records,
    set_propagation_dates,
    set_shopping_item,
    set_task_status,
)
from tests.op_context import standalone_context

TODAY = datetime.date(2026, 6, 15)


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    return standalone_context(
        scene=scene, project_manager=ProjectManager(), command_manager=CommandManager()
    )


@pytest.fixture
def pinned_today(monkeypatch: pytest.MonkeyPatch) -> datetime.date:
    """The plan day the operations use, pinned so the dates below never rot."""
    monkeypatch.setattr(plan_data, "plan_day", lambda _ctx: TODAY)
    return TODAY


def _state(ctx: OpContext) -> dict[str, Any]:
    """Every stored value the five areas write, as plain data."""
    pm = ctx.project_manager
    return copy.deepcopy({
        "tasks": pm.task_states,
        "completions": sorted(pm.task_completions),
        "propagation": pm.propagation_overrides,
        "rotation": pm.crop_rotation,
        "enabled": pm.enabled_amendments,
        "organic": pm.prefer_organic,
        "prices": pm.shopping_list_prices,
        "excluded": sorted(pm.excluded_shopping_items),
    })


def _depth(ctx: OpContext) -> int:
    return int(ctx.command_manager.undo_depth)


def _one_step(ctx: OpContext, call: Any) -> dict[str, Any]:
    """Run ``call``; it must push exactly one step and one undo must restore the state."""
    before, depth = _state(ctx), _depth(ctx)
    result = call()
    assert _depth(ctx) == depth + 1, "one call is one undo step"
    after = _state(ctx)
    assert after != before
    ctx.command_manager.undo()
    assert _state(ctx) == before, "one undo restores the stored data exactly"
    ctx.command_manager.redo()
    assert _state(ctx) == after
    ctx.command_manager.undo()
    return result  # type: ignore[no-any-return]


def _refused(ctx: OpContext, code: str, call: Any) -> None:
    before, depth = _state(ctx), _depth(ctx)
    with pytest.raises(OperationRefused) as refused:
        call()
    assert refused.value.code == code, str(refused.value)
    assert isinstance(refused.value, ValueError) and str(refused.value)
    assert _state(ctx) == before, "a refusal leaves the plan untouched"
    assert _depth(ctx) == depth, "a refusal pushes no undo step"


def _manual(ctx: OpContext, task_id: str = "manual-1") -> str:
    task = ManualTask(date="2026-06-20", title="Water the beds", notes="")
    task.id = task_id
    ctx.project_manager.set_manual_task(task)
    return task_id


def _bed(ctx: OpContext, object_type: ObjectType = ObjectType.RAISED_BED) -> str:
    item = RectangleItem(0, 0, 200, 100, object_type=object_type)
    ctx.scene.addItem(item)
    return str(item.item_id)


# ------------------------------------------------------------------ registration


@pytest.mark.parametrize(
    ("name", "effect", "params"),
    [
        ("set_task_status", "plan_write", ("task_id", "status", "snooze_until")),
        ("set_propagation_dates", "plan_write", ("species_key", "step_id", "start", "end")),
        ("reset_propagation_dates", "plan_write", ("species_key", "step_id")),
        ("list_planting_records", "read", ("bed_id",)),
        ("set_planting_records", "plan_write", ("bed_id", "records")),
        ("get_amendment_preferences", "read", ()),
        ("set_amendment_preferences", "plan_write",
         ("enabled_amendment_ids", "prefer_organic")),
        ("get_shopping_list", "read", ()),
        ("set_shopping_item", "plan_write", ("item_id", "excluded", "price", "clear_price")),
    ],
)
def test_each_operation_is_registered(name: str, effect: str, params: tuple[str, ...]) -> None:
    spec = OPERATIONS[name]
    assert (spec.domain, spec.effect) == ("plan_data", effect)
    assert spec.gate == ("open" if effect == "read" else "write_token")
    assert spec.undo == ("not_undoable" if effect == "read" else "one_step")
    assert spec.params == params


# ----------------------------------------------------------------------- commands


class TestSetTaskStatusCommand:
    def test_done_then_undo_removes_the_entry_and_the_legacy_mirror(self, ctx: OpContext) -> None:
        pm = ctx.project_manager
        cmd = SetTaskStatusCommand(pm, "t", "done", done_date="2026-06-15")
        cmd.execute()
        assert pm.task_states["t"] == {"status": "done", "done_date": "2026-06-15"}
        assert "t" in pm.task_completions
        cmd.undo()
        assert "t" not in pm.task_states and "t" not in pm.task_completions

    def test_reopen_undo_puts_a_done_task_back_exactly(self, ctx: OpContext) -> None:
        pm = ctx.project_manager
        pm.set_task_status("t", "done", done_date="2026-06-01")
        cmd = SetTaskStatusCommand(pm, "t", "open")
        cmd.execute()
        assert "t" not in pm.task_states
        cmd.undo()
        assert pm.task_states["t"] == {"status": "done", "done_date": "2026-06-01"}
        assert "t" in pm.task_completions

    def test_a_snooze_is_open_with_a_date_and_undo_restores_the_dismissal(
        self, ctx: OpContext
    ) -> None:
        pm = ctx.project_manager
        pm.set_task_status("t", "dismissed")
        cmd = SetTaskStatusCommand(pm, "t", "open", snooze_until="2026-07-01")
        cmd.execute()
        assert pm.task_states["t"] == {"status": "open", "snooze_until": "2026-07-01"}
        cmd.undo()
        assert pm.task_states["t"] == {"status": "dismissed"}

    @pytest.mark.parametrize(
        ("status", "snooze", "text"),
        [("done", None, "Complete task"), ("dismissed", None, "Dismiss task"),
         ("open", "2026-07-01", "Snooze task"), ("open", None, "Reopen task")],
    )
    def test_the_description_names_the_change(
        self, ctx: OpContext, status: str, snooze: str | None, text: str
    ) -> None:
        cmd = SetTaskStatusCommand(ctx.project_manager, "t", status, snooze_until=snooze)
        assert cmd.description == text
        assert cmd.changes_ground_band is False and cmd.changes_containment is False


class TestSetPropagationOverrideCommand:
    def test_the_key_is_normalised_before_the_snapshot_so_undo_restores_it(
        self, ctx: OpContext
    ) -> None:
        pm = ctx.project_manager
        pm.set_propagation_override("tomato", "indoor_sow", "2026-02-01", "2026-02-10")
        cmd = SetPropagationOverrideCommand(
            pm, "  TOMATO ", [("indoor_sow", "2026-03-01", "2026-03-05")]
        )
        cmd.execute()
        assert pm.propagation_overrides["tomato"]["indoor_sow"]["start"] == "2026-03-01"
        cmd.undo()
        assert pm.propagation_overrides == {
            "tomato": {"indoor_sow": {"start": "2026-02-01", "end": "2026-02-10"}}
        }

    def test_several_steps_are_one_command_and_undo_removes_what_it_created(
        self, ctx: OpContext
    ) -> None:
        pm = ctx.project_manager
        cmd = SetPropagationOverrideCommand(
            pm, "tomato",
            [("indoor_sow", "2026-03-01", "2026-03-05"), ("prick_out", "2026-03-20", "2026-03-20")],
        )
        cmd.execute()
        assert set(pm.propagation_overrides["tomato"]) == {"indoor_sow", "prick_out"}
        cmd.undo()
        assert pm.propagation_overrides == {}

    def test_a_reset_undoes_to_the_override(self, ctx: OpContext) -> None:
        pm = ctx.project_manager
        pm.set_propagation_override("tomato", "transplant", "2026-05-01", "2026-05-01")
        cmd = SetPropagationOverrideCommand(pm, "tomato", [("transplant", None, None)])
        assert cmd.description == "Reset propagation dates"
        cmd.execute()
        assert pm.propagation_overrides == {}
        cmd.undo()
        assert pm.propagation_overrides["tomato"]["transplant"] == {
            "start": "2026-05-01", "end": "2026-05-01"
        }

    @pytest.mark.parametrize(
        ("start", "end"), [("2026-05-02", "2026-05-01"), ("nope", "2026-05-01"), ("2026-05-01", "")]
    )
    def test_invalid_dates_never_reach_the_stack(
        self, ctx: OpContext, start: str, end: str
    ) -> None:
        with pytest.raises(ValueError, match="Invalid propagation dates"):
            SetPropagationOverrideCommand(ctx.project_manager, "tomato", [("indoor_sow", start, end)])


class TestSetCropRotationCommand:
    def test_the_whole_dict_round_trips_and_is_not_shared(self, ctx: OpContext) -> None:
        pm = ctx.project_manager
        pm.set_crop_rotation({"records": [{"year": 2024, "area_id": "a"}], "extra": 1})
        new = {"records": [{"year": 2025, "area_id": "a"}], "extra": 1}
        cmd = SetCropRotationCommand(pm, new)
        new["records"].append({"year": 1})  # the command holds its own copy
        cmd.execute()
        assert pm.crop_rotation == {"records": [{"year": 2025, "area_id": "a"}], "extra": 1}
        cmd.undo()
        assert pm.crop_rotation == {"records": [{"year": 2024, "area_id": "a"}], "extra": 1}


class TestSetAmendmentPreferencesCommand:
    def test_the_list_and_the_flag_are_one_step(self, ctx: OpContext) -> None:
        pm = ctx.project_manager
        cmd = SetAmendmentPreferencesCommand(
            pm, set_enabled=True, enabled_ids=["a", "b"], prefer_organic=False
        )
        cmd.execute()
        assert (pm.enabled_amendments, pm.prefer_organic) == (["a", "b"], False)
        cmd.undo()
        assert (pm.enabled_amendments, pm.prefer_organic) == (None, True)

    def test_none_means_all_and_undo_brings_the_allowlist_back(self, ctx: OpContext) -> None:
        pm = ctx.project_manager
        pm.set_enabled_amendments(["a"])
        cmd = SetAmendmentPreferencesCommand(pm, set_enabled=True, enabled_ids=None)
        cmd.execute()
        assert pm.enabled_amendments is None
        cmd.undo()
        assert pm.enabled_amendments == ["a"]


class TestSetShoppingItemCommand:
    def test_the_flag_and_the_price_are_restored(self, ctx: OpContext) -> None:
        pm = ctx.project_manager
        pm.set_shopping_list_prices({"x": 1.5})
        cmd = SetShoppingItemCommand(pm, "x", excluded=True, price=2.0)
        cmd.execute()
        assert pm.is_shopping_item_excluded("x") and pm.shopping_list_prices == {"x": 2.0}
        cmd.undo()
        assert not pm.is_shopping_item_excluded("x") and pm.shopping_list_prices == {"x": 1.5}

    def test_only_this_items_price_is_patched_so_a_prune_in_between_stays_pruned(
        self, ctx: OpContext
    ) -> None:
        pm = ctx.project_manager
        pm.set_shopping_list_prices({"x": 1.0, "stale": 9.0})
        cmd = SetShoppingItemCommand(pm, "x", price=4.0)
        cmd.execute()
        pm.set_shopping_list_prices({"x": 4.0})  # prune_stale_prices writes outside the stack
        cmd.undo()
        assert pm.shopping_list_prices == {"x": 1.0}, "the pruned entry is not brought back"

    def test_clear_price_undoes_to_the_price(self, ctx: OpContext) -> None:
        pm = ctx.project_manager
        pm.set_shopping_list_prices({"x": 0.0})
        cmd = SetShoppingItemCommand(pm, "x", clear_price=True)
        cmd.execute()
        assert pm.shopping_list_prices == {}
        cmd.undo()
        assert pm.shopping_list_prices == {"x": 0.0}, "zero is a price"


# -------------------------------------------------------------------- task status


class TestSetTaskStatus:
    def test_done_stores_the_plan_day_and_is_one_step(
        self, ctx: OpContext, pinned_today: datetime.date
    ) -> None:
        task = _manual(ctx)
        result = _one_step(ctx, lambda: set_task_status(ctx, task_id=task, status="done"))
        assert result == {
            "action": "set_task_status", "undo_description": "Complete task", "task_id": task,
            "status": "done", "done_date": pinned_today.isoformat(), "snooze_until": None,
        }

    def test_snoozed_is_open_with_the_date(self, ctx: OpContext, pinned_today: datetime.date) -> None:
        task = _manual(ctx)
        result = _one_step(
            ctx, lambda: set_task_status(ctx, task_id=task, status="snoozed", snooze_until="2026-06-18")
        )
        assert result["snooze_until"] == "2026-06-18" and result["status"] == "snoozed"

    def test_open_reopens_a_done_task_and_unsnoozes_a_snoozed_one(
        self, ctx: OpContext, pinned_today: datetime.date
    ) -> None:
        task = _manual(ctx)
        ctx.project_manager.set_task_status(task, "done", done_date="2026-06-14")
        _one_step(ctx, lambda: set_task_status(ctx, task_id=task, status="open"))
        ctx.project_manager.set_task_status(task, "open", snooze_until="2026-06-30")
        _one_step(ctx, lambda: set_task_status(ctx, task_id=task, status="open"))

    def test_a_generated_task_can_be_dismissed_when_it_may_be(
        self, ctx: OpContext, pinned_today: datetime.date, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(plan_data, "find_task", lambda *_a: ("soil", True))
        _one_step(ctx, lambda: set_task_status(ctx, task_id="soil:x", status="dismissed"))

    @pytest.mark.parametrize("source", ["calendar", "propagation"])
    def test_a_scheduled_task_cannot_be_dismissed(
        self, ctx: OpContext, pinned_today: datetime.date, monkeypatch: pytest.MonkeyPatch,
        source: str,
    ) -> None:
        monkeypatch.setattr(plan_data, "find_task", lambda *_a: (source, False))
        _refused(ctx, "not_dismissible",
                 lambda: set_task_status(ctx, task_id="sp:sow:2026", status="dismissed"))

    def test_a_manual_task_cannot_be_dismissed_and_the_message_points_to_delete(
        self, ctx: OpContext, pinned_today: datetime.date
    ) -> None:
        task = _manual(ctx)
        with pytest.raises(OperationRefused, match="delete_manual_task"):
            set_task_status(ctx, task_id=task, status="dismissed")

    @pytest.mark.parametrize(
        ("kwargs", "code"),
        [
            ({"task_id": "no-such-task", "status": "done"}, "unknown_task"),
            ({"task_id": "  ", "status": "done"}, "unknown_task"),
            ({"task_id": "m", "status": "finished"}, "invalid_status"),
            ({"task_id": "m", "status": "snoozed"}, "snooze_until_required"),
            ({"task_id": "m", "status": "snoozed", "snooze_until": "soon"}, "invalid_date"),
            ({"task_id": "m", "status": "snoozed", "snooze_until": "2026-06-15"}, "snooze_not_future"),
            ({"task_id": "m", "status": "snoozed", "snooze_until": "2026-06-01"}, "snooze_not_future"),
            ({"task_id": "m", "status": "done", "snooze_until": "2026-07-01"}, "unexpected_snooze_until"),
            ({"task_id": "m", "status": "open"}, "unchanged"),
        ],
    )
    def test_every_refusal_leaves_the_plan_and_the_stack_alone(
        self, ctx: OpContext, pinned_today: datetime.date, kwargs: dict[str, Any], code: str
    ) -> None:
        _manual(ctx, "m")
        _refused(ctx, code, lambda: set_task_status(ctx, **kwargs))

    def test_the_status_it_already_has_is_refused(
        self, ctx: OpContext, pinned_today: datetime.date
    ) -> None:
        task = _manual(ctx)
        set_task_status(ctx, task_id=task, status="done")
        _refused(ctx, "unchanged", lambda: set_task_status(ctx, task_id=task, status="done"))
        set_task_status(ctx, task_id=task, status="snoozed", snooze_until="2026-06-20")
        _refused(ctx, "unchanged",
                 lambda: set_task_status(ctx, task_id=task, status="snoozed", snooze_until="2026-06-20"))
        # another date is a change
        _one_step(ctx, lambda: set_task_status(
            ctx, task_id=task, status="snoozed", snooze_until="2026-06-25"))

    def test_the_gui_body_takes_a_task_it_holds_without_a_lookup(
        self, ctx: OpContext, pinned_today: datetime.date
    ) -> None:
        """A row of the Tasks tab is a real task by construction: no look-up, and the done
        date is the plan day (what ``TasksView._mark_done`` always wrote)."""
        _one_step(ctx, lambda: apply_task_status(ctx, "harvest:tomato", "done"))
        apply_task_status(ctx, "harvest:tomato", "done")
        assert ctx.project_manager.task_states["harvest:tomato"]["done_date"] == "2026-06-15"
        _refused(ctx, "unchanged", lambda: apply_task_status(ctx, "harvest:tomato", "done"))
        _refused(ctx, "invalid_status", lambda: apply_task_status(ctx, "harvest:tomato", "gone"))

    def test_a_past_snooze_counts_as_open(self, ctx: OpContext, pinned_today: datetime.date) -> None:
        task = _manual(ctx)
        ctx.project_manager.set_task_status(task, "open", snooze_until="2026-06-10")  # expired
        _refused(ctx, "unchanged", lambda: set_task_status(ctx, task_id=task, status="open"))


# -------------------------------------------------------------------- propagation


class TestPropagationDates:
    def test_a_gesture_of_several_steps_is_one_undo_step(self, ctx: OpContext) -> None:
        result = _one_step(ctx, lambda: apply_propagation_steps(
            ctx, " Tomato ", [("indoor_sow", "2026-03-01", "2026-03-05"),
                              ("prick_out", "2026-03-20", "2026-03-20")]))
        assert result["species_key"] == "tomato"
        assert result["action"] == "set_propagation_dates"

    def test_steps_that_already_have_the_dates_are_left_out_of_the_step(self, ctx: OpContext) -> None:
        ctx.project_manager.set_propagation_override("tomato", "indoor_sow", "2026-03-01", "2026-03-05")
        result = _one_step(ctx, lambda: apply_propagation_steps(
            ctx, "tomato", [("indoor_sow", "2026-03-01", "2026-03-05"),
                            ("prick_out", "2026-03-20", "2026-03-20")]))
        assert result["step_id"] == "prick_out"

    def test_reset_removes_the_override_and_undo_puts_it_back(self, ctx: OpContext) -> None:
        ctx.project_manager.set_propagation_override("tomato", "indoor_sow", "2026-03-01", "2026-03-05")
        result = _one_step(ctx, lambda: apply_propagation_steps(
            ctx, "tomato", [("indoor_sow", None, None)], action="reset_propagation_dates"))
        assert (result["start"], result["end"]) == (None, None)

    @pytest.mark.parametrize(
        ("writes", "code"),
        [
            ([("indoor_sow", "2026-03-05", "2026-03-01")], "inverted_dates"),
            ([("indoor_sow", "march", "2026-03-01")], "invalid_date"),
            ([("indoor_sow", "2026-03-01", None)], "invalid_date"),
            ([("indoor_sow", "2026-03-01", "2026-03-05")], "unchanged"),
            ([("indoor_sow", None, None)], "no_override"),
        ],
    )
    def test_refusals(self, ctx: OpContext, writes: list[Any], code: str) -> None:
        if code == "unchanged":
            ctx.project_manager.set_propagation_override("tomato", "indoor_sow", "2026-03-01", "2026-03-05")
        if code == "no_override":
            ctx.project_manager.set_propagation_override("tomato", "transplant", "2026-05-01", "2026-05-01")
        _refused(ctx, code, lambda: apply_propagation_steps(ctx, "tomato", writes))

    def test_a_batch_with_one_bad_step_applies_nothing(self, ctx: OpContext) -> None:
        _refused(ctx, "inverted_dates", lambda: apply_propagation_steps(
            ctx, "tomato", [("indoor_sow", "2026-03-01", "2026-03-05"),
                            ("prick_out", "2026-03-21", "2026-03-20")]))

    def test_the_operations_check_the_step_and_the_species_first(self, ctx: OpContext) -> None:
        _refused(ctx, "unknown_step", lambda: set_propagation_dates(
            ctx, species_key="tomato", step_id="bloom", start="2026-03-01", end="2026-03-02"))
        _refused(ctx, "unknown_species", lambda: set_propagation_dates(
            ctx, species_key="tomato", step_id="indoor_sow", start="2026-03-01", end="2026-03-02"))
        _refused(ctx, "unknown_species", lambda: reset_propagation_dates(
            ctx, species_key="  ", step_id="indoor_sow"))
        _refused(ctx, "unknown_species", lambda: reset_propagation_dates(
            ctx, species_key="tomato", step_id="indoor_sow"))


# ------------------------------------------------------------------ crop rotation

RECORD = {"year": 2025, "season": "spring", "species_name": "Solanum tuberosum",
          "common_name": "Potato", "family": "Solanaceae", "nutrient_demand": "heavy"}


class TestPlantingRecords:
    def test_it_replaces_the_beds_records_in_one_step(self, ctx: OpContext) -> None:
        bed = _bed(ctx)
        result = _one_step(ctx, lambda: set_planting_records(ctx, bed_id=bed, records=[RECORD]))
        assert (result["removed"], result["added"]) == (0, 1)
        assert result["records"][0]["common_name"] == "Potato"
        assert result["records"][0]["bed_id"] == bed

    def test_other_beds_and_unreadable_rows_are_kept_exactly(self, ctx: OpContext) -> None:
        a, b = _bed(ctx), _bed(ctx)
        broken = {"area_id": a, "season": "spring"}  # no year: it cannot be read
        other = {**RECORD, "area_id": b, "common_name": "Kale"}
        ctx.project_manager.set_crop_rotation({"records": [broken, other], "future": [1]})
        set_planting_records(ctx, bed_id=a, records=[RECORD])
        rows = ctx.project_manager.crop_rotation
        assert rows["future"] == [1], "keys of the dict this feature does not know stay"
        assert broken in rows["records"] and other in rows["records"]
        assert [r for r in rows["records"] if r.get("common_name") == "Potato"]

    def test_an_empty_list_removes_the_beds_records(self, ctx: OpContext) -> None:
        bed = _bed(ctx)
        set_planting_records(ctx, bed_id=bed, records=[RECORD, {**RECORD, "year": 2024}])
        result = _one_step(ctx, lambda: set_planting_records(ctx, bed_id=bed, records=[]))
        assert (result["removed"], result["added"]) == (2, 0)

    def test_the_bed_id_is_canonicalised(self, ctx: OpContext) -> None:
        bed = _bed(ctx)
        result = set_planting_records(ctx, bed_id=bed.upper(), records=[RECORD])
        assert result["bed_id"] == bed

    @pytest.mark.parametrize(
        "object_type", [ObjectType.GARDEN_BED, ObjectType.RAISED_BED, ObjectType.GREENHOUSE,
                        ObjectType.COLD_FRAME],
    )
    def test_every_rotation_bed_type_takes_records(
        self, ctx: OpContext, object_type: ObjectType
    ) -> None:
        set_planting_records(ctx, bed_id=_bed(ctx, object_type), records=[RECORD])

    @pytest.mark.parametrize(
        "object_type", [ObjectType.CONTAINER, ObjectType.WALL_PLANTER, ObjectType.GENERIC_RECTANGLE],
    )
    def test_a_soil_container_has_no_rotation(self, ctx: OpContext, object_type: ObjectType) -> None:
        bed = _bed(ctx, object_type)
        _refused(ctx, "not_a_rotation_bed", lambda: set_planting_records(ctx, bed_id=bed, records=[RECORD]))

    @pytest.mark.parametrize(
        ("record", "code"),
        [
            ({**RECORD, "season": "monsoon"}, "invalid_season"),
            ({**RECORD, "nutrient_demand": "huge"}, "invalid_demand"),
            ({**RECORD, "species_name": "", "common_name": " "}, "empty_record"),
            ({**RECORD, "year": "2025"}, "invalid_year"),
            ({**RECORD, "year": True}, "invalid_year"),
            ({**RECORD, "year": 1850}, "invalid_year"),
            ({**RECORD, "family": 3}, "invalid_record"),
            ("a potato", "invalid_record"),
        ],
    )
    def test_an_invalid_record_is_refused_before_anything_changes(
        self, ctx: OpContext, record: Any, code: str
    ) -> None:
        bed = _bed(ctx)
        _refused(ctx, code, lambda: set_planting_records(ctx, bed_id=bed, records=[RECORD, record]))

    def test_unknown_malformed_and_repeated_requests(self, ctx: OpContext) -> None:
        bed = _bed(ctx)
        _refused(ctx, "unknown_bed", lambda: set_planting_records(
            ctx, bed_id="00000000-0000-0000-0000-000000000000", records=[RECORD]))
        _refused(ctx, "invalid_id", lambda: set_planting_records(ctx, bed_id="nope", records=[RECORD]))
        _refused(ctx, "not_a_list", lambda: set_planting_records(ctx, bed_id=bed, records="x"))  # type: ignore[arg-type]
        _refused(ctx, "unchanged", lambda: set_planting_records(ctx, bed_id=bed, records=[]))
        set_planting_records(ctx, bed_id=bed, records=[RECORD])
        _refused(ctx, "unchanged", lambda: set_planting_records(ctx, bed_id=bed, records=[RECORD]))

    def test_a_record_the_dialog_can_emit_is_accepted(self, ctx: OpContext) -> None:
        """Empty family and a record with only a common name: the Add dialog allows both."""
        bed = _bed(ctx)
        set_planting_records(ctx, bed_id=bed, records=[
            {"year": 2024, "season": "fall", "common_name": "Bean", "nutrient_demand": "fixer"}])

    def test_the_panels_edit_removes_one_equal_record_not_all(self, ctx: OpContext) -> None:
        from open_garden_planner.models.crop_rotation import PlantingRecord

        bed = _bed(ctx)
        twin = PlantingRecord(2025, "spring", "Solanum tuberosum", "Potato", "Solanaceae", "heavy", bed)
        replace_bed_records(ctx, bed, [twin, twin])
        _one_step(ctx, lambda: replace_bed_records(ctx, bed, [twin]))

    def test_listing_one_bed_or_all(self, ctx: OpContext) -> None:
        a, b = _bed(ctx), _bed(ctx)
        set_planting_records(ctx, bed_id=a, records=[RECORD, {**RECORD, "year": 2026}])
        set_planting_records(ctx, bed_id=b, records=[{**RECORD, "common_name": "Kale"}])
        one = list_planting_records(ctx, bed_id=a)
        assert one["bed_id"] == a and [r["year"] for r in one["records"]] == [2026, 2025]
        everything = list_planting_records(ctx, bed_id=None)
        assert everything["bed_id"] is None and len(everything["records"]) == 3
        assert {r["bed_id"] for r in everything["records"]} == {a, b}
        _refused(ctx, "unknown_bed", lambda: list_planting_records(
            ctx, bed_id="00000000-0000-0000-0000-000000000000"))

    def test_a_bed_is_not_a_soil_rule_bed(self) -> None:
        """The rule is the crop-rotation one, not ``is_bed_type`` (containers differ)."""
        from open_garden_planner.core.object_types import is_bed_type

        rotation = {t for t in ObjectType if plan_data.is_crop_rotation_bed(type("I", (), {"object_type": t})())}
        assert rotation == {ObjectType.GARDEN_BED, ObjectType.RAISED_BED, ObjectType.GREENHOUSE,
                            ObjectType.COLD_FRAME}
        assert rotation != {t for t in ObjectType if is_bed_type(t)}


# --------------------------------------------------------------------- amendments


class TestAmendmentPreferences:
    def test_the_read_lists_the_whole_library_grouped_like_the_dialog(self, ctx: OpContext) -> None:
        from open_garden_planner.services.amendment_loader import (
            get_default_loader,
            group_amendments,
        )

        prefs = get_amendment_preferences(ctx)
        library = get_default_loader().get_amendments()
        assert prefs["all_enabled"] and prefs["prefer_organic"]
        assert {r["amendment_id"] for r in prefs["amendments"]} == {a.id for a in library}
        assert prefs["enabled_amendment_ids"] == [r["amendment_id"] for r in prefs["amendments"]]
        for group, members in group_amendments(library).items():
            assert [r["amendment_id"] for r in prefs["amendments"] if r["group"] == group] == [
                a.id for a in members]

    def test_a_list_prefer_organic_and_all_in_one_step(self, ctx: OpContext) -> None:
        ids = [r["amendment_id"] for r in get_amendment_preferences(ctx)["amendments"]]
        result = _one_step(ctx, lambda: set_amendment_preferences(
            ctx, enabled_amendment_ids=ids[:2], prefer_organic=False))
        assert result["enabled_amendment_ids"] == sorted(ids[:2])
        assert result["all_enabled"] is False and result["prefer_organic"] is False
        assert result["action"] == "set_amendment_preferences"

    def test_omitted_leaves_the_other_value_alone_and_none_means_all(self, ctx: OpContext) -> None:
        ids = [r["amendment_id"] for r in get_amendment_preferences(ctx)["amendments"]]
        set_amendment_preferences(ctx, enabled_amendment_ids=ids[:1])
        only_organic = set_amendment_preferences(ctx, prefer_organic=False)
        assert only_organic["enabled_amendment_ids"] == ids[:1]
        everything = _one_step(ctx, lambda: set_amendment_preferences(ctx, enabled_amendment_ids=None))
        assert everything["all_enabled"] and everything["prefer_organic"] is False

    def test_every_id_is_stored_as_the_default_like_the_dialog_does(self, ctx: OpContext) -> None:
        ids = [r["amendment_id"] for r in get_amendment_preferences(ctx)["amendments"]]
        set_amendment_preferences(ctx, enabled_amendment_ids=ids[:1])
        set_amendment_preferences(ctx, enabled_amendment_ids=list(reversed(ids)))
        assert ctx.project_manager.enabled_amendments is None

    @pytest.mark.parametrize(
        ("kwargs", "code"),
        [
            ({"enabled_amendment_ids": ["no-such-substance"]}, "unknown_amendment"),
            ({"enabled_amendment_ids": "compost"}, "not_a_list"),
            ({"enabled_amendment_ids": [3]}, "not_a_list"),
            ({"prefer_organic": "yes"}, "not_a_flag"),
            ({}, "nothing_to_change"),
            ({"prefer_organic": True}, "unchanged"),
            ({"enabled_amendment_ids": None}, "unchanged"),
        ],
    )
    def test_refusals(self, ctx: OpContext, kwargs: dict[str, Any], code: str) -> None:
        _refused(ctx, code, lambda: set_amendment_preferences(ctx, **kwargs))

    def test_omitted_is_not_none(self) -> None:
        assert OMITTED is not None and repr(OMITTED) == "OMITTED"


# ---------------------------------------------------------------------- shopping


@pytest.fixture
def shop(ctx: OpContext) -> tuple[OpContext, str]:
    """A plan with three tomato plants: one shopping row, ``plant:solanum lycopersicum``."""
    for _ in range(3):
        plant = CircleItem(center_x=100, center_y=100, radius=20, object_type=ObjectType.PERENNIAL,
                           name="Tomato")
        plant.metadata["plant_species"] = {"common_name": "Tomato",
                                           "scientific_name": "Solanum lycopersicum"}
        plant.metadata["plant_instance"] = {}
        ctx.scene.addItem(plant)
    ctx.project_manager.set_location({"latitude": 50.0, "longitude": 8.0})  # keeps defaults
    rows = get_shopping_list(ctx)["items"]
    plants = [r for r in rows if r["category"] == "plants"]
    assert len(plants) == 1
    return ctx, str(plants[0]["item_id"])


class TestShoppingItem:
    def test_the_read_reports_prices_flags_and_the_grand_total(
        self, shop: tuple[OpContext, str]
    ) -> None:
        ctx, item = shop
        assert get_shopping_list(ctx)["grand_total"] is None
        set_shopping_item(ctx, item_id=item, price=2.5)
        row = next(r for r in get_shopping_list(ctx)["items"] if r["item_id"] == item)
        assert (row["price_each"], row["quantity"], row["total_cost"]) == (2.5, 3.0, 7.5)
        assert get_shopping_list(ctx)["grand_total"] == 7.5
        set_shopping_item(ctx, item_id=item, excluded=True)
        assert get_shopping_list(ctx)["grand_total"] is None, "an owned row leaves the total"
        assert next(r for r in get_shopping_list(ctx)["items"] if r["item_id"] == item)["excluded"]

    def test_the_flag_and_the_price_in_one_step(self, shop: tuple[OpContext, str]) -> None:
        ctx, item = shop
        result = _one_step(ctx, lambda: set_shopping_item(ctx, item_id=item, excluded=True, price=4.0))
        assert result == {"action": "set_shopping_item", "undo_description": "Edit shopping list item",
                          "item_id": item, "excluded": True, "price_each": 4.0}

    def test_the_owned_flag_is_named_by_its_value(self, shop: tuple[OpContext, str]) -> None:
        """r1 review: unticking "Have" was labelled "Mark shopping item as owned"."""
        ctx, item = shop
        owned = set_shopping_item(ctx, item_id=item, excluded=True)
        assert owned["undo_description"] == "Mark shopping item as owned"
        needed = set_shopping_item(ctx, item_id=item, excluded=False)
        assert needed["undo_description"] == "Mark shopping item as needed"

    def test_zero_is_a_price_and_clear_removes_it(self, shop: tuple[OpContext, str]) -> None:
        ctx, item = shop
        assert _one_step(ctx, lambda: set_shopping_item(ctx, item_id=item, price=0))["price_each"] == 0.0
        set_shopping_item(ctx, item_id=item, price=3.0)
        cleared = _one_step(ctx, lambda: set_shopping_item(ctx, item_id=item, clear_price=True))
        assert cleared["price_each"] is None

    @pytest.mark.parametrize(
        ("kwargs", "code"),
        [
            ({"price": -0.01}, "negative_price"),
            ({"price": float("nan")}, "invalid_price"),
            ({"price": float("inf")}, "invalid_price"),
            ({"price": True}, "invalid_price"),
            ({"price": 1.0, "clear_price": True}, "price_conflict"),
            ({"excluded": "yes"}, "not_a_flag"),
            ({}, "nothing_to_change"),
            ({"excluded": False}, "unchanged"),
            ({"clear_price": True}, "unchanged"),
        ],
    )
    def test_refusals(self, shop: tuple[OpContext, str], kwargs: dict[str, Any], code: str) -> None:
        ctx, item = shop
        _refused(ctx, code, lambda: set_shopping_item(ctx, item_id=item, **kwargs))

    def test_an_item_that_is_not_in_the_list_is_refused(self, shop: tuple[OpContext, str]) -> None:
        ctx, _item = shop
        _refused(ctx, "unknown_item", lambda: set_shopping_item(ctx, item_id="plant:nothing", excluded=True))
        _refused(ctx, "unknown_item", lambda: set_shopping_item(ctx, item_id="", excluded=True))

    def test_the_price_that_is_already_set_is_refused_and_a_new_one_is_not(
        self, shop: tuple[OpContext, str]
    ) -> None:
        ctx, item = shop
        set_shopping_item(ctx, item_id=item, price=2.0)
        _refused(ctx, "unchanged", lambda: set_shopping_item(ctx, item_id=item, price=2.0))
        _one_step(ctx, lambda: set_shopping_item(ctx, item_id=item, price=2.5))

    def test_the_dialog_body_takes_a_row_it_holds_without_a_lookup(self, ctx: OpContext) -> None:
        _one_step(ctx, lambda: apply_shopping_item(ctx, "plant:anything", excluded=True))
