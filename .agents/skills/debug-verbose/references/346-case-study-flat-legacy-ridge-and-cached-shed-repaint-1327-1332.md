# Case study: a flat legacy shed had no ridge to raise, and the cached owner lagged one repaint behind (#1327, #1332)

- **Symptom:** (1) A legacy flat `GARAGE_SHED`/`TOOL_SHED` (or house) opened
  ridge-less as designed; switching its roof style from Flat to Gable produced a
  3D gable but no editable 2D linked ridge cap, so the roof could not be dragged.
  (2) Dragging the ridge of a garage/tool shed or changing its roof style left the
  2D roof/ridge pattern stale until the item was clicked or the view repainted,
  while the 3D view updated immediately.
- **Wrong theories:** (1) The type-change path should re-derive the ridge; the
  legacy loader should give flat buildings a hidden ridge; the roof-style combo was
  not committing its change. (2) The ridge's own `update()` should repaint the
  owner; the toolbar's periodic full-scene refresh would catch up; the roof pattern
  was cached per-item and needed a style edit to invalidate.
- **Key evidence:** For (1), the loader deliberately skips a ridge on a flat legacy
  building (`materialize_linked_ridges` excludes explicit flat roofs), and the GUI
  roof-style change is a plain `ChangePropertyCommand` on `metadata["roof_style"]`
  with no ridge step; a direct probe confirmed the style applied, 3D read the
  effective style, and `linked_ridge(item)` stayed `None`. For (2), a painted-item
  probe counted `paint()` calls on an owner with `DeviceCoordinateCache`: moving
  the ridge item repainted only the ridge, and the owner's cached pixmap was reused
  unchanged until an unrelated repaint. The owner's `paint()` reads the separate
  ridge polyline (`paint_roof_with_ridge`), so Qt had no reason to invalidate the
  owner's cache.
- **Root cause:** (1) Ridge materialisation lived only in create/type-change/loader
  paths, while a flat→non-flat style edit was a generic property command that could
  not own a new scene item; and a flat building may have no ridge by design. (2) A
  derived picture in one item's `DeviceCoordinateCache` depended on another item's
  geometry without any invalidation edge between them.
- **Fix:** (1) `property_command()` passes the UI-layer
  `RidgePropertyMaintainer`'s `after_execute`/`after_undo` hooks to
  `ChangePropertyCommand` only for `roof_style` (`core/commands.py` wires generic
  optional hooks and stays free of UI imports); `after_execute()` builds the
  linked ridge via `roof_ridge_link.build_linked_ridge()` when
  `effective_roof_style` is non-flat and no ridge exists, links both metadata
  directions, applies the look and invalidates the owner; undo captures/removes
  constraints on the created ridge, removes it from the scene and restores the
  exact old `ridge_item_id`; redo re-adds the same ridge object/UUID and restores
  its constraints. An existing ridge (including a hand-dragged one) is untouched,
  and there is no `FILE_VERSION` change. (2)
  `roof_ridge_link.ridge_owner()` (reverse lookup, falling back to
  `PolylineItem._find_owner_polygon`) and `invalidate_ridge_owner(owner)`
  (`owner.update()`) are called on every ridge mutation: vertex move,
  position/visibility change, restore, visibility refresh, linked-ridge update,
  and the maintainer's `after_execute`/`after_undo`. The 2D owner repaints on the
  same tick as 3D for drag, style change, undo and redo.
- **Lesson:** A property edit that materialises derived geometry must own that
  geometry inside the same command so undo/redo restores the exact object and links
  in one step — never in the panel handler. And a cached item may not read another
  item's geometry without an explicit invalidation edge: whenever derived paint
  reads a separate item, call an explicit owner-invalidate helper on every mutation
  of the source, and test with a paint-counting owner rather than a screenshot.
  See [ADR-046 addendum (#1327, #1332)](../../../docs/09-architecture-decisions/ADR-046-derived-geometry-is-recomputed-never-projected.md),
  section 8.29.12, FR-EDIT-27, PF-CAN-88 and PF-CAN-89.
