"""Qt-free plan georeferencing: WGS84 (lat, lon) <-> CAD scene (x_cm, y_cm).

The plan stays a metric CAD drawing; this module is the bridge that says where on
Earth a scene point lies and back. It is *plan-level data only* - no object coordinate
is ever rewritten - and it is an additive top-level key (``georeference``, next to
``north_angle_deg``) in the ``.ogp`` file. A file that carries it is stamped file format
1.5, so a build from before this feature refuses the file instead of silently dropping
the anchor when it saves; a plan without one stays 1.4.

Frames (ADR-002, ADR-037 addendum, §8.20):

- Scene coordinates are centimetres in the CAD Y-up frame (+y is plan-up).
- ``north_angle_deg`` is the direction of TRUE NORTH on the plan, clockwise from
  plan-up (0 = north up, 90 = north to the right) - the plan's own setting, passed in
  by the caller. With it the east and north unit vectors in the scene are
  ``(cos a, -sin a)`` and ``(sin a, cos a)``; at ``a = 0`` that is +x = East, +y = North.
- ``rotation_deg`` is an extra turn of the same kind owned by the georeference itself
  (a satellite bound while the plan's north was turned stores the compensation here).
- ``fit_north_angle_deg`` is the plan's north angle at the moment the georeference was
  fitted or bound. Whenever it is set the georeference LOCKS to it (ADR-086): the control
  points and a satellite picture are ground truth, so a later ``SetPlanNorthCommand``
  cannot rotate the mapping under them. One set by hand (``set_georeference``) has no
  lock and follows the plan's north, unless it was set with ``north_lock``.

Projection: a local tangent plane at ``origin_lat`` using the WGS84 meridional and
prime-vertical radii of curvature. Its horizontal error grows with the square of the
distance from the origin; measured against the exact ellipsoid (ECEF to ENU) at 52.5
degrees north, a point 50 m, 100 m or 500 m due east of the origin is off by 0.25 mm,
1.0 mm or 25 mm (due north: under 0.2 mm), the worst bearing at that distance by 0.29 mm,
1.2 mm or 29 mm, and a point that far east AND as far north (1.41 times as far away) by
0.57 mm, 2.3 mm or 57 mm; far below GPS accuracy at property scales. A scene point that
would map beyond a pole raises instead of returning an impossible latitude.
Ground-control points (:func:`fit_affine_calibration`) add a residual 2-D correction in
scene cm on top of that base projection: a similarity (rotation, one scale, translation)
by default, a full affine only on request.

Standard library only (plus the canvas limit of ``core.plan_io``); every numeric input
rejects booleans, ``NaN`` and ``Inf``.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from open_garden_planner.core.plan_io import MAX_CANVAS_CM

# WGS84 ellipsoid constants
_WGS84_A_M = 6378137.0
_WGS84_F = 1.0 / 298.257223563
_WGS84_E2 = 2.0 * _WGS84_F - _WGS84_F * _WGS84_F

#: Beyond this latitude a degree of longitude is too short for the local tangent
#: plane to invert meaningfully (the poles themselves are singular).
MAX_ORIGIN_LAT_DEG = 89.9
#: A scene point maps to GPS only while it lies less than this many degrees of longitude
#: east or west of the origin: from half the way round on, the wrapped longitude would
#: map back to a different scene point (the conversion would not be invertible).
MAX_LON_OFFSET_DEG = 180.0
#: Most ground-control points a georeference keeps (a hostile file must not grow one).
MAX_CONTROL_POINTS = 64
#: The residual correction must stay a plausible map correction, not a degenerate or
#: mirrored one: its determinant, relative to its own size, must be positive and not tiny.
_MIN_REL_DET = 1e-9
#: The residual's effective linear scale (the RMS singular value) must stay finite and
#: plausible. A 1e-100 matrix is non-singular by the relative test but collapses every
#: position onto one point; a 1e100 one destroys the same precision from the other side.
MIN_RESIDUAL_SCALE = 1e-6
MAX_RESIDUAL_SCALE = 1e6
#: A control point's label is a short caption, never a document.
MAX_LABEL_CHARS = 200
#: A control point's scene position lies within this many cm of the scene origin on each
#: axis: the largest canvas side (``plan_io.MAX_CANVAS_CM``), so a point can sit anywhere
#: on the largest plan and as far again off it to the west or south, and every fit stays
#: far from floating-point overflow.
MAX_SCENE_CM = MAX_CANVAS_CM
#: A residual correction's translation is a scene displacement, not a place: twice the
#: canvas limit still covers a fit that reaches from one edge to the other, while 1e20
#: (finite, but far beyond any scene) would destroy the centimetre resolution the plan
#: promises.
MAX_RESIDUAL_TRANSLATION_CM = 2.0 * MAX_SCENE_CM
#: The plan scale (scene cm per ground metre) must stay a plausible one: 1e-2 is a plan
#: of a whole region, 1e6 a plan a million times true size; either end is a typo.
MIN_CM_PER_METER = 1e-2
MAX_CM_PER_METER = 1e6


class GeoreferenceError(ValueError):
    """Raised when georeference data or calibration inputs are invalid."""


def _require_finite(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GeoreferenceError(f"{name} must be a finite number")
    try:
        result = float(value)
    except OverflowError as error:  # a 400-digit integer in a hostile file
        raise GeoreferenceError(f"{name} must be finite") from error
    if not math.isfinite(result):
        raise GeoreferenceError(f"{name} must be finite")
    return result


def _require_scene_cm(value: Any, name: str) -> float:
    result = _require_finite(value, name)
    if abs(result) > MAX_SCENE_CM:
        raise GeoreferenceError(f"{name} must be within ±{MAX_SCENE_CM:g} cm")
    return result


def _require_lat_lon(lat: Any, lon: Any) -> tuple[float, float]:
    lat_f = _require_finite(lat, "lat")
    lon_f = _require_finite(lon, "lon")
    if not -90.0 <= lat_f <= 90.0:
        raise GeoreferenceError(f"lat out of range [-90, 90]: {lat_f}")
    if not -180.0 <= lon_f <= 180.0:
        raise GeoreferenceError(f"lon out of range [-180, 180]: {lon_f}")
    return lat_f, lon_f


def _finite_pair(first: float, second: float, what: str) -> tuple[float, float]:
    """An output pair, or an error: huge finite inputs overflow to ``inf``/``nan``."""
    if not (math.isfinite(first) and math.isfinite(second)):
        raise GeoreferenceError(f"{what} is not finite (input out of range)")
    return first, second


def meters_per_degree(lat_deg: float) -> tuple[float, float]:
    """Return ``(meters_per_deg_lat, meters_per_deg_lon)`` on WGS84 at ``lat_deg``."""
    phi = math.radians(lat_deg)
    sin_phi = math.sin(phi)
    cos_phi = math.cos(phi)
    denom = math.sqrt(1.0 - _WGS84_E2 * sin_phi * sin_phi)
    meridional_r = _WGS84_A_M * (1.0 - _WGS84_E2) / (denom * denom * denom)
    prime_vertical_r = _WGS84_A_M / denom
    rad = math.pi / 180.0
    return meridional_r * rad, prime_vertical_r * cos_phi * rad


@dataclass(frozen=True)
class ControlPoint:
    """A matched ground-control pair between WGS84 GPS and CAD scene cm."""

    lat: float
    lon: float
    x_cm: float
    y_cm: float
    label: str = ""

    def __post_init__(self) -> None:
        _require_lat_lon(self.lat, self.lon)
        _require_scene_cm(self.x_cm, "x_cm")
        _require_scene_cm(self.y_cm, "y_cm")
        if not isinstance(self.label, str):
            raise GeoreferenceError("label must be a string")
        if len(self.label) > MAX_LABEL_CHARS:
            raise GeoreferenceError(f"label must be at most {MAX_LABEL_CHARS} characters")

    def to_dict(self) -> dict[str, Any]:
        return {
            "lat": self.lat,
            "lon": self.lon,
            "x_cm": self.x_cm,
            "y_cm": self.y_cm,
            "label": self.label,
        }

    @classmethod
    def from_dict(cls, data: Any) -> ControlPoint:
        if not isinstance(data, Mapping):
            raise GeoreferenceError("control point must be an object")
        lat, lon = _require_lat_lon(data.get("lat"), data.get("lon"))
        label = data.get("label", "")
        if not isinstance(label, str):
            raise GeoreferenceError("label must be a string")
        if len(label) > MAX_LABEL_CHARS:
            raise GeoreferenceError(f"label must be at most {MAX_LABEL_CHARS} characters")
        return cls(
            lat=lat,
            lon=lon,
            x_cm=_require_scene_cm(data.get("x_cm"), "x_cm"),
            y_cm=_require_scene_cm(data.get("y_cm"), "y_cm"),
            label=label,
        )


Affine = tuple[float, float, float, float, float, float]


def _check_residual_matrix(vals: list[float]) -> None:
    """The residual ``(a, b, tx, c, d, ty)`` must be a proper (non-mirroring), invertible one."""
    a, b, c, d = vals[0], vals[1], vals[3], vals[4]
    tx, ty = vals[2], vals[5]
    det = a * d - b * c
    size = a * a + b * b + c * c + d * d
    if not math.isfinite(det) or not math.isfinite(size):
        raise GeoreferenceError("affine_matrix is not finite")
    if abs(tx) > MAX_RESIDUAL_TRANSLATION_CM or abs(ty) > MAX_RESIDUAL_TRANSLATION_CM:
        raise GeoreferenceError(
            f"affine_matrix translation must be within "
            f"±{MAX_RESIDUAL_TRANSLATION_CM:g} cm"
        )
    if det < 0.0:
        raise GeoreferenceError("affine_matrix mirrors the plan")
    if det <= _MIN_REL_DET * size:
        raise GeoreferenceError("affine_matrix is singular")
    # Both singular values, not their RMS: a matrix can have one healthy direction and a
    # 2e-15 one hidden behind it, collapsing latitude while the RMS looks plausible.
    root = math.sqrt(max(size * size - 4.0 * det * det, 0.0))
    s_max = math.sqrt(max((size + root) / 2.0, 0.0))
    # det / s_max recovers the smaller singular value without the cancellation that
    # sqrt((trace - root)/2) suffers at a 1e8 scale ratio. The determinant is positive
    # (checked above), so this is exact in the same sense as s_max.
    s_min = det / s_max if s_max > 0.0 else 0.0
    if not (s_min >= MIN_RESIDUAL_SCALE and s_max <= MAX_RESIDUAL_SCALE):
        raise GeoreferenceError(
            f"affine_matrix linear scale must be within "
            f"[{MIN_RESIDUAL_SCALE:g}, {MAX_RESIDUAL_SCALE:g}] on both axes"
        )


@dataclass(frozen=True)
class PlanGeoreference:
    """Plan-level anchor mapping WGS84 (lat, lon) to CAD scene (x_cm, y_cm).

    ``origin_lat/lon`` is the GPS position of the scene point
    ``(origin_x_cm, origin_y_cm)``. ``cm_per_meter_x/y`` are the plan's centimetres
    per ground metre (100 for a true-scale plan). ``affine_matrix``, when present, is
    a 6-tuple ``(a, b, tx, c, d, ty)`` applied in scene cm on top of the base
    projection: ``x = a*x0 + b*y0 + tx``, ``y = c*x0 + d*y0 + ty``.
    """

    origin_lat: float
    origin_lon: float
    origin_x_cm: float = 0.0
    origin_y_cm: float = 0.0
    cm_per_meter_x: float = 100.0
    cm_per_meter_y: float = 100.0
    rotation_deg: float = 0.0
    control_points: tuple[ControlPoint, ...] = ()
    affine_matrix: Affine | None = None
    fit_north_angle_deg: float | None = None

    def effective_north(self, plan_north_deg: float) -> float:
        """The north angle the projection uses: the lock (fit or bind time), else the plan's."""
        if self.fit_north_angle_deg is not None:
            return self.fit_north_angle_deg
        return plan_north_deg

    def __post_init__(self) -> None:
        lat, _lon = _require_lat_lon(self.origin_lat, self.origin_lon)
        if abs(lat) > MAX_ORIGIN_LAT_DEG:
            raise GeoreferenceError(
                f"origin_lat must be within ±{MAX_ORIGIN_LAT_DEG} degrees"
            )
        _require_scene_cm(self.origin_x_cm, "origin_x_cm")
        _require_scene_cm(self.origin_y_cm, "origin_y_cm")
        sx = _require_finite(self.cm_per_meter_x, "cm_per_meter_x")
        sy = _require_finite(self.cm_per_meter_y, "cm_per_meter_y")
        if not (MIN_CM_PER_METER <= sx <= MAX_CM_PER_METER
                and MIN_CM_PER_METER <= sy <= MAX_CM_PER_METER):
            raise GeoreferenceError(
                f"cm_per_meter_x and cm_per_meter_y must be within "
                f"[{MIN_CM_PER_METER:g}, {MAX_CM_PER_METER:g}]"
            )
        _require_finite(self.rotation_deg, "rotation_deg")
        if len(self.control_points) > MAX_CONTROL_POINTS:
            raise GeoreferenceError(f"at most {MAX_CONTROL_POINTS} control points")
        for point in self.control_points:
            if not isinstance(point, ControlPoint):
                raise GeoreferenceError("control_points must be ControlPoint values")
        if self.affine_matrix is not None:
            if len(self.affine_matrix) != 6:
                raise GeoreferenceError("affine_matrix must have 6 finite values")
            vals = [
                _require_finite(v, f"affine_matrix[{i}]")
                for i, v in enumerate(self.affine_matrix)
            ]
            _check_residual_matrix(vals)
        if self.fit_north_angle_deg is not None:
            _require_finite(self.fit_north_angle_deg, "fit_north_angle_deg")

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "origin_lat": self.origin_lat,
            "origin_lon": self.origin_lon,
            "origin_x_cm": self.origin_x_cm,
            "origin_y_cm": self.origin_y_cm,
            "cm_per_meter_x": self.cm_per_meter_x,
            "cm_per_meter_y": self.cm_per_meter_y,
            "rotation_deg": self.rotation_deg,
        }
        if self.control_points:
            result["control_points"] = [cp.to_dict() for cp in self.control_points]
        if self.affine_matrix is not None:
            result["affine_matrix"] = list(self.affine_matrix)
        if self.fit_north_angle_deg is not None:
            result["fit_north_angle_deg"] = self.fit_north_angle_deg
        return result

    @classmethod
    def from_dict(cls, data: Any) -> PlanGeoreference:
        """Parse and validate a stored georeference; raises :class:`GeoreferenceError`."""
        if not isinstance(data, Mapping):
            raise GeoreferenceError("georeference must be an object")
        # Default only an ABSENT field: a stored ``null``/``false``/``0`` is malformed and
        # must reach the type check, not be treated as an empty collection.
        raw_cps = data.get("control_points", [])
        if not isinstance(raw_cps, (list, tuple)):
            raise GeoreferenceError("control_points must be a list")
        if len(raw_cps) > MAX_CONTROL_POINTS:
            raise GeoreferenceError(f"at most {MAX_CONTROL_POINTS} control points")
        raw_aff = data.get("affine_matrix")
        affine: Affine | None = None
        if raw_aff is not None:
            if not isinstance(raw_aff, (list, tuple)) or len(raw_aff) != 6:
                raise GeoreferenceError("affine_matrix must be a 6-element list")
            v = [_require_finite(x, f"affine_matrix[{i}]") for i, x in enumerate(raw_aff)]
            affine = (v[0], v[1], v[2], v[3], v[4], v[5])
        raw_fit = data.get("fit_north_angle_deg")
        fit_north = None if raw_fit is None else _require_finite(raw_fit, "fit_north_angle_deg")
        return cls(
            origin_lat=_require_finite(data.get("origin_lat"), "origin_lat"),
            origin_lon=_require_finite(data.get("origin_lon"), "origin_lon"),
            origin_x_cm=_require_finite(data.get("origin_x_cm", 0.0), "origin_x_cm"),
            origin_y_cm=_require_finite(data.get("origin_y_cm", 0.0), "origin_y_cm"),
            cm_per_meter_x=_require_finite(data.get("cm_per_meter_x", 100.0), "cm_per_meter_x"),
            cm_per_meter_y=_require_finite(data.get("cm_per_meter_y", 100.0), "cm_per_meter_y"),
            rotation_deg=_require_finite(data.get("rotation_deg", 0.0), "rotation_deg"),
            control_points=tuple(ControlPoint.from_dict(cp) for cp in raw_cps),
            affine_matrix=affine,
            fit_north_angle_deg=fit_north,
        )


