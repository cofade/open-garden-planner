"""``list_journal_notes`` / ``add_journal_note`` / ``edit_journal_note`` /
``delete_journal_note`` (#820), and moving a journal pin with ``move_object`` and
``set_object_position``."""

from __future__ import annotations

import datetime

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.models.layer import Layer
from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.garden import (
    add_journal_note,
    delete_journal_note,
    edit_journal_note,
    list_journal_notes,
)
from open_garden_planner.ui.operations.objects import move_object, set_object_position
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
    context = make_context(qtbot)
    context.scene.add_layer(Layer(name="Notes"))
    return context


def _add(ctx: OpContext, **over: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "x": 400.0, "y": 300.0, "text": "Frogs returned", "date": None, "photo_file": None}
    args.update(over)
    return add_journal_note(ctx, **args)


def _edit(ctx: OpContext, note_id: str, **over: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "note_id": note_id, "text": None, "date": None, "photo_file": None,
        "remove_photo": False}
    args.update(over)
    return edit_journal_note(ctx, **args)


def _pin(ctx: OpContext, pin_id: str) -> JournalPinItem:
    item = ctx.scene.find_item_by_id(UUID(pin_id))
    assert isinstance(item, JournalPinItem)
    return item


def _state(ctx: OpContext) -> tuple[Any, int, int]:
    pins = sum(isinstance(i, JournalPinItem) for i in ctx.scene.items())
    return ctx.project_manager.garden_journal_notes, ctx.command_manager.undo_depth, pins


def test_the_specs() -> None:
    assert OPERATIONS["list_journal_notes"].effect == "read"
    for name in ("add_journal_note", "edit_journal_note", "delete_journal_note"):
        spec = OPERATIONS[name]
        assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
            "garden", "plan_write", "write_token", "one_step")


def test_add_creates_the_pin_and_the_note_in_one_undo_step(ctx: OpContext) -> None:
    before = _state(ctx)
    result = _add(ctx, text="  Frogs returned  \n")
    assert result["action"] == "add_journal_note"
    assert result["undo_description"] == "Add garden journal note"
    assert result["target_id"] is None
    assert ctx.command_manager.undo_depth == before[1] + 1
    note = ctx.project_manager.get_journal_note(result["record_id"])
    assert (note.text, note.date, note.scene_x, note.scene_y) == (
        "  Frogs returned", TODAY.isoformat(), 400.0, 300.0)
    pin = _pin(ctx, result["pin_id"])
    assert (pin.note_id, pin.scenePos().x(), pin.scenePos().y()) == (note.id, 400.0, 300.0)
    assert pin.layer_id == ctx.scene.active_layer.id, "the pin lands on the active layer"
    ctx.command_manager.undo()
    assert _state(ctx) == before
    ctx.command_manager.redo()
    assert ctx.project_manager.get_journal_note(result["record_id"]) is not None


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"text": ""}, "empty_text"),
        ({"text": " \n "}, "empty_text"),
        ({"text": 5}, "not_text"),
        ({"x": -50.0}, "outside_canvas"),
        ({"y": 10_000_000.0}, None),
        ({"x": float("nan")}, None),
        ({"x": float("inf")}, None),
        ({"date": "soon"}, None),
        ({"photo_file": "/x.png"}, "plan_not_saved"),
    ],
)
def test_add_refusals_change_nothing(ctx: OpContext, over: dict[str, Any], code: str | None) -> None:
    before = _state(ctx)
    with pytest.raises(ValueError) as refused:
        _add(ctx, **over)
    if code is not None:
        assert refused.value.code == code  # type: ignore[attr-defined]
    assert _state(ctx) == before


def test_add_on_a_locked_active_layer_is_refused_before_a_photo_is_copied(
    ctx: OpContext, tmp_path: Path
) -> None:
    folder = save_plan(ctx, tmp_path / "plan")
    folder.mkdir()
    image = write_image(tmp_path / "pond.png")
    ctx.scene.active_layer.locked = True
    before = _state(ctx)
    with pytest.raises(OperationRefused) as refused:
        _add(ctx, photo_file=str(image))
    assert refused.value.code == "locked_layer"
    assert _state(ctx) == before
    assert not (folder / "journal_photos").exists()


def test_add_with_a_photo_copies_it_next_to_the_saved_plan(ctx: OpContext, tmp_path: Path) -> None:
    folder = save_plan(ctx, tmp_path / "plan")
    folder.mkdir()
    image = write_image(tmp_path / "pond.png")
    result = _add(ctx, photo_file=str(image))
    stored = ctx.project_manager.get_journal_note(result["record_id"]).photo_path
    assert stored and stored.startswith("journal_photos/") and (folder / stored).is_file()


