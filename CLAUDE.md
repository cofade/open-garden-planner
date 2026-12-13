# Open Garden Planner - Instructions for Coding Agents

PyQt6 desktop app for precision garden planning with CAD-like metric accuracy.

## Quick Reference

```bash
# Run app
venv/Scripts/python.exe -m open_garden_planner

# Before a push: the selected tests + the guard set (Workflow step 4, ADR-085)
venv/Scripts/python.exe scripts/affected_tests.py   # then the commands it prints
# The full suite: CI's run, and locally on FULL (harness). Parallel, `perf`
# deselected (`addopts`). Compare ratios, not seconds: this machine drifts 37-63% (8.10.4)
venv/Scripts/python.exe -m pytest tests/ -v
# The timing-sensitive tests, which must not share a runner with workers.
# All THREE details are load-bearing: `tests/` (marked cases span directories),
# `-m perf` (or addopts' `-m 'not perf'` wins and nothing runs), and
# `-n 0` (running these across workers is what the split exists to prevent).
venv/Scripts/python.exe -m pytest tests/ -m perf -n 0
# One file or a few tests: `-n 0` skips worker start-up (24 tests: 12.2 s vs 17.0 s).
venv/Scripts/python.exe -m pytest tests/unit/test_i18n.py -v -n 0
# 3D render tier on a GPU in phases, under a lock (#1052, §8.10.8)
venv/Scripts/python.exe scripts/run_render_tier.py --tier ci

# Lint
venv/Scripts/python.exe -m ruff check src/ tests/ scripts/
# Agent parity gates (§8.38)
venv/Scripts/python.exe scripts/check_agent_parity.py

# Security scan
venv/Scripts/python.exe -m bandit -r src/ --severity-level high

# Build & verify exe (before every merge) — BOTH checks.
# Sync the lock first: removing a pin does not uninstall a package, and
# PyInstaller can still bundle it (#538).
$env:UV_PROJECT_ENVIRONMENT='venv'  # PowerShell (Git Bash: UV_PROJECT_ENVIRONMENT=venv)
uv sync --locked --python 3.11 --all-extras --group build --no-install-project
# Reinstall the project editable, or `python -m open_garden_planner` dies with
# "No module named open_garden_planner": `--no-install-project` leaves the
# project itself out of the exact sync set, so uv removes it (docs/07 §7.6).
uv pip install --python venv/Scripts/python.exe --no-deps --no-build-isolation --editable .
venv/Scripts/python.exe -m installer.build_environment --strict
venv/Scripts/python.exe -m PyInstaller installer/ogp.spec --noconfirm
powershell -Command '$p = Start-Process "dist/OpenGardenPlanner/OpenGardenPlanner.exe" -PassThru; Start-Sleep -Seconds 8; if ($p.HasExited) { exit $p.ExitCode } else { Stop-Process -Id $p.Id; exit 124 }'
# Exit code 124 (killed after 8 s) = success
powershell -Command '$p = Start-Process "dist/OpenGardenPlanner/OpenGardenPlanner.exe" -ArgumentList "--selftest" -Wait -PassThru; exit $p.ExitCode'
# Exit code 0 = the Agent API server binds, the A1 checks pass, AND the
# Qt Quick 3D engine renders one hidden frame from the bundle's own QML and
# shaders with the right pixels — #277's lesson: a lazily loaded part is
# exercised in the real artifact (no GPU needed; its log lands beside app.log,
# or where OGP_SELFTEST_LOG says). It FAILS under QT_QPA_PLATFORM=offscreen.
# The 8-s smoke only proves the process stays up; --selftest is what sees a
# silently-dead subsystem (#291 hid from the smoke for six releases). Must be
# Start-Process -Wait -PassThru: PowerShell does not wait on a GUI-subsystem
# exe, and a shell-piped run hands it a real stdout so it cannot reproduce the
# no-inherited-handle condition #291 needs.

# Update all catalogs, complete every supported target, compile and validate
PYTHONUTF8=1 .venv/Scripts/python.exe scripts/update_translations.py
PYTHONUTF8=1 .venv/Scripts/python.exe scripts/fill_translations.py
# Complete any remaining translations in all target .ts files, then:
PYTHONUTF8=1 .venv/Scripts/python.exe scripts/compile_translations.py
.venv/Scripts/python.exe scripts/check_translations.py
# Required Test CI checks source + all registered locales + actual compiled lookups.
```

