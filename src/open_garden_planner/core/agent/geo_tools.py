"""Qt-free helpers behind the georeference agent tools.

The app-side bodies (``ui/operations/plan.py``) run on the Qt main thread and apply ONE
undoable command; everything that can be decided without Qt - the georeference read
view, building and calibrating a georeference from tool arguments - lives here so it
is unit-testable and shared.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from open_garden_planner.core.georeference import (
    MAX_CONTROL_POINTS,
    ControlPoint,
    GeoreferenceError,
    PlanGeoreference,
    fit_affine_calibration,
    georeference_bounds,
)


def georeference_view(
    georef: PlanGeoreference | None,
    north_angle_deg: float,
    canvas_width_cm: float,
    canvas_height_cm: float,
) -> dict[str, Any]:
    """The read view: the anchor, the canvas's corners in (lat, lon), conversion status."""
    if georef is None:
        return {
            "configured": False,
            "georeference": None,
            "north_angle_deg": north_angle_deg,
            "bounds": None,
            "bounds_note": None,
            "conversion": "unavailable: no georeference is set (set_georeference or "
            "import a satellite background)",
        }
    locked = georef.fit_north_angle_deg is not None
    try:
        bounds: dict[str, Any] | None = georeference_bounds(
            georef, canvas_width_cm, canvas_height_cm, north_angle_deg=north_angle_deg
        )
        bounds_note = None
    except GeoreferenceError as error:
        # a canvas corner beyond the projection's reach (past a pole): the read still works
        bounds = None
        bounds_note = f"canvas corners unavailable: {error}"
    return {
        "configured": True,
        "georeference": georef.to_dict(),
        "north_angle_deg": north_angle_deg,
        "calibrated": georef.affine_matrix is not None,
        "fit_north_angle_deg": georef.fit_north_angle_deg,
        "north_locked": locked,
        "calibration_note": (
            f"locked to north {georef.fit_north_angle_deg} (set when it was calibrated, "
            "bound to a satellite picture or set with north_lock); changing the plan's "
            "north does not move the conversion"
            if locked
            else "set by hand without north_lock: the conversion follows the plan's current "
            "north, so changing north moves it; set_georeference(north_lock=true) or "
            "calibrate_georeference locks it"
        ),
        "control_point_count": len(georef.control_points),
        "bounds": bounds,
        "bounds_note": bounds_note,
        "conversion": "ok: scene (x_cm, y_cm) <-> (lat, lon), +x east / +y north on a "
        "north-up plan; the plan's north angle is applied automatically",
    }


def build_georeference(
    *,
    origin_lat: float,
    origin_lon: float,
    origin_x_cm: float = 0.0,
    origin_y_cm: float = 0.0,
    cm_per_meter_x: float = 100.0,
    cm_per_meter_y: float | None = None,
    rotation_deg: float = 0.0,
    fit_north_angle_deg: float | None = None,
) -> PlanGeoreference:
    """A fresh (uncalibrated) georeference from tool arguments; ``GeoreferenceError`` if bad.

    ``fit_north_angle_deg`` locks it to that north (``set_georeference(north_lock=True)``
    passes the plan's north at that moment); ``None`` leaves it following the plan's north.
    """
    return PlanGeoreference(
        origin_lat=origin_lat,
        origin_lon=origin_lon,
        origin_x_cm=origin_x_cm,
        origin_y_cm=origin_y_cm,
        cm_per_meter_x=cm_per_meter_x,
        cm_per_meter_y=cm_per_meter_x if cm_per_meter_y is None else cm_per_meter_y,
        rotation_deg=rotation_deg,
        fit_north_angle_deg=fit_north_angle_deg,
    )


def calibrate(
    current: PlanGeoreference | None,
    new_points: Sequence[Mapping[str, Any]],
    north_angle_deg: float,
    *,
    append: bool,
    fit: str = "similarity",
) -> tuple[PlanGeoreference, dict[str, Any]]:
    """Fit control points and report per-point residuals (cm).

    ``current`` may be None: the first point then becomes the origin at true scale, so an
    agent can georeference a bare plan from nothing but ground-control pairs. A previous
    correction is replaced, never composed; ``append`` keeps the existing control points.
    ``fit`` is ``"similarity"`` (default: rotation, one scale and translation, never
    mirrored) or ``"affine"`` (explicit: at least three points that are not collinear).

    With no redundancy (one point, two for a similarity, three for an affine) the fit
    passes through the points by construction: ``rms_error_cm`` and ``max_error_cm`` are
    then ``None`` and a note says so, instead of a zero that reads like perfect accuracy.
    A point that repeats another one's GPS or scene position (also one of the kept points
    with ``append``) is refused (``fit_affine_calibration``), so it never counts as
    redundancy. The fit keeps the north ``current`` is locked to; an unlocked or new
    georeference is locked to ``north_angle_deg``.
    """
    # the cheapest checks first: a hostile call must not make the server parse thousands
    existing = len(current.control_points) if current is not None and append else 0
    if existing + len(new_points) > MAX_CONTROL_POINTS:
        raise GeoreferenceError(f"at most {MAX_CONTROL_POINTS} control points")
    if not new_points:
        raise GeoreferenceError("at least one control point is required")
    points = [ControlPoint.from_dict(p) for p in new_points]
    if current is None:
        first = points[0]
        current = PlanGeoreference(
            origin_lat=first.lat,
            origin_lon=first.lon,
            origin_x_cm=first.x_cm,
            origin_y_cm=first.y_cm,
            # rotation_deg stays 0, exactly as set_georeference's default: the plan's
            # north applies on top (ADR-086).
        )
    all_points = [*current.control_points, *points] if append else points
    result = fit_affine_calibration(
        current, all_points, north_angle_deg=north_angle_deg, method=fit
    )
    measured = result.rms_error_cm is not None
    report = {
        "method": result.method,
        "point_count": len(all_points),
        "redundancy": result.redundancy,
        "rms_error_cm": result.rms_error_cm,
        "max_error_cm": max(result.residuals_cm) if measured else None,
        "note": None if measured else (
            "no redundancy: the fit passes through the control points by construction, so "
            "the zero residuals say nothing about accuracy; add more points to measure it"
        ),
        "residuals_cm": [
            {"label": p.label, "lat": p.lat, "lon": p.lon, "error_cm": err}
            for p, err in zip(all_points, result.residuals_cm, strict=True)
        ],
    }
    return result.georeference, report


__all__ = [
    "build_georeference",
    "calibrate",
    "georeference_view",
]
