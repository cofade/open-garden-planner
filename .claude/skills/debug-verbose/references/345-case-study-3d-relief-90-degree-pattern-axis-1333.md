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
  the UV/material path was not the cause.
- **Root cause:** A convention mismatch, not a transform bug: "pattern angle"
  rotates the whole 2D texture frame, in which planks/ridges lie along texture v;
  the relief builders defined the row frame as the angle itself, which puts
  boards/ridges along the 90°-turned axis.
- **Fix:** `surfaces._row_frame_angle(angle_deg) = angle_deg + 90.0` feeds the
  rotation and offset phase in `_deck` and `_raked_sand`; `_turned_ring()` maps by
  `R(-(angle + 90°))`, and the identity fast path scans the same vertical rows via
  `_transpose_ring()` with a transposed beam axis (so identity geometry is
  unchanged). UV mapping, snapshot params, ground bake and shaders were left
  untouched. The new parametrised test
  `tests/unit/test_scene3d_l4_surfaces.py::test_relief_runs_along_the_2d_pattern_axis`
  measures the 3D top-face axis against the 2D brush transform's `+v` axis at 0°,
  35°, 45°, 90°, 135°, 180° and 270° for ground/raised `WOOD`/`DECKING` and raked
  `SAND`; the older fixtures that encoded the horizontal-row convention (comb
  outline, narrow zero-board footprint, offset axis) were transposed with the axis.
- **Lesson:** When a 3D appearance consumer reproduces a 2D texture feature by hand
  (boards, ridges, stripes), derive its frame from the 2D brush's actual axes
  (`brush_transform()`), not from the stored angle number. A constant 90° offset
  between views is a frame-convention bug: pin the direction numerically at
  several angles including identity, and expect the identity fast path to need a
  transpose when the convention changes. See
  [ADR-071 addendum (#1333)](../../../docs/09-architecture-decisions/ADR-071-per-object-fill-transform-as-additive-appearance-metadata.md),
  section 8.29.12, FR-EDIT-23, FR-3D-BUILT-09 and PF-L3D-60.
