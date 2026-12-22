"""The look of a 3D frame as DATA: moods by sun elevation, presets, the auto preset (L1.4).

Qt-free (stdlib + numpy), so every decision in here runs in the GPU-less test
tier. Art direction only — what is truth (where the sun stands, how high a wall
is) never lives here: the sun comes in as a ``SunState`` from ``core/solar``,
and nothing in this module changes its direction.

Four things:

- **The rig** — three day anchors (noon at and above 30°, golden at 6°, low sun
  at 0.5°) joined by continuous ramps, and a separate night rig below 0.5°
  (``day_rig``, ``NIGHT``). Colours are mixed in LINEAR light, exposure in stops
  (log2), everything else linearly. The values are the L0 spike's, measured on
  its boards (``ogp-lush-cinematic`` §3); a drift-guard test compares this module
  with the spike's answers, frozen in ``tests/data/l0_spike_reference.json`` when L1.10
  deleted the spike.
- **The presets** — low / medium / high / ultra as data (``PRESET_SPECS``): what
  a preset may change is cost (shadow map, cascades, filtering, anti-aliasing,
  ambient occlusion, glow), never the mood and never the truth.
- **``look_for(sun, preset)``** — the one function that turns a sun and a preset
  into a ``LookSpec``: plain data the engine package maps onto its scene
  (``ui/view3d/quick3d/look.py``).
- **``AutoPreset``** — the preset chosen from measured frame times, with a dead
  band, a hold time and a growing bar on a level that proved too slow, so that
  it cannot oscillate; and ``sky_is_stale`` — when the sky texture, which is
  expensive to rebuild, has to follow the sun.

The sky has two MODELS (``SKY_MODELS``, ``SkySpec.model``): ``painted`` — Qt's
procedural sky texture, the sky of L1–L5 and the default — and ``atmosphere``
(Phase 17 L7, #391, Qt 6.12): Hillaire's physically based atmosphere and volumetric
clouds painted OVER the painted sky above a haze band, by day only
(``ATMOSPHERE_HAZE_DEG``), scaled per sky to the painted sky's light on the ground
(``atmosphere_lut.atmosphere_gain``). Both draw the same sun, the same horizon, the
same night and the same light balance; the model is the user's choice, never a
preset's.

Night is where the 2D shadow overlay says it is: ``NIGHT_BELOW_DEG`` IS
``core.shadow_geometry.MIN_SUN_ELEVATION_DEG`` (the spike's ``SUN_LOW_DEG`` has
the same value; pinned).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Final

import numpy as np

from ..shadow_geometry import MIN_SUN_ELEVATION_DEG
from .color import srgb_to_linear
from .frame import sun_direction_scene
from .sink import MoonState, SunState

__all__ = [
    "ATMOSPHERE", "ATMOSPHERE_CLOUD_GAIN", "ATMOSPHERE_DECK_LEVEL", "ATMOSPHERE_DECK_SUNSET",
    "ATMOSPHERE_DISC_ENERGY", "ATMOSPHERE_HAZE_DEG", "ATMOSPHERE_THIN_CLOUD_LIFT",
    "AO_FLAT_BIAS_CM", "AUTO", "AUTO_LEVELS",
    "CLEAR_STILL",
    "DAY", "FILL_OF_SKY", "FOG_OF_HORIZON", "GOLDEN", "NIGHT_FOG_OF_HORIZON",
    "GOLDEN_DEG", "AtmosphereSpec",
    "MEADOW_FLAT", "MEADOW_GRASS", "MEADOW_GRASS_VARIED", "OPEN_GROUND_GRASS",
    "LOW_SUN", "MEADOW_ALBEDO", "TURF_CHROMA", "turf_tone_linear", "MOON_RISE_FADE_DEG", "FULL_MOON_BRIGHTNESS", "MOONLIT_SKY_GAIN", "NEUTRAL_DAY",
    "NIGHT_SKY_LATE", "NIGHT_SKY_LIFT", "NIGHT",
    "NO_NIGHT_SKY", "NightSkySpec",
    "NIGHT_BELOW_DEG", "NIGHT_SKY_ENERGY", "NOON", "NOON_DEG", "PRESETS", "PRESET_SPECS",
    "AMBIENT_GROUND_GAIN", "NIGHT_FILL_SKY_SHARE", "PROBE_GROUND_GAIN", "TWILIGHT_FILL_DAY_SHARE",
    "TWILIGHT_FILL_TARGET", "TWILIGHT_FILL_TOP_DEG",
    "PAINTED", "QUALITY_CHOICES", "RECORDING_SKY_REBUILD_DEG", "SKY_MIN_ELEVATION_DEG",
    "SKY_MODELS", "SKY_REBUILD_DEG",
    "TWILIGHT_DEG", "AutoPolicy",
    "AutoPreset", "LookSpec", "MoodSpec", "PresetSpec", "Rig", "ShadowSpec", "SkySpec",
    "anchor_lights", "ao_distance_scale", "day_rig", "ground_light", "night_fill_linear",
    "night_ground_light",
    "fill_linear", "floored_fill_linear", "fog_color", "fog_of_horizon", "fog_depth_cm", "fog_linear", "linear_to_srgb_hex", "look_for", "mix_linear",
    "mix_rig", "moon_key_share", "moon_travel_scene", "night_anchor_sun", "night_sky_for", "spike_night_light", "spike_night_look", "normalise_quality", "normalise_sky_model", "scale_linear",
    "sky_is_stale",
    "sky_must_build_now", "sky_phase", "sky_separation_deg", "twilight_fill", "twilight_fill_share", "twilight_fraction",
    "twilight_mix", "twilight_rig",
]

# ── the rig ──────────────────────────────────────────────────────────────────

#: Below this geometric sun elevation it is night — the 2D shadow overlay's own
#: threshold, so 2D and 3D never disagree about whether the sun is up.
NIGHT_BELOW_DEG: Final = MIN_SUN_ELEVATION_DEG
#: Where civil twilight ends: from ``NIGHT_BELOW_DEG`` down to here the day's last
#: rig (the low sun) fades into the night rig — a ramp, not a switch (L1.4 fix round
#: 1: the switch at 0.5° dropped the frame from luma 77 to 37 within 90 s of plan
#: time and drew all of civil twilight as full night). Below it, night.
TWILIGHT_DEG: Final = -6.0
#: The golden anchor, and where the noon rig begins (it holds above).
GOLDEN_DEG: Final = 6.0
NOON_DEG: Final = 30.0

#: ONE albedo for the endless meadow and for plan ground no item covers (the linear
#: mean of ``resources/textures/grass.png``, hue 104°). Night comes from the light
#: and the exposure, never from a darker albedo: the L0 board's per-mood meadow
#: colours made the plan glow as an island at night (5.6x its surround). Nor from the
#: weather (#798): the rain's darkening and the snow are the ground's ONE tint and cover
#: (``AtmosphereSpec``), applied by ``ground.frag`` to the meadow and the tiles alike.
MEADOW_ALBEDO: Final = "#487f34"
#: #888: the TURF's colour in 3D — the meadow, the plan's open ground and a planned lawn
#: (``ui/view3d/snapshot._seasonal_fill``, ``ground.frag`` by its open share) — keeps this
#: share of its chroma around its own luminance, in linear light (``turf_tone_linear``).
#: The canvas's lawn fill (100, 180, 60) and the grass picture's mean (``MEADOW_ALBEDO``)
#: are a map's swatches: lit by a noon sun across a field of view they read neon lime
#: (lawn S 0.64-0.70, meadow 0.65 at noon against the plan's own crowns 0.51-0.58) and the
#: lime meadow met the grey-blue haze in a hue seam (CIE76 48-51 at the noon horizon).
#: Hue and luminance stay the 2D table's (hue +3°, within the 10° gate); the owner asked
#: for both to be toned (#888).
TURF_CHROMA: Final = 0.82


def turf_tone_linear(rgb_linear: object) -> np.ndarray:
    """``rgb_linear`` (linear rgb) as turf (#888): ``TURF_CHROMA`` of its chroma around
    its own Rec.709 luminance — the hue and the light it reflects stay."""
    colour = np.asarray(rgb_linear, dtype=np.float64)[..., :3]
    luma = colour @ np.array((0.2126, 0.7152, 0.0722))
    turf: np.ndarray = np.clip(luma[..., None] + TURF_CHROMA * (colour - luma[..., None]), 0.0, None)
    return turf


#: #798: the meadow's surface by preset (``PresetSpec.meadow_surface``): its flat colour,
#: the grass texture, or the grass with its slow variation.
MEADOW_FLAT, MEADOW_GRASS, MEADOW_GRASS_VARIED = 0, 1, 2
#: #798, THE OWNER'S CALL: the plan's OPEN ground (no item covers it) takes the meadow's
#: grass too — one surface inside and outside the plan, so the plan rectangle is no
#: "football pitch" and its edge no step. False: open plan ground keeps the flat meadow
#: colour (the L0 answer "an honest 'no lawn here'") and only the meadow outside is grass.
OPEN_GROUND_GRASS: Final = True
#: Fog = sky horizon x probe exposure x this factor, in LINEAR light. The skybox is
#: drawn x probe exposure and the fog is not; "horizon x 0.6" still sat 20-26 luma
#: over the sky row above the horizon, x probe x 0.8 measured -0.7 / -0.5 / +1.4
#: (golden hour, morning, walk; high — spike).
FOG_OF_HORIZON: Final = 0.8
#: The same at full night, mixed in by the rig's own smoothstep (``twilight_mix``): #806's
#: brighter night sky left one factor's fog at 0.86 of its horizon, a 4.41-luma step at
#: the render tier's 640x360 against its 3.6 gate (3D review of the 3D backlog package,
#: P1; master's 0.79 read 2.76). By day the fog is unchanged.
NIGHT_FOG_OF_HORIZON: Final = 0.88
#: The flat fill that stands in for the sky's light where no sky texture lights the
#: view is HALF the sky's mean radiance: at full strength the compatibility mode
#: read +22 luma brighter than the GPU's sky-lit frame at golden hour, sunset and in
#: the walk (the sky lights a surface from one hemisphere, a flat ambient from all
#: directions). L1.4 fix round 1.
FILL_OF_SKY: Final = 0.5
#: Amplitude of the foliage and grass sway, in the shaders' units (spike); a plant's sway
#: is a share of its height times the look's strength over this (#800, ``wind.py``).
WIND_STRENGTH: Final = 2.5
#: Qt's ambient occlusion bias (cm) in every look, the floor under a weather's (#805):
#: the pass's normal faces the camera, so a FLAT surface seen at a slant occludes itself
#: in bands - diagonal stripes across every micro-leaf from Medium up (the "acne" of
#: the 3D survey: neither the shadow bias nor the map changes them, AO off removes them).
#: 1 cm: the stripes on a backlit crown -44 % (AO off -50 %), a box caster's contact as
#: before (0.0223 -> 0.0214 on its lit foot, High), open ground's self-occlusion
#: 16.9 -> 11.4 levels; 2 cm halved the contact. #887 raised it to 1.4 cm for grazing
#: fascia/plaster rings; #1012 returned it to 1.0 cm because the owner's matched
#: comparison saw no visible fascia difference and 1.4 disturbed the near shadow edge's
#: luma tracer in motion. ADR-059 addendum (#800, #805, #1012).
AO_FLAT_BIAS_CM: Final = 1.0
#: #806: the night's key light is the MOON OF THE PLAN'S OWN DATE (``core/lunar``, carried
#: as ``SunState.moon``) — where it stands, through the sun's one ``scene_azimuth`` rule,
#: and as bright as its phase. (L0-L7 lit every night with a fixed moon 38° high in the
#: south of the plan frame, turned by no north angle and mirrored for no hemisphere.)
#: Its light fades in as it rises: nothing at the horizon, full from this elevation — so
#: the key never changes direction while it is lit (moonrise and moonset are ramps).
MOON_RISE_FADE_DEG: Final = 5.0
#: #806: the key light of a FULL moon (illuminated fraction 1, risen), in the rig's units.
#: The night rig's own 0.32 (``NIGHT.sun_brightness``, the spike's fixed moon) made the
#: night "day for night": a high full moon lit the garden 2.5x brighter than the low sun
#: at sunset, and the meadow read brighter than the sky (the 3D survey: meadow
#: (25, 47, 28) under a (15, 26, 28) sky). 0.05: through the board's night camera every
#: night of ``--night`` keeps its open meadow at 0.21-0.59 of the sky's luma (before:
#: 1.5-2.5x), and the year's highest full moon over Berlin lights the garden less than the
#: low sun at sunset, so twilight falls into its night (ADR-059 addendum, #806).
FULL_MOON_BRIGHTNESS: Final = 0.05
#: #806: a moonlit sky is brighter than a moonless one — the sky's drawn light and its
#: light probe (``MoodSpec.probe_exposure``, a live value: no sky rebuild) gain this share
#: per unit of ``moon_key_share``. It keeps the meadow under the sky with the moon up.
MOONLIT_SKY_GAIN: Final = 1.0
#: #806: the night sky's own light (moonless: starlight and airglow) over the spike's,
#: as a share of ``NIGHT.probe_exposure`` — the floor that keeps a new-moon night
#: readable, the sky above the meadow, and twilight's fall into it even.
NIGHT_SKY_LIFT: Final = 1.0
#: #806: the night sky's own light (``NIGHT_SKY_LIFT``, the moonlit gain) comes in by this
#: power of the twilight mix — at the very end of twilight, where it is all the sky there
#: is. Mixed in like the rig, it multiplied the still-bright twilight sky and the garden
#: brightened by up to 1.2 % a 0.05° step under a high full moon.
NIGHT_SKY_LATE: Final = 6.0
#: The procedural sky is never asked for a sun further below the horizon than the end
#: of civil twilight: through twilight its colours follow the elevation (one rebuild
#: per degree); the night sky does not.
SKY_MIN_ELEVATION_DEG: Final = TWILIGHT_DEG

#: The two sky models (module docstring). ``PAINTED`` is the default and the
#: fallback: the sky every look of L1–L5 was judged on.
PAINTED: Final = "painted"
ATMOSPHERE: Final = "atmosphere"
SKY_MODELS: Final = (PAINTED, ATMOSPHERE)
#: The atmosphere fades in over this band above the horizon; at and below it the
#: painted sky shows, so the fog meets the same horizon in either model (the fog is
#: calibrated on the painted horizon: ``FOG_OF_HORIZON``) and in every direction.
ATMOSPHERE_HAZE_DEG: Final = 6.0
#: #895: TOWARD a sun under 6° (fading out by 15°; not under a closed deck) the band is
#: this narrow: across the full band the painted horizon cut the atmosphere's glow round
#: the disc from below, and the sky toward the sun fell 24-26 luma from 3.5° down to 0.5°
#: — a dark band under every sunset. At 0° the painted sky still shows, as everywhere.
ATMOSPHERE_SUNWARD_HAZE_DEG: Final = 1.0
#: #895: a closed deck's soft patches (``atmosphere.frag``): the brightness of the deck
#: swings by 2 x this x its own cloud noise around a mean of 1 (a full cover saturated the
#: noise into one featureless grey: luma std 0.6-1.5 at 18-28° up, the board's
#: ``sky_structure``; at 0.2 the patches read 1.6-2.5, barely there under the tone curve's
#: shoulder).
ATMOSPHERE_DECK_STRUCTURE: Final = 0.45
#: The volumetric clouds' scattered light relative to the clear sky's, both under the
#: clear sky's gain at the actual sun (the example's 1 saturates a full cover to white):
#: a full overcast lights the ground at noon as the painted Overcast does (calibrated,
#: L7 — see the ADR-048 addendum). The deck's forward scattering fades with the cover in
#: ``atmosphere.frag`` (a thick deck diffuses): without that a cloudy sunset read 0.96-1.0
#: of noon and a bright band ran round the horizon under the deck (3D reviews of L7).
ATMOSPHERE_CLOUD_GAIN: Final = 0.064
#: Separate clouds' light on top, x (1 - cover)^2: that gain was calibrated on a full deck,
#: and at Partly cloudy's 0.4 it read as dark smoke at noon. 4.2 is x 2.5 at 0.4, x 1 at
#: Overcast and Rain, x 1.09 at Snow (3D review of the owner's Partly cloudy).
ATMOSPHERE_THIN_CLOUD_LIFT: Final = 4.2
#: A cloud DECK's light on top of ``ATMOSPHERE_CLOUD_GAIN`` x the gain (#719,
#: ``quick3d.look.deck_anchor``): at and below the 6° haze band the painted sky shows, and
#: nothing tied the deck's level to it — the deck read 11-14 luma under the painted haze
#: band from noon down to a 6° sun, 37-45 at sunset. Measured in the frame (two renders per
#: sun at known factors; PF-L3D-23) so that under a full Overcast the deck 10° up, over the
#: azimuth, reads the painted sky's luminance there. By day the factor is one LEVEL, taken
#: as far as the deck is closed (cover 0.5 -> 1, as the disc's ``sunAlpha``: Snow's 0.85 is
#: 0.7 closed, and read 1.02-1.05 of the painted sky with it) ...
ATMOSPHERE_DECK_LEVEL: Final = 1.48
#: ... and toward sunset a SHAPE per sun elevation (degrees, factor; 1 by day, interpolated
#: in log space, held beyond the rows) that every deck takes in full — every weather of a
#: cloud of 0.5 or more, the overcast mood's own boundary (``weather.mood_of``): the
#: example lights its clouds by its sun through an airmass from the ground, which dies
#: faster than the painted sky dims (the deck fell to 0.29 of its noon luminance at a 0°
#: sun, the painted sky to 0.6), then the clear sky's gain lifts it again in twilight.
#: Partly cloudy's 0.4 takes neither: its clouds keep the light the owner accepted.
ATMOSPHERE_DECK_SUNSET: Final = (
    (-5.0, 0.547), (-4.0, 0.527), (-3.0, 0.723), (-2.0, 1.169), (-1.0, 1.709), (0.0, 2.081),
    (0.5, 1.574), (1.0, 1.378), (2.0, 1.169), (3.0, 1.074), (6.0, 1.0))
#: The atmosphere's sun disc × this, over the painted disc's colour and energy. The
#: painted disc stands two to three times above the sky around it; the atmosphere's
#: aerosol halo, after the gain, is about as bright as the painted disc — at × 1 the disc
#: read (240, 239, 237) under a horizon glow of (248, 244, 230), and the board's sky probe
#: found the glow, 9° below the sun (L7). Its solid angle is too small to move the light.
#: The disc's CORE only (inside 1.5°): its glow keeps the painted disc's energy, or a
#: sunset disc clipped white (3D review).
ATMOSPHERE_DISC_ENERGY: Final = 4.0


def normalise_sky_model(value: object, default: str = PAINTED) -> str:
    """A stored sky-model choice as one of ``SKY_MODELS`` (anything else: ``default``)."""
    text = str(value).strip().lower() if isinstance(value, str) else ""
    return text if text in SKY_MODELS else default


@dataclass(frozen=True, slots=True)
class Rig:
    """One anchor of the rig: the key light, the sky, the exposures."""

    sun_color: str
    sun_brightness: float
    sky_top: str
    sky_horizon: str
    sun_disc: str
    exposure: float
    probe_exposure: float


#: Noon, at and above 30°. Exposure 0.85: 0.92 clipped a channel on 4.6 % of noon_low
#: (the sun-lit roof at R 254); 0.85: 0.26 %, lawn luma 163 -> 158.
NOON: Final = Rig("#fff1dc", 1.9, "#3f78c9", "#cfe2f2", "#fff0d8", 0.85, 0.55)
#: Golden, at 6°. Brightness 1.9, the noon value: 2.1 put a 2.03 sun into the 14°
#: December noon and clipped the roof (1.56 % of the frame). The golden mood is its
#: exposure and its colour — a low sun crosses more air, it is never brighter.
GOLDEN: Final = Rig("#ffb878", 1.9, "#4f7fc8", "#f4d2a6", "#ffd09a", 1.15, 0.50)
#: Low sun, at 0.5°.
LOW_SUN: Final = Rig("#ff9655", 1.7, "#4a6fb0", "#f2b47c", "#ffb070", 1.25, 0.42)
#: Night, below 0.5°: moonlight ``#8ea4d6`` / 0.32, a dim sky, exposure 2.4.
NIGHT: Final = Rig("#8ea4d6", 0.32, "#070d22", "#1b2747", "#9fb2e0", 2.4, 0.35)
#: #806: the painted sky's horizon-to-top curve by day (Qt's default 0.09: the horizon
#: colour is a thin band) and at night. At eye level the 5-23° band is the sky a viewer
#: sees over the meadow; at the day curve it sat almost entirely on the zenith colour
#: (luma 12-17) and the open meadow (luma 8-23) outshone it on five of nine nights.
#: Spreading the horizon colour higher at night keeps the meadow below the sky's
#: luminance at eye level as well as in the survey view (ADR-059 addendum, 8.29).
PAINTED_SKY_CURVE: Final = 0.09
NIGHT_SKY_CURVE: Final = 0.45
#: The three day anchors with the elevation each sits at, low to high.
DAY: Final[tuple[tuple[float, Rig], ...]] = (
    (NIGHT_BELOW_DEG, LOW_SUN), (GOLDEN_DEG, GOLDEN), (NOON_DEG, NOON))


def linear_to_srgb_hex(rgb: object) -> str:
    """Linear rgb (clamped to 0..1) -> ``#rrggbb`` (IEC 61966-2-1), to 8 bits."""
    linear = np.clip(np.asarray(rgb, dtype=np.float64), 0.0, 1.0)
    encoded = np.where(linear <= 0.0031308, linear * 12.92,
                       1.055 * np.power(linear, 1.0 / 2.4) - 0.055)
    return "#" + "".join(f"{round(float(channel) * 255):02x}" for channel in encoded)


def _linear(color: str) -> np.ndarray:
    return srgb_to_linear(color).astype(np.float64)


def mix_linear(first: str, second: str, t: float) -> str:
    """``#rrggbb`` ``first`` -> ``second`` at ``t``, mixed in LINEAR light. The ends
    come back exactly (never through a round trip)."""
    if t <= 0.0:
        return first
    if t >= 1.0:
        return second
    low, high = _linear(first), _linear(second)
    return linear_to_srgb_hex(low + (high - low) * t)


#: The picture height whose screen-space ambient occlusion is the LOOK: every other size
#: scales the occlusion's world radius to keep that footprint (#733).
AO_REFERENCE_HEIGHT_PX: Final = 1080.0
#: The smallest scale a capture may ask for: at 4320 px the scale is exactly 0.25
#: (a 3.5 cm radius); this floor keeps an 8192 px picture (1.85 cm) from asking for less
#: than the occlusion can resolve.
AO_MIN_SCALE: Final = 0.25


def ao_distance_scale(picture_height_px: float) -> float:
    """The scale of ``SceneEnvironment.aoDistance`` for a picture this many pixels high.

    Qt's screen-space ambient occlusion samples a radius of scene units on a PIXEL grid,
    so the same radius covers more pixels - and darkens the garden more - the bigger the
    picture. Measured on the family garden at sunset (#733): a 4K capture's garden band
    read 4.3 luma darker than 1080p with AO on, 0.0 with it off, and a glow change moved
    nothing (the review's suspicion). Shrinking the world radius in proportion to the
    height keeps the occlusion's screen footprint - and so the look - the same. 1080p and
    smaller: 1.0 (1080p is the reference; a 720p video is left alone, not guessed at).
    """
    height = float(picture_height_px)
    if not math.isfinite(height) or height <= AO_REFERENCE_HEIGHT_PX:
        return 1.0
    return max(AO_MIN_SCALE, AO_REFERENCE_HEIGHT_PX / height)


def scale_linear(color: str, factor: float) -> str:
    """``#rrggbb`` scaled by ``factor`` in LINEAR light."""
    return linear_to_srgb_hex(_linear(color) * factor)


def fog_of_horizon(twilight: float = 0.0) -> float:
    """``FOG_OF_HORIZON`` by day, ``NIGHT_FOG_OF_HORIZON`` at full night (``twilight``
    1), between them by ``twilight_mix``."""
    t = min(max(float(twilight), 0.0), 1.0)
    return FOG_OF_HORIZON + (NIGHT_FOG_OF_HORIZON - FOG_OF_HORIZON) * twilight_mix(t)


def fog_linear(sky_horizon: str, probe_exposure: float,
               sky_energy: float = 1.0, twilight: float = 0.0) -> tuple[float, float, float]:
    """The fog that meets a sky at its horizon, in LINEAR rgb: the sky is DRAWN as its
    horizon colour x its own energy x the probe exposure, and the fog must be what
    is drawn (x ``FOG_OF_HORIZON``).

    ``sky_energy`` is 1 by day and 0.25 at night. The spike's formula had no energy
    in it, so its night fog was four times brighter than the night sky it met: a
    bright line along the whole horizon (a 10.5-luma cliff at high, 21.2 at low,
    L1.4 round 1 — ``ogp-lush-cinematic`` §7).

    Linear and not ``#rrggbb``: a night fog is a few thousandths in linear light,
    where 8 bits of sRGB are steps of a fifth — and where the engine's own
    linearisation of a colour property is far off the sRGB curve
    (``quick3d/look.py``: ``engine_srgb``)."""
    value = _linear(sky_horizon) * (probe_exposure * sky_energy * fog_of_horizon(twilight))
    return (float(value[0]), float(value[1]), float(value[2]))


def fog_color(sky_horizon: str, probe_exposure: float, sky_energy: float = 1.0,
              twilight: float = 0.0) -> str:
    """``fog_linear`` as ``#rrggbb`` — to read, to log, to compare; never to render."""
    return linear_to_srgb_hex(fog_linear(sky_horizon, probe_exposure, sky_energy, twilight))


#: The depth fog's distances (cm). L1 fixed them at 26 m and 160 m, which put a plan
#: framed from 80 m a third of the way into the fog — "I only see fog until I zoom
#: in" (owner, L4 manual pass). They follow the camera's distance to the point it
#: looks at: the fog begins ``FOG_NEAR_SHARE`` times that distance away, beyond the
#: plan the camera frames, and is full at ``FOG_FAR_SHARE`` times it — never nearer
#: than L1's (the close views keep their reviewed look) and full by
#: ``FOG_FAR_MAX_CM``, well inside the meadow's 2 km edge, which the camera's 3 km
#: far plane keeps in view (``Garden.qml``). Near that cap the fog begins at most ``FOG_NEAR_MAX_SHARE`` of
#: the way to it: a 100 x 60 m plan seen from three times its framing distance (403 m)
#: still lies in front of it.
FOG_NEAR_CM: Final = 2_600.0
FOG_FAR_CM: Final = 16_000.0
FOG_NEAR_SHARE: Final = 1.5
FOG_FAR_SHARE: Final = 6.0
FOG_FAR_MAX_CM: Final = 76_000.0
FOG_NEAR_MAX_SHARE: Final = 0.75


def fog_depth_cm(distance_cm: float) -> tuple[float, float]:
    """``(near, far)`` of the depth fog for a camera ``distance_cm`` from the point it
    looks at (the constants above); near is at most ``FOG_NEAR_MAX_SHARE`` of far."""
    if not math.isfinite(distance_cm) or distance_cm < 0.0:
        raise ValueError(f"a camera distance is a finite non-negative number, got {distance_cm!r}")
    far = min(FOG_FAR_MAX_CM, max(FOG_FAR_CM, FOG_FAR_SHARE * distance_cm))
    near = min(max(FOG_NEAR_CM, FOG_NEAR_SHARE * distance_cm), FOG_NEAR_MAX_SHARE * far)
    return near, far


def fill_linear(sky_top: str, sky_horizon: str, probe_exposure: float,
                sky_energy: float = 1.0) -> tuple[float, float, float]:
    """The flat fill that stands in for a sky's diffuse light where no sky texture
    lights the scene (the top-down truth view, the software fallback): the mean of
    the sky's top and horizon in linear light, x probe exposure x the sky's energy
    x ``FILL_OF_SKY``."""
    mean = ((_linear(sky_top) + _linear(sky_horizon)) / 2.0 * probe_exposure * sky_energy
            * FILL_OF_SKY)
    return (float(mean[0]), float(mean[1]), float(mean[2]))


def _ramp(elevation_deg: float) -> tuple[Rig, Rig, float]:
    """The two anchors ``elevation_deg`` lies between and how far (0..1), clamped."""
    (low_at, low), (mid_at, mid), (high_at, high) = DAY
    if elevation_deg < mid_at:
        t = (elevation_deg - low_at) / (mid_at - low_at)
        return low, mid, min(max(t, 0.0), 1.0)
    return mid, high, min((elevation_deg - mid_at) / (high_at - mid_at), 1.0)


def mix_rig(low: Rig, high: Rig, t: float) -> Rig:
    """Two rigs mixed at ``t`` (0..1, the ends exact): colours in linear light,
    exposure in stops, brightness and probe exposure linearly."""
    if t <= 0.0:
        return low
    if t >= 1.0:
        return high
    return Rig(
        sun_color=mix_linear(low.sun_color, high.sun_color, t),
        sun_brightness=low.sun_brightness + (high.sun_brightness - low.sun_brightness) * t,
        sky_top=mix_linear(low.sky_top, high.sky_top, t),
        sky_horizon=mix_linear(low.sky_horizon, high.sky_horizon, t),
        sun_disc=mix_linear(low.sun_disc, high.sun_disc, t),
        # in stops: 1.15 -> 0.85 is -0.44 EV, and a linear mix would spend it unevenly
        exposure=float(2.0 ** (math.log2(low.exposure) * (1.0 - t) + math.log2(high.exposure) * t)),
        probe_exposure=low.probe_exposure + (high.probe_exposure - low.probe_exposure) * t,
    )


def day_rig(elevation_deg: float) -> Rig:
    """The day rig at a sun elevation: an anchor exactly at its own elevation, a
    continuous mix in between, the noon rig above ``NOON_DEG``, the low-sun rig at
    and below ``NIGHT_BELOW_DEG`` (below it ``look_for`` takes ``twilight_rig``)."""
    low, high, t = _ramp(elevation_deg)
    return mix_rig(low, high, t)


def twilight_fraction(elevation_deg: float) -> float:
    """How far into the night a sun elevation is: 0 while the sun is up (at and above
    ``NIGHT_BELOW_DEG``), 1 at and below ``TWILIGHT_DEG``, linear in between."""
    if elevation_deg >= NIGHT_BELOW_DEG:
        return 0.0
    if elevation_deg <= TWILIGHT_DEG:
        return 1.0
    return (NIGHT_BELOW_DEG - elevation_deg) / (NIGHT_BELOW_DEG - TWILIGHT_DEG)


def twilight_rig(elevation_deg: float) -> Rig:
    """The rig of a sun under ``NIGHT_BELOW_DEG``: the low-sun rig mixed into the
    night rig by ``twilight_fraction`` (``mix_rig``: colours in linear light, exposure
    in stops) — and the key light is the moon (the sun is down, as the 2D shadows
    say), its brightness the night rig's times the fraction: no key, and no shadow,
    just under 0.5°, the full moon at −6°.

    #806: the fraction is mixed by ``twilight_mix`` (a smoothstep), not linearly: into
    the plan's own night, darker than the spike's, the day's share fell at the same rate
    to the very end and the garden dropped 13 % in the last 0.05° under an overcast.

    Colours in linear light, not in stops: in stops the sky faded faster than the
    moon came in, and the frame went DARKER than the night it ends in, then brighter
    again (mean luminance 0.116 at 0.6° -> 0.023 at −3/−4° -> 0.034 at −6°, bench_small,
    the golden-hour camera). Linearly the frame darkens all the way (0.116 -> 0.099 at
    0° -> 0.052 at −3° -> 0.034 at −6°); the sky band itself moves most in its last
    half degree, where the moon already carries the frame's light."""
    t = twilight_mix(twilight_fraction(elevation_deg))
    mixed = mix_rig(LOW_SUN, NIGHT, t)
    return Rig(mixed.sun_color, NIGHT.sun_brightness * t, mixed.sky_top, mixed.sky_horizon,
               mixed.sun_disc, mixed.exposure, mixed.probe_exposure)


def twilight_mix(fraction: float) -> float:
    """How much of the night rig a twilight ``fraction`` (``twilight_fraction``) mixes in
    (#806): a smoothstep — it leaves sunset and arrives at the night without a corner.
    Linearly, the day's share of the light fell at the same rate to the very end, and
    into the plan's own night (darker than the low sun, not the spike's bright fixed
    moon) the garden's light dropped 13 % in the last 0.05° above −6° under an overcast;
    the moon and the night sky's own light come in by the same mix, so the frame's light
    falls monotonically from the sunset into any night darker than it."""
    t = min(1.0, max(0.0, float(fraction)))
    return t * t * (3.0 - 2.0 * t)


def moon_travel_scene(sun: SunState) -> tuple[float, float, float] | None:
    """The unit vector the moonlight of ``sun``'s night travels along, scene frame
    (E, N, up) — minus ``SunState.moon_direction_scene`` (the compass bearing through
    the plan's north angle, as every sun surface) — or None while the moon is below the
    horizon, or there is none: then the night has no key light, only the sky (#806)."""
    moon, toward = sun.moon, sun.moon_direction_scene
    if moon is None or toward is None or not moon.is_up:
        return None
    return (-toward[0], -toward[1], -toward[2])


def moon_key_share(moon: MoonState | None) -> float:
    """How much of the night rig's full-moon key a moon gives, 0..1: its illuminated
    fraction (#806: the light follows the phase) times its rise fade (0 at the horizon,
    1 from ``MOON_RISE_FADE_DEG`` up). 0 without a moon or below the horizon."""
    if moon is None or not moon.is_up:
        return 0.0
    fade = min(1.0, moon.elevation_deg / MOON_RISE_FADE_DEG)
    return float(moon.illuminated_fraction) * fade * fade * (3.0 - 2.0 * fade)


# ── presets ──────────────────────────────────────────────────────────────────

PRESETS: Final = ("low", "medium", "high", "ultra")
AUTO: Final = "auto"
#: What the quality setting may hold.
QUALITY_CHOICES: Final = (AUTO, *PRESETS)
#: The presets ``AutoPreset`` moves between. Ultra is a choice a user makes: it adds
#: screen-space reflections and the largest shadow map for no gain in readability.
AUTO_LEVELS: Final = ("low", "medium", "high")


@dataclass(frozen=True, slots=True)
class PresetSpec:
    """What a preset costs — and nothing else. Measured values: ``ogp-3d-renderer`` §4."""

    name: str
    #: ``high`` (1024 texels), ``very_high`` (2048), ``ultra`` (4096).
    shadow_map_quality: str
    #: Cascade splits of the perspective view (the top-down truth view has none).
    shadow_cascades: int
    #: ``pcf4`` | ``pcf8`` | ``pcf16`` | ``pcf32``.
    soft_shadows: str
    #: 1024-texel maps at bias 5 left a sun-grazed roof acned and stair-stepped
    #: (33-40 % of the slope); 15 measured clean with the IoU gate unchanged. Low keeps
    #: 15 on its 2048 map. High and ultra: 10 — at the spike's 5 a sun-grazed LIT wall
    #: was hatched on Direct3D 11 (L1.4 round 2, RTX 4070, a wall at n.l 0.33: pixel
    #: noise 1.15 % of its luma and the face 3.7 luma darker; 8 and above: 0.18 %, the
    #: dither's own floor; a grazed top face needs 10 down to a 12-degree sun), with
    #: the shadow IoU unchanged (0.976 / 0.986 at 15 / 35 degrees).
    shadow_bias: float
    #: ``fxaa`` (a post effect, with specular anti-aliasing) | ``msaa``.
    antialiasing: str
    #: ``medium`` (2x) | ``high`` (4x) | ``very_high`` (8x) — MSAA's sample count.
    antialiasing_quality: str
    ambient_occlusion: bool
    ao_sample_rate: int
    glow: bool
    glow_high_quality: bool
    #: Screen-space reflections.
    reflections: bool
    #: Depth fog in the sky horizon's colour — at EVERY preset: without it low drew a
    #: one-row cliff where the meadow meets the sky (84.5 luma at golden hour).
    fog: bool = True
    #: Never: 0.08 overshot every thin lit edge into near-black dots (1,500-3,100
    #: isolated dark pixels per daytime frame), 0.03 is nearly as bad.
    sharpening: float = 0.0
    #: SSGI renders a black frame on Mesa llvmpipe: opt-in only, no preset turns it on.
    global_illumination: bool = False
    #: L4.5 (#388): a lawn's grass blades are drawn (they are built at every preset —
    #: a preset step changes no geometry — and shown from High up: they cost fill rate).
    lawn_blades: bool = False
    #: L4.5: how strongly the ground's shading follows its texture's luminance (detail
    #: normals derived from the baked ground itself, no new asset), 0 = flat.
    detail_normals: float = 0.0
    #: #798: the meadow's surface (``ground.frag``): ``MEADOW_FLAT`` its one colour,
    #: ``MEADOW_GRASS`` the canvas's grass texture, ``MEADOW_GRASS_VARIED`` the grass
    #: with its slow variation (``core/scene3d/meadow.py``).
    meadow_surface: int = MEADOW_GRASS_VARIED

    def __post_init__(self) -> None:
        if self.shadow_map_quality not in ("high", "very_high", "ultra"):
            raise ValueError(f"PresetSpec.shadow_map_quality: {self.shadow_map_quality!r}")
        if self.soft_shadows not in ("pcf4", "pcf8", "pcf16", "pcf32"):
            raise ValueError(f"PresetSpec.soft_shadows: {self.soft_shadows!r}")
        if self.antialiasing not in ("fxaa", "msaa"):
            raise ValueError(f"PresetSpec.antialiasing: {self.antialiasing!r}")
        if self.antialiasing_quality not in ("medium", "high", "very_high"):
            raise ValueError(f"PresetSpec.antialiasing_quality: {self.antialiasing_quality!r}")
        if not 0 <= self.shadow_cascades <= 3:
            raise ValueError(f"PresetSpec.shadow_cascades: {self.shadow_cascades!r}")
        if self.meadow_surface not in (MEADOW_FLAT, MEADOW_GRASS, MEADOW_GRASS_VARIED):
            raise ValueError(f"PresetSpec.meadow_surface: {self.meadow_surface!r}")


#: Low: a 2048 map with ONE cascade — Medium-sized without cascades stair-stepped and
#: acned the roof, and the 1024 map still cut ~25 px scallops of ~11 luma under the
#: ridge cap. 4x MSAA (L1.4 fix round 1, #529): FXAA let the picket fences alias into a
#: moiré — the fence's luma error against a 2x-supersampled render 20.0 (medium: 7.2) —
#: and 2x MSAA still 12.0, its dark-pixel share 18.8 % (medium 12.3 %); 4x: 6.2 and
#: 13.1 %. Its cost on the RTX 4070 (bench_large, a new frame's readback) is inside the
#: run-to-run spread (FXAA 23-28 ms, 4x 24-32 ms); on WARP 2x and 4x read 96-199 ms
#: against FXAA's 67-152 under a shared CPU. No ambient occlusion, no glow — fog stays.
#: Medium: the 2048 map too (it had 1024, smaller than low's): on bench_large it cost
#: +4 % of a WARP frame (183 -> 191 ms) and nothing measurable on the GPU (30-40 ms).
#: #798: Low draws the meadow's grass without its variation (``MEADOW_GRASS``): on the
#: software adapter (the compatibility mode, which is Low) the variation's value noise
#: cost 2.1 ms of a 960 x 540 frame (38 -> 41 ms; the grass's two fetches 0.4 ms more), on
#: the RTX 4070 no difference stood out of a shared GPU's noise. The flat share of the
#: family garden's default framing at Low: 0.125 with the variation, 0.135 without.
#: The ground's detail-normal strength from Medium up (L4.5). North-up with it is the
#: render tier's G2 gate (``test_scene3d_ground_render.py``, High preset); the board's
#: ``--edge`` and ``--orient`` probes render bare ground and do not run it. 3.0: the
#: owner's choice from walk-height views of gravel, earth and paving at 1.0 and 3.0
#: (L4's second manual pass, ADR-065); ``ground.frag`` clamps the slope either way.
DETAIL_NORMALS: Final = 3.0
PRESET_SPECS: Final[Mapping[str, PresetSpec]] = MappingProxyType({
    "low": PresetSpec("low", "very_high", 1, "pcf4", 15.0, "msaa", "high", False, 2, False,
                      False, False, meadow_surface=MEADOW_GRASS),
    "medium": PresetSpec("medium", "very_high", 1, "pcf8", 15.0, "msaa", "high", True, 2, True,
                         False, False, detail_normals=DETAIL_NORMALS),
    "high": PresetSpec("high", "very_high", 2, "pcf16", 10.0, "msaa", "high", True, 3, True,
                       False, False, lawn_blades=True, detail_normals=DETAIL_NORMALS),
    "ultra": PresetSpec("ultra", "ultra", 3, "pcf32", 10.0, "msaa", "very_high", True, 4, True,
                        True, True, lawn_blades=True, detail_normals=DETAIL_NORMALS),
})


def normalise_quality(value: object, default: str = AUTO) -> str:
    """A stored quality choice as one of ``QUALITY_CHOICES`` (anything else: ``default``)."""
    text = str(value).strip().lower() if isinstance(value, str) else ""
    return text if text in QUALITY_CHOICES else default


# ── the look ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class SkySpec:
    """The inputs of ONE procedural sky texture. Two equal specs are the same sky."""

    #: Where the sky draws its sun (the plan's sun, elevation floored at
    #: ``SKY_MIN_ELEVATION_DEG``). Truth: the disc sits at the sun's bearing in
    #: the plan frame (compass + plan north, #663).
    sun_elevation_deg: float
    sun_azimuth_deg: float
    top: str
    horizon: str
    sun_disc: str
    #: The far end of the ground hemisphere; its horizon end is ``horizon``.
    ground_bottom: str
    sky_energy: float
    #: The sky's own energy, by day AND at night, with ``ground_curve`` 0.1: the sliver
    #: of ground hemisphere under a far-clipped meadow is drawn at the sky's horizon
    #: colour, so at any other energy it is a line. By day the spike measured 0.9 / 0.02
    #: as a 1-3 px dark line (dip 9-10 luma -> 0.1-0.2 at 1.0 / 0.1). At night the
    #: spike's 0.15 under a sky at 0.25 left the same line (L1.4 round 5, bench_small
    #: at eye height, 960 x 540: dip 2.07 / 1.04 luma at low / high -> 0.01 / 0.12;
    #: the fog step 2.51 / 2.50 -> 2.75 / 2.80; night luminance +0.2 %).
    ground_energy: float
    #: NEVER 0: Qt's procedural sky draws energy 0 as a BLACK disc with a dark halo (3D
    #: review of L5). A set sun is hidden by MATCHING the sky — the horizon's colour at
    #: ``sky_energy`` (``look_for``) — and a cloud hides a day's sun by its colour, its
    #: energy kept (``weather.apply_weather``). The phase is the sun's elevation
    #: (``sky_phase``), never this energy.
    sun_energy: float
    night: bool
    ground_curve: float = 0.1
    #: The procedural sky's horizon-to-top curve (``PAINTED_SKY_CURVE`` by day,
    #: ``NIGHT_SKY_CURVE`` at full night, mixed through twilight, #806).
    sky_curve: float = PAINTED_SKY_CURVE
    #: L5.2 (ADR-070): how overcast the weather paints this sky, 0 (clear) .. 1. A
    #: change of it is built at once, like a change of phase (``sky_must_build_now``).
    #: The atmosphere model (L7) also draws it as its volumetric clouds' coverage.
    cloud: float = 0.0
    #: How far into the night (``MoodSpec.twilight``): 0 while the sun is up, 1 at
    #: night. The atmosphere model fades out by it (L7); the painted sky ignores it.
    twilight: float = 0.0
    #: Which sky draws this spec (``SKY_MODELS``, L7). A change of it is built at once.
    model: str = PAINTED


@dataclass(frozen=True, slots=True)
class ShadowSpec:
    """The key light's shadow settings: the preset's cost, the mood's softness."""

    map_quality: str
    cascades: int
    soft_shadows: str
    bias: float
    #: How dark a shadow is, 0-100. Night 25 (day 82): the fixed moon grazes a wall
    #: at n.l ~ 0.2 and the map stair-stepped there at 40.
    factor: float
    #: The blur radius of the filter. Night 8 (day 2), for the same staircase.
    pcf_factor: float


@dataclass(frozen=True, slots=True)
class MoodSpec:
    """The part of a look that follows the sun alone (no preset in it)."""

    #: Full night: the sun at or below ``TWILIGHT_DEG``.
    night: bool
    sun_color: str
    sun_brightness: float
    exposure: float
    probe_exposure: float
    #: Colour saturation of the graded frame. Night 0.6: 0.85 measured MORE saturated
    #: than noon (0.550 vs 0.537) — a dimmed day, not a night.
    saturation: float
    contrast: float
    #: How far into the night (``twilight_fraction``): 0 while the sun is up, 1 at
    #: night; in between the key light is the fading-in moon and the sky draws no sun.
    twilight: float = 0.0


@dataclass(frozen=True, slots=True)
class AtmosphereSpec:
    """The living part of a look (Phase 17 L5, #389, ADR-070): the weather, the
    morning dew, the particles and the garden lights. Plain data, made by
    ``core/scene3d/weather.py`` (``living_look``) and mapped onto the scene by
    ``ui/view3d/quick3d/look.py``. ``CLEAR_STILL`` — what ``look_for`` gives — is a
    clear sky with nothing alive in it: a look of L1–L4 is exactly what it was.

    Colours named ``_linear`` are linear rgb; the rest are plain numbers. Nothing
    here is a truth: no field moves the sun, a shadow or a plant."""

    #: ``clear`` | ``partly_cloudy`` | ``overcast`` | ``rain`` | ``snow`` (``weather.WEATHERS``).
    weather: str = "clear"
    #: How overcast, 0..1 (also ``SkySpec.cloud``).
    cloud: float = 0.0
    #: The morning dew, 0..1 (``weather.dew_amount``) — for the mood and the mist.
    dew: float = 0.0
    #: How wet leaves, blades and the ground look, 0..1 (rain 1, dew up to 0.6).
    wetness: float = 0.0
    #: How much of the ground is under snow, 0..1 (the snow weather).
    snow_cover: float = 0.0
    #: The depth fog's distances x this (1: the camera's own, ``fog_depth_cm``).
    haze: float = 1.0
    #: The ground's (meadow, bare plan, baked tiles) multiplier, roughness and
    #: specular — ONE set for all of them, so the plan meets the meadow without a step.
    ground_tint_linear: tuple[float, float, float] = (1.0, 1.0, 1.0)
    ground_roughness: float = 1.0
    ground_specular: float = 0.15
    #: ``none`` | ``rain`` | ``snow``, and the share of the precipitation's particles
    #: drawn (0..1).
    precipitation: str = "none"
    precip_density: float = 0.0
    #: Where the wind carries rain, snow and leaves, cm/s in the scene frame (E, N).
    wind_drift_scene: tuple[float, float] = (0.0, 0.0)
    #: The light an unlit particle is drawn in (linear): the key light and the sky's,
    #: so rain is dark at night and a leaf warm at golden hour.
    particle_light_linear: tuple[float, float, float] = (1.0, 1.0, 1.0)
    #: How much of each kind of life shows, 0..1: falling leaves, butterflies (by day,
    #: dry), fireflies (summer evenings). WHICH plants have them is the plan's —
    #: ``core/scene3d/particles.ambient_emitters``; WHEN, this.
    leaves: float = 0.0
    butterflies: float = 0.0
    fireflies: float = 0.0
    #: The garden lights, 0 (off, by day) .. 1 (on at night): they come on with dusk.
    lamps: float = 0.0
    #: The ambient occlusion under this weather (#687): factors on the spike's strength
    #: (55) and reach (14) and Qt's bias in cm — 1, 1 and ``AO_FLAT_BIAS_CM`` when clear
    #: (#805). Whether there is occlusion at all stays the preset's
    #: (``PresetSpec.ambient_occlusion``).
    ao_strength_gain: float = 1.0
    ao_distance_gain: float = 1.0
    ao_bias_cm: float = AO_FLAT_BIAS_CM
    #: How much snow lies on a built part's TOPS (a roof, a bed's soil, a deck), 0..1
    #: (#687): smooth, they hold a full cover where the meadow still shows its grass.
    built_snow: float = 0.0


#: What every look of L1–L4 has: clear, dry and still.
CLEAR_STILL: Final = AtmosphereSpec()


@dataclass(frozen=True, slots=True)
class NightSkySpec:
    """The moon's disc and the stars drawn over the sky at night (#806) — plain data the
    engine package maps onto ``Garden.qml``'s night dome. Kept OUT of ``SkySpec``: a sky
    spec that changes rebuilds the sky texture, and the moon moves all night.

    Directions are unit vectors in the SCENE frame (E, N, up). ``moon_scene`` points at
    the moon (the key light's travel reversed, ``moon_travel_scene``); ``sun_scene`` at
    the sun, below the horizon at night — the disc's lit side faces it, so the phase and
    the tilt of the terminator are geometry, never a picture. ``star_axes``: where the
    celestial x (RA 0h on the equator), y (RA 6h) and z (the north pole) axes point in
    the scene frame at this sidereal time and latitude — the stars turn with the night.
    ``moon`` and ``stars``: how strongly each is drawn, 0..1 (night, cloud)."""

    moon_scene: tuple[float, float, float] = (0.0, 0.0, 1.0)
    sun_scene: tuple[float, float, float] = (0.0, 0.0, -1.0)
    moon_radius_deg: float = 0.259
    moon: float = 0.0
    stars: float = 0.0
    star_axes: tuple[tuple[float, float, float], tuple[float, float, float],
                     tuple[float, float, float]] = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0),
                                                    (0.0, 0.0, 1.0))


