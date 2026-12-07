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
    """The owner's reproduction: lab 40/12.5, then kit 1/1/1, reopen, switch to Lab."""
    bed = _add_bed(window)

    def lab_entry(dlg: SoilTestDialog) -> None:
        dlg.set_values(mode="lab", date="2026-04-01", ph=6.4, ppm=LAB)
        dlg._on_save()

    _run_dialog(window, monkeypatch, bed, lab_entry)

    def kit_entry(dlg: SoilTestDialog) -> None:
        dlg.set_values(mode="kit", date="2026-04-02", n_level=1, p_level=1, k_level=1)
        assert dlg._mode_combo.currentData() == "kit"
        dlg._on_save()

    depth = _depth(window)
    _run_dialog(window, monkeypatch, bed, kit_entry)
    assert _depth(window) == depth + 1
    records = window._soil_service.get_history(bed).records
    assert [r.mode for r in records] == ["lab", "kit"]
    kit = records[1]
    assert (kit.n_level, kit.p_level, kit.k_level) == (1, 1, 1)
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
    assert "[Kit]" in seen["row"] and seen["row"].endswith("[Kit]")
    assert "N1 (Deficient)" in seen["row"] and "K1 (Deficient)" in seen["row"]
    assert seen["lab_row"].endswith("[Lab]")

    # Issue's second half: switching that kit record to Lab with no ppm is refused.
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _p, _t, text, *_a, **_k: warnings.append(text)
    )

    def switch_to_lab_empty(sub: SoilTestDialog) -> QDialog.DialogCode:
        assert sub._mode_combo.currentData() == "kit"
        assert not any(s.value() for s in sub._ppm_spins.values())
        sub.set_values(mode="lab")
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", switch_to_lab_empty)
    _history_dialog(window, bed, kit)._on_edit_record(kit)
    assert warnings == ["Enter at least one laboratory reading in ppm"]
    still_kit = window._soil_service.get_history(bed).records[1]
    assert still_kit.to_dict() == kit.to_dict()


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

    def reopen_add(dlg: SoilTestDialog) -> None:
        seen["add_levels"] = [dlg._n_combo.currentData(), dlg._p_combo.currentData(),
                              dlg._k_combo.currentData(), dlg._ca_combo.currentData()]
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

    _run_dialog(window, monkeypatch, bed, reopen_add)
    assert seen["add_levels"] == [None, None, None, None]  # new add form starts blank
    assert seen["targets"] == seen["entries"] == [[0, 1, 2, 3, 4]] * 3
    assert "0 – Depleted" in seen["tip"] and "4 – Surplus" in seen["tip"]

    def reopen_edit(sub: SoilTestDialog) -> QDialog.DialogCode:
        seen["levels"] = [sub._n_combo.currentData(), sub._p_combo.currentData(),
                          sub._k_combo.currentData(), sub._ca_combo.currentData()]
        seen["text"] = sub._n_combo.currentText()
        sub.reject()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", reopen_edit)
    _history_dialog(window, bed, rec)._on_edit_record(rec)
    assert seen["levels"] == [1, 2, 0, 1]
    assert seen["text"] == "1 – Deficient"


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


