# Case study: stale signal connections on process-wide singletons timed out a serial teardown (#1262, 2026-12-14)

**Symptom.** The coverage-map trial ran the whole suite serially (`pytest tests/
-o addopts= -n 0 -m "not perf"`, branch tracing with per-test contexts) and failed once
in teardown of `tests/integration/test_plant_lists.py::TestPlantListsIntegration`:
`Failed: Timeout (>180.0s) from pytest-timeout` reported at
`tests/conftest.py`'s `_reclaim_widgets` line
`QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)`. The first run
timed out in `test_plant_database_panel_favorite_state_and_deselect`; a second run with
that test deselected timed out in `test_category_dropdown_favorites_tooltip_and_toggle`.
Both test bodies take ~0.06 s, and the slow-test warning reported the timed-out test as
229 s and 240 s - about 50-60 s **past** the 180 s customer timeout because the signal
handler could only raise once the blocked C++ call returned. The suite then continued
and finished.

**Wrong theories.**

1. *A modal dialog in the teardown* (the known `closeEvent` hazard). No dialog is opened:
   the test never shows a dialog and `_close_widgets` ran before the fixture; the stack
   was inside `sendPostedEvents(DeferredDelete)`, not `close()`.
2. *A widget with a running thread or timer.* The timeout's thread dump showed one
   Python thread; the widgets involved (`PlantDatabasePanel`, `_ThumbnailButton`) start
   no worker without a thumbnail URL.
3. *"`receivers()` grows without bound, therefore emitting the signal is slow."* PyQt's
   `QObject.receivers()` stays at N after N receivers are deleted, but emitting over 20 000
   dead slots took 3.8 ms, linear; deleting 50 fresh receivers with 50 000 dead slots took
   0.1 ms. A receiver-count probe alone was misleading; a 40-round singleton connection
   probe reproduced nothing.

**Key evidence.** A synthetic PyQt6 6.12 probe held N widget receivers connected to one
`pyqtSignal`: after `deleteLater()` + `sendPostedEvents(DeferredDelete)`, the receiver
count stayed N. Emitting the signal, then connecting and deleting **one fresh** receiver,
compacted the dead slots in quadratic time: N=2 000 6.8 ms, N=5 000 41.2 ms, N=10 000
155.5 ms, N=20 000 611.5 ms. Calling `sender.disconnect()` cleared the same 20 000 slots
in 2.4 ms (linear), and the sender stayed usable for new connections. Building a real
`GardenPlannerApp` in one process left 94 dead slots on the `PlantListStore.changed`
singleton and 12 on `UnitsNotifier.profile_changed` per built app (every
`_ThumbnailButton` gallery tile, every panel, every `_UnitSpinBox`). After 300 app
builds, the first `PlantDatabasePanel` creation + `toggle_favorite` emit + delete via
`_reclaim_widgets` took **2.0 s**; with `disconnect()` called after each app's reclaim it
took **0.015 s**. The serial integration run builds thousands of apps before
`test_plant_lists.py`; its two tests are the first there to emit the global
`PlantListStore.changed` and then delete a receiver connected to it. The same review
round found that the new plant-region session sender `PlantRegionState.changed` had to join the
cleanup too: it was connected by every gallery dropdown (reduced from one connection
per
thumbnail tile to one per `CategoryDropdown`), the global search field and each open
search dialog, and its session region/filter state had to be reset after each test.

**Root cause.** Qt 6.12 marks a destroyed receiver's slot dead but leaves it in the
sender's connection list until the list is compacted later, and the compaction triggered
by a receiver deletion after an emit is quadratic in the number of dead entries. The
test harness's `_reclaim_widgets` deleted every top-level widget after every test, but
the process-wide singleton senders (`PlantListStore`, `UnitsNotifier`, and the session
`PlantRegionState` session state) accumulated the dead slots across the serial
suite; the first test to emit one and delete a receiver paid the whole backlog inside
`sendPostedEvents`, crossing the 180 s hang guard.

**Fix.** `tests/teardown_signals.py` (`drop_process_signal_connections()`) disconnects
the live process-wide senders after `_reclaim_widgets` flushes the deferred deletes,
and `reset_process_signal_state()` resets the plant-region session state so it cannot
leak across tests. Gallery tiles connect through their one `CategoryDropdown`, not one
connection per tile. Disconnecting all their connections is linear, leaves the singleton
objects and their state in place, and later widgets connect afresh; the dead-slot list
never exceeds one test's handful of connections. Pinned by
`tests/unit/test_teardown_signals.py`: the store sender drops dead receivers and still
emits to a fresh one, the units notifier drops both signals, the plant-region state
sender is cleaned and reset, repeated connect/delete cycles leave the list empty, and
guards read `tests/conftest.py` to require the cleanup after the `sendPostedEvents` call
and `.github/workflows/ci.yml` to require the serial-order CI step that runs both
originally failing tests together with the teardown tests. The message-handler half of
the issue was the already-fixed pytest-qt capture assertion and its source-reading
meta-test now carries `guard`.

**Lesson.** A `sendPostedEvents(DeferredDelete)` hang whose duration overshoots the hang
guard by the time the call finally returns is a slow C++ destructor, not an event-loop or
thread wait: measure the operation's scaling in isolation. When a test construct connects
many short-lived widgets to app-wide Qt singletons, reclaim the connection lists as well
as the widgets; `QObject.receivers()` keeping dead entries is not itself the cost - the
quadratic compaction on the next receiver deletion after an emit is.
