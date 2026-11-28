# The flower cloud, flowers in proportion to the plant, and #940's loose ends (#971, #972, #974)

The values behind FR-3D-FORGE-05/06/08 and ADR-064 addendum 3. Truth first: no height,
spread, date, position or sun moved; every flower stays inside the plant's height and
`REACH_MAX`; every LOD keeps its 25,000 / 6,000 / 800 budget; the golden trees' wood,
foliage and fruit are byte-identical.

## The owner's flower cloud (#974, taste log 2026-11-19)

| What | Was | Now | Why |
|---|---|---|---|
| Leaves out in bloom (`_PRECOCIOUS_BLOOM_LEAF_DENSITY`) | cherry 0.18, plum 0.12, peach 0.10, magnolia 0.08, forsythia 0.06 | 0.10 / 0.08 / 0.07 / 0.06 / 0.05 | the owner's starting points: a tree in bloom is a flower cloud, "botanisch etwas überzeichnet" |
| Spur cover (cherry, plum, peach) | 0.30 | 0.45 | more of the crown in flower; shrubs and perennials keep theirs |
| A blossom tree's flower budget (`FLOWER_CLOUD_BUDGET_SHARE`) | 0.4 of the LOD | 0.55 | the cherry's spurs sat at the 0.4 cap with their enlargement saturated (1.8×): cover alone was a dead lever |
| Half a spur tree's flowers on the crown's shell (`CLOUD_SHELL_SHARE`) | all on the wood's outer 30 % | 0.5, each tied to its nearest wood by a bark twig at LOD0, pulled to within 25 cm of it (`CLOUD_REACH_CM`; untrimmed the twigs ran p50 25 / p90 53 / max 104 cm on the spring garden's cherry and fanned out) | on the branches alone the crown read as a skeleton with pink along it at garden scale (round 1 and 2); a magnolia's goblets stay on its branch tips |
| Apple, pear | full leaves in bloom | 0.5 (`_UNFOLDING_BLOOM_LEAF_DENSITY`), flowers on the leaves | A/B at 3 m, everything else equal: apple close-up flower pixels 24.8 → 28.7 %, pear 7.4 → 10.2 %, still a leafy crown (`Traits3D.flowers_on_wood` is the precocious five only) |

Before the cloud, at LOD0 on the spring garden's cherry (529 × 195 cm): the crown asked
for 3,601 spurs, the budget gave 993 at 1.8×, 0.89 of the asked share - and the leaves
at 0.18 filled the rest of the crown with green.

## Flowers in proportion to the plant (#972)

