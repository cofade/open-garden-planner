"""Soil Test dialog kit mode: a kit record stays a kit record, one scale per nutrient.

#1190: a kit record was saved as a laboratory record because the hidden Lab page's ppm
leaked out of kit mode. #1191: the kit combos, the target combos and the stored level
ranges disagreed; every level now reads ``models.soil_test.KIT_LEVEL_SCALES`` and shows
its number. This is the section 8.10 user path: open the dialog, enter, save, reopen.
"""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtWidgets import QDialog, QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.app.settings import get_settings
from open_garden_planner.models.soil_test import (
    KIT_LEVEL_SCALES,
    SoilTestHistory,
    SoilTestRecord,
)
from open_garden_planner.ui.dialogs import SoilTestDialog
from open_garden_planner.ui.dialogs.soil_test_dialog import KIT_LEVEL_LABELS_KEY
from tests.integration.test_agent_garden_records import _add_bed, _depth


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


LAB = {"n_ppm": 40.0, "p_ppm": 12.5}


def _run_dialog(window: Any, monkeypatch: pytest.MonkeyPatch, bed: str, script: Any) -> None:
    def exec_dialog(self: SoilTestDialog) -> QDialog.DialogCode:
        script(self)
        return self.result()

    monkeypatch.setattr(SoilTestDialog, "exec", exec_dialog)
    window._open_soil_test_dialog(bed, "Tomato bed")