def georeference_from_plan(value: object) -> PlanGeoreference | None:
    """The georeference a loaded plan carries, or ``None`` for a missing/bad one.

    Load is a trust boundary (like ``plan_north.north_angle_from_plan``): an
    unreadable value is dropped with a log line rather than keeping the plan from
    opening. A non-finite number never reaches here - ``plan_io`` refuses it.
    """
    if value is None:
        return None
    try:
        return PlanGeoreference.from_dict(value)
    except GeoreferenceError:
        import logging

        logging.getLogger(__name__).warning("plan georeference: ignoring an invalid value")
        return None


def _wrap_lon_delta(delta_deg: float) -> float:
    """A longitude difference folded into [-180, 180], the short way.

    Exactly +180 stays +180 (and -180 stays -180). They are the same meridian, but
    keeping the sign lets a scene point at the eastern edge of the supported projection
    round trip to the same scene point instead of flipping to the western side.
    """
    wrapped = (delta_deg + 180.0) % 360.0 - 180.0
    if wrapped == -180.0 and delta_deg > 0.0:
        return 180.0
    return wrapped


def _wrap_lon(lon_deg: float) -> float:
    """A longitude folded into [-180, 180], preserving the sign at the antimeridian."""
    return _wrap_lon_delta(lon_deg)


