"""End-to-end integration tests for #1309: plan-date sizing, monotonic editing,
keyboard-zero rejection, date-specific clear safety, Properties/2D/Shadow/3D agreement,
interactive Growth Curve dialog (add, drag, Shift-snap, cap drag, X/Y edit, right-click
remove, Reset, Cancel, OK single-undo), dateless preservation, locale formatting, and
non-monotonic tour height bounds.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest
from PyQt6.QtCore import QDate, QPointF, Qt, QTimer
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDoubleSpinBox, QFormLayout

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.core.growth_model import grown_height_cm, grown_spread_cm
from open_garden_planner.core.i18n import current_locale, load_translator, month_abbreviation
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.footprints import plant_canopy_radius_cm
from open_garden_planner.ui.canvas.items import CircleItem
from open_garden_planner.ui.canvas.items.resize_handle import ResizeHandle
from open_garden_planner.ui.canvas.sun_shadow_controller import collect_shadow_casters
from open_garden_planner.ui.dialogs.growth_curve_dialog import GrowthCurveDialog
from open_garden_planner.ui.view3d.snapshot import growth_heights_cm, snapshot_records

PLUM_SPECIES = {
    "scientific_name": "Prunus domestica",
    "common_name": "Plum Tree",
    "max_height_cm": 800.0,
    "max_spread_cm": 600.0,
    "growth_rate": "medium",
}


def _plum_tree(window: GardenPlannerApp) -> CircleItem:
    item = CircleItem(
        1000.0,
        335.0,
        300.0,
        object_type=ObjectType.TREE,
        name="Plum Tree",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {
                "planting_date": "2021-11-06",
                "current_height_cm": 170.0,
                "current_spread_cm": 100.0,
            },
        },
        layer_id=window.canvas_scene.active_layer.id,
    )
    window.canvas_scene.addItem(item)
    return item


def _find_properties_spin(window: GardenPlannerApp, label_prefix: str) -> QDoubleSpinBox:
    layout = window.properties_panel._form_layout
    assert isinstance(layout, QFormLayout)
    for row in range(layout.rowCount()):
        lbl_item = layout.itemAt(row, QFormLayout.ItemRole.LabelRole)
        fld_item = layout.itemAt(row, QFormLayout.ItemRole.FieldRole)
        if lbl_item is None or fld_item is None:
            continue
        lbl = lbl_item.widget()
        fld = fld_item.widget()
        if lbl is not None and label_prefix in lbl.text() and isinstance(fld, QDoubleSpinBox):
            return fld
    raise AssertionError(f"Could not find Properties spinbox matching {label_prefix!r}")


def _mouse(kind: QMouseEvent.Type, pos: QPointF, btn: Qt.MouseButton, mods: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier) -> QMouseEvent:
    buttons = btn if kind != QMouseEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton
    return QMouseEvent(kind, pos, pos, btn, buttons, mods)


def test_plan_date_panel_edit_is_monotonic_rejects_typed_zero_and_matches_2d_shadows_3d_properties(
    qtbot,
) -> None:
    """Issue #1309 end-to-end pin across Plant Details, Properties, 2D canvas, shadows & 3D."""
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))
    plan_day = date(2026, 4, 18)

    plum = _plum_tree(win)
    plum.setSelected(True)
    win._update_plant_database_panel()
    win._update_properties_panel()

    panel = win.plant_database_panel
    expected_h = grown_height_cm(PLUM_SPECIES, plum.metadata, plan_day, "TREE")
    expected_w = grown_spread_cm(PLUM_SPECIES, plum.metadata, plan_day, "TREE")
    assert expected_h is not None and expected_w is not None

    # 1. Plant Details, Properties panel, 2D visual, shadow caster and 3D snapshot all agree.
    assert panel.current_height_spin.value() == pytest.approx(expected_h, abs=1.0)
    assert panel.current_spread_spin.value() == pytest.approx(expected_w, abs=1.0)
    prop_height = _find_properties_spin(win, "Object height")
    prop_diam = _find_properties_spin(win, "Diameter")
    assert prop_height.value() == pytest.approx(expected_h, abs=1.0)
    assert prop_diam.isReadOnly() is True
    assert prop_diam.value() == pytest.approx(expected_w, abs=1.0)

    rec0 = snapshot_records(win.canvas_scene, plan_day)[str(plum.item_id)]
    assert rec0.height_cm == pytest.approx(expected_h, abs=0.5)
    assert rec0.params["radius_cm"] * 2.0 == pytest.approx(expected_w, abs=0.5)
    casters0 = collect_shadow_casters(win.canvas_scene, at_date=plan_day)
    assert len(casters0) == 1
    assert casters0[0][1] == pytest.approx(expected_h, abs=0.5)
    xs0 = [p[0] for p in casters0[0][0]]
    assert (max(xs0) - min(xs0)) == pytest.approx(expected_w, abs=1.0)

    # Forecast date with no observation ON this day disables the date-specific clear button!
    assert panel.clear_current_spread_btn.isEnabled() is False

    # 2. Lowering width on the plan date reduces 2D, shadows and 3D monotonically 1:1.
    prev_canopy = plant_canopy_radius_cm(plum, plan_day) * 2.0
    for target_w in (200.0, 100.0, 50.0, 10.0):
        panel.current_spread_spin.setValue(target_w)
        canopy = plant_canopy_radius_cm(plum, plan_day) * 2.0
        visual = plum._visual_plant_diameter_cm(plum.radius * 2.0)
        rec = snapshot_records(win.canvas_scene, plan_day)[str(plum.item_id)]
        assert canopy == pytest.approx(target_w, abs=0.5)
        assert visual == pytest.approx(target_w, abs=0.5)
        assert rec.params["radius_cm"] * 2.0 == pytest.approx(target_w, abs=0.5)
        assert canopy < prev_canopy
        prev_canopy = canopy

    # Shadow caster reflects the lowered 10 cm width too.
    casters_small = collect_shadow_casters(win.canvas_scene, at_date=plan_day)
    xs_small = [p[0] for p in casters_small[0][0]]
    assert (max(xs_small) - min(xs_small)) == pytest.approx(10.0, abs=0.5)

    # 3. Keyboard-typing "0" + Enter and pasting "0" + Enter NEVER jump wider (original #1309 bug!).
    le = panel.current_spread_spin.lineEdit()
    assert le is not None
    le.selectAll()
    QTest.keyClicks(le, "0")
    QTest.keyClick(le, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert panel.current_spread_spin.value() == pytest.approx(10.0, abs=0.5)
    assert plant_canopy_radius_cm(plum, plan_day) * 2.0 == pytest.approx(10.0, abs=0.5)

    QApplication.clipboard().setText("0")
    le.selectAll()
    le.paste()
    QTest.keyClick(le, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert panel.current_spread_spin.value() == pytest.approx(10.0, abs=0.5)
    assert plant_canopy_radius_cm(plum, plan_day) * 2.0 == pytest.approx(10.0, abs=0.5)

    # Stepping down stops at 1 cm.
    panel.current_spread_spin.stepBy(-2)
    assert panel.current_spread_spin.value() == pytest.approx(1.0)
    assert plant_canopy_radius_cm(plum, plan_day) * 2.0 == pytest.approx(1.0)

    # 4. Date-specific clear button removes ONLY the 2026-04-18 point and keeps the 2021-11-06 anchor.
    assert panel.clear_current_spread_btn.isEnabled() is True
    panel.clear_current_spread_btn.click()
    assert panel.current_spread_spin.value() == pytest.approx(expected_w, abs=1.0)
    assert panel.clear_current_spread_btn.isEnabled() is False
    # Clicking again on a forecast date is a safe no-op and never wipes the 2021-11-06 anchor.
    panel._on_clear_current_dimension("spread")
    assert plum.metadata["plant_instance"].get("current_spread_cm") == pytest.approx(100.0)


def test_growth_curve_dialog_real_drag_cap_reset_cancel_and_single_undo(qtbot) -> None:
    """Real modal GrowthCurveDialog workflow (no result_details mock):
    add, drag with mouseMoveEvent + Shift, cap drag, X/Y edit, right-click remove,
    Reset, Cancel (zero side effects), and OK (single undo step)."""
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))
    plan_day = date(2026, 4, 18)

    plum = _plum_tree(win)
    plum.setSelected(True)
    win._update_plant_database_panel()
    panel = win.plant_database_panel
    manager = win.canvas_view.command_manager

    # --- A. Open the REAL modal dialog via the panel button and click CANCEL ---
    depth_before = manager.undo_depth
    meta_before = dict(plum.metadata["plant_instance"])

    def _drive_cancel() -> None:
        dlg = QApplication.activeModalWidget()
        assert isinstance(dlg, GrowthCurveDialog)
        dlg.cap_height_spin.setValue(250.0)
        dlg.reject()

    QTimer.singleShot(30, _drive_cancel)
    panel.edit_growth_curve_btn.click()
    assert manager.undo_depth == depth_before
    assert plum.metadata["plant_instance"] == meta_before

    # --- B. Open the REAL modal dialog, interactively edit (click, drag, Shift-snap,
    #        cap drag, precision X/Y, Reset, re-edit), then click OK ---
    def _drive_ok() -> None:
        dlg = QApplication.activeModalWidget()
        assert isinstance(dlg, GrowthCurveDialog)
        dlg.resize(620, 480)
        dlg.canvas.resize(580, 280)
        dlg.channel_combo.setCurrentIndex(dlg.channel_combo.findData("height"))
        plot = dlg.canvas._plot_rect()

        # Click-add a point and drag it with mouseMoveEvent + Shift; verify date/size & snapping (P1-1).
        p1 = QPointF(plot.left() + plot.width() * 0.35, plot.bottom() - plot.height() * 0.35)
        p2 = QPointF(plot.left() + plot.width() * 0.48, plot.bottom() - plot.height() * 0.55)
        dlg.canvas.mousePressEvent(_mouse(QMouseEvent.Type.MouseButtonPress, p1, Qt.MouseButton.LeftButton))
        initial_sel = dlg.canvas.selected_point()
        assert initial_sel is not None
        dlg.canvas.mouseMoveEvent(
            _mouse(QMouseEvent.Type.MouseMove, p2, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier)
        )
        dlg.canvas.mouseReleaseEvent(_mouse(QMouseEvent.Type.MouseButtonRelease, p2, Qt.MouseButton.LeftButton))
        moved_sel = dlg.canvas.selected_point()
        assert moved_sel is not None and moved_sel[0] == "height"
        assert moved_sel[1] != initial_sel[1]
        assert moved_sel[1].day == 1  # Shift snapped to 1st of month
        moved_obs = {
            date.fromisoformat(e["date"]): e["height_cm"]
            for e in dlg.result_details()["size_observations"]
            if "height_cm" in e
        }
        assert moved_sel[1] in moved_obs
        assert moved_obs[moved_sel[1]] % 10.0 == pytest.approx(0.0)  # Shift snapped to 10 cm

        # Collision check: trying to move selected point onto the planting date is rejected.
        assert dlg.canvas.update_selected_point(date(2021, 11, 6), 250.0) is False
        assert dlg.canvas.selected_point() == moved_sel

        # Test Reset clears the extra point and restores only the planting anchor.
        dlg.cap_height_spin.setValue(350.0)
        dlg.reset_btn.click()
        assert dlg.cap_height_spin.value() == 0.0
        obs_after_reset = dlg.result_details()["size_observations"]
        assert obs_after_reset is not None and len(obs_after_reset) == 1

        # Add point again, set exact X/Y via precision editor, then actually DRAG the cap grip.
        dlg.canvas.mousePressEvent(_mouse(QMouseEvent.Type.MouseButtonPress, p1, Qt.MouseButton.LeftButton))
        dlg.canvas.mouseReleaseEvent(_mouse(QMouseEvent.Type.MouseButtonRelease, p1, Qt.MouseButton.LeftButton))
        dlg.point_date_edit.setDate(QDate(2026, 4, 18))
        dlg.point_size_spin.setValue(280.0)

        # Create a height cap then drag its right-edge triangular grip to a new height.
        dlg.cap_height_spin.setValue(450.0)
        start, _end, total, max_y = dlg.canvas._axis_bounds()
        cap_y = plot.bottom() - (450.0 / max_y) * plot.height()
        grip_pos = QPointF(plot.right() - 2.0, cap_y)
        target_y = plot.bottom() - (300.0 / max_y) * plot.height()
        drag_pos = QPointF(plot.right() - 2.0, target_y)
        dlg.canvas.mousePressEvent(_mouse(QMouseEvent.Type.MouseButtonPress, grip_pos, Qt.MouseButton.LeftButton))
        dlg.canvas.mouseMoveEvent(
            _mouse(QMouseEvent.Type.MouseMove, drag_pos, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier)
        )
        dlg.canvas.mouseReleaseEvent(_mouse(QMouseEvent.Type.MouseButtonRelease, drag_pos, Qt.MouseButton.LeftButton))
        dragged_cap = dlg.result_details()["target_height_cm"]
        assert dragged_cap is not None and dragged_cap < 400.0
        dlg.cap_height_spin.setValue(300.0)

        # Add a temporary third point and right-click remove it; assert exact removal.
        p3 = QPointF(plot.left() + plot.width() * 0.65, plot.bottom() - plot.height() * 0.5)
        dlg.canvas.mousePressEvent(_mouse(QMouseEvent.Type.MouseButtonPress, p3, Qt.MouseButton.LeftButton))
        dlg.canvas.mouseReleaseEvent(_mouse(QMouseEvent.Type.MouseButtonRelease, p3, Qt.MouseButton.LeftButton))
        sel3 = dlg.canvas.selected_point()
        assert sel3 is not None
        removed_date = sel3[1]
        start, _end, total, max_y = dlg.canvas._axis_bounds()
        obs_map = {
            date.fromisoformat(e["date"]): e["height_cm"]
            for e in dlg.result_details()["size_observations"]
            if "height_cm" in e
        }
        assert removed_date in obs_map
        pt3_px = dlg.canvas._to_pixel(removed_date, obs_map[removed_date], plot, start, total, max_y)
        dlg.canvas.mousePressEvent(_mouse(QMouseEvent.Type.MouseButtonPress, pt3_px, Qt.MouseButton.RightButton))
        remaining_dates = {date.fromisoformat(e["date"]) for e in dlg.result_details()["size_observations"]}
        assert removed_date not in remaining_dates
        assert remaining_dates == {date(2021, 11, 6), date(2026, 4, 18)}

        dlg.accept()

    QTimer.singleShot(30, _drive_ok)
    panel.edit_growth_curve_btn.click()

    assert manager.undo_depth == depth_before + 1
    assert grown_height_cm(PLUM_SPECIES, plum.metadata, plan_day, "TREE") == pytest.approx(280.0)
    assert grown_height_cm(PLUM_SPECIES, plum.metadata, date(2045, 1, 1), "TREE") == pytest.approx(300.0)
    rec = snapshot_records(win.canvas_scene, plan_day)[str(plum.item_id)]
    assert rec.height_cm == pytest.approx(280.0)

    # One Ctrl+Z restores the pre-dialog state completely.
    manager.undo()
    assert "target_height_cm" not in plum.metadata.get("plant_instance", {})
    assert "size_observations" not in plum.metadata.get("plant_instance", {})


