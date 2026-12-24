"""Data shapes of the 3D workspace tools (#835).

Kept beside ``schema.py`` rather than in it: they are the 3D tools' own, and every one is a
model of its own so no existing tool's published output schema changes. English on
purpose, like the rest of the agent surface.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class LastRecording(BaseModel):
    """How the last camera tour ended (``get_3d_state``)."""

    outcome: Literal["finished", "cancelled", "failed"] = Field(
        description="'finished': the file is complete. 'cancelled': it was stopped; an "
        "MP4 is removed, a PNG folder keeps the frames done so far. 'failed': the "
        "recording stopped on an error (reason says which kind; the details are in the "
        "app's log); try format 'png' or another path."
    )
    frames_written: int = Field(description="Frames rendered before it ended.")
    unsettled_frames: int = Field(
        description="Frames rendered before the 3D view had caught up with their date "
        "(0 is the clean case)."
    )
    reason: Literal["write_failed", "frame_failed"] | None = Field(
        default=None,
        description="Why a 'failed' recording failed: 'write_failed' (the file or folder "
        "could not be written, or the video encoder stopped; try another path or format "
        "'png') or 'frame_failed' (a frame could not be rendered; try again). Null unless "
        "outcome is 'failed'."
    )


class ThreeDState(BaseModel):
    """What ``get_3d_state`` reports: the 3D workspace's whole remote-controllable state.

    A value that needs the 3D engine is null while it is not running.
    """

    mode: Literal["plan", "3d", "split"] = Field(description="The workspace mode.")
    garden_plan_tab_showing: bool = Field(
        description="False when another tab (Tasks, Calendar, ...) is in front of the "
        "Garden Plan tab: the 3D view is then not visible and pictures are refused."
    )
    engine_state: Literal["not_started", "starting", "running", "unavailable", "failed"] = Field(
        description="The 3D view's life: 'not_started' until the first switch to 3D or "
        "split, 'starting' while it builds, 'running' when it can be controlled."
    )
    picture_ready: bool = Field(
        description="True when a picture can be taken now (save_3d_photo, "
        "record_3d_tour, render_3d_view)."
    )
    blocker: str | None = Field(
        description="Why no picture can be taken now: 'not_open', 'warming_up', "
        "'recording' or 'unavailable'; null when picture_ready."
    )
    blocker_sentence: str | None = Field(description="The sentence for that blocker.")
    walking: bool = Field(description="Walk mode is on.")
    eye_height_cm: float = Field(description="Walking eye height: 165, 150 or 110.")
    ground_overlay: Literal["none", "shadows", "sun_hours"] | None = Field(
        description="What lies on the 3D ground."
    )
    sun_path: bool | None = Field(description="The sun path and compass are shown.")
    sweeping_day: bool | None = Field(description="A day sweep is playing.")
    cutaway: bool | None = Field(description="Roofs are hidden (cutaway).")
    plan_date: str = Field(description="The plan date (the sun clock's), ISO.")
    start_date: str | None = Field(
        description="The plan date before the first years-ahead jump since the last "
        "return; null when not ahead."
    )
    years_ahead: int = Field(description="Whole years the plan date is ahead of start_date.")
    weather: str = Field(
        description="'clear', 'partly_cloudy', 'overcast', 'rain', 'snow' or 'today'."
    )
    wildlife: bool = Field(description="Butterflies, fireflies and falling leaves show.")
    photo_mode: bool = Field(description="Photo mode is on.")
    exposure_ev: float = Field(description="Photo mode's exposure, stops (-2 to 1.5).")
    vignette: float = Field(description="Photo mode's vignette, 0 to 1.")
    grade: str = Field(description="Photo mode's colour grade; 'none' is no grade.")
    blur: float = Field(description="Photo mode's background blur, 0 to 1.")
    recording: bool = Field(description="A camera tour is running (recording or previewing).")
    recording_to_file: bool = Field(description="The running tour writes a file.")
    frames_done: int | None = Field(description="Frames rendered so far; null when idle.")
    frames_total: int | None = Field(description="Frames the tour has in all; null when idle.")
    paused: bool = Field(
        description="The running tour waits for a frame: the 3D view is hidden (another tab "
        "in front, a minimised window) or gives no frame yet. It goes on by itself once the "
        "view shows again. False when no tour runs.")
    paused_reason: Literal["view_hidden", "no_frame"] | None = Field(
        default=None,
        description="Why the tour waits: 'view_hidden' (the user put another tab in front "
        "or minimised the window; set_view_state(tab='plan') brings the Garden Plan tab "
        "back) or 'no_frame' (the view is shown and has no frame yet; wait). Null when not "
        "paused.")
    last_recording: LastRecording | None = Field(
        description="How the last recording ended; null before one. Poll this after "
        "record_3d_tour: recording false and a last_recording means it is over."
    )


class ThreeDChange(BaseModel):
    """Result of the 3D control tools (everything but the photo and the tour).

    Each tool fills what it reports and leaves the rest null; ``get_3d_state`` reports
    everything.
    """

    action: Literal[
        "set_workspace_mode", "reset_3d_view", "set_3d_walk", "set_3d_analysis",
        "set_3d_years_ahead", "set_3d_weather", "set_3d_photo_mode", "cancel_3d_recording",
    ] = Field(description="The tool that ran.")
    mode: str | None = Field(default=None, description="The workspace mode now.")
    mode_changed: bool | None = Field(default=None, description="The mode was changed.")
    garden_plan_tab_switched: bool | None = Field(
        default=None, description="Another tab was in front and the Garden Plan tab was brought up."
    )
    engine_state: str | None = Field(
        default=None,
        description="The 3D view's state right after: poll get_3d_state until it is "
        "'running' and picture_ready is true before using the other 3D tools.",
    )
    picture_ready: bool | None = Field(default=None, description="A picture can be taken now.")
    walking: bool | None = Field(default=None, description="Walk mode is on.")
    eye_height_cm: float | None = Field(default=None, description="Walking eye height now.")
    ground_overlay: str | None = Field(default=None, description="The ground overlay now.")
    sun_path: bool | None = Field(default=None, description="The sun path is shown.")
    sweeping_day: bool | None = Field(default=None, description="A day sweep is playing.")
    cutaway: bool | None = Field(default=None, description="Roofs are hidden.")
    plan_date: str | None = Field(default=None, description="The plan date now, ISO.")
    start_date: str | None = Field(default=None, description="The date before the jump, or null.")
    years_ahead: int | None = Field(default=None, description="Whole years ahead of the start date.")
    clamped: bool | None = Field(
        default=None,
        description="set_3d_years_ahead: true when the jump stopped in 2999, the clock's "
        "latest year, instead of going the full number of years (plan_date is where it "
        "stopped), as the pane's +1/+3/+10 entries do; false otherwise; null for other "
        "tools.")
    weather: str | None = Field(default=None, description="The weather now.")
    wildlife: bool | None = Field(default=None, description="Wildlife shows.")
    photo_mode: bool | None = Field(default=None, description="Photo mode is on.")
    exposure_ev: float | None = Field(default=None, description="Photo exposure, stops.")
    vignette: float | None = Field(default=None, description="Photo vignette, 0 to 1.")
    grade: str | None = Field(default=None, description="Photo colour grade.")
    blur: float | None = Field(default=None, description="Photo blur, 0 to 1.")
    focus_set: bool | None = Field(default=None, description="Photo mode has a focused point.")
    cancelling: bool | None = Field(
        default=None, description="The recording is stopping; get_3d_state says when it has."
    )


class PhotoSaved(BaseModel):
    """Result of ``save_3d_photo``."""

    action: Literal["save_3d_photo"] = Field(description="The tool that ran.")
    file_path: str = Field(description="Where the picture was written (absolute).")
    width_px: int = Field(description="The saved picture's width in pixels.")
    height_px: int = Field(description="Its height in pixels.")
    size_asked: str = Field(description="The size key asked for.")
    size_saved: str = Field(
        description="The size key written. A smaller one than asked means the graphics "
        "memory could not hold the asked size."
    )
    photo_mode: bool = Field(description="The picture was developed with photo mode's settings.")


class TourStarted(BaseModel):
    """Result of ``record_3d_tour``: the recording has STARTED, it is not finished."""

    action: Literal["record_3d_tour"] = Field(description="The tool that ran.")
    started: bool = Field(description="Always true: the recording runs in the background.")
    format: Literal["mp4", "png"] = Field(description="The output format.")
    file_path: str = Field(description="The video file, or the folder of the PNG frames.")
    motion: str = Field(description="The camera motion.")
    frames: int = Field(description="Frames the recording will render.")
    duration_s: float = Field(description="The tour's length in seconds.")
    fps: int = Field(description="Frames per second.")
    size: str = Field(description="Picture size in pixels, like '1920x1080'.")


class WalkPitchChanged(BaseModel):
    """The live walk camera's vertical angle."""

    action: Literal["set_3d_walk_pitch"]
    pitch_deg: float = Field(description="Degrees above the horizon. Negative looks down.")


