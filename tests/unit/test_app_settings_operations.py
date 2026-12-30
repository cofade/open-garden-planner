"""``get_app_settings`` / ``set_app_setting`` (#824): the table, the take-effect triple and
the never-exposed rule, on a real window.

For every View-menu toggle that is a saved setting, the VIEW, the MENU TICK and the SAVED
SETTING agree after the operation and after a click on the menu entry. The never-exposed
test plants a recognisable fake in every Group B setting and proves it appears in no result
and no error text. The operations push no undo step.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.config.settings import AppSettings, get_settings
from open_garden_planner.core.app_settings import ADJUSTABLE, NEVER_EXPOSED, SettingSpec
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.settings import get_app_settings, set_app_setting

FAKES = {
    "assistant_provider": "FAKE-PROVIDER",
    "assistant_model": "FAKE-MODEL",
    "assistant_base_url": "https://fake-endpoint.test",
    "assistant_onboarded": True,
    "agent_api_enabled": False,
    "agent_api_port": 4711,
    "agent_api_writes_enabled": True,
    "agent_api_token": "FAKE-TOKEN-7f3a9c",
    "google_maps_api_key": "FAKE-GOOGLE-KEY-91d",
    "trefle_api_token": "FAKE-TREFLE-55b",
    "perenual_api_key": "FAKE-PERENUAL-3e8",
    "permapeople_key_id": "FAKE-PEOPLE-ID-12c",
    "permapeople_key_secret": "FAKE-PEOPLE-SECRET-77d",
    "geocoding_enabled": True,  # off by default, so True is a value a leak could show
}
KEYS = {
    "assistant_provider": AppSettings.KEY_ASSISTANT_PROVIDER,
    "assistant_model": AppSettings.KEY_ASSISTANT_MODEL,
    "assistant_base_url": AppSettings.KEY_ASSISTANT_BASE_URL,
    "assistant_onboarded": AppSettings.KEY_ASSISTANT_ONBOARDED,
    "agent_api_enabled": AppSettings.KEY_AGENT_API_ENABLED,
    "agent_api_port": AppSettings.KEY_AGENT_API_PORT,
    "agent_api_writes_enabled": AppSettings.KEY_AGENT_API_WRITES_ENABLED,
    "agent_api_token": AppSettings.KEY_AGENT_API_TOKEN,
    "google_maps_api_key": AppSettings.KEY_GOOGLE_MAPS_API_KEY,
    "trefle_api_token": AppSettings.KEY_TREFLE_API_TOKEN,
    "perenual_api_key": AppSettings.KEY_PERENUAL_API_KEY,
    "permapeople_key_id": AppSettings.KEY_PERMAPEOPLE_KEY_ID,
    "permapeople_key_secret": AppSettings.KEY_PERMAPEOPLE_KEY_SECRET,
    "geocoding_enabled": AppSettings.KEY_GEOCODING_ENABLED,
}


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> GardenPlannerApp:
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    monkeypatch.setattr(QMessageBox, "information", lambda *_a, **_k: None)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    return win


@pytest.fixture
def ctx(window: GardenPlannerApp) -> OpContext:
    return window._agent_host.op_context


def test_the_specs() -> None:
    read, write = OPERATIONS["get_app_settings"], OPERATIONS["set_app_setting"]
    assert (read.domain, read.effect, read.gate, read.undo) == (
        "settings", "read", "open", "not_undoable")
    assert (write.domain, write.effect, write.gate, write.undo) == (
        "settings", "app_data", "write_token", "not_undoable")
    assert write.params == ("key", "value")


def test_get_lists_exactly_group_a(ctx: OpContext) -> None:
    rows = get_app_settings(ctx)["settings"]
    assert [row["key"] for row in rows] == [spec.key for spec in ADJUSTABLE]
    by_key = {row["key"]: row for row in rows}
    assert by_key["theme_mode"]["choices"] == ["light", "dark", "system"]
    assert by_key["autosave_interval_minutes"]["minimum"] == 1
    assert by_key["language"]["restart_required"] is True
    assert set(by_key) & NEVER_EXPOSED == set()
    json.dumps(rows)  # plain JSON: an enum value would not serialise


def _other(spec: SettingSpec, current: Any) -> Any:
    if spec.kind == "bool":
        return not current
    if spec.kind == "int" and spec.values is not None:
        return next(value for value in spec.values if value != current)
    if spec.kind == "int":
        return 7 if current != 7 else 8
    if spec.kind == "float":
        return 1.5 if current != 1.5 else 2.5
    if spec.kind == "choice":
        return next(choice for choice in spec.choices or () if choice != current)
    return "v9.9.9"


def test_every_setting_round_trips_and_pushes_no_undo_step(
    window: GardenPlannerApp, ctx: OpContext
) -> None:
    depth = ctx.command_manager.undo_depth
    for spec in ADJUSTABLE:
        current = next(r["value"] for r in get_app_settings(ctx)["settings"] if r["key"] == spec.key)
        new = _other(spec, current)
        result = set_app_setting(ctx, key=spec.key, value=new)
        assert result["key"] == spec.key
        assert result["value"] == new and result["previous_value"] == current
        assert result["restart_required"] is spec.restart_required
        stored = next(r["value"] for r in get_app_settings(ctx)["settings"] if r["key"] == spec.key)
        assert stored == new, spec.key
        with pytest.raises(OperationRefused) as repeat:
            set_app_setting(ctx, key=spec.key, value=new)
        assert repeat.value.code == "unchanged", spec.key
    assert ctx.command_manager.undo_depth == depth
    assert not window._project_manager.is_dirty


def test_the_language_says_a_restart_is_needed(ctx: OpContext) -> None:
    result = set_app_setting(ctx, key="language", value="de")
    assert result["restart_required"] is True
    assert "restarted" in result["note"]
    assert get_settings().language == "de"


def test_the_theme_takes_effect_and_ticks_the_menu(window: GardenPlannerApp, ctx: OpContext) -> None:
    set_app_setting(ctx, key="theme_mode", value="dark")
    assert window._dark_theme_action.isChecked()
    assert not window._light_theme_action.isChecked() and not window._system_theme_action.isChecked()
    set_app_setting(ctx, key="theme_mode", value="light")
    assert window._light_theme_action.isChecked() and not window._dark_theme_action.isChecked()


def test_autosave_starts_and_stops_the_timer_and_ticks_the_menu(
    window: GardenPlannerApp, ctx: OpContext
) -> None:
    set_app_setting(ctx, key="autosave_enabled", value=False)
    assert not window._autosave_action.isChecked()
    set_app_setting(ctx, key="autosave_enabled", value=True)
    assert window._autosave_action.isChecked()
    set_app_setting(ctx, key="autosave_interval_minutes", value=10)
    ticked = [a.data() for a in window._autosave_interval_actions if a.isChecked()]
    assert ticked == [10]
    # an interval the menu offers no entry for is refused (#824 review): the menu always
    # has a tick for the stored value
    with pytest.raises(OperationRefused) as caught:
        set_app_setting(ctx, key="autosave_interval_minutes", value=3)
    assert caught.value.code == "not_allowed"
    assert "1, 2, 5, 10, 15, 30" in str(caught.value)
    assert get_settings().autosave_interval_minutes == 10
    assert [a.data() for a in window._autosave_interval_actions if a.isChecked()] == [10]
    row = next(r for r in get_app_settings(ctx)["settings"]
               if r["key"] == "autosave_interval_minutes")
    assert row["values"] == [a.data() for a in window._autosave_interval_actions]


# -- the view, the tick and the saved setting agree --------------------------------------

#: setting -> (menu action attribute, live reading of the view)
TOGGLES: dict[str, tuple[str, Callable[[GardenPlannerApp], bool]]] = {
    "show_scale_bar": ("_scale_bar_action", lambda w: w.canvas_view.scale_bar_visible),
    "show_labels": ("_labels_action", lambda w: w.canvas_scene.labels_enabled),
    "show_constraints": ("_constraints_action", lambda w: w.canvas_scene.constraints_visible),
    "show_spacing_circles": ("_spacing_circles_action",
                             lambda w: w.canvas_scene.spacing_circles_visible),
    "object_snap_enabled": ("_object_snap_action", lambda w: w.canvas_view.object_snap_enabled),
    "midpoint_snap_enabled": ("_midpoint_snap_action",
                              lambda w: w.canvas_view._midpoint_snap_enabled),
    "intersection_snap_enabled": ("_intersection_snap_action",
                                  lambda w: w.canvas_view._intersection_snap_enabled),
    "nearest_snap_enabled": ("_nearest_snap_action", lambda w: w.canvas_view._nearest_snap_enabled),
    "perpendicular_snap_enabled": ("_perpendicular_snap_action",
                                   lambda w: w.canvas_view._perpendicular_snap_enabled),
    "tangent_snap_enabled": ("_tangent_snap_action", lambda w: w.canvas_view._tangent_snap_enabled),
    "dynamic_input_enabled": ("_dynamic_input_action",
                              lambda w: w.canvas_view.dynamic_input_enabled),
}


def _agree(window: GardenPlannerApp, key: str, expected: bool) -> None:
    action, live = TOGGLES[key]
    assert live(window) is expected, f"{key}: the view"
    assert getattr(window, action).isChecked() is expected, f"{key}: the menu tick"
    assert getattr(get_settings(), key) is expected, f"{key}: the saved setting"


@pytest.mark.parametrize("key", sorted(TOGGLES))
def test_a_toggle_agrees_after_the_tool_and_after_the_menu_click(
    window: GardenPlannerApp, ctx: OpContext, key: str
) -> None:
    action = getattr(window, TOGGLES[key][0])
    _agree(window, key, action.isChecked())
    start = action.isChecked()
    # the operation, as the tool calls it
    set_app_setting(ctx, key=key, value=not start)
    _agree(window, key, not start)
    # a click on the menu entry: the tick flips, the handler runs the same operation
    action.trigger()
    _agree(window, key, start)
    action.trigger()
    _agree(window, key, not start)
    # the tool back, after the click
    set_app_setting(ctx, key=key, value=start)
    _agree(window, key, start)


def test_the_ticked_theme_entry_still_reapplies_the_theme(
    window: GardenPlannerApp, ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Re-clicking the theme in use re-applies it (System re-reads the OS scheme) and says
    so, as the entry always did."""
    import open_garden_planner.ui.theme as theme

    set_app_setting(ctx, key="theme_mode", value="dark")
    set_app_setting(ctx, key="theme_mode", value="system")
    applied: list[object] = []
    monkeypatch.setattr(theme, "apply_theme", lambda _app, mode: applied.append(mode))
    window._system_theme_action.trigger()
    assert len(applied) == 1 and window._system_theme_action.isChecked()
    assert "Theme changed" in window.statusBar().currentMessage()


