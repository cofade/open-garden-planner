"""``get_view_state`` / ``set_view_state`` (#824): zoom, position, tab, overlays.

Every toggle is checked three ways: the VIEW, the menu TICK and (for a saved setting) the
SETTING agree after the operation and after a click on the menu entry. The Y axis points
north: centring on a known object makes the visible rectangle contain it, and the flipped
point is outside. A fit rectangle shows that rectangle and leaves ``zoom_factor`` equal to
the view's real transform. No call is an undo step.
"""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.config.settings import get_settings
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.core.view_state import SETTING_TOGGLES, TAB_NAMES, VIEW_TOGGLES
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.view_state import get_view_state, set_view_state


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> GardenPlannerApp:
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    win.show()
    return win


@pytest.fixture
def ctx(window: GardenPlannerApp) -> OpContext:
    return window._agent_host.op_context


def _rect(state: dict[str, Any]) -> QRectF:
    r = state["visible_rect"]
    return QRectF(r["x"], r["y"], r["width"], r["height"])


def _unchanged(ctx: OpContext, window: GardenPlannerApp) -> tuple[int, bool]:
    return ctx.command_manager.undo_depth, window._project_manager.is_dirty


def test_the_specs() -> None:
    read, write = OPERATIONS["get_view_state"], OPERATIONS["set_view_state"]
    assert (read.domain, read.effect, read.gate, read.undo) == (
        "view_state", "read", "open", "not_undoable")
    assert (write.domain, write.effect, write.gate, write.undo) == (
        "view_state", "view", "write_token", "not_undoable")


def test_get_reports_the_whole_view(ctx: OpContext) -> None:
    state = get_view_state(ctx)
    assert state["tab"] == "plan" and state["active_tool"] == "select"
    assert state["fullscreen_preview"] is False
    assert set(state["toggles"]) == set(VIEW_TOGGLES) | set(SETTING_TOGGLES)
    assert state["soil_parameter"] == "overall"
    assert state["zoom_factor"] == pytest.approx(ctx.view.zoom_factor, rel=1e-5)


# -- zoom and position ------------------------------------------------------------------


def test_the_centre_is_in_the_scene_frame_with_y_north(ctx: OpContext) -> None:
    """Centre on a known point: the visible rectangle contains it; the point mirrored
    about the plan's middle (the screen's y axis) is outside."""
    set_view_state(ctx, zoom=2.0)
    height = ctx.scene.height_cm
    target = (800.0, 300.0)
    state = set_view_state(ctx, center_x=target[0], center_y=target[1])
    rect = _rect(state)
    assert rect.contains(QPointF(*target))
    mirrored = QPointF(target[0], height - target[1])
    assert not rect.contains(mirrored)
    assert state["center"]["x"] == pytest.approx(target[0], abs=1.0)
    assert state["center"]["y"] == pytest.approx(target[1], abs=1.0)


def test_one_centre_coordinate_keeps_the_other(ctx: OpContext) -> None:
    set_view_state(ctx, zoom=2.0, center_x=600.0, center_y=400.0)
    state = set_view_state(ctx, center_y=900.0)
    assert state["center"]["x"] == pytest.approx(600.0, abs=1.0)
    assert state["center"]["y"] == pytest.approx(900.0, abs=1.0)


def test_a_zoom_keeps_the_middle_of_the_screen(ctx: OpContext) -> None:
    set_view_state(ctx, zoom=1.0, center_x=1200.0, center_y=800.0)
    before = get_view_state(ctx)["center"]
    after = set_view_state(ctx, zoom=3.0)
    assert after["zoom_factor"] == pytest.approx(3.0)
    assert after["center"]["x"] == pytest.approx(before["x"], abs=1.0)
    assert after["center"]["y"] == pytest.approx(before["y"], abs=1.0)


