"""Which app settings an agent may read and change, as data (#824, ADR-084 addendum).

``config/settings.AppSettings`` holds every stored preference. An agent may touch only
the rows of :data:`ADJUSTABLE` (Group A). The rest is decided here, by name, in two lists
that a test checks against the class (``tests/unit/test_app_settings_table.py``): every
property of ``AppSettings`` is in exactly ONE of the three groups, so a setting added
later fails that test until someone decides where it belongs.

* **Group A, :data:`ADJUSTABLE`**: a user choice with a control in the app (View menu,
  Edit > Auto-Save, Preferences). One :class:`SettingSpec` row each: its key (the
  property name), type, limits and what taking effect means.
* **Group B, :data:`NEVER_EXPOSED`**: the Agent API's own switches, its token and every
  stored API key. No tool reads, lists or changes them, under any name. Reading
  ``agent_api_token`` even creates and stores a token when there is none, so nothing in
  the agent path ever touches these properties; a refusal says only that the key "is not
  an adjustable setting", the same sentence as for an unknown key.
* **Group C, :data:`NOT_A_CHOICE`**: stored state that is not a choice an owner makes
  (a tool's last value, a value the app writes itself, a setting nothing reads) or that
  this package leaves to its own surface. Each row says why.

This module never reads a stored value: validation works on the value an agent sends. It
imports only constants (``AppSettings``' limits and choices, the supported languages), so
building the table creates no settings store. The readers and writers are in
``ui/operations/settings.py``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal

from open_garden_planner.core.operations import OperationRefused

Kind = Literal["bool", "int", "float", "choice", "text"]

#: The longest text a ``text`` setting takes (a release tag such as ``v1.46.0``).
MAX_TEXT_LENGTH = 40


@dataclass(frozen=True)
class SettingSpec:
    """One setting an agent may read and change.

    Attributes:
        key: The ``AppSettings`` property name; also the key an agent passes.
        kind: ``bool``, ``int``, ``float``, ``choice`` or ``text``.
        description: One English sentence: what it controls and where the user sees it.
        minimum: Inclusive lower limit of an ``int`` or ``float``.
        maximum: Inclusive upper limit of an ``int`` or ``float``.
        choices: The allowed values of a ``choice``; ``None`` for the other kinds.
        values: The only numbers an ``int`` takes, when the GUI offers a fixed list (the
            auto-save interval's menu entries); ``None``: any number in the range.
        restart_required: The change shows only after the app is restarted.
    """

    key: str
    kind: Kind
    description: str
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] | None = None
    values: tuple[int, ...] | None = None
    restart_required: bool = False


#: The unit presets an agent may choose (``UnitPreset`` without ``custom``, which is not a
#: profile of its own but the name of a mix of the six quantities).
UNIT_PRESETS: tuple[str, ...] = ("metric", "imperial", "canada_mixed")
#: The two display systems of one quantity.
UNIT_SYSTEMS: tuple[str, ...] = ("metric", "imperial")
#: The quantities whose units are chosen one by one (``Quantity``), with their words.
UNIT_QUANTITIES: tuple[tuple[str, str], ...] = (
    ("length", "lengths"), ("area", "areas"), ("volume", "volumes"),
    ("temperature", "temperatures"), ("precipitation", "precipitation"),
    ("mass", "masses"),
)

#: The auto-save intervals Edit > Auto-Save offers, in minutes: the only ones an agent
#: may choose (#824 review), so the menu always has a tick for the stored value.
AUTOSAVE_INTERVALS: tuple[int, ...] = (1, 2, 5, 10, 15, 30)


def _language_codes() -> tuple[str, ...]:
    from open_garden_planner.core.i18n import SUPPORTED_LANGUAGES

    return tuple(SUPPORTED_LANGUAGES)


def _specs() -> tuple[SettingSpec, ...]:
    from open_garden_planner.config.settings import AppSettings

    return (
        SettingSpec("autosave_enabled", "bool",
                    "Whether the plan is saved automatically (Edit > Auto-Save)."),
        SettingSpec("autosave_interval_minutes", "int",
                    "Minutes between automatic saves (Edit > Auto-Save).",
                    minimum=AppSettings.MIN_AUTOSAVE_INTERVAL_MINUTES,
                    maximum=AppSettings.MAX_AUTOSAVE_INTERVAL_MINUTES,
                    values=AUTOSAVE_INTERVALS),
        SettingSpec("show_welcome_on_startup", "bool",
                    "Whether the welcome dialog opens when the app starts."),
        SettingSpec("theme_mode", "choice",
                    "The colour scheme (View > Theme); it applies at once.",
                    choices=("light", "dark", "system")),
        SettingSpec("language", "choice",
                    "The interface language (View > Language); it applies after the app "
                    "is restarted.",
                    choices=_language_codes(), restart_required=True),
        SettingSpec("show_scale_bar", "bool",
                    "Whether the scale bar is drawn on the plan (View > Overlays)."),
        SettingSpec("show_labels", "bool",
                    "Whether object labels are drawn on the plan (View > Overlays)."),
        SettingSpec("show_constraints", "bool",
                    "Whether constraint dimension lines are drawn (View > Overlays)."),
        SettingSpec("show_spacing_circles", "bool",
                    "Whether the recommended spacing zones around plants are drawn "
                    "(View > Overlays)."),
        SettingSpec("object_snap_enabled", "bool",
                    "Snap to object edges and centres (View > Snapping)."),
        SettingSpec("midpoint_snap_enabled", "bool",
                    "Snap to the midpoint of a straight edge (View > Snapping)."),
        SettingSpec("intersection_snap_enabled", "bool",
                    "Snap to the intersection of two straight edges (View > Snapping)."),
        SettingSpec("nearest_snap_enabled", "bool",
                    "Snap to the closest point on an edge or curve (View > Snapping)."),
        SettingSpec("perpendicular_snap_enabled", "bool",
                    "Snap to the perpendicular foot from the last drawn point "
                    "(View > Snapping)."),
        SettingSpec("tangent_snap_enabled", "bool",
                    "Snap to the tangent point on a circle or arc (View > Snapping)."),
        SettingSpec("dynamic_input_enabled", "bool",
                    "Typed distance and angle input next to the cursor (View > Snapping)."),
        SettingSpec("touch_gestures_enabled", "bool",
                    "Pinch to zoom and two-finger pan on the plan (Preferences > Canvas)."),
        SettingSpec("frost_warning_orange_c", "float",
                    "Temperature in degrees Celsius at or below which a half-hardy frost "
                    "warning shows (Preferences > Weather).",
                    minimum=-30.0, maximum=10.0),
        SettingSpec("frost_warning_red_c", "float",
                    "Temperature in degrees Celsius at or below which a tender-plant "
                    "frost alert shows (Preferences > Weather).",
                    minimum=-30.0, maximum=10.0),
        SettingSpec("notify_overdue_tasks_on_startup", "bool",
                    "Whether overdue tasks are announced when the app starts "
                    "(Preferences > Tasks)."),
        SettingSpec("view3d_quality", "choice",
                    "Rendering quality of the 3D view (Preferences > 3D View); 'auto' "
                    "follows the frame rate.",
                    choices=AppSettings.VIEW3D_QUALITY_CHOICES),
        SettingSpec("view3d_reduced_motion", "bool",
                    "Whether the 3D view stands still: no wind in leaves and grass "
                    "(Preferences > 3D View)."),
        SettingSpec("view3d_sky_model", "choice",
                    "Which sky the 3D view draws (Preferences > 3D View).",
                    choices=AppSettings.VIEW3D_SKY_MODELS),
        SettingSpec("unit_preset", "choice",
                    "The measurement units as a whole (Preferences > Units): 'metric', "
                    "'imperial' or 'canada_mixed' (lengths and areas imperial, the rest "
                    "metric). Reads 'custom' when the six unit_ settings are mixed in no "
                    "preset's way; setting a preset sets all six. Files and the Agent API "
                    "stay in centimetres, kilograms and degrees Celsius.",
                    choices=UNIT_PRESETS),
        *(SettingSpec(f"unit_{quantity}", "choice",
                      f"The display units of {label} (Preferences > Units): 'metric' or "
                      "'imperial'.",
                      choices=UNIT_SYSTEMS)
          for quantity, label in UNIT_QUANTITIES),
        SettingSpec("skipped_version", "text",
                    "The release tag the update bar was told to skip, such as 'v1.46.0'; "
                    "an empty text makes the bar announce every release again."),
    )


#: Group A, in the order ``get_app_settings`` lists them.
ADJUSTABLE: tuple[SettingSpec, ...] = _specs()

_BY_KEY: dict[str, SettingSpec] = {spec.key: spec for spec in ADJUSTABLE}

#: Group B. Never listed, read or written by any tool; the names are kept here only so
#: the partition test can name them. ``regenerate_agent_api_token`` is a method, not a
#: property; it is pinned by its own test.
NEVER_EXPOSED: frozenset[str] = frozenset({
    "assistant_provider",
    "assistant_model",
    "assistant_base_url",
    "assistant_onboarded",
    "agent_api_enabled",
    "agent_api_port",
    "agent_api_writes_enabled",
    "agent_api_token",
    "google_maps_api_key",
    "geocoding_enabled",
    "trefle_api_token",
    "perenual_api_key",
    "permapeople_key_id",
    "permapeople_key_secret",
})

#: The ``AppSettings`` methods that change Group B state.
NEVER_EXPOSED_METHODS: frozenset[str] = frozenset({"regenerate_agent_api_token"})

#: Group C: the property and why no tool changes it.
NOT_A_CHOICE: dict[str, str] = {
    "recent_files": "It has its own tools (list_recent_plans, clear_recent_plans).",
    "fillet_last_radius_cm": "The fillet tool's own memory of its last value.",
    "chamfer_last_distance_cm": "The chamfer tool's own memory of its last value.",
    "plant_grid_dimensions": "The Plant Grid tool's own memory of its last rows and columns.",
    "view3d_auto_level": "The app writes it while the automatic 3D quality settles.",
    "view3d_auto_bars": "The app writes it while the automatic 3D quality settles.",
    "show_shadows": "Nothing in the app reads it.",
    "download_plant_images": "Nothing in the app reads it.",
    "fetch_companion_data": "Nothing in the app reads it.",
    "unit_system": "The pre-#907 length system; unit_preset and the six unit_ settings "
                   "carry it (ADR-078, ADR-081).",
    "unit_profile": "The whole profile object; unit_preset and the six unit_ settings read "
                    "and write it one value at a time (ADR-078, ADR-081, #826).",
}


def spec_for(key: object) -> SettingSpec | None:
    """The Group A row for ``key``, or ``None`` for anything else (B, C or unknown)."""
    return _BY_KEY.get(key) if isinstance(key, str) else None


def classify(name: str) -> str | None:
    """``"A"``, ``"B"`` or ``"C"`` for a property name; ``None`` when it is in no group."""
    if name in _BY_KEY:
        return "A"
    if name in NEVER_EXPOSED:
        return "B"
    if name in NOT_A_CHOICE:
        return "C"
    return None


def not_adjustable(key: object) -> OperationRefused:
    """The ONE refusal for a key an agent may not change: Group B, Group C and an
    unknown key read the same, so the answer does not confirm that a secret exists."""
    text = key if isinstance(key, str) and len(key) <= 60 else "that key"
    return OperationRefused(
        "not_adjustable",
        f"{text!r} is not an adjustable setting. Call get_app_settings for the settings "
        "an agent may change.",
    )


def _refuse(code: str, message: str) -> OperationRefused:
    return OperationRefused(code, message)


def validate_value(spec: SettingSpec, value: Any) -> bool | int | float | str:
    """The value to store for ``spec``, or ``OperationRefused``.

    A bool is never a number and a number is never a bool: ``true`` for an interval and
    ``1`` for a switch are both refused rather than guessed. A ``choice`` ignores case
    and surrounding blanks.
    """
    key = spec.key
    if spec.kind == "bool":
        if not isinstance(value, bool):
            raise _refuse("wrong_type", f"{key} is a switch: pass true or false.")
        return value
    if spec.kind in ("int", "float"):
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise _refuse("wrong_type", f"{key} is a number: pass a {spec.kind}.")
        if spec.kind == "int" and (isinstance(value, float) and not value.is_integer()):
            raise _refuse("wrong_type", f"{key} is a whole number of minutes: pass an integer.")
        number = float(value)
        if not math.isfinite(number):
            raise _refuse("out_of_range", f"{key} must be a finite number.")
        low, high = spec.minimum, spec.maximum
        if (low is not None and number < low) or (high is not None and number > high):
            raise _refuse(
                "out_of_range",
                f"{key} must be between {_plain(low)} and {_plain(high)}; got {_plain(number)}.",
            )
        if spec.values is not None and number not in spec.values:
            raise _refuse(
                "not_allowed",
                f"{key} must be one of {', '.join(str(v) for v in spec.values)} (the "
                f"choices the app's menu offers); got {_plain(number)}.",
            )
        return int(number) if spec.kind == "int" else number
    if spec.kind == "choice":
        if not isinstance(value, str):
            raise _refuse("wrong_type", f"{key} is a choice: pass one of {list(spec.choices or ())}.")
        text = value.strip().lower()
        if spec.choices is None or text not in spec.choices:
            raise _refuse(
                "not_allowed",
                f"{key} must be one of {list(spec.choices or ())}.",
            )
        return text
    if not isinstance(value, str):
        raise _refuse("wrong_type", f"{key} is text: pass a string.")
    if len(value) > MAX_TEXT_LENGTH:
        raise _refuse("out_of_range", f"{key} is at most {MAX_TEXT_LENGTH} characters.")
    return value.strip()


def _plain(number: float | None) -> str:
    if number is None:
        return "-"
    return str(int(number)) if float(number).is_integer() else str(number)
