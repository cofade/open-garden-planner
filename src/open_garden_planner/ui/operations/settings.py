"""App settings operations (#824, ADR-084 addendum): read and change what the owner chose.

Two operations over the table in ``core/app_settings.py``, which is the only list of
settings an agent may touch (the rest of ``AppSettings``, above all the Agent API's own
switches, its token and every API key, is never read, listed or written here):

* ``get_app_settings``: every adjustable setting with its value, type, limits and choices.
* ``set_app_setting``: validate one value, store it through the ``AppSettings`` property,
  and make it take effect exactly as the menu or the dialog did (the view, the menu tick,
  the auto-save timer, the theme, the 3D look), through ``app/view_controls.py``.

Neither pushes an undo step: a setting belongs to the app, not to the plan.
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
def get_app_settings(ctx: OpContext) -> dict[str, Any]:  # noqa: ARG001  (app-wide settings)
    """Every setting an agent may change, each with its current value.

    Reads only the rows of ``core/app_settings.ADJUSTABLE``; nothing outside that table is
    ever read (reading the Agent API token would create one)."""
    return {"settings": [_row(spec) for spec in ADJUSTABLE]}


_FROST_ORANGE, _FROST_RED = "frost_warning_orange_c", "frost_warning_red_c"


def _require_frost_order(key: str, new: Any) -> None:
    """The red alert is the colder level: a red threshold above the orange one would never
    show (a day warmer than the orange threshold is no warning at all, ``get_frost_alerts``),
    so it is refused. Equal is allowed: one level, every frost day red."""
    if key not in (_FROST_ORANGE, _FROST_RED):
        return
    from open_garden_planner.core.app_settings import frost_order_ok

    orange = float(new) if key == _FROST_ORANGE else float(_stored(_FROST_ORANGE))
    red = float(new) if key == _FROST_RED else float(_stored(_FROST_RED))
    if not frost_order_ok(orange, red):
        raise OperationRefused(
            "frost_order",
            f"The red frost alert is the colder level: frost_warning_red_c ({red:g} C) "
            f"must not be above frost_warning_orange_c ({orange:g} C). Set the other "
            "threshold first, or choose a value on the right side of it.",
        )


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
    _require_frost_order(spec.key, new)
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