@pytest.mark.parametrize(
    "rect",
    [
        {"x": 100.0, "y": 200.0, "width": 300.0, "height": 200.0},
        {"x": 1500.0, "y": 100.0, "width": 40.0, "height": 900.0},
        {"x": 10.0, "y": 10.0, "width": 0.5, "height": 0.5},  # tiny: clamped at the top zoom
    ],
)
def test_fit_shows_the_rectangle_and_the_zoom_factor_is_the_real_zoom(
    ctx: OpContext, rect: dict[str, float]
) -> None:
    state = set_view_state(ctx, fit=rect)
    assert _rect(state).contains(QRectF(rect["x"], rect["y"], rect["width"], rect["height"]))
    view = ctx.view
    assert view.zoom_factor == pytest.approx(view.transform().m11(), rel=1e-9)
    assert state["zoom_factor"] == pytest.approx(view.zoom_factor, rel=1e-5)
    assert view.min_zoom <= view.zoom_factor <= view.max_zoom


def test_fit_plan_is_what_fit_to_window_does(ctx: OpContext) -> None:
    ctx.view.fit_in_view()
    expected = (ctx.view.zoom_factor, get_view_state(ctx)["visible_rect"])
    set_view_state(ctx, zoom=5.0)
    state = set_view_state(ctx, fit="plan")
    assert (ctx.view.zoom_factor, state["visible_rect"]) == expected


def test_the_zoom_entries_move_the_view_as_zoom_in_and_out_always_did(
    window: GardenPlannerApp, ctx: OpContext
) -> None:
    """Zoom In from a scrolled-off-centre view: the visible centre is what the view's own
    ``zoom_in`` leaves, not a re-centred one."""
    view = ctx.view
    for method, handler, factor in (("zoom_in", window._on_zoom_in, 1.1),
                                    ("zoom_out", window._on_zoom_out, 1 / 1.1)):
        set_view_state(ctx, zoom=1.0, center_x=1900.0, center_y=300.0)
        start = get_view_state(ctx)
        getattr(view, method)()
        expected = get_view_state(ctx)
        set_view_state(ctx, zoom=1.0, center_x=1900.0, center_y=300.0)
        assert get_view_state(ctx)["center"] == start["center"]
        handler()
        actual = get_view_state(ctx)
        assert actual["zoom_factor"] == pytest.approx(expected["zoom_factor"])
        assert actual["zoom_factor"] == pytest.approx(factor)
        assert actual["center"]["x"] == pytest.approx(expected["center"]["x"], abs=1.0)
        assert actual["center"]["y"] == pytest.approx(expected["center"]["y"], abs=1.0)


def test_the_zoom_menu_entries_run_the_operation(window: GardenPlannerApp, ctx: OpContext) -> None:
    before = ctx.view.zoom_factor
    window._on_zoom_in()
    assert ctx.view.zoom_factor == pytest.approx(before * 1.1)
    window._on_zoom_out()
    assert ctx.view.zoom_factor == pytest.approx(before)
    ctx.view.set_zoom(ctx.view.max_zoom)
    window._on_zoom_in()  # clamped, as it always was
    assert ctx.view.zoom_factor == ctx.view.max_zoom
    window._on_fit_to_window()
    assert ctx.view.zoom_factor < ctx.view.max_zoom


# -- tabs ---------------------------------------------------------------------------------


def _tab_widgets(window: GardenPlannerApp) -> dict[str, Any]:
    return {
        "plan": window._tab_widget.widget(0),
        "calendar": window.calendar_view,
        "seeds": window.seed_inventory_view,
        "tasks": window.tasks_view,
        "harvest": window.harvest_view,
    }


def test_the_names_are_pinned_to_their_sources(window: GardenPlannerApp) -> None:
    from open_garden_planner.core.view_state import MAX_ZOOM, MIN_ZOOM, SOIL_PARAMETERS
    from open_garden_planner.services.soil_service import ALL_PARAMS
    from open_garden_planner.ui.canvas.canvas_view import CanvasView

    assert SOIL_PARAMETERS == ALL_PARAMS
    assert (CanvasView.min_zoom, CanvasView.max_zoom) == (MIN_ZOOM, MAX_ZOOM)
    assert [window._tab_widget.indexOf(w) for w in _tab_widgets(window).values()] == [0, 1, 2, 3, 4]
    assert tuple(_tab_widgets(window)) == TAB_NAMES
    assert window._tab_widget.count() == len(TAB_NAMES)


