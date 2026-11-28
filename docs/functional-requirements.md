# Functional Requirements

Detailed functional requirements for Open Garden Planner. These serve as the specification for implementation.

## FR-1: Canvas and Coordinate System

### FR-1.1 Metric Canvas
- **FR-CANVAS-01**: Canvas uses metric coordinate system (centimeters as base unit)
- **FR-CANVAS-02**: Display can show measurements in cm, m, or mixed (e.g., "2.35 m")
- **FR-CANVAS-03**: Canvas supports zoom from 1:1000 (overview) to 1:1 (detail) scale
- **FR-CANVAS-04**: Pan and zoom via mouse wheel, drag, and keyboard shortcuts — and, since issue #321, **touch**: Qt's own pinch recognizer turns two fingers into a zoom about the gesture centre (panning as they move), both through the same anchored-zoom and pan helpers as the mouse (so the clamping, the 1 px anchoring and the minimap/rulers/zoom label agree). A **single** finger is never claimed by the recognizer, so tap-to-select and one-finger drag stay on Qt's synthesised mouse path and behave exactly as before. A pinch **never drags** the object under the first finger: a move it had begun is put back with no undo step, a half-made shape is discarded (a tool that keeps a multi-press draft, Plant Grid, keeps the draft and undoes only that press; ADR-082), and a selection the press cleared on empty canvas is restored (it may still select the object under that finger, as a tap would); the one stated exception is a resize/rotate/vertex handle being dragged, whose normal release finalizes that edit as one undo step. Touch *drawing* with tools is out of scope. Trackpad pinch arrives as Qt's native zoom gesture and is handled too. The behaviour is the **Preferences → General → Canvas → "Enable touch gestures"** setting (`canvas/touch_gestures_enabled`, default on); off grabs no gesture at all, leaving the canvas as it was before #321.

