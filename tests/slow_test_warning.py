"""Name the tests that use more than half of their hang guard (#918).

pytest-timeout fails a test after its time limit (``timeout`` in
``pyproject.toml``). A test that creeps toward that limit does not fail until a
slow runner pushes it over, and then it fails only now and then. Branch
coverage makes the creep worse: the Coverage partitions trace every non-perf
test, and how much slower that makes a test depends on how much of its work is
Python (§8.10). ``test_no_point_of_a_large_plan_is_a_label_nobody_can_see`` ran
for 124-157 s under coverage for days, until runs crossed 180 s and failed the
required Coverage check (#918).

This warning fails nothing, so it cannot be flaky itself. After the run it names
every test whose setup, call and teardown together took more than half of the
limit that applied to it (pytest-timeout times all three): the test's own ``timeout`` marker if it has one, otherwise the run's limit
(``--timeout``, then ``PYTEST_TIMEOUT``, then the ini value). Under GitHub
Actions each line is a ``::warning`` annotation, so the creep shows on the pull
request while there is still room. ``tests/conftest.py`` registers the plugin
for every run, local or CI.

**The duration budget (#1059)** is the one part that fails a run, and it is off
unless ``--duration-budget SECONDS`` is given (the Test partitions of CI give it;
the Coverage partitions, whose tracing slows a test by a factor of its own, and the
perf run do not). With it, every test whose setup, call and teardown together take
longer than the budget and that carries no ``slow_ok(reason=...)`` marker is listed
under "Tests over the duration budget", and the session exits 1.

**The soft tolerance band (#1336)** softens small overruns: a test over the budget
but at or under ``budget * tolerance`` (default 1.25, ``--duration-tolerance``)
emits a ``::warning`` annotation and keeps the run green; only above the hard
ceiling ``budget * ceiling`` (default 1.5, ``--duration-ceiling``) does the run
fail as before. ``slow_ok(reason=..., ceiling=...)`` remains the explicit escape
hatch for known load-sensitive tests. A ``slow_ok``
marker without a reason of at least ``MIN_REASON_WORDS`` words is an error at
collection, budget or not: the reason must say why the test cannot be faster.
Under xdist the worker, the only place that sees the marker, sends it to the
controller in ``user_properties`` with each report, beside the hang guard; the
controller sums the three phase durations of the reports it receives, so ``-n 2``
and ``-n 0`` decide alike for a test's own work. A subtest's report is not summed:
its time is already inside the call of the test that runs it. A cost that several tests of a
process share is not a test's own: a per-process cache, or a module or session
fixture, lands on whichever test reaches it first in its worker, and that test
changes with the worker count and with work stealing. So a budgeted run fills the
shared caches before the first test (:func:`warm_shared_caches`); a costly module or
session fixture still lands on its first test, and the summary line still says
"passed" for a test over the budget - the budget's own section is the verdict.
"""

from __future__ import annotations

import argparse
import gc
import math
import os
import sys
import time
from collections.abc import Generator
from typing import Any

import pytest

try:  # pytest 9's built-in subtests; xdist restores the class on the controller
    from _pytest.subtests import SubtestReport
except ImportError:  # pragma: no cover - a pytest without built-in subtests
    SubtestReport = None  # type: ignore[assignment,misc]

