---
name: ogp-validation-and-qa
description: >
  What counts as EVIDENCE in Open Garden Planner and how to produce it. Load when:
  writing or placing any test (unit/integration/ui); deciding whether a piece of work
  is "done"; preparing a PR or a manual-testing checklist; judging whether test
  results suffice as proof; a reviewer or the user asks "how do you know this works?";
  pinning a bug fix with a regression test; adding a bed/plant-parent feature (golden
  parametrised gate must be extended); or a test passes alone but fails in the full
  run. Covers the evidence hierarchy (CI floor → senior-reviewer → manual-test
  sovereignty), the §8.10 integration-test policy, regression-pinning discipline,
  the full quality-gate battery and the CI-vs-local gate split, and manual-test
  checklist standards.
---

# OGP Validation & QA — what counts as evidence

## Current translation gate (#496)

`scripts/check_translations.py` is the required source/catalog/binary gate for every
locale in `SUPPORTED_LANGUAGES`. New wrapped UI keys require all target translations;
new locales require all current keys. Run `update_translations.py`, complete targets
(the fill helper is German-only), compile, then check. No coverage allowances or manual
locale test lists. The compiler rejects incomplete/blank targets and unsupported plural
input; vanished records cannot satisfy coverage. See section 8.3 and docs/TRANSLATING.md.
The older German-only check mentioned in historical examples below is supplementary.
Truly unwrapped UI prose and linguistic quality still require review.


All facts verified against the repo at v1.23.0, 2026-07-04. Re-verification commands at the bottom.

## When NOT to use this skill

