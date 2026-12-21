"""Render the Beauty Board through the PRODUCTION 3D pipeline (Phase 17 L1.4, #385).

A dev tool for whoever builds or judges anything visible in 3D (``ogp-lush-cinematic``
§5) — not shipped behaviour. It loads a plan, and for every shot renders

    snapshot_records(scene, shot date) -> SceneSync(production_registry()) -> Quick3DSink
        -> Quick3DHost, lit by look_for(sun of that shot, preset)

into a PNG, and writes ``metrics.json`` with the numbers an artifact or a truth gate
is judged by. The sun of every shot is the plan's own (``core/solar`` at the plan's
location and the shot's instant); the models of every shot are built for the shot's
own date.

    venv/Scripts/python.exe scripts/render_beauty_board.py --out <dir> \
        --presets low,high --shots all --iou --orient --horizon --watchdog-s 1800

(Linux: ``QSG_RHI_BACKEND=opengl QT_QPA_PLATFORM=xcb LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a
-s "-screen 0 1920x1080x24" venv/bin/python scripts/render_beauty_board.py …``.)

Shots (the L0 spike's dates, times and cameras, so that a board of today can be
laid beside an L0 board): ``golden_hour``, ``sunset`` (the 6° golden anchor),
``noon``, ``morning``, ``december_noon``, ``night``, ``walk``.

``metrics.json`` — per shot: sun elevation and azimuth, ``sun_date`` and
``build_date`` (they must be equal), ``isolated_dark_px``, ``clipped_pct``,
``mean_luma``, the frame's Qt message counts and its timings; per run, when asked:

``--iou``      the shadow of a box caster against the analytic 2D shadow at 15° / 35°
               / 60°, in a PERSPECTIVE view WITH the preset's cascades, per preset
``--orient``   is north up and nothing mirrored (a top-down frame against the
               records' own footprints), and does the sky draw its sun at the solar
               azimuth (the disc read 25° off-centre)
``--horizon``  how the fogged meadow meets the sky, per mood and preset
``--moods``    ONE camera and ONE date under the suns of noon, golden hour, sunset and
               night: how dark the night is against the noon of the same shot
``--dusk``     the evening of the golden-hour shot from a 6° sun to a −7° one, one camera:
               the light must fade (luminance never rises) and crossing sunset (0.6° →
               0.4°) is no larger a step than a half degree of the day ramp
               (with ``--living``, ``--horizon``, ``--moods`` and ``--dusk`` run again under
               each cloudy weather — ADR-070's cloudy evening: ``moods_<weather>`` /
               ``sunset_over_noon``)
``--fence``    the plan's fences alone against the same frame without them, at the noon
               camera, per preset: how the pickets alias (dark share, Laplacian)
``--edge``     an empty plan at golden hour and noon: the luma step where the plan
               rectangle meets the meadow (gate: within 1) — since #798 on the frame less
               the same view without a plan, so that the grass on both sides cancels
``--meadow``   #798: the meadow and the plan's open ground — the app's default framing and
               an eye-level view from the plan's south side, at the noon shot's sun: the
               share of FLAT pixels (the survey's felt table: local luma std under 1.5),
               the meadow's own texture and mean; the far meadow's flicker while the
               default framing orbits and while the camera flies low beside the plan
               (fixed ground points followed through the move); and whether the grass's
               repeat shows, from 60 m straight above the empty meadow.
               ``--meadow-stills`` renders its two stills only.
               ``--open-ground grass|flat`` and ``--meadow-surface 0|1|2`` override the
               look's switch and the preset's surface in EVERY frame of the run (the
               owner's variants; the cost of a cheaper Low)
``--stairs``   #734: a 23.8 m solid panel and a picket fence at the plan's south edge at
               the golden-hour (15.2°) and sunset (5.9°) suns, seen by the golden-hour
               camera and the app's default framing as a picture sees them (the shadow
               map fitted to the casters), on bare ground (#1012: the edge tracer
               reads the grass texture as edge): the long shadow's edge against the analytic
               line per view-depth bin (its staircase, cm and px), the lit share of the
               panel's foot, the streaks in the fence's shadow; and the edge's crawl while
               the golden-hour camera orbits 0.5° a frame, and while it is held and the sun
               moves (a time-lapse), each in the view's fit and a picture's
``--ao-bias CM``  override ``look.atmosphere.ao_bias_cm`` in every frame (#1012: the
               aoBias 1.4 vs 1.0 owner comparison; default: the look's own value)
``--ao-fascia`` #1012: the grazing-light fascia/plaster close-up that motivated #887, on
               ``bench_built.ogp``: the alley between the house and studio walls at the
               golden-hour sun, the camera trucking north along the wall (8 frames)
``--photo-shadows``  every frame with a picture's shadow fit (to the casters) instead of
               the view's texel-locked one (#734)
``--night``    #806: nights of the plan's own moon (``NIGHT_CASES``: its phases, a new moon,
               north at 45°, Sydney): the meadow against the sky at eye level, the stars,
               the moon's disc (its lit share and which side is lit) and the windows of
               the buildings lit and dark
``--sky-bands`` sky-only frames toward, across and away from a 300° sun, clear and under
               each closed weather, binned by world elevation (#716, #719): how far the
               clear sky darkens toward the horizon, its 6–15° band, and the haze band
               (3°) against the cloud deck (10°). Recorded only; the render tier judges
               it against the painted sky's board
``--fps-seconds N``  frames a SHOWN view presents per second with the wind running,
               per preset — or, where nothing is presented (the display asleep), the
               cost of a finished readback, labelled as such

``--software`` renders on the graphics API's software adapter (WARP on Direct3D), the
workspace's compatibility mode: no sky texture and no light probe, a plain
background and a flat fill. ``--list`` prints the shots with their suns and renders
nothing.

HOW IT RENDERS. Every frame is a host of its own that is never shown
(``quick3d/offscreen.render_records``): nothing a probe does can leak into the next
frame (the spike's ``preserved_state`` lesson, by construction — and checked in
pixels: ``probe_restore_frame_diff`` is the first shot rendered again after the
probes), every frame's Qt messages are recorded, and a QML or shader error fails
the run. The wind is at rest in every frame: its clock is 0. Only ``--fps-seconds``
shows a window.

THE LOG is ``<out>/board.log``, flushed per line, and ``metrics.json`` is rewritten
after every phase; ``--watchdog-s`` dumps every thread's stack into the log and
ends the process (exit code 1). On a software rasteriser one frame can take a long
time: a slow board is not a hung board — read the log. Exit codes: 0 ok · 1
watchdog · 2 an error · 4 Qt reported a shader or QML error.

ISOLATED from the user's own stores (``scripts/script_isolation.py``): loading a plan
writes Recent Files, and outside pytest the settings are the user's.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import statistics
import sys
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

REPO = Path(__file__).resolve().parent.parent
for _entry in (str(REPO / "src"), str(Path(__file__).resolve().parent)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)   # this checkout's package; the probes beside this file

import script_isolation  # noqa: E402  (before the app is imported)

if __name__ == "__main__":
    script_isolation.isolate_profile()

import board_probes as probes  # noqa: E402  (numpy only)

from open_garden_planner.core.plain_text import log_text  # noqa: E402
from open_garden_planner.core.scene3d import (  # noqa: E402
    GroundSpec,
    Material,
    Params,
    Record,
    SunState,
    Transform,
    pose_ring,
)
from open_garden_planner.core.scene3d.look import (  # noqa: E402
    MEADOW_FLAT,
    NEUTRAL_DAY,
    PRESETS,
    LookSpec,
    look_for,
)
from open_garden_planner.core.shadow_geometry import (  # noqa: E402
    compute_scene_shadows,
    polyline_footprint,
)

DEFAULT_PLAN = REPO / "tests" / "fixtures" / "plans" / "bench_small.ogp"
QT_ERRORS_EXIT = 4
#: The sun a plan without a location gets in the app (FR-SUN-06) — and here.
NO_LOCATION_SUN = SunState(elevation_deg=50.0, azimuth_deg=180.0)
#: A sentinel for "the key was absent", so a restore removes it instead of writing None.
_MISSING = object()


# ── the shots ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class BoardShot:
    """One frame of the board: a moment (UTC) and a camera, scene frame (E, N, up)."""

    name: str
    when_utc: datetime
    eye: tuple[float, float, float]
    target: tuple[float, float, float]
    fov_deg: float


def default_shots(width: float, depth: float) -> list[BoardShot]:
    """The board's shots for a plan of ``width`` x ``depth`` cm — the L0 spike's
    (pinned against its answers, frozen in ``tests/data/l0_spike_reference.json`` when L1.10
    deleted the spike).
    Times are UTC; the sun is the plan's. ``sunset`` samples the golden anchor
    itself (5.9° on the bench plan); ``golden_hour`` (15.2°) and ``december_noon``
    (14.0°) lie between the golden and the noon rig."""
    cx, cy = width / 2, depth / 2
    diag = math.hypot(width, depth)
    june, december = date(2026, 6, 21), date(2026, 12, 21)

    def utc(day: date, hour: int, minute: int = 0) -> datetime:
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC)

    south_east = (cx + 0.62 * width, cy - 0.95 * depth, 0.36 * diag)
    hero = (cx + 0.55 * width, cy - 0.78 * depth, 0.17 * diag)
    hero_target = (cx - 0.08 * width, cy + 0.1 * depth, 160.0)
    south_west = (cx - 0.62 * width, cy - 0.95 * depth, 0.40 * diag)
    return [
        BoardShot("golden_hour", utc(june, 17, 30), hero, hero_target, 46.0),
        BoardShot("sunset", utc(june, 18, 38), hero, hero_target, 46.0),
        BoardShot("noon", utc(june, 11), south_west, (cx + 0.04 * width, cy, 40.0), 42.0),
        BoardShot("morning", utc(june, 6), (cx - 0.85 * width, cy - 0.35 * depth, 0.22 * diag),
                  (cx + 0.1 * width, cy, 60.0), 44.0),
        BoardShot("december_noon", utc(december, 11), south_east, (cx, cy, 40.0), 42.0),
        BoardShot("night", utc(june, 21, 30), south_east, (cx, cy, 40.0), 42.0),
        BoardShot("walk", utc(june, 14, 30), (cx - 0.21 * width, cy + 0.03 * depth, 165.0),
                  (cx + 0.35 * width, cy - 0.35 * depth, 70.0), 62.0),
    ]


def living_shots(width: float, depth: float) -> list[tuple[BoardShot, str]]:
    """The living garden's shots (L5, #389): (shot, weather). The default shots'
    cameras, at the moments each mood needs: an overcast and a rainy noon, a snowy
    December, a morning with dew, an October afternoon with falling leaves, a June
    noon with butterflies close to the flowers, a June evening with fireflies and a
    night with the garden lights on."""
    cx, cy = width / 2, depth / 2
    diag = math.hypot(width, depth)
    june, december, october = date(2026, 6, 21), date(2026, 12, 21), date(2026, 10, 20)

    def utc(day: date, hour: int, minute: int = 0) -> datetime:
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC)

    south_west = (cx - 0.62 * width, cy - 0.95 * depth, 0.40 * diag)
    south_east = (cx + 0.62 * width, cy - 0.95 * depth, 0.36 * diag)
    hero = (cx + 0.55 * width, cy - 0.78 * depth, 0.17 * diag)
    hero_target = (cx - 0.08 * width, cy + 0.1 * depth, 160.0)
    low = (cx + 0.35 * width, cy - 0.45 * depth, 0.08 * diag)
    low_target = (cx - 0.05 * width, cy + 0.1 * depth, 90.0)
    middle = (cx, cy, 40.0)
    return [
        (BoardShot("overcast", utc(june, 11), south_west, middle, 42.0), "overcast"),
        (BoardShot("rain", utc(june, 14, 30), hero, hero_target, 46.0), "rain"),
        (BoardShot("snow", utc(december, 11), south_east, middle, 42.0), "snow"),
        (BoardShot("morning_dew", utc(june, 3, 45), hero, hero_target, 46.0), "clear"),
        (BoardShot("autumn_leaves", utc(october, 13), low, low_target, 50.0), "clear"),
        (BoardShot("butterflies", utc(june, 11), low, low_target, 50.0), "clear"),
        (BoardShot("fireflies", utc(june, 20, 15), low, low_target, 50.0), "clear"),
        (BoardShot("lights_night", utc(june, 22, 30), hero, hero_target, 46.0), "clear"),
    ]


# ── the probes' own scenes (plain data) ──────────────────────────────────────

#: The box caster of the shadow gate: the spike's (100 x 100 x 200 cm), sun azimuth 225°.
CASTER_SIDE, CASTER_HEIGHT, IOU_AZIMUTH = 100.0, 200.0, 225.0
IOU_ELEVATIONS = (15.0, 35.0, 60.0)
#: A plan rectangle around the caster, large enough for the 15° shadow (7.5 m).
IOU_GROUND = GroundSpec(4000.0, 4000.0)
IOU_CENTRE = (1600.0, 1600.0)
CASTER_TINT = (208, 16, 16, 255)
#: The sky views of the azimuth probe: a low, a normal and a high sun (#717 added 6°, 30°
#: and 60° to the original 12°), looked at 25° to its left and right (a disc in the middle
#: of the frame only proves the direction), pitched 2° above the sun. At a low sun the
#: disc finder needs its white-plateau path (#717): the warm horizon band outscored it.
SKY_SUN_ELEVATIONS = (6.0, 12.0, 30.0, 60.0)
SKY_PITCH_OFFSET_DEG, SKY_FOV_DEG = 2.0, 70.0
SKY_OFFSETS_DEG = (-25.0, 25.0)
SKY_AZIMUTHS = (90.0, 180.0, 270.0)
SKY_MAX_ERROR_DEG = 6.0
#: The disc-finder's own accuracy, the #717 acceptance: 0.25° at every added sun. Kept
#: apart from the direction gate (6°), which judges the sky, not the instrument.
SKY_DISC_ERROR_BOUND_DEG = 0.25
#: The moods the horizon probe looks at, by the name of the shot whose sun it uses.
HORIZON_SHOTS = ("noon", "golden_hour", "sunset", "night")
HORIZON_DISTANCES_M = (67, 202, 403, 600)
#: The largest adjacent-row luma step of the far meadow (#714): 3.44 / 3.48 at 403 m /
#: 15° and 3.11 at 67 m / 31.6° on the current scene (the issue's own numbers, identical
#: with and without L7), every other row at most 2.74. The old 3.0 came from L4's
#: earlier fog; re-derived, and the reason recorded in ADR-059's addendum.
HORIZON_STEP_BOUND = 3.6
#: #734: a long fence's low-sun shadow on the meadow. The family-garden plan's south fence
#: (120 cm, 23.8 m, the plan's south edge) as a probe of its own on a bare plan, built by
#: the production builders in two sections: the picket fence of the issue and a solid
#: panel (``PLAIN``: what the shadow map does with a straight edge, without the pickets).
#: The suns are the board's golden hour and sunset on that plan (Berlin, 21 June), from
#: the WNW: the shadow falls south across the meadow, toward the board's cameras.
STAIRS_SUNS = ((15.2, 288.8), (5.9, 301.5))
STAIRS_HEIGHT_CM, STAIRS_NORTH_CM, STAIRS_INSET_CM = 120.0, 10.0, 10.0
STAIRS_CASTERS = ("WOODEN_FENCE", "PLAIN")
#: The solid panel's thickness (cm): its stroke.
STAIRS_PANEL_CM = 8.0
#: The line along the panel's foot: this far out from its shaded face (cm) — past the
#: 10 cm the shadow bias lights at a 6° sun (5 cm across the line), inside the teeth a
#: coarse cascade lights there (one texel / sin(elevation) along the light).
STAIRS_FOOT_CM = 15.0
#: The orbit: the default framing turned this much per frame, for this many frames, the
#: edge averaged over this length before frames are compared (``probes.edge_swim``).
STAIRS_ORBIT_STEP_DEG, STAIRS_ORBIT_FRAMES, STAIRS_SWIM_SMOOTH_CM = 0.5, 8, 30.0
#: The orbit's scene spans a garden: the panel and a column this tall at each plan corner
#: (a garden's casters fill the plan and stand as tall as its trees; with the panel alone
#: the near cascades never cut the casters' box, and a fitted map did not crawl).
STAIRS_COLUMN_CM, STAIRS_COLUMN_HEIGHT_CM = 50.0, 1000.0
#: The time-lapse: the orbit's scene, the golden-hour camera HELD, the sun stepping this far a
#: frame (elevation, azimuth) from the golden hour toward sunset, ``STAIRS_ORBIT_FRAMES``
#: frames — a day's time-lapse at about 3.5 minutes a frame (golden hour to sunset in 24).
STAIRS_TIMELAPSE_STEP_DEG = (-0.4, 0.55)
#: The streak lines: this far south of the fence (cm), inside its shadow at the 6° sun
#: (they see the slits between the pickets under, between and over the rails).
STAIRS_STREAK_OFFSETS_CM = (100.0, 250.0, 350.0, 420.0)
#: The weathers whose sky is not the clear one (L5; partly cloudy since L7): ``--living``
#: runs the horizon probe, the mood strip and the dusk under each — an overcast sky draws
#: its horizon otherwise (3D review of L5).
HORIZON_WEATHERS = ("partly_cloudy", "overcast", "rain", "snow")
#: #806 ``--night``: nights of the plan's own moon (its place unless one is named), each
#: (name, (lat, lon) or None, UTC, north angle): a waxing quarter low in the west (the
#: board's night shot), a full moon high and one low, a new moon (below the horizon) in
#: December and in June (the season's grass tint differs), a
#: young crescent at dusk, a waning quarter before dawn, the high full moon with north
#: at 45° on the plan, and Sydney's full moon at local midnight (in the NORTH).
NIGHT_CASES: tuple[tuple[str, tuple[float, float] | None, datetime, float], ...] = (
    ("quarter_west", None, datetime(2026, 6, 21, 21, 30, tzinfo=UTC), 0.0),
    ("full_high", None, datetime(2026, 12, 24, 0, 0, tzinfo=UTC), 0.0),
    ("full_low", None, datetime(2026, 6, 30, 0, 0, tzinfo=UTC), 0.0),
    ("new_moon", None, datetime(2026, 12, 9, 0, 0, tzinfo=UTC), 0.0),
    ("new_moon_june", None, datetime(2026, 6, 15, 0, 0, tzinfo=UTC), 0.0),
    ("crescent", None, datetime(2026, 10, 13, 17, 30, tzinfo=UTC), 0.0),
    ("waning_quarter", None, datetime(2026, 10, 3, 3, 0, tzinfo=UTC), 0.0),
    ("full_high_north45", None, datetime(2026, 12, 24, 0, 0, tzinfo=UTC), 45.0),
    ("sydney_full", (-33.87, 151.21), datetime(2026, 12, 24, 13, 0, tzinfo=UTC), 0.0),
)
#: #687: the weathers whose ambient occlusion ``--living`` measures (clear for comparison):
#: each on the overcast shot's camera (snow on the snow shot's), and the box caster's foot
#: at this sun.
OCCLUSION_WEATHERS = ("clear", "partly_cloudy", "overcast", "rain", "snow")
OCCLUSION_ELEVATION = 15.0
#: #1012: the grazing-light fascia/plaster close-up that motivated #887. The plan is
#: ``tests/fixtures/plans/bench_built.ogp`` (26 x 18 m): the 160 cm alley between the
#: house's east wall and the studio's west wall, at the board's golden-hour sun (15.2°,
#: 288.8° from the WNW: it rakes the studio's west-facing plaster and its eave/fascia).
#: The camera trucks north along the studio wall by ``AO_FASCIA_STEP_CM`` a frame.
AO_FASCIA_PLAN_SIZE = (2600.0, 1800.0)
AO_FASCIA_EYE_CM = (1200.0, 1380.0, 260.0)
AO_FASCIA_TARGET_CM = (1280.0, 1740.0, 330.0)
AO_FASCIA_FOV_DEG = 38.0
AO_FASCIA_FRAMES, AO_FASCIA_STEP_CM = 8, 10.0


def sky_band_camera(bearing_deg: float, size: tuple[int, int]) -> probes.Pinhole:
    """The sky-band probe's camera (#716, #719): eye height over the empty meadow, looking
    along ``bearing_deg`` pitched ``SKY_BAND_PITCH_DEG`` up."""
    bearing = math.radians(bearing_deg)
    return probes.Pinhole(
        eye=(0.0, 0.0, 160.0),
        target=(math.sin(bearing) * 1000.0, math.cos(bearing) * 1000.0,
                160.0 + 1000.0 * math.tan(math.radians(SKY_BAND_PITCH_DEG))),
        fov_deg=SKY_BAND_FOV_DEG, size=size)


def weather_look(sun: SunState, preset: str, weather: str = "clear") -> LookSpec:
    """The look a probe judges under ``weather``: ``look_for`` when clear, else
    ``living_look`` with its rain or snow left out — a probe reads the light, the fog and
    the sky, not the streaks (``--living`` with ``--horizon``, ``--moods``, ``--dusk``)."""
    if weather == "clear":
        return look_for(sun, preset)
    from open_garden_planner.core.scene3d.weather import living_look

    look = living_look(sun, preset, weather)
    return replace(look, atmosphere=replace(look.atmosphere, precipitation="none",
                                            precip_density=0.0))


def distant_horizon_cameras(width: float, depth: float, size: tuple[int, int], bearing_deg: float
                            ) -> list[tuple[int, float, probes.Pinhole]]:
    """The camera distances that move fog, AO and the meadow's far edge into view."""
    from open_garden_planner.core.scene3d.camera import DEFAULT_PITCH_DEG

    bearing = math.radians(bearing_deg)
    target = (width / 2.0, depth / 2.0, 0.0)
    result = []
    for pitch in (DEFAULT_PITCH_DEG, 15.0):
        angle = math.radians(pitch)
        for distance_m in HORIZON_DISTANCES_M:
            reach = 100.0 * distance_m
            eye = (target[0] - math.sin(bearing) * reach * math.cos(angle),
                   target[1] - math.cos(bearing) * reach * math.cos(angle), reach * math.sin(angle))
            result.append((distance_m, pitch, probes.Pinhole(eye, target, 40.0, size)))
    return result


