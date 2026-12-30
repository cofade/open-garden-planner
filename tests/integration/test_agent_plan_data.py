"""Task status, propagation dates, crop-rotation records, amendment preferences and the
shopping list end to end (#821, ADR-084).

For each of the five areas: the user's action in the real widget is ONE undo step that
Ctrl+Z reverses, and the MCP tool (driven through a real client over the app's own
provider graph) is one undo step too. Both run the same operation body, so what an
agent writes shows in the widgets, and the other way round.
"""

from __future__ import annotations

import copy
import datetime
from typing import Any

import pytest
from PyQt6.QtWidgets import QLabel, QMessageBox, QPushButton

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.models.crop_rotation import PlantingRecord
from open_garden_planner.services.task_status import effective_status
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from tests.agent_api_helpers import start_server
from tests.integration.test_agent_api_writes import TOKEN, _run

#: A fixed plan day (pinned into the window's SimClock): the test must not drift
#: when the suite runs across midnight.
TODAY = datetime.date(2026, 6, 15)
FROST_TODAY = {"frost_dates": {"last_spring_frost": TODAY.strftime("%m-%d")}}
#: A tomato whose harvest window opens on the day of the last frost (as in
#: test_calendar_task_convergence): with the frost date set to today the task is due now.
SPECIES = {
    "scientific_name": "Solanum lycopersicum", "common_name": "Tomato", "source_id": "12345",
    "harvest_start": 0, "harvest_end": 0,
}
HARVEST_ID = f"12345:harvest:{TODAY.year}"
RECORD = {"year": 2025, "season": "spring", "species_name": "Solanum tuberosum",
          "common_name": "Potato", "family": "Solanaceae", "nutrient_demand": "heavy"}


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._sim_clock.set_date(TODAY)
    win.canvas_view.set_snap_enabled(False)
    try:
        yield win
    finally:
        win._stop_agent_api()


