---
id: ADR-087
title: "Mulch is a ground-surface object type with chip relief"
status: "Shipped in [v1.54.0](https://github.com/cofade/open-garden-planner/releases/tag/v1.54.0) after owner acceptance (2026-12-08; [PR #1203](https://github.com/cofade/open-garden-planner/pull/1203))."
refs: ["#1046"]
---

# ADR-087: Mulch is a ground-surface object type with chip relief

**Status**: Shipped in [v1.54.0](https://github.com/cofade/open-garden-planner/releases/tag/v1.54.0) after owner acceptance (2026-12-08; [PR #1203](https://github.com/cofade/open-garden-planner/pull/1203)).

**Context**: Mulch (extends ADR-065) existed only as a fill pattern. A user could not place it as a surface with its own tool or 3D look.

**Decision**:

1. `ObjectType.MULCH` is appended to the enum (names are serialized, so no `FILE_VERSION` bump) and handled like a driveway: polygon tool, gallery entry, `GROUND_SURFACE_TYPE_NAMES`, Agent API polygon roster. The fill pattern `MULCH` and `mulch.png` are reused; no new texture art.
2. 3D: loose bark chips as `ground_detail` relief over the bark the ground bake already paints (builder `surfaces._mulch`, surface `mulch`). A raised 3-5 cm layer was built and rejected: it needs the bark picture on top and the detail-picture path cannot carry it inside its accuracy gate (bright chips reach 4.7x the mean against 2.5x headroom), so a layer without the picture hid the bake as a flat slab. Revisit with a headroom change to `built_detail.frag` and `surface_detail.py`.
3. A raised ground surface that is one of the four `context.RAISED_COVERING_KINDS` (mulch, path, terrace, driveway) cuts a raised lawn's blades whatever its paint order, while its top stands above the lawn's, so blades never poke through it. A raised pond keeps its own coping rule and is not one of them.

**Consequences**: Shopping-list mulch area (beds) does not yet count mulch objects. Chip centres spill up to `MULCH_SPILL_CM` past the outline; a chip whose outline would reach more than `MULCH_REACH_CM` (5.9 cm) past it or into a hole is left out. The lawn cut-out grows by `MULCH_LAWN_CLEARANCE_CM` (6.4 cm, the spill plus the widest edge chip) and shrinks the bed's holes by as much, so no blade grows out of a chip; the 0.5 cm between the two is the grown ring's arc tolerance. A chip whose rectangle comes within `MULCH_CUTOUT_CLEARANCE_CM` (1 cm) of anything painted above the bed is left out, tested on its outline rather than its centre, and the bed's box is grown by the chips' reach when the cut-outs are collected. A raised mulch bed (or path, terrace, driveway) cuts the blades of a raised lawn whose top lies below its own.