#: The share of the hang guard above which a test is named.
SHARE = 0.5
#: The ``user_properties`` key that carries a test's own limit to the
#: controller (xdist sends ``user_properties`` with each report).
GUARD_PROPERTY = "hang_guard_s"
PLUGIN_NAME = "slow-test-warning"
#: The marker that lets a test exceed the duration budget, and the option that sets it.
OK_MARKER = "slow_ok"
BUDGET_OPTION = "--duration-budget"
#: Soft tolerance multiplier (#1336): over budget up to budget * TOLERANCE warns, not fails.
TOLERANCE_OPTION = "--duration-tolerance"
DEFAULT_TOLERANCE = 1.25
#: Hard ceiling multiplier (#1336): over budget * CEILING fails the run.
CEILING_OPTION = "--duration-ceiling"
DEFAULT_CEILING = 1.5
#: The ``user_properties`` key that tells the controller a test carries ``slow_ok``.
OK_PROPERTY = "slow_ok_reason"
#: Optional upper bound (seconds) on ``slow_ok(reason=..., ceiling=N)`` (#1092).
CEILING_PROPERTY = "slow_ok_ceiling"
#: A reason shorter than this ("slow") does not say why the test cannot be faster.
MIN_REASON_WORDS = 4
#: A test module's function that fills the per-process caches its tests share.
WARM_HOOK = "warm_shared_caches"
#: A module-level string that lets a warm-up exceed the budget; it names the cause.
WARM_REASON = "WARM_REASON"
#: The ``user_properties`` key that carries a warm-up's (label, seconds, reason).
WARM_PROPERTY = "warm_up"
#: A warm-up's pseudo node ID in the reports: ``warm::<module or 'source index'>``.
WARM_PREFIX = "warm::"


#: What this process has filled already: the source index, and each module's hook.
_WARMED: set[object] = set()
#: Warm-ups timed in this process and not yet sent with a report: (label, seconds, reason).
_PENDING: list[tuple[str, float, str | None]] = []


def _warm(key: object, fill: Any, label: str, reason: object) -> None:
    if key in _WARMED:
        return
    _WARMED.add(key)
    started = time.perf_counter()
    try:
        fill()
    except Exception as exc:  # the test that needs the cache reports it
        # Said, so that a test then over the budget (it paid the cold cache) is explained.
        sys.stderr.write(f"slow-test-warning: the warm-up {label} failed: {exc!r}\n")
    # The filled cache lives for the process; keep the cycle collector off it. The source
    # index alone is about 5 million tracked objects: unfrozen, every full collection
    # then took 1.15 s (dev box), and a test that calls gc.collect() went from 4 s to
    # 21.5 s on CI (#1093's first run). Collected first, so no garbage is frozen.
    gc.collect()
    gc.freeze()
    # Timed and reported like a test (its own entry), and held to the same budget: work
    # moved out of a test's phases must not leave the budget's sight (#1059 review).
    _PENDING.append((label, time.perf_counter() - started,
                     reason if isinstance(reason, str) else None))


def warm_shared_caches(item: pytest.Item) -> None:
    """Fill the caches that several tests of a process share, before the test's timed phases.

    A per-process cache (the source index of ``tests/source_index.py``, a module's own
    ``functools.cache``) is paid by whichever test reaches it first in its worker, and
    under ``--dist worksteal`` that test changes from run to run: a budget would measure
    the schedule. A budgeted run therefore fills, before the first ``guard`` test of a
    process, the source index, and before the first test of a module that defines
    ``warm_shared_caches()``, that function's cache. Lazily, so only a worker that runs
    such a test pays, as before #1059. ``tests/conftest.py`` calls this from a
    ``pytest_runtest_protocol`` wrapper: pytest times setup, call and teardown inside the
    protocol, so the warm-up is in no test's duration (it is in the hang guard's, which
    times the whole protocol). An error is said on stderr and left to the test. A module's
    hook runs outside every fixture, so it must be pure: no Qt objects, no settings, no
    network.

    Each warm-up is timed. It is reported as its own entry, ``warm::<label>``, in the
    duration-line format (the CI duration report sums it into the total), and it is held
    to the same budget: over it, the run fails unless the cache's module declares a
    ``WARM_REASON`` string that names the cause (a blank one is an error).
    """
    if item.get_closest_marker("guard") is not None:
        from tests import source_index

        _warm(source_index, source_index.warm, f"{WARM_PREFIX}source index",
              getattr(source_index, WARM_REASON, None))
    module = getattr(item, "module", None)
    hook = getattr(module, WARM_HOOK, None)
    if callable(hook):
        _warm(module, hook, f"{WARM_PREFIX}{getattr(module, '__name__', 'a test module')}",
              getattr(module, WARM_REASON, None))


