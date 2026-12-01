# Case study: a render driver died reading its own photo, not in the 3D engine (#835, 2026-12-01)

**Symptom.** The first GPU run of `test_agent_3d_control_render.py` (agent parity P4) failed
with `AssertionError: exit 3221225477`: `0xC0000005` in the driver child
`view3d_control_driver.py`, and no `result.json`. The scenario drives a mode switch, a
ground overlay, a 1080p photo and an MP4 tour through the agent's operations, so every
step was a suspect: the new recording writer, the Qt Quick 3D teardown, the driver's
`del app` before the result was written.

**Wrong theories.**

1. *The recording*: a writer parented to the capture coordinator and `deleteLater`'d
   from the recorder's `finished`, with a delivery thread still running.
2. *Teardown order*: the driver is the only one that does `del app` (destroying the
   `QApplication` while the window and its `QQuickWidget` live) before it writes
   `result.json`, which matched "result.json never written".

Both were plausible, and neither was tested before the instrumentation said where it died.

**Key evidence.** `[CTL]` prints after each step plus `faulthandler.enable(file=...,
all_threads=True)` in the driver:

```
[CTL] photo saved
Windows fatal exception: access violation
Current thread ...:
  File ".../view3d_control_driver.py", line 83 in scenario_control
```

Line 83 was the driver's own read-back of the photo, after the product had written it:
`np.frombuffer(image.convertToFormat(Format_RGB888).constBits().asstring(n))`. A plain
`QT_QPA_PLATFORM=offscreen` script with that one expression on a 1920 x 1080 image died the
same way on the first try: no GPU, no engine, no recording.

**Root cause.** `convertToFormat(...)` returns a new Python-owned `QImage`; nothing holds it
once `constBits()` has returned a `sip.voidptr` into its buffer, so CPython frees the image
(and its ~6 MB buffer) before `.asstring()` copies from
that pointer. A `voidptr` does not keep its owner alive.

**Fix.** The driver reads the photo through `read_photo()`, which uses the product's
`quick3d.offscreen.image_rgba` (it binds the converted image to a name before it reads the
bits). The test asserts exactly what it did (1920 x 1080, not flat, a 90-frame 1280 x 720
MP4) and passed 4 of 4 on the GPU; `faulthandler.enable()` stays on in the driver so the
next native crash prints a Python stack in the test's failure message. Pinned without a GPU
by `tests/unit/test_view3d_control_driver.py` (the read in a child process on 1080p PNGs;
the old expression in `read_photo` turns it red with `exit 3221225477`).

**Lesson.** When a render-tier child dies natively, turn on `faulthandler` with a file
before theorising about the engine: the crash was in the test's own five lines. Never chain
`.bits()` / `.constBits()` onto a temporary `QImage` (`convertToFormat`, `scaled`, `copy`,
`toImage`): bind the image to a name for as long as the pointer is read.
