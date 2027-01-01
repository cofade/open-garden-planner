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

A 2D appearance property often fans out to several 3D paths: UV-mapped fill textures, custom fragment shaders, procedural relief geometry (`_deck`, `_raked_sand`), secondary ground-bake painters (`PathStylePaint`), and tinted sibling parts sharing `fill_color`. Updating only the primary texture/shader path leaves relief builders, secondary painters, PBR `surface` assignments, or repurposed tint channels visibly out of sync. When procedural relief geometry is rotated, scaled, or offset, unclipped rectangular runs or centerline-only boundary checks also leave perimeter holes through raised skirts or overhang elements outside the footprint. A scaled relief gap can cover an entire narrow footprint, leaving a skirt and underlay below the declared solid top even when coverage is complete. A pattern capable of relief can also take a plain textured-platform branch at another height, making pattern-only geometry invalidation excessive. Identity-transform shortcuts can bypass full-strip clipping, and changing the signed row frame can preserve its principal axis while reversing its phase anchor. A rendered comparison can also photograph the wrong object when a camera uses record-local geometry as world coordinates.

## Check

Render non-identity transforms (including oblique angles, non-unit scales, and edge-shifting offsets) and non-default colours across every item kind and surface pattern that can carry the property (including ground and raised `DECKING`/`WOOD`/`SAND`, styled polyline paths, rotated circles, and architectural raised beds) under both overhead noon and 15 deg grazing sun. Verify part `surface` and `tinted` flags, measure maximum relief overhang outside the footprint (`0.0 cm`), and inspect raised-relief perimeters up close for offset slots or sawtooth holes. Sweep the supported scale extrema and phases on footprints narrower than, equal to and wider than one scaled gap, including a zero-strip case. Measure the final solid top against the resolved height after live edit and reload. For each relief-capable pattern cross ground and raised states, compare actual mesh signatures and SceneSync.build_count before and after a transform-only edit. Include a plain textured control and a genuinely changing relief control. Test identity and near-identity transforms on concave outlines, narrow notches, holes and overlaid islands, measuring covered area inside excluded regions as well as vertex overhang. Vary longitudinal and transverse offsets independently by 0.01 cm; compare interior row positions before and after the edit. For multi-object visual probes, project the intended record centre into the frame, verify the target occupies the expected image region, and reject identical captures for cases expected to differ. Include passing controls and compare with the merge base.

## Expected

Every 3D rendering path reflects the 2D pattern, transform, and colour without leaving static relief orientation, untouched secondary painters, glossy default roughness on matte substrates, cross-tinted sibling parts, elements overhanging outside the footprint, or perimeter holes exposing the ground through raised relief. A raised solid keeps its resolved top within the built-height tolerance even with zero relief strips. Transform-only changes rebuild geometry only on branches that consume the transform to construct geometry. Plain textured platforms update their material without an additional build. Identity and transformed paths preserve every excluded region. Longitudinal offsets leave row phase unchanged; transverse offsets move phase by the requested amount. Each targeted screenshot demonstrably contains its intended record.
