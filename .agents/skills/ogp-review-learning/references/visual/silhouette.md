+++
id = "silhouette"
title = "Inspect the assembled silhouette"
topic = "visual"
roles = ["3d","creator","senior","author"]
paths = ["**/plant_forge/**","**/scene3d/builders/**"]
trigger = "Repeated elements, needles, shoots or crown changes"
source = "Owner retest in #1242"
related = "docs/11-risks-and-technical-debt/pitfalls/11b-3d-look-shaders.md"
+++

## Mechanism

Individually narrow triangles can form an apparent board or leave a bare apex.

## Check

Inspect front, top, inside and production-distance shots across LODs. Compare the tip and mass against the intended habit.

## Expected

No unintended exposed leader, aligned slabs or abrupt gaps hidden by passing primitive metrics.
