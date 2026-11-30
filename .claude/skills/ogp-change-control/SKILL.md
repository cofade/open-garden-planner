---
name: ogp-change-control
description: >
  Load BEFORE starting any change to Open Garden Planner — feature, bug fix, refactor,
  doc-in-code, or chore — and whenever you are about to branch, commit, open a PR, mark a
  PR ready, merge, bump a version, create/wait on a release, or you are wondering whether
  an action (tagging, pushing to master, merging without user sign-off, skipping a test or
  translation) is allowed. Explains how changes are classified (US / issue / chore), every
  non-negotiable gate with the historical incident behind it, the CI release machinery
  (release.yml / ci.yml), and a start-to-finish change checklist. If you are unsure whether
  a gate applies to you, it does — read this first.
---

# OGP Change Control

## Current translation gate (#496)

`scripts/check_translations.py` is the required source/catalog/binary gate for every
locale in `SUPPORTED_LANGUAGES`. New wrapped UI keys require all target translations;
new locales require all current keys. Run `update_translations.py`, complete targets
(the fill helper is German-only), compile, then check. No coverage allowances or manual
locale test lists. The compiler rejects incomplete/blank targets and unsupported plural
input; vanished records cannot satisfy coverage. See section 8.3 and docs/TRANSLATING.md.
The older German-only check mentioned in historical examples below is supplementary.
Truly unwrapped UI prose and linguistic quality still require review.


How changes enter this repository, which gates they must pass, and why each gate exists.
This is process, not technique: for *how to run* tests/builds see `ogp-build-and-run`; for
*what evidence counts* see `ogp-validation-and-qa`. Nothing in this skill may be routed
around — every rule below was paid for with a real incident, cited inline.

Facts date-stamped **as of 2026-09-05**: released version **v1.27.7** (matching
`pyproject.toml` and `src/open_garden_planner/__init__.py`), `.ogp` file format
`FILE_VERSION = "1.4"` (`src/open_garden_planner/core/project.py:60` `FILE_VERSION`), default branch
`master`, repo owner `cofade`.

## Glossary (read once, used everywhere)

| Term | Meaning here |
|------|--------------|
| **US** | User story, numbered `US-X.X` (e.g. `US-12.7`) or per-package (`US-A1`, `US-C3`, `US-D1.2`). Defined with acceptance criteria in the issue or the roadmap's current-work section while open. |
| **FR** | Functional requirement (`FR-*`) in `docs/functional-requirements/README.md` (the index of the topic files); the durable record of a shipped capability. |
| **ADR** | Architecture Decision Record in `docs/09-architecture-decisions/`. Required for new dependencies, chosen-between approaches, changed patterns, non-obvious constraints. |
| **Draft PR** | GitHub pull request opened with `--draft`. In this repo it means "code review passed, awaiting the user's manual test". It is the mandatory end state of every coding job. |
| **Chore commit** | Commit whose message starts with `chore:` or `chore(...)`. The release workflow deliberately skips these — they are how version-sync and doc-only changes land on master without minting a release. |
| **Squash merge** | The only merge mode used: `pr merge --squash --delete-branch` collapses the branch into one master commit. That single commit message is what `release.yml` inspects for the `chore` skip. |
| **senior-reviewer** | The repo's adversarial review agent (`.claude/agents/senior-reviewer.md`, P0/P1/P2 severity discipline). A clean pass is a hard gate before any PR. |
| **P0 / P1 / P2** | Review severities: P0 blocks merge (correctness, data loss, untranslated user-facing strings); P1 should be fixed before merge; P2 is a nit. |
| **i18n gate** | `scripts/check_translations.py` — requires complete source-key and compiled coverage for every registered locale. |
| **FILE_VERSION** | The `.ogp` save-file format version (`"1.4"` as of 2026-09-05). Distinct from the app version. New `.ogp` keys are added *additively* without bumping it whenever old versions can safely ignore them. |
| **Manual-test sovereignty** | The user's hands-on test of the built app is the final gate. It has overturned merged designs before (see below); automated green is necessary, never sufficient. |

