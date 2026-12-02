"""Agent API tools: what the owner sees on the plan (#824, ADR-084).

The view state (zoom, position, tab, overlays), the selection and the active tool, so an
assistant can work as a co-pilot on the owner's screen. Each write calls the same operation
the matching menu entry runs (``ui/operations/view_state.py``); none of it is an undo step.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio
from pydantic import BaseModel, Field, StrictBool

from open_garden_planner.core.agent.app_state_schema import (
    SelectionState,
    SetSelectionResult,
    SetToolResult,
    ViewState,
    ViewStateResult,
)

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


class FitRect(BaseModel):
    """A rectangle to show, in the scene frame (centimetres, origin south-west, y north)."""

    x: float = Field(description="West edge, in centimetres.")
    y: float = Field(description="South edge, in centimetres (north is positive).")
    width: float = Field(description="Extent to the east, in centimetres; greater than zero.")
    height: float = Field(description="Extent to the north, in centimetres; greater than zero.")


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the view-state, selection and tool tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="view")
    async def get_view_state() -> ViewState:
        """Read what the user sees on the plan: zoom, position, tab, tool and every toggle.

        zoom_factor is 1.0 at 100 %. center and visible_rect are in the scene frame:
        centimetres, origin south-west, x east, y NORTH (visible_rect.x and .y are its
        south-west corner). tab is 'plan', 'calendar', 'seeds', 'tasks' or 'harvest'.
        toggles holds every View-menu switch by name: grid, snap_to_grid, construction,
        guides, companion_warnings, soil_overlay, minimap and previous_season (change them
        with set_view_state) and the saved settings such as show_scale_bar, show_labels and
        the snapping aids (change them with set_app_setting). While the fullscreen preview
        is on, grid, show_scale_bar, show_labels and show_constraints report what they will
        be when it ends. The view is the user's: it changes when they scroll or click.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("get_view_state"))
        return ViewState(**result)

    @r.tool(effect="read", gate="open", toolset="view")
    async def get_selection() -> SelectionState:
        """List the ids of the objects the user has selected on the plan right now.

        A selected group is reported by its own id, not its members'. The ids are the ones
        every object tool takes (get_object, move_object, ...). An empty list means nothing
        is selected. The selection is the user's: it changes when they click.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("get_selection"))
        return SelectionState(**result)

    if r.writes_active:

        @r.tool(effect="view", gate="write_token", toolset="view",
                additive=False, idempotent=True)
        async def set_view_state(
            zoom: float | None = None,
            center_x: float | None = None,
            center_y: float | None = None,
            fit: str | FitRect | None = None,
            tab: str | None = None,
            fullscreen_preview: StrictBool | None = None,
            grid: StrictBool | None = None,
            snap_to_grid: StrictBool | None = None,
            construction: StrictBool | None = None,
            guides: StrictBool | None = None,
            companion_warnings: StrictBool | None = None,
            soil_overlay: StrictBool | None = None,
            minimap: StrictBool | None = None,
            previous_season: StrictBool | None = None,
            soil_parameter: str | None = None,
        ) -> ViewStateResult:
            """Change what the user sees on the plan: zoom, position, tab and overlays.

            Pass only what you want to change; everything else stays. It is NOT an undo
            step and not part of the plan file. The result is the whole view afterwards (as
            get_view_state), plus 'changed'.

            Position: zoom is a factor, 1.0 = 100 %, between 0.01 and 50; center_x and
            center_y are scene centimetres (origin south-west, y NORTH), the point that
            should be in the middle of the screen (give one and the other stays). 'fit'
            shows a rectangle instead: 'plan' fits the whole plan, or pass {x, y, width,
            height} (south-west corner and size, y north) to fit that area. Do not combine
            fit with zoom or the centre. To show an object, read its position with
            get_object and pass fit or center_x/center_y.

            tab: 'plan', 'calendar', 'seeds', 'tasks' or 'harvest'. fullscreen_preview
            hides the app's chrome and fits the plan to the screen; enter it BEFORE setting
            a zoom or position. Toggles (true shows or turns on): grid, snap_to_grid,
            construction, guides, companion_warnings, soil_overlay, minimap,
            previous_season. soil_parameter is what the soil overlay colours by: 'overall',
            'ph', 'n', 'p' or 'k'. Toggles that are saved settings (scale bar, labels,
            constraints, spacing circles, the other snapping aids) are changed with
            set_app_setting.

            Fails (nothing changes) when nothing is given, a value is out of range or of the
            wrong type, a name is unknown, fit is combined with zoom or the centre,
            previous_season is turned on while no previous season is linked, the
            fullscreen preview is entered together with a zoom or position, or, while a 3D
            camera tour is being recorded to a file, a tab other than 'plan' or the
            fullscreen preview is asked for: either would hide the recording from the user
            (wait until get_3d_state reports recording false, or cancel_3d_recording).

            Args:
                zoom: Zoom factor, 0.01 to 50.
                center_x: Scene x (east) of the screen's middle, in centimetres.
                center_y: Scene y (north) of the screen's middle, in centimetres.
                fit: 'plan' or a rectangle {x, y, width, height} in scene centimetres.
                tab: The dashboard tab to show.
                fullscreen_preview: Enter (true) or leave (false) the fullscreen preview.
                grid: Show the grid.
                snap_to_grid: Snap to the grid.
                construction: Show construction geometry.
                guides: Show rulers and guide lines.
                companion_warnings: Highlight compatible and incompatible plants.
                soil_overlay: Tint beds by soil health.
                minimap: Show the minimap.
                previous_season: Show the previous season's plants as ghosts.
                soil_parameter: What the soil overlay colours by.
            """
            fit_value = fit.model_dump() if isinstance(fit, FitRect) else fit
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_view_state", zoom=zoom, center_x=center_x, center_y=center_y,
                    fit=fit_value, tab=tab, fullscreen_preview=fullscreen_preview, grid=grid,
                    snap_to_grid=snap_to_grid, construction=construction, guides=guides,
                    companion_warnings=companion_warnings, soil_overlay=soil_overlay,
                    minimap=minimap, previous_season=previous_season,
                    soil_parameter=soil_parameter,
                )
            )
            return ViewStateResult(**result)

        @r.tool(effect="view", gate="write_token", toolset="view",
                additive=False, idempotent=True)
        async def set_selection(item_ids: list[str], center: StrictBool = False) -> SetSelectionResult:
            """Select objects on the plan for the user, optionally scrolling to them.

            item_ids is the COMPLETE new selection (an empty list clears it): the objects'
            ids from list_objects or find_objects. Selecting a member of a group selects the
            outermost group instead, reported in selected_groups; an object on a locked
            layer, a hidden one or an unknown id is not selected and is listed in 'skipped'
            with the reason, never an error. 'selected_ids' is the whole selection
            afterwards. With center=true the plan scrolls so the selection is in the middle
            of the screen (the zoom is not changed; use set_view_state fit to frame it).
            The selection is NOT an undo step and not part of the plan.

            Fails (nothing changes) when an id is not a valid object id or more than 1000 ids
            are given (to show many objects, frame them with set_view_state fit).

            Args:
                item_ids: Object ids; at most 1000.
                center: Scroll the plan to the selection.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_selection", item_ids=item_ids, center=center)
            )
            return SetSelectionResult(**result)

        @r.tool(effect="view", gate="write_token", toolset="view",
                additive=False, idempotent=True)
        async def set_active_tool(tool: str) -> SetToolResult:
            """Activate a drawing or editing tool for the user, as picking it in the toolbar does.

            tool is the tool's name in lower case, for example 'select' (the pointer, which
            also cancels a half-drawn shape), 'measure', 'rectangle' or 'garden_bed';
            get_view_state reports the active one. The user then draws with it on the
            canvas. Activating opens no window: 'fillet' and 'chamfer' keep the radius or
            distance last used (the user presses R or D to change it); to round or cut a
            corner yourself use fillet_corner or chamfer_corner. This does not create or
            change anything on the plan, and it is not an undo step; to create objects
            yourself use create_object.

            Fails (nothing changes) when the name is not a tool; the message lists the names.

            Args:
                tool: A tool name, case-insensitive.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("set_active_tool", tool=tool)
            )
            return SetToolResult(**result)
