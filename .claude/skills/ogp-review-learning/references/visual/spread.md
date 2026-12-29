+++
id = "spread"
title = "Measure final spread across detail levels"
topic = "visual"
roles = ["3d","creator","senior","author"]
paths = ["**/plant_forge/**","**/scene3d/builders/**"]
trigger = "Canopy fit, growth, seasonal parts or distance simplification"
source = "Issues #940 and #970"
related = "docs/11-risks-and-technical-debt/pitfalls/11b-3d-look-shaders.md"
+++

## Mechanism

Diagonal extremities can shrink after radial fitting.

## Check

Measure post-fit extremes for sparse and dense species across seeds, active stages and all LODs. Identify the worst case and inspect its image.

## Expected

Final geometry meets the current spread and coverage gates at each applicable level.