def test_a_menu_click_that_changes_nothing_keeps_the_tick_true(
    window: GardenPlannerApp, ctx: OpContext
) -> None:
    """The theme entry that is already ticked: clicking it unticks it, the operation is
    refused as unchanged, and the entry is ticked again (the menu never lies)."""
    set_app_setting(ctx, key="theme_mode", value="dark")
    window._dark_theme_action.trigger()
    assert window._dark_theme_action.isChecked()
    assert get_settings().theme_mode.value == "dark"


def test_the_language_menu_runs_the_operation_and_asks_for_a_restart(
    window: GardenPlannerApp, ctx: OpContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "information", lambda *_a, **_k: shown.append("restart"))
    window._language_actions["de"].trigger()
    assert get_settings().language == "de"
    assert window._language_actions["de"].isChecked() and not window._language_actions["en"].isChecked()
    assert shown == ["restart"]
    window._language_actions["de"].trigger()  # already German: no second message
    assert shown == ["restart"] and window._language_actions["de"].isChecked()


@pytest.mark.parametrize(
    ("key", "value", "code"),
    [
        ("show_labels", "yes", "wrong_type"),
        ("autosave_interval_minutes", 99, "out_of_range"),
        ("theme_mode", "pink", "not_allowed"),
        ("language", "tlh", "not_allowed"),
        ("show_labels", True, "unchanged"),
    ],
)
def test_a_refusal_changes_nothing(ctx: OpContext, key: str, value: object, code: str) -> None:
    before = json.dumps(get_app_settings(ctx), sort_keys=True)
    depth = ctx.command_manager.undo_depth
    with pytest.raises(OperationRefused) as caught:
        set_app_setting(ctx, key=key, value=value)
    assert caught.value.code == code
    assert json.dumps(get_app_settings(ctx), sort_keys=True) == before
    assert ctx.command_manager.undo_depth == depth


