# Pitfalls: lifecycle, threads, timers and signals

One entry per lesson, each under its permanent `PF-<AREA>-<NN>` ID. Each entry gives its rule, the test that pins it, its sources and its status. Index: [§11.4](../README.md#114-known-development-pitfalls).

### PF-LIF-01

- **Rule:** A teardown that stops a thread must confirm the thread is dead and escalate loudly when it is not; a bounded join that expires and only logs leaves a live thread to crash an unrelated test.
- **Pinned by:** `tests/integration/test_agent_api_lifecycle.py::TestServerTeardownLeavesNothingRunning`
- **Source:** #366
- **Status:** standing
- **Legacy:** b1faaa9 README L188

- **A teardown that gives up quietly turns into a crash somewhere else, and the "somewhere else" is the only symptom you get.** (Issue #366, found by CI segfaulting — on this branch ~50% of runs, exit 139): the stack named `agent_api/server.py:_run`, i.e. `loop.run_until_complete(server.serve())`, still executing while an **unrelated** Qt test (`test_minimap_widget.py`) was tearing down. Chased to ground with a throwaway pytest plugin that stamped each server thread with the test that created it, which found the mechanism: **`GardenPlannerApp.__init__` schedules `QTimer.singleShot(1500, _maybe_start_agent_api)`**, so *any* test that builds the app can start a REAL uvicorn server 1.5 s later — on whatever event loop runs then, frequently a *different* test. Most such tests called `_stop_agent_api()` in teardown; the ones that did not left a live server thread holding its sockets and its `MainThreadBridge`, alive into interpreter teardown. Four lessons. (1) **A deferred start is a start you cannot see at the call site**: attributing the leak to the test running when the thread appeared points at an innocent bystander, and only stamping the thread with its creating test finds the culprit. (2) **A bounded `join(timeout=...)` that expires and only logs is not a teardown** — `AgentApiServer.stop()` set `should_exit`, joined once for 5 s, warned, and returned with the thread still running. It now takes a second bounded grace join and escalates to `logger.error`, because a leak nobody can see is a leak nobody fixes. (3) **The failing test is rarely the guilty one**; the stack is the evidence, and it pointed three suites away. (4) **Pin the invariant instead of hoping**: `TestServerTeardownLeavesNothingRunning` asserts the thread a server started is dead after `stop()` (three back-to-back cycles), and an autouse `tests/integration/conftest.py` fixture stops any live agent server after every test and *says so* when one is found. Verified by running the whole suite under the leak plugin: **0 threads survive at session end**, down from 1. Honest caveat: this is the only defect the crash stack named, and the flake may have more than one cause — if it recurs, treat it as its own issue rather than assuming this fixed it.

### PF-LIF-02

- **Rule:** A Qt dialog never joins a network worker synchronously in `closeEvent()`; it cancels cooperatively, closes on the worker's terminal signal, and logs worker tracebacks only after scrubbing.
- **Pinned by:** `tests/integration/test_map_picker_dialog.py::test_close_does_not_block_on_in_flight_worker`; `tests/integration/test_map_picker_dialog.py::test_worker_logs_scrubbed_traceback_for_unexpected_failure`
- **Source:** #342, #344
- **Status:** standing
- **Legacy:** b1faaa9 README L201

- **A Qt dialog must not synchronously join a network worker during `closeEvent()`.** (Issue #342 / PR #344): closing the satellite picker while a Static Maps request was slow could freeze the GUI for the request timeout because `MapPickerDialog.closeEvent()` called `QThread.wait()` even after requesting interruption, while `google_maps_service._fetch_tile()` could remain inside `requests.get(timeout=10)`. The fix keeps the dialog alive, routes `reject()` and `closeEvent()` through one cancellation request, and rejects only from the worker's terminal signal; `GardenPlannerApp` tracks the modal picker so application shutdown follows the same path. Unexpected worker tracebacks are formatted and scrubbed before logging, while the dialog receives only a generic message. Pinned by `tests/integration/test_map_picker_dialog.py::TestFetchFlow::test_close_does_not_block_on_in_flight_worker` and `test_worker_logs_scrubbed_traceback_for_unexpected_failure`. Lesson: cancellation can be cooperative without making GUI teardown blocking; every Qt worker that touches network I/O needs an asynchronous owner lifecycle and a secret-safe diagnostic path.

### PF-LIF-03

- **Rule:** A private list tracking scene items is dropped inside `CanvasScene.clear()`, the chokepoint that destroys them, not at the one call site that crashed, and every sibling list is audited too.
- **Pinned by:** `tests/unit/test_compare_overlay.py::TestCompareOverlaySurvivesSceneClear`; `tests/unit/test_compare_overlay.py::TestCalibrationSurvivesSceneClear`; `tests/unit/test_compare_overlay.py::TestCompareOverlayClearedOnProjectLoad`; `tests/integration/test_compare_overlay.py`
- **Source:** #337, #339
- **Status:** standing
- **Legacy:** b1faaa9 README L205

**A private item-tracking list must be dropped at the SAME chokepoint that destroys the items it tracks, not just at the one call site that happened to crash — and an audit that finds one sibling case must check for others in the same class (issue #337, shipped 2026-08-21 in v1.27.2 via PR #339).** Symptom: clicking File → New Plan with a plan that had the compare overlay (US-10.7) in use showed an error popup: ``RuntimeError: wrapped C/C++ object of type QGraphicsEllipseItem has been deleted``. Root cause: `_on_new_project()` called `scene.clear()` (which destroys every C++ QGraphicsItem in the scene), then called `clear_compare_overlay()` which iterated `self._compare_items` and called `removeItem()` on each Python wrapper — the C++ object behind each wrapper was already destroyed by `scene.clear()`. **Round 1** guarded only `clear_compare_overlay()` (a `contextlib.suppress(RuntimeError)`) and reordered the two calls in `_on_new_project()` — senior review reproduced the identical `RuntimeError` three lines below, in `set_compare_overlay_visible()`, which reads the same `_compare_items` list and is reachable from the "Show Previous Season Overlay" menu action any time stale wrappers survive a `scene.clear()` the guarded method didn't run for. The same review found a second, independent path to stale state: `_deserialize_to_scene()` (project load) removes items by an isinstance allow-list that never included the overlay's `QGraphicsEllipseItem`/`QGraphicsSimpleTextItem`, so opening a new plan could leave the previous plan's ghosted plants painted on the new canvas. **Round 1 fix**: `CanvasScene.clear()` overridden to drop `_compare_items` before calling `super().clear()` — one chokepoint, so both readers are safe by construction; `_deserialize_to_scene()` calls `clear_compare_overlay()` before its own item removal; the `except Exception` branch of `_load_compare_overlay_from_previous_season()` also clears the overlay. **Round 2**: a second senior-review pass, live-testing the round-1 fix rather than reading it, reproduced the *identical* `RuntimeError` on `_calibration_markers` — the scene's other private `QGraphicsItem`-tracking list (image-calibration crosshairs/lines), 800 lines away in the same class, exposed via `start_image_calibration()` → `add_calibration_point()` → `scene.clear()` → `cancel_calibration()`. It also found `_compare_overlay_visible` was left `True` by the round-1 `clear()` override even though the items were gone, so a freshly loaded overlay could silently start invisible/desynced from the menu action's checked state. **Round 2 fix**: `CanvasScene.clear()` now also drops `_calibration_markers`, `_calibration_points`, `_calibration_image`, `_calibration_mode`, and `_compare_overlay_visible`; `_open_project_file()`'s `except Exception` branch resets the compare-overlay action state and calls `clear_compare_overlay()` so a load failure mid-open cannot leave it stale either. **Known still-open**: three other sites in this codebase guard the *identical* hazard with `contextlib.suppress(RuntimeError)` / `except RuntimeError` instead of a chokepoint fix — `ui/canvas/sun_shadow_controller.py` (`_debounce.start()`, `_overlay` accessor) and `ui/canvas/sun_heatmap.py` (`_overlay` accessor, an items-iteration loop) — left alone here because they track different containers with different teardown lifecycles; audit them individually before assuming this entry closes the bug class. **Lesson**: when a private list tracks references into a container that has its own bulk-teardown method (`QGraphicsScene.clear()`), make that teardown method itself responsible for dropping the list — guarding or reordering the one call site a bug report names fixes the report, not the bug class; and when a review finds one sibling case, grep the same class for every other tracking list before declaring the audit done, because the second sibling (`_calibration_markers`) was sitting in the same file the whole time. Pinned by `tests/unit/test_compare_overlay.py` (`CanvasScene.clear()` drops the compare-overlay list, resets its visibility flag, drops the calibration trackers, and project load via `ProjectManager.load()` cannot leave a ghosted item behind) and `tests/integration/test_compare_overlay.py` (drives the real File → New Plan menu action end-to-end, then exercises the previously-unguarded `set_compare_overlay_visible` reader via the toggle action).

### PF-LIF-04

- **Rule:** A network `QThread` worker exposes `cancel()` and `shutdown(timeout_ms)`, and `closeEvent` shuts it down and unparents it before the window is destroyed, or Qt aborts the process.
- **Pinned by:** `tests/unit/test_update_checker.py::TestUpdateCheckerLifecycle`; `tests/integration/test_weather_widget.py::TestWeatherWidgetLifecycle`
- **Source:** #480, #483
- **Status:** standing
- **Legacy:** b1faaa9 README L237

- **A background `QThread` with a parent `QObject` aborts the app with `0xC0000409` (`QThread: Destroyed while thread is still running`) on window close (issues #480, #483).**
  Network workers (`UpdateChecker`, `_WeatherFetchWorker`) created with the main window or widgets as parent outlive normal actions when an HTTP request blocks synchronously in `run()`. Closing the window runs Qt's C++ destructor `~QThread()` on the running thread, triggering `qFatal("QThread: Destroyed while thread is still running")`. Python daemon threads do not bypass Qt C++ parent-child destruction.
  **Fix**: Background worker threads must expose `cancel()` and `shutdown(timeout_ms)`. In `shutdown()`, set the cancellation flag, disconnect all signals with `contextlib.suppress(TypeError, RuntimeError)`, call `setParent(None)` to sever the parent-child ownership link, and call `wait(timeout_ms)`. In `GardenPlannerApp.closeEvent`, invoke `shutdown()` on in-flight services before window destruction. Pinned by `tests/unit/test_update_checker.py` and `tests/integration/test_weather_widget.py`.

### PF-LIF-05

- **Rule:** Every `scene.changed` slot that starts a `QTimer` wraps `.start()` in `contextlib.suppress(RuntimeError)`, because the scene still emits during teardown after the timer is deleted.
- **Pinned by:** none — The body names no test for this rule.
- **Source:** #230
- **Status:** standing
- **Legacy:** b1faaa9 README L254

- **A `scene.changed` slot that touches a `QTimer` must guard against the C++ object being torn down** (#230 CI crash): handlers wired to `QGraphicsScene.changed` that call `self._some_timer.start()` (the soil-mismatch / companion / spacing debouncers) can fire **during widget/app teardown** — the scene still emits `changed` as it is cleared, after the owning view's child `QTimer` has been deleted. Accessing the deleted timer raises `RuntimeError: wrapped C/C++ object of type QTimer has been deleted` *inside a Qt slot*, which Qt/pytest-qt escalates to `Fatal Python error: Aborted` — aborting the whole interpreter (locally it was timing-dependent and passed; on the CI Linux runner it reliably crashed the Test job). Symptom: a test that builds the full `GardenPlannerApp` and mutates the scene passes, then the *next* test errors and the run aborts mid-suite. Fix/contract: every `scene.changed` slot that starts a timer must wrap the `.start()` in `with contextlib.suppress(RuntimeError):` (see `canvas_view._on_scene_changed_for_soil`, `application._on_scene_changed_for_{companion,spacing,plant_search}`). Timers driven by *command/status* signals (`stack_changed`, `task_states_changed`) don't need it — those signals aren't emitted during teardown. **Never connect `scene.changed` to a bare `lambda: self._timer.start()`** — a lambda can't be made teardown-safe.

### PF-LIF-06

- **Rule:** A slot bound to an app-global Qt signal such as `QApplication.focusChanged` must survive firing after its widget is destroyed, with both its disconnect and its body made teardown-safe.
- **Pinned by:** none — The body names no test for this rule; the one test it cites is the unrelated test that failed, not a guard.
- **Source:** #235
- **Status:** standing
- **Legacy:** b1faaa9 README L256

- **A slot connected to an *application*-global signal (`QApplication.focusChanged`) outlives its widget and must be teardown-safe** (US-C1 PR #235, surfaced merging master's `global_search` into the new full-app harvest tests): `GlobalSearchField` connects `app.focusChanged → self._on_focus_changed` (the popup is a `Qt.ToolTip` that must close when focus leaves) and tried to clean up with `self.destroyed.connect(lambda _: app.focusChanged.disconnect(self._on_focus_changed))`. Two teardown faults: (1) Qt **already** auto-disconnects a destroyed receiver, so the explicit `disconnect` raced to `TypeError: 'method' object is not connected`; (2) because the connection is to the **process-global** `QApplication` (one instance across the whole test session, unlike a per-window signal), a stray `focusChanged` could still invoke `_on_focus_changed` on a field whose C++ object was gone, raising from inside the slot. pytest-qt captures any exception raised in a Qt slot during a test and **fails that test** — so the leak from one test's torn-down window failed an unrelated later full-app test (`test_harvest.py::TestHarvestNavigation`), "passes alone, fails in the full run". Fix: wrap the disconnect in `contextlib.suppress(TypeError, RuntimeError)` and guard `_on_focus_changed`'s body in `try/except RuntimeError: return`. Rule: any handler bound to an app-global Qt signal (`focusChanged`, `applicationStateChanged`, `aboutToQuit`, …) must assume it can fire after its widget is destroyed — make both the disconnect and the slot body teardown-safe; a bare `destroyed`-lambda disconnect is not enough.

### PF-LIF-07

- **Rule:** Every new `ItemIgnoresTransformations` drag handle joins the allow-list in `CanvasView.mousePressEvent`, because Qt drops its mouse grab and the view re-grabs only known handle types.
- **Pinned by:** none — The body names no test for this rule.
- **Source:** #193
- **Status:** pointer → [ogp-qt-cad-reference: 3. `ItemIgnoresTransformations` — what it buys and its two traps](../../../.claude/skills/ogp-qt-cad-reference/references/005-3-itemignorestransformations-what-it-buys-and-its-two-traps.md#3-itemignorestransformations--what-it-buys-and-its-two-traps)
- **Legacy:** b1faaa9 README L290

Held in [ogp-qt-cad-reference: 3. `ItemIgnoresTransformations` — what it buys and its two traps](../../../.claude/skills/ogp-qt-cad-reference/references/005-3-itemignorestransformations-what-it-buys-and-its-two-traps.md#3-itemignorestransformations--what-it-buys-and-its-two-traps). The entry keeps the rule and its pin; the account is in the link.

### PF-LIF-08

- **Rule:** `QGraphicsScene.changed` ignores plain Python attribute writes, so any path that re-parents a plant calls `trigger_soil_mismatch_refresh(scene)` or goes through `SetParentBedCommand`.
- **Pinned by:** none — The body names no test for this rule.
- **Source:** #173
- **Status:** pointer → [debug-verbose: Case study: soil-mismatch warning goes stale on plant move/reparent (issue #173, fixed 2026-05-07)](../../../.claude/skills/debug-verbose/references/049-case-study-soil-mismatch-warning-goes-stale-on-plant-move-reparent-issue-173-fixed-20.md#case-study-soil-mismatch-warning-goes-stale-on-plant-movereparent-issue-173-fixed-2026-05-07)
- **Legacy:** b1faaa9 README L304

Held in [debug-verbose: Case study: soil-mismatch warning goes stale on plant move/reparent (issue #173, fixed 2026-05-07)](../../../.claude/skills/debug-verbose/references/049-case-study-soil-mismatch-warning-goes-stale-on-plant-move-reparent-issue-173-fixed-20.md#case-study-soil-mismatch-warning-goes-stale-on-plant-movereparent-issue-173-fixed-2026-05-07). The entry keeps the rule and its pin; the account is in the link.

### PF-LIF-09

- **Rule:** Every `scene.changed` slot, and any timer slot it restarts, applies its target state once, touching `update()`, `setVisible()` or items only when a value changed and never clearing then setting.
- **Pinned by:** `tests/integration/test_idle_scene_quiescence.py`; `tests/unit/test_minimap_widget.py::TestMinimapIdleQuiescence`
- **Source:** #305
- **Status:** standing; narrative in [archive/12-incident-narratives.md](../archive/12-incident-narratives.md#archive-l398-qgraphicsscenechanged-feedback-loops-a-slot-driven-by-scenechanged-that-itself-mutates-the-scene-runs-forever-while-the-app-is-idle)
- **Legacy:** b1faaa9 README L398

### PF-LIF-10

- **Rule:** Never subclass `QWebEnginePage` to capture `javaScriptConsoleMessage`, which crashes the process with no traceback; read a page's console output over remote debugging instead.
- **Pinned by:** none — The body names no test for this rule.
- **Source:** #346
- **Status:** standing
- **Legacy:** b1faaa9 README L422

- **Subclassing `QWebEnginePage` to siphon `javaScriptConsoleMessage` hard-crashes the process** (#346 spike, 2026-09-01): overriding the console-message hook in a Python `QWebEnginePage` subclass (with or without calling `super()`) crash-exited the app with `STATUS_STACK_BUFFER_OVERRUN (0xC0000409)` and **no Python traceback** — first seen as the whole spike process dying with an empty exit. Symptom shape: a fatally clean exit, nothing on stderr. Rule: never subclass `QWebEnginePage` for telemetry; if a WebEngine page's console output is ever needed, use the remote-debugging/CDP route instead.


### PF-LIF-11

- **Rule:** Keep displayed sun results separate from requested inputs, withdraw stale measurements immediately and debounce scene collection itself.
- **Pinned by:** `tests/integration/test_plan_sun_controls.py::test_bulk_layer_changes_debounce_scene_collection_itself`; `tests/integration/test_plan_sun_controls.py::test_live_date_change_retains_honestly_dated_preview_and_latest_request`
- **Source:** #315, PR #533, ADR-062
- **Status:** standing; narrative in [archive/14-plan-timeline.md](../archive/14-plan-timeline.md)
- **Legacy:** none (new entry)

A new worker date mislabeled old imagery, and one bulk layer command made 154 synchronous captures. Cheap dirty state, constant-time spatial checks and debounced semantic capture preserve a dated preview and allow only current measurements. Requirement-only edits restore the completed receiver cache. See section 8.31 and ADR-062 for the current lifecycle contract.

Print shares the visual-export readiness and animation lease, including each
paint triggered by its modal preview. The legend must use the plan date.
Stale measurement tests hold a real worker beyond the debounce and query both
GUI badges and the live MCP boundary. Pinned by
`tests/integration/test_plan_sun_controls.py` and `tests/integration/test_sun_mismatch.py`.

Construct PDF generation progress only after readiness. Changing a newly created
QProgressDialog's minimumDuration does not stop its constructor force-show timer
while its value is -1. A held-worker integration test crosses four seconds and
asserts that the readiness dialog remains the sole visible progress dialog:
`tests/integration/test_plan_sun_controls.py::test_pdf_generation_progress_is_created_only_after_map_readiness`.

### PF-LIF-12

- **Rule:** A `CanvasScene.document_replaced` slot only forgets place-dependent state, because the old document's location is still set; every `location_changed` moves the fetching widget at once (cancelling and disconnecting the old place's fetch, whose result slots stay UNDECORATED — a `@pyqtSlot` slot still receives a queued result), and a consumer takes a result only for the place its producer says it was fetched for.
- **Pinned by:** `tests/integration/test_living_garden.py::test_a_new_or_opened_plan_never_follows_the_old_places_forecast`; `tests/integration/test_living_garden.py::test_a_place_change_off_todays_weather_cancels_the_old_places_fetch`; `tests/integration/test_living_garden.py::test_picking_todays_weather_with_fresh_held_forecast_starts_no_thread_and_rebuilds_no_dashboard`; `tests/integration/test_weather_widget.py::test_a_result_queued_before_the_place_changed_never_lands`; `tests/unit/test_forecast_holder.py`
- **Source:** #389, #693, ADR-070
- **Status:** standing
- **Legacy:** none (new entry)

Symptom as observed: with Today's Weather chosen, File › New left the 3D view on the old plan's
forecast, the Planting Calendar showed the old strip without a location, and the new plan's
frost alerts and badge were computed against the old place's weather; an Open at another place
first fetched for the old one. Root cause: `Workspace.document_changed` (the
`document_replaced` slot) asked for a forecast, and the signal fires inside
`CanvasScene.clear()` / `_apply_to_scene`, before `ProjectManager` resets or restores the
location — so `PlantingCalendarView.request_forecast` fetched for the OLD place, and
`WeatherWidget.set_location` did not cancel that worker when the place changed. Fix: the slot
only forgets (`WorkspaceLivingCoordinator.document_changed`); `location_changed`, which always
follows a new, opened or recovered document, asks (`place_changed`). `WeatherWidget.set_location`
cancels the in-flight worker, DISCONNECTS it and forgets the forecast when the coordinates
change. A second path (senior review, round 4, observed): with the calendar's tab hidden and
Today's Weather not chosen, nobody moved the widget on a place change, so the old place's late
forecast landed on a plan at another place — and the 3D view, guessing that a forecast was the
plan's, labelled it so. Now `PlantingCalendarView.follow_location` moves the widget on EVERY
`location_changed`, visible or not, fetching nothing; `forecast_days_ready` carries the
`(lat, lon)` the widget fetched for, and `WorkspaceLivingCoordinator.set_forecast` drops one for
another place. Both read a place with ONE function (`core.solar.plan_place`): they compare
places. Under #693, the forecast is decoupled from `WeatherWidget` into `ForecastHolder`
(`services/forecast_holder.py`), which invalidates on `document_replaced`, drops stale results
by generation and place, and re-emits synchronously without starting threads or rebuilding
hidden dashboards when fresh.

**The mechanism (the canonical statement; other docs point here).** The disconnect is what keeps
a result already QUEUED from landing: PyQt6 does not deliver a queued signal to an UNDECORATED
bound-method slot (`_on_fetch_success`, `_on_fetch_error`) that was disconnected before it ran.
That is not Qt's general promise — Qt documents that events already scheduled may still be
delivered — and a `@pyqtSlot`-decorated slot DOES receive it (measured in the senior review):
decorating these slots reopens the hole. The pin holds a finished worker's forecast or failure in
the queue (`QThread.wait`, no event loop) across the change, with a connected control that
receives it. A guard comparing the sender's coordinates was written first; its drop branch never
fired (nothing reached it after the disconnect) and it went. Not covered: the calendar's frost
alerts keep the old plan's alerts after a cleared location or a failed fetch (#694, older than
L5).

### PF-LIF-13

- **Rule:** Connect a worker signal that answers one request to an UNDECORATED bound method of the owning `QObject`, and pass the request identity on the worker; never to a lambda that captures the owner. PyQt skips delivery to a bound-method receiver whose object is gone, but a lambda has no receiver and runs on a deleted holder; the first signal emission then crashes the process (#898).
- **Pinned by:** `tests/unit/test_forecast_holder.py::test_a_queued_worker_result_never_reaches_a_deleted_holder`; `tests/unit/test_forecast_holder.py::test_a_worker_result_carries_the_request_values_not_the_holders`; `tests/unit/test_forecast_holder.py::test_a_worker_failure_carries_the_request_values_not_the_holders`; `tests/integration/test_living_garden.py::test_a_new_or_opened_plan_never_follows_the_old_places_forecast`; `tests/integration/test_weather_widget.py::test_a_result_queued_before_the_place_changed_never_lands`
- **Source:** #898 (master CI run 43649444367: three xdist workers lost in the Test job across `test_polygon_paint_bound.py`, `test_agent_task_soil_tools.py` and `test_save_location.py`, plus one in Coverage partition (0) in `test_agent_task_soil_tools.py`; all four stacks end in the `forecast_holder.py` `<lambda>` during pytest-qt event processing).
- **Status:** standing
- **Legacy:** none (new entry).

The `ForecastHolder` connection read `worker.success.connect(lambda f: self._safe_worker_success(...))`
so the request's generation and place needed no worker fields. The lambda is not a `QObject`
receiver, so nothing disconnects it when the app/holder is destroyed; a queued success then calls
into a wrapper whose C++ object is gone and, on Linux, segfaults. The fix connects
`self._on_worker_signal_success` (undecorated, as PF-LIF-12 requires) and reads generation, lat
and lon from `self.sender()`. Two measurement traps for the pin: `QObject.receivers(signal)` still
reports the connection after `sip.delete(receiver)`, so a count is not a disconnection signal;
and PyQt still resolves a Python class method on the deleted wrapper, which is why the test patches
`_safe_worker_success` to record calls instead of asserting the count. Retain the worker until
`finished` at start (not only in `shutdown`) so a holder that dies without `shutdown()` cannot let
Python collect a running `QThread` (#480 class).

### PF-LIF-14

- **Rule:** Never let `tempfile` create a file in a folder the user or an agent chose: on Windows it takes a `PermissionError` in a folder `os.access` calls writable (any ACL-protected folder, such as `C:/Windows/System32`) for a name clash and retries up to `os.TMP_MAX` (2**31 - 1) names on the calling thread. Write ONE uuid-named file with `open(path, "xb")` and report a `PermissionError` as "cannot write there".
- **Pinned by:** `tests/unit/test_view3d_operations.py::test_the_probe_tries_once_and_never_uses_tempfile`; `tests/unit/test_view3d_operations.py::test_a_real_folder_that_denies_writing_is_refused_at_once`
- **Source:** #835 (live dogfood of agent parity P4), #1148, ADR-084 addendum (#835, review r5), CPython #66305
- **Status:** standing
- **Legacy:** none (new entry)

Symptom: `record_3d_tour` into `C:/Windows/System32` froze the exe (main thread at 100 % CPU, "Not Responding", every MCP call busy). Root cause: CPython's `tempfile._mkstemp_inner` treats `PermissionError` as a clash when the folder exists and `os.access(dir, os.W_OK)` is true, and on Windows `os.access` checks only the read-only attribute. Fix in #835: the write probe in `ui/operations/view3d.py` makes one exclusive create of a uuid-named file. The remaining `mkstemp` callers that write into a chosen folder (`core/plan_io.py`, `ui/view3d/video_writer.py`, `models/plant_lists.py`) are #1148, still open: until it lands, Save As into such a folder can hang the same way.
