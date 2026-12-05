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
    "stroke_color": (str,),
    "stroke_width": (int, float),
    "stroke_style": (str,),
    "grid_enabled": (bool,),
    "grid_spacing_cm": (int, float),
    "soil_depth_cm": (int, float),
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


def _check_preset(h: Harness, bag: Bag, result: Result) -> None:
    values = _values(h, bag["path"])
    assert values["path_fence_style"] == "GRAVEL_PATH"
    # the stroke values are applied on top of the preset's colour and width
    assert (values["stroke_color"], values["stroke_width"]) == ("#777777", 120.0), values


def _check_walls(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["changed_item_ids"] == bag["paths"]
    assert _types(h).count("WALL") == 3


def _check_house_ridge(h: Harness, bag: Bag, result: Result) -> None:
    assert result.value()["changed_item_ids"] == [bag["rect"]]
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


def _house(h: Harness, bag: Bag) -> None:
    make(h, bag, "house", object_type="HOUSE", x=1500.0, y=1500.0, width=800.0, height=600.0)


def _house_at_300(h: Harness, bag: Bag) -> None:
    _house(h, bag)
    h.setup("set_object_height", {"item_id": bag["house"], "height_cm": 300})


def _callout(h: Harness, bag: Bag) -> None:
    make(h, bag, "callout", object_type="GENERIC_CALLOUT", x=200.0, y=200.0, text="Look")


def _tree_with_spread(h: Harness, bag: Bag) -> None:
    """A tree with its species' current max spread in ``bag["spread"]`` (a no-op request)."""
    _tree(h, bag)
    bag["spread"] = h.setup("get_plant_details", {"item_id": bag["tree"]})["species"][
        "max_spread_cm"
    ]


def _bare_tree(h: Harness, bag: Bag) -> None:
    make(h, bag, "tree", object_type="TREE", x=800.0, y=600.0, radius=80.0)


def _locked_tree(h: Harness, bag: Bag) -> None:
    layer = h.setup("create_layer", {"name": "Locked"})["layer_id"]
    _tree(h, bag)
    h.setup("set_layer_property", {"layer_id": layer, "locked": True})


def _custom_tree(h: Harness, bag: Bag) -> None:
    """A plant carrying a custom-library species (``bag["custom"]``), ready to update."""
    plant(h, bag)
    bag["custom"] = h.setup(
        "save_custom_plant",
        {"common_name": "Scenario apple", "scientific_name": "Malus scenario",
         "max_spread_cm": 100},
    )["plant_id"]
    h.setup("apply_custom_species", {"item_id": bag["plant"], "plant_id": bag["custom"]})


def _check_species_fields(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["changed_fields"] == ["max_spread_cm"], value
    assert value["radius_cm"] == 61.5, value  # 123 cm / 2: the footprint followed
    assert value["custom_plant_id"] and value["custom_plant_detail"] == "created", value
    species = h.setup("get_plant_details", {"item_id": bag["tree"]})["species"]
    assert species["max_spread_cm"] == 123.0 and species["data_source"] == "custom", species


def _check_custom_species_update(h: Harness, bag: Bag, result: Result) -> None:
    value = result.value()
    assert value["changed_fields"] == ["family"], value
    assert (value["custom_plant_id"], value["custom_plant_detail"]) == (
        bag["custom"], "updated")
    species = h.setup("get_plant_details", {"item_id": bag["plant"]})["species"]
    assert species["family"] == "Scenarioaceae", species
    # the app-wide library record was updated too (NOT an undo step)
    stored = {p["plant_id"]: p["species"] for p in h.setup("list_custom_plants")["plants"]}
    assert stored[bag["custom"]]["family"] == "Scenarioaceae", stored[bag["custom"]]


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
        # #825: a plant that is a member of a turned group takes its own notes
        variants=(Variant(lambda bag: {"item_id": bag["bench"],
                                       "details": {"notes": "Bench by the table"}},
                          setup=grouped_pair),),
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
        ),
    ),
    "set_plant_species_fields": Scenario(
        setup=_tree,
        call=lambda bag: {"item_id": bag["tree"], "fields": {"max_spread_cm": 123.0}},
        check=_check_species_fields,
        variants=(
            # #1168: an existing custom record is updated, not created again
            Variant(lambda bag: {"item_id": bag["plant"],
                                 "fields": {"family": "Scenarioaceae"}},
                    setup=_custom_tree, check=_check_custom_species_update),
        ),
        refusals=(
            Refusal(lambda bag: {"item_id": bag["tree"],
                                 "fields": {"moon_phase": 3}},
                    "is not an editable species field"),
            Refusal(lambda bag: {"item_id": bag["tree"],
                                 "fields": {"max_spread_cm": "wide"}},
                    "max_spread_cm must be a number"),
            Refusal(lambda bag: {"item_id": bag["tree"],
                                 "fields": {"max_spread_cm": 20000}},
                    "max_spread_cm must be from 0 to 10000"),
            Refusal(lambda bag: {"item_id": bag["bed"], "fields": {"max_spread_cm": 45.0}},
                    "not a plant, so set_plant_species_fields does not apply",
                    setup=_one_bed),
            Refusal(lambda bag: {"item_id": bag["tree"], "fields": {"family": "Locked"}},
                    "is on a locked layer", setup=_locked_tree),
            Refusal(lambda bag: {"item_id": bag["tree"], "fields": {"max_spread_cm": 45.0}},
                    "has no species data yet", setup=_bare_tree),
            Refusal(lambda bag: {"item_id": bag["tree"],
                                 "fields": {"max_spread_cm": bag["spread"]}},
                    "already has these species fields", setup=_tree_with_spread, redo=True),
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
