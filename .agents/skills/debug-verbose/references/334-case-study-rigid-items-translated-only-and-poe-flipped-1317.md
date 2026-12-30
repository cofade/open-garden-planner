# Case study: rigid items could only translate, and two point-on-edge constraints flipped on drag (#1317)

- **Symptom:** A polygon greenhouse with one corner constrained `POINT_ON_EDGE` to a
  house edge accepted that first constraint by sliding into place. Adding a second
  corner on the same edge immediately reported a conflict and left the greenhouse
  where it was. Dragging the greenhouse by one pixel after the constraints existed
  "fixed" the second link while breaking the first; repeating the drag kept flipping
  which corner sat on the edge. Both constraints could plainly be satisfied by a
  slight turn of the greenhouse.
- **Wrong theories:** Too few solver iterations or too tight a tolerance; the
  conflict scan needing a looser 1.0 cm threshold; the rotation handle being the only
  path that should add a rotation pass; the constants already constraining the right
  edge because the first add succeeded.
- **Key evidence:** `ConstraintGraph.solve_anchored` held only a translation vector
  per item (`positions[uid]`); `POINT_ON_EDGE` called `_set_pos` on `anchor_a`, so a
  rigid polygon could never change which of its corners was being projected, and
  Gauss-Seidel's last constraint won. `DragConstraints._enforce_point_on_edge_positions`
  had a second, per-constraint projection loop that called `item_a.setPos(...)` for
  each constraint in turn, so a one-pixel drag moved the item onto the second edge
  and off the first. In the same file `DIRECT_TYPES` listed `PARALLEL`,
  `PERPENDICULAR` and `EQUAL` as "executed as built: no conflict scan, no solve", and
  Newton skipped them. `CoincidentConstraintTool` found the synthetic edge-midpoint
  anchor from `get_anchor_points()` before it looked for an edge, so clicking a
  rectangle or polygon edge midpoint produced a `COINCIDENT` constraint instead of
  the intended `POINT_ON_EDGE`.
- **Root cause:** The solver's degree-of-freedom model modelled a rigid item as
  2-DOF translation, while the canvas turns items about a canonical pivot and the
  issue's geometry needs 3 DOF. Two more seams drifted from that model: live drag
  enforced constraints with a second sequential projector, and orientation/EQUAL
  relations were exempted from the shared residual path instead of being residuals.
- **Fix:** Rigid items solve as translation plus optional rotation around canonical
  `apply_rotation` pivots supplied by `measure_snapper.constraint_solver_metadata`
  (translation-only stage first; rotation stage only when needed). One residual
  definition (`constraint_scalar_residual()`, with `ANGLE_RESIDUAL_SCALE = 100` and
  modulo-π orientation wrapping) serves the solver, conflict scan and panel, and
  Newton now includes `PARALLEL`, `PERPENDICULAR` and `EQUAL` with `rcond=1e-8` for
  rank-deficient rows. `DIRECT_TYPES` is empty; `_proposed_geometry()` evaluates the
  feasibility/conflict scan against the plan's proposed moves, rotations and vertex
  edits, and a non-converged committed add is refused with the plan, graph and both
  history stacks untouched. The live point-on-edge drag is now one joint component
  solve per frame with the dragged items free, cursor as warm start, and rotation
  re-derived from the press-time angle (non-convergence leaves the pointer position
  alone). Rotations are applied through canonical `apply_rotation` and carried in one
  undo step with plant children and bound reference points
  (`MultiRotationCommand`, `ConstraintFollowCommand` and the constraint/move/rotate
  commands). The point-on-edge picker ignores synthetic edge midpoints in favour of
  the edge, keeping true corners within the snap radius.
- **Lesson:** A solver's DOF model is a product contract, not an internal detail. If
  the renderer and commands treat an item as a rigid pose about a canonical pivot, the
  solver must expose that rotation variable and use that same pivot, or a constraint
  set that is plainly feasible will be reported as conflicting. Never add a second
  per-constraint enforcement loop for dragging: solve the same system jointly and
  leave the pointer position alone if it does not converge. Make every constraint type
  share one residual function and scale, and apply proposed geometry before
  trial-checking; "satisfied by a special command" types otherwise become silent
  exceptions that later edits break. Pin the issue's literal gesture — two
  `POINT_ON_EDGE` adds, a one-pixel drag, and the edges' scene-space endpoints — not
  just single-constraint unit cases.

