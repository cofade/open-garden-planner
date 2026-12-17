# Case study: counting per-caster shade needed exact seam cells (#855)

The Hours of Sun map built an O(N^2) pairwise partition for plans with open frames
(pergolas, trellises, garden lights). A counting prototype (one additive QImage count
per transmittance group, factor `t ** count`) was fast but disagreed with the
weighted map on 74–119 cells, and the first boundary fix still left one
family-garden cell 10.26 min apart.

- **Wrong theories.** That the weighted partition was the slower but exact reference
  and the QImage count was only rounding; that clipping every owner to an AABB and
  taking the darkest covering transmittance was a safe fallback. The AABB prototype
  lent a distant darker owner's transmittance to a cell, turned an oblique fence
  opaque in one sample, and changed 74–119 cells against the weighted map.
- **Evidence.** The geometry vs a painter: a QPainter path uses Qt's top-left fill
  rule at cell centres, while `points_in_polygons` is strict even-odd geometry; the
  two differ exactly on cells whose centre lies on (or within fixed-point reach of)
  an edge. Recounting the same batch shifted by four ±0.05 px (`_COUNT_SHIFTS`,
  0.5 mm on a 10 cm cell, larger than Qt's 1/64 px grid) marks every cell whose
  count changes (`CountingRaster.boundary`). Resolving those cells with
  `points_in_polygons` per owner — opaque union once, every porous owner, nearest
  owner's transmittance when no owner contains the centre — matched the weighted
  map on 0 cells for food-forest and left 1 boundary cell on family-garden (10.26
  min; no cell flipped between full sun and full shade). Measured final (dev box):
  food-forest 300 x 200, 139 casters, 2,405 -> 1,862 ms; family-garden 240 x 160, 89
  casters, 3,265 -> 2,262 ms; 500 garden lights one sun at 10°: sweep 146 ms + factor
  665 ms -> 10 + 52 ms; at 4°: 378 + 1,461 ms -> 10 + 91 ms, factor max abs 0.000 and
  0 cells.
- **Cause.** A painter's fill rule is not geometry, and the union's presence must
  come from the same union raster the solid path paints. A cell whose centre is on
  a shadow edge is inherently ambiguous between a rasterizer and strict geometry;
  only those cells need a second exact pass.
- **Fix.** `CountingRaster(counts, boundary)` plus `count_rasterize_polygons_qimage`'s
  four shifted recounts; `_counting_sun_factor` unions opaque owners once
  (`shadow_geometry.union_polygons`), takes presence from the union raster, resolves
  boundary cells by `points_in_polygons` and uses `_nearest_owner_transmittance` (never
  a distant AABB owner) for painted cells no owner contains. `HeatmapWorker` passes
  `count_rasterize_polygons_qimage`; the weighted path stays the fallback/reference.
- **Follow-up (senior review).** The first counting cut still took the unfiltered
  `compute_grouped_shadows` union, which contained `transmittance=1.0` casters: an
  overlapping transparent caster lent a porous neighbour's shade to boundary cells
  (up to 390 minutes of phantom shade), and `boundary & union` missed `~painted & union`
  cells. See case study 320 for the fix: the union is rebuilt from the effective
  owners when transparent geometry was supplied and every `(boundary | ~painted) & union`
  cell is resolved. A second review round found four cardinal shifts miss a 90° corner
  on a cell centre (`+213.75 min` on a pergola+shed plan); the shifts are now the four
  diagonals and `test_a_corner_on_a_cell_centre_is_still_resolved_by_exact_geometry`
  pins the corner.
- **Lesson.** When a raster image is used to count overlapping geometry, paint the
  counts additively, flag count-unstable cells with sub-pixel recounts, and settle
  those by exact geometry; make the union and the owner list describe the same casters
  and resolve every union-painted cell without a count. Prove the residual cannot flip
  a cell between full sun and full shade before accepting it. Keep the union call once
  for opaque owners.
- **Regression pins.** `tests/unit/test_counting_shade_raster.py`,
  `tests/integration/test_open_frame_shade.py::test_the_worker_counts_porous_plans_without_the_pairwise_partition`.
