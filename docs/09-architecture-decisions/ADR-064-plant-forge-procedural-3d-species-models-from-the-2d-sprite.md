---
id: ADR-064
title: "Plant Forge — Procedural 3D Species Models from the 2D Sprite Recipes, LODs and Phenology"
status: "Accepted; shipped in v1.32.0 after owner acceptance (PR #593)."
refs: ["#387"]
legacy_anchor: adr-064-plant-forge--procedural-3d-species-models-from-the-2d-sprite-recipes-lods-and-phenology-387
---

# ADR-064: Plant Forge — Procedural 3D Species Models from the 2D Sprite Recipes, LODs and Phenology

**Status:** Accepted; shipped in v1.32.0 after owner acceptance (PR #593).
**Date:** 2026-10-25
**Context:** L3 replaces the first silhouettes with procedural species models,
while preserving plan dimensions, responsive navigation and a shared local date.
The implementation contains 123 recipes in 13 archetypes; the initial PR text's
128 recipes, 16 habits, invented trait APIs and smaller triangle limits were
incorrect and are replaced here by executable contracts.

**Decision:**

1. **One art source.** Frozen `Traits3D` combines crown, branching, leaf and
   illustrative seasonal traits from the existing recipes. The exact Lemon Balm /
   Melissa officinalis alias resolves to the herb category before word matching
   (L3.0 explicitly requests this correction; the earlier #446 decision had left
   it unresolved). Melon and flax keep the already-correct category fallbacks.
   `core/object_art/materials.py` supplies the unchanged object SVG colour tables.
2. **Qt-free synthesis.** `core/plant_forge/` uses stdlib and NumPy for
   space-colonisation skeletons, parallel-transport tubes, geometric micro-leaves,
   tiered conifers, palms, shrubs, hedges, herbaceous forms and climbers. Total
   triangle caps are 25,000 / 6,000 / 800 at LOD0/1/2, as issue #387 requires;
   distance floors are 18/45 m, and a plant large on screen keeps its level farther
   (`lod_reaches`, addendum 8). Foliage counts derive from crown area with
   target coverage 1.6; capped distant crowns receive larger leaves. Deciduous
   structural wood keeps its base and full height independently of foliage.
3. **Bounded instance cache.** The LRU stores fully sized, seeded immutable meshes,
   at most 256 entries and 64 MiB of array data. It is not a unit-template cache.
   Local cold synthesis across all 123 recipes (height 420 cm / radius 180 cm / seed 303,
   median of three per recipe, Python 3.11) measured median 3.69 / p90 13.07 / maximum 23.01 ms;
   warm median 0.0012 ms. A disk cache is unnecessary against the issue's median
   150 ms budget. These numbers exclude GUI uploads and presentation.
4. **Background synthesis, main-thread admission.** The workspace retains the
   existing first silhouettes and uses a one-job executor for upgrades. A GUI
   timer admits only a current document epoch, geometry signature and LOD.
   Controller recovery invalidates applied upgrades; orbit and walk camera
   movement update visibility/distance ordering and LOD. Render flags never
   disable this production feature. The Beauty Board uses the same forge and
   seasonal path, rather than silently rendering the old registry alone.
5. **Support precedence.** A climber first uses its trellis parent; otherwise the
   nearest fence/wall/pergola/trellis within 50 cm of its canopy edge, accounting
   for path width, then a three-pole bamboo tripod. Supports are transient record
   inputs, not saved plan mutations. The guide carries the finite segment in the
   plant's local frame, its physical width and relative height/base. Vines reach
   a support within the recorded canopy; a farther support supplies direction
   without enlarging the footprint to invent contact. Resolution runs with
   synthesis on the worker thread. Exact support/plant geometry dependencies
   invalidate its cache and reject older in-flight guides; date-only updates
   reuse them, retaining current plant height and seed.
6. **Stable seasonal geometry.** Flowers, fruits/pods and tubers are separate
   parts. Foliage density/tint/snow, bloom and ripeness update persistent Models
   without mesh copies on season-only changes. Leaf collapse removes seasonal
   shadows too; X-ray retains its independent screen-door shadow policy.
   `core/calendar_windows.py` owns exact frost-relative arithmetic, re-exported
   at the old task-generator API; phenology reads instance harvest offsets and
   the plan's frost dates across all contributing anchor years. Hemisphere
   shifting applies to illustrative seasonal cycles, never to recorded local
   frost dates. Plant existence remains #315's shared clock/lifetime rule.

**Alternatives rejected:** GUI timer batches still block the GUI during synthesis
(measured six-apple batch 116.6 ms). Replacing meshes on a date step defeats the
16 ms scrub contract. A merged accent mesh cannot hide spring fruit independently
of blossom. A render-only feature bypass makes green gates irrelevant to shipping.
A disk cache adds persistence/versioning costs without the measured need.

**Consequences:** No external asset or runtime dependency, plan format change, or
new persistent setting. The old silhouettes remain a temporary first view.
Acceptance uses the production workspace, real engine seasonal tests, 40 mesh
references, calendar/geometry regressions and an independently rendered board.
The 300-plant date budget calls the workspace's actual refresh path with 100
supports, including queue admission and QML updates, rather than timing only
the phenology evaluator. It also asserts unchanged Models/buffers and no new jobs.
The owner approved final beauty and interactive use on 25 October 2026. PR #593
merged under protection and its exact merge commit was released as v1.32.0.

**Finalization benchmark correction (PR #597).** An unchanged-head Windows job
read 16.8508 ms against 16 ms while its matching PR job passed. Five independent
local WARP runs ranged from 10.59 to 24.21 ms under the original maximum-of-three
statistic. Settled collocated controls read 17.49/16.33 ms; grid controls read
13.67/14.93 ms. These observations establish variance and an unrepresentative
fixture, but do not prove render contention or a production regression.
Following the existing NFR median protocol, the gate now establishes typical
per-date callback cost with one fixed set of 15 interleaved samples per date,
retaining the 16.0 ms threshold. Section 8.29.11 defines the protocol, raw/tail
reporting and injected 20 ms negative control. The statistical guarantee has
changed explicitly; no absolute deadline or presented-FPS guarantee is claimed.
This correction changes tests and documentation, not the released runtime.

**Addendum (2026-11-24, #598 — the seasonal callback's headroom).** Measured per stage,
the scene's `setPlantSeasons` was 85 % of the 300-plant callback, and most of it did not
depend on what changed (the payload's conversion to JS, generic property reads). Decided:
the season values cross the host boundary as item ids plus one native float64 buffer of
`SEASON_STRIDE` numbers per plant (`host.season_payload`); the scene keeps an index of its
seasonal parts with what it last wrote and writes only what changed. *Rejected:* sending
only the plants whose state changed (a date step changes nearly all of them — no gain on
the measured case); moving the tints into the materials' uniforms from Python (a second
write path beside the QML bindings that X-ray, Cutaway and the surfaces read). Result and
protocol: §8.29.11 — worst date medians 5.9–6.3 ms on the RTX 4070 and 6.8–7.6 ms on WARP
(13.2–15.3 before); CI asserts 16 ms again, and the render3d jobs of PR #1016 passed on it.
**Status**: Shipped in v1.42.1 (PR #1016).

**Addendum (plant seasonal truth and forge stability, issues #948, #963, #969, #970, #973, #995, #996).**
**Status**: Shipped in [v1.41.2](https://github.com/cofade/open-garden-planner/releases/tag/v1.41.2) after owner acceptance (2026-11-22; [PR #994](https://github.com/cofade/open-garden-planner/pull/994)).
Seven follow-ups to #940 settled how a plant's season survives growth, distance, live year
playback and a growing
species catalogue. (1) **The canopy's tip weight is measured over green-leaved sprites only**
(`GREEN_LEAF_PALETTES`, `FOLIAGE_TIP_WEIGHT["canopy"] = 0.43`). The red-leaved Japanese maple
had moved the all-sprites median from 0.43 to 0.45 and re-tinted every green crown about one
sRGB level; a coloured canopy is now measured on its own sprite-level hue gate and cannot
move the green constant. (2) **A sparse LOD2 crown keeps its spread by turning its four
outermost leaves onto the plan's axes after the fit** (`assemble.pin_foliage_spread`). The
fit scales the box to the canopy and then pulls diagonal tips onto `REACH_MAX`; at LOD2 a
jasmine, cucumber, pea or climbing-plant crown came out at 0.865-0.893 of its diameter on
some seeds. Pinning before the fit was rejected: the larger axis-aligned box made the fit
scale every leaf down, and a tall birch fell below its foliage-coverage gate. Only LOD2 is
pinned; beyond 45 m a leaf turned about the trunk is not seen, and LOD0/1 pass every seed.
(3) **A spring bulb has a leaf window of its own** (`Traits3D.leaf_months`: crocus and
daffodil February-June, tulip March-June). The deciduous rule would have made it bare in
February and leafed all summer; its 14-day ramps replace a step on the 1st, and a dormant
bulb is not `evergreen`. At LOD2 its scapes now live in the flowers part, so July shows
neither leaves nor bare stalks. (4) **The forge cache keys on 2 % geometric size buckets**
(`cache.QUANT_STEP`, `quantised_size_cm`) and stretches a hit to the day's exact height and
spread (`Mesh.scaled`, inverse-transpose normals), so a growing tree keeps one shape for a
bucket instead of being re-forged and re-randomised every day: a 90 % growing season costs
about 65 builds, not 365, and every day's height and spread stay exact. Without a cache the
exact size is built unchanged. (5) **Each fruit carries its own phase** (`accents.with_phase`)
and the fruit part's season opacity is the ripeness progress `0.55 -> 1`, so a crop ripens
one fruit at a time instead of all of it appearing on the harvest window's first day.
Beyond 45 m (**#948**) a flowering or fruit-bearing LOD2 plant (other than a pod) keeps a
sparse crop of large,
single-sided colour patches (`accents.build_far_accents`, at most 64 triangles per family,
inside `REACH_MAX`) whose colour comes from the recipe's own `flowers`/`clusters`/`puffs`/
`umbels`/`fruit` table, with a flower's normal leaned about 30° to the sky and its colour
lifted by up to ×1.35 with a hue-preserving peak clamp at 0.9 linear, so a low sun does
not turn its shade side mauve. A canopy
that has a far crop reserves 64 LOD2 triangles for it; a leaf-only canopy keeps the old 16
and its full foliage. A sunflower's builder-placed head gets the same far patch at its stem
tips; pods and root crowns have no far cue and pods ripen by phase. A crown tint was rejected: it needs a per-item LOD channel through the host
and QML, and it would tint the real flowers at close range. (6) **Live regrowth never downgrades
an already-forged plant to a v0 silhouette (#995):** `Scene3DController` asks
`ForgeWorker.prepare_for_sync` for prepared `PartSpec`s before `SceneSync.apply`, returning a
stretched warm 2 % bucket hit immediately (and keeping its `_applied_state`), stretching the
last forged mesh on a cold bucket miss while the background worker builds the new bucket, or
forging a newly appearing dated plant directly when the scene is already forged; `Workspace`
also evaluates seasonal uniforms on every `SimClock.date_changed` tick and harvests up to 16
plants per `_step_forge` turn. (7) **Toolbar playback holds quality, defers RHI cache drops
and skips hidden 2D work (#996):** while `SunSimToolbar` playback runs, `Workspace` holds
`LookController.hold_preset` and defers `QQuickWindow.releaseResources()` (and resets the
auto-quality sample window during pipeline passes and `ForgeWorker` uploads), `SunShadowController`
skips 2D shadow polygon solves in pure `VIEW3D` mode without `DrapeMode.SHADOWS`,
`CanvasScene.refresh_timeline` invalidates only plants whose canopy radius changed, and
`GardenPlannerApp` defers heavy 2D date diagnostic sweeps until playback stops (PF-L3D-38).
**No `.ogp` format change.**
FR-3D-FORGE-01/02/03/05/06/07, FR-3D-LIVE-01; tests `tests/unit/test_plant_forge_bloom.py`,
`tests/unit/test_plant_forge_l31.py`, `tests/unit/test_phenology.py`,
`tests/unit/test_plant_art.py`, `tests/unit/test_scene3d_mesh.py`,
`tests/unit/test_scene3d_plants.py`, `tests/unit/test_quick3d_qml.py`,
`tests/integration/test_plant_forge_workspace.py` and the 40 golden
tree references (their foliage colours were re-measured once, for #969).

## ADR-064 addendum 2: species forms from the plant's own size (#949, #956, #960)

**Status**: Shipped in [v1.41.3](https://github.com/cofade/open-garden-planner/releases/tag/v1.41.3) after owner acceptance (2026-11-23; [PR #998](https://github.com/cofade/open-garden-planner/pull/998)).

**Context**: the Forge had one palm and one conifer silhouette. A dwarf fan palm
therefore got the windmill palm's bare 0.64-height trunk, a Scots pine got a spruce
cone, and a grape vine on a pergola stayed a column at the post because the support
resolver only knew a rectangle's edge.

**Decision**:
1. **The palm's trunk is a function of the plant.** A palm at or below 160 cm, or one
   whose canopy diameter is at least 1.5 times its height, is the dwarf/clumping form:
   `trunk_share = 0.08`, half the trunk rings, three more fronds, gentler lean
   (`0.05..0.16` vs `0.14..0.34`), and ascending fronds clamped above ground so the trunk
   base stays grounded at `z = 0` across all LODs. A taller palm keeps
   `max(crown.trunk_share, 0.64)`. One builder (`plant_forge/woody.build_forged_palm`),
   chosen from the recorded size.
2. **The Scots pine is an `umbrella`.** `traits3d` gains the named crown shape;
   `build_forged_conifer` (`plant_forge/woody.py`) gives it a broad lower crown, a
   flat-topped head (broad to 80 % of the crown), a short narrow needle (recorded at
   6 cm, width ratio 0.18; the crown-area budget may lengthen it, not widen it), and a
   needle spray that covers each branch to its tip while the wooden branch stops at
   85 %, so no bare spokes show. Other conifers are unchanged.
3. **A pergola climber follows the rafters.** `climbers._support_segments` asks
   `core/pergola.layout` for the pergola's own rafters centred on the footprint bounding
   box, `_concrete_support` records the pergola centre in the plant's local frame, and
   `build_forged_climber` climbs the post to the rafter deck before fanning overhead along
   the nearest rafter and inward across neighbouring rafters within the plant's canopy
   radius. A pergola too small for that layout keeps its outline; trellis and path supports
   are unchanged.
4. **The Japanese maple's leaves are small** (`recipes.py` leaf scale 0.45, from 0.65),
   so its crown is not a mass of large diamonds. The green canopy's tip weight stays
   #994's 0.43, measured over green-leaved sprites only.

**Alternatives rejected**: a second palm builder (two silhouettes to keep in step);
scaling a tall palm down (the trunk stays, the fronds would sink); a pine palette-only
change (the cone is geometry); a pergola's bounding rectangle (the very shape that made
the vine a column); a saved support segment (the support is transient and must follow
the pergola when it moves).

**Consequences**: no `FILE_VERSION` change; no new dependency. The forms are runtime
only. Pinned by `tests/unit/test_plant_forge_l32.py`
(`test_a_scots_pine_is_an_umbrella_not_a_spruce_cone`,
`test_a_dwarf_palm_is_trunkless_and_a_tall_palm_is_not`),
`tests/unit/test_plant_forge_l34.py::TestL34ClimberSupportResolution::test_a_climber_on_a_pergola_is_trained_along_a_rafter`,
`tests/unit/test_plant_art.py` (the crown-shape set), and
`tests/unit/test_scene3d_plants.py` (the measured tip weight).

## ADR-064 addendum 3: the flower cloud, flowers in proportion to the plant, and #940's loose ends (#971, #972, #974)

**Status**: Proposed (branch `pkg3d/flowers`); awaiting the 3D review and owner acceptance.

**Context**: #940 made flowers show. Its reviews left three things open: a flat flower
budget that let small plants carry ten times their own triangles in flowers (#972), five
loose ends and no rendered half-open bloom (#971), and the close-up defects plus one
owner question - is a cherry in bloom a green crown with pink along its branches (the
measured botanical reading, leaf share 0.18) or a pink cloud (#974)?

**Decision**:
1. **The owner's flower cloud (2026-11-19, `ogp-lush-cinematic` §8).** A tree in bloom
   should be beautiful first; a slightly overdrawn botanical truth is accepted for it
   ("botanisch etwas überzeichnet"). Every plant that flowers before its leaves
   (`Traits3D.flowers_on_wood`: cherry, plum, peach, magnolia, forsythia) carries fewer
   leaves in bloom (`_PRECOCIOUS_BLOOM_LEAF_DENSITY`: 0.10 / 0.08 / 0.07 / 0.06 / 0.05,
   from 0.18 / 0.12 / 0.10 / 0.08 / 0.06); the three blossom fruit trees' spurs cover
   0.45 of the crown's surface (was 0.30) and a blossom tree's flowers may take 0.55 of
   the LOD's budget (`accents.FLOWER_CLOUD_BUDGET_SHARE`; others 0.4), half of a spur
   tree's flowers standing on the crown's shell, each tied to its nearest wood by a bark
   twig at LOD0 no longer than 25 cm (`CLOUD_SHELL_SHARE`, `CLOUD_REACH_CM`: on the
   branches alone the crown stayed a skeleton with pink along it; untrimmed, the twigs
   ran to 1 m and fanned out like the forsythia's spokes). Shrubs and perennials keep their cover. Apple and pear, which
   flower among unfolding leaves, carry half their leaves in bloom
   (`_UNFOLDING_BLOOM_LEAF_DENSITY`, judged on an A/B at 3 m as the owner suggested), their
   flowers staying on the leaves. The cloud is a look decision: no height, spread, date,
   position or sun moved, and the frost gate holds.
2. **A plant flowers in proportion to the plant it is (#972).** `accents.flower_triangle_cap`:
   a plant's crown flowers and clusters take at most its archetype's share of its OWN wood
   and foliage triangles (`FLOWER_SHARE_OF_PLANT`: 1.0, a climber 0.8; a mound at 0.6
   halved the cottage garden's rose on its day), at least 640 (LOD0) / 240 (LOD1), never more than
   0.4 of the LOD's budget - the cloud keeps item 1's share. A crown flower of radius
   ≤ 2.5 cm draws one triangle a petal at LOD0 too (`SMALL_FLOWER_WEDGE_CM`). Bulbs and
   the sunflower place a bounded few of their own. Plans at LOD0, every plant forged:
   see §8.29.11 and `tests/integration/test_plant_forge_flower_budget.py`.
3. **#940's loose ends (#971).** `accents.with_phase` raises on a vertex count that does
   not split per phase; `core.scene3d.mesh.UV_CONTRACT` is the one statement of what a
   plant part's uvs carry (sway phase for leaves, bloom/ripening phase for flowers and
   fruit) and every reader names it; a tender plant's bloom opens over the ten days after
   the last frost and fades over the ten before the first (the lower of the window's and
   the frost season's ramps, inside the season only); flowers and fruit between 0 and 1
   of their season sway while the wind's clock runs (`qml/flower_door.vert`: the one
   `plantSway` block, then the phase collapse); a render-tier case draws a cherry at bloom
   0 / 0.5 / 1 (`tests/integration/plant_forge_bloom_driver.py`). A bulb's LOD2 scapes in
   its flowers part was already #963's.
4. **Flowers from close by (#974).** A crown's wedge flower shades as one gently domed
   disc (`WEDGE_DOME_BEND`) whose wedges overlap (`WEDGE_RING_SHARE`); a forsythia's twigs are young olive shoots of 0.12 cm
   (`young_shoot_linear_rgba`, from the olive palette); clusters stand in the crown's top
   half, a lilac's as an upright panicle twice as tall as wide on a tapered body and the
   others as domed trusses (`accents.cluster_form`); a magnolia's tepals are in-curled
   spoons (`FlowerTraits.tepal`), lit as thin sheets (with the goblet's outside normal
   their shade side went dark mauve); the
   terraced-house example's stored orbit circles the garden's centre, not the plot's
   (`ORBIT_TARGET`, generated).

**Alternatives rejected**: a cover rise alone for the cloud (the cherry's flowers sat at
the budget cap with enlargement saturated - cover was a dead lever there); a flat lower
budget share for every plant (cuts a blossom tree and a chives clump alike); one normal
per wedge flower exactly (`_fix_vc_flat_normals` would replace it with each petal's
winding normal - the very facets it was meant to remove); a sway added to `screen.vert`
(the roofs', water's and built parts' doors share it and have no sway uniforms).

**Consequences**: no `.ogp` format change, no new dependency. The terraced-house example's
stored orbit target moves (generated file). The golden trees' wood, foliage and fruit are
unchanged; the flowers of the blossom species moved. FR-3D-FORGE-05/06/08,
`tests/unit/test_plant_forge_bloom.py`, `tests/unit/test_quick3d_qml.py`,
`tests/unit/test_scene3d_wind.py`, `tests/integration/test_plant_forge_flower_budget.py`,
`tests/integration/test_plant_forge_workspace.py`, `ogp-lush-cinematic` reference 023.

## ADR-064 addendum 4: a hold band at the LOD thresholds (#808)

**Status**: Proposed (branch `pkg3d/polish-808`); awaiting the 3D review and owner acceptance.

**Context**: `select_lod` switched at hard 18 m / 45 m (the floors of addendum 8 now).
The 3D promo survey (#808) found
that a live camera moving near a threshold swapped a plant's mesh on every move across
it (a recorded orbit had 0 pops in 171 frames: only live motion is affected). Measured
on one apple tree: 20 round trips of +-2 % across either threshold swapped the mesh 40
times.

**Decision**:
1. **One-sided band.** `lod.select_lod_held(distance, previous)` keeps the finer
   `previous` while the distance stays within `threshold x (1 + LOD_HOLD_BAND)`
   (0.10: 19.8 m, 49.5 m) and takes the finer level at the nominal threshold. So a plant
   is never coarser than `select_lod` says - the oracle the agent and tour scenarios
   check (`view3d_capture_driver.scenario_agent_detail`, `scenario_detail`) - and the
   rule is idempotent (`prepare_for_sync` and `submit_record` both score a plant).
2. **The band is the view camera's own memory.** `ForgeWorker` remembers the level
   the view's camera alone chose per plant (`_camera_lod`), never the level applied.
   With the applied level as the reference, a level an agent's eyes (#736) or a tour's
   flight had made finer would stay held inside the band after they end, breaking
   "the normal LOD pass tidies up". An agent's eyes still give
   `min(view level, select_lod(agent distance))`; a flight still gives
   `select_lod(flight distance)` alone - both exact and history-free. `force_lod`
   bypasses the band.
3. **Cost.** On the bench plan 0-8 of 61 plants lie in a held ring per board camera;
   if all were held, +51k triangles on 178k for the December camera, +0-17k for the
   others (each ring plant pays LOD0 against LOD1, or LOD1 against LOD2).
4. **A blossom tree in bloom keeps LOD0 to 24 m** (the package's 3D review, #971). At
   LOD1 a plant's flowers get only the triangles its wood and foliage leave
   (`accents.attach_accents`), so the 0.55 cloud share never applies: a cherry became a
   green crown with ~50 cm discs (flower pixels 4.98 -> 3.80 % on the spring orbit). The
   spring garden's own stored orbit passes its trees at 12.4-22.9 m, and at 18 m the
   cherry spent 36 % of the loop at LOD1, plum 55 %, magnolia 53 %, two swaps each. A
   plant with `Traits3D.flowers_on_wood` takes `BLOSSOM_LOD0_MAX_DISTANCE_CM` (2400) as
   its LOD0 reach; LOD1/LOD2 keep their thresholds. Apple and pear flower among their
   leaves and keep 18 m.
   - **The view's camera and an agent's eyes** take it while the plant blooms, by a bloom
     band (`lod.blossom_reach_held`: taken at bloom 0.15, given up below 0.05, remembered
     per plant in `ForgeWorker._blossom_held`). The first rule, `bloom > 0`, fired at
     0.7 % bloom, two days before the flowers show (a cherry reads 0.007, 0.061, 0.156,
     0.43 on 1-5 April), and a scrub between a bare day and those first percents swapped
     the crown at every crossing (10 for 10; senior review round 2). The band moves the
     switch to visible bloom and keeps it through a scrub inside the band (an in-band <->
     open scrub swaps once); a scrub across the WHOLE band still swaps at each crossing,
     as a reach that follows the bloom must.
     The date is the phenology the worker holds, so a scrub's new bloom reaches the LOD
     at the next snapshot (the next camera move or regrow pass).
   - **A flight** takes it for every such plant, bloom or not (`_flight_reach`): a date
     tour regrows its plants under fixed eyes, and a reach that followed the bloom popped
     a cherry 21.5 m from the eye twice in a year lapse - against `fly_path`'s "no plant
     changes its leaves in mid-flight". The price: a bare blossom tree 18-24 m from a
     path keeps LOD0 for that flight.
   - **Cost**: +10-18k triangles per plant in the 18-24 m ring (cherry 24.0k against
     5.9k, magnolia 16.1k against 5.9k, forsythia 14.1k against 3.9k); the spring
     garden's seven blossom plants, if all stood in the ring at once, +87k.
   `tests/unit/test_forge_blossom_lod.py` (each case seen failing without it).

**Consequences**: 20 round trips across a threshold swap the mesh once
(`tests/unit/test_forge_lod_hysteresis.py`: 40 before). A plant just beyond a threshold
may show the finer level when the camera came from inside, the coarser one when it came
from outside - by design. FR-3D-FORGE-03, §8.29.11, PF-L3D-45.


## ADR-064 addendum 5: a 3D form that is not the recipe's archetype letter (#1196)

The cactus sprite is a `barrel=True` recipe whose `a` is `"rosette"` — the 2D
generator draws a ribbed disc from that letter and the flag. The forge read only the
letter, so the plan drew a cactus and eye level forged a mound of broad leaves (the
owner's manual test on PR #1196). The letter describes a top-down layout; it cannot
carry a 3D form.

**Decision.** `Traits3D.archetype` is the 3D form and may name a form that is not in
the 2D recipe tables. A barrel recipe promotes it to `"cactus"` (the recipe's `a`
stays `"rosette"` for the sprite generator and the v0 silhouette map). The forge
builds `core/plant_forge/cactus.py`: a ribbed lathe from the recipe's `n_out`, a
barrel when height ≤ 2.1 × radius (1.05 × spread) and a column otherwise, side arms in opposite
pairs of equal reach (a lone arm makes the fit's bounding box lopsided and its
`REACH_MAX` clamp shrinks the plant), pale areole discs and spines, and no seasonal
part. The form is green from the ground up; its body is the foliage part, not wood.

**Consequences.** The forge covers 14 forms (the 13 recipe archetypes plus `cactus`);
`ARCHETYPES`/`ARCHETYPE_BUILDERS` stay 13 because they describe the 2D tables. The
cactus recipe is no longer in the herbaceous sweep's parameter list; its gate is
`tests/unit/test_plant_forge_cactus.py` (traits, plan, 3 sizes, LOD counts, ribs, no
season, seed variety) plus the forged-part assertions in the two #1196 integration
tests. The 2D sprite, its golden and the sprite generator are unchanged.

The 2D sun model reads the same form: `crown_shadow_shell` returns the body's
ellipsoid (0.85 × the canopy radius, from the ground to the top) instead of the
footprint prism, and `tests/unit/test_tree_crown_shadow.py` pins it. The arms are not
separately cast — the approximation every plant crown shell makes.

The caster walk asks for that shell for every plant kind, not only TREE items: a
catalog cactus is a SHRUB and an assigned one can stay a PERENNIAL. A cactus is never
marked `is_tree` — its body reaches the ground, so its cells are not ground under a
crown.

The shell is kept only for a TREE or a cactus: every OTHER non-tree plant keeps its
footprint prism (a canopy, conifer or palm sprite assigned to a shrub or perennial
must not become a raised crown). `tests/integration/test_sun_map_and_time_shadows.py`
pins the cactus path and that non-cactus control.

## ADR-064 addendum 6: a palm's crown is a rosette of pinnate fronds (#1209)

The forge palm drew its crown as `micro_leaves` diamonds: each "leaflet" was a flat
kite whose long axis `micro_leaves` chose at random around an outward normal, with no
rachis at all. At the Date Palm's 762 cm radius those cards were 2-4 m long, and the
builder's fixed counts (15 fronds x 12 pairs at LOD0, 7 x 3 at LOD2) left a bare trunk
with a handful of broad cards — 3-15 % of the LOD triangle budget. The trunk radius
also followed a tree's `0.028 x height x 1.4` ratio: 1.2 m at a 30.5 m date palm.

**Decision.** A palm's crown is built as a rosette of true pinnate fronds. Each frond
is a green rachis tube swept along a parabolic arch plus two rows of narrow pinnae in
a V; a pinna's long axis follows its own direction (a new `_pinnae_geo`, not
`micro_leaves`, whose random long axis is right for a canopy and wrong for a feather).
A few upright spear fronds close the top, so the fit keeps the crown at the plant's
height instead of stretching the bare trunk. The trunk uses a palm's own thickness:
`min(max(0.010 x height, 0.06 x radius, 1.5 cm), 23.9 cm) x (trunk_base_ratio / 0.028)` raw base radius (the bundled ratio's fitted base ring measures 30.0 cm on the tested 30.5 m date palm; a saved ratio scales the whole trunk) with fine
leaf-scar rings, never the tree ratio. Counts per LOD are (fronds, pinnae, rachis
segments, rachis sides, trunk rings, trunk sides): 30/20/6/4/26/8, 20/12/4/3/12/6,
12/7/3/3/6/4 — 4,488 / 1,668 / 632 triangles, well inside the 25k/6k/800 budgets.

**Consequences.** All three bundled palms resolve to the one `categories/palm` recipe,
so all three get the form; a species-specific fan-form variant would need a species
recipe/sprite and is not claimed here. The 2D sun model's open-frame/crown-shell rules
are unchanged (a palm's 2D crown shell already follows its sprite). The existing
dwarf/tall rule (#949) and every LOD cap/ordering test stay green. Pinned by
`tests/unit/test_plant_forge_l32.py::test_a_palm_crown_is_pinnate_feathers_not_a_few_cards`
and the palm rows of the LOD/dwarf tests. The opening view's ground framing (#888) can
still start a mature 30.5 m palm's crown above the first 3D frame on a small plan; that
is the camera's rule, not the palm's form, and is tracked separately (#1223).


## ADR-064 addendum 7: a palm crown is a deep tiered dome, not a flat rosette (#1209 manual test)

Addendum 6 replaced the random leaf cards with pinnate fronds, but the owner's manual
test still rejected the result: every frond attached at one point, so the crown read as
a flat umbrella of fern-like blades; a bright green open crown-shaft frustum read as a
cup; and the trunk was a smooth orange pole. The mesh had a plausible depth/width ratio
but its mass sat in one shallow layer, and the lower fronds were hidden inside the
middle ones. A crown is not a rosette.

**Decision.** The palm crown is a deep, tiered dome. Four interleaved whorls attach over
a crown boot (2.2-2.9 m, about 0.095 x height on the tested 25-30.5 m Date Palms; under
automatic placement capped at `0.52 x radius`, so 95.2 cm raw on the narrow 3050 / 183 cm
Mexican Fan Palm, whereas a custom 0.85 `trunk_share` grows that raw boot to 329.4 cm to
fill the requested head room). For the bundled `trunk_share` default (0.62), automatic
placement sets the trunk top at about 0.74 x height on the tested Date Palms; a custom
saved `crown.trunk_share` overrides that directly before fitting (`height x trunk_share`,
clamped to 0.35-0.92 x height) so narrow palms also move visibly, while every frond and
pinna vertex is clamped above raw ground (`z >= 2.0 cm` on rachis nodes, `>= 1.0 cm` on
final foliage) so low custom shares never lift the trunk base off `z = 0`. At LOD0, 15 old
skirt fronds hang from the bottom of the boot (`elev0` -0.10..0.15 rad, `bend` 1.5-1.8,
arc 1.00-1.15 x radius), 19 wide middle fronds arch from 0.30-0.62, 14 young fronds bridge
0.64-0.86, and 9 upright spears close the top. Fronds use golden-angle phyllotaxis and an
integrated arch (`theta(s) = elev0 - bend * s**p`) with a small azimuthal twist and upward
dorsal frame (`tangent x side`). Pinnae are 0.165 x radius raw (fitted max ~0.96-1.02 m at
r=625 cm and ~1.18-1.24 m at the 7.62 m Date Palm), 42/26/11 pairs per side at
LOD0/LOD1/LOD2, angled forward in a V; LOD0 folds them (5 vertices / 4 triangles), LOD1
uses diamonds with no interior tuft, and LOD2 uses one-triangle serrated plume blades
plus a 32-blade dark interior tuft whose blade roots stay inside the boot's inscribed
radius. The crown is recentred before the trunk is built, so `fit_forged_parts` sees
`cx == cy == 0` and its 18 %-height collar cannot kink the trunk.

The bright crown-shaft frustum is gone. A dark olive-brown crown boot with clasping
frond-base wedges lives in `PART_WOOD`, capped at both top and bottom (`cylinder_geo`
`cap_top=True, cap_bottom=True`) and hidden by the frond bases, so neither above nor below
views see an open cup. The bundled `categories/palm` recipe uses `BARK_SHINGLE` in
`traits3d.py`, and `_palm_trunk_geo` derives both collar and groove ring bands directly
from `bark_linear_rgba(traits.branching)` (single `bark_shade` application), so custom
`bark_color` and `bark_shade` overrides visibly drive the trunk colour. The trunk is a
palm's own: `min(max(0.0086 x height, 0.044 x radius, 1.5 cm), 21.5 cm)` raw base radius
(about 20-24 cm fitted on the tested Date Palms), tapering to about 63 % at the crown,
with 38/20/6 stepped leaf-scar rings and 5.8 % relief.

Counts per LOD are **48+9 / 32+7 / 14+3** main+spear fronds: **22,160 / 5,310 / 744
triangles** (the removed #1209 LOD1 tuft accounted for 108 triangles), inside the
25k/6k/800 caps. On the tested 25-30.5 m Date Palms the crown's measured depth is
0.43 x height (0.42 H at LOD2) and its widest quintile is the 40-60 % band; the crown is
deliberately deeper than addendum 6's 0.25 x height cap. The 2D
sun/shade caster path `crown_shadow_shell` is untouched (the forge change does not alter
the sun map's crown shell). The three bundled palms still share `categories/palm`, so
the narrow Mexican Fan Palm gets the same pinnate crown; a species-specific palmate fan
would need its own species recipe/sprite and is not claimed here. The opening camera can
still crop a mature 30 m palm (#1223). Wind sway is computed by `foliage.vert` directly
from vertex position (`v.y / h` and `length(v.xz) / r`) and uses `UV.y` for flutter phase;
each rachis node carries a shared dorsal normal (`node_up`, averaged from adjacent
segment `tangent x side` normals) assigned uniformly to the start/end rings meeting at
that joint, and each pinna root interpolates those same rachis node normals at its `s`
with `uv.y = 0`, so normal-aligned flutter moves adjacent stem segments and leaflet roots
together with their joint centres at zero separation (a bent joint's own rim vertices can
still differ by about 1 cm at rest at LOD2), and without inflating/inverting the thin tube
(~1 Hz stem blink).

**Pinned by** `tests/unit/test_plant_forge_l32.py::test_palm_crown_is_layered_volume_with_short_pinnae_and_ringed_trunk`
(deep layered volume, widest band above low band, uniform per-ring dorsal rachis and upward
pinna normals, 0.18 r / 140 cm pinna bound, kink-free trunk centreline signed slope, closed
boot bottom cap, emitted LOD2 interior tuft roots inside the emitted boot, budget ordering),
`test_palm_custom_bark_color_and_shade_drive_trunk_color`,
`test_palm_custom_trunk_share_moves_crown_and_trunk_top` (lowest foliage and actual
trunk-to-boot joint), `test_palm_low_custom_trunk_share_keeps_trunk_grounded`,
`test_palm_rachis_joints_and_pinna_roots_share_wind_flutter_normals`, and the
older palm tests: `test_a_palm_crown_is_pinnate_feathers_not_a_few_cards`,
`test_a_palm_recipe_trunk_ratio_still_thins_the_trunk`,
`test_a_dwarf_palm_is_trunkless_and_a_tall_palm_is_not`, the LOD caps/ordering and the
catalog Date Palm integration test. The renders that judged it are `palm_hero_lod0/1/2.png`,
`palm_low_lod0/1/2.png`, `palm_side_lod0.png`, `palm_top_lod0.png` and wind-time capture
sequences from the scratch forge driver (not committed).


## ADR-064 addendum 8: a plant's LOD follows its size on screen (#1209 manual test, #1225)

**Context**: the owner's manual test of the rebuilt date palm found the coarse interior
crown inside the crown. The view's orbit stood close enough that the 30.5 m palm was
`LOD2` - 14+3 fronds and the 32-blade interior tuft - while it filled half the picture:
a plant 40 % of the viewport high was drawn with the far-distance mesh. The fixed 18 m /
45 m thresholds suit a 2 m shrub, not a 30 m palm; the same too-early switch made every
tall tree in the plan look coarser than its screen size warranted.

**Decision**:
1. **The reach scales with the plant.** `lod.lod_reaches(height_cm)` returns
   `(max(18 m, 1.2 x height), max(45 m, 18 x height))`: LOD0 while the plant's top still
   stands about 114 % of the viewport high (it overfills the frame), LOD1 while it stands
   7.6 % (the workspace
   camera's 40 deg vertical FOV). LOD0 is deliberately close: an 8x8 grove of mature palms
   at a plan's overview is LOD1 (64 x 6,000 budget = 384 k triangles) rather than 64
   full-detail meshes (1.4 M at the review's 40 % reach), and LOD1's crown is what the
   owner's 50 m palm needed. The floors keep every plant at least as fine as before, so a
   small shrub's switch does not move in. `select_lod` and `select_lod_held` take
   `height_cm`; `ForgeWorker._score_record` uses `resolved_plant_height_cm` - the forge's
   own height, including the 4 m illustrative estimate - for both the midpoint and the
   reach. The rule is a height-and-distance heuristic calibrated for a centred, upright
   plant at the workspace's 40 deg FOV; it is not a pixel guarantee (a narrow-FOV agent
   shot or a wide, low canopy can show a plant larger than its height/distance ratio).
2. **Every camera surface uses the same reach**: the view's camera, an agent's eyes and a
   tour's flight; the hold band (addendum 4) applies beyond the plant's own reach. A
   blossom plant's 24 m floor is still a floor - the size reach can only lengthen it.
3. **A recording freezes the height.** A date tour regrows its plants under fixed eyes;
   reading each frame's grown height swapped a 3 m tree's crown from LOD2 to LOD1 at 60 m
   mid-recording (review round 5). `snapshot.growth_heights_cm` reads the growth model at
   the date range's two ends as `(shortest, tallest)` *(historical US-E8 linear note —
   superseded by ADR-037 addendum (#1309): `growth_heights_cm` now samples every interior
   observation date as well because pruning drops and peaks make PCHIP/Gompertz curves
   non-monotonic)*; the flight uses the tallest for the reach and each eye's height
   clamped into the midpoint span as the closest point it comes to that eye, and the LIVE
   camera's hysteresis is never written by the flight or by the tour's grown snapshots:
   the flight stays active until the restored-date pass is applied, then ends
   (rounds 6-9).
   `Workspace._flight_heights` passes the map, and
   `ForgeWorker.fly_path(heights_cm=...)` uses it for the flight; a plant not named there
   uses its current height. The live camera's hold band stays per plant
   (`LodSelector._camera_lod`); a ticket older than the last applied snapshot is dropped
   (`_Ticket.serial`), so a late grown record cannot rewind the restored scene.
4. **Measured consequences**: the 30.5 m date palm keeps LOD0 to 36.6 m and LOD1
   nominally to 549 m (the view's hold band can keep it to 603.9 m outbound; it was
   LOD2 beyond 45 m, now LOD2 begins only beyond 549 m); a 4.2 m
   tree keeps LOD1 to 75.6 m (it was LOD2 beyond 45 m); a 1.5 m shrub keeps 18 m / 45 m.
   LOD2 now begins, for a centred upright plant at the reference 40 deg view, only where
   a tree stands below 7.6 % of the viewport (a narrow-FOV shot can show it larger). The
   cost is the LOD1 mesh (5,310 triangles for the palm against 744 at LOD2) for a plant
   large enough to show it; the per-plant caps and the cache are unchanged, and the
   300-model scrub test (forced LOD2) is unaffected.
5. **The LOD1 interior tuft is gone.** The owner's second manual test found the 54 blades
   (2.4-3.5 m on the 30.5 m date palm) read as a coarse second crown inside the palm at
   30-60 m; LOD1 keeps 32+7 pinnate fronds and no tuft (`_PALM_CORE_BLADES[LOD1] = 0`),
   so LOD1 is 5,310 triangles and the 8x8 grove is 339,840 instead of 346,752; LOD2 keeps
   its 32-blade far fill.

**Pinned by** `tests/unit/test_plant_forge_lod.py` (a 30.5 m palm at 50 m is LOD1, at its
own LOD0/LOD1 reaches and one centimetre beyond; a 1.5 m plant keeps the floors; the
selector gives the height to the camera, flight and agent; the live camera memory is per
plant and survives a small height change),
`tests/unit/test_forge_lod_hysteresis.py` (a 4.2 m tree at 50 m keeps LOD1 where the old
45 m floor dropped it to LOD2; a date tour's frozen height keeps LOD1 while the geometry
grows 3 m -> 5 m and leaves the view's own LOD after the restored pass; an undated flight
keeps the band's hysteresis; a flight does not prune the live blossom hold; a flight
measures from the closest midpoint of its height span; a record without a stored height
uses the forge's 4 m estimate; the band is one-sided and idempotent with a height),
`tests/unit/test_plant_forge_l32.py::test_the_lod1_palm_has_no_dark_interior_tuft`,
`tests/integration/test_scene3d_snapshot.py::test_a_tour_s_height_bound_is_the_taller_end_of_its_range`
and `tests/integration/test_plant_forge_workspace.py::test_a_mature_palm_grove_at_plan_overview_keeps_lod1_and_a_bounded_mesh`
(the 8x8 grove in the engine: 64 LOD1, 339,840 triangles).
FR-3D-FORGE-02/03, §8.29.11.

## ADR-064 addendum 9: protect baseline crown and seasonal budgets (#1232)

Budget prediction is split from emission into `core/plant_forge/budget.py`: immutable
`ForgeAllocation` / `AccentAllocation` records, `DetailDemand`, pure seasonal unit
demand/cost/cap helpers and `plan_accent_family` / `plan_forge_allocation`, a fixed
number of integer steps with no geometry forging or random draws. A canopy plans after
actual wood cost: the reference coarse crown (fixed 2-triangle reference leaf estimate,
`REFERENCE_LEAF_TRIANGLES`) and each baseline-visible seasonal family's original
attainable cover are protected first; extra detail spends only spare triangles and
only in complete flower/cluster/fruit units, using a cheaper complete representation
or skipping when a unit cannot fit. The emitters share the same helpers, preserve
phase per unit and crop order, and no longer prefix-cut a combined triangle array.
The LOD2 far reserve remains 64 triangles with a far crop, 16 otherwise, and
`include_accents=False` keeps its structural cache convention. `diagnose_forge_plant`
returns `ForgeDiagnostics` with planned and emitted counts and no mutable cache
bookkeeping; the cache key includes the detail demand. The default path stays
byte-identical (no golden changed). Measured on cherry 550 × 260 seed 303 LOD0:
injected demands 0.8/0.5/unlimited all total 25,000 triangles with flowers still
13,624 (previously 9,578 at 0.8 and 0 at 0.5); apple unlimited keeps 9,930 flower
triangles; a 450-build canopy sweep's maxima are 25,000 / 6,000 / 800 with no partial
units or negative budgets. FR-3D-FORGE-10; pinned by
`tests/unit/test_plant_forge_budget.py`, the real-calendar phase-preservation case in
`tests/integration/test_plant_forge_calendar.py`, and the existing flower-budget and
blossom LOD suites.

## ADR-064 addendum 10: oak/birch habits, rosette whorls, conifer boughs and sculpted bulb flowers (#1231, #1238, #1242, #1243)

**Status**: Shipped in v1.55.10 (2026-12-20; [PR #1277](https://github.com/cofade/open-garden-planner/pull/1277)) after owner acceptance.

Four Plant Forge forms changed inside the existing caps (25,000 / 6,000 / 800 triangles),
public tools and file format; no new dependency, no schema change and no change to the
palm, hedge, grass, head, cactus or floating water-lily builders. The shared side-branch
socket cap (#1231) shrinks flared branch root rings across the forge, so the 40-tree
golden set keeps 15 entries byte-identical (apple, pear, maple, one willow, two olive) and
changes 25 (oak/birch 8, plum/cherry 8, magnolia 4, willow 3, olive 2); the mesh baseline
changes four keys (three oak, apple LOD0 wood) while tomato and lavender stay
byte-identical.

**Oak and birch habits (#1231).** `core/plant_forge/skeleton.py` adds a private immutable
`TreeHabit` record resolved by sprite (`tree_habit_for`: `oak`, `birch`, else
`NEUTRAL_HABIT`); neutral recipes and multi-stem overrides keep the legacy `grow_skeleton`
path byte-for-byte. A bounded primary plan is built in normalized
coordinates before LOD attraction and shared by all LODs: seed lean, staggered forks in
the crown's fork-height band, golden-angle azimuths, curved limbs with correlated bend and
signed terminal slope, and two finer orders. Oak reaches wider with more strong laterals
(horizontal share >= 0.65 at orders 1-2); birch keeps a persistent upright leader and
drooping terminal runs. Structure, fine-growth and foliage streams split from
`SeedSequence.spawn(3)` (neutral keeps its single stream). The visual interpretation
fields live in the habit record (leader persistence, fork band, lateral angle, widening,
droop, bend correlation, child counts, fine ends) while explicit crown trunk share, fork
count, lean and shape stay authoritative. The macro pipe model runs before a LOD0-only
second pass of ranked true terminal ends (oak 30 / birch 28 ends, 2-3 segments of
0.2-0.5 macro step, 3 sides, radius x0.58 per segment, floor 0.05 cm, capped by spare
nodes and the triangle budget after wood cost), so the trunk/base radii do not inflate.
Fork continuation is always the thickest child (planned continuation wins ties). The
terminal leader boost is damped to `1.0 + 0.6 * leader_persistence`, and the leader apex
is prepended to the fine-twig ranking, so the birch crown top tapers into twigs rather
than ending in a blunt 6.35 cm stub (measured apex z 916.8 cm, diameter 5.03 cm, two fine
twig children). The finished scaffold is sheared toward the recipe lean azimuth by at most
`LEAN_OFFSET_SHARE` of the reach. LOD thinning keeps order<=1 and the highest-importance
order-2 limbs at LOD1 and only trunk + main limbs at LOD2; the same main fork directions
cross LODs. When a caller's `max_nodes` is smaller than the bounded primary plan, the
working buffer grows to the plan size instead of broadcasting into a smaller array, and
the fine pass never adds more than its `max_fine_nodes` allowance. `tube.py` keeps
`limb_tubes` unchanged without fine nodes, builds fine twigs with 3-side frusta
concatenated after the macro tubes, and caps every side-branch chain root ring to
`min(parent radius, child radius * 1.15)`, removing the flared triangular socket collars
under birch limbs (parent/child ratios reached 5.83-10.90x before the cap).
Measured at 950/400 cm seed 7/303/1024: true terminals 59-83 -> 143-152 (oak) and
62-76 -> 120-249 (birch) at LOD0; post-fit terminal diameters drop from 5.6-6.9 cm to
1.19-1.34 cm minimum (oak) and from 4.1-4.4 cm to 0.77-0.82 cm (birch); oak 950/400 seed 7
grows 7,652 -> 9,952 triangles, birch 15,454 -> 20,368 (LOD0), LOD1 stays at 3,266 / 5,872
and LOD2 at 596 / 784. Direction in every seed/dimension at LOD0/1: birch downturned
terminal fraction (slope < -0.15) is greater than oak (0.88 vs 0.17, 0.81 vs 0.12, 0.78 vs
0.20 at 950/400; LOD1 0.64/0.75/0.63 vs 0.21/0.18/0.28), and oak's strong-lateral share is
greater than birch's (0.82 vs 0.68, 0.89 vs 0.74, 0.88 vs 0.71; LOD1 0.83/0.88/0.86 vs
0.66/0.65/0.64). All skeletons remain single-rooted acyclic with finite positive radii,
zero-length edges 0, parent radius >= child, a finer order beyond every principal limb
and thickest-child continuation. Pinned by
`tests/unit/test_plant_forge_l31.py::TestL31TreeHabits` (including the leader-apex taper,
side-branch socket cap and tiny-`max_nodes` survival), `tests/unit/test_plant_forge_review.py`
and the real date change in `tests/integration/test_plant_forge_calendar.py`; golden
changes are the 25-entry scope above (8 oak/birch entries from the habit and leader work;
the other 17 wood entries and their mounted blossoms from the shared socket cap) and four
baseline keys (three oak, apple LOD0 wood).

**Rosette whorls (#1238).** `traits3d.py` adds immutable `RosetteTraits` profiles
(`closed_heart` cabbage, `open_whorl` lettuce, `upright_ribbed` chard, `ruffled` kale,
`neutral` fallback) with explicit recipe cues (`heart`, `rib_color`, `rib_width`,
`n_out`) taking precedence over the species profile; `head`
(broccoli/cauliflower/artichoke), cactus and floating water lily keep their own builders.
Profiles set `blade_density` (cabbage 1.0, lettuce 0.68, chard 0.56, kale 0.82) and
one-sided reach `asymmetry` (cabbage 0.10, lettuce 0.24, chard 0.16, kale 0.24), with a
wider blade width wave (amplitude 0.30) and waviness 0.30 (lettuce) / 1.0 (kale).
`herbaceous.build_forged_rosette` keeps the golden-angle spiral and emits batched
three-rail strips (centre rib + two side rails, 4 triangles per longitudinal step) with
signed cup and roll, recomputed shading normals, edge waviness and a vertex rib tint.
Every rosette sets `n_micro = 0` at every LOD (no floating diamond filler anywhere);
non-pilot rosettes raise their three-rail blade counts to 42 at LOD0 and 24 at LOD1
instead. LOD1 reduces longitudinal samples before dropping broad wrapper leaves, LOD2
keeps a readable core and outer fan, and a deterministic per-stem neutral salt varies
`stagger`/`cup` for the neutral-profile species so no two recipes emit identical foliage.
`RosetteTraits.tip_width` rounds the blade width curve (a half-cosine rise and rounded
fall to the profile tip share instead of a spike), the outer rails are pulled back
`0.35 * half_w` along `-tangent` so blade tips are rounded rather than square-cut, and the
petiole splay uses `radial_prog = 0.22 * pre + 0.78 * u**0.92` with `stalk_share` 0.22
(ruffled kale) and 0.24 (upright chard). The basal crown stem is centred and low
(`lean_xy` 0.01-0.04 R, `z` 0.10 H) and translates rigidly with the foliage fit
(`collar_share=0.0`, disabling the ground-anchored collar ramp in `fit_forged_parts`), so
an asymmetric open fan keeps a vertical stem directly beneath its centred leaf bases
(tilt <= 10.7 degrees, base ring within 0.10 R) without a diagonal kickstand.
All 17 shared rosettes differ at 80/40/303, 35/20/7 and 100/35/1024 at every LOD (unique
foliage buffers 1 -> 17 of 17, 4 of 4 pilots; true top-view `(X, Y)` pilot IoU
0.649-0.746 / 0.676-0.808 / 0.637-0.787 and oblique IoU 0.604-0.787 / 0.605-0.703 /
0.597-0.764 where all were 1.0), fit inside the radius envelope with ground contact at
z = 0 and exact height. At 80/40 the pilot top-centre fill is 0.116-0.131 (all 0.153
before), centre max-z share 0.874-1.0, true top edge undulation 0.101-0.165 and oblique
undulation 0.154-0.221 (was 0.129 / 0.179). Pilot LOD0 foliage is 728-1,288 triangles /
38.7-68.4 kB (was 820 / 75.5 kB); 100 repeated cabbages cost 1.34 ms/plant, 129,800
triangles and 6,904,800 bytes (was 1.17 ms, 83,000 triangles, 7,610,400 bytes). Grass,
head, bulb and tuber control paths are untouched; pinned by
`tests/unit/test_plant_forge_l33.py::TestL33RosetteWhorls` (true top/oblique masks,
zero-filler assertion, distinct 17/17 foliage buffers and the centred/low basal stem
check) and the raised-bed edit/undo integration test in
`tests/integration/test_plant_forge.py`.

**Conifer boughs and folded sprays (#1242).** `woody.py` keeps `_ConiferBranch`,
`_ConiferSpray` and `_ConiferPlan`: branch wood uses 2-3 curved segments ending at s = 0.85,
the primary folded spray ends exactly at `branch.end` (tip error 0), and
`fit_forged_parts` uses `collar_share = 0.50` with `smooth_collar = True` so the
crown-centring offset blends over the lower half of both wood and foliage. Across the six
reviewer configurations x six seeds the measured maximum trunk-segment bend is 4.3 degrees
(juniper), 5.1 (spruce) and 5.3 (pine) (the old `collar_share = 0.18` kinked 10.8-44.7
degrees). Branch wood starts at 0.11 x trunk radius (was 0.28) and sags under its spray
(spruce -0.04 x bough length, pine -0.03, juniper bows +0.16 x bough length outward), so
the wood-end allowance ratio `dist / (0.30 x width + 0.5)` stays at most 0.537 (was 0.611)
without a brown spoke past the foliage. Every spray lobe is a narrow folded ribbon or flat
needle triangle rather than a broad fan: primary folded sprays (3 lobes at LOD0/1, 1 at
LOD2) use `primary_aspect`
0.050 spruce / 0.035 pine / 0.060 juniper (caps 0.28 / 0.20 / 0.30 of `base_len_ref`,
side-lobe scale 0.55 / 0.40 / 0.60, spread scale 0.65 / 0.55 / 0.65), measured primary
aspect <= 0.056 spruce / <= 0.039 pine / <= 0.067 juniper and half-fork span under 0.23 of
the bough length; the leader uses `leader_aspect` 0.055 / 0.050 / 0.090, measured <= 0.063
/ <= 0.057 / <= 0.103; secondary sprays use `secondary_aspect` 0.22 / 0.06 / 0.25
(`secondary_len` 1.5 / 1.0 / 1.45), measured mean/max 0.22/0.253 spruce, 0.060/0.0708
pine, 0.25/0.28 juniper. Pine secondaries are terminal single-lobe needles (bounds
0.55-0.99, style aspect 0.06) rather than 3-lobe fans spread from 0.45; at LOD0 they are
folded two-triangle needles and at LOD1/LOD2 flat one-triangle needles (`flat` in
`_folded_sprays_geo`), with a 2.4x base-length scale at LOD2 (`_PINE_LOD2_LENGTH_SCALE`).
Only secondary sprays grow with the area allowance at LOD0/1 (both
length and width); at LOD2 lengths stay fixed for spruce/juniper, secondary widths carry
the allowance and leader/primary/trunk widths are capped at 3.5x (`width_scale_other`),
keeping the tall spruce apex leader at <= 23.6 cm and aspect <= 0.217 (was an 89.9 cm,
`scale = 13.33` bowtie). Pine LOD2 instead solves width scaling over its longer baked
needle lengths toward 2.0x surface: final width/length is 0.220-0.235 mean and <= 0.276
max across the four owner pines (<= 0.336 and scale <= 4.75 across the six-size x four-seed
sweep), coverage is 1.116-1.171 surface on the owner pines (min 0.983 sweep, 784
triangles), and no needle is wider than long (was 1.08-1.30 width/length on the tall
0.14-aspect folded paddles). Juniper- and spruce-trunk fans are optional 3-lobed slim ribbons at LOD0/1
(single-lobed at LOD2, `trunk_aspect` 0.14 spruce / 0.22 juniper, 6 fans per tier at
LOD0/1 and 3 at LOD2, spruce above the lowest tenth, reach floor 0.06 x radius juniper),
measured trunk aspect <= 0.156 spruce with core width capped at 10.0 cm and <= 0.246
juniper; they are paid strictly from the budget after wood, leader and primary boughs (at
most one third of the leftover, thinned evenly across tiers, omitted when none fit), so
32-tier tall/narrow LOD2 crowns keep secondary coverage under the 800-triangle cap.
Secondary sprays sit at deterministic stratified positions along each branch (bounds
0.08-0.96 spruce, 0.55-0.99 pine, 0.0-0.98 juniper), allocated as whole units from the
exact measured base area (leader + primary + trunk fans) toward 1.6x surface area (2.0x for
pine LOD2), thinned whole-unit only, weighted by length x exposure. Each secondary fans
across its bough with an alternating lateral yaw of 0.45-0.85 rad, bough attachment heights
stagger by +/-0.35 `dz_tier` (0.65 juniper, 0.40 pine) and `gap_tier` is softened to 0.85.
Spruce secondaries
hang downward; pine secondaries are slim single needles ascending irregularly inside the
umbrella crown from the outer 55-99 % of each bough (bare orange inner twigs stay visible);
juniper secondaries mix `0.45 dir_h + 0.30 radial + U(-0.15, 0.65) up + N(0, 0.22)` in 3-D
with their origins jittered by +/-0.10 x `base_len`, filling the gaps between tiers instead
of forming vertical comb teeth. Every secondary is trimmed beneath the crown ceiling for
its final scale (LOD0/1 regenerate from the saved RNG state with the solved `scale_guard`,
up to five passes), including all three side lobes: pine and juniper use a radial headroom
dome `0.975 - 0.10 x (r / R)^2` and `0.975 - 0.14 x (r / R)^2` matching their bough domes
(spruce and generic keep 0.975), and pine at LOD0/1 additionally caps only tips that would
cross 0.94 h beyond 0.62 R before the fit's slight stretch/scaling (single slim needles
pointing outward from inner origins reached 0.74-0.85 R above 0.96 h on seeds 77/303 after
the 3-lobe fans were replaced). Measured over 60 pine cases (5 sizes x 4 seeds x 3 LODs)
every vertex above 0.96 h stays within 0.63 R (owner pines <= 0.56 R) and the 0.97-0.98 h
band holds 0 vertices (versus 140-295 shelf vertices at LOD1 and 19-52 at LOD2 before the
radial dome). Pine branches
end beneath a gently domed umbrella ceiling `0.93 - 0.10 x (b_len / R)^2` (+/-0.02) and
juniper boughs rise `0.65 - 0.25 x frac` x `b_len` beneath `0.93 - 0.14 x (b_len / R)^2`,
so no branch tip or needle plume sits on `height_cm` (measured pine branch ends
0.879-0.915 h; only the leader's single central tip vertex reaches the top on the owner
pines, with 1-2 vertices within 1 mm of the top across the 12 owner/bundled conifer
configurations, at radius 0.04-0.18 R across LODs / 0.05-0.09 R at LOD0).
Juniper carries a denser kind schedule (13 tiers x 7 branches at LOD0, 8 x 5 at LOD1,
4 x 2 at LOD2), an ovoid-column envelope `sin(pi x (0.12 + 0.86 x tau)) ** 0.58 x
(1 - 0.18 x tau)` full from near the ground, `trunk_share = max(traits x 0.25, 0.02)`,
tier-reach floor 0.06 x radius, attachment floor 0.015 h, end floor 0.02 h, and a slim
trunk `max(height x trunk_base_ratio x 0.6, radius x 0.012, 0.6)`; measured LOD0 foliage
starts at 0.01-0.64 % of height, fills 0.50-0.58 of its bounding box with zero empty rows
between 5 % and 95 % height, middle band width 0.95-0.99 of 2 R, lower band 0.40-0.60 of
the middle band, top 5 % band half-width 0.21-0.41 of the middle band (was 0.73-0.84 wide,
wider than the base), secondary weighted mean axis z 0.275-0.291 (22-23 % downward, 46-49
% below z = 0.3), weighted spray axis z 0.26-0.32 across all LODs, and the CPU ray-cast
test measures unshrouded trunk slices at 20 % (both owner juniper cases), 10 % tall
spruce, 0 % short spruce and 100 % on the umbrella pine's intentional bare trunk. The
straight spruce leader, adaptive tall-tree tier count and conservative generic conifer
remain. Palette tints clamp to [44, 232]/255 in sRGB and each spray carries its own wind
phase in UV.y, so conifers no longer flash as one unit; wind-only and season-only updates
keep the geometry unchanged (byte-identical rebuilds). Measured on tall spruce 877/127
seed 77: LOD0 wood 3,156 + foliage 21,828 = 24,984 triangles (cap 25,000), LOD1 5,980 and
LOD2 784; across the 12 owner/bundled conifer configurations x three LODs the totals are
22,992-24,984 / 5,980-5,984 / 784 and area/surface ratios are 1.185-1.817 / 1.06-1.414 /
1.116-1.787 (all >= 0.8). Tall spruce 877/127 keeps the leader tip at 877.0 cm (axis z
0.9999) with 490-501 occupied rows across six seeds at LOD0, 511 at LOD1 and 505-511 at
LOD2, maximum vertical gap 0-2 rows at LOD0 and 0 at LOD1/2, and 39 top-band (8 %) rows.
Scots pine keeps its umbrella: the foliage crown starts at 53.5-53.7 % of height at LOD0
(52.8-56.9 % across LODs), LOD0 0.6-0.8 h crown width is 1.41-1.71x the 0.4-0.6 h band and
the top 5 % band half-width is 0.43-0.48 R (was 0.90-1.04 R sheared flat at `height_cm`);
juniper LOD0 weighted spray axis z is
0.285-0.300, spread 0.679-0.681 and secondary aspect 0.250-0.251. Kind mean spray axis z /
spread / aspect is spruce -0.808 / 0.50 / 0.22, pine +0.664 / 0.90 / 0.06 (raw mean 0.060,
max 0.0708) and juniper +0.298 / 0.68 / 0.25. Pine's change leaves spruce and juniper
geometry byte-identical: SHA-256 over wood + foliage positions, indices, UVs and colours
matches the pre-retest build in all 8 owner/bundled spruce+juniper cases x 3 LODs (24 hashes; 72/72 across the independent 24-case review sweep). Pinned
by `tests/unit/test_plant_forge_l32.py` (including the trunk-base kink, trunk-shroud,
tall-narrow LOD2 cap, `test_conifer_sprays_stay_narrow_without_palm_blades`,
`test_juniper_is_a_dense_ovoid_bush_not_a_bare_pole`, the pine domed-ceiling and radial-dome
LOD1/LOD2 checks, the LOD2 non-secondary width cap and
`test_pine_secondaries_are_slim_terminal_single_needles`) and
`tests/unit/test_plant_forge_review.py`.

**Sculpted bulb flowers (#1243).** `budget.py` exports `SCULPTED_BULB_SPECIES` (tulip,
daffodil, crocus), `BulbFlowerLayout`, `sculpted_bulb_kind`, `bulb_flower_layout` and
`bulb_unit_geometry`, so the whole-unit cost (back faces, stalk, centre) uses the same
fixed topology as generation. `_forged_flowering_bulb` gates the sculpted LOD0 upgrade on
`neck + foliage + flowers * bulb_unit_geometry(...) <= triangle_budget_for_lod(LOD0)` and
falls back to the old economical petal patch plus straight scapes when a custom recipe or
large clump cannot fit (for example a 30-petal daffodil clump: 24 x 1,092 sculpted units
would exceed 25,000, so the old 24 x 70-triangle path at 1,910 total is emitted). LOD0
only uses sculpted builders in `accents.py`: tulip and
crocus get two staggered rings of overlapping curved two-sided tepals with a centre ridge,
widening middle and a rim that curls in (tulip) or opens out (crocus); daffodil gets an
open hollow 8-sided corona with a flared rim above flat petals. Each flower keeps a
coherent seed-driven tilt and opening, one phase across scape, both faces and centre, and
its scape is a 2-segment bent Bezier tube (`t = [0, 0.5, 1.0]`, daffodil tangent pullback
`bend = 0.08`) whose top ring is exactly the flower base and stays perpendicular to the
face axis while bending into it. This measured unfitted max elbow 9.2-10.7 degrees and
max bow 1.19-1.50 cm across seeds 7/77/303; after the plant fit, an independent review
measured 10.6-12.1 degrees elbow and 1.47-1.65 cm bow (the previous daffodil scape kinked 39.8-44.3
degrees; a trial `bend = 0.09` with intermediate ring at `t = 0.80` still measured 31
degrees and was rejected). Strap leaves, neck/wood, phenology windows, frost logic and
far patches are unchanged; LOD1 reuses the economical petal path with matching facing and
LOD2 keeps the far colour cue with its seasonal stalk. Measured LOD0 clumps (5/4/2 flowers
at 50/45/15 cm): tulip flowers 270 -> 1,340 triangles (50/10) and 54 -> 268 (15/5),
daffodil 216 -> 1,296 and 54 -> 324, crocus 378 -> 1,876; the maximum 24-flower clumps
(6,432 tulip/crocus, 7,776 daffodil) stay well inside 25k. The bundled spring-garden plan
at LOD0 (all 191 plants forged) measures 424,314 triangles, 272,398 of them flowers on the
166 bulbs' 580 flowers (was 287,362 / 135,286) and 34.26 MB vertex bytes (was 27.55 MB);
its LOD1 distance mass is unchanged at 111,498 (was 111,566). The spring-garden entry in
`tests/integration/test_plant_forge_flower_budget.py` carries that measured LOD0 total and
flower share (437,000 / 1.90 at #1243; all four ceilings later re-measured for
#1233-#1237 in addendum 14). Top/height fit
is exact, the strap foliage top is unchanged (leaves clearly lower), upward area share is
about 0.50 (two-sided winding) and no permanent stalk exists in the wood part. Pinned by
`tests/unit/test_plant_forge_bloom.py` (cross-section depth, ring overlap, throat opening,
scape attachment, two-sided winding, phase uniformity, actual cost, bounds, tiny and
maximum-count clumps, and the over-budget old-path fallback) and the calendar phase tests.
FR-3D-FORGE-11 to FR-3D-FORGE-14, section 8.29.11.

## ADR-064 addendum 11: Scots pine terminal needles after the owner manual retest (#1242)

On 2026-12-19 the owner retested the rebuilt `#1242` exe: Fichte, Juniper, `#1231`,
`#1238`, `#1243` and `#1176` P1-10 were accepted, while **Kiefer / Scots pine** was
rejected again for broad palm-frond-like leaves inside the crown. The rejected frames
were not palm geometry: pine's secondary sprays were 3-lobe fans (`secondary_aspect 0.14`,
half-spread 0.90 rad, bounds 0.45-0.98 along each bough, up to `raw aspect 0.165`) and at
LOD2 width-only scaling turned single needles into paddles wider than long (1.08-1.30).
The decision: pine secondary sprays become **terminal single-lobe needles** (bounds
0.55-0.99, aspect 0.06), folded two-triangle needles at LOD0 and flat one-triangle needles
at LOD1/LOD2; LOD2 raises the base needle length 2.4x and targets 2.0x surface, solving
width scaling over long slim needles rather than wide paddles; LOD0/1 additionally cap
outward/high tips that would cross 0.94 h beyond 0.62 R before the fit. The change is
confined to the pine path: a SHA-256 comparison over wood and foliage geometry (positions,
indices, UVs, colours) is identical for all 8 owner/bundled spruce+juniper cases x 3 LODs
(24 hashes; 72/72 across the independent 24-case review sweep) against `04e463d66`, so the
accepted Fichte/Juniper look is untouched. Measured ranges live in addendum 10; pins and
behavioural contracts in FR-3D-FORGE-13 and section 8.29.11; the recurring-lesson record
is PF-L3D-56, debug-verbose case study 321 and the 2026-12-19 owner taste log entries.
This build was rejected in the next retest (addendum 12).

## ADR-064 addendum 12: Scots pine single-triangle needles after the third owner rejection (#1242)

On 2026-12-20 the owner manually retested the rebuilt exe from `5b5606c84` (code
`01fed8a90`, the addendum-11 fix) and rejected **Kiefer / Scots pine a third time**, with a
close-up screenshot (`Screenshot 2026-12-20 010858.png`, 1017 x 765) showing broad flat
palm-frond-like blades inside the crown. Decoding the pixels put the frame at **LOD0 at
about 4.2 px/cm**, not a far LOD: the broad blades were still present at the finest LOD
whenever the crown was inspected close up. Root causes in the addendum-11 build:

- LOD0 secondaries were still **folded two-triangle** lobes, each a tent ribbon up to 4.5 cm
  wide x 63 cm long rather than a single thin needle;
- LOD0 primaries and the leader were still 3-lobe folded ribbons (primaries up to 6.4 cm
  wide x 2.0 m; the leader ribbon 2.88 cm x 57.6 cm, the solid dark "spire blade");
- flat LOD1/LOD2 triangles were allowed up to 8 cm / 54 cm wide, and the width-only legacy
  path was only partly replaced.

The decision (confined to the pine path):

- Every pine spray (secondary, primary, leader) is **one slim flat 1-triangle needle at
  every LOD** (`lobes=1, segments=1, flat=True`), using the 0.62 x width root base and tip
  at `origin + axis * length`. Its three vertices carry **cylindrical needle normals**:
  left/right base normals lean `-1.15 * side + 0.05 * axis` and `+1.15 * side + 0.05 * axis`,
  the tip normal is `lift + 0.12 * axis` (all normalized), so a face-on triangle shades as
  a rounded needle with a darker rim instead of a uniform flat plank.
- Primaries stay bare orange-brown wood for their inner 50 % (`_PINE_PRIMARY_ROOT_S =
  0.50`); one slim green flat terminal shoot (`_PINE_PRIMARY_ASPECT = 0.012`, <= ~1 cm
  wide at LOD0) runs from `root_s = 0.50` to the branch tip, with no side lobes.
- The leader is a thin flat central shoot (0.5-0.8 cm wide) ending exactly at `height_cm`,
  plus a deterministic ring of 8 / 5 / 3 short single-triangle needles (`_PINE_LEADER_TUFT`,
  `_PINE_LEADER_TIP_FRACTIONS` avoiding the 0.97-0.98 h apex shelf, lengths
  `_PINE_LEADER_LEN_FACTOR` 1.0 / 1.2 / 1.6 of the allometric base); no 3-lobe ribbon.
- `_PINE_NEEDLE_LOD` holds the per-LOD values: `lod_scale` 1.00 / 1.50 / 4.70, `aspect`
  0.060 / 0.035 / 0.038, `target_area` 1.22 / 1.60 / 1.25, `dir_h` 0.34 / 0.45 / 0.20,
  `radial` 0.24 / 0.30 / 0.30, `up` 0.68 / 0.65 / 0.62, `noise` 0.36 / 0.18 / 0.14,
  `z_floor` 0.14 / -0.20 / -0.50, `ceiling_floor` 0.965 / 0.965 / 0.955; LOD1 adds
  `circ` 0.08, `up_knee` 0.82, `up_drop` 0.75, `inward` 0.0; LOD2 adds `circ` 0.35,
  `up_knee` 0.62, `up_drop` 1.35, `inward` 1.00, `radial_reach` 1.20. Lengths and widths
  jitter within the table's `length_lo/hi` and `width_lo/hi`.
- Every pine LOD solves a **uniform** scale (length and width together) toward
  `target_area` x crown surface, never width-only. The fixed-point loop runs 16 passes for
  pine only (5 for every other kind, RNG state restored each pass, so non-pine output is
  byte-identical). LOD2 allocation weights branches by `sqrt(headroom below the ceiling)`
  so far-LOD slivers use lower boughs with room; a radial headroom cap keeps LOD2 tips
  inside `1.20 R` (raw crown), stopping the raw span from inflating the fit and shrinking
  the crown; all tips stay under `height * min(ceiling_floor, 0.975 - 0.055 * (r/R)^2)`.

Measured on six cases (480x195 s303, 480x130 s7, 320x120 s303, 300x110 s303, 877x127 s303,
480x160 s303) x 3 LODs (`metrics/pine_new_probe.json`):

- Triangles 24,984 / 5,984 / 784 (caps 25,000 / 6,000 / 800); secondary needles
  23,205 / 5,508-5,618 / 612-684.
- LOD0: area/surface 0.955-1.018, max triangle width 0.85-1.48 cm, max length
  52.3-122.8 cm (secondary max 36.4 cm), triangle aspect <= 0.050, apex radius
  <= 0.574 R, 0 vertices in the 0.97-0.98 h shelf, foliage zmin 54.0-55.4 % h, scales
  1.17-1.614.
- LOD1: area/surface 0.945-1.075, max width <= 2.92 cm, max length <= 122.8 cm, triangle
  aspect <= 0.036, apex radius <= 0.594 R, shelf 0, zmin 53.5-56.5 % h, scales 2.739-3.363.
- LOD2: area/surface 0.991-1.011, max width <= 6.93 cm, max length <= 329.5 cm (tall
  877x127; 264.4 cm on 480x195), triangle aspect <= 0.029, apex radius 0.123-0.155 R,
  shelf 0, zmin 48.7-54.2 % h, scales 2.077-3.886 (cap 8.0).
- Spruce and juniper meshes are byte-identical to `04e463d66`: SHA-256 over wood and
  foliage positions, normals, colours, UVs and indices matches 15/15 cases x 3 LODs for
  each kind (`metrics/conifer_hashes_04e463d66.json` vs `metrics/conifer_hashes_cleaned.json`);
  pine differs 15/15.
- **LOD2 budget trade-off, stated honestly:** with the 800-triangle cap and the post-fit
  area floor (>= 0.8 general, >= 0.9 pine test), LOD2 needles are necessarily long
  slivers (aspect <= 0.029, e.g. 6.93 cm x 264.4 cm on the 480x195 pine). At forced
  close-up they read as coarse thin slats; at the production LOD2 distance (LOD1 reach is
  `max(4500, 18 * height)` cm, so LOD2 starts beyond 86 m for a 4.8 m pine) they read as a
  small plausible pine. Alternatives tried and rejected by render inspection: 3-sided
  rods (looked like straws/tubes), 3- and 4-needle tufts (looked like yucca rosettes),
  diamond / 2-triangle needles (needed ~27 % larger dimensions for the same area), and
  outward/tangent/vertical thin-aspect configs (failed to converge or hit the scale cap
  or clipped the ceiling/ground).

Documentation: FR-3D-FORGE-13 and section 8.29.11 state the contract and link here;
PF-L3D-56 carries the recurring lesson; debug-verbose case study 322 records the
investigation; the 2026-12-19 and 2026-12-20 owner taste log entries record both
rejections and the plain-language checklist rule. Evidence: `pkg-1229-evidence`
(`metrics/pine_new_probe.json`, `renders/final_v1`, `renders/final_sweep`, independent 3D
review round 9). This build was rejected in the next retest (addendum 13).

## ADR-064 addendum 13: Scots pine conical tufted apex after the fourth owner retest (#1242)

**Status**: Shipped in v1.55.10 (2026-12-20; [PR #1277](https://github.com/cofade/open-garden-planner/pull/1277)) after owner acceptance.

On 2026-12-20 the owner manually retested the rebuilt exe from `61c27b0fc` (the
addendum-12 single-triangle-needle build) and said: "Besser, aber was die Spitze angeht,
sind wir noch nicht am Ziel" - the needles and body had improved, but the **crown apex**
was still wrong: the top ended as a **bare brown trunk pole surrounded by horizontal or
drooping tier spokes** instead of the dense, upward-growing conical/rounded tufted top of
a real pine (owner reference photos). The fourth rejection is a silhouette/termination
defect, not a needle-width defect:

- the trunk wood still ran to 0.94 h, visibly through the crown top;
- the upper bough envelope kept 70 % reach almost to the top (peak at tier fraction
  0.80, only a 30 % drop to the last tier), so upper boughs spread as a nearly flat ring;
- upper bough tips drooped/capped under the attachment with a near-flat ceiling
  (`min(ceiling_floor, 0.975 - 0.055 (r/R)^2)`), so the top read as a flat shelf of
  spokes;
- the leader was only a thin central shoot plus an 8 / 5 / 3 needle ring (9 / 6 / 4
  triangles), leaving the stem and gaps exposed from normal viewing angles.

The decision (all changes confined to the pine path; spruce, juniper and generic conifer
stay byte-identical):

- **Broad umbrella transitioning into a cone.** `_pine_envelope(frac)` widens the
  lower/middle boughs to 1.0 R around 38 % of the bough span, then shrinks along a
  rounded cone to a 0.10 R terminal ring (`_PINE_ENVELOPE_PEAK = 0.38`,
  `_PINE_ENVELOPE_FLOOR = 0.10`). Pine bough tiers keep their 0.55 h crown start but now
  end at `_PINE_BOUGH_TOP = 0.820` instead of 0.95 h, and bough tips follow a smooth
  rising contour `0.585 + 0.330 * frac^0.85` (+-0.015 jitter, clamped 0.50-0.925 h), so
  upper tier tips climb instead of forming a wide shelf. Branch ends stay <= 0.925 h.
- **Trunk stops below the tuft.** Pine trunk wood ends at `_PINE_TRUNK_TOP = 0.840`
  (was 0.94 h) with taper 0.88 (was 0.82); the apex above it is needles and terminal
  shoots, not a brown pole. Bare orange-brown inner boughs of the lower/mid crown are
  kept as the owner accepted them.
- **Rounded-conical needle ceiling.** The near-flat radial cap is replaced by
  `z <= height * (0.992 - 0.200 * (r/R)^0.92)` (`_PINE_CEILING_BASE = 0.992`,
  `_PINE_CEILING_DROP = 0.200`, `_PINE_CEILING_POWER = 0.92`): ~0.99 h on the axis,
  0.95 h at 0.2 R, 0.91 h at 0.4 R, 0.79 h at 1 R. LOD0/LOD1 apply it by root radial
  fraction; LOD2 solves a **tip-based** ceiling along each long needle ray with
  `_pine_cone_tip_limit` (24 samples + 16 bisection steps, inside the 1.20 R radial
  reach), so a sliver cannot shoot sideways through z > 0.96 h from a low root.
- **Whorled, needle-tufted leader.** `_PINE_LEADER_WHORLS` places a central shoot to
  the exact height plus whorls of short ascending terminal shoots with dense
  single-triangle needles fanned around each shoot (0.10-0.50 radial, +-0.75 tangential,
  -0.05..0.35 up, noise sigma 0.26; mean direction still ascending):
  LOD0 5 whorls at 0.735 / 0.785 / 0.845 / 0.895 / 0.938 h with 7 / 6 / 5 / 4 / 4
  shoots and 48 / 55 / 55 / 50 / 36 needles each (1,285 needles + 27 shoot triangles =
  1,312 leader triangles), LOD1 14 shoots + 250 needles (265), LOD2 7 shoots + 45
  needles + central (53). Shoot tips stay <= 0.985 h, needles <= 0.993 h and the
  central shoot alone reaches `height_cm`.
- **Far-LOD anti-board settings.** LOD1's upper spray rise changes to `up_knee 0.75`,
  `up_drop 0.15` (was 0.82 / 0.75), never a droop. LOD2 changes to `lod_scale 5.50`,
  `aspect 0.046`, `target_area 1.35`, `up 0.50`, `up_knee 0.70`, `up_drop 0.50`,
  `inward 2.50` with radial bias `max(r_frac0, 0.35)` (active inward pull on narrow top
  boughs too), `noise 0.50` and `z_floor -0.20`. After the first retest-4 draft still
  showed broad flat **emergent** slabs in LOD2 production/close renders (many cohesive
  parallel inward slivers; each triangle was only <= 4.8 cm wide), the larger angular
  noise, inward floor and tip-cone solve broke the parallel bundles; production 6000 cm
  and 2500 cm crops now read as dense rounded crowns with no slab swaths.
- **Uniform pre-fit trim.** `_trim_pine_sprays_to_fit` checks the exact pre-fit bbox
  half-span and 0.50 h smoothstep collar transform and shortens any offending pine
  needle uniformly in length and width around its root until every vertex lies inside
  `_PINE_FIT_REACH_MARGIN = 1.035` half-spans (under `assemble.REACH_MAX = 1.04`). This
  replaced tip-only global clamping, which could turn a diagonal needle into a fat shard;
  raw needle aspects are preserved (measured emitted max aspect <= 0.052).

Measured on the 15-case sweep (seeds 7/303/1024 x five sizes 877x127, 480x160, 480x195,
480x130, 320x120) x 3 LODs (`retest4_final_metrics.json` / `retest4_old_metrics.json`,
old = addendum-12 build `f9cb85154`):

- Triangles 24,984 / 5,984 / 784 (caps 25,000 / 6,000 / 800).
- Area/surface: LOD0 0.911-1.085, LOD1 0.865-1.160, LOD2 0.949-1.041; the four pinned
  owner cases used by the pine test are >= 0.9 at LOD0/LOD1 (0.996-1.085 / 0.969-1.069)
  and >= 0.966 at LOD2, all above the general 0.8 floor. (The 0.865 L1 low is tall-narrow
  877x127 s1024; LOD1 stays above the general floor.)
- Emitted needle width: LOD0 <= 1.53 cm, LOD1 <= 3.05 cm, LOD2 <= 8.44 cm over the
  sweep (pinned owner cases <= 1.53 / 2.86 / 7.77 cm); emitted max aspect <= 0.052 /
  0.040 / 0.037. LOD2 scales 1.71-4.66 (pinned cases 1.78-3.87, test bound 1.5-4.5).
- Upper-crown taper (max radius in a band as fraction of R; old -> new):
  at 0.90-0.95 h: LOD0 0.706-0.935 -> 0.408-0.592, LOD1 0.928-1.040 -> 0.645-0.754,
  LOD2 1.000-1.008 -> 0.356-0.490; above 0.95 h: LOD0 0.191-0.673 -> 0.270-0.465,
  LOD1 0.355-0.570 -> 0.439-0.590, LOD2 0.930-1.004 -> 0.254-0.440.
- Apex (>= 0.96 h) radius <= 0.413 / 0.541 / 0.401 R; exactly 1 vertex reaches the top
  inside 0.25 R; trunk wood top 0.840 h (old 0.940 h); foliage zmin 0.405-0.563 h.
  Above 0.88 h, all twelve azimuth sectors contain foliage; the four pinned apex-test
  cases hold 30-132 / 31-70 / 10-12 vertices per sector (old LOD2 flat top left 3-5 per
  sector and up to 1.00 R reach at z >= 0.95 h).
- Forge timing on 480x195 s303: LOD0 357 ms vs 280 ms old, LOD1 110 vs 103 ms,
  LOD2 18 vs 17 ms (median of 5); the plant-build perf budget test (`test_a_first_build`
  etc. in `tests/perf/test_scene3d_plants_budget.py`) still passes unchanged.
- Non-pine byte identity: SHA-256 over all parts' geometry, normals, colours, UVs and
  indices matches the old build 54/54 cases (spruce 18/18, juniper 18/18, generic conifer
  18/18, six cases x 3 LODs each; `retest4_hashes_new.json` / `retest4_hashes_old.json`).

Tests: the obsolete radial-shelf assertion was replaced by
`test_pine_apex_is_a_dense_conical_tuft_above_a_shortened_trunk` (trunk top <= 0.86 h,
0.90-0.95 h band <= 0.78 R, above 0.95 h <= 0.62 R, >= 8/20 vertices in every one of
twelve azimuth sectors above 0.88 h, one top vertex <= 0.25 R, apex <= 0.72 R); the
needle test docstring now records the retest-4 whorled leader. Full `test_plant_forge_l32.py`
passes (379 passed, 1 deselected).

Honest limit: at forced close-up the 800-triangle LOD2 is still a dense spiky tuft of
long slivers (up to 8.44 cm wide x ~3.4 m on the tall 877x127 case); at its production
distance (LOD1 reaches `max(4500, 18 * height)` cm, ~45-86 m for a 3.2-4.8 m pine) it
reads as a rounded conifer crown and the old parallel-board swaths are gone. No
close-up render inspection of LOD2 at the owner's zoom is claimed.

Documentation: FR-3D-FORGE-13 and section 8.29.11 updated to this contract; PF-L3D-57
records the crown-termination/emergent-slab lesson; debug-verbose case study 323
records the investigation; owner taste log entry for 2026-12-20 (fourth retest) records
the owner's words and the outcome; evidence `pkg-1229-evidence`
(`metrics/retest4_final_metrics.json`, `retest4_old_metrics.json`,
`retest4_hashes_{new,old}.json`, `renders/retest4_h`, `renders/retest4_i`) and a fresh
independent 3D review round 10.

## ADR-064 addendum 14: shoot-attached crowns, forged wood, habits, leaf templates and baked open-sky shading (#1233, #1234, #1235, #1236, #1237)

**Status**: Shipped in v1.55.13 (2026-12-23; [PR #1300](https://github.com/cofade/open-garden-planner/pull/1300)) after owner acceptance.

This package keeps the shared #1229 contract: 25,000 / 6,000 / 800 triangle caps,
protected seasonal budgets (#1232), existing public tools and file format, the
two-way `foliage.frag` transmission and weather material, matte bark and palette
hue gates, and no global AO/exposure/light retune. All geometry, normals, UVs
and vertex shading are deterministic and independent of camera, sun azimuth and
frame time; the two LOD1/LOD2 reuse no per-frame state.

**Attached crowns with gaps and depth (#1233).** `core/plant_forge/shoots.py`
adds `ShootField`, `LeafPlacement`, `extract_shoots`, `distribute_leaf_counts`
and `plan_leaf_placements`. The field is a compact array of the final skeleton
segments with stable primary-limb `branch_id`, parent segment, tangent, local
frame, order, length, terminal flag, exposure and deterministic score. Whole
leaf counts give every terminal and viable shoot one leaf where possible, then
split the remainder by `length * (0.10 + exposure**2.4)` (terminal x1.55,
non-terminal x0.72) with a stable largest-remainder split and no RNG, so LOD0
and LOD1 read the same limbs. Every root lies on an actual segment centreline at
a span parameter (terminal `0.20..1.0`, non-terminal `0.16..0.92`) with
alternating divergence, a stable per-shoot phase from golden-angle limb id plus
parent segment, and a per-habit leaf-axis profile (oak fans, birch
hanging sprays, willow curtains, maple lateral pads, apple broad scaffold,
cherry ascending ends). No leaf is placed in an empty envelope. Successive leaf pairs
twist 25 degrees around the shoot tangent while sharing one phase, and each shoot
adds a deterministic initial rotation inside +/-12 degrees derived from its
child-segment golden-ratio phase without consuming the RNG; thick order-zero leaders
below the first live fork (radius > 0.25 blade chord) are excluded from leaf roots
(`extract_shoots(..., blade_chord_cm=...)`); `distribute_detailed_counts` lets each
terminal shoot's outermost pair claim up to two detailed organs first, then spreads
detailed recipe organs across exposed shoot groups by deterministic largest-remainder
quotas; and `trees._redirect_top_leaf_frames` turns a whole organ sideways when its
projected rise exceeds 95% of headroom (target 80% of headroom), removing flattened top
leaves. `fit_forged_parts`
shifts each foliage organ by the exact collar shift of its own root, records
`root_positions`/`root_vertex_indices`/`group_ids`/`parent_indices` through fit,
and `leaf_anchor_points` gives one representative point per logical organ
(#1236). Measured on oak/birch 420x180 seed 303: oak crop occupancy drops
0.4145/0.4330/0.3901 -> 0.3559/0.4077/0.3636 at azimuths 0/60/120, birch
0.4666/0.4532/0.4293 -> 0.3760/0.4012/0.3669; birch largest internal sky patch
grows 0.00104/0.00085/0.00085 -> 0.00299/0.00714/0.00452 and internal sky
0.0129/0.0057/0.0095 -> 0.0151/0.0256/0.0209. Ground shade is broken and
dappled; downsampled crowns stay recognisably open against the old shell and a
size-only solid control; tall-crown coverage, side/top/below projected area,
winter bareness, zero-density and custom lean hold. LOD1 shares primary limb
ids and normalized crown-box centroid positions (distance <= 0.55,
dimensionless), and LOD2 remains the four-vertex diamond proxy pinned by
`assemble.pin_foliage_spread`. For the four extended habits the LOD1 skeleton keeps
primary trunk/order-1 attachment stations, strongest bends and tips, and reserves at
least two outward order-2 lateral endpoints per primary limb from the LOD0 plan before
the remaining wood budget; apple's LOD1 emitter scales leaf length by 1.10 while
keeping its protected 790 wood / 1,325 leaf / 233 flower / 8 fruit allocation (5,930
triangles), without touching LOD0 allocations. Independent matched masks over seeds
303/7/1024 and five azimuths retain >= 0.80 projected area and >= 0.50 silhouette IoU:
apple min 0.814 / 0.528, cherry 0.953 / 0.686, Japanese maple 0.835 / 0.605 and
willow 0.860 / 0.588 (medians 0.847/0.603, 1.014/0.705, 1.008/0.670, 0.932/0.664;
run-3 had measured median areas 66.8% / 69.0% / 76.5% for apple/cherry/maple). A fresh
19.7 m -> 19.9 m swap render shows the same crown volume across three azimuths. Non-extended oak/birch/neutral crowns keep the
legacy LOD2 foliage builder byte-for-byte; the four #1235 habits carry their
new skeleton into the LOD2 proxy. The fixed-size bend draw stream and
height-scaled descendant budget are scoped to those four habits, so oak/birch
keep their #1231 skeleton stream and `oak_lod2_exact` matches master.

**Weighted wood at the soil and plausible forks (#1234).** `tube.limb_tubes`
takes `lod`, `bark_style` and `ring_budget_tris`; `trees.build_forged_tree`
passes the real LOD and the private `bark_style_for` family (oak, birch,
generic). At LOD0/LOD1 `_detailed_limb_tubes` sweeps parallel-transported
frames, adds a restrained asymmetric root flare (amplitude 0.22 LOD0 / 0.11
LOD1, decaying over 0.06 H, two tapering ridges, ring centroids kept on the
centreline), substantial fork collars (turns >= 14 degrees, child radius >=
max(0.008 H, 0.2) and >= 0.22 parent; parent bulge 0.28/0.12, child root boost
1.14/1.06, child socket ring capped inside the parent so no daylight crack or
coplanar cap), slow circumferential bark variation (oak ridges/creases, birch
broken light bands plus 0.16 dark-mark bands and occasional junction marks, generic
control) and recomputed face-consistent normals. Thin twigs receive no collar or relief; LOD1
is calmer and spends no extra rings; LOD2 calls the unchanged legacy sweep
(pinned byte-for-byte against the legacy builder for every species). LOD0 extra
rings come only from half of the #1232 spare allowance via
`canopy_ring_budget`, in priority order root, substantial fork collars and
large bends; the ring budget is capped at the largest count whose pure plan
keeps exactly the same baseline seasonal accents/costs, so the final allocation
stays a pure function of the actual wood triangle count and never evicts a
protected flower or fruit family (#1232). A smaller budget buys fewer rings and
the total stays under the 25k cap. The lowest ring is exactly on local soil and
all rings clamp at z >= 0; the ring centre stays at the origin. Fitted collar
normals follow the collar deformation Jacobian. The birch linear vertex colour
is capped at 0.47 on every wood vertex (0.52 first pass, 0.47 second pass) with a
0.60 lower order-zero trunk multiplier easing to 1.0 from 0.45H to 0.60H, and the
birch dark-mark coefficient is 0.16 (raised from 0.11). At the fixed 1,280x960
10-degree raking close-up (sun 10/250 degrees, camera azimuth 180) the expanded
x500-780/y300-750 trunk box has zero pixels at any channel >= 252 (birch max
sRGB 249, oak max 211) and none below row 300; the 312 full-frame birch pixels
above row 300 reaching single-channel saturation (257 at >= 254) are sky glare and
sunlit upper branches, with zero all-channel white pixels (min channel >= 254).
A fresh 12-azimuth 30-degree sweep around the same trunk at sun (10, 250) stays
clean in the box at all azimuths except 300 degrees, where single-channel hits
are 477/104/178 across seeds 7/303/1024 (e.g. seed-303 RGB (254, 220, 170),
min channel 169) and all-channel white stays zero in every frame. The 960x540
noon bark probe has one wood pixel at 253 red (3e-05 clipped at 252; no channel
>= 254; max linear luma 0.9340, p99.9 0.8977), with shaded zero. The palette mean
stays within 2% of legacy for oak and generic and within 10% for birch (worst
measured across seeds 7/303/1024 and sizes: 950x400 seed 7 red -9.62%,
0.4656 vs 0.5152, green -6.42%, blue -0.75%; 420x180 seed 303 red/green/blue
0.4635/0.4604/0.4247 vs 0.5045/0.4850/0.4293 = -8.13%/-5.09%/-1.06%; blue worst
-1.10% at 950x400 seed 1024; a 0.47 cap bounds the red mean at 0.47). One wood
part, `vc`/`BARK_SURFACE` and matte roughness 0.92 / specular 0.10 remain. The
sweet cherry collar distributes centring over 0.42H with a cubic smoothstep and
carries attached organ roots and the sheared normal derivative through the same
eased profile (anchored base, no lower-trunk elbow). Paired wood cost (seed 303):
oak 7,042 -> 7,700 triangles, birch 6,304 -> 6,570; on the RTX 4070 fixed 3 m
960x540 crop the lit/shaded linear mean is oak 0.01987/0.00764 (2.60x, max
0.646/0.591, row self-correlation 0.325/0.585, row contrast 0.00230/0.00139)
and birch 0.25979/0.06481 (4.01x, max 0.934/0.726, row self-correlation
0.899/0.941, row contrast 0.01287/0.00415; row band frequency share
0.024-0.050), with zero clipped pixels in every shaded view and one lit birch
pixel at 253 red (threshold 252, 3e-05); the old oak crop measured 0.0195/0.0067
with row self-correlation 0.351/0.367.

**Recognisable habits (#1235).** `skeleton.py` adds private immutable `TreeHabit`
records for willow, Japanese maple, apple and cherry, keyed by resolved sprite;
neutral recipes keep the legacy path. Weeping willow has low persistence, broad
low arms and descending outer runs in uneven curtains; Japanese maple forks low
with staggered alternating lateral fans and fine ascending ends; apple is a
broad irregular orchard scaffold with shorter lateral spurs; sweet cherry is more
ascending with steeper forks and lifted ends. Crown shape/droop stays
authoritative: a custom upright or multi-stem override changes the forged wood
and leaves, custom weeping on a non-willow adds the legacy offset once, and the
willow's own descendant branches are not drooped twice. Willow tips are shortened
above a soil margin before emission so no strand leaves the crown through the
ground; foliage stays above 0 and wood base at 0. Adjacent 2% size buckets keep
the same axes/limb directions (positions move < 1%) while smaller sizes thin
descendants; seasonal states remain shader state on date-independent geometry,
and far patches, blossom shares and the calendar pass are unchanged. Sweet
cherry's descendant share is 0.426 over the 7/303/1024 sweep, with 12 deg/order
lateral widening and (0,2,2,0) child counts: it keeps the ascending scaffold and
lifted ends while thinning filler descendants so the detailed wood fits beside
the protected cherry blossom cloud. That restores the baseline 1,048 crown
flowers / 13,624 triangles and 480 fruit triangles (tree total 24,926 of 25,000
at 550x260 seed 303; mature golden entries restored). The 524 tied shell
blossoms now stand 18-25 cm off dense 12-samples-per-triangle wood samples,
chosen by farthest-point sampling over leaf tips: every 30-degree azimuth
sector holds at least 8 anchors, median nearest-neighbour spacing is at least
12 cm, anchors stay inside the 18..25 cm band, and a fresh 12-view paired April
pink coverage audit reads 54,647 vs master 50,382 (+8.5%; seeds
18,053/18,620/17,974 vs 17,931/16,428/16,023; per seed-azimuth cell
94.6-122.7% of master). Apple's optional descendants stop at the
allocation-derived `canopy_crop_wood_budget` ceiling (measured seed 303 wood
6,808/1,170/1,270/6,164 and ceilings 6,858/1,666/1,358/6,222 at 550x260 L0,
420x180 L1, 529x195 L1, 300x150 L0), keeping attainable blossoms and projected
areas against master: 993/300,292 cm2 vs 993/299,613; 195/158,927 vs
146/120,942; 233/188,928 vs 225/182,351; 993/179,043 vs 993/177,787 (seeds
7/1024 also at least master units). Near canopy fruit anchors on the fitted
foliage roots (`root_points`, contraction 1.0), and its centre stays within 0.5
fruit radius of a real support across cherry (550x260, 420x180,
639.6986x186.5178), apple (420x180, 550x260) and plum (300x150) at all three
seeds. The seasonal test now asserts visible July/leaf-fall/winter/bloom masks,
flower units and blossom share for apple and cherry. Measured: willow downward
terminal share 0.644-0.683 (> 0.55) and upward share 0.139-0.160 (< 0.25), above
all other habits; apple/cherry order-1 angle 70.4 vs 27.9 degrees at seed 303
(seed ranges 65.5-70.4 vs 27.9-29.7; contract >= 55 / <= 40 and >= 20 apart),
normalized foliage mean height 0.683 vs 0.836 at seed 303 (cherry exceeds apple
in every seed) and upper-third silhouette mass 0.446 vs 0.809 (ranges
0.446-0.507 vs 0.791-0.840); maple shows open air under its lowest pads and
staggered breaks from two azimuths. Fresh seed-303 six-tree contact sheets with
separate shuffled keys were read blind by two independent vision-only readers
(each saw only the three PNGs, no keys or scripts): both scored 4/6 on the
colour sheet, 4/6 on the June greyscale sheet and 4/6 on the 20 March 2026
before-bloom sheet. Reader 1's three misses each swapped oak and apple (both
420x180); reader 2's three misses swapped apple with cherry. Neither reader's
errors depended on colour (colour, greyscale and before-bloom scored alike).
Across the 6 sheet-reader evaluations (36 tree-cell guesses, 24 correct = 4/6
per sheet per reader), willow, Japanese maple and birch scored 6/6, oak 3/6,
cherry 3/6 and apple 0/6. Guesses, keys and wrong guesses live in the package
evidence folder (`renders/habits/habit_identification.json`).

**Recipe leaf templates (#1236).** `foliage.py` defines `LeafTemplate` and eight
shared compact profiles (`LEAF_TEMPLATES`): diamond 2 triangles / 4 vertices
(the cheap fallback), ovate 8/8, cordate 6/7, cupped 4/5, strap 8/8, lobed 16/14,
maple 10/12 and pinnate 12/24 (four-vertex rachis plus five diamond leaflets,
all one organ sharing one phase). `leaf_profile_for` resolves ovate/lobed/
pinnate/strap/etc from the recipe shape, maps maple/japanese_maple `lobed` to the
radial pointed plan and falls back to diamond for unsupported names without ever
rewriting the stored recipe. `batched_leaves` emits arbitrary mixed batches in
one vectorised pass with multiplied local fold geometry, bent area-weighted
normals blended restrainedly (`spherize` 0.38 in trees) toward the spray normal
and kept in the face hemisphere, subtle base-to-tip/vein linear contrast within
the sRGB 41..238 gate, one UV.x (sway weight) and one UV.y (phase) per organ, and
explicit `leaf_vertex_offsets`, `root_vertex_indices`, `template_ids`,
`root_positions`, `parent_indices` and `group_ids`. The budget first spends up
to 75% of spare capacity on the resolved recipe template for the reference crown
in rank order. When that spare alone cannot buy at least half of the reference
leaf triangle budget as folded organs, the LOD0 recipe-template trade exchanges
50% of the reference leaf triangles into folded organs and keeps the other half
as cheap diamonds, with the leaf length scaled by
`sqrt(reference_count / baseline_count)` to preserve total projected leaf area;
`reference_leaf_count`/`reference_leaf_triangles` stay the protected coarse
values and a higher demand never shrinks the baseline batch (#1232). Measured
seed-303 LOD0 organs: oak 719/1,935 lobed, willow 977/4,889 strap, Japanese
maple 788/4,731 maple, apple 424/2,120 ovate, cherry 449/2,246 ovate; birch's
resolved profile is diamond (all 6,029 organs cheap). Detailed templates are
scaled to preserve the diamond's projected area; exact plan/emitted triangle and
vertex counts match per organ, and own-shape ovate->lobed overrides change the
projected contour through the real cache on all six canopy species (mask IoU
0.826-0.915 across azimuths 0/60/120) while undo recovers byte-identical
buffers. LOD2 keeps four-vertex
diamonds; partial density drops whole organs only (no detached half-leaf); old
and batched emitters share identical root positions on the same shoot plan;
seasonal anchors are one point per organ regardless of vertex count; folded
normals agree with winding and metadata after fit (every species has a positive
minimum corner margin). The fitted winding/normal reconciliation and template
metadata apply only to canopy foliage carrying template metadata and to detailed
canopy wood; palm, grass, head and bulb control paths remain byte-identical.
Diagnostics (`diagnose_forge_plant.emitted_leaves`) count logical organs from
the actual emitted metadata for canopy trees and from emitted vertices for
non-canopy archetypes (lavender 1,960, tulip 66, tomato 1,960 actual), never from
the plan. Pinned by
`test_plant_forge_crown_form.py` plus the updated l31/review/budget tests.

**Baked open-sky depth, vertex-only (#1237).** `shoots.open_sky_openness` places
the crown's leaf roots into a fixed 12^3 occupancy grid in the crown's
principal horizontal-axis frame, smooths one voxel and probes 6 bounded steps
along 5 fixed directions (up weight 0.28, four sides 0.18 each) from each shoot
group centroid, skipping the leaf's own voxel. For a near-isotropic horizontal
covariance (eigenvalue ratio > 0.98) it averages 12 evenly spaced yaw frames so a
degenerate PCA eigenvector tie cannot steer the grid; all six test crowns have
ratios <= 0.854 and stay on the single-frame path. It is bounded, translation
invariant, and yaw-consistent (an isotropic ring's max yaw deviation is 0.038
vs 0.16 before, mean ~0.009), and returns 0..1 openness. `apply_sky_shading` converts that to a
mean-neutral linear RGB multiplier bounded by ±8% (LOD0 0.08, LOD1 0.04, LOD2 0)
and scaled by leaf density (`count / reference_count` times static
`bloom_leaf_density`), so sparse/winter states soften and density 0 is a byte
no-op. The multiplier is uniform across RGB (hue preserved) and clipped to the
leaf palette's linear gate; it is baked into vertex colours before templates.
No shader, uniform, pass, draw, texture loop, persistent volume or season
payload changed (`foliage.frag`/`.vert`/`foliage_door.*` untouched; existing
`SHADOW_CONTRIB` 0.35, wet roughness floor, specular and matte bark stay as
they were). `stripes` now measures High 0.3616 / no-AO 0.3260 / bias0 0.4269
and Ultra 0.3557 / 0.3257 / 0.4254 at 1920x1080 (1.109x / 1.092x over no-AO;
the #805 gate keeps 1.25x and its bias0 control threshold is >= 1.15x no-AO plus
+0.05 absolute, measured 1.310x / +0.101 and 1.306x / +0.100). At 960x540 the
High stripe statistic moved from 0.2748 / 0.2109 / 0.3248 to 0.4614 / 0.3875 /
0.5116, and on the cherry crown light views the back rim is 0.12028 vs interior
0.05538, lit front mean 0.18056 (contrast 0.42053), grazing 0.08334 and leaf-free
0.24111/0.23968/0.27147 (1.34x-3.94x the crown), clipping <=0.238%. On the
staged crown probe at 640x360 the lit rim is 0.14579 against interior 0.06477,
the opaque blocker drops the lit group from 0.07614 to 0.03293 (56.8% drop) and
interior from 0.03969 to 0.03943 (99.3% left), mask agreement 0.9858, the
leaf-free background is 0.37005 (sky window 0.38798), night mean is 0.01033 with
rim/interior 1.06x (no outline), cutaway sits at 0.23561 between crown 0.09286
and leaf-free, wind frames stay within 1.3% of rest with zero clipped pixels,
and 8-step pane/capture orbits stay within 0.151% clipped (means 0.0845-0.2073,
max cyclic step 0.06245/0.06242, drift <=0.0027). Pure tests pin open-sky ordering, bounded occlusion, rotation and
translation consistency, degenerate/empty input, density softening, palette hue
for fresh/redleaf/silver and phase independence from seasonal thresholds.
Paired forge cost and live cost are recorded in the package evidence
(`metrics/forge_control_cost.json`, `cost_bench/` and
`renders/cost_live_after`): on the family-garden scene at 960x540 High normal,
five alternating base/candidate pairs after one warmup pair. The local display
was asleep/off during the final run, so the driver fell back to finished
readback latency and labels active-display visible frame gaps untested
(`presentation_mode = readback`; no frames presented in the 1.0 s detection
window). Measured medians (base -> candidate; pair-ratio median, range):
finished-readback presentation p50 10.251 -> 9.624 ms (0.9545x, 0.819-1.178x)
and p95 72.489 -> 76.265 ms (1.0799x, 0.993-1.102x), edit p95 85.328 -> 87.334
ms (1.0235x, 0.913-1.136x), cold creation p50 13.7805 -> 13.3587 ms (0.9586x,
0.903-1.040x) and p90 37.8503 -> 40.5438 ms (1.0594x, 1.041-1.092x), warm lookup
0.3291 -> 0.3287 ms (0.9809x, 0.900-1.042x), peak resident mesh bytes
44,900,568 -> 45,915,912 B (1.0226x, +2.26%) and peak plant mesh bytes
36,029,760 -> 37,045,104 B (1.0282x, +2.82%), with identical swap count (11)
and upload count (683). Both arms show one first-far-LOD-reveal stall of
~6.6-6.8 s (max readback sample, excluded from p95 by sample size; it is why
the driver watchdog was raised from 8 s to 30 s). Against #1229's targets the
fresh readback p95 (1.080x), peak resident bytes (1.023x) and cold forge p90
(1.059x) pass; visible active-display frame gaps remain untested on the final
tree. Geometry total triangles stay within 25k/6k/800 on every tree and seed;
bundled-plan LOD0 totals accepted explicitly are spring 424,294 -> 435,970
(+2.75%), cottage 360,638 -> 360,638, food-forest 462,910 -> 497,326 (+7.44%)
and wildlife 548,972 -> 567,092 (+3.30%), each ceil'd with ~3% headroom in
`test_plant_forge_flower_budget.py`.

**Run-2 review resolution.** The fresh independent 3D reviewer's three P1
findings and four P2 findings are addressed in code, tests and fresh evidence:
apple crop wood ceilings protect attainable blossom cover (measured above),
cherry keeps its 1,048-flower cloud on 18-25 cm spurs with 12-view coverage
+8.5% over master, canopy fruit anchors on fitted foliage roots within half a
fruit radius (no grazing-view floater), the sweet cherry collar eases over
0.42H with smoothstep, leaf pairs twist 25 degrees with thick order-0 leaders
excluded and detailed organs spread across shoot groups, whole organs redirect
below the 95% headroom top, and the birch 0.47 cap plus 0.60 lower-trunk fade
clears the expanded raking box (0 clipped, max 249; 0.16 dark marks) while
staying inside the 10% palette-mean margin (-9.62% red worst). The upper-fork
attach lookup now rounds through the same 6 -> 3 decimal trunk-station key as
the main forks (seed 215 previously crossed a half-way boundary and raised
KeyError; pinned by `test_cherry_upper_fork_resolves_through_the_rounded_attach_table`).

**Run-3 review resolution.** The fresh independent 3D reviewer's P1 (LOD1 crown
collapse at the first 19.8 m transition) and three P2 findings are addressed:
`_instantiate_plan` now keeps primary trunk/order-1 attachment stations, strongest
bends and tips and reserves at least two outward order-2 endpoints per primary limb
from the LOD0 plan before remaining wood, with apple's LOD1 emitter scaling leaf
length 1.10 inside its protected allocation; `shoots._pair_initial_angles` adds the
deterministic +/-12 degree initial leaf-pair rotation from the child-segment
golden-ratio phase (the 25 degree twist stays) and `distribute_detailed_counts` lets
each terminal's outermost pair claim detail first; birch's dark-mark coefficient is
0.16 retaining the 0.47 cap and 0.60 fade; and the clipping claims now separate the
fixed-camera box (zero pixels >= 252 at 0.16, max 249 birch / 211 oak) from the
single-channel saturation in the 12-azimuth sweep (box hits only at azimuth 300,
zero all-channel white pixels), tested by matched-mask, rotation, terminal-quota and
bark assertions plus fresh 19.7/19.9 m swap renders.

Documentation: FR-3D-FORGE-15 to FR-3D-FORGE-19, section 8.29.11 and the roadmap
updated; golden tree references and the exact mesh baseline regenerated for
the intentional geometry changes. Paired evidence:
`pkg-1233-1237-evidence` (`metrics/{before,after}.json`, `paired_summary.md`,
`forge_control_cost.json`, `renders/{before,after}_trees`,
`renders/{before,after}_stripes`, `renders/{before,after}_bark`,
`renders/bark_raking_after`, `renders/after_crown_probe`, `renders/habits`,
`renders/board`, `renders/cost_live_after` and `cost_bench/`).

## ADR-064 addendum 15: one tree scaffold per seed across growth buckets, and a tomato/pepper blossom and fruit calendar (#1310, #1311)

**Status**: Shipped in v1.55.19 (2026-12-29; [PR #1321](https://github.com/cofade/open-garden-planner/pull/1321)) after owner manual testing.

**One tree scaffold across size buckets (#1310).** The 2 % forge cache key moves the
height and radius buckets independently (`cache.QUANT_STEP`), so adjacent growth dates can
change `hb` or `rb` alone. `skeleton._build_primary_plan` used to round each primary limb's
segment count from `length_cm / step_cm`, where the limb length came from the radius and
the step from the height: a limb at `radius / height` near a rounding threshold then
switched between 4 and 5 segments, re-rolling the attractors and the whole grown crown
(family-garden apple: 4569 vs 4541 wood vertices at `hb - rb = 46` vs 47; normalized
positions differed by up to 28 % of the crown radius).

Growth now runs in a fixed canonical spread/height frame, and only the finished horizontal
coordinates stretch to the measured radius:

- every `TreeHabit` carries a constant `layout_aspect` (oak/birch/apple 3/7, willow
  16/35, Japanese maple 0.625, cherry 26/55); `_grow_habit_skeleton` plans, limits,
  samples attractors, grows, ranks fine ends and leans in that frame (`layout_radius =
  height_cm * layout_aspect`) and stretches x/y by `radius_cm / layout_radius` at the end.
  The neutral (legacy) broadleaf space-colonisation path does the same with
  `_NEUTRAL_LAYOUT_ASPECT = 0.42`.
- `_PLAN_HEIGHT_STEP_SHARE = 0.048` replaces the absolute `max(height * 0.048, 1.5)` step,
  and the Japanese-maple lateral band floor is `height_cm / 240` instead of a fixed 1 cm,
  so no primary-plan centimetre floor can move a rounding threshold. (The `tip_r` 0.35 cm
  floor only clamps branch radii below about 122 cm, never topology.) Growth z is clamped
  to `height_cm` in both loops (a fixed oak seed previously reached 963 cm on a 950 cm
  tree).
- In skeleton growth, independent `h * 1.02` and `r * 1.02` bucket steps keep identical
  node count, parent and order arrays and normalized positions (max difference 4.3e-9
  across twelve mature tree species, including the six on the neutral path). For the four #1235 habits below
  `_HABIT_FULL_HEIGHT_CM = 240 cm`, the descendant share is staged in quarters
  (`_HABIT_SIZE_STAGE = 0.25`: 0.40 below 120 cm, 0.50 for 120-180, 0.75 for 180-240 and
  1.00 at or above 240 cm) and the crown attractor pool is always sampled at the
  full-height count before slicing the stage prefix `[:num_attr]`; a `+2 %` height bucket
  inside a stage therefore keeps the identical topology and scaled positions (measured
  max difference 1.1e-8 for young willow 180->183.6 cm at 536 nodes, Japanese maple
  190->193.8 cm at 518, apple 200->204 cm at 489 and cherry 180->183.6 cm at 222). A stage
  boundary (120/180/240 cm) deliberately adds descendants instead of re-rolling the crown.
- LOD0 wood detail is decided in the canonical layout frame: `limb_tubes` multiplies the
  x/y direction components by `angle_xy_scale = layout_radius / radius_cm` for its fork
  collar (>= 14 deg) and bend (>= 20 deg) turn tests, for habit and neutral trees alike
  (`layout_radius = height_cm * layout_aspect`, the neutral path using 0.42, resolved by
  `effective_layout_aspect(habit, branching)` so a multi-stem habit override takes the same
  neutral frame as `grow_skeleton`). That scale is never tied to the budget radius, so
  fork/bend ring thresholds are evaluated in the same canonical frame across independent
  radius buckets. The crop wood ceiling and extra-ring allowance still receive
  `budget_radius = max(radius_cm, layout_radius)` (neutral species stay measured) because
  both budgets shrink as the crown widens: a crown no wider than canonical plans
  height-only, while a wider measured crown keeps its own tighter budget and still funds
  its larger blossom/fruit cloud. Passing the canonical radius unconditionally to those
  budgets was tried and rejected: at 550x260 it lifted the crop ceiling 6858 -> 7838, grew
  7256 wood triangles and cut the bound blossoms 993 -> 953
  (`test_apple_crop_wood_ceiling_keeps_attainable_blossom_cover`). Re-planning a wide or
  near-threshold crown's budget can therefore change its optional extra rings and, on
  wide habit crowns, its budget-limited descendant/fine-twig count across buckets, never
  the primary scaffold plan. The `forge_plant` regression test pins
  wood counts and normalised positions for budget-stable habit and neutral trees, and the
  scaffold test covers all twelve mature plus the young checks.
- The family-garden apple's bucket pairs `(307, 261)`, `(308, 261)`, `(308, 262)`,
  `(309, 262)`, `(309, 263)`, `(310, 262)`, `(310, 263)`, `(311, 263)` and `(311, 264)`
  all forge 4716 wood vertices / 7096 triangles at the item seed (the 420x180 LOD0 tree is
  23,986 triangles). Across the PR all 40 golden tree references changed, and 5 of 6
  `tests/data/plant_forge_mesh_baseline.json` entries changed (`apple_lod0_exact`,
  `oak_lod0_exact`, `oak_lod0_bucketed`, `oak_lod2_exact`, `tomato_lod0_exact`; only
  `lavender_lod0_exact` stayed unchanged; tomato gained its flower part and oblate fruit).
  The final canonical layout-radius angle scale changed the neutral `pear_tree`,
  `plum_tree`, `maple`, `magnolia`, `olive_tree` golden entries and `apple_lod0_exact`
  (450x200 is wider than its 3:7 layout).

**Tomato and sweet pepper blossom and fruit stage (#1311).** Both recipes carried no
`flowers` entry, so their bloom months could not create a blossom in 2D and the forge
emitted no `flowers` part; their fruit was a generic small spheroid that read as a few
pixels in July, and the frost-anchored harvest window dropped ripeness to 0 in late
August/early September while the first fall frost was in November.

- `recipes.py`: tomato gets a yellow 5-petal flower (`radius=3.4, n=6`) and pepper a white
  one (`radius=3.0, n=6`); `FRUITS["pepper"]` is a warmer orange-red than tomato and
  pepper's fruit kind is `pepper` (not `tomato`). `tomato.svg` and `pepper.svg` were
  regenerated with their foliage/fruit/bloom layers (`generate_plant_sprites.py --check`).
- `accents.build_fruit_accents`: `plant_scale_floor` defaults to the legacy 0.35 for berry
  shrubs and grape vines (blueberry 90x30 berries stay ~1.6 x 1.4 x 1.8 cm); only tomato
  and sweet pepper pass 1.0 so the crop keeps its modelled fruit size. Tomato fruit are
  genuinely oblate (`aspect_z = 0.78`; raw silhouette z/x = 0.886, whole-plant fit z/x =
  0.975 vs 1.15 at 0.92) and pepper elongated (`1.18`, fitted z/x = 1.34).
  `build_fruit_accents` takes `phase_span` (default 1.0) and `build_accents` passes
  `FRUIT_PHASE_SPAN = 0.30` only for tomato and sweet pepper, for their near spheroids
  and their LOD2 far fruit patches; their fruit phases span the first 30 % of the
  ripeness progress ramp `(ripeness - 0.55) / 0.45`, so the crop reads full by ripeness
  ~0.685. Tree fruit keeps the full 0..1 phase ramp (#973; apple 16 fruit reach 0.937).
  Family garden on 21 July: tomato 28/28 fruit visible (mean extents 4.09-4.23 x
  3.54-3.67 x 3.99-4.13 cm), pepper 19/24 visible (4.18 x 3.62 x 5.90 cm).
- `_FLOWER_OVERRIDES` in `traits3d.py` gives tomato (`radius_cm 1.1, cover 0.012, cup 0.15,
  shade 0.78`) and pepper (`radius_cm 1.0, cover 0.025, cup 0.15, shade 0.78`) crop-sized
  five-petal blossoms. The fitted blossom radii are 1.136 cm tomato (2.27 cm diameter, 137
  flowers at 4,110 triangles) and 1.000 cm pepper (2.00 cm diameter, 118 flowers at 3,540
  triangles), with no enlargement, replacing the 6.63-8.97 cm (median 7.73 cm) tomato and
  4.01-5.45 cm (median 4.78 cm) pepper pentagons that had also pushed noon clipping from
  0.65 % to 3.20 %; shade 0.78 keeps the yellow/white petals under the filmic knee.
- `phenology._harvest_ripeness`: for a fruiting annual (`_evaluate_cached`: harvest anchor
  that is not the first fall frost, `harvest_weeks` present, recipe has
  `fruit`/`fruit2`/`pods`), the post-window hold belongs to the ended cycle alone:
  ripeness stays 1.0 after the window ends until that cycle's own first fall frost
  (`_own_fall_frost`, paired with its spring frost; southern cycles use the next calendar
  year's fall), else through the exact end date of the consecutive `fruit_months` run
  containing the window end (`_seasonal_month_run_end`), always strictly before the next
  window opens (`_cycle_hold_end` resolves and caps the hold). The scan includes one
  frost-anchor year before the earliest active-window anchor and walks `next_start`
  forward from the anchor year that produced the ended window. A short season whose fall frost precedes the window end has no hold, and a
  spring-only plan cannot year-alias its fruit months. Southern cycle 09-20/05-10: sweet
  pepper (12-18 weeks) and zucchini (6-10 weeks) stay 1.0 through 10 May and clear on
  11 May. Annual ripeness is also clamped to 0 outside the frost-free season when both
  frost dates exist. Non-fruiting annuals (radish) keep their pull window. Berlin 2026: tomato ripeness
  0 -> 0.71071 (21 Jul) -> 0.91 (21 Aug) -> 1.0 through 18 Nov -> 0 on 19 Nov; pepper
  0.66786 (21 Jul) -> 1.0 from 21 Aug through 18 Nov -> 0 on 19 Nov. Both show blossoms
  from their bloom months (tomato May-Jul, pepper Jun-Jul) before and during fruit.

Documentation: FR-3D-FORGE-05/20, section 8.29.11, the ADR-040 addendum, the roadmap and
the phenology/forge tests updated (`tests/unit/test_phenology.py` including short-season
and spring-only hold regressions, `tests/integration/test_seasonal_sprites.py`
family-garden end-to-end, `tests/unit/test_plant_forge_crown_form.py` bucket pairs,
`forge_plant` wood stability, multi-stem layout resolution, young-tree stability and
apple wood counts, `tests/unit/test_plant_forge_bloom.py` blossom-size override
regression).
