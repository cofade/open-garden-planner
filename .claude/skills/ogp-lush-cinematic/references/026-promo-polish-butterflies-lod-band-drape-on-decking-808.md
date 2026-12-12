# The promo survey's polish — butterflies at the flowers, the LOD hold band, the sun-hours drape on decking, the analysis board's plants (#808)

Four findings of the 3D promo-readiness survey, each measured before it was changed.
Truth first: nothing here moves a plant, a shadow, the sun or a date.

## Butterflies (ADR-070 addendum, #808)

| Look | Value | Why |
|---|---|---|
| Height | at the flowers: a low plant's top, a taller plant's flank at `BUTTERFLY_CEILING_CM` (150 cm above its soil) less the hover's rise; hover −6..+18 cm (`BUTTERFLY_HOVER_CM`) | 18–40 cm over every crown top put a 3 m shrub's butterflies at 3.4 m, against the sky over the roof from the low shot (at rest 5 blobs, 584 px above the horizon; 0 after) |
| Orbit | `radius × 0.80 + 25` cm; a flank visitor's radius is the crown's / 0.80; the wander breathes both axes 0.85..1.15 | by geometry, not measured: squashing one axis to half would put a flank visitor inside the crown |
| Wings | a forewing (centre 0.60/0.50, radii 0.34/0.50 of the quad) and a hindwing (0.30/0.30, 0.28/0.30), the quad swept forward 0.18 at its tip; forewing tip darkened to 0.45; body a dark line along the hinge | one oval per wing at one angle read as a chevron |
| Rest pose (a still) | per butterfly: closed 1.30 rad (45 %), half open 0.95 (35 %), basking 0.55 (20 %) | one 0.9-rad V for all read as a flock of chevrons; 0.40 rad drew a blade from the walk's eye (round 1) |
| Running | beats `0.55 + 0.80 sin` between glides held at 0.55 rad | 0.30 rad glides were flatter than the blade floor |
| Clock | every butterfly frequency through `hourly()` — whole cycles per 3600 s wrap | ogp-3d-renderer 28: `sin(w t)` jumps at the wrap otherwise |

**How to judge them:** render the board's June `butterflies` shot and an eye-level view
(165 cm) at rest and at a few pinned clock values (a QML copy whose `ambient.vert` reads a
constant `t`), plus the same views with no life. The difference is the life mask; a blob
whose no-life pixels are sky (above the roofline) is a butterfly against the sky. Zoom
6× on the largest blobs to judge the shape. A shape test needs moving frames: a still
shows the rest poses only.

## The LOD hold band (ADR-064 addendum 4, PF-L3D-45)

`select_lod_held` keeps a finer level up to 10 % beyond the plant's own reach and takes
it at the nominal threshold. The 18 m / 45 m floors remain for a small plant; since #1225
a large plant's reach grows with its height (`lod_reaches`), and the band follows it.
Measured: 20 round trips of ±2 % across a threshold swapped the mesh
40 times, now once. The memory is the VIEW camera's own (`LodSelector.camera_lod`, per
plant and 50 cm height bucket since #1225); an
agent's eyes and a tour's flight take the exact rule. Cost on the bench plan: 0–8 of 61
plants in a held ring per board camera.

## The sun-hours drape on decking (ADR-063 addendum, PF-L3D-46)

Qt blends a translucent material in scene-linear light BEFORE the filmic curve. So an
unlit overlay colour is not its legend: an opaque drape at share 0.25 read (63, 122, 189)
for (52, 88, 141), and black at alpha 0.5 kept 0.65 of a sunlit deck's red but 0.47 of
its blue. Under a blue drape the retained red read lavender (board deck (166, 160, 171),
a* +4.3 / b* -4.9).

| Value | Now | Why |
|---|---|---|
| Drape colour (outside the truth view) | the radiance whose picture is the legend: inverse of a FIT - Hejl-Burgess-Dawson of 1.65 x radiance, then the view's saturation / contrast | opaque share 0.25 now (54, 85, 137) |
| Drape alpha | 1.25 x the legend's, at most 1 | legend-true colour alone made the sunlit deck yellower (b* +13..+16); with 1.25 every probe patch neared the 2D composite (lawn dE 17 -> 4) |
| Truth view, shade, lines | unchanged (`uLegendTrue` 0) | the truth view has no curve |

**How to measure a drape:** swap the drape's look-up table in a probe and read fixed
patches: OPAQUE colours first (what the picture makes of an overlay colour), black at
alpha 0.5 (the real keep per channel), then the drape as drawn against the 2D composite
`(1 - a) x bare + a x legend` in Lab - hue alone is unstable on these near-greys. A patch
that does not change under an opaque drape is not under it. The 2D map is itself
violet-grey over decking at share 0 (a* +5, b* -9): judge against it, not against "tan".

**Residual (open):** a sunlit deck keeps a slight mauve (a* +6.6..+7.7) where the 2D
composite is neutral; only a display-space blend removes it, and `SCREEN_TEXTURE` is not
an option on 6.12 (PF-E3D-17).

## The analysis board's plants

`render_beauty_board.py --analysis` rendered the placeholder plants: its frames called
`render_records` without `plant_date`. Every board frame now takes `Board.forge_options`;
`OffscreenFrame.forged_plants` and the analysis rows say how many plants were forged.
A board frame with `forged_plants` 0 on a plan with plants is not the product's picture.
