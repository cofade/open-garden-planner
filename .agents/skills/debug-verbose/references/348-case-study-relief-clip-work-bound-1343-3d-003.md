# Case study: whole-strip relief clipping repeated every cut-out on every row (PR #1343, 3D-003)

- **Symptom:** After #1333 fixed relief containment and phase by clipping every
  whole board/ridge strip, a 20 × 10 m `TERRACE_PATIO` with `SAND` and 96 circular
  60-vertex moss cut-outs (5,760 cut-out vertices, inside `MAX_CUTOUTS` and
  `MAX_CUTOUT_VERTICES`) built its raked-sand ridges in about 1.0 s instead of
  0.1 s; a 129 × 30 m variant took 4.3 s. Moving one moss island by 1 cm caused a
  synchronous `SceneSync.apply()` rebuild of about 1.0 s because the geometry-lane
  estimate counted only the court's four outline vertices. A 4,094-vertex circular
  raised deck took about 1.5 s against 0.1 s for the old identity path.
- **Wrong theories:** The time was blamed on the new whole-strip clipping itself
  (so it was tempting to restore an identity special case) or on the row/piece
  caps being too high. The caps were not exceeded; one 20 × 10 m court is one item
  with one region.
- **Key evidence:** Profiling showed `_snap_to_boundary` and `_boundary_segments`
  taking 0.62 s and 0.28 s, and `clip_relief_strip` converting 15,092 ring paths
  in 0.40 s for 154 rows. Every row passed all 96 cut-outs to `pyclipper`, rebuilt
  each cut-out integer path and every boundary segment (`outer + holes + cut-outs`),
  and each snapped piece vertex measured distance against all 5,760 segments.
  An in-memory experiment that filtered masks by row bounds with the 0.001 cm snap
  tolerance produced identical meshes and reduced the average candidates from 96
  to about 2 per row. For the dense outline, the ear clipper spent 0.20 s of the
  0.31 s on 67 convex strips (135,609 Python point-in-triangle generator calls).
- **Root cause:** The whole-strip clipping fix was geometrically right but repeated
  path preparation, boundary construction and all-segment snapping per row and
  per vertex, so work scaled with rows × contextual cut-out vertices and with
  rows × dense outline vertices. Row/piece caps count output, not this repeated
  work. Strictly convex clipped strips also paid the ear clipper's quadratic
  Python ear search even though its exact output for a convex loop is a simple
  fan sequence.
- **Fix:** `ReliefCutouts` and `ReliefStripClipper` (`core/shadow_geometry.py`)
  prepare integer paths and row bounds once per builder call; `_ReliefRegion`
  passes only holes/cut-outs whose row bounds meet the strip within
  `_SNAP_TOL_CM + 2 * RELIEF_CLIPPER_STEP_CM` (0.001002 cm). `_BoundarySnap` crops
  boundary segments per strip and filters by segment AABB before the nearest-point
  formula. `triangulate_polygon` (`core/scene3d/polygon.py`) validates strictly
  convex loops and emits the same `(last, k, k + 1)` plus final-triple sequence
  the ear clipper produces, leaving concave loops on the existing path. Full-strip
  clipping and exact containment are unchanged. All 60 sampled meshes across
  angles, transforms, notches/holes, triangles/islands, scaled/offset decks and
  sand, 96-cut-out courts and the dense deck stayed byte-identical. Local builder
  medians: 20 × 10 m sand 171 ms, 129 × 30 m sand 640 ms, dense deck 145 ms; the
  real-snapshot 96-island edit rebuilds only the court and adds 304 candidate
  masks over 154 rows (average 1.97). Pinned by
  `tests/unit/test_scene3d_l4_surfaces.py::test_sand_relief_prepares_cutouts_once_and_clips_only_strip_candidates`,
  `::test_dense_outline_deck_snaps_only_strip_local_boundary_segments`,
  `tests/integration/test_relief_clip_work.py::test_a_sand_court_with_96_moss_islands_rebuilds_once_with_bounded_clip_work`
  and `tests/unit/test_scene3d.py::TestTriangulation::test_convex_ring_keeps_the_ear_clippers_triangle_order`.
- **Lesson:** When a correctness fix makes a builder clip every strip, count the
  work per strip and per vertex against the complete context (cut-out masks,
  boundary vertices, dense outlines), not just the output row/piece caps. Prepare
  paths and bounds once, filter candidates by the strip's row interval including
  the snap tolerance and clipper grid step, and verify candidate filtering with
  byte-identical meshes. Pin work counts and a real snapshot edit, not only wall
  time; certify dense convex clipping separately from the ear clipper's exact
  triangle order. See
  [ADR-071 addendum](../../../docs/09-architecture-decisions/ADR-071-per-object-fill-transform-as-additive-appearance-metadata.md),
  section 8.29.12, PF-L3D-61 and the accepted
  `visual/appearance-sync.md` lesson.
