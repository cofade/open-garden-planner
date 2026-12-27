---
id: ADR-084
title: "Agent parity: every user action is one operation, reachable as an MCP tool"
status: "Accepted and shipped in [v1.43.5](https://github.com/cofade/open-garden-planner/releases/tag/v1.43.5) after owner acceptance (2026-11-29; issue #811, epic #810, PR #1065). Issues #812 to #816 implement it and shipped in [v1.45.0](https://github.com/cofade/open-garden-planner/releases/tag/v1.45.0) (PR #1122), and #817 to #820 and #832 in [v1.46.0](https://github.com/cofade/open-garden-planner/releases/tag/v1.46.0) (PR #1136; see their addenda), and #821 to #823, #833 and #834 in [v1.47.0](https://github.com/cofade/open-garden-planner/releases/tag/v1.47.0) (PR #1142; see their addenda), and #824, #825 and #835 in [v1.48.0](https://github.com/cofade/open-garden-planner/releases/tag/v1.48.0) (PR #1149; see their addenda); the #826 close-out shipped in v1.55.15 (PR #1302; see the final addendum); the mixed-selection background-image follow-up (#1188) shipped in [v1.53.1](https://github.com/cofade/open-garden-planner/releases/tag/v1.53.1) (PR #1200)."
refs: ["#810", "#811"]
---

# ADR-084: Agent parity: every user action is one operation, reachable as an MCP tool

