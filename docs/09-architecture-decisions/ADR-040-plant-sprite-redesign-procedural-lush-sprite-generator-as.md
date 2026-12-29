---
id: ADR-040
title: "Plant Sprite Redesign — Procedural \"Lush Sprite\" Generator as Single Source of Truth"
status: "Accepted (2026-07-27)"
legacy_anchor: adr-040-plant-sprite-redesign--procedural-lush-sprite-generator-as-single-source-of-truth
---

# ADR-040: Plant Sprite Redesign — Procedural "Lush Sprite" Generator as Single Source of Truth

**Status**: Accepted (2026-07-27) | **Context**: issue #281 (Visual Refresh Package 2 — the plant-art follow-up ADR-039 deferred)

**Problem.** The 108 species + 15 category SVGs were hand-authored quick solutions from Phases 6/11: soft translucent blobs (opacity-stacked circles/ellipses over a radial-gradient base) that read washed-out and contourless on the canvas, with no shared construction rules, no provenance, and no way to restyle the set coherently — changing the look meant re-drawing 123 files by hand. The user chose a complete redesign ("Komplett neu") toward game-sprite quality (reference: Hay-Day/Gardenscapes-class plant art).

**Decision — the generator IS the asset.** All 123 SVGs are emitted by one seeded, deterministic script, `scripts/generate_plant_sprites.py`; the committed SVGs are build artifacts that must byte-match regeneration (enforced by `--check` and `tests/unit/test_plant_sprite_conformance.py::TestDeterminism`). The user-approved **"Lush Sprite"** style (contact-sheet sign-off 2026-07-26, style lab in the session scratchpad; contract in `resources/plants/README.md`) is expressed as composable primitives — shingled leaf rings with per-leaf tip→base linear gradients, a dark occlusion copy under every leaf, a scalloped base cloud so no background shows through, glossy radial-gradient fruit with occlusion ring + specular, chunky bloom puffs/clusters — assembled by ~13 archetype builders (canopy, mound, rosette, grass/feathery/allium, conifer, palm, head, climber, ground, single-flower, hedge). Each species is a 1-5-line recipe (archetype + palette + signature features). Two hard invariants: **(a) rotation safety** — top-down view with radial shading only (light from straight above), because `core/plant_renderer.py` applies a stable per-item random rotation; any baked light direction would rotate with the plant. **(b) QtSvg subset** — QSvgRenderer ≈ SVG 1.2 Tiny, so linear/radial gradients, opacity and transforms only; no filters/masks/clipPath/CSS/text (they silently drop or render wrong). Recognizability beats botany at plan scale: each species keeps one signature cue (fruit color, bloom shape, rib color, root-veg bulb "shoulder" at the center — the latter carried over from the legacy set's convention). `categories/hedge_section.svg` keeps its legacy rectangular viewBox `10 25 80 50`.

**Method note (the #281 technique, now in the `ogp-asset-forge` skill).** Quality came from the *visual self-review loop*: render with the app's REAL engine (QSvgRenderer offscreen at 256/64 px), actually view the output, grade against the contract, iterate (capped ~3 rounds per subject). Three full-set review rounds fixed, among others: mandala gaps between leaf rings (→ base cloud + density), a ring-advance floor so tiny-leaf species (thyme) reach the center instead of leaving a donut, green-on-green pod invisibility (→ dark outline + brightened capsule), and a caterpillar-banding lavender spike (→ the approved plump bloom-puff design).

**Alternatives rejected.** *Image-model generation* (no vector output, no determinism, no provenance, license risk — asset-forge forbids it for repo assets); *hand-redrawing 123 SVGs* (weeks of work, style drift guaranteed, unrepeatable); *runtime procedural painting in QPainter* (would bypass the existing SVG pipeline, cache, and DXF/PDF export paths for zero benefit — the renderer consumes SVGs today and keeps doing so unchanged).

**Consequences.** Zero code changes in `core/plant_renderer.py` — same filenames, same lookup, same caching; the change is pure assets + tooling. Restyling the whole set (or one species) is now a parameter edit + regeneration; new species need one recipe line + a `_SPECIES_FILES` alias. Gates: per-file contract test (coverage vs the generator tables AND the renderer maps, well-formed XML, QtSvg-subset element/attribute/color allowlist walk, viewBox, QSvgRenderer-accepts) plus the §8.10 integration test rendering every sprite to visible pixels through `render_plant_pixmap` (incl. tint, rotation, 16 px growth-model size). File sizes grew from ~1-3 KB to 10–80 KB per sprite (up to ~990 elements after the dome-foreshortening manual-test refinement; total set 5.8 MB vs 0.19 MB legacy — the dominant installer-payload growth of this package), and a cache-miss render costs measurably more — ~4–7× per parse+paint (e.g. zinnia at 128 px: 0.22 → ~1.1 ms paint, measured offscreen on the dev machine — the small-leaf simplification of the dome round made dense sprites slightly cheaper again; ~60 ms for 100 cold 64 px pixmaps) — but pixmaps stay cached per (file, size, rotation, tint) as before, so the cost appears only on first paint after a cache flush and interactive pan/zoom is untouched. The §8.10 gate doubles as the issue's **visual-weight metric**: per-sprite ink-coverage bounds + a species-wide spread cap + a 16 px legibility floor (measured basis in `resources/plants/README.md` rule 8). A second manual-test round reworked the star-form archetypes (conifer branch-whorl layers, clumped grass/fern tufts, dense allium fountains) and regenerated the on-canvas hedge texture (`hedge.png`, tileable by construction) in the same leaf language — the hedge POLYGON fills with that texture, not with `hedge_section.svg`. See §8.22 for the how-to; FR-PLANT-ART for the user-facing requirements.

## Addendum for #839 — seasonal layers on the plan

**Status**: Shipped in v1.55.17 after owner manual test (2026-12-28; issue #839, PR #1307).

The 2D plan showed ripe fruit on bare-tree days. Recolouring the whole illustration
would leave the fruit silhouette in place. Separate files for each combination
would duplicate the leaf art and multiply the number of recipes.

Keep one illustration per sprite. The generator groups its leaves, fruit (including
pods) and flowers separately wherever it has accents. A shared `seasonal.svg`
supplies winter wood, sparse leaves, resting shoots and blossom colours for
illustrations without flower art. Branches and blossoms use the same seeded forks.
The full illustration still identifies a species in lists, Plant Details and
placement previews. A thumbnail of an example shows the example's showcase day.

Use `core.phenology` for both views, including the specimen's recipe over the
species, the harvest anchor, frost dates and hemisphere. At zero leaf density
show bare wood or, for a plant with a leaf window, resting shoots. Deciduous
crowns below half density carry green leaves at bud break and amber leaves
during leaf fall, using the calendar's autumn colour signal.

Require both an active window and the corresponding organ. A tomato's bloom
months alone do not create blossoms, and harvesting lettuce does not put fruit
on its leaves. The cactus crown flower belongs to its identification picture.
Fruit-tree blossoms can precede leaf-out. Where the requested 3D blossom hue
has no shared 2D layer, keep the species hue. A missing blossom never selects
white. As in `Garden.qml`, fruit opacity starts above `RIPENESS_PROGRESS_FROM`.
Heads and root shoulders remain identification marks.
A plant without a leaf window or deciduous habit keeps its foliage. The plan
shows discrete states and omits the continuous colour and ripening ramps of 3D.

Only the picture changes. The timeline still owns presence and growth, and
the edit footprint, undo history, file format and Agent API stay unchanged.
The raster key includes the visible state so repeated dates share a picture.
During animation a mature plant keeps its Qt device cache while its spread
and visible layers stay the same.
The plan, PNG, SVG, report and print use the same item painter.
`tests/integration/test_seasonal_sprites.py` compares every example with the
forge on 21 April, June, September and December and checks rendered pixels.

## Addendum for #1311 — tomato and pepper blossoms in the shared recipe

**Status**: Shipped in v1.55.19 (2026-12-29; [PR #1321](https://github.com/cofade/open-garden-planner/pull/1321)) after owner manual testing.

The #839 rule stands: bloom months alone never create a blossom; a species needs an organ
in its recipe. Tomato and sweet pepper were the gap: their `bloom_months` (May-July and
June-July) had no flower, so 2D stayed green until the fruit layer switched on and never
showed the bloom stage. `core/plant_art/recipes.py` now gives tomato a yellow 5-petal
flower (`radius=3.4, n=6`) and pepper a white one (`radius=3.0, n=6`), and both SVGs were
regenerated with a bloom group and the new pepper fruit palette (`FRUITS["pepper"]`,
warmer orange-red than tomato; pepper's fruit kind is `pepper`). The 2D sprite therefore
shows the same blossom stage as the forge, July flowers with fruit, and ripe fruit through
its cycle's first fall frost (#1311 hold rule in `core.phenology`). The family-garden
end-to-end test in `tests/integration/test_seasonal_sprites.py` pins the 2D flags and rendered layers
against the shared calendar on 21 May, June, July, September, 18 and 19 November.
