# The opening view, turf, the kettle and the bark; the weather's sky and the twilight's colour (#888, #895)

Decisions and evidence: ADR-059 addendum "the opening view, the turf, the kettle and the
bark (#888)" and ADR-059 addendum "the weather's sky, the twilight's colour and the
falling leaves (#895)"; concept §8.29.17; lessons PF-L3D-50 … PF-L3D-53. Measured on the
family garden, the balcony, the raised bed and the board's bench plan (High, Direct3D 11).

## #888 — values

| Value | Where | Why |
|---|---|---|
| the opening view keeps 97 % of the plan's GROUND in view, as close as that allows | `camera.OPENING_PLAN_SHOWN`, `opening_pose` | `frame_pose` fitted every corner of the box to the tallest thing with an 8 % margin: the plan was 7.3-34.5 % of a 16:9 picture (balcony 9.0 %); now 39.3-65.1 % (1:1: 14-33 %; a portrait pane stays narrow, 4.5-10.9 %) |
| an eye over the plan 50 cm above its tallest thing | `OPENING_EYE_CLEARANCE_CM` | no camera inside a crown; on the 13 examples no eye comes within 1.5 m of an item below its top |
| turf: 82 % of the chroma around the luminance, linear light | `look.TURF_CHROMA`, `turf_tone_linear`; `ground.frag` by the open share, `snapshot._seasonal_fill` for a LAWN | the canvas's lawn swatch (100, 180, 60) and the grass picture's mean are a map's colours: at noon lawn S 0.64-0.70, meadow 0.65 against the plan's crowns 0.51-0.58; the albedo now S 0.49 / 0.45, hue +3° |
| a curved lathe profile with smooth normals, the rim hard | `lathe(smooth_deg=30)`, the kettle 12 rings a quarter, 48 round | facet bands: 11.25° from ring to ring; now 0°, 906 -> 2,490 triangles |
| a plant's wood is bark: 0.92 / 0.10 | `materials.BARK_SURFACE` | §4's bark range; the default 0.78 / 0.35 mirrored the sky |

What did NOT change, and why:

- **The birch's grey-blue** is its white bark in its own crown's shade at noon, lit by the
  sky: hue 65-67°, S 0.02, 45 % of the trunk's pixels lean blue — the matte bark moved
  that by 0.6 points. A birch needs its dark lenticels to read as a birch, and they need a
  2D source first.
- **Leaf size.** Halving the LOD0 leaf at the same coverage is four times the leaves: the
  cherry with its flower cloud would reach 30,834 triangles against the 25,000 budget.
- **The meadow's far brightening.** At eye level the meadow 1-3° under the horizon reads
  lighter than at the camera's feet (160 / 231 / 111 against 116 / 190 / 71 at noon, flat
  ground): an ADDITIVE, nearly grey +44 / +41 / +40 — the ground's own grazing sheen
  (roughness 1.0, specular 0.15, the meadow's values since L1.4), not ambient occlusion
  (Low, without it: +27 / +24 / +26), not relief (flat ground), not the shadow map (its factor at 0)
  and not the fog (the sky alone lights it 38 -> 44 -> 65 green). On a lime albedo that
  sheen is a lighter lime under a grey-blue sky: the hue seam. The turf tone narrows it;
  the sheen stays (a real lawn has it at a grazing view).

## How to judge them

- The opening view: the share of the picture that is the plan's ground is geometry
  (`tests/unit/test_scene3d_camera.py::_plan_share_of_picture`); Read the balcony's and
  the family garden's opening frames — a shaded deck lit by the twilight fill brightens
  a plan-heavy view by day (see #895 below).
- Turf: hue within 10° of the 2D table, S at or under the plan's own foliage at noon, the
  plan's edge (the board's `--edge`) and the night gates unchanged.

## #895 — values

| Value | Where | Why |
|---|---|---|
| toward a sun under 6° (fading out by 15°, not under a closed deck) the haze band is 1° | `look.ATMOSPHERE_SUNWARD_HAZE_DEG`, `atmosphere.frag` `MAIN()` | the 6° band cut the glow round a low disc from below: the sky fell 23.9-25.8 luma from 3.5° to 0.5°; now 7.5-11.8 from a 1-1.5° peak. Its 0° row stays the painted horizon (the fog's), 41-50 luma under the glow: a thin haze line under a bright band — read it on the frame |
| a closed deck's patches: 2 x 0.45 x (0.65 cell + 0.35 Worley detail, each less the volume's mean) x closed x a rise from 8° to 25° | `look.ATMOSPHERE_DECK_STRUCTURE`, `DECK_NOISE_MEAN` | a full cover saturated the noise: std 0.6-1.5 luma 18-28° up; now 3.2-5.4 (0.2 read 1.6-2.5, not seen under the tone curve's shoulder); the band-over-deck gate unchanged, the deck's mean 18-28° up −0.2 … +2.2 luma |
| the twilight fill's lift in the mean of the sky's top and horizon (linear) | `look.twilight_fill_colour` | in the top's blue the sunset garden read teal: plan hue 114-130° at 2° … −2°; now 88-98°. Its amount is unchanged in the model's (meadow) units — which moves light onto warm surfaces (PF-L3D-53) |
| an unlit particle: the key at the leaf shader's mean over a leaf's turns (0.3375), the sky's top, the fill | `weather.PARTICLE_KEY_SHARE`, `_particle_light` | half the key and the top/horizon mean lit a falling leaf 1.4-1.6x the crown's 90th percentile and warmer (light r/b 1.42 -> 1.09 at an October noon): against its crown's turned leaves +1.9…+13.7° (the red pear most), now −1.3…+6.5°, luma 1.2-1.3x |
| under any cloud the occlusion's bias is at least 0.28 of its reach | `weather.AO_BIAS_SHARE_OF_REACH` | partly cloudy's 3.2 cm on a 22.4 cm reach kept a 4.4-level rim; now 1.1-1.3, its lit-side contact 0.039 -> 0.014 |

Decided, not built (numbers in ADR-059's addendum #895): the balcony's day steps (a deck in
the wall's shade lit by the fill; the bench plan and the family garden stay monotone; no
day fill at all — measured — is monotone everywhere at half the sunset light, the
owner's call); the clear look's occlusion (rim 6.6, self-occlusion 18.4 levels, measured
at #887's 1.4 cm bias, which #1012 returned to 1.0 cm); no dew mist (Qt's height fog is a
slab). The autumn crown was already
mapped by its palette's two anchors (#941).

How to judge them: `--sky-bands --sky atmosphere` (`inversion` toward the sun,
`structure`), Read the toward-sun frames at 6°, 2° and 0.5° and an Overcast deck; `--dusk`
on the bench plan, the family garden and the balcony (both cameras); `--living` (the
`living_occlusion` rows, the autumn shot); `--night` (the meadow under the sky: the turf
tone lets the night meadow take a little more of the blue night light, quarter 15.6 ->
17.3 luma, the June new moon 0.61 -> 0.68 of the sky against the gate's 0.75).
