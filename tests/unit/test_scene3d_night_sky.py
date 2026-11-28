"""#806: the night is lit by the plan's OWN moon — where it stands, as bright as its phase
— and its sky shows that moon's disc and the stars. GPU-free: the look as data.

The moon's position itself is pinned against published numbers in ``test_lunar.py``;
here the plan frame: the moon's compass bearing goes through the ONE ``scene_azimuth``
rule every sun surface uses (#663), so a plan's north angle turns it and the southern
hemisphere sees it in the north by construction.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from open_garden_planner.core.lunar import lunar_position
from open_garden_planner.core.scene3d import MoonState, SunState
from open_garden_planner.core.scene3d import look as L
from open_garden_planner.core.scene3d.frame import sun_direction_scene
from open_garden_planner.core.scene3d.weather import WEATHERS, living_look
from open_garden_planner.core.solar import scene_azimuth, solar_position

BERLIN = (52.52, 13.405)
SYDNEY = (-33.87, 151.21)
#: a high full moon over Berlin (24 Dec 2026, 00 UTC: 62° up, 99.9 % lit)
FULL_DEC = datetime(2026, 12, 24, 0, 0, tzinfo=UTC)
#: the new moon of 9 Dec 2026, midnight: below the horizon
NEW_DEC = datetime(2026, 12, 9, 0, 0, tzinfo=UTC)
#: the same full moon at Sydney's local midnight (24 Dec 2026, 13 UTC)
FULL_SYDNEY = datetime(2026, 12, 24, 13, 0, tzinfo=UTC)


def _night(moon: MoonState | None, north: float = 0.0) -> SunState:
    return SunState(-30.0, 0.0, north, moon)


class TestTheMoonsDirection:
    def test_the_sun_state_carries_the_moon_of_its_place_and_instant(self) -> None:
        sun = SunState.at_place(*BERLIN, FULL_DEC)
        position = lunar_position(*BERLIN, FULL_DEC)
        solar = solar_position(*BERLIN, FULL_DEC)
        assert (sun.elevation_deg, sun.azimuth_deg) == (solar.elevation_deg, solar.azimuth_deg)
        assert sun.moon is not None
        assert (sun.moon.elevation_deg, sun.moon.azimuth_deg) == (position.elevation_deg,
                                                                  position.azimuth_deg)
        assert sun.moon.illuminated_fraction == position.illuminated_fraction
        assert sun.moon.latitude_deg == BERLIN[0]

    @pytest.mark.parametrize("north", [0.0, 30.0, 90.0, 215.0])
    def test_the_moon_turns_with_the_plans_north_like_every_sun_surface(self, north: float) -> None:
        moon = MoonState(40.0, 165.0, 1.0)
        sun = _night(moon, north)
        expected = sun_direction_scene(40.0, scene_azimuth(165.0, north))
        assert sun.moon_direction_scene == pytest.approx(expected, abs=1e-12)
        look = L.look_for(sun)
        assert look.moon_travel_scene == pytest.approx(tuple(-c for c in expected), abs=1e-12)
        assert look.night_sky.moon_scene == pytest.approx(expected, abs=1e-12)

    def test_north_at_90_puts_a_southern_moon_in_the_plans_west(self) -> None:
        """A worked case of the rule: true north to the plan's right (90°) — the moon due
        south (compass 180°) stands at scene bearing 270°, the plan's left (−x)."""
        east, north, _up = _night(MoonState(30.0, 180.0, 1.0), 90.0).moon_direction_scene
        assert east == pytest.approx(-math.cos(math.radians(30.0)), abs=1e-12)
        assert north == pytest.approx(0.0, abs=1e-12)

    def test_the_southern_hemisphere_sees_its_midnight_moon_in_the_north(self) -> None:
        north_moon = SunState.at_place(*BERLIN, FULL_DEC)
        south_moon = SunState.at_place(*SYDNEY, FULL_SYDNEY)
        assert north_moon.moon is not None and south_moon.moon is not None
        assert north_moon.moon.is_up and south_moon.moon.is_up
        assert north_moon.moon_direction_scene[1] < -0.3, "Berlin: the moon stands south"
        assert south_moon.moon_direction_scene[1] > 0.3, "Sydney: the moon stands north"
        # the light travels away from it: north to south at Sydney
        assert L.look_for(south_moon).moon_travel_scene[1] < -0.3


