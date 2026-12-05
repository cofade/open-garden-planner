"""Agent API tools: pictures of the plan (the 2D canvas and the 3D view).

Both return an ``Image`` and are registered with ``structured_output=False``.
``Image`` is imported at module level because the SDK evaluates a tool's return
annotation with this module's globals.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import anyio
from mcp.server.fastmcp.utilities.types import Image

from open_garden_planner.core.agent.schema import Render3DMeta, RenderMeta
from open_garden_planner.services.agent.render import (
    DEFAULT_IMAGE_PX,
    MAX_IMAGE_PX,
    MIN_IMAGE_PX,
)

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar

#: How far from the plan's origin ``render_3d_view`` lets a camera stand, cm: the orbit
#: camera's own limit (600 m) with room to spare, and it keeps out what no plan can mean.
_MAX_CAMERA_CM = 1_000_000.0


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the render tools on ``r``."""

    # structured_output=False: Image is not pydantic-representable, so the
    # default schema-generation path crashes build_server() at decoration time
    # (verified against mcp 1.28.1). This skips schema/model creation and lets
    # _convert_to_content() flatten the list into [ImageContent, TextContent]
    # directly — unlike most tools, this one has no structuredContent.
    @r.tool(effect="read", gate="open", toolset="view", structured_output=False)
    async def render_canvas_image(
        x: float | None = None,
        y: float | None = None,
        width: float | None = None,
        height: float | None = None,
        layers: list[str] | None = None,
        image_width_px: int = DEFAULT_IMAGE_PX,
    ) -> list[Image | RenderMeta]:
        """Render a PNG screenshot of the garden plan canvas, plus render metadata.

        Args:
            x: West (minimum-x) edge of the region to render, scene cm. Must be
                given together with y/width/height, or all four omitted (full
                canvas).
            y: South (minimum-y) edge of the region to render, scene cm; the
                region extends north to y + height (the scene is Y-up).
            width: Region width in cm.
            height: Region height in cm.
            layers: Optional allowlist of layer NAMES or layer IDS — both are
                accepted (the id, from list_layers, is the unambiguous address
                since names need not be unique); unknown entries are ignored.
                Omit to render the current live layer visibility as-is.
            image_width_px: Output width in pixels, clamped to [128, 2048];
                default 1024. Output height is derived from the region's
                aspect ratio and independently clamped to the same bounds.
        """
        region: tuple[float, float, float, float] | None
        if x is None and y is None and width is None and height is None:
            region = None
        elif x is not None and y is not None and width is not None and height is not None:
            region = (x, y, width, height)
        else:
            raise ValueError(
                "x, y, width, and height must all be given together, or all omitted."
            )
        result = await anyio.to_thread.run_sync(
            lambda: providers.call(
                "render", region=region, layers=layers, image_width_px=image_width_px
            )
        )
        return [
            Image(data=result["png_bytes"], format="png"),
            RenderMeta(
                region_x_cm=result["region"][0],
                region_y_cm=result["region"][1],
                region_width_cm=result["region"][2],
                region_height_cm=result["region"][3],
                image_width_px=result["image_width_px"],
                image_height_px=result["image_height_px"],
                px_per_cm=result["px_per_cm"],
                layers_rendered=result["layers_rendered"],
            ),
        ]

    # structured_output=False for the same reason as render_canvas_image above.
    @r.tool(effect="read", gate="open", toolset="view", structured_output=False)
    async def render_3d_view(
        eye_x: float | None = None,
        eye_y: float | None = None,
        eye_z: float | None = None,
        target_x: float | None = None,
        target_y: float | None = None,
        target_z: float | None = None,
        fov_deg: float = 40.0,
        image_width_px: int = 1280,
        image_height_px: int = 720,
    ) -> list[Image | Render3DMeta]:
        """Render a PNG of the garden in the 3D view, plus what the picture shows.

        Read-only: it never moves the owner's camera or date, never switches the owner's
        view, and it needs no token. The picture shows the plan on the date and at the time
        the owner has set (see plan_date and time_of_day in the result), under the view's
        own weather and quality, without photo mode's development and without a selection
        highlight. Plants near the picture's camera get the leaf detail that camera needs.

        It works while the user sees only the 2D plan: the first call then starts the 3D
        view out of sight and waits up to about 20 seconds for it (and for the plants'
        detail). If it is not ready by then, it says so: call again in a few seconds.
        Nothing has changed then. It also says so at once while the user records a camera
        tour, or when 3D is not available on this computer.

        The first call starts the 3D engine in the background and keeps it ready for
        about two minutes; this costs graphics memory, not data.

        Args:
            eye_x: Camera position east, scene cm. Give all six of eye_* and target_*, or
                none of them for the owner's current view.
            eye_y: Camera position north, scene cm.
            eye_z: Camera height above the ground, cm.
            target_x: The point looked at, east, scene cm.
            target_y: The point looked at, north, scene cm.
            target_z: The point looked at, height above the ground, cm.
            fov_deg: Vertical field of view, degrees, 5 to 120. Only used with a camera
                given here.
            image_width_px: Output width, clamped to [128, 2048]; default 1280.
            image_height_px: Output height, clamped to [128, 2048]; default 720.
        """
        if not providers.has("render_3d"):
            raise RuntimeError("This server has no 3D view to render. Nothing was changed.")
        camera = (eye_x, eye_y, eye_z, target_x, target_y, target_z)
        shot: tuple[tuple[float, float, float], tuple[float, float, float], float] | None
        if all(value is None for value in camera):
            shot = None
        elif any(value is None for value in camera):
            raise ValueError("eye_x, eye_y, eye_z, target_x, target_y and target_z must all be "
                             "given together, or all omitted.")
        else:
            numbers = tuple(float(value) for value in camera if value is not None)
            eye = (numbers[0], numbers[1], numbers[2])
            target = (numbers[3], numbers[4], numbers[5])
            if not all(math.isfinite(value) and abs(value) <= _MAX_CAMERA_CM for value in numbers):
                raise ValueError(f"The camera's coordinates must be finite and within "
                                 f"{_MAX_CAMERA_CM:.0f} cm of the plan's origin.")
            if not 5.0 <= fov_deg <= 120.0:
                raise ValueError("fov_deg must lie between 5 and 120.")
            if numbers[:3] == numbers[3:]:
                raise ValueError("The eye and the target must not be the same point.")
            shot = (eye, target, float(fov_deg))
        size = (max(MIN_IMAGE_PX, min(MAX_IMAGE_PX, int(image_width_px))),
                max(MIN_IMAGE_PX, min(MAX_IMAGE_PX, int(image_height_px))))
        result = await anyio.to_thread.run_sync(
            lambda: providers.call("render_3d", camera=shot, size=size)
        )
        return [
            Image(data=result["png_bytes"], format="png"),
            Render3DMeta(**{key: value for key, value in result.items() if key != "png_bytes"}),
        ]
