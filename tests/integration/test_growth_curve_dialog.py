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


def test_legacy_current_diameter_alias_survives_dialog_and_panel_edits(qtbot) -> None:
    """Legacy current_diameter_cm on a dated plant survives untouched OK, cap edit, and 1960 height edit."""
    from open_garden_planner.core import growth_model as gm

    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))
    plan_day = date(2026, 4, 18)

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


def test_undated_panel_edit_and_clear_preserves_independent_static_even_when_numeric_equal(
    qtbot,
) -> None:
    """Undated static spread 100 survives entering 75, matching 100, and clicking Clear (with undo/redo)."""
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))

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
    # Change observation to numerically match static 100.0, then Clear -> static 100.0 stays intact.
    win.plant_database_panel.current_spread_spin.setValue(100.0)
    assert undated_pair.metadata["plant_instance"]["size_observations"] == [
        {"date": "2026-04-18", "spread_cm": 100.0}
    ]
    win.plant_database_panel.clear_current_spread_btn.click()
    assert undated_pair.metadata["plant_instance"]["current_height_cm"] == 170.0
    assert undated_pair.metadata["plant_instance"]["current_spread_cm"] == 100.0
    assert "size_observations" not in undated_pair.metadata["plant_instance"]

    win.canvas_view.command_manager.undo()
    assert undated_pair.metadata["plant_instance"]["size_observations"] == [
        {"date": "2026-04-18", "spread_cm": 100.0}
    ]
    win.canvas_view.command_manager.redo()
    assert undated_pair.metadata["plant_instance"]["current_spread_cm"] == 100.0
    assert "size_observations" not in undated_pair.metadata["plant_instance"]


def test_combined_planting_date_and_explicit_observations_never_fabricate_old_row(qtbot) -> None:
    """Combined planting_date + current_height_cm + explicit size_observations keeps exact rows across undo/redo."""
    from open_garden_planner.ui.plant_details_apply import plant_details_command, read_plant_details

    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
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


