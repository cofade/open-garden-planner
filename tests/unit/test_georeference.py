"""Qt-free plan georeference: projection, calibration, validation, persistence shape."""

from __future__ import annotations

import math
from typing import Any

import pytest

from open_garden_planner.core.georeference import (
    MAX_RESIDUAL_TRANSLATION_CM,
    ControlPoint,
    GeoreferenceError,
    PlanGeoreference,
    fit_affine_calibration,
    georeference_bounds,
    georeference_from_plan,
    georeference_from_satellite,
    gps_to_scene,
    meters_per_degree,
    scene_to_gps,
)


def _g2s(lat: float, lon: float, georef: PlanGeoreference, north: float) -> tuple[float, float]:
    return gps_to_scene(lat, lon, georef, north_angle_deg=north)


def _s2g(x: float, y: float, georef: PlanGeoreference, north: float) -> tuple[float, float]:
    return scene_to_gps(x, y, georef, north_angle_deg=north)


def _fit(base: PlanGeoreference, points: list[ControlPoint], north: float, **kwargs: Any):
    return fit_affine_calibration(base, points, north_angle_deg=north, **kwargs)


BERLIN = PlanGeoreference(origin_lat=52.5200, origin_lon=13.4050, origin_x_cm=1000.0, origin_y_cm=500.0)


def test_origin_maps_to_its_scene_anchor() -> None:
    assert _g2s(52.5200, 13.4050, BERLIN, 0.0) == pytest.approx((1000.0, 500.0))
    lat, lon = _s2g(1000.0, 500.0, BERLIN, 0.0)
    assert (lat, lon) == pytest.approx((52.5200, 13.4050))


def test_plus_y_is_north_and_plus_x_is_east_on_a_north_up_plan() -> None:
    m_lat, m_lon = meters_per_degree(52.52)
    x, y = _g2s(52.5200 + 10.0 / m_lat, 13.4050, BERLIN, 0.0)  # 10 m north
    assert (x, y) == pytest.approx((1000.0, 500.0 + 1000.0), abs=1e-6)
    x, y = _g2s(52.5200, 13.4050 + 10.0 / m_lon, BERLIN, 0.0)  # 10 m east
    assert (x, y) == pytest.approx((1000.0 + 1000.0, 500.0), abs=1e-6)


def test_the_plans_north_angle_turns_the_mapping() -> None:
    m_lat, _ = meters_per_degree(52.52)
    north = 52.5200 + 10.0 / m_lat
    # North turned 90 degrees clockwise: true north points to plan-right (+x).
    x, y = _g2s(north, 13.4050, BERLIN, 90.0)
    assert (x, y) == pytest.approx((1000.0 + 1000.0, 500.0), abs=1e-6)
    # ... and 180: north points plan-down.
    x, y = _g2s(north, 13.4050, BERLIN, 180.0)
    assert (x, y) == pytest.approx((1000.0, 500.0 - 1000.0), abs=1e-6)


@pytest.mark.parametrize("north", [0.0, 37.5, 135.0, 290.0])
@pytest.mark.parametrize("rotation", [0.0, -12.0, 90.0])
def test_round_trip_is_exact_to_a_tenth_of_a_millimetre(north: float, rotation: float) -> None:
    georef = PlanGeoreference(
        52.52, 13.405, 120.0, -80.0, cm_per_meter_x=100.0, cm_per_meter_y=100.0, rotation_deg=rotation
    )
    for x, y in ((0.0, 0.0), (5000.0, 3000.0), (-2500.0, 4100.0)):
        lat, lon = _s2g(x, y, georef, north)
        bx, by = _g2s(lat, lon, georef, north)
        assert math.hypot(bx - x, by - y) < 0.01  # cm: 0.1 mm


def test_meters_per_degree_matches_known_wgs84_values() -> None:
    m_lat, m_lon = meters_per_degree(0.0)
    assert m_lat == pytest.approx(110574.3, abs=1.0)
    assert m_lon == pytest.approx(111319.5, abs=1.0)
    m_lat, m_lon = meters_per_degree(60.0)
    assert m_lon == pytest.approx(55800.0, abs=100.0)


def _truth(x: float, y: float) -> tuple[float, float]:
    """A survey-grade stand-in: the real scene position of a point, with a skewed plan."""
    return 1.02 * x + 0.03 * y + 40.0, -0.02 * x + 0.98 * y - 25.0


def _points(base: PlanGeoreference, spots: list[tuple[float, float]]) -> list[ControlPoint]:
    out = []
    for x, y in spots:
        lat, lon = _s2g(x, y, base, 0.0)
        tx, ty = _truth(x, y)
        out.append(ControlPoint(lat, lon, tx, ty))
    return out


def test_one_point_locks_the_translation() -> None:
    base = PlanGeoreference(52.52, 13.405)
    lat, lon = _s2g(300.0, 200.0, base, 0.0)
    result = _fit(base, [ControlPoint(lat, lon, 330.0, 190.0)], 0.0)
    assert result.method == "translation"
    assert _g2s(lat, lon, result.georeference, 0.0) == pytest.approx((330.0, 190.0))
    # A different point moves by the same offset.
    lat2, lon2 = _s2g(900.0, 900.0, base, 0.0)
    assert _g2s(lat2, lon2, result.georeference, 0.0) == pytest.approx((930.0, 890.0), abs=1e-6)


def test_a_fit_without_redundancy_reports_no_error_instead_of_a_zero() -> None:
    """One point, two for a similarity and three for an affine pass through the points by
    construction: the residuals are zero, but that says nothing about accuracy."""
    base = PlanGeoreference(52.52, 13.405)
    one = _fit(base, [ControlPoint(*_s2g(300.0, 200.0, base, 0.0), 330.0, 190.0)], 0.0)
    assert one.redundancy == 0 and one.rms_error_cm is None
    two = []
    for x, y in ((0.0, 0.0), (4000.0, 1000.0)):
        a, b = 1.01 * math.cos(math.radians(3)), 1.01 * math.sin(math.radians(3))
        two.append(ControlPoint(*_s2g(x, y, base, 0.0), a * x - b * y + 25.0, b * x + a * y - 10.0))
    result = _fit(base, two, 0.0)
    assert result.method == "similarity" and result.redundancy == 0 and result.rms_error_cm is None
    assert max(result.residuals_cm) < 1e-6  # exact, and unmeasured
    three = _fit(base, _points(base, [(0.0, 0.0), (5000.0, 0.0), (0.0, 3000.0)]), 0.0, method="affine")
    assert three.method == "affine" and three.redundancy == 0 and three.rms_error_cm is None
    assert max(three.residuals_cm) < 1e-4