class TestTheMoonlight:
    def test_a_full_risen_moon_is_the_full_moon_key(self) -> None:
        look = L.look_for(_night(MoonState(60.0, 180.0, 1.0)))
        assert look.night
        assert look.mood.sun_brightness == pytest.approx(L.FULL_MOON_BRIGHTNESS)

    @pytest.mark.parametrize("fraction", [0.0, 0.1, 0.5, 0.9, 1.0])
    def test_the_light_follows_the_phase(self, fraction: float) -> None:
        look = L.look_for(_night(MoonState(60.0, 180.0, fraction)))
        assert look.mood.sun_brightness == pytest.approx(L.FULL_MOON_BRIGHTNESS * fraction)

    def test_the_moon_rises_as_a_ramp_never_a_switch(self) -> None:
        """No light at the horizon, full from ``MOON_RISE_FADE_DEG``; the key's direction
        never jumps while it is lit (it is None only where the brightness is 0)."""
        heights = np.linspace(-1.0, 8.0, 181)
        brightness = [L.look_for(_night(MoonState(h, 120.0, 1.0))).mood.sun_brightness
                      for h in heights]
        assert brightness[0] == 0.0
        assert all(b2 >= b1 for b1, b2 in zip(brightness, brightness[1:], strict=False))
        assert max(abs(b2 - b1) for b1, b2 in zip(brightness, brightness[1:], strict=False)) \
            < 0.03 * L.FULL_MOON_BRIGHTNESS
        assert L.look_for(_night(MoonState(L.MOON_RISE_FADE_DEG, 120.0, 1.0))).mood.sun_brightness \
            == pytest.approx(L.FULL_MOON_BRIGHTNESS)
        for height in (-0.5, 0.0):
            look = L.look_for(_night(MoonState(height, 120.0, 1.0)))
            assert look.moon_travel_scene is None and look.mood.sun_brightness == 0.0

    @pytest.mark.parametrize("moon", [None, MoonState(-20.0, 0.0, 1.0)], ids=["no place", "set"])
    def test_without_a_moon_up_the_sky_alone_lights_the_night(self, moon: MoonState | None) -> None:
        look = L.look_for(_night(moon))
        assert look.night and look.moon_travel_scene is None
        assert look.mood.sun_brightness == 0.0
        # the readability floor: a cool ambient, never black (#953, #806)
        assert min(look.twilight_fill_linear) > 0.0

    def test_by_day_the_key_is_the_sun_whatever_the_moon_does(self) -> None:
        sun = SunState(40.0, 180.0, 0.0, MoonState(30.0, 90.0, 0.5))
        look = L.look_for(sun)
        assert look.moon_travel_scene is None and look.night_sky == L.NO_NIGHT_SKY
        assert look == L.look_for(SunState(40.0, 180.0))

    def test_a_new_moon_night_is_darker_than_a_full_moon_night_but_never_black(self) -> None:
        new = L.ground_light(living_look(SunState.at_place(*BERLIN, NEW_DEC), "high"))
        full = L.ground_light(living_look(SunState.at_place(*BERLIN, FULL_DEC), "high"))
        moonless = L.night_ground_light()
        assert new == pytest.approx(moonless, rel=1e-6), "the new moon is below the horizon"
        assert full > 1.5 * new
        assert moonless > 0.4 * L.anchor_lights()[1], "the floor: the night sky's own light"

    @pytest.mark.parametrize("weather", WEATHERS)
    def test_every_night_is_darker_than_its_sunset(self, weather: str) -> None:
        """Day for night was the bug: the spike's fixed moon lit the garden 1.8x brighter
        than the low sun at sunset (#802 lifted twilight to it). Now even the highest full
        moon of the year over Berlin (62°, Christmas 2026) lights it less than the sunset."""
        night = L.ground_light(living_look(SunState.at_place(*BERLIN, FULL_DEC), "high", weather))
        sunset = SunState(L.NIGHT_BELOW_DEG, 300.0, 0.0, MoonState(-20.0, 0.0, 1.0))
        evening = L.ground_light(living_look(sunset, "high", weather, dew=False))
        assert night < evening, weather