def meadow_margin(width: float, depth: float) -> float:
    """#798: how far outside the plan the judged meadow begins, cm."""
    return min(MEADOW_MARGIN_CM, MEADOW_MARGIN_SHARE * max(width, depth))


def far_meadow_points(view: probes.Pinhole, plan: tuple[float, float, float, float],
                      margin_cm: float) -> np.ndarray:
    """#798: the FAR meadow's ground points (east, north) a move follows, from its first
    view: ``MEADOW_FAR_CM`` from the camera's foot (from nearer for a view that sees no 30 m,
    ``MEADOW_FAR_SHARE``), outside the plan by ``margin_cm``, at most ``MEADOW_TRACK_POINTS``
    spread over the band."""
    east, north, distance = probes.ground_hits(view)
    seen = probes.meadow_mask(view, plan, margin_cm=margin_cm)
    if not seen.any():
        return np.zeros((0, 2))
    near = min(MEADOW_FAR_CM[0], MEADOW_FAR_SHARE * float(np.nanmax(distance[seen])))
    mask = probes.meadow_mask(view, plan, margin_cm=margin_cm, near_cm=near, far_cm=MEADOW_FAR_CM[1])
    picked = np.flatnonzero(mask.ravel())
    if picked.size > MEADOW_TRACK_POINTS:
        picked = picked[np.linspace(0, picked.size - 1, MEADOW_TRACK_POINTS).astype(int)]
    return np.column_stack([east.ravel()[picked], north.ravel()[picked]])


def meadow_still(rgb: np.ndarray, view: probes.Pinhole, plan: tuple[float, float, float, float]
                 ) -> dict[str, Any]:
    """#798: a still's meadow numbers — ``flat_share`` of the whole frame, of the ground
    below the horizon and of the meadow (``meadow_margin`` outside ``plan``), the meadow's
    mean luma and luma std, and the frame's own statistics."""
    rows, cols = rgb.shape[:2]
    view = view.scaled((cols, rows))
    ground = np.zeros((rows, cols), dtype=bool)
    ground[min(max(int(math.ceil(view.horizon_row())) + 3, 0), rows):] = True
    mask = probes.meadow_mask(view, plan, margin_cm=meadow_margin(plan[2] - plan[0], plan[3] - plan[1]))
    values = probes.luma(rgb)
    return {"frame": probes.flat_share(rgb), "ground": probes.flat_share(rgb, ground),
            "meadow": probes.flat_share(rgb, mask),
            "meadow_luma": round(float(values[mask].mean()), 2) if mask.any() else None,
            "meadow_luma_std": round(float(values[mask].std()), 2) if mask.any() else None,
            **probes.frame_stats(rgb)}


def meadow_move(frames: list[np.ndarray], views: list[probes.Pinhole],
                plan: tuple[float, float, float, float]) -> dict[str, Any]:
    """#798: how the far meadow flickers through a move: ``far_meadow_points`` of the first
    view followed through every frame (``probes.track_luma``, ``probes.temporal_noise``)."""
    first = views[0].scaled((frames[0].shape[1], frames[0].shape[0]))
    points = far_meadow_points(first, plan, meadow_margin(plan[2] - plan[0], plan[3] - plan[1]))
    return {"frames": len(frames), **probes.temporal_noise(probes.track_luma(frames, views, points))}


def meadow_cameras(width: float, depth: float, top: float, size: tuple[int, int]
                   ) -> dict[str, Any]:
    """#798: the meadow phase's cameras for a plan of ``width`` x ``depth`` cm whose tallest
    part stands ``top`` cm high, for frames of ``size``: ``default`` (the whole plan
    framed, ``camera.frame_pose`` — the app's opening view until #888, which now opens
    closer (``camera.opening_pose``); kept here because this phase judges the meadow,
    and the wide view is where the meadow is most of the picture), ``eye`` (the walk shot's camera), ``orbit`` (the
    default framing turning ``MEADOW_ORBIT_STEP_DEG`` a frame), ``flight`` (low, flying
    east along the plan's south side) and ``above`` (straight down onto the meadow at the
    scene origin). Plain arithmetic: ``tests/unit/test_render_beauty_board.py`` checks
    that each sees what the phase judges."""
    from open_garden_planner.core.scene3d.camera import FOV_DEG, Bounds, frame_pose

    pose = frame_pose(Bounds.of_plan(width, depth, top), size[0] / size[1])
    walk = next(shot for shot in default_shots(width, depth) if shot.name == "walk")
    orbit = [probes.Pinhole(moved.eye, moved.target_scene, FOV_DEG, size)
             for moved in (replace(pose, yaw_deg=pose.yaw_deg + MEADOW_ORBIT_STEP_DEG * index)
                           for index in range(MEADOW_FRAMES))]
    flight = []
    for index in range(MEADOW_FRAMES):
        east = -0.25 * width + MEADOW_FLIGHT_STEP_CM * index
        flight.append(probes.Pinhole(
            (east, -MEADOW_FLIGHT_SOUTH_CM, MEADOW_FLIGHT_EYE_CM),
            (east + 4000.0, -MEADOW_FLIGHT_SOUTH_CM + 1500.0, 0.0), FOV_DEG, size))
    return {"default": probes.Pinhole(pose.eye, pose.target_scene, FOV_DEG, size),
            "eye": probes.Pinhole(walk.eye, walk.target, walk.fov_deg, size),
            "orbit": orbit, "flight": flight,
            "above": probes.Pinhole((0.0, 0.0, MEADOW_REPEAT_HEIGHT_CM), (0.0, 1.0, 0.0),
                                    MEADOW_REPEAT_FOV_DEG, size)}


def caster_footprint() -> list[tuple[float, float]]:
    half, (east, north) = CASTER_SIDE / 2.0, IOU_CENTRE
    return [(east - half, north - half), (east + half, north - half),
            (east + half, north + half), (east - half, north + half)]


def caster_record() -> Record:
    half = CASTER_SIDE / 2.0
    ring = ((-half, -half), (half, -half), (half, half), (-half, half))
    return Record(item_id="caster", kind="SHED", shape="rectangle", footprints=(ring,),
                  transform=Transform(east_cm=IOU_CENTRE[0], north_cm=IOU_CENTRE[1]),
                  material=Material("SHED", fill_rgba=CASTER_TINT), height_cm=CASTER_HEIGHT,
                  params=Params({"seed": "caster"}))


def lamp_records(width: float, depth: float) -> dict[str, Record]:
    """The night shot's garden lights (L5.4): three lanterns along the plan's middle and
    a string of lights across it — records of their own, so that the board's plans
    (and every digest of their records) stay as they are."""
    cx, cy = width / 2.0, depth / 2.0
    out: dict[str, Record] = {}
    for index, (east, north) in enumerate(((cx - 0.30 * width, cy - 0.10 * depth),
                                           (cx - 0.05 * width, cy - 0.22 * depth),
                                           (cx + 0.22 * width, cy - 0.05 * depth))):
        angle = [2.0 * math.pi * k / 24 for k in range(24)]
        ring = tuple((20.0 * math.cos(a), 20.0 * math.sin(a)) for a in angle)
        item = f"lamp_{index}"
        out[item] = Record(item_id=item, kind="GARDEN_LIGHT", shape="circle", footprints=(ring,),
                           transform=Transform(east_cm=east, north_cm=north),
                           material=Material("GARDEN_LIGHT", fill_rgba=(49, 53, 56, 255)),
                           height_cm=110.0, params=Params({"seed": item, "radius_cm": 20.0}))
    # a string is a line (owner's manual test of L5): three posts in a shallow V
    line = ((-220.0, 0.0), (0.0, 40.0), (220.0, 0.0))
    strip = tuple(tuple(ring) for ring in polyline_footprint(list(line), 12.0))
    out["string_0"] = Record(item_id="string_0", kind="STRING_LIGHTS", shape="polyline",
                             footprints=strip, path=line, path_width_cm=12.0,
                             transform=Transform(east_cm=cx - 0.15 * width, north_cm=cy - 0.32 * depth),
                             material=Material("STRING_LIGHTS", stroke_rgba=(48, 51, 54, 255)),
                             height_cm=250.0, params=Params({"seed": "string_0"}))
    return out


def stairs_record(style: str, west: float, east: float) -> Record:
    """``--stairs``' caster: a straight line from ``west`` to ``east`` at the plan's south
    edge, ``STAIRS_HEIGHT_CM`` tall, built in ``style`` (a fence style or ``PLAIN``)."""
    width = STAIRS_PANEL_CM if style == "PLAIN" else 3.0
    middle = (west + east) / 2.0
    line = ((west - middle, 0.0), (east - middle, 0.0))
    strip = tuple(tuple(ring) for ring in polyline_footprint(list(line), width))
    return Record(item_id="stairs", kind="FENCE", shape="polyline", footprints=strip, path=line,
                  path_width_cm=width,
                  transform=Transform(east_cm=middle, north_cm=STAIRS_NORTH_CM),
                  material=Material("FENCE", stroke_rgba=(139, 90, 43, 255)),
                  height_cm=STAIRS_HEIGHT_CM, params=Params({"seed": "stairs", "path_style": style}))


def column_record(item_id: str, east: float, north: float, height: float) -> Record:
    """A square column (``STAIRS_COLUMN_CM`` a side): a ``PLAIN`` line as long as it is wide."""
    side = STAIRS_COLUMN_CM
    line = ((-side / 2.0, 0.0), (side / 2.0, 0.0))
    strip = tuple(tuple(ring) for ring in polyline_footprint(list(line), side))
    return Record(item_id=item_id, kind="FENCE", shape="polyline", footprints=strip, path=line,
                  path_width_cm=side, transform=Transform(east_cm=east, north_cm=north),
                  material=Material("FENCE", stroke_rgba=(110, 110, 110, 255)), height_cm=height,
                  params=Params({"seed": item_id, "path_style": "PLAIN"}))


def stairs_motion_records(width: float, depth: float) -> dict[str, Record]:
    """The scene the orbit and the time-lapse move through: the panel and a tall column at
    each plan corner (``STAIRS_COLUMN_*``)."""
    records = {"stairs": stairs_record("PLAIN", STAIRS_INSET_CM, width - STAIRS_INSET_CM)}
    for index, (east, north) in enumerate(((0.0, 0.0), (width, 0.0), (0.0, depth), (width, depth))):
        records[f"column_{index}"] = column_record(f"column_{index}", east, north,
                                                   STAIRS_COLUMN_HEIGHT_CM)
    return records


def stairs_timelapse_suns(frames: int = STAIRS_ORBIT_FRAMES) -> list[tuple[float, float]]:
    """The time-lapse's suns (elevation, azimuth): from the board's golden hour, one
    ``STAIRS_TIMELAPSE_STEP_DEG`` a frame."""
    elevation, azimuth = max(STAIRS_SUNS)
    step_elevation, step_azimuth = STAIRS_TIMELAPSE_STEP_DEG
    return [(round(elevation + step_elevation * k, 3), round(azimuth + step_azimuth * k, 3))
            for k in range(frames)]


def stairs_cameras(width: float, depth: float, size: tuple[int, int]) -> dict[str, probes.Pinhole]:
    """``--stairs``' two production cameras for a plan of ``width`` x ``depth`` cm: the
    board's golden-hour camera (``hero``) and the whole plan framed (``framed``:
    ``camera.frame_pose``, the app's opening view before #888)."""
    from open_garden_planner.core.scene3d.camera import Bounds, frame_pose

    hero = next(shot for shot in default_shots(width, depth) if shot.name == "golden_hour")
    pose = frame_pose(Bounds.of_plan(width, depth), size[0] / size[1])
    return {"hero": probes.Pinhole(hero.eye, hero.target, hero.fov_deg, size),
            "framed": probes.Pinhole(pose.eye, pose.target_scene, 40.0, size)}


def stairs_trace(rgb: np.ndarray, camera: probes.Pinhole, caster: str, elevation: float,
                 azimuth: float, width: float) -> dict[str, Any]:
    """The ``--stairs`` caster's shadow edge in one frame (``probes.shadow_edge_trace``):
    against the analytic line — the panel's south face, the fence's centre line (its
    posts are ``STAIRS_HEIGHT_CM`` tall) — shifted by height / tan(elevation) along the
    shadow, read 40 % of the shadow's depth either side (at most 120 cm)."""
    west, east = STAIRS_INSET_CM, width - STAIRS_INSET_CM
    reach = STAIRS_HEIGHT_CM / math.tan(math.radians(elevation))
    travel = math.radians(azimuth + 180.0)
    shift = (math.sin(travel) * reach, math.cos(travel) * reach)
    face = STAIRS_PANEL_CM / 2.0 if caster == "PLAIN" else 0.0
    return probes.shadow_edge_trace(
        rgb, camera, (west + shift[0], STAIRS_NORTH_CM - face + shift[1]),
        (east + shift[0], STAIRS_NORTH_CM - face + shift[1]), (0.0, -1.0),
        half_width_cm=min(0.4 * abs(shift[1]), 120.0))


def stairs_measure(rgb: np.ndarray, camera: probes.Pinhole, caster: str, elevation: float,
                   azimuth: float, width: float) -> dict[str, Any]:
    """One ``--stairs`` frame's numbers. ``edge``: the shadow's far edge
    (``stairs_trace``) and its staircase per view-depth bin (``probes.edge_staircase``).
    For the picket fence under the lowest sun, ``streaks``: lines inside its shadow
    (``STAIRS_STREAK_OFFSETS_CM`` south of it) box-filtered over one picket pitch
    (``probes.shadow_streaks``) against the lit plan north of the fence."""
    from open_garden_planner.core.scene3d.builders.fences import PICKET_PITCH_CM

    west, east = STAIRS_INSET_CM, width - STAIRS_INSET_CM
    trace = stairs_trace(rgb, camera, caster, elevation, azimuth, width)
    out: dict[str, Any] = {"edge": probes.edge_staircase(trace)}
    if caster == "PLAIN":   # its foot: in the shadow from the face on (past the bias)
        reach = STAIRS_HEIGHT_CM / math.tan(math.radians(elevation))
        band = abs(math.cos(math.radians(azimuth + 180.0))) * reach
        face = STAIRS_NORTH_CM - STAIRS_PANEL_CM / 2.0

        def line(north: float) -> np.ndarray:
            return probes.ground_line_luma(rgb, camera, (west, north), (east, north))

        base, deep = line(face - STAIRS_FOOT_CM), line(face - 0.5 * band)
        out["foot"] = {"lit_share": probes.lit_share(base, deep, line(STAIRS_NORTH_CM + 150.0)),
                       "samples": int(len(base))}
    if caster != "PLAIN" and elevation == min(sun[0] for sun in STAIRS_SUNS):
        lit = probes.shadow_streaks(rgb, camera, (west + 200.0, STAIRS_NORTH_CM + 150.0),
                                    (east - 200.0, STAIRS_NORTH_CM + 150.0),
                                    period_cm=PICKET_PITCH_CM, lit_luma=0.0, min_period_px=0.0)
        lit_luma = lit.get("mean_luma")
        out["streaks"] = {} if lit_luma is None else {
            f"{offset:g}cm": probes.shadow_streaks(
                rgb, camera, (west, STAIRS_NORTH_CM - offset), (east, STAIRS_NORTH_CM - offset),
                period_cm=PICKET_PITCH_CM, lit_luma=float(lit_luma))
            for offset in STAIRS_STREAK_OFFSETS_CM}
    return out


def iou_camera(elevation: float, size: tuple[int, int]) -> probes.Pinhole:
    """A camera that sees the caster and the whole of its shadow from the side: the
    shadow falls north-east, the camera stands south-east of its middle."""
    reach = CASTER_HEIGHT / math.tan(math.radians(elevation)) * math.sin(math.radians(45.0))
    middle = (IOU_CENTRE[0] + reach / 2.0, IOU_CENTRE[1] + reach / 2.0)
    span = max(reach * math.sqrt(2.0) + 2.0 * CASTER_SIDE, 500.0)
    back = span * 1.15
    return probes.Pinhole(eye=(middle[0] + back * 0.75, middle[1] - back * 0.75, back * 0.8),
                          target=(middle[0], middle[1], 0.0), fov_deg=40.0, size=size)


def plan_day(when_utc: datetime) -> date:
    """The plan's day of an instant: the LOCAL calendar day, as the app's sim clock
    reads it (ADR-053: ``tz=None`` = the system zone) — never the UTC date."""
    return when_utc.astimezone().date()


def records_digest(records: dict[str, Record]) -> str:
    """A short digest of (item id, height) over a snapshot: two plan dates that grow
    the plants differently give two digests — a board that rendered one date's
    models for another cannot hide behind equal date strings."""
    rows = sorted((item_id, None if record.height_cm is None else round(float(record.height_cm), 2))
                  for item_id, record in records.items())
    return hashlib.sha256(repr(rows).encode("utf-8")).hexdigest()[:16]