def test_list_reports_the_live_pin_position_not_the_stored_one(ctx: OpContext) -> None:
    result = _add(ctx, x=400.0, y=300.0, date="2026-05-01")
    pin = _pin(ctx, result["pin_id"])
    pin.setPos(450.0, 320.0)  # a user dragged it; the note's own scene_x stays at 400
    assert ctx.project_manager.get_journal_note(result["record_id"]).scene_x == 400.0
    notes = list_journal_notes(ctx)["notes"]
    assert [(n["note_id"], n["pin_id"], n["x"], n["y"], n["has_pin"]) for n in notes] == [
        (result["record_id"], result["pin_id"], 450.0, 320.0, True)]


def test_list_marks_the_pinless_harvest_note_and_sorts_newest_first(ctx: OpContext) -> None:
    from open_garden_planner.ui.operations.garden import add_harvest_record

    plant = add_plant(ctx)
    _add(ctx, text="Old", date="2026-01-01")
    _add(ctx, text="New", date="2026-06-01")
    add_harvest_record(ctx, target_id=plant, quantity=1, unit="kg", date="2026-03-01",
                       quality="", notes="", photo_file=None)
    notes = list_journal_notes(ctx)["notes"]
    assert [n["date"] for n in notes] == ["2026-06-01", "2026-03-01", "2026-01-01"]
    harvest = notes[1]
    assert (harvest["has_pin"], harvest["pin_id"], harvest["x"], harvest["y"]) == (
        False, None, None, None)
    assert harvest["tags"] == ["harvest"]


def test_edit_changes_the_given_fields_in_one_step_and_keeps_the_place(ctx: OpContext) -> None:
    added = _add(ctx)
    before = _state(ctx)
    result = _edit(ctx, added["record_id"], text="Frogs and a heron", date="2026-07-01")
    assert result["undo_description"] == "Edit garden journal note"
    assert result["pin_id"] == added["pin_id"]
    assert ctx.command_manager.undo_depth == before[1] + 1
    note = ctx.project_manager.get_journal_note(added["record_id"])
    assert (note.text, note.date, note.scene_x, note.scene_y) == (
        "Frogs and a heron", "2026-07-01", 400.0, 300.0)
    ctx.command_manager.undo()
    assert _state(ctx) == before


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({}, "nothing_to_change"),
        ({"text": "Frogs returned"}, "unchanged"),
        ({"text": ""}, "empty_text"),
        ({"date": "x"}, None),
        ({"remove_photo": True}, "no_photo"),
        ({"remove_photo": True, "photo_file": "/x.png"}, "photo_conflict"),
    ],
)
def test_edit_refusals_change_nothing(ctx: OpContext, over: dict[str, Any], code: str | None) -> None:
    added = _add(ctx, date="2026-05-01")
    before = _state(ctx)
    with pytest.raises(ValueError) as refused:
        _edit(ctx, added["record_id"], **over)
    if code is not None:
        assert refused.value.code == code  # type: ignore[attr-defined]
    assert _state(ctx) == before


def test_edit_and_delete_of_a_missing_note_are_refused(ctx: OpContext) -> None:
    _add(ctx)
    before = _state(ctx)
    for call in (lambda: _edit(ctx, "nope", text="x"),
                 lambda: delete_journal_note(ctx, note_id="nope")):
        with pytest.raises(OperationRefused) as refused:
            call()
        assert refused.value.code == "note_not_found"
    assert _state(ctx) == before


def test_delete_removes_pin_and_note_in_one_undo_step(ctx: OpContext) -> None:
    added = _add(ctx)
    before = _state(ctx)
    result = delete_journal_note(ctx, note_id=added["record_id"])
    assert result["undo_description"] == "Delete garden journal note"
    assert result["pin_id"] == added["pin_id"]
    assert _state(ctx)[0] == {} and _state(ctx)[2] == 0
    assert ctx.command_manager.undo_depth == before[1] + 1
    ctx.command_manager.undo()
    assert _state(ctx) == before
    assert _pin(ctx, added["pin_id"]).note_id == added["record_id"]


def test_delete_refuses_the_pinless_note_of_a_harvest_and_says_so(ctx: OpContext) -> None:
    from open_garden_planner.ui.operations.garden import add_harvest_record

    plant = add_plant(ctx)
    harvest = add_harvest_record(ctx, target_id=plant, quantity=1, unit="kg", date=None,
                                 quality="", notes="", photo_file=None)
    note_id = ctx.project_manager.get_harvest_history(plant).records[0].journal_note_id
    before = _state(ctx)
    with pytest.raises(OperationRefused) as refused:
        delete_journal_note(ctx, note_id=note_id)
    assert refused.value.code == "no_pin"
    assert "delete_harvest_record" in str(refused.value)
    assert _state(ctx) == before
    assert harvest["record_id"]


