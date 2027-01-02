"""The warning about tests that creep toward the hang guard (#918)."""

from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from tests import slow_test_warning
from tests.slow_test_warning import (
    GUARD_PROPERTY,
    OK_PROPERTY,
    SlowTestWarning,
    budget_seconds,
    guard_seconds,
    is_slow,
    marker_seconds,
    ok_reason,
    over_budget_line,
    reason_problem,
    warning_line,
)


def _report(node_id: str, duration: float, *, when: str = "teardown", properties=()):
    return SimpleNamespace(
        nodeid=node_id, duration=duration, when=when, user_properties=list(properties)
    )


class _Terminal:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.sections: list[str] = []

    def section(self, title: str) -> None:
        self.sections.append(title)

    def write_line(self, line: str) -> None:
        self.lines.append(line)


class _Config:
    def __init__(self, *, option=None, ini="180") -> None:
        self._option, self._ini = option, ini

    def getoption(self, name, default=None):
        return self._option

    def getini(self, name):
        if self._ini is None:
            raise ValueError("unknown configuration value: 'timeout'")
        return self._ini


def test_the_guard_is_the_projects_hang_guard(pytestconfig, monkeypatch) -> None:
    """The plugin reads the real setting, not a copy of its number."""
    monkeypatch.delenv("PYTEST_TIMEOUT", raising=False)
    if pytestconfig.getoption("timeout", None) is not None:
        pytest.skip("this run sets --timeout, so the ini value is not the guard")
    assert guard_seconds(pytestconfig) == float(pytestconfig.getini("timeout")) > 0


def test_the_plugin_is_registered_for_every_run(pytestconfig) -> None:
    assert isinstance(
        pytestconfig.pluginmanager.get_plugin(slow_test_warning.PLUGIN_NAME), SlowTestWarning
    )


def test_the_command_line_then_the_environment_then_the_ini_set_the_guard(monkeypatch) -> None:
    monkeypatch.delenv("PYTEST_TIMEOUT", raising=False)
    assert guard_seconds(_Config(ini="180")) == 180.0
    monkeypatch.setenv("PYTEST_TIMEOUT", "300")
    assert guard_seconds(_Config(ini="180")) == 300.0
    assert guard_seconds(_Config(option=100.0, ini="180")) == 100.0
    assert guard_seconds(_Config(option=0.0, ini="180")) == 0.0  # --timeout=0 turns it off
    monkeypatch.delenv("PYTEST_TIMEOUT")
    assert guard_seconds(_Config(ini=None)) == 0.0  # pytest-timeout is not installed
    assert guard_seconds(_Config(ini="")) == 0.0


@pytest.mark.parametrize(
    ("mark", "seconds"),
    [
        (pytest.mark.timeout(900), 900.0),
        (pytest.mark.timeout(timeout=42), 42.0),
        (pytest.mark.timeout(0), 0.0),
        (None, None),
    ],
)
def test_a_tests_own_marker_sets_its_guard(mark, seconds) -> None:
    item = SimpleNamespace(get_closest_marker=lambda _name: mark.mark if mark else None)
    assert marker_seconds(item) == seconds


@pytest.mark.parametrize(
    ("seconds", "guard", "slow"),
    [
        (90.0, 180.0, False),  # exactly half is not named
        (90.5, 180.0, True),
        (157.0, 180.0, True),  # #918's test under coverage, before it failed
        (49.0, 180.0, False),
        (1000.0, 0.0, False),  # no guard, nothing to compare with
    ],
)
def test_more_than_half_of_the_guard_is_slow(seconds: float, guard: float, slow: bool) -> None:
    assert is_slow(seconds, guard) is slow