#: The dusk probe's sun elevations, high to low: the day ramp in half degrees down to
#: 0.6°, sunset's crossing to 0.4°, then civil twilight to past its end.
DUSK_ELEVATIONS = (6.0, 3.1, 2.6, 2.1, 1.6, 1.1, 0.6, 0.4, 0.0, -1.0, -2.0, -3.0, -4.0, -5.0,
                   -6.0, -7.0)
#: The set-sun probe (#695): the L5 black-sun window, from just above the horizon to
#: below it, and how far a sky row may dip under the rows beside it.
SKY_DUSK_ELEVATIONS = (1.0, 0.4, 0.0, -1.0, -3.0)
SKY_DUSK_DIP_BOUND = 10.0
#: The sky-band probe (#716, #719): sky-only frames over the empty meadow at one sun
#: azimuth (the 3D review's 300°), looking toward the sun, across it and away from it,
#: pitched to see from below the horizon to 30°; the profile is binned by WORLD
#: elevation (``board_probes.sky_profile``). The clear sky at a high, a golden, a
#: sunset and two setting suns; the cloud decks at the sunset sun and the setting one.
SKY_BAND_AZIMUTH = 300.0
SKY_BAND_DIRECTIONS = (("toward", 0.0), ("across", 90.0), ("away", 180.0))
SKY_BAND_CLEAR_SUNS = (60.0, 15.0, 6.0, 2.0, 0.5)
SKY_BAND_CLOUD_SUNS = (6.0, 0.5)
SKY_BAND_WEATHERS = ("overcast", "rain", "snow")
SKY_BAND_PITCH_DEG, SKY_BAND_FOV_DEG = 10.0, 40.0
#: #716: from here down to the horizon the clear sky may not darken.
SKY_BAND_INVERSION_RANGE = (0.5, 20.0)
#: #719: the haze band's middle against the deck above it.
SKY_BAND_HAZE_DEG, SKY_BAND_DECK_DEG = 3.0, 10.0
#: #716: the low band every board camera sees.
SKY_BAND_LOW = (6.0, 15.0)
#: #895: where a cloud deck's patches are measured (``board_probes.sky_structure``):
#: above the haze band and the deck anchor's 10°, below the frame's top.
SKY_BAND_STRUCTURE = (18.0, 28.0)
#: #798, the meadow phase (``Board.meadow``). Its eye-level view is the walk shot's camera
#: (a viewer's eye height inside the plan, looking across it to the meadow beyond).
#: The meadow judged: at least this far outside the plan (a crown overhangs less), and at
#: most this share of the plan's larger side (a balcony's 3 m margin left 6 % of its view).
MEADOW_MARGIN_CM, MEADOW_MARGIN_SHARE = 300.0, 0.2
#: The moves: this many frames; the default framing turned this much a frame (a slow
#: drone orbit), and a flight this high, this far south of the plan, this far a frame
#: (7.5 m/s at 30 frames a second), looking along the plan's south side.
MEADOW_FRAMES, MEADOW_ORBIT_STEP_DEG = 10, 0.5
MEADOW_FLIGHT_EYE_CM, MEADOW_FLIGHT_SOUTH_CM, MEADOW_FLIGHT_STEP_CM = 250.0, 800.0, 25.0
#: The FAR meadow whose flicker is followed: this far from the camera's foot (cm) — from
#: nearer, this share of the farthest ground the view sees, where a view of a small plan
#: sees no 30 m (the balcony's default framing: 29.5 m) — at most this many ground points,
#: each the mean of a 3 x 3 pixel square. Beyond about 20 m the 1 cm texels are smaller than
#: a 1280 x 720 pixel: the grass is minified, where a texture shimmers if it does.
MEADOW_FAR_CM, MEADOW_FAR_SHARE, MEADOW_TRACK_POINTS = (3000.0, 15000.0), 0.6, 400
#: The repeat probe: straight down onto the empty meadow from this high (cm), 40 degrees.
MEADOW_REPEAT_HEIGHT_CM, MEADOW_REPEAT_FOV_DEG = 6000.0, 40.0
#: The grass's repeat, cm (``core/scene3d/meadow.GRASS_REPEAT_CM``).
MEADOW_REPEAT_CM = 256.0
#: The edge probe's cameras stand on the edge's line this far from the middle of the
#: judged stretch, at eye height — the grazing view under which a sheen shows — and judge
#: a band this wide on each side of the edge, starting this far from it, this long.
EDGE_BACK_CM, EDGE_EYE_CM, EDGE_BAND_CM, EDGE_HALF_WIDTH_CM, EDGE_INSET_CM = (
    1500.0, 165.0, 200.0, 300.0, 20.0)


# ── the run ──────────────────────────────────────────────────────────────────


#: The kinds a plant record has (the Cutaway row may select a plant).
_PLANT_KINDS: frozenset[str] = frozenset({"TREE", "SHRUB", "PERENNIAL", "VEGETABLE", "HERB",
                                          "FLOWER", "GRASS", "GROUND_COVER", "CLIMBER"})


#: The probe pin must show in this many pixels of the frame: the board's magenta gate is
#: 50 (#704), with margin for antialiasing and a partly hidden ball.
PROBE_PIN_MIN_PX = 60.0
#: The pin is sized from the camera, but never more than this many times its share of the
#: dome: a camera that far has no pin that is both honest and 60 px tall.
PROBE_PIN_MAX_SCALE = 4.0


def _pin_projected_px(camera: Any, point: tuple[float, float], height_cm: float) -> float:
    """How tall a pin of ``height_cm`` at ``point`` shows in the frame, in pixels: only
    when the base AND the ball are inside it, so a clipped pin is not a visible one."""
    px, py, front = camera.project([(point[0], point[1], 0.0),
                                    (point[0], point[1], height_cm)])
    if not front.all():
        return 0.0
    width, height = camera.size
    if not (0.0 <= px.min() < width and 0.0 <= px.max() < width
            and 0.0 <= py.min() < height and 0.0 <= py.max() < height):
        return 0.0
    shown = float(py[0] - py[1])
    return shown if math.isfinite(shown) and shown > 0.0 else 0.0


def _pin_height(camera: Any, point: tuple[float, float], default_cm: float) -> float:
    """The pin height that shows at least ``PROBE_PIN_MIN_PX`` at ``point`` (#704).

    The product's pin is a share of the sun-path dome (``probe_pin_mesh``), which is
    right in the view but too short for the board's distant noon camera: 52 cm at 27 m
    read 38 px. A taller pin keeps the marker findable without moving the measurement
    off the ground; the share is the floor, never the ceiling.
    """
    shown = _pin_projected_px(camera, point, default_cm)
    if shown <= 0.0:
        return default_cm
    scale = min(max(PROBE_PIN_MIN_PX / shown, 1.0), PROBE_PIN_MAX_SCALE)
    return default_cm * scale


def _open_ground(world: Any, shot: Any, records: dict[str, Record], cast_segment: Any,
                 size: tuple[int, int], radius_cm: float) -> tuple[tuple[float, float], float]:
    """A lawn point near the shot's target that the camera sees, and the pin's height.

    The point is the nearest one no item covers whose pin is in the clear from the
    ground through its ball, so a partly hidden pin cannot pass the gate by being close
    to the target. The height comes from ``_pin_height``: a distant camera gets a taller
    pin rather than a marker too small to find (#704).
    """
    from open_garden_planner.core.scene3d.frame import pose_ring
    from open_garden_planner.core.scene3d.sun_path import pin_height_cm
    from open_garden_planner.core.shade_aggregation import points_in_polygons

    tx, ty = float(shot.target[0]), float(shot.target[1])
    camera = probes.Pinhole(shot.eye, shot.target, shot.fov_deg, size)
    default_cm = pin_height_cm(radius_cm)
    tries = sorted(((tx + dx, ty + dy) for dx in range(-600, 601, 50)
                    for dy in range(-600, 601, 50)),
                   key=lambda p: (p[0] - tx) ** 2 + (p[1] - ty) ** 2)
    points = np.asarray(tries, dtype=np.float64)
    covered = np.zeros(len(points), dtype=bool)
    for record in records.values():   # one ring at a time: even-odd must not cancel overlaps
        for outer, _holes in record.regions:
            covered |= points_in_polygons([pose_ring(record.transform, outer)], points)
    fallback: tuple[float, tuple[float, float], float] | None = None
    for index, point in enumerate(tries):
        if covered[index] or cast_segment(world.pick, shot.eye, (point[0], point[1], 0.0)):
            continue                       # the base is under something: not a probe point
        height = _pin_height(camera, point, default_cm)
        if cast_segment(world.pick, shot.eye, (point[0], point[1], height)):
            continue                      # the ball is under a canopy: not a probe point
        shown = _pin_projected_px(camera, point, height)
        if shown >= PROBE_PIN_MIN_PX:
            return point, height
        if fallback is None or shown > fallback[0]:
            fallback = (shown, point, height)
    if fallback is not None:
        return fallback[1], fallback[2]
    return (tx, ty), default_cm


def _pin_pixels(rgb: np.ndarray) -> int:
    """Pixels in the probe pin's magenta (it reads about (247, 58, 207) on screen)."""
    red, green, blue = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    return int(((red > 170) & (blue > 140) & (green < 120)).sum())


