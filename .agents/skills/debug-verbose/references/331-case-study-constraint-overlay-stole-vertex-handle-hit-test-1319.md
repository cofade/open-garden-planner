# Case study: constraint overlays stole vertex-handle presses through `itemAt` (#1319)

- **Symptom:** With two constrained polygons on the canvas, double-clicking a polygon to
  edit vertices and dragging a vertex moved it for a few pixels, then deselected the
  polygon and ended vertex edit mode. A double-click near a dimension line could instead
  open the constraint value editor.
- **Wrong theories:** The solver refusing the vertex target; `PolygonItem.itemChange`
  exiting edit mode on its own; selection toggled by the handle's own mouse handler.
- **Key evidence:** A real view probe showed `scene.itemAt(vertex_scene_pos, view.transform())`
  returned a `QGraphicsEllipseItem` constraint marker at `z=901` (dimension lines/markers
  live at z=900/901), while `scene.items(scene_pos, IntersectsItemShape, DescendingOrder,
  viewportTransform())` listed the visible `VertexHandle` (z=10002 relative to its
  parent). `CanvasView._journal_pin_at` already used that stack walk for the same
  reason: `itemAt` returns only the topmost item. With the old `SelectTool.mouse_press`,
  the overlay was treated as a locked/immovable top item, so `_pending_box_start` was
  armed; after the 4 px threshold `SelectTool.mouse_move` cleared the selection to start
  a box selection.
- **Root cause:** A single `itemAt` query cannot see a polygon child handle beneath a
  top-level constraint overlay; the handle priority existed only for pins.
- **Fix:** `CanvasView.drag_handle_at(scene_pos)` walks the item stack in descending
  order with the viewport transform and returns the first visible `DRAG_HANDLE_TYPES`.
  `SelectTool.mouse_press` calls it before the box-select/locked-item logic and returns
  `False` for a real handle press; the view's group-drill and constraint double-click
  paths use the same handle priority (and suppress constraint-line editing while a
  vertex edit session is active). Constraint overlay z-order is unchanged.
- **Lesson:** A child item's `zValue()` is parent-relative; a top-level overlay wins
  `itemAt` even when a child handle is drawn above its host. Use one view-level
  handle-first stack walk and pin it with a real QTest press/move/release over a
  constraint marker.
