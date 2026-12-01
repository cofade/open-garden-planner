"""Agent API shapes for app settings, the view state, the selection and the sun clock
(#824, ADR-084).

Like ``schema.py`` these are a contract for agents, decoupled from any file format. Field
descriptions are English on purpose (agents read them). Models of their own, rather than a
new value in ``WriteResult.action``, keep every other write tool's published output schema
unchanged. Positions are in the scene frame: centimetres, origin south-west, x east, y north.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class SettingEntry(BaseModel):
    """One app setting an agent may change."""

    key: str = Field(description="The key to pass to set_app_setting.")
    value: bool | int | float | str = Field(description="The current value.")
    type: str = Field(
        description="'bool', 'int', 'float', 'choice' (one of choices) or 'text'."
    )
    description: str = Field(description="What the setting controls and where the user sees it.")
    choices: list[str] | None = Field(
        default=None, description="The allowed values of a 'choice' setting, else null."
    )
    values: list[int] | None = Field(
        default=None,
        description="The only numbers a number setting takes (the choices the app's menu "
        "offers, for example the auto-save interval's minutes); null: any number from "
        "minimum to maximum.",
    )
    minimum: float | None = Field(default=None, description="Inclusive lower limit of a number.")
    maximum: float | None = Field(default=None, description="Inclusive upper limit of a number.")
    restart_required: bool = Field(
        description="True when a change shows only after the app is restarted."
    )


class AppSettingsResult(BaseModel):
    """Every app setting an agent may change."""

    settings: list[SettingEntry] = Field(
        description="Only the settings an agent may change; the Agent API's own settings, "
        "its token and the stored API keys are never listed."
    )


class SettingChangeResult(BaseModel):
    """The outcome of set_app_setting."""

    action: str = Field(description="Always 'set_app_setting'.")
    key: str = Field(description="The setting that was changed.")
    value: bool | int | float | str = Field(description="Its value now.")
    previous_value: bool | int | float | str = Field(description="Its value before the call.")
    restart_required: bool = Field(
        description="True when the change shows only after the app is restarted."
    )
    note: str | None = Field(default=None, description="What the user must do, if anything.")


class Point(BaseModel):
    """A point in the scene frame, centimetres, y north."""

    x: float = Field(description="East, in centimetres.")
    y: float = Field(description="North, in centimetres.")


class Rect(BaseModel):
    """A rectangle in the scene frame: its south-west corner and its size."""

    x: float = Field(description="West edge, in centimetres.")
    y: float = Field(description="South edge, in centimetres.")
    width: float = Field(description="Extent to the east, in centimetres.")
    height: float = Field(description="Extent to the north, in centimetres.")


class ViewState(BaseModel):
    """What the owner sees on the plan right now."""

    zoom_factor: float = Field(description="1.0 is 100 %; the range is 0.01 to 50.")
    center: Point = Field(description="The middle of the visible part of the plan.")
    visible_rect: Rect = Field(description="The part of the plan that is on screen.")
    tab: str = Field(description="'plan', 'calendar', 'seeds', 'tasks' or 'harvest'.")
    active_tool: str = Field(description="The active tool's name ('select' for the pointer).")
    fullscreen_preview: bool = Field(description="True while the fullscreen preview is on.")
    toggles: dict[str, bool] = Field(
        description="Every View-menu toggle by name. grid, snap_to_grid, construction, guides, "
        "companion_warnings, soil_overlay, minimap and previous_season are changed with "
        "set_view_state; the names that start with show_ or end with _enabled are saved "
        "settings, changed with set_app_setting. While the fullscreen preview is on, grid, "
        "show_scale_bar, show_labels and show_constraints report what they will be when it ends."
    )
    soil_parameter: str = Field(
        description="What the soil overlay colours by: 'overall', 'ph', 'n', 'p' or 'k'."
    )
    previous_season_available: bool = Field(
        description="True when previous_season can be switched on (a season is linked)."
    )


class ViewStateResult(ViewState):
    """The view after set_view_state."""

    action: str = Field(description="Always 'set_view_state'.")
    changed: list[str] = Field(description="The parts of the view the call changed.")


class SelectionState(BaseModel):
    """The objects selected on the plan."""

    item_ids: list[str] = Field(description="Their ids, sorted.")
    count: int = Field(description="How many.")


class SkippedObject(BaseModel):
    """An id that selected nothing."""

    item_id: str = Field(description="The id as it was passed.")
    reason: str = Field(description="'not_found', 'locked_layer' or 'not_selectable'.")
    hint: str = Field(description="What to do about it.")


class SelectedGroup(BaseModel):
    """An id whose object is a group member: its group was selected instead."""

    requested_id: str = Field(description="The member's id as it was passed.")
    group_id: str = Field(description="The outermost group that was selected.")


class SetSelectionResult(BaseModel):
    """The outcome of set_selection."""

    action: str = Field(description="Always 'set_selection'.")
    selected_ids: list[str] = Field(
        description="The whole selection now (a group's id, not its members')."
    )
    skipped: list[SkippedObject] = Field(description="The ids that selected nothing, with why.")
    selected_groups: list[SelectedGroup] = Field(
        description="Ids of group members whose group was selected instead."
    )


class SetToolResult(BaseModel):
    """The outcome of set_active_tool."""

    action: str = Field(description="Always 'set_active_tool'.")
    tool: str = Field(description="The tool that is active now.")
    previous_tool: str = Field(description="The tool that was active before.")


class Animation(BaseModel):
    """The sun toolbar's animation."""

    running: bool = Field(description="True while the sun animation plays.")
    mode: str = Field(description="'day' (the sun across the day) or 'year' (the date through its year).")
    speed: str = Field(description="'slow', 'normal' or 'fast'.")


class SunClock(BaseModel):
    """The shared simulated date and time."""

    date: str = Field(description="The plan date, ISO 'YYYY-MM-DD'.")
    time: str = Field(description="The time of day, 24-hour 'HH:MM', in the plan's time zone.")
    time_zone: str | None = Field(
        description="The plan's IANA time zone name, or null when it follows the computer's zone."
    )
    animation: Animation = Field(description="The sun animation.")
    hours_of_sun_map: bool = Field(description="True while the Hours of Sun map is on.")
    location_set: bool = Field(
        description="True when the plan has a garden location (the sun needs one)."
    )
    tour_recording: bool = Field(
        description="True while a 3D camera tour moves the clock; set_sun_clock refuses then."
    )


class SunClockResult(SunClock):
    """The sun clock after set_sun_clock."""

    action: str = Field(description="Always 'set_sun_clock'.")
