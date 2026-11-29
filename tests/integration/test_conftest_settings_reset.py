"""The integration directory's half of tests/unit/test_conftest_settings_reset.py (#1056).

`tests/integration/conftest.py` adds its own autouse fixtures. If one of them built a
store through the counted `create_qsettings()`, every integration test would pay the
teardown reset again and no unit test would notice.
"""

from __future__ import annotations

import open_garden_planner.app.settings as settings_module


def test_the_integration_autouse_fixtures_build_no_counted_store(qtbot) -> None:
    assert settings_module.create_qsettings.builds == 0, (  # type: ignore[attr-defined]
        "an autouse fixture built a store through the counted create_qsettings(); "
        "build it with tests.conftest._uncounted_store() instead (#1056)."
    )
