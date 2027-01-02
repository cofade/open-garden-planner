"""The slow-test warning in a real pytest run with xdist workers (#918).

The unit tests feed the plugin hand-made reports. This runs it the way CI
does: tests on xdist workers, the summary in the controller, a ``timeout``
marker read on the worker and carried over with the report, and the
command-line limit winning over the ini value.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

INNER_TESTS = """\
import time

import pytest


def test_slow():
    time.sleep(1.2)


def test_fast():
    pass


@pytest.mark.timeout(60)
def test_own_budget_quiet():
    time.sleep(1.2)


@pytest.mark.timeout(3)
def test_own_budget_named():
    time.sleep(1.6)
"""


def test_the_controller_names_the_slow_worker_tests_against_their_own_guard(tmp_path: Path) -> None:
    (tmp_path / "test_inner.py").write_text(INNER_TESTS, encoding="utf-8")
    # A real ini value, which the command line's limit must beat.
    (tmp_path / "pytest.ini").write_text("[pytest]\ntimeout = 60\n", encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONUTF8="1", GITHUB_ACTIONS="true")
    for name in ("PYTEST_TIMEOUT", "PYTEST_ADDOPTS", "PYTEST_PLUGINS"):
        env.pop(name, None)
    run = subprocess.run(
        [
            sys.executable, "-m", "pytest", "test_inner.py", "-q", "-n", "2",
            "-p", "tests.slow_test_warning", "-p", "no:cacheprovider",
            # The ini says 60 s; the command line's 2 s must win (a 1 s threshold).
            "--timeout=2",
        ],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300, check=False,
    )
    output = run.stdout + run.stderr
    assert run.returncode == 0, output
    prefix = "::warning title=Slow test::"
    warnings = [line for line in output.splitlines() if line.startswith(prefix)]
    named = {line.removeprefix(prefix).split(" took ")[0] for line in warnings}
    assert named == {"test_inner.py::test_slow", "test_inner.py::test_own_budget_named"}, output
    by_test = {line.removeprefix(prefix).split(" took ")[0]: line for line in warnings}
    # The run's limit (the command line, not the ini) for the unmarked test,
    # the marker's own limit for the marked one.
    assert "of its 2 s hang guard" in by_test["test_inner.py::test_slow"], output
    assert "of its 3 s hang guard" in by_test["test_inner.py::test_own_budget_named"], output


# ── the duration budget (#1059) ───────────────────────────────────────────────

BUDGET_TESTS = """\
import time

import pytest


@pytest.fixture()
def slow_fixture():
    time.sleep(0.8)
    yield
    time.sleep(0.8)


def test_over():
    time.sleep(1.6)


def test_over_by_its_setup_and_teardown(slow_fixture):
    pass


@pytest.mark.slow_ok(reason="sleeps on purpose to cross the budget")
def test_allowed():
    time.sleep(1.6)


def test_fast():
    pass
"""

NO_REASON_TESTS = """\
import pytest


@pytest.mark.slow_ok
def test_bare():
    pass


@pytest.mark.slow_ok(reason="  ")
def test_blank():
    pass


@pytest.mark.slow_ok(reason="slow")
def test_a_word():
    pass
"""

SUBTEST_TESTS = """import time


def test_subtests_under(subtests):
    for index in range(3):
        with subtests.test(index=index):
            time.sleep(0.5)


def test_subtests_over(subtests):
    for index in range(3):
        with subtests.test(index=index):
            time.sleep(0.8)
"""

BUDGET_HEADING = "Tests over the duration budget"
ERROR_PREFIX = "::error title=Over the duration budget::"


def _inner_run(tmp_path: Path, source: str, *args: str) -> subprocess.CompletedProcess[str]:
    (tmp_path / "test_inner.py").write_text(source, encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONUTF8="1", GITHUB_ACTIONS="true")
    for name in ("PYTEST_TIMEOUT", "PYTEST_ADDOPTS", "PYTEST_PLUGINS"):
        env.pop(name, None)
    return subprocess.run(
        [sys.executable, "-m", "pytest", "test_inner.py", "-q", "-p", "tests.slow_test_warning",
         "-p", "no:cacheprovider", "--timeout=120", *args],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300, check=False,
    )


def _over_budget(output: str) -> set[str]:
    return {line.removeprefix(ERROR_PREFIX).split(" took ")[0]
            for line in output.splitlines() if line.startswith(ERROR_PREFIX)}


def test_a_test_over_the_budget_fails_the_run_unless_it_is_marked_slow_ok(tmp_path: Path) -> None:
    """The gate: setup + call + teardown over the budget and no ``slow_ok`` makes the run
    exit 1 with every passed test green; the same tests under ``-n 2`` decide alike."""
    results = {}
    for workers in ("0", "2"):
        run = _inner_run(tmp_path, BUDGET_TESTS, "-n", workers, "--duration-budget=1")
        output = run.stdout + run.stderr
        assert run.returncode == 1, output
        assert "4 passed" in output, output
        assert BUDGET_HEADING in output, output
        results[workers] = _over_budget(output)
    assert results["0"] == results["2"] == {
        "test_inner.py::test_over", "test_inner.py::test_over_by_its_setup_and_teardown",
    }, results


def test_a_test_with_subtests_is_charged_its_wall_time_once(tmp_path: Path) -> None:
    """A subtest's report is inside its test's call: 1.5 s of subtests stay under a 2 s
    budget (charged twice, they were 3 s), and 2.4 s still fails, under -n 0 and -n 2.
    ``--duration-ceiling=1.0`` keeps the pre-#1336 strict behaviour (no tolerance band)."""
    results = {}
    for workers in ("0", "2"):
        run = _inner_run(tmp_path, SUBTEST_TESTS, "-n", workers, "--duration-budget=2",
                         "--duration-ceiling=1.0")
        output = run.stdout + run.stderr
        assert run.returncode == 1, output
        results[workers] = _over_budget(output)
    assert results["0"] == results["2"] == {"test_inner.py::test_subtests_over"}, results