## Follow-up: independent senior review findings (#1317, PR #1326)

- **Symptoms:** Dragging the house that owns the edge (or a third item linked by
  `DISTANCE`) snapped straight back while agent `move_object` moved it; a bed that
  translated and rotated on a drag undid its carried plant 57.89 cm off; adding or
  editing an `EDGE_LENGTH` on a polygon with any inter-object constraint was refused;
  a custom ridge was overwritten when a type change was undone.
- **Key evidence:** `drag_constraints.py` entered the joint solve whenever any
  `POINT_ON_EDGE` existed in the component and pinned every non-dragged item;
  `canvas_view._finalize_drag_move` appended a rotated bed's carried plants to
  `item_deltas` although `MultiRotationCommand` already owned them (invisible on
  execute, exposed by reverse-order compound undo); `_deform_active_items` excluded
  any item with an inter-object constraint; `ChangeObjectTypeCommand` re-ran
  `update_linked_ridge` on undo.
- **Fixes:** Scope the joint drag solve to dragged `anchor_a` owners whose target is
  not dragged; pass `exclude_children` IDs from `rotation_children` into the move
  command's child expansion; allow vertex deformation when `uid in with_intra`;
  snapshot and restore linked-ridge points on type-change undo; include
  `_partner_rotations` in the `RotateItemCommand` group guard; normalize non-dict
  `metadata` to `{}` on load.
- **Lesson:** Test every role in a constraint component (point owner, edge owner,
  third neighbour) and both orders of mixed intra/inter constraints; verify compound
  edits through undo/redo, not only forward execute. See lesson
  `constraint-drag-roles.md`.

## Senior round 2 follow-up (#1317, PR #1326)

- **Symptoms:** Dragging anchor_a (the greenhouse) with a free downstream
  `COINCIDENT`/`DISTANCE` neighbour froze the pair or teleported the greenhouse;
  adding a polygon's first `EDGE_LENGTH` with a free inter-object partner was still
  refused, and an infeasible first edge length against pinned corners reported no
  conflict; rotating a bed over a stationary plant left the plant unlinked.
- **Key evidence:** `_enforce_point_on_edge_positions` still pinned
  `set(item_map) - free_ids` across the whole connected component, including the free
  follower; `find_conflicting_constraints()` recomputed `_deform_active_items` after
  the `finally` that removed the trial constraint, so the first intra-object trial
  lost its vertex DOF; `MultiRotationCommand` lacked the `_membership_change_for_move`
  lifecycle present in every sibling command.
- **Fixes:** Build a scoped `ConstraintGraph` containing only constraints whose
  endpoints are the dragged anchor_a owners plus hard-pinned items
  (construction/FIXED/locked/reference-point carriers) or their incidence reference
  owners (`anchor_b`/`anchor_c`); compute `active_deformable` inside the trial while
  the trial constraint is still in the graph; reconcile/restore bed membership in
  `MultiRotationCommand`.
- **Lesson:** A partial fix must audit the whole mechanism, not only the probe's
  case: scoping a drag pass means scoping both its items and its constraints, and a
  trial/conflict scan must share the exact active-variable set of the solve it
  mirrors. Audit sibling commands for shared lifecycles (membership, children, undo).

## Senior round 3 follow-up (#1317, PR #1326)

- **Symptom:** Adding a first `EDGE_LENGTH=200` to a polygon with a free
  `COINCIDENT` partner passed the new SR-003 test yet left the partner behind with a
  `100.0 cm` residual; with a `POINT_ON_EDGE` whose `anchor_c` referenced the moved
  vertex, the add short-circuited and left POE broken by `35.36 cm`.
- **Key evidence:** `DragConstraints.compute_edge_length_constraint_moves()` unpacked
  `_item_moves, vertex_moves, rotations = compute_constraint_solve_moves(...)` and
  returned `[], final_vertex_moves, rotations`; `has_other_touching` matched only
  `anchor_a`/`anchor_b` at the moved vertex index and ignored `anchor_c` and
  item-level constraints. The test asserted only `edge_length` and never
  `_all_satisfied(scene)` or the partner's movement.
