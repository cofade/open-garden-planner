"""Parity scenarios: object properties, type change, plant details (``agent_api/tools/properties.py``)."""

from __future__ import annotations

from typing import Any

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario, Variant
from tests.parity.scenarios._common import bed, grouped_pair, make, plant, rectangle

UNKNOWN = "00000000-0000-0000-0000-000000000000"
NO_OBJECT = f"No object with id {UNKNOWN}"

#: The keys a raised bed's row lists, and the JSON type of each value.
BED_KEYS: dict[str, tuple[type, ...]] = {
    "name": (str,),
    "label_visible": (bool,),
    "area_label_visible": (bool,),
    "fill_color": (str,),
    "fill_pattern": (str,),
    "fill_pattern_angle_deg": (int, float),
    "fill_pattern_scale": (int, float),
    "fill_pattern_offset_x_cm": (int, float),
    "fill_pattern_offset_y_cm": (int, float),
    "stroke_color": (str,),
    "stroke_width": (int, float),
    "stroke_style": (str,),
    "grid_enabled": (bool,),
    "grid_spacing_cm": (int, float),
    "soil_depth_cm": (int, float),
    "raised_bed_frame_material": (str, type(None)),
    "object_height_cm": (int, float, type(None)),
}
#: The JSON type of each declared value type of a row.
ROW_TYPES: dict[str, tuple[type, ...]] = {
    "text": (str,), "bool": (bool,), "color": (str,), "choice": (str,),
    "number": (int, float), "integer": (int,),
}


def _three_beds(h: Harness, bag: Bag) -> None:
    bag["beds"] = [bed(h, bag, f"bed{i}", x=400.0 + 400.0 * i, y=500.0) for i in range(3)]


def _one_bed(h: Harness, bag: Bag) -> None:
    bed(h, bag)


def _path(h: Harness, bag: Bag) -> None:
    make(h, bag, "path", object_type="PATH", points=[[0.0, 0.0], [300.0, 0.0]])


def _three_paths(h: Harness, bag: Bag) -> None:
    bag["paths"] = [
        make(h, bag, f"path{i}", object_type="PATH",
             points=[[0.0, 100.0 * i], [300.0, 100.0 * i]])
        for i in range(3)
    ]


def _rect(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)


def _tree(h: Harness, bag: Bag) -> None:
    make(h, bag, "tree", object_type="TREE", x=800.0, y=600.0, radius=80.0)
    # create_object names the species; set_species gives the plant its species data,
    # which carries the traits set_plant_details writes
    h.setup("set_species", {"item_id": bag["tree"], "species": "Apple Tree"})


def _types(h: Harness) -> list[str]:
    return [row["object_type"] for row in h.setup("list_objects")]


