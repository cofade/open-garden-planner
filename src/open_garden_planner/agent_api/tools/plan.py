"""Agent API tools: the plan as a whole (summary, creatable types, diagnostics, georeference)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

import anyio
from pydantic import StrictBool, StrictFloat, StrictInt

from open_garden_planner.agent_api.diagnostics import diagnostics_from_records
from open_garden_planner.core.agent.mapping import plan_summary_from_snapshot
from open_garden_planner.core.agent.schema import Diagnostic, GeoreferenceResult, PlanSummary

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the plan-wide read tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="core")
    async def get_plan_summary() -> PlanSummary:
        """Summarise the garden plan currently open in the app.

        Returns object counts (beds, plants, other shapes), canvas size, layer
        names, the file name, and whether there are unsaved changes.
        """
        snapshot = await anyio.to_thread.run_sync(lambda: providers.call("snapshot"))
        return plan_summary_from_snapshot(snapshot)

    @r.tool(effect="read", gate="open", toolset="core")
    async def list_creatable_types() -> list[dict[str, Any]]:
        """List every object type the create_object tool accepts or refuses.

        Each entry gives the semantic type, its canonical geometry family,
        required and optional parameters, and (for deliberately excluded
        types) the reason. Use this discovery tool instead of parsing the
        create_object docstring or guessing whether a type wants dimensions
        or vertices.
        """
        roster: list[dict[str, Any]] = await anyio.to_thread.run_sync(
            lambda: providers.call("list_creatable_types")
        )
        return roster

    @r.tool(effect="read", gate="open", toolset="core")
    async def get_diagnostics(kind: str | None = None) -> list[Diagnostic]:
        """Report the plan's current warnings (the same ones shown as canvas badges).

        Covers companion conflicts, spacing overlaps, soil/pH mismatches,
        container capacity overruns, crop-rotation conflicts, and objects lying
        entirely outside the plan canvas (invisible in the app). Unlike
        list_objects/objects_in_region/get_object, these are NOT listed in
        stacking order.

        Args:
            kind: Optional filter — one of 'companion_conflict', 'spacing_overlap',
                'soil_mismatch', 'capacity_overrun', 'crop_rotation',
                'outside_canvas', 'guild_role_missing', 'guild_data_warning',
                'sun_mismatch', 'sun_evaluation'. Sun records are cached: this
                read never computes exposure. Ground-level estimates exclude
                only the receiving plant's own shadow. Unavailable evaluations
                have info severity and must not be interpreted as a passed check.
        """
        records = await anyio.to_thread.run_sync(lambda: providers.call("diagnostics"))
        return diagnostics_from_records(records, kind=kind)

    @r.tool(effect="read", gate="open", toolset="core")
    async def get_georeference() -> dict[str, Any]:
        """Report the plan's georeference: how scene cm map to latitude/longitude.

        Returns ``configured`` (false when the plan has no georeference), the stored
        anchor (origin lat/lon at origin x/y cm, scale, rotation, ground-control points,
        the calibration affine), the plan's north angle, the canvas corners and extent in
        (lat, lon) (null, with ``bounds_note``, when a corner lies beyond the
        projection's reach: past a pole, or half the way round in longitude), and the
        conversion status. The longitude extent is crossing-aware: min_lon is the west
        edge and max_lon the east edge, so across the antimeridian one of them lies
        beyond +-180 and ``crosses_antimeridian`` is true. ``fit_north_angle_deg`` / ``north_locked``
        report whether the conversion is locked to a north angle: a calibration, a
        satellite binding and set_georeference(north_lock=true) are, so changing the
        plan's north later does not move them; any other georeference follows the plan's
        north. A satellite import (File > Load Satellite Background or
        load_satellite_background) sets the anchor; set_georeference and
        calibrate_georeference set it, clear_georeference removes it.
        """
        view: dict[str, Any] = await anyio.to_thread.run_sync(
            lambda: providers.call("get_georeference")
        )
        return view

    if r.writes_active:

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def set_georeference(
            origin_lat: StrictFloat | StrictInt,
            origin_lon: StrictFloat | StrictInt,
            origin_x_cm: StrictFloat | StrictInt = 0.0,
            origin_y_cm: StrictFloat | StrictInt = 0.0,
            cm_per_meter_x: StrictFloat | StrictInt = 100.0,
            cm_per_meter_y: StrictFloat | StrictInt | None = None,
            rotation_deg: StrictFloat | StrictInt = 0.0,
            north_lock: StrictBool = False,
        ) -> GeoreferenceResult:
            """Set the plan's georeference: the anchor between GPS and scene cm.

            The WGS84 point (origin_lat, origin_lon) sits at scene (origin_x_cm,
            origin_y_cm). cm_per_meter_x/y is the plan scale (100 = true scale; y defaults
            to x). The plan's own north angle is applied on top, so on a north-up plan
            +x is east and +y is north; rotation_deg is an extra clockwise turn.
            (calibrate_georeference on a bare plan follows the same rule: rotation_deg 0,
            the plan's north applied on top.) north_lock=true stores the plan's north at
            this moment as fit_north_angle_deg: the conversion then keeps what it is now
            when the plan's north changes later (false: it follows the plan's north).
            A satellite import (load_satellite_background, File > Load Satellite
            Background) stores the same georeference as passing the picture's centre
            lat/lon at the canvas centre, rotation_deg = minus the plan's north angle and
            north_lock=true, inside the import's one undo step. Replaces any previous anchor and its calibration;
            clear_georeference removes it. Numbers must be finite; latitude
            within +-89.9, longitude within +-180. One undoable step.

            Args:
                origin_lat: Latitude of the anchor point, degrees.
                origin_lon: Longitude of the anchor point, degrees.
                origin_x_cm: Scene X of the anchor point, cm.
                origin_y_cm: Scene Y of the anchor point, cm.
                cm_per_meter_x: Plan centimetres per ground metre along x.
                cm_per_meter_y: Same along y (defaults to cm_per_meter_x).
                rotation_deg: Extra clockwise rotation of the mapping, degrees.
                north_lock: Lock the conversion to the plan's current north angle.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_georeference",
                    origin_lat=origin_lat,
                    origin_lon=origin_lon,
                    origin_x_cm=origin_x_cm,
                    origin_y_cm=origin_y_cm,
                    cm_per_meter_x=cm_per_meter_x,
                    cm_per_meter_y=cm_per_meter_y,
                    rotation_deg=rotation_deg,
                    north_lock=north_lock,
                )
            )
            return GeoreferenceResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def clear_georeference() -> GeoreferenceResult:
            """Remove the plan's georeference (one undoable step), as File > Clear
            Georeference does.

            The plan's anchor, its control points and its calibration go; one Ctrl+Z
            brings them back. A satellite background keeps the coordinates of its own
            picture centre (list_background_images); remove_background_image removes them.

            Fails if the plan has no georeference.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("clear_georeference")
            )
            return GeoreferenceResult(**result)

        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=False)
        async def calibrate_georeference(
            control_points: list[dict[str, Any]],
            append: StrictBool = False,
            fit: Literal["similarity", "affine"] = "similarity",
        ) -> GeoreferenceResult:
            """Calibrate the georeference with ground-control points and report the error.

            Each control point pairs a GPS position with the scene position it really has:
            {"lat", "lon", "x_cm", "y_cm", optional "label"}; x_cm and y_cm are scene cm
            within +-100000 (the largest canvas side). One point locks the
            translation; two or more fit the least-squares similarity (translation,
            rotation, one uniform scale; it cannot mirror or skew the plan). fit="affine"
            is an explicit choice for a full 2-D affine (at least three points that are
            not collinear; a result that would mirror the plan is refused). The reply lists
            every point's residual error in cm and the RMS error, or null for both with a
            note when the fit has no redundancy (one point, two for a similarity, three
            for an affine): it then passes through the points by construction, so zero
            residuals say nothing about accuracy. With no georeference yet, the first
            point becomes the origin at true scale with rotation_deg 0, so the plan's north
            applies on top, exactly as in set_georeference. The fit keeps the north the
            georeference is already locked to (a satellite binding, an earlier calibration,
            north_lock), else it is locked to the plan's north at that moment; either way
            it is reported as fit_north_angle_deg and a later north change does not move
            it. append=false (default) replaces the stored control points; true adds to
            them. Every point must be a different place: two points less than 1 mm apart
            on the ground (lat/lon) or on the plan (each axis at its own scale) are refused,
            also a new point that repeats a kept one with append=true, so a repeated point
            never counts as redundancy. At most 64 points; a collinear set is refused for
            an affine. One undoable step.

            Args:
                control_points: The ground-control pairs.
                append: Keep the plan's existing control points and add these.
                fit: "similarity" (default) or "affine" (explicit opt-in).
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "calibrate_georeference",
                    control_points=control_points,
                    append=append,
                    fit=fit,
                )
            )
            return GeoreferenceResult(**result)
