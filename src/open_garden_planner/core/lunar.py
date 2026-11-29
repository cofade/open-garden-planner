"""The moon's position and phase for the 3D night (#806).

Pure stdlib (math + datetime), Qt-free, in the style of ``core/solar.py``: the 3D
view's night key light, its moon disc and its stars read it; nothing else does.

Implements the lunar theory of Meeus, *Astronomical Algorithms* (2nd ed., 1998),
chapter 47 — the ELP-2000/82 series as Meeus truncates it (tables 47.A and 47.B,
the 60 + 60 periodic terms, plus the additive terms of Venus, Jupiter and the
flattening of the Earth). Meeus states it as accurate to about 10" in longitude
and 4" in latitude: far inside anything a garden's night light can show (the
moon's disc is 1800" across). The illuminated fraction follows chapter 48
(formulae 48.1-48.4, the phase angle from the geocentric elongation); the sun's
apparent longitude for it is the low-precision sun of chapter 25 (0.01°), the
same formulation ``core/solar.py`` uses — re-derived here, so the solar module's
pinned math stays untouched.

Conventions (as ``core/solar.py``; each with its classic sign bug, pinned by
``tests/unit/test_lunar.py``):

- latitude +north, longitude +EAST (Meeus uses +west);
- ``dt_utc`` must be timezone-aware; the series runs on dynamical time, so
  ``lunar_position`` adds ``delta_t_seconds`` (TD = UT + ΔT) — ``moon_ecliptic``
  takes a JDE and applies neither ΔT nor nutation (Meeus example 47.a's numbers
  are exactly its output);
- azimuth is a compass bearing, degrees clockwise from true north (Meeus counts
  from the south), computed with the singularity-free atan2 form;
- the elevation is TOPOCENTRIC and geometric: the moon's horizontal parallax
  (up to 1°) is applied, refraction is not — the same airless elevation the sun's
  shadows use.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

__all__ = [
    "EARTH_RADIUS_KM", "MOON_RADIUS_KM", "LunarPosition", "delta_t_seconds",
    "illuminated_fraction", "local_sidereal_deg", "lunar_position", "moon_ecliptic",
    "sun_apparent_longitude",
]

#: Equatorial radius of the Earth (Meeus, ch. 11) and the moon's mean radius, km.
EARTH_RADIUS_KM: Final = 6378.14
MOON_RADIUS_KM: Final = 1737.4
#: One astronomical unit, km.
_AU_KM: Final = 149597870.7

# Meeus table 47.A: D, M, M', F multipliers; Σl (1e-6 °) and Σr (1e-3 km).
_LR: Final[tuple[tuple[int, int, int, int, int, int], ...]] = (
    (0, 0, 1, 0, 6288774, -20905355), (2, 0, -1, 0, 1274027, -3699111),
    (2, 0, 0, 0, 658314, -2955968), (0, 0, 2, 0, 213618, -569925),
    (0, 1, 0, 0, -185116, 48888), (0, 0, 0, 2, -114332, -3149),
    (2, 0, -2, 0, 58793, 246158), (2, -1, -1, 0, 57066, -152138),
    (2, 0, 1, 0, 53322, -170733), (2, -1, 0, 0, 45758, -204586),
    (0, 1, -1, 0, -40923, -129620), (1, 0, 0, 0, -34720, 108743),
    (0, 1, 1, 0, -30383, 104755), (2, 0, 0, -2, 15327, 10321),
    (0, 0, 1, 2, -12528, 0), (0, 0, 1, -2, 10980, 79661),
    (4, 0, -1, 0, 10675, -34782), (0, 0, 3, 0, 10034, -23210),
    (4, 0, -2, 0, 8548, -21636), (2, 1, -1, 0, -7888, 24208),
    (2, 1, 0, 0, -6766, 30824), (1, 0, -1, 0, -5163, -8379),
    (1, 1, 0, 0, 4987, -16675), (2, -1, 1, 0, 4036, -12831),
    (2, 0, 2, 0, 3994, -10445), (4, 0, 0, 0, 3861, -11650),
    (2, 0, -3, 0, 3665, 14403), (0, 1, -2, 0, -2689, -7003),
    (2, 0, -1, 2, -2602, 0), (2, -1, -2, 0, 2390, 10056),
    (1, 0, 1, 0, -2348, 6322), (2, -2, 0, 0, 2236, -9884),
    (0, 1, 2, 0, -2120, 5751), (0, 2, 0, 0, -2069, 0),
    (2, -2, -1, 0, 2048, -4950), (2, 0, 1, -2, -1773, 4130),
    (2, 0, 0, 2, -1595, 0), (4, -1, -1, 0, 1215, -3958),
    (0, 0, 2, 2, -1110, 0), (3, 0, -1, 0, -892, 3258),
    (2, 1, 1, 0, -810, 2616), (4, -1, -2, 0, 759, -1897),
    (0, 2, -1, 0, -713, -2117), (2, 2, -1, 0, -700, 2354),
    (2, 1, -2, 0, 691, 0), (2, -1, 0, -2, 596, 0),
    (4, 0, 1, 0, 549, -1423), (0, 0, 4, 0, 537, -1117),
    (4, -1, 0, 0, 520, -1571), (1, 0, -2, 0, -487, -1739),
    (2, 1, 0, -2, -399, 0), (0, 0, 2, -2, -381, -4421),
    (1, 1, 1, 0, 351, 0), (3, 0, -2, 0, -340, 0),
    (4, 0, -3, 0, 330, 0), (2, -1, 2, 0, 327, 0),
    (0, 2, 1, 0, -323, 1165), (1, 1, -1, 0, 299, 0),
    (2, 0, 3, 0, 294, 0), (2, 0, -1, -2, 0, 8752),
)

# Meeus table 47.B: D, M, M', F multipliers; Σb (1e-6 °).
_B: Final[tuple[tuple[int, int, int, int, int], ...]] = (
    (0, 0, 0, 1, 5128122), (0, 0, 1, 1, 280602), (0, 0, 1, -1, 277693),
    (2, 0, 0, -1, 173237), (2, 0, -1, 1, 55413), (2, 0, -1, -1, 46271),
    (2, 0, 0, 1, 32573), (0, 0, 2, 1, 17198), (2, 0, 1, -1, 9266),
    (0, 0, 2, -1, 8822), (2, -1, 0, -1, 8216), (2, 0, -2, -1, 4324),
    (2, 0, 1, 1, 4200), (2, 1, 0, -1, -3359), (2, -1, -1, 1, 2463),
    (2, -1, 0, 1, 2211), (2, -1, -1, -1, 2065), (0, 1, -1, -1, -1870),
    (4, 0, -1, -1, 1828), (0, 1, 0, 1, -1794), (0, 0, 0, 3, -1749),
    (0, 1, -1, 1, -1565), (1, 0, 0, 1, -1491), (0, 1, 1, 1, -1475),
    (0, 1, 1, -1, -1410), (0, 1, 0, -1, -1344), (1, 0, 0, -1, -1335),
    (0, 0, 3, 1, 1107), (4, 0, 0, -1, 1021), (4, 0, -1, 1, 833),
    (0, 0, 1, -3, 777), (4, 0, -2, 1, 671), (2, 0, 0, -3, 607),
    (2, 0, 2, -1, 596), (2, -1, 1, -1, 491), (2, 0, -2, 1, -451),
    (0, 0, 3, -1, 439), (2, 0, 2, 1, 422), (2, 0, -3, -1, 421),
    (2, 1, -1, 1, -366), (2, 1, 0, 1, -351), (4, 0, 0, 1, 331),
    (2, -1, 1, 1, 315), (2, -2, 0, -1, 302), (0, 0, 1, 3, -283),
    (2, 1, 1, -1, -229), (1, 1, 0, -1, 223), (1, 1, 0, 1, 223),
    (0, 1, -2, -1, -220), (2, 1, -1, -1, -220), (1, 0, 1, 1, -185),
    (2, -1, -2, -1, 181), (0, 1, 2, 1, -177), (4, 0, -2, -1, 176),
    (4, -1, -1, -1, 166), (1, 0, 1, -1, -164), (4, 0, 1, -1, 132),
    (1, 0, -1, -1, -119), (4, -1, 0, -1, 115), (2, -2, 0, 1, 107),
)


@dataclass(frozen=True)
class LunarPosition:
    """The moon for one instant and site, angles in degrees."""

    elevation_deg: float
    """Topocentric geometric elevation above the horizon (parallax applied, no refraction)."""

    azimuth_deg: float
    """Compass azimuth, degrees clockwise from true NORTH."""

    illuminated_fraction: float
    """The share of the disc that is lit, 0 (new) .. 1 (full) — Meeus 48.1."""

    phase_angle_deg: float
    """The Sun-Moon-Earth angle ``i`` (0 full .. 180 new)."""

    waxing: bool
    """True from new moon to full (the moon east of the sun)."""

    distance_km: float
    """Earth centre to moon centre."""

    angular_radius_deg: float
    """The disc's apparent radius seen from the Earth's centre."""

    local_sidereal_deg: float
    """The apparent local sidereal time at the site, degrees (the stars' turn)."""

    @property
    def is_up(self) -> bool:
        """True when the moon's centre is above the horizon."""
        return self.elevation_deg > 0.0


def _julian_day(dt_utc: datetime) -> float:
    """Julian Day of a UTC instant (Meeus ch. 7) — ``core/solar``'s formula."""
    year, month = dt_utc.year, dt_utc.month
    day = (dt_utc.day + dt_utc.hour / 24.0 + dt_utc.minute / 1440.0
           + (dt_utc.second + dt_utc.microsecond / 1e6) / 86400.0)
    if month <= 2:
        year -= 1
        month += 12
    a = year // 100
    b = 2 - a + a // 4
    return int(365.25 * (year + 4716)) + int(30.6001 * (month + 1)) + day + b - 1524.5


def delta_t_seconds(year: float) -> float:
    """ΔT = TD − UT in seconds: Espenak & Meeus's polynomial for 2005-2050 (NASA's
    eclipse pages), their long-term parabola outside it. At the moon's 0.55°/h a
    minute of error is 0.009° — the size of the series' own error."""
    if 2005.0 <= year <= 2050.0:
        t = year - 2000.0
        return 62.92 + 0.32217 * t + 0.005589 * t * t
    u = (year - 1820.0) / 100.0
    return -20.0 + 32.0 * u * u


def moon_ecliptic(jde: float) -> tuple[float, float, float]:
    """The moon's GEOMETRIC geocentric ecliptic longitude λ and latitude β (degrees,
    mean equinox of date, no nutation) and its distance Δ (km) at the Julian
    Ephemeris Day ``jde`` (dynamical time) — Meeus ch. 47 verbatim."""
    t = (jde - 2451545.0) / 36525.0
    lp = 218.3164477 + t * (481267.88123421 + t * (-0.0015786 + t * (1.0 / 538841.0 - t / 65194000.0)))
    d = 297.8501921 + t * (445267.1114034 + t * (-0.0018819 + t * (1.0 / 545868.0 - t / 113065000.0)))
    m = 357.5291092 + t * (35999.0502909 + t * (-0.0001536 + t / 24490000.0))
    mp = 134.9633964 + t * (477198.8675055 + t * (0.0087414 + t * (1.0 / 69699.0 - t / 14712000.0)))
    f = 93.2720950 + t * (483202.0175233 + t * (-0.0036539 + t * (-1.0 / 3526000.0 + t / 863310000.0)))
    a1 = math.radians(119.75 + 131.849 * t)
    a2 = math.radians(53.09 + 479264.290 * t)
    a3 = math.radians(313.45 + 481266.484 * t)
    e = 1.0 - t * (0.002516 + 0.0000074 * t)
    e_power = (1.0, e, e * e)
    rd, rm, rmp, rf, rlp = (math.radians(x % 360.0) for x in (d, m, mp, f, lp))
    sum_l = sum_r = sum_b = 0.0
    for cd, cm, cmp, cf, coef_l, coef_r in _LR:
        arg = cd * rd + cm * rm + cmp * rmp + cf * rf
        scale = e_power[abs(cm)]
        sum_l += coef_l * scale * math.sin(arg)
        sum_r += coef_r * scale * math.cos(arg)
    for cd, cm, cmp, cf, coef_b in _B:
        arg = cd * rd + cm * rm + cmp * rmp + cf * rf
        sum_b += coef_b * e_power[abs(cm)] * math.sin(arg)
    sum_l += 3958.0 * math.sin(a1) + 1962.0 * math.sin(rlp - rf) + 318.0 * math.sin(a2)
    sum_b += (-2235.0 * math.sin(rlp) + 382.0 * math.sin(a3) + 175.0 * math.sin(a1 - rf)
              + 175.0 * math.sin(a1 + rf) + 127.0 * math.sin(rlp - rmp) - 115.0 * math.sin(rlp + rmp))
    longitude = (lp + sum_l / 1e6) % 360.0
    latitude = sum_b / 1e6
    distance = 385000.56 + sum_r / 1000.0
    return longitude, latitude, distance


def _nutation(t: float) -> tuple[float, float, float]:
    """(Δψ, Δε, ε) in degrees: the nutation in longitude and obliquity to 0.5" and the
    true obliquity (Meeus ch. 22, the low-accuracy terms; 22.2 for ε0)."""
    omega = math.radians(125.04452 - 1934.136261 * t)
    l_sun = math.radians(280.4665 + 36000.7698 * t)
    l_moon = math.radians(218.3165 + 481267.8813 * t)
    d_psi = (-17.20 * math.sin(omega) - 1.32 * math.sin(2 * l_sun) - 0.23 * math.sin(2 * l_moon)
             + 0.21 * math.sin(2 * omega)) / 3600.0
    d_eps = (9.20 * math.cos(omega) + 0.57 * math.cos(2 * l_sun) + 0.10 * math.cos(2 * l_moon)
             - 0.09 * math.cos(2 * omega)) / 3600.0
    eps0 = 23.0 + 26.0 / 60.0 + (21.448 - t * (46.8150 + t * (0.00059 - t * 0.001813))) / 3600.0
    return d_psi, d_eps, eps0 + d_eps


def sun_apparent_longitude(jde: float) -> tuple[float, float]:
    """The sun's apparent geocentric longitude (degrees) and its distance (km) at
    ``jde`` — Meeus ch. 25's low-precision sun (0.01°), the formulation
    ``core/solar`` uses."""
    t = (jde - 2451545.0) / 36525.0
    l0 = 280.46646 + t * (36000.76983 + 0.0003032 * t)
    m = math.radians(357.52911 + t * (35999.05029 - 0.0001537 * t))
    ecc = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
    c = (math.sin(m) * (1.914602 - t * (0.004817 + 0.000014 * t))
         + math.sin(2 * m) * (0.019993 - 0.000101 * t) + math.sin(3 * m) * 0.000289)
    omega = math.radians(125.04 - 1934.136 * t)
    apparent = (l0 + c - 0.00569 - 0.00478 * math.sin(omega)) % 360.0
    true_anomaly = m + math.radians(c)
    radius_au = 1.000001018 * (1.0 - ecc * ecc) / (1.0 + ecc * math.cos(true_anomaly))
    return apparent, radius_au * _AU_KM


def illuminated_fraction(moon_lon_deg: float, moon_lat_deg: float, moon_km: float,
                         sun_lon_deg: float, sun_km: float) -> tuple[float, float, bool]:
    """``(k, i, waxing)`` from the moon's and the sun's apparent geocentric ecliptic
    positions: the elongation ψ (cos ψ = cos β cos(λ − λ0), Meeus 48.2 in ecliptic
    form), the phase angle i (48.3) and the illuminated fraction k = (1 + cos i) / 2
    (48.1). Waxing while the moon stands east of the sun."""
    beta = math.radians(moon_lat_deg)
    delta_lon = math.radians(moon_lon_deg - sun_lon_deg)
    cos_psi = max(-1.0, min(1.0, math.cos(beta) * math.cos(delta_lon)))
    psi = math.acos(cos_psi)
    phase = math.atan2(sun_km * math.sin(psi), moon_km - sun_km * math.cos(psi))
    return (1.0 + math.cos(phase)) / 2.0, math.degrees(phase), math.sin(delta_lon) > 0.0


def local_sidereal_deg(lon_deg: float, dt_utc: datetime) -> float:
    """The apparent local sidereal time at longitude ``lon_deg`` (+east), degrees in
    ``[0, 360)`` — Meeus 12.4 plus the equation of the equinoxes."""
    if dt_utc.tzinfo is None:
        raise ValueError("dt_utc must be timezone-aware (UTC)")
    jd = _julian_day(dt_utc.astimezone(UTC))
    return _local_sidereal(jd, lon_deg, _ephemeris_day(jd, dt_utc.astimezone(UTC)))


def _ephemeris_day(jd: float, dt_utc: datetime) -> float:
    year = dt_utc.year + (dt_utc.timetuple().tm_yday - 0.5) / 365.25
    return jd + delta_t_seconds(year) / 86400.0


def _local_sidereal(jd: float, lon_deg: float, jde: float) -> float:
    t_ut = (jd - 2451545.0) / 36525.0
    theta0 = (280.46061837 + 360.98564736629 * (jd - 2451545.0)
              + t_ut * t_ut * (0.000387933 - t_ut / 38710000.0))
    d_psi, _d_eps, eps = _nutation((jde - 2451545.0) / 36525.0)
    return (theta0 + d_psi * math.cos(math.radians(eps)) + lon_deg) % 360.0


def lunar_position(lat_deg: float, lon_deg: float, dt_utc: datetime) -> LunarPosition:
    """The moon seen from ``(lat_deg, lon_deg)`` (+north, +EAST) at the UTC instant
    ``dt_utc`` (timezone-aware) — module docstring.

    Raises:
        ValueError: if ``dt_utc`` is naive (no tzinfo).
    """
    if dt_utc.tzinfo is None:
        raise ValueError("dt_utc must be timezone-aware (UTC)")
    dt_utc = dt_utc.astimezone(UTC)
    jd = _julian_day(dt_utc)
    jde = _ephemeris_day(jd, dt_utc)
    t = (jde - 2451545.0) / 36525.0
    geo_lon, geo_lat, distance = moon_ecliptic(jde)
    d_psi, _d_eps, eps = _nutation(t)
    lon = math.radians(geo_lon + d_psi)           # apparent longitude (47's last step)
    lat = math.radians(geo_lat)
    obliquity = math.radians(eps)
    # ecliptic -> equatorial (Meeus 13.3, 13.4)
    ra = math.atan2(math.sin(lon) * math.cos(obliquity) - math.tan(lat) * math.sin(obliquity),
                    math.cos(lon))
    dec = math.asin(max(-1.0, min(1.0, math.sin(lat) * math.cos(obliquity)
                                  + math.cos(lat) * math.sin(obliquity) * math.sin(lon))))
    sidereal = _local_sidereal(jd, lon_deg, jde)
    hour = math.radians(sidereal) - ra
    phi = math.radians(lat_deg)
    sin_alt = math.sin(phi) * math.sin(dec) + math.cos(phi) * math.cos(dec) * math.cos(hour)
    altitude = math.asin(max(-1.0, min(1.0, sin_alt)))
    # from the south, + west (Meeus 13.5), then turned into a compass bearing
    az_south = math.atan2(math.sin(hour), math.cos(hour) * math.sin(phi) - math.tan(dec) * math.cos(phi))
    azimuth = (math.degrees(az_south) + 180.0) % 360.0
    # the horizontal parallax lowers the moon by asin(sin π cos h) (Meeus ch. 40, the
    # altitude form for a spherical Earth; the flattening's share is under 0.01°)
    sin_parallax = EARTH_RADIUS_KM / distance
    topocentric = altitude - math.asin(sin_parallax * math.cos(altitude))
    sun_lon, sun_km = sun_apparent_longitude(jde)
    k, phase, waxing = illuminated_fraction(geo_lon + d_psi, geo_lat, distance, sun_lon, sun_km)
    return LunarPosition(
        elevation_deg=math.degrees(topocentric),
        azimuth_deg=azimuth,
        illuminated_fraction=k,
        phase_angle_deg=phase,
        waxing=waxing,
        distance_km=distance,
        angular_radius_deg=math.degrees(math.asin(MOON_RADIUS_KM / distance)),
        local_sidereal_deg=sidereal,
    )