def test_scale_tables_are_one_table(window: GardenPlannerApp, qtbot: Any,
                                    monkeypatch: pytest.MonkeyPatch) -> None:
    """Drift gate: ONE shared bound moves the entry combo, the target combo and the agent."""
    from open_garden_planner.services.agent.domain import (
        RAPITEST_LEVEL_RANGES,
        SoilTestError,
        build_soil_record_for_agent,
    )
    from open_garden_planner.ui.widgets import soil_sparkline_widget as sw

    assert set(KIT_LEVEL_LABELS_KEY) == set(KIT_LEVEL_SCALES)
    for nutrient, (_low, high) in KIT_LEVEL_SCALES.items():
        assert len(KIT_LEVEL_LABELS_KEY[nutrient]) == high + 1
    assert RAPITEST_LEVEL_RANGES is KIT_LEVEL_SCALES
    for nutrient in ("n", "p", "k"):
        bounds = tuple(float(v) for v in KIT_LEVEL_SCALES[nutrient])
        assert sw._PARAM_HARD_BOUNDS[nutrient] == bounds
        assert sw._PARAM_FIXED_RANGE[nutrient] == bounds

    def kit(level: int) -> Any:
        return build_soil_record_for_agent(
            ph=None, n_level=None, p_level=None, k_level=level, ca_level=None,
            mg_level=None, s_level=None, soil_texture=None, test_date=None, notes=None,
            today=__import__("datetime").date(2026, 12, 1),
        )

    assert kit(0).k_level == 0 and kit(4).k_level == 4  # the positive boundaries
    monkeypatch.setitem(KIT_LEVEL_SCALES, "k", (0, 3))  # vary ONE shared bound
    dialog = SoilTestDialog(parent=window)
    qtbot.addWidget(dialog)
    entry = [dialog._k_combo.itemData(i) for i in range(1, dialog._k_combo.count())]
    target = [dialog._target_k_combo.itemData(i) for i in range(dialog._target_k_combo.count())]
    assert entry == target == [0, 1, 2, 3]
    with pytest.raises(SoilTestError):
        kit(4)

    monkeypatch.setitem(KIT_LEVEL_SCALES, "k", (1, 4))  # lower-bound shift
    dialog_low = SoilTestDialog(parent=window)
    qtbot.addWidget(dialog_low)
    entry_low = [dialog_low._k_combo.itemData(i) for i in range(1, dialog_low._k_combo.count())]
    target_low = [
        dialog_low._target_k_combo.itemData(i) for i in range(dialog_low._target_k_combo.count())
    ]
    assert entry_low == target_low == [1, 2, 3, 4]
    assert dialog_low._level_text("k", 2) == "2 – Adequate"
    assert dialog_low._level_text("k", 0) == "0"
    with pytest.raises(SoilTestError):
        kit(0)
    assert kit(4).k_level == 4


def test_agent_records_k_level_zero(window: GardenPlannerApp, qtbot: Any) -> None:
    """The positive boundary through the real operation: potassium 0 is accepted."""
    from open_garden_planner.ui.operations.garden import record_soil_test

    bed = _add_bed(window)
    record_soil_test(
        window._agent_host.op_context, bed_id=bed, ph=None, n_level=None, p_level=None,
        k_level=0, ca_level=None, mg_level=None, s_level=None, soil_texture=None,
        test_date="2026-04-01", notes=None,
    )
    rec = window._soil_service.get_history(bed).records[0]
    assert (rec.mode, rec.k_level) == ("kit", 0)
    assert rec.to_dict()["mode"] == "kit"  # always on disk


def test_mode_is_always_serialised_and_an_explicit_null_is_not_lab() -> None:
    assert SoilTestRecord(n_level=1).to_dict()["mode"] == "kit"
    loaded = SoilTestRecord.from_dict({"date": "2025-01-01", "mode": None, "n_ppm": 3.0})
    assert loaded.mode == "kit"  # inference is for an ABSENT key only


def test_a_float_level_does_not_crash_the_row(window: GardenPlannerApp, qtbot: Any) -> None:
    dialog = SoilTestDialog(parent=window)
    qtbot.addWidget(dialog)
    assert dialog._level_text("k", 1.0) == "1 – Deficient"
    assert dialog._level_text("k", 1.5) == "1.5"
    assert dialog._level_text("k", 9) == "9"
    row = dialog._format_history_row(SoilTestRecord(date="2026-01-01", k_level=1.0))  # type: ignore[arg-type]
    assert "K1 (Deficient)" in row


def _history_dialog(window: Any, bed: str, record: Any) -> SoilTestDialog:
    return SoilTestDialog(
        parent=window, target_id=bed, existing_latest=record,
        existing_history=window._soil_service.get_history(bed),
        project_manager=window._project_manager,
        operation_context=window._agent_host.op_context,
        refusal_messages=window.lab_soil_refusal_messages(),
    )


def _store(window: Any, bed: str, record: SoilTestRecord) -> None:
    from open_garden_planner.ui.operations.records import add_soil_record

    add_soil_record(window._agent_host.op_context, bed, record)
    window.canvas_view.command_manager.clear()


