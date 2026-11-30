---
id: ADR-084
title: "Agent parity: every user action is one operation, reachable as an MCP tool"
status: "Accepted and shipped in [v1.43.5](https://github.com/cofade/open-garden-planner/releases/tag/v1.43.5) after owner acceptance (2026-11-29; issue #811, epic #810, PR #1065). Recorded only: issues #812 to #826 implement it."
refs: ["#810", "#811"]
---

# ADR-084: Agent parity: every user action is one operation, reachable as an MCP tool

**Status**: Accepted and shipped in [v1.43.5](https://github.com/cofade/open-garden-planner/releases/tag/v1.43.5) after owner acceptance (2026-11-29; issue #811, epic #810, PR #1065). Recorded only: issues #812 to #826 implement it.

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
| Naming | `verb_noun`. A plural noun means the tool takes `item_ids` and is still one undo step. `set_...` tools are idempotent. Parameters are flat and optional; no `oneOf` unions. |
| Tool budget | About **110 tools** in total (confirmed by the owner, 2026-11-09). One table-driven tool (`set_object_properties`, `set_app_setting`, `set_view_state`) is preferred over many near-identical ones; elsewhere one tool per shape of parameters. |
| Toolsets | Tools belong to named groups: **core, cad, garden, library, files, view, settings** (names confirmed by the owner, 2026-11-09). A client may ask for a subset in its connect URL; the default is all tools. This is a convenience for small clients, **not a security boundary**. |
| Gates | Seven gates, each a test in the required "Test" check, each with a test proving it fails on a planted violation. **G1**: commands are constructed and pushed onto the undo stack only inside `ui/operations/`; old sites are counted and the count may only go down. **G2**: the same for changes that bypass the undo stack (`ProjectManager` setters, `mark_dirty`, writes to app-wide libraries and to settings). **G3**: the generic property command is used only from one shared property table. **G4**: every operation has an MCP tool or a listed exemption; every tool's operation exists; unused exemptions fail. **G5**: every tool has a scenario run through a real MCP client; for writes the harness checks one undo step, that undo restores the plan, that redo re-applies it, and which commands really ran. **G6**: operations never reference dialogs or message boxes. **G7**: new menu entries, buttons, widget connections and key handlers declare the operation they trigger, or state that they are view-only and why; old undeclared sites are counted and the count may only go down. |
| Limits of the gates | G1 to G6 make it mechanically impossible to ship something that **changes data** without a tool, because they anchor on where data changes, a small countable set of places. An action that only changes the view (zoom, an overlay, the 3D camera) has no such chokepoint: **G7 only forces a declaration, it cannot prove the declaration true.** |
| Exemptions | An action that deliberately has no tool needs an entry with a category from a **closed list** and a written reason. CI fails when the list grows unless the pull request carries the GitHub label **`agent-parity-exemption`**, which only the owner applies; agents never apply it. The label is a visible barrier, not a lock: what counts is that the owner merges by hand. |
| Never exposed | No tool may read or change the Agent API's own settings (enabled, port, allow writes, token) or any stored API key. An agent must never be able to give itself access. |
| Compatibility | Existing tools keep their names, parameters, defaults, return types and description texts. Multi-object variants are new tools with plural names. The golden surface snapshot `tests/data/agent_api_surface.json` (written by `scripts/snapshot_agent_surface.py`, checked by `tests/unit/test_agent_api_surface.py`) lists every tool, resource and prompt as it goes on the wire, plus the server name and instructions, in three configurations (writes off; writes on with the token; writes switched on without a token, a `build_server` guard the app itself never reaches because it regenerates an empty token), so every change to that listing is visible in a pull request. It does not cover behaviour (what a call does, the per-call token check, transport security) or the initialize result; tool tests own those. It is valid for the toolchain it records (Python minor version, `mcp`, `pydantic`): Python 3.13 and later strip docstring indentation, which changes every multi-line description, so when the surface differs under a different toolchain the check says the difference may be the toolchain's instead of printing a diff; an identical surface passes whatever the toolchain. A regeneration caused only by a toolchain move (a lock refresh, a new CI Python) is allowed when the pull request says so, and is never combined with a source change to the surface. The one exception is the next row. |
| File-writing tools | **Owner's decision, 2026-11-09: yes.** `save_plan`, `export_pdf`, `export_dxf` and `export_csv` move behind the write token. Reason: without the token, any local program can make the app overwrite a file at a path of its choosing. Consequence, stated plainly: **a client connected without the token can no longer save or export.** This is the epic's one deliberate breaking change. Issue #812 implements it; until then the snapshot records the four tools as open. |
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
- Clients that connect without the token lose save and export once #812 lands.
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
  module's reads, then its writes) instead of the old "all reads, then all writes"; the golden
  snapshot sorts by name and is unaffected.
- **One decorator, three required fields.** `@r.tool(effect=..., gate=..., toolset=...)`, with
  `destructive=True` where it applies, rather than separate read and write decorators: the gate
  is then stated, not implied, and the same three words reach the operation registry of #813.
- **Annotations, all four hints stated.** `readOnlyHint` = `effect == "read"`;
  `destructiveHint` = `destructive`; `idempotentHint` = a read or a `set_...` tool;
  `openWorldHint` = `effect == "network"`. Absent hints would read as "destructive" and "open
  world" (the MCP defaults), so every tool states every hint.
- **Destructive set.** The tools that remove something, replace the open document or a whole
  stored record, or can overwrite a file: `delete_object`, `delete_layer`,
  `delete_manual_task`, `delete_vertex`, `new_plan`, `open_plan`, `set_succession_plan` (it
  replaces a bed's plan and deletes it with no entries) and the four file tools (an existing file
  at the given path is overwritten without asking). This extends the issue's list of five by
  `delete_vertex`, `set_succession_plan` and the file tools, for those reasons.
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
  skips the SDK's own JSON-schema checks of the arguments and the result (and logs a warning);
  the tool's own argument validation still runs. Overriding `list_tools` (public API) was chosen
  over rewriting the SDK's private list handler, which would have kept those checks at the cost
  of depending on SDK internals.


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
- **Dispatch by name, adapter kept.** Handlers call `providers.call(name, *args, **kwargs)`.
  `AgentProviders.operations` holds the app's `OperationDispatcher`; only that class routes a
  call, so bundles built field by field (`dict.fromkeys(fields, stub)` in tests and
  `--selftest`) keep answering from their own fields. `OperationSpec.bind` maps a handler's
  positional arguments onto the body's keyword-only parameters, so no handler changed its
  argument shape. An operation added after #813 (from `reorder_layers` on) has no provider field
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
- **`reorder_layers`.** The worked example: complete order bottom to top, as the issue
  specified (the description says `list_layers` lists top first); a new `LayerOrderResult`
  return model, because a new `WriteResult.action` value would have changed every write tool's
  published output schema.
- **One tool without an operation.** `list_creatable_types` reads a static, Qt-free table and
  touches neither the plan nor the main thread; giving it an operation would add a thread hop
  and break the hand-built provider bundles, which have no field for it. It stays a direct
  read until #826 removes the adapter; the parity gate of #814 should list it.