def _theta_radians(north_deg: float, rotation_deg: float) -> float:
    """The projection turn in radians, with each angle reduced before the addition.

    ``rotation_deg`` and a locked north angle can be any finite number a hostile file
    stores. Adding two values near 1e308 would overflow to ``inf`` and ``math.cos`` would
    raise ``ValueError``; reducing each modulo 360 first is the same angle and stays
    finite.
    """
    return math.radians((north_deg % 360.0 + rotation_deg % 360.0) % 360.0)


def _base_gps_to_scene(
    lat: float, lon: float, georef: PlanGeoreference, north_angle_deg: float
) -> tuple[float, float]:
    """Project WGS84 to scene cm WITHOUT the residual correction."""
    m_per_lat, m_per_lon = meters_per_degree(georef.origin_lat)
    north_m = (lat - georef.origin_lat) * m_per_lat
    east_m = _wrap_lon_delta(lon - georef.origin_lon) * m_per_lon
    theta = _theta_radians(north_angle_deg, georef.rotation_deg)
    cos_t, sin_t = math.cos(theta), math.sin(theta)
    # east = (cos t, -sin t), north = (sin t, cos t) in the plan frame.
    x_rel_m = east_m * cos_t + north_m * sin_t
    y_rel_m = -east_m * sin_t + north_m * cos_t
    return (
        georef.origin_x_cm + x_rel_m * georef.cm_per_meter_x,
        georef.origin_y_cm + y_rel_m * georef.cm_per_meter_y,
    )


