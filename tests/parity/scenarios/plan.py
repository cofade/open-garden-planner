"""Parity scenarios: plan-wide reads (``agent_api/tools/plan.py``)."""

from __future__ import annotations

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Scenario
from tests.parity.scenarios._common import plant, rectangle


def _objects(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)
    plant(h, bag, x=5000.0, y=5000.0)


def _check_summary(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["plant_count"] == 1


def _check_types(h: Harness, bag: Bag, result: Result) -> None:
    assert any(entry["object_type"] == "TREE" for entry in result.value())


def _check_diagnostics(h: Harness, bag: Bag, result: Result) -> None:
    assert isinstance(result.value(), list)


SCENARIOS: dict[str, Scenario] = {
    "get_plan_summary": Scenario(call={}, setup=_objects, check=_check_summary),
    "list_creatable_types": Scenario(call={}, check=_check_types),
    "get_diagnostics": Scenario(call={}, setup=_objects, check=_check_diagnostics),
}
