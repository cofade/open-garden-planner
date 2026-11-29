# Pitfalls: canvas clamping and bounds

One entry per lesson, each under its permanent `PF-<AREA>-<NN>` ID. Each entry gives its rule, the test that pins it, its sources and its status. Continues PF-CAN from `01b-canvas-rendering.md`, which is at its size budget (ADR-061 addendum).

### PF-CAN-80

- **Rule:** A move, nudge, align or typed X/Y is clamped to the plan by the object's geometric frame (`core/item_geometry.scene_frame_rect`, via `scene_frame_tuple`), never by `sceneBoundingRect()`: paint bounds include the spacing ring, so a plant near the plan edge is shoved back by the ring's radius, which reads as a keep-out around walls and fences.
- **Pinned by:** `tests/integration/test_plant_move_is_free.py`; `tests/integration/test_agent_api_writes.py`
- **Source:** owner report (plants could not be dragged against the fence at the plan edge)
- **Status:** standing; narrative in [debug-verbose: Case study: a plant that could not touch the fence (spacing ring in the canvas clamp)](../../../.claude/skills/debug-verbose/references/300-case-study-plant-keepout-canvas-clamp-1044.md)
- **Legacy:** none (new entry)

The canvas clamp (`CanvasView._clamp_items_to_canvas`, the delta clamps and the Agent API's twin in `agent_host`) fed `sceneBoundingRect()` to `canvas_bounds`. A plant's rectangle includes its spacing ring (400 cm of an 800 cm spread), so a plant near the plan edge was pulled back on every move. The frame is the geometry; the ring is advisory paint.