def test_more_points_than_unknowns_give_a_real_error() -> None:
    base = PlanGeoreference(52.52, 13.405)
    spots = [(0.0, 0.0), (5000.0, 0.0), (0.0, 3000.0), (5000.0, 3000.0)]
    pts = _points(base, spots)
    pts[3] = ControlPoint(pts[3].lat, pts[3].lon, pts[3].x_cm + 20.0, pts[3].y_cm)
    similarity = _fit(base, pts, 0.0)
    assert similarity.method == "similarity" and similarity.redundancy == 4
    assert similarity.rms_error_cm is not None and similarity.rms_error_cm > 0.0
    affine = _fit(base, pts, 0.0, method="affine")
    assert affine.method == "affine" and affine.redundancy == 2
    assert affine.rms_error_cm is not None
    assert affine.rms_error_cm == pytest.approx(
        math.sqrt(sum(r * r for r in affine.residuals_cm) / 4))
    assert affine.rms_error_cm < similarity.rms_error_cm  # more freedom, smaller residual


def test_the_default_similarity_never_mirrors_and_never_skews() -> None:
    base = PlanGeoreference(52.52, 13.405)
    # A true survey that is a MIRROR of the base: x -> -x. A similarity cannot represent it
    # and must not pretend to: it stays a proper rotation + scale with large residuals.
    spots = [(0.0, 0.0), (5000.0, 0.0), (0.0, 3000.0), (4000.0, 2500.0)]
    pts = [ControlPoint(*_s2g(x, y, base, 0.0), -x, y) for x, y in spots]
    result = _fit(base, pts, 0.0)
    a, b, _tx, c, d, _ty = result.georeference.affine_matrix  # type: ignore[misc]
    assert a * d - b * c > 0.0
    assert a == pytest.approx(d) and b == pytest.approx(-c)  # rotation + one scale only
    assert result.rms_error_cm is not None and result.rms_error_cm > 100.0


def test_an_affine_that_would_mirror_the_plan_is_refused() -> None:
    base = PlanGeoreference(52.52, 13.405)
    spots = [(0.0, 0.0), (5000.0, 0.0), (0.0, 3000.0)]
    pts = [ControlPoint(*_s2g(x, y, base, 0.0), -x, y) for x, y in spots]
    with pytest.raises(GeoreferenceError, match="mirror"):
        _fit(base, pts, 0.0, method="affine")


def test_three_points_almost_on_a_line_cannot_produce_a_mirrored_or_zero_error_affine() -> None:
    """Three points 10 cm off a 50 m line with GPS-sized noise: the full affine is refused
    (collinear), the default similarity is fine and says so honestly."""
    base = PlanGeoreference(52.52, 13.405)
    spots = [(0.0, 0.0), (2500.0, 10.0), (5000.0, -10.0)]
    noisy = [(0.0, 0.0), (2550.0, 10.0), (4950.0, -10.0)]
    pts = [ControlPoint(*_s2g(x, y, base, 0.0), nx, ny) for (x, y), (nx, ny) in zip(spots, noisy, strict=True)]
    with pytest.raises(GeoreferenceError, match="collinear"):
        _fit(base, pts, 0.0, method="affine")
    result = _fit(base, pts, 0.0)
    assert result.method == "similarity" and result.redundancy == 2
    assert result.rms_error_cm is not None and result.rms_error_cm > 1.0  # real, not 2e-11


def test_calibration_is_idempotent_and_replaces_a_previous_fit() -> None:
    base = PlanGeoreference(52.52, 13.405)
    pts = _points(base, [(0.0, 0.0), (5000.0, 0.0), (0.0, 3000.0), (5000.0, 3000.0)])
    once = _fit(base, pts, 0.0)
    twice = _fit(once.georeference, pts, 0.0)
    assert twice.georeference.affine_matrix == pytest.approx(once.georeference.affine_matrix)
    assert twice.rms_error_cm == pytest.approx(once.rms_error_cm)


def test_inverse_with_an_affine_still_round_trips() -> None:
    base = PlanGeoreference(52.52, 13.405)
    cal = _fit(base, _points(base, [(0.0, 0.0), (5000.0, 0.0), (0.0, 3000.0)]), 0.0, method="affine")
    for x, y in ((100.0, 200.0), (4000.0, 2900.0)):
        lat, lon = _s2g(x, y, cal.georeference, 20.0)
        assert _g2s(lat, lon, cal.georeference, 20.0) == pytest.approx((x, y), abs=0.01)


def test_degenerate_calibrations_are_refused() -> None:
    base = PlanGeoreference(52.52, 13.405)
    with pytest.raises(GeoreferenceError):
        _fit(base, [], 0.0)
    same = ControlPoint(52.52, 13.405, 0.0, 0.0)
    with pytest.raises(GeoreferenceError, match="same GPS"):
        _fit(base, [same, ControlPoint(52.52, 13.405, 500.0, 0.0)], 0.0)
    collinear = [ControlPoint(*_s2g(x, 0.0, base, 0.0), x, 0.0) for x in (0.0, 1000.0, 2000.0)]
    with pytest.raises(GeoreferenceError, match="collinear"):
        _fit(base, collinear, 0.0, method="affine")
    with pytest.raises(GeoreferenceError, match="at most"):
        _fit(base, [same] * 65, 0.0)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"origin_lat": float("nan"), "origin_lon": 0.0},
        {"origin_lat": 0.0, "origin_lon": float("inf")},
        {"origin_lat": True, "origin_lon": 0.0},
        {"origin_lat": 91.0, "origin_lon": 0.0},
        {"origin_lat": 0.0, "origin_lon": 181.0},
        {"origin_lat": 90.0, "origin_lon": 0.0},  # the pole: a degree of longitude is zero
        {"origin_lat": 0.0, "origin_lon": 0.0, "cm_per_meter_x": 0.0},
        {"origin_lat": 0.0, "origin_lon": 0.0, "cm_per_meter_x": 1e-300},
        {"origin_lat": 0.0, "origin_lon": 0.0, "cm_per_meter_y": 1e12},
        {"origin_lat": 0.0, "origin_lon": 0.0,
         "affine_matrix": (-1.0, 0.0, 0.0, 0.0, 1.0, 0.0)},  # mirrors the plan
        {"origin_lat": 0.0, "origin_lon": 0.0,
         "affine_matrix": (float("inf"), 0.0, 0.0, 0.0, float("inf"), 0.0)},
        {"origin_lat": 0.0, "origin_lon": 0.0, "cm_per_meter_y": -1.0},
        {"origin_lat": 0.0, "origin_lon": 0.0, "origin_x_cm": float("nan")},
        {"origin_lat": 0.0, "origin_lon": 0.0, "rotation_deg": "10"},
        {"origin_lat": 0.0, "origin_lon": 0.0, "affine_matrix": (1.0, 0.0, 0.0, 0.0, 0.0, 0.0)},
        {"origin_lat": 0.0, "origin_lon": 0.0, "affine_matrix": (1.0, 0.0, 0.0)},
    ],
)
def test_invalid_georeferences_are_rejected(kwargs: dict[str, Any]) -> None:
    with pytest.raises(GeoreferenceError):
        PlanGeoreference(**kwargs)


