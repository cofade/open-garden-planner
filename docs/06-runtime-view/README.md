# 6. Runtime View

## Unseen 3D engine failure isolation (#1061)

```mermaid
sequenceDiagram
    participant A as Agent API
    participant W as Workspace
    participant H as EngineHost
    participant U as Owner 3D pane
    A->>W: serve_agent (while in Plan mode)
    W->>W: Emit preparing notice
    W->>H: Start unseen engine and show_unseen()
    alt Startup, show_unseen(), or health poll fails
        W->>H: Tear down unseen host/controller/timers
        W->>W: Clear notice, mark agent_unavailable, keep NOT_STARTED
        W-->>A: OperationRefused(unavailable)
        Note over U: Owner pane untouched, first 3D open still starts normally
    end
```

## Editing affordances after selection and zoom (#840)

```mermaid
sequenceDiagram
    participant U as User
    participant V as CanvasView
    participant I as Selected items
    U->>V: Select, multi-select or zoom
    V->>V: Resolve one logical edit target
    V->>I: Refresh existing handle positions and visibility
    I->>I: Convert device-pixel gaps through the full item transform
    Note over V,I: No geometry or undo step changes
```

A note edit or move advances the scene paint revision. The next contour paint
refreshes its retained annotation exclusion; the computed sun-hours field remains
unchanged. Labels and succession tags share one foreground collision pass.

## Canvas preview and repaint reuse (#847, #878)

```mermaid
sequenceDiagram
    participant U as Pointer move
    participant V as CanvasView
    participant S as CanvasScene
    participant I as Snap index
    U->>V: Move rectangle preview
    V->>S: Read paint revision
    alt Revision changed since last snap query
        V->>I: Rebuild from current objects
    else Preview only
        V->>I: Query retained index
    end
    V->>S: Update preview rectangle
    S-->>V: Queued changed (paint revision unchanged)
    V->>V: Reuse kept grid and label picture
```

The first partial paint after a real edit refreshes the grid's visible layer.
A minimap refresh keeps viewport item-cache modes; its scoped render cap selects
the whole-item style clip. Bounds, phases and measured counts are in §8.37.

## Committed panel edits, persistence and history (PR #566)

```mermaid
sequenceDiagram
    participant U as User
    participant P as Panels / inline annotation editors
    participant H as CommandManager
    participant S as ProjectManager
    U->>P: Edit numeric or text field
    P->>H: Execute snapshot command / coalesce numeric tick
    U->>H: Undo or Redo
    H->>P: before_history_navigation
    P->>H: Commit active text and end numeric gesture
    P->>P: Finish pending annotation, keep text or withdraw empty pair
    H->>H: Select and apply current history entry
    H->>P: history_navigated
    P->>P: Refresh model values without committing
    U->>S: Save
    S->>P: before_save
    P->>H: Flush active editors
    S->>S: Serialize committed plan and atomically persist
```

The GUI discard guard and Agent API new/open dirty guards flush the same editors
before checking dirty state. A typing pause or selection change also commits notes;
opening 3D never commits estimated dimensions. `CanvasScene.update_dimension_lines`
derives position-lock badges from FIXED constraints independently of panel selection.
Pins: the two package integration files named in section 8.32.

## Fixed toolbar startup (PR #556 manual acceptance, ADR-062)

```mermaid
sequenceDiagram
    participant A as Application
    participant S as UiStateStore
    participant W as Main window
    A->>W: Build drawing toolbars and dedicated Plan & Sun row
    A->>S: restore_geometry(restore_window_state=False)
    S->>W: Restore window bounds, retain application toolbar topology
    A->>S: Restore main splitter proportions
    A->>W: Apply permanent/feature toolbar visibility
```

Legacy toolbar layout bytes remain in settings for compatibility. They cannot
replace the fixed rows or squeeze Plan & Sun beside the drawing tools.

## Live sun evaluation and document replacement (ADR-056 / ADR-062)

```mermaid
sequenceDiagram
    participant U as User
    participant A as Application / SimClock
    participant H as Heatmap controller
    participant W as Worker
    participant C as Sun coordinator
    participant D as Shared Diagnostics / MCP
    U->>A: Select the single calendar date
    U->>H: Enable Hours of Sun
    H->>W: Immutable casters + receivers at canonical soil elevations
    W->>W: Slice casters above each exact receiver elevation
    W-->>H: Ground grid + self/holder-excluded soil-plane receiver minutes
    H->>H: Check generation and complete signature
    H-->>C: Exposure changed
    C->>D: Cached mismatch / unavailable records
    U->>A: Move caster or edit geometry
    A-->>C: Scene or command change
    A->>H: Withdraw stale measurements immediately (keep dated preview)
    A->>A: Debounce collection of the latest exposure snapshot
    A->>H: Cancel obsolete work, request latest after worker retirement
    H->>W: Compute latest exposure inputs
    C->>D: Clear warnings, publish unavailable state
    U->>A: New / validated Open / recovery / agent lifecycle
    A->>H: document_replaced before item teardown
    H->>W: Cancel, retain ownership until finished
    H->>H: Clear overlay and cached results
    W-->>H: Possible queued old success
    H->>H: Reject unwanted / old-generation result
```

Prevalidation load failure emits no document replacement and preserves the active valid result. Time-only changes preserve daily exposure; date changes retain the labelled old preview while requesting the current map. Document replacement and location/grid changes clear old imagery. Diagnostics and canopy reads never launch a worker.