def gps_to_scene(
    lat: float, lon: float, georef: PlanGeoreference, *, north_angle_deg: float
) -> tuple[float, float]:
    """Convert WGS84 ``(lat, lon)`` to CAD scene ``(x_cm, y_cm)``.

    ``north_angle_deg`` is the plan's own north (``ProjectManager.north_angle_deg``). It has
    no default on purpose: a caller that forgets it would be silently wrong for any plan
    whose north is turned. A georeference that is locked to its own north ignores it.
    """
    lat_f, lon_f = _require_lat_lon(lat, lon)
    north_f = georef.effective_north(_require_finite(north_angle_deg, "north_angle_deg"))
    x0, y0 = _base_gps_to_scene(lat_f, lon_f, georef, north_f)
    if georef.affine_matrix is None:
        return _finite_pair(x0, y0, "scene position")
    a, b, tx, c, d, ty = georef.affine_matrix
    return _finite_pair(a * x0 + b * y0 + tx, c * x0 + d * y0 + ty, "scene position")


def scene_to_gps(
    x_cm: float, y_cm: float, georef: PlanGeoreference, *, north_angle_deg: float
) -> tuple[float, float]:
    """Convert CAD scene ``(x_cm, y_cm)`` to WGS84 ``(lat, lon)`` - the exact inverse.

    ``north_angle_deg`` is required, as in :func:`gps_to_scene`. A scene point the
    projection cannot invert uniquely raises :class:`GeoreferenceError`: one beyond a
    pole, or one more than :data:`MAX_LON_OFFSET_DEG` degrees of longitude east or west
    of the origin (its longitude would wrap and map back to another scene point). A point
    exactly 180 degrees away round trips when the wrapped longitude keeps that same
    short-way delta from the origin; otherwise the seam check refuses it rather than
    answer the opposite side.
    """
    x_f = _require_finite(x_cm, "x_cm")
    y_f = _require_finite(y_cm, "y_cm")
    north_f = georef.effective_north(_require_finite(north_angle_deg, "north_angle_deg"))

    if georef.affine_matrix is not None:
        a, b, tx, c, d, ty = georef.affine_matrix
        det = a * d - b * c
        dx, dy = x_f - tx, y_f - ty
        x0 = (d * dx - b * dy) / det
        y0 = (-c * dx + a * dy) / det
    else:
        x0, y0 = x_f, y_f

    x_rel_m = (x0 - georef.origin_x_cm) / georef.cm_per_meter_x
    y_rel_m = (y0 - georef.origin_y_cm) / georef.cm_per_meter_y
    theta = _theta_radians(north_f, georef.rotation_deg)
    cos_t, sin_t = math.cos(theta), math.sin(theta)
    east_m = x_rel_m * cos_t - y_rel_m * sin_t
    north_m = x_rel_m * sin_t + y_rel_m * cos_t

    m_per_lat, m_per_lon = meters_per_degree(georef.origin_lat)
    lat, delta_lon = _finite_pair(
        georef.origin_lat + north_m / m_per_lat,
        east_m / m_per_lon,
        "GPS position",
    )
    if not -MAX_LON_OFFSET_DEG <= delta_lon <= MAX_LON_OFFSET_DEG:
        # Half the way round in longitude or more: the wrapped longitude would map back
        # to a different scene point, so the conversion would not be invertible.
        raise GeoreferenceError(
            f"the scene point lies {abs(delta_lon):.6g} degrees of longitude from the "
            "georeference's origin, half the way round the Earth or more: it is too far "
            "from the origin for this projection"
        )
    lon = georef.origin_lon + delta_lon
    wrapped_lon = _wrap_lon(lon)
    # The sum can round onto the other side of the seam: an origin at 0 with a delta a
    # hair below +180 becomes exactly 180, which used to wrap to -180 and send the
    # inverse to the opposite scene point. Only accept a longitude whose short-way delta
    # from the origin is still the one this scene point produced.
    if not math.isclose(
        _wrap_lon_delta(wrapped_lon - georef.origin_lon),
        delta_lon,
        rel_tol=0.0,
        abs_tol=1e-9,
    ):
        raise GeoreferenceError(
            f"the scene point lies at the longitude seam ({delta_lon:.6g} degrees from "
            "the georeference's origin): its longitude would be stored on the opposite "
            "side of the antimeridian and would not map back to the same scene point"
        )
    if not -90.0 <= lat <= 90.0:
        raise GeoreferenceError(
            f"the scene point maps to latitude {lat:.6g}, beyond the pole: it is too far "
            "from the georeference's origin for this projection"
        )
    return lat, wrapped_lon