def _seconds(value: object) -> float | None:
    """``value`` as seconds, or None when it is unset or not a number."""
    if value is None or value == "":
        return None
    try:
        return max(float(value), 0.0)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def guard_seconds(config: pytest.Config) -> float:
    """The run's limit: ``--timeout``, then ``PYTEST_TIMEOUT``, then the ini; 0 is none."""
    try:
        option = config.getoption("timeout", None)
    except ValueError:
        option = None
    for value in (option, os.environ.get("PYTEST_TIMEOUT")):
        seconds = _seconds(value)
        if seconds is not None:
            return seconds
    try:
        ini = config.getini("timeout")
    except ValueError:  # pytest-timeout is not installed: no such ini key
        return 0.0
    return _seconds(ini) or 0.0


def marker_seconds(item: pytest.Item) -> float | None:
    """The limit of the test's own ``timeout`` marker, or None without one."""
    marker = item.get_closest_marker("timeout")
    if marker is None:
        return None
    return _seconds(marker.kwargs.get("timeout", marker.args[0] if marker.args else None))


def budget_value(text: str) -> float:
    """``--duration-budget``'s parser: a finite number of seconds above 0."""
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of seconds") from None
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError(f"{text!r} is not a finite number of seconds above 0")
    return value


def budget_seconds(config: pytest.Config) -> float | None:
    """The run's duration budget (``--duration-budget``), or None when it is off."""
    try:
        value = config.getoption("duration_budget", None)
    except ValueError:  # the option was never added (a run without this plugin's option)
        return None
    return None if value is None else max(float(value), 0.0)


def _multiplier(config: pytest.Config, option: str, default: float) -> float:
    """A ``--duration-*`` multiplier option: a finite number >= 1, else the default."""
    try:
        value = config.getoption(option, None)
    except ValueError:
        return default
    if value is None:
        return default
    number = float(value)
    return number if math.isfinite(number) and number >= 1.0 else default


def tolerance_factor(config: pytest.Config) -> float:
    """The soft tolerance multiplier (``--duration-tolerance``), default 1.25 (#1336)."""
    return _multiplier(config, "duration_tolerance", DEFAULT_TOLERANCE)


def ceiling_factor(config: pytest.Config) -> float:
    """The hard ceiling multiplier (``--duration-ceiling``), default 1.5 (#1336)."""
    return _multiplier(config, "duration_ceiling", DEFAULT_CEILING)


def _marker_reason(marker: pytest.Mark) -> str:
    reason = marker.kwargs.get("reason", marker.args[0] if marker.args else "")
    return reason if isinstance(reason, str) else ""


def ok_reason(item: pytest.Item) -> str | None:
    """The reason of the test's closest ``slow_ok`` marker; None without the marker."""
    marker = item.get_closest_marker(OK_MARKER)
    return None if marker is None else _marker_reason(marker)


def ok_reasons(item: pytest.Item) -> list[str]:
    """The reasons of every ``slow_ok`` marker that applies to the test (its own, its
    class's, its module's): each must name a cause, not only the closest one."""
    return [_marker_reason(marker) for marker in item.iter_markers(OK_MARKER)]


def ceiling_problem(value: object) -> str | None:
    """Why a ``slow_ok(..., ceiling=...)`` value is invalid, or None when valid (#1092)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return f"has invalid ceiling {value!r} (must be a finite positive number of seconds)"
    try:
        number = float(value)
    except (OverflowError, ValueError, TypeError):
        return f"has invalid ceiling {value!r} (must be a finite positive number of seconds)"
    if not math.isfinite(number) or number <= 0:
        return f"has invalid ceiling {value!r} (must be a finite positive number of seconds)"
    return None


def ok_ceiling(item: pytest.Item) -> float | None:
    """The ceiling of the test's closest ``slow_ok`` marker, or None if unset (#1092)."""
    marker = item.get_closest_marker(OK_MARKER)
    if marker is None or "ceiling" not in marker.kwargs:
        return None
    raw = marker.kwargs["ceiling"]
    return float(raw) if ceiling_problem(raw) is None else None