## 1. Classifying a change

Decide the class first — it determines branch name, commit prefix, and whether a release
will be minted.

| Class | Source of truth | Branch | Commit prefix | Release? |
|-------|-----------------|--------|---------------|----------|
| User story | the issue or the roadmap's current-work section (read the acceptance criteria before coding) | `feature/US-X.X-short-description` | `feat(US-X.X): ...` | Yes (patch by default) |
| Bug fix / follow-up issue | GitHub issue `#NNN` (the issue tracker is the only work list — the project-board automation was removed in #293) | `fix/NNN-short-description` or `feature/...` per convention in `git log` | `fix(#NNN): ...` or `feat` if it adds capability | Yes |
| Chore (version sync, roadmap table, doc-only, CI tweak) | — | branch + reviewed PR, including mechanical post-release version sync | `chore: ...` / `chore(scope): ...` | **No** — release.yml skips it |

Everything user-visible that a change adds must eventually be reflected in
`docs/functional-requirements/README.md`, arc42 docs, and possibly an ADR — see
`ogp-docs-and-writing` for the duty matrix (it mirrors the table in `CLAUDE.md`).

## 2. The non-negotiables

Each rule below has the format: **rule → rationale → incident**. Do not treat any of them
as ceremony; the incident column is why they exist.

### 2.1 Never commit directly to master

Always `git checkout -b feature/US-X.X-short-description` (or `fix/...`) before touching
code. Master is the release trigger: every non-chore push to master mints a tag, a GitHub
release, and a Windows installer (`release.yml`). A direct commit publishes untested code
to end users. Version-sync and roadmap chores use reviewed PRs too (section 2.6); their `chore:` squash messages are ignored by the release workflow.

### 2.2 Never create git tags manually — CI owns versions

`release.yml` computes the next version from `git describe --tags --abbrev=0` plus the
merged PR's labels. A hand-made tag corrupts that arithmetic for every future release.

**Incident (chore-commit race, documented in `docs/11-risks-and-technical-debt/README.md`
§11.4):** after a feature merge, the follow-up chore commits landed ~37 s later while the
release build for the feature was still running (~2 m 50 s). The chore-triggered workflow
runs read the *old* latest tag, computed a stale version (`v1.8.4` instead of `v1.9.2`),
and failed with "release with the same tag name already exists". Fix: the
`if: "!startsWith(...'chore:') && !startsWith(...'chore(')"` guard on the release job —
which is also why your version-sync commit **must** carry the `chore:` prefix (a scoped
`chore(finalize-us):` once slipped past a narrower guard and wrongly triggered a release,
hence the second `chore(` clause).

**Incident (issue #229, documented in `.claude/skills/finalize-us/SKILL.md`):** a script
waited for the new release by grepping `gh release list` output for today's `$(date)`.
Local-vs-UTC `createdAt` mismatches and same-day re-runs made the match unreliable, and a
date match cannot detect a *failed* release. Rule: wait on a **state transition** —
capture the top `tagName` before merging, poll until it *changes* (the `finalize-us`
skill has the exact loop). Never match on dates.

### 2.3 Every coding job ends with a DRAFT PR — and stays draft until the user says so

Any task that changes code finishes by pushing the branch and opening a **draft** PR
(`gh pr create --draft` on Windows; `mcp__github__create_pull_request` with `draft: true`
in cloud sessions). Never stop at "branch pushed". Never open a non-draft PR. Never mark
ready or merge without the user explicitly confirming manual testing passed — then, and
only then: `pr ready` followed by `pr merge --squash --delete-branch --match-head-commit <verified-head-sha>`.

**Why manual testing is sovereign — merged-or-reviewed work has been overturned by it
repeatedly (all documented in the ADRs/FRs and the issue record):**

- **US-B7 (Paper Space MVP) was dropped entirely** during PR #191 manual-test review — the
  feature duplicated the existing PDF report service. Code was written; the test killed it.
- **Issue #226 (sidebar accordion): the first shipped design failed manual testing** — a
  QSplitter-based layout reordered panels on open — and was reworked into the single
  QVBoxLayout design (ADR-030 addendum).
- **US-D1.3: the `layers` render parameter was subtractive-only** — an agent requesting a
  user-hidden layer silently didn't get it. Found only in manual test, after independent
  review had found "no P0/P1s".
- **PR #221 (#218): the rotated-circle resize was geometrically incoherent** (diameter
  collapsed at 45°, ghost pixels) — caught in manual test after tests were green.
- **US-C3: gallery thumbnails rendered round for rectangular trellises** — manual-test fix.

The lesson generalizes: automated tests pin what someone thought to assert; the user finds
what nobody thought of. See `ogp-failure-archaeology` for the full chronicle and
`ogp-validation-and-qa` for what evidence you must present *alongside* the draft PR
(a manual-testing checklist is step 8 of the workflow — always provide one).

### 2.4 senior-reviewer pass before the PR — and re-run after fixes

Launch the `senior-reviewer` agent against the branch diff (fresh worktree, diff vs
`master`) before opening the draft PR. Address every P0/P1, then **re-run for a clean
re-review** — a review of the fix is not implied by a review of the original. The
`finalize-us` skill repeats this gate pre-PR; running it twice is by design.

**Real catches that justify the gate (all in the ADRs/FRs and the issue record):**

- **#213 / PR #217, P0 in round 2:** the species-assignment resize kept the *visual*
  centre fixed but not `transformOriginPoint`, so a **rotated** plant saved a displaced
  position — drift on reload, jump on next rotation. Round 1 missed it.
- **#210 / PR #214, P1 in round 2:** a pending debounced text commit had to be **flushed
  before any form rebuild**, or the rebuild destroyed the field + timer and the edit
  vanished from undo.
- **#206 / PR #222, P1:** the Layer combo's item list is backed by mutable external state;
  refreshing only the selected index left the dropdown stale after a layer rename.
- **#228 / PR #230, P1 in round 1:** the calendar rewrite dropped the frost row's
  `frost_items:<ids>` highlight key — navigation silently broke.

**If you cannot run it, the gate is UNMET — say so.** No agent tooling available, or the user
has told you not to launch one: the same shape as §2.8's disclosure duty for a Linux session
that cannot build the exe, extended here to the landing decision because this gate is the one
that stands between a diff and a merge. **Open the draft PR, state the unmet gate in the body, and stop
there** — do not mark ready, do not merge, and do not proceed on the assumption it would have
passed. (This resolves the apparent conflict between "every coding job ends in a draft PR" and
"open the draft only after the review is satisfied": the draft still opens, carrying an honest
declaration instead of a silent omission.)

**And one refutation, which is also part of the discipline (#223):** a review P1 claimed
`can_undo/redo_changed` fired conditionally; reading `commands.py` refuted it. Reviews are
*inputs*, not oracles — verify every finding against the code before acting, in both
directions.

### 2.5 Mandatory i18n and mandatory integration test — no exceptions

- **i18n:** every user-visible string goes through `self.tr()` /
  `QCoreApplication.translate("Context", ...)` / `QT_TR_NOOP` (rules and the
  hardcoded-f-string trap: `docs/08-crosscutting-concepts/README.md` §8.3 and the i18n
  block in `CLAUDE.md`). Run `scripts/update_translations.py`, complete every target
  catalog, compile, and pass `scripts/check_translations.py` (use `PYTHONUTF8=1`).
  Known blind spot (§11.4): the gate only sees wrapped sources —
  a plain f-string never reaches it; `TestNoHardcodedEnglish` greps for known offenders
  but the primary defence is the `tr()` rule at the call site.
- **Integration test:** every US ships at least one end-to-end workflow test in
  `tests/integration/test_<feature>.py` — "No merge without it. No exceptions."
  (`docs/08-crosscutting-concepts/README.md` §8.10, which also documents the
  tool-API/MagicMock pattern and fixtures). Bug fixes pin their regression with a test at
  the appropriate layer.

### 2.5a Agent parity — no user action without its MCP tool and its scenario

- **The rule (ADR-084, epic #810):** a data-changing user action is one operation in
  `ui/operations/`, called by the GUI handler AND by an MCP tool in the same PR, with a parity
  scenario in `tests/parity/scenarios/<domain>.py`. Runbook: `ogp-agent-parity`.
- **The incident:** the 2026-11-09 audit (epic #810) found two thirds of the GUI's actions
  without a tool; parity was left to reviewers' memory. Gates G1-G7
  (`scripts/check_agent_parity.py`, `tests/parity/`; §8.38 of
  `docs/08-crosscutting-concepts/README.md`) now fail the build.
- **Baselines only shrink.** Never raise a number in `quality/agent-parity-baseline.json`;
  lower it with `--update-baseline` when you remove old sites.
- **Agents never apply the label `agent-parity-exemption`** nor add an exemption without the
  owner's written approval on the issue. The label is a barrier, not a lock (anyone with the
  owner's login can apply it); the control is that the owner merges by hand (2.3).

### 2.6 Version sync protocol (after every CI release)

GitHub releases are **the** source of truth for the version. After the merge triggers
`release.yml` and the new tag exists:

1. Read the new tag (Windows dev machine):
   ```bash
   "C:\Program Files\GitHub CLI\gh.exe" release list --limit 1 --json tagName --jq '.[0].tagName'
   ```
   In a cloud/Linux session use the GitHub MCP tools instead
   (`mcp__github__get_latest_release`) — the `gh.exe` path above is Windows-specific and
   there is no sanctioned local `gh` invocation documented for Linux here.
2. Update **both** `pyproject.toml` (`version = "X.Y.Z"`, line ~7) and
   `src/open_garden_planner/__init__.py` (`__version__ = "X.Y.Z"`, line ~8) to match.
3. Also replace the current-release line in `AGENTS.md`/`CLAUDE.md` and the roadmap's completed row; do not append a narrative.
4. Commit as `chore: sync version to vX.Y.Z after US-X.X PR #NNN` and merge its reviewed chore PR —
   the `chore:` prefix is load-bearing (section 2.2).

### 2.7 Bump size via PR labels, before merging

CI defaults to a **patch** bump. For a minor or major release, add the `minor` or `major`
**label to the PR before merging** — `release.yml` reads the labels of the PR whose merge
commit triggered the push to master (issue #543); a label added after the workflow ran does nothing.

### 2.8 Build & verify the frozen exe before every merge

```bash
venv/Scripts/python.exe -m PyInstaller installer/ogp.spec --noconfirm
timeout 8 dist/OpenGardenPlanner/OpenGardenPlanner.exe   # exit code 124 = success (app survived 8 s)
powershell -Command '$p = Start-Process "dist/OpenGardenPlanner/OpenGardenPlanner.exe" -ArgumentList "--selftest" -Wait -PassThru; exit $p.ExitCode'   # exit code 0 = subsystems alive
```
**Both checks, not just the smoke.** The 8-second smoke proves only that the process stays
up; it cannot see a *silently dead subsystem*, which is how issue #291 (the Agent API never
started in the frozen windowed exe) survived six releases, and how #277 (a micro mismatch
between the core Qt runtime and the old 3D view's wheels, behind a lazy import) shipped a
crash. `--selftest` (`main.py`) has three blocks: it starts a real `AgentApiServer` and asserts
it binds; it runs the A1 checks; and — since Phase 17 L1.2 — it loads the Qt
Quick 3D scene and its shaders FROM THE BUNDLE, renders one hidden 160 × 120 frame and checks
its pixels (no GPU needed). One watchdog bounds the whole command: after 300 s it writes the
reason into the self-test log and exits with code 1 — and a second process (the exe itself,
`--selftest-supervisor`) terminates the first ten seconds later if it is still there, because
that exit does not end a Windows process deadlocked inside Qt. `release.yml` runs it against
the built exe *after* merge; `frozen-selftest.yml` runs the smoke and the self-test on pull
requests that change shipped code, but it is path-filtered and not a required check; running
it here is what makes it a merge gate for every change.

**The invocation form is load-bearing.** Use `Start-Process -Wait -PassThru` (what
`release.yml` uses): PowerShell does **not** wait on a GUI-subsystem process, so a plain call
returns in milliseconds with an empty exit code — a gate that passes unconditionally. And
running it through a shell pipe hands the windowed exe a real `sys.stdout`, so it cannot
reproduce the `stdout is None` condition #291 is about (§11.4's "the observation changes the
result", one layer up).

Windows-only (the exe cannot run in a Linux cloud session — say so in the PR rather than
skipping silently). Rationale: PyInstaller hidden-import and data-file breakage is
invisible to pytest; D1.1 specifically had to verify the frozen embedded MCP server.
Details in `ogp-build-and-run`.

## 3. The release pipeline as change-control machinery

### `.github/workflows/ci.yml` — the merge gate (every push, every PR to master)

13 jobs using locked Python 3.11 environments (type/dependency matrices include Windows) (`agent-context` was added
2026-08-09, `render3d` with Phase 17 L1.2, `test-shards` and `test-perf` in #1051, `changes` in #1060; the security job also runs the secrets scan — count the jobs, don't
trust this table):

| Job | Command | Notes |
|-----|---------|-------|
| Lint | `ruff check src/ tests/ scripts/` | Widened from `src/`-only in #411 |
| Change scope | `scripts/ci_change_scope.py` at the event's base commit (`git show "${BASE_SHA}:…"`, `BASE_SHA` = `pull_request.base.sha` through `env`) | Job `changes` (#1060): `scope=docs` only for a pull request whose every changed file is `docs/**` or a root `*.md` (no symbolic link, no submodule); `scope=full` for a push, any other file, no base copy and every error. The pull request's own copy never decides. Never conditional |
| Test partition (0-3) | `python -m pytest tests/ -v --durations=0 -p scripts.ci_shard --shard=N/4` with `QT_QPA_PLATFORM: offscreen` | Job `test-shards` (#1051): four disjoint test-ID hash partitions of the default suite. Installs Qt's xcb/EGL system libs first - this is the canonical headless-test recipe for Linux sessions too |
| Test performance | `scripts/check_translations.py`, then `pytest tests/ -m perf -v -n 0` | Job `test-perf`: a separate command because `addopts` deselects the `perf`-marked timing tests from the default run (§8.10.4) |
| Test | runs no test | The required check: `if: always()`, needs `changes` and both jobs above, and fails unless all succeeded (a skipped required job would report as passing); `test-perf` may be `skipped` only for `scope=docs`. Writes the report-only duration comparison into the job summary |
| Security | `bandit -r src/ --severity-level high` + `scripts/check_no_secrets.py` | Bandit fails only on HIGH severity |
| Agent context | `scripts/check_agent_context.py` | CLAUDE.md / AGENTS.md parity + skill-tree parity |
| Dependencies | `scripts/check_dependency_lock.py`; `pip-audit` over the exported lock on both OSes (AUD-054) | Linux/Windows; lock freshness, PEP 751 export agreement and the dependency audit |
| Types | `scripts/check_mypy_baseline.py` | Linux/Windows Python 3.11; per-file allowances, strict mypy |
| Coverage partition (0-3) | non-perf suite split by stable test-ID hash (`scripts/ci_shard.py`), branch tracing | Linux; four runners since #1051, xdist within each (#601) |
| Coverage performance | entire perf set with branch tracing at `-n 0` | Linux; separate quiet runner (#601) |
| Coverage | require every measurement, combine five explicit files, enforce `scripts/check_coverage_floors.py` | Linux; existing required check; no floor or branch reduction (#601). For `scope=docs` both measurements must be `skipped` and every step after the result check is skipped (#1060) |
| Render 3D (os, group) | the 3D render tier (`OGP_RENDER3D=1`) in four module groups a-d per operating system (#1051, list in §8.10.8) | Linux under xvfb (xcb, OpenGL on llvmpipe) and Windows (Direct3D 11 on WARP); not a required GitHub check |

**Documents-only pull requests (#1060).** The Test partitions always run; for `scope=docs` their
marker is `guard and not perf`, and `test-perf`, the Coverage partitions, `coverage-perf` and
`render3d` carry the one permitted job condition, `if: needs.changes.outputs.scope == 'full'`.
`Test` and `Coverage` keep `if: always()` and decide; they accept a skipped job only for
`scope=docs`. There is no `paths:` filter on the workflow, for the reason under
`frozen-selftest.yml` below: a required check that a path filter skips never reports. A change
under `.claude/`, `.agents/` or any folder outside `docs/` runs everything. The `Require …`
groups use `;`, not `&&`: under `bash -e` a failure left of `&&` is ignored and the group
returns non-zero without ending the script. Pins: `_assert_change_scope_topology`,
`test_the_require_lines_hold_under_bash`, `scripts/replay_gate_mutations.py`.

Gate on green before merging: `gh pr checks <PR#> --watch --fail-fast` (Windows) or the
GitHub MCP check-run tools in cloud sessions.

### `.github/workflows/release.yml` — the version authority (push to master only)

Verified behaviour, as of 2026-07-03:

1. **Trigger:** `push` to `master` only.
2. **Chore skip:** job-level
   `if: "!startsWith(github.event.head_commit.message, 'chore:') && !startsWith(github.event.head_commit.message, 'chore(')"`.
3. **Version arithmetic:** latest tag via `git describe --tags --abbrev=0` (fallback
   `v1.0.0`); reads labels of the most recent merged PR to master via
   `gh pr list --state merged --base master --limit 1`; `major` label → major bump,
   `minor` → minor, otherwise **patch**.
4. **Idempotence guard:** if the computed tag already exists, every subsequent step is
   skipped ("Tag ... already exists, skipping release").
5. **Build:** `windows-latest`, installs NSIS via choco, runs
   `python installer/build_installer.py --version X.Y.Z`, produces
   `OpenGardenPlanner-vX.Y.Z-Setup.exe` + `SHA256SUMS.txt`.
6. **Publish:** `gh release create vX.Y.Z ... --generate-notes` — this creates the tag.
   Nothing else in the process ever creates a tag.

Consequences for you: the *squash-merge commit message* is what step 2 inspects (so a
feature PR title must not start with `chore`); the *PR labels at merge time* are what
step 3 inspects; and after any merge you must wait for the tag **transition** (section
2.2) before running the version sync.

### `.github/workflows/frozen-selftest.yml` — the frozen gate before a merge (Phase 17 L1.2)

`release.yml` tests the frozen exe only after the merge. This workflow builds the bundle with
the SAME recipe (`python installer/build_installer.py --skip-nsis` — no second build recipe)
on `windows-latest` and runs both checks of section 2.8: the 8-second smoke (exit code 124
passes) and `--selftest`, with the same step scripts as `release.yml` (a test pins the texts
as identical). Triggers: `workflow_dispatch`, and pull requests to `master` that change
shipped code — `src/open_garden_planner/**`, `installer/**`, `pyproject.toml`, `uv.lock`,
`pylock.toml`, either gate workflow or the shared setup action. It costs one Windows build per
push to such a pull request. `permissions: contents: read`. **Not a required check** — a
required check that a path filter skips never reports — so it does not replace section 2.8.
The smoke only proves that the process starts: it also passes a process blocked in an error
dialog, and the pull-request bundle, built without `--version`, runs as v1.0.0 and shows its
update bar. In both gate workflows the self-test step only decides — the exit code alone —
and the NEXT step prints the self-test log: it runs `always()`, also after a step that was cut
off by its time limit, reads inside `try`/`catch` and cannot fail. Limits: build step 30
minutes, smoke 5, self-test 10, the job 45. Unproven until its first run on a runner.

Those three are the only workflows in the repo. Another, `add-to-project.yml`, auto-added
newly opened issues to project board 1 and was **deleted in #293** — it had failed on all
70 of its runs since 2026-04-18 (`unknown owner type`, a token-scope problem), so the
board froze at issue #161 and `docs/roadmap.md` had long been the de-facto tracker. Do not
resurrect it without first deciding whether the board has readers; see §11.4.

## 4. Change checklist — start to finish

The authoritative 12-step table lives in `CLAUDE.md` (Workflow section); this expands it
with gates and sibling-skill pointers. Windows dev commands are canonical; Linux/CI
equivalents in parentheses.

| # | Step | Gate / detail |
|---|------|---------------|
| 1 | Classify the change (section 1) and read the source of truth — US acceptance criteria in the GitHub issue or the roadmap's current-work section | Do not code from the title alone |
| 2 | `git checkout -b feature/US-X.X-short-description` | Never on master (2.1) |
| 3 | Implement with type hints; wrap every user-visible string for translation as you go | 2.5; architecture invariants: `ogp-architecture-contract`; Qt/CAD theory: `ogp-qt-cad-reference` |
| 4 | Quality checks (#1054, ADR-085): Before a push, run the selected tests and the guard tests: `venv/Scripts/python.exe scripts/affected_tests.py`, then the commands it prints. Also run `ruff check src/ tests/ scripts/`, `bandit -r src/ --severity-level high` and, after a change of a user-visible string, the translation gate. Push and open the draft pull request only after a clean senior-reviewer pass. CI runs the full suite, the perf set and the coverage floors. A pull request is not ready while a required check is red or has not reported. When the tool prints `FULL (harness)`, run `pytest tests/ -v` before the push; when it prints `FULL (closure)`, run the direct commands it prints and leave the rest to CI's full run. A change that is visible in 3D also needs the render tier on a GPU. | CI is the only full run (`Test`, `Coverage`); a red or missing required check keeps the PR a draft. Linux: `QT_QPA_PLATFORM=offscreen`, `venv/bin/python`; how-to details: `ogp-build-and-run` |
| 5 | Translations: run `scripts/update_translations.py`; complete every registered target, compile, and run `scripts/check_translations.py` with `PYTHONUTF8=1` | 2.5 |
| 6 | Write the integration test in `tests/integration/test_<feature>.py` | Mandatory (2.5); patterns in §8.10 |
| 6a | A user action: its operation, its MCP tool and its parity scenario; run `scripts/check_agent_parity.py` | Mandatory (2.5a); `ogp-agent-parity` |
| 7 | Build the exe, then **both** checks — smoke *and* `--selftest` (§2.8) | Windows-only; declare if skipped in a cloud session |
| 8 | Update docs: FR entry, arc42 sections, ADR if triggered, glossary, §11.4 lessons; delete shipped detail from the roadmap and root handoff | Duty matrix: `ogp-docs-and-writing` |
| 9 | senior-reviewer pass; fix all P0/P1; re-run until clean | 2.4 — verify findings against code before acting |
| 10 | Commit `feat(US-X.X): Description`, push, open **draft** PR with summary + test plan + **manual-testing checklist** | 2.3; evidence standards: `ogp-validation-and-qa` |
| 11 | Wait for CI green (`gh pr checks <PR#> --watch --fail-fast`) | Never merge on red. CI is the full-suite gate: a failure outside the local selection is found here (ADR-085) |
| 12 | **STOP.** User performs manual testing. Only on their explicit confirmation: add `minor`/`major` label if warranted (2.7), `pr ready`, capture current tag, `pr merge --squash --delete-branch --match-head-commit <verified-head-sha>` | 2.3, 2.7 |
| 13 | Wait for the release **tag transition**, then reviewed version-sync `chore:` PR and wiki/roadmap update | 2.2, 2.6 — the exact wrap-up procedure, including the polling loop, is the `finalize-us` skill; invoke it rather than re-deriving |
| 14 | Delete local branch; `/clear` context | |

If manual testing fails at step 12: fix on the same branch, re-run steps 4–11 (including
a fresh senior-reviewer pass on the delta), keep the PR draft. If the *design* fails,
be prepared to drop the feature — US-B7 shows that is a legitimate outcome.

Reviewing someone else's PR instead of authoring one? Use the existing `analyze-pr` skill
(fetches metadata, runs every locally runnable layer, emits the manual-test plan).
Debugging mid-implementation? `debug-verbose` (project skill) and `ogp-debugging-playbook`.

## When NOT to use this skill

- Running the app, tests, or builds mechanically → `ogp-build-and-run`.
- Deciding what proof a claim needs / what to put in the test-plan checklist → `ogp-validation-and-qa`.
- The wrap-up sequence itself after user approval → invoke the `finalize-us` skill (do not re-implement its steps from memory).
- Which docs to touch and how to write them → `ogp-docs-and-writing`.
- Why the code is shaped the way it is (invariants, ADR digest) → `ogp-architecture-contract`; past incidents in depth → `ogp-failure-archaeology`.
- Qt/CAD mechanics, domain model, settings, diagnostics → `ogp-qt-cad-reference`, `ogp-garden-domain-reference`, `ogp-config-and-flags`, `ogp-diagnostics-and-tooling`.
- License/positioning questions → `ogp-external-positioning`.

## Provenance and maintenance

All claims verified against the repo on 2026-07-03. Re-verify drift-prone facts with:

```bash
# Release trigger, chore skip, label-based bump, tag creation
grep -n "startsWith\|describe --tags\|major\|minor\|release create" .github/workflows/release.yml
# CI jobs: ruff / offscreen pytest / bandit-high
grep -n "ruff check\|QT_QPA_PLATFORM\|pytest tests\|severity-level" .github/workflows/ci.yml
# Current source-of-truth versions (must match the latest GitHub release tag)
grep -n "^version" pyproject.toml && grep -n "__version__" src/open_garden_planner/__init__.py
# .ogp file format version
grep -n "^FILE_VERSION" src/open_garden_planner/core/project.py
# Workflow table, draft-PR mandate, versioning protocol
grep -n "draft\|Never create git tags\|feature branches" CLAUDE.md
# i18n gate test exists
grep -n "test_registered_languages_cover_current_source_and_binary" tests/unit/test_i18n.py
# Integration-test mandate wording
grep -n "No merge without it" docs/08-crosscutting-concepts/README.md
# Chore-race incident text
grep -n "Release workflow race condition" docs/11-risks-and-technical-debt/README.md
# Issue #229 date-matching rule + tag-transition wait loop
grep -n "#229\|before_tag" .claude/skills/finalize-us/SKILL.md
# senior-reviewer agent definition present
head -5 .claude/agents/senior-reviewer.md
```

If any command's output no longer matches this file, update the file — a wrong runbook is
worse than none.

## Protected finalization (#399/#404)

`master` protection is active and verified since v1.29.6 (PR #422, 2026-10-09).
The reviewed payload is `quality/master-protection.json`; verify live policy with
`scripts/check_branch_protection.py`. It requires the existing checks plus both
dependency/type matrix checks, up-to-date PRs and administrator enforcement, with
zero required approvals. Coverage is initially advisory at the repository-settings
level, but failed CI must still be investigated before finalizing.

The explicit `finalize-us` instruction authorizes the entire approved sequence,
including its mechanical version-sync PR; do not ask again for that chore. Both
PRs get an independent senior review and use the current verified head SHA.
Release waits must match the feature merge SHA and successful Release workflow;
chore-only finalization never waits for a new release. See the finalize-us skill
for the canonical sequence. Ordinary changes may lower type allowances or raise
coverage floors; rebaselining needs a separately reviewed dependency change.
