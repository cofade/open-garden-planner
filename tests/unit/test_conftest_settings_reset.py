"""Positive controls for the settings resets in tests/conftest.py (#1056).

`_reset_app_settings` skips its reset after a test that built no store through
`create_qsettings()`, and on Windows its reset before a test changes nothing when the
store already holds exactly the guard values. Both skips go quiet without a sound: a
third root fixture that calls the counted factory makes every test count, and a clean
check that reads the wrong store skips a reset that was needed. These tests fail
instead. The child-session test at the end pins what the two resets must still do
across tests.
"""

from __future__ import annotations

import functools
import json
import os
import subprocess
import sys
from pathlib import Path

import open_garden_planner.app.settings as settings_module
from tests.conftest import ACTIVE_COUNTER, _uncounted_store, guard_store_values


def _builds() -> int:
    return ACTIVE_COUNTER["wrapper"].builds  # type: ignore[union-attr]


def test_the_root_fixtures_build_no_counted_store(qtbot) -> None:
    """Every autouse fixture has set up by now; none of them may have counted."""
    assert _builds() == 0, (
        "an autouse fixture built a store through the counted create_qsettings(); "
        "every test now pays the teardown reset again. Build it with "
        "tests.conftest._uncounted_store() instead (#1056)."
    )


def test_the_counter_is_installed_over_the_product_factory(qtbot) -> None:
    assert settings_module.create_qsettings is ACTIVE_COUNTER["wrapper"]
    wrapped = ACTIVE_COUNTER["factory"]
    assert wrapped.__module__ == "open_garden_planner.config.settings"  # type: ignore[union-attr]
    assert wrapped.__qualname__ == "create_qsettings"  # type: ignore[union-attr]


def test_a_store_built_by_the_test_is_counted(qtbot) -> None:
    settings_module.create_qsettings()
    settings_module.create_qsettings()
    assert _builds() == 2


def test_the_uncounted_store_builds_through_a_test_redirect(qtbot, monkeypatch) -> None:
    """A redirect of the product factory is honoured, not stepped past."""
    real = ACTIVE_COUNTER["factory"]
    calls: list[int] = []

    @functools.wraps(real)  # type: ignore[arg-type]
    def redirect():
        calls.append(1)
        return real()  # type: ignore[operator]

    monkeypatch.setattr(settings_module, "create_qsettings", redirect)
    _uncounted_store()
    assert calls == [1]


def test_a_redirect_that_wraps_the_counter_is_not_taken_for_it(qtbot, monkeypatch) -> None:
    """`functools.wraps` copies the counter's attributes into the redirect. Only the
    wrapper itself, by identity, may be stepped past."""
    counter = settings_module.create_qsettings
    calls: list[int] = []

    @functools.wraps(counter)
    def redirect():
        calls.append(1)
        return counter()

    monkeypatch.setattr(settings_module, "create_qsettings", redirect)
    _uncounted_store()
    assert calls == [1]
    assert _builds() == 1  # the redirect went through the counter


# ── Across tests: a child session, because only there is "the next test" certain ──
# xdist's worksteal may hand two tests of one file to two workers, so an order between
# tests of THIS session proves nothing. The child loads the root conftest as a plug-in
# and runs its cases in file order at -n 0 (#921: a nested run names its worker count).
# Its own conftest records, for each test, the store after teardown and the removes,
# writes and syncs that the set-up phase made.

_CHILD_TESTS = '''
import open_garden_planner.app.settings as settings_module
from tests.conftest import _uncounted_store, guard_store_values


def _own_store():
    store = _uncounted_store()
    store.setFallbacksEnabled(False)
    return store


def _assert_own_store_is_exactly_the_guards():
    store = _own_store()
    assert sorted(store.allKeys()) == sorted(guard_store_values())
    assert all(store.value(key) in (False, "false") for key in guard_store_values())


def test_01_builds_a_counted_store_and_leaves_a_stray(qtbot):
    settings_module.create_qsettings().setValue("stray/counted", 1)


def test_02_leaves_a_stray_past_the_counter_like_a_crashed_session(qtbot):
    _uncounted_store().setValue("stray/crashed", 1)


def test_03_starts_clean(qtbot):
    _assert_own_store_is_exactly_the_guards()


def test_04_clean_set_up_changes_nothing(qtbot):
    _assert_own_store_is_exactly_the_guards()


def test_05_changes_one_guard_and_removes_the_other(qtbot):
    keys = list(guard_store_values())
    store = _uncounted_store()
    store.setValue(keys[0], True)
    store.remove(keys[1])


def test_06_starts_with_both_guards_repaired(qtbot):
    _assert_own_store_is_exactly_the_guards()


def test_07_leaves_the_guards_only_at_organization_level(qtbot, monkeypatch):
    monkeypatch.setattr(settings_module, "APPLICATION_NAME", "")
    organization = _uncounted_store()
    for key, value in guard_store_values().items():
        organization.setValue(key, value)
    organization.sync()
    monkeypatch.undo()
    own = _own_store()
    for key in guard_store_values():
        own.remove(key)
    assert own.allKeys() == []


def test_08_starts_with_its_own_guards_written(qtbot):
    _assert_own_store_is_exactly_the_guards()


def test_09_last(qtbot):
    pass
'''