- **Fix:** Return the solver's `item_moves`; treat any constraint referencing the
  edited item on `anchor_a`/`anchor_b`/`anchor_c` as touching so the component
  solver runs; strengthen the test with full-satisfaction, moved-partner, exact
  undo/redo and `anchor_c` POINT_ON_EDGE coverage.
- **Lesson:** A positive constraint-add test must assert the whole graph is
  satisfied and every expected partner moved, plus undo/redo — an edge-length check
  alone hides a dropped partner move.

## Senior round 4 follow-up (#1317, PR #1326)

- **Symptoms:** Adding `EQUAL(A_fixed, B_rect)` left a `50.00 cm` residual on B's
  existing `COINCIDENT` constraint at 0° and 30° (also on redo); a plant-bearing
  `RAISED_BED` moved the bed `-50 cm` while the carried plant moved `+50 cm`
  (`100 cm` drift); `2xPOINT_ON_EDGE` on a rotated greenhouse broke by `9.40 cm`.
- **Key evidence:** `AddConstraintCommand` stored plan resize callbacks (EQUAL /
  rectangle EDGE_LENGTH) in `_item_rotations`, applied `_item_moves` before them,
  and undid rotations forward. The trial had run the resize first, so solver moves
  were computed against post-resize geometry, but execute replayed move-then-resize
  and the resize overwrote `pos()`. Bed-child deltas used the post-resize old
  position (`new - pos_after_resize`), pushing plants opposite to the resize shift.
- **Fix (round 4 attempt, partly wrong):** Added `ConstraintPlan.plan_resizes`;
  `AddConstraintCommand` executes `plan_resizes -> item_moves -> canonical rotations
  -> vertex moves -> carried children`, reverses that on undo. It also captured
  pre-resize parent positions for child deltas — which round 5 proved wrong.
  `_proposed_geometry` uses the same order. Also exclude the command's own
  constraint id when deciding whether another constraint touches the edited item in
  `compute_edge_length_constraint_moves`.
- **Lesson:** When a command bundles multiple geometry transforms, its execute and
  undo order must mirror the trial that computed the solver moves. Pin
  EQUAL-on-constrained-shape and plant-bearing fixtures with full-graph satisfaction,
  relative-position and undo/redo assertions.

## Senior round 5 follow-up (#1317, PR #1326)

- **Symptoms (isolated probes on `868d1940`):** a `90°`-rotated `RAISED_BED`
  expanded by `EQUAL` flung its centre plant from `(1050, 1050)` to `(950, 1150)`
  (50 cm outside the bed, `parent_bed_id=None`); a `0°` right-pinned `EQUAL` shrink
  flung the plant to `(1250, 1050)` (50 cm outside); a `90°` move+rotate `EQUAL`
  bed landed the plant 50 cm off centre. The round-4 test missed it because an
  unrotated left-pinned expansion happens to have `new_pos == pre_resize_pos`.
- **Key evidence:** the round-4 "pre-resize net delta" substituted
  `pre_positions[id(item)]` (pre-resize local origin) for the solver's post-resize
  `old` position. A centre-preserving resize shifts `item.pos()` by
  `-(new_rect_center - old_rect_center)` in unrotated local coordinates while
  keeping the scene centre fixed, so that substitution injected the local-origin
  shift into world-space child deltas and paired a pre-resize `old_pos` with the
  post-resize canonical local pivot.
- **Fix:** drop `pre_positions`/`net_moves`. Apply `plan_resizes`, then capture
  `_capture_rotation_child_moves(self._item_rotations, self._item_moves)` and
  `_capture_bed_child_moves(self._item_moves, exclude_ids=...)` from the
  post-resize `item_moves` before applying moves/rotations: `new - old` is the exact
  world-space translation and rotations pivot on the post-resize scene centre.
  Replaced the single test with a parametrised matrix (0° expand, 0° right-pinned
  shrink, 90° rotated expand, 90° move+rotate) asserting the bed-local offset from
  the bed's scene centre, `parent_bed_id`, full-graph satisfaction and exact
  undo/redo.
- **Lesson:** A centre-preserving resize is a local-origin change, not a world
  translation of the item; derive child deltas from the solver's post-resize
  `new - old` pair and capture children after applying the resize, never from
  pre-resize `pos()`. Test rotated, shrunk and move+rotate parents, not only the
  one orientation where the local-origin shift cancels.
