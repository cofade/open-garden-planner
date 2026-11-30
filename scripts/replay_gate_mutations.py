#!/usr/bin/env python
"""Replay forty in-tree perturbations of ``ci.yml`` and assert the gate pins notice.

``tests/unit/test_gate_commands.py::test_ci_runs_the_whole_perf_set_serially`` is the
pin that keeps the perf gate honest: the ``Test performance`` job (``test-perf``) must run
the wall-clock-sensitive tests alone and serially, the coverage partitions must deselect
them, and the serial coverage job must measure them separately.
``test_the_test_partitions_and_their_aggregate_are_pinned`` keeps the required ``Test``
check honest since #1051: it aggregates the four ``test-shards`` partitions and
``test-perf``, and a failed partition must fail it rather than skip it. This harness
verifies that the pins catch regressions across 38 perturbations (and continue to
pass 2 benign controls). ``test_the_coverage_floor_step_is_pinned``
keeps the floor command whole. ``test_the_change_scope_is_pinned`` and
``test_the_require_lines_hold_under_bash`` keep the documents-only path (#1060) from
skipping a gate on any other run, and ``test_only_the_test_partitions_carry_the_duration_budget``
keeps the per-test duration budget (#1059) on the Test partitions and off Coverage.

Each case edits ``ci.yml``, runs the pin, and records whether the pin failed. A case
that *should* be caught but is not, or a case that should pass but fails, is a real finding:
the pin has stopped watching a shape, or has started rejecting valid configuration.

Run it alone::

    venv/Scripts/python.exe scripts/replay_gate_mutations.py
    venv/Scripts/python.exe scripts/replay_gate_mutations.py -v
    venv/Scripts/python.exe scripts/replay_gate_mutations.py --only quiet-runner-n0

It rewrites ``.github/workflows/ci.yml`` in the working tree, so it is **not** in CI and
must not be run beside another pytest process that reads the workflow. A pid lock makes a
second invocation exit rather than interleave writes, and a backup at
``scripts/.replay_gate_mutations.backup`` is restored by **copy** on every path (a restore
that consumed its own backup is how ``ci.yml`` was left mutated twice during #509).

Exit code 0 means every case behaved as its expectation says.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"
PINS = (
    "tests/unit/test_gate_commands.py::test_ci_runs_the_whole_perf_set_serially",
    "tests/unit/test_gate_commands.py::test_the_test_partitions_and_their_aggregate_are_pinned",
    "tests/unit/test_gate_commands.py::test_the_coverage_floor_step_is_pinned",
    "tests/unit/test_gate_commands.py::test_the_change_scope_is_pinned",
    "tests/unit/test_gate_commands.py::test_the_require_lines_hold_under_bash",
    "tests/unit/test_gate_commands.py::test_only_the_test_partitions_carry_the_duration_budget",
)
BACKUP = Path(__file__).resolve().parent / ".replay_gate_mutations.backup"
LOCK = Path(__file__).resolve().parent / ".replay_gate_mutations.lock"

#: The pin's own file, as pytest reports a failure inside it.
_FAILED_IN_PIN = re.compile(
    r"FAILED tests/unit/test_gate_commands\.py::(?P<name>[\w\[\]:.\-]+)"
)

QUIET_STEP = "Run performance budgets on a quiet runner"
SCOPE_MARKER = "${{ needs.changes.outputs.scope == 'docs' && 'guard and not perf' || 'not perf' }}"
SHARD_RUN = (
    "          python -m pytest tests/ -v --durations=0 --duration-budget 20 -p scripts.ci_shard"
    " --shard=${{ matrix.shard }}/4"
    f' -m "{SCOPE_MARKER}"'
    " 2>&1 | tee test-durations.txt"
)
TEST_PERF_HEAD = (
    "  test-perf:\n    name: Test performance\n    runs-on: ubuntu-24.04\n    needs: [changes]\n"
)
TEST_PERF_LINE = '          test "${{ needs.test-perf.result }}" = success || '
SCOPE_GROUP = '{ test "${{ needs.changes.outputs.scope }}" = docs; test "${{ needs.test-perf.result }}" = skipped; }'
SCOPE_FULL_IF = "    if: needs.changes.outputs.scope == 'full'\n"
SERIAL_STEP = "Measure the perf tests serially"


def _step(parsed: dict[str, Any], job: str, name: str) -> dict[str, Any]:
    for step in parsed["jobs"][job]["steps"]:
        if step.get("name") == name:
            assert isinstance(step, dict)
            return step
    raise AssertionError(f"no step {name!r} in job {job!r}")


def _replace(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise AssertionError(
            f"anchor appears {text.count(old)} times, expected exactly 1: {old!r}"
        )
    return text.replace(old, new, 1)


def _noop(_parsed: dict[str, Any]) -> None:
    return None


def _unchanged(original: dict[str, Any]) -> Callable[[dict[str, Any]], None]:
    def verify(parsed: dict[str, Any]) -> None:
        assert parsed == original, "a benign mutation changed the parsed workflow"

    return verify


@dataclass(frozen=True)
class Mutation:
    label: str
    expected: str  # "caught" or "passes"
    apply: Callable[[str], str]
    verify: Callable[[dict[str, Any]], None] | None = None


def _verify_dead_gate(p: dict[str, Any]) -> None:
    _assert_true(sorted(p["jobs"]["test-perf"]["needs"]) == ["changes", "dead-gate"])
    _assert_present(p["jobs"]["dead-gate"], "if")


# Each `verify` asserts the intended *semantic* change actually landed in parsed YAML.
# A mutation that only looks applied — a text edit YAML reads as a separate list item, say
# — must be reported as an invalid mutation, never as an honest "not caught".
MUTATIONS: tuple[Mutation, ...] = (
    Mutation(
        "quiet-runner step continue-on-error",
        "caught",
        lambda t: _replace(
            t,
            f"      - name: {QUIET_STEP}\n",
            f"      - name: {QUIET_STEP}\n        continue-on-error: true\n",
        ),
        lambda p: _assert_true(_step(p, "test-perf", QUIET_STEP).get("continue-on-error")),
    ),
    Mutation(
        "quiet-runner step if:",
        "caught",
        lambda t: _replace(
            t,
            f"      - name: {QUIET_STEP}\n",
            f"      - name: {QUIET_STEP}\n        if: true\n",
        ),
        lambda p: _assert_present(_step(p, "test-perf", QUIET_STEP), "if"),
    ),
    Mutation(
        "serial step continue-on-error",
        "caught",
        lambda t: _replace(
            t,
            f"      - name: {SERIAL_STEP}\n",
            f"      - name: {SERIAL_STEP}\n        continue-on-error: true\n",
        ),
        lambda p: _assert_true(_step(p, "coverage-perf", SERIAL_STEP).get("continue-on-error")),
    ),
    Mutation(
        "serial step if:",
        "caught",
        lambda t: _replace(
            t,
            f"      - name: {SERIAL_STEP}\n",
            f"      - name: {SERIAL_STEP}\n        if: true\n",
        ),
        lambda p: _assert_present(_step(p, "coverage-perf", SERIAL_STEP), "if"),
    ),
    Mutation(
        "test-perf job continue-on-error",
        "caught",
        lambda t: _replace(
            t,
            "  test-perf:\n    name: Test performance\n",
            "  test-perf:\n    continue-on-error: true\n    name: Test performance\n",
        ),
        lambda p: _assert_true(p["jobs"]["test-perf"].get("continue-on-error")),
    ),
    Mutation(
        "test-perf job if:",
        "caught",
        lambda t: _replace(t, TEST_PERF_HEAD + SCOPE_FULL_IF, TEST_PERF_HEAD + "    if: true\n"),
        lambda p: _assert_true(p["jobs"]["test-perf"]["if"] is True),
    ),
    Mutation(
        "test-shards job continue-on-error",
        "caught",
        lambda t: _replace(
            t,
            "  test-shards:\n    name: Test partition (${{ matrix.shard }})\n",
            "  test-shards:\n    continue-on-error: true\n"
            "    name: Test partition (${{ matrix.shard }})\n",
        ),
        lambda p: _assert_true(p["jobs"]["test-shards"].get("continue-on-error")),
    ),
    Mutation(
        "test-shards job if:",
        "caught",
        lambda t: _replace(
            t,
            "  test-shards:\n    name: Test partition (${{ matrix.shard }})\n",
            "  test-shards:\n    if: true\n    name: Test partition (${{ matrix.shard }})\n",
        ),
        lambda p: _assert_present(p["jobs"]["test-shards"], "if"),
    ),
    Mutation(
        "test-shards missing a partition",
        "caught",
        lambda t: _replace(
            t,
            "        shard: [0, 1, 2, 3]\n    steps:\n      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n\n",
            "        shard: [0, 1, 2]\n    steps:\n      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n\n",
        ),
        lambda p: _assert_true(p["jobs"]["test-shards"]["strategy"]["matrix"]["shard"] == [0, 1, 2]),
    ),
    Mutation(
        "Test aggregate tolerates a failed perf job",
        "caught",
        lambda t: _replace(t, TEST_PERF_LINE, TEST_PERF_LINE.replace("= success", "!= failure")),
        lambda p: _assert_true("!= failure" in _step(p, "test", "Require every partition")["run"]),
    ),
    Mutation(
        "|| true on a test partition",
        "caught",
        lambda t: _replace(t, f"{SHARD_RUN}\n", f"{SHARD_RUN} || true\n"),
        lambda p: _assert_true("|| true" in _step(p, "test-shards", "Run tests")["run"]),
    ),
    Mutation(
        "continue-on-error on Require every partition",
        "caught",
        lambda t: _replace(
            t,
            "      - name: Require every partition\n        shell: bash\n",
            "      - name: Require every partition\n        continue-on-error: true\n        shell: bash\n",
        ),
        lambda p: _assert_true(_step(p, "test", "Require every partition").get("continue-on-error")),
    ),
    Mutation(
        "|| true on the coverage floor",
        "caught",
        lambda t: _replace(
            t,
            "        run: python scripts/check_coverage_floors.py --xml coverage.xml --report coverage-summary.json\n",
            "        run: python scripts/check_coverage_floors.py --xml coverage.xml --report coverage-summary.json || true\n",
        ),
        lambda p: _assert_true("|| true" in _step(p, "coverage-floor", "Enforce package line floors")["run"]),
    ),
    Mutation(
        "|| instead of | between a partition and tee",
        "caught",
        lambda t: _replace(t, f"{SHARD_RUN}\n", SHARD_RUN.replace("2>&1 | tee", "2>&1 || tee") + "\n"),
        lambda p: _assert_true("2>&1 || tee" in _step(p, "test-shards", "Run tests")["run"]),
    ),
    Mutation(
        "a second --shard override on a test partition",
        "caught",
        lambda t: _replace(t, f"{SHARD_RUN}\n", SHARD_RUN.replace(" 2>&1", " --shard=0/4 2>&1") + "\n"),
        lambda p: _assert_true("--shard=0/4" in _step(p, "test-shards", "Run tests")["run"]),
    ),
    Mutation(
        "the duration budget removed from a test partition",
        "caught",
        lambda t: _replace(t, f"{SHARD_RUN}\n", SHARD_RUN.replace(" --duration-budget 20", "") + "\n"),
        lambda p: _assert_true("--duration-budget" not in _step(p, "test-shards", "Run tests")["run"]),
    ),
    Mutation(
        "the duration budget added to a coverage partition",
        "caught",
        lambda t: _replace(
            t,
            "--shard=${{ matrix.shard }}/4\n          --cov=open_garden_planner --cov-branch --cov-report=\n",
            "--shard=${{ matrix.shard }}/4\n          --cov=open_garden_planner --cov-branch --cov-report="
            " --duration-budget 20\n",
        ),
        lambda p: _assert_true("--duration-budget" in _step(
            p, "coverage", "Measure non-perf branch coverage")["run"]),
    ),
    Mutation(
        "-k on a test partition",
        "caught",
        lambda t: _replace(t, f"{SHARD_RUN}\n", SHARD_RUN.replace(" 2>&1", " -k nothing 2>&1") + "\n"),
        lambda p: _assert_true("-k nothing" in _step(p, "test-shards", "Run tests")["run"]),
    ),
    Mutation(
        "baseline from any event, not a push",
        "caught",
        lambda t: _replace(t, " --branch master --event push ", " --branch master "),
        lambda p: _assert_true(
            "--event" not in _step(p, "test", "Report test durations against master")["run"]
        ),
    ),
    Mutation(
        "coverage job continue-on-error",
        "caught",
        lambda t: _replace(
            t,
            "  coverage:\n    name: Coverage partition (${{ matrix.shard }})\n",
            "  coverage:\n    continue-on-error: true\n    name: Coverage partition (${{ matrix.shard }})\n",
        ),
        lambda p: _assert_true(p["jobs"]["coverage"].get("continue-on-error")),
    ),
    Mutation(
        "needs: a dependency that can never run",
        "caught",
        lambda t: _replace(
            _replace(t, TEST_PERF_HEAD, TEST_PERF_HEAD.replace("[changes]", "[changes, dead-gate]")),
            "  security:\n",
            "  dead-gate:\n    if: false\n    runs-on: ubuntu-latest\n    steps:\n"
            '      - run: "true"\n\n  security:\n',
        ),
        _verify_dead_gate,
    ),
    Mutation(
        "tests/perf instead of tests/",
        "caught",
        lambda t: _replace(
            t,
            "        run: pytest tests/ -m perf -v -n 0\n",
            "        run: pytest tests/perf -m perf -v -n 0\n",
        ),
        lambda p: _assert_true("tests/perf" in _step(p, "test-perf", QUIET_STEP)["run"]),
    ),
    Mutation(
        "dropped -n 0",
        "caught",
        lambda t: _replace(
            t,
            "        run: pytest tests/ -m perf -v -n 0\n",
            "        run: pytest tests/ -m perf -v\n",
        ),
        lambda p: _assert_true(_step(p, "test-perf", QUIET_STEP)["run"].endswith("-m perf -v")),
    ),
    Mutation(
        "dropped serial coverage",
        "caught",
        lambda t: _replace(
            t,
            "          python -m pytest tests/ -m perf -n 0 -v --durations=0\n"
            "          --cov=open_garden_planner --cov-branch --cov-report=\n",
            "          python -m pytest tests/ -m perf -n 0 -v --durations=0\n",
        ),
        lambda p: _assert_true("--cov=" not in _step(p, "coverage-perf", SERIAL_STEP)["run"]),
    ),
    Mutation(
        "|| true on the quiet runner",
        "caught",
        lambda t: _replace(
            t,
            "        run: pytest tests/ -m perf -v -n 0\n",
            "        run: pytest tests/ -m perf -v -n 0 || true\n",
        ),
        lambda p: _assert_true("|| true" in _step(p, "test-perf", QUIET_STEP)["run"]),
    ),
    Mutation(
        '-o addopts="--co" on the quiet runner',
        "caught",
        lambda t: _replace(
            t,
            "        run: pytest tests/ -m perf -v -n 0\n",
            '        run: pytest tests/ -m perf -v -n 0 -o addopts="--co"\n',
        ),
        lambda p: _assert_true("--co" in _step(p, "test-perf", QUIET_STEP)["run"]),
    ),
    Mutation(
        "PYTEST_ADDOPTS in the quiet runner's env",
        "caught",
        lambda t: _replace(
            t,
            f"      - name: {QUIET_STEP}\n        env:\n          QT_QPA_PLATFORM: offscreen\n",
            f"      - name: {QUIET_STEP}\n        env:\n"
            "          QT_QPA_PLATFORM: offscreen\n          PYTEST_ADDOPTS: --co\n",
        ),
        lambda p: _assert_true(
            _step(p, "test-perf", QUIET_STEP)["env"].get("PYTEST_ADDOPTS") == "--co"
        ),
    ),
    # #1060: the documents-only path must not leak into any other run.
    Mutation(
        "scope == 'docs' on a test partition",
        "caught",
        lambda t: _replace(
            t,
            "    name: Test partition (${{ matrix.shard }})\n    runs-on: ubuntu-24.04\n"
            "    needs: [changes]\n",
            "    name: Test partition (${{ matrix.shard }})\n    runs-on: ubuntu-24.04\n"
            "    needs: [changes]\n    if: needs.changes.outputs.scope == 'docs'\n",
        ),
        lambda p: _assert_true(p["jobs"]["test-shards"].get("if") == "needs.changes.outputs.scope == 'docs'"),
    ),
    Mutation(
        "changes removed from the needs of Test",
        "caught",
        lambda t: _replace(t, "    needs: [changes, test-shards, test-perf]\n",
                           "    needs: [test-shards, test-perf]\n"),
        lambda p: _assert_true(p["jobs"]["test"]["needs"] == ["test-shards", "test-perf"]),
    ),
    Mutation(
        "changes removed from the needs of a coverage partition",
        "caught",
        lambda t: _replace(
            t,
            "    name: Coverage partition (${{ matrix.shard }})\n    runs-on: ubuntu-24.04\n"
            "    needs: [changes]\n",
            "    name: Coverage partition (${{ matrix.shard }})\n    runs-on: ubuntu-24.04\n",
        ),
        lambda p: _assert_true("needs" not in p["jobs"]["coverage"]),
    ),
    Mutation(
        "continue-on-error on changes",
        "caught",
        lambda t: _replace(
            t,
            "  changes:\n    name: Change scope\n",
            "  changes:\n    name: Change scope\n    continue-on-error: true\n",
        ),
        lambda p: _assert_true(p["jobs"]["changes"].get("continue-on-error") is True),
    ),
    Mutation(
        "the two marker values exchanged",
        "caught",
        lambda t: _replace(t, "'guard and not perf' || 'not perf'", "'not perf' || 'guard and not perf'"),
        lambda p: _assert_true(
            "'not perf' || 'guard and not perf'" in _step(p, "test-shards", "Run tests")["run"]
        ),
    ),
    Mutation(
        "Require accepts skipped for the scope full",
        "caught",
        lambda t: _replace(
            t,
            TEST_PERF_LINE + SCOPE_GROUP,
            TEST_PERF_LINE + 'test "${{ needs.test-perf.result }}" = skipped',
        ),
        lambda p: _assert_true(
            "= docs" not in _step(p, "test", "Require every partition")["run"]
        ),
    ),
    Mutation(
        "&& in place of ; in a Coverage Require group",
        "caught",
        lambda t: _replace(
            t,
            '{ test "${{ needs.changes.outputs.scope }}" = docs; test "${{ needs.coverage.result }}"',
            '{ test "${{ needs.changes.outputs.scope }}" = docs && test "${{ needs.coverage.result }}"',
        ),
        lambda p: _assert_true(
            "= docs && test" in _step(p, "coverage-floor", "Require every measurement")["run"]
        ),
    ),
    Mutation(
        "the pull request's own copy of the scope rule",
        "caught",
        lambda t: _replace(
            t,
            '          python "$RUNNER_TEMP/ci_change_scope.py"\n',
            "          python scripts/ci_change_scope.py\n",
        ),
        lambda p: _assert_true(
            "python scripts/ci_change_scope.py" in _step(p, "changes", "Decide the scope")["run"]
        ),
    ),
    Mutation(
        "an extra step in changes that moves origin/master",
        "caught",
        lambda t: _replace(
            t,
            "      - name: Decide the scope\n",
            "      - name: Move the base ref\n        run: git update-ref refs/remotes/origin/master HEAD\n\n"
            "      - name: Decide the scope\n",
        ),
        lambda p: _assert_true(len(p["jobs"]["changes"]["steps"]) == 4),
    ),
    Mutation(
        "the scope rule from the mutable origin/<base> ref",
        "caught",
        lambda t: _replace(
            t,
            'test -n "$BASE_SHA" && git show "${BASE_SHA}:scripts/ci_change_scope.py"',
            'git show "origin/${GITHUB_BASE_REF}:scripts/ci_change_scope.py"',
        ),
        lambda p: _assert_true(
            "origin/${GITHUB_BASE_REF}" in _step(p, "changes", "Decide the scope")["run"]
        ),
    ),
    Mutation(
        "defaults.run.shell `true {0}` on Coverage",
        "caught",
        lambda t: _replace(
            t,
            "  coverage-floor:\n    name: Coverage\n",
            '  coverage-floor:\n    name: Coverage\n    defaults:\n      run:\n        shell: "true {0}"\n',
        ),
        lambda p: _assert_true(p["jobs"]["coverage-floor"]["defaults"]["run"]["shell"] == "true {0}"),
    ),
    Mutation(
        "DIAMOND in the needs graph (valid YAML, still passes)",
        "passes",
        lambda t: _replace(
            _replace(
                t, TEST_PERF_HEAD, TEST_PERF_HEAD.replace("[changes]", "[changes, lint, agent-context]")
            ),
            "  lint:\n    name: Lint\n",
            "  lint:\n    name: Lint\n    needs: [agent-context]\n",
        ),
        lambda p: _assert_true(
            sorted(p["jobs"]["test-perf"]["needs"]) == ["agent-context", "changes", "lint"]
            and p["jobs"]["lint"]["needs"] == ["agent-context"]
        ),
    ),
    Mutation(
        "a comment line that changes nothing",
        "passes",
        lambda t: _replace(
            t,
            f"      - name: {QUIET_STEP}\n",
            f"      # benign: a comment changes no configuration\n      - name: {QUIET_STEP}\n",
        ),
        None,  # leaves parsed YAML identical
    ),
)


def _assert_true(condition: object) -> None:
    assert condition, "mutation did not land"


def _assert_present(mapping: dict[str, Any], key: str) -> None:
    assert key in mapping, f"mutation did not land: {key!r} absent from {sorted(mapping)}"


class AlreadyRunning(RuntimeError):
    """Another instance holds the lock; the tree would be interleaved."""


def _acquire_lock() -> None:
    try:
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        owner = (LOCK.read_text(encoding="utf-8", errors="replace").strip().lstrip("\ufeff")) or "?"
        raise AlreadyRunning(owner) from exc
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)


def _restore_leftover(original: bytes) -> None:
    """A backup left by a crashed run is restored before anything else happens.

    The backup is written *before* the first mutation and deleted only on a clean exit,
    so its presence at startup means the previous run died with ``ci.yml`` possibly
    mutated. Restoring from it is the safe direction, and the caller re-snapshots the
    (restored) bytes immediately afterwards.
    """
    if not BACKUP.exists():
        return
    data = BACKUP.read_bytes()
    if data != original:
        WORKFLOW.write_bytes(data)
        print(f"restored {WORKFLOW.name} from a backup left by a previous run")


def _verdict(returncode: int, stdout: str, expected: str) -> str:
    caught = returncode != 0 and bool(_FAILED_IN_PIN.search(stdout))
    if expected == "caught":
        if caught:
            match = _FAILED_IN_PIN.search(stdout)
            return f"caught ({match.group('name')})" if match else "caught"
        if returncode != 0:
            return "INVALID (the pin did not run cleanly; not a real catch)"
        return "NOT CAUGHT"
    # expected "passes"
    if returncode == 0:
        return "passes"
    return "FAILED (a valid configuration was rejected)"


def _run_pin() -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", *PINS, "-q", "--no-header", "-n", "0"],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=1800,
        check=False,
    )
    return proc.returncode, proc.stdout


def _run(only: set[str], verbose: bool) -> int:
    original_bytes = WORKFLOW.read_bytes()
    _restore_leftover(original_bytes)
    original_bytes = WORKFLOW.read_bytes()
    # The working tree may hold CRLF endings (Windows checkout); the mutation anchors are
    # written with `\n`, so normalise in, and convert back out. The naked `\n` form is what
    # the file carries in git, and a checkout on Linux writes that form directly.
    newline = "\r\n" if "\r\n" in original_bytes.decode("utf-8") else "\n"
    original_text = original_bytes.decode("utf-8").replace("\r\n", "\n")
    original_parsed = yaml.safe_load(original_text)
    shutil.copyfile(WORKFLOW, BACKUP)

    results: list[tuple[str, str, str]] = []
    try:
        for mutation in MUTATIONS:
            if only and mutation.label not in only:
                continue
            mutated = mutation.apply(original_text)
            parsed = yaml.safe_load(mutated)
            try:
                if mutation.verify is not None:
                    mutation.verify(parsed)
                else:
                    _unchanged(original_parsed)(parsed)
            except AssertionError as exc:
                results.append((mutation.label, mutation.expected, f"INVALID MUTATION ({exc})"))
                print(f"  [FAIL] {mutation.label:<46} INVALID MUTATION ({exc})")
                continue
            tmp = WORKFLOW.with_suffix(".yml.tmp")
            tmp.write_bytes(mutated.replace("\n", newline).encode("utf-8"))
            os.replace(tmp, WORKFLOW)
            try:
                returncode, stdout = _run_pin()
            finally:
                # Restore by COPY: os.replace(BACKUP, WORKFLOW) would MOVE the backup,
                # consuming it — the mistake that left ci.yml mutated twice during #509.
                shutil.copyfile(BACKUP, WORKFLOW)
            if WORKFLOW.read_bytes() != original_bytes:
                raise RuntimeError(f"ci.yml did not restore byte-identically after {mutation.label!r}")
            verdict = _verdict(returncode, stdout, mutation.expected)
            ok = (mutation.expected == "caught" and verdict.startswith("caught")) or (
                mutation.expected == "passes" and verdict == "passes"
            )
            results.append((mutation.label, mutation.expected, verdict))
            marker = "OK  " if ok else "FAIL"
            print(f"  [{marker}] {mutation.label:<46} expected {mutation.expected:<7} -> {verdict}")
            if verbose and not ok:
                tail = "\n".join(stdout.splitlines()[-25:])
                print(f"        pytest tail:\n        {tail.replace(chr(10), chr(10) + '        ')}")
    finally:
        shutil.copyfile(BACKUP, WORKFLOW)
        BACKUP.unlink(missing_ok=True)

    if WORKFLOW.read_bytes() != original_bytes:
        print("ci.yml was NOT restored to its original bytes")
        return 1

    bad = [
        (label, expected, verdict)
        for label, expected, verdict in results
        if not (
            (expected == "caught" and verdict.startswith("caught"))
            or (expected == "passes" and verdict == "passes")
        )
    ]
    print()
    if bad:
        print(f"{len(bad)} of {len(results)} mutations did not behave as expected:")
        for label, expected, verdict in bad:
            print(f"  - {label}: expected {expected}, got {verdict}")
        return 1
    print(f"All {len(results)} mutations behaved as expected; the pin is verified.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-v", "--verbose", action="store_true", help="print pytest output on failure")
    parser.add_argument("--only", action="append", default=[], help="run only these mutation labels")
    parser.add_argument("--list", action="store_true", help="list mutation labels and exit")
    args = parser.parse_args()

    if args.list:
        for mutation in MUTATIONS:
            print(f"{mutation.expected:<7} {mutation.label}")
        return 0

    try:
        _acquire_lock()
    except AlreadyRunning as exc:
        print(
            f"refusing to run: {LOCK.name} exists, held by pid {exc}. Two runs would "
            "interleave writes into the same workflow file. Delete the lock if no run is "
            "in progress."
        )
        return 1
    try:
        print(f"Replaying {len(MUTATIONS)} ci.yml mutations against {', '.join(PINS)}\n")
        return _run(set(args.only), args.verbose)
    finally:
        LOCK.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
