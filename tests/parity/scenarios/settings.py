"""Parity scenarios: app settings (``agent_api/tools/settings.py``, #824)."""

from __future__ import annotations

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant


def _current(h: Harness, key: str) -> object:
    rows = h.setup("get_app_settings")["settings"]
    return next(row["value"] for row in rows if row["key"] == key)


def _remember_labels(h: Harness, bag: Bag) -> None:
    bag["labels"] = _current(h, "show_labels")


def _check_listed(h: Harness, bag: Bag, result: Result) -> None:
    keys = [row["key"] for row in result.value()["settings"]]
    assert "show_scale_bar" in keys and "theme_mode" in keys
    assert not [key for key in keys if key.startswith("agent_api")]


def _check_label_off(h: Harness, bag: Bag, result: Result) -> None:
    assert _current(h, "show_labels") is False
    assert h.scene.labels_enabled is False
    assert h.app._labels_action.isChecked() is False
    h.setup("set_app_setting", {"key": "show_labels", "value": True})  # leave it as found


def _check_theme(h: Harness, bag: Bag, result: Result) -> None:
    assert h.app._dark_theme_action.isChecked()
    h.setup("set_app_setting", {"key": "theme_mode", "value": "system"})


def _check_interval(h: Harness, bag: Bag, result: Result) -> None:
    assert [a.data() for a in h.app._autosave_interval_actions if a.isChecked()] == [10]
    h.setup("set_app_setting", {"key": "autosave_interval_minutes", "value": 5})


SCENARIOS: dict[str, Scenario] = {
    "get_app_settings": Scenario(call={}, check=_check_listed),
    "set_app_setting": Scenario(
        setup=_remember_labels,
        call={"key": "show_labels", "value": False},
        check=_check_label_off,
        variants=(
            Variant({"key": "theme_mode", "value": "dark"}, check=_check_theme),
            Variant({"key": "autosave_interval_minutes", "value": 10}, check=_check_interval),
        ),
        refusals=(
            Refusal({"key": "agent_api_token", "value": "x"}, "is not an adjustable setting",
                    redo=True),
            Refusal({"key": "agent_api_writes_enabled", "value": True},
                    "is not an adjustable setting"),
            Refusal({"key": "show_labels", "value": "yes"}, "is a switch: pass true or false"),
            Refusal({"key": "autosave_interval_minutes", "value": 99},
                    "must be between 1 and 30"),
            Refusal(lambda bag: {"key": "show_labels", "value": bag["labels"]},
                    "nothing to change", setup=_remember_labels),
        ),
    ),
}
