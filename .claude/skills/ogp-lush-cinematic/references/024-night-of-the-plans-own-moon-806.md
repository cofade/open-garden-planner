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

**The eye-level sky band (owner decision 2026-12-10).** The painted sky's horizon-to-top
curve (`SkySpec.sky_curve`; `PAINTED_SKY_CURVE` 0.09 by day — Qt's default — and
`NIGHT_SKY_CURVE` 0.45 at full night, mixed by `twilight_mix(t)` and emitted as
`skyCurve`) spreads the horizon colour up the 5–23° band an eye-level viewer sees over the
meadow. At full night the zenith-only curve left that band at luma 12–17 while the meadow
read 8–23, so the meadow outshone the sky on five of nine nights (7 of 9 after #895's
turf grey). 0.35 was measured on a 640 × 360 board; at the render tier's 1280 × 720 the
June new moon's eye-level meadow read 1.01 of its sky (meadow 19.98, sky 19.82), so the
night curve is 0.45. With 0.45 at 1280 × 720 the eye-level sky band is 21.1–29.7 and the
meadow 7.8–24.0: every reference night's meadow is under its sky (ratio 0.37–0.95; the
June new moon is the highest at 0.95), while the survey camera stays under 0.75
(0.24–0.65), moonless December reads 5.52 (June 16.17), full high 12.00, stars 352–447
and the high full moon's star light 20 649 under the new moon's 35 000. The dusk sweep
(`--dusk`) stays monotone — frame, ground and default framing — at both presets: High's
sunset step 0.00568 inside the day ramp's largest 0.01869, Low's 0.00559 inside 0.01726;
the set-sun probe's worst dip −1.7 / −1.73 luma (bound 10). It is a look-only property: no
new pass, no geometry, no `.ogp` change.

**How to judge a night.** `render_beauty_board.py --night` (`NIGHT_CASES`). Decision 3
(meadow under sky) is read through the board's night camera (`survey`: the 3D survey's
view): the open meadow 0.24–0.65 of the sky's luma on every case (before 1.5–2.5x), and
through the eye-level camera (`horizon`): 0.37–0.95, every night under 1.0. A new-moon
night in December reads 5.52 (the darkest grass tint; #953's "black" is 3), in June 16.17.
Compare a night only with the same date and place: the moon is different every night.

**Known soft spots.** Moon shadows are faint: in `ground_light` the 4.5x floor (0.0036)
outweighs a 62° full moon's key (0.0027). Window glass and the greenhouse read pale blue
under the floor. Star crawl in camera motion was not measured (a 0.6 px Gaussian).