# -- the never-exposed rule --------------------------------------------------------------


def test_group_b_values_appear_in_no_result_and_no_error(ctx: OpContext) -> None:
    store = get_settings()._settings
    for name, fake in FAKES.items():
        store.setValue(KEYS[name], fake)
    seen: list[str] = [json.dumps(get_app_settings(ctx))]
    for name in sorted(NEVER_EXPOSED):
        for value in (FAKES[name], "x", True, 1):
            with pytest.raises(OperationRefused) as caught:
                set_app_setting(ctx, key=name, value=value)
            assert caught.value.code == "not_adjustable"
            seen.append(str(caught.value))
    # a Group A write is another place a leak could hide
    seen.append(json.dumps(set_app_setting(ctx, key="show_labels", value=False)))
    blob = "\n".join(seen)
    for name, fake in FAKES.items():
        assert str(fake) not in blob, f"{name} leaked"
    # and nothing was changed
    for name, fake in FAKES.items():
        assert str(store.value(KEYS[name])).lower() == str(fake).lower(), name


def test_a_group_b_refusal_reads_like_an_unknown_key(ctx: OpContext) -> None:
    def refusal(key: str) -> str:
        with pytest.raises(OperationRefused) as caught:
            set_app_setting(ctx, key=key, value=True)
        return str(caught.value).replace(key, "KEY")

    assert refusal("agent_api_token") == refusal("no_such_setting")
    assert refusal("agent_api_writes_enabled") == refusal("recent_files")


