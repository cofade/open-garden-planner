"""What an agent may say about the screen: tabs, toggles and the zoom range (#824).

The Qt-free vocabulary of ``set_view_state`` / ``get_view_state``. The live state and
the writers are in ``app/view_controls.py`` (they reach the window's widgets) and
``ui/operations/view_state.py`` (they validate and call them).

Nothing here is saved in the plan file and nothing is an undo step: it is what the owner
sees right now.
"""

from __future__ import annotations

#: The dashboard's tabs, in the order the window lists them (Ctrl+1 to Ctrl+5).
TAB_NAMES: tuple[str, ...] = ("plan", "calendar", "seeds", "tasks", "harvest")

#: ``set_view_state`` booleans that are NOT saved settings, in the order
#: ``get_view_state`` lists them.
VIEW_TOGGLES: tuple[str, ...] = (
    "grid",
    "snap_to_grid",
    "construction",
    "guides",
    "companion_warnings",
    "soil_overlay",
    "minimap",
    "previous_season",
)

#: Saved settings that are also View-menu toggles. ``set_app_setting`` changes them;
#: ``get_view_state`` reports them next to the others. The key is the setting's name.
SETTING_TOGGLES: tuple[str, ...] = (
    "show_scale_bar",
    "show_labels",
    "show_constraints",
    "show_spacing_circles",
    "object_snap_enabled",
    "midpoint_snap_enabled",
    "intersection_snap_enabled",
    "nearest_snap_enabled",
    "perpendicular_snap_enabled",
    "tangent_snap_enabled",
    "dynamic_input_enabled",
)

#: The names of the soil overlay's parameters (``services/soil_service.ALL_PARAMS``).
SOIL_PARAMETERS: tuple[str, ...] = ("overall", "ph", "n", "p", "k")

#: Zoom limits of the plan view: the one source; ``CanvasView.min_zoom`` / ``max_zoom``
#: are these.
MIN_ZOOM = 0.01
MAX_ZOOM = 50.0

#: The name ``set_active_tool`` takes for the ordinary pointer.
SELECT_TOOL = "select"
