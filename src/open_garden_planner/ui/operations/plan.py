"""Plan-wide read operations (US-D1.2, #813): the live plan as data.

``snapshot`` is the ``.ogp``-shaped dict every curated read tool (``list_objects``,
``get_object``, ``list_layers``, ``get_plan_summary``, the resources and prompts)
is derived from; ``diagnostics`` is the plan's harvested warning flags.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from open_garden_planner.core.item_geometry import attach_scene_vertices
from open_garden_planner.core.operations import OperationRefused, operation

if TYPE_CHECKING:
    from open_garden_planner.ui.operations.context import OpContext


@operation(domain="plan", effect="read", gate="open")
def snapshot(ctx: OpContext) -> dict[str, Any]:
    """A read-only ``.ogp``-shaped dict of the live plan, as of the plan date.

    Each top-level polygon and polyline also carries ``scene_points``: its vertices
    as Qt maps them to the scene (rotation included), which the site-measurement
    tools measure (#1043, ``core/item_geometry.attach_scene_vertices``).
    """
    data = ctx.project_manager.snapshot_dict(ctx.scene, as_of_date=ctx.plan_date())
    attach_scene_vertices(data, ctx.scene)
    return data


@operation(domain="plan", effect="read", gate="open")
def diagnostics(ctx: OpContext) -> list[dict[str, Any]]:
    """The plan's current warning-flag records."""
    return ctx.project_manager.diagnostics_snapshot(ctx.scene)


# --- georeference (#1041, ADR-086) -----------------------------------------------


def _georeference_error(exc: Exception) -> OperationRefused:
    """A refused georeference request, in the operation's own words."""
    return OperationRefused("invalid_georeference", str(exc))


@operation(domain="plan", effect="read", gate="open")
def get_georeference(ctx: OpContext) -> dict[str, Any]:
    """The plan's georeference: the anchor (or ``configured: false``), the canvas corners
    in (lat, lon), the plan's north angle and the conversion status."""
    from open_garden_planner.core.agent.geo_tools import georeference_view

    pm = ctx.project_manager
    rect = ctx.scene.canvas_rect
    return georeference_view(pm.georeference, pm.north_angle_deg, rect.width(), rect.height())


def georeference_command(
    ctx: OpContext,
    *,
    origin_lat: float,
    origin_lon: float,
    origin_x_cm: float = 0.0,
    origin_y_cm: float = 0.0,
    cm_per_meter_x: float = 100.0,
    cm_per_meter_y: float | None = None,
    rotation_deg: float = 0.0,
    north_lock: bool = False,
) -> Any:
    """The ONE builder of a set georeference: a validated ``SetGeoreferenceCommand``.

    ``north_lock`` stores the plan's north at this moment as ``fit_north_angle_deg``.
    The ``set_georeference`` operation and the satellite import's binding
    (``network.apply_satellite_background``, from the menu and the agent) both build their
    command here, so a GUI binding and an agent's ``set_georeference(north_lock=true)``
    with the same arguments store the same georeference. Raises ``OperationRefused``
    (``invalid_georeference``) before anything is touched; executes nothing.
    """
    from open_garden_planner.core.agent.geo_tools import build_georeference
    from open_garden_planner.core.commands import SetGeoreferenceCommand
    from open_garden_planner.core.georeference import GeoreferenceError

    pm = ctx.project_manager
    if not isinstance(north_lock, bool):
        raise OperationRefused("invalid_georeference", "north_lock must be true or false")
    try:
        georef = build_georeference(
            origin_lat=origin_lat,
            origin_lon=origin_lon,
            origin_x_cm=origin_x_cm,
            origin_y_cm=origin_y_cm,
            cm_per_meter_x=cm_per_meter_x,
            cm_per_meter_y=cm_per_meter_y,
            rotation_deg=rotation_deg,
            fit_north_angle_deg=pm.north_angle_deg if north_lock else None,
        )
        return SetGeoreferenceCommand(pm, georef)  # validates before anything is touched
    except GeoreferenceError as exc:
        raise _georeference_error(exc) from None


@operation(domain="plan", effect="plan_write", gate="write_token")
def set_georeference(
    ctx: OpContext,
    *,
    origin_lat: float,
    origin_lon: float,
    origin_x_cm: float = 0.0,
    origin_y_cm: float = 0.0,
    cm_per_meter_x: float = 100.0,
    cm_per_meter_y: float | None = None,
    rotation_deg: float = 0.0,
    north_lock: bool = False,
) -> dict[str, Any]:
    """Set the plan's georeference: ONE ``SetGeoreferenceCommand`` (``georeference_command``).

    ``north_lock`` stores the plan's north at this moment as ``fit_north_angle_deg``, so
    the conversion keeps what it is now when the plan's north changes later; without it
    the conversion follows the plan's north. File > Load Satellite Background binds its
    picture with the same builder and ``north_lock=True``, inside the import's one undo
    step. A request that would change nothing is refused, never an empty undo step.
    """
    pm = ctx.project_manager
    cmd = georeference_command(
        ctx,
        origin_lat=origin_lat,
        origin_lon=origin_lon,
        origin_x_cm=origin_x_cm,
        origin_y_cm=origin_y_cm,
        cm_per_meter_x=cm_per_meter_x,
        cm_per_meter_y=cm_per_meter_y,
        rotation_deg=rotation_deg,
        north_lock=north_lock,
    )
    if pm.georeference == cmd.new_georeference:
        raise OperationRefused(
            "unchanged", "the plan already has this georeference; nothing to change."
        )
    ctx.command_manager.execute(cmd)
    return {
        "action": "set_georeference",
        "undo_description": cmd.english_description,
        "georeference": None if pm.georeference is None else pm.georeference.to_dict(),
    }


@operation(domain="plan", effect="plan_write", gate="write_token")
def clear_georeference(ctx: OpContext) -> dict[str, Any]:
    """Remove the plan's georeference: ONE ``SetGeoreferenceCommand`` (undo brings it back).

    File > Clear Georeference runs this body. A satellite background keeps its own
    picture-centre coordinates (``geo_metadata``); only the plan's anchor goes.
    """
    from open_garden_planner.core.commands import SetGeoreferenceCommand

    pm = ctx.project_manager
    if pm.georeference is None:
        raise OperationRefused(
            "no_georeference", "the plan has no georeference; nothing to clear."
        )
    cmd = SetGeoreferenceCommand(pm, None)
    ctx.command_manager.execute(cmd)
    return {
        "action": "clear_georeference",
        "undo_description": cmd.english_description,
        "georeference": None,
    }


@operation(domain="plan", effect="plan_write", gate="write_token")
def calibrate_georeference(
    ctx: OpContext,
    *,
    control_points: list[dict[str, Any]],
    append: bool = False,
    fit: str = "similarity",
) -> dict[str, Any]:
    """Fit ground-control points onto the georeference: ONE ``SetGeoreferenceCommand``.

    Reports the per-point residuals in cm and the RMS error (null when the fit has no
    redundancy). The fit is locked to the north the georeference is already locked to
    (a satellite binding, an earlier calibration, ``north_lock``), else to the plan's
    north at this moment. A repeated control point is refused.
    """
    from open_garden_planner.core.agent.geo_tools import calibrate
    from open_garden_planner.core.commands import SetGeoreferenceCommand
    from open_garden_planner.core.georeference import GeoreferenceError

    if not isinstance(append, bool):
        raise OperationRefused("invalid_georeference", "append must be true or false")
    pm = ctx.project_manager
    try:
        calibrated, report = calibrate(
            pm.georeference, control_points, pm.north_angle_deg, append=append, fit=fit
        )
    except GeoreferenceError as exc:
        raise _georeference_error(exc) from None
    if calibrated == pm.georeference:
        raise OperationRefused(
            "unchanged", "the plan is already calibrated to exactly this fit; nothing to change."
        )
    cmd = SetGeoreferenceCommand(
        pm, calibrated, english_description="Calibrate plan georeference"
    )
    ctx.command_manager.execute(cmd)
    return {
        "action": "calibrate_georeference",
        "undo_description": cmd.english_description,
        "georeference": calibrated.to_dict(),
        "calibration": report,
    }