Tech stack: Python 3.11+ | PyQt6 | QGraphicsView/Scene | pytest + pytest-qt | ruff | mypy
Use context7 as required for up-to-date library documentation.

## Debugging

**Use `/debug-verbose` at the first sign of any non-obvious bug — before theorising.**

The skill instruments the relevant code with `print`-based logging (stdout, no config needed), then the bug is reproduced manually and the output is read. Fix from evidence, not assumptions.

Key rules:
- Always include `traceback.format_stack()` at "unexpected call" sites — this is what reveals external callers (e.g. the minimap hiding the label editor).
- Prefix every print with `[TAG]` so output is grep-able.
- Remove all instrumentation before committing; the fix stays, the prints don't.
- After each fix, add a **Case study** entry to the `debug-verbose` skill in both agent skill libraries (symptom, wrong theories, key log line, root cause, lesson). The skill grows with the project.

## Documentation & Knowledge Base

Architecture documentation follows arc42 in `docs/`. This project uses **continuous documentation** — every feature and fix should leave the docs better than found.

### Finding Information

| Need | Location |
| --- | --- |
| User stories, acceptance criteria | `docs/roadmap.md` |
| Module structure, project tree | `docs/05-building-block-view/` |
| CI/CD, installer, release process | `docs/07-deployment-view/` |
| i18n rules, translation how-to | `docs/08-crosscutting-concepts/` section 8.3 |
| QGraphicsView widget patterns | `docs/08-crosscutting-concepts/` section 8.9 |
| Integration test policy (MANDATORY) | `docs/08-crosscutting-concepts/` section 8.10 |
| Security scanning / SAST (Bandit) | `docs/08-crosscutting-concepts/` section 8.11 |
| Known pitfalls | `docs/11-risks-and-technical-debt/pitfalls/` (index in pitfalls/index/; ADR-061) |
| Debt register, latest repo audit | `docs/11-risks-and-technical-debt/` §11.3 + `audits/2026-10/audit-2026-10.md` (ADR-047) |
| **Bed-only features (menu, badge, …) — READ FIRST before adding any bed feature** | `docs/08-crosscutting-concepts/` § 8.14 + ADR-017 |
| Functional requirements (FR-*) | `docs/functional-requirements/` (generated index) |
| Architecture decisions (ADRs) | `docs/09-architecture-decisions/` |
| Glossary | `docs/12-glossary/README.md` |
| ID → definition, pinning test and code chain | `scripts/knowledge_graph.py refs <ID>` / `chain PF-...` (ADR-090) |
| GitHub wiki sources and publication | `docs/wiki/README.md` (sources in `docs/wiki/`; separate checkout `../open-garden-planner.wiki/`) |

### Skill Library (`.claude/skills/` and `.agents/skills/`)

Claude Code or Codex auto-loads each skill's `name` + `description` and invokes it via the
Skill tool when a task matches. **The authoritative trigger for each skill is its
frontmatter `description`** — this table is a routing map, not a substitute. Reach
for a skill *before* acting, not after. Three pre-existing skills (`debug-verbose`,
`finalize-us`, `analyze-pr`) plus the `senior-reviewer` agent are documented elsewhere
in this file; the `deliver-package` workflow skill and the 20 `ogp-*` skills below cover
the rest. The 3D agents `ogp-3d-creator` (builds) and `ogp-3d-reviewer` (judges) serve step 7.