def test_adding_planting_date_to_undated_plant_preserves_legacy_spread(qtbot) -> None:
    """Adding planting_date to an undated plant with a height observation preserves current_spread_cm."""
    from open_garden_planner.ui.plant_details_apply import plant_details_command, read_plant_details

    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    item = CircleItem(
        600.0,
        400.0,
        120.0,
        object_type=ObjectType.TREE,
        name="Undated Legacy Spread",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {
                "current_spread_cm": 100.0,
                "size_observations": [{"date": "2026-04-18", "height_cm": 70.0}],
            },
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(item)
    cmd = plant_details_command(item, {"planting_date": "2026-03-01"})
    win.canvas_view.command_manager.execute(cmd)
    inst = read_plant_details(item)["instance"]
    assert inst["current_spread_cm"] == 100.0
    assert inst["size_observations"] == [{"date": "2026-04-18", "height_cm": 70.0}]
    from open_garden_planner.core.growth_model import observations_for_dimension

    assert observations_for_dimension(item.metadata, "spread") == [(date(2026, 3, 1), 100.0)]
    win.canvas_view.command_manager.undo()
    assert read_plant_details(item)["dates"]["planting_date"] is None
    assert read_plant_details(item)["instance"]["current_spread_cm"] == 100.0
    win.canvas_view.command_manager.redo()
    assert read_plant_details(item)["instance"]["current_spread_cm"] == 100.0

    # Repeating the identical planting_date write refuses as unchanged (never deletes legacy spread).
    from open_garden_planner.core.object_properties import PropertyRefused

    with pytest.raises(PropertyRefused) as exc_info:
        plant_details_command(item, {"planting_date": "2026-03-01"})
    assert exc_info.value.code == "unchanged"
    assert read_plant_details(item)["instance"]["current_spread_cm"] == 100.0

    # Repeating unchanged planting_date alongside a notes edit preserves legacy dimensions.
    cmd_notes = plant_details_command(item, {"planting_date": "2026-03-01", "notes": "kept"})
    win.canvas_view.command_manager.execute(cmd_notes)
    assert read_plant_details(item)["instance"]["current_spread_cm"] == 100.0
    assert read_plant_details(item)["instance"]["notes"] == "kept"
    win.canvas_view.command_manager.undo()
    assert read_plant_details(item)["instance"]["current_spread_cm"] == 100.0
    assert read_plant_details(item)["instance"]["notes"] is None


def test_dialog_partial_planting_row_preserves_legacy_diameter_and_1960_reset_commits(
    qtbot,
) -> None:
    """Partial planting-date row keeps legacy current_diameter_cm; Reset on 1960 plant commits & undoes."""
    from open_garden_planner.core.object_properties import PropertyRefused
    from open_garden_planner.ui.plant_details_apply import plant_details_command

    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    plan_day = date(2026, 4, 18)

    # Partial planting row (height only) + legacy current_diameter_cm=100 -> untouched OK keeps 100.
    dlg_partial = GrowthCurveDialog(
        plant_name="Partial Planting Row",
        species=PLUM_SPECIES,
        instance={
            "planting_date": "2021-11-06",
            "current_diameter_cm": 100.0,
            "size_observations": [{"date": "2021-11-06", "height_cm": 170.0}],
        },
        plan_date=plan_day,
        object_type_name="TREE",
    )
    qtbot.addWidget(dlg_partial)
    assert dlg_partial.result_details()["current_spread_cm"] == 100.0

    # Submitting a NEW out-of-range 1960 observation is still refused.
    old_tree = CircleItem(
        400.0,
        400.0,
        150.0,
        object_type=ObjectType.TREE,
        name="Old Tree 1960",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {
                "planting_date": "1960-05-01",
                "current_height_cm": 170.0,
                "current_spread_cm": 110.0,
                "target_height_cm": 350.0,
                "size_observations": [{"date": "2026-04-18", "height_cm": 290.0}],
            },
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(old_tree)
    with pytest.raises(PropertyRefused) as exc_info:
        plant_details_command(
            old_tree,
            {"size_observations": [{"date": "1960-05-01", "height_cm": 999.0}]},
        )
    assert exc_info.value.code == "out_of_range"

    # Dialog Reset on 1960 plant keeps legacy 1960 anchor out of size_observations and commits cleanly.
    dlg_1960 = GrowthCurveDialog(
        plant_name="Old Tree 1960",
        species=PLUM_SPECIES,
        instance=old_tree.metadata["plant_instance"],
        plan_date=plan_day,
        object_type_name="TREE",
    )
    qtbot.addWidget(dlg_1960)
    dlg_1960._on_reset_curve()
    res = dlg_1960.result_details()
    assert res["size_observations"] is None
    assert res["current_height_cm"] == 170.0
    assert res["current_spread_cm"] == 110.0
    assert res["target_height_cm"] is None
    cmd = plant_details_command(old_tree, res)
    win.canvas_view.command_manager.execute(cmd)
    assert "size_observations" not in old_tree.metadata["plant_instance"]
    assert old_tree.metadata["plant_instance"]["current_height_cm"] == 170.0
    win.canvas_view.command_manager.undo()
    assert old_tree.metadata["plant_instance"]["target_height_cm"] == 350.0
    assert old_tree.metadata["plant_instance"]["size_observations"] == [
        {"date": "2026-04-18", "height_cm": 290.0}
    ]


def test_properties_tall_height_override_cap_and_plant_details_override_notice(qtbot) -> None:
    """Properties displays 7,000 cm target, snaps >5,000 cm typed override back; Plant Details shows override notice."""
    from open_garden_planner.core.object_height import explicit_height_cm
    from open_garden_planner.ui.canvas.sun_shadow_controller import collect_shadow_casters

    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))
    plan_day = date(2026, 4, 18)

    # 7,000 cm target displays without truncation, and typing 6,000 cm snaps back with explanation.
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
    h_spin = _find_properties_spin(win, "Object height")
    assert h_spin.value() == pytest.approx(7000.0)
    depth_before = win.canvas_view.command_manager.undo_depth
    # Real keyboard entry ("6000" + Return) must NOT commit intermediate "6"/"60"/"600".
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    le = h_spin.lineEdit()
    assert le is not None
    le.selectAll()
    QTest.keyClicks(le, "6000")
    QTest.keyClick(le, Qt.Key.Key_Return)
    assert explicit_height_cm(tall.metadata) is None
    assert win.canvas_view.command_manager.undo_depth == depth_before
    assert h_spin.value() == pytest.approx(7000.0)
    assert "cannot exceed" in h_spin.toolTip().lower()

    # Paste + focus loss also refuses without writing intermediate overrides.
    le.setText("6000")
    h_spin.interpretText()
    assert explicit_height_cm(tall.metadata) is None
    assert win.canvas_view.command_manager.undo_depth == depth_before
    assert h_spin.value() == pytest.approx(7000.0)

    # Explicit 500 cm override on plum surfaces notice in Plant Details and stays consistent with shadows.
    plum = CircleItem(
        500.0,
        400.0,
        150.0,
        object_type=ObjectType.TREE,
        name="Overridden Plum",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {"planting_date": "2021-11-06", "current_height_cm": 170.0},
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(plum)
    win.canvas_scene.clearSelection()
    plum.setSelected(True)
    win._update_properties_panel()
    win._update_plant_database_panel()
    assert win.plant_database_panel.height_override_notice.isHidden() is True

    plum_h_spin = _find_properties_spin(win, "Object height")
    plum_h_spin.setValue(500.0)
    win._update_plant_database_panel()
    assert win.plant_database_panel.height_override_notice.isHidden() is False
    assert "5" in win.plant_database_panel.height_override_notice.text()
    casters = [h for _fp, h, _b in collect_shadow_casters(win.canvas_scene, plan_day)]
    assert any(abs(h - 500.0) < 1e-3 for h in casters)

    win.canvas_view.command_manager.undo()
    win._update_plant_database_panel()
    assert win.plant_database_panel.height_override_notice.isHidden() is True


def test_same_selection_static_circle_resize_refreshes_plant_details_and_dialog_reference(
    qtbot,
) -> None:
    """Resizing a selected static oak circle refreshes PlantDatabasePanel readout and preview in place."""
    from open_garden_planner.core import growth_model as gm

    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))
    plan_day = date(2026, 4, 18)

    oak_sp = {
        "common_name": "Oak",
        "scientific_name": "Quercus robur",
        "max_height_cm": 2500.0,
        "max_spread_cm": 3000.0,
    }
    oak = CircleItem(
        900.0,
        400.0,
        75.0,
        object_type=ObjectType.TREE,
        name="Shrunk Oak",
        metadata={"plant_species": dict(oak_sp), "plant_instance": {}},
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(oak)
    win.canvas_scene.clearSelection()
    oak.setSelected(True)
    win._update_plant_database_panel()
    assert win.plant_database_panel.growth_curve_preview._fallback_spread_cm == pytest.approx(150.0)

    # Live same-selection resize (radius 75 -> 120) must refresh preview & Auto spread without re-selecting.
    oak.set_radius_centered(120.0)
    win.plant_database_panel.set_selected_items([oak])
    assert win.plant_database_panel.growth_curve_preview._fallback_spread_cm == pytest.approx(240.0)
    assert "240" in win.plant_database_panel.current_spread_spin.specialValueText() or (
        "2.4" in win.plant_database_panel.current_spread_spin.specialValueText()
    )

    # Dialog still plots active static curve at 150 cm and natural reference at 3000 cm.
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


@pytest.mark.parametrize("system", ["metric", "imperial"])
def test_dialog_date_edit_preserves_fractional_observation_value(qtbot, system: str) -> None:
    """Changing only a selected point's date preserves exact fractional cm in metric and imperial."""
    from PyQt6.QtCore import QDate

    from open_garden_planner.core.unit_preference import get_unit_preference
    from open_garden_planner.core.units import UnitSystem

    pref = get_unit_preference()
    prev = pref.profile
    try:
        pref.set_system(UnitSystem.IMPERIAL if system == "imperial" else UnitSystem.METRIC)
        dlg = GrowthCurveDialog(
            plant_name="Precision Tree",
            species=PLUM_SPECIES,
            instance={
                "planting_date": "2021-11-06",
                "size_observations": [{"date": "2024-06-15", "height_cm": 123.6}],
            },
            plan_date=date(2026, 4, 18),
            object_type_name="TREE",
        )
        qtbot.addWidget(dlg)
        dlg.canvas.set_selected_point(("height", date(2024, 6, 15)))
        dlg.point_date_edit.setDate(QDate(2024, 6, 16))
        obs = dlg.result_details()["size_observations"]
        assert obs == [{"date": "2024-06-16", "height_cm": pytest.approx(123.6)}]
    finally:
        pref.set_profile(prev)


def test_growth_heights_cm_prepares_curve_once_per_plant(qtbot, monkeypatch) -> None:
    """growth_heights_cm prepares the height curve ONCE per plant (O(N log N), not O(N^2))."""
    from datetime import timedelta

    from open_garden_planner.core import growth_model as gm

    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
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


def test_species_max_edit_refreshes_selected_diameter_annotation_and_undo(qtbot) -> None:
    """Editing species max_spread_cm refreshes a selected plant's diameter annotation on execute/undo/redo."""
    from open_garden_planner.ui.operations.libraries import custom_species_edit_command

    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))
    plum = CircleItem(
        500.0,
        500.0,
        300.0,
        object_type=ObjectType.TREE,
        name="Plum",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {
                "planting_date": "2021-11-06",
                "current_height_cm": 170.0,
                "current_spread_cm": 120.0,
            },
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(plum)
    plum.setSelected(True)
    assert plum._diameter_label is not None
    before_text = plum._diameter_label._text
    before_w = plum._visual_plant_diameter_cm(plum.rect().width())
    assert f"{before_w / 100.0:.2f}" in before_text

    wider_species = dict(PLUM_SPECIES, max_spread_cm=1200.0)
    cmd = custom_species_edit_command(plum, dict(PLUM_SPECIES), wider_species)
    win.canvas_view.command_manager.execute(cmd)
    assert plum.radius == pytest.approx(300.0)  # footprint preserved; only grown canopy changed
    after_text = plum._diameter_label._text
    after_w = plum._visual_plant_diameter_cm(plum.rect().width())
    assert after_w > before_w + 50.0
    assert after_text != before_text
    assert f"{after_w / 100.0:.2f}" in after_text

    win.canvas_view.command_manager.undo()
    assert plum._diameter_label._text == before_text

    win.canvas_view.command_manager.redo()
    assert plum._diameter_label._text == after_text


def test_empty_undated_plant_first_edit_and_single_clear_restores_auto_with_undo(qtbot) -> None:
    """Empty undated plant: enter 123 cm -> single Clear reverts cleanly to auto + unlocks handles."""
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))
    plant = CircleItem(
        600.0,
        600.0,
        300.0,
        object_type=ObjectType.TREE,
        name="Empty Undated Plum",
        metadata={"plant_species": dict(PLUM_SPECIES), "plant_instance": {}},
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(plant)
    plant.setSelected(True)
    win._update_plant_database_panel()
    assert [c for c in plant.childItems() if isinstance(c, ResizeHandle) and c.isVisible()]

    win.plant_database_panel.current_spread_spin.setValue(123.0)
    assert "current_spread_cm" not in plant.metadata["plant_instance"]
    assert plant.metadata["plant_instance"]["size_observations"] == [
        {"date": "2026-04-18", "spread_cm": 123.0}
    ]
    assert [c for c in plant.childItems() if isinstance(c, ResizeHandle) and c.isVisible()] == []

    # One click of Clear removes the observation and returns immediately to unlocked Auto (600 cm).
    win.plant_database_panel.clear_current_spread_btn.click()
    assert plant.metadata.get("plant_instance", {}) == {}
    assert [c for c in plant.childItems() if isinstance(c, ResizeHandle) and c.isVisible()]
    assert win.plant_database_panel.clear_current_spread_btn.isEnabled() is False

    win.canvas_view.command_manager.undo()
    assert plant.metadata["plant_instance"]["size_observations"] == [
        {"date": "2026-04-18", "spread_cm": 123.0}
    ]
    win.canvas_view.command_manager.redo()
    assert plant.metadata.get("plant_instance", {}) == {}


def test_dialog_legacy_out_of_range_point_edit_sub_cm_date_move_and_extreme_bounds(qtbot) -> None:
    """Covers legacy 1960/2150 anchor size-only edit, refused out-of-range move, 0.4 cm date move, and 9999-12-31 bounds."""
    from PyQt6.QtCore import QDate

    from open_garden_planner.core.sim_clock import MAX_PLAN_DATE
    from open_garden_planner.ui.dialogs.growth_curve_dialog import (
        GrowthCurvePreviewWidget,
        _chart_date_bounds,
    )

    plan_day = date(2026, 4, 18)

    # 1. Pre-1971 legacy anchor (1960-05-01): shows actual date, size-only edit keeps 1960 in current_height_cm.
    dlg_1960 = GrowthCurveDialog(
        plant_name="Old Tree 1960",
        species=PLUM_SPECIES,
        instance={"planting_date": "1960-05-01", "current_height_cm": 170.0},
        plan_date=plan_day,
        object_type_name="TREE",
    )
    qtbot.addWidget(dlg_1960)
    dlg_1960.canvas.set_selected_point(("height", date(1960, 5, 1)))
    assert dlg_1960.point_date_edit.date() == QDate(1960, 5, 1)
    dlg_1960.point_size_spin.setValue(180.0)
    res_1960 = dlg_1960.result_details()
    assert res_1960["current_height_cm"] == 180.0
    assert res_1960.get("size_observations") is None
    # Moving to another out-of-range date (1965-05-01) is explicitly refused.
    assert dlg_1960.canvas.update_selected_point(date(1965, 5, 1), 180.0) is False

    # 2. Post-MAX_PLAN_DATE (2999-12-31) legacy anchor (3050-05-01): plotted INSIDE canvas,
    # directly clickable via real mouse press, size-only edit keeps legacy field, move refused.
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QMouseEvent

    dlg_3050 = GrowthCurveDialog(
        plant_name="Future Tree 3050",
        species=PLUM_SPECIES,
        instance={"planting_date": "3050-05-01", "current_height_cm": 170.0},
        plan_date=plan_day,
        object_type_name="TREE",
    )
    qtbot.addWidget(dlg_3050)
    dlg_3050.resize(680, 480)
    dlg_3050.canvas.resize(640, 280)
    plot_3050 = dlg_3050.canvas._plot_rect()
    s3050, _e3050, td3050, my3050 = dlg_3050.canvas._axis_bounds()
    pt_3050 = dlg_3050.canvas._to_pixel(date(3050, 5, 1), 170.0, plot_3050, s3050, td3050, my3050)
    assert plot_3050.left() <= pt_3050.x() <= plot_3050.right()
    press_3050 = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        pt_3050,
        pt_3050,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    dlg_3050.canvas.mousePressEvent(press_3050)
    rel_3050 = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        pt_3050,
        pt_3050,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    dlg_3050.canvas.mouseReleaseEvent(rel_3050)
    assert dlg_3050.canvas.selected_point() == ("height", date(3050, 5, 1))
    assert dlg_3050.point_date_edit.date() == QDate(3050, 5, 1)
    dlg_3050.point_size_spin.setValue(195.0)
    assert dlg_3050.result_details()["current_height_cm"] == 195.0
    assert dlg_3050.result_details().get("size_observations") is None
    assert dlg_3050.canvas.update_selected_point(date(3055, 5, 1), 195.0) is False

    # 3. Sub-1 cm observation (0.4 cm): date-only move preserves exact 0.4 cm without clamping to 1.0 cm.
    dlg_sub = GrowthCurveDialog(
        plant_name="Seedling",
        species=PLUM_SPECIES,
        instance={
            "planting_date": "2024-05-01",
            "size_observations": [{"date": "2024-06-15", "height_cm": 0.4}],
        },
        plan_date=plan_day,
        object_type_name="TREE",
    )
    qtbot.addWidget(dlg_sub)
    dlg_sub.canvas.set_selected_point(("height", date(2024, 6, 15)))
    assert dlg_sub.point_size_spin.value() == pytest.approx(0.4)
    assert "0.4" in dlg_sub.point_size_spin.text()
    dlg_sub.point_date_edit.setDate(QDate(2024, 6, 16))
    assert dlg_sub.result_details()["size_observations"] == [
        {"date": "2024-06-16", "height_cm": pytest.approx(0.4)}
    ]

    # 4. Extreme calendar dates (9999-12-31, 0001-01-01, MAX_PLAN_DATE) never overflow during painting.
    for extreme_day in (date(9999, 12, 31), date(1, 1, 1), MAX_PLAN_DATE):
        meta = {"plant_instance": {"planting_date": extreme_day.isoformat(), "current_height_cm": 150.0}}
        start, end = _chart_date_bounds(PLUM_SPECIES, meta, plan_day, "TREE")
        assert start < end
        start_max, end_max = _chart_date_bounds(PLUM_SPECIES, meta, MAX_PLAN_DATE, "TREE")
        assert start_max < end_max
        preview = GrowthCurvePreviewWidget()
        qtbot.addWidget(preview)
        preview.set_plant_state(PLUM_SPECIES, meta, plan_day, "TREE")
        preview.resize(180, 64)
        preview.grab()


def test_vertical_drag_preserves_exact_date_on_legacy_and_ordinary_points(qtbot) -> None:
    """Real vertical mouse drag (dx=0) updates size while keeping exact 1960-05-01 and 2026-04-18 dates."""
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QMouseEvent

    plan_day = date(2026, 4, 18)

    def _vertical_drag(dlg: GrowthCurveDialog, obs_day: date, val_cm: float, dy_px: float) -> None:
        dlg.resize(680, 480)
        dlg.canvas.resize(640, 280)
        plot = dlg.canvas._plot_rect()
        start, _end, total_days, max_y = dlg.canvas._axis_bounds()
        pt = dlg.canvas._to_pixel(obs_day, val_cm, plot, start, total_days, max_y)
        dst = QPointF(pt.x(), pt.y() + dy_px)
        for ev_type, pos, btn, btns in (
            (QEvent.Type.MouseButtonPress, pt, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton),
            (QEvent.Type.MouseMove, dst, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton),
            (QEvent.Type.MouseButtonRelease, dst, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton),
        ):
            ev = QMouseEvent(ev_type, pos, pos, btn, btns, Qt.KeyboardModifier.NoModifier)
            if ev_type == QEvent.Type.MouseButtonPress:
                dlg.canvas.mousePressEvent(ev)
            elif ev_type == QEvent.Type.MouseMove:
                dlg.canvas.mouseMoveEvent(ev)
            else:
                dlg.canvas.mouseReleaseEvent(ev)

    # Legacy 1960-05-01 point: vertical drag keeps current_height_cm on 1960, never moves to 1971.
    dlg_1960 = GrowthCurveDialog(
        plant_name="Old Tree 1960",
        species=PLUM_SPECIES,
        instance={"planting_date": "1960-05-01", "current_height_cm": 170.0},
        plan_date=plan_day,
        object_type_name="TREE",
    )
    qtbot.addWidget(dlg_1960)
    _vertical_drag(dlg_1960, date(1960, 5, 1), 170.0, -10.0)
    res_1960 = dlg_1960.result_details()
    assert res_1960.get("size_observations") is None
    assert res_1960["current_height_cm"] is not None
    assert res_1960["current_height_cm"] > 170.0

    # Ordinary 2026-04-18 point: vertical drag keeps exact date 2026-04-18 (no 2-day drift).
    dlg_ord = GrowthCurveDialog(
        plant_name="Ordinary Tree",
        species=PLUM_SPECIES,
        instance={
            "planting_date": "2021-11-06",
            "size_observations": [{"date": "2026-04-18", "height_cm": 250.0}],
        },
        plan_date=plan_day,
        object_type_name="TREE",
    )
    qtbot.addWidget(dlg_ord)
    _vertical_drag(dlg_ord, date(2026, 4, 18), 250.0, -10.0)
    obs_ord = dlg_ord.result_details()["size_observations"]
    assert len(obs_ord) == 1
    assert obs_ord[0]["date"] == "2026-04-18"
    assert obs_ord[0]["height_cm"] > 250.0


def test_typing_multi_digit_width_in_plant_details_never_persists_unintended_cap(qtbot) -> None:
    """Typing '200' on a 150 cm footprint / 600 cm species stores no cap; typing '40' preserves 150 cm cap."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    from open_garden_planner.core.plant_sizing import sizing_for_item

    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))

    plant = CircleItem(
        400.0,
        400.0,
        75.0,  # 150 cm footprint vs 600 cm species max
        object_type=ObjectType.TREE,
        name="Reduced Footprint Tree",
        metadata={"plant_species": dict(PLUM_SPECIES), "plant_instance": {}},
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(plant)
    plant.setSelected(True)
    win._update_plant_database_panel()

    le = win.plant_database_panel.current_spread_spin.lineEdit()
    assert le is not None
    le.selectAll()
    QTest.keyClicks(le, "200")
    QTest.keyClick(le, Qt.Key.Key_Return)
    assert "target_spread_cm" not in plant.metadata["plant_instance"]
    assert plant.metadata["plant_instance"]["size_observations"] == [
        {"date": "2026-04-18", "spread_cm": 200.0}
    ]
    assert sizing_for_item(plant).effective_spacing_radius_cm == pytest.approx(300.0)

    # Undo removes the single atomic edit.
    win.canvas_view.command_manager.undo()
    assert plant.metadata.get("plant_instance", {}) == {}

    # Typing '40' (< 150 cm reduced footprint) preserves target_spread_cm=150 cm.
    win._update_plant_database_panel()
    le.selectAll()
    QTest.keyClicks(le, "40")
    QTest.keyClick(le, Qt.Key.Key_Return)
    assert plant.metadata["plant_instance"]["target_spread_cm"] == pytest.approx(150.0)
    assert plant.metadata["plant_instance"]["size_observations"] == [
        {"date": "2026-04-18", "spread_cm": 40.0}
    ]
    assert sizing_for_item(plant).effective_spacing_radius_cm == pytest.approx(75.0)
    win.canvas_view.command_manager.undo()
    assert plant.metadata.get("plant_instance", {}) == {}


def test_fractional_sub_cm_measurements_agree_across_panels_and_dialog(qtbot) -> None:
    """Valid 0.4 cm height, spread and pruning cap display '0.4' across Plant Details, Properties and Dialog."""
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))
    plan_day = date(2026, 4, 18)

    tiny = CircleItem(
        400.0,
        400.0,
        50.0,
        object_type=ObjectType.PERENNIAL,
        name="Micro Seedling",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {
                "planting_date": "2026-04-18",
                "current_height_cm": 0.4,
                "current_spread_cm": 0.4,
                "target_height_cm": 0.4,
            },
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(tiny)
    tiny.setSelected(True)
    win._update_plant_database_panel()
    win._update_properties_panel()

    panel = win.plant_database_panel
    assert panel.current_height_spin.value() == pytest.approx(0.4)
    assert "0.4" in panel.current_height_spin.text()
    assert panel.current_spread_spin.value() == pytest.approx(0.4)
    assert "0.4" in panel.current_spread_spin.text()
    assert panel.target_height_spin.value() == pytest.approx(0.4)
    assert "0.4" in panel.target_height_spin.text()

    prop_h = _find_properties_spin(win, "Object height")
    prop_d = _find_properties_spin(win, "Diameter")
    assert prop_h.value() == pytest.approx(0.4)
    assert "0.4" in prop_h.text()
    assert prop_d.value() == pytest.approx(0.4)
    assert "0.4" in prop_d.text()

    dlg = GrowthCurveDialog(
        plant_name="Micro Seedling",
        species=PLUM_SPECIES,
        instance=tiny.metadata["plant_instance"],
        plan_date=plan_day,
        object_type_name="PERENNIAL",
    )
    qtbot.addWidget(dlg)
    assert dlg.cap_height_spin.value() == pytest.approx(0.4)
    assert "0.4" in dlg.cap_height_spin.text()


def test_speciesless_capped_plant_remains_editable_and_untouched_legacy_dialog_is_noop(qtbot) -> None:
    """Species removal keeps growth controls accessible to unlock handles; untouched legacy dialog does not dirty."""
    from open_garden_planner.core.object_properties import PropertyRefused
    from open_garden_planner.ui.plant_details_apply import plant_details_command

    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))
    plan_day = date(2026, 4, 18)

    # 1. Assign species -> cap spread -> remove species -> Clear cap -> handles unlock -> undo re-locks.
    plant = CircleItem(
        400.0,
        400.0,
        150.0,
        object_type=ObjectType.TREE,
        name="Capped Plant",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {"target_spread_cm": 150.0},
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(plant)
    plant.setSelected(True)
    win._update_plant_database_panel()
    assert [c for c in plant.childItems() if isinstance(c, ResizeHandle) and c.isVisible()] == []

    # Remove species metadata from the capped plant.
    plant.metadata.pop("plant_species", None)
    win._update_plant_database_panel()
    panel = win.plant_database_panel
    assert panel.target_spread_spin.isHidden() is False
    assert panel.clear_target_spread_btn.isHidden() is False
    assert panel.edit_growth_curve_btn.isHidden() is False

    panel.clear_target_spread_btn.click()
    assert "target_spread_cm" not in plant.metadata.get("plant_instance", {})
    assert [c for c in plant.childItems() if isinstance(c, ResizeHandle) and c.isVisible()]
    win.canvas_view.command_manager.undo()
    assert plant.metadata["plant_instance"]["target_spread_cm"] == pytest.approx(150.0)
    assert [c for c in plant.childItems() if isinstance(c, ResizeHandle) and c.isVisible()] == []

    # 2. Opening GrowthCurveDialog untouched on a legacy plant does not materialize size_observations.
    legacy = CircleItem(
        700.0,
        400.0,
        150.0,
        object_type=ObjectType.TREE,
        name="Legacy Plant",
        metadata={
            "plant_species": dict(PLUM_SPECIES),
            "plant_instance": {
                "planting_date": "2021-11-06",
                "current_height_cm": 170.0,
                "current_spread_cm": 100.0,
            },
        },
        layer_id=win.canvas_scene.active_layer.id,
    )
    win.canvas_scene.addItem(legacy)
    dlg = GrowthCurveDialog(
        plant_name="Legacy Plant",
        species=PLUM_SPECIES,
        instance=legacy.metadata["plant_instance"],
        plan_date=plan_day,
        object_type_name="TREE",
    )
    qtbot.addWidget(dlg)
    assert dlg.has_changes() is False
    assert "size_observations" not in dlg.result_details()
    with pytest.raises(PropertyRefused) as exc_info:
        plant_details_command(legacy, dlg.result_details())
    assert exc_info.value.code == "unchanged"


def test_sub_cm_drag_step_down_and_typed_fractional_caps_preserve_precision(qtbot) -> None:
    """Horizontal drag keeps 0.4 cm; downward drag/stepBy never jump up to 1 cm; typing 0.4/0.6/12.5 caps works."""
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QMouseEvent
    from PyQt6.QtTest import QTest

    plan_day = date(2026, 4, 18)

    def _drag(dlg: GrowthCurveDialog, obs_day: date, val_cm: float, dx: float, dy: float) -> None:
        dlg.resize(680, 480)
        dlg.canvas.resize(640, 280)
        plot = dlg.canvas._plot_rect()
        start, _end, total_days, max_y = dlg.canvas._axis_bounds()
        pt = dlg.canvas._to_pixel(obs_day, val_cm, plot, start, total_days, max_y)
        dst = QPointF(pt.x() + dx, pt.y() + dy)
        for ev_type, pos, btn, btns in (
            (QEvent.Type.MouseButtonPress, pt, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton),
            (QEvent.Type.MouseMove, dst, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton),
            (QEvent.Type.MouseButtonRelease, dst, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton),
        ):
            ev = QMouseEvent(ev_type, pos, pos, btn, btns, Qt.KeyboardModifier.NoModifier)
            if ev_type == QEvent.Type.MouseButtonPress:
                dlg.canvas.mousePressEvent(ev)
            elif ev_type == QEvent.Type.MouseMove:
                dlg.canvas.mouseMoveEvent(ev)
            else:
                dlg.canvas.mouseReleaseEvent(ev)

    # 1. Horizontal 40 px drag (including 3 px upward wrist drift) on a 0.4 cm point
    # moves the date while keeping exact 0.4 cm.
    dlg_h = GrowthCurveDialog(
        plant_name="Seedling",
        species=PLUM_SPECIES,
        instance={
            "planting_date": "2024-05-01",
            "size_observations": [{"date": "2024-06-15", "height_cm": 0.4}],
        },
        plan_date=plan_day,
        object_type_name="TREE",
    )
    qtbot.addWidget(dlg_h)
    _drag(dlg_h, date(2024, 6, 15), 0.4, dx=40.0, dy=-3.0)
    obs_h = dlg_h.result_details()["size_observations"]
    assert len(obs_h) == 1
    assert obs_h[0]["date"] != "2024-06-15"
    assert obs_h[0]["height_cm"] == pytest.approx(0.4)

    # 2. Downward vertical drag on 0.4 cm never jumps UP to 1.0 cm; upward drag increases size.
    _drag(dlg_h, date.fromisoformat(obs_h[0]["date"]), 0.4, dx=0.0, dy=10.0)
    obs_down = dlg_h.result_details()["size_observations"]
    assert obs_down[0]["height_cm"] == pytest.approx(0.4)
    _drag(dlg_h, date.fromisoformat(obs_down[0]["date"]), 0.4, dx=0.0, dy=-25.0)
    obs_up = dlg_h.result_details()["size_observations"]
    assert obs_up[0]["height_cm"] > 1.0

    # 3. _GrowthSizeSpinBox.stepBy(-1) in BOTH metric and imperial never lands on 0,
    # never clears a cap, and never jumps a sub-1 cm value up to 1.0 cm.
    from open_garden_planner.core.unit_preference import get_unit_preference
    from open_garden_planner.core.units import UnitSystem

    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))
    pref = get_unit_preference()
    prev_profile = pref.profile
    try:
        for sys_mode in (UnitSystem.METRIC, UnitSystem.IMPERIAL):
            pref.set_system(sys_mode)
            tiny = CircleItem(
                400.0,
                400.0,
                50.0,
                object_type=ObjectType.PERENNIAL,
                name=f"Tiny-{sys_mode.value}",
                metadata={
                    "plant_species": dict(PLUM_SPECIES),
                    "plant_instance": {
                        "planting_date": "2026-04-18",
                        "current_spread_cm": 0.4,
                        "target_spread_cm": 0.4,
                    },
                },
                layer_id=win.canvas_scene.active_layer.id,
            )
            win.canvas_scene.addItem(tiny)
            win.canvas_scene.clearSelection()
            tiny.setSelected(True)
            win._update_plant_database_panel()
            win.plant_database_panel.current_spread_spin.stepBy(-1)
            assert win.plant_database_panel.current_spread_spin.value() == pytest.approx(0.4)
            win.plant_database_panel.target_spread_spin.stepBy(-1)
            assert win.plant_database_panel.target_spread_spin.value() == pytest.approx(0.4)
            assert tiny.metadata["plant_instance"]["target_spread_cm"] == pytest.approx(0.4)

            small12 = CircleItem(
                600.0,
                400.0,
                50.0,
                object_type=ObjectType.PERENNIAL,
                name=f"Small12-{sys_mode.value}",
                metadata={
                    "plant_species": dict(PLUM_SPECIES),
                    "plant_instance": {
                        "planting_date": "2026-04-18",
                        "current_spread_cm": 12.0,
                        "target_spread_cm": 12.0,
                    },
                },
                layer_id=win.canvas_scene.active_layer.id,
            )
            win.canvas_scene.addItem(small12)
            win.canvas_scene.clearSelection()
            small12.setSelected(True)
            win._update_plant_database_panel()
            win.plant_database_panel.current_spread_spin.stepBy(-1)
            assert win.plant_database_panel.current_spread_spin.value() >= 1.0
            assert small12.metadata["plant_instance"]["current_spread_cm"] >= 1.0
            win.plant_database_panel.target_spread_spin.stepBy(-1)
            assert win.plant_database_panel.target_spread_spin.value() >= 1.0
            assert small12.metadata["plant_instance"]["target_spread_cm"] >= 1.0

            # Every GrowthCurveDialog spinbox shares GrowthSizeSpinBox: stepping down from
            # 12 cm or 0.4 cm in metric/imperial never drops onto 0/Auto or jumps up to 1 cm.
            dlg_step = GrowthCurveDialog(
                plant_name=f"Step-{sys_mode.value}",
                species=PLUM_SPECIES,
                instance={
                    "planting_date": "2024-05-01",
                    "size_observations": [{"date": "2024-06-15", "height_cm": 12.0}],
                    "target_height_cm": 12.0,
                    "target_spread_cm": 12.0,
                },
                plan_date=plan_day,
                object_type_name="TREE",
            )
            qtbot.addWidget(dlg_step)
            dlg_step.canvas.set_selected_point(("height", date(2024, 6, 15)))
            for spin in (
                dlg_step.point_size_spin,
                dlg_step.cap_height_spin,
                dlg_step.cap_spread_spin,
            ):
                spin.stepBy(-1)
                assert spin.value() >= 1.0
            res_step = dlg_step.result_details()
            assert res_step["target_height_cm"] is not None and res_step["target_height_cm"] >= 1.0
            assert res_step["target_spread_cm"] is not None and res_step["target_spread_cm"] >= 1.0
            assert res_step["size_observations"][0]["height_cm"] >= 1.0

            dlg_tiny = GrowthCurveDialog(
                plant_name=f"TinyStep-{sys_mode.value}",
                species=PLUM_SPECIES,
                instance={
                    "planting_date": "2024-05-01",
                    "size_observations": [{"date": "2024-06-15", "height_cm": 0.4}],
                    "target_height_cm": 0.4,
                    "target_spread_cm": 0.4,
                },
                plan_date=plan_day,
                object_type_name="TREE",
            )
            qtbot.addWidget(dlg_tiny)
            dlg_tiny.canvas.set_selected_point(("height", date(2024, 6, 15)))
            for spin in (
                dlg_tiny.point_size_spin,
                dlg_tiny.cap_height_spin,
                dlg_tiny.cap_spread_spin,
            ):
                spin.stepBy(-1)
                assert spin.value() == pytest.approx(0.4)
    finally:
        pref.set_profile(prev_profile)

    # 4. Typing fractional caps (0.4 into fresh cap, 0.6 over 0.4, 12.5) in GrowthCurveDialog.
    dlg_cap = GrowthCurveDialog(
        plant_name="Fractional Cap",
        species=PLUM_SPECIES,
        instance={"planting_date": "2024-05-01"},
        plan_date=plan_day,
        object_type_name="TREE",
    )
    qtbot.addWidget(dlg_cap)
    cap_le = dlg_cap.cap_height_spin.lineEdit()
    assert cap_le is not None
    for typed, expected in (("0.4", 0.4), ("0.6", 0.6), ("12.5", 12.5)):
        cap_le.selectAll()
        QTest.keyClicks(cap_le, typed)
        QTest.keyClick(cap_le, Qt.Key.Key_Return)
        assert dlg_cap.result_details()["target_height_cm"] == pytest.approx(expected)
