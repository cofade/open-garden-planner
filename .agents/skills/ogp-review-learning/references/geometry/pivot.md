+++
id = "pivot"
title = "Resize an already rotated object"
topic = "geometry"
roles = ["senior","author"]
paths = ["**/canvas/**","**/plant_species_assignment.py","**/geometry_apply.py"]
trigger = "Size, species, pivot or parent changes"
source = "Issue #213, PR #217"
related = "docs/11-risks-and-technical-debt/pitfalls/04-ui-panels-dialogs.md"
+++

## Mechanism

Zero rotation conceals an inconsistent pivot.

## Check

Resize via each changed entry, save, reopen, rotate again, undo and redo. Compare the scene centre and pivot with the intended anchor.

## Expected

No unexplained shift after reload or the next turn.