def test_reading_the_settings_never_creates_a_token(ctx: OpContext) -> None:
    store = get_settings()._settings
    assert not store.contains(AppSettings.KEY_AGENT_API_TOKEN)
    get_app_settings(ctx)
    with pytest.raises(OperationRefused):
        set_app_setting(ctx, key="agent_api_token", value="x")
    assert not store.contains(AppSettings.KEY_AGENT_API_TOKEN)


def test_the_two_frost_thresholds_are_stored_as_given(
    window: GardenPlannerApp, ctx: OpContext
) -> None:
    """Each threshold is its own setting and is stored as given, a red one warmer than the
    orange one included - as the Preferences dialog stores them (coordinator decision on
    #824: no order rule that the GUI does not have)."""
    set_app_setting(ctx, key="frost_warning_orange_c", value=1.5)
    set_app_setting(ctx, key="frost_warning_red_c", value=4.0)
    assert (get_settings().frost_warning_orange_c, get_settings().frost_warning_red_c) == (1.5, 4.0)


# ── measurement units (#826 group A) ────────────────────────────────────────────────


def test_a_unit_preset_sets_every_quantity_and_the_displays_follow(
    window: GardenPlannerApp, ctx: OpContext
) -> None:
    from open_garden_planner.core.unit_preference import Quantity, get_unit_preference

    heard: list[Any] = []
    get_unit_preference().profile_changed.connect(heard.append)
    result = set_app_setting(ctx, key="unit_preset", value="canada_mixed")
    assert (result["value"], result["previous_value"]) == ("canada_mixed", "metric")
    rows = {row["key"]: row["value"] for row in get_app_settings(ctx)["settings"]}
    assert (rows["unit_length"], rows["unit_area"], rows["unit_temperature"]) == (
        "imperial", "imperial", "metric")
    profile = get_unit_preference().profile
    assert profile == get_settings().unit_profile, "the live profile is the stored one"
    assert profile.system_for(Quantity.LENGTH).value == "imperial"
    assert heard and heard[-1] == profile, "profile_changed told every open display"


