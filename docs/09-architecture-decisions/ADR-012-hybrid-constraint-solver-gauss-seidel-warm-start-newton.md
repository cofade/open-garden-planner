---
id: ADR-012
title: "Hybrid Constraint Solver (Gauss-Seidel warm-start + Newton-Raphson refinement)"
status: "Accepted (Phase 11 — issue #140)"
legacy_anchor: adr-012-hybrid-constraint-solver-gauss-seidel-warm-start--newton-raphson-refinement
---

# ADR-012: Hybrid Constraint Solver (Gauss-Seidel warm-start + Newton-Raphson refinement)

**Status**: Accepted (Phase 11 — issue #140)
**Context**: The original solver was a pure Gauss-Seidel relaxation loop. It resolves every constraint by a 1D projection along its own geometric direction. This works for decoupled systems but diverges on coupled ones — the canonical failure is two `EDGE_LENGTH` constraints sharing a vertex, where the feasible position is the intersection of two circles. Users reported that constraining edge A to 4.53 m and adjacent edge B to 5.00 m left edge A drifting to 5.21 m (both constraints geometrically satisfiable).
**Decision**: Keep Gauss-Seidel as a fast warm-start, then run damped Newton-Raphson refinement (`constraint_solver_newton.py`) when the residual exceeds tolerance. Add a closed-form circle-circle fast path for the shared-vertex case. Add `numpy` as an explicit dependency (`>=1.24`) for `linalg.lstsq`.
**Alternatives considered**:
- *Pure geometric closed-form* — would need a case per constraint-pair (O(16²)); brittle and high-maintenance.
- *scipy.optimize* — adds ~40 MB to the installer for a problem numpy solves in <20 variables.
- *Analytic Jacobian* — a nice-to-have optimization, but numerical central differences cost microseconds; deferred as TD-008.
**Consequences**: Robust behaviour for user-built CAD sketches (matches SolveSpace/Onshape expectations). +1 runtime dependency (numpy). Jacobian is numerical, not analytic — mild perf ceiling, no correctness impact. See §8.12 for the full solver architecture.

**Addendum (Audit A5, #457, 2026-10-13).** Shared presentation is an immutable,
enum-keyed registry in `ui/constraint_presentation.py`: icon, RGB color, translated
detail/tooltip/row templates and target display conversion. Panel rows consume it;
the established `ConstraintListItem` translation context is preserved. Geometry,
residuals and satisfaction evaluation remain separate. Injecting UI callbacks into
the solver or rewriting its per-type mathematics was rejected: presentation
exhaustiveness does not establish geometric equivalence. No dependency or file-format
change. Enum, independent rendering, runtime German and panel/history tests pin the
extraction. Numerical oracles assert physical residuals, feasibility, pinned state
and exact conflict IDs, rather than an arbitrary iteration count. A no-variable
Newton call must evaluate residuals before reporting convergence; incompatible
pinned anchors are not a solved system. The fresh eight-mutant sample and its test
selection are recorded in `audits/2026-10/audit-2026-10-a5-evidence.md`; historical mutmut counts
are not a current full-suite measurement.

**Addendum (CAD-precision package, #669/#670, 2026-10-31).** The incidence path had
drifted into three answers to one question, and the trial answered a different question
than the application. Six decisions, each pinned:

1. **One residual.** `constraints.incidence_error(type, a, b, c, target)` is the single
   definition of the `POINT_ON_EDGE` / `POINT_ON_CIRCLE` / `TANGENT` residual. The
   Gauss-Seidel pass, `find_conflicting_constraints` and `ConstraintsPanel._is_satisfied`
   call it; the panel previously fell through to an anchor-to-anchor distance and painted
   satisfied constraints red (#669).
2. **One tolerance pair.** `DISPLAY_TOLERANCE_CM = 0.1` is what the panel reports;
   `APPLY_TOLERANCE_CM = 0.05` is what a *committed* application solve targets
   (`validate_constraint` and `_compute_constraint_solve_moves`). Live drags keep the
   cm-scale tolerance: they run per mouse frame and a sub-millimetre chase is invisible
   while the cursor moves. A constraint the user adds therefore meets the precision the
   panel then displays (#670 cause 4).
3. **A trial joins a component, it does not re-solve the plan.** `validate_constraint`
   restricts positions, offsets, deformable items and pins to the connected component the
   trial link creates. A knowingly violated constraint in an unrelated component is not a
   reason to refuse a satisfiable one (#670 cause 1). **The application and the conflict
   scan answer the same scoped question:** `_compute_constraint_solve_moves()` (and the
   edge-length path) accept the trial's component, `find_conflicting_constraints()` scopes
   its solve and its rescan to that component, and `_constraint_reference_pins()` supplies
   the same pins to the trial, the dialog and the applied solve. The dialog's 1.0 cm
   threshold is a separate, deliberate question — "would this visibly distort an existing
   relation?" — not the application's convergence tolerance.
4. **The trial pins what the application pins.** One rule,
   `CanvasView._constraint_reference_pins`: B stays still (A moves to B) unless A
   is always pinned (construction geometry, or a FIXED constraint), or both
   anchors share a VERTEX-DEFORMABLE item (polygon/polyline). A self-constraint on
   a rigid shape pins that shape, so the solver cannot translate it; if the
   constraint is a self `EDGE_LENGTH`, the solver makes no move at all (a rigid
   edge length changes through a resize, not through the positional solver), and
   the distance dialog and the Properties resize refuse that edit with a
   translated message. It feeds the feasibility trial and every application
   surface, and `solve_anchored()` only injects a `FIXED` item that the solve
   actually contains, so an out-of-component locked pair cannot make a scoped
   trial non-convergent (#670 causes 1–2).
5. **Reconstruct resolved state from deltas, symmetrically.** `find_conflicting_constraints`
   rebuilds every vertex as `pre-solve vertex + item delta + vertex delta`. A polygon that
   translated rigidly has no vertex delta, which is exactly when the old reconstruction
   evaluated its pre-solve position (#670 cause 3).
6. **An edge reference is an index, not a direction.** `measure_snapper.resolve_anchor_point`
   (and `anchor_offset_table`) matches polygon/polyline edge anchors by `anchor_index`,
   because their `EDGE_*` type is re-derived from the current dominant axis. Dimension
   lines, drag enforcement and the solver's offset table all use it (#670 cause 6), and
   `POINT_ON_EDGE` resolves its third anchor through the same vertex-aware helper the rest
   of the solver uses (#670 cause 5).

No `.ogp` format change: FIXED targets are **re-derived on every load** from the loaded
item's own `pos()` — the shape serializers fold the Qt translation into the geometry, so a
saved target names a frame the reload no longer has; only a target captured after loading
is truthful (round-2 review). Tests: `tests/unit/test_incidence_consistency.py` (all six
causes plus the panel residual definitions and the precision pair) and
`tests/integration/test_cad_precision_integrity.py` (the real add-constraint path: an
unrelated broken component neither moves nor raises a dialog, a cross-component trial the
trial rejects is reported by the conflict scan, a locked pair at non-zero `pos()` does not
block a compatible link, a point-on-edge added through the view lands on the edge and shows
satisfied, and a lock on a MOVED item keeps its scene geometry through save → drag → save).
The four application surfaces (add, Properties resize, distance edit, vertex-drag correction)
share the component scope, and each has an integration test with an unrelated broken
component; the new-constraint surfaces also share the pin rule.

**Addendum (rigid shapes and topology, #670 review).** "Same item" does not mean "can
deform its vertices": `measure_snapper.is_vertex_deformable()` is the one predicate for
polygons/polylines. The pin rule leaves a self-constraint's item free only when it is
vertex-deformable; the solver MEASURES a self-constraint on a rigid item but never moves the
item — moving it translates both anchors, so every iteration re-applied the full correction
(measured before the fix: a 200 cm top edge edited to 400 left the edge at 200 and moved the
item to −4000 cm). The measured residual still counts towards convergence, so the trial
refuses an unsatisfiable one and the conflict dialog fires, while Newton does not receive it
(a translation-invariant residual would floor the refinement). A rigid shape's edge length
follows its size, not the solver, so the distance dialog and the Properties resize both
refuse that edit and ask the user to remove the constraint before resizing.
Vertex insert/delete renumber indexed anchors (`CORNER`, `ENDPOINT` and `EDGE_*`) through
`AddVertexCommand`/`DeleteVertexCommand`, which capture a before-state and restore it on
undo; the Agent API, GUI and undo/redo share that invariant. A corner edit also reconciles
bed membership in the same undo step (`ReconcileBedMembershipCommand`), so a plant left
outside a chamfered bed is unlinked — and relinked on undo — rather than staying attached
to geometry it no longer touches.

**Addendum (replacement identity, #668).** A command that rebuilds a shape (`inherit_item_identity()`
in `core/item_look.py`) keeps the source's UUID, name, metadata copy, parent/child links,
layer, stack rank, label flags and transform — including the stored `rotation_angle` the
serializer reads, which `setRotation()` alone does not update. Identity does not extend to
topology: a corner edit replaces one vertex with two and renumbers every later indexed
anchor (`CORNER`/`ENDPOINT` **and** `EDGE_*` midpoints), and a trim turns a closed shape
into an open line. Those edits are **refused** when the item carries any indexed anchor
(corner edits) or is a plant-parent / carries any constraint (trim), with a translated
status message, rather than silently retargeting an anchor or attaching a bed's records to
a fence.

**Addendum (2026-10-23, issue #552 — FIXED closes the panel path).** The canvas
drag, arrange and vertex paths honoured FIXED; the Properties panel X/Y fields
did not (an empty propagation set fell through to a plain `MoveItemsCommand`,
a data-integrity defect: the moved position is what a save writes). The panel
now refuses the edit when `_is_item_fixed`, restores the pinned values and
explains why. Lock/Unlock lives in the item right-click menu, backed by the
existing `AddConstraintCommand` / `RemoveConstraintCommand` with
`AnchorType.CENTER` (no second lock state, no new persisted field), and a
`ItemIgnoresTransformations` padlock badge re-derived by the scene constraint
refresh and after load, including unselected objects. PositionLockMixin shares
this behavior across shapes, paths, curves and text.

**Addendum (2026-10-30, PR #649 owner manual step 5).**
**Status:** Shipped in v1.34.9 (PR #649) after owner manual acceptance on 2026-10-30.

Creating an
inter-object PARALLEL or PERPENDICULAR relation is an automatic rotation,
so it must honor FIXED before the rotation-only command is executed.
Both tools use `_plan_edge_rotation`: existing orientation constraints form
a co-rotation group, and one FIXED member pins the group. Preserve the usual
second-object preference where possible, then try the other free group.
Never rotate one group relative to itself and thereby break an existing
orientation relation. If no group is free, refuse before graph, geometry or
history changes and explain how the user can unlock/remove a constraint.
An already satisfied relation is allowed without rotating either object.
The canonical rotation applier and AddConstraintCommand still provide the
single undo step. No persisted lock angle or new file-format field is needed.

The picked scene-space edge vectors are the correctness oracle: dot product
zero for perpendicular, cross product zero for parallel. A polygon's edge
need not align with its bounding-box axis, so comparing item rotation angles
would miss the owner's suspected wrong-edge result. The numeric reproduction
proved the FIXED violation; it did not reproduce parallel selected edges.
A later visual probe did identify a wrongly attached indicator: the resolver
used index-only matching for all shapes, but every rectangle edge has index 0.
Only polygon/polyline vertex edges use that dynamic-classification fallback;
rectangle, ellipse and circle edge anchors match their unique edge type.
The connector itself is asserted against the selected edge midpoints.
`tests/integration/test_orientation_constraint_locks.py` pins these contracts,
including the real toolbar/viewport and save/reload path.

**Addendum (rigid-pose constraint solving, #1317, 2026-12-30).** The solver could
only translate rigid items, so two `POINT_ON_EDGE` constraints on one polygon were
unreachable: the second add conflicted and the next drag flipped which constraint
held (#1317). The fix makes a rigid item's pose translation plus rotation about its
canonical pivot, without changing the solver's two-phase architecture.

1. **Rigid pose, rotation only when needed.** Stage 1 remains a translation-only
   Gauss-Seidel and Newton pass. When its residual still exceeds tolerance, stage 2
   unlocks rotation for unpinned rigid items that have a pivot, reruns Gauss-Seidel
   with orientation projections and finishes with Newton over translation and
   rotation variables. A single `POINT_ON_EDGE` therefore still translates only, and
   a vertex-deformable polygon deforms per vertex whenever it carries an intra-object
   constraint (even alongside inter-object constraints, so mixed `EDGE_LENGTH`/`ANGLE`
   edits stay feasible); a polygon with only inter-object constraints stays rigid and
   keeps its shape.
2. **One canonical pivot and one rotation convention.** `constraint_solver_metadata`
   in `core/measure_snapper.py` derives each eligible item's local pivot
   (`rect().center()`, else `boundingRect().center()`), edge endpoints and fallback
   EQUAL sizes from the live items. The pivot is the one `geometry_apply.apply_rotation`
   turns around; rotating an anchor offset is `pivot + R(θ)·(offset − pivot)` in Qt's
   convention. Solver rotations are applied through that canonical `apply_rotation`,
   so bookkeeping, origin re-pinning and child geometry cannot drift. The metadata is
   derived on every solve; no pivot is persisted and there is no file-format or
   dependency change. A carried `CircleItem` child rotates its scene centre, not its
   raw `pos()`, back into its own position frame.
3. **First-class residuals with one scale.** `constraint_scalar_residual()` is the
   shared measure: positional types report centimetres, ANGLE reports
   `|acos(cos) − target| × 100`, PARALLEL/PERPENDICULAR report the modulo-π edge-angle
   error × 100, and EQUAL reports the size difference in centimetres. The solver,
   `find_conflicting_constraints` and the Constraints panel all consume these
   definitions (`ANGLE_RESIDUAL_SCALE = 100`). Newton now includes PARALLEL,
   PERPENDICULAR and EQUAL residuals alongside every other non-FIXED type, uses
   `rcond=1e-8` to drop null-direction noise of dependent rows, and still evaluates
   a no-variable residual. EQUAL has no size DOF in the solver unless an active
   deformable edge can change, so a violated EQUAL is reported and refused rather
   than silently skipped; a rigid self-constraint is measured but never moved.
4. **Every add is trial-checked and atomic.** `DIRECT_TYPES` is empty: PARALLEL,
   PERPENDICULAR and EQUAL run the same feasibility and conflict scan as every other
   type. `_proposed_geometry()` applies a plan's centre-preserving resizes, moves,
   canonical rotations and vertex moves — in the same order the command commits —
   before both the feasibility check and the conflict scan, then restores every
   touched item exactly, including on error. `ConstraintPlan.plan_resizes` holds the
   centre-preserving resizes (EQUAL and a rectangle's EDGE_LENGTH) separately from
   canonical `item_rotations`; `AddConstraintCommand.execute()` replays
   `plan_resizes -> item_moves -> canonical rotations -> vertex moves -> carried
   children`, and `undo()` reverses that sequence. A centre-preserving resize leaves
   the parent's scene centre stationary, so the command captures carried bed children
   and reference points *after* applying the plan resizes and *before* moves or
   rotations: solver `item_moves` supply the exact world-space translation (`new -
   old`, both post-resize) and canonical rotations pivot on the post-resize scene
   centre. Pre-resize local positions are never mixed into the child delta or pivot
   (SR-011). A non-converged committed solve is
   refused (`not_feasible`) with the plan, constraint graph, undo stack and redo stack
   unchanged. The conflict scan computes the active deformable set from the same
   constraint set the trial solve sees (the trial constraint is still in the graph),
   so a polygon's first intra-object constraint keeps its vertex degrees of freedom in
   the verdict. The committed application solve for a polygon's new `EDGE_LENGTH` also
   keeps the solver's rigid-partner moves and runs the component solver whenever any
   other constraint references the edited item (`anchor_a`/`anchor_b`/`anchor_c` or an
   item-level constraint), so adding an edge length satisfies the whole component just
   as an edit does instead of leaving a free constrained partner behind (SR-010). The
   established refusals remain: FIXED items stay pinned, and the
   rotation handle / agent `rotate_object` still refuse a direct turn of an object
   holding an inter-object PARALLEL or PERPENDICULAR constraint (the solver may rotate
   a partner as the consequence of another edit).
5. **Joint live drag and one-step rotations.** During a drag,
   `_enforce_point_on_edge_positions` solves jointly once per frame with the pointer
   position as warm start, instead of projecting each constraint in turn — but only
   when a dragged item owns the constrained point (`anchor_a`) of a
   `POINT_ON_EDGE`/`POINT_ON_CIRCLE` constraint against a non-dragged target. Its
   solve is scoped to the constraints tying those dragged owners to hard-pinned items
   or to their incidence reference owners (`anchor_b`/`anchor_c`); a free downstream
   follower is never pinned into that pass, so it follows through the normal
   propagation pass. Dragging the edge owner (`anchor_b`/`anchor_c`) or a transitive
   neighbour skips the incidence pass and also propagates through the follower pass
   (senior review of #1317, SR-001). Each frame restarts from the press-time angles
   and re-carries children, so a non-converged frame leaves the pointer position alone
   rather than sacrificing one constraint; a one-pixel drag keeps both
   `POINT_ON_EDGE` constraints satisfied. Children already carried by a rotation are
   excluded from the translation command's bed-child/reference expansion, so a parent
   that both translates and rotates records each child once (SR-002).
   `MultiRotationCommand` (drag finalisation) reconciles and restores bed membership
   like its sibling commands (SR-009); it, `ConstraintFollowCommand`,
   `AddConstraintCommand`, `EditConstraintDistanceCommand`, `move_command` and
   `RotateItemCommand` carry solver rotations plus the plant-parent children and bound
   reference points they carry in ONE undo step, restoring exact positions and angles
   on undo. `RotateItemCommand` keeps partner-bed membership reconciliation when a
   group turn rotates a partner bed in place (SR-006).
6. **The point-on-edge picker prefers the edge.** A synthetic edge-midpoint anchor
   on a straight shape no longer hijacks a `POINT_ON_EDGE` pick near that edge:
   `CoincidentConstraintTool` falls back to the nearest true anchor and then the edge
   or circle, while a genuine corner inside the snap radius still wins. This works
   at 0° and at arbitrary rotations for both rectangles and polygons.

Pinned by `tests/unit/test_constraint_solver_rotation.py`,
`tests/unit/test_constraint_rotation_commands.py`,
`tests/integration/test_constraint_rotation.py` and the updated rotation row of
`tests/integration/test_constrained_gui_matrix.py`; §8.12 records the architecture.

## Addendum (conflict pinning, conflict report, scan scope and multi-select drag, #1334, #1330, #1328)

The #1315–#1322 follow-up package showed an owner plan that is feasible
(§8.12.10): two polygons each carrying 90° corner constraints refused their fourth
shared corner depending on which corner was picked second, a genuine conflict listed
more constraints than were needed, the dialog rows were misaligned, Cancel left
trial red dimension lines behind, and a multi-select drag of an incidence owner with
its follower broke the follower's link. One pin rule, one conflict scope, one
conflict core, one row formatter and one replay order now serve all of these paths.

1. **The pin rule leaves a deformable B free (#1334).**
   `ui.constraint_solving.constraint_reference_pins()` returns `{anchor_b}` for an
   incoming inter-object constraint only when B is not free to deform. When B is a
   vertex-deformable item (polygon/polyline, `measure_snapper.is_vertex_deformable`)
   and already carries an intra-object constraint (every anchor of that constraint lies
   on B), B stays free so its own `ANGLE`/`EDGE_LENGTH` residuals can be solved by
   moving its vertices. Rigid items, construction geometry and a FIXED A keep the
   existing pins; a same-item constraint keeps its own vertex-deformable exemption.
2. **The conflict scan covers the trial anchors' components (#1330).**
   `ui.operations.constraints.find_conflicts()` builds `item_map` and the position,
   offset and construction-id maps only from the union of the connected components of
   the trial's `anchor_a`, `anchor_b` and `anchor_c` (when present), matching the
   component scope of the solve. A scene-wide map let `constraint_pins()` pin a
   carrier bed through an unrelated `ReferencePointItem` and report a conflict the
   solve did not see.
3. **A conflict names one minimal core (#1334).**
   `_minimal_conflict_core()` is a deletion-based minimal-unsatisfiable-subset search
   over the non-`FIXED` constraints of the trial's component, keeping `FIXED`
   constraints as structural pins. When a core exists and removing it makes the trial
   feasible, the conflict list reported to the user and the GUI is that core (the
   same for both pick orders); `_blocking_constraints()` remains the fallback when
   only a lock conflicts. `validate_constraint` and
   `find_conflicting_constraints` keep their baseline-relative semantics.
4. **One canonical conflict presentation (#1334).**
   `ui.constraint_presentation.constraint_item_labels()` and `constraint_row_text()`
   are shared by the Constraints panel and `ConstraintConflictDialog`: every row is
   the descriptor's canonical one-line text with the same object labels and number
   format the panel uses. The dialog lists native checkable `QListWidgetItem` rows
   (`ItemIsUserCheckable`, `UserRole` constraint id) instead of embedded checkbox
   widgets, and `ConstraintConflictDialog.ask()` returns `None` on Cancel (an empty
   set means the user deselected every row and chose Override).
   `CanvasView.run_constraint_operation()` calls `scene.update_dimension_lines()`
   around conflict, Cancel and refusal, so no stale red line survives.
5. **A selected follower solves instead of acting as a user drag (#1328).**
   In `ui/canvas/drag_constraints.py`, when a dragged item owns `anchor_a` of a
   `POINT_ON_EDGE`/`POINT_ON_CIRCLE` constraint whose `anchor_b`/`anchor_c` is not
   dragged, any other selected non-construction item connected to that owner
   (`selected_followers`) is solver-controlled: it is subtracted from `truly_dragged`,
   still excluded from `_constraint_propagated_starts`, and resets use
   `solver_free = soft_dragged | selected_followers`. Its press-time start counts once,
   so the whole gesture remains one undo step and the constraint stays satisfied.
6. **One replay order across constraint commands (#1330).**
   `commands._apply_constraint_geometry()` and `_reverse_constraint_geometry()` are
   the shared helpers used by `AddConstraintCommand`, `ConstraintFollowCommand` and
   `EditConstraintDistanceCommand`: forward applies moves, then rotations, then
   vertex moves; undo reverses vertex moves, then rotations, then moves (plan resizes
   and carried children stay around that block in each command's own sequence).

Pinned by `tests/integration/test_constraint_conflict_owner_plan.py`,
`tests/integration/test_constraint_rotation.py`,
`tests/unit/test_constraint_conflict_presentation.py`,
`tests/unit/test_constraint_replay_order.py` and
`tests/unit/test_constraint_operations.py`; §8.12.5, §8.12.7 and §8.12.10 record the
mechanism, FR-EDIT-30 the capability and PF-DOM-37/38 the lessons.
