"""App settings operations (#824, ADR-084 addendum): read and change what the owner chose.

The two public operations use the table in ``core/app_settings.py``, which is the only list of
settings an agent may touch (the rest of ``AppSettings``, above all the Agent API's own
switches, its token and every API key, is unreachable through either tool):

* ``get_app_settings``: every adjustable setting with its value, type, limits and choices.
* ``set_app_setting``: validate one value, store it through the ``AppSettings`` property,
  and make it take effect exactly as the menu or the dialog did (the view, the menu tick,
  the auto-save timer, the theme, the 3D look), through ``app/view_controls.py``.

Address consent and assistant setup have separate GUI-only operations.
These settings belong to the app and leave plan undo history untouched.
"""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Any

from open_garden_planner.core.app_settings import (
    ADJUSTABLE,
    SettingSpec,
    not_adjustable,
    spec_for,
    validate_value,
)
from open_garden_planner.core.operations import OperationRefused, operation

if TYPE_CHECKING:
    from open_garden_planner.assistant.config import AssistantConfig
    from open_garden_planner.config.assistant_keys import AssistantKeys
    from open_garden_planner.ui.operations.context import OpContext

#: Why a setting change pushes no undo step.
SETTINGS_REASON = (
    "It changes an app setting kept on this computer, not the plan; the opposite value "
    "restores it."
)

_RESTART_NOTE = (
    "The change is saved and shows after the app is restarted; the user can restart it "
    "from File > Exit."
)


def _stored(key: str) -> Any:
    """The stored value of an ADJUSTABLE setting, as plain JSON (an enum as its value)."""
    from open_garden_planner.config.settings import get_settings

    value = getattr(get_settings(), key)
    return value.value if isinstance(value, Enum) else value


def _row(spec: SettingSpec) -> dict[str, Any]:
    return {
        "key": spec.key,
        "value": _stored(spec.key),
        "type": spec.kind,
        "description": spec.description,
        "choices": list(spec.choices) if spec.choices is not None else None,
        "values": list(spec.values) if spec.values is not None else None,
        "minimum": spec.minimum,
        "maximum": spec.maximum,
        "restart_required": spec.restart_required,
    }


@operation(domain="settings", effect="read", gate="open")
def get_app_settings(ctx: OpContext) -> dict[str, Any]:
    """Every setting an agent may change, each with its current value.

    Reads only the rows of ``core/app_settings.ADJUSTABLE``; nothing outside that table is
    ever read (reading the Agent API token would create one)."""
    del ctx
    return {"settings": [_row(spec) for spec in ADJUSTABLE]}


@operation(domain="settings", effect="app_data", gate="write_token",
           undo="not_undoable", reason=SETTINGS_REASON)
def set_app_setting(ctx: OpContext, *, key: str, value: Any) -> dict[str, Any]:
    """Store one setting and make it take effect, as the menu or Preferences does.

    Refuses a key that is not in the table (the same sentence for a secret, an internal
    setting and an unknown name), a value of the wrong type or outside its limits, and a
    value the setting already has. The result says when a restart is needed (the
    language).
    """
    from open_garden_planner.config.settings import get_settings
    from open_garden_planner.models.theme import ThemeMode

    spec = spec_for(key)
    if spec is None:
        raise not_adjustable(key)
    new = validate_value(spec, value)
    previous = _stored(spec.key)
    if new == previous:
        raise OperationRefused(
            "unchanged", f"{spec.key} is already {new!r}; nothing to change."
        )
    stored: Any = ThemeMode(new) if spec.key == "theme_mode" else new
    setattr(get_settings(), spec.key, stored)
    controls = ctx.view_controls
    if controls is not None:
        controls.apply_setting(spec.key)
    result: dict[str, Any] = {
        "action": "set_app_setting",
        "key": spec.key,
        "value": _stored(spec.key),
        "previous_value": previous,
        "restart_required": spec.restart_required,
    }
    if spec.restart_required:
        result["note"] = _RESTART_NOTE
    return result


@operation(domain="settings", effect="app_data", gate="write_token",
           undo="not_undoable", reason=SETTINGS_REASON)
def set_address_lookup_allowed(ctx: OpContext, *, allowed: bool) -> dict[str, Any]:
    """Store the user's consent to send an address to Google Geocoding (#1041, ADR-088).

    GUI only, and deliberately without an Agent API tool: it is the user's own consent to
    a network request, so it is listed in ``quality/agent-parity-exemptions.json`` under
    ``security``, like the API keys, and ``geocoding_enabled`` is a Group B setting no tool
    may read or change (``core/app_settings.py``). The Preferences dialog's Save runs it.
    """
    del ctx
    from open_garden_planner.config.settings import get_settings

    if not isinstance(allowed, bool):
        raise OperationRefused("invalid_value", "allowed must be true or false")
    settings = get_settings()
    if settings.geocoding_enabled == allowed:
        raise OperationRefused("unchanged", "the setting already has this value")
    settings.geocoding_enabled = allowed
    return {"action": "set_address_lookup_allowed"}


@operation(domain="settings", effect="app_data", gate="write_token",
           undo="not_undoable", reason=SETTINGS_REASON)
def configure_assistant(
    ctx: OpContext | None, *, config: AssistantConfig | None, keys: AssistantKeys | None,
) -> dict[str, Any]:
    """Save the user's private provider choice (ADR-092). Never return credentials."""
    del ctx
    from open_garden_planner.config.settings import environment_key, get_settings

    store = get_settings()
    if config is None:
        store.assistant_provider = ""
        store.assistant_onboarded = False
    else:
        config.validate()
        # Save the credential first. A locked store leaves the active configuration intact.
        if keys is not None and not environment_key(config.provider):
            keys.write(config.provider, config.api_key.get_secret_value() if config.api_key else "",
                       endpoint=config.base_url)
        store.assistant_provider = config.provider
        store.assistant_model = config.model
        if config.base_url:
            store.assistant_base_url = config.base_url
        store.assistant_onboarded = bool(config.api_key or config.base_url)
    return {"action": "configure_assistant"}
