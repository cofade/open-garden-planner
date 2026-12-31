# 5. Building Block View

## Sun diagnostics runtime blocks (US-F3, ADR-056)

| Block | Responsibility and contract |
|---|---|
| `core/shade_aggregation` / `core/shadow_geometry` | Qt-free daylight aggregation; shared integer sweeps supply the unchanged grid union and sparse per-owner coverage. Immutable identified casters/receivers cross the worker boundary. |
| `services/sun_mismatch_service` | Immutable evaluations/mismatches, tolerance bands and mature-canopy membership; no computation, threading, UI or I/O. |
| `ui/canvas/sun_exposure_snapshot` | GUI-thread snapshots of document/date/location/bounds/caster geometry and receiver centres. |
| `ui/canvas/sun_heatmap` | Explicit worker ownership, cancellation and late-result validation; runtime grid and receiver minutes. |
| `ui/sun_exposure_coordinator` | Debounced invalidation/reclassification, sun badges, cached diagnostics and canopy rows. |
| `ui/diagnostics_coordinator` | One general-panel publisher harvesting existing, guild and sun producers through the shared converter. |
| `ui/panels/canopy_panel` / `ui/sun_exposure_text` | UUID navigation and translated, dated exposure/unavailable presentation. |

## Canvas editing geometry (#840, #841)

`core/item_geometry.py` supplies local object frames, scene frames and filled
outlines without importing UI modules. Handles retain their former import as an
alias; snapping and alignment use the same implementation. `ui/canvas/plan_labels`
places upright text and tags with retained content signatures. The shared
`ui/canvas/items/edit_decoration.py` mixin reports transient decoration mutations,
while `CanvasScene` retains annotation exclusions
for sun-map contours. See the ADR-076 editing addendum and section 8.9.17.

## Garden Assistant engine and wiring (#1282, #1283, ADR-092)

| Block | Responsibility |
|---|---|
| `assistant/` | Qt-free package (`config.py`, `events.py`, `providers.py`, `catalog.py`, `toolset.py`, `prompts.py`, `history.py`, `engine.py`, `worker.py`): config and turn context, streaming events, lazy provider construction, core/deferred tool catalog and `ToolSearch`, in-process MCP toolset, prompts, history serialization, turn engine and the daemon-thread worker. 90% line floor in `quality/coverage-floors.json`; lazily imported and zero `PyQt6` enforced by `scripts/check_import_boundaries.py`. |
| `agent_api/server.py` | Keyword-only `write_auth` callback seam on `build_server()` for in-process write gating without altering the network token path or `tests/data/agent_api_surface.json`. |
| `ui/assistant/` | `AssistantDock` presents the read-only conversation. `Message` and `ToolCard` display queued events. `AssistantPreferences` and the dock share provider validation and key resolution. `config/assistant_values.py` validates provider settings; `config/assistant_keys.py` isolates credential storage. |
| `app/assistant_host.py` | Lazy `QObject` facade: dedicated `MainThreadBridge`, queued Qt signal relays (`event_received`, `state_changed`, `turn_failed`), main-thread `TurnContext` sampling and the plan-generation guard. |

## 5.1 High-Level Architecture

### Measurement display and input (ADR-078 / ADR-081, #673 / #907)

| Block | Responsibility |
|---|---|
| `core/units.py` | Standard-library-only conversions, parsers and formatters for length, area, volume, temperature (°C/°F), precipitation (mm/in) and mass (kg/g/lb/oz), length styles, and native grid/step distances. The system, decimal mark and numeric-format policies are explicit inputs. |
| `core/unit_preference.py` | Process-wide per-quantity `UnitProfile` (`Quantity`: length, area, volume, temperature, precipitation, mass) and `UnitPreset` (Metric, Imperial, provisional Canada mixed, Custom), with weak bound-method subscriptions through `Channel` (`profile_changed` and length-only legacy `changed`); never part of a plan. |
| `core/measurement_display.py` | Adapts the active per-quantity profile and UI locale to the pure formatters (`length_text`, `area_text`, `volume_text`, `temperature_text`, `precipitation_text`, `coordinate_text`). Legacy measurement exports alias these adapters. |
| `core/harvest_units.py` | Explicit harvest unit vocabulary (`kg`, `g`, `lb`, `oz`, `pcs`, `bunch`, `L`) and `default_mass_unit()` driven by `Quantity.MASS`, keeping each record's entered unit as its aggregation key. |
| `ui/units_notifier.py` | Qt signal adapter exposing `profile_changed` (any quantity) and legacy `changed` (length only); destroyed widgets disconnect through Qt without leaving dead emitters on the plain channel. |
| `ui/widgets/unit_spin_box.py` | `LengthSpinBox`, `VolumeSpinBox` and `TemperatureSpinBox` keep their callers' metric value unit (cm, litres, Celsius) and preserve exact values while displaying and parsing native units. |

### Reference points (ADR-080, #666)

| Block | Responsibility |
|---|---|
| `core/reference_points.py` | Qt-free metadata contract: marker, parent binding, contour flag, size mode/value, colour and stroke; safe defaults for unknown values. |
| `ui/canvas/items/reference_point_item.py` | The target/cross item on the plan: exact centre, one CENTER anchor, contour projection, screen- or plan-sized symbol, no 3D form. Serialized by the ordinary circle branch. |
| `ui/reference_points.py` | Placement and edit dialog, parent candidates, one `CreateItemCommand` / `ChangePropertyCommand`, and the object context menu. |
| `core/tools/reference_point_tool.py` | The toolbar's one-click placement tool; returns to Select when the dialog closes. |
| `core/commands.py` | `expand_with_bed_children` carries annexed reference points with their parent's delta, so a parent move and its point are one undo step. `MultiRotationCommand` and the rotation-aware constraint/move commands capture and restore solver-rotated items plus their carried children and bound reference points in ONE undo step (#1317). |

### Shared angle and group-bounds rules (#1022)

| Block | Responsibility |
|---|---|
| `core/angles.py` | Qt-free 1e-6° zero-angle rule and `[0, 360)` normalizer. The Agent no-op, group-angle persistence, the gesture release and Ungroup all ask it, so an accepted turn can never be dropped by a different threshold. |
| `core/object_bounds.py` | Qt-free composed bounding box over serialized objects: member primitive boxes (rectangle/circle/ellipse/points), each group's pivot rotation and nested base translation. `core/plan_io.validate_plan_data` checks every transformed part, far edge and union for finiteness before Qt; `agent_api.queries` uses the same box for region reads. |

### Bounded atomic I/O & public constraint-solving boundary (#1148, #1132)

| Block | Responsibility |
|---|---|
| `models/atomic_io.py` | Stdlib-only single-attempt exclusive-create (`O_CREAT \| O_EXCL`, mode `0o600`) atomic file write and directory writability probe. Shared by `core/plan_io.py`, `models/plant_lists.py`, and `ui/view3d/video_writer.py` so Windows ACL-protected folders fail immediately without `tempfile.mkstemp`'s `TMP_MAX` retry loop (PF-LIF-14). |
| `ui/constraint_solving.py` | Public constraint-solving boundary shared by `CanvasView` and `ui/operations/constraints.py`, replacing private `CanvasView._*`, `AddConstraintCommand._*`, and `constraint_tool._*` accesses and allowing `ui.operations.constraints.commit_command` to be removed. Since #1317 its solve results include solver rotations alongside moves and vertex moves. |

```mermaid
flowchart TD
    subgraph Pres["Presentation Layer"]
        Canvas[Canvas Widget]
        Tools[Tools Widget]
        Panels["Panels<br/>(Props, Layers)"]
        Dialogs["Dialogs<br/>(Export, Import)"]
    end
    subgraph App["Application Layer"]
        DocMgr[Document Manager]
        ToolMgr[Tools Manager]
        Cmds["Commands<br/>(Undo/Redo Stack)"]
    end
    subgraph Dom["Domain Layer"]
        Geom[Geometry Engine]
        Objs[Objects Model]
        Plants[Plants Model]
        Layers[Layers Model]
    end
    subgraph Inf["Infrastructure Layer"]
        IO["File I/O"]
        Exp[Export Engine]
        API[Plant DB API]
        Sett[Settings Storage]
    end

    Pres --> App
    App --> Dom
    Dom --> Inf
```

## 5.2 Module Structure

<!-- Keep this updated when adding/removing files -->

```
src/open_garden_planner/
├── __main__.py, main.py          # Entry points
├── agent_api/                    # The MCP surface: server, registrar, tools/ (one module per domain), the dispatcher type (providers.py, §5.6)
├── assistant/                    # Qt-free Garden Assistant engine (#1282, #1283, ADR-092)
│   ├── config.py                 #   AssistantConfig + TurnContext
│   ├── events.py                 #   streaming event types, usage, secret scrubbing
│   ├── providers.py              #   lazy provider model construction + PydanticAI env guards
│   ├── catalog.py                #   core/deferred tool catalog + ToolSearch capability
│   ├── toolset.py                #   InProcessToolset: in-process build_server + MCPToolset
│   ├── prompts.py                #   system prompt + per-turn input formatting
│   ├── history.py                #   lazy JSON serialization of message history
│   ├── engine.py                 #   AssistantSession turn engine over run_stream_events
│   └── worker.py                 #   AssistantWorker: daemon thread with its own asyncio loop
├── config/
│   ├── assistant_keys.py         # Assistant credential boundary: vault access and endpoint-bound fallback
│   ├── assistant_values.py       # Provider kinds, model IDs and base-URL validation
│   ├── paths.py                  # Safe user-facing data paths under Documents
│   └── settings.py               # Persistent user preferences and the QSettings factory
├── app/
│   ├── agent_host.py             # The operation dispatcher (AgentHost.dispatch, build_dispatcher) + server lifecycle (#813/#826, §5.6)
│   ├── application.py            # Main window (GardenPlannerApp)
│   ├── assistant_host.py         # Lazy Qt facade for the Garden Assistant: bridge, worker, signals, plan-generation guard (#1283, ADR-092)
│   ├── paths.py                  # Safe file-dialog directory chokepoint (ADR-027)
│   ├── settings.py               # Preferences + create_qsettings(), the ONE
│   │                             #   settings-store factory (ADR-041)
│   ├── ui_state.py               # Window geometry / splitter persistence
│   └── win32_taskbar.py          # Native Win32 taskbar properties and icons (PF-CI-11)
├── core/
│   ├── commands.py               # Undo/redo command pattern
│   ├── operations.py             # Qt-free registry of user-level operations: OperationSpec, OPERATIONS, OperationRefused (#813, ADR-084)
│   ├── agent/                    # The Agent API's Qt-free half, moved below agent_api (#813): schema, mapping, queries, history, creates, edits
│   ├── project.py                # Save/load, ProjectManager
│   ├── object_types.py           # ObjectType enum, default styles
│   ├── fill_patterns.py          # Texture/pattern rendering
│   ├── raised_bed_frame.py       # Raised-bed frame materials, separate from the soil fill (#1322)
│   ├── shape_split.py            # Local-frame two-point cut; segment-crossing test, polygon pieces and the axis-parallel-rectangle test that keeps a raised bed's frame (#664, #828, ADR-075)
│   ├── plant_renderer.py         # Plant SVG layers, rotation and raster cache (plant_art and phenology, #839)
│   ├── plant_art/                # Stdlib-only: what a plant looks like, for 2D and 3D (Phase 17 L1.7, ADR-059 addendum) — see §5.10
│   │   ├── recipes.py            #   PALETTES / FRUITS / FLOWERS / SPECIES / CATEGORIES — the sprite recipes (moved from the generator script)
│   │   └── resolve.py            #   resolve_sprite(): species / category / type → sprite and recipe — the ONE rule for 2D and 3D
│   ├── plant_sizing.py           # PlantSizing resolver — footprint/override/max_spread precedence (ADR-028);
│   │                             #   spacing storeys and where a spacing warning is drawn (#786)
│   ├── plan_north.py             # Qt-free plan north metadata: validation + the plan angle (#663, ADR-037 addendum); the frame rule is core/solar.scene_azimuth
│   ├── plan_time.py              # Qt-free plan time zone: reads location["timezone"], resolves an IANA zone, and answers the garden's "today" (#945, ADR-053 addendum, ADR-079)
│   ├── harvest_units.py          # Display names for the harvest log's stable unit keys (#863, #899)
│   ├── plant_cycle_label.py      # The one translated Annual/Biennial/Perennial vocabulary (#869)
│   ├── legibility.py             # Qt-free WCAG contrast arithmetic: which ink goes with which halo (#793, §8.9.15)
│   ├── label_layout.py           # Qt-free: which object labels are shown when room is short, and whether a badge has room on its object (#793, #836, §8.9.15)
│   ├── lunar.py                  # Qt-free moon position and phase (#806): Meeus ch. 47 (ELP truncated) + ch. 48,
│   │                             #   topocentric elevation, compass azimuth, illuminated fraction, sidereal time
│   ├── building_lights.py        # Qt-free "windows lit at night" metadata key and reader (#806)
│   ├── solar.py                  # Qt-free NOAA solar position engine — elevation/azimuth/declination/EoT (US-E1, ADR-037);
│   │                             #   scene_azimuth(): the ONE compass→plan-frame rule (#663); plan_place(): the validity
│   │                             #   rule for a plan's location the L5 readers share (ADR-070; the rest: #697)
│   ├── sim_clock.py              # Qt-free ONE sim moment: local plan date + wall time → UTC; date_changed / instant_changed channels (Phase 17 L1.0, ADR-053)
│   ├── showcase_moment.py        # Qt-free: a shipped example's moment on that clock, and the user's reading back with the next document or a save (#795)
│   ├── plain_text.py             # Qt-free: plan text as TEXT — normalise, then cap, then escape; for tooltips, labels and log lines (Phase 17 L1.3, §8.11)
│   ├── object_height.py          # Qt-free effective-height resolver — explicit/container/species/type-default (US-E2, ADR-037);
│   │                             #   resolve_height() is the ONE precedence ladder, projected by effective_height_cm /
│   │                             #   height_source / height_source_at (#581); and where an item STANDS: standing_base_cm /
│   │                             #   soil_surface_cm (Phase 17 L1.6); casts_2d_shadow (a string of lights: no, L5.4)
│   ├── string_lights.py          # Qt-free: a string of lights is a LINE — layout(): its posts, spans, bulbs (L5.4)
│   ├── camera_path.py            # Qt-free: a camera tour as data — spline, drone orbit, frames (L6.2, ADR-072)
│   ├── camera_tours.py           # Qt-free: named tours kept in the plan — SavedTour, load_tours (the trust boundary), #737
│   ├── video_yuv.py              # Qt-free: BT.709 YUV frames for a video (L6.2, PF-E3D-20)
│   ├── mp4_stream.py             # Qt-free: a tour MP4's colour tags and H.264 level, read and written (#807, PF-E3D-31)
│   ├── shadow_geometry.py        # Qt-free shadow sweep/union — L=h/tanα, Minkowski sweep, pyclipper union (US-E3, ADR-037);
│   │                             #   ShadowCaster(footprint, height, base): a raised caster's shadow starts base/tanα out (L1.6)
│   ├── shade_aggregation.py      # Qt-free hours-of-sun sampling/bands/grid — rasterizer injected (US-E4, ADR-037)
│   ├── heatmap_render.py         # Qt-free heatmap rendering — cool→warm ramp LUT + marching-squares hour contours (US-E4);
│   │                             #   sun_legend(): what the map's key shows, from the same tables (#794, §8.9.18)
│   ├── soft_edge.py              # Qt-free: the shadow's soft edge as a blurred field — lattice, exact box sums, falloff table (#793, §8.9.18)
│   ├── scene3d/                  # Qt-free 3D scene core (Phase 17 L1.1, ADR-059) — see §5.10
│   │   ├── record.py             #   contract v2: Record (outer rings + holes) / Transform / Material / Params, three signatures, the record grid
│   │   ├── scene_diff.py         #   diff() → SceneDiff(added, removed, transform, material, geometry, reordered)
│   │   ├── frame.py              #   scene ↔ engine (det +1), item-local ↔ scene, LocalFrame, engine_pose, the sun vector
│   │   ├── polygon.py            #   plane polygons: orientation, simple rings, outer/hole nesting, triangulation with holes
│   │   ├── mesh.py               #   Mesh (numpy) + validate(), MeshPart, material kinds
│   │   ├── sink.py               #   EngineSink protocol (eleven methods), RecordingSink, SunState, GroundSpec
│   │   ├── build.py              #   Builder seam, BuilderRegistry, default prism builder, verify_builder (height + plan view)
│   │   ├── sync.py               #   SceneSync — snapshots in, minimal sink calls out; reset() recovers through sink.clear()
│   │   ├── color.py              #   sRGB → linear, the one conversion
│   │   ├── fill_transform.py     #   Qt-free FillTransform + canvas→3D UV/GLSL mapping (#1320, ADR-071)
│   │   ├── builders/             #   the production builders (Phase 17 L1.6 built world, L1.7 plants) — production_registry(); see §5.10
│   │   │   ├── primitives.py     #     flat_mesh, boxes, bevelled_boxes, prism, sweep, plank, lathe, tubes, plan helpers
│   │   │   ├── palette.py        #     the baked colours, mirrored from the 2D generators and object MATERIALS (drift-guarded); TINT
│   │   │   ├── common.py         #     BuiltBuilder: the top is the height (fit safety net); no height → the kind's nominal one; a recolour step on every route
│   │   │   ├── kit.py            #     L4: bevelled pieces every object builder shares (legs, slats, staves, frames)
│   │   │   ├── furniture.py      #     L4: tables, chairs, bench, lounger, parasol, grill, fire pit, planter pot, picnic table
│   │   │   ├── play.py           #     L4: sandbox, trampoline, hot tub, swing, hammock
│   │   │   ├── utility.py        #     L4: compost bin, cold frame, rain barrel, water tap, wheelbarrow, bird bath
│   │   │   ├── lights.py         #     L5.4: garden light, string lights, where their bulbs are (ADR-070)
│   │   │   ├── structures.py     #     L4: pergola (parametric, core/pergola), trellis, greenhouse (glass, core/greenhouse)
│   │   │   ├── surfaces.py       #     L4: ground-detail relief — path styles, kerbs / decks, pond water + coping, lawn blades, a WILDFLOWER lawn's meadow (#940), mulch chips (ADR-087)
│   │   │   ├── roofs.py          #     gable / hip / shed / flat roofs + the walls' top under them (L4.1)
│   │   │   ├── facade.py         #     L4: windows on the walls that hold them, the door on params["door_wall"]
│   │   │   ├── buildings.py      #     HOUSE, GARAGE_SHED, TOOL_SHED: roof style, pitch, overhang; live shed ridges (#1318, core/roof_style)
│   │   │   ├── lines.py          #     FENCE and WALL: the ONE dispatch from kind + style to a solid; unknown style → plain panel
│   │   │   ├── fences.py         #     fence geometry: picket, metal, chain link, hedge fence, plain panel
│   │   │   ├── walls.py          #     wall geometry: body + coping swept along the centre line
│   │   │   ├── beds.py           #     RAISED_BED, CONTAINER, WALL_PLANTER, CONTAINER_ROUND, raised GARDEN_BED — frame + soil
│   │   │   ├── hedges.py         #     HEDGE_SECTION, HEDGE_POLYGON: core + seeded leaf shell, trimmed at the height
│   │   │   └── plants.py         #     plant v0: sprite silhouettes, estimated height fallback (#557)
│   │   ├── camera.py             #   the orbit camera as a value: goal + critically damped pose, clamps, frame_pose — L1.3
│   │   ├── selection.py          #   Selection: the selected ids + ONE ring mesh round their footprints — L1.8, see §5.15
│   │   ├── walk.py               #   walk mode's rules: the walker, its world (what is DRAWN blocks), ticks and sliding — L1.8
│   │   ├── pick_oracle.py        #   a ray caster and camera model of our own: what the engine's pick is judged against — L1.8
│   │   ├── context.py            #   with_context: params one record needs from the others (door wall, lawn cut-outs, blades) — L4
│   │   ├── meadow.py             #   meadow_frame: the endless meadow round the plan, in its plane, the plan cut out — L4

│   │   └── interleave.py         #   a Mesh as the bytes an engine uploads (stride 48, engine frame) — L1.2
│   ├── growth_model.py           # Qt-free Gompertz/PCHIP per-dimension growth curves, observations & pruning caps — one model for 2D/shadows/heatmap/3D (US-E8, #1309, ADR-037)
│   ├── furniture_renderer.py     # Furniture/infrastructure/hedge SVG rendering & caching (24 generated sprites, ADR-042)
│   ├── sprite_orientation.py     # Natural sprite footprints + sprite_turn_deg: the one 2D/3D aspect-turn rule (#776)
│   ├── pergola.py                # Parametric pergola layout: posts, beams, rafters, purlins, heights (#769)
│   ├── greenhouse.py             # Greenhouse glazing bay count shared by the 2D bars and the 3D frame (#768)
│   ├── constraints.py            # All 17 constraint types + hybrid solver, shared residuals and rigid-pose rotation (#1317; see §8.12)
│   ├── constraint_solver_newton.py # Newton-Raphson refinement with rotation variables + circle-circle fast path
│   ├── measure_snapper.py        # Anchor-point snapper for measure tool; constraint_solver_metadata() (#1317)
│   ├── measurements.py           # Measurement data model
│   ├── snapping.py               # Object snapping logic (drag-time bbox)
│   ├── snap/                     # Unified snap engine (ADR-020 + ADR-023, Package A/B)
│   │   ├── provider.py           #   SnapProvider ABC (+reference_point in v2), SnapCandidate
│   │   ├── registry.py           #   Active-providers + best() tie-breaking
│   │   ├── point_snapper.py      #   QuadTree-backed point-snap entry point
│   │   ├── spatial_index.py      #   Bounded-depth QuadTree (~60ms / 1000 items)
│   │   ├── geometry.py           #   item_edges, segment_intersection
│   │   └── providers/            #   Endpoint, Center, EdgeCardinal, Midpoint,
│   │                             #     Intersection, Nearest, Perpendicular, Tangent
│   ├── cad_geometry.py           # arc_from_three_points, fillet_corner, chamfer_corner,
│   │                             #   reflect_point/reflect_angle_deg/snap_point_to_axis_step (US-B4)
│   ├── mirror_geometry.py        # build_mirrored_item — per-type reflection rebuild (US-B4, ADR-026)
│   ├── polygon_limits.py         # MAX_POLYGON_VERTICES, Qt-free: the load ceiling the split/boolean refusals and tool texts quote (ADR-084)
│   ├── item_look.py              # an item's look in one place: copy_visual_style, restore_stored_look, adopt_pen, style_gaps (#438/#441/#469/#470)
│   ├── coordinate_input/         # Typed coordinate pipeline (ADR-021, Package A US-A1/A2/A4)
│   │   ├── parser.py             #   parse(@dx,dy / @dist<angle / x,y), smart decimal
│   │   └── buffer.py             #   CoordinateInputBuffer(QObject) — shared state
│   ├── stacking.py               # Qt-free per-object stacking order (Bring to Front/Forward/Backward/Back), block expansion, parent clamp (ADR-043, §8.25)
│   ├── canvas_bounds.py          # Qt-free canvas clamping math — the ONE shared rule keeping items on-plan across GUI and Agent API (#380)
│   ├── alignment.py              # Object alignment helpers
│   ├── i18n.py                   # Translator loading and the app's LOCALE: number/month/date formatters, parse_decimal; QtCore only (ADR-077)
│   ├── geometry/                 # Point, Polygon, Rectangle primitives
│   └── tools/                    # Drawing tools
│       ├── base_tool.py          # ToolType enum, BaseTool ABC
│       ├── tool_manager.py       # ToolManager with signals
│       ├── select_tool.py        # Selection + box select + vertex editing
│       ├── rectangle_tool.py     # Rectangle drawing
│       ├── polygon_tool.py       # Polygon drawing
│       ├── circle_tool.py        # Circle drawing
│       ├── polyline_tool.py      # Polyline/path drawing
│       ├── arc_tool.py           # 3-point arc drawing (Package B US-B2)
│       ├── bezier_tool.py        # Cubic Bezier pen tool (Package B US-B1)
│       ├── corner_edit_base.py   # Shared corner-picking for Fillet / Chamfer
│       ├── refusal_messages.py   # An operation's refusal code -> the tool's translated status text (common_messages, message_for; ADR-084)
│       ├── fillet_tool.py        # Round-corner tool (Package B US-B3)
│       ├── chamfer_tool.py       # Bevel-corner tool (Package B US-B3)
│       ├── mirror_tool.py        # Mirror selection across an axis (Package B US-B4)
│       ├── trim_tool.py          # Trim/Extend (US-11.16)
│       ├── offset_tool.py        # Parallel-copy offset (US-11.15)
│       ├── split_tool.py         # Two-click split: crossed eligible shapes in the preselection or scene (#664, ADR-075)
│       ├── measure_tool.py       # Distance measurement
│       ├── constraint_tool.py    # Distance constraint creation
│       └── preview_z.py          # Reserved z-values for in-progress tool previews below minimap cutoff (#377, §8.25.6)
├── models/
│   ├── plant_data.py             # Plant data model
│   ├── layer.py                  # Layer model
│   ├── soil_test.py              # SoilTestRecord & SoilTestHistory (US-12.10a)
│   ├── pest_log.py               # PestLogRecord & PestLogHistory (US-12.7)
│   ├── harvest_log.py            # HarvestRecord & HarvestHistory (US-C1)
│   ├── journal_note.py           # JournalNote — map-linked notes (US-12.9)
│   ├── amendment.py              # Amendment & AmendmentRecommendation (US-12.10c)
│   └── task.py                   # ManualTask — user-created reminder (US-C2, ADR-029)
├── ui/
│   ├── assistant/                # Native Garden Assistant chat and provider preferences
│   │   ├── cards.py              # Selectable streamed messages and expandable tool cards
│   │   ├── dock.py               # Right-side read-only chat, composer and turn controls
│   │   ├── garden.py             # Garden illustration for assistant onboarding
│   │   ├── preferences.py        # Provider and model preferences page
│   │   └── setup.py              # Saved provider setup and credential resolution
│   ├── operations/               # Operation bodies, one module per domain; the GUI and the MCP tools call the same body (#813, ADR-084)
│   │   ├── context.py            #   OpContext: scene, view, undo stack, stores and app hooks, read on each access
│   │   ├── resolve.py            #   id resolution and the shared refusal rules (locked layer, group member, pin, constraints)
│   │   ├── binding.py            #   G7: bind_action / bind_signal / declare_key — a GUI entry point declares op= or view_only= (#815)
│   │   └── plan, objects, geometry, properties, layers, history, garden, files, render  # the bodies
│   ├── canvas/
│   │   ├── canvas_view.py        # Pan/zoom, key/mouse handling
│   │   ├── canvas_scene.py       # Scene (holds objects)
│   │   ├── select_by_id.py       # THE select-by-id path: item ids → the canvas selection (panels, 3D) — L1.8, see §5.15
│   │   ├── dimension_lines.py    # Dimension line rendering & management
│   │   ├── plan_labels.py        # The scene's label pass: object labels and succession badges painted after every item (#793, #836, §8.9.15)
│   │   ├── layout_font.py        # The size a font has on the canvas: layout_pixel_size / device_independent (#836, PF-CAN-59)
│   │   ├── footprints.py         # THE footprint extraction — item_outline / item_footprints / plant_canopy_radius_cm; shadows, heatmap and 3D all read it (Phase 17 L1.1, ADR-059)
│   │   ├── sun_shadow_controller.py # Runtime-only solar shadow overlay + debounced recompute (US-E3, ADR-037);
│   │   │                         #   set_map_shown(): solved but not painted while the hours-of-sun map is shown (#794)
│   │   ├── shadow_feather.py     # The overlay's soft edge painted from core/soft_edge, the shade cut out in a device layer (#793)
│   │   ├── sun_heatmap.py        # QImage rasterizer + HeatmapWorker(QThread) + cool→warm ramp overlay + hourly contour lines/labels (US-E4);
│   │   │                         #   SunMapLabelItem: the hours as labels of the plan, placed where nothing stands (#794)
│   │   ├── sun_legend.py         # The map's key: paint_sun_legend (canvas view, pictures) + SunMapLegendItem for pictures (#794, §8.9.18)
│   │   ├── arrange.py            # THE one apply path for per-object stacking order changes — builds ArrangeItemsCommand via core.stacking (ADR-043)
│   │   ├── geometry_apply.py     # THE canonical resize/rotate/vertex apply path — panel + handles + agent (US-D2.2/D2.6)
│   │   ├── geometry_inspect.py   # Live scene-frame geometry projection for Agent API reads (US-D2.6)
│   │   └── items/                # Canvas item types
│   │       ├── garden_item.py    # GardenItem base class
│   │       ├── rectangle_item.py
│   │       ├── polygon_item.py
│   │       ├── circle_item.py
│   │       ├── polyline_item.py
│   │       ├── string_lights_paint.py # a string of lights' 2D picture along its line (L5.4)
│   │       ├── arc_item.py       # ArcItem (Package B US-B2)
│   │       ├── bezier_item.py    # BezierItem (Package B US-B1)
│   │       ├── background_image_item.py
│   │       ├── group_item.py     # Group container, drill-down focus, group rotation (#771, #1022, ADR-075)
│   │       ├── halo_text.py      # Text over a stroked halo: paint_halo_text / HaloTextItem / PlanLabelItem (#793, §8.9.15)
│   │       ├── split_menu.py     # the one Split Along Line context-menu seam (#664, §8.35)
│   │       └── resize_handle.py
│   ├── view3d/                   # the 3D view (Phase 17; US-E6's Qt 3D window left in L1.10): snapshot.py
│   │                             #   (plan→records: snapshot_records, contract v2 — L1.1) and the workspace below
│   │   ├── workspace.py          # the Plan / 3D / Split workspace of the main window (Phase 17 L1.3, ADR-060) — see §5.12;
│   │   │                         #   the plan area of every main window since L1.9; builds the engine lazily (engine_factory)
│   │   ├── sync_controller.py    #   Scene3DController: change signals → at most one pipeline pass per event-loop turn
│   │   ├── orbit_input.py        #   the 3D window's mouse / wheel / keys → OrbitCamera (an event filter)
│   │   ├── init_guard.py         #   the start marker and the compatibility flag (standard library only)
│   │   ├── problems_dialog.py    #   the list of what 3D could not show
│   │   ├── selection_bridge.py   #   the canvas's selection rules for a click in 3D; which ids are ringed — L1.8, see §5.15
│   │   ├── info_card.py          #   the info card and its slot of constant height below the view — L1.8
│   │   ├── walk_mode.py          #   walk mode's keys, look drag and clock (an event filter) — L1.8
│   │   └── quick3d/              # the Qt Quick 3D engine package (Phase 17 L1.2, ADR-048) — see §5.11: the ONLY
│   │                             #   importer of PyQt6.QtQuick3D / QtQuick / QtQml; adapter.py (Quick3DSink), host.py
│   │                             #   (QQuickView), lifecycle.py (its states), geometry.py, offscreen.py, selftest.py,
│   │                             #   look/shots/materials, patterns.py (the items' own fill pictures, #628),
│   │                             #   qt_messages.py, runlog.py, qml/
│   ├── panels/
│   │   ├── drawing_tools_panel.py
│   │   ├── properties_panel.py
│   │   ├── layers_panel.py
│   │   ├── plant_database_panel.py
│   │   ├── plant_search_panel.py
│   │   ├── pest_overview_panel.py # Active pest/disease overview (US-12.7)
│   │   └── journal_panel.py      # Garden-journal browser w/ search + date range (US-12.9)
│   ├── dialogs/
│   │   ├── new_project_dialog.py
│   │   ├── north_orientation_dialog.py # Clickable compass + angle for the plan's true north (#663, ADR-037 addendum)
│   │   ├── welcome_dialog.py
│   │   ├── calibration_dialog.py
│   │   ├── custom_plants_dialog.py
│   │   ├── export_dialog.py
│   │   ├── preferences_dialog.py
│   │   ├── print_dialog.py
│   │   ├── shortcuts_dialog.py
│   │   ├── plant_search_dialog.py
│   │   ├── shopping_list_dialog.py # Garden→Shopping List dialog (US-12.6)
│   │   ├── pest_log_dialog.py    # Pest/disease log entry (US-12.7)
│   │   ├── journal_note_dialog.py # Garden-journal note editor (US-12.9)
│   │   ├── map_picker_dialog.py  # Embedded Google Maps satellite picker (ADR-019)
│   │   ├── task_dialog.py        # Create/edit a ManualTask (US-C2, ADR-029)
│   │   ├── growth_curve_dialog.py # Interactive Paint.NET-style growth curve editor + sparkline preview (#1309, ADR-037)
│   │   └── properties_dialog.py
│   ├── views/
│   │   ├── tasks_view.py         # Unified Tasks dashboard tab + build_plan_state (US-C2, ADR-029)
│   │   └── task_text.py          # ONE row text for a generated task, shared by the Tasks tab and the calendar dashboard (#856)
│   ├── widgets/
│   │   ├── toolbar.py            # MainToolbar (5 CAD-style core tools)
│   │   ├── constraint_toolbar.py # ConstraintToolbar (CAD constraints)
│   │   ├── category_toolbar.py   # CategoryToolbar (10 category dropdowns + global search) (ADR-018)
│   │   ├── toolbar_rows.py       # ToolbarRows: the tool toolbars wrap with the window (#796)
│   │   ├── elided_label.py       # ElidedLabel: a one-line label that gives way to its row (#796)
│   │   ├── soil_overlay_legend.py # Key to the soil-health overlay's tints, in its toolbar (#796)
│   │   ├── category_dropdown.py  # Popup palette under each category button (ADR-018)
│   │   ├── global_search.py      # Toolbar object search across all categories (ADR-018)
│   │   ├── gallery_data.py       # Source of truth for placeable objects (ADR-018)
│   │   ├── coordinate_input_field.py # Status-bar typed coordinate input (ADR-021)
│   │   ├── dynamic_input_overlay.py  # Cursor-anchored Dynamic Input overlay (ADR-021)
│   │   ├── sun_sim_toolbar.py    # Sun & shade sim date/time-slider toolbar (US-E3)
│   │   └── collapsible_panel.py
│   ├── icons.py                  # Central themed icon provider (#279, ADR-039)
│   ├── date_fields.py            # as_date_field / as_time_field: ISO, 24 hours, week from Monday for every date and time field (#792, ADR-077)
│   ├── number_fields.py          # Either decimal mark is the decimal mark in a QDoubleSpinBox, typed or pasted (#792, ADR-077)
│   ├── sim_clock_subscription.py # connect_qobject(): a QObject on the Qt-free sim clock, never called after Qt destroyed it (L1.3)

│   └── theme.py                  # Theme system — single source of chrome colors (ADR-039)
├── services/
│   ├── agent/                    # The Agent API's service half, moved below agent_api (#813): domain (garden curation), exports, render
│   ├── plant_api/                # Trefle.io/Perenual/Permapeople integration
│   │   ├── base.py
│   │   ├── manager.py
│   │   ├── perenual_client.py
│   │   ├── permapeople_client.py
│   │   └── trefle_client.py
│   ├── plant_library.py          # Local plant library management
│   ├── bundled_species_db.py     # Bundled species DB loader + drop-flow hook (issue #170)
│   ├── scene_rendering.py        # Shared region-render helper (ADR-023, used by PNG + viewport)
│   ├── export_service.py         # PDF/image export
│   ├── svg_export.py             # SVG export: recording paint engine + replay into QSvgGenerator (ADR-076)
│   ├── autosave_service.py       # Autosave logic
│   ├── soil_service.py           # Soil test history facade (US-12.10a)
│   ├── task_generator.py         # Pure (PlanState)->list[Task] generators + generate_all (US-C2, ADR-029)
│   ├── harvest_aggregation.py    # Pure per-species/year/unit harvest totals (US-C1)
│   ├── task_status.py            # Render-time effective_status (open/snoozed/done/dismissed/archived) (US-C2)
│   ├── shopping_list_service.py  # Plants/seed-gap/material aggregator (US-12.6)
│   ├── google_maps_service.py    # Static Maps HTTP + tile-mosaic stitching (ADR-019)
│   ├── google_maps_js_capture.py # JS-API view-capture math + helpers: EEA 403 classifier, pan-grid zoom/layout + stitch, attribution bake, per-cell blank detection (ADR-019 addenda #346/#347)
│   └── update_checker.py         # GitHub releases update check (frozen exe only)
└── resources/
    ├── icons/                    # App icons, banner, tool SVGs
    ├── textures/                 # Fill textures — GENERATED by scripts/generate_asset_forge_textures.py (ADR-042, §8.24)
    ├── plants/                   # Plant sprites — GENERATED by scripts/generate_plant_sprites.py (ADR-040, §8.22)
    ├── translations/             # .ts source & .qm compiled translations
    ├── data/
    │   ├── plant_species.json    # Bundled species DB (166 records, issue #170)
    │   ├── amendments.json       # Soil amendment substances (US-12.10c)
    │   ├── companion_planting.json
    │   └── seed_viability.json
    ├── objects/                  # Object sprites — GENERATED by scripts/generate_object_sprites.py (ADR-042, §8.23)
    │   ├── furniture/            # 16 furniture sprites (tables … hot tub, swing, hammock, garden light; a string of lights is a line, drawn by the canvas)
    │   └── infrastructure/       # 9 infrastructure sprites (raised bed … pergola, bird bath)
    └── web/                      # HTML loaded by QWebEngineView (ADR-019)
        └── map_picker.html       # Google Maps picker UI for satellite import

installer/                        # Windows installer build files
├── ogp.spec                      # PyInstaller spec (--onedir bundle)
├── ogp_installer.nsi             # NSIS installer script (wizard, registry)
├── build_installer.py            # Build orchestration script
├── ogp_app.ico                   # Application icon (multi-size)
└── ogp_file.ico                  # .ogp file type icon

tests/
├── unit/                         # Unit tests
├── integration/                  # Integration tests
└── ui/                           # UI tests (pytest-qt)
```

