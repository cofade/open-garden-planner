---
id: ADR-092
title: "Embed PydanticAI in-process as the Garden Assistant"
status: "Accepted; stage 1 completed with v1.55.21 after owner manual acceptance (engine/wiring shipped in v1.55.14; dock/preferences in v1.55.21; issues #1284, #1285; PR #1338; 2026-12-31)."
refs: ["#1280", "#1281", "#1182", "#810"]
---

# ADR-092: Embed PydanticAI in-process as the Garden Assistant

**Status**: Accepted; stage 1 completed with v1.55.21 after owner manual acceptance (engine/wiring shipped in v1.55.14; dock/preferences in v1.55.21; issues #1284, #1285; PR #1338; 2026-12-31).

**Context**: Today an AI assistant reaches Open Garden Planner only through an
external MCP client: the user installs and keeps a harness, enables the Agent API,
copies the URL with the write token and chats in another window. The hard part
already exists. The embedded server exposes **67 read tools and 241 tools with
writes** (7 resources, 6 prompts; `tests/data/agent_api_surface.json`, generated
with mcp 1.30.0, pydantic 2.14.4, Python 3.11), every tool calls the same
operations layer as the GUI, and every plan write is one undo step (ADR-084,
ADR-036). What is missing is an assistant inside the app: a native Qt dock on the
right, an embedded agent loop over those tools, and a provider setting that works
with the user's own cloud API key or a local model.

The full writes-on tool surface is far past a comfortable request budget: the
239-tool spike snapshot measured 1,030,623 characters (~257,655 estimated tokens at 4
characters per token, output schemas included) and #1182 recorded the context
cost of listing every tool. The assistant therefore cannot simply list all 241
tools on every request, yet the owner's full-access decision means no tool may be
hidden permanently.

The owner decided the direction on 2026-12-20 (epic #1280). This ADR records
those decisions and settles the technical points left open for the spike:
dependency pins, in-process transport and write authorization, tool exposure and
its budget, key storage, the harness-capability scope for v1, the new `assistant`
layer with its coverage floor, and the threading model. Issue #1281 is a spike:
the measurements below ran in a temporary project outside the repository and no
production code or dependency lands in this issue.

**Owner decisions (2026-12-20)**:

- **Harness:** embed **PydanticAI** as a Python library (MIT; 2.83.0 measured
  2026-12-19 in epic #1280 and confirmed in the 2026-12-20/21 spike). No
  coding-agent harness or sidecar (OpenCode, Goose, Claude Agent SDK), no own
  agent loop.
- **Tools:** the same Agent API tool registry through an **in-process MCP session**
  built from `build_server(...)`: no socket, no port, no external token, independent
  of the Agent API settings. One call = one undo step. No new MCP tools; the
  golden surface snapshot stays unchanged.
- **Tool exposure:** a curated core set is always visible; the long tail is
  deferred and discoverable through PydanticAI `ToolSearch`.
- **Access:** **full access** without per-action approval, like an external agent
  with the write token; a global read-only switch removes the write tools. File
  and network tools are part of full access.
- **Models:** BYOK cloud (OpenAI, Anthropic, Google) plus OpenAI-compatible
  endpoints (OpenRouter, Ollama, LM Studio). No bundled key, no hosted proxy, no
  telemetry.
- **UI:** native Qt dock on the right, menu entry and shortcut; streaming
  markdown, tool activity cards, session list; all strings translated
  (en/de/es/ru/fr).
- **History:** local, app-level sessions, not inside `.ogp`; interrupted runs are
  never auto-resumed after a crash.

**Decision**:

1. **Harness: PydanticAI 2.83.x as an embedded Python library.** The assistant is
   one PydanticAI `Agent` over the `AgentMCP` server built in-process. Provider
   support comes from the `openai`, `anthropic`, `google` and `mcp` extras of
   `pydantic-ai-slim`, not from a bundled runtime. The v2 provider API is used
   directly: `OpenAIChatModel` with `OpenAIProvider` (OpenAI and
   OpenAI-compatible), `AnthropicModel` with `AnthropicProvider`, and
   `GoogleModel` with `GoogleProvider`. `OpenAIChatModel("model",
   provider=OpenAIProvider(api_key=..., base_url="http://localhost:11434/v1"))`
   covers the local presets; no network call happens at construction (measured
   offline with dummy keys for all four provider shapes, including Ollama
   `http://localhost:11434/v1`, LM Studio `http://localhost:1234/v1` and the
   cloud providers). (`OpenAIModel` no longer exists in PydanticAI 2.83.)

2. **Dependency pins and constraints (issue 02 raises them; issue 01 adds none).**
   In `pyproject.toml`:
   - `pydantic-ai-slim[openai,anthropic,google,mcp]>=2.83,<3`
   - `pydantic-ai-harness>=0.83,<1` (0.83.0 pins `pydantic-ai-slim==2.83.0`; the
     two move together)
   - `fastmcp-slim[client]>=3.4,<4` (resolves 3.4.16)
   - `mcp>=1.24,<2.0` (raise the floor from 1.23; `fastmcp-slim 3.4.16` requires
     `mcp<2,>=1.24`)
   - `pydantic>=2.12` (raise the floor from 2.11; `pydantic-ai-slim` requires it;
     the lock already holds 2.14.4)
   - `keyring>=25.7,<26` (declare explicitly; already transitive through
     `fastmcp-slim[client]` -> `py-key-value-aio[keyring]`)

   `fastmcp-slim<4` is load-bearing: FastMCP 4.2.10 requires `mcp>=2.3`, which
   conflicts with OGP's `mcp<2` (v2 renames FastMCP to MCPServer). PydanticAI's
   `mcp` extra accepts `fastmcp-slim[client]<4.2.6,>=3.3.0`, so the `<4` ceiling
   is inside its range. A temporary copy of the project metadata (not the
   repository lock) resolved and synced successfully with these pins; the exact
   versions, sizes and unrelated lock drift are in Evidence. Issue 02 refreshes
   `uv.lock` and `pylock.toml` through the repository tools and reviews every
   unrelated version bump; the temporary lock is not copied.

3. **Lazy-import rule.** Importing the app (`open_garden_planner.app.application`),
   opening Preferences or reading assistant settings must not import
   `pydantic_ai`, `pydantic_ai_harness` or any provider SDK. The engine imports
   PydanticAI on first assistant service use (first dock open or first send); the
   provider factory imports the provider SDK only inside its matching branch;
   `keyring` is imported only by the key-store module on first use. The engine
   sets `PYDANTIC_AI_NO_BANNER=1` and `PYDANTIC_AI_NO_VERSION_CHECK=1` before the
   first `pydantic_ai` import. Measured import cost (median of three fresh
   subprocesses, spike venv, Windows, Python 3.11.17, milliseconds):
   `pydantic_ai` 788.8; `pydantic_ai.mcp` 1395.1; `pydantic_ai.capabilities`
   793.1; `pydantic_ai.models.openai` 1304.6; `pydantic_ai.models.anthropic`
   3007.3; `pydantic_ai.models.google` 1011.0; `pydantic_ai_harness` 25.1
   (lazy top-level); `pydantic_ai_harness.compaction` 935.8;
   `pydantic_ai_harness.ask_user` 817.6; `pydantic_ai_harness.guardrails` 841.6;
   `openai` 666.8; `anthropic` 2374.3; `google.genai` 496.2; `fastmcp` 555.4;
   `fastmcp.client` 888.6; `mcp.server.fastmcp` 533.7; `keyring` 117.3. Issues
   03 and 05 pin with tests that the app import and Preferences open leave
   these modules out of `sys.modules`.

4. **In-process MCP transport.** The assistant builds its own server instance from
   `build_server(providers, writes_enabled=<write switch>, write_auth=<callback>)`
   (the callback is Decision 5) — in the app
   `providers` is `AgentHost.build_dispatcher()`, in tests
   `agent_api.providers.stub_dispatcher(...)` — and passes it to
   `pydantic_ai.mcp.MCPToolset(server, tool_error_behavior="failed")`.
   `MCPToolsetClient` accepts the MCP SDK v1 server object (`AgentMCP`, a subclass
   of `mcp.server.fastmcp.FastMCP`) directly; the FastMCP client runs the MCP
   session in memory. There is no socket, no port, no HTTP middleware and no
   dependence on `agent_api_enabled`, the Agent API port or its write token;
   the assistant works with the external Agent API switched off. With
   `tool_error_behavior="failed"` a tool refusal or error comes back to the model
   as a failed tool result (measured: `Error executing tool move_object: Plan
   changes are switched off for the assistant.`) instead of aborting the run.
   The server lists every registered tool for the current write mode. The spike
   measured 239 tools with writes and 67 read-only. The #826 snapshot adds
   `weather_forecast` and `set_3d_walk_pitch` for 241 with writes. One call still
   goes through one operation: the spike's stub dispatcher received exactly one
   call for one scripted tool call.

5. **Write-gate seam: an explicit `write_auth` callback, not the network token.**
   Add keyword-only `write_auth: Callable[[], None] | None = None` (import
   `Callable` from `collections.abc`) to `agent_api/server.py::build_server`, with
   `writes_active = bool(writes_enabled and (write_auth is not None or write_token))`
   and
   `check_write_auth=write_auth if write_auth is not None else (lambda: _require_write_auth(write_token))`.
   `Registrar` and its `_token_checked` wrapper need no change; the injected
   callback runs in the same place as `_require_write_auth` (before the handler
   body and any thread offload). The assistant passes a callback that raises
   `WriteAuthError` with read-only wording ("Plan changes are switched off for
   the assistant.") while its global switch is off. In read-only mode the
   assistant builds the server with `writes_enabled=False`, so the 174
   write-gated tools are not listed at all; the callback is the second line of
   defence if the switch changes during a session and is checked before the
   dispatcher is called. Changing the switch cancels the active run and rebuilds
   the server, `MCPToolset` and the `ToolSearch(tools=deferred_names, ...)`
   capability for the new write mode (the deferred names are mode-specific: 54
   read-only vs 222 with writes, and the non-core tools carry
   `defer_loading=True` directly) while the conversation history stays (tool
   registration is fixed at `build_server` time; issue 02 provides the rebuild
   path, issue 06 wires the switch). The network `AgentApiServer`
   never passes `write_auth`: its token path (`_bearer_token_middleware`, `_presented_token`,
   `_require_write_auth`, the `?token=` URL and `Authorization: Bearer` handling)
   and its tests are untouched, and `build_server` without `write_auth` behaves
   exactly as before. The server's `write_note` is token-specific today
   (`?token=<token>`, the "Connect AI Assistant" dialog), which is false for the
   in-process assistant: issue 02 makes the instruction note follow the same
   path, a token-free in-process note when `write_auth` is passed and the exact
   current text when it is not, so the golden snapshot's `writes_on` and
   `writes_off` instructions stay unchanged and a test covers both. Issue 02
   touches `agent_api/server.py` (signature, `writes_active`, `write_note` /
   instructions, `Registrar` construction, docstring, the `Callable` import) and
   adds tests; no tool module and no `tests/data/agent_api_surface.json` entry
   changes. Measured proof in Evidence; the rejected alternative of setting
   the private `_presented_token` context variable before `agent.run()` also
   worked in the spike but makes the assistant depend on a private variable and
   carry the network write token.

6. **Tool exposure: 19 core tools always visible, 222 deferred through
   `ToolSearch`.** The core set is 13 read tools and 6 write tools, all names from
   the surface snapshot:

   - Reads: `get_plan_summary`, `get_diagnostics`, `list_objects`, `get_object`,
     `find_objects`, `get_geometry`, `list_layers`, `list_object_properties`,
     `list_creatable_types`, `get_selection`, `get_view_state`,
     `search_plant_catalog`, `get_history`.
   - Writes: `create_object`, `move_object`, `set_object_position`,
     `delete_object`, `place_plant`, `set_object_properties`.

   Read-only mode exposes only the 13 read core tools (the six core writes and
   all other write-gated tools do not exist on that server). With writes on, the
   remaining 222 tools (54 open + 168 write-gated) are withheld with
   `defer_loading=True` and indexed by
   `ToolSearch(tools=deferred_names, strategy=custom_search)` from
   `pydantic_ai.capabilities` (default `max_results=10`). The custom strategy
   ranks exact name first, then the underscore-to-space normalized name, then
   name substring (queries of 3 or more characters), and appends the public
   `keywords_search` from `pydantic_ai.capabilities` (documented as the
   `ToolSearch(strategy='keywords')` function a custom search may wrap); issue
   02 imports it from there, wraps it behind one helper and pins it with a
   test. Measured: the custom search found **220 / 220** deferred tools by name
   at rank 0; the built-in keyword search
   alone missed 8 within the top 10 (`set_object_layer` at index 10,
   `set_objects_layer` 10, `create_layer` 10, `delete_plant_list` 10,
   `save_plan` 10, `undo` 41, `new_plan` 28, `open_plan` 24). A scripted
   `FunctionModel` saw 20 visible tools (19 core + `search_tools`), with `undo`
   hidden; `search_tools` with query `undo` returned it first; the next request
   exposed 30 visible tools including `undo`; the model called `undo`, the
   dispatcher received `undo({})` and returned a valid result. **Budget:** the
   always-visible function-tool payload stays within **32,000 characters
   (about 8,000 estimated tokens at 4 chars/token) with writes** and **16,000
   characters (about 4,000 tokens) read-only**, measured today including the
   791-character `search_tools` definition (table in Evidence); issue 02 pins
   the visible character size in a test. One search adds at most 10 discovered
   tool definitions to the request (20 -> 30 visible measured). If a future
   PydanticAI version cannot defer MCP tools this way, the recorded fallback is
   to expose the core set plus one local discovery tool backed by
   `Registrar.registrations`; the measured mechanism works in 2.83.0, so no
   fallback is built in v1.

7. **Pydantic AI Harness capabilities in v1.** `pydantic-ai-harness` 0.83.0 is
   used for three capabilities; the engine's own loop uses PydanticAI's `Agent`,
   `MCPToolset`, `ToolSearch`, `UsageLimits` and `run_stream_events`.
   - **Compaction (issue 09):** `CompactionThreshold` from
     `pydantic_ai.capabilities` with `TieredCompaction(tiers=[ClearToolResults(),
     SummarizingCompaction(model=...)])` from `pydantic_ai_harness.compaction`.
     The summarizer uses the model configured for the assistant; compaction
     changes only the model request, keeps the stored session intact and raises
     a visible "history was compacted" notice.
   - **Tool-output limits (issue 09):** `ToolOutputLimits` with
     `Band(over=..., action=Truncate(...))` from
     `pydantic_ai_harness.tool_output_limits` (the `overflowing_tool_output`
     import is a deprecated alias). No `Spill` or workspace store is used, so no
     oversized result is written to disk.
   - **Mid-run questions (issue 07):** `AskUser(answerer=...)` from
     `pydantic_ai_harness.ask_user`; the answerer bridges the dock's
     multiple-choice question to the UI and supports decline and timeout.

   Per-turn limits use `pydantic_ai.UsageLimits`: `request_limit=30`,
   `tool_calls_limit=40`, `total_tokens_limit=200_000` as the engine's defaults
   (issue 02 defines the constants; measured `UsageLimits(request_limit=1)`
   raises `UsageLimitExceeded`). Deferred to after v1: guardrails
   (`InputGuardrail`, `OutputGuardrail`, `StreamGuardrail`, `ToolGuardrail` from
   `pydantic_ai_harness.guardrails`), `PromptInjectionDefender` (requires the
   extra `stackone-defender`), `Permissions`/approval flows (contrary to the
   full-access decision), `DetectLoops`, `SpendLimits`, durable execution, code
   tools and sub-agents. Prompt-injection handling in v1 is architectural, not a
   model classifier: plan-derived text (object names, notes, plant names, task
   text) travels as user-role data, never in system instructions (issue 07);
   the tool timeline is visible; the read-only switch, Stop, per-run limits, undo
   cards and the no-replay rule bound the consequences; issue 09 adds a recorded
   prompt-injection test. Guardrails are reconsidered after v1 with that test as
   evidence.

8. **Key storage: OS credential store via `keyring`, with an environment override
   and a visible fallback.** API keys are stored in the platform credential store
   through `keyring>=25.7,<26` (MIT, 25.7.0 measured; 0.14 MB, import 117 ms) under
   service `OpenGardenPlanner` and account `assistant:<provider>` (for example
   `assistant:openai`). Transitive dependencies are `pywin32-ctypes` (Windows),
   `SecretStorage` + `jeepney` (Linux), `jaraco.classes`/`jaraco.functools`/
   `jaraco.context`, and `importlib_metadata` on Python < 3.12. Measured on
   Windows: backend `keyring.backends.Windows.WinVaultKeyring`, set/get/delete
   succeeded (test service removed afterwards). Linux's SecretStorage and macOS's
   Keychain are keyring's standard backends and were not measured here; issue 05
   verifies the Linux/headless path before release. CI and tests never touch the
   real OS store: a fake/in-memory key store is injected.
   If no backend is usable (for example a headless Linux environment),
   `Preferences -> Assistant` falls back to QSettings with a visible warning.
   The environment variable `OGP_ASSISTANT_<PROVIDER>_API_KEY` (for example
   `OGP_ASSISTANT_OPENAI_API_KEY`) overrides the stored key and is never written
   to QSettings or any file. Non-secret settings (provider, model, base URL,
   onboarding-complete flag and the allow-writes switch) stay in QSettings
   through `config/settings.py`; every one of those `AppSettings` properties
   joins `core/app_settings.NEVER_EXPOSED` (Group B), never `ADJUSTABLE`
   (Group A), so `get_app_settings` does not list them and `set_app_setting`
   refuses them as not adjustable. A key never appears in logs, `repr`,
   exception text, settings dumps, chat history, plan files or tool input;
   error messages are scrubbed in issue 09. Issue 05 implements the settings
   and the Preferences tab, adds the `NEVER_EXPOSED` entries and tests that
   `get_app_settings` does not list the assistant settings and
   `set_app_setting` refuses them; this ADR fixes the storage decision.

9. **Threading model: dedicated worker thread, own asyncio loop, Qt signals, no
   qasync.** The assistant service starts lazily; a daemon worker thread owns its
   own `asyncio` loop and runs at most one turn at a time. The Qt-facing
   `QObject` facade lives in `app/assistant_host.py` and delivers engine events
   to the UI as queued Qt signals; the Qt-free engine and run-loop pieces live in
   `assistant/`. There is no `qasync` and the Qt event loop is not replaced. Tool
   calls execute on the worker loop; each MCP tool handler is already `async def`
   and offloads through `anyio.to_thread.run_sync`, and the provider operation
   blocks in the existing `MainThreadBridge.run_on_main` until
   `AgentHost.dispatch` runs it on the Qt main thread. No Qt object is touched off
   the main thread. Measured: a worker thread with its own loop, an AnyIO worker
   thread for the tool and a fake Qt main thread completed a scripted run in
   0.344 s, with the three threads distinct. A turn is streamed with
   `async with agent.run_stream_events(...) as events:` (it is an async context
   manager, not an async iterator directly); measured events are
   `PartStartEvent`, `FinalResultEvent`, `PartDeltaEvent` (with `TextPartDelta`),
   `PartEndEvent`, `AgentRunResultEvent`, plus `FunctionToolCallEvent` and
   `FunctionToolResultEvent` around tool calls. A non-streaming `FunctionModel`
   cannot stream; tests use a `stream_function`. Cancellation raises
   `asyncio.CancelledError` cleanly in the worker loop (measured). Stop, plan
   switch, New, Open and application close cancel the active run; an in-flight
   main-thread tool finishes, its result is not fed back to the model, and a
   pending tool call must not run against a new plan (plan-generation check in
   issue 03). Shutdown cancels and joins with a bounded wait; a crash never
   replays a tool call.

10. **The `assistant` package layer and its coverage floor.** A new top-level
    package `src/open_garden_planner/assistant/` is **Qt-free**: no PyQt6
    import, not even QtCore. `scripts/check_import_boundaries.py` (issue 02)
    gains `QT_FREE_PACKAGES = {"assistant"}`, scanning every eager and
    function-level import under `assistant/` for any `PyQt6` module, and a unit
    test pins the same; the existing layer rule also gains
    `LAYERS["assistant"] = {"assistant", "agent_api", "services", "core", "models", "config"}`
    and `LAYERS["ui"]` gains `"assistant"`. Thus `assistant` may import the
    Agent API, services, core, models and config; `ui` may import `assistant`;
    `agent_api`, `services` and `core` may not import `assistant`. `app/` is the
    composition layer and wires the Qt facade (`app/assistant_host.py`) to the
    engine and the dock. The engine never re-implements an operation, constructs a
    Qt command or opens a dialog: all plan access goes through the in-process
    `build_server` and `AgentHost.build_dispatcher()`. `assistant/__init__.py`
    does not import PydanticAI. Issue 02 adds a `"assistant": 90` line floor to
    `quality/coverage-floors.json`; no existing floor is lowered, and new files
    carry zero mypy errors.

11. **Safety and UX model.** By the owner's full-access decision the assistant
    calls every Agent API tool (reads, plan writes, file and network tools)
    without a per-action approval dialog when plan changes are allowed. Safety
    comes from: the global **"Allow the assistant to change the plan"** switch
    (on after onboarding by default, off for a fresh/unconfigured profile; off
    builds the writes-off server that lists no write-gated tool and the
    `write_auth` callback refuses any stale write call); the visible tool
    timeline; **Undo** on write cards for writes that are top of the real undo
    stack (same history as Ctrl+Z, via the existing undo tool / operation); the
    Stop button; per-run request/tool/token limits; cancellation on plan switch,
    New, Open and close; and no automatic replay or resume after a crash. Plan
    files and `.ogp` are unchanged: sessions are local app-level data outside
    `.ogp` (issue 08). The native Qt dock opens from a menu entry and shortcut,
    shows streaming markdown and tool cards, and all its strings are translated
    into en/de/es/ru/fr (issues 04, 05, 11).

12. **No telemetry, banner or version check.** The engine configures no Logfire or
    OpenTelemetry instrumentation (the `opentelemetry-api` and `logfire-api`
    distributions are no-op dependencies of `pydantic-ai-slim` unless
    instrumented). `PYDANTIC_AI_NO_BANNER=1` suppresses the first-run terminal
    banner (`pydantic_ai._display._banner_suppressed`), and
    `PYDANTIC_AI_NO_VERSION_CHECK=1` makes `_version_check.version_check_enabled()`
    return `False`, so the daily `info.pydantic.dev/versions.json` check cannot
    run; both are set before the first import. (The version check is started only
    by PydanticAI's CLI banner path, which the app never imports; the environment
    guard covers any future call path. `DO_NOT_TRACK` also disables it when set to
    a truthy value, but is not relied on.) There is no bundled key, hosted proxy,
    account or app telemetry; the app's own network use is the provider the user
    chose.

13. **Footprint and packaging (issue 10).** The resolved additions are 44
    distributions / 74.29 MB installed (before PyInstaller packing); largest:
    pydantic-ai-slim 14.32 MB, openai 10.38, anthropic 9.99, pydantic-ai-harness
    8.61, google-genai 6.98, beartype 5.28, fastmcp-slim 2.77, tiktoken 2.40,
    genai-prices 1.88, regex 1.17, dnspython 1.13. Issue 10 measures the exe-size
    and start-up deltas. `pydantic_ai/__init__.py` calls
    `importlib.metadata.version("pydantic_ai_slim")` at import time, so the frozen
    build needs that distribution metadata (and any other package metadata the
    engine or provider SDKs read, for example `genai-prices`, `fastmcp-slim`,
    `mcp`, `keyring`); no PyInstaller hook for `pydantic_ai` exists in
    `_pyinstaller_hooks_contrib` in the measured environment. Dynamic imports
    exist in `pydantic_ai/_instrumentation.py`, `agent/spec.py`,
    `durable_exec/__init__.py` and `models/openai/_responses_model.py`, so issue
    10 should expect hidden imports / `collect_all` for `pydantic_ai`,
    `pydantic_ai_harness`, `fastmcp`, `mcp`, the provider SDKs (`openai`,
    `anthropic`, `google.genai`), `griffelib`, `tiktoken` and related modules.
    Issue 10 extends `--selftest` to exercise the assistant engine in the frozen
    exe without network or key.

14. **No surface change; #1182 stays separate.** No MCP tool is added, renamed or
    changed; `tests/data/agent_api_surface.json` and `scripts/check_agent_parity.py`
    pass with no baseline raised. Issue 02 adds a conformance test that the
    assistant's in-process tool list equals the external server's list for the
    same write mode (241 writes-on / 67 read-only today). The external Agent API's
    settings, port, token model and lifecycle are unchanged. #1182 (on-demand
    toolbox for external MCP clients) remains the owner-gated external-client
    question and is not decided here. (Superseded by the ADR-084 addendum, 2026-12-21:
    option 4 — client-configured, no surface change.)

**Evidence (spike 2026-12-20/21, temporary project outside the repository;
Windows, Python 3.11.17, spike venv with pydantic-ai-slim 2.83.0,
pydantic-ai-harness 0.83.0, fastmcp-slim 3.4.16, mcp 1.30.0, pydantic 2.14.4)**:

| Measurement | Result |
|---|---|
| Repository surface (`venv/Scripts/python.exe scripts/measure_agent_tool_context.py`) | `writes_off` 67 tools / 220,471 chars / 55,117 est. tokens / 270 name tokens; `writes_on` 239 / 1,030,623 / 257,655 / 968; `writes_on_without_token` equals `writes_off`. Definition chars include input and output schemas. |
| PydanticAI function-tool definitions, no ToolSearch (measured in the agent request) | writes-on 239 tools, 418,395 chars, 104,598 est. tokens; read-only 67 tools, 80,177 chars, 20,044 est. tokens. PydanticAI sends name, description and input schema only. |
| Core set with `ToolSearch`, visible payload | Writes-on: 20 visible definitions (19 core + `search_tools`), 30,765 chars, 7,691 est. tokens (core defs 29,974 chars + 791-char `search_tools`). Read-only: 14 visible (13 core + `search_tools`), 15,320 chars, 3,830 est. tokens (14,529 + 791). |
| Deferred tools and search | Writes-on: 220 deferred (`defer_loading=True`, 220 non-visible visibility entries), all 220 found by the custom search at rank 0; read-only: 54 deferred. Built-in `keywords_search` misses within top 10: 8 (`set_object_layer` 10, `set_objects_layer` 10, `create_layer` 10, `delete_plant_list` 10, `save_plan` 10, `undo` 41, `new_plan` 28, `open_plan` 24). End-to-end scripted discovery: 20 visible before search, `undo` hidden; `search_tools` query `["undo"]` returned `undo` first; 30 visible after search including `undo`; model called `undo`; dispatcher received `undo({})`; valid `HistoryResult` returned; final output `done`. |
| Dependency resolution (temporary copy of project metadata, not repo lock) | Added `pydantic-ai-slim[openai,anthropic,google,mcp]>=2.83,<3`, `pydantic-ai-harness>=0.83,<1`, `fastmcp-slim[client]>=3.4,<4` with `mcp>=1.24,<2.0`; `uv lock` then `uv sync --locked --python 3.11 --all-extras --group build --no-install-project` succeeded. 145 packages in the temporary lock; 44 distributions added vs the repo venv, 74.29 MB installed. |
| Resolved key versions and licences | pydantic-ai-slim 2.83.0 (MIT), pydantic-ai-harness 0.83.0 (MIT, pins slim ==2.83.0), pydantic-graph 2.83.0, fastmcp-slim 3.4.16 (Apache-2.0), mcp 1.30.0 (MIT), pydantic 2.14.4 (MIT), openai 3.74.1 (Apache-2.0), anthropic 2.23.0 (Apache-2.0), google-genai 3.12.0 (Apache-2.0), httpx2 2.18.1, httpx 0.29.0, keyring 25.7.0 (MIT), py-key-value-aio 0.4.6, truststore 0.10.5, opentelemetry-api 1.46.2, logfire-api 6.3.0, tiktoken 0.14.0, genai-prices 0.4.0, griffelib 2.4.1, pydantic-settings 2.16.4. |
| Temporary-lock drift to review in issue 02 | The fresh temporary lock also moved unrelated packages: starlette 1.10.0 -> 1.11.2, uvicorn 0.55.0 -> 0.58.0, sse-starlette 3.7.1 -> 4.0.1, cryptography 51.0.0 -> 51.0.1, idna 3.20 -> 3.22, urllib3 2.8.0 -> 2.8.1, pytest-xdist 3.8.0 -> 3.9.0, mypy 2.4.1 -> 2.5.0, ruff 0.17.6 -> 0.17.8, platformdirs 4.14.9 -> 4.16.0, pyyaml 6.0.4 -> 6.0.5, python-multipart 0.0.34 -> 0.0.37, filelock 4.3.2 -> 4.7.0, markdown-it-py 4.3.0 -> 4.4.0, pyparsing 3.3.3 -> 3.3.4, pyqt6-sip 13.13.1 -> 13.13.2, and a pip seed bump. The repository lock refresh must be reviewed, not copied from the spike. |
| In-process transport and seam (temporary patched copy of `agent_api/server.py`, `stub_dispatcher`, `MCPToolset(server, tool_error_behavior="failed")`) | Writes-on 239 tools; read-only 67 tools. Read call `list_creatable_types` returned its stub result. Write `move_object` with guard allow=True reached the dispatcher with `{"item_id": "bed-1", "dx": 50.0, "dy": 0.0}` and returned a valid result. Guard allow=False returned `Error executing tool move_object: Plan changes are switched off for the assistant.` with `calls: []`. Writes-off server returned `Unknown tool name: 'move_object'...` with `calls: []`. Unpatched server with `_presented_token` set before `agent.run()` also let the write through (rejected). |
| Threading, streaming, limits, cancellation | Worker thread + own loop + fake Qt main thread completed in 0.344 s; threads observed: `fake-qt-main`, `assistant-worker`, `AnyIO worker thread`. `run_stream_events` returned `_RunStreamEventsContext` (async context manager; direct `async for` raised TypeError). Text stream events: `PartStartEvent`, `FinalResultEvent`, `PartDeltaEvent` (`TextPartDelta`), `PartEndEvent`, `AgentRunResultEvent`; tool stream added `FunctionToolCallEvent` and `FunctionToolResultEvent`. `UsageLimits(request_limit=1)` raised `UsageLimitExceeded("The next request would exceed the request_limit of 1...")`. Cancellation raised `CancelledError` cleanly. |
| Keyring | `keyring 25.7.0`, backend `keyring.backends.Windows.WinVaultKeyring`; set/get round-trip true; delete true; test service cleaned up. Metadata: `pywin32-ctypes>=0.2.0` on win32, `SecretStorage>=3.2` + `jeepney>=0.4.2` on linux, `jaraco.*`, `importlib_metadata` on Python < 3.12. |
| Provider construction | Offline construction with dummy values: `OpenAIChatModel("llama3", provider=OpenAIProvider(api_key="dummy", base_url="http://localhost:11434/v1"))`, `OpenAIChatModel("gpt-5", provider=OpenAIProvider(api_key="dummy"))`, `AnthropicModel("claude-sonnet-4-6", provider=AnthropicProvider(api_key="dummy"))`, `GoogleModel("gemini-2.5-flash", provider=GoogleProvider(api_key="dummy"))`. Signatures: `OpenAIProvider(base_url=None, api_key=None, openai_client=None, http_client=None)`, `AnthropicProvider(*, api_key=None, base_url=None, anthropic_client=None, http_client=None)`, `GoogleProvider(*, api_key=None, client=None, http_client=None, base_url=None, retry_options=None)`. |
| Import timing (median of 3 fresh subprocesses, ms) | pydantic_ai 788.8; pydantic_ai.mcp 1395.1; pydantic_ai.capabilities 793.1; pydantic_ai.models.openai 1304.6; pydantic_ai.models.anthropic 3007.3; pydantic_ai.models.google 1011.0; pydantic_ai_harness 25.1; pydantic_ai_harness.compaction 935.8; pydantic_ai_harness.ask_user 817.6; pydantic_ai_harness.guardrails 841.6; openai 666.8; anthropic 2374.3; google.genai 496.2; fastmcp 555.4; fastmcp.client 888.6; mcp.server.fastmcp 533.7; keyring 117.3. |
| PyInstaller notes | `pydantic_ai.__init__` calls `importlib.metadata.version("pydantic_ai_slim")` (`copy_metadata` needed). No pydantic_ai hook in `_pyinstaller_hooks_contrib`. Dynamic imports in `_instrumentation.py`, `agent/spec.py`, `durable_exec/__init__.py`, `models/openai/_responses_model.py`. `pydantic_ai_harness` top-level imports lazily (25 ms). |

The spike commands were: `venv/Scripts/python.exe
scripts/measure_agent_tool_context.py` for the surface table; in the temporary
project `uv lock` and `uv sync --locked --python 3.11 --all-extras --group build
--no-install-project`; and temporary spike scripts (not committed) run with the
temporary venv's Python: `explore7.py tmp` (in-process transport over the
patched server copy: read, write, refusals), `explore10.py` and `explore15.py`
(deferred `ToolSearch` capture and scripted `undo` discovery), `explore11.py`
and `explore12.py` (worker thread, `run_stream_events`, `UsageLimits`,
cancellation, provider construction), `explore13.py` and `explore14.py` (import
timing, package sizes, dynamic imports, metadata, keyring set/get/delete). The
patched server copy is not committed; issue 02 implements the seam in
`agent_api/server.py` with tests.

**Consequences**:

- The assistant reuses the complete Agent API surface, the operations layer and
  the one-undo-step contract without any new MCP tool, server setting or surface
  snapshot change; external harnesses and the network token path keep working.
- The app gains roughly 74 MB of installed dependencies and a first-use import of
  about 0.8-3.0 s depending on the provider; startup and Preferences stay free of
  PydanticAI only if the lazy-import rule is enforced by tests in issues 03 and
  05. Issue 10 measures the frozen exe and start-up deltas.
- Full access without per-action approval is a deliberate trust decision: a
  prompt injection in a plan note or object name can try to steer tool calls.
  v1 relies on the read-only switch, visible timeline, undo, Stop, limits,
  cancellation, no crash replay and the user-role boundary for plan text;
  guardrails are deferred and must be revisited after v1 with the recorded
  injection test from issue 09. This is a known residual risk, not a solved one.
- Key storage adds a platform dependency and a headless fallback path; the fake
  store keeps CI deterministic, and the environment override exists for users
  who do not want a stored key.
- The tool exposure is two-tier: the visible budget stays bounded (<= 32,000
  chars writes-on, <= 16,000 read-only), while a discovered tool adds at most 10
  definitions to that request. Deferred discovery costs one model round trip;
  issue 09's compaction and tool-output limits keep long sessions bounded.
- `assistant` becomes a new Qt-free layer with a 90 % line floor and a one-way
  dependency on `agent_api`; `ui` depends on `assistant`; `app` wires the Qt
  facade. The engine stays testable offline with `TestModel`/`FunctionModel`.
- The public `pydantic_ai.capabilities.keywords_search` tail, `ToolSearch`
  deferral and PydanticAI's acceptance of the SDK v1 `FastMCP` server are
  pinned by issue 02 tests and re-checked on every PydanticAI bump; the
  dependency floor/ceiling allows 2.x, while harness pins slim to the matching
  2.83.x line.
- Sessions live outside `.ogp` (issue 08), so no plan format change; a crash
  never replays a tool call or resumes a run. #1182 remains open and owner-gated.
  (Superseded by the ADR-084 addendum, 2026-12-21: option 4.)

**Alternatives considered**:

1. **OpenAI Agents SDK.** Strong OpenAI integration, but provider coverage across
   OpenAI, Anthropic, Google and local OpenAI-compatible endpoints would need
   custom adapters, and it has no equivalent of PydanticAI's typed MCP toolset
   over an existing FastMCP server, `ToolSearch` deferred tools or the harness
   compaction/ask-user capabilities needed here. Rejected.
2. **Google ADK.** Google-centric: other providers need wrapper layers and its
   agent/runtime model is heavier than a single embedded tool-calling loop with
   BYOK and local endpoints. Rejected.
3. **LangGraph.** A graph/state-machine framework for multi-step workflows; its
   checkpointing and state concepts overlap our own session storage and add
   machinery a single agent loop does not need. Rejected.
4. **smolagents.** Code-agent-first (it executes model-written Python), which
   widens the risk surface under full access and untrusted plan text; the plain
   tool-calling mode lacks the MCP toolset, deferred search and streaming event
   surface measured here. Rejected.
5. **Microsoft Agent Framework.** A large multi-agent/workflow framework; more
   surface and dependencies than one in-process assistant needs. Rejected.
6. **mcp-use.** An MCP client/agent helper rather than a typed embedded agent
   runtime with provider extras, Pydantic message types and a harness capability
   set; more custom glue for the same result. Rejected.
7. **A full coding harness or sidecar (OpenCode, Goose, Claude Agent SDK).**
   Requires shipping or installing a separate runtime with its own model
   configuration, filesystem/shell workspace, update channel and telemetry
   posture; the owner chose an embedded Python library and no coding-agent
   features. External harnesses remain available through the Agent API and stay
   unchanged. Rejected.
8. **An own agent loop.** Avoids a dependency, but re-implements provider
   adapters, streaming, retries, tool-call parsing, MCP session handling,
   compaction and typing; PydanticAI and its harness provide these under MIT and
   resolved cleanly with `mcp<2`. Rejected.
9. **Alternative in-process transports and write authorization.** A hand-written
   `AbstractToolset` around `mcp.shared.memory.create_connected_server_and_client_session`
   or an in-process ASGI transport is unnecessary because `MCPToolset` accepts
   the SDK v1 `FastMCP` server directly. Setting the private `_presented_token`
   ContextVar before `agent.run()` worked in the spike but couples the assistant
   to a private variable and to carrying a network token; the explicit
   `write_auth` callback is smaller and leaves the network token gate untouched.
   Rejected.
10. **Alternative tool exposure.** In the original spike, listing all 239 tools cost about 104,598
    estimated tokens per request in PydanticAI's function-tool payload (257,655 on
    the snapshot script); a fixed core set without discovery hides 220 tools
    from a full-access assistant; the built-in keyword search alone misses 8 of
    220 names within the top 10. Core set + custom `ToolSearch` is chosen. The
    external `?toolsets=` URL filter is a visibility filter for external clients
    (#1182 territory), not the assistant's catalog. Rejected.
11. **Alternative key storage.** Storing the key in QSettings plaintext as the
    primary store (readable by any process that can read the user's settings;
    the existing third-party keys use it today), an `.env` file only (awkward for
    GUI users), encrypting with a locally stored key (security theatre), or a
    hosted proxy/account (against BYOK and no telemetry). The OS credential store
    with an env override and a visibly-warned QSettings fallback only when no
    backend exists is chosen. Rejected.
12. **Alternative layer placement.** Putting the engine in `services/` is
    impossible under the layer rule (`services` may not import `agent_api`), and
    putting it under `agent_api/` would mix the published external MCP server
    with an internal consumer; a new one-way `assistant` layer above `agent_api`
    keeps the contract clear. Rejected.
13. **Alternative threading.** `qasync` would replace who owns the Qt loop and
    add a dependency; running the asyncio loop on the main thread would stall the
    UI on provider I/O; a separate process would duplicate the dispatcher and
    `MainThreadBridge` path. A worker thread with its own loop and queued Qt
    signals matches the existing `AgentApiServer` pattern. Rejected.

**Delivery**: stage 1 (#1282 engine, #1283 worker/app wiring, #1284 read-only dock,
#1285 preferences), stage 2 (#1286 full access/switch/undo cards, #1287 context,
prompt and ask-user, #1288 local sessions, #1289 long chats, errors and safety
hardening), stage 3 (#1290 packaging, frozen-exe selftest and performance,
#1291 documentation, translations and release readiness). Each issue keeps the
gates and agent-parity rules stated in epic #1280.

**Addendum (2026-12-23, #1282/#1283 implementation refinements)**: The
implementation keeps the shutdown boundary symmetric: `AssistantHost` owns a
dedicated `MainThreadBridge`, decoupled from `AgentApiServer`'s bridge, so
shutting down the assistant never aborts external Agent API calls and vice versa.
`AgentHost.dispatch` and `AgentHost.build_dispatcher` accept optional
keyword-only `bridge` and `before_run` parameters for atomic main-thread
plan-generation checks: `before_run` raises `PlanChangedError` before the
operation body executes, and the worker thread rejects stale calls before any
hop. Verified PydanticAI 2.83.0 contract notes observed in this repository's
venv: `fastmcp-slim` resolved to 3.4.17, `anthropic` 2.25.0, `openai` 3.76.1,
`google-genai` 3.12.0; `keywords_search(ctx, queries, tools)` returns tool-name
strings; streaming text delivers the initial chunk in `PartStartEvent`
(`TextPart`) and subsequent chunks in `PartDeltaEvent` (`TextPartDelta`); tool
errors with `tool_error_behavior="failed"` return
`ToolReturnPart(outcome="failed")`; `AgentRunResult.usage` is a `@property`;
`ToolSearch(strategy=..., max_results=10, tools=deferred_names)` auto-defers the
named MCP tools.

**Addendum (2026-12-30, #1284 and #1285)**

The View action toggles a read-only dock with Ctrl+Shift+A. Closing the dock keeps
the in-memory conversation. A plan or provider change cancels the turn and drops
the session before the next request, so previous messages cannot be forwarded to
a different provider. A compatible endpoint's saved key is bound to the URL for
which it was entered. A locked vault reports an error. Only a missing backend
allows new keys in local settings, with a visible plaintext warning.
Test connection makes a single model request without attaching a toolset or plan.
Setup is complete on saving a model with a cloud key or a compatible endpoint.
The owner approved an ADR-084 security exemption for `configure_assistant`.
An agent cannot configure its own credentials or redirect the user's plan context.

**References**: epic #1280; issues #1281-#1291, #1182, #810; ADR-036 (write
token gate), ADR-084 (agent parity and the operations layer), ADR-085 (guard
tests and affected-test selection), ADR-090/ADR-083 (documentation rules);
`tests/data/agent_api_surface.json`; `scripts/measure_agent_tool_context.py`;
`src/open_garden_planner/agent_api/server.py`, `registry.py`, `providers.py`,
`bridge.py`; `src/open_garden_planner/app/agent_host.py`; §8.19, §8.38.