def call_tools(win: GardenPlannerApp, qtbot: Any, calls: list[tuple[str, dict[str, Any]]]) -> list[Any]:
    """Call the tools in order over one real MCP session; the results, in order."""
    server, _ = start_server(win._agent_host.build_dispatcher(), write_token=TOKEN, writes_enabled=True)
    results: list[Any] = []

    async def body(ctx: Any) -> None:
        http_client, ClientSession, url = ctx
        async with (
            http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            for name, args in calls:
                results.append(await session.call_tool(name, args))

    try:
        _run(server, body, qtbot)
    finally:
        server.stop()
    return results


def ok(result: Any) -> dict[str, Any]:
    assert not result.isError, result.content
    return dict(result.structuredContent)


def refusal(result: Any) -> str:
    assert result.isError
    return " ".join(getattr(part, "text", "") for part in result.content)


def stack(win: GardenPlannerApp) -> Any:
    return win.canvas_view.command_manager


def stored(win: GardenPlannerApp) -> dict[str, Any]:
    pm = win._project_manager
    return copy.deepcopy({
        "tasks": pm.task_states, "completions": sorted(pm.task_completions),
        "propagation": pm.propagation_overrides, "rotation": pm.crop_rotation,
        "enabled": pm.enabled_amendments, "organic": pm.prefer_organic,
        "prices": pm.shopping_list_prices, "excluded": sorted(pm.excluded_shopping_items),
    })


def one_step(win: GardenPlannerApp, action: Any) -> dict[str, Any]:
    """``action`` pushes exactly one undo step and one Ctrl+Z restores the stored data.

    Returns the stored data as ``action`` left it (before the undo)."""
    before, depth = stored(win), stack(win).undo_depth
    action()
    assert stack(win).undo_depth == depth + 1
    after = stored(win)
    assert after != before
    stack(win).undo()
    assert stored(win) == before
    assert stack(win).undo_depth == depth
    return after


def add_tomato(win: GardenPlannerApp) -> CircleItem:
    plant = CircleItem(center_x=100, center_y=100, radius=20, object_type=ObjectType.TREE, name="Tomato")
    plant.metadata["plant_species"] = dict(SPECIES)
    win.canvas_scene.addItem(plant)
    win._project_manager.set_location(dict(FROST_TODAY))
    return plant


def buttons(win: GardenPlannerApp, text: str) -> list[QPushButton]:
    return [b for b in win.tasks_view.findChildren(QPushButton) if b.text() == text]


def labels(win: GardenPlannerApp) -> list[str]:
    return [label.text() for label in win.tasks_view.findChildren(QLabel)]


def manual_task(win: GardenPlannerApp, task_id: str = "m1") -> str:
    from open_garden_planner.models.task import ManualTask

    task = ManualTask(date=TODAY.isoformat(), title="Water the beds", notes="")
    task.id = task_id
    win._project_manager.set_manual_task(task)
    win.tasks_view.refresh()
    return task_id


# --------------------------------------------------------------------- task status


def test_done_snooze_unsnooze_dismiss_reopen_on_the_tasks_tab(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PyQt6.QtWidgets import QMenu

    pm = window._project_manager
    task = manual_task(window)
    # Done, and Reopen on the done row
    one_step(window, buttons(window, "Done")[0].click)
    window.tasks_view.refresh()
    buttons(window, "Done")[0].click()
    window.tasks_view.refresh()
    assert pm.task_states[task] == {"status": "done", "done_date": TODAY.isoformat()}
    one_step(window, buttons(window, "Reopen")[0].click)
    buttons(window, "Reopen")[0].click()
    assert task not in pm.task_states
    # Snooze (the first menu entry: one day), and Un-snooze on the snoozed row
    window.tasks_view.refresh()
    monkeypatch.setattr(QMenu, "exec", lambda menu, *_a: menu.actions()[0].trigger())
    one_step(window, buttons(window, "Snooze")[0].click)
    buttons(window, "Snooze")[0].click()
    until = (TODAY + datetime.timedelta(days=1)).isoformat()
    assert pm.task_states[task] == {"status": "open", "snooze_until": until}
    window.tasks_view.refresh()
    one_step(window, buttons(window, "Un-snooze")[0].click)


def test_dismiss_on_the_tasks_tab_is_one_undo_step(window: GardenPlannerApp, qtbot: Any) -> None:
    (bed,) = call_tools(window, qtbot, [("create_object", {
        "object_type": "RAISED_BED", "x": 500.0, "y": 500.0, "width": 300.0, "height": 200.0})])
    bed_id = ok(bed)["item_id"]
    call_tools(window, qtbot, [("set_succession_plan", {
        "bed_id": bed_id, "year": TODAY.year,
        "entries": [{"species_key": "lactuca sativa", "common_name": "Lettuce",
                     "start_date": TODAY.isoformat(),
                     "end_date": (TODAY + datetime.timedelta(days=30)).isoformat(), "notes": ""}]})])
    window.tasks_view.refresh()
    assert buttons(window, "Dismiss"), "a succession task can be dismissed"
    one_step(window, buttons(window, "Dismiss")[0].click)


def test_the_calendar_done_toggle_is_one_undo_step_and_the_surfaces_agree(
    window: GardenPlannerApp,
) -> None:
    add_tomato(window)
    pm = window._project_manager
    view = window.calendar_view
    view.refresh()
    assert HARVEST_ID in {t.task_id for t in view._current_dashboard_tasks}

    one_step(window, lambda: view._on_task_toggled(HARVEST_ID, True))
    view._on_task_toggled(HARVEST_ID, True)
    assert effective_status(pm.task_states[HARVEST_ID], TODAY) == "done"
    view.refresh()
    assert HARVEST_ID not in {t.task_id for t in view._current_dashboard_tasks}
    window.tasks_view.refresh()
    assert "Done (1)" in labels(window), "the Tasks tab lists it under Done"

    # unchecking the toggle again is Reopen; a toggle that changes nothing pushes no step
    depth = stack(window).undo_depth
    view._on_task_toggled(HARVEST_ID, True)
    assert stack(window).undo_depth == depth, "a repeat does nothing, silently"
    one_step(window, lambda: view._on_task_toggled(HARVEST_ID, False))


def test_an_agent_marks_a_task_done_and_both_tabs_show_it(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    add_tomato(window)
    pm = window._project_manager
    depth = stack(window).undo_depth
    done, again, undone = call_tools(window, qtbot, [
        ("set_task_status", {"task_id": HARVEST_ID, "status": "done"}),
        ("set_task_status", {"task_id": HARVEST_ID, "status": "done"}),
        ("undo", {}),
    ])
    value = ok(done)
    assert (value["status"], value["done_date"]) == ("done", TODAY.isoformat())
    assert "already has the status" in refusal(again)
    assert ok(undone)["command_description"] == "Complete task"
    assert HARVEST_ID not in pm.task_states and stack(window).undo_depth == depth

    call_tools(window, qtbot, [("set_task_status", {"task_id": HARVEST_ID, "status": "done"})])
    window.calendar_view.refresh()
    assert HARVEST_ID not in {t.task_id for t in window.calendar_view._current_dashboard_tasks}
    window.tasks_view.refresh()
    assert effective_status(pm.task_states[HARVEST_ID], TODAY) == "done"
    assert not buttons(window, "Done"), "the Tasks tab lists it as done, not open"
    assert buttons(window, "Reopen"), "...with a Reopen button"


def test_an_agent_snoozes_dismisses_and_refuses(window: GardenPlannerApp, qtbot: Any) -> None:
    add_tomato(window)
    task = manual_task(window)
    soon = (TODAY + datetime.timedelta(days=3)).isoformat()
    results = call_tools(window, qtbot, [
        ("set_task_status", {"task_id": task, "status": "snoozed", "snooze_until": soon}),
        ("set_task_status", {"task_id": task, "status": "snoozed", "snooze_until": TODAY.isoformat()}),
        ("set_task_status", {"task_id": HARVEST_ID, "status": "dismissed"}),
        ("set_task_status", {"task_id": task, "status": "dismissed"}),
        ("set_task_status", {"task_id": "no-such-task", "status": "done"}),
        ("set_task_status", {"task_id": task, "status": "done", "snooze_until": soon}),
        ("get_tasks", {"today": TODAY.isoformat()}),
    ])
    assert ok(results[0])["snooze_until"] == soon
    assert "is not after the plan's current day" in refusal(results[1])
    assert "task is part of the schedule" in refusal(results[2])
    assert "delete_manual_task" in refusal(results[3])
    assert "No task has id" in refusal(results[4])
    assert "only goes with status 'snoozed'" in refusal(results[5])
    listed = {t["task_id"]: t for t in ok(results[6])["tasks"]}
    assert listed[task]["status"] == "snoozed" and listed[task]["snooze_until"] == soon
    assert window._project_manager.task_states[task] == {"status": "open", "snooze_until": soon}


# ---------------------------------------------------------------- propagation dates


def test_the_calendar_gesture_is_one_undo_step_and_reset_is_one_step(window: GardenPlannerApp) -> None:
    add_tomato(window)
    view = window.calendar_view
    species = "solanum lycopersicum"
    gesture = (species, [("indoor_sow", "2027-02-20", "2027-03-05"), ("prick_out", "2027-03-20", "2027-03-20")])

    after = one_step(window, lambda: view._on_steps_date_changed(gesture))
    assert set(after["propagation"][species]) == {"indoor_sow", "prick_out"}
    view._on_steps_date_changed(gesture)  # again, for real
    after = one_step(window, lambda: view._on_step_date_reset(species, "prick_out"))
    assert set(after["propagation"][species]) == {"indoor_sow"}
    view._on_step_date_reset(species, "prick_out")
    depth = stack(window).undo_depth
    view._on_step_date_reset(species, "prick_out")  # nothing stored any more: silent
    assert stack(window).undo_depth == depth


def test_an_agent_sets_and_resets_propagation_dates(window: GardenPlannerApp, qtbot: Any) -> None:
    add_tomato(window)
    species = "solanum lycopersicum"
    results = call_tools(window, qtbot, [
        ("create_object", {"object_type": "PERENNIAL", "x": 800.0, "y": 600.0, "radius": 20.0,
                           "species": "Tomato"}),
        ("set_propagation_dates", {"species_key": species, "step_id": "prick_out",
                                   "start": "2027-03-20", "end": "2027-03-20"}),
        ("set_propagation_dates", {"species_key": species, "step_id": "prick_out",
                                   "start": "2027-03-21", "end": "2027-03-20"}),
        ("set_propagation_dates", {"species_key": "no such plant", "step_id": "prick_out",
                                   "start": "2027-03-20", "end": "2027-03-20"}),
        ("reset_propagation_dates", {"species_key": species, "step_id": "prick_out"}),
        ("reset_propagation_dates", {"species_key": species, "step_id": "prick_out"}),
        ("undo", {}),
    ])
    ok(results[0])
    assert ok(results[1])["species_key"] == species
    assert "cannot end before it starts" in refusal(results[2])
    assert "No plant of the plan has propagation data" in refusal(results[3])
    assert ok(results[4])["start"] is None
    assert "has no stored dates" in refusal(results[5])
    ok(results[6])
    assert window._project_manager.propagation_overrides[species]["prick_out"] == {
        "start": "2027-03-20", "end": "2027-03-20"}, "the undo of the reset put the dates back"


# ------------------------------------------------------------------- crop rotation


def _select_bed(win: GardenPlannerApp) -> Any:
    from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem

    bed = RectangleItem(0, 0, 300, 200, object_type=ObjectType.RAISED_BED)
    win.canvas_scene.addItem(bed)
    win.canvas_scene.clearSelection()
    bed.setSelected(True)
    assert win.crop_rotation_panel._current_area_id == str(bed.item_id)
    return bed


def _answer_dialog(monkeypatch: pytest.MonkeyPatch, record: PlantingRecord | None) -> None:
    from open_garden_planner.ui.dialogs.add_planting_record_dialog import AddPlantingRecordDialog

    monkeypatch.setattr(AddPlantingRecordDialog, "exec", lambda _self: True)
    monkeypatch.setattr(AddPlantingRecordDialog, "get_record", lambda _self: record)


def test_the_crop_rotation_panel_add_edit_delete_are_each_one_undo_step(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    bed = _select_bed(window)
    area = str(bed.item_id)
    panel = window.crop_rotation_panel
    potato = PlantingRecord(2025, "spring", "Solanum tuberosum", "Potato", "Solanaceae", "heavy", area)
    kale = PlantingRecord(2026, "fall", "Brassica oleracea", "Kale", "Brassicaceae", "heavy", area)

    _answer_dialog(monkeypatch, potato)
    one_step(window, panel._on_add_record)
    panel._on_add_record()
    assert [r.common_name for r in window._crop_rotation_service.history.records] == ["Potato"]
    assert panel._history_list.count() == 1

    def select_first() -> None:
        panel._history_list.setCurrentRow(0)

    select_first()
    _answer_dialog(monkeypatch, kale)
    one_step(window, panel._on_edit_record)
    select_first()
    panel._on_edit_record()
    assert [r.common_name for r in window._crop_rotation_service.history.records] == ["Kale"]

    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    select_first()
    one_step(window, panel._on_delete_record)
    assert [r.common_name for r in window._crop_rotation_service.history.records] == ["Kale"], (
        "the undo of the delete rebuilt the service's history"
    )


def test_an_agent_replaces_a_beds_records_and_the_panel_shows_them(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    bed = _select_bed(window)
    area = str(bed.item_id)
    other = {**RECORD, "area_id": "someone-else", "common_name": "Kale"}
    window._project_manager.set_crop_rotation({"records": [other]})
    depth = stack(window).undo_depth
    results = call_tools(window, qtbot, [
        ("set_planting_records", {"bed_id": area, "records": [RECORD]}),
        ("list_planting_records", {"bed_id": area}),
        ("set_planting_records", {"bed_id": area, "records": [RECORD]}),
        ("set_planting_records", {"bed_id": area, "records": [{**RECORD, "season": "monsoon"}]}),
        ("list_planting_records", {}),
        ("undo", {}),
    ])
    assert ok(results[0])["added"] == 1
    assert [r["common_name"] for r in ok(results[1])["records"]] == ["Potato"]
    assert "already has exactly those records" in refusal(results[2])
    assert "is not one of spring, summer, fall, winter" in refusal(results[3])
    assert {r["common_name"] for r in ok(results[4])["records"]} == {"Potato", "Kale"}
    ok(results[5])
    assert window._project_manager.crop_rotation == {"records": [other]}
    assert stack(window).undo_depth == depth

    call_tools(window, qtbot, [("set_planting_records", {"bed_id": area, "records": [RECORD]})])
    window.canvas_scene.clearSelection()
    bed.setSelected(True)
    assert window.crop_rotation_panel._history_list.count() == 1, "the panel lists what the agent stored"


# ----------------------------------------------------------- amendment preferences


def _dialog(win: GardenPlannerApp) -> Any:
    from open_garden_planner.ui.dialogs import AmendmentPlanDialog

    return AmendmentPlanDialog(
        parent=win, canvas_scene=win.canvas_scene, soil_service=win._soil_service,
        project_manager=win._project_manager, operation_context=win._agent_host.op_context,
    )


def test_the_amendment_dialog_edits_are_each_one_undo_step(window: GardenPlannerApp, qtbot: Any) -> None:
    dialog = _dialog(window)
    qtbot.addWidget(dialog)
    pm = window._project_manager
    first = next(iter(dialog._library_checkboxes))

    after = one_step(window, lambda: dialog._library_checkboxes[first].setChecked(False))
    assert after["enabled"] is not None and first not in after["enabled"]
    after = one_step(window, lambda: dialog._prefer_organic_check.setChecked(False))
    assert after["organic"] is False
    pm.set_enabled_amendments([first])  # the state the "Enable all" button resets
    after = one_step(window, dialog._reset_library_button.click)
    assert after["enabled"] is None and pm.enabled_amendments == [first]


def test_an_agent_changes_the_preferences_and_omitted_is_not_null(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    pm = window._project_manager
    prefs, = call_tools(window, qtbot, [("get_amendment_preferences", {})])
    ids = [a["amendment_id"] for a in ok(prefs)["amendments"]]
    results = call_tools(window, qtbot, [
        ("set_amendment_preferences", {"enabled_amendment_ids": ids[:2]}),
        ("set_amendment_preferences", {"prefer_organic": False}),  # the list is OMITTED
        ("get_amendment_preferences", {}),
        ("set_amendment_preferences", {"enabled_amendment_ids": None}),  # null: all of them
        ("set_amendment_preferences", {"enabled_amendment_ids": ["no-such-substance"]}),
        ("set_amendment_preferences", {}),
        ("undo", {}),
    ])
    assert ok(results[0])["enabled_amendment_ids"] == sorted(ids[:2])
    assert ok(results[1])["enabled_amendment_ids"] == sorted(ids[:2]), "an omitted list stays"
    read = ok(results[2])
    assert read["prefer_organic"] is False and not read["all_enabled"]
    assert ok(results[3])["all_enabled"] and ok(results[3])["prefer_organic"] is False
    assert "Unknown amendment id" in refusal(results[4])
    assert "Pass enabled_amendment_ids (a list" in refusal(results[5])
    ok(results[6])
    assert pm.enabled_amendments == sorted(ids[:2]) and pm.prefer_organic is False


# --------------------------------------------------------------------- shopping list


def _shopping_dialog(win: GardenPlannerApp) -> Any:
    from open_garden_planner.services.shopping_list_service import ShoppingListService
    from open_garden_planner.ui.dialogs import ShoppingListDialog

    service = ShoppingListService(win.canvas_scene, win._soil_service, win._project_manager)
    return ShoppingListDialog(service=service, parent=win, operation_context=win._agent_host.op_context)


def test_the_shopping_dialog_have_and_price_edits_are_each_one_undo_step(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    from PyQt6.QtCore import Qt

    from open_garden_planner.ui.dialogs.shopping_list_dialog import _COL_HAVE, _COL_PRICE

    add_tomato(window)
    dialog = _shopping_dialog(window)
    qtbot.addWidget(dialog)
    pm = window._project_manager
    row = next(i for i, item in enumerate(dialog._row_items) if item is not None)
    item = dialog._row_items[row]

    after = one_step(
        window, lambda: dialog._table.item(row, _COL_HAVE).setCheckState(Qt.CheckState.Checked)
    )
    assert after["excluded"] == [item.id]

    after = one_step(window, lambda: dialog._table.item(row, _COL_PRICE).setText("2.5"))
    assert after["prices"] == {item.id: 2.5}
    dialog._table.item(row, _COL_PRICE).setText("3.0")  # a price for real, then clear it
    assert pm.shopping_list_prices == {item.id: 3.0} and item.price_each == 3.0
    after = one_step(window, lambda: dialog._table.item(row, _COL_PRICE).setText(""))
    assert after["prices"] == {} and item.price_each is None


def test_an_agent_sets_a_shopping_item_and_reads_it_back(window: GardenPlannerApp, qtbot: Any) -> None:
    add_tomato(window)
    pm = window._project_manager
    (rows,) = call_tools(window, qtbot, [("get_shopping_list", {})])
    item = next(r["item_id"] for r in ok(rows)["items"] if r["category"] == "plants")
    results = call_tools(window, qtbot, [
        ("set_shopping_item", {"item_id": item, "price": 2.5, "excluded": True}),
        ("get_shopping_list", {}),
        ("set_shopping_item", {"item_id": item, "price": -1}),
        ("set_shopping_item", {"item_id": "plant:nothing", "excluded": True}),
        ("set_shopping_item", {"item_id": item, "price": 2.5}),
        ("undo", {}),
    ])
    assert ok(results[0])["undo_description"] == "Edit shopping list item"
    row = next(r for r in ok(results[1])["items"] if r["item_id"] == item)
    assert (row["price_each"], row["excluded"]) == (2.5, True)
    assert "is negative" in refusal(results[2])
    assert "No shopping-list item has id" in refusal(results[3])
    assert "already is as asked" in refusal(results[4])
    ok(results[5])
    assert pm.shopping_list_prices == {} and not pm.is_shopping_item_excluded(item)


def test_agent_reads_back_propagation_overrides_over_mcp(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    """#1141: indoor_sow and transplant overrides can be read back over live MCP."""
    add_tomato(window)
    results = call_tools(window, qtbot, [
        ("create_object", {
            "object_type": "PERENNIAL", "x": 800.0, "y": 600.0, "radius": 20.0, "species": "Tomato"
        }),
        ("get_propagation_dates", {}),
        ("set_propagation_dates", {
            "species_key": "solanum lycopersicum",
            "step_id": "indoor_sow",
            "start": "2027-02-20",
            "end": "2027-03-05",
        }),
        ("set_propagation_dates", {
            "species_key": "solanum lycopersicum",
            "step_id": "transplant",
            "start": "2027-05-15",
            "end": "2027-05-15",
        }),
        ("get_propagation_dates", {"species_key": "Solanum Lycopersicum"}),
        ("reset_propagation_dates", {
            "species_key": "solanum lycopersicum",
            "step_id": "indoor_sow",
        }),
        ("get_propagation_dates", {}),
    ])
    ok(results[0])
    assert ok(results[1])["overrides"] == []
    ok(results[2])
    ok(results[3])
    both = ok(results[4])
    assert both["species_key"] == "solanum lycopersicum"
    assert [(o["step_id"], o["start"], o["end"]) for o in both["overrides"]] == [
        ("indoor_sow", "2027-02-20", "2027-03-05"),
        ("transplant", "2027-05-15", "2027-05-15"),
    ]
    ok(results[5])
    after_reset = ok(results[6])
    assert [(o["step_id"], o["start"], o["end"]) for o in after_reset["overrides"]] == [
        ("transplant", "2027-05-15", "2027-05-15"),
    ]