def _check_bed_rows(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["item_id"] == bag["bed"] and value["object_type"] == "RAISED_BED"
    rows = {row["key"]: row for row in value["properties"]}
    assert set(rows) == set(BED_KEYS), sorted(rows)
    for key, allowed in BED_KEYS.items():
        row = rows[key]
        assert isinstance(row["value"], allowed), (key, row["value"])
        declared = ROW_TYPES[row["type"]] + ((type(None),) if row.get("nullable") else ())
        assert isinstance(row["value"], declared), (key, row["type"], row["value"])
    assert rows["stroke_style"]["choices"] and rows["fill_pattern"]["choices"]
    assert (rows["soil_depth_cm"]["minimum"], rows["soil_depth_cm"]["maximum"]) == (1.0, 200.0)
    assert "HOUSE" in value["object_types"] and "RAISED_BED" in value["object_types"]


def _values(h: Harness, item_id: str) -> dict[str, Any]:
    rows = h.setup("list_object_properties", {"item_id": item_id})["properties"]
    return {row["key"]: row["value"] for row in rows}


def _check_three_beds(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["changed_item_ids"] == bag["beds"]
    for item_id in bag["beds"]:
        values = _values(h, item_id)
        assert (values["name"], values["fill_color"]) == ("North", "#2E7D32"), values


def _check_bed_frame_material(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["changed_item_ids"] == [bag["beds"][0]]
    assert _values(h, bag["beds"][0])["raised_bed_frame_material"] == "CORTEN"
    assert _values(h, bag["beds"][1])["raised_bed_frame_material"] is None


def _check_preset(h: Harness, bag: Bag, result: Result) -> None:
    values = _values(h, bag["path"])
    assert values["path_fence_style"] == "GRAVEL_PATH"
    # the stroke values are applied on top of the preset's colour and width
    assert (values["stroke_color"], values["stroke_width"]) == ("#777777", 120.0), values


def _check_walls(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["changed_item_ids"] == bag["paths"]
    assert result.value()["relinked_plant_ids"] == []
    assert _types(h).count("WALL") == 3


def _bed_with_plant(h: Harness, bag: Bag) -> None:
    bed(h, bag)
    plant(h, bag)


def _check_bed_lets_plant_go(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["changed_item_ids"] == [bag["bed"]]
    assert result.value()["relinked_plant_ids"] == [bag["plant"]]
    items = {str(getattr(item, "item_id", "")): item for item in h.scene.items()}
    assert items[bag["plant"]].parent_bed_id is None


def _check_house_ridge(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["changed_item_ids"] == [bag["rect"]]
    assert result.value()["relinked_plant_ids"] == []
    types = _types(h)
    assert "HOUSE" in types and types.count("ROOF_RIDGE") == 1, types
    # the harness's one undo restores the plan as a whole; say the ridge goes with it
    h.commands.undo()
    assert "ROOF_RIDGE" not in _types(h), "one undo did not remove the ridge"
    h.commands.redo()
    assert _types(h).count("ROOF_RIDGE") == 1, "one redo did not bring the ridge back"


def _check_tree_details(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["item_id"] == bag["tree"]
    assert set(value) >= {"instance", "dates", "traits", "species"}
    assert set(value["dates"]) == {"planting_date", "removal_date"}
    assert set(value["traits"]) == {"permaculture_layer", "functions"}
    assert "variety_cultivar" in value["instance"]
    assert value["species"], "the tree carries its species snapshot"


def _check_plant_set(h: Harness, bag: Bag, result: Result) -> None:
    value = h.setup("get_plant_details", {"item_id": bag["tree"]})
    assert value["instance"]["variety_cultivar"] == "Cox"
    assert value["instance"]["current_height_cm"] == 350.0
    assert value["dates"]["planting_date"] == "2026-03-01"
    assert value["traits"]["functions"] == ["pollinator_attractor"]


def _locked_tree(h: Harness, bag: Bag) -> None:
    _tree(h, bag)
    layer_id = str(h.scene.active_layer.id)
    h.setup("set_layer_property", {"layer_id": layer_id, "locked": True})


def _check_growth_curve_set(h: Harness, bag: Bag, result: Result) -> None:
    from datetime import date

    from open_garden_planner.ui.canvas.items import CircleItem
    from open_garden_planner.ui.view3d.snapshot import snapshot_records

    details = h.setup("get_plant_details", {"item_id": bag["tree"]})
    inst = details["instance"]
    assert details["dates"]["planting_date"] == "2021-11-06"
    assert inst["target_height_cm"] == 300.0
    assert inst["target_spread_cm"] == 450.0
    assert inst["current_height_cm"] == 170.0
    assert inst["current_spread_cm"] == 100.0
    assert inst["size_observations"] == [
        {"date": "2021-11-06", "height_cm": 170.0, "spread_cm": 100.0},
        {"date": "2026-04-18", "height_cm": 290.0, "spread_cm": 240.0},
    ]
    tree_item = next(
        it for it in h.scene.items()
        if isinstance(it, CircleItem) and str(it.item_id) == bag["tree"]
    )
    tree_item.setSelected(True)
    initial_day = h.app._sim_clock.plan_date

    # 2D & 3D rendered dimensions agree on the observed date (P0-12).
    h.setup("set_sun_clock", {"date": "2026-04-18", "time": "12:00"})
    rec_obs = snapshot_records(h.scene, date(2026, 4, 18))[bag["tree"]]
    assert rec_obs.height_cm == 290.0
    assert rec_obs.params["radius_cm"] == 120.0
    assert tree_item._visual_plant_diameter_cm(tree_item.rect().width()) == 240.0
    assert abs(tree_item.shape().boundingRect().width() - 240.0) < 1.0
    assert tree_item._diameter_label is not None
    assert "2.40" in tree_item._diameter_label._text or "2,40" in tree_item._diameter_label._text

    # 2D & 3D both obey the pruning caps at maturity.
    h.setup("set_sun_clock", {"date": "2050-01-01", "time": "12:00"})
    rec_cap = snapshot_records(h.scene, date(2050, 1, 1))[bag["tree"]]
    assert rec_cap.height_cm == 300.0
    assert rec_cap.params["radius_cm"] == 225.0
    assert tree_item._visual_plant_diameter_cm(tree_item.rect().width()) == 450.0

    # One undo restores pre-call 2D & 3D state completely; redo reapplies both.
    h.commands.undo()
    h.setup("set_sun_clock", {"date": initial_day.isoformat(), "time": "12:00"})
    undone = h.setup("get_plant_details", {"item_id": bag["tree"]})["instance"]
    assert undone["size_observations"] is None
    assert undone["target_height_cm"] is None
    assert tree_item._is_growth_driven() is False
    expected_undone_d = tree_item.rect().width()
    assert tree_item._visual_plant_diameter_cm(expected_undone_d) == expected_undone_d
    assert tree_item._diameter_label is not None
    assert "2.40" not in tree_item._diameter_label._text and "2,40" not in tree_item._diameter_label._text
    rec_undone = snapshot_records(h.scene, initial_day)[bag["tree"]]
    assert rec_undone.params["radius_cm"] == tree_item.radius

    h.commands.redo()
    h.setup("set_sun_clock", {"date": "2026-04-18", "time": "12:00"})
    redone = h.setup("get_plant_details", {"item_id": bag["tree"]})["instance"]
    assert redone["target_height_cm"] == 300.0
    assert len(redone["size_observations"]) == 2
    assert tree_item._visual_plant_diameter_cm(tree_item.rect().width()) == 240.0
    assert tree_item._diameter_label is not None
    assert "2.40" in tree_item._diameter_label._text or "2,40" in tree_item._diameter_label._text
    rec_redone = snapshot_records(h.scene, date(2026, 4, 18))[bag["tree"]]
    assert rec_redone.params["radius_cm"] == 120.0
    h.setup("set_sun_clock", {"date": initial_day.isoformat(), "time": "12:00"})


def _house(h: Harness, bag: Bag) -> None:
    make(h, bag, "house", object_type="HOUSE", x=1500.0, y=1500.0, width=800.0, height=600.0)


def _house_at_300(h: Harness, bag: Bag) -> None:
    _house(h, bag)
    h.setup("set_object_height", {"item_id": bag["house"], "height_cm": 300})


def _callout(h: Harness, bag: Bag) -> None:
    make(h, bag, "callout", object_type="GENERIC_CALLOUT", x=200.0, y=200.0, text="Look")


def _check_height_set(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["changed"] is True and value["explicit_height_cm"] == 520.0, value
    assert value["height_cm"] == 520.0 and value["source"] == "custom", value


def _check_height_cleared(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["changed"] is True and value["explicit_height_cm"] is None, value
    assert value["previous_explicit_height_cm"] == 300.0, value
    assert value["height_cm"] == 450.0 and value["source"] == "default", value


SCENARIOS: dict[str, Scenario] = {
    "list_object_properties": Scenario(
        setup=_one_bed,
        call=lambda bag: {"item_id": bag["bed"]},
        check=_check_bed_rows,
        refusals=(Refusal({"item_id": UNKNOWN}, NO_OBJECT),),
    ),
    "set_object_properties": Scenario(
        setup=_three_beds,
        call=lambda bag: {"item_ids": bag["beds"],
                          "properties": {"name": "North", "fill_color": "#2E7D32"}},
        check=_check_three_beds,
        variants=(
            Variant(lambda bag: {"item_ids": [bag["path"]], "properties": {
                "path_fence_style": "GRAVEL_PATH", "stroke_color": "#777777",
                "stroke_width": 120.0}},
                setup=_path, check=_check_preset),
            # #825: a member of a turned group takes its own colour (the drill-down)
            Variant(lambda bag: {"item_ids": [bag["bench"]],
                                 "properties": {"fill_color": "#FF0000"}},
                    setup=grouped_pair),
            # #1322: a raised bed's frame material is its own property, not a fill pattern
            Variant(lambda bag: {"item_ids": [bag["beds"][0]],
                                 "properties": {"raised_bed_frame_material": "CORTEN"}},
                    check=_check_bed_frame_material),
        ),
        refusals=(
            Refusal(lambda bag: {"item_ids": bag["beds"], "properties": {"moon_phase": 3}},
                    "There is no object property 'moon_phase'; list_object_properties names "
                    "the ones an object has", redo=True),
            Refusal(lambda bag: {"item_ids": bag["beds"], "properties": {"stroke_width": 99}},
                    "stroke_width must be from 0.5 to 20, not 99"),
            Refusal(lambda bag: {"item_ids": bag["beds"], "properties": {"fill_color": "green"}},
                    "fill_color must be a colour written"),
        ),
    ),
    "change_object_type": Scenario(
        setup=_three_paths,
        call=lambda bag: {"item_ids": bag["paths"], "object_type": "WALL"},
        check=_check_walls,
        variants=(
            Variant(lambda bag: {"item_ids": [bag["rect"]], "object_type": "HOUSE"},
                    setup=_rect, check=_check_house_ridge),
            # #1135: the plants a type change re-links are reported, in the same step
            Variant(lambda bag: {"item_ids": [bag["bed"]], "object_type": "GENERIC_RECTANGLE"},
                    setup=_bed_with_plant, check=_check_bed_lets_plant_go),
        ),
        refusals=(
            Refusal(lambda bag: {"item_ids": bag["paths"], "object_type": "SPACESHIP"},
                    "There is no object type 'SPACESHIP'; list_object_properties names the "
                    "types each object can become"),
            Refusal(lambda bag: {"item_ids": bag["paths"], "object_type": "TREE"},
                    "cannot become TREE; it can become one of"),
            Refusal(lambda bag: {"item_ids": bag["paths"], "object_type": "PATH"},
                    "Every object already is PATH"),
        ),
    ),
    "get_plant_details": Scenario(
        setup=_tree,
        call=lambda bag: {"item_id": bag["tree"]},
        check=_check_tree_details,
        refusals=(
            Refusal(lambda bag: {"item_id": bag["bed"]},
                    "Only a tree, shrub or perennial has plant details", setup=_one_bed),
        ),
    ),
    "set_plant_details": Scenario(
        setup=_tree,
        call=lambda bag: {"item_id": bag["tree"], "details": {
            "variety_cultivar": "Cox", "current_height_cm": 350.0,
            "planting_date": "2026-03-01", "functions": ["pollinator_attractor"]}},
        check=_check_plant_set,
        # #825: a plant that is a member of a turned group takes its own notes;
        # #1309: growth-curve observations and pruning caps round-trip in one step
        variants=(
            Variant(lambda bag: {"item_id": bag["bench"],
                                 "details": {"notes": "Bench by the table"}},
                    setup=grouped_pair),
            Variant(lambda bag: {"item_id": bag["tree"], "details": {
                "planting_date": "2021-11-06",
                "target_height_cm": 300.0,
                "target_spread_cm": 450.0,
                "size_observations": [
                    {"date": "2021-11-06", "height_cm": 170.0, "spread_cm": 100.0},
                    {"date": "2026-04-18", "height_cm": 290.0, "spread_cm": 240.0},
                ],
            }}, setup=_tree, check=_check_growth_curve_set),
        ),
        refusals=(
            # option (c), owner decision 2026-11-29: species fields are not plant details
            Refusal(lambda bag: {"item_id": bag["tree"], "details": {"common_name": "Pear"}},
                    "'common_name' is not a plant detail; use one of"),
            Refusal(lambda bag: {"item_id": bag["tree"],
                                 "details": {"current_height_cm": 20000}},
                    "current_height_cm must be from 0 to 10000 cm or null"),
            Refusal(lambda bag: {"item_id": bag["tree"],
                                 "details": {"planting_date": "first of May"}},
                    "is no date; use YYYY-MM-DD, or null to remove it"),
            Refusal(lambda bag: {"item_id": bag["tree"], "details": {
                "size_observations": [
                    {"date": "2026-04-18", "height_cm": 100.0},
                    {"date": "2026-04-18", "spread_cm": 80.0},
                ],
            }}, "Duplicate observation date"),
            Refusal(lambda bag: {"item_id": bag["tree"], "details": {
                "target_height_cm": 300.0,
            }}, "is on a locked layer", setup=_locked_tree),
        ),
    ),
    "set_object_height": Scenario(
        setup=_house,
        call=lambda bag: {"item_id": bag["house"], "height_cm": 520},
        check=_check_height_set,
        variants=(
            Variant(lambda bag: {"item_id": bag["house"], "height_cm": None},
                    setup=_house_at_300, check=_check_height_cleared),
        ),
        # A value the object already has returns changed=false with no undo step (the
        # published description); that is not a refusal, so the real-MCP integration
        # test in tests/integration/test_agent_api_writes.py pins it.
        refusals=(
            Refusal(lambda bag: {"item_id": bag["house"], "height_cm": 0},
                    "is outside the valid range: greater than 0 and at most 5000 cm"),
            Refusal(lambda bag: {"item_id": bag["house"], "height_cm": "12"},
                    "Input should be a valid number"),
            Refusal({"item_id": UNKNOWN, "height_cm": 100}, NO_OBJECT),
            Refusal(lambda bag: {"item_id": bag["callout"], "height_cm": 100},
                    "which has no vertical height to set", setup=_callout),
        ),
    ),
}