@pytest.mark.parametrize("ppm", [{"n_ppm": 0.0}, {"n_ppm": 0.01}, {"n_ppm": 40.0}])
def test_every_stored_ppm_asks_before_a_kit_save(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch, ppm: dict[str, float]
) -> None:
    """A measured 0.0, a 0.01 the spin shows as 0.0 and cleared spins all prompt (P0)."""
    bed = _add_bed(window)
    old = SoilTestRecord(date="2026-04-01", ph=6.0, mode="lab", **ppm)
    _store(window, bed, old)
    asked: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "question",
        lambda _p, title, *_a, **_k: (asked.append(title), QMessageBox.StandardButton.No)[1],
    )

    def attempt(sub: SoilTestDialog) -> QDialog.DialogCode:
        for spin in sub._ppm_spins.values():
            spin.setValue(0.0)  # cleared before the page switch
        sub.set_values(mode="kit", n_level=1)
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", attempt)
    _history_dialog(window, bed, old)._on_edit_record(old)
    assert asked == ["Replace laboratory readings?"]
    assert window._soil_service.get_history(bed).records[0].to_dict() == old.to_dict()


def test_a_notes_only_edit_of_a_kit_record_that_carries_ppm_asks(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    bed = _add_bed(window)
    hybrid = SoilTestRecord(date="2026-04-01", ph=6.0, n_level=1, n_ppm=3.0, mode="kit")
    _store(window, bed, hybrid)
    asked: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "question",
        lambda _p, title, *_a, **_k: (asked.append(title), QMessageBox.StandardButton.No)[1],
    )

    def notes_only(sub: SoilTestDialog) -> QDialog.DialogCode:
        sub.set_values(notes="x")
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", notes_only)
    _history_dialog(window, bed, hybrid)._on_edit_record(hybrid)
    assert asked == ["Replace laboratory readings?"]
    assert window._soil_service.get_history(bed).records[0].n_ppm == 3.0


def test_a_new_entry_opens_with_empty_lab_fields_and_an_untouched_ok_adds_nothing(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    bed = _add_bed(window)
    _store(window, bed, SoilTestRecord(date="2026-04-01", ph=6.0, mode="lab", **LAB))
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _p, _t, text, *_a, **_k: warnings.append(text)
    )
    seen: dict[str, Any] = {}

    def untouched(dlg: SoilTestDialog) -> None:
        seen["mode"] = dlg._mode_combo.currentData()
        seen["ppm"] = [s.value() for s in dlg._ppm_spins.values()]
        dlg._on_save()

    _run_dialog(window, monkeypatch, bed, untouched)
    assert seen["mode"] == "lab" and not any(seen["ppm"])  # the latest record's mode
    assert len(window._soil_service.get_history(bed).records) == 1
    assert warnings == []

    def notes_only(dlg: SoilTestDialog) -> None:
        dlg.set_values(notes="changed")
        dlg._on_save()

    _run_dialog(window, monkeypatch, bed, notes_only)
    assert len(window._soil_service.get_history(bed).records) == 1  # no copied ppm
    assert warnings == ["Enter at least one laboratory reading in ppm"]


def test_a_lab_save_carries_no_hidden_kit_level(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    bed = _add_bed(window)

    def enter(dlg: SoilTestDialog) -> None:
        dlg.set_values(mode="kit", date="2026-04-01", k_level=0)
        dlg.set_values(mode="lab", ppm={"n_ppm": 40.0})
        dlg._on_save()

    _run_dialog(window, monkeypatch, bed, enter)
    rec = window._soil_service.get_history(bed).records[0]
    assert (rec.mode, rec.n_ppm, rec.k_level) == ("lab", 40.0, None)


def test_a_conversion_with_no_reading_is_refused_and_an_accepted_one_undoes(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    bed = _add_bed(window)
    old = SoilTestRecord(date="2026-04-01", mode="lab", n_ppm=40.0, notes="old")
    _store(window, bed, old)
    depth = _depth(window)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes
    )
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _p, _t, text, *_a, **_k: warnings.append(text)
    )

    def no_reading(sub: SoilTestDialog) -> QDialog.DialogCode:
        sub.set_values(mode="kit")
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", no_reading)
    _history_dialog(window, bed, old)._on_edit_record(old)
    assert warnings and "kit" in warnings[0]
    assert _depth(window) == depth
    assert window._soil_service.get_history(bed).records[0].to_dict() == old.to_dict()

    def accepted(sub: SoilTestDialog) -> QDialog.DialogCode:
        sub.set_values(mode="kit", ph=6.5, n_level=2)
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", accepted)
    _history_dialog(window, bed, old)._on_edit_record(old)
    rec = window._soil_service.get_history(bed).records[0]
    assert (rec.mode, rec.n_ppm, rec.n_level) == ("kit", None, 2)
    assert _depth(window) == depth + 1
    window.canvas_view.command_manager.undo()
    assert window._soil_service.get_history(bed).records[0].to_dict() == old.to_dict()


