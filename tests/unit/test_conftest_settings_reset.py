"""Positive control for the skipped teardown reset in tests/conftest.py (#1056).

`_reset_app_settings` skips its reset after a test that built no store through
`create_qsettings()`. That skip is what saves one registry `sync()` per test, and it
goes quiet without a sound: a third root fixture that calls the counted factory makes
every test count as a settings user, and the cost comes back with no test failing.
These tests fail instead. The child-session test at the end pins what the two resets
must still do across tests, including the set-up reset that changes nothing on a
clean Windows store.
"""

from __future__ import annotations

import functools

import open_garden_planner.app.settings as settings_module
from tests.conftest import _COUNTED_FACTORY, _uncounted_store


def _builds() -> int:
    return settings_module.create_qsettings.builds  # type: ignore[attr-defined]


def test_the_root_fixtures_build_no_counted_store(qtbot) -> None:
    """Every autouse fixture has set up by now; none of them may have counted."""
    assert _builds() == 0, (
        "an autouse fixture built a store through the counted create_qsettings(); "
        "every test now pays the teardown reset again. Build it with "
        "tests.conftest._uncounted_store() instead (#1056)."
    )


def test_the_counter_wraps_the_product_factory(qtbot) -> None:
    wrapped = getattr(settings_module.create_qsettings, _COUNTED_FACTORY)
    assert wrapped.__module__ == "open_garden_planner.config.settings"
    assert wrapped.__qualname__ == "create_qsettings"


def test_a_store_built_by_the_test_is_counted(qtbot) -> None:
    settings_module.create_qsettings()
    settings_module.create_qsettings()
    assert _builds() == 2


def test_the_uncounted_store_steps_past_the_counter_only(qtbot, monkeypatch) -> None:
    """A redirect built with `functools.wraps` carries `__wrapped__`; the guard
    fixtures' helper must still build through it, not past it."""
    real = getattr(settings_module.create_qsettings, _COUNTED_FACTORY)
    calls: list[int] = []

    @functools.wraps(real)
    def redirect():
        calls.append(1)
        return real()

    monkeypatch.setattr(settings_module, "create_qsettings", redirect)
    _uncounted_store()
    assert calls == [1]


# ── Across tests: a child session, because only there is "the next test" certain ──
# xdist's worksteal may hand two tests of one file to two workers, so an order between
# tests of THIS session proves nothing. The child loads the root conftest as a plug-in
# and runs four tests in file order at -n 0 (#921: a nested run names its worker count).
# A recorder in the child reads the store after each test's teardown has finished.

_CHILD_TESTS = '''
import open_garden_planner.app.settings as settings_module
from tests.conftest import _uncounted_store, guard_store_values


def test_1_builds_a_counted_store_and_leaves_a_stray(qtbot):
    settings_module.create_qsettings().setValue("stray/counted", 1)


def test_2_leaves_a_stray_past_the_counter_like_a_crashed_session(qtbot):
    _uncounted_store().setValue("stray/crashed", 1)


def test_3_starts_clean(qtbot):
    store = _uncounted_store()
    assert sorted(store.allKeys()) == sorted(guard_store_values())


def test_4_touches_nothing(qtbot):
    pass
'''

_CHILD_RECORDER = r'''
import json
import os


def pytest_runtest_logreport(report):
    if report.when != "teardown":
        return
    from tests.conftest import _uncounted_store

    with open(os.environ["OGP_1056_RECORD"], "a", encoding="utf-8") as handle:
        name = report.nodeid.split("::")[-1]
        handle.write(json.dumps([name, sorted(_uncounted_store().allKeys())]) + "\n")
'''


def test_the_resets_across_tests_in_a_child_session(tmp_path) -> None:
    """(a) a key left past the counter, as a crashed session leaves one, is gone
    when the next test starts; (b) after a counted build the teardown reset still
    runs; and the skip itself happens after a test that built no store."""
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    from tests.conftest import guard_store_values

    repo = Path(__file__).resolve().parents[2]
    (tmp_path / "test_child.py").write_text(_CHILD_TESTS, encoding="utf-8")
    (tmp_path / "conftest.py").write_text(_CHILD_RECORDER, encoding="utf-8")
    record = tmp_path / "record.jsonl"
    env = dict(os.environ, OGP_1056_RECORD=str(record),
               PYTHONPATH=os.pathsep.join([str(repo), str(repo / "src")]))
    child = subprocess.run(
        [sys.executable, "-m", "pytest", "test_child.py", "-q", "-n", "0",
         "-p", "no:cacheprovider", "-p", "tests.conftest"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300, check=False)
    assert child.returncode == 0, child.stdout[-3000:] + child.stderr[-3000:]
    after = dict(json.loads(line) for line in record.read_text(encoding="utf-8").splitlines())
    clean = sorted(guard_store_values())
    assert after == {
        "test_1_builds_a_counted_store_and_leaves_a_stray": clean,  # (b) the reset ran
        "test_2_leaves_a_stray_past_the_counter_like_a_crashed_session":
            sorted([*clean, "stray/crashed"]),  # the skip: nothing counted, no reset
        "test_3_starts_clean": clean,  # (a) is test 3's own assertion
        # The last test's teardown also runs the session finaliser, whose clear()
        # removes this process's key: an empty store, not a reset of this fixture.
        "test_4_touches_nothing": [],
    }, child.stdout[-3000:]