@dataclass(frozen=True)
class CalibrationResult:
    """Result of fitting ground-control points onto a :class:`PlanGeoreference`.

    ``redundancy`` is the number of measurements beyond the unknowns the fit solves for
    (``2 * points - unknowns``). With none (a single point, two points for a similarity,
    three for an affine) the fit passes through the points by construction, so the
    residuals are zero without saying anything about accuracy: ``rms_error_cm`` is then
    ``None`` and ``residuals_cm`` only repeats that zero.
    """

    georeference: PlanGeoreference
    residuals_cm: tuple[float, ...]
    rms_error_cm: float | None
    method: str  # "translation" | "similarity" | "affine"
    redundancy: int


#: The fits :func:`fit_affine_calibration` offers; a full affine is an explicit choice.
FIT_METHODS = ("similarity", "affine")
#: Below this share of the larger principal spread the points count as collinear for a full
#: affine (relative, so the test does not depend on the plan's size or units). 1e-3 means
#: the points spread at least about 3 % as far across their line as along it: closer to a
#: line than that, the across-the-line scale and any mirroring are fitted from noise.
_MIN_SPREAD_RATIO = 1e-3


#: Two control points closer than this (metres on the ground, or the same distance on the
#: plan at its scale) are the same point. A millimetre is far below any GPS or tape
#: measurement, so two real points are never this close.
MIN_POINT_SEPARATION_M = 1e-3


