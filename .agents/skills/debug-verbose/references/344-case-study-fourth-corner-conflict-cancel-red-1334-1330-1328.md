# Case study: a fourth shared corner refused, Cancel left constraints red, and a multi-select drag broke its follower (#1334, #1330, #1328)

- **Symptom:** In the owner's plan (`Unbenannt.ogp`: a terrace and a greenhouse, each
  carrying two 90° corner constraints and joined at a third corner, plus a rotated
  rectangle attached by one `COINCIDENT`), adding the `COINCIDENT` that closes the
  polygons' fourth shared corner reported a conflict on the first try and succeeded
  after an unrelated edit. Attaching the rectangle by a second `COINCIDENT` corner
  opened the conflict dialog with misaligned checkbox rows and turned several
  unrelated constraints red at once; pressing Cancel closed the dialog but left the
  red lines. Separately (#1328), multi-selecting an incidence owner and its
  `COINCIDENT`/`DISTANCE` follower and dragging both left the follower offset when
  the owner snapped back, while single-item drags were fine.
- **Wrong theories:** A too-strict residual tolerance or too few solver iterations;
  the conflict scan needing the plan's history replayed; the two 90° polygons being
  genuinely over-constrained; a stale repaint from the conflict dialog's own event
  loop; the multi-select drag needing a larger snap radius.
- **Key evidence:** Loading the owner snapshot and probing the pinch point
  (`probe_1334_pin.py`) showed `constraint_reference_pins()` returning
  `{anchor_b}` even when B was a vertex-deformable polygon already carrying its own
  `ANGLE` constraints, so the solver could not deform B's edges; the same corner
  succeeded when the polygon was picked first (`probe_1334_allpairs_out.txt`). The
  conflict scan built `item_map` from every garden/construction item in the scene,
  so `constraint_pins()` could pin a carrier through an unrelated
  `ReferencePointItem` (`probe_1334_mus.py` showed a residual-based superset for a
  conflict that only one constraint causes). A plain trial via
  `apply_constraint` left dimension lines recoloured red because
  `run_constraint_operation` never refreshed them on the cancel path
  (`probe_1334_cancel.py`). In `drag_constraints.py`, the selected follower was in
  `dragged_ids`, hence in `truly_dragged`, so the propagation solve treated it as a
  user drag and recorded a second start delta.
- **Root cause:** Five seams shared one model gap: "what may move" was answered
  differently by the pin rule, the conflict map, the conflict list, the dialog and
  the drag classification. Pinning every `anchor_b` ignored a deformable item's own
  vertex degrees of freedom; a scene-wide conflict map answered a different
  question than the component-scoped solve; the conflict list reported every
  residual over threshold instead of a minimal conflicting core; the dialog used
  embedded `QCheckBox` widgets and returned an empty set on Cancel, indistinguishable
  from "Override with nothing selected"; and the drag solver's `truly_dragged`
  included a selected follower that only followed the owner.
- **Fix:** `constraint_reference_pins()` leaves `anchor_b` free when B is
  vertex-deformable and carries an intra-object constraint (`ids == {anchor_b_id}`),
  keeping rigid/same-item pins. `find_conflicts()` scopes `item_map`, positions,
  offsets and construction ids to the union of the connected components of the
  trial's `anchor_a`/`anchor_b`/`anchor_c`. `_minimal_conflict_core()` runs a
  deletion-based MUS over the component's non-`FIXED` constraints, with
  `_blocking_constraints()` as the FIXED-only fallback. `constraint_item_labels()`
  and `constraint_row_text()` are shared with the Constraints panel; the dialog
  uses native checkable `QListWidgetItem` rows (`UserRole` = constraint id) and
  `ask()` returns `None` on Cancel; `run_constraint_operation()` calls
  `scene.update_dimension_lines()` around conflict, Cancel and refusal.
  `drag_constraints.py` classifies selected followers of an incidence owner
  (`POINT_ON_EDGE`/`POINT_ON_CIRCLE` with `anchor_a` dragged and target not) as
  `solver_free`, subtracting them from `truly_dragged` and skipping their
  `_constraint_propagated_starts`. Finally, the three constraint commands share
  `_apply_constraint_geometry()` / `_reverse_constraint_geometry()` (moves →
  rotations → vertices; undo reverses that), removing the replay-order drift.
- **Lesson:** Ask "which items does this solve actually own?" once, in one place,
  and use the same answer in the pin rule, the conflict map, the conflict core and
  the drag classifier. A feasibility verdict that changes with pick order is a
  model bug in the pin rule, not a tolerance bug. A conflict dialog must report one
  minimal core and use the same row formatter as the panel; Cancel must be
  distinguishable from an empty override and must undo every trial visual. When a
  multi-item gesture contains both an owner and its follower, only the owner is the
  user drag — the follower belongs to the solver and keeps its press-time start.
  See [ADR-012 addendum (#1334, #1330, #1328)](../../../docs/09-architecture-decisions/ADR-012-hybrid-constraint-solver-gauss-seidel-warm-start-newton.md),
  section 8.12.10, FR-EDIT-30, PF-DOM-37 and PF-DOM-38.