#: A sky without moon and stars: every day look, and a night without a place.
NO_NIGHT_SKY: Final = NightSkySpec()
#: #806: a bright moon outshines the faint stars: at full moon high in the sky this share
#: of the starlight is left.
MOON_STAR_WASH: Final = 0.6


def _star_axes(moon: MoonState, north_angle_deg: float) -> tuple[
        tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]:
    """The celestial axes (RA 0h, RA 6h on the equator; the north pole) in the scene frame
    at ``moon``'s sidereal time and latitude, turned by the plan's north angle exactly as
    ``core.solar.scene_azimuth`` turns a compass bearing."""
    phi = math.radians(moon.latitude_deg)
    turn = math.radians(north_angle_deg)
    axes = []
    for ra_deg, dec_deg in ((0.0, 0.0), (90.0, 0.0), (0.0, 90.0)):
        hour = math.radians(moon.local_sidereal_deg - ra_deg)
        dec = math.radians(dec_deg)
        up = math.sin(phi) * math.sin(dec) + math.cos(phi) * math.cos(dec) * math.cos(hour)
        north = math.cos(phi) * math.sin(dec) - math.sin(phi) * math.cos(dec) * math.cos(hour)
        east = -math.cos(dec) * math.sin(hour)
        axes.append((east * math.cos(turn) + north * math.sin(turn),
                     north * math.cos(turn) - east * math.sin(turn), up))
    return (axes[0], axes[1], axes[2])


