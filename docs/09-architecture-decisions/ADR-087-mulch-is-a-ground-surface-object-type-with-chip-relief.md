---
id: ADR-087
title: "Mulch is a ground-surface object type with chip relief"
status: "Proposed (2026-12-06)"
refs: ["#1046"]
---

# ADR-087: Mulch is a ground-surface object type with chip relief

**Status**: Proposed (2026-12-06)

**Context**: Mulch (extends ADR-065) existed only as a fill pattern. A user could not place it as a surface with its own tool or 3D look.

**Decision**:

1. `ObjectType.MULCH` is appended to the enum (names are serialized, so no `FILE_VERSION` bump) and handled like a driveway: polygon tool, gallery entry, `GROUND_SURFACE_TYPE_NAMES`, Agent API polygon roster. The fill pattern `MULCH` and `mulch.png` are reused; no new texture art.
2. 3D: loose bark chips as `ground_detail` relief over the bark the ground bake already paints (builder `surfaces._mulch`, surface `mulch`). A raised 3-5 cm layer was built and rejected: it needs the bark picture on top and the detail-picture path cannot carry it inside its accuracy gate (bright chips reach 4.7x the mean against 2.5x headroom), so a layer without the picture hid the bake as a flat slab. Revisit with a headroom change to `built_detail.frag` and `surface_detail.py`.
3. A raised ground surface cuts a lawn whatever its paint order (`context.RAISED_COVERING_KINDS`), so blades never poke through it.

**Consequences**: Shopping-list mulch area (beds) does not yet count mulch objects. Chips spill up to `MULCH_SPILL_CM` past the outline; the lawn cut-out grows by `MULCH_LAWN_CLEARANCE_CM` (the spill plus the widest edge chip), so no blade grows out of a chip. Chips stop within `MULCH_CUTOUT_CLEARANCE_CM` of anything painted above the bed.