class Board:
    """One run: the plan, the engine, the output directory."""

    def __init__(self, args: argparse.Namespace, out: Path, log: Any, metrics: dict[str, Any]) -> None:
        self.args, self.out, self.log, self.metrics = args, out, log, metrics
        self.size = tuple(int(v) for v in str(args.size).lower().split("x"))
        self.software = bool(args.software)
        self.qt_counts: dict[str, int] = {}
        self.qt_errors: list[str] = []
        self.qt_warnings: list[str] = []
        self._records: dict[date, dict[str, Record]] = {}
        #: The day each snapshot was taken for, by the identity of the records it made:
        #: a row's ``build_date`` is read back from the records actually rendered.
        self._snapshot_day: dict[int, date] = {}
        self.scene: Any = None
        self.location: dict[str, Any] | None = None

    def write(self) -> None:
        self.metrics["qt_messages"] = {"counts": dict(self.qt_counts), "errors": self.qt_errors[:30],
                                       "warnings": self.qt_warnings[:30]}
        if not self.args.list:       # --list renders nothing and leaves nothing behind
            (self.out / "metrics.json").write_text(
                json.dumps(self.metrics, indent=2, default=str), encoding="utf-8")

    # ── the plan ─────────────────────────────────────────────────────────────

    def load(self) -> None:
        from open_garden_planner.core import ProjectManager
        from open_garden_planner.ui.canvas.canvas_scene import CanvasScene

        started = time.perf_counter()
        self.scene = CanvasScene()
        manager = ProjectManager()
        manager.load(self.scene, self.args.plan)
        location = manager.location if isinstance(manager.location, dict) else None
        if location is not None and (location.get("latitude") is None
                                     or location.get("longitude") is None):
            location = None
        self.location = location
        self.width, self.depth = float(self.scene.width_cm), float(self.scene.height_cm)
        self.metrics.update({
            "plan": log_text(self.args.plan.name), "plan_size_cm": [self.width, self.depth],
            "location": ({"latitude": float(location["latitude"]),
                          "longitude": float(location["longitude"])} if location else None),
            "load_plan_ms": round((time.perf_counter() - started) * 1000.0, 1)})
        self.log("plan_loaded", plan=log_text(self.args.plan.name), items=len(self.scene.items()),
                 ms=self.metrics["load_plan_ms"], location=bool(location))

    def sun_at(self, when_utc: datetime) -> SunState:
        """The plan's own sun at an instant — ``core/solar``; without a location the
        app's documented fallback (the same sun for every shot: said in ``metrics``)."""
        if self.location is None:
            return NO_LOCATION_SUN
        return SunState.at_place(  # the sun and its moon (#806), as the 3D view asks
            float(self.location["latitude"]), float(self.location["longitude"]), when_utc)

    def records_for(self, at: date) -> dict[str, Record]:
        """The plan as it stands on ``at`` — snapshotted once per date."""
        if at not in self._records:
            from open_garden_planner.ui.view3d.snapshot import snapshot_records

            started = time.perf_counter()
            skipped: list[Any] = []
            self._records[at] = snapshot_records(
                self.scene, at, skipped=skipped,
                latitude_deg=float((self.location or {}).get("latitude", 52.0)))
            self._snapshot_day[id(self._records[at])] = at
            self.metrics.setdefault("builds", {})[at.isoformat()] = {
                "records": len(self._records[at]), "skipped": len(skipped),
                "snapshot_ms": round((time.perf_counter() - started) * 1000.0, 1),
                "digest": records_digest(self._records[at])}
            self.log("records", date=at.isoformat(), records=len(self._records[at]),
                     skipped=len(skipped))
        return self._records[at]

    def snapshot_day(self, records: dict[str, Record]) -> date:
        """The plan date the given records were snapshotted for."""
        return self._snapshot_day[id(records)]

    def forge_options(self, records: dict[str, Record]) -> dict[str, Any]:
        """What ``render_records`` needs to forge the plants of ``records`` the way the
        product does (``offscreen.forge_scene_plants``): their plan date, the plan's
        latitude and frost dates. ONE set for every board frame - the ``--analysis``
        frames rendered without it and showed the placeholder plants (#808)."""
        return {"plant_date": self._snapshot_day.get(id(records)),
                "latitude_deg": float((self.location or {}).get("latitude", 52.0)),
                "frost_dates": (self.location or {}).get("frost_dates")}

    # ── one frame ────────────────────────────────────────────────────────────

    def with_sky_model(self, look: LookSpec) -> LookSpec:
        """``look`` with its sky drawn by ``--sky`` (L7): ``painted`` (the default) or
        ``atmosphere`` — every frame, probe and look of the run goes through here."""
        from dataclasses import replace

        model = str(self.args.sky)
        if model == look.sky.model:
            return look
        return replace(look, sky=replace(look.sky, model=model))

    def with_meadow(self, look: LookSpec) -> LookSpec:
        """``look`` with the meadow's overrides of the run (#798): ``--open-ground`` (the
        owner's switch: does the plan's open ground take the grass) and
        ``--meadow-surface`` (the preset's surface level). Without them: ``look``."""
        ground, surface = str(self.args.open_ground), self.args.meadow_surface
        if ground != "look":
            look = replace(look, open_ground_grass=ground == "grass")
        if surface is not None:
            look = replace(look, preset=replace(look.preset, meadow_surface=int(surface)))
        return look

    def with_ao_bias(self, look: LookSpec) -> LookSpec:
        """``look`` with ``--ao-bias`` (#1012): the AO flat-surface bias (cm) every frame
        renders with. Without the flag: ``look`` unchanged."""
        bias = self.args.ao_bias
        if bias is None:
            return look
        return replace(look, atmosphere=replace(look.atmosphere, ao_bias_cm=float(bias)))

    def frame(self, name: str, records: dict[str, Record], *, shot: Any, sun: SunState | None,
              look: LookSpec, ground: GroundSpec | None, registry: Any = None,
              sky: bool = True, size: tuple[int, int] | None = None,
              baked: bool = False, ambient: Any = None,
              lamps: Any = (), fitted: bool = False, flat_ground: bool = False,
              show_meadow: bool = True) -> tuple[np.ndarray, Any, dict[str, Any]]:
        """Render one frame in a host of its own, save it, account for its Qt messages.
        ``baked``: the plan's flat surfaces are painted onto its ground (L1.5 —
        every board shot; the probes' oracles want it bare, #586). ``fitted``: the shadow
        map fitted to the casters, as a picture's (#734; ``--photo-shadows`` for every frame)."""
        from open_garden_planner.ui.view3d.ground_bake import GroundBaker
        from open_garden_planner.ui.view3d.quick3d.offscreen import RenderError, render_records

        look = self.with_ao_bias(self.with_meadow(self.with_sky_model(look)))
        if flat_ground:
            look = replace(look, open_ground_grass=False,
                           preset=replace(look.preset, meadow_surface=MEADOW_FLAT))
        try:
            frame = render_records(
                records, shot=shot, sun=sun, ground=ground, size=size or self.size,
                ground_baker=GroundBaker(budget_s=None) if baked else None,
                registry=registry, look=look, qml_dir=self.args.qml_dir, log=self.log,
                graphics_info=True, sky_light=sky and not self.software,
                prefer_software=self.software, **self.forge_options(records),
                ambient=ambient, lamps=lamps,
                fitted_shadows=fitted or bool(self.args.photo_shadows),
                show_meadow=show_meadow)
        except RenderError as error:
            self._count(dict(error.qt))
            self.write()             # what Qt said is in metrics.json before the run ends
            raise
        self._count(dict(frame.qt))
        path = self.out / f"{name}.png"
        if not frame.image.save(str(path)):
            raise RuntimeError(f"could not write {path.name}")
        rgb = frame.rgba()[..., :3].astype(np.float64)
        info = {"file": path.name, "px": [frame.image.width(), frame.image.height()],
                "dpr": frame.device_pixel_ratio, "open_ms": round(frame.open_ms, 1),
                "breakdown_ms": {key: round(value, 1) for key, value in frame.breakdown_ms.items()},
                "items": frame.items, "parts": frame.parts, "forged_plants": frame.forged_plants,
                "build_failures": sorted(frame.build_failures), "sky_builds": frame.sky_builds,
                "qt": dict(frame.qt.get("counts", {}))}
        self.metrics.setdefault("graphics", {"api": frame.graphics_api, "adapter": frame.adapter})
        return rgb, frame, info

    def _count(self, report: dict[str, Any]) -> None:
        for name, count in dict(report.get("counts", {})).items():
            self.qt_counts[name] = self.qt_counts.get(name, 0) + int(count)
        self.qt_errors += [str(line) for line in report.get("errors", [])]
        self.qt_warnings += [str(line) for line in report.get("warnings", [])]

    def plan_ground(self) -> GroundSpec:
        """The plan rectangle. A shot paints the plan's flat surfaces onto it —
        ``frame(..., baked=True)``, the ground bake of L1.5 (#586); a probe whose oracle
        compares against the records' own footprints leaves it bare."""
        return GroundSpec(self.width, self.depth)

    # ── the shots ────────────────────────────────────────────────────────────

    def _shoot_one(
        self,
        rows: list[dict[str, Any]],
        shot: BoardShot,
        records: dict[str, Record],
        preset: str,
        *,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """Render one shot from an already-snapshotted ``records`` into ``rows``."""
        from open_garden_planner.core.scene3d.builders import production_registry
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        sun = self.sun_at(shot.when_utc)
        look = look_for(sun, preset)
        rgb, _frame, info = self.frame(
            f"{shot.name}_{preset}", records, sun=sun, look=look, ground=self.plan_ground(),
            registry=production_registry(),
            shot=PerspectiveShot(shot.eye, shot.target, shot.fov_deg), baked=True)
        row = {"shot": shot.name, "preset": preset, "sun_elev": round(sun.elevation_deg, 2),
               "sun_az": round(sun.azimuth_deg, 2),
               "sun_date": plan_day(shot.when_utc).isoformat(),
               "build_date": self.snapshot_day(records).isoformat(), "night": look.night,
               "exposure": round(look.mood.exposure, 3), "sun_color": look.mood.sun_color,
               **info, **probes.frame_stats(rgb)}
        if extra:
            row.update(extra)
        rows.append(row)
        self.log("shot", name=shot.name, preset=preset, ms=row["open_ms"],
                 luma=row["mean_luma"], dark_px=row["isolated_dark_px"],
                 clipped_pct=row["clipped_pct"], failures=len(row["build_failures"]))
        self.write()

    def shoot(
        self, shots: list[BoardShot], presets: list[str], *, metrics_key: str = "shots"
    ) -> None:
        rows: list[dict[str, Any]] = []
        self.metrics[metrics_key] = rows
        for preset in presets:
            for shot in shots:
                at = plan_day(shot.when_utc)         # the plan's LOCAL day (ADR-053)
                self._shoot_one(rows, shot, self.records_for(at), preset)

    def recipe(self, presets: list[str]) -> None:
        """One close-up of a tree carrying a custom recipe (#1215 item 5).

        The feature's visual claim is a *contrast*: the same species with a recipe
        override must read differently. The shot gives the board a plant whose
        ``plant_instance.traits3d_override`` names a different palette, from a
        camera close enough to judge the canopy. The tree's metadata is restored
        afterwards, so no later phase inherits the recipe.
        """
        from open_garden_planner.core.object_types import ObjectType

        tree = next(
            (
                item for item in self.scene.items()
                if getattr(item, "object_type", None) is ObjectType.TREE
                and isinstance(getattr(item, "metadata", None), dict)
                and isinstance(item.metadata.get("plant_species"), dict)
            ),
            None,
        )
        if tree is None:
            self.log("recipe", skipped="no species tree in the plan")
            return
        recipe = {"palette": "redleaf"}
        instance = tree.metadata.get("plant_instance")
        made_instance = not isinstance(instance, dict)
        if made_instance:
            instance = {}
            tree.metadata["plant_instance"] = instance
        prior = instance.get("traits3d_override", _MISSING)
        instance["traits3d_override"] = dict(recipe)
        records: dict[str, Record] | None = None
        try:
            from open_garden_planner.ui.view3d.snapshot import snapshot_records

            centre = tree.sceneBoundingRect().center()
            height = float(
                tree.metadata["plant_species"].get("max_height_cm") or 400.0
            )
            eye = (centre.x() + 180.0, centre.y() - 260.0, max(180.0, height + 120.0))
            target = (centre.x(), centre.y(), height * 0.45)
            shot = BoardShot(
                "recipe", datetime(2026, 6, 21, 17, 30, tzinfo=UTC), eye, target, 38.0
            )
            # A FRESH snapshot: ``records_for`` is date-keyed and a real board run
            # already cached June 21 (so the recipe would be missed), while using
            # that cache here would poison every later June 21 phase.
            at = plan_day(shot.when_utc)
            records = snapshot_records(
                self.scene, at,
                latitude_deg=float((self.location or {}).get("latitude", 52.0)),
            )
            self._snapshot_day[id(records)] = at
            rows: list[dict[str, Any]] = []
            self.metrics["recipe_shots"] = rows
            for preset in presets:
                self._shoot_one(rows, shot, records, preset, extra={"recipe": "redleaf"})
        finally:
            if records is not None:
                # ``id()`` is reused: a stale entry could name another dict's day.
                self._snapshot_day.pop(id(records), None)
            if prior is _MISSING:
                instance.pop("traits3d_override", None)
            else:
                instance["traits3d_override"] = prior
            if made_instance and not instance:
                tree.metadata.pop("plant_instance", None)

    def living(self, presets: list[str]) -> None:
        """The living garden (L5, #389, ADR-070): ``living_shots`` — the weather, the
        morning dew, the garden's life and its lights — each through ``living_look`` and
        the plan's own emitters (``particles.ambient_emitters`` from the records and
        their phenology on the shot's date). Still frames: the wind's clock at rest, so
        every particle stands where its seed puts it."""
        from open_garden_planner.core.phenology import evaluate_phenology_for_records
        from open_garden_planner.core.scene3d import living_buffers
        from open_garden_planner.core.scene3d.builders import production_registry
        from open_garden_planner.core.scene3d.particles import (
            PRECIP_COUNT,
            ambient_particle_count,
        )
        from open_garden_planner.core.scene3d.weather import living_look, mood_of
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        registry = production_registry()
        latitude = float(self.location["latitude"]) if self.location else 52.0
        rows: list[dict[str, Any]] = []
        self.metrics["living"] = rows
        for preset in presets:
            for shot, weather in living_shots(self.width, self.depth):
                at = plan_day(shot.when_utc)
                records = self.records_for(at)
                if shot.name == "lights_night":
                    records = {**records, **lamp_records(self.width, self.depth)}
                    self._snapshot_day[id(records)] = at
                sun = self.sun_at(shot.when_utc)
                look = living_look(sun, preset, weather)
                seasons = evaluate_phenology_for_records(tuple(records.values()), at,
                                                         latitude_deg=latitude)
                living = living_buffers(records, seasons, at, latitude, shot.target)
                rgb, _frame, info = self.frame(
                    f"living_{shot.name}_{preset}", records, sun=sun, look=look,
                    ground=self.plan_ground(), registry=registry, baked=True,
                    shot=PerspectiveShot(shot.eye, shot.target, shot.fov_deg),
                    ambient=living.buffers, lamps=list(living.lights))
                atmosphere = look.atmosphere
                counts = {kind: sum(e.count for e in living.emitters if e.kind == kind)
                          for kind in ("leaf", "butterfly", "firefly")}
                row = {"shot": shot.name, "preset": preset, "weather": weather,
                       "mood": mood_of(look, sun), "sun_elev": round(sun.elevation_deg, 2),
                       "sun_az": round(sun.azimuth_deg, 2), "date": at.isoformat(),
                       "build_date": self.snapshot_day(records).isoformat(),
                       "precip_particles": (round(PRECIP_COUNT * atmosphere.precip_density)
                                            if atmosphere.precipitation != "none" else 0),
                       "ambient_particles": ambient_particle_count(living.emitters),
                       "ambient_by_kind": counts, "lamps": len(living.sources), "lamp_lights": len(living.lamps),
                       "life": {"leaves": round(atmosphere.leaves, 3),
                                "butterflies": round(atmosphere.butterflies, 3),
                                "fireflies": round(atmosphere.fireflies, 3),
                                "lamps": round(atmosphere.lamps, 3)},
                       "dew": round(atmosphere.dew, 3), "cloud": atmosphere.cloud,
                       **info, **probes.frame_stats(rgb)}
                if atmosphere.built_snow > 0.0:
                    # #687: the same frame with bare tops - the pixels the snow whitens
                    bare, _frame, _info = self.frame(
                        f"living_{shot.name}_{preset}_bare_tops", records, sun=sun,
                        look=replace(look, atmosphere=replace(atmosphere, built_snow=0.0)),
                        ground=self.plan_ground(), registry=registry, baked=True,
                        shot=PerspectiveShot(shot.eye, shot.target, shot.fov_deg),
                        ambient=living.buffers, lamps=list(living.lights))
                    whiter = probes.luma(rgb) - probes.luma(bare) > 15.0
                    row["snow_tops"] = {
                        "share": round(float(whiter.mean()), 4),
                        "luma": round(float(probes.luma(rgb)[whiter].mean()), 2) if whiter.any() else None,
                        "bare_luma": round(float(probes.luma(bare)[whiter].mean()), 2) if whiter.any() else None}
                rows.append(row)
                self.log("living", name=shot.name, preset=preset, weather=weather,
                         mood=row["mood"], luma=row["mean_luma"], ambient=row["ambient_particles"])
                self.write()

    def living_occlusion(self, presets: list[str]) -> None:
        """How each weather's ambient occlusion treats open ground and a caster's foot
        (#687), per preset. On the overcast shot's camera (snow: the snow shot's), the
        weather's look without its rain or snow (``weather_look``), each frame with and
        without occlusion and the empty plan beside it (``probes.occlusion_rim``):

        - ``rim``: how much lighter the meadow is straight above a silhouette than far
          from every object — open ground that occludes ITSELF except beside a nearer
          object (the survey's light rim round the beds); ``far_darkening`` that
          self-occlusion itself;
        - ``open``: the plan's open ground, its luma with and without occlusion; for snow
          also against the Low preset (no occlusion), ``snow_minus_low``;
        - ``contact``: the box caster's foot against the open ground beyond it, per side,
          at a ``OCCLUSION_ELEVATION`` sun (``probes.caster_contact``; S is lit, E lies in
          its shadow)."""
        from open_garden_planner.core.scene3d.builders import production_registry
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        registry = production_registry()
        shots = {shot.name: shot for shot, _weather in living_shots(self.width, self.depth)}
        plan = [(0.0, 0.0), (self.width, 0.0), (self.width, self.depth), (0.0, self.depth)]
        out: dict[str, Any] = {}
        self.metrics["living_occlusion"] = out
        low_snow: np.ndarray | None = None
        for preset in presets:
            rows: dict[str, Any] = {}
            for weather in OCCLUSION_WEATHERS:
                shot = shots["snow" if weather == "snow" else "overcast"]
                records = self.records_for(plan_day(shot.when_utc))
                sun = self.sun_at(shot.when_utc)
                look = weather_look(sun, preset, weather)
                plain = replace(look, preset=replace(look.preset, ambient_occlusion=False))
                view = PerspectiveShot(shot.eye, shot.target, shot.fov_deg)
                camera = probes.Pinhole(shot.eye, shot.target, shot.fov_deg, self.size)
                name = f"occlusion_{weather}_{preset}"
                frames, files = {}, {}
                for label, chosen, items in (("ao", look, records), ("no_ao", plain, records),
                                             ("empty", plain, {})):
                    frames[label], _frame, info = self.frame(
                        name if label == "ao" else f"{name}_{label}", items, sun=sun, look=chosen,
                        ground=self.plan_ground(), registry=registry, shot=view, baked=True)
                    files[label] = info["file"]
                ground = probes.ground_polygon_mask(camera, plan)
                rim = probes.occlusion_rim(frames["ao"], frames["no_ao"], frames["empty"], ~ground,
                                           horizon_row=camera.horizon_row())
                open_ground = probes.open_ground_luma(frames["ao"], frames["no_ao"], frames["empty"],
                                                      ground)
                mask = open_ground.pop("mask")
                row: dict[str, Any] = {"rim": rim["rim"], "far_darkening": rim["far_darkening"],
                                       "rim_profile": rim["profile"], "open": open_ground,
                                       "file": files["ao"]}
                if weather == "snow" and open_ground["luma"] is not None:
                    if low_snow is None:
                        low_look = weather_look(sun, "low", "snow")
                        low_snow, _frame, _info = self.frame(
                            "occlusion_snow_low_reference", records, sun=sun, look=low_look,
                            ground=self.plan_ground(), registry=registry, shot=view, baked=True)
                    low_luma = round(float(np.median(probes.luma(low_snow)[mask])), 2)
                    row["snow_low_luma"] = low_luma
                    # #1012: the absolute gap follows the snow's albedo, so the gate
                    # is the fraction against the Low preset; the number stays here.
                    row["snow_minus_low"] = round(open_ground["luma"] - low_luma, 2)
                caster_sun = SunState(OCCLUSION_ELEVATION, IOU_AZIMUTH)
                caster_view = iou_camera(OCCLUSION_ELEVATION, self.size)
                contact_rgb, _frame, _info = self.frame(
                    f"occlusion_contact_{weather}_{preset}", {"caster": caster_record()},
                    sun=caster_sun, look=weather_look(caster_sun, preset, weather), ground=IOU_GROUND,
                    shot=PerspectiveShot(caster_view.eye, caster_view.target, caster_view.fov_deg))
                contact = probes.caster_contact(contact_rgb, caster_view, IOU_CENTRE, CASTER_SIDE / 2.0)
                row["contact"] = {side: contact[side] for side in ("S", "E")}
                rows[weather] = row
                self.log("occlusion", preset=preset, weather=weather, rim=row["rim"],
                         far=row["far_darkening"], open_darkening=open_ground["darkening"],
                         snow_minus_low=row.get("snow_minus_low"),
                         contact_s=row["contact"]["S"]["contact"], contact_e=row["contact"]["E"]["contact"])
                self.write()
            out[preset] = rows

    def analysis(self, shots: list[BoardShot], presets: list[str]) -> None:
        """Analyze in 3D (L2, #386): each shot again with the 2D sun analysis on the
        ground, with the sun path and compass, and in Cutaway — every overlay built by
        the product's own functions from the plan's own 2D analysis (the shadow
        overlay's caster walk and union, the heatmap's day run and its ramp), so the
        board shows what the app shows. Each row records what was drawn."""
        from open_garden_planner.core.heatmap_render import build_sun_lut
        from open_garden_planner.core.scene3d import Mesh
        from open_garden_planner.core.scene3d.builders import production_registry
        from open_garden_planner.core.scene3d.drape import shadow_drape, sun_hours_drape
        from open_garden_planner.core.scene3d.pick_oracle import cast_segment
        from open_garden_planner.core.scene3d.sun_path import (
            ARC_KINDS,
            SunPoint,
            compass_mesh,
            day_arc,
            dome_radius,
            hour_marks,
            key_days,
            probe_pin_mesh,
            sun_path_mesh,
        )
        from open_garden_planner.core.scene3d.xray import occluders, xray_scene
        from open_garden_planner.core.shade_aggregation import (
            GRID_CELL_CM,
            SAMPLE_STEP_MINUTES,
            HeatmapGrid,
            compute_sun_exposure,
            daylight_samples,
        )
        from open_garden_planner.core.shadow_geometry import compute_scene_shadows
        from open_garden_planner.ui.canvas.sun_heatmap import rasterize_polygons_qimage
        from open_garden_planner.ui.canvas.sun_shadow_controller import (
            collect_identified_casters,
            collect_shadow_casters,
        )
        from open_garden_planner.ui.view3d.compass_glyphs import cardinal_glyphs
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        registry = production_registry()
        rows: list[dict[str, Any]] = []
        self.metrics["analysis"] = rows
        center, radius = (self.width / 2.0, self.depth / 2.0), dome_radius(self.width, self.depth)
        compass = compass_mesh(center, radius, cardinal_glyphs())
        lut = build_sun_lut()
        for preset in presets:
            for shot in shots:
                at = plan_day(shot.when_utc)
                records = self.records_for(at)
                sun = self.sun_at(shot.when_utc)
                look = look_for(sun, preset)
                view = PerspectiveShot(shot.eye, shot.target, shot.fov_deg)
                polygons = compute_scene_shadows(collect_shadow_casters(self.scene, at),
                                                 sun.elevation_deg, sun.azimuth_deg)
                if not sun.is_up:  # the canvas shades the whole garden at night
                    polygons = [[(0.0, 0.0), (self.width, 0.0), (self.width, self.depth),
                                 (0.0, self.depth)]]
                variants: list[tuple[str, dict[str, Any]]] = [
                    ("shadows", {"overlays": {"shade": shadow_drape(polygons, self.width, self.depth)}})]
                world = xray_scene(records, lambda r: registry.builder_for(r.kind)(r))
                if self.location is not None:
                    lat, lon = float(self.location["latitude"]), float(self.location["longitude"])
                    grid = HeatmapGrid.for_rect(0.0, 0.0, self.width, self.depth, GRID_CELL_CM)
                    result = compute_sun_exposure(collect_identified_casters(self.scene, at), (), lat,
                                                  lon, at, grid, rasterize_polygons_qimage)
                    daylight = float(len(daylight_samples(lat, lon, at)) * SAMPLE_STEP_MINUTES)
                    drape = sun_hours_drape(result.minutes, grid, daylight, lut)
                    pin, pin_height = _open_ground(world, shot, records, cast_segment,
                                                   self.size, radius)
                    variants.append(("sunhours", {
                        "overlays": {"drape": drape,
                                     "lines": probe_pin_mesh(pin, radius, height_cm=pin_height)},
                        "pin": pin, "pin_height_cm": pin_height}))
                    days = key_days(at)
                    arcs = [day_arc(lat, lon, days[kind], None, kind) for kind in ARC_KINDS]
                    path = sun_path_mesh(arcs, center, radius, hour_marks=hour_marks(arcs[0], None),
                                         sun=SunPoint(shot.when_utc, sun.elevation_deg, sun.azimuth_deg))
                    variants.append(("sunpath", {"overlays": {"lines": Mesh.merge([compass, path])}}))
                # Cutaway selects what the view of it passes through most: a row that
                # fades nothing proves nothing (3D review of #386)
                candidates = sorted(record.item_id for record in records.values()
                                    if "BED" in record.kind or record.kind in _PLANT_KINDS)
                looked = [(len(occluders(world, shot.eye, {item_id})), item_id)
                          for item_id in candidates]
                if looked:
                    count, chosen_id = max(looked)
                    if not count:
                        raise RuntimeError(f"{shot.name}: Cutaway would fade nothing for any "
                                           f"of {len(candidates)} beds and plants")
                    faded = occluders(world, shot.eye, {chosen_id})
                    variants.append(("cutaway", {"roofs_hidden": True, "faded": faded,
                                                 "selected": (chosen_id,)}))
                for variant, options in variants:
                    rgb, _frame, info = self.analysis_frame(
                        f"{shot.name}_{preset}_{variant}", records, view, sun, look, registry, options)
                    row = {"shot": shot.name, "preset": preset, "variant": variant,
                           "sun_elev": round(sun.elevation_deg, 2), "sun_az": round(sun.azimuth_deg, 2),
                           "sun_date": at.isoformat(), **info, **probes.frame_stats(rgb)}
                    if variant == "cutaway":
                        row["faded"] = sorted(options["faded"])
                        row["selected"] = list(options["selected"])
                        # the screen doors' stipple is not sharpening: leave the gate's
                        # signal out of these rows (3D review round 2 of #386)
                        row["isolated_dark_px"] = None
                    if variant == "sunhours":
                        row["pin"] = [round(v, 1) for v in options["pin"]]
                        row["pin_height_cm"] = round(options["pin_height_cm"], 1)
                        row["pin_px"] = _pin_pixels(rgb)
                        if row["pin_px"] < 50:
                            raise RuntimeError(f"{shot.name}: the probe pin shows in "
                                               f"{row['pin_px']} pixels only")
                    rows.append(row)
                    self.log("analysis", name=shot.name, preset=preset, variant=variant,
                             ms=row["open_ms"], luma=row["mean_luma"])
                    self.write()

    def analysis_frame(self, name: str, records: dict[str, Record], shot: Any, sun: SunState,
                       look: LookSpec, registry: Any, options: dict[str, Any]
                       ) -> tuple[np.ndarray, Any, dict[str, Any]]:
        """``frame`` with the analysis options of ``render_records`` (overlays, roofs,
        fades, the selection ring)."""
        from open_garden_planner.ui.view3d.ground_bake import GroundBaker
        from open_garden_planner.ui.view3d.quick3d.offscreen import RenderError, render_records

        look = self.with_sky_model(look)
        try:
            frame = render_records(
                records, shot=shot, sun=sun, ground=self.plan_ground(), size=self.size,
                ground_baker=GroundBaker(budget_s=None),
                registry=registry, look=look, qml_dir=self.args.qml_dir, log=self.log,
                graphics_info=True, sky_light=not self.software, prefer_software=self.software,
                **self.forge_options(records), overlays=options.get("overlays"), roofs_hidden=bool(options.get("roofs_hidden")),
                faded=options.get("faded", ()), selected=options.get("selected", ()))
        except RenderError as error:
            self._count(dict(error.qt))
            self.write()
            raise
        self._count(dict(frame.qt))
        path = self.out / f"{name}.png"
        if not frame.image.save(str(path)):
            raise RuntimeError(f"could not write {path.name}")
        rgb = frame.rgba()[..., :3].astype(np.float64)
        return rgb, frame, {"file": path.name, "open_ms": round(frame.open_ms, 1),
                            "items": frame.items, "parts": frame.parts,
                            "forged_plants": frame.forged_plants,
                            "qt": dict(frame.qt.get("counts", {}))}

    def mood_strip(self, shots: list[BoardShot], presets: list[str], weather: str = "clear") -> None:
        """ONE camera and ONE date through the day's moods (gate G3): the hero camera,
        the plan as it stands on the day of the ``noon`` shot, lit by the suns of the
        noon, golden-hour, sunset and night shots. Night against noon on the same
        shot and plan — and nothing but the light differs between the frames.
        ``weather`` (L5, ``--living``): under that weather's look (``weather_look``) —
        where ADR-070's cloudy evening is measured (sunset against noon)."""
        from open_garden_planner.core.scene3d.builders import production_registry
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        by_name = {shot.name: shot for shot in shots}
        camera = by_name["golden_hour"]
        at = plan_day(by_name["noon"].when_utc)
        records, registry = self.records_for(at), production_registry()
        tag = "" if weather == "clear" else f"_{weather}"
        out: dict[str, Any] = {}
        self.metrics[f"moods{tag}"] = out
        for preset in presets:
            rows: dict[str, Any] = {}
            for mood in HORIZON_SHOTS:
                when = by_name[mood].when_utc.replace(year=at.year, month=at.month, day=at.day)
                sun = self.sun_at(when)
                look = weather_look(sun, preset, weather)
                rgb, _frame, info = self.frame(
                    f"mood{tag}_{mood}_{preset}", records, sun=sun, look=look, ground=self.plan_ground(),
                    registry=registry, shot=PerspectiveShot(camera.eye, camera.target, camera.fov_deg),
                    baked=True)
                view = probes.Pinhole(camera.eye, camera.target, camera.fov_deg, self.size)
                rows[mood] = {"sun_elev": round(sun.elevation_deg, 2), "night": look.night,
                              "file": info["file"], **probes.frame_stats(rgb),
                              "ground_luminance": probes.ground_luminance(rgb, view)}
            noon, night = rows["noon"], rows["night"]
            rows["night_over_noon"] = {
                "luminance": round(night["mean_luminance"] / noon["mean_luminance"], 4),
                "luma": round(night["mean_luma"] / noon["mean_luma"], 4)}
            rows["sunset_over_noon"] = {
                "luminance": round(rows["sunset"]["mean_luminance"] / noon["mean_luminance"], 4),
                "luma": round(rows["sunset"]["mean_luma"] / noon["mean_luma"], 4)}
            out[preset] = rows
            self.log("moods", weather=weather, preset=preset, **rows["night_over_noon"],
                     sunset_over_noon=rows["sunset_over_noon"]["luminance"])
            self.write()

    # ── truth probes ─────────────────────────────────────────────────────────

    def shadow_iou(self, presets: list[str]) -> None:
        """Gate G2: perspective, the preset's own cascades, map, filter and bias."""
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        records = {"caster": caster_record()}
        footprint = caster_footprint()
        by_preset: dict[str, Any] = {}
        self.metrics["shadow_iou"] = by_preset
        for preset in presets:
            results: dict[str, Any] = {}
            for elevation in IOU_ELEVATIONS:
                sun = SunState(elevation, IOU_AZIMUTH)
                camera = iou_camera(elevation, self.size)
                name = f"iou_{int(elevation)}_{preset}"
                rgb, _frame, info = self.frame(
                    name, records, sun=sun, look=look_for(sun, preset), ground=IOU_GROUND,
                    flat_ground=True,
                    shot=PerspectiveShot(camera.eye, camera.target, camera.fov_deg))
                reach = CASTER_HEIGHT / math.tan(math.radians(elevation))
                east, north = IOU_CENTRE
                result = probes.shadow_iou(
                    rgb, camera, footprint, CASTER_HEIGHT,
                    compute_scene_shadows([(footprint, CASTER_HEIGHT)], elevation, IOU_AZIMUTH),
                    region=(east - 200.0, north - 200.0, east + reach + 200.0, north + reach + 200.0),
                    lit_reference=(east - 190.0, north - 190.0, east - 90.0, north - 90.0))
                result.update(file=info["file"], cascades=look_for(sun, preset).shadow.cascades)
                results[f"{int(elevation)}deg"] = result
                self.log("iou", preset=preset, elevation=elevation, iou=result["iou"])
            by_preset[preset] = {"azimuth_deg": IOU_AZIMUTH, "view": "perspective",
                                 "caster_cm": [CASTER_SIDE, CASTER_SIDE, CASTER_HEIGHT],
                                 "results": results}
            self.write()

    def orientation(self, at: date) -> None:
        """North is up and nothing is mirrored: a top-down frame of the plan against the
        records' own footprints, projected with OUR arithmetic."""
        from open_garden_planner.core.scene3d.builders import SURFACE_KINDS, production_registry
        from open_garden_planner.ui.view3d.quick3d.shots import TopDownShot, top_down_pixel

        records = self.records_for(at)
        width, height = self.size
        shot = TopDownShot(center=(self.width / 2.0, self.depth / 2.0),
                           px_per_cm=min(width / self.width, height / self.depth) * 0.9)
        high = SunState(80.0, 180.0)
        look = look_for(high, "high")
        # the plan's flat records without their L4 relief (stones, blades, water stand on
        # the ground the probe compares; 3D review of #388)
        flat = production_registry()
        flat.register_many(SURFACE_KINDS, lambda _record: (), replace=True)
        plan, _frame, info = self.frame("orient_plan_topdown", records, shot=shot, sun=high, look=look,
                                        ground=self.plan_ground(), registry=flat,
                                        sky=False)
        bare, _frame, _info = self.frame("orient_bare_topdown", {}, shot=shot, sun=high, look=look,
                                         ground=self.plan_ground(), sky=False)
        seen = np.abs(plan - bare).max(axis=2) > 12.0
        rows, cols = seen.shape
        ratio = cols / width
        xs, ys = np.meshgrid(np.arange(cols) + 0.5, np.arange(rows) + 0.5)
        predicted = np.zeros(seen.shape, dtype=bool)
        solids = 0
        for record in records.values():
            if record.height_cm is None:
                continue                     # a flat surface is the ground's (the bake's)
            solids += 1
            for ring in record.footprints:
                pixels = [top_down_pixel(east, north, shot, (cols, rows), ratio)
                          for east, north in pose_ring(record.transform, ring)]
                predicted |= probes.polygon_mask(xs, ys, pixels)
        result = probes.orientation_scores(seen, predicted)
        result.update(file=info["file"], solids=solids, seen_px=int(seen.sum()),
                      predicted_px=int(predicted.sum()))
        self.metrics["orientation"] = result
        self.log("orientation", ok=result["ok"], **result["ncc"])
        self.write()

    def sky_azimuth(self) -> None:
        """Gate G4: the sky draws its sun at the solar azimuth."""
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        if self.software:
            self.metrics["sky"] = {"skipped": "no sky texture on a software adapter"}
            return
        views: dict[str, Any] = {}
        errors: list[float | None] = []
        elevation_errors: list[float | None] = []
        for elevation in SKY_SUN_ELEVATIONS:
            pitch = elevation + SKY_PITCH_OFFSET_DEG
            for azimuth in SKY_AZIMUTHS:
                sun = SunState(elevation, azimuth)
                for offset in SKY_OFFSETS_DEG:
                    bearing = math.radians(azimuth + offset)
                    camera = probes.Pinhole(
                        eye=(0.0, 0.0, 160.0),
                        target=(math.sin(bearing) * 1000.0, math.cos(bearing) * 1000.0,
                                160.0 + 1000.0 * math.tan(math.radians(pitch))),
                        fov_deg=SKY_FOV_DEG, size=self.size)
                    name = f"sky_{elevation:g}_{int(azimuth)}_{offset:+.0f}"
                    rgb, _frame, _info = self.frame(
                        name, {}, sun=sun, look=look_for(sun, "low"), ground=None,
                        shot=PerspectiveShot(camera.eye, camera.target, camera.fov_deg))
                    found = probes.sun_disc(rgb, camera)
                    found["sun_elev"] = elevation
                    if found["found"]:
                        found["error_deg"] = round(
                            probes.bearing_error_deg(found["bearing_deg"], azimuth), 2)
                        found["elevation_error_deg"] = round(
                            found["elevation_deg"] - elevation, 2)
                    errors.append(found.get("error_deg"))
                    elevation_errors.append(found.get("elevation_error_deg"))
                    views[name] = found
        known = [abs(error) for error in errors if error is not None]
        known_elevation = [abs(error) for error in elevation_errors if error is not None]
        self.metrics["sky"] = {
            "views": views, "offsets_deg": list(SKY_OFFSETS_DEG),
            "elevations_deg": list(SKY_SUN_ELEVATIONS),
            "max_abs_error_deg": round(max(known), 2) if known else None,
            "max_abs_elevation_error_deg": (round(max(known_elevation), 2)
                                            if known_elevation else None),
            "elevation_ok": (len(known_elevation) == len(errors) and bool(known_elevation)
                             and max(known_elevation) < SKY_DISC_ERROR_BOUND_DEG),
            "ok": (len(known) == len(errors) and bool(known) and max(known) < SKY_MAX_ERROR_DEG
                   and len(known_elevation) == len(errors) and bool(known_elevation)
                   and max(known_elevation) < SKY_DISC_ERROR_BOUND_DEG)}
        self.log("sky", ok=self.metrics["sky"]["ok"], max_error=self.metrics["sky"]["max_abs_error_deg"],
                 max_elevation_error=self.metrics["sky"]["max_abs_elevation_error_deg"])
        self.write()

    def horizon(self, shots: list[BoardShot], presets: list[str], weather: str = "clear") -> None:
        """Gate G5: the fogged meadow meets the sky — per mood, per preset, looking away
        from the sun and across it (the sun itself is never in the bands). ``weather``
        (L5): under that weather's look (``weather_look``)."""
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        tag = "" if weather == "clear" else f"_{weather}"
        by_name = {shot.name: shot for shot in shots}
        out: dict[str, Any] = {}
        self.metrics[f"horizon{tag}"] = out
        worst = {"step": 0.0, "dip": 0.0, "ridge": 0.0}
        for preset in presets:
            out[preset] = {}
            for mood in HORIZON_SHOTS:
                if mood not in by_name:
                    continue
                sun = self.sun_at(by_name[mood].when_utc)
                row: dict[str, Any] = {}
                for label, turn in (("away", 180.0), ("across", 90.0)):
                    bearing = math.radians(sun.azimuth_deg + turn)
                    camera = probes.Pinhole(
                        eye=(self.width / 2.0, self.depth / 2.0, 165.0),
                        target=(self.width / 2.0 + math.sin(bearing) * 1000.0,
                                self.depth / 2.0 + math.cos(bearing) * 1000.0, 165.0),
                        fov_deg=40.0, size=self.size)
                    rgb, _frame, info = self.frame(
                        f"horizon{tag}_{mood}_{label}_{preset}", {}, sun=sun,
                        look=weather_look(sun, preset, weather),
                        ground=self.plan_ground(),
                        shot=PerspectiveShot(camera.eye, camera.target, camera.fov_deg), baked=True)
                    row[label] = {**probes.horizon_step(rgb, camera), "file": info["file"]}
                    for key in worst:
                        worst[key] = max(worst[key], row[label][key])
                out[preset][mood] = row
                self.log("horizon", weather=weather, preset=preset, mood=mood,
                         **{f"{label}_{key}": row[label][key] for label in row for key in worst})
            self.write()
        out["max"] = {key: round(value, 2) for key, value in worst.items()}
        distant: dict[str, Any] = {}
        out["distance_rows"] = distant
        for preset in presets:
            rows = []
            distant[preset] = rows
            sun = self.sun_at(by_name["golden_hour"].when_utc)
            for distance_m, pitch, camera in distant_horizon_cameras(
                    self.width, self.depth, self.size, sun.azimuth_deg + 180.0):
                rgb, _frame, info = self.frame(
                    f"horizon{tag}_far_{distance_m}m_{pitch:.1f}deg_{preset}", {},
                    sun=sun, look=weather_look(sun, preset, weather), ground=self.plan_ground(),
                    shot=PerspectiveShot(camera.eye, camera.target, camera.fov_deg), baked=True)
                row = {"distance_m": distance_m, "pitch_deg": pitch,
                       **probes.outer_row_step(rgb), "file": info["file"]}
                row["ok"] = row["step"] <= HORIZON_STEP_BOUND
                rows.append(row)
                self.log("horizon_far", weather=weather, preset=preset, **row)
                self.write()
        self.write()
        failed = [row for preset_rows in distant.values() for row in preset_rows
                  if not row["ok"]]
        out["far_ok"] = not failed
        if failed and weather == "clear":
            raise RuntimeError(f"distant horizon exceeds {HORIZON_STEP_BOUND:g} luma; see metrics.json")
        if failed:
            # #1271: cloudy daytime far probes are reported, not turned into an abort;
            # the clear-sky gate above stays strict, the caller reads `far_ok` and the
            # per-row `step`/`ok`/`file` answers in metrics.json
            self.log("horizon_far_over_bound", weather=weather, count=len(failed),
                     worst=max(row["step"] for row in failed))

    def far_plan(self, presets: list[str], weather: str = "clear") -> None:
        """Rendered pins for AO continuity and shadow presence at 2x/4x framing (#624).
        ``weather`` (``--living``): under that weather's look - its ambient occlusion is
        the weather's own since #687."""
        from open_garden_planner.core.scene3d.builders.surfaces import _inside
        from open_garden_planner.core.scene3d.camera import Bounds, frame_pose
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        hero = next(shot for shot in default_shots(self.width, self.depth) if shot.name == "golden_hour")
        records = self.records_for(plan_day(hero.when_utc))
        sun = self.sun_at(hero.when_utc)
        pose = frame_pose(Bounds.of_plan(self.width, self.depth), self.size[0] / self.size[1])
        east, north = np.meshgrid(np.linspace(0.02 * self.width, 0.98 * self.width, 100),
                                 np.linspace(0.02 * self.depth, 0.98 * self.depth, 80))
        samples = np.column_stack([east.ravel(), north.ravel()])
        ground_only = np.ones(len(samples), dtype=bool)
        for record in records.values():
            if record.height_cm is not None:
                for ring in record.footprints:
                    ground_only &= ~_inside(samples, np.asarray(pose_ring(record.transform, ring)))
        rows = []
        tag = "" if weather == "clear" else f"_{weather}"
        self.metrics[f"far_plan{tag}"] = rows
        for preset in presets:
            look = weather_look(sun, preset, weather)
            for multiple in (2.0, 4.0):
                moved = replace(pose, distance_cm=pose.distance_cm * multiple)
                camera = probes.Pinhole(moved.eye, moved.target_scene, 40.0, self.size)
                shot = PerspectiveShot(camera.eye, camera.target, camera.fov_deg)
                rgb, _frame, info = self.frame(
                    f"far_plan{tag}_{int(multiple)}x_{preset}", records, shot=shot, sun=sun,
                    look=look, ground=self.plan_ground(), baked=True)
                reference, _frame, clear = self.frame(
                    f"far_plan{tag}_{int(multiple)}x_{preset}_no_shadows", records, shot=shot, sun=sun,
                    look=replace(look, shadow=replace(look.shadow, factor=0.0)),
                    ground=self.plan_ground(), baked=True)
                px, py, front = camera.project(np.column_stack([samples, np.zeros(len(samples))]))
                x, y = np.rint(px).astype(int), np.rint(py).astype(int)
                valid = (ground_only & front & (x >= 0) & (y >= 0)
                         & (x < self.size[0]) & (y < self.size[1]))
                delta = probes.luma(reference)[y[valid], x[valid]] - probes.luma(rgb)[y[valid], x[valid]]
                row = {"preset": preset, "weather": weather, "framing_multiple": multiple,
                       "distance_cm": moved.distance_cm, "ground_samples": int(valid.sum()),
                       "shadowed_samples": int((delta > 2.0).sum()),
                       "shadow_delta_max": round(float(delta.max()), 3),
                       "outer_rows": probes.outer_row_step(rgb),
                       "file": info["file"], "reference_file": clear["file"]}
                rows.append(row)
                self.log("far_plan", **row)
                self.write()

    def night(self, shots: list[BoardShot], presets: list[str]) -> None:
        """#806: nights of the plan's own moon (``NIGHT_CASES``), each through the living
        look (the garden lights' ramp lights the windows), with three measurements:

        - ``survey``: the board's night camera (where the 3D survey read the meadow at
          (25, 47, 28) under a (15, 26, 28) sky): the mean luma of the sky above its
          horizon and of the open meadow (``probes.meadow_mask``: 3 m outside the plan,
          no line of sight over it) - decision 3: the meadow stays under the sky;
        - ``horizon``: an eye-level view from the plan's south edge looking south, level,
          over the open meadow: the sky band (5-40 % of the rows), the meadow band (62-95 %)
          and ``stars``: the sky band's local maxima 12 luma over their 9 x 9 surround;
        - ``moon``: a view straight at the moon (when it is up), from 40 m above the plan's
          middle (no tree in the way): the disc's bright pixels
          against the expected disc (its true radius, in pixels) - ``lit_share`` against
          the illuminated fraction - and whether the lit side faces the projected sun
          (``lit_towards_sun``: the bright pixels' centroid against the disc's centre);
        - ``windows``: the board's night camera on the high full moon with every building
          switched to "windows lit at night" and without: the warm pixels each way.
        A plan without a location has no moon: the phase records that and stops."""
        from open_garden_planner.core.building_lights import WINDOWS_LIT_KEY
        from open_garden_planner.core.roof_style import BUILDING_KINDS
        from open_garden_planner.core.scene3d.builders import production_registry
        from open_garden_planner.core.scene3d.weather import living_look
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot
        from open_garden_planner.ui.view3d.snapshot import snapshot_records

        out: dict[str, Any] = {}
        self.metrics["night"] = out
        if self.location is None:
            out["skipped"] = "the plan has no location: no moon"
            return
        registry = production_registry()
        cx, cy = self.width / 2.0, self.depth / 2.0
        plan_place = (float(self.location["latitude"]), float(self.location["longitude"]))
        horizon_view = probes.Pinhole((cx, -300.0, 165.0), (cx, -20300.0, 165.0), 50.0, self.size)
        survey_shot = {shot.name: shot for shot in shots}["night"]
        survey_view = probes.Pinhole(survey_shot.eye, survey_shot.target, survey_shot.fov_deg, self.size)
        survey_meadow = probes.meadow_mask(survey_view, (0.0, 0.0, self.width, self.depth))
        height = self.size[1]

        def bands(rgb: np.ndarray) -> dict[str, Any]:
            values = probes.luma(rgb)
            sky = values[int(0.05 * height):int(0.40 * height)]
            meadow = values[int(0.62 * height):int(0.95 * height)]
            # a star: a pixel 12 luma over the mean of the 9 x 9 around it (the sky's own
            # gradient and its dither are not stars) and the brightest of its 8 neighbours
            pad = np.pad(sky, 4, mode="edge")
            cumulative = np.pad(pad.cumsum(axis=0).cumsum(axis=1), ((1, 0), (1, 0)))
            box = (cumulative[9:, 9:] - cumulative[:-9, 9:] - cumulative[9:, :-9]
                   + cumulative[:-9, :-9]) / 81.0
            inner = sky[1:-1, 1:-1]
            neighbours = np.stack([sky[1 + dy:sky.shape[0] - 1 + dy, 1 + dx:sky.shape[1] - 1 + dx]
                                   for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx])
            peaks = (inner > box[1:-1, 1:-1] + 12.0) & (inner >= neighbours.max(axis=0))
            return {"sky_luma": round(float(sky.mean()), 2), "meadow_luma": round(float(meadow.mean()), 2),
                    "sky_rgb": [round(float(v), 1) for v in rgb[int(0.05 * height):int(0.40 * height)]
                                .reshape(-1, 3).mean(axis=0)],
                    "meadow_rgb": [round(float(v), 1) for v in rgb[int(0.62 * height):int(0.95 * height)]
                                   .reshape(-1, 3).mean(axis=0)],
                    "stars": int(peaks.sum()),
                    # how bright they are together: the peaks' luma over their surround
                    "star_light": round(float((inner - box[1:-1, 1:-1])[peaks].sum()), 1)}

        def moon_disc(rgb: np.ndarray, view: Any, sun: SunState) -> dict[str, Any]:
            assert sun.moon is not None
            values = probes.luma(rgb)
            focal = (height / 2.0) / math.tan(math.radians(view.fov_deg) / 2.0)
            radius_px = math.tan(math.radians(sun.moon.angular_radius_deg)) * focal
            ys, xs = np.mgrid[0:height, 0:self.size[0]]
            cx_px, cy_px = self.size[0] / 2.0, height / 2.0
            distance = np.hypot(xs + 0.5 - cx_px, ys + 0.5 - cy_px)
            ring = values[(distance > 6.0 * radius_px) & (distance < 10.0 * radius_px)]
            reference = float(np.median(ring)) if ring.size else 0.0
            near = distance < radius_px + 2.0
            peak = float(values[near].max())
            # lit: at least half way from the sky to the disc's peak (the glow around a
            # bright disc and the earthshine on its dark side stay under it)
            bright = near & (values > reference + 30.0) & (values > 0.5 * (reference + peak))
            expected = math.pi * radius_px * radius_px
            row: dict[str, Any] = {"radius_px": round(radius_px, 2), "sky_luma": round(reference, 2),
                                   "disc_pixels": int(bright.sum()), "peak_luma": round(peak, 1),
                                   "lit_share": round(float(bright.sum()) / expected, 3)}
            if bright.any():
                _eye, _forward, right, up = view._basis()
                toward = np.asarray(sun.direction_scene, dtype=np.float64)
                screen = np.array([toward @ right, -(toward @ up)])
                offset = np.array([xs[bright].mean() + 0.5 - cx_px, ys[bright].mean() + 0.5 - cy_px])
                if np.linalg.norm(screen) > 1e-6 and np.linalg.norm(offset) > 0.3:
                    row["lit_towards_sun"] = bool(offset @ screen > 0.0)
            return row

        for preset in presets:
            rows: dict[str, Any] = {}
            for name, place, when, north in NIGHT_CASES:
                lat, lon = place or plan_place
                sun = SunState.at_place(lat, lon, when, north)
                assert sun.moon is not None
                look = self.with_sky_model(living_look(sun, preset, "clear", southern=lat < 0.0))
                records = self.records_for(plan_day(when))
                row: dict[str, Any] = {
                    "place": [round(lat, 3), round(lon, 3)], "utc": when.isoformat(), "north": north,
                    "sun_elev": round(sun.elevation_deg, 2),
                    "moon_elev": round(sun.moon.elevation_deg, 2), "moon_az": round(sun.moon.azimuth_deg, 2),
                    "moon_k": round(sun.moon.illuminated_fraction, 4),
                    "key_brightness": round(look.mood.sun_brightness, 4),
                    "moon_travel": None if look.moon_travel_scene is None
                    else [round(v, 4) for v in look.moon_travel_scene]}
                rgb, _frame, info = self.frame(
                    f"night_{name}_horizon_{preset}", records, sun=sun, look=look,
                    ground=self.plan_ground(), registry=registry, baked=True,
                    shot=PerspectiveShot(horizon_view.eye, horizon_view.target, horizon_view.fov_deg))
                row["horizon"] = {"file": info["file"], **bands(rgb)}
                rgb, _frame, info = self.frame(
                    f"night_{name}_survey_{preset}", records, sun=sun, look=look,
                    ground=self.plan_ground(), registry=registry, baked=True,
                    shot=PerspectiveShot(survey_view.eye, survey_view.target, survey_view.fov_deg))
                values = probes.luma(rgb)
                horizon_row = int(math.floor(survey_view.horizon_row())) - 2
                row["survey"] = {
                    "file": info["file"],
                    "sky_luma": round(float(values[:max(horizon_row, 1)].mean()), 2),
                    "meadow_luma": round(float(values[survey_meadow].mean()), 2),
                    "meadow_pixels": int(survey_meadow.sum())}
                if sun.moon.elevation_deg > 1.0:
                    toward = sun.moon_direction_scene
                    assert toward is not None
                    eye = (cx, cy, 4000.0)   # 40 m up: no crown of the plan between
                    view = probes.Pinhole(eye, tuple(e + 2000.0 * t for e, t in zip(eye, toward, strict=True)),
                                          20.0, self.size)
                    rgb, _frame, info = self.frame(
                        f"night_{name}_moon_{preset}", records, sun=sun, look=look,
                        ground=self.plan_ground(), registry=registry, baked=True,
                        shot=PerspectiveShot(view.eye, view.target, view.fov_deg))
                    row["moon"] = {"file": info["file"], **moon_disc(rgb, view, sun)}
                rows[name] = row
                self.log("night", preset=preset, case=name,
                         survey_sky=row["survey"]["sky_luma"], survey_meadow=row["survey"]["meadow_luma"],
                         **{k: row["horizon"][k] for k in ("sky_luma", "meadow_luma", "stars")})
                self.write()
            # the windows: the board's night camera, the high full moon, lit and dark
            camera = survey_shot
            _name, _place, when, _north = NIGHT_CASES[1]
            sun = SunState.at_place(*plan_place, when)
            look = self.with_sky_model(living_look(sun, preset, "clear", southern=plan_place[0] < 0.0))
            buildings = [item for item in self.scene.items()
                         if getattr(getattr(item, "object_type", None), "name", "") in BUILDING_KINDS
                         and isinstance(getattr(item, "metadata", None), dict)]
            windows: dict[str, Any] = {"buildings": len(buildings)}
            for lit in (False, True):
                for item in buildings:
                    if lit:
                        item.metadata[WINDOWS_LIT_KEY] = True
                    else:
                        item.metadata.pop(WINDOWS_LIT_KEY, None)
                records = snapshot_records(self.scene, plan_day(when),
                                           latitude_deg=plan_place[0])
                self._snapshot_day[id(records)] = plan_day(when)   # its plants on that date
                rgb, _frame, info = self.frame(
                    f"night_windows_{'lit' if lit else 'dark'}_{preset}", records, sun=sun, look=look,
                    ground=self.plan_ground(), registry=registry, baked=True,
                    shot=PerspectiveShot(camera.eye, camera.target, camera.fov_deg))
                red, green, blue = rgb[..., 0], rgb[..., 1], rgb[..., 2]
                warm = (red > 110.0) & (red > blue + 50.0) & (green > 0.45 * red)
                windows["lit" if lit else "dark"] = {"file": info["file"], "warm_pixels": int(warm.sum())}
            for item in buildings:
                item.metadata.pop(WINDOWS_LIT_KEY, None)
            rows["windows"] = windows
            out[preset] = rows
            self.log("night_windows", preset=preset, **{k: v["warm_pixels"] for k, v in windows.items()
                                                       if isinstance(v, dict)})
            self.write()

    def dusk(self, shots: list[BoardShot], presets: list[str], weather: str = "clear") -> None:
        """Day into night on ONE camera and ONE date (the golden-hour shot's): the plan's
        own suns of that evening, found by elevation (``DUSK_ELEVATIONS``). The light
        must fade — the mean luminance never rises from 6° to −7° — and crossing sunset
        (0.6° → 0.4°, where the key light leaves as the 2D shadows do) is no larger a
        step than the largest half degree of the day ramp before it (6° … 0.6°).
        ``weather`` (L5, ``--living``): the same evening under that weather's look.

        #802: the GARDEN must fade too — the frame is mostly sky, and the ground rose
        after sunset while the frame fell. Every row carries ``ground_luminance`` (the
        rows below the horizon) and ``ground_monotone`` judges it by the same noise rule;
        for the first preset of the clear evening it is also rendered from the view's own
        default framing of the plan (``default_rows``, ``default_monotone``), where the
        issue was measured (once per board: ``--living`` would add 16 frames per weather)."""
        from open_garden_planner.core.scene3d.builders import production_registry
        from open_garden_planner.core.scene3d.camera import FOV_DEG, Bounds, opening_pose
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        camera = {shot.name: shot for shot in shots}["golden_hour"]
        day = plan_day(camera.when_utc)
        records, registry = self.records_for(day), production_registry()
        found: dict[float, tuple[datetime, SunState]] = {}
        moment = camera.when_utc.replace(hour=15, minute=0)
        end = moment + timedelta(hours=8)
        while moment < end and len(found) < len(DUSK_ELEVATIONS):
            sun = self.sun_at(moment)
            for target in DUSK_ELEVATIONS:
                if target not in found and sun.elevation_deg <= target:
                    found[target] = (moment, sun)
            moment += timedelta(seconds=20)
        if not found:
            # no garden location (the stand-in sun never moves) or a polar day that never
            # reaches 6°: there is no evening to walk, and the set-sun probe has no sun
            # bearing to face. Before, this reached `min(found)` and raised.
            return
        tag = "" if weather == "clear" else f"_{weather}"
        out: dict[str, Any] = {}
        self.metrics[f"dusk{tag}"] = out
        golden_view = probes.Pinhole(camera.eye, camera.target, camera.fov_deg, self.size)
        top = max((record.transform.base_cm + float(record.height_cm) for record in records.values()
                   if record.height_cm is not None), default=0.0)
        pose = opening_pose(Bounds.of_plan(self.width, self.depth, top), self.size[0] / self.size[1])
        default_view = probes.Pinhole(pose.eye, pose.target_scene, FOV_DEG, self.size)

        def evening(name: str, preset: str, view: Any) -> list[dict[str, Any]]:
            rows = []
            for target in DUSK_ELEVATIONS:
                if target not in found:
                    continue
                moment, sun = found[target]
                look = weather_look(sun, preset, weather)
                rgb, _frame, info = self.frame(
                    f"{name}{tag}_{target:+.1f}_{preset}", records, sun=sun, look=look,
                    ground=self.plan_ground(), registry=registry,
                    shot=PerspectiveShot(view.eye, view.target, view.fov_deg))
                rows.append({"target": target, "utc": moment.isoformat(),
                             "sun_elev": round(sun.elevation_deg, 3), "twilight": round(look.mood.twilight, 4),
                             "night": look.night, "exposure": round(look.mood.exposure, 4),
                             "key_brightness": round(look.mood.sun_brightness, 4),
                             "twilight_fill": round(float(sum(look.twilight_fill_linear)), 5),
                             "file": info["file"], **probes.frame_stats(rgb),
                             "ground_luminance": probes.ground_luminance(rgb, view)})
            return rows

        def rises_of(values: list[float]) -> list[float]:
            # a rise beyond the frames' own noise (two renders of one light differ by
            # up to 1e-5 in mean luminance: the night rows of the first measurement)
            return [round(after - before, 5) for before, after in zip(values, values[1:], strict=False)
                    if after > before * 1.002 + 1e-5]

        for preset in presets:
            rows = evening("dusk", preset, golden_view)
            lums = [row["mean_luminance"] for row in rows]
            rises = rises_of(lums)
            ground_rises = rises_of([row["ground_luminance"] for row in rows])
            by_target = {row["target"]: row["mean_luminance"] for row in rows}
            day_ramp = [target for target in DUSK_ELEVATIONS if target >= 0.6]
            day_steps = [abs(by_target[a] - by_target[b])
                         for a, b in zip(day_ramp, day_ramp[1:], strict=False)
                         if a in by_target and b in by_target]
            crossing = (abs(by_target[0.6] - by_target[0.4])
                        if 0.6 in by_target and 0.4 in by_target else None)
            out[preset] = {"rows": rows, "rises": rises,
                           "monotone": not rises,
                           "ground_rises": ground_rises, "ground_monotone": not ground_rises,
                           "day_ramp_max_step": round(max(day_steps), 5) if day_steps else None,
                           "sunset_step": None if crossing is None else round(crossing, 5)}
            if preset == presets[0] and weather == "clear":   # the render tier's time: once
                default_rows = evening("dusk_default", preset, default_view)
                default_rises = rises_of([row["ground_luminance"] for row in default_rows])
                out[preset].update(default_rows=default_rows, default_rises=default_rises,
                                   default_monotone=not default_rises)
            azimuth = found[0.0][1].azimuth_deg if 0.0 in found else found[min(found)][1].azimuth_deg
            sky_rows = self.sky_dusk(azimuth, preset, weather)
            out[preset]["sky_dusk"] = sky_rows
            out[preset]["sky_dusk_ok"] = all(row["ok"] for row in sky_rows)
            self.log("sky_dusk", weather=weather, preset=preset, ok=out[preset]["sky_dusk_ok"],
                     worst=min(row["dip_luma"] for row in sky_rows))
            self.log("dusk", weather=weather, preset=preset, monotone=not rises,
                     ground_monotone=not ground_rises,
                     default_monotone=out[preset].get("default_monotone"),
                     sunset_step=out[preset]["sunset_step"],
                     day_ramp_max_step=out[preset]["day_ramp_max_step"])
            self.write()
            if not out[preset]["sky_dusk_ok"]:
                unmeasured = [row for row in sky_rows if not row["measured"]]
                if unmeasured:
                    raise RuntimeError(
                        f"the set-sun probe measured nothing at {len(unmeasured)} of "
                        f"{len(sky_rows)} elevations ({weather}, {preset}); see metrics.json")
                raise RuntimeError(
                    f"the set sun dips more than {SKY_DUSK_DIP_BOUND:g} luma under its rows "
                    f"({weather}, {preset}); see metrics.json")

    def sky_dusk(self, azimuth: float, preset: str, weather: str) -> list[dict[str, Any]]:
        """Measure the set sun against the sky at its own bearing (#695, #886).

        The normal garden shot can hide a black disc behind a tree. Even with no
        plan ground, the endless meadow covers the negative-elevation sky rows.
        """
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        tag = "" if weather == "clear" else f"_{weather}"
        eye = (self.width / 2.0, self.depth / 2.0, 160.0)
        bearing = math.radians(azimuth)
        target = (eye[0] + math.sin(bearing) * 1000.0,
                  eye[1] + math.cos(bearing) * 1000.0,
                  eye[2] + 1000.0 * math.tan(math.radians(3.0)))
        camera = probes.Pinhole(eye=eye, target=target, fov_deg=70.0, size=self.size)
        shot = PerspectiveShot(camera.eye, camera.target, camera.fov_deg)
        rows = []
        for elevation in SKY_DUSK_ELEVATIONS:
            sun = SunState(elevation, azimuth)
            rgb, _frame, info = self.frame(
                f"skydusk{tag}_{elevation:+.1f}_{preset}", {}, sun=sun,
                look=weather_look(sun, preset, weather), ground=None, show_meadow=False, shot=shot)
            row = probes.sun_dip(rgb, camera, azimuth, sun_elevation_deg=elevation)
            row.update(target=elevation,
                       ok=row["measured"] and row["dip_luma"] >= -SKY_DUSK_DIP_BOUND,
                       file=info["file"])
            rows.append(row)
        return rows

    def sky_bands(self, presets: list[str]) -> None:
        """How the sky meets the painted horizon (#716, #719), per elevation band.

        Sky-only frames over the empty meadow (``ground=None``) at ``SKY_BAND_AZIMUTH``,
        toward, across and away from the sun, under the clear sky (``SKY_BAND_CLEAR_SUNS``)
        and each cloud deck (``SKY_BAND_WEATHERS`` at ``SKY_BAND_CLOUD_SUNS``), on the
        first preset. Per frame: the profile by world elevation, how far it darkens on the
        way down to the horizon (``inversion``, #716), the haze band (3°) minus the deck
        (10°) (#719), the low band's mean luminance (6–15°, #716) and the meadow's luma
        (−6…−3°). Measures and records only: the render tier judges the numbers, and the
        sky-to-sky ratio needs both skies' boards. Nothing on a software adapter: no sky.
        """
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        if self.software:
            self.metrics["sky_bands"] = {"skipped": "no sky texture on a software adapter"}
            return
        preset = presets[0]
        out: dict[str, Any] = {"preset": preset, "azimuth_deg": SKY_BAND_AZIMUTH,
                               "inversion_range_deg": list(SKY_BAND_INVERSION_RANGE),
                               "haze_deg": SKY_BAND_HAZE_DEG, "deck_deg": SKY_BAND_DECK_DEG,
                               "low_band_deg": list(SKY_BAND_LOW)}
        self.metrics["sky_bands"] = out
        plan = [("clear", SKY_BAND_CLEAR_SUNS)] + [(weather, SKY_BAND_CLOUD_SUNS)
                                                   for weather in SKY_BAND_WEATHERS]
        for weather, suns in plan:
            by_sun: dict[str, Any] = {}
            out[weather] = by_sun
            for elevation in suns:
                sun = SunState(elevation, SKY_BAND_AZIMUTH)
                look = weather_look(sun, preset, weather)
                rows: dict[str, Any] = {}
                for label, turn in SKY_BAND_DIRECTIONS:
                    bearing = (SKY_BAND_AZIMUTH + turn) % 360.0
                    camera = sky_band_camera(bearing, self.size)
                    rgb, _frame, info = self.frame(
                        f"skyband_{weather}_{elevation:g}_{label}_{preset}", {}, sun=sun, look=look,
                        ground=None, shot=PerspectiveShot(camera.eye, camera.target, camera.fov_deg))
                    profile = probes.sky_profile(
                        rgb, camera, bearing, sun=(SKY_BAND_AZIMUTH, elevation),
                        lowest_deg=SKY_BAND_PITCH_DEG - SKY_BAND_FOV_DEG / 2.0,
                        highest_deg=SKY_BAND_PITCH_DEG + SKY_BAND_FOV_DEG / 2.0)
                    haze = probes.profile_at(profile, SKY_BAND_HAZE_DEG)
                    deck = probes.profile_at(profile, SKY_BAND_DECK_DEG)
                    rows[label] = {
                        "file": info["file"], "bearing_deg": bearing,
                        "inversion": probes.horizon_inversion(profile, *SKY_BAND_INVERSION_RANGE),
                        "haze_luma": haze, "deck_luma": deck,
                        "band_minus_deck": (None if haze is None or deck is None
                                            else round(haze - deck, 3)),
                        "low_band_luminance": probes.profile_mean(profile, *SKY_BAND_LOW),
                        "ground_luma": probes.profile_mean(profile, -6.0, -3.0, key="luma"),
                        # #895: how much the sky varies above the haze band (a deck's patches)
                        "structure": probes.sky_structure(rgb, camera, *SKY_BAND_STRUCTURE),
                        "profile": profile}
                # toward, across (twice: left and right are one sky) and away: four points
                # of the azimuth
                lows = [rows[label]["low_band_luminance"] for label in ("toward", "across",
                                                                         "across", "away")]
                rows["azimuth_mean_low_band_luminance"] = (
                    None if any(value is None for value in lows) else round(float(np.mean(lows)), 6))
                by_sun[f"{elevation:g}"] = rows
                self.log("sky_bands", weather=weather, sun=elevation, **{
                    f"{label}_{key}": (rows[label]["inversion"]["inversion_luma"] if key == "inv"
                                       else rows[label]["band_minus_deck"])
                    for label, _turn in SKY_BAND_DIRECTIONS for key in ("inv", "step")})
                self.write()

    def fence_moire(self, shots: list[BoardShot], presets: list[str]) -> None:
        """How the plan's fences alias, per preset: the fences alone at the noon camera
        against the same frame without them (``probes.thin_geometry_moire``)."""
        from open_garden_planner.core.scene3d.builders import production_registry
        from open_garden_planner.ui.view3d.quick3d.host import EngineError
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        camera = {shot.name: shot for shot in shots}["noon"]
        records = self.records_for(plan_day(camera.when_utc))
        fences = {key: record for key, record in records.items() if record.kind == "FENCE"}
        sun = self.sun_at(camera.when_utc)
        shot = PerspectiveShot(camera.eye, camera.target, camera.fov_deg)
        out: dict[str, Any] = {"fences": len(fences)}
        self.metrics["fence_moire"] = out
        if not fences:
            return
        registry = production_registry()
        for preset in presets:
            look = look_for(sun, preset)
            with_them, _frame, info = self.frame(f"fence_{preset}", fences, sun=sun, look=look,
                                                 ground=self.plan_ground(), registry=registry,
                                                 shot=shot)
            without, _frame, _info = self.frame(f"fence_empty_{preset}", {}, sun=sun, look=look,
                                                ground=self.plan_ground(), shot=shot)
            # the reference at twice the size: a window the screen cannot hold is clamped
            # by the windowing system and its frame refused (a 2560 x 1440 display and
            # the default 1280 x 720 board) — then the row has no reference, the board goes on
            reference_skipped: str | None = None
            try:
                large, _frame, _info = self.frame(f"fence_2x_{preset}", fences, sun=sun, look=look,
                                                  ground=self.plan_ground(), registry=registry,
                                                  shot=shot, size=(2 * self.size[0], 2 * self.size[1]))
            except EngineError as error:
                large, reference_skipped = None, f"no 2x reference: {error}"[:300]
            reference = (probes.downsample(large, 2)
                         if large is not None and large.shape[0] == 2 * with_them.shape[0] else None)
            out[preset] = {**probes.thin_geometry_moire(with_them, without, reference),
                           "file": info["file"], "reference_skipped": reference_skipped}
            self.log("fence_moire", preset=preset, **{k: v for k, v in out[preset].items()
                                                      if k != "file"})
            self.write()

    def plan_edge(self, shots: list[BoardShot], presets: list[str], weather: str = "clear") -> None:
        """The plan rectangle against the meadow on a plan with nothing on it: the luma
        step across its west and its south edge at golden hour and at noon, per preset.

        Each edge is seen at eye height ALONG the edge, from both ends (the plan then
        lies left in one view and right in the other, the sun on the other side), and
        the step is measured AT the edge line (``probes.plan_edge_step``: both sides
        fitted, compared at the edge — a smooth gradient across the view is not a step).
        The gate's number is the largest step of any view (``max_abs_step``): a sheen
        that differs makes the plan darker looking one way and brighter looking the
        other (the old material: -4.1 and +4.3 along the south edge at golden hour),
        and a mean of the two would hide it. ``max_line`` is the largest LINE on an edge
        (``probes.plan_edge_step``): a thin line the fits cannot see. ``weather``
        (``--living``): under that weather's look - the ground's values and, since #687, its
        ambient occlusion are the weather's.

        #798: both sides carry the meadow's grass, and a 2 m line of grass is not flat: on
        the frame itself the fits read the texture's own pattern, the same in every preset
        and mood (to -2.1 luma on one view). So every view is rendered a second time with
        no plan at all (``ground=None``: the meadow without its hole), and the step and the
        line are measured on the DIFFERENCE (``probes.difference_frame``): the grass cancels,
        and what the plan's ground does otherwise than the meadow stays. The frame's own
        numbers are kept as ``raw_step`` / ``raw_line``."""
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        by_name = {shot.name: shot for shot in shots}
        mid_e, mid_n = self.width / 2.0, self.depth / 2.0
        back, half = EDGE_BACK_CM, EDGE_HALF_WIDTH_CM
        reach = (EDGE_INSET_CM, EDGE_INSET_CM + EDGE_BAND_CM)
        west_along = [mid_n + k * half / 2.0 for k in (-2, -1, 0, 1, 2)]
        south_along = [mid_e + k * half / 2.0 for k in (-2, -1, 0, 1, 2)]
        views = {   # name: (eye, target, axis of the edge line, stations along it)
            "west_looking_north": ((0.0, mid_n - back, EDGE_EYE_CM), (0.0, mid_n, 0.0),
                                   "east", west_along),
            "west_looking_south": ((0.0, mid_n + back, EDGE_EYE_CM), (0.0, mid_n, 0.0),
                                   "east", west_along),
            "south_looking_east": ((mid_e - back, 0.0, EDGE_EYE_CM), (mid_e, 0.0, 0.0),
                                   "north", south_along),
            "south_looking_west": ((mid_e + back, 0.0, EDGE_EYE_CM), (mid_e, 0.0, 0.0),
                                   "north", south_along),
        }
        out: dict[str, Any] = {}
        tag = "" if weather == "clear" else f"_{weather}"
        self.metrics[f"plan_edge{tag}"] = out
        worst = 0.0
        worst_line = 0.0
        for preset in presets:
            out[preset] = {}
            for mood in ("golden_hour", "noon"):
                sun = self.sun_at(by_name[mood].when_utc)
                rows: dict[str, Any] = {}
                for name, (eye, target, axis, along) in views.items():
                    camera = probes.Pinhole(eye=eye, target=target, fov_deg=40.0, size=self.size)
                    rgb, _frame, info = self.frame(
                        f"edge{tag}_{mood}_{name}_{preset}", {}, sun=sun,
                        look=weather_look(sun, preset, weather),
                        ground=self.plan_ground(),
                        shot=PerspectiveShot(camera.eye, camera.target, camera.fov_deg))
                    meadow, _twin, _twin_info = self.frame(
                        f"edge{tag}_{mood}_{name}_{preset}_meadow", {}, sun=sun,
                        look=weather_look(sun, preset, weather), ground=None,
                        shot=PerspectiveShot(camera.eye, camera.target, camera.fov_deg))
                    raw = probes.plan_edge_step(rgb, camera, axis=axis, at=0.0, along=along,
                                                reach=reach)
                    rows[name] = {**probes.plan_edge_step(probes.difference_frame(rgb, meadow),
                                                          camera, axis=axis, at=0.0, along=along,
                                                          reach=reach),
                                  "raw_step": raw["step"], "raw_line": raw["line"],
                                  "file": info["file"]}
                for row in rows.values():
                    worst = max(worst, abs(row["step"]) if row["step"] is not None else math.inf)
                    worst_line = max(worst_line, row["line"] if row["line"] is not None else math.inf)
                out[preset][mood] = rows
                self.log("plan_edge", weather=weather, preset=preset, mood=mood,
                         **{name: row["step"] for name, row in rows.items()})
            self.write()
        out["max_abs_step"] = round(worst, 2)
        out["max_line"] = round(worst_line, 2)
        self.write()

    def meadow(self, shots: list[BoardShot], presets: list[str]) -> None:
        """#798: is the meadow — and the plan's open ground — grass, or a felt table?

        Per preset, at the noon shot's sun and date, the plan's ground baked:

        - ``default``: the whole plan framed (``camera.frame_pose``: the app's opening
          view until #888; ``meadow_cameras``) and ``eye``: the walk shot's camera, a viewer's eye height in the
          plan (where the survey saw the bare plan ground as a football pitch). Each:
          ``flat_share`` of the whole frame (the survey's number), of the ground below the
          horizon and of the MEADOW (``probes.meadow_mask``: ground at least
          ``meadow_margin`` outside the plan whose line of sight never crosses it; none
          from a camera standing on the plan),
          with the meadow's mean luma and its luma std;
        - ``orbit`` / ``flight``: ``MEADOW_FRAMES`` frames of the default framing turning
          ``MEADOW_ORBIT_STEP_DEG`` a frame, and of a camera ``MEADOW_FLIGHT_EYE_CM`` high
          flying east along the plan's south side; up to ``MEADOW_TRACK_POINTS`` FAR meadow
          points (``far_meadow_points``: 30-150 m from the camera's foot, seen in the first frame) are
          followed through the move (``probes.track_luma``) and their flicker measured
          (``probes.temporal_noise``: zigzag RMS, frame-to-frame step);
        - ``repeat``: the empty meadow from ``MEADOW_REPEAT_HEIGHT_CM`` straight above, its
          luma folded onto one grass repeat (``probes.repeat_amplitude``).
        """
        from open_garden_planner.core.scene3d.builders import production_registry
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        noon = {shot.name: shot for shot in shots}.get("noon") or next(
            shot for shot in default_shots(self.width, self.depth) if shot.name == "noon")
        records = self.records_for(plan_day(noon.when_utc))
        sun = self.sun_at(noon.when_utc)
        registry = production_registry()
        plan = (0.0, 0.0, self.width, self.depth)
        top = max((record.transform.base_cm + float(record.height_cm) for record in records.values()
                   if record.height_cm is not None), default=0.0)
        cameras = meadow_cameras(self.width, self.depth, top, self.size)
        out: dict[str, Any] = {"sun_elev": round(sun.elevation_deg, 2),
                               "sun_az": round(sun.azimuth_deg, 2),
                               "open_ground": str(self.args.open_ground),
                               "meadow_surface": self.args.meadow_surface}
        self.metrics["meadow"] = out

        def still(name: str, view: probes.Pinhole, look: LookSpec) -> tuple[dict[str, Any], np.ndarray]:
            rgb, _frame, info = self.frame(
                name, records, sun=sun, look=look, ground=self.plan_ground(), registry=registry,
                shot=PerspectiveShot(view.eye, view.target, view.fov_deg), baked=True)
            row = {"file": info["file"], "eye": list(view.eye), "target": list(view.target),
                   **meadow_still(rgb, view, plan)}
            return row, rgb

        def move(name: str, views: list[probes.Pinhole], look: LookSpec) -> dict[str, Any]:
            frames = []
            for index, view in enumerate(views):
                rgb, _frame, _info = self.frame(
                    f"meadow_{name}_{index:02d}_{preset}", records, sun=sun, look=look,
                    ground=self.plan_ground(), registry=registry,
                    shot=PerspectiveShot(view.eye, view.target, view.fov_deg), baked=True)
                frames.append(rgb)
            return {**meadow_move(frames, views, plan), "first_file": f"meadow_{name}_00_{preset}.png"}

        for preset in presets:
            look = look_for(sun, preset)
            block: dict[str, Any] = {}
            out[preset] = block
            block["default"], _rgb = still(f"meadow_default_{preset}", cameras["default"], look)
            block["eye"], _rgb = still(f"meadow_eye_{preset}", cameras["eye"], look)
            self.log("meadow", preset=preset,
                     default_flat_green=block["default"]["frame"]["flat_green"],
                     eye_flat_green=block["eye"]["frame"]["flat_green"],
                     meadow_std=block["default"]["meadow"]["local_std"])
            self.write()
            if self.args.meadow_stills:   # the two stills only (a 1080p proof, a variant)
                continue
            block["orbit"] = move("orbit", cameras["orbit"], look)
            block["flight"] = move("flight", cameras["flight"], look)
            self.log("meadow_moves", preset=preset, orbit_zigzag=block["orbit"]["zigzag_rms"],
                     flight_zigzag=block["flight"]["zigzag_rms"])
            self.write()
            above = cameras["above"]
            rgb, _frame, info = self.frame(
                f"meadow_repeat_{preset}", {}, sun=sun, look=look, ground=None,
                shot=PerspectiveShot(above.eye, above.target, above.fov_deg))
            view = above.scaled((rgb.shape[1], rgb.shape[0]))
            period_px = MEADOW_REPEAT_CM * view._focal / MEADOW_REPEAT_HEIGHT_CM
            block["repeat"] = {"file": info["file"],
                               **probes.repeat_amplitude(probes.luma(rgb), period_px)}
            self.log("meadow_repeat", preset=preset, **block["repeat"])
            self.write()

    def stairs(self, presets: list[str]) -> None:
        """#734: the staircase on a long fence's low-sun shadow, and the streaks in it.

        A 23.8 m line at the plan's south edge (``STAIRS_*``) in each of
        ``STAIRS_CASTERS``, under each of ``STAIRS_SUNS``, seen by two production cameras
        (``stairs_cameras``) as a PICTURE sees it (the shadow map fitted to the casters,
        ``Quick3DHost.capture``); every frame measured by ``stairs_measure``. Then the
        orbit (``stairs_orbit``) and the time-lapse (``stairs_timelapse``) in both fits."""
        from open_garden_planner.core.scene3d.builders import production_registry
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        cameras = stairs_cameras(self.width, self.depth, self.size)
        registry = production_registry()
        out: dict[str, Any] = {}
        self.metrics["stairs"] = out
        for preset in presets:
            rows: list[dict[str, Any]] = []
            out[preset] = rows
            for elevation, azimuth in STAIRS_SUNS:
                sun = SunState(elevation, azimuth)
                look = look_for(sun, preset)
                for caster in STAIRS_CASTERS:
                    records = {"stairs": stairs_record(caster, STAIRS_INSET_CM,
                                                       self.width - STAIRS_INSET_CM)}
                    for label, camera in cameras.items():
                        # on BARE ground, as the IoU gate: the edge tracer reads the
                        # meadow's grass texture as edge (#1012: the framed panel's far
                        # edge at 15.2° read 9.83 cm on grass, High, and 9.99 on Ultra -
                        # half the texel, the same number, so not texels - and 0.63 cm on
                        # bare ground, #734's own 0.64; the locked map on grass 10.93; the
                        # fence's streaks 0.61 on grass, 0.22 bare). The orbit and the
                        # time-lapse likewise (on grass their view swim read 0.34 px)
                        rgb, _frame, info = self.frame(
                            f"stairs_{caster.lower()}_{elevation:g}_{label}_{preset}", records,
                            sun=sun, look=look, ground=self.plan_ground(), registry=registry,
                            shot=PerspectiveShot(camera.eye, camera.target, camera.fov_deg),
                            fitted=True, flat_ground=True)
                        row = {"caster": caster, "sun_elev": elevation, "sun_az": azimuth,
                               "camera": label, "file": info["file"],
                               **stairs_measure(rgb, camera, caster, elevation, azimuth, self.width)}
                        rows.append(row)
                        self.log("stairs", preset=preset, caster=caster, sun=elevation,
                                 camera=label, **{
                                     f"wobble_px_{int(r['depth_m'][0])}m": r.get("wobble_px")
                                     for r in row["edge"] if "wobble_px" in r},
                                 **{f"streak_{k}": v["streak"]
                                    for k, v in row.get("streaks", {}).items()})
                        self.write()
            self.stairs_orbit(preset, registry)
            self.stairs_timelapse(preset, registry)

    def stairs_orbit(self, preset: str, registry: Any) -> None:
        """The panel (with a tall column at each plan corner: ``STAIRS_COLUMN_*``) under the
        golden-hour sun while the golden-hour camera orbits the plan's centre by
        ``STAIRS_ORBIT_STEP_DEG`` a frame (what a drone tour does), in the
        view's texel-locked fit (``view``) and in a picture's fit to the casters
        (``fitted``): how the shadow's edge crawls on the ground (``probes.edge_swim``,
        averaged over ``STAIRS_SWIM_SMOOTH_CM`` along the edge — Qt's filter re-dithers a
        soft edge per pixel whenever the camera moves). A fitted map follows the camera
        through the casters: the reason a moving camera keeps the locked one (#734)."""
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        elevation, azimuth = max(STAIRS_SUNS)
        sun = SunState(elevation, azimuth)
        look = look_for(sun, preset)
        records = stairs_motion_records(self.width, self.depth)
        hero = next(shot for shot in default_shots(self.width, self.depth) if shot.name == "golden_hour")
        centre = (self.width / 2.0, self.depth / 2.0)
        reach = math.hypot(hero.eye[0] - centre[0], hero.eye[1] - centre[1])
        start = math.atan2(hero.eye[1] - centre[1], hero.eye[0] - centre[0])
        out: dict[str, Any] = {"sun_elev": elevation, "step_deg": STAIRS_ORBIT_STEP_DEG,
                               "frames": STAIRS_ORBIT_FRAMES, "smooth_cm": STAIRS_SWIM_SMOOTH_CM}
        for label, fitted in (("view", False), ("fitted", True)):
            traces = []
            for step in range(STAIRS_ORBIT_FRAMES):
                angle = start + math.radians(STAIRS_ORBIT_STEP_DEG * step)
                eye = (centre[0] + reach * math.cos(angle), centre[1] + reach * math.sin(angle),
                       hero.eye[2])
                camera = probes.Pinhole(eye, hero.target, hero.fov_deg, self.size)
                rgb, _frame, _info = self.frame(
                    f"stairs_orbit_{label}_{preset}_{step:02d}", records, sun=sun, look=look,
                    ground=self.plan_ground(), registry=registry,
                    shot=PerspectiveShot(camera.eye, camera.target, camera.fov_deg), fitted=fitted,
                    flat_ground=True)   # bare ground, as the stills (#1012)
                traces.append(stairs_trace(rgb, camera, "PLAIN", elevation, azimuth, self.width))
            out[label] = probes.edge_swim(traces, smooth_cm=STAIRS_SWIM_SMOOTH_CM)
            self.log("stairs_orbit", preset=preset, fit=label, **{
                f"swim_px_{int(r['depth_m'][0])}m": r.get("swim_px")
                for r in out[label] if "swim_px" in r})
        self.metrics.setdefault("stairs_orbit", {})[preset] = out
        self.write()

    def stairs_timelapse(self, preset: str, registry: Any) -> None:
        """The orbit's scene with the golden-hour camera HELD while the sun moves
        (``stairs_timelapse_suns``), in both fits: what a held camera's time-lapse shows.
        Each frame is traced against its OWN sun's analytic edge, so the shadow's true
        motion drops out and ``probes.edge_swim`` reads what moves besides it — the texel
        grid turning with the light, and the pixel dither. The light turns under either
        fit; a held camera's frames are fitted because the fitted grid's finer texels
        crawl less (#734)."""
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        records = stairs_motion_records(self.width, self.depth)
        hero = next(shot for shot in default_shots(self.width, self.depth) if shot.name == "golden_hour")
        camera = probes.Pinhole(hero.eye, hero.target, hero.fov_deg, self.size)
        suns = stairs_timelapse_suns()
        out: dict[str, Any] = {"suns": [list(sun) for sun in suns], "smooth_cm": STAIRS_SWIM_SMOOTH_CM}
        for label, fitted in (("view", False), ("fitted", True)):
            traces = []
            for step, (elevation, azimuth) in enumerate(suns):
                sun = SunState(elevation, azimuth)
                rgb, _frame, _info = self.frame(
                    f"stairs_timelapse_{label}_{preset}_{step:02d}", records, sun=sun,
                    look=look_for(sun, preset), ground=self.plan_ground(), registry=registry,
                    shot=PerspectiveShot(camera.eye, camera.target, camera.fov_deg), fitted=fitted,
                    flat_ground=True)   # bare ground, as the stills (#1012)
                traces.append(stairs_trace(rgb, camera, "PLAIN", elevation, azimuth, self.width))
            out[label] = probes.edge_swim(traces, smooth_cm=STAIRS_SWIM_SMOOTH_CM)
            self.log("stairs_timelapse", preset=preset, fit=label, **{
                f"swim_px_{int(r['depth_m'][0])}m": r.get("swim_px")
                for r in out[label] if "swim_px" in r})
        self.metrics.setdefault("stairs_timelapse", {})[preset] = out
        self.write()

    def ao_fascia(self, presets: list[str]) -> None:
        """#1012: the grazing-light fascia/plaster close-up that motivated #887.

        On ``bench_built.ogp`` (26 x 18 m), the camera looks north along the studio's
        west wall from the alley between the house and the studio at the board's
        golden-hour sun (15.2°, 288.8°), raking the plaster and its eave/fascia. It
        trucks north ``AO_FASCIA_STEP_CM`` a frame for ``AO_FASCIA_FRAMES`` frames, so
        the pair of runs at ``--ao-bias 1.4`` and ``--ao-bias 1.0`` is a matched
        short sequence."""
        from open_garden_planner.core.scene3d.builders import production_registry
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        if (self.width, self.depth) != AO_FASCIA_PLAN_SIZE:
            raise ValueError(
                "the ao fascia probe is built on bench_built.ogp (2600 x 1800 cm); "
                f"this plan is {self.width:g} x {self.depth:g} cm")
        hero = next(shot for shot in default_shots(self.width, self.depth)
                    if shot.name == "golden_hour")
        sun = self.sun_at(hero.when_utc)
        records = self.records_for(plan_day(hero.when_utc))
        registry = production_registry()
        out = {"sun_elev": round(sun.elevation_deg, 2), "sun_az": round(sun.azimuth_deg, 2),
               "sun_date": plan_day(hero.when_utc).isoformat(),
               "frames": AO_FASCIA_FRAMES, "step_cm": AO_FASCIA_STEP_CM,
               "fov_deg": AO_FASCIA_FOV_DEG}
        self.metrics["ao_fascia"] = out
        for preset in presets:
            rows: list[dict[str, Any]] = []
            out[preset] = rows
            for step in range(AO_FASCIA_FRAMES):
                shift = AO_FASCIA_STEP_CM * step
                eye = (AO_FASCIA_EYE_CM[0], AO_FASCIA_EYE_CM[1] + shift, AO_FASCIA_EYE_CM[2])
                target = (AO_FASCIA_TARGET_CM[0], AO_FASCIA_TARGET_CM[1] + shift,
                          AO_FASCIA_TARGET_CM[2])
                rgb, _frame, info = self.frame(
                    f"ao_fascia_{preset}_{step:02d}", records, sun=sun, look=look_for(sun, preset),
                    ground=self.plan_ground(), registry=registry,
                    shot=PerspectiveShot(eye, target, AO_FASCIA_FOV_DEG), baked=True)
                rows.append({"step": step, "eye": list(eye), "target": list(target), "file": info["file"],
                             "mean_luma": round(float(probes.luma(rgb).mean()), 3), **info})
                self.log("ao_fascia", preset=preset, step=step, ms=info["open_ms"])
                self.write()

    def restore_check(self, shot: BoardShot, preset: str) -> None:
        """The first shot again, after every probe: the same picture, to the pixel."""
        from PyQt6.QtGui import QImage

        from open_garden_planner.core.scene3d.builders import production_registry
        from open_garden_planner.ui.view3d.quick3d.offscreen import image_rgba
        from open_garden_planner.ui.view3d.quick3d.shots import PerspectiveShot

        first = QImage(str(self.out / f"{shot.name}_{preset}.png"))
        sun = self.sun_at(shot.when_utc)
        again, _frame, _info = self.frame(
            "probes_restored", self.records_for(plan_day(shot.when_utc)), sun=sun,
            look=look_for(sun, preset), ground=self.plan_ground(), registry=production_registry(),
            shot=PerspectiveShot(shot.eye, shot.target, shot.fov_deg), baked=True)  # as the shot
        before = image_rgba(first)[..., :3].astype(np.float64)
        same = before.shape == again.shape
        self.metrics["probe_restore_frame_diff"] = (
            round(float(np.abs(before - again).mean()), 4) if same else None)
        self.log("probes_restored", frame_diff=self.metrics["probe_restore_frame_diff"])
        self.write()

    # ── frame rate (a SHOWN window) ──────────────────────────────────────────

    def frame_rate(self, shot: BoardShot, presets: list[str], seconds: float) -> None:
        """Gate G9. Frames a shown view PRESENTS per second while the wind animates —
        counted by the host from Qt's own frame signal, never by reading frames back.
        Where nothing is presented (the display asleep) the cost of a finished
        readback is reported instead, and labelled as that."""
        from PyQt6.QtCore import QCoreApplication

        from open_garden_planner.core.scene3d import SceneSync
        from open_garden_planner.core.scene3d.builders import production_registry
        from open_garden_planner.ui.view3d.quick3d.adapter import Quick3DSink
        from open_garden_planner.ui.view3d.quick3d.host import Quick3DHost
        from open_garden_planner.ui.view3d.quick3d.offscreen import forge_scene_plants

        def pump(duration_s: float) -> None:
            end = time.perf_counter() + duration_s
            while time.perf_counter() < end:
                QCoreApplication.processEvents()
                time.sleep(0.001)

        def readback_cost(shot: BoardShot, count: int = 12) -> tuple[float, float]:
            """The median and the largest time of a finished readback of a NEW frame.
            A readback of an unchanged scene re-composites the last 3D frame (measured:
            ~6 ms on WARP where a frame takes 100-350 ms; the wind's clock does not advance
            across a readback), so the camera moves by 0.01 cm before each one — no
            picture is kept."""
            costs = []
            for index in range(count):
                east, north, up = shot.eye
                host.set_camera((east + 0.01 * (index % 2), north, up), shot.target, shot.fov_deg)
                t0 = time.perf_counter()
                host.grab("frame_cost")
                costs.append((time.perf_counter() - t0) * 1000.0)
            host.set_camera(shot.eye, shot.target, shot.fov_deg)
            return round(statistics.median(costs), 2), round(max(costs), 2)

        sun = self.sun_at(shot.when_utc)
        records = self.records_for(plan_day(shot.when_utc))
        host = Quick3DHost(self.size, qml_dir=self.args.qml_dir, log=self.log,
                           prefer_software=self.software)
        table: dict[str, Any] = {}
        self.metrics["frame_rate"] = {"shot": shot.name, "seconds": seconds, "size": list(self.size),
                                      "software": self.software, "presets": table}
        try:
            sink = Quick3DSink(host)
            sync = SceneSync(sink, production_registry())
            from open_garden_planner.core.scene3d.context import without_lawn_blades

            def admitted(preset: str) -> dict[str, Record]:
                return records if look_for(sun, preset).preset.lawn_blades else without_lawn_blades(records)

            sync.apply(admitted(presets[0]), sun=sun, ground=self.plan_ground())
            while sync.ground_pending:
                sync.continue_ground()
            self.metrics["frame_rate"]["forged_plants"] = forge_scene_plants(
                sink, host, records, plant_date=self.snapshot_day(records),
                latitude_deg=float(self.location.get("latitude", 52.0)),
                frost_dates=self.location.get("frost_dates"),
            )
            self.metrics["frame_rate"]["parts"] = host.part_count()
            host.set_camera(shot.eye, shot.target, shot.fov_deg)
            if self.args.photo_shadows:   # what a picture's frame costs (#734)
                host.set_fitted_shadows(True)
            host.set_look(look_for(sun, presets[0]))
            if not self.software:
                host.set_sky(self.with_sky_model(look_for(sun, presets[0])).sky)
            host.show()
            ready = host.wait_ready(30.0)
            for preset in presets:
                host.set_look(look_for(sun, preset))
                sync.apply(admitted(preset), sun=sun, ground=self.plan_ground())
                pump(0.5)                    # the preset's own shaders and targets
                host.set_wind_running(True)
                pump(0.3)
                frames, started = host.health().frames_presented, time.perf_counter()
                pump(seconds)
                presented = host.health().frames_presented - frames
                elapsed = time.perf_counter() - started
                row: dict[str, Any] = {
                    "parts": host.part_count(),
                    "frames_presented": presented,
                    "presented_fps": round(presented / elapsed, 2) if presented >= 2 else None}
                host.rest_wind()
                if ready:                    # a finished readback: what one frame COSTS
                    row["readback_ms_median"], row["readback_ms_max"] = readback_cost(shot)
                table[preset] = row
                self.log("frame_rate", preset=preset, **row)
                self.write()
            health = host.health()
            self.metrics["frame_rate"]["qml_warnings"] = list(health.qml_warnings)
            self.metrics["frame_rate"]["ready"] = bool(ready)
        finally:
            host.close()
            pump(0.1)
        self.write()


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="render_beauty_board.py", allow_abbrev=False,
                                     description="Render the 3D Beauty Board through the "
                                                 "production pipeline.")
    parser.add_argument("--plan", type=Path, default=DEFAULT_PLAN)
    parser.add_argument("--out", type=Path, default=Path.cwd() / "beauty_board_out")
    parser.add_argument("--presets", default="high")
    parser.add_argument("--shots", default="all")
    parser.add_argument("--size", default="1280x720")
    parser.add_argument("--iou", action="store_true", help="shadow IoU, perspective with cascades")
    parser.add_argument("--orient", action="store_true", help="north-up and the sky's sun azimuth")
    parser.add_argument("--horizon", action="store_true", help="how fog meets sky, per mood")
    parser.add_argument("--far-plan", action="store_true", help="2x/4x framing AO and shadow probes")
    parser.add_argument("--moods", action="store_true",
                        help="one camera and one date through noon, golden hour, sunset and night")
    parser.add_argument("--dusk", action="store_true",
                        help="the evening from 6 to -7 degrees on one camera: the light must fade")
    parser.add_argument("--fence", action="store_true",
                        help="the plan's fences alone at the noon camera: how they alias, per preset")
    parser.add_argument("--ao-bias", type=float, default=None,
                        help="#1012: override the look's AO flat-surface bias (cm) in every "
                             "frame; default: the look's own value")
    parser.add_argument("--ao-fascia", action="store_true",
                        help="#1012: grazing-light fascia/plaster close-up on bench_built.ogp "
                             "(matched with --ao-bias)")
    parser.add_argument("--photo-shadows", action="store_true",
                        help="every frame with a picture's shadow fit (to the casters, #734)")
    parser.add_argument("--stairs", action="store_true",
                        help="#734: a long fence's low-sun shadow edge and its streaks")
    parser.add_argument("--edge", action="store_true",
                        help="an empty plan: the step where the plan rectangle meets the meadow")
    parser.add_argument("--meadow", action="store_true",
                        help="#798: flat share, flicker and repeat of the meadow's grass")
    parser.add_argument("--open-ground", choices=("look", "grass", "flat"), default="look",
                        help="#798: override the look's switch for the plan's open ground")
    parser.add_argument("--meadow-surface", type=int, choices=(0, 1, 2), default=None,
                        help="#798: override the preset's meadow surface (0 flat, 1 grass, "
                             "2 grass and its variation)")
    parser.add_argument("--meadow-stills", action="store_true",
                        help="#798: with --meadow, only its two stills (no moves, no repeat)")
    parser.add_argument("--night", action="store_true",
                        help="#806: nights of the plan's own moon - meadow against sky, the "
                             "moon's disc and phase, the stars, lit windows")
    parser.add_argument("--sky-bands", action="store_true",
                        help="sky-only frames toward, across and away from a low sun, clear and "
                             "under each cloud deck: the sky per elevation band (#716, #719)")
    parser.add_argument("--fps-seconds", type=float, default=0.0,
                        help="frames a SHOWN window presents per second, per preset (0 = off)")
    parser.add_argument("--software", action="store_true",
                        help="the software adapter (WARP): no sky texture, as compatibility mode")
    parser.add_argument("--qml-dir", type=Path, default=None,
                        help="load Garden.qml and its shaders from this folder (positive controls)")
    parser.add_argument("--watchdog-s", type=float, default=1800.0,
                        help="dump all stacks to board.log and exit 1 after this long (0 = off)")
    parser.add_argument("--phase-watchdog-s", type=float, default=0.0,
                        help="bound each phase separately, in place of the whole-board watchdog")
    parser.add_argument("--analysis", action="store_true",
                        help="each shot again with the 2D drapes, the sun path and Cutaway (L2)")
    parser.add_argument("--living", action="store_true",
                        help="the living garden (L5): weather, dew, leaves, butterflies, "
                             "fireflies, garden lights")
    parser.add_argument("--recipe", action="store_true",
                        help="#1215: one close-up of a tree carrying a custom 3D recipe "
                             "(the evidence shot for FR-RECIPE-07)")
    parser.add_argument("--sky", choices=("painted", "atmosphere"), default="painted",
                        help="which sky draws every frame (L7: atmosphere = Qt 6.12 SkyMaterial)")
    parser.add_argument("--list", action="store_true", help="print the shots and render nothing")
    return parser.parse_args(argv)   # a typo is an error, never another experiment


