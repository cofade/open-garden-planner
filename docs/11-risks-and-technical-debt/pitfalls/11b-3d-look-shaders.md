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

- **Rule:** A conifer needle contract must be judged from the rendered crown AND the raw post-fit mesh triangle proportions at every LOD (width and length in cm at the owner's close-up zoom), never from area coverage, triangle caps, plan spray aspect or reviewer approval alone. Every pine spray - secondary, primary and leader - is one slim flat 1-triangle needle at every LOD with cylindrical needle normals; a folded 2-triangle "needle", a 3-lobe primary/leader ribbon or a width-only far-LOD scale still reads as a palm frond inside the crown. Pine solves a uniform length+width scale in a 16-pass fixed point with a radial reach cap and ring-tuft thin leader; its LOD2 long slivers are a stated 800-triangle/coverage trade-off at production distance, not a close-up look. Verify post-fit geometry and render/inspect owner-view close-ups yourself, not only green gates. Contract values and measured ranges: ADR-064 addenda 11-12.
- **Pinned by:** `tests/unit/test_plant_forge_l32.py::test_pine_secondaries_are_slim_terminal_single_needles`; `tests/unit/test_plant_forge_l32.py::test_conifer_narrow_and_wide_examples_hold_truth_and_palette`; `tests/unit/test_plant_forge_l32.py::test_pine_apex_is_a_dense_conical_tuft_above_a_shortened_trunk`; `tests/unit/test_plant_forge_l32.py::test_conifer_kind_axes_pine_bands_and_juniper_upright_sprays`
- **Source:** #1242 owner manual retests (2026-12-19, 2026-12-20); ADR-064 addenda 11-12; debug-verbose case studies 321 and 322; superseded in part by PF-L3D-57 (addendum 13)
- **Status:** standing
- **Legacy:** the `a6427b5b8` / `04e463d66` contract set pine `secondary_aspect = 0.14`, bounds 0.45-0.98 and 3-lobe secondaries (LOD2 width-only scale 10-18); every gate, mesh cap and the round-5..7 3D reviews passed while the owner still saw palm fronds inside the crown. The addendum-11 fix (`5b5606c84`, code `01fed8a90`) still had folded 2-triangle LOD0 needles, 3-lobe LOD0 primaries (up to 6.4 cm x 2 m) and leader (2.88 cm x 57.6 cm) and flat LOD1/LOD2 triangles up to 8/54 cm wide; 34 fresh renders, 72/72 spruce+juniper hashes, the round-8 3D review APPROVE and senior review round 5 all passed while the owner's 4.2 px/cm LOD0 close-up still showed palm fronds.

Symptom (#1242 owner manual retest of `04e463d66`): Fichte, Juniper, #1231, #1238, #1243 and #1176 P1-10 were accepted, but Kiefer / Scots pine was rejected for broad palm-frond-like leaves inside the crown. The tree was structurally right (the umbrella, 24,984 / 5,984 / 784 triangles, area/surface >= 1.08, palette and apex gates green, 3D review APPROVE), and the rejected "inner palms" were the pine's own **secondary sprays**: 3-lobe wide folded fans (`secondary_aspect 0.14`, 0.90 rad half-spread, bounds 0.45-0.98 along each bough, raw aspect up to 0.165, 3,650 / 846 / 337 sprays along LOD0/1/2) and at LOD2 width-only scaling (`scale` 10-18) turned single-lobe needles into paddles wider than long (1.08-1.30). The root cause was the contract itself in `_CONIFER_STYLE`, `_CONIFER_SECONDARY_BOUNDS`, `_conifer_secondary_sprays` and ADR-064 addendum 10, copied faithfully into FR-3D-FORGE-13 and §8.29.11. Fix: pine secondaries are terminal single-lobe needles (bounds 0.55-0.99, aspect 0.06), folded two-triangle needles at LOD0 and flat one-triangle needles at LOD1/LOD2, LOD2 base length x2.4 with a 2.0x surface target (solve width over long slim needles), and an LOD0/1 outward/high tip cap (0.94 h beyond 0.62 R) after seed 77/303 LOD1 showed slim needles above 0.96 h at 0.74-0.85 R under the origin-only dome. Spruce+juniper geometry hashes are byte-identical across the 8 owner/bundled cases x 3 LODs (24 hashes; 72/72 in the independent 24-case review sweep). Measured before/after aspects, coverage, apex radii and hash ranges live in ADR-064 addendum 10/11 and the package evidence only. Process lesson: the "cross-check" checklist to the owner used unexplained renderer terms ("Near/Mid/Far-Orbit", "LOD-Wechsel") and was reported unintelligible; describe concrete clicks and views (scroll close into the crown, look for broad flat leaf blades, rotate around the tree, zoom out step by step).

Second rejection (#1242 owner manual retest, 2026-12-20): the owner retested the rebuilt exe from `5b5606c84` (code `01fed8a90`) and rejected Kiefer / Scots pine again for broad palm-frond-like blades. The screenshot (`Screenshot 2026-12-20 010858.png`, 1017 x 765) decodes at ~4.2 px/cm as **LOD0**, where the addendum-11 build still drew folded 2-triangle secondary lobes (up to 4.5 cm x 63 cm), 3-lobe folded primary boughs (up to 6.4 cm x 2.0 m) and a 3-lobe leader ribbon (2.88 cm x 57.6 cm); LOD1/LOD2 flat triangles reached 8 cm / 54 cm wide. Fix (ADR-064 addendum 12): every pine spray at every LOD is one slim flat 1-triangle needle with cylindrical normals (base normals lean +-1.15 toward their side, tip normal `lift + 0.12 * axis`); primaries keep the inner 50 % bare orange-brown wood and one 0.012-aspect terminal shoot; the leader is a 0.5-0.8 cm flat shoot to the exact height plus a ring of 8/5/3 short needles; every pine LOD solves a uniform length+width scale (16-pass pine-only fixed point) toward 1.22/1.60/1.25 x surface, with LOD2 allocation weighted by sqrt(ceiling headroom), radial reach capped at 1.20 R and all tips under a smooth radial ceiling (0.965/0.965/0.955 h). Measured across 6 cases x 3 LODs: 24,984/5,984/784 triangles; LOD0 width <= 1.48 cm, LOD1 <= 2.92 cm, LOD2 <= 6.93 cm (aspect <= 0.029); area/surface 0.945-1.075; 0 vertices in the 0.97-0.98 h shelf; apex radius <= 0.594 R; spruce and juniper hashes 15/15 each identical to `04e463d66`. Honest limit: with the 800-triangle cap and the >= 0.8 coverage floor, LOD2 needles are long coarse slivers at forced close-up; production LOD2 starts past `max(4500, 18 * height)` cm (~86 m for a 4.8 m pine). Lesson: fix the whole needle contract (all roles, all LODs) and inspect our own rendered close-ups at the owner's zoom before asking for a retest; a "folded needle" is still a blade.

### PF-L3D-57

- **Rule:** A pine crown's **top termination** must be judged from the rendered apex and the measured upper bands/trunk wood too, never from the side silhouette, coverage or needle-width gates alone. The owner's fourth retest rejected the addendum-12 build because the top ended as a bare brown trunk pole (wood to 0.94 h) ringed by flat/drooping tier spokes: boughs kept 70 % reach almost to the top, an upper envelope plus near-flat `min(0.965, 0.975 - 0.055 (r/R)^2)` ceiling built a shelf, and the leader was a thin shoot with only an 8/5/3 needle ring (9/6/4 triangles). Keep the lower/middle umbrella, then close it into a conical tufted apex: trunk wood stops at 0.84 h, bough tiers end at 0.82 h, `_pine_envelope` shrinks to 0.10 R, bough tips follow a rising contour, needles obey the rounded-conical ceiling `0.992 - 0.200 (r/R)^0.92`, and whorls of short ascending needle-tufted shoots (1,312 / 265 / 53 leader triangles at LOD0/1/2) hide the leader. For area-carrying far-LOD slivers, catch **emergent** flat boards at production distance (not just per-triangle width): solve the cone on the needle tip (`_pine_cone_tip_limit`) and break coherent inward bundles with noise 0.50 and an active inward radial floor (0.35 R). Pre-fit trim any pine needle vertex beyond 1.035 R uniformly in length and width around its root, never by clamping only the tip, or the 1.04 R global clamp turns slim needles into fat shards. Render/inspect front-top, above, inside and production-distance views at every LOD yourself. Contract values and measured old/new ranges: ADR-064 addendum 13.
- **Pinned by:** `tests/unit/test_plant_forge_l32.py::test_pine_apex_is_a_dense_conical_tuft_above_a_shortened_trunk`; `tests/unit/test_plant_forge_l32.py::test_pine_secondaries_are_slim_terminal_single_needles`; `tests/unit/test_plant_forge_l32.py::test_conifer_narrow_and_wide_examples_hold_truth_and_palette`
- **Source:** #1242 owner manual retest 4 (2026-12-20, "Besser, aber was die Spitze angeht..."); ADR-064 addendum 13; debug-verbose case study 323
- **Status:** standing
- **Legacy:** addendum-12 (`61c27b0fc` / `f9cb85154`) passed all needle gates, area floors, 3D review round 9 and senior review while the owner rejected the apex as a brown pole with flat spokes: trunk to 0.94 h, 0.90-0.95 h band reaching 0.88-1.04 R, above 0.95 h reaching 0.57-1.00 R (0.93-1.00 R at LOD2), but 0 vertices in the 0.97-0.98 h shelf and every `test_pine_apex_stays_inside_a_radial_dome_at_every_lod` check green. The addendum-12 LOD2 also read as broad flat boards in production/close shots from parallel inward sliver bundles despite each triangle being <= 4.8 cm wide.

### PF-L3D-58

- **Rule:** Grow a plant's primary scaffold in one fixed normalized frame and stretch only finished x/y to measured size; make size-dependent steps, band floors, attractor slices and thresholds proportional, so independent 2 % height/radius cache buckets keep one topology, node count, parent/order arrays and normalized positions. Evaluate fork/bend thresholds in that canonical frame (`layout_radius / radius_cm`, neutral included), while budgets use `max(measured radius, canonical radius)` (neutral stays measured): wide crowns may re-plan optional rings/growth, never the primary scaffold. Stage young-tree descendant budgets so boundaries add growth, not re-rolls. Pin full `forge_plant` wood.
- **Pinned by:** `tests/unit/test_plant_forge_crown_form.py::test_independent_size_buckets_keep_the_same_scaffold`; `tests/unit/test_plant_forge_crown_form.py::test_forge_plant_wood_holds_across_independent_size_buckets`; `tests/unit/test_plant_forge_crown_form.py::test_family_garden_apple_bucket_pairs_keep_one_wood_scaffold`; `tests/unit/test_plant_forge_crown_form.py::test_multistem_override_resolves_to_the_neutral_layout_frame`; `tests/unit/test_plant_forge_budget.py::test_apple_crop_wood_ceiling_keeps_attainable_blossom_cover`
- **Source:** #1310; ADR-064 addendum 15; debug-verbose case study 328
- **Status:** standing
- **Legacy:** none (new entry)

`_build_primary_plan` rounded limb segments from `length_cm / step_cm`, so an independent 2 % height/radius cache bucket crossed a rounding threshold and re-rolled the crown (family-garden apple 4569 vs 4541 wood vertices). Growth now runs in one canonical aspect frame, stretches only finished x/y, uses proportional steps/band floors, clamps growth z, and stages young-tree descendants with a full-height attractor prefix; LOD0 wood thresholds use the same canonical `layout_radius / radius_cm` (via `effective_layout_aspect` for multi-stem overrides), while crop/ring budgets keep the conservative wider radius and may re-plan only optional rings/fine growth. Constants, measured bounds and the rejected canonical-only budget (550x260: ceiling 6858 -> 7838, 7256 wood triangles, blossoms 993 -> 953) are recorded in ADR-064 addendum 15; `forge_plant` wood counts are pinned for budget-stable habit and neutral trees.

### PF-L3D-59

- **Rule:** A bloom month is not a flower and a harvest window is not the day a crop vanishes: show blossom only with a modelled flower organ; hold a fruiting annual's ripe fruit only through its own cycle's first fall frost (else exact consecutive `fruit_months` run), never into the next cycle; keep non-fruiting annuals on their pull window; leave harvest tasks unchanged; scope crop-only size/phase/colour to the crop species.
- **Pinned by:** `tests/unit/test_phenology.py::test_a_fruiting_annuals_ripe_crop_holds_until_the_first_fall_frost`; `tests/unit/test_phenology.py::test_southern_fruit_holds_to_the_next_calendar_years_fall_frost`; `tests/unit/test_phenology.py::test_no_fall_frost_hold_stays_in_its_own_fruit_month_run`; `tests/unit/test_phenology.py::test_short_frost_seasons_do_not_hold_last_years_crop_through_summer`; `tests/unit/test_phenology.py::test_fruit_scale_floor_is_scoped_to_tomato_and_pepper`; `tests/unit/test_phenology.py::test_tomato_and_pepper_far_fruit_patches_use_the_crop_phase_span`; `tests/integration/test_seasonal_sprites.py::test_family_garden_tomato_and_pepper_follow_bloom_and_frost_calendar`
- **Source:** #1311; ADR-064 addendum 15; ADR-040 addendum; debug-verbose case study 329
- **Status:** standing
- **Legacy:** none (new entry)

Tomato and pepper had bloom months but no `flowers` recipe entry, so 2D showed no blossom and 3D emitted no `flowers` part; their tiny generic spheroid fruit spread phases over the whole ramp and `_harvest_ripeness` dropped to 0 at the window end weeks before Berlin's first fall frost. The recipes now carry modelled 5-petal blossoms and `FRUITS["pepper"]`; `_FLOWER_OVERRIDES` keeps crop-sized low-shaded heads; `build_fruit_accents` scopes size/oblate-elongated shape and the phase span to tomato/pepper in near and LOD2 far fruit (berries, vines and tree fruit keep legacy size and the full #973 ramp); `_harvest_ripeness` holds a fruiting annual through its ended cycle's own first fall frost or exact fruit-month run, including southern, short-season and spring-only calendars, while leaving the harvest task calendar untouched. Measurements and constants are in ADR-064 addendum 15 and FR-3D-FORGE-05.

### PF-L3D-60

- **Rule:** A 2D `WOOD`/`DECKING` plank texture and a raked `SAND` court run their boards/ridges along texture **v** (local `+y` at identity) and repeat them along **u**, so the 3D relief row frame is the pattern frame turned -90° (`_row_frame_angle(angle) = angle - 90°`), never `angle` itself; every row strip, identity included, is clipped whole against the footprint minus holes and cut-outs, longitudinal offsets leave row phase unchanged while transverse offsets move it by their amount, and the measured 3D direction is tied to `FillTransform.brush_transform()`'s `+v` axis at 0°, 35°, 45°, 90°, 135°, 180° and 270°.
- **Pinned by:** `tests/unit/test_scene3d_l4_surfaces.py::test_relief_runs_along_the_2d_pattern_axis`; `tests/unit/test_scene3d_l4_surfaces.py::test_identity_relief_keeps_a_narrow_perimeter_notch_clear`; `tests/unit/test_scene3d_l4_surfaces.py::test_identity_relief_keeps_a_narrow_hole_clear`; `tests/unit/test_scene3d_l4_surfaces.py::test_identity_sand_ridges_stay_inside_a_triangular_footprint`; `tests/unit/test_scene3d_l4_surfaces.py::test_identity_sand_ridges_avoid_a_triangular_island_cutout`; `tests/unit/test_scene3d_l4_surfaces.py::test_deck_identity_phase_survives_small_offsets`; `tests/unit/test_scene3d_l4_surfaces.py::test_sand_identity_phase_survives_small_offsets`
- **Source:** #1333; PR #1343 3D review round 1 (`3D-001`, `3D-002`); ADR-071 addendum; §8.29.12; debug-verbose case study 345
- **Status:** standing; narrative in [debug-verbose: Case study: 3D deck boards and raked sand ran 90° to the 2D pattern](../../../.claude/skills/debug-verbose/references/345-case-study-3d-relief-90-degree-pattern-axis-1333.md)
- **Legacy:** none (new entry)

Symptom: a `TERRACE_PATIO` with `WOOD` at Pattern Angle 35° drew its 2D boards at 35° and its 3D deck boards on the perpendicular axis; every angle was off by exactly 90°, while scale and translation matched. Root cause: `surfaces._deck` and `_raked_sand` used `math.radians(angle_deg)` as the row-frame rotation and laid rows across local `x` in the identity fast path, but the 2D textures run planks/ridges along texture v (local `y` at identity) and repeat them along u. The `R(-angle)` ring turn from #1326 therefore turned the rows into the right frame only for the wrong axis. Fix: `_row_frame_angle(angle_deg) = angle_deg - 90.0` feeds `cos_a`/`sin_a` and the offset phase in both builders (`_turned_ring()` maps by `R(-(angle - 90°))`), and every row strip, identity included, is clipped whole through `_clipped_regions()`/`clip_relief_strip` against the footprint minus holes and cut-outs. 3D review of PR #1343 measured why the first `+90°` fix with an identity beam scan was wrong: it covered a 6 cm × 200 cm perimeter notch at 30 cm, overhung a triangular sand footprint by 1.043 cm, and reversed row phase so a 0.01 cm longitudinal offset shifted deck seams by 7.4 cm and sand ridges by 6.5 cm; the `-90°` frame aligns row traversal with identity, so longitudinal offsets leave rows fixed and transverse offsets move them by their amount. UV mapping, snapshot params, ground bake and shaders are untouched. Tests that encoded the old horizontal-row convention (comb outline, narrow zero-board footprint, offset axis) were transposed to the new row axis. The parametrised direction test measures the top-face principal axis of the relief meshes against the 2D brush transform's `+v` axis; dedicated regressions pin identity notch/hole/triangular-footprint/island containment and 0.01 cm phase continuity. See [ADR-071 addendum (#1333)](../../09-architecture-decisions/ADR-071-per-object-fill-transform-as-additive-appearance-metadata.md), §8.29.12, FR-EDIT-23 and FR-3D-BUILT-09.
