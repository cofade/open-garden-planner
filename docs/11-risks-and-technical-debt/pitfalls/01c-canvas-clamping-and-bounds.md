# Pitfalls: canvas clamping and bounds

One entry per lesson, each under its permanent `PF-<AREA>-<NN>` ID. Each entry gives its rule, the test that pins it, its sources and its status. Continues PF-CAN from `01b-canvas-rendering.md`, which is at its size budget (ADR-061 addendum).

### PF-CAN-80

- **Rule:** A move, nudge, align or typed X/Y is clamped to the plan by the object's geometric frame (`core/item_geometry.scene_frame_rect`, via `scene_frame_tuple`), never by `sceneBoundingRect()`: paint bounds include the spacing ring, so a plant near the plan edge is shoved back by the ring's radius, which reads as a keep-out around walls and fences.
- **Pinned by:** `tests/integration/test_plant_move_is_free.py`; `tests/integration/test_agent_api_writes.py`
- **Source:** owner report (plants could not be dragged against the fence at the plan edge)
- **Status:** standing; narrative in [debug-verbose: Case study: a plant that could not touch the fence (spacing ring in the canvas clamp)](../../../.claude/skills/debug-verbose/references/301-case-study-plant-keepout-canvas-clamp-1044.md)
- **Legacy:** none (new entry)

