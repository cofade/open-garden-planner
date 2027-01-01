+++
id = "constraint-drag-roles"
title = "Exercise every constraint role and compound undo"
topic = "geometry"
roles = ["senior","author"]
paths = ["**/constraints*.py","**/constraint_solver*.py","**/drag_constraints.py","**/canvas_view.py","**/commands.py","**/operations/constraints.py"]
trigger = "Constraint solver, drag propagation, or compound undo with carried children"
source = "https://github.com/cofade/open-garden-planner/pull/1326"
related = "docs/09-architecture-decisions/ADR-012-hybrid-constraint-solver-gauss-seidel-warm-start-newton.md"
+++

## Mechanism

A drag constraint pass that pins non-dragged component members breaks dragging reference owners, transitive neighbors, and even anchor_a itself whenever a free downstream follower is constrained to anchor_a; a polygon deformation guard or post-trial conflict scan that excludes inter-object items or recomputes deformability after removing the trial constraint breaks mixed intra+inter edits; and a compound drag command that records carried children in both translation and rotation sub-commands masks overlap on execute but drifts on reverse-order undo.

Constraint trial restoration must include derived items that are serialized separately from the edited owner; restoring only the owner's outline can leave a linked ridge at rejected trial geometry.

## Check

In a connected component with an incidence constraint and a free downstream neighbor linked to anchor_a (via COINCIDENT and DISTANCE), drag anchor_a, the reference owner (anchor_b/c), and the neighbor, comparing GUI drag with agent move_object. On a polygon holding an inter-object constraint to a free partner (and separately to two FIXED partners), add the first intra-object EDGE_LENGTH/ANGLE constraint and run conflict scanning and value edits. Drag a gesture that both translates and rotates a plant-bearing bed, finalize, undo, and redo.

For every conflict/Cancel probe with `vertex_moves`, snapshot the owner and all linked derived items before the operation, exercise a genuine conflict through the GUI Cancel path, and compare owner geometry, derived points, constraint state and undo/redo stacks afterward. Include an intra-object PARALLEL case on a ridge-bearing polygon and a passing no-conflict control.

## Expected

Every draggable role—including anchor_a with downstream followers—moves and propagates consistently with agent operations, mixed intra+inter polygon first-add and conflict scans agree with solver feasibility, and carried plants and bound points return to their exact pre-gesture positions and angles after undo.

Cancel restores the complete serialized scene state, including derived geometry, and a subsequent save/reload preserves that restored state.

Evidence: https://github.com/cofade/open-garden-planner/pull/1343
