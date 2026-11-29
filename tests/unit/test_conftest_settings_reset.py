"""Positive control for the skipped teardown reset in tests/conftest.py (#1056).

`_reset_app_settings` skips its reset after a test that built no store through
`create_qsettings()`. That skip is what saves one registry `sync()` per test, and it
goes quiet without a sound: a third root fixture that calls the counted factory makes
every test count as a settings user, and the cost comes back with no test failing.
These tests fail instead.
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
