+++
id = "live"
title = "Check the rendered frame after replacement"
topic = "visual"
roles = ["3d","creator","senior","author"]
paths = ["**/view3d/**","**/scene3d/**"]
trigger = "Live geometry, mesh updates or model reuse"
source = "Issue #388, ADR-065"
related = "tests/integration/test_scene3d_ground_render.py"
+++

## Mechanism

Readback can show new buffers while the renderer still draws the first frame.

## Check

Capture before and after a geometry change on the same live model, then reopen. Compare the affected pixels and geometry.

## Expected

The live frame changes and agrees with a fresh render without stale ground or missing parts.