def night_sky_for(sun: SunState, twilight: float) -> NightSkySpec:
    """The moon and the stars of ``sun``'s night (#806): ``NO_NIGHT_SKY`` without a moon
    (no place: no ephemeris) or while the sun is up. The disc comes with the night
    (``twilight``) and shows while any of it is above the horizon; the stars come with the
    night's square (later than the moon) and a bright moon high up washes part of them
    out (``MOON_STAR_WASH``)."""
    moon, toward = sun.moon, sun.moon_direction_scene
    if moon is None or toward is None or twilight <= 0.0:
        return NO_NIGHT_SKY
    disc = twilight if moon.elevation_deg > -moon.angular_radius_deg else 0.0
    stars = twilight * twilight * (1.0 - MOON_STAR_WASH * moon_key_share(moon))
    return NightSkySpec(moon_scene=toward, sun_scene=sun.direction_scene,
                        moon_radius_deg=float(moon.angular_radius_deg), moon=float(disc),
                        stars=float(stars), star_axes=_star_axes(moon, sun.north_angle_deg))


@dataclass(frozen=True, slots=True)
class LookSpec:
    """Everything about a frame that is art direction — plain, comparable data.

    Made by ``look_for``; mapped onto the engine's scene by
    ``ui/view3d/quick3d/look.py``. Colours are ``#rrggbb`` sRGB unless the name says
    ``_linear``: the three colours that are DERIVED in linear light — and can be
    very dark, at night — are kept there, at full precision.
    """

    preset: PresetSpec
    mood: MoodSpec
    sky: SkySpec
    shadow: ShadowSpec
    #: Depth fog: the sky horizon x the sky's energy x probe exposure x
    #: ``FOG_OF_HORIZON`` (``fog_linear``).
    fog_linear: tuple[float, float, float]
    #: Where NO sky texture lights the view (the top-down truth view, the software
    #: fallback): a flat fill that stands in for the sky's light …
    fill_linear: tuple[float, float, float]
    #: … and the plain background: the fog's colour, so that the fogged meadow
    #: meets it without a line.
    plain_sky_linear: tuple[float, float, float]
    #: The night's key light — the plan's own moon (#806, ``moon_travel_scene``) — travels
    #: along this (scene frame) while the sun is down and the moon is up. None while the
    #: sun is up (the key is the sun, whose direction is in no look) and while the moon is
    #: below the horizon (no key: the sky alone lights the night).
    moon_travel_scene: tuple[float, float, float] | None
    meadow_albedo: str = MEADOW_ALBEDO
    #: #798: the plan's open ground takes the meadow's grass (``OPEN_GROUND_GRASS``).
    open_ground_grass: bool = OPEN_GROUND_GRASS
    wind_strength: float = WIND_STRENGTH
    #: L5 (ADR-070): the weather, the dew, the particles and the garden lights of
    #: this look — ``core/scene3d/weather.py`` paints it (``living_look``);
    #: ``look_for`` leaves it clear and still. A LOOK, never a truth: nothing in it
    #: moves the sun or a shadow.
    atmosphere: AtmosphereSpec = CLEAR_STILL
    #: #806: the moon's disc and the stars over the sky (``night_sky_for``); none by day.
    night_sky: NightSkySpec = NO_NIGHT_SKY
    #: #802: the twilight fill, linear rgb — a flat ambient light that lights the garden
    #: (never the sky) where a sky texture lights the view, so that open ground never
    #: falls below the night it ends in (``twilight_fill``). Black from
    #: ``TWILIGHT_FILL_TOP_DEG`` up and at night: the sunset anchor and the night rig are
    #: untouched. No light of its own, no shadow, no direction.
    twilight_fill_linear: tuple[float, float, float] = (0.0, 0.0, 0.0)

    @property
    def night(self) -> bool:
        return self.mood.night

    @property
    def fog_color(self) -> str:
        """``fog_linear`` as ``#rrggbb`` (to read and to compare; the engine gets the
        linear value)."""
        return linear_to_srgb_hex(self.fog_linear)

    @property
    def fill_color(self) -> str:
        """``fill_linear`` as ``#rrggbb``."""
        return linear_to_srgb_hex(self.fill_linear)

    @property
    def plain_sky(self) -> str:
        """``plain_sky_linear`` as ``#rrggbb``."""
        return linear_to_srgb_hex(self.plain_sky_linear)