def test_delete_refuses_a_pin_on_a_locked_layer(ctx: OpContext) -> None:
    added = _add(ctx)
    ctx.scene.active_layer.locked = True
    before = _state(ctx)
    with pytest.raises(OperationRefused) as refused:
        delete_journal_note(ctx, note_id=added["record_id"])
    assert refused.value.code == "locked_layer"
    assert _state(ctx) == before


# -- moving a pin with the two scene tools -------------------------------------------


def test_set_object_position_moves_a_pin_and_list_reports_exactly_that_point(ctx: OpContext) -> None:
    added = _add(ctx, x=400.0, y=300.0)
    depth = ctx.command_manager.undo_depth
    result = set_object_position(ctx, item_id=added["pin_id"], x=1234.5, y=678.25)
    assert (result["x"], result["y"]) == (1234.5, 678.25)
    assert ctx.command_manager.undo_depth == depth + 1
    note = list_journal_notes(ctx)["notes"][0]
    assert (note["x"], note["y"]) == (1234.5, 678.25)
    ctx.command_manager.undo()
    note = list_journal_notes(ctx)["notes"][0]
    assert (note["x"], note["y"]) == (400.0, 300.0)


def test_move_object_moves_a_pin_by_an_offset_north_is_positive(ctx: OpContext) -> None:
    added = _add(ctx, x=400.0, y=300.0)
    depth = ctx.command_manager.undo_depth
    result = move_object(ctx, item_id=added["pin_id"], dx=50.0, dy=-100.0)
    assert (result["x"], result["y"]) == (450.0, 200.0)
    assert ctx.command_manager.undo_depth == depth + 1
    assert result["undo_description"] == "Move item"
    ctx.command_manager.undo()
    assert (_pin(ctx, added["pin_id"]).scenePos().x(), _pin(ctx, added["pin_id"]).scenePos().y()) == (
        400.0, 300.0)


def test_a_pin_move_is_clamped_to_the_canvas_like_any_object(ctx: OpContext) -> None:
    canvas = ctx.scene.canvas_rect
    added = _add(ctx, x=canvas.width() - 20.0, y=300.0)
    result = move_object(ctx, item_id=added["pin_id"], dx=10_000.0, dy=0.0)
    assert result["x"] == pytest.approx(canvas.width())
    assert result["y"] == pytest.approx(300.0)
    with pytest.raises(ValueError, match="already at the canvas edge"):
        move_object(ctx, item_id=added["pin_id"], dx=500.0, dy=0.0)


def test_a_pin_move_that_changes_nothing_is_refused(ctx: OpContext) -> None:
    added = _add(ctx, x=400.0, y=300.0)
    depth = ctx.command_manager.undo_depth
    with pytest.raises(ValueError, match="nothing to change"):
        set_object_position(ctx, item_id=added["pin_id"], x=400.0, y=300.0)
    assert ctx.command_manager.undo_depth == depth


def test_a_pin_on_a_locked_layer_is_not_moved_and_a_bed_is_unaffected(ctx: OpContext) -> None:
    added = _add(ctx)
    ctx.scene.active_layer.locked = True
    with pytest.raises(ValueError, match="locked layer"):
        move_object(ctx, item_id=added["pin_id"], dx=10.0, dy=0.0)
    bed = add_bed(ctx)
    ctx.scene.active_layer.locked = False
    assert move_object(ctx, item_id=bed, dx=10.0, dy=0.0)["action"] == "move"


def test_other_scene_tools_still_refuse_a_pin(ctx: OpContext) -> None:
    from open_garden_planner.ui.operations.objects import delete_object

    added = _add(ctx)
    with pytest.raises(ValueError, match="journal pin"):
        delete_object(ctx, item_id=added["pin_id"])


def test_save_and_reload_keeps_the_note_and_the_moved_pin(ctx: OpContext, tmp_path: Path) -> None:
    from open_garden_planner.core.project import ProjectManager
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene

    added = _add(ctx)
    set_object_position(ctx, item_id=added["pin_id"], x=900.0, y=800.0)
    path = tmp_path / "plan.ogp"
    ctx.project_manager.save(ctx.scene, path)
    scene = CanvasScene()
    reloaded = ProjectManager()
    reloaded.load(scene, path)
    note = reloaded.get_journal_note(added["record_id"])
    assert (note.text, note.scene_x, note.scene_y) == ("Frogs returned", 900.0, 800.0)
    pins = [i for i in scene.items() if isinstance(i, JournalPinItem)]
    assert [(p.note_id, p.scenePos().x(), p.scenePos().y()) for p in pins] == [
        (added["record_id"], 900.0, 800.0)]


def test_edit_refuses_an_empty_date(ctx: OpContext) -> None:
    note_id = _add(ctx)["record_id"]
    before = _state(ctx)
    with pytest.raises(OperationRefused) as refused:
        _edit(ctx, note_id, date="")
    assert refused.value.code == "empty_date"
    assert _state(ctx) == before
