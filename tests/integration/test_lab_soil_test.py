"""A laboratory (ppm) soil test over a real MCP client and through the dialog (#1169).

The acceptance of #1169: an agent records a lab report and ``list_soil_tests``
shows the same record the Soil Test dialog's Lab mode produces for the same
input; one undo removes it; ``edit_lab_soil_test`` changes one ppm value in one
undo step; every refusal leaves the plan and the undo depth untouched.
"""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtWidgets import QDialog, QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.ui.dialogs import SoilTestDialog
from tests.integration.test_agent_garden_records import (
    _add_bed,
    _calls,
    _depth,
    _snapshot,
    _text,
)


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    get_settings().show_welcome_on_startup = False
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Discard
    )
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win.canvas_view.set_snap_enabled(False)
    try:
        yield win
    finally:
        win._stop_agent_api()


LAB = {"n_ppm": 40.0, "p_ppm": 12.5, "s_ppm": 8.0}


def test_lab_record_edit_and_undo_over_mcp(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    window._project_manager.set_location({"latitude": 52.5, "longitude": 13.4})
    requests: list[bool] = []
    monkeypatch.setattr(window._forecast_holder, "request_forecast",
                        lambda force=False: requests.append(force))
    bed = _add_bed(window)
    start, depth = _snapshot(window), _depth(window)

    results = _calls(window, qtbot, [
        ("record_lab_soil_test", {"bed_id": bed, "date": "2026-04-01", "ppm": LAB,
                                  "ph": 6.4, "soil_texture": "loamy", "notes": "lab"}),
        ("list_soil_tests", {"bed_id": bed}),
        lambda r: ("edit_lab_soil_test", {
            "bed_id": bed, "record_id": r[1].structuredContent["records"][0]["record_id"],
            "ppm": {**LAB, "n_ppm": 55.0}, "ph": 6.4, "soil_texture": "loamy",
            "notes": "lab"}),
        ("list_soil_tests", {"bed_id": bed}),
        ("undo", {}),
        ("undo", {}),
    ])
    # Undo/redo also schedule a refresh when the calendar is visible.
    monkeypatch.setattr(window.calendar_view, "isVisible", lambda: True)
    window.calendar_view._on_refresh_timer()
    assert requests == [], "A local soil edit must not send garden coordinates"
    recorded, listed, edited, relisted, *undone = results
    assert not any(r.isError for r in results), [_text(r) for r in results]
    assert recorded.structuredContent["action"] == "record_lab_soil_test"
    assert recorded.structuredContent["undo_description"] == "Add soil test"
    [first] = listed.structuredContent["records"]
    assert (first["mode"], first["n_ppm"], first["p_ppm"], first["s_ppm"]) == (
        "lab", 40.0, 12.5, 8.0)
    assert first["record_id"] == recorded.structuredContent["record_id"]
    assert edited.structuredContent["action"] == "edit_lab_soil_test"
    assert edited.structuredContent["undo_description"] == "Edit soil test"
    [second] = relisted.structuredContent["records"]
    assert (second["record_id"], second["n_ppm"]) == (first["record_id"], 55.0)
    assert [u.structuredContent["command_description"] for u in undone] == [
        "Edit soil test", "Add soil test"]
    assert _depth(window) == depth and _snapshot(window) == start


def test_the_dialogs_lab_save_is_the_agents_lab_record(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    bed = _add_bed(window)

    def accept(self: SoilTestDialog) -> QDialog.DialogCode:
        self.set_values(
            mode="lab", date="2026-04-01", ph=6.4, ppm=LAB,
            soil_texture="loamy", notes="lab",
        )
        self._on_save()
        return self.result()

    monkeypatch.setattr(SoilTestDialog, "exec", accept)
    depth = _depth(window)
    window._open_soil_test_dialog(bed, "South bed")
    assert _depth(window) == depth + 1
    from_gui = window._soil_service.get_history(bed).records[0]
    assert (from_gui.mode, from_gui.n_ppm, from_gui.p_ppm, from_gui.s_ppm) == (
        "lab", 40.0, 12.5, 8.0)
    assert window.canvas_view.command_manager.undo_description == "Add soil test"

    # The same input through the agent's tool leaves the same record (id aside).
    [recorded] = _calls(window, qtbot, [
        ("record_lab_soil_test", {"bed_id": bed, "date": "2026-04-01", "ppm": LAB,
                                  "ph": 6.4, "soil_texture": "loamy", "notes": "lab"}),
    ])
    assert not recorded.isError, _text(recorded)
    from_agent = window._soil_service.get_history(bed).latest
    assert from_agent is not None
    gui_dict, agent_dict = from_gui.to_dict(), from_agent.to_dict()
    gui_dict.pop("id")
    agent_dict.pop("id")
    assert gui_dict == agent_dict


def test_a_lab_to_kit_page_switch_saves_a_kit_record_without_ppm(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hidden Lab page's readings never leak into a kit save (#1190)."""
    bed = _add_bed(window)
    depth = _depth(window)

    def exec_dialog(self: SoilTestDialog) -> QDialog.DialogCode:
        self.set_values(mode="lab", date="2026-04-01", ph=6.4, ppm=LAB)
        self.set_values(mode="kit")  # the visible page; the readings stay hidden
        assert self.result_record().mode == "kit"
        assert self.result_record().n_ppm is None
        self._on_save()
        return self.result()

    monkeypatch.setattr(SoilTestDialog, "exec", exec_dialog)
    window._open_soil_test_dialog(bed, "South bed")
    records = window._soil_service.get_history(bed).records
    assert [(r.mode, r.n_ppm, r.p_ppm) for r in records] == [("kit", None, None)]
    assert _depth(window) == depth + 1
    window.canvas_view.command_manager.undo()
    assert window._soil_service.get_history(bed).records == []


def test_a_lab_save_with_an_out_of_range_date_is_still_validated(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lab-mode save runs the one lab operation, so its checks apply."""
    bed = _add_bed(window)
    depth = _depth(window)
    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        lambda _parent, title, text, *_a, **_k: warnings.append((title, text)),
    )
    seen: dict[str, Any] = {}

    def exec_dialog(self: SoilTestDialog) -> QDialog.DialogCode:
        self.set_values(mode="lab", date="1960-06-01", ppm=LAB)
        self._on_save()
        seen["result"] = self.result()
        return self.result()

    monkeypatch.setattr(SoilTestDialog, "exec", exec_dialog)
    window._open_soil_test_dialog(bed, "South bed")
    assert seen["result"] != QDialog.DialogCode.Accepted
    assert window._soil_service.get_history(bed).records == []
    assert _depth(window) == depth
    assert warnings == [
        ("Soil test not saved", "The date is outside the plan's supported range")]


def test_a_lab_refusal_changes_nothing(window: GardenPlannerApp, qtbot: Any) -> None:
    bed = _add_bed(window)
    start, depth = _snapshot(window), _depth(window)
    refused, listed = _calls(window, qtbot, [
        ("record_lab_soil_test", {"bed_id": bed, "date": "2026-04-01",
                                  "ppm": {"nitrogen": 40.0}}),
        ("list_soil_tests", {"bed_id": bed}),
    ])
    assert refused.isError and "unknown key 'nitrogen'" in _text(refused)
    assert listed.structuredContent["records"] == []
    assert _depth(window) == depth and _snapshot(window) == start


@pytest.mark.parametrize("bad", [True, "15.5", "high"], ids=["bool", "numeric-text", "text"])
def test_the_schema_refuses_coerced_ppm_values(
    window: GardenPlannerApp, qtbot: Any, bad: Any
) -> None:
    """StrictFloat: Pydantic must not turn True/"15.5" into a number before the check."""
    bed = _add_bed(window)
    start, depth = _snapshot(window), _depth(window)
    refused, listed = _calls(window, qtbot, [
        ("record_lab_soil_test", {"bed_id": bed, "date": "2026-04-01",
                                  "ppm": {"n_ppm": bad}}),
        ("list_soil_tests", {"bed_id": bed}),
    ])
    assert refused.isError, _text(refused)
    assert listed.structuredContent["records"] == []
    assert _depth(window) == depth and _snapshot(window) == start


def test_the_edit_schema_refuses_a_coerced_ppm_value(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    bed = _add_bed(window)
    [await_record] = _calls(window, qtbot, [
        ("record_lab_soil_test", {"bed_id": bed, "date": "2026-04-01", "ppm": LAB}),
    ])
    assert not await_record.isError, _text(await_record)
    record_id = await_record.structuredContent["record_id"]
    start, depth = _snapshot(window), _depth(window)
    refused = _calls(window, qtbot, [
        ("edit_lab_soil_test", {"bed_id": bed, "record_id": record_id,
                                "ppm": {"n_ppm": True}}),
    ])[0]
    assert refused.isError, _text(refused)
    assert _depth(window) == depth and _snapshot(window) == start


def test_a_non_canonical_bed_id_reaches_the_same_lab_record(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    bed = _add_bed(window)
    recorded, listed, edited = _calls(window, qtbot, [
        ("record_lab_soil_test", {"bed_id": bed.upper(), "date": "2026-04-01",
                                  "ppm": LAB}),
        ("list_soil_tests", {"bed_id": bed.upper()}),
        lambda r: ("edit_lab_soil_test", {
            "bed_id": bed.upper(), "record_id": r[0].structuredContent["record_id"],
            "ppm": {"n_ppm": 55.0}}),
    ])
    assert not any(r.isError for r in (recorded, listed, edited)), [
        _text(r) for r in (recorded, listed, edited)]
    assert recorded.structuredContent["target_id"] == bed
    assert [r["record_id"] for r in listed.structuredContent["records"]] == [
        recorded.structuredContent["record_id"]]
    assert edited.structuredContent["record_id"] == recorded.structuredContent["record_id"]
    assert window._soil_service.get_history(bed).records[0].n_ppm == 55.0


def test_a_refused_new_lab_report_keeps_the_dialog_open_and_can_be_corrected(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The new report's Save validates before accepting: a bad date keeps the form."""
    bed = _add_bed(window)
    depth = _depth(window)
    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        lambda _parent, title, text, *_a, **_k: warnings.append((title, text)),
    )
    seen: dict[str, Any] = {}

    def exec_dialog(self: SoilTestDialog) -> QDialog.DialogCode:
        self.set_values(mode="lab", date="1960-06-01", ph=6.4, ppm=LAB)
        self._on_save()
        seen["refused_result"] = self.result()
        seen["kept"] = self.result_record()
        # The dialog is still open with the entered values; correct only the date.
        self.set_values(date="2026-04-01")
        self._on_save()
        return self.result()

    monkeypatch.setattr(SoilTestDialog, "exec", exec_dialog)
    window._open_soil_test_dialog(bed, "South bed")
    assert seen["refused_result"] != QDialog.DialogCode.Accepted  # stayed open
    kept = seen["kept"]
    assert (kept.date, kept.n_ppm, kept.p_ppm, kept.ph) == (
        "1960-06-01", 40.0, 12.5, 6.4)
    assert warnings == [
        ("Soil test not saved", "The date is outside the plan's supported range")]
    records = window._soil_service.get_history(bed).records
    assert [(r.date, r.n_ppm) for r in records] == [("2026-04-01", 40.0)]
    assert _depth(window) == depth + 1
    window.canvas_view.command_manager.undo()
    assert window._soil_service.get_history(bed).records == []
    assert _depth(window) == depth


def test_a_lab_save_without_any_ppm_is_refused_and_writes_nothing(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every Lab-mode save runs the operation, so an empty ppm is refused, not stored."""
    bed = _add_bed(window)
    start, depth = _snapshot(window), _depth(window)
    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        lambda _parent, title, text, *_a, **_k: warnings.append((title, text)),
    )

    def accept(self: SoilTestDialog) -> QDialog.DialogCode:
        self.set_values(mode="lab", date="2026-04-01", ph=6.4)
        self._on_save()
        return self.result()

    monkeypatch.setattr(SoilTestDialog, "exec", accept)
    window._open_soil_test_dialog(bed, "South bed")
    assert window._soil_service.get_history(bed).records == []
    assert _depth(window) == depth and _snapshot(window) == start
    assert warnings == [
        ("Soil test not saved", "Enter at least one laboratory reading in ppm")]


def _lab_history_dialog(
    window: GardenPlannerApp, bed: str, record: Any
) -> SoilTestDialog:
    history = window._soil_service.get_history(bed)
    return SoilTestDialog(
        parent=window,
        target_id=bed,
        existing_latest=record,
        existing_history=history,
        project_manager=window._project_manager,
        operation_context=window._agent_host.op_context,
        refusal_messages=window.lab_soil_refusal_messages(),
    )


def test_a_stored_date_outside_the_plan_range_survives_a_history_edit(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The old date is shown unclamped and kept when the edit does not change it."""
    from open_garden_planner.models.soil_test import SoilTestRecord
    from open_garden_planner.ui.operations.records import add_soil_record

    bed = _add_bed(window)
    old = SoilTestRecord(
        date="1960-06-01", ph=6.0, n_ppm=40.0, mode="lab", notes="old")
    add_soil_record(window._agent_host.op_context, bed, old)
    window.canvas_view.command_manager.clear()
    depth = _depth(window)
    dialog = _lab_history_dialog(window, bed, old)
    qtbot.addWidget(dialog)

    def accept(sub: SoilTestDialog) -> QDialog.DialogCode:
        assert sub._edit_mode is True
        assert sub._date_edit.date().year() == 1960  # not clamped on load
        sub.set_values(notes="revised")
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", accept)
    dialog._on_edit_record(old)
    record = window._soil_service.get_history(bed).records[0]
    assert (record.date, record.notes) == ("1960-06-01", "revised")
    assert _depth(window) == depth + 1
    window.canvas_view.command_manager.undo()
    assert window._soil_service.get_history(bed).records[0].notes == "old"


def test_a_lab_to_kit_history_switch_saves_a_kit_record_without_ppm(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The History editor's kit save drops the hidden readings (#1190)."""
    from open_garden_planner.models.soil_test import SoilTestRecord
    from open_garden_planner.ui.operations.records import add_soil_record

    bed = _add_bed(window)
    old = SoilTestRecord(date="2026-04-01", ph=6.0, n_ppm=40.0, mode="lab", notes="old")
    add_soil_record(window._agent_host.op_context, bed, old)
    window.canvas_view.command_manager.clear()
    depth = _depth(window)
    dialog = _lab_history_dialog(window, bed, old)
    qtbot.addWidget(dialog)

    asked: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "question",
        lambda _p, title, *_a, **_k: (asked.append(title), QMessageBox.StandardButton.Yes)[1],
    )

    def accept(sub: SoilTestDialog) -> QDialog.DialogCode:
        sub.set_values(mode="kit", notes="revised")  # the readings stay hidden
        assert sub.result_record().mode == "kit"
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", accept)
    dialog._on_edit_record(old)
    record = window._soil_service.get_history(bed).records[0]
    assert asked == ["Replace laboratory readings?"]
    assert (record.mode, record.n_ppm, record.notes) == ("kit", None, "revised")
    assert _depth(window) == depth + 1
    window.canvas_view.command_manager.undo()
    restored = window._soil_service.get_history(bed).records[0]
    assert restored.to_dict() == old.to_dict()


def test_a_lab_history_edit_clearing_every_ppm_is_refused(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lab record's History edit runs edit_lab_soil_test; the empty ppm is refused
    with translated feedback, and the editor stays open."""
    from open_garden_planner.models.soil_test import SoilTestRecord
    from open_garden_planner.ui.operations.records import add_soil_record

    bed = _add_bed(window)
    old = SoilTestRecord(date="2026-04-01", ph=6.0, n_ppm=40.0, mode="lab", notes="old")
    add_soil_record(window._agent_host.op_context, bed, old)
    window.canvas_view.command_manager.clear()
    depth = _depth(window)
    dialog = _lab_history_dialog(window, bed, old)
    qtbot.addWidget(dialog)
    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        lambda _parent, title, text, *_a, **_k: warnings.append((title, text)),
    )

    def accept(sub: SoilTestDialog) -> QDialog.DialogCode:
        for spin in sub._ppm_spins.values():
            spin.setValue(0.0)
        sub.set_values(notes="revised")
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", accept)
    dialog._on_edit_record(old)
    record = window._soil_service.get_history(bed).records[0]
    assert (record.n_ppm, record.notes) == (40.0, "old")
    assert _depth(window) == depth
    assert warnings == [
        ("Soil test not saved", "Enter at least one laboratory reading in ppm")]


def test_a_kit_history_edit_switched_to_lab_validates_and_converts(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dialog's mode switch runs the same lab validation and conversion as the tool."""
    from open_garden_planner.models.soil_test import SoilTestRecord
    from open_garden_planner.ui.operations.records import add_soil_record

    bed = _add_bed(window)
    kit = SoilTestRecord(
        date="2026-04-01", ph=6.0, n_level=2, k_level=3, mode="kit", notes="old")
    add_soil_record(window._agent_host.op_context, bed, kit)
    window.canvas_view.command_manager.clear()
    depth = _depth(window)
    dialog = _lab_history_dialog(window, bed, kit)
    qtbot.addWidget(dialog)

    def accept(sub: SoilTestDialog) -> QDialog.DialogCode:
        sub.set_values(mode="lab", n_level=4, ppm={"n_ppm": 40.0})
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", accept)
    dialog._on_edit_record(kit)
    record = window._soil_service.get_history(bed).records[0]
    assert (record.id, record.mode, record.n_ppm, record.n_level, record.k_level) == (
        kit.id, "lab", 40.0, None, None)
    assert _depth(window) == depth + 1
    window.canvas_view.command_manager.undo()
    restored = window._soil_service.get_history(bed).records[0]
    assert restored.to_dict() == kit.to_dict()
    assert _depth(window) == depth


def test_a_kit_history_edit_switched_to_lab_empty_is_refused(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A kit record switched to Lab with no reading is refused, not stored empty."""
    from open_garden_planner.models.soil_test import SoilTestRecord
    from open_garden_planner.ui.operations.records import add_soil_record

    bed = _add_bed(window)
    kit = SoilTestRecord(date="2026-04-01", ph=6.0, n_level=2, mode="kit", notes="old")
    add_soil_record(window._agent_host.op_context, bed, kit)
    window.canvas_view.command_manager.clear()
    depth = _depth(window)
    dialog = _lab_history_dialog(window, bed, kit)
    qtbot.addWidget(dialog)
    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        lambda _parent, title, text, *_a, **_k: warnings.append((title, text)),
    )

    def accept(sub: SoilTestDialog) -> QDialog.DialogCode:
        sub.set_values(mode="lab")
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", accept)
    dialog._on_edit_record(kit)
    record = window._soil_service.get_history(bed).records[0]
    assert (record.mode, record.n_ppm, record.notes) == ("kit", None, "old")
    assert _depth(window) == depth
    assert warnings == [
        ("Soil test not saved", "Enter at least one laboratory reading in ppm")]


def test_a_notes_only_lab_history_edit_preserves_stored_reading_precision(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A measured 0.0 and 12.345 survive a notes-only edit of one-decimal widgets."""
    from open_garden_planner.models.soil_test import SoilTestRecord
    from open_garden_planner.ui.operations.records import add_soil_record

    bed = _add_bed(window)
    old = SoilTestRecord(
        date="2026-04-01", ph=6.45, n_ppm=0.0, p_ppm=12.345, mode="lab", notes="old")
    add_soil_record(window._agent_host.op_context, bed, old)
    window.canvas_view.command_manager.clear()
    dialog = _lab_history_dialog(window, bed, old)
    qtbot.addWidget(dialog)

    def accept(sub: SoilTestDialog) -> QDialog.DialogCode:
        sub.set_values(notes="revised")
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", accept)
    dialog._on_edit_record(old)
    record = window._soil_service.get_history(bed).records[0]
    assert (record.n_ppm, record.p_ppm, record.ph, record.notes) == (
        0.0, 12.345, 6.45, "revised")
    assert (record.date, record.mode) == ("2026-04-01", "lab")

    # A genuinely changed reading still applies, and the untouched zero survives.
    def change(sub: SoilTestDialog) -> QDialog.DialogCode:
        sub._ppm_spins["p_ppm"].setValue(13.7)
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", change)
    dialog._on_edit_record(record)
    changed = window._soil_service.get_history(bed).records[0]
    assert (changed.n_ppm, changed.p_ppm, changed.ph) == (0.0, 13.7, 6.45)
    assert changed.notes == "revised"


def test_declining_the_lab_to_kit_confirmation_keeps_the_record(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Answering No keeps the editor open and the laboratory record untouched (#1190)."""
    from open_garden_planner.models.soil_test import SoilTestRecord
    from open_garden_planner.ui.operations.records import add_soil_record

    bed = _add_bed(window)
    old = SoilTestRecord(date="2026-04-01", ph=6.0, n_ppm=40.0, mode="lab", notes="old")
    add_soil_record(window._agent_host.op_context, bed, old)
    window.canvas_view.command_manager.clear()
    depth = _depth(window)
    dialog = _lab_history_dialog(window, bed, old)
    qtbot.addWidget(dialog)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.No
    )

    def decline(sub: SoilTestDialog) -> QDialog.DialogCode:
        sub.set_values(mode="kit", notes="revised")
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", decline)
    dialog._on_edit_record(old)
    assert _depth(window) == depth
    assert window._soil_service.get_history(bed).records[0].to_dict() == old.to_dict()


def test_a_leaked_hybrid_kit_record_is_refused_by_agent_and_confirmed_by_dialog(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A leaked mode=kit record carrying ppm is refused by edit_soil_test (never
    silently drops ppm), while the History dialog prompts before saving it as kit."""
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.models.soil_test import SoilTestRecord
    from open_garden_planner.ui.operations.garden import edit_soil_test
    from open_garden_planner.ui.operations.records import add_soil_record

    bed = _add_bed(window)
    hybrid = SoilTestRecord(date="2026-04-01", ph=6.0, n_level=1, n_ppm=40.0, mode="kit")
    add_soil_record(window._agent_host.op_context, bed, hybrid)
    window.canvas_view.command_manager.clear()
    depth = _depth(window)

    with pytest.raises(OperationRefused) as refused:
        edit_soil_test(
            window._agent_host.op_context, record_id=hybrid.id, bed_id=bed, ph=6.0,
            n_level=2, p_level=None, k_level=None, ca_level=None, mg_level=None,
            s_level=None, soil_texture=None, test_date=None, notes=None,
        )
    assert refused.value.code == "lab_record"
    assert _depth(window) == depth
    assert window._soil_service.get_history(bed).records[0].to_dict() == hybrid.to_dict()

    asked: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "question",
        lambda _p, title, *_a, **_k: (asked.append(title), QMessageBox.StandardButton.Yes)[1],
    )
    dialog = _lab_history_dialog(window, bed, hybrid)
    qtbot.addWidget(dialog)

    def confirm_kit(sub: SoilTestDialog) -> QDialog.DialogCode:
        sub.set_values(n_level=2)
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", confirm_kit)
    dialog._on_edit_record(hybrid)
    assert asked == ["Replace laboratory readings?"]
    rec = window._soil_service.get_history(bed).records[0]
    assert (rec.mode, rec.n_level, rec.n_ppm) == ("kit", 2, None)
    assert _depth(window) == depth + 1