### FR-1.2 Grid System
- **FR-GRID-01**: Optional visible grid overlay (toggleable via toolbar button). The grid lies on the ground: it is drawn inside the plan only, over the ground surfaces (lawn, terrace, path, in-ground bed) and under every object that stands on them, so no grid line crosses a plant, a building or a piece of furniture *(issue #793)*. It is a canvas aid and is in no export.
- **FR-GRID-02**: Grid spacing configurable (10cm, 25cm, 50cm, 100cm)
- **FR-GRID-03**: Snap-to-grid toggleable (independent of grid visibility)
- **FR-GRID-04**: Grid renders efficiently at all zoom levels (adaptive detail)
- **FR-GRID-05** *(#847, #878)*: After an edit, the first partial repaint refreshes the kept grid picture; later repaints reuse it. Pans at 125% and 150% display scaling reuse exact pixel phases within a shared 64 MB ceiling. Drawing previews reuse the snap index until plan geometry or visibility changes.

### FR-1.3 Background Image
- **FR-IMG-01**: Import background images (PNG, JPG, TIFF)
- **FR-IMG-02**: Calibrate image scale by marking a known distance (e.g., "this fence is 5.2m")
- **FR-IMG-03**: Two-point calibration: user clicks two points and enters the real-world distance
- **FR-IMG-04**: Adjust image opacity (0-100%)
- **FR-IMG-05**: Lock/unlock image layer to prevent accidental movement
- **FR-IMG-06**: Image stored as reference in project (path or embedded, user choice)
- **FR-IMG-07**: Multiple background images supported (e.g., different areas of property)
- **FR-IMG-08**: Load satellite imagery directly from Google Maps via an embedded picker dialog: address search (Places Autocomplete), navigate the map, drag a rectangle, fetch via Static Maps API. Available when a key is configured in Preferences (`api_keys/google_maps_key`) or through the `OGP_GOOGLE_MAPS_KEY` environment/`.env` fallback; a non-empty Preferences value takes precedence (ADR-019, Issue #342). When the Static API rejects the satellite request with the Google-canonical EEA 403 (“not available for your account and region”), the picker offers — and always provides via a “Capture view” action — a JS-API view capture: the live map is positioned over the rectangle, the embedded web view is grabbed at the widget level, and the image is scaled/cropped analytically (ADR-019 addendum #346).
- **FR-IMG-11**: The JS-API view capture raises the Static-mosaic resolution ceiling for large gardens: for rectangles wider than the map viewport at the best zoom, the picker pans the embedded map across up to a 3×3 grid of viewport positions at one integer zoom, grabs each frame, and stitches them seamlessly at analytic whole-pixel offsets; the result is cropped to the drawn rectangle and carries exactly one attribution strip regardless of grid size. Per-frame rendering failures are retried (2 attempts) and then fail with a clean message — a partially blank import is never accepted (ADR-019 addendum #347).
- **FR-IMG-09**: Satellite imports land on the canvas at true real-world scale automatically (no manual two-point calibration), with `meters_per_pixel` derived analytically from the Web-Mercator zoom level and latitude. The manual `Calibrate Scale…` context-menu action remains available as an override.
- **FR-IMG-10**: Satellite imports persist in the `.ogp` project file with geo metadata (center, NW/SE bbox corners, zoom, source, timestamp) — older projects without this metadata continue to load unchanged. JS-capture imports additionally persist `source: google_js_view_capture` and an `attribution` line (additive keys, Issue #346).
- **FR-IMG-12** (Issue #659): A background image whose **decoded** size exceeds Qt's process default (256 MB, about 67 megapixels at RGBA8) imports and reloads instead of degrading to a placeholder: the decode budget is raised to 512 MB for that one decode and restored afterwards, so no other decode in the session inherits it. An image above 120 megapixels is refused from its header, before allocation, with a translated message stating its size and the limit. The cap accounts for the item holding the pixmap twice (original plus the flipped copy it paints).
- **FR-IMG-13** (Issue #660): Reading a plan — an Agent API snapshot or an autosave — reuses the embedded base64 background image instead of re-encoding it. The bytes are encoded on first use and invalidated by the pixmap's revision, so an unchanged background costs no main-thread encode per read (measured 1.16-1.21 s at 9000 x 8000 before the cache).


## FR-2: Drawing Tools

### FR-2.1 Basic Shapes
- **FR-DRAW-01**: Line tool (click-click or click-drag)
- **FR-DRAW-02**: Rectangle tool (axis-aligned and rotated)
- **FR-DRAW-03**: Polygon tool (click to add vertices, double-click/Enter to close)
- **FR-DRAW-04**: Circle tool (click center, then click rim point to define radius)
- **FR-DRAW-05**: Ellipse tool (shipped in Phase 13 Package B, v1.12.0; PR #191)
- **FR-DRAW-06**: Arc tool
- **FR-DRAW-07**: Polyline tool (connected line segments, open path)

### FR-2.2 Shape Properties
- **FR-DRAW-10**: Fill color (solid colors, predefined palette, custom color picker)
- **FR-DRAW-11**: Fill pattern/texture (grass, gravel, concrete, wood, water, soil, mulch)
- **FR-DRAW-12**: Stroke color and width
- **FR-DRAW-13**: Stroke style (solid, dashed, dotted)
- **FR-DRAW-14**: Opacity per shape

### FR-2.3 Editing Operations
- **FR-EDIT-01**: Select tool (click, box select, Shift+click for multi-select)
- **FR-EDIT-02**: Move objects (drag or arrow keys with Shift for precision)
- **FR-EDIT-03**: Rotate objects (free rotation and snap to 15 degree increments)
- **FR-EDIT-04**: Resize handles sit on the object outline, excluding paint decorations. A single logical edit target shows eight handles when both local axes span at least 32 screen pixels, four corners from 16 pixels, and no resize handles below 16 pixels; zoom restores them. Multi-selection retains outlines without individual resize/rotation handles. A grabbed handle remains usable until release. The rotation handle keeps a 25-pixel gap after zoom, including group drill-down. A circle's position and diameter labels remain stacked beside its right edge (#790, #840).
- **FR-EDIT-05**: Delete objects (Delete key, context menu)
- **FR-EDIT-06**: Duplicate objects (Ctrl+D)
- **FR-EDIT-07**: Undo/Redo (Ctrl+Z, Ctrl+Y) with unlimited history per session
- **FR-EDIT-08**: Copy/Paste (Ctrl+C, Ctrl+V) including across projects
- **FR-EDIT-09**: Edit polygon vertices (add, remove, move individual points)
- **FR-EDIT-15** *(issue #530)*: Every property the **Properties panel** edits is **one undoable step** and marks the plan modified - a bed's grid on/off and grid spacing, a bed's soil depth, and a container's material, drainage, height and soil volume. A direct write into the item is neither undoable nor a mark of a modified plan: Ctrl+Z would undo the item's creation instead of the edit, and closing the app would ask nothing and lose it. An edit that changed nothing commits nothing, and a value that was never set is restored as **absent** again, not as `None`. Committed dropdown and checkbox choices follow undo/redo immediately while retaining focus and selection; refreshing them does not create another command.
- **FR-EDIT-16** *(issue #522)*: A Shift+click on a canvas object picks the first **selectable** item under the cursor. Interactive editing handles retain normal Qt press delivery, including Shift+press to begin a resize or rotation. A locked layer takes the selectable flag away from its items - and its items are still drawn and still hit - so the topmost item under the cursor may be one that cannot be selected. Shift+click toggles what lies behind it (the canvas's own rule: Shift adds or removes), and with nothing selectable beneath the click goes through as before, so a locked item with nothing behind it still clears the selection.
- **FR-EDIT-17** *(issue #552)*: A **FIXED** constraint pins an object for every move path, including the Properties panel X/Y fields - the panel refuses the edit, restores the pinned values and explains why instead of moving the object. The canvas right-click menu offers **Lock position** / **Unlock position** backed by the existing `AddConstraintCommand` / `RemoveConstraintCommand` (no second lock state, no new persisted field), disabled on a locked layer; lock and unlock are separate undo steps. A padlock badge drawn upright in the Y-flipped frame marks pinned objects, including ones without a drawing anchor. Save, reopen, undo and redo preserve the lock. Automatic Parallel/Perpendicular constraint creation also preserves FIXED geometry, including FIXED members of an orientation chain: rotate the other free group, or refuse without changing graph/history when neither group can turn. Already satisfied relations need no geometry change. The orientation indicator must connect to the selected edges: unique rectangle/ellipse/circle edge types must not be confused by their shared index 0 (PR #649 owner pass).
- **FR-EDIT-18** *(issue #560)*: Panel refreshes distinguish an explicit **history transition** (undo/redo) from an ordinary notification. A history transition updates even a focused text/numeric editor and unrelated fields while preserving the selection; ordinary notifications keep protecting uncommitted typing and caret. Pending debounced text commits flush before teardown or selection change as one command per committed gesture, never one per keystroke, and refreshes never register phantom commands.
- **FR-EDIT-19** *(issue #550)*: **Combine shapes > Union** accepts any number of polygons, rectangles, circles and ellipses that are connected by contact or overlap, replaces the whole selection with one result in **one undo step**, and preserves the source's appearance (through `core/item_look.copy_visual_style`) and opaque metadata through save/reopen. **Intersect** and **Subtract** remain exactly-two-shape operations and require a real shared area, not just contact. The existing ellipse context menu entries now produce a result. A selection containing a plant or sprite, a linked or constrained object, an item on a locked layer, subjects on different layers (the result is one item, so there is no correct layer to pick), or two subjects with different non-empty metadata is refused before the preview/confirmation and leaves the scene and undo stack untouched. A union whose result would enclose a hole (a closed ring of touching shapes) is also refused, because the polygon result cannot carry the hole without drawing its connector as a stroke. Closed-shape support is `item_to_painter_path` (a circle's `rect()`, never its shadow-inflated `boundingRect()`); union connectivity is `all_paths_connected` with a 0.001 cm contact tolerance, and a point-contact union is grown by `POINT_CONTACT_MERGE_CM` = 0.01 cm so it is one contour. A result above the plan's `MAX_POLYGON_VERTICES` (16 384) is refused before the preview: the loader would drop such a polygon on reopen, so the user would lose it after saving. A result above 256 vertices keeps #472's paint bound: while it is selected (as it is right after the operation) it fills normally, and once deselected its interactive paint is a cosmetic-pen outline until it is selected again; exports, prints and reports always draw the full fill.
- **FR-EDIT-20** *(issues #592, #594)*: Canvas refresh work is proportional to what changed. After every command, lock badges refresh only for objects pinned now or already showing a badge, and the ground-band classification runs only for commands that can change an object's type, height or group membership. A dense vertex-edit overlay keeps its sampled handles while the viewport stays within the scene region the sample covered, and re-samples on zoom or after a pan beyond it. A one-item-per-command loop therefore stays linear in items, not quadratic, and a 16 384-vertex outline does not re-walk every vertex on each scrollbar step.

  Polylines above 256 points use an exact one-pixel outline while unselected on the canvas or in a minimap thumbnail (#848). Selecting restores the stored width and style. Exports retain full detail, and the saved points and geometric operations are unchanged.

- **FR-EDIT-21** *(issues #627, #635)*: A plant dragged into (or out of) a plant-parent
  or moved via the agent (`move_object` / `set_object_position`) is
  **moved and linked as ONE undoable step**: one Ctrl+Z restores both its position
  and its previous parent, and one Ctrl+Y re-applies both. The link is decided where
  the move left the items, and the move and its links run as one `CompoundCommand`.
  A bed dragged ALONE carries its child plants with no lag, and one undo puts the
  bed and its children back to the centimetre.
  Acceptance: `tests/integration/test_plant_drop_undo.py` (real mouse drags on a
  `CanvasView` and agent `move_object`/`set_object_position`: reparenting moves
  are one undo/redo pair; a bed dragged with its linked plant keeps the link; a bed
  dragged alone carries its child), `tests/unit/test_commands.py::TestCompoundCommand`
  (order, reverse undo, a step that raises rolls the ones that ran back).
- **FR-EDIT-22** *(issue #674)*: **Group** and **Ungroup** are reachable from every groupable
  object's right-click menu, not only from `Ctrl+G` / `Ctrl+Shift+G`. The entries are decided from
  the selection at menu-open time: 2+ objects (no group) offer **Group**; exactly one eligible
  group offers **Ungroup**. A group plus another object or group offers both when at
  least one selected group is eligible. Eligibility is based on representable member poses
  (FR-GROUP-01). Group nests
  the selected items (including a group) into a new outer group; Ungroup dissolves **one nesting
  level** and dissolves every eligible selected top-level group in **one undo step**. Right-clicking an unselected
  object replaces the selection first, on every item type including group, callout,
  text, journal pin and construction geometry. The background image is deliberately **not**
  groupable (it is a plan backdrop; grouping it would re-band it above ground surfaces). The menu
  never offers a row the shortcut would refuse: both read `group_item.groupable_selection` /
  `ungroupable_groups`, and dispatch calls the view's `group_selected` / `ungroup_selected`. No new
  persisted field. Acceptance: `tests/integration/test_group_context_menu.py` (13 item types, real
  `contextMenuEvent`, menu matrix, the just-grouped state, nested one-level rule, one-step
  multi-group undo, selection normalisation and group-delete subtree cleanup).
- **FR-EDIT-23** *(issue #665)*: A filled object's texture can be **turned, scaled and shifted**
  independently of its geometry from the Properties panel: **Pattern Angle** (degrees clockwise,
  0 = as authored), **Pattern Scale** (multiplier, 1.0 = authored tile), and **Pattern Offset X/Y**
  (centimetres, negative allowed), plus one **Reset Pattern** button. The values live in an
  additive per-object `fill_transform` block (`{angle_deg, scale, offset_x_cm, offset_y_cm}`);
  the identity is not written, so old plans load unchanged and `FILE_VERSION` stays. Copy
  appearance, material/pattern changes, undo/redo and save/reload preserve all four values; a
  second save/reload is stable. Geometry, area, selection and snapping are untouched. A HOUSE's
  roof tiles compose the transform with the ridge frame, so both roof planes stay mirrored.
  Acceptance: `tests/unit/test_fill_transform.py` (model round-trip, malformed-file leniency,
  composition order, rendered clockwise sign and tile period) and
  `tests/integration/test_fill_transform.py` (panel spins + Reset, one command per change, geometry
  unchanged, save/reload, copy appearance, roof composition). The 3D ground/faces keep their
  existing untransformed sampling; the control is a 2D display property (ADR-071). A textured
  path/fence (gravel path, dirt path) exposes the same four controls, because its pattern stroke
  carries the same transform.
- **FR-EDIT-24** *(issue #690)*: Converting a rectangle or polygon to **HOUSE** through the
  Properties panel's Type field or the context menu's **Change Type** creates the same linked
  `ROOF_RIDGE` the polygon tool draws, in the **same undo step** as the type change; converting
  away from HOUSE removes it **and its `ridge_item_id` link**, and undo restores the same ridge and
  the original link (stable UUID) — a save or 3D read after two conversions + two undos still
  follows the live ridge. Geometry uses `core.roof_ridge.compute_roof_ridge_endpoints` mapped
  through the item's own transform, and the ridge is built by
  `ui/canvas/roof_ridge_link.build_linked_ridge` - the same seam `PolygonTool` and the agent's
  `create_object` use. It also paints its roof through the same
  `ui/canvas/items/roof_paint.paint_roof_with_ridge` path, so a converted rectangle's tiles lap
  down-slope on both sides of the ridge exactly like a drawn house's (manual test of PR #713, 2.1).
  A converted rectangle's ridge follows the host on move, resize and rotation
  (`update_linked_ridge`, called from `itemChange`, `_apply_rotation`, the resize hook and
  `apply_rect_like_geometry` for undo/redo). Deleting a house or a group containing one removes
  its ridge (menu, Delete key and agent `delete_object` share one tree walk); trimming a house
  into an open fence removes the ridge in the same undo step; fillet/chamfer and a converted
  rectangle's corner drag re-derive it; a mirror copy strips the inherited link and builds a fresh
  ridge on the reflected outline in the same undo step, and a ridge is never a mirror source.
  Grouping a house re-runs the stacking derivation, so the ridge renders above the group rather
  than behind its fill. Acceptance:
  `tests/integration/test_house_roof_ridge.py` (including the two-conversion undo/redo lineage,
  rectangle move/resize/rotate, menu delete and corner drag) and
  `tests/unit/test_roof_tile_orientation.py` (a converted rectangle and a drawn house paint the
  identical roof over eight orientations),
  `tests/integration/test_trim_extend_tool.py`, `tests/integration/test_fillet_chamfer.py`,
  `tests/integration/test_mirror_tool.py` and the grouped-house case in
  `tests/integration/test_agent_api_default_on.py`.
- **FR-EDIT-25** *(issues #741, #740, #727, #726, #703, #712; shipped in v1.37.1 via PR #747)*: 2D drawing & CAD integrity follow-ups:
  - *Derived ridge follow-ups (#712)*: `ROOF_RIDGE` is excluded from `groupable_selection()`, preventing accidental independent grouping. Array commands (`LinearArrayCommand`, `GridArrayCommand`, `CircularArrayCommand`, `ArrayAlongPathCommand`), `OffsetTool`, and mirror copy of a group containing a `HOUSE` build fresh linked ridges in the same undo step. Project load drops invalid/stale `ridge_item_id` and orphan `owner_polygon_id` links. Context menu and Delete key on `ArcItem`, `BezierItem`, `ConstructionLineItem`, `ConstructionCircleItem`, `CalloutItem`, and `TextItem` route through `dispatch_delete_selection`, ensuring full undo/redo.
  - *Multi-layer grouped houses (#741)*: Grouping houses from different layers normalises members and linked ridges to the group layer; undo restores original layers; ungrouping leaves them on the group layer; canvas visibility falls back to the owner's group layer.
  - *Agent API group note pruning (#740)*: `delete_object` on a group deletes nested `JournalPinItem` notes in the same `CompoundCommand` undo step.
  - *Path width consistency (#727)*: Switching path styles preserves user-set widths across path presets; default widths for path styles (`GRAVEL_PATH`, `STEPPING_STONES`, `PAVED_PATH`, `WOODEN_BOARDWALK`, `DIRT_PATH`) are unified to 80 cm.
  - *Paved path geometry (#726)*: Paved paths use `FlatCap` and `BevelJoin` for shadow and border passes, eliminating rounded lobes; 3D selection outline uses `polyline_bevel_footprint` to align with the 3D kerb mesh contour.
  - *Polyline vertex bounds (#703)*: Plan loader and Agent API enforce `MAX_POLYLINE_VERTICES` (16,384), refusing hostile polylines at load and mutation boundaries.


## FR-3: Layers

- **FR-LAYER-01**: Support multiple layers (minimum: Background, Property, Hardscape, Plants, Annotations)
- **FR-LAYER-02**: Default layers created with new project, user can add custom layers
- **FR-LAYER-03**: Layer visibility toggle
- **FR-LAYER-04**: Layer lock toggle (prevent editing)
- **FR-LAYER-05**: Layer opacity
- **FR-LAYER-06**: Layer reordering (drag in layer panel)
- **FR-LAYER-07**: Assign objects to layers (default based on object type, manual override). A **group is one layered unit**: moving it to another layer carries its members and their derived roof ridges, and hiding a member's old layer does not hide a group now on another layer - undo restores every member's original layer.
- **FR-LAYER-08**: New layers are created at the top of the layer order and become the active layer, so newly drawn elements stay visible and selectable (issue #201)
- **FR-LAYER-09**: All layer operations are undoable via Ctrl+Z/Ctrl+Y: create, delete (including the item reassignment it causes), rename, reorder, visibility, lock, and opacity — an opacity slider drag coalesces into a single undo step

## FR-4: Property Objects

Pre-defined object types for common property elements:

| Object Type | Default Properties | Representation |
|-------------|-------------------|----------------|
| **House** | Footprint polygon, name | Filled polygon with roof texture option |
| **Garage/Shed** | Footprint polygon, name | Filled polygon |
| **Fence** | Polyline, height, material | Line with fence pattern |
| **Wall** | Polyline, height, thickness | Thick line with fill |
| **Path** | Polyline, width, material | Stroked path with texture |
| **Terrace/Patio** | Polygon, material | Filled polygon with texture |
| **Driveway** | Polygon, material | Filled polygon with texture |
| **Pond/Pool** | Polygon, depth | Filled polygon with water texture |
| **Greenhouse** | Polygon, dimensions | Filled polygon with glass texture |

- **FR-OBJ-01**: Each object type has appropriate default styling. For polylines, changing type through Properties or the context menu applies the new type's defaults and clears the old preset. Undo restores the previous type, preset and exact stroke; lines retain round caps and joins. Preset selection undo restores the previous pen. Styled details remain fully visible through the canvas cache, consistent with uncached output (#524, #525, #526, #471; section 8.30).
- **FR-OBJ-02**: Objects are first-class entities with editable metadata
- **FR-OBJ-03**: Objects can have custom name/label displayed on canvas
- **FR-OBJ-04**: Object metadata shown in properties panel when selected

## FR-5: Plant Objects

### FR-5.1 Plant Representation
- **FR-PLANT-01**: Plants rendered as illustrated SVG shapes (species-appropriate)
- **FR-PLANT-02**: Visual distinction between trees, shrubs, perennials, annuals
- **FR-PLANT-03**: Optional label showing name/species
- **FR-PLANT-04**: Visual indicator for plant status (healthy, needs attention, planned)

### FR-5.2 Plant Metadata (per instance)

| Field | Type | Description |
|-------|------|-------------|
| Species | Text + lookup | Scientific name (e.g., "Malus domestica") |
| Common Name | Text | Display name (e.g., "Apple Tree") |
| Variety/Cultivar | Text | Specific variety (e.g., "Honeycrisp") |
| Diameter | Number (cm) | Current canopy/spread diameter |
| Height | Number (cm) | Current height |
| Sex | Enum | Male / Female / Monoecious / Unknown |
| Planting Date | Date | When planted |
| Age | Calculated | Derived from planting date |
| Sun Requirement | Enum | Full Sun / Partial Shade / Full Shade |
| Water Needs | Enum | Low / Medium / High |
| Hardiness Zone | Text | USDA zone (e.g., "5-8") |
| Notes | Text | Free-form notes |
| Custom Fields | Key-Value | User-defined additional data |

- **FR-PLANT-05**: All metadata fields editable in properties panel
- **FR-PLANT-06**: Species field supports autocomplete from plant database
- **FR-PLANT-07**: When species selected from database, default values populated

### FR-5.3 Plant Database Integration
- **FR-PLANT-10**: Connect to Trefle.io API for plant species lookup (primary)
- **FR-PLANT-11**: Offline mode: cache previously fetched plant data locally (SQLite)
- **FR-PLANT-12**: User can create custom plant species entries (stored in local library)
- **FR-PLANT-13**: Search plants by common name, scientific name, or characteristics
- **FR-PLANT-14**: Species search first queries the complete bundled/custom offline catalog, then applies the text and trait filters before the display limit. Empty or filter-only browsing stays offline. A nonempty query with zero filtered offline matches automatically invokes the configured online fallback chain; **Search online** invokes it explicitly even when local matches exist. Online requests and selected-result enrichment run away from the GUI thread, with obsolete query/selection/closed-dialog responses discarded.

  The existing `PlantAPIManager.search()` online fallback still searches custom entries before Trefle, Perenual and Permapeople. It does not deduplicate custom-library results against provider results. Every result row shows its source (FR-PLANT-18), distinguishing a reusable user record from a fetched record. The bundled catalog is available through the shared offline search service rather than a new network-manager client.
- **FR-PLANT-24** *(issue #302)*: A plant search that every reachable database answers with **zero matches is not an error** and must never be reported as one. `PlantAPIManager.search()` raises `PlantAPIError` only when *no* configured provider answered at all (every one raised) and the custom library had no hit; if at least one provider answered — even with an empty list — the honest result `[]` is returned. `PlantSearchDialog` then shows a warning-coloured status *"No plants matched '{query}'. Try another spelling or the scientific name."* with **no modal dialog**, or *"No plant databases are configured. Add API credentials in Preferences to search online."* when `PlantAPIManager.configured_source_count == 0`. If one configured provider answered with zero matches while another *raised*, the result is still an honest zero result (no modal) but the status appends *"({sources} unavailable — check Preferences.)"* naming the failed provider(s) (`PlantAPIManager.last_search_failed_sources`), so an outage is not silently masked by a neighbour's empty answer. The red *"Search failed: …"* status plus the *"check your internet connection and API credentials"* message box is reserved for a genuine technical failure (every configured provider raised). (Before this, a query for a variety absent from every database — the reporter's *mahachanok* mango — produced the failure dialog with the credentials hint even though connection and credentials were fine; the same misreport class the #294 Preferences "Test" button had.) Pinned by `tests/integration/test_plant_search_zero_results.py` and `tests/unit/test_plant_api_manager_search.py`.
- **FR-PLANT-15** *(issue #170)*: On canvas drop or tool draw of a plant, look up the species in the bundled DB (`resources/data/plant_species.json`) by scientific name → common name → alias (case-insensitive). On hit, populate `metadata["plant_species"]` with the full record (pH, NPK demand, sun, water, calendar, hardiness) so the plant detail panel shows data immediately and US-12.10d soil-mismatch warnings fire automatically. A **gallery** drop of a named species also sizes the drawn footprint so its diameter equals the species' `max_spread_cm`, exactly like a Plant Database drop (`build_species_plant`); an unknown/custom name keeps the gallery default (TREE 200 cm, SHRUB 100 cm, PERENNIAL 60 cm). This is creation-time sizing only — an existing plant's footprint still changes only through a species assignment (FR-PLANT-17), and the 2D/3D canopy of an unmeasured plant follows its drawn footprint, so resizing or clearing `max_spread_cm` never rewrites owner geometry. (#596 manual pass: the fixed gallery diameter made an 8 m apple tree 2 m wide in 3D.)
- **FR-PLANT-16** *(issue #170)*: Bundled DB ships records for **every species exposed by the gallery** (currently 123 entries: trees, shrubs, vegetables, herbs, berries, fruits, ornamentals). Every record has `ph_min`, `ph_max`, `nutrient_demand`, `n_demand`, `p_demand`, `k_demand` populated. Where the gallery's species string differs from the canonical common name (e.g. "pea" vs "Garden Pea", "apple tree" vs "Apple Tree"), records carry an optional `aliases` array. Misses fall through to the existing API search button (FR-PLANT-14).
- **FR-PLANT-17** *(issue #213)*: Assigning a database species to an **existing** generic plant — via the plant database panel (Load Custom / Create Custom) or the Plants-menu species search (`application.py`) — writes `metadata["plant_species"]` **and** resizes the drawn footprint so its **diameter equals the species' `max_spread_cm`** (the visible change the issue requires) while keeping the plant centred. The resize is **silent** in the common case; the only thing that prompts is a **manual `spacing_radius_cm` override that conflicts with the database value** — then a dialog offers **Apply database values** (default: resize the footprint and clear the override so the database cascades) or **Keep custom values** (override *and* placed footprint left untouched). The assignment is a single undoable step (`ApplySpeciesCommand`, one undo unit, dirties the document — metadata, override, and footprint radius all revert together). Species with no usable `max_spread_cm` only update metadata (no resize). The footprint is resized via `CircleItem.set_radius_centered()`, which keeps the rotation pivot on the new centre so a rotated plant does not drift on save/reload.
- **FR-PLANT-18** *(issue #297)*: Confirming a plant search result in `PlantSearchDialog` (OK or double-click) fetches the provider's full per-species detail record via `PlantAPIManager.get_by_id()` and merges it onto the search result before it is assigned to a plant. The merge is generic (`_merge_detail_into_search_result()`, a loop over every `PlantSpeciesData` field): a field at its dataclass default — or `None`, regardless of the field's own default — in the detail response defers to the search result's value; every other field takes the detail response's value. `source_id`/`data_source`/`raw_data` always come from the detail response. Search/list endpoints can be structurally sparser than detail endpoints for the same provider — confirmed live for Trefle's `/plants/search`, which omits `growth`/`specifications`/`foliage` entirely, so `sun_requirement`, `water_needs`, `ph_min`/`ph_max`, `nutrient_demand`, `foliage_color`/`foliage_texture`, and (also detail-only) `max_height_cm`, `growth_rate`, `description` would otherwise stay at their unset defaults for every Trefle-sourced plant regardless of parser correctness. The fetch runs once, on confirm, not per browsed result (rate-limit consideration); is skipped for anything that isn't a known online provider (`data_source` not in `{"trefle", "perenual", "permapeople"}`, or an empty `source_id`) -- local custom/bundled entries and unidentifiable results have no online detail endpoint to fetch. **Two failure modes, two behaviors**: a provider signaling "no richer detail exists for this record" — `PlantDetailUnavailableError`, raised for Perenual's free-tier paywall (HTTP 429, live-confirmed not rate limiting) and for Trefle records with a present-but-null `main_species` (~4% of a live sample, all scientific-name-only species) — falls back **quietly** (logged, no user-facing warning), since nothing is actually wrong. A genuine failure — a raised error, or a successful response whose `source_id` doesn't match the one requested — shows a translated warning before falling back, so a real failure can't silently reproduce #297's own symptom. Deliberately does **not** reject on an empty/missing `common_name` alone: Trefle omits it for many genuinely valid, scientific-name-only species, and a first cut of this fix wrongly discarded fully-populated detail records on that basis (caught in senior review round 2). **Enrichment gain is provider-dependent** (measured live, senior review round 7): Trefle's detail response consistently adds `description`/`sun_requirement`/`water_needs`/`ph_min`/`ph_max`/`nutrient_demand` over its search response, but Perenual's and Permapeople's detail responses did not carry any field their own search responses lacked in the sample checked — so a confirm against those two providers still requests a detail round-trip without a measured data gain in that historical sample. Acceptance now fetches details on a worker while the dialog remains responsive. Changing the selection, starting another query or closing the dialog invalidates the pending response; only enrichment for the current selection can complete acceptance. Not a bug (their parsers may grow to use more detail-only fields later), but worth knowing before assuming every provider benefits equally. **Manual-testing finding (2026-08-10)**: a result row previously showed only `"{common_name} ({scientific_name})"`, with nothing indicating which store served it. Since the custom library is searched first (FR-PLANT-14) and is not deduplicated against API results, a stale or bogus custom entry sharing a name with a real species was visually indistinguishable from -- and silently shadowed -- the live API record; confirming it skipped enrichment entirely (`data_source == "custom"`) with no explanation shown. Every result row now shows its data source (e.g. "Tomato (Solanum lycopersicum) — Custom Plant" vs "— Trefle") via the shared `plant_source_label()` helper (`ui/plant_species_assignment.py`), also used by the properties panel's own "Data Source" tooltip so the two can't drift apart. **File-size consequence, documented not fixed (final review pass, 2026-08-11)**: `raw_data` (the full provider response, kept for `"Extensible metadata for API-specific fields"` per its own field comment) is one of the three fields `_merge_detail_into_search_result()` always takes from the detail response, deliberately and pinned by `test_source_id_data_source_and_raw_data_always_come_from_detail`. Before this fix, a Trefle-sourced plant's persisted `raw_data` was the sparse search-result payload (enrichment never ran); after it, a successfully enriched plant persists the full detail response instead -- larger, but not a new category of data: every provider's `search()` result was already persisting its own raw API response the same way. No code currently reads `raw_data` back for any provider. Left as-is rather than stripped, since removing it would contradict the existing, deliberately-tested "detail's raw_data is the richer payload" invariant on a doc-and-hygiene finding -- revisit only if `.ogp` file size becomes a measured problem.

## FR-6: Garden Beds

- **FR-BED-01**: Bed object type (polygon) for vegetable/flower beds
- **FR-BED-02**: Bed metadata: name, soil type, raised (yes/no), height if raised
- **FR-BED-03**: Beds can contain plant objects (visual grouping)
- **FR-BED-04**: Bed area automatically calculated and displayed
- **FR-BED-05**: Grid subdivision display option for planting layout

## FR-7: Measurement Tools

- **FR-MEAS-01**: Distance tool: click two points, displays distance in the global unit system (FR-MEAS-07).
- **FR-MEAS-02**: Persistent dimension annotations (add to plan, editable)
- **FR-MEAS-03**: Area display for selected polygon and circle objects
- **FR-MEAS-04**: Perimeter/circumference display for selected objects
- **FR-MEAS-05**: Scale bar overlay (Phase 6)
- **FR-MEAS-06**: Measurements snap to object vertices/edges
- **FR-MEAS-07**: Preferences offers Metric (default) and Imperial (US). Switching updates layout lengths, plant sizes, seed depth, area and real container volume without reopening the plan. Imperial layout uses feet and eighth-inches, plants whole inches, depth fractional inches, area in²/ft², volume US qt/gal. Input accepts explicit units and either decimal mark; bare imperial entries mean inches, or feet in fields whose metric value unit is metres. Switching or viewing rounded text creates no model edit. Scene values, saved geometry, Agent API units and DXF export retain centimetres (issue #673; ADR-078). Temperature, precipitation, harvest mass and the Canadian preset follow FR-MEAS-08 to FR-MEAS-10 (#907).
- **FR-MEAS-08**: The unit profile is per quantity: **length** (and the canvas), **area**, **volume**, **temperature**, **precipitation** and **harvest mass** each follow Metric or Imperial independently. Preferences offers the presets **Metric**, **Imperial (US)**, **Canada (mixed)** and **Custom**; choosing a single quantity row makes the profile Custom. The legacy `units/system` setting still reads as one system for every quantity; the profile is stored additively in `units/profile` and the six `units/<quantity>` keys, and a plan file never stores a display unit.
- **FR-MEAS-09**: Temperature is stored and computed in Celsius and displayed in °C or °F; precipitation is stored in millimetres and displayed in mm or in (at least two decimals, so a drizzle is not `0.0 in`); a new harvest entry offers kg or lb from the mass profile, while each saved harvest record keeps the unit it was entered in and that unit remains its aggregation key (totals never mix units; ADR-081). Weather panels, frost-alert thresholds, germination temperatures, generated frost-task titles and the harvest entry's default unit follow the profile, in the UI language's number format. Temperature fields accept an explicit °C/°F unit in either system (with bare entries using the active system); `core.units` also provides explicit-unit parsers (`parse_precipitation`, `parse_mass`) for precipitation and mass. A live switch refreshes all display surfaces (including canvas/3D area readouts, status bar, weather and calendar dashboard) without reopening the plan.
- **FR-MEAS-10**: **Canada (mixed)** is the recorded provisional preset: length and area imperial (feet/inches, ft²), volume, temperature, precipitation and harvest mass metric. Changing any row makes a Custom profile. Its defaults are revisited when Canadian users' feedback is available (ADR-081).

## FR-8: Object Library & Plant Lists

- **FR-LIB-01**: User can define custom object templates and plant collections (US-G4 #320: Plant Lists & Favorites panel with reserved `⭐ Favorites` and user-defined named collections).
- **FR-LIB-02**: Template / entry includes: name, scientific name, default geometry, snapshot botanical data (`PlantSpeciesData`), and user notes.
- **FR-LIB-03**: Library stored locally, persists across projects in `<app-data>/plant_lists.json` using atomic replace writes.
- **FR-LIB-04**: Drag species from list to canvas to create instances with auto-parenting to underlying beds, proper sizing, today's planting date stamped, and single-step undo.
- **FR-LIB-05**: "Update from plan" allows user-confirmed, explicit snapshot refresh from placed plants (no silent automatic overwrites).
- **FR-LIB-06**: Import/export plant lists as standalone JSON files for sharing.
- **FR-LIB-07**: Read-only Agent API (MCP) resource `garden://plant-lists` exposes catalogs of lists and entries to AI assistants.

## FR-9: File Operations

### FR-9.1 Project Files
- **FR-FILE-01**: Native project format: `.ogp` (Open Garden Planner) - JSON-based
- **FR-FILE-02**: Project file contains all object data, metadata, layer configuration
- **FR-FILE-03**: Background images: option to embed (base64) or reference (path)
- **FR-FILE-04**: Project files are human-readable and version-control friendly
- **FR-FILE-05**: Save/Save As/Open dialogs with recent files list
- **FR-FILE-06**: Auto-save at a configurable interval keeps the complete plan through Save's canonical serializer, including pending property edits, dragged journal pins and every plan-level store (#797). It writes `~autosave_<name>__<document_uuid>.ogp` beside a saved plan or `~autosave_untitled__<document_uuid>.ogp` in the system temporary directory, reusing that document's path on timer ticks and preserving other documents' snapshots, without marking the document clean or changing its filename/recent files. Recovery loads that complete document and leaves it untitled and dirty.
- **FR-FILE-07**: Startup offers a newer autosave for an untitled plan and for the ten recent saved plans; opening a saved original through the GUI also offers its adjacent recovery (#797). Accepted recovery stays untitled and dirty, with its source retained until save/discard. No preserves the snapshot; Discard removes only that candidate. An accepted or failed recovery must not silently fall through to loading the old original. Cleanup only removes snapshots created or adopted by the current document, including the old untitled snapshot after Save As.
- **FR-FILE-08** (issue #199): Save/Open/export dialogs default to a safe, writable location — the open project's folder when one exists, otherwise `<Documents>/Open Garden Planner` (`app/paths.get_projects_dir()`). They must **never** default to the process working directory, which for a packaged build is the install folder; user data stored there is destroyed on upgrade/uninstall. Complemented installer-side by user-data preservation (see deployment view §7.2): the uninstaller backs up any `$INSTDIR\*.ogp` to `Documents\Open Garden Planner\Recovered Plans` before removing the install directory.

### FR-9.2 Export
- **FR-EXP-01**: Export to PNG (configurable DPI: 72, 150, 300). Object labels are sized for the output; a text note keeps the size it has on the plan at every DPI and paper size (#789). A bed's succession badge has the object labels' size in every exported picture (#836).
- **FR-EXP-02**: Export to SVG (vector, scalable). The file states the requested physical size (`width`/`height` in mm) and is the picture the PNG export paints: textures, clipped shapes (roofs, glasshouses, shadows) and pattern angles included. Text stays editable text and names a generic fallback font family (#787, ADR-076). A raster picture drawn as a pixmap — a plant or furniture sprite, a shadow layer, a scene image — is written no finer than one pixel per 300-dpi unit, the resolution the drawing is stated at, and never enlarged: the canvas's power-of-two raster level does not reach those pictures (#850). Repeating fill-pattern brush tiles keep their periodic `fill_patterns.tile_level` tile (up to 512 × 512 px at `DETAIL_LEVEL`) rather than being non-periodically resampled.
- **FR-EXP-03**: Print support with scaling and page layout (Phase 6). At a fixed scale each sheet shows its tile of the plan and nothing else: nothing is printed on the margin or over the footer (#788). Object labels are readable at the printer's resolution; a text note keeps its plan size (#789). The page starts as A4 landscape with a 10 mm margin on every side; the Print Options dialog states the number of sheets the printout has, with or without the legend; a fitted printout states the scale it was fitted at (#836). The **Grid** checkbox paints the canvas grid at the canvas's own spacing over the plan, at a stated 0.15 mm line width (#868). A fixed-scale print's pages run **top row first**; a plan height that is not a whole number of tiles leaves the plan's short **bottom** row on the **last page**, its strip at the top of that sheet with blank paper below it (#871).
- **FR-EXP-04**: Export selected objects only or entire canvas
- **FR-EXP-05**: Export includes visible layers only (or all, user choice)
- **FR-EXP-06**: Plant list export: CSV with all plant metadata
- **FR-EXP-07**: Export to DXF (AutoCAD R2010+); shapes map to LWPOLYLINE/CIRCLE/ELLIPSE; layers preserved; 1 unit = 1 cm
- **FR-EXP-08**: Multi-page PDF report with configurable pages (cover, overview, bed details, plant list, legend); paper size A4/A3/Letter/Legal, landscape/portrait. Plan pictures are 300 dpi. The plant list runs over as many pages as it needs and names every plant (its own name, else its species). **Its Type column is the species' cycle** (Annual / Biennial / Perennial, in the UI language), falling back to the object type only when the plant has no species record — a species whose cycle is unknown shows "—" (#869). A bed-detail page shows the bed in context with a minimum extent of 150 cm; small beds next to each other share a page. The legend lists the object types and plants on the plan with a sample of each; **a plant's sample includes the full sprite** — its foliage is not clipped — and the swatch is 9 mm (#864). The cover carries the plan's title — for a plan opened from an example, the example's name (#788, ADR-076). The Harvest Summary and the Garden Notes also run over as many pages as they need; every page is counted by the progress and titled with its number; a plan that was never saved is named in the UI language (#836). **Harvest units are translated in the summary** while the stored unit stays a stable key (#899); the report's numbers (plant positions, money, totals) use the UI language's decimal mark (#860).

### FR-9.3 Import
- **FR-IMP-01**: Import `.ogp` project files
- **FR-IMP-02**: Import SVG as editable objects (basic support, future)
- **FR-IMP-03**: Import plant list from CSV (batch add plants, future)
- **FR-IMP-04**: Import DXF (LINE, LWPOLYLINE, CIRCLE, ARC, ELLIPSE, SPLINE); configurable scale factor; layer selection; single undo action

## FR-10: User Interface

### FR-10.1 Main Window Layout
```
+------------------------------------------------------------------+
|  Menu Bar                                                         |
+----------+----------------------------------------+--------------+
|          |                                        |              |
|  Object  |                                        |  Properties  |
|  Gallery |              Canvas                    |    Panel     |
|          |                                        |              |
|          |                                        +--------------+
|          |                                        |              |
|          |                                        |   Layers     |
|          |                                        |    Panel     |
+----------+----------------------------------------+--------------+
|  Status Bar (coordinates, zoom level, selection info)             |
+------------------------------------------------------------------+
```

### FR-10.2 UI Requirements
- **FR-UI-01**: Modern, flat design consistent with Windows 11 aesthetics
- **FR-UI-02**: Branded green theme with light/dark variants. Every chrome surface — painted charts and the canvas rulers included — follows the app's theme, whatever the operating system's mode (#791, ADR-039 addendum).
- **FR-UI-03**: Fixed sidebar panels (not dockable/floating)
- **FR-UI-04**: Keyboard shortcuts for all common operations
- **FR-UI-05**: Context menus (right-click) for relevant actions
- **FR-UI-06**: Tooltips on all toolbar buttons
- **FR-UI-07**: Status bar: cursor coordinates, zoom %, selection count, current tool
- **FR-UI-08**: Welcome screen with recent files
- **FR-UI-09**: Remember window size, position, panel states between sessions
- **FR-UI-10**: The category toolbar opens visual thumbnail galleries for browsing and placing objects and plants.
- **FR-UI-11**: Fullscreen preview mode (F11) hiding all UI overlays
- **FR-UI-12**: Toggleable object labels on canvas
- **FR-UI-13** *(issue #304)*: Across the main toolbar and the constraint toolbar **exactly one tool button is highlighted at any time — the active tool's**. The two toolbars own separate exclusive `QButtonGroup`s, so the app reconciles them itself: `ToolManager` emits `tool_type_changed(ToolType)` alongside the display-name `tool_changed(str)`; `GardenPlannerApp` forwards it to both toolbars' `set_active_tool()`, each of which unchecks its own group when the active tool is not one of its buttons. (Before this, the sync was a hard-coded map from tool *display name* to `ToolType` that knew only three of the ~15 constraint tools — every other tool, e.g. **Equal Size**, never reached the toolbars at all, so **Select** stayed highlighted too and the user could only reach objects via right-click; keying on display names — several of which are translated at import — was a second fragility the type-keyed signal removes.) Pinned by `tests/integration/test_toolbar_highlight_sync.py` (which drives every constraint-toolbar tool plus the main-toolbar tools through the real window).
- **FR-UI-14** *(issue #569, updated by #986)*: Preferences keeps every control at its natural height on a short screen. Each tab's settings form (`FR-UI-PREF-01`) lives in its own scroll area with Save / Cancel outside every viewport, so Tab reveals the last setting instead of a control squeezed to zero height; the dialog opens wide enough to display all five tabs without horizontal scroll arrows and tall enough for the tallest tab, both capped to the available screen. Pinned by `tests/integration/test_preferences_layout.py` at 400 and 800 px, 10 and 14 pt, in both themes.

### FR-10.3 Object Gallery
- Category-based thumbnail gallery (Trees, Shrubs, Flowers, Furniture, etc.)
- Each item: illustration thumbnail (~64-80px) + name label
- Click thumbnail to enter placement mode
- Drag from thumbnail to canvas for direct placement
- Category popups fit the screen work area and scroll their results. Name
  and plant trait filters pack matches at the top and clear on reopening.
- Flowers & Perennials offers separate localized entries for *Tagetes erecta*,
  *Calendula officinalis* and *Pelargonium × hortorum* (#950).

### FR-10.4 Accessibility
- **FR-UI-20**: Keyboard navigation for all functions (Deferred / partial; see ACCESSIBILITY.md for current keyboard shortcut coverage and navigation boundaries)
- **FR-UI-21**: High contrast mode support (Deferred / platform-inherited; see ACCESSIBILITY.md)
- **FR-UI-22**: Configurable font sizes in UI (Deferred; see ACCESSIBILITY.md)

## FR-11: Internationalization

- **FR-I18N-01**: All UI strings translatable via Qt Linguist (tr() calls)
- **FR-I18N-02**: English as default language
- **FR-I18N-03**: German translation shipped at launch
- **FR-I18N-04**: Language selectable via View > Language; restart applies the saved choice
- **FR-I18N-05**: Extensible: contributors can add languages via .ts files
- **FR-I18N-06**: Plant scientific names not translated (Latin)
- **FR-I18N-07**: All registered target languages must completely cover the source-derived UI key set. Both new UI strings and new language registrations require complete catalogs, valid placeholders and matching compiled output before merge. Missing localized companion explanations fall back to English; German explanations are selected only for German (#496).
- **FR-I18N-08**: Spanish localization (`es`, "Español") shipped with 100% key coverage of all source strings, collision-free menu accelerators, valid placeholders, and NSIS installer support.
- **FR-I18N-09**: Russian localization (`ru`, "Русский") shipped with 100% key coverage of all source strings, collision-free menu accelerators, valid placeholders, and NSIS installer support.
- **FR-I18N-10**: Numbers, month names and weekday names in the UI follow the UI language, never the operating system's locale on its own; the system contributes its region only when it speaks the same language (#792, ADR-077).
- **FR-I18N-11**: A number field accepts a comma or a point as the decimal mark in every UI language, typed or pasted (keyboard or context menu), and accepts back what the UI shows; a single mark is never read as a thousands separator, and a free-text number field refuses `nan`, `inf` and exponents; machine-readable files (.ogp, DXF, CSV, clipboard rows) keep a decimal point in every language, while a reader-facing picture (SVG text, PDF report) follows the UI language like the canvas (#792, #860, ADR-077).
- **FR-I18N-12**: The UI language does not choose date and time conventions: every date field shows ISO (`yyyy-MM-dd`), every time field 24 hours, every calendar popup starts on Monday, and a date written in text names its month ("7 Jun 2026"), in every UI language and on every system (#792, ADR-077 decisions 7 to 9).
- **FR-I18N-13**: French localization (`fr`, "Français") shipped with 100% key coverage of all source strings, collision-free menu accelerators, valid placeholders, and NSIS installer support (#553).

## FR-12: Visual Rendering

- **FR-VIS-01**: Tileable PNG textures for materials (grass, wood, stone, water, etc.)
- **FR-VIS-02**: Illustrated SVG plant shapes (category-based + unique popular species)
- **FR-VIS-03**: Subtle drop shadows on all objects, always enabled
- **FR-VIS-04**: Visual scale bar overlay on canvas. Its label is readable on every background and never covered by the minimap *(issue #793)*.
- **FR-VIS-05**: Object labels (plant names, custom text) toggleable per-object and globally
- **FR-VIS-06** *(issue #793)*: Every label on the canvas (object name, area, dimension and constraint text, scale bar) is drawn over a halo and shows a contrast of at least **4.5:1** (WCAG AA) between its text and what surrounds the text, on any background. A dimension's text is a darker shade of its line's colour where the line colour alone would not reach that. An object's label is centred on the object at every zoom and is drawn above all objects. Labels never overlap: when the plan is zoomed out, an object smaller than 14 px on screen shows no label, and of two labels that would touch the larger object's is shown; the selected object always shows its label. An export shows the labels the canvas shows. Dimension text participates in that same placement. Owner label stacks move together inside the plan edge; spacing arcs leave edit handles and annotations clear. Minimap thumbnails omit diagnostics without changing live visibility (#843).
- **FR-VIS-07** *(issue #793)*: A text note keeps its letter spacing at every zoom. Its **Size** in the Properties panel is the height of its font on the plan in centimetres (the default note is 37 cm; capital letters are about 70 % of that); a plan file's stored text sizes are unchanged and draw as before *(issue #836)*. Stored whole-point sizes resolve at a fixed 96 dpi into plan-scaled pixels, so another screen DPI does not change a note's plan size. The historical 96 dpi appearance is retained. Native Windows pixel tests, including a full-hinting negative control, pin letter spacing (#872, #874).
- **FR-VIS-08** *(issue #786)*: With **View > Overlays > Show Spacing Circles** on (the default), a plant that is too close to a neighbour is marked by a thin dashed warning line drawn only where its spacing circle overlaps that neighbour's; nothing is filled. The selected plant shows its whole spacing circle; a plant whose spacing is fine and that is not selected shows none. Two plants are compared only within one storey: a tree is never reported against what grows under its crown (ADR-028 addendum). The Diagnostics panel lists the same warnings.
- **FR-VIS-09** *(issue #786)*: Exported pictures of the plan (PNG, SVG, PDF report, print, the Agent API's `render_canvas_image`) show no diagnostic overlay: no spacing circle, companion ring, antagonist, capacity, sun-mismatch or guild badge, and no soil or crop-rotation border. Diagnostics remain available through the Diagnostics panel and `get_diagnostics`. A bed's succession badge is not a diagnostic: it is in every picture. On the canvas it is drawn above the plants of its bed and only where it lies inside the bed and covers at most a quarter of it *(issue #836)*. An upright succession tag is contained by the actual transformed bed outline and reserves room against other labels. Where text has no room, a compact crop-following arrow remains; below 3 screen pixels no readable indicator fits (#844).

## FR-13: Additional Object Types (Phase 6)

### Outdoor Furniture
- Table (rectangular, round), chair, bench, parasol/umbrella, lounger, BBQ/grill, fire pit, planter/pot
- Package 3a (#308, FR-30): sandbox, trampoline, hot tub, swing, picnic table, hammock

### Garden Infrastructure
- Raised bed, compost bin, greenhouse, cold frame, rain barrel, water tap, tool shed
- Package 3a (#308, FR-30): wheelbarrow, pergola, bird bath

### Path & Fence Styles
- Paths: gravel, stepping stones, paved, wooden boardwalk, dirt
- Fences: wooden, metal/wrought iron, chain link, hedge (living fence), stone wall

## FR-14: Snapping & Alignment (Phase 6)

- **FR-SNAP-01**: Snap to object edges and centers, with visual guide lines. Both moving selections and targets use geometric object frames; spacing rings, badges and other paint overflow do not move anchors (#841).
- **FR-SNAP-02**: Align left, right, top, bottom, horizontal center and vertical center using geometric object frames, including rotated items and group members; diagnostic decorations have no effect (#841).
- **FR-SNAP-03**: Distribute horizontally or vertically by geometric frame centers, independently of diagnostic paint (#841).
- **FR-SNAP-11**: Snap toggleable independently from grid snap
- **FR-SNAP-12**: Visual snap guide lines during drag operations

## FR-15: Soil Health Tracking (Phase 12, US-12.10)

- **FR-SOIL-01**: Per-bed soil test entry via right-click → "Add soil test…"; project-wide default via Garden → "Set default soil test…"
- **FR-SOIL-02**: Records pH (0–14), Rapitest categorical NPK levels (N/P 0–4, K 1–4) and secondary nutrients (Ca/Mg/S Low/Medium/High), free-text notes, and optional Lab-mode ppm values
- **FR-SOIL-03**: Effective record hierarchy — bed's latest → project-wide default → none
- **FR-SOIL-04**: Records persist in the `.ogp` file under top-level `soil_tests` and survive save/load round-trip
- **FR-SOIL-05**: Adding a record is undoable via the standard command stack and marks the project dirty
- **FR-SOIL-06** (US-12.10b): Canvas overlay tints beds by overall / pH / N / P / K health bucket; untested beds show a hatched-grey pattern
- **FR-SOIL-07** (US-12.10c): Amendment calculator emits per-bed quantities (g or kg) for pH/NPK/secondary deficits; an Amendment Plan dialog aggregates totals across beds
- **FR-SOIL-08** (US-12.10d): Plant-soil compatibility warnings draw an amber (1 mismatch) or red (≥2 mismatches) border on beds whose hosted plants conflict with the effective soil record; mismatches also surface as Dashboard cards
- **FR-SOIL-09** (US-12.10e): The soil-test dialog's History tab lists past records date-descending and renders pH/N/P/K trend sparklines
- **FR-SOIL-10** (US-12.10e): Seasonal reminder badge — a clock icon at a bed's top-right corner, shown only in sampling months (Mar/Apr, Sep/Oct) when the latest test is older than 180 days; clicking it opens the soil-test dialog. Untested beds are deliberately not flagged.
- **FR-SOIL-11** (US-12.11): Amendment library is user-toggleable. The Amendment Plan dialog hosts an inline collapsible panel listing every bundled amendment as a checkbox, grouped Organic / Mineral / Structural; the user disables substances they don't have on hand and the calculator only picks from the enabled set. The allowlist persists per project under `enabled_amendments`; `None` (the default) means every amendment is enabled.
- **FR-SOIL-12** (US-12.11): Multi-nutrient credit. When a single substance covers multiple deficits (e.g. NPK compound fertilizer 15-6-12), the calculator picks it once and credits all co-fixed nutrients in `AmendmentRecommendation.credits`; the rationale text reads e.g. "Raises N 1→3 + also raises P 1→3, K 1→3" instead of three separate rows. A `prefer_organic` flag on the project (default true) biases tie-breaks toward organic substances; the user can flip it from the same panel.
- **FR-SOIL-13** (US-12.11): Soil-texture-driven structural amendments. `SoilTestRecord` carries an optional `soil_texture` (`sandy`, `loamy`, `clayey`, `compacted`); after the nutrient phase the calculator emits structural-pick rows for sand / perlite / vermiculite / diatomaceous earth driven by the texture (clayey → drainage + aeration; sandy → water retention; compacted → aeration; loamy / `None` → no structural picks).

## FR-16: Shopping List (Phase 12, US-12.6)

- **FR-SHOP-01**: Garden → Shopping List… opens a modal dialog grouping items into Plants / Seeds / Materials.
- **FR-SHOP-02**: Plants are aggregated from canvas TREE/SHRUB/PERENNIAL items by the first available identifier on `metadata.plant_species` — `source_id`, then `scientific_name`, then `common_name`. Bundled-DB plants (where `source_id == ""`) are aggregated by `scientific_name`. The row shows count and the average current spread.
- **FR-SHOP-03**: Seed gaps = species placed in the plan but not present in the project's `seed_inventory`; one packet-sized row per gap.
- **FR-SHOP-04**: Materials roll in: (a) soil amendments aggregated across beds via `SoilService.calculate_amendments`, mirroring the Amendment Plan dialog totals; (b) one "Soil fill" row (m³) — total bed area × per-bed fill depth (default 30 cm, configurable via Properties Panel → "Soil depth" spinbox stored in `metadata["soil_depth_cm"]`); (c) one "Mulch" row (m²) — total bed area. IDs `"soil_fill:m3"` and `"mulch:m2"` are stable so saved prices survive plan rebuilds.
- **FR-SHOP-05**: User-entered prices are editable in the dialog and persist with the project file under `shopping_list_prices` (keyed by item ID); reopening the project restores them. Orphan entries (items no longer in the plan) are pruned on project save.
- **FR-SHOP-08**: Canonical species key — `models.plant_data.species_key(species_dict)` is the single sanctioned way to derive a stable dict key from a species dict (priority: `source_id` → `scientific_name` → `common_name`, normalised lower+strip). See ADR-016.
- **FR-SHOP-06**: Export targets — CSV (`ExportService.export_shopping_list_to_csv`), PDF (`PdfReportService.export_shopping_list_to_pdf`), and tab-separated clipboard text.
- **FR-SHOP-07**: Amendment Plan dialog hands off to the shopping list via an "Add to Shopping List" button (replacing the prior plain-text clipboard placeholder).

## FR-17: Pest & Disease Log (Phase 12, US-12.7)

- **FR-PEST-01**: Right-click on any bed (rectangle/circle/polygon with a bed-type) or any plant (circle item) shows "Log Pest/Disease…" in the context menu, opening `PestLogDialog`.
- **FR-PEST-02**: Each entry stores date, type (`pest`/`disease`), name, severity (`low`/`medium`/`high`), treatment notes, free-form notes, optional photo, and a `resolved` flag (`PestLogRecord` in `models/pest_log.py`).
- **FR-PEST-03**: Records are persisted under top-level key `pest_disease_logs` in the .ogp file, shape `{target_id: PestLogHistory.to_dict()}` where `target_id` is the bed or plant UUID.
- **FR-PEST-04**: Photos attached via the dialog are copied into `{project_dir}/pest_photos/{uuid}_{filename}`; the record stores a project-relative POSIX path so the project file remains portable. Attaching a photo requires a saved project (button disabled with explanatory tooltip otherwise).
- **FR-PEST-05**: All add/edit/delete actions go through `AddPestLogCommand` / `EditPestLogCommand` / `DeletePestLogCommand`, which snapshot the prior history dict for undo/redo.
- **FR-PEST-06**: A "History" tab in the dialog lists past entries for the same target sorted newest-first, with per-row Edit and Delete buttons; resolved rows are visually flagged but not hidden.
- **FR-PEST-07**: A sidebar `PestOverviewPanel` ("Active Pest/Disease Issues") aggregates every unresolved record across the garden, sorted newest-first; double-clicking a row reopens the dialog focused on that target. Targets that no longer exist on the canvas display as "(deleted item)".
- **FR-PEST-08**: When a new season is created (Garden → New Season), only `resolved=False` records carry forward to the new season file. Resolved entries stay in the previous season file as historical record. This makes permanent issues (e.g. tree borers) persist while one-off treated outbreaks (e.g. an aphid bloom) drop off automatically.

## FR-18: Garden Journal (Phase 12, US-12.9)

- **FR-JOURNAL-01**: The Journal Pin tool (toolbar / shortcut **J**) drops a map-pin marker at the click position and opens `JournalNoteDialog` for the new entry. Pins use `ItemIgnoresTransformations` so they stay at a constant screen size at every zoom level. Because Qt's `itemAt` never returns such an item, the canvas owns the pin hit test: a click on the head selects it, Ctrl/Shift toggles it with the rest of the selection, a drag moves it as one undo step, and a double-click opens the note. The minimap masks overlays by paint (`ItemHasNoContents`), not visibility, so its periodic thumbnail refresh never clears a selected pin or a group containing one.
- **FR-JOURNAL-02**: Each entry stores ISO date, multi-line plain text, optional photo, and the pin's scene coordinates (`JournalNote` in `models/journal_note.py`). Notes are persisted under top-level key `garden_journal_notes` in the .ogp file, keyed by the note's own UUID (independent of any bed or plant).
- **FR-JOURNAL-03**: All add / edit / delete actions are wrapped in `AddJournalNoteCommand` / `EditJournalNoteCommand` / `DeleteJournalNoteCommand`, snapshotting the prior dict for undo/redo. The pin item and note dict are added and removed atomically.
- **FR-JOURNAL-04**: Photo attachments are copied into `{project_dir}/journal_photos/{uuid}_{filename}` (parallel to `pest_photos/`); the note stores a project-relative POSIX path so .ogp files stay portable. Attaching a photo requires a saved project (button disabled with explanatory tooltip otherwise).
- **FR-JOURNAL-05**: A sidebar `JournalPanel` ("Garden Journal") lists all notes reverse-chronologically with a text-search box and an optional from/to date range filter. Double-clicking a row centres the canvas viewport on the pin and re-opens its editor.
- **FR-JOURNAL-06**: Double-clicking a pin (or "Edit Note…" in its right-click menu) opens `JournalNoteDialog`. The dialog's photo thumbnail is clickable and opens the file in the system image viewer; the click path is jailed to the project's `journal_photos/` directory.
- **FR-JOURNAL-07**: An optional "Garden journal notes" checkbox on the PDF export dialog adds a Garden Notes page to the multi-page report — a chronological list of every entry with date, text, and photo filename footnote. The page is rendered by `_render_garden_notes` in `pdf_report_service.py` and the option is plumbed via `PdfReportOptions.include_garden_notes` + `garden_journal_notes`.
- **FR-JOURNAL-08**: Journal notes are date-pinned historical records and do **not** carry over when a new season is created (`create_new_season` drops `journal_pin` canvas items and clears `garden_journal_notes` on the new season's data). The previous season file retains them as the canonical record.


## FR-19: CAD Precision — Typed Coordinate Input + Unified Snap (Phase 13, Package A)

- **FR-INPUT-01** (US-A1): Relative coordinate input `@dx,dy` types a vertex at `(last_point.x + dx, last_point.y − dy)`. The Y-flip implements math convention (`+dy` = up on screen). Available on every multi-click drawing tool (polyline, polygon, rectangle, circle, ellipse, construction line, construction circle) via the status-bar field and the Dynamic Input overlay. Without an anchor point, relative input is rejected with an inline red error tint *and* the parser's diagnostic surfaces in the field's tooltip (e.g. "Relative input requires an existing point to anchor to"); the diagnostic clears on the next keystroke or successful commit.
- **FR-INPUT-02** (US-A2): Polar coordinate input `@dist<angle` (degrees, `0° = east`, CCW positive) types a vertex at `last_point + (dist·cos θ, −dist·sin θ)`. Polar input without a `@` prefix is also accepted and treated as relative to the last point. Polar input requires exactly one `<`. Without an active `last_point` the parser raises `ParseError` (no silent fallback to origin).
- **FR-INPUT-03** (US-A4): Dynamic Input overlay — a frameless distance/angle entry follows the cursor inside the canvas viewport. Visible only when (a) dynamic input is enabled in the View menu, (b) the active tool is not SELECT, and (c) the active tool has a `last_point` to anchor against. Tab cycles fields, Enter commits, Esc returns focus to the canvas. The overlay and the status-bar field mirror a single `CoordinateInputBuffer` per CanvasView; typing in one updates the other live.
- **FR-INPUT-04**: Smart decimal/separator handling (rules A–F in `parser.py`): `;` is always a field separator, mixed `.`/`,` resolves to `.` decimal + `,` separator, comma-only inputs disambiguate by count (1 → separator, 3 → locale decimal pair, 2 → ambiguous with locale-decimal preference and `parse_alternative()` exposing the secondary reading). Whitespace also works as a separator everywhere.
- **FR-SNAP-04** (US-A3): Midpoint snap — yields the midpoint of every straight edge from rectangles, polygons, polylines and construction lines near the cursor. Toggle in View menu → "Snap to Midpoints"; persisted via `AppSettings.midpoint_snap_enabled` (default on). Visual glyph: filled green triangle.
- **FR-SNAP-05** (US-A3): Intersection snap — computes pairwise segment-segment intersections between edges of items near the cursor, capped at 60 segments per query for predictable latency. Self-intersections within a single item are filtered out to avoid duplicating endpoint mode at polygon vertices. Toggle in View menu → "Snap to Intersections"; persisted via `AppSettings.intersection_snap_enabled` (default on). Visual glyph: green X.
- **FR-SNAP-06**: Snap engine performance — a 1000-item scene snaps under 16 ms per query (60 fps budget); enforced by `tests/unit/test_point_snapper.py::test_perf_end_to_end`. The quadtree pre-filter rebuild is guarded by a warm-up plus five repeated samples in `tests/unit/test_snap_spatial_index.py::test_perf_thousand_items`: the **median** build must be below 200 ms and the median of five 100-query batches below 1 ms. This is a shared-runner regression guard, not a claim that a single wall-clock sample is 200 ms: the historical Python 3.11/Linux single-sample outlier was 284 ms, while repeated local Python 3.12/Windows samples were approximately 15 ms. The median rejects a sustained regression while absorbing an isolated scheduler spike; the platform assumptions and evidence are recorded in ADR-020's #354 addendum.

## FR-20: CAD Precision — Curve Tools, Corner Edits, Reference-Point Snaps (Phase 13, Package B)

### FR-20.1 Curve Tools
- **FR-DRAW-08** (US-B1): Cubic Bezier pen tool. Click-drag per anchor — drag direction sets the outgoing handle; the incoming handle is mirrored automatically for a smooth tangent default. Double-click or Enter commits the curve. ESC cancels. A placed curve is reshaped in place via control handles (see FR-EDIT-12). Shortcut: `B`.
- **FR-DRAW-09** (US-B2): 3-point arc tool. Click **start → end → bulge** — the 2nd click sets the arc's end and the 3rd sets the curvature (the point the arc bulges through). The unique circular arc through the three points is computed via the circumcenter (`core/cad_geometry.arc_from_three_points`) and rendered as an `ArcItem`. (Click order chosen per manual-test feedback on #195: users fix the span first, then dial in curvature, rather than the classic start→through→end order.) The arc is rendered from exact cubic-Bézier segments (`arc_to_painter_path`), so the drawn curve terminates precisely on the user's clicks at any radius — Qt's `arcTo` could otherwise drift the rendered end by millimetres on a shallow, large-radius arc (FR-EDIT-13, ADR-025). If the three points are collinear (twice the signed triangle area ≤ 1.0), the tool falls back to a 2-vertex polyline (start→end) and a status-bar note. Shortcut: `A`.

### FR-20.2 Corner Editing
- **FR-EDIT-10** (US-B3, revised 2026-10-31): Fillet tool — round a polyline / polygon / rectangle corner with a tangent arc. The picked corner vertex is replaced in the SAME item by the two tangent points (at distance `r/tan(α)` along each edge from the corner) plus an arc sampled between them (`cad_geometry.sample_arc_points`; maximum chord deviation `FILLET_ARC_TOLERANCE_CM = 0.02 cm`). The rounded corner therefore moves, groups, saves, deletes and undoes with its host; the old free-standing `ArcItem` stayed behind when the host moved and left the fill as a straight chamfer (owner manual test 2026-10-31). The most-recently-used radius persists in `AppSettings.fillet_last_radius_cm`; press `R` mid-session to change it. If the radius is too large for the corner (offset > either edge length) the click is ignored with a status-bar hint. Shortcut: `Shift+F`. Filleting a rectangle is a **destructive conversion** (rect → polygon); a raised bed becomes a **garden bed** polygon because its wooden frame has no polygonal form (adopting that type's soil fill pattern while keeping the bed's colour), and a type with no polygonal form (furniture, containers, trellis) is refused. A corner whose own vertex or incident edge carries a constraint is refused; constraints on other vertices/edges are renumbered. Undo restores the rectangle (ADR-022).
- **FR-EDIT-11** (US-B3, revised 2026-10-31): Chamfer tool — bevel a corner with a straight cut at distance `d` along each adjacent edge. Same picking + persistence model as Fillet (`AppSettings.chamfer_last_distance_cm`, press `D` to change). No arc is created — only the host item's vertex list changes. Rectangles convert to polygons just like fillet, with the same type mapping (raised bed → garden bed; types with no polygonal form are refused) and the same corner-scoped constraint refusal. Shortcut: `Shift+C`.

### FR-20.3 Reference-Point Snaps
- **FR-SNAP-07** (US-B4): Nearest snap — yields the closest point on any visible edge or curve to the cursor as a fallback below all other snap modes. Priority 45 (lowest), default off (avoids surprising users who rely on free placement near edges). Toggle in View menu → "Snap to Nearest Point"; persisted via `AppSettings.nearest_snap_enabled`. Visual glyph: hourglass.
- **FR-SNAP-08** (US-B5): Perpendicular snap — drops a foot from the active tool's `last_point` onto the nearest straight edge in range. Requires a `reference_point` (no candidate without an anchor — purely cursor-based perpendicular is meaningless). Priority 25. Default off. Toggle in View menu → "Snap Perpendicular"; persisted via `AppSettings.perpendicular_snap_enabled`. Visual glyph: ⊥.
- **FR-SNAP-09** (US-B6): Tangent snap — from the active tool's `last_point` to a circle or arc, computes the contact point of the tangent line via `α = acos(r/|RC|)`. Returns the tangent point closer to the cursor when both solutions are visible. Reference points inside the circle or at the center yield no candidates. For arcs, candidates are filtered to those lying within the arc's sweep. Priority 26. Default off. Toggle in View menu → "Snap Tangent"; persisted via `AppSettings.tangent_snap_enabled`. Visual glyph: small circle + tangent line.
- **FR-SNAP-10** (issues #196/#192/#197): Snap → durable constraint. When a drawing tool commits a vertex at a snapped point, the snap becomes a geometric constraint stored on the scene's `ConstraintGraph` (via the undoable `AddConstraintCommand`): NEAREST/PERPENDICULAR on a straight edge → `POINT_ON_EDGE` (the vertex rides that named edge); MIDPOINT → `COINCIDENT` (vertex pinned to the edge midpoint); NEAREST on a circle/arc → `POINT_ON_CIRCLE`; TANGENT on a circle/arc → `POINT_ON_CIRCLE` + the new `TANGENT` constraint (TANGENT = edge⟂radius; the pair welds the contact to the rim *and* keeps the edge tangent, robustly under drag — see ADR-024). The source edge is identified by `SnapCandidate.source_edge_index` and resolved to concrete anchors by matching `get_anchor_points(source)`. Emitted constraints are enforced by the existing drag pipeline: dragging the reference item drags the constrained vertex along (`_compute_constraint_propagation`), and dragging the constrained item keeps its vertex on the edge/circle (`_enforce_point_on_edge_positions`). A perpendicular snap intentionally emits `POINT_ON_EDGE` rather than the rotation-only `PERPENDICULAR` type (see ADR-024).

### FR-20.4 Paper Space — DROPPED

US-B7 (Paper Space MVP) and the FR-LAYOUT-01 … FR-LAYOUT-06 entries that previously lived here were removed during PR #191 manual-test review. The existing `pdf_report_service` (FR-12.5) already produces multi-page PDFs at chosen paper sizes (A4 / A3 / Letter / Legal) with a built-in scale bar, which covers the user-visible value a Paper Space tab would have provided. The `paper_space/` UI package, viewport item, title block item, scale bar item, and the `paper_layouts` persistence schema were all deleted from the codebase before merge. `FILE_VERSION` stays at 1.4 because the bezier and arc item types (also part of Package B) are still real. The loader silently ignores any `paper_layouts` key found in `.ogp` files saved by short-lived draft builds.

### FR-20.5 Curve Editing (Package B follow-up)
- **FR-EDIT-12** (US-B9, issue #193): In-place reshape of placed Bezier and Arc curves. Selecting a curve shows draggable control handles (`CurveEditMixin` + `CurveControlHandle`); deselecting hides them. *Bezier*: an on-curve handle per anchor (drag carries both tangent handles along) plus a tangent handle for each anchor's active control point — dragging a tangent mirrors the opposite one for a smooth (C1) join, **Alt** breaks it into a corner; endpoint anchors expose only their single live handle. *Arc*: start / through / end handles (any drag recomputes the 3-point arc, so the through-point changes curvature with endpoints fixed) plus a read-only centre marker; a drag that would make the points collinear is rejected. Each drag commits exactly one undo step (`SetCurveGeometryCommand`, geometry-snapshot). The arc persists its through-point (additive `through_x`/`through_y`; legacy files derive the angular midpoint) so handles round-trip through save/reload. Reshape only — adding/deleting anchors or arc control points is out of scope. (ADR-025.)
- **FR-EDIT-13** (US-B11, issue #195): 3-point arc endpoint precision — the rendered arc must terminate on the user's clicks within 1e-3 cm at any radius/sweep. Implemented by rendering arcs from exact cubic-Bézier segments rather than Qt's `arcMoveTo`/`arcTo` (see FR-DRAW-09, ADR-025). The fillet computes its tangent points and circle from the same analytic geometry and samples that circle into its host (FR-EDIT-10); it no longer creates an `ArcItem`.
- **FR-EDIT-14** (US-B4, issue #187): Mirror tool — reflect the selected shapes across a user-defined axis. Workflow: select shapes → `Shift+M` → click axis start → click axis end (**Shift** constrains the axis to 0/45/90°) → a small modal asks **Copy** (default) or **Move**. *Copy* adds reflected duplicates (fresh ids, so — like paste — copies start unconstrained) and keeps the originals; *Move* replaces the originals with reflections that keep their `item_id`, so existing constraints stay bound. Selecting a bed auto-includes its plants so they reflect with the bed. The reflected result is clamped back onto the canvas (shifted as a group) if the axis would push it off-bounds. One undo step per mirror (`MirrorItemsCommand`). Supported types: polyline, polygon, rectangle, ellipse, circle, arc, bezier — plus rectangle/circle-based SVG furniture & plants, which reflect *positionally* and render un-flipped (LibreCAD behaviour). Text, callouts, journal pins, construction geometry, background image, and groups are skipped with a status note. Geometry is reflected by rebuilding each item (not a Qt mirror transform), so results round-trip through save/load and DXF. Distinct from the Symmetry *constraint* (`CONSTRAINT_SYMMETRY`), which is a persistent relationship rather than a one-shot copy. (`core/mirror_geometry.py`, ADR-026.)

## FR-21: Task Management & Reminders (Phase 13, Package C, US-C2, issue #188)

- **FR-TASK-01**: A dedicated **Tasks** dashboard tab (appended after Seed Inventory, **Ctrl+4** — was Ctrl+5 until #310 renumbered the tab shortcuts to a contiguous 1-5) lists actionable tasks grouped by urgency - Overdue / Today / This Week / Upcoming / No date - plus collapsible **Snoozed** and **Done** sections (`ui/views/tasks_view.py`). A plant task's row names what to do ("Harvest Rosemary"), through the same `ui/views/task_text.py` vocabulary the calendar dashboard uses for the six plant-task types (#856); a succession row is the crop name, with the dashboard adding its bed phrase. The tab's "Today", urgency buckets and Done/Snooze writes use the **plan's local day** (`SimClock.plan_date`), not the wall date (#859). A live frost alert is the one exception: it names a real calendar day and is classified against the wall clock, so a plan standing in 2031 still warns about tomorrow's frost.
- **FR-TASK-02**: Tasks are produced by six pure, Qt-free generators (`services/task_generator.py`, each `(PlanState) -> list[Task]`): planting-calendar windows (indoor/direct sow, transplant, harvest), propagation steps, succession sow/clear, soil amendments (one per `SoilService.calculate_amendments` recommendation per bed), frost protection (from the weather service's `FrostAlert`s), and user-created manual tasks. `generate_all` flat-maps and dedups by `task_id`.
- **FR-TASK-03**: Manual tasks (`models/task.py` `ManualTask`: date, title, notes, optional bed link) are created/edited via `TaskDialog` and persisted under the additive top-level `.ogp` key `manual_tasks`. Add/Edit/Delete are undoable (`Add/Edit/DeleteManualTaskCommand`).
- **FR-TASK-04**: Per-task status (done / dismissed / snoozed) is stored under the additive key `task_states` (`{task_id: {status, done_date?, snooze_until?}}`), keyed by the deterministic generated id or the manual-task id. `effective_status` (`services/task_status.py`) resolves status at render time against "today" — the plan's local day for every GUI surface (#859): a done task stays visible (struck-through) for 7 days then archives; a snoozed task hides until `snooze_until`; dismissed tasks hide but their id is retained so a regenerated identical task does not resurface.
- **FR-TASK-05**: Both new keys are backwards-compatible (no `FILE_VERSION` bump; older files load with empty dicts). Legacy `task_completions` ids are folded into `task_states` as archived done entries on load, and `set_task_status` keeps `task_completions` in sync so the (unchanged) planting-calendar dashboard still hides completed tasks.
- **FR-TASK-06**: Clicking a task's navigate (→) control switches to the Garden Plan tab and selects/centres the linked bed (`navigate_to_bed`), species items (`navigate_to_species`), or specific items (`navigate_to_items`, e.g. frost-affected plants).
- **FR-TASK-07**: The Tasks tab regenerates on relevant project changes (location, task/manual-task/succession changes, any command) through a 1 s coalescing debounce, and reuses the planting calendar's single weather fetch for frost tasks (`PlantingCalendarView.frost_alerts_ready`) — no second forecast request.
- **FR-TASK-08**: On startup (and on opening a project) a non-modal status-bar message reports overdue manual tasks when `Preferences → General → Tasks → Notify about overdue tasks on startup` is enabled (default ON, `settings.notify_overdue_tasks_on_startup`).
- **FR-TASK-09**: On new-season rollover, future-dated (and undated) manual tasks carry forward and future snoozes are preserved; past-due manual tasks and done/dismissed states stay in the previous season file.

> Scope note: US-C2 builds a *new* unified Tasks tab on pure generators; the existing planting-calendar "today" dashboard is intentionally left in place (it reads the same project state, so the two cannot diverge in data). A convergence follow-up to refactor that dashboard onto `services/task_generator.py` is tracked separately.

## FR-22: Sidebar Accordion — Hover-Peek + Click-to-Toggle (issue #226, ADR-030)

- **FR-UI-SIDEBAR-01**: Every sidebar panel starts **collapsed** (header-only bar) on each launch; no panel/pin state is persisted across sessions.
- **FR-UI-SIDEBAR-02**: **Hovering** a collapsed bar peeks it open in place after a short debounce (pushing bars below it down); leaving collapses it again after a longer debounce. Fast pointer sweeps do not flicker the bars (re-entering a bar cancels its pending close).
- **FR-UI-SIDEBAR-03**: **Clicking** a panel title toggles it open/closed. Open and close are **animated** (an organic height expansion, not a hard switch). Panels keep a **fixed order** — opening or closing one never reorders the list.
- **FR-UI-SIDEBAR-04**: Open panels **fill the available space** rather than leaving an empty gap: a single open panel expands to fill the sidebar; when several are open each keeps at least its content height and the surplus is shared weighted by content size; when their combined content exceeds the sidebar height it **scrolls**. (There is no draggable divider.)
- **FR-UI-SIDEBAR-05**: The three selection-driven panels (Plant Details, Companion Planting, Crop Rotation) are **hidden entirely** unless a matching item is selected — they do not linger as empty placeholder bars. Selecting a single plant **shows + auto-opens** Plant Details and Companion Planting; selecting a single bed shows + auto-opens Crop Rotation; selecting anything else (or nothing) hides all three. The user can **close a shown panel with a single click**, and it stays closed for that selection; a different selection re-opens it. These three panels are gated purely by relevance — even one the user manually opened is hidden when it becomes irrelevant. (A non-contextual panel the user opens manually, e.g. Layers, stays open across selection changes — see FR-UI-SIDEBAR-03.)
- **FR-UI-SIDEBAR-06**: Peek and pin are visually distinct (peek = accent border; pin = left accent rail), with an instant hover highlight on collapsed bars. Keyboard equivalents are deferred (v1 is mouse-only).

## FR-23: Harvest Tracking / Yield Log (Phase 13, Package C, US-C1, issue #188)

- **FR-HARVEST-01**: Right-click on any plant (circle item) or bed shows **"Log Harvest…"** in the context menu, opening `HarvestLogDialog` (`ui/dialogs/harvest_log_dialog.py`). Routed through `CanvasView.harvest_log_requested` → `GardenPlannerApp._open_harvest_dialog`, mirroring the pest-log entry point.
- **FR-HARVEST-02**: Each entry stores ISO date, quantity (float), unit (editable — `kg`/`g`/`pcs`/`bunch`/`L` or free text), free-text quality note, notes, optional photo, and the id of its linked journal note (`HarvestRecord` in `models/harvest_log.py`). **The unit is a stable stored key**, never localized in the file or the CSV; the dialog's choices, the History rows, the Harvest tab, the PDF summary and the linked journal note translate it for display (`core/harvest_units.py`), and a custom unit is shown as typed (#863, #899).
- **FR-HARVEST-03**: Records are persisted under the additive top-level key `harvest_logs` in the .ogp file, shape `{target_id: HarvestHistory.to_dict()}` where `target_id` is the plant or bed UUID. No `FILE_VERSION` bump; older files load with an empty dict. Each `HarvestHistory` caches `species_key` + `species_name` (captured at log time) so the garden-wide aggregation resolves totals even after the plant item is deleted.
- **FR-HARVEST-04**: Add/Edit/Delete go through `AddHarvestRecordCommand` / `EditHarvestRecordCommand` / `DeleteHarvestRecordCommand` (undoable, snapshotting the prior history dict).
- **FR-HARVEST-05**: Adding a harvest auto-creates a **pin-less** garden-journal note tagged `harvest` (`JournalNote.tags`) summarising the entry (e.g. "Harvested 2.5 kg of Tomato") — it appears in the Journal panel without dropping a canvas pin. Edit keeps the note's date/text in sync; Delete removes it; undo restores both record and note atomically.
- **FR-HARVEST-06**: The dialog's **History** tab lists past entries for the same target newest-first, grouped by year with per-unit year subtotals, each row with Edit/Delete. Photos are copied into `{project_dir}/harvest_photos/{uuid}_{filename}` and stored as a project-relative POSIX path (attach requires a saved project).
- **FR-HARVEST-07**: A garden-wide **Harvest** dashboard tab (appended after Tasks, **Ctrl+5** — was Ctrl+6 until #310, `ui/views/harvest_view.py`) shows per-species, per-year, per-unit totals in a table; the Unit column is translated for display (#863). Aggregation is a pure, Qt-free function (`services/harvest_aggregation.aggregate_by_species_year`) grouping by `(species, year, unit)` — quantities in different units are never summed. Double-clicking a species row selects that species on the canvas (`navigate_to_species`).
- **FR-HARVEST-08**: The dashboard exports totals to CSV (`ExportService.export_harvest_to_csv`, `utf-8-sig` for Excel) via the standard `app/paths.py` save-dialog chokepoint.
- **FR-HARVEST-09**: An optional **"Harvest summary"** checkbox on the PDF export dialog adds a Harvest Summary page to the multi-page report (`_render_harvest_summary` in `pdf_report_service.py`, plumbed via `PdfReportOptions.include_harvest_summary` + `harvest_logs`).
- **FR-HARVEST-10**: Year-stamped harvest history carries forward on new-season rollover (like soil tests), so year-over-year totals survive season rotation; the cached species identity keeps totals resolvable even when plant objects are not kept.

## FR-24: Vertical & Container Gardening (Phase 13, Package C, US-C3a, issue #188)

- **FR-CONTAINER-01**: A new toolbar category **"Vertical & Container"** offers **Container** (rectangular pot), **Round Container**, **Wall Planter**, and **Trellis**. They are plain shape items (`RectangleItem`/`CircleItem`) tagged with the new `ObjectType`s `CONTAINER`/`CONTAINER_ROUND`/`WALL_PLANTER`/`TRELLIS` — the same pattern as `RAISED_BED`, so they reuse all existing shape/serialization/resize machinery (ADR-031).
- **FR-CONTAINER-02**: Containers and wall planters are **soil-capable plant-parents**: `is_bed_type()` (the soil predicate) now includes them, so they get soil tests, plant-soil mismatch borders, amendment recommendations, and the bed context menu. Plants dropped inside become children via the existing `find_smallest_bed_containing` reparenting path.
- **FR-CONTAINER-03**: A **trellis** is a plant-parent that holds **no soil**: `is_plant_parent_type()` (= soil containers + trellis) gates reparenting/drag-propagation/contained-plants, while the trellis is excluded from every soil feature.
- **FR-CONTAINER-04**: Containers carry material (terracotta/plastic/wood/metal), drainage (yes/no), fill height (cm), and an optional explicit soil-volume override — all stored as additive `metadata` keys (`container_material`, `container_drainage`, `container_height_cm`, `container_soil_volume_l`). **No `FILE_VERSION` bump**; pre-C3 files load unchanged.
- **FR-CONTAINER-05**: The properties panel shows a **Container** section (material, drainage, height, soil volume) with a live **watering hint** derived from material + drainage, plus the effective soil volume. Soil volume auto-computes from footprint × height (litres) unless overridden. Math lives in the Qt-free `core/container_model.py`; the shopping-list "Soil fill" volume uses container height (litres) for containers instead of bed soil-depth.
- **FR-CONTAINER-06**: When the combined footprint of a container's child plants exceeds the container footprint, a **capacity-overrun badge** (red warning triangle) appears on the container — reusing the badge mechanism (`GardenItemMixin.set_capacity_overrun`, computed by `application._update_container_capacity` on the same triggers as spacing overlaps).
- **FR-CONTAINER-07**: All object names, the category, and container UI strings are localized; the watering-hint matrix is registered under the `ContainerModel` i18n context.
- **FR-CONTAINER-08** (US-C3b): Right-clicking a **trellis** shows a context menu with **Log Pest/Disease**, **Log Harvest**, and **Plan Succession** (climbers get pests, are harvested, and can be succession-planted) but **no** Grid toggle or Soil test. Implemented via a `supports_soil=False` flag on `build_bed_context_menu`, with the shape-item menu guard on `is_plant_parent_type`.
- **FR-CONTAINER-09** (US-C3b): The plant **spacing-overlap** warning for children of a **trellis** is measured in 1-D — only along the trellis's long (rotation-aware) axis; the perpendicular/canvas-Y offset is ignored (real vertical height is metadata, not canvas geometry). Two climbers close along the bar overlap regardless of their canvas-Y offset; climbers far apart along the bar do not. Bed children remain 2-D Euclidean.

## FR-25: Parametric Blocks / Smart Symbols (Phase 13, Package C, US-C4, issue #188)

**Retired (#1009).** Smart Symbols are removed: the engine, persistence, Properties-panel parameter editing, DXF block export and the `<app-data>/smart_symbols/` loader are gone. A plan that contains a saved symbol opens as a plain group with its serialized children unchanged and typed members preserved; the next save writes a group without the `smart_symbol` key. No `FILE_VERSION` bump. The record is ADR-032 and its #1009 addendum; the parametric structure tools (#768 glasshouse, #769 pergola) are the product path.

## FR-26: Agent API — Embedded MCP Server (Phase 13, Package D, US-D1.1, epic #237)

> **Scope:** US-D1.1–D1.6 ship the embedded server, read/query/vision/export surfaces, resources/prompts, and client onboarding. D2.0–D2.6 add the token-gated write surface (creation, domain and low-level geometry edits, species/bed links, layers, and global undo/redo); D3 remains follow-on work. See ADR-033, ADR-034, ADR-035, ADR-036, §8.19.

- **FR-AGENT-01**: The app can host an **MCP server over streamable-HTTP** for AI agents (Claude, Cursor, any MCP client), embedded in the running GUI on a background thread and reachable at `http://127.0.0.1:<port>/mcp`.
- **FR-AGENT-02**: The server is **on by default** (read-only) so AI assistants can connect without users hunting through Preferences. A Preferences → **Agent API** group (Enable checkbox + Port spin-box 1024–65535 + read-only connect-URL label) persists in `AppSettings` (`agent_api/enabled` default **on**, `agent_api/port` default **8765**); it **auto-starts on every launch** and users can disable it there.
- **FR-AGENT-03**: The server binds **127.0.0.1 only** (never the LAN). Read tools use the D1 loopback-trust model; every scene-mutating D2 tool, including global `undo`/`redo`, is additionally gated by the writes-enabled setting and the bearer token defined in FR-AGENT-13/ADR-036. A port already in use is reported in the status bar without crashing.
- **FR-AGENT-04**: Tool **`get_plan_summary`** returns a curated, stable summary of the open plan: bed/plant/other-shape counts, canvas size (cm), layer names, file name, and unsaved-changes flag. Reading the plan never mutates it.
- **FR-AGENT-05**: Agent reads and D2+ edits are marshaled onto the Qt main thread; the server stops cleanly when the toggle is turned off and on app close. Tool/resource/prompt descriptions are an English API contract (exempt from i18n); only the Settings UI strings are translated.

**US-D1.2 — read/query tools** (additive; no `FILE_VERSION` change):

- **FR-AGENT-06**: **`list_objects(type?, layer?, parent?, raw?)`** enumerates top-level objects; **`get_object(item_id, raw?)`** returns one object's full detail. Objects are addressed by stable UUID; `type` accepts an `ObjectType` name, a category (`bed`/`plant`/`shape`), or a geometry kind. Both return the curated schema (`ObjectRef`/`ObjectDetail`), or the raw serialiser dict(s) when `raw=true`.
- **FR-AGENT-07**: Spatial tools locate and measure objects in scene centimetres: **`objects_in_region(x, y, width, height)`** (bounding-box intersection), **`objects_in(parent_id)`** / **`plants_in_bed(bed_id)`** (container contents), **`nearest_objects(x, y, k?, type?)`**, and **`measure_distance(id_a, id_b)`** (centre-to-centre). Coordinates are the native scene frame (CAD Y-up per ADR-002: origin bottom-left, +x east/right, +y north/up — a larger y is further north); non-rectangular shapes use their bounding box.
- **FR-AGENT-08**: **`get_diagnostics(kind?)`** reports the plan's current warnings — companion conflicts, spacing overlaps, soil/pH mismatches, container capacity overruns, and crop-rotation conflicts — by reading the **already-computed** flags the canvas shows as badges (no recomputation). Positive indicators are not reported.

**US-D1.3 — vision tool** (additive; no `FILE_VERSION` change):

- **FR-AGENT-09**: **`render_canvas_image(x?, y?, width?, height?, layers?, image_width_px?)`** returns a PNG screenshot of the live canvas (a region in scene cm, or the full canvas by default) plus a structured `RenderMeta` block (rendered region, output pixel size, `px_per_cm`, layers actually shown). `layers` is an optional layer-name allowlist (unknown names match nothing, not an error) that **overrides** what's currently shown — a layer the user has toggled off in the live Layers panel is rendered anyway if requested, and every layer's visibility is restored to its prior state afterward. Output width is clamped to 128–2048px (default 1024), with the derived height independently clamped to the same bounds. Selection handles and construction geometry are never shown. The image's pixel Y-axis is inverted relative to the native scene frame (FR-AGENT-07) — `RenderMeta.px_per_cm`'s description documents the exact correction formula. Reading/rendering the plan never mutates it or the user's live selection.

**US-D1.4 — export/save tools** (additive; no `FILE_VERSION` change):

- **FR-AGENT-10**: **`save_plan(file_path?)`**, **`export_pdf(file_path?, paper_size?, orientation?)`**, **`export_dxf(file_path?)`**, and **`export_csv(kind, file_path?)`** write a file to disk via the same services the GUI's File > Export/Save menu uses — the PDF report, a DXF drawing, or a CSV (`kind` = `'shopping_list'` or `'harvest'`), and the project's own `.ogp`. None of these mutate the in-memory plan except `save_plan`, which persists what's already on screen (mirroring the GUI's save path exactly, including its stale-shopping-list-price cleanup) — no token auth is required (reserved for D2's scene-mutating write tools). Omitting `file_path` writes to a sensible default next to the currently open project (or the app's Documents folder); `save_plan` with no project open and no `file_path` raises rather than inventing a filename, mirroring the GUI's own Save-As requirement for a brand-new project. Given an explicit `file_path`, the destination's parent directory must already exist, and — unlike a `QFileDialog` save prompt — an unrelated existing file at that path is overwritten without confirmation. All four return a shared `ExportResult` (written path, format, row count for CSV, and — for `save_plan` — the project's prior file path if the call redirected it).

**US-D1.5 — resources + read-analysis prompts** (additive; no `FILE_VERSION` change):

- **FR-AGENT-11**: Five read-only MCP **resources**: **`garden://plan`** (curated `PlanSummary` — same data as `get_plan_summary`), **`garden://plan/raw`** (the uncurated snapshot dict), **`garden://canvas.png`** (a PNG of the full live canvas, no region/layer args — same pipeline as `render_canvas_image`), **`garden://diagnostics`** (same data as `get_diagnostics`), and **`garden://species`** (the bundled species database — 118 records, static data with no `AgentProviders` field or main-thread hop, since `services/bundled_species_db.py` has no Qt dependency). Two read-analysis **prompts**: **`audit-plan`** (plan summary + current diagnostics, asks for prioritized improvement suggestions) and **`describe-garden`** (plan summary + object list, asks for a narrative description) — both compose live data via a new Qt-free `agent_api/prompts.py`, no write/guided-edit prompts (deferred to D3). Verified directly against the installed `mcp==1.28.1` source: resource functions returning `bytes` with an explicit `mime_type` produce a base64-encoded `BlobResourceContents` automatically (no `Image`/`structured_output=False` workaround, which is tool-only), and non-`str`/`bytes` returns (a pydantic model, a `dict`, a `list`) auto-serialize to JSON text via `pydantic_core.to_json`.

**US-D1.6 — AI client onboarding** (additive; no `FILE_VERSION` change):

- **FR-AGENT-12**: A discoverable **"Connect AI Assistant…"** entry point (Help menu, and a matching button in Preferences → Agent API) opens a dialog showing the connect URL (Copy button) and the transport (Streamable HTTP). The dialog **detects** installed AI clients by their known config locations — **Cursor** (`~/.cursor`), **Claude Code** (`claude` CLI on `PATH` or `~/.claude.json`), **Claude Desktop** (the platform app-data folder) — and offers **one-click registration** where each client's own documented mechanism supports a safe automatic path: a direct JSON merge into `~/.cursor/mcp.json` for Cursor, and for Claude Code the `claude mcp add --transport http --scope user` CLI when it's on `PATH` — **and, when it isn't, a direct atomic merge into `~/.claude.json`'s top-level `mcpServers`** (the same user-scope `type: "http"` entry the CLI writes, read by both the CLI and the VS Code extension), so a machine without the CLI still gets a working one-click. **Claude Desktop is detection-only and cannot reach a localhost server at all** — its connectors are reached from Anthropic's cloud and reject `localhost`/`http://` URLs — so its row shows an honest "use Claude Code or Cursor instead" note, with no button and no snippet. Every client with an automatic path also gets a copy-paste JSON snippet with a short "where to put this" note. Automatic writes preserve every other key/server in the target file, back up its current contents before touching it (a second run's backup reflects the most recent pre-write state, not the pristine original), and write atomically (temp file + rename) — never clobbering existing configuration. The connect URL always comes from asking whether the server is actually running, never reconstructed from settings — a saved port can still be dead (e.g. a port conflict at launch). The merge into `~/.claude.json` (which also holds OAuth tokens and project trust) fails **closed** — an unreadable file is left byte-for-byte untouched rather than replaced. The dialog's client rows sit in a scroll area, so revealing a manual snippet scrolls it into view instead of clipping it behind the Close button. No token auth is needed (registering a client isn't a scene-mutating action). See ADR-035 (and its issue-#253 addendum).
- **FR-AGENT-13** (US-D2.0, the first agent **write** tools): with **"Allow AI assistants to edit the plan"** enabled in Preferences → Agent API (**off by default**), the server exposes two scene-mutating tools — **`move_object(item_id, dx, dy)`** (move by a relative offset in scene cm; the canvas is Y-up per ADR-002, so a positive dy moves the object north and a negative dy south — the same frame the read tools report; a bed/container/trellis carries its contained plants along, and a moved plant has its bed membership re-evaluated afterward, mirroring the GUI's own drag-release behaviour) and **`delete_object(item_id)`** (detaches contained plants, removes any constraint referencing the object, and deletes a `HOUSE`'s linked roof ridge — all matching the GUI's own delete orchestration, not just its `DeleteItemsCommand`) — each requiring a bearer token and each applied via the same `command_manager.execute` path the GUI uses (Ctrl+Z reverses it, and it marks the plan dirty). `delete_object` is one undo step; `move_object` is one step — including when the move reparents a plant across a bed boundary, since #443 reconciles membership inside the move command itself — never more. Both tools **refuse** (raise a clear error) rather than silently mishandle cases outside their supported contract: an object participating in a geometric constraint (per the final D2.6 contract, agent geometry writes permanently refuse rather than silently skipping `CanvasView`'s multi-item live solver; `get_geometry` exposes the blocking constraint), a journal pin (its delete needs a `ProjectData` note-record prune a bare `DeleteItemsCommand` doesn't do), an object on a **locked layer** (the GUI makes locked-layer items entirely non-interactive; the agent must honour that protection too), and an individual **group member** (the GUI only ever moves/deletes the whole group — address the group by its own id). **Write tools are gated two ways**: they are registered only when editing is enabled **and** a token is configured (otherwise they don't appear in the tool list at all), and every call must present the token — **either in the server URL as a `?token=` query parameter (the reliable route: some clients, notably Claude Code on streamable-HTTP, store a configured header but don't send it on tool-call requests) or as an `Authorization: Bearer <token>` header** — an unauthenticated or wrong-token call fails and leaves the scene untouched. Reads remain open (loopback trust, unchanged), so this doesn't affect clients that only read. The token is **auto-generated** (shown with Copy/Regenerate in Preferences, and injected into each client's config by the "Connect AI Assistant" dialog as a `?token=` on the connect URL); regenerating it revokes prior clients. Delivering the secret in the URL means it can appear in local request logs — an accepted, loopback-only exposure (the same secret already lives in the client's config). No `FILE_VERSION` change. See ADR-036. Later D2 stories add create/resize/rotate/species/reparent/layer tools behind the same gate; D3 adds domain-intelligence + guided-edit prompts.
- **FR-AGENT-14** (US-D2.1, agent **object creation**): behind the same two gates as FR-AGENT-13 (editing enabled **and** a valid token), the server exposes **`create_object(object_type, x, y, width?, height?, radius?, name?, species?)`**, which adds one new object to the plan. Scope for this slice is **plants + soil containers**: the round types **TREE**, **SHRUB**, **PERENNIAL** (radius optional — omitting it uses the app's own gallery-drop defaults of 100/50/30 cm) and **CONTAINER_ROUND** (radius required — a pot has no house default), plus the rectangular **GARDEN_BED**, **RAISED_BED**, **CONTAINER** and **WALL_PLANTER** (both `width` and `height` required). `x`/`y` are the object's **centre**, in the same Y-up scene frame the read tools report (a larger y is further north), so an agent can place an object relative to one it just read without converting anything; the centre→anchor conversion for rectangles is `anchor = centre − extent/2`, which holds in either y-direction reading and so cannot introduce a Y-flip error. The item itself is built by **`ProjectManager._deserialize_item_core`** — the `.ogp` loader's own factory — so an agent-created object is constructed by exactly the code path a loaded one is, adding no second item-construction path to drift. The tool mirrors the GUI's gallery-drop orchestration rather than just `CreateItemCommand` (with one deliberate omission: the drop handler also sets `plant_category` from the gallery's drag payload, which `create_object` does not expose — the SVG resolver's species tier covers the useful case, and the category tier is simply unreachable for agent-created plants): a `species` matching the bundled database is **auto-populated** into the item's species metadata (so the plant-detail panel and FR-SOIL mismatch warnings light up without a manual search), **every** new plant is stamped with today's **planting date** — deliberately whether or not a species was given, since a placeholder that gains a species later must not be left permanently undated for the growth/shadow/heatmap/3D views (FR-SUN-08) — and the object lands on the **currently active layer** (or on no layer at all when the scene has none active — matching the GUI drop path). Two asymmetries are stated rather than hidden: a **locked** active layer is refused, but a **hidden** one is silently un-hidden by `QGraphicsScene.addItem` (as it is for the GUI's own draw tools) and **undo does not re-hide it**, so that one visibility change sits outside the undo step. A plant created inside a bed is linked to that bed **within the single create step** (`CreateItemCommand.execute` already calls `_auto_parent_plant`, and its `undo` calls `_detach_from_parent`), so this is **always exactly one undo step** (as is `move_object`, whose own reparent is reconciled inside the move command since #443); the resulting parent is reported as `new_parent_bed_id` while `bed_membership_changed` stays false, because no separate reparent operation happened. The tool **refuses** (raises a clear error naming every supported type) rather than guessing: an object type outside the slice, a dimension that doesn't fit the type's shape (`width` on a round type, `radius` on a rectangular one), a missing required dimension, a zero/negative extent, a non-finite (NaN/infinity) coordinate or extent, a **species on a non-plant type** (the only silent-ignore an otherwise loud tool would have had), an **implausibly large extent** (capped at twice the plan's larger canvas dimension, and additionally at 5000 cm for a plant, whose footprint drives a quadratic main-thread `QImage` allocation sized in scene centimetres — the shape of a metres-for-centimetres unit slip), a **position further than one canvas beyond an edge** (unreachable by any GUI gesture), and a **locked active layer** — the GUI cannot draw onto a locked layer either. Every refusal leaves the scene and the undo stack untouched. Parameter validation lives in the Qt-free `agent_api/creates.py`, whose object-type name sets carry drift guards against the real `ObjectType` definitions. No `FILE_VERSION` change. See ADR-036 (US-D2.1 addendum).
- **FR-AGENT-15** (US-D2.2, agent **resize + rotate**): behind the same two gates as FR-AGENT-13 (editing enabled **and** a valid token), the server exposes **`resize_object(item_id, width?, height?, radius?)`** and **`rotate_object(item_id, angle, relative?)`**, completing core single-object manipulation (create / move / delete / resize / rotate). Dimensions are **absolute targets in centimetres**, the same vocabulary `create_object` uses — `radius` for round objects, `width` and/or `height` for rectangular ones, either axis alone leaving the other unchanged. **The object's scene centre is preserved for every type**, so the coordinates an agent read before the resize remain valid afterwards; the resulting centre is echoed back from the same source the read tools use. `rotate_object` takes **degrees, positive = counter-clockwise** — an object whose long axis points east points north after `+90`; this convention was determined by measuring a real item rather than assumed, and is pinned in two test suites against a corner position before and after (never against the stored angle), because issue #267 is what a docstring stating a frame the code doesn't honour costs. Rotation is **absolute by default** (calling it twice with 90 leaves the object at 90) with `relative=True` to accumulate; the result is normalised into `[0, 360)` and reported as `rotation_deg`. A **group** is one addressable object: `rotate_object` turns it about the pivot fixed at its first turn rather than a recomputed centre, carries a grouped bed's linked top-level plants about that same pivot in the same undo step, and refuses when any member or carried linked plant is constrained or on a locked layer, when a linked plant is owned by another group, or when a grouped bed's linked plant would be separated. A requested orientation equal to the current one is a **no-op**: no pivot
is fixed, no link is reconciled and no undo step is added. Both tools apply exactly **one undoable step** — a bed resize or rotate re-decides only that bed's plants, inside the same step (#443) — and both route through **`ui/canvas/geometry_apply.py`**, the canonical geometry-apply path this story extracted so that every rect-backed caller shares one function instead of one closure apiece (`apply_rotation` now has exactly one definition in the codebase; the authoritative list of callers and the two deliberate exceptions is that module's own docstring, stated there only). That extraction also **fixed three live GUI bugs it exposed, none of them introduced by this story** — all exactly 0 at rotation 0, which is why none had ever been reported: the properties panel's numeric resize displaced a rotated object by **73.2 cm** (30° / 50→100 cm); the vertex-edit corner drag left the stored centre **331 cm** from the visible one; and the EQUAL-constraint partner resize moved a size-linked rotated partner by **70.7 cm** at 90°. The tools **refuse** (raise a clear error, leaving the scene and undo stack untouched) rather than guessing: a **vertex-backed** object (polygon/polyline — refused by name, with vertex editing deferred to a later slice), a dimension that doesn't fit the object's shape, no dimension at all, a zero/negative/non-finite extent, an extent below the 1 cm floor the GUI itself enforces or above D2.1's canvas-relative cap (plus the plant-diameter cap), a non-finite or implausibly large angle, an object participating in a **geometric constraint** (the live constraint solver has no one-shot equivalent, so editing would silently violate the constraint), and — through the write path's shared resolver — a journal pin, a group member, or an object on a **locked layer**. Validation lives in the Qt-free `agent_api/edits.py`. No `FILE_VERSION` change. See ADR-036 (US-D2.2 addendum).
- **FR-AGENT-16** (US-D2.3, agent **species assignment + explicit bed reparenting**): behind the same two gates, the server exposes **`set_species(item_id, species?, apply_database_size?)`** and **`set_parent_bed(item_id, bed_id?)`**, closing two gaps that only existed for objects that *already* exist. `set_species` gives a plant the user drew by hand a species — resolved against the **bundled database** by scientific name, common name or alias through the same resolver `create_object` uses — which is what makes the plant-detail panel, the planting calendar and the FR-SOIL mismatch warnings apply to it; `species=null` clears it. Assignment goes through **`ui/plant_species_assignment.apply_species_to_item`**, the helper issue #213 extracted so the plant-database panel and the species search cannot diverge, making the agent a third caller rather than a third implementation. As in the app, the drawn footprint adopts the species' real mature size (diameter = `max_spread_cm`); **`apply_database_size` (default `true`) is the agent's answer to the two-button dialog the GUI shows when a manual `spacing_radius_cm` override disagrees with the database** — `true` takes the database values and clears the override, `false` keeps the user's — and is **not** a general "don't resize" switch, since without a conflicting override the footprint adopts the database size either way. The deliberate asymmetry with `create_object` (which sizes a new plant from the gallery defaults, because `radius` is an explicit creation parameter that a species must not silently overrule; the GUI's own gallery drop sizes a *named* species from `max_spread_cm` (FR-PLANT-15), while `create_object` keeps its explicit `radius`) is documented rather than reconciled: an agent wanting a database-sized new plant calls `create_object` then `set_species`. `set_parent_bed` links a plant to a bed or detaches it (`bed_id=null`) as a **link change only — the plant does not move**, reaching the one state `move_object` cannot: a plant already sitting inside a bed drawn around it and therefore never linked. It **deliberately does not require geometric containment** (the app's own Link action does not either, and requiring it would defeat the tool's purpose); the result's `link_is_geometric` reports whether the link and the geometry agree. Since #443 it is the SAME standing point the sun study and the Living Garden 3D scene use — the plant's stable geometric centre, which no warning badge or highlight can move — so it cannot disagree with the lift's containment half; `true` still does not by itself mean the plant is lifted (a trellis, an in-ground bed or a hidden parent holds it on the ground). The field's description in the tool schema says so, in the words an agent reads. A plant's parent may be any soil container **or a `TRELLIS`** — which holds plants but has no soil, per §8.14/ADR-017 — and anything else is refused by name with the valid options listed. z is derived from the normalized stacking order (issue #338), so no z snapshot is taken or restored; soil-mismatch diagnostics are refreshed explicitly because parent-link mutations don't fire `QGraphicsScene.changed`. Because assigning a species resizes the footprint, `set_species` is a geometry mutation and **refuses a constrained object** exactly as `resize_object` does — otherwise an agent blocked by one tool could obtain the same resize through the other; clearing a species resizes nothing and is not gated. Both tools apply exactly **one undoable step**; both **refuse** (leaving scene and undo stack untouched) on a non-plant object, an unknown species name, a target that cannot hold plants, a **no-op** (linking a plant to the bed it is already in, or clearing a species that was never set), a journal pin, a group member, or a **locked layer**. `WriteResult` gains `species_key` and `link_is_geometric`. No `FILE_VERSION` change. See ADR-036 (US-D2.3 addendum).

- **FR-AGENT-17** (US-D2.4, issue #328, agent **layer tools**): behind the same two gates, the server exposes unauthenticated `list_layers()` and the write tools `set_object_layer(item_id, layer_id)`, `create_layer(name)`, `rename_layer(layer_id, name)`, `delete_layer(layer_id)`, `set_active_layer(layer_id)`, and `set_layer_property(layer_id, visible?, opacity?, locked?)`. Layer ids are stable UUID strings; names remain available for display and backwards compatibility but are not write addresses. The curated schema reports each layer's name, visibility, lock state, opacity, z-order, active flag, and top-level object count; objects additionally report `layer_id`, and render allowlists accept either layer ids or names. Every document mutation uses the existing layer command path and is exactly one undo step. `set_active_layer` changes session state only and deliberately has no undo entry. **Layer locking is agent-writable in both directions (policy reversed by issue #365):** `set_layer_property(layer_id, locked=...)` locks and unlocks through the same `SetLayerPropertyCommand` the Layers panel's own lock toggle runs, as exactly one undo step. What is unchanged is the *object-level* protection, which tests the layer's **current** lock state: agents still may not delete a locked layer, move objects onto it, or edit its objects — so an agent that needs to edit a locked layer unlocks it first and edits second, two ordinary undoable calls the user can see and reverse. Passing two properties in one call still refuses before any command is built, so a mixed call can never half-apply. Deleting an unlocked layer follows the existing command policy and moves its objects to the replacement layer in the same undo step, so undo restores both the layer and assignments. Refusals leave the scene and undo stack untouched. No `FILE_VERSION` change. See ADR-034/036 addenda and §8.19.

- **FR-AGENT-18** (US-D2.5, issue #329, agent **shape and structure creation**): `create_object` keeps the D2.1 double gate, active-layer assignment, GUI defaults, plant parenting, planting-date stamp, and one-undo contract, and adds canonical circle, rectangle, ellipse, polygon, polyline, and callout families from the `ObjectType` roster. Rect-like families take centre plus centimetre extents; polygons accept either explicit `points` or a rectangular centre/width/height convenience form; polylines take at least two points; callouts take a leader-tip `x`/`y` and text with optional **signed, finite** box offsets. Each callout offset, including a resolved default, is bounded at the API boundary to `abs(offset) <= 2 * max(canvas_width_cm, canvas_height_cm)`; valid negative and default offsets remain accepted on normal-sized plans, while explicit null/non-finite/oversized values are refused before Qt construction and leave the scene and undo stack untouched. All coordinates and vertices use the native scene CAD Y-up frame, with no Y flip. Objects are constructed by `ProjectManager._deserialize_item_core`; a `HOUSE` additionally creates its linked `ROOF_RIDGE` through the shared Qt geometry-only helper and one `CreateItemsCommand`. `list_creatable_types` returns the machine-readable family contract and deliberate refusals. The approved D2.5 contract recorded in the issue-237 implementation session deliberately refuses direct `ROOF_RIDGE`, `GARDEN_JOURNAL_PIN`, `GENERIC_TEXT` (no round-trip support), and legacy `HEDGE_SECTION` creation, with reasons. The creatable-plus-excluded union is drift-guarded against `ObjectType`; no `FILE_VERSION` change. See ADR-036, FR-AGENT-18, and §8.19.

- **FR-AGENT-19** (issue #353, **global history and load lifecycle**): authenticated MCP `undo()` and `redo()` operate on the same global GUI/agent LIFO `CommandManager` stack, reverse or reapply exactly one command per call, return the command description plus post-call `can_undo`/`can_redo`, and explicitly refuse an empty stack rather than reporting a no-op as success. Project loading removes every serialized document item (including callouts and Arc/Bezier items) before rebuilding, while preserving the dedicated compare/dimension overlay cleanup; `list_layers.object_count` therefore agrees with the top-level objects returned by `list_objects` after a same-scene save/load. Agent delete refuses duplicate live IDs and returns success only after the target (and linked roof ridge) is detached from the scene.

- **FR-AGENT-20** (issue #355, **bounded callout input**): `create_object` validates callout `box_dx`/`box_dy` at the MCP boundary before `_deserialize_item_core` or any `CreateItemCommand`; values must be finite and signed within the canvas-relative contract `abs(offset) <= 2 * max(canvas_width_cm, canvas_height_cm)`. The same check applies to the resolved default offsets, so a tiny plan cannot silently receive a geometry outside its declared bound. Explicit JSON null is rejected as well as Infinity/NaN and oversized finite values, so a JSON stack that normalizes non-finite numbers cannot turn hostile input into a default offset. Valid negative/default offsets, save/load, rendering, deletion, and the scene/undo stack remain unchanged on the normal path.

- **FR-AGENT-21** (US-D2.6, issue #330, **low-level geometry escape hatches**): the server exposes unauthenticated **`get_geometry(item_id)`** plus token-gated **`set_object_position(item_id, x, y)`**, **`set_vertex(item_id, index, x, y)`**, **`add_vertex(item_id, index, x, y)`**, and **`delete_vertex(item_id, index)`**. `get_geometry` is a curated live-Qt read, not the raw serializer: it reports the same centre semantics as `get_object`, local native extents/radius and rotation, current scene-frame polygon/polyline vertices, Arc/Bezier/construction-line/leader data where applicable, vertex capability/minimum count, and every referencing constraint in deterministic order. The read/write frames agree: converting a live scene vertex back to local coordinates reuses the exact current `QPointF` when the request is unchanged, so inverse-transform noise cannot masquerade as a mutation. An unchanged `set_vertex` request is refused as a no-op — no command, no history entry, no dirty state — consistent with the other no-op refusals. Moving a vertex and setting it back leaves the serialized object byte-identical. Absolute positioning produces the same result as the equivalent `move_object` delta and shares its logical-bed-child propagation and plant-reparenting behavior. Vertex writes support polygon and polyline items only, preserve minima of 3 and 2 vertices respectively, and each actual set/add/delete is exactly one undoable command; a HOUSE roof ridge remains attached through the existing polygon reprojection hook. All scene points must be finite and within the same canvas-relative reachability bound as `create_object`. Every geometry-changing tool permanently refuses a constrained object and names the blocking constraint; `get_geometry` remains readable so an agent can explain the refusal. Group members and journal pins remain non-addressable, locked-layer objects remain readable but unmodifiable, and duplicate live UUIDs fail closed. Arrays, booleans, trim/extend/fillet/chamfer, align, mirror, group/ungroup, and solver-backed constrained writes remain explicitly deferred. No `FILE_VERSION` change. See ADR-036 D2.6 addendum and §8.19.

- **FR-AGENT-22** (issue #365, **document lifecycle**): the server adds two token-gated tools, **`new_plan(width_cm?, height_cm?, force?)`** and **`open_plan(file_path, force?)`**, so an agent is not limited to whatever plan the user happens to have open. Both are gated exactly like `delete_object` — not merely because they mutate, but because they can **discard unsaved work** — and both are listed in the `WRITE_TOOL_NAMES` drift guard so a refactor that moves one outside the gate fails a test. Both reuse the GUI's own paths: `_on_new_project` was extracted into `_new_project_document`, and `_open_project_file` was split into a raising `_load_project_file` plus its modal-reporting GUI wrapper, so an agent never has a `QMessageBox` appear on its behalf. Each **refuses when the open plan has unsaved changes unless `force=true`** — the GUI asks the user at that point and an agent cannot, so the choice is binary — and a refusal leaves the document untouched. `new_plan` keeps the current canvas dimension for any argument omitted, and **refuses** a non-finite or out-of-range (50–100000 cm) dimension rather than clamping, because a clamped canvas is a silently different plan than the one requested. `open_plan` requires an existing `.ogp` **file** and resolves a relative path to absolute; it is deliberately **not** sandboxed, matching the documented position that a loopback-only server grants no filesystem access a local MCP client does not already have. Neither tool is an undo step — a new or loaded document resets the undo stack, so the new plan starts clean and not dirty. Qt-free validation lives in `agent_api/exports.py`. No `FILE_VERSION` change. See the ADR-034 addendum and §8.19.

- **FR-AGENT-12a** (issue #366, **generalized client onboarding**): the onboarding surface is **registry-driven** — each client is one frozen `ClientTarget` record, and the three things that genuinely differ between clients are independent fields (`container_key`: `mcpServers` / `mcp_servers` / the NESTED `mcp.servers`; `syntax`: `json` / `jsonc` / `toml`; `entry` / `cli_argv`) rather than branches, so the dialog gained a row for a new client with no vendor-specific code beyond one completeness-tested note. Backup-before-write, atomic replace, fail-closed on a `foreign` file, and foreign-key preservation exist **once** in a shared merge keyed on `syntax`. Three clients are added (**OpenCode**, **Codex**, **Gemini CLI**); Claude Desktop stays detection-only. The **JSONC** reader tolerates comments and trailing commas by character scan (so a `//` inside a string survives) while the strict `json` reader still raises, so leniency cannot leak into the fail-closed path. **TOML is appended surgically** — `tomllib` reads and validates, and only the one table's line span is rewritten — because a full re-serialise would discard the user's own comments in a file OGP does not own; **no new dependency**. A **CLI wins over a direct merge** when the client ships one, and the merge is a supported route rather than a degraded one. **The read-only connect URL is the default hand-out**: the primary copy action carries no `?token=`, and the write URL sits behind a separate action that states the credential is in it — the generic fallback text is read-only for the same reason. Each client additionally reports **detected / registered / stale** from a per-target read, so a rotated token or a changed port surfaces as "add again to update" instead of a registration that looks fine and silently cannot connect. See ADR-035's issue-#366 addendum and FR-AGENT-12.

## FR-27: Sun/Shade Foundation — Solar Engine + Object Heights (Phase 14, US-E1+E2, epic #255)
**US-E1 — solar position engine** (no UI; no `FILE_VERSION` change):

- **FR-SUN-01**: The application computes the sun's position (geometric + refraction-corrected elevation, compass azimuth clockwise from true north, declination, equation of time, hour angle) for any site latitude/longitude (+east) and any timezone-aware UTC instant, to within ±0.5° (NOAA/Meeus formulation, actual accuracy ±0.1° class for 1900–2100). Naive datetimes are rejected with a clear error. Exclusions (stated, Phase 14): downstream shadow features use the *geometric* elevation (refraction ≤0.02° above 30° elevation is irrelevant at garden scale); site `elevation_m` does not shift on-site shadows; terrain slopes are out of scope.

**US-E2 — object height property** (additive `metadata["object_height_cm"]`; no `FILE_VERSION` change — old app versions preserve the key untouched):

- **FR-SUN-02**: Every height-bearing object resolves an **effective above-ground height** with the precedence: explicit user-set height → container fill height (`container_height_cm`, never aliased — it keeps meaning soil fill) → assigned species' `max_height_cm` → a per-type default (fence 120 cm, wall 200, hedge 150, house 450, garage/tool shed 250, greenhouse 220, trellis 180, raised bed 40, tables 75, chairs/benches 85, lounger 80, BBQ 90, compost bin 100; every object kind has one since L4's owner passes — the full table is `DEFAULT_HEIGHTS_CM`, see FR-3D-BUILT-01) → none (object casts no shadow until it is given a height: the ground surfaces, generic shapes, annotations and a plant without species data). The properties panel shows an **"Object height:"** field for EVERY item with a footprint (the defaults-table types, containers, plants, generic shapes, and the ground-surface types - lawn, path, terrace, driveway, pond, in-ground bed - because the field is the only way to set one and may not be gated on one already existing, #628, and including species-less placeholders): it displays the resolved effective height with a tooltip naming its source ("Custom height" / "From container fill height" / "From assigned species" / "Default for this object type"); typing a value stores an explicit override, setting **0 ("Auto")** clears it back to automatic. Each edit is **one undoable step** and marks the plan dirty. A height also makes the item a 3D solid, which shows the item's own fill on its faces — its fill pattern tinted with its fill colour, or that colour alone for SOLID (FR-3D-BUILT-09).

**US-E3 — 2D analytic shadow overlay + sun date/time control** (runtime-only; nothing serialized; no `FILE_VERSION` change):

- **FR-SUN-03**: With the permanent solar simulation (separate from decorative drop shadows), the canvas shows a semi-transparent overlay of the unioned ground shadows of every visible object with an effective height (FR-SUN-02), computed analytically (`L = h / tan α`, footprint swept opposite the sun's azimuth) for the simulated instant and the project's garden location. Shadows recompute automatically (debounced) when items move/resize/rotate, heights change, the sim time changes, or the location changes — never during painting. The overlay renders above the background image and the **ground surfaces** — a lawn, path, terrace, driveway, pond or in-ground bed without a height of its own, which the shadow lies ON — and below everything else (FR-STACK-09) (manual pass of PR #584: a lawn used to hide it); it appears in PNG/PDF exports while enabled, and is never written to the `.ogp`; it is clipped to the canvas bounds (cut off at the garden edge, never spilling onto the grey area outside) and drawn with a soft edge: a smooth falloff from the shade's own tone to nothing 7 cm outside it, with no band at any zoom or in a 300-dpi picture, and **nowhere darker than the shade itself** — not beside a straight edge and not in an inside corner, in the cusp between two shades, in a sunlit hole or in a narrow sunlit gap, where sunlit ground is painted at most in the shade's own tone (where shades of different strength meet, at most in the darkest one's within 7 cm); the soft edges on the two sides of a sunlit gap meet in it, so a gap of up to 4 cm between two shades is painted in the shade's tone, a wider one lightens towards its middle (0.82 of the tone at 6 cm, 0.42 at 10 cm) and from 14 cm on its middle is clear. An enclosed sunlit hole 8 cm across can also be painted at full shade tone. The computed shadows, 3D drape and hours-of-sun map use the underlying geometry (#880) (#793; until then four stacked strokes, which showed as stripes from 200 % zoom on, and after them a first falloff that was up to 41 of 97 levels darker than the shade in such places). While the hours-of-sun map is shown (FR-SUN-05) the overlay is **not painted**, on the canvas and in exports: the shadows are still computed, and the 3D view's shadow drape follows the time of day as before (#794). Empty states: no garden location → overlay off with a hint naming File → Set Garden Location; sun below 0.5° geometric elevation → the whole canvas is shaded (night) with a "night" hint. Exclusions (stated, Phase 14): flat ground (site elevation and terrain slopes ignored), geometric (unrefracted) sun elevation, opaque objects only (no canopy translucency). A plant that stands on raised soil casts from that soil, not from the ground: **FR-SUN-11**.
- **FR-SUN-04**: The permanent combined Plan & Sun toolbar provides one calendar, monthly scrubber, a Today button that says Past or Future in its own place while the plan date is elsewhere (one width for all three texts, so nothing after it moves; a click sets the current date and time in the plan's zone, even when the plan already shows today's date), editable time, a time-of-day slider (1-minute steps, the plan's zone when it names one, else the computer's), and an **Animate** toggle that advances the time slider automatically (10 sim-minutes per 200 ms tick, wrapping at midnight). Solar simulation is always active and defaults to the current date and time on each app start — the sim instant is not persisted across sessions, so a fresh run always reflects today. **One simulation clock** (Phase 17 L1.0, ADR-053) holds the chosen moment for the whole app. The shadow overlay (FR-SUN-03), the hours-of-sun heatmap (FR-SUN-05) and the 3D view (FR-SUN-06) all read the same **plan date** — the local calendar day the toolbar shows, which also drives growth (FR-SUN-08) — and the same instant for the sun position. A time-of-day change (dragging the slider, animating, or wrapping past midnight, which stays on the same date) never counts as a date change: it moves the sun, keeps a computed heatmap, and does not rebuild the 3D geometry. The date picker accepts 1971-01-01 to 2999-12-31, the clock's supported range on every platform (bounded by the system timezone conversions that first set it). When the plan's location names an IANA time zone (#945, ADR-053 addendum), the toolbar's wall time, the sun, a camera tour's time range and the Past/Today/Future state read that zone instead of the computer's; a plan without one keeps the computer's zone, and changing the zone keeps the wall reading (the date and time of day) while the instant moves. Around a DST changeover the slider's wall clock always means the first occurrence: in the skipped spring hour it shows the sun of the hour after it, and the repeated autumn hour shows its first occurrence (a session started during the second one steps the sun back about an hour on the next slider move); the date never changes.

**US-E4 — hours-of-sun heatmap** (runtime-only overlay; no `FILE_VERSION` change):

- **FR-SUN-05**: An **"Hours of Sun"** button on the simulation toolbar enables automatic background updates of a full-day direct-sun heatmap for the shown date: the daylight period is sampled every 15 minutes (UTC civil day), each sample's shadow union (FR-SUN-03 machinery) is rasterized over a 10 cm grid covering the canvas, and per-cell sun minutes are rendered as a **smooth continuous cool→warm surface** (darker = fewer sun hours, fading to nearly transparent in full sun) overlaid with **topographic contour lines every hour, labeled on even hours (2 h / 4 h / 6 h…)**. The map carries a **key** (#794; until then the labels were its only key): a colour bar of the map's own tints from no sun to sun all day, with a mark at every hour the map contours, the even hours numbered with their unit in the application's language (every second or third of them, evenly, where room is short) and a title naming what the bar measures and the day the map is of, the day written as every date in the application's texts is (day, month name, year, in the application's language: "21 Jun 2026", "21. Juni 2026"). On the canvas the key lies over the bottom-left corner of the view, in the strip of the scale bar, at every zoom and pan; it keeps clear of the scale bar and the minimap (without its title, then one strip higher, where the view is narrow) and reads in the light and the dark theme on any ground. Every picture of the plan with the map on — PNG, SVG, PDF report, print, the Agent API's `render_canvas_image` — carries the key in the plan's south-west corner, sized with the picture's text. The key is there exactly while a map is shown, including a map kept on screen as a dated preview, and is never written to the `.ogp`. The **hour labels** are drawn above plants and objects, stand where their contour is in the open (a place a plant or an object stands on, or at the plan's edge, is passed over for the nearest free one along the line; a contour that is covered all the way has no label) and are left out where they would touch another label or an object's name. The horticultural bands (deep shade <2 h, light shade 2–4 h, partial sun 4–6 h, full sun ≥6 h) remain the domain classification the even-hour contours align with. The computation runs in a worker thread — the UI stays responsive throughout — with a dated Updating indication and an operable Off button. The overlay renders on top of the ground surfaces and under everything else (FR-SUN-03), and while it is shown the time-of-day shadow overlay is not painted: the map is the day's total and translucent, and the shadow of one instant under it would read as fewer hours of sun (#794). It appears in exports while shown, and is never written to the `.ogp`. While checked, date and exposure-input edits refresh automatically; an old map stays labelled with its actual date and Updating until replaced. Superseded results never become current measurements. Time-only animation preserves the full-day map. Unchecking clears it; document/location/grid changes discard old imagery. Visual exports wait for current exposure with cancellation and a 30-second deadline (ADR-062). Empty states and exclusions follow FR-SUN-03 (no location → hint; flat ground; geometric elevation clamped to ≥0.5° for grazing dawn/dusk samples). Season analysis = run the map for representative dates (equinoxes/solstices) via the date picker; no multi-date averaging in Phase 14 (stated exclusion). Plants on raised soil cast from their soil here exactly as in the overlay (**FR-SUN-11**): both use the same casters. A caster's footprint set is ONE region: the stroke of a fence, wall or hedge whose centre line closes on itself casts its stroke and not the slab it encloses, and an outline that crosses itself is shaded as the lobes it draws (issue #444, ADR-037 addendum "one caster's ring set is one REGION"). The self-crossing half is bounded at 256 vertices: above it such an outline is swept as one ring, exactly as before (a crafted outline pays no simplification on every walk).

**US-E6 — the 3D view** (since Phase 17 L1.9 the 3D pane of the main window's workspace, engine Qt Quick 3D per ADR-048 / ADR-060; the US-E6 viewer window on Qt 3D, ADR-038, is retired; no `FILE_VERSION` change):

- **FR-SUN-06**: **View → "3D View"** shows the plan in 3D inside the main window: from Plan mode it switches the workspace to **Split** — the plan and the 3D view side by side — and in 3D or Split mode it changes nothing (the workspace's own modes Plan / 3D / Split, Alt+1 / Alt+2 / Alt+3, are FR-3D-WS-01; no separate window opens). Every visible object with a footprint stands at its **effective height** (FR-SUN-02) on the same footprint the 2D shadow overlay uses — a building with its roof, a fence with its posts and pickets, a wall, a bed, a hedge as built shapes, a plant as the silhouette of its sprite's archetype (FR-3D-PLANT-01…04), anything else as a prism in its fill colour; objects without a height (lawns, paths, in-ground beds …) lie on the ground as on the plan (the ground bake, FR-3D-GROUND-*) — on a ground the size of the canvas, in a meadow. The camera orbits (FR-3D-WS-06) and starts framed on the plan. The light is the plan's sun — location, date and time of the one simulation clock (FR-SUN-04) — with shadows whose ground coverage matches the 2D overlay's (FR-3D-LOOK-01, FR-3D-LOOK-06); without a garden location a fixed southern midday sun (50° high, azimuth 180°) lights it, and after sunset the view fades through twilight into a moonlit night. The view follows **every** edit of the plan at once (FR-3D-WS-03) — there is no Refresh — and a date change regrows the dated plants (FR-SUN-08). It is a viewer: a click selects (FR-3D-SELECT-01…05), nothing is edited in 3D, and nothing 3D is written to the `.ogp` except the camera tours the user chose to keep in the plan (FR-3D-TOUR-04; camera, mode and walk state are not saved with the plan; the Split position is a window setting). Detail: FR-33.

**US-E7 — first-person walkthrough** (a camera mode of the 3D view — since Phase 17 L1.9 the workspace's, FR-3D-WALK-01…03; no `FILE_VERSION` change):

- **FR-SUN-07**: **"Walk"** in the 3D pane puts the user into the garden at **eye height** — 165 cm by default; the arrow beside the button offers 150 cm and 110 cm — where the view was looking. **W A S D / the arrow keys** walk (Shift runs), **dragging the mouse** looks around, **Escape** (or the Walk button) returns to orbit with the previous orbit view restored exactly. The walker cannot leave the plan and cannot leave its eye height (no flying, no crouching), and it has a body: walls, fences, buildings, hedges, raised beds and containers stop it (FR-3D-WALK-02; plants and furniture do not). The sun and the simulation's date and time stay live while walking. Flat ground only (terrain is a Phase 14 exclusion); nothing of walking is written to the `.ogp`. Detail: FR-3D-WALK-01…03.

**US-E8 — plant growth over time** (one model, display-only; no `FILE_VERSION` change):

- **FR-SUN-08**: A plant's **measured current size** — the existing Plant Details **Current height** / **Current spread** fields — is what the sun/shade features use: its shadow (US-E3), hours-of-sun contribution (US-E4) and 3D model (US-E6, FR-3D-PLANT-02) all follow the measured height and canopy instead of the species' mature maximum. Both fields are read as literal centimetres — a 150 cm spread casts a 150 cm-wide canopy shadow, and (since issue #299) the SAME measured size drives the SVG icon's rendered size on the 2D canvas too, so a young plant now visibly looks smaller than its assigned species' mature footprint there as well. The drawn circle's own *geometry* (`rect()`/`radius` — the spacing footprint used for overlap/companion-distance diagnostics) is unaffected and stays on the mature `max_spread_cm` regardless: shrinking it to a sapling's current canopy would let the user plant too densely, so "how much room to reserve" and "how big it currently looks" are two independent things on the same item. A plant measured *beyond* its species maximum keeps its measurement rather than being clamped down to the book value. Measuring **one** dimension implies the other proportionally (a plant measured at a quarter of its mature height is treated as a quarter as wide), so a half-measured plant never renders as a pole or a pancake. The 2D shadow overlay and the 3D view (since Phase 17 L1.9, FR-3D-WS-03) follow the fields live as they are edited; while Hours of Sun is enabled, edits request a debounced refresh and the previous map remains labelled with its actual date until the new result arrives (ADR-062). Given a **planting date** as well (defaulted to the active plan date for every newly placed plant, and editable afterwards), the plant additionally **grows over time**: scrubbing the sim date forward interpolates it linearly from its current size at the planting date up to the species maximum at maturity (years-to-maturity = species `days_to_maturity` when present, else tree 10 y / others 3 y / annuals ≈ a season), consistently across the 2D sprite, shadows, heatmap and 3D from one model and one plan date (the toolbar's local day, FR-SUN-04 — before Phase 17 L1.0 the shadows and 3D used the instant's UTC date, a day off the heatmap's near local midnight). An explicit object-height override always wins. A plant the user has **not** measured keeps the mature size at every date (growth simply stays disengaged) — nothing changes for existing plans. Scrubbing the sun timeline NEVER mutates stored geometry (the drawn footprint's `rect()`/`radius` stay the mature canopy; save files are byte-identical) and the 2D sprite renders its date-projected size from that same plan date. Editing Current height/spread also changes its rendered appearance live. The underlying item geometry remains untouched, so selection/snap/`mapToScene` behave as before. While the date keeps changing — an arrow key held in the date field — the 3D view regrows its dated plants at most twice a second (the first and the last date at once) while the light follows every step (Phase 17 L1.9, #531). **Stated exclusions**: linear growth only (no sigmoid/dormancy/pruning), no separate growth toggle (the sim timeline is the growth timeline).

**Phase 17 L1.6 — plants stand on their bed** (changes the shadows of FR-SUN-03 / FR-SUN-05 for plants that are linked to and stand inside a parent with raised soil; nothing serialized; no `FILE_VERSION` change):

- **FR-SUN-11**: A plant stands on a parent's **soil** when both hold: it is **linked** to that parent (the bed membership the Properties panel shows) and its **centre lies inside the parent's shape** — the centre of the plant's circle itself, which does not move when a warning badge or a highlight is drawn over the plant; the parent is a **raised bed, container, round container or wall planter**, or a garden bed that carries a height. The link alone is not enough: since #443 every geometry edit keeps the link in step with the plant's standing point — creation, moves (arrow keys, typed coordinates, align/distribute, constraints, drags), a bed's create/resize/turn/vertex edits, and paste/duplicate/array/mirror — and the same point answers both the link and the lift (ADR-037 addendum "bed membership is reconciled by geometry"). An explicit Link action may still link a plant to a bed it is not in (`link_is_geometric: false`); such a plant stands on the ground until its next move re-decides the link. **Where the soil is**: in a **bed**, 2 cm below the rim (the bed's height, FR-SUN-02) — an assumption of the model, since the plan holds no fill level for a bed; in a **container**, AT its resolved height, because that height is its soil fill height (FR-SUN-02: `container_height_cm` means soil fill and stands in for the above-ground height — the plan holds no separate rim, and none is invented). The plant's own height (FR-SUN-02, FR-SUN-08) is measured from the soil: a 60 cm perennial in a 40 cm raised bed occupies 38–98 cm above the ground, in a 30 cm pot 30–90 cm. The shadow overlay (FR-SUN-03) and the hours-of-sun map (FR-SUN-05) cast it from that height: its shadow starts `base / tan α` from its footprint and its tip lies `base / tan α` further from the sun than before (`α` = solar elevation) — for the raised-bed example 54 cm further at a 35° sun and 142 cm further at 15°. The ground between the plant and the start of its shadow is shaded by the bed, which casts its own shadow as before. **What the user sees change**: before, such a plant cast as if it grew out of the ground *through* its bed, so in the middle of a bed its shadow never left the bed's own and it did not show in the shadow map at all; now the plant's shadow reaches out of the bed's, and the hours-of-sun map counts the shade it casts beyond the bed. Unchanged: every object on the ground, every plant in an in-ground garden bed (no height) or on a trellis (a plant parent that holds no soil), and every plant without a parent. A parent on a hidden layer counts as absent (its plants cast from the ground, like the parent's own shadow disappears). Raising or lowering the bed, resizing it or moving the plant updates the plant's shadow with the next recompute: **where a linked plant stands follows its centre**, whatever moved it — outside its bed's shape it stands on the ground, back inside it stands on the soil again. The LINK is no longer limited: since #443 it is made or removed from geometry by every path above, and by the arrow keys, a typed coordinate, align/distribute, the mirror tool's Move, array copies (which drop the source's link and are linked where they land) and a mirror copy made without its bed. A plant that is in a raised bed without a link can no longer exist in a plan edited by this version — the next edit links it — except through an explicit Link action that geometry does not support, which is the one deliberate non-geometric link. The same rule places the plant in the Living Garden 3D scene data (Phase 17), so the 3D solid and the 2D shadow start at the same height — except where the 3D scene holds no solid for the parent at all (a parent wider than the scene's size limit of 10 km, or one whose outline cannot be built into a solid): there the 3D plant stands on the ground while its 2D shadow still starts from the parent's soil (ADR-037 addendum "base stacking", decision 5). **A garden bed with a height** exists only through its stored metadata (a generated or hand-edited plan, or an item that had a height before its type changed): the Properties panel offers no Height field for a garden bed that has none. **Remaining limits**: parents do not nest - a climber linked to a trellis that stands in a raised bed stays at ground level, because a trellis holds no soil; a pot drawn on a raised bed stands on the ground, since only plants have a parent. Drawing a bed around a plant now LINKS it (#443), so it stands on the bed's soil like a bed-first plan; the one non-geometric state left is an explicit Link action on a plant outside the bed, which stands on the ground until the plant's next move re-decides it.

## FR-28: Visual Refresh — Themed Iconography & Modernized Chrome (issue #279, ADR-039)

- **FR-UI-ICON-01**: Every chrome icon — drawing/constraint toolbar tools, gallery category chips, and the common menu actions (File/Edit/View/Help; extended to every menu, the status bar, the dashboard tabs and all panel-level pseudo-icons by FR-30 3c, #310) — is a line icon rendered through the central provider from `resources/icons/ui/`, tinted from the **active theme** at runtime: cohesive on light AND dark, with a muted per-category identity tint on the gallery chips and a fully grayed Disabled state (e.g. the constraint toolbar's coming-soon buttons). An unknown/missing icon degrades to the pre-existing text fallback, never a broken image.
- **FR-UI-ICON-02**: Every shipped icon passes the mechanical conformance gate (24×24 square, `currentColor` + accent-sentinel colors only, no rendered text, no rasters) and carries a provenance entry with a GPL-3-compatible license basis — no entry, no merge.
- **FR-UI-THEME-01**: Chrome follows the selected theme **everywhere**: semantic status colors (error/warning/success/info/caution and their tinted `*_bg` surfaces) come from the palette in every panel, dialog, view, banner and overlay — including the previously theme-blind weather forecast cards, the task-reminder and update banners, and the companion-check score colors — and a **live theme switch restyles the running app** without restart (icons re-tint, palette-driven views re-render).
- **FR-UI-THEME-02**: Typography is role-based (h1/h2/hint/small/placeholder plus semantic color roles) and styled centrally; dialog CTAs use accent-branded primary/secondary button roles.
- **FR-UI-THEME-03**: Widget code may not hardcode chrome colors — `ui/theme.py` is the single home of chrome hex values, enforced by a repo lint gate.
- **FR-UI-PREF-01** (#986): Preferences is a tabbed dialog, not one long form: **General** (units, canvas, tasks), **Weather**, **Online services**, **Agent API** and **3D View**. Each tab scrolls on its own; Save and Cancel stay outside every viewport and are always reachable. Every existing preference keeps its current key and default.

Acceptance: `tests/integration/test_icon_system.py` + `tests/integration/test_theme_switch_chrome.py` (§8.10) plus the `test_icon_conformance` / `test_no_hardcoded_qss_colors` / `test_theme_tokens` gates.

## FR-29: Visual Refresh — Plant Illustrations (issue #281, ADR-040)

- **FR-PLANT-ART-01**: Every species (111) and category (15) plant sprite renders in one cohesive top-down "Lush Sprite" style — individual shingled leaves with depth (occlusion + per-leaf gradients), glossy fruit and chunky bloom clusters — replacing the washed-out translucent-blob set, on the same files and render path the canvas already uses (no behavior change in `plant_renderer`).
- **FR-PLANT-ART-02**: Sprites stay visually correct under the canvas' stable per-plant random rotation (radial shading, no baked light direction) and remain legible at small growth-model sizes (≈16 px) as well as large tree footprints.
- **FR-PLANT-ART-03**: Each species keeps one signature recognition cue at plan scale (fruit color, bloom shape/color, rib color, root-vegetable bulb at the center, silhouette — e.g. tomato ≠ pepper ≠ eggplant, carrot ≠ radish ≠ beet).
- **FR-PLANT-ART-04**: The whole set is procedurally regenerable by `scripts/generate_plant_sprites.py` from per-species recipes — since Phase 17 L1.7 the recipe tables live in `core/plant_art/recipes.py`, shared with the 3D plant builder (FR-3D-PLANT-01); committed SVGs byte-match regeneration (deterministic, seeded) and carry provenance (`resources/plants/PROVENANCE.md`) — no external or image-model assets.

Acceptance: `tests/unit/test_plant_sprite_conformance.py` (coverage, QtSvg-subset contract, determinism/no-drift) + `tests/integration/test_plant_sprite_rendering.py` (§8.10 — every sprite renders visible pixels through `render_plant_pixmap`, incl. tint/rotation/16 px).

## FR-30: Visual Refresh — Object Sprites, Textures, Iconography (Package 3, epic #284, ADR-042)

### 3a — Furniture & infrastructure sprites (issue #308)
- **FR-OBJ-ART-01**: Every furniture and infrastructure object renders in one cohesive top-down "Lush Object" style at full parity with the plant sprites — per-part rim-dark → crown-light shading, occlusion where parts stack, material micro-detail (wood grain, brushed metal, fabric weave, water ripples, soil/sand grain), gloss on glossy materials — on the same files and render path the canvas already uses (no behavior change in `furniture_renderer`).
- **FR-OBJ-ART-02**: Sprites bake **no directional shadow**; the item-level painted shadow (View › Shadows) is the single shadow source, so objects stay visually correct under user rotation and the shadow toggle behaves identically for furniture and plants.
- **FR-OBJ-ART-03**: The roster grows by nine placeable object types — sandbox, trampoline, hot tub, swing, picnic table, hammock (Furniture gallery) and wheelbarrow, pergola, bird bath (Infrastructure gallery) — each with a tool, gallery thumbnail, translated display name and "Change Type" membership for its shape; the solid ones (sandbox, trampoline, hot tub, picnic table, wheelbarrow, bird bath) carry a default height so they cast shadows and extrude in 3D, while the open structures (swing, pergola, hammock) cast none by default because the shadow model extrudes a solid footprint — their Height field is still offered so a user can opt one in (superseded by FR-3D-BUILT-01: since L4's owner passes they have default heights too). Plans containing them stay loadable by older app versions (unknown types degrade to generic shapes; no file-format bump).
- **FR-OBJ-ART-04**: Gallery thumbnails preserve the object's real aspect ratio (a bench is a long thin board, not a square block); the BBQ/grill — a round-tool object — ships square art and is offered when changing a circle's type.
- **FR-OBJ-ART-05**: The whole set is procedurally regenerable from `scripts/generate_object_sprites.py`; committed SVGs byte-match regeneration (deterministic, seeded), obey the QtSvg-subset allowlist and element/byte budgets, and carry provenance (`resources/objects/PROVENANCE.md`) — no external or image-model assets.

Acceptance: `tests/unit/test_object_sprite_conformance.py` (coverage vs generator + renderer maps, QtSvg subset, budgets, viewBox = default footprint, no baked shadow, determinism) + `tests/integration/test_object_sprite_rendering.py` (§8.10 — every sprite renders through `render_furniture_pixmap` within the visual-weight band, legible at 24 px, letterboxed thumbnails, every new tool draws and paints) + `tests/unit/test_project_unknown_object_type.py` (forward-compat pin).

### 3b — Textures (issue #309)
- **FR-TEX-01**: Every fill pattern (all 24 textures — lawn, soil, water, glass, roof tiles, wood, gravel, concrete, hedge and the 15 optional materials) renders in one cohesive top-down "Lush" language — visible material detail, radial rim-dark → crown-light shading per element, occlusion where elements stack — on the same loader, tint and brush path the canvas already uses.
- **FR-TEX-02**: Textures tile **seamlessly on the canvas** at any item size — including the greenhouse's default glass fill and flagstone, whose legacy wrap seams were visible on every plan (gated at 1:1 in both axes on the item's real tinted brush; the view scales that brush, so other zooms inherit it — not separately gated).
- **FR-TEX-03**: The user's fill colour still recolours a textured surface (red bed vs blue bed read as red and blue) without flattening the material detail; a texture that would collapse under tint is rejected by the gate.
- **FR-TEX-04**: Textures bake no directional light, so fills look identical under the view's Y-flip and next to rotated objects.
- **FR-TEX-05**: The whole set is regenerable from `scripts/generate_asset_forge_textures.py`; committed PNGs are pixel-identical to regeneration (deterministic, seeded, `--check`), pass the tileability metric, and carry provenance (`resources/textures/PROVENANCE.md`) — no external, photographic or image-model assets.

Acceptance (FR-TEX-04 — no directional light — is binding but reviewed, not mechanically gated, §8.24): `tests/unit/test_texture_forge_conformance.py` (registry ↔ loader ↔ files, 256² RGB, pixel determinism + rounding-tie margin, roof overhang RNG replay, tint band, gate teeth, legacy generator absent) + `tests/unit/test_texture_tileability.py` (all 24 ≤ 1.6, parametrized — no grandfather list) + `tests/integration/test_texture_forge_rendering.py` (§8.10 — paints with detail through the real panel/brush/item/flipped-render path, no wrap seam on the item's real brush, tint reads, thumbnails, greenhouse tool) + `tests/integration/test_asset_forge_textures.py` (`.ogp` round trip for every pattern).

### 3c — Iconography & View menu (issue #310)
- **FR-ICON-3C-01**: Every remaining chrome surface carries a themed provider icon (`ui/icons.py`, ADR-039 contract): the status bar (a small glyph in front of every segment — coordinates, typed coordinate input, zoom, selection, tool, location, season, the transient sun hint), the five dashboard tabs, the frost corner badge, every File / Edit / View / Plants / Garden / Help menu action including submenu titles and per-format Export glyphs (PNG / SVG / CSV / PDF / DXF) — the only plain entries are the exclusive-choice radios (Theme, Language, Auto-Save intervals) and the dynamic recent-files list. All of them re-tint on a live theme switch.
- **FR-ICON-3C-02**: The View menu is grouped: Zoom (top level) · **Snapping ▸** (grid, snap-to-grid, objects, midpoints, intersections, nearest, perpendicular, tangent, dynamic input) · **Overlays ▸** (scale bar, labels, constraints, construction geometry, guide lines, companion warnings, spacing circles, soil health, minimap, previous-season) · **3D View** (direct workspace action) · Fullscreen Preview · Theme ▸ · Language ▸ — every toggle iconized; keyboard shortcuts unchanged.
- **FR-ICON-3C-03**: Dashboard tab shortcuts are contiguous: Ctrl+1 Garden Plan, Ctrl+2 Planting Calendar, Ctrl+3 Seed Inventory, **Ctrl+4 Tasks**, **Ctrl+5 Harvest** (were Ctrl+5 / Ctrl+6; Ctrl+4 had been vacant since the Paper-Space tab was dropped).
- **FR-ICON-3C-04**: No emoji or unicode pseudo-icon remains in chrome: seed viability (✓ ✗) → status icons in the Viability column; task/calendar urgency dots (●) → painted themed markers; go-to arrows (→) → arrow icons; plant-search type glyphs (🌳🌿🌸🌱, also inside translated checkbox labels) → the gallery's tree/shrub/flower/seedling icons; weather refresh/expand (🔄 ▾ ▴) and the WMO condition emoji map → refresh/chevron icons and sun/partly-cloudy/fog/rain/snow/storm icons; journal photo marker (📷) → camera icon; companion "nearby" star (★) → star icon; the panel info glyph (ℹ️) and accordion chevrons (▼ ▶) → provider icons; the constraints panel's type glyphs (◯ 🔒 ↔ ↕ ⦿ ⌒ ≡ ∥ ⊾ ∠, in labels and tooltips) → the constraint toolbar's own type icons and plain words, its "×" delete button → the cross icon; the calendar's propagation "↳" sub-row marker and "↺" reset buttons → chevron/refresh icons; the succession dialog's ✓/⚠/· note prefixes → a list with status icons; the crop-rotation panel's ✅ ⚠ ❌ ❓ status prefix → a tinted status icon; the tri-state frost tooltip's ☑ ☐ ‒ → words; the 3D window's text-only Refresh/Walk toolbar → icons; the fixed-constraint canvas preview label drops its 🔒; the season manager's ✓ ✗ ▶ → status icons + bold; the canvas fixed-padlock badge keeps its painted body/shackle and drops the trailing 🔒 text; the theme's spin-box arrows are path SVGs instead of `<text>` glyphs. Textual arrows inside sentences ("File → Set Location", "A → B: reason", "pH 5.8 → 6.5"), canvas text (dimension-label prefixes "↔ 1.20 m", the constraint tools' on-canvas preview labels "≡ H (same Y)" / "⊙ On Circle" — drawn in the app font on the canvas, not chrome), the update banner's external-link arrow ("What's new ↗", typography) and combo separator rows are prose and stay (§8.21.5 lists them; the static guard scans every string constant of the migrated modules and names its exceptions).
- **FR-ICON-3C-05**: The layers panel's eye/lock buttons come from the provider (tinted accent / secondary / warning, re-tinted on theme switch) — the last private `QSvgRenderer` chrome path is gone; the sun-simulation toolbar shows play/pause, a sun-hours glyph and a clock; the soil-overlay toolbar shows its glyph; the properties panel's long-missing `lawn` icon exists.
- **FR-ICON-3C-06**: A code→file gate (`tests/unit/test_icon_names_referenced_in_src.py`) fails when code requests an icon name that has no file (the class of drift that hid the missing `lawn.svg`); the icon set (150 Tabler + 12 bespoke) stays fully conformant and provenanced.

Acceptance: `tests/integration/test_icon_system.py` (every menu action recursively, View regrouping, status bar, tabs, Ctrl+4/5, theme re-tint of labels + tabs) + `tests/integration/test_iconography_3c.py` (§8.10 — layers panel provider icons + re-tint, plant-search checkboxes, constraint rows, collapsible chevron/info, sun-sim toolbar, a static no-emoji guard over the migrated modules) + `tests/unit/test_icon_names_referenced_in_src.py` + `tests/unit/test_icon_conformance.py` (floor 160) + updated weather/companion tests.

## FR-31: Per-object stacking order (issue #338, ADR-043)

- **FR-STACK-01**: A selected object (or multi-selection) can be **Brought to Front**, **Brought Forward**, **Sent Backward**, or **Sent to Back** — reordering it **within its own layer only**, never across layers. Reachable from: the Edit ▸ Arrange menu (`Ctrl+Shift+]` / `Ctrl+]` / `Ctrl+[` / `Ctrl+Shift+[`, mirrored by `Ctrl+Shift+Up` / `Ctrl+Up` / `Ctrl+Down` / `Ctrl+Shift+Down` on every action); each item's right-click context menu (`Arrange ▸` submenu, on every shape sharing the `GardenItemMixin` context-menu seam — rectangle, polygon, polyline, circle, ellipse, text, callout, group — plus arcs/beziers via the menu/shortcut without a context-menu entry); and the Properties panel's "Arrange" row (four icon buttons), shown for a single selected item and for a multi-selection.
- **FR-STACK-02**: A multi-selection keeps its members' **relative order** when arranged as a block; a selection spanning multiple layers is arranged one layer at a time (each layer's block moves within that layer only) but the whole gesture is **one undo step**.
- **FR-STACK-03**: A bed/container carries its **contained plants along as one block** — their relative order among themselves is preserved. A plant cannot be arranged **below its own bed**: `Send to Back`/`Send Backward` on a lone plant stops just above its bed, and if it is already there the action reports "already at back" rather than silently doing nothing. The same clamp applies to a `ROOF_RIDGE` and its owner polygon.
- **FR-STACK-04**: `Bring Forward`/`Send Backward` step the selection past the single **nearest item in the same layer whose scene bounding rect overlaps any member of the block** — a non-overlapping neighbour is skipped entirely. When there is no such item (or the block is already at the front/back of its layer), the action is a no-op and the status bar reports which: "Already at front", "Already at back", "No overlapping object in front", "No overlapping object behind", or "Select an object to arrange" for an empty/ineligible selection. A no-op pushes **nothing** onto the undo stack.
- **FR-STACK-05**: Every successful arrange is exactly **one undo step** (`ArrangeItemsCommand`), regardless of how many layers or how many items were affected.
- **FR-STACK-06**: Stacking order is persisted: `.ogp` objects are written **bottom→top** (fixing a pre-existing bug where every save/load round-trip inverted same-layer stacking) and each object carries an additive `stack_order` key when ranked. `FILE_VERSION` is unchanged — a file without the key loads in file order and is given honest ranks on that first load; a file with the key round-trips exactly. Copy/duplicate/paste preserve relative stacking order and the source layer (previously a pasted item was layer-less).
- **FR-STACK-07**: Journal pins are **not arrangeable** — no context-menu entry, no menu/shortcut effect, and the Properties panel shows no Arrange row for a pin-only selection. The Agent API's `arrange_object` refuses a pin the same way it refuses a locked-layer or group-member item.
- **FR-STACK-08**: The Agent API exposes a token-gated write tool `arrange_object(item_id, action)` with `action` one of `bring_to_front`/`bring_forward`/`send_backward`/`send_to_back`, applying exactly one undoable command through the same seam the GUI uses (bed block and plant clamp included) and raising on a no-op instead of reporting a false success. `ObjectRef`/`ObjectDetail` carry a read-only `stack_index` (0-based position within the object's layer, bottom→top, as displayed — compare only within one layer); `list_objects`/`objects_in_region`/`get_object` are documented as bottom→top in stacking order (`get_diagnostics` is not).
- **FR-STACK-09** (manual pass of PR #584): A **ground surface** — a lawn, path, terrace, driveway, pond or in-ground bed with no height of its own, or a group made only of those — is drawn under every other object of every layer and under the sun study's shadows and hours-of-sun map, which lie on it as on the ground (FR-SUN-03, FR-SUN-05). A group paints in one z slot, so a surface grouped with a solid cannot stay under an overlay while the solid stays above it; an opaque surface in such a group paints the shadow and the map on itself, clipped to its own cover, and is repainted when they change (#1031). Among themselves the ground surfaces keep their stacking (layer order, then position). Arrange works inside each band: a ground surface steps past, or is brought in front of, the ground surfaces of its layer only — brought to the front, it is the front-most of them, still under the layer's other objects — and any other object never steps past a ground surface; at the edge of its band an object reports "already at front/back" and nothing is recorded. The Agent API's `stack_index` reports the position as drawn. Objects that stand up without a height in the plan (a cold frame, a rain barrel), generic shapes, texts and callouts are not ground surfaces. A height (FR-SUN-02) makes such an object a solid that is stacked like any other; setting or clearing it, or changing the object's type, moves it at once and undoes in the same step.

- **FR-STACK-10** (#629, ADR-043 addendum): A **plant** is drawn above the bed, raised bed, container, round container, wall planter or trellis it stands in — whether or not the link was made (FR-SUN-11's membership). Its stacking parent is its linked parent, or, with no link, the smallest plant-parent in its layer whose outline contains the plant's stable centre (`footprints.standing_point`, the point the lift and the sun estimate ask); the app's derive-only clamp then renders it immediately above that parent, so it is visible and a click at its centre selects it rather than the parent. It is re-derived when a plant-parent arrives around it, after every command that can move, resize, rotate, vertex-edit or re-type an item (`Command.changes_containment`; adds and deletes are neutral because `addItem` derives an arriving parent synchronously and a deletion cannot newly hide a plant), and on arrange. A plant that leaves a bed keeps the higher z it was given (it hides nothing — the clamp never lowers). Only plants: another object standing on a bed follows the ordinary per-object order. This is the visible half of the same geometric choice FR-SUN-09 makes for the estimate. Inspectable through the Agent API as `stack_index` (the serialized order is the drawing order). **Known limits:** (a) the clamp follows the SMALLEST containing parent, so a larger parent that also contains the plant — arranged above that one, or simply added after it — still covers it (the derive-only clamp moves a plant above one parent only); (b) stacking is geometric and, since #443, so is the membership: `item_base_cm` (FR-SUN-02) requires the LINK, and every edit path now re-decides it from the same stable centre — so a bed drawn around a plant, a moved plant and a copy all stand on the soil their geometry names. An explicit Link action that geometry does not support still stands on the floor (FR-SUN-11).

Acceptance: `tests/unit/test_stacking.py` (the Qt-free arrange algorithm — normalization, block expansion, all four modes, every outcome), `tests/integration/test_stacking_roundtrip.py` (the save/load inversion regression, rank round-trip, old-file compatibility, paste/duplicate ordering), `tests/integration/test_arrange_z_order.py` (every mode, undo/redo, multi-selection, bed block, plant clamp, cross-layer, move-to-layer interaction), `tests/integration/test_arrange_context_menu.py`, `tests/integration/test_arrange_menu_actions.py`, `tests/integration/test_arrange_properties_panel.py`, `tests/integration/test_agent_api_writes.py`, `tests/integration/test_agent_api_default_on.py`, `tests/unit/test_agent_api_queries.py`. FR-STACK-10's geometric clamp: `tests/integration/test_plant_above_parent_stacking.py`.

- **FR-AGENT-23** (US-D3.1, issue #319, **first domain-intelligence tools**): the server exposes unauthenticated read-only **`suggest_companions(species_key, exclude_antagonists_of?)`**, **`find_compatible_sets(candidates, size, must_include?)`**, **`check_placement(species_key, bed_id, bed_plants?)`**, and the **`plan-polyculture-bed`** prompt. `suggest_companions` returns ranked companions with `reasons` and a `source` of `bundled`/`custom`/`permapeople`, deduped per species (a provider rule duplicating a bundled pair yields one row, not two) and with the better-scoring entry kept. `find_compatible_sets` returns maximal Bron-Kerbosch cliques over the beneficial graph with antagonist pairs as hard exclusions; `size` is a **floor** (2-5) rather than an exact target, candidates are capped at 60 and results at 50, and output is deterministic. `must_include` keeps its literal meaning - every returned set contains all of it - and is the right argument for a caller that genuinely requires that. The **panel action and the polyculture prompt instead use `find_sets_for_bed()`**, which ranks sets by how many of the bed's current plants each one satisfies and names the bed plants that clash; passing the whole bed as `must_include` is measurably wrong (0 sets for 91% of two-plant and 100% of three-plant beds on the bundled graph) because Bron-Kerbosch only emits maximal cliques. `check_placement` resolves the bed itself when `bed_plants` is omitted and reports `unknown_bed`/`unknown` for an unresolvable or unreadable target rather than a clean-looking `neutral`; `spacing_ok`/`soil_ok` are `null` because they are not evaluated here (use `get_diagnostics`). Each `suggest_companions` suggestion carries `species_key` (a stable machine key) beside `name` (a display string in the user's current UI language; issue #410). No token is required (read-only), no `FILE_VERSION` change. See ADR-045 and §8.19.

- **FR-AGENT-24** (US-D2.7, issue #362, **history introspection**): the server exposes unauthenticated read-only **`get_history()`** reporting `undo_depth`, `redo_depth`, `next_undo_text` and `next_redo_text` - the same numbers and the same strings the GUI's Edit menu shows, read from the same global LIFO stack `undo`/`redo`/Ctrl+Z mutate. The tool **never pushes, pops or mutates** the stack: a test calls it three times in a row and asserts the three RETURNED `undo_depth`/`redo_depth` payloads are identical (comparing the values the tool returned, not the manager's state afterwards, which nothing in that path could have changed). This makes D2's two core undo invariants machine-checkable by an agent and in a test with no human reading a menu: "one call = one undo step" (including `set_object_position`'s reparent — it now rides in the same step as the move, #443) and "a refusal leaves the scene **and** the undo stack untouched" (previously a write that pushed a command while leaving the scene byte-identical would have passed every available check). Implemented Qt-free as `agent_api/history.py::history_from_command_manager()` behind a Protocol, with `undo_depth`/`redo_depth` added to `CommandManager` alongside the existing `can_undo`/`can_redo`. Read-only: no new write surface, no ADR-036 token-gate change, no `FILE_VERSION` change. See ADR-045 and §8.19.
- **FR-AGENT-25** (US-D3.2, issue #331, **succession domain intelligence**): the server exposes three unauthenticated read-only tools and one token-gated write. **`get_succession_plan(bed_id, year, today)`** returns a bed's slots date-sorted, the slot running on `today` (`current_entry`), the next one, the four season segments, and `reference_date` so the answer is reproducible; a bed with no plan reports `has_plan: false`, which is distinct from an empty plan, and a plan with no geo-location reports `coverage: "no_frost_dates"` **together with** month-based fallback segments and `segments_are_fallback: true` rather than an empty segment list. **`find_succession_gaps(bed_id, year, today)`** returns the growing-season ranges no slot covers, each with its season label and inclusive day count; a slot with unparseable dates covers nothing, so malformed data surfaces as a gap rather than reading as a full bed. **`suggest_succession(bed_id, gap_start, gap_end, candidates)`** ranks candidate crops, excluding any whose botanical family the bed already used earlier in the same plan or whose family is inside the 3-year rotation cooldown (reused from `CropRotationService.get_recommendation`), and any antagonistic to a concurrently-planted neighbour; `fits_window` is `false` for both "too slow" and "maturity unknown", distinguishable via `days_to_maturity`, and a too-slow candidate is returned ranked last rather than dropped. All three are Qt-free (`agent_api/domain.py`), accept an **injected** `today` so no assertion depends on the wall clock, and are deterministic — ranking ties break on `days_to_maturity` then `species_key`, and two tests pin both input-order reversal and repeat-call identity. **`set_succession_plan(bed_id, entries, year)`** replaces the bed's plan for the year (or deletes it when `entries` is empty/None) in **exactly one** undoable `SetSuccessionPlanCommand`, mirroring what the GUI's own succession dialog does. It is the **first agent write into `ProjectData` rather than the scene graph**, so every refusal leaves both `ProjectManager.succession_plans` **and** the undo stack untouched (asserted, including after a prior good write); it refuses an unknown bed, a target that is not a soil-capable bed (`is_bed_type`, so a TRELLIS is refused), overlapping ranges, non-ISO dates, `end_date < start_date`, and an unknown `species_key`. The segment windows used for gap arithmetic are made **disjoint** (each clipped to the day before the next begins), because the raw segments are contiguous and inclusive - filling the gaps this tool reports would otherwise be REFUSED as an overlap. `set_succession_plan` stores the **canonicalised** (lowercased) `species_key`, so a persisted plan matches every other per-species surface, while `suggest_succession`'s `candidates` accepts the case-insensitive display names `set_species` accepts. Season-segment boundaries were **extracted** from the succession dialog into `models/succession.py` so the GUI and the agent cannot disagree; the canvas badge refresh is inherited from the existing `succession_plans_changed` signal chain rather than duplicated. New prompt `plan-succession`. No `FILE_VERSION` change. See ADR-034/036 addenda and §8.19.
- **FR-AGENT-27** (US-D3.3, issue #332, **calendar & task tools**): the whole task engine — seven generators over the live plan — becomes reachable by an agent for the first time, answering "what should I do this week?". **`get_tasks(from_date, to_date, source, bed_id, species_key, include_dismissed, today)`** is unauthenticated and returns a curated list plus `coverage`, defaulting to a `today` ±30-day window; each task carries the generator's own fields **plus** two the engine does not store — `urgency`, computed at render time by `classify_urgency`, and `status`, read from the same shared store the Tasks tab uses. `urgency` and `status` are never re-implemented; `task_id` is the engine's own stable id, so an agent can name a task across calls. Filtering by `source`, `bed_id`, `species_key` and the date window each narrows, an **undated** task survives a filtered read, and `include_dismissed` reveals `archived` and `dismissed` — the **two statuses the Tasks tab hides**, so the agent is never a third surface disagreeing with the other two about one store. A plan with no geo-location reports `coverage: "no_frost_dates"` **together with** every non-calendar task (manual, succession, soil, frost): the calendar and propagation generators cannot run without frost dates, and an empty list would read as "nothing to do" when the truth is "the planting calendar could not be computed". `source` has **six** values for seven generators (both soil generators emit `soil`), so `task_type` carries the distinction `source` cannot. **`get_task_calendar(year, today)`** generates the complete requested year before month bucketing, independently of the urgency reference date; cross-year intervals are clipped to the year. Explicit `get_tasks` windows generate all dated tasks for their years before filtering, while the default keeps GUI reminder behavior. Propagation uses the shared GUI calculator, seed data and stored overrides. A task is counted in every month its window touches. **`add_manual_task` / `edit_manual_task` / `delete_manual_task`** are token-gated writes, each exactly one undo step, and **generated tasks are refused by name** — they are derived state rebuilt on every read, so editing one would be undone by the next call. **Agent task-status mutation is deliberately not exposed**: `ProjectManager.set_task_status` is not a command, so it would be the one agent write a single Ctrl+Z could not reverse. The `plan-my-week` prompt composes the window, the month overview, the plan summary and the open diagnostics into a prioritised seven-day brief, and states the missing-location case explicitly rather than presenting an empty week. Qt-free (`agent_api/domain.py`), accepts an **injected** `today` (threaded through a new `build_plan_state(today=...)` parameter that defaults to the wall clock), and is deterministic — tasks sort on `(start_date, task_id)`. No `FILE_VERSION` change. See ADR-034/036 addenda, §8.19, §11.4.
- **FR-AGENT-30** (`arrange_object`, issue #338, ADR-043): Token-gated write tool `arrange_object(item_id, action)` with action `bring_to_front` / `bring_forward` / `send_backward` / `send_to_back`, applying exactly one undoable command (`ArrangeItemsCommand`). Full specification, status feedback and bounds clamp: see **FR-STACK-08**.
- **FR-AGENT-28** (US-D3.4, issue #333, **soil amendment tools**): the agent can report *and* fix a soil problem, closing the gap where `get_diagnostics` could say a plant disagreed with its soil but not what the reading was or what to do about it. **`get_soil_status(bed_id, today)`** is unauthenticated and returns the bed's **effective** record with **`record_source`** (`bed` / `global` / `none`) alongside it — `SoilService.get_effective_record` applies its hierarchy (own latest → plan-wide default's latest → none) and returns the record alone, so without the provenance an agent would attribute a plan-wide assumption to a bed that was never tested. pH and per-nutrient kit levels carry `health_level` straight from `SoilService.health_level`, including its "worst non-unknown wins" rule; `overall_health_level` covers **pH and N/P/K only** (the engine's own scope), and a secondary nutrient reports `health_level: null` meaning *no rating exists* — because passing `'ca'`/`'mg'`/`'s'` to the service falls through to its `overall` branch and would report the whole bed's health as calcium's. `is_test_overdue` uses the matching effective-record history, including global fallbacks. Status returns a `beds` list for one/all beds; mismatches return a bed-UUID-keyed `beds` mapping with per-bed coverage and aggregate no-beds/no-test/partial/ok coverage. **`recommend_amendments(bed_id, today)`** curates `calculate_amendments` field for field — a wrapper, never a second computation — with `quantity_g` already scaled to the bed's area, and pairs a stable `amendment_id` with a `display_name` selected by the existing bilingual display-name method using the app's current language. **`get_soil_mismatches(bed_id, today)`** returns the plants behind the mismatch flags `get_diagnostics` already reports, as `reason_codes` (`ph_low`, `ph_high`, `n_high_demand`, `p_high_demand`, `k_high_demand`) beside positional display sentences, from one canonical builder shared with the canvas overlay. An untested bed reports `coverage: "no_soil_test"` — *untested*, never *healthy*. **`record_soil_test(...)`** is token-gated and takes the **Rapitest kit scale only**: `n_level`/`p_level` `0–4`, `k_level` **`1–4`** (the kit has no K0), `ca_level`/`mg_level`/`s_level` `0–2`, `ph` `0.0–14.0`, strictly typed at the MCP boundary (booleans and numeric strings are refused), each validated against its own range in **exactly one** undoable `AddSoilTestCommand`. **Lab ppm values are refused by name**: nothing in `services/` reads the `*_ppm` fields and no code converts between the scales (US-12.10c), so a ppm-only record would report UNKNOWN health, recommend nothing and find no mismatches while looking complete. Every refusal — out-of-range level, non-finite or implausible pH, unknown or non-soil bed (a TRELLIS is refused via `is_bed_type`), bad texture, malformed or future date, or no reading at all — leaves `ProjectManager.soil_tests` **and** the undo stack untouched. The `plan-soil-amendments` prompt asks for a test when there is none. Qt-free, reproducible via an injected `today`. No `FILE_VERSION` change. See ADR-034/036 addenda, §8.19, §11.4.
- **FR-AGENT-26** (issue #380, **agent writes are canvas-clamped**): an agent write can no longer create or move an object entirely off the plan canvas, where it would be invisible and un-deletable. The clamp rule lives **once** in the Qt-free `core/canvas_bounds.py` (`clamp_shift_within_canvas`, `clamp_delta_within_canvas`, `rect_intersects_canvas`) and is called by **both** the GUI drag/nudge clamp and the agent path, so the two cannot drift; a parity test asserts the GUI `_clamp_items_to_canvas` produces the same shift as the shared function. `create_object` clamps the whole creation group (a HOUSE and its ridge move together); `move_object`/`set_object_position` clamp the moved group (the item plus any plants it carries) and trim an offset that would strand it to the canvas edge; `BackgroundImageItem` stays exempt, matching the GUI. The gross-input guard (`require_reachable_position`) still refuses absurd coordinates (e.g. `1e9`) and leaves the scene **and** the undo stack untouched. A **pre-existing** off-plan object (e.g. from an older file) is made discoverable: `ObjectRef`/`ObjectDetail` gain `outside_canvas` (bounding-box based; true only when the box does not overlap the canvas at all), and `get_diagnostics` gains an **`outside_canvas`** kind. Every clamped write is still exactly one undo step; a move whose delta the clamp erases entirely is refused as a no-op rather than pushing a dead undo step. This is a deliberate reversal of the earlier documented “stage an object just off-plan” rationale. No `FILE_VERSION` change. See ADR-036 addendum and §8.19.

## FR-32: Recorded permaculture traits and plant guilds (US-F1/F2)

- **FR-PLANT-19**: Species snapshots carry seven food-forest layers plus unspecified and twelve recorded functions; Permapeople Layer/Uses ingestion, conservative sourced bundled facts and selected-plant undoable edits preserve unrelated fields and custom library records.
- **FR-PLANT-20**: Search/gallery combine text, OR layer chips and all-selected function chips. Search filters the full bundled/custom catalog before limiting display, automatically falls back online for a nonempty query without filtered offline matches, and offers explicit online search. Local browsing requires no credentials; workers reject stale/closed-dialog responses.
- **FR-PLANT-21** *(issue #445)*: Assigning a species from the plant database writes the item's own **species string** as well as the record, so the plant is **drawn** with that species' sprite - in 2D and in 3D alike. The string is what the sprite resolver reads; the record's data is what the calendar, the sizing and the diagnostics read. The name written is the name of the species **assigned**: the record's common name, or its scientific name when the common name names no sprite. The string is the plant's own name - the gallery writes it when the plant is created, and an assignment replaces it with the species assigned - so the string and the record's data can still differ (a gallery "Pumpkin" carries the data of "Winter Squash" while its own string is "pumpkin"), and the resolver reads the **string**, never the record's name. The assignment stays one undoable step - the record, the spacing override, the footprint radius and the string revert together (FR-PLANT-17). Undoing the last species assignment also clears the profile name, thumbnail, external links and attribution; redo restores them. A species-free selected plant remains available to Create Custom.
- **FR-PLANT-22** *(issue #559)*: Every committed **Plant Details** species-field and instance-field edit is **one undoable step** (`PlantSpeciesEditCommand` / `PlantInstanceEditCommand` through the shared `CommandManager`), and undo/redo restores metadata, geometry, display and diagnostics together. Numeric spin gestures coalesce: consecutive ticks of one drag merge into the pending command. Free-text notes coalesce through a debounce and flush before selection change or teardown. A no-op edit adds no history entry. Species edits never undo the shared custom-library side effects (`update_plant` / `add_plant`), which are documented as explicitly separate. The bundled calendar overlay (`merge_calendar_data`) fills calendar fields but never overwrites the two form-owned fields it also covers (`family`, `nutrient_demand`): on this edit path the committed widget values win.
- **FR-PLANT-23** *(issue #558)*: Editing **Max Spread** on a plant whose displayed size derives from species dimensions resizes the 2D canopy footprint diameter and the 3D canopy spread together, preserving center and rotation pivot in one undo step. Precedence: an explicit spacing override, an explicit current/measured spread, or a custom footprint (drawn radius differing from the old species size) wins and the edit resizes nothing; growth-date scaling and manual spacing overrides are never silently discarded. A cleared maximum preserves the current geometry instead of collapsing it. Setting a real width replaces any estimate immediately.

- **FR-PLANT-25** *(issue #1002; [Discussion #983](https://github.com/cofade/open-garden-planner/discussions/983); follow-ups #1001/#1003/#1005)*: The main toolbar's **Plant Grid** tool places a rectangular grid of one species on the 2D plan. The first click on the plan opens the rows-and-columns dialog (1-20 each; the last confirmed counts are remembered) and then the plant database search. That search uses the same Preferences credentials as **Search Plant Database**. The first click is one corner; the second click sets the opposite corner. The draft can then be moved, resized and rotated on the canvas. Its control strip edits the counts or the species, switches between outlines and a species preview, and shows a plant-size slider. The strip's size, spacing, width and height fields are units-aware: they display the active unit profile and accept typed values, while the plan stays in centimetres (ADR-078/081). Typing the column spacing sets both axes; typing an extent keeps the centre and updates the column-spacing readout (the row pitch is `Height ÷ rows`). The size slider and the orange size handle set **one plant diameter for every plant** in the grid. A chosen size is a drawn footprint, like a resized single plant, never a measured current spread, so a plant's modelled height is unchanged (FR-PLANT-23). With snapping on, a move snaps the draft's centre, a resize snaps its dragged edge and rounds the per-cell spacing to whole centimetres while keeping the opposite edge, a rotation within 3° of a 15° step sticks to it (Shift always snaps), and the size handle rounds to whole centimetres. Confirm places the plants through `CreateItemsCommand`, which links each plant to the bed under its centre. Placement is one undo step, with an optional group in the same step (the grouping question defaults to No; Cancel returns to the draft). The new plants or their group are then selected. Moving that group out of a bed re-links its plants in the same undo step as the move. Every plant centre must lie inside the plan, or the confirmation is refused with a status message. Esc, the Cancel-grid button, a tool switch or a replaced plan discard the draft; a pinch keeps it (ADR-082). The tool has its own `plant_grid.svg`; the generic grid glyph keeps the grid-visibility and rows-and-columns meanings.

- **FR-PLANT-ART-05** *(issue #446)*: A species name is matched as a **whole name or alias**, never as a substring, and one resolver answers for both views. The name is matched in three steps: the whole name; else a key whose every word is a word of the name ("Broad Bean" -> bean, "Winter Squash" -> squash); else a key that holds every word of the name ("Solanum" -> tomato). A name no sprite knows falls back to the plant's **category** sprite. The second step's tie-breaks are: the key with the most words, then the longest key, then the table's order (the length is a real tie-break - two one-word keys inside one name, "lavender rose", are both one word, and the longer key wins). Whole-name-only was measured and rejected: it changes 266 of the 1,562 pinned answers over 110 distinct names, and most of those are regressions - "Quercus robur", "Broad Bean", "Sweet Corn" have no exact key and would fall back to a generic sprite. The rule that shipped changes 74 answers over 37 names, and of the bundled species' 118 names exactly one changes - the melon, which was drawn as an eggplant. **What it does not fix:** "Lemon Balm", "Bean (Bush)" and "Sweet Potato" still take a fruit or vegetable sprite, because their names contain a whole word that is another plant's name; a curated alias table would be needed, and was declined.

- **FR-LAYER-10**: One undoable idempotent seven-layer preset retains active/existing layers and uses semantic tags independent of names. The undoable per-project auto-assignment setting defaults off; only future drops/stamps use matching visible/unlocked layers.
- **FR-GUILD-01**: Versioned bundled/user templates, New/Duplicate/Edit/Reload, atomic UTF-8 saves, eligibility validation and visible malformed-file errors support at most 200 plants per stamp. Bundled templates remain read-only.
- **FR-GUILD-02**: New/existing-centre insertion preflights mature-spacing/numeric ring layout, all species/layers and boundaries before one undoable command. Cancel/refusal makes no plan/history mutation.
- **FR-GUILD-03**: Explicit metadata membership remains independent of Qt groups and plant parents. Coverage counts recorded functions once per assigned plant; multifunctional members may cover multiple roles. Existing instances retain template snapshots. Centre deletion dissolves surviving links in the same undo step; complete copies remap IDs and partial copies omit membership.
- **FR-GUILD-04**: Centre badges, Companion Guilds and the general Diagnostics panel share computed guild warnings with MCP. Malformed saved guild metadata is preserved and excluded with a data warning. UUID navigation and idempotent debounced refresh avoid stale item references and repaint loops.
- **FR-AGENT-29**: Read-only curated species/object traits and structured diagnostic details add `guild_role_missing` and `guild_data_warning` without new trait writes or authentication changes. Existing diagnostic fields and English API messages are retained.

### FR-SUN-09: Cached sun-requirement diagnostics (US-F3, #314)

- Explicit Hours of Sun computes the ground heatmap and per-plant soil-plane estimates at sampled footprint centres, excluding the receiving plant's own caster and - for a plant that stands in a soil parent with a height (a raised bed, a container, a mounded bed: linked to it and its centre inside it, FR-SUN-11's membership) - that parent: the bed is under the plant, not between it and the sun. (In v1.30.1 only the plant's own caster was excluded, and every plant in a raised bed read 0 hours and warned.) Since #481 the containment alone spares it: a soil solid (a bed, raised bed, container or wall planter with a height) whose outline contains the receiver's own point is left out for that receiver whether or not the link was made - a bed drawn around an existing plant, a mirror copy without its bed, or a plant moved in with the arrow keys receives the same soil-holder exclusion as a linked one (in an otherwise unobstructed plan, measured: 0.0 h before, 16.5 h after; ADR-056 addendum). It is a per-receiver spare, so a plant outside the bed on its shadow side still loses sun to it, and a solid that cannot hold soil (a wall, a trellis, an in-ground bed) is never spared. Other casters shade the plant at its exact soil elevation from `item_base_cm` (#641): discard solids ending at or below that elevation and slice taller solids above it. Equal elevations share a sweep without rounding. Each caster still starts where it stands (FR-SUN-11); the map remains at ground level. A plant inside a bed's outline WITHOUT a link to it still STANDS on the ground inside the bed's solid, so its own shadow is cast from the ground (FR-SUN-11, issue #443). No computation before opting in to Hours of Sun; no leaf-height or translucent-canopy model. A plant inside a cold frame or planter pot excludes that holder from its shade; external obstacles still affect its sun hours: `ui/canvas/footprints.holds_plants` marks `COLD_FRAME` and `PLANTER_POT` as holding plants, so the per-receiver containment spare leaves their solid out of the plant's shade without false mismatch warnings (issue #621, ADR-065 addendum). A framed glasshouse is NOT spared: glass counts as sun but its frame is between the plant and the sun (FR-SUN-16). Plants outside on the shadow side remain shaded.
- The single calendar in the permanent Plan & Sun strip owns the reference day. Today sets the current date and time in the plan's zone. While Hours of Sun is enabled, date and exposure-input changes automatically refresh the map after debounce; the last completed map retains its actual date label while updating. Time-only changes preserve exposure. All results and the chosen date remain runtime-only (ADR-062).
- Nominal full-sun/partial-sun/partial-shade/full-shade bands are >=6/4-6/2-4/<2 hours. Warn only beyond one hour of tolerance: <5; <3 or >7; <1 or >5; >3, respectively. Exact tolerance boundaries do not warn. UNKNOWN never warns. Compare unrounded values, display one decimal, severity warning.
- A canvas badge is drawn at the resolution it is shown at: sharp at every zoom and display density (#794; until then a 24-pixel picture enlarged with its plant). It is a diagnostic decoration and is in no picture of the plan (FR-VIS-09).
- Canvas badges, the shared Diagnostics panel and cached unauthenticated `get_diagnostics` agree. `sun_mismatch` details carry `hours`, `required`, ISO `reference_date`, `direction`, `measurement_method=ground_cell_centre_excluding_self`, and `receiver_id`. Enclosing objects are addressable navigation targets for grouped receivers.
- Missing, cancelled, stale, hidden and out-of-grid evaluations never become zero measurements or passed checks. Known unavailable requirements emit `sun_evaluation` with Information severity, reason and `status=not_evaluated`. Clear mismatches/badges within 100 ms after relevant edits; keep ordinary edited heatmaps only as explicitly stale snapshots. Requirement-only changes may reclassify valid results.
- A single selected TREE shows Under this canopy: other footprint centres inside/on its recorded mature max_spread_cm/2. Membership ignores guild/layer/bed, excludes the tree and sorts by enum layer, displayed name and UUID. Missing traits are Unspecified; missing mature spread is unavailable. Rows show dated cached hours or an unavailable hint. Geometric inclusion does not establish the cause of shade.

### FR-SUN-10: Document-owned heatmap lifecycle (#428)

`CanvasScene.document_replaced` clears overlays, receiver results, diagnostics, canopy state and the checked toolbar button, cancelling pending work before item teardown. Generation/signature checks reject old queued success. Worker ownership survives until `finished`; a second launch is refused until pending signals complete. This applies to New, validated Open/Recent/Welcome/recovery/direct loads and agent New/Open. Prevalidation failure preserves the active plan and valid exposure. No project-format or version change.

### FR-SUN-12: Pitched-roof and porous-fence analytical shadow model (issue #440)

- The 2D shadow overlay, hours-of-sun heatmap, per-plant sun estimates, and 3D analysis drape consume a shared geometry-aware caster model matching 3D structural profiles.
- Ridged buildings (HOUSE, GARAGE_SHED, TOOL_SHED with gable, hip, or shed roofs) project 3D roof and wall triangles, preserving height, pitch, ridge axis, rotation, and overhang. Flat-roof buildings remain on the prism path.
- Porous fences (PathFenceStyle.WOODEN_FENCE, METAL_FENCE, CHAIN_LINK) compute angle-dependent sunlight transmittance in [0.0, 1.0] based on solar azimuth and elevation relative to the fence segment geometry.
- Casters are grouped by owner first so connected segments of a single fence do not square attenuation. Overlapping independent casters multiply transmittance (T_total = prod(T_i), occlusion = 1 - T_total). Porous shade overlapping opaque shade remains fully opaque (T = 0, occlusion = 1).
- Direct sunlight accumulates as sample minutes multiplied by transmittance.
- Per-sample transmittance arrays (sample_transmittance, float32) are retained alongside binary shade masks for progressive day sweeps, subject to MAX_SAMPLE_SHADE_BYTES = 64 MiB.
- 3D shadow drape consumes WeightedShadowRegion sequences to interpolate linear RGB vertex multipliers in a single persistent "shade" mesh.
- All 9 built-world families meet the 10% relative-area ratio (0.90 <= area_ratio <= 1.10) and <= 15 cm reach difference across 15°, 35°, and 60° solar elevations.

### FR-SUN-13: Open frames shade as frames (issue #698)

- A **pergola**, a **trellis**, a **swing**, a **hammock** and a **garden light** are open frames: the 2D shadow overlay, the hours-of-sun heatmap, the per-plant sun estimates and the 3D analysis drape cast their footprint prism weighted by the share of the sun the frame lets through, not as a solid block.
- The share is computed for the item itself and the sun of the moment — its size, its height, its rotation, the sun's elevation and azimuth — from the same members the 3D view builds (a pergola's from the one layout its 2D picture is drawn from). The prism is trimmed to the frame's own far member tip (#855), so the shade ends where the real shadow ends, not at `height / tan a` past it. It is between 0 and 1; at the default sizes a pergola lets 64–71 % of the sun through, a trellis 59–67 %, a swing 79–82 %, a hammock 57–77 %, a garden light 59–78 % (sun due south at 15°–60°; `scripts/measure_built_world_shadows.py`).
- Ground under or behind an open frame collects its minutes of sun multiplied by that share; where the shade of two frames overlaps the shares multiply, and a solid's shade stays full shade (FR-SUN-12).
- The overlay draws an open frame's shade lighter in proportion, with a soft edge of the same strength.
- A **parasol** is a raised canopy and a **greenhouse** casts its frame alone (FR-SUN-16); low furniture (tables, bench, chair, trampoline, grill, wheelbarrow, bird bath) keeps the solid prism; a string of lights casts no 2D shadow (FR-3D-LIVE-08).
- For the weighted 2D shadow of each of the five kinds the 3D model's shadow area is within 10 % at 15°, 35° and 60°.

### FR-SUN-14: The plan's north orientation (issue #663)

- **File > Set North Orientation…** stores a plan-level **`north_angle_deg`**: the direction of true north on the drawing, in degrees clockwise from plan-up (0 = up, 90 = right, 135 = down-right). The dialog offers a clickable/draggable compass and a numeric angle; a small `N` arrow on the canvas follows it. The value is additive plan metadata (`FILE_VERSION` unchanged), restored as 0 for old files and kept by a template export; **no object is rotated or moved**.
- Every solar consumer turns a compass azimuth into the scene frame **once** (`scene_azimuth = azimuth + north_angle`): the 2D shadow overlay, the hours-of-sun sampling, the plant sun-exposure diagnostics, the 3D sun, and the 3D sun path and compass. The PDF report's north arrow applies the same angle as a painter rotation. Setting 0/45/135/270 produces the expected shadow, heatmap, 3D light and report-arrow direction.
- A change is **one undo step** (`SetPlanNorthCommand`) and invalidates daily results: a heatmap computed for the old north is cleared or refused, never shown as current. The dialog and the command reject a bool, a non-number, a non-finite or a malformed value before any mutation. In a file, a **non-numeric/malformed** value is ignored and the plan opens at 0; a **non-finite number** is refused by the file validator like every other numeric (`plan_io`).

### FR-SUN-15: Hours-of-sun map legibility (issue #852)

- The map's 10 cm cells are bilinearly interpolated inside every cell (`HEATMAP_UPSAMPLE = 2` per axis) into a lossless `Format_ARGB32` image covering the grid's full extent, uploaded to a `QPixmap` (stored premultiplied by Qt) and drawn with smooth scaling (`SmoothTransformation`), so at 400 % the fill reads as a smooth colour field without 10 cm blotches or nearest-neighbor stair-step blocks. The overlay bitmap's own draw adds ~0.5 ms on the family-garden example at fit zoom.
- The contour lines of a map live in ONE device-cached layer (one blit, rebuilt by Qt on a zoom or export scale change), and the note clip is built only where a note can reach a line; the map's repaint at fit is 1.3–1.5× one with the map hidden (was 3.3–4.0×, measured 10.0 ms against 2.5 ms on family-garden; `tests/perf/test_sun_heatmap_repaint.py`).
- An hour label keeps a 1.3× clearance around its own box when its place is chosen, so a fixed-pixel label stays off an object's edge when the plan is zoomed out up to 1.3× the nominal 1100 px fit.
- The sun-mismatch badge paints a theme-contrasting backing (`core.legibility.halo_for` of the active theme's accent — light halo in light theme, dark halo in dark theme) under its warning triangle only, strictly inside its icon bounds, leaving the sun's middle transparent; the icon itself keeps the theme's accent sentinel.
- A label's place-box, not only its centre distance, decides where an hour label may stand: no two label boxes intersect and no box intersects a standing object's outline (#1008). The centre spacing alone failed on a wide plan, whose label place-box is wider than 160 cm.

### FR-SUN-16: A parasol is a raised canopy, a glasshouse is its frame, and a plant does not shade its own cell (issue #830)

- A **parasol** casts a solid slab at the canopy's own height — its lower edge to its rim (185.6–193.6 cm on the default 150 cm / 250 cm item) — not a prism from the ground. The shade lies away from the pole at a low sun; the thin pole, the cone above the rim and the finial are left out. The 3D model agrees within the truth gate: IoU 0.89 / 0.93 / 0.96 at 15° / 35° / 60°, 3D ÷ 2D area 1.06 / 1.00 / 0.96 (the prism read 0.24 / 0.41 / 0.60). On the balcony example the 21-June map mean is 6.12 h (was 4.57 h; 6.36 h with no parasol).
- A **glasshouse** casts its aluminium frame alone. The map counts hours of DIRECT sun, so glass counts as sun: a sample behind glass is sunny, while the frame's members shade through the same transmittance path as an open frame (FR-SUN-13), from the same frame triangles the 3D builder casts. 3D ÷ weighted 2D area is 1.00 at all three elevations (was 0.30 / 0.23 / 0.25). A plant inside reads the open sky minus the frame's share, never 0 h; a gabled greenhouse whose builder has no shadow-casting frame is transparent in both models. A framed glasshouse is not a soil parent spared from a plant's estimate or from the map's plant cells: its frame is between the plant and the sun.
- A **plant** does not shade the grid cells inside its own footprint, and neither does a `holds_plants` soil solid whose outline contains it: the map's cell at a plant's centre equals the plant's own estimate, on the ground and in a raised bed, so no dark dot sits under a plant (previously 0 h in a cell the estimate called 10 h). Its shadow still shades every cell outside its footprint.
- These three change existing plans' hours-of-sun maps toward more sun; the release note says so. ADR-059's addendum records the decision and the re-measured shadow-agreement table; `scripts/measure_built_world_shadows.py --check` holds the builders to it.

### FR-SUN-17: One region-seam rule for the weighted map (issue #1007)

- The weighted path paints each transmittance region on its own; a cell whose centre lies exactly on a seam is classified by the path that painted it, so it could take two regions' darker value (one 15-minute sample darker) or neither (a sunny cell inside a shade). Presence is taken from the union — the one path the solid sweep always painted — and a seam cell's value is settled by the even-odd point-in-polygon rule at its centre: the darkest region that contains the centre owns it. A regression test compares a two-region plan's map, sample by sample, with the union's one-path presence and holds a fake painter's double paint and miss to the geometric answer.

## Audit A1 data and download safety (issue #453)

- **FR-SAFETY-01**: Opening non-finite/overflowing numeric plan data refuses before
  replacing the active document; failed saves do not truncate existing plan/recovery files.
- **FR-SAFETY-02**: In-app installation requires exact release assets, permitted HTTPS
  origins/redirects, matching byte count and SHA-256; cancellation/refusal launches nothing.
- **FR-SAFETY-03**: Linux user settings have owner-only file access, preserve existing
  keys/values and fail startup clearly when protection cannot be established.
- **FR-SAFETY-04**: Thumbnail/Static Maps responses have byte/pixel limits and full
  decoding checks; failed input does not publish partial caches or replace the background.

## FR-33: Living Garden 3D (Phase 17, epic #383, ADR-048 / ADR-059)

The 3D view on Qt Quick 3D. Package L1 (#385) opens this bucket; each story appends its `FR-3D-*` entries. They reach the user since v1.30.14 (PR #484).

- **FR-3D-PLANT-01** (L1.7): Every plant with a known height is shown as the silhouette of the archetype of its 2D sprite — canopy, conifer, mound, climber, ground cover, hedge, rosette, head, grass, allium, feathery, flower or palm — in that sprite's palette. The recipe is resolved by the same rule that picks the plant's sprite on the plan, from the same inputs (the item's type, its own species string as it is, its plant category) — so a species drawn with a category sprite is built from the category's recipe, and a plant whose species was assigned from the plant database is built from the sprite the plan still draws for it; the foliage hue is within 10° of the sprite's foliage.
- **FR-3D-PLANT-02** (L1.7): A plant's model is as tall as the plan's resolved height for the plan date (± 3 %) and its widest span is its canopy diameter on that date (± 10 %); it stands on its own ground, its widest span is centred on its canopy circle, and no part of it lies more than 10 % of the canopy radius outside that circle. Height, span and centring hold by construction, for every plant: they are what the last steps of the builder's fit produce (exact to float32). The circle holds for the FOLIAGE by construction (the fit's last step: 9 %), and for the plant because foliage is its outermost part — a trunk is built within a third of the canopy radius of the plan position, which is asserted for every recipe at every proportion and is an invariant every new trunk builder must keep. A height or canopy radius outside a micrometre … 10 km is not built (the item has no solid and is reported). Scrubbing the plan date changes only the plants whose size changed. A climber trained to a pergola is the one exception: a mature vine taller than the pergola is capped at its support's top so it does not hover above the rafters (FR-3D-BUILT-13). *Not requirements but measured properties, stated with their sample in §8.29.7:* that the builders build to those numbers rather than being scaled into them (the fit's own report), and where a plant's foliage mass lies in its height.
- **FR-3D-PLANT-03** (L1.7, *issue #557*): A plant the plan gives no height — no species data, no measured size, no typed height — is shown at an **illustrative category fallback height** from one canonical table (`core/plant_height_estimate.py`: tree 400 cm, shrub 150 cm, perennial 60 cm, vegetable 50 cm; category group first, then kind), rendered as the matching plant form instead of the former neutral low marker (at most 25 cm, no shadow). The fallback is explicitly **estimated**: the plan keeps height unknown (nothing is written to species data, measurements or the saved file), the transient record carries it separately (`estimated_height_cm`), viewing 3D adds no undo step, and the UI labels the dimension as estimated. Estimated geometry may cast a decorative 3D shadow, but the analytical 2D sun/shade model keeps treating the height as unknown. Typing a height or assigning a species replaces the estimate immediately.
- **FR-3D-PLANT-04** (L1.7): v0 makes no seasonal claim: no fruit, flowers or flower heads, and no bare crowns. Each plant has at most 2,000 triangles, and two plants of the same species and size are not identical.
- **FR-3D-PLANT-05** (#949): A **palm**'s trunk is as tall as the plant needs. A palm at or below 160 cm, or one whose canopy diameter is at least 1.5 times its height, is a **dwarf or clumping** form: its ascending fronds rise almost from the ground (trunk share 0.08 of the height, half the trunk rings, three more fronds, gentler lean, and grounded base at `z = 0` across all LODs). A taller palm keeps the measured tall-trunk form (trunk share at least 0.64). The same builder serves both; the species' height and spread choose the form.
- **FR-3D-PLANT-06** (#960): A **Scots pine** is an umbrella, not a spruce cone: its crown starts above half its height (trunk share 0.55), stays broad to 80 % of the crown and flattens at the top (taper 0.30, droop 0.15). Its needle is recorded at 6 cm with width ratio 0.18 (the crown-area budget may lengthen it to keep the crown covered, but it stays narrow) and the spray covers each branch to its tip while the wooden branch stops at 85 %, so no bare brown spoke shows outside the spray. The rule is the named crown shape `umbrella` (`core/plant_art/traits3d.py`), built by `plant_forge/woody.py`; every other conifer keeps its tiered or conical crown.
- **FR-3D-PLANT-07** (#941): The autumn tint of a crown is a **two-anchor ramp**, not one multiplier per channel. `PhenologyState` carries the summer palette's dark (`b0`) and light (`t1`) anchors and the autumn palette's, all linear (`luma(dark) < luma(light)` for every palette); the foliage shaders map each leaf's position on the summer ramp onto the autumn ramp (`uAutumn`, `uSummerDark/Light`, `uAutumnDark/Light`), so dark and light leaves both arrive cleanly on the autumn palette instead of olive and salmon. Falling leaves (`scene3d/particles.py`) apply the same two-anchor ramp via `phenology.map_autumn_leaves` (#941, #895), and the shader's `uTint` carries the snow dust only (`foliage_snow_tint_linear`). The two-anchor ramp is pinned by `tests/unit/test_phenology.py` (`test_the_autumn_ramp_uses_the_palette_s_own_two_anchors`, `test_the_autumn_multiplier_is_not_applied_twice`), `tests/unit/test_scene3d_particles.py`, and `tests/ui/test_quick3d_host.py::test_the_plant_season_payload_keeps_the_autumn_hue_out_of_the_multiplier`.
- **FR-3D-PLANT-08** (#960): A **Japanese maple**'s 2D and 3D leaves are small: its baked leaf scale is 0.45 (was 0.65). The change is in `core/plant_art/recipes.py` and the regenerated sprite; the 3D build reads the same recipe. The canopy's tip weight stays #994's green-sprite constant 0.43 (`FOLIAGE_TIP_WEIGHT`); the red-leaved maple is excluded from that sample, so this smaller-leaf change does not move it.

Acceptance (L1.7): `tests/unit/test_plant_art.py` (one table, one rule — also with sprite files missing), `tests/unit/test_scene3d_plants.py` (every recipe × every proportion step, and × six real sizes × five ids; the fit's guarantees also on hostile input to the fit itself; hue against the rendered sprites; clones over twelve ids; placeholder; the shape cache, also at its cap), `tests/integration/test_scene3d_plants.py` (§8.10 — a planted garden at two dates through the pipeline; every gallery plant and every species string drawn and built from the same sprite), `tests/perf/test_scene3d_plants_budget.py` (both bench plans: a first build, a daily scrub tick warm and cold).

The workspace (L1.3, ADR-060). Since L1.9 the plan area of every main window — no switch; View → "3D View" shows its 3D pane (FR-SUN-06).

- **FR-3D-WS-01** (L1.3): The plan area of the main window has three modes — **Plan** (the plan alone, as before), **3D** (the garden in 3D) and **Split** (both, side by side, with a divider the user can drag; neither side can be dragged shut). They are switched with a button row on the view, with View → Workspace, or with Alt+1 / Alt+2 / Alt+3. The Split position is remembered between sessions (kept the moment Split is left). The selection is kept in every mode — in 3D mode the ring and the info card show it (FR-3D-SELECT-01, L1.8).
- **FR-3D-WS-02** (L1.3): Nothing of 3D is started before the user first asks for it; a session that never opens 3D pays nothing for it. The first switch shows "Building the 3D view…" before the garden is built.
- **FR-3D-WS-03** (L1.3): While 3D is visible, every edit of the plan — draw, move, resize, rotate, recolour, delete, undo, redo, a typed height, a layer shown / hidden / locked, arrange, group, paste, duplicate, an agent's write, a value typed into the Properties panel — appears in 3D without a rebuild of the scene and without a step by the user. On the reference plan of about 100 objects an edit is in a finished 3D frame within 50 ms (95th percentile, measured: 21 ms). What only REPAINTS the plan — a hover, a selection, a tool's preview under the mouse, the sun's shadows while the time moves or "Animate" runs — costs 3D nothing: a preview mouse move costs the same in Split as in Plan.
- **FR-3D-WS-04** (L1.3): While 3D is hidden (Plan mode, another tab, a minimised window) it does no work; when it is shown again it catches up in one step.
- **FR-3D-WS-05** (L1.3): The 3D view follows the sun toolbar: a time of day moves the light at once; a date regrows the dated plants.
- **FR-3D-WS-06** (L1.3): The user moves the 3D camera — drag to pan, right-drag to orbit, wheel or both buttons to zoom, arrow keys, Alt+arrows, PageUp / PageDown — and it glides to a stop. **Editing the plan never moves it.** Only the user, "Reset 3D View" (Home), the first open and a new or opened plan change the view. The camera cannot go below the ground or lose the plan.
- **FR-3D-WS-07** (L1.3): If 3D did not start properly the last time (the graphics driver ended the program), the next session shows 3D in a **compatibility mode** (software rendering), says so, and offers "Try Hardware Next Time". If the graphics device cannot be used at all, the 3D pane says so and offers compatibility mode for the next start. If 3D did not start in compatibility mode either, it is switched off and the pane says so. In every one of these states "Try Hardware Next Time" is on screen while compatibility mode is on. The rest of the application is never affected.
- **FR-3D-WS-08** (L1.3): An object that cannot be shown in 3D (for example an outline too large to build) is never silently missing: the 3D pane shows how many objects are not shown, and a list names each with the reason and selects it on the plan when chosen (at most 200 entries, then how many more). Fixing the object clears its entry. Every notice of the 3D pane is shown whole, also in a narrow pane (Split in a 1366 px window), in every language.
- **FR-3D-WS-09** (L1.3): The application's shortcuts keep working while the 3D view has the keyboard (Ctrl+Z undoes).
- **FR-3D-WS-10** (L1.3): The fullscreen preview hides the workspace's controls with the rest of the interface.
- **FR-3D-WS-11** (L1.3): A new, opened or recovered plan replaces the garden in 3D and is framed once. Since #888 the framing FILLS the view with the plan — as close as keeps 97 % of the plan's ground in the picture, the corners at its sides cut (a 16:9 view shows the plan on 39-65 % of the picture on every bundled example, 7-35 % before) — and "Reset 3D View" returns to it; a stored tour's orbit still shows the whole plan. A plan that could NOT be opened (a damaged file, a recent file that was moved, an agent's `open_plan` on a bad file) changes nothing: the 3D view, its camera and the open plan's hours-of-sun map stay as they were (FR-SUN-10 is the requirement for the map itself).
- **FR-3D-WS-12** (L1.9): The workspace is part of every main window — no setting, menu entry or environment variable turns it off — and starting the app costs nothing of the 3D engine: Qt Quick 3D is loaded the first time 3D or Split is chosen, never at start-up (measured: no engine module after starting, opening a plan and closing without 3D). The safety net for a graphics device that fails is FR-3D-WS-07's compatibility mode, not a switch; the app always starts in Plan mode.
- **FR-3D-WS-13** (L1.9): View → "3D View" (where the Qt 3D window used to open, with its icon) shows the 3D pane: from Plan mode it switches to Split, in 3D or Split mode it changes nothing; no separate window exists. Help → Keyboard Shortcuts lists Alt+1 / Alt+2 / Alt+3, the 3D camera's mouse and keys, Home, a click that selects, and walk mode's keys. Preferences → 3D View is offered in every main window.
- **FR-3D-WS-14** (L1.9, #531): While the plan date keeps changing — an arrow key held in the date field steps it about 30 times a second — the 3D view regrows its dated plants at most twice a second: the first date at once, the last one when the half second is over, and never the day before the last. The light follows every step at once. A minute of a held key regrows a fraction of the plants it regrew before (measured in §8.29.9).
- **FR-3D-SELECT-01** (L1.8): There is one selection, and the plan and the 3D view show the same one. An item selected on the plan is marked in 3D by a thin ring in the plan's selection colour round its footprint — round every outline of it, the holes of a shape included — where it stands (a plant on a raised bed: at the bed's soil). The ring has the same width on screen from every distance, is visible from every side and through whatever stands in front of it, and follows the item when it is moved. In 3D-only mode the selection stays: the ring and the info card show it, so Delete or Cut act on what is shown.
- **FR-3D-SELECT-02** (L1.8): A click in the 3D view selects what a click on the plan would: a click on an item selects it alone; Ctrl+click or Shift+click adds it to the selection or takes it out; a click on the ground or the sky clears the selection. A drag — moving the camera — never selects. The properties panel and the status bar follow as after a click on the plan, and a selection is not an undo step.
- **FR-3D-SELECT-03** (L1.8): Layers are respected: an item on a locked layer cannot be selected from 3D — the click goes through it to what lies behind, as it does on the plan (with nothing selectable behind it, a plain or Shift click clears the selection and a Ctrl click keeps it, as on the plan) — and an item on a hidden layer is not shown and cannot be hit. A click on a member of a group selects the group, and every member is ringed.
- **FR-3D-SELECT-04** (L1.8): Selecting never changes the 3D view itself: the picture does not move, jump or change its size when something is selected or the selection is cleared.
- **FR-3D-SELECT-05** (L1.8): While exactly one item is selected, an info card below the 3D view says what 3D shows of it: its name and type; for a plant its common and scientific name, its height and canopy diameter on the plan date — the numbers its 3D model was built from — and the bed it stands on; for a built item its height and its size, diameter, length or area. A plant the plan gives no height says "not known". An item that has no 3D model says why. Lengths are shown in the units of the rest of the application. "Show in Plan" centres the plan on the item (from 3D mode it switches to Split). With no item or several selected the card's place shows a hint instead. Text from a plan file is always shown as plain text.
- **FR-3D-WALK-01** (L1.8): "Walk" in the 3D pane puts the user into the garden at eye height, where the 3D view was looking, facing the way it looked — on the nearest free ground if that spot is inside a building. W A S D or the arrow keys walk (140 cm/s; twice that with Shift), dragging the mouse looks around, Escape or the "Walk" button leaves. "Walk" gives the 3D view the keyboard, and leaving gives it back. While walking, W A S D, the arrow keys, Shift and Escape belong to the walker — no shortcut of the application fires for them (S does not toggle Snap to Grid) — and every other key, and every key with Ctrl or Alt (Ctrl+Z undoes), works as everywhere else. Eye height is chosen from three presets in the Walk button's menu: adult (165 cm), smaller adult (150 cm), child (110 cm). There is no head bob and no camera smoothing.
- **FR-3D-WALK-02** (L1.8): The walker has a body (45 cm wide) and cannot walk through the built garden: walls, fences, houses, sheds, hedges, raised beds and containers — and a greenhouse that has been given a height — stop it when they are higher than a step (25 cm) — where they are DRAWN in 3D, not at the plan's thinner line. A gap of 20 cm does not let it through; a 60 cm garden gate does. Along an obstacle it slides instead of sticking, and no corner traps it. A courtyard inside a closed wall can be walked in by whoever gets in. The plan's edge is the edge of the world. Standing against a wall never shows what is behind it. Plants other than hedges, furniture and flat surfaces do not stop the walker in this version; there are no stairs or slopes.
- **FR-3D-WALK-03** (L1.8): Walking changes nothing: not the plan, not the undo history, not the selection rules (a click still selects), and not the 3D view the user had — leaving walk mode shows exactly that view again. Hiding the 3D view while walking keeps the walker where it is; editing the plan while walking is seen at once, and a walker that something was built on is moved to free ground. The pace does not depend on the computer's frame rate.

Acceptance (L1.3): `tests/integration/test_view3d_workspace.py` (§8.10 — the workflow through the real main window; G1 in two fresh processes; a failed open on its three paths; #428 itself is FR-SUN-10's `tests/integration/test_sun_document_lifecycle.py`), `tests/integration/test_view3d_workspace_widget.py`, `tests/integration/test_view3d_sync_controller.py`, `tests/unit/test_scene3d_camera.py`, `tests/unit/test_view3d_init_guard.py`; on a real graphics device `tests/integration/test_view3d_workspace_render.py` (the app's own `main()`: edit latency, the camera rule, a clean close with 3D visible / hidden / never opened — also in the frozen build —, compatibility mode after a start that died, the memory soak, Qt WebEngine beside 3D, the 2D pan cost).

Acceptance (L1.8): `tests/integration/test_view3d_selection_walk.py` (§8.10 — the workflow through the real main window: select on the plan, click in 3D, lock the layer, walk through a 60 cm gate and against a wall), `tests/integration/test_view3d_selection_bridge.py` (the plan's own selection rules, measured with real clicks, and 3D against them), `tests/integration/test_view3d_selection_workspace.py`, `tests/integration/test_view3d_selection_controller.py`, `tests/integration/test_view3d_walk_bench.py` (20,000 steps on each bench plan), `tests/unit/test_scene3d_walk.py`, `tests/unit/test_scene3d_selection.py`, `tests/ui/test_view3d_info_card.py`, `tests/perf/test_view3d_selection_walk_budget.py`; on the real renderer (`OGP_RENDER3D=1`): `tests/integration/test_view3d_selection_render.py` — 20 of 20 picks on two plans, the ring on the footprint, real clicks and keys in the real workspace, the wall nobody looks through — on the GPU and on WARP (§8.10.12, ADR-060 addendum).

Looks, sky and motion (L1.4, ADR-059 addendum "looks, sky and the animation policy"). Part of the workspace.

- **FR-3D-LOOK-01** (L1.4): The light in the 3D view is the plan's sun: its direction comes from the plan's location, date and time and from nothing else, at every quality setting. The mood follows the sun's height without a jump — warm and long-shadowed when the sun is low, neutral at midday — at 0.5° (the height at which the plan's 2D shadows end) the sun's light goes, as in 2D, and through civil twilight down to −6° the picture fades evenly into night — no step larger than a half degree of the afternoon, the light never brightening as the sun sinks, a faint moonlight fading in. The light that holds the garden up through twilight is in the colour of the whole sky dome (the mean of its top and horizon, #895), so a sunset garden reads warm, not teal. Below −6° it is night: dim, cool, moonlit, with less than a quarter of the light of noon in the picture (measured: a tenth).
- **FR-3D-LOOK-02** (L1.4): The sky shows the sun where the plan's sun stands (within 6°; measured 0.1°). While the time slider is dragged the light, the exposure and the haze follow at once; the picture of the sky follows when the sun has moved by one degree or more and has rested for 0.3 s, and a sky stale for 1 s is built whatever the timer says, so a playing day (a step every 0.2 s) still follows the sun about once a second. Sunset (the sky's sun goes), the end of twilight (the night sky) and dawn switch at once. A sky the graphics device cannot build leaves the view with a plain sky for the session — the light and everything else still follow the sun.
- **FR-3D-LOOK-03** (L1.4): Preferences → 3D View → Quality offers **Automatic**, **Low**, **Medium**, **High** and **Ultra**. A quality setting changes what a frame costs — shadow resolution and softness, anti-aliasing, ambient occlusion, glow, reflections — and never where anything is, the camera, the light's direction or the mood. **Automatic** (the default) chooses among Low, Medium and High from the frame rate it measures while the view is animated: it steps down when the view runs under about 27 frames a second for three seconds, steps up only after ten seconds of 50 and more, does not go back for five minutes (twice as long each time it fails again, at most an hour) to a level that proved too slow — also not in the next session: where it settled and which level it had to leave, until when, are remembered between sessions — and every session holds its level ten seconds before a first step up. A view that draws nothing — hidden, the display asleep, or still because **Reduce motion** is on — is no measurement and changes nothing: reduced motion freezes the automatic choice where it is. In compatibility mode **Automatic** is **Low**.
- **FR-3D-LOOK-04** (L1.4): Foliage and grass sway in the wind only while the 3D view is visible and not in compatibility mode; hidden, nothing ticks. Preferences → 3D View → **Reduce motion** stops the wind for good: every plant stands exactly where the plan puts it. Since Phase 17 L7 (#391, Qt 6.12) the operating system's own "reduce motion" preference (Windows: Settings → Accessibility → Visual effects → Animation effects off) stops the wind too, and a change of it takes effect while the app runs; either one stops the wind, and neither switches the other off — and, as with the setting, the operating system's preference also holds **Automatic** quality where it is (FR-3D-LOOK-03: a still view is no measurement). (Qt 6.11 exposed no such preference, so until L7 the setting was the only switch.)
- **FR-3D-LOOK-05** (L1.4): In compatibility mode (software rendering) the view has no sky picture and no light from the sky — a plain sky colour and an even fill light at half the sky's strength instead — no wind (an animated view would draw continuously), and **Automatic** quality is **Low**, so that it stays responsive; the sun's direction, the shadows and the chosen quality settings are the same.
- **FR-3D-LOOK-06** (L1.4): The shadow of a solid block in the 3D view covers the ground the plan's 2D shadow covers: an overlap (intersection over union) of at least 0.85 at sun heights of 15°, 35° and 60°, at every quality setting, on a graphics card and in compatibility mode (measured: 0.92 – 0.99).
- **FR-3D-LOOK-08** (L7, #391): Preferences → 3D View → **Sky** offers **Painted** (the default) and **Atmosphere with clouds**: a physically based sky (Qt 6.12) that is bluer overhead, brightens toward the horizon and toward the sun, reddens at sunset, and shows the weather's cloud as volumetric clouds (Partly cloudy: scattered clouds in a blue sky; Overcast and Rain cover the sky, Snow nearly). The sun stands in the same place in both skies and the shadows are the same. The light on the garden is the same in every weather: the atmosphere only draws the sky, and the painted sky lights the garden under both (its own light crashed the app on Qt 6.12.0, PF-E3D-17). The atmosphere's brightness is scaled to the painted sky's light on the ground at every sun height. The horizon the haze meets is the same, and from the end of civil twilight the night is the same. Since #895 the haze band narrows toward a sun under 6°, so the glow round a low sun reaches down to the horizon (no dark band under a sunset), and a closed Overcast or Rain deck shows soft lighter and darker patches from its own cloud noise around its anchored level. The change applies at once; the first atmosphere of a session can take about a second to appear (the painted sky shows meanwhile). In compatibility mode there is no sky picture, whichever is chosen.
- **FR-3D-LOOK-07** (L1.4): At every quality setting thin repeated parts — the pickets of a fence — read as pickets, not as a moiré pattern (Low and Medium use the same 4x multisampling), and the plan's ground meets the meadow around it without a visible edge while nothing is drawn on it.
- **FR-3D-LOOK-09** (#992, Ultra): A **window pane** catches the garden and the sky. At Ultra, where the view draws screen-space reflections, an opaque glazed pane (`glass_pane` on `vcPart`) gets `vcGlass` (`built_snow.vert` + `glass.frag`, warmed in `shaderWarmer`): `MAIN()` sets `ROUGHNESS = uSsrRough` (**0.38** while SSR is visible, **0.70** otherwise), while `IBL_PROBE()` samples sky IBL at `uRough` (**0.70**, keeping the #883 Ultra SSR flicker floor). With SSR off — every other preset, the photo blur's chain, and a view that cannot draw it — both are 0.70 and the pane matches the reviewed #883 look. Metalness stays 0 and the pane's specular amount is kept; translucent greenhouse glass (`glassPart`, `NeverDepthDraw`) stays excluded from SSR. Pinned by `tests/unit/test_scene3d_materials_and_built_polish.py::TestBuiltSurfaceParameters::test_a_window_pane_gets_its_own_ssr_material`, `tests/unit/test_quick3d_qml.py` (including the static QML↔shader uniform contract) and `tests/unit/test_quick3d_packaging.py`.
- **FR-3D-LOOK-20** (#806): At night the 3D view is lit by the **plan's own moon**: where the moon stands at the plan's location, date and time (a lunar ephemeris after Meeus, *Astronomical Algorithms* ch. 47; no new dependency), turned by the plan's north angle exactly like the sun, so a plan in the southern hemisphere sees its midnight moon in the north. The moonlight follows the phase (a full moon gives the full moon's light, a half moon half of it) and fades in over the first 5° as the moon rises, so the light never jumps. While the moon is below the horizon there is no key light and the night sky alone lights the garden. A plan without a location has no moon.
- **FR-3D-LOOK-21** (#806): The night sky shows the **moon's disc** at its true place and size with its **true phase** — the lit side faces the sun below the horizon, so a waxing moon is lit on the sunset side and the terminator tilts as it does in the sky — and **stars** that turn with the sidereal time about the celestial pole at the place's latitude. A bright moon high in the sky washes out part of the stars; cloud hides the stars, and an overcast the disc. The disc and the stars come with the night; they are not drawn in the top-down view or in compatibility mode, and nothing about them lights the garden.
- **FR-3D-LOOK-22** (#806): A night is darker than the sunset before it, and seen over the garden from above (the view the 3D survey measured) the **open meadow stays under the sky's luminance** on every night, a high full moon included (at eye level it is not yet: ADR-059 addendum, #806). A new-moon night is dark but readable: a cool night-sky light keeps the garden, walls turned away from the moon and the meadow visible. From sunset into the night the light on the garden only falls.
- **FR-3D-LOOK-23** (#806): A house, garage or tool shed has **Windows: Lit at night** in the Properties panel (off by default). Switched on, its windows glow warm in the 3D view from dusk, when the garden lights come on, through the night; by day they are the same dark glass as before. The switch is one undo step, is saved with the plan (an additive key: older versions ignore it, no file-format change) and changes nothing about any other building or any plan that never used it.

Acceptance (#806, FR-3D-LOOK-20…23, ADR-059 addendum "the night of the plan's own moon"): `tests/unit/test_lunar.py` (the ephemeris against Meeus examples 47.a/48.a, three solar eclipses, a lunar eclipse and USNO phase minutes), `tests/unit/test_scene3d_night_sky.py` (the plan frame, the north angle, the southern hemisphere, the moonlight by phase and rise, the night sky's data, twilight over a real lunation), `tests/unit/test_scene3d_l4_buildings.py` (the lit panes as their own part), `tests/integration/test_windows_lit_at_night.py` (§8.10 — the Properties row, one undo step, save and load, the 3D records), and on a real graphics device `tests/integration/test_view3d_night_render.py` (the board's `--night` phase: meadow under sky, the new-moon floor, the disc's phase and lit side, the stars, the lit windows).

Acceptance (L1.4): `tests/unit/test_scene3d_look.py` (the rig against the L0 spike's, every ramp step bounded, the presets, the automatic quality on synthetic frame series, when a sky is stale), `tests/unit/test_view3d_look_settings.py`, `tests/integration/test_view3d_look_controller.py`, `tests/integration/test_view3d_looks.py` (§8.10 — a scripted day in the real main window with a recording engine: the looks handed over, the sky rebuilds, the light, a quality change that moves no camera and rebuilds nothing, hide and show), `tests/ui/test_quick3d_host.py` (the light's rotation for a sweep of suns and for the moon; a fresh sky texture per build; the wind's clock); on a real graphics device `tests/integration/test_view3d_looks_render.py` (the production Beauty Board: shadow overlap in a perspective view with cascades at every quality, the sky's sun, the horizon, night against noon, the speckle gate with its control, the software fallback, twenty sun changes without a retained sky, the wind's clock on the real render loop, the evening from 6° to −7°, the fences' aliasing against a supersampled render, the plan's edge, two minutes of wind without a growing memory).

Acceptance (L7, FR-3D-LOOK-08 and FR-3D-LOOK-04's operating-system half): `tests/integration/test_view3d_atmosphere_sky.py` (§8.10 — Preferences → 3D View → Sky in the real main window, and compatibility mode), `tests/integration/test_view3d_look_controller.py` (the model switch, the noise worker, the fallbacks, the operating system's motion preference), `tests/unit/test_scene3d_atmosphere_sky.py`, `tests/unit/test_scene3d_cloud_noise.py`, `tests/unit/test_quick3d_qml.py` (the atmosphere asks Qt for no cube, PF-E3D-17), `tests/ui/test_quick3d_host.py` (`TestSky`: the painted sky built and lighting under the atmosphere), `tests/unit/test_scene3d_weather.py` (Partly cloudy), `tests/unit/test_view3d_look_settings.py`; on a real graphics device `tests/integration/test_view3d_looks_render.py` (every board gate on both skies, the painted night kept, the atmosphere on a live host against a fresh host per sun, a sky rebuilt after its predecessors are deleted) and `tests/integration/test_living_garden_render.py` (the weather's gates on both skies); the frozen self-test's point 8.

- **FR-3D-GROUND-01** (L1.5): Every flat surface of the plan — lawn, terrace, driveway, path, in-ground bed, flat furniture, any item without a 3D solid except a plant — is shown on the 3D ground as the plan paints it: the same fill texture and tint anchored the same way, the same outline pen, the same path or fence style, the same furniture sprite, in the plan's stacking order, north up. Measured against the plan's own full-detail render of the same items: the mean difference per channel is at most 6 of 255 for each of the 24 fill textures, tinted and untinted, turned and not (measured: 0 not turned, ≤ 0.0002 turned). A plant is never painted on the ground.
- **FR-3D-GROUND-02** (L1.5): An item that has a 3D solid is not painted; under it the ground shows whatever flat surface was drawn there, else meadow. Plan ground no item covers is meadow in the colour of the ground around the plan. Since #798 the meadow round the plan and — by the look's switch `OPEN_GROUND_GRASS`, on by default — the plan ground no item covers are one grass surface (the plan's own GRASS texture with a slow variation, its mean the meadow's colour), so the plan's edge shows no step; in the top-down truth view the meadow stays its flat colour. From the whole-plan framing (`camera.frame_pose`, the app's opening view until #888) at most 20 % of the picture is flat green on every bundled example (measured 0.0–13.7 % at 1280 × 720, against 73–80 % before); the far meadow does not shimmer in a camera move and the grass's repeat does not show (`tests/integration/test_meadow_render.py`).
- **FR-3D-GROUND-03** (L1.5): Editing the plan never disturbs the 2D view: baking the ground changes no selection, hides no item and does not touch the scene. One small edit — an item of up to 3 m moved by up to 2 m — re-paints at most four ground tiles. On the two bench plans, an edit of up to two tiles takes at most 10 ms in the median, in one pass; an edit of more than two tiles is held to a median of 20 ms in at most two passes (owner decision on #615, 2026-10-29). Readings are in ADR-065; the gate is `tests/integration/test_scene3d_ground_bake.py::TestOneSmallEdit`. A longer move re-paints the tiles of the old and of the new place, up to eight. After any sequence of edits the ground equals one baked from scratch, bit for bit.
- **FR-3D-GROUND-04** (L1.5): A flat item whose outline is too large to be built as a solid (a path of thousands of points, a traced lawn) is still on the ground exactly as drawn. An outline above 16,384 vertices is on neither. No item of a plan file — however long, large or numerous — makes the ground hold or count more than a stated bound per ground tile. Where a bound cuts something off, what is lost is stated and the tile is reported (`GroundBaker.capped`) rather than silently incomplete: a 5 m tile shows at most 256 surfaces, and one that holds more loses its SMALLEST — those whose painted box overlaps the least of the tile, the lower of two equals first — never a large one: a lawn under any number of pavers stays on the ground wherever its edge runs, and what is missing are the smallest pavers (measured against the plan's own render for a lawn 10 cm inside the plan's edge under 2,000 pavers: no lawn pixel bare; the pavers of 145 of 400 places missing). What the ranking does not know is a shape: a thin diagonal line counts as large, and a small surface on top of 256 larger ones is among those left out. Beyond 16,384 style elements or 32,768 dashes in a tile the rest is left out or drawn solid.
- **FR-3D-GROUND-05** (L1.5): The ground shows no seam between its tiles (measured luma spread across every tile border ≤ 0.7 of 255), a re-baked tile shows its new picture whichever tiles were re-baked before or after it, and the ground's memory does not grow with re-bakes: per tile one texture is held, plus the one it replaced until the next frame is shown. Measured for twenty full re-bakes of a 16 MB ground in the two cells the development machine offers: a software-rasteriser window that presents its frames (WARP, 40 frames presented in the twenty cycles: −0.02 to +0.03 MB a cycle, where keeping every replaced texture reads +32 MB) and a hardware-adapter window that presented NO frame (RTX 4070, 0 frames presented: −0.10 to +0.01 MB a cycle) — in which nothing is rendered, so that cell shows only that re-baking does not grow the process side. A hardware window that presents its frames is not automated; it is an item of the story's manual checklist (watch the process's commit size while dragging a lawn with the display on). *Known limit:* repeatedly taking a still frame from a live 3D view (`grab()`) whose window presents nothing grows a Direct3D 11 process by what each frame uploaded, until the view is closed; a screenshot is therefore taken through the offscreen path.
- **FR-3D-GROUND-06** (L1.5): Baking the ground never holds the application for a whole plan: one pass paints for at most 10 ms plus the one ground tile it is in — and one tile more when an edit arrives while older tiles are still waiting, so that a drag cannot starve them — and the tiles it has not reached keep their older picture (bare ground when a plan is first opened) until a later pass paints them, nearest to the last edit first. A ground tile that cannot be painted at all (no memory for its image) keeps its older picture, takes no other tile with it and is tried again with the next edit. Once no work is pending the ground is exactly the ground of one complete bake. Since #475 a pass also stops inside a tile: it paints a tile in slices — a record, or a band of rows of an expensive record — resumes a half-painted tile in the next pass and shows a tile only when it is finished, so a pass costs the 10 ms budget plus ONE slice (measured: 41 ms for the longest pass under one comb-shaped polygon of 16,384 vertices that took 1.86 s as one pass before; later passes 13 to 16 ms). Lines up to a pixel wide and dashed lines and outlines that cross a tile border are painted as the canvas paints them, pixel for pixel, up to a record box of 4 megapixels.

- **FR-3D-GROUND-07** (L1.5): The 3D view paints the plan's ground while the user works: an edit appears on the ground in the pass that applies it, and the tiles a time budget left are painted in passes of their own — each takes no reading of the whole plan — while the view is visible; a hidden view does no ground work and goes on when it is shown again. A new or opened plan never shows the previous plan's ground: a piece of the new ground not yet painted is bare meadow.
- **FR-3D-GROUND-08** (L1.5): What the 3D ground cannot show is reported, not hidden: an object whose paint on the ground failed is named in the list ("it could not be painted completely on the 3D ground") — it is shown, cut off, so the strip does not count it among the objects not shown in 3D — and the list opens with a note when the ground could not be finished (it is tried again with the next change), when places of the ground hold more surfaces than it can show (the smallest are left out), when pieces of it could not be painted (they show an older picture), or when the ground could not be painted at all; in each of these cases the strip says that the 3D ground does not show all of the plan. A ground that keeps failing never keeps the application busy: it is tried again with the next change of the plan. In the user's language (English, German, Spanish, Russian,
French).

- **FR-3D-GROUND-09** (#943): A **lawn** and the meadow around the plan follow the plan date's grass colour. One sRGB multiplier from `core/phenology.py` (`seasonal_ground_tint`, keyframed through the year, six months later in the Southern Hemisphere, quantised by default on a shared 4-day seasonal grid `LAWN_TINT_STEP_DAYS` so year playback avoids daily tile re-bakes while keeping lawn and meadow identical; while a date key is held or a year animation plays, the lawns and the meadow keep the colour of the date they last showed and take the plan date's when the date has rested 0.8 s or after 10 s, ADR-069 addendum 2; a recorded tour never holds) scales a grass lawn's fill — and therefore its ground picture and its 3D blades —, after which the 3D view tones it as turf (#888: 82 % of its chroma around its own luminance, hue kept; the meadow and the plan's open ground take the same tone in `ground.frag`, an undated snapshot keeps the canvas's fill) — and is applied in sRGB before `groundLinear()` on uncovered ground in `ground.frag` across every surface mode (Low, Medium, High, Ultra, compatibility, `openGroundGrass=false`), keeping lawn and meadow seamless; MOSS lawns stay evergreen, and paths, terraces or other covered surfaces keep their own colour. Winter is paler and browner, spring fresh, late summer slightly dry, and summer proper is exactly the colour every earlier board measured (1, 1, 1). The snapshot takes the plan's latitude (`snapshot_records(..., latitude_deg=)`, wired by `sync_controller`), `Workspace.location_changed` refreshes baked lawns on a hemisphere flip, and `offscreen.render_records` sets `meadowSeason` when `plant_date` is provided.

Acceptance (L1.5): `tests/integration/test_scene3d_ground_bake.py` (§8.10 — parity per pattern, shape, path style, sprite and pen; north-up on `bench_small.ogp`; the live scene spied on; one small edit on both bench plans; an edit session against a from-scratch bake; stacking; refused outlines; the hostile corpus by counts), `tests/unit/test_scene3d_ground.py`, `tests/unit/test_path_style_paint.py`, `tests/ui/test_quick3d_ground_tiles.py`, `tests/unit/test_quick3d_ground_tiles.py`, `tests/integration/test_scene3d_ground_rules.py` (a tile loses its smallest records — four lawns under 255, 256 and 2,000 pavers, and a real scene against the canvas; the time budget with a clock the test owns, the backlog under an edit a pass; a tile that cannot be painted; a painter that raises; the tip of a mitred hairpin); render tier `tests/integration/test_scene3d_ground_render.py` (the engine shows the bake north up; no seam; a re-textured tile keeps its picture; a ground that arrives over several passes; the keep-alive rule in objects and — unconditionally — in memory). The 2D defects the bake found are pinned in the 2D suites: `tests/integration/test_item_style_in_step.py`, `tests/integration/test_item_roundtrip_matrix.py`, `tests/integration/test_polyline_style_paint.py` — and the class behind them by a teardown fixture over every integration test (`tests/integration/conftest.py`, §8.10.10). Wired into the workspace (FR-3D-GROUND-07, -08): `tests/integration/test_scene3d_ground_wiring.py`; the frozen `--selftest` bakes a lawn (`tests/unit/test_quick3d_selftest.py`).

Acceptance (L1.9): `tests/integration/test_view3d_workspace.py` (no switch is read and the workspace is always there; View → "3D View" shows Split and reaches no window; the Keyboard Shortcuts dialog lists every mode action's real shortcut and the 3D keys; G1 — no engine module after starting, opening a plan and closing, in a fresh process), `tests/integration/test_view3d_sync_controller.py` (date playback: a burst of dates regrows at once and once more on its last day, deterministic; hidden, it is one catch-up; and, wall clock, a held key for two seconds against its control without the interval), `tests/integration/test_view3d_looks.py` (Preferences → 3D View in every window); on a real graphics device `tests/integration/test_view3d_default_render.py` (the start without an engine module, the first 3D click within 10 s, held-date playback against the behaviour before L1.9). FR-SUN-06 / 07 / 08 clause by clause against these requirements: the parity table of §8.29.9.

Analyze in 3D (L2, #386, ADR-063). One "Analyze" menu in the 3D pane's strip.

- **FR-3D-ANALYZE-01** (L2.1): The 3D ground can show the plan's own 2D sun analysis — **"2D Shadows on the Ground"** lays the shadows the plan's sun study draws on the canvas (the same shapes, cut at the plan's edge as the canvas cuts them, tinted like its shadow colour; the whole plan at night), following every move of the sun at once — they only ever DARKEN what they cover, in every light from noon to night; **"Hours of Sun on the Ground"** lays the hours-of-sun map the canvas shows (the same cells in the canvas's colour ramp, laid over the lit ground, south at the south edge; through the 3D tone curve an opaque cell shows its legend colour, and decking under it reads near the canvas's own composite rather than lavender, #808) and switches the shared Hours of Sun on, so the toolbar shows it on too; the 3D ground follows the shared Hours of Sun both ways — switched on in the toolbar, the map replaces what lay on the 3D ground (a 3D view opened while it is on shows it at once), and switched off (in the toolbar, or by opening another plan), what lay on the 3D ground before comes back (the 2D shadows, or nothing). **"Nothing on the Ground"** removes it. The 3D view's own shadows stay as they are: illustrative; the drape is the analysis. What stands on the ground hides the drape under it.
- **FR-3D-ANALYZE-02** (L2.1): With the hours of sun on the ground, a click on the ground (not on an object) reads the map where the click meets the ground: the place below the 3D view says how many hours of direct sun that spot gets on the map's date and its band (full sun, partial sun, partial shade, full shade — the glossary's thresholds), and a pin marks the spot. Without a computed map, or outside it, it says so; while the plan has changed since the map was computed, it says the hours of sun are being updated and reads the spot again when the new map is ready (or says that it could not be computed). Choosing another drape removes the pin. The click takes the one picture a click always takes and changes nothing in the plan or its history.
- **FR-3D-ANALYZE-03** (L2.2): **"Sun Path and Compass"** draws where the sun goes on the plan date, on 21 June, on 21 December and on 20 March of the plan's year — four arcs on a dome over the garden, from the plan's location and the sun's own position (no chosen angle), with a bead on every whole hour of the plan date and the sun itself where it stands at the toolbar's time; the arcs keep the legend's colours in every light — and a compass rose on the ground around the garden with the four cardinal letters in the user's language and a north arrow. A legend below the strip names the arcs — and, when the plan date's arc lies on one of them (its solar noon within half a degree, within days of a solstice), says so ("21 June — same path as the plan date"); without a garden location it says that one is needed for the arcs.
- **FR-3D-ANALYZE-04** (L2.2): **"Sweep the Day"** plays the plan date from sunrise to sunset (ten minutes of sun every tenth of a second), moving the shared time — the toolbar, the 2D shadows and the 3D light follow — and the hours-of-sun map on the 3D ground fills up as the day passes; at sunset it is the whole map and the time goes back to where it was — also when it is stopped, when the date changes or the 3D view closes; a time the user sets during the sweep ends it and stays. Without a location, or on a day without sun, it says so and does not start. A sweep takes no picture of the 3D view.
- **FR-3D-ANALYZE-05** (L2.3): For a plant, the info card also says where its height comes from (grown to the plan date, as measured, the species' maximum, set on the object, estimated …), how far along its growth it is (only for a plant that grows with the plan date), the hours of direct sun the Hours of Sun run measured for it with their band, and its windows for sowing indoors, sowing outdoors and harvest in the plan's year (from the plan's last spring frost, the same dates the task list uses). A built object's height also names its source.
- **FR-3D-ANALYZE-06** (L2.3): **"+1 Year"**, **"+3 Years"** and **"+10 Years"** move the shared plan date forward (29 February moves to 1 March in a year without one; the date range of the app bounds it) and then show a before/after of the 3D view in its place: the garden before the jump on the left of a divider the user drags (or moves with the arrow keys), after it on the right, each side named by its date; "Back to 3D View" or Escape closes it. "Back to <date>" returns to the date before the first jump. The comparison takes exactly two pictures of the 3D view; a jump never edits the plan.
- **FR-3D-ANALYZE-07** (L2.4): **"Cutaway"** takes the roofs off every building (a building added while it is on has none either; the inside of its walls shows) and, while something is selected — a bed or a path drawn on the ground included — lets every object that stands between the eye and the selection fade to a fine screen of itself, so the selection is seen; a faded object or a removed roof cannot be clicked (the click reaches what is behind it). Shadows stay as they are: a removed roof and a faded object still shade the ground. It follows the camera once it comes to rest, the selection and every edit; turning it off restores everything. Nothing in the plan changes.
- **FR-3D-ANALYZE-08** (L2): While the 3D pane is hidden the analysis does no work; when it is shown again it shows everything at once. A new or opened plan drops the probe, a sweep in progress and the way back of a growth jump, and keeps the user's other choices in the menu (the hours of sun follow the shared switch, FR-3D-ANALYZE-01). The strip's controls move onto a second line in a pane too narrow for one, so every control and notice is shown whole in every language.

Acceptance (L2): `tests/integration/test_view3d_analysis.py` (§8.10 — the workflow with the real 2D shadow overlay and the real heatmap worker beside the workspace: each drape against the 2D side's own polygons and map, the probe's ground point against the camera's own target, the sweep step by step to the whole map, the card's facts, two pictures per jump, 29 February, Cutaway's fades, hidden and shown, a new document), `tests/unit/test_scene3d_drape.py`, `tests/unit/test_scene3d_sun_path.py` (the noon point IS `solar_position` at the day's highest sun), `tests/unit/test_scene3d_xray.py`, `tests/unit/test_plant_card_facts.py`, `tests/ui/test_view3d_analysis_host.py` (no analysis change creates or destroys an engine object), on a real graphics device `tests/integration/test_view3d_analysis_render.py` (GPU, WARP, OpenGL: the shadows darken in every mood, faded and cut parts keep their shadows) and the frozen `--selftest` (the overlay and the screen-door shaders compiled from the bundle and judged).

Plant Forge: procedural species models, LODs and phenology (L3, #387, ADR-064).

- **FR-3D-FORGE-01:** All 126 sprite recipes (111 species and 15 categories)
  have procedural 3D models in 13 archetypes, using shared art traits and no
  external models. Known heights remain within 3% and crown spread within 10%;
  winter structural wood retains ground contact and recorded height. A bulb
  (tulip, daffodil, crocus, iris, lily) reaches its height with its flower: out of
  bloom, inside its leaf window, it stands as its strap leaves, at about 40-60% of
  that height (#940); outside the window only its neck remains. Three spring bulbs -
  crocus and daffodil from February, tulip from March - keep
  leaves only to early summer and are gone after it, their leaf window fading in
  and out over 14 days (#963); the other `grass`/`allium` recipes stay evergreen.
- **FR-3D-FORGE-02:** Total triangle caps are 25,000/6,000/800 at distance LODs
  up to 18 m / up to 45 m / beyond 45 m. A 256-entry, 64 MiB LRU bounds mesh
  storage. The cache keys its meshes by 2% geometric size buckets and stretches a
  hit to the exact height and the exact scale (the post-fit pin keeps the spread
  within 1.04 of the diameter), so a tree that grows a little every day
  keeps one shape through a bucket instead of being re-forged and re-randomised
  every day (#973); a bucket builds the same mesh for every size inside it.
- **FR-3D-FORGE-03:** Initial silhouettes precede background synthesis. Once a
  plant is forged, a live regrowth pass never downgrades it back to a v0
  silhouette (`ForgeWorker.prepare_for_sync` stretches a warm 2% bucket hit in
  place, stretches the last forged mesh on a cold bucket miss while the background
  worker builds the new bucket, and forges a dated plant that first crosses its
  planting date into an already-forged scene directly; #995). Camera
  movement updates LOD without an edit, with a one-sided hold band (#808): the
  view's camera takes the finer level at 18 m / 45 m and gives it up only beyond
  19.8 m / 49.5 m (`lod.LOD_HOLD_BAND` 0.10), so a camera moving to and fro across
  a threshold swaps the mesh once, not on every move; an agent's picture and a
  tour's flight keep the exact thresholds. Stale document/geometry completions are
  refused. Recovery restores progressive upgrades.
- **FR-3D-FORGE-04:** Climbers prefer their trellis parent, then a structure
  within 50 cm of the canopy edge, then a three-pole bamboo tripod.
- **FR-3D-FORGE-05:** Separate flower, fruit/pod and tuber geometry permits
  independent bloom and ripeness. Recorded harvest windows follow the shared
  day-level task calendar and the plan's local frost dates; a perennial's fruit
  shows only inside its fruit months (#940). Flowers are counted by the crown's
  surface and show from every side. Each fruit carries its own phase, so a crop
  ripens one fruit at a time across the window (ripeness 0.55 to 1) rather than
  every apple appearing on its first day (#973); pods carry a phase as well. A
  plant's flowers take at most its archetype's share of its own wood and foliage
  triangles (1.0 for every archetype but a climber's 0.8),
  at least 640 at LOD0 and 240 at LOD1, never more than 0.4 of the LOD's budget; a
  blossom tree that flowers before its leaves may take 0.55 (#972, #974).
- **FR-3D-FORGE-06:** Existing Models respond to seasonal date changes through
  shader/material values. Deciduous leaves and their shadows disappear in
  winter, evergreens retain foliage; illustrative seasons shift in the southern
  hemisphere. Plant existence stays on the shared lifetime rule. Bloom opens over
  the first ten days of its window and fades over the last ten, flower by flower;
  a hardy plant flowers before the last frost, a tender one waits for it and opens
  over the ten days after the last frost and fades over the ten before the first,
  never outside the frost-free season (#971); flowers opening or fading, and fruit
  ripening, sway with the plant (#971). Magnolia, forsythia, peach, plum and cherry
  carry few leaves until their bloom ends (#940) - by the owner's decision a blossom
  tree in bloom reads as a flower cloud, a little exaggerated on purpose: leaf shares
  in bloom 0.06 / 0.05 / 0.07 / 0.08 / 0.10, the three fruit trees' blossom covers
  0.45 of the crown's surface and half of it stands on the crown's shell (#974). Apple
  and pear flower among half their leaves (#974).
  Beyond 45 m a flowering or fruit-bearing plant (a flower or fruit other than a pod)
  keeps a sparse far representation of
  its crop - large patches of the blossom or fruit colour inside its LOD2 budget
  and its own height and reach - so a blossoming orchard or a ripening berry row
  does not lose its crop at distance (#948). The 64-triangle LOD2 reserve is paid
  only by a canopy that has a far crop; a leaf-only canopy keeps its full foliage.
  Pods and root crowns have no far cue (their green or underground colour does not
  read at 45 m) and keep their LOD2 behaviour.
- **FR-3D-FORGE-07:** The canopy's foliage tip weight is measured over the
  green-leaved canopy sprites only. A red- or purple-leaved canopy sprite is not
  part of that measurement and cannot move it (it uses the same canopy weight, so a
  new colour form cannot re-tint the green crowns) (#969). The 40 golden tree meshes
  pin the resulting colours.
- **FR-3D-FORGE-08:** Flowers read as flowers from 3 m (#974): a one-triangle-a-petal
  flower (a fruit tree's spur, a berry shrub's, any flower up to 2.5 cm radius) shades
  as one gently domed disc; a forsythia's flowers hang on thin (0.12 cm) young olive
  shoots; a lilac's, rhododendron's, hydrangea's, viburnum's and pelargonium's clusters
  stand in the crown's top half - a lilac's an upright panicle about twice as tall as
  wide, the others domed trusses; a magnolia's flower is a goblet of in-curled,
  spoon-shaped tepals. What a plant part's uvs carry is stated once
  (`core.scene3d.mesh.UV_CONTRACT`, #971).

Acceptance: `tests/integration/test_plant_forge.py`,
`tests/integration/test_plant_forge_workspace.py`,
`tests/integration/test_plant_forge_flower_budget.py`,
`tests/integration/test_plant_forge_calendar.py`, `tests/unit/test_plant_forge_review.py`,
`tests/unit/test_plant_forge_l31.py` through `test_plant_forge_l34.py`,
`tests/unit/test_phenology.py`, `tests/unit/test_plant_art.py`,
`tests/unit/test_object_sprite_conformance.py` and the 40 golden tree references.
The production Beauty Board, actual engine seasonal checks and owner acceptance
complete the evidence.

The built world complete (L4, #388, ADR-065).

- **FR-3D-BUILT-01** (L4.4): Every furniture, play, utility and structure object
  (24 kinds: rectangular and round table, picnic table, chair, bench, lounger,
  parasol, barbecue grill, fire pit, planter pot, sandbox, trampoline, hot tub,
  swing, hammock, compost bin, cold frame, rain barrel, water tap, wheelbarrow,
  bird bath, pergola, trellis, greenhouse) is shown in 3D as a model of the thing,
  in the colours of its
  2D sprite and turned as its sprite is, no longer as a picture on the ground. Its
  top is its height on the plan; nothing of it reaches more than 10 cm past its
  footprint. Every object has a default height, shown and editable in its
  **Object height** field, and casts its shadow in 2D and 3D: also the parasol
  (250 cm), fire pit (30), planter pot (50), cold frame (45), rain barrel (100),
  water tap (80), swing (220), hammock (110) and pergola (250), which had none
  before L4's owner passes. In 2D an open frame (pergola, trellis, swing, hammock,
  garden light) shades its footprint prism in part: it is weighted by its transmittance
  since #698 (FR-SUN-13), as a picket, metal or chain-link fence is since #440; a parasol
  shades a raised canopy slab at its own height and a greenhouse its frame alone
  (#830, FR-SUN-16); a string of lights casts none, FR-3D-LIVE-08). A house is drawn in 2D in the terracotta of its 3D roof
  tiles; its 3D walls are sandstone, whatever the house's 2D colour (a house
  recoloured in 2D before L4 no longer shows that colour on its walls).
- **FR-3D-BUILT-01a** (#769, parametric pergola): A **Pergola** is drawn as a
  scalable rectangle and painted and built from ONE layout
  (`core/pergola.py`): four posts carrying a perimeter of four beams, nine
  rafters across the depth and five purlins on top. The purlins' top is the
  item's height; every member's size is bounded (posts ≤ 14 cm, beams ≤ 18 cm
  deep, rafters ≤ 8 cm wide), so a 12 m pergola is still timber, not a block.
  The canvas picture, the gallery thumbnail and the 3D frame read the same
  layout, so the 2D posts/rafters and the 3D ones cannot drift. No pergola
  sprite ships (the former fixed `pergola.svg` is retired).
- **FR-3D-BUILT-01b** (#768, parametric glasshouse): A **Greenhouse** is a
  first-class ridge-bearing building: drawing a polygon or converting a shape
  creates the same linked `ROOF_RIDGE` a house gets (`core.roof_ridge`), and the
  ridge is anodised aluminium (`#B0B5B9` / `#9EA3A8`) rather than the house's
  brown. The canvas paints the glass fill plus aluminium glazing bars at the
  same ~60 cm bays the 3D frame uses (`core/greenhouse.py`); the 3D builder keeps
  the framed glasshouse when the live ridge is the footprint's natural long
  axis, and otherwise builds the plan's own ridge as a glass gable roof. The
  former fixed `greenhouse_gabled` smart symbol is not needed.
- **FR-3D-BUILT-01c** (#776, sprite orientation): An illustrated object's
  picture TURNS with its footprint instead of being squashed. When the sprite's
  natural aspect and the item's rectangle are opposite (a portrait wheelbarrow
  on a wide rectangle, a landscape bench on a tall one), the 2D renderer draws
  it at the swapped size and rotates it a quarter clockwise, and the 3D builder
  builds the same turned model (`core/sprite_orientation.py` is the one rule).
  Near-square art or near-square targets never turn; a polygon whose local
  bounding box has the opposite aspect turns too.
- **FR-3D-BUILT-02** (L4.1): A house, garage or tool shed has **Roof style**
  (Automatic, Gable, Hip, Single slope, Flat), **Roof pitch** (Auto, 5–60°) and
  **Roof overhang** (Auto, 0–150 cm) in the Properties panel. Each change is one
  undo step and is saved with the plan; Automatic / Auto removes the value. The
  roof's highest point stays the building's height, so a steeper pitch lowers the
  eaves. Automatic is a gable along the house's ridge line, or a flat roof on a
  house without one. A hip on an outline that is not convex is built as a gable.
  An overhang never takes a roof edge lower than half the lowest eave the walls
  may have (2.2 m, or three quarters of a lower building's height under its roof
  slab) above the ground: at a steep pitch on a small building the overhang is
  shortened, and the chosen style and pitch are kept. A building too low even for
  that (a gabled house 18–22 cm tall) keeps its roof without an overhang.
  The plan draws the chosen roof within the building outline. Gables use two
  mirrored tile planes, hips show their eave-to-ridge seams, single slopes
  fall from the high eave, and flat roofs show one surface. Automatic
  garage/shed roofs use the long axis of the footprint. New garage/shed
  objects default to gray roof tiles. Saved fill choices also apply to the
  roof on the plan. In 3D an explicitly selected Flat roof uses the item's
  fill on its top face and keeps the slab finish on its edges and underside.
  An automatic flat house roof keeps the concrete slab finish. The roof-aware
  sun study uses the 3D roof geometry including pitch and overhang (FR-SUN-03).
- **FR-3D-BUILT-03** (L4.1, #965): A building has windows on its walls and a door on the
  wall that faces the nearest path (a garage: the nearest driveway, then path).
  On the door's wall the windows are spaced on each side of the door, so a long
  wall with its door in the middle has a window either side, and an upper row runs
  over them and over the door. Moving the building along its path does not move its
  door to another wall. A building too low for a door has no door or window. A
  flat-roofed house uses contemporary wide, tall, single-pane dark-framed windows
  and a modern door rather than cottage crossbars (#965).
- **FR-3D-BUILT-04** (L4.2, #961): A path shows its style on the 3D ground: stepping
  stones where the plan draws them, boardwalk planks, paving kerbs, a gravel path's
  edging. A gravel path is the gravel texture and a dirt path the soil texture, in
  the path's colour and opaque, in 2D and on the 3D ground alike (owner, L4 manual
  pass: they were translucent strokes the lawn showed through); a new dirt path
  starts in the 2D sprites' light soil colour. A terrace or driveway shows kerbs, or deck boards for a wood pattern;
  a formal pool (rectangular, circular or raised) shows water inside a stone coping,
  while an organic multi-vertex ground pond (5+ vertices per ring) shows a smoothed
  flush low earth shore (strictly below deck height) and darker natural water (#961). All of this lies on the plan's painted
  ground, casts no shadow and cannot be clicked: a click on it is a click on the
  ground, as on the flat surface before L4. A surface given a height is a raised solid with that top.
- **FR-3D-BUILT-05** (L4.2): A path's width is its width on the ground in cm. New
  paths start 70–100 cm wide by style (80 cm without one), and the Properties panel
  sets a path's width up to 500 cm, a fence's or wall's up to 100 cm. Saved plans
  keep their widths.
- **FR-3D-BUILT-06** (L4.5): At the High and Ultra presets, a lawn grows grass
  blades that sway with the wind. No blades grow under a path, terrace or bed drawn
  on the lawn, under a pond's coping, past a gravel or dirt path's round ends, or
  inside a house, shed, garage or greenhouse standing on it; they do grow under a
  pergola, parasol, swing or hammock, and inside a loop of path. A plan grows at
  most 60,000 blades in all; a large lawn is sparser rather than slower. While an
  item is dragged over a lawn, its blades are cut anew at most every 0.4 s. Low and
  Medium do not synthesize or upload blade geometry; changing quality updates that
  admission through the scene diff (#607).
- **FR-3D-BUILT-07** (L4.5): From the Medium preset up, the 3D ground is shaded by
  the relief of its own textures (paving joints, gravel, bark), with no new picture
  of the ground and nothing mirrored.
- **FR-3D-BUILT-08** (L4, owner manual pass): The haze over the 3D view begins
  beyond the plan the camera frames: it starts at 1.5 times the camera's distance
  to the point it looks at and is full at 6 times it, never nearer than 26 m and
  160 m, and full by 760 m, before the view's far limit, so the meadow's end never
  shows against the sky. That holds up to 380 m from the point looked at; farther
  out (the camera reaches 600 m) the haze begins at 570 m, so a camera pulled out
  to its limit sees the plan through thin haze.
- **FR-3D-PREP-01** (#452, ADR-069): Opening or editing a large plan keeps the window
  responsive while the 3D view prepares it. A whole-plan read runs in 4 ms slices
  between turns of the event loop, one item per step, and a plan's geometry whose
  changed outlines hold 20,000 vertices or more is built on one worker lane and
  applied when it answers. Measured on the issue's three plans (160 polygons of 1,000
  vertices; 1,600 of 100; 110 closed fences of 801): the GUI heartbeat's p95 is
  1.7-3.6 ms and its maximum 8-20 ms, against 4.0/5.4/12.6 s held in one block before.
  The records are the same records: no budget across the plan, so one item's record
  never depends on what else is on the plan. A change during the read applies the
  coherent earlier snapshot (an item deleted since is dropped) and is read again at
  once; a document change, a reset, hiding 3D or shutdown drop the read, so a new plan
  is never assembled from the old one's items. A read that outlasts a quarter second
  says "Updating the 3D view…" on the status line.
- **FR-3D-PREP-02** (#452, ADR-069): A long but honest outline gets a solid. A drawn
  region up to 16,384 vertices and a stroke whose region is within the work bound are
  cut by the native triangulation; a 4,096-vertex ring and a slab with 200 touching
  holes are buildable, where the shared ear clipper left a real traced path of about
  900 points out of 3D. What is still refused (a 16,384-vertex circle, a dense
  scribble beyond 150 M work units) is named in the problems list, as before.
- **FR-3D-BUILT-09** (#628 follow-up, owner manual passes of #627): An item that has a
  height is a solid, and the solid shows the item's own **fill** on its TOP: its
  fill pattern tinted with its fill colour, or that colour alone for a SOLID fill -
  exactly the picture the ground bake painted while the item lay flat. Its SIDES
  are the item's colour, not the picture (the canvas paints no texture down an edge;
  one fill-textured prism smeared a lawn's grass and a bed's soil down the walls).
  The item keeps its RELIEF as well: a raised lawn still grows its sward, on the new
  top (the height gates measure the solid, not the blades). This covers the kinds a
  height was newly reachable for (a lawn, path, terrace, driveway, generic shape, and
  a garden bed whose soil cap is its "Boden-Substrat", not a builder's palette soil
  colour); a raised DECK keeps its boards instead, and a raised pond its water — the
  plan's water picture, sampled by the water shader, lit and reflecting as water.
  The picture is cached per (pattern, colour) and shared, so a recolour is a material
  update and a removed object leaves no picture behind. Not shown while X-ray fades
  an object: a faded solid is a screen door of its colour.
- **FR-3D-BUILT-10** (#955): A **GENERIC_POLYGON with the STONE fill and a height** is a
  **rock**: a low upright base (15 % of its height), then a domed, faceted top carrying
  the canvas's stone picture (three rings at 0, 42 and 78 % of the height, the widest at
  the ground, narrowing to one exact peak with a smooth normal per vertex). A per-record
  ring-scale jitter of 0.92–1.0 keeps the rocks from being clones while every ring stays
  inside the convex footprint. Its top is still the plan's height and it stays on its
  footprint. A convex outline of at most 512 vertices is a rock; a concave or hostile
  one keeps its honest prism; every other fill is the plain prism. In 2D the plan keeps
  its stone picture. Pinned by `tests/unit/test_scene3d_rock.py`,
  `tests/integration/test_example_plans.py::test_the_japanese_garden_builds_its_rocks_moss_and_raked_sand`,
  and the rock in `tests/fixtures/plans/bench_built.ogp`.
- **FR-3D-BUILT-11** (#960): **Board Fence** is a fence style of its own (`PathFenceStyle.BOARD_FENCE`,
  category fence). In 3D it is a closed timber screen: vertical boards pitched 14.6 cm with
  a 0.25 cm weather gap, from the ground to just under the post tops, stout posts and one
  rail behind the boards. In 2D it is the drawn panel with vertical seams and stouter posts.
  A file that names the style opens in an older release as its default fence; the style is
  additive and no `FILE_VERSION` changes. Pinned by
  `tests/unit/test_scene3d_builders.py::TestPolylinesAreBuiltFromTheCentreLine::test_a_board_fence_is_a_closed_timber_screen`,
  `tests/integration/test_path_style_export.py`, and the Japanese garden example.
- **FR-3D-BUILT-12** (#960): A **lawn whose fill is MOSS** is an evergreen moss cushion: its blades are
  2.2 cm tall at 1,800 a square metre (`MOSS_BLADES_PER_M2`, wired through `context._blade_shares`),
  dense and low, instead of the lawn's grass; its 2D fill is the hedge texture in the plan's own
  moss colour. Every **terrace, path or other ground surface whose fill is SAND** (including
  existing plans that use `FillPattern.SAND`) is raked in 3D: parallel 13 cm ridges 2.4 cm wide and
  1.5 cm high with alternating 1.0/0.78 shade bands. They follow the court's own outline; a flat
  item painted above the court (a moss island, a path, a bed) stops them, so a tan ridge never
  crosses a green cushion. A stepping-stone path is not a continuous surface: each painted stone
  is its own cut-out, so the rake runs between the stones and stops at their edges. They lie on
  the ground (no shadow, not clickable) and are bounded per
  surface by both rows (`MAX_RAKED_ROWS = 1,000`) and total ridges
  (`MAX_RAKED_RIDGES = 2,000`). Both are additive reads of the fill pattern (no `FILE_VERSION`
  change); plans without `MOSS` or `SAND` fills are unchanged. Pinned by
  `tests/unit/test_scene3d_l4_surfaces.py::test_moss_is_a_low_dense_cushion_and_sand_is_raked`,
  `tests/integration/test_board_fence_and_moss_properties.py`, and the Japanese garden example.
- **FR-3D-BUILT-13** (#956): A **climber trained to a pergola** climbs to the pergola's rafter deck
  and spreads overhead along and inward across the pergola's own rafters, not round the rectangle's
  edge: `plant_forge/climbers.py` asks `core/pergola.py`'s layout for the nine rafters centred on
  the footprint bounding box (`layout(...).rafters`), records the pergola centre in the plant's
  frame, and trains overhead vines along the nearest rafter and laterally across neighbouring
  rafters within the canopy radius, capping mature climbers taller than the pergola at the
  support's top (the rafter deck's height) so vines never hover above the rafters. A young vine
  below deck height stays vertical along
  the post; a pergola too small for the layout keeps its outline, and a trellis/path support is
  unchanged. Pinned by
  `tests/unit/test_plant_forge_l34.py::TestL34ClimberSupportResolution::test_a_climber_on_a_pergola_is_trained_along_a_rafter`.

Acceptance (L4): `tests/integration/test_l4_built_world.py` (§8.10 — the roof
rows through the real panel, undo and a save/load; the door against the path and
a move as a transform; the lawn's cut-outs under a terrace and a greenhouse; a
path's width in cm and its stones; an object without a height), the unit suites
`tests/unit/test_scene3d_l4_objects.py`, `test_scene3d_l4_buildings.py` and
`test_scene3d_l4_surfaces.py` (every builder through `verify_builder` on hostile
input), `tests/integration/test_bench_plans.py` (`bench_built.ogp`), the render
tier `tests/integration/test_scene3d_ground_render.py` and the frozen
`--selftest` (`ground.frag` compiled from the bundle).

### The living garden (Phase 17 L5, #389, ADR-070)

- **FR-3D-LIVE-01** (L5.1): The Plan & Sun toolbar's **Animate** plays either **the day**
  (the time of day advances and wraps at midnight onto the same plan date — plant presence
  and growth never change while it plays) or **the year** (the plan date advances at the
  same time of day and wraps inside the plan's year), chosen in the menu beside the button,
  at **Slow / Normal / Fast** (day: 5 / 10 / 30 minutes per step; year: 1 / 2 / 7 days per
  step; a step every 0.2 s; "Normal" day is Phase 14's Animate). Every step is a write of
  the one simulation clock: the 2D shadows, the hours of sun, the 3D light and the 3D
  growth follow it (3D regrowth at most twice a second, with seasonal plant shader uniforms
  evaluated on every date step; #995). While playback runs, the 3D workspace holds its
  automatic quality preset and defers `QQuickWindow.releaseResources()` cache drops until
  playback pauses, and pure 3D mode (without the 2D shadow drape) skips 2D shadow polygon
  solves and defers heavy 2D date diagnostic sweeps until playback stops or 2D is shown
  again (#996). Not stored: every session starts
  with the day at Normal.
- **FR-3D-LIVE-02** (L5.1): The 3D view names its **mood** in the Weather button's
  tooltip — Night, Twilight, Rain, Snow, Overcast, Morning dew (a morning, from the end of
  civil twilight until the sun is 18° up: a mist and a wet sheen on the leaves), Golden hour
  (a clear sun at or below 12°) or Day — read from the frame's own look.
- **FR-3D-LIVE-03** (L5.2; Partly cloudy L7): The 3D strip's **Weather** menu picks
  **Clear**, **Partly cloudy**, **Overcast**, **Rain** or **Snow**. Weather changes how the garden LOOKS and nothing else: the sun's
  position, the shadows' places, the 2D sun study and the hours-of-sun map stay as they
  are. Partly cloudy: the sun stays out, its shadows crisp and only a little fainter, the
  sky a little greyer; with the atmosphere sky (FR-3D-LOOK-08) scattered white clouds cross
  it, golden toward sunset.
  Overcast: a grey sky, no sun disc, soft and faint shadows; what an object hides of the sky
  darkens the ground at its foot (a stronger ambient occlusion under cloud, #687) while open
  ground stays as bright as it is. Rain: overcast, wet leaves and ground, a nearer haze,
  stronger wind and falling rain. Snow: a pale sky, snow on the ground and the leaves, and
  on the TOPS of what is built — roofs, a bed's soil, decks, the trampoline's mat, a bench's
  seat (#687; walls, glass and water stay as they are) — falling snow, little wind. A new
  weather shows at once. The weather is the plan's since #944 (FR-3D-LIVE-10): a plan without
  one opens clear, and a concrete choice is saved with it. Today's Weather is a forecast and
  is never stored.
- **FR-3D-LIVE-04** (L5.2): Particles: rain and snow around the point the camera looks at;
  **falling leaves** under trees and shrubs that are dropping their leaves on the plan
  date, each in its own tree's turned colour (a red Japanese maple drops red leaves, #687) and lit as a turning leaf of its crown is (#895: the key at the leaf shader's mean over its turns and the sky's light, so it reads its crown's hue); **butterflies** at plants in flower (up to 3.5 m tall) by day in dry weather, at the flowers - over a low plant's top, at a taller one's flank - and never higher than 1.5 m above the plant's soil (for a plant on the ground: below the walk's adult eye, #808);
  **fireflies** among the plants on summer evenings (the hemisphere's June–August or
  December–February, from dusk). At most **5,000** particles at once. "Wildlife and Falling
  Leaves" in the Weather menu switches the leaves, butterflies and fireflies off and on.
  The wind is a shader value the weather sets (sway and drift), not a simulation.
- **FR-3D-LIVE-05** (L5.2): With **reduced motion** (Preferences → 3D View) nothing moves:
  rain, snow and the garden's life are drawn still where they are, and an idle 3D view
  presents no frame. While the 3D pane is hidden nothing ticks. In compatibility mode
  (software rendering) they are drawn still. On the graphics card at Medium the particles
  cost at most 15 % of a frame (measured: rain +3.7 %, snow +1.9 %).
- **FR-3D-LIVE-06** (L5.3): **Today's Weather** follows the forecast the app shows in the
  Planting Calendar (Open-Meteo, one fetch path: choosing Today's Weather asks the calendar's
  weather widget for it, also while that tab is hidden) — clear, partly cloudy (WMO code 2),
  overcast, rain or snow from the day's weather code — **only while the plan date is today**; on any other date, or
  without a forecast (no garden location, offline, not loaded yet), it shows clear and its
  tooltip says which. A new location or document forgets the old forecast.
- **FR-3D-LIVE-07** (L5.4): **Garden Light** (a lantern on a post; circle tool) and **String
  Lights** (a LINE drawn like a fence: a post at every click, the wire hanging between two
  posts with a bulb every 40 cm along it, kept 6 cm from the posts of its span where the
  span is longer than 12 cm) are placeable objects with a gallery entry, translated name,
  Change Type membership for their shape (circles; lines), default height (110 cm / 250 cm)
  and 3D model. The lantern has a sprite; a string is drawn ALONG its line — its wire,
  glowing bulbs and a post at every point, the bulbs where its 3D model hangs them, sized by
  the line's width (the 2D symbol only; the 3D posts and bulbs keep their real size) — and
  has no path or fence style. No file-format change: an older version loads a garden light
  as a generic shape, but a string as a **fence** — its loader turns every line of an
  unknown type into one — standing 120 cm high, casting a 2D shadow and built as a fence in
  3D; saved there, it stays a fence.
- **FR-3D-LIVE-08** (L5.4): From dusk on, every bulb of a garden light **glows** in 3D and
  the six lights nearest to the point the camera looks at **light** the garden around them
  (leaves, lawn and ground included); a light at the edge of those six fades as the camera
  turns away, so no pool switches on or off in one frame, and a camera tour's frame or an
  agent's picture is lit by the lights nearest the point IT looks at (#687); the lights go
  off at sunrise. In 2D a garden light
  casts the usual solid-footprint shadow (ADR-059's table); a **string of lights casts no 2D
  shadow** — not in the overlay, the hours-of-sun map or a plant's sun estimate (the owner's
  decision: the shade of a wire is no planning fact). In 3D both cast their own thin
  shadows.
- **FR-3D-LIVE-09** (L5.2): While an Analyze drape lies on the 3D ground (2D Shadows on the
  Ground, or Hours of Sun on the Ground — Sweep the Day included), the weather and the
  morning dew **pause**: the garden shows the clear sun's look, so the drape's colours read
  as its legend's. The Weather button keeps the chosen weather's name and adds "(paused
  while analysing)"; with Nothing on the Ground the chosen weather returns.
- **FR-3D-LIVE-10** (#944): A **plan stores the concrete weather it opens in** — clear,
  partly cloudy, overcast, rain or snow — as an additive top-level `weather` key. Choosing
  one in the 3D strip's Weather menu marks the plan dirty; saving stores it; opening the plan
  applies it, clear included, so a plan can open in the sky it was built with and a
  snowy example followed by a clear one does not leave snow on the second. A **new untitled
  plan** has no weather of its own: it keeps **Today's Weather** (session-only live forecast)
  when active, and resets any previous plan's concrete weather to clear so the 3D view and
  `plan_weather` stay in sync. It is the plan's
  look, not a personal fact, so a portable template keeps it. A file without the key, an
  unknown value, or `today` opens clear; **Today's Weather** is a live forecast and is never
  written. No `FILE_VERSION` change: an older app ignores the key and writes the plan without
  it. Pinned by `tests/unit/test_plan_weather.py`,
  `tests/integration/test_plan_weather.py` (save/reopen through the real window and its
  Weather menu), and `tests/integration/test_autosave_recovery.py` (recovery keeps it).
  The weather is still not part of a **tour**: a tour rendered from a plan uses the plan's
  weather (FR-3D-TOUR-04).

- **FR-3D-PHOTO-01** (L6.1): The 3D strip's **Capture** menu (and View → Workspace) offers **Photo
  Mode**: a line of controls for exposure, vignette, blur and a colour grade (Golden Hour, Crisp Day,
  Cool Morning, Soft Film, Black and White). The view previews them at once. They change how the
  picture looks, never what stands in the garden, and with photo mode off the view is the view
  again, pixel for pixel. The blur is a share of the picture's height, so a saved photo of any size
  shows the blur the view previewed (#743: seen at the preview's size, within 0.06 of the detail a
  60 px tile keeps).
- **FR-3D-PHOTO-02** (L6.1): In photo mode a **click sets the focus** on what is under it (or on the
  ground) instead of selecting, and the line says how far away it is. The focus is a point: it stays
  on the plant when the camera moves. **Blur above 0 always has a point**: setting the blur without a
  click focuses what the camera looks at (while walking, the ground under the view's centre, not the
  mid-air point 100 cm ahead), so the slider always does something and the line never says "Click"
  beside a blur. Opening another plan keeps the blur and gives it the new plan's point once that
  plan's camera is framed; until then the line says the focus is moving.
- **FR-3D-PHOTO-03** (L6.1): **Save Photo** writes a PNG or JPEG at the view's size, Full HD, QHD or
  4K, whatever the window's size, without moving the view. No selection highlight is in the picture.
  The file says what date it shows. The picture uses the view's **quality preset** (`AutoPreset`'s
  current level, or the user's fixed choice) and keeps 1080p's look at 1080p and larger (a smaller picture is left as it was): the
  ambient occlusion's radius follows the picture's height, so a 4K picture's horizon band lies
  within 1 luma of 1080p's (ADR-072 addendum; the render tier's `picture` gate).
- **FR-3D-TOUR-01** (L6.2): **Camera Tour** moves the camera as a **drone orbit** from where the
  view is, along **keyframes** (each the current view, on a smooth path at constant speed), or not
  at all; and the clock not at all, through **a day**, or **through the year**. Duration 1 to 600 s, 24
  to 60 frames per second, 720p to 4K. A **year** tour holds the UTC time, not the wall time: the sun
  moves evenly through both daylight-saving changes, the local clock shifts by the offset, and the
  dates the dialog names are the dates of the first and last frame. *(#807)* The orbit has a
  **Camera tilt** (5 to 89 degrees; the eye never closer than 20 cm to the ground) and **Start and
  stop smoothly**: an orbit that eases starts and ends at rest on its first view; one that does not
  turns at one speed and loops without a jump. A new orbit tilts 18 degrees (the horizon and a band
  of sky in view), eases, and takes 30 s a turn until the user sets a duration (a time-lapse keeps
  12 s). **Use Current View** starts the orbit exactly at the view, its tilt included.
- **FR-3D-TOUR-02** (L6.2): A tour is saved as an **MP4 video** (H.264 where the system has an encoder,
  else MPEG-4) or a **PNG sequence**. It is rendered frame by frame, so a slower computer takes
  longer and writes the same video. A progress bar shows each frame, Cancel stops it, and a cancelled
  video leaves nothing behind and never replaces an earlier file. A structurally invalid finished
  video is kept under its part name, reports failure with that path, and never replaces the
  destination (#889, #890). An intact video whose optional tagging fails unexpectedly can be
  delivered untagged, with the reason and destination in the log. When an earlier file is
  held open (a player has it), the finished video stays beside it and the message says where; a later
  recording of the same name takes a free part name and never deletes that kept render. **Esc or the
  window's X asks before throwing away a recording that has already run for 10 s**; Cancel keeps it
  running. Closing the app ends a running recording and waits (bounded) for its file to close; if
  the encoder cannot close in time, it names the unfinished output so the user can find it.
  A closed recording still being delivered names its eventual destination and the retained
  part on failure; delivery continues after the window closes. If
  the 3D view stops being visible, the recording waits and goes on. Frames are limited-range
  BT.709 YUV computed by the app, and every offered size is HD. *(#807)* A video is encoded at
  constant quality, **Standard** or **Best, for Publishing** (the dialog's **Video quality**, not
  kept in a saved tour), so its first second is as good as the rest; the finished file states
  BT.709 limited range in its container and in its stream, and the H.264 level its frames need
  (ADR-072 addendum "review-grade video"). The H.264 profile is Constrained Baseline, the one
  Windows' encoder writes through Qt. A PNG sequence keeps every frame losslessly, for an external
  master-quality encode.
- **FR-3D-TOUR-03** (L6.2): **Preview** plays the tour small and in real time inside the dialog and
  saves nothing. After a tour the plan's date, time and the view's camera are as they were; a
  time-lapse changes no plan data and leaves nothing to undo. Only a tour that actually moves the
  clock holds and restores it: a date the user sets during a **flight preview** survives its end.
- **FR-3D-TOUR-04** *(issue #737)*: A tour can be **kept in the plan under a name** and rendered
  again later. The dialog's first group lists the plan's tours: **Save Tour As** keeps the
  controls as a new tour (a name the plan already has is asked about before it is replaced),
  **Save Tour** writes changed controls back to the tour they came from, **Rename** and
  **Delete** do what they say, and choosing a tour puts its camera, time range, duration, frame
  rate and size back into the controls. Saving, changing, renaming and deleting a tour are
  **one undo step each** and mark the plan as changed; setting up a tour without saving it, and
  choosing one, change nothing. A saved tour holds a camera and a clock and nothing of the
  garden, so rendering it after the garden changed shows the changed garden along the saved
  path. A saved drone orbit or held view starts from the view it was saved with, and the dialog
  says so; **Use Current View** starts it from the view again. A saved orbit keeps its tilt and
  whether it eases; an orbit saved before #807 loads as the even loop it was and flies the same
  frames. Choosing another tour asks
  before it discards unsaved keyframes or unsaved changes. The tours are saved with the plan
  file and belong to it: a new or opened plan shows its own tours and none of the last plan's;
  Save As, a template and a new season keep them. A plan keeps up to 50 tours of up to 100
  keyframes each. The file's format version does not change: a release from before this
  feature opens a plan with tours and ignores them (and writes the plan back without them if it
  saves). A tour in a file that cannot be read is skipped, the rest of the plan loads, and the
  status bar says how many were skipped. An orbit with FOV 0 or 180 is rejected before playback;
  rejected entries produce at most five detailed warnings plus the aggregate count (#891).
  Tour number, date and time controls follow FR-I18N-10/11/12 (#896).
  The look of the picture (photo mode, weather, quality)
  is not part of a tour: it is the view's when the tour is rendered, and the weather is the
  plan's own (FR-3D-LIVE-10). Not included: a tour is not
  kept in the crash-recovery file (which holds the drawing only).
- **FR-3D-TOUR-05** (#966): A drone orbit's **Turns** may be a **part turn or a whole turn**,
  from 0.25 to 4, in steps of 0.25 (a two-decimal field). A garden with a house on one side
  can store a half turn on its garden side; the first frame is the view it was set from
  (Use Current View) and an eased half turn stops exactly opposite its start. A tour with a
  part turn takes 30 s a turn until the user sets a duration (a half turn: 15 s), and the
  value is written as a fractional `turns` and read back unchanged. A file that asks for less
  than 0.25 or more than 4 is clamped to the dialog's range; one that is not a finite number
  is refused as before. Pinned by `tests/unit/test_camera_tours.py`,
  `tests/integration/test_directors_cut.py::test_a_part_turn_starts_the_orbit_at_the_view_and_stops_half_way_round`,
  and the three bundled half-turn orbits in `tests/unit/test_example_specs.py`.
- **FR-AGENT-31** (L6.3, #390, ADR-072): **`render_3d_view`** renders a PNG of the 3D view for an
  agent, from the owner's camera or one of its own, and reports what it shows (plan date, time, sun,
  weather, quality, roofs, overlays). It is read-only and needs no token; it never moves the
  owner's camera or date. Since #736 it also works while the owner sees only the 2D plan: the first
  call starts the 3D view out of sight (the owner's mode, tab, camera and date never change), waits
  up to 10 s for it and otherwise says "call again in a few seconds"; that view stays ready for two
  minutes after the last picture and is then closed; while it starts, the status bar says "An AI
  assistant is preparing a 3D picture…" (the window may not answer for a few seconds then). Plants near the picture's camera get the detail
  that camera needs, and none is made coarser for the owner's view. While recording, or when 3D is
  unavailable, it says so at once in a clean sentence, and nothing has changed. A picture the
  graphics memory cannot hold is refused before it is asked of the graphics card, and one drawn
  across a lost graphics device is refused, never returned (#809). While a camera tour is moving the clock, **agent
  reads report the owner's held date** (not the frame's) as `as_of_date`, and **a plant an agent
  creates is stamped with that date**, so a recording cannot plant next week's crop in a video.

Acceptance (L6): `tests/integration/test_directors_cut.py` (§8.10 — photo mode, the click, Save Photo,
the dialog, a recording end to end, every refusal, the blur/point invariant, the owner's date during
a tour, the clock-change hold), `test_agent_api_render_3d.py` (the real MCP transport),
`test_video_writer.py` (a real encode, read back; a kept render survives the next recording), the
unit suites `test_camera_path.py`, `test_video_yuv.py` and `test_scene3d_photo.py`, the render tier
`test_directors_cut_render.py` (including the two-week clock-change luma gate, and since #743 the
preview-against-4K blur parity and the slider's blur 0.05 against 1.0), and `--selftest`, which
captures and encodes from the bundle.

Acceptance (L5): `tests/integration/test_living_garden.py` (§8.10 — the toolbar's day and
year playback through the real app and its clock; the Weather menu, the life switch and
Today's Weather through the workspace; the lamps drawn with their tools and told to the
engine), the unit suites `tests/unit/test_playback.py`, `test_scene3d_weather.py` and
`test_scene3d_particles.py`, the render tier `tests/integration/test_living_garden_render.py`
(the reduced-motion idle gate, the 15 % frame-cost gate and the board's `--living` shots) and
`tests/integration/test_object_sprite_rendering.py` (the two tools draw items that paint).


## FR-34: Plan timeline and plant lifetimes (US-F4, #315)

- **FR-TIMELINE-01:** One shared local plan date controls month scrubbing, Today,
  exact calendar dates, plant presence, sprite/3D growth and solar analyses.
- **FR-TIMELINE-02:** Optional removal dates round-trip additively; valid planting
  and removal edits each have one undo step and reject inverted/empty lifetimes.
- **FR-TIMELINE-03:** Plants before planting or on/after removal are hidden and
  unselectable; date-present data diagnostics exclude them independently of drawing
  layer visibility. Solar analyses also honor visible layers. A named-date popover permits
  discovery and navigation. A non-today indicator identifies the viewed date.
- **FR-TIMELINE-04:** Visual exports reflect current visibility; PDF reports identify
  a non-today date. Print uses the same current-map readiness and animation pause,
  validates each preview paint and labels the plan date. API objects retain absent plants and expose presence/as_of_date.
- **FR-TIMELINE-05:** Viewing dates never deletes plant data or changes yearly Season
  Manager copies. Generated plant tasks stop after removal, with surviving instances
  retaining a species schedule; manual tasks and succession dates remain independent.
- **FR-TIMELINE-06**: Plan & Sun date/time editor steps carry and borrow through
  month/year, hour/day and minute/hour boundaries in both directions, including
  held arrows, wheel and spin buttons. Calendar month/year steps retain the preferred
  day through shorter months and leap years. Each step publishes one complete naive
  wall reading to SimClock; only its absolute supported range saturates navigation.
- **FR-TIMELINE-07**: Without garden coordinates, Plan & Sun shows a location hint
  beside Hours of Sun that opens the existing Set Garden Location dialog. It remains
  visible until coordinates are set, including after cancellation and document
  replacement. Configuring coordinates automatically resumes an enabled sun map.


## FR-EXAMPLE: Offline examples and reusable plan templates (US-F5, #316)

- **FR-EXAMPLE-07** (#390): The examples include **Family garden**, a 24 × 16 m whole garden made to
  explore in 3D, the plan of the project's own renders. Its names are localized; its botany is not.
- **FR-EXAMPLE-01**: Welcome and File offer thirteen offline examples (#940) in a fixed
  order, the same in every language, with localized names/descriptions, PNG previews and
  visible license attribution. User templates in the app-data templates directory appear
  after them.
- **FR-EXAMPLE-02**: Opening an example or any `.ogp` through New from template
  creates an untitled, dirty copy through the normal document loader. Saving asks
  for a destination; bundled bytes and modification times stay unchanged.
  Known bundled examples retain their public demonstration location, fictional
  soil tests and fictional harvest history; external templates use the portable subset. English, German and
  Spanish examples include localized object names, notes, hints and tour names. One gallery
  thumbnail serves every language: it shows the plan without its hint text (#940).
- **FR-EXAMPLE-03**: Save as template explains and removes site, history, task,
  inventory, preference and image data plus absolute paths. Geometry, species,
  layers, guilds, constraints and succession dates stay portable.
  Every current ProjectData field has an explicit keep/strip classification.
- **FR-EXAMPLE-04**: Template export leaves the live project identity, history and
  dirty state intact; it refuses to overwrite the live project or bundled examples.
- **FR-EXAMPLE-05**: `garden://examples` lists bundled names, tags, descriptions,
  paths and licenses read-only. Opening remains a GUI action. No online gallery.
- **FR-EXAMPLE-06**: Learning layouts use plausible planting densities and ages,
  group guild plants in cultivated soil, keep raised-bed plants inside the drawn
  soil, and explain a dated sun/soil/guild workflow with editable plan annotations.

- **FR-EXAMPLE-08** (#795, #940): An example opens on its reference date with the sun above
  the horizon, however late the wall clock is, and never with the night overlay on the plan.
  Each example has its own date and its own light: midday, a morning, a late afternoon or
  golden hour (for example Family garden on 21 June 2026 at midday, the spring garden on
  18 April 2026, the Mediterranean courtyard on the evening of 21 June 2026). The Plan & Sun
  strip shows that moment. Opening or creating another
  document puts the clock back to the reading the user had before, and so does saving the
  copy (Save or Save As): it is the user's plan from then on, the status bar says that it
  now follows their own date and time, and a date or time they set afterwards stays when
  another document opens. The moment itself is never saved; a copy saved from an example
  opens like any plan of the user's. A plant added before the copy is saved is planted on
  the example's date, one added after it on the user's date.
- **FR-EXAMPLE-09** (#795, #940): An example with edible plants has a small harvest history
  that is marked as fictional, so the Harvest tab, a plant's harvest log and the report's
  harvest page show content. An ornamental example (the modern and the Japanese garden) has
  none. The Seed Inventory is the user's own and stays as it is; when it is empty the
  tab says what it is for and how to add a packet.
- **FR-EXAMPLE-10** (#795): For every plan, not only examples: Plant Details show a
  species without a photo as the plan draws it, and the Diagnostics panel lists the
  plants whose sun exposure is not evaluated for one reason as one row that counts and
  selects them.
- **FR-EXAMPLE-11** (#865): **File > Open** of a shipped example by its path is the
  same untitled copy the gallery opens: no Save or autosave is attached to the bundled
  file, it does not enter Recent, the report cover carries the sidecar's name, and the
  first save is a Save As. The bundled bytes are never written.

- **FR-EXAMPLE-12** (#940): Every example but Family garden carries one hint text that says
  what the plan shows and what to try. The hint lies alone on the top layer **Hints**:
  hiding that layer in the Layers panel leaves the plan without any text, ready for a
  picture.
- **FR-EXAMPLE-13** (#940): Every example stores a camera tour **Garden orbit** (one eased
  turn around the whole plan, starting with the showcase sun behind the camera). Three
  examples store a second tour: the modern garden's runs from evening into night and the
  garden lights come on, the terraced-house garden's holds the camera while a day's shadows
  pass, the spring garden's holds it while the year 2026 passes. A tour's time of day is
  read on the computer's clock. An example's 3D view opens on the side its orbit starts
  from, at the distance that fits the view; **Reset 3D View** goes to the default side.
- **FR-EXAMPLE-14** (#940): The examples lie in eleven German and Austrian places and in
  Valencia, and show, between them: a rotated north, guide lines and distance constraints, a
  succession plan, soil samples, three guilds, container planting, a flower meadow, garden
  lights, all four roof styles and a year time-lapse.

ADR-066, `tests/example_specs.py`, `tests/integration/test_example_plans.py`,
`tests/integration/test_templates_gallery.py` and
`tests/integration/test_example_showcase.py` own the behavior.

## FR-STATS: Public download reporting (ADR-067, #634 follow-up, #677)

- **FR-STATS-01:** The public chart shows installer downloads of the then-current regular
  release (`"version": 2`, `"basis": "current_release"`), defaulting to daily bars and a year
  of available UTC history. Independent controls select day/Monday-week/month/year and
  30/90/365 days/all history. Aggregation sums daily values without changing the selected
  total; partial buckets are labelled.
- **FR-STATS-02:** Pre-observation values are explicitly historical estimates using a
  frozen first snapshot and uniform allocation over each release's tenure as latest.
  Fractions and multiple releases per day are supported. Subsequent measurements never
  revise that historical component. An older release is closed once a newer regular release
  is published (#677): at each post-seed snapshot only the current release's installer
  contributes to observed/gap bars, while `SUMMARY.md` reports raw counters across all
  releases so the chart total and `SUMMARY.md` **All** differ by design.
- **FR-STATS-03:** Recorded increments of the current release approximate UTC dates and
  expose actual measurement windows in a single HTML tooltip (without duplicate native SVG
  `<title>` tooltips or concatenated multi-kind strings). Missed dates share increments evenly
  with an estimate label. Unchanged counters show zero; dates outside coverage are not
  invented. No user-count or in-app/web attribution is inferred, and the app sends no telemetry.
- **FR-STATS-04:** The existing summary embeds a static preview and links to a keyboard-
  accessible, English/German/Spanish/French/Russian, light/dark responsive website and downloadable daily JSON.
  Durable data is pushed before Pages deployment; reports can be rebuilt offline.

Owner accepted the chart on 28 October 2026 ("perfect"); section 7.4 owns Pages deployment.

## FR-35: CAD editing — split along a line and group drill-down (issues #664, #771, ADR-075)

- **FR-SPLIT-01:** A closed shape (polygon, rectangle, circle or ellipse) offers
  **Split Along Line…** in its context menu, scoped to that shape. The CAD toolbar's
  Split button and the `Shift+S` shortcut scope the gesture to the selection at activation.
  With an empty selection the cut can reach any eligible closed shape. Click two points
  anywhere to cut the eligible shapes the segment crosses along its supporting axis.
  A scoped cut returns to Select after success. A scene-wide cut stays armed. A shape the
  segment crosses end to end is fully split; a shape it clips is cut along the same
  axis when both pieces are large enough to keep. A segment that only touches an
  outline — a corner, an edge, a tangent — is not a crossing. The tool takes two
  snapped scene points, previews the segment, the supporting axis and the pieces of
  every shape it will split, constrains the line to 45° steps while Shift is held, and
  cancels on Esc without mutating the scene. `S` alone stays Snap to Grid; the split
  shortcut must not reuse it (two window shortcuts on one key fire neither).
- **FR-SPLIT-02:** Applying one gesture replaces every crossed source with its pieces in
  exactly one undo step. Each piece keeps its source's layer, object type when valid for
  a polygon, fill/stroke colours, fill pattern and fill-transform, label/area visibility,
  name, metadata and stacking rank. A rotated source keeps its rotation and material
  direction; curves become polygons; a concave shape may produce more than two pieces;
  a result that would contain a hole is refused. **A straight cut of a raised bed keeps
  that type and its picture** when the piece is an axis-parallel rectangle in the
  source's own frame (#828): two raised beds still show their wooden frame, and a
  diagonal cut - or any type that a polygon can already carry - keeps the polygon path.
  A legacy live `HEDGE_SECTION` behaves the same way; a saved hedge section is migrated
  to `HEDGE_POLYGON` on load and takes the polygon path. A piece whose type does have to change still stands as tall as its
  source: a height that was only the source type's default (a raised bed's 40 cm) is
  written to the piece as its explicit height. When the source was painted as a sprite,
  such a piece takes its new type's fill pattern (soil) instead of the stored fill the
  sprite had hidden; a shape painted by its own brush keeps the pattern the user gave it.
- **FR-SPLIT-03:** The split is refused without mutation for a plant itself, constrained
  shapes, locked layers, grouped members,
  shape types with no polygonal form (for example a container), and any shape whose
  UUID is still referenced by soil, pest, harvest, succession, crop-rotation,
  manual-task or task-state project data (`ProjectManager.has_item_references`). A bed,
  raised bed or other plant parent with a polygonal form IS eligible: its linked plants
  are re-homed to the piece that contains their standing point in the same undo step,
  so no plant is orphaned. A house or a greenhouse is split like a garage: its linked
  roof ridge leaves with it, every piece gets its own ridge, and undo restores the
  original building and ridge. A building without a ridge (a flat roof) gives pieces
  without one. A building whose ridge is constrained or on a locked layer is refused.
  A cut splits the eligible crossed shapes within its scope and
  reports how many crossed objects could not be split; when nothing can be split, the
  reason is shown to the user.
- **FR-DRILL-01:** With a group selected, a plain click on one of its members focuses
  that member for editing without ungrouping. The group remains the canvas selection;
  the focused member is what the Properties, plant-details, companion and crop-rotation
  panels read (`CanvasView.effective_selection`). Clicking outside the member, pressing
  Esc, or selecting another object clears the focus. Nothing else does: the focus
  survives the minimap's refreshes and every other redraw of the running window.
- **FR-DRILL-02:** While focused, a member can be moved by dragging its body or with the
  arrow keys, resized/rotated with its own handles, and its
  geometry/appearance/species/notes can be edited through the Properties panel; each
  edit is one undo step and moves the member in its group's frame, never the group.
  The member's layer cannot change, movement of a constrained member or ancestor is
  refused, and Cut/Delete are refused until the focus is cleared.
- **FR-DRILL-03:** Nested groups drill one level per click; the focused member's inner
  outline is drawn by `GroupItem.paint` and disappears with the selection (exports clear
  it first).
- **FR-GROUP-01** *(issue #1022)*: A selected group draws one standard rotation handle
  above its own selection frame. Dragging it turns the whole group about that frame's
  centre; members keep their relative arrangement, `Shift` snaps to 15°, and one
  `Ctrl+Z` restores the group angle and every member position. A drilled-down member
  shows its own handle and hides the group's. The pivot is fixed at the first turn and
  saved with the angle. Ungrouping converts the composed scene pose of each member into
  its ordinary geometry and preserves it through reload. Undo restores the original local
  poses and group in one step (#1032). Scale and shear outside the supported pose are
  refused before mutation. A grouped bed keeps its plant links and
  carries them on a later move through the net-scene-delta rule; a grouped house's
  ridge follows. The group angle and pivot are additive `.ogp` data (a group `rotation`
  and `transform_origin` key, no `FILE_VERSION` bump). See ADR-075 addendum 6 and §8.9.22.

- **FR-TOOL-ESC-01:** **Esc always returns to the Select tool**, from every drawing,
  object-placing, CAD and constraint tool. A gesture in progress is cancelled with no
  preview left behind and the distance/angle prompt is hidden. An inline text or label
  edit that has the focus is finished by the same Esc. Three narrower meanings take
  an Esc of their own first: cancelling a calibration, leaving vertex editing and
  leaving a group drill-down. All of it works wherever the keyboard focus is in the
  main window - the canvas, a panel, the object search field, the status-bar
  coordinate field - as long as the focused widget does not use Esc itself (an open
  search popup closes first). In fullscreen preview an Esc first ends a tool that was
  picked there - wherever the keyboard focus is - and the next one leaves the preview.
  F1 lists the key under Drawing Tools.

Pins: `tests/unit/test_shape_split.py`, `tests/integration/test_split_shapes.py`,
`tests/integration/test_group_drill_down.py`, `tests/unit/test_project.py::TestItemReferences`,
`tests/integration/test_tool_switching.py::TestEscapeReturnsToSelect`,
`tests/unit/test_object_height.py::TestHeightAcrossATypeChange`.

## FR-36: Reference points for survey stakes and measurement datums (issue #666, ADR-080)

- **FR-REF-01**: The Reference point tool places a named point at a clicked coordinate.
  The point is the ordinary `GENERIC_CIRCLE` record with `metadata.reference_point =
  true`; older versions read it as a small circle and no `FILE_VERSION` bump is needed.
- **FR-REF-02**: The exact centre is `item.pos()` and `rect()` is centred on it. A
  reference point exposes exactly one snap/measure anchor, `CENTER` at that coordinate;
  its halo arms are never snap targets.
- **FR-REF-03**: A point is independent or bound to a parent's outline through
  `reference_point_parent_id` and `reference_point_on_contour`. A bound point is
  projected onto the nearest straight parent edge when placed or moved, and an
  off-contour move is refused; "Independent point" in the dialog is the explicit
  detach. Parent translation moves the point in the same undo step; parent rotation or
  vertex edits do not move an existing point.
- **FR-REF-04**: The symbol is fixed in the plan (default 6 cm, scales with zoom) or
  constant on screen (default 16 px). Colour and cosmetic stroke width are editable.
  The symbol is a target/cross with a solid centre dot.
- **FR-REF-05**: Placement and every edit are exactly one undo step, and moving a
  parent carries its attached points in that same step. Layer, lock, copy/duplicate,
  delete and save/reload follow the ordinary object rules. A reference point has no
  3D form.
- **FR-REF-06**: Every user-visible string is complete in every registered locale
  (en/de/es/ru/fr).