def _chosen(args: argparse.Namespace, shots: list[BoardShot]) -> tuple[list[BoardShot], list[str]]:
    presets = [name for name in str(args.presets).split(",") if name]
    bad = [name for name in presets if name not in PRESETS]
    if bad or not presets:
        raise ValueError(f"unknown presets {bad}; choose from {list(PRESETS)}")
    if args.shots == "none":       # only the phases asked for (--living, the probes)
        return [], presets
    if args.shots != "all":
        wanted = [name for name in str(args.shots).split(",") if name]
        missing = sorted(set(wanted) - {shot.name for shot in shots})
        if missing:
            raise ValueError(f"unknown shots {missing}; choose from {[s.name for s in shots]}")
        shots = [shot for shot in shots if shot.name in wanted]
    return shots, presets


def run(args: argparse.Namespace, out: Path, log: Any, metrics: dict[str, Any]) -> Board:
    from PyQt6.QtCore import QT_VERSION_STR

    from open_garden_planner.ui.view3d.quick3d import offscreen
    from open_garden_planner.ui.view3d.quick3d.runlog import watchdog

    def phase(operation: Callable[..., None], *params: Any, label: str | None = None) -> None:
        if args.phase_watchdog_s > 0:
            name = label or operation.__name__
            with watchdog(args.phase_watchdog_s, log, what=f"beauty board: {name}", supervised=True):
                operation(*params)
        else:
            operation(*params)

    started = time.perf_counter()
    metrics.update({"platform": platform.platform(), "python": sys.version.split()[0],
                    "qt": QT_VERSION_STR, "size": str(args.size), "software": bool(args.software),
                    "sky_light": not args.software, "sky_model": str(args.sky),
                    "ao_bias": args.ao_bias, "wind_time": 0.0})
    board = Board(args, out, log, metrics)
    log("start", qt=QT_VERSION_STR, size=args.size, presets=args.presets, shots=args.shots,
        software=bool(args.software))

    def startup() -> None:
        offscreen.ensure_application()
        board.load()

    phase(startup)
    defaults = default_shots(board.width, board.depth)
    shots, presets = _chosen(args, defaults)
    metrics["presets"] = presets
    board.write()
    if args.list:
        for shot in shots:
            sun = board.sun_at(shot.when_utc)
            look = look_for(sun, presets[0])
            print(f"{shot.name:14s} {shot.when_utc.isoformat()}  sun {sun.elevation_deg:6.2f} / "
                  f"{sun.azimuth_deg:6.2f}  {'night' if look.night else 'day  '}  exposure "
                  f"{look.mood.exposure:.3f}  key {look.mood.sun_color}")
        return board
    if args.shots != "none":
        phase(board.shoot, shots, presets)
    if args.recipe:
        phase(board.recipe, presets)
    if args.living:
        phase(board.living, presets)
        phase(board.living_occlusion, presets)
        for weather in HORIZON_WEATHERS:   # the cloudy skies, probed like the clear one
            if args.horizon:
                phase(board.horizon, defaults, presets, weather, label=f"horizon ({weather})")
            if args.moods:
                phase(board.mood_strip, defaults, presets, weather, label=f"moods ({weather})")
            if args.dusk:
                phase(board.dusk, defaults, presets, weather, label=f"dusk ({weather})")
            # #687: the weather's own ambient occlusion and ground, at the plan's far
            # framings and its edge
            if args.far_plan:
                phase(board.far_plan, presets, weather, label=f"far plan ({weather})")
            if args.edge:
                phase(board.plan_edge, defaults, presets, weather, label=f"plan edge ({weather})")
    if args.analysis:
        phase(board.analysis, shots, presets)
    if args.moods:
        phase(board.mood_strip, defaults, presets)
    if args.iou:
        phase(board.shadow_iou, presets)
    if args.orient:
        phase(board.orientation, plan_day(shots[0].when_utc) if shots else date(2026, 6, 21))
        phase(board.sky_azimuth)
    if args.horizon:
        phase(board.horizon, defaults, presets)
    if args.far_plan:
        phase(board.far_plan, presets)
    if args.dusk:
        phase(board.dusk, defaults, presets)
    if args.night:
        phase(board.night, defaults, presets)
    if args.fence:
        phase(board.fence_moire, defaults, presets)
    if args.edge:
        phase(board.plan_edge, defaults, presets)
    if args.meadow:
        phase(board.meadow, defaults, presets)
    if args.sky_bands:
        phase(board.sky_bands, presets)
    if args.stairs:
        phase(board.stairs, presets)
    if args.ao_fascia:
        phase(board.ao_fascia, presets)
    if shots and (args.iou or args.orient or args.horizon or args.dusk or args.fence or args.edge
                  or args.stairs):
        phase(board.restore_check, shots[0], presets[0])
    if args.fps_seconds > 0 and shots:
        phase(board.frame_rate, shots[0], presets, float(args.fps_seconds))
    metrics["total_s"] = round(time.perf_counter() - started, 2)
    return board


