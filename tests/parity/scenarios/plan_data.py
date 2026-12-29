"""Parity scenarios: plan data (``agent_api/tools/plan_data.py``, #821).

Task status, propagation dates, crop-rotation records, amendment preferences and the
shopping list. The dates are relative to today: the plan day of a harness is the wall
day, and a snooze must lie after it.
"""

from __future__ import annotations

import datetime

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import bed, plant, rectangle

UNKNOWN = "00000000-0000-0000-0000-000000000000"
#: A fixed plan day (pinned into the harness clock by the task set-ups): the
#: scenario must not drift when the suite runs across midnight.
TODAY = datetime.date(2026, 6, 15)
TOMATO = "solanum lycopersicum"
FROST = {"last_spring_frost": "04-20", "first_fall_frost": "10-20"}
RECORD = {"year": 2025, "season": "spring", "species_name": "Solanum tuberosum",
          "common_name": "Potato", "family": "Solanaceae", "nutrient_demand": "heavy"}
SOW = {"species_key": TOMATO, "step_id": "indoor_sow",
       "start": "2027-02-20", "end": "2027-03-05"}


def _in(days: int) -> str:
    return (TODAY + datetime.timedelta(days=days)).isoformat()


# -- tasks ---------------------------------------------------------------------------


def _tasks(h: Harness, bag: Bag) -> None:
    """A manual task, a succession task (dismissible), a calendar task and a propagation
    task (neither can be dismissed): ``bag["manual"]``, ``["succession"]``, ``["calendar"]``,
    ``["propagation"]``."""
    h.app._sim_clock.set_date(TODAY)
    bed(h, bag)
    plant(h, bag)
    h.project.set_location({"latitude": 50.0, "longitude": 8.0, "frost_dates": FROST})
    h.setup("set_succession_plan", {
        "bed_id": bag["bed"], "year": TODAY.year,
        "entries": [{"species_key": "lactuca sativa", "common_name": "Lettuce",
                     "start_date": _in(2), "end_date": _in(40), "notes": ""}],
    })
    bag["manual"] = h.setup("add_manual_task", {"title": "Order seed", "date": _in(5)})["task_id"]
    listed = h.setup("get_tasks", {"from_date": _in(-30), "to_date": _in(400),
                                   "today": TODAY.isoformat()})["tasks"]
    for source in ("succession", "calendar", "propagation"):
        bag[source] = next(t["task_id"] for t in listed if t["source"] == source)


def _task_done(h: Harness, bag: Bag) -> None:
    _tasks(h, bag)
    h.setup("set_task_status", {"task_id": bag["manual"], "status": "done"})


def _task_snoozed(h: Harness, bag: Bag) -> None:
    _tasks(h, bag)
    h.setup("set_task_status", {"task_id": bag["manual"], "status": "snoozed",
                                "snooze_until": _in(10)})