def test_slow_tests_are_named_against_the_guard_that_applies() -> None:
    plugin = SlowTestWarning(180.0)
    plugin.pytest_runtest_logreport(_report("a.py::slow", 120.0))
    plugin.pytest_runtest_logreport(_report("a.py::fast", 3.0))
    plugin.pytest_runtest_logreport(
        _report("a.py::own_budget_quiet", 400.0, properties=[(GUARD_PROPERTY, 900.0)])
    )
    plugin.pytest_runtest_logreport(
        _report("a.py::own_budget_named", 500.0, properties=[(GUARD_PROPERTY, 900.0)])
    )
    plugin.pytest_runtest_logreport(
        _report("a.py::guard_off", 999.0, properties=[(GUARD_PROPERTY, 0.0)])
    )
    assert plugin.slow == [("a.py::slow", 120.0, 180.0), ("a.py::own_budget_named", 500.0, 900.0)]


def test_setup_call_and_teardown_are_summed_and_the_teardown_decides() -> None:
    """pytest-timeout times all three phases, so the warning does too."""
    plugin = SlowTestWarning(180.0)
    plugin.pytest_runtest_logreport(_report("a.py::heavy_fixture", 60.0, when="setup"))
    plugin.pytest_runtest_logreport(_report("a.py::heavy_fixture", 20.0, when="call"))
    assert plugin.slow == []  # not decided before the teardown
    plugin.pytest_runtest_logreport(_report("a.py::heavy_fixture", 15.0, when="teardown"))
    assert plugin.slow == [("a.py::heavy_fixture", 95.0, 180.0)]
    marked = [(GUARD_PROPERTY, 900.0)]
    plugin.pytest_runtest_logreport(_report("a.py::m", 400.0, when="setup", properties=marked))
    plugin.pytest_runtest_logreport(_report("a.py::m", 100.0, when="call", properties=marked))
    plugin.pytest_runtest_logreport(_report("a.py::m", 0.0, properties=marked))
    assert plugin.slow[-1] == ("a.py::m", 500.0, 900.0)


def test_the_summary_is_a_github_warning_only_under_github_actions(monkeypatch) -> None:
    plugin = SlowTestWarning(180.0)
    plugin.pytest_runtest_logreport(_report("a.py::b", 100.0))
    plugin.pytest_runtest_logreport(_report("a.py::c", 150.0))

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    terminal = _Terminal()
    plugin.pytest_terminal_summary(terminal)
    assert terminal.lines[0].startswith("::warning title=Slow test::a.py::c took 150 s")
    assert terminal.lines[1].startswith("::warning title=Slow test::a.py::b took 100 s")

    monkeypatch.delenv("GITHUB_ACTIONS")
    terminal = _Terminal()
    plugin.pytest_terminal_summary(terminal)
    assert terminal.lines[0].startswith("SLOW TEST: a.py::c took 150 s")


def test_a_run_without_slow_tests_prints_nothing() -> None:
    terminal = _Terminal()
    SlowTestWarning(180.0).pytest_terminal_summary(terminal)
    assert terminal.lines == [] and terminal.sections == []


def test_the_line_names_the_test_the_time_and_its_guard() -> None:
    line = warning_line("t.py::x", 124.4, 900.0, github=False)
    assert "t.py::x" in line and "124 s" in line and "its 900 s" in line and "#918" in line


# ── the duration budget (#1059) ───────────────────────────────────────────────


def test_the_budget_is_off_unless_the_option_sets_it(pytestconfig) -> None:
    assert budget_seconds(_Config(option=None)) is None
    assert budget_seconds(_Config(option=20.0)) == 20.0
    # This repository's conftest adds the option; a run that does not give it has none.
    if pytestconfig.getoption("duration_budget") is None:
        assert budget_seconds(pytestconfig) is None


