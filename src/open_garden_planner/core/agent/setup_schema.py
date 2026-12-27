"""Agent API shapes for the plan's own settings: location, canvas size, guides,
background images, seasons and the permaculture switches (#833, ADR-084).

Like ``schema.py`` these are a contract for agents, decoupled from the ``.ogp`` format.
Field descriptions are English on purpose (agents read them). A model of its own, rather
than a new value in ``WriteResult.action``, keeps every other write tool's published
output schema unchanged.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SurroundingsResult(BaseModel):
    """The surface around the plot and its drop from plan level."""

    kind: str = Field(description="meadow, paved (urban) or gravel (soil).")
    elevation_cm: float = Field(description="Height of the plot above that surface in cm.")


class GardenLocation(BaseModel):
    """The plan's garden location."""

    latitude: float = Field(description="Degrees, -90 to 90, north positive.")
    longitude: float = Field(description="Degrees, -180 to 180, east positive.")
    elevation_m: float | None = Field(
        default=None, description="Metres above sea level, or null when not set."
    )
    last_spring_frost: str | None = Field(
        default=None, description="Average last spring frost as 'MM-DD', or null."
    )
    first_fall_frost: str | None = Field(
        default=None, description="Average first fall frost as 'MM-DD', or null."
    )
    hardiness_zone: str | None = Field(
        default=None, description="Plant hardiness zone label such as '7b', or null."
    )
    timezone: str | None = Field(
        default=None,
        description="IANA time zone name such as 'Europe/Berlin', or null when the plan "
        "follows the computer's zone.",
    )
    region: str | None = Field(
        default=None,
        description="Advisory plant region id such as 'arizona_lower_desert', or null "
        "when the plan's region is unset.",
    )
    region_source: str = Field(
        default="unset",
        description="Where the region came from: 'derived' (narrow coordinate match), "
        "'user' (explicit choice) or 'unset'.",
    )


class GardenLocationResult(BaseModel):
    """The plan's garden location, or none."""

    location: GardenLocation | None = Field(
        description="The stored location, or null when the plan has none."
    )


class Guide(BaseModel):
    """One ruler guide, in the scene frame (centimetres, origin south-west, y north)."""

    orientation: str = Field(
        description="'horizontal' (a line of constant y: position_cm is a y value, north "
        "positive) or 'vertical' (constant x: position_cm is an x value, east positive)."
    )
    position_cm: float = Field(description="Where the guide lies on its axis, in centimetres.")


class GuideList(BaseModel):
    """Every ruler guide of the plan."""

    guides: list[Guide] = Field(description="In the order the plan holds them.")


class BackgroundImage(BaseModel):
    """One background image."""

    image_id: str = Field(
        description="Stable id of the image; every background-image tool takes it. It is "
        "not an object id: the object tools do not see the image."
    )
    file_name: str = Field(description="The file the image was imported from (name only), or ''.")
    x_cm: float = Field(description="West edge of the image, scene centimetres.")
    y_cm: float = Field(description="South edge of the image, scene centimetres (y is north).")
    width_cm: float = Field(description="Image width on the plan, centimetres, after calibration.")
    height_cm: float = Field(description="Image height on the plan, centimetres, after calibration.")
    opacity: float = Field(description="0.0 (invisible) to 1.0 (opaque).")
    locked: bool = Field(description="True when the image cannot be dragged.")
    scale_factor: float = Field(
        description="Image pixels per centimetre of the plan (1.0 = never calibrated)."
    )
    geo_referenced: bool = Field(
        description="True for a satellite image, whose scale came from its map position."
    )
    missing_file: bool = Field(
        description="True when the plan holds a placeholder because the picture could not be loaded."
    )


class BackgroundImageList(BaseModel):
    """Every background image of the plan, bottom first."""

    images: list[BackgroundImage]


class Season(BaseModel):
    """One season linked to this plan."""

    year: int | None = Field(description="The season's year.")
    file: str = Field(description="The link as stored (relative to the plan's folder when it can be).")
    file_path: str | None = Field(description="The link resolved to a path, or null.")
    exists: bool = Field(description="True when that file exists now.")
    is_current: bool = Field(description="True for the season this plan itself is.")


class SeasonList(BaseModel):
    """This plan's season and the seasons linked to it."""

    season_year: int | None = Field(description="The year of the open plan, or null when not set.")
    file_path: str | None = Field(
        description="The open plan's saved file, or null while it has never been saved."
    )
    seasons: list[Season] = Field(description="Linked seasons, oldest year first.")


class PermacultureAutoAssignState(BaseModel):
    """Result of ``get_permaculture_auto_assign`` (#1141)."""

    enabled: bool = Field(
        description="True when automatic food-forest layer assignment is enabled for this plan."
    )


class SetupWriteResult(BaseModel):
    """Outcome of a plan-setup write tool."""

    action: str = Field(description="The tool that ran, for example 'set_canvas_size'.")
    undo_description: str | None = Field(
        description="The label of the ONE undo step the call pushed (in English), "
        "or null for create_season, which writes a file and pushes none."
    )
    details: dict[str, Any] = Field(
        description="What the call did. set_garden_location / clear_garden_location: "
        "{'location'}. set_canvas_size: {'width_cm', 'height_cm', 'previous_width_cm', "
        "'previous_height_cm'}. set_guides: {'guides'}. import_background_image, "
        "set_background_image, calibrate_background_image: {'image'} (the BackgroundImage "
        "fields). remove_background_image: {'image_id'}. create_season: {'year', "
        "'new_file_path', 'keep_plants', 'season_year', 'file_path', 'seasons'}. "
        "create_food_forest_layers: {'layer_ids', 'layer_names'}. "
        "set_permaculture_auto_assign: {'enabled'}."
    )


class NorthOrientation(BaseModel):
    """Where true north lies on the plan (get_north_orientation)."""

    north_angle_deg: float = Field(
        description="True north, degrees clockwise from plan-up, 0 to under 360 (0 = north "
        "is up, the default; 90 = north points east on the screen)."
    )


class NorthOrientationResult(BaseModel):
    """Outcome of set_north_orientation."""

    action: str = Field(description="Always 'set_north_orientation'.")
    undo_description: str = Field(
        description="The label of the ONE undo step the call pushed (in English)."
    )
    north_angle_deg: float = Field(
        description="True north now, degrees clockwise from plan-up, 0 to under 360."
    )
    previous_north_angle_deg: float = Field(description="True north before the call.")
