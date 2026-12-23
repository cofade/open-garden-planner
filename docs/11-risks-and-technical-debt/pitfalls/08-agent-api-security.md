# Pitfalls: agent API, MCP and security

One entry per lesson, each under its permanent `PF-<AREA>-<NN>` ID. Each entry gives its rule, the test that pins it, its sources and its status. Index: [§11.4](../README.md#114-known-development-pitfalls).

### PF-API-01

- **Rule:** A CLI's success output is sanitised like its failure output before a label shows it, removing every ANSI escape, not only SGR, and the box glyphs that survive escape removal.
- **Pinned by:** none — the body says a test now uses the real CLI output bytes verbatim but names no test file or function.
- **Source:** #366
- **Status:** standing
- **Legacy:** b1faaa9 README L183

- **A CLI's SUCCESS output needs the same treatment as its failure output.** (Issue #366, owner's manual test): the failure path got a condenser (a CLI that rejects its arguments prints its whole help, and the dialog renders that in a one-line label). The success path did not — and `install_to_client` returns the CLI's **stdout** as `detail`, which the dialog appends to the status line. OpenCode 1.18.x frames its confirmation in a coloured box, so the label showed literal `[]90m` fragments and mojibake, because `│`/`◆` are multi-byte and a `QLabel` is not a terminal. Two things had to be stripped, not one: **ANSI is not only SGR** (`ESC [ 2K` erase-line and cursor moves are just as destructive), and the **box glyphs survive escape removal** and have to go separately. Worth noting *which* client: 2.0.16 prints plain text, so probing only the modern binary showed clean output and the bug looked version-specific when it was version-*detection*-specific. The test now uses the real 1.18.32 bytes verbatim.

### PF-API-02

- **Rule:** A capability probe is tri-state, and an indeterminate answer never selects the more dangerous option: only a definitive absence of the flag may choose the legacy argv that fails silently.
- **Pinned by:** none — the body names no test for this rule.
- **Source:** #366
- **Status:** standing
- **Legacy:** b1faaa9 README L185