_CHILD_CONFTEST = r'''
import json
import os

import pytest

import open_garden_planner.app.settings as settings_module
import tests.conftest as root

# The child's own organization, so that the organization-level store test 07 writes
# into is this child's alone and never one that another pytest process falls back to.
root.TEST_ORGANIZATION = os.environ["OGP_1056_ORGANIZATION"]
settings_module.ORGANIZATION_NAME = root.TEST_ORGANIZATION

COUNTS = {"remove": 0, "setValue": 0, "sync": 0}


class _Spy:
    """A store whose removes, writes and syncs are counted; the rest is forwarded."""

    def __init__(self, store):
        self._store = store

    def __getattr__(self, name):
        attribute = getattr(self._store, name)
        if name in COUNTS:
            def counted(*args, **kwargs):
                COUNTS[name] += 1
                return attribute(*args, **kwargs)
            return counted
        return attribute


_product = settings_module.create_qsettings
settings_module.create_qsettings = lambda: _Spy(_product())
SETUP = {}


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    for name in COUNTS:
        COUNTS[name] = 0
    try:
        return (yield)
    finally:
        SETUP[item.name] = dict(COUNTS)


def pytest_runtest_logreport(report):
    if report.when != "teardown":
        return
    store = _product()
    store.setFallbacksEnabled(False)
    name = report.nodeid.split("::")[-1]
    with open(os.environ["OGP_1056_RECORD"], "a", encoding="utf-8") as handle:
        handle.write(json.dumps([name, sorted(store.allKeys()), SETUP.get(name)]) + "\n")
'''

_CHILD_CASES = [line.split("(")[0][4:] for line in _CHILD_TESTS.splitlines()
                if line.startswith("def test_")]


def _child_environment(tmp_path: Path, record: Path, organization: str) -> dict[str, str]:
    """This process's environment without pytest's own controls: an inherited
    PYTEST_ADDOPTS (`-k`, `-m`, `-x`, `--lf`) or PYTEST_PLUGINS would change what the
    child runs, and the child would still report success."""
    repo = Path(__file__).resolve().parents[2]
    env = {name: value for name, value in os.environ.items() if not name.startswith("PYTEST_")}
    env.update(OGP_1056_RECORD=str(record), OGP_1056_ORGANIZATION=organization,
               PYTHONPATH=os.pathsep.join([str(repo), str(repo / "src")]))
    return env


def _remove_organization(organization: str) -> None:
    """The child's organization-level store, written by its test 07 (Windows registry;
    on Linux it lives in the child's own temporary data root, which is gone already)."""
    if sys.platform != "win32":
        return
    import winreg

    def delete_tree(root: object, path: str) -> None:
        try:
            key = winreg.OpenKey(root, path, 0, winreg.KEY_ALL_ACCESS)
        except FileNotFoundError:
            return
        with key:
            while True:
                try:
                    child = winreg.EnumKey(key, 0)
                except OSError:
                    break
                delete_tree(key, child)
        winreg.DeleteKey(root, path)

    delete_tree(winreg.HKEY_CURRENT_USER, rf"Software\{organization}")


def test_the_resets_across_tests_in_a_child_session(tmp_path) -> None:
    """(a) a key left past the counter, as a crashed session leaves one, is gone
    when the next test starts; (b) after a counted build the teardown reset still
    runs; a changed or missing guard is repaired; guards that exist only at
    organization level do not pass for this process's own; and on Windows a clean
    set-up makes no remove, no write and no sync."""
    (tmp_path / "test_child.py").write_text(_CHILD_TESTS, encoding="utf-8")
    (tmp_path / "conftest.py").write_text(_CHILD_CONFTEST, encoding="utf-8")
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    record = tmp_path / "record.jsonl"
    organization = f"cofade_test_1056_child_{os.getpid()}"
    try:
        child = subprocess.run(
            [sys.executable, "-m", "pytest", "test_child.py", "-q", "-n", "0",
             "-c", str(tmp_path / "pytest.ini"), "--rootdir", str(tmp_path),
             "-p", "no:cacheprovider", "-p", "tests.conftest"],
            cwd=tmp_path, env=_child_environment(tmp_path, record, organization),
            capture_output=True, text=True, timeout=300, check=False)
    finally:
        _remove_organization(organization)
    output = child.stdout[-3000:] + child.stderr[-3000:]
    assert child.returncode == 0, output
    assert f"{len(_CHILD_CASES)} passed" in child.stdout, output
    rows = [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()]
    assert [name for name, _, _ in rows] == _CHILD_CASES, output
    after = {name: keys for name, keys, _ in rows}
    setup = {name: counts for name, _, counts in rows}
    clean = sorted(guard_store_values())
    assert after == {
        "test_01_builds_a_counted_store_and_leaves_a_stray": clean,  # (b) the reset ran
        "test_02_leaves_a_stray_past_the_counter_like_a_crashed_session":
            sorted([*clean, "stray/crashed"]),  # the skip: nothing counted, no reset
        "test_03_starts_clean": clean,  # (a) is test 03's own assertion
        "test_04_clean_set_up_changes_nothing": clean,
        "test_05_changes_one_guard_and_removes_the_other": [clean[0]],
        "test_06_starts_with_both_guards_repaired": clean,
        "test_07_leaves_the_guards_only_at_organization_level": [],
        "test_08_starts_with_its_own_guards_written": clean,
        # The last test's teardown also runs the session finaliser, whose clear()
        # removes this process's key: an empty store, not a reset of this fixture.
        "test_09_last": [],
    }, output
    repaired = ("test_03_starts_clean", "test_06_starts_with_both_guards_repaired",
                "test_08_starts_with_its_own_guards_written")
    for name in repaired:
        assert setup[name]["setValue"] == len(clean) and setup[name]["sync"] == 1, (name, setup)
    if sys.platform == "win32":
        assert setup["test_04_clean_set_up_changes_nothing"] == {
            "remove": 0, "setValue": 0, "sync": 0}, setup
