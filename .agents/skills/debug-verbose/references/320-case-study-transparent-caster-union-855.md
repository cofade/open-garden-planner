# Case study: a transparent caster lent a neighbour's shade (#855)

The counting Hours-of-Sun path passed `compute_grouped_shadows`' union straight into
`_counting_sun_factor`. That union still contained `transmittance=1.0` casters (a
gable with no frame), so a boundary cell of a porous or solid caster overlapped by a
transparent one was painted as union-shaded and resolved to the porous neighbour's
transmittance instead of full sun.

- **Wrong theories.** That filtering `through >= 1.0` while building `all_owners` was
  enough; that the original transparent-caster test covered it. The test called
  `compute_sun_exposure` without `count_rasterize` (so it never ran the counting path)
  and placed the casters far apart.
- **Evidence.** Isolated probe: one `transmittance=0.5` caster plus one overlapping
  `transmittance=1.0` caster differed on 18 cells across 4 sun positions
  (`max_diff = 0.500`), and a full day map showed up to 390.0 minutes of phantom shade.
  A second probe with `count_rasterizer_reference` (`boundary` all false) paired with
  the QImage presence raster showed 3 cells wrong by 0.500 because
  `boundary & union` skipped `~painted & union` cells.
- **Cause.** Two helpers disagreed on which casters shade: the union included
  transparent casters while the owner list did not, and the exact-resolution mask only
  covered boundary cells, not every union-painted cell without a count.
- **Fix.** `_counting_sun_factor` notes when a `through >= 1.0` caster had geometry and
  rebuilds the union from `all_owners`; it resolves every `(boundary | ~painted) & union`
  cell. `_paint_count_batch` builds its `QPainterPath`s once per batch (`_count_paths`)
  and reuses them across the five shifts. The regression test now runs
  `count_rasterize_polygons_qimage` with overlapping porous, transparent and solid
  casters and checks per sun; a second test forces a missed union pixel.
- **Lesson.** The set of casters in the union and in the owner list must be identical;
  once presence comes from a union raster, resolve every painted cell without a count,
  not only the cells a boundary mask happens to flag. A regression test must run the
  code path it claims to protect.
- **Regression pins.** `tests/unit/test_counting_shade_raster.py::test_a_transparent_caster_casts_no_shade`;
  `tests/unit/test_counting_shade_raster.py::test_counting_path_resolves_every_union_pixel_the_counts_missed`.