def ok_ceilings(item: pytest.Item) -> list[object]:
    """Every ``ceiling`` keyword passed to any ``slow_ok`` marker on ``item``."""
    return [marker.kwargs["ceiling"] for marker in item.iter_markers(OK_MARKER) if "ceiling" in marker.kwargs]


def reason_problem(reason: str) -> str | None:
    """Why a ``slow_ok`` reason is not one, or None when it is."""
    if not reason.strip():
        return "has no reason"
    if len(reason.split()) < MIN_REASON_WORDS:
        return f"gives {reason!r}, which names no cause (at least {MIN_REASON_WORDS} words)"
    return None


def over_budget_line(node_id: str, seconds: float, budget: float, *, github: bool) -> str:
    allow = (f"give its module a {WARM_REASON} string with the cause"
             if node_id.startswith(WARM_PREFIX)
             else f"mark it @pytest.mark.{OK_MARKER}(reason=...) with the cause")
    text = (
        f"{node_id} took {seconds:.1f} s, over the {budget:g} s duration budget; make it"
        f" faster or {allow} (#1059)"
    )
    return f"::error title=Over the duration budget::{text}" if github else f"OVER BUDGET: {text}"


def is_slow(seconds: float, guard: float) -> bool:
    """True when ``seconds`` is more than ``SHARE`` of a set ``guard``."""
    return guard > 0 and seconds > guard * SHARE


def warning_line(node_id: str, seconds: float, guard: float, *, github: bool) -> str:
    text = (
        f"{node_id} took {seconds:.0f} s, more than {SHARE:.0%} of its {guard:.0f} s"
        " hang guard; cut its work before a slower or traced run crosses it (#918)"
    )
    return f"::warning title=Slow test::{text}" if github else f"SLOW TEST: {text}"


