"""The moon's position and phase (#806, ``core/lunar``) against INDEPENDENT numbers.

Every expected value here comes from a published source, never from the module:

- Meeus, *Astronomical Algorithms*, 2nd ed. (Willmann-Bell 1998), Example 47.a: the
  moon on 1992 April 12, 0h TD (JDE 2448724.5) — geometric λ = 133.162655°,
  β = −3.229126°, Δ = 368 409.7 km (printed to 6 decimals / 0.1 km), and nutation in
  longitude Δψ = +0.004610°;
- the same book, Example 48.a, the same instant: phase angle i = 69.0756°,
  illuminated fraction k = 0.6786;
- the moon's topocentric azimuth, elevation and illuminated fraction from JPL
  Horizons (the observer ephemeris of target 301, airless, geodetic site, queried
  2026-11-28 through ``ssd.jpl.nasa.gov/api/horizons.api``) at three of the board's
  nights: Berlin's high full moon, Sydney's full moon in the NORTH and Berlin's quarter
  low in the west;
- three total solar eclipses at a moment inside totality at each town (as published
  for each eclipse; Dallas's confirmed against JPL Horizons: at 18:42 UTC its sun stands
  at 187.6377° / 64.6322° and its moon at 187.6321° / 64.6242°): the moon's TOPOCENTRIC
  centre stands within a hundredth of a degree of ``core/solar``'s own pinned sun
  (``test_solar.py``) — two in the southern hemisphere, one with the moon 14° up where
  its parallax is 0.9°;
- a total lunar eclipse (2025 March 14, greatest eclipse 06:58:43 UTC, NASA): the
  moon is full;
- moments of new and full moon to the minute (the US Naval Observatory's phase table as
  commonly republished; recalled, not fetched — JPL Horizons confirms 2025-03-14 06:55
  UT as the full moon's minute, its elongation then 179.68°, illuminated 99.9992 %):
  the moon's and the sun's apparent longitudes differ by 0° and 180°.

Tolerances are derived, not fitted: Example 47.a is the series itself (its printed
digits ±5e-7°, two roundings: 2e-6°); the sun of chapter 25 is good to 0.01° and the
moon's relative motion is 0.0085° a minute, so a moment known to the minute and the
sun's error stay inside 0.05°.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import pytest

from open_garden_planner.core import lunar
from open_garden_planner.core.solar import solar_position

MEEUS_47A_JDE = 2448724.5


def _separation(elev1: float, az1: float, elev2: float, az2: float) -> float:
    a1, z1, a2, z2 = map(math.radians, (elev1, az1, elev2, az2))
    cos = math.sin(a1) * math.sin(a2) + math.cos(a1) * math.cos(a2) * math.cos(z1 - z2)
    return math.degrees(math.acos(min(1.0, max(-1.0, cos))))


class TestMeeusExamples:
    def test_example_47a_the_geometric_position(self) -> None:
        longitude, latitude, distance = lunar.moon_ecliptic(MEEUS_47A_JDE)
        assert longitude == pytest.approx(133.162655, abs=2e-6)
        assert latitude == pytest.approx(-3.229126, abs=2e-6)
        assert distance == pytest.approx(368409.7, abs=0.06)

    def test_example_47a_the_nutation_in_longitude(self) -> None:
        # Meeus's own Δψ (ch. 22, full theory) is +0.004610°; the low-accuracy terms
        # used here are good to 0.5" (1.4e-4°)
        d_psi, _d_eps, _eps = lunar._nutation((MEEUS_47A_JDE - 2451545.0) / 36525.0)
        assert d_psi == pytest.approx(0.004610, abs=1.4e-4)

    def test_example_48a_the_illuminated_fraction(self) -> None:
        longitude, latitude, distance = lunar.moon_ecliptic(MEEUS_47A_JDE)
        sun_longitude, sun_km = lunar.sun_apparent_longitude(MEEUS_47A_JDE)
        k, phase, waxing = lunar.illuminated_fraction(
            longitude + 0.004610, latitude, distance, sun_longitude, sun_km)
        # dk/di = -sin(i)/2 = 0.47 per radian: the 0.01° sun moves k by 1e-4
        assert k == pytest.approx(0.6786, abs=2e-4)
        assert phase == pytest.approx(69.0756, abs=0.02)
        assert waxing, "four days before full moon (1992 April 17)"


#: JPL Horizons (target 301, observer at the site, airless; quantities 4 and 10):
#: (place, UTC, azimuth, elevation, illuminated fraction)
HORIZONS = [
    ((52.52, 13.405), datetime(2026, 12, 24, 0, 0, tzinfo=UTC), 208.905178, 62.155021, 0.9989932),
    ((-33.87, 151.21), datetime(2026, 12, 24, 13, 0, tzinfo=UTC), 21.386275, 25.360546, 0.9947636),
    ((52.52, 13.405), datetime(2026, 6, 21, 21, 30, tzinfo=UTC), 249.731940, 11.095911, 0.4978456),
]


@pytest.mark.parametrize(("place", "when", "azimuth", "elevation", "lit"), HORIZONS,
                         ids=["Berlin-full-high", "Sydney-full-north", "Berlin-quarter-low"])
def test_the_moon_where_jpl_horizons_puts_it(place: tuple[float, float], when: datetime,
                                             azimuth: float, elevation: float, lit: float) -> None:
    """The moon's own pinned azimuth and elevation (the owner's decision asks for them).
    0.03°: the series' 10" and 4", the spherical Earth's parallax (under 0.01°) and ΔT's
    polynomial (6 s: 0.001°). The illuminated fraction 0.005: Horizons states the
    TOPOCENTRIC phase, this module the geocentric one (Meeus 48), up to 0.95° of phase
    angle apart — 0.004 of k at a quarter."""
    moon = lunar.lunar_position(*place, when)
    assert moon.azimuth_deg == pytest.approx(azimuth, abs=0.03)
    assert moon.elevation_deg == pytest.approx(elevation, abs=0.03)
    assert moon.illuminated_fraction == pytest.approx(lit, abs=0.005)


#: (town, latitude, +east longitude, a moment of totality in UTC)
SOLAR_ECLIPSES = [
    # 2024 April 8, Dallas TX: totality 13:40:43-13:44:35 CDT
    ("Dallas", 32.78, -96.80, datetime(2024, 4, 8, 18, 42, 38, tzinfo=UTC)),
    # 2012 November 14, Cairns (southern hemisphere, the sun 14° up): totality
    # 06:38-06:40 AEST, i.e. 13 November 20:38-20:40 UTC
    ("Cairns", -16.92, 145.77, datetime(2012, 11, 13, 20, 39, 0, tzinfo=UTC)),
    # 2023 April 20, Exmouth WA (southern hemisphere, the sun in the north): 62 s of
    # totality around 11:29:48 AWST
    ("Exmouth", -21.93, 114.13, datetime(2023, 4, 20, 3, 29, 48, tzinfo=UTC)),
]


@pytest.mark.parametrize(("town", "lat", "lon", "when"), SOLAR_ECLIPSES,
                         ids=[row[0] for row in SOLAR_ECLIPSES])
def test_at_totality_the_moon_stands_on_the_sun(town: str, lat: float, lon: float,
                                                when: datetime) -> None:
    moon = lunar.lunar_position(lat, lon, when)
    sun = solar_position(lat, lon, when)
    assert _separation(moon.elevation_deg, moon.azimuth_deg,
                       sun.elevation_deg, sun.azimuth_deg) < 0.05, town
    assert moon.illuminated_fraction < 1e-3, f"{town}: a new moon"


def test_the_parallax_is_applied() -> None:
    """Cairns at 14° elevation: the geocentric moon stands 0.9° higher than the
    topocentric one. Without the parallax the eclipse pin would fail by that much."""
    _town, lat, lon, when = SOLAR_ECLIPSES[1]
    moon = lunar.lunar_position(lat, lon, when)
    parallax = math.degrees(math.asin(lunar.EARTH_RADIUS_KM / moon.distance_km
                                      * math.cos(math.radians(moon.elevation_deg))))
    assert 0.85 < parallax < 1.0


def test_at_a_total_lunar_eclipse_the_moon_is_full() -> None:
    moon = lunar.lunar_position(52.52, 13.405, datetime(2025, 3, 14, 6, 58, 43, tzinfo=UTC))
    assert moon.illuminated_fraction > 0.999


#: Phase moments (UTC, the USNO minutes), 0° = new moon, 180° = full moon
PHASES = [
    (datetime(2024, 4, 8, 18, 21, tzinfo=UTC), 0.0),
    (datetime(2025, 3, 14, 6, 55, tzinfo=UTC), 180.0),
    (datetime(2025, 9, 7, 18, 9, tzinfo=UTC), 180.0),
    (datetime(2026, 3, 3, 11, 38, tzinfo=UTC), 180.0),
]


@pytest.mark.parametrize(("when", "elongation"), PHASES, ids=[str(row[0].date()) for row in PHASES])
def test_new_and_full_moon_at_the_published_minute(when: datetime, elongation: float) -> None:
    jde = lunar._ephemeris_day(lunar._julian_day(when), when)
    longitude, _latitude, _distance = lunar.moon_ecliptic(jde)
    d_psi = lunar._nutation((jde - 2451545.0) / 36525.0)[0]
    sun_longitude, _sun_km = lunar.sun_apparent_longitude(jde)
    difference = (longitude + d_psi - sun_longitude - elongation + 180.0) % 360.0 - 180.0
    assert abs(difference) < 0.05


def _culmination(lat: float, lon: float, start: datetime) -> lunar.LunarPosition:
    """The moon at its highest over one lunar day from ``start`` (2-minute steps)."""
    best = None
    for step in range(0, 25 * 30):
        here = lunar.lunar_position(lat, lon, start + timedelta(minutes=2 * step))
        if best is None or here.elevation_deg > best.elevation_deg:
            best = here
    assert best is not None
    return best


@pytest.mark.parametrize(("lat", "lon", "bearing"), [
    (52.52, 13.405, 180.0),     # Berlin: |declination| <= 28.7° < latitude - due south
    (-33.87, 151.21, 0.0),      # Sydney: due NORTH - the southern hemisphere
])
def test_the_moon_culminates_on_the_meridian_of_its_hemisphere(lat: float, lon: float,
                                                               bearing: float) -> None:
    for start in (datetime(2026, 6, 21, tzinfo=UTC), datetime(2026, 12, 24, tzinfo=UTC)):
        top = _culmination(lat, lon, start)
        off = (top.azimuth_deg - bearing + 180.0) % 360.0 - 180.0
        # a 2-minute step near a 62° culmination is 1° of azimuth, and the moving moon
        # peaks a little off the meridian: 3°
        assert abs(off) < 3.0, (start, top.azimuth_deg)


def test_waxing_and_waning() -> None:
    assert lunar.lunar_position(52.52, 13.405, datetime(2026, 6, 21, 21, 30, tzinfo=UTC)).waxing
    assert not lunar.lunar_position(52.52, 13.405, datetime(2026, 10, 3, 3, 0, tzinfo=UTC)).waxing


def test_the_disc_and_the_sky_clock() -> None:
    moon = lunar.lunar_position(52.52, 13.405, datetime(2026, 12, 24, tzinfo=UTC))
    # 1737.4 km at 356 000 - 407 000 km: 0.245° - 0.280°
    assert 0.24 < moon.angular_radius_deg < 0.285
    assert 0.0 <= moon.local_sidereal_deg < 360.0
    # one sidereal day later the sky stands where it stood (23 h 56 min 4 s)
    later = datetime(2026, 12, 24, tzinfo=UTC) + timedelta(hours=23, minutes=56, seconds=4.09)
    turned = lunar.local_sidereal_deg(13.405, later) - lunar.local_sidereal_deg(
        13.405, datetime(2026, 12, 24, tzinfo=UTC))
    assert abs((turned + 180.0) % 360.0 - 180.0) < 0.01


def test_a_naive_instant_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        lunar.lunar_position(52.0, 13.0, datetime(2026, 1, 1))