#: Saturation and contrast of the graded frame by day (spike).
_DAY_SATURATION: Final = 1.06
_NIGHT_SATURATION: Final = 0.6
_CONTRAST: Final = 1.04
_DAY_SHADOW: Final = (82.0, 2.0)     # factor, pcf factor
_NIGHT_SHADOW: Final = (25.0, 8.0)
_DAY_GROUND_BOTTOM: Final = "#3c4d2e"
_NIGHT_GROUND_BOTTOM: Final = "#0a0f14"
#: The night sky is drawn at a quarter of its energy (spike); twilight ramps 1 -> this.
NIGHT_SKY_ENERGY: Final = 0.25

# ── the twilight fill (#802) ─────────────────────────────────────────────────

#: The twilight fill's model of the light on the garden (``ground_light``): light is read
#: as the meadow reflects it (``MEADOW_ALBEDO`` x Rec.709 per channel, so a blue fill on
#: green ground counts for what it lights), the key at its height, the probe as a flat
#: light of ``PROBE_GROUND_GAIN`` x (probe exposure x the sky's energy x its TOP colour),
#: an ambient as ``AMBIENT_GROUND_GAIN`` x itself. The painted sky is its top colour
#: everywhere but a thin band at the horizon (its curve is 0.09), so its zenith is what the
#: probe's irradiance reads upward; an ambient reaches every face — shadowed, vertical,
#: under the crowns — which the probe and the moon light only where they face them.
#: Fitted on the family garden's default framing at dusk (Berlin, 21 June, high, painted):
#: 44 frames from 6° to −6°, half of them with a twilight fill, follow mean ground
#: luminance = 0.246 x light^1.074 within 1.85 % (rms of the log).
PROBE_GROUND_GAIN: Final = 1.15
AMBIENT_GROUND_GAIN: Final = 1.2
#: What the twilight fill holds the garden to (``twilight_fill``), in units of the
#: weather's night light. IN TWILIGHT a line through these (sun elevation, share) corners:
#: the night's own at the end of civil twilight, 1.035 at sunset, steeper at first (from
#: -6° to -3°) so the morning dew's nearer, dark fog cannot tip a dawn into a dip. BY DAY
#: (from sunset up) the ground keeps ``TWILIGHT_FILL_DAY_SHARE`` of its own fall: the
#: target is the sunset share plus that share of how far the look's own light lies above
#: the weather's sunset light.
TWILIGHT_FILL_TARGET: Final = ((TWILIGHT_DEG, 1.0), (-3.0, 1.02), (NIGHT_BELOW_DEG, 1.035))
#: Two cameras set it (family garden, 21 June; the measured frame responses, three
#: sweeps). On the default framing the ground at 4° is only 9 % above the night, so the
#: target ends at the night; on the board's golden-hour camera the fill lifts the ground
#: 1.12x as much while its fogged rows fall only 0.8x as fast, so a fill that made up the
#: whole fall (a flat target near the night) brightened that garden 14 % from 4° to 1°,
#: and one that made up 65 % still held it level. Keeping 40 % the clear fill begins where
#: the rig's own light is 1.40 of the night's — about 5.65°, under the sunset anchor
#: (5.89°: 1.44), which keeps its own light. Measured (family garden, bench_small and the
#: food forest; June, December and 60° N; both skies; clear, partly cloudy, overcast;
#: default framing and golden-hour camera, dusk and dawn): no 0.5° step of the garden's
#: light rises beyond the board's noise rule (0.2 %), though some views fall by only
#: 0.02 % a step. The small examples whose default framing is mostly open meadow
#: (balcony, raised bed) are lifted less than modelled and still rise by up to 1.2 % a
#: step in twilight (before: up to 140 % in all; PF-L3D-29).
TWILIGHT_FILL_DAY_SHARE: Final = 0.4
#: No fill from the golden anchor up, whatever the weather: the sunset shot is the rig's.
TWILIGHT_FILL_TOP_DEG: Final = GOLDEN_DEG
#: #953: minimum night ambient fill as a share of the clear night sky's linear top colour
#: (``NIGHT.sky_top``). Without it, faces turned away from the moon get only the
#: near-black night probe (~0.0002 linear) and render pure black (<= 3 per channel); #953
#: set 0.75x. #806: with the night lit by the plan's own moon (a new moon gives none) the
#: floor IS the readability of a moonless night: 4.5x keeps the December new moon's open
#: meadow at luma 4.4 under a 21.5 sky through the board's night camera, the lawn and the
#: house clearly readable (the first round, 1.25x: 0.9 at eye level - black), and a 62°
#: full moon's at 10.3 under 30.4.
NIGHT_FILL_SKY_SHARE: Final = 4.5
_NIGHT_FILL_CLOUD_DROP: Final = 0.40
_REC709_LUMINANCE: Final = np.array((0.2126, 0.7152, 0.0722))


