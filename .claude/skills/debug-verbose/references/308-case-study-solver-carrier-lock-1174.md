# Case study: a solver follower carried a plant on a locked layer (#1174)

Moving a bed whose plant sits on a locked layer was refused, but moving a
constrained object that made the solver move that bed still moved the plant.

- **Initial explanations.** The lock preflight on the requested movers looked
  complete: `move_objects` / `move_object` resolved every requested item and
  refused a locked layer. The plant was not selectable, so the mouse could not
  pick it. The command that carried bed children was assumed to be the only
  movement path, and it was assumed to run under the same checks.
- **Evidence.** A constrained mover with no children was moved by
  `move_objects`; the solver moved a different bed in its component, and the
  bed's external plant moved too. The requested-mover preflight passed because
  that mover carried nothing. The undo depth and the plan hash changed although
  the same bed refused a direct move. `ConstraintFollowCommand` captured the
  follower bed's children in `_capture_bed_child_moves` and applied them with no
  layer check.
- **Cause.** The guard validated the REQUEST, not the WRITE. The solver creates
  a second movement set after the request is accepted, and the follower command
  carried it without the bed-carrier preflight. The same class of hole appeared
  in three places: the agent move tools' constraint solve, the mouse drag's
  solver follower, and a Properties-panel X/Y move that built its own command.
- **Fix.** Run `require_carried_children_unlocked` over the ACTUAL moves before
  the follower command executes (`ui/operations/constrained.py`), over the
  drag's tracked moved set after the solver and its child loop
  (`drag_constraints.py`), and over the panel's item plus propagated deltas
  before it builds its command. A refusal is `carries_locked`, reverts the
  gesture or trial, and pushes no undo step.
- **Lesson.** A lock or policy check belongs at the boundary of what will be
  written, not at the boundary of what was asked. Every second movement path
  (a solver follower, live drag propagation, a panel's direct command) needs
  the same preflight after it computes its own move set.
- **Regression pins.** `test_a_solver_following_bed_refuses_a_locked_plant`
  (`move_objects` and `move_object`), the nudge and constrained-follower GUI
  cases in `tests/integration/test_locked_layer_protection.py`, the real-MCP
  case in `tests/integration/test_agent_selection_editing.py`, and the panel
  X/Y case.