class SlowTestWarning:
    """Collects the slow tests and names them in the terminal summary; with a budget,
    also the tests over it. Over the budget but within the soft tolerance band
    (#1336) warns; only over the hard ceiling fails the session."""

    def __init__(
        self,
        guard: float,
        budget: float | None = None,
        tolerance: float = DEFAULT_TOLERANCE,
        ceiling: float = DEFAULT_CEILING,
    ) -> None:
        self.guard = guard
        self.budget = budget
        self.tolerance = tolerance
        self.ceiling = ceiling
        self.slow: list[tuple[str, float, float]] = []
        self.over_tolerance: list[tuple[str, float]] = []
        self.over_budget: list[tuple[str, float]] = []
        self._ceilings: dict[str, float] = {}
        self.warm_ups: list[tuple[str, float]] = []
        self.bad_warm_reasons: list[str] = []
        self._running: dict[str, tuple[float, float, bool, float | None]] = {}

    @pytest.hookimpl(wrapper=True)
    def pytest_make_collect_report(
        self, collector: pytest.Collector
    ) -> Generator[None, pytest.CollectReport, pytest.CollectReport]:
        # A collection error, not a raise: under xdist a worker's report reaches the
        # controller with its text, where a raised UsageError is an opaque INTERNALERROR.
        report = yield
        if report.outcome != "passed":
            return report
        bad = []
        for node in report.result:
            reasons = ok_reasons(node) if isinstance(node, pytest.Item) else []
            for reason in reasons:
                problem = reason_problem(reason)
                if problem is not None:
                    bad.append(f"{node.nodeid}: @pytest.mark.{OK_MARKER} {problem}")
            ceilings = ok_ceilings(node) if isinstance(node, pytest.Item) else []
            for raw_ceiling in ceilings:
                c_problem = ceiling_problem(raw_ceiling)
                if c_problem is not None:
                    bad.append(f"{node.nodeid}: @pytest.mark.{OK_MARKER} {c_problem}")
        if bad:
            report.outcome = "failed"
            report.longrepr = (
                f"a {OK_MARKER} marker must say why the test cannot be faster (#1059):\n  "
                + "\n  ".join(bad))
            report.result = []
        return report

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(
        self, item: pytest.Item, call: pytest.CallInfo[Any]
    ) -> Generator[None, pytest.TestReport, pytest.TestReport]:
        # Runs where the test runs (an xdist worker), the only place that sees
        # the marker; the controller gets the limit with each report.
        report = yield
        seconds = marker_seconds(item)
        if seconds is not None:
            report.user_properties.append((GUARD_PROPERTY, seconds))
        reason = ok_reason(item)
        if reason is not None:
            report.user_properties.append((OK_PROPERTY, reason))
        ceiling = ok_ceiling(item)
        if ceiling is not None:
            report.user_properties.append((CEILING_PROPERTY, ceiling))
        while _PENDING:  # warm-ups timed before this test's phases ride on its first report
            report.user_properties.append((WARM_PROPERTY, _PENDING.pop(0)))
        return report

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        # Under xdist the controller receives every worker's reports here, so
        # the summary of the controller covers the whole run. A test's phases
        # are summed; its teardown report, which every test gets, decides. One attempt
        # per node ID is assumed: a rerun plug-in (not a dependency here) would add up.
        seconds, guard, allowed, ceiling = self._running.get(
            report.nodeid, (0.0, self.guard, False, None)
        )
        for key, value in report.user_properties:
            if key == GUARD_PROPERTY:
                guard = float(value)
            elif key == OK_PROPERTY:
                allowed = True
            elif key == CEILING_PROPERTY:
                ceiling = float(value)
            elif key == WARM_PROPERTY:
                self._warm_up(*value)
        if SubtestReport is not None and isinstance(report, SubtestReport):
            # A subtest's time is already inside the call report of the test that runs
            # it: summed as well, a test of subtests was charged about twice its wall
            # time (test_domain_scenarios[selection]: a 7.7 s call charged 14.3 s).
            return
        seconds += report.duration
        if report.when != "teardown":
            self._running[report.nodeid] = (seconds, guard, allowed, ceiling)
            return
        self._running.pop(report.nodeid, None)
        if is_slow(seconds, guard):
            self.slow.append((report.nodeid, seconds, guard))
        if self.budget is not None:
            if not allowed and seconds > self.budget:
                hard = self.budget * self.ceiling
                if seconds > hard:
                    self.over_budget.append((report.nodeid, seconds))
                else:
                    self.over_tolerance.append((report.nodeid, seconds))
            elif allowed and ceiling is not None and seconds > ceiling:
                self._ceilings[report.nodeid] = ceiling
                self.over_budget.append((report.nodeid, seconds))

    def _warm_up(self, label: str, seconds: float, reason: str | None) -> None:
        self.warm_ups.append((label, float(seconds)))
        if self.budget is None:
            return
        if reason is not None and reason_problem(reason) is not None:
            self.bad_warm_reasons.append(f"{label}: {WARM_REASON} {reason_problem(reason)}")
        elif reason is None and seconds > self.budget:
            if seconds > self.budget * self.ceiling:
                self.over_budget.append((label, float(seconds)))
            else:
                self.over_tolerance.append((label, float(seconds)))

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        # An xdist worker sees only its own share; the controller decides the run.
        # #1336: only hard-ceiling overruns and bad warm reasons fail the run;
        # soft-tolerance overruns are warnings and keep the session green.
        if ((self.over_budget or self.bad_warm_reasons)
                and not hasattr(session.config, "workerinput")
                and session.exitstatus == pytest.ExitCode.OK):
            session.exitstatus = pytest.ExitCode.TESTS_FAILED

    def pytest_terminal_summary(self, terminalreporter: pytest.TerminalReporter) -> None:
        github = os.environ.get("GITHUB_ACTIONS") == "true"
        if self.warm_ups:
            # The --durations line format, so the CI duration report reads and sums them.
            terminalreporter.section("warm-ups of shared caches (#1059)")
            for label, seconds in sorted(self.warm_ups, key=lambda entry: -entry[1]):
                terminalreporter.write_line(f"{seconds:.2f}s setup    {label}")
        if self.over_tolerance and self.budget is not None:
            terminalreporter.section("Tests over the duration budget (within tolerance, #1336)")
            for node_id, seconds in sorted(self.over_tolerance, key=lambda entry: -entry[1]):
                soft = self.budget * self.tolerance
                hard = self.budget * self.ceiling
                text = (
                    f"{node_id} took {seconds:.1f} s, over the {self.budget:g} s duration budget"
                    f" (soft tolerance {soft:g} s, hard ceiling {hard:g} s);"
                    " make it faster or mark it slow_ok(reason=...) (#1336)"
                )
                terminalreporter.write_line(
                    f"::warning title=Over the duration budget::{text}" if github
                    else f"OVER BUDGET (tolerance): {text}")
        if (self.over_budget or self.bad_warm_reasons) and self.budget is not None:
            terminalreporter.section("Tests over the duration budget")
            for node_id, seconds in sorted(self.over_budget, key=lambda entry: -entry[1]):
                limit = self._ceilings.get(node_id, self.budget * self.ceiling)
                terminalreporter.write_line(
                    over_budget_line(node_id, seconds, limit, github=github))
            for line in self.bad_warm_reasons:
                text = f"{line} (#1059)"
                terminalreporter.write_line(
                    f"::error title=Over the duration budget::{text}" if github
                    else f"OVER BUDGET: {text}")
        if not self.slow:
            return
        terminalreporter.section("tests near the hang guard (#918)")
        for node_id, seconds, guard in sorted(self.slow, key=lambda entry: -entry[1]):
            terminalreporter.write_line(warning_line(node_id, seconds, guard, github=github))