def test_conversions_reject_non_finite_and_boolean_inputs() -> None:
    for bad in (float("nan"), float("inf"), True):
        with pytest.raises(GeoreferenceError):
            _s2g(bad, 0.0, BERLIN, 0.0)
        with pytest.raises(GeoreferenceError):
            _g2s(52.5, bad, BERLIN, 0.0)
    with pytest.raises(GeoreferenceError):
        _g2s(52.5, 13.4, BERLIN, float("nan"))


def test_dict_round_trip_is_lossless_including_calibration() -> None:
    base = PlanGeoreference(52.52, 13.405, 10.0, 20.0, 100.0, 100.0, 4.0)
    cal = _fit(base, _points(base, [(0.0, 0.0), (5000.0, 0.0), (0.0, 3000.0)]), 0.0)
    again = PlanGeoreference.from_dict(cal.georeference.to_dict())
    assert again == cal.georeference
    assert PlanGeoreference.from_dict(base.to_dict()) == base
    assert "control_points" not in base.to_dict() and "affine_matrix" not in base.to_dict()


@pytest.mark.parametrize(
    "raw",
    [
        None, [], "x", 3,
        {"origin_lat": 1.0},
        {"origin_lat": 1.0, "origin_lon": 1.0, "control_points": "nope"},
        {"origin_lat": 1.0, "origin_lon": 1.0, "control_points": [{"lat": 1.0}]},
        {"origin_lat": 1.0, "origin_lon": 1.0, "affine_matrix": [1, 2, 3]},
        {"origin_lat": 1.0, "origin_lon": 1.0, "control_points": [{}] * 65},
    ],
)
def test_malformed_stored_values_fail_closed(raw: Any) -> None:
    with pytest.raises(GeoreferenceError):
        PlanGeoreference.from_dict(raw)
    assert georeference_from_plan(raw) is None  # a loaded plan still opens


def test_loader_keeps_a_valid_value() -> None:
    assert georeference_from_plan(BERLIN.to_dict()) == BERLIN


def test_bounds_report_the_corners_and_compass_extent() -> None:
    info = georeference_bounds(BERLIN, 2000.0, 1000.0, north_angle_deg=0.0)
    sw, ne = info["corners"]["south_west"], info["corners"]["north_east"]
    assert ne["lat"] > sw["lat"] and ne["lon"] > sw["lon"]
    assert info["min_lat"] == pytest.approx(sw["lat"])
    assert info["max_lon"] == pytest.approx(ne["lon"])
    assert info["corners"]["center"]["lat"] == pytest.approx(
        _s2g(1000.0, 500.0, BERLIN, 0.0)[0]
    )


def _munich_meta(width_m: float = 50.0, height_m: float = 30.0) -> dict[str, Any]:
    """A north-up 50 m x 30 m picture around Munich, with its real WGS84 corners."""
    m_lat, m_lon = meters_per_degree(48.137)
    dlat = (height_m / 2.0) / m_lat
    dlon = (width_m / 2.0) / m_lon
    return {
        "center": [48.137, 11.575],
        "bbox_nw": [48.137 + dlat, 11.575 - dlon],
        "bbox_se": [48.137 - dlat, 11.575 + dlon],
        "meters_per_pixel": 0.3,
    }


def test_satellite_binding_anchors_the_picture_centre_at_the_canvas_centre() -> None:
    meta = _munich_meta()
    georef = georeference_from_satellite(
        meta, 2500.0, 1500.0, north_angle_deg=0.0,
        scene_width_cm=5000.0, scene_height_cm=3000.0,
    )
    assert _g2s(48.137, 11.575, georef, 0.0) == pytest.approx((2500.0, 1500.0))
    # The scales come from the picture's own corners: a consistent picture is near 100,
    # and its four corners land on the canvas corners.
    assert georef.cm_per_meter_x == pytest.approx(100.0, rel=1e-6)
    assert georef.cm_per_meter_y == pytest.approx(100.0, rel=1e-6)
    assert _g2s(meta["bbox_nw"][0], meta["bbox_nw"][1], georef, 0.0) == pytest.approx(
        (0.0, 3000.0), abs=1e-6)
    assert _g2s(meta["bbox_se"][0], meta["bbox_se"][1], georef, 0.0) == pytest.approx(
        (5000.0, 0.0), abs=1e-6)
    # With the plan's north turned, the binding cancels it so the picture stays north-up.
    turned = georeference_from_satellite(
        meta, 2500.0, 1500.0, north_angle_deg=40.0,
        scene_width_cm=5000.0, scene_height_cm=3000.0,
    )
    m_lat, _ = meters_per_degree(48.137)
    x, y = _g2s(48.137 + 10.0 / m_lat, 11.575, turned, 40.0)
    assert (x, y) == pytest.approx((2500.0, 1500.0 + 1000.0), abs=1e-6)
    for bad in (
        {},
        {"center": [1.0]},
        {"bbox_nw": [1.0]},
        {"bbox_nw": [48.137, 11.575], "bbox_se": [48.138, 11.576]},  # south-up
        {"bbox_nw": ["a", "b"], "bbox_se": [0.0, 0.0]},
        {"bbox_nw": [float("nan"), 1.0], "bbox_se": [0.0, 0.0]},
    ):
        with pytest.raises(GeoreferenceError):
            georeference_from_satellite(
                bad, 0.0, 0.0, north_angle_deg=0.0,
                scene_width_cm=1000.0, scene_height_cm=1000.0,
            )


# --- review fixes: fit-time north lock, finite outputs (ADR-086) -----------------------


def _calibrated_at(north: float) -> PlanGeoreference:
    base = PlanGeoreference(52.52, 13.405, 100.0, 50.0)
    pts = _points(base, [(0.0, 0.0), (5000.0, 0.0), (0.0, 3000.0)])
    return _fit(base, pts, north).georeference


