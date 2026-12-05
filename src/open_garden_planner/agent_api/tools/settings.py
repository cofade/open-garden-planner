"""Agent API tools: app settings (#824, ADR-084).

``get_app_settings`` lists the settings an agent may change; ``set_app_setting`` changes one
and makes it take effect exactly as the menu or Preferences does (the operations of
``ui/operations/settings.py``). The Agent API's own switches, its token and the stored API
keys are not settings an agent can see or touch: they are in no list and no answer.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio

from open_garden_planner.core.agent.app_state_schema import (
    AppSettingsResult,
    SettingChangeResult,
)

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the app-settings tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="settings")
    async def get_app_settings() -> AppSettingsResult:
        """List the app settings an AI assistant may change, with their current values.

        Each entry has the key to pass to set_app_setting, its value, its type ('bool',
        'int', 'float', 'choice' or 'text'), the allowed choices or the numeric range, and
        whether a change shows only after the app is restarted (the language). These are
        the user's own choices: the theme, the language, auto-save, the View-menu
        overlays and snapping aids, touch gestures, the frost-warning limits, the startup
        flags and the 3D look. The measurement units are listed too: unit_preset, the six
        per-quantity choices unit_length, unit_area, unit_volume, unit_temperature,
        unit_precipitation and unit_mass, and skipped_version (the release tag the update
        bar was told to skip). Settings of the Agent API itself, its token and stored API
        keys are never listed and cannot be read or changed.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("get_app_settings"))
        return AppSettingsResult(**result)

    if r.writes_active:

        @r.tool(effect="app_data", gate="write_token", toolset="settings",
                additive=False, idempotent=True)
        async def set_app_setting(key: str, value: bool | int | float | str) -> SettingChangeResult:
            """Change one app setting and make it take effect, as the menu or Preferences does.

            The change is saved on this computer for the user (it is not part of the plan)
            and applies at once: a View-menu toggle changes the plan view and its menu tick,
            the theme re-colours the app, auto-save starts or stops. The one exception is
            'language', which is saved and shows after the app is restarted; the result
            says so in restart_required and note: tell the user. It is NOT an undo step
            (Ctrl+Z does not reverse it); set the previous value back instead.

            Fails (nothing changes) when the key is not an adjustable setting (use
            get_app_settings for the list; a key that is not listed is refused the same way
            whatever it is), when the value has the wrong type (a switch takes true or
            false, a number takes a number) or lies outside the allowed choices, values or
            range (the auto-save interval takes only the menu's minutes, listed in values),
            or when the setting already has that value. The two frost thresholds are separate
            settings, each stored as given, as Preferences stores them.

            Args:
                key: A key from get_app_settings, for example 'show_scale_bar'.
                value: The new value: true or false for a switch, a number, or one of the
                    listed choices (for example 'dark' for theme_mode, 'de' for language).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_app_setting", key=key, value=value)
            )
            return SettingChangeResult(**result)