@pytest.mark.parametrize("name", TAB_NAMES)
def test_every_tab(window: GardenPlannerApp, ctx: OpContext, name: str) -> None:
    result = set_view_state(ctx, tab=name)
    assert result["tab"] == name
    assert window._tab_widget.currentWidget() is _tab_widgets(window)[name]
    assert "tab" in result["changed"]
    assert get_view_state(ctx)["tab"] == name
    set_view_state(ctx, tab="plan")


@pytest.mark.parametrize(("shortcut", "name"), [("Ctrl+1", "plan"), ("Ctrl+2", "calendar"),
                                                ("Ctrl+3", "seeds")])
def test_the_tab_shortcuts_run_the_operation(
    window: GardenPlannerApp, ctx: OpContext, shortcut: str, name: str
) -> None:
    from PyQt6.QtGui import QKeySequence

    action = next(a for a in window.actions() if a.shortcut() == QKeySequence(shortcut))
    set_view_state(ctx, tab="harvest")
    action.trigger()
    assert get_view_state(ctx)["tab"] == name


# -- the toggles that are not settings ----------------------------------------------------

#: name -> (menu action attribute, live reading)
READS = {
    "grid": ("grid_action", lambda w: w.canvas_view.grid_visible),
    "snap_to_grid": ("snap_action", lambda w: w.canvas_view.snap_enabled),
    "construction": ("_construction_action", lambda w: w.canvas_scene.construction_visible),
    "guides": ("_guides_action", lambda w: w.canvas_view.guides_visible),
    "companion_warnings": ("_companion_warnings_action",
                           lambda w: w._companion_warnings_enabled),
    "soil_overlay": ("_soil_overlay_action", lambda w: w.canvas_view.soil_overlay_visible),
    "minimap": ("_minimap_action", lambda w: w._minimap.is_enabled()),
    "previous_season": ("_compare_overlay_action", lambda w: w.canvas_scene.compare_overlay_visible),
}


def _agree(window: GardenPlannerApp, name: str, expected: bool) -> None:
    action, live = READS[name]
    assert live(window) is expected, f"{name}: the view"
    assert getattr(window, action).isChecked() is expected, f"{name}: the menu tick"
    assert get_view_state(window._agent_host.op_context)["toggles"][name] is expected, (
        f"{name}: get_view_state")


@pytest.mark.parametrize("name", VIEW_TOGGLES)
def test_a_toggle_agrees_after_the_tool_and_after_the_menu_click(
    window: GardenPlannerApp, ctx: OpContext, name: str
) -> None:
    window._compare_overlay_action.setEnabled(True)  # comparison data is loaded
    action = getattr(window, READS[name][0])
    start = action.isChecked()
    _agree(window, name, start)
    depth = _unchanged(ctx, window)
    result = set_view_state(ctx, **{name: not start})
    _agree(window, name, not start)
    assert result["changed"] == [name]
    action.trigger()
    _agree(window, name, start)
    action.trigger()
    _agree(window, name, not start)
    set_view_state(ctx, **{name: start})
    _agree(window, name, start)
    assert _unchanged(ctx, window) == depth


def test_the_soil_overlay_shows_its_toolbar_and_the_parameter_follows(
    window: GardenPlannerApp, ctx: OpContext
) -> None:
    set_view_state(ctx, soil_overlay=True, soil_parameter="n")
    assert not window.soil_overlay_toolbar.isHidden()
    assert ctx.view.soil_overlay_param == "n"
    assert window._soil_param_combo.currentData() == "n"
    # the combo, as the user picks it, runs the same operation
    window._soil_param_combo.setCurrentIndex(window._soil_param_combo.findData("ph"))
    assert ctx.view.soil_overlay_param == "ph"
    assert get_view_state(ctx)["soil_parameter"] == "ph"
    set_view_state(ctx, soil_overlay=False)
    assert window.soil_overlay_toolbar.isHidden()