def add_option(parser: pytest.Parser) -> None:
    """``--duration-budget`` etc., added by ``tests/conftest.py`` or by ``-p`` of this module."""
    group = parser.getgroup("slow-test-warning")
    group.addoption(
        BUDGET_OPTION, dest="duration_budget", type=budget_value, default=None, metavar="SECONDS",
        help="fail the run when a test without a slow_ok marker takes longer than this"
             " (setup + call + teardown); off by default (#1059)")
    group.addoption(
        TOLERANCE_OPTION, dest="duration_tolerance", type=float, default=None, metavar="FACTOR",
        help="soft tolerance multiplier over the budget: warn but stay green up to"
             f" budget * FACTOR (default {DEFAULT_TOLERANCE}) (#1336)")
    group.addoption(
        CEILING_OPTION, dest="duration_ceiling", type=float, default=None, metavar="FACTOR",
        help="hard ceiling multiplier over the budget: fail above budget * FACTOR"
             f" (default {DEFAULT_CEILING}) (#1336)")


def register(config: pytest.Config) -> None:
    """Register the warning once per process."""
    if config.pluginmanager.get_plugin(PLUGIN_NAME) is None:
        config.pluginmanager.register(
            SlowTestWarning(
                guard_seconds(config),
                budget_seconds(config),
                tolerance_factor(config),
                ceiling_factor(config),
            ),
            PLUGIN_NAME,
        )


def pytest_addoption(parser: pytest.Parser) -> None:
    """Lets ``-p tests.slow_test_warning`` add the option without this conftest."""
    add_option(parser)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: pytest.Item | None) -> Generator[None, object, object]:
    """Lets ``-p tests.slow_test_warning`` warm a budgeted run without this conftest."""
    if budget_seconds(item.config) is not None:
        warm_shared_caches(item)
    return (yield)


def pytest_configure(config: pytest.Config) -> None:
    """Lets ``-p tests.slow_test_warning`` load it into a run without this conftest."""
    register(config)
