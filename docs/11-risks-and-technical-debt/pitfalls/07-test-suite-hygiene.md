# Pitfalls: test-suite hygiene and isolation

One entry per lesson, each under its permanent `PF-<AREA>-<NN>` ID. Each entry gives its rule, the test that pins it, its sources and its status. Index: [§11.4](../README.md#114-known-development-pitfalls).

### PF-TST-42

- **Rule:** A `Windows fatal exception: stack overflow` that kills an xdist worker inside a test's MCP client thread (`httpcore` `is_socket_readable`, reached from the `_drive` thread of `tests/integration/test_agent_api_writes.py`) is recorded as an unexplained, non-reproducing crash, not fixed by guesswork: measure it on `master` first (PF-TST-40), and change no product or test code until a run reproduces it.
- **Pinned by:** none — seen once and not reproduced; the evidence is the measured runs below.
- **Source:** #812 senior-review round 3 (`pytest tests/ -k agent -n 4` crashed two workers: `test_agent_api_writes.py::test_arrange_object_bring_to_front_end_to_end` and `test_bed_membership_reconciliation.py::...::test_an_agent_vertex_write_relinks_a_bed_in_one_step`; both pass alone).
- **Status:** standing
- **Legacy:** none (new entry)

The check: `pytest tests/ -k agent -n 4 -p no:cacheprovider` three times on `origin/master` (1033 passed, 3 skipped each) and three times on the branch (1107 passed, 3 skipped each), alternating, on a machine shared with other agents (73, 73, 71, 72, 69 and 69 running `python` processes at the start of the six runs). Result: 0 crashed workers, 0 `fatal exception` lines and 0 failures on master (0/3), and the same on the branch (0/3); the runs took 165, 88 and 76 s on master and 200, 139 and 145 s on the branch, so the branch's extra 74 tests cost time but showed no crash. Three runs on each side cannot tell a rare flake from none: the crash is neither shown to belong to the branch nor shown to predate it. The two crashed tests are unchanged by the branch (their client thread is a plain `threading.Thread(...).start()`: non-daemon, never joined, with `asyncio.run` of an `anyio` task group inside); the cause is unknown. A stack overflow in a thread points at the thread's own C stack rather than at Python's recursion limit, but that is a reading, not a measurement. If it recurs: keep the worker's `faulthandler` dump, rerun the two tests alone and with `-n 4` on `master`, and try `threading.stack_size()` on the client threads as an experiment before any fix.

### PF-TST-41

- **Rule:** A UI test file builds one `GardenPlannerApp`; a per-assertion app amplifies teardown heap faults.
- **Pinned by:** `tests/ui/test_language_menu.py`
- **Source:** #553/#666
- **Status:** standing
- **Legacy:** none

Branch 3/5 on the trio, master 0/10, one window 0/6; full-suite crashes were preview mode's armed 50ms timer and a window per assertion (PF-TST-14). Never hide it with a scheduler marker (PF-TST-40).

### PF-TST-40

- **Rule:** A parallel test that passes alone and fails under load is not fixed by a scheduler marker or a lock without measuring it on `master` first. `xdist_group` is inert under `--dist worksteal`; the MP4 `4_mf` flake is a Qt 6.12/Media Foundation defect that survived a cross-process lock and a pre-stop drain. Record it as a known flake and leave the product tests unmodified.
- **Pinned by:** none — a known Qt 6.12/Media Foundation flake; the evidence is the measured runs in PR #981 and the same report in PR #980.
- **Source:** #981 senior-review round 4
- **Status:** standing
- **Legacy:** none (new entry)

The first fix was `pytest.mark.xdist_group("mp4-muxer")`, which is inert under the project's scheduler: a targeted `-n 4 --dist worksteal` run spread the file over every worker and reproduced the error. A cross-process file lock then serialised the encodes and the error still appeared (2/8 runs), as did a 100 ms drain before `finish()`. Running the same file from `master` without either change failed 1/4, which is the proof that the flake predates this branch. The branch therefore carries no video-test change; the flake stays visible in the parallel suite and is reported, not hidden.

### PF-TST-01

- **Rule:** A GUI-responsiveness test holds the real worker in flight with an Event and counts heartbeat ticks only while it runs on another thread, so the count cannot depend on compute duration.
- **Pinned by:** `tests/integration/test_sun_mismatch.py::test_explicit_worker_keeps_gui_responsive`
- **Source:** #490
- **Status:** standing
- **Legacy:** b1faaa9 README L101

- **Hold a worker in flight when proving GUI responsiveness** (PR #490): the
  sun-mismatch heartbeat test failed on CI with two ticks instead of three while
  three other full CI runs and the local suite passed. Tagged worker/timer traces
  showed that the count depended on compute duration and included post-completion
  ticks. The test now holds the real computation with an Event, requires three
  heartbeat ticks while the worker is running/pending on a different thread, then
  releases it and validates the real result. Failure cleanup always releases the
  worker; the timer interval and result timeout are unchanged. Pinned by
  `tests/integration/test_sun_mismatch.py::test_explicit_worker_keeps_gui_responsive`;
  a synchronous-worker mutation was observed failing its thread assertion.

### PF-TST-02

- **Rule:** A within-day simulation test sets the time of day as well as the date, such as noon via `set_time_of_day`, rather than inheriting the host clock, changing clock semantics or relaxing timeouts.
- **Pinned by:** none — the body names no test as a guard; the noon setting it describes lives in the sun-mismatch test setup, which applies the rule rather than failing when it is broken.
- **Source:** none recorded
- **Status:** standing
- **Legacy:** b1faaa9 README L146

- **Within-day simulation tests must fix time as well as date** (ADR-053): the
  sun-mismatch workflow set the date, retained 23:49 from the host, then added an
  hour. Correct next-day invalidation contradicted its `ready` assertion. Tagged
  datetime/caller tracing reproduced the same failure alone. Set the fixture to
  noon with `set_time_of_day`; retain worker, cache and date-invalidation checks.
  Do not change production clock semantics or relax timeouts to fix the fixture.

### PF-TST-03

- **Rule:** Every concrete placeable graphics item, `TextItem` included, round-trips through the `ProjectManager` serializer with exact dictionary equality, checked by one matrix over every item class.
- **Pinned by:** `tests/integration/test_item_roundtrip_matrix.py`
- **Source:** #394
- **Status:** standing
- **Legacy:** b1faaa9 README L181

- **Every placeable graphics item must be covered by serializer round-trip matrix tests.** (Issue #394, AUD-001, AUD-017, TD-010, TD-019): Free-text annotations (`TextItem`) were serializable on the clipboard since v1.1 but completely missing from `ProjectManager._serialize_item_core` and `_deserialize_item_core`. Saving a plan containing text annotations silently dropped them. Unit tests tested persistence for common shapes but lacked an exhaustive matrix across all concrete placeable item types. Fix: `TextItem` is serialized natively under `type: "text"` with font, color, content, and position attributes. A comprehensive round-trip matrix test (`tests/integration/test_item_roundtrip_matrix.py`) verifies exact dictionary equality and round-trip fidelity across every concrete placeable item in the application.

### PF-TST-04

- **Rule:** Pytest tears fixtures down in reverse setup order, so an ordering-sensitive teardown declares its dependencies such as `qtbot` explicitly, and a mechanism is verified before it is documented.
- **Pinned by:** none — the body names no test as a pin; its guard is an autouse fixture in `tests/integration/conftest.py`, and the two test files it names are cited only as outside that guard's reach.
- **Source:** #366
- **Status:** standing; narrative in [archive/12-incident-narratives.md](../archive/12-incident-narratives.md#archive-l184-a-cleanup-fixture-that-runs-in-the-wrong-order-is-not-a-cleanup--and-a-plausible-mechanism-is-not-a-mechanism)
- **Legacy:** b1faaa9 README L184

### PF-TST-05

- **Rule:** A test that could reach a real external CLI stubs `shutil.which` for the whole module, so its default is no CLI rather than whatever happens to be installed on the developer's machine.
- **Pinned by:** none — the body names no test file; the remedy is an autouse module fixture that stubs `shutil.which`, which applies the rule rather than failing when it is broken.
- **Source:** #366
- **Status:** standing
- **Legacy:** b1faaa9 README L196

- **Tests that probe third-party binaries must never run them against the developer's real user environment.** (Issue #366): a unit test called `detect_clients()`, which executed `opencode mcp add --global` and modified the developer's own `~/.config/opencode/opencode.jsonc`. `shutil.which` finds those CLIs on a machine that has them, so "no CLI" is not the default a test gets. The fix is an **autouse fixture that stubs `shutil.which` for the whole module**, so the default is "no CLI" rather than "whatever happens to be installed here" — and the scar is worth more than the fix, because the same test produced the single most useful finding in the change: OpenCode's real container key is `mcp.servers`, not the `mcp` its published schema implies (`additionalProperties: {}`, which says nothing). The developer's config was restored.

### PF-TST-06

- **Rule:** Tests never call `QSettings.setDefaultFormat()` or `setPath()`, process-global statics Qt never reverts; they redirect the `create_qsettings` factory with `monkeypatch` instead.
- **Pinned by:** `tests/unit/test_settings_chokepoint.py`
- **Source:** #285
- **Status:** standing
- **Legacy:** b1faaa9 README L366

- **`QSettings.setDefaultFormat()` / `setPath()` are process-global statics Qt never reverts — never call them from a test** (test-suite isolation): a test fixture in `tests/unit/test_ui_state.py` redirected `UiStateStore`'s settings to a temp INI file by calling `QSettings.setDefaultFormat(IniFormat)` + `QSettings.setPath(IniFormat, UserScope, tmp_path)`. Those are **static, process-wide** and are *not* auto-reverted (the `monkeypatch` arg was declared but unused). After that unit test ran (~⅔ through the suite), the global default format pointed at a `tmp_path` pytest had since deleted, so **every** `QSettings`/`AppSettings` constructed *later in the session* — the `get_settings()` singleton behind the snap-toggle handlers and the welcome dialog — wrote to a dead path and every getter fell back to its coded default. Symptom: 6 settings-persistence tests (`test_anchor_snap`, `test_nearest_snap_workflow`, `test_perpendicular_snap`, `test_tangent_snap`, `test_welcome_dialog`) **fail only in the full run, pass in isolation, and CI stays green** (different collection order/platform dodges the poison). The uniform tell: every failing getter returns exactly the *default* value, i.e. the setter write never persisted. Fix: isolate by `monkeypatch.setattr("open_garden_planner.app.settings.create_qsettings", <factory returning QSettings(ini_path, IniFormat)>)` (auto-reverts, touches no global state) — never the global statics. *(Recipe updated by #285: `ui_state.py` no longer has a `QSettings` name to patch, and `tests/unit/test_settings_chokepoint.py` forbids re-adding one — there is now a single factory to redirect, which is what `tests/unit/test_ui_state.py` does.)* Defensive backstop in [`tests/conftest.py`](../../../tests/conftest.py): the session `isolate_qsettings` fixture now captures `QSettings.defaultFormat()` and restores it at teardown (a tripwire for a future `setDefaultFormat` leak — it does **not** cover a `setPath`-only leak), and a function-scoped autouse `_reset_app_settings` clears the `cofade_test` store + nulls the `_settings_instance` singleton around every test so per-test value pollution can't accumulate either. Lesson: a green CI does not prove the local full suite is clean; a "passes alone, fails together" failure whose actual value is always the default is almost always shared global/singleton state, not the code under test. The deeper smell this entry flagged as a follow-up — `UiStateStore` and `AppSettings` each constructing their own store inline, so there was no single chokepoint to isolate — **is fixed (#285 / ADR-041)**: `app/settings.create_qsettings()` is that shared factory, and one fixture now isolates everything. The `defaultFormat()` capture in `isolate_qsettings` was also upgraded from a silent repair to a real tripwire (it restores, then asserts) — a backstop that quietly fixes the damage reports nothing.

### PF-TST-07

- **Rule:** A full-app test that outlives the 500 ms startup timer silences the modal Welcome dialog, whose `exec()` otherwise blocks pytest-qt forever behind an empty log.
- **Pinned by:** `tests/conftest.py::_silence_welcome_dialog`
- **Source:** #279
- **Status:** standing
- **Legacy:** b1faaa9 README L377

- **A full-app integration test that outlives ~500 ms must silence the startup Welcome dialog — its modal `exec()` blocks pytest-qt forever** (#279 test-infra finding): `GardenPlannerApp` arms `QTimer.singleShot(500, self._startup_sequence)`, which — with `show_welcome_on_startup` enabled, the default on dev machines — opens the **modal** `WelcomeDialog` via `dialog.exec()`. Headless nobody closes it, so the first event processing after the timer fires (typically pytest-qt's `_process_events` between/after tests) parks the session inside the modal event loop forever — and because pytest's output is block-buffered, the log stays EMPTY, so the hang masquerades as a collection freeze. Existing app-boot tests never hit it because they finish inside the 500 ms window; the #279 theme-switch tests (pixel scans + two full restyles) were the first to outlive it. Fix pattern (`tests/integration/test_icon_system.py::_make_app`): `monkeypatch.setattr(GardenPlannerApp, "_show_welcome_dialog", lambda self: None)` before construction, alongside the established `QMessageBox.question` → Discard patch. Diagnosis tool that found it: `pytest -o faulthandler_timeout=40` dumps every thread's stack at the hang moment — reach for it whenever a Qt test "hangs with no output." Re-hit on 2026-08-17 (Package 3a): the fix had been applied per file, and only three of 34 app-building test files carried it, so a full `pytest tests/` run stalled for 18 minutes inside `tests/integration/test_trellis.py`. The stall showed only as an old log modification time. The fix now lives in `tests/conftest.py::_silence_welcome_dialog`.

### PF-TST-08

- **Rule:** Every settings store, `UiStateStore` included, takes its backend from `app/settings.create_qsettings()`, because a store that bypasses the chokepoint also bypasses the test isolation built on it.
- **Pinned by:** `tests/integration/test_settings_isolation.py`
- **Source:** #283, #285
- **Status:** standing
- **Legacy:** b1faaa9 README L385

- **`UiStateStore` builds its own `QSettings`, so it escapes the conftest isolation — full-app tests read *and overwrite* the developer's real window state** (#283 test-infra finding — **Closed (#285)**): `tests/conftest.py::isolate_qsettings` redirects `AppSettings` only, but `app/ui_state.py` constructs `QSettings("cofade", "Open Garden Planner")` directly. Every `GardenPlannerApp()` in a test therefore restored whatever geometry and toolbar layout the developer's own app last saved — and wrote it back at teardown, because pytest-qt closes registered widgets and `closeEvent` → `_save_ui_state()` persists. Symptom while writing #283's regression tests: a toolbar-visibility assertion passed under pristine settings and failed locally with the *fix applied*, purely because an earlier experiment had left a different toolbar layout in the real store — an hour lost to "the fix doesn't work" when the test harness was the variable. First patched by an autouse `_isolate_ui_state` fixture pointing `ui_state.QSettings` at the test key; local runs then also matched CI, where the store is always pristine (so `_geometry_restored` is False and the window maximizes). Lesson: a store that bypasses the settings chokepoint also bypasses the test isolation built on it. **Closed by #285 / ADR-041**, which made the tourniquet unnecessary rather than permanent: `app/settings.create_qsettings()` is the only place that constructs — or even names — a settings store, `UiStateStore` takes its backend from there, `_isolate_ui_state` is deleted, and `tests/conftest.py` redirects the whole app by rebinding two module names *at its own import time*. **The mechanism is specified once, in §8.8 — read it there, and change it there.** Do not re-derive it in this entry: three earlier attempts to summarise it here, in ADR-041 and in `CLAUDE.md` each drifted out of sync with the code within one commit, which is how reviews 2, 3 and 4 all found a doc/code mismatch. What belongs here is the evidence: reverting the chokepoint makes `tests/integration/test_settings_isolation.py` fail with exactly 3 reads + 3 writes to the real key, and hashing the real store's 29 values around a 47-test full-app file leaves them byte-identical.

### PF-TST-09

- **Rule:** Isolating one store is not isolating the process, so every place the app touches (`get_app_data_dir`, `QStandardPaths`, `Path.home()`, the temp directory) is redirected in each process running it.
- **Pinned by:** `tests/integration/test_app_data_isolation.py`
- **Source:** #285
- **Status:** standing; narrative in [archive/12-incident-narratives.md](../archive/12-incident-narratives.md#archive-l387-the-test-suite-wrote-into-the-developers-real-plant-library--isolating-one-store-is-not-isolating-the-process)
- **Legacy:** b1faaa9 README L387

### PF-TST-10

- **Rule:** A 'nobody may use X' gate walks the AST and matches the name binding rather than a regex over uses, and every detector has a positive control fed the exact escape it exists to catch.
- **Pinned by:** `tests/unit/test_settings_chokepoint.py`
- **Source:** #285
- **Status:** standing
- **Legacy:** b1faaa9 README L396

- **A "nobody may use X" gate belongs in the AST, not in a regex — and it must be falsified twice** (#285, gate-design lesson): `test_settings_chokepoint.py` started as a line-anchored regex for `QSettings\s*\(`. Falsifying it by restoring the pre-#285 code as `from PyQt6.QtCore import QSettings as _Q` … `_Q("cofade", …)` — a two-line edit anyone could make while "just fixing an import cycle" — sailed through, so an **import** pattern was added. A senior review then broke *that* in one experiment: `from PyQt6.QtCore import (\n    QSettings as _Q,\n)` names the class on a line with no `import` keyword, so both regexes passed and only the behavioural test caught the bug. Rewritten as an `ast` walk over `Import`/`ImportFrom`/`Name`/`Attribute`, all spellings collapse into one check — and the same walk cheaply expresses a rule no regex could ("no `create_qsettings()` call that is evaluated at import time", distinguishing a function *body* from a decorator or default argument). Lessons for every textual gate in this repo (QSS colors, icon conformance, texture tileability): match the **name binding**, not just the use, because you cannot use what you have not first named; prefer the AST when the language has one; give every detector a **positive control** fed the exact escape it exists to catch, since a detector that stops matching anything reads as a green gate forever; and treat "my falsification passed" as one data point, not proof — the second reviewer found the second hole in one try.

### PF-TST-11

- **Rule:** The Welcome dialog is silenced session-wide by a class patch in `tests/conftest.py`, not per file or by a settings write alone, and a QSettings key other live instances share is never `clear()`ed.
- **Pinned by:** none — the body names the hang site `tests/integration/test_trellis.py` and remedy fixtures in `tests/conftest.py`, including a black-hole tripwire, and none of these is a test.
- **Source:** none recorded
- **Status:** standing
- **Legacy:** b1faaa9 README L402

- **One sanctioned exception (PR #584):** `_silence_welcome_dialog` yields the real method, and `tests/integration/test_startup_welcome.py` puts it back for its own tests, with `WelcomeDialog.exec` made non-blocking and any other modal (a Python-level `exec`, a static `QMessageBox` helper) failing the test. That is not a violation of this entry; without it nothing pins the startup dialog (PF-TST-27).

- **The Welcome-dialog hang above was re-hit on 2026-08-17 (Package 3a) — because its fix was per-file, and only three of 34 app-building test files had it.** A full `pytest tests/` run stalled silently for 18 minutes inside `tests/integration/test_trellis.py` (2nd test), noticed only because the log's **modification time** was old — the tail looked like normal progress. A first write-up of this incident misfiled it as an unsolved "leaked slot" hang and reached for `pytest-timeout` as the fix; the senior review's stack dump (`application.py` → `dialog.exec()` inside pytest-qt's teardown `processEvents()`) pointed straight back at the entry above, which nobody had grepped for "Welcome" first — an institutional-memory failure committed inside a documentation commit. **Fix (structural):** `tests/conftest.py::_silence_welcome_dialog` — a **session**-scoped autouse fixture that replaces `GardenPlannerApp._show_welcome_dialog` with a no-op for the whole run (the class-level patch three files had applied per file), plus `_disable_welcome_dialog`, a per-test store write of `KEY_SHOW_WELCOME=False`. The class patch is the load-bearing one: a store-only guard was tried first and *lost a race once in a full run* — the read returned the default inside a `qtbot.wait` although both a conftest and a module fixture had written `False` before the app was built (`test_idle_scene_quiescence.py`, 2026-08-17). **The mechanism was then pinned down with two 15-line probes, and it is a second, independent pitfall (Windows registry backend):** a `QSettings` that has called `clear()` deletes its registry key **when it is destroyed** (`deleteWriteHandleOnExit`), and **every store built between that `clear()` and that destruction becomes a "black hole" — its writes vanish and its reads return defaults** (probe: `t.clear()`; build `s`; `s.setValue("x", 1)` reads 1; `del t` → `s.value("x")` reads the default and further writes are lost). **And the clearing instance was in ANOTHER PROCESS.** The test key was a fixed name (`cofade_test / Open Garden Planner Test`), so a second pytest run on the same machine — here the senior-reviewer agent running the suite in its worktree while the main battery ran — shared it, and every one of *its* per-test `clear()`s deleted the key under *this* process's live singleton. Decisive experiment: the same three files produce black holes on every run with a deliberately concurrent pytest process, and pass 3/3 under the same concurrency with the fix below. It also explains why the failures moved between tests and runs, and why "passes alone" told nothing. **Fix (three layers, all in `tests/conftest.py`):** (1) **per-process test key** — `TEST_APPLICATION = f"Open Garden Planner Test {os.getpid()}"`, so concurrent suites cannot see each other's key (the session-end `clear()` removes this process's key; a crashed run leaves an orphan `… Test <pid>` under `HKCU\Software\cofade_test`, harmless); (2) `_reset_app_settings` wipes per key (`remove(key)` for `allKeys()`, then `sync()`) instead of `clear()` — defence in depth against the same mechanism inside one process; (3) a **tripwire** at teardown that probes the live singleton and fails the test with "settings singleton is a BLACK HOLE …" if it is dead — the next such incident is a diagnosis, not a mystery. Rules: **never `clear()` a QSettings key that other live instances (in any process) share — `remove()` keys instead; and never assume a settings-based test guard is airtight when a concurrent process can exist (the senior-reviewer worktree runs the suite while you do).** `pytest-timeout` (MIT, dev dependency; `[tool.pytest.ini_options] timeout = 180`) stays — as a guard against *unknown* hangs, not as the fix for this one: on Linux/CI the signal method fails just the hung test; on Windows the thread method dumps every thread's stack and aborts the run, which names the culprit. **Lessons:** (1) before writing a new §11.4 entry, grep §11.4 for the symptom's nouns — this file is only institutional memory if it is read; (2) a hang guard is worth having, but never ship a detector for a landmine you know how to defuse without also defusing it; (3) when waiting on a long run, watch the log's **age**, not its tail (`stat -c %Y` vs `date +%s`); if it stalls, kill it, run the stalled file alone, then after its collection-order predecessors — or use `-o faulthandler_timeout=40` as the "silence the startup Welcome dialog" entry above prescribes.

### PF-TST-12

- **Rule:** A determinism gate on a compressed binary artifact such as a PNG compares decoded pixels, never file bytes, because different zlib builds can encode identical pixels to different bytes.
- **Pinned by:** none — the body names only the texture generator's `--check` mode, which is a script, and no test.
- **Source:** #309
- **Status:** standing
- **Legacy:** b1faaa9 README L406

- **A "byte-deterministic" PNG gate is a zlib gate in disguise — compare decoded pixels, never file bytes** (Package 3b #309, 2026-08-18): the plan called for a byte-exact `--check` on the regenerated textures. PNG is lossless, but the deflate stream is produced by whatever zlib Pillow's wheel bundles (zlib vs zlib-ng, per platform and release) — the Windows dev machine and the Linux CI runner can encode *identical pixels* to *different bytes*, so a byte gate flaps between environments or forces a Pillow pin. Fix: `--check` decodes the committed PNG and compares arrays; regeneration rewrites a file only when its pixels change (otherwise every cross-platform run would produce a spurious diff). Same reasoning applies to any binary artifact with a compressor in the encode path (PNG, zip, gzip'd fixtures): the art is the pixels; the bytes are the tool's. The SVG generators are unaffected — they emit text.

### PF-TST-13

- **Rule:** A hidden texture wrap seam is located by measuring the per-column difference between row 0 and row 255, not by theorising about the layout, because the metric already knows where the seam is.
- **Pinned by:** none — the body names no test; it describes a measurement method for locating a texture seam.
- **Source:** #309
- **Status:** pointer → [debug-verbose: Case study: regenerated wood texture fails the seam gate in y — the "obvious" layout theories were wrong; one primitive default was the bug (Package 3b #309, fixed 2026-08-18)](../../../.claude/skills/debug-verbose/references/059-case-study-regenerated-wood-texture-fails-the-seam-gate-in-y-the-obvious-layout-theor.md#case-study-regenerated-wood-texture-fails-the-seam-gate-in-y--the-obvious-layout-theories-were-wrong-one-primitive-default-was-the-bug-package-3b-309-fixed-2026-08-18)
- **Legacy:** b1faaa9 README L408

Held in [debug-verbose: Case study: regenerated wood texture fails the seam gate in y — the "obvious" layout theories were wrong; one primitive default was the bug (Package 3b #309, fixed 2026-08-18)](../../../.claude/skills/debug-verbose/references/059-case-study-regenerated-wood-texture-fails-the-seam-gate-in-y-the-obvious-layout-theor.md#case-study-regenerated-wood-texture-fails-the-seam-gate-in-y--the-obvious-layout-theories-were-wrong-one-primitive-default-was-the-bug-package-3b-309-fixed-2026-08-18). The entry keeps the rule and its pin; the account is in the link.

### PF-TST-14

- **Rule:** A `QTimer` in a widget takes the widget as parent, a debounced action stops its own timer when it runs, and a timer whose slot can open a modal is stopped in `done()` or `closeEvent`.
- **Pinned by:** `tests/unit/test_plant_search_dialog_timer.py`
- **Source:** #210, #310
- **Status:** standing
- **Legacy:** b1faaa9 README L410

- **A debounce `QTimer` armed by a test outlives the test — and a timer slot that can open a modal `QMessageBox` becomes a heap-corruption crash in whatever test runs 500 ms later** (Package 3c #310, 2026-08-18): `PlantSearchDialog` created its debounce timer as `QTimer()` (no parent). Every test that typed into `search_input` armed it, called `_perform_search()` synchronously, and finished well inside 500 ms — leaving the timer ARMED (a file-logged probe over the full battery counted 17 such calls, all with `timer.isActive() == True`). Two mechanisms are consistent with what was observed, and the run that crashed predates the probe, so the exact liveness state at fire time is not known: (a) the dialog's Python object had been collected → the C++ dialog deleted → the *unparented* timer (Python-owned, still referenced through the signal connection) fired into a dead widget; or (b) the dialog was still alive (its own `timeout → bound method` connection forms a reference cycle that only a later GC breaks) and the slot opened a modal `QMessageBox.warning(self)` in the middle of another test's `processEvents`, whose nested loop then processed the deferred deletion of that very dialog under the modal's feet. Either way the symptom was `Windows fatal exception: code 0xc0000374` in `test_plant_sprite_rendering.py`, a file that has nothing to do with plant search, and it had never fired before because the timing landed in harmless places until two new test files shifted the schedule. Fix, three legs, covering both mechanisms: `QTimer(self)` (lifetime bound to the widget — closes (a)), `done()` stops it (a pending debounced action must be settled before the dialog goes — the #210 flush rule), and **`_perform_search()` itself stops it first** (a search that runs NOW must not run again 500 ms later — this is what closes (b), and it is why the first fix round with parenting alone still aborted). Pinned by `tests/unit/test_plant_search_dialog_timer.py`. Rules: any `QTimer` created in a widget takes that widget as parent; a debounced action settles its own timer when it runs; any timer slot that can open a modal or touch child widgets is stopped in `done()`/`closeEvent`. Diagnostic tell: the crash's stack ends in a widget method under `pytestqt/plugin.py … _process_events` during the SETUP or CALL of an unrelated test — read the crashing FRAME, not the test name; the culprit is whichever earlier test left a timer or thread alive; log the probe to a file, pytest capture dies with the process (playbook row 37).

### PF-TST-15

- **Rule:** Top-level JavaScript `let` bindings never land on `window`, so a readiness probe evaluates them in page scope (`typeof map !== 'undefined'`) or calls a status function the page exposes on `window`.
- **Pinned by:** none — the body names no test; it describes how a live-harness probe should read page state.
- **Source:** #346
- **Status:** standing
- **Legacy:** b1faaa9 README L424

- **JavaScript `let` declarations never land on `window` — verification JS that reads `window.map`/`window.bridge` from a page written with top-level `let` returns `undefined` forever, even when the page state is perfectly healthy** (#346 live harness, 2026-09-01): the picker page (and the spike before it) declares `let map`, `let bridge`, `let drawingRectangle`. Polling `runJavaScript("window.map")` is therefore a blind probe — it reports "not ready" while the map is on screen. Use `runJavaScript("typeof map !== 'undefined' && map && ...")` (page-scope evaluation), or expose a dedicated status function on `window` from the page itself.

### PF-TST-16

- **Rule:** A Qt test covers a timer handler by emitting the timer's `timeout` signal directly, never by starting a widget-owned short-interval timer inside a `qtbot.waitUntil` poll.
- **Pinned by:** none — the body names no test as a pin; `TestMinimapIdleQuiescence` is cited only as the unrelated crash site.
- **Source:** #346
- **Status:** standing
- **Legacy:** b1faaa9 README L428

- **A real short-interval `QTimer` racing pytest-qt's `waitUntil` loop segfaults the linux-offscreen suite — drive timer-handler coverage by emitting the signal instead** (#346 finalization, 2026-09-01): three capture tests set the dialog's 20 s watchdog to a 10 ms interval and `start()`ed it inside a `qtbot.waitUntil(...)` poll of the handler's side effect. Local Windows was green; the windows-differ linux-offscreen CI run aborted with `Fatal Python error: Segmentation fault` — always inside `TestMinimapIdleQuiescence` (an *unrelated* file whose quiescence counting is a natural crash site for corruption planted earlier), at a different member test each run, at the same 66% suite position. Diagnosis recipe that pinned it: (1) trigger master's own CI via a throwaway probe branch (ruled out a runner-flake; master was green); (2) bisect across CI runs — disabling the two new test files → green; re-enabling the unit file → green; skipping all tests but collecting the file (`pytestmark = skip`) → green (collection-time imports innocent); halving the classes (skip ErrorMapping/Eea/RoundTrip/Bridge) → red; only ButtonLifecycle → green; only Success → green; only Cancel without watchdog tests → green. The three watchdog tests were the only red constellation — the combination of a real 10 ms single-shot racing the pytest-qt poll loop was the difference. Fix: emit the timer's signal directly (`dialog._capture_watchdog.timeout.emit()`) — identical handler coverage, zero timing races — and keep the real watchdog timing to the live E2E harness. Rules: never `setInterval(10)+start` a *widget-owned* timer inside a `waitUntil` in a Qt test — if the goal is handler logic, emit the signal; if the goal is real timing, use a live-session harness. Watch out when re-adding: pytest collects `*_test.py` module-level imports in alphabetical file order, so a new test file's *module imports* change nothing here — the poison was execution, not collection.

### PF-TST-17

- **Rule:** A page-side JavaScript guard that compares a value echoed from Python stringifies both operands or stores the value stringified, because a number never strictly equals its string form.
- **Pinned by:** `tests/integration/test_map_picker_capture.py::TestBridgeContract`
- **Source:** #346, #347
- **Status:** standing
- **Legacy:** b1faaa9 README L432

- **JS-side guards comparing a NUMBER token with its STRING form silently eat every capture report — the capture "times out" while every test is green** (#347 live manual test, 2026-09-02): the new capture choreography's page-side guards read `if (!captureState || captureState.token !== String(token)) return;`. Python calls `window.beginCaptureChrome(1)` — a JS **number** literal — so `captureState.token` was a number, `String(token)` a string, and `1 !== '1'` was **always true**. Every profile/frame readiness report died in the guard; Python's 20 s watchdog then popped "The capture timed out — check your network or the API key" while the map was perfectly healthy. All 109 automated tests were green because they drive the QtWebEngine-free bridge directly and never execute the page's JavaScript. The `TestBridgeContract` drift guard only greps function *names*. Fix: stringify at **storage** (`captureState = { token: String(token), … }`) so the echo comparison is string-vs-string; the drift guard now also pins `token: String(token)` in the HTML. Proof: `scripts/live_capture_harness.py` (real dialog + real map + real key) showed `js_result 'ok'` then silence; after the fix it shows the full profile → frame → stitch sequence completing. Rule: **any page-side guard that compares a value echoed from Python must stringify BOTH operands (or store stringified)** — Python hand-builds JS literals, and `1 !== '1'` is a silent always-false guard, exactly the failure shape that automated tests cannot see (same lesson as #346's live harness — the page's JavaScript is only exercised by a live run).

### PF-TST-18

- **Rule:** A performance test gates the median of repeated warmed samples and reports the sample list on failure, because one wall-clock sample on a shared runner cannot tell a scheduler spike from a regression.
- **Pinned by:** none — the body names no test file or function; the median-gated spatial-index test it describes applies the rule rather than guarding it.
- **Source:** #354
- **Status:** standing
- **Legacy:** b1faaa9 README L462

**A single wall-clock CI sample cannot distinguish a scheduler spike from a spatial-index regression (issue #354, 2026-09-24).** Symptom: one Python 3.11/Linux run measured 284.1 ms against a 250 ms hard limit while a parallel run and the complete local suite passed; the branch did not touch the spatial-index implementation. Repeating the old test unchanged would preserve the flake. The fix warms the path, records five rebuild and five query samples, and gates medians (200 ms build, 1 ms query) with the sample list in the failure message. Repeated local Python 3.12/Windows samples were about 15 ms median, and the historical 284 ms observation is retained as the calibration outlier. Lesson: performance tests should protect a sustained regression statistically, not assert that one shared runner owns a quiet CPU; report the distribution when the platform is noisy.

### PF-TST-19

- **Rule:** A green suite is evidence only about the paths it exercises, so a regression test reproduces the exposing condition, such as a preview over an existing item or a stop with a client attached.
- **Pinned by:** `tests/integration/test_tool_preview_z_order.py`; `tests/integration/test_agent_api_shutdown.py`
- **Source:** #373, #377, #378, #380
- **Status:** standing; narrative in [archive/12-incident-narratives.md](../archive/12-incident-narratives.md#archive-l630-the-four-bugs-a-manual-pass-found-that-a-green-suite-could-not-377-380-373)
- **Legacy:** b1faaa9 README L630 (legacy 11.4.2)

### PF-TST-20

- **Rule:** `qtbot.addWidget` only closes a widget, so a root-conftest autouse fixture `deleteLater()`s every top-level widget after each test and flushes `QEvent.Type.DeferredDelete` by name.
- **Pinned by:** none — the body names no test; the remedy is an autouse fixture in `tests/conftest.py`, and the test files it names are victims of the leak.
- **Source:** #509
- **Status:** standing; narrative in [archive/12-incident-narratives.md](../archive/12-incident-narratives.md#archive-l3322-qtbotaddwidget-closes-a-widget-and-closing-is-not-deleting)
- **Legacy:** b1faaa9 README L3322

### PF-TST-21

- **Rule:** A settings value tests rely on is written in the same fixture that wipes the store, never by a second fixture that merely depends on it, or for an instant an absent key reads the production default.
- **Pinned by:** none — the body names no test; the remedy and its tripwire live in `tests/conftest.py` fixtures, which are not tests.
- **Source:** #509
- **Status:** standing
- **Legacy:** b1faaa9 README L3360

- **Two autouse fixtures, one merely depending on the other, are an atomicity claim with
  no coverage** (issue #509, 18 October 2026). `tests/conftest.py` wiped every settings
  key in `_reset_app_settings` and wrote `KEY_AGENT_API_ENABLED = False` in a second
  fixture that merely *depended* on the first. Between the two there was a real instant
  in which the key did not exist at all, so a read returned the production default
  (`DEFAULT_AGENT_API_ENABLED = True`) and the port read 8765. A `GardenPlannerApp` from
  an earlier test arms `QTimer.singleShot(1500, self._maybe_start_agent_api)`, and a
  timer landing in that window started a **real** `AgentApiServer`; two workers doing
  that collided with `OSError: [Errno 10048]`. The window was always there — serial runs
  simply made it microseconds wide against a 1500 ms timer — and it is the same shape as
  the Welcome-dialog entry in the same conftest, where a per-test settings write lost a
  race with a 500 ms timer and the fix was to patch the **method** instead. Two further
  facts close it here: `singleShot` is handed the **bound method**
  `self._maybe_start_agent_api`, which PyQt auto-disconnects when the receiver is
  destroyed, so a fixture that destroys each test's widgets cancels the pending timer
  outright; and the write belongs **inside** the wipe, so there is no instant to lose.
  **Lesson: order a fixture's dependencies carefully and you have documented a gap, not
  closed it; a default of `True` behind an absent key is a loaded weapon the moment
  anything is deferred.** Also: `QSettings.value(key, default)` returns the raw QVariant,
  so `setValue(key, False)` reads back as the **string** `'false'` — a tripwire asserting
  `value is not True` passes for that string *and* for the absent key, which is exactly
  the state it exists to catch. Read it the way the product does, `type=bool`.

### PF-TST-22

- **Rule:** A test never creates, stages or deletes files in the git working tree; it works in a throwaway `git init` repository under `tmp_path`, which stays safe under any scheduler and any interruption.
- **Pinned by:** none — the body names only the canary test that now follows the rule and the chokepoint test it disturbed, and neither fails when a test writes into the working tree.
- **Source:** #507, #509
- **Status:** standing
- **Legacy:** b1faaa9 README L3383

- **A test that writes into the git working tree is unsafe under any scheduler, and
  serial execution hides it** (issue #509, 18 October 2026). `test_gate_commands.py`'s
  secret-checker canary staged `scripts/_canary_<tag>.py` in the **real** repository,
  scanned, then unstaged and deleted — the only test in the suite that mutated shared
  state. `test_settings_chokepoint.py` globs that same tree (`root.rglob("*.py")`) and
  reads what it found, and those are two moments: under `pytest -n 8` one worker's
  `rglob` could list the canary inside the other worker's write-to-unlink window and die
  with `FileNotFoundError` on the read — three failures in one run — while the same window
  let the canary's own file-wide scan read a *sibling worker's* staged canary and report a
  credential that was never committed anywhere. #507 separately found that an interrupted
  run left the canary staged and the next `git commit -a` published it (a one-line canary
  really was committed on PR #507). The fix is not a scheduler: the canary is now staged
  in a throwaway `git init`-ed repo under `tmp_path`, so nothing outside the temp directory
  is created, staged or deleted even if the process dies mid-test — which makes #507's
  hazard structurally impossible rather than hardened. **Lesson: `@pytest.mark.xdist_group`
  would have hidden this and left the two-concurrent-pytest-process case (the 2026-08-17
  incident that made `TEST_APPLICATION` per-PID) exactly as dangerous; and a hazard that
  exists only under a scheduler is usually a hazard that exists without one too.**

### PF-TST-23

- **Rule:** Asking the OS for a free port and closing the socket is not a reservation, so one shared helper retries only the port-in-use failures and re-raises every other `RuntimeError` at once.
- **Pinned by:** none — the body names no test for the shared port-retry helper, and `tests/perf/test_nfr_budgets.py` is cited only as evidence about the CI frame budget.
- **Source:** #509
- **Status:** standing
- **Legacy:** b1faaa9 README L3402

- **`pytest-timeout`'s per-test bound is necessary but not sufficient for a Qt suite,
  and asking the OS for a free port is not a reservation** (issue #509, 18 October 2026).
  Two distinct time hazards, both found the hard way. First, ten test files each carried
  their own copy of `_free_port()` — `bind(("127.0.0.1", 0))`, read the port, **close the
  socket** — and the caller then binds it, so the port is free in name only. Serially the
  window is microscopic; with `-n auto` on 20 workers it is not, and the measured failure
  was `RuntimeError: Agent API server failed to start`, because uvicorn's own
  `create_server` hit `OSError: [Errno 10048]` after the pre-bind socket check had already
  passed. Two `-n 8` runs gave 2 failures and 1 failure, so **capping the worker count would
  not have addressed it, only lowered the odds** — the fix is a retry, in one shared helper,
  because losing that race is inherent to asking the OS for a port and then releasing it.
  That helper retries `PortInUseError` and the exact string
  `"Agent API server failed to start"`, and re-raises every other `RuntimeError`
  immediately: a retry that swallows real product defects is worse than the flake it was
  written to remove.
  Second, and **this correction is itself the lesson**: an earlier draft of this entry
  claimed "`--cov` and the perf tests are mutually exclusive - the repaint budget fails at
  **20.29 ms against a 16.70 ms budget** under tracing ... so the `Coverage` job has been
  measuring something it cannot gate". Both halves were wrong, and the error is the one this
  section exists to prevent. `tests/perf/test_nfr_budgets.py:56-57` reads
  `_IS_CI = os.environ.get("CI") == "true" or os.environ.get("GITHUB_ACTIONS") == "true"` and `FRAME_BUDGET_MS = 50.0 if _IS_CI else 16.7`, so on CI
  the budget is **50 ms**. The 20.29 ms was measured **here**, against the **local** 16.7 ms
  budget, and was generalised to a configuration nobody ran - and `gh run view 39076508170`
  records master's `Coverage` job **succeeded** at `412f01bd`. One variable, both ways, same
  file: `CI=true` -> 6 passed; unset -> 1 failed.
  **Lesson: a measurement taken against one configuration says nothing about another.**
  **Lesson: a number that arrives from a reviewer's report is still a number you did not
  take - the same discipline applies to your own review round.**
  **Lesson: a missing `finally` around a side effect is a correctness bug and an unbounded
  retry loop is a hang; both are worth catching by asking what a helper swallows, not what
  it returns.**

### PF-TST-24

- **Rule:** A measurement that travels in an attribute is a wall-clock assertion too: the perf-marker guard follows the carrier into the local support modules, scoped to the class that owns it, and a value that is only counted is not a duration.
- **Pinned by:** `tests/unit/test_perf_marker_guard.py::test_a_measurement_that_travels_in_an_attribute_is_seen`; `tests/unit/test_perf_marker_guard.py::test_same_module_bakers_keep_their_own_clock_sensitivity`; `tests/unit/test_perf_marker_guard.py::test_the_original_ground_bake_module_accepts_its_timed_helper_inline`
- **Source:** #528
- **Status:** standing
- **Legacy:** none (new entry)

The guard matched a timing SOURCE and followed the call graph - and a
measurement that travels in an ATTRIBUTE was invisible: the stopwatch sat in one
method, the assertion read the attribute it filled, and often the two were in
different modules (the class that owns the attribute is usually in a support
module beside the test). The ground bake's G3 gate was marked `perf` BY HAND
for exactly that reason.

The carrier is now followed: an attribute is timed when a clock-reading method
of its class fills it, and the guard looks into the local support modules a test
file imports. The attribute is scoped to its class, so one class's stopwatch
never taints another class's attribute of the same name. Function identities
also retain their class and enclosing functions through both call-graph
closures: a later untimed method cannot replace a timed writer, and calling
`GroundBaker.bake` cannot inherit `TimedBaker.bake`'s stopwatch. Same-module
regressions in both class orders pin the distinction; an AST replay restores
the real timed helper inline while retaining the ordinary session's count bounds.

A value that is only COUNTED is not a duration: `len(timestamps)` is how the
gates that count repaints and passes are written, and they are meant to hold on
any machine under any load and to run beside the workers (ADR-058). Counting
them as durations would have dragged them onto the quiet runner.

### PF-TST-25

- **Rule:** A deterministic throttle test owns its clock origin and consumes any booked timer before manually invoking its slot.
- **Pinned by:** `tests/integration/test_view3d_sync_controller.py::test_a_noop_trailing_check_stamps_nothing_so_the_next_pick_applies_at_once`; `tests/integration/test_view3d_sync_controller.py::test_a_date_held_down_regrows_at_once_and_once_more_on_its_last_day`
- **Source:** #542, PR #565
- **Status:** standing
- **Legacy:** none (new entry)

A constant 1000-second last-regrowth stamp was in the future on a young CI
runner. The date signal booked a long timer; invoking its slot manually left
the timer active, so a 70-ms wait did not make the controller idle. Tagged
instrumentation reproduced the failure at monotonic 900 seconds and passed
with the workstation's clock above 74000 seconds. Replace only the controller's
time binding, preserve real Qt waits and perf_counter, and verify the real date
signal admits the next pick without a timer. Three clock origins pin that path,
completed snapshots and a genuine trailing pass; all reject the old no-op stamp.
Qt's timer has its own clock: the held-burst test records the requested 500-ms
delay but postpones physical delivery beyond the test timeout, then consumes it
at the controlled clock boundary. Fixing monotonic alone does not stop Qt from
delivering a timeout in a slow processEvents loop.

### PF-TST-26

- **Rule:** Font-metric claims are measured on a real font engine; offscreen Qt on Windows draws every glyph as a whole-pixel box.
- **Pinned by:** `tests/integration/test_plan_sun_controls.py::test_today_button_width_holds_with_fractional_font_metrics`; `tests/integration/test_plan_sun_controls.py::test_translated_controls_fit_two_rows_at_narrow_width`
- **Source:** PR #584 (owner manual pass 2, its senior review), #573
- **Status:** standing
- **Legacy:** none (new entry)

Under `QT_QPA_PLATFORM=offscreen` on Windows, Qt has no font database and falls
back to a box engine: every glyph is as wide as the pixel size, and every advance
is a whole number (Verdana 9 pt "Today": 60 px, really 37 px). Two things in one
change went wrong because of it, and its offscreen tests passed. An ADR draft
quoted the Today button as 48 / 108 px wider "at Verdana 9 pt": those were
character counts × 12 px, and real Verdana gave 33 / 64 px. And the button's width
was built with `horizontalAdvance`, which rounds to the nearest pixel, where
`QToolButton::sizeHint` uses `fontMetrics().size(Qt::TextShowMnemonic, …)`, a
bounding rectangle rounded up. With fractional metrics the "constant" width moved
by 1 px: in 378 of 480 font, size and language combinations at 125 % scaling (hinted
Windows fonts), and in 342 of 432 with unhinted fonts at 100 %. CI's Linux fonts were
not measured; fontconfig's default slight hinting gives design metrics, so they are
likely fractional too. The same box engine is why the strip's layout tests fail on
the dev box and pass on CI (#573).
Measure with `QT_QPA_PLATFORM=minimal:enable_fonts`: the real Windows font engine,
with no window on screen (`horizontalAdvance("Today")` = 37, as on the `windows`
platform). All 41 strip-layout tests pass under it. A test can force fractional
advances at scale 1 with a fractional point size and
`QFont.HintingPreference.PreferNoHinting`. Measure a widget's text the way the
widget measures it (§8.10).

The same tests hid a second difference between platforms. A size given to a
top-level window before its first show did not hold on CI's Linux runner. The
themed strip test's "1284 px" variants ran at 796 px there, so their one-row check
measured an 800-px strip, and failed only when a group grew. Set the size again
once the window is shown, and assert that it held (as the narrow-width test does).

### PF-TST-27

- **Rule:** A probe that builds the app calls script_isolation's isolate_profile() and isolate() first; setDefaultFormat isolates nothing.
- **Pinned by:** none — a script outside the suite has no automated pin; `tests/integration/test_startup_welcome.py` pins the startup path whose setting was overwritten, not the rule.
- **Source:** PR #584 (owner manual pass 2), #587
- **Status:** standing
- **Legacy:** none (new entry)

The owner found the startup Welcome dialog gone: a "regression fixed several times
before". The code was intact. The real settings store held `startup/show_welcome =
false`, and its registry key was last written at 14:25:35. A review probe saved at
14:25:31 built `GardenPlannerApp` to measure the Plan & Sun strip, and set
`show_welcome_on_startup = False` as the tests do. That one write is evidenced;
three more probe scripts of that day had the same defect. Each believed itself
isolated, because it gave the QApplication a throwaway name and called
`QSettings.setDefaultFormat(IniFormat)`. Neither isolates anything.
`create_qsettings()` builds `QSettings(ORGANIZATION_NAME, APPLICATION_NAME)` from
the module's own names, and that constructor always uses the native format. So the
write went to the user's registry. The user's recent-files list also held plans that
scripts had opened: scratchpad copies of fixtures, the PR #566 review artifacts
under `build/quality/`, a fixture path relative to the repository root, and
temporary files.

`scripts/script_isolation.py` already isolates a script (§8.10). Call
`isolate_profile()` before the first app import, then `isolate()` before building
anything. Together they rebind the two settings names, and move the profile
variables and the `QStandardPaths` locations behind the plant library, plant lists,
seed inventory and caches. Rebinding the names alone would leave
those. The gate `tests/integration/test_script_isolation.py` reads only `scripts/`.
A probe in a scratchpad or temp directory is outside it and must call the helper
itself, with the repository's `scripts/` on `sys.path`.

The suite silences the dialog for every test (PF-TST-11), so the startup path had no
pin at all. `tests/integration/test_startup_welcome.py` now runs it: the dialog, its
recent plans, and its wiring to the window. It cannot see a flag stored as false:
the app then does what the setting says.

### PF-TST-28

- **Rule:** Windows' `offscreen` Qt platform has no font database; every family resolves to a box engine whose glyphs are all one em wide. Register a real Windows face once in the session fixture and make it the application font before measuring a width, a row count or a rounding. `test_plan_timeline.py` registering `arial.ttf` inside one test and never removing it is the leak, not the fix.
- **Pinned by:** `tests/unit/test_test_font_contract.py`; `tests/integration/test_plan_sun_controls.py`
- **Source:** #562, #573
- **Status:** standing
- **Legacy:** none (new entry)

Verdana 9 pt "Today" measures 60 px on the box engine and 34–37 px on a real one, so the Plan & Sun strip's row count was 3–4 instead of 2 and 20 cases failed only on the Windows dev box while Linux CI (fontconfig) passed. Registering `verdana.ttf`/`arial.ttf`/`segoeui.ttf` and setting `qapp.setFont` took the file from 20 failed / 55 passed / 3 skipped to 78 passed in 76.9 s. The contract test fails if the fixture stops producing a real engine: the box engine's `horizontalAdvance("i")` equals `horizontalAdvance("W")`.

### PF-TST-29

- **Rule:** A probe that builds the app is refused the owner's real settings store when it runs under `offscreen`/`minimal`, or in an agent/tooling shell without the product's entry-point marker. `create_qsettings()` is the guard; `scripts/script_isolation.isolate()` and the product's `main.py` are the two sanctioned ways through. A throwaway QApplication name and `QSettings.setDefaultFormat()` redirect nothing.
- **Pinned by:** `tests/unit/test_settings_isolation_guard.py`
- **Source:** #587
- **Status:** standing
- **Legacy:** none (new entry)

The guard keys on the module's production names, the Qt platform and exact agent-session variables (`CODEX_SANDBOX`, `OPENCODE_SESSION_ID`, …). `OGP_PRODUCT_PROCESS`, set inside `main()` (not at import), lets the product through; `script_isolation` rebinds the names, which is the other sanctioned way. `CODEX_API_KEY`/`GEMINI_API_KEY` are deliberately not markers. The explicit `OGP_ALLOW_PRODUCTION_SETTINGS` override exists for a one-off tool that really must read the real store; it is never set by the product or the suite.


### PF-TST-30

- **Rule:** Apply `perf` to individual elapsed-time tests in a mixed class; deterministic signature, spy, fake-clock and geometry contracts belong in the parallel suite.
- **Pinned by:** `tests/unit/test_perf_marker_guard.py::test_mixed_budget_groups_mark_methods_instead_of_the_class`
- **Source:** #601; ADR-058
- **Status:** pointer → [§8.10.4](../../08-crosscutting-concepts/README.md#8104-the-inner-loop-and-which-run-is-the-gate-509)
- **Legacy:** none (new entry)

### PF-TST-31

- **Rule:** A render measurement waits for ground, camera LOD and forge admission, judges the sink-held meshes at zero wind phase, and distinguishes document reloads from unchanged same-document passes.
- **Pinned by:** `tests/unit/test_render_measurement_state.py`; `tests/integration/test_view3d_selection_render.py`; `tests/integration/test_view3d_workspace_render.py`
- **Source:** #600; #603; #609; #536; ADR-065
- **Status:** standing
- **Legacy:** none (new entry)

Registry-built v0 silhouettes are not the workspace's forged plants. A paused nonzero wind clock is not rest. A reload clears forge admission even when SceneSync retains its records; count both upload stages separately. Pin both Qt scale factors for a specific fractional DPR, fit full windows to their work area, and retry first-expose idle refusals only within a driver's single deadline.

### PF-TST-32

- **Rule:** Sample ground memory after two presented frames retire replaced uploads, preserve the leak bound and control, and never use a grab as a presentation.
- **Pinned by:** `tests/unit/test_render_measurement_state.py`; `tests/integration/test_scene3d_ground_render.py`
- **Source:** #626; ADR-065
- **Status:** standing
- **Legacy:** none (new entry)

The failed Windows artifact alternates between approximately 661 MB and 693 MB: a fixed 20 ms pump samples different in-flight generations. After an explicit presentation boundary the local GPU/WARP curves read 0.000/0.030 MB per cycle, while retained textures still read 32.190/32.195. The 2.0 MB bound, 20 cycles and median statistic are unchanged. A silent display has a bounded wait and reports no presentation.


### PF-TST-33

- **Rule:** Opt the pytest runner out of Windows EcoQoS power throttling (`SetProcessInformation` with `ProcessPowerThrottling`, `ControlMask=EXECUTION_SPEED`, `StateMask=0`), so background thread classification does not inflate timings ~1.8× partway through local test runs.
- **Pinned by:** `tests/unit/test_power_throttling.py`
- **Source:** #616; §8.10.4
- **Status:** standing
- **Legacy:** none (new entry)

On Windows 11, power throttling can raise timings ~1.8× partway through a run without code changes when the OS classifies pytest worker/runner threads into efficiency/EcoQoS states. Tests in `tests/conftest.py::pytest_configure` automatically opt out via `disable_windows_power_throttling()`, restoring stable, unthrottled performance measurements on Windows dev environments.

### PF-TST-34

- **Rule:** Qt Quick 3D subprocesses exiting on fatal Windows SEH exceptions (`0xC000041D`) must enable `faulthandler` directly to the log destination, and selftest assertions must print the log tail on failure to expose the crash site.
- **Pinned by:** `tests/integration/test_quick3d_selftest.py`
- **Source:** #623
- **Status:** standing
- **Legacy:** none (new entry)

When running Qt Quick 3D child processes from source or during integration tests, fatal native exceptions (such as STATUS_FATAL_USER_CALLBACK_EXCEPTION, 0xC000041D) cause immediate process termination without Python traceback printing to stderr or log files if faulthandler is only used with `dump_traceback_later`. Enabling `faulthandler.enable(file=target, all_threads=True)` ensures crash tracebacks are written directly to the self-test log, and test failure assertions echo the log tail.

### PF-TST-35

- **Rule:** Complete repaint and minimap events before measuring idle.
- **Pinned by:** `tests/integration/test_audit_performance_driver.py`
- **Source:** PR #645 Coverage partition 0 failure.
- **Status:** standing
- **Legacy:** none (new entry)

A completed synchronous repaint can still leave a `scene.changed` delivery
and a minimap timer pending. Counting either as idle produces an order/load
dependent failure without proving an idle feedback loop. Drain the queued
events, then wait for the actual debounce timer with a bounded deadline.

### PF-TST-36

- **Rule:** On Qt 6.12 a destroyed window's lambda-connection proxies are freed one deferred-delete round LATER than on 6.11: a test that asserts a window was reclaimed flushes two rounds (`processEvents`, `sendPostedEvents(DeferredDelete)`, `processEvents`) with a `gc.collect()` after each, or pytest-qt's teardown closes a deleted wrapper (`RuntimeError: wrapped C/C++ object … has been deleted`). Likewise a `deleteLater()` called outside a running event loop (the 3D host releasing a fill picture) is carried out at the next deferred-delete round on 6.12, where 6.11 had the object gone before the call returned: a count of the survivors flushes one round first.
- **Pinned by:** `tests/unit/test_widget_leak_reclamation.py::test_app_destruction_reclaims_all_child_widgets`; `tests/integration/test_quick3d_render.py::test_one_fill_picture_per_pattern_and_colour`
- **Source:** #391 (Phase 17 L7).
- **Status:** standing
- **Legacy:** none (new entry).

On 6.12 the test's body passed and its teardown errored, and the next test failed with
"previous item was not torn down properly". The window's wrapper was alive in a cycle held by
lambdas from C++ connection proxies; a minimal reproduction (a lambda on a child, the parent
`deleteLater`) freed fine on both versions, and the window was collected on 6.11 after one
flush but on 6.12 only after one more round with a collection — measured with the same test on
both. It is not a product leak: the running app's event loop turns on.

The second case came from the render tier: `test_one_fill_picture_per_pattern_and_colour` read two fill pictures alive after a recolour and after a removal on 6.12 (`master`'s code on the 6.12 wheels too). A probe counting the survivors after each step: 6.11 — 1, 1, 0 with no events; 6.12 — 2, then 1 after one `sendPostedEvents(DeferredDelete)`, and 0 after the removal plus one round. Not a leak: the measurement flushes one round before it counts.

### PF-TST-37

- **Rule:** A `qtbot.waitUntil` predicate names the EXACT final layout value the assertion below reads, never a neighbouring band: a band returns at a mid-settle value and the next line's exact-equality assertion fails on a slower runner (#924).
- **Pinned by:** `tests/integration/test_chrome_layout.py::test_todays_tasks_shows_whole_rows_not_one_and_a_half`
- **Source:** #924 (master CI run 43649444367, Coverage partition (1); `assert 100 == (92 + (2 * 0))`, while the same tree passed in run 43646470225).
- **Status:** standing
- **Legacy:** none (new entry)

`_FittedScrollArea` re-asks its content's `sizeHint()` on every `LayoutRequest`, so the final
height is computable inside the predicate. The measured failure was the second wait: it accepted
anything below `_DASHBOARD_MIN_H + 20` (104 px), returned while the layout still sat at 100 px
against a 92 px content hint, and the exact-equality assertion one line later failed. The first
wait had the same shape (`> floor`, then exactly the cap) but did not happen to fail in this run.
Both now wait for the exact expressions they assert (the second also waits for the scrollbar's
final `maximum() == 0`), with the same 3000 ms bound. This is the general rule for geometry
waits: when the test knows the final value, make the wait carry it — a band only delays the
failure to the next line, where the failure report no longer names the race.

### PF-TST-38

- **Rule:** Expected-failure markers must name AssertionError so that pytest-timeout failures remain fatal.
- **Pinned by:** `tests/unit/test_xfail_contract.py::test_expected_failures_do_not_mask_pytest_timeouts`; `tests/integration/test_example_showcase.py::test_unevaluated_sun_exposure_is_one_row_that_selects_its_plants`
- **Source:** #921
- **Status:** standing
- **Legacy:** none (new entry)

A non-strict platform xfail accepted pytest-timeout's Failed exception and hid 215 s hangs. Restrict the expected exception; batch complete selection publication so one click does not rebuild every consumer 174 times. See §8.10.18.

### PF-TST-39

- **Rule:** Raster assertions must compare visible ink with a positive control and account for sub-ink antialiasing and intentional translucency.
- **Pinned by:** `tests/integration/test_succession_badge_export.py::test_what_stands_in_the_bed_does_not_cover_the_badge`; `tests/integration/test_sun_map_legend.py::test_no_label_of_the_plan_touches_the_key_in_a_picture`
- **Source:** #897
- **Status:** standing
- **Legacy:** none (new entry)

The old Linux xfails hid two faulty oracles: an alpha-215 tag changed threshold-green area when its background became white, and identical renders changed eleven antialiased pixels by up to four channel levels. The controls now measure overlapped full-coverage tag pixels and an excluded label with a >90-ink positive control. See §8.10.18.