The canvas clamp (`CanvasView._clamp_items_to_canvas`, the delta clamps and the Agent API's twin in `agent_host`) fed `sceneBoundingRect()` to `canvas_bounds`. A plant's rectangle includes its spacing ring (400 cm of an 800 cm spread), so a plant near the plan edge was pulled back on every move. The frame is the geometry; the ring is advisory paint.

### PF-CAN-81

- **Rule:** `pos()` is in the item's PARENT frame: solve a position for it with `mapToParent`, never `mapToScene`, and never hand a group member to the constraint solver, which treats `pos()` as a scene position. Top-level items hide both mistakes.
- **Pinned by:** `tests/integration/test_group_member_agent_tools.py::test_the_properties_panel_resizes_a_member_where_it_stands`; `tests/integration/test_group_member_agent_tools.py::test_a_member_plant_keeps_its_place_when_it_takes_a_species`; `tests/integration/test_constrained_agent_tools.py::test_a_constraint_into_a_turned_group_is_refused`
- **Source:** #825 (`geometry_apply._resize_geometry` and `CircleItem.set_radius_centered` solved a member's anchor with `mapToScene`; the GUI nudge still moves a grouped constraint partner in the wrong frame, pinned in `test_constrained_gui_matrix.py`)
- **Status:** standing
- **Legacy:** none (new entry)

### PF-CAN-82

- **Rule:** A mixed-selection drag that holds a background image builds the image's move with the operation's own helper (`ui/operations/plan_setup.background_image_move_command`), never in the generic drag builder, and rides it in the selection's ONE command through `move_command(links=...)`. Do not construct a `CompoundCommand` in `canvas_view` (gate G1 counts it) and do not let a second move path for an image grow: the tool and the drag must save one position.
- **Pinned by:** `tests/integration/test_background_image_move.py::test_a_mixed_selection_drag_commits_the_image_through_the_operation`; `tests/integration/test_background_image_move.py::test_an_image_locked_mid_drag_stays_put_while_the_objects_move`
- **Source:** #1188 (follow-up of #1170)
- **Status:** standing
- **Legacy:** none (new entry)

### PF-CAN-83

- **Rule:** A QPainter fill rule is not point-in-polygon geometry. When counting per-caster shadow coverage in a QImage, unite only casters that actually shade once (`shadow_geometry.union_polygons`), rebuild the union from the effective owners whenever a `transmittance >= 1.0` caster's geometry was supplied, take presence from the union rasterizer, mark every cell whose count changes under four diagonal ±0.05 px shifted recounts (`CountingRaster.boundary`, catching 90° corners on cell centres) and settle every boundary or count-missed union cell (`(boundary or not painted) and union`) by exact `points_in_polygons` per owner; a union-painted cell no owner contains takes the transmittance of the nearest owner's edge, never a distant darker owner's (the rejected AABB fallback, #855).
- **Pinned by:** `tests/unit/test_counting_shade_raster.py`; `tests/integration/test_open_frame_shade.py::test_the_worker_counts_porous_plans_without_the_pairwise_partition`
- **Source:** #855; ADR-070 addendum; debug-verbose case study 317
- **Status:** standing
- **Legacy:** none (new entry)

### PF-CAN-84

- **Rule:** For a seasonal SVG layer, map its `boundsOnElement` through the full viewBox before rendering it. Measure the painted plant after tint and crop away report furniture.
- **Pinned by:** `tests/integration/test_seasonal_sprites.py::test_print_and_export_keep_canvas_foliage`; `tests/integration/test_seasonal_sprites.py::test_apple_layers_are_visible_in_their_own_windows`
- **Source:** #839, debug-verbose case study 326
- **Status:** standing
- **Legacy:** none (new entry)

QtSvg fits a group to the target rectangle. Using the full crown rectangle for a blossom enlarges it. The default tree wash changes petal colours, and a green footer alone contributed 34,190 green pixels to a winter report.

### PF-CAN-85

- **Rule:** Whenever `QGraphicsItem.shape()` returns a minimum hit target wider than the drawn primitive (a plant's 16 cm seedling hit ellipse), `boundingRect()` must unite that exact hit rectangle after stroke/spacing-ring padding so `scene.itemAt()` / `scene.items()` reach the full shape without over-inflating small grouped circles.
- **Pinned by:** `tests/unit/test_circle_item_visual_growth.py::TestVisualSelectionHitShapeAndHandles`; `tests/integration/test_plan_label_hits.py::test_grouped_small_circle_with_long_name_keeps_tight_group_bounds`
- **Source:** #1309
- **Status:** standing
- **Legacy:** none (new entry)

For a 4 cm seedling, `CircleItem.shape()` returned a 16 cm hit ellipse while `boundingRect()` remained 10.6 cm wide. Direct `item.shape().contains(pt)` passed at 6.5 cm from centre, yet real `scene.itemAt(pt, QTransform())` and `scene.items(pt)` missed the plant because Qt broad-phase checks `boundingRect()` first. Uniting the 16 cm hit rectangle onto `base` at the end of `CircleItem.boundingRect()` (after `_SPACING_RING_MAX_CM`) makes the full 16 cm target clickable without inflating grouped 10 cm perennials.

### PF-CAN-86

- **Rule:** A visible drag handle wins over constraint overlays: hit-test handles through the view's descending stack walk (`scene.items(point, IntersectsItemShape, DescendingOrder, viewportTransform())`), never a single `itemAt`, and let the handle press skip SelectTool box-select and constraint-line double-click while vertex editing.
- **Pinned by:** `tests/integration/test_constrained_vertex_edit.py::test_constrained_vertex_drag_survives_overlay_at_handle`; `tests/integration/test_constrained_vertex_edit.py::test_double_click_constraint_line_edit_suppressed_during_vertex_edit`
- **Source:** #1319
- **Status:** standing
- **Legacy:** none (new entry)

Constraint dimension markers are top-level scene items at z=900/901; a polygon's
`VertexHandle` lives at z=10002 relative to its parent, so `QGraphicsScene.itemAt`
returns the marker and `SelectTool.mouse_press` saw an immovable overlay. It armed a
pending box-select and `mouse_move` cleared the selection after 4 px, ending vertex
edit mode mid-drag. `CanvasView.drag_handle_at()` walks the stack with the viewport
transform and `SelectTool` returns `False` for a real handle before any selection
logic; `CanvasView` uses the same helper for group drill-down and suppresses the
constraint-line editor while a vertex edit session is active. Overlay z-order stays
intact, and ordinary constraint-line editing outside vertex edit is unchanged.

### PF-CAN-87

- **Rule:** A ridge-bearing building's linked ridge must reproduce its automatic roof line in the item's own frame: a rectangle TOOL_SHED keeps its vertical sprite ridge, a GARAGE_SHED or polygon TOOL_SHED keeps `bounding_box_ridge` clipped to the outline, and every other kind uses `compute_roof_ridge_endpoints` (`roof_ridge_link.local_ridge_endpoints`). A legacy non-flat garage/tool shed gets that link materialized in the loader's dry-run after ridge sanitising, without dirtying the document or adding an undo step.
- **Pinned by:** `tests/integration/test_house_roof_ridge.py::test_a_legacy_shed_loads_with_a_materialized_ridge_and_the_same_roof`; `tests/integration/test_house_roof_ridge.py::test_a_legacy_irregular_shed_keeps_its_automatic_roof_line`; `tests/integration/test_house_roof_ridge.py::test_switching_between_ridge_bearing_kinds_re_derives_the_same_ridge`
- **Source:** #1318, ADR-046 addendum; debug-verbose case study 332
- **Status:** standing
- **Legacy:** none (new entry)

Materializing a linked ridge with the house rule changes the 3D roof of an irregular
garage or a rectangle tool shed on first load: the garage's builder used the clipped
long-axis bounding-box line and the rectangle tool shed its vertical sprite axis.
Running `materialize_linked_ridges` after `_sanitise_roof_ridge_links` keeps stale
links from blocking or duplicating the new ridge, running it on the loader's dry-run
list keeps load clean (not dirty, no undo entry), and saving persists the materialized
ridge once. The 3D builders and the pitched-roof sun caster prefer the live ridge for
sheds, so dragging it changes the same roof the old automatic line used to define.

### PF-CAN-88

- **Rule:** Changing a ridge-less legacy building's roof style to a non-flat style materialises its linked editable `ROOF_RIDGE` inside the same undo step (`property_command()` in `ui/object_property_apply.py` attaches the UI-layer `RidgePropertyMaintainer` hooks to the `ChangePropertyCommand` for `roof_style` only, so `core/commands.py` takes no UI import): undo removes the created ridge and restores the old `ridge_item_id`, redo re-adds the same object, UUID and constraints, and an existing ridge (including a hand-dragged one) is never replaced.
- **Pinned by:** `tests/integration/test_house_roof_ridge.py::test_flat_legacy_building_gains_an_editable_ridge_on_a_non_flat_roof_style`; `tests/integration/test_house_roof_ridge.py::test_every_non_flat_style_materialises_the_ridge`
- **Source:** #1327; ADR-046 addendum; §8.29.12; debug-verbose case study 346
- **Status:** standing; narrative in [debug-verbose: Case study: a flat legacy shed had no ridge to show, and the cached owner lagged one repaint behind](../../../.claude/skills/debug-verbose/references/346-case-study-flat-legacy-ridge-and-cached-shed-repaint-1327-1332.md)
- **Legacy:** none (new entry)

Symptom: switching a legacy flat `GARAGE_SHED` / `TOOL_SHED` (or house) to `gable` rendered a 3D gable but left the plan without an editable linked ridge cap, so the roof could not be dragged to the new shape; a legacy flat building loads ridge-less by design. Root cause: the ridge materialisation existed only in the loader for non-flat legacy sheds and in create/type-change paths, while the GUI roof-style change is a plain `ChangePropertyCommand` on the building's metadata. Fix: `property_command()` passes the UI-layer `RidgePropertyMaintainer`'s `after_execute`/`after_undo` hooks to `ChangePropertyCommand` only for `roof_style` (`core/commands.py` wires generic optional hooks and takes no UI import); `after_execute()` builds the ridge through `roof_ridge_link.build_linked_ridge()` when `effective_roof_style` is non-flat and the item has no linked ridge, links both metadata directions, applies the look and invalidates the owner. `after_undo()` captures/removes constraints on the created ridge, removes it from the scene and restores the exact old `ridge_item_id` (or its absence); redo re-adds the same object and restores its constraints before re-linking. No `FILE_VERSION` change. See [ADR-046 addendum (#1327)](../../09-architecture-decisions/ADR-046-derived-geometry-is-recomputed-never-projected.md), §8.29.12 and FR-EDIT-27.

### PF-CAN-89

- **Rule:** A building paints its 2D roof picture from its separate linked ridge inside Qt's `DeviceCoordinateCache`; every ridge mutation (vertex move, position change, visibility/style change, restore, undo/redo) must call `roof_ridge_link.invalidate_ridge_owner()` on the owner so the 2D roof repaints on the same tick as 3D, never waiting for a click or cache eviction.
- **Pinned by:** `tests/integration/test_house_roof_ridge.py::test_ridge_drag_roof_style_and_history_repaint_the_cached_owner`
- **Source:** #1332; ADR-046 addendum; §8.29.12; debug-verbose case study 346
- **Status:** standing; narrative in [debug-verbose: Case study: a flat legacy shed had no ridge to show, and the cached owner lagged one repaint behind](../../../.claude/skills/debug-verbose/references/346-case-study-flat-legacy-ridge-and-cached-shed-repaint-1327-1332.md)
- **Legacy:** none (new entry)

Symptom: dragging a linked ridge or changing the roof style of a garage/tool shed left the 2D roof/ridge pattern stale until the item was clicked or the view repainted, while the 3D view updated immediately. Root cause: the owner is cached with `DeviceCoordinateCache` and its `paint()` reads the separate ridge polyline; moving or hiding the ridge item repaints that item, but Qt does not invalidate the owner's cached pixmap for changes to another item, even though the owner's picture is derived from it. Fix: `ridge_owner(ridge)` resolves the owner in reverse (and through `PolylineItem._find_owner_polygon` for legacy links) and `invalidate_ridge_owner(owner)` calls `owner.update()`; it is called from `PolylineItem._move_vertex_to()`, `itemChange()` for position and visibility changes, `restore_ridge_points()`, `refresh_ridge_visibility()`, `update_linked_ridge()`, and the property command's ridge sync/undo. See [ADR-046 addendum (#1332)](../../09-architecture-decisions/ADR-046-derived-geometry-is-recomputed-never-projected.md), §8.29.12 and FR-EDIT-27.

### PF-CAN-90

- **Rule:** Every linked-ridge mutation invalidates the cached owner through Qt's notification paths — position, transform and rotation notices all call `invalidate_ridge_owner()` via `PolylineItem._invalidate_ridge_owner_if_any` — because rotation reaches the item through `setRotation` and never fires the position notice, and canonical `apply_rotation`'s ridge update covers only ridge-bearing owners, not `ROOF_RIDGE`.
- **Pinned by:** `tests/integration/test_house_roof_ridge.py::test_ridge_drag_roof_style_and_history_repaint_the_cached_owner`
- **Source:** #1332; PR #1343 senior review SR-002; debug-verbose case study 352; extends PF-CAN-89
- **Status:** standing; narrative in [debug-verbose: Case study: ridge rotation skipped the cached-owner invalidation because only position notices were handled](../../../.claude/skills/debug-verbose/references/352-case-study-ridge-rotation-missed-owner-invalidation.md)
- **Legacy:** none (new entry)

Symptom: rotating a linked ridge left the building's cached 2D roof picture stale while the 3D snapshot showed the new transform; vertex drags, style changes and undo/redo of those repainted correctly. Root cause: `PolylineItem.itemChange()` invalidated the owner only for `ItemPositionHasChanged`, while `setRotation` fires `ItemRotationHasChanged`/`ItemTransformHasChanged`, and `_update_house_ridge_if_any` skips `ROOF_RIDGE`. Fix: one `_invalidate_ridge_owner_if_any` helper called for position, transform and rotation notices; the integration test now rotates through `RotateItemCommand` and asserts owner repaints on rotate, undo and redo — all four parametrized cases fail with `owner.paints == 0` on the old code. See PF-CAN-89, ADR-046 addendum and §8.29.12.
