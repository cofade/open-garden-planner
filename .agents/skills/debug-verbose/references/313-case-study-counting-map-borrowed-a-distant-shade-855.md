# Case study: the counting map borrowed a distant plant's shade (#855)

The new counting-raster hours-of-sun map passed its unity tests and the 500-light
speed gate, then the open-frame integration test failed: on a 30°-turned trellis
the map read 8.4 minutes DARKER than the solid twin at one cell, where it must
be lighter. The cell sat 4.6 m west of the frame, in the low-sun edge of the
frame's trimmed prism.

- **Wrong theories.** The frame's reach trim was too long (it is short of the
  solid by design); the plant's own shade reached the cell; the weighted and
  grouped unions differed. Per-sample diagnosis showed the frame covered the
  cell at sample 5 only, and the weighted path gave sample 4 a transmittance of
  0.496 while the counting path gave 0.0.
- **Evidence.** At sample 4 the union's QImage painted the cell (a painter's
  edge), but no caster's geometry contained its centre. The counting factor's
  fallback for "union cell no count covers" used `min(porous)` only when no
  opaque group existed; a tomato 4.6 m away supplied an opaque group, so the
  fallback was 0.0. The weighted seam rule had kept the frame region's 0.496,
  because the cell was an outer boundary cell of that region.
- **Cause.** An unrelated opaque caster anywhere on the plan changed the value
  of a painter-edge cell. The fallback asked "is there an opaque group?", not
  "does an opaque group cover this cell?".
- **Fix.** `_counting_sun_factor` takes the grouped union as its presence and, for
  a union cell no count covers, uses the darkest POROUS transmittance; an opaque
  group's zero is applied only where its own geometry contains the centre. The
  QImage counting twin was measured 860/60 000 cells one count darker on the
  500-light case, so the production worker uses the exact, bbox-restricted
  Qt-free rasterizer instead.
- **Lesson.** A raster that only supplies presence must never answer a
  transmittance question from the plan's global casters. When two paths disagree
  at one cell, instrument the cell's per-sample values before blaming the
  geometry; the 0.0 was a fallback, not a shade.

Pinned by `tests/integration/test_open_frame_shade.py` (the open-frame plant test
and the counting row of the two-region union test) and
`tests/unit/test_counting_shade_raster.py` (the exact rasterizer, the no-clipper
gate and the speed ratio).
