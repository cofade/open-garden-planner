---
name: ogp-agent-parity
description: >
  Runbook for giving a user-facing action its MCP tool in Open Garden Planner (epic #810,
  ADR-084). Load it EVERY time a user-facing action is added or changed (a menu entry, a
  button, a context-menu item, a dialog, a panel edit, a key handler that changes data),
  and whenever you write or change an Agent API tool, an operation in ui/operations/, an
  OperationSpec in core/operations.py, or an AgentHost dispatcher path. It gives the eight
  steps with the complete worked example reorder_layers (operation, GUI handler, tool,
  unit test, real-MCP integration test, golden snapshot, docs), how to write a tool
  description, the pre-PR checklist and the common mistakes. Written to be followed step
  by step without any other context.
---

# ogp-agent-parity: one action, one operation, one tool

**The rule (ADR-084).** Every user action is ONE *operation*: a plain function in
`src/open_garden_planner/ui/operations/<domain>.py` that receives ids and values, performs
the change as exactly ONE undo step, and returns a plain `dict`. The GUI handler collects
input (the selection, a dialog's answer) and calls the operation. The MCP tool checks its
input and calls the SAME operation by name. There is never a second copy of the logic.

**Words.** *Operation*: the function plus its `OperationSpec` in the registry
`core/operations.OPERATIONS`. *Tool*: the `async def` handler an AI assistant calls, in
`src/open_garden_planner/agent_api/tools/<domain>.py`. *Undo step*: one entry on the plan's
one stack (`CommandManager`); only `execute(cmd)` or `register_applied(cmd)` add one.
*Scene frame*: centimetres, origin south-west, x east, **y north**.

**How a call travels.** Tool handler -> `providers.call("name", param=value, ...)` (named
arguments only; a positional value is a `TypeError`) -> the app's
`OperationDispatcher` -> `AgentHost.dispatch` (`src/open_garden_planner/app/agent_host.py`)
-> ONE hop to the Qt main thread with the spec's `timeout_s` -> the body
`fn(ctx, **params)`. `agent_api` may not import `ui`, which is why the tool knows only the
name.

**What you do NOT touch for a new action.** No field on `AgentProviders`
(`agent_api/providers.py`), no `_agent_*` / `_do_agent_*` method on `AgentHost`, no
forwarder on `GardenPlannerApp`. Those exist only for the tools that predate #813 and go
away in #826.

Load `ogp-change-control`, `ogp-architecture-contract` and `ogp-validation-and-qa` too.

---

## The eight steps (worked example: `reorder_layers`)

### Step 1. Find what the GUI does today

Search for the widget's signal and its handler. Write down: which command class it builds,
which inputs it reads (selection? dialog?), what it refuses or ignores, and whether it
pushes one undo step. Example: the Layers panel emits `layers_reordered(new_order)`
(`ui/panels/layers_panel.py`, list first = TOP); `GardenPlannerApp._on_layers_reordered`
(`app/application.py`) built `ReorderLayersCommand(scene, new_order)` and returned
silently when the order was unchanged. There was no tool.

A new property of an object (a Properties panel field) gets NO new tool: add one
`PropertySpec` row to `core/object_properties.py` and its reader/writer to `_ACCESS` in
`ui/object_property_apply.py` (the only module that may construct `ChangePropertyCommand`,
gate G3), and build the panel's command with `property_command`. `list_object_properties`
and `set_object_properties` then carry it; the table's round-trip tests list every key.

If the GUI does the thing with a dialog, the dialog STAYS in the GUI; its answer becomes a
parameter of the operation. If two copies of the logic exist (GUI and agent), the operation
replaces both.

### Step 2. Write the operation

File: `src/open_garden_planner/ui/operations/<domain>.py` (the domain matches the tool
module: `plan`, `objects`, `geometry`, `properties`, `layers`, `history`, `garden`, `files`,
`render`).
The real code from `ui/operations/layers.py`:

```python
from uuid import UUID

from open_garden_planner.core.operations import OperationRefused, operation

@operation(domain="layers", effect="plan_write", gate="write_token")
def reorder_layers(ctx: OpContext, *, layer_ids: list[str]) -> dict[str, Any]:
    """Put the plan's layers in a new stacking order: one ``ReorderLayersCommand`` (#813).
    ... (what it does, the order, the refusals) ...
    """
    from open_garden_planner.core.commands import ReorderLayersCommand

    scene = ctx.scene
    current = list(scene.layers)  # first = top, the scene's own order
    by_id = {layer.id: layer for layer in current}
    if not isinstance(layer_ids, list) or not all(isinstance(i, str) for i in layer_ids):
        raise OperationRefused(
            "not_a_list", "layer_ids must be a list of layer id strings (from list_layers)."
        )
    parsed: list[UUID] = []
    for text in layer_ids:
        try:
            parsed.append(UUID(text))
        except ValueError:
            raise OperationRefused(
                "invalid_id", f"Not a valid layer id: {text!r}. Use list_layers for the ids."
            ) from None
    # ... repeated_id, unknown_layer, incomplete: each an OperationRefused ...
    new_top_first = [by_id[u] for u in reversed(parsed)]
    if [layer.id for layer in new_top_first] == [layer.id for layer in current]:
        raise OperationRefused(
            "unchanged", "The layers are already in that order; nothing to change."
        )
    cmd = ReorderLayersCommand(scene, new_top_first)
    ctx.command_manager.execute(cmd)
    return {
        "action": "reorder_layers",
        "undo_description": cmd.description,
        "layer_ids": [str(layer.id) for layer in reversed(scene.layers)],
    }
```

Rules for the body:

- Signature `fn(ctx: OpContext, *, <keyword-only params>) -> dict`. `ctx` gives
  `ctx.scene`, `ctx.view`, `ctx.command_manager`, `ctx.project_manager`,
  `ctx.soil_service`, `ctx.companion_service`, `ctx.sim_clock`, `ctx.plan_date()` and a few
  app hooks (`ui/operations/context.py`). Never store `ctx.scene.constraint_graph`: opening
  a plan replaces that object; read it from the scene each time.
- **Validate everything first, change nothing until then.** Refuse with
  `OperationRefused(code, message)`: `code` is a short stable key the GUI can map to a
  translated text; `message` is an English sentence that tells the agent what to do instead.
  It is a `ValueError`, so the agent receives the message as the tool error.
- **Exactly one undo step**: one command, or several joined in ONE `CompoundCommand`.
  Construct commands in the order they run, right before the one `execute` (commands copy
  state when constructed). A request that changes nothing is refused, never an empty step.
- Not undoable on purpose (session state, a file written, app-wide data)? Declare it:
  `@operation(..., undo="not_undoable", reason="It writes a file to disk ...")`. A read
  (`effect="read"`) is `not_undoable` automatically.
- `effect`: `read`, `plan_write`, `app_data`, `view`, `file`, `network`. `gate`: `open` or
  `write_token` (every write is `write_token`). A long main-thread job states
  `timeout_s=...`; one that paints the sun map states `waits_for_sun_map=True`.
- Resolve ids with the shared helpers in `ui/operations/resolve.py` (`resolve_item`,
  `resolve_layer`, `resolve_plant`, `require_unconstrained`, `require_unique_items`,
  `item_center`): they carry the refusal rules (locked layer, group member, journal pin).
- Never read the selection; never open a window (no `QMessageBox`, `QFileDialog`,
  `QInputDialog`, no `.exec()`); never import `agent_api` or `app`, at any scope
  (`tests/unit/test_ui_operations_contract.py` scans for all of these).

### Step 3. Make the GUI handler call it

The handler keeps what is GUI-only (reading the panel, the selection, asking the user)
and calls the operation. The real code in `app/application.py`:

```python
def _on_layers_reordered(self, new_order) -> None:
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.operations.layers import reorder_layers

    try:
        # The panel lists the top layer first; the operation takes the order
        # bottom to top (the agent's reorder_layers runs the same body, #813).
        reorder_layers(
            self._agent_host.op_context,
            layer_ids=[str(lyr.id) for lyr in reversed(new_order)],
        )
    except OperationRefused as refused:
        # A no-op drag pushes no step, silently. Any other refusal is logged, never
        # raised: an exception escaping a Qt slot aborts the app.
        if refused.code != "unchanged":
            logger.warning("Layer reorder refused: %s", refused)
    except RuntimeError:
        pass
```

Where the handler lives decides how it reaches the context: `app/` code uses
`self._agent_host.op_context`; `CanvasView` uses its `operation_context` property (the app
sets `canvas_view.op_context`); code under `core/tools/` already holds the view. A GUI
message for a refusal goes through `self.tr(...)` keyed on `refused.code`, in the class the
text lives in today (moving a `tr()` string to another class changes its translation context
and fails `scripts/check_translations.py`).

Wire the GUI through `ui/operations/binding.py`: build menu entries with
`bind_action(self.tr(...), op="<operation>", parent=..., triggered=...)`, connect input
signals with `bind_signal(..., op=...)`, and declare new handler keys with
`declare_key("Class.method", Qt.Key.Key_X, op=...)`. Use `view_only="<reason>"` only when the
entry changes no data. Then run `python scripts/check_agent_parity.py --update-baseline`,
which may only lower the counts (gate G7, the `g7` section of
`quality/agent-parity-baseline.json`; section 8.9.23).

### Step 4. Write the tool

File: `src/open_garden_planner/agent_api/tools/<domain>.py`, inside
`register(r, providers)`. A write tool goes in the `if r.writes_active:` block. The real code
from `agent_api/tools/layers.py`:

```python
        @r.tool(effect="plan_write", gate="write_token", toolset="core",
                additive=False, idempotent=True)
        async def reorder_layers(layer_ids: list[str]) -> LayerOrderResult:
            """Put the plan's layers in a new stacking order (one undoable step).

            layer_ids is the COMPLETE new order, BOTTOM TO TOP: the first id is
            drawn underneath everything, the last id on top. Note that list_layers
            lists the layers TOP first, so reverse its order before editing it.
            ...
            Args:
                layer_ids: Every layer's stable UUID (from list_layers), bottom
                    layer first, top layer last.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call("reorder_layers", layer_ids=layer_ids)
            )
            return LayerOrderResult(**result)
```

- `effect` and `gate` are the operation's; `toolset` is one of `core`, `cad`, `garden`,
  `library`, `files`, `view`, `settings`. A changing tool must also state `additive=` and
  `idempotent=` (the registrar refuses it otherwise; ADR-084's review-of-#812 addendum).
  `additive=True` only when it adds and changes nothing that exists (`destructiveHint` is
  `not additive`); `idempotent=True` only when the same call repeated right after leaves the
  plan, files, app data and view as the first left it (a refused repeat counts as no change).
  When in doubt, both are `False`. Add the tool to the hand-written sets in
  `tests/unit/test_agent_api_registry.py`; an idempotent layer tool also gets a repeat in
  `tests/integration/test_agent_api_idempotent_hints.py`.
- The handler is `async def` and leaves the event loop with `anyio.to_thread.run_sync`.
- Every type in the signature must be a module-level name of the tool module (the SDK reads
  the annotations with that module's globals). The return model lives in
  `core/agent/schema.py`. Do NOT add a value to `WriteResult.action`: that changes every
  write tool's published output schema. Use an existing model, or add a new one, as
  `LayerOrderResult` was.
- The tool name is `verb_noun`; a plural noun means it takes `item_ids` and is still one
  undo step. Parameters flat, optional where sensible.

### Step 5. Unit tests

File: `tests/unit/test_<name>_operation.py`. Build a scene and a context without the app:

```python
@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene()
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    for name in ("Middle", "Top"):
        scene.add_layer(Layer(name=name))
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view))
```

Test: the spec (`OPERATIONS["reorder_layers"]`: domain, effect, gate, undo, params); the
happy path and that ONE `undo()` restores the state (`undo_depth` grew by exactly one);
and every refusal, each asserting the `code`, an unchanged plan and an unchanged
`undo_depth` (see `tests/unit/test_reorder_layers_operation.py`). Break the body once on
purpose (for example, execute two commands) and watch a test fail.

### Step 6. Integration test through a real MCP client

File: `tests/integration/test_<name>.py`, against a real `GardenPlannerApp` and the app's
own provider graph, so the call goes through the dispatcher:

```python
server, _ = start_server(window._build_agent_providers(), write_token=TOKEN,
                         writes_enabled=True)

async def body(ctx: Any) -> None:
    http_client, ClientSession, url = ctx
    async with (
        http_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (r, w, _),
        ClientSession(r, w) as session,
    ):
        await session.initialize()
        ok = await session.call_tool("reorder_layers", {"layer_ids": wanted})
        body.ok = ok.structuredContent
        undone = await session.call_tool("undo", {})
        body.undone = undone.structuredContent
```

(`start_server` from `tests/agent_api_helpers.py`; `TOKEN` and `_run` from
`tests/integration/test_agent_api_writes.py`.) Assert the result, that a refused call is an
error that changes nothing, and that ONE undo restores the plan. Also test the GUI handler
(step 3) as one undo step, as `tests/integration/test_reorder_layers.py` does.

### Step 6b. Write the parity scenario (gate G5)

Add an entry to `SCENARIOS` in `tests/parity/scenarios/<domain>.py`, the domain being the
tool's module under `agent_api/tools/` (a test pins the pairing and that every tool has one):

```python
"reorder_layers": Scenario(
    setup=_two_layers,                                 # set-up through real tool calls
    call=lambda bag: {"layer_ids": bag["layers"]},
    check=_check_order,                                # what is particular to the tool
    refusals=(Refusal(lambda bag: {"layer_ids": bag["layers"][::-1]},
                      "The layers are already in that order; nothing to change"),),
),
```

State only what is particular. The harness (`tests/parity/harness.py`) adds the rest from
the operation's declaration: for `one_step`, one push, depth +1, the document dirty, one
undo equals the plan before (`ProjectManager.snapshot_dict`), one redo equals the plan after;
for a read, nothing changes; for every `Refusal`, the plan, both stacks and the pushes are
unchanged. A refusal's `match` is a phrase of the operation's own refusal sentence (three
words or more, never a bare word or the echoed id); mark one refusal per domain `redo=True`
so it runs with a step on the redo stack. Add a
`Variant` for the case one undo step most easily gets wrong (a bed with plants, a building
with its ridge). Then record the Command classes your tool pushes and review the diff:

```
venv/Scripts/python.exe -m tests.parity.regenerate_observed
git diff tests/parity/observed_commands.json
venv/Scripts/python.exe -m pytest tests/parity -n 0
```

### Step 7. Update the snapshot; the difference must be only your tool

```
PYTHONUTF8=1 venv/Scripts/python.exe scripts/snapshot_agent_surface.py --update
git diff tests/data/agent_api_surface.json
```

The diff must ADD your tool (and any new model it returns) and change NOTHING else. A
removed or changed line in another tool means you changed an existing tool: undo that.
Then update the tests that pin the tool count and the hand-written write-tool list
(`tests/unit/test_agent_api_auth.py` `WRITE_TOOL_NAMES`, and the `len(...) == N` checks in
`tests/unit/test_agent_api_registry.py`, `tests/unit/test_agent_api_toolsets.py`,
`tests/integration/test_agent_api_toolsets.py`).

### Step 8. Documentation

- An FR entry in `docs/functional-requirements/agent-api.md` (next free `FR-AGENT-nn`),
  then `venv/Scripts/python.exe scripts/generate_doc_indexes.py`.
- The tool count in §5.6 of `docs/05-building-block-view/README.md` if it is stated.
- A new pattern or decision: §8.19 of `docs/08-crosscutting-concepts/README.md` and an
  addendum to ADR-084.
- New GUI strings: run the translation scripts and complete all five locales.

---

## How to write a tool description

The description is the docstring; it is published byte for byte. Model it on
`move_object` in `agent_api/tools/objects.py`. Say, in this order:

1. **What happens**, in one sentence ending "(one undoable step)" for a write.
2. **The coordinate frame** for any position or offset: scene centimetres, CAD Y-up, a
   positive y is NORTH. `move_object` spells out "to move an object south you pass a
   NEGATIVE dy" — agents get this wrong otherwise.
3. **Order and units** of anything list-shaped or numeric (`reorder_layers`: bottom to top,
   and that `list_layers` is top first).
4. **What is refused, and what the agent should do instead** ("Fails if ... ; unlock it
   first with set_layer_property(layer_id, locked=False)").
5. **What one Ctrl+Z undoes**, or that it is not an undo step and why.
6. **Args** with each parameter's meaning, unit and where its value comes from (which read
   tool returns the id).

English only, never translated. Never reformat an existing tool's docstring: indentation
is part of the published text, and the snapshot test fails on any change.

### Reading a gate failure, and the baseline rule

`venv/Scripts/python.exe scripts/check_agent_parity.py` runs G1-G4, G6 and G7 (§8.38 of
`docs/08-crosscutting-concepts/README.md`). Every line is `file:line: G<n>: what it found.
Fix: what to do`.

- `G1: X is constructed N times outside ui/operations/, baseline M`: build the command in your
  operation and call the operation from the GUI. `G2: ... is written`: the same for a store or
  settings write.
- `G4: the operation X has no tool` / `the tool X reaches no operation` / `does not pass X's
  required parameter`: steps 2 and 4 are not paired; tools pass every argument by name.
- `the tool X has no parity scenario`: step 6b.
- `... lower the baseline with --update-baseline`: you removed old sites; run
  `scripts/check_agent_parity.py --update-baseline` and commit the lowered numbers.

**Never raise a baseline number and never add an exemption.** Those are owner decisions (the label `agent-parity-exemption`, which agents never
apply); stop and ask on the issue instead.

---

## Checklist before opening the pull request

- [ ] The operation is in `ui/operations/<domain>.py` with `effect`, `gate` and, if not
      undoable, `undo="not_undoable"` and a `reason`.
- [ ] It validates before changing anything; every refusal is `OperationRefused` with a
      code and an instructive English sentence; a no-change request is refused.
- [ ] One call is one undo step; one undo restores the plan exactly (tested).
- [ ] The GUI handler calls the operation; the old GUI logic is deleted, not copied.
- [ ] The tool calls `providers.call("<operation>", param=value, ...)` with named arguments
      only; no provider field, no
      `AgentHost` shim, no forwarder added.
- [ ] Unit tests, the real-MCP integration test and the GUI-path test pass, and each was
      seen failing once.
- [ ] The parity scenario (step 6b) passes, `observed_commands.json` is regenerated and
      its diff reviewed, and `scripts/check_agent_parity.py` passes with no number raised.
- [ ] The snapshot diff is only the new tool; existing tools' text is unchanged.
- [ ] New files have zero mypy errors (`scripts/check_mypy_baseline.py`); no number raised.
      A file moved from elsewhere keeps the allowance it carried, never more.
- [ ] `ruff check src/ tests/ scripts/`, `bandit -r src/ --severity-level high`,
      `scripts/check_import_boundaries.py`, `scripts/check_translations.py`,
      `scripts/check_skill_citations.py`, `scripts/check_agent_context.py` pass.
- [ ] FR entry, doc indexes regenerated, ADR-084 addendum if a decision was made.
- [ ] Senior-reviewer pass with no P0/P1, then a DRAFT pull request.

---

## Common mistakes

- **Applied twice.** Changing the item AND executing a command that changes it again. A
  command's `execute` does the change; for an edit the GUI already applied live (a drag),
  use `register_applied(cmd)` instead of `execute`.
- **Two undo steps.** Executing a helper command first and the main command second (the
  pre-#813 delete removed each constraint as its own step). Put them in ONE
  `CompoundCommand`, named after the main command.
- **An operation calling another operation** that pushes its own step: build the commands
  and join them instead.
- **A dialog in an operation.** `QMessageBox`, `QFileDialog`, `.exec()`: the answer is a
  parameter; the dialog stays in the GUI handler.
- **Reading the selection in an operation.** Ids come in as parameters.
- **The token check order.** Never check or skip the token yourself: a `write_token` tool
  declared with `@r.tool(gate="write_token")` inside `if r.writes_active:` gets the check
  first, before the body and before any thread hop. Do not read state before it runs.
- **`find_item_by_id` with a text id.** It needs a `UUID`; use `resolve_item(ctx, item_id)`,
  which parses and refuses cleanly. Construction lines and circles are not found by it
  (`CanvasView._find_any_item` finds them).
- **Caching `scene.constraint_graph`.** It is replaced when a plan is opened.
- **A new type error in a new file.** A new file is allowed zero mypy errors; a file
  moved from elsewhere keeps the allowance it carried (`services/agent/render.py` keeps
  the Linux 1 of `agent_api/render.py`), never more. Run `scripts/check_mypy_baseline.py`.
- **Changing an existing tool's description by reformatting it**, or adding a value to
  `WriteResult.action`: both change the published surface of tools you did not mean to touch.
- **Importing `agent_api` from `ui/operations`, even inside a function.** The Qt-free agent
  helpers are importable from `core/agent/` and `services/agent/`.
- **Moving a `tr()` string to another class.** Its translation context changes.
