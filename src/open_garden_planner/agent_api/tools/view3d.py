"""Agent API tools: remote control of the 3D workspace, photos and camera tours (#835).

Eleven tools, one operation each (``ui/operations/view3d.py``): the state, the mode, the
camera, the walk, the analysis switches, the years ahead, the weather, photo mode, a saved
photo, a recorded tour and its cancel. None is an undo step: they change what the 3D view
shows, or write a file. Every model is a module-level name because the SDK evaluates a
tool's annotations with this module's globals.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import anyio
from pydantic import StrictBool

from open_garden_planner.core.agent.schema_view3d import (
    PhotoSaved,
    ThreeDChange,
    ThreeDState,
    TourCameraKey,
    TourStarted,
)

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
                additive=False, idempotent=True)
        async def save_3d_photo(
            file_path: str | None = None,
            size: Literal["window", "1080p", "1440p", "4k"] = "4k",
        ) -> PhotoSaved:
            """Save a picture of the 3D view to a file, as photo mode's Save Photo.

            The picture is the owner's current view at the plan's date and time, in the
            view's weather, developed with photo mode's settings while photo mode is on
            (set_3d_photo_mode). It never moves the camera. An existing file at the path
            is replaced. Not an undo step: it writes a file. A 4K picture needs graphics
            memory: if there is not enough it is saved smaller and size_saved says so.
            Unlike render_3d_view this needs the owner's own 3D view open and showing.

            Fails with the blocker's sentence (not_open, warming_up, recording,
            unavailable, memory, device_lost) when no picture can be taken, if size is
            unknown, or if the folder of file_path does not exist.

            Args:
                file_path: Optional destination; .png, .jpg or .jpeg (else .png), a
                    relative path is taken next to the open plan. Omit for a default name
                    there (or in the Documents folder).
                size: '4k' (3840x2160, default), '1440p', '1080p' or 'window' (the size
                    of the 3D pane in device pixels).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("save_3d_photo", file_path=file_path, size=size)
            )
            return PhotoSaved(**result)

        @r.tool(effect="file", gate="write_token", toolset="view",
                additive=False, idempotent=False)
        async def record_3d_tour(
            file_path: str | None = None,
            format: Literal["mp4", "png"] = "mp4",
            motion: Literal["orbit", "path", "held"] = "orbit",
            keys: list[TourCameraKey] | None = None,
            duration_s: float | None = None,
            fps: Literal[24, 25, 30, 50, 60] = 30,
            size: Literal["1280x720", "1920x1080", "2560x1440", "3840x2160"] = "1920x1080",
            turns: float = 1.0,
            clockwise: StrictBool = True,
            closed: StrictBool = False,
        ) -> TourStarted:
            """Start recording a camera tour of the 3D view to a video or PNG frames.

            RETURNS AT ONCE with 'started': the recording runs in the background, from
            seconds to many minutes. Poll get_3d_state: frames_done / frames_total show the
            progress, and recording false with last_recording says how it ended
            (cancel_3d_recording stops it). While it runs the plan's date and the camera
            are driven by the recording and every other 3D tool is refused.

            motion 'orbit' circles a point on the ground: give ONE key whose eye is where
            the camera starts and whose target is the point circled (its height 0); turns
            and clockwise shape it. With no keys it orbits what the owner's view looks at.
            motion 'path' flies a smooth path through two or more keys in order (closed
            returns to the first). motion 'held' keeps one camera still (one key, or the
            owner's view). Positions are scene centimetres: east, north (+y), height.

            An mp4 file_path gets the .mp4 suffix and replaces an existing file; for
            'png' it is a FOLDER (created, and refused when it already holds another
            tour's frames). A relative path is taken next to the open plan. Not an undo
            step. The video is rendered at the plan's date, time and weather as they are.

            Fails with the blocker's sentence (not_open, warming_up, unavailable, memory)
            when the 3D view cannot render now, if a recording already runs, if a value is
            outside its limits (duration_s 1 to 600, turns 0.25 to 4, fps and size as
            listed), if the keys do not fit the motion, if an orbit's target is not on the
            ground, if file_path is empty, if no file can be written in the folder
            (protected or read-only: checked before it starts), if the MP4 encoder cannot
            start (use 'png'), or
            while the fullscreen preview is on (it hides the recording's notice and Cancel
            from the user; leave it with set_view_state(fullscreen_preview=false) first).

            Args:
                file_path: Optional output path or folder; omit for a default name next to
                    the plan.
                format: 'mp4' (video) or 'png' (a numbered frame per picture).
                motion: 'orbit', 'path' or 'held'.
                keys: Camera keys, each {eye: [e, n, h], target: [e, n, h], fov_deg}.
                duration_s: Length in seconds, 1 to 600. Default: 30 s per turn for an
                    orbit, 12 s otherwise.
                fps: Frames per second.
                size: Picture size in pixels.
                turns: Orbit turns, 0.25 to 4 (orbit only).
                clockwise: Orbit direction (orbit only).
                closed: A path returns to its first key (path only).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "record_3d_tour", file_path=file_path, format=format, motion=motion,
                    keys=None if keys is None else [key.model_dump() for key in keys],
                    duration_s=duration_s, fps=fps, size=size, turns=turns,
                    clockwise=clockwise, closed=closed)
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
