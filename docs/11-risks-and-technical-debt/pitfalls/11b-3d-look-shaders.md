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