class TestTheNightSky:
    def test_a_day_has_no_moon_disc_and_no_stars(self) -> None:
        assert L.look_for(SunState(20.0, 180.0, 0.0, MoonState(30.0, 90.0, 1.0))).night_sky \
            == L.NO_NIGHT_SKY

    def test_the_disc_and_the_stars_come_with_the_night(self) -> None:
        moon = MoonState(30.0, 150.0, 0.5)
        dusk = L.look_for(SunState(-3.0, 300.0, 0.0, moon)).night_sky
        night = L.look_for(_night(moon)).night_sky
        assert 0.0 < dusk.moon < night.moon == 1.0
        assert 0.0 < dusk.stars < night.stars <= 1.0
        assert dusk.stars < dusk.moon, "the stars come later than the moon"

    def test_a_bright_moon_washes_out_part_of_the_stars(self) -> None:
        dark = L.look_for(_night(MoonState(-10.0, 0.0, 1.0))).night_sky
        bright = L.look_for(_night(MoonState(60.0, 180.0, 1.0))).night_sky
        assert dark.stars == pytest.approx(1.0)
        assert bright.stars == pytest.approx(1.0 - L.MOON_STAR_WASH)

    def test_the_disc_is_the_moons_own_size_and_place_and_faces_the_sun(self) -> None:
        sun = SunState.at_place(*BERLIN, FULL_DEC)
        night = L.look_for(sun).night_sky
        assert sun.moon is not None
        assert night.moon_radius_deg == sun.moon.angular_radius_deg
        assert night.moon_scene == sun.moon_direction_scene
        assert night.sun_scene == sun.direction_scene
        # full moon: the sun stands opposite it, so the disc's lit face is towards us
        lit = 0.5 * (1.0 - float(np.dot(night.moon_scene, night.sun_scene)))
        assert lit == pytest.approx(sun.moon.illuminated_fraction, abs=0.01)

    @pytest.mark.parametrize(("place", "when"), [(BERLIN, FULL_DEC), (SYDNEY, FULL_SYDNEY)])
    @pytest.mark.parametrize("north", [0.0, 70.0])
    def test_the_stars_turn_about_the_pole_of_the_place(self, place: tuple[float, float],
                                                        when: datetime, north: float) -> None:
        """The celestial axes are a rotation (orthonormal, right-handed), and the pole
        stands at the place's latitude above its north horizon — through the plan's north
        angle (the scene_azimuth rule); in the southern hemisphere it is below it."""
        sun = SunState.at_place(*place, when, north)
        axes = np.asarray(L.look_for(sun).night_sky.star_axes)
        assert axes @ axes.T == pytest.approx(np.eye(3), abs=1e-12)
        assert float(np.linalg.det(axes)) == pytest.approx(1.0, abs=1e-12)
        pole = axes[2]
        assert math.degrees(math.asin(pole[2])) == pytest.approx(place[0], abs=1e-9)
        bearing = math.degrees(math.atan2(pole[0], pole[1])) % 360.0
        assert (bearing - scene_azimuth(0.0, north) + 180.0) % 360.0 - 180.0 \
            == pytest.approx(0.0, abs=1e-9)

    def test_cloud_hides_the_stars_and_an_overcast_the_disc(self) -> None:
        sun = SunState.at_place(*BERLIN, FULL_DEC)
        clear = living_look(sun, "high", "clear").night_sky
        overcast = living_look(sun, "high", "overcast").night_sky
        assert clear.stars > 0.0 and clear.moon == 1.0
        assert overcast.stars < 0.05 * clear.stars and overcast.moon < 0.05


def _dusk(place: tuple[float, float], day: datetime) -> list[SunState]:
    """The plan's sun and moon through one evening, from a 6.5° sun to −8°, every 20 s of
    time (about 0.05° of the sun's fall at these latitudes)."""
    when = datetime(day.year, day.month, day.day, 12, tzinfo=UTC) - timedelta(hours=place[1] / 15.0)
    suns: list[SunState] = []
    while len(suns) < 2000:
        sun = SunState.at_place(*place, when)
        if solar_position(*place, when).hour_angle_deg > 0.0 and sun.elevation_deg <= 6.5:
            suns.append(sun)
            if sun.elevation_deg <= -8.0:
                break
        when += timedelta(seconds=20 if sun.elevation_deg <= 7.0 else 300)
    return suns


class TestTwilightIntoTheNight:
    @pytest.mark.parametrize("place", [BERLIN, SYDNEY], ids=["Berlin", "Sydney"])
    @pytest.mark.parametrize("weather", ["clear", "overcast"])
    def test_the_garden_falls_monotonically_into_the_night_of_every_moon(
            self, place: tuple[float, float], weather: str) -> None:
        """Through a whole lunation (every fourth evening of December 2026: new moon, the
        crescent high at dusk, the quarter, the full moon rising at sunset) the modelled
        light on open ground never rises more than one percent above the darkest it has
        been, from a 6.5° sun to the end of civil twilight (after it, a climbing moon
        brightens the night, as it should) (the rig's twilight sky colours are 8-bit: one code
        of an overcast's grey top, #707277 -> #6f7276, moves the light by up to 0.8 %; a
        moon rising in the dusk adds its light smoothly, as it should), never falls by more than 5 % between two samples (the
        night lies 3.5-9x under where the day ends; 3.8 % measured), and ends under the
        sunset. A high full moon at dusk would break it — and the sky has none: a full
        moon stands opposite the sun, rising as it sets."""
        for offset in range(0, 30, 4):
            suns = _dusk(place, datetime(2026, 12, 9, tzinfo=UTC) + timedelta(days=offset))
            light = [L.ground_light(living_look(sun, "high", weather, dew=False)) for sun in suns]
            # against the darkest light so far, not the step before: the 8-bit wiggle may
            # not add up into a brightening
            darkest = np.minimum.accumulate(light)
            rises = [(round(sun.elevation_deg, 2), now / low - 1.0) for sun, now, low in
                     zip(suns[1:], light[1:], darkest[:-1], strict=False)
                     if now > low * 1.01 and sun.elevation_deg >= L.TWILIGHT_DEG]
            assert not rises, (offset, rises[:5])
            assert max(abs(b - a) / a for a, b in zip(light, light[1:], strict=False)) < 0.05, offset
            assert light[-1] < 0.8 * light[0], offset