@pytest.mark.parametrize(
    ("mark", "reason"),
    [
        (pytest.mark.slow_ok(reason="runs the whole sweep in a child"), "runs the whole sweep in a child"),
        (pytest.mark.slow_ok("runs the whole sweep in a child"), "runs the whole sweep in a child"),
        (pytest.mark.slow_ok, ""),
        (pytest.mark.slow_ok(reason=3), ""),
        (None, None),
    ],
)
def test_the_marker_reason_is_read_from_the_keyword_or_the_argument(mark, reason) -> None:
    item = SimpleNamespace(get_closest_marker=lambda _name: mark.mark if mark else None)
    assert ok_reason(item) == reason


@pytest.mark.parametrize(
    ("reason", "accepted"),
    [("", False), ("   ", False), ("slow", False), ("a slow test", False),
     ("starts two measurement scripts as children", True)],
)
def test_a_reason_must_name_a_cause(reason: str, accepted: bool) -> None:
    assert (reason_problem(reason) is None) is accepted


def test_a_test_over_the_budget_is_listed_unless_it_is_allowed() -> None:
    # ceiling=1.0: no tolerance band, every over-budget test fails (pre-#1336 behaviour)
    plugin = SlowTestWarning(180.0, budget=20.0, ceiling=1.0)
    plugin.pytest_runtest_logreport(_report("a.py::under", 19.9))
    plugin.pytest_runtest_logreport(_report("a.py::exactly", 20.0))
    plugin.pytest_runtest_logreport(_report("a.py::over", 20.1))
    plugin.pytest_runtest_logreport(
        _report("a.py::allowed", 50.0, properties=[(OK_PROPERTY, "a named cause here")]))
    # the three phases together, as for the hang guard; the marker arrives on any phase
    plugin.pytest_runtest_logreport(_report("a.py::phases", 12.0, when="setup"))
    plugin.pytest_runtest_logreport(_report("a.py::phases", 9.0, when="call"))
    plugin.pytest_runtest_logreport(_report("a.py::phases", 0.5))
    plugin.pytest_runtest_logreport(
        _report("a.py::allowed_phases", 30.0, when="setup", properties=[(OK_PROPERTY, "x y z w")]))
    plugin.pytest_runtest_logreport(_report("a.py::allowed_phases", 1.0))
    assert plugin.over_budget == [("a.py::over", 20.1), ("a.py::phases", 21.5)]
    assert plugin.over_tolerance == []


def test_the_soft_tolerance_band_warns_but_stays_green() -> None:
    """#1336: over budget but within the hard ceiling warns, does not fail."""
    plugin = SlowTestWarning(180.0, budget=20.0)  # default tolerance=1.25, ceiling=1.5
    plugin.pytest_runtest_logreport(_report("a.py::under", 19.9))
    plugin.pytest_runtest_logreport(_report("a.py::over_soft", 22.0))   # 20 < 22 <= 30
    plugin.pytest_runtest_logreport(_report("a.py::over_hard", 31.0))   # 31 > 30
    assert plugin.over_tolerance == [("a.py::over_soft", 22.0)]
    assert plugin.over_budget == [("a.py::over_hard", 31.0)]
    session = _session(pytest.ExitCode.OK)
    plugin.pytest_sessionfinish(session)
    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED  # hard ceiling fails


def test_only_soft_tolerance_overruns_keep_the_session_green() -> None:
    """#1336: a run with only tolerance-band overruns stays green."""
    plugin = SlowTestWarning(180.0, budget=20.0)
    plugin.pytest_runtest_logreport(_report("a.py::over_soft", 25.0))  # 20 < 25 <= 30
    assert plugin.over_tolerance == [("a.py::over_soft", 25.0)]
    assert plugin.over_budget == []
    session = _session(pytest.ExitCode.OK)
    plugin.pytest_sessionfinish(session)
    assert session.exitstatus == pytest.ExitCode.OK


def test_without_a_budget_nothing_is_over_it() -> None:
    plugin = SlowTestWarning(180.0)
    plugin.pytest_runtest_logreport(_report("a.py::long", 85.0))
    assert plugin.over_budget == []