def test_an_untouched_ok_on_a_lab_record_that_carries_levels_adds_nothing(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An older lab record paired with kit levels: OK without a reading is still a no-op."""
    bed = _add_bed(window)
    _store(window, bed, SoilTestRecord(date="2026-04-01", ph=6.0, mode="lab", n_level=2, **LAB))
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _p, _t, text, *_a, **_k: warnings.append(text)
    )
    _run_dialog(window, monkeypatch, bed, lambda dlg: dlg._on_save())
    assert len(window._soil_service.get_history(bed).records) == 1
    assert warnings == []


def test_edit_lab_soil_test_clears_kit_levels_on_conversion_and_keeps_paired_lab_levels(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    """Converting a kit record to Lab clears kit levels; editing a Lab record keeps them."""
    from open_garden_planner.services.soil_service import HealthLevel, SoilService
    from open_garden_planner.ui.operations.garden import edit_lab_soil_test

    bed = _add_bed(window)
    kit = SoilTestRecord(date="2026-04-01", ph=6.2, k_level=0, mode="kit")
    lab = SoilTestRecord(date="2026-04-02", ph=6.4, k_level=2, mode="lab", n_ppm=40.0)
    _store(window, bed, kit)
    _store(window, bed, lab)

    edit_lab_soil_test(
        window._agent_host.op_context,
        record_id=kit.id,
        bed_id=bed,
        ppm={"n_ppm": 45.0},
        ph=6.2,
        soil_texture=None,
        date=None,
        notes="",
    )
    converted = next(
        r for r in window._soil_service.get_history(bed).records if r.id == kit.id
    )
    assert converted.mode == "lab" and converted.n_ppm == 45.0
    assert all(
        getattr(converted, f"{n}_level") is None for n in ("n", "p", "k", "ca", "mg", "s")
    )
    assert SoilService.health_level(converted, "k") == HealthLevel.UNKNOWN

    edit_lab_soil_test(
        window._agent_host.op_context,
        record_id=lab.id,
        bed_id=bed,
        ppm={"n_ppm": 55.0},
        ph=6.4,
        soil_texture=None,
        date=None,
        notes="",
    )
    edited_lab = next(
        r for r in window._soil_service.get_history(bed).records if r.id == lab.id
    )
    assert (edited_lab.mode, edited_lab.n_ppm, edited_lab.k_level) == ("lab", 55.0, 2)


def test_history_kit_to_lab_clears_kit_levels_and_undoes(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """History kit-to-Lab conversion drops the kit levels and undoes cleanly."""
    bed = _add_bed(window)
    kit = SoilTestRecord(date="2026-04-01", ph=6.0, k_level=0, mode="kit")
    _store(window, bed, kit)
    depth = _depth(window)

    def convert(sub: SoilTestDialog) -> QDialog.DialogCode:
        sub.set_values(mode="lab", ppm={"n_ppm": 40.0})
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", convert)
    _history_dialog(window, bed, kit)._on_edit_record(kit)
    rec = window._soil_service.get_history(bed).records[0]
    assert (rec.id, rec.mode, rec.n_ppm) == (kit.id, "lab", 40.0)
    assert all(getattr(rec, f"{n}_level") is None for n in ("n", "p", "k", "ca", "mg", "s"))
    assert _depth(window) == depth + 1

    window.canvas_view.command_manager.undo()
    assert window._soil_service.get_history(bed).records[0].to_dict() == kit.to_dict()
    assert _depth(window) == depth


def test_new_add_after_lab_record_starts_blank_with_today_date(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new Add form inherits only the opening mode, never the prior sample's values."""
    import datetime

    bed = _add_bed(window)
    _store(
        window,
        bed,
        SoilTestRecord(
            date="2026-04-01", ph=6.0, mode="lab", soil_texture="loamy", notes="prior", **LAB
        ),
    )
    today_iso = datetime.date.today().isoformat()
    seen: dict[str, Any] = {}

    def enter_only_n(dlg: SoilTestDialog) -> None:
        seen["mode"] = dlg._mode_combo.currentData()
        qd = dlg._date_edit.date()
        seen["date"] = f"{qd.year():04d}-{qd.month():02d}-{qd.day():02d}"
        seen["ph_widget"] = dlg._ph_spin.value()
        seen["levels"] = [
            c.currentData()
            for c in (
                dlg._n_combo, dlg._p_combo, dlg._k_combo,
                dlg._ca_combo, dlg._mg_combo, dlg._s_combo,
            )
        ]
        seen["ppm"] = [s.value() for s in dlg._ppm_spins.values()]
        seen["notes"] = dlg._notes_edit.toPlainText()
        seen["texture"] = dlg._soil_texture_combo.currentData()
        dlg.set_values(ppm={"n_ppm": 35.0})
        dlg._on_save()

    _run_dialog(window, monkeypatch, bed, enter_only_n)
    assert seen["mode"] == "lab"
    assert seen["date"] == today_iso
    assert seen["ph_widget"] == 0.0
    assert seen["levels"] == [None] * 6
    assert not any(seen["ppm"])
    assert seen["notes"] == ""
    assert seen["texture"] is None

    records = window._soil_service.get_history(bed).records
    assert len(records) == 2
    added = records[-1]
    assert (added.mode, added.date, added.ph, added.n_ppm) == ("lab", today_iso, None, 35.0)


def test_untouched_add_after_hybrid_kit_record_adds_nothing(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An untouched Add after a kit record carrying leaked ppm is a no-op."""
    bed = _add_bed(window)
    _store(window, bed, SoilTestRecord(date="2026-04-01", ph=6.0, n_level=1, n_ppm=3.0, mode="kit"))
    depth = _depth(window)
    _run_dialog(window, monkeypatch, bed, lambda dlg: dlg._on_save())
    assert len(window._soil_service.get_history(bed).records) == 1
    assert _depth(window) == depth


def test_stale_history_editor_refuses_to_overwrite_live_record(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A History editor whose record changed while open refuses to overwrite it."""
    from open_garden_planner.ui.operations.garden import edit_lab_soil_test

    bed = _add_bed(window)
    kit = SoilTestRecord(date="2026-04-01", ph=6.0, n_level=1, mode="kit")
    _store(window, bed, kit)
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _p, _t, text, *_a, **_k: warnings.append(text)
    )
    depth_after_agent: list[int] = []

    def stale_save(sub: SoilTestDialog) -> QDialog.DialogCode:
        edit_lab_soil_test(
            window._agent_host.op_context,
            record_id=kit.id,
            bed_id=bed,
            ppm={"n_ppm": 40.0},
            ph=6.0,
            soil_texture=None,
            date=None,
            notes="",
        )
        depth_after_agent.append(_depth(window))
        sub.set_values(n_level=2)
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", stale_save)
    _history_dialog(window, bed, kit)._on_edit_record(kit)
    assert warnings == [
        "This soil test changed while the editor was open. Close it and open the test again."
    ]
    live = window._soil_service.get_history(bed).records[0]
    assert (live.mode, live.n_ppm) == ("lab", 40.0)
    assert _depth(window) == depth_after_agent[0]


def test_amendment_preview_matches_save_and_refreshes_on_mode_switch(
    window: GardenPlannerApp, qtbot: Any
) -> None:
    """The inline amendment preview uses Save's record and refreshes on a mode switch."""
    bed = _add_bed(window)
    dialog = SoilTestDialog(parent=window, target_id=bed, bed_area_m2=2.0)
    qtbot.addWidget(dialog)

    dialog.set_values(mode="kit", k_level=0)
    kit_lines = [
        dialog._amendments_list.item(i).text()
        for i in range(dialog._amendments_list.count())
    ]
    assert kit_lines and kit_lines != ["No deficiencies — soil is adequate."]
    assert any("K" in line for line in kit_lines)

    dialog.set_values(mode="lab")
    lab_lines = [
        dialog._amendments_list.item(i).text()
        for i in range(dialog._amendments_list.count())
    ]
    assert lab_lines == ["No deficiencies — soil is adequate."]


def test_future_date_on_lab_to_kit_conversion_is_refused_with_date_message(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A future date on a History lab->kit conversion gets the date_in_future message."""
    import datetime

    bed = _add_bed(window)
    old = SoilTestRecord(date="2026-04-01", ph=6.0, n_ppm=40.0, mode="lab")
    _store(window, bed, old)
    depth = _depth(window)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes
    )
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _p, _t, text, *_a, **_k: warnings.append(text)
    )
    tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()

    def future_kit(sub: SoilTestDialog) -> QDialog.DialogCode:
        sub.set_values(mode="kit", n_level=1, date=tomorrow)
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", future_kit)
    _history_dialog(window, bed, old)._on_edit_record(old)
    assert warnings == ["The date is in the future"]
    assert window._soil_service.get_history(bed).records[0].to_dict() == old.to_dict()
    assert _depth(window) == depth


def test_a_texture_only_kit_add_is_stored(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A selected texture is real input: a texture-only Kit add is not a blank no-op."""
    bed = _add_bed(window)

    def enter(dlg: SoilTestDialog) -> None:
        dlg.set_values(soil_texture="clayey")
        dlg._on_save()

    _run_dialog(window, monkeypatch, bed, enter)
    rec = window._soil_service.get_history(bed).records[0]
    assert (rec.mode, rec.soil_texture, rec.ph) == ("kit", "clayey", None)
    assert all(
        getattr(rec, f"{n}_level") is None
        for n in ("n", "p", "k", "ca", "mg", "s")
    )


def test_a_texture_only_lab_add_gets_the_missing_ppm_warning(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A texture-only Lab form is not blank, so it reaches the ppm validation.

    The form opens on the stored Lab record and only the texture is set: if the blank
    check ignored the texture, this would be skipped as an untouched no-op instead of
    warning, so this pins the texture as input (not just the mode-switch path).
    """
    bed = _add_bed(window)
    old = SoilTestRecord(date="2026-04-01", ph=6.0, n_ppm=40.0, mode="lab")
    _store(window, bed, old)
    depth = _depth(window)
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _p, _t, text, *_a, **_k: warnings.append(text)
    )
    seen: dict[str, Any] = {}

    def enter(dlg: SoilTestDialog) -> None:
        seen["mode"] = dlg._mode_combo.currentData()
        dlg.set_values(soil_texture="loamy")
        dlg._on_save()

    _run_dialog(window, monkeypatch, bed, enter)
    assert seen["mode"] == "lab"  # the opening mode, no explicit switch
    assert warnings == ["Enter at least one laboratory reading in ppm"]
    records = window._soil_service.get_history(bed).records
    assert len(records) == 1 and records[0].to_dict() == old.to_dict()
    assert _depth(window) == depth


def test_a_second_sample_with_the_same_reading_on_another_date_is_added(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The duplicate guard compares the date and texture, so a new date is a new sample."""
    bed = _add_bed(window)
    _store(window, bed, SoilTestRecord(date="2026-04-01", ph=6.5, mode="kit"))
    depth = _depth(window)

    def second(dlg: SoilTestDialog) -> None:
        dlg.set_values(ph=6.5, date="2026-04-02")
        dlg._on_save()

    _run_dialog(window, monkeypatch, bed, second)
    records = window._soil_service.get_history(bed).records
    assert len(records) == 2
    assert (records[-1].date, records[-1].ph) == ("2026-04-02", 6.5)
    assert _depth(window) == depth + 1


def test_a_conversion_date_before_the_plan_minimum_is_refused(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An explicit pre-1971 conversion date gets the date_out_of_range message."""
    bed = _add_bed(window)
    old = SoilTestRecord(date="2026-04-01", ph=6.0, n_ppm=40.0, mode="lab")
    _store(window, bed, old)
    depth = _depth(window)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes
    )
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _p, _t, text, *_a, **_k: warnings.append(text)
    )

    def old_kit(sub: SoilTestDialog) -> QDialog.DialogCode:
        sub.set_values(mode="kit", n_level=1, date="1970-12-31")
        sub._on_save()
        return sub.result()

    monkeypatch.setattr(SoilTestDialog, "exec", old_kit)
    _history_dialog(window, bed, old)._on_edit_record(old)
    assert warnings == ["The date is outside the plan's supported range"]
    assert window._soil_service.get_history(bed).records[0].to_dict() == old.to_dict()
    assert _depth(window) == depth


def test_an_explicit_lab_return_after_a_lab_opening_reaches_the_ppm_warning(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Lab-opening add form switched to Kit and back is an explicit Lab attempt."""
    bed = _add_bed(window)
    _store(window, bed, SoilTestRecord(date="2026-04-01", ph=6.0, n_ppm=40.0, mode="lab"))
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _p, _t, text, *_a, **_k: warnings.append(text)
    )

    def switch_back(dlg: SoilTestDialog) -> None:
        assert dlg._mode_combo.currentData() == "lab"
        dlg.set_values(mode="kit")
        dlg.set_values(mode="lab")
        dlg._on_save()

    _run_dialog(window, monkeypatch, bed, switch_back)
    assert warnings == ["Enter at least one laboratory reading in ppm"]
    assert len(window._soil_service.get_history(bed).records) == 1


def test_a_sample_deleted_while_the_add_form_is_open_is_still_added(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The add guard compares the live history, not the opening snapshot (#1190)."""
    from open_garden_planner.ui.operations.garden import delete_soil_test

    bed = _add_bed(window)
    old = SoilTestRecord(date="2026-04-01", ph=6.5, mode="kit")
    _store(window, bed, old)
    depth = _depth(window)

    def delete_then_reenter(dlg: SoilTestDialog) -> None:
        delete_soil_test(window._agent_host.op_context, record_id=old.id, bed_id=bed)
        dlg.set_values(ph=6.5, date="2026-04-01")
        dlg._on_save()

    _run_dialog(window, monkeypatch, bed, delete_then_reenter)
    records = window._soil_service.get_history(bed).records
    assert len(records) == 1
    assert (records[0].date, records[0].ph) == ("2026-04-01", 6.5)
    assert _depth(window) == depth + 2  # the delete and the new sample


def test_a_kit_opening_switch_to_lab_is_not_swallowed_by_an_empty_lab_duplicate(
    window: GardenPlannerApp, qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Kit-opening switch to Lab warns even when the live latest is a blank Lab sample."""
    import datetime

    from open_garden_planner.ui.operations.garden import delete_soil_test

    bed = _add_bed(window)
    today = datetime.date.today().isoformat()
    empty_lab = SoilTestRecord(date=today, mode="lab")
    kit = SoilTestRecord(date=today, ph=6.5, mode="kit")
    _store(window, bed, empty_lab)
    _store(window, bed, kit)  # same date, appended last, so the dialog opens on it
    depth = _depth(window)
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _p, _t, text, *_a, **_k: warnings.append(text)
    )

    def delete_kit_switch_lab(dlg: SoilTestDialog) -> None:
        assert dlg._mode_combo.currentData() == "kit"
        delete_soil_test(window._agent_host.op_context, record_id=kit.id, bed_id=bed)
        dlg.set_values(mode="lab")
        dlg._on_save()

    _run_dialog(window, monkeypatch, bed, delete_kit_switch_lab)
    assert warnings == ["Enter at least one laboratory reading in ppm"]
    records = window._soil_service.get_history(bed).records
    assert len(records) == 1 and records[0].to_dict() == empty_lab.to_dict()
    assert _depth(window) == depth + 1  # the delete only
