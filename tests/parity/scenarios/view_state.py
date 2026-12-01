"""Parity scenarios: view state, selection and tool (``agent_api/tools/view_state.py``, #824)."""

from __future__ import annotations

from uuid import uuid4

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import rectangle

NOTHING = "there is nothing to change otherwise"


def _two_rectangles(h: Harness, bag: Bag) -> None:
    rectangle(h, bag, "a", x=300.0, y=300.0)
    rectangle(h, bag, "b", x=900.0, y=600.0)


def _grouped(h: Harness, bag: Bag) -> None:
    _two_rectangles(h, bag)
    h.setup("group_objects", {"item_ids": [bag["a"], bag["b"]]})
    h.scene.clearSelection()


def _select_a(h: Harness, bag: Bag) -> None:
    _two_rectangles(h, bag)
    h.setup("set_selection", {"item_ids": [bag["a"]]})


def _check_view(h: Harness, bag: Bag, result: Result) -> None:
    state = result.value()
    assert state["tab"] == "plan" and state["active_tool"] == "select"
    assert "grid" in state["toggles"] and "show_scale_bar" in state["toggles"]


def _check_zoom(h: Harness, bag: Bag, result: Result) -> None:
    state = result.value()
    assert abs(state["zoom_factor"] - 2.0) < 1e-6
    assert abs(state["center"]["x"] - 500.0) < 2 and abs(state["center"]["y"] - 400.0) < 2
    assert h.view.zoom_factor == state["zoom_factor"]


def _check_fit(h: Harness, bag: Bag, result: Result) -> None:
    visible = result.value()["visible_rect"]
    assert visible["x"] <= 100 and visible["y"] <= 200
    assert visible["x"] + visible["width"] >= 400 and visible["y"] + visible["height"] >= 400
    assert abs(h.view.zoom_factor - h.view.transform().m11()) < 1e-9


def _check_tab(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["tab"] == "calendar" and h.app._tab_widget.currentIndex() == 1
    h.setup("set_view_state", {"tab": "plan"})


def _check_grid(h: Harness, bag: Bag, result: Result) -> None:
    assert h.view.grid_visible and h.app.grid_action.isChecked()
    h.setup("set_view_state", {"grid": False})


def _check_soil(h: Harness, bag: Bag, result: Result) -> None:
    assert h.view.soil_overlay_visible and h.view.soil_overlay_param == "ph"
    h.setup("set_view_state", {"soil_overlay": False, "soil_parameter": "overall"})


def _check_preview(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["fullscreen_preview"] is True
    h.setup("set_view_state", {"fullscreen_preview": False})


def _check_selected(h: Harness, bag: Bag, result: Result) -> None:
    assert sorted(result.value()["selected_ids"]) == sorted([bag["a"], bag["b"]])
    assert sorted(h.setup("get_selection")["item_ids"]) == sorted([bag["a"], bag["b"]])
    h.scene.clearSelection()


def _check_group(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert len(value["selected_ids"]) == 1 and value["selected_ids"][0] != bag["a"]
    assert value["selected_groups"][0]["requested_id"] == bag["a"]
    h.scene.clearSelection()


def _check_unknown_id(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["selected_ids"] == [] and value["skipped"][0]["reason"] == "not_found"


def _check_get_selection(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["item_ids"] == [bag["a"]]
    h.scene.clearSelection()


def _check_tool(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["tool"] == "measure" and result.value()["previous_tool"] == "select"
    assert h.setup("get_view_state")["active_tool"] == "measure"
    h.setup("set_active_tool", {"tool": "select"})


SCENARIOS: dict[str, Scenario] = {
    "get_view_state": Scenario(call={}, check=_check_view),
    "set_view_state": Scenario(
        call={"zoom": 2.0, "center_x": 500.0, "center_y": 400.0},
        check=_check_zoom,
        variants=(
            Variant({"fit": {"x": 100.0, "y": 200.0, "width": 300.0, "height": 200.0}},
                    check=_check_fit),
            Variant({"tab": "calendar"}, check=_check_tab),
            Variant({"grid": True}, check=_check_grid),
            Variant({"soil_overlay": True, "soil_parameter": "ph"}, check=_check_soil),
            Variant({"fullscreen_preview": True}, check=_check_preview),
        ),
        refusals=(
            Refusal({}, NOTHING, redo=True),
            Refusal({"zoom": 99.0}, "zoom must be between 0.01 and 50"),
            Refusal({"tab": "kitchen"}, "tab must be one of"),
            Refusal({"fit": "plan", "zoom": 2.0}, "fit already sets the zoom and the centre"),
            Refusal({"previous_season": True}, "No previous season is loaded"),
            Refusal({"soil_parameter": "iron"}, "soil_parameter must be one of"),
        ),
    ),
    "get_selection": Scenario(setup=_select_a, call={}, check=_check_get_selection),
    "set_selection": Scenario(
        setup=_two_rectangles,
        call=lambda bag: {"item_ids": [bag["a"], bag["b"]]},
        check=_check_selected,
        variants=(
            Variant(lambda bag: {"item_ids": [bag["a"]]}, setup=_grouped, check=_check_group),
            Variant({"item_ids": [str(uuid4())]}, setup=_two_rectangles,
                    check=_check_unknown_id),
        ),
        refusals=(
            Refusal({"item_ids": ["not-a-uuid"]}, "Not a valid object id", redo=True),
            Refusal({"item_ids": ["00000000-0000-0000-0000-000000000000"] * 1001},
                    "Name at most 1000 objects"),
        ),
    ),
    "set_active_tool": Scenario(
        call={"tool": "measure"},
        check=_check_tool,
        refusals=(Refusal({"tool": "pencil"}, "No tool named"),),
    ),
}
