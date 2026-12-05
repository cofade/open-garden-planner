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


def test_lab_record_edit_and_undo_over_mcp(window: GardenPlannerApp, qtbot: Any) -> None:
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
        return QDialog.DialogCode.Accepted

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


def test_a_lab_refusal_is_a_translated_status_text_not_the_agent_sentence(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dialog's save maps a refusal code to the user's language."""
    bed = _add_bed(window)
    depth, start = _depth(window), _snapshot(window)
    messages: list[str] = []
    monkeypatch.setattr(
        window, "_show_status_message", lambda text, _timeout=0: messages.append(text)
    )

    # 2999-12-31 is the top of the plan range, so the dialog's own field cannot
    # produce an out-of-range date; delete the bed while the dialog is open instead.
    def accept(self: SoilTestDialog) -> QDialog.DialogCode:
        window.canvas_scene.removeItem(
            next(i for i in window.canvas_scene.items() if str(getattr(i, "item_id", "")) == bed)
        )
        self.set_values(mode="lab", date="2026-04-01", ppm=LAB)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(SoilTestDialog, "exec", accept)
    window._open_soil_test_dialog(bed, "South bed")
    assert _depth(window) == depth
    assert messages and messages[0] and "No object with id" not in messages[0]
    assert _snapshot(window) != start  # the removed bed is the only change
