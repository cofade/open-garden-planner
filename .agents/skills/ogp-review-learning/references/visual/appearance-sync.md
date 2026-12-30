+++
id = "appearance-sync"
title = "Verify every 3D path when syncing 2D appearance"
topic = "visual"
roles = ["3d","creator","author"]
paths = ["**/scene3d/builders/surfaces.py","**/scene3d/builders/beds.py","**/view3d/ground_bake.py","**/view3d/snapshot.py","**/scene3d/fill_transform.py"]
trigger = "2D fill, pattern, transform or material synced to 3D"
source = "https://github.com/cofade/open-garden-planner/pull/1326"
related = "docs/09-architecture-decisions/ADR-065-the-built-world-complete-objects-roofs-facades-surfaces-and.md"
+++

## Mechanism

A 2D appearance property often fans out to several 3D paths: UV-mapped fill textures, custom fragment shaders, procedural relief geometry (`_deck`, `_raked_sand`), secondary ground-bake painters (`PathStylePaint`), and tinted sibling parts sharing `fill_color`. Updating only the primary texture/shader path leaves relief builders, secondary painters, PBR `surface` assignments, or repurposed tint channels visibly out of sync.

## Check

Render non-identity transforms and non-default colours across every item kind and surface pattern that can carry the property (including ground and raised `DECKING`/`WOOD`/`SAND`, styled polyline paths, rotated circles, and architectural raised beds) under both overhead noon and 15 deg grazing sun, and verify part `surface` and `tinted` flags.

## Expected

Every 3D rendering path reflects the 2D pattern, transform, and colour without leaving static relief orientation, untouched secondary painters, glossy default roughness on matte substrates, or cross-tinted sibling parts.