def test_previous_season_is_refused_until_data_is_loaded(
    window: GardenPlannerApp, ctx: OpContext
) -> None:
    assert not window._compare_overlay_action.isEnabled()
    with pytest.raises(OperationRefused) as caught:
        set_view_state(ctx, previous_season=True)
    assert caught.value.code == "no_previous_season"
    assert get_view_state(ctx)["previous_season_available"] is False
    window._compare_overlay_action.setEnabled(True)
    assert set_view_state(ctx, previous_season=True)["toggles"]["previous_season"] is True


# -- the fullscreen preview ---------------------------------------------------------------


def test_the_preview_holds_the_toggles_it_forces_off(window: GardenPlannerApp, ctx: OpContext) -> None:
    set_view_state(ctx, grid=True)
    entered = set_view_state(ctx, fullscreen_preview=True)
    assert entered["fullscreen_preview"] is True and window._preview_action.isChecked()
    assert not window.canvas_view.grid_visible  # forced off by the preview
    assert entered["toggles"]["grid"] is True  # reported as it will be
    # a change during the preview updates what the preview will restore
    set_view_state(ctx, grid=False)
    left = set_view_state(ctx, fullscreen_preview=False)
    assert left["fullscreen_preview"] is False and not window._preview_action.isChecked()
    assert window.canvas_view.grid_visible is False and not window.grid_action.isChecked()
    set_view_state(ctx, grid=True)
    set_view_state(ctx, fullscreen_preview=True)
    set_view_state(ctx, fullscreen_preview=False)
    assert window.canvas_view.grid_visible and window.grid_action.isChecked()


def test_an_unchanged_preview_is_not_reported_as_changed(
    window: GardenPlannerApp, ctx: OpContext
) -> None:
    """#1181: ``fullscreen_preview=false`` while it is already false changed nothing."""
    already_off = set_view_state(ctx, fullscreen_preview=False)
    assert "fullscreen_preview" not in already_off["changed"]
    entered = set_view_state(ctx, fullscreen_preview=True)
    assert "fullscreen_preview" in entered["changed"]
    entered_again = set_view_state(ctx, fullscreen_preview=True)
    assert "fullscreen_preview" not in entered_again["changed"]
    left = set_view_state(ctx, fullscreen_preview=False)
    assert "fullscreen_preview" in left["changed"]


@pytest.mark.parametrize("move", [{"zoom": 2.0}, {"zoom": 1.0, "center_x": 1000.0, "center_y": 1000.0},
                                  {"fit": {"x": 0.0, "y": 0.0, "width": 200.0, "height": 100.0}}])
def test_a_view_set_right_after_entering_the_preview_wins_over_its_fit(
    window: GardenPlannerApp, ctx: OpContext, qtbot: Any, move: dict[str, Any]
) -> None:
    """Entering the preview fits the plan 50 ms later; a zoom, a centre or a fit asked for
    meanwhile is the owner's or the agent's newer wish and is kept (#824 review)."""
    qtbot.wait(150)   # the window's own start-up fit (100 ms) is over first
    set_view_state(ctx, fullscreen_preview=True)
    asked = set_view_state(ctx, **move)
    qtbot.wait(150)   # well past the preview's fit
    now = get_view_state(ctx)
    assert now["zoom_factor"] == asked["zoom_factor"]
    pixel = 1.0 / now["zoom_factor"]   # a full-screen resize may round the scroll by a pixel
    assert now["center"]["x"] == pytest.approx(asked["center"]["x"], abs=2 * pixel)
    assert now["center"]["y"] == pytest.approx(asked["center"]["y"], abs=2 * pixel)
    set_view_state(ctx, fullscreen_preview=False)


