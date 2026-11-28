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
  about 1.4x brighter than at the camera's feet (159 / 230 / 110 against 117 / 194 / 75
  at noon) — the same with ambient occlusion off (Low) and on flat ground without relief,
  so neither is the cause; the turf tone narrows the hue seam it makes with the sky, it
  does not remove it.

## How to judge them

- The opening view: the share of the picture that is the plan's ground is geometry
  (`tests/unit/test_scene3d_camera.py::_plan_share_of_picture`); Read the balcony's and
  the family garden's opening frames — a shaded deck lit by the twilight fill brightens
  a plan-heavy view by day (see #895 below).
- Turf: hue within 10° of the 2D table, S at or under the plan's own foliage at noon, the
  plan's edge (the board's `--edge`) and the night gates unchanged.