def _session(exitstatus, *, worker: bool = False):
    config = SimpleNamespace(workerinput={}) if worker else SimpleNamespace()
    return SimpleNamespace(exitstatus=exitstatus, config=config)


def test_a_test_over_the_budget_fails_the_session_in_the_controller_only() -> None:
    plugin = SlowTestWarning(180.0, budget=20.0, ceiling=1.0)
    plugin.pytest_runtest_logreport(_report("a.py::over", 25.0))
    session = _session(pytest.ExitCode.OK)
    plugin.pytest_sessionfinish(session)
    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED
    worker = _session(pytest.ExitCode.OK, worker=True)
    plugin.pytest_sessionfinish(worker)
    assert worker.exitstatus == pytest.ExitCode.OK
    interrupted = _session(pytest.ExitCode.INTERRUPTED)
    plugin.pytest_sessionfinish(interrupted)
    assert interrupted.exitstatus == pytest.ExitCode.INTERRUPTED  # a worse status is kept
    quiet = SlowTestWarning(180.0, budget=20.0)
    clean = _session(pytest.ExitCode.OK)
    quiet.pytest_sessionfinish(clean)
    assert clean.exitstatus == pytest.ExitCode.OK


def test_the_budget_summary_is_a_github_error_under_github_actions(monkeypatch) -> None:
    plugin = SlowTestWarning(180.0, budget=20.0, ceiling=1.0)
    plugin.pytest_runtest_logreport(_report("a.py::b", 21.0))
    plugin.pytest_runtest_logreport(_report("a.py::c", 40.0))
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    terminal = _Terminal()
    plugin.pytest_terminal_summary(terminal)
    assert terminal.sections == ["Tests over the duration budget"]
    assert terminal.lines[0].startswith("::error title=Over the duration budget::a.py::c took 40.0 s")
    assert terminal.lines[1].startswith("::error title=Over the duration budget::a.py::b took 21.0 s")
    monkeypatch.delenv("GITHUB_ACTIONS")
    line = over_budget_line("t.py::x", 21.04, 20.0, github=False)
    assert line.startswith("OVER BUDGET: t.py::x took 21.0 s, over the 20 s") and "slow_ok" in line


def test_the_tolerance_summary_is_a_github_warning_under_github_actions(monkeypatch) -> None:
    """#1336: soft-tolerance overruns emit ::warning, not ::error."""
    plugin = SlowTestWarning(180.0, budget=20.0)  # default ceiling=1.5 → hard=30
    plugin.pytest_runtest_logreport(_report("a.py::soft", 25.0))
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    terminal = _Terminal()
    plugin.pytest_terminal_summary(terminal)
    assert terminal.sections == ["Tests over the duration budget (within tolerance, #1336)"]
    assert terminal.lines[0].startswith("::warning title=Over the duration budget::a.py::soft took 25.0 s")


def _item(module=None, *, guard: bool = False):
    marker = SimpleNamespace() if guard else None
    return SimpleNamespace(
        module=module,
        get_closest_marker=lambda name: marker if name == "guard" else None)