@pytest.mark.parametrize(
    ("key", "live", "action"),
    [
        ("show_scale_bar", lambda w: w.canvas_view.scale_bar_visible, "_scale_bar_action"),
        ("show_labels", lambda w: w.canvas_scene.labels_enabled, "_labels_action"),
        ("show_constraints", lambda w: w.canvas_scene.constraints_visible, "_constraints_action"),
    ],
)
def test_a_setting_changed_in_the_preview_shows_when_it_ends(
    window: GardenPlannerApp, ctx: OpContext, key: str, live: Any, action: str
) -> None:
    from open_garden_planner.ui.operations.settings import set_app_setting

    set_view_state(ctx, fullscreen_preview=True)
    assert not live(window)  # forced off by the preview
    assert get_view_state(ctx)["toggles"][key] is True  # what it will be
    set_app_setting(ctx, key=key, value=False)
    assert not live(window)
    assert get_view_state(ctx)["toggles"][key] is False
    set_view_state(ctx, fullscreen_preview=False)
    assert not live(window) and not getattr(window, action).isChecked()
    assert getattr(get_settings(), key) is False
    set_app_setting(ctx, key=key, value=True)
    assert live(window) and getattr(window, action).isChecked()


def test_the_f11_menu_entry_and_key_run_the_operation(window: GardenPlannerApp, ctx: OpContext) -> None:
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QKeyEvent

    window._preview_action.trigger()
    assert get_view_state(ctx)["fullscreen_preview"] is True
    window._preview_action.trigger()
    assert get_view_state(ctx)["fullscreen_preview"] is False
    window.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F11,
                                   Qt.KeyboardModifier.NoModifier))
    assert get_view_state(ctx)["fullscreen_preview"] is True and window._preview_action.isChecked()
    window.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F11,
                                   Qt.KeyboardModifier.NoModifier))
    assert get_view_state(ctx)["fullscreen_preview"] is False
    assert not window._preview_action.isChecked()


# -- refusals ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "code"),
    [
        ({}, "nothing_to_change"),
        ({"zoom": 0.0}, "out_of_range"),
        ({"zoom": 51}, "out_of_range"),
        ({"zoom": float("nan")}, "out_of_range"),
        ({"zoom": True}, "wrong_type"),
        ({"zoom": "2"}, "wrong_type"),
        ({"center_x": float("inf")}, "out_of_range"),
        ({"tab": "kitchen"}, "unknown_tab"),
        ({"tab": 3}, "unknown_tab"),
        ({"soil_parameter": "iron"}, "unknown_soil_parameter"),
        ({"grid": "yes"}, "wrong_type"),
        ({"fit": "everything"}, "invalid_fit"),
        ({"fit": {"x": 0, "y": 0, "width": 0, "height": 5}}, "invalid_fit"),
        ({"fit": {"x": 0, "y": 0, "width": -1, "height": 5}}, "invalid_fit"),
        ({"fit": {"x": 0, "y": 0, "width": 5}}, "invalid_fit"),
        ({"fit": {"x": 0, "y": 0, "width": 5, "height": 5, "extra": 1}}, "invalid_fit"),
        ({"fit": {"x": "a", "y": 0, "width": 5, "height": 5}}, "wrong_type"),
        ({"fit": "plan", "zoom": 2.0}, "fit_conflict"),
        ({"fit": "plan", "center_x": 10.0}, "fit_conflict"),
        ({"fullscreen_preview": True, "zoom": 2.0}, "preview_fit"),
        ({"previous_season": True}, "no_previous_season"),
        # one bad value among good ones: nothing at all is applied
        ({"grid": True, "tab": "nope"}, "unknown_tab"),
        ({"grid": True, "zoom": 99.0}, "out_of_range"),
    ],
)
def test_a_refusal_changes_nothing(
    window: GardenPlannerApp, ctx: OpContext, args: dict[str, Any], code: str
) -> None:
    before = get_view_state(ctx)
    depth = _unchanged(ctx, window)
    with pytest.raises(OperationRefused) as caught:
        set_view_state(ctx, **args)
    assert caught.value.code == code
    assert get_view_state(ctx) == before
    assert _unchanged(ctx, window) == depth