**Status**: Accepted and shipped in [v1.43.5](https://github.com/cofade/open-garden-planner/releases/tag/v1.43.5) after owner acceptance (2026-11-29; issue #811, epic #810, PR #1065). Issues #812 to #816 implement it and shipped in [v1.45.0](https://github.com/cofade/open-garden-planner/releases/tag/v1.45.0) (PR #1122), and #817 to #820 and #832 in [v1.46.0](https://github.com/cofade/open-garden-planner/releases/tag/v1.46.0) (PR #1136; see their addenda), and #821 to #823, #833 and #834 in [v1.47.0](https://github.com/cofade/open-garden-planner/releases/tag/v1.47.0) (PR #1142; see their addenda), and #824, #825 and #835 in [v1.48.0](https://github.com/cofade/open-garden-planner/releases/tag/v1.48.0) (PR #1149; see their addenda); the #826 close-out shipped in v1.55.15 (PR #1302; see the final addendum); the mixed-selection background-image follow-up (#1188) shipped in [v1.53.1](https://github.com/cofade/open-garden-planner/releases/tag/v1.53.1) (PR #1200).

**Context**: The Agent API (ADR-033, ADR-034, ADR-036) is a local MCP server through which an
AI assistant ("agent") reads and edits the plan open in the app. On 2026-11-09 it had 58 tools
(31 without the write token), 7 resources and 6 prompts. They cover about a third of what the
GUI can do. Object properties, group/align/distribute, copy and arrays, the CAD edits,
constraints, garden records, task status, location, canvas size, guides, imports, most exports,
the app-wide libraries, settings and all of view control have no tool.

Two structural facts explain the gap:

- **The app has no single place that user actions pass through.** Counted on 2026-11-09: the logic sits in about 130
  handler methods of the main window (`app/application.py`), in the canvas view, in each item's
  context menu and in dialogs: 117 menu actions, about 200 context-menu entries, about 470
  widget connections, and 67 command classes constructed at about 198 places.
- **The Agent API is a second, parallel controller.** Each tool is wired by hand in five places
  (the tool in `agent_api/server.py`, a field on `AgentProviders`, a method in
  `app/agent_host.py`, the wiring, the stubs), and often re-implements what the GUI does instead
  of calling it. Nothing connects a GUI feature to its tool, so a new feature ships without one
  and nobody notices.

The owner wants agents to have full agency in the app, permanently, and wants mechanical
checks rather than reviewer memory to keep it that way.

**Decision**:

| Topic | Decision |
|---|---|
| Parity | An agent must reach the **same outcome with the same undo granularity** as a user. It does not imitate gestures: it passes ids and values where a user drags or picks. |
| Operations layer | Every user action is an **operation**: one plain function that receives ids and values, performs the change as exactly one undo step, and returns a result. It never reads the current selection and never opens a window. The registry of operations is the Qt-free module `core/operations.py`. The bodies live in `ui/operations/<domain>.py`: they need the scene, so they cannot be in `agent_api` (which may not import `ui`), and GUI code must call them, so they cannot be in `app`. A GUI handler collects input from the selection or a dialog and calls the operation; an MCP tool checks its input and calls the same operation. Because `agent_api` may not import `ui`, a tool reaches the operation by its id in the `core/operations.py` registry, and `app/agent_host.py`, shrunk to a dispatcher, runs the registered body on the main thread. Issue #813 builds this path once; no tool gets a private route. |
| Tool metadata | Every tool has two separate fields: **`effect`** (read / plan write / app data / view / file / network) and **`gate`** (open / write token). They are separate because the effect does not determine the gate: today some tools write files without the token. Every tool also carries MCP `ToolAnnotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`), so a client can ask the user before a risky call. `tests/unit/test_agent_api_sdk_contract.py` pins that the installed SDK accepts them. |
| Naming | `verb_noun`. A plural noun means the tool takes `item_ids` and is still one undo step. `set_...` tools are idempotent (superseded by the #812 addendum below: idempotency is declared per tool, not read off the name). Parameters are flat and optional; no `oneOf` unions. |
| Tool budget | **No fixed number: the toolset is the unit** (amended by the owner on 2026-12-02; TD-046 closed). A client loads only the toolsets it needs (`?toolsets=core,garden`), and with writes off it sees only the read surface. The earlier 'about 110 tools' budget is superseded. One table-driven tool (`set_object_properties`, `set_app_setting`, `set_view_state`) is preferred over many near-identical ones; elsewhere one tool per shape of parameters. |
| Toolsets | Tools belong to named groups: **core, cad, garden, library, files, view, settings** (names confirmed by the owner, 2026-11-09). A client may ask for a subset in its connect URL; the default is all tools. This is a convenience for small clients, **not a security boundary**. |
| Gates | Seven gates, each a test in the required "Test" check, each with a test proving it fails on a planted violation. **G1**: commands are constructed and pushed onto the undo stack only inside `ui/operations/`; old sites are counted and the count may only go down. **G2**: the same for changes that bypass the undo stack (`ProjectManager` setters, `mark_dirty`, writes to app-wide libraries and to settings). **G3**: the generic property command (`ChangePropertyCommand`) is constructed in one module only, the property table's applicator (a path rule since #816; see that addendum). **G4**: every operation has an MCP tool or a listed exemption; every tool's operation exists; unused exemptions fail. **G5**: every tool has a scenario run through a real MCP client; for writes the harness checks one undo step, that undo restores the plan, that redo re-applies it, and which commands really ran. **G6**: operations never reference dialogs or message boxes. **G7**: new menu entries, buttons, widget connections and key handlers declare the operation they trigger, or state that they are view-only and why; old undeclared sites are counted and the count may only go down. |
| Limits of the gates | G1 to G6 anchor on where data **changes**, a small countable set of places, so they catch the ordinary mistake of shipping a data change without a tool. They **catch mistakes, not deliberate evasion**: the scan reads names, not types, and its known holes are listed in §8.38. An action that only changes the view (zoom, an overlay, the 3D camera) has no such chokepoint: **G7 only forces a declaration, it cannot prove the declaration true.** |
| Exemptions | An action that deliberately has no tool needs an entry with a category from a **closed list** and a written reason. CI fails when the list grows unless the pull request carries the GitHub label **`agent-parity-exemption`**, which only the owner applies; agents never apply it. The label is a visible barrier, not a lock: what counts is that the owner merges by hand. |
| Never exposed | No tool may read or change the Agent API's own settings (enabled, port, allow writes, token) or any stored API key. An agent must never be able to give itself access. |
| Compatibility | Existing tools keep their names, parameters, defaults, return types and description texts. Multi-object variants are new tools with plural names. The golden surface snapshot `tests/data/agent_api_surface.json` (written by `scripts/snapshot_agent_surface.py`, checked by `tests/unit/test_agent_api_surface.py`) lists every tool, resource and prompt as it goes on the wire, plus the server name and instructions, in three configurations (writes off; writes on with the token; writes switched on without a token, a `build_server` guard the app itself never reaches because it regenerates an empty token), so every change to that listing is visible in a pull request. It does not cover behaviour (what a call does, the per-call token check, transport security) or the initialize result; tool tests own those. It is valid for the toolchain it records (Python minor version, `mcp`, `pydantic`): Python 3.13 and later strip docstring indentation, which changes every multi-line description, so when the surface differs under a different toolchain the check says the difference may be the toolchain's instead of printing a diff; an identical surface passes whatever the toolchain. A regeneration caused only by a toolchain move (a lock refresh, a new CI Python) is allowed when the pull request says so, and is never combined with a source change to the surface. The one exception is the next row. |
| File-writing tools | **Owner's decision, 2026-11-09: yes.** `save_plan`, `export_pdf`, `export_dxf` and `export_csv` move behind the write token. Reason: without the token, any local program can make the app overwrite a file at a path of its choosing. Consequence, stated plainly: **a client connected without the token can no longer save or export.** This is the epic's one deliberate breaking change. Issue #812 implements it; until then the snapshot records the four tools as open. (Superseded: done in #812, see the #812 addendum; the snapshot now records them on the write surface.) |
| Delete with constraints | **Owner's decision, 2026-11-09: yes.** Deleting an object that has constraints becomes **one undo step**, in the GUI and for agents. Today it is one step per constraint plus one for the delete, while `delete_object`'s description already promises "one undoable step". Issue #813 implements it. |
| Non-undoable operations | Session state (zoom, selection, theme) and app-wide data (seed inventory, plant lists) are not on the plan's undo stack. Their operations are declared non-undoable in the registry, and their tool descriptions say so. **This amends architecture-contract invariant 13** ("one agent operation = one undoable command"): it holds for plan writes; a declared non-undoable operation changes no plan data. |
| GUI writes without undo | Plan data that the GUI changes today without an undo step (task status, garden location, canvas size, guides, crop rotation, find-and-replace of species, the background image) becomes undoable, for the user and the agent alike. |
| Constrained objects | ADR-036's rule "geometry tools permanently refuse constrained objects" will be replaced by "the agent may do what the GUI's own one-shot paths do", and members of a group follow the GUI's rules too. Issue #825 implements it; until then ADR-036 stands. |
| Interim rule | Until gates G1 to G7 exist (issues #814 and #815), the rule is enforced by review: `CLAUDE.md` and `AGENTS.md` carry a MUST block, and the `senior-reviewer` definitions (`.claude/agents/senior-reviewer.md`, `.codex/agents/senior-reviewer.toml`) rank a new user-facing action without an MCP tool as P0. |

The three questions put to the owner were answered on 2026-11-09 and are decisions, not open
points: (1) the four file-writing tools move behind the write token: **yes**; (2) deleting an
object that has constraints becomes a single undo step in the GUI and the agent tool: **yes**;
(3) the tool budget of about 110 and the toolset names are confirmed: **yes**.

**Alternatives considered**:

- **(a) Keep the hand-wired structure and add tools one by one.** Rejected. Each tool is wired
  in five places and usually re-implements the GUI's logic, which is the parallel-path failure
  this repository keeps paying for. Nothing would stop the next feature shipping without a tool.
- **(b) One central GUI action registry that every menu entry and button must go through.**
  Rejected: about 800 sites (menu actions, context-menu entries, widget connections) would have
  to migrate for no change in behaviour, and the registry would still not say where data
  changes.
- **(c) A ledger keyed on GUI gestures as the main gate.** Rejected: gestures are unbounded and
  their keys are unstable (a menu text, an object name, a connection site all move). The gates
  anchor on where data changes instead; gestures get only the weaker G7 declaration.

**Consequences**:

- Every later issue of epic #810 builds on this record; a child issue that contradicts it
  changes this ADR first.
- The snapshot test fails on any change to a tool, resource, prompt or the server instructions.
  An intended change is made with `--update` and shows up as a reviewable diff of
  `tests/data/agent_api_surface.json`.
- Clients that connect without the token lose save and export once #812 lands. (Superseded: #812 has landed, so they have; see the #812 addendum.)
- Invariant 13 of the architecture contract gains the non-undoable-operation clause above.
- Gates G1, G2 and G7 start from committed baselines of old sites; the epic is done only when
  each count is zero (only listed live-preview exceptions remain).

## ADR-084 addendum: the tool registrar and the tool metadata (#812)

Issue #812 implements the "Tool metadata" row and the "File-writing tools" decision.

- **Structure.** `agent_api/server.py` defines no tool, resource or prompt. Each domain is a
  module under `agent_api/tools/` (`plan`, `objects`, `geometry`, `layers`, `history`,
  `garden`, `files`, `render`, `resources`, `prompts`) with `register(r, providers)`, called by
  `build_server()` in that fixed order through the Qt-free `Registrar`
  (`agent_api/registry.py`). The order clients see in `list_tools` follows the modules (each
  module's reads, then its writes) instead of the old "all reads, then all writes". The golden
  snapshot keeps its entries sorted by name and, since the review of #812, also records that
  listing order per configuration (`tool_order`), so a reordering is a visible change too.
  The order changed on purpose in #812: before it, with writes on, `list_tools` gave all
  reads and then all writes, and from #812 on it is grouped by tool module; `tool_order` in
  the snapshot pins the new order from now on.
- **One decorator, three required fields.** `@r.tool(effect=..., gate=..., toolset=...)`
  rather than separate read and write decorators: the gate is then stated, not implied, and the
  same three words reach the operation registry of #813. A tool that changes something also
  states `additive=` and `idempotent=` (both required there, both refused on a read).
- **Annotations, all four hints stated.** `readOnlyHint` = `effect == "read"`;
  `destructiveHint` = a changing tool that is not `additive`; `idempotentHint` = a read or a
  tool declared `idempotent`; `openWorldHint` = `effect == "network"`. Absent hints would read
  as "destructive" and "open world" (the MCP defaults), so every tool states every hint.
- **Additive, declared per tool (review of #812).** The MCP specification reads
  `destructiveHint: false` as "performs only additive updates", so a first version that marked
  only deletes, replacements and file writes destructive told clients that `move_object`,
  `undo` or `rename_layer` only add. Now every changing tool is destructive unless it truly
  only adds: `create_object`, `add_manual_task` and `record_soil_test` (it appends a record to
  the history). Checked and not additive: `add_vertex` (on a bed the same undo step re-decides
  which plants the reshaped bed holds, so it can unlink one), `create_layer` (it also switches
  the active layer, the same session state `set_active_layer` overwrites), `undo`/`redo`
  (each reverses or re-applies an arbitrary change). The issue's list of five destructive
  tools is a subset.
- **Idempotent, declared per tool; this supersedes the "Naming" row's "`set_...` tools are
  idempotent".** Rule: a second call with the same arguments, right after the first, leaves
  the plan, the files, the app data and the session view state as the first call left them; a
  refused repeat ("already on that layer", "unknown id") counts as no change, and the undo
  history's depth is not part of that state. The hint is per tool, so a tool that accumulates
  for some arguments is not idempotent. Idempotent: the three exports (the same
  file at the same path; only an embedded save or creation time may differ),
  `edit_manual_task`, `delete_manual_task`, `set_species`,
  `set_parent_bed`, `resize_object`, `set_vertex`, `set_object_layer`, `rename_layer`,
  `delete_layer`, `set_active_layer`, `set_layer_property`, `reorder_layers` (#813; the
  same order again is refused as `unchanged`), `set_object_position`, `delete_object`. Not idempotent: `move_object`, `rotate_object` (`relative=True`),
  `arrange_object` (`bring_forward`), `add_vertex`, `delete_vertex` (the index then names the
  next vertex), the three additive tools, `create_layer`, `undo`, `redo`, `save_plan` (a
  relative path resolves against the open file and the save moves the open file, so the
  repeat aims elsewhere), `new_plan` (a fresh plan gets fresh layer ids), `open_plan` (a
  file without layers gets fresh default layers and a duplicate item id is re-minted on every
  load) and `set_succession_plan` (each write gives the slots fresh ids).
  When in doubt the answer is no: a wrong "idempotent" invites a client to retry blindly.
  Pinned by hand-written sets in `tests/unit/test_agent_api_registry.py` and by
  `tests/integration/test_agent_api_idempotent_hints.py`, which calls each idempotent layer
  tool, `set_object_position` and `delete_object` twice through a real client.
- **Effects and toolsets of today's tools.** Reads are `read`; plan edits, `undo`/`redo`,
  `new_plan` and `open_plan` are `plan_write`; `set_active_layer` is `view` (session state, no
  undo step); the four file tools are `file`. Toolsets: plan, object, layer and history tools
  `core`; `get_geometry`, resize, rotate and vertex tools `cad`; companion, succession, task,
  soil, species and parent-bed tools `garden`; save, exports, `new_plan`, `open_plan` `files`;
  the two renders `view`. `library` and `settings` have no tool yet.
- **File tools behind the token.** Done as decided; with writes off the server lists 27 tools,
  with writes on 58. They keep their pre-#812 indentation (outside the `if r.writes_active:`
  block) so their descriptions stay byte-identical, and the registrar's own gate hides them.
- **Toolset filter.** `?toolsets=core,garden` in the connect URL narrows `list_tools`
  (`AgentMCP.list_tools`, the middleware's second `ContextVar`); no parameter lists every
  tool, unknown names are ignored, no known name lists every tool. It is a visibility filter,
  as the "Toolsets" row says: an unlisted tool can still be called and the token check is
  unchanged. The SDK looks a called tool up in the last listing, so a call to an unlisted tool
  skips the SDK's own JSON-schema check of the result (and logs a warning); the arguments
  are only ever checked by FastMCP's own validation, which still runs. The tool cache is one
  per server, so a filtered client's listing narrows it for everyone, and an unfiltered
  client's call stays checked only because a cache miss re-lists in its own context (PF-API-25).
  Overriding `list_tools` (public API) was chosen over rewriting the SDK's private list
  handler, which would have kept that check at the cost of depending on SDK internals.


## ADR-084 addendum: the operations layer and the dispatcher (#813)

Issue #813 implements the "Operations layer" row. Decisions taken on the way:

- **Registry.** `core/operations.py` (Qt-free): `OperationSpec(name, domain, effect, gate, fn,
  undo, reason, timeout_s, waits_for_sun_map, retry_codes)`, the `OPERATIONS` registry filled
  by `@operation`, a duplicate name refused, and `OperationRefused(code, message)`, a
  `ValueError` whose text is the agent's English sentence, so every existing refusal test and
  wire text holds. A read defaults to `not_undoable` ("A read changes nothing."); `undo`/`redo`,
  `set_active_layer` and the six file operations are declared `not_undoable` with their reasons.
  `effect` and `gate` reuse the registrar's words; a test pins the two sets equal instead of
  `core` importing `agent_api`.
- **The Agent API's Qt-free and service modules moved below it.** The bodies need far more of
  `agent_api` than the validators: the wire schema, the snapshot queries, the history read, the
  garden curation, the exports and the canvas render. `ui` may not import `agent_api`, so
  `schema`, `mapping`, `queries`, `history`, `creates`, `edits` moved to `core/agent/` and
  `domain`, `exports`, `render` to `services/agent/`, unchanged. Each old module is a shim that
  replaces itself in `sys.modules` with the moved one (the ADR-068 `app/settings.py` pattern),
  so imports, monkeypatch targets and class identity hold and the golden snapshot did not move.
  An alternative, handing the bodies agent helpers through the context, was rejected: it is a
  service locator that dodges the layer rule.
- **Dispatch by name, adapter kept.** Handlers call `providers.call(name, **params)`, with
  named arguments only (review of #813: a first version bound positional arguments by order,
  which could swap two values of one type, such as `export_csv(kind, file_path)` or
  `get_succession_plan(bed_id, year, today)`). `OperationSpec.bind` refuses a positional
  argument and an unknown name before anything runs, and an AST test checks every
  `providers.call` in `agent_api/tools/` against its operation's parameters.
  `AgentProviders.operations` holds the app's `OperationDispatcher`; only that class routes a
  call, so bundles built field by field (`dict.fromkeys(fields, stub)` in tests and
  `--selftest`) keep answering from their own fields, now called with the same named
  arguments. An operation added after #813 (from `reorder_layers` on) has no provider field
  and no `AgentHost` shim; #826 removes the adapter.
- **Waits on the spec.** `render` and `export_pdf` say `waits_for_sun_map=True` (the dispatcher
  runs them through `SunExportGate.run_worker`); `render_3d` says `timeout_s=30.0,
  retry_codes={"warming_up"}`.
- **Context.** `OpContext` reads each object from the app on access (the app builds it before its
  canvas; the 3D workspace appears later; stand-in hosts carry only what a test needs). It never
  holds `scene.constraint_graph`. The app hands the same context to `CanvasView.op_context`.
- **De-duplication.** Delete: `objects.delete_items` is the body of both the Delete key and
  `delete_object`; the bed question stays in the view and arrives as `delete_contained_plants`
  (also a parameter of the `delete_object` operation, default "Keep plants"). As decided, a
  delete with constraints is now ONE undo step; the compound is named after the delete, so
  `delete_object`'s `undo_description` text is unchanged. Move: the drag (live and release), the
  nudge and the agent's moves share `contained_plants`, `bed_link_change`/`bed_link_command` and
  `move_command`; each real difference (delta frame, uniform move, whether a constrained child is
  skipped or makes the agent refuse) is a parameter. The agent's refusal rules stay agent-only.
- **Behaviour that changed on the way, stated plainly.** The agent's move now leaves out a
  plant that a Qt ancestor already carries (`objects.contained_plants`, shared with the drag
  and the nudge), so a linked plant that the moved item's Qt subtree already carries is not
  moved a second time (#1001's rule, now on the agent's path too). The GUI's
  Delete now removes the constraints of every member of the deleted subtrees that has an
  `item_id` (it walks `selection_tree`), not only those of the top-level items.
- **Refusal codes are opt-in.** `OperationRefused(code, message)` exists, but most bodies
  still raise a plain `ValueError` (codes today: the layer operations, the property table's
  `PropertyRefused` of #816, and `render_3d`'s `warming_up`, which is a `CaptureRefused` with a
  `code`, not an `OperationRefused`); each domain issue of the epic converts its own bodies. Until then the GUI cannot map those refusals to
  a translated text.
- **A known parity gap.** The `delete_object` operation takes `delete_contained_plants`
  (default "Keep plants"), but the tool does not expose it, so an agent cannot delete a bed
  together with its plants in one step. #817 owns it (`delete_objects` with
  `contained_plants`); G4 allows an optional parameter a tool leaves out (#814 addendum), so
  the gap is listed, not exempted. The tool's published surface stays unchanged until then.
- **Note: who owns the context.** The one `OpContext` lives on `AgentHost` today
  (`AgentHost.op_context`, handed to `CanvasView.op_context`). It belongs to
  `GardenPlannerApp`, the object it reads from; #826 moves it there when it removes the
  `AgentHost` shims.
- **The spec's waits do not combine.** `OperationSpec` refuses `waits_for_sun_map` together
  with `retry_codes` or a non-default `timeout_s`: the sun-map gate keeps its own wait, so
  those fields would be ignored without a word.
- **`reorder_layers`.** The worked example: complete order bottom to top, as the issue
  specified (the description says `list_layers` lists top first); a new `LayerOrderResult`
  return model, because a new `WriteResult.action` value would have changed every write tool's
  published output schema.
- **Every tool runs through an operation.** `list_creatable_types` reads a static, Qt-free
  table (`core.agent.creates.list_creatable_types`); its read operation lives in
  `ui/operations/objects.py` and costs one thread hop. A hand-built bundle has no field for it
  and gets none (an operation added after #813 has no field): `AgentProviders.call` answers a
  name without a field from `providers.STATIC_READS`, a one-entry table of Qt-free reads that
  a test keeps at that one entry. A generic "no field, no dispatcher: return something"
  fallback was rejected, because it would hide a misspelt operation name.


## ADR-084 addendum: gates G1 to G6, the exemption label and the scenario suite (#814)

How the gates in the decision table were built (§8.38 is the how-to; the tests are
`tests/unit/test_agent_parity.py`, `tests/unit/test_agent_parity_tools.py` and `tests/parity/`).

- **Static gates, standard library only.** G1-G4 and G6 read the source with `ast`
  (`scripts/agent_parity_sources.py`, `scripts/agent_parity_tools.py`) and run in the "Agent
  context parity" job without a project environment, and again inside the "Test" job. They
  catch mistakes, not deliberate evasion. Exactly three things fail closed: a one-argument
  `execute`/`register_applied` (or a bound reference to one, or `getattr(x, "execute")`) on a
  receiver no table names; a distinctive store mutator on a receiver no binding explains; and a
  common store mutator (`add`, `save`) on such a receiver in a module that names the store's
  class or accessor (a receiver bound only to a literal, a builtin container, another class's
  constructor or another type's annotation is not the store; `image` is listed in
  `FOREIGN_RECEIVERS`). Counts are keyed by class and method name, never by file, so moving code
  does not trip a gate.
- **Known holes.** Each is pinned by an `xfail(strict=True)` test in
  `tests/unit/test_agent_parity.py` (and one in `tests/unit/test_agent_parity_tools.py`), so the
  day one closes its test fails; the list is kept in one place, §8.38 (Known holes).
- **G4 reads the agent surface.** A tool's operation is the literal first argument of
  `providers.call("<operation>", ...)`. An operation counts as reached when any tool, resource or
  prompt calls it: `get_plant_lists` is read only through the resource `garden://plant-lists`,
  and an exemption (whose categories fit none of that) would misstate it. Arguments bind by
  name only, as `OperationSpec.bind` does: every name a call passes must be a parameter of the
  operation, and every required parameter (no default) must be passed. A resource or prompt may
  reach only an operation whose `effect` is `read`. The check proves that a
  call names a parameter, not that the agent controls its value (`add_manual_task` passes
  `task_id=None`). A runtime test pins the static scan to the live
  registrar and `OPERATIONS` (names and parameters), and each scenario checks that the operations
  its call dispatched are the ones the scan reads.
- **No exemption mechanism for parameters (owner decision, made by the orchestrator under the
  owner's autonomy mandate, 2026-11-30).** The first draft had a shrink-only
  `gui_only_parameters` table for an optional operation parameter no tool passes. It was
  removed: a new exemption list is a new way to stop exposing something. G4's parameter half
  is held back to option (a) of the review: a call may name only real parameters and must
  name every required one; an optional parameter a tool leaves out is allowed. It still
  catches a misspelt or unknown name and a missing required one. The cost, stated plainly:
  **`delete_object` cannot express "delete the bed's plants too"**. That is a **known parity
  gap**, tracked by #817 (its `delete_objects` takes `contained_plants`), not an exemption.
- **Live-preview exceptions.** Six entries (the four items' resize-handle releases, the rectangle
  corner handle, the rotate handle's `register_rotation_command`), each valid only because
  `resize_object` and `rotate_object` push the same class. An entry exempts the construction of
  the classes it names and only the pushes whose command is visibly built from one of them in
  that function (`cmd = ResizeItemCommand(...)` then a push of `cmd`); any other push there stays
  counted. The vertex handles push commands built
  by `geometry_apply.py` (they construct nothing themselves); the curve edit's
  `SetCurveGeometryCommand` is pushed by no operation yet. (**Superseded by the #1257
  addendum below:** both now run the operations and are no longer counted.) Since #816, `set_object_properties`
  pushes the property table's `ChangePropertyCommand`, but the in-place edits (name, text,
  `register_live_edit`) get it from `property_command(...)` in `ui/object_property_apply.py` and
  construct nothing themselves, so no entry can name them. Those sites stay counted in the
  baseline instead.
- **The label.** `agent-parity-exemption` ("Owner approved a new GUI-only exemption (agents never
  apply this)"). `ci.yml`'s `pull_request` trigger lists `opened, synchronize, reopened, labeled,
  unlabeled`, so applying the label re-runs the check. An added exemption or live-preview
  exception needs the label; a raised baseline number fails whatever the labels. The label is a visible barrier, not a lock; the owner's manual merge is the
  control that counts. Bootstrap: on the pull request whose base has no baseline file, the
  six live-preview exceptions (categories #814 names, so pre-authorised) are listed in a printed
  notice instead of being label-checked; the check applies from the next pull request.
- **G5, one app per domain test.** One harness per domain (a real app, a real server with writes
  on and a token, one MCP client session in one thread), all of that domain's scenarios as
  subtests. A pytest-session app was rejected: the root conftest deletes every top-level widget
  after each test, `--dist worksteal` runs other tests on the worker in between, and the
  integration conftest warns about a server that outlives a test. The harness asserts the undo
  contract from the operation's declaration, so a scenario author cannot leave it out.
  `observed_commands.json` records the Command classes per tool (a `CompoundCommand` unpacked)
  and is rewritten only by `tests/parity/regenerate_observed.py`, never by a flag of the suite.
  Measured on 2026-11-30: before #816, 59 tools in 8 domain tests ran in 10-18 s under `-n 6`;
  after #816 (the `properties` domain added), 64 tools in 9 domain tests run in 10 s under `-n 6`
  and about 28 s serial (18 tests with the harness self-test and the guards). The harness proves
  itself: `tests/parity/test_harness_self.py` breaks a real operation once per failure mode (an
  undo that does nothing, two pushes, a refusal that changes the plan or clears the redo stack, a
  `not_undoable` operation that pushes, a one-step call that leaves the document clean) and
  asserts the run fails with the expected text. A refusal's match is a phrase of the operation's
  own sentence (three words or more, guarded), and every domain with refusals runs one with a step
  on the redo stack. No tool broke the
  one-undo-step contract in the scenarios, including the variants built to catch it (a bed with
  its plant moved, resized, rotated, deleted or moved to another layer; a house with its ridge;
  a rectangle deleted with its distance constraint, added to the graph directly until #819 gives
  constraints a tool).
- **`render_3d_view`** is proven by its refusal: the suite runs under the offscreen platform,
  where Qt Quick 3D does not render; the render tier proves the picture.

## ADR-084 addendum: gate G7, a GUI entry point declares its operation (#815)

Gates G1 to G6 anchor on where data changes. A GUI entry that changes only the view (zoom, an
overlay, the 3D camera) passes through no such place, so G7 forces a declaration at the entry
itself. It makes forgetting impossible; it cannot prove the declaration true.

- **The helper.** `ui/operations/binding.py`: `bind_action(text, *, op=None, view_only=None,
  shortcut=None, parent=None, triggered=None) -> QAction`, `bind_signal(signal, slot, *, op=None,
  view_only=None)` and `declare_key(handler_name, key, *, op=None, view_only=None) -> Qt.Key`.
  Each needs exactly one of `op` (an operation name) or `view_only` (a non-empty reason), as
  string literals, so the scanner reads them without running the code. `triggered=` is an
  addition to the issue's signature: without it a converted action still needed
  `action.triggered.connect(...)`, itself a counted site. A declared `QAction` carries the
  declaration in the dynamic property `ogp_operation` or `ogp_view_only`. The helpers never
  translate; the caller keeps `self.tr(...)`, so keys and contexts are unchanged.
- **The counts.** `scripts/agent_parity_gui_sources.py` (standard library only) counts the sites
  that do not go through the helper, per name across `src/open_garden_planner` (never per file
  or per line): `qaction`, `qshortcut` (added: a slot passed to the constructor makes no
  `.connect(`), `add_action_text`, one `connect:<signal>` per listed input signal (a constructor
  keyword such as `clicked=` included), `key:<Class.function>` (the set of `Qt.Key` names it
  refers to; a key table outside a function counts under its variable's name) and
  `qml_input`. The `g7` section of `quality/agent-parity-baseline.json` holds them (a separate
  file until the package integration folded it into #814's), shrink-only like every other
  baseline: above fails, below fails until lowered with `scripts/check_agent_parity.py
  --update-baseline`, which runs G7 with gates G1-G6 and refuses to raise a number.
- **Decided by name, not type.** A `valueChanged` of an animation is counted (an accepted
  over-count). `addAction(x)` counts unless `x` reads as an existing action (a local bound to
  `QAction(...)`, `bind_action(...)` or `addAction(...)`, or a name containing `action`,
  starting `act_` or ending `shortcut`). The complete, current list of known holes is
  section 8.38's "Known holes" paragraph; it is not restated here.
- **Operation names.** A test checks every `op=` against `core.operations.OPERATIONS` (and that
  the scanner's own source read of the `@operation` decorators agrees with it); the helpers do
  not look the registry up at run time, so a menu never fails to build over it.
- **Measured on 2026-11-30**, against the figures of 2026-11-09: 119 `QAction(` (117), 446
  listed-signal connections in 71 files (about 470 in 66), 58 key handlers and key tables testing 110
  key names in all (15 `keyPressEvent` definitions: the count also covers every tool's `key_press`,
  helpers and key tables) and 0 QML input handlers. `add_action_text` is 83 in 25 files; the
  issue's "about 200 in 29 files" counted every `addAction(` call (206 in 30 files), 123 of
  which add an existing `QAction` and are not counted.
- **The worked example.** The Garden menu, four entries since the reference point entry
  (#666) joined the three the issue named: "Set default soil test" declares
  `op="record_soil_test"`; Amendment Plan, Shopping List and Reference point are view-only
  (they open a window or arm a tool; the writes inside are their own, still counted entries).
  `qaction` and `connect:triggered` each fell by 4.


## ADR-084 addendum: the object property table, type change and plant details (#816)

Issue #816 implements the "one table-driven tool" preference of the "Tool budget" row and
gate G3. Decisions taken on the way, in part 1 (the table) and part 2 (the tools):

- **One table, one applicator.** `core/object_properties.py` (Qt-free) holds one
  `PropertySpec` per property the Properties panel edits: tool key, undo label (a literal
  the translation scanner reads), value type, limits or choices, nullable, and the rule
  over `ItemFacts` that says which objects have it. `ui/object_property_apply.py` is the
  Qt half: it reads a key from an item, turns an agent value into the item's form and
  builds the command. The issue named `ui/operations/properties.py` for that half; it
  stayed outside `ui/operations/` because it is a builder the GUI calls with its
  selection, not an operation, and `ui/operations/properties.py` holds the five
  operations. Two rows beyond the issue's table: `area_label_visible` (it IS saved in the
  plan file, so it is an ordinary undoable property and needed no new key; one new undo
  label, "area label visibility") and `windows_lit` (#806). `font_size_cm` is the font's
  height on the plan in cm, what the panel shows (#836), not the stored `font_size`; it
  snaps to whole points. `soil_depth_cm` is a number, not an integer: an imperial field
  sends 18 in as 45.72 cm. A text note, a group and a reference point have no generic
  properties (ADR-080: a reference point's own editor stays its only one).
- **Gate G3 is a path rule.** What the gate enforces: `ChangePropertyCommand(` is
  constructed only in `ui/object_property_apply.py`; anywhere else is counted against a
  baseline of zero. It does not check that a construction reads the table, and four of
  the module's builders do not: `trait_command` and `lifetime_date_command` (the Plant
  Details panel's traits and dates), `reference_point_command` (ADR-080's own editor)
  and `object_type_command` (a line's type change carries the whole line look). They
  live in this module because the class is used for more than the table, and one
  module that holds every construction is what a path rule can check; a rule that each
  construction "comes from the table" could not be enforced. G1 still counts the
  applicator's sites, as it is outside `ui/operations/`.
- **The five tools.** `list_object_properties` (read, `core`), `set_object_properties`
  (write, `core`), `change_object_type` (write, `core`), `get_plant_details` (read,
  `garden`) and `set_plant_details` (write, `garden`), in `agent_api/tools/properties.py`,
  registered after `geometry`. Each write resolves every id with the shared refusal rules
  (`resolve_item`; `resolve_plant` for plant details) before a command is built; the reads
  use `resolve_read_item`, so a locked object can be read. The GUI does not go through
  the id-resolving operations; it calls the same item-level builders with its selection
  (as #813's delete does). All three writes are `additive=False, idempotent=True`: a
  repeat of the same call is refused with the plan untouched. The operation raises
  `PropertyRefused` with the code `unchanged`, which the in-process callers and tests
  read; the code does not cross MCP, where an agent sees only the refusal's English
  message ("... already ..."), as for every other tool. A real MCP
  client repeats each of them (`test_agent_api_idempotent_hints.py`), including a
  preset-plus-stroke call and a font height that snaps; that guard reads the idempotent
  tools from every registration, not a module list, and every module in
  `agent_api/tools/` must register something. A path/fence preset is applied before the
  call's other keys, so they are validated against the line as the preset leaves it (a
  plain line given `GRAVEL_PATH` and a pattern scale is accepted; a gravel line given
  `NONE` and a pattern scale is refused). Results use new models
  (`ObjectProperties`, `PlantDetails`, `PropertyWriteResult`), not new `WriteResult.action`
  values as the issue's step 4 suggested, for #813's reason: no other write tool's
  published output schema moves. The snapshot diff is the five tools alone.
- **`set_symbol_parameters` is not built.** Smart Symbols were removed (#1030/#1022);
  there is no symbol parameter to set and no GUI action to match.
- **Species fields wait for #822** (owner decision, option (c), 2026-11-29). The GUI writes
  the app-wide plant library first, which no undo reverses. `set_plant_details` therefore
  takes one flat `details` object (instance fields, dates, traits) instead of the issue's
  `instance`/`species` pair; a species key is refused as unknown.
- **One type-change body; the panel now agrees with the menu.** The Properties panel's
  Type combo, the context menu's Change Type and `change_object_type` all run
  `ui/operations/properties.run_object_type_change`. The panel had its own apply path,
  which left a solid brush and pen on a sprite-painted type (30 of 54 shape/type pairs,
  measured), where the menu and a freshly drawn item have none. It now gives the same item.
  The colours a type change sets (the new type's `get_style`) are unchanged; what changes
  for those 30 pairs is the pen and brush the item paints with (a sprite paints over
  them) and so the `stroke_color`/`stroke_width` a save writes, which are now a freshly
  drawn item's.
- **Several lines: one undo step.** Change Type on several selected lines was one step per
  line, kept (not chosen) by #545 while shapes were already one step. It is now one step,
  in the GUI and for the agent, the "same undo granularity" this ADR requires;
  `test_line_appearance_history` was updated to pin it.
- **Five canvas edits became undoable** (part 1): Show/Hide Grid, Edit Label, Show Area,
  editing a text note in place (`TextItem.finish_editing`) and a callout in place each take
  their command from the table. A placing tool starts the editor with `undoable=False`, so
  a new note's first typing stays part of its placement step (#827/#909).
- **Plant details.** `ui/plant_details_apply.plant_details_command` validates instance
  fields, dates (against the request's own result and the plan range) and traits first,
  and builds ONE command; the Plant Details panel's single-field edit uses the same rule.
  Traits on a plant without a species snapshot are refused (`not_applicable`, "give it a
  species with set_species first"), and the undo of a trait the snapshot never stored
  removes the key again instead of leaving an empty default. An empty text removes a
  date as it removes an instance field; a repeated function is stored once, in its first
  place. One undo restores the saved item exactly: a plant with no `plant_instance` key
  has none again after the undo (`PlantInstanceEditCommand` takes `None` for an absent
  instance; a first date's undo removes the emptied dict, and a `null` instance from a
  hand-edited file is read as `{}` and put back as `null`). One table in
  `test_property_operations.py` pins this for every builder, from a fresh and a reloaded
  item, and a sweep writes every table key on every one of 21 kinds it applies to. The
  sweep found that a stroke key's undo wrote a sprite-painted item's style attribute
  into its pen (the undo now restores the attribute and the pen separately) and that a
  callout's label switch saved nothing (a callout no longer lists it, in the table or
  the panel).
- **Undo label and refusals of several.** A multi-key `set_object_properties` is named
  "Change properties" (the live dogfood found "Change name" for a two-key edit); one key
  on several objects keeps that key's label. A refusal of a request for several objects
  leads with the failing object's type and id; the sentence itself is unchanged.
- **Left as they are.** The panel's numeric fields still push one step per
  value change; `merge_from` exists only on the Plant Details commands.

## Addendum: the #1043 tools on the parity contract (merge of master into #812-#816)

Master shipped ten Agent API tools (#1043, PR #1076) after this package branched: nine reads
(`measure_area`, `measure_length`, `measure_clearance`, `measure_points`, `measure_path`,
`measure_to_object`, `site_extents`, `get_object_height`, `list_object_heights`) and the write
`set_object_height`. They are now existing tools: their names, parameters and descriptions are
unchanged; only the #812 declarations are added.

- **Reads.** `effect=read`, `gate=open`, `toolset=core` (as `measure_distance`), in
  `agent_api/tools/objects.py`; each reads the `snapshot` operation, which now attaches each
  top-level polygon's and polyline's Qt-mapped `scene_points` (what master's `_agent_snapshot`
  did). `site_queries.py` moved to `core/agent/` (no alias: it is new, and the write's operation
  reads heights through it, which `ui` may not import from `agent_api`).
- **`set_object_height`** is the operation `ui/operations/properties.py:set_object_height`
  (`plan_write`, `write_token`, `one_step`; tool `additive=False`, `idempotent=True`,
  `toolset=core`). It builds the property table's `object_height_cm` command
  (`property_command`), so G3 holds and the panel and the agent share one write path; no
  provider field, no `AgentHost` shim. Validation is master's (`validate_object_height`: 0 is
  refused, `null` clears) and runs before the table, whose own row reads 0 as "automatic".
- **Exception to "a no-change request is refused".** The published description promises that
  the value an object already has "changes nothing (changed=false, no undo step)". Changing
  that would change an existing tool, so the operation returns `changed: false` and pushes
  nothing. It is still one step at most, never an empty step. The parity harness cannot
  express a success without a push, so `tests/unit/test_set_object_height_operation.py` and
  master's real-MCP test in `tests/integration/test_agent_api_writes.py` pin it.
- **The gravel colour row (#1046)** of the Properties panel is bound with `bind_signal`: the
  preset combo as `op="set_object_properties"` (a preset is a fill or stroke colour edit
  through the table), the row's visibility refresh as `view_only`. No G7 number was raised.

## ADR-084 addendum: several objects at once (#817)

The seven selection tools (`delete_objects`, `move_objects`, `group_objects`,
`ungroup_objects`, `align_objects`, `distribute_objects`, `arrange_objects`), their operations
in the new `ui/operations/selection.py` domain, the result type `ObjectsWriteResult` and the
decisions the issue left to the implementer.

- **Shared body under each operation.** A GUI selection holds items an id cannot name
  (construction lines, dimension marks) and, while a group is drilled into, group members the
  agent must not address. So each GUI method runs a **shared body that takes live items**
  (`group_items`, `ungroup_groups`, `align_selection`, `distribute_selection`, `arrange_items`,
  `objects.delete_items`, `carried_plants`), keeping its own selection filter and status
  messages; the operation resolves the ids with the agent's refusals and runs the same body.
  This is `delete_items` under `delete_object` (#813), not a second copy of the logic. The
  alternative (the GUI passes ids to the `@operation`) would drop every item without an id from
  an Align or a Delete. The nudge keeps its own branches (drill-down member, constraint
  propagation, FIXED anchors) and shares `carried_plants` and `move_command`.
- **A `selection` domain.** The seven operations are one module (`ui/operations/selection.py`),
  the tools one (`agent_api/tools/selection.py`), the scenarios one
  (`tests/parity/scenarios/selection.py`): they share one id resolver (`resolve_targets`) and
  the shared bodies, and adding them to `objects` would have interleaved them with the
  single-object tools.
- **Compass meaning of the modes (measured).** In the Y-up scene `AlignMode.TOP` moves objects
  to the smallest y and `BOTTOM` to the largest, so `TOP` aligns the SOUTH edges and `BOTTOM`
  the NORTH edges, which is the opposite of the word on screen (the view is flipped); `LEFT`
  and `RIGHT` are west and east. `distribute_objects` sorts by centre and keeps the two
  outermost, so its result does not depend on which end counts as first. The owner may decide
  that the menu's Align Top and Bottom are a bug; until then the tool is "as the GUI" (the
  issue's rule) and its description says what really happens in map terms. Pinned by
  `tests/unit/test_selection_operations.py` (both the scene numbers and the screen position
  through the view's transform). **Superseded by the #1125 addendum below:** `TOP` now aligns
  the NORTH edges and `BOTTOM` the SOUTH edges; the paragraph above records the pre-#1125
  measurement.
- **Fixed-choice parameters are `Literal` names, not the `Enum`.** `AlignMode` and
  `DistributeMode` are `auto()` integers: an `Enum` in the tool signature would publish
  `1..6`. The tools use `Literal["LEFT", ...]`, and a test pins each `Literal` equal to its
  enum's member names (and `ArrangeMode`'s values).
- **`ObjectsWriteResult` lives in `core/agent/schema.py`** (the issue says `agent_api/schema.py`,
  which moved to `core/agent/` in #813), as its own model so `WriteResult`'s published schema
  does not change.
- **Align and distribute refuse a constrained object** (and a plant a bed carries, and a member
  of a moved group) until #825, as every geometry tool does; the GUI does not (the issue's
  rows say "as the GUI", the standing rule says constraints refuse). `move_objects` carries the
  plants of a bed (also of a bed inside a moved group) like the nudge, but refuses where the
  nudge would let the solver move them.
- **No background-image refusal.** The background image has no `item_id`, so no id can name it;
  `group_objects` answers `unknown_object`. A roof ridge id is refused (`roof_ridge`) with the
  advice to pass its house.
- **Ungroup refusals follow `can_ungroup`**, not "is a smart symbol" (Smart Symbols were
  removed in #1030/#1022): `unsupported_transform` for a group whose transform or members it
  cannot hand back. Members land on the GROUP's layer (PF-PER-27); `layer_id` reports it when
  all the groups share one, else null.
- **`delete_objects` answers the GUI's dialog as a parameter**: `contained_plants` is
  `"keep"` (default, as `delete_object`) or `"delete"`. `cut_objects` (#832) takes the same answer; on the package-2 merge
  both read it through one helper, `objects.delete_contained_plants_answer` (refusal code
  `bad_contained_plants`), and both run `objects.delete_items`. `delete_object`'s own parameter stays
  unexposed (the gap above is unchanged; the new tool closes it for lists).
- **A real defect fixed on the way.** `delete_items` collected an item's constraints through
  the graph's adjacency set, whose iteration order changes from run to run, so the undo
  re-added them in a random order and the plan differed from before (a flaky exact-restore).
  It now removes them newest first, so one undo restores the graph in its own order
  (`test_delete_puts_the_constraints_back_in_their_original_order`, red before the fix).
- **Hints.** All seven tools are `additive=False`. `align_objects` and `distribute_objects`
  are `idempotent=True` since the package-2 review: a delta within
  `GEOMETRY_ROUNDTRIP_EPS_CM` counts as no move, so the same call again is refused
  ("already aligned" / "already equally spaced"), rotated or not, with repeat cases in
  `test_agent_api_idempotent_hints.py`. The other five stay `idempotent=False`.
- **Toolsets.** `core` for delete, move, group, ungroup and arrange (as `delete_object`,
  `move_object` and `arrange_object`); `cad` for align and distribute (as the other
  geometry-changing tools).
- **Gates.** `canvas_view.py` no longer constructs `GroupCommand`, `UngroupCommand`,
  `DeleteItemsCommand` or an align command; `ui/canvas/plant_grid_tool.py` keeps its
  `GroupCommand` (a creation flow, outside this issue). The G1 baseline fell for
  `AlignItemsCommand` (3 to 1), `CompoundCommand` (9 to 8), `GroupCommand` (2 to 1) and
  `UngroupCommand` (1 to 0), `execute` (98 to 93); G7's `qaction`, `connect:triggered` and the
  Delete, G, arrow and nudge key sets fell with the entries now declared `op=`.

## ADR-084 addendum: copy, repeat, mirror, boolean, find and replace (#832)

Issue #832 gives twelve actions their tools (`copy_objects`, `cut_objects`, `paste_objects`,
`duplicate_objects`, the four arrays, `mirror_objects`, `boolean_objects`, `find_objects`,
`replace_species`). Decisions taken on the way:

- **Domain `editing`.** One new body module `ui/operations/editing.py`, one tool module
  `agent_api/tools/editing.py` and one scenario module `tests/parity/scenarios/editing.py`
  hold all twelve; the result models are `ClipboardResult`, `CopiesResult`, `BooleanResult`
  and `ReplaceSpeciesResult`. Toolsets: copy, paste, cut, duplicate, `find_objects` `core`;
  arrays, mirror, boolean `cad`; `replace_species` `garden`.
- **A shared body takes live items; the operation takes ids.** Like `delete_items` and
  `delete_object`: the window's selection can hold things an agent cannot address (construction
  lines, arcs, background images, a journal pin), and the GUI copies them today, so the window
  calls `duplicate_items`, `copy_items`, `cut_items`, `paste_clipboard`, `*_array_items`,
  `mirror_items`, `plan_boolean`/`apply_boolean` and `replace_species_items` with its items,
  and the operation resolves ids with the agent's refusal rules (`resolve_item`: a group member,
  a journal pin, a locked layer) and calls the same body. The Mirror tool lives in `core/` and
  reaches its body through `CanvasView.mirror_items`.
- **The clipboard** is the view's `_clipboard` list (and the guild-member snapshot
  `_clipboard_guild_members`), one per window; `copy_objects` fills it exactly as Ctrl+C does and
  is declared `effect="view"`, `not_undoable` ("fills the in-app clipboard"). Nothing uses the
  system clipboard.
- **Cut asks first.** `cut_objects(item_ids, contained_plants)` is the copy, then `delete_items`
  (one step). The window now asks the "Delete Bed" question BEFORE copying
  (`CanvasView._ask_delete_contained_plants`, shared with Delete), so a cancelled Cut no longer
  leaves the clipboard overwritten. `contained_plants` is `"keep"` or `"delete"`, the shape #817
  gives `delete_objects`. On the package-2 merge the two share the delete body (`objects.delete_items`)
  and the reading of that answer (`objects.delete_contained_plants_answer`). Since the
  package-2 review every list tool reads its ids through ONE resolver,
  `resolve.resolve_ids` (see the review addendum below), so the codes are the same and both
  take arcs, beziers and helper geometry.
- **Paste and duplicate offsets** are `(dx, dy)` in scene cm, +x east, +y north, default
  (20, 20) as the GUI's constant; not cumulative.
- **Arrays.** The arithmetic is `core/array_layout.py` (offsets in, offsets out, and one
  `shift_record` that keeps the per-copy, per-kind canvas clamping of the three clamped arrays
  and leaves the path array unclamped, as before). The dialogs' ranges are constants there, and
  `tests/unit/test_array_layout.py` pins each equal to its dialog's spin box. A single-cell grid
  and an out-of-range number are refused (the dialogs cannot send them). Two additions the
  dialogs never needed: `count` xor `spacing_cm` on a path array, and a cap of 1000 copies on a
  "by spacing" path array (the dialog's minimum spacing of 1 cm on a long path would otherwise
  queue thousands of copies on the main thread); start and end offsets must leave part of the
  path. `create_constraints` on a source that cannot carry constraints is refused by the tool and
  silently ignored by the dialog's wrapper, as before.
- **Redo of an array with constraints** now restores the same constraint ids: `LinearArrayCommand`
  and `GridArrayCommand` minted fresh ids on every `execute`, so a redo differed from the first
  call (the G5 harness found it); the ids are fixed on the first execute.
- **Boolean subtract order.** The operation is `item_ids[0]` minus `item_ids[1]`. The window's
  order was undefined (`selectedItems()`); it now sorts the selection by stacking order, bottom
  first, so the shape in front cuts into the one behind. The result's name, look and metadata come
  from the first shape that has metadata, else the first in the list. `plan_boolean` validates and
  computes (the window shows its result as the preview and asks), `apply_boolean` pushes the one
  step. Every refusal has its own code and sentence; the window maps the eight "linked" causes
  (`BOOLEAN_LINKED_CODES`) onto its one existing, translated sentence, so no translation changed.
- **Find.** `find_objects` is a query over the `snapshot` operation (like `list_objects`), so it
  honours the plan date and returns only top-level objects the write tools accept. The panel
  searches live items including group members; both use the predicates of `core/item_search.py`.
  The type is the exact upper-case `ObjectType` name (the tool upper-cases what it gets).
- **Replace species.** `apply_species_to_item` is split into `build_species_command` (decides the
  footprint, returns the `ApplySpeciesCommand`) and the runner, so many plants join one
  `CompoundCommand`; `set_species` is unchanged. The issue's `apply_database_size = false` default
  is kept, but its meaning is `set_species`'s: the answer to "keep or apply the database values"
  when a manual spacing override conflicts, NOT "do not resize": without a conflicting override a
  plant's footprint adopts the species' spread. So the panel, which used to rewrite the display
  name only, now also resizes footprints. Only species of the bundled database are accepted
  (`set_species`'s rule; custom-library species are not found); the panel's free text is no longer
  written as a `common_name`. A plant that already has the species is skipped and reported, and
  the call is refused only when nothing would change.
- **Left as it is.** The panel's bulk "move to layer" keeps its one `MoveToLayerCommand` for
  all matches: `set_object_layer` takes one object, and calling it per match would turn one undo
  step into N. A bulk layer tool belongs to a later issue.

## ADR-084 addendum: the drawing-board tools (#818)

Issue #818 makes trim, extend, split, offset, fillet, chamfer, arc, bezier, curve reshape,
helper geometry and text into twelve operations and tools. Decisions taken, and where the
code differs from the issue text:

- **One domain, two body modules.** All twelve operations are in `ui/operations/geometry.py`
  (domain `geometry`, tools in `agent_api/tools/geometry.py`, toolset `cad`, scenarios in
  `tests/parity/scenarios/geometry.py`), so the operations contract's domain list did not
  grow. The bodies are in `ui/operations/cad_edits.py` and `ui/operations/curve_edits.py`.
  The GUI tools reach an operation through `CanvasView.run_operation(name, **params)`, which
  runs the registered body with the view's own context: no `ui` import in `core/tools/`, no
  second copy. The result models are in `core/agent/cad_schema.py` (`ShapeEditResult`,
  `DrawResult`), not new `WriteResult` actions.
- **Trim: the code, not the issue.** The Trim tool cuts the NEAREST EDGE (within 10 cm), not
  "between the two nearest crossings of the whole outline", and with no crossing on that edge
  it removes the whole edge. `trim_object` mirrors that, so click and call agree; it does not
  refuse a stretch no crossing bounds. The refused cases are broader than the issue's: any
  bed, container or trellis (`is_plant_parent_type`), any group member and any constrained
  object (item-wide, unlike the corner-scoped check of fillet and chamfer). `find_trim_target`
  takes `only_item` so the agent names the object; crossings still come from every trimmable
  outline of the plan. The result lists `item_ids` (the first piece keeps the id) and
  `removed_item_ids`.
- **Extend.** A constrained polyline is refused only for `end="start"`: prepending a vertex
  renumbers the vertices the constraint anchors name; appending does not. The GUI inherits the
  refusal (it was a silent renumbering before).
- **Split: all or nothing.** The GUI cuts what it can and skips the rest; an agent names the
  shapes, so `split_objects` refuses the whole call if any of them is not crossed or cannot be
  split, with the shape's id in the sentence. The GUI passes only the shapes its own plan will
  cut. `CanvasView.split_refusal_reason` now maps `split_refusal_code`'s stable code to its
  translated text; the operation maps the same codes to English sentences
  (`cad_edits.SPLIT_REFUSALS`), so an agent never reads the app's language.
- **Offset.** `distance_cm` must be at least 0.5 (the tool ignores less). For a polyline, "left"
  is the segment normal `(-dy, dx)` in the scene frame (+y north): walking from the first point
  to the last, north of a line running east. The tool picks the side from the cursor with
  `polyline_side_for_cursor` and passes "left" or "right". A polygon without `pyclipper` is
  refused by name (the tool said "empty").
- **Fillet and chamfer vertex numbering.** A polygon or polyline uses the index `get_geometry`
  shows (a polyline's corners are its inner vertices 1..n-2). A rectangle, which `get_geometry`
  lists without vertices, uses the corner picker's order, which is also the resulting polygon's:
  0 south-west, 1 south-east, 2 north-east, 3 north-west in the scene frame at rotation 0
  (local top-left is the lowest y), turning with the rectangle. Measured in
  `tests/unit/test_cad_edit_operations.py`. The result returns the corner's scene position,
  `vertex_count` and the object type (a rectangle becomes a polygon and a raised bed a garden
  bed). The "last value" settings are written by the tools' prompts, never by the operations.
- **Text.** The issue's text-cancel defect was already fixed (#827/#909); a regression test
  stays. `create_text` does not replace the Text tool, which places an EMPTY note and lets the
  user type (its undoable placement is the one step); the tool still builds its own `TextItem`.
  `font_size_cm` is the em height on the plan, the unit of the property table's `font_size_cm`
  (4..3780, snapped to a whole point), and (x, y) is the note's north-west corner. The reason
  `create_object` gives for excluding `GENERIC_TEXT` ("a TextItem does not survive save/load")
  is stale (the serializer saves it), but an existing tool's text does not change here.
- **Curves.** An arc's `through` point is part of its state, so `set_curve_geometry` rebuilds
  centre, radius, start and span from three scene points mapped into the item's own frame, and
  a moved or rotated arc keeps its three points where they were asked. Bezier points are
  absolute, one handle per anchor; `create_bezier` smooths an anchor whose two handles lie on
  it (the tool's rule, now `smooth_click_only_anchors`), `set_curve_geometry` does not. A
  constrained curve is refused (ADR-036, as every geometry write). The curve handles'
  drag-release registers its command through `curve_edits.register_curve_edit`.
  (**Superseded by the #1257 addendum below:** the drag release runs
  `set_curve_geometry` and `register_curve_edit` is deleted.)
- **Resolver.** `CanvasScene.find_item_by_id` finds `GardenItemMixin` items only, so arcs,
  beziers and the helper lines and circles were not addressable. They do appear in
  `list_objects` and `get_object` (the snapshot reports them). `resolve_item` and
  `resolve_read_item` take `include_curves=True`, used by `delete_object`, `get_geometry` and
  `set_curve_geometry`. **Superseded by the #1131 addendum below:** the pre-package-2 tools
  now resolve these kinds too; this paragraph records the package-2 contract at the time. On
  the package-2 merge with #817, `delete_objects` takes them too (`resolve_targets(...,
  include_curves=True)`, for that tool only): it is `delete_object` for a list, with the same
  body, so an id one accepts the other accepts (pinned by
  `test_delete_objects_takes_arcs_beziers_and_helper_geometry_in_one_step`). `resolve_item` now refuses with
  `OperationRefused` codes (`invalid_id`, `unknown_object`, `group_member`, `journal_pin`,
  `locked_layer`); it is still a `ValueError` with the same text.
- **Behaviour the GUI gained or fixed on the way.** The tools now refuse an object on a locked
  layer (the shared resolver), the Arc and Bezier tools say so instead of raising when the arc
  is under 0.5 cm, and the SECOND half of a trimmed polyline that was turned now keeps the
  source's position and rotation (it was left at the origin, unturned: found by the rotated
  test; `item_look.copy_item_transform`).
- **Not built.** The issue's `ChangeSmartSymbolParamCommand` trap does not exist (Smart
  Symbols were removed, #1030). Baselines lowered: G1 `ChamferCornerCommand`,
  `FilletCornerCommand`, `ExtendPolylineCommand`, `SplitShapeCommand`, `TrimPolygonCommand`,
  `TrimPolylineCommand`, `TrimRectangleCommand`, `SetCurveGeometryCommand` (1 to 0),
  `CompoundCommand` 9 to 6, `CreateItemsCommand` 6 to 5, `ReconcileBedMembershipCommand` 5 to 2,
  `execute` 98 to 90, `register_applied_with_membership` 9 to 8.

## ADR-084 addendum: constraints and the position lock (#819)

Issue #819 gives the 13 constraint tools, the Constraints panel, a dimension's double-click
and the "Lock position" menu entry their operations and tools. Decisions taken on the way:

- **One body, two layers.** `ui/operations/constraints.py` holds `plan_constraint` (the
  per-type builders that lived in each tool: anchors, target, the rotation, resize or vertex
  payload, the rectangle EDGE_LENGTH probe) and `commit_plan` (the extracted
  `CanvasView._execute_constraint_with_solve`: attached-datum gate, feasibility, conflict
  scan, trial solve, ONE push). The registered `add_constraint` resolves ids to anchors and
  calls both; the tools call them through `CanvasView.apply_constraint`, which keeps the GUI's
  answers (`run_constraint_operation`: the conflict dialog, the attached-datum status
  message). `_execute_constraint_with_solve(command)` stays as a thin adapter for callers that
  build a command (tests); its fields become a plan. The tools keep their message boxes,
  keyed on the refusal code, in their original translation contexts, so no string moved.
  The trial-solve helpers (`_compute_constraint_solve_moves`, `_constraint_reference_pins`,
  `_gather_deformable_info`, `is_constraint_feasible`) stay on the view and are called, not
  copied: they open no window. A new domain, `constraints`, toolset `cad`.
- **Each type keeps its present checks (known debt; partially resolved in #1127).** Feasibility runs for DISTANCE,
  HORIZONTAL, VERTICAL, the two axis distances, COINCIDENT, POINT_ON_EDGE, POINT_ON_CIRCLE,
  ANGLE (#1127, including a structural collinearity check against HORIZONTAL/VERTICAL chains)
  and a polygon's EDGE_LENGTH; SYMMETRY and FIXED are conflict-scanned;
  PARALLEL, PERPENDICULAR and EQUAL are executed as built, with neither. The table is
  `FEASIBILITY_CHECKED_TYPES` / `DIRECT_TYPES`.
  As of #1127, the conflict scan fails CLOSED by default for both GUI and agent (`conflict_scan_failed`),
  and EQUAL's "same edge" test compares the full anchor (`item`, `anchor_type`, `anchor_index`)
  so a rectangle's `EDGE_TOP` and `EDGE_LEFT` are distinct. As of #1126, `constraint_satisfied`
  evaluates `SYMMETRY_HORIZONTAL` and `SYMMETRY_VERTICAL` against the midpoint axis (matching
  `dimension_lines.py`). As of #1128, `CanvasScene.is_layer_locked` exists and disables/refuses
  the Lock-position menu action on locked layers.
- **Override is one undo step.** `replace_conflicting=true` removes every constraint the scan
  names; the GUI's dialog may pick a subset, so the body also takes the ids
  (`remove_constraint_ids`, which skips the scan as the dialog path did). The removals are
  `RemoveConstraintCommand`s in one `CompoundCommand` with the new constraint, run on trial
  before the solve. `RemoveConstraintCommand` now remembers the constraint's place in the
  graph and its undo puts it back there (`ConstraintGraph.add_constraint(index=)`), so one
  undo of a multi-constraint removal restores the saved file exactly, not reordered.
- **"Delete all" is one request.** `ConstraintsPanel.delete_all` emits
  `constraints_delete_requested(list)` once; the app runs `remove_constraints` with every id.
  A row's delete runs the same body with one id. Both buttons are bound with `bind_signal`.
- **Creatable types and how an agent names them.** Exactly the 16 types a GUI tool creates;
  TANGENT is excluded (only `core/auto_constraint.py` emits it, after a snapped polyline,
  ADR-024), and a test partitions `ConstraintType`. Values only where the user types one
  (lengths 1-99999 cm, the dialogs' 0.01-999.99 m; ANGLE 1-179 degrees); the rest are derived
  as the tools derive them (the symmetry axis at the midpoint, the circle's radius, A's size
  for EQUAL, the planned rotation, `pos()` for FIXED), and a superfluous value is refused.
  EDGE_LENGTH, EQUAL, PARALLEL and PERPENDICULAR take EDGE anchors, as their tools pick an
  edge; EDGE_LENGTH binds the edge's two ends, as the tool did. A polygon's or polyline's edge
  is found by its index whatever EDGE kind is passed (TD-007), and the result reports the
  anchors actually bound. POINT_ON_EDGE's b and c must be one edge's ends, ordered as the
  tool's edge picker orders them. An anchor's object must be selectable (the pickers skip
  hidden and locked layers). `list_anchors` adds a compass word measured on the plan: a
  rectangle's local "top" (EDGE_TOP, corners 0 and 1) is its SOUTH side when unrotated.
- **The lock.** `lock_object_position` and `unlock_object_position` address every object
  that offers the menu entry (`PositionLockMixin`: garden items, arcs and Bezier curves). Lock
  refuses an already locked object (the Fix tool ignores it silently, the menu offers
  Unlock), construction geometry and an object on a locked layer, as every write tool does.
  The menu entry means to be disabled on a locked layer, but its check asks the scene for
  `is_layer_locked`, which `CanvasScene` does not have, so it never fires (a found dead
  check, left as is). FIXED through `add_constraint` follows the anchor rule instead.
  `target_x/target_y` stay `pos()`, never called a centre.
- **`satisfied` is the panel's test (known debt).** `ConstraintsPanel._is_satisfied` moved to
  `ui/constraint_presentation.constraint_satisfied`; the panel and `list_constraints` call it.
  It has no branch for SYMMETRY_HORIZONTAL/VERTICAL and compares the anchors' distance with
  the AXIS coordinate, so a symmetry that holds reads unsatisfied in both. Pinned by a test,
  not fixed here.
- **One GUI feedback change.** A POINT_ON_EDGE or POINT_ON_CIRCLE on an attached reference
  point now shows the status message every other type shows (the attached-datum gate runs
  first), not the "Conflicting Constraint" box its feasibility check used to raise.

## ADR-084 addendum: the garden records (#820)

Fifteen tools for soil tests, pest and disease logs, harvest entries and journal notes
(FR-AGENT-54 to 58). Decisions:

- **Two layers per kind: a record helper and an operation.** A dialog hands over a whole
  record that a tool refuses on purpose: a lab-mode soil test, a pest entry without a name,
  a harvest of zero (the user confirmed each). Registering a GUI-only variant of every
  operation would give G4 operations without a tool. So `ui/operations/records.py` holds
  the record-level helpers (the ONE place that constructs the twelve commands, runs the
  refreshes and shapes the result), and the operations in `ui/operations/garden.py` take
  the tool's flat values, refuse what an agent must not do and call the same helper. The
  dialogs and the main window call the helper with the record the dialog built. G1 for the
  twelve command classes fell to zero outside `ui/operations/` (the canvas's delete builder
  for a journal note moved into `records.py` with the rest).
- **The dialog keeps what the tool refuses.** The tools refuse an empty pest name, a harvest
  quantity that is not above 0 and a laboratory soil test edit; the dialogs still let the
  user confirm the first two and edit the third. This asymmetry is deliberate.
- **Edits.** Pest, harvest and journal edits change only the fields given (`None` keeps).
  `edit_soil_test` REPLACES the kit readings, texture and notes (the issue's wording:
  "replaces ... same validation as `record_soil_test`"), because `None` could not tell "keep"
  from "no reading"; its description says so. The date stays unless `test_date` is given.
  Every edit that would change nothing is refused (`unchanged`), so no undo step is empty.
- **Targets.** `add_pest_log` and `add_harvest_record` need a live bed, container, trellis or
  plant: `is_plant_parent_type` or `is_plant_type`, the objects whose context menu offers the
  dialog. Soil keeps `is_bed_type` (`soil_target`). A list, an edit and a delete are resolved
  against the stored histories: a harvest history deliberately outlives its plant. Ids are
  normalised to the lower-case UUID the plan stores.
- **Photos.** `photo_file` is an absolute path; it must be an existing file with an extension
  the dialogs offer AND an image `QImageReader` can read (an arbitrary file copied next to the
  plan would be a way to copy secrets), and the plan must have been saved. The copy
  (`core/record_photos.copy_photo_into_project`, extracted from the three dialogs) is the last
  step, so a refusal leaves no file; undo does not delete a copy, as cancelling the dialog does
  not. An edit with `photo_file` is therefore not idempotent. `remove_photo` drops the
  reference only.
- **Dates.** An omitted date on an ADD is today (`garden._today()`), as the dialogs default
  to `date.today()` and the issue says "default today" (the first implementation took the plan
  date; changed in the package-2 review). On an EDIT an omitted date keeps the record's, and an
  empty text is refused (`empty_date`). `_parse_agent_date` refuses a malformed one. Only the
  soil tools refuse a future date (their checks are `record_soil_test`'s own, against the real
  today).
- **Journal.** `add_journal_note` refuses a point off the canvas and a locked active layer
  (`creation_target_layer`); the pin tool now refuses a locked layer too, with a status message
  (the one GUI behaviour change besides the next). A delete refuses a note without a pin, a pin
  in a group (its undo would restore it outside the group; the panel's delete shows a status
  message) and a pin on a locked layer. `RecordWriteResult` has a fifth field, `pin_id`, which
  the issue's four did not have (the issue also asks for the pin id).
- **Moving a pin.** `resolve_item` takes `allow_journal_pin=True` from the two move operations
  only. A pin's centre is its tip (`pos()`): its bounding rect is in screen pixels, so
  `item_center` and the canvas clamp read the point instead (`objects.clamp_frame`).
- **Refreshes.** Only soil needs explicit refreshes (nothing listens to `soil_tests_changed`);
  they are in `records.refresh_after_soil_write`, which `record_soil_test` now shares. Its
  result is unchanged except one value: `undo_description` was the hard-coded "Remove soil
  test" for an add and is now the command's own label, "Add soil test", as `get_history`
  shows it (the dogfood of package 2 found the contradiction; the description is unchanged). The other kinds refresh through the
  `ProjectManager` signals.
- **Moved.** `_harvest_species_for_target` left the main window for
  `records.harvest_species_for_target`; the dialog's unit-label to key mapping moved to
  `core/harvest_units.stored_unit_key`; the dialogs take `operation_context=` in place of
  `command_manager=`.
- **Differences from the issue's text.** `_parse_agent_date` and `build_soil_record_for_agent`
  were already below `ui/operations` on this base (no move needed). `core/harvest_units`
  now offers kg, g, lb, oz, pcs, bunch and L; the agent's default unit is the fixed "kg",
  while the dialog's default follows the mass profile.

## ADR-084 addendum: the package-2 review and dogfood fixes (#817-#820, #832)

Two senior reviews and a live dogfood against the built exe found defects in package 2.
The decisions they changed:

- **One id-list resolver.** `resolve.resolve_ids(ctx, ids, *, tool, param, include_curves,
  resolver)` is the list rule of every multi-object tool (the seven selection tools, copy,
  cut, duplicate, mirror, boolean, `replace_species`, `split_objects`). It compares ids as
  UUIDs, so two spellings of one id are ONE object: before, `editing` and `split_objects`
  compared raw strings and `[id, id.upper()]` gave a mirror with two live objects of one UUID,
  overlapping split pieces and a union of one shape. One set of codes: `not_a_list`,
  `empty_list`, `invalid_id`, `repeated_id` (the code master's `reorder_layers` already used),
  `resolve_item`'s codes, `duplicate_uuid`. `properties.py` and `layers.py` are master code and
  keep their own checks.
- **Curves and helper geometry in the list tools.** `list_objects` reports arcs, bezier curves
  and helper lines and circles, and the GUI's selection actions take them, so the package-2
  list and array tools resolve them too (`include_curves`). A body that cannot handle a kind
  refuses it by its own code: mirror refuses helper geometry (`not_mirrorable`), the arrays a
  bezier and a helper line (`not_copyable`), boolean (`not_closed`) and split
  (`split_not_closed_shape`) every open kind. **Superseded by the #1131 addendum below:** the
  master single-object tools now resolve these kinds and refuse an unsupported edit by kind;
  this paragraph records the package-2 state, and #1131 closed the follow-up.
- **Shared preflights.** `resolve.require_unconstrained_items` is the one multi-object
  constraint gate (selection moves, a mirror that moves its sources). A constrained refusal
  names `list_constraints`, `remove_constraints` and, for a position lock,
  `unlock_object_position`. `constraints._require_lockable` is the one gate of
  `lock_object_position` and `add_constraint(FIXED)`: a group member (`group_member`), a
  locked layer (`layer_locked`), a hidden one (`not_selectable`).
- **Mirror without a copy refuses constrained sources** (and the plants of a mirrored bed),
  in the shared body, so the Mirror tool's Move mode refuses with a status message too: the
  reflection keeps the id, so a constraint stayed bound while the geometry changed under it.
  A copy carries no constraint and is allowed.
- **Conflicts name their constraints.** `commit_plan` ran the feasibility pre-check before the
  conflict scan, so an infeasible request was refused as `not_feasible`, naming nothing, and
  `replace_conflicting` never acted. Now an infeasible request names the constraints in its
  way (the trial-solve scan, or, when it names none, such as two FIXED locks against a new
  DISTANCE, the fewest constraints on the request's own objects whose removal makes it fit)
  as a `ConstraintConflict`; `replace_conflicting` removes them in the same step; the GUI
  offers its override dialog in these cases too. `not_feasible` remains when no removal
  helps. Both the agent and the GUI fail CLOSED when the scan raises
  (`conflict_scan_failed`, #1127; the GUI reports the refusal in the status bar).
- **GUI refusal texts per code.** Each operation module declares the codes its GUI-reached body
  raises (`cad_edits.FILLET_CODES`, `CHAMFER_CODES`, `OFFSET_CODES`,
  `curve_edits.CONSTRUCTION_*_CODES`, `editing.MIRROR_CODES`, `ARRAY_CODES`), and each tool
  maps every one to a translated status text through `core/tools/refusal_messages.py`
  (`message_for` never raises in a slot). `tests/unit/test_gui_refusal_messages.py` fails on a
  raised but undeclared literal code and on a declared code without a text. The arrays no
  longer swallow refusals; the journal pin tool checks a locked layer before its dialog opens.
- **Arrays.** A linear or grid array with `create_constraints` refuses
  (`clamped_constraints`) when the canvas edge pushes any copy back: its distance constraint
  could not hold. The path array measures the polyline exactly along its own vertices (200
  chords cut its corners), and the spacing rule is stated, not changed:
  `floor(usable / spacing) + 1` copies spread evenly over the stretch, so the gap equals the
  spacing only when it divides the stretch (the dialog's long-standing behaviour, kept for GUI
  parity).
- **Copies keep their links; one size measure, one tie rule.** Every link decision ranks
  plant-parents by one measure, `footprints.plant_parent_area` (the model area,
  `_compute_area_cm2`; never `boundingRect`, whose pen and selection-only margin made a fresh
  copy about 1 cm larger per side and let `find_smallest_bed_containing` disagree with the
  reconcile: a pasted plant changed bed on the next 1 cm nudge, round-3 review). The smallest
  parent that holds a plant's point wins (#443); an exact tie keeps the link the plant holds
  (`CanvasScene.decide_plant_link`, the one decision `BedMembershipChange` and `bed_link_change`
  ask, so every command, the drag, the arrow key and the agent's moves decide the same).
  A copy (paste, duplicate, mirror, the four arrays; `copied_parents=`)
  records, before the items are added, which created plant it linked to which copied parent,
  plants inside a copied group included; that is the link such a plant holds, re-stated on
  redo. So an equal copy laid over its original takes none of its plants (the mirror copy took
  all three at 300 cm, live on the exe), and a copied plant keeps its copied bed over the
  original at any size or turn. **A pasted plant that lands in a strictly smaller EXISTING bed
  goes there** (#443 smallest wins, for copies too): a bed copied with its plants onto a spot
  where a pot or a smaller bed lies hands the plants standing in it to that parent, and a
  copied nested pair (a big bed with a raised bed inside) keeps each plant in the inner copy.
  Undo gives each parent its children back in their order
  (`test_a_mirror_copy_over_its_original_takes_none_of_its_plants`,
  `test_an_array_copy_over_a_bed_takes_none_of_its_plants`,
  `test_a_copied_plant_landing_in_a_strictly_smaller_bed_goes_there`).
- **Curves and constraints.** `list_anchors`, `list_constraints` and the position lock
  find arcs and Bezier curves (they are not `GardenItemMixin`; the resolver said "No
  object"). `add_constraint` refuses a curve's anchor with that reason (`unknown_anchor`):
  the app's constraint tools do not pick a curve (`find_nearest_anchor`), and the solver,
  the drag solve and the dimension lines do not map one, so an agent's constraint on it
  would be neither drawn nor kept. A FIXED lock still addresses it, and
  `constraint_satisfied` answers a lock before it resolves anchors, so a locked curve lists
  `satisfied: true`; its `target_x/target_y` is its `pos()` (a curve drawn in place keeps
  local geometry around pos (0, 0)). Constraining arcs is a feature for the GUI and the
  agent together, not an agent-only path.
- **Journal photos.** A note refused after its dialog closed (pin tool or edit) deletes
  the photos that dialog copied into `journal_photos/`
  (`JournalNoteDialog.discard_copied_photos`); a note's earlier photo is never touched.
  Cancel deletes every copy the dialog made, OK deletes the copies the user replaced or
  removed and keeps the note's own (a refused save still takes it back), and a refused
  edit says so in the status bar, as a refused add does (round-3 review).
- **Boolean** refuses a shape with garden records (`tracking_records`, as the split) and a
  subtract whose second shape lies inside the first (`has_hole`: it made a keyhole polygon).
- **Trim** of a polygon or rectangle walks every corner once (the edge's start corner was lost
  when the removed stretch ended at the edge's end vertex).
- **Undo texts and results.** The create commands translate their labels
  (`commands.item_type_label`); `get_geometry`'s `child_count` counts a group's document
  members; a redone ungroup reuses the ranks of its first run.
- **Garden.** `edit_soil_test` treats a record with any `*_ppm` value as a laboratory test;
  an agent's harvest unit goes through `harvest_units.agent_unit_key` (the canonical keys,
  which are the English labels, in any letter case; anything else kept as given), never
  through the UI language's labels, which the dialog's `stored_unit_key` still reads.
- **Find & Replace** skips plants on a locked layer (as `replace_species` refuses them) and
  reports the skipped constrained and locked plants; an unknown species says that only the
  bundled database is searched. `find_objects` refuses an unknown `object_type` or `layer`
  with the valid values, so an empty list always means "nothing matched".
- **The vertex ceiling** `MAX_POLYGON_VERTICES` moved Qt-free to `core/polygon_limits.py`;
  the split and boolean refusals and tool descriptions are generated from it
  (`registry.doc_values`), so no text can name another limit.

## ADR-084 addendum: task status, propagation dates, crop rotation, amendments and the shopping list (#821)

Nine tools and five commands for data the GUI wrote straight into `ProjectManager`
(FR-AGENT-59 to 63). Decisions:

- **Two layers per area, as in the garden records (#820).** An operation checks what an agent can
  get wrong; the widgets call the body beneath it with a task, step, bed or row they already hold.
  The Tasks tab's existing tests mark `harvest:tomato` done on a plan with no such task, so a look-up
  in the GUI path would have broken them (and would have cost a full task generation per click). The
  bodies are `apply_task_status`, `apply_propagation_steps`, `replace_bed_records` and
  `apply_shopping_item`; each shares every other check (dates, statuses, the unchanged refusal) with
  its operation. The amendment preferences need no second layer.
- **Task ids.** An id is known when it is a manual task or one of the tasks the engine derives for the
  year before, of and after the plan day (and the year the id itself ends in, and the wall-clock year
  when the plan stands elsewhere: a live frost alert is dated on the wall clock, #859); the same
  generators the Tasks tab and `get_tasks` run. A manual task cannot be dismissed (the tab offers Edit
  and Delete; the refusal points to `delete_manual_task`), a calendar or propagation task cannot
  (`Task.dismissible`). "Already has that status" compares the stored state with the plan day: a past
  snooze is open, a done task stays done after its week (archived), and a snooze with another date is a
  change. The date of a done task and the snooze test use the plan day (`ctx.plan_date()`, the scene's
  day for a bare context), as `TasksView._mark_done` always did.
- **Propagation.** The key is normalised (trimmed, lower case) BEFORE the command takes its snapshot, so
  undo restores under the key execute wrote. The setter's `False` (inverted or unparseable dates) is now a
  refusal, and the command validates on construction so no invalid pair reaches the stack. A species is
  known when a plant of the plan has propagation data for it (`PlanState.propagation_species`), a step when
  it is one of `STEP_IDS`. An override whose stored dates are invalid (a hand-edited file) cannot be put
  back by undo through the setter, which refuses it: accepted, the reader ignores such a pair anyway (#415).
- **Crop rotation.** `set_planting_records` REPLACES the bed's records (the shape of `set_succession_plan`,
  no record ids). The new dict is built from the stored rows at the moment of the call: other beds' rows,
  rows that cannot be read and keys this code does not know are kept. Today's panel wrote
  `history.to_dict()`, which dropped every unreadable row; that data loss is gone. The panel passes the
  bed's records in stored order and an edit removes ONE equal record (a record has no id). The rule for a
  bed moved out of `GardenPlannerApp._is_bed_item` into `plan_data.is_crop_rotation_bed` (the app's method
  delegates); the history rebuild is `crop_rotation_history`, shared by the app's signal handler and the
  panel. A record accepts a year of 1900 to 2200 (the dialog's 2000 to 2100 is inside), an empty family and
  an empty nutrient demand; an `area_id` an agent gives in a record is ignored, a record's bed is `bed_id`.
- **Amendments.** `enabled_amendment_ids` null means "all", omitted leaves it (the tool maps omission to
  `OMITTED`, a private default hidden from the schema, as `create_object`'s `box_dx`); the issue's text is
  followed, and the description says so in capitals because an agent that sends `null` for "unspecified"
  would enable everything. The set of every id is stored as `None`, as the dialog does. The library list and
  its three groups come from `group_amendments`, moved out of the dialog into
  `services/amendment_loader.py`; the tool reports the English name.
- **Shopping list.** The read returns the rows of `ShoppingListService.build()` (the dialog's own list).
  The issue says "price optional"; one parameter cannot be both "leave" and "remove", so the tool has
  `clear_price` (the dialog clears on an empty or a negative entry, and keeps doing so). A negative price is
  refused by the tool. `SetShoppingItemCommand` patches only that item's key of the price table in `execute`
  and `undo`: `prune_stale_prices` writes the table outside the stack. `ShoppingListService.update_price`
  had no production caller and is removed (its tests run the operation), so the one G2 write of
  `set_shopping_list_prices` left is `prune_stale_prices`, which the issue says to leave alone.
- **The GUI behaviour that changed.** Every one of the listed actions is now an undo step and marks the
  document dirty through the stack (they did mark it dirty before, through the setter); a request that
  changes nothing does nothing, silently (before, a repeated "Done" rewrote the done date); an Edit in the
  crop-rotation panel no longer drops unreadable rows. Nothing else.
- **Not changed.** `FILE_VERSION`, the saved keys, `set_task_completion` (kept; it has no caller now) and
  the existing tools but `delete_manual_task`, whose sentence on completing and dismissing now points to
  `set_task_status`; the refusal text of `refuse_generated_task` still says the Tasks tab (a follow-up).

## ADR-084 addendum: the libraries outside the plan and the guilds (#822)

Twenty-two tools (FR-AGENT-64 to 68): plant lists, the favourites, the seed inventory, the
custom plants, the guild templates and the guilds in the plan. Decisions:

- **Two domains.** `libraries` (`ui/operations/libraries.py`, `agent_api/tools/libraries.py`,
  toolset `library`) holds the four stores that live in the app's data folder; `guilds`
  (`ui/operations/guilds.py`, `agent_api/tools/guilds.py`) holds the templates and the guilds in
  the plan. Reads of the guilds (`list_guild_templates`, `list_guilds`) and the three plan writes
  are in the `garden` toolset, `save_guild_template` in `library`.
- **The stores come from the context.** `OpContext` gained `plant_list_store`, `seed_inventory`,
  `plant_library` and `guild_library()` (a fresh `GuildLibrary`, because it reads its folders when
  built), each from the source's own attribute when it has one and from the app-wide accessor
  otherwise, and two refresh hooks (`refresh_seed_inventory`, `refresh_custom_plants`). No body
  calls a `get_...()` accessor, so a test injects a temporary store, and a panel hands the
  operations ITS store (the Plant Lists panel, the Seed Inventory tab and the Manage Custom Plants
  dialog build a small context over the store they hold).
- **`app_data` and not undoable.** Every library write is `effect="app_data"`,
  `undo="not_undoable"` with one shared reason, and its description says "NOT an undo step" and
  names the call that reverses it. This is the first use of the effect. The guild plan writes are
  ordinary `plan_write` one-step operations.
- **The question #816 deferred (option (c)) is answered.** `save_custom_plant` writes the
  app-wide library only. No tool edits a placed plant's species fields, `set_plant_details` and
  `set_object_properties` stay as they were, and `save_custom_plant` never touches the plan: a
  placed plant keeps its own copy of the species data, as the Manage Custom Plants dialog has
  always told the user. The GUI's own path is unchanged in effect: the Plant Details panel still
  writes the library and pushes its plan command (one undo step for the plan, none for the
  library, #559), but the library half is now the same operation, run with `trusted=True` because
  the panel holds a whole record including the provider fields (`source_id`, `data_source`, the
  raw payload) that the agent tool cannot set.
- **A GUI-only parameter an agent never passes.** `add_plant_list_entry`, `update_plant_list_entry`
  and `set_favorite` also take a finished species record (`species`, `refresh_species`) because a
  search result or a plant's snapshot has no catalogue key, and `save_custom_plant` takes
  `trusted`. G4 only requires the REQUIRED parameters, so the tools do not pass them; the
  descriptions do not mention them. One shared helper (`plant_species_of_item`) answers "which
  species has this plant" for both the panel and `item_id`.
- **Save semantics.** `save_seed_packet` and `save_custom_plant` take only the fields to change and
  a `clear_fields` list for the nullable ones (a null in a tool call cannot tell "keep" from
  "empty"). They do not refuse a request that changes nothing: there is no undo step to keep
  clean, and the Plant Details panel's save would otherwise be refused after the widgets had
  already changed the record it shares with the library. Every other change that would do nothing
  is refused, as the issue says for `set_favorite`. A value the dialogs cannot produce is refused
  (the seed dialog's year, quantity, temperature and day ranges; a species minimum above its
  maximum; an unknown enum key). The photo of a seed packet is never writable by a tool: it is a
  file the app attaches.
- **A write the store hides.** `PlantLibrary._save` swallows an `OSError`, so `save_custom_plant`
  and `delete_custom_plant` read the file back (`PlantLibrary.stored_record`, a reader), compare
  it as JSON (a tuple in the record must not look like a lost write) and refuse and roll the
  memory back when it differs. A record that cannot be written as JSON is refused before the
  library is touched, because its writer opens the file for writing first and would leave it
  truncated. `SeedInventoryStore.save` raises, so the seed
  operations catch it, restore the packet and refuse; `import_plant_list` removes a list the store
  inserted before its write failed.
- **`list_plant_lists` is its own operation.** `get_plant_lists` stays what it was (the resource's
  body, and the test that pins it as reachable only through the resource); the tool's operation is
  richer (the favourites flag, every entry id).
- **Idempotence.** Declared idempotent, with the repeat refused as "no change": rename, delete,
  `add_plant_list_entry`, `update_plant_list_entry`, remove, `set_favorite`, both deletes,
  `save_guild_template`, `add_to_guild`, `remove_from_guild`. Not idempotent: `create_plant_list`,
  `import_plant_list`, `save_seed_packet` and `save_custom_plant` (a call without an id adds one
  each time), `insert_guild`. The shared hint test compares plan state, which the library tools do
  not touch, so their repeats are run in `tests/integration/test_agent_libraries.py` and
  `test_agent_guilds.py` and named in that test's own-test set.
- **Guilds.** `insert_guild` runs the dialog's `prepare_guild` again from its parameters; the
  dialog keeps its preview and its inline error, then hands its answers (`request`) to the
  operation, which reads `auto_assign` from the project as the app did. `add_to_guild` and
  `remove_from_guild` keep what the menu did: they work on a plant inside a group and on a locked
  layer, a centre that joins another guild or leaves its own dissolves the old guild in the same
  command, and a centre cannot join its own guild. `save_guild_template` moved the editor's checks
  into the operation and takes `replace_existing` (the editor's "edit" versus "new or
  duplicate"); a bundled id is refused because `GuildLibrary.save` would otherwise write a
  shadowing user file. There is no delete tool (the app has no delete).
- **Gate numbers.** G2 for `PlantListStore`, `SeedInventoryStore` and `GuildLibrary` fell to zero,
  and for `PlantLibrary` to zero except `import_from_dict`, which is the plan load's sync of a
  plan's custom plants into the library (`ProjectManager._sync_custom_plants`, in `core`): a side
  effect of opening a file, not an action in the issue's table. G1: `GuildMembershipCommand` 4 to
  3, `execute` 57 to 54. G7: the plant-list menu, the seed tab's buttons and the custom-plants
  dialog's buttons are declared.
- **Tests never touch the user's data.** `tests/library_helpers.py` builds the four stores under
  `tmp_path` and swaps the singletons (`isolate_app_libraries`); the parity harness does so before
  it builds its app. The data folder redirect of `tests/conftest.py` still stands underneath.
- **No disk path in a result.** A refusal or a read never carries a folder: the import names only
  the exception class of an `OSError`, and a template file that failed to load has the template
  folders replaced by `<templates>`. Tests plant an error that contains a path.
- **Limits.** Text fields take up to 2000 characters (100000 for notes and descriptions), a guard
  against a runaway agent that no field a person types in reaches; the GUI logs a refusal, so the
  limits are far above what a dialog can produce.
- **A custom plant as a species key.** Its id works for `add_plant_list_entry`, `set_favorite` and
  `insert_guild` (as a template's suggested species, a `selections` value or the centre);
  `set_species` assigns bundled species only and refuses it. The app's "Load Custom Plant" button
  therefore has no agent route, and the tool descriptions say so (a test pins each claim).
- **Not done, on purpose.** `ProjectManager.seed_inventory` (a plan copy nothing writes, which
  `ShoppingListService` reads) is untouched, as the issue asks; the operations use the app-wide
  store the tab shows. The oddity is for the owner to decide.

## ADR-084 addendum: the File menu (#823)

Eleven tools and three named changes (tier B, package 3 of the parity epic). The decisions:

- **The write token covers every new tool, the four reads too.** `list_dxf_layers`,
  `list_printers`, `list_plan_templates` and `list_recent_plans` are `effect=read` but
  `gate=write_token`: they show files, devices and paths of the owner's machine, and
  `garden://examples` already leaves the owner's templates off the open surface on purpose
  (`examples_resource`: "intentionally excludes personal templates"). A reader without the token can
  still list the bundled examples through that resource. This is the rule for every new tool that
  names a file or a path on the owner's machine (§8.19, "Paths and the token"; the package-3 rules
  addendum below).
- **Pictures.** `export_png` and `export_svg` call `ExportService` through the operation and are
  `waits_for_sun_map` (the dispatcher runs them behind `SunExportGate.run_worker`); the GUI
  handlers wrap the same call in `run_gui`, so the wait dialog and `ExportCanceled` survive. The
  PNG has its own result model (`ImageExportResult`): `ExportResult.format` is a closed
  `Literal` and a field added to it would change four tools' published schemas. Bounds: dpi 72
  to 600, width 1 to 500 cm, at most 100 million pixels. The pixel bound is ours: Qt returns a
  null image without an error beyond what the machine can allocate, which would have painted
  into nothing.
- **One path resolver.** Every output goes through `resolve_export_path`. Its refusal for a
  missing folder is now an `ExportRefused` (a `ValueError` subclass with the code `bad_path`), so
  the message is unchanged for the four older tools and a new operation can make it an
  `OperationRefused`. A DXF to READ goes through `resolve_input_path`, built on the same base
  folder (`resolve_plan_relative`: the plan's folder, never the working folder): the name is used
  as given (the dialog offers All Files; `resolve_export_path` would rewrite the extension) and
  the file must exist. A template to open joins the same base folder (`resolve_plan_relative`) and is then
  checked by `validate_open_plan`, as `open_plan` does, so its refusal text stays the same.
- **The DXF import is one undo step, which it was not.** `DxfImportService.import_file` added
  the layers a file named to the scene while it parsed, outside any command: undoing the import
  left them, and a refusal after the parse left them too. It now leaves the scene untouched and
  returns the layers the items need (`DxfImportResult.new_layers`); the operation puts them in
  the same `CompoundCommand` as the items through the new `AddImportedLayersCommand`, which
  appends them at the bottom like `CanvasScene.add_layer` did and activates nothing
  (`AddLayerCommand` inserts at the top and activates, which an import must not do). This
  changes the GUI's Import DXF too: its Ctrl+Z removes the layers as well.
- **Printing.** `print_plan` prints to a named printer or the system's default with no preview:
  `GardenPrintManager.print_to(printer)` runs `_render_to_printer`, the routine the preview
  dialog also runs per page. A printer that cannot be opened is a refusal (the routine used to
  return silently). The printer is built by `open_printer(name)` of `ui/operations/files.py`, the
  one place a device is asked for and the seam the tests replace with a PDF-writing printer. File >
  Print keeps its options dialog and the preview: the user's last click in the preview is the
  print command, and the operation has no moment in which to open one. `include_grid` and
  `include_labels` are `None` by default, meaning what the canvas shows now, as the dialog's boxes.
  The page count is the dialog's own `tile_grid` of the page the printer was given.
- **Templates.** `save_plan_as_template` takes exactly one of `name` (the app's templates folder)
  and `file_path`; the target rule (`ProjectManager.is_forbidden_template_target`: the open plan's
  own file or a bundled example) is asked first and refused with the code `template_target`, which
  the GUI maps back to its translated text; any other failure of the write is `write_failed`. It does not
  flush the side panels: the menu entry does not, and a flush could dirty the plan. An
  existing template is replaced without a question, like every export. `new_plan_from_template`
  mirrors `open_plan` with `as_template=True`; a file that cannot be read is a refusal that keeps
  the load error as its cause, which the GUI shows in its own translated words.
- **The GUI handlers call the operations.** New Project (with the dialog's year), New from
  example and template, Save as template, the five exports, Import DXF and Clear Recent
  Projects run the operation after their dialog (`force=True` where the unsaved-changes question
  was asked first). New, Open, Save and Save As, whose tools exist, and Print declare their
  operation through `bind_action` without running it (their GUI paths keep the recovery offer, the autosave
  clean-up and the preview). The PDF dialog's progress bar is the operation's `progress_callback`, and
  its name field the operation's `project_name`: both are left out of the tool.
- **Exit is not exempted.** The issue asked for an entry with category `process`, but G4 accepts
  an exemption only for an OPERATION that no tool reaches, and Exit has none; an entry would be
  "exempted but is not an operation" and fail. The entry stays undeclared in the G7 baseline
  (the owner decides, here or later, whether `view_only` or a new category is right).
- **Known gap.** The PDF dialog's `project_name` is not a tool parameter (the issue's list has
  none); a tool call names the report after the plan.

## ADR-084 addendum: the plan's own settings (#833)

Location, canvas size, ruler guides, background images, seasons and the two permaculture
switches are fifteen operations in a new domain `plan_setup` (`ui/operations/plan_setup.py`, tools in
`agent_api/tools/plan_setup.py`, scenarios in `tests/parity/scenarios/plan_setup.py`). Decisions:

- **Toolsets** (the issue named none): location, seasons and the permaculture tools `garden`;
  the canvas size and the background-image tools `core`; the guides `cad` (a drawing aid).
  `create_season` is `effect=file` (it writes a plan file and rewrites the saved one), so it is
  `not_undoable` with that reason, not additive, idempotent (a repeat is refused: the file exists).
- **New commands** in `core/plan_setup_commands.py`: `SetLocationCommand`,
  `ResizeCanvasCommand`, `SetGuidesCommand`, `SetBackgroundImageStateCommand` (opacity, lock and
  scale together, labelled by what changed). None moves an object, so none needs the restack
  scans (`changes_ground_band`, `changes_containment` False). `CommandManager` marks the
  document dirty on every step, which fixes the two defects (the canvas size and the guides did
  not mark the plan changed).
- **Importing and removing an image use `CreateItemCommand` and `DeleteItemsCommand`.** The
  issue asked to test first whether they restore the image exactly: a round trip (import, remove,
  undo, redo, save, reload) compares the whole serialised image, and it holds, so no dedicated
  command was written (`tests/unit/test_plan_setup_operations.py`). The remove step's label is the
  generic "Delete item"; the import step's is "Create background image".
- **A background image's id.** The image had no id (`BackgroundImageItem` is not a
  `GardenItemMixin`, and giving it `item_id` would make every object tool see it). It now has an
  `image_id` (a UUID made at construction), saved as an ADDITIVE `image_id` key (older versions
  ignore it, no `FILE_VERSION` change); a plan saved before #833 gets fresh ids on load, and a
  placeholder (missing picture) keeps the id of its session only, because its raw record is saved
  as it was read. The issue said to stop and ask when no stable id exists; the brief of this
  package told the agent to take the recommended route instead.
- **`set_garden_location` REPLACES** the whole location (the dialog does), takes an extra
  optional `timezone` (the dialog's time-zone box; ADR-053 addendum, #945), and keeps a zone name
  already stored even when this machine does not know it. `get_garden_location` answers `null` for a
  stored location without numeric coordinates (`plan_place`), so a hand-edited plan cannot break
  the read model.
- **Guides.** A gesture (drag, drop on the ruler, the position prompt) works on a DRAFT copy held
  by the view and pushes ONE `set_guides` step when it ends; the scene's list is not touched
  mid-gesture and no command is pushed per mouse move. The operation has a parameter `bounded`
  (default true: a guide must lie on the canvas, as the tool's description says); the GUI passes
  false because a ruler reaches past the canvas edge and a user may drop a guide there. A new
  document now starts with no guides (they were left over from the old plan).
- **Calibration.** The two measured points lie `d` scene units apart where the image is drawn at
  `1 / scale_factor` units per pixel, so they are `d * scale_factor` pixels apart; the old code
  used `d` as pixels, which is right only for an image never calibrated before. The one function
  `calibrated_scale_factor` serves the context-menu flow and `calibrate_background_image`.
  The tool is not idempotent: the points are read on the image as it is.
- **`create_season`** takes `file_path` (default: next to the saved plan, `<name>_<year>.ogp`, the
  Season Manager's own suggestion, now one function), `keep_plants` and an operation-only
  `overwrite` (the GUI passes true: its save dialog has already asked). The checks the Season
  Manager makes (a saved plan, the year range) are shared; the rest are the file refusals above.
  The message box asking to open the new season stays in the GUI.
- **`create_food_forest_layers` is additive and NOT declared idempotent**, although a repeat is
  refused: the registrar's rule keeps `additive` and `idempotent` apart.
- **GUI refusal texts.** `plan_setup.refusal_messages()` maps the codes a dialog can still reach
  to translated sentences (`PlanSetup` context); an `unchanged` refusal is silent.
- **Not here.** The satellite background (#834, a network request). `resize_canvas` and
  `set_guide_lines([])` stay direct calls in the new-document path (`_new_project_document`), which
  is neither the user's Canvas Size action nor a guide edit: a new document has no undo history to
  join. The satellite import composes `ResizeCanvasCommand` (#834).

## ADR-084 addendum: actions that use the network (#834)

Five tools for the three things the app fetches on a user's request: the online plant
search and the species it applies, Permapeople companion data and the satellite background,
plus the offline catalog search the same dialog starts with (FR-AGENT-79 to 82). Decisions:

- **Three phases.** A network action is a `prepare_*` operation on the main thread (it
  validates, reads the keys from the settings and returns a request object of
  `services/network_fetch.py`), the fetch in a daemon thread, and an apply operation on the
  main thread. The tool handler calls both operations through `providers.call` (G4 sees both
  names) and runs the fetch with `agent_api/network.fetch_off_main`: one overall deadline
  (60 s for the plant databases, 120 s for a satellite mosaic of up to nine requests), and a
  cancel flag set on a timeout or a cancelled call (the server stopping) that the satellite
  fetch polls between tiles (`fetch_bbox`'s `cancel_check`). The abandoned thread's answer is
  dropped; nothing is applied after a call has ended. The thread is a daemon of its own, not
  anyio's worker pool (whose threads are not daemons), so a request still running when the app
  closes never holds the exit; stopping the server with a fetch in flight is tested. `MainThreadBridge`'s timeout is not
  lengthened: no request ever runs on the main thread. The apply operation checks again what
  it changes (the plant may be gone), so a plan edited during the fetch is refused cleanly.
- **The prepare operations are `effect="network"`, `not_undoable`.** The harness requires one
  `one_step` operation per tool, and phase 1 changes nothing. `store_companion_data` is
  `app_data`, `not_undoable` (it fills the app-wide cache, not the plan).
- **The keys stay in the request objects.** A prepare operation returns
  `PlantAPIManager` / `PermapeopleClient` instances (built from the settings on the main
  thread) or a `SatelliteRequest` whose key field has `repr=False`; no tool result model has a
  field that could hold one. Every fetch failure becomes `network_fetch`'s own sentence, never
  an HTTP library's text (a `requests` error names the URL, and Trefle and Perenual put the key
  in the URL). That leak was real below the tools too: `PlantAPIManager.search` logged the
  client's error text, URL and token included. The Trefle and Perenual clients now redact the
  credential (`plant_api/base.redact_secrets`) and no longer chain the original exception (a
  logged traceback would print it). A test fakes the failure at the `requests` layer and finds
  the key in no result, error text or log line.
- **Searches are token-gated (the issue's recommendation, taken).** Both searches change no
  plan, but each call spends the user's API quota; only a client the user allowed to edit may
  spend it. `search_plant_catalog` is offline and open. `search_plants_online` is declared
  `additive` (it changes nothing) and NOT `idempotent`: a repeat changes no state, but every
  repeat is another billed request, so it is not offered as retry-safe (the registrar's
  "additive tools are not idempotent" invariant holds as well).
- **The GUI runs the same operations.** The search dialog's OK calls `apply_species_record`
  (the spacing-override question is asked first, `species_override_conflicts`, and its answer
  is `apply_database_size`); the map picker's result goes through
  `apply_satellite_background`; the companion panel runs `prepare_companion_fetch`, then the
  fetch on a daemon thread polled by a timer, then `store_companion_data`, so the window no
  longer freezes during the request. The dialogs themselves stay.
- **The satellite import is one `CompoundCommand` of #833's commands**:
  `DeleteItemsCommand` for the old images, `ResizeCanvasCommand`, `CreateItemCommand` for the new
  one, so the restack flags and the bed bookkeeping are those commands' own. A calibration of a
  removed image is stopped first, as `remove_background_image` does. The apply also refuses a plan
  opened or started during the fetch (`plan_changed`: the prepare operation and the GUI capture
  `scene.document_generation`, the apply compares it, as `guild_actions.add_to_guild` does).
- **Area limits.** `MapPickerDialog` enforces only a degenerate-rectangle limit (each side above
  1e-6 degrees). The tool adds what a request needs: Web Mercator's latitudes, no antimeridian
  crossing, and an area whose picture gives a canvas `validate_canvas_size` accepts (0.5 m to
  1000 m a side), all checked in phase 1 before a billed request. Phase 3 checks the size of the
  picture it got against the same limits (a stitched mosaic can overshoot the area, and the
  map picker has no limit), so a canvas a saved plan could not reload is never made.
- **No key, no setting through a tool.** Refusals name the Preferences tab ("Online services")
  and never a key; no tool reads or writes a key or any Agent API setting.

## ADR-084 addendum: the package-3 rules (#821, #822, #823, #833, #834)

Package 3 has the same few shapes in several places. One rule each:

- **A refusal in the GUI.** A handler never shows `str(refused)` (the agent's English sentence,
  which names tools). It maps `refused.code` through an exhaustive `code -> translated text` map
  with `message_for`, whose generic sentence covers an unknown code. The maps are
  `files.refusal_messages()`, `plan_setup.refusal_messages()`, the main window's species and
  satellite maps, the guild template editor's and the Plant Lists panel's file map; the
  operation modules declare the codes (`network.APPLY_SPECIES_CODES`, `SATELLITE_CODES`,
  `guilds.SAVE_TEMPLATE_CODES`, `libraries.IMPORT_LIST_CODES`, `EXPORT_LIST_CODES`,
  `files.GUI_CODES`). The resolve helpers raise `OperationRefused` with a code at the source
  (`require_unconstrained` -> `constrained`; `resolve_layer`, `require_layer_name`,
  `resolve_read_item`, `require_unique_items`, `creation_target_layer`) and keep the agent's text,
  so a constrained plant in Search Plant Database is a status message. An AST guard enforces it
  (§8.19 says exactly what it scans).
- **Paths and the token.** A new tool whose result names a file or path on the owner's machine is
  behind the write token, reads included: `list_seasons` (file paths), `list_background_images`
  (the image's file name), `list_guild_templates` (`errors[].file`) and the four #823 reads. The
  open reads return ids and values only (`list_custom_plants` carries web image URLs,
  `list_seed_packets` only `has_photo`, `export_plant_list` species keys and notes). Tools shipped
  before package 3 keep their gate. A path a tool takes is joined to the plan's folder
  (`resolve_plan_relative`), never to the working folder. `resolve_input_path` (a file read as
  named, which must exist) serves the DXF import; the template, the background image and
  `create_season`'s target join the same folder but keep their own checks (`validate_open_plan`,
  `check_image_path`, the `.ogp` check), their refusal codes and their agent text.
- **The context a widget writes with.** A view or dialog runs the app's `OpContext`; one built
  without it logs an error and drops the write (`required_context`) and never makes a private
  context with its own undo stack. Library widgets use `library_context`: the app's context, found
  through the widget's window, with the widget's own store first, so an open Manage Custom Plants
  dialog follows a write in the Plant Details panel. `CanvasView.operation_context` keeps its
  fallback over the view itself (its own scene and `command_manager`, the app's undo stack in the
  app), documented in §8.19.
- **Containment.** The five #821 plan-data commands touch only `ProjectManager` data and are
  registered in `CONTAINMENT_NEUTRAL_COMMANDS` and the guard's named set
  (`test_plant_above_parent_stacking.py`), the deliberate decision the guard asks for.
- **Smaller rules.** Undoing a DXF import restores the layer that was active before it;
  `create_season` refuses an unsaved plan first, then the plan's own year and a year it links to
  another file (`year_exists`; writing that season's own file again is allowed); `.tif` images are
  accepted; `save_guild_template` reports `replaced` only for a template that existed;
  re-applying the same species resets a footprint resized by hand (`unchanged` only when nothing
  would change); Search Plant Database checks the plant before it asks about database values;
  unticking Have is "Mark shopping item as needed"; `search_plant_catalog` reads the context's
  custom plants; a folder named as a DXF is `not_a_file`.
- **Not done.** The Insert Guild dialog builds the guild command once for its own checks and the
  operation builds it again (a cost only, no behaviour). The GUI refusal maps stay beside their
  handlers rather than in each operation module (the texts keep their translation contexts).

## ADR-084 addendum: settings, the view state, the selection and the sun clock (#824)

Nine tools in three domains (`settings`, `view_state`, `sun_clock`): `get_app_settings`, `set_app_setting`, `get_view_state`, `set_view_state`, `get_selection`, `set_selection`, `set_active_tool`, `get_sun_clock`, `set_sun_clock` (FR-AGENT-83 to 86). None is an undo step; each write is declared `not_undoable` with its reason. Decisions:

- **The settings table is data, and decided by name.** `core/app_settings.py` lists Group A (adjustable), Group B (the Agent API's switches, its token and every API key) and Group C (not a choice). A test walks the `AppSettings` CLASS (never an instance: reading `agent_api_token` mints and stores a token) and requires every property in exactly one group, so a setting added later fails until someone decides. A Group B or C key and an unknown key get the same refusal sentence, so an answer never confirms a secret exists. Group C also holds `plant_grid_dimensions`, `unit_system` and `unit_profile`, which the issue did not list: the first is a tool's memory, the units are chosen as a whole profile (ADR-078/081) and wait for their own surface. `language` takes the five supported languages (the issue listed four).
- **View, tick and setting change together, in one place.** `app/view_controls.py` (`ViewControls`) owns every View-menu toggle, the tabs and `sync_menu_ticks`; `OpContext.view_controls` reaches it. The operations validate, store the setting through the `AppSettings` property and call it; the menu handlers call the operations (`_run_set_app_setting`, `_run_set_view_state`) and re-tick on a refusal, so a click on an entry that is already on cannot leave it unticked. Menu entries are declared with `bind_action(op="set_app_setting" | "set_view_state")`; the G7 and G2 baselines are lowered.
- **Fullscreen preview.** Entering it forces the grid, scale bar, labels and constraints off and remembers them. While it is on, a change to one of those four (a tool call, not a click: the menu is hidden) updates the remembered value, never the screen, and `get_view_state` reports the value the preview will restore. `fullscreen_preview=true` with a zoom or position is refused: the preview fits the plan itself 50 ms after it starts.
- **`unchanged` for a setting is judged against the stored value.** `set_app_setting` refuses a value the setting already has. `set_view_state` has no `unchanged` refusal (its toggles read the live view, which a user changes freely), so a repeat is harmless and the tool is idempotent.
- **Fit to a rectangle.** `CanvasView.fit_rect_in_view` and `fit_in_view` share one private body; the rectangle's zoom is clamped to the view's limits, the plan's fit is not (as before). The issue says `fit_in_view` re-reads its zoom from the view's transform; the code computes it from the viewport and the rectangle. `zoom_factor` therefore equals the transform's scale by construction, and a test compares them.
- **The selection is read and written in one module.** The operation contract bars `ui/operations` from reading the selection (`tests/unit/test_ui_operations_contract.py`); the two selection tools are the exception by purpose, so their accessors are in `ui/canvas/selection_controls.py`, imported only by `ui/operations/view_state.py` (a test pins it). `set_selection` is built from `select_by_id`'s `click_target`, `is_selectable` and `replace_selection` (its own `select_by_ids` rescans the scene for every id, which is quadratic for a long list, so ids are resolved from one pass); a request that selects nothing clears the old selection, so the answer is the whole selection. An id is parsed as a UUID and compared in canonical form.
- **Tools and ids.** `ToolManager.registered_types` lets `set_active_tool` refuse a `ToolType` that has no tool (activating one leaves no tool at all). The tool takes a lower-case name; every registered type is tested.
- **The sun clock.** `date` and `time` are ONE `set_datetime` of a naive wall reading, never two writes; the plan date is read through `OpContext.plan_date()` and the time from the tour's held reading while a tour holds the clock. One rule, `view3d.tour_holds_clock`, refuses the write (`tour_recording`) while a recording writes a file or any tour holds the owner's reading (`held_reading()`); a preview of a plain flight never holds the clock and refuses nothing. `get_sun_clock.tour_recording` reports the same predicate (review r1). `set_sun_clock` is declared not idempotent: a running animation moves the clock between two identical calls.
- **Smaller.** `get_view_state` and `set_view_state` report `toggles` as one map (view toggles and saved settings) so a write is always readable back. Entering a tab goes through the window's own `_on_tab_changed`. The Ctrl+1 to Ctrl+3 tab actions, the soil parameter box and the F11 key run `set_view_state` and are declared (`bind_action`, `bind_signal`, `declare_key`); Esc in the preview keeps its own branch (#829). Re-clicking the theme in use still re-applies it (System re-reads the operating system's scheme). Zoom In and Out pass the GUI-only `zoom_at_cursor`, so the view's own anchor decides (the point under the cursor stays, as master's `zoom_in` kept it); an agent's zoom keeps the screen's middle. `CanvasView.min_zoom` / `max_zoom` are `core/view_state`'s `MIN_ZOOM` / `MAX_ZOOM`, the one source. A zoom, centre or fit stops the preview's pending 50 ms fit (`ViewControls.cancel_preview_fit`). The auto-save interval takes only the menu's minutes (`SettingSpec.values`, `AUTOSAVE_INTERVALS`), refused `not_allowed` with the list, so the menu always ticks the stored value (review r1). The Preferences dialog keeps its single Save (a dialog is its own surface; its take-effect code is unchanged); the G2 sites left are its writes, the welcome checkbox, the update bar's skip, the tools' own memories and the plan-load settings. Skipped: nothing of the nine.

## ADR-084 addendum: the 3D workspace, photos and camera tours (#835)

Eleven tools (one read, ten writes; toolset `view`) over eleven operations in
`ui/operations/view3d.py`. Nothing here is on the undo stack, and nothing here changes what the
3D view draws.

- **One guard.** Every operation that needs the 3D view asks `_engine` first: it refuses with
  `CaptureRefused`'s own code and sentence (`workspace_capture.BLOCKERS`) instead of calling a
  setter that silently does nothing without an engine. The question is `capture_blocker()`
  WITHOUT `for_agent`, so the unseen engine `render_3d_view` may have started (#736) is never
  driven by a control. Controls pass while the view is `warming_up` or a tour is only
  previewed (the pane's own controls are enabled then and always worked); only a picture
  (`save_3d_photo`, `record_3d_tour`) waits for an idle pipeline, and those two ask the
  dispatcher to try `warming_up` again for a bounded time, as `render_3d` does (`timeout_s`
  30). `get_3d_state`, `set_3d_weather` (a stored choice) and `cancel_3d_recording` need no
  running engine.
- **A recording refuses everything else.** While a recording WRITES A FILE
  (`capture.recording_file`) every operation but the read and the cancel refuses `recording`:
  the run drives the sim clock and the camera. A preview in the Camera Tour dialog is not such
  a recording, so the pane's own controls keep working during one (no GUI behaviour changed);
  it still blocks a picture and a second tour. Since the merge with #824, the exception: a
  preview that moves the date or time refuses the Years Ahead entries and Sweep Day too (see
  "On the merge with #824" below).
- **`set_workspace_mode` and the tab.** The operation switches the mode and brings the Garden
  Plan tab to the front (`OpContext.show_plan_tab`), which the app used to do in a second
  connection on the three mode actions (removed: the operation is the one path, for Alt+1/2/3,
  the switch, View > 3D View and the tool). It is refused only when NOTHING changes: the issue
  said "already in that mode", but with another tab in front that refusal would leave an agent
  unable to bring the 3D view back, so that case switches the tab and says so
  (`garden_plan_tab_switched`). The engine starts on the main thread inside the call; the
  result reports `engine_state` and the description tells the agent to poll `get_3d_state`.
- **No `fetch_off_main`.** A camera tour is a main-thread `QObject` paced by the event loop one
  frame at a time (`TourRecorder`), so there is no blocking work to move to a daemon thread and
  nothing for a deadline to cut off. `record_3d_tour` starts the recorder and returns; the
  coordinator keeps the recorder (and the writer, parented to the coordinator and deleted when
  the run ends), the progress and how the last run ended (`WorkspaceCaptureCoordinator.tour_progress`,
  `last_tour`: counts only, never the writer's message, which names the file). The same-plan
  rule is the coordinator's own: a replaced document cancels the recording
  (`document_changed`). A photo is one frame on the main thread like `render_3d` (30 s hop).
- **Camera keys.** `keys` are `{eye, target, fov_deg}` in scene centimetres, the convention of
  `render_3d_view`, and become `CameraKey`s. `path` flies a `CameraPath`; `held` a `HeldCamera`;
  `orbit` a `DroneOrbit`, whose pose is a ground target, a distance and two angles, derived
  from the key (the eye is recovered exactly): the target must be ON THE GROUND (height 0) and
  the camera must look down within `orbit_pitch_range`, both refused with the fix. An orbit
  eases in and out, as the dialog's default does. With no keys an orbit or a held shot starts
  from the owner's own view (the dialog's defaults). Not offered: a time-lapse (date or time
  ranges), the video quality, and the plan's saved tours (#737); the dialog keeps them.
- **The weather is plan data.** `living.weather_chosen` stores a concrete weather with the plan
  (`set_plan_weather`, which marks it changed), and never as an undo step. `set_3d_weather` is
  therefore declared `plan_write` and `not_undoable` with that reason, not `view`: the issue's
  "nothing here changes the plan" is true of every other tool here.
- **The years ahead are the sun clock.** `set_3d_years_ahead` moves the one `SimClock` (the
  plan date of every view); each call adds to the current date, and 0 returns to the date before
  the first jump. `get_sun_clock` belongs to #824, which this package does not contain, so the
  test reads the clock itself.
- **Reads that cannot say.** `get_3d_state` is open and carries no file name or path; how the
  last tour ended is a count and an outcome (`finished`, `cancelled`, `failed`), the reason
  stays in the log. The tools that take or return a path (`save_3d_photo`, `record_3d_tour`)
  are behind the token and resolve against the plan's folder (`resolve_export_path`, and
  `resolve_plan_relative` for the PNG folder); a photo keeps .png, .jpg or .jpeg and a video is
  .mp4.
- **The pane's controls run the operations.** `Workspace._run_operation` runs one with the app's
  context (`workspace_context`: the app's own, or a context over the workspace and its clock when
  it stands alone), drops a refusal (the operation's sentence is the agent's) and the caller
  re-syncs the control, so a switch refused during a recording shows what is. Save Photo keeps its
  file dialog and maps the refusal code to its own translated text. The photo row's sliders and
  grade now follow the settings when the agent sets them, so a later slider move cannot undo them.
  The coordinators take the workspace's `operate` callable; one built without it does nothing.
- **Show in Plan** is declared view-only: it centres the plan (switching 3D to Split) and selects
  nothing, and #824's `set_selection` is not in this package. The Camera Tour entry is view-only
  (it opens the dialog, whose buttons keep their own wiring).
- **On the merge with #824.** Show in Plan stays view-only: it selects nothing, so
  `set_selection` is not its operation; an agent gets the same view with
  `set_workspace_mode("split")` and then `set_view_state(center_x, center_y)` (or
  `set_selection(item_ids, center=true)`, which also selects). Every write of the shared sun
  clock follows ONE predicate, `view3d.tour_holds_clock` (review r1 collapsed the two):
  `set_sun_clock`, `set_3d_years_ahead` and starting a day sweep are refused
  `tour_recording` while a recording writes a file or a tour holds the clock
  (`capture.held_reading()`), a preview that moves the date or time included, because the
  tour puts the owner's reading back when it ends. A preview of a plain flight holds
  nothing and refuses no clock write. The 3D tools meet a file recording first, as
  `recording` (`_engine`); `get_sun_clock.tour_recording` is the same predicate. Pinned by
  `test_an_agent_recording_refuses_the_sun_clock_and_years_ahead_until_it_ends` and
  `test_a_preview_that_moves_the_clock_refuses_years_ahead_and_a_sweep`.
- **Review r1: the owner's side of a recording and of a photo.**
  - *Save Photo* passes the GUI-only `while_busy`: the owner's photo renders whenever
    the view is shown, as `write_photo` always did, while the pipeline is busy
    (`warming_up`: an animation, a forge) or a tour is previewed. An agent's photo still
    waits for an idle pipeline. Every refusal code has its own translated text
    (`photo_refusal_messages`, `SAVE_PHOTO_CODES`).
  - *An agent's recording is the owner's to see and stop.* While `recording_file` is set
    the pane shows `RecordingNotice` (`ui/view3d/workspace_recording.py`): progress,
    whether it waits, and Cancel, which runs `cancel_3d_recording` (its codes:
    `CANCEL_RECORDING_CODES`). A pane control refused with `recording`
    (`Workspace._run_operation`, View > 3D View) highlights the notice and says so in
    the status bar (`Workspace.recording_status`).
  - *A hidden view pauses a recording.* `get_3d_state` reports `paused` and
    `paused_reason` (`view_hidden`, `no_frame`; the recorder's `paused_changed`). An
    agent's `set_view_state(tab=...)` that would hide the pane, or its fullscreen
    preview (which hides the strip with the notice and Cancel), is refused `recording`;
    the owner's Ctrl+2/Ctrl+3 and F11 pass the GUI-only `hide_recording` and a tab-bar click
    is not an operation, so the owner can still switch: the status bar says the
    recording waits, and clears when it goes on.
  - The photo row re-syncs its sliders and grade after a refused change.
  - Review r2: `record_3d_tour` is refused `fullscreen_preview` while the preview is on (it
    would start a recording whose notice is hidden); the notice says "moves the plan's
    date" only for a tour that holds the clock (`held_reading`), and a refused Cancel's
    reason shows above the run's own text until the next frame.
- **The exe dogfood at 5c6976c4 (#824, #835).**
  - *An operation never opens a window, also through a tool's activation.* Fillet and
    Chamfer asked for their radius / distance in a modal dialog when activated, which held
    the main thread and every later agent call. `ToolManager.set_active_tool` and
    `CanvasView.set_active_tool` take `prompts`; `set_active_tool` passes `prompts=False`
    (`BaseTool.prompts_allowed`), so the tool keeps the stored value; the owner's own pick
    still asks. A test activates every registered tool with every modal entry point recorded.
  - *Names in sentences are tools.* A test reads the P4 refusals, tool descriptions and field
    descriptions for tool-shaped names and requires each to be registered
    (`tests/unit/test_p4_tool_names_in_text.py`; the sweep's refusal named a tool that does
    not exist).
  - *Refuse up front.* `record_3d_tour` writes and removes a probe file in the target folder
    (`not_writable`) and refuses an empty `file_path` (as `save_3d_photo` does); a failed run
    reports `last_recording.reason` (`write_failed`, `frame_failed`; a code, never the
    writer's message). `set_sun_clock` takes only `YYYY-MM-DD`. The P4 tools' switches are `StrictBool`, as
    `set_app_setting` refuses `"true"` for a switch.
  - *Non-finite numbers.* Every P4 float is checked with `math.isfinite`. A JSON client
    cannot send NaN: the MCP clients serialise it as `null`, which is "not given", so the
    dogfood's `duration_s=NaN` arrived as the default; the operations refuse a real NaN.
  - *A busy main thread says so.* `MainThreadBridge.run_on_main` raises the same
    `TimeoutError` with `busy_message` instead of an empty text, also when the call
    completes in the moment after the wait gave up. `get_3d_state`, which an agent polls
    while the engine starts, waits up to 30 s: that wait holds one server worker thread,
    and reads queued behind a busy main thread run when the GUI is free.
  - *Kept as the GUI does it.* Leaving the hours-of-sun overlay or a sweep keeps the shared
    Hours of Sun map on (the Analyze menu ran the same code before #835); the description says
    so and names `set_sun_clock(hours_of_sun_map=false)`. A cancelled MP4 leaves no file, a
    cancelled PNG sequence keeps its frames; the texts now say that.
- **Review r5: each rule in the shared object (one action, one outcome).**
  - *The years-ahead origin* is forgotten by `GrowthJump._on_date` whenever the plan date
    moves to anything but the jump's own target (`_target`): the owner's sun-toolbar edit,
    `set_sun_clock`, the year animation and a tour's date range alike. The special case
    in the `set_sun_clock` operation is gone. Known cost: a time-lapse tour run after a
    jump ends the jump, although it puts the date back.
  - *A jump past 2999* stops in 2999 for the agent as for the +1/+3/+10 entries
    (`add_years(..., highest=MAX_PLAN_DATE)`); the result says `clamped`. A jump that
    cannot move at all is refused `unchanged` (no `date_limit` any more).
  - *No frost order (coordinator decision after review r6).* A red threshold warmer
    than the orange one was refused for a while (`frost_order`, round 5), first by both
    paths, then only by the agent. It is gone from both: the product on master stores
    the pair as given, the master test
    `test_preferences_save_commits_uncommitted_frost_edit_before_unit_switch` saves such
    a pair (orange 35 F = 1.67 C beside the default red 2.0 C), and GUI/agent parity
    outranks a validation the issue did not ask for. `set_app_setting` stores each
    threshold as given, as Preferences does.
  - *The write probe* runs after `capture_blocker()` (a warming-up retry writes no file),
    probes an existing PNG folder itself, and reports a missing folder as `bad_path`.
    It is ONE exclusive create of a uuid-named file, never `tempfile`: on Windows
    `tempfile` takes a `PermissionError` in a folder `os.access` calls writable for a name
    clash and retries up to `os.TMP_MAX` (2**31 - 1) names (CPython #66305), which hung the
    exe's main thread on `C:/Windows/System32` (pinned by a real deny-ACL folder test).
- **G7.** Every 3D control entry declares its operation, so the G7 counts went down; the
  merged numbers are in `quality/agent-parity-baseline.json`, the record (per-branch
  receipts from before the package was integrated contradicted them and were removed).
- **Evidence.** The default tier runs the real workspace on the stand-in engine
  (`tests/integration/test_agent_3d_control.py`, the parity scenarios, the real app over MCP in
  `test_agent_3d_control_app.py`). The real engine's mode switch, overlay, 1080p photo and a
  three-second MP4 are in `test_agent_3d_control_render.py` (render tier).

## ADR-084 addendum: constrained objects and group members (#825)

Issue #825 replaces two agent-only refusals with the GUI's own rules; the decision, the
evidence and the limits are in the ADR-036 addendum of #825. What it means for the
operations layer:

- **One body for a constrained edit.** `ui/operations/constrained.py` holds the shared
  preflight (`require_not_fixed`, `require_outside_groups`, `component_ids`) and
  `plan_constrained(ctx, primary, pinned=, scope=, tool=, follow_up=)`, which tries the
  edit and the committed solve (or, for the vertex writes, what the GUI's vertex editing
  does), measures every constraint of the component with one per-constraint residual
  (`constraint_presentation.constraint_residual`, every type) before and after, puts the
  plan back and verifies that it did, and returns ONE command (the edit, plus a
  `ConstraintFollowCommand` when the solver moved anything) for the caller to execute.
  The moves, the resize, the rotation, the vertex writes and `set_species` all go through
  it; a refusal leaves the plan and both stacks untouched.
- **The GUI keeps its paths.** The arrow keys, the Properties position fields and the
  drag still run `CanvasView._compute_constraint_propagation` (the live 1.0 cm solve);
  their remaining defects are pinned in `tests/integration/test_constrained_gui_matrix.py`
  and listed in the ADR-036 addendum, not copied. The Properties size fields now register
  their solve through `register_live_edit_with_solve`, the same `ConstraintFollowCommand`.
  `CanvasView.constraint_solve` exposes the committed solve's moves (its global
  convergence verdict is not a refusal criterion: it also counts pre-existing violations).
- **Results.** The nine tools return their own models, `EditWriteResult` and
  `ObjectsMoveResult` (subclasses of `WriteResult` / `ObjectsWriteResult` with
  `moved_objects`), so no other tool's published output schema changed. A known
  consequence: the shared `WriteResult.constraints_removed` field description still says
  every geometry write except delete refuses a constrained object; it is a shared schema
  text and is left for the integrator's decision (changing it changes every write tool).
- **Group members per operation.** `resolve_item`, `resolve_read_item` and `resolve_plant`
  take `allow_group_member` (default off), as `allow_journal_pin` did for #820; only the
  operations on the drill-down's list pass it. `resolve.group_pose_is_saved` refuses a
  member of a scaled or sheared group. `group_item.constrained_in_group_frame` is the one
  rule the drill-down and the agent share for a member that may not move.
- **Hypothesis on record.** The step-1 statement the issue asks for (hypothesis,
  prediction, abandon criterion) is the first paragraph of the ADR-036 addendum, written
  and committed before the matrix.

## ADR-084 addendum: the close-out (#826)

Issue #826 removes the scaffolding #813 kept, records the measured state and proposes an
amendment to the tool budget, which the owner accepted on 2026-12-02 (TD-046 closed). At the first measurement the original acceptance row "every G1, G2 and G7 count is
zero" was unmet (G1 60 constructions and 66 pushes, G2 48 writes, G7 378 connections and 57
key tables; TD-043). It supersedes the statements of the #813 addendum that describe the adapter
(`AgentProviders`, `STATIC_READS`, "#826 removes the adapter") and the shims; those
addenda stay as the record of what was built then.

- **The dispatcher type.** `agent_api/providers.py` holds `OperationDispatcher(run,
  capabilities, plan_date)`, the type of every tool module's `register(r, providers)`, of
  `build_server` and of `AgentApiServer`. `call(operation, **params)` hands the call to `run`
  (in the app `AgentHost.call_operation`: `OperationSpec.bind`, then `dispatch`). What a tool
  asks of the server besides an operation is a **capability**, from the closed set
  `CAPABILITIES`: `has("render_3d")` (without it `render_3d_view` refuses at call time, as
  before; the tool stays registered so the surface does not depend on the host) and
  `has("get_plant_lists")` (without it the `garden://plant-lists` resource reads the library
  store itself). An unknown capability name raises, so a misspelling cannot read as "absent"
  for ever. `plan_date` is a plain callable, not an operation, for the `plan-my-week` prompt's
  default date (without it, today). `AgentHost.build_dispatcher()` gives the app's dispatcher
  every capability and the context's plan date; `stub_dispatcher(**answers)` (`--selftest`,
  the surface snapshot, tests) has a capability only when it answers that operation. The module
  keeps its name and the handlers keep the receiver name `providers`: gate G4
  (`scripts/agent_parity_tools.py`, `DISPATCH_RECEIVER`) and the named-argument scan read
  `providers.call("<operation>", ...)`, so renaming them would have touched every handler and
  both scanners for no change in behaviour.
- **What was deleted.** The adapter class with its field Protocols, `STATIC_READS` and the
  field fallback; 127 one-line shims on `AgentHost` and 126 forwarders on `GardenPlannerApp`
  (with the helper re-exports `application.py` carried); `_build_agent_providers` and its
  forwarder, replaced by `AgentHost.build_dispatcher()`. The frost-alert slot, which had a real body, is
  re-homed as `GardenPlannerApp._on_frost_alerts_ready` (same body). `AgentHost` keeps
  `dispatch`, `call_operation`, `run_operation`, `build_dispatcher`, `op_context` and the
  server lifecycle; the window keeps `_setup_agent_api`, `_maybe_start_agent_api`,
  `_start_agent_api`, `_stop_agent_api`, `agent_api_running_url` and `agent_api_write_token`.
- **What keeps it deleted.** `tests/unit/test_agent_scaffolding_retired.py` asserts that no
  file under `tests/`, `src/`, `scripts/` or `installer/` references a scaffolding name (the
  shrink-only `quality/agent-scaffolding-baseline.json` of part 1 is deleted), and that
  neither class has a method with a shim prefix. A shim brought back under another name is
  caught by `tests/unit/test_agent_host_dispatcher.py` when its body, after trivial
  assignments and imports at most, ends in a call to the dispatcher's entry points,
  `OPERATIONS[...].fn`, an operation (as an attribute or a bare name, through one local
  alias) or the host: only `call_operation` and `run_operation` on `AgentHost` and the three
  lifecycle methods on the window may. That scan is a second net (a forwarder that branches
  or computes before its call, or an alias of an alias, is not seen); the guarantee is the
  exact-name gate, and review catches the rest.
- **The context stays on `AgentHost`.** The #813 addendum said #826 would move the one
  `OpContext` to `GardenPlannerApp`. It was **not** moved: `AgentHost` is now a small wiring
  object holding only the context, the dispatcher and the server lifecycle, so the reason for
  the move (the context next to the shims' owner) is gone, and the move would have rewritten
  about forty GUI call sites (`self._agent_host.op_context`) and the tests that read it for no
  change in behaviour. It remains possible as a later rename.
- **Tool budget: amended by the owner (2026-12-02; TD-046 closed).** The "Tool budget" row
  said about 110 tools. The owner accepted the measured surface instead: **there is no fixed
  number, and the toolset is the unit**; a client loads only the toolsets it needs
  (`?toolsets=core,garden`, #812), and with writes off it sees only the read tools. The
  surface at the close-out was 209 tools, 7 resources and 6 prompts with writes on (61 read
  tools); the live count is `tests/data/agent_api_surface.json`, and the README states it
  (237 / 67 at the time of writing). The epic started from 58 tools; each domain issue brought
  the GUI's actions over, one tool per shape of parameters, as the row's second sentence
  asks. Folding them further into table-driven tools would have made parameters depend on each
  other (the `oneOf` unions the "Naming" row rules out). A toolset is a convenience, never a
  permission.
- **The measured state** (parity baselines, the empty exemption list, one scenario per tool, the
  allowances) is recorded in §8.38 and in the dated snapshot
  [agent-parity-baseline-2026-12.md](../11-risks-and-technical-debt/audits/2026-12/agent-parity-baseline-2026-12.md);
  the remaining G1, G2 and G7 sites are listed there, site by site and by group.

## ADR-084 addendum: group A of the close-out baseline (#826)

Group A of the dated baseline snapshot is the user actions that changed data with no
operation and no tool. Each now has one operation that the GUI calls, an MCP tool and a
parity scenario; the G1, G2 and G7 counts went down with each.

- **The saved camera tours are offered (reverses "Not offered: ... the plan's saved tours"
  in the #835 addendum).** The reason is parity (#826): the Camera Tour dialog's Save Tour,
  Save Tour As, Rename and Delete change the plan as one undo step each, so an assistant gets
  the same four actions. `list_camera_tours` (open read), `save_camera_tour`,
  `rename_camera_tour` and `delete_camera_tour` (toolset `view`, `plan_write`, one step each)
  run the operations in `ui/operations/view3d.py`. They are plan data and need no 3D engine,
  so `_engine` is not asked and a recording does not refuse them. The parameters are the
  plan file's own fields (`SavedTour.to_dict`): the dialog saves with `**tour.to_dict()` and
  an agent writes what `list_camera_tours` reads. A request is read by
  `camera_tours.tour_from_request`, the strict twin of the file reader: the file reader
  (`SavedTour.from_dict`) puts a setting back into its range, while a request outside it is
  refused. Every tour `to_dict` writes comes back equal (pinned for every kind of tour). The
  dialog's "Replace it?" question becomes `replace`; the dialog passes `replace=true` after
  asking. The coordinator takes the app's operation context (`connect_tours(context)`) instead
  of a plan and an undo stack, and the dialog maps each refusal code to its own text
  (`TourDialog.tour_refusal_messages`). `record_3d_tour` is unchanged and does not play a
  saved tour by name. An agent passes the saved camera instead: the keys of a `path`, the
  `held` key (its motion `held`, the file's `hold`), and for an orbit one key whose eye it
  computes from the pose. Neither a time-lapse range nor a saved tour's duration default is
  taken by `record_3d_tour`; that would change an existing tool and needs an issue that names it.
- **The other four actions.** North (`get_north_orientation`, `set_north_orientation`,
  toolset `garden`) is the dialog's answer as a parameter; `normalize_north_angle` is the one
  validity rule. No read reported north except inside `measure_points`, and `PlanSummary`
  could not take a new field without changing an existing tool's output, so the read is its
  own tool. A reference point (`create_reference_point`, `edit_reference_point`, toolset
  `cad`) needs tools of its own: `create_object` carries no metadata and
  `set_object_properties` has no row for a reference point (its `kind` is outside the generic
  section), and changing either would change an existing tool. The dialog-free half moved to
  `ui/reference_point_model.py`, so no operation imports the dialog. The Plant Grid tool's
  commit is `create_plant_grid` (toolset `garden`, additive): the GUI's species record (an
  online one too) is passed as it is, an agent names a catalogue species; its checks
  (`prepare_plant_grid`) run before the tool asks whether to group, and the group question
  became `group`. The units are seven `set_app_setting` rows over the stored profile
  (`unit_preset` and six `unit_*`), each an `AppSettings` property, because the tool's value
  is one scalar and a custom profile is six; `get_app_settings`' description, which names the
  setting families, was left as it is (an existing tool's text).
- **The surface after group A:** 218 tools with writes on, 63 without (toolsets core 56, cad
  37, garden 62, library 20, files 17, view 24, settings 2). The baseline: G1 52 constructions
  of 31 command classes and 59 pushes, G2 47 writes of 37 kinds, G7 372 actions and
  connections plus the same 57 key tables.

## ADR-084 addendum: group C of the close-out baseline (#826)

Group C is the G7 entry points: GUI actions, connections and key tables not declared through
`ui/operations/binding.py`. Each of the 470 scan lines left after group A (476 first measured)
was classified by reading its handler.

- **What a declaration may say.** `view_only=` only when the handler changes nothing in the
  plan or in app data (a camera, a filter, a draft or preview held by a dialog or tool, a window
  that only opens). `op=` only when the slot ends in that operation or in the body it shares
  after its own input (`delete_items` for `delete_objects`, `add_soil_record` for
  `record_soil_test`, `apply_propagation_steps` for the propagation dates), as the Garden
  menu's soil entry already did. A handler that builds its own write stays undeclared until
  group B routes it; a write with no operation stays undeclared and is listed as a gap. A
  loop whose buttons differ (the Plant Grid's, the constraint toolbar's) is split by button.
  The Esc rule of `GardenPlannerApp` and `CanvasView` is view-only, like picking another
  tool: both end the active tool through the `deactivate` the agent's `set_active_tool` runs;
  the Esc inside the Text and Callout tools' own `key_press` settles the note and stays
  counted. This classification is the agent's call under the owner's authorisation of the
  autonomous #826 run, open to the owner's overruling.
- **Edit > Undo and Redo run the operations.** Their handlers called the command manager
  directly; they now call `ui/operations/history.undo` and `redo` on the app's context, keeping
  the can-undo check and the status texts, so nothing visible changed.
- **`core/` imports the helper locally.** The layer rule forbids a module-level `ui` import in
  `core/`, so a tool's `key_press` imports `declare_key` inside the function, as `core/tools`
  already imports its ui adapters. Moving `binding.py` to `core/` was not chosen: it builds a
  `QAction` and belongs with the GUI.
- **`bind_signal` takes a signal as the slot**, as `signal.connect` does (three connections
  forward to a widget's own signal).
- **Arming a tool is view-only only for a tool that does not prompt on activation.** Fillet
  and Chamfer open a prompt that writes the tool's memory; their toolbar buttons stay counted,
  and `tests/unit/test_tool_arming_declarations.py` checks the wiring (what it covers and
  what it does not see: [§8.9.23](../08-crosscutting-concepts/README.md#8923-a-gui-entry-point-declares-its-operation-gate-g7-815-adr-084)).
- **Result:** G1 and G2 unchanged; the counts, the blind-scan floors and the per-site list of
  what stays are in the group C section of
  [the baseline snapshot](../11-risks-and-technical-debt/audits/2026-12/agent-parity-baseline-2026-12.md).

## ADR-084 addendum: group B of the close-out baseline (#826)

Group B is the GUI handlers that built their own write although an operation existed (85
G1/G2 sites). Three areas did it, merged into one branch: B1 (the window's File, layer,
succession, weather and update handlers, the Layers panel, the Tasks tab, the Welcome and
Preferences dialogs, the sun toolbar's hidden-plant menu), B2 (the Properties panel, Plant
Details, the canvas items' menus and the species helpers) and B3 (the arrow-key nudge, the
CSV exports, Attach Photo). Each handler runs its operation through the app's `OpContext`
and maps the refusal codes to translated text (`message_for`, never `str(refused)`).

**The policy calls (owner-confirmed on 2026-12-02).** They were made under the owner's
authorisation of the autonomous #826 run, and the owner confirmed calls 1 to 13 on
2026-12-02 (#1177's owner comment: "Group B policy calls 1 to 13: all confirmed as
implemented. Record them as owner-confirmed in the ADR-084 group-B addendum").

- **A locked layer is not deleted, in the GUI or by the agent.** Deleting a layer moves its
  objects, which the lock protects; `delete_layer` already refused it, and the Layers panel
  now shows "The layer is locked; unlock it before deleting it". This changes the GUI. The
  REPLACEMENT layer's lock is checked in `DeleteLayerCommand` itself, at construction and
  again on every execute, so the agent is refused too ("Cannot delete layer ...: its
  replacement layer ... is locked"). The window's handler keeps an earlier check only to
  show its translated status message. Corrected for #1174: this addendum previously said
  the opposite (that an agent could still move a layer's objects onto a locked
  replacement); the code never allowed it.
- **An unchanged request is silent in the GUI.** `rename_layer`, `set_layer_property` and
  `delete_layer` raise `OperationRefused` with the codes `unchanged`, `locked_layer` and
  `last_layer` instead of code-less `ValueError`s, and `set_object_layer` and
  `set_parent_bed` raise coded refusals; the agent's text is byte-identical. The GUI maps
  `unchanged` to no message (the Layers panel, the Properties panel, Find & Replace).
- **A live slider commits with the snapshotted old value.** The layer opacity slider
  previews live; its commit runs `set_layer_property(previous_opacity=)` with the drag's
  start, so one undo step restores it.
- **Keystroke merging is fold-and-discard.** Plant Details' spin drags stay one undo step:
  each tick runs `set_plant_details`, its step is folded into the gesture's first
  (`PlantInstanceEditCommand.absorb_applied`) and taken off with `CommandManager.discard`,
  which writes nothing. No second write path exists.
- **GUI-only keyword arguments keep the GUI's reach; no tool passes them** (the `while_busy`
  rule, so no tool changed): `set_layer_property(previous_opacity=)`;
  `add_manual_task`/`edit_manual_task(allow_untitled=)` (the Tasks dialog has always saved a
  task without a title); `set_succession_plan(plan=)` (the dialog's plan may name species
  outside the roster the agent's entry builder accepts); `open_plan(any_suffix=)` (File >
  Open offers All Files); `set_objects_layer(onto_locked=, allow_journal_pin=)` (the layer
  menus list a locked layer too, and a selected journal pin moves with the selection);
  `set_parent_bed(allow_group_member=)` and `apply_species_record(allow_group_member=,
  allow_constrained=)` (the drilled-down member and the constrained plant the panels reach);
  `move_objects(allow_journal_pins=, riders=)` (the nudge moves a selected pin and a
  background image by the same clamped offset). The two spellings `allow_journal_pin` and
  `allow_journal_pins` are both internal; they were left as their areas named them.

**What else changed.**

- **A new operation and tool, `set_objects_layer`** (FR-AGENT-99, toolset `core`): several
  objects onto one layer as ONE `MoveToLayerCommand` step, the capability the selection's
  Move to Layer, the Properties panel's Layer field, the item Properties dialog and Find &
  Replace's Apply need. The surface was 219 tools with writes on, 63 without
  (221/65 since the two #1141 read-backs).
- **Find & Replace's Apply** runs `set_objects_layer` with the two GUI-only keywords. A match
  inside a group or on a locked layer is skipped and counted in the status bar, as Replace
  species in the same panel skips one (the old command moved it); when every match is
  already there, no undo step is added (before: an empty one).
- **`export_csv(kind="shopping_list")` leaves out the rows ticked "Have"**, as the dialog's
  export did and as `set_shopping_item`'s description ("left out of the grand total and the
  exports") already promised. Read as a bug fix of the tool's output against its own
  contract; the tool's name, parameters and description are unchanged.
- **Attach Photo** in the pest, harvest and journal dialogs runs `records.attach_photo`, the
  check and copy the record operations run: a file that is no readable image is refused.
- **The arrow-key nudge** of a top-level selection is `move_objects`; the nudge defects pinned
  in #825's matrix are fixed (a constraint into a group is refused; a deformable partner keeps
  its vertex corrections).
- **The File menu runs its operations (part of #1162).** Open, Open Recent, Save and Save As
  run `open_plan` and `save_plan` (`force=True` after the unsaved-changes question,
  `any_suffix=True` for All Files); New and the template entries already ran theirs. Each
  entry's end state equals the tool's (`tests/integration/test_file_menu_equivalence.py`,
  `tests/integration/test_agent_file_actions.py`). `save_plan` ends a showcase after the file
  is written; an error there is logged and the save still counts.
- **One list of GUI-only keywords.** `core/operations.py`'s `GUI_ONLY_KWARGS` names every
  keyword an operation keeps for the GUI (this group's and the older `trusted`, `overwrite`,
  `project_name`, `progress_callback`, `bounded`, `refresh_species`, `species_record`,
  `while_busy`, `prompts`, `hide_recording`, `zoom_at_cursor`); gate G4 fails a tool call
  that passes one, or that spreads arguments into an operation taking one. The later
  drawing/panel-only optional keywords (`snap_contexts`, `panel_edit`,
  `gallery_category`, `item_type`, `clamp_to_canvas`) were left outside the list when this
  package shipped and are listed by #1176 PR (B) (see the final addendum).
- **The vertex menus** (Insert Before/After, Delete Vertex, Add Vertex Here) run
  `add_vertex` / `delete_vertex`; the vertex bodies' refusals carry codes
  (`geometry.VERTEX_MENU_CODES`, the agent's text unchanged) and each has its own text. A
  shape locked in place is now refused there.
- **The plan's weather is stored by `set_3d_weather`**; the window's `weather_chosen`
  listener is gone.
- **Smaller GUI changes.** A layer, task or bed removed while its control or dialog was open
  is said in words; File > Open refuses a path it cannot find before the load; Preferences
  stores its settings at Save; the Welcome and Preferences dialogs and the hidden-plant menu
  drop their write, logged, when they have no app context; Save ends a showcase inside the
  operation, after the file is written: an error there is logged, never a failed save.
  The CSV exports now write through `export_csv`, which gives the file the `.csv` suffix.
- **Moved to group D** (21 sites; owner decision items but the shared builder): the
  document path's `ProjectManager` calls and `main.py`'s `--benchmark-startup` switch (B1);
  the Properties panel's Position fields, Plant Details' species fields and the shared
  builder `build_species_command` (B2); the drawing tools' handover, the plant drop and the polyline
  auto-constraints (B3). Left counted: the drill-down nudge of one group member and the
  Camera Tour dialog's recording buttons (#1158). Each reason is in
  [the baseline snapshot](../11-risks-and-technical-debt/audits/2026-12/agent-parity-baseline-2026-12.md),
  whose "Owner decisions (group B)" list collects them.
- **Result:** G1 52 → 34 constructions (21 command classes) and 59 → 26 pushes; G2 47 → 34
  writes (27 kinds); G7 134 → 42 actions and connections and 12 → 11 key tables (15 key
  codes), with 92 declarations added.

## ADR-084 addendum: backlog follow-ups (#1112, #1117, #1125, #1131, #1141, #1146)

- **English undo descriptions (#1112):** `Command.english_description` and
  `CommandManager.undo_english_description` / `redo_english_description` return stable
  untranslated English strings for Agent API results (`undo_description`,
  `command_description`, `next_undo_text`, `next_redo_text`) while `Command.description`
  keeps the UI-locale translation for the GUI Edit menu. Pinned under the `de` locale in
  `tests/unit/test_agent_history.py` and over MCP in `tests/integration/test_constrained_agent_mcp.py`.
  A command module must not call `QCoreApplication.translate` directly: use the
  `english_command_descriptions` rule or the module's `_label` helper, so a new command
  cannot return the GUI's language to an agent by omission. The published `get_history`
  tool and `HistoryState` field descriptions were corrected to state the English contract
  (authorized by the issue's package-decision comment); no tool name or parameter changed.
- **Clean MCP schema validation refusals (#1146):** `AgentMCP.call_tool` (`agent_api/server.py`)
  catches Pydantic `ValidationError` (direct or via `ToolError.__cause__`) at the MCP boundary
  and formats one concise sentence per bad argument (argument name, value given, constraint;
  no multi-line dump or `errors.pydantic.dev` URL).
- **Align Top/Bottom match screen north/south (#1125):** `AlignMode.TOP` aligns to the
  northernmost edge (largest Y, visual top on screen) and `AlignMode.BOTTOM` to the
  southernmost edge (smallest Y, visual bottom on screen); `align_objects`'s docstring and
  `FR-AGENT-42` updated to match. **Owner decision:** the menu labels and the behaviour match
  what the user sees on screen; the pre-#1125 behaviour was the bug.
- **Read-back for propagation overrides and permaculture auto-assign (#1141):** added open read
  tools `get_propagation_dates(species_key?)` and `get_permaculture_auto_assign()` without
  modifying frozen `get_tasks`.
- **Pre-package-2 tools on curves and construction geometry (#1131):** all 13 pre-package-2
  tools now resolve curves and construction geometry (`include_curves=True`); `move_object`,
  `set_object_position` and `list_object_properties` handle all four kinds.
  Curves can be arranged and relayered. Construction helpers carry no layer.
  Unsupported edits report the resolved item kind and name an applicable tool where one exists.
- **Site tools follow-ups (#1117):** geographic `{lat, lon}` refusal reworded so it does not
  start with `{` (preventing empty MCP error text); multi-object site queries build a single
  one-pass `item_id -> object` index per call.

**Status:** shipped in v1.50.3 (PR #1185).

## ADR-084 addendum: laboratory soil tests (#1169)

- **A laboratory (ppm) soil test is a user action with its own tools.** The Soil Test
  dialog's Lab (ppm) page saves a `SoilTestRecord(mode="lab")` with `n_ppm` to `s_ppm`;
  `record_soil_test` accepts only the Rapitest kit scale and `edit_soil_test` refuses a lab
  record. `record_lab_soil_test` and `edit_lab_soil_test` (FR-AGENT-102/103) close the gap:
  both build the record through `services/agent/domain.build_lab_soil_record_for_agent`, run
  the same `AddSoilTestCommand` / `EditSoilTestCommand` the dialog runs (one undo step) and
  refresh the soil surfaces through `records.refresh_after_soil_write`.
- **One key table.** `models/soil_test.LAB_PPM_FIELDS` is the laboratory nutrient list the
  dialog's spin boxes and both tools read (keys, ppm range); a drift test pins it against the
  record's own `*_ppm` fields and the dialog's panel. The operations enforce the
  `core.sim_clock.MIN_PLAN_DATE`/`MAX_PLAN_DATE` plan date range; the dialog shows a stored
  date unchanged (an older out-of-range date survives an unrelated History edit, which sends
  the date only when the user changed it).
- **The dialog's lab-mode writes run the operations.** (**Superseded in part, #1190:** the
  rule that a record carrying ppm is written as laboratory "whatever page the dialog shows" is
  gone. The stored `mode` decides: a kit save stores no ppm, a lab save carries no hidden Kit
  value, a kit record converted to Lab stores no inherited kit levels while a laboratory
  record's paired levels survive an edit, and a History edit that turns a laboratory record
  into a kit one runs the explicit `convert_lab_soil_test_to_kit` operation, which the agent
  calls too and which reuses the kit reading checks; `edit_soil_test` keeps refusing a
  laboratory record or any record carrying ppm.)
  `GardenPlannerApp._open_soil_test_dialog`
  writes every answer whose mode is lab through `record_lab_soil_test`; the Save validates
  BEFORE the dialog accepts, so an empty ppm or an out-of-range date is refused with translated
  feedback and the entered values stay in the open dialog. The History tab's editor does the
  same through `edit_lab_soil_test` (a kit record switched to Lab converts when it names a
  reading and clears its kit levels; editing an existing laboratory record preserves or edits
  its paired levels through the GUI-only ``kit_levels`` keyword; a refusal is shown in the
  editor's own translated text and the editor stays open).
  The Save is declared `op=` in `ui/operations/binding.py`; kit mode with no readings keeps the
  shared record helper. Untouched stored pH/ppm readings keep their exact stored value (a
  measured 0.0 is not the blank sentinel, and 12.345 is not rounded by a one-decimal widget),
  so a notes-only History edit changes no reading. The operations' refusals are mapped to
  translated status texts (`GardenPlannerApp.lab_soil_refusal_messages`,
  `garden.LAB_SOIL_CODES`). `edit_soil_test`'s parameters and description are unchanged; only
  its `lab_record` refusal message names `edit_lab_soil_test`.

## ADR-084 addendum: the agent file path policy (#1175)

- **One path policy.** A tool declares its path parameters on its registration
  (`@r.tool(paths=(...))`); the registrar runs
  `services/agent/paths.check_agent_path` before the tool body and before any filesystem
  call. A colon after the drive specifier (an NTFS alternate data stream) and a
  drive-relative name (`C:foo`) are refused with `invalid_path`; a UNC path is accepted
  only when its host is this computer (`localhost`, `127.0.0.1`, `::1` or
  `socket.gethostname()`), and every other host and every `\\?\` / `\\.\` device path is
  refused with `network_path`, so an agent's path never opens an SMB connection to another
  host. The GUI's own dialogs do not run those refusals: a user who picks a network share
  there meant it. `~` is expanded; a relative path joins the plan's folder (or Documents
  for an unsaved plan), also for `open_plan`; a written file's suffix is forced after
  trailing dots and spaces are stripped (a photo's format too), and an existing file is
  replaced. In an Agent API call (`AGENT_CALL`, set by `AgentHost.dispatch`) a resolver
  re-checks the EFFECTIVE path after joining a relative or default name to the plan's
  folder, before probing it; a plan on another computer is refused, and `save_plan` with
  no path refuses the current remote plan. The photo destination (next to the plan), the
  season destination, every linked season file and the season's source plan are checked
  too, before they are probed or written. Every path-taking description states the rule
  from one constant per variant (`PATH_READ_RULE`, `write_path_rule`), and the drift test
  derives its tool list from `tests/data/agent_api_surface.json`.

## ADR-084 addendum: six corrected tool descriptions (#1181)

- **Descriptions corrected.** `get_app_settings` now names the unit settings and
  `skipped_version`; `set_view_state` no longer reports `fullscreen_preview` when the
  requested value equals the current one (a result-content fix; the return type is
  unchanged); `paste_objects`
  lists `ridge_only` and `nothing_created`; `save_3d_photo` lists `write_failed`;
  `render_3d_view` says the first call starts the 3D engine and keeps it ready for about
  two minutes at a cost of graphics memory, not data (also in section 8.19); and
  `new_plan` says the plan date follows the app's sun clock. No name, parameter or return
  type changed.

## ADR-084 addendum: a background image moves by tool (#1170)

- **`move_background_image(image_id, dx, dy)`** is the tool for the one user change that had
  none: dragging or nudging an unlocked background image. It pushes ONE `MoveItemsCommand`
  in the scene frame (x east, y north), returns the image view, and refuses an unknown id, a
  locked image, a non-finite value and an offset of zero. The image is not clamped, as the
  GUI's drag and arrow keys leave it free to overhang. A lone image's mouse drag keeps its
  live preview, resets to the gesture's start and commits through the same operation.
  `binding.py` has no declaration form for a mouse gesture, so G7 does not count it; the
  drag is not a menu entry, a signal connection or a key test.
- **A mixed selection shares the operation's command (#1188).** A lone image's drag commits
  through `move_background_image`; a drag that also carries objects builds the image's move
  with `background_image_move_command` (the operation's own validation and
  `MoveItemsCommand`) and runs it in the selection's one `CompoundCommand`. Section 8.9.23
  records it, pinned by `test_a_mixed_selection_drag_commits_the_image_through_the_operation`.
- **Delivered in the canvas follow-up package (#1170, #1174).**

## ADR-084 addendum: a locked layer protects what a bed carries and a paste restores (#1174)

Option A of Fable's P1-13: make the promise true instead of describing the hole.

- **A move may not carry a plant on a locked layer.** `move_object`,
  `set_object_position` and `move_objects` refuse with `carries_locked`, before any command
  runs, naming the plant and the layer. The mouse drag applies the same shared rule at
  mouse press (`require_carried_children_unlocked`), freezes the gesture and shows the
  translated status text, so the live preview cannot move the child and no undo step is
  pushed. The arrow-key nudge already runs `move_objects`, so its map gained the same
  text (there is no separate Move dialog in this app).
- **A delete with `contained_plants="delete"` may not remove a plant on a locked layer.**
  `delete_objects`, the Delete key and Cut (whose shared delete body takes the same answer)
  refuse with `contains_locked`; Cut leaves the clipboard as it was and pushes no undo
  step. `"keep"` stays allowed and detaches the plants, leaving them in the plan.
- **A paste may not restore a locked layer.** `paste_objects` and Ctrl+V refuse with
  `layer_locked` (the owner's decision of 2026-12-02; `create_object` keeps its own
  `locked_layer`). The check is the EFFECTIVE destination: the copied record's saved layer
  when it still resolves, else the active layer, so a stale id cannot slip a copy onto a
  locked active layer. It never reroutes a copy to another layer.
- **Descriptions.** The four tools named above and `delete_layer` gained one sentence each;
  `set_layer_property` and `delete_layer` needed no behaviour change because their promise
  is now true. The GUI change (a locked carried plant now stops a drag, a Delete and a Cut)
  is disclosed in the pull request.
- **Delivered in the canvas follow-up package (#1170, #1174).**

## ADR-084 addendum: a plant's species changes only by applying a library record (#1168)

- **The #816 option (c) is refined, not reversed.** It deferred species-field writes to
  #822 because a per-plant species write would let one plant's record drift from the
  app-wide species. #822 shipped the libraries but no apply path. The owner's decision of
  2026-12-02 keeps the rule and closes the gap: there is **no** dedicated per-plant
  species-field tool. An agent edits species fields by saving the edited record with
  `save_custom_plant` (the library write is outside undo, #559) and then applying it with
  `apply_custom_species(item_id, plant_id)` (FR-AGENT-101), one undo step. A plant's
  species changes only by applying a library record (`set_species`,
  `apply_online_species`, `apply_custom_species`).
- **`apply_custom_species` keeps the panel's footprint semantics, for every caller.**
  Its path is the Plant Details panel's species-field edit: `merge_calendar_data` with the
  record's edited `family`/`nutrient_demand` kept, then `_species_resize_radii` and one
  `PlantSpeciesEditCommand`; a manual spacing override, a measured current spread or a
  hand-placed footprint keeps the footprint. The command also sets the item's species
  STRING (what the 2D and 3D renderers resolve), so applying a different record changes
  the picture, not only the metadata; one undo restores the record, the name and the
  radius. Load/Create Custom Plant use the same rule, so one library record cannot size a
  plant two ways. `merge_into_last` folds a spin drag's ticks into one step (GUI-only,
  listed in `core.operations.GUI_ONLY_KWARGS` with its reason).
- **The panel runs the same two operations.** Plant Details' species edit saves the
  edited record with `save_custom_plant` (as it already did) and calls
  `apply_custom_species` instead of constructing `PlantSpeciesEditCommand` itself (G1 for
  that class in the panel drops to zero; the lowered
  `quality/agent-parity-baseline.json` records it). Load Custom Plant, Create Custom and
  the Ctrl+K search apply a custom result through the same operation and declare
  `op="apply_custom_species"`.
- **Descriptions:** `set_plant_details` points at `save_custom_plant` +
  `apply_custom_species`; `save_custom_plant` names `apply_custom_species`. No other
  tool's published surface changed. The result of the apply lists the changed fields, the
  new radius and the custom-library record.

**Status:** shipped in v1.51.0 (PR #1189).

### Addendum — Backlog package (#1133, #1158, #1171, #1172, #1173, #1179, #1180)

- **Five new tools (237 total):** `place_plant` (#1179, unifying gallery/Plant Lists drops), `scale_polygon` (#1171, one-step polygon resize), `export_shopping_list_pdf` and `lookup_location_climate` (#1172), and `set_3d_camera` (#1173).
- **Authorized surface updates:** `delete_object` points to `delete_journal_note` (#1133); `add_constraint` accepts `TANGENT` (`EXCLUDED_TYPES` is now empty, #1171); `record_3d_tour` accepts `tour_name` (replaying saved time-lapse ranges), `time_lapse_start`/`time_lapse_end`, `quality` (`standard`/`best`), and `motion="hold"` alongside `"held"`, and `TourDialog`'s record buttons route through `record_3d_tour` (#1158).
- **Drawing drift & inline-suppression gate:** `PolygonTool` commits a ridge-bearing building and its roof ridge in one undo step (#1179). Inline suppressions (`# type: ignore`, `# pragma: no cover`, `# noqa`, `# nosec`) were removed from all files new to epic #810 and are now shrink-only gated by `scripts/check_inline_suppressions.py` against `quality/inline-suppressions-baseline.json` (#1180).

**Status:** shipped in v1.55.0 (PR #1217).

### Addendum — curve anchors and staged library edits (#1134, #1219)

- **`list_anchors` states what a curve anchor is for (#1134).** An arc's CENTER and
  ENDPOINT anchors serve snapping and coordinate reads, and a FIXED lock addresses the arc, but a constraint
  cannot attach to an arc or a Bezier curve: the GUI's picker skips curves and the solver
  does not move one, so `add_constraint` refuses a curve anchor with that reason. The tool
  description and `AnchorListResult` now say so; the refusal and the empty Bezier list were
  already pinned by `test_agent_constraints.py` and `test_constraint_operations.py`.
- **The Manage Custom Plants dialog stages through the same operations (#1219).** The
  dialog edits a private `PlantLibrary.copy_for_staging` copy; OK replays the difference
  through `save_custom_plant` / `delete_custom_plant`, Cancel/Escape/close writes nothing.
  The real library is never a second write path, and a failed commit keeps the staged state
  for a retry. `scripts/agent_parity_sources.py` lists `copy_for_staging` as a reader: it
  copies the store into a temp file and writes nothing to the real one.

**Status:** shipped in v1.55.1 (PR #1221).

## ADR-084 addendum: a type change reports its re-linked plants (#1135)

- **The owner has named this tool's result change.** `change_object_type` keeps its name,
  parameters and description's existing sentences; the description gains one sentence and
  its output model becomes `TypeChangeResult(PropertyWriteResult)` with an optional
  `relinked_plant_ids` (a list of the plants whose bed link the SAME one undo step
  changed). The field is optional and defaulted, so an older caller is unaffected.
- **The shared model is untouched.** `PropertyWriteResult` keeps its schema, so
  `set_object_properties` and `set_plant_details` publish exactly what they did before;
  the snapshot diff touches `change_object_type` alone. This is the `EditWriteResult` /
  `ObjectsMoveResult` subclass precedent (ADR-084's #816 section).
- **Where the list comes from.** `ChangeObjectTypeCommand`'s `BedMembershipChange` records
  the plants whose `parent_bed_id` actually changed; `reconcile()` clears the list, `undo`
  clears it again and `redo` replaces it, and the operation reads it AFTER execution
  (the command builds its membership on the first execute). The child-list "heal" path is
  not a link change and is not reported. A plant whose own type also changed in the same
  call can be in both `changed_item_ids` and `relinked_plant_ids`.
- **Pinned by:** `tests/unit/test_property_operations.py` (both directions, bed-to-bed,
  one undo), `tests/integration/test_agent_object_properties.py` (real MCP result), the
  G5 variant in `tests/parity/scenarios/properties.py`, and the schema guard in
  `tests/unit/test_agent_api_surface.py`.


## ADR-084 addendum: a plain helper under `ui/operations/` is not an operation (#1176 P1-9)

- **The directory is not the exemption; an `@operation` is.** G1 and G2 used to skip every
  file under `ui/operations/`, so a plain function there could build and push any command
  and no gate saw it (Fable P1-9, route G1-d). The scan now builds a call graph by name
  inside the directory: the roots are the functions decorated `@operation`, a reachable
  function's calls are followed, and a nested closure belongs to its enclosing function.
  A construction or push in a function no operation reaches is a finding, keyed
  `file::function::name` in the new `G1_operation_sites` / `G2_operation_sites` sections.
- **Existing counts never rise.** The new sections are separate from the command-class
  keys, so a widened scan cannot raise an existing number. `--update-baseline` and the
  pull-request rule may fill a section that is ABSENT from the base (the bootstrap PR);
  once the section is present (even empty), a new key is a new site and fails like any other raise.
  The graph follows only calls to functions defined in `ui/operations/` (a bare call or a
  `module.helper` call), never `ctx.save()`-style method names.
- **Measured sites (10, all GUI commit paths for now).** `curve_edits.register_curve_edit`,
  `constrained.register_live_edit_with_solve` (four sites), `objects.bed_link_command`,
  `objects.execute_combined` (two) and `records.journal_delete_commands`. They are recorded
  in the baseline and in the audit's group D; this part does not route them. The two named helpers account for six of the ten sites; the other four are
  the wider scan's honest measurement.
- **Pinned by:** `tests/unit/test_agent_parity.py` (a plain helper is counted, an operation's
  own work and a helper it reaches are not, a helper reached only from an unreachable
  helper is still counted, a store write is counted, the named live-edit sites are in the
  baseline, a method name is not a helper, a nested closure reaches its helper, and
  `--update-baseline`/the PR rule fill only a bootstrap section ABSENT from the baseline).

## ADR-084 addendum: the allow-list label gate and the P2 notes (#1177)

- **Scanner allow-lists are label-gated (P2 #5).** `NOT_A_CHOICE`, `GUI_ONLY_KWARGS`,
  `NOT_MANAGER_RECEIVERS`, `FOREIGN_RECEIVERS`, `NOT_STORE_MODULES`, each surface's
  `readers` and the new `GUI_ONLY_BY_DESIGN` list may not grow against the base without the
  owner's `agent-parity-exemption` label. `compare_allow_lists` reads the **base and head
  source** (never a file in the pull request's baseline), so a PR cannot approve its own
  entries; a list absent on the base is a new file, reviewed once, then gated.
- **G5 asserts the plan hash, not only the undo depth (P2 #8).** A not-undoable operation
  whose effect is not `plan_write` must leave the plan unchanged; a read must leave the
  plan, the app-wide libraries and every stored setting unchanged. Two accepted exceptions:
  `save_plan` prunes stale prices as maintenance (owner decision 2026-12-02; the operation's
  reason says so) and `create_season` links the new season file. The plan comparison ignores
  `agent_meta.is_dirty` and `metadata.modified` globally; `agent_meta.as_of_date` (the
  shared clock, ADR-053) only for `set_sun_clock`/`set_3d_years_ahead`, and
  `agent_meta.active_layer_id` only for `set_active_layer`, so a mutation to the other key
  is still a finding.
- **The Preferences API "Test" buttons run the network call on a daemon thread polled by a
  timer (P2 #15).** No 10-second freeze; the dialog cleans up on close, accept and reject.
  A second click cancels the first call's future and starts a new one; the first network
  request may still finish in the background, and its result is discarded.
- **A bridge call that times out before it starts is cancelled (P2 #16).** The queued slot
  claims the future with `set_running_or_notify_cancel()` before running the callable, so a
  timed-out write cannot land later; a call already running finishes and its result is
  discarded. Section 8.19 states the boundary.
- **Function-level cross-layer imports have a shrink-only budget (P2 #17).**
  `scripts/check_import_boundaries.py` counts them (350 today, in
  `quality/import-boundaries-baseline.json`); `--count` lists the per-file counts and
  `--update-baseline` only lowers the total.
- **The Linux-only mypy allowance for `services/agent/render.py` is removed (P2 #18)** after
  the file came out clean.
- **The documentation-only P2 notes:** the GUI-only-by-design list (§8.38), the accepted
  callout asymmetry (`box_dx`/`box_dy`), the remaining gate holes in one place, and
  `save_plan`'s prune in the operation's reason. The per-entry G7 check of the GUI-only
  list landed with #1177 (below).
- **Pinned by:** `tests/unit/test_agent_parity.py` (allow-list growth needs the label, a
  shrink passes, the GUI-only-by-design list), `tests/unit/test_agent_api_bridge.py` (a
  timed-out call never runs later), `tests/ui/test_preferences_dialog.py` (the main thread is
  not blocked, and a dialog closed, accepted or rejected while a call is pending cannot
  show its result), `tests/unit/test_import_boundaries.py`
  (the function-level count and the shrink-only budget), and `tests/parity/` (the plan,
  library and settings assertions).

The wider gate work of #1176 (P1-10, P1-11, P1-12) is NOT part of this change: the
pull-request rule refuses new keys in a present baseline section without the owner's label,
and the issue's instruction is to stop and report rather than weaken the gate. The findings
and the measured numbers remain on #1176 for a PR that carries the label or a new section.

## ADR-084 addendum: the GUI-only list checked entry by entry and P1-1's closing evidence (#1177)

**Status**: Shipped in v1.55.9 (2026-12-17; [PR #1275](https://github.com/cofade/open-garden-planner/pull/1275)).

- **The GUI-only-by-design list is guarded entry by entry now (P2 #1's remaining row).**
  `tests/unit/test_agent_parity.py::test_each_gui_only_by_design_entry_matches_its_g7_declarations`
  maps every one of the 11 names in `agent_parity_gui_sources.GUI_ONLY_BY_DESIGN` to its
  source evidence: the `view_only=` declaration (`bind_action`, `bind_signal`,
  `declare_event` or `declare_key`, counted), the still-counted raw G7 site (Exit's
  `qaction` and `connect:triggered`, the update bar's `connect:clicked`, the 3D
  compatibility and pane-message buttons' two `connect:clicked` sites), or the non-G7 anchor
  (`_offer_recovery`'s question box, `QPrintPreviewDialog`, the splitter's `splitterMoved`
  signal). The three sets must partition the list exactly; an entry that moves to an
  operation or loses its evidence fails. Section 8.38 states the same guard.
- **P1-1's closing evidence (2026-12-17).** Every follow-up #1254–#1260 is closed; step 2's
  Properties position (#1255), move/nudge (#1256), vertex/curve handles (#1257), drawing
  tools and plant drop (#1258) and polyline constraints (#1259) are routed. The measured
  baseline is in the audit snapshot's "P1-1 closing evidence" section: G3 is 0 and every
  remaining G1/G2/G7 site is in the audit with its reason (group D allowed-by-design sites
  and the owner-confirmed group-B items; the group-C G7 sites each say why they stay
  counted). The widened scans of #1176 (`g7_v2`, `G2_flat_writes`) are the next routing
  backlog under the owner's 2026-12-13 decision, not an unmet row of #826's P1-1. #1177 closes
  on this evidence; #826 and #810 stay with the owner, and the fresh Fable review runs after
  every P0/P1 follow-up closes.
- **Pinned by:** the per-entry test above, `tests/unit/test_agent_parity.py`'s list/test
  guards and `scripts/check_agent_parity.py`.

## ADR-084 addendum: an optional parameter reached, and one gesture made one step (#1252, #1259)

- **An existing tool's surface may grow only where an issue names it (#1252).**
  `delete_object` gained `delete_contained_plants: bool = False`; the parameter already
  existed on the operation, and the choice was a known parity gap rather than an exemption.
  The default preserves the old behaviour exactly, so an agent that does not send it sees
  no difference, and G4's optional-parameter allowance is unchanged (a planted probe proves
  it). The rules and refusals: section 8.38, "What this package measured".
- **A drawing gesture and its constraints are one undo step (#1259).** The polyline tool
  runs the `create_object` operation with its snap contexts, and the operation runs the
  create plus the `commands_for_polyline` constraints as ONE `CompoundCommand`. The two
  rules this brought - a drawn polyline is not clamped, and a locked active layer is
  refused - are recorded once in section 8.38; this addendum records the decision, not the
  detail. `emit_for_polyline` is retired, and the emitter's executor role moved into the
  operation, which is why `G1_stack_calls.execute` fell.
- **Not changed, and why.** The Properties panel's Position/Size/align fields (#1255) and
  the rectangle/circle/ellipse handover through `CanvasView.add_item` (#1258) are the
  audit's group-D state, with a per-site reason; routing either is an owner decision on its
  issue, not a rider on this one.
- **Pinned by:** `tests/parity/scenarios/objects.py` (the `delete_contained_plants` default,
  its explicit `False`, `True`, and the locked-plant refusal),
  `tests/integration/test_delete_one_undo_step.py`, and
  `tests/integration/test_auto_constraint_emit.py` (one step, the clamp, the lock, the
  degenerate shape).

## ADR-084 addendum: the vertex and curve handles run the operations (#1257)

- **One implementation for the handles and the tools.** A vertex drag's release calls
  `commit_vertex_drag`: it restores the pre-drag vertex locally (the live drag stays a
  preview) and runs `set_vertex`, so the move, the constrained release corrections
  (`apply_vertex_release_corrections` inside `plan_vertex_edit`) and a bed's membership
  reconcile are ONE undo step, identical to the tool. The midpoint click and the vertex
  menu entries run `add_vertex` / `delete_vertex`; a curve control-point drag's release
  restores the old geometry snapshot and runs `set_curve_geometry`. The existing
  `bind_action(..., op=...)` declarations on the vertex context menus stay; mouse
  gestures are not G7 entry points.
- **Refusals.** The operations' codes are mapped to translated status text
  (`vertex_menu_refusal_messages`, `curve_handle_refusal_messages`; declared as
  `geometry.VERTEX_MENU_CODES` and `geometry.CURVE_GEOMETRY_CODES`); a refused handle edit
  reverts the live preview, pushes no undo step and never shows the agent's English
  sentence. Constrained, fixed, locked-layer and group-member refusals are the tool's.
- **`curve_edits.register_curve_edit` is retired, not doubled.** It was a plain helper no
  `@operation` reached (the #1176 P1-9 `G1_operation_sites` finding). Routing the curve
  handle to `set_curve_geometry` deletes it; the baseline's two
  `curve_edits.py::register_curve_edit::*` keys are removed. G1 construction sites fell
  32 -> 31 (19 classes), G1 stack calls 23 -> 16 (the 7 outside
  `register_applied_with_membership` pushes are gone), and G1 operation sites 10 -> 8; G2
  writes and G7 are unchanged. `tests/unit/test_agent_parity.py`'s anti-vacuity floor is
  lowered from 32 to 31 with the count.
- **Pinned by:** `tests/unit/test_vertex_handle_operations.py`,
  `tests/unit/test_vertex_curve_handle_operations.py`,
  `tests/integration/test_handle_operation_routing.py`,
  `tests/unit/test_gui_refusal_messages.py` (both code maps stay exhaustive), and
  `tests/integration/test_constrained_vertex_equivalence.py`. No tool, parameter or
  parity scenario changes: the handle gestures call the operations that already had
  tools, so the published surface and `quality/agent-parity-baseline.json` only fall.

## ADR-084 addendum: catalogue region metadata and the plan region on the agent surface (#1250, #1251, ADR-091)

- **Additive only.** `search_plant_catalog` gains an optional
  `region: str | None = None`. Absent or null keeps today's result set and the meaning
  of `text` and `limit` unchanged. A supplied known region filters to records scoped to
  it plus unscoped records through `core.plant_regions.is_region_visible(
  record.get("regions"), region, True)`, the UI's one predicate; an unknown region is
  refused with `unknown_region`. Filtering happens before the limit and `total` reports
  the filtered count.
- **Result metadata.** The shared `PlantMatch` model gains `regions: list[str]` (default
  empty) and `region_match: bool | None` (default null). `search_plant_catalog` fills
  them from the raw catalogue record and the plan region
  (`region_of(ctx.project_manager.location)`): null when the plan has no region,
  otherwise whether the record lists it. Online search uses the defaults (no catalogue
  region metadata). `PlantSpeciesData` does not carry `regions` (ADR-091 item 5).
- **Published surface.** `tests/data/agent_api_surface.json` was regenerated with
  `scripts/snapshot_agent_surface.py --update`: in each of `writes_off`, `writes_on` and
  `writes_on_without_token`, `search_plant_catalog`'s description states the opt-in
  filter and where its value comes from, its `inputSchema` adds the optional `region`,
  and its `PlantMatch` output adds `regions` and `region_match`; the `writes_on`
  `search_plants_online` output's `PlantMatch` shows the same two additive fields. No
  tool or parameter is renamed or removed and no parity count rises; no
  `quality/agent-parity-baseline.json` number changes.
- **Plan-region fields on the setup tools (#1250, ADR-091).** The same additive change
  gives `set_garden_location` optional `region` and `region_source` parameters and lets the
  `GardenLocation` model carry `region: str | None` and `region_source` (default `unset`),
  so `get_garden_location` and the setup-tool results report them additively (the stored
  keys appear only when the location carries them; the model defaults show `null`/`unset`
  on a legacy location). No tool or parameter is renamed or changes meaning, and no parity
  count rises. Pinned by the `set_garden_location` `PHOENIX_USER` variant and the unknown
  `region` / bad `region_source` refusals in `tests/parity/scenarios/plan_setup.py` and by
  `tests/integration/test_agent_plan_setup.py` (round trip and one undo step).
- **Pinned by:** `tests/unit/test_network_operations.py` (no-region metadata, synthetic
  filter equal to the UI search with a foreign record excluded and unscoped kept,
  unknown region), `tests/integration/test_agent_network_actions.py` (real MCP default
  results plus fields, plan-region `region_match`, filter equal to UI, unscoped kept,
  unknown region refused), and the `search_plant_catalog` G5 scenario variants and
  refusal in `tests/parity/scenarios/network.py`.


## ADR-084 addendum: widened parity scans and the panel/drawing/drag routes (#1176, #1255, #1256, #1258)

**Widened scans, under new section names (owner decision, 2026-12-13).** A widened scan
does not raise an existing baseline section: it writes its counts under a new section
name absent from the base, so the existing bootstrap rule allows the first PR to fill it;
the old section is removed. Two scans landed under that rule:

- **G7 (`g7` -> `g7_v2`, #1176 P1-11).** `INPUT_SIGNALS` grew to 27 signals by gaining
  the 14 common Qt 6 input signals the first list missed (`pressed`, `released`,
  `returnPressed`, `textChanged`, `itemClicked`, `itemDoubleClicked`, `itemChanged`,
  `itemActivated`, `idClicked`, `checkStateChanged`, `currentRowChanged`,
  `currentItemChanged`, `selectionChanged`, `doubleClicked`), and G7 now counts overrides
  of `mousePressEvent`,
  `mouseReleaseEvent`, `mouseDoubleClickEvent`, `dropEvent` and `wheelEvent`. The new
  `declare_event("Class.method", op=... | view_only=...)` in `ui/operations/binding.py`
  declares an event override; the nine obviously view-only handlers (canvas wheel zoom,
  minimap press/release, calibration points, ignored date-field wheel, wipe line, Gantt
  row selection, gallery thumbnail press, panel header pin) are declared, and every
  data-changing handler stays counted in `g7_v2`.
- **G2 flat writes (`G2_flat_writes`, #1176 P1-12).** A new sub-scan counts direct
  attribute stores on plan receivers, `.metadata[...]` subscripts, collection mutators on
  scene/manager attributes and canvas items writing their own plan fields. Transient
  interaction/cache prefixes apply only to canvas-item receivers (never to a scene or
  project-manager write), and the command lifecycle/construction methods
  (`COMMAND_LIFECYCLE`, a tuple so the allow-list reader enumerates it) are excluded by
  one documented filter (`scripts/check_agent_parity.py::_flat_write_key`). Both
  `TRANSIENT_ATTR_PREFIXES` and `COMMAND_LIFECYCLE` are label-gated in `ALLOW_LISTS`;
  tests parse every real allow-list and prove growth of either list fails the unlabelled
  comparison. The dead `_show_properties_dialog` methods were already deleted in #1253.
- **Bootstrap rule.** `--update-baseline` and the pull-request comparison allow a key in
  a section absent from the base (and a missing renamed G7 section is written afresh by
  `--update-baseline`); once the section exists (even empty), a new key is a raise.
  This is the only gate change the owner decision required; there is no self-approving
  allowance and no exemption. The full before/after key lists are in
  `docs/11-risks-and-technical-debt/audits/2026-12/agent-parity-baseline-2026-12.md`.
- **P1-10 is the owner-decided PR (B), deliberately not in this package.** The owner's
  2026-12-13 split makes P1-10 a small follow-up PR. This package adds operation-only
  optional keywords that no tool passes: `snap_contexts` already existed, and
  `panel_edit`, `plant_category`, `item_type` and `clamp_to_canvas` are new. They stayed
  outside `GUI_ONLY_KWARGS` at that point because growing that list needs the owner's
  `agent-parity-exemption` label; sibling tests in
  `tests/unit/test_agent_parity_tools.py` guarded that no tool passed any of them.
  PR (B) settles the unlisted optional parameters (see the final addendum); no tool
  gains a GUI-only keyword.

**Properties panel Position and Size routing (#1255).** The Position fields call
`set_object_position(..., frame="geometric_top_left")` through the item's context. The
operation derives the delta from the geometric frame's top-left in scene coordinates and
runs the same shared move orchestration as the tool and a drag (bed children carried,
plant relinked, constraints solved, canvas clamp), one undo step; the refusal texts and
`fixed` handling are unchanged. The Size fields call `resize_object(..., panel_edit=True)`
- the panel keeps its own anchor (round items hold their centre; boxes grow from the local
origin) and its looser live-constraint solve, while sharing the operation's builders,
`ResizeItemCommand` and one undo step. `panel_edit` is deliberately outside
`GUI_ONLY_KWARGS` (allow-list growth needs the owner's label), so
`tests/unit/test_agent_parity_tools.py::test_no_tool_passes_the_panel_only_resize_keyword`
guards that no tool passes it. All five Size spin boxes (and the two Position ones) are
declared with `bind_signal(..., op=...)`; that lowered `g7_v2`'s raw `connect:valueChanged`
13 -> 6. Only the Name and text-content live edits remain registered at commit (group D
as recorded); the diameter/width/height/radii fields are routed. Pinned by
`tests/integration/test_properties_position_routing.py` (Position and Size real fields,
rotated rectangle, ellipse, locked-layer refusal, constrained solve), the constrained GUI
matrix and `tests/ui/test_properties_panel.py`.

**Drawing tools through `create_object` (#1258).** `RectangleTool`, `CircleTool`,
`EllipseTool` and `PolygonTool` finish through `create_object` (the arc tool's collinear
fallback too), so the house's linked ridge and a plant's category/date/permaculture layer
ride in the one create step and a locked active layer refuses like the agent. The GUI
Garden Bed polygon exposed that `GARDEN_BED` was rectangle-only in `creates`: it now also
accepts `points` for the free-form polygon the GUI draws while its canonical rectangle
entry stays the default, and `list_creatable_types` states both forms. A `ValueError`
the operation raises is logged and shown in the status bar rather than swallowed. The
circle tool's gallery category and the tools' undo labels cross as drawing-tool-only
optional parameters (`plant_category`, `item_type`), guarded by the sibling test.
`CanvasView.add_item` and `add_cancellable_item` are **not** routed: they remain the
Text/Callout placement pair (owner decision) and stay honestly counted by G1, with no
`build_create_command` / `commit_create_command` trampoline. Pinned by
`tests/integration/test_drawing_creation_parity.py` (including a test driving every
`(tool, object_type)` registered in `CanvasView._setup_tools` and the failure-reporting
case) and `tests/integration/test_backlog_package_workflows.py`.

**Drag and drill-down moves through `move_object` (#1256).** A lone object drag and both
the drill-down nudge and body drag call `move_object` after restoring the drag start; the
operation maps the scene delta into the member's group frame (PF-CAN-70) and carries the
member's bed children with its net scene delta. The drill-down arrow keys declare
`op="move_object"`. `clamp_to_canvas=False` is the drag's own optional keyword (guarded
like `panel_edit`), so a rotated member whose scene box is partly past an edge still lands
at its scene delta. A multi-selection drag keeps its live preview and shared per-item
deltas and commits through `move_command` plus `command_manager.execute` (its site stays
counted in `G1_stack_calls.execute`); `_update_plant_bed_relationships` does the same.
`apply_object_move` executes its command directly, so `execute_combined` is again a
helper no `@operation` reaches: its two command sites are honestly counted in
`G1_operation_sites` for the image-only selection path. Pinned by
`tests/integration/test_move_shared_body.py` (drill-down nudge, rotated-group drill-down
drag, refused lone-object drag, agent move), `tests/integration/test_group_drill_down.py`
and the bed-membership / reference-point drag suites.

**Measured baseline (master -> package, 2026-12-16).** The final G1/G7 counts, key
mapping and honest remaining call sites are recorded once in the
[baseline snapshot](../11-risks-and-technical-debt/audits/2026-12/agent-parity-baseline-2026-12.md)'s
"Final package baseline against master". No existing baseline key rose against the base
and the PR-mode `--exemptions-vs-base` passes with no labels.

## ADR-084 addendum: every operation parameter is accounted for (#1176 P1-10)

**Status**: Shipped in v1.55.10 (2026-12-20; [PR #1277](https://github.com/cofade/open-garden-planner/pull/1277)) after owner acceptance. The `GUI_ONLY_KWARGS` growth check still needs the owner's `agent-parity-exemption` label in PR mode.

- **G4 completeness (owner decision 2026-12-02, implemented by the 2026-12-13 split).**
  Every parameter of every non-exempt `@operation` must be either passed by at least one
  registered MCP tool or listed in `core/operations.GUI_ONLY_KWARGS` with a non-empty
  reason. Exempt operations are skipped; a missing or unreadable table reports its own
  scan error and skips the completeness pass so one defect is named once. The rule lives
  in `scripts/agent_parity_tools.py::check_g4`; the planted self-tests in
  `tests/unit/test_agent_parity_tools.py` add `sparkle: bool = False` to
  `reorder_layers` and prove an unlisted parameter fails, a listed one with a reason
  passes, a tool passing the parameter passes, an empty reason fails, and an exempt
  operation is skipped. The `reorder_layers` tool itself is unchanged.
- **The keywords the check found.** Seven parameters no tool passed were unlisted:
  - `add_plant_list_entry` / `set_favorite`: `species` renamed to `species_record_data`
    (tools pass `species=` to other operations, and `libraries.species_record` is a
    helper function). Its callers in `ui/library_actions.py`,
    `ui/panels/plant_lists_panel.py` and the unit tests follow the rename.
  - `create_object`: `plant_category` renamed to `gallery_category` (so it cannot
    collide with `place_plant`'s agent-facing `plant_category`) and `item_type` listed.
  - `create_object`'s `snap_contexts`, `resize_object`'s `panel_edit`, `move_object`'s
    `clamp_to_canvas` and `set_3d_walk`'s `preserve_pending_walk` listed with their
    reasons, replacing the stale "deliberately outside `GUI_ONLY_KWARGS`" comments in
    the operation docstrings.
  Every existing entry keeps its reason and no tool gains a GUI-only keyword
  (`delete_object`'s `delete_contained_plants` became a tool parameter in #1252).
- **Label gate self-test.** `GUI_ONLY_KWARGS` is in `ALLOW_LISTS`;
  `tests/unit/test_agent_parity.py::test_pr_mode_refuses_gui_only_kwargs_growth_without_the_label`
  drives `against_base` against a temporary git base and proves growth is refused
  without the owner's label and accepted with it. Agents never apply the label, and the
  PR that adds these seven entries reports the unmet label gate until the owner applies
  it.
- **Pinned by:** `tests/unit/test_agent_parity_tools.py` (the G4 completeness
  self-tests) and `tests/unit/test_agent_parity.py` (the PR-mode allow-list growth
  test), plus the existing sibling tests that prove no tool passes the drawing,
  panel, drag and walk keywords.

## ADR-084 addendum: the external tool surface stays client-configured (#1182)

**Status**: Accepted by the owner on 2026-12-21 ([owner decision comment](https://github.com/cofade/open-garden-planner/issues/1182#issuecomment-7911314533) on issue #1182);
documentation only — no Agent API surface, settings, port, token or tool changes.

**Problem.** A client that lists the MCP surface pays for the definitions of the tools it
lists in every session, whether it uses them or not. At the 2026-12-13 measurement the
surface was 237 write-enabled tools (239 in the 2026-12-21 snapshot, 67 read-only); the
full definitions were 1,021,876 characters (1,030,623 in the 2026-12-21 snapshot), about
255,000 tokens at 4 characters per token. Issue #1182 evaluated a gateway mode of three
meta-tools (option 1), MCP `tools/list_changed` (option 2), a skill plus call script
(option 3) and client-side configuration and deferral (option 4).

**Decision: option 4.** Keep the server as it is and configure it in the project that
needs the garden plan rather than in the client's user/global configuration, connect
read-only when reads suffice, narrow groups with `?toolsets=` and prefer clients that
defer or compress tool definitions. Per-tool approvals, the write-token gate, the
annotations, the parity gates G1-G7 and the surface snapshot are unchanged. The README's
"AI assistants" section carries the current figures, the measured client table and the
per-client project-scope guidance. A project file with a read-only (token-less) URL can
be committed or shared; with editing on the connect URL carries the write token, so the
README says to keep that entry out of version control (for example in `.gitignore`).

**Measured 2026-12-13** (first-turn input tokens, one fresh session and one trivial
prompt, server configured with 237 write-enabled tools vs without): codex-cli 0.177.4
12,694 → 16,809 (+4,115), opencode 2.4.6 11,819 → 12,279 (+460), agy 1.5.30
16,734 → 16,733 (−1; one uncontrolled run showed 28,585). Those clients defer or
compress tool definitions. Not measured, and outside the table: the cost of an actual
tool call (definition fetch plus result) and a client that loads the full definition
table.

**Gateway trigger.** Option 1 (gateway) is not built and remains the documented fallback:
if a non-deferring client is measured paying the full definition surface, open a gateway
issue with that measurement. Options 2, 3 and 5 are not pursued now.
`scripts/measure_agent_tool_context.py` and `tests/unit/test_measurement_scripts.py`
keep the surface measurement repeatable. ADR-092 point 14 keeps the Garden Assistant's
surface boundary; its two external-client status sentences (point 14 and Consequences)
carry inline supersession pointers to this decision.

## Addendum for #826 (2026-12-23) — final parity checks

**Status:** Shipped in v1.55.15 (PR #1302), closing #810 and #826 after owner approval on 2026-12-27.

The P1-1 closing evidence above and the owner's decision on #1177 supersede the
original all-zero target. Preserve each accepted count as a ceiling. Inventory
newly detected classes of sites separately and keep the comparison against the
previous scanner for existing keys. TD-043 tracks routing work. A site count does
not measure how many actions lack a tool. PR #1197 carries the two security exemptions
for address lookup (ADR-088). PR #1277 covers the GUI-only keyword table.

- The calendar and `weather_forecast` share one forecast holder, worker and cache.
  A refresh can send coordinates, so the whole tool including polling requires the token.
  A walk's pitch is independent of its heading. `set_3d_walk_pitch` uses the walk
  controller, which also handles vertical drags. Separate tools preserve existing
  signatures and descriptions. Both are non-undoable. See FR-AGENT-115 and FR-AGENT-116.
- Check every actual mover before committing a solve, including vertex changes,
  EQUAL size partners and carried plants. Refusal restores the preview. A successful
  drag includes follower vertices in the same undo entry (PF-API-30).
- G2 covers in-place changes. G3 counts property-command subclasses. G4 checks
  argument spreads, fixed literals and reuse of a GUI-only name on a different
  operation. G6 follows named dialog helpers. G7 covers more input paths.
  Section 8.38 gives the exact limits. Independent agents test the published
  interface and compare outcomes with the GUI. A reproducible mismatch needs a
  regression test and a fix.
- For a polygon preview the matching tool is `scale_polygon`. This corrects the
  historical `resize_object` example in the preview rationale without changing
  any preview exception.
