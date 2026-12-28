"""Agent API tools: the plan's own settings (#833, ADR-084).

The garden location, the canvas size, the ruler guides, the background images, the
seasons and the two permaculture switches. Every write calls the SAME operation the
matching menu entry, dialog or panel runs (``ui/operations/plan_setup.py``): one undo step
per call, except ``create_season``, which writes a file and says so.

The satellite background (a network request) is not here (#834).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio
from pydantic import StrictFloat

from open_garden_planner.agent_api.registry import doc_values
from open_garden_planner.core.agent.setup_schema import (
    BackgroundImageList,
    GardenLocationResult,
    Guide,
    GuideList,
    NorthOrientation,
    NorthOrientationResult,
    PermacultureAutoAssignState,
    SeasonList,
    SetupWriteResult,
    SurroundingsResult,
)
from open_garden_planner.services.agent.paths import read_path_rule

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the plan-setup tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="core")
    async def get_surroundings() -> SurroundingsResult:
        """Read the surrounding surface and height of the plot above it in cm.

        A new plan has meadow at plan level (0 cm). This height is independent of
        the site's altitude above sea level. Change both parts with set_surroundings.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("get_surroundings"))
        return SurroundingsResult(**result)

    @r.tool(effect="read", gate="open", toolset="garden")
    async def get_garden_location() -> GardenLocationResult:
        """Read the plan's garden location: coordinates, elevation, frost dates, hardiness zone.

        The frost dates ('MM-DD') anchor the planting calendar and the task generator;
        the coordinates place the sun in the sun study and the 3D view. 'location' is
        null when the plan has none: set it with set_garden_location.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("get_garden_location"))
        return GardenLocationResult(**result)

    @r.tool(effect="read", gate="open", toolset="garden")
    async def get_north_orientation() -> NorthOrientation:
        """Read where true north lies on the plan, as an angle from plan-up.

        north_angle_deg is degrees CLOCKWISE from plan-up (the top of the drawing, scene
        +y): 0 means north is up (the default), 90 means true north points to the
        drawing's right (east on the sheet). The drawing itself is never rotated; the
        sun, the shade map, the 3D light and the PDF report's north arrow use this
        angle. Change it with set_north_orientation.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("get_north_orientation"))
        return NorthOrientation(**result)

    @r.tool(effect="read", gate="open", toolset="cad")
    async def list_guides() -> GuideList:
        """List the plan's ruler guides (the blue lines dragged out of the rulers).

        Each guide has an orientation and a position_cm in the scene frame: a
        'horizontal' guide is a line of constant y (position_cm is a y value, north
        positive, 0 at the south edge), a 'vertical' guide a line of constant x (east
        positive, 0 at the west edge). Whether guides are shown is a view setting and is
        not part of this list. Replace the whole list with set_guides.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("list_guides"))
        return GuideList(**result)

    @r.tool(effect="read", gate="open", toolset="garden")
    async def get_permaculture_auto_assign() -> PermacultureAutoAssignState:
        """Read whether automatic food-forest layer assignment is enabled on the plan.

        Returns the current state of the Layers panel's permaculture auto-assign switch
        changed by set_permaculture_auto_assign.
        """
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("get_permaculture_auto_assign")
        )
        return PermacultureAutoAssignState(**result)

    if r.writes_active:

        @r.tool(effect="read", gate="write_token", toolset="garden")
        async def list_seasons() -> SeasonList:
            """List this plan's season year and the seasons linked to it.

            A season is a separate plan file for another year, linked from the saved plan
            (File > Manage Seasons). Each linked season has its year, the stored link, the
            resolved file path and whether that file exists. To work in another season, open
            its file with open_plan; create_season makes a new one.

            Needs the write token: the result holds file paths on this computer.
            """
            result = await anyio.to_thread.run_sync(lambda: providers.call("list_seasons"))
            return SeasonList(**result)

        @r.tool(effect="read", gate="write_token", toolset="core")
        async def list_background_images() -> BackgroundImageList:
            """List the plan's background images (a site photo or a scanned plan under the drawing).

            Each image has its image_id (the id the background-image tools take; the object
            tools do not see these images), its south-west corner x_cm/y_cm and size
            width_cm/height_cm in scene centimetres (y north), opacity (0 to 1), whether it
            is locked against dragging, and scale_factor (image pixels per cm; 1.0 until
            calibrated). Images are listed bottom first.

            Needs the write token: file_name names a file on this computer.
            """
            result = await anyio.to_thread.run_sync(lambda: providers.call("list_background_images"))
            return BackgroundImageList(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def set_garden_location(
            latitude: float,
            longitude: float,
            elevation_m: float | None = None,
            last_spring_frost: str | None = None,
            first_fall_frost: str | None = None,
            hardiness_zone: str | None = None,
            timezone: str | None = None,
            region: str | None = None,
            region_source: str | None = None,
        ) -> SetupWriteResult:
            """Set the plan's garden location (one undoable step).

            The same as File > Set Garden Location: it REPLACES the whole location, so a
            value left out is not kept from the old one (read get_garden_location first
            to change one field). The sun, the planting calendar and the tasks follow the
            change, and one Ctrl+Z restores the previous location.

            Frost dates are 'MM-DD' text (for example '05-10'); '02-29' is accepted.
            timezone is an IANA name such as 'Europe/Berlin'; leave it out and the plan
            follows the computer's zone. region is the advisory plant region id (for
            example 'arizona_lower_desert'); when both region and region_source are left
            out a narrow coordinate match stores region_source 'derived', and
            region_source 'unset' stores no region. details.location reports what is
            stored.

            Fails if latitude is outside -90..90 or longitude outside -180..180, if
            elevation_m is outside -9998..9000, if a frost date is not a real calendar
            date, if timezone is unknown, if region is not a known id, if region_source is
            not 'derived', 'user' or 'unset', or if the plan already has exactly that
            location.

            Args:
                latitude: Degrees, north positive.
                longitude: Degrees, east positive.
                elevation_m: Metres above sea level; leave out when not known.
                last_spring_frost: Average last spring frost, 'MM-DD'.
                first_fall_frost: Average first fall frost, 'MM-DD'.
                hardiness_zone: Hardiness zone label such as '7b'.
                timezone: IANA time zone name.
                region: Advisory plant region id, or leave out to derive.
                region_source: 'derived', 'user' or 'unset'.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_garden_location",
                    latitude=latitude,
                    longitude=longitude,
                    elevation_m=elevation_m,
                    last_spring_frost=last_spring_frost,
                    first_fall_frost=first_fall_frost,
                    hardiness_zone=hardiness_zone,
                    timezone=timezone,
                    region=region,
                    region_source=region_source,
                )
            )
            return SetupWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def clear_garden_location() -> SetupWriteResult:
            """Remove the plan's garden location (one undoable step).

            Without a location the planting calendar has no frost dates and the sun study
            has no place. One Ctrl+Z brings the location back.

            Fails if the plan has no location.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("clear_garden_location")
            )
            return SetupWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def set_north_orientation(angle_deg: float) -> NorthOrientationResult:
            """Set where true north lies on the plan (one undoable step).

            The same as File > Set North Orientation. angle_deg is degrees CLOCKWISE from
            plan-up (the top of the drawing, scene +y): 0 = north is up, 90 = north points
            to the drawing's right, 270 = to its left. Any finite number is taken and kept
            from 0 to under 360 (-90 is stored as 270). Nothing on the plan moves or turns:
            the sun position, the shadows, the shade map, the 3D light and the PDF north
            arrow follow the new angle. One Ctrl+Z restores the previous angle.

            Fails if angle_deg is not a finite number, or if north already lies at that
            angle (read it with get_north_orientation).

            Args:
                angle_deg: True north, degrees clockwise from plan-up.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_north_orientation", angle_deg=angle_deg)
            )
            return NorthOrientationResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def set_surroundings(kind: str, elevation_cm: StrictFloat) -> SetupWriteResult:
            """Set the plot's surroundings and elevation together in one undoable step.

            Like Edit > Surroundings. A positive height puts the plan on a plinth.
            Objects and cameras stay relative to the plot. Returns both values in
            details. Refuses unknown surfaces, out-of-range heights or an unchanged pair.

            Args:
                kind: meadow, paved (urban) or gravel (soil).
                elevation_cm: Height above the surrounding ground, 0 to 10000 cm.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_surroundings", kind=kind, elevation_cm=elevation_cm)
            )
            return SetupWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def set_canvas_size(width_cm: float, height_cm: float) -> SetupWriteResult:
            """Resize the plan's canvas (one undoable step; the plan counts as changed).

            The same as Edit > Canvas Size. Objects are NOT moved: when the canvas gets
            smaller, objects can end up outside it (get_diagnostics reports them as
            'outside_canvas'), exactly as in the app. The scene frame keeps its origin at
            the south-west corner, so growing the canvas adds room to the east and north.
            One Ctrl+Z restores the previous size.

            Fails if a side is not a finite number from 50 to 100000 cm, or if the canvas
            already has that size.

            Args:
                width_cm: New width (west to east) in centimetres.
                height_cm: New height (south to north) in centimetres.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_canvas_size", width_cm=width_cm, height_cm=height_cm)
            )
            return SetupWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="cad",
                additive=False, idempotent=True)
        async def set_guides(guides: list[Guide]) -> SetupWriteResult:
            """REPLACE all the plan's ruler guides with this list (one undoable step).

            Every existing guide is dropped and these are set instead, so read list_guides
            first to keep any; an empty list removes every guide. One call is one undo
            step however many guides change: one Ctrl+Z restores the previous list.

            A 'horizontal' guide's position_cm is a y value (north positive, 0 at the
            south edge, up to the canvas height); a 'vertical' guide's is an x value (east
            positive, 0 at the west edge, up to the canvas width). In the app a guide
            snaps the objects the USER drags near it (while guides are shown, a view
            setting); move_object and set_object_position do not snap to it.

            Fails if a position is not on the canvas (resize it first with
            set_canvas_size), if an entry is malformed, if there are more than 1000
            guides, or if the plan already has exactly this list.

            Args:
                guides: The complete new list of {orientation, position_cm}.
            """
            payload = [guide.model_dump() for guide in guides]
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_guides", guides=payload)
            )
            return SetupWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=True, idempotent=False, paths=("file_path",))
        @doc_values(path_rule=read_path_rule())
        async def import_background_image(file_path: str) -> SetupWriteResult:
            """Add an image file as a background under the drawing (one undoable step).

            The same as File > Import Background Image: the image is placed at its pixel
            size (1 pixel = 1 cm until calibrated), centred on the canvas, behind every
            object. Calibrate it with calibrate_background_image to give it a real-world
            scale. details.image carries its image_id. One Ctrl+Z removes it again; a
            second call adds a second image.

            Fails if the file does not exist or is not a png, jpg, jpeg, tif, tiff or bmp
            image, or if it cannot be decoded (too large or damaged).

            Args:
                file_path: Path of the image file on this computer. {path_rule}
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("import_background_image", file_path=file_path)
            )
            return SetupWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def set_background_image(
            image_id: str, opacity: float | None = None, locked: bool | None = None
        ) -> SetupWriteResult:
            """Change a background image's opacity and/or lock (one undoable step).

            Both properties may be given in one call; they are then ONE undo step.
            opacity runs from 0.0 (invisible) to 1.0 (opaque). A locked image cannot be
            dragged on the canvas (it can still be calibrated and removed).

            Fails if the id is unknown, if neither property is given, if opacity is
            outside 0..1, or if the image already has these values.

            Args:
                image_id: The image's id (from list_background_images).
                opacity: New opacity, 0.0 to 1.0.
                locked: True to lock the image, False to unlock it.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_background_image", image_id=image_id, opacity=opacity, locked=locked
                )
            )
            return SetupWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=False)
        async def move_background_image(image_id: str, dx: float, dy: float) -> SetupWriteResult:
            """Move a background image by a relative offset in scene centimetres (one undoable step).

            The same frame and sign convention as move_objects: the canvas is CAD Y-up,
            so a positive dx moves the image EAST (right), a negative dx WEST (left), a
            positive dy NORTH (up on the plan) and a negative dy SOUTH (down). To move an
            image south, pass a NEGATIVE dy. list_background_images reports the image's
            SOUTH-WEST corner as x_cm/y_cm; after this call that corner is at
            (x_cm + dx, y_cm + dy). width_cm/height_cm and scale_factor do not change.

            The image is NOT clamped to the canvas: the app's mouse drag and arrow keys
            let a background image overhang the plan edge, and this matches them. A GUI
            drag of a LONE image commits through this operation; a drag of a mixed selection
            (an image with objects) builds the image's move with the same code, inside the
            selection's one undo step, so the image saves the same position. This tool moves
            one image per call. One Ctrl+Z restores the old position exactly.

            Fails, changing nothing, if image_id is unknown, if the image is locked
            (unlock it first with set_background_image(image_id, locked=false)), if a
            value is not a finite number, or if dx and dy are both 0.

            Args:
                image_id: The image's id (from list_background_images).
                dx: Eastward offset in scene cm (negative = west).
                dy: Northward offset in scene cm (negative = south).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "move_background_image", image_id=image_id, dx=dx, dy=dy
                )
            )
            return SetupWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=False)
        async def calibrate_background_image(
            image_id: str, x1: float, y1: float, x2: float, y2: float, real_distance_cm: float
        ) -> SetupWriteResult:
            """Rescale a background image so two points on it are a known distance apart (one undoable step).

            Pick two features whose real distance you know (a fence's length, a house
            wall). x1/y1 and x2/y2 are those two points where they lie on the plan NOW, in
            scene centimetres (y north); the image is scaled about its centre so the two
            points end up real_distance_cm apart. Because the points are measured on the
            image as it is, calibrating twice with the same points does NOT give the same
            scale; read the new positions from list_background_images first. One Ctrl+Z
            restores the previous scale.

            Fails if the id is unknown, if the two points are the same, if the distance is
            not a finite number above 0, or if the image already has that scale.

            Args:
                image_id: The image's id (from list_background_images).
                x1: First point, x in scene centimetres (east positive).
                y1: First point, y in scene centimetres (north positive).
                x2: Second point, x.
                y2: Second point, y.
                real_distance_cm: The real distance between the two points, centimetres.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "calibrate_background_image",
                    image_id=image_id,
                    x1=x1,
                    y1=y1,
                    x2=x2,
                    y2=y2,
                    real_distance_cm=real_distance_cm,
                )
            )
            return SetupWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def remove_background_image(image_id: str) -> SetupWriteResult:
            """Remove a background image from the plan (one undoable step).

            One Ctrl+Z brings it back exactly as it was: position, opacity, lock and
            scale. Fails if the id is unknown.

            Args:
                image_id: The image's id (from list_background_images).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("remove_background_image", image_id=image_id)
            )
            return SetupWriteResult(**result)

        @r.tool(effect="file", gate="write_token", toolset="garden",
                additive=False, idempotent=True, paths=("file_path",))
        @doc_values(path_rule=read_path_rule())
        async def create_season(
            year: int, file_path: str | None = None, keep_plants: bool = False
        ) -> SetupWriteResult:
            """Create next season's plan file from the saved plan (NOT an undo step).

            The same as File > Manage Seasons > Save as New Season. It WRITES A NEW .ogp
            file holding the plan as it is now (unsaved changes included): structures
            carry over, annual plants only with keep_plants=true (trees and woody shrubs
            always stay), journal notes start empty. It also REWRITES THE SAVED PLAN FILE
            on disk to link the two seasons, which is why there is no undo: nothing in the
            open plan changes. It does not open the new file; call open_plan for that.

            file_path defaults to '<plan name>_<year>.ogp' next to the saved plan.

            Fails if the plan has never been saved (save_plan first), if year is not a whole
            number from 2000 to 2100, if the plan is that year's season or already links
            that year in another file, if the folder of file_path does not exist, if it is
            the plan's own file, or if it already exists.

            Args:
                year: The new season's year.
                file_path: Where to write it; leave it out for the default name. The
                    file gets the .ogp suffix (a different suffix is replaced), and an
                    existing season file is refused, never overwritten. {path_rule}
                keep_plants: True to carry annual plants over as well.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "create_season", year=year, file_path=file_path, keep_plants=keep_plants
                )
            )
            return SetupWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=True, idempotent=False)
        async def create_food_forest_layers() -> SetupWriteResult:
            """Add the food-forest layer set (canopy, shrubs, herbs, ...) to the plan (one undoable step).

            The same as the Layers panel's food-forest button: only the layers the plan
            does not have yet are added (named in the user's language); existing layers
            keep their order. One Ctrl+Z removes the added layers again.
            details.layer_ids lists them.

            Fails if the plan already has every food-forest layer.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("create_food_forest_layers")
            )
            return SetupWriteResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="garden",
                additive=False, idempotent=True)
        async def set_permaculture_auto_assign(enabled: bool) -> SetupWriteResult:
            """Switch automatic food-forest layer assignment on or off (one undoable step).

            The same as the Layers panel's switch, saved with the plan. While it is on, a
            plant the USER draws, drops from the plant database or inserts as a guild in
            the app lands on the layer matching its species' food-forest layer (when the
            plan has a visible, unlocked one) instead of the active layer. create_object
            does not use it: it always places on the active layer. It changes nothing
            already placed. One Ctrl+Z restores the previous setting.

            Fails if it is already in that state.

            Args:
                enabled: True to assign automatically, False to use the active layer.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_permaculture_auto_assign", enabled=enabled)
            )
            return SetupWriteResult(**result)