def floored_fill_linear(fill: tuple[float, float, float],
                        look: LookSpec) -> tuple[float, float, float]:
    """The flat fill ``fill`` (``fill_linear`` of the look's own sky) with the night's
    readability floor added (``night_fill_linear``): the ambient where no sky texture
    lights the view (compatibility mode, the top-down truth view: ``Garden.qml``'s
    ``ambientColor``). Without it a software night read mean luma 3.5 against 52.5 on
    master — the floor reached only ``twilight_fill_linear``, the sky-lit view's (3D
    review of the 3D backlog package, P0). Unchanged while the sun is up."""
    floor = night_fill_linear(look)
    return (float(fill[0] + floor[0]), float(fill[1] + floor[1]), float(fill[2] + floor[2]))


def night_fill_linear(look: LookSpec) -> tuple[float, float, float]:
    """The minimum cool night ambient fill (linear rgb) for ``look`` (#953).

    Zero while the sun is up (``mood.twilight == 0``), ramping linearly through twilight
    to ``NIGHT_FILL_SKY_SHARE`` of ``NIGHT.sky_top`` (linear) at full night (dimmed
    slightly under cloud cover so a cloudy night stays darker than a clear one). At full
    night under clear weather it is collinear with ``look.sky.top``; during twilight it
    is bounded by the night sky's radiance so it never creates a mid-twilight bump."""
    t = float(look.mood.twilight)
    if t <= 0.0:
        return (0.0, 0.0, 0.0)
    # #806: by the same smoothstep as the rig (``twilight_mix``): linearly it rose while
    # the low sun had hardly begun to fade
    scale = NIGHT_FILL_SKY_SHARE * twilight_mix(t) * (1.0 - _NIGHT_FILL_CLOUD_DROP * float(look.sky.cloud))
    # Use the night sky's radiance level in the current sky's direction so twilight
    # stays strictly collinear with look.sky.top while never exceeding the night floor.
    night_top = _linear(NIGHT.sky_top)
    cur_top = _linear(look.sky.top)
    night_ref = _reflected(night_top)
    cur_ref = _reflected(cur_top)
    base = cur_top * (night_ref / cur_ref) if cur_ref > night_ref and cur_ref > 0.0 else cur_top
    rgb = base * scale
    return (float(rgb[0]), float(rgb[1]), float(rgb[2]))


