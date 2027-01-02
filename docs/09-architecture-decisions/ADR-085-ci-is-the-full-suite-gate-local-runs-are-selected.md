---
id: ADR-085
title: "CI is the full-suite gate; local runs are selected"
status: "Accepted (issue #1054, epic #1049). The owner decided the rule on 2026-11-28."
refs: ["#1049", "#1054"]
---

# ADR-085: CI is the full-suite gate; local runs are selected

**Status**: Accepted (issue #1054, epic #1049). The owner decided the rule on 2026-11-28.

**Context**: Until this ADR, the full local run (`pytest tests/ -v` plus the perf step) was the
gate before a pull request, and CI repeated it (§8.10.4, "Which run is the gate"). Measured on
2026-11-28 (#1049, master run 46093485109): the default suite has 27 072 tests and costs 4 443 CPU
seconds on a CI runner; the slowest 1 000 tests cost 69 % of it; 44 test files walk the
repository tree. #1051 (PR #1064) split `Test` and `Coverage` into four partitions each, so the
required checks report in about 8 and 11 minutes. With CI that fast, a second full run on the
developer machine buys little: it repeats what CI runs anyway, while the agent waits.

**Decision**:

1. **CI is the only full run.** `Test` (four partitions plus the perf set) and `Coverage` (four
   partitions, the perf set, the floors) stay required and unchanged. A pull request is not
   ready while a required check is red or has not reported.
2. **Before a push, the developer runs a selection and the guard set.** The rule, word for word
   in every home that `tests/unit/test_affected_tests.py::test_every_home_of_the_rule_states_it_word_for_word`
   lists:

   > Before a push, run the selected tests and the guard tests: `venv/Scripts/python.exe scripts/affected_tests.py`,
   > then the commands it prints. Also run `ruff check src/ tests/ scripts/`,
   > `bandit -r src/ --severity-level high` and, after a change of a user-visible string, the
   > translation gate. Push and open the draft pull request before the first implementation review. Publish every verdict and verify clean reviews before readiness. CI runs the full suite, the
   > perf set and the coverage floors. A pull request is not ready while a required check is red
   > or has not reported. When the tool prints `FULL (harness)`, run `pytest tests/ -v` before the push; when it prints `FULL (closure)`, run the direct commands it prints and leave the rest to CI's full run. A
   > change that is visible in 3D also needs the render tier on a GPU.

3. **`scripts/affected_tests.py` selects by the import graph.** Eight rules (its module
   docstring) map each changed file to test files; the selection is the union. A test file's
   closure follows every `import` at any depth, a `from package import name` to the package and
   the module, relative imports, each parent package's `__init__.py` (Python runs it), string
   constants that name a first-party module (`monkeypatch.setattr("open_garden_planner.x.y", ...)`),
   a `.py` file of `tests/`, `scripts/` or `installer/` that any file under `tests/` names by
   its file name (a subprocess, a driver, `spec_from_file_location`), a computed import
   (`import_module("pkg." + name)`) to every module under its literal prefix, and the
   non-autouse conftest fixtures the file requests by name. The whole import closure of what a
   `conftest.py` reaches itself selects every test under that conftest; with `tests/conftest.py`
   (it imports `GardenPlannerApp`) that makes almost every `src/` change `FULL`. When a rule
   cannot decide - a lock, conftest, workflow, action or pytest plug-in change, a deleted or
   moved `.py` file, a file no rule knows, a `src/` module no test reaches, a computed import in
   the test harness with no literal prefix - the answer is `FULL`; a change under `src/` never
   selects nothing. `FULL` has two kinds. `FULL (harness)` is a global harness change - a
   conftest, `pyproject.toml`, the lock, a pytest plug-in, a workflow or action, a deleted or
   moved `.py` file, a file a conftest loads itself, a file no rule decides - and the rule
   asks for the full suite locally. `FULL (closure)` is a `FULL` only because the import
   closure or an unprefixed computed import reaches every test; the tool then prints the
   direct set - the changed test files, the test files that import a changed module directly
   (one hop, `from pkg import changed` and a computed-import prefix included) and the test
   files that name a changed file - with the guard set and the selected perf tests, and CI's
   full run is the gate for the rest. The tool adds no dependency. The rules err toward
   `FULL`; a test the
   selection misses locally is still caught by CI's full run.
4. **The `guard` marker.** A guard test reads the repository's files and checks a rule; it runs
   no product code. A test walks the repository when it calls `rglob`, `os.walk`, `git ls-files`
   or a `glob` over a repository folder (a `**` pattern or a module-constant receiver such as
   `WORKFLOWS`), itself, through its module's helpers, fixtures and module-level names, or
   through a walking function of a `scripts/`, `installer/` or `tests/` helper module
   (`check_skill_citations.check_repo`, `check_agent_context.check_repo`) or the file name of a
   walking script - unless it takes `tmp_path`, when the helper walks a planted tree. 70 files
   carry the marker: four on the module (`pytestmark`), the others on the walking tests
   themselves, because most of these files are product test files with a few repository scans
   in them (`test_scene3d_base_stacking.py`: 3 of 55 tests). A module-level marker there would
   put their product tests into the guard set. `tests/unit/test_guard_marker.py` fails for a
   walking test without the marker, with planted controls for each walk form and for a walk
   inside an imported helper. There is no automatic exemption, not for `tmp_path` either: a
   walking test that is not a guard is listed in the exact `NOT_A_GUARD` dictionary as
   `file::test` with its reason (a test that hands a helper a `tmp_path` tree, a render-tier
   product test whose helper reads its own run's log); a whole-file key is refused.
   A mark inside `pytest.param` does not count, and a repository-rooted read of a named
   document or Python source counts as a walk. The scan sees syntax, not data flow: a guard that reads files without a
   walk (`test_import_boundaries.py` follows the import graph) is marked by hand.

**Alternatives considered**:

- *Keep the full local run as the gate.* Rejected by the owner (2026-11-28, #1049): after #1051
  CI reports the required checks in about 8 and 11 minutes, and the local full run repeats them.
  The strongest argument for keeping it is the record that CI has been green while the local
  full suite was red (`ogp-validation-and-qa` §4: process-global `QSettings` statics poisoned 6
  later tests only in the local collection order). That class depends on the
  order and the worker split, not on which machine runs: a full CI run with four partitions has
  its own orders and can catch or miss it as a local run can. The rule keeps a full run as the
  gate (CI's) and keeps the local full run where the tool cannot decide (`FULL`); a defect that
  only a local order shows is still found by the developer's next `FULL` run or by the owner's
  manual test, and is pinned by a test when found.
- *The full local suite for every `src/` change* (what the rules gave before the two kinds of
  `FULL`: every `src/` module was `FULL`). Rejected: it contradicts the owner's decision on
  #1049 (CI is the full-suite gate; locally an agent runs the tests the change can affect plus
  the guard set) and saves nothing over the old rule.
- *pytest-testmon.* Rejected: a new dependency (the issue forbids one), a local coverage
  database that each machine must build with a traced full run, and a second coverage tracer
  beside `pytest-cov`.
- *A map from source lines to tests that CI builds* (`--cov-context=test`). Not rejected but
  deferred: the replay below shows that the import graph is too coarse, so this is the next
  option, proposed on #1054 and not built here.

**Measurement: the replay of the last 30 merged pull requests** (#984 to #1069, each against
its own merge commit's tree, durations from the `test-durations-linux` artifact of master run
46266947882, 3 773 CPU seconds over 753 test files; the rules as merged, after the
independent review of PR #1081):

| Measure | Value |
|---|---|
| Guard set: number of files, number of tests | 97 files, 1 339 tests (`-m "guard and not perf"`; one run with workers: 63.8 s) |
| Guard set: median wall time, `-n auto` / `-n 0` | 54.6 s / 206.9 s at 841 tests (pytest's own time, three runs each on the dev box: 56.2, 54.6, 53.3 / 209.2, 206.9, 206.0); at 943 tests one run with workers took 63.8 s beside a replay. The printed command runs on workers; serially the set is above #1054's 3-minute mark |
| Replay, 30 pull requests: number with `FULL` | 28 |
| Replay: median share of test files selected | 100 % (the 2 not `FULL`: 0.5 % and 8.1 %; 13 of the 30 are version syncs, `FULL` by rule 1) |
| Replay: median share of CPU seconds selected | 100 % (the 2 not `FULL`: 1.6 % and 19.6 %) |
| Replay: failed tests on CI / of these in the selection or the guard set | 7 failures (6 tests) in 7 failed `Test` runs on 5 branches / 7 - but see below: this is no evidence of recall |

| Pull request | Changed files | `FULL` | Test files | CPU |
|---|---|---|---|---|
| #1067 (a test and its budget) | 2 | no | 0.5 % | 1.6 % |
| #1047 (documents, two scripts) | 134 | no | 8.1 % | 19.6 % |
| 13 version syncs | 9 to 12 | yes: `pyproject.toml`, `uv.lock` | 100 % | 100 % |
| #1050, #1030, #1027, #1024, #1021, #1016, #1000, #998, #994, #990, #989, #985 | 36 to 240 | yes: a `src/` change, and a computed import with no literal prefix in the harness (`test_array_tools.py`) | 100 % | 100 % |
| #1065, #1048 | 30, 92 | yes: `.gitattributes`, `.gitignore` (rule 8) | 100 % | 100 % |
| #1064 | 22 | yes: `.github/workflows/ci.yml` | 100 % | 100 % |

**The two kinds of `FULL`, replayed** (same 30 pull requests and durations; "locally run" is
what the rule runs before a push: everything for `harness`, the direct set and the guard set for
`closure`, the selection and the guard set otherwise):

| Measure | Value |
|---|---|
| Kinds over the 30 pull requests | 18 `FULL (harness)` (13 version syncs; `ci.yml`; `.gitattributes`, `.gitignore`; 2 with deleted modules), 10 `FULL (closure)`, 2 selections |
| `FULL (closure)`: median direct set, share of test files / CPU seconds | 41.8 % / 70.2 % (from 14.3 % / 39.8 % for #1027 to 60.2 % / 85.3 % for #998) |
| One `src/` module alone (all 462): kind | 462 `FULL (closure)` |
| One `src/` module alone: direct set, median share of test files / CPU seconds | 0.7 % / 0.8 % (90th percentile 2.4 % / 5.9 %; no module has an empty direct set) |
| The 7 recorded CI failures against the direct set | #1050 (3), #990, #989 are `closure`: all 5 failures are in the direct set. #999 and #1064 are `harness` (full local run): #999's failure is in the direct set too; #1064's (`test_perf_marker_guard.py`) is not, and the harness run covers it |

**The guard set's cost.** 350 CPU seconds on CI. The slowest files: `test_settings_chokepoint.py`
38.9 s, `test_retracted_figures.py` 37.4 s, `test_status_literals_are_translated.py` 33.6 s,
`test_quick3d_boundary.py` 32.3 s, `test_scene3d_base_stacking.py` 31.9 s (its three scans),
`test_i18n.py` 25.2 s. Each walked and parsed the tree for itself; #1055 added one shared,
cached source index (the addendum below has the measured reduction).

**The replay gives no evidence of recall.** All five branches with a failed `Test` run (#1064,
#1050, #999, #990, #989) are `FULL`, and a `FULL` selection contains every test. Taken without
the `FULL` answers, the union of the per-file selections of each of those pull requests still
contains all seven failed tests (one of them, in `test_perf_marker_guard.py`, is a guard), but
the two pull requests that are not `FULL` had no CI failure to test against. Recall is measured
when a failure outside the selection appears; then the rule is to add a selection rule.

The same tool, asked about each one of the 462 `src/` modules alone: all 462 are `FULL`. Two
conservative rules each force it: `tests/conftest.py`'s import closure (it imports
`GardenPlannerApp`, which imports almost all of `src/`), and computed imports with no literal
prefix in the harness (`test_array_tools.py`, `test_tool_display_names.py`,
`workspace_gate_hook.py`). Before those two rules the median module selected 90.8 % of the test
files and 95.8 % of the CPU seconds: a test that imports one widget runs
`ui/widgets/__init__.py`, which imports the minimap, which imports the canvas view, which
imports every tool, and 96 test files build `GardenPlannerApp`. A translation catalog selects
every test file: the folder name `translations` is named by modules that most tests reach.

**Consequences**:

- The median CPU share is above #1054's stop threshold of 60 %: the import graph is too coarse
  to shorten a typical local run by itself. Every change under `src/` is `FULL (closure)`, and
  the direct set is what runs locally: 0.7 % of the CPU seconds for one module (median), 70 %
  for a typical feature pull request. The rule changes where it helps: CI is the gate, a documents change runs
  the guard set and the tests that name or reach the file (#1047: 20 % of the CPU), a small
  test or script change runs little (#1067: 2 %), and a workflow or action change is
  `FULL (harness)`: the full suite runs locally.
- A failure outside the selection is found on CI and not on the developer machine: a test
  missed locally is caught by CI's full run, and the selection errs toward `FULL`. When one
  appears, the fix is a new rule in `scripts/affected_tests.py` with its unit test.
- Not seen: a file read by a path built at run time from parts the tool cannot read (a data
  file beside a test that uses `__file__` is selected; other computed paths are not), and a
  dynamic import in product code. The guard set and CI cover them. The text rules (6, 7, a
  file named by its file name) can over-select a short name.
- Beyond the issue's table: a data file under `tests/` or `scripts/` (`tests/data/issue_registry.json`,
  `scripts/i18n_bindings.json`) uses rule 6's text search instead of rule 8's `FULL`; rule 6
  takes the file's name and its folder's name together (a loader that builds the path at run
  time names only the folder); `installer/*.py` files are graph nodes and select like scripts;
  and a rule-7 file selects the tests that name it (`test_gate_commands.py` pins `ci.yml`).
- Tests: `tests/unit/test_affected_tests.py` (each rule, each import form, the conftest cases,
  the output and the rule text in every home), `tests/unit/test_guard_marker.py` (the marker and
  its controls). Cross-refs: ADR-058, §8.10.4, #1051, #1055 (a shared source index for the guard
  tests).

## ADR-085 addendum: one shared, cached source index for the guard tests (#1055, 29 November 2026)

**Context**: the guard set (1 339 tests in 97 files when #1054 merged) cost 257 s at `-n 0` on the
developer machine. Most of it was the same work done again: each guard file walked, read and
parsed `src/` (489 files), `tests/` (815) or `scripts/` (131) for itself, and some did it in every
test (`_status_arguments()` five times, `_scan()` over 1 435 files three times).

**Decision**: `tests/source_index.py` lists, reads and parses each repository file once per
process and every caller shares the object (§8.10.4). A guard that asks several tests one
question keeps its answer for the process. The marker scan counts any call into the index as a
walk, and computes its helper table once (its fixed point no longer re-walks every definition on
each pass; old and new scans give identical results on the base tree). No guard changes what it
checks: each converted guard failed on a planted violation (the pull request lists them), and the
test IDs are unchanged (one new control test and the new `test_source_index.py`).

**Rejected**: dropping the trees at the end of each test module. Measured: the highest worker's
peak was 1.54 GB with the drop and 1.57 GB without it, and the four largest workers summed to
5.24 GB with it and 5.92 GB without it (against a 4.04 GB base before the index), because one
module (`test_settings_chokepoint.py` parses `src/`, `tests/` and `scripts/`) reaches the peak
alone, while the cross-module reparse cost about 30 s at `-n 0` on the changed files. The cost
at `-n auto` was not measured; extrapolated at about 0.45 GB per worker it is about 9 GB at 20
workers. Also rejected, as the issue
said: a cache on disk, and `xdist_group` (ADR-058).

**Measurements** (developer machine, a GPU job running beside them; before and after interleaved,
medians of 3):

| Run | Before | After |
|---|---|---|
| The nine files named in #1055, `-n 0`, summed per-file seconds | 100.7 s | 46.4 s (-54 %) |
| The 15 changed guard files, `-n 0`, wall | 161 s | 86 s (-47 %) |
| Guard set, `-n 0`, wall | 257 s | 175 s (-32 %), with 50 more guard tests |
| Guard set, `-n 4`, wall / summed test seconds | 94 s / 306 s | 85 s / 238 s (-10 % / -22 %) |
| Peak working set of the four largest workers, `-n 4` | 1.13, 1.02, 0.98, 0.91 GB | 1.57, 1.47, 1.45, 1.43 GB |

The two largest remaining costs of the nine files are child processes and a script, out of scope
here: `test_retracted_figures.py` runs a measuring harness (15 s), and `test_i18n.py` runs
`scripts/check_translations.check` (10 s).

**Consequences**: a worker that runs the widest guards holds about 0.45 GB more until it exits
(the four largest workers: 5.92 GB against 4.04 GB, 1.88 GB more in all). A guard reads shared trees and must not change
them; nothing enforces that but review. A planted file goes through `tree_or_parse` / `text_or_read`
and never enters the cache.

## ADR-085 addendum: per-test coverage map support and measurements (#1109)

`scripts/affected_tests.py` now supports `--build-coverage-map <db> [--output <json>]`
(building a compact `{source_rel: [test_file_rel, ...]}` map from a `--cov-context=test`
`.coverage` SQLite database via stdlib `sqlite3`) and `--coverage-map <path>` (loading
either the compact JSON map or a raw `.coverage` SQLite DB and unioning its live test files
into both `selected` and `direct` alongside the static import graph — never replacing the
static graph, so newly added tests are never missed and deleted test files are ignored).

**Measurements** (developer machine, 2026-12-03, 3 unit test files / 95 tests:
`test_site_measure.py`, `test_alignment.py`, `test_agent_history.py`, with `-o addopts=`):

- Plain `--cov --cov-branch`: 2.91 s, SQLite DB 1.34 MB (1,335,296 bytes).
- With `--cov-context=test`: 3.45 s (+18.6 % wall time), SQLite DB 1.92 MB (+43.9 %).
- Compact JSON map (`--build-coverage-map`): 43.4 KB (43,430 bytes, 44x smaller than the DB),
  mapping 367 executed source files.
- **Measured `pytest-cov` / `xdist` trap:** with `addopts = "-n auto ..."` active in
  `pyproject.toml`, passing `-n 0 --cov-context=test` still left the `context` table with
  only `''`; clearing `addopts` (`-o addopts=`) recorded all per-test contexts. Because of
  the ~19 % runtime cost and the `xdist` interaction, CI's existing `coverage` job is left
  unchanged until the owner decides whether to add a dedicated master-only map job.

## ADR-085 addendum: the coverage-map trial's job and replay (#1109, 2026-12-13)

The owner approved a time-limited trial on 2026-12-10: publish the compact per-test map,
union it with the static graph, and replay the last 30 merged pull requests before deciding
whether the map job becomes permanent.

- **The job is separate and not required.** `.github/workflows/coverage-map.yml` runs on
  master weekly and on demand. It runs the default suite serially with
  `-o addopts= -n 0 --cov-context=test` (contexts do not reach the database under xdist),
  builds the compact JSON with `scripts/affected_tests.py --build-coverage-map`, and uploads
  `coverage-map.json` plus `coverage-map-stats.json` (wall time, database bytes, map bytes,
  files mapped) for 90 days. The regular coverage jobs are unchanged, so no pull request pays
  for the trial.
- **The client fetches it, never replaces the graph.** `scripts/affected_tests.py
  --fetch-coverage-map` downloads the newest successful artifact through `gh run download`,
  caches it under `.cache/coverage-map/`, and falls back to the static graph when `gh`, the
  network or a successful run is absent. `--coverage-map` still takes an explicit file.
- **The replay is read-only.** `scripts/measure_coverage_map_selection.py` asks `gh` for the
  last N merged PRs and their changed files, runs both selections locally and reports the
  selected share and the test files the map adds. A union cannot lose a test the static graph
  selects, so recall relative to the graph is structurally non-decreasing; what the trial
  measures is the extra selection and the CI cost.
- **Results so far.** The 2026-12-03 sample (3 unit files, 95 tests) measured +18.6 % wall
  time for contexts (2.91 s to 3.45 s), a 43.9 % larger database (1.34 MB to 1.92 MB) and a
  43.4 KB compact map covering 367 source files (44x smaller than the database). The first
  full-suite map and its absolute cost come from this job's first run (master or dispatch);
  the replay script then reports the selected share and the test files the map adds against
  the last 30 merged PRs. Because the selection is a union, it cannot lose a test the static
  graph selects: the trial is a cost decision, not a recall one.
- **Decision.** Adoption is the owner's call on the results; until then the map is a trial
  artifact and the static graph remains the selection of record. The job is not a required
  check and does not join the pull-request path.

## Addendum — draft timing (ADR-094)

The draft hosts the entire review history. Keep the existing local gates before each push. Review runs alongside CI. Both must succeed before readiness.

## Addendum 2027-01-02 — scoped test selection for review-tooling changes (#1352, D3)

**Status:** Accepted for implementation; owner acceptance pending.

Review-tooling-only changes (files matching `scripts/review_*.py`,
`scripts/ci_timing_followup.py`, `scripts/ci_flake_rerun.py`, their tests under
`tests/unit/test_review_*.py` / `tests/integration/test_review_*.py` /
`tests/unit/test_ci_*.py`, and the review skill files under
`.agents/skills/ogp-review-learning/` and `.claude/skills/ogp-review-learning/`)
map to a targeted subset — the review tests plus the guard set — instead of
FULL. `scripts/ci_change_scope.py` emits `scope=review` for such pull requests;
`scripts/affected_tests.py` selects the review test files when every changed
file is review-tooling-only. Fail-closed default preserved: any non-review file,
an empty list, a push, or any error yields FULL. A conftest-loaded file
(`tests/slow_test_warning.py`, `scripts/ci_change_scope.py` itself) still
triggers FULL (harness) — the scoping applies only when every changed file
matches the review-tooling patterns.