def test_without_the_option_there_is_no_budget(tmp_path: Path) -> None:
    run = _inner_run(tmp_path, BUDGET_TESTS, "-n", "0")
    output = run.stdout + run.stderr
    assert run.returncode == 0, output
    assert BUDGET_HEADING not in output and not _over_budget(output), output


def test_a_slow_ok_marker_without_a_reason_is_an_error_at_collection(tmp_path: Path) -> None:
    """Budget or not, serial or on workers: a ``slow_ok`` that names no cause stops the
    run before any test runs, and the error names each such test."""
    for args in (("-n", "0"), ("-n", "2", "--duration-budget=1")):
        run = _inner_run(tmp_path, NO_REASON_TESTS, *args)
        output = run.stdout + run.stderr
        # pytest exits 2 (interrupted by a collection error); xdist's controller exits 1.
        assert run.returncode != 0 and "error" in output, (args, output)
        assert "passed" not in output, (args, output)
        for name in ("test_bare", "test_blank", "test_a_word"):
            assert f"test_inner.py::{name}: @pytest.mark.slow_ok" in output, (args, output)


SHARED_COST_TESTS = """\
import time

WARM_REASON = "sleeps on purpose to stand for a shared measurement"
_CACHE = []


def warm_shared_caches():
    # A per-process cache that several tests share: 1.6 s, over the 1 s budget.
    time.sleep(1.6)
    _CACHE.append("warm")


def _shared():
    if not _CACHE:
        warm_shared_caches()
    return _CACHE


def test_one():
    assert _shared() == ["warm"]


def test_two():
    assert _shared() == ["warm"]
"""


def test_a_budgeted_run_fills_the_shared_caches_before_the_first_test(tmp_path: Path) -> None:
    """A cache that several tests share is paid by whichever reaches it first in its
    worker; a budgeted run fills it before the first test, serial or on workers, so no
    test is charged for the others. Without the budget nothing is warmed."""
    for workers in ("0", "2"):
        run = _inner_run(tmp_path, SHARED_COST_TESTS, "-n", workers, "--duration-budget=1")
        output = run.stdout + run.stderr
        assert run.returncode == 0, (workers, output)
        assert "2 passed" in output and BUDGET_HEADING not in output, (workers, output)
    run = _inner_run(tmp_path, SHARED_COST_TESTS, "-n", "0", "--durations=0",
                     "--durations-min=0")
    output = run.stdout + run.stderr
    assert run.returncode == 0, output
    paid = [line for line in output.splitlines()
            if " call " in line and line.split("s ", 1)[0].replace(".", "", 1).isdigit()
            and float(line.split("s ", 1)[0]) > 1.0]
    assert len(paid) == 1, f"unwarmed, the first test pays the cache alone: {output}"


def _warm_lines(output: str) -> dict[str, float]:
    from scripts.measure_test_suite_latency import DURATION_LINE

    found = {}
    for line in output.splitlines():
        match = DURATION_LINE.match(line.strip())
        if match and match.group("node").startswith("warm::"):
            found[match.group("node")] = float(match.group("secs"))
    return found