def _reflected(linear: object) -> float:
    """Linear rgb light as the meadow reflects it: Rec.709 luminance of albedo x light."""
    return float(np.asarray(linear, dtype=np.float64) * _linear(MEADOW_ALBEDO) @ _REC709_LUMINANCE)


def ground_light(look: LookSpec, *, with_fill: bool = True) -> float:
    """The exposed light on open ground under ``look``, as the meadow reflects it — a
    MODEL of the engine's diffuse light on the garden, calibrated on its frames
    (``PROBE_GROUND_GAIN``), that decides the twilight fill and nothing else (#802).

    The key light at its height on flat ground (the sun at its elevation; once it is
    down, the night's moon at ITS elevation — none while the moon is down, #806), the
    sky's light through the probe and, with ``with_fill``, the look's own twilight fill
    (``AMBIENT_GROUND_GAIN``); all times the exposure."""
    mood, sky = look.mood, look.sky
    if look.moon_travel_scene is not None:
        rise = -look.moon_travel_scene[2]             # sin(moon elevation)
    elif mood.twilight > 0.0:
        rise = 0.0                                    # the sun is down and no moon is up
    else:
        rise = math.sin(math.radians(sky.sun_elevation_deg))
    key = _reflected(_linear(mood.sun_color)) * mood.sun_brightness * max(0.0, rise)
    probe = PROBE_GROUND_GAIN * mood.probe_exposure * sky.sky_energy * _reflected(_linear(sky.top))
    fill = AMBIENT_GROUND_GAIN * _reflected(look.twilight_fill_linear) if with_fill else 0.0
    return mood.exposure * (key + probe + fill)


def twilight_fill_share(elevation_deg: float) -> float:
    """The twilight line (``TWILIGHT_FILL_TARGET``) at a sun elevation, as a share of the
    night's light: 1 at and below ``TWILIGHT_DEG``, linear between the corners, the sunset
    share at and above ``NIGHT_BELOW_DEG``."""
    corners = TWILIGHT_FILL_TARGET
    if elevation_deg <= corners[0][0]:
        return corners[0][1]
    for (low_at, low), (high_at, high) in zip(corners, corners[1:], strict=False):
        if elevation_deg <= high_at:
            return low + (high - low) * (elevation_deg - low_at) / (high_at - low_at)
    return corners[-1][1]


def twilight_fill(look: LookSpec, night_light: float, sunset_light: float,
                  day_night_light: float | None = None) -> tuple[float, float, float]:
    """The twilight and night ambient fill of ``look`` (linear rgb), from its weather's
    anchors: ``night_light`` is ``ground_light`` of that weather's night look WITH its
    ``night_fill_linear`` floor (#953), and ``sunset_light`` is ``ground_light`` at
    ``NIGHT_BELOW_DEG`` (no fill). It starts from ``night_fill_linear(look)`` (black by
    day, cool moonlit floor at night) and adds sky-tinted fill wherever the look's own
    light falls short of the monotone twilight target — black from ``TWILIGHT_FILL_TOP_DEG``
    up.

    Why (#802, #953): the night rig is lit by its moon at exposure 2.4 while a 0.5° sun
    lights the ground from the sky alone (probe 0.42, exposure 1.25). Without a fill,
    twilight sank below the night it ends in (#802), and at night faces turned away from
    the moon dropped to pure black (#953). ``night_light`` is THIS night's (its own moon,
    #806: ``anchor_lights(sun)``), so twilight falls into the night it really ends in.

    ``day_night_light`` (#806): the night the DAY's fill is held to — from the golden
    anchor down to sunset (0.5°) the fill keeps #802's measured rule against the spike's
    night (``spike_night_light``), so every frame with the sun up is what it was; only
    twilight changes, falling evenly in stops from where that day ends to this night.
    None: ``night_light`` (the rule before #806)."""
    elevation = look.sky.sun_elevation_deg
    if elevation >= TWILIGHT_FILL_TOP_DEG:
        return (0.0, 0.0, 0.0)
    floor = night_fill_linear(look)
    natural = ground_light(replace(look, twilight_fill_linear=floor), with_fill=True)
    reference = night_light if day_night_light is None else day_night_light
    sunset = TWILIGHT_FILL_TARGET[-1][1] * reference
    if elevation >= NIGHT_BELOW_DEG:
        target = sunset + TWILIGHT_FILL_DAY_SHARE * (natural - sunset_light)
    else:
        target = twilight_fill_share(elevation) * night_light
        dusk = max(sunset, sunset_light)        # where the day's light ends at 0.5°
        if dusk > night_light > 0.0:
            # #806: a night DARKER than the day's end (the plan's own moon, not the
            # spike's bright fixed one): twilight falls evenly in stops from the day's
            # end to this night's - the rig alone dropped 13 % in the last 0.05° above
            # -6° under an overcast
            fall = (elevation - TWILIGHT_DEG) / (NIGHT_BELOW_DEG - TWILIGHT_DEG)
            target = max(target, night_light * (dusk / night_light) ** min(1.0, max(0.0, fall)))
    short = (target - natural) / look.mood.exposure
    colour = twilight_fill_colour(look)
    per_unit = AMBIENT_GROUND_GAIN * _reflected(colour)
    if short <= 0.0 or per_unit <= 0.0:
        return floor
    rgb = np.asarray(floor, dtype=np.float64) + colour * (short / per_unit)
    return (float(rgb[0]), float(rgb[1]), float(rgb[2]))


