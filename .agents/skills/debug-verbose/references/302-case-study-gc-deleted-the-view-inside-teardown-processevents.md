# Case study: a collection deleted the test's view inside pytest-qt's teardown processEvents (package 2 of #810, 2026-12-01)

**Symptom.** Every full run (`pytest tests/ -n 4`) at the package-2 head lost xdist worker
gw2 at the same place: `test_constraint_tool_mixed_constraints.py::test_rectangle_resize_refuses_to_displace_fixed_item[0]`
PASSED, then `Windows fatal exception: access violation` with only
`pytestqt/plugin.py line 220 in _process_events` (called from `pytest_runtest_teardown`,
line 202, the FIRST teardown `processEvents()`, before pytest-qt closes anything) on the
stack. 4 of 4 runs. The test alone, all of `tests/unit` at `-n 4`, gw2's exact 8 074-test
sequence replayed under `-n 1` (with only its files collected, and with all of `tests/`
collected) and the same replay under 16 CPU burners all passed.

**Wrong theories.**

1. *A timer, `deleteLater` or status-bar callback armed by the new refusal code.* The
   added lines of the whole range (`git diff 02f650d6 f7b80169 | grep '^+'`) contain no
   `singleShot`, `QTimer`, `deleteLater`, `connect` or `exec`; the crashing test's own path
   (the rectangle size probe) did not change.
2. *Load or timing.* The replay ran in under five minutes and at 16 burners alike and
   never crashed; the full run reached the test in about the same time.
3. *A selected group left in the scene by the new `lock_group_member` cases.* Deleting a
   scene with a selected item does emit `selectionChanged` during destruction, but 300
   stress rounds under `PYTHONMALLOC=debug` did not fault.
4. *Forcing collections finds it* (`gc.collect()` before and after every teardown,
   `gc.set_threshold(1)`). Both collect OUTSIDE event delivery, which is exactly what
   removes the garbage this crash needs.

**Key evidence.** A scratch plugin traced events and collections during that teardown
(an instrumented run then passed, as a heap-layout crash does): `gc start gen=1`, then
twelve `QWidget ... 16` (`QEvent::Destroy`), `QDialog HideToParent` and scroll-area
`ChildRemoved` before `gc stop collected=3805`: the collector was destroying the test's
`CanvasView` from inside `processEvents()`. A teardown probe printed
`before=[True] after_collect=[False]` for every test of the file: pytest-qt's
`qtbot.addWidget` keeps only `weakref.ref(widget)`, so once the test function returns the
view (a cycle through its tools, scene and slots) is cycle-only garbage. A plugin that
runs `gc.collect()` inside the delivery of an event to the view's viewport showed
`collected 391; view alive [False]` - the view deleted under Qt's delivery.
The faulting module of the crash reports was `sip.cp311-win_amd64.pyd` at
`0x1224d`, inside the object-map hash probe: memory corrupted by that use-after-free.
`git bisect` (full runs; c08 was polluted by a modal hang that predates `ca3bfcef`):
c12 and c15 clean once each, c16 `23d8c3ac` crashed. That commit only adds four test
cases upstream in gw2's chunk - the AMPLIFIER that moves an allocation-count-driven
collection into this teardown, not the cause.

**Root cause.** A harness gap: pytest-qt's teardown delivers events to widgets that only
reference cycles keep alive, and any automatic collection that starts inside that
delivery has sip delete the widget Qt is delivering to. The product holds its view
strongly (`GardenPlannerApp.canvas_view`); only tests drop it.

**Fix.** `tests/conftest.py` wraps `pytest_runtest_teardown` (`wrapper=True, tryfirst=True`,
outside pytest-qt's wrapper) in `tests/teardown_gc.no_automatic_collection()`: no
AUTOMATIC collection starts during the teardown, `_reclaim_widgets` included; pytest-qt
closes and `deleteLater()`s the widgets and Qt deletes them, so the wrappers left in cycles
are freed by the next automatic run without touching a widget under delivery (an explicit
`gc.collect()` still runs). An explicit `gc.collect()` at the end of every teardown was
measured and left out: 1 255 unit tests at `-n 2` took 152.6 s and 152.8 s with it against
37.7 s and 39.3 s without. A probe that
lets an automatic collection start inside the delivery to the viewport printed
`view alive [False]` with the old conftest and `[True]` with the fix. The first attempt,
holding the widgets strongly, was wrong: the full run then failed two
`test_preferences_layout.py` tests with `RuntimeError: wrapped C/C++ object of type
PreferencesDialog has been deleted` in pytest-qt's `_close_widgets` - a held wrapper keeps
pytest-qt's weak reference alive after Qt deleted the dialog with its parent. Pinned by
`tests/unit/test_teardown_gc.py`: a cycle-only registered widget dies in any collection
(the hazard), the pause stops automatic runs and restores the collector's state, and the
conftest's implementation sits outside pytest-qt's in pluggy's call order, and the probe
(`test_the_view_survives_an_allocation_inside_a_teardown_delivery`): under the pause an
allocation-triggered collection inside a delivery to a cycle-only view's viewport leaves
the view alive (red 5 of 5 with the pause disabled). Only that half runs: the unpaused half
is the use-after-free itself. Pitfall PF-TST-44, §8.10.20.

**Lesson.** A crash under `_process_events` with no Python frame above it, at the same
test every run but never in a replay, is a lifetime bug whose trigger is the collector's
allocation count: ask what in that teardown is ONLY cycle-garbage (`weakref` + `gc.collect()`
in a teardown wrapper answers it in one run), and reproduce by letting a collection start
INSIDE event delivery, not around it. Bisecting such a crash finds the commit that moves
the collection; name it the amplifier. Do not "fix" a weak reference in someone else's
harness by holding the object: the weak reference is how that harness learns the object
is gone.
