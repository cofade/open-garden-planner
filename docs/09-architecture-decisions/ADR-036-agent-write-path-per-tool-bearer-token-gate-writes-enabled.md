---
id: ADR-036
title: "Agent Write Path — Per-Tool Bearer-Token Gate + Writes-Enabled Toggle (US-D2.0)"
status: "Accepted (Phase 13 — Package D, US-D2.0). First scene-mutating agent tools; the D2 write gate ADR-033 flagged as a hard prerequisite."
legacy_anchor: adr-036-agent-write-path--per-tool-bearer-token-gate--writes-enabled-toggle-us-d20
---

# ADR-036: Agent Write Path — Per-Tool Bearer-Token Gate + Writes-Enabled Toggle (US-D2.0)

**Status**: Accepted (Phase 13 — Package D, US-D2.0). First scene-mutating agent tools; the D2 write gate ADR-033 flagged as a hard prerequisite.

**Context**: D1 shipped a read/visualise/export MCP surface that is **on by default** and **loopback-only** with **no auth** (loopback trust — any local process can already read the open plan). ADR-033 and the architecture contract both state that **token auth must land before any write tool**: letting an unauthenticated local caller *mutate* the user's plan is the line the project refuses to cross. US-D2.0 delivers that gate plus the first, minimal write slice — `move_object`/`delete_object`, chosen because both operate on existing objects, reuse existing commands verbatim, and together prove the whole path (auth → main-thread marshal → one undoable command) so later D2 stories are repetition of a proven pattern.