def twilight_fill_colour(look: LookSpec) -> np.ndarray:
    """The colour (linear rgb, not normalised) of the twilight fill's lift above the night
    floor (#895): the mean of the sky's TOP and HORIZON colours. In the sky top's colour
    alone (#802) the lift of a sunset was a blue light on green ground — the garden read
    teal (plan hue 113-132° where the frames before the fill read 66-100°); the light of a
    twilight sky comes from the whole dome, its warm horizon included. The lift's amount
    is the model's (``ground_light``: divided by what the meadow reflects of THIS colour),
    so the garden's light — and its monotone fall — is the same in either colour. The night
    floor (``night_fill_linear``) keeps the sky top's colour (#953)."""
    dome: np.ndarray = 0.5 * (_linear(look.sky.top) + _linear(look.sky.horizon))
    return dome


#: Where the anchors' looks are asked for: any sun at or below ``TWILIGHT_DEG`` is night;
#: sunset is ``NIGHT_BELOW_DEG``, the last elevation with the sun's key light.
_NIGHT_SUN: Final = SunState(elevation_deg=-30.0, azimuth_deg=0.0)
_SUNSET_SUN: Final = SunState(elevation_deg=NIGHT_BELOW_DEG, azimuth_deg=0.0)


def night_anchor_sun(sun: SunState) -> SunState:
    """The sun of ``sun``'s own night (#806): deep below the horizon, with ``sun``'s moon
    and north angle — what the twilight fill falls towards."""
    return replace(_NIGHT_SUN, north_angle_deg=sun.north_angle_deg, moon=sun.moon)


def look_for(sun: SunState, preset: str = "high") -> LookSpec:
    """The look of a frame under ``sun`` at ``preset`` (one of ``PRESETS``).

    Three phases. DAY while the sun is up (``sun.is_up``: at and above
    ``NIGHT_BELOW_DEG``, where the 2D shadows end): the day rig, the key light is the
    sun — and its DIRECTION is not in the look: the engine takes it from the
    ``SunState`` the pipeline sends, never from a look. TWILIGHT down to
    ``TWILIGHT_DEG``: the low-sun rig fades into the night rig (``twilight_rig``),
    the sky draws no sun, the key is the moon fading in. NIGHT below: the night rig.
    The moon is the plan's own (``sun.moon``, #806): where it stands, as bright as its
    phase, none while it is down; its disc and the stars are ``night_sky``.
    Where the garden would fall below the night's light, the twilight fill lifts the
    ground (``twilight_fill``, #802); at night a cool minimum floor keeps faces turned
    away from the moon from dropping to pure black (#953).
    """
    look = _rig_look(sun, preset)
    return replace(look, twilight_fill_linear=twilight_fill(look, *anchor_lights(sun),
                                                            spike_night_light()))


_SUNSET_LIGHT: list[float] = []


def anchor_lights(sun: SunState | None = None) -> tuple[float, float]:
    """``ground_light`` of the clear night look of ``sun``'s night (its own moon, #806;
    with its ``night_fill_linear`` floor) and of the clear look at sunset
    (``NIGHT_BELOW_DEG``, no fill): the clear twilight fill's anchors
    (``twilight_fill``). ``sun`` None: a night without a moon. The sunset is computed
    once; the night is one rig look and follows the moon."""
    if not _SUNSET_LIGHT:
        _SUNSET_LIGHT.append(ground_light(_rig_look(_SUNSET_SUN, "high"), with_fill=False))
    night_rig_look = _rig_look(_NIGHT_SUN if sun is None else night_anchor_sun(sun), "high")
    night_with_floor = replace(night_rig_look,
                               twilight_fill_linear=night_fill_linear(night_rig_look))
    return ground_light(night_with_floor, with_fill=True), _SUNSET_LIGHT[0]


#: #806: the night of the L0 spike's rig — its fixed full moon, 38° high (the key 0.32),
#: its sky's probe (0.35) and #953's floor (0.75x the sky top) — the night #802's day fill
#: was measured against. Kept as the DAY's reference (``twilight_fill``), so that no frame
#: with the sun up changes; no night is lit by it any more.
SPIKE_NIGHT_MOON: Final = MoonState(38.0, 165.0, 1.0)
SPIKE_NIGHT_FILL_SHARE: Final = 0.75
_SPIKE_NIGHT_LIGHT: list[float] = []


def spike_night_look(look: LookSpec) -> LookSpec:
    """``look`` — a night look of ``SPIKE_NIGHT_MOON`` (weathered or not) — with the spike
    rig's own key, probe and floor in place of the plan moon's (``spike_night_light``)."""
    floor = np.asarray(night_fill_linear(look)) * (SPIKE_NIGHT_FILL_SHARE / NIGHT_FILL_SKY_SHARE)
    base = _rig_look(night_anchor_sun(SunState(-30.0, 0.0, 0.0, SPIKE_NIGHT_MOON)), "high").mood
    mood = replace(look.mood,
                   sun_brightness=look.mood.sun_brightness * NIGHT.sun_brightness / base.sun_brightness,
                   probe_exposure=look.mood.probe_exposure * NIGHT.probe_exposure / base.probe_exposure)
    return replace(look, mood=mood, twilight_fill_linear=(float(floor[0]), float(floor[1]), float(floor[2])))


def spike_night_light() -> float:
    """``ground_light`` of the clear night of the spike's rig (``SPIKE_NIGHT_MOON``): the
    day fill's reference night (#806). Computed once."""
    if not _SPIKE_NIGHT_LIGHT:
        night = _rig_look(night_anchor_sun(SunState(-30.0, 0.0, 0.0, SPIKE_NIGHT_MOON)), "high")
        _SPIKE_NIGHT_LIGHT.append(ground_light(spike_night_look(night), with_fill=True))
    return _SPIKE_NIGHT_LIGHT[0]


def night_ground_light(sun: SunState | None = None) -> float:
    """``ground_light`` of the clear night look of ``sun``'s night (``anchor_lights``)."""
    return anchor_lights(sun)[0]


def _rig_look(sun: SunState, preset: str = "high") -> LookSpec:
    """``look_for`` without its twilight fill: the rig's own look (``look_for``)."""
    if preset not in PRESET_SPECS:
        raise ValueError(f"unknown preset {preset!r}; choose from {list(PRESETS)}")
    cost = PRESET_SPECS[preset]
    t = 0.0 if sun.is_up else twilight_fraction(sun.elevation_deg)
    sun_down = not sun.is_up
    night = t >= 1.0
    rig = twilight_rig(sun.elevation_deg) if sun_down else day_rig(sun.elevation_deg)
    # the sky dims by its energy (the ground hemisphere at the same energy:
    # ``SkySpec.ground_energy``); it draws a sun only while the sun is up. A set sun is
    # hidden by MATCHING the sky — the horizon's colour at the sky's own energy — never
    # by energy 0: Qt's procedural sky blends the disc and its falloff towards sun colour
    # x sun energy, so energy 0 drew a BLACK sun with a dark halo through twilight (3D
    # review of L5, round 4: luma 0 against a 173-182 sky at +0.4°, in every weather)
    sky_energy = 1.0 + (NIGHT_SKY_ENERGY - 1.0) * t
    sun_energy = sky_energy if sun_down else 1.0
    factor, pcf_factor = _NIGHT_SHADOW if sun_down else _DAY_SHADOW   # the moon's, from 0.5°
    mix = twilight_mix(t)
    if sun_down:
        # #806: the key is the plan's own moon, as bright as its phase; it comes in by the
        # rig's own smoothstep mix (``twilight_mix``: linearly in the night's fraction its
        # light rose faster than the low sun's fell, +0.9 % just below sunset), and the
        # night sky's own light comes in last (``NIGHT_SKY_LATE``)
        moon = moon_key_share(sun.moon)
        sky_mix = mix ** NIGHT_SKY_LATE
        rig = replace(rig, sun_brightness=FULL_MOON_BRIGHTNESS * moon * mix,
                      probe_exposure=rig.probe_exposure + NIGHT.probe_exposure
                      * (NIGHT_SKY_LIFT + MOONLIT_SKY_GAIN * moon) * sky_mix)
    key = rig.sun_brightness
    fog = fog_linear(rig.sky_horizon, rig.probe_exposure, sky_energy, t)
    look = LookSpec(
        preset=cost,
        mood=MoodSpec(night=night, sun_color=rig.sun_color, sun_brightness=key,
                      exposure=rig.exposure, probe_exposure=rig.probe_exposure,
                      saturation=_DAY_SATURATION + (_NIGHT_SATURATION - _DAY_SATURATION) * t,
                      contrast=_CONTRAST, twilight=t),
        sky=SkySpec(
            sun_elevation_deg=max(float(sun.elevation_deg), SKY_MIN_ELEVATION_DEG),
            sun_azimuth_deg=float(sun.scene_azimuth_deg) % 360.0,
            top=rig.sky_top, horizon=rig.sky_horizon,
            sun_disc=rig.sky_horizon if sun_down else rig.sun_disc,
            ground_bottom=mix_linear(_DAY_GROUND_BOTTOM, _NIGHT_GROUND_BOTTOM, t),
            sky_energy=sky_energy, ground_energy=sky_energy, sun_energy=sun_energy,
            night=night, twilight=t,
            sky_curve=PAINTED_SKY_CURVE + (NIGHT_SKY_CURVE - PAINTED_SKY_CURVE) * mix),
        shadow=ShadowSpec(cost.shadow_map_quality, cost.shadow_cascades, cost.soft_shadows,
                          cost.shadow_bias, factor, pcf_factor),
        fog_linear=fog,
        fill_linear=fill_linear(rig.sky_top, rig.sky_horizon, rig.probe_exposure, sky_energy),
        plain_sky_linear=fog,
        moon_travel_scene=moon_travel_scene(sun) if sun_down else None,
        night_sky=night_sky_for(sun, t) if sun_down else NO_NIGHT_SKY,
    )
    return replace(look, fill_linear=floored_fill_linear(look.fill_linear, look))


#: What a host shows before anyone hands it a look: the noon rig at ``high`` — the
#: one look L1.2 had. (The sun position in it is a placeholder for a sky nobody
#: builds: a sky is built only from a look made for a real sun.)
NEUTRAL_DAY: Final = look_for(SunState(elevation_deg=60.0, azimuth_deg=180.0), "high")


# ── when the sky has to follow the sun ───────────────────────────────────────