def main(argv: list[str] | None = None) -> int:
    script_isolation.isolate()
    args = _parse(sys.argv[1:] if argv is None else argv)
    from open_garden_planner.ui.view3d.quick3d.offscreen import RenderError
    from open_garden_planner.ui.view3d.quick3d.runlog import RenderLog, watchdog

    out: Path = args.out
    if args.list:                    # prints the shots; no directory, no log, no metrics
        log = RenderLog(None, mirror=False)
        run(args, out, log, {"status": "list"})
        return 0
    out.mkdir(parents=True, exist_ok=True)
    log = RenderLog(out / "board.log")
    metrics: dict[str, Any] = {"status": "running",
                               "neutral_day": {"exposure": NEUTRAL_DAY.mood.exposure,
                                               "sun_color": NEUTRAL_DAY.mood.sun_color}}
    board: Board | None = None
    code = 0
    try:
        with watchdog(0.0 if args.phase_watchdog_s > 0 else args.watchdog_s,
                      log, what="the beauty board", supervised=True):
            board = run(args, out, log, metrics)
        metrics["status"] = "ok"
    except RenderError as error:   # a shader or QML error: the frames are not to be trusted
        metrics["status"] = "qt_errors"
        metrics["error"] = log_text(error)
        log("qt_errors", error=log_text(error))
        code = QT_ERRORS_EXIT
    except Exception as error:
        metrics["status"] = "error"
        metrics["error"] = f"{type(error).__name__}: {log_text(error)}"
        metrics["traceback"] = traceback.format_exc()
        log("error", error=metrics["error"])
        code = 2
    finally:
        if board is not None:
            board.write()
        else:
            (out / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str),
                                              encoding="utf-8")
        log("done", status=metrics["status"], total_s=metrics.get("total_s"))
        log.close()
        # Clean teardown order: flush deferred deletions before process exit (#692)
        try:
            from PyQt6.QtCore import QCoreApplication, QEvent
            app = QCoreApplication.instance()
            if app is not None:
                app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                app.processEvents()
        except Exception:
            pass
    return code


if __name__ == "__main__":
    sys.exit(main())