def test_lab_then_kit_save_is_a_kit_record_and_reopens_as_one(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner's reproduction: lab 40/12.5, then kit 0/0/0, then reopen."""
    bed = _add_bed(window)

    def lab_entry(dlg: SoilTestDialog) -> None:
        dlg.set_values(mode="lab", date="2026-04-01", ph=6.4, ppm=LAB)
        dlg._on_save()

    _run_dialog(window, monkeypatch, bed, lab_entry)

    def kit_entry(dlg: SoilTestDialog) -> None:
        dlg.set_values(mode="kit", date="2026-04-02", n_level=0, p_level=0, k_level=0)
        assert dlg._mode_combo.currentData() == "kit"
        dlg._on_save()

    depth = _depth(window)
    _run_dialog(window, monkeypatch, bed, kit_entry)
    assert _depth(window) == depth + 1
    records = window._soil_service.get_history(bed).records
    assert [r.mode for r in records] == ["lab", "kit"]
    kit = records[1]
    assert (kit.n_level, kit.p_level, kit.k_level) == (0, 0, 0)
    assert all(getattr(kit, f"{n}_ppm") is None for n in ("n", "p", "k", "ca", "mg", "s"))

    seen: dict[str, Any] = {}

    def reopen(dlg: SoilTestDialog) -> None:
        seen["mode"] = dlg._mode_combo.currentData()
        seen["ppm"] = {k: s.value() for k, s in dlg._ppm_spins.items()}
        seen["row"] = dlg._format_history_row(kit)
        seen["lab_row"] = dlg._format_history_row(records[0])
        dlg.reject()

    _run_dialog(window, monkeypatch, bed, reopen)
    assert seen["mode"] == "kit"
    assert not any(seen["ppm"].values())  # no ppm prefilled
    assert seen["row"].endswith("[Kit]")
    assert "N0 (Depleted)" in seen["row"] and "K0 (Depleted)" in seen["row"]
    assert seen["lab_row"].endswith("[Lab]")


def test_kit_to_lab_without_ppm_is_refused(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    bed = _add_bed(window)
    depth = _depth(window)
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _p, _t, text, *_a, **_k: warnings.append(text)
    )

    def lab_empty(dlg: SoilTestDialog) -> None:
        dlg.set_values(mode="kit", date="2026-04-01", n_level=1, p_level=1, k_level=1)
        dlg.set_values(mode="lab")
        dlg._on_save()

    _run_dialog(window, monkeypatch, bed, lab_empty)
    assert window._soil_service.get_history(bed).records == []
    assert _depth(window) == depth
    assert warnings == ["Enter at least one laboratory reading in ppm"]


def test_kit_levels_save_reopen_with_one_scale_and_numbers(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enter kit levels, save, reopen: same levels, numbered labels, same target scale."""
    bed = _add_bed(window)

    def enter(dlg: SoilTestDialog) -> None:
        dlg.set_values(mode="kit", date="2026-04-01", ph=6.5, n_level=1, p_level=2,
                       k_level=0, ca_level=1)
        dlg._on_save()

    _run_dialog(window, monkeypatch, bed, enter)
    rec = window._soil_service.get_history(bed).records[0]
    assert (rec.mode, rec.n_level, rec.p_level, rec.k_level, rec.ca_level) == ("kit", 1, 2, 0, 1)
    assert rec.n_ppm is None and rec.p_ppm is None

    seen: dict[str, Any] = {}

    def reopen(dlg: SoilTestDialog) -> None:
        seen["levels"] = [dlg._n_combo.currentData(), dlg._p_combo.currentData(),
                          dlg._k_combo.currentData(), dlg._ca_combo.currentData()]
        seen["text"] = dlg._n_combo.currentText()
        seen["targets"] = [
            [c.itemData(i) for i in range(c.count())]
            for c in (dlg._target_n_combo, dlg._target_p_combo, dlg._target_k_combo)
        ]
        seen["entries"] = [
            [c.itemData(i) for i in range(1, c.count())]
            for c in (dlg._n_combo, dlg._p_combo, dlg._k_combo)
        ]
        seen["tip"] = dlg._sparklines["k"].toolTip()
        dlg.reject()

    _run_dialog(window, monkeypatch, bed, reopen)
    assert seen["levels"] == [1, 2, 0, 1]
    assert seen["text"] == "1 – Deficient"
    assert seen["targets"] == seen["entries"] == [[0, 1, 2, 3, 4]] * 3
    assert "0 – Depleted" in seen["tip"] and "4 – Surplus" in seen["tip"]


def test_a_saved_plan_from_before_the_mode_key_still_loads() -> None:
    """A record with no ``mode`` key: ppm makes it lab, none makes it kit."""
    legacy_lab = SoilTestRecord.from_dict({"date": "2025-01-01", "n_ppm": 30.0, "n_level": 1})
    legacy_kit = SoilTestRecord.from_dict({"date": "2025-01-01", "n_level": 1})
    explicit_kit = SoilTestRecord.from_dict({"date": "2025-01-01", "mode": "kit", "n_ppm": 3.0})
    assert (legacy_lab.mode, legacy_kit.mode, explicit_kit.mode) == ("lab", "kit", "kit")
    history = SoilTestHistory.from_dict(
        {"target_id": "global", "records": [{"date": "2025-01-01", "k_level": 1}]}
    )
    assert history.records[0].k_level == 1
    # A kit record that holds ppm says so, or it would reload as a laboratory record.
    hybrid = SoilTestRecord(mode="kit", n_ppm=3.0)
    assert SoilTestRecord.from_dict(hybrid.to_dict()).mode == "kit"


def test_scale_tables_are_one_table() -> None:
    """Drift gate: labels, ranges, agent ranges and sparkline bounds agree (#1191)."""
    from open_garden_planner.services.agent.domain import RAPITEST_LEVEL_RANGES
    from open_garden_planner.ui.widgets import soil_sparkline_widget as sw

    assert set(KIT_LEVEL_LABELS_KEY) == set(KIT_LEVEL_SCALES)
    for nutrient, (low, high) in KIT_LEVEL_SCALES.items():
        assert len(KIT_LEVEL_LABELS_KEY[nutrient]) == high - low + 1
    assert RAPITEST_LEVEL_RANGES == KIT_LEVEL_SCALES
    for nutrient in ("n", "p", "k"):
        bounds = tuple(float(v) for v in KIT_LEVEL_SCALES[nutrient])
        assert sw._PARAM_HARD_BOUNDS[nutrient] == bounds
        assert sw._PARAM_FIXED_RANGE[nutrient] == bounds