- **An INDETERMINATE answer must never select the more DANGEROUS option.** (Issue #366, the final pre-merge review's only P0): the client-CLI capability probe returned an empty flag set when it could not read a binary's help, and the caller read empty as "this CLI is too old" — which selected `legacy_cli_argv`, the argv *without* `--global`. On a MODERN CLI that writes a **project** config into the user's current working directory and returns `success=True`; reproduced end to end, with the user config never touched and the dialog row then contradicting the success message it had just shown. The reasoning was backwards because it asked "which answer is absent" instead of "which failure is dangerous": **the modern argv fails loudly (the CLI prints its help), the legacy one fails silently and writes the wrong file.** So the probe is tri-state — `supported` / `unsupported` / `unknown` — and only a *definitive* absence of the flag may take the legacy path. The same review found the probe's `except` still enumerated `(OSError, subprocess.SubprocessError)` at a trust boundary, which invariant 14 forbids and which this module's own `registered_url` comment explains; it is now broad, and `errors="replace"` keeps a single undecodable byte in someone else's help from becoming an exception on POSIX (where `subprocess` decodes in the calling thread, so it would escape into the dialog's `__init__`) or an empty string on Windows (where it kills the reader thread — the silent path that caused this very bug). **A capability check is a three-valued question, and "I could not tell" is an answer.**

### PF-API-03

- **Rule:** An empty or effectively empty config file is recognised before parsing, under the strict policy too, while one byte of junk still fails closed, because empty and unparseable are different failures.
- **Pinned by:** none — the body mentions a companion test but names no test file or function.
- **Source:** #366
- **Status:** standing
- **Legacy:** b1faaa9 README L186

- **"Unparseable" and "empty" are different failures, and only one of them is dangerous.** (Issue #366, the owner's manual test): the onboarding merge's fail-closed rule is "an unreadable file we don't own is left byte-for-byte untouched". The owner's `~/.gemini/config/mcp_config.json` was **0 bytes** — which is what several clients ship before their first MCP server — and the merge reported `Could not read existing … (Expecting value: line 1 column 1 (char 0)); left untouched`. That message is `json.loads("")`. So a fail-closed rule written as "if we cannot use it, do not touch it" quietly answers a question the safety rule never asked: it protects *content*, and a 0-byte file provably has none. The general shape: **a guard phrased around the parser's opinion of the file inherits every quirk of that parser, including its opinion of an empty one.** The fix is a positive notion of emptiness (`_is_effectively_empty`) applied *before* parsing, in both the JSON/JSONC and TOML paths, and it must be applied under the STRICT `replace_on_parse_error=False` policy — otherwise "we protect your file" still quietly excludes "a file you have not written yet". The companion test asserts one byte of junk still fails closed, because the distinction that matters is empty vs corrupt, not lenient vs strict.

### PF-API-04

- **Rule:** A refusal of a case that can be handled is a capability removal, so whenever a guard changes the UI, check what it still offers, since a control demoted to a manual snippet is reported as missing.
- **Pinned by:** none — the body names no test for this rule.
- **Source:** #366
- **Status:** standing
- **Legacy:** b1faaa9 README L187

- **A refusal nobody asked for is a capability removal wearing a safety hat.** (Issue #366, same manual test, and a decision reversal recorded in ADR-035): a too-old client CLI was made to refuse rather than be handled, on the reasoning that its flags and config shape were unverified. The consequence was not a clear error — it was `install_method="manual"`, so **the Add button silently disappeared from the dialog**, and the owner reported the button missing. The refusal was also unnecessary: running the older binary against a throwaway config showed it writes the *user* config when the newer flag is absent, i.e. the fallback was not merely tolerable but correct. Three lessons. (1) **When a guard changes what the UI offers, check what the UI now offers** — a refusal that demotes a control to a snippet is a feature removal, and it will be reported as "the button is missing" rather than as the error it actually is. (2) **The blast radius of a safety decision is wider than the code it guards**: one `install_method` value moved a button. (3) **A CLI's config shape can differ between generations, not just its flags** — 1.18.x stores servers flat as `mcp.<name>` where 2.x nests them, so supporting both generations means the *reader* must accept both too, or it reports a working registration as absent. The manual snippet must follow the installed generation for the same reason: a snippet in the wrong shape is silently ignored, which reads as "OGP is broken".

### PF-API-05

- **Rule:** A CLI's capability is verified by probing the resolved binary's own help for each required flag, not its documented interface, as `PATH` may resolve another version a `shutil.which` stub never shows.
- **Pinned by:** none — the body mentions a test with the real help text as a fixture but names no test file or function.
- **Source:** #366
- **Status:** pointer → [ADR: ADR-035: AI Client Onboarding — Safe Cross-App Config Registration (US-D1.6)](../../09-architecture-decisions/ADR-035-ai-client-onboarding-safe-cross-app-config-registration-us.md#adr-035-ai-client-onboarding--safe-cross-app-config-registration-us-d16)
- **Legacy:** b1faaa9 README L189

Held in [ADR: ADR-035: AI Client Onboarding — Safe Cross-App Config Registration (US-D1.6)](../../09-architecture-decisions/ADR-035-ai-client-onboarding-safe-cross-app-config-registration-us.md#adr-035-ai-client-onboarding--safe-cross-app-config-registration-us-d16). The entry keeps the rule and its pin; the account is in the link.

### PF-API-06

- **Rule:** A refusal leaves the filesystem exactly as found, so the backup is taken only once a write is certain, tests assert the whole directory listing, and a backup that is made is reported to the user.
- **Pinned by:** none — the body mentions a test asserting the directory listing but names no test file or function.
- **Source:** #366
- **Status:** pointer → [ADR: ADR-035: AI Client Onboarding — Safe Cross-App Config Registration (US-D1.6)](../../09-architecture-decisions/ADR-035-ai-client-onboarding-safe-cross-app-config-registration-us.md#adr-035-ai-client-onboarding--safe-cross-app-config-registration-us-d16)
- **Legacy:** b1faaa9 README L191

Held in [ADR: ADR-035: AI Client Onboarding — Safe Cross-App Config Registration (US-D1.6)](../../09-architecture-decisions/ADR-035-ai-client-onboarding-safe-cross-app-config-registration-us.md#adr-035-ai-client-onboarding--safe-cross-app-config-registration-us-d16). The entry keeps the rule and its pin; the account is in the link.

### PF-API-07

- **Rule:** A parse error and a shape error get different policies: a readable file whose container key has the wrong type fails closed whatever its ownership, because replacing it discards the user's data.
- **Pinned by:** none — the body names no test for this rule.
- **Source:** #366
- **Status:** pointer → [ADR: ADR-035: AI Client Onboarding — Safe Cross-App Config Registration (US-D1.6)](../../09-architecture-decisions/ADR-035-ai-client-onboarding-safe-cross-app-config-registration-us.md#adr-035-ai-client-onboarding--safe-cross-app-config-registration-us-d16)
- **Legacy:** b1faaa9 README L192

Held in [ADR: ADR-035: AI Client Onboarding — Safe Cross-App Config Registration (US-D1.6)](../../09-architecture-decisions/ADR-035-ai-client-onboarding-safe-cross-app-config-registration-us.md#adr-035-ai-client-onboarding--safe-cross-app-config-registration-us-d16). The entry keeps the rule and its pin; the account is in the link.

### PF-API-08

- **Rule:** A best-effort reader of untrusted input catches `Exception` once at the ingestion chokepoint and never enumerates exception families, because any family left out, such as `RecursionError`, escapes.
- **Pinned by:** none — the body names no test for this rule.
- **Source:** #366
- **Status:** pointer → [ADR: ADR-035: AI Client Onboarding — Safe Cross-App Config Registration (US-D1.6)](../../09-architecture-decisions/ADR-035-ai-client-onboarding-safe-cross-app-config-registration-us.md#adr-035-ai-client-onboarding--safe-cross-app-config-registration-us-d16)
- **Legacy:** b1faaa9 README L193

Held in [ADR: ADR-035: AI Client Onboarding — Safe Cross-App Config Registration (US-D1.6)](../../09-architecture-decisions/ADR-035-ai-client-onboarding-safe-cross-app-config-registration-us.md#adr-035-ai-client-onboarding--safe-cross-app-config-registration-us-d16). The entry keeps the rule and its pin; the account is in the link.

### PF-API-09

- **Rule:** A flag that gates a destructive operation is enforced at the seam, inside the merge itself, because a check placed only at the call sites its author thought of is bypassed by every other path.
- **Pinned by:** none — the body names no test for this rule.
- **Source:** #366
- **Status:** pointer → [ADR: ADR-035: AI Client Onboarding — Safe Cross-App Config Registration (US-D1.6)](../../09-architecture-decisions/ADR-035-ai-client-onboarding-safe-cross-app-config-registration-us.md#adr-035-ai-client-onboarding--safe-cross-app-config-registration-us-d16)
- **Legacy:** b1faaa9 README L194

Held in [ADR: ADR-035: AI Client Onboarding — Safe Cross-App Config Registration (US-D1.6)](../../09-architecture-decisions/ADR-035-ai-client-onboarding-safe-cross-app-config-registration-us.md#adr-035-ai-client-onboarding--safe-cross-app-config-registration-us-d16). The entry keeps the rule and its pin; the account is in the link.

### PF-API-10

- **Rule:** A construction contract of the Agent API server is a contract with every builder, including the one `--selftest` builds, so an extension is checked by `--selftest`, not only pytest (since #826 the selftest serves `stub_dispatcher()`, which names no operation, so a new tool cannot break it).
- **Pinned by:** none — the body names only the frozen exe's `--selftest` run, which is not a pytest test.
- **Source:** #277, #291, #365
- **Status:** standing
- **Legacy:** b1faaa9 README L195

- **A required dataclass field is a contract with an explicit consumer list, not a struct you can extend freely.** (Issue #365): adding `new_plan`/`open_plan` to `agent_api.providers.AgentProviders` is two lines that five test harnesses and one production path pick up automatically *only if you go and edit them*. The one that bites is `main.py`'s `--selftest`, which builds its own throwaway `AgentProviders` to prove the Agent API can bind. All 6304 ordinary tests passed while `--selftest` failed with `TypeError: missing 2 required positional arguments` — the product path constructs the real providers from the application, and every harness that touches it had been updated. Same class as #277 and #291: a subsystem dead while the process is alive. When you extend it, run `--selftest` (exit 0) rather than trusting a green `pytest`. The per-field bundle is gone since #826 (`AgentProviders` was replaced by `OperationDispatcher`; `main.py` builds `stub_dispatcher()`), but the lesson stands for any change to how the server is built.

### PF-API-11

- **Rule:** A tool's declared return model is part of its contract, so a test calls the tool itself over the wire, not only its provider, because the model is constructed only between the two.
- **Pinned by:** none — the body names no test for this rule.
- **Source:** #365
- **Status:** standing
- **Legacy:** b1faaa9 README L197

- **A tool's declared return model is part of its contract, and testing the provider is not the same as testing the tool.** (Issue #365): `new_plan` and `open_plan` first shipped returning `ExportResult(**result)` while their providers returned a dict with no `format` key and a `None` `file_path` against a `str` field. Both therefore raised a pydantic `ValidationError` on **every successful call over the wire** — after the document had already been replaced — while all 22 body-level tests passed, because the main-thread body builds a plain dict and never constructs the model. The two lines between provider and tool were the untested part. A `BaseModel` on a tool's return type is a contract, and it needs coverage at the same level as the handler.

### PF-API-12

- **Rule:** A fail-closed merge is safe only while its reader understands the real format, so JSONC gets a tolerant character-scanning reader scoped to that format, and the strict JSON reader still raises.
- **Pinned by:** none — the body mentions a negative test for the strict reader but names no test file or function.
- **Source:** #366
- **Status:** pointer → [ADR: ADR-035: AI Client Onboarding — Safe Cross-App Config Registration (US-D1.6)](../../09-architecture-decisions/ADR-035-ai-client-onboarding-safe-cross-app-config-registration-us.md#adr-035-ai-client-onboarding--safe-cross-app-config-registration-us-d16)
- **Legacy:** b1faaa9 README L198

Held in [ADR: ADR-035: AI Client Onboarding — Safe Cross-App Config Registration (US-D1.6)](../../09-architecture-decisions/ADR-035-ai-client-onboarding-safe-cross-app-config-registration-us.md#adr-035-ai-client-onboarding--safe-cross-app-config-registration-us-d16). The entry keeps the rule and its pin; the account is in the link.

### PF-API-13

- **Rule:** A file the app does not own is never re-serialised: a foreign config is parsed read-only and only the affected table's line span is rewritten, so the user's comments and formatting survive.
- **Pinned by:** none — the body names no test for this rule.
- **Source:** #366
- **Status:** pointer → [ADR: ADR-035: AI Client Onboarding — Safe Cross-App Config Registration (US-D1.6)](../../09-architecture-decisions/ADR-035-ai-client-onboarding-safe-cross-app-config-registration-us.md#adr-035-ai-client-onboarding--safe-cross-app-config-registration-us-d16)
- **Legacy:** b1faaa9 README L199

Held in [ADR: ADR-035: AI Client Onboarding — Safe Cross-App Config Registration (US-D1.6)](../../09-architecture-decisions/ADR-035-ai-client-onboarding-safe-cross-app-config-registration-us.md#adr-035-ai-client-onboarding--safe-cross-app-config-registration-us-d16). The entry keeps the rule and its pin; the account is in the link.

### PF-API-14

- **Rule:** A CLI's default scope can silently write a project config into the user's working directory, so its flags are verified by running `--help` and each load-bearing scope flag is asserted in the argv.
- **Pinned by:** none — the body recommends an argv test but names no test file or function.
- **Source:** #366
- **Status:** standing
- **Legacy:** b1faaa9 README L200

- **A CLI's default scope can write into the user's project directory.** (Issue #366): `opencode mcp add` writes the **project** config unless `--global` is passed. Omitting the flag does not fail — it silently drops an `opencode.json` into whatever directory the user happened to be in, and the registration appears to work while applying to nothing. Verify a CLI's flags by *running* `--help` (this one was verified by running it), and pin any scope/flag that is load-bearing with a test asserting its presence in the argv.

### PF-API-15

- **Rule:** Code ingesting untrusted files catches `Exception` once at the ingestion seam and logs and skips, while trusted bundled input keeps narrow typed catches so packaging bugs still fail loudly.
- **Pinned by:** `tests/unit/test_ai_client_onboarding.py::test_corrupted_existing_file_is_replaced_not_fatal`
  (the current untrusted-file seam; the original smart-symbol loader and its test were removed in #1009)
- **Source:** #236
- **Status:** standing
- **Legacy:** b1faaa9 README L244

- **At a trust boundary that ingests untrusted files, catch `Exception` at the ingestion seam — do NOT enumerate exception families** (US-C4 smart symbols, PR #236, found over three senior-review rounds). The smart-symbol library loaded user-dropped JSON (`<app-data>/smart_symbols/*.json`; removed in #1009). The contract — "a bad user file must never crash the app" — was first enforced by catching `(OSError, JSONDecodeError, ValueError)`. That broke three times in a row, each a different exception family escaping the too-narrow catch: (1) `from_dict`'s dry-run `generate()` raised `ArithmeticError`/`TypeError` (divide-by-zero, `9**9**9` overflow, `round(x, float)`) — none subclass `ValueError`; (2) a deeply-nested expression (`"+".join(["1"]*5000)`) raised `RecursionError` (a `RuntimeError`) *during `ast.parse`*; (3) a non-dict `parameters` entry (`[42]`) raised `AttributeError` in `from_dict`'s **structural** phase, which runs *before* the dry-run and so bypassed `generate()`'s wrapper entirely. Each "fix" added the family that bit it, then re-declared victory — the losing game. The real fix is structural: the **user-file load loop catches `Exception`** (log-and-skip), so *any* failure of `from_dict` on untrusted input is non-fatal **by construction** (`smart_symbol_library.py`); the **bundled** load loop stays narrow (`ValueError`/`OSError`/`JSONDecodeError` → crash-loud) so our own packaging bugs still surface and stay tested. `BaseException` (Ctrl-C/`SystemExit`) deliberately still propagates. Defense in depth: `generate()` also wraps its body in `except Exception → SmartSymbolError` (for the *runtime* regeneration path — param edits, deserialization — which doesn't go through the loader), the evaluator caps AST node count (`parametric_eval._MAX_NODES`) so its recursion surface is bounded, and `from_dict` guards `isinstance(data, dict)`. Rule: when code ingests untrusted data, put **one broad catch at the ingestion seam**; keep narrow typed catches only for trusted/first-party input (where a surprise exception *should* be loud). Enumerating exception families at a trust boundary is a recurring bug, not a safety measure.

### PF-API-16

- **Rule:** Agent API descriptions state the CAD Y-up frame, origin bottom-left with +x east and +y north so a negative dy moves south, and the prose is corrected rather than `dy` negated in a tool.
- **Pinned by:** `tests/unit/test_agent_api_auth.py::test_move_object_description_uses_y_up_compass_frame`
- **Source:** #267
- **Status:** standing; narrative in [archive/12-incident-narratives.md](../archive/12-incident-narratives.md#archive-l282-agent-api-described-the-compass-backwards-issue-267-fixed)
- **Legacy:** b1faaa9 README L282

### PF-API-17

- **Rule:** Agent creation feeds a Qt-free validated dict to the loader, `ProjectManager._deserialize_item_core`, inside one undo command, and is tested through create, read, save, load and read again.
- **Pinned by:** none — the body describes integration tests and a drift guard but names no test file or function.
- **Source:** #329
- **Status:** standing
- **Legacy:** b1faaa9 README L442

- **Agent creation must share the loader's construction path and its undo boundary (US-D2.5, #329).** The tempting implementation is to instantiate each shape class directly from its geometry parameters, but that creates a second set of defaults and serialization assumptions beside `ProjectManager._deserialize_item_core`. The safer contract is a Qt-free validation/dict builder followed by the loader on the Qt main thread; integration tests then prove the saved snapshot and live geometry agree. The same boundary matters for composites: a `HOUSE`'s derived `ROOF_RIDGE` is created in the same `CreateItemsCommand`, so one agent call has one Ctrl+Z step and cannot leave an orphaned ridge. Callout UUIDs are persisted explicitly because a visually correct callout whose id changes on save/load breaks every subsequent agent reference. The durable lesson is to test create -> read -> save/load -> read, not only the immediate canvas item, and to make every deliberate unsupported type visible through the discovery tool and a drift guard.

### PF-API-18

- **Rule:** A geometry API reads live scene-space vertices through `mapToScene`, refuses an unchanged request as a no-op, and never half-runs the solver on a constrained item: since #825 it solves the whole component on a trial and commits it as one step or refuses with nothing changed.
- **Pinned by:** `tests/integration/test_agent_api_geometry.py::test_rotated_polygon_geometry_is_live_scene_space_and_round_trips_exactly`; `tests/integration/test_agent_api_writes.py::test_constrained_geometry_read_and_every_d26_write_keep_the_constraint`
- **Source:** #330
- **Status:** standing
- **Legacy:** b1faaa9 README L464

**A stable geometry API must read live transforms, and a constrained write must refuse rather than half-run the solver** (US-D2.6, #330, 2026-09-25): the tempting shortcut was to reuse `get_object(raw=True)` and the serializer's polygon points. That is wrong for an edit contract — serializer points are pre-rotation storage, while the agent needs the vertices' current scene positions; at 215° the two frames visibly diverge. The inverse shortcut is equally subtle: `mapToScene` followed by `mapFromScene` moved a rotated polyline by about `5.7e-14 cm`, enough to make an unchanged request look like a real mutation even though the drift was invisible. `ui/canvas/geometry_inspect.py` therefore maps live vertices with `mapToScene`, and `geometry_apply.local_vertex_for_scene` reuses the exact local `QPointF` for an unchanged request within `1e-9 cm`. `set_vertex` then refuses that unchanged request as a no-op before any command is built, so the read/write pair cannot pollute history. The second trap is policy: the live constraint solver can move several connected items, so a one-shot agent tool that moved only the addressed object would silently violate intent. `_agent_require_unconstrained` now refuses every geometry write with the blocking constraint type/UUID, while unauthenticated `get_geometry` lists those constraints. Refusals happen before command execution, so scene, graph, history, and dirty state stay untouched. Pinned by `tests/integration/test_agent_api_geometry.py::test_rotated_polygon_geometry_is_live_scene_space_and_round_trips_exactly`, `tests/integration/test_agent_api_writes.py::test_constrained_geometry_read_and_every_d26_write_keep_the_constraint`, and the default-on orchestration tests. Lesson: for geometry APIs, document and test the coordinate frame at the transform boundary; for multi-item solvers, a refusal with an inspectable reason is safer than a partial mutation. Amended by #825 (ADR-036 addendum): the writes now run the committed solve of the whole component on a trial (`ui/operations/constrained.plan_constrained`), check every constraint, and commit one step or refuse; the partial mutation this entry warns against is still never made.

### PF-API-19

- **Rule:** A guard sits at the trust boundary or key space, not where the code is: catch broadly and validate the field relied on, derive keys directly, and report a mismatched requested year as a miss.
- **Pinned by:** `tests/unit/test_agent_succession_review_fixes.py`
- **Source:** #366, #374
- **Status:** standing
- **Legacy:** b1faaa9 README L519 (legacy 11.4.1)

The `set_succession_plan` work passed 6635 tests, an out-of-process dogfood
harness, and a real manual test in the built exe. The final review still found
three defects, and all three are the same mistake: **a guard that sits at the
wrong boundary**. Each one was fixed and pinned by
`tests/unit/test_agent_succession_review_fixes.py` (21 tests, each failing
against the pre-fix code).

1. **A guard around the parse does not cover the parse's consequences.**
   `PlantingRecord.from_dict` does `data["year"]` and never type-checks, so a
   `.ogp` carrying `{"year": "2025"}` produced a record whose `year` was the
   *string* `"2025"`. Both readers caught four enumerated exception types around
   the `from_dict` call - and the row sailed through, because nothing had thrown
   *yet*. The `TypeError` arrived later, inside `get_records_for_area`'s sort:
   outside the loop the guard was protecting, and inside a Qt signal handler
   whose own handler catches only `RuntimeError`. That is an uncaught exception
   in the event loop, the `qFatal()`/abort shape #366 recorded. **Enumerating
   exception types at an ingestion seam is a guess about a parser you do not
   control; catch broadly (invariant 14: a `.ogp` is untrusted input) AND
   validate the field you actually depend on** - here
   `_read_crop_rotation_record` in `app/application.py` catches `Exception` and
   requires `isinstance(rec.year, int)`. A list year, a `None` year and a
   missing year are now all dropped instead of detonating later.

2. **Re-resolving a name through the bundled DB silently drops every
   non-bundled species.** The write validator collected species *names* from the
   bundled database plus the plants placed on the canvas, then pushed all of
   them back through `lookup_species` to get keys. A Permapeople or custom
   species has no bundled record, so it resolved to `None` and was skipped: the
   roster missed every custom plant, and `set_succession_plan` refused a species
   the app had just shown the agent - while the sibling tool `set_species`
   accepted it. **Three agent tools disagreeing about one plant is a worse
   failure than any one of them being wrong**, and it was invisible because
   every bundled species worked. The validator now derives keys directly,
   `_agent_known_species_keys()` calling `species_key(dict)` (ADR-016) on the
   plant's own `metadata["plant_species"]`, never a round trip through the
   bundled index. Same class as the `species_key` corollary above: **derive the
   key; do not resolve a name back to the thing you already had.**

3. **A stored object that holds one year must not answer a question about
   another year.** `get_succession_plan(bed_id, year=2027)` on a bed holding a
   2026 plan returned `has_plan: true`, 2026 entry dates, and `season: null` on
   every entry - because the season is derived from the requested year and the
   dates are not. `null` reads as a data fault, not as "that is next year's
   question", so the agent had no way to tell a mismatch from corruption. The
   view now reports `has_plan: false` and carries a `plan_year` field naming the
   year the bed actually has. **When a store is keyed by a dimension the caller
   supplies, an explicit parameter that does not match the store is a miss, not
   a hint to return the wrong row** - and the miss must be legible in the
   response shape.

The common thread: each guard was written where the *code* was, not where the
*trust boundary* or the *key space* is. Review found all three; the suite and the
dogfood harness found none of them.

### PF-API-20

- **Rule:** An agent wrapper is tested against the engine, not literals from the issue text, because a fall-through default, a name copied from prose or an invisible hierarchy yields a plausible wrong value.
- **Pinned by:** none — the body describes an equality test and an AST drift guard but names no test file or function.
- **Source:** #332, #333
- **Status:** standing; narrative in [archive/12-incident-narratives.md](../archive/12-incident-narratives.md#archive-l737-six-defects-a-single-package-found-and-what-each-one-was-really-about-us-d33-332--us-d34-333)
- **Legacy:** b1faaa9 README L737 (legacy 11.4.3)

### PF-API-21

- **Rule:** Agent tools are tested as public MCP calls on the production provider graph, and each answer uses the GUI's own generators, selected record and UI language across the whole requested period.
- **Pinned by:** `tests/integration/test_agent_task_soil_tools.py::TestRealMcpTransport`; `tests/integration/test_agent_task_soil_tools.py::test_calendar_generates_the_full_requested_year`; `tests/integration/test_agent_task_soil_tools.py::test_explicit_task_window_generates_its_calendar_tasks`; `tests/unit/test_agent_task_tools.py::test_calendar_clips_cross_year_tasks`; `tests/integration/test_agent_task_soil_tools.py::test_propagation_tasks_use_the_gui_calculator`; `tests/integration/test_agent_task_soil_tools.py::test_global_fallback_uses_global_history_for_staleness`; `tests/integration/test_agent_task_soil_tools.py::test_amendment_names_follow_the_ui_language`; `tests/unit/test_task_generator.py::test_bundled_multiyear_harvest_includes_prior_frost_anchors`; `tests/integration/test_agent_task_soil_tools.py::test_absolute_propagation_override_has_one_shared_identity`
- **Source:** #332, #333
- **Status:** standing
- **Legacy:** b1faaa9 README L820 (legacy 11.4.4)

- **Call the public tool with the production provider graph.** The first
  handover reported 6951 passing tests, but a real MCP client against the frozen
  exe found `get_soil_status` failing with six missing model fields,
  `get_soil_mismatches` failing with missing `total`, and the soil prompt failing
  likewise. Providers returned aggregate `beds` envelopes while the server
  constructed single-bed models. The purported real-client suite only called
  provider methods and prompt renderers directly. Explicit aggregate schemas
  now preserve per-bed coverage; the prompt extracts its requested bed.
  `TestRealMcpTransport` in `tests/integration/test_agent_task_soil_tools.py`
  calls all nine tools and both prompts through the app's own dispatcher
  (`app._agent_host.build_dispatcher()`).
  Four status/prompt tests and a separate mismatch test were observed failing
  before the fix. Stub registration and direct provider success are evidence
  about different boundaries.
- **Generate a requested period before applying urgency.** A plant with April
  sowing and June/July harvest returned an empty, fully-covered annual calendar
  when queried in October. Future years were also empty because `year` never
  reached generation. `actionable_only=False` retains the schedule for agent
  annual/explicit-window reads while GUI reminders keep their existing default.
  A December-to-January task was dropped from both years; intervals are now
  clipped to year boundaries. Pinned by
  `test_calendar_generates_the_full_requested_year`,
  `test_explicit_task_window_generates_its_calendar_tasks` and
  `test_calendar_clips_cross_year_tasks`, all observed failing first. Propagation
  was absent because no plans were supplied to its generator. The extracted
  `build_propagation_plans` is now shared with the GUI and honors seed data and
  user overrides; `test_propagation_tasks_use_the_gui_calculator` failed for both
  current and future years before the fix.
- **Provenance and staleness must follow the same selected record.** An old
  global test was reported with `record_source=global` and
  `is_test_overdue=false` because staleness checked the bed's empty history.
  The service now resolves record/source/history together, and the existing
  record-only method delegates to it. Pinned by
  `test_global_fallback_uses_global_history_for_staleness` (failed first).
- **Language and input types must be checked at the actual boundary.** A
  German amendment test pinned English names, contrary to the API contract.
  Recommendation names now use the existing `Amendment.display_name(language)`;
  `test_amendment_names_follow_the_ui_language` failed first with English
  `Dolomite lime`/`Compost` versus `Dolomitkalk`/`Kompost`. MCP's permissive
  numeric validation also converted booleans and numeric strings into soil
  readings before the stricter domain validator saw them. Strict numeric
  annotations prevent that; three malformed-input transport cases failed first.
  The translator unit test now requests `qtbot`: it previously depended on an
  unrelated test creating QApplication, so a targeted run failed while the full
  run passed.

- **The requested year is not necessarily a task's frost-anchor year.** Round
  two reproduced bundled garlic sowing on October 15–29, 2026 only when the
  request extended into 2027. Bundled asparagus harvest uses offsets 104–156
  weeks, so a 2026 calendar must also consider prior anchors. Period generation
  now derives an anchor range from the actual calendar and propagation offsets,
  filters overlapping dates and preserves canonical anchor-year IDs. Annual
  calendars and task windows share this path. Both the garlic integration test
  and `test_bundled_multiyear_harvest_includes_prior_frost_anchors` failed first.
- **No recommendation is not a soil-health assessment.** An existing lab-only
  record (`n_ppm=100`, no kit levels) correctly returned unknown health and no
  amendments, yet the prompt claimed every measured value was near target.
  Neutral prompt/tool prose now states the engine's limited conclusion and
  names the unconverted lab readings. The real-client
  `test_lab_only_reading_is_not_presented_as_near_target` failed first.
- **Absolute dates need an absolute identity.** Wider frost-anchor generation
  reapplied a saved March 10 propagation override for every anchor, making three
  tasks in an annual read and five in a three-year read. The dates agreed but
  anchor-year IDs differed, so deduplication failed. The shared propagation
  generator now assigns overridden steps to their start-date year; relative
  steps retain anchor-year IDs. GUI and agent therefore agree.
  `test_absolute_propagation_override_has_one_shared_identity` failed first and
  checks identity, one result, GUI convergence and annual month counts.

### PF-API-22

- **Rule:** A security property the product relies on is set explicitly, `TransportSecuritySettings` naming the bound port and no wildcard, and asserted on that object, as a library default can mask its removal.
- **Pinned by:** none — the body describes black-box and object-level tests but names no test file or function.
- **Source:** none recorded
- **Status:** standing
- **Legacy:** b1faaa9 README L1086

- **A product surface can be "protected" by a library default nobody pinned.** Symptom: the Agent API's only barrier against a web page reaching it through DNS rebinding was the mcp SDK's Host/Origin validation, and the declared floor (`mcp>=1.12`) admitted SDKs that leave it **off** — measured: on 1.22.0 a crafted `Host: evil.example` initialize returned HTTP 200 with a full MCP result, where the 1.30.0 wheel answers 421. No shipped exe was known to be exposed, because every release happened to bundle a 1.30-era wheel. Root cause: the property belonged to *whichever wheel resolved at build time*, not to the product. Fix: `build_server` now takes the host/port it binds and passes explicit `TransportSecuritySettings`, and the floor rises to `mcp>=1.23`. The instructive part is the test design: with mcp 1.30.0 installed, the black-box 421/403 tests **pass even with our settings deleted** (measured). So does a naive object-level assertion that the settings are not None and the flag is True — the SDK auto-enable returns exactly such an object. What actually detects the removal is asserting something the default cannot satisfy: that `allowed_hosts` names the **bound port** and that no entry is a wildcard. Measured: deleting the `transport_security=` argument fails 3 of the 4 object-level tests. *A test that passes because of a library default is not testing your code; assert the configuration object as well as the behaviour it produces.*


### PF-API-23

- **Rule:** Cancellation and abandoned queued export calls must prevent later writes and release animation leases exactly once on Qt.
- **Pinned by:** `tests/integration/test_plan_sun_controls.py::test_gui_cancel_wins_when_readiness_finishes_in_same_event_turn`; `tests/integration/test_plan_sun_controls.py::test_abandoned_bridge_hop_cannot_pause_animation_or_write_later`
- **Source:** #315, PR #533, ADR-062
- **Status:** standing; narrative in [archive/14-plan-timeline.md](../archive/14-plan-timeline.md)
- **Legacy:** none (new entry)

Readiness completion masked Cancel, while a bridge timeout left stateful calls queued. An export operation now synchronizes abandonment with begin/render admission and queues lease cleanup on Qt. Already-started rendering returns its actual outcome. See section 8.31 and ADR-062 for the current lifecycle contract.
### PF-API-24

- **Rule:** A tool's docstring, indentation included, is part of the published surface: the SDK publishes `fn.__doc__` as is and Python 3.13 strips docstring indentation at compile time, so moving a tool to another nesting depth or another Python changes its description.
- **Pinned by:** `tests/unit/test_agent_api_surface.py::test_live_surface_matches_snapshot`; `tests/unit/test_agent_api_surface.py::test_toolchain_move_with_changed_surface_is_refused_not_diffed`
- **Source:** #811, #812, ADR-084
- **Status:** standing
- **Legacy:** none (new entry)

FastMCP takes a tool's description from `fn.__doc__` unchanged. On Python 3.11 that string keeps
the source indentation of every line after the first, so when #812 moved the tools out of
`build_server()` into `agent_api/tools/*.py`, the write tools had to stay one level deeper (inside
`if r.writes_active:`) and the four file tools, open before #812, had to keep their shallower
indentation, or 31 descriptions would have changed by whitespace alone. Python 3.13 strips that
indentation at compile time, so the same source publishes different descriptions there. The
golden snapshot catches the first case as a diff; it records the toolchain (Python minor, `mcp`,
`pydantic`) and, when the surface differs under another toolchain, says the difference may be the
toolchain's instead of printing a diff of 58 re-indented descriptions. Never re-indent or re-wrap
a tool's docstring as a side effect of moving it; a toolchain move that changes the surface is
regenerated in a change of its own.

### PF-API-25

- **Rule:** Overriding `FastMCP.list_tools` to hide tools also switches off the SDK's JSON-schema check of the result of every tool that is not in the listing the call finds, so a hidden tool is a visibility filter, never a sandbox, and its own argument validation must still refuse a malformed call.
- **Pinned by:** `tests/integration/test_agent_api_toolsets.py::test_a_hidden_tool_is_still_callable`
- **Source:** #812, ADR-084
- **Status:** standing
- **Legacy:** none (new entry)

The `?toolsets=` filter (`AgentMCP.list_tools`) returns fewer tools than are registered. The MCP
SDK's low-level server (`mcp` 1.30, `lowlevel/server.py`, `_get_cached_tool_definition`) looks a
called tool up in the definitions the last listing returned and validates the structured result
against that tool's `outputSchema`; for a tool it does not find it logs "not listed, no
validation will be performed" and calls it anyway. (The SDK's check of the arguments is off for
every tool: FastMCP registers its handler with `call_tool(validate_input=False)`, `fastmcp/
server.py` ~324, so the arguments are only ever checked by FastMCP's own pydantic validation.)
The call still works and the write-token check still runs (it is in the handler, not the
listing), and the pydantic validation still refuses a malformed call, which is what the pinning
test asserts. Overriding the
public `list_tools` was chosen over rewriting the SDK's private list handler, which would keep
that check at the cost of depending on SDK internals. Never present a hidden tool as
unreachable, and never rely on the SDK's schema check alone for a tool that may be hidden.

**Across clients.** The tool cache is one per server, not per client or session. In `mcp` 1.30.0
`lowlevel/server.py` (~461-465) the list handler clears the shared `_tool_cache` and refills it
with whatever the call returned, so after a `?toolsets=core` client lists, the cache holds core
tools only, for every client. An unfiltered client's calls stay correct only because a cache
miss re-lists in the caller's own context (`_get_cached_tool_definition`, ~487-490) and so
finds the tool. Do not "optimise" the miss away (a cache that is read without that refresh, an
override that returns the cached definition): a filtered client would then strip the result
check from every other client's calls. Pinned by `tests/integration/test_agent_api_toolsets.py::
test_a_filtered_client_does_not_switch_off_validation_for_an_unfiltered_one`, which watches the
SDK's own "not listed" warning: the filtered client's call logs it, the unfiltered client's
call, made after the filtered one listed, does not.

### PF-API-26

- **Rule:** Put a rule the GUI and the agent share in the shared object (the operation, a `ui/operations/resolve.py` helper, the command or the widget state the GUI also drives), never only in the agent's path: an agent-only rule makes the two surfaces give different outcomes for one action, and an agent-only special case for state the GUI also changes is skipped by the GUI's path.
- **Pinned by:** `tests/unit/test_app_settings_operations.py::test_the_two_frost_thresholds_are_stored_as_given`; `tests/integration/test_agent_3d_control.py::test_a_date_set_on_the_sun_clock_ends_the_years_ahead_jump`; `tests/integration/test_agent_3d_control.py::test_the_owners_date_edit_ends_the_years_ahead_jump_too`
- **Source:** #835 (review rounds 5 and 6), #825, epic #810, ADR-084 addendum (#835, "each rule in the shared object"), ADR-036 addendum (#825)
- **Status:** standing
- **Legacy:** none (new entry)

Two incidents in agent parity P4. A frost-threshold order check (red warmer than orange refused) was added to both paths, then kept only in the agent's `set_app_setting`, so the agent was refused a pair Preferences stores; it was removed from both. The years-ahead jump's origin was forgotten by a special case in the `set_sun_clock` operation only, so the owner's own date edit kept a stale jump; the rule moved into `GrowthJump._on_date`, which every date change reaches. #825 replaced two agent-only refusals of constrained objects and group members with the GUI's own rules (`ui/operations/constrained.py`). Contract: when a review finds a rule missing on one path, fix it where both paths pass; a rule that stays agent-only (a refusal the GUI cannot produce) is stated as such in the ADR.

### PF-API-27

- **Rule:** A trial that applies an edit to measure it and then puts the plan back must restore every item's stored state exactly (position, rect, points, angle, the constraint list), compared to 1e-9 cm, and fail loudly when it does not: a command whose undo leaves derived geometry in another stored form looks restored and is not.
- **Pinned by:** `tests/integration/test_constrained_agent_tools.py::test_a_trial_that_does_not_restore_fails_loudly`; `tests/integration/test_constrained_agent_tools.py::test_an_error_in_the_trial_is_not_masked_by_the_restore_check`; `tests/integration/test_constrained_agent_tools.py::test_the_gui_species_undo_is_exact`
- **Source:** #825, ADR-036 addendum (#825, "The trial puts the plan back exactly"), ADR-084 addendum (#825)
- **Status:** standing
- **Legacy:** none (new entry)

`plan_constrained` (`ui/operations/constrained.py`) applies the edit and its solve directly, measures each constraint, undoes each step on its own and writes back the captured state. The exact comparison found a real defect: `ApplySpeciesCommand` resized with `set_radius_centered` and its undo left the circle in its centred form, so a plant drawn with its rect away from the origin looked the same after an undo but was stored differently; `set_species` failed on every fresh constrained plant until `build_species_command` handed the command the exact geometry (a GUI fix too). A ridge linked to an owner the edit changes is written back last and not compared (ADR-046 re-derives it). Only after the restore check does the one command run through the stack, so a refusal leaves both stacks untouched.

### PF-API-28

- **Rule:** A GUI handler never shows `str(refused)` of an `OperationRefused`: that is the agent's English sentence and names tools. Map `refused.code` with `core/tools/refusal_messages.message_for` over an exhaustive `code -> self.tr(...)` map kept in the class whose context the texts already have; log and drop a refusal only where the GUI cannot produce it.
- **Pinned by:** `tests/unit/test_gui_refusal_messages.py::test_no_gui_handler_shows_a_refusals_agent_text`; `tests/unit/test_gui_refusal_messages.py::test_the_guard_catches_a_leak`; `tests/unit/test_gui_refusal_messages.py::test_every_declared_code_has_a_status_text`
- **Source:** #821-#834 (agent parity P3), epic #810, section 8.19 "A refusal in the GUI"
- **Status:** standing
- **Legacy:** none (new entry)

When the GUI and the agent share an operation, the refusal text is written for the agent ("Unlock it first with set_layer_property(...)") and is never translated; shown in a status bar it leaks English and tool names into every locale. The resolve helpers raise `OperationRefused` with a code at the source (`constrained`, `invalid_layer_id`, `locked_layer`), so a GUI path maps the code; a plain `ValueError` from a check a GUI path reaches is a bug. Moving a `tr()` string to another class changes its translation context and fails `scripts/check_translations.py`, so the map stays where the text lived. The full rule and the scan are in section 8.19.

### PF-API-29

- **Rule:** A tool whose result names a file or a path on the owner's computer is behind the write token, reads included; an open read returns ids and values only. A path a tool takes is never resolved against the process's working folder: join it through `resolve_plan_relative`, `resolve_export_path` (an output) or `resolve_input_path` (an input), never `Path(text).resolve()`.
- **Pinned by:** `tests/unit/test_agent_api_auth.py::test_registry_gates_exactly_the_hand_written_write_tools`; `tests/unit/test_plan_setup_operations.py::test_relative_paths_are_taken_from_the_plans_folder_not_the_working_folder`
- **Source:** #821-#834 (agent parity P3), #199, epic #810, section 8.19 "Paths and the token"
- **Status:** standing
- **Legacy:** none (new entry)

An agent on loopback without the token may read; a file name of the owner's machine (a season's file, a background image, a template, a recent plan) is information about the owner and is gated like a write (`list_seasons`, `list_background_images`, `list_guild_templates`, `list_plan_templates`, `list_recent_plans`, `list_dxf_layers`). In the frozen build the working folder is the install folder (#199), so a relative path resolved there reads or writes in the wrong place; `default_dialog_dir`, the folder the GUI's dialogs open in, is the base. Tools that existed before P3 keep the gate they shipped with.

### PF-API-30

- **Rule:** Check locked layers on all actual geometry changes, including carried plants, follower vertices and EQUAL partners. Restore the full preview on refusal and undo the whole accepted gesture in one step.
- **Pinned by:** `tests/integration/test_locked_layer_protection.py::test_gesture_refuses_locked_solver_follower`, `tests/integration/test_constrained_agent_tools.py::test_equal_resize_protects_a_partner_on_a_locked_layer`, `tests/integration/test_agent_constraints.py::test_constraints_cannot_carry_a_plant_on_a_locked_layer`
- **Source:** #826, #1174, ADR-084
- **Status:** standing
- **Legacy:** none (new entry)

A locked polygon can change shape with zero translation. Check the solver's vertex corrections as well as positions. After an accepted drag, compare the serialized plan before the drag and after one undo.