def test_a_calibration_stores_and_locks_the_fit_time_north() -> None:
    cal = _calibrated_at(30.0)
    assert cal.fit_north_angle_deg == 30.0
    lat, lon = _s2g(700.0, 400.0, cal, 30.0)
    # The plan's north later turns: the calibrated conversion must not move.
    assert _g2s(lat, lon, cal, 75.0) == pytest.approx((700.0, 400.0), abs=1e-6)
    assert _s2g(700.0, 400.0, cal, 75.0) == pytest.approx((lat, lon), abs=1e-12)


def test_an_uncalibrated_georeference_still_follows_the_plans_north() -> None:
    base = PlanGeoreference(52.52, 13.405)
    assert base.fit_north_angle_deg is None
    assert _g2s(52.5201, 13.4052, base, 0.0) != pytest.approx(
        _g2s(52.5201, 13.4052, base, 90.0)
    )


def test_a_legacy_affine_without_a_fit_north_uses_the_passed_north() -> None:
    cal = _calibrated_at(10.0)
    legacy = PlanGeoreference.from_dict(
        {k: v for k, v in cal.to_dict().items() if k != "fit_north_angle_deg"}
    )
    assert legacy.fit_north_angle_deg is None
    assert _g2s(52.5201, 13.4052, legacy, 0.0) != pytest.approx(
        _g2s(52.5201, 13.4052, legacy, 40.0)
    )


def test_the_fit_north_round_trips_and_is_validated() -> None:
    cal = _calibrated_at(30.0)
    assert cal.to_dict()["fit_north_angle_deg"] == 30.0
    assert PlanGeoreference.from_dict(cal.to_dict()).fit_north_angle_deg == 30.0
    assert "fit_north_angle_deg" not in BERLIN.to_dict()
    for bad in (float("nan"), float("inf"), True, "30"):
        with pytest.raises(GeoreferenceError):
            PlanGeoreference.from_dict({**BERLIN.to_dict(), "fit_north_angle_deg": bad})
        with pytest.raises(GeoreferenceError):
            PlanGeoreference(52.52, 13.405, fit_north_angle_deg=bad)  # type: ignore[arg-type]


def test_huge_finite_inputs_that_overflow_are_refused() -> None:
    tiny_scale = PlanGeoreference(52.52, 13.405, cm_per_meter_x=1e-2, cm_per_meter_y=1e-2)
    with pytest.raises(GeoreferenceError, match="not finite"):
        _s2g(1e308, 1e308, tiny_scale, 0.0)
    with pytest.raises(GeoreferenceError, match="not finite"):  # its own size overflows
        PlanGeoreference(
            52.52, 13.405, cm_per_meter_x=1e6, cm_per_meter_y=1e6,
            affine_matrix=(1e308, 0.0, 0.0, 0.0, 1e308, 0.0),
        )
    big_but_valid = PlanGeoreference(
        52.52, 13.405, cm_per_meter_x=1e6, cm_per_meter_y=1e6,
        affine_matrix=(1e5, 0.0, 0.0, 0.0, 1e5, 0.0),
    )
    with pytest.raises(GeoreferenceError, match="not finite"):
        _s2g(1e308, 1e308, big_but_valid, 0.0)
    # an ordinary conversion still passes
    assert all(math.isfinite(v) for v in _g2s(52.6, 13.5, BERLIN, 0.0))


def test_the_view_says_whether_the_conversion_is_locked_to_a_north() -> None:
    from dataclasses import replace

    from open_garden_planner.core.agent.geo_tools import georeference_view

    cal = _calibrated_at(30.0)
    locked = georeference_view(cal, 30.0, 1000.0, 1000.0)
    assert locked["north_locked"] is True and "locked to north 30" in locked["calibration_note"]

    # a satellite binding is locked too, though it has no calibration
    bound = georeference_from_satellite(
        _munich_meta(), 100.0, 100.0, north_angle_deg=30.0,
        scene_width_cm=200.0, scene_height_cm=200.0,
    )
    view = georeference_view(bound, 30.0, 1000.0, 1000.0)
    assert view["calibrated"] is False and view["north_locked"] is True

    by_hand = georeference_view(replace(cal, fit_north_angle_deg=None), 30.0, 1000.0, 1000.0)
    assert by_hand["north_locked"] is False
    assert "follows the plan's current north" in by_hand["calibration_note"]


def test_a_satellite_binding_stays_put_when_the_plans_north_changes() -> None:
    """The binding is locked to the north it was made at: the picture does not move, so
    the mapping under it must not rotate when the plan's north is edited later."""
    meta = _munich_meta()
    bound = georeference_from_satellite(
        meta, 2500.0, 1500.0, north_angle_deg=30.0,
        scene_width_cm=5000.0, scene_height_cm=3000.0,
    )
    assert bound.fit_north_angle_deg == 30.0
    m_lat, _ = meters_per_degree(48.137)
    lat = 48.137 + 100.0 / m_lat  # 100 m due north of the picture centre
    at_bind = _g2s(lat, 11.575, bound, 30.0)
    after_north_change = _g2s(lat, 11.575, bound, 0.0)
    assert after_north_change == pytest.approx(at_bind, abs=1e-6)
    # a georeference set by hand has no lock and does follow the plan's north
    by_hand = PlanGeoreference(48.137, 11.575, 2500.0, 1500.0)
    assert _g2s(lat, 11.575, by_hand, 30.0) != pytest.approx(_g2s(lat, 11.575, by_hand, 0.0))


def test_north_has_no_default() -> None:
    with pytest.raises(TypeError):
        gps_to_scene(52.5, 13.4, BERLIN)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        scene_to_gps(0.0, 0.0, BERLIN)  # type: ignore[call-arg]


def test_across_the_antimeridian_a_degree_is_the_short_way() -> None:
    georef = PlanGeoreference(10.0, 179.9999, 0.0, 0.0)
    east = _g2s(10.0, -179.9999, georef, 0.0)  # 0.0002 degrees east, across the 180th meridian
    assert east[0] > 0.0 and east[0] < 5000.0
    lat, lon = _s2g(east[0], east[1], georef, 0.0)
    assert lon == pytest.approx(-179.9999, abs=1e-9) and -180.0 <= lon < 180.0


def test_labels_and_scales_are_bounded() -> None:
    with pytest.raises(GeoreferenceError, match="label"):
        ControlPoint(52.0, 13.0, 0.0, 0.0, label="x" * 10_000_000)
    with pytest.raises(GeoreferenceError, match="label"):
        ControlPoint.from_dict({"lat": 52.0, "lon": 13.0, "x_cm": 0, "y_cm": 0, "label": "x" * 201})
    ControlPoint(52.0, 13.0, 0.0, 0.0, label="x" * 200)


