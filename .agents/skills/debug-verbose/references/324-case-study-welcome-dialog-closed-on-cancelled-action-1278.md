# Case study: the Welcome dialog closed when New Project or Open Project was cancelled (#1278)

Clicking New Project or Open Project on the startup Welcome dialog and then
cancelling the size dialog or the file picker closed the Welcome dialog as well,
leaving the user on the main window with the old plan and no visible explanation.

- **Wrong theories.** A missing signal connection or a refused start-up handler;
  the existing `test_startup_welcome.py` stubs that replaced the handlers with
  recorders; a modal parent or window-modality problem. None explained it: the
  handler stubs were reached and did nothing, and the dialog still disappeared.
- **Evidence.** `WelcomeDialog._on_new_project` and `_on_open_project` emitted
  their request signal and then called `self.accept()` unconditionally, while
  the application handlers returned nothing and did nothing on cancel. Clicking
  the real button with the handlers stubbed to cancel left `dialog.result()` as
  `Accepted` and the dialog hidden. The old integration tests emitted
  `new_project_requested` / `open_project_requested` directly, bypassing those
  button slots and therefore never seeing the bug.
- **Cause.** The Welcome dialog decided its own closing on the click instead of
  on whether the action it started actually created or opened a plan.
- **Fix.** `WelcomeDialog`'s two button slots only emit their request. In
  `GardenPlannerApp._show_welcome_dialog`, local closures call `dialog.accept()`
  only when `_on_new_project()` or `_on_open_project()` returns `True`. Both
  handlers now return `bool`: `False` on a cancelled discard prompt, a cancelled
  size dialog or file picker, or a refused `new_plan`; `True` once the plan was
  created or the chosen path was handed to `_open_project_file` (a later load
  failure is reported on the main window, as before).
- **Lesson.** A dialog opened from another dialog closes from the result of the
  action, never from the button click; a test that emits the child signal directly
  bypasses the very slot that closes the parent. Click the real button and keep
  the real handler in the test.
- **Regression pins.** `test_a_cancelled_welcome_action_leaves_the_welcome_dialog_open`
  and `test_a_completed_welcome_action_closes_the_welcome_dialog` in
  `tests/integration/test_startup_welcome.py` (both `open` and `new`
  parameterisations, real handler and real Welcome button).