class CameraPoseChanged(BaseModel):
    """Result of ``set_3d_camera`` (#1173): the clamped pose now shown."""

    action: Literal["set_3d_camera"] = Field(description="The tool that ran.")
    mode: Literal["orbit", "walk"] = Field(description="Active camera mode ('orbit' or 'walk').")
    target_x_cm: float = Field(description="Orbit look-at east coordinate in scene cm.")
    target_y_cm: float = Field(description="Orbit look-at north coordinate in scene cm.")
    distance_cm: float = Field(description="Orbit camera distance from target in cm.")
    azimuth_deg: float = Field(description="Orbit compass yaw in degrees (0 = north, 90 = east).")
    elevation_deg: float = Field(description="Orbit downward pitch angle in degrees (5 to 89).")
    eye_x_cm: float | None = Field(
        default=None, description="Walk-mode eye east coordinate in scene cm (walk mode only)."
    )
    eye_y_cm: float | None = Field(
        default=None, description="Walk-mode eye north coordinate in scene cm (walk mode only)."
    )
    heading_deg: float | None = Field(
        default=None, description="Walk-mode compass heading in degrees (walk mode only)."
    )


class TourCameraKey(BaseModel):
    """One camera placement of a tour (``record_3d_tour``'s ``keys``)."""

    eye: list[float] = Field(
        description="Where the camera stands: [east, north, height] in scene centimetres "
        "(north is +y, height is above the ground).",
        min_length=3, max_length=3,
    )
    target: list[float] = Field(
        description="The point looked at: [east, north, height], scene centimetres. For "
        "motion 'orbit' the height must be 0 (the orbit circles a point on the ground).",
        min_length=3, max_length=3,
    )
    fov_deg: float = Field(
        default=40.0, description="Vertical field of view in degrees, 5 to 120."
    )