def test_a_non_finite_affine_is_refused_not_waved_through() -> None:
    nan = float("nan")
    for matrix in ((nan, 0.0, 0.0, 0.0, nan, 0.0), (float("inf"), 0.0, 0.0, 0.0, float("inf"), 0.0)):
        with pytest.raises(GeoreferenceError):
            PlanGeoreference(52.52, 13.405, affine_matrix=matrix)


def test_the_documented_accuracy_of_the_projection_is_true() -> None:
    """The numbers ADR-086, FR-GEO-02 and the module docstring state, measured against the
    exact ellipsoid (ECEF -> ENU) at 52.5 degrees north: the horizontal error of the scene
    point's GPS position grows with the square of its distance from the anchor."""
    a_wgs, f = 6378137.0, 1.0 / 298.257223563
    e2 = 2 * f - f * f

    def ecef(lat: float, lon: float) -> tuple[float, float, float]:
        p, lam = math.radians(lat), math.radians(lon)
        n = a_wgs / math.sqrt(1 - e2 * math.sin(p) ** 2)
        return (n * math.cos(p) * math.cos(lam), n * math.cos(p) * math.sin(lam),
                n * (1 - e2) * math.sin(p))

    lat0, lon0 = 52.5, 13.4
    anchor = PlanGeoreference(lat0, lon0)
    x0, y0, z0 = ecef(lat0, lon0)
    p0, l0 = math.radians(lat0), math.radians(lon0)

    def error_mm(east_m: float, north_m: float) -> float:
        lat, lon = _s2g(east_m * 100.0, north_m * 100.0, anchor, 0.0)
        x, y, z = ecef(lat, lon)
        dx, dy, dz = x - x0, y - y0, z - z0
        east = -math.sin(l0) * dx + math.cos(l0) * dy
        north = (-math.sin(p0) * math.cos(l0) * dx - math.sin(p0) * math.sin(l0) * dy
                 + math.cos(p0) * dz)
        return math.hypot(east - east_m, north - north_m) * 1000.0

    # (distance, due east, worst bearing at that distance, d east AND d north), in mm
    stated = ((50.0, 0.25, 0.29, 0.57), (100.0, 1.0, 1.2, 2.3), (500.0, 25.5, 29.5, 57.1))
    for d, east_mm, worst_mm, diagonal_mm in stated:
        assert error_mm(d, 0.0) == pytest.approx(east_mm, rel=0.05)
        assert error_mm(0.0, d) < 0.2  # due north the model is nearly exact
        worst = max(error_mm(d * math.cos(math.radians(b)), d * math.sin(math.radians(b)))
                    for b in range(0, 360, 5))
        assert worst == pytest.approx(worst_mm, rel=0.05)
        assert error_mm(d, d) == pytest.approx(diagonal_mm, rel=0.05)
        assert error_mm(-d, -d) == pytest.approx(diagonal_mm, rel=0.05)


# --- a refit keeps the north lock; a repeated point is not redundancy -------------------


_PICTURE = _munich_meta()


def test_a_one_point_refit_after_a_north_change_keeps_the_locked_rotation() -> None:
    """Bound at plan north 30, the plan's north then set to 0 (the lock holds): a refit on
    the one point that is already right must not turn the mapping. A one-point fit is a
    pure translation on top of the base projection, so the base must be built on the
    north the georeference is locked to, not on the plan's current one."""
    bound = georeference_from_satellite(
        _PICTURE, 2500.0, 1500.0, north_angle_deg=30.0,
        scene_width_cm=5000.0, scene_height_cm=3000.0,
    )
    probe = (2500.0, 1500.0 + 3000.0)  # a picture pixel 30 m plan-up of the centre
    before = _s2g(*probe, bound, 0.0)
    centre = ControlPoint(48.137, 11.575, 2500.0, 1500.0)  # already exactly right

    refit = _fit(bound, [centre], 0.0)

    assert refit.method == "translation"
    after = _s2g(*probe, refit.georeference, 0.0)
    assert after == pytest.approx(before, abs=1e-9)
    # the stored lock is the north the kept rotation_deg belongs to
    assert refit.georeference.rotation_deg == bound.rotation_deg == -30.0
    assert refit.georeference.fit_north_angle_deg == 30.0
    assert refit.georeference.affine_matrix == pytest.approx((1.0, 0.0, 0.0, 0.0, 1.0, 0.0),
                                                             abs=1e-9)


def test_a_refit_of_an_unlocked_georeference_locks_to_the_plans_north() -> None:
    by_hand = PlanGeoreference(48.137, 11.575, 2500.0, 1500.0)
    refit = _fit(by_hand, [ControlPoint(48.137, 11.575, 2510.0, 1500.0)], 25.0)
    assert refit.georeference.fit_north_angle_deg == 25.0


def test_the_agent_refit_keeps_the_lock_too() -> None:
    from open_garden_planner.core.agent.geo_tools import calibrate

    bound = georeference_from_satellite(
        _PICTURE, 2500.0, 1500.0, north_angle_deg=30.0,
        scene_width_cm=5000.0, scene_height_cm=3000.0,
    )
    before = _s2g(2500.0, 4500.0, bound, 0.0)
    refit, report = calibrate(
        bound, [{"lat": 48.137, "lon": 11.575, "x_cm": 2500.0, "y_cm": 1500.0}], 0.0,
        append=False,
    )
    assert report["method"] == "translation"
    assert _s2g(2500.0, 4500.0, refit, 0.0) == pytest.approx(before, abs=1e-9)


def test_a_repeated_control_point_is_refused_instead_of_faking_redundancy() -> None:
    base = PlanGeoreference(52.52, 13.405)
    p0, p1 = _points(base, [(0.0, 0.0), (5000.0, 0.0)])
    with pytest.raises(GeoreferenceError, match="same GPS position"):
        _fit(base, [p0, p0, p1], 0.0)
    # the same place under another label is the same point
    with pytest.raises(GeoreferenceError, match="same GPS position"):
        _fit(base, [p0, ControlPoint(p0.lat, p0.lon, p0.x_cm, p0.y_cm, "again"), p1], 0.0)
    # less than a millimetre apart on the ground still counts as the same place
    m_lat, _m_lon = meters_per_degree(p0.lat)
    near = ControlPoint(p0.lat + 0.0005 / m_lat, p0.lon, p0.x_cm + 50.0, p0.y_cm)
    with pytest.raises(GeoreferenceError, match="same GPS position"):
        _fit(base, [p0, near, p1], 0.0)
    # two different places claimed to be at one scene position
    p2 = _points(base, [(0.0, 3000.0)])[0]
    twin = ControlPoint(p2.lat, p2.lon, p0.x_cm, p0.y_cm + 0.05)
    with pytest.raises(GeoreferenceError, match="same scene position"):
        _fit(base, [p0, p1, twin], 0.0)
    with pytest.raises(GeoreferenceError, match="same scene position"):
        _fit(base, [p0, p1, twin], 0.0, method="affine")


