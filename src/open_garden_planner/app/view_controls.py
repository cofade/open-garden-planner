"""The window's view controls, in ONE place: toggles, tabs, menu ticks (#824, ADR-084).

A View-menu entry is three things at once: the canvas's own state, the entry's tick and,
for some, a saved setting. The menu used to do each in its own handler; ``triggered`` (not
``toggled``) is what the entries emit, so ``setChecked`` runs no handler and a caller that
changes only the view leaves the tick, or the saved setting, wrong. The operations
``set_app_setting`` and ``set_view_state`` (``ui/operations/``) reach the window through
this class only, and the View menu's handlers call those operations, so the view, the tick
and the setting are always changed together.

**Fullscreen preview.** Entering the preview forces the grid, scale bar, labels and
constraints off and remembers what they were (``_pre_preview_state``); leaving restores them
and their ticks. While it is on, a change to one of those four updates the REMEMBERED value,
never the screen, so leaving the preview shows what was asked for and nothing is lost.

The class holds only the window; every widget is read when it is used (the window builds its
menus before it builds the canvas).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from open_garden_planner.core.view_state import (
    SETTING_TOGGLES,
    SOIL_PARAMETERS,
    TAB_NAMES,
    VIEW_TOGGLES,
)

if TYPE_CHECKING:
    from PyQt6.QtGui import QAction

logger = logging.getLogger(__name__)

#: Toggles the preview forces off, and the key under which it remembers each.
_PREVIEW_HELD = {
    "grid": "grid_visible",
    "show_scale_bar": "scale_bar_visible",
    "show_labels": "labels_visible",
    "show_constraints": "constraints_visible",
}

#: Setting key -> the View-menu action's attribute that shows it.
_SETTING_ACTIONS = {
    "show_scale_bar": "_scale_bar_action",
    "show_labels": "_labels_action",
    "show_constraints": "_constraints_action",
    "show_spacing_circles": "_spacing_circles_action",
    "object_snap_enabled": "_object_snap_action",
    "midpoint_snap_enabled": "_midpoint_snap_action",
    "intersection_snap_enabled": "_intersection_snap_action",
    "nearest_snap_enabled": "_nearest_snap_action",
    "perpendicular_snap_enabled": "_perpendicular_snap_action",
    "tangent_snap_enabled": "_tangent_snap_action",
    "dynamic_input_enabled": "_dynamic_input_action",
}

#: Non-setting toggle -> the action's attribute.
_TOGGLE_ACTIONS = {
    "grid": "grid_action",
    "snap_to_grid": "snap_action",
    "construction": "_construction_action",
    "guides": "_guides_action",
    "companion_warnings": "_companion_warnings_action",
    "soil_overlay": "_soil_overlay_action",
    "minimap": "_minimap_action",
    "previous_season": "_compare_overlay_action",
}


class ViewControls:
    """Read and change the window's view state; keep every tick in line with it."""

    def __init__(self, window: Any) -> None:
        self._w = window

    # -- small readers ----------------------------------------------------------
    @property
    def _view(self) -> Any:
        return self._w.canvas_view

    @property
    def _scene(self) -> Any:
        return self._w.canvas_scene

    @property
    def preview_active(self) -> bool:
        return bool(getattr(self._w, "_preview_mode", False))

    def _held(self, name: str) -> bool:
        """True when ``name`` is one the preview holds and the preview is on."""
        return (
            name in _PREVIEW_HELD
            and self.preview_active
            and isinstance(self._w._pre_preview_state, dict)
        )

    @staticmethod
    def _settings() -> Any:
        from open_garden_planner.config.settings import get_settings

        return get_settings()

    def _tick(self, attribute: str, value: bool) -> None:
        action: QAction | None = getattr(self._w, attribute, None)
        if action is not None and action.isChecked() != value:
            action.setChecked(value)

    # -- tabs -------------------------------------------------------------------
    def current_tab(self) -> str:
        index = int(self._w._tab_widget.currentIndex())
        return TAB_NAMES[index] if 0 <= index < len(TAB_NAMES) else str(index)

    def show_tab(self, name: str) -> None:
        self._w._tab_widget.setCurrentIndex(TAB_NAMES.index(name))

    # -- the toggles that are not settings ---------------------------------------
    def toggle_state(self, name: str) -> bool:
        """The state of a ``VIEW_TOGGLES`` name, or of a ``SETTING_TOGGLES`` setting."""
        if self._held(name):
            return bool(self._w._pre_preview_state[_PREVIEW_HELD[name]])
        view, scene, window = self._view, self._scene, self._w
        if name == "grid":
            return bool(view.grid_visible)
        if name == "snap_to_grid":
            return bool(view.snap_enabled)
        if name == "construction":
            return bool(scene.construction_visible)
        if name == "guides":
            return bool(view.guides_visible)
        if name == "companion_warnings":
            return bool(window._companion_warnings_enabled)
        if name == "soil_overlay":
            return bool(view.soil_overlay_visible)
        if name == "minimap":
            return bool(window._minimap.is_enabled())
        if name == "previous_season":
            return bool(scene.compare_overlay_visible)
        if name in SETTING_TOGGLES:
            return bool(getattr(self._settings(), name))
        raise KeyError(name)

    def previous_season_available(self) -> bool:
        """Whether comparison data is loaded (the menu entry is enabled)."""
        action = getattr(self._w, "_compare_overlay_action", None)
        return bool(action is not None and action.isEnabled())

    def set_toggle(self, name: str, value: bool) -> None:
        """Change the state of a ``VIEW_TOGGLES`` name and its tick."""
        if name not in VIEW_TOGGLES:
            raise KeyError(name)
        view, scene, window = self._view, self._scene, self._w
        if self._held(name):
            window._pre_preview_state[_PREVIEW_HELD[name]] = value
            return
        if name == "grid":
            view.set_grid_visible(value)
        elif name == "snap_to_grid":
            view.set_snap_enabled(value)
        elif name == "construction":
            scene.set_construction_visible(value)
        elif name == "guides":
            view.set_guides_visible(value)
        elif name == "companion_warnings":
            window._companion_warnings_enabled = value
            if value:
                window._update_companion_highlights()
            else:
                window._clear_companion_highlights()
        elif name == "soil_overlay":
            view.set_soil_overlay_visible(value)
            if self.preview_active and isinstance(window._pre_preview_state, dict):
                window._pre_preview_state["soil_overlay_toolbar_visible"] = value
            else:
                window.soil_overlay_toolbar.setVisible(value)
        elif name == "minimap":
            window._minimap.set_visible(value)
        elif name == "previous_season":
            scene.set_compare_overlay_visible(value)
        self._tick(_TOGGLE_ACTIONS[name], value)

    # -- the fullscreen preview ---------------------------------------------------
    def cancel_preview_fit(self) -> None:
        """Stop the fit the preview makes 50 ms after it starts, when a zoom, a centre or a
        fit is asked for meanwhile: the later request wins (#824 review)."""
        timer = getattr(self._w, "_preview_fit_timer", None)
        if timer is not None:
            timer.stop()

    def set_preview(self, active: bool) -> None:
        if active:
            self._w._enter_preview_mode()
        else:
            self._w._exit_preview_mode()
        self._tick("_preview_action", self.preview_active)

    # -- the soil overlay's parameter ---------------------------------------------
    def soil_parameter(self) -> str:
        return str(self._view.soil_overlay_param)

    def set_soil_parameter(self, parameter: str) -> None:
        if parameter not in SOIL_PARAMETERS:
            raise KeyError(parameter)
        self._view.set_soil_overlay_param(parameter)
        combo = getattr(self._w, "_soil_param_combo", None)
        if combo is not None:
            index = combo.findData(parameter)
            if index >= 0 and combo.currentIndex() != index:
                # The combo's own change handler runs this same operation: do not echo.
                blocked = combo.blockSignals(True)
                try:
                    combo.setCurrentIndex(index)
                finally:
                    combo.blockSignals(blocked)

    # -- a saved setting taking effect ---------------------------------------------
    def apply_setting(self, key: str) -> None:
        """Make the app show the stored value of the setting ``key`` (after a write).

        The same effect the menu or the Preferences dialog had: the canvas, the theme,
        the auto-save timer, the 3D look. Every tick is then brought in line.
        """
        from open_garden_planner.config.settings import get_settings

        value = getattr(get_settings(), key)
        view, scene, window = self._view, self._scene, self._w
        if self._held(key):
            window._pre_preview_state[_PREVIEW_HELD[key]] = value
        elif key == "show_scale_bar":
            view.set_scale_bar_visible(value)
        elif key == "show_labels":
            scene.set_labels_visible(value)
        elif key == "show_constraints":
            view.set_constraints_visible(value)
        elif key == "show_spacing_circles":
            window._spacing_circles_enabled = value
            scene.set_spacing_circles_visible(value)
            if value:
                window._update_spacing_overlaps()
            else:
                window._clear_spacing_overlaps()
        elif key == "object_snap_enabled":
            view.set_object_snap_enabled(value)
        elif key == "midpoint_snap_enabled":
            view.set_midpoint_snap_enabled(value)
        elif key == "intersection_snap_enabled":
            view.set_intersection_snap_enabled(value)
        elif key == "nearest_snap_enabled":
            view.set_nearest_snap_enabled(value)
        elif key == "perpendicular_snap_enabled":
            view.set_perpendicular_snap_enabled(value)
        elif key == "tangent_snap_enabled":
            view.set_tangent_snap_enabled(value)
        elif key == "dynamic_input_enabled":
            view.set_dynamic_input_enabled(value)
        elif key == "touch_gestures_enabled":
            view.set_touch_gestures_enabled(value)
        elif key == "autosave_enabled":
            if value:
                window._autosave_manager.start()
            else:
                window._autosave_manager.stop()
        elif key == "autosave_interval_minutes":
            window._autosave_manager.restart()
        elif key == "theme_mode":
            from typing import cast

            from PyQt6.QtWidgets import QApplication

            from open_garden_planner.ui.theme import apply_theme

            apply_theme(cast(QApplication, QApplication.instance()), value)
        elif key in ("view3d_quality", "view3d_reduced_motion", "view3d_sky_model"):
            window._workspace.apply_look_settings()
        elif key.startswith("unit_"):
            # The one live profile: every open display follows ``profile_changed`` (#826).
            from open_garden_planner.core.unit_preference import get_unit_preference

            get_unit_preference().set_profile(get_settings().unit_profile)
        # The remaining keys (language, frost limits, startup flags, skipped version)
        # take effect where they are read; language needs a restart.
        self.sync_menu_ticks()

    # -- the ticks ------------------------------------------------------------------
    def sync_menu_ticks(self) -> None:
        """Set every View and Edit menu tick from the live state.

        ``setChecked`` emits no ``triggered``, so this never runs a handler. The four
        entries the fullscreen preview holds are left to the preview, which sets them
        itself when it ends.
        """
        settings = self._settings()
        for name in VIEW_TOGGLES:
            if self._held(name):
                continue
            try:
                self._tick(_TOGGLE_ACTIONS[name], self.toggle_state(name))
            except AttributeError:  # a part of the window not built yet
                logger.debug("View tick %s skipped: its widget is not there", name)
        for key, attribute in _SETTING_ACTIONS.items():
            if self._held(key):
                continue
            self._tick(attribute, bool(getattr(settings, key)))
        self._tick("_preview_action", self.preview_active)
        for refresh in (
            "_update_autosave_menu_state",
            "_update_theme_menu_state",
            "_update_language_menu_state",
        ):
            update = getattr(self._w, refresh, None)
            if callable(update):
                update()
