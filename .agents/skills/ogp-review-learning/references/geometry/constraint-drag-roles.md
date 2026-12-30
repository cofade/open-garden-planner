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

A drag constraint pass that pins non-dragged component members breaks dragging reference owners and transitive neighbors; a polygon deformation guard that excludes inter-object items breaks mixed intra+inter edits; and a compound drag command that records carried children in both translation and rotation sub-commands masks overlap on execute but drifts on reverse-order undo.

## Check

In a connected component with an incidence constraint and a third neighbor, drag anchor_a, the reference owner (anchor_b/c), and the third neighbor, comparing GUI drag with agent move_object. On a polygon holding an inter-object constraint, add and edit an intra-object EDGE_LENGTH/ANGLE constraint. Drag a gesture that both translates and rotates a plant-bearing bed, finalize, undo, and redo.

## Expected

Every draggable role moves and propagates followers consistently with agent operations, mixed intra+inter polygon edits remain feasible, and carried plants and bound points return to their exact pre-gesture positions and angles after undo.