def test_a_repeated_point_is_refused_when_appended_too() -> None:
    from open_garden_planner.core.agent.geo_tools import calibrate

    base = PlanGeoreference(52.52, 13.405)
    p0, p1 = _points(base, [(0.0, 0.0), (5000.0, 0.0)])
    as_dict = [p.to_dict() for p in (p0, p1)]
    current, report = calibrate(base, as_dict, 0.0, append=False)
    assert report["redundancy"] == 0 and report["rms_error_cm"] is None
    with pytest.raises(GeoreferenceError, match="same GPS position"):
        calibrate(current, [as_dict[0]], 0.0, append=True)


def test_distinct_points_still_measure_the_error() -> None:
    base = PlanGeoreference(52.52, 13.405)
    result = _fit(base, _points(base, [(0.0, 0.0), (5000.0, 0.0), (0.0, 3000.0)]), 0.0)
    assert result.redundancy == 2 and result.rms_error_cm is not None


# --- bounded scene coordinates, no raw arithmetic errors, valid latitudes ---------------


def test_huge_control_point_coordinates_are_refused_not_raised_raw() -> None:
    from open_garden_planner.core.agent.geo_tools import calibrate

    with pytest.raises(GeoreferenceError):
        calibrate(None, [{"lat": 52.5, "lon": 13.4, "x_cm": 0, "y_cm": 0},
                         {"lat": 52.5, "lon": 13.5, "x_cm": 1e308, "y_cm": 0}], 0, append=False)
    with pytest.raises(GeoreferenceError):
        calibrate(None, [{"lat": 52.5, "lon": 13.4, "x_cm": 1e200, "y_cm": 1e200},
                         {"lat": 52.5, "lon": 13.5, "x_cm": -1e200, "y_cm": 1e200},
                         {"lat": 52.6, "lon": 13.4, "x_cm": 1e200, "y_cm": -1e200}],
                  0, append=False)


def test_control_point_scene_coordinates_are_bounded_by_the_canvas_limit() -> None:
    from open_garden_planner.core.georeference import MAX_SCENE_CM
    from open_garden_planner.core.plan_io import MAX_CANVAS_CM

    assert MAX_SCENE_CM == MAX_CANVAS_CM
    for edge in (MAX_SCENE_CM, -MAX_SCENE_CM):
        ControlPoint(52.5, 13.4, edge, 0.0)
        ControlPoint(52.5, 13.4, 0.0, edge)
        ControlPoint.from_dict({"lat": 52.5, "lon": 13.4, "x_cm": edge, "y_cm": edge})
    for outside in (MAX_SCENE_CM * (1 + 1e-12), -MAX_SCENE_CM - 0.01, 1e308):
        with pytest.raises(GeoreferenceError, match="x_cm"):
            ControlPoint(52.5, 13.4, outside, 0.0)
        with pytest.raises(GeoreferenceError, match="y_cm"):
            ControlPoint.from_dict({"lat": 52.5, "lon": 13.4, "x_cm": 0.0, "y_cm": outside})


def test_arithmetic_failures_inside_a_fit_become_georeference_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import open_garden_planner.core.georeference as geo

    base = PlanGeoreference(52.52, 13.405)
    pts = _points(base, [(0.0, 0.0), (5000.0, 0.0), (0.0, 3000.0)])
    for error in (OverflowError, ZeroDivisionError, ValueError):
        def boom(*_a: Any, _e: type[Exception] = error, **_k: Any) -> Any:
            raise _e("arithmetic")
        monkeypatch.setattr(geo, "_base_gps_to_scene", boom)
        with pytest.raises(GeoreferenceError, match="calibration"):
            _fit(base, pts, 0.0)


def test_a_conversion_to_an_impossible_latitude_raises() -> None:
    near_pole = PlanGeoreference(89.0, 10.0, cm_per_meter_x=1, cm_per_meter_y=1)
    with pytest.raises(GeoreferenceError, match="latitude"):
        scene_to_gps(0.0, 5e7, near_pole, north_angle_deg=0.0)
    lat, lon = scene_to_gps(0.0, 100.0, near_pole, north_angle_deg=0.0)  # 100 m north: fine
    assert -90.0 <= lat <= 90.0 and -180.0 <= lon < 180.0


def test_the_read_view_reports_bounds_unavailable_instead_of_crashing() -> None:
    from open_garden_planner.core.agent.geo_tools import georeference_view

    near_pole = PlanGeoreference(89.0, 10.0, cm_per_meter_x=1, cm_per_meter_y=1)
    with pytest.raises(GeoreferenceError):
        georeference_bounds(near_pole, 1000.0, 5e7, north_angle_deg=0.0)
    view = georeference_view(near_pole, 0.0, 1000.0, 5e7)
    assert view["configured"] is True and view["bounds"] is None
    assert "unavailable" in view["bounds_note"]
    fine = georeference_view(BERLIN, 0.0, 1000.0, 1000.0)
    assert fine["bounds"] is not None and fine["bounds_note"] is None


def test_a_one_point_refit_keeps_the_fitted_rotation_and_scale() -> None:
    """Refitting on the unchanged first point of a two-point fit moves nothing: one point
    fixes only the translation, so the second point stays where the two-point fit put it."""
    base = PlanGeoreference(52.52, 13.405)
    lat1, lon1 = _s2g(0.0, 0.0, base, 0.0)
    lat2, lon2 = _s2g(0.0, 1000.0, base, 0.0)
    first = ControlPoint(lat1, lon1, 0.0, 0.0, "a")
    second = ControlPoint(lat2, lon2, 300.0, 2000.0, "b")  # turned and scaled by the fit
    two = _fit(base, [first, second], 0.0).georeference
    assert _g2s(lat2, lon2, two, 0.0) == pytest.approx((300.0, 2000.0), abs=1e-6)

    one = _fit(two, [first], 0.0)

    assert one.method == "translation"
    assert _g2s(lat1, lon1, one.georeference, 0.0) == pytest.approx((0.0, 0.0), abs=1e-6)
    assert _g2s(lat2, lon2, one.georeference, 0.0) == pytest.approx((300.0, 2000.0), abs=1e-6)
    # a moved first point shifts the whole mapping by the same amount, and only that
    moved = _fit(two, [ControlPoint(lat1, lon1, 50.0, -20.0)], 0.0).georeference
    assert _g2s(lat2, lon2, moved, 0.0) == pytest.approx((350.0, 1980.0), abs=1e-6)