def _refuse_repeated_points(pts: tuple[ControlPoint, ...], base: PlanGeoreference) -> None:
    """Refuse a control point that repeats another one's GPS or scene position.

    A repeated pair adds measurements without adding information: counted, it would raise
    the redundancy and report a near-zero RMS error that says nothing about accuracy.
    """
    m_per_lat, m_per_lon = meters_per_degree(base.origin_lat)
    for j, later in enumerate(pts):
        for i in range(j):
            first = pts[i]
            ground_m = math.hypot(
                (later.lat - first.lat) * m_per_lat,
                _wrap_lon_delta(later.lon - first.lon) * m_per_lon,
            )
            if ground_m < MIN_POINT_SEPARATION_M:
                raise GeoreferenceError(
                    f"control points {i + 1} and {j + 1} are at the same GPS position (less "
                    f"than {MIN_POINT_SEPARATION_M * 1000:g} mm apart); each control point "
                    "must be a different place"
                )
            # Convert each axis with its OWN scale: a plan with 1000 cm/m east and 100 cm/m
            # north can have two points 0.5 cm apart east that are only 0.5 mm on the
            # ground. The smaller scale alone would call them 5 mm apart.
            scene_m = math.hypot(
                (later.x_cm - first.x_cm) / base.cm_per_meter_x,
                (later.y_cm - first.y_cm) / base.cm_per_meter_y,
            )
            if scene_m < MIN_POINT_SEPARATION_M:
                raise GeoreferenceError(
                    f"control points {i + 1} and {j + 1} are at the same scene position "
                    f"(less than {MIN_POINT_SEPARATION_M * 1000:g} mm apart at the plan's "
                    "scale); each control point must be a different place"
                )


