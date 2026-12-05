"""View-state operations (#824, ADR-084 addendum): what the owner sees on the plan.

Zoom and position, the dashboard tab, the fullscreen preview, the View-menu toggles that
are not saved settings, the selection and the active tool. None of it is in the plan file
and none of it is an undo step; every write is declared ``not_undoable``.

The window's widgets are reached through ``ctx.view_controls`` (``app/view_controls.py``),
so the view, the menu tick and what hangs on them change together, exactly as the menu did.
Toggles that are SAVED settings (the scale bar, the labels, the snapping aids) are changed
through ``set_app_setting``, which also stores them; ``get_view_state`` reports both kinds.

All positions are in the scene frame: centimetres, origin south-west, x east, y NORTH.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from open_garden_planner.core.operations import OperationRefused, operation
from open_garden_planner.core.view_state import (
    MAX_ZOOM,
    MIN_ZOOM,
    SELECT_TOOL,
    SETTING_TOGGLES,
    SOIL_PARAMETERS,
    TAB_NAMES,
    VIEW_TOGGLES,
)

if TYPE_CHECKING:
    from open_garden_planner.ui.operations.context import OpContext

VIEW_REASON = "It changes what the owner sees (view state), not the plan; set it back with this tool."
SELECTION_REASON = (
    "A selection is not part of the plan; select the previous objects, or none, to restore it."
)
TOOL_REASON = "The active tool is session state, not the plan; activate the previous tool to restore it."


def _controls(ctx: OpContext) -> Any:
    controls = ctx.view_controls
    if controls is None:
        raise OperationRefused(
            "no_window", "The app's window is not available; the view state cannot be read or changed."
        )
    return controls


def _number(name: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise OperationRefused("wrong_type", f"{name} must be a number.")
    number = float(value)
    if not math.isfinite(number):
        raise OperationRefused("out_of_range", f"{name} must be a finite number.")
    return number


def _rect_payload(rect: Any) -> dict[str, float]:
    return {"x": round(rect.x(), 3), "y": round(rect.y(), 3),
            "width": round(rect.width(), 3), "height": round(rect.height(), 3)}


def _visible_rect(ctx: OpContext) -> Any:
    view = ctx.view
    viewport = view.viewport()
    if viewport is None:  # a view being torn down
        raise OperationRefused("no_window", "The plan view is not available.")
    return view.mapToScene(viewport.rect()).boundingRect()


def _active_tool_name(ctx: OpContext) -> str:
    tool_type = ctx.view.tool_manager.active_tool_type
    return tool_type.name.lower() if tool_type is not None else SELECT_TOOL


def _view_payload(ctx: OpContext) -> dict[str, Any]:
    controls = _controls(ctx)
    view = ctx.view
    rect = _visible_rect(ctx)
    center = rect.center()
    toggles = {name: controls.toggle_state(name) for name in (*VIEW_TOGGLES, *SETTING_TOGGLES)}
    return {
        "zoom_factor": round(view.zoom_factor, 6),
        "center": {"x": round(center.x(), 3), "y": round(center.y(), 3)},
        "visible_rect": _rect_payload(rect),
        "tab": controls.current_tab(),
        "active_tool": _active_tool_name(ctx),
        "fullscreen_preview": controls.preview_active,
        "toggles": toggles,
        "soil_parameter": controls.soil_parameter(),
        "previous_season_available": controls.previous_season_available(),
    }


@operation(domain="view_state", effect="read", gate="open")
def get_view_state(ctx: OpContext) -> dict[str, Any]:
    """The zoom, the centre and the visible rectangle, the tab, the tool and every toggle."""
    return _view_payload(ctx)


def _fit_rect(value: Any) -> tuple[float, float, float, float] | str:
    """The validated ``fit``: a rectangle ``(x, y, width, height)``, or ``"plan"``."""
    if isinstance(value, str):
        if value.strip().lower() == "plan":
            return "plan"
        raise OperationRefused(
            "invalid_fit", "fit must be 'plan' or a rectangle {x, y, width, height} in scene centimetres."
        )
    if not isinstance(value, dict) or set(value) != {"x", "y", "width", "height"}:
        raise OperationRefused(
            "invalid_fit",
            "fit must be 'plan' or a rectangle with exactly the keys x, y, width and height "
            "(the south-west corner and the size, in scene centimetres, y north).",
        )
    x, y, width, height = (_number(f"fit.{key}", value[key]) for key in ("x", "y", "width", "height"))
    if width <= 0 or height <= 0:
        raise OperationRefused("invalid_fit", "fit.width and fit.height must be greater than zero.")
    return x, y, width, height


@operation(domain="view_state", effect="view", gate="write_token",
           undo="not_undoable", reason=VIEW_REASON)
def set_view_state(
    ctx: OpContext,
    *,
    zoom: float | None = None,
    center_x: float | None = None,
    center_y: float | None = None,
    fit: Any = None,
    tab: str | None = None,
    fullscreen_preview: bool | None = None,
    grid: bool | None = None,
    snap_to_grid: bool | None = None,
    construction: bool | None = None,
    guides: bool | None = None,
    companion_warnings: bool | None = None,
    soil_overlay: bool | None = None,
    minimap: bool | None = None,
    previous_season: bool | None = None,
    soil_parameter: str | None = None,
    hide_recording: bool = False,
    zoom_at_cursor: bool = False,
) -> dict[str, Any]:
    """Change what is given and leave the rest: zoom, position, tab, toggles.

    Everything is checked before anything changes. The result is the whole view state
    after the call, so a caller reads back what it set.

    A tab other than the Garden Plan hides the 3D view (a camera tour that records a file
    waits while it is hidden), and the fullscreen preview hides the 3D pane's strip with the
    recording's notice and its Cancel: while such a recording runs an agent's tab change
    or preview is refused (``recording``). ``hide_recording`` is the owner's (GUI-only; the
    agent's tool never passes it): the owner's own Ctrl+2, Ctrl+3 and F11 go through, as a
    click on the tab bar does; the status bar says when the recording waits.

    A ``zoom`` alone keeps the middle of the screen where it was. ``zoom_at_cursor`` is
    the View menu's Zoom In / Out (GUI-only): the view's own anchor decides, so with the
    cursor on the canvas the point under it stays put, as ``CanvasView.zoom_in`` does.

    ``hide_recording``, ``zoom_at_cursor`` are GUI-only: ``core.operations.GUI_ONLY_KWARGS``
    lists them and gate G4 fails a tool that passes one.
    """
    controls = _controls(ctx)
    toggles = {
        "grid": grid, "snap_to_grid": snap_to_grid, "construction": construction,
        "guides": guides, "companion_warnings": companion_warnings,
        "soil_overlay": soil_overlay, "minimap": minimap, "previous_season": previous_season,
    }
    given = {k: v for k, v in toggles.items() if v is not None}
    others = (zoom, center_x, center_y, fit, tab, fullscreen_preview, soil_parameter)
    if not given and all(value is None for value in others):
        raise OperationRefused(
            "nothing_to_change",
            "Pass at least one of zoom, center_x, center_y, fit, tab, fullscreen_preview, "
            "soil_parameter or a toggle; there is nothing to change otherwise.",
        )
    for name, value in (*given.items(), ("fullscreen_preview", fullscreen_preview)):
        if value is not None and not isinstance(value, bool):
            raise OperationRefused("wrong_type", f"{name} must be true or false.")
    moves = zoom is not None or center_x is not None or center_y is not None
    rect = _fit_rect(fit) if fit is not None else None  # None: no fit asked for
    if fit is not None and moves:
        raise OperationRefused(
            "fit_conflict", "fit already sets the zoom and the centre; do not pass zoom, center_x or center_y with it."
        )
    if fullscreen_preview is True and (moves or fit is not None):
        raise OperationRefused(
            "preview_fit",
            "Entering the fullscreen preview fits the plan to the screen, which would undo "
            "the zoom or position; enter the preview first, then set the view.",
        )
    zoom_value = _number("zoom", zoom) if zoom is not None else None
    if zoom_value is not None and not MIN_ZOOM <= zoom_value <= MAX_ZOOM:
        raise OperationRefused(
            "out_of_range", f"zoom must be between {MIN_ZOOM} and {MAX_ZOOM} (1.0 is 100 %); got {zoom_value}."
        )
    cx = _number("center_x", center_x) if center_x is not None else None
    cy = _number("center_y", center_y) if center_y is not None else None
    if tab is not None and (not isinstance(tab, str) or tab.strip().lower() not in TAB_NAMES):
        raise OperationRefused("unknown_tab", f"tab must be one of {list(TAB_NAMES)}.")
    if tab is not None and not hide_recording:
        _refuse_hiding_a_recording(ctx, controls, tab.strip().lower())
    if fullscreen_preview is True and not hide_recording:
        _refuse_hiding_a_recording(ctx, controls, None)
    if soil_parameter is not None and (
        not isinstance(soil_parameter, str) or soil_parameter.strip().lower() not in SOIL_PARAMETERS
    ):
        raise OperationRefused(
            "unknown_soil_parameter", f"soil_parameter must be one of {list(SOIL_PARAMETERS)}."
        )
    if previous_season is True and not controls.previous_season_available():
        raise OperationRefused(
            "no_previous_season",
            "No previous season is loaded to compare with; link a season first "
            "(see list_seasons and create_season).",
        )
    changed = _apply_view(ctx, controls, zoom_value, cx, cy, rect, tab, fullscreen_preview,
                          given, soil_parameter, zoom_at_cursor=zoom_at_cursor)
    result = _view_payload(ctx)
    result["action"] = "set_view_state"
    result["changed"] = changed
    return result


def _refuse_hiding_a_recording(ctx: OpContext, controls: Any, tab: str | None) -> None:
    """Refuse hiding a camera tour that records a file from the owner (#835 review): a tab
    other than the Garden Plan hides the 3D view (the recording waits), and the preview
    (``tab`` None) hides the pane's recording notice and its Cancel."""
    capture = getattr(ctx.workspace, "capture", None)
    if capture is None or not capture.recording_file:
        return
    if tab is None:
        if controls.preview_active:
            return
        raise OperationRefused(
            "recording",
            "A camera tour is being recorded in the 3D view: the fullscreen preview would "
            "hide the notice that shows it to the user and lets them cancel it. Wait until "
            "get_3d_state reports recording false, or stop it with cancel_3d_recording, then "
            "enter the preview. Nothing was changed.",
        )
    if tab == TAB_NAMES[0] or tab == controls.current_tab():
        return
    raise OperationRefused(
        "recording",
        "A camera tour is being recorded in the 3D view, which is in the Garden Plan tab: "
        f"the {tab!r} tab in front would hide it and the recording would wait. Wait until "
        "get_3d_state reports recording false, or stop it with cancel_3d_recording, then "
        "switch the tab. Nothing was changed.",
    )


def _apply_view(
    ctx: OpContext, controls: Any, zoom: float | None, cx: float | None, cy: float | None,
    rect: tuple[float, float, float, float] | str | None, tab: str | None,
    preview: bool | None, toggles: dict[str, bool], soil_parameter: str | None,
    *, zoom_at_cursor: bool = False,
) -> list[str]:
    from PyQt6.QtCore import QPointF, QRectF

    view = ctx.view
    changed: list[str] = []
    if preview is False and controls.preview_active:
        controls.set_preview(False)
        changed.append("fullscreen_preview")
    if rect is not None or zoom is not None or cx is not None or cy is not None:
        controls.cancel_preview_fit()   # a newer wish than the preview's own fit
    if isinstance(rect, str):  # "plan"
        view.fit_in_view()
        changed.append("fit")
    elif rect is not None:
        view.fit_rect_in_view(QRectF(*rect))
        changed.append("fit")
    elif zoom is not None or cx is not None or cy is not None:
        before = _visible_rect(ctx).center()
        if zoom is not None:
            view.set_zoom(zoom)
            changed.append("zoom")
        if cx is not None or cy is not None:
            view.centerOn(QPointF(cx if cx is not None else before.x(),
                                  cy if cy is not None else before.y()))
            changed.append("center")
        elif not zoom_at_cursor:
            view.centerOn(before)  # a zoom keeps the middle of the screen where it was
    if tab is not None:
        controls.show_tab(tab.strip().lower())
        changed.append("tab")
    for name, value in toggles.items():
        controls.set_toggle(name, value)
        changed.append(name)
    if soil_parameter is not None:
        controls.set_soil_parameter(soil_parameter.strip().lower())
        changed.append("soil_parameter")
    if preview is True and not controls.preview_active:
        controls.set_preview(True)
        changed.append("fullscreen_preview")
    return changed


# -- the selection and the active tool ------------------------------------------------


@operation(domain="view_state", effect="read", gate="open")
def get_selection(ctx: OpContext) -> dict[str, Any]:
    """The ids of the objects selected on the plan right now."""
    from open_garden_planner.ui.canvas.selection_controls import selected_item_ids

    ids = selected_item_ids(ctx.scene)
    return {"item_ids": ids, "count": len(ids)}


_SKIP_HINTS = {
    "not_found": "No object with this id is on the plan (list_objects shows the ids).",
    "locked_layer": "The object is on a locked layer; unlock it with set_layer_property to select it.",
    "not_selectable": "The object is hidden or cannot be selected.",
}

#: The most ids one call may name. Selecting is the canvas's own cost, which grows faster than
#: the count (about 2 s for 1000 objects, 7 s for 2000 on the development machine), so the
#: limit and the longer wait below keep one call well inside its deadline.
MAX_SELECTION_IDS = 1000


@operation(domain="view_state", effect="view", gate="write_token",
           undo="not_undoable", reason=SELECTION_REASON, timeout_s=20.0)
def set_selection(ctx: OpContext, *, item_ids: list[str], center: bool = False) -> dict[str, Any]:
    """Make these objects the selection (an empty list clears it); optionally scroll to them."""
    from PyQt6.QtCore import QRectF

    from open_garden_planner.ui.canvas.selection_controls import canonical_id, select_ids

    if not isinstance(item_ids, list) or not all(isinstance(text, str) for text in item_ids):
        raise OperationRefused(
            "not_a_list", "item_ids must be a list of object id strings (the ids list_objects returns)."
        )
    if not isinstance(center, bool):
        raise OperationRefused("wrong_type", "center must be true or false.")
    if len(item_ids) > MAX_SELECTION_IDS:
        raise OperationRefused("too_many", f"Name at most {MAX_SELECTION_IDS} objects in one call.")
    canonical: list[str] = []
    for text in item_ids:
        parsed = canonical_id(text)
        if parsed is None:
            raise OperationRefused(
                "invalid_id", f"Not a valid object id: {text!r}. Use list_objects for the ids."
            )
        if parsed not in canonical:
            canonical.append(parsed)
    outcome = select_ids(ctx.scene, canonical)
    if center and outcome.selected:
        bounds = QRectF()
        for item in outcome.selected:
            bounds = bounds.united(item.sceneBoundingRect())
        ctx.view.centerOn(bounds.center())
    return {
        "action": "set_selection",
        "selected_ids": [str(getattr(item, "item_id", "")) for item in outcome.selected],
        "skipped": [
            {"item_id": item_id, "reason": reason, "hint": _SKIP_HINTS[reason]}
            for item_id, reason in outcome.skipped
        ],
        "selected_groups": [
            {"requested_id": requested, "group_id": group}
            for requested, group in outcome.substituted
        ],
    }


@operation(domain="view_state", effect="view", gate="write_token",
           undo="not_undoable", reason=TOOL_REASON)
def set_active_tool(ctx: OpContext, *, tool: str) -> dict[str, Any]:
    """Activate a drawing or editing tool, as picking it in the toolbar does."""
    from open_garden_planner.core.tools.base_tool import ToolType

    available = sorted(t.name.lower() for t in ctx.view.tool_manager.registered_types)
    if not isinstance(tool, str):
        raise OperationRefused("unknown_tool", f"tool must be a tool name such as {SELECT_TOOL!r}.")
    name = tool.strip().lower()
    chosen = next((t for t in ToolType if t.name.lower() == name), None)
    if chosen is None or chosen not in ctx.view.tool_manager.registered_types:
        raise OperationRefused(
            "unknown_tool",
            f"No tool named {tool!r}. Use one of: {', '.join(available)}.",
        )
    previous = _active_tool_name(ctx)
    ctx.view.set_active_tool(chosen, prompts=False)   # an operation never opens a window
    return {"action": "set_active_tool", "tool": _active_tool_name(ctx), "previous_tool": previous}