def test_one_quantity_makes_the_preset_custom_and_custom_is_not_a_choice(
    ctx: OpContext,
) -> None:
    set_app_setting(ctx, key="unit_mass", value="imperial")
    rows = {row["key"]: row["value"] for row in get_app_settings(ctx)["settings"]}
    assert rows["unit_preset"] == "custom" and rows["unit_mass"] == "imperial"
    assert rows["unit_length"] == "metric"
    with pytest.raises(OperationRefused) as caught:
        set_app_setting(ctx, key="unit_preset", value="custom")
    assert caught.value.code == "not_allowed"
    with pytest.raises(OperationRefused) as caught:
        set_app_setting(ctx, key="unit_volume", value="cups")
    assert caught.value.code == "not_allowed"


def test_the_preferences_dialog_saves_every_unit_choice_through_set_app_setting(
    window: GardenPlannerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_garden_planner.core.unit_preference import UnitPreset, get_unit_preference
    from open_garden_planner.core.units import UnitSystem
    from open_garden_planner.ui.dialogs.preferences_dialog import PreferencesDialog
    from open_garden_planner.ui.operations import settings as settings_ops

    calls: list[tuple[str, Any]] = []
    real = settings_ops.set_app_setting

    def spy(context: OpContext, *, key: str, value: Any) -> dict[str, Any]:
        # Save stores its other settings through the operation too (#826 group B1).
        if key.startswith("unit_"):
            calls.append((key, value))
        return real(context, key=key, value=value)

    monkeypatch.setattr(settings_ops, "set_app_setting", spy)
    heard: list[Any] = []
    get_unit_preference().profile_changed.connect(heard.append)

    # A preset: the operation an agent's set_app_setting runs.
    dialog = PreferencesDialog(window, operation_context=window._agent_host.op_context)
    dialog._unit_preset_combo.setCurrentIndex(
        dialog._unit_preset_combo.findData(UnitPreset.IMPERIAL.value))
    dialog._save_and_accept()
    assert calls == [("unit_preset", "imperial")]
    dialog.deleteLater()

    # A mix: each changed quantity through set_app_setting too (the GUI has no unit write
    # of its own; each call applies the profile, the extra applies are accepted).
    calls.clear()
    heard.clear()
    dialog = PreferencesDialog(window, operation_context=window._agent_host.op_context)
    dialog._unit_temperature_combo.setCurrentIndex(
        dialog._unit_temperature_combo.findData(UnitSystem.METRIC.value))
    dialog._unit_mass_combo.setCurrentIndex(
        dialog._unit_mass_combo.findData(UnitSystem.METRIC.value))
    dialog._save_and_accept()
    assert calls == [("unit_temperature", "metric"), ("unit_mass", "metric")]
    assert len(heard) == 2, "one apply per set_app_setting call"
    assert get_settings().unit_profile.length == UnitSystem.IMPERIAL
    assert get_settings().unit_temperature == "metric" and get_settings().unit_mass == "metric"
    assert get_settings().unit_preset == "custom"
    dialog.deleteLater()