def test_a_small_canvas_across_the_antimeridian_reports_a_small_longitude_extent() -> None:
    """A 10 m canvas whose centre sits just west of 180 degrees: its extent is about
    0.0001 degrees wide, not nearly 360, and it says that it crosses."""
    georef = PlanGeoreference(10.0, 179.99999, 500.0, 500.0)
    info = georeference_bounds(georef, 1000.0, 1000.0, north_angle_deg=0.0)
    _m_lat, m_lon = meters_per_degree(10.0)
    assert info["max_lon"] - info["min_lon"] == pytest.approx(10.0 / m_lon, rel=1e-6)
    assert info["min_lon"] < 180.0 < info["max_lon"]
    assert info["crosses_antimeridian"] is True
    # the corners keep folded longitudes: the east ones are just east of -180
    assert info["corners"]["north_east"]["lon"] < -179.9999
    calm = georeference_bounds(BERLIN, 1000.0, 1000.0, north_angle_deg=0.0)
    assert calm["crosses_antimeridian"] is False and calm["min_lon"] < calm["max_lon"]


def test_a_scene_point_half_the_world_away_in_longitude_is_refused() -> None:
    """Near the pole at a tiny plan scale a scene point can lie more than 180 degrees of
    longitude from the origin; its wrapped longitude maps back to another scene point,
    so the conversion refuses it instead of answering a wrong place."""
    georef = PlanGeoreference(89.9, 10.0, cm_per_meter_x=0.01, cm_per_meter_y=0.01)
    _m_lat, m_lon = meters_per_degree(89.9)
    far_x = 200.0 * m_lon * 0.01  # 200 degrees of longitude east of the origin, in cm
    with pytest.raises(GeoreferenceError, match="longitude"):
        scene_to_gps(far_x, 0.0, georef, north_angle_deg=0.0)
    with pytest.raises(GeoreferenceError, match="longitude"):
        scene_to_gps(-far_x, 0.0, georef, north_angle_deg=0.0)
    # every point the conversion does answer maps back to itself
    near_x = 170.0 * m_lon * 0.01
    for x in (near_x, -near_x, 0.25 * near_x):
        lat, lon = scene_to_gps(x, 0.0, georef, north_angle_deg=0.0)
        assert gps_to_scene(lat, lon, georef, north_angle_deg=0.0) == pytest.approx(
            (x, 0.0), abs=1e-6)


def test_the_longitude_seam_round_trips_at_the_exact_cutoff() -> None:
    """The review repro: a delta a hair below +180 rounded the stored longitude to
    exactly 180, which wrapped to -180 and sent the inverse to the opposite scene point.
    The seam must keep its side and round trip."""
    georef = PlanGeoreference(89.9, 0.0, cm_per_meter_x=0.01, cm_per_meter_y=0.01)
    _m_lat, m_lon = meters_per_degree(89.9)
    repro = 350.8968038823944  # scene x of the review's failing input
    lat, lon = scene_to_gps(repro, 0.0, georef, north_angle_deg=0.0)
    assert lon > 0.0
    assert gps_to_scene(lat, lon, georef, north_angle_deg=0.0) == pytest.approx(
        (repro, 0.0), abs=1e-6)
    # exactly +180, one step inside and one step outside
    edge = 180.0 * m_lon * 0.01
    for delta in (0.0, 1e-12, 1e-9):
        inside = edge - delta * m_lon * 0.01
        lat, lon = scene_to_gps(inside, 0.0, georef, north_angle_deg=0.0)
        assert lon == pytest.approx(180.0, abs=1e-9)
        assert gps_to_scene(lat, lon, georef, north_angle_deg=0.0) == pytest.approx(
            (inside, 0.0), abs=1e-6)
        if delta:
            outside = edge + delta * m_lon * 0.01
            with pytest.raises(GeoreferenceError, match="longitude"):
                scene_to_gps(outside, 0.0, georef, north_angle_deg=0.0)
    # the west side of the seam keeps its own sign too
    lat, lon = scene_to_gps(-edge, 0.0, georef, north_angle_deg=0.0)
    assert lon == pytest.approx(-180.0, abs=1e-9)
    assert gps_to_scene(lat, lon, georef, north_angle_deg=0.0) == pytest.approx(
        (-edge, 0.0), abs=1e-6)
    # At an origin away from 0, a point exactly 180 degrees east wraps to a longitude
    # whose short-way delta is 180 degrees WEST; the seam check refuses it instead of
    # returning the opposite side.
    off_origin = PlanGeoreference(89.9, 10.0, cm_per_meter_x=0.01, cm_per_meter_y=0.01)
    with pytest.raises(GeoreferenceError, match="seam"):
        scene_to_gps(edge, 0.0, off_origin, north_angle_deg=0.0)


def test_pathological_rotation_angles_do_not_break_the_read() -> None:
    """Two stored angles near 1e308 used to overflow their sum, and ``get_georeference``
    raised a raw ``ValueError``. Each angle is reduced modulo 360 before the addition."""
    from open_garden_planner.core.agent.geo_tools import georeference_view

    huge = PlanGeoreference.from_dict({
        "origin_lat": 52.52,
        "origin_lon": 13.405,
        "rotation_deg": 1e308,
        "fit_north_angle_deg": 1e308,
    })
    lat, lon = scene_to_gps(100.0, 200.0, huge, north_angle_deg=1e308)
    assert math.isfinite(lat) and math.isfinite(lon)
    view = georeference_view(huge, 1e308, 1000.0, 1000.0)
    assert view["configured"] is True and view["bounds"] is not None
    normal = PlanGeoreference.from_dict({
        "origin_lat": 52.52,
        "origin_lon": 13.405,
        "rotation_deg": 1e308 % 360.0,
        "fit_north_angle_deg": 1e308 % 360.0,
    })
    assert gps_to_scene(52.53, 13.41, huge, north_angle_deg=0.0) == pytest.approx(
        gps_to_scene(52.53, 13.41, normal, north_angle_deg=0.0))


def test_a_residual_translation_beyond_the_scene_is_refused() -> None:
    """A finite tx/ty of 1e20 destroys the centimetre resolution; it is not a place."""
    for tx, ty in ((1e20, 0.0), (0.0, -1e20), (MAX_RESIDUAL_TRANSLATION_CM + 1.0, 0.0)):
        with pytest.raises(GeoreferenceError, match="translation"):
            PlanGeoreference(
                52.52, 13.405, affine_matrix=(1.0, 0.0, tx, 0.0, 1.0, ty)
            )
    edge = PlanGeoreference(
        52.52, 13.405,
        affine_matrix=(
            1.0, 0.0, MAX_RESIDUAL_TRANSLATION_CM,
            0.0, 1.0, -MAX_RESIDUAL_TRANSLATION_CM,
        ),
    )
    assert edge.affine_matrix is not None


