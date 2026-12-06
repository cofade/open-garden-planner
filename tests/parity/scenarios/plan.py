"""Parity scenarios: plan-wide reads and the georeference (``agent_api/tools/plan.py``)."""

from __future__ import annotations

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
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


#: A hand-set georeference (Berlin), as ``set_georeference`` takes it.
BERLIN = {"origin_lat": 52.52, "origin_lon": 13.405, "origin_x_cm": 100.0, "origin_y_cm": 200.0}
#: Three ground-control pairs that are not collinear, 10 m apart.
POINTS = [
    {"lat": 52.52, "lon": 13.405, "x_cm": 100.0, "y_cm": 200.0},
    {"lat": 52.5209, "lon": 13.405, "x_cm": 100.0, "y_cm": 1200.0},
    {"lat": 52.52, "lon": 13.4064, "x_cm": 1100.0, "y_cm": 200.0},
]
#: Three points on one line, which no affine fit can use.
COLLINEAR = [
    {"lat": 52.52, "lon": 13.405, "x_cm": 100.0, "y_cm": 200.0},
    {"lat": 52.5209, "lon": 13.405, "x_cm": 100.0, "y_cm": 1200.0},
    {"lat": 52.5218, "lon": 13.405, "x_cm": 100.0, "y_cm": 2200.0},
]


def _bare(h: Harness, bag: Bag) -> None:
    """A plan without a georeference (a fresh plan, nothing set up)."""


def _georeferenced(h: Harness, bag: Bag) -> None:
    h.setup("set_georeference", BERLIN)


def _calibrated(h: Harness, bag: Bag) -> None:
    h.setup("calibrate_georeference", {"control_points": POINTS})


def _check_unset(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["configured"] is False


def _check_configured(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["configured"] is True


def _check_set(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["action"] == "set_georeference"
    assert value["georeference"]["origin_lat"] == 52.52


def _check_locked(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["action"] == "set_georeference"
    assert value["georeference"]["fit_north_angle_deg"] == 0.0  # the plan's north now


def _check_cleared(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["action"] == "clear_georeference" and value["georeference"] is None
    assert value["undo_description"] == "Clear plan georeference"


def _check_calibrated(h: Harness, bag: Bag, result: Result) -> None:
    report = result.value()["calibration"]
    assert report["method"] == "similarity" and report["redundancy"] == 2
    assert report["rms_error_cm"] is not None


SCENARIOS.update({
    "get_georeference": Scenario(call={}, check=_check_unset, variants=(
        Variant({}, setup=_georeferenced, check=_check_configured),
    )),
    "set_georeference": Scenario(
        call=BERLIN,
        check=_check_set,
        variants=(
            Variant({**BERLIN, "north_lock": True}, setup=_georeferenced,
                    check=_check_locked),
        ),
        refusals=(
            Refusal({**BERLIN, "origin_lat": 95.0}, "lat out of range [-90, 90]", redo=True),
            Refusal(BERLIN, "already has this georeference; nothing to change",
                    setup=_georeferenced),
        ),
    ),
    "clear_georeference": Scenario(
        call={},
        setup=_georeferenced,
        check=_check_cleared,
        variants=(Variant({}, setup=_calibrated, check=_check_cleared),),
        refusals=(
            Refusal({}, "has no georeference; nothing to clear", setup=_bare, redo=True),
        ),
    ),
    "calibrate_georeference": Scenario(
        call={"control_points": POINTS},
        check=_check_calibrated,
        refusals=(
            Refusal({"control_points": []}, "at least one control point is required"),
            Refusal({"control_points": COLLINEAR, "fit": "affine"}, "collinear or degenerate"),
            Refusal({"control_points": [POINTS[0], POINTS[0], POINTS[1]]},
                    "are at the same GPS position"),
            Refusal({"control_points": [POINTS[0]], "append": True},
                    "are at the same GPS position", setup=_calibrated),
            Refusal({"control_points": POINTS},
                    "already calibrated to exactly this fit; nothing to change",
                    setup=_calibrated),
        ),
    ),
})
