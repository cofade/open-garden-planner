# Case study: 3D deck boards and raked sand ran 90° to the 2D pattern (#1333)

- **Symptom:** A `TERRACE_PATIO` with `WOOD` at Pattern Angle 35° (scale 1.0,
  offset 0,0 cm) showed its 2D boards at 35° and its 3D deck boards on the
  perpendicular axis in the Gestalt/high view. Every angle was off by exactly 90°;
  scale and translation were otherwise right. Wooden decking and raked sand shared
  the mismatch.
- **Wrong theories:** The FillTransform UV sweep mapping (`rotationUV`) was
  mis-signed for a 90° case; the 3D record still carried the pre-#1320 identity
  transform; the snapshot's quantised angle had a translation/rotation composition
  error; the deck builder's clipping rotated rows back too far.
- **Key evidence:** The numeric relief test measured the top-face principal axis of
  `surfaces._deck` meshes and compared it with the 2D `FillTransform(angle).brush_transform()`
  `+v` axis: at 0° the boards ran along local x while the 2D brush's `+v` axis ran
  along local y, and every angle differed by 90° (`_row_frame_angle` did not exist
  yet). The 2D `WOOD`/`DECKING` plank textures and `SAND` rake lines run along
  texture v and repeat along u; the builders used `math.radians(angle_deg)` as the
  row frame and scanned rows across local x in the identity fast path. A probe
  rendering the same 35° terrace showed the boards perpendicular, confirming that
  the UV/material path was not the cause. 3D review round 1 of PR #1343 measured
  two defects in the first fix: the identity beam/sample scan bridged a 6 cm ×
  200 cm perimeter notch at 30 cm height and overhung a triangular sand footprint
  by 1.043 cm, while a 0.01 cm longitudinal offset (non-identity branch) jumped
  wooden-deck seams by 7.4 cm and sand ridges by 6.5 cm because the `+90°` row
  coordinate ran opposite the identity scan.
- **Root cause:** A convention mismatch, not a transform bug: "pattern angle"
  rotates the whole 2D texture frame, in which planks/ridges lie along texture v;
  the relief builders defined the row frame as the angle itself, which puts
  boards/ridges along the 90°-turned axis. The first correction (`+90°`) kept the
  right undirected plank axis but the wrong signed row coordinate, and kept a
  separate identity scan that sampled only board centre/edges instead of clipping
  the whole strip.
- **Fix:** `surfaces._row_frame_angle(angle_deg) = angle_deg - 90.0` feeds the
  rotation and offset phase in `_deck` and `_raked_sand`; `_turned_ring()` maps by
  `R(-(angle - 90°))`, and every row strip, identity included, is clipped whole
  through `_clipped_regions()`/`clip_relief_strip` against the footprint minus
  holes and (for sand) cut-outs. The identity `_transpose_ring()`/beam scan and
  its dead helpers were removed; identity and near-identity share the clipped
  path, so longitudinal offsets leave row phase unchanged and transverse offsets
  move it by their amount. UV mapping, snapshot params, ground bake and shaders
  were left untouched. The parametrised test
  `tests/unit/test_scene3d_l4_surfaces.py::test_relief_runs_along_the_2d_pattern_axis`
  measures the 3D top-face axis against the 2D brush transform's `+v` axis at 0°,
  35°, 45°, 90°, 135°, 180° and 270° for ground/raised `WOOD`/`DECKING` and raked
  `SAND`; dedicated regressions pin identity notch/hole/triangular-footprint/
  island containment and 0.01 cm phase continuity. The older fixtures that encoded
  the horizontal-row convention (comb outline, narrow zero-board footprint,
  offset axis) were transposed with the axis.
- **Lesson:** When a 3D appearance consumer reproduces a 2D texture feature by hand
  (boards, ridges, stripes), derive its frame from the 2D brush's actual axes
  (`brush_transform()`), not from the stored angle number, and make the signed
  row coordinate match the authored identity layout. A constant 90° offset
  between views is a frame-convention bug: pin the direction numerically at
  several angles including identity, and also pin identity-versus-near-identity
  phase because `+90°` and `-90°` have the same principal axis. Never special-case
  identity with a sampling scan: a narrow notch or oblique edge between sample
  lines escapes it, so clip every strip whole and test excluded regions and
  overhang. See
  [ADR-071 addendum (#1333)](../../../docs/09-architecture-decisions/ADR-071-per-object-fill-transform-as-additive-appearance-metadata.md),
  section 8.29.12, FR-EDIT-23, FR-3D-BUILT-09 and PF-L3D-60.