`accents.flower_triangle_cap`: a plant's crown flowers and clusters take at most
`FLOWER_SHARE_OF_PLANT[archetype]` × its own wood and foliage triangles (1.0; a climber
0.8 - a mound at 0.6 halved the cottage garden's rose on its day, ~25 → 10 roses seen), at least 640 (LOD0) / 240 (LOD1),
never above 0.4 of the budget (0.55 for the cloud). Measured before: chives at 40 cm
carried 5,600 flower triangles on 492 of its own, cosmos at 420 cm 9,932 on 924,
chamomile 5,160 on 924, aster 9,745 on 4,200. A crown flower of radius ≤ 2.5 cm draws
wedges at LOD0 (`SMALL_FLOWER_WEDGE_CM`). The bloom share each plan still achieves (the
mean over its flowering plants of count × enlargement² / asked), before → final: spring
99 → 86 %, cottage 100 → 97 %, food forest 96 → 80 % (chives, asters), wildlife
100 → 95 %. Flower pixels of the board cameras, before → #972 alone (mound 0.6): cottage
orbit 0.55 → 0.48 %, cottage close 3.20 → 2.80 % (its rose lost ~60 % of its roses - why
the mound went back to 1.0), food forest asters 1.35 → 1.12 %.

On the engine (`plant_forge_bloom_perf_driver.py`, wildlife garden 14 June, 59 plants in
bloom, 1280 × 720, a GPU shared with other work - compare the ratios, not the ms): the
frame in bloom against out of bloom 1.11 before #972 (179k flower triangles), 1.06 after
(116k).

Plant triangles at LOD0, every plant forged, on each plan's showcase day: the table in
`tests/integration/test_plant_forge_flower_budget.py`.

## #940's loose ends (#971)

- **UV.y**: `core.scene3d.mesh.UV_CONTRACT` - leaves: sway phase AND thinning order;
  flowers: bloom phase; fruit: ripening phase. `with_phase` raises on a count that does
  not divide.
- **The frost ramp**: a tender plant's bloom = min(window ramp, frost-season ramp), each a
  10-day smoothstep; 0 outside the frost-free season; a southern season is measured
  across New Year. The product of the two faded at 0.19 a day where a window ends at the
  first frost (gate: 0.15, a smoothstep's steepest slope over 10 days).
- **The swaying door**: `qml/flower_door.vert` = the one `plantSway` block + the phase
  collapse + the depth-pass collapse; chosen by `vcPart` only while `root.windBlowing`
  (never the clock itself: a materials binding on the clock reassigns every frame).

## Flowers from close by (#974)

| Defect | Fix | Measured |
|---|---|---|
| wedge spurs faceted (pinwheels, shredded paper) | every wedge petal takes the flower's facing + sky bend + `WEDGE_DOME_BEND` 0.15 × reach along the petal; a crown's wedges overlap (`WEDGE_RING_SHARE` 1.2 - at 0.88 a dark slit stayed between every two) | the largest normal spread inside one flower, median over 60 flowers: cherry 15.1° → 5.1°, plum 15.3° → 5.2°, currant 12.9° → 5.0° |
| forsythia twigs as dark spokes | 0.2 → 0.12 cm; colour 0.85 of the way from its bark to `PALETTES["olive"]["b1"]` (0.6 still read dark on the shade side, round 1) | hue 55-100°, lighter than the bark (test) |
| clusters as berry bunches | top half of the crown (`CLUSTER_CROWN_FROM` 0.5); a body in the cluster's mid colour + florets; lilac: panicle 2:1 on a tapered body 0.8 of its half-width (0.55 with a dark body read as a mace, round 1), florets graded 0.42 → 0.22 cl_r; others: a domed truss | cluster centres below the crown's middle: lilac 35 % → 0, rhododendron 35 % → 0, pelargonium 40 % → 0; lilac height/width 0.86 → ~2 |
| magnolia goblets as paper fans | `FlowerTraits.tepal`: a kite widest at 0.55 of its length, 1.25 of its ring (they overlap), edges curled in 0.35 of the half-width; lit as a thin sheet (the goblet's outside normal turned the shade side dark mauve, flower hue median 245°, round 1) | width/length ≈ 0.49 |
| terraced house filled its own orbit | `ORBIT_TARGET` (300, 700): the garden's centre, the plot less the house's 4 m | generated, `--check` clean |

## Open: the cloud at LOD1 (18-45 m)

The cloud is built at LOD0. At LOD1 the cherry keeps its 6,000-triangle budget: wood and
foliage take about 3,450, so its flowers are the ~230 enlarged spurs they were before
(cover 0.45 and the 0.55 share never reach it). The spring garden's stored orbit stands
14-21 m from its trees, so the cherry and plum swap between LOD0 and LOD1 round the
orbit. Flower pixels of the spring garden at forced LOD1, before → after: orbit 2.77 →
3.81 %, year tour 2.75 → 3.64 %, cherry at garden scale 2.40 → 3.40 % - more blossom, but
a green crown with large pink discs, not a cloud. The levers are the foliage's share of
LOD1's budget for a plant that flowers on its wood, or a cheaper LOD1 flower; not cover.

## Traps for the next change

- A single normal for a flat triangle is replaced by its winding normal in
  `assemble._fix_vc_flat_normals`: a "flat" flower must vary its normals a little.
- Clusters' triangles: `accents.cluster_triangles(form, lod)`; a test that divides by a
  per-cluster cost must ask it.
- A precocious plant's anchor rule is `Traits3D.flowers_on_wood`, not
  `bloom_leaf_density < 1`: a share for apple or pear would otherwise move their
  flowers to bare wood.