- Sequencing of process gates (branch → draft PR → review → merge → version sync): that is `ogp-change-control`. This skill defines *what evidence each gate demands*, not the order of gates.
- Instrumenting code to find a bug: `debug-verbose` skill and `ogp-diagnostics-and-tooling`.
- Qt event-delivery theory (why hand-built events aren't delivered, transform math): `ogp-qt-cad-reference`. This skill only tells you *which* event style to use in tests.
- Post-mortems of specific shipped bugs: `ogp-failure-archaeology`.
- Build/run mechanics (venv paths, PyInstaller spec details): `ogp-build-and-run`.

---

## 1. The evidence hierarchy

Memorize this ordering. In this project, **"works in tests" ≠ done.**

| Level | Evidence | Status |
|---|---|---|
| 0 | Code compiles, app launches | Not evidence |
| 1 | Green CI (all 13 workflow jobs, `ci.yml`; a documents-only pull request skips the measurement jobs, #1060) | **The floor, never the ceiling.** CI has stayed green while the local full suite was broken (see §4, "passes alone" mode). |
| 2 | Local gate battery incl. exe smoke (§2 below): the selected tests and the guard set, not the full suite (ADR-085) | Required before every push; CI's full run is level 1 — `context.yml` runs agent-context separately and `ci.yml` has 12 jobs: lint, changes, test-shards, test-perf, test, security, dependencies, types, coverage, coverage-perf, coverage-floor and render3d; a documents-only pull request runs the guard set and skips the measurement jobs (#1060). None builds the exe; the separate frozen-selftest workflow is path-filtered and release builds happen after merge. |
| 3 | `senior-reviewer` agent pass (`.claude/agents/senior-reviewer.md`), fresh worktree, branch diff, with a "Requirements coverage" section built from the issues the reviewer read itself (ogp-change-control §2.4) | **Mandatory on every draft PR.** All P0/P1 findings addressed, then re-run for a clean re-review. History shows it catches real P0s (e.g. #213: rotated-plant pivot drift found in review round 2). |
| 4 | **User-confirmed manual testing** | **Sovereign.** The PR stays a *draft* until the user confirms manual testing passed. No agent, test suite, or review substitutes for it. |

Why manual testing outranks everything — three shipped-looking features that green tests did not save:

- **ADR-030 sidebar (#226):** the first cut (QSplitter, reparent-on-pin) passed its tests and **failed manual testing** — opening a panel reordered the list. Redesigned wholesale (single QVBoxLayout, never reparented).
- **US-B7 Paper Space:** dropped entirely at PR #191 manual-test review — it worked, but added nothing over the existing PDF pipeline. Manual review judges *value*, not just correctness.
- **D1.3 `render_canvas_image` layers param:** tests green, but manual testing showed `layers` was subtractive-only (could hide, never show a user-hidden layer). Semantics reworked post-test.

Rule: never claim "done" or mark a PR ready on levels 1–3 alone. Complete independent finalization, CI and frozen handoff per ogp-review-learning before the manual checklist (§5). Wait for approval of the tested build.

---

## 2. The quality-gate battery

The rule (#1054, ADR-085): Before a push, run the selected tests and the guard tests: `venv/Scripts/python.exe scripts/affected_tests.py`, then the commands it prints. Also run `ruff check src/ tests/ scripts/`, `bandit -r src/ --severity-level high` and, after a change of a user-visible string, the translation gate. Push and open the draft pull request before the first implementation review. Publish every verdict and verify clean reviews before readiness. CI runs the full suite, the perf set and the coverage floors. A pull request is not ready while a required check is red or has not reported. When the tool prints `FULL (harness)`, run `pytest tests/ -v` before the push; when it prints `FULL (closure)`, run the direct commands it prints and leave the rest to CI's full run. A change that is visible in 3D also needs the render tier on a GPU.

The table (commands verified against CLAUDE.md Quick Reference + `pyproject.toml`; paths are Windows-venv style as used in this repo):

| Gate | Command | Pass criterion | In CI? |
|---|---|---|---|
| Selected tests + guard set | `venv/Scripts/python.exe scripts/affected_tests.py`, then the commands it prints | 0 failures in each. `FULL (harness)` means: run the correctness battery below locally; `FULL (closure)` prints the direct set and leaves the rest to CI | Local only; the selection never replaces CI |
| Correctness battery | `venv/Scripts/python.exe -m pytest tests/ -v` | 0 failures **in the full run**, not per-file — CI's run (`ci.yml` `test-shards` partitions, aggregated by the required `Test`, `QT_QPA_PLATFORM=offscreen`); locally when the tool prints `FULL (harness)`. **Excludes the `perf`-marked timing tests** (row below) | Yes — the full-suite gate |
| Wall-clock budgets | `venv/Scripts/python.exe -m pytest tests/ -m perf -n 0` | green on a quiet runner. `addopts` deselects these from the battery so they never share a runner with workers (§8.10.4) | Yes (`ci.yml` `test-perf` job) |
| Lint | `venv/Scripts/python.exe -m ruff check src/ tests/ scripts/` | Clean | Yes (`lint` job) |
| Security (SAST) | `venv/Scripts/python.exe -m bandit -r src/ --severity-level high` | No HIGH findings (MEDIUM/LOW findings are omitted at this reporting threshold — §8.11) | Yes (`security` job) |
| i18n gate | `python scripts/check_translations.py` | Exact live keys, completed values and verified binaries in every registered locale. **Limit:** unwrapped display text remains invisible | Yes (part of full suite) |
| Exe build + smoke + `--selftest` | both commands per `ogp-change-control` §2.8 (invocation traps in `ogp-build-and-run`) | Smoke: exit 124. `--selftest`: exit 0 — the smoke alone cannot see a silently-dead subsystem (#291, #277) | **No — local-only duty.** `ci.yml` never builds the exe; `release.yml` builds the installer only after merge to master. A frozen-build breakage found post-merge is a broken release. |


**The exe gate is two commands, and both are mandatory** — the 8-second smoke *and*
`--selftest`, which is what sees a subsystem that died silently (#291 hid from the smoke
for six releases; #277 shipped a crash behind a lazy import). The command literals live in
**`ogp-change-control` §2.8** — the single place they are written down — with the
invocation traps in `ogp-build-and-run`. Do not copy them here.

Also run per CLAUDE.md when UI strings changed: `scripts/update_translations.py`, complete every target, then compile and run `scripts/check_translations.py` with `PYTHONUTF8=1`.

**A test has a 20 s duration budget on CI (#1059).** The Test partitions run with `--duration-budget 20` (`tests/slow_test_warning.py`): a test whose setup, call and teardown take more than 20 s fails its partition unless it carries `@pytest.mark.slow_ok(reason="<the cause, at least four words>")`. Before marking a slow test, repair it the §8.10.4 way (a fixed wait becomes a condition, a child pytest runs only what its control needs, a Python loop in the test's own check becomes numpy, repeated child work runs once in a module fixture) and keep a repair only at 30 % or more off the median with every assertion kept. Never delete a test or shrink a hostile input to meet the budget. The option is not given in local runs, the Coverage partitions or the perf runs; a slower total only warns.

Full-battery shortcut: the `analyze-pr` skill runs the four fast layers in parallel plus the exe smoke; `finalize-us` repeats the senior-reviewer pass before readiness.

---

## 3. Integration test policy (§8.10 — mandatory, read the source: `docs/08-crosscutting-concepts/README.md` § 8.10)

**Every user story ships with at least one end-to-end integration test in `tests/integration/test_<feature>.py`. No merge without it. No exceptions.** Minimum shape: activate tool → simulate gesture → assert scene state.

### Standard fixture (already exists — reuse, don't redefine)

`tests/integration/conftest.py` provides `canvas` and `mouse_event`:

```python
@pytest.fixture()
def canvas(qtbot):
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene)
    qtbot.addWidget(view)
    view.set_snap_enabled(False)   # always — predictable coordinates
    return view

@pytest.fixture()
def mouse_event():
    event = MagicMock(spec=QMouseEvent)
    event.button.return_value = Qt.MouseButton.LeftButton
    event.buttons.return_value = Qt.MouseButton.LeftButton
    event.modifiers.return_value = Qt.KeyboardModifier.NoModifier
    return event
```

Plus the `draw_rect(view, event, x1, y1, x2, y2)` helper for rectangle drags.

### Two ways to drive interaction — pick the right one

1. **Tool business logic (the default):** call the tool's direct API — `tool.mouse_press(event, scene_pos)` / `mouse_move` / `mouse_release` — with the `MagicMock` event above and a `QPointF` in **scene coordinates**. This bypasses the Qt event pipeline while testing real logic (§8.10 sanctions this).
2. **Anything involving drag handles / real event delivery:** a hand-built `QMouseEvent` is **not delivered** to an `ItemIgnoresTransformations` child item (§11.4, the #193 mouse-grab pitfall). Use `QTest.mousePress/mouseMove/mouseRelease` on `view.viewport()` after `canvas.centerOn(handle.scenePos())` and `QTest.qWaitForWindowExposed(canvas)`. Working example: `tests/integration/test_curve_vertex_edit.py` (lines ~218–283). Why Qt behaves this way: see `ogp-qt-cad-reference`.

### Coordinate system reminder (source of silent wrong-assert bugs)

- **Assert in raw scene coordinates** — the same `QPointF`s you pass to
  `tool.mouse_press(...)`. Scene coordinates ARE the CAD coordinates the user
  sees; the status bar, rulers, DXF, and serialization all consume raw
  `scene_pos.y()` with no conversion. The §8.10 fixtures and every real
  integration test assert in raw scene numbers.
- **Do NOT pipe expected values through `view.scene_to_canvas()` /
  `canvas_to_scene()`.** Those helpers compute `height_cm − scene_y` but have
  **zero production callers** (tests only) — converting through them yields
  `H−y`-mirrored numbers production never emits, which is exactly the silent
  wrong-assert bug this section warns about.
- §8.10 describes the abstract-Qt "scene = Y-down, top-left; convert with
  `scene_to_canvas`" framing; that is *not* what the data path does. See
  **`ogp-qt-cad-reference` §1** — the single owner of the Y-axis reconciliation
  — for why the two repo docs (§8.10 abstract vs §11.4 operative) diverge.

### qtbot + ruff

Every PyQt6 test needs the `qtbot` fixture **even if unused** (it initializes Qt). Unused-arg lint is already handled globally: `pyproject.toml` has `[tool.ruff.lint.per-file-ignores]` → `"tests/**/*.py" = ["ARG001", "ARG002"]`. Do not add per-line `# noqa: ARG002` unless a file-local convention already does (some files annotate for readability).

CI note: integration tests run headless via `QT_QPA_PLATFORM=offscreen` (set session-wide in `tests/conftest.py`, and in `ci.yml`).

---

## 4. Regression pinning discipline

**Pin every fixed bug.** Convention: the fix's §11.4 entry (`docs/11-risks-and-technical-debt/README.md`) names the test — "Pinned by `<test>`" (e.g. `test_rotation_pivots_about_rect_center_with_badge`, `tests/integration/test_rotation_aware_resize.py`, `tests/unit/test_ai_client_onboarding.py`). A fix without a named pinning test is incomplete. Cross-ref: `ogp-failure-archaeology` for the incident narratives; `ogp-docs-and-writing` for how to write the §11.4 entry.

### The parametrised golden gates — MUST extend, not just pass

`tests/integration/test_bed_context_menu.py` is the enforcement arm of §8.14: `BED_SHAPES` parametrises across **all eight** plant-parent factories (RectangleItem raised-bed, PolygonItem, EllipseItem, CircleItem garden-beds, container-rect, wall-planter, round-container, trellis) and asserts each `BedMenuActions` field, plus a source-level `inspect.getsource` check that every shape's `contextMenuEvent` routes through `build_bed_context_menu` + `dispatch_bed_action`. **When adding any bed/plant-parent action, §8.14's playbook step 6 is the linchpin: add one `assert actions.<new_field> is not None` to the parametrised test.** Skip it and the test stays green today but catches nothing tomorrow — that exact omission is why pest-log and succession features each shipped missing from some shapes (twice in three months, per §8.14).

### The parity scenario suite — MUST extend, not just pass

`tests/parity/` (gate G5, ADR-084, §8.38) holds one scenario per registered MCP tool, and
`tests/parity/test_parity_scenarios.py` fails while a tool has none. **A new user action adds
its scenario in `tests/parity/scenarios/<domain>.py`** (set-up, call, checks, refusals, and a
`Variant` for the case one undo step gets wrong); the harness then proves its undo step over
real MCP from the operation's declaration. Regenerate `tests/parity/observed_commands.json`
with `python -m tests.parity.regenerate_observed` and review its diff: a Command class that
appears or disappears there is a behaviour change. A scenario failure such as "one undo did not
restore the plan" is a product defect; fix the product, never loosen the scenario.

### Rotated-item tests are mandatory for geometry mutations (the #218 lesson)

Unrotated tests pass green while rotated behavior is completely broken: the #218 resize bug (circle diameter refusing to grow, center drift, ghost pixels) was invisible at 0° because the incoherent math degenerates to correct at identity rotation. Pattern to copy: `tests/integration/test_rotation_aware_resize.py` parametrises `_ANGLES = [0.0, 45.0, 215.0]` × shape × handle type. Rule: **any change that mutates item geometry (resize, reanchor, pivot, serialization of pos/center) gets test cases at ≥ two non-zero, non-axis-aligned angles.** Also assert the invariant `transformOriginPoint == rect().center()` after mutation (#219/#218 closure in §11.4).

### "Passes alone, fails in full run" is a first-class failure mode

Two documented instances (§11.4):

- `QSettings.setDefaultFormat/setPath` are process-global statics Qt never reverts — one test poisoned every later `QSettings` in the session; **6 tests failed only in the full run while CI stayed green** (different collection order). Tell: every failing getter returns exactly the coded default.
- A slot on an app-global signal (`QApplication.focusChanged`) outlived its widget; pytest-qt fails whichever *later* test the stray exception lands in.

Rules: never touch Qt global statics in tests (monkeypatch a factory instead — `tests/conftest.py`'s `isolate_qsettings` is only a tripwire, not a license); make app-global-signal slots teardown-safe; and **the pass criterion is the full run, never the changed file alone** — CI's `Test` (the partitions *plus* the perf set, because `addopts` deselects the timing tests from the default run). Locally the selection and the guard set stand in for it (ADR-085); a failure CI finds outside the selection keeps the PR a draft, and a test that no rule selected earns a new rule in `scripts/affected_tests.py`. When you hit this mode, suspect shared global/singleton state before the code under test.

---

## 5. Manual-test checklist discipline

Every coding job **must surface a manual-testing checklist** (CLAUDE.md Workflow step 8) alongside the draft PR. The user executes it; their confirmation is the release gate (§1 level 4).

A good checklist — model it on `analyze-pr` Phase 4 (`.claude/skills/analyze-pr/SKILL.md`), the house exemplar:

- **Format each item as `shortcut / menu path → expected visual result`.** Falsifiable observations, not "check it works". Prefix with the launch command `venv/Scripts/python.exe -m open_garden_planner` where useful.
- **Golden path + at least one edge case per feature**, derived from the issue or the roadmap's current-work section while open, or from `docs/functional-requirements/README.md` (the index of the topic files) for shipped capability. Standard edge cases: empty input, degenerate geometry, undo/redo, save→reload roundtrip.
- **Risk-surface items the diff implies but nobody wrote down.** Read the diff stat and add checks by touched area, e.g.: `.ogp` schema / `FILE_VERSION` → open old file, save, reopen on the previously-released exe; anything geometric → repeat on a **rotated** item (§4); anything with a badge/overlay → toggle it and re-check (the #219 class); translations → switch to German and re-walk the path.
### Every item must be executable on the day it is read

A checklist item is a **claim about the user's environment**, and it fails the same
way any other untested claim fails. Before writing one, run it.

- **Do not require a date the user cannot set.** The system clock is not settable, and
  most GUI surfaces read `datetime.date.today()`. "Open the Tasks tab on 1 January of
  the following year" is not a test — it is a wish. If a defect needs a particular
  date, find a *frost date* or *species* that makes the same thing happen **today**,
  or say plainly that it is not hand-checkable and name the harness that covers it.
- **Measure the before/after values and quote them.** `frost 15 January → indoor_sow
  reads 2025-11-20 (was 2026-11-20)` is checkable; "the dates are correct now" is not.
  Run the same step on `master` (a worktree of it) and record what it showed — that is
  what makes the item falsifiable rather than reassuring.
- **Drive the real widget, not the function under it.** Reading
  `generate_actionable_for_surface(...)` proves the generator; reading the `QLabel`s a
  `TasksView` renders proves the *surface the user looks at*, which is what the item
  claims. Where a checklist item names a UI surface, verify it through that widget.
- **Check the item is reachable through the UI at all.** A scenario that only exists
  by calling an internal function is not a manual test. (Related: a fixture that needs
  a *different species* or *setting* than the issue names still counts — say which.)
- **Prefer the widest available harness over a single hand-run scenario.** If a
  committed sweep already covers the class of case, cite it *as well*: it is stronger
  evidence than one manual pass, and it is the thing that keeps working.

The failure this rule comes from: a six-issue PR's checklist asked for a check
requiring the system date to be 1 January of the next year. It was rewritten around
measured values — a bundled **Asparagus** plant at a **9 April** frost makes the
multi-year task appear on any day of the year, and a **15 January** frost makes the
wrong-year propagation step visible the same day. Both were verified through the real
widgets on `master` and on the branch before being written down.

- Subtract what automation already proved — don't ask the user to re-run what pytest covered; list only the manual-only remainder.

---

## 6. Where a new test goes

| Layer | Directory | What belongs here | Fixture needs |
|---|---|---|---|
| Unit | `tests/unit/` | Qt-free logic: `core/`, `models/`, `services/` (sizing math, task generators, parsers, agent-api queries). Fast, no scene. | Usually none; `qtbot` only if a Qt class is touched |
| Integration | `tests/integration/` | Full workflows through `CanvasScene`/`CanvasView`: tool gestures, undo/redo, context menus, panel wiring, save/load roundtrips | `canvas` + `mouse_event` from `tests/integration/conftest.py` |
| UI/widget | `tests/ui/` | Single dialog/panel behavior in isolation (combo contents, field formatting, dialog buttons) | `qtbot` |

Naming: `test_<feature>.py`, classes `Test<Aspect>`, one file per feature/US (see the existing ~70 integration files for granularity).

Decision rule: **a unit test suffices only when the logic is Qt-free and the US's user-visible workflow is already covered by an integration test.** The per-US integration test is non-negotiable (§3) — unit tests are additional precision, not a substitute. Prefer pushing logic into Qt-free modules (the house pattern: `core/plant_sizing.py`, `services/task_generator.py`, `agent_api/queries.py`) precisely so it can be unit-tested, then keep one thinner integration test over the wiring.

Test-suite hygiene inherited automatically from `tests/conftest.py` (don't re-implement): offscreen Qt, isolated `QSettings` store cleared per test, weather network stubbed, agent-API server disabled.

A new guard test (a test that reads the repository's files and checks a rule) carries the `guard` marker and reads the repository through `tests/source_index.py` (`files`, `tracked_files`, `text`, `tree`; #1055, §8.10.4): each file is read and parsed once per process, so do not change a returned tree, and parse a planted `tmp_path` file yourself - the index refuses it. Prove the guard on a planted violation before you trust it.

---

## Sibling cross-references

`ogp-change-control` (gate *sequencing*, draft-PR rules, release machinery) · `ogp-debugging-playbook` + `debug-verbose` (evidence-first bug hunting) · `ogp-failure-archaeology` (the incidents behind these rules) · `ogp-qt-cad-reference` (why QTest-on-viewport, coordinate frames, ItemIgnoresTransformations) · `ogp-architecture-contract` (Qt-free layering that makes unit tests possible) · `ogp-build-and-run` (venv/PyInstaller mechanics) · `ogp-diagnostics-and-tooling` (instrumentation) · `analyze-pr` (runs this battery for a PR + drafts the manual list) · `finalize-us` (finalization incl. senior-reviewer) · agent `senior-reviewer` (level-3 evidence).

---

## Provenance and maintenance

Volatile facts date-stamped 2026-07-04 (v1.23.0): CI-vs-local gate split, BED_SHAPES factory count (8), battery commands. Re-verify with:
`grep -n "PyInstaller\|pyinstaller" .github/workflows/ci.yml .github/workflows/release.yml` (exe build must still be release-only) · `sed -n '310,375p;563,650p' docs/08-crosscutting-concepts/README.md` (§8.10 policy + §8.14 playbook) · `grep -c "pytest.param" tests/integration/test_bed_context_menu.py` (golden-gate breadth) · `grep -n "ARG001" pyproject.toml` (per-file ignore) · `grep -n "Pinned by" docs/11-risks-and-technical-debt/README.md` (pinning convention alive) · `grep -n "_ANGLES" tests/integration/test_rotation_aware_resize.py` (rotation parametrisation) · CLAUDE.md Quick Reference (battery commands, timeout-8 = exit 124).

## Locked quality gates (#401/#402/#404)

Use the locked Python 3.11 environment described in ogp-build-and-run. Run
`scripts/check_dependency_lock.py`, `scripts/check_mypy_baseline.py` and Linux
`scripts/check_coverage_floors.py --xml coverage.xml` before delivery. Strict mypy
checks all production source, with separate Linux/Windows per-file
allowances. New files have zero allowance. Coverage floors compare exact covered-line
counts; branch coverage is reported separately. CI uploads reports even on failure.
Coverage is initially not required by protection, but a failed job must be investigated.
See ADR-050 and docs/07-deployment-view/README.md for the stable check inventory.