#: A sky texture is rebuilt when the sun moved this far from where the SHOWN sky
#: draws it (great-circle degrees). The light, the exposure and the fog follow every
#: instant; only the picture of the sky — and the light probe filtered from it —
#: lags, by at most this.
SKY_REBUILD_DEG: Final = 1.0
#: The RECORDING path's threshold (a tour's frame, ``LookController.settle_sky``): 0 is
#: EXACT — the sky is rebuilt whenever it differs from the one the frame's sun asks for
#: (#799). A day lapse moves the sun 0.5-0.7° a frame, so under the live 1° rule the
#: sky and its probe followed every second frame while the light and the exposure
#: followed every frame: at dawn the sky band jumped 10-16 luma on alternate frames
#: (zigzag RMS 3.86 luma). A lag under about 0.03° would be needed for 0.3, so a finer
#: threshold is no cheaper than exact. Each build costs 0.1-0.25 s of a recorded frame.
RECORDING_SKY_REBUILD_DEG: Final = 0.0


def sky_separation_deg(first: SkySpec, second: SkySpec) -> float:
    """Great-circle angle between the suns two skies draw, degrees."""
    a = sun_direction_scene(first.sun_elevation_deg, first.sun_azimuth_deg)
    b = sun_direction_scene(second.sun_elevation_deg, second.sun_azimuth_deg)
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return math.degrees(math.acos(min(1.0, max(-1.0, dot))))


def sky_phase(sky: SkySpec) -> str:
    """``"day"`` (the sun is up: the sky draws its disc — unless an overcast hides it),
    ``"twilight"`` (no sun; its colours still follow the sun's elevation) or
    ``"night"`` (the night sky, whatever the sun does). By the sun's ELEVATION, not by
    the disc's energy: an overcast day (L5.2) is still day."""
    if sky.night:
        return "night"
    return "day" if sky.sun_elevation_deg >= NIGHT_BELOW_DEG else "twilight"


def sky_must_build_now(shown: SkySpec | None, wanted: SkySpec) -> bool:
    """True when ``wanted`` is built at once, without waiting for the sun to rest: no
    sky yet, a change of phase (sunset, nightfall, dawn), of the weather's cloud
    (L5.2 — a picked weather must not wait for the sun) or of the sky model (L7)."""
    return (shown is None or sky_phase(shown) != sky_phase(wanted)
            or shown.cloud != wanted.cloud or shown.model != wanted.model)


def sky_is_stale(shown: SkySpec | None, wanted: SkySpec,
                 threshold_deg: float = SKY_REBUILD_DEG) -> bool:
    """True when the sky on screen must be rebuilt to show ``wanted``.

    No sky yet; the phase or the weather's cloud changed (``sky_must_build_now``:
    sunset at 0.5°, the end of civil twilight at −6°, and back, a new weather — the
    caller builds those at once); by day and in twilight, the sun moved
    ``threshold_deg`` or more (in twilight the sky draws no sun, but its colours
    follow the elevation: one rebuild per degree). A ``threshold_deg`` of 0 or less is
    EXACT (``RECORDING_SKY_REBUILD_DEG``, #799): any difference from ``wanted``
    rebuilds, the same sky never does. A night sky is never rebuilt for the sun's
    position.
    """
    if sky_must_build_now(shown, wanted):
        return True
    assert shown is not None
    if wanted.night:
        return False
    if threshold_deg <= 0.0:
        return shown != wanted
    return sky_separation_deg(shown, wanted) >= threshold_deg


# ── the auto preset ──────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class AutoPolicy:
    """The numbers of ``AutoPreset``. Frame times in seconds per frame."""

    #: Slower than this — under 27 frames a second — is too slow (the budget is 30;
    #: the kill criterion of ADR-048 is 20).
    slow_frame_s: float = 1.0 / 27.0
    #: Faster than this — 50 frames a second and more — has headroom for a step up.
    #: Between the two nothing happens: the dead band.
    fast_frame_s: float = 1.0 / 50.0
    #: A decision needs this much continuous data.
    window_s: float = 3.0
    #: No step UP sooner than this after any change of preset.
    hold_s: float = 10.0
    #: After a step down from a level, that level is not tried again before this
    #: long — doubled every time it fails again, up to ``max_retry_s``.
    retry_s: float = 300.0
    max_retry_s: float = 3600.0
    #: Longer than this without a presented frame is NO DATA (the display asleep, a
    #: stall) — never "slow": what was collected before it is dropped, and measuring
    #: starts again with the next frame.
    stall_s: float = 10.0
    #: A decision needs at least this many samples, and "slow" is their MEDIAN: one
    #: hitch (a plan load that holds the GUI thread for some seconds) decides nothing.
    min_samples: int = 3

    def __post_init__(self) -> None:
        if not 0.0 < self.fast_frame_s < self.slow_frame_s:
            raise ValueError("AutoPolicy needs 0 < fast_frame_s < slow_frame_s (a dead band)")
        if min(self.window_s, self.hold_s, self.retry_s, self.stall_s) <= 0.0:
            raise ValueError("AutoPolicy times must be positive")
        if self.min_samples < 1:
            raise ValueError("AutoPolicy.min_samples must be at least 1")


class AutoPreset:
    """Chooses among ``AUTO_LEVELS`` from presented-frame counts. A state machine,
    no clock of its own and no Qt: the caller feeds it.

    ``observe(now_s, frames_presented)`` — POLLED while the view draws
    continuously (an animation runs): the cumulative count of presented frames at
    ``now_s``. It returns the new preset when it steps, else None. ``pause()`` when
    continuous drawing ends (hidden, the animation stopped): what was collected is
    dropped, so that a still view is never read as a slow one.

    A SAMPLE runs from one poll that saw a new frame to the next one that did:
    its frame time is its seconds over its frames, so time without any frame is
    in no sample's denominator — it either ends as a (long) frame time or, past
    ``stall_s``, as a gap.

    Rules: a decision needs ``window_s`` of samples and ``min_samples`` of them.
    It steps DOWN when their median frame time is above ``slow_frame_s``. It steps
    UP when every one of them is below ``fast_frame_s``, ``hold_s`` has passed
    since the last change — or since the FIRST poll, so a new session never steps
    up before it has held a level that long — and the level above is not barred. A
    level it had to leave is barred for ``retry_s``, doubling each time. No data
    never moves it.

    The bars outlive a session: ``bars`` seeds them — ``{level: (remaining_s,
    next_retry_s)}``, the seconds still to wait from the first poll and how long
    the next bar on that level will be — and ``bars_at(now_s)`` hands them back in
    the same form for the caller to store. Without that, "high is too slow, medium
    is fine" stepped up and down once in every session.
    """

    def __init__(self, start: str = "medium", policy: AutoPolicy | None = None,
                 bars: Mapping[str, tuple[float, float]] | None = None) -> None:
        self._policy = policy if policy is not None else AutoPolicy()
        self._level = AUTO_LEVELS.index(start if start in AUTO_LEVELS else "medium")
        self._seen: tuple[float, int] | None = None    # the last poll: (time, count)
        self._open: tuple[float, int] | None = None    # where the open sample began
        self._window: list[tuple[float, int]] = []     # closed samples: (seconds, frames)
        self._changed_at: float | None = None          # set at the first poll
        self._barred_until: dict[int, float] = {}
        self._retry_s: dict[int, float] = {}
        #: The seeded bars, waiting for the first poll to give them a time base.
        self._seed: dict[int, tuple[float, float]] = {}
        for level, (remaining, retry) in (bars or {}).items():
            if level in AUTO_LEVELS and math.isfinite(remaining) and math.isfinite(retry):
                # a stored bar never reaches further than the longest retry: a
                # hand-edited 1e18, or a wall clock that jumped, would bar a level for good
                self._seed[AUTO_LEVELS.index(level)] = (
                    min(max(0.0, remaining), self._policy.max_retry_s),
                    min(max(retry, self._policy.retry_s), self._policy.max_retry_s))
        #: Every step so far, as ``(now_s, from, to)`` — a diagnostic.
        self.steps: list[tuple[float, str, str]] = []

    def bars_at(self, now_s: float) -> dict[str, tuple[float, float]]:
        """Every level that was left for being slow: ``(seconds still barred from
        now_s — 0 once the bar is over, next bar's length)``. The next bar's length
        is kept after a bar is over: a level that fails again waits longer."""
        out: dict[str, tuple[float, float]] = {}
        for index, retry in self._retry_s.items():
            until = self._barred_until.get(index, now_s)
            out[AUTO_LEVELS[index]] = (max(0.0, until - now_s), retry)
        for index, (remaining, retry) in self._seed.items():   # not polled yet
            out.setdefault(AUTO_LEVELS[index], (remaining, retry))
        return out

    @property
    def preset(self) -> str:
        return AUTO_LEVELS[self._level]

    @property
    def policy(self) -> AutoPolicy:
        return self._policy

    def pause(self) -> None:
        """Continuous drawing ended: drop the open sample and the window."""
        self._seen = self._open = None
        self._window.clear()

    def observe(self, now_s: float, frames_presented: int) -> str | None:
        policy = self._policy
        if self._changed_at is None:       # the first poll: the session's time base
            self._changed_at = now_s
            for index, (remaining, retry) in self._seed.items():
                self._barred_until[index] = now_s + remaining
                self._retry_s[index] = retry
            self._seed.clear()
        seen = self._seen
        if seen is None or now_s < seen[0] or frames_presented < seen[1]:
            # the first poll — or a clock or a counter that began again (a fresh host)
            self.pause()
            self._seen = (now_s, frames_presented)
            return None
        self._seen = (now_s, frames_presented)
        began = self._open
        if frames_presented == seen[1]:  # no frame since the last poll
            if began is not None and now_s - began[0] > policy.stall_s:
                self._open = None        # a stall: no data, and what came before it is stale
                self._window.clear()
            return None
        self._open = (now_s, frames_presented)
        if began is None:
            return None                  # the first frame after nothing: a sample begins here
        seconds, frames = now_s - began[0], frames_presented - began[1]
        if seconds > policy.stall_s:
            self._window.clear()         # a gap ended by this frame: not a frame time
            return None
        self._window.append((seconds, frames))
        covered = sum(row[0] for row in self._window)
        while len(self._window) > policy.min_samples and covered - self._window[0][0] >= policy.window_s:
            covered -= self._window.pop(0)[0]
        if covered < policy.window_s or len(self._window) < policy.min_samples:
            return None
        times = sorted(row[0] / row[1] for row in self._window)
        median = times[len(times) // 2]
        if median > policy.slow_frame_s and self._level > 0:
            return self._step(now_s, -1)
        top = len(AUTO_LEVELS) - 1
        if (times[-1] < policy.fast_frame_s and self._level < top
                and now_s - self._changed_at >= policy.hold_s
                and now_s >= self._barred_until.get(self._level + 1, -math.inf)):
            return self._step(now_s, +1)
        return None

    def _step(self, now_s: float, direction: int) -> str:
        policy = self._policy
        before = self._level
        if direction < 0:  # this level proved too slow: bar it, longer each time
            wait = min(self._retry_s.get(before, policy.retry_s), policy.max_retry_s)
            self._barred_until[before] = now_s + wait
            self._retry_s[before] = min(wait * 2.0, policy.max_retry_s)
        self._level = before + direction
        self._changed_at = now_s
        self._window.clear()
        self.steps.append((now_s, AUTO_LEVELS[before], AUTO_LEVELS[self._level]))
        return AUTO_LEVELS[self._level]