def _check_done(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["status"] == "done" and value["done_date"] == TODAY.isoformat()
    assert h.project.task_states[value["task_id"]]["status"] == "done"


def _check_snoozed(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["status"] == "snoozed" and value["snooze_until"] == _in(3)
    assert h.project.task_states[value["task_id"]] == {"status": "open",
                                                       "snooze_until": _in(3)}


# -- propagation ---------------------------------------------------------------------


def _tomato(h: Harness, bag: Bag) -> None:
    plant(h, bag)
    h.project.set_location({"latitude": 50.0, "longitude": 8.0, "frost_dates": FROST})


def _tomato_with_dates(h: Harness, bag: Bag) -> None:
    _tomato(h, bag)
    h.setup("set_propagation_dates", SOW)


def _check_dates(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert (value["species_key"], value["step_id"]) == (TOMATO, "indoor_sow")
    assert h.project.propagation_overrides == {
        TOMATO: {"indoor_sow": {"start": value["start"], "end": value["end"]}}}


def _check_dates_read(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["overrides"] == [
        {"species_key": TOMATO, "step_id": "indoor_sow", "start": SOW["start"], "end": SOW["end"]}
    ]


def _check_dates_empty(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["overrides"] == []


def _check_reset(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["start"] is None and h.project.propagation_overrides == {}


# -- crop rotation -------------------------------------------------------------------


def _bed_with_records(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    h.setup("set_planting_records", {"bed_id": bag["bed"], "records": [RECORD]})


def _two_beds_with_records(h: Harness, bag: Bag) -> None:
    _bed_with_records(h, bag)
    bed(h, bag, "other", x=1200.0)
    h.setup("set_planting_records", {"bed_id": bag["other"],
                                     "records": [{**RECORD, "common_name": "Kale"}]})


def _check_listed(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert [r["common_name"] for r in value["records"]] == ["Potato"]
    assert value["records"][0]["bed_id"] == bag["bed"]


def _check_all_listed(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["bed_id"] is None
    assert {r["common_name"] for r in value["records"]} == {"Potato", "Kale"}


def _check_records_set(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert (value["removed"], value["added"]) == (0, 1)
    assert [r["common_name"] for r in value["records"]] == ["Potato"]
    assert h.project.crop_rotation["records"][0]["area_id"] == bag["bed"]


def _check_other_bed_kept(h: Harness, bag: Bag, result: Result) -> None:
    rows = h.project.crop_rotation["records"]
    assert [r["common_name"] for r in rows if r["area_id"] == bag["other"]] == ["Kale"]
    assert not [r for r in rows if r["area_id"] == bag["bed"]]


# -- amendments ----------------------------------------------------------------------


def _first_amendment(h: Harness, bag: Bag) -> None:
    amendments = h.setup("get_amendment_preferences")["amendments"]
    bag["amendment"], bag["second_amendment"] = (a["amendment_id"] for a in amendments[:2])


def _only_one_amendment(h: Harness, bag: Bag) -> None:
    _first_amendment(h, bag)
    h.setup("set_amendment_preferences", {"enabled_amendment_ids": [bag["amendment"]]})


def _check_allowlist(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["enabled_amendment_ids"] == [bag["amendment"]] and not value["all_enabled"]
    assert h.project.enabled_amendments == [bag["amendment"]]


def _check_all_enabled(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["all_enabled"] and h.project.enabled_amendments is None


def _check_not_organic(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["prefer_organic"] is False and h.project.prefer_organic is False


def _check_preferences(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["all_enabled"] and value["prefer_organic"]
    assert {a["group"] for a in value["amendments"]} <= {"organic", "mineral", "structural"}
    assert value["enabled_amendment_ids"] == [a["amendment_id"] for a in value["amendments"]]


# -- shopping list -------------------------------------------------------------------


def _shopping(h: Harness, bag: Bag) -> None:
    plant(h, bag)
    plant(h, bag, "second", x=700.0)
    rows = h.setup("get_shopping_list")["items"]
    bag["item"] = next(r["item_id"] for r in rows if r["category"] == "plants")


def _priced_item(h: Harness, bag: Bag) -> None:
    _shopping(h, bag)
    h.setup("set_shopping_item", {"item_id": bag["item"], "price": 2.0})


def _check_shopping_rows(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    row = next(r for r in value["items"] if r["item_id"] == bag["item"])
    assert row["quantity"] == 2.0 and row["price_each"] is None and not row["excluded"]
    assert value["grand_total"] is None


def _check_owned(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["excluded"] is True
    assert h.project.is_shopping_item_excluded(bag["item"])


def _check_price(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["price_each"] == 2.5
    assert h.project.shopping_list_prices == {bag["item"]: 2.5}


def _check_price_cleared(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["price_each"] is None and h.project.shopping_list_prices == {}


SCENARIOS: dict[str, Scenario] = {
    # -- reads -----------------------------------------------------------------------
    "list_planting_records": Scenario(
        setup=_two_beds_with_records,
        call=lambda bag: {"bed_id": bag["bed"]},
        check=_check_listed,
        variants=(
            Variant({}, check=_check_all_listed),
        ),
        refusals=(
            Refusal({"bed_id": UNKNOWN}, "exists in this plan"),
            Refusal(lambda bag: {"bed_id": bag["rect"]}, "Crop rotation is recorded for a",
                    setup=lambda h, bag: rectangle(h, bag)),
        ),
    ),
    "get_amendment_preferences": Scenario(call={}, check=_check_preferences),
    "get_shopping_list": Scenario(setup=_shopping, call={}, check=_check_shopping_rows),
    # -- writes ----------------------------------------------------------------------
    "set_task_status": Scenario(
        setup=_tasks,
        call=lambda bag: {"task_id": bag["manual"], "status": "done"},
        check=_check_done,
        variants=(
            Variant(lambda bag: {"task_id": bag["manual"], "status": "snoozed",
                                 "snooze_until": _in(3)}, check=_check_snoozed),
            Variant(lambda bag: {"task_id": bag["succession"], "status": "dismissed"}),
            Variant(lambda bag: {"task_id": bag["calendar"], "status": "done"}),
            Variant(lambda bag: {"task_id": bag["propagation"], "status": "snoozed",
                                 "snooze_until": _in(7)}),
            Variant(lambda bag: {"task_id": bag["manual"], "status": "open"}, setup=_task_done),
            Variant(lambda bag: {"task_id": bag["manual"], "status": "open"},
                    setup=_task_snoozed),
        ),
        refusals=(
            Refusal({"task_id": "no-such-task", "status": "done"}, "No task has id", redo=True),
            Refusal(lambda bag: {"task_id": bag["manual"], "status": "snoozed",
                                 "snooze_until": TODAY.isoformat()},
                    "is not after the plan's current day"),
            Refusal(lambda bag: {"task_id": bag["calendar"], "status": "dismissed"},
                    "task is part of the schedule"),
            Refusal(lambda bag: {"task_id": bag["manual"], "status": "dismissed"},
                    "is removed with delete_manual_task"),
            Refusal(lambda bag: {"task_id": bag["manual"], "status": "done"},
                    "already has the status", setup=_task_done),
            Refusal(lambda bag: {"task_id": bag["manual"], "status": "done",
                                 "snooze_until": _in(3)}, "only goes with status 'snoozed'"),
        ),
    ),
    "get_propagation_dates": Scenario(
        setup=_tomato_with_dates,
        call={},
        check=_check_dates_read,
        variants=(
            Variant({"species_key": TOMATO}, check=_check_dates_read),
            Variant({}, setup=_tomato, check=_check_dates_empty),
        ),
        refusals=(
            Refusal({"species_key": "   "}, "species_key must be a non-empty string"),
        ),
    ),
    "set_propagation_dates": Scenario(
        setup=_tomato,
        call=SOW,
        check=_check_dates,
        variants=(
            Variant({**SOW, "step_id": "transplant", "start": "2027-05-01", "end": "2027-05-01"}),
            Variant({**SOW, "species_key": "  Solanum Lycopersicum "}),
        ),
        refusals=(
            Refusal({**SOW, "start": "2027-03-05", "end": "2027-02-20"},
                    "cannot end before it starts", redo=True),
            Refusal({**SOW, "species_key": "no such plant"},
                    "No plant of the plan has propagation data"),
            Refusal({**SOW, "step_id": "bloom"}, "is not a propagation step"),
            Refusal(SOW, "already has exactly those dates", setup=_tomato_with_dates),
        ),
    ),
    "reset_propagation_dates": Scenario(
        setup=_tomato_with_dates,
        call={"species_key": TOMATO, "step_id": "indoor_sow"},
        check=_check_reset,
        refusals=(
            Refusal({"species_key": TOMATO, "step_id": "prick_out"},
                    "has no stored dates for that step", redo=True),
        ),
    ),
    "set_planting_records": Scenario(
        setup=bed,
        call=lambda bag: {"bed_id": bag["bed"], "records": [RECORD]},
        check=_check_records_set,
        variants=(
            Variant(lambda bag: {"bed_id": bag["bed"], "records": []},
                    setup=_two_beds_with_records, check=_check_other_bed_kept),
            Variant(lambda bag: {"bed_id": bag["bed"],
                                 "records": [RECORD, {**RECORD, "year": 2024, "season": "fall",
                                                      "common_name": "Bean",
                                                      "nutrient_demand": "fixer"}]},
                    setup=_bed_with_records),
        ),
        refusals=(
            Refusal({"bed_id": UNKNOWN, "records": [RECORD]}, "exists in this plan", redo=True),
            Refusal(lambda bag: {"bed_id": bag["rect"], "records": [RECORD]},
                    "Crop rotation is recorded for a", setup=lambda h, bag: rectangle(h, bag)),
            Refusal(lambda bag: {"bed_id": bag["bed"], "records": [{**RECORD, "season": "monsoon"}]},
                    "is not one of spring, summer, fall, winter"),
            Refusal(lambda bag: {"bed_id": bag["bed"], "records": [RECORD]},
                    "already has exactly those records", setup=_bed_with_records),
        ),
    ),
    "set_amendment_preferences": Scenario(
        setup=_first_amendment,
        call=lambda bag: {"enabled_amendment_ids": [bag["amendment"]], "prefer_organic": True},
        check=_check_allowlist,
        variants=(
            Variant({"prefer_organic": False}, check=_check_not_organic),
            Variant({"enabled_amendment_ids": None}, setup=_only_one_amendment,
                    check=_check_all_enabled),
        ),
        refusals=(
            Refusal({"enabled_amendment_ids": ["no-such-substance"]}, "Unknown amendment id",
                    redo=True),
            Refusal({}, "Pass enabled_amendment_ids (a list"),
            Refusal({"prefer_organic": True}, "already are as asked"),
        ),
    ),
    "set_shopping_item": Scenario(
        setup=_shopping,
        call=lambda bag: {"item_id": bag["item"], "excluded": True},
        check=_check_owned,
        variants=(
            Variant(lambda bag: {"item_id": bag["item"], "price": 2.5}, check=_check_price),
            Variant(lambda bag: {"item_id": bag["item"], "clear_price": True},
                    setup=_priced_item, check=_check_price_cleared),
        ),
        refusals=(
            Refusal({"item_id": "plant:nothing", "excluded": True}, "No shopping-list item has id",
                    redo=True),
            Refusal(lambda bag: {"item_id": bag["item"], "price": -1}, "is negative. Use 0"),
            Refusal(lambda bag: {"item_id": bag["item"], "excluded": False},
                    "already is as asked"),
        ),
    ),
}
