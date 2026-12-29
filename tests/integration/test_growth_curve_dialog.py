"""End-to-end integration tests for #1309: plan-date sizing, monotonic editing,
Auto-derived display, Properties consistency, and the interactive Growth Curve dialog.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest
from PyQt6.QtCore import QDate, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QDialog

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.core.growth_model import grown_height_cm, grown_spread_cm
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.ui.canvas.footprints import plant_canopy_radius_cm
from open_garden_planner.ui.canvas.items import CircleItem
from open_garden_planner.ui.dialogs.growth_curve_dialog import GrowthCurveDialog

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


def test_plan_date_panel_edit_is_monotonic_and_matches_2d_and_3d(qtbot) -> None:
    """Issue #1309 regression pin: Plant Details shows the plan-date size, lowering
    width reduces 2D and 3D monotonically, step-down stops at 1 cm (never jumps wider),
    and clearing switches explicitly to Auto (~derived)."""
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

    # Plant Details spinboxes agree with the grown size at the plan date.
    assert panel.current_height_spin.value() == pytest.approx(expected_h, abs=1.0)
    assert panel.current_spread_spin.value() == pytest.approx(expected_w, abs=1.0)

    # Lowering width on the plan date reduces the rendered 2D/3D canopy 1:1 monotonically.
    prev_canopy = plant_canopy_radius_cm(plum, plan_day) * 2.0
    for target_w in (200.0, 100.0, 50.0, 10.0):
        panel.current_spread_spin.setValue(target_w)
        canopy = plant_canopy_radius_cm(plum, plan_day) * 2.0
        visual = plum._visual_plant_diameter_cm(plum.radius * 2.0)
        assert canopy == pytest.approx(target_w, abs=0.5)
        assert visual == pytest.approx(target_w, abs=0.5)
        assert canopy < prev_canopy
        prev_canopy = canopy

    # Stepping down from 10 cm stops at 1 cm instead of jumping silently into 0 (Auto).
    panel.current_spread_spin.stepBy(-2)
    assert panel.current_spread_spin.value() == pytest.approx(1.0)
    assert plant_canopy_radius_cm(plum, plan_day) * 2.0 == pytest.approx(1.0)

    # Clearing spread on the plan date reverts to the earlier forecast; clearing again
    # removes spread observations and explicitly shows Auto (~derived) instead of "0 cm".
    panel.clear_current_spread_btn.click()
    assert panel.current_spread_spin.value() == pytest.approx(expected_w, abs=1.0)
    panel.clear_current_spread_btn.click()
    assert panel.current_spread_spin.value() == 0.0
    assert "Auto" in panel.current_spread_spin.specialValueText()


def test_growth_curve_dialog_edit_and_single_undo(qtbot, monkeypatch) -> None:
    """End-to-end interactive curve dialog: click-add, precision X/Y edit, pruning cap,
    right-click remove, OK commits as ONE undo step via set_plant_details."""
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win._confirm_discard_changes = lambda: True  # type: ignore[method-assign]
    win._on_sun_sim_datetime(datetime(2026, 4, 18, 12, 0))
    plan_day = date(2026, 4, 18)

    plum = _plum_tree(win)
    plum.setSelected(True)
    win._update_plant_database_panel()
    panel = win.plant_database_panel

    dialog = GrowthCurveDialog(
        plant_name="Plum Tree",
        species=PLUM_SPECIES,
        instance=plum.metadata["plant_instance"],
        plan_date=plan_day,
        object_type_name="TREE",
        parent=panel,
    )
    qtbot.addWidget(dialog)
    dialog.resize(620, 480)
    dialog.canvas.resize(580, 280)
    dialog.show()
    qtbot.wait(20)

    # Switch to Height channel and click inside the plot to add a new control point.
    dialog.channel_combo.setCurrentIndex(dialog.channel_combo.findData("height"))
    plot = dialog.canvas._plot_rect()
    click_pos = QPointF(plot.left() + plot.width() * 0.4, plot.bottom() - plot.height() * 0.4)
    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        click_pos,
        click_pos,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        click_pos,
        click_pos,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    dialog.canvas.mousePressEvent(press)
    dialog.canvas.mouseReleaseEvent(release)

    assert dialog.canvas.selected_point() is not None
    # Edit the newly added point to exact coordinates via the precision X/Y bar.
    dialog.point_date_edit.setDate(QDate(2026, 4, 18))
    dialog.point_size_spin.setValue(280.0)
    # Set a 300 cm height pruning cap while leaving spread uncapped.
    dialog.cap_height_spin.setValue(300.0)

    details = dialog.result_details()
    assert details["target_height_cm"] == 300.0
    assert details["target_spread_cm"] is None
    assert any(
        e["date"] == "2026-04-18" and e.get("height_cm") == 280.0
        for e in details["size_observations"]
    )

    # Commit via the panel's real dialog hook and verify ONE undo step.
    manager = win.canvas_view.command_manager
    depth_before = manager.undo_depth
    monkeypatch.setattr(GrowthCurveDialog, "exec", lambda _self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(GrowthCurveDialog, "result_details", lambda _self: details)
    panel.edit_growth_curve_btn.click()

    assert manager.undo_depth == depth_before + 1
    assert grown_height_cm(PLUM_SPECIES, plum.metadata, plan_day, "TREE") == pytest.approx(280.0)
    assert grown_height_cm(PLUM_SPECIES, plum.metadata, date(2040, 1, 1), "TREE") == pytest.approx(300.0)

    # One Ctrl+Z restores the pre-dialog state completely.
    manager.undo()
    assert "target_height_cm" not in plum.metadata.get("plant_instance", {})
    assert "size_observations" not in plum.metadata.get("plant_instance", {})
    monkeypatch.undo()

    # Right-clicking a point removes it in the dialog draft; Cancel changes nothing.
    dialog2 = GrowthCurveDialog(
        plant_name="Plum Tree",
        species=PLUM_SPECIES,
        instance={
            "planting_date": "2021-11-06",
            "current_height_cm": 170.0,
            "size_observations": [
                {"date": "2021-11-06", "height_cm": 170.0},
                {"date": "2026-04-18", "height_cm": 280.0},
            ],
        },
        plan_date=plan_day,
        object_type_name="TREE",
        parent=panel,
    )
    qtbot.addWidget(dialog2)
    dialog2.resize(620, 480)
    dialog2.canvas.resize(580, 280)
    plot2 = dialog2.canvas._plot_rect()
    start2, _end2, total2, max_y2 = dialog2.canvas._axis_bounds()
    pt_px = dialog2.canvas._to_pixel(date(2026, 4, 18), 280.0, plot2, start2, total2, max_y2)
    rclick = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        pt_px,
        pt_px,
        Qt.MouseButton.RightButton,
        Qt.MouseButton.RightButton,
        Qt.KeyboardModifier.NoModifier,
    )
    dialog2.canvas.mousePressEvent(rclick)
    remaining = dialog2.result_details()["size_observations"]
    assert len(remaining) == 1 and remaining[0]["date"] == "2021-11-06"
