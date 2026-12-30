# Case study: pattern transforms stopped at the 3D border, and a raised bed's soil was baked brown (#1320, #1322)

- **Symptom:** Turning, scaling or shifting a fill pattern in 2D (for example a
  wooden terrace) changed only the 2D picture; the 3D view kept the authored
  board direction and phase. Separately, a raised bed showed a uniform brown
  surface in 3D and its fill texture/colour edits in the Properties panel had
  no effect, while a garden bed showed its soil texture correctly.
- **Wrong theories:** The 3D engine ignored texture maps; the lock file or
  render cache was stale; the raised-bed builder needed a new soil texture
  asset; the fix was to rotate the item's 3D geometry.
- **Key evidence:** `ground_bake._brush` called `create_pattern_brush` without
  the item's transform; `Material` carried no transform fields; the custom fill
  shaders (`water.frag`, `water_door.frag`, `built_snow.frag`) sampled raw
  `UV0`; `builders/beds.py` chose `RAISED_BED_FILL_FRAMES` from
  `params["surface_pattern"]` (written from the item's `fill_pattern`) and built
  a baked palette-brown soil; a circle's record has no turn (`transform.rotation_deg
  == 0`) because its footprint is a disc — the turn lives in `Paint.rotation_deg`.
  A migrated `CORTEN` bed reloaded with the new property showed that a new
  wooden-frame bed deliberately using `CORTEN` as its soil pattern would be
  mis-migrated without a saved marker.
- **Root cause:** ADR-071 deliberately kept 3D sampling on the untransformed
  tile and called the transform a 2D-only value, so two coordinate/sampling
  contracts drifted apart. For raised beds, the fill pattern was overloaded as
  the frame selector (#957) before the item's own fill was wired into 3D soil;
  the 2D sprite hid the fill, so nothing exposed the contradiction until 3D.
- **Fix:** `core/scene3d/fill_transform.py` holds the Qt-free `FillTransform`
  with one sampling formula (`t = R(-angle) * (p - offset) / (scale * 256)`),
  `texture_mapping()` for Qt's `Texture` UV mapping and `glsl_uniform()` for the
  custom shaders. The snapshot writes `Material.fill_transform` (raw, for the
  ground bake) and `Material.mesh_fill_transform` (folded with a circle's turn
  about `paint_origin`); both are material data, so transform edits rebuild no
  mesh. The Quick3D host wraps the shared picture in a fresh mapped `Texture`
  per Model only when non-identity, and writes `uFillTransform` for custom
  shaders. A raised bed's own fill is its 3D `fill_texture` soil (default
  `SOIL`), its frame comes from the new nullable `raised_bed_frame_material`
  property (`core/raised_bed_frame.py`), the loader migrates legacy
  architectural patterns to frame + `SOIL`, and an unset-frame bed with an
  architectural-named soil saves an explicit `null` marker.
- **Lesson:** A display attribute that stops at a renderer boundary is a
  promise half kept; move the value into a renderer-neutral module and pin the
  2D-versus-3D sampling with numeric image comparison, not a flag test. When a
  new property replaces a meaning previously encoded in another field, write
  the compatibility marker at save time and prove both legacy and deliberate
  new spellings round-trip.
- **3D review round 1 (PR #1326):** The primary texture/shader tests passed while
  three sibling paths ignored the work: `_deck`/`_raked_sand` built fixed-orientation
  relief; `ground_bake._paint_polyline` omitted `fill_transform` on its styled
  `PathStylePaint`; and raised-bed `soil` parts omitted `surface="soil"` while
  architectural walls tinted with the soil's `fill_color`. The result was static
  wooden decks/sand, unchanged gravel/dirt paths, a grazing-sun glare on dark soil,
  brown `STONE`/`CONCRETE` walls and rust-orange `modern-garden` beds. Fix: pass a
  quantized build-only `surface_fill_transform` for deck/sand only and rotate/scale/
  shift their relief rows (identity unchanged); forward `material.fill_transform` to
  the styled path painter; set `surface="soil"` (specular 0.0) on every soil cap;
  give each architectural frame a baked palette colour (untinted walls) and reset
  legacy frame-coloured fills to default soil `#8b5a2b` (soil tones kept). Pin each
  sibling path with its own deterministic regression test.
- **3D review round 2 (PR #1326, 3D-007/3D-008):** The transform check passed its
  orientation test but the rotated/scaled `_deck` scan emitted unclipped rectangular
  boards over a hollow skirt: offset_y 10 dropped a partial board and opened a 10.5 cm
  full-length hole to the grass, and angled raised decks showed perimeter sawtooth
  holes (up to 16,139 cm² uncovered). `_raked_sand` intersected only the ridge
  centreline and anchored rows at `min(ys)`, so transformed ridges protruded
  0.70–1.34 cm outside the court. Fix: clip each whole row strip against outer minus
  holes/cut-outs with `pyclipper` on a fine grid, snap boundary vertices to the true
  edges, scan partial deck bands from before the footprint, add a solid dark sub-deck
  cap under raised decks (0.05 cm below the boards to avoid z-fighting with kerb tops),
  and constrain raked rows to `min(y)+width/2 .. max(y)-width/2`. Pin vertex overhang,
  raised-floor coverage and row gaps in `test_scene3d_l4_surfaces.py`.
- **3D review round 8 (PR #1326, 3D-009/3D-010):** At scale 20 a 16 cm gap pushed every
  transformed deck row outside a 380×15 cm raised terrace, leaving zero boards, a 37 cm
  cap/skirt and a 7.5% short solid (40 cm declared); and raised `SAND` still emitted the
  relief transform even though its builder takes the plain platform branch, causing
  unnecessary geometry rebuilds. Fix: `_deck` returns `None` when `solid and not meshes`
  so `_surface` falls back to the full-height textured platform, and the snapshot emits
  `surface_fill_transform` for `DECK_PATTERNS` or ground-level `SAND` (`height is None`)
  only. Pin the narrow-footprint zero-board height plus controls in
  `test_scene3d_l4_surfaces.py` and raised `SAND` material-only cases in
  `test_scene3d_snapshot.py`.
