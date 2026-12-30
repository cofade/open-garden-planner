# Pitfalls: 3D engine and scene

One entry per lesson, each under its permanent `PF-<AREA>-<NN>` ID. Each entry gives its rule, the test that pins it, its sources and its status. Index: [§11.4](../README.md#114-known-development-pitfalls).

### PF-E3D-01

- **Rule:** Retired: each open of the 3D view built a fresh `Qt3DWindow`, because a hidden and re-shown one rendered blank, and the code no longer follows this since the Qt 3D window is gone.
- **Pinned by:** none — retired with its subject: the body names no test, and the Qt 3D window it describes no longer exists in the code.
- **Source:** none recorded
- **Status:** retired; narrative in [archive/13-retired.md](../archive/13-retired.md#archive-l320-a-reused-hiddenre-shown-qt3dwindow-renders-a-blankwhite-surface-pyqt6--rhi)
- **Legacy:** b1faaa9 README L320

### PF-E3D-02

- **Rule:** Retired: the Qt 3D walk read keys through an event filter on the embedded `Qt3DWindow`, whose key events never reach the `QMainWindow`, and the code no longer follows this since that window is gone.
- **Pinned by:** none — retired with its subject: the body names no test, and the embedded Qt 3D window it describes no longer exists in the code.
- **Source:** none recorded
- **Status:** retired; narrative in [archive/13-retired.md](../archive/13-retired.md#archive-l321-key-events-on-a-createwindowcontainer-embedded-qt3dwindow-dont-bubble-to-the-ancestor-qmainwindow-pyqt6)
- **Legacy:** b1faaa9 README L321

### PF-E3D-03

- **Rule:** Retired: the Qt 3D walk used `QFirstPersonCameraController` for mouse-look only and moved the walker itself, because the controller free-flies, and the code no longer follows this since Qt 3D is gone.
- **Pinned by:** none — retired with its subject: the body names no test, and the Qt 3D walk camera it describes no longer exists in the code.
- **Source:** none recorded
- **Status:** retired; narrative in [archive/13-retired.md](../archive/13-retired.md#archive-l322-qfirstpersoncameracontroller-free-flies-moves-along-the-pitched-view-vector-no-pitch-limit-arrows-only--wrong-for-a-ground-walk)
- **Legacy:** b1faaa9 README L322

### PF-E3D-04

- **Rule:** Tooling that must run headless writes its own timestamped log, per-phase metrics and a `faulthandler` watchdog, because without timestamps a slow run and a hung run look the same.
- **Pinned by:** none — the body names no test for this rule; the gate-command test and the bench-plan fixture test it names belong to other items of the narrative.
- **Source:** #291, #413
- **Status:** standing; narrative in [archive/01-l0-spike.md](../archive/01-l0-spike.md#1145-the-qt-quick-3d-spike-engine-traps-and-a-hang-that-was-a-stopwatch-problem-adr-048-phase-17-l0)
- **Legacy:** b1faaa9 README L890 (legacy 11.4.5)

### PF-E3D-05

- **Rule:** Every scene-record length is snapped to 1e-7 cm and every signature match is confirmed by comparing the values, so float dust cannot invent an edit and a hash collision cannot hide one.
- **Pinned by:** `tests/unit/test_scene3d_contract.py::test_a_signature_is_only_an_accelerator`; `tests/unit/test_scene3d_contract.py::test_every_geometry_value_is_compared_not_only_hashed`; `tests/unit/test_scene3d_contract.py::test_a_transform_and_a_material_are_compared_too`; `tests/integration/test_scene3d_snapshot.py::test_a_thousand_moves_never_leak_float_dust_into_the_geometry`
- **Source:** #385
- **Status:** standing; narrative in [archive/03-l1-1-scene-contract.md](../archive/03-l1-1-scene-contract.md#11414-four-things-measured-while-building-the-3d-scene-contract-phase-17-l11-385)
- **Legacy:** b1faaa9 README L1633 (legacy 11.4.14)

### PF-E3D-06

- **Rule:** Whether a Qt Quick frame can be had is read from the frame itself, its size within half a device pixel of the window's, not inferred from Qt's window predicates, and no Python Qt message handler runs beside a shown window.
- **Pinned by:** `tests/unit/test_quick3d_lifecycle_states.py`; `tests/ui/test_quick3d_host.py::TestStateMachine`; `tests/ui/test_quick3d_host.py::TestWaitReady`; `tests/integration/test_quick3d_lifecycle.py::test_after_wait_ready_the_frame_has_the_windows_new_size`; `tests/integration/test_quick3d_lifecycle.py::test_a_seeded_random_order_never_yields_a_wrong_frame`; `tests/integration/test_quick3d_lifecycle.py::test_a_view_that_nothing_draws_is_refused_promptly_and_answers_when_painting_resumes`; `tests/integration/test_quick3d_lifecycle.py::test_the_same_walk_where_a_small_screen_leaves_the_pane_beyond_the_edge`; `tests/integration/test_quick3d_lifecycle.py::test_a_pane_beyond_the_screens_edge_gets_a_frame_or_a_prompt_refusal_and_answers_when_it_is_back`; `tests/integration/test_quick3d_lifecycle.py::test_at_125_percent_a_pane_one_pixel_wider_does_not_get_its_old_frame`; `tests/integration/test_quick3d_lifecycle.py::test_the_judge_knows_a_wrong_frame_when_it_sees_one`; `tests/integration/test_quick3d_lifecycle.py::test_a_python_message_handler_beside_a_shown_window_deadlocks`
- **Source:** #291, #385
- **Status:** standing; narrative in [archive/04-l1-2-engine-package.md](../archive/04-l1-2-engine-package.md#11415-what-the-engine-taught-while-the-production-package-was-built-phase-17-l12-385)
- **Legacy:** b1faaa9 README L1896 (legacy 11.4.15)

### PF-E3D-07

- **Rule:** A memory soak takes no frame inside its measured loop, only one before and one after, and a test waits for the condition the product itself waits for, never for a guessed duration.
- **Pinned by:** none — the body names no test for this rule; the tests it names pin other items, such as the invisible-character scan, or mark where a symptom appeared.
- **Source:** #385, #428
- **Status:** standing; narrative in [archive/05-l1-3-workspace.md](../archive/05-l1-3-workspace.md#11416-what-the-3d-workspace-taught-phase-17-l13-385)
- **Legacy:** b1faaa9 README L2313 (legacy 11.4.16)
- **Note:** §8.10.9 corrects the original entry's bullets 2–4, which describe earlier versions of the rule; read the correction there before relying on them.

### PF-E3D-08

- **Rule:** Anything that comes and goes in the 3D pane is a resize of the view, so its room is reserved, and a walk-mode key filter owns a key only if it claims it at `ShortcutOverride`.
- **Pinned by:** none — the body names no test for this rule; its one named test, `test_every_mutant_still_matches_its_file_exactly_once`, guards the mutation scripts' patterns and is defined in three files.
- **Source:** #385, #428
- **Status:** standing; narrative in [archive/10-l1-8-selection-walk.md](../archive/10-l1-8-selection-walk.md#11419-what-selection-the-info-card-and-walk-mode-taught-phase-17-l18-385)
- **Legacy:** b1faaa9 README L3042 (legacy 11.4.19)

### PF-E3D-09

- **Rule:** Measure the unchanged code before crediting a change with a difference, and after merging into a removal scan the whole merged tree for every removed name, not only the files that conflicted.
- **Pinned by:** none — the body names no test by name or path for this rule and refers to section 8.10.13 for its tests.
- **Source:** #385, #496, #534
- **Status:** standing; narrative in [archive/11-l1-9-l1-10-default-removal.md](../archive/11-l1-9-l1-10-default-removal.md#11420-what-the-default-flip-and-the-removal-of-qt-3d-taught-phase-17-l19--l110-385)
- **Legacy:** b1faaa9 README L3157 (legacy 11.4.20)


### PF-E3D-10

- **Rule:** Derived lifetime visibility must preserve the existing throttled 3D clock path while real plan edits still announce revisions.
- **Pinned by:** `tests/integration/test_timeline_quick3d.py`
- **Source:** #315, PR #533, ADR-062
- **Status:** standing; narrative in [archive/14-plan-timeline.md](../archive/14-plan-timeline.md)
- **Legacy:** none (new entry)

Ten planting/removal boundary steps produced ten immediate snapshots through ItemVisibleHasChanged. CanvasScene scopes only derived timeline visibility announcements, restoring the scope in finally. The same probe produces zero immediate snapshots and the trailing clock update reaches the final date. See section 8.31 and ADR-062 for the current lifecycle contract.

### PF-E3D-11

- **Rule:** A GUI-heartbeat measurement must include the time from the last tick to the end of the work, and it must run the real event loop, not `processEvents()`.
- **Pinned by:** `tests/integration/test_view3d_sync_controller.py`
- **Source:** #452, ADR-069.
- **Status:** standing
- **Legacy:** none (new entry).

The first heartbeat reading of the sliced read claimed a max gap of 5.65 ms while the
same run took 2.37 s and applied once. The gaps were computed between timer ticks, and
the 2.1 s apply happened after the last tick: the number that mattered was outside the
list. The tail is now part of the distribution, and the same run reads max 8.05 ms once
the geometry lane moved the builders off the GUI thread. A second trap in the same
measurement: driving it with `QApplication.processEvents()` in a loop lets a chain of
posted events drain inside one call, so the slices never yield. The script that owns
this measurement — `scripts/measure_capture_heartbeat.py` — runs a real `QEventLoop`
and appends the tail; the test above pins the behaviour without timing.

### PF-E3D-12

- **Rule:** A quiet timer that fires proves the GUI thread is alive NOW, not that the scene was still for the whole quiet time; a pass after it must wait for a settle in which a repaint can restart the quiet time.
- **Pinned by:** `tests/integration/test_view3d_sync_controller.py::test_a_quiet_timer_that_fired_after_a_blocked_loop_waits_for_a_settle`
- **Source:** #452, ADR-069, ADR-060.
- **Status:** standing
- **Legacy:** none (new entry).

On hosted CI the preview-move gate read 4.6-5.8x Plan while the same test read 1.0 on a
quiet machine. The net was reconciling after quiet timers that fired LATE: the 2D side
held the GUI thread for about a second, the 400 ms quiet time elapsed inside the block,
and the preview's repaint was still queued. Each reconciliation read 424 records (114 ms
on the runner), and slicing that read put its cost into the moves that followed (16 reads
inside 160 measured moves). A timer's expiry is not an idle signal: `NET_SETTLE_MS` waits
50 ms after it, and a repaint in that window restarts the whole quiet time. Probe with a
600 ms block in every tenth preview turn: 4 mid-round reads before, 1 after (the net's
pass once the tool stops).

### PF-E3D-13

- **Rule:** Since Qt 6.12 the engine's pick honours each material's cull mode: a `NoCulling` part is picked from behind too, a culled one only on its front faces (6.11 picked front faces of every material). A selection oracle must keep every face of the two-sided kinds (`materials.TWO_SIDED_KINDS`, pinned against the QML) and the front faces of the rest.
- **Pinned by:** `tests/unit/test_render_measurement_state.py::test_qt612_selection_honours_the_cull_mode_and_the_general_oracle_keeps_both`; `tests/unit/test_quick3d_qml.py::test_the_two_sided_kinds_are_the_components_that_never_cull`; `tests/integration/test_view3d_selection_render.py`
- **Source:** #391 (Phase 17 L7), ADR-048 addendum L7.
- **Status:** standing
- **Legacy:** none (new entry).

`qssgrenderray.cpp` v6.11.0 accepted only positive Moller-Trumbore determinants (its
back-face branch was commented out); v6.12.0 takes the material's `QSSGCullFaceMode` and accepts
either sign for `Disabled`. Foliage, grass and glass are `NoCulling` here. The render tier's
selection test carried a guard that refused to run on any minor but 6.11 ("recharacterize Qt
picking on upgrade") — that guard is what made the change visible; it now names 6.12. The held
oracle file records, per triangle, whether its material draws both sides.

### PF-E3D-14

- **Rule:** A Qt 6.12 `SkyMaterial` compiles its shader only once EVERY texture it samples exists: hand it texture DATA (`QQuick3DTextureData`), never a texture rendered in the frame (`QuadTextureProvider`) — a provider's texture exists only after its first render, so the first frame after the sky appears is white, and a frame rendered only once (the app's offscreen frames) is white every time. A texture input left empty never compiles, and Qt silently draws its built-in debug sky.
- **Pinned by:** `tests/unit/test_quick3d_qml.py::test_the_atmosphere_is_made_once_and_never_destroyed_nor_re_pointed`; `tests/unit/test_quick3d_selftest.py`; `tests/integration/test_view3d_looks_render.py`
- **Source:** #391 (Phase 17 L7), ADR-048 addendum L7.
- **Status:** standing
- **Legacy:** none (new entry).

Qt's skymaterial example renders its two look-up tables with `QuadTextureProvider` every
frame. Ported as is, the atmosphere drew white: `qssgrenderskymaterial.cpp`'s
`skyShaderTexturesReady` defers the compile "since the GLSL sampler type depends on the actual
texture", and nothing reported it — no Qt warning, in any category. A minimal harness
(`SkyMaterial` with no shader, with an inline shader, with ours) told the cases apart: the
debug sky and the inline shader drew, ours drew white on frame 1 and the debug sky after (one
texture input was empty). A second `grabWindow()` on the never-shown offscreen view to "warm
it up" was an access violation — the host's one-offscreen-frame contract stands. The fix
computes the tables in numpy (`core/scene3d/atmosphere_lut.py`) and hands them over as data,
which also made the sky's colour known to Python.

### PF-E3D-15

- **Rule:** A custom material's sky term is compiled when `QSSG_ENABLE_LIGHT_PROBE` is set OR `SAMPLE_PROBE_GLSLLIB` is defined, never on the macro alone: under a Qt 6.12 `SkyMaterial` Qt calls the material's `IBL_PROBE()` and includes the probe samplers while it leaves `QSSG_ENABLE_LIGHT_PROBE` false, so a guard on the macro alone compiles the sky term out and the surface loses the sky's light without a warning.
- **Pinned by:** `tests/unit/test_quick3d_qml.py::test_the_water_samples_the_sky_under_a_sky_material_too`
- **Source:** #391 (Phase 17 L7, `ogp-3d-reviewer` pass), ADR-048 addendum L7.
- **Status:** standing
- **Legacy:** none (new entry).

`water.frag` and `water_door.frag` sampled the sky only `#if QSSG_ENABLE_LIGHT_PROBE`, the
guard L1.2 needed while a scene could have no probe at all. Under the atmosphere sky the pond
went near-black as the sun sank, while the painted sky's pond was fine. Measured on the render
tier's raised pool (`quick3d_render_driver.pond_record`), RTX 4070: water (1, 18, 32) at a 4°
sun against the painted sky's (5, 40, 65); 13 / 75 / 113 against 18 / 85 / 126 at 15°. With
the widened guard the atmosphere's water is within 1.6 codes of the painted sky's at 60°, 15°
and 4°, and the painted sky's frames are identical with either guard. `SAMPLE_PROBE_GLSLLIB`
is the include guard of Qt's `sampleProbe.glsllib`, so it is defined exactly when
`qt_sampleDiffuse` / `qt_sampleGlossy` exist; Qt's own default material reads its probe
through the same include, so it was never affected.

### PF-E3D-16

- **Rule:** On Qt 6.12 destroying an EARLIER sky Texture sets the scene environment's light probe to null although the probe already holds the current sky (the stale destroyed-watcher still fires), so the environment restores its own lightProbe binding in onLightProbeChanged, in the same signal, before any frame renders; a test of the sky must take a frame AFTER the old Textures are deleted.
- **Pinned by:** `tests/unit/test_quick3d_qml.py::test_the_light_probe_is_put_back_when_an_earlier_sky_is_destroyed`; `tests/integration/test_view3d_looks_render.py::test_a_sky_rebuilt_three_times_is_still_the_sky_after_the_old_ones_are_gone`; `tests/integration/test_view3d_looks_render.py::test_the_atmosphere_on_a_live_host_is_the_fresh_hosts_sky`
- **Source:** #391 (Phase 17 L7, found by the render tier after the Qt 6.12 pin), ADR-048 addendum L7.
- **Status:** standing
- **Legacy:** none (new entry).

Every sun change builds a fresh painted-sky Texture and destroys the old one, deferred
(`buildSky`). On Qt 6.12 the frame after that delete showed the clear colour instead of the
sky — on a host's first sun change (the 3D review's run without the fix: the first rebuild, once
also the second; later rebuilds never): the render tier's sky-sequence test read the frame after the old Textures were gone as
(161, 154, 122) flat beige against (97, 126, 137) before. `master`'s own code fails the same way
under the 6.12 wheels and passes under 6.11, so it is the upgrade, not L7's sky. A probe with
two builds told the cases apart: keeping the old Texture alive kept the sky; a counter on the
environment's `lightProbeChanged` read one change to null at the old Texture's delete although
the probe was the new sky; re-assigning the property restored the sky; a re-assign inside the
old Texture's `Component.onDestruction` came too early (the watcher fires after it), and a
zero-interval Timer after it came too late for a frame rendered straight after the delete.
Restoring the binding in `onLightProbeChanged` is synchronous and frame-exact. Qt's
`qquick3dsceneenvironment.cpp` and `attachWatcher` (`qquick3dobject_p.h`) changed only
cosmetically between the tags; the upstream cause is not identified. Fill pictures are re-pointed
and then destroyed too (a recolour): the senior review measured them unaffected on 6.12 (the
recoloured pattern still drawn after the delete rounds). Parts and ground tiles destroy themselves
after detaching. The render tier's live-host atmosphere sequence
(`test_the_atmosphere_on_a_live_host_is_the_fresh_hosts_sky`) fails without the handler in
most runs — 6 of 7 in the senior review's (`painted_160` after the delete: 40.7 against a bound
of 0.5); in the one that passed, that frame's grab took 1.2 ms against ~1,660 ms, so the stale
watcher's firing is timing-dependent: a reproducer for Qt must repeat the sequence.

### PF-E3D-17

- **Rule:** A Qt 6.12.0 `SkyMaterial` never lights the scene and never draws through a cube: Qt builds and pre-filters its cube for image-based light, the Cubemap skybox mode, a reflection probe or a screen texture, and that pre-filter uses a freed QRhi resource and kills the process natively, so the atmosphere backs the view on screen (`enableIBL: false`, a ScreenSpace skybox mode) and the painted sky's texture stays the light probe under both sky models.
- **Pinned by:** `tests/unit/test_quick3d_qml.py::test_the_atmosphere_never_builds_the_cube_that_crashed_qt_6_12_0`; `tests/ui/test_quick3d_host.py::TestSky`
- **Source:** #391 (Phase 17 L7, the owner's manual test of the frozen exe on 2026-11-03), ADR-048 addendum L7.
- **Status:** standing
- **Legacy:** none (new entry).

The owner's frozen exe died about two minutes into testing "Atmosphere with clouds": access
violation `c0000005` in `Qt6Gui.dll`, no Python trace and nothing in `app.log`. Windows had
written a minidump (`%LOCALAPPDATA%\CrashDumps`, because the machine has a `LocalDumps` key).
A stack scan of the faulting thread mapped to the nearest exports read `QSSGRenderer::rhiPrepare`
→ `QSSGLayerRenderData::resolveLayerIblTexture` → `QSSGRenderSkyMaterialManager::resolve` →
`ensureEnvironmentMap` → `runPrefilterCycle`. The faulting function, disassembled from the DLL,
is QRhi's `sanityCheckResourceOwnership`: its warning string is "%s %p (%s) belongs to QRhi %p,
but client code attempted to use it with QRhi %p". It read a resource's owner pointer as
`0x20000000`, so the resource had been freed. The manager deletes its textures at once
(`QSSGRhiContextPrivate::releaseTexture` is a plain `delete`) and detects changes by comparing raw
pointers, so a recycled address can pass its cache check. The exact stale resource is not
identified.

A full-app probe drove the manual checklist's actions on a timer: time of day, weather, walk
mode, reduce motion, the sky model and the layout. Each action was printed before it ran. With one
seed, three of five runs crashed at the same action: a painted to atmosphere switch at night
in snow, right after the weather changed. With the cube off, 0 of 4 runs crashed at that action.
Neither sky switching alone (215 switches) nor the atmosphere without switching crashed in
200 s. After the fix the same seed ran 8 x 240 s with no crash. The painted sky, the default,
never reaches this code.

Three traps when applying the rule. When `lightProbe` is set, Qt does not request the sky
material's IBL pass (`else if (layer.skyMaterial)`), but `SkyMaterialBackgroundPass` still
draws a ScreenSpace sky, so with a probe set the pass that could build the cube never runs.
Without a probe (`sky_probe=False`, or a lost binding) `needCube` decides: `enableIBL`, Cubemap
mode, a `ReflectionProbe`, or a material that needs the screen texture (`SCREEN_TEXTURE`,
`transmissionFactor`) would bring the cube back. The QML test pins that none of them exists.
And the screen path applies no
exposure under our post effects: its main is `qt_tonemap(qt_exposure(FRAGCOLOR, e))`, but
`qt_exposure` is compiled to a pass-through there, while the skybox shader's Custom variant
forces it with `QSSG_FORCE_IBL_EXPOSURE`. So the sky shader applies `1 − exp(−c × e)` itself
(`skyExposed`). Without it the first build of this fix read 1.8× too bright by day and 2.9× at
night with the disc gone, and a plain multiply left 13–14 luma by day. Re-check the rule on every Qt
bump: on 2026-11-03 no QTBUG matched this crash, and Qt 6.12.1 was not on PyPI. The instrument
is `scripts/probe_sky_crash.py`: to ask whether a new Qt fixed it, turn `enableIBL` on and drop
the probe under the atmosphere in a scratch checkout, and run seed 7 several times.

### PF-E3D-18

- **Rule:** A picture beside a shown view comes from a second `View3D` of the same scene (`importScene`, the same camera and environment), read with `grabToImage` driven by one synchronous `grabWindow`; never a `render_records` beside a shown window, never a wait for the window's next frame, and never a `View3D` made and destroyed per picture.
- **Pinned by:** `tests/integration/test_directors_cut_render.py::test_a_capture_at_the_views_size_is_the_view`; `tests/integration/test_directors_cut_render.py::test_another_camera_moves_nothing_on_screen`; `tests/integration/test_view3d_workspace_widget.py::test_the_workspaces_modules_never_ask_a_host_for_a_frame`
- **Source:** #390 (Phase 17 L6), ADR-072 decisions 1 to 4.
- **Status:** standing
- **Legacy:** none (new entry).

`grabToImage` alone waits for the window's next frame, and on Windows the next frame waits for the
display, so with the display asleep it never comes. `grabWindow` needs no display and emits the
signals the item's grab hangs on; then `QCoreApplication.sendPostedEvents(result, 0)` delivers its
completion to that one object, with no nested event loop. Qt multiplies the target size by the
window's ratio again: pass `size / ratio`. A hidden `View3D` keeps its render targets (500 MB after
a 4K picture), and a destroyed one leaves about 20 MB behind each time, linearly on WARP and behind
a plateau on the GPU, whose driver pools hide it. So it stays, and rests after one frame at the
smallest size. A soak on one adapter would have approved the wrong design.

### PF-E3D-19

- **Rule:** With a colour table on, the environment's saturation and contrast are 1 and the table carries them: Qt applies them unclamped right before its table lookup, and that lookup is a `texelFetch` whose column a colour below 0 pushes into the neighbouring slice. Texture DATA for a table runs its rows opposite to a loaded PNG, and a `Texture`'s `flipV` does not reach an effect's sampler.
- **Pinned by:** `tests/integration/test_directors_cut_render.py::test_a_grades_table_is_the_view_through_it_and_turns_nothing_red`; `tests/unit/test_scene3d_photo.py::test_a_table_carries_the_looks_adjustments_exactly_as_qts_shader_does`; `tests/unit/test_scene3d_photo.py::test_as_texture_data_the_rows_run_opposite_to_qts_identity_png`
- **Source:** #390 (Phase 17 L6.1), found by an identity table against the view; ADR-072 decision 6.
- **Status:** standing
- **Legacy:** none (new entry).

The first grades were magenta and green: the strip matched Qt's `identity.png` byte for byte, but
that PNG is flipped on upload (`fixY` in `tonemapper.frag`), and data textures are not; setting
`flipV` changed nothing at all. Then an identity table read mean 0.07, p99 0 and a maximum of 103:
4181 pixels of a 720p frame, all with R = 0 in the view, came out with R up to 57. Saturation 1.06
had taken the darkest leaves below 0 on the red channel, and `ivec2(int(lutSize*b + r), …)` then
read the previous slice's last column, where red is at its maximum. Read the shader out of Qt's
resources (`:/qtquick3d_helpers/shaders/tonemapper.frag`), do not guess it. A related trap in the
same file: `vignetteStrength` is not a strength, a lower value darkens the middle of the picture;
`vignetteRadius` is the exponent that reaches only into the corners; and `vignetteColor` defaults to
grey, which BRIGHTENS whatever is darker: a third of a night's pixels, found by the 3D review after
every daytime test had passed.

### PF-E3D-20

- **Rule:** Frames for Qt's recorder are BT.709 YUV computed by the app, in an HD size: handed RGB it converts with BT.601 and writes no colour tag, and players read an untagged HD stream as BT.709. A test reads a decoded frame's Y, Cb and Cr itself; `QVideoFrame.toImage` guesses the matrix differently by platform.
- **Pinned by:** `tests/integration/test_video_writer.py::test_an_mp4_has_every_frame_the_right_length_and_the_right_colours`; `tests/unit/test_video_yuv.py::test_a_colour_survives_the_round_trip_within_two_levels`; `tests/unit/test_video_yuv.py::test_it_is_the_bt709_matrix_and_not_bt601`
- **Source:** #390 (Phase 17 L6.2), found by reading the first video back; ADR-072 decision 9.
- **Status:** standing
- **Legacy:** none (new entry).

The first encoded test read (200, 60, 30) back as (212, 73, 27), on H.264 and on MPEG-4 alike, while
the frames count, the size and the duration were all right. Nobody compares a promo video with a
colour picker. `QMediaRecorder.errorOccurred` carries an enum PyQt6 cannot connect: use
`errorChanged` and read `error()`. A `QVideoFrame` can be mapped only while the player holds it.

### PF-E3D-21

- **Rule:** With glow on, an `ExtendedSceneEnvironment` never runs two effects ahead of its own scene effect: screen-space reflections plus a depth of field (Qt's or the app's `PhotoBlur.qml`), or any two user `Effect`s, kill Qt 6.12's render thread in `d3d11.dll` (a read at address 0x16d in `OMSetRenderTargets`) or draw a wrong picture, and nothing reaches stderr or `app.log`. `Garden.qml` turns reflections off while `photoBlur > 0` (`depthOfFieldActive`). Only Ultra has reflections, so only Ultra crashed; and a probe that isolates the profile runs on the default quality, so it never saw it.
- **Pinned by:** `tests/integration/test_directors_cut_render.py::test_blur_on_the_ultra_preset_draws_and_does_not_take_the_render_thread_down`; `tests/unit/test_quick3d_qml.py::test_the_look_rules_the_spike_paid_for`
- **Source:** #390 manual test, two crashes at the same address (v1.36.x exe, `view3d/quality = ultra`); ADR-072; #744 (generalised, reproduced without project code: `adr-048-evidence/qt-effect-chain-glow/`); filed upstream as [QTBUG-152289](https://qt-project.atlassian.net/browse/QTBUG-152289) (2026-11-14).
- **Status:** standing
- **Legacy:** none (new entry).

This is a workaround: the cause inside Qt is open (QTBUG-152289), and the pin is a render-tier test (without the gate the
driver process dies and writes no result file).

#744 re-tested it with the app's own blur in place of Qt's (#743): reflections kept under the blur on
Ultra crashed 3 of 3 at the first blurred frame; with the workaround 10 of 10 rounds drew. A cube scene
with nothing of the app's (`effect_chain_glow_crash.qml` in the evidence folder) crashes
with reflections, Qt's depth of field and glow (6 of 7 GPU runs with exit 0xC0000005, the seventh ended
without its ALIVE line; 3 of 3 on WARP) and lives with any one of them removed. Its dump faults at
`d3d11.dll+0x158c32`, a read at 0x16d: the owner's address. A logged series on WARP (2026-11-10)
ended 18 of 20 runs with 0xC0000005 and 2 with 0xC0000374 (heap corruption); with a 10-second timer
6 of 8 died 4 to 5 s after their start and 2 at exit. Three of the 20 lost the device and went on
with a second QRhi, two of them with a damaged image path in a `QSSG.warning`: memory is overwritten
or used after its release, and a released render-target view is a guess, not a finding. One earlier
WARP run of 17 exited with code 0, so a single clean run proves nothing. Qt's own `qml.exe` 6.12.0
(2026-11-14, `d3d11.dll` 10.0.26100.9818) crashed the file in 10 of 10 WARP runs with the 3-second
timer and 2 of 3 GPU runs. Two pass-through user `Effect`s with glow
drew grey where the scene was; reflections plus one user `Effect` with glow crashed when reflections came
on after the first frame, or drew black. One effect ahead of the scene effect, with any number of passes
and buffers, was fine every time. The count, not the kind, breaks it.

Both minidumps put the fault at `d3d11.dll+0x158c32`, `CContext::OMSetRenderTargets+0x2e2` (`d3d11.dll`
10.0.26100.9711; the offset and the name hold only for that build). The name came
from Microsoft's public `d3d11.pdb` (GUID and age from the DLL's CodeView record, downloaded to a local
folder) and `dbghelp.dll` through `ctypes`: no debugger is needed. On Ultra, with photo mode on, a
click that sets the focus died at once (3 of 3); with photo mode off, 20 clicks on a raised bed were
fine. Taking away reflections or glow let it survive; taking away occlusion, MSAA or the shadow
quality did not. With the same slider, "no blur visible" was a second, separate cause: there is no
depth of field without a focused point, so the slider did nothing before the first click (the first
blur now focuses what the camera looks at).

### PF-E3D-22

- **Rule:** A kept render is never at a name a later run may choose to write: `Mp4Writer` takes the first free `<stem>.part[<n>].mp4`, because the finished video whose target a player held open is kept as a part file and the next recording of that name used to unlink it.
- **Pinned by:** `tests/integration/test_video_writer.py::test_a_kept_render_is_not_deleted_by_the_next_recording`
- **Source:** #731, found by the senior review of PR #729; ADR-072 addendum.
- **Status:** standing
- **Legacy:** none (new entry).

Symptom: a long render finished while the earlier `tour.mp4` was open in a player, so the writer said "The video is saved as tour.part.mp4". Recording to the same name again removed that part before the first frame, and cancelling the new run lost the kept render. The part name is a promise to the user ("the file is here"); a later run must treat it as data, not as debris.

### PF-E3D-23

- **Rule:** While a camera tour moves the shared sim clock, the owner's held moment - not `SimClock.plan_date` - is what every agent-facing date claim must use: `get_plan_summary`'s `as_of_date` and each object's `present`, and a newly created plant's planting date. Only a tour with a `date_range` or `time_range` holds the clock; diagnostics and a 2D render describe the frame the tour is showing and are not date claims.
- **Pinned by:** `tests/integration/test_directors_cut.py::test_a_time_lapse_holds_the_owners_date_for_agent_reads`; `tests/integration/test_directors_cut.py::test_an_agent_uses_the_owners_date_while_a_tour_moves_the_clock`; `tests/integration/test_directors_cut.py::test_a_flight_preview_leaves_a_date_set_during_it_alone`
- **Source:** #730, found by the senior review of PR #729; ADR-072 addendum.
- **Status:** standing
- **Legacy:** none (new entry).

Symptom: an agent creating a tree during a year time-lapse planted it on the date of the frame being rendered, and `get_plan_summary` reported that date as the plan's. The clock is genuinely the frame's while a clock-moving tour runs; the bug is that another subsystem read it as the owner's. The capture coordinator therefore holds the owner's wall reading and exposes `owner_plan_date()`, which `AgentHost` consults before the clock. The second half of the same finding: a *flight* preview used to snapshot and restore the clock without ever moving it, undoing a date the owner set during the preview - hold and restore only what the tour actually writes.

### PF-E3D-24

- **Rule:** A clock writer that sweeps DATES holds the UTC time of day, not the wall time: the sun is computed from `SimClock.utc`, so a wall time held across a DST change moves the sun by an hour. Use `SimClock.set_utc_time_on(day, utc_time)`, which derives the wall reading through the zone (the repeated hour's `fold` included); a local date with no exact instant (a 23-hour spring day) gets the nearest reading on that date, within the missing hour.
- **Pinned by:** `tests/integration/test_directors_cut.py::test_a_years_time_lapse_holds_utc_across_both_clock_changes`; `tests/integration/test_directors_cut.py::test_a_years_time_lapse_holds_utc_through_the_repeated_autumn_hour`; `tests/integration/test_directors_cut.py::test_a_year_time_lapse_repeating_a_change_day_keeps_the_instant`; `tests/integration/test_directors_cut_render.py::test_a_year_time_lapse_does_not_jump_at_the_clock_change`
- **Source:** #732, found by the 3D review of PR #729; ADR-053 addendum L6, ADR-072 addendum.
- **Status:** standing
- **Legacy:** none (new entry).

Symptom: a year's time-lapse jumped in brightness at each clock change (24 levels in the
owner's video). The tour held the wall time (`clock.set_date` keeps it), which is right for a day tour but not for a year: Berlin's 15:00 is 13:00 UTC in summer and 14:00 UTC in winter. Measured on a two-week tour across the autumn change: an 18.07-level step between neighbouring frames before, 1.53 levels as the largest step after. The first frame still starts at the date the dialog names at the owner's time of day; a local date with no exact instant gets the nearest reading on that date (within the missing hour), so the promised date range holds.

### PF-E3D-25

- **Rule:** A capture's look must be scaled for its PICTURE HEIGHT where Qt's effect is sized in pixels: Qt samples SSAO's scene-unit radius on a pixel grid, so a 4K picture's garden band read 4.3 luma darker than 1080p with AO on and 0.0 with it off (the horizon band read 1.75; glow changed nothing). `Quick3DHost.capture` sets `captureAoDistanceScale = ao_distance_scale(height)` (1080p and smaller 1.0, 2x height 0.5, floor 0.25) for its frame and restores 1.0; tune the radius, not the strength.
- **Pinned by:** `tests/unit/test_scene3d_look.py::TestTheCapturesOcclusionScale`; `tests/integration/test_directors_cut_render.py::test_a_4k_picture_keeps_the_low_suns_horizon_band_within_1080ps_look`
- **Source:** #733, found by the 3D review of PR #729; ADR-072 addendum. #735 records the preset and colour-tag decisions beside it.
- **Status:** standing
- **Legacy:** none (new entry).

The render gate bounds the band at 1.0, its worst 40-row bucket at 1.6 and the sky at 0.5; measured -1.75 / -2.82 before the scale and -0.41 / -0.53 after.

Symptom: the same photo looked darker at 4K than at 1080p, and the difference was blamed on Qt's pixel-sized glow. A before/after matrix (glow off, AO off) showed AO is the resolution-dependent term; the residual ~3-level difference in the garden *below* the horizon is texture minification and is not gated. The capture's own resting frame and the on-screen view keep scale 1.0, so the view's look is untouched; a picture smaller than 1080p is left as it was (the reference is 1080p, not the pane).

### PF-E3D-26

- **Rule:** Ending a camera tour's flight must invalidate the flight's IN-FLIGHT forge build, not merely re-submit the plants: if a plant's applied LOD already equals the camera's, `submit_record` queues nothing, and the flight's finer result then lands with no pending job to reject it (`pending is None`). `ForgeWorker.fly_path(None)` bumps `_epoch`, so `_step_background` drops a completion that started under the flight.
- **Pinned by:** `tests/unit/test_plant_forge_l31.py::test_ending_a_flight_drops_that_flights_in_flight_build`
- **Source:** #738, the L6 review of PR #729.
- **Status:** standing
- **Legacy:** none (new entry).

Symptom: after a cancelled flight one plant stayed at its finest detail until the camera next moved.

### PF-E3D-27

- **Rule:** A post effect that sorts pixels into depth layers counts a layer's SILHOUETTE pixel for a fraction only: the colour is multisampled (partly the thing beside it) while the depth pass takes one sample and puts all of it in the layer. `photoblur_layer.frag` weighs a pixel whose cross neighbour lies outside its layer by `SILHOUETTE_WEIGHT` (0.2).
- **Pinned by:** `tests/unit/test_quick3d_qml.py::test_the_photo_blur_weighs_a_layers_silhouette_for_a_fifth`; `tests/integration/test_directors_cut_render.py::test_the_blur_bleeds_no_sharp_colour_and_softens_a_near_edge`
- **Source:** #743, the synthetic blur bench of the photo-blur look-dev (ADR-072 addendum "photo mode's own depth of field").
- **Status:** standing
- **Legacy:** none (new entry).

Symptom: a dark, blurred foreground bar over a sharp light panel had a light rim inside its own edge,
on one side only, 47 levels at a 360 px picture and smaller at 4K: so the preview and a save differed.
The first theory (two passes writing one buffer aliased it) died when the second pass got a buffer of
its own and the rim stayed. Debug output of the layer pass showed the weight covering the bar's 15
pixels plus the one multisampled edge pixel, whose linear colour (0.13) was 26 times the bar's: averaged
with full weight it lit the whole blurred edge. At a fifth the rim read 14 levels at 360 px and 4 at 4K.

### PF-E3D-28

- **Rule:** Judge an ambient-occlusion change at more than one picture size and on a far camera before shipping it: Qt 6.12's pass leaves the self-occlusion its bias does not remove in a RING of open ground whose distance moves with the picture's height (its sample radius is a world radius on a pixel grid). A view-sized pane and a 1080p or 4K save of the same camera then differ by band, not by a uniform offset, and a mean hides it.
- **Pinned by:** `tests/integration/test_living_garden_render.py::test_the_living_board_renders_every_shot`; `tests/unit/test_quick3d_qml.py::test_the_environments_constants_are_the_spikes`
- **Source:** #687 against #831; ADR-070 addendum (#687); `ogp-3d-renderer` reference 24
- **Status:** standing
- **Legacy:** none (new entry)

Measured through `Quick3DHost.capture` on #831's own setup (family garden, medium, sun 38°/250°, every picture shrunk to 360 rows, against 1080p): the clear look +4.74 mean at 360 px (worst 40-row band +12.27), +1.39 at 720p, -0.14 at 4K (#831's numbers, unchanged). Overcast at the clear AO values +4.14 / +1.22 / -0.13; at #687's (99 / 70 / 21) +0.73 / -0.62 / +1.25 — but the bands swing both ways: 360 px +13.4 and -11.7, 720p +5.1 and -7.5, 4K +11.1 and -7.9 (today +2.1 and -4.0). The far camera's open meadow at 1080p is darkened 0.1 / 7.4 / 18.7 / 16.1 / 7.2 / 3.5 levels from the horizon down (bias 0.3 of the reach), 5.0 / 7.8 / 4.7 / 2.5 / 1.0 at 0.5 — where the pass does nothing for a box's foot any more. A bias scaled by 1080/height below 1080p over-corrected (720p bands up to +8.7). On the board's own cameras (closer, less open meadow) the frames are clean at 720p and 1080p. The bias follows the capture's AO scale (`captureAoDistanceScale`): unscaled, a 4K overcast picture read +4.51 against 1080p.

### PF-E3D-29

- **Rule:** A picture taken from another camera than the view's — a tour's frame, an agent's `render_3d_view` with a camera — is lit by the garden lights nearest ITS target: `WorkspaceCaptureCoordinator` calls `aim_lamps(target)` before the capture and `aim_lamps(None)` after it (a tour: when it ends); the lamp slots are a camera-dependent choice like the precipitation's box, never the pane's.
- **Pinned by:** `tests/integration/test_directors_cut.py::test_a_tours_frames_light_their_own_lamps_and_the_view_gets_its_back`; `tests/unit/test_scene3d_particles.py::test_a_lamp_fades_in_and_out_of_the_lit_six_and_no_pool_pops`
- **Source:** #687 (item 2, found while designing the lamp fade); ADR-070 addendum (#687)
- **Status:** standing
- **Legacy:** none (new entry)

Symptom (found by reading, then pinned): `camera_moved` is called only from `Workspace._apply_camera`, so a tour over a plan with more than six lanterns lit every frame with the six nearest the PANE's target, at full strength, wherever the tour looked. The test drew nine lanterns, ran a held-camera tour aimed at the last one, and read the host's lamps at each picture: before the fix every frame held the pane's six. The lamp weights (`lights.lit_lamps`: `smoothstep(0, LAMP_FADE_CM, d_out - d)`, 200 cm) have no clock, so the same tour lights the same frames.

### PF-E3D-30

- **Rule:** Ask Qt's recorder for constant quality, never for a bit rate: `AverageBitRateEncoding` and `ConstantBitRateEncoding` both reach Windows' H.264 encoder as CBR, which starves the first second of every video whatever the rate and stops spending near 32 Mbit/s at 1080p30. `ConstantQualityEncoding` with `HighQuality` or `VeryHighQuality` (Media Foundation's quality 90 or 100) keeps every frame alike. Qt passes no profile, so the stream is Constrained Baseline.
- **Pinned by:** `tests/integration/test_video_writer.py::test_a_video_is_made_at_constant_quality_as_chosen`
- **Source:** #807, measured on the 3D promo survey's frames (ADR-072 addendum "review-grade video").
- **Status:** standing
- **Legacy:** none (new entry).

Symptom: the issue proposed 0.35 bit/px for a better video. Measured on a 6 s slow orbit at 1080p30,
the first 18 frames read 40.4 to 42.0 dB Y-PSNR at every rate from 0.2 to 1.0 bit/px, against 45 to 49
after them; the average mode and the CBR mode gave byte-identical files; above 0.7 bit/px the encoder
spent no more (31.0, then 32.1 Mbit/s). The strings in `ffmpegmediaplugin.dll` show what Qt hands
`h264_mf`: `rate_control` and `quality`, and no `profile`; FFmpeg's encoder takes an unset profile as
Baseline. Constant quality read 47.1 (Standard) and 49.2 dB (Best) at its worst frame.

### PF-E3D-31

- **Rule:** A tour's MP4 states its colour and its level only because the app writes them after the recorder closes: Qt's recorder writes no colour description (its own decoder read the file as `ColorSpace_Undefined`), and at constant quality the encoder labels the level from the frame size alone (36 Mbit/s as level 4.0, whose Baseline limit is 24). `core/mp4_stream.tag_colour` writes BT.709 limited range into the `colr` box and every SPS and raises the level to what the samples need; an intact file whose optional tagging fails unexpectedly may be saved untagged, while a layout error keeps the part and reports failure (ADR-072 reliability addendum).
- **Pinned by:** `tests/integration/test_video_writer.py::test_a_finished_video_states_bt709_in_its_container_and_in_its_stream`; `tests/integration/test_video_writer.py::test_a_video_that_cannot_be_tagged_is_saved_untagged_and_says_so_in_the_log`; `tests/unit/test_mp4_stream.py::test_a_file_whose_frames_outgrow_its_level_states_the_one_they_need`
- **Source:** #807 (ADR-072 addendum "review-grade video"); supersedes the HD convention of the #735 addendum as the only colour statement.
- **Status:** standing
- **Legacy:** none (new entry).

No `ffprobe` is needed to check it: Qt's player prints FFmpeg's own stream line, which read
`yuv420p(progressive)` before and `yuv420p(tv, bt709, progressive)` after, and its frames report
`ColorSpace_BT709`, `ColorTransfer_BT709` and `ColorRange_Video`; the decoded planes were identical,
180 of 180. Media Foundation repeats the SPS at every IDR frame (one a second), so a tag in `avcC`
alone would be undone in the stream: every SPS is rewritten, and the samples move.

### PF-E3D-32

- **Rule:** `PrincipledMaterial.specularAmount` is a switch at 0.01, not a dial at grazing: at 0.01 or less Qt draws no specular at all, above it the amount scales F0 only and a grazing highlight in the sun's colour is nearly the same (a black mat facing a 15° sun: luma 25.4 at 0.01, 62.8 at 0.015, 63.5 at 0.35). A dull dark surface is specular OFF; roughness, not the amount, narrows a sheen.
- **Pinned by:** `tests/unit/test_scene3d_surfaces.py::test_a_dull_dark_surface_takes_no_specular_at_all`; `tests/integration/test_built_materials_render.py::test_the_trampoline_s_mat_stays_dark_and_its_pad_blue`
- **Source:** #803; ADR-059 addendum (#801, #803)
- **Status:** standing
- **Legacy:** none (new entry)

Symptom: #803 proposed specular 0.05 for rubber to take the warm sheen off the trampoline's mat; measured, 0.05 left it at luma 62.8 - the same as 0.35 (63.5) - while 0.01 read 25.4, exactly the specular-free frame. Sweep (black mat, a 15.2° sun, the camera 6.5 m back along its azimuth, roughness 0.95): 0.0 / 0.005 / 0.01 → 25.4; 0.015 → 62.8; 0.02 → 62.2; 0.05 → 62.8; 0.35 → 63.5. Roughness moved it more: 0.90 → 73.2, 0.98 → 57.7, 1.0 → 54.6 (with the specular on). Cause (consistent with the sweep): Qt keys a principled material's specular in only above 0.01, and its Fresnel reaches 1 at grazing whatever F0 the amount sets. Fix: `SURFACES` gives rubber and canvas specular 0.0; plastic stays on but fully rough (1.0, its pad 8.0° off its blue facing the sun, 9.3° at 0.95).

### PF-E3D-33

- **Rule:** Validate encoder output before promoting it: bound sample-table counts by payload bytes, chunk runs by the real offset table, and sample spans by `mdat`. A structural `Mp4Error` keeps the part and reports failure; only an intact part can fall back to untagged delivery. A closing window must name the destination still owned by a delivery worker and the retained part on failure.
- **Pinned by:** `tests/unit/test_mp4_stream.py::test_table_counts_must_fit_their_payload_before_unpacking`; `tests/unit/test_mp4_stream.py::test_a_chunk_run_cannot_allocate_more_chunks_than_the_offset_table`; `tests/integration/test_tour_video_reliability.py::test_a_broken_render_is_kept_and_never_replaces_the_users_video`; `tests/integration/test_tour_video_reliability.py::test_closing_during_tagging_names_the_eventual_destination_and_the_retained_part`
- **Source:** #889, #890; ADR-072 reliability addendum.
- **Status:** standing
- **Legacy:** none (new entry)

The trace showed a truncated `moov` rejected by the tagger immediately followed by
promotion of the invalid part over the user's previous video. An optional annotation
failure and an invalid render require different outcomes. A controlled worker pause
also reproduced the shutdown report naming unfinished output while delivery continued.
Preserve the primary parse failure when cleanup fails. If tagging fails before reading
the samples, validate their contents before any untagged fallback; valid tables alone
do not prove the sample bytes are valid.

Live verification (2026-11-14): the shown-window capture driver first refused the MP4
output location when invoked with a relative `--out` path. Repeating with an absolute
output directory recorded and decoded all 60 frames at 1280 x 720, BT.709 limited range,
with no part left and the camera and clock restored. Use an absolute output directory
for this Qt Multimedia probe; a driver invocation failure is not a successful recording.

### PF-E3D-34

- **Rule:** Validate a saved orbit by sampling its first camera key before accepting it; the playback key's open FOV interval applies to stored and programmatically constructed tours. Cap detailed rejection warnings without dropping the aggregate skipped count or later valid entries.
- **Pinned by:** `tests/unit/test_camera_tours.py::test_an_unflyable_orbit_is_rejected_when_the_tour_is_built`; `tests/unit/test_camera_tours.py::test_rejected_tours_have_bounded_logs_and_do_not_hide_a_later_valid_tour`; `tests/integration/test_tour_video_reliability.py::test_loading_a_plan_skips_an_unflyable_orbit_and_still_offers_the_good_tour`
- **Source:** #891; ADR-072 reliability addendum.
- **Status:** standing
- **Legacy:** none (new entry)

### PF-E3D-35

- **Rule:** Complete deferred Qt Quick window deletion inside the render driver's watchdog before reporting a successful result.
- **Pinned by:** `tests/integration/test_view3d_foliage_render.py::test_foliage_capture_releases_the_native_window_before_process_exit`
- **Source:** #893
- **Status:** standing
- **Legacy:** none (new entry)

The foliage driver wrote `status: ok` before a native process-exit crash. The
local trace confirmed that the window survived `Quick3DHost.close()`, which
schedules `deleteLater()`. The driver now processes deferred deletions while
Qt and the watchdog are live and requires the native window to be gone. The
parent still requires a clean exit. The historical crash has no native stack
trace that identifies the failing Qt call.

### PF-E3D-36

- **Rule:** To paint part of an image in slices, paint into a band VIEW of the image's bytes (a `QImage` over the band's rows with the image's stride), never through a clip rect: Qt's raster engine rasterises the whole path for every clipped call. A pen up to a pixel wide and a dashed pen depend on where the DEVICE ends (Qt clips and steps them there) — paint them on a device whose edges are the reference's.
- **Pinned by:** `tests/integration/test_ground_bake_slices.py::test_an_expensive_record_is_painted_in_bands_and_is_the_whole_bit_for_bit`; `tests/integration/test_ground_bake_slices.py::test_the_issues_border_cases_are_the_canvas_bit_for_bit`
- **Source:** #475; §8.29.5 ("A tile is painted in slices", known limit 2)
- **Status:** standing
- **Legacy:** none (new entry)

Measured for #475 (Qt 6.12, raster engine, a comb polygon inside one 512 px tile): 4,096 vertices cost 1.36 s whole; in clipped bands of 64 rows 10.9 s (each band the whole price), in band views of 64 rows 1.32 s (at most 177 ms a band) and bit for bit the whole picture. Replaying a `QPicture` recorded once is bit for bit the direct paint for fills, plain and wide strokes and textured strokes in 1- and 8-row bands, but NOT for a translucent styled path's rim (`path_style_paint._paint_rim` cuts its masks in tiles of the painter's device), so that one is not banded. A hairline (cosmetic stroker) and a dashed pen were up to 855 and 664 px off the canvas's one image across tile borders; painted on a device that holds the whole record on the plan, 0.

### PF-E3D-37

- **Rule:** Never ask Qt for a picture the memory cannot hold, and never save a picture without asking the device whether it was lost during the frame: a failed readback allocation ends in an access violation inside Qt (no Python `except` sees it), and a frame drawn across a lost device comes back missing scene parts. Look at `Quick3DHost.memory_headroom()` first, and let `capture` flush its `_DeviceWatch` around the frame.
- **Pinned by:** `tests/integration/test_capture_device_loss.py`; `tests/integration/test_capture_device_loss_render.py::test_a_capture_across_a_reported_device_loss_is_refused_and_the_host_goes_on`
- **Source:** #809; ADR-072 addendum (#809); §8.29.15
- **Status:** standing
- **Legacy:** none (new entry)

Seen under memory exhaustion from parallel renderers: a 4K still with only the meadow, a snow orbit with no plants, GPU reset `0x887a0005`, out of memory `0x8007000e`, and "Failed to create readback staging texture … 0x8007000e" followed by an access violation. Qt 6.12's Direct3D 11 backend has no switch to lose a device on demand and a driver reset (TDR) would hit every process on a shared card, so the render tier emits Qt's own `sceneGraphInvalidated` inside a real frame; the handling, not the loss, is what is pinned.

### PF-E3D-38

- **Rule:** A Qt Quick window that is hidden gives no picture: never try to render an agent's (or any) picture through a host whose pane is hidden. Render it in a window nobody sees instead (`Quick3DHost.show_unseen`: a tiny transparent tool window beside every screen) — that one is live, exposed and presents its frames.
- **Pinned by:** `tests/integration/test_agent_render_while_planned_render.py::test_an_agent_gets_pictures_while_the_owner_sees_only_the_plan`; `tests/integration/test_agent_render_while_planned.py`
- **Source:** #736; ADR-034 addendum (#736)
- **Status:** standing
- **Legacy:** none (new entry)

Measured (Direct3D 11, RTX 3090): a host embedded in a hidden pane, or a top-level host hidden after it was shown, is `HIDDEN` and not exposed with its scene graph alive; `QQuickItem.grabToImage` then returns None and `grabWindow` returns the window's own small frame. A frameless, input-transparent, no-focus tool window at (-30000, -30000) with opacity 0 is `LIVE` and exposed and captures 1280 × 720 in 42–98 ms; warm, its committed memory plateaus (1,566 → 1,822 MB over 40 agent pictures, flat to 100). Starting it held the GUI thread up to 6.9–9.4 s at a time on the family-garden example: Qt's threaded render loop makes the GUI thread wait at a frame's sync for the render thread's whole previous frame, and Qt Quick itself asked for a frame 0.2 s into the 7.9–9.5 s first full-scene frame. Holding the unseen window's `UpdateRequest` while a frame is in flight (`_UnseenPacer`) brought the longest stall to 2.4–2.5 s (the first exposure, which cannot be held); the status bar says why the window may wait.

### PF-E3D-39

- **Rule:** Judge a per-step memory cost on a workload whose content repeats: bounce the date inside a window of the same plants and compare a reading taken at the same point of every cycle, with an arm that hands the engine no buffer. A date running on fills bounded caches, grows the plants and reaches the plan's own planting dates, and divided by the steps that reads as a leak.
- **Pinned by:** `tests/integration/test_view3d_default_render.py::test_regrowing_the_same_plants_on_every_step_keeps_no_memory`
- **Source:** #1013; ADR-069 addendum 4.
- **Status:** standing
- **Legacy:** none (new entry)

The held-date gate's 0.25-0.27 MB a step (#531) was read as about 13 kB kept per regrown
tree. Split by arms (`workspace_default_measure.date_playback`): the forge cache filled from
15 to its 64 MB cap in the first 20 s, `tracemalloc` held 80 of 107 MB of growth in Python
(the forged meshes), the outline memories gained an entry per regrowth pass, and on the
bench plan 61 plants with a planting date of 2026-04-15 appeared on that day (a 150-250 MB
step at the same date from two start dates). With the content repeating, 1,621 regrowth
passes changed nothing: 1.10 MB a cycle against 1.20 with no upload at all.

### PF-E3D-40

- **Rule:** Do not tune Qt 6.12's SSAO for a picture size through `aoDistance`: its samples lie `0.4 x aoDistance` pixels out and fall off over `0.4 x aoDistance` centimetres, so the ratio that decides how much open ground occludes depends only on how much world a pixel covers. A softness per height fixes a far camera's mean but not its band below about 800 px, and on a near camera a small picture already occludes open ground as much as its save or more: judge any per-size AO rule on a near and a far camera, clear and under cloud.
- **Pinned by:** `tests/integration/test_directors_cut_render.py::test_a_small_pane_has_its_1080p_saves_occlusion`; `tests/integration/test_directors_cut_render.py::test_the_panes_occlusion_is_measured_against_its_1080p_save`
- **Source:** #831; ADR-072 addendum "the pane's occlusion by picture height"
- **Status:** standing
- **Legacy:** none (new entry)

### PF-E3D-41

- **Rule:** Never chain `.bits()` / `.constBits()` onto a temporary `QImage` (`convertToFormat`, `scaled`, `copy`, `toImage`): a `sip.voidptr` does not keep its owner alive, so CPython frees the image before `.asstring()` copies from the pointer. Bind the image to a name for as long as the pointer is read.
- **Pinned by:** `tests/unit/test_view3d_control_driver.py::test_the_driver_reads_a_1080p_photo_back_in_a_child_without_crashing`
- **Source:** #835, debug-verbose case study 303
- **Status:** standing
- **Legacy:** none (new entry)

Symptom: the render-tier driver `view3d_control_driver.py` died with `0xC0000005` after the agent's 1080p photo was saved, and no `result.json` was written. The suspects were the new recording writer and the teardown order; `faulthandler` with a file showed the crash in the driver's own read-back, `np.frombuffer(image.convertToFormat(Format_RGB888).constBits().asstring(n))`, reproducible offscreen with no GPU. Fix: the driver reads through `quick3d.offscreen.image_rgba`, which binds the converted image first. When a render child dies natively, enable `faulthandler` before theorising about the engine.

### PF-E3D-42

- **Rule:** A real fullscreen resize can have a matching render target by the first grab. Accept an immediate frame only when its dimensions and probe agree with the new window, or accept a stale-target refusal. Force a stale target with a paint-blocking scenario when testing refusal itself.
- **Pinned by:** `tests/integration/test_quick3d_lifecycle.py::test_after_wait_ready_the_frame_has_the_windows_new_size`; `tests/integration/test_quick3d_lifecycle.py::test_at_125_percent_a_pane_one_pixel_wider_does_not_get_its_old_frame`
- **Source:** PR #1178, debug-verbose case study 306.
- **Status:** standing
- **Legacy:** the fullscreen test inferred a stale target from the window size change.

### PF-E3D-43

- **Rule:** Never destroy or reparent a `QWindowContainer` while it still owns a `QQuickView` you intend to reuse: detach the window first (`view.hide(); view.setParent(None)`), then hide the container, call `deleteLater()` and flush its `DeferredDelete` with `QCoreApplication.sendPostedEvents`; never `container.setParent(None)` or `sip.delete` on it, or Windows dies with an access violation (`0xC0000005`). Pin the real host's unseen/embedded transitions in a subprocess test, not on a fake host.
- **Pinned by:** `tests/ui/test_quick3d_host.py::test_the_host_switches_between_unseen_and_embedded_without_dying`
- **Source:** #1271; ADR-072 addendum (#1271); debug-verbose case study 319
- **Status:** standing
- **Legacy:** none (new entry)

Symptom: handing an embedded `Quick3DHost` over to unseen presentation (`container() -> show_unseen()`) and closing it crashed the child with a Windows access violation; the fake host in the workspace tests only swapped a plain widget. `QWindowContainer` owns the embedded window, so `container.setParent(None)`, `sip.delete(container)` and a pending `DeferredDelete` left the reused view dangling. Fix: detach the view before retiring the container, flush the deferred deletion synchronously, and prove both transition orders through `close()` in a subprocess on the real host (exit 0); the old sequence fails with exit -1073741819.

### PF-E3D-44

- **Rule:** A 2D fill-pattern transform reaches 3D through one sampling contract: the ground bake paints with the raw brush transform and forwards it to every styled textured path (`PathStylePaint`), a fill cap or patterned surface uses the effective `mesh_fill_transform` in the record's UV frame (a circle's `Paint.rotation_deg` about `paint_origin` folded in), Qt's `Texture` UV mapping uses `rotationUV=-angle`, `scaleUV=1/scale`, `positionU/V`, and the custom fill shaders apply the same formula to `UV0` via `uFillTransform`. Only the procedural deck/raked-sand relief also re-keys geometry, through the build-only `params["surface_fill_transform"]` (rotate rings by `R(-angle)`, scale spacing, shift phase by `R(-angle)*offset`, clip transformed strips to the footprint, snap to true edges, keep partial deck bands, add a raised sub-deck cap, clamp raked rows by half-width). A transform-only edit is material data (`SceneDiff(material=...)`) with no geometry rebuild or picture upload for every other shape; sanitise non-finite values to identity before they reach a shader.
- **Pinned by:** `tests/unit/test_fill_transform.py::test_texture_mapping_reproduces_the_canvas_sampling_formula`; `tests/integration/test_scene3d_fill_phase.py::test_a_pattern_transform_reaches_the_bake_and_the_cap_mapping`; `tests/unit/test_scene3d_l4_surfaces.py::test_a_wooden_terrace_relief_follows_the_fill_transform`; `tests/unit/test_scene3d_l4_surfaces.py::test_transformed_deck_relief_stays_inside_and_closes_a_raised_floor`; `tests/unit/test_scene3d_l4_surfaces.py::test_transformed_raked_sand_ridges_stay_inside_the_court`; `tests/integration/test_scene3d_ground_bake.py::TestParityOfPaths`; `tests/integration/test_scene3d_snapshot.py::TestFillTransformAndRaisedBedFrame`
- **Source:** #1320; ADR-071 addendum; debug-verbose case study 333
- **Status:** standing
- **Legacy:** none (new entry)

The 2D brush composes `translate(offset) * rotate(angle) * scale(scale)`, so a point `p` samples `R(-angle) * (p - offset) / (scale * 256)`. The first 3D attempt either rotated the object (changing measurements) or sampled raw `UV0`; a circle's turn was doubly missing because its record footprint is a disc and the turn lives in `Paint.rotation_deg`. Testing the texture mapping alone is insufficient: the integration gate compares sampled cap pixels with the baked 2D picture under angle, scale and offset. The 3D review of #1326 found three paths that silently ignored it: `_deck`/`_raked_sand` built fixed-orientation relief from raw outlines, the ground bake's styled `PathStylePaint` omitted its `fill_transform`, and only the primary texture/shader path was tested. A transform check must cover every item kind, surface pattern and ground-bake painter, not only the main material path. Round 2: 3D-007/3D-008 left raised-deck holes (10.5 cm offset slot, perimeter sawtooth) and 0.70-1.34 cm raked overhang; clip strips to the footprint, snap to edges, keep partial deck bands, add a sub-deck cap and clamp raked rows by half-width.

### PF-E3D-45

- **Rule:** A raised bed's soil fill and frame material are two independent facts: `fill_pattern`/`fill_color`/`fill_transform` is the 3D soil (`fill_texture` cap on the matte `soil` surface, specular 0.0, default `SOIL` for new beds), while `metadata["raised_bed_frame_material"]` selects the frame (absent/`null` = wood). Architectural walls use the material's own baked palette colour, never tinted by the soil colour. Migrate a legacy frame-named fill pattern to that frame key plus `SOIL`, resetting a frame-coloured fill (within 32 RGB of the baked entry) to default soil `#8b5a2b` and keeping a soil tone; when saving a new unset-frame bed whose soil pattern is frame-named write an explicit `null` marker so reload does not migrate it.
- **Pinned by:** `tests/integration/test_raised_bed_frame_and_soil.py`; `tests/unit/test_raised_bed_frame.py`; `tests/unit/test_scene3d_materials_and_built_polish.py`
- **Source:** #1322; ADR-065 addendum; debug-verbose case study 333
- **Status:** standing
- **Legacy:** none (new entry)

Before #1322 `RAISED_BED_FILL_FRAMES` chose the frame from the 2D fill pattern (#957) and the soil kept a palette brown, so a raised bed's texture/colour edits had no 3D effect and the bed read as a uniform brown box. The first #1322 cut then reused `fill_color` for both the soil and the architectural walls, which turned stone/concrete walls brown and modern-garden's Corten beds into rust boxes; the soil cap also omitted `surface="soil"` and flashed a grazing-specular sheen. The baked frame palette, untinted walls, matte soil surface and frame-colour migration rule keep the two facts independent. A naive migration that treats every `CORTEN`/`STONE` fill as a frame would silently change a new wooden-frame bed whose user chose that texture for soil on reload; the explicit `null` marker keeps the two spellings distinct without changing ordinary files.
