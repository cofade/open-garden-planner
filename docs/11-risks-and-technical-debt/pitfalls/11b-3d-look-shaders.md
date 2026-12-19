# Pitfalls: 3D look, shaders and build (continued)

One entry per lesson, each under its permanent `PF-<AREA>-<NN>` ID. Each entry gives its rule, the test that pins it, its sources and its status. Continues [11-3d-look-ground-build.md](11-3d-look-ground-build.md) from PF-L3D-40. Index: [§11.4](../README.md#114-known-development-pitfalls).

### PF-L3D-40

- **Rule:** Never reference `CustomMaterial` uniforms inside top-level GLSL helper functions: Qt Quick 3D splices declared material uniforms into the generated shader after user helper functions, so pass uniform values in as parameters from `MAIN()` / `IBL_PROBE()`.
- **Pinned by:** `tests/ui/test_quick3d_host.py`; `tests/integration/test_quick3d_selftest.py`
- **Source:** #941, #992; ADR-059 addendum
- **Status:** standing
- **Legacy:** none (new entry)

### PF-L3D-41

- **Rule:** Every `CustomMaterial` in `Garden.qml` (including `shaderWarmer` instances) must declare every `u[A-Z]...` uniform referenced by its bound vertex and fragment shaders and declare no dead uniform.
- **Pinned by:** `tests/unit/test_quick3d_qml.py::test_every_custom_material_declares_every_uniform_its_shaders_use`
- **Source:** #992; ADR-059 addendum
- **Status:** standing
- **Legacy:** none (new entry)

### PF-L3D-42

- **Rule:** Measure a shadow edge (or any luma-against-an-analytic-line probe) on BARE ground (`Board.frame(flat_ground=True)`), and before blaming the shadow map run the one-frame discriminators: High against Ultra (half the texel), fitted against locked, bare against textured ground. The meadow's grass texture made `shadow_edge_trace` read a straight 15.2° edge as 9.83 cm of wobble (Ultra 9.99, locked 10.93; bare 0.63).
- **Pinned by:** `tests/integration/test_view3d_looks_render.py::test_a_long_low_sun_shadow_has_no_stairs_no_lit_teeth_and_no_streaks`
- **Source:** #1012 (on grass the gate read 9.86 cm already at its own commit, #882, which also added #798's grass); `debug-verbose` case study 296
- **Status:** standing
- **Legacy:** none (new entry)

### PF-L3D-45

- **Rule:** A level-of-detail hold band remembers what the VIEW's camera chose, never the level applied: an agent's eyes or a tour's flight that made a plant finer must not stay held after they end. Keep the band one-sided (finer at the nominal threshold, coarser only beyond it), so no plant is ever coarser than `select_lod`.
- **Pinned by:** `tests/unit/test_forge_lod_hysteresis.py`
- **Source:** #808; ADR-064 addendum 4
- **Status:** standing
- **Legacy:** none (new entry)

### PF-L3D-46

- **Rule:** An unlit overlay colour in Qt Quick 3D is not its legend colour: Qt blends a translucent material in scene-linear light before the filmic tone curve, so dividing by the exposure is not enough. Measure an OPAQUE overlay first, then black at alpha 0.5, before blaming a material underneath; for a legend-true drape write the radiance whose picture is the legend colour, and never reach for `SCREEN_TEXTURE` (it builds the IBL cube, PF-E3D-17).
- **Pinned by:** `tests/integration/test_drape_legend_render.py`
- **Source:** #808; ADR-063 addendum (the hours-of-sun drape on decking)
- **Status:** standing
- **Legacy:** none (new entry)

### PF-L3D-50

- **Rule:** Frame a plan by the share of its GROUND the view keeps, never by fitting every corner of its bounding box with `frame_pose`'s margin: a diamond seen from a corner leaves half its box empty, and a tall thing at every corner pushes a small plan into the distance. Since #1223 the opening view additionally backs off to the smallest distance that puts the whole top plane at `height_cm` inside the frustum (no margin); keep the fit-everything rule only for a stored orbit.
- **Pinned by:** `tests/unit/test_scene3d_camera.py::TestOpeningView`; `tests/unit/test_scene3d_look.py::TestFogDepth`
- **Source:** #888, #1223; ADR-059 addenda (#888, #1223)
- **Status:** standing
- **Legacy:** none (new entry)

Symptom (#888): the default 3D view showed 60-70 % meadow; the plan's ground was 7.3-34.5 % of a 16:9 picture on the bundled examples (the 5 x 3 m balcony with its 2.6 m wall 9.0 %). Root cause: `frame_pose` fits all eight corners of the box from the ground to the tallest thing with an 8 % margin. Fix: `camera.opening_pose` comes as close as keeps 97 % of the plan's ground in view (the side corners cut, an eye over the plan above its tallest thing): 39.3-65.1 %. Since #1223 it also puts every ground sample at `height_cm` in the frustum: a 30.5 m date palm opens with its crown in frame; a plan with height backs off accordingly (family garden 42 % -> 19 %, balcony 39 % -> 11 %, a zero-height plan unchanged). Its fog still starts beyond the plan (0.0-0.7 % of the fog on the farthest corner); the board's dusk gate measures it as its default camera, the meadow phase keeps the wide view.

### PF-L3D-51

- **Rule:** When an effect's reach grows from a base with a weather's share but its bias grows from zero, hold the bias as a SHARE OF THE REACH, not as the same share of its own maximum: at a small share the reach keeps its base and the bias does not, and the ratio that ended the rim at the full share falls back under it.
- **Pinned by:** `tests/unit/test_scene3d_weather.py::test_under_cloud_the_occlusion_grows_with_the_light_share_and_clear_keeps_the_spikes`
- **Source:** #895; ADR-059 addendum (#895)
- **Status:** standing
- **Legacy:** none (new entry)

Symptom (#895): partly cloudy kept a 3.6-4.9-level light rim round every silhouette (board `--living`, `living_occlusion`: 4.36) while overcast and snow, which ride the same rule, had none. Root cause: the weather's ambient occlusion took its light share linearly — reach 14 -> 70 cm, bias 0 -> 21 cm — so at partly cloudy's 0.15 the reach was 22.4 cm and the bias 3.2 cm, 0.14 of it, where a rim-free pass needs about 0.3 (PF-L3D-26). Fix: under any cloud the bias is at least `weather.AO_BIAS_SHARE_OF_REACH` (0.28) of the reach — 6.3 cm; overcast and snow sit above it and do not change. Measured (High, 1280 x 720, family garden): rim 4.36 -> 1.14, far self-occlusion 7.29 -> 1.93, the open lawn's darkening 12.43 -> 5.78 levels; the cost is the box's lit-side contact, 0.039 -> 0.014 (clear 0.034), as the bias always costs (reference 14).

### PF-L3D-52

- **Rule:** Judge a sky blend at the horizon in every direction, the sun's included: a band that mixes a darker base in from below cuts the brighter sky's glow round a low disc and draws a dark line under every sunset, which gates that only look across and away from the sun never see. Narrow the band toward the sun, keep the base at 0° where the fog meets it, and read the frame — a gate that starts above the band's lowest row is passed by squeezing the whole step under it.
- **Pinned by:** `tests/integration/test_view3d_looks_render.py::test_toward_a_low_sun_the_haze_band_does_not_darken`; `tests/unit/test_scene3d_atmosphere_sky.py::test_the_haze_band_narrows_toward_a_low_sun_and_a_deck_has_patches`
- **Source:** #895; ADR-048 addendum #895
- **Status:** standing
- **Legacy:** none (new entry)

Symptom (#895): toward a sun under 6° the atmosphere sky peaked 3.5-4° up and fell 24-26 luma to 0.5°, while #716's inversion gate read 0.0 across and away. Root cause: the 6° haze band mixes the painted sky in by `smoothstep(0, 6°, elevation)` in every direction, and the painted horizon is darker than the atmosphere's aerosol glow round a low sun. Fix: toward a sun under 6° (faded by 15°, not under a closed deck) the band narrows to 1°; the fall to 0.5° is 7.5-11.8 luma and the glow hugs the horizon. The 0° row is still the painted horizon, 41-50 luma under the glow: a thin haze line the frames show and the report states.

### PF-L3D-53

- **Rule:** A twilight fill normalised by what the MEADOW reflects lifts every other surface by that surface's own reflectance of the fill's colour: recolour it and you move its light from the meadow to warm decks and terracotta (a warmer fill: wood 1.37x, terracotta 1.75x what the blue one gave). Re-run the dusk sweep on a view of the plan — not only of the meadow — after any change to the fill's colour, its model or the default framing; a fill that GROWS while the sun sinks rises in any view whose faces it lights more than the model.
- **Pinned by:** `tests/integration/test_view3d_looks_render.py::test_dusk_fades_and_sunset_is_no_cliff`; `tests/integration/test_view3d_looks_render.py::test_the_small_examples_fade_monotonically_through_twilight`; `tests/unit/test_scene3d_look.py::TestTheTwilightFill`
- **Source:** #895, #888; ADR-059 addenda (#888, #895); PF-L3D-29
- **Status:** standing
- **Legacy:** none (new entry)

Symptom (#895, #888): with the fill in the mean of the sky's top and horizon (the teal's fix) and the opening view (#888), the balcony's garden rose by day: +0.89-3.75 % a step on the opening view, +1.2 % on the golden-hour camera, where the sky-top fill and the old wide framing gave +0.12-0.57 % and none. Root cause: the day part of the fill grows from 5.65° to 0.5° (#802's rule, held to the spike's night by #806); a plan that is a deck in a wall's shade takes that ambient at its own reflectance while its own light hardly falls. The bench plan and the family garden stay monotone; the balcony by day is recorded (ADR-059 addendum #895) with the measured alternative (no day fill: monotone in every view, the sunset garden at half its light).

### PF-L3D-54

- **Rule:** Judge a night look at the render tier's own resolution. #806's eye-level sky curve 0.35 passed the 640 x 360 beauty board (June new moon eye ratio 0.93) but read 1.01 at 1280 x 720 (meadow 19.98 / sky 19.82), so the night curve is 0.45 and the gate runs 1280 x 720: all nine nights 0.37-0.95 at eye level (worst 0.95) and 0.24-0.65 in the survey camera.
- **Pinned by:** `tests/integration/test_view3d_night_render.py::test_at_eye_level_the_meadow_stays_under_the_sky_every_night`
- **Source:** #806; ADR-059 addendum (#806); debug-verbose case study 316
- **Status:** standing
- **Legacy:** none (new entry)

### PF-L3D-55

- **Rule:** A water or pond surface draws the plan's own picture in canvas-phase UVs (`fill_texture=True`, `uv_origin_of(record)`, the natural pond's olive weight in `VAR_COLOR.rgb`). `UV0` is in scope only in `MAIN()`: pass it into ripple helpers and write the tilted `NORMAL` there, declare `uTime` on `waterLook`, `waterDoor` and `shaderWarmer`, and keep `water_door.frag` the look plus the screen door (it is a copy; a shader compile error makes the Model vanish rather than raising). Judge the result by hue and clip, not by vividness: measured noon/golden hue moves at most 2.0° with 0 clipped and a capped +1.37 luma mean reflection (`uReflect` 0.25, Fresnel `0.12 + 0.38*(1-ndv)^4`); the first cut's `0.60` with `0.07 + 0.93*(1-ndv)^4` washed golden-hour ponds to 229.6° / sat 0.119 (+23.6°..+37.1° off the 202.3° fill) and was capped back to 211.0° / sat 0.430. Ripple weights 0.38 / 0.34 / 0.28 avoid a SOLID pond's stripes, and the speeds are whole cycles per the 3600 s wind wrap.
- **Pinned by:** `tests/integration/test_quick3d_render.py::test_a_ground_pond_shows_the_plans_water_picture`; `tests/unit/test_quick3d_qml.py::test_a_door_shader_is_its_look_shader_with_the_screen_door_added`; `tests/unit/test_quick3d_qml.py::test_every_custom_material_declares_every_uniform_its_shaders_use`; `tests/integration/test_built_materials_render.py::test_the_pond_s_morning_glint_does_not_clip`; `tests/unit/test_scene3d_materials_and_built_polish.py::TestBuiltSurfaceParameters`
- **Source:** #1273; ADR-059 addendum (#1273); debug-verbose case study 318
- **Status:** standing
- **Legacy:** none (new entry)

### PF-L3D-56

- **Rule:** A conifer needle contract must be judged from the rendered crown AND the raw mesh triangle proportions at every LOD, never from area coverage, triangle caps or the plan spray aspect alone: a 3-lobe "folded fan" with a 0.90 rad half-spread and 0.14 aspect still reads as a broad palm frond inside a pine, and a width-only far-LOD scale makes needles wider than long. Keep pine secondaries terminal single-lobe needles (0.55-0.99 along each bough, aspect 0.06) with flat one-triangle needles at LOD1/LOD2, a 2.4x LOD2 base length and a 2.0x LOD2 area target; verify post-fit geometry and owner-view close-ups, not only green gates.
- **Pinned by:** `tests/unit/test_plant_forge_l32.py::test_pine_secondaries_are_slim_terminal_single_needles`; `tests/unit/test_plant_forge_l32.py::test_conifer_narrow_and_wide_examples_hold_truth_and_palette`; `tests/unit/test_plant_forge_l32.py::test_pine_apex_stays_inside_a_radial_dome_at_every_lod`
- **Source:** #1242 owner manual retest (2026-12-19); ADR-064 addendum 11; debug-verbose case study 321
- **Status:** standing
- **Legacy:** the `a6427b5b8` / `04e463d66` contract set pine `secondary_aspect = 0.14`, bounds 0.45-0.98 and 3-lobe secondaries (LOD2 width-only scale 10-18); every gate, mesh cap and the round-5..7 3D reviews passed while the owner still saw palm fronds inside the crown.

Symptom (#1242 owner manual retest of `04e463d66`): Fichte, Juniper, #1231, #1238, #1243 and #1176 P1-10 were accepted, but Kiefer / Scots pine was rejected for broad palm-frond-like leaves inside the crown. The tree was structurally right (the umbrella, 24,984 / 5,984 / 784 triangles, area/surface >= 1.08, palette and apex gates green, 3D review APPROVE), and the rejected "inner palms" were the pine's own **secondary sprays**: 3-lobe wide folded fans (`secondary_aspect 0.14`, 0.90 rad half-spread, bounds 0.45-0.98 along each bough, raw aspect up to 0.165, 3,650 / 846 / 337 sprays along LOD0/1/2) and at LOD2 width-only scaling (`scale` 10-18) turned single-lobe needles into paddles wider than long (1.08-1.30). The root cause was the contract itself in `_CONIFER_STYLE`, `_CONIFER_SECONDARY_BOUNDS`, `_conifer_secondary_sprays` and ADR-064 addendum 10, copied faithfully into FR-3D-FORGE-13 and §8.29.11. Fix: pine secondaries are terminal single-lobe needles (bounds 0.55-0.99, aspect 0.06), folded two-triangle needles at LOD0 and flat one-triangle needles at LOD1/LOD2, LOD2 base length x2.4 with a 2.0x surface target (solve width over long slim needles), and an LOD0/1 outward/high tip cap (0.94 h beyond 0.62 R) after seed 77/303 LOD1 showed slim needles above 0.96 h at 0.74-0.85 R under the origin-only dome. Measured: owner pines LOD2 final width/length 0.220-0.235 mean / <= 0.276 max (no width>=length), coverage 1.116-1.171 surface; 24-case sweep min coverage 0.983, max aspect 0.336, scale <= 4.75; 60-case apex sweep max 0.63 R and zero vertices in the 0.97-0.98 h band; spruce+juniper geometry hashes byte-identical across 24 cases x 3 LODs. Process lesson: the "cross-check" checklist to the owner used unexplained renderer terms ("Near/Mid/Far-Orbit", "LOD-Wechsel") and was reported unintelligible; describe concrete clicks and views (scroll close into the crown, look for broad flat leaf blades, rotate around the tree, zoom out step by step) and keep the measured numbers in ADR-064 addendum 10 only.