def test_dateless_plant_dialog_preservation_static_cap_controls_and_bonsai_preserve(qtbot) -> None:
    """Dateless plants keep measurements on OK/cap-only edits; static capped plants lock
    ineffective 2D handles; manually shrunk bonsai circles auto-preserve target_spread_cm."""
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))
    plan_day = date(2026, 4, 18)

    # 1. Dateless plant with static measurements: 2D and 3D agree on 100 cm, handles hidden.
    undated = CircleItem(
        400.0,
        400.0,
        300.0,
        object_type=ObjectType.TREE,
        name="Undated Plum",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {"current_height_cm": 170.0, "current_spread_cm": 100.0},
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(undated)
    undated.setSelected(True)
    QApplication.processEvents()
    assert undated._visual_plant_diameter_cm(600.0) == pytest.approx(100.0)
    assert plant_canopy_radius_cm(undated, plan_day) * 2.0 == pytest.approx(100.0)
    assert [c for c in undated.childItems() if isinstance(c, ResizeHandle)] == []

    # Opening GrowthCurveDialog and clicking OK untouched preserves 170 / 100.
    dlg = GrowthCurveDialog(
        plant_name="Undated Plum",
        species=PLUM_SPECIES,
        instance=undated.metadata["plant_instance"],
        plan_date=plan_day,
        object_type_name="TREE",
    )
    qtbot.addWidget(dlg)
    res_untouched = dlg.result_details()
    assert res_untouched["current_height_cm"] == 170.0
    assert res_untouched["current_spread_cm"] == 100.0

    # Cap-only edit preserves 170 / 100; Reset explicitly clears them.
    dlg.cap_height_spin.setValue(300.0)
    res_cap = dlg.result_details()
    assert res_cap["current_height_cm"] == 170.0
    assert res_cap["current_spread_cm"] == 100.0
    assert res_cap["target_height_cm"] == 300.0
    dlg.reset_btn.click()
    res_reset = dlg.result_details()
    assert res_reset["current_height_cm"] is None
    assert res_reset["current_spread_cm"] is None

    # 2. Static capped plant (target_spread_cm=150): no ineffective handles, Auto (150 cm) in panel.
    capped = CircleItem(
        800.0,
        400.0,
        300.0,
        object_type=ObjectType.TREE,
        name="Capped Plum",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {"target_spread_cm": 150.0},
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(capped)
    win.canvas_scene.clearSelection()
    capped.setSelected(True)
    win._update_plant_database_panel()
    win._update_properties_panel()
    assert [c for c in capped.childItems() if isinstance(c, ResizeHandle)] == []
    assert _find_properties_spin(win, "Diameter").isReadOnly() is True
    assert "Auto (" in win.plant_database_panel.current_spread_spin.specialValueText()

    # 3. Bonsai workflow: oak shrunk to 150 cm, then first measurement entered -> auto-preserves cap.
    oak = CircleItem(
        1200.0,
        400.0,
        75.0,  # 150 cm diameter vs 1500 cm species max
        object_type=ObjectType.TREE,
        name="Bonsai Oak",
        metadata={
            "plant_species": {
                "common_name": "Oak",
                "scientific_name": "Quercus robur",
                "max_height_cm": 2000.0,
                "max_spread_cm": 1500.0,
            },
            "plant_instance": {"planting_date": "2026-04-18"},
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(oak)
    win.canvas_scene.clearSelection()
    oak.setSelected(True)
    win._update_plant_database_panel()
    win.plant_database_panel.current_spread_spin.setValue(40.0)
    assert oak.metadata["plant_instance"]["target_spread_cm"] == pytest.approx(150.0)


def test_chart_axis_uses_app_locale_and_tour_bounds_capture_pruning_peak(qtbot) -> None:
    """P1-4 & P1-5: short-horizon axis emits French locale months; series colours meet WCAG contrast;
    tour bounds include interior pruning peaks."""
    from PyQt6.QtGui import QColor, QPalette

    from open_garden_planner.ui.dialogs.growth_curve_dialog import series_color_for_palette

    app = QApplication.instance()
    assert app is not None
    prev_lang = current_locale().name().split("_")[0]
    try:
        load_translator(app, "fr")
        # Horizon covers Feb..Dec 2026 — French abbreviations (févr./mai/août/déc.) differ from English.
        dlg = GrowthCurveDialog(
            plant_name="Tomato",
            species={"common_name": "Tomato", "cycle": "annual", "days_to_maturity_min": 180, "max_height_cm": 180.0},
            instance={"planting_date": "2026-02-01", "current_height_cm": 20.0},
            plan_date=date(2026, 5, 15),
            object_type_name="PERENNIAL",
        )
        qtbot.addWidget(dlg)
        dlg.resize(620, 480)
        dlg.canvas.resize(580, 280)
        labels = dlg.canvas.axis_tick_labels()
        assert labels[0].startswith(month_abbreviation(2))
        assert not labels[0].lower().startswith("feb")  # must be French ("févr."), not English
        dlg.canvas.grab()
    finally:
        load_translator(app, prev_lang if prev_lang in ("en", "de", "es", "fr", "ru") else "en")

    # P1-5: series colours adapt to Light & Dark palettes with >= 4.5:1 WCAG AA contrast.
    def _rel_lum(c: QColor) -> float:
        def _lin(ch: float) -> float:
            return ch / 12.92 if ch <= 0.03928 else ((ch + 0.055) / 1.055) ** 2.4
        return 0.2126 * _lin(c.redF()) + 0.7152 * _lin(c.greenF()) + 0.0722 * _lin(c.blueF())

    def _contrast(a: QColor, b: QColor) -> float:
        la, lb = _rel_lum(a), _rel_lum(b)
        hi, lo = max(la, lb), min(la, lb)
        return (hi + 0.05) / (lo + 0.05)

    for bg_hex in ("#ffffff", "#1e1e1e"):
        pal = QPalette()
        bg = QColor(bg_hex)
        pal.setColor(QPalette.ColorRole.Base, bg)
        for role in ("height", "spread", "plan_date"):
            fg = series_color_for_palette(role, pal)
            assert _contrast(fg, bg) >= 4.5, (bg_hex, role, fg.name())

    # Non-monotonic pruned tree (100 -> 600 -> 100): tour bounds must include the 600 cm peak!
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    pruned = CircleItem(
        500.0,
        500.0,
        200.0,
        object_type=ObjectType.TREE,
        name="Pruned Tree",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {
                "planting_date": "2020-01-01",
                "size_observations": [
                    {"date": "2020-01-01", "height_cm": 100.0},
                    {"date": "2025-01-01", "height_cm": 600.0},
                    {"date": "2030-01-01", "height_cm": 100.0},
                ],
            },
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(pruned)
    bounds = growth_heights_cm(win.canvas_scene, date(2020, 1, 1), date(2030, 1, 1))
    assert bounds[str(pruned.item_id)] == pytest.approx((100.0, 600.0))


def test_round2_regressions_date_sync_annotation_legacy_1960_and_sparse_click(qtbot) -> None:
    """Pins Round 2 P0-2, P0-3, P0-4, P0-5, P0-9, P0-10 and P0-11 end-to-end."""
    from open_garden_planner.ui.plant_details_apply import plant_details_command, read_plant_details

    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))
    plan_day = date(2026, 4, 18)

    # P0-3 & P0-4: planting-date-only edit syncs current_* and refreshes 2D annotation on execute & undo.
    plum = _plum_tree(win)
    plum.metadata["plant_instance"] = {
        "planting_date": "2021-11-06",
        "current_height_cm": 170.0,
        "current_spread_cm": 40.0,
        "size_observations": [
            {"date": "2021-11-06", "height_cm": 170.0, "spread_cm": 40.0},
            {"date": "2026-04-18", "height_cm": 290.0, "spread_cm": 180.0},
        ],
    }
    plum.setSelected(True)
    plum.refresh_growth_visuals()
    cmd = plant_details_command(plum, {"planting_date": "2026-04-18"})
    win.canvas_view.command_manager.execute(cmd)
    after = read_plant_details(plum)
    assert after["instance"]["current_spread_cm"] == 180.0
    assert after["instance"]["current_height_cm"] == 290.0

    # Date edit changing visible size updates diameter annotation on BOTH execute and undo.
    plum2 = _plum_tree(win)
    plum2.setSelected(True)
    plum2.refresh_growth_visuals()
    before_text = plum2._diameter_label._text
    cmd2 = plant_details_command(plum2, {"planting_date": "2025-11-06"})
    win.canvas_view.command_manager.execute(cmd2)
    after_text = plum2._diameter_label._text
    assert after_text != before_text
    win.canvas_view.command_manager.undo()
    assert plum2._diameter_label._text == before_text

    # P0-5: species-less tree with one dated 290 cm height observation reaches 3D snapshot & shadows.
    no_sp = CircleItem(
        900.0,
        900.0,
        120.0,
        object_type=ObjectType.TREE,
        name="Mystery Tree",
        metadata={
            "plant_instance": {
                "size_observations": [{"date": "2026-04-18", "height_cm": 290.0}]
            }
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(no_sp)
    rec = snapshot_records(win.canvas_scene, plan_day)[str(no_sp.item_id)]
    assert rec.height_cm == pytest.approx(290.0)
    casters = {h for _fp, h, _b in collect_shadow_casters(win.canvas_scene, plan_day)}
    assert any(abs(h - 290.0) < 1e-3 for h in casters)

    # P0-9: legacy 1960 tree accepts a new 2026 spread measurement through PlantDatabasePanel.
    old_oak = CircleItem(
        1300.0,
        900.0,
        150.0,
        object_type=ObjectType.TREE,
        name="Old Oak 1960",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {"planting_date": "1960-05-01", "current_height_cm": 170.0},
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(old_oak)
    win.canvas_scene.clearSelection()
    old_oak.setSelected(True)
    win._update_plant_database_panel()
    win.plant_database_panel.current_spread_spin.setValue(220.0)
    assert old_oak.metadata["plant_instance"]["current_height_cm"] == 170.0
    assert old_oak.metadata["plant_instance"]["size_observations"] == [
        {"date": "2026-04-18", "spread_cm": 220.0}
    ]

    # P0-10: panel edit on an undated plant writes a dated observation on plan_day.
    fresh_undated = CircleItem(
        1600.0,
        900.0,
        150.0,
        object_type=ObjectType.TREE,
        name="Fresh Undated",
        metadata={"plant_species": dict(PLUM_SPECIES), "plant_instance": {}},
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(fresh_undated)
    win.canvas_scene.clearSelection()
    fresh_undated.setSelected(True)
    win._update_plant_database_panel()
    win.plant_database_panel.current_spread_spin.setValue(140.0)
    assert fresh_undated.metadata["plant_instance"]["size_observations"] == [
        {"date": "2026-04-18", "spread_cm": 140.0}
    ]

    # P0-11: clicking the only available spread curve on a spread-only species picks "spread".
    dlg_spread_only = GrowthCurveDialog(
        plant_name="Spread Only",
        species={"common_name": "Spread Only", "max_spread_cm": 400.0},
        instance={"planting_date": "2021-11-06", "current_spread_cm": 100.0},
        plan_date=plan_day,
        object_type_name="TREE",
    )
    qtbot.addWidget(dlg_spread_only)
    dlg_spread_only.resize(620, 480)
    dlg_spread_only.canvas.resize(580, 280)
    plot = dlg_spread_only.canvas._plot_rect()
    mid = QPointF(plot.center().x(), plot.center().y())
    assert dlg_spread_only.canvas._pick_dimension_for_click(mid) == "spread"

    dlg_height_only = GrowthCurveDialog(
        plant_name="Height Only",
        species={"common_name": "Height Only", "max_height_cm": 400.0},
        instance={"planting_date": "2021-11-06", "current_height_cm": 100.0},
        plan_date=plan_day,
        object_type_name="TREE",
    )
    qtbot.addWidget(dlg_height_only)
    dlg_height_only.resize(620, 480)
    dlg_height_only.canvas.resize(580, 280)
    assert dlg_height_only.canvas._pick_dimension_for_click(mid) == "height"


def test_round3_regressions_legacy_alias_undated_reset_fabrication_bounds_tall_and_tour(
    qtbot, monkeypatch
) -> None:
    """Pins Round 3 P0-2, P0-3, P0-4, P0-5, P0-6, P0-7 and P1-1 end-to-end."""
    from datetime import timedelta

    from open_garden_planner.core import growth_model as gm
    from open_garden_planner.core.object_properties import PropertyRefused
    from open_garden_planner.ui.plant_details_apply import plant_details_command, read_plant_details

    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))
    plan_day = date(2026, 4, 18)

    # P0-2: legacy current_diameter_cm on a dated plant survives untouched OK, cap edit, and 1960 height edit.
    legacy_dia = CircleItem(
        400.0,
        400.0,
        150.0,
        object_type=ObjectType.TREE,
        name="Legacy Diameter Tree",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {
                "planting_date": "1960-05-01",
                "current_height_cm": 170.0,
                "current_diameter_cm": 100.0,
            },
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(legacy_dia)
    dlg_dia = GrowthCurveDialog(
        plant_name="Legacy Diameter Tree",
        species=PLUM_SPECIES,
        instance=legacy_dia.metadata["plant_instance"],
        plan_date=plan_day,
        object_type_name="TREE",
    )
    qtbot.addWidget(dlg_dia)
    assert dlg_dia.result_details()["current_spread_cm"] == 100.0
    dlg_dia.cap_height_spin.setValue(350.0)
    assert dlg_dia.result_details()["current_spread_cm"] == 100.0
    win.canvas_scene.clearSelection()
    legacy_dia.setSelected(True)
    win._update_plant_database_panel()
    win.plant_database_panel.current_height_spin.setValue(210.0)
    assert gm.current_spread_from_metadata(legacy_dia.metadata) == 100.0

    # P0-3: undated panel edit + reset preserves pre-existing independent static spread 100.
    undated_pair = CircleItem(
        700.0,
        400.0,
        150.0,
        object_type=ObjectType.TREE,
        name="Undated Static Pair",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {"current_height_cm": 170.0, "current_spread_cm": 100.0},
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(undated_pair)
    win.canvas_scene.clearSelection()
    undated_pair.setSelected(True)
    win._update_plant_database_panel()
    win.plant_database_panel.current_spread_spin.setValue(75.0)
    assert undated_pair.metadata["plant_instance"]["current_spread_cm"] == 100.0
    assert undated_pair.metadata["plant_instance"]["size_observations"] == [
        {"date": "2026-04-18", "spread_cm": 75.0}
    ]
    win.plant_database_panel.clear_current_spread_btn.click()
    assert undated_pair.metadata["plant_instance"]["current_height_cm"] == 170.0
    assert undated_pair.metadata["plant_instance"]["current_spread_cm"] == 100.0
    assert "size_observations" not in undated_pair.metadata["plant_instance"]

    # P0-4: combined planting_date + current_height_cm + explicit size_observations never fabricates 2020 row.
    comb = CircleItem(
        1000.0,
        400.0,
        150.0,
        object_type=ObjectType.TREE,
        name="Combined Write Tree",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {"planting_date": "2020-01-01", "current_height_cm": 170.0},
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(comb)
    cmd_comb = plant_details_command(
        comb,
        {
            "planting_date": "2026-04-18",
            "current_height_cm": 287.0,
            "size_observations": [{"date": "2026-04-18", "height_cm": 287.0}],
        },
    )
    win.canvas_view.command_manager.execute(cmd_comb)
    assert read_plant_details(comb)["instance"]["size_observations"] == [
        {"date": "2026-04-18", "height_cm": 287.0}
    ]
    win.canvas_view.command_manager.undo()
    assert read_plant_details(comb)["dates"]["planting_date"] == "2020-01-01"
    assert read_plant_details(comb)["instance"]["current_height_cm"] == 170.0
    win.canvas_view.command_manager.redo()
    assert read_plant_details(comb)["instance"]["size_observations"] == [
        {"date": "2026-04-18", "height_cm": 287.0}
    ]

    # P0-5: submitting a NEW out-of-range 1960 observation on a 1960 plant is refused.
    with pytest.raises(PropertyRefused) as exc_info:
        plant_details_command(
            legacy_dia,
            {"size_observations": [{"date": "1960-05-01", "height_cm": 999.0}]},
        )
    assert exc_info.value.code == "out_of_range"

    # P0-6: Properties Object height readout displays 7,000 cm target without truncating to 5,000.
    tall = CircleItem(
        1300.0,
        400.0,
        200.0,
        object_type=ObjectType.TREE,
        name="Sequoia",
        metadata={
            "plant_species": {"common_name": "Sequoia", "max_height_cm": 8000.0, "max_spread_cm": 1500.0},
            "plant_instance": {"target_height_cm": 7000.0},
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(tall)
    win.canvas_scene.clearSelection()
    tall.setSelected(True)
    win._update_properties_panel()
    assert _find_properties_spin(win, "Object height").value() == pytest.approx(7000.0)

    # P0-7: manually shrunk 150 cm oak (3000 cm species spread) plots 150 cm active curve & 3000 cm reference.
    oak_sp = {"common_name": "Oak", "max_height_cm": 2500.0, "max_spread_cm": 3000.0}
    dlg_oak = GrowthCurveDialog(
        plant_name="Shrunk Oak",
        species=oak_sp,
        instance={},
        plan_date=plan_day,
        object_type_name="TREE",
        fallback_spread_cm=150.0,
    )
    qtbot.addWidget(dlg_oak)
    assert dlg_oak.canvas.prepared_curve("spread").evaluate(plan_day).value_cm == pytest.approx(150.0)
    ref_pts = gm.sample_growth_curve(
        oak_sp,
        {"plant_instance": {}},
        date(2026, 1, 1),
        date(2040, 1, 1),
        "spread",
        "TREE",
        natural_reference=True,
    )
    assert ref_pts and all(v == pytest.approx(3000.0) for _, v in ref_pts)

    # P1-1: growth_heights_cm prepares the height curve ONCE per plant (O(N log N), not O(N^2)).
    start = date(2020, 1, 1)
    many_obs = [
        {"date": (start + timedelta(days=i * 3)).isoformat(), "height_cm": 100.0 + (i % 50) * 5.0}
        for i in range(500)
    ]
    dense_tree = CircleItem(
        1600.0,
        400.0,
        200.0,
        object_type=ObjectType.TREE,
        name="Dense Obs Tree",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {"planting_date": start.isoformat(), "size_observations": many_obs},
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.clear()
    win.canvas_scene.addItem(dense_tree)
    calls = 0
    real_prepare = gm.prepare_growth_curve

    def _counting_prepare(*args, **kwargs):
        nonlocal calls
        calls += 1
        return real_prepare(*args, **kwargs)

    monkeypatch.setattr(gm, "prepare_growth_curve", _counting_prepare)
    last_obs_day = start + timedelta(days=499 * 3)
    bounds = growth_heights_cm(win.canvas_scene, start, last_obs_day)
    assert calls == 1
    assert bounds[str(dense_tree.item_id)] == pytest.approx((100.0, 345.0))
