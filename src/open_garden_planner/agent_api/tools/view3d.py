"""Agent API tools: remote control of the 3D workspace, photos and camera tours (#835).

Workspace tools, one operation each (``ui/operations/view3d.py``): the state, the mode, the
camera, the walk, the analysis switches, the years ahead, the weather, photo mode, a saved
photo, a recorded tour and its cancel. None is an undo step: they change what the 3D view
shows, or write a file. Four more read and edit the camera tours KEPT IN THE PLAN (#826):
``list_camera_tours`` and three writes that are one undo step each. Every model is a module-level name because the SDK evaluates a
tool's annotations with this module's globals.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import anyio
from pydantic import StrictBool, StrictFloat

from open_garden_planner.agent_api.registry import doc_values
from open_garden_planner.core.agent.schema_view3d import (
    CameraPoseChanged,
    CameraTourChange,
    CameraTourList,
    PhotoSaved,
    ThreeDChange,
    ThreeDState,
    TourCameraKey,
    TourOrbit,
    TourStarted,
    WalkPitchChanged,
)
from open_garden_planner.services.agent.paths import write_path_rule

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the 3D workspace tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="view")
    async def get_3d_state() -> ThreeDState:
        """Read the 3D workspace: its mode, whether a picture can be taken, every switch.

        Reports the mode (plan, 3d, split) and whether the Garden Plan tab is in front,
        the 3D engine's state, whether a picture can be taken now and, if not, the
        blocker code and its sentence (not_open, warming_up, recording, unavailable);
        walking and the eye height; the ground overlay, sun path, day sweep and cutaway;
        the plan date, the start date and the years ahead; the weather and wildlife; photo
        mode and its settings; and whether a camera tour is running with its progress and,
        once over, how the last one ended. Read-only; it never starts the 3D view, and a
        value that needs the running engine is null until it runs.

        After set_workspace_mode the engine takes seconds to start: poll this until
        engine_state is 'running' and picture_ready is true. After record_3d_tour poll it
        until recording is false: last_recording then says how it ended.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("get_3d_state"))
        return ThreeDState(**result)

    @r.tool(effect="read", gate="open", toolset="view")
    async def list_camera_tours() -> CameraTourList:
        """List the camera tours kept in the plan (the Camera Tour dialog's saved tours).

        Each tour has its name, its motion ('orbit', 'path' or 'hold') with the keys,
        orbit or held camera it flies, whether a path is closed, an optional time-lapse
        range (date_range over the year or time_range over a day), its duration, frame
        rate and picture size. Positions are scene centimetres: east, north (+y), height.
        Change one with save_camera_tour (replace=true), rename_camera_tour or
        delete_camera_tour. Reading needs no 3D view.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("list_camera_tours"))
        return CameraTourList(**result)

    if r.writes_active:

        @r.tool(effect="view", gate="write_token", toolset="view",
                additive=False, idempotent=True)
        async def set_workspace_mode(mode: Literal["plan", "3d", "split"]) -> ThreeDChange:
            """Switch the workspace between plan, 3D and split view, as View > Workspace.

            Also brings the Garden Plan tab to the front (the 3D view lives in it), as the
            menu does: with another tab in front every picture is refused as not_open. The
            3D engine starts the first time 3d or split is chosen and takes a few seconds:
            the result reports engine_state, and you must poll get_3d_state until it is
            'running' and picture_ready is true before using the other 3D tools. Not an
            undo step: it changes what is shown, not the plan.

            Fails if mode is unknown, if the workspace is already in that mode with the
            Garden Plan tab in front (nothing to change), or while a camera tour is being
            recorded (wait, or cancel_3d_recording).

            Args:
                mode: 'plan' (the plan only), '3d' (the 3D view only) or 'split' (both).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_workspace_mode", mode=mode)
            )
            return ThreeDChange(**result)

        @r.tool(effect="view", gate="write_token", toolset="view",
                additive=False, idempotent=True)
        async def reset_3d_view() -> ThreeDChange:
            """Frame the whole plan again in the 3D view, as View > Workspace > Reset 3D View.

            The camera glides to the view that shows the whole garden; walk mode, if on,
            is left. Not an undo step.

            Fails with the blocker's sentence (not_open, warming_up, unavailable) when the
            3D view is not running and showing: open it with set_workspace_mode first and
            wait for get_3d_state's picture_ready. Fails while a camera tour is recorded.
            """
            result = await anyio.to_thread.run_sync(lambda: providers.call("reset_3d_view"))
            return ThreeDChange(**result)

        @r.tool(effect="view", gate="write_token", toolset="view",
                additive=False, idempotent=True)
        async def set_3d_camera(
            target_x_cm: float | None = None,
            target_y_cm: float | None = None,
            distance_cm: float | None = None,
            azimuth_deg: float | None = None,
            elevation_deg: float | None = None,
            eye_x_cm: float | None = None,
            eye_y_cm: float | None = None,
            heading_deg: float | None = None,
        ) -> CameraPoseChanged:
            """Move the live 3D camera (orbit pose or walk-mode position/heading).

            Pass any subset of orbit parameters (target_x_cm, target_y_cm, distance_cm,
            azimuth_deg, elevation_deg) while in orbit mode, OR walk parameters
            (eye_x_cm, eye_y_cm, heading_deg) while in walk mode; omitted fields stay
            unchanged. Returns the clamped pose now shown so a following save_3d_photo
            frames that exact view. Not an undo step.

            Fails if the 3D view is not running and showing, while a recording runs,
            when nothing is given, when orbit and walk parameters are mixed or do not
            match the active mode, or when a value is out of range or not finite.

            Args:
                target_x_cm: Orbit look-at east coordinate in scene cm.
                target_y_cm: Orbit look-at north coordinate in scene cm.
                distance_cm: Orbit camera distance in cm (50 to 60000).
                azimuth_deg: Orbit compass yaw in degrees (0 = north, 90 = east).
                elevation_deg: Orbit downward tilt in degrees (5 to 89).
                eye_x_cm: Walk-mode eye east coordinate in scene cm.
                eye_y_cm: Walk-mode eye north coordinate in scene cm.
                heading_deg: Walk-mode compass heading in degrees (0 = north, 90 = east).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_3d_camera",
                    target_x_cm=target_x_cm,
                    target_y_cm=target_y_cm,
                    distance_cm=distance_cm,
                    azimuth_deg=azimuth_deg,
                    elevation_deg=elevation_deg,
                    eye_x_cm=eye_x_cm,
                    eye_y_cm=eye_y_cm,
                    heading_deg=heading_deg,
                )
            )
            return CameraPoseChanged(**result)

        @r.tool(effect="view", gate="write_token", toolset="view",
                additive=False, idempotent=True)
        async def set_3d_walk_pitch(pitch_deg: StrictFloat) -> WalkPitchChanged:
            """Look up or down while walking, as with a vertical drag in the 3D view.

            Call set_3d_walk(on=true) first. Keeps the heading and eye position and
            returns the resulting pitch. Changes only the view, with no undo step.
            Refused when the view is unavailable, during recording, outside walk mode,
            or if the angle is unchanged, non-finite or out of range.

            Args:
                pitch_deg: Absolute degrees from -80 (down) to 80 (up). Zero is level.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_3d_walk_pitch", pitch_deg=pitch_deg)
            )
            return WalkPitchChanged(**result)

        @r.tool(effect="view", gate="write_token", toolset="view",
                additive=False, idempotent=True)
        async def set_3d_walk(on: StrictBool, eye_height_cm: float | None = None) -> ThreeDChange:
            """Walk through the garden at eye height in the 3D view, or stop walking.

            Walk mode puts the camera on the ground where the orbit camera looks. The eye
            height is the adult's 165 cm, a smaller adult's 150 cm or a child's 110 cm;
            giving it changes the height for this and the next walk. Not an undo step.

            Fails if the 3D view is not running and showing (the blocker's sentence), if
            there is no free ground to stand on, if the eye height is not one of the three,
            if nothing would change, or while a camera tour is recorded.

            Args:
                on: True to start walking, False to stop.
                eye_height_cm: Optional: 165, 150 or 110.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_3d_walk", on=on, eye_height_cm=eye_height_cm)
            )
            return ThreeDChange(**result)

        @r.tool(effect="view", gate="write_token", toolset="view",
                additive=False, idempotent=True)
        async def set_3d_analysis(
            ground_overlay: Literal["none", "shadows", "sun_hours"] | None = None,
            sun_path: StrictBool | None = None,
            sweep_day: StrictBool | None = None,
            cutaway: StrictBool | None = None,
        ) -> ThreeDChange:
            """Switch the 3D view's analysis layers, as the pane's Analyze menu.

            Give any of the four; the others stay as they are. ground_overlay lays the
            plan's 2D shadows or its hours-of-sun map on the 3D ground. sun_path shows the
            sun's paths and a compass. cutaway takes the roofs off. sweep_day plays the
            plan date from sunrise to sunset: it lays the hours-of-sun map on the ground
            and MOVES THE PLAN'S TIME OF DAY (the sun clock) while it plays, putting it
            back when it ends or is switched off. Choosing 'sun_hours' (or a sweep) also
            switches on the app's shared Hours of Sun map, as the menu does; leaving the
            overlay or the sweep keeps that map on (the plan's own 2D map): turn it off with
            set_sun_clock(hours_of_sun_map=false). Not an undo step.

            Fails if nothing is given, if a value is unknown, if sweep_day is asked
            together with ground_overlay 'none' or 'shadows' (a sweep always shows the
            hours of sun), if there is no daylight to sweep or the garden has no location,
            if every switch is already as asked, if the 3D view is not running and showing
            (the blocker's sentence), or while a camera tour is recorded.

            Args:
                ground_overlay: 'none', 'shadows' or 'sun_hours'.
                sun_path: True to show the sun path and compass, False to hide them.
                sweep_day: True to start the day sweep, False to stop it.
                cutaway: True to hide the roofs, False to show them.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_3d_analysis", ground_overlay=ground_overlay, sun_path=sun_path,
                    sweep_day=sweep_day, cutaway=cutaway)
            )
            return ThreeDChange(**result)

        @r.tool(effect="view", gate="write_token", toolset="view",
                additive=False, idempotent=False)
        async def set_3d_years_ahead(years: Literal[0, 1, 3, 10]) -> ThreeDChange:
            """Look 1, 3 or 10 years ahead in the 3D view, or go back to the start date.

            THIS MOVES THE APP'S SUN CLOCK DATE: the plan date everywhere (the planting
            calendar, the sun study, other views) becomes the date that many years later,
            and plants grow to that age. Each call adds to the CURRENT plan date, so
            years=1 twice is two years ahead; years=0 returns to the date before the first
            jump. Any other change of the plan date since (set_sun_clock, the user's sun
            toolbar, the year animation) ends the jump: there is nothing to return to then.
            A jump that would pass the clock's latest year, 2999, stops in 2999, as the
            pane's +1/+3/+10 entries do; the result says so (clamped). A jump stops the sun
            toolbar's running year animation (a day animation plays on). The view may show
            a before and after comparison. Not an undo step: use years=0, or set the plan
            date.

            Fails if years is not 0, 1, 3 or 10, if years is 0 and the date has not been
            moved by a jump (or the date changed since), if the date is already in 2999
            and cannot move further ahead, if the 3D view
            is not running and showing (the blocker's sentence), or while a camera tour is
            recorded.

            Args:
                years: 1, 3 or 10 to jump ahead; 0 to return to the start date.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_3d_years_ahead", years=years)
            )
            return ThreeDChange(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="view",
                additive=False, idempotent=True)
        async def set_3d_weather(
            weather: Literal["clear", "partly_cloudy", "overcast", "rain", "snow", "today"]
            | None = None,
            wildlife: StrictBool | None = None,
        ) -> ThreeDChange:
            """Choose the 3D view's weather and whether wildlife shows, as the Weather menu.

            'today' follows the forecast while the plan date is today and is a clear sky
            on any other date. A concrete weather is also kept with the plan (as the menu
            always did: the plan counts as changed and the weather is saved with it); it is
            not an undo step. wildlife switches butterflies, fireflies and falling leaves.
            It needs no running 3D view: the choice is stored and applied when it runs.

            Fails if neither is given, if weather is unknown, if both are already as asked,
            or while a camera tour is recorded.

            Args:
                weather: 'clear', 'partly_cloudy', 'overcast', 'rain', 'snow' or 'today'.
                wildlife: True to show wildlife and falling leaves, False to hide them.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_3d_weather", weather=weather, wildlife=wildlife)
            )
            return ThreeDChange(**result)

        @r.tool(effect="view", gate="write_token", toolset="view",
                additive=False, idempotent=True)
        async def set_3d_photo_mode(
            on: StrictBool,
            exposure_ev: float | None = None,
            vignette: float | None = None,
            grade: Literal["none", "golden", "crisp", "cool", "film", "mono"] | None = None,
            blur: float | None = None,
        ) -> ThreeDChange:
            """Turn photo mode on or off and set how its pictures are developed.

            Photo mode changes how a picture is developed, never what stands in the
            garden. The settings given are kept (also with photo mode off, for next time);
            the others stay. A blur above 0 focuses on what the camera looks at (the
            owner can click the view to choose the point). save_3d_photo develops its
            picture with these settings while photo mode is on. Not an undo step.

            Fails if the 3D view is not running and showing (the blocker's sentence), if a
            value is out of range or the grade unknown, or while a camera tour is
            recorded.

            Args:
                on: True for photo mode, False to leave it.
                exposure_ev: Brightness in stops, -2 to 1.5 (0 is as the view).
                vignette: Darkened corners, 0 to 1.
                grade: Colour grade: 'none', 'golden', 'crisp', 'cool', 'film' or 'mono'.
                blur: Out-of-focus background, 0 to 1.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_3d_photo_mode", on=on, exposure_ev=exposure_ev, vignette=vignette,
                    grade=grade, blur=blur)
            )
            return ThreeDChange(**result)

        @r.tool(effect="file", gate="write_token", toolset="view",
                additive=False, idempotent=True, paths=("file_path",))
        @doc_values(path_rule=write_path_rule(".png, .jpg or .jpeg"))
        async def save_3d_photo(
            file_path: str | None = None,
            size: Literal["window", "1080p", "1440p", "4k"] = "4k",
        ) -> PhotoSaved:
            """Save a picture of the 3D view to a file, as photo mode's Save Photo.

            The picture is the owner's current view at the plan's date and time, in the
            view's weather, developed with photo mode's settings while photo mode is on
            (set_3d_photo_mode). It never moves the camera. Not an undo step: it writes
            a file. A 4K picture needs graphics memory: if there is not enough it is
            saved smaller and size_saved says so. Unlike render_3d_view this needs the
            owner's own 3D view open and showing.

            Fails with the blocker's sentence (not_open, warming_up, recording,
            unavailable, memory, device_lost) when no picture can be taken, if size is
            unknown, if the folder of file_path does not exist, or if the picture is
            rendered but the file cannot be written (write_failed).

            Args:
                file_path: Optional destination; .png, .jpg or .jpeg (any other suffix
                    becomes .png). Omit for a default name next to the open plan (or in
                    the Documents folder). {path_rule}
                size: '4k' (3840x2160, default), '1440p', '1080p' or 'window' (the size
                    of the 3D pane in device pixels).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("save_3d_photo", file_path=file_path, size=size)
            )
            return PhotoSaved(**result)

        @r.tool(effect="file", gate="write_token", toolset="view",
                additive=False, idempotent=False, paths=("file_path",))
        @doc_values(path_rule=write_path_rule(".mp4"))
        async def record_3d_tour(
            file_path: str | None = None,
            format: Literal["mp4", "png"] = "mp4",
            motion: Literal["orbit", "path", "hold", "held"] = "orbit",
            keys: list[TourCameraKey] | None = None,
            duration_s: float | None = None,
            fps: Literal[24, 25, 30, 50, 60] = 30,
            size: Literal["1280x720", "1920x1080", "2560x1440", "3840x2160"] = "1920x1080",
            turns: float = 1.0,
            clockwise: StrictBool = True,
            closed: StrictBool = False,
            tour_name: str | None = None,
            time_lapse_start: str | None = None,
            time_lapse_end: str | None = None,
            quality: Literal["standard", "best"] = "standard",
        ) -> TourStarted:
            """Start recording a camera tour of the 3D view to a video or PNG frames.

            RETURNS AT ONCE with 'started': the recording runs in the background, from
            seconds to many minutes. Poll get_3d_state: frames_done / frames_total show the
            progress, and recording false with last_recording says how it ended
            (cancel_3d_recording stops it). While it runs the plan's date and the camera
            are driven by the recording and every other 3D tool is refused.

            Pass ``tour_name`` (from list_camera_tours) to record a saved camera tour
            exactly as the Camera Tour dialog does, including its motion, duration, fps,
            size and time-lapse date/time range (mutually exclusive with ``keys`` and
            ``time_lapse_start``/``time_lapse_end``). Otherwise, pass
            ``time_lapse_start`` and ``time_lapse_end`` (both ISO dates ``YYYY-MM-DD``
            or both ISO times ``HH:MM``) to record a seasonal or day time-lapse, and
            ``quality`` ('standard' or 'best') for MP4 encoding quality.
            motion 'orbit' circles a point on the ground (one key or the owner's view;
            turns and clockwise shape it); motion 'path' flies through two or more keys
            in order (closed returns to the first); motion 'hold' (or legacy 'held')
            keeps one camera still (one key, or the owner's view). Positions are scene
            centimetres: east, north (+y), height.

            An mp4 file_path is a file; for 'png' it is a FOLDER (created, and refused
            when it already holds another tour's frames), so the suffix and overwrite
            clauses below do not apply to it. {path_rule} Not an undo step. Unless a
            saved tour or time_lapse_start/end specifies a time-lapse range, the video
            is rendered at the plan's date, time and weather as they are.

            Fails with the blocker's sentence (not_open, warming_up, unavailable, memory)
            when the 3D view cannot render now, if a recording already runs, if tour_name
            is unknown or combined with keys/time-lapse, if time_lapse_start/end is
            malformed or reversed, if quality is unknown, if a value is outside its
            limits (duration_s 1 to 600, turns 0.25 to 4, fps and size as listed), if the
            keys do not fit the motion, if an orbit's target is not on the ground, if
            file_path is empty, if no file can be written in the folder (protected or
            read-only: checked before it starts), if the MP4 encoder cannot start (use
            'png'), or while the fullscreen preview is on (it hides the recording's
            notice and Cancel from the user; leave it with
            set_view_state(fullscreen_preview=false) first).

            Args:
                file_path: Optional output path or folder; omit for a default name next to
                    the plan.
                format: 'mp4' (video) or 'png' (a numbered frame per picture).
                motion: 'orbit', 'path', 'hold' (or 'held'). Ignored when tour_name is set.
                keys: Camera keys, each {eye: [e, n, h], target: [e, n, h], fov_deg}.
                duration_s: Length in seconds, 1 to 600. Default: 30 s per turn for an
                    orbit, 12 s otherwise.
                fps: Frames per second.
                size: Picture size in pixels.
                turns: Orbit turns, 0.25 to 4 (orbit only).
                clockwise: Orbit direction (orbit only).
                closed: A path returns to its first key (path only).
                tour_name: Optional saved camera tour name (from list_camera_tours);
                    mutually exclusive with keys and time_lapse_start/end.
                time_lapse_start: Optional ISO start date (YYYY-MM-DD) or time (HH:MM).
                time_lapse_end: Optional ISO end date (YYYY-MM-DD) or time (HH:MM),
                    strictly after time_lapse_start.
                quality: MP4 encoding quality: 'standard' (default) or 'best'.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "record_3d_tour", file_path=file_path, format=format, motion=motion,
                    keys=None if keys is None else [key.model_dump() for key in keys],
                    duration_s=duration_s, fps=fps, size=size, turns=turns,
                    clockwise=clockwise, closed=closed, tour_name=tour_name,
                    time_lapse_start=time_lapse_start, time_lapse_end=time_lapse_end,
                    quality=quality)
            )
            return TourStarted(**result)

        @r.tool(effect="view", gate="write_token", toolset="view",
                additive=False, idempotent=True)
        async def cancel_3d_recording() -> ThreeDChange:
            """Stop the camera tour that is being recorded.

            The recording stops at its next frame; get_3d_state reports recording false
            and last_recording 'cancelled' when it has. An MP4 recording leaves no file
            (the unfinished video is removed); a PNG recording keeps the frames written so
            far in its folder. Not an undo step.

            Fails if no tour is being recorded, or if its last frame is already out and
            the file is closing (it then finishes; get_3d_state says how it ended).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("cancel_3d_recording")
            )
            return ThreeDChange(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="view",
                additive=False, idempotent=True)
        async def save_camera_tour(
            name: str,
            motion: Literal["orbit", "path", "hold"],
            duration_s: float = 12.0,
            fps: Literal[24, 25, 30, 50, 60] = 30,
            size: list[int] | None = None,
            keys: list[TourCameraKey] | None = None,
            closed: StrictBool = False,
            orbit: TourOrbit | None = None,
            held: TourCameraKey | None = None,
            date_range: list[str] | None = None,
            time_range: list[str] | None = None,
            replace: StrictBool = False,
        ) -> CameraTourChange:
            """Keep a camera tour in the plan under a name (one undoable step).

            The same as Save Tour / Save Tour As in the Camera Tour dialog: the plan file
            keeps the tour, and the dialog offers it under 'Tours in This Plan'. The
            parameters are the fields list_camera_tours returns, so a listed tour can be
            changed and saved back. Positions are scene centimetres: east, north (+y),
            height. motion 'path' flies through two or more keys in order (closed returns
            to the first); 'orbit' needs orbit (the ground point circled, the start
            distance, yaw and pitch, turns, clockwise, ease); 'hold' needs held (one still
            camera). date_range ['YYYY-MM-DD', 'YYYY-MM-DD'] makes a time-lapse over the
            year, time_range ['HH:MM', 'HH:MM'] one over a day (not both). Nothing of the 3D
            view is needed; to make a video, pass the tour's camera to record_3d_tour (it
            names a held camera motion 'held' and takes an orbit as one key, eye and ground
            target, and records the plan's date and time as they are). One Ctrl+Z restores
            the plan's tours as they were.

            Fails, with nothing changed, if a value is outside its limits (a name of 1 to
            60 characters, duration_s 1 to 600, turns 0.25 to 4 with two decimals at most,
            the fps and size listed, a key's eye and target apart and within 10 km), if the
            keys, orbit or held do not fit the motion, if the plan already has a tour of
            that name (names ignore case) and replace is false, if the plan already keeps
            50 tours, or if it already keeps exactly this tour.

            Args:
                name: The tour's name; a tour of the same name is replaced only with
                    replace=true.
                motion: 'orbit', 'path' or 'hold'.
                duration_s: Length in seconds, 1 to 600; default 12.
                fps: Frames per second.
                size: Picture size [width, height]; default [1920, 1080].
                keys: Camera keys {eye, target, fov_deg} of a 'path' tour.
                closed: A path returns to its first key.
                orbit: The orbit of an 'orbit' tour.
                held: The camera {eye, target, fov_deg} of a 'hold' tour.
                date_range: First and last day of a year time-lapse, 'YYYY-MM-DD'.
                time_range: Start and end time of a day time-lapse, 'HH:MM'.
                replace: Replace a tour the plan has under this name.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "save_camera_tour", name=name, motion=motion,
                    keys=None if keys is None else [key.model_dump() for key in keys],
                    held=None if held is None else held.model_dump(),
                    orbit=None if orbit is None else orbit.model_dump(),
                    closed=closed, date_range=date_range, time_range=time_range,
                    duration_s=duration_s, fps=fps, size=size, replace=replace)
            )
            return CameraTourChange(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="view",
                additive=False, idempotent=True)
        async def rename_camera_tour(name: str, new_name: str) -> CameraTourChange:
            """Rename a camera tour kept in the plan (one undoable step).

            The same as Rename... in the Camera Tour dialog. Names ignore case when a tour
            is looked up, and a change of case alone is a rename. One Ctrl+Z restores the
            old name.

            Fails, with nothing changed, if the plan has no tour named name (see
            list_camera_tours), if new_name is empty after cleaning (one line, at most 60
            characters), if it is the tour's name already, or if another tour has it.

            Args:
                name: The tour's current name.
                new_name: Its new name.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("rename_camera_tour", name=name, new_name=new_name)
            )
            return CameraTourChange(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="view",
                additive=False, idempotent=True)
        async def delete_camera_tour(name: str) -> CameraTourChange:
            """Remove a camera tour from the plan (one undoable step).

            The same as Delete in the Camera Tour dialog. Names ignore case. One Ctrl+Z
            brings the tour back in its place. A video already recorded from it is not
            touched.

            Fails, with nothing changed, if the plan has no tour of that name (see
            list_camera_tours).

            Args:
                name: The tour's name.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("delete_camera_tour", name=name)
            )
            return CameraTourChange(**result)
