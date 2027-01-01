---
id: ADR-071
title: "Per-object fill transform as additive appearance metadata"
status: "Accepted (2026-11-02, package #674/#665/#690)."
refs: ["#665"]
legacy_anchor: adr-071-per-object-fill-transform-as-additive-appearance-metadata-issue-665
---

# ADR-071: Per-object fill transform as additive appearance metadata

**Status**: Accepted (2026-11-02, package #674/#665/#690).

**Context.** Fill textures were painted at one fixed tile scale and orientation.
Rotating the object to align decking, roof tiles or paving also rotates its
geometry and every measurement, and baking rotated assets is combinatorial. The
only fudge was picking a different pattern — the plan stayed geometrically exact
but visually misleading (boards running the wrong way, tiles out of phase between
two roof planes).

**Decision.** Add three **display-only** values per filled object: pattern angle
(degrees clockwise as displayed, 0 = as authored), pattern scale (multiplier,
1.0 = the authored tile) and pattern offset X/Y (centimetres in the item's own
frame, negative allowed). They live in `core/fill_patterns.FillTransform`, are
applied as a `QBrush` transform on top of the cached tinted texture, and travel
in an additive `.ogp` block:

```json
"fill_transform": {"angle_deg": 30.0, "scale": 1.5, "offset_x_cm": -12.5, "offset_y_cm": 7.0}
```

The identity is **never serialized**; old plans load with the identity and no
visible change, so `FILE_VERSION` stays `"1.4"`. The stored block is read
leniently (unknown/malformed/non-finite fields fall back; a zero or negative
scale becomes 1.0), and a non-finite value is never written — `json.dump` would
otherwise emit a JSON `NaN` that cannot reopen. An integer too large to become
a float (`10**400`) is malformed for these fields and falls back to its default
on read; `to_dict()` drops the block rather than raising `OverflowError`.

**Composition.** The offset is applied in centimetres in the item frame and is
independent of angle and scale (`translate · rotate · scale`). A HOUSE's
`_paint_with_ridge` composes the user transform *inside* the canonical ridge
frame (`ridge_tx · user_tx`), on both the normal and mirrored halves, so a
default transform is byte-identical to the previous roof and a user angle turns
the tiles relative to the roof while the two planes stay mirror images.

**Scope.** Geometry, area, snapping, selection, DXF/export coordinates and the
Agent API's centimetre contract are untouched. The Properties panel exposes the
four controls for filled shapes AND for the patterned path styles (gravel path,
dirt path), whose stroke samples the same brush; a plain line has no pattern
row. The 3D ground/face texture sampling keeps its existing untransformed tile
ruler; this is a 2D display property, stated in FR-EDIT-23 and the Properties
tooltip. Extending the transform into 3D materials is separate work.

**Consequences.** A new appearance attribute must be added to the one
copy/restore list (`core/item_look._LOOK_ATTRIBUTES`), the one brush builder
(`fill_brush`) and the save/load look path (`restore_stored_look`) — those three
seams already exist, so Copy appearance, material changes, undo/redo and reload
stay in step (`style_gaps` verifies it). Pinned by
`tests/unit/test_fill_transform.py` (model, leniency, composition, rendered
clockwise sign and tile period) and `tests/integration/test_fill_transform.py`
(panel spins + Reset, one command per change, geometry unchanged, save/reload,
copy appearance, roof composition).

**Alternatives rejected.** *Rotate the object* (changes geometry and all
measurements); *bake one texture per angle/scale* (combinatorial and still not
user-adjustable); *do nothing* (the status quo the issue documents). A per-object
key inside `metadata` was also rejected: this is appearance, and the existing
appearance seams all operate on typed attributes, not free-form metadata.

## ADR-071 addendum: the pattern transform reaches 3D materials (#1320)

**Context:** The original decision kept 3D sampling on the untransformed tile
ruler and called the transform a 2D display property. Issue #1320 shows the cost:
a terrace whose boards were turned, scaled or shifted in 2D kept the authored
board direction in 3D. The same omission affects every 3D fill: the ground bake
painted the item untransformed, a raised solid's `fill_texture` cap ignored the
pattern controls (#628 follow-up), and the custom fill shaders (`water.frag`,
`water_door.frag`, `built_snow.frag`) sampled `UV0` directly.

**Decision:** The value moves to the Qt-free
`core/scene3d/fill_transform.py` (re-exported by `core/fill_patterns.py` so
every existing import keeps working). The canvas builds its `QTransform` through
a builder registered by `core/fill_patterns.py`, keeping `core/scene3d` free of
Qt. One sampling contract connects the two worlds:

```text
t = R(-angle) * (p - offset) / (scale * 256 cm)
```

with `R(a)` the counter-clockwise rotation in the y-up plane. A record carries
two plain values, both material data (never geometry identity):

* `Material.fill_transform`: the item's raw transform. The ground bake paints
  the item with `create_pattern_brush(pattern, colour, fill_transform)`, matching
  the 2D canvas directly.
* `Material.mesh_fill_transform`: the same transform folded into the record's
  UV frame. Every shape except a circle has the same transform; a circle's
  record has no turn because its footprint is a disc, and the turn lives in
  `Paint.rotation_deg` about `paint_origin`. Folding it gives
  `angle_eff = angle + turn` and `offset_eff = origin + R(turn) * (offset - origin)`.

`FillTransform.texture_mapping()` converts the effective transform into Qt's
`Texture` UV mapping (`rotationUV = -angle_deg`, `scaleUV = 1/scale`,
`positionU/V` matching the formula above) for the principled material. The
same values become the `uFillTransform` vec4 uniform for the custom fill
shaders, whose `fillUV()` function applies the identical formula; ripples and
normals stay in plan-space `UV0`. The Quick3D host shares the picture data per
(pattern, colour) as before, creates a fresh mapped `Texture` wrapper per Model
only when the effective transform is non-identity, and updates the wrapper or
uniform on a transform-only material change with no picture upload and no
geometry rebuild. Sanitising at the snapshot boundary uses the existing lenient
`FillTransform.from_dict(to_dict())` round trip, so a NaN or non-finite value
becomes the identity before it can reach a shader. Identity keeps the exact old
picture, texture and uniform default.

**Procedural relief and secondary ground-bake painters (3D reviews of #1326).**
Two relief builders cannot express the transform in UVs alone: `surfaces._deck`
and `surfaces._raked_sand` read the quantised `params["surface_fill_transform"]`
(`PARAM_SURFACE_FILL_TRANSFORM`, in `BUILD_ONLY_PARAMS` and exempt from the length
bound as `DIMENSIONLESS_PARAMS`), written by the snapshot only for
`TERRACE_PATIO`/`DRIVEWAY` (`surfaces.RELIEF_TRANSFORM_KINDS`) with `DECK_PATTERNS`
or ground-level `SAND` (`height is None`; a raised sand court takes the plain
textured-platform branch, so its transform is material-only) when the folded
transform is non-identity. The builder turns outer,
hole and cut-out rings into the pattern's row frame (`R(-(angle - 90°))`; see the
#1333 addendum below), scales board/ridge width and spacing by `scale`, and takes
the row phase from the offset in that frame. Every board or ridge row is an
axis-aligned strip in that row frame: `_clipped_regions` clips it through
`core.shadow_geometry.ReliefStripClipper` (`clip_relief_strip` remains the one-shot
wrapper; the scene3d package may not import `pyclipper` directly under ADR-048) to
intersect the whole strip with the region outline minus holes and, for sand, minus
cut-out rings on a fine 1e-6 cm grid,
snaps boundary vertices back to the true ring edges, and turns the clipped slabs
back by `R(angle - 90°)`. The integer clipper paths, source boundary segments and
row bounds are prepared once per builder call; each strip clips and snaps only
against holes, cut-out masks and boundary segments whose row interval meets it
within the 0.001 cm snap tolerance plus two 1e-6 cm clipper grid steps (3D review of
PR #1343, 3D-003). Deck rows include partial bands at both edges (no
dropped 10.5 cm offset slot or perimeter sawtooth), and a raised wooden deck gets a
solid dark sub-deck cap under the boards (with the unrotated footprint's kerb) so
gaps never expose the lawn through the hollow skirt. Raked-sand rows stay between
`min(y) + width/2` and `max(y) - width/2`, so both ridge edges stay inside the
court. Absent, malformed and identity input go through the same whole-strip clip
as transformed input (3D review of PR #1343: the former board-run/ridge scan
missed narrow notches and holes and overhung oblique edges); a raised deck whose
scaled gap pushes every board row outside a narrow footprint falls back to the
full-height textured platform so the declared solid top is preserved (zero-board
height gate, 3D review round 8), and a deck/ground-sand transform edit is therefore
`SceneDiff(geometry=..., material=...)`; every other patterned fill, including
raised `SAND`, remains a material-only diff. The ground bake's styled polyline painter (`PathStylePaint`
for `GRAVEL_PATH`/`DIRT_PATH`) receives `material.fill_transform` just as the
canvas item does, so a rotated, scaled or shifted path texture agrees with 2D.

**Consequences:** A transform-only edit is a material diff for every shape except
the deck/sand relief above, which also re-keys geometry; a circle's turn is folded
into material data (`SceneDiff(material=...)`). The 2D brush, the ground bake
(including styled textured paths), raised caps, terraces, ponds, raked sand, deck
boards and the snow-covered fill path all sample the same transform. FR-EDIT-23's
2D-only wording is superseded; no `FILE_VERSION` change and no new persisted
field. Pinned by
`tests/unit/test_fill_transform.py` (Qt-free model, UV mapping formula, circle
turn folding, material data), `tests/integration/test_scene3d_fill_phase.py`
(the ground bake and a raised cap agree with 2D under angle, scale and offset),
`tests/integration/test_scene3d_snapshot.py::TestFillTransformAndRaisedBedFrame`
(deck/sand geometry re-key, material-only for other patterns),
`tests/unit/test_scene3d_l4_surfaces.py` (relief identity exactness, transform
turns/scales, identity notch/hole/triangle containment, phase continuity, clipped
footprint overhang, closed raised sub-deck, bounded board gaps and zero-board
raised-deck height), `tests/integration/test_scene3d_ground_bake.py::TestParityOfPaths`
(styled path transform parity), `tests/unit/test_quick3d_adapter.py`,
`tests/unit/test_quick3d_qml.py::test_a_pattern_transform_reaches_both_render_paths`
and `tests/ui/test_quick3d_host.py`.

**Alternatives rejected:** rotating the record transform (a circle's footprint
still needs its own turn and every non-circular turn is geometry); baking one
picture per transform (combinatorial and defeats per-object edits); applying the
mapping only in the shaders (the principled `vcPart` path shares the same
`patternMap`); keeping a second 3D-only transform format (two sources of truth
for one user control).

## Addendum (relief row frame follows the 2D texture v axis, #1333)

**Context:** After #1320/#1326 the 3D pattern transform reached every consumer,
but the owner's side-by-side view of a `TERRACE_PATIO` with `WOOD` at Pattern
Angle 35° showed the 2D boards at 35° and the 3D deck boards on the perpendicular
axis. The phase shift was exactly 90°: the 2D `WOOD`/`DECKING` textures run their
planks along texture **v** (local `+y` at identity) and repeat them along **u**,
and raked `SAND` follows the same convention, while `surfaces._deck` and
`surfaces._raked_sand` treated `angle_deg` as the row frame directly and laid
rows across local `x` for the identity fast path. The first fix used
`angle + 90°` and kept that identity fast path; 3D review of PR #1343 then
measured that the separate scan covered a 6 cm × 200 cm perimeter notch at 30 cm
height, overhung a triangular sand footprint by 1.043 cm, and jumped every seam
by half a spacing (7.4 cm on a wooden deck, 6.5 cm on sand) when a 0.01 cm
longitudinal offset left identity.

**Decision:** The relief row frame is the pattern frame turned -90°:
`surfaces._row_frame_angle(angle_deg) = angle_deg - 90.0`. It keeps the same
undirected plank/ridge axis as `+90°`, but makes the row coordinate the positive
texture-u projection, matching the identity layout's phase: at 0° the row
coordinate is `+x`, a longitudinal `offset_y` leaves rows unchanged, and a
transverse `offset_x` moves them by its full amount. `_deck` and `_raked_sand`
compute their rotation (`cos_a`/`sin_a`) and row phase from that frame, so
`_turned_ring()` maps a ring by `R(-(angle - 90°))` and the row offset is
`R(-(angle - 90°)) · offset` (this supersedes the `R(-angle)` wording of the
#1326 addendum above). Both builders use one path for every input: each full row
strip is clipped by `_clipped_regions()`/`ReliefStripClipper` against the region
outline minus holes (and, for sand, minus cut-out rings). There is no
`_transpose_ring()` or beam-based identity scan; explicit identity and absent
input still produce identical meshes, and the raised-deck sub-deck cap, skirt and
zero-board platform fallback are preserved. No UV mapping, snapshot parameter,
ground-bake painter or shader changed: only the two procedural relief builders'
row frame and clipping path. The outcome is that a pattern at angle θ runs its
boards/ridges at θ in both 2D and 3D (at 0°, 35°, 45°, 90°, 135°, 180° and 270°),
identity/transformed paths agree on excluded areas and phase, and the authored
identity layout is kept.

**Alternatives rejected:** turning the whole record by 90° (moves the footprint
and breaks non-relief surfaces); rotating the UVs instead of the relief geometry
(procedural boards have no UV frame); changing the 2D texture convention instead
(breaks every existing plan's 2D artwork and the authored texture assets); keeping
a sampling-only identity scan (cannot see a notch or hole narrower than its
sample spacing and overhangs oblique edges).

**Consequences:** Product code changes are limited to
`core/scene3d/builders/surfaces.py` (`_deck`, `_raked_sand`, prepared clip/snap
contexts), `core/shadow_geometry.py` (`ReliefStripClipper`, `ReliefCutouts`) and
`core/scene3d/polygon.py` (a convex shortcut in `triangulate_polygon` that keeps the
ear clipper's exact triangle order). The dead
`_region_edges`/`_inside_at`/`_overlap`/`_subtract_runs`/`_board_runs` helpers and
the `beam` import were removed. Tests that encoded the old horizontal-row convention
(comb outline, narrow-footprint board gap, offset axis) were transposed with the new
axis. Pinned by
`tests/unit/test_scene3d_l4_surfaces.py::test_relief_runs_along_the_2d_pattern_axis`,
which measures the top-face principal axis of `_deck`/`_raked_sand` meshes and
compares it with the `+v` axis of `FillTransform(angle_deg).brush_transform()`
for `WOOD`/`DECKING`/`SAND` at all seven angles,
`::test_identity_relief_keeps_a_narrow_perimeter_notch_clear`,
`::test_identity_relief_keeps_a_narrow_hole_clear`,
`::test_identity_sand_ridges_stay_inside_a_triangular_footprint`,
`::test_identity_sand_ridges_avoid_a_triangular_island_cutout`,
`::test_deck_identity_phase_survives_small_offsets`,
`::test_sand_identity_phase_survives_small_offsets`,
`::test_sand_relief_prepares_cutouts_once_and_clips_only_strip_candidates` and
`::test_dense_outline_deck_snaps_only_strip_local_boundary_segments`, plus
`tests/integration/test_relief_clip_work.py` (real snapshot → `SceneSync` single-island
edit and bounded clip candidates) and the existing clipped-relief, sub-deck,
bounded-gap and zero-board tests. FR-EDIT-23, FR-3D-BUILT-09, §8.29.12, PF-L3D-60,
PF-L3D-61 and the accepted `visual/appearance-sync.md` lesson record the capability
and lesson; debug-verbose case studies 345 and 348 keep the narrative.

## Addendum (prepared relief clipping work bounds, PR #1343 3D-003)

**Context:** Whole-strip clipping fixed containment and phase (3D-001/3D-002), but the
first version repeated path conversion, boundary-segment construction and
full-boundary snapping for every cut-out mask on every ridge row: a 20 × 10 m sand
court with 96 sixty-vertex moss cut-outs built in 1.1 s and its 129 × 30 m variant in
5.0 s, and a single cut-out move caused synchronous `SceneSync.apply()` rebuilds of
about 1 s because the geometry-lane estimate counted only the court's four outline
vertices. A 4,094-vertex circular raised deck similarly repeated snapping and ear
clipping per strip (about 1.5 s).

**Decision:** `ReliefStripClipper` and `ReliefCutouts` (`core/shadow_geometry.py`)
prepare the integer paths and row bounds once per builder call; each strip clips
against only holes and masks whose row interval meets it within the 0.001 cm snap
tolerance plus two 1e-6 cm clipper grid steps. `_BoundarySnap` crops source segments
per strip and uses an AABB prefilter before the nearest-segment distance. Strictly
convex clipped rings take `_convex_triangles` in `core/scene3d/polygon.py` to emit the
same ear-clipper triangles without repeated Python point-in-triangle scans; concave
rings stay on the ear clipper.

**Consequences:** Full-strip clipping, exact containment and mesh output are
unchanged: meshes are byte-identical to the previous head across 60 relief cases (all
angles, transforms, notch/hole, island/triangle, scaled/offset, 96-cut-out courts and
dense deck). Measured local builder medians fell to 171 ms (20 × 10 m sand), 640 ms
(129 × 30 m sand) and 145 ms (dense 4,094-vertex deck); the regression test's
96-island edit rebuilds only the court with 304 candidate masks over 154 rows (average
1.97 instead of 96). Pinned by the work-count and convex-order tests listed under
Consequences above and `tests/integration/test_relief_clip_work.py`; PF-L3D-61 and
debug-verbose case study 348 record the lesson.

**Round-3 follow-up (overlapping cut-out masks):** Row-interval candidate filtering
only bounds work for spatially separated masks: 96 nested elliptical masks on a
129 × 30 m court still produced 77,609 candidate masks (up to 96 per strip) and
5.4 s synchronous edits. `ReliefCutouts` now unions all masks once per builder call
on the integer clip grid (NonZero winding keeps the same excluded region as the
per-strip multi-clip difference; a clipper failure keeps the individual masks), so
nested masks collapse to the outer path while disjoint masks keep their own paths.
The sync controller additionally routes a pass to the geometry lane when the
contextual cut-out vertices (`params["lawn_cutouts"]`) reach
`PREPARE_OFF_THREAD_CUTOUT_VERTICES` (2,000), because their clipping work multiplies
by the strip count while the outline estimate saw only four vertices. All 60 sampled
meshes stayed byte-identical; the nested arrangement now processes 138/893 candidate
masks (at most 1 per strip) and rebuilds a moved island in 0.13 s (20 × 10 m) and
0.81 s (129 × 30 m). Pinned by the union, equivalence and nested-snapshot tests in
`tests/unit/test_scene3d_l4_surfaces.py` and `tests/integration/test_relief_clip_work.py`,
the lane tests in `tests/integration/test_view3d_sync_controller.py`, PF-L3D-61 and
debug-verbose case study 349.

**Round-3 follow-up (hole-edge topology, 3D-004):** When no cut-out candidate met a
strip, skipping the difference pass let CT_INTERSECTION leave a zero-width bridge
(overlapping collinear edges) along a hole boundary whenever a strip edge aligned
with it; extrusion turned the bridge into coincident vertical walls while planar
area stayed unchanged (18 instead of 19 sand pieces, 4 crossing wall triangles).
`ReliefStripClipper.clip` now re-subtracts the meeting holes in the difference pass
(geometrically idempotent, topologically normalizing) whenever hole-boundary
geometry is present, including hole-bearing strips without any contextual cut-outs;
hole paths are normalized to positive orientation for the NonZero clip fill. Pinned
by the aligned-clip rotation tests, the no-cutout normalization test and the sand
extruded-side-face regression in `tests/unit/test_scene3d_l4_surfaces.py` (all fail
with the fix disabled). The 60-case mesh matrix is unchanged except for vertex
ordering in `SAND-ground-hole`, whose order-independent geometry digest is identical.