@pytest.mark.guard  # it calls the warm-up, which fills the source index for a guard item
def test_the_warm_up_fills_each_cache_once_per_process_and_only_when_needed(
        monkeypatch, capsys) -> None:
    from tests import source_index

    filled, called = [], []
    monkeypatch.setattr(source_index, "warm", lambda: filled.append(True))
    monkeypatch.setattr(slow_test_warning, "_WARMED", set())
    monkeypatch.setattr(slow_test_warning, "_PENDING", [])
    gc_calls: list[str] = []
    monkeypatch.setattr(slow_test_warning.gc, "collect", lambda: gc_calls.append("collect"))
    monkeypatch.setattr(slow_test_warning.gc, "freeze", lambda: gc_calls.append("freeze"))
    hooked, failing, plain = (ModuleType(name) for name in ("hooked", "failing", "plain"))
    hooked.warm_shared_caches = lambda: called.append("hooked")  # type: ignore[attr-defined]

    def broken():
        raise RuntimeError("no plan file here")

    failing.warm_shared_caches = broken  # type: ignore[attr-defined]
    for item in (_item(hooked), _item(hooked), _item(failing), _item(failing), _item(plain),
                 _item(None)):
        slow_test_warning.warm_shared_caches(item)
    assert called == ["hooked"] and filled == [], "no guard yet: the index stays cold"
    err = capsys.readouterr().err
    assert err.count("the warm-up warm::failing failed: RuntimeError('no plan file here')") == 1
    # each warm-up is timed once, under its pseudo node ID, with its module's reason
    assert [label for label, _, _ in slow_test_warning._PENDING] == [
        "warm::hooked", "warm::failing"]
    # each filled cache is collected and frozen, so later collections skip it (#1093 run 1:
    # unfrozen, a gc.collect()-heavy test went from 4 s to 21.5 s)
    assert gc_calls == ["collect", "freeze"] * 2
    slow_test_warning.warm_shared_caches(_item(plain, guard=True))
    slow_test_warning.warm_shared_caches(_item(plain, guard=True))
    assert filled == [True], "the first guard of the process fills it, once"


def test_the_repository_conftest_warms_a_budgeted_run_before_each_test_protocol() -> None:
    """The wiring: the repository's conftest (not only ``-p``, which the inner run pins)
    calls the warm-up from a ``pytest_runtest_protocol`` wrapper, outside the timed
    phases, and only when the budget is set."""
    import inspect

    from tests import conftest

    source = inspect.getsource(conftest.pytest_runtest_protocol)
    assert "slow_test_warning.warm_shared_caches(item)" in source
    assert "budget_seconds(item.config) is not None" in source
    assert conftest.pytest_runtest_protocol.pytest_impl["wrapper"] is True


@pytest.mark.parametrize("text", ["nan", "inf", "-inf", "0", "-1", "twenty", ""])
def test_the_budget_must_be_a_finite_number_of_seconds_above_zero(text: str) -> None:
    import argparse

    with pytest.raises(argparse.ArgumentTypeError):
        slow_test_warning.budget_value(text)


def test_a_budget_value_is_parsed() -> None:
    assert slow_test_warning.budget_value("20") == 20.0
    assert slow_test_warning.budget_value("0.5") == 0.5


def _warm_report(label: str, seconds: float, reason, node: str = "a.py::first"):
    return _report(node, 0.1, when="setup",
                   properties=[(slow_test_warning.WARM_PROPERTY, (label, seconds, reason))])


def test_a_warm_up_is_held_to_the_budget_unless_its_module_gives_a_reason() -> None:
    plugin = SlowTestWarning(180.0, budget=20.0, ceiling=1.0)
    plugin.pytest_runtest_logreport(_warm_report("warm::fast", 3.0, None))
    plugin.pytest_runtest_logreport(_warm_report("warm::slow", 25.0, None))
    plugin.pytest_runtest_logreport(_warm_report("warm::named", 40.0, "parses every file once"))
    plugin.pytest_runtest_logreport(_warm_report("warm::blank", 1.0, "   "))
    assert plugin.warm_ups == [("warm::fast", 3.0), ("warm::slow", 25.0), ("warm::named", 40.0),
                               ("warm::blank", 1.0)]
    assert plugin.over_budget == [("warm::slow", 25.0)]
    assert plugin.bad_warm_reasons == ["warm::blank: WARM_REASON has no reason"]
    session = _session(pytest.ExitCode.OK)
    plugin.pytest_sessionfinish(session)
    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED


def test_a_warm_up_is_reported_as_a_duration_line_without_a_budget() -> None:
    from scripts.measure_test_suite_latency import DURATION_LINE

    plugin = SlowTestWarning(180.0)
    plugin.pytest_runtest_logreport(_warm_report("warm::tests.unit.test_x", 7.25, None))
    assert plugin.over_budget == [] and plugin.bad_warm_reasons == []
    terminal = _Terminal()
    plugin.pytest_terminal_summary(terminal)
    assert terminal.sections == ["warm-ups of shared caches (#1059)"]
    match = DURATION_LINE.match(terminal.lines[0].strip())
    assert match and match.group("node") == "warm::tests.unit.test_x"
    assert float(match.group("secs")) == 7.25


def test_the_over_budget_line_of_a_warm_up_names_its_own_allowance() -> None:
    line = over_budget_line("warm::source index", 31.0, 20.0, github=False)
    assert "WARM_REASON" in line and "slow_ok" not in line


def test_slow_ok_ceiling_enforces_upper_bound_and_rejects_bad_values() -> None:
    """#1092: slow_ok(reason=..., ceiling=N) still fails when a test exceeds N seconds."""
    from tests.slow_test_warning import CEILING_PROPERTY, OK_PROPERTY, ceiling_problem

    assert ceiling_problem(None) is not None
    assert ceiling_problem(60) is None
    assert ceiling_problem(12.5) is None
    for bad in (0, -5, float("nan"), float("inf"), True, "60", 10**400):
        assert ceiling_problem(bad) is not None

    plugin = SlowTestWarning(180.0, budget=20.0)
    # Under ceiling -> allowed
    plugin.pytest_runtest_logreport(
        _report("a.py::within", 35.0, when="call",
                properties=[(OK_PROPERTY, "renders many real views"), (CEILING_PROPERTY, 45.0)])
    )
    plugin.pytest_runtest_logreport(_report("a.py::within", 0.1, when="teardown"))
    # Over ceiling -> flagged as over budget with ceiling as the reported limit
    plugin.pytest_runtest_logreport(
        _report("a.py::tripled", 50.0, when="call",
                properties=[(OK_PROPERTY, "renders many real views"), (CEILING_PROPERTY, 45.0)])
    )
    plugin.pytest_runtest_logreport(_report("a.py::tripled", 0.1, when="teardown"))
    assert plugin.over_budget == [("a.py::tripled", 50.1)]
    terminal = _Terminal()
    plugin.pytest_terminal_summary(terminal)
    assert any("45 s" in line and "a.py::tripled" in line for line in terminal.lines)


def _module_function_graph(tree: object) -> tuple[dict[str, object], dict[str, set[str]]]:
    """Return ``(top_level_funcs, direct_local_calls)`` for a parsed module."""
    import ast

    assert isinstance(tree, ast.Module)
    funcs: dict[str, object] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs[node.name] = node
    calls: dict[str, set[str]] = {}
    for name, fn in funcs.items():
        assert isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
        called = {
            n.func.id
            for n in ast.walk(fn)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in funcs
        }
        calls[name] = called
    return funcs, calls