**Decision**:
- **Per-tool token check, not a blanket middleware.** Reads must stay open so D1 clients onboarded *without* a token keep working; a server-wide auth middleware would break them. Only the write tools require the token. A pure-ASGI middleware (`_bearer_token_middleware`, wrapping `mcp.streamable_http_app()` in `AgentApiServer._start_locked`) reads the `Authorization: Bearer <token>` header off each request into a module `contextvars.ContextVar`; each write tool's `async` handler calls `_require_write_auth(write_token)` — running in the SAME request task, so it sees that request's token — **before** the `anyio.to_thread.run_sync` main-thread hop. Comparison is constant-time (`secrets.compare_digest`). Empirically verified end-to-end against mcp 1.28.1 with `stateless_http=True` (the ContextVar set in middleware is visible in the tool handler for the same request). Chosen over a `ctx: Context` tool parameter reading `ctx.request_context.request.headers` so the gate does not depend on FastMCP `Context` internals.
- **Two independent guards: a writes-enabled toggle AND a token.** `agent_api_writes_enabled` (Settings, **default OFF**) is the user's explicit opt-in to agent editing; the bearer token gates each call on top of it. The write tools are **registered only when `writes_enabled and write_token`** — when either is missing they don't appear in the agent's tool list at all (cleanest UX and defence in depth: a disabled write path is unreachable, not merely rejected). Settings changes already restart the server (`_on_preferences`), so this re-evaluates live.
- **Auto-generated, in-app token (reuses D1.6).** `agent_api_token` is lazily generated with `secrets.token_urlsafe(32)` on first access and persisted, so a user who enables editing always has a token to hand out — never invents one. It is read (and thus generated) **only when writes are enabled**, so a user who never opts in never gets a token written to settings. Surfaced with Copy + Regenerate in Preferences → Agent API and threaded into the D1.6 "Connect AI Assistant" onboarding writers so a one-click install actually reaches the write tools. It is delivered to clients **in the server URL as a `?token=` query parameter** (see the addendum below); the server also still accepts an `Authorization: Bearer` header for clients that reliably send one. `Regenerate` is a deliberate revoke — clients using the old token must reconnect.
- **Writes go through the existing command system (invariants #3/#4/#13, unchanged) — matching GUI *behaviour*, not just reusing a Command class.** Each write tool routes through an `AgentProviders` callable that, on the Qt main thread via `MainThreadBridge`, resolves the item by UUID (`scene.find_item_by_id`) and runs `canvas_view.command_manager.execute(cmd)` — never a hand-append. `delete_object` is genuinely one command (`DeleteItemsCommand` already detaches contained plants and restores that on undo). `move_object` mirrors the *whole* drag-release sequence `CanvasView` runs, not only its simplest branch: a bed/container/trellis carries its contained plants along (`AlignItemsCommand` over item+children, same as `_propagate_bed_children_during_drag`'s release-time commit), and a moved plant has its bed membership re-evaluated afterward (`SetParentBedCommand`, same as `_update_plant_bed_relationships`) — a first cut that used a bare `MoveItemsCommand([item], delta)` looked like it matched the GUI's call site but silently abandoned a bed's plants and left stale parent/child links for soil-mismatch diagnostics to act on. So **one agent write is one undo step for a lone item, and exactly one undo step even when the move reparents a plant** (#635) — matching the GUI, which wraps its move and its links in ONE `CompoundCommand` (#627). Every command still dirties the document via `stack_changed`; no parallel mutation path is invented for agents.
- **Curated `WriteResult` return.** A stable pydantic confirmation (`item_id`, `action`, `undo_description`, resulting `x`/`y` for move) decoupled from the `.ogp` serializer — mirrors D1.2's curated-schema principle.

**Alternatives considered**:
- *Blanket auth middleware requiring the token on every request* — rejected: breaks existing read-only onboarded clients and over-secures a loopback read surface that ADR-033 deliberately left open.
- *`ctx: Context` header access in each handler* — viable but couples the gate to FastMCP `Context`/request internals; the ContextVar+middleware path is SDK-version-robust and was proven end-to-end first.
- *Token only, no writes-enabled toggle* — rejected: a single explicit "allow AI to edit" switch is worth the redundancy given the caution the default-on read server already drew; a user must consciously opt into mutation.
- *A new agent-specific mutation path bypassing commands* — rejected outright (invariant #13): the user must be able to Ctrl+Z anything an agent did, and every write must dirty the document.

**Review refinements** (self-review, post-implementation):
- **`move_object`'s returned centre uses the read layer's source**, not `sceneBoundingRect().center()`: the reply's `x/y` is computed with `queries.object_center(ProjectManager._serialize_item(item))`, identical to what `get_object`/`list_objects` report. Otherwise a plant showing the runtime-only antagonist badge (asymmetric `boundingRect`, invariant #2/#219) would report a centre that disagreed with a follow-up read — a phantom offset in the common "move then confirm" flow.
- **The handed-out token derives from the running server, not settings.** `agent_api_write_token()` returns `AgentApiServer.write_token` (the token the live server was built with), mirroring `agent_api_running_url` (US-D1.6 round 3). Regenerating the token in Preferences without saving persists a new settings value but doesn't restart the server, so reading settings could hand a client a token the live server rejects; reading the server can't.

**Consequences**: New settings keys `agent_api/writes_enabled` + `agent_api/token` (additive, no `FILE_VERSION` change). `build_server`/`AgentApiServer` gain `write_token`/`writes_enabled`; `AgentProviders` gains `move_object`/`delete_object`; `application.py` gains the main-thread write bodies + an `agent_api_write_token()` accessor the Connect dialog uses. `ai_client_onboarding` writers/snippets take an optional `token`. Bandit-clean (the listener is loopback-only; the token check is constant-time). Tests: `tests/unit/test_agent_api_auth.py` (gate + conditional registration + middleware extraction), `tests/integration/test_agent_api_writes.py` (real MCP client: authenticated move/delete mutate + undo restores + one undo step; unauthenticated call errors and leaves the scene untouched), plus onboarding-header and settings round-trip tests. The pattern generalises to D2.1+ (`create_object` via the loader's `_deserialize_item_core` + `CreateItemCommand`; `resize_object`/`rotate_object`; `assign_species`/`set_parent_bed`/`set_layer`).

**Addendum (issue #353 — global history and load lifecycle):** MCP history is deliberately the same global GUI/agent LIFO stack, not a second history owned by the server. `undo` and `redo` are registered inside the existing write gate, hop to the Qt main thread, preflight the relevant stack, reverse or reapply exactly one command, and return a dedicated `HistoryResult` (`action`, command description, and post-call `can_undo`/`can_redo`). An empty stack is an explicit refusal so a client cannot mistake a no-op for a successful edit. The same follow-up fixes the load lifecycle at its source: `_deserialize_to_scene` uses one serialized-document-item predicate that includes the previously omitted callout and Arc/Bezier classes, while compare/dimension overlays retain their dedicated cleanup. `delete_object` fails closed if duplicate live UUIDs are present and verifies post-command absence before returning success; main-thread queued execution serializes concurrent MCP deletes without introducing a second mutation path. Tests use the real MCP client and production provider graph for the round-trip count, concurrent delete, and history contracts.

**Addendum (issue #355 — bounded callout input):** callout offsets are validated in the Qt-free `agent_api/creates.py` boundary before `_deserialize_item_core` or a command can run. The accepted domain is signed and canvas-relative: `abs(offset) <= 2 * max(canvas_width_cm, canvas_height_cm)`, with finite values required; the resolved default offsets go through the same check. Because some JSON stacks normalize non-finite numbers to `null`, the MCP wrapper uses an omission sentinel and rejects explicit null rather than allowing a hostile value to fall back to the default. Refusals leave the scene and undo stack untouched; valid negative/default offsets and save/load/render/delete behavior remain unchanged. This is an input contract, not a new geometry implementation.

**Independent review (round 2, fresh worktree) — P0 caught: `move_object` didn't behave like the GUI's own move, only like its narrowest branch.** `_do_agent_move_object`'s first cut moved the target item alone via a bare `MoveItemsCommand` — plants and shapes aren't Qt-children of their bed (`parent_bed_id`/`child_item_ids` are logical links, not scene-graph parentage; `RectangleItem.itemChange` doesn't cascade a position change to contents), so moving a bed via the agent silently abandoned its contained plants at their old position while `child_item_ids` kept claiming they were still inside it — soil-mismatch diagnostics then reasoned about a layout that no longer existed. A related P1: a moved plant's bed membership was never re-evaluated, so an agent-driven "move the tomato into the raised bed" left it unparented, and moving one out left it falsely still attached — with no `set_parent_bed` tool yet, there was no way for an agent to correctly relocate a plant at all. Root cause: `CanvasView`'s drag-release path is not one call site but an orchestrated sequence (live child-propagation during drag → a release-time `AlignItemsCommand` spanning item+children → a separate `_update_plant_bed_relationships` pass issuing `SetParentBedCommand` on a boundary crossing) — the first cut matched the *class name* (`MoveItemsCommand`) the GUI happens to use in its narrowest branch (single item, no propagation, no reparenting) without checking that that branch is not what a bed or an in-bed plant actually goes through. **Fix**: `_do_agent_move_object` now builds the same `(item, delta)` pairs `CanvasView._propagate_bed_children_during_drag`'s release-time commit does (item plus every `child_item_ids` entry, via `AlignItemsCommand` when there's more than one), then runs the same reconciliation `_update_plant_bed_relationships` does (`SetParentBedCommand` if `find_smallest_bed_containing` disagrees with the current `parent_bed_id`) — extracted as `_agent_move_item_deltas`/`_agent_reconcile_bed_membership`. So **one agent move was two undo steps when it also reparented a plant** at the time of that review — mirroring the GUI's own two-command sequence — and has been ONE step since #635/#443, when the move command itself began reconciling membership; `WriteResult` gained `children_moved`/`bed_membership_changed`/`new_parent_bed_id` so the agent can see which happened. The ADR/FR/§8.19 "one agent write = one undoable step" wording was corrected everywhere it appeared (it was never true of the GUI's own plant-move behaviour either). Pinned by three new integration tests: a bed with two contained plants moved together as one undo step, a plant moved across a bed boundary into a bed (reparented, ONE undo step since #635/#443), and a plant moved out of its bed (detached). *Since #443 the move command reconciles membership itself; the separate `SetParentBedCommand` described above remains as an idempotent belt-and-braces inside the same compound.*

**Same review pass, two more gaps in `_delete_selected_items`'s orchestration that `DeleteItemsCommand` alone doesn't cover** (found via the same "read the actual GUI call site, don't assume the Command class is the whole behaviour" method): the GUI's delete also (a) removes any constraint referencing the deleted item via a separate `RemoveConstraintCommand` per constraint — otherwise the constraint graph keeps a dangling reference to a UUID no longer in the scene — and (b) expands a `HOUSE` deletion to include its linked `ROOF_RIDGE` (a `metadata["ridge_item_id"]` association, not a Qt-child or bed relationship), otherwise the ridge is orphaned on screen. `_do_agent_delete_object` now replicates both, exactly mirroring the GUI's command sequence (constraint removals first, then one `DeleteItemsCommand` over `[item, *linked_ridge]`); `WriteResult` gained `linked_items_deleted`/`constraints_removed` for transparency. **Also from this pass**: `move_object` now explicitly refuses (raises) when the target item — or a bed child it would carry along — participates in any geometric constraint, rather than silently moving it while `CanvasView`'s own live solver (`_propagate_constraints_during_drag`, which computes a per-item delta via constraint solving, not a uniform offset) goes unreplicated; integrating that solver into a one-shot agent call is out of scope for this slice, and a clean refusal is preferable to silent constraint violation. Both `move_object` and `delete_object` also now refuse journal pins outright — `JournalPinItem` has its own `DeleteJournalNoteCommand` path that prunes a `ProjectData` note record, which a bare `DeleteItemsCommand` doesn't do, so silently "deleting" one via the agent would leave an orphaned note dict forever. Pinned by five more tests: move refused on a constrained item, move refused when a bed child is constrained, delete removes a referencing constraint, delete of a `HOUSE` also deletes its ridge (one undo step for both), and both tools reject a journal pin.

**Third review pass — two more "agent bypasses a GUI-enforced protection by resolving UUIDs directly" cases**, both closed in the shared `_resolve_agent_item` chokepoint (so every current *and future* D2 write tool inherits them, exactly as the GUI's protections are global to all interactions): (1) **Layer lock.** The GUI enforces a locked layer purely by clearing each item's `ItemIsSelectable`/`ItemIsMovable` flags (`canvas_scene._update_items_visibility`), so a locked-layer item can't be dragged, arrow-moved, or deleted — every GUI edit path works off `selectedItems()`. The agent resolves by UUID, bypassing selection entirely, so it would happily mutate an item a user deliberately locked; `_resolve_agent_item` now refuses when the item's layer is `locked`. (2) **Group members.** A group member is not a top-level object (`list_objects`/`get_object` and the diagnostics harvester all skip items whose `parentItem()` is a `GroupItem`), but a `raw=True` snapshot exposes its id nested in the group; `moveBy` on a `QGraphicsItemGroup` child would displace it *within* the group, which the GUI never permits (you address the whole group). `_resolve_agent_item` now refuses a group member and points at the group id. Moving/deleting the group *itself* needs no special handling — `GroupItem`/`SmartSymbolItem` are real `QGraphicsItemGroup`s, so Qt cascades `moveBy`/removal to members natively (unlike the *logical* bed↔plant link, which is why beds needed the explicit child-propagation above). Confirmed complete: `ridge_item_id` is the **only** metadata-based structural item link in the codebase (grep-verified), and the spacing/companion/soil-mismatch diagnostics all recompute off `QGraphicsScene.changed` — which an agent's `moveBy`/command fires identically to a GUI drag — so no diagnostic goes stale after an agent edit. Pinned by two more tests (locked-layer item refused for both move+delete then editable after unlock; group member refused for both while the group itself moves).

Three P2s from the same pass, all fixed: (1) `_require_write_auth`'s `secrets.compare_digest` raises `TypeError` on a non-ASCII presented token instead of failing closed as a normal rejection — an `isascii()` guard now short-circuits before the comparison, pinned by a `café`-token test. (2) The Preferences token field's **Copy** button could hand out a value the running server doesn't yet accept: **Regenerate** persists a new token to settings immediately, but the running server keeps validating whatever it was started with until a restart (which Save triggers) — rather than have Copy silently diverge from what's displayed, an explicit note now appears whenever the running server's actual token (via `agent_api_write_token()`) differs from the settings value shown in the field. (3) The existing single-item move test gained an explicit `is_dirty` assertion (previously only exercised indirectly).

**Addendum (manual-test finding): deliver the token in the URL, not an HTTP header.** The header form above shipped and is *correct on both ends* — a raw MCP client sending `Authorization: Bearer <token>` authenticates, and a wrong/absent token is rejected (verified against the live server). But **writes failed from Claude Code**, the primary target client, on Windows: reads worked, every write tool call was rejected as unauthenticated, and `claude mcp get` showed the header present in config. Root cause is an external, known-and-unfixed Claude Code bug — for `type: http` (streamable-HTTP) servers it **stores a configured header but does not transmit it on tool-call POST requests** (at best only on initialize/connect): anthropics/claude-code **#50464** (Windows; a line-for-line fingerprint match — header present, `Connected`, reads OK, write calls 401/rejected, identical token works via a raw client), **#28293** ("sent on initialize, not on subsequent tool-call POSTs"), **#48514**; several closed *"not planned"*, no fix through v2.1.212. No server- or onboarding-side change can make Claude Code send the header. **Decision**: deliver the secret in the **URL** as `http://127.0.0.1:<port>/mcp?token=<token>`, which every MCP client transmits on every request because it is the request target, not a header. The pure-ASGI `_bearer_token_middleware` now reads the token from the `Authorization: Bearer` header **or** the `?token=` query param (the **URL token wins** when both are present, so a stale legacy header can't shadow a fresh URL token; the query token is also stripped from the request scope so nothing downstream logs it) into the same ContextVar — `_require_write_auth` and the constant-time compare are unchanged; only how the token *arrives* changed. Onboarding (`ai_client_onboarding.url_with_token`) embeds the token in the URL for every client (Cursor `url`, Claude Code positional `url`, Claude Desktop snippet) and **drops the `--header` injection entirely** — which also removes the fragile variadic-`--header`-ordering footgun that caused an earlier manual-test failure. The Connect dialog's displayed/copied URL is token-embedded when editing is on. **Threat model is preserved** (ADR-036 unchanged in intent): a local process or webpage that can reach `127.0.0.1:<port>` still cannot write without knowing the token. **Accepted tradeoff**: a URL-borne secret can leak into request logs — mitigated (defense-in-depth, from the automated security review) by (a) `uvicorn.Config(access_log=False)` so the server never writes the request line, and (b) the middleware **stripping the `token` param from `scope["query_string"]` immediately after extraction** so no downstream ASGI handler or logger sees it (the MCP app routes on path, not query). The residual exposure is the client's own stored config — the same place the header form already kept the secret — plus anything that client itself chooses to log. Header acceptance is retained server-side for back-compat with header-capable clients. (A custom non-Authorization header was considered and rejected: the Claude Code bug drops *all* configured headers on tool calls, #48514, so it would fail identically; per-restart token rotation was rejected as it would force re-registration every launch, defeating the persistent onboarding this fixes.) Pinned by `test_agent_api_auth.py` (query-param extraction, URL-token-wins-over-header), `test_agent_api_writes.py::test_move_object_authenticated_via_query_param` (real MCP client, token in URL, no header → mutates + undo), and `test_ai_client_onboarding.py::TestUrlWithToken`/`TestWriteTokenThreading` + connect-dialog token-in-URL tests.

**Addendum (US-D2.1): `create_object`, and the premise a probe disproved.**

The second write slice adds **`create_object(object_type, x, y, width?, height?, radius?, name?, species?)`** behind the same double gate. Three decisions worth recording:

1. **Build through the loader's factory, not a new constructor.** The item is built by `ProjectManager._deserialize_item_core` from a curated `.ogp`-shaped dict, so an agent-created object is constructed by exactly the code path a loaded one is. The alternative — calling `CircleItem`/`RectangleItem` directly — was rejected because this repo already carries a known weak point of **two divergent item serializers** (see ADR-026); adding a third construction path would be a new drift surface. Validation and dict-building live in a Qt-free `agent_api/creates.py`, mirroring `mapping.py`'s inlined-name-set + drift-guard pattern.

2. **The API speaks centres, both directions.** `x`/`y` are the object's centre in the read tools' own Y-up frame, so an agent can place relative to something it just read. Rectangles serialise anchor-based, so the conversion is `anchor = centre − extent/2` — chosen deliberately because it holds under either y-direction reading and therefore **cannot** introduce a Y-flip bug, the failure mode ADR-002/§8.20 keeps costing this project.

3. **The bed-linking premise was wrong, and a probe is what caught it.** The design started from "the GUI's gallery-drop path never sets `parent_bed_id`, so a dropped plant stays unlinked until something moves it" — read off the `CanvasView` drop handler, which indeed contains no linking code. The plan was therefore to reconcile membership explicitly after creating (as `move_object` must), accepting a deliberate divergence from the GUI. **A failing test then contradicted it**, and instrumenting the real path showed the new plant *already* carried the correct `parent_bed_id` before the reconcile ran: `CreateItemCommand.execute` calls `_auto_parent_plant`, and `undo` calls `_detach_from_parent` (`core/commands.py`). The linking is one layer below where it was looked for. Consequences: the reconcile call was **removed as dead code** (it could only ever return "unchanged"), and `create_object` always produces **exactly one undo-stack entry**. At the time of that review `move_object` had no such hook and produced a second entry when it reparented; since #635/#443 the move command reconciles membership itself, so it is one step too, and `WriteResult.bed_membership_changed` means "the addressed plant's parent changed", not "a second step happened". The general lesson is the project's own: **verify the premise against the running code before designing around it** — reading the obvious call site was not the same as measuring the behaviour.

Note that "one undo-stack entry" is a claim about the *stack*, not about total side effects: creating on a **hidden** active layer silently un-hides it (`QGraphicsScene.addItem` does this for the GUI's draw tools too) and undo does not re-hide it. Pre-existing GUI behaviour rather than a D2.1 regression, but it sits oddly beside the deliberate locked-layer refusal, so it is stated in §8.19 and FR-AGENT-14 rather than left to be discovered.

Scope is deliberately narrow (plants + the five `SOIL_CONTAINER_TYPES`); resize/rotate/species/reparent/layer tools follow. **Creation inherits none of `_resolve_agent_item`'s refusals** — there is no item to resolve — so its guards are split by what they need: shape/size/position (including the two sanity bounds below) in the Qt-free `creates.py`, scene state in `GardenPlannerApp._agent_creation_target_layer()`, extracted as a named seam so the next creation-shaped tool inherits it rather than copy-pasting the check. Keep the two halves in step; §8.19 documents them together.

**Sanity bounds, and why refusing merely-finite input isn't enough.** An agent is precisely where a metres-for-centimetres slip appears, and `create_object("TREE", …, radius=10000)` is that slip. Unbounded it reaches `plant_renderer.render_plant_pixmap`, which does `size = max(int(diameter), 4)` and allocates a `size × size` ARGB `QImage` **from scene centimetres, not device pixels**, on the Qt main thread — quadratic, measured at ~0.26 GB / 0.5 s for diameter 8000 cm and ~2.3 GB / 3.0 s at 24000 cm, with a large enough value failing allocation and returning a **null** (not `None`) `QPixmap` that the paint path forwards to `drawPixmap` unchecked. So extents are capped at twice the plan's larger canvas dimension (canvas-relative, so the error can name the real plan size, and so a plot-spanning bed still passes) and a plant's diameter additionally at 5000 cm. Positions further than one canvas beyond an edge are refused as well — such an object is invisible, unselectable and un-deletable through the GUI, so returning success and echoing the coordinates back would be a lie. This follows `render.py`'s existing precedent of clamping agent-supplied sizes harder than the GUI does. (Checked and **refuted** a worse hypothesis while doing this: exports are *not* poisoned by an off-plan object, because `ExportService`/`pdf_report_service`/`render_canvas_image` all source from `scene.canvas_rect`, not `itemsBoundingRect`.) Refusals extend the D2.0 ethos of failing loudly over half-doing: out-of-slice type (the error names every supported one), a dimension that doesn't fit the shape, a missing/zero/negative extent, a non-finite number, and a **locked active layer** (the GUI cannot draw onto one either — the creation-side counterpart of `_resolve_agent_item`'s lock check). Every refusal leaves the scene and the undo stack untouched. `AgentProviders` keeps every field required, so adding a provider cannot silently skip a wiring site — the five test construction sites that broke on the new field are the mechanism working as intended. No `FILE_VERSION` change. See FR-AGENT-14.

## ADR-036 addendum: resize/rotate + the canonical geometry-apply path (US-D2.2, #326)

**Status**: Accepted (2026-08-18) | Adds `resize_object` / `rotate_object` behind the same double gate.

**The load-bearing decision is not the tools — it is refusing to write another geometry path.** `ResizeItemCommand`/`RotateItemCommand` take a caller-supplied `apply_func`, so before this story every call site carried its own closure. Adding the agent would have made yet another copy of a function that must stay byte-identical across all of them. Instead the copies were collapsed into `ui/canvas/geometry_apply.py`. This is the same move D2.1 made when it built items through the loader's own `_deserialize_item_core` rather than writing a second item factory.

**Exactly what was consolidated, and what deliberately was not.** The authoritative list of what shares this path — and the two deliberate exceptions (`PolygonItem`'s vertex-list resize; `constraint_tool.circle_apply`, which is already rotation-correct because it rebuilds around the same local centre) — is the module docstring of `ui/canvas/geometry_apply.py`. It is stated **there only**: five paraphrases of it drifted into three inconsistent answers during review, which is the same failure this extraction exists to prevent.

**The copies had already drifted, and the drift was three live user-facing bugs.** The drag-release closures re-pin `transformOriginPoint` onto the new rect centre (the #218 fix, preserving the #219 serializer invariant `transformOriginPoint == rect().center()`); the properties-panel closures never did, and neither did `RectVertexEditMixin._move_corner_to`. So a **rotated** object resized by typing a number into the panel kept a pivot that was no longer its centre and lurched away. Measured before the fix: a `TREE` at scene (200, 200), rotated 30°, resized from radius 50 → 100 cm through the panel's own code, ended up centred at (263.4, 163.4) — **73.2 cm** of displacement, and it then *saves* that displaced position. At rotation 0 the drift is exactly 0.0, which is why it survived every test and every manual pass since #218. The canonical function adopts the drag path's (correct) behaviour, so the extraction fixes the panel as a side effect. Pinned by `tests/integration/test_geometry_apply_shared_path.py`, which was verified to fail with the re-pin removed (17 tests go red when the re-pin is removed; 10 when the guard was first written — re-measured, not carried).

**The second site was found by this story's senior review, not by the extraction.** `RectVertexEditMixin._move_corner_to` (vertex-edit mode, dragging a rectangle's corner) had the same omission and had escaped the first pass because its call site sits in `resize_handle.py` rather than in an item class. Measured on a 30° `RAISED_BED` before the fix: the rotation origin ended **640 cm** from the rect centre, and the serialised centre (`pos + rect.center()`) disagreed with the visual centre by **331 cm** — i.e. it saved displaced, the #219 failure mode, on a path a user reaches by double-clicking a rectangle. Fixed here and pinned parametrically over rotation. The lesson generalises past this ADR: an extraction that converts *most* call sites and then asserts completeness is worse than one that names its exceptions, because the next reader stops looking.

**The third site was found two review rounds later, by grepping the constructor.** `ResizeItemCommand` takes a *second* callable — each `partner_resizes` entry's apply function, which it runs on execute and undo alike — and the first pass enumerated only `apply_func`. The EQUAL-constraint partner appliers in `core/tools/constraint_tool.py` were therefore never converted, and carried the same rotation defect: they solved for a new `pos` as if the item were unrotated, so a size-linked **rotated** partner ended up **25.9 cm** adrift at 30° and **70.7 cm** at 90°. Now routed through `build_rect_resize(keep_center=True)`, which is what they were always trying to do. `circle_apply` beside them is deliberately *not* routed and was verified correct by measurement — it rebuilds the rect around the same local centre, so `_center`, `rect().center()` and `transformOriginPoint` stay coincident. Three sites, three review rounds, one lesson: **grep the constructor and enumerate every callable it accepts**, including the ones passed in a list.

**Anchor policy is a parameter, not a fork.** `create_object` and every read tool speak in **centres**, so `resize_object` preserves the object's scene centre for every type — the only rule an agent can reason about without knowing an item's internal anchor. The panel keeps its long-standing per-type behaviour (circles centre-preserving, rectangles/ellipses growing right/down from the local origin). Both are expressed as `keep_center=True|False` on one builder, and both resolve `pos` through `anchored_position()` — the solved form of Qt's transform extracted out of `resize_rect_item_keeping_anchor` so the mutating primitive (#218) and the undo-record builders cannot transcribe the same formula differently.

**Rotation sign: measured, then documented, then pinned.** Issue #267 was a docstring that stated a coordinate frame the code did not honour, and it sent agents the wrong way for a release. So the convention here was determined by probing a real item rather than read off Qt's documentation: a **positive angle rotates counter-clockwise** (an object whose long axis points east points north after `+90`). It is asserted in two places against a measured **corner position** before and after — never against the stored angle, which says nothing about which way the object turned. `rotate_object` is absolute by default (idempotent: calling it twice with 90 leaves the object at 90) with `relative=True` to accumulate; the result is normalised into `[0, 360)`.

**Refusals** extend D2.0's list rather than inventing one: constrained objects (via the new shared `_agent_require_unconstrained`, so `move_object`/`resize_object`/`rotate_object` cannot drift on whether they check at all), plus vertex-backed objects — a polygon or polyline has no width/height box, so `resize_object` refuses it **by name** and points at the vertex tools later delivered by US-D2.6, rather than silently no-opping. Resizability is decided by the item's actual shape (`is_resizable_rect_like`, a capability check) rather than by a type-name allowlist, because that is the question the apply function actually asks; the *message* names the type. Sanity bounds are D2.1's, reused verbatim including the plant-diameter cap that exists because a plant's footprint drives a quadratic `QImage` allocation.

**One undo step, always.** A bed resize or rotate re-decides only that bed's plants inside the same step (#443), and a move's reparent is likewise part of its own step since #635/#443. No `FILE_VERSION` change. See FR-AGENT-15.

## ADR-036 addendum: species assignment + explicit bed reparenting (US-D2.3, #327)

**Status**: Accepted (2026-08-18) | Adds `set_species` / `set_parent_bed` behind the same double gate.

**Both tools are third callers of helpers that already exist**, on the same "never a second definition" principle as US-D2.2. `set_species` delegates to `ui/plant_species_assignment.apply_species_to_item` — the helper issue #213 extracted so the plant-database panel and the Plants-menu species search behave identically — rather than constructing `ApplySpeciesCommand` itself. `set_parent_bed` uses `SetParentBedCommand` directly, which already owns the whole contract: child-id bookkeeping on both beds, a z refresh (`_refresh_z_after_relink`) on attach/detach — z is **derived** from the persisted per-object stacking order since #338, so no `zValue` snapshot/restore is needed either way — and `trigger_soil_mismatch_refresh` because parent-link mutations do not fire `QGraphicsScene.changed` (#173).

**The `apply_database_size` parameter is narrower than its name suggests, and the issue's premise about it was wrong.** #327 specified it as "default `False`, leaves the drawn footprint alone". Reading `apply_species_to_item` disproved that: the app *always* resizes the footprint to the species' `max_spread_cm` when assigning a species — silently — and only asks the user anything when a manual `spacing_radius_cm` override disagrees with the database, via a two-button dialog. Defaulting the agent to "don't resize" would therefore have made the agent behave differently from the GUI on the common path, which is exactly the divergence this package exists to prevent. So `apply_database_size` **defaults to `True` and is the agent's answer to that dialog**: `True` takes the database values and clears the override, `False` keeps the user's. Without a conflicting override the footprint adopts the database size either way. Both the tool docstring and the provider docstring say so in those terms.

**The D2.1 asymmetry, decided rather than left implicit.** `create_object` sizes a new plant from the *gallery defaults* (radius 100/50/30 cm for TREE/SHRUB/PERENNIAL); `set_species` sizes from `max_spread_cm`. That is kept, deliberately: `radius` is an explicit `create_object` parameter, and having `species` silently overrule it would make two arguments fight with no way for the caller to express which it meant. An agent that wants a database-sized new plant calls `create_object` and then `set_species` — two documented steps, not a gap. The GUI's own gallery drop is not that second copy: when the entry names a known species it sizes the footprint from `max_spread_cm` (FR-PLANT-15, #596), while `create_object` keeps the caller's explicit `radius`. The asymmetry is therefore agent-vs-GUI argument handling, not two sizing rules. Recorded here because #327 required the decision to be made either way and said silence was not acceptable.

**`set_species` is a geometry mutation, so it clears the geometry gate.** Assigning a species resizes the footprint to `max_spread_cm`, which makes it an arbitrary agent-driven resize — so it calls the same `_agent_require_unconstrained` check `resize_object` does. The first cut did not, and the senior review proved the consequence: an agent refused by `resize_object` on a constrained plant could obtain the identical resize by calling `set_species` on the same item one line later. A shared gate that three of four geometry-mutating tools honour is a perimeter with a door in it. Clearing a species (`species=None`) resizes nothing and is therefore not gated. Both D2.3 tools also refuse a **no-op**: linking a plant to the bed it is already in, or clearing a species that was never set — a success report plus a junk undo step for a state that did not change is exactly the kind of lie that makes an agent's model of the plan diverge from the plan.

**`set_parent_bed` deliberately does not require geometric containment.** The plant does not move; only the link changes. This is the one state `move_object` cannot reach — a plant already sitting inside a bed that was drawn around it, and therefore never linked — and the app's own properties-panel Link action does not require containment either. Refusing would make the tool useless for the exact case it exists for. The result carries `link_is_geometric` so an agent can see that the link and the geometry disagree and tell the user. (Since #443 it tests the SAME standing point the sun study and the 3D scene use — the plant's stable geometric centre, which no warning badge can move — so it agrees with the lift's containment half; it can still be `true` for a plant that stands on the ground because the parent is a trellis, an in-ground bed or hidden. The schema's field description says so. ADR-037 addendum "base stacking", decision 5 and "bed membership is reconciled by geometry".) A no-op (linking to the bed it is already in, or detaching an unlinked plant) is refused rather than silently succeeding, so an agent's model of the plan cannot quietly diverge from it.

**Plant-parent types follow §8.14 / ADR-017 exactly**, including the asymmetry that trips people up: `TRELLIS` is a plant parent but **not** a soil container, so a plant on a trellis has a parent yet no soil readings. `agent_api/edits.py` inlines the name set to stay Qt-free and `tests/unit/test_agent_api_edits.py` guards it against the real `PLANT_PARENT_TYPES`; a `HOUSE` target is refused by name, with the message listing what *would* work. `WriteResult` gains `species_key`, `link_is_geometric`, `width`/`height`/`radius` and `rotation_deg`, and its `action` literal gains the four new verbs — the `Literal` is itself the drift guard. One undo step each. No `FILE_VERSION` change. See FR-AGENT-16.

## ADR-036 addendum: low-level geometry escape hatches + permanent constraint refusal (US-D2.6, #330)

**Status**: Accepted (2026-09-25) | Completes D2 with `get_geometry`, absolute positioning, and polygon/polyline vertex writes behind the existing double gate.

**The stable geometry read comes from the live Qt item, not the serializer.** `get_object(raw=True)` exposes pre-transform storage and is deliberately allowed to change with `FILE_VERSION`; it is not a safe input/output contract for geometry edits. `get_geometry` therefore resolves the top-level live item on the Qt main thread and reports `center_x_cm`/`center_y_cm` from the same serialized-center resolver as `get_object`, while polygon and polyline vertices pass through `mapToScene()`. At 215° those live points and the raw stored points genuinely differ. The inverse direction (`set_vertex`) uses `mapFromScene`, except when the requested scene point is within `1e-9 cm` of the current mapped vertex: then it reuses the exact current local `QPointF`. A measured raw scene→local→scene round trip perturbs a rotated polyline by about `5.7e-14 cm`; invisible to a person, but enough to make an unchanged write look like a real mutation. The epsilon turns that into an exact no-op detection, not user-facing snapping: an unchanged `set_vertex` refuses with no command, no history entry, and no dirty state, consistent with `set_object_position` and the other no-op refusals. Moving a vertex and setting it back leaves the serialized object byte-identical.

**Absolute placement is a delta into the existing move orchestration, not a second move implementation.** `set_object_position` validates the requested centre, obtains the current centre through the read-layer resolver, computes `(target-current)`, and enters the same helper as `move_object`. That helper owns logical bed/container/trellis child propagation, the complete constraint preflight, `MoveItemsCommand` versus multi-item `AlignItemsCommand` selection, and plant bed-membership reconciliation. Consequently the documented move contract is inherited exactly: **one undo step, including when absolute placement moves a plant across a bed boundary** (the move command reconciles membership in the same step since #443). A no-op is refused, but constraint preflight happens first so a constrained object still receives the required constraint-named error.

**Vertex commands extend the D2.2 canonical-apply rule rather than bypassing it.** `MoveVertexCommand`, `AddVertexCommand`, and `DeleteVertexCommand` also take caller-supplied callbacks. `ui/canvas/geometry_apply.py` now owns `build_move_vertex_command`, `build_add_vertex_command`, and `build_delete_vertex_command`; interactive polygon/polyline commit callbacks and the Agent API call those same builders. The item-local `_move_vertex_to` / `_insert_vertex` / `_remove_vertex` methods remain the one low-level mutation protocol. Topology changes invoke a small hook after insertion/deletion; `PolygonItem` uses it to preserve the existing HOUSE→ROOF_RIDGE boundary reprojection through execute, undo, and redo. Qt-free `agent_api/edits.py` owns finite/reachable point checks, zero-based index semantics (append uses `index == vertex_count`), and minimum-count refusal before any Qt geometry is constructed. No accepted set/add/delete writes a closure in `application.py`.

**The constraint decision is (a): permanent refusal, made legible by the read side.** `CanvasView`'s solver is a live iterative, multi-item interaction. Emulating only part of it in a one-shot call would violate user intent; the verified cost/benefit did not justify a new solver API in this slice. Every geometry-changing agent tool therefore refuses before command execution, and the error names the deterministic first constraint type and UUID. `get_geometry` remains unauthenticated and succeeds on the same object, returning every referencing constraint with full anchors, target data, and visibility so the agent can explain the refusal to the user. `delete_object` remains the deliberate policy exception: it removes the object's constraints as part of the GUI-equivalent delete orchestration. This converts D2.0's temporary “solver deferred” wording into a final contract.

**Protection is asymmetric by capability, not by convenience.** Individual group members remain non-addressable for reads and writes; journal pins and locked-layer objects remain inspectable through `get_geometry` but every write refuses; duplicate live UUIDs fail closed rather than choosing an arbitrary Qt wrapper. Scene-point validation reuses `create_object`'s finite and one-canvas reachability contract; `get_geometry` and the vertex writer share `geometry_apply.is_vertex_editable`, and the deletion minimum comes from the item's own protocol, so a future vertex-backed item cannot be advertised as editable and then refused. A HOUSE's linked ridge is not a second command: the existing item-owned reprojection hook keeps it attached while the HOUSE vertex command remains the one undo entry.

**Explicitly deferred backlog**: arrays, boolean operations, trim/extend/fillet/chamfer, align, mirror, and group/ungroup. Each is a rich GUI operation whose agent-facing selection, result, and undo contract needs its own issue. Solver-backed constrained writes are a separate research/architecture task: prove the live solver can be called outside a drag before designing a tool that may move several objects in one call. None of these omissions is an accidental gap in D2.6.

**Alternatives considered**: *Run the solver for constrained writes* — deferred because a one-shot multi-object mutation has not been proved equivalent to the live drag choreography. *Remove constraints automatically* — rejected because silently discarding a user's design intent is worse than refusal. *Return raw serializer geometry* — rejected because pre-rotation points are not the live geometry an agent must feed back. *Give `application.py` private vertex closures* — rejected because D2.2 proved that callback copies drift; the GUI and agent now share the canonical builders.

**Consequences**: new `ui/canvas/geometry_inspect.py` (main-thread live geometry projection), new curated geometry models and D2.6 `WriteResult` fields/actions, expanded required `AgentProviders` fields, and shared vertex builders in `geometry_apply.py`. No dependency, user-visible app string, setting, `.ogp` field, or `FILE_VERSION` change. Tests: `tests/unit/test_agent_api_edits.py` (Qt-free bounds/index validation), `tests/integration/test_agent_api_geometry.py` (rotated live read and curve/constraint payload), `tests/integration/test_agent_api_writes.py` (real MCP absolute placement, byte-identical vertex round trip, one-step add/set/delete, auth and constraint refusals), and `tests/integration/test_agent_api_default_on.py` (child/reparent orchestration, group/journal/lock policy, HOUSE/ridge topology). Cross-refs: FR-AGENT-21, §8.19, §11.4.

**Addendum (US-D3.3 + US-D3.4 — four more `ProjectData` writes, and one refusal).**

Both stories write stored document state rather than scene state, joining D3.2's `set_succession_plan`. The gate is unchanged (ADR-036's double gate, one undo step each) and the validation-before-command discipline is what makes the refusal path trustworthy: a refused write must leave the stored state **and** the undo stack untouched, which is asserted per tool rather than assumed.

- **`record_soil_test` takes the Rapitest KIT scale, and lab ppm is refused by name.** The highest-risk input in the story. `SoilTestRecord` carries *both* scales — categorical `n_level`/`p_level`/`k_level` and optional `n_ppm`/`p_ppm`/`k_ppm` lab floats, plus a persisted `mode` discriminator — and an agent that helpfully converts a lab report and passes `40` would poison every downstream recommendation. The refusal is not a nicety: **nothing in `services/` reads the `*_ppm` fields.** `health_level`, `calculate_amendments` and the mismatch check all read the `*_level` fields, and no code converts between the scales (US-12.10c owns that). A record written from ppm alone would report UNKNOWN health, recommend nothing and find no mismatches while looking complete to the caller. So the tool refuses ppm, writes `mode="kit"`, and the error names the scale. *Considered and rejected for this package: accepting ppm* — it adds a field and no analysis, needs a second open-ended validation range, and would require the conversion US-12.10c has not built.
- **The ranges are per-nutrient, and that is the whole point.** N and P are `0–4`, **K is `1–4`** (the kit has no zero for potassium), and Ca/Mg/S are `0–2`. A single shared "is it in range" check would accept a potassium `0` the engine then reads as Deficient-but-measured rather than absent. The table lives in `agent_api/domain.py::RAPITEST_LEVEL_RANGES` and is drift-guarded.
- **The parameters are named after the model, not after the issue.** The issue proposed `nitrogen`/`phosphorus`/`potassium`; the tool takes `n_level`/`p_level`/`k_level` (and the secondaries the issue omitted entirely, which `calculate_amendments` does reason over via `_NUTRIENT_KINDS`). A parameter whose name states its scale is the cheapest guard against the failure this story is about. The commands are addressed **by keyword** through a Protocol for the same reason D2.1/D2.2 have one: six `int | None` parameters over six different ranges transpose silently.
- **One canonical mismatch path, extracted not copied.** `get_mismatched_plants` is now a projection of a new `get_mismatch_details`, which yields `(reason_code, display_text)` pairs. **Its signature and both in-app callers (`tasks_view`, `canvas_view`) are unchanged**, and a test pins the projection as behaviour-identical. The alternative — inferring a code from the finished sentence in the agent layer — would have been a second implementation of the judgement, which is how the Tasks tab and the planting calendar came to disagree in #227/#228.
- **Agent task-status writes are REFUSED, deliberately.** Dismissal and completion are a `task_status` mutation, not a scene edit, so D2's undo contract does not obviously cover them — and on inspection `ProjectManager.set_task_status` is **not a command**: it mutates in place, emits signals and calls `mark_dirty()`. There is no `SetTaskStatusCommand`. Allowing it would have made it **the first agent write a single Ctrl+Z cannot reverse**, breaking the contract this ADR states. So `edit_manual_task` / `delete_manual_task` refuse a generated task by name (it is derived state, rebuilt on every read, so editing it would be undone by the next call), and no agent tool mutates task status at all. The user does that in the Tasks tab. *Adding `SetTaskStatusCommand` is deliberately out of scope* — it touches the subsystem invariant 6 guards and `task_completions` scar tissue, and would grow the package into a third domain.
- **Hidden statuses match the Tasks tab exactly.** `get_tasks` hides `archived` **and** `dismissed` by default, because `ui/views/tasks_view.py` hides exactly those two. Hiding only `dismissed` — the first implementation — would have made the agent a third surface disagreeing with the other two about one shared store, which is the defect invariant 6 exists to prevent. `include_dismissed=True` reveals both.
- **`build_plan_state` grew a `today` parameter, defaulting to the wall clock.** Reproducibility was an acceptance criterion and the seam was in the wrong place: every generator and `classify_urgency` already read `PlanState.today`, and only `build_plan_state` called `date.today()` itself. One parameter; the GUI callers pass the plan's day (#859) and an agent passes its own reference day. Parsing and refusal of a malformed value stay in `application.py::_parse_agent_date`, the helper D3.2 introduced.

**Cross-refs:** ADR-034 (D3.3/D3.4 addenda — the localisation convention), §8.19, §8.14/ADR-017 (`is_bed_type` gates every soil read and write, so a TRELLIS is refused), issues #332, #333, §11.4.

## ADR-036 addendum: to be amended by ADR-084 (#811)

ADR-084 (epic #810) has decided to replace this ADR's "geometry tools permanently refuse
constrained objects" rule with "the agent may do what the GUI's own one-shot paths do",
for constrained objects and group members alike. Issue #825 implements it; until it
merges, the refusal described above stands.

## ADR-036 addendum: the gate moves into a registrar, and covers the file tools (#812)

**Where the gate lives.** The double gate is unchanged in substance, but it is no longer
written out in every handler. Each tool is declared once with
`@r.tool(effect=..., gate=..., toolset=...)` in a module under `agent_api/tools/`, and the
`Registrar` (`agent_api/registry.py`) enforces the gate: a `gate="write_token"` tool is
**registered only when `writes_enabled and write_token`**, and its handler is wrapped
(`functools.wraps`, so the SDK still builds the schema and description from the handler itself)
so that `_require_write_auth` runs first in every call, in the request's own task, before the
handler body and its `anyio.to_thread.run_sync` hop. `_presented_token`,
`_bearer_token_middleware` and `_require_write_auth` stay in `agent_api/server.py`, injected into
the registrar as a callable. The write tools are still declared inside an
`if r.writes_active:` block, which keeps their docstrings (published as descriptions) at their
old indentation; the registrar's own gate is what hides the four file tools, which were open tools
before.

**What it covers.** Since #812 the gated set includes `save_plan`, `export_pdf`, `export_dxf`
and `export_csv` (the owner's decision of 2026-11-09, ADR-084): they do not change the plan, but
they write, and overwrite, a file at a path the caller chooses. With writes off the server lists
27 tools; with writes on, 58. The effect of a tool (`read`, `plan_write`, `app_data`, `view`,
`file`, `network`) is recorded separately from its gate, because one does not decide the other.

**Unchanged.** Reads stay open under loopback trust; the gate is still per tool, not a server-wide
middleware; the token still arrives as `?token=` or `Authorization: Bearer`; the hand-written
`WRITE_TOOL_NAMES` in `tests/unit/test_agent_api_auth.py` (31 names) is still not derived from the
registry, so `test_gate_covers_every_write_tool` keeps proving the gate.

## ADR-036 addendum: constraints become agent-writable (#819)

The agent can now create, edit and remove constraints and lock positions
(`add_constraint`, `edit_constraint_value`, `remove_constraints`, `lock_object_position`,
`unlock_object_position`), behind the same double gate and each one undo step, through the
bodies the GUI's constraint tools run (ADR-084 addendum for #819). The geometry tools still
refuse a constrained object (`require_unconstrained`) until #825 lands.

## ADR-036 addendum: constrained objects and group members follow the GUI's rules (#825)

**Step 1, the hypothesis, written before building.** *Hypothesis:* the arrow-key nudge's
semantics give a correct one-step constrained move: move the named objects, hold them
still, solve the constraint graph's affected component and move whatever the solver
moves, all in one undo step. The same shape (change the object, hold it still, solve,
commit everything as one step) carries over to resize, rotation and the vertex writes,
because the rotation handle (#485) and the constraint tools (#819) already commit that way.
*Prediction for the GUI matrix:* the nudge and the Properties position fields move a
DISTANCE, VERTICAL or COINCIDENT partner by the same delta and leave every constraint
satisfied in one undo step; FIXED is skipped or refused; the rotation handle refuses
FIXED and an inter-object PARALLEL and carries a COINCIDENT partner; the Properties size
fields leave the solver's partner moves off the undo stack (the defect the issue names).
*Abandon criterion:* a path whose committed result leaves a constraint violated that held
before, or whose one undo does not restore the plan exactly, cannot be offered to an
agent; that tool keeps its refusal and the reason is recorded here.

**Step 2, the evidence.** `tests/integration/test_constrained_gui_matrix.py` drives the
unchanged GUI (8 constraint types x 4 paths, plus a 1 cm Shift-nudge) and pins what it did.
The predictions held, and the matrix found three more GUI defects the agent must not copy:
the nudge's propagation drops a deformable partner's vertex corrections (a polygon with two
constrained corners stays put and the constraint breaks); the nudge's solver treats a group
member's group-local `pos()` as a scene position, so a partner inside a turned group lands
off its constraint; and moving a group does not propagate its members' constraints. The
Properties size fields leave an EQUAL partner unresized (violated) and do not refuse a
FIXED object.

**Decision: the permanent refusal is reversed.** The D2.6 rule ("every geometry tool
refuses a constrained object", `_agent_require_unconstrained`) is withdrawn for the tools
whose operation now handles constraints: `move_object`, `set_object_position`,
`move_objects`, `resize_object`, `rotate_object`, `set_vertex`, `add_vertex`,
`delete_vertex` and `set_species` with a size change. The shim is removed;
`resolve.require_unconstrained` stays for the tools #825 does not name
(`set_curve_geometry`, `apply_online_species`, mirror, align, distribute,
`replace_species`, a group's own constraint on a turn). The shared body is
`ui/operations/constrained.py`:

- *What the GUI refuses, the tool refuses* (code, sentence naming the constraint and the
  way out): a FIXED object (`fixed`; `unlock_object_position`), a resize the handle's
  `_has_blocking_constraints` forbids (`blocked_by_constraint`; anything but HORIZONTAL,
  VERTICAL, PARALLEL, PERPENDICULAR, EQUAL), a turn of an object with an inter-object
  PARALLEL or PERPENDICULAR (`blocked_by_constraint`).
- *What the GUI allows is made as the GUI makes it, as ONE step.* The edited objects
  are changed and held still; the constraint component they belong to is solved with the
  committed solve (`CanvasView.constraint_solve`, `APPLY_TOLERANCE_CM` = 0.05 cm and 20
  iterations, the values `_compute_constraint_solve_moves` already used, not the live
  drag's 1.0 cm); the solver's moves, vertex moves included, ride in a
  `ConstraintFollowCommand` in the edit's own `CompoundCommand`. A resize carries its
  EQUAL partners as the handle does (`ResizeItemCommand(partner_resizes=...)`). Each
  result lists every object it changed with its old and new centre (`moved_objects`;
  `EditWriteResult`, `ObjectsMoveResult`, so other write tools' schemas are unchanged).
- *An edit that would leave a held constraint out of tolerance is refused with nothing
  changed* (`constraints_unsatisfiable` after the component solve, `constraint_broken`
  after a vertex write, which solves no partner, or when the edit rebuilds a linked roof
  ridge whose own constraint would break). One per-constraint measure,
  `constraint_presentation.constraint_residual`, covers every type: the solver's own
  residual for the positional types and SYMMETRY_*, the edge angles for
  PARALLEL/PERPENDICULAR, the compared dimensions for EQUAL, the stored target for FIXED;
  angles weigh 100 per unit (an ANGLE through the solver's residual, radians x 100
  since #1127; PARALLEL/PERPENDICULAR degrees x 100). It is taken before and after the trial,
  on the solve path and the three vertex paths alike, over the edit's constraint
  component and the constraints of every ridge linked to an object the edit changes. A
  constraint that held before (within `APPLY_TOLERANCE_CM`, or satisfied by the panel's
  test, so a relation a live drag left a fraction of a centimetre off still counts; the
  panel's test judges SYMMETRY too since #1126) must
  afterwards be within the larger of `APPLY_TOLERANCE_CM` and its residual before: a
  held relation may not get worse. The only allowance on top is the solver's noise floor
  (`SOLVER_NOISE_FLOOR_CM`, 1e-6 cm, the one correction the solve does not report),
  scaled by the angle measure to 1e-4. Nothing else is dropped: the solve-move
  computation takes its drop threshold as a parameter (`drop_below`); the GUI keeps
  0.01 cm, the agent's trial and commit pass 0. Why no wider margin: a per-axis drop of
  0.01 cm leaves a move up to about 0.014 cm out, and any margin in cm means a
  different, far stricter thing for the angle types. The global convergence of the
  solve is not a criterion either: it also counts pre-existing violations and pairs the
  edit holds still. A constraint already broken, or removed by the edit itself (a
  deleted vertex's), is not judged; the strict reading would refuse every edit of a
  plan with one red row, which the GUI does not.
- *A solve that did not converge: a known divergence from the GUI.* The GUI's solve
  commits no partner move from a solve that did not converge (#1127); the agent judges
  the component solve's moves by the residuals of the constraints that held instead, and
  applies them when every one still holds. Scenario: a plan already has one broken
  constraint in the component (a red row), so the global solve cannot converge. Dragging
  object A moves A alone, and its partner B, which a DISTANCE ties to A, stays where it
  was. `move_object(A)` moves A and B, since the DISTANCE that held still holds and the
  broken row is not judged. The vertex release corrections the agent's vertex writes
  share follow the GUI's rule (none from a non-converged solve).
- *The trial puts the plan back exactly.* The change and the solve are applied
  directly, measured, and undone; each undo runs on its own, so a failing one cannot
  skip the other. Then EVERY item's captured state (position, rect, polygon, polyline
  points, angle) and the constraint list (`ConstraintGraph.replace_from_list`) are
  written back, compared to 1e-9 cm. A ridge linked to an object the edit changes is
  written back last and its difference is not reported: rebuilding its owner re-derives
  it (ADR-046) on the edit and on the undo, so a hand-dragged end does not survive
  either. Any other difference means an undo did not restore what its execute changed:
  after the write-back, `RuntimeError` is raised (chained to an undo's own error, with
  every undo failure as a note). An error already leaving the trial propagates as
  itself, with the drift, or a restore that failed, added as a note. Only then does the
  one command run through the stack, so a refusal leaves the plan and BOTH stacks
  untouched (an `execute` and a roll-back would clear the redo stack). A vertex write's
  topology undo re-adds a dropped constraint at its place in the saved order
  (`capture_topology_state` records it), so the saved list is unchanged, for the GUI's
  undo of Delete Vertex too.
- *A species' resize undoes exactly.* `ApplySpeciesCommand` resizes a plant with
  `set_radius_centered`, which stores the circle in its centred form (rect at the
  origin, the centre in `pos()`); its undo used to leave that form behind, so a plant
  drawn with its rect away from its origin (as the circle tool draws one) looked the
  same after an undo but was stored differently. The trial's exact restore found that
  and failed `set_species` on every fresh constrained plant. The builder
  (`build_species_command`) now hands the command the footprint's exact geometry and
  the canonical apply function, and undo writes it back. This is a GUI fix too: the
  Plant Details panel's species assignment undoes to the exact stored pose.
- *What the trial cannot see is refused.* A constraint whose anchor names an object the
  solver does not place (a missing object; an arc or a bezier curve takes only a lock,
  alone in its component) is refused up front (`constraint_unverifiable`): neither the
  solve nor the panel's test could keep or read it. An object locked in place that the
  edit would change (an EQUAL partner a resize carries) is refused (`fixed`): a FIXED
  always reads as satisfied, so the pose of every locked object is compared instead.
  SYMMETRY_HORIZONTAL/VERTICAL are measured by `constraint_residual` like every other
  type.
- *The vertex writes follow the GUI's vertex editing, not the component solve*
  (equivalence tests, `test_constrained_vertex_equivalence.py`, added after the first
  review). The GUI's vertex drag projects the cursor onto what the constraints allow
  with every other object held still (`CanvasScene.project_vertex_drag`), and its
  release applies the solver's vertex corrections only
  (`apply_vertex_release_corrections`, now shared); inserting and deleting a vertex
  renumber the anchors (a deleted anchor's constraint is dropped) and solve nothing.
  So a constraint partner never follows a vertex in the GUI. `set_vertex` therefore
  refuses a point the projection would move (`vertex_not_feasible`, naming the
  nearest allowed point) instead of bending it, applies and records the release
  corrections, and the three vertex writes refuse a result that would break a
  constraint that held. The first implementation, which held the shape and let
  partners follow, was a real difference and was replaced.
- *A plant with its own constraints is not carried by its bed*, as the nudge and the drag
  leave it (`bed_child_has_constraints`); before #825 the agent refused the whole move.
- *A constraint that reaches into a group is refused* (`constrained_group_member`): the
  solver places objects by `pos()`, which for a member is in its group's frame.

**Evidence and equivalence.** `tests/integration/test_constrained_agent_tools.py` runs each
tool over the matrix's cases and compares it with the GUI row: the moves end where the
nudge ends (to 0.05 cm), the rotation where the handle's ends (the handle's drag is a
mouse gesture of about 30.3 degrees, so its partner is compared to 2 cm), a resize sizes
the EQUAL partner as the handle does (the tool keeps the centre, the handle its opposite
edge, so sizes are compared, not positions); every refusal is parametrised over the tools
and asserts the plan, the constraints and both stack depths, with a turned start where a
frame defect would scale. The deformable partner the nudge drops follows the agent's move.

**GUI fixes the investigation confirmed** (each its own commit and test): the Properties
size fields' solve now joins the resize's undo step (`register_live_edit_with_solve`,
#825 step 4; the matrix row flips); an ANGLE's third anchor blocks a resize
(`blocking_scale_constraints`); a resize of a group member, and a species' footprint
resize of a member plant (`CircleItem.set_radius_centered`), are anchored in the
group's frame (both mapped the anchor to the scene while `pos()` is parent-local,
PF-CAN-81).

**Remaining limits** (GUI behaviour unchanged, documented, not copied by the agent): the
nudge and the Properties position fields still solve at the live 1.0 cm tolerance and drop
a deformable partner's vertex corrections; the nudge moves a partner inside a turned group
in the wrong frame and does not propagate a moved group's member constraints; the
Properties size fields do not resize an EQUAL partner and do not refuse a FIXED object.
`set_species` refuses a plant with an EQUAL constraint when the species resizes it (the
species command carries no partner resize; `resize_object` does). The GUI's own species
assignment (`PlantDatabasePanel._apply_species_to_item`) ignores constraints: it resizes
the plant and leaves an EQUAL partner as it was, breaking the EQUAL, a GUI defect pinned
by `test_set_species_with_an_equal_partner`. A vertex drag's release applies a deformable
PARTNER's vertex corrections but records only the dragged shape's (read in
`_enforce_after_vertex_drag`, not reproduced by a test); the agent records all of them. `set_curve_geometry`
keeps its refusal (#825 does not name it). No exemption was needed: every tool the issue
names could be made correct.

**Group members (part 2).** The drill-down's list (ADR-075, FR-DRILL-02) is the rule per
operation, through `resolve_item(..., allow_group_member=True)` where it applies:
`move_object`, `set_object_position`, `resize_object`, `rotate_object`, `set_species`,
`set_object_properties` and `set_plant_details` accept a member, which stays in its
group, as one undo step; `get_object` (the member's record found in its group, its
centre and turn mapped to the scene in Qt's order; its bounding box and
`outside_canvas` still come from the group-local record), `get_geometry`,
`list_object_properties` and `get_plant_details` read one. The vertex writes still refuse
a member: the drill-down offers no vertex editing (a group child's double-click and
context menu go to its group). Refused, as
in the GUI: a member whose own id or any grouped ancestor's takes part in a constraint
(`constrained_in_group_frame`, the rule `drill_down_movement_reason` now shares), a member
of a scaled or sheared group (a pose the plan cannot save), and every other write
(`delete_object`, `set_object_layer`, `change_object_type`, the vertex writes, ...).

**Review round 1 of #825 (corrections).** Besides the residual rule above: a group
member's angle is the PLAN's angle in `rotate_object` (absolute and relative, and its
`rotation_deg`), `get_geometry` and `get_object` (the member's own angle plus its groups'
turns, `group_frame_turn`); the stored angle stays the member's own. `get_object` decides a
member's `outside_canvas` on its scene-frame box. The release corrections of a vertex
edit record every vertex that changed at all (a PARALLEL re-alignment can be smaller than
the former 0.01 cm threshold and survived an undo) and restore every vertex if they raise
(both also for the GUI's drag). `moved_objects` reports a moved object's new centre from
its scene displacement instead of serializing it twice.

**Review round 2 of #825.** The trial's write-back and its error handling as described
above; member angles are reported in [0, 360) by `get_geometry` and `get_object`, and a
member's stored (group-local) angle follows the #1022 rule (a sub-tolerance turn is
stored as 0). Pinned by `test_a_constrained_house_with_a_hand_moved_ridge_turns_as_in_the_gui`
(which raised before the fix), `test_a_trial_that_does_not_restore_fails_loudly` (the plan
left behind is the snapshot) and `test_an_error_in_the_trial_is_not_masked_by_the_restore_check`.

## ADR-036 addendum: constraints on group members refused everywhere (#1145)

Option 1 of #1145 is adopted: geometric constraints cannot attach to a member of a group
(including nested groups) through either the agent (`add_constraint`) or the GUI
(`CanvasView.apply_constraint` / `commit_plan`). Both paths share `_uses_group_member`
at `commit_plan`. The agent anchor preflight in `resolve_anchor` also checks membership.
Explicit constraint creation refuses with `OperationRefused("group_member", ...)` and
leaves the graph and undo stack untouched. The GUI reports a translated status message.
Automatic drawing constraints use the same `is_group_member` predicate. A snap to a
group member places the vertex and skips the constraint. Pinned in
`tests/unit/test_constraint_operations.py` and `tests/integration/test_auto_constraint_emit.py`.

**Addendum (#1190, #1191 — one kit scale, and the stored mode decides).** The per-nutrient range above no longer treats potassium as the exception: the printed Rapitest chart gives N, P and K the same Depleted / Deficient / Adequate / Surplus-or-Sufficient columns, so `RAPITEST_LEVEL_RANGES` is now `models.soil_test.KIT_LEVEL_SCALES` (N, P, K `0–4`; Ca/Mg/S `0–2`), the one table the Soil Test dialog's combos and the trend sparkline bounds read too. Widening K is backward compatible: stored `1–4` values stay valid and the engine already reads `0` as Depleted. `edit_soil_test` refuses a record whose stored mode is `lab` or that carries any `*_ppm` reading (a pre-fix hybrid is never silently stripped; `SoilTestRecord.from_dict` infers a mode once, for a record with no `mode` key), and its kit replacement stores no ppm, as the dialog's kit save does. Records a pre-fix save already stored as `mode="lab"` stay laboratory records; there is no migration.
