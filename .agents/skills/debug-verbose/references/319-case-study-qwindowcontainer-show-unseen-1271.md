# Case study: handing an embedded 3D view to the unseen window crashed (#1271)

When the owner had a warm hidden 3D engine and an agent asked for a picture, the same
`Quick3DHost` was handed over to unseen presentation (`container() -> show_unseen()`)
instead of being rebuilt. On a real host the process later died with a Windows access
violation (`0xC0000005` / exit `-1073741819`) while the workspace tests passed: they
used a fake host that only swapped a plain `QWidget`.

- **Wrong theories.** That the fake host exercised the lifecycle; that detaching the
  `QQuickView` with `view.setParent(None)` before `container.deleteLater()` was enough;
  that `container.setParent(None)` or `sip.delete(container)` would release it cleanly.
  All three left the `QWindowContainer` owning or racing the reused view after a
  pending `DeferredDelete`.
- **Evidence.** A subprocess probe on real `Quick3DHost` (`prefer_software=True`,
  offscreen, `processEvents` pump) showed `container -> show_unseen -> close` crashing
  even though `unseen -> container -> close` was fine. The old sequence failed with
  exit -1073741819; detaching the view first, then hiding the container, calling
  `deleteLater()` and flushing `QCoreApplication.sendPostedEvents(container,
  QEvent.Type.DeferredDelete)` exits 0 in every order, on GPU, WARP and offscreen, and
  the old container is retired (`sip.isdeleted`) while a fresh one is made on re-embed.
- **Cause.** `QQuickView` is a native window; `QWindowContainer` owns it. The reused view
  could not be reparented out from under a container that was still alive or waiting
  for deferred deletion.
- **Fix.** `Quick3DHost.show_unseen()` detaches (`view.hide(); view.setParent(None)`)
  before `container.hide(); container.deleteLater(); sendPostedEvents(...)`; no
  `container.setParent(None)` and no `sip.delete`. `_leave_unseen()` clears the
  `_q_showWithoutActivating` property. `tests/ui/test_quick3d_host.py` now runs both
  orders on the real host in a child process and asserts exit 0, the states and a
  closed host.
- **Lesson.** A mock cannot prove a native-window ownership rule. Pin the real widget
  lifecycle in a subprocess so a native crash reports as an exit code instead of
  killing pytest; detach owned windows before deleting their container and flush the
  deferred delete synchronously.
- **Regression pins.** `tests/ui/test_quick3d_host.py::test_the_host_switches_between_unseen_and_embedded_without_dying`;
  `tests/integration/test_agent_render_while_planned.py`.