## 5.3 Object Model

All drawable entities inherit from a common base:

```python
class GardenObject(ABC):
    id: UUID
    name: str
    layer_id: UUID
    geometry: Geometry        # Abstract geometry
    style: ObjectStyle        # Fill, stroke, opacity
    metadata: dict[str, Any]  # Extensible properties
    rotation: float           # Degrees
    z_elevation: float = 0.0  # For future 3D
    height: float = 0.0       # For future 3D extrusion
```

### Object Type Hierarchy

```mermaid
classDiagram
    class GardenObject {
        <<abstract>>
    }
    class ShapeObject
    class PlantObject
    class FurnitureObject
    class InfrastructureObject

    GardenObject <|-- ShapeObject
    GardenObject <|-- PlantObject
    GardenObject <|-- FurnitureObject
    GardenObject <|-- InfrastructureObject

    ShapeObject <|-- RectangleObject
    ShapeObject <|-- PolygonObject
    ShapeObject <|-- CircleObject
    ShapeObject <|-- PolylineObject

    PlantObject <|-- TreePlant
    PlantObject <|-- ShrubPlant
    PlantObject <|-- PerennialPlant
    PlantObject <|-- AnnualPlant
    PlantObject <|-- GroundCoverPlant
```

Concrete shape types: `RectangleObject` (house, garage, terrace, driveway), `PolygonObject` (custom shapes, garden beds), `CircleObject` (ponds, circular features), `PolylineObject` (fences, paths, walls). `FurnitureObject` (Phase 6, roster grown in Package 3a #308) covers tables, chairs, benches, parasols, BBQs, loungers, fire pits, planters, sandboxes, trampolines, hot tubs, swings, picnic tables and hammocks; `InfrastructureObject` (Phase 6 + #308) covers raised beds, compost bins, cold frames, rain barrels, water taps, tool sheds, wheelbarrows, pergolas and bird baths. All are SVG-rendered from the generated "Lush Object" set (ADR-042, §8.23).

## 5.4 Project File Format

```json
{
  "version": "1.0",
  "metadata": {
    "name": "My Garden",
    "created": "2025-01-15T10:30:00Z",
    "modified": "2025-01-20T14:22:00Z",
    "units": "cm",
    "location": {"lat": 52.52, "lon": 13.405}
  },
  "canvas": {
    "width": 5000,
    "height": 3000,
    "background_color": "#f5f5dc"
  },
  "layers": [...],
  "objects": [...],
  "background_images": [...],
  "plant_library": {...}
}
```

## 5.5 Task Subsystem (US-C2)

Black-box view of the unified Tasks tab. See ADR-029 and FR-TASK.

| Building block | Responsibility | Interface (in → out) |
|----------------|----------------|----------------------|
| `services/task_generator.py` | Derive the actionable to-do list from a project snapshot. Owns the frozen `Task` value object, the `PlanState` snapshot, six pure `(PlanState) -> list[Task]` generators (planting-calendar windows, propagation, succession sow/clear, soil amendments, frost protection, manual tasks) and `generate_all` (flat-map + dedup by `task_id`). Qt-free. | `PlanState` in → `list[Task]` out |
| `services/task_status.py` | Resolve a stored raw task state against "today" into a render-time status. No scheduler — expired snoozes read `open`, done > 7 days reads `archived`. | raw state + today → `effective_status` ∈ {open, snoozed, done, dismissed, archived} |
| `models/task.py` (`ManualTask`) | Data model for a user-created reminder (date, title, notes, optional bed link). Serialized under the additive `.ogp` key `manual_tasks`; Add/Edit/Delete are undoable. | dict ⇄ `ManualTask` |
| `services/harvest_aggregation.py` | Roll the project's `harvest_logs` into per-species, per-year, per-unit totals for the Harvest dashboard tab, CSV export and PDF summary page. Groups by `(species, year, unit)` — different units never summed. Qt-free. | `harvest_logs` dict → `list[AggregatedHarvest]` |
| `models/harvest_log.py` (`HarvestRecord`/`HarvestHistory`) | Per-target (plant/bed) yield records (date, quantity, unit, quality, notes, photo, linked journal-note id). Serialized under the additive `.ogp` key `harvest_logs` keyed by item UUID; history caches `species_key`/`species_name`. Add/Edit/Delete undoable, auto-maintaining a pin-less `harvest`-tagged journal note. | dict ⇄ `HarvestHistory` |
| `ui/views/tasks_view.py` (`TasksView`) | Dashboard tab (Ctrl+4 since #310 — was Ctrl+5, appended after Seed Inventory). Builds the Qt-side `PlanState` (`build_plan_state`), runs the generators, applies `effective_status`, groups Overdue/Today/This Week/Upcoming/No date plus Snoozed/Done sections, and writes done/snooze/dismiss through `set_task_status` (which keeps the legacy `task_completions` store in sync). Reuses the planting calendar's single weather fetch via `frost_alerts_ready`. | project state + signals in → grouped task UI |

## 5.6 Agent API Subsystem (US-D1.1/D1.2/D1.3/D1.4/D1.5/D1.6/D2.0–D2.6/D3.1–D3.4)

Black-box view of the embedded MCP server for AI agents. See ADR-033/034/035/036, FR-AGENT, §8.19. Default-on, loopback-only, toggle to disable; structural/spatial/diagnostics/vision reads plus four file-producing export/save tools (D1.4, no scene mutation except `save_plan`; behind the write token since #812); read-only resources (seven today; five from D1.5) and read-analysis prompts (D1.5, no new business logic — they call the same operations as the tools); an in-app "Connect your AI assistant" onboarding dialog (D1.6, detects Cursor/Claude Code/Claude Desktop and registers the connect URL where each client's own docs support it safely); and the token-gated D2 write surface, including live geometry reads, absolute positioning, vertex edits, and the global GUI/agent `undo`/`redo` bridge.

Since epic #810 (ADR-084) the subsystem has four layers: the **operations** (`ui/operations/<domain>.py`, one plain function per user action, registered by name in `core/operations.OPERATIONS`); the **tool modules** (`agent_api/tools/<domain>.py`, one typed `async def` handler per tool, registered through `agent_api/registry.Registrar` with its effect, gate and toolset); the **dispatcher** (`agent_api/providers.OperationDispatcher`, built by `AgentHost.build_dispatcher()`, which hops to the Qt main thread once per call); and the GUI handlers. Tools validate arguments, coordinate requests and return typed results. The operations own plan edits. GUI sites that still build their own command instead of calling the operation are counted by gates G1-G7 and listed as TD-043 (§8.38).

| Building block | Responsibility | Interface (in → out) |
|----------------|----------------|----------------------|
| `agent_api/server.py` (`AgentApiServer`, `build_server`) | Build a `FastMCP` (instructions, Host/Origin allow-lists), create the `Registrar` around it and call each `agent_api/tools/` module's `register(r, providers)` in a fixed order; it defines no tool, resource or prompt itself (#812). `AgentMCP.list_tools` filters the listing by a `?toolsets=` URL parameter (a visibility filter only; an unlisted tool stays callable). Owns the write gate's moving parts: a pure-ASGI `_bearer_token_middleware` wraps the app so each request's URL-query or `Authorization: Bearer` token reaches `_require_write_auth` (constant-time, `isascii()`-guarded) via a `ContextVar`. Lifecycle: `start()` (pre-bind port → `PortInUseError`, poll `started`), `stop()` (`should_exit` + join), `is_running`, `url`. Every socket the Agent API opens and its logger live here. `mcp`/`uvicorn` imported lazily. | `OperationDispatcher` + host/port + `write_token`/`writes_enabled` → running server |
| `agent_api/registry.py` (`Registrar`, `Registration`, #812) | Qt-free registrar every tool, resource and prompt goes through: `r.tool(effect=..., gate=..., toolset=..., additive=..., idempotent=...)` (the last two required for a changing tool, refused on a read), `r.resource(uri, ...)`, `r.prompt(name=...)`. It derives each tool's MCP `ToolAnnotations` (all four hints stated) from those fields; the record is on the server `build_server()` returns (`AgentMCP.registrations`). A `gate="write_token"` tool is registered **only when `writes_enabled and write_token`** (D2.0, ADR-036) and is wrapped (`functools.wraps`, so the SDK still reads the handler's own signature and docstring) so `_require_write_auth` runs first, in the request's own task, before the body and its provider hop. Refuses a duplicate name, a non-`async` handler and missing or unknown metadata; records every registration in `registrations`. `tests/unit/test_agent_api_auth.py::test_gate_covers_every_write_tool` asserts the gated set is exactly its hand-written list. | handler functions → tools/resources/prompts on the `FastMCP` server |
| `agent_api/tools/` (`plan`, `objects`, `selection` (#817), `geometry`, `constraints` (#819), `properties` (#816), `editing` (#832), `layers`, `history`, `garden`, `plan_data` (#821), `libraries` (#822), `guilds` (#822), `plan_setup` (#833), `network` (#834), `files`, `render`, `resources`, `prompts`; #812) | One module per domain, each exposing `register(r, providers)`. Each handler is an explicit typed `async def` that leaves the event loop with `anyio.to_thread.run_sync(lambda: providers.call("<operation>", param=value, ...))` (#813: by operation name and with named arguments only, through the app's `OperationDispatcher`; an AST test, `tests/unit/test_agent_api_dispatcher.py`, checks every call's names against the operation's parameters); its parameter and return types are module-level names of its own module (the SDK evaluates them with the function's globals; `Image` is imported at module level in `tools/render.py`). Write tools sit in an `if r.writes_active:` block one level deeper, which keeps their docstrings, and so the published descriptions, byte-identical; the four file tools (`save_plan`, `export_*`), open until #812, keep their old indentation and rely on the registrar's gate. The golden surface snapshot (`tests/data/agent_api_surface.json`) pins every name, schema and description. | `Registrar` + `OperationDispatcher` → registered handlers |
| `core/operations.py` (`OperationSpec`, `OPERATIONS`, `operation`, `OperationRefused`; #813) | Qt-free registry of every user-level action. `@operation(domain=..., effect=..., gate=..., undo=..., timeout_s=..., waits_for_sun_map=..., retry_codes=...)` registers a body by name; a duplicate name is refused; `effect`/`gate` use the registrar's words (pinned by a test). `OperationRefused(code, message)` is a `ValueError` whose text is the agent's English sentence and whose `code` the GUI can map to a translated text. `OperationSpec.bind` checks a call's arguments against the body's parameters: by name only, a positional argument or an unknown name is a `TypeError` before anything runs. An AST test pins that it imports no PyQt6, `ui`, `app` or `agent_api`. | name → spec |
| `ui/operations/` (`context`, `resolve`, `plan`, `objects`, `selection` (#817), `geometry`, `constraints` (#819), `properties` (#816), `editing` (#832), `layers`, `history`, `garden`, `plan_data` (#821), `libraries` (#822), `guilds` (#822), `plan_setup` (#833), `network` (#834), `files`, `render`; #813) | The operation bodies, `fn(ctx: OpContext, **params) -> dict`, one module per domain. Each runs as ONE undo step (or is declared not undoable with a reason), never reads the selection and never opens a window (AST-tested, as is "no `agent_api`/`app` import at any scope"). `OpContext` reads the scene, view, undo stack, project manager, services and app hooks from the app on every access. Shared bodies the GUI calls directly: `objects.delete_items` (the Delete key and `delete_object`, one compound step including constraint removals), `objects.contained_plants`/`bed_link_change`/`move_command` (the drag, the nudge and the agent's moves), `layers.reorder_layers` (the Layers panel drag and the tool), `constraints.plan_constraint`/`commit_plan` (the 13 constraint tools through `CanvasView.apply_constraint`, the dimension double-click, the Constraints panel's deletes, the Lock position entry and the seven constraint tools, #819), `properties.run_object_type_change` (the Properties panel's Type combo, the context menu's Change Type and `change_object_type`), and, for several objects (#817), `selection.group_items`/`ungroup_groups`/`align_selection`/`distribute_selection`/`arrange_items`/`carried_plants` (Ctrl+G, Ctrl+Shift+G, the Align, Distribute and Arrange menus, the nudge; the seven `*_objects` operations resolve their ids with the agent's refusals and run the same bodies). | ids + values → one command → plain dict |
| `core/object_properties.py` (`PropertySpec`, `ItemFacts`, `BY_KEY`, `validate_request`, `PropertyRefused`; #816) | Qt-free table of every property the Properties panel edits: per key its undo label, value type with limits or choices, and the rule (over `ItemFacts`) that says which objects have it. The GUI and `set_object_properties`/`list_object_properties` read the same table, so a property added here reaches both. Enum names and limits that live in Qt modules are held as plain data and pinned to their source by `tests/unit/test_object_properties.py`; the stroke-width limits are defined here and `core/item_look` re-exports them. An AST test pins that it imports no PyQt6, `ui`, `app` or `agent_api`. | item facts + `{key: value}` → validated values or `PropertyRefused` |
| `ui/object_property_apply.py` (`property_command`, `apply_object_properties`, `object_type_command`, `trait_command`, `lifetime_date_command`; #816) | The table's one Qt applicator and the only module that constructs `ChangePropertyCommand` (gate G3). Reads a property from a canvas item, converts an agent value (`"#RRGGBB"`, an enum name) to the item's form and builds the command. `property_command` is one key of one item (the panel's edits, and the in-place edits that `register_applied` it); `apply_object_properties` validates a whole request for every item before building ONE command; `object_type_command` builds a type change (a shape's look reset to the new type, a ridge-bearing building's ridge in the same step). It changes nothing itself. | items + values → one `Command`, or `PropertyRefused` |
| `ui/plant_details_apply.py` (`plant_details_command`, `plant_instance_command`, `read_plant_details`; #816) | A plant's details as one request: instance fields (`PlantInstanceEditCommand`), lifetime dates and species-snapshot traits (through `object_property_apply`), validated over all three before ONE command is built. The Plant Details panel's single-field edit uses the same rule. Species fields are not edited here (the panel writes the machine-wide library first; #822). | plant item + details → one `Command`, or `PropertyRefused` |
| `ui/operations/editing.py`, `core/array_layout.py`, `core/item_search.py` (#832) | The copy-and-repeat operations. `editing.py` holds, per action, a shared body that takes live items (what the window's selection, the array dialogs, the Mirror tool and the Boolean preview call: `duplicate_items`, `copy_items`, `cut_items`, `paste_clipboard`, `linear_array_items`, `grid_array_items`, `circular_array_items`, `path_array_items`, `mirror_items`, `plan_boolean`/`apply_boolean`, `replace_species_items`) and the operation that takes ids (`duplicate_objects`, `copy_objects`, `cut_objects`, `paste_objects`, `create_*_array`, `mirror_objects`, `boolean_objects`, `replace_species`); the in-app clipboard is the view's `_clipboard`. `array_layout.py` is the Qt-free array arithmetic and the one clamp-and-shift of a serialized record; `item_search.py` the matching rules the Find & Replace panel and `find_objects` share. | ids/items + dialog answers → one command → plain dict |
| `ui/operations/cad_edits.py`, `ui/operations/curve_edits.py` (#818, ADR-084 addendum) | The bodies of the twelve drawing-board operations, declared in `ui/operations/geometry.py` (domain `geometry`, toolset `cad`). `cad_edits`: `trim_object`, `extend_object`, `split_objects`, `offset_object`, `corner_edit` (`fillet_corner` / `chamfer_corner`), built on the geometry the tools already share (`trim_tool.find_trim_target` / `find_ray_intersection`, `split_tool.evaluate_cut`, `offset_tool._compute_offset_item`, `corner_edit_base`, `cad_geometry`). `curve_edits`: `create_arc`, `create_bezier` (with `smooth_click_only_anchors`, moved out of the Bezier tool), `create_construction_line` / `_circle`, `create_text` and `set_curve_geometry` (#1257: the curve control-point handles restore the drag's start and call `set_curve_geometry`, and the vertex handles call `set_vertex` / `add_vertex` / `delete_vertex`). The Trim/Extend, Split, Offset, Fillet, Chamfer, Arc, Bezier and Construction tools call these through `CanvasView.run_operation(name, **params)`, so a click and an agent's call are one path with one undo step. | scene points + ids → one command → plain dict |
| `core/agent/cad_edits.py`, `core/agent/cad_schema.py` (#818) | Qt-free: the number, point and length checks of the drawing-board tools (finite, not a bool, within one canvas of the plan, the 0.5 cm and 0.01..100000 cm limits) and their two result models, `ShapeEditResult` and `DrawResult` (their own models, so `WriteResult`'s published schema stays unchanged). | raw JSON values → checked floats |
| `ui/operations/records.py` (#820) | The record helpers of the garden records tools, a plain module with no `@operation` (an operation must live in its domain module): `add_pest_record`, `edit_harvest_record`, `add_soil_record`, `delete_journal_pin_note`, ... construct the twelve record commands, run the refreshes (`refresh_after_soil_write`) and shape the `RecordWriteResult` dict; plus the shared checks (`require_record_target`, `canonical_id`, `check_photo_file`, `store_photo`), `harvest_species_for_target` and the list builders. The dialogs call the helpers with a whole record; the operations of `garden.py` call them after the tool's own checks. | record → one command → plain dict |
| `core/record_photos.py` (#820) | Qt-free: the photo folders (`pest_photos`, `harvest_photos`, `journal_photos`), the image extensions, `copy_photo_into_project`, the one copy the three record dialogs and the agent tools share. | source file → relative POSIX path |
| `core/agent/records_schema.py` (#820) | The agent shapes of the records: `RecordWriteResult` and the pest, harvest, soil and journal list views. | — |
| `ui/operations/plan_data.py`, `core/agent/plan_data_schema.py` (#821) | The ten operations of the plan data the GUI keeps in project settings (domain `plan_data`, toolset `garden`): task status, propagation dates, crop-rotation records, amendment preferences and the shopping list, each over one command of `core/commands.py` (`SetTaskStatusCommand`, `SetPropagationOverrideCommand`, `SetCropRotationCommand`, `SetAmendmentPreferencesCommand`, `SetShoppingItemCommand`). Beside each operation that checks an agent's ids sits the body the widgets call with an id they already hold (`apply_task_status`, `apply_propagation_steps`, `replace_bed_records`, `apply_shopping_item`), plus `is_crop_rotation_bed` and `crop_rotation_history`. The schema file has the result models and the `OMITTED` marker. | ids + values → one command → plain dict |
| `services/library_migration.py`, `services/library_transfer.py` (#767, ADR-073 addendum) | `library_migration.ensure_library_ready`: one-time idempotent copy of the legacy library (custom plants, seed inventory, companion rules, guilds, templates, plant lists) into `<Documents>/Open Garden Planner/Library`, atomic never-overwrite copies, `README.txt`, `.library-migrated` marker, session fallback to the legacy folder on failure (no marker, retry next start). `library_transfer`: `.ogplib` ZIP writer/reader (`manifest.json` + one JSON per store), merge-only import validation with hostile-archive limits, stable refusal codes, probe packet helpers for the MSIX update measurement. | library stores, path → archive file / validated archive / migration outcome |
| `ui/operations/libraries.py`, `ui/operations/guilds.py`, `ui/library_actions.py`, `core/agent/library_schema.py` (#822) | The operations on the libraries outside the plan. `libraries.py`: the plant lists and favourites (`list_plant_lists`, `create_plant_list`, `add_plant_list_entry`, `update_plant_list_entry`, `set_favorite`, `import_plant_list`, ...), the seed inventory (`save_seed_packet`, `delete_seed_packet`) and the custom plants (`save_custom_plant`, `delete_custom_plant`), each `app_data` and not undoable, with the helpers the GUI shares (`plant_species_of_item`, `species_record`, `SEED_FIELDS`, `PLANT_FIELDS`). `guilds.py`: `list_guild_templates`, `save_guild_template`, `list_guilds` and the three one-step plan writes `insert_guild`, `add_to_guild`, `remove_from_guild`. `OpContext` hands out the stores (`plant_list_store`, `seed_inventory`, `plant_library`, `guild_library()`). `ui/library_actions.py` is what the stars and the gallery's "Add to List" call (`toggle_favorite`, `add_to_list`). `library_schema.py` is the Qt-free pydantic result shapes (`LibraryWriteResult`, `PlantListsView`, `SeedPacketListView`, `CustomPlantListView`, `GuildListView`, `GuildWriteResult`, ...). | ids + values → store write or one command → plain dict |
| `core/agent/file_actions_schema.py` (#823) | Qt-free result models of the File-menu tools: `ImageExportResult` (PNG/SVG), `DxfLayerList`, `DxfImportSummary`, `PrinterList`, `PrintResult`, `PlanTemplateList`, `RecentPlanList`, `RecentPlansCleared`. Each tool has its own model so `ExportResult`'s published schema stays unchanged. | operation dict → tool result |
| `ui/operations/plan_setup.py`, `core/plan_setup.py`, `core/plan_setup_commands.py`, `core/agent/setup_schema.py`, `agent_api/tools/plan_setup.py` (#833) | The plan's own settings (domain `plan_setup`, eighteen operations and tools): the garden location, the canvas size, the ruler guides, the background images, the seasons and the two permaculture switches. `plan_setup.py` holds the bodies and the GUI refusal texts (`refusal_messages`); `core/plan_setup.py` the Qt-free rules (`build_location`, `parse_guides`, `calibrated_scale_factor`, `check_image_path`, `suggest_season_path`, `season_entries`); `core/plan_setup_commands.py` the commands (`SetLocationCommand`, `ResizeCanvasCommand`, `SetGuidesCommand`, `SetBackgroundImageStateCommand`; an image is added and removed with `CreateItemCommand` / `DeleteItemsCommand`); `setup_schema.py` the tools' own result models. The File menu's location, canvas-size, import and season entries, the guide gestures (`CanvasView._set_guides`), the image's context menu and calibration, and the two Layers panel switches call these operations. | values + ids → one command (or a season file) → plain dict |
| `ui/operations/settings.py`, `ui/operations/view_state.py`, `ui/operations/sun_clock.py`, `core/app_settings.py`, `core/view_state.py`, `app/view_controls.py`, `ui/canvas/selection_controls.py`, `core/agent/app_state_schema.py`, `agent_api/tools/settings.py`, `agent_api/tools/view_state.py`, `agent_api/tools/sun_clock.py` (#824) | Settings, the view and the sun clock as nine tools in three domains (`settings`, `view_state`, `sun_clock`), none an undo step. `core/app_settings.py` is the table (Group A adjustable, B never exposed, C not a choice) and the value checks; `core/view_state.py` the Qt-free names (tabs, toggles, zoom range). `app/view_controls.py` (`ViewControls`) is the one place that changes a View-menu toggle, the tab, the fullscreen preview and every menu tick (and applies a saved setting: theme, auto-save, 3D look), reached through `OpContext.view_controls`. `ui/canvas/selection_controls.py` is the only module that reads and writes the selection for the two selection tools (`ui/operations` otherwise never does). `CanvasView.fit_rect_in_view` shows a scene rectangle; `ToolManager.registered_types` lets `set_active_tool` refuse a type without a tool. `app_state_schema.py` holds the tools' result models. The View menu, Edit > Auto-Save, Theme and Language entries are `bind_action` declarations that call these operations. | key + value, or view fields → `ViewControls` → plain dict |
| `ui/operations/network.py`, `services/network_fetch.py`, `agent_api/network.py`, `agent_api/tools/network.py`, `core/agent/network_schema.py`, (#834, ADR-084 addendum) | The actions that use the network, in three phases. `ui/operations/network.py` (domain `network`) holds `search_plant_catalog` (offline), the `prepare_*` operations (main thread: validation and the keys, returned inside a request object) and the apply operations `apply_species_record` (one `ApplySpeciesCommand`, also run by the search dialog's OK), `store_companion_data` (the app-wide companion cache, not undoable; also run by the companion panel) and `apply_satellite_background` (one `CompoundCommand` of `DeleteItemsCommand`, `ResizeCanvasCommand`, `CreateItemCommand` and, when the import binds, the georeference's `SetGeoreferenceCommand`: old background images out, the canvas resized, the picture in, the picture's corners bound to their WGS84 positions; also run by File > Load Satellite Background). `services/network_fetch.py` is the Qt-free, socket-free phase 2 the GUI and the tools share (the request objects, whose `repr` hides the keys, and the fetches over the existing clients, each failure its own sentence). `agent_api/network.fetch_off_main` runs a fetch in a worker thread under one deadline with a cancel flag. | ids, values → request → fetch → one command → plain dict |
| `core/georeference.py`, `core/agent/geo_tools.py`, `ui/operations/plan.py` (georeference), `agent_api/tools/plan.py` (#1041, ADR-086) | One plan-level WGS84 anchor and its commands. `core/georeference.py` (Qt-free) holds the immutable `PlanGeoreference`, the tangent-plane conversions, the similarity/affine fit and the satellite binding; `core/agent/geo_tools.py` builds the read view and calibrates from tool arguments; `ui/operations/plan.py` holds `get_georeference`, `set_georeference`, `clear_georeference` and `calibrate_georeference`, each write ONE `SetGeoreferenceCommand` (`georeference_command` is the one builder), and File > Clear Georeference is bound to `clear_georeference`. The satellite import adds the same command to its own compound, so one undo restores the picture, the canvas and the anchor together. The runtime sequence is in §6 ("Plan georeference"). | values + control points → one command → plain dict |
| `ui/operations/view3d.py`, `core/agent/schema_view3d.py`, `agent_api/tools/view3d.py` (#835, ADR-084 addendum) | The remote control of the 3D workspace (domain `view3d`, toolset `view`, eleven operations and tools, none an undo step): `get_3d_state` (open read), `set_workspace_mode` (mode and the Garden Plan tab), `reset_3d_view`, `set_3d_walk`, `set_3d_analysis`, `set_3d_years_ahead` (moves the one sim clock), `set_3d_weather` (kept with the plan), `set_3d_photo_mode`, `save_3d_photo`, `record_3d_tour` (returns at once; the recorder is the capture coordinator's) and `cancel_3d_recording`. `_engine` is the one guard: the blocker's code and sentence (`workspace_capture.BLOCKERS`) instead of a setter that does nothing, and `recording` while a tour writes a file. The pane's own controls (`Workspace._run_operation`, `workspace_context`) run the same bodies. `schema_view3d.py` has the tools' own result models and the tour key. | values -> workspace setter / photo / recorder -> plain dict |
| `ui/operations/constrained.py`, `core/commands.ConstraintFollowCommand` (#825, #1317, ADR-036 and ADR-084 addenda) | The agent's edits of a constrained object and of a group member under the GUI's rules. `plan_constrained` tries an edit and the committed solve of its constraint component (`CanvasView.constraint_solve`), checks every constraint with the Constraints panel's test, restores the plan exactly and returns ONE command (the edit plus a `ConstraintFollowCommand` with the solver's moves and rotations); the preflight helpers (`require_not_fixed`, `require_outside_groups`, `component_ids`) and the result rows (`centres`, `moved_objects`) are shared by the move, resize, rotate, vertex and species operations. `register_live_edit_with_solve` registers the Properties panel's live resize with its solve in one step. | edit command + pinned ids + component -> one command, or `OperationRefused` |
| `ui/operations/binding.py` (`bind_action`, `bind_signal`, `declare_key`; #815) | Gate G7's declaration helpers: a GUI entry point (menu action, signal connection, key test) states `op="<operation>"` or `view_only="<reason>"`, both string literals so `scripts/agent_parity_gui_sources.py` reads them without running the code. A malformed declaration is refused; the `op=` name is checked against `OPERATIONS` by a test, not at run time. The declaration is forced, not proven. | GUI entry + declaration → the bound action/connection |
| `app/agent_host.py` (`AgentHost`; #813, #826) | Wiring only. `dispatch(name, params)` is the one path from a tool to its body: look it up in `OPERATIONS`, hop to the main thread once with the spec's `timeout_s`, behind the sun-map export gate (`waits_for_sun_map`: `render`, `export_pdf`) or with the bounded `warming_up` retry (`retry_codes`: `render_3d`, reading `AGENT_BUILD_WAIT_S`/`AGENT_POLL_S` at call time). `call_operation(name, **params)` binds the named arguments (`OperationSpec.bind`) and calls `dispatch`; `run_operation` runs a body inline for a GUI handler on the main thread. `build_dispatcher()` returns the server's `OperationDispatcher` (every capability, the plan date from the context); real-client integration tests serve the same object. Holds the one `OpContext` (also handed to `CanvasView.op_context`) and starts/stops the server (`_maybe_start_agent_api`, `_start_agent_api`, `_stop_agent_api`). It has no per-operation method: the #813 shims and their window forwarders were deleted in #826, and `tests/unit/test_agent_host_dispatcher.py` refuses a new one under any name. | tool name + arguments → operation result |
| `core/agent/`, `services/agent/` (#813) | The Qt-free and service halves of the Agent API, moved below `agent_api` because `ui/operations` needs them and `ui` may not import `agent_api`: `core/agent/{schema,mapping,queries,history,creates,edits}.py`, `services/agent/{domain,exports,render}.py`. Each old `agent_api/<module>.py` is a shim that replaces itself in `sys.modules` with the moved module (the `app/settings.py` pattern, ADR-068), so old imports, monkeypatch targets and class identity hold. The rows below name the moved modules by their new paths. | — |
| `agent_api/bridge.py` (`MainThreadBridge`) | Run a callable on the Qt main thread from any thread and return the result (queued signal + `concurrent.futures.Future`). `abort_pending()` fails in-flight calls for clean shutdown. The reusable write-ready core. | `run_on_main(fn) → fn()`'s result |
| `agent_api/providers.py` (`OperationDispatcher`, `CAPABILITIES`, `stub_dispatcher`; #813, #826) | Qt-free. `OperationDispatcher(run, capabilities, plan_date)` is the type every tool module's `register(r, providers)` and the server take: `call(operation, **params)` (named arguments only) hands the call to `run`; `has(capability)` answers for the two `CAPABILITIES` a tool asks about (`render_3d`: without it `render_3d_view` refuses; `get_plant_lists`: without it the `garden://plant-lists` resource reads the library store itself), an unknown name raising; `plan_date` gives the `plan-my-week` prompt the plan's date (else today). `stub_dispatcher(**answers)` builds one for a server without the app (`--selftest`, the surface snapshot, tests): it answers only the operations named (others raise `StubDispatcherRefusal`), has a capability only when it answers that operation, and refuses a name that is no registered operation. The module and the handlers' receiver name `providers` are kept because gate G4 (`scripts/agent_parity_tools.py`) reads `providers.call("<operation>", ...)` sites. The adapter bundle it held until #826 is deleted. | operation name + named arguments → `run`'s result |
| `core/agent/schema.py` (`PlanSummary`, `ObjectRef`, `ObjectDetail`, `GeometryResult`, `Diagnostic`, `Measurement`, `RenderMeta`, `ExportResult`, `WriteResult`, `HistoryResult`) | Curated, stable pydantic contracts for agents, decoupled from `.ogp`/`FILE_VERSION`. `WriteResult` (D2.0–D2.6) is the write-tool confirmation (`item_id`/`action` ∈ create|move|set_position|delete|resize|rotate|set_species|set_parent_bed|set_vertex|add_vertex|delete_vertex|arrange|set_object_layer|create_layer|rename_layer|delete_layer|set_active_layer|set_layer_property / `undo_description` + resulting `x`/`y` where applicable, plus the shape/edit fields). `GeometryResult` and its point/anchor/constraint/curve/leader models are the curated live low-level read; `HistoryResult` describes one global GUI/agent `undo`/`redo` call and reports the post-call `can_undo`/`can_redo` state. `set_active_layer` deliberately has no undo description because it changes session state only. The `action` `Literal` values are themselves drift guards. Qt-free. | models |
| `core/agent/mapping.py` (`plan_summary_from_snapshot`) | Pure map from a `snapshot_dict` to `PlanSummary`; classifies beds/plants/shapes by `object_type` (name sets drift-guarded). Qt-free. | dict → `PlanSummary` |
| `agent_api/prompts.py` (`render_audit_plan_prompt`, `render_describe_garden_prompt`) | Pure text builders for the two `audit-plan`/`describe-garden` MCP prompts (D1.5): compose prose from an already-built `PlanSummary` + `Diagnostic`/`ObjectRef` list (no snapshot access of its own — callers in `tools/prompts.py` do the two `providers` hops). Caps `describe-garden`'s per-object listing at 50 (`_MAX_DESCRIBED_OBJECTS`, "...and N more — use list_objects" beyond that). Qt-free. | `PlanSummary` + `list[Diagnostic]`/`list[ObjectRef]` → prompt text |
| `core/agent/queries.py` | Pure structural/spatial functions over the snapshot dict: `list_objects`, `get_object`, `objects_in_region`, `objects_in`, `plants_in_bed`, `nearest_objects`, `measure_distance`, plus `object_bbox`/`object_center` geometry normalisers. Qt-free, linear scan (no live quadtree). | dict + filters → `ObjectRef`/`ObjectDetail`/`Measurement` (or raw dicts) |
| `core/agent/site_queries.py` + `core/site_measure.py` | Read-only site measurements (`measure_area`, `measure_length`, `measure_clearance`, `measure_points`, `measure_path`, `measure_to_object`, `site_extents`) and heights (`get_object_height`, `list_object_heights`). `core/site_measure.py` is the one Qt-free geometry core (shapes in scene cm after rotation; segment distances shared by every tool; bearings; georeference link); `site_queries.py` maps snapshot dicts to the `schema.py` result models and reads vertical heights from `core/object_height.resolve_height`. No provider seam: snapshot only (the `snapshot` operation attaches each top-level polygon's and polyline's Qt-mapped `scene_points`), nothing mutates. In `core/agent/` so the `set_object_height` operation can read heights through it. | snapshot dict + ids/points → `AreaMeasurement`/`Clearance`/`PointMeasurement`/`ObjectHeight`… |
| `core/agent/creates.py` (`build_create_dict`, `CREATABLE_TYPE_NAMES`, D2.1/D2.5) | Pure validation + `.ogp`-dict building for `create_object`: routes each supported type to its serialised shape (plants + round containers → circle; rect-like objects → rectangle; plus ellipse, polygon, polyline, and callout families (D2.5), applies the gallery-drop default plant radii, converts the API's **centre** to the rectangle serializer's top-left anchor, and refuses unsupported types, shape/dimension mismatches, non-positive/non-finite numbers, and callout offsets outside `2 * max(canvas_width_cm, canvas_height_cm)`. Inlined `ObjectType` name sets keep it Qt-free (drift-guarded by `tests/unit/test_agent_api_creates.py`). | creation params → loader-shaped item dict |
| `core/agent/edits.py` (`validate_resize_request`, `validate_rotation`, `require_plant_parent_type`, `validate_scene_point`, `validate_vertex_index`, D2.2/D2.3/D2.6) | Pure validation for the edit tools, the counterpart to `creates.py`: absolute resize dimensions against the object's shape (reusing `creates'` finite/positive/sane-extent bounds, including the plant-diameter cap), rotation angles (finite, plausible, normalised into `[0, 360)`), plant-parent eligibility, and D2.6 finite/canvas-reachable scene points plus zero-based vertex indices and deletion-minimum enforcement. Inlined `PLANT_PARENT_TYPE_NAMES` is drift-guarded by `tests/unit/test_agent_api_edits.py` (note `TRELLIS` is a plant parent but not a soil container, §8.14/ADR-017). Shape and vertex *capability*, including the actual 3/2 minimum, is decided on the main thread by the item's own `geometry_apply` protocol, not by a name set here. | edit params → validated dimensions / angle / point / index, or `ValueError` |
| `set_object_height` operation (`ui/operations/properties.py`, `core/agent/edits.validate_object_height`, `SetObjectHeightResult`) | **Write (#1043).** Sets or clears `metadata["object_height_cm"]` through the property table's `object_height_cm` row (`property_command`, the Properties panel's own command, one undo step); a value the object already has pushes no step and returns `changed: false`, as the tool's published description states. Validation is finite, `0 < h <= object_height.MAX_EXPLICIT_HEIGHT_CM` (5000); the gate is the table's height rule (`shows_height_field`); the echoed resolved height comes from `site_queries.get_object_height` on a fresh snapshot. No provider field (ADR-084). | `(item_id, height_cm \| None)` → `SetObjectHeightResult` dict |
| `agent_api/diagnostics.py` (`diagnostics_from_records`) | Maps harvested warning-flag records to `Diagnostic` (companion/spacing/soil/capacity/rotation); positive indicators are not reported. Qt-free. | `list[dict]` → `list[Diagnostic]` |
| `services/agent/render.py` | Qt-**touching**. `resolve_image_pixel_size` (pure) clamps requested width + derived height to `[128, 2048]`. `render_canvas_image` resolves the default region, temporarily hides non-allowlisted layers, calls `services/scene_rendering.render_scene_region`, and PNG-encodes — one atomic main-thread call. | scene + region/layers/width → PNG bytes + render metadata dict |
| `services/agent/exports.py` | Qt-**touching**. `resolve_export_path` (pure-ish) resolves a target path via `app/paths.py`'s chokepoint (no `file_path`) or an explicit path (suffix forced, parent must exist); `resolve_input_path` resolves a file a tool reads (the name as given, the file must exist); both join a relative path to the plan's folder through `resolve_plan_relative`, never the working folder. `save_plan_file`/`export_pdf_file`/`export_dxf_file`/`export_csv_file` call the same `PdfReportService`/`DxfExportService`/`ExportService`/`ShoppingListService`/`ProjectManager.save` the GUI's File menu uses — no new export logic. | scene + `ProjectManager` + path/options → written file + `ExportResult` dict |
| `core/project.py` (`ProjectManager.snapshot_dict`/`diagnostics_snapshot`/`save`/`load`) | In-memory, read-only `.ogp`-shaped dict (+ `agent_meta`) via `_build_project_data(scene, sync_journal=False)`; harvests each garden item's warning flags into Qt-free records; `save()` persists to disk and updates `current_file`; `load()` clears every serialized document item (including callouts and Arc/Bezier) through one predicate while leaving compare/dimension overlay lifecycle to their owners. | scene → dict / `list[dict]` / file |
| `services/ai_client_onboarding.py` (D1.6, generalized by #366) | Qt-free. **Clients are data**: each is one frozen `ClientTarget` record in `TARGETS`, and the three things that genuinely differ between them are independent fields — `container_key` (a possibly-dotted path: `mcpServers` / `mcp_servers` / `mcp.servers`), `syntax` (`json` / `jsonc` / `toml`), and `entry`/`cli_argv`. `detect_clients()` derives every row from that table (plus a `registered_url` read that distinguishes registered / stale), so a new client needs no new branch here, and none in the dialog beyond its one-line note. `install_to_client()` prefers the client's own CLI and otherwise merges directly, choosing fail-closed from the record's `ownership` (a required field — a safety decision must never be inherited from a default). The merge itself routes on `syntax` through one shared backup / atomic-replace / foreign-key-preserving path, with a surgical TOML append that is **parse-checked before writing** and a JSONC-tolerant reader for comments and trailing commas. A record may also declare `merge_supported=False`, which makes every route that would re-serialise a foreign file **refuse and explain** instead — OpenCode does, because JSON has no table structure to splice and rewriting it would eat the user's comments. Six targets: Cursor, Claude Code, OpenCode, Codex, Gemini CLI, and Claude Desktop (detection-only — it cannot reach a localhost server). `generic_snippets()` is the always-available, always-read-only vendor-agnostic route. See ADR-035. | url + client id → `ClientInfo` / `InstallResult` |
| `ui/dialogs/connect_ai_assistant_dialog.py` (`ConnectAiAssistantDialog`, D1.6/#366) | Thin Qt shell, registry-driven: it renders a row per detected client, so it gained OpenCode, Codex and Gemini CLI with **no vendor-specific code** beyond one per-client note in `_manual_note_for` (completeness-tested). Owns all translated copy. The **read-only** connect URL is the default copy action and the write URL sits behind a separate, explicitly-worded button (#366: the old single button copied the write-enabled URL, so the default thing a user pasted into a chat was a live credential). Each row reports detected / registered / **stale** and is re-read from disk after a successful Add; a generic "Other AI clients" group is always present. Reached from Help → "Connect AI Assistant…" and Preferences → Agent API → "Connect…", both via `GardenPlannerApp.agent_api_running_url()`. | server URL → registered client config / clipboard |
| `ui/canvas/geometry_apply.py` (`apply_rect_like_geometry`, `apply_rotation`, `build_*_resize`, `build_*_vertex`, D2.2/D2.6) | Qt-**touching**, main-thread only. **The one geometry-command apply path**: rect-backed resize/rotation plus the `MoveVertexCommand`/`AddVertexCommand`/`DeleteVertexCommand` builders shared by interactive vertex commits and Agent API writes. The authoritative caller list and deliberate rect-resize exceptions live only in this module's docstring. Rect apply is `prepareGeometryChange` → `setRect` → #219 transform-origin re-pin → `setPos`; vertex apply delegates only to the item protocol. `local_vertex_for_scene` reuses the exact current local point for an unchanged live vertex, so inverse-transform noise is detected as a no-op rather than becoming an empty Agent API command. | item + target geometry → `(old, new)` command state / applied geometry |
| `ui/canvas/group_poses.py` | Validates that detached group members have representable poses. Captures scene and local poses for `UngroupCommand` and converts scene transforms to each member's stored geometry. | group member and pose to detached geometry or exact undo state |
| `ui/canvas/geometry_inspect.py` (`describe_geometry`, D2.6) | Main-thread live projection into the curated Agent geometry shape. Uses `mapToScene` for current polygon/polyline vertices and Bezier anchors/handles, reads native extents/radius/rotation, emits Arc/construction/leader/group data, and projects constraint records in deterministic order. It never reads geometry from the raw serializer and never mutates the scene. | live `QGraphicsItem` + centre/constraints → schema-shaped plain dict |
| `app/application.py` (wiring) | `_setup_agent_api` (bridge + deferred auto-start); `_maybe_start_agent_api`/`_start_agent_api`/`_stop_agent_api` (the only methods that forward to `AgentHost`); `_on_frost_alerts_ready` (keeps the calendar's frost alerts for `OpContext.frost_alerts`); `_on_preferences` (live restart), `closeEvent` (abort + stop), `agent_api_running_url` (D1.6, the single accessor both the Help menu and Preferences dialog query — never a settings/widget-state reconstruction) and `agent_api_write_token`, `_on_connect_ai_assistant` (D1.6, opens `ConnectAiAssistantDialog` with that URL). No agent body lives here. Many GUI handlers call their operation with `self._agent_host.op_context`; the ones that still build their own command are TD-043. | settings + signals → server lifecycle |

The D2.4/D2.5 extension keeps the server/operation split intact: layer reads
map the existing snapshot records into the curated `Layer` model, layer writes
call the existing layer commands on the Qt main thread, and shape creation
builds loader-shaped dictionaries in Qt-free `core/agent/creates.py` before
the application performs the loader call. `HOUSE` plus `ROOF_RIDGE` is the
only multi-item creation and is submitted to `CreateItemsCommand` as one
atomic undo step. The shared Qt geometry-only `core/roof_ridge.py` helper is
also used by the interactive polygon tool; it deliberately has no scene, item,
or command dependencies.

D2.6 keeps the same split: `edits.py` validates points and indices Qt-free;
`geometry_inspect.py` performs the live main-thread read; `geometry_apply.py`
constructs the one vertex command path shared with the GUI; and the operations
(`ui/operations/objects.py`, `geometry.py`) own policy and orchestration. Absolute positioning computes
a delta and enters the existing move helper rather than duplicating child or
bed-reparenting behavior. Constrained edits use the shared trial solve and reject changes to locked followers.
`get_geometry` remains the unauthenticated explanatory read.

`core/surroundings.py` validates the surface and plot elevation (#962, ADR-093).
`ui/dialogs/surroundings_dialog.py` edits the pair. The GUI and agent both use
`ui/operations/plan_setup.py` for the one undoable change.

D3 adds domain adapters over companion, succession, task and soil services. With
editing enabled the server registers 243 tools, 7 resources and 6 prompts. The 68 open
reads remain available without editing. Section 8.19 lists tools by gate and toolset.
`agent_api/tools/network.py` uses the calendar's `ForecastHolder` for `weather_forecast`.
Refresh joins or starts the calendar worker. Polling reads its current state.
`agent_api/tools/view3d.py` routes `set_3d_walk_pitch` through the same walk controller as
vertical dragging. Both tools need the editing token and leave plan history alone. The
snapshot `tests/data/agent_api_surface.json` is the exact record (#811, ADR-084). `services/agent/domain.py`
curates task lists/month buckets and soil records/recommendations/mismatches;
`schema.py` owns the per-bed models and explicit soil aggregate envelopes.
`prompts.py` composes the four D3 briefs from those curated views. The task/soil
extension contributes nine tools and `plan-my-week` / `plan-soil-amendments`.
`AgentHost.build_dispatcher()` is the one production dispatcher used by the server and
real-client integration tests. Four D3.3/D3.4 writes reuse existing manual-task
and soil-test commands, with one undo step each.

`services/task_generator.py` owns the injected-date snapshot, explicit
calendar-year/actionable filtering, date-window generation and shared propagation
calculator. `services/soil_service.py` owns effective-record/provenance/history
resolution and the canonical mismatch `(reason_code, display_text)` builder.
The agent adapters add no second urgency, amendment or soil-health computation.

## 5.7 Theme, Icon & Plant-Art System (#279/#281, ADR-039/ADR-040)

Black-box view of the visual-refresh subsystem. See §8.4 (theme/tokens), §8.21 (icon system), §8.22 (plant sprites), FR-UI-THEME, FR-UI-ICON, FR-PLANT-ART.

| Building block | Responsibility | Interface (in → out) |
|----------------|----------------|----------------------|
| `ui/theme.py` | Single source of truth for every chrome color: `ThemeColors.LIGHT/DARK` (incl. the #279 semantic tokens), the generated application stylesheet (typography/color/button roles as dynamic-property rules, banner/card rules), live-palette helpers (`theme_color`/`theme_qcolor`/`rgba`/`is_dark_theme`/`set_text_role`), the application palette built from the tokens (`build_palette`) and the colour-scheme pin (#791), the geometry roles `set_compact` / `list_row_size_hint` (#796), `contrast_ratio` / `readable_on` for data colours, `register_theme_listener`, `CATEGORY_ICON_TINTS`, and `apply_theme()`'s duck-typed propagation walk (`apply_theme_colors` / `refresh_theme_icons`). | `ThemeMode` → styled app + notified subscribers |
| `ui/icons.py` | Central themed icon provider — the ONLY render path for `resources/icons/ui/`: substitutes theme colors into the contract SVG text before rasterizing (QSvgRenderer paints raw `currentColor` black), renders at devicePixelRatio, Normal + fully-grayed Disabled modes, cache per (name, size, dpr, tint, accent) cleared via theme listener; `None` for unknown names so every caller's text fallback survives. | name (+ size/tint) → `QIcon`/`QPixmap` \| `None` |
| `resources/icons/ui/` | The icon set: 150 Tabler-vendored (MIT, pinned v3.45.0; 62 in #279 + 88 in #310) + 12 bespoke glyphs (10 in #279, `lawn` + `partly_cloudy` in #310) on the 24×24 currentColor+sentinel contract, with the binding house-style README, `PROVENANCE.md` (cross-checked by the gate in both directions) and the vendored MIT license text. | files |
| `scripts/normalize_icons.py` / `check_icon_conformance.py` / `vendor_tabler_icons.py` | Icon asset-forge toolchain: deterministic SVG canonicalizer (idempotence is itself a gate; `--check` for CI drift), mechanical contract+provenance gate (pinned into pytest by `tests/unit/test_icon_conformance.py`), pinned-release Tabler vendoring (the PROVENANCE reproduction recipe). | SVG files → normalized/verified set |
| `scripts/generate_plant_sprites.py` | Procedural plant-sprite generator (#281) — the single source of all 130 plant SVGs: 13 seeded deterministic archetype builders over shared primitives (leaf rings, occlusion, fruit/bloom features) driven by per-species recipe tables — which it loads from `core/plant_art/recipes.py` since Phase 17 L1.7, by file path, so that it still needs nothing but the standard library (the 3D plant builder reads the same tables; output byte-identical across the move); refuses unknown recipe keys; `--check` verifies committed files byte-match regeneration (pinned into pytest by `tests/unit/test_plant_sprite_conformance.py`). | recipe tables → `resources/plants/*.svg` |
| `scripts/make_sprite_resolution_golden.py` | Provenance of `tests/fixtures/plant_art/sprite_resolution_golden.json` (L1.7): the 2D sprite resolver kept statement for statement, the question list and the golden's writer (`--check`); `--differential` holds the production rule and the renderer against that copy with sprite files missing. The rule **#446 replaced** is kept there as `legacy_resolve`, and `--legacy-diff` prints what the change did to every case (74 answers over 37 names). | rule → golden rows / mismatches |
| `scripts/measure_plant_forge_shape.py` / `scripts/benchmark_forge_control.py` | #1230 forge controls: shape/LOD/topology diagnostic over every recipe and the six tree controls (`forge_control.py` pure helpers: digests, leaf chords, mask area/holes/extent, fail-closed validators), paired base/candidate live-sweep benchmark and the versioned `quality/forge-control/summary-v1.json` + `cost-table-v1.md`; `scripts/render_plant_forge_shots.py` equal-size above/path/45° shots with silhouette and fixed crop; `tests/integration/view3d_forge_live_driver.py` drives the real `ForgeWorker.update_camera` route. | recipes, worktrees → diagnostics, shots, summary JSON/Markdown |
| `scripts/measure_plant_art_3d.py` | The numbers the plant builder's tests and documents state (L1.7), measured with the unit tests' own instruments: `truth` (built to the data? what the fit repaired, where the foliage's mass is), `reach` (how far outside the canopy circle), `clones` (how alike two ids are), `shapes` (triangles and bytes), `scrub` (a date scrub tick by tick, warm and cold, in milliseconds and reference units), `growth`, `cache`. Not part of the suite. **Isolates itself** at import (`isolate`): `scrub` loads plans, and a load writes the settings' recent-files list — so the script rebinds the settings names to a per-process test key and points the profile variables at a temporary directory, as `tests/conftest.py` does for the suite. | builder → tables of measurements |
| `scripts/mutation_check_plant_art.py` | Mutation check for the plant art (L1.7): 97 single-rule breaks of the tables, the sprite rule, the renderer's use of it, the snapshot's plant params and the 3D plant builder, each run against the tests that must notice — on a temporary copy of the tree, never on the checkout. Not part of the suite; run by hand after changing any of them. | sources → KILLED / SURVIVED / STALE per mutant |
| `resources/plants/` | Generated "Lush Sprite" set: 115 species + 15 category SVGs with the binding style contract (`README.md`, incl. the gated visual-weight rule) and `PROVENANCE.md` (generator = provenance, no external assets); consumed unchanged by `core/plant_renderer.py`. | files |
| `scripts/generate_asset_forge_textures.py` | The texture forge (#264 → #309, Package 3b) — the single source of all 24 fill-pattern PNGs: one seeded recipe per texture over a numpy float64 torus painter (analytic AA primitives with radial shading and occlusion halos, periodic noise, torus Voronoi, wrap-aware blur); `--check` verifies committed PNGs are pixel-identical to regeneration (pinned by `tests/unit/test_texture_forge_conformance.py`); `--only` for subsets; rewrites only changed files. Replaces the Qt-painted `generate_textures.py` (deleted). | recipes → `resources/textures/*.png` |
| `scripts/check_texture_tileability.py` | Seam-vs-98th-percentile tileability metric (threshold 1.6) for every texture; pinned for all 24 by `tests/unit/test_texture_tileability.py`. | PNG → ratio per axis, exit 1 on any seam |
| `resources/textures/` | Generated "Lush" texture set: 24 × 256² RGB PNGs (1 px = 1 cm), seamless on a torus, tint-readable, with `PROVENANCE.md` (generator = provenance, per-file register). | consumed unchanged by `core/fill_patterns.py` |
| `scripts/generate_object_sprites.py` | Procedural object-sprite generator (#308, Package 3a) — the single source of all 26 furniture/infrastructure SVGs: a `MATERIALS` anchor table + reusable material primitives (planks, discs/rings, fabric, metal, glass, water, granular fills, glow/flame) composed by one seeded builder per object; no baked shadow, viewBox = default footprint; `--check` verifies committed files byte-match regeneration (pinned into pytest by `tests/unit/test_object_sprite_conformance.py`). | builders → `resources/objects/*/*.svg` |
| `resources/objects/` | Generated "Lush Object" set: 17 furniture + 9 infrastructure SVGs with the binding style contract (`README.md`, incl. the gated visual-weight band and the add-a-type checklist pointer) and `PROVENANCE.md`; consumed unchanged by `core/furniture_renderer.py`, letterboxed by `gallery_data.render_svg_thumbnail`. | files |

## 5.8 Qt Quick 3D Spike — retired (Phase 17 L0 → L1.10, ADR-048)

The GO/NO-GO spike for the renderer switch (`spike_q3d/`, reached only via `--spike-q3d`) was
never part of the product, and L1.10 deleted it with the flag (ADR-048's closing addendum). Each
of its parts has a production successor:

| Spike module (deleted) | What it did | Where that lives now |
|------------------------|-------------|----------------------|
| `runner.py` | CLI: plan → ground bake, models, the shot × preset board, the probes the flags asked for; everything written to disk | `scripts/render_beauty_board.py` (§5.14) and the render-tier tests; the self-test render in `ui/view3d/quick3d/selftest.py` |
| `meshes.py` | Qt-free numpy geometry: plant archetypes, roofs, fences, beds, grass | `core/scene3d/mesh.py`, `build.py` and `builders/` (§5.10) |
| `quick.py` | the only Qt Quick 3D importer: geometry, textures, hosts, sun / sky / camera, grabs, picking | `ui/view3d/quick3d/` (§5.11) |
| `qml/` | the scene, its environment, sky probe, shadows and shaders | `ui/view3d/quick3d/qml/Garden.qml` and its shaders |
| `probes.py`, `measure.py` | truth probes (shadow IoU, north-up, sky azimuth, picking) and the L0.2 measurements | `scripts/board_probes.py`, `core/scene3d/pick_oracle.py` and the render tier |
| `qt_messages.py` | every Qt message into the log; a shader or QML error fails the run | `ui/view3d/quick3d/qt_messages.py` |

Its measured values that production code still has to equal — the light rigs, the sky inputs,
the fog, the materials, the mesh shapes and probe geometry — are frozen in
`tests/data/l0_spike_reference.json`, which the former drift guards now read (§8.10.13).
`scripts/make_bench_plans.py` stays: it writes the deterministic `tests/fixtures/plans/bench_small.ogp` /
`bench_large.ogp` through the real serializer (`--check` pins them) on a throw-away settings store.

Engine facts measured in the spike live in the `ogp-3d-renderer` skill; the art-direction contract in `ogp-lush-cinematic`; the evidence in ADR-048 and `docs/09-architecture-decisions/adr-048-evidence/`.

## 5.9 Plant Lists & Favourites Subsystem (US-G4, issue #320)

Black-box view of persistent plant collections, favourites, drag-to-canvas orchestration, and list sharing. See FR-LIB.

| Building block | Responsibility | Interface (in → out) |
|----------------|----------------|----------------------|
| `models/plant_lists.py` (`PlantListEntry`, `PlantList`, `PlantListStore`) | Data model and store for plant collections. Persists to `<Documents>/Open Garden Planner/Library/plant_lists.json` using atomic replace (tempfile + `os.replace`). Reserves immutable `favorites` list ID. Emits `changed` signal on any mutation. Supports JSON export/import with versioning and ID re-generation. | CRUD operations, JSON import/export, `changed` signal |
| `ui/panels/plant_lists_panel.py` (`PlantListsPanel`) | Sidebar accordion panel: list switcher (`⭐ Favorites` + custom lists), list action menu (New, Rename, Delete, Export, Import), draggable entries list (`_DraggablePlantListWidget`), entry context menu (Edit Note, Move to List, Update from Plan, Remove), and "+ Add Selected from Plan" bulk button. | store + scene → reactive list & drag UI |
| `ui/canvas/canvas_view.py` (`_create_plant_item_at_scene_pos`) | Canonical unified plant creation helper shared between gallery drops and `plant_list:<entry_id>` drops: sizes footprint (respects `max_spread_cm`), auto-parents to underlying bed, stamps default planting date (US-E8), assigns active layer, runs as a single undo step via `CreateItemCommand`. | `(scene_pos, tool_type, obj_type, radius, ...)` → created `CircleItem` |
| `ui/canvas/plant_grid_tool.py` (`PlantGridTool`) | The Plant Grid tool (FR-PLANT-25). It keeps a multi-press draft (rectangle, rotation, one plant diameter), paints it through `BaseTool.paint_foreground` (ADR-082), builds each plant with `ui/plant_creation.build_species_plant`, and commits through `CreateItemsCommand` (bed membership) plus an optional `GroupCommand` as one undo step. Its control strip has units-aware size/column spacing/width/height fields and snaps move/resize/rotate/size handles. The species search is built by `PlantAPIManager.from_settings()`. | rows, columns, species, grid transform → planted `CircleItem`s (optionally grouped) |
| `ui/canvas/viewport_overlay.py` (`ViewportOverlay`) | The one placement owner for a viewport-parented overlay (#1005, ADR-082): subscribes to zoom, both scroll bars and a deferred viewport resize, asks the tool for an anchor rect and clamps/flips the widget. A paint never moves it. | view + widget + anchor provider → placed widget |
| `core/plant_grid.py` | Qt-free Plant Grid arithmetic (#1005): cell centres, resize edges, whole-centimetre span snapping and local handle positions. | rows, columns, width, height, diameter → tuples/points |
| `core/grid_offsets.py` | Qt-free row-major offset iterator shared by Plant Grid and Create Grid Array; the sign of each step sets its direction in the caller's frame. | rows, columns, row step, column step → `(row, column, dx, dy)` |
| `agent_api/tools/resources.py` (`garden://plant-lists`) | Read-only MCP resource exposing all lists and entries (`id`, `name`, `species_key`, `note`, `added_at`) to AI assistants. | GET `garden://plant-lists` → JSON catalog |

## 5.10 3D Scene Pipeline — Qt-free core (Phase 17 L1.1, #385, ADR-059)

Black-box view of the path from the plan to a 3D engine. Nothing here renders: the engine adapter
is `ui/view3d/quick3d/` (L1.2). The concept, the diff table and the builder how-to are §8.29.1.
`core/scene3d/` imports the standard library, numpy and Qt-free `core` siblings only (pinned by an
AST scan that follows those siblings). That is a statement about the source — no module here uses
Qt — not about the interpreter: importing the package runs `core/__init__.py`, which loads PyQt6
for other `core` modules.

| Building block | Responsibility | Interface (in → out) |
|----------------|----------------|----------------------|
| `ui/canvas/footprints.py` | The ONE footprint extraction. `item_outline` enumerates an item's outline in its own coordinates (which vertices, which centre, radius or stroke width); `item_has_footprint` is the yes/no form of it (`item_outline(...) is not None`, without building the vertices — the Properties panel's height field asks it on every rebuild); `item_footprints` is that outline through `mapToScene`; `plant_canopy_radius_cm` is a plant's canopy at a date. Read by the shadow overlay, the heatmap and the 3D snapshot, so a solid cannot disagree with its shadow. | canvas item (+ date) → `ItemOutline` · scene polygons · radius · a footprint verdict |
| `ui/view3d/snapshot.py` (`snapshot_records`) | Live items → contract-v2 records on the GUI thread: item-local geometry on the record grid, a rigid transform from `sceneTransform()` whose `base_cm` is where the item stands (`item_base_cm`, L1.6; 0 for an item whose parent got no record — nothing stands on a solid the scene does not hold), the resolved height, material and params. A stroke is sorted into outer rings and holes; a polygon that crosses itself is resolved into buildable regions and says so (`outline_resolved`). Bottom-to-top. Left out by design: invisible, untyped and footprint-less items and roof ridges (a ridge is its house's param). Left out and **reported** (the optional `skipped=` list, one log line per item and kind of failure): an item whose record cannot be built, and a second item with an id already taken — one bad item never blanks the view. (The retired Qt 3D view's collector beside it left in L1.10.) | `QGraphicsScene`, plan date (, `skipped=` list) → `dict[str, Record]` |
| `core/scene3d/record.py` | The contract: `Record`, `Transform`, `Material`, `Params`; the field groups behind `geometry_sig` / `transform_sig` / `material_sig`; `quantize_cm` / `quantize_deg`. `footprints` are counter-clockwise OUTER rings, `holes` the clockwise rings cut out of each (both enforced); `regions` pairs them, `plan_area_cm2` is the ground covered. Equality is confirmed on the values (hashes collide). `Material.fill_transform` (raw) and `Material.mesh_fill_transform` (circle turn folded in) are material data (#1320). | plain data |
| `core/scene3d/fill_transform.py` | Qt-free `FillTransform` (moved from `core.fill_patterns`, #1320): lenient `from_dict`/`to_dict`, `brush_transform` through a builder registered by `core/fill_patterns.py`, circle-turn folding (`effective`), `texture_mapping()` for Qt `Texture` UV mapping and `glsl_uniform()` for the custom fill shaders. | four numbers → canvas brush, Texture mapping, uniform |
| `core/scene3d/scene_diff.py` | `diff(old, new)` → `SceneDiff(added, removed, transform, material, geometry, reordered)`: three independent comparisons per surviving item. (The module is not called `diff`, so that `core.scene3d.diff` is the function.) | two snapshots → what changed |
| `core/scene3d/frame.py` | Every frame conversion, once: scene ↔ engine (numpy, determinant +1), item-local → scene (`pose_*`), `engine_pose`, `LocalFrame` (an affine scene transform → rigid transform + local coordinates; non-rigid parts are baked), and `sun_direction_scene`. | floats / arrays → floats / arrays |
| `core/scene3d/polygon.py` | Plane polygons: `signed_area`, `ccw` / `cw`, `is_simple_ring`, `group_rings` (rings → outer rings with their holes), `triangulate_polygon` (the ear clipper; both 3D views shared it until L1.10), `triangulate_region` (outer minus holes, by bridging; bounded in size), `cut_region` (that triangulation, proven by area and orientation, cached) and `is_buildable_region` — the ONE predicate for "a builder can turn this region into a solid", which the snapshot asks for every region it hands on. | rings → regions / triangles / a verdict |
| `core/scene3d/polygon.py` — what an outline may cost and what is remembered | `WorkBudget` and `MAX_REGION_WORK` (one budget of counted work units for everything ONE item's outline needs; `RegionTooLargeError` beyond it), `MAX_ITEM_VERTICES`, `region_work` / `pay_for_region` (a region cut out of what its caller has left), `touching_pairs` and `stack_height` (what the clipper's work on an outline depends on, counted before the clipper sees it), `ring_keyed` (answers about rings, bounded by the vertices held). The clipper's prices and the order of payment are the snapshot's (`ui/view3d/snapshot.py`: `_stroke_regions`, `_outline_regions`, `_resolved_regions`). | sizes and counts → a refusal before the work, or the work within the bound (§8.29.1, §8.11) |
| `core/scene3d/mesh.py` | `Mesh` (float32 positions, normals, linear RGBA, uvs; uint32 triangles) with `validate()`, `merge`, `translated`; `MeshPart` (material kind, shadow flag, tint flag, and since #803 its `surface` or its `surface_runs`); `MATERIAL_KINDS`; `surface_pieces` (one part per surface run: what the engine draws a Model for). | arrays → validated mesh parts |
| `core/scene3d/materials.py` | Qt-free. `TWO_SIDED_KINDS`; since #803 `SURFACES` — what a built part is made of (rubber, plastic, wood, steel, masonry, plaster, roof tile …): its roughness, specular amount and optional `SurfaceDetail` picture (#801: the canvas's own texture, laid by the mesh's uvs or by the face's plane); `detail_of`. Concept: §8.29.12 "Materials". | surface name → numbers and picture |
| `core/scene3d/surface_detail.py` | Qt-free numpy (#801): a canvas texture as the engine samples it on a 3D surface — `detail_texels` (RGBA8: a linear albedo multiplier of mean 1, the height's slopes along u and v), `albedo_multiplier`, `height_slopes`. | RGB picture → texel bytes |
| `core/scene3d/build.py` | The builder seam: `Builder`, `BuilderRegistry`, `default_builder` (prism of the outer rings minus their holes to the resolved height, tinted; nothing without a height; refuses a ring that crosses itself and a number that is not finite in float32), `prism_mesh`, `item_seed`, and `verify_builder` — the test instrument for every builder: purity, mesh validity, the height (fraction or absolute cm) and the plan view — two upper bounds on excess (no hole built over, nothing far outside the footprint), never a demand for coverage. | `Record` → `tuple[MeshPart, ...]` |
| `core/scene3d/sink.py` | `EngineSink` (eleven methods — the eleventh, `set_selection`, since L1.8; `clear()` — hold nothing, legal at any time — is the one recovery needs) and `RecordingSink`, its protocol-enforcing double; `SunState` (angles from `core/solar`), `GroundSpec` (the plan rectangle and, since L1.5, its baked tiles — §5.13). | calls → engine state / a call log |
| `core/scene3d/sync.py` | `SceneSync`: owns the last applied snapshot; builders before the sink is touched; one transaction or none — records, sun and ground together when handed to one `apply`; contains a failing builder; rebuilds items whose builder was registered late; is poisoned by a failing sink until `reset()`, which calls `sink.clear()` and forgets everything. `expected_state()` is the from-scratch reference. | snapshots → minimal sink calls |
| `core/scene3d/builders/` (`production_registry`, `register`, `triangle_budget`, `BUILT_WORLD_KINDS`) | The production builders (L1.6, ADR-059 addendum): one module per family, each a `BuiltBuilder` over a shape function. Buildings (walls + a gable roof from the record's live ridge — only on one plain outline: several rings, a hole or an outline the contract resolved, `outline_resolved`, is the plain block of the regions, for every polygon kind), fences and walls (`lines.py` decides from kind and style; a style no builder knows is a plain panel), beds and containers (frame + soil at `soil_surface_cm`; a raised bed's frame comes from `raised_bed_frame_material` and its soil cap shows the item's own fill, #1322), hedges (seeded). Twelve built-world kinds (`register`, `BUILT_WORLD_KINDS`); `production_registry()` adds the three plant kinds through `plants.register` (`builders/plants.py`, below) — 15 in all, none in both families; every other kind keeps the default prism. Rules and how-to: §8.29.6. | `Record` → `tuple[MeshPart, ...]`, top = `height_cm` exactly |
| `core/scene3d/builders/primitives.py` | Numpy primitives in the item-local frame: `flat_mesh` (every triangle stores its winding normal; `outward=` forces the winding), `boxes`, `bevelled_boxes`, `prism`, `polygon_cap`, `sweep` (profile along a plan polyline, open or closed; corners mitred up to `BEVEL_BEYOND` = 2 offsets, bevelled beyond), `plank`, `lathe` (ring vertices on the 2D circle footprint), `tubes`; `offset_ring` (same corner rule), `split_triangles_by_line`. | arrays → `Mesh` |
| `core/scene3d/builders/palette.py` | The built world's baked colours, each a mirror of a 2D table entry (object-sprite `MATERIALS`, texture-forge literals) naming its source and, since #803, its surface (`SURFACE_BY_COLOUR`); `TINT` for parts that take the item's own colour. Pinned to the generators by `tests/unit/test_scene3d_builders_palette.py`, to `SURFACES` by `tests/unit/test_scene3d_surfaces.py`. | name → linear RGBA and surface |
| `core/object_height.py` (`standing_base_cm`, `soil_surface_cm`, `SOIL_DROP_CM`, `MAX_PARENT_HEIGHT_CM`) | Where the soil of a parent is (L1.6, ADR-037 addendum): 2 cm under the rim of a bed (an assumption), at the height of a container (its fill height); no soil parent, no height, or a height beyond the bound (10 km, the contract's `MAX_LENGTH_CM`, mirrored and pinned: a base derived from it would be out of a record's range) → the ground. One rule for the 3D records, the 2D shadow casters and the bed meshes' soil. | parent type + metadata (+ date) → cm |
| `ui/canvas/footprints.py` (`item_base_cm`, `standing_parent`, `holds_plants`, `footprints_can_self_cross`, `ItemLookup`, `standing_point`, `bed_membership_point`, `shape_contains`, `centre_is_inside`) | Where an item stands: on its parent's soil when it is linked to a visible soil parent (`parent_bed_id`) AND its stable geometric centre (`standing_point`) is inside that parent's shape — else on the ground. The one caller for items: `collect_identified_casters` and `snapshot_records` both use it, and the per-plant sun estimate asks its membership half (`standing_parent`: which soil parent's solid a plant stands in — that parent does not shade it); `ItemLookup` holds each parent's shape for the walk. Also the app's one point-in-bed predicate (`shape_contains`), asked by the link decisions — auto-parenting, the re-link after a drag, the agent's re-link and `link_is_geometric`, `find_smallest_bed_containing` — with the SAME point, `bed_membership_point` (= `standing_point`, #443), so the link and the lift cannot disagree. A known smell: this module is collecting jobs, and `core/commands.py` imports from it (§8.29.6). | canvas item → base in cm |
| `core/shadow_geometry.py` (`ShadowCaster`, `caster_fields`, `shadow_region`) | The shared 2D caster: `(footprint, height_cm, base_cm)`. `shadow_region` turns one item's ring set into ONE region for the sweep - a closed stroke's hole is bridged by a zero-width slit and a self-crossing outline is split into its lobes (#444) - so a simple ring passes through point for point and the shadow golden fixture stays valid. A raised caster's shadow is its ground shadow moved `base / tan α` along the shadow direction; base 0 is the unchanged, released path. Overlay and heatmap consume the same list. A caster is a `ShadowCaster` or an exact `(footprint, height)` pair; anything else is a `TypeError`. | casters + sun → unioned shadow polygons |
| `scripts/measure_built_world_shadows.py` | How each built-world mesh's ground shadow compares with the 2D model's for the same item (area ratio, IoU, and the reach — where the tip is, 3D − 2D in cm — at 15° / 35° / 60°): the source of the table in ADR-059's builders addendum, §8.29.6 and the Shadows row of `ogp-lush-cinematic`. `--check` exits 1 on drift; `tests/unit/test_scene3d_shadow_agreement.py` runs it and holds every copy of the table to it — and runs it once in a process of its own to show that, as documented, it constructs no settings object, opens no plan and writes no file. | builders + 2D shadow model → a table |
| `scripts/mutation_check_built_world.py` | Mutation check for the built world and the base rule (L1.6): breaks one rule at a time in the source - the link alone lifts, the link point is the bounding rect's centre, no bevel, an unknown style is a picket fence, a container's soil 2 cm low … - and runs the tests that must notice. KILLED needs pytest exit code 1 and a failed test; refuses to run on a dirty `src/`. Not part of the suite (but `tests/unit/test_scene3d_builders_mutation_script.py` keeps its mutants from going stale); run by hand after changing `core/scene3d/builders/`, `ui/canvas/footprints.py` or `core/shadow_geometry.py`. | source + tests → killed / survived per rule |
| `core/plant_art/recipes.py` | What a plant looks like, as data (L1.7): the five tables the sprite generator draws from — `PALETTES` (nine, six anchors each), `FRUITS`, `FLOWERS`, `SPECIES` (108 recipes), `CATEGORIES` (15) — plus `palette_key(recipe)`, `FEATURE_KEYS` (the keys a season decides) and `ARCHETYPES` (the thirteen `a=` values). Standard library only; no Qt, no numpy. | recipe tables |
| `core/plant_art/resolve.py` | Which sprite — and so which recipe — a plant gets: `resolve_sprite(kind, species, category, available=…)`, the 2D rule (corrected in #446: a species name is matched as a whole name or alias, not as a substring) with its maps (`SPECIES_SPRITES`, `CATEGORY_SPRITES`, `DEFAULT_CATEGORY`, `PLANT_KINDS`); `resolve_recipe` / `recipe_for` for 3D. `core/plant_renderer` and the 3D plant builder both call it — on the same three inputs: the item's type, its own species string as it is (the record's `sprite_species`) and its category — so the plan and the 3D view draw and build the same sprite. | names → `SpriteRef` (+ recipe) |
| `core/plant_height_estimate.py` | Qt-free canonical illustrative height table (#557): tree 400 cm, shrub/climber 150 cm, perennial/flower/grass/ground cover 60 cm, vegetable/herb 50 cm; category before item kind. Snapshot-only `estimated_height_cm` drives decorative plant geometry and shadows; `height_cm` and analytical sun/shade remain unknown. No plan or undo mutation. | kind + category → estimated cm or None |
| `core/lunar.py` | Qt-free lunar ephemeris for the 3D night (#806): `moon_ecliptic(jde)` (Meeus ch. 47, the 60 + 60 term tables), `lunar_position(lat, lon, utc)` → topocentric geometric elevation, compass azimuth, illuminated fraction and phase angle (ch. 48), waxing, distance, apparent radius, local sidereal time. Pinned against Meeus examples 47.a/48.a and three solar eclipses (`tests/unit/test_lunar.py`). Read only through `SunState.at_place` / `MoonState`. | place, UTC instant → `LunarPosition` |
| `core/building_lights.py` | Qt-free "windows lit at night" (#806): the additive key `windows_lit_at_night` (only `True` stored) and `windows_lit(metadata)`. Edited by the Properties panel (one `ChangePropertyCommand`), read by the 3D snapshot (`params["windows_lit"]`, build-only). | metadata → bool |
| `core/roof_style.py` | Qt-free roof metadata (L4.1, #1316, #1318): the keys `roof_style` / `roof_pitch_deg` / `roof_overhang_cm`, `ROOF_STYLES` (gable, hip, shed, flat), `BUILDING_KINDS` (opaque buildings), `ROOF_STYLE_KINDS` (also `GREENHOUSE`, style and pitch only), `OVERHANG_KINDS`, `LIT_WINDOW_KINDS`, `RIDGE_BEARING_KINDS` (`HOUSE`, `GARAGE_SHED`, `TOOL_SHED`, `GREENHOUSE`) + `is_ridge_bearing_kind`, `effective_roof_style`, the clamps (pitch 5–60°, overhang ≤ 150 cm) and validating readers. Edited by the Properties panel (one `ChangePropertyCommand` each), read by the 3D snapshot, the canvas roof painters and the 2D shadow caster (ADR-076 addendum). | metadata → style / pitch / overhang or None; kind → may own a ridge |
| `core/raised_bed_frame.py` | Qt-free raised-bed frame material metadata (#1322): the additive key `raised_bed_frame_material` (absent/None = default wooden planks), `FRAME_MATERIALS` (CORTEN, STONE, BRICK, FLAGSTONE, SLATE, CONCRETE, CLAY, TERRACOTTA), `is_frame_material`, `frame_material(metadata)`, `frame_material_spec` (thickness cm, surface), `frame_material_color` (baked palette entry, lazily imported) and `is_frame_material_fill_colour` / `DEFAULT_SOIL_HEX` for the loader migration. Read by the 3D snapshot/builder and the Properties panel/agent property table; the loader migrates legacy architectural fill patterns (ADR-065 addendum). | metadata → frame token or None; token → (thickness, surface) / palette colour; legacy RGB → reset to soil |
| `core/scene3d/meadow.py` | The endless meadow (L4, 3D review): `meadow_frame(plan)` is a 20 km square around the plan in its plane, the plan cut out less a 1 mm strip under its edge, in cells of at most 100 m. `Quick3DHost` loads it into the scene's one meadow Model when the plan rectangle changes. PF-L3D-13/14. | plan rectangle → `Mesh` |
| `core/scene3d/context.py` | The snapshot's context pass (L4): `with_context(records)` writes `door_wall` (the wall facing the nearest path / driveway), `lawn_cutouts` and `lawn_blades` (the plan's blade budget, water-filled by area) into the records that need them, in their own frames. Build-only params (`record.BUILD_ONLY_PARAMS`): the ground bake ignores them. §8.29.12. | records → records (in place) |
| `core/scene3d/builders/plants.py` | Plant v0 (L1.7): `build_plant`, the builder of `TREE` / `SHRUB` / `PERENNIAL`. One silhouette per archetype (`ARCHETYPE_BUILDERS`, thirteen), foliage in the recipe's palette, wood in the 2D bark colour; the builders build to the record's height and canopy circle, `_fit` normalises the last millimetre, ends by holding every foliage vertex within `REACH_MAX` (1.09) canopy radii of the axis (wood stays inside by the trunk builders' radii), builds sizes between `MIN_SIZE_CM` and `MAX_LENGTH_CM` only, and returns a `FitReport` of what it repaired (`fit_report`); a shape is built once per (recipe form, seed, 5 % proportion step) and scaled to the exact size (`PROPORTION_STEP`; the cache is capped in bytes, `SHAPE_CACHE_BYTES`, `resize_shape_cache`, `shape_cache_info`), so a plant that grows is not rebuilt; at most 2,000 triangles; no fruit or flowers; unknown plant height uses the separate illustrative `estimated_height_cm` record parameter (#557); `placeholder_parts` remains only when no usable fallback exists (a low neutral dome, no shadow). `register(registry)` takes `plant_art.PLANT_KINDS`. Concept: §8.29.7. | `Record` → `("wood", "foliage")` parts, or `("placeholder",)` |

## 5.11 Qt Quick 3D Engine Package (Phase 17 L1.2, #385, ADR-048)

Black-box view of `ui/view3d/quick3d/`, the engine side of the 3D scene pipeline (§5.10). It is
the only place in the product that imports `PyQt6.QtQuick3D`, `QtQuick` or `QtQml` (an AST scan
over the whole tree pins it: `tests/unit/test_quick3d_boundary.py`), it is never loaded at app
start; the workspace (§5.12, L1.3) embeds its host, and since L1.9 that is the product's 3D
view. Concept: §8.29.2. Engine facts: the `ogp-3d-renderer` skill.

| Building block | Responsibility | Interface (in → out) |
|----------------|----------------|----------------------|
| `core/scene3d/interleave.py` | Qt-free: `engine_buffers(mesh)` — the interleaved vertex buffer (stride 48: position, normal, linear colour, uv), the uint32 index buffer and the bounds, mapped to the engine frame once. | `Mesh` → `EngineBuffers` (bytes) |
| `quick3d/adapter.py` | `Quick3DSink`, the `EngineSink` of Qt Quick 3D — all ten protocol methods: protocol checks, the books, frame mapping; one Model per mesh part, one geometry object per Model lifetime (a regrown part reloads it in place through the scene's `reload_part`, #531); a move or a recolour uploads nothing. `clear()`, which `SceneSync.reset()` calls, hands the teardown to the engine scene — the one owner of the Models — and forgets whatever the scene answers, also when the engine is gone; after a `clear()` that failed it refuses `begin()` until one went through. `attach()` points the emptied sink at a fresh, EMPTY scene: one sink per scene, a scene that holds Models is refused. Drives the narrow `EngineScene` protocol — implemented by the host, and by a list-backed double in the GPU-less tests. No Qt import. | sink calls → `create_part` / `reload_part` / `pose_part` / `tint_part` / `destroy_part` / `clear` / `set_sun` / `set_ground` |
| `quick3d/host.py` | `Quick3DHost`: the `QQuickView` showing `Garden.qml`; implements `EngineScene` and owns every Model (a Model leaves its books only when the engine confirms it is gone). Reads the facts its state hangs on from Qt on every call; each public call answers or raises `HostStateError` — because the state does not allow it, or because the frame Qt rendered does not have the window's size: the frame is the witness, the host keeps no fact about it (the contract: the module docstring of `lifecycle.py`, and only there). `container()` for a QWidget layout; `wait_ready()` — bounded by its timeout, 1 s by default, and False promptly when nothing is on its way — when a frame is needed after `show()` or a change of size or visibility; `grab()` (synchronous render + readback), `pick()` → `PickHit` in the scene frame, `set_shot` / `set_camera` / `set_top_down`, `set_look`, `engine_parts()` (the Models read back from the QML scene); `gpu_memory_headroom()` / `commit_headroom()` and their `memory_headroom()` minimum (#809, #1061); `health()` → `HostHealth`: what Qt reported about a shown view on the GUI thread (QML warnings, a graphics device that could not be created, frames presented). No Qt message recorder — beside a shown window one deadlocks the process. | plain data → Models, frames, picks |
| `quick3d/lifecycle.py` | Engine-free. Its module docstring IS the host's state contract — the one place it is written down. `HostState` (new, starting, live, hidden, spent, closed), `WindowFacts`, `state_of(facts)` — the whole state machine as a pure function — `why_no_frame`, the words of every refusal, and the two bounds of `wait_ready()` (`WAIT_READY_DEFAULT_S`, `STALL_S`). No fact in it is one that only a paint message of the operating system can set. | Qt's facts → a state |
| `quick3d/geometry.py` | `BufferGeometry`: hands `EngineBuffers` to `QQuick3DGeometry`; one upload per object, counted. | bytes → GPU geometry |
| `quick3d/offscreen.py` | `render_records(...)`: records through the real `SceneSync` → `Quick3DSink` → host on a never-shown window; one `QImage`; Qt errors and a backend without 3D raise `RenderError`; failed builders are named. The one place a Qt message recorder is installed (the frame is rendered on the calling thread); refuses to run beside a shown Qt Quick window. For processes that own themselves (self-test, tools, tests) — it blocks and builds a graphics device per call. | records, shot, sun, size → `OffscreenFrame` |
| `quick3d/selftest.py` | The 3D part of `--selftest`: a scene with every material kind, a pure pixel judge, the run with a log — under its own watchdog when run alone, under the one SUPERVISED watchdog of the whole `--selftest` when `main` runs it. | → `SelftestResult` (OK / FAIL lines) |
| `quick3d/look.py`, `shots.py`, `materials.py` | Plain data and rules: the mapping of a `LookSpec` (L1.4, §5.14; `NEUTRAL_DAY` until a look arrives — it was the one `Look` of L1.2); `PerspectiveShot` / `TopDownShot` and `top_down_pixel`; material kind → QML part component, the tint rule and (#803) `surface_look`, the properties a part's Model gets for its surface. No Qt import. | — |
| `quick3d/qt_messages.py`, `runlog.py` | Qt's messages recorded and classified, by level first (a shader or QML error fails a render) — only around rendering on the calling thread — and the graphics adapter read from Qt's log; a line-flushed log, a watchdog that writes its reason before it ends the process, and the supervising process that ends what the watchdog cannot (`main` dispatches the internal flag `--selftest-supervisor` to it; it acts for one block of its own parent process and for nothing else). | Qt messages → counts, errors |
| `quick3d/qml/` | `Garden.qml`: lights, cameras, the ground, one part `Component` per material kind, `createPart` / `destroyPart` / `pickAt` / `listParts`; `foliage.vert`, `foliage.frag`, `grass.vert`, `water.frag`. No user-visible strings (scanned: `tests/unit/test_quick3d_qml.py`). | root properties and functions ← Python |

## 5.12 3D Workspace (Phase 17 L1.3, #385, ADR-060)

Black-box view of what puts the 3D scene pipeline (§5.10) and the engine package (§5.11) into the
main window: the Plan / 3D / Split workspace. Since L1.9 it is the plan area of every main window
(no switch; View → "3D View" shows its 3D pane); `workspace.py` is imported at start
and imports no engine, and the engine is loaded on the first switch to 3D or Split. Concept:
§8.29.3, §8.29.9. Tests: §8.10.9, §8.10.13.

| Building block | Responsibility | Interface (in → out) |
|----------------|----------------|----------------------|
| `ui/view3d/workspace.py` | `Workspace`: holds the canvas view and, from the first switch to 3D or Split on, a 3D pane beside it (a splitter whose sides do not collapse). Builds the engine through `engine_factory` on first use — the test seam; this module imports no Qt Quick binding — keeps ONE host for the window's life, pauses the pipeline while the pane is hidden or the window minimised, starts a pass that is owed only after its "building" notice was painted, owns the session's one camera, polls `host.health()` (first frame, graphics failure, QML warnings), shows every notice in a strip above the native view or in its place, counts retired Models and releases the engine's caches. | canvas view, scene, sim clock, location, undo stack → three mode actions, a View-menu submenu, `mode_changed`, `view3d_state_changed` |
| `ui/view3d/sync_controller.py` | `Scene3DController`: engine-free. The scene's plan revision (`plan_changed`) and the clock's two channels become at most one pipeline pass per event-loop turn (a posted event); a repaint (`scene.changed`) that no revision move explains only (re)starts ONE quiet timer (`NET_QUIET_MS`, 400 ms) after which one reconciliation pass runs — it counts what an edit path forgot to announce (`unannounced_changes`). A time-of-day change is light only; hidden means flags only; a sink failure is reset, re-applied once and logged once per distinct failure; what the record layer refused and what a builder could not build is kept. Drops what 3D remembers per plan on a document change and on shutdown — the ground baker's tiles too. With `ground_baker=` (L1.5) the sync bakes the ground in every pass, and while tiles are pending the controller runs GROUND passes (`continue_ground`, no snapshot; `ground_count`, `TickReport.ground_pass`); `ground_problems` (`GroundProblems`) says what the bake could not do; tile Models are not counted in `TickReport.retired` (§8.29.5). `set_ground_stage` stays the seam for another ground. | plan revision, clock, repaints → `SceneSync.apply(records, sun, ground)`; `applied(TickReport)`, `problems_changed`, `document_shown`, `failed`, `scene_reset` |
| `ui/canvas/canvas_scene.py` (the plan revision) | `CanvasScene.plan_revision` / `plan_changed(int)`: one integer that moves exactly when plan CONTENT changed — items added or removed, the undo stack (`set_command_manager`), layers, the canvas size, `clear()` — and THE nudge `note_plan_changed()` for a writer that goes round those. `items/garden_item.handle_item_change` is the item half: every item's `itemChange` calls it first (the paint cache follows the selection; position, transform, visibility, z and parent move the revision). | edits → `plan_changed(revision)` |
| `core/scene3d/camera.py` | Qt-free, standard library only. `CameraPose`, `Bounds`, `frame_pose` and `OrbitCamera`: a goal that input moves and a pose that follows it as a critically damped spring integrated exactly; clamps for pitch, distance and the target. The pose changes through this class and nothing else. | orbit / zoom / pan / frame / `step(dt)` → pose (eye and target in the scene frame) |
| `ui/view3d/orbit_input.py` | `OrbitInput`: an event filter on the engine's native window; the shipped view's gestures (drag, wheel, arrows, PageUp / PageDown, Home). Passes Escape and every other key on. | Qt input events → `OrbitCamera` calls; `moved`, `reset_requested` |
| `ui/view3d/init_guard.py` | Standard library only. `Init3DGuard`: a per-process start marker and a compatibility flag in the app's log directory; `begin()` decides hardware or software from what is on disk; exactly one outcome ends a start. Never raises into the app. | files → `RenderMode`, `ModeReason` |
| `ui/view3d/problems_dialog.py` | `View3DProblemsDialog` (non-modal) and `problems_of`: the items 3D does not show, with a translated text per reason code; activating a row names the item. Rows are plain text; tooltips go through `core/plain_text.py`. | skipped items and build failures → rows; `item_chosen(id)` |
| `ui/sim_clock_subscription.py` | `connect_qobject` / `disconnect_qobject`: how a QObject listens to the Qt-free sim clock — a guard that asks `sip.isdeleted` at every delivery, held weakly with its receiver. The only way the product connects to a clock channel (scanned). | channel, bound slot → a subscription that dies with the receiver |
| `core/plain_text.py` | Qt-free, standard library only. Plan text as text: normalise (every line boundary to one; other controls and bidi overrides to U+FFFD), then cap, then escape. | untrusted text → text for a tooltip, a label, a log line |
| `ui/view3d/quick3d/host.py` (three additions) | `Quick3DHost(prefer_software=True)` asks Qt for the software adapter for this window; `install_event_filter(watcher)`; `release_cached_resources()` (Qt's `releaseResources()`), counted in `cache_releases`. | — |
| `app/application.py` (the wiring) | Builds the workspace around the canvas view (always, since L1.9; View → "3D View" switches it from Plan to Split, `_on_show_3d_view`); nothing for a replaced document — the workspace listens to `CanvasScene.document_replaced` itself (`connect_plan`), the signal master's #428 fix rides on; `workspace.shutdown()` in `closeEvent`; hides the workspace's controls in the fullscreen preview. | — |
| `tests/integration/workspace_gate_hook.py`, `installer/workspace_gate.spec` | Test tooling, never shipped: drives the real app (source or frozen) through the workspace on a throw-away settings store and refuses any other (§8.10.9). | scenario file → report |

## 5.13 Ground bake — flat surfaces as ground tiles (Phase 17 L1.5, #385, ADR-059 addendum)

Black-box view of how the plan's flat surfaces reach the 3D ground. A lawn, a terrace, a path or
an in-ground bed is no solid: it is painted — from the snapshot's records, never from the live
scene — into ground tiles, as the 2D canvas paints it, and the engine shows one textured quad per
tile. Concept, rules and bounds: §8.29.5. Wired in (Part B): the workspace builds its
`Scene3DController` with ONE `GroundBaker`, which the controller hands to its `SceneSync`; the
controller runs the ground passes a time budget leaves and puts what the bake could not do into
the problems list (`GroundProblems`, `problems_dialog.problems_of`); the frozen `--selftest`
bakes a lawn.

| Building block | Responsibility | Interface (in → out) |
|----------------|----------------|----------------------|
| `core/scene3d/ground.py` | Qt-free. `GroundGrid` — the pixel grid over a plan rectangle: 512 px tiles at the finest of 1, ½, ¼ … px/cm within 4096 × 4096 px and 256 tiles; `tile_block` answers the tiles a box reaches into as four integers. `GroundTile` — a tile's rectangle in scene cm and its RGBA8 bytes, row 0 on the north edge. `changed_tiles`; `GroundBaking` (what `SceneSync` needs of a baker); `MEADOW_RGB`; the grid's bounds and `check_grid_settings`. | plan size → grid; tiles as plain data |
| `core/scene3d/record.py` (`Paint`, `Material.paint`, `Record.outline`, `PARAM_PAINT_ORIGIN`) | What the 2D paint of an item needs beyond its geometry: pen width, style, cap, join, the item's opacity and a circle's paint turn (`Paint`, part of the material signature — a restyle is a material change, and so is turning a circle: `rotation_deg`, from `LocalFrame.paint_turn_deg`); the anchor of the record's local frame in the item's own coordinates (`params["paint_origin"]`, geometry); a polygon AS DRAWN (`outline`) where `footprints` is not that polygon — resolved for building, or refused by the solid path. | plain data |
| `ui/view3d/snapshot.py` | Gives every item but a plant its `Paint` (from the LIVE pen; the fill from the item's attributes), and keeps a flat polygon or polyline whose outline the solid path refuses for WORK: no regions, the drawn outline or centre line only — converted into the record's frame ONCE a tick. The size bound (`MAX_ITEM_VERTICES`) stays in front; a refusal stays remembered while the item lives. | as §5.10 |
| `core/scene3d/sink.py`, `sync.py` | `GroundSpec(width_cm, depth_cm, tiles=())`. `SceneSync(…, ground_baker=)` bakes before the sink is touched, with the diff the geometry path uses, in the same transaction; `solid_ids`; `ground_pending` / `continue_ground()` while the baker's time budget left tiles to paint (`expected_state()` is the finished ground); a baker that raises is contained (`ground_failure`: the ground stays as it was, or bare), never poisons the sync, and is not asked again until a record, the solids or the plan change; `reset()` clears it, pending work included. | records + diff → `GroundSpec` with tiles |
| `ui/view3d/ground_bake.py` | `GroundBaker`, the product's `GroundBaking`: paints the records that have a `Paint` and no solid, bottom to top, into the dirty tiles; an untouched tile is handed out as the same object. A call paints for `BAKE_BUDGET_S` (10 ms, injectable clock; at least one tile, nearest to the last edit first) and leaves the rest `pending`. `paint_record`, `paint_bounds`, `tile_budget`. One implementation with the canvas for brushes, sprites and path styles. The bounds of one tile (`TILE_RECORDS`, `TILE_VERTICES`, `TILE_ELEMENTS`, `TILE_WALK_STEPS`, `TILE_DASHES`, `SPRITE_MAX_PIXELS`) and the rule for what a full tile keeps (`_admit`: the walk ends at an opaque cover; beyond a bound a tile loses its SMALLEST members, ranked by paint-box overlap); a call that brings an edit also paints one tile of the backlog; a tile whose paint raises keeps its picture (`tile_failures`); `restart()` forgets the books and keeps the pictures (what the sync calls after a bake that raised); `capped`, `failures` and the counters. QtGui only: no engine import, no access to a scene or an item (AST-pinned). | records, diff, solid ids, plan size → `tuple[GroundTile, ...]` |
| `ui/canvas/items/path_style_paint.py` | The path and fence style painters, moved out of `PolylineItem.paint` so that the canvas item and the bake draw with the same code: `PathStylePaint(points, pen, path, clip=, budget=, fill_transform=)`, `WalkBudget`, `segment_inside`, `STYLES_PAINTED` (a plain line builds nothing — the table of painters is built once). Without a clip it is the canvas's walk; with one (a ground tile) elements are generated inside the clip only, their phase kept, and charged to the budget. | points + pen + style → paint calls |
| `core/item_look.py` (2D; master's module since #501, extended by L1.5) | The one place an item's look is written, both halves — the style attributes and the live brush and pen: `copy_visual_style(source, dest)` (master's, #470: every tool that makes an item from an item — offset, mirror, and on this branch chamfer / fillet and `PolylineItem.clone_with_points`), `restore_stored_look(item, obj)` (master's, #438/#469: the loader writes the saved attributes; here it leaves an attribute alone where the file holds no colour or number at all instead of raising), and from L1.5: `adopt_pen(item, pen)` (a pen together with the attributes that state it — `PolylineItem._setup_styling`, `apply_style_preset`, the properties panel's `_apply_item_state`, the trim tool, the loader's polyline branch), `fill_brush(item, colour)` (the loader's fill in the item's own pattern), `style_gaps(item)` (where the attributes do not describe brush and pen — the predicate the teardown fixture of `tests/integration/conftest.py` holds every item of every integration test to), `paints_sprite(item)` (a sprite is not judged: neither its brush nor its pen is its picture), `saved_stroke_width` / `saved_stroke_colour` and `MIN_STROKE_WIDTH` (a preset line's saved stroke, read with care), `stroke_style_of(pen)`, and (from #665) the `fill_transform` attribute in the same copy/restore list — `fill_brush(item, colour)` applies the object's own `FillTransform`, and `restore_stored_look` reads its additive `.ogp` block (ADR-071). The 3D ground bake needs it because the record's fill is read from the attributes and the canvas paints the brush (§8.29.5, PF-CAN-21). | item ↔ item, file → item, pen → item |
| `quick3d/adapter.py` (`TilePlacement`, `GroundPlacement.tiles`) | A tile in the engine frame, mapped in one place; its pixels handed on as the same `bytes` object. | `GroundSpec` → `GroundPlacement` |
| `quick3d/ground_tiles.py` (ENGINE module) | `GroundTiles`: one Model and one `TileTexture` (`QQuick3DTextureData`) per tile; uploads only a tile whose picture changed, as a NEW Model with a new texture (one texture per `Texture` element, for life — a re-pointed one is drawn white); holds per tile the shown texture plus — until the next presented frame or update — the one it replaced. `TileTexture.uploads`, `textures_alive()`. `GroundTileError` becomes the host's `EngineError`. | `TilePlacement`s → Models + textures |
| `quick3d/patterns.py` (ENGINE module, #628 follow-up) | `PatternTexture`: one fill picture (RGBA8, opaque) for a `MeshPart(fill_texture=True)` — the item's own fill as the canvas paints it, from `core.fill_patterns.tinted_pattern_pixels`. The host keeps ONE `Texture` per (pattern, fill colour), made with its data at birth and never re-pointed (a re-pointed `Texture` goes white), and the sink refcounts the pictures (`release_fill` with the last Model). `PatternTexture.uploads`, `textures_alive()`. | pattern + colour → `Texture` |
| `quick3d/cloud_volume.py` (ENGINE module, L7, #391) | The atmosphere sky's two textures as `QQuick3DTextureData`: `CloudNoiseTexture` (the 64³ volume, uploaded once) and `SkyViewTexture` (the sky-view table, refilled in place per sun). Texture DATA, not in-frame render passes: a `SkyMaterial` compiles only once every texture it samples exists (PF-E3D-14). One `Texture` each for the host's life, never re-pointed. | volume / table → `Texture` |
| `quick3d/qml/Garden.qml` (`groundTile`, `groundTiled`) | The tile component: a quad in the plan's plane, `flipV`, clamped on both axes, takes shadows, not pickable; the bare plan rectangle is not drawn while tiles lie on it. | ← `createGroundTile` / `placeGroundTile` / `destroyGroundTile` / `listGroundTiles` |
| `quick3d/offscreen.py` | `render_records(…, ground_baker=)` — runs the baker's passes until nothing is pending: a still picture shows the finished ground; `OffscreenFrame.ground_tiles` / `.ground_failure`. | as §5.11 |

## 5.14 Looks, sky and the animation policy (Phase 17 L1.4, #385, ADR-059 addendum)

Black-box view of what decides how the 3D view LOOKS — the light's colour and strength, the
sky, the fog, the quality presets, the wind — around the pipeline (§5.10), the engine package
(§5.11) and the workspace (§5.12). Everything here is art direction: the sun's direction, the
heights and the shadows' places stay with `core/solar` and the records. Concept: §8.29.4. Tests:
§8.10.11. Lessons: PF-L3D-05.

| Building block | Responsibility | Interface (in → out) |
|----------------|----------------|----------------------|
| `core/scene3d/look.py` | Qt-free (stdlib + numpy). The rig as data — three day anchors (noon at 30° and above, golden at 6°, low sun at 0.5°) joined by continuous ramps; at 0.5° (the 2D shadow overlay's own threshold) the sun's key light goes and civil twilight fades into the night rig down to −6° (`twilight_rig`); the presets `low` / `medium` / `high` / `ultra` as `PresetSpec` (cost only); `look_for(sun, preset)` → `LookSpec` (plain, frozen, comparable); `sky_is_stale` (1° of great circle); `AutoPreset` — the automatic preset as a state machine over presented-frame counts (dead band, hold time, a growing bar on a level that proved too slow; no data never moves it). | `SunState`, preset → `LookSpec`; frame counts → a preset step |
| `core/scene3d/weather.py` (L5, ADR-070) | Qt-free. The weather as a look: `WEATHER_SPECS` (clear, partly cloudy (L7), overcast, rain, snow), `apply_weather` / `living_look` (the sky's colours and energy, the key light's strength, the shadows' darkness, the grade, the fog, wetness, snow, wind, the `AtmosphereSpec`; never a direction), `dew_amount`, `mood_of`, `weather_from_wmo`, `todays_weather`. | `SunState`, preset, weather → `LookSpec` |
| `core/scene3d/wind.py` (#800, ADR-059 addendum) | Qt-free. The wind's sway of a plant as data: the amplitude rule (`SWAY_SHARE`: 0.5 % of the height under a clear day's wind), `sway_frame` (an item with leaves: its height, reach and phase from its id), `wind_sway_scene` (the look's downwind vector), `sway_offsets` — the numpy statement of the shaders' `plantSway`, pinned to their text; `WIND_FROM_DEG` (the particles' drift too). | an item's `MeshPart`s, the look's wind strength, the clock → `SwayFrame`, offsets |
| `core/scene3d/particles.py` (L5) | Qt-free. The precipitation's and the ambient life's buffers in the package's vertex layout (seeds, not meshes), `ambient_emitters` (which plants drop leaves, flower, host fireflies — from the records and their phenology), `precipitation_volume`, the 5,000-particle budget. | records, phenology, date → `EngineBuffers` |
| `core/scene3d/atmosphere_lut.py` (L7, #391) | Qt-free. The atmosphere sky's look-up tables on the CPU — a numpy port of Qt's skymaterial example's `transmittance.frag` / `skytexture.frag` (Hillaire 2020; MIT; licences: `ui/view3d/quick3d/qml/PROVENANCE.md`): `transmittance_lut` (once), `sky_view_lut` / `sky_view_rgba16f` (per sun, ~0.1 s, float32, cached for the last suns), `sky_view_uv` / `sky_view_radiance` (how the shader reads it); `painted_radiance` (Qt's `ProceduralSkyTextureData` formula per direction) and `atmosphere_gain` (the scale that gives the atmosphere the painted sky's light on a horizontal surface); `EARTH_ATMOSPHERE` (turbidity 0.5). | sun direction, painted sky → table, gain |
| `core/scene3d/cloud_noise.py` (L7, #391) | Qt-free. The 64³ RGBA cloud noise volume — a numpy port of the example's `CloudNoiseTextureData` (Schneider's Perlin-Worley; BSD-3-Clause), deterministic, cached per process; ~1 s, so the look controller makes it on a worker. | → RGBA16F bytes |
| `core/string_lights.py` (L5.4) | Qt-free, no numpy. A string of lights is a line: `layout(points)` → its posts (one per point, near-duplicates merged, a closed line's last point dropped, at most `MAX_POSTS` 512, evenly thinned), spans and bulbs (one every 40 cm along the wire, at most 120, each kept `POST_CLEAR_CM` 6 cm from its span's posts). The ONE layout the canvas's picture, the 3D builder and the night's lights read. | line points → `Layout` |
| `ui/canvas/items/string_lights_paint.py` (L5.4) | `paint_string_lights`: a string's 2D picture along its line — wire, glowing bulbs, a post per point — sized by its stroke width; `PolylineItem` and the gallery's picture both draw with it. | painter, `Layout` (the item keeps it; `string_layout`), width, colour → pixels |
| `core/pergola.py` (#769) | Qt-free. `layout(width, depth, height)` → `PergolaLayout`: four posts, four perimeter beams, nine rafters and five purlins with the heights each layer spans (the purlins' top is the item's height), every size bounded. The ONE layout the 2D painter, the gallery thumbnail and `builders/structures.py` read. | footprint + height → member rectangles and layer heights |
| `ui/canvas/items/pergola_paint.py` (#769) | `paint_pergola(painter, rect, height_cm)` draws the layout's members in stacking order; `render_pergola_thumbnail()` is the gallery/Properties picture. `RectangleItem` and the gallery both draw with it. | painter, rectangle, height → pixels |
| `core/greenhouse.py` (#768) | Qt-free. `BAY_CM`, `bay_count(length_cm)`: the glazing bay count shared by the 2D bars and the 3D frame, bounded by `MIN_BAYS`/`MAX_BAYS`. | ridge length → bay count |
| `ui/canvas/items/greenhouse_paint.py` (#768) | `paint_greenhouse(painter, polygon, pen, ridge=)`: the anodised-aluminium glazing bars at every bay line, two rails parallel to the ridge, and the ridge cap, drawn over the glass fill; the ridge is the linked `ROOF_RIDGE` in the item's local frame or the canonical long-axis line. | painter, outline, pen, ridge ends → pixels |
| `core/sprite_orientation.py` (#776) | Qt-free. `NATURAL_SIZE_CM` (each illustrated object's natural footprint, the renderer's defaults) and `sprite_turn_deg(kind, width, height)` (0/90): only opposite aspects turn, near-square art or targets never do. Read by `core/furniture_renderer.py` (render swapped + rotate) and `builders/kit.py` (`object_box`/`placed`). | kind + target footprint → quarter turn |
| `core/scene3d/lights.py`, `builders/lights.py` (L5.4) | Qt-free. The garden light's and the string's builders; where their bulbs are (one function each); `lamp_sources` (posed bulbs and the point each lamp lights from), `nearest_lamps`. | records → lamps |
| `core/playback.py` (L5.1) | Qt-free. One step of the day or the year playback of the sim clock (`next_step`). | (mode, speed, moment) → next moment |
| `core/camera_path.py` (L6.2, ADR-072) | Qt-free. A tour as data: `CameraPath` (centripetal Catmull-Rom at constant speed), `DroneOrbit`, `HeldCamera`, `TourSpec`, and `tour_frames`, the exact frames from their index. | spec → frames (camera, date, time, wind) |
| `core/camera_tours.py` (#737, ADR-072 addendum) | Qt-free. `SavedTour`: an immutable named tour that can always be rendered (`spec()`), with `to_dict` / `from_dict`; `load_tours`, the one reader of the plan's `camera_tours` key and its trust boundary (skips what is no tour, clamps settings, caps counts); `dump_tours`, `checked_tours`, `find_tour`, `clean_tour_name`; the sizes, turns and limits the dialog offers. Held by `ProjectManager.camera_tours`; written only by `set_camera_tours`, which the three tour commands of `core/commands.py` call. | plan file entries ↔ `SavedTour` ↔ `TourSpec` |
| `core/video_yuv.py` (L6.2) | Qt-free. `rgb_to_yuv420`: limited-range BT.709 4:2:0 in fixed point; `yuv_to_rgb`, the inverse a player applies. Why: PF-E3D-20. | RGB image → Y, Cb, Cr planes |
| `core/mp4_stream.py` (#807, ADR-072 addendum "review-grade video") | Qt-free, standard library. `read_stream`: an MP4's video track (codec, profile, level, the colour its SPS and `colr` box state, samples, timing); `tag_colour`: a copy of a finished file with BT.709 limited range in its `colr` box and every SPS and the H.264 level its samples need (`needed_level`, Annex C's bucket), every other bit unchanged; `Mp4Error` for a layout it does not rewrite (anything but FFmpeg's one-track `ftyp`/`free`/`mdat`/`moov`). Called by `Mp4Writer` on a worker thread before a video gets its name. Why: PF-E3D-31. | finished MP4 → tagged MP4, `StreamInfo` |
| `core/scene3d/photo.py` (L6.1) | Qt-free. `PhotoSettings`, `NO_PHOTO`, `GRADES` and `lut_strip`, the procedural colour tables; the blur's sigma share and the sharp band's floors (#743). | settings → the scene's numbers; grade → table |
| `ui/view3d/quick3d/qml/PhotoBlur.qml` (#743, ADR-072 addendum) | Photo mode's depth of field: an `Effect` in the environment's chain only while the blur is drawn; far and near layers premultiplied by how far out of focus they are, blurred at a sigma that is a share of the picture's height and at a third of it (`photoblur_layer.frag`, `photoblur_rows.frag`, `photoblur_compose.frag`). Replaces Qt's `depthOfField*`. | focus depth, band, sigma share → the blurred linear picture, before tone mapping |
| `ui/view3d/workspace_capture.py` (L6) | `WorkspaceCaptureCoordinator`: the strip's Capture menu, photo mode's line and the focus click, Save Photo, `start_tour`, and `capture_blocker` / `agent_picture`. The only caller of `Quick3DHost.capture`. Its memory pre-flight checks the GPU and system-commit shares separately (`capture_gpu_need_bytes` / `capture_commit_need_bytes`; #1061), keeping a pooled `capture_need_bytes` limit for stand-in hosts. | host, controller, look, clock, camera → pictures |
| `ui/view3d/tour_recorder.py` (L6.2) | `TourRecorder`: one frame per pass of the event loop; clock, settle, capture, offer; pauses on `HostStateError`. Engine-free: its seams are callables. | spec, writer, callables → `TourResult` |
| `ui/view3d/tour_dialog.py` (L6.2, #737) | `TourDialog`: the plan's saved tours (choose, Save Tour, Save Tour As, Rename, Delete); camera, time, size; keys; Preview, Save Video, Save PNG Sequence. Its controls are a draft; a saved orbit or held view is pinned until "Use Current View". | coordinator → a recording; draft ↔ `SavedTour` |
| `ui/view3d/video_writer.py` (L6.2) | `Mp4Writer` (constant quality, `VIDEO_QUALITIES`; the finished part tagged by `core/mp4_stream.py` on a worker thread, #807), `PngSequenceWriter`, `NullWriter`, `best_codec`. The only importer of Qt Multimedia, on first use. | frames → a file |
| `ui/view3d/workspace_recording.py` (#835 review) | `RecordingNotice`: the 3D pane's line for a camera tour that writes a file, whoever started it: progress, whether it waits for a hidden view, and Cancel (runs `cancel_3d_recording`); `flash` when a refused pane control points at it. | capture coordinator state → label, progress bar, Cancel |
| `ui/view3d/workspace_living.py` (L5) | `WorkspaceLivingCoordinator`: the 3D strip's Weather button and menu, the life switch, the forecast (`set_forecast`), the plants' life from the Plant Forge's `season_sink`, the nearest lamps on every camera move; tells the look controller and the host. | menu, clock, records, phenology → `LookController` / host calls |
| `ui/view3d/look_controller.py` | `LookController`: engine-free, one per host, built with ONE render-mode parameter (`software`: no sky, no wind, `auto` = low). Takes the sun the pipeline last sent (`Scene3DController.sync.sun`, after every pass), the settings and the host's frame count, and tells the host the look (`set_look`, only when it changed — also when the sky failed), the sky (`set_sky`, once per noticeable sun move and only once the sun rests 0.3 s — and at most once a second while it keeps moving, `SKY_MAX_STALENESS_MS` — at once on a change of phase; a sky the engine refuses: one error, the plain sky for the session) and the wind (`set_wind_running` / `rest_wind`: only while the pane is shown, motion is not reduced and the adapter is not software). Stores where `auto` settled and its bars. Never takes a frame from the live host. | sun, showing, settings → host calls; `preset_changed`, `sky_rebuilt` |
| `ui/view3d/quick3d/look.py` | The thin mapping: `scene_properties(look)` (the scene file's look properties, by their QML names), `sky_properties(sky)` (one `ProceduralSkyTextureData`'s inputs; `sky_longitude` = azimuth + 90°), `engine_srgb` (the inverse of the engine's own colour linearisation, for the three colours derived in linear light). Decides nothing; no Qt import. | `LookSpec` → `{property: value}` |
| `ui/view3d/quick3d/host.py` (additions) | `set_look(LookSpec)`, `set_sky(SkySpec \| None)` (a fresh Texture with its own data object per call; `sky_builds`, `last_sky_build_ms`), `set_wind_running`, `rest_wind`, and `_apply_light` — the one place that aims the key light: the pipeline's sun, at night the look's stated moon. | — |
| `ui/view3d/quick3d/qml/Garden.qml` (the look part) | Every look property is a root property written from Python; `buildSky` / `dropSky`; fog and post effects per preset (none in the top-down truth view); a flat fill only where no sky texture lights the view; a `FrameAnimation` as the wind's clock (`windTime`). | properties ← Python |
| `app/settings.py`, `ui/dialogs/preferences_dialog.py` | `view3d/quality` (default `auto`), `view3d/reduced_motion` (default off; the operating system's reduce-motion stops the wind too since L7), `view3d/sky_model` (default `painted`; `atmosphere` since L7), `view3d/auto_quality_level` (where `auto` settled), `view3d/auto_quality_bars` (the levels it had to leave, until when); a "3D View" group in Preferences. | settings ↔ dialog |
| `scripts/render_beauty_board.py`, `scripts/board_probes.py` | Dev tools, not shipped. The production Beauty Board: a plan through `snapshot_records` → `SceneSync(production_registry())` → `Quick3DSink` → a never-shown host per frame, lit by `look_for`; PNGs and `metrics.json` (per shot: sun, `sun_date` = `build_date`, `isolated_dark_px`, `clipped_pct`, `mean_luma`; per run: shadow IoU in perspective with the preset's cascades, north-up, the sky's sun azimuth, fog against sky, night against noon, frame rate). The probes are numpy only, each with a positive control in `tests/unit/test_board_probes.py`. | plan, shots, presets → PNGs + `metrics.json` |

## 5.15 Selection, Info Card and Walk Mode (Phase 17 L1.8, #385, ADR-060 addendum)

Black-box view of what connects the canvas selection with the 3D view and lets the user walk
through the garden. Everything here lives in the workspace (§5.12). Concept: §8.29.8. Tests: §8.10.12. Traps: PF-E3D-08.

| Building block | Responsibility | Interface (in → out) |
|----------------|----------------|----------------------|
| `core/scene3d/selection.py` | Qt-free. `Selection`: the sorted ids that have a record and ONE merged ring mesh in the scene frame — every outer ring and every hole of the selected records, at the item's standing base plus 1 cm; each outline point three times at one position, told apart by uv and a mitre normal (the vertex shader makes the band). `selection_of`. The ring's width (3 px) and the selection colour mirrored from the select tool. | records, ids → `Selection` |
| `core/scene3d/sink.py`, `sync.py` (additions) | `EngineSink.set_selection(Selection)` — the eleventh method; `RecordingSink` logs and enforces it. `SceneSync.select(ids)` remembers and calls nothing; the ring goes out in the next `apply`'s transaction or alone (`send_selection`), rebuilt only when the wish changed or the diff touches a selected item's outline or pose; `reset()` forgets what was sent and keeps the wish. | ids → at most one `set_selection` call per pass |
| `core/scene3d/walk.py` | Qt-free, standard library and numpy. The walker (a cylinder of radius 22.5 cm), its world (`build_world`: the solid records' footprints plus the plan-view edges of their shown meshes between step height and headroom, in a uniform grid) and its motion (`advance`: fixed ticks of 1/120 s, push-out along the normal — sliding; a carried remainder shown one resolved partial step ahead). `start_state`, `nearest_free`, `is_free`, `eye_scene`, `look_target_scene`, `near_plane_reach_cm`. | records, plan size, a builder lookup → `WalkWorld`; state, command, seconds → state |
| `core/scene3d/pick_oracle.py` | Qt-free. A ray caster of our own over the records' posed meshes (Möller–Trumbore) and a camera model of our own (`perspective_ray`, `top_down_ray`, `project`); `cast` (the first item), `cast_all` (every item, nearest first). What the render tier judges the engine's picks with; the product does not call it. | records, a builder lookup, a view position → the item a ray meets |
| `ui/canvas/select_by_id.py` | The app's ONE select-by-id path. `item_with_id` (which item carries an id), `click_target` (what selecting it selects: the outermost group it is in), `is_selectable` (shown, enabled, Qt's flag — which a locked layer takes away), `replace_selection` (no `selectionChanged` when the selection already is that) and `select_by_ids` on top of them. Called by the Diagnostics, Canopy and Guilds panels (`ObjectNavigator`), the plant search, the 3D problems list (`Workspace.select_item`) and — through `selection_bridge` — a click in 3D, so none of them can disagree about which object an id means or whether it can be selected. Uses `setSelected` / `clearSelection`: the canvas's own path, no command. | scene, ids → the canvas selection; the items the ids name |
| `ui/view3d/selection_bridge.py` | The ray's rule on top of `select_by_id`: a locked layer's item is transparent to a click, Ctrl / Shift toggle, a click on nothing clears. `apply_click`, `hit_ids`, `selectable_target`, `selected_record_ids` (a group → its members), `sole_selected`. | scene, the ids along a ray, toggle? → the canvas selection |
| `ui/view3d/info_card.py` | `View3DInfoCard`: the name, the kind, a plant's species, the height and the canopy diameter or footprint from the item's APPLIED record, the bed it stands on, and why an item has no model; one action, "Show in Plan". `View3DCardSlot`: the card's place below the view — one constant height, card or no card, a hint line otherwise. Every label is plain text and none asks for the width of its text. | `CardSubject` → labels; `show_in_plan(id)` |
| `ui/view3d/walk_mode.py` | `WalkMode`: an event filter installed after the orbit filter (it sees every event first, and passes everything on while not walking). Holds ONE `WalkState`; W A S D / arrows and Shift, a drag to look, Escape (`left`); a timer that runs only while a walking key is held; `pause()` when the pane is hidden. Never touches the orbit camera. | Qt input events, time → `WalkState`; `changed`, `left`; `camera()` |
| `ui/view3d/orbit_input.py` (addition) | The click: press and release of the left button within 4 px and 0.4 s → ONE `host.pick` → `picked(hit, toggle)`. `HostStateError` is no click. | → `picked` |
| `ui/view3d/sync_controller.py` (addition) | `set_selection(ids)`: a flag while 3D is hidden; with a pass, the ring in the pass's transaction, else in one of its own that touches no model. | canvas selection → `SceneSync.select` / `send_selection` |
| `ui/view3d/workspace.py` (seams) | Wires the three: `selectionChanged` → ring and card; `picked` → `apply_click`; the "Walk" toggle in the strip, the eye-height presets its menu (`eye_height_actions`, `set_eye_height`); `_apply_camera` asks walk mode while walking; `select_item(id)` (through `select_by_ids`); `show_in_plan(id)`; walk mode takes the keyboard (`Quick3DHost.focus`) and gives it back. 3D mode keeps the selection (the workspace's clearing stopgap is removed). On `CanvasScene.document_replaced` it leaves walk mode and empties the ring's wish without reading the scene (the old items are still selected when that signal comes). | — |
| `ui/view3d/quick3d/` (additions) | `Garden.qml`: one static ring Model with `ring.vert` / `ring.frag`, `pickAt` over `pickAll`. `host.py`: `set_selection_ring(buffers)`, `PickHit.behind`. `geometry.py`: `ReloadableGeometry` (re-loaded in place). `adapter.py`: `Quick3DSink.set_selection`. `selftest.py`: one swatch selected, the ring's band judged. | `Selection` → one geometry, re-loaded |
| `core/scene3d/drape.py` (L2, ADR-063) | Qt-free. `shadow_drape(polygons, w, d)` — the shadow overlay's polygons cut at the plan and triangulated (5 cm raster fallback); `sun_hours_drape(minutes, grid, daylight, lut)` — the heatmap's map as a vertex-coloured mesh (row 0 = south); `DRAPE_LIFT_CM`, `SHADOW_RGBA` (mirrors the canvas). | 2D analysis → one scene-frame mesh |
| `core/scene3d/sun_path.py` (L2) | Qt-free. `day_arc` (one local day from `core.solar`, cut at the horizon, solar noon inserted), `dome_point` (the one mapping to the dome), `sun_path_mesh`, `hour_marks`, `compass_mesh` (letters from outlines), `probe_pin_mesh`, `key_days`. | place, day, zone → arcs → mesh |
| `core/scene3d/xray.py` (L2) | Qt-free. `xray_scene(records, parts_of)` (posed triangles + per-item boxes), `occluders(scene, eye, selected)` (box-culled segment casts, `pick_oracle.cast_segment`), `ROOF_KIND`, `XRAY_OPACITY`. | records, eye, selection → the ids to fade |
| `core/shade_aggregation.py` (L2 additions) | `SunHoursMap` (a shown map: `minutes_at`, `minutes_through`, `sample_minutes_of_day`); `SunExposureResult.samples` / `sample_shade` (per-sample masks, packed, up to `MAX_SAMPLE_SHADE_BYTES`). | — |
| `ui/view3d/analysis_controller.py` (L2) | Engine-free. `AnalysisController`: drape mode (`DrapeMode`), sun path, probe (`ProbeResult`), day sweep, Cutaway's X-ray; drives `Quick3DHost.set_overlay` / `set_roofs_hidden` / `set_faded_items`; paused while hidden. `add_years`. | 2D analysis, clock → overlays |
| `ui/view3d/growth_jump.py`, `wipe.py`, `compass_glyphs.py`, `analysis_modes.py` (L2) | `GrowthJump` (+N years on the clock, Back, the two pictures — the only frames besides the click's pick); `BeforeAfterWipe` (in the view's place in the pane); the translated compass letters as outlines; `DrapeMode` / `JUMP_YEARS` (importable without an engine module). | — |
| `ui/view3d/workspace.py` (L2 seams) | The "Analyze" menu (drape actions, sun path, sweep, Cutaway, jumps, Back), the sun path legend, the ground click → probe (`OrbitInput.ground_clicked`, `perspective_ray`), the X-ray after a resting camera (150 ms), the wipe page; `connect_analysis(shadows, heatmap, request_sun_hours)`; the strip's control row wraps (`_WrapRow`). | — |
| `ui/view3d/quick3d/` (L2 additions) | `Garden.qml`: `drapeOverlay` / `linesOverlay` (one Model each, `overlay.vert` / `overlay.frag`), a `fade` per part Model (blending only while < 1, alpha kept), `roofsHidden`. `host.py`: `set_overlay`, `set_roofs_hidden`, `set_faded_items`. `offscreen.render_records(overlays=, roofs_hidden=, faded=)`. `selftest.py`: a drape patch and a lines patch judged. | — |

## 5.16 Plan Frame and Shared Display Vocabularies (plan-truth package)

Black-box view of the plan-level data and the one display vocabulary each surface now shares. See ADR-037/066/076/077 addenda; FR-SUN-14, FR-EXP-08, FR-TASK-01, FR-HARVEST-02.

| Building block | Responsibility | Interface (in → out) |
|----------------|----------------|----------------------|
| `core/plan_north.py` | True north on the drawing, degrees clockwise from plan-up (0 = up, 135 = down-right). `normalize_north_angle` is the one validity rule (rejects bool, non-number, non-finite); `north_angle_from_plan` reads a file value at load; `north_direction` is the unit vector the canvas arrow draws (the PDF rotates its own arrow). Additive plan metadata; `FILE_VERSION` unchanged. The compass→scene rule itself lives in `core.solar.scene_azimuth`. | number → angle in [0, 360); plan dict → angle; angle → vector |
| `core/solar.py` (`scene_azimuth`) | The ONE compass→scene rule: `(azimuth + north) % 360`. Every solar consumer that works in the scene frame (2D shadow, heatmap sampling, plant exposure diagnostics, 3D light, sun path/compass) calls it once; the PDF report applies the same angle as a painter rotation. No consumer applies the inverse. | compass azimuth, plan north → scene bearing |
| `core/plan_time.py` | The plan's own IANA time zone (#945): `plan_timezone_name` reads `location["timezone"]`, `plan_timezone` resolves it (an absent or unknown name → the computer's zone), `timezone_names` feeds the Location dialog and `plan_today` answers the garden's current date for the toolbar's Past/Today/Future state. Qt-free; `zoneinfo` reads the `tzdata` package on Windows (ADR-079). | location dict → `ZoneInfo`/name; aware moment → the garden's date |
| `core/harvest_units.py` | Display names for the harvest log's stable unit keys (`kg`, `g`, `pcs`, `bunch`, `L`); an unknown/custom unit is shown as typed. The stored key and the CSV never change. | unit key → translated label |
| `core/plant_cycle_label.py` | The one translated Annual/Biennial/Perennial vocabulary for the plant list, Plant Details, the custom-plant table and the plant search; an unknown cycle shows the caller's placeholder, not the canvas object type. | cycle value → translated label |
| `ui/views/task_text.py` | The one row text for a generated task, shared by the Tasks tab and the planting calendar's dashboard ("Harvest Rosemary", not "Rosemary"). | task type, name → row text |
| `ui/dialogs/north_orientation_dialog.py` | `File > Set North Orientation…`: a clickable/draggable compass plus a numeric angle, with the two controls kept in sync. Returns one validated angle; the caller wraps it in `SetPlanNorthCommand` (one undo step). | current angle → accepted angle |

The north-change fan-out is §6.8; the canvas arrow is a viewport overlay (§8.9.16) and the PDF draws its own with the same angle.


## Developer quality and release tooling

Knowledge graph (#1034, ADR-090): `scripts/knowledge_graph.py` is a stdlib-only reference
graph over `docs/`, `.claude/skills/`, `src/open_garden_planner/`, `tests/` and the two
root agent files. Its nodes are ADRs, pitfall entries, functional requirements, user
stories, issue/PR numbers, docs and skill files, source modules and test files; its edges
are *defines*, *mentions*, *pins* (a pitfall's `Pinned by:` test) and *links*. The index is
built on demand into the git-ignored `.cache/knowledge-graph/`, never committed; issue/PR
titles are a local `gh` cache (titles and states only, never bodies). `refs`,
`chain`, `dangling` and `orphans` answer the multi-hop questions grep cannot, and
`scripts/knowledge_graph.py --check` is a required CI step in the "Agent context parity"
job: a dangling ADR/PF/FR reference, a pitfall pin that does not resolve, or a reasonless
allow-list entry fails the build. Deliberate fake IDs live in
`quality/knowledge-graph-allow.json`.

Translation tooling (#496): `scripts/i18n_sources.py` owns fresh source extraction and bounded bindings from `i18n_bindings.json`; `i18n_catalog.py` owns Qt-free key/state/format validation shared by the compiler and checker. `update_translations.py` explicitly updates catalog structure; `check_translations.py` reads every registered catalog, compares live keys and compiled bytes, and verifies Qt lookups. These are development tools, not new runtime dependencies. See ADR-008 and section 8.3.

The shared setup-locked-env GitHub action installs the native uv lock and editable project.
The audit parser supplies type diagnostics and coverage package membership to the standalone
check_mypy_baseline and check_coverage_floors CLIs. check_dependency_lock verifies the native
lock and PEP 751 export. check_pr_checks and check_branch_protection are read-only remote-state
verifiers. prepare_version_sync stages mechanical source/lock updates before an explicit apply.
Versioned policy files live in quality/. These tools have subprocess integration coverage and
remain outside application runtime dependencies. See ADR-050.

Import boundaries (#1177 P2 #17): `scripts/check_import_boundaries.py` enforces the module
layers and, separately, a shrink-only budget for imports written **inside functions** that
cross a layer (350 today, in `quality/import-boundaries-baseline.json`). A core module that
reaches `ui` inside a function to break a cycle is a measured debt, not a licence to grow;
`--count` lists the per-file counts and `--update-baseline` only lowers the total.

Per-test coverage map (#1109, ADR-085 addendum): `scripts/affected_tests.py --build-coverage-map`
turns a `--cov-context=test` database into a compact `{source: [tests]}` map, and
`--coverage-map`/`--fetch-coverage-map` union it with the static import graph (never replacing
it, so a new test is never missed). The map is published by the separate, non-required
`coverage-map.yml` job on master and on demand; the regular coverage jobs are unchanged.

Review learning and evidence verification (#1323, ADR-094): three stdlib-only scripts under
`scripts/` enforce the early-draft review workflow without adding runtime dependencies or
external services. `scripts/review_lessons.py` parses mirrored TOML-fronted Markdown lessons
from `.agents/skills/ogp-review-learning/` and `.claude/skills/ogp-review-learning/`, pins
selection to historical Git trees, and matches changed paths with component-aware globs.
`scripts/review_history.py` validates single-round reports, checks visual-scope reachability
and content-aware carry-forward exceptions, replays ordered SHA-256-chained PR events, and
computes discovery/exclusion metrics. `scripts/review_learning.py` provides the CLI
(`check`, `suggest`, `validate-round`, `publish`, `verify-pr`, `summary`, `history`) with
paginated GitHub comment transport, anonymous read-only REST fallback, and current-head CI
composition via `scripts/check_pr_checks.py`.

Daily download statistics (#634): `scripts/download_stats.py` and `scripts/download_stats_git.sh`
snapshot release download counters daily onto the orphan `download-stats` branch without app
telemetry, deriving elapsed-hour window values and `SUMMARY.md`.
`scripts/download_stats_report.py` freezes the first observation before any replacement,
allocates historical counts using exact fractions and emits the UTC daily series, SVG
and self-contained website. Its local browser module sums days into Monday weeks,
calendar months and years; catalogs (`en`/`de`/`es`/`fr`/`ru`) translate all website controls.
The data branch holds durable history; the workflow deploys only `site/` after pushing
the data. No application-runtime dependencies are added. See ADR-067 and section 7.4.

## Audit A2 build reproducibility and distribution inventory (#454)

- `installer/runtime_closure.py`: the single resolver of the project's installed runtime
  distribution closure (manifest-anchored, extras- and marker-aware); consumed by the
  PyInstaller spec (which bundles each distribution's `.dist-info`) and by the inventory
  generator, so a new dependency appears without a hand-typed list.
- `installer/frozen_inventory.py`: attributes actual Analysis code, binaries, resources
  and runtime hooks to wheel RECORD entries after collection. Nested vendored metadata
  takes precedence over the containing wheel; distinct versions retain separate identities.
  Bundles each collected owner's metadata/licenses and a module/file ownership manifest.
- `installer/openssl_pin.py`: reads the exact OpenSSL DLL filenames imported by `_ssl.pyd`
  from its PE import directory and pins those files from beside `_ssl.pyd` into
  `Analysis.binaries` (and strips colliding top-level symlinks from `Analysis.datas`)
  before `COLLECT`, failing closed on differing import suffixes or missing exact filenames
  beside `_ssl.pyd` (#1045, PF-CI-22).
- `scripts/generate_distribution_inventory.py`: reads that metadata back out of the frozen
  bundle and writes `THIRD_PARTY_NOTICES.md` (full license texts) and a CycloneDX 1.5 SBOM;
  fails closed on an undiscoverable or sentinel license, and `--check`s the artifacts
  against the bundle, its executable PYZ and ownership manifest, the requested app version
  and `pylock.toml` (vendored versions are tied to the locked containing wheel).
  Declared license files must exist and reach the notices. Never a runtime import.
- `scripts/emit_build_evidence.py`: records the actual Python/uv/PyInstaller/NSIS toolchain
  plus commit and run id into `dist/build-evidence.json`; `--require-complete` fails a
  release whose toolchain it cannot state.
- `scripts/check_action_pins.py`: read-only CI gate; every external `uses:` in the workflows
  and the shared composite action must be a commit SHA with a `# vX.Y.Z` comment.
- `installer/build_installer.py` orchestrates PyInstaller → inventory (generate + check) →
  NSIS, and the installer compiles only when the notices exist. See ADR-044/050 addenda and
  `docs/07-deployment-view` §7.2/§7.4.

## Package F1/F2: traits, guilds and diagnostics

`models/plant_data.py` owns stable trait enums and snapshots; `services/permaculture.py` owns provider token mapping and the filter predicate. `species_catalog.py` combines bundled/custom records for search and authoring. `ui/plant_creation.py` builds plants without mutation, shared by drops and guild preflight. Semantic canvas-layer preset/preference commands live in `core/permaculture_commands.py`.

`models/guild.py` validates templates, lays out rings and remaps deep copied membership. `guild_library.py` eagerly validates bundles, isolates user-file errors and saves atomically. `guild_service.py` computes explicit-member function counts. `core/guild_commands.py` owns insertion and targeted membership changes; canonical deletion dissolves surviving links. The picker/editor are application widgets, not agent write surfaces.

`ui/guild_coordinator.py` applies one computed snapshot to cosmetic badges, the Companion guild section and Diagnostics. `services/diagnostics.py` is the Qt-free record converter; `agent_api/diagnostics.py` is only its schema adapter. Sidebar rows store UUIDs and navigate through `ObjectNavigator`.

## Audit A1 trust boundaries (#453)

- `core/plan_io.py`: Qt-free raw numeric validation, shared canvas limits, strict
  `.ogp` reads and atomic writes; consumed by project, autosave and season handling.
- `services/verified_update.py`: exact release/origin validation, bounded checksum
  parsing, streamed hashing and a verified installer result; never launches a process.
- `services/image_download.py`: bounded Requests streaming and full Pillow decoding;
  consumed by thumbnails and Static Maps. Thumbnails normalize to bounded PNG caches.
- `app/settings.py`: the existing factory protects Linux credential-file ownership
  and permissions. `main.py` handles protection failure before constructing the window.

## Constraint presentation descriptors (#457, ADR-012 addendum)

`ui/constraint_presentation.py` owns the immutable descriptor for each ConstraintType:
icon, status RGB tuple, translatable row/detail/tooltip templates and display units.
ConstraintListItem looks up and renders a descriptor in the existing translation
context; it retains theme refresh and delete signals. The module accepts display
values and returns text, with no commands, scene mutation or solver callbacks.
Constraint geometry and satisfaction remain in their existing components.

## Plan timeline (US-F4, ADR-062)

`core/plan_timeline.py` owns Qt-free ISO lifetime parsing, half-open presence and
month bounds. `ui/plant_lifetime.py` validates date edits and applies them through
ChangePropertyCommand. `ui/widgets/sun_sim_toolbar.py` displays the scene's
shared clock date, requests month/Today changes, and resolves hidden-plant menu IDs.
CanvasScene combines layer and date visibility, exposes the clock date to renderers,
and reapplies state after commands and document replacement. The existing serializers
store instance metadata unchanged; API snapshots add runtime presence annotations.


The permanent combined toolbar groups the calendar/Today/status, month slider,
editable time/day animation, live-map status and hidden-plant navigation. Its flow
layout wraps complete groups. `ui/live_sun_map.py` separates user intent, requested
exposure and the last displayed map; it schedules the existing single worker.
`ui/sun_export_gate.py` shares current-map readiness, animation leases and document
validation between GUI exports and API provider threads. Neither component computes
solar math or introduces another clock. The Qt Quick 3D controller retains its own
existing clock subscription and date-throttled scene pipeline (ADR-060).

## Shared line appearance values (#524–#526, #471)

The existing `core.item_look` module owns copied line-style snapshots and the
restore operation used by both Properties and context-menu commands. It imports
no UI module. The shared `path_style_paint` module owns both style painting and
its conservative geometric reach, consumed by the canvas and ground baker.
See crosscutting section 8.30 and the ADR-059 addendum for the contracts.

## Plant Forge: procedural 3D species models and phenology (L3, #387, ADR-064)

`core/plant_art/traits3d.py` supplies frozen `Traits3D`, `CrownTraits`,
`BranchingTraits` and `LeafTraits` for the 115 species and 15 category recipes
in 13 archetypes. The shared resolver gives Lemon Balm its exact herb alias
before word matching. `core/object_art/materials.py` owns the object SVGs'
`MATERIALS`, `EMBER` and `FLAME` tables; 3D palette readers use that same source.
Both art packages remain stdlib-only.

`core/plant_forge/` builds skeletons, tubes, geometric leaves, climbers and
separate flower, fruit/pod and tuber parts. `skeleton.py` owns the private tree
habit records (oak, birch, willow, Japanese maple, apple, cherry): growth runs in
a fixed canonical aspect frame and stretches only finished x/y, with quarter-staged
descendant budgets below 240 cm, so independent 2 % height/radius cache buckets
keep one primary scaffold (#1310; constants and measurements in ADR-064 addendum
15). `shoots.py` turns the grown skeleton into a shoot field, attaches every leaf
root to a real segment, places batched recipe leaf templates from
`foliage.LEAF_TEMPLATES` and bakes bounded open-sky vertex shading from a fixed
occupancy grid. `tube.py` adds the detailed LOD0/LOD1 wood path (root flare, fork
collars, species bark variation at a 0.47 linear birch cap, a 0.60 lower-trunk
fade easing to 1.0 over 0.45H-0.60H, 0.16 birch dark-mark bands and budgeted LOD0
rings) while keeping the legacy LOD2 sweep; fork/bend thresholds use the canonical
`layout_radius / radius_cm` frame, while crop/ring budgets keep the conservative
wider radius (they may re-plan optional rings or budget-limited fine growth,
never the primary scaffold). Oak/birch keep their base skeleton and LOD2 output,
and the protected seasonal accents (including cherry's blossom cloud) are never
evicted.
Its cache
stores fully sized, seeded immutable meshes, bounded by 256 entries and 64 MiB
of array data.
`core/phenology.py` evaluates date, hemisphere and recorded harvest windows;
`core/calendar_windows.py` owns the frost-relative arithmetic, re-exported by
`services/task_generator.py` for existing callers. These modules are Qt-free.

`ui/view3d/forge_worker.py` queues visible plants first and synthesizes one
plant at a time off the GUI thread. The workspace admits current completions,
updates LOD on orbit/walk movement and sends seasonal values to persistent
Models. Scene recovery invalidates remembered upgrades. See ADR-064.

`core/plant_forge/budget.py` (#1232) owns the immutable `ForgeAllocation` and
`AccentAllocation` planning split from emission: pure seasonal unit demand, cost,
cap and vertex-byte helpers plus `plan_accent_family` / `plan_forge_allocation`
protect the reference crown and baseline seasonal units before extra detail is
allocated by whole units. `plant_forge.diagnose_forge_plant` returns
`ForgeDiagnostics` (planned/emitted counts); `accents.py` re-exports the moved
helpers for existing callers. FR-3D-FORGE-10, §8.29.11.


## Stacking, arrange and canvas bounds blocks (#338/#377/#380, AUD-076, ADR-043)

| Building block | Responsibility | Interface (in → out) |
|---|---|---|
| `core/stacking.py` | Qt-free per-object stacking order algorithms. Owns `StackEntry`, `ArrangeMode` (Front / Forward / Backward / Back), rank step calculation, block expansion (moving a parent bed together with its plants), and normalization clamping children (plants, roof ridges) above their parent without exceeding layer boundaries. | list of `StackEntry` + selected IDs + `ArrangeMode` → list of `(uuid, new_rank)` |
| `core/canvas_bounds.py` | Qt-free geometric boundary enforcement. The single shared math implementation for clamping item object frames (`item_geometry.scene_frame_tuple`) within `(0, 0, width, height)` canvas bounds; consumed by both `CanvasView` drag/nudge and Agent API write operations to prevent off-plan item placement. | list of `(left, top, right, bottom)` + canvas dimensions → `(dx, dy)` shift |
| `core/tools/preview_z.py` | Standardized z-ordering for ephemeral interactive tool preview items (`PREVIEW_Z_FILL` = 999, `LINE` = 1000, `LABEL` = 1001, `HANDLE` = 1002). Keeps gesture previews visibly above document items while staying strictly below the minimap capture threshold (`MAX_PREVIEW_Z` < 10,000). | constant z-level definitions |
| `ui/canvas/arrange.py` | The single GUI and API command-dispatch seam for stacking mutations (`build_arrange_command`). Gathers selected items across layers, filters non-rankable items (e.g. journal pins), queries `core.stacking` per layer, and emits a single undoable `ArrangeItemsCommand`. | scene + items + `ArrangeMode` → `(ArrangeItemsCommand, ArrangeOutcome)` |
| `core/scene_index.py` (#1031) | The one context manager for a bulk reparent/removal batch. Switches a scene to `NoIndex` for the batch and restores its previous item index afterwards, so a stale BSP search entry cannot outlive its item. Used by document replacement, `GroupCommand` and `UngroupCommand`; callers end the scope before any z-order or arrange query that needs the scene's stacking order. | scene + block → same scene with a rebuilt item index |


## Offline examples and templates (US-F5, ADR-066)



| Block | Responsibility |

| --- | --- |

| `core/templates.py` | Qt-free keep/strip policy; recursively detach portable content. Reads a shipped example's trusted sidecar: its title and its showcase moment (#795). |

| `core/showcase_moment.py` | Puts the one sim clock at an example's moment and gives the user's reading back with the next document or when the copy is saved; the outer holder over a camera tour's clock hold (#795). |

| `services/example_library.py` | Bundled sidecars, localized catalog in the sidecars' fixed `order` (#940), one thumbnail per example, local template paths, read-only resource payload. |

| `ui/widgets/template_gallery.py` | Shared thumbnail selection widget for Welcome and File. |

| `ProjectManager.save_template` / `load(as_template=True)` | Normal atomic persistence and load preparation, with untitled-copy semantics. |

| `scripts/generate_examples.py` | Isolated authoring, stable IDs and production-rendered PNGs. `example_content(slug)` is the one source of the shipped plans and sidecars; `--check` compares them with it. |
| `scripts/capture_readme_media.py` (#564) | Takes the README's pictures from the app's own window on the bundled plans (`Studio`: open an example, set the sidebar, the mode and the clock, grab the window with the engine's frame painted into the 3D pane). Run by hand; needs a graphics card. |
| `scripts/example_plans/` (#940) | One module per example plan (`SLUG`, `META`, `build()`), and what they share: `plan.Plan` (the builder: shapes, buildings, plants, guild, succession, guide, distance, hint; ids from what an item is and where it stands), `i18n` (the table of words, applied by field; a missing word stops the generation), `sites` (the places), `tours` (the stored orbit and time-lapses, framed from the plan's bounds), `thumbnails`. Dev-time only: not shipped. |



`resources/examples/PROVENANCE.md` owns content attribution and regeneration.


## Audit responsibility boundaries (A4/A6/A7, ADR-068)

| Module | Responsibility and dependencies |
|---|---|
| `config/settings.py`, `config/paths.py` | Shared QtCore configuration/factory and safe dialog paths; no application/UI imports. `app` compatibility paths alias these exact modules. |
| `models/theme.py`, `models/parametric_eval.py`, `models/storage_paths.py` | Theme values, bounded arithmetic evaluation and per-user data paths; Qt-free leaves. `storage_paths` now owns both the legacy app-data directory (`get_app_data_dir`, weather cache and migration source) and the user-authored library in `<Documents>/Open Garden Planner/Library` (`get_library_dir`, `library_dir_path`, `legacy_library_dir`, Qt-free Documents resolution with session fallback; #767). Old evaluator and service imports remain compatible. |
| `ui/canvas/clipboard_operations.py` | Clipboard, duplicate and array orchestration using the existing loader, guild-copy and command paths; the view retains state. |
| `ui/canvas/drag_constraints.py` | Drag/vertex constraint propagation and solve preparation using the existing graph and geometry seams; the view retains interaction state. Since #1317 an item drag with `POINT_ON_EDGE`/`POINT_ON_CIRCLE` solves the component once per frame (dragged items free, cursor warm start, rotation allowed) instead of projecting constraints in turn. |
| `ui/canvas/items/common_menu.py` | Common repeat-action identities and view dispatch; each shape owns its capabilities and bed/Boolean/edit actions. |
| `ui/canvas/items/group_menu.py` | The one Group/Ungroup context-menu seam (#674): the selection matrix (0/1 object, 2+ objects, one group, group+foreign, 2+ groups), the labels, and dispatch through `CanvasView.group_selected` / `ungroup_selected`. `GroupItem`/curve/construction menus and every `GardenItemMixin` menu call it. | item + scene selection → menu actions → view methods |
| `ui/canvas/roof_ridge_link.py` | The one HOUSE→`ROOF_RIDGE` construction/lookup/update path (#690): `outline_polygon` (polygon or rect corners), `is_owned_ridge` (the shared reverse-owner predicate), `linked_ridge` (validated metadata lookup), `linked_ridges_under` (recursive tree walk for delete/layer moves), `build_linked_ridge` (canonical geometry mapped through the item transform, both metadata links), `update_linked_ridge` (re-derive after a move/resize/rotate). Used by `PolygonTool`, `ChangeObjectTypeCommand`, `RectangleItem`, `PolygonItem`, `MoveToLayerCommand`, the delete paths, the 3D snapshot and the sun/shadow caster. | HOUSE item → linked ridge / updated ridge |
| `ui/canvas/items/handle_geometry.py`, `vertex_handles.py` | Shared anchored geometry and live-edit notification; vertex/midpoint/curve editing. `resize_handle.py` retains resize/rotation and exact compatibility exports. `selection_frame_rect(item)` is the rect that marks an object - its own outline, never `boundingRect()` (#790, §8.9.17). |
| `core/legibility.py`, `core/label_layout.py`, `ui/canvas/items/halo_text.py`, `ui/canvas/plan_labels.py` | Canvas text (#793, §8.9.15). `legibility` is the WCAG arithmetic and the two constants (`MIN_TEXT_CONTRAST` 4.5 as painted, `INK_CONTRAST_TARGET` 7.0 for the colour pair); `halo_text` strokes glyph outlines into a halo for the scale bar, dimension labels (`HaloTextItem`) and object labels (`PlanLabelItem`); `plan_labels` paints the object labels from `CanvasScene.drawForeground`, after every item, for the view and for `scene.render()` alike (`LabelPass`, which keeps each viewport's layout until the scene, the zoom or the view's blockers change); `label_layout.place_labels` leaves out the labels that have no room. Both `core` modules import no Qt. Since #836 the same pass paints a bed's succession badge where `label_layout.badge_has_room` allows it; `ui/canvas/layout_font.py` states the size a font in points has on the canvas and gives hand-drawn text a font sized in pixels (PF-CAN-59). |
| `ui/panels/property_edits.py` | Named appearance/property command handlers; the panel retains widgets, focus and debounce state. |
| `app/agent_host.py` | MCP-to-document host adapter with an explicit application reference. The application retains lifecycle/state and compatibility methods. |
| `core/startup_probe.py` | Opt-in isolated startup measurement; normal startup does not activate it. |

`scripts/check_import_boundaries.py` enforces eager layer edges with no exceptions
and keeps the `QT_CORE_ONLY` modules (`core/i18n.py`, `services/task_generator.py`,
`services/soil_service.py`) off the widget modules;
the graph and scoped line/import measurements are in the audit evidence. These
are responsibility extractions, not new domain or persistence implementations.

`scripts/affected_tests.py` (#1054, ADR-085) selects the local tests for a set of changed
files from the import graph of `src/`, `tests/`, `scripts/` and `installer/`; CI runs the
full suite. It imports no product code.

## Plan georeference (ADR-086)

- `core/georeference.py` (Qt-free: the standard library and `core/plan_io`'s canvas limit) holds `PlanGeoreference`, `ControlPoint`, the projection and `fit_affine_calibration`. `ProjectManager.georeference` / `set_georeference` / `georeference_changed` hold it; `.ogp` stores it as the top-level key `georeference`, next to `north_angle_deg`. A file that carries it is stamped format 1.5, so an older build refuses it instead of dropping the anchor on save; a plan without one stays 1.4.
- `core/commands.py`: `SetGeoreferenceCommand`. `core/agent/geo_tools.py` (Qt-free) builds the read view and the calibration report. The four tools (toolset `core`) follow the one-action-one-operation rule (ADR-084): the operations `get_georeference`, `set_georeference`, `clear_georeference` and `calibrate_georeference` are in `ui/operations/plan.py` and the tools in `agent_api/tools/plan.py`, which call them by name. The File menu's Clear Georeference is bound to `clear_georeference`. File > Load Satellite Background binds the picture inside the import's one undo step; the agent's `load_satellite_background` binds only with the additive `bind_georeference=true` and keeps its published four-argument behavior otherwise. `replace_georeference` is the consent to replace an existing anchor, and the command comes from `georeference_command`, the builder `set_georeference` uses. The binding uses the picture's own pixmap rectangle, not Qt's padded item bounds.

- **Dialog, readout and address lookup (#1041 Part 2, ADR-088).** `ui/dialogs/georeference_dialog.py` collects the values; `GardenPlannerApp._on_set_georeference` runs the `set_georeference` operation with them (File > Set Georeference..., bound with `op="set_georeference"`). `GardenPlannerApp._refresh_geo_readout` fills the status bar's `geo_label` through `scene_to_gps` and `core/i18n.format_lat_lon`. `services/geocoding_service.py` is the one module that sends an address to Google Geocoding; it refuses unless the Preferences opt-in (`AppSettings.geocoding_enabled`, off by default) is passed in, and only the dialog's *Look up* button calls it, on a worker thread.

## Custom plant recipes (ADR-089, #1040)

- `core/plant_art/traits3d.py` owns the override: `validate_traits3d_override`, `merge_overrides` (specimen over species), `layered_recipe_json` (the one reader the 3D snapshot calls), `apply_traits_override` and the tolerant `traits_with_override_json`. `core/plant_art/recipe_edit.py` is the Qt-free view the Properties panel and the 2D tint read (`effective_recipe`, `override_with_field`, `recipe_tint_hex`). `models/plant_data.py` checks structure only.
- The snapshot writes `PARAM_TRAITS3D_OVERRIDE` (canonical JSON, build-only); `plant_forge.forge_plant(traits_override_json=...)` and `record_forge_spec` key their cache on it; `phenology`, `scene3d/particles` and the climber logic read the same param (`plant_forge.recipe_traits`). `skeleton._seed_forked_base` and the `lobe_bias_*` shift are the only new geometry, and neither runs for a bundled recipe.
- `core/commands.py`: `SetPlantRecipeCommand`. `ui/operations/recipes.py` holds the operation `set_plant_recipe`; `core/plant_art/recipe_catalogue.py` (Qt-free) builds the catalogue the operation `list_plant_archetypes` serves; `services/plant_library.update_plant_checked` is the checked library write behind the `library` target.

## Plant regions and frost anchors (#1249–#1251, ADR-091)

Black-box view of the advisory regional metadata and the frost-anchored calendar
timing. Concepts: §8.40 (regions), §8.31 (anchors); decisions: ADR-091 and
ADR-014's 2026-12-14 addendum.

| Building block | Responsibility | Interface (in -> out) |
|---|---|---|
| `core/plant_regions.py` | Qt-free, plain values. Owns the known region id (`arizona_lower_desert`), the `derived`/`user`/`unset` sources, the narrow coordinate-only low-desert polygon `derive_region` (never a USDA-zone guess), `region_of` / `region_source_of` / `plan_region` from a location dict, `normalise_record_regions`, and THE one visibility rule (`is_region_visible`, `badge_regions`, `region_matches`, `region_match`). Read by `services/species_catalog.py`, `ui/widgets/gallery_data.py`, `ui/dialogs/plant_search_dialog.py`, `ui/widgets/global_search.py`, `core/plan_setup.py` and `ui/operations/network.py`. | record `regions` + plan region + filter flag -> visible / badge / match |
| `ui/plant_region_state.py` | Session-only `QObject` singleton `plant_region_state` (`PlantRegionState`): the current plan region mirrored by `GardenPlannerApp` from the location dict on startup and `location_changed`, and the opt-in "My region only" switch (off by default). Never serialized into the plan, not undoable, no operation. Emits `changed`; `reset()` clears both for tests. | plan region, filter flag -> `changed` |
| `ui/plant_region_names.py` | Translated display names for region ids: `region_display_name`, `plan_region_label` (shows the translated "Unknown region" for an unset/undetermined plan region), `QT_TR_NOOP` strings in context `PlantRegions`; an unknown id gives the translated "Unknown region", never the raw id. Used by the Location dialog and the search/gallery badges. | region id -> translated label |
| `models/plant_data.py`, `core/calendar_windows.py` | The record-level optional `anchor` (`last_frost` default when absent, or `first_frost`; blank/unknown refused by `parse_frost_anchor` / `frost_anchor_of`) on the species snapshot, and `calendar_windows`, which measures a window only from its declared anchor date and returns none when that plan date is unknown. The task engine (`services/task_generator.py`), propagation plans, planting-calendar Gantt, 3D info card (`ui/view3d/info_card.py`) and phenology (`core/phenology.py`, through `PARAM_CALENDAR_ANCHOR`) consume it. | species record + plan frost dates -> dated windows |

## Test teardown signal cleanup (#1262, PF-TST-46)

| Building block | Responsibility | Interface (in -> out) |
|---|---|---|
| `tests/teardown_signals.py` (`drop_process_signal_connections`, `reset_process_signal_state`) | Drops the dead Qt slots a reclaimed widget graph leaves on the three process-wide senders in a serial suite (#1262, §8.10.20). Inspects only already-imported modules (`models.plant_lists._STORE`, `ui.units_notifier._notifier`, `ui.plant_region_state.plant_region_state`), skips a missing/deleted sender and calls `QObject.disconnect()` in linear time, keeping sender state so later widgets connect afresh; `reset_process_signal_state()` clears the session region/filter state (#1250). `tests/conftest.py::_reclaim_widgets` calls both after the deferred-delete `sendPostedEvents` and `processEvents`; never create a sender for the test. | live process-wide Qt senders -> disconnected connections, reset region session state |
| `tests/unit/test_teardown_signals.py` | Pins that the store sender drops dead receivers and still emits to a fresh one, that the units notifier drops both signals, that the plant-region state sender drops dead receivers and resets its session state, that repeated connect/delete cycles leave the list empty, and that source-reading guards require the cleanup after the flush and the CI serial-order regression step (`test-perf`, `-n 0`) that runs both #1262 regressed tests together with this file. | `pytest` |
