"""Parity scenarios: the shared sun clock (``agent_api/tools/sun_clock.py``, #824)."""

from __future__ import annotations

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant

BERLIN = {"latitude": 52.52, "longitude": 13.405, "timezone": "Europe/Berlin"}


def _berlin(h: Harness, bag: Bag) -> None:
    h.setup("set_garden_location", BERLIN)


def _check_read(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["animation"]["mode"] in ("day", "year") and value["tour_recording"] is False


def _check_clock(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert (value["date"], value["time"]) == ("2026-06-21", "12:00")
    assert h.app._sim_clock.plan_date.isoformat() == "2026-06-21"
    assert h.setup("get_sun_clock")["date"] == "2026-06-21"


def _check_animation(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["animation"] == {"running": True, "mode": "year", "speed": "fast"}
    h.setup("set_sun_clock", {"animate": False, "animation_mode": "day",
                              "animation_speed": "normal"})
    assert h.setup("get_sun_clock")["animation"]["running"] is False


def _check_map(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["hours_of_sun_map"] is True and h.app._live_sun_map.enabled
    h.setup("set_sun_clock", {"hours_of_sun_map": False})
    assert not h.app._live_sun_map.enabled


SCENARIOS: dict[str, Scenario] = {
    "get_sun_clock": Scenario(call={}, check=_check_read),
    "set_sun_clock": Scenario(
        call={"date": "2026-06-21", "time": "12:00"},
        check=_check_clock,
        variants=(
            Variant({"animate": True, "animation_mode": "year", "animation_speed": "fast"},
                    check=_check_animation),
            Variant({"hours_of_sun_map": True}, setup=_berlin, check=_check_map),
        ),
        refusals=(
            Refusal({}, "there is nothing to change otherwise", redo=True),
            Refusal({"date": "1970-12-31"}, "The date must lie between"),
            Refusal({"time": "25:00"}, "Use 24-hour HH:MM"),
            Refusal({"hours_of_sun_map": True}, "needs a garden location"),
            Refusal({"animation_speed": "warp"}, "animation_speed must be one of"),
        ),
    ),
}