def test_a_warm_up_over_the_budget_fails_the_run_unless_its_module_gives_a_reason(
        tmp_path: Path) -> None:
    """Work moved out of a test's phases stays in sight: each warm-up is a duration line
    of its own, and over the budget it fails the run, serial or on workers, unless its
    module's WARM_REASON names the cause; a blank WARM_REASON is an error."""
    unexplained = SHARED_COST_TESTS.replace(
        'WARM_REASON = "sleeps on purpose to stand for a shared measurement"\n', "")
    blank = SHARED_COST_TESTS.replace(
        '"sleeps on purpose to stand for a shared measurement"', '"  "')
    for workers in ("0", "2"):
        run = _inner_run(tmp_path, unexplained, "-n", workers, "--duration-budget=1")
        output = run.stdout + run.stderr
        assert run.returncode == 1, (workers, output)
        assert _over_budget(output) == {"warm::test_inner"}, (workers, output)
        assert _warm_lines(output).get("warm::test_inner", 0.0) > 1.0, (workers, output)

        run = _inner_run(tmp_path, SHARED_COST_TESTS, "-n", workers, "--duration-budget=1")
        output = run.stdout + run.stderr
        assert run.returncode == 0, (workers, output)
        assert _warm_lines(output).get("warm::test_inner", 0.0) > 1.0, (workers, output)

        run = _inner_run(tmp_path, blank, "-n", workers, "--duration-budget=100")
        output = run.stdout + run.stderr
        assert run.returncode == 1, (workers, output)
        assert "warm::test_inner: WARM_REASON has no reason" in output, (workers, output)


def test_every_slow_ok_marker_that_applies_needs_a_reason(tmp_path: Path) -> None:
    """A blank class-level marker is not hidden by a good one on the method."""
    source = (
        "import pytest\n\n\n@pytest.mark.slow_ok(reason='  ')\nclass TestShadowed:\n"
        "    @pytest.mark.slow_ok(reason='starts two measurement scripts as children')\n"
        "    def test_method(self):\n        pass\n")
    for args in (("-n", "0"), ("-n", "2")):
        run = _inner_run(tmp_path, source, *args)
        output = run.stdout + run.stderr
        assert run.returncode != 0 and "passed" not in output, (args, output)
        assert "test_inner.py::TestShadowed::test_method: @pytest.mark.slow_ok has no reason" \
            in output, (args, output)


def test_a_budget_that_is_not_a_finite_positive_number_is_refused(tmp_path: Path) -> None:
    for value in ("nan", "inf", "0", "-1"):
        run = _inner_run(tmp_path, BUDGET_TESTS, "-n", "0", f"--duration-budget={value}")
        output = run.stdout + run.stderr
        assert run.returncode == 4 and "--duration-budget" in output, (value, output)


def test_slow_ok_ceiling_fails_over_ceiling_and_passes_under(tmp_path: Path) -> None:
    """#1092: slow_ok(reason=..., ceiling=N) allows > budget up to N, and fails above N."""
    source = """\
import time
import pytest


@pytest.mark.slow_ok(reason="sleeps briefly to exercise slow_ok ceiling", ceiling=3.0)
def test_under_ceiling():
    time.sleep(0.4)


@pytest.mark.slow_ok(reason="sleeps past ceiling to prove ceiling fails", ceiling=0.5)
def test_over_ceiling():
    time.sleep(0.8)
"""
    run = _inner_run(tmp_path, source, "-n", "0", "--duration-budget=0.2")
    output = run.stdout + run.stderr
    assert run.returncode == 1, output
    assert _over_budget(output) == {"test_inner.py::test_over_ceiling"}, output


def test_repository_conftest_warms_a_budgeted_run_behaviourally(tmp_path: Path) -> None:
    """#1092: behavioural pin that the repository's real tests/conftest.py invokes
    warm_shared_caches() before the test's timed phases on a budgeted run."""
    import os
    import subprocess
    import sys

    planted = tmp_path / "test_planted_warm.py"
    planted.write_text(
        "import time\n"
        "WARM_REASON = 'sleeps to prove repository conftest warms before timed phases'\n"
        "_WARMED = []\n"
        "def warm_shared_caches():\n"
        "    time.sleep(0.6)\n"
        "    _WARMED.append(True)\n"
        "def test_sees_warmed_cache():\n"
        "    assert _WARMED == [True]\n",
        encoding="utf-8",
    )
    # Delegate pytest_runtest_protocol/pytest_addoption/pytest_configure directly
    # to the repository's tests/conftest.py so the real wiring is executed.
    conftest = tmp_path / "conftest.py"
    conftest.write_text(
        "from tests.conftest import pytest_addoption, pytest_configure, pytest_runtest_protocol\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    repo_root = Path(__file__).resolve().parents[2]
    env["PYTHONPATH"] = str(repo_root) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    run = subprocess.run(
        [sys.executable, "-m", "pytest", str(planted), "-o", "addopts=", "-n", "0", "--duration-budget=0.4"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    output = run.stdout + run.stderr
    assert run.returncode == 0, output
    assert "1 passed" in output and BUDGET_HEADING not in output, output
    assert _warm_lines(output).get("warm::test_planted_warm", 0.0) >= 0.5, output