Receiver elevation comes from `item_base_cm`, including its visible-parent and
containment rules. Equal elevations share a shadow sweep; elevations are never
rounded, because that can discard an obstacle still above the plant's soil plane
(#641). The ground heatmap remains a ground measurement. For a caster solid
`[base, top]`, discard it when `top <= elevation`; otherwise use base
`max(0, base - elevation)` and height `top - max(base, elevation)`.

## 6.1 Drawing Workflow

```mermaid
flowchart TD
    A([User selects tool<br/>e.g. Rectangle Tool])
    A1[ToolManager activates RectangleTool]
    A2[Canvas cursor changes to crosshair]
    B([User clicks first point on canvas])
    B1[Tool captures start coordinate<br/>scene coords]
    B2[Preview rectangle drawn<br/>rubber band]
    C([User clicks second point<br/>or drags])
    C1[Tool calculates final geometry]
    C2[Creates AddObjectCommand<br/>with Rectangle data]
    C3[Command pushed to UndoStack]
    C4[Command.execute creates<br/>RectangleItem in scene]
    C5[Scene emits objectAdded signal]
    C6[Properties panel updates<br/>if auto-select enabled]

    A --> A1 --> A2 --> B
    B --> B1 --> B2 --> C
    C --> C1 --> C2 --> C3 --> C4 --> C5 --> C6
```

### 6.1.1 Shift selection and editing handles (#522)

```mermaid
sequenceDiagram
    participant V as CanvasView
    participant T as SelectTool
    participant Q as Qt scene / handle
    V->>T: Left press with Shift and raw scene position
    alt Topmost hit is an interactive drag handle
        T-->>V: Unhandled
        V->>Q: Deliver press normally
        Q-->>V: Handle grabs mouse
        V->>V: Track handle for dropped-grab recovery
    else Topmost hit is a canvas object or passive overlay
        T->>T: Find first selectable item under cursor
        T->>Q: Toggle selection if a target exists
    end
```

With no selectable target the tool returns unhandled and Qt applies its normal
empty/locked-item behavior. Handle release registers the existing single edit
command; selection toggles do not create history entries.

### 6.1.2 Plant Grid placement

The first canvas click captures the anchor and opens the dimensions and plant
dialogs. The next click fixes the initial extent. The view paints the draft and
its handles in the foreground while the tool keeps the rectangle, orientation,
and plant size in memory. The control strip's size, column-spacing, width and
height fields are units-aware and typed; a snapped move, resize, rotation or
size drag updates the same draft (whole-centimetre spacing on resize). The
strip is placed by `ViewportOverlay` from the draft's anchor, never from the
paint. Switching tools, pressing Escape on the canvas, or replacing the plan
ends the draft without creating any items. A pinch during an existing draft
cancels only the pending pointer edit and restores the strip's values. A modal
reply from a replaced document is discarded.

On confirmation the tool maps each cell centre from grid coordinates to the
scene. If all centres fit the plan, the grouping question offers Yes, No, or
Cancel. Cancel returns to the draft. Yes or No creates the plants through
`CreateItemsCommand`, which reconciles bed membership at the resulting centres.
Yes adds `GroupCommand` to the same undo step. The new plants, or their group,
are then selected, as after a single drop. Moving that group reconciles every
plant's bed link in the same undo step, and a bed inside the group keeps its
linked plants without a second move delta. Escape is handled by the view's
single Esc rule (#829): the view returns to Select, and the tool's `cancel()`
discards the draft. The draft is painted through `BaseTool.paint_foreground`
(ADR-082).

## 6.2 Save/Load Flow

Species assignment uses one command for metadata, footprint and sprite identity.
On undo/redo, the existing stack-change refresh updates Plant Details from the
current item. Removing the last species record clears and hides the profile name,
thumbnail, links, attribution and source tooltip along with the form; redo restores
them. The selected plant remains available to Create Custom when it has no species.

### Save

```mermaid
flowchart TD
    S0([User triggers Save<br/>Ctrl+S])
    S1[ProjectManager.save]
    S2[Serialize all scene objects to JSON]
    S3["Include: layers, objects, metadata,<br/>background images (base64)"]
    S4[Write to .ogp file<br/>atomic write via temp file]
    S5[Status bar shows 'Saved']

    S0 --> S1 --> S2 --> S3 --> S4 --> S5
```

### Load

```mermaid
flowchart TD
    L0([User opens .ogp file])
    L1[ProjectManager.load]
    L2[Parse JSON, validate version]
    L3[Clear current scene]
    L4[Reconstruct layers]
    L5[Reconstruct objects<br/>create QGraphicsItems]
    L6[Reconstruct background images]
    L7[Fit view to content]
    L8[UndoStack cleared<br/>fresh session]

    L0 --> L1 --> L2 --> L3 --> L4 --> L5 --> L6 --> L7 --> L8
```

## 6.3 Plant API Integration Flow

```mermaid
flowchart TD
    Start([User searches for plant species])
    Custom{Custom library<br/>has any matches?}
    Trefle{Trefle.io<br/>returned results?}
    Perenual{Perenual<br/>returned results?}
    Perma{Permapeople<br/>returned results?}
    Bundled{{Found in bundled DB?<br/><i>not yet implemented</i>}}
    Return([Return combined<br/>search results])
    Confirm{User confirms<br/>a result?}
    Detail[Fetch full detail record<br/>via get_by_id per provider]
    Assign([Assign to plant])

    Start --> Custom
    Custom -->|limit reached, stop| Return
    Custom -->|room left| Trefle
    Trefle -->|yes| Return
    Trefle -->|no| Perenual
    Perenual -->|yes| Return
    Perenual -->|no| Perma
    Perma -->|yes| Return
    Perma -->|no| Bundled
    Bundled --> Return
    Return --> Confirm
    Cancelled([Dialog closed,<br/>no plant assigned])
    Confirm -->|cancel| Cancelled
    Confirm -->|yes| Detail
    Detail --> Assign
```

**Custom library first, then Trefle → Perenual → Permapeople (issue #297,
corrected 2026-08-10):** `PlantAPIManager.search()` always searches the
user's local custom-plant library first (the `Custom` node) -- if it alone
meets the result limit, the search stops right there with no API call at
all; otherwise each provider is tried in order and the first to return any
results wins, with results concatenated onto whatever the custom library
already contributed. **Custom-library results are never deduplicated against
API results** -- a stale or bogus custom entry sharing a name with a real
species is returned (and, before this fix, displayed identically) alongside
it; every result row in `PlantSearchDialog` now carries a visible
data-source label (`plant_source_label()`, shared with the properties
panel) so the two can be told apart. See the #297 update in
`docs/11-risks-and-technical-debt/README.md` §11.4 for the incident this
corrected. The `Bundled` branch predates this fix and remains aspirational --
see `manager.py`'s `# TODO: Add bundled database client` and the #296 entry
in the same §11.4.

**Search vs. detail data (issue #297):** `search()` results (the `Return`
node above) are sparse for most providers -- Trefle's in particular omits
`growth`/`specifications`/`foliage` entirely, leaving sun/water/pH/nutrient/
foliage at UNKNOWN/None. `PlantSearchDialog` fetches the richer per-species
record via `PlantAPIManager.get_by_id()` only once the user **confirms** a
result (the `Confirm`/`Detail` nodes) -- not per browsed row, to avoid one
extra request per visible search result against rate-limited free tiers. A
failed detail fetch falls back to the sparse result rather than blocking the
assignment -- **quietly** (no warning) when the provider signals "no richer
detail exists for this record" (Perenual's free-tier paywall, or a Trefle
record with a null `main_species`), **with a user-facing warning** for a
genuine failure, so a real error can't silently reproduce #297's own
symptom. A successful fetch is **merged** onto the search result (a generic
field-by-field overlay: the detail response's value wins unless it's at the
field's default or `None`) rather than swapped in wholesale. The `Confirm
-->|yes| Detail` edge is simplified: a result whose `data_source` isn't one
of the three online providers (`custom`, or a future `bundled`) skips the
fetch entirely, since neither has an online detail endpoint.

### 6.3.1 Satellite Background Loading

The File → Load Satellite Background… path resolves its credential at the application boundary: a non-empty Preferences value (`api_keys/google_maps_key`) wins, otherwise `OGP_GOOGLE_MAPS_KEY` from the process environment is used. `main.py` supports the project-root `.env` in source runs and an adjacent `.env` in packaged runs. The menu action is enabled from this same resolver and is refreshed after Preferences is accepted. When the dialog opens, the resolved key is passed explicitly to the JavaScript bridge and the background fetch worker; it is never part of the project snapshot or serialized image metadata.

While the Static Maps request is in flight, closing or rejecting the picker requests worker interruption and leaves the dialog alive until the worker's terminal signal has been processed; the GUI thread never joins a network-bound worker. The main window also tracks the modal picker so application shutdown follows the same asynchronous path. Unexpected worker failures stay generic in the dialog, while a traceback scrubbed of the resolved key is written to the module logger for diagnosis.

When the Static worker fails with a classifiable EEA 403 (issue #346), the dialog offers the **JS-API view capture** path; a “Capture view” button also makes it available at any time with a drawn rectangle. Capture is a GUI-thread choreography with no worker (issues #346/#347): Python picks the best integer zoom + pan grid (`pick_capture_zoom_and_grid`, 0.85 viewport margin, 3×3 cap) and drives a two-phase page choreography. Phase 1 (`window.beginCaptureChrome` → hides toolbar/hint, `disableDefaultUI`, hides Google's attribution element for the capture only) reports the **capture profile** through the bridge (`captureReady(token, −1, dpr, cssW, cssH)` — frame index −1), pinning the real viewport + dpr. Phase 2 (`window.beginCaptureFrames` with the derived frame centres) settles one frame at a time (`setCenter`+`setZoom`, wait for `idle` + `tilesloaded`, 15 s JS timeout); the page reports readiness per frame (`captureReady(token, i, z, dpr, cssW, cssH)`, token first — the echo of the capture generation) and Python grabs the `QWebEngineView` widget — metadata crosses the bridge, pixels never do. Each grab is blank-checked (per-cell luminance analysis — a partial tile strip counts as a failure) and retried up to `FRAME_RETRIES = 2` (`retryCaptureFrame`); a mid-capture window resize is refused; the frame-0 grab is additionally ruler-gated against the profile dpr (`layout.dpr`) — the value the mosaic geometry and result scale are actually built from — so a falsy profile report or a cross-monitor DPI change between profile and first frame is refused, never silently mis-scaled. After the last frame the grabs are stitched (`stitch_frames` — whole css-pixel steps, integer grabbed-pixel paste offsets, seam-free by construction), the mosaic is cropped to the bbox through the same `crop_image_to_bbox` seam the Static path uses, exactly one attribution strip is baked (`bake_attribution`), and the result flows to the application as a standard `FetchResult` with `tile_grid=(cols, rows)`, `source="google_js_view_capture"` and `attribution`; `BackgroundImageItem.from_fetch_result` persists both as additive `geo_metadata` keys. The single-frame flow is the same choreography with a 1×1 grid. A 20 s Python watchdog (re-armed at every choreography step) and the generation counter guard against a lost page/bridge.

**Set Georeference and the address lookup (#1041 Part 2, ADR-088).** File > Set Georeference... opens `GeoreferenceDialog` on the stored georeference. The menu handler gives it a Google key only when *Allow address lookup* is ticked in the preferences and a key resolves; the dialog then shows an Address row, and a click on *Look up* starts one worker that calls `geocode_address(..., enabled=True)`. The result fills the latitude and longitude fields and nothing else. OK runs the `set_georeference` operation, one undo step; an unchanged OK pushes none. The status-bar readout recomputes on every cursor move, georeference change and north change.

**Import, georeference binding and undo (#1041, ADR-086).** The menu and the agent's `load_satellite_background` apply the fetched picture through ONE operation, `ui/operations/network.apply_satellite_background`. It builds a single `CompoundCommand`: delete the old background images, resize the canvas to the picture, add the new picture centred, and, when the import binds, add the georeference (the picture's raster centre lat/lon as the anchor, the picture's `bbox_nw`/`bbox_se` corners keeping their own lat/lon via per-axis `cm_per_meter_x/y`, `rotation_deg` cancelling the plan's north, locked to that north). The menu always binds. The agent binds only with the additive `bind_georeference=true`; the published four-argument call keeps its pre-#1041 behavior and leaves the georeference alone. Both entry points end in the same state when they bind, and one undo (Ctrl+Z or the `undo` tool) restores the old images, the old canvas size and the old georeference, or none.

When a binding import meets a plan that already has a georeference, the menu asks before the picker fetches a billable picture:

```mermaid
sequenceDiagram
    participant U as User / agent
    participant E as Menu handler / load_satellite_background
    participant O as apply_satellite_background
    participant S as Undo stack

    alt bind_georeference and the plan has a georeference
        E->>U: GUI: "Update georeference?" question
        U-->>E: Yes -> bind_georeference=true, replace_georeference=true / No -> stop, nothing changes
        Note over E: agent: passes bind_georeference=true itself, and<br/>replace_georeference=true if a georeference exists, otherwise<br/>prepare_satellite_background refuses (georeference_exists) before any request
    end
    E->>O: picture + bind_georeference + replace_georeference
    O->>O: refuse georeference_exists again if a georeference appeared during the fetch
    O->>S: ONE CompoundCommand (old images out, canvas resize, picture in, georeference when bound)
    S-->>U: one undo restores pictures, canvas size and anchor together
```

## 6.3.2 Agent API reads/writes: layers, shapes, geometry, and history

Every tool reaches its operation by name through one dispatcher (#813, ADR-084):

```mermaid
sequenceDiagram
    participant A as MCP client
    participant H as Tool handler (server thread)
    participant P as OperationDispatcher.call
    participant C as AgentHost.call_operation
    participant D as AgentHost.dispatch
    participant R as OPERATIONS registry
    participant G as run_on_main / SunExportGate / retry
    participant Q as Operation body (Qt main thread)
    participant U as Undo stack

    A->>H: tools/call (write tools: token checked first)
    H->>P: providers.call("name", **params) via anyio.to_thread
    P->>C: run(name, **params)
    C->>R: OPERATIONS[name].bind(**params) (named arguments only, a TypeError before anything runs)
    C->>D: dispatch(name, bound params)
    D->>R: OPERATIONS[name] -> OperationSpec
    alt waits_for_sun_map (render, export_pdf)
        D->>G: SunExportGate.run_worker(bridge, body)
    else retry_codes (render_3d: warming_up)
        D->>G: run_on_main(body, timeout_s), asked again until AGENT_BUILD_WAIT_S
    else every other operation
        D->>G: run_on_main(body, timeout=spec.timeout_s)
    end
    G->>Q: spec.fn(op_context, **params)
    Q->>U: execute ONE command (none for a read or a declared not_undoable)
    U-->>Q: undo metadata
    Q-->>G: plain dict / OperationRefused
    G-->>H: result or exception
    H-->>A: curated schema / tool error
```

The app's dispatcher comes from `AgentHost.build_dispatcher()`. A server without the app
(`--selftest`, the surface snapshot, tests) serves `providers.stub_dispatcher(...)`, which
answers only the operations it is given and refuses every other one (#826). A tool asks the
dispatcher nothing else but a capability (`has("render_3d")`, `has("get_plant_lists")`) and
the prompt's `plan_date`.

The GUI's Delete key runs the same body, `ui/operations/objects.delete_items`, as
`delete_object`, and it is ONE undo step:

```mermaid
sequenceDiagram
    participant V as CanvasView._delete_selected_items
    participant O as objects.delete_items
    participant C as CommandManager

    V->>V: top-level selection, then ask "Delete bed and plants / Keep plants"
    V->>O: delete_items(ctx, items, delete_contained_plants, note_commands)
    alt delete_contained_plants and a contained plant is on a locked layer
        O-->>V: OperationRefused("contains_locked", ...)
        Note over V,O: its translated text, the plan and the undo stack are unchanged
    else Keep plants (delete_contained_plants=False)
        O->>O: the child is NOT added, the bed alone is deleted, the plant stays
        O->>O: walk selection_tree: constraints of every member with an item_id, journal pins
        O->>C: execute(CompoundCommand[RemoveConstraintCommand..., DeleteItemsCommand, DeleteJournalNoteCommand...])
    else Delete bed and plants
        O->>O: add contained plants and linked roof ridges
        O->>O: walk selection_tree: constraints of every member with an item_id, journal pins
        O->>C: execute(CompoundCommand[RemoveConstraintCommand..., DeleteItemsCommand, DeleteJournalNoteCommand...])
    end
    Note over C: named after the delete, one Ctrl+Z restores items, constraints and notes
```

Layer reads are unauthenticated and expose stable UUIDs. Layer mutations use
the existing command classes, so moving an object or deleting a layer is one
undo step and undo restores the original layer assignment. Switching the
active layer is session state and has no undo entry. `create_object` validates
the shape family off the Qt thread, then invokes the loader's
`_deserialize_item_core` on the Qt thread and submits the item to the same
creation command used by the GUI. A `HOUSE` also receives its linked ridge in
the same `CreateItemsCommand`; a following Ctrl+Z removes both. Plant
parenting and active-layer assignment happen inside that same create operation.
The authenticated `undo`/`redo` tools use the same `CommandManager` as the GUI:
one call pops or reapplies exactly one command, returns the command description
and post-call stack state, and refuses an empty stack explicitly. Project load
uses a centralized serialized-document-item predicate, so a same-scene reload
cannot retain a stale callout/curve while compare and dimension overlays keep
their own cleanup owners.

For D2.6, `get_geometry` takes the same main-thread hop but performs no command:
it resolves the live item, maps current vertices/curve points through
`mapToScene`, and returns the constraint graph records that reference it. The
absolute-position and vertex writes validate on that same main-thread provider
before touching `CommandManager`. `set_object_position` converts the requested
centre to a delta and enters the complete move orchestration; vertex writes build
the canonical `MoveVertexCommand`/`AddVertexCommand`/`DeleteVertexCommand`.
A constrained item returns at the shared preflight with its constraint type/id
and therefore produces no command, no dirty signal, and no partial scene change.

## 6.4 Export Flow

```mermaid
flowchart TD
    Start(["User triggers Export<br/>File → Export as PNG/SVG"])
    Dlg[Export dialog shown<br/>format, DPI, options]
    Conf[User configures and confirms]
    Fmt{Format?}

    PNG["QGraphicsScene.render → QImage → PNG<br/>options: DPI 72/150/300, grid on/off"]
    SVG["QSvgGenerator renders scene<br/>options: annotations on/off"]
    CSV[Iterate plant objects<br/>extract metadata → write CSV]

    Done([File written])

    Start --> Dlg --> Conf --> Fmt
    Fmt -->|PNG| PNG --> Done
    Fmt -->|SVG| SVG --> Done
    Fmt -->|CSV| CSV --> Done
```

## 6.5 Undo/Redo Flow

```mermaid
flowchart TD
    A([User performs action<br/>e.g. move object])
    A1["Tool creates MoveObjectCommand<br/>(obj, old_pos, new_pos)"]
    A2[UndoStack.push command]
    A3[command.execute applies the change]
    A4[Redo stack cleared<br/>new branch]

    B([User presses Ctrl+Z<br/>Undo])
    B1[UndoStack.undo]
    B2[command.undo reverses the change]
    B3[Command moved to redo stack]

    C([User presses Ctrl+Y<br/>Redo])
    C1[UndoStack.redo]
    C2[command.execute re-applies the change]
    C3[Command moved back to undo stack]

    A --> A1 --> A2 --> A3 --> A4
    A4 --> B
    B --> B1 --> B2 --> B3
    B3 --> C
    C --> C1 --> C2 --> C3
```

## 6.6 Auto-Save Flow

```mermaid
flowchart TD
    T([Timer fires every N minutes<br/>configurable])
    Dirty{Unsaved<br/>changes?}
    Skip([Skip])
    Flush["Live ProjectManager.before_save<br/>flush pending property edits"]
    Build["ProjectManager.recovery_dict<br/>canonical _build_project_data<br/>scene + all plan stores + dragged pins"]
    Ser["Atomic write + recovery metadata<br/>beside saved plan, or system temp for untitled<br/>leave filename, dirty state and recent files unchanged"]
    Manual[On successful save or explicit discard<br/>remove snapshots owned by this document]

    T --> Dirty
    Dirty -->|no| Skip
    Dirty -->|yes| Flush --> Build --> Ser --> Manual
```

```mermaid
flowchart TD
    Boot([On startup: untitled temp snapshot<br/>and adjacent snapshots of ten recent plans])
    Open([GUI opens an original:<br/>check its adjacent snapshot])
    Check{Auto-save<br/>files found?}
    Prompt["Prompt user:<br/>'Recover unsaved changes?'"]
    Load["Load one complete recovery<br/>untitled and dirty; retain its source until save"]
    Keep[Keep snapshot on disk<br/>open original only when explicitly requested]
    Del[Delete only the explicitly discarded snapshot]
    Done([Continue])

    Boot --> Check
    Open --> Check
    Check -->|no| Done
    Check -->|yes| Prompt
    Prompt -->|Yes| Load
    Prompt -->|No| Keep --> Done
    Prompt -->|Discard| Del --> Done
    Load --> Done
```

Discovery ignores snapshots older than their original and never deletes candidates.
The modal prompt is shared by startup and GUI open; reentrant startup cannot show
another prompt or replace an accepted recovery. The Agent API's non-modal loader
does not choose recovery on its caller's behalf. Cleanup tracks paths the current
document wrote or explicitly adopted, rather than deriving a path from the newly
loaded/saved filename. Save As therefore removes the previous untitled snapshot
without deleting a destination plan's pending recovery. Writes reuse a per-document
UUID filename, preserving deferred or foreign snapshots; discovery includes legacy
fixed filenames and offers the newest matching version (#797, PR #932 manual test).

## 6.7 Agent Task and Soil Requests (US-D3.3/D3.4)

```mermaid
sequenceDiagram
    participant Client as MCP client
    participant Server as MCP/asyncio thread
    participant App as Qt main thread
    participant Service as Task/soil service
    participant Commands as CommandManager
    Client->>Server: Read tool or guided prompt
    Server->>App: anyio worker -> MainThreadBridge
    App->>Service: Snapshot/generate requested period or resolve effective soil
    Service-->>App: Tasks or record + source + matching history
    App-->>Server: Curated plain payload
    Server-->>Client: Typed result envelope or rendered prompt
    Client->>Server: Manual-task or soil-test write
    Server->>Server: Check write token
    Server->>App: MainThreadBridge
    App->>App: Validate all inputs before mutation
    App->>Commands: execute one existing command
    Commands-->>App: Mark dirty and refresh views
    App-->>Client: Result, one undo reverses the write
```

The soil prompt extracts one bed from the status/mismatch envelopes. Calendar
generation selects a year independently of `today`; urgency uses `today` after
the full requested period is generated. Refused writes return an error without
changing project data or either undo/redo stack.

## 6.8 Sim clock fan-out (Phase 17 L1.0, ADR-053)

The sun toolbar's write path into the one `SimClock`, and one fan-out. A
time-of-day change takes only the right-hand path; a date change takes both, the
date path first. Since Phase 17 L2 (#386) the 3D view writes the clock in two more
places, both the user's action: the day sweep (the time of day, sunrise → sunset,
given back afterwards) and the growth jump (+1/+3/+10 years on the date, and "Back") —
§6.10. Since Phase 17 L5 (#389, ADR-070) Animate plays either THE DAY — the time of day,
through `datetime_changed` as below, wrapping at midnight onto the same date — or THE YEAR:
the plan date, through the toolbar's `date_requested` → `SimClock.set_date` (the time of
day kept), so the date path below runs on every step and the 3D regrowth keeps its
throttle (`core/playback.py` is the arithmetic of one step; the toolbar writes nothing
else).

```mermaid
flowchart TD
    U([User drags the time slider,<br/>picks a date, or Animate ticks])
    T["SunSimToolbar.datetime_changed(naive wall reading:<br/>picker date + slider time)"]
    W["GardenPlannerApp._on_sun_sim_datetime<br/>→ SimClock.set_datetime(wall) — stored as given"]
    N{"Instant changed?"}
    X([No-op: nothing emitted])
    D{"plan_date changed?"}
    DC["date_changed(plan_date)<br/>_on_sim_date_changed"]
    H["Heatmap for another day shown OR result pending<br/>→ clear(); button unchecked"]
    R["3D shown → Scene3DController regrows the dated plants<br/>(growth at plan_date; at most once per 500 ms<br/>while the date keeps changing, L1.9)"]
    IC["instant_changed(SimChange)"]
    O["SunShadowController._on_clock_changed<br/>enabled → recompute (sun at utc, growth at plan_date)"]
    M["_on_sim_instant_changed:<br/>toolbar mirrors wall time (signals blocked);<br/>Scene3DController: a light-only pass (sun at utc)"]

    U --> T --> W --> N
    N -- no --> X
    N -- yes --> D
    D -- yes --> DC --> H --> R --> IC
    D -- no --> IC
    IC --> O --> M
```

**The north-change fan-out (#663).** One plan angle, one write path, one update per
solar consumer. The command validates before mutating; a rejected value never reaches
the signal. A heatmap computed for the old frame is cleared (or refused by its
snapshot); no object is rotated.

```mermaid
flowchart TD
    U([File &gt; Set North Orientation…<br/>or undo / load / new])
    C["SetPlanNorthCommand (one undo step)<br/>→ ProjectManager.set_north_angle"]
    S["north_angle_changed(angle)"]
    L["GardenPlannerApp._on_north_angle_changed"]
    A["CanvasView.set_north_angle<br/>→ viewport N arrow turns"]
    D["SunShadowController.schedule_recompute<br/>→ 2D overlay at scene_azimuth"]
    E["SunExposureCoordinator.schedule<br/>→ validate geometry only if a measurement exists<br/>→ plant badges and evaluations"]
    H["live map on: schedule a new day<br/>off: clear the old map and toolbar"]
    W["Workspace.north_changed<br/>→ 3D relight; AnalysisController compass/sun path"]
    U --> C --> S --> L
    L --> A
    L --> D
    L --> E
    L --> H
    L --> W
```

**The forecast fan-out (L5.3).** The calendar and MCP share one `ForecastHolder`. Its days reach the 3D view's Today's Weather as `(ISO date, WMO code)`, with
the `(lat, lon)` they were fetched for:

```mermaid
flowchart LR
    C(["Weather → Today's Weather; while it is chosen,<br/>a new location — also the one a new or<br/>opened document brings (the same coordinates: nothing)"])
    W["Workspace.forecast_wanted"]
    P["PlantingCalendarView.request_forecast<br/>(the weather part of refresh; tab may be hidden)"]
    M["weather_forecast (token required)"]
    M -->|refresh| F
    M -->|poll| S["Read held state without I/O"]
    F["ForecastHolder worker and cache (Open-Meteo) — another place<br/>cancels and disconnects the old fetch"]
    R["forecast_days_ready(place, days) — days EMPTY without a<br/>location or after a failed fetch"]
    L["Workspace.set_weather_forecast →<br/>WorkspaceLivingCoordinator (another place's: dropped)<br/>→ LookController.set_todays_weather<br/>(the plan date's code, only while the plan date is today)"]
    C --> W --> F --> R --> L
    P --> F
    E["Soil edit or history change"] --> D["refresh_plan_data (local chart and dashboard)"]
```

A replaced document only FORGETS the forecast (`CanvasScene.document_replaced` comes while the
old document's location is still set: an ask there fetched the old place's forecast, which then
landed on the new plan — its strip, its frost alerts and Today's Weather). The new document's
`location_changed`, which always follows a new, opened or recovered document, asks. Every
`location_changed` also moves the weather widget at once (`PlantingCalendarView.follow_location`)
— visible or not, fetching nothing — so a fetch still on its way for the old place is cancelled
and disconnected (PF-LIF-12).

A write from inside any listener raises `RuntimeError`: the remaining listeners
would otherwise receive a stale change. Every listener runs even when one raises,
and `instant_changed` is delivered even when a `date_changed` listener failed; the
first error is re-raised afterwards.

## 6.9 The 3D workspace: an edit, the first open, a new document, the close (Phase 17 L1.3 / L1.9, ADR-060)

The 3D view of every main window since L1.9 (there is no switch). Four flows. The GUI thread
reads the canvas and owns the sink; since #452 the MESHES of changed items may be built on one
worker lane (`SceneSync.prepare`), whose answer reaches the sink through `apply(prepared=...)` on
the GUI thread. Qt renders the 3D window on its own thread.

**An edit while 3D is visible** — one pass per turn of the event loop, whatever announced it:

```mermaid
sequenceDiagram
    participant U as User / tool
    participant C as CommandManager
    participant S as CanvasScene
    participant K as Scene3DController
    participant Y as SceneSync
    participant E as Quick3DSink → host
    U->>C: execute(command)
    C->>S: change items or set the plot surroundings
    opt Surroundings changed (ADR-093)
        S->>S: invalidate paint and plan revisions, repaint exterior
        S-->>K: plan_changed (new ground and plinth)
        S-->>PropertiesPanel: surroundings_changed → refresh the unselected plan summary
    end
    C-->>K: stack_changed → mark_dirty()
    Note over K: posts ONE pass event (normal priority)
    S-->>K: changed (queued by Qt) → mark_dirty(): rides with it
    K->>K: pass event → snapshot_steps(scene, plan_date), 4 ms slices
    Note over K: a heavy pass builds its changed geometry on the lane (#452)
    Note over K: the snapshot ends with with_context(records):<br/>door wall, lawn cut-outs and blade share (L4)
    K->>Y: apply(records, sun, ground)
    Y->>E: begin · the minimal calls · commit
    Note over Y,E: A fill-only edit on an explicit flat roof updates its cap material.<br/>The roof geometry stays in the sink.
    K-->>K: applied(TickReport: diff, times, retired)
    Note over E: Qt draws the next frame on its render thread
```

A time-of-day change takes a shorter path: `instant_changed` → one `set_sun`, no snapshot. With
the 3D pane hidden, `mark_dirty()` sets a flag and nothing else happens.

Since L4 (#388, ADR-065) the snapshot's last step writes the params one record needs from
the others (`core/scene3d/context.py`). A move of a house along its path keeps its door
wall, so it stays one `update_transform`; a terrace moved across a lawn rebuilds the lawn's
blades (its cut-outs changed) but re-bakes only the terrace's tiles, because the bake ignores
these build-only params. During a drag the controller holds such a change back
(`Scene3DController._hold_context`, `CONTEXT_REBUILD_MIN_MS` = 400 ms): the first step's
cut-outs are applied at once, later steps move the terrace but keep the lawn's old
cut-outs, and one trailing pass applies the last. A record that becomes or stops being a
lawn is never held, and a held pass keeps the plan's blade budget (§8.29.12).

**The first switch to 3D or Split** — nothing of 3D exists before it:

```mermaid
flowchart TD
    A(["View → 3D View (Plan → Split) / Alt+2 / Alt+3 /<br/>the mode buttons / View → Workspace"])
    B["Workspace.set_mode: build the 3D pane (strip + stacked body)"]
    G["Init3DGuard.begin(): a marker of a dead process?<br/>→ compatibility flag on. Own marker written"]
    F["engine_factory(prefer_software): import quick3d,<br/>Quick3DHost + Quick3DSink; container into the pane"]
    X{"raised?"}
    M1["message in place of the view + 'Try Again';<br/>marker removed; state FAILED"]
    N["pane shown → 'Building the 3D view…'"]
    P["the label PAINTS → controller.set_active(True)<br/>(fallback 250 ms)"]
    T["catch-up pass: snapshot → apply;<br/>document_shown → the camera frames the plan"]
    H{"health poll (200 ms)"}
    R["first presented frame → marker removed;<br/>state RUNNING; poll every 2 s"]
    D["scene_graph_error → host closed; message<br/>'unavailable on this graphics device'"]

    A --> B --> G --> F --> X
    X -- yes --> M1
    X -- no --> N --> P --> T --> H
    H -- frames_presented ≥ 1 --> R
    H -- no graphics device --> D
```

A process that dies between "own marker written" and "first presented frame" leaves the marker:
the next session that opens 3D starts in compatibility mode and says so.

**A new or opened plan while 3D is visible:**

```mermaid
sequenceDiagram
    participant A as GardenPlannerApp
    participant S as CanvasScene
    participant W as Workspace
    participant K as Scene3DController
    participant E as engine
    A->>S: clear() / the committing phase of a load (never for an open that failed its validation)
    S-->>A: document_replaced → hours-of-sun map cleared, button unchecked (#428, ADR-056)
    S-->>W: document_replaced → document_changed()
    W->>K: document_changed(): plant shapes and outline memories dropped, dirty
    A->>S: the new document's items
    W->>K: set_active(False) — the pass is HELD
    W->>W: "Building the 3D view…" — the label paints
    W->>K: set_active(True) → one pass: a plain apply (remove what is gone, add what is new)
    K-->>W: document_shown → the camera frames the new plan, once
    K-->>W: applied(retired = the old plan's items)
    Note over W,E: the health poll, the pipeline quiet for 0.5 s:<br/>host.release_cached_resources()
```

**The ground of an edit** (L1.5, §8.29.5) — the bake rides the edit's pass; what its time
budget leaves is painted in ground passes, one per turn of the event loop:

```mermaid
sequenceDiagram
    participant K as Scene3DController
    participant Y as SceneSync
    participant B as GroundBaker
    participant E as Quick3DSink → host
    K->>Y: apply(records, sun, ground)
    Y->>B: bake(records, the diff, solid ids, plan) — 10 ms, at least one tile
    Y->>E: begin · the item calls · set_ground(tiles) · commit
    Note over K: ground_pending → a GROUND pass is owed (posted, like any pass)
    loop while tiles are pending (the view visible, no edit waiting)
        K->>Y: continue_ground() — no snapshot, no diff
        Y->>B: bake(records, no change) — the next tiles, nearest to the edit first
        Y->>E: begin · set_ground(tiles) · commit
        K-->>K: applied(TickReport: ground_pass, retired = replaced tile Models)
    end
```

**Closing the app with 3D visible** (or hidden, or never opened — the same path; L1.9 made it
the product's):

```mermaid
sequenceDiagram
    participant A as GardenPlannerApp.closeEvent
    participant W as Workspace
    participant K as Scene3DController
    participant L as LookController
    participant H as Quick3DHost
    A->>A: unsaved changes? (Discard / Save / Cancel) · Agent API stopped · heatmap worker joined
    A->>W: shutdown() — while the main window still exists
    W->>W: Split position saved · start marker removed (a clean close is not a crash)
    W->>L: shutdown() (its timers stopped, the host is not touched)
    W->>K: shutdown() — no pass, no timer, plan memories dropped, scene signals disconnected
    W->>H: close() — every Model destroyed, the window closed
    A->>A: UI state saved · autosave stopped and cleared · accept
```

Nothing of 3D is built on that path when 3D was never opened (no engine import at all), and it
ends with no Qt warning and no ERROR line in `app.log` in all three cases, from source and frozen
(`tests/integration/test_view3d_workspace_render.py`, G5).

## 6.10 Analyze in 3D: the drapes, the sweep, the jump (Phase 17 L2, ADR-063)

**The drapes fan in from the 2D side.** Nothing computes twice: the 3D view lays the 2D
side's own results on its ground, and the shared Hours of Sun has one owner.

```mermaid
flowchart LR
    SC["SunShadowController<br/>shadows_changed · drape_polygons()"] --> AC
    HM["SunHeatmapController<br/>computed(map) · exposure_changed"] --> AC
    LS["LiveSunMap<br/>enabled_changed · is_current()"] --> AC
    AC["AnalysisController<br/>(one per engine; paused while hidden)"]
    AC -- "SHADOWS: shadow_drape" --> SH["set_overlay('shade')<br/>multiplies the frame"]
    AC -- "SUN_HOURS: sun_hours_drape" --> DR["set_overlay('drape')<br/>blends over it"]
    AC -- "probe: minutes_at + band<br/>(only while is_current())" --> CARD["the card's place<br/>below the view"]
    LS -. "on (toolbar) / off (toolbar, document replaced)" .-> AC
    AC -. "on: drape → Hours of Sun on the Ground<br/>off: → what lay there before;<br/>menu follows" .-> MENU["Analyze menu"]
```

The 3D drape follows the shared Hours of Sun both ways (owner manual pass of PR
#584): switched on in the toolbar it replaces what lay on the 3D ground, switched off
what lay there before comes back, and a 3D view opened while it is on lays it as soon
as the pane shows (`connect_sources`).

**The day sweep** (the user's "Sweep the Day"):

```mermaid
sequenceDiagram
    participant U as User
    participant AC as AnalysisController
    participant C as SimClock
    participant H as Quick3DHost
    U->>AC: start_sweep() — remembers the time of day
    loop every 100 ms, 10 min of wall time
        AC->>C: set_time_of_day(t) (marked as its own write)
        C-->>AC: instant_changed
        AC->>H: set_overlay('drape', the map summed to t, ≤ 65,536 vertices)
    end
    alt the day ends / the user stops it / the engine goes
        AC->>C: set_time_of_day(remembered)
        AC->>H: set_overlay('drape', the whole map)
    else the user sets a time
        C-->>AC: instant_changed (not its own write)
        AC->>AC: ends — the user's time stays
    else the date changes
        C-->>AC: date_changed
        AC->>AC: timer stopped, a turn later set_time_of_day(remembered)
    end
```

**The growth jump** (+N years) takes exactly two frames, the user's action like the
click's pick: `jump` stops a running sweep, grabs the before-picture and moves the
clock's date; the pipeline's first pass that read the new date (`applied`) grabs the
after-picture and the wipe shows both in the view's place. A date the user moves
away from the target first drops the owed comparison; "Back" returns to the date
before the first jump.

## 6.11 The sky model: painted or atmosphere (Phase 17 L7, #391, ADR-048 addendum L7)

Choosing **Atmosphere with clouds** in Preferences never makes the GUI thread wait: the
cloud noise volume (about a second of numpy) is made on the look controller's worker,
and the painted sky shows until it is ready. A failure falls back to the painted sky
for the session.

```mermaid
sequenceDiagram
    participant P as Preferences (Save)
    participant LC as LookController
    participant W as worker "cloud-noise"
    participant H as Quick3DHost
    participant Q as Garden.qml
    P->>LC: reload_settings() → set_sky_model("atmosphere")
    alt software adapter, or an atmosphere failed before
        LC->>H: set_sky(painted sky) — the stored model is kept
    else the volume is not made yet
        LC->>W: submit(cloud_noise_rgba16f)
        LC->>H: set_sky(painted sky) — meanwhile
        loop every 50 ms (poll timer)
            LC->>W: done?
        end
        W-->>LC: the 64³ volume (or an exception → painted for the session)
    end
    LC->>H: set_sky(atmosphere sky) — the look's sky with model "atmosphere"
    H->>Q: buildSky(painted properties) — the light probe under both models
    H->>H: sky-view table for this sun (~0.1 s), gain, inputs
    H->>Q: buildAtmosphere(inputs, volume, table) — same GUI-thread turn, no frame between
    Note over Q: ONE AtmosphereSky per scene, made at the first call,<br/>then only written, drawn on screen (ScreenSpaceHalf),<br/>no light, no cube (PF-E3D-17), a painted sky only switches it off
    Q-->>H: built (a refusal → painted sky for the session)
```

A sun change while the atmosphere shows rebuilds the painted sky (its light), refills the
same sky-view table in place and writes the inputs, about 0.32 s of GUI thread in all
(painted alone about 0.12 s), which a playing day feels (#722); a painted sky is a fresh Texture pair
per build, and the environment re-binds its light
probe when the previous one is deleted (PF-E3D-16). A shader that compiles to nothing is
not seen at run time (PF-E3D-14; #720).

## Guild insertion and computed warning refresh

```mermaid
sequenceDiagram
    Owner->>Picker: Select template/species/centre and preview
    Picker->>Preflight: Resolve catalog, spacing, layers and boundaries
    Preflight-->>Picker: Valid command or actionable refusal
    Owner->>Commands: InsertGuildCommand (one history entry)
    Commands->>Scene: Canonical multi-plant creation and membership snapshots
    Scene->>Coordinator: Schedule debounced refresh
    Coordinator->>GuildService: Plain saved member snapshots
    GuildService-->>Coordinator: Required/present/missing function counts
    Coordinator->>Canvas: Idempotent cosmetic centre badge
    Coordinator->>Panels: Shared status and converted warnings
    MCP->>Scene: Read last computed warning snapshot
    Scene-->>MCP: Shared converter, English message and details
```

Cancel/refusal never executes the command. Undo restores an existing centre snapshot and removes new plants. Template-file saves replace only user files, not placed plan snapshots or undo history. Species search resolves filtered offline records before starting a background provider request; obsolete generations and closed dialogs discard completed responses.

Gallery drag/drop and gallery-click circle placement both construct plants through `ui/plant_creation.py::build_plant`. It resolves species metadata before semantic layer assignment, reads the current per-plan preference and uses the active layer when the matching layer is hidden, locked or absent. The existing creation command owns parentage and the single undo entry. Guild picker/editor/member rows translate catalog common names at display time through the shared `GalleryData` translation context; saved species keys, names and template snapshots remain language-independent. Explicit user object names take precedence over the translated catalog label.

### Constraint panel and pinned feasibility (#457)

Panel refresh resolves the current graph's object labels and satisfaction state,
then each ConstraintListItem selects an immutable presentation descriptor, translates
its templates and formats the target in metres or degrees. Delete still enters
RemoveConstraintCommand through the application signal; stack_changed refreshes rows
on execute, undo and redo. Templates are translated at rendering time, never cached
in a selected language.

Feasibility runs the existing Gauss-Seidel/Newton sequence. If every positional
variable is pinned, Newton evaluates the residual on that fixed state and returns
its actual error; it cannot overwrite an incompatible warm-start error with zero.
The probe preserves graph, input geometry and history. See ADR-012 and the A5 evidence.

**Scope (round-2 review).** A trial is restricted to the connected component the
proposed link joins, and it pins the same references the application will
(construction geometry, FIXED items, and B for the "A moves, B stays" rule). The
conflict dialog and the applied solve use that same scope, so an unrelated broken
component neither refuses a compatible link nor moves when the link is applied.
Reported satisfaction and the 0.1 cm coincidence/incidence band come from one
residual function (`incidence_error`).

### Constraint edge-length creation (#406)

A single click picks an edge, then the distance modal supplies the target. Polygon/polyline
edges use the existing endpoint solver. Rectangle edges bundle the existing canonical size
applier on AddConstraintCommand, preserving the scene center/pivot. Feasibility sees the
proposed canonical rectangle geometry; refusal or a probe error restores the exact snapshot.
The synchronous probe restores its snapshot before any modal event loop, so autosave cannot
see uncommitted geometry. Resizes that move a FIXED position, change an EQUAL dimension or
conflict with existing rows are refused; this path does not offer destructive Override.
Unrelated equal-height relations survive width changes. The normal trial solve,
command execution and graph row use one history entry; undo restores size and graph, redo
restores the same constraint identity. Cancellation/refusal creates no history entry.

## A1 input and download refusal paths (#453)

```mermaid
sequenceDiagram
    participant UI
    participant ProjectManager
    participant PlanIO
    participant Scene
    UI->>ProjectManager: open(candidate)
    ProjectManager->>PlanIO: strict read and numeric preflight
    alt invalid input
        PlanIO-->>UI: rejection before document replacement
    else valid input
        ProjectManager->>ProjectManager: prepare items, layers, constraints
        ProjectManager->>Scene: apply prepared document
    end
```

Save builds a detached candidate including journal positions, validates/encodes,
writes a sibling temporary file and replaces the destination. Only then do filename,
clean state, recent files and journal metadata advance. Autosave and season writes
reuse the same persistence boundary.

The update checker passes a complete release descriptor to the update bar. Its worker
downloads the bounded manifest, streams and hashes the installer, checks size/digest,
then emits a verified result. The UI rechecks cancellation and persisted bytes before
launch. Rejection and cancellation never reach process launch.

Linux startup creates QApplication, secures the settings backend, loads preferences
and constructs the main window. An ownership/permission failure exits with a visible
error before the preference and window steps.

## Viewing a plan at another date (US-F4)

Stepping a Plan & Sun calendar/time section first commits any pending editor text,
then computes a complete naive wall reading through SunSimToolbar's shared path
(PR #565). Day/month/year and hour/minute steps carry or borrow across larger units;
month/year steps retain the preferred day through short months. The toolbar mirrors
both editors and its slider with signals blocked, then emits datetime_changed once.
SimClock therefore receives the new date and time together. A minute crossing
midnight delivers one date_changed and one instant_changed; existing presence,
sunlight and 3D subscriptions consume the same state. Viewing does not alter plan
revision or history. Only the clock's absolute range stops navigation.

Global View -> 3D View selects the Garden Plan tab before showing Split from
Plan mode (#539). Workspace actions also return to Garden Plan and select their
requested mode: Alt+1 Plan, Alt+2 3D, Alt+3 Split. Existing 3D/Split views keep
their mode and camera. Walk's action owns its theme-aware icon (#537); Reset
and the shortcuts dialog obtain the Home key label from Qt's active translator
(#541).

The 3D controller receives the same date_changed signal as the 2D timeline.
If the date-regrowth interval has elapsed, it marks records dirty immediately;
otherwise it books one trailing timer. The trailing slot compares the current
date with the last snapshot date and stamps the throttle only when another
snapshot is owed (#542). A no-op preserves the earlier timestamp, so it cannot
defer a subsequent deliberate date pick. Instant changes still relight on every
step. See section 8.29.9 and ADR-060's L1 follow-up addendum.

```mermaid
sequenceDiagram
    participant Timeline
    participant SimClock
    participant App
    participant Scene
    Timeline->>SimClock: set_date(preferred day in month / Today)
    SimClock->>App: date_changed(local day)
    App->>Scene: refresh_timeline()
    alt Discrete date pick
        Scene->>Scene: call update() for all plants, even at constant spread
    else Timeline playback (§8.22)
        Scene->>Phenology: resolve SpriteSeason for plants at constant spread
        Scene->>Scene: call update() for these plants only if SpriteSeason changed or its cache was cold
        Scene->>Scene: call update() for plants whose spread changed
    end
    Scene->>Scene: refresh_growth_visuals() for selected plants (canopy selection/annotations)
    Scene->>Scene: apply layer and plant presence
    Scene->>Phenology: resolve uncached sprite layers on next paint
    Phenology-->>Scene: leaf density, bloom and ripeness select SVG layers
    Scene-->>Timeline: timeline_changed (read clock, update hidden count)
    App->>App: refresh Plant Details & Properties panels for plan date (#1309)
    App->>App: date-present data diagnostics, request latest map if enabled
    SimClock->>App: instant_changed (mirror exact date/time, 3D relights itself)
```

Plant Details validates planting/removal dates before executing one property command.
Execute/undo/redo reapplies presence without deleting an item. A document load applies
visibility after all items/layers exist. Save and Season Manager still serialize the
whole plan, including date-absent plants; visual exports render the current state.


With Hours of Sun checked, a changed exposure snapshot invalidates measurements and
queues the newest request after a short pause. A previous map stays visible with its
actual date and Updating label; the old worker is canceled, retained until finished,
and its late success is rejected. Only an accepted current result replaces the map
and feeds diagnostics. Daily animation changes lighting without scheduling this work.

A visual export pauses animation, requests current exposure, and waits without
blocking Qt event delivery. GUI cancellation or an API timeout abandons the export.
After readiness, document/revision/time/exposure are checked on Qt immediately before
rendering; the final counted export lease restores the prior animation state.

Print enters the same readiness gate before opening its preview and retains the
animation pause lease until the preview closes. Every paint revalidates the
document/date/exposure before touching the printer; failure rejects the preview.
Its legend names the shared plan date. Cancellation is a quiet return.

## Line appearance changes and history (#524–#526)

Properties or a context-menu action captures a `LineLook`, builds the selected
type/preset state, applies it once and registers a ChangePropertyCommand. The
command carries copied before/after values and the shared `apply_line_look`
callback. Execute/undo/redo restore exact values through that callback; normal
stack signals mark the plan dirty and invalidate the 3D snapshot. A preset is
applied when selected, not while restoring history. Geometry notifications precede
pen/preset mutation so Qt can retire the old scene/cache bounds. Panel destruction
does not invalidate the command callback. See crosscutting section 8.30.

## Plant Forge progressive upgrade and seasonal phenology (L3, #387, ADR-064)

`Scene3DController` first applies the existing fast silhouettes. After an applied
snapshot, `Workspace._on_applied` submits the current records, camera eye/forward,
plan date, latitude and frost dates to `ForgeWorker.submit_snapshot`. Climber
support is enriched from that same snapshot. The queue orders front-facing
plants before those behind the camera, then by eye distance.

The production worker synthesizes one plant on an executor thread; a GUI timer
polls the result and alone writes the engine sink. A document epoch and current
geometry/LOD checks reject superseded work. A scene reset (a fresh engine or a
recovery after a sink failure) also clears the queue through
`Scene3DController.scene_reset`, and a completion whose item the sink no longer
holds is dropped rather than applied (#718). A replaced/reset silhouette
invalidates the worker's remembered upgrade. Closing stops admission without
waiting on synthesis in the GUI; hiding pauses application. Orbit and walk
camera changes requeue distance LOD without requiring a plan edit.

A date-only seasonal change sends foliage density/tint/snow and independent
flower/fruit state to existing Models. Seasonal leaf removal also removes its
shadow; X-ray fading retains its separate shadow-preservation policy. Growth
changes still rebuild geometry through the shared controller. Harvest uses the
instance snapshot's week offsets and the shared day-level calendar calculation,
including frost anchors in other years. A fruiting annual keeps its ripe fruit
after the harvest window until its cycle's first fall frost or the end of its
consecutive `fruit_months` run (#1311), without moving the harvest task window.
Southern latitude shifts illustrative seasonal months, never already-local
recorded frost dates.


## Opening an example or template (US-F5, ADR-066)

```mermaid
sequenceDiagram
    participant User
    participant Gallery as Welcome / File gallery or picker
    participant App as GardenPlannerApp
    participant PM as ProjectManager
    User->>Gallery: Open selected
    Gallery->>App: _open_template_file(path)
    App->>User: Existing unsaved-changes guard if needed
    App->>PM: load(scene, path, as_template=True)
    PM->>PM: Read / validate version / filter / prepare / apply
    PM-->>App: current_file=None, dirty=True
    App->>App: Clear old history/autosave, fit view, refresh panels
    App->>App: ShowcaseMoment.document_opened(example's moment or None)
    User->>App: Save
    App->>User: Save As dialog
    App->>PM: save(scene, path)
    App->>App: ShowcaseMoment.copy_saved(): the user's reading is back
```

A failed preparation preserves the previous scene, history and autosave. Exporting
a template flushes pending editors, snapshots without journal mutation, filters and
atomically writes a separate file. It leaves the current file and dirty state intact.

**File > Open of a bundled example takes the same identity (#865):** `_load_project_file`
asks `core.templates.is_bundled_example` and routes a known bundled path through
`as_template=True`, so the sequence above runs — `current_file` None, Save As, no Recent
entry, the sidecar's title on the report cover, and the showcase moment. The Agent API's
`open_plan` calls the same path and returns `file_path: null` with `opened_as_copy: true`
for that case. `save_plan` without an explicit path then refuses (an agent has no Save
dialog); the GUI's Save opens Save As instead.

The public catalog resource reads only bundled sidecars and never opens a document.
The catalog selects a shipped language-specific plan when available. Before normal
preparation, `example_copy_plan` retains public location, fictional soil records
and the fictional harvest history only for known bundled paths; an external copy
receives the ordinary portable filter. Exporting a template never changes SimClock.
Opening a shipped example moves it to the moment the example's sidecar names (its
reference date, a daytime sun); the next New, Open or recovery puts back the reading
the user had before, and so does a successful Save or Save As of the copy, which makes
it the user's own plan (#795, ADR-066 addendum). The same call runs as the last step
of every document replacement, with no moment for a document that is not a shipped
example.


### L4 follow-up: lawn quality and complete render rest

A LookController preset change updates Scene3DController's lawn admission flag.
Its next snapshot adds or removes blade geometry through the existing SceneSync
diff; Low and Medium do not synthesize hidden blades. Drag context holds retain
only parameters supported by both old and new record kinds.

```mermaid
sequenceDiagram
    participant Look as LookController
    participant Controller as Scene3DController
    participant Sync as SceneSync
    participant Forge as ForgeWorker
    participant Probe as Render measurement
    Look->>Controller: preset_changed / lawn admission
    Controller->>Sync: snapshot + applicable context
    Sync->>Forge: invalidate changed geometry / submit current LOD
    Forge->>Sync: admit matching completed meshes
    Probe->>Controller: records + ground idle?
    Probe->>Forge: pending_count 0, timer idle, camera stationary?
    Probe->>Sync: read admitted parts for independent CPU oracle
```

The product remains asynchronous. Only measurement code waits for complete rest;
see section 8.10.14 and ADR-065's hardening addendum.

## Release download reporting (ADR-067)

```mermaid
sequenceDiagram
    participant Runner as Scheduled/manual workflow
    participant API as GitHub release counters
    participant Data as download-stats branch
    participant Report as Qt-free calendar report
    participant Pages as GitHub Pages
    Runner->>Data: prepare data worktree
    opt normal measurement (not report_only)
        Runner->>API: fetch validated counters
    end
    Runner->>Report: existing snapshots + new rows
    Report->>Report: validate/freeze earliest baseline before replacement
    Report->>Report: history fractions + later increments → daily series
    Report->>Data: baseline, CSVs, summary, SVG and static website
    Runner->>Data: commit/push durable data
    Runner->>Pages: upload site artifact, separate deploy job
```

The viewer filters the daily series by range, then sums components into the selected
calendar grain. A Pages failure leaves the pushed history intact. Report-only runs never
contact the API or advance the observation time. See section 7.4 for UTC assignment,
estimate labels and first-deployment setup; no runtime app dependency is involved.


## Agent host and startup refresh after audit extraction (ADR-068)

```mermaid
sequenceDiagram
    participant Client as MCP client
    participant Server as Agent API tool handler
    participant Providers as OperationDispatcher.call
    participant Call as AgentHost.call_operation
    participant Host as AgentHost.dispatch
    participant Registry as OPERATIONS[name]
    participant Bridge as run_on_main / SunExportGate / retry
    participant Body as Operation body (ui/operations)
    Client->>Server: authorized tool call
    Server->>Providers: providers.call("name", **params)
    Providers->>Call: run(name, **params)
    Call->>Registry: OperationSpec.bind(**params)
    Call->>Host: dispatch(name, bound params)
    Host->>Registry: look the spec up
    Host->>Bridge: one hop with the spec's timeout_s / waits / retry_codes
    Bridge->>Body: spec.fn(op_context, **params)
    Body-->>Bridge: one command executed, plain dict returned
    Bridge-->>Client: existing transport schema
```

On close, the application calls `AgentHost._stop_agent_api`: abort queued main-thread hops first,
then stop/join the server, then clear the server reference. A queued aborted
callable must never run after shutdown. `AgentHost` owns no mirrored document or
server state; since #826 it has no per-operation compatibility methods.

Normal startup applies the application stylesheet and palette before constructing
the window. After show, `refresh_window_theme` updates native frames and opt-in
palette/icon hooks without reapplying the stylesheet or notifying listeners a
second time. A later user theme change still uses the complete `apply_theme` path.

In System mode, the platform appearance change uses the same path (#861).

```mermaid
sequenceDiagram
    participant OS as Operating system
    participant Qt as QStyleHints
    participant Monitor as System theme monitor
    participant Theme as apply_theme
    OS->>Qt: Appearance changes
    Qt-->>Monitor: Queue colorSchemeChanged callback
    Qt->>Qt: Finish updating the platform palette
    Monitor->>Monitor: Read current preference and effective palette
    opt System theme and palette changed
        Monitor->>Theme: Reapply theme
        Theme->>Theme: Publish palette, stylesheet, icons and window colors
    end
```

## Gravel ground detail (#605, PR #645 owner pass)

The snapshot retains the nominal analytical caster regions and path centreline.
The ground baker paints the existing round gravel stroke. The Qt-free gravel
builder uses that centreline and width to obtain the shared round outline,
checks its subdivision/vertex budget, then sweeps the low bevelled rim inward
around its boundaries. SceneSync publishes one unpickable, non-shadowing
`ground_detail` part; the ground remains painted beneath it. Budget refusal
publishes no raised rim and preserves the ground picture.

## Bed membership and constrained rotation (#443, #485, PR #649)

```mermaid
sequenceDiagram
    participant User
    participant View as CanvasView
    participant Solver as Constraint graph
    participant Command as RotateItemCommand
    participant ItemLinks as BedMembershipChange
    User->>View: drag rotation handle
    View->>Solver: solve with rotated item pinned
    Solver-->>View: partner translations and vertex corrections
    View->>View: carry only unconstrained bed children
    User->>View: release
    View->>Command: register angle and all partner corrections
    Command->>ItemLinks: reconcile affected plant links
    User->>Command: undo
    Command->>Command: restore all recorded geometry
    Command->>ItemLinks: restore recorded links
```

A returned-to-start angle still records partner changes. A gesture with no
angle or partner changes adds no history entry. Explicit child constraints
outrank automatic bed carrying; containment is evaluated after geometry settles.

A **group turn** takes the same shape with one addition. The view refuses it
before any geometry when any item in `GroupItem.rotation_targets()` is constrained,
sits on a locked layer, or is a linked plant owned by another group. Otherwise
`begin_rotation_plan` captures the pivot and every carried plant, the live delta
turns the group transform and those plants about the same pivot, and
`RotateItemCommand` records both the group angle and the plants' before/after
poses. Its membership tracker re-decides only the group's own plants whose parent
bed did not turn with them: a plant that turns with its own bed keeps the link,
and a bed's carried top-level plants are followers, never re-solved. The plants
stay linked and the next move carries them by the group's net scene delta.
Undo/redo replay only the recorded poses and pivot states, never a fresh plan.

### Creating an orientation constraint beside a locked object

The Parallel and Perpendicular tools resolve the clicked edges, then ask the
shared rotation planner for a payload. The planner first checks the entire
orientation component for FIXED members and for the reference object. It
returns a free group's co-rotations, or refuses before any graph write.
AddConstraintCommand applies a successful plan and its membership changes in
one undo entry. Undo/redo replay the recorded payload; no fresh solve is needed.

When a pinch takes over a live rotation handle (#649/#650 integration), the
pointer cleanup discards ordinary move bookkeeping but retains the rotation's
partner snapshots until the synthetic release commits the rotation command.
Only after that release are the partner snapshots cleared. A normal item drag
still rolls back before the pinch; resize/vertex handle behavior is unchanged.

## 6.x A picture of the 3D view (Phase 17 L6, #390, ADR-072)

```mermaid
sequenceDiagram
    participant Caller as Save Photo / a tour's frame / render_3d_view
    participant Coord as WorkspaceCaptureCoordinator
    participant Host as Quick3DHost (GUI thread)
    participant Qt as Qt render thread
    Caller->>Coord: a picture, please
    Coord->>Coord: capture_blocker(): not_open, warming_up, recording?
    Note over Coord: a blocker is a sentence at once, never a wait
    Coord->>Host: capture(size, shot, wind, photo)
    Host->>Host: camera, wind, photo for this picture, capture view on
    Host->>Host: captureView.grabToImage(size / ratio)
    Host->>Qt: grabWindow(): render now, no display needed
    Qt-->>Host: the item's grab done (its event is queued)
    Host->>Host: sendPostedEvents(result): no nested event loop
    Host->>Host: camera, wind, ring and photo back, capture view rests
    Host-->>Coord: an image of exactly that size
    Note over Host,Qt: the frame was never presented, so the view never moved
```

**Since #809** the coordinator first compares the picture's expected memory with
`Quick3DHost.memory_headroom()` (a fixed-size photo falls back to a smaller fixed size; a
view-sized photo, an agent's picture and a tour are refused before Qt is asked), and the host delivers its own `_DeviceWatch` events before and after
the frame: a lost device in between, an empty or an all-black readback is `CaptureIncomplete`,
never an image. **Since #736** an agent's request in Plan mode first calls
`Workspace.serve_agent()`, which starts the engine in a window nobody sees (`show_unseen`); while
it builds the coordinator says `warming_up`, and the MCP provider asks again from its worker
thread every 0.25 s for up to 20 s (`AGENT_BUILD_WAIT_S`: a first picture measured 11.6-12.4 s). The picture's camera is handed to the forge first
(`ForgeWorker.agent_eyes`, upgrade only); the engine goes 120 s after the last request.

A tour repeats the capture once per pass of the event loop, after moving the sim clock and
waiting for the pipeline, the forge and the sky to follow; the capture view keeps its render
targets between frames (`begin_captures`). A tour that moves the clock (a day or a year)
restores the owner's date and time at the end; a flight preview never writes the clock and
therefore restores nothing, so a date set while it runs survives it. During a clock-moving
tour, agent reads report the owner's held date (`as_of_date`) and agent-created plants are
stamped with it, not with the frame being rendered (ADR-072 addendum, issue #730).

When the last frame is out, the recorder emits `finishing` (Cancel is too late from here) and
`Mp4Writer` stops Qt's recorder, waits for the part file to close, then hands it to a worker
thread: `core/mp4_stream.tag_colour` writes a tagged copy (colour in the `colr` box and every SPS,
the level the frames need), the copy replaces the user's file, the part goes. The GUI thread polls
the worker and emits `finished` with its outcome. Before tagging, the worker validates the
part's sample tables and media bounds. A structural `Mp4Error` keeps the part, reports its
path and leaves the destination alone; an unexpected tagging exception can deliver an intact
part untagged (#889, #890). If window close outlasts its bounded wait while this worker runs,
the message names both its destination and the retained part on failure. The non-daemon
worker still completes delivery; the application log records its result.

A tour kept in the plan (issue #737) takes the plan's write path, not the capture's:

```mermaid
sequenceDiagram
    participant Dialog as TourDialog (the draft)
    participant Coord as WorkspaceCaptureCoordinator
    participant Stack as CommandManager
    participant Plan as ProjectManager
    Dialog->>Dialog: the controls as a SavedTour (None: no tour yet)
    Dialog->>Coord: save_tour / rename_tour / delete_tour
    Coord->>Stack: execute(one tour command: the list before, the list after)
    Stack->>Plan: set_camera_tours(the list after)
    Plan-->>Coord: camera_tours_changed
    Coord-->>Dialog: tours_changed: the combo names the plan's tours
    Stack-->>Plan: stack_changed: the plan is dirty
    Note over Stack,Plan: undo and redo call set_camera_tours with the other list
```

`ProjectManager.save` writes the list as the file's `camera_tours` key; `load` hands the raw
key to `load_tours`, which skips what is no tour, and `new_project` empties the list. The
scene's `document_replaced` clears the dialog's draft before the new plan's tours arrive.

## 6.12 CAD editing: split along a line and group drill-down (#664, #771, ADR-075)

```mermaid
sequenceDiagram
    participant U as User
    participant TB as CAD toolbar / Shift+S
    participant M as Context menu
    participant V as CanvasView
    participant T as SplitShapeTool
    participant H as CommandManager
    U->>TB: Split
    TB->>V: set_active_tool(SPLIT)
    V->>T: activate + capture selection (empty selection means scene-wide)
    U->>T: first snapped point (anywhere)
    T->>T: resolve scoped targets or freeze visible closed shapes, line preview
    U->>T: mouse move
    T->>T: segment_crosses_item → piece preview for every crossed shape
    U->>T: second snapped point (Shift constrains)
    T->>T: split_item_into_local_polygons for every crossed shape
    T->>H: execute(a bare SplitShapeCommand, or a CompoundCommand for several shapes or a planted bed plus its plant re-home)
    H->>V: one undo step, sources removed, pieces added
    Note over U,M: The context menu's Split Along Line… enters the same tool<br/>through start_split_shape(source), scoped to that one shape.
```

A group drill-down has no Qt selection change to observe: the group remains selected.
The second click sets `CanvasView.drill_down_item`, hides the group's movable flag,
and emits `drill_down_changed`; the app's selection consumers call
`effective_selection()` and therefore show the member. A member body drag is a
view-owned gesture, and its release registers one `MoveItemsCommand` with a
parent-frame delta. Clicking outside the member or pressing Esc clears the focus and
restores the group flag; Cut/Delete are refused while the focus is active. The
minimap re-renders 100 ms after each of these changes and must leave the group
selected: it hides the member's handles by opacity, never by a flag (PF-CAN-48).



## Unit preference switch (ADR-078 / ADR-081)

```mermaid
sequenceDiagram
    participant P as PreferencesDialog
    participant A as Application
    participant U as UnitPreference
    participant Q as UnitsNotifier
    participant V as Existing surfaces
    P->>P: interpretText() on frost TemperatureSpinBoxes
    P->>P: Save AppSettings.unit_profile (+ legacy unit_system)
    P->>U: set_profile(profile)
    U->>Q: profile_changed(profile) [always], changed(length) [if length changed]
    Q->>V: profile_changed / changed
    V->>V: Reformat text, block field edit signals
    P->>A: Accepted
    A->>U: set_profile(settings.unit_profile) [no-op if equal]
```

Startup applies `settings.unit_profile` before widgets are built. Inside
`PreferencesDialog._save_and_accept`, uncommitted temperature spinbox edits are
committed via `interpretText()` before `set_profile(profile)` fires so signal-blocked
reformatting cannot discard in-flight Imperial input. The preference transition never
writes a command or a plan value. Multi-quantity views (weather, calendar dashboard,
tasks, properties, seed inventory/plant database, canvas scene, status bar, 3D info
card) subscribe to `units_notifier().profile_changed`; Properties defers its in-place
value/feedback refresh by one event-loop turn, protecting the focused editor.

## Garden Assistant turn and cancellation (#1282–#1285, ADR-092)

```mermaid
sequenceDiagram
    participant UI as AssistantDock
    participant Settings as Preferences / Assistant
    participant Host as AssistantHost
    participant Bridge as MainThreadBridge
    participant Worker as AssistantWorker
    participant Session as AssistantSession
    participant Toolset as InProcessToolset / AgentMCP
    participant Dispatch as AgentHost.dispatch
    participant Op as Operation
    participant Signals as Queued Qt signals

    UI->>Settings: Open settings when unconfigured
    Settings-->>UI: Saved provider and model
    UI->>Host: configure read-only session
    UI->>Host: send
    Host->>Bridge: sample_context on the main thread
    Bridge-->>Host: TurnContext
    Host->>Worker: send text and context
    Note over Worker: daemon thread, own asyncio loop
    Worker->>Session: run turn
    Session->>Toolset: tool call
    Note over Toolset: in-process, no socket
    Toolset->>Dispatch: operation call
    Dispatch->>Bridge: bridge hop with before_run generation check
    Bridge->>Op: run on the Qt main thread
    Op-->>Bridge: result or PlanChangedError
    Bridge-->>Dispatch: result
    Dispatch-->>Toolset: plain result
    Toolset-->>Session: tool result
    Session-->>Worker: streamed events and final result
    Worker->>Host: queued signal relay
    Host-->>Signals: event_received, state_changed, turn_failed
    Signals-->>UI: Stream text and update tool cards by call ID
    opt User presses Stop
        UI->>Host: cancel
        Host->>Worker: cancel on worker loop
        Worker-->>UI: cancellation and idle via queued relays
    end
```

`on_plan_changed()` increments the plan generation and cancels the active turn, so
pending tool calls fail with `PlanChangedError` before mutating the new plan. `cancel()`
never aborts the bridge: an already-executing main-thread tool finishes cleanly while
its result is discarded. `shutdown()` aborts pending bridge hops before joining the
worker thread, so closing never deadlocks and never affects the external
`AgentApiServer`.