def test_a_collapsing_or_exploding_affine_linear_scale_is_refused() -> None:
    """A 1e-100 matrix is not "singular" by the relative determinant test, but it maps
    every position onto one point; a 1e100 one destroys the same precision."""
    for matrix in (
        (1e-100, 0.0, 100.0, 0.0, 1e-100, 100.0),
        (1e100, 0.0, 0.0, 0.0, 1e100, 0.0),
        # One healthy direction hides a 2e-15 one; the RMS bound alone lets this through
        # and it collapses 55 m of latitude onto one point.
        (1.5e-6, 0.0, 0.0, 0.0, 2e-15, 200000.0),
    ):
        with pytest.raises(GeoreferenceError, match="linear scale"):
            PlanGeoreference(52.52, 13.405, affine_matrix=matrix)


def test_a_strongly_anisotropic_affine_inside_the_bounds_is_accepted() -> None:
    """A 1e5 : 3e-4 ratio is still a usable map correction; computing the smaller
    singular value as sqrt((trace - root)/2) loses it to cancellation and refused it."""
    matrix = (1e5, 0.0, 0.0, 0.0, 3e-4, 0.0)
    georef = PlanGeoreference(52.52, 13.405, affine_matrix=matrix)
    assert georef.affine_matrix == matrix
    # both directions are real: the same scene delta maps to very different metres
    x0, y0 = gps_to_scene(52.52, 13.405, georef, north_angle_deg=0.0)
    x1, y1 = gps_to_scene(52.5201, 13.4051, georef, north_angle_deg=0.0)
    assert abs(x1 - x0) > 1000.0 * abs(y1 - y0)


def test_the_scene_separation_uses_each_axis_scale() -> None:
    """A plan with 1000 cm/m east and 100 cm/m north: 0.5 cm east is 0.5 mm on the
    ground, so the pair is refused even though the smaller scale calls it 5 mm."""
    base = PlanGeoreference(52.52, 13.405, cm_per_meter_x=1000.0, cm_per_meter_y=100.0)
    lat, lon = scene_to_gps(0.0, 0.0, base, north_angle_deg=0.0)
    m_lat, _ = meters_per_degree(lat)
    first = ControlPoint(lat, lon, 0.0, 0.0, "a")
    with pytest.raises(GeoreferenceError, match="same scene position"):
        _fit(base, [first, ControlPoint(lat + 0.0015 / m_lat, lon, 0.5, 0.0, "b")], 0.0)
    accepted = _fit(
        base, [first, ControlPoint(lat + 0.0015 / m_lat, lon, 1.5, 0.0, "b")], 0.0
    )
    assert accepted.method == "similarity"


def test_an_explicit_affine_with_too_few_points_is_refused() -> None:
    base = PlanGeoreference(52.52, 13.405)
    one = _points(base, [(0.0, 0.0)])
    two = _points(base, [(0.0, 0.0), (5000.0, 0.0)])
    for points in (one, two):
        with pytest.raises(GeoreferenceError, match="at least three"):
            _fit(base, points, 0.0, method="affine")
    # the default similarity still treats one point as a translation
    assert _fit(base, one, 0.0).method == "translation"


def test_a_similarity_fit_does_not_depend_on_the_position_of_the_points() -> None:
    """Two points 1.5 mm apart are a real pair at x=0 and still a real pair at x=90,000;
    the old spread guard scaled with the absolute scene position and refused the second."""
    base = PlanGeoreference(52.52, 13.405, cm_per_meter_x=1.0, cm_per_meter_y=1.0)
    lat, lon = scene_to_gps(0.0, 0.0, base, north_angle_deg=0.0)
    m_lat, _m_lon = meters_per_degree(lat)
    points = [
        ControlPoint(lat, lon, 0.0, 0.0, "a"),
        ControlPoint(lat + 0.0015 / m_lat, lon, 0.15, 0.0, "b"),
    ]
    first = _fit(base, points, 0.0)
    assert first.method == "similarity"
    moved = [
        ControlPoint(lat, lon, 90_000.0, 90_000.0, "a"),
        ControlPoint(lat + 0.0015 / m_lat, lon, 90_000.15, 90_000.0, "b"),
    ]
    second = _fit(base, moved, 0.0)
    assert second.method == "similarity"
    first_matrix = first.georeference.affine_matrix
    second_matrix = second.georeference.affine_matrix
    assert first_matrix is not None and second_matrix is not None
    # the linear part is the same; only the translation follows the scene position
    assert second_matrix[0:2] == pytest.approx(first_matrix[0:2], rel=1e-6)
    assert second_matrix[3:5] == pytest.approx(first_matrix[3:5], rel=1e-6)


def test_falsey_stored_control_points_are_rejected_not_read_as_empty() -> None:
    for bad in (False, None, 0, "", {}):
        with pytest.raises(GeoreferenceError, match="control_points"):
            PlanGeoreference.from_dict({
                "origin_lat": 52.52, "origin_lon": 13.405, "control_points": bad,
            })


def test_a_satellite_binding_derives_both_scales_from_the_picture_corners() -> None:
    """At the equator a Web-Mercator picture is sized on a sphere of radius 6378137 m,
    while the tangent plane converts latitude with the WGS84 meridional radius 6335439 m.
    A 1 km picture therefore needs 100.67 cm per northing metre, not 100: the old binding
    put its north edge 3.35 m too far north. The bbox-derived scale lands every corner on
    its own lat/lon."""
    half = 500.0 / 111319.49079327358  # 500 m in spherical Web-Mercator degrees
    meta = {
        "bbox_nw": [half, -half],
        "bbox_se": [-half, half],
        "meters_per_pixel": 0.78125,
    }
    georef = georeference_from_satellite(
        meta, 50000.0, 50000.0, north_angle_deg=0.0,
        scene_width_cm=100000.0, scene_height_cm=100000.0,
    )
    assert georef.cm_per_meter_x == pytest.approx(100.0, rel=1e-9)
    assert georef.cm_per_meter_y == pytest.approx(100.67, rel=2e-3)
    for lat, lon, expected in (
        (half, -half, (0.0, 100000.0)),
        (-half, half, (100000.0, 0.0)),
        (half, half, (100000.0, 100000.0)),
        (-half, -half, (0.0, 0.0)),
    ):
        assert gps_to_scene(lat, lon, georef, north_angle_deg=0.0) == pytest.approx(
            expected, abs=1e-6)
        assert scene_to_gps(*expected, georef, north_angle_deg=0.0) == pytest.approx(
            (lat, lon), abs=1e-12)
