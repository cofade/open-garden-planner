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
   > then the two commands it prints. Also run `ruff check src/ tests/ scripts/`,
   > `bandit -r src/ --severity-level high` and, after a change of a user-visible string, the
   > translation gate. Then push and open the draft pull request. CI runs the full suite, the
   > perf set and the coverage floors. A pull request is not ready while a required check is red
   > or has not reported. When the tool prints `FULL`, run `pytest tests/ -v` before the push. A
   > change that is visible in 3D also needs the render tier on a GPU.

3. **`scripts/affected_tests.py` selects by the import graph.** Eight rules (its module
   docstring) map each changed file to test files; the selection is the union. A test file's
   closure follows every `import` at any depth, a `from package import name` to the package and
   the module, relative imports, each parent package's `__init__.py` (Python runs it), string
   constants that name a first-party module (`monkeypatch.setattr("open_garden_planner.x.y", ...)`),
   a script or installer module named by its file name (a subprocess), and the non-autouse
   conftest fixtures the file requests by name. A module that a `conftest.py` imports itself
   selects every test under that conftest. When a rule cannot decide (a lock or conftest change,
   a deleted module, a file no rule knows, a `src/` module no test reaches) the answer is `FULL`;
   a change under `src/` never selects nothing. The tool adds no dependency.
4. **The `guard` marker.** A guard test reads the repository's files and checks a rule; it runs
   no product code. The 41 files that walk the repository (`rglob`, `os.walk`, `git ls-files`)
   carry the marker: three on the module (`pytestmark`), the others on the walking tests
   themselves, because most of these files are product test files with one or two repository
   scans in them (`test_scene3d_base_stacking.py`: 3 of 55 tests). A module-level marker there
   would put their product tests into the guard set. `tests/unit/test_guard_marker.py` follows
   each walk through the module's helpers, fixtures and module-level names and fails for a
   walking test without the marker; eight files that walk only a `tmp_path` tree are in its
   exact `NOT_A_GUARD` dictionary.

**Measurement: the replay of the last 30 merged pull requests** (#984 to #1069, each against
its own merge commit's tree, durations from the `test-durations-linux` artifact of master run
46266947882, 3 773 CPU seconds over 760 test files):

| Measure | Value |
|---|---|
| Guard set: number of files, number of tests | 41 files, 290 tests (`-m "guard and not perf"`) |
| Guard set: median wall time, `-n auto` / `-n 0` | 42.9 s / 129.9 s (pytest's own time, three runs each on the dev box: 41.7, 42.9, 43.7 / 128.8, 129.9, 131.9) |
| Replay, 30 pull requests: number with `FULL` | 25 |
| Replay: median share of test files selected | 100 % (the 5 not `FULL`: 92.7 %; 13 of the 30 are version syncs, `FULL` by rule 1) |
| Replay: median share of CPU seconds selected | 100 % (the 5 not `FULL`: 95.8 %) |
| Replay: failed tests on CI / of these in the selection or the guard set | 7 failures (6 tests) in 7 failed `Test` runs on 5 branches / 7 (6 in the selection, 1 in the guard set) |

| Pull request | Changed files | `FULL` | Test files | CPU |
|---|---|---|---|---|
| #1067 | 2 | no | 0.4 % | 1.2 % |
| #1047 | 134 (documents) | no | 2.7 % | 4.1 % |
| #1027, #1024 | 38 each | no | 92.7 % | 95.8 % |
| #1016 | 50 | no | 92.9 % | 95.8 % |
| 13 version syncs | 9 to 12 | yes: `pyproject.toml`, `uv.lock` | 100 % | 100 % |
| #1050, #1021, #1000, #998, #994, #990, #989, #985 | 36 to 240 | yes: the selection is every test file | 100 % | 100 % |
| #1065, #1048 | 30, 92 | yes: `.gitattributes`, `.gitignore` (rule 8) | 100 % | 100 % |
| #1064, #1030 | 22, 160 | yes: a deleted module | 100 % | 100 % |

The same tool, asked about each one of the 462 `src/` modules alone: the median module selects
90.8 % of the test files and 95.8 % of the CPU seconds; the 10th percentile still selects 49 %
of the CPU seconds; 306 modules select more than 60 %. The cause is structural: a test that
imports one widget runs `ui/widgets/__init__.py`, which imports the minimap, which imports the
canvas view, which imports every tool; and 96 test files build `GardenPlannerApp`, which
imports almost all of `src/`.

**Consequences**:

- The median CPU share is above #1054's stop threshold of 60 %: the import graph is too coarse
  to shorten a typical local run. The rule still holds - CI is the gate, a documents or
  workflow change runs the guard set and the few tests that name the file (#1047: 4 % of the
  CPU), and a small script or test change runs little (#1067: 1 %). The next option, a map from
  source lines to tests that CI builds with `--cov-context=test`, is proposed on #1054 and not
  built here.
- A failure outside the selection is found on CI and not on the developer machine. The replay
  found none: every failed `Test` test of the 30 branches was in the selection or the guard set.
  When one appears, the fix is a new rule in `scripts/affected_tests.py` with its unit test.
- Cut, stated: what a conftest-imported module imports in turn counts only for the tests whose
  own closure reaches it (`tests/conftest.py` imports `GardenPlannerApp` in a session autouse
  fixture; taking its closure would make every change `FULL`). Dynamic imports by computed
  name, and files read by a path built at run time, are not seen; the guard set and CI cover them.
- Beyond the issue's table, a data file under `tests/` or `scripts/` (`tests/data/issue_registry.json`,
  `scripts/i18n_bindings.json`) uses rule 6's text search instead of rule 8's `FULL`, `installer/`
  `.py` files are graph nodes like scripts, and a rule-7 file selects the tests that name it
  (`test_gate_commands.py` pins `ci.yml`).
- Tests: `tests/unit/test_affected_tests.py` (each rule, each import form, the conftest cases,
  the output and the rule text), `tests/unit/test_guard_marker.py` (the marker and its control).
  Cross-refs: ADR-058, §8.10.4, #1051, #1055 (a shared source index for the guard tests).
