## The night of the plan's own moon (#806) — the values, how to judge a night

The spike's night rig (§3's "Night" row: a fixed moon at 0.32 from az 165°, elev 38°) no
longer lights any night. §3's row stays as the spike's record; the PRODUCTION night is:

| What | Value | Where |
|---|---|---|
| Moon | the plan's own: `core/lunar` (Meeus ch. 47/48, topocentric), `SunState.moon`, plan frame by `scene_azimuth` | ADR-059 addendum (#806) |
| Key light | `FULL_MOON_BRIGHTNESS` 0.05 × illuminated fraction × rise fade (smoothstep, 0 at the horizon, 1 from 5°); none while the moon is down | `look.moon_key_share` |
| Night sky's own light | `NIGHT_SKY_LIFT` 1.0 (× `NIGHT.probe_exposure`), `MOONLIT_SKY_GAIN` 1.0 per unit of moon share, both in by `twilight_mix ** NIGHT_SKY_LATE` (6) | `look._rig_look` |
| Readability floor | `NIGHT_FILL_SKY_SHARE` 4.5 × `NIGHT.sky_top` (#953 had 0.75) | `look.night_fill_linear` |
| Twilight | rig mixed by `twilight_mix` (smoothstep); the fill falls evenly in stops from the day's end to THIS night; the DAY fill keeps #802's rule against the spike's night (`spike_night_light`): no frame with the sun up changed | `look.twilight_fill` |
| Disc and stars | `nightDome` (`nightsky.frag`): true radius, lit from the sun's direction, earthshine 0.015, maria, procedural stars turning with sidereal time; `MOON_STAR_WASH` 0.6 | `look.NightSkySpec` |
| Lit windows | `glass_lit` panes, emission `(0.55, 0.30, 0.11)` × `lampGlow` | `Garden.qml` `windowGlowLinear` |

**How to judge a night.** `render_beauty_board.py --night` (``NIGHT_CASES``). Decision 3
(meadow under sky) is read through the board's night camera (`survey`: the 3D survey's
view): the open meadow 0.21-0.59 of the sky's luma on every case (before 1.5-2.5x). At eye
level (`horizon`) the meadow is still brighter than the sky on five of nine nights — an
open owner/reviewer question, not a pass. A new-moon night in December reads 4.4 (the
darkest grass tint; #953's "black" is 3), in June 14.0. Compare a night only with the
same date and place: the moon is different every night.

**Known soft spots.** Moon shadows are faint: in `ground_light` the 4.5x floor (0.0036)
outweighs a 62° full moon's key (0.0027). Window glass and the greenhouse read pale blue
under the floor. Star crawl in camera motion was not measured (a 0.6 px Gaussian).