class TourOrbit(BaseModel):
    """A saved drone orbit: the ground point it circles and where the camera starts."""

    target: list[float] = Field(
        description="The ground point circled: [east, north] in scene centimetres.",
        min_length=2, max_length=2,
    )
    distance_cm: float = Field(description="Camera distance from the target, centimetres.")
    yaw_deg: float = Field(
        description="Compass direction the camera LOOKS at the start, degrees on the plan "
        "(0 = looking north, +y; 90 = looking east)."
    )
    pitch_deg: float = Field(description="How far the camera looks down, degrees.")
    fov_deg: float = Field(default=40.0, description="Vertical field of view in degrees, 5 to 120.")
    turns: float = Field(default=1.0, description="Turns, 0.25 to 4, at most two decimals.")
    clockwise: bool = Field(default=True, description="Orbit direction seen from above.")
    ease: bool = Field(
        default=False, description="Starts and ends gently (every orbit the dialog makes)."
    )


class SavedCameraTour(BaseModel):
    """One camera tour kept in the plan, in the plan file's own shape (#737)."""

    name: str = Field(description="The tour's name; names ignore case.")
    motion: Literal["orbit", "path", "hold"] = Field(
        description="'orbit' (see orbit), 'path' (through keys, in order) or 'hold' (one "
        "still camera, see held)."
    )
    keys: list[TourCameraKey] = Field(
        default_factory=list,
        description="The camera keys of a 'path' tour; kept, unused, by the other motions.",
    )
    closed: bool = Field(default=False, description="A path returns to its first key.")
    orbit: TourOrbit | None = Field(default=None, description="The orbit of an 'orbit' tour.")
    held: TourCameraKey | None = Field(default=None, description="The camera of a 'hold' tour.")
    date_range: list[str] | None = Field(
        default=None,
        description="A time-lapse over the year: [first, last] as 'YYYY-MM-DD', or null.",
    )
    time_range: list[str] | None = Field(
        default=None,
        description="A time-lapse over one day: [from, to] as 'HH:MM', or null. Not with "
        "date_range.",
    )
    duration_s: float = Field(description="Length in seconds, 1 to 600.")
    fps: int = Field(description="Frames per second: 24, 25, 30, 50 or 60.")
    size: list[int] = Field(
        description="Picture size [width, height]: [1280, 720], [1920, 1080], [2560, 1440] "
        "or [3840, 2160].",
        min_length=2, max_length=2,
    )


class CameraTourList(BaseModel):
    """The camera tours kept in the plan (list_camera_tours)."""

    tours: list[SavedCameraTour] = Field(description="The tours, in the order they were saved.")
    max_tours: int = Field(description="The most tours a plan keeps.")


class CameraTourChange(BaseModel):
    """Outcome of save_camera_tour, rename_camera_tour or delete_camera_tour."""

    action: Literal["save_camera_tour", "rename_camera_tour", "delete_camera_tour"] = Field(
        description="The tool that ran."
    )
    undo_description: str = Field(
        description="The label of the ONE undo step the call pushed (in English)."
    )
    name: str = Field(description="The tour's name as it is kept now (deleted: as it was).")
    previous_name: str | None = Field(
        default=None, description="rename_camera_tour: the name before; else null."
    )
    replaced: bool | None = Field(
        default=None,
        description="save_camera_tour: true when a tour of that name was replaced; else null.",
    )
    tour: SavedCameraTour | None = Field(
        default=None, description="save_camera_tour: the tour as kept; else null."
    )
