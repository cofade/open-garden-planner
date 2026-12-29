---
title: "Plant Forge"
prefixes: ["FR-3D-FORGE"]
---

# Plant Forge

Procedural species models, LODs and phenology (#387, ADR-064).

- **FR-3D-FORGE-01**: All 130 sprite recipes (115 species and 15 categories)
  have procedural 3D models in 13 recipe archetypes plus the cactus form (#1196),
  using shared art traits and no external models. Known heights remain within 3% and crown spread within 10%;
  winter structural wood retains ground contact and recorded height. A bulb
  (tulip, daffodil, crocus, iris, lily) reaches its height with its flower: out of
  bloom, inside its leaf window, it stands as its strap leaves, at about 40-60% of
  that height (#940); outside the window only its neck remains. Three spring bulbs -
  crocus and daffodil from February, tulip from March - keep
  leaves only to early summer and are gone after it, their leaf window fading in
  and out over 14 days (#963); the other `grass`/`allium` recipes stay evergreen.
- **FR-3D-FORGE-02**: Total triangle caps are 25,000/6,000/800 at distance LODs.
  A plant keeps LOD0 to `max(18 m, 1.2 x height)` and LOD1 to `max(45 m, 18 x height)`
  (`lod.lod_reaches`): about 114 % / 7.6 % of the viewport at the workspace camera's 40 deg
  vertical FOV, so the switch follows the plant's size on screen (#1209, #1225). The
  height is the forge's own (`resolved_plant_height_cm`, including the 4 m illustrative
  estimate). The rule is a height-and-distance heuristic for a centred, upright plant at
  that FOV, not a pixel guarantee: a narrow-FOV agent shot or a wide, low canopy can show
  a plant larger. The 18 m / 45 m floors keep small plants exactly as before; the 30.5 m
  Date Palm keeps LOD0 to 36.6 m and LOD1 to 549 m, and a 4.2 m tree keeps LOD1 to
  75.6 m. A 256-entry, 64 MiB LRU
  bounds mesh storage. The cache keys its meshes by 2% geometric size buckets and stretches a
  hit to the exact height and the exact scale (the post-fit pin keeps the spread
  within 1.04 of the diameter), so a tree that grows a little every day
  keeps one shape through a bucket instead of being re-forged and re-randomised
  every day (#973); a bucket builds the same mesh for every size inside it.
- **FR-3D-FORGE-03**: Initial silhouettes precede background synthesis. Once a
  plant is forged, a live regrowth pass never downgrades it back to a v0
  silhouette (`ForgeWorker.prepare_for_sync` stretches a warm 2% bucket hit in
  place, stretches the last forged mesh on a cold bucket miss while the background
  worker builds the new bucket, and forges a dated plant that first crosses its
  planting date into an already-forged scene directly; #995). Camera
  movement updates LOD without an edit, with a one-sided hold band (#808): the
  view's camera takes the finer level at the plant's own reach (FR-3D-FORGE-02) and
  gives it up only 10 % beyond it (`lod.LOD_HOLD_BAND`), so a camera moving to and fro
  across a threshold swaps the mesh once, not on every move; an agent's picture and a
  tour's flight keep the exact size-aware rule. A date tour freezes each plant's
  (shortest, tallest) height over its range (`growth_heights_cm` and
  `ForgeWorker.fly_path(heights_cm=...)`): the tallest gives the reach, each eye's height
  clamped into the midpoint span gives the closest point, and the live camera's hysteresis
  is untouched: the flight stays active until the restored-date pass is applied, then
  ends - so growth under fixed eyes cannot swap a crown mid-recording and neither the
  flight nor its grown dates are held in the owner's view. A plant whose flowers
  stand on its wood
  keeps LOD0 to 24 m while it blooms (a bloom band: from bloom 0.15 to below 0.05), and
  for a whole flight bloom or not, so its blossom cloud never drops to LOD1's crown
  (ADR-064 addendum 4). Stale document/geometry completions are
  refused. Recovery restores progressive upgrades.
- **FR-3D-FORGE-04**: Climbers prefer their trellis parent, then a structure
  within 50 cm of the canopy edge, then a three-pole bamboo tripod.
- **FR-3D-FORGE-05**: Separate flower, fruit/pod and tuber geometry permits
  independent bloom and ripeness. Recorded harvest windows follow the shared
  day-level task calendar and the plan's local frost dates; a perennial's fruit
  shows only inside its fruit months (#940). A fruiting annual (a harvest anchor
  that is not the first fall frost, recorded harvest weeks, and a fruit, second
  fruit or pod organ) keeps ripe fruit at 1.0 after its harvest window ends until
  the plan's first fall frost when one is given, else through the last consecutive
  `fruit_months` run containing the window end; this holds across a southern
  New-Year-wrapping frost cycle for every harvest duration; non-fruiting annuals
  keep their pull window, and annual ripeness is 0 outside the frost-free season
  (#1311). Tomato and sweet pepper carry 5-petal blossoms (yellow and white) from
  their bloom months with crop-sized, low-shaded heads; tomato and pepper keep
  their modelled fruit size (the 1.0 `plant_scale_floor` is scoped to those two
  crops; berry shrubs and grape vines keep 0.35), with tomato oblate and pepper
  elongated, and their near and LOD2 far fruit phases span the first 30 % of the
  ripeness ramp (`FRUIT_PHASE_SPAN = 0.30`, scoped to those two species) so a crop
  reads full by ripeness about 0.685; other fruit species, including trees, keep
  the full 0..1 phase ramp (#973, #1311). Measurements, flower overrides and
  pinned regressions are in ADR-064 addendum 15.
  Flowers are counted by the crown's
  surface and show from every side. Each fruit carries its own phase, so a crop
  ripens one fruit at a time across the window (ripeness 0.55 to 1) rather than
  every apple appearing on its first day (#973); pods carry a phase as well. A
  plant's flowers take at most its archetype's share of its own wood and foliage
  triangles (1.0 for every archetype but a climber's 0.8),
  at least 640 at LOD0 and 240 at LOD1, never more than 0.4 of the LOD's budget; a
  blossom tree that flowers before its leaves may take 0.55 (#972, #974).
- **FR-3D-FORGE-06**: Existing Models respond to seasonal date changes through
  shader/material values. Deciduous leaves and their shadows disappear in
  winter, evergreens retain foliage; illustrative seasons shift in the southern
  hemisphere. Plant existence stays on the shared lifetime rule. Bloom opens over
  the first ten days of its window and fades over the last ten, flower by flower;
  a hardy plant flowers before the last frost, a tender one waits for it and opens
  over the ten days after the last frost and fades over the ten before the first,
  never outside the frost-free season (#971); flowers opening or fading, and fruit
  ripening, sway with the plant (#971). Magnolia, forsythia, peach, plum and cherry
  carry few leaves until their bloom ends (#940) - by the owner's decision a blossom
  tree in bloom reads as a flower cloud, a little exaggerated on purpose: leaf shares
  in bloom 0.06 / 0.05 / 0.07 / 0.08 / 0.10, the three fruit trees' blossom covers
  0.45 of the crown's surface and half of it stands on the crown's shell (#974). Apple
  and pear flower among half their leaves (#974).
  Beyond 45 m a flowering or fruit-bearing plant (a flower or fruit other than a pod)
  keeps a sparse far representation of
  its crop - large patches of the blossom or fruit colour inside its LOD2 budget
  and its own height and reach - so a blossoming orchard or a ripening berry row
  does not lose its crop at distance (#948). The 64-triangle LOD2 reserve is paid
  only by a canopy that has a far crop; a leaf-only canopy keeps its full foliage.
  Pods and root crowns have no far cue (their green or underground colour does not
  read at 45 m) and keep their LOD2 behaviour.
- **FR-3D-FORGE-07**: The canopy's foliage tip weight is measured over the
  green-leaved canopy sprites only. A red- or purple-leaved canopy sprite is not
  part of that measurement and cannot move it (it uses the same canopy weight, so a
  new colour form cannot re-tint the green crowns) (#969). The 40 golden tree meshes
  pin the resulting colours.
- **FR-3D-FORGE-08**: Flowers read as flowers from 3 m (#974): a one-triangle-a-petal
  flower (a fruit tree's spur, a berry shrub's, any flower up to 2.5 cm radius) shades
  as one gently domed disc; a forsythia's flowers hang on thin (0.12 cm) young olive
  shoots; a lilac's, rhododendron's, hydrangea's, viburnum's and pelargonium's clusters
  stand in the crown's top half - a lilac's an upright panicle about twice as tall as
  wide, the others domed trusses; a magnolia's flower is a goblet of in-curled,
  spoon-shaped tepals. What a plant part's uvs carry is stated once
  (`core.scene3d.mesh.UV_CONTRACT`, #971).
- **FR-3D-FORGE-09** (#1230, developer evidence only): The forge has versioned controls for
  shape, LOD, visual output and cost. `scripts/forge_control.py` holds the pure helpers
  (mesh summaries, bounds, foliage-position digests grouped only within one size/seed/LOD,
  the old diamond leaf-chord layout or an explicit layout requirement, silhouette mask area /
  inner holes / extent, fail-closed shot and live-sweep validators, and the cost-table rows).
  `scripts/measure_plant_forge_shape.py` measures every recipe at the three seeds and all
  LODs, grouped by resolved archetype, and the six tree controls at seed 303; the original
  52-mound baseline at 80/40/303 LOD0 records 19 distinct position digests and the climber
  baseline three per comparison (updated counts after #947's two recipes, including its
  two rosette digests, are in `quality/forge-control/summary-v1.json`). `scripts/render_plant_forge_shots.py` renders
  equal-size above / path / 45° colour, silhouette and fixed-crop PNGs with fixed cameras,
  sun, date, preset and plain-backdrop digests, recording actual LOD and forged count.
  `tests/integration/view3d_forge_live_driver.py` drives `ForgeWorker.update_camera` through
  both reaches and back on family-garden, bench-small and a grove, normal and backlit.
  `scripts/benchmark_forge_control.py` runs a warm-up pair plus at least five alternating
  base/candidate pairs on one adapter/resolution and writes the versioned numeric summary
  and #1229 cost table (`quality/forge-control/summary-v1.json`, `cost-table-v1.md`), with
  untested hardware marked explicitly; the RTX 4070 baseline records active-display
  visible frame gaps (`presented`, not readback). The normal board and production scene
  are unchanged. Pinned by `tests/unit/test_board_forge_path.py` and
  `tests/integration/test_forge_control.py`.
- **FR-3D-FORGE-10** (#1232): A plant's seasonal budget is protected before any extra
  branch/leaf detail is allocated. `core/plant_forge/budget.py` splits prediction from
  emission into pure unit demand, triangle cost, cap and vertex-byte helpers and immutable
  `ForgeAllocation` / `AccentAllocation` records; a canopy plans after actual wood cost,
  protects its reference coarse crown (fixed 2-triangle reference leaf estimate) and every
  baseline-visible seasonal family's original attainable cover, and offers only spare
  capacity to requested detail, spending it on complete flower/cluster/fruit units — a
  unit that does not fit uses its cheaper complete representation or is skipped, never an
  arbitrary prefix cut. The LOD2 far reserve remains 64 triangles for a canopy with a far
  crop and 16 otherwise, and the default (no extra detail) mesh is byte-identical to before
  (no golden changed). `diagnose_forge_plant` / `ForgeDiagnostics` expose planned and
  emitted counts without mutable cache bookkeeping. Pinned by
  `tests/unit/test_plant_forge_budget.py` and the real-calendar phase-preservation case in
  `tests/integration/test_plant_forge_calendar.py`.

- **FR-3D-FORGE-11** (#1231, ADR-064 addendum 10): Oak and birch grow from distinct
  branching structures in winter and summer. A private immutable habit record resolved by
  sprite (`oak`, `birch`, neutral fallback) feeds one LOD-independent primary branch plan:
  staggered forks in the crown's fork band, seed lean, golden-angle azimuths, curved limbs
  with correlated bend and signed terminal slope, and two finer orders. Oak has more strong
  laterals (horizontal share >= 0.65 at orders 1-2); birch keeps a persistent leader and
  drooping terminal runs. Structure, fine-growth and leaf streams are separate seeded
  streams; neutral recipes and five-stem overrides keep the legacy path byte-for-byte.
  A LOD0 fine pass splits ranked true terminal ends into short tapered 3-side twigs inside
  spare node/triangle capacity after wood cost, keeping macro pipe radii stable; the leader
  boost is damped and its apex is ranked first so birch tops taper into twigs; every fork
  continues through its thickest child; principal limbs carry finer orders in mature LOD0,
  and side-branch root rings are capped to the child's thickness so flared sockets do not
  poke out. Explicit crown trunk share, fork count, lean and shape stay authoritative.
  A caller `max_nodes` smaller than the bounded primary plan still yields a rooted, finite,
  positive-radius tree without a broadcast failure, and fine growth stays within its node
  allowance. Pinned by `tests/unit/test_plant_forge_l31.py::TestL31TreeHabits`,
  `tests/unit/test_plant_forge_review.py` and `tests/integration/test_plant_forge_calendar.py`.
- **FR-3D-FORGE-12** (#1238, ADR-064 addendum 10): Rosette recipes build 3D leaf whorls
  from an immutable `RosetteTraits` profile (`closed_heart` cabbage, `open_whorl` lettuce,
  `upright_ribbed` chard, `ruffled` kale, neutral fallback) with explicit recipe cues
  (`heart`, `rib_color`, `rib_width`, `n_out`) ahead of the species profile, and a per-profile
  `tip_width` keeps each blade's rounded width instead of a spike. Profiles carry
  `blade_density` and `asymmetry`: cabbage stays dense and compact, lettuce open and
  irregular, chard sparse and upright, kale ruffled with a strong edge wave; pilots emit a
  batched three-rail strip per blade (centre rib + two side rails) with signed cup/roll,
  edge waviness, recomputed normals, rib tint and rounded tips (outer rails pulled back
  0.35 half-width); no rosette emits scattered diamond filler at any LOD. Cabbage wraps its
  heart, lettuce opens, kale exposes stalks and a curled margin, chard carries a widened
  rib; petiole splay starts outward, kale/chard stalk shares are reduced and the basal
  crown stem is centred, low and translates rigidly with the foliage fit (`collar_share =
  0.0`) so it stays vertical beneath the leaf-base centroid. LOD1 reduces longitudinal
  samples, LOD2 keeps a readable core/fan;
  all 17 shared rosettes differ in geometry, true top-view and oblique masks stay distinct
  (pilot IoU below 0.85), fit their size at ground contact and stay within caps. `head`
  (broccoli, cauliflower, artichoke), cactus and floating water lily remain separate;
  grass, tuber and bulb strap foliage are unchanged. Pinned by
  `tests/unit/test_plant_forge_l33.py::TestL33RosetteWhorls` and the raised-bed
  edit/undo integration test in `tests/integration/test_plant_forge.py`.
- **FR-3D-FORGE-13** (#1242, ADR-064 addendum 10): Conifer boughs keep their branch
  start/tip/axis/tier identity through layout. Branch wood uses 2-3 curved segments that end
  at 85% reach, a primary bough ending exactly at the branch tip and a smoothstep collar
  over the lower half (8-segment LOD0 trunk, max bend under 10 degrees) so the wood stays
  under its bough without a base dogleg. Every spray lobe is a slim ribbon or flat needle
  triangle rather than a broad palm-like blade: primary folded sprays (3 tapered lobes at
  LOD0/1, 1 at LOD2, darker inner side and lighter growing end) stay within aspect 0.067
  for spruce and juniper (spruce 0.056, juniper 0.067) with half-forks at most 0.24
  of bough length; the straight leader spire stays within 0.103 (spruce 0.063,
  juniper 0.103); and their secondary sprays stay within 0.28 (style aspect 0.22 spruce,
  0.25 juniper). Pine has its own needle contract below. Deterministic stratified
  secondary sprays (bounds 0.08-0.96 spruce, 0.55-0.99 pine, 0.0-0.98 juniper) are
  allocated as whole units from measured base coverage toward the surface-area target
  (1.6x; pine uses its per-LOD targets below) and thinned whole-unit
  first, after alternating lateral yaw, staggered bough attachments and risen, bowed
  juniper/pine boughs. Scots pine sprays are single slim flat 1-triangle needles at every
  LOD with cylindrical needle normals (left/right base normals leaning +-1.15 toward
  their side, tip normal `lift + 0.12 * axis`): the leader is a thin 0.5-0.8 cm central
  shoot to the exact height plus whorls of short ascending terminal shoots densely
  covered in single-triangle needles (LOD0 5 whorls, 1,312 leader triangles; LOD1 265;
  LOD2 53; shoot tips <= 0.985 h, needles <= 0.993 h), primaries leave the inner 50% of
  each bough bare orange-brown wood and carry one slim green terminal shoot (aspect
  0.012), and secondaries are terminal needles in the 0.55-0.99 strata with aspect
  0.060 / 0.035 / 0.046 at LOD0/1/2, solving a uniform scale (length and width together)
  toward per-LOD targets (1.22 / 1.60 / 1.35 x surface) in a 16-pass pine-only fixed
  point. `_pine_envelope` gives pine its broad lower/middle umbrella (peak 1.0 R at 38 %
  of bough span) shrinking smoothly to a 0.10 R terminal ring; bough tiers end at 0.82 h
  (crown start stays 0.55 h) and their tips follow the rising contour
  `0.585 + 0.330 * frac^0.85` (clamped 0.50-0.925 h), while the trunk stops at 0.84 h
  with taper 0.88, so the apex reads as a
  conical tufted top over a short trunk instead of a bare pole with flat spokes. All
  secondary tips stay under the rounded-conical ceiling `height * (0.992 - 0.200 *
  (r/R)^0.92)` (LOD0/1 by root radius; LOD2 by a 24-sample/16-bisection tip-ray solve
  inside the 1.20 R radial reach); LOD2 allocation is weighted by square root of ceiling
  headroom, uses noise 0.50 and an active inward bias (`inward 2.50`, radial floor
  0.35 R) so long slivers fan apart instead of forming parallel boards, and a pine-only
  pre-fit trim shortens offending needles uniformly in length and width inside 1.035 R
  so the 1.04 R global clamp never makes a fat shard. No pine LOD uses width-only
  scaling; LOD2 needles stay longer than wide (measured contract ranges and old/new
  upper-band values: ADR-064 addendum 13). Spruce and juniper keep their 3-lobe LOD0/1
  and 1-lobe LOD2 folded secondaries byte-identically. Secondary sprays trim beneath the
  crown's radial domed ceiling for their final scale so no folded lobe or flat needle is
  sheared flat at the plant height. Slim 3-lobed trunk-hugging fans (6 per
  tier at LOD0/1, 3 single-lobed at
  LOD2; raw aspect <= 0.246, spruce core width <= 10 cm) shroud the juniper and spruce
  trunk while the umbrella pine keeps its intentional bare lower trunk and ends in a
  dense conical needle-tufted apex over a trunk that stops at 0.84 h; their triangles
  are optional and paid for from
  the budget left after wood, leader and primary boughs (thinned evenly or omitted when
  tight), so tall/narrow crowns never exceed the 800-triangle LOD2 ceiling. At LOD2
  (spruce, juniper and generic conifers only), leader, primary and trunk-fan widths are
  capped at 3.5x while secondary widths carry the area allowance, keeping the spruce apex
  a slim spire. Juniper
  carries a denser kind
  schedule (13 tiers x 7 branches at LOD0, 8 x 5 at LOD1, 4 x 2 at LOD2) and a ground-full,
  top-rounded ovoid envelope (foliage from within 1% of height) so it reads as a dense
  upright bush instead of a sparse cone or bare pole. Spruce sprays point downward on
  secondary shoots, Scots pine fans rise irregularly inside the umbrella crown into a
  conical tufted apex and juniper
  sprays fill the bush in 3-D; the tall adaptive tier count and straight spruce leader
  remain. Tints clamp to the palette range, each spray has its own wind phase, and
  wind/season-only updates are geometry-stable. Pinned by
  `tests/unit/test_plant_forge_l32.py` (including narrow-spray, pine terminal-needle,
  dense-conical-pine-apex, LOD2-width-cap and dense-juniper tests) and
  `tests/unit/test_plant_forge_review.py`; measured ranges live in ADR-064 addenda 10-13.
- **FR-3D-FORGE-14** (#1243, ADR-064 addendum 10): Tulip, crocus and daffodil bloom at LOD0
  with sculpted whole-flower units whose cost (back faces, stalk, centre) shares the
  generation layout via `BulbFlowerLayout` / `bulb_unit_geometry`: tulip and crocus have two
  staggered overlapping curved-tepal rings with a centre ridge, widening middle and rim that
  curls in or opens out; daffodil has a hollow 8-sided corona with a flared rim above flat
  petals; each scape is a 2-segment bent tube attached exactly to its flower base with its
  top ring perpendicular to the facing (daffodil pullback 0.08; unfitted max elbow under
  11 degrees and bow under 1.5 cm, fitted 10.6-12.1 degrees and 1.47-1.65 cm across seeds
  7/77/303), the flower tilts coherently, and one bloom phase spans scape, both
  faces and centre. Generation calls `bulb_unit_geometry` to check the sculpted LOD0
  cluster against `triangle_budget_for_lod(LOD0)`; when a custom recipe or large clump
  cannot fit, it falls back to the old economical petal patch with straight scapes.
  Strap leaves, wood, far patches, phenology windows and frost logic are unchanged; LOD1
  keeps the economical petal path with matching facing and LOD2 keeps its seasonal far cue.
  Pinned by `tests/unit/test_plant_forge_bloom.py`, `tests/unit/test_plant_forge_l33.py`
  and the calendar phase tests.
- **FR-3D-FORGE-15** (#1233, ADR-064 addendum 14): Canopy foliage is shoot-attached:
  `core/plant_forge/shoots.py` extracts final skeleton segments with stable primary-limb
  ids and frames, distributes whole leaf counts deterministically (terminal and viable
  shoots first, remainder by exposed length and crown position), and places every root on
  a real segment centreline with coherent per-shoot phase and per-habit leaf axes. No
  unattached leaves are added to empty air; fitted collar shifts follow each leaf root
  and `root_positions`, `group_ids`, `parent_indices` and vertex offsets survive fit and
  exact rescale. Successive leaf pairs twist 25° around the shoot tangent with one
  coherent phase and a deterministic per-shoot initial rotation inside ±12° from the
  shoot's child-segment golden-ratio phase (no RNG); thick order-zero leaders below the
  first live fork (radius over 0.25 blade chord) get no leaf roots, detailed organs
  spread across exposed shoot groups by deterministic largest-remainder quotas with each
  terminal shoot's outermost pair claiming up to two organs before the remaining quota,
  and a whole organ whose projected rise exceeds 95% of remaining headroom redirects to
  at most 80% headroom instead of flattening at the height ceiling. LOD1 keeps primary
  trunk/order-1 attachment stations, strongest bends and tips and reserves at least two
  outward order-2 lateral endpoints per primary limb from the LOD0 plan before the
  remaining wood budget; matched foliage masks keep ≥80% projected area (minimum apple
  0.814, cherry 0.953, Japanese maple 0.835, willow 0.860) and ≥0.50 silhouette IoU
  (minimum 0.528/0.686/0.605/0.588) across seeds 303/7/1024 and five azimuths, while
  apple's LOD1 emitter scales leaf length by 1.10 without changing its 790 wood / 1,325
  leaf / 233 flower / 8 fruit plan (5,930 triangles). LOD2 stays the four-vertex diamond
  proxy compatible with `pin_foliage_spread`. Paired masks show
  lower occupancy, larger internal sky patches and broken ground shade at three views
  and seeds 7/303/1024, with tall-crown coverage, downsampled recognition against the
  old shell and a solid size-only control, winter bareness, zero density, shadow and
  custom lean preserved. Pinned by `tests/unit/test_plant_forge_crown_form.py`,
  `test_plant_forge_review.py` and `test_plant_forge_l31.py`.
- **FR-3D-FORGE-16** (#1234, ADR-064 addendum 14): Forged canopy wood keeps one `vc`
  wood part and the matte `BARK_SURFACE` with a restrained asymmetric root flare, fork
  collars whose socket rings stay inside the parent, parallel-transported rings, slow
  circumferential species bark variation (oak ridges/creases, birch broken bands, 0.16
  dark-mark bands and junction marks, generic control) and LOD0-only extra root/fork/bend
  rings paid from at most half of the #1232 spare allowance, capped so the pure plan
  keeps exactly the same protected seasonal family. Thin twigs get no collars or extra
  rings; LOD1 is reduced; LOD2 uses the unchanged legacy sweep (byte-equal to the legacy
  builder for every species; oak/birch LOD2 outlines are unchanged from master). The
  bottom ring is exactly on local soil, ring centres stay on the centreline, normals are
  finite unit and agree with winding after fit, and the palette mean stays within 2% of
  legacy for oak/generic and 10% for birch (worst 950x400 seed 7 red -9.62%, 0.4656 vs
  0.5152; green -6.42%; blue worst -1.10%; a 0.47 cap bounds the red mean at 0.47). The
  birch linear cap is 0.47 on all wood vertices and a 0.60 lower order-zero trunk
  multiplier eases to 1.0 from 0.45H to 0.60H. At the fixed 1280x960 10-degree raking
  close-up (sun 10°/250°, camera azimuth 180°), the expanded x500-780/y300-750 trunk box
  has zero pixels at any channel ≥252 (birch max sRGB 249, oak 211) and none below row
  300; the 312 full-frame birch pixels above row 300 reaching single-channel saturation
  (257 at ≥254) are sky glare and sunlit upper branches, with zero all-channel white
  pixels (min channel ≥254). A fresh 12-azimuth 30-degree sweep around the same trunk at
  sun 10°/250° keeps the box free at all azimuths except 300°, where single-channel hits
  are 477/104/178 across seeds 7/303/1024 (seed-303 samples RGB (254,220,170), min
  channel 169) and all-channel white stays zero in every frame. The 960x540 noon lit
  crop has one wood pixel at 253 red (3e-05 clipped at 252; no channel ≥254, max linear
  luma 0.9340, p99.9 0.8977; shaded zero). The sweet cherry collar spreads
  centring over 0.42H with smoothstep and moves attached organs and normals by the same
  eased derivative. Paired lit/shaded 3 m crops show bark relief without zebra banding
  or specular bark. Pinned
  by `tests/unit/test_plant_forge_wood_form.py`,
  `tests/integration/test_plant_forge_wood_workspace.py` and the bark GPU test in
  `tests/integration/test_view3d_foliage_render.py`.
- **FR-3D-FORGE-17** (#1235, ADR-064 addendum 14): Private immutable `TreeHabit` records
  extend the primary branch plan to weeping willow, Japanese maple, apple and sweet
  cherry: willow leads downward terminal length in uneven curtains and never drops a
  leaf through soil; maple forks low with staggered lateral pads and open air below;
  apple is a broad irregular orchard scaffold and cherry a more ascending, steeper-forked
  habit (12°/order lateral widening, 0,2,2,0 child counts) that read differently before
  bloom; custom upright/multi-stem and recipe droop overrides still change wood and
  foliage, with no double willow droop. Primary axes stay stable across adjacent 2% size
  buckets and smaller sizes thin descendants; seasonal states stay date-independent
  shader state with far patches, visible masks, blossom counts/shares and the calendar
  pass preserved. Cherry's 0.426 descendant share keeps its full
  1,048-flower/13,624-triangle cloud and its 524 tied shell blossoms stand 18-25 cm off
  dense wood samples across every azimuth sector (12-view April pink coverage 54,647 vs
  master 50,382; seeds 18,053/18,620/17,974 vs 17,931/16,428/16,023), while apple
  optional descendants stay inside the allocation-derived `canopy_crop_wood_budget`
  ceilings (6,858/1,666/1,358/6,222 wood at 550x260 L0, 420x180 L1, 529x195 L1, 300x150
  L0) so attainable blossoms and areas are retained (seed 303: 993/300,292 cm² vs master
  993/299,613, 195/158,927 vs 146/120,942, 233/188,928 vs 225/182,351, 993/179,043 vs
  993/177,787; seeds 7/1024 also at least master units). Near canopy fruit hangs on
  fitted foliage roots with contraction 1.0 and its centre stays within 0.5 fruit radius
  of a real support across cherry/apple/plum sizes and seeds (no floating grazing-view
  fruit). The fixed bend draw stream and height-scaled descendant budget are scoped to
  the four #1235 habits so oak/birch keep their base skeleton and LOD2 outline. Pinned
  by `tests/unit/test_plant_forge_crown_form.py`,
  `tests/unit/test_plant_forge_budget.py` and
  `tests/integration/test_plant_forge_calendar.py`.
- **FR-3D-FORGE-18** (#1236, ADR-064 addendum 14): Broadleaf foliage uses batched mixed
  leaf templates resolved from the recipe `leaf.shape` without rewriting the stored
  recipe: diamond fallback (2 triangles / 4 vertices), ovate (8/8), cordate (6/7),
  cupped (4/5), strap (8/8), lobed (16/14), maple (10/12) and pinnate walnut-like
  leaflets (12/24) sharing one organ phase. Templates scale to preserve the reference
  diamond's projected area; budgets assign detailed profiles to exposed ranked LOD0
  organs within spare capacity, spread across exposed shoot groups by deterministic
  largest-remainder quotas, and tight crowns trade half the reference leaf triangles for
  folded organs + half large area-preserving diamonds (oak/walnut keep the direct spare
  upgrade). Extras and LOD2 stay cheap diamonds; diagnostics count
  logical organs from emitted geometry rather than the plan. Folded
  normals agree with face winding and metadata, contrast stays within the palette luma
  gate, every organ shares UV.x/UV.y, partial density drops whole organs only, shape
  overrides change the contour through the cache and undo recovers byte-identical
  buffers, and seasonal anchors are one unbiased point per organ. Pinned by
  `tests/unit/test_plant_forge_crown_form.py` (including all shapes, mixed batches, zero
  elements, vertical axes, cache override/undo and plan/emission equality).
- **FR-3D-FORGE-19** (#1237, ADR-064 addendum 14): A vertex-only open-sky bake gives
  sheltered shoots and lit tips restrained depth without shader or scene retuning:
  `shoots.open_sky_openness` measures bounded 12^3-grid crown openness (6 steps, 5
  directions, translation/yaw consistent, averaging 12 yaw frames for a near-isotropic
  covariance) and `apply_sky_shading` applies a mean-neutral
  linear multiplier bounded ±8% (LOD0 0.08, LOD1 0.04, LOD2 0) softened by leaf density
  and preserving palette hue across fresh/redleaf/silver and all weather/season states.
  No new shader uniform, pass, draw, texture loop, persistent volume or season payload
  change; existing transmission, wet roughness floor, matte bark and AO/exposure stay.
  GPU tests record 960x540 back rim 0.12028 vs interior 0.05538, lit front 0.18056,
  grazing 0.08334 and leaf-free 1.34x-3.94x the crown; the 640x360 probe measures base
  rim 0.14579 vs interior 0.06477 (2.25x), blocker lit 0.07614 -> 0.03293 (56.8% drop),
  interior 99.3% left, leaf-free 0.37005 and night 0.01033 with no outline; 1920x1080
  stripes are High 0.3616/0.3260 (1.109x) and Ultra 0.3557/0.3257 (1.092x) with bias-0
  controls 1.310x/1.306x, while wind, cutaway, shadow and orbit stay stable without
  clipping. The
  #805 stripe gate is re-based to the measured #1237 mixed-template frequency (1.25x
  no-AO, control >= 1.15x no-AO plus 0.05 absolute). Pinned by
  `tests/unit/test_plant_forge_crown_form.py` and
  `tests/integration/test_view3d_foliage_render.py` (`crown_light`, `crown_probe`).
- **FR-3D-FORGE-20** (#1310, ADR-064 addendum 15): A tree seed keeps one branch
  scaffold across growth and across independent 2 % height/radius cache buckets. Growth
  runs in a fixed canonical spread/height frame per `TreeHabit.layout_aspect` (oak,
  birch, apple 3/7; willow 16/35; Japanese maple 0.625; cherry 26/55) and on the neutral
  legacy path at `_NEUTRAL_LAYOUT_ASPECT = 0.42`; only the finished x/y stretch to the
  measured radius. The primary plan's height step share is `0.048` (no primary-plan
  centimetre floor), the Japanese-maple lateral band floor scales with height, and growth
  z stays within `height_cm`. For the four #1235 habits below 240 cm the descendant share
  is staged in quarters (0.40 / 0.50 / 0.75 / 1.00) and the crown attractors are sampled
  at the full-height count then sliced to the stage prefix, so a 2 % bucket inside a stage
  keeps the identical topology and scaled positions. LOD0 wood fork/bend turn tests use
  `angle_xy_scale = layout_radius / radius_cm` for habit and neutral trees alike; the
  crop/ring budgets keep `budget_radius = max(radius_cm, layout_radius)` for habit trees
  (neutral species stay measured), protecting a wider measured crown's crop cloud while
  keeping a crown no wider than canonical height-only. Re-planning those budgets can
  change optional extra rings and, on wide habit crowns, budget-limited descendant/fine-
  twig counts, never the primary scaffold plan. In skeleton growth, changing `h` or `r`
  by one 2 % bucket alone keeps the node count, parent
  and order arrays and normalized positions (measured <= 4.3e-9 across twelve mature
  species, <= 1.1e-8 across the four young checks); the family-garden apple forges 4716
  wood vertices / 7096 triangles at every bucket pair around its growth dates, and the
  `forge_plant` path keeps identical wood counts for budget-stable habit and neutral
  trees. Pinned by `tests/unit/test_plant_forge_crown_form.py` and the regenerated 40
  golden tree references and mesh baseline; measurements in ADR-064 addendum 15.

Acceptance: `tests/integration/test_plant_forge.py`,
`tests/integration/test_plant_forge_workspace.py`,
`tests/integration/test_plant_forge_flower_budget.py`,
`tests/integration/test_plant_forge_calendar.py`, `tests/unit/test_plant_forge_review.py`,
`tests/unit/test_plant_forge_l31.py` through `test_plant_forge_l34.py`,
`tests/unit/test_phenology.py`, `tests/unit/test_plant_art.py`,
`tests/unit/test_object_sprite_conformance.py` and the 40 golden tree references.
The production Beauty Board, actual engine seasonal checks and owner acceptance
complete the evidence.