def _reachable_local_functions(roots: set[str], calls: dict[str, set[str]]) -> set[str]:
    seen = set(roots)
    stack = list(roots)
    while stack:
        cur = stack.pop()
        for nxt in calls.get(cur, ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def _undeclared_shared_caches_in_tree(tree: object, rel: str) -> list[str]:
    import ast

    assert isinstance(tree, ast.Module)
    funcs, local_calls = _module_function_graph(tree)
    cached_zero_arg: set[str] = set()
    has_warm_hook = "warm_shared_caches" in funcs
    tests_by_node: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("test_"):
                tests_by_node.append(node)
            args = node.args
            is_zero_arg = (
                not args.args and not args.posonlyargs and not args.kwonlyargs
                and args.vararg is None and args.kwarg is None
            )
            if is_zero_arg and any(_is_cache_decorator(d) for d in node.decorator_list):
                cached_zero_arg.add(node.name)
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test_"):
                    tests_by_node.append(item)
    if not cached_zero_arg or has_warm_hook:
        return []
    missing: list[str] = []
    for cache_fn in sorted(cached_zero_arg):
        callers = 0
        for fn in tests_by_node:
            direct = {
                n.func.id
                for n in ast.walk(fn)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in funcs
            }
            if cache_fn in _reachable_local_functions(direct, local_calls):
                callers += 1
        if callers >= 2:
            missing.append(f"{rel}: {cache_fn}() called by {callers} tests without warm_shared_caches()")
    return missing


@pytest.mark.guard
def test_zero_arg_shared_caches_declare_warm_shared_caches() -> None:
    """#1092: a test module with a zero-arg @functools.cache/@lru_cache used by >=2 tests
    (directly or through local helpers) must define warm_shared_caches()."""
    from tests import source_index

    repo_root = Path(__file__).resolve().parents[2]
    missing: list[str] = []
    for path in source_index.files("tests", "test_*.py"):
        rel = path.relative_to(repo_root).as_posix()
        missing.extend(_undeclared_shared_caches_in_tree(source_index.tree(path), rel))
    assert not missing, "Undeclared shared caches:\n  " + "\n  ".join(missing)


def _is_cache_decorator(decorator: object) -> bool:
    import ast

    node = decorator.func if isinstance(decorator, ast.Call) else decorator
    if isinstance(node, ast.Name):
        return node.id in {"cache", "lru_cache"}
    if isinstance(node, ast.Attribute):
        return node.attr in {"cache", "lru_cache"}
    return False


def _impure_warm_hooks_in_tree(tree: object, rel: str) -> list[str]:
    import ast

    assert isinstance(tree, ast.Module)
    funcs, local_calls = _module_function_graph(tree)
    if "warm_shared_caches" not in funcs:
        return []
    forbidden_imports = (
        "PyQt6",
        "open_garden_planner.config.settings",
        "open_garden_planner.app.settings",
    )
    forbidden_call_modules = (
        *forbidden_imports,
        "requests",
        "httpx",
        "aiohttp",
        "urllib.request",
        "urllib3",
        "http.client",
        "socket",
    )
    forbidden_calls = frozenset({
        "QApplication", "QWidget", "QMainWindow", "QGraphicsScene", "QGraphicsView",
        "QPushButton", "QDialog", "QSettings", "get_settings", "AppSettings",
        "urlopen", "create_connection",
    })

    # Resolve module-level import aliases so aliased imports like
    # `from PyQt6.QtWidgets import QPushButton as Button` or `import requests as req`
    # are caught when called inside warm_shared_caches() or its local helpers.
    module_aliases: dict[str, str] = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                local = alias.asname or alias.name.split(".")[0]
                module_aliases[local] = alias.name
        elif isinstance(stmt, ast.ImportFrom) and stmt.module:
            for alias in stmt.names:
                local = alias.asname or alias.name
                module_aliases[local] = f"{stmt.module}.{alias.name}"

    def _matches_prefix(dotted: str, prefixes: tuple[str, ...]) -> bool:
        return any(dotted == f or dotted.startswith(f + ".") for f in prefixes)

    def _resolve_target(node: ast.expr, aliases: dict[str, str]) -> str:
        parts: list[str] = []
        cur: ast.expr = node
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(aliases.get(cur.id, cur.id))
            parts.reverse()
            return ".".join(parts)
        return ""

    offenders: list[str] = []
    for fn_name in sorted(_reachable_local_functions({"warm_shared_caches"}, local_calls)):
        fn = funcs[fn_name]
        assert isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
        local_aliases = dict(module_aliases)
        for sub in ast.walk(fn):
            if isinstance(sub, ast.Import):
                for alias in sub.names:
                    local = alias.asname or alias.name.split(".")[0]
                    local_aliases[local] = alias.name
            elif isinstance(sub, ast.ImportFrom) and sub.module:
                for alias in sub.names:
                    local = alias.asname or alias.name
                    local_aliases[local] = f"{sub.module}.{alias.name}"
        for sub in ast.walk(fn):
            if isinstance(sub, ast.Import):
                for alias in sub.names:
                    if _matches_prefix(alias.name, forbidden_imports):
                        offenders.append(f"{rel}:{sub.lineno}: forbidden import {alias.name!r}")
            elif isinstance(sub, ast.ImportFrom) and sub.module:
                if _matches_prefix(sub.module, forbidden_imports):
                    offenders.append(f"{rel}:{sub.lineno}: forbidden import from {sub.module!r}")
            elif isinstance(sub, ast.Call):
                resolved = _resolve_target(sub.func, local_aliases)
                leaf = resolved.rsplit(".", 1)[-1] if resolved else ""
                if leaf in forbidden_calls or _matches_prefix(resolved, forbidden_call_modules):
                    offenders.append(f"{rel}:{sub.lineno}: forbidden call {resolved or leaf}()")
    return offenders


@pytest.mark.guard
def test_warm_shared_caches_hooks_are_pure() -> None:
    """#1092: warm_shared_caches() (and local helpers it calls) runs outside every
    fixture and must not touch Qt, settings, or perform network calls."""
    from tests import source_index

    repo_root = Path(__file__).resolve().parents[2]
    offenders: list[str] = []
    for path in source_index.files("tests", "test_*.py"):
        rel = path.relative_to(repo_root).as_posix()
        offenders.extend(_impure_warm_hooks_in_tree(source_index.tree(path), rel))
    assert not offenders, "Impure warm_shared_caches() hook(s):\n  " + "\n  ".join(offenders)


def test_shared_cache_and_purity_guards_follow_local_helpers() -> None:
    """#1092 review: both guards detect indirect calls through local helpers."""
    import ast

    cache_tree = ast.parse(
        "import functools\n"
        "@functools.cache\n"
        "def _heavy(): return 1\n"
        "def _helper(): return _heavy()\n"
        "def test_a(): assert _helper() == 1\n"
        "def test_b(): assert _helper() == 1\n"
    )
    assert _undeclared_shared_caches_in_tree(cache_tree, "tests/test_x.py") == [
        "tests/test_x.py: _heavy() called by 2 tests without warm_shared_caches()"
    ]

    impure_tree = ast.parse(
        "def _build_button():\n"
        "    return QPushButton('x')\n"
        "def warm_shared_caches():\n"
        "    _build_button()\n"
    )
    impure = _impure_warm_hooks_in_tree(impure_tree, "tests/test_y.py")
    assert len(impure) == 1 and "QPushButton()" in impure[0]

    aliased_tree = ast.parse(
        "from PyQt6.QtWidgets import QPushButton as Button\n"
        "import requests as req\n"
        "def warm_shared_caches():\n"
        "    Button('x')\n"
        "    req.get('https://example.invalid')\n"
    )
    aliased = _impure_warm_hooks_in_tree(aliased_tree, "tests/test_z.py")
    assert len(aliased) == 2
    assert any("QPushButton" in msg for msg in aliased)
    assert any("requests.get" in msg for msg in aliased)

    local_alias_tree = ast.parse(
        "def warm_shared_caches():\n"
        "    import requests as req\n"
        "    req.get('https://example.invalid')\n"
    )
    local_aliased = _impure_warm_hooks_in_tree(local_alias_tree, "tests/test_local.py")
    assert len(local_aliased) == 1 and "requests.get" in local_aliased[0]


def test_slow_ok_ceiling_handles_none_and_huge_int_without_raising() -> None:
    """#1092 Round 2: ceiling=None and oversized integers are rejected cleanly."""
    from tests.slow_test_warning import ceiling_problem

    assert ceiling_problem(None) is not None
    assert ceiling_problem(10**400) is not None
    assert ceiling_problem(30) is None