def _fit_calibration(
    base: PlanGeoreference,
    control_points: Iterable[ControlPoint],
    *,
    north_angle_deg: float,
    method: str = "similarity",
) -> CalibrationResult:
    """Fit a residual correction from ``control_points`` onto ``base``.

    - 1 point: a pure translation lock. It keeps the linear part (rotation, scale) of
      ``base``'s existing correction, if any, and only moves the translation.
    - 2 or more points, ``method="similarity"`` (the default): the least-squares
      similarity (translation, rotation and ONE uniform scale). It cannot mirror the
      plan, and with more than two points it has redundancy, so the residuals mean
      something.
    - ``method="affine"``: the least-squares full 2-D affine, only when asked for and
      only with at least three points that are not collinear. It can skew the plan, so
      it is never chosen for the caller; a result that would mirror the plan is refused.

    Each control point must be a different place: two points less than
    :data:`MIN_POINT_SEPARATION_M` apart on the ground (from their lat/lon), or on the plan
    (their x/y at the plan's scale), are refused as the same point, so a repeated point
    can never pass for redundancy.

    The base projection's own correction (if any) is replaced, never composed, so
    re-calibrating is idempotent. The base is built on ``base.effective_north(north)``:
    the north the georeference is already locked to, or else the plan's ``north_angle_deg``,
    and the result is locked to that same angle. This matters for a single point, which
    only translates: it keeps ``rotation_deg`` from ``base``, and ``rotation_deg`` only
    means what it meant together with the north it was set against. Residuals are in
    scene cm.
    """
    pts = tuple(control_points)
    if not pts:
        raise GeoreferenceError("at least one control point is required")
    if len(pts) > MAX_CONTROL_POINTS:
        raise GeoreferenceError(f"at most {MAX_CONTROL_POINTS} control points")
    if method not in FIT_METHODS:
        raise GeoreferenceError(f"method must be one of {list(FIT_METHODS)}, got {method!r}")
    north_f = base.effective_north(_require_finite(north_angle_deg, "north_angle_deg"))
    _refuse_repeated_points(pts, base)

    src = [_base_gps_to_scene(cp.lat, cp.lon, base, north_f) for cp in pts]
    dst = [(cp.x_cm, cp.y_cm) for cp in pts]
    count = len(pts)
    mean_sx = sum(x for x, _ in src) / count
    mean_sy = sum(y for _, y in src) / count
    mean_dx = sum(x for x, _ in dst) / count
    mean_dy = sum(y for _, y in dst) / count
    cs = [(x - mean_sx, y - mean_sy) for x, y in src]
    cd = [(x - mean_dx, y - mean_dy) for x, y in dst]

    if method == "affine" and count < 3:
        # An explicit affine is a request for a full affine; one point never becomes a
        # silent translation just because the caller named a stronger fit.
        raise GeoreferenceError("a full affine needs at least three control points")

    matrix: Affine
    if count == 1:
        # One point fixes only a translation: the linear part (rotation and scale) an
        # earlier fit found is kept, so the refit moves the anchor and nothing else.
        used = "translation"
        unknowns = 2
        la, lb, _tx, lc, ld, _ty = (
            base.affine_matrix if base.affine_matrix is not None
            else (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
        )
        sx0, sy0 = src[0]
        matrix = (la, lb, dst[0][0] - (la * sx0 + lb * sy0),
                  lc, ld, dst[0][1] - (lc * sx0 + ld * sy0))
    elif method == "similarity":
        used = "similarity"
        unknowns = 4
        spread_src = sum(x * x + y * y for x, y in cs)
        spread_dst = sum(x * x + y * y for x, y in cd)
        # The centred spread is the only scale-free test: a threshold that grows with the
        # absolute position rejects two points 1.5 mm apart at x=90,000 cm while accepting
        # the same pair at x=0. `_refuse_repeated_points` has already measured the actual
        # separation, so here only a zero spread means the arithmetic collapsed the pair.
        if spread_src <= 0.0:
            raise GeoreferenceError("the control points share the same GPS location")
        if spread_dst <= 0.0:
            raise GeoreferenceError("the control points share the same scene location")
        a = sum(sx * dx + sy * dy for (sx, sy), (dx, dy) in zip(cs, cd, strict=True)) / spread_src
        b = sum(sx * dy - sy * dx for (sx, sy), (dx, dy) in zip(cs, cd, strict=True)) / spread_src
        tx = mean_dx - (a * mean_sx - b * mean_sy)
        ty = mean_dy - (b * mean_sx + a * mean_sy)
        matrix = (a, -b, tx, b, a, ty)
    else:
        used = "affine"
        unknowns = 6
        if count < 3:
            raise GeoreferenceError("a full affine needs at least three control points")
        sxx = sum(x * x for x, _ in cs)
        syy = sum(y * y for _, y in cs)
        sxy = sum(x * y for x, y in cs)
        det_m = sxx * syy - sxy * sxy
        trace = sxx + syy
        if trace <= 0.0 or 4.0 * det_m / (trace * trace) < _MIN_SPREAD_RATIO:
            raise GeoreferenceError("the control points are collinear or degenerate")
        rx = sum(x * dx for (x, _), (dx, _) in zip(cs, cd, strict=True))
        ry = sum(y * dx for (_, y), (dx, _) in zip(cs, cd, strict=True))
        qx = sum(x * dy for (x, _), (_, dy) in zip(cs, cd, strict=True))
        qy = sum(y * dy for (_, y), (_, dy) in zip(cs, cd, strict=True))
        a = (syy * rx - sxy * ry) / det_m
        b = (-sxy * rx + sxx * ry) / det_m
        c = (syy * qx - sxy * qy) / det_m
        d = (-sxy * qx + sxx * qy) / det_m
        matrix = (a, b, mean_dx - a * mean_sx - b * mean_sy,
                  c, d, mean_dy - c * mean_sx - d * mean_sy)

    try:
        calibrated = PlanGeoreference(
            origin_lat=base.origin_lat,
            origin_lon=base.origin_lon,
            origin_x_cm=base.origin_x_cm,
            origin_y_cm=base.origin_y_cm,
            cm_per_meter_x=base.cm_per_meter_x,
            cm_per_meter_y=base.cm_per_meter_y,
            rotation_deg=base.rotation_deg,
            control_points=pts,
            affine_matrix=matrix,
            fit_north_angle_deg=north_f,
        )
    except GeoreferenceError as error:
        raise GeoreferenceError(f"control points give a degenerate calibration: {error}") from error

    residuals = tuple(
        math.hypot(px - cp.x_cm, py - cp.y_cm)
        for cp in pts
        for px, py in [gps_to_scene(cp.lat, cp.lon, calibrated, north_angle_deg=north_f)]
    )
    redundancy = 2 * count - unknowns
    rms = math.sqrt(sum(r * r for r in residuals) / len(residuals)) if redundancy > 0 else None
    return CalibrationResult(calibrated, residuals, rms, used, max(redundancy, 0))


def fit_affine_calibration(
    base: PlanGeoreference,
    control_points: Iterable[ControlPoint],
    *,
    north_angle_deg: float,
    method: str = "similarity",
) -> CalibrationResult:
    """Fit a residual correction from ``control_points`` onto ``base`` (see
    :func:`_fit_calibration` for the rules).

    Every failure is a :class:`GeoreferenceError`: an ``OverflowError``,
    ``ZeroDivisionError`` or other ``ValueError`` that the arithmetic of an extreme input
    still raises is converted, so a caller never sees a raw arithmetic error.
    """
    try:
        return _fit_calibration(
            base, control_points, north_angle_deg=north_angle_deg, method=method
        )
    except GeoreferenceError:
        raise
    except (OverflowError, ZeroDivisionError, ValueError) as error:
        raise GeoreferenceError(
            f"the control points give no usable calibration ({error})"
        ) from error


def georeference_bounds(
    georef: PlanGeoreference,
    canvas_width_cm: float,
    canvas_height_cm: float,
    *,
    north_angle_deg: float,
) -> dict[str, Any]:
    """The canvas rectangle's four corners (and centre) as ``(lat, lon)``.

    Corners are named by their scene position (south_west is scene ``(0, 0)``); with
    a turned north they are not the compass corners, so the compass extent
    (``min/max`` lat and lon) is reported as well.

    The longitude extent is crossing-aware: ``min_lon`` is the west edge and
    ``max_lon`` the east edge, measured the short way from the centre, so
    ``max_lon - min_lon`` is the true width even across the antimeridian. There one edge
    lies beyond +-180 (e.g. ``179.9999`` to ``180.0001``) and ``crosses_antimeridian``
    is true; the corners themselves keep longitudes folded into [-180, 180] (the sign
    at exactly 180 is preserved).
    """
    w = _require_finite(canvas_width_cm, "canvas_width_cm")
    h = _require_finite(canvas_height_cm, "canvas_height_cm")
    spots = {
        "south_west": (0.0, 0.0),
        "south_east": (w, 0.0),
        "north_east": (w, h),
        "north_west": (0.0, h),
        "center": (w / 2.0, h / 2.0),
    }
    corners = {
        name: scene_to_gps(x, y, georef, north_angle_deg=north_angle_deg) for name, (x, y) in spots.items()
    }
    lats = [lat for lat, _ in corners.values()]
    centre_lon = corners["center"][1]
    offsets = [_wrap_lon_delta(lon - centre_lon) for _, lon in corners.values()]
    west, east = centre_lon + min(offsets), centre_lon + max(offsets)
    return {
        "corners": {name: {"lat": lat, "lon": lon} for name, (lat, lon) in corners.items()},
        "min_lat": min(lats),
        "max_lat": max(lats),
        "min_lon": west,
        "max_lon": east,
        "crosses_antimeridian": west < -180.0 or east >= 180.0,
    }


def georeference_from_satellite(
    geo_metadata: Mapping[str, Any],
    anchor_x_cm: float,
    anchor_y_cm: float,
    *,
    north_angle_deg: float,
    scene_width_cm: float,
    scene_height_cm: float,
) -> PlanGeoreference:
    """The georeference of a plan whose satellite background is centred on a scene point.

    ``geo_metadata`` is what a satellite import stores on its ``BackgroundImageItem``:
    ``bbox_nw``/``bbox_se`` are the picture's WGS84 corners, which are also its scene
    corners. The picture is north-up, so the plan point ``(anchor_x_cm, anchor_y_cm)``
    is the picture's centre; ``rotation_deg`` cancels the plan's own north angle so the
    bound mapping reproduces the picture as it was placed. The binding is locked to that
    north (``fit_north_angle_deg``): the picture does not move, so a later change of the
    plan's north must not rotate the mapping under it.

    The two scales are derived from the picture's own corners, not assumed to be
    ``100`` on both axes. A Web-Mercator satellite picture is sized in spherical ground
    metres per pixel, while the tangent plane converts degrees with the WGS84 radii of
    curvature; on an equatorial picture the northing difference is about 3.35 m at
    500 m from the centre. Taking ``cm_per_meter_x/y`` from ``bbox_nw``/``bbox_se`` and
    the picture's scene size makes the picture's corners land on their true lat/lon.
    """
    if not isinstance(geo_metadata, Mapping):
        raise GeoreferenceError("satellite metadata must be an object")
    nw = geo_metadata.get("bbox_nw")
    se = geo_metadata.get("bbox_se")
    if not (
        isinstance(nw, (list, tuple)) and len(nw) == 2
        and isinstance(se, (list, tuple)) and len(se) == 2
    ):
        raise GeoreferenceError("satellite metadata has no bounding box")
    nw_lat, nw_lon = _require_lat_lon(nw[0], nw[1])
    se_lat, se_lon = _require_lat_lon(se[0], se[1])
    if not (nw_lat > se_lat and se_lon > nw_lon):
        raise GeoreferenceError("satellite bounding box is not north-up")
    width_cm = _require_finite(scene_width_cm, "scene_width_cm")
    height_cm = _require_finite(scene_height_cm, "scene_height_cm")
    if width_cm <= 0.0 or height_cm <= 0.0:
        raise GeoreferenceError("the satellite picture's scene size must be positive")
    lat = (nw_lat + se_lat) / 2.0
    lon = (nw_lon + se_lon) / 2.0
    m_per_lat, m_per_lon = meters_per_degree(lat)
    ground_width_m = _wrap_lon_delta(se_lon - nw_lon) * m_per_lon
    ground_height_m = (nw_lat - se_lat) * m_per_lat
    if not (
        math.isfinite(ground_width_m) and ground_width_m > 0.0
        and math.isfinite(ground_height_m) and ground_height_m > 0.0
    ):
        raise GeoreferenceError("the satellite picture's bounding box has no area")
    north_f = _require_finite(north_angle_deg, "north_angle_deg")
    return PlanGeoreference(
        origin_lat=lat,
        origin_lon=lon,
        origin_x_cm=_require_scene_cm(anchor_x_cm, "anchor_x_cm"),
        origin_y_cm=_require_scene_cm(anchor_y_cm, "anchor_y_cm"),
        cm_per_meter_x=width_cm / ground_width_m,
        cm_per_meter_y=height_cm / ground_height_m,
        rotation_deg=-north_f,
        fit_north_angle_deg=north_f,
    )


__all__ = [
    "MAX_CONTROL_POINTS",
    "MAX_ORIGIN_LAT_DEG",
    "MAX_SCENE_CM",
    "MIN_POINT_SEPARATION_M",
    "FIT_METHODS",
    "MAX_LABEL_CHARS",
    "MAX_LON_OFFSET_DEG",
    "MAX_CM_PER_METER",
    "MAX_RESIDUAL_SCALE",
    "MAX_RESIDUAL_TRANSLATION_CM",
    "MIN_CM_PER_METER",
    "MIN_RESIDUAL_SCALE",
    "CalibrationResult",
    "ControlPoint",
    "GeoreferenceError",
    "PlanGeoreference",
    "fit_affine_calibration",
    "georeference_bounds",
    "georeference_from_plan",
    "georeference_from_satellite",
    "gps_to_scene",
    "meters_per_degree",
    "scene_to_gps",
]
