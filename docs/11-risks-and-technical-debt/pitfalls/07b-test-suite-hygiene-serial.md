# Pitfalls: test-suite hygiene and isolation — serial-suite teardown

One entry per lesson, each under its permanent `PF-<AREA>-<NN>` ID. Each entry gives its rule, the test that pins it, its sources and its status. Index: [§11.4](../README.md#114-known-development-pitfalls).

### PF-TST-46

- **Rule:** A serial suite that builds an app per test drops dead Qt slots on process-wide senders after the teardown's deferred-delete flush with `tests/teardown_signals.drop_process_signal_connections()`; never raise the test timeout or skip the test.
- **Pinned by:** `tests/unit/test_teardown_signals.py::test_the_store_sender_drops_dead_receivers_and_keeps_its_state`; `tests/unit/test_teardown_signals.py::test_the_reclaim_fixture_clears_the_process_senders_after_the_flush`
- **Source:** #1262 (debug-verbose case study 313).
- **Status:** standing
- **Legacy:** none (new entry)

Qt 6.12 keeps destroyed receiver slots dead on their sender and compacts the list quadratically
on the next deletion after an emit (20 000 dead slots 0.61 s; `disconnect()` 0.0024 s). Built
apps left ~94 dead connections on `PlantListStore.changed`, ~12 on `UnitsNotifier` and a
connection per gallery dropdown on `PlantRegionState.changed` (#1250) per app; the serial
suite timed out (>180 s) inside the deferred-delete flush in `test_plant_lists.py`.
`_reclaim_widgets` drops the senders' connections after the flush and resets the region
session state; see §8.10.20. The `test-perf` CI job runs the two regressed tests and the
teardown tests together in one serial `-n 0` process.
