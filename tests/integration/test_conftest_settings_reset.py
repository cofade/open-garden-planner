"""The integration directory's half of tests/unit/test_conftest_settings_reset.py (#1056).

`tests/integration/conftest.py` adds its own autouse fixtures. If one of them built a
store through the counted `create_qsettings()`, every integration test would pay the
teardown reset again and no unit test would notice.
"""

from __future__ import annotations

from tests.conftest import ACTIVE_COUNTER


def test_the_integration_autouse_fixtures_build_no_counted_store(qtbot) -> None:
    assert ACTIVE_COUNTER["wrapper"].builds == 0, (  # type: ignore[union-attr]
        "an autouse fixture built a store through the counted create_qsettings(); "
        "build it with tests.conftest._uncounted_store() instead (#1056)."
    )
