# Case study: a ground pond and a raised pool showed different water (#1273)

After #627 a raised pool showed the plan's water picture in the 3D view, but in one
plan two identical ponds — one raised, one on the ground — showed completely
different textures (owner manual test of v1.55.8's water/lawn package, 2026-12-17). The ground pond was the flat-tint
branch: `surfaces._pond` passed plan UVs only to `_raised_pool`, `_water` used no
`uv_origin`, and `Garden.qml`'s water look carried a comment that a ground pond had
no picture.

- **Wrong theories.** That the raised pool's fill picture was a material default
  that the ground pond could inherit; that the difference was only the reflection
  or ripple look; that a flat ground pond's strength was just mipmap/distance.
  The difference was the albedo source itself: the ground pond had none of the plan
  picture and used the flat tint.
- **Evidence.** A top-down 300 x 220 cm record comparison after the change: raised
  water mean luma 63.6 (std 15.6), ground 66.1 (std 16.5), mean RGB (9.2, 71.0,
  149.8) vs (9.6, 73.9, 155.0) — the two now read the same picture and shader.
  Hue at noon/golden moved at most 2.0° on `family-garden` and `japanese-garden`;
  the capped Fresnel `0.12 + 0.38 * (1 - ndv)^4` reflection at `uReflect` 0.25 added
  +1.37 mean luma (delta std 0.81, p95 3.07, 0 clipped) with Δ0.14° hue; the wind clock
  from 0 to 2.5 changed every noon water pixel and 64 933 golden pixels (mean abs 3.53 /
  2.48 luma) while mean luma and hue held. 3D review round 1 found the first cut's
  `0.07 + 0.93 * (1 - ndv)^4` at `uReflect` 0.60 washed the `bench_small` pond at golden
  hour to 229.6° (sat 0.119, +23.6°..+37.1° off its 202.3° fill); after the cap it reads
  211.0° (+8.8°, sat 0.430, luma 68.7) and sunset 211.8° (+9.5°, sat 0.577, luma 56.8).
  The committed morning-glint gate passed with the final reflection (`uReflect` 0.25).
- **Cause and shader trap.** `UV0` is a MAIN-only varying in Qt Quick 3D materials;
  using it inside top-level helper functions fails compilation, and a fragment
  shader compile error makes the Model disappear with no Python exception. The
  water door (`water_door.frag`) is a generated copy (water.frag plus the screen
  door); a look change that misses it drifts (pinned by
  `test_a_door_shader_is_its_look_shader_with_the_screen_door_added`). `uTime` must
  be declared on `waterLook`, `waterDoor` and `shaderWarmer`, which the uniform
  contract pins.
- **Fix.** `surfaces._pond` gives ground water `fill_texture=True` and
  `uv_origin_of(record)` (natural ponds keep their olive weighting in
  `VAR_COLOR.rgb`); `water.frag`/`water_door.frag` add three plan-space wind ripples
  (weights 0.38/0.34/0.28; whole-cycle speeds per the 3600 s wind wrap) driven by
  `uTime = root.windTime`, ±5 % tone, and the capped Fresnel sky/cloud reflection
  over the plan's probe (`waterCloud` 0.55–1.45, `uReflect` 0.25).
- **Lesson.** A plan picture must be carried on both sides of a "raised vs ground"
  split; a shader compile error is silent (no Model), so check for the watered
  surface's pixels and keep both look and door in lockstep; judge a look by hue and
  clipping, not by how visible the reflection is — a Fresnel "F0" of 0.07 is still
  0.5 at grazing angles, so cap the reflection term and re-measure golden hour and
  sunset against the 2D fill hue (the first cut's 0.60 / 0.07+0.93 failed that).
- **Regression pins.** `tests/integration/test_quick3d_render.py::test_a_ground_pond_shows_the_plans_water_picture`,
  `tests/unit/test_scene3d_l4_surfaces.py`, `tests/unit/test_quick3d_qml.py`,
  `tests/integration/test_built_materials_render.py::test_the_pond_s_morning_glint_does_not_clip`,
  `tests/unit/test_scene3d_materials_and_built_polish.py::TestBuiltSurfaceParameters::test_water_reflection_and_ripples_stay_in_hue_and_wrap_seamlessly`.