| Skill | Reach for it when… |
| ----- | ------------------ |
| `deliver-package` | taking on a whole cluster of issues at once ("take the next package", "pick the next issues and implement them", "deliver package N") — ground truth → choose → implement → gates → senior-review → draft PR |
| `ogp-change-control` | starting any change, branching, opening/merging a PR, versioning, or unsure whether an action is allowed |
| `ogp-architecture-contract` | designing a feature, adding a module, or touching serialization / undo / layers / beds / agent_api — "is this allowed architecturally?" |
| `ogp-failure-archaeology` | about to change a subsystem with history, or tempted to "fix" code that looks wrong (it may be a scar) |
| `ogp-debugging-playbook` | a bug is reported, a test fails unexpectedly, CI is red while local is green, or a canvas/export glitch appears |
| `ogp-qt-cad-reference` | touching canvas items, coordinates/Y-flip, rendering/export, rotation/resize, snapping/constraints, handles, or Qt tests |
| `ogp-garden-domain-reference` | touching species / beds / soil / tasks / calendar / harvest / companion logic, or decoding a diagnostic or domain term |
| `ogp-config-and-flags` | adding/changing a setting or flag, configuring env, or a feature seems mysteriously disabled |
| `ogp-build-and-run` | setting up the env, running the app or tests, building the exe/installer, or an import/build error appears |
| `ogp-diagnostics-and-tooling` | you need to MEASURE instead of eyeball — quality gates, live-plan inspection, mojibake, git archaeology |
| `ogp-validation-and-qa` | writing tests, deciding if work is "done", preparing a PR, or judging whether evidence suffices |
| `ogp-docs-and-writing` | finishing any feature/fix and owing doc updates, writing an ADR/FR/pitfall entry, or unsure where knowledge lives |
| `ogp-external-positioning` | writing README/release notes, adding a dependency/service, licensing questions, or any public capability claim |
| `ogp-3d-sunshade-campaign` | maintaining shipped 3D/sun/shade, shadows, growth, height or solar math |
| `ogp-proof-and-analysis-toolkit` | about to assert a library/geometry/tolerance/coordinate-frame fact — "prove it, don't just install it" |
| `ogp-research-frontier` | picking the next big direction, or scoping D2/D3 / Phase-14+ ambitions |
| `ogp-research-methodology` | starting an investigation, forming a hypothesis, or deciding whether evidence suffices to adopt a change |
| `ogp-asset-forge` | adding/regenerating a texture or 2D art asset — house style, tileability gate, provenance rules (US-E9) |
| `ogp-lush-cinematic` | building or judging anything visible in 3D (Phase 17) — truth gates, style values, light rigs, Beauty Board, rubric, owner taste log |
| `ogp-3d-renderer` | touching Qt Quick 3D code, hosts, picking, screenshots, CI rendering or packaging — measured engine facts and traps |
| `ogp-agent-parity` | adding or changing any user-facing action, an MCP tool or an operation (`ui/operations/`) — the eight-step runbook with the `reorder_layers` worked example (epic #810, ADR-084) |

**Maintaining this table:** add a one-line row when a new skill lands; keep the real
trigger in the skill's `description`. If a row and a `description` disagree, the
`description` wins — fix the row.

References inside skill files are gated (§8.10) — keep them resolvable:

```bash
venv/Scripts/python.exe scripts/check_skill_citations.py
```

### Claude/Codex context parity

`CLAUDE.md` and `AGENTS.md` are a synchronized pair. If either file changes, update
both in the same change. Project-owned skills must exist in both `.claude/skills/` and
`.agents/skills/`; the native senior-reviewer definitions must stay aligned in
`.claude/agents/` and `.codex/agents/`. Run the read-only parity gate before opening or
closing a PR:

```bash
venv/Scripts/python.exe scripts/check_agent_context.py
```

Host-provided skills and local settings remain ignored. The gate intentionally reports
drift instead of overwriting either agent's native file format.

### Contributing to Documentation

**After implementing a feature:**
| Change Type | Update Target |
|-------------|---------------|
| New component/module | `docs/05-building-block-view/` — add black box description |
| New UI pattern | `docs/08-crosscutting-concepts/` section 8.9 |
| Changed runtime behavior | `docs/06-runtime-view/` — update sequence diagrams |
| New user-facing capability | `docs/functional-requirements/` — add `- **FR-<PREFIX>-nn**:` to the prefix's topic file, run `scripts/generate_doc_indexes.py` |
| Architecture decision | new `docs/09-architecture-decisions/ADR-nnn-<slug>.md`, then `scripts/generate_doc_indexes.py` (ADR-083) |
| New domain term | `docs/12-glossary/` — add definition |
| New user action | operation, MCP tool, G5 scenario (§8.38, `ogp-agent-parity`) |

**Completed work leaves a one-line row, not a narrative.** When a user story or package ships, replace its design and acceptance detail in `docs/roadmap.md` with one status row and delete the rest; the code, tests, ADR/FR, GitHub release and issue are the record. Do not add release history to this file or create archive files.

**After solving issues, all lessons learned MUST be documented:**
| Issue Category | Document In | Capture |
|----------------|-------------|---------|
| PyQt6 quirks | `docs/11-risks-and-technical-debt/pitfalls/` (area file; index row in pitfalls/index/) | Rule → Pinned by → Fix |
| Performance issues | `docs/08-crosscutting-concepts/` | Optimization technique |
| Testing patterns | `docs/08-crosscutting-concepts/` 8.10 | How to test this pattern |
| Security fixes | `docs/08-crosscutting-concepts/` 8.11 | Vulnerability + mitigation |

**ADR triggers:** Create ADR when introducing new dependencies, choosing between approaches, changing patterns, or addressing non-obvious constraints.

**Before merge, verify:** arc42 docs updated, ADRs created if needed, glossary updated, wiki sources validated with `scripts/sync_wiki.py --check`. Publish the wiki manually after owner approval and protected merge (ADR-051). Reconcile direct wiki edits before copying pages. Report publication pending until it is complete.

## Versioning Protocol

**GitHub releases are THE source of truth.** CI auto-creates tags/releases on non-chore push to master.

```bash
# Find current version:
"C:\Program Files\GitHub CLI\gh.exe" release list --limit 1 --json tagName --jq '.[0].tagName'
```

- CI **defaults to patch** bump
- Add `minor` or `major` **label** to PR for bigger bumps
- After merge, update both `pyproject.toml` and `src/open_garden_planner/__init__.py` to match the CI release
- Deliver version sync as a reviewed `chore:` PR (release CI skips its squash commit). `finalize-us` handles this PR automatically under the original finalization authorization; no second manual confirmation is needed. Refresh the lock offline with `scripts/prepare_version_sync.py`.

**Never create git tags manually.**

## Plan Mode

Plan mode pre-creates the plan file, so `Write`/`Edit` reject it until it is read this session:
build the plan with `Edit`, or `Read` it once before a wholesale `Write`. Never `Write`/`Edit`
any pre-existing file blind.

## Workflow

**CRITICAL: Always use feature branches — NEVER commit directly to master.**

> **MUST — every coding job ends with a draft PR.** Any task that changes code (feature, bug fix, refactor, doc-in-code, chore) finishes by pushing the branch and opening a **draft** pull request — never leave the work as just a pushed branch. Open the draft only **after** the `senior-reviewer` pass is fully satisfied (no outstanding P0/P1) — or, if the pass genuinely cannot be run, with the unmet gate stated in the PR body and no move toward merge (`ogp-change-control` §2.4). The PR stays a **draft** until the user confirms manual testing passed; only then mark it ready and merge. Do NOT open a non-draft PR or merge without explicit user confirmation.

| Step | Action | Notes |
|------|--------|-------|
| 1 | Create branch: `git checkout -b feature/US-X.X-short-description` | Before any changes |
| 2 | Read user story from `docs/roadmap.md` | Understand acceptance criteria |
| 3 | Implement with type hints & translation | Use `self.tr()` for all UI strings |
| 4 | Run quality checks | Before a push, run the selected tests and the guard tests: `venv/Scripts/python.exe scripts/affected_tests.py`, then the commands it prints. Also run `ruff check src/ tests/ scripts/`, `bandit -r src/ --severity-level high` and, after a change of a user-visible string, the translation gate. Push and open the draft pull request only after a clean senior-reviewer pass. CI runs the full suite, the perf set and the coverage floors. A pull request is not ready while a required check is red or has not reported. When the tool prints `FULL (harness)`, run `pytest tests/ -v` before the push; when it prints `FULL (closure)`, run the direct commands it prints and leave the rest to CI's full run. A change that is visible in 3D also needs the render tier on a GPU. |
| 4a | Update translations | Run `scripts/update_translations.py`, complete every registered target locale, compile, then pass `scripts/check_translations.py`; new source and new locale additions use the same gate (#496) |
| 5 | **Write integration test** in `tests/integration/test_<feature>.py` | **Mandatory** — end-to-end UI workflow. See `docs/08-crosscutting-concepts/` 8.10 |
| 5a | **Agent parity** | Operation + tool + scenario; `scripts/check_agent_parity.py` (`ogp-agent-parity`, §8.38) |
| 6 | Build & verify exe | See Quick Reference |
| 7 | **Run senior-reviewer pass** | Launch the `senior-reviewer` agent in a fresh worktree against the branch diff. Address any P0/P1 findings before proceeding. Re-run after fixes for a clean re-review. The `finalize-us` skill repeats this step pre-PR. A change visible in 3D first passes `ogp-3d-creator` → `ogp-3d-reviewer` with no P0/P1. |
| 8 | Provide testing checklist | Surface a manual-testing checklist alongside the work |
| 9 | Commit: `feat(US-X.X): Description` | Conventional commit format |
| 10 | Push & **open DRAFT PR** | After a clean senior-reviewer pass, push and open a **draft** PR automatically (`pr create --draft`). **Every coding job ends here — never stop at just a pushed branch.** Keep it a draft and **do NOT merge** until the user confirms manual testing passed — only then mark ready (`pr ready`) and `pr merge --squash --delete-branch --match-head-commit <verified-head-sha>` |
| 11 | Sync version on master | See Versioning Protocol (after merge) |
| 12 | `/clear` context | Clear Agent context

## Agent parity (MCP)

> **MUST — every new user-facing action ships with its MCP tool in the same PR**
> (epic #810, ADR-084): same outcome, same undo granularity as the GUI. Never change an
> existing tool's name, parameters or description unless the issue names it;
> `tests/data/agent_api_surface.json` (`scripts/snapshot_agent_surface.py`) shows every change.
> New GUI entries declare `op=`/`view_only=` (G7, `ui/operations/binding.py`). Gates
> G1-G7: §8.38. Never raise a baseline number; agents never apply the
> `agent-parity-exemption` label.

## Translation (i18n)

> **MUST — every feature, no exceptions.** Every user-visible string added in any file MUST be wrapped for translation. Skipping this is a bug.

- `QWidget`/`QDialog` subclasses → `self.tr("string")`
- `QGraphicsItem` context menus (non-QObject) → `QCoreApplication.translate("ClassName", "string")`
- Module-level dicts → `QT_TR_NOOP("string")`, translate later with `QCoreApplication.translate()`
- `CollapsiblePanel(title)` → wrap at the **call site**, not inside the panel
- **Hardcoded English f-strings (`f"{a} overlaps {b}"`) bypass `tr()` and never reach Qt Linguist** — use `self.tr("{a} overlaps {b}").format(a=…, b=…)`. The required `scripts/check_translations.py` gate derives wrapped keys from source and checks every registered locale; truly unwrapped display text still requires review. The legacy German unfinished-string test is retained as an additional regression check. Pattern: if it's user-visible text, it MUST go through `tr()` / `QT_TR_NOOP` / `QCoreApplication.translate()` — registering it in `scripts/fill_translations.py` alone is insufficient.
- **NEVER use PowerShell `Set-Content -Encoding UTF8`** for files with non-ASCII (umlauts etc.) — double-encodes UTF-8 into mojibake. Use the `Edit` tool or Python `open(..., encoding="utf-8")`.

Full how-to (step-by-step, `.ts` format, recompile command): see `docs/08-crosscutting-concepts/` section 8.3.

## Testing Notes

- PyQt6 tests require `qtbot` fixture even when unused (needed for Qt init); ruff per-file ignore ARG002 in test files
- Real windows of tests and probes open behind everything without taking focus (`scripts/quiet_windows.py`; `script_isolation` turns it on). `OGP_WINDOWS_IN_FRONT=1` to watch one.

## Shell quoting / PowerShell

- **Never pass quotes, SQL, JSON, regex, backticks, `$`, or non-ASCII via inline `python -c` / `pwsh -Command`.** Write a `.py` or `.ps1` file with the file tool and run it (`venv/Scripts/python.exe path/to/script.py`).
- When an inline string is unavoidable, use a single-quoted PowerShell here-string written to a file (`--body-file`, `--file`), never a double-quoted argument or backticks inside `"..."` (backtick is PowerShell's escape character).
- Match literals with `-SimpleMatch` or `[regex]::Escape(...)`; use `gh ... --body-file` for Markdown bodies; verify non-ASCII file bytes with `Path.read_bytes()` rather than console rendering; redirect long-running output to a file (do not pipe through `Select-Object -Last N` if progress is needed before completion).

```powershell
# Smoke check: script-file + single-quoted here-string (runnable as-is)
@'
Write-Output 'Smoke check: $x `backticks` "quotes"'
'@ | Set-Content -Path smoke.ps1 -Encoding utf8
powershell -File smoke.ps1
```

## Where to Pick Up After Restart

- The issue tracker is the only work list. Read the issue and the roadmap's
  "Current work" section, then `git status` and `git log --oneline -20`.
- Current release: **v1.55.4** (2026-12-13). No roadmap phase is active.
  See the roadmap's Current work table and the open issues.
- Backlog truth & tooling shipped in v1.55.4 (PR #1253): #1034/#1037 (ADR-090),
  #1198 (ADR-091), #1177's P2 notes, parts of #1109/#1182/#375.
- Next: #1177 is split into #1254 (owner decisions) and #1255-#1260 (routing/descriptions);
  #1176 waits on the owner's gate choice (a new baseline section per widened scan, or a gate
  change); #1109's numbers follow the first `coverage-map.yml` run on master; #1182 is
  to be measured with opencode, codex and agy.
- Open follow-ups: #855, #1144, #1061, #1223, #804, #1109, #1182, #375, #1176, #1177.
  Owner calls wait on #806, #809, #831 and #1012. New: #1249-#1252, #1254-#1260.
- Live decisions that constrain the next change:
  - A palm's 3D crown is pinnate (#1209, ADR-064 add. 6, FR-3D-PLANT-09); a type
    change reports `relinked_plant_ids` (#1135, ADR-037/084 addenda).
  - Cactus 3D (#1196, ADR-064 addendum 5, §8.29.11): a `barrel=True` recipe is
    `Traits3D.archetype = "cactus"`; `core/plant_forge/cactus.py` builds it, and the
    2D caster walk keeps the body shell for a TREE or a cactus only. Read both before
    touching a plant form or the 2D crown shell.
  - Mulch is a ground surface (#1046, ADR-087, §8.29): `ObjectType.MULCH` is appended
    to the enum (no `FILE_VERSION` bump) and handled like a driveway; its 3D look is
    `ground_detail` relief over the baked bark, and the four `RAISED_COVERING_KINDS`
    cut a raised lawn's blades whatever the paint order, when the covering's top stands
    above the lawn's.
  - Agent parity (epic #810, ADR-084): P1-P4 and #826 parts 1–2 shipped;
    groups A, B, C of the baseline burnt down (#1160, #1163); next owner decisions (TD-043), Fable review.
    Rules: ADR-084/036 addenda, §8.19, §8.11.8.
  - 3D Model reuse (#531, ADR-069 addendum): a regrown part loads new buffers into the
    geometry object its live Model already has (`BufferGeometry.reload`); never a new
    geometry object on a live Model. Cache releases count `Quick3DSink.items_retired`.
    Plant seasons cross as ids + one float64 buffer (`host.season_payload`, #598, ADR-064,
    §8.29). A lawn's colour holds while the date changes (ADR-069 addendum 2); a recorded
    tour sets `hold_season = False`.
  - 3D rest/release/move frames (#1014/#1015/#1020, ADR-060 L6a, ADR-069 add. 3): one
    `Workspace.at_rest()` rule, one `EngineSink.items_retired` release counter
    (`RecordingSink` uses `core.scene3d.model_reuse_key`), scene residuals mapped into
    the item's parent frame (PF-CAN-70); a lone group member stays refused by the agent.
  - Group rotation and 2D canvas cost (#1022, #1009, #845, #850; ADR-032/075/076
    addenda, §8.9.14, §8.9.22, §8.37): a selected group turns through its own
    transform about `selection_frame_rect`'s centre and stores an additive `rotation`
    key; Smart Symbols are gone and an old `smart_symbol` key loads as a plain group
    (the bounded evaluator survives in `parametric_eval`); a plant's decorative turn is
    applied when its cached bitmap is laid down, so one species shares a pixmap, and
    the canvas prefetches the next zoom level in idle time; a repeated SVG picture is
    written once and placed with `<use>`, carrying the placement delta.
  - Plant Grid (#1003): `core/plant_grid.py` owns geometry; read the ADR-082 addendum, §8.9.21.
  - Group moves and bed links (#1001, PF-CAN-70): `core/commands.plants_in_items()` walks
    the Qt child tree; membership changes undo in the group-move step. Every move names its
    delta frame (`scene` = a total scene displacement, `local` = parent-relative); a scene
    residual is mapped into the child's parent frame, and a bed's non-carried children
    follow the bed's NET scene delta.
  - Native-pixel oracle (#1017, PF-CAN-67): use `canvas_native_pixels.settled_grab()`.
  - Tool drafts (#1002, ADR-082, §8.9.21): a multi-press tool draft paints through
    `BaseTool.paint_foreground` (a paint only reads); a pinch calls
    `cancel_pointer_press()`. Plant searches use `PlantAPIManager.from_settings()`.
  - Bloom hardiness & CAN pitfalls (ADR-014/061 addenda, PF-CAN-68): new CAN pitfalls
    PF-CAN-49+ go in `pitfalls/01b-canvas-rendering.md` and its index.
  - Plan time zone (#945, ADR-053 addendum, PF-DOM-35): `location["timezone"]`
    is read by the clock, the toolbar, a tour's wall-time range and "Today";
    `SimClock.set_timezone` keeps the wall reading, and a document boundary
    stores the zone silently (`notify=False`) so a raising listener cannot
    abort a load. `tzdata` is a runtime dependency and `ogp.spec` collects it.
  - Reference points (#666, ADR-080): a reference point is the ordinary
    `GENERIC_CIRCLE` record plus `metadata.reference_point`; its `pos()` is the
    only snap/measure anchor; the parent binding is `reference_point_parent_id`,
    never `parent_bed_id`; move commands carry attached points in the same undo
    step; it has no footprint and no 3D form.
  - Locales (#553): en/de/es/ru/fr are all required. `scripts/fill_translations.py`
    now fills German, Spanish and French; a new UI string needs all five.
  - CAD editing (#664/#771/#828/#829): one Esc rule in the view; tool switches via
    `CanvasView.set_active_tool`; `is_inline_text_editor` markers; read ADR-075 (+ addenda 4/5),
    §8.35, PF-CAN-48 before touching group drill-down, a split, a rebuild that changes an
    object's type, or Esc handling.
  - Documentation before advertising (#976): the user-facing documents
    describe today's product; `tests/unit/test_docs_truth.py` guards them.
  - Measurement units (#673/#907, ADR-078/ADR-081): display units are per quantity
    and stored additively; geometry, files, DXF export and the Agent API stay in
    centimetres/kilograms/Celsius/millimetres. Read ADR-078/081 before adding a
    display surface; subscribe multi-quantity views to `units_notifier().profile_changed`.
    Canada (mixed) is provisional until Canadian feedback exists.
  - Distribution trust (ADR-073): the Microsoft Store listing is pending the owner's
    Partner Center registration and three `OGP_MSIX_*` repository variables. Never
    claim Store availability before the first certified version is live.
  - Parametric structures (#768/#769/#770): a ridge-bearing kind is asked through
    `is_ridge_bearing_type`, never `== HOUSE`; a structure's 2D picture and 3D build
    share one layout (`core/pergola.py`, `core/greenhouse.py`); a sprite whose
    natural aspect is opposite its item's turns via `core/sprite_orientation.py`.
  - 2D canvas, exports and locale (#784-#796, #836): read §8.9.14-§8.9.18, §8.36,
    §8.37, ADR-076 and ADR-077 before touching a canvas painter, a plan label, an
    export or a number or date field. Scene-wide paint state is kept and invalidated
    through the scene's paint revision, never rebuilt inside a paint; UI numbers and
    dates go through `core/i18n.py`, `ui/number_fields.py` and `ui/date_fields.py`.
  - 2D sun study truth (#830, #1007, #852; ADR-059 addendum, ADR-070 amendment,
    FR-SUN-13/15/16/17, PF-CAN-71/72): a parasol is a raised canopy, a glasshouse carries
    the 3D builder's frame alone, and a plant spares its own map cells (a crowned `TREE`
    casts from its crown shell and spares none). A weighted map takes presence from the
    union and settles seam cells by point-in-polygon; hour labels are placed by their box;
    contours are one device-cached layer.
  - Plan truth and reports: north reads the ADR-037 addendum and §8.20; the
    plan date reads ADR-062, §8.31 and FR-TASK-01/04; the identity of an opened
    bundled example reads the ADR-066 addendum and §8.33.
    One `scene_azimuth` rule serves every sun surface. A live frost alert is
    classified against the wall day on every surface; an agent task read stays
    bounded by the window it reports.
  - Plan georeference (#1041, ADR-086/088, FR-GEO-01..10): one WGS84 anchor per plan;
    a file that carries it is format 1.5, while a plain plan or a template stays 1.4;
    the File menu's satellite import binds through the one
    `apply_satellite_background` operation and keeps the raster rectangle (an agent
    import binds only with `bind_georeference=true`); the four agent tools share the
    same operations. The dialog runs `set_georeference`; the cursor readout follows the
    plan; the opt-in lookup is GUI-only (`prepare_address_lookup`, no tool).
  - 3D look (#687-#1013): read the ADR-059 and ADR-072 addenda and the
    `ogp-lush-cinematic` references 013-026 before touching `ground.frag`, a built
    part's surface (`core/scene3d/materials.SURFACES`), the twilight fill, wind or
    the tour video. One shader draws all ground; a still or resting view fits its own shadow map.
  - Plant season truth (#948-#973, #995-#996): read the ADR-064 addendum, PF-L3D-37/38,
    §8.29.11 and `ogp-lush-cinematic` reference 022 before touching the forge cache,
    `ForgeWorker.prepare_for_sync`, `Traits3D.leaf_months`, `accents.build_far_accents`,
    the foliage fit, or playback quality/RHI/2D guards.
  - Bundled examples and README pictures (#940/#564): read the ADR-066 addendum and
    §8.33 before touching `scripts/example_plans/`. The shipped files are generated
    (`scripts/generate_examples.py`, `--check` in the suite); a plan's row in
    `tests/example_specs.py` is stated by hand. After a change to the look, re-shoot
    the README with `scripts/capture_readme_media.py` (real window, graphics card).
- Docs of record: `docs/roadmap.md` (current work and status), the ADRs (decisions),
  `docs/functional-requirements/` (capabilities), and the `ogp-architecture-contract`
  skill (invariants). If a fact is not there, it does not belong in this file.
- The shared SimClock retains the toolbar's local wall date (ADR-053/062). Subscribe to
  its signals. Every rect resize uses `geometry_apply.py`; every Arrange surface uses
  `build_arrange_command`; scene teardown uses `CanvasScene.clear()`; autosave uses the live project's
  `recovery_dict()`. Read the architecture contract for the full invariants.
- Wiki sources are in `docs/wiki/`; validate offline. Publication follows owner approval
  and protected merge (ADR-051), and must be reported pending until completed. Never use
  the published Roadmap as a second tracker.
- Keep root instructions below the soft budget enforced by
  `scripts/check_agent_context.py`. Never remove binding rules to satisfy a byte limit.

**Maintaining this file:** This is a rulebook and a current handoff, not a changelog. Keep the Quick Reference current and the handoff to the current release and next work. Shipped work belongs in the GitHub release, the ADR, and the issue — not here. `CLAUDE.md` and `AGENTS.md` are a synchronized pair: if either changes, update both and run `venv/Scripts/python.exe scripts/check_agent_context.py`.
