"""#816 - the five property operations: specs, validation and one undo step each.

``list_object_properties``, ``set_object_properties``, ``change_object_type``,
``get_plant_details`` and ``set_plant_details`` (``ui/operations/properties.py``) are
driven here without the app, over a scene and a context. Every refusal leaves the
plan and the undo stack untouched; every write is ONE undo step; a repeat of the same
call is refused as ``unchanged`` (the tools declare ``idempotent=True``).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from PyQt6.QtCore import QPointF

from open_garden_planner.core.object_properties import BY_KEY, PropertyRefused
from open_garden_planner.core.object_types import ObjectType, PathFenceStyle
from open_garden_planner.core.operations import OPERATIONS
from open_garden_planner.models.layer import Layer
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import (
    CircleItem,
    GroupItem,
    PolygonItem,
    PolylineItem,
    RectangleItem,
)
from open_garden_planner.ui.canvas.roof_ridge_link import linked_ridge
from open_garden_planner.ui.object_property_apply import list_properties
from open_garden_planner.ui.operations import properties as ops
from open_garden_planner.ui.operations.context import OpContext
from tests.unit.test_object_property_apply import CASES, MAKERS


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=5000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view))


def _add(ctx: OpContext, item: Any) -> Any:
    ctx.scene.addItem(item)
    return item


def _id(item: Any) -> str:
    return str(item.item_id)


def _values(ctx: OpContext, item: Any) -> dict[str, Any]:
    rows = ops.list_object_properties(ctx, item_id=_id(item))["properties"]
    return {row["key"]: row["value"] for row in rows}


def _state(ctx: OpContext, *items: Any) -> list[Any]:
    """Everything a refusal must leave as it was: each item's properties and type."""
    return [(_values(ctx, item), getattr(item, "object_type", None)) for item in items]


# ── specs ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("name", "effect", "gate", "undo", "params"), [
    ("list_object_properties", "read", "open", "not_undoable", ("item_id",)),
    ("set_object_properties", "plan_write", "write_token", "one_step", ("item_ids", "properties")),
    ("change_object_type", "plan_write", "write_token", "one_step", ("item_ids", "object_type")),
    ("get_plant_details", "read", "open", "not_undoable", ("item_id",)),
    ("set_plant_details", "plan_write", "write_token", "one_step", ("item_id", "details")),
])
def test_each_operation_is_registered_with_its_effect_and_gate(
    name: str, effect: str, gate: str, undo: str, params: tuple[str, ...]
) -> None:
    spec = OPERATIONS[name]
    assert (spec.domain, spec.effect, spec.gate, spec.undo, spec.params) == (
        "properties", effect, gate, undo, params)


# ── list / set ──────────────────────────────────────────────────────────────


def test_the_listing_is_the_table_with_the_types_the_object_can_become(ctx: OpContext) -> None:
    bed = _add(ctx, MAKERS["bed"]())
    listed = ops.list_object_properties(ctx, item_id=_id(bed))
    assert listed["item_id"] == _id(bed) and listed["object_type"] == "RAISED_BED"
    assert listed["properties"] == list_properties(bed)
    assert "GARDEN_BED" in listed["object_types"] and "RAISED_BED" in listed["object_types"]
    assert "LAWN" not in listed["object_types"], "a lawn is a polygon type"
    text = _add(ctx, MAKERS["text"]())
    assert ops.list_object_properties(ctx, item_id=_id(text))["object_types"] == []


def test_a_locked_object_can_be_read_but_not_written(ctx: OpContext) -> None:
    layer = Layer(name="Locked")
    ctx.scene.add_layer(layer)
    bed = _add(ctx, MAKERS["bed"]())
    bed.layer_id = layer.id
    layer.locked = True
    assert ops.list_object_properties(ctx, item_id=_id(bed))["properties"]
    depth = ctx.command_manager.undo_depth
    with pytest.raises(ValueError, match="locked layer"):
        ops.set_object_properties(ctx, item_ids=[_id(bed)], properties={"name": "X"})
    with pytest.raises(ValueError, match="locked layer"):
        ops.change_object_type(ctx, item_ids=[_id(bed)], object_type="LAWN")
    assert bed.name == "" and bed.object_type is ObjectType.RAISED_BED
    assert ctx.command_manager.undo_depth == depth


@pytest.mark.parametrize("key", list(CASES))
def test_every_table_key_sets_lists_back_and_undoes_in_one_step(ctx: OpContext, key: str) -> None:
    kind, value, expected = CASES[key]
    item = _add(ctx, MAKERS[kind]())
    manager = ctx.command_manager
    old = _values(ctx, item)[key]
    depth = manager.undo_depth

    result = ops.set_object_properties(ctx, item_ids=[_id(item)], properties={key: value})

    after = _values(ctx, item)[key]
    if expected is None:  # the font height snaps to a whole point
        assert after != old and abs(after - value) < 2.0
    else:
        assert after == expected
    assert result == {"action": "set_object_properties",
                      "undo_description": f"Change {BY_KEY[key].undo_label}",
                      "item_ids": [_id(item)], "changed_item_ids": [_id(item)]}
    assert manager.undo_depth == depth + 1
    manager.undo()
    assert _values(ctx, item)[key] == old


def test_three_objects_two_properties_are_one_undo_step(ctx: OpContext) -> None:
    beds = [_add(ctx, MAKERS["bed"]()) for _ in range(3)]
    manager = ctx.command_manager
    depth = manager.undo_depth
    result = ops.set_object_properties(
        ctx, item_ids=[_id(b) for b in beds], properties={"name": "North", "fill_color": "#00FF00"})
    assert manager.undo_depth == depth + 1
    assert result["changed_item_ids"] == [_id(b) for b in beds]
    assert [_values(ctx, b)["fill_color"] for b in beds] == ["#00FF00"] * 3
    manager.undo()
    assert [b.name for b in beds] == [""] * 3
    assert manager.undo_depth == depth


def test_an_object_that_already_has_the_values_is_not_reported_changed(ctx: OpContext) -> None:
    first, second = _add(ctx, MAKERS["bed"]()), _add(ctx, MAKERS["bed"]())
    second.name = "North"
    result = ops.set_object_properties(
        ctx, item_ids=[_id(first), _id(second)], properties={"name": "North"})
    assert result["item_ids"] == [_id(first), _id(second)]
    assert result["changed_item_ids"] == [_id(first)]


@pytest.mark.parametrize(("targets", "properties", "code"), [
    ("not-a-list", {"name": "X"}, "not_a_list"),
    ([], {"name": "X"}, "no_items"),
    ("both", {"name": "X", "roof_style": "hip"}, "not_applicable"),  # the bed has no roof
    ("bed", {"name": "X", "stroke_width": 99}, "out_of_range"),      # a shape's limit is 20
    ("bed", {"name": "X", "colour": "#000000"}, "unknown_property"),
    ("bed", {"name": "X", "fill_color": "green"}, "invalid_value"),
    ("bed", {}, "no_properties"),
    ("bed", ["name"], "invalid_value"),
    ("both", {"name": ""}, "unchanged"),
])
def test_a_refused_request_changes_nothing(
    ctx: OpContext, targets: Any, properties: Any, code: str
) -> None:
    house, bed = _add(ctx, MAKERS["house"]()), _add(ctx, MAKERS["bed"]())
    before = _state(ctx, house, bed)
    depth = ctx.command_manager.undo_depth
    ids = {"both": [_id(house), _id(bed)], "bed": [_id(bed)]}.get(targets, targets)         if isinstance(targets, str) else targets
    with pytest.raises(PropertyRefused) as refused:
        ops.set_object_properties(ctx, item_ids=ids, properties=properties)
    assert refused.value.code == code
    assert _state(ctx, house, bed) == before
    assert ctx.command_manager.undo_depth == depth


def test_a_valid_key_on_one_object_is_refused_when_another_lacks_it(ctx: OpContext) -> None:
    house, bed = _add(ctx, MAKERS["house"]()), _add(ctx, MAKERS["bed"]())
    before = _state(ctx, house, bed)
    with pytest.raises(PropertyRefused, match="no property 'roof_style'"):
        ops.set_object_properties(ctx, item_ids=[_id(house), _id(bed)],
                                  properties={"name": "X", "roof_style": "hip"})
    assert _state(ctx, house, bed) == before


@pytest.mark.parametrize("item_id", ["nonsense", "00000000-0000-0000-0000-000000000000"])
def test_an_unknown_id_is_refused_before_anything_changes(ctx: OpContext, item_id: str) -> None:
    bed = _add(ctx, MAKERS["bed"]())
    with pytest.raises(ValueError, match="object id|No object"):
        ops.set_object_properties(ctx, item_ids=[_id(bed), item_id], properties={"name": "X"})
    assert bed.name == "" and ctx.command_manager.undo_depth == 0


def test_a_group_member_is_refused(ctx: OpContext) -> None:
    group = _add(ctx, GroupItem())
    bed = MAKERS["bed"]()
    group.addToGroup(bed)
    with pytest.raises(ValueError, match="member of a group"):
        ops.set_object_properties(ctx, item_ids=[_id(bed)], properties={"name": "X"})
    with pytest.raises(ValueError, match="member of a group"):
        ops.list_object_properties(ctx, item_id=_id(bed))


@pytest.mark.parametrize("properties", [
    {"name": "North", "fill_color": "#00FF00"},
    {"font_size_cm": 50},                                   # snaps to a whole point
    {"path_fence_style": "GRAVEL_PATH", "stroke_width": 80, "stroke_color": "#112233"},
])
def test_the_same_call_again_is_refused_and_changes_nothing(
    ctx: OpContext, properties: dict[str, Any]
) -> None:
    kind = ("text" if "font_size_cm" in properties
            else "path" if "path_fence_style" in properties else "bed")
    item = _add(ctx, MAKERS[kind]())
    ops.set_object_properties(ctx, item_ids=[_id(item)], properties=properties)
    after, depth = _values(ctx, item), ctx.command_manager.undo_depth
    with pytest.raises(PropertyRefused) as refused:
        ops.set_object_properties(ctx, item_ids=[_id(item)], properties=properties)
    assert refused.value.code == "unchanged"
    assert _values(ctx, item) == after and ctx.command_manager.undo_depth == depth


def test_stroke_values_override_the_preset_whatever_their_order(ctx: OpContext) -> None:
    line = _add(ctx, MAKERS["path"]())
    ops.set_object_properties(ctx, item_ids=[_id(line)], properties={
        "stroke_width": 80, "path_fence_style": "GRAVEL_PATH"})
    assert line.path_fence_style is PathFenceStyle.GRAVEL_PATH
    assert _values(ctx, line)["stroke_width"] == 80.0
    assert ctx.command_manager.undo_depth == 1


# ── change_object_type ──────────────────────────────────────────────────────


def _polygon(object_type: ObjectType) -> PolygonItem:
    return PolygonItem([QPointF(0, 0), QPointF(400, 0), QPointF(400, 300), QPointF(0, 300)],
                       object_type=object_type)


def _line(y: float) -> PolylineItem:
    return PolylineItem([QPointF(0, y), QPointF(300, y)], object_type=ObjectType.PATH)


def test_several_lines_change_type_in_one_undo_step(ctx: OpContext) -> None:
    lines = [_add(ctx, _line(y)) for y in (0, 100, 200)]
    lines[2].object_type = ObjectType.WALL
    manager = ctx.command_manager
    result = ops.change_object_type(ctx, item_ids=[_id(x) for x in lines], object_type="WALL")
    assert [x.object_type for x in lines] == [ObjectType.WALL] * 3
    assert result["changed_item_ids"] == [_id(lines[0]), _id(lines[1])]
    assert result["undo_description"] == "Change type"
    assert manager.undo_depth == 1
    manager.undo()
    assert [x.object_type for x in lines] == [ObjectType.PATH, ObjectType.PATH, ObjectType.WALL]


def test_a_type_change_resets_the_style_and_one_undo_restores_it(ctx: OpContext) -> None:
    lawn = _add(ctx, _polygon(ObjectType.LAWN))
    ops.set_object_properties(ctx, item_ids=[_id(lawn)],
                              properties={"fill_color": "#123456", "fill_pattern": "SOLID"})
    custom = _values(ctx, lawn)
    ops.change_object_type(ctx, item_ids=[_id(lawn)], object_type="TERRACE_PATIO")
    fresh = _polygon(ObjectType.TERRACE_PATIO)
    after = _values(ctx, lawn)
    for key in ("fill_color", "fill_pattern", "stroke_color", "stroke_width", "stroke_style"):
        assert after[key] == {row["key"]: row["value"] for row in list_properties(fresh)}[key]
    ctx.command_manager.undo()
    assert _values(ctx, lawn) == custom


def test_a_house_gains_its_ridge_in_the_same_step(ctx: OpContext) -> None:
    shed = _add(ctx, RectangleItem(0, 0, 800, 600, object_type=ObjectType.GENERIC_RECTANGLE))
    ops.change_object_type(ctx, item_ids=[_id(shed)], object_type="HOUSE")
    ridge = linked_ridge(shed)
    assert ridge is not None and ridge.scene() is ctx.scene
    assert ctx.command_manager.undo_depth == 1
    ctx.command_manager.undo()
    assert ridge.scene() is None and shed.object_type is ObjectType.GENERIC_RECTANGLE


@pytest.mark.parametrize(("object_type", "code"), [
    ("SPACESHIP", "unknown_type"),
    (7, "unknown_type"),
    ("TREE", "not_applicable"),        # a line cannot become a tree
    ("PATH", "unchanged"),
])
def test_a_refused_type_change_changes_nothing(ctx: OpContext, object_type: Any, code: str) -> None:
    lines = [_add(ctx, _line(y)) for y in (0, 100)]
    before = _state(ctx, *lines)
    with pytest.raises(PropertyRefused) as refused:
        ops.change_object_type(ctx, item_ids=[_id(x) for x in lines], object_type=object_type)
    assert refused.value.code == code
    assert _state(ctx, *lines) == before and ctx.command_manager.undo_depth == 0


def test_a_type_change_is_refused_for_an_object_without_a_type(ctx: OpContext) -> None:
    text = _add(ctx, MAKERS["text"]())
    with pytest.raises(PropertyRefused, match="no type to change"):
        ops.change_object_type(ctx, item_ids=[_id(text)], object_type="LAWN")


# ── plant details ───────────────────────────────────────────────────────────


@pytest.fixture
def tree(ctx: OpContext) -> CircleItem:
    item = _add(ctx, MAKERS["tree"]())
    item.metadata["plant_species"] = {"common_name": "Apple", "permaculture_layer": "canopy"}
    return item


def test_plant_details_are_read_with_the_species_snapshot(ctx: OpContext, tree: Any) -> None:
    details = ops.get_plant_details(ctx, item_id=_id(tree))
    assert details["item_id"] == _id(tree)
    assert details["traits"] == {"permaculture_layer": "canopy", "functions": []}
    assert details["species"]["common_name"] == "Apple"
    assert details["dates"] == {"planting_date": None, "removal_date": None}


def test_instance_fields_dates_and_traits_are_one_undo_step(ctx: OpContext, tree: Any) -> None:
    before = ops.get_plant_details(ctx, item_id=_id(tree))
    result = ops.set_plant_details(ctx, item_id=_id(tree), details={
        "variety_cultivar": "Cox", "current_height_cm": 250, "custom_fields": {"rootstock": "M9"},
        "planting_date": "2026-03-01", "removal_date": "2030-11-01",
        "functions": ["pollinator_attractor"], "permaculture_layer": "sub_canopy",
    })
    assert result["action"] == "set_plant_details" and result["changed_item_ids"] == [_id(tree)]
    after = ops.get_plant_details(ctx, item_id=_id(tree))
    assert after["instance"]["variety_cultivar"] == "Cox"
    assert after["instance"]["current_height_cm"] == 250.0
    assert after["dates"] == {"planting_date": "2026-03-01", "removal_date": "2030-11-01"}
    assert after["traits"] == {"permaculture_layer": "sub_canopy",
                               "functions": ["pollinator_attractor"]}
    assert ctx.command_manager.undo_depth == 1
    ctx.command_manager.undo()
    assert ops.get_plant_details(ctx, item_id=_id(tree)) == before


@pytest.mark.parametrize(("details", "code"), [
    ({"common_name": "Pear"}, "unknown_property"),            # species fields: #822
    ({"current_height_cm": -1}, "out_of_range"),
    ({"planting_date": "2026-13-40"}, "invalid_value"),
    ({"planting_date": "2026-05-01", "removal_date": "2026-04-01"}, "invalid_value"),
    ({"functions": ["teleporter"]}, "invalid_value"),
    ({"permaculture_layer": "canopy"}, "unchanged"),
    ({}, "no_properties"),
])
def test_a_refused_plant_detail_changes_nothing(
    ctx: OpContext, tree: Any, details: dict[str, Any], code: str
) -> None:
    before = ops.get_plant_details(ctx, item_id=_id(tree))
    with pytest.raises(PropertyRefused) as refused:
        ops.set_plant_details(ctx, item_id=_id(tree), details={"notes": "x", **details}
                              if code not in ("unchanged", "no_properties") else details)
    assert refused.value.code == code
    assert ops.get_plant_details(ctx, item_id=_id(tree)) == before
    assert ctx.command_manager.undo_depth == 0


def test_traits_need_a_species_snapshot(ctx: OpContext) -> None:
    bare = _add(ctx, MAKERS["tree"]())
    bare.metadata.pop("plant_species", None)
    with pytest.raises(PropertyRefused) as refused:
        ops.set_plant_details(ctx, item_id=_id(bare), details={"permaculture_layer": "canopy"})
    assert refused.value.code == "not_applicable" and "set_species" in str(refused.value)


def test_plant_details_of_a_non_plant_are_refused(ctx: OpContext) -> None:
    bed = _add(ctx, MAKERS["bed"]())
    with pytest.raises(PropertyRefused, match="plant details"):
        ops.get_plant_details(ctx, item_id=_id(bed))
    with pytest.raises(ValueError, match="not a plant"):
        ops.set_plant_details(ctx, item_id=_id(bed), details={"notes": "x"})


def test_the_same_plant_details_again_are_refused(ctx: OpContext, tree: Any) -> None:
    details = {"notes": "prune in March", "planting_date": "2026-03-01"}
    ops.set_plant_details(ctx, item_id=_id(tree), details=details)
    with pytest.raises(PropertyRefused) as refused:
        ops.set_plant_details(ctx, item_id=_id(tree), details=details)
    assert refused.value.code == "unchanged" and ctx.command_manager.undo_depth == 1


def test_the_container_circle_is_not_a_plant(ctx: OpContext) -> None:
    pot = _add(ctx, CircleItem(0, 0, 40, object_type=ObjectType.CONTAINER_ROUND))
    with pytest.raises(PropertyRefused):
        ops.get_plant_details(ctx, item_id=_id(pot))


# ── the saved plan, not only the table's reader ─────────────────────────────


def _saved(item: Any) -> dict[str, Any]:
    from open_garden_planner.core.project import ProjectManager

    return ProjectManager._serialize_item(item)


def _reloaded(ctx: OpContext, item: Any) -> Any:
    from open_garden_planner.core.project import ProjectManager

    return _add(ctx, ProjectManager._deserialize_item(_saved(item)))


@pytest.mark.parametrize("key", list(CASES))
def test_one_undo_restores_the_saved_item_exactly(ctx: OpContext, key: str) -> None:
    """What a save writes is the same before the write and after one undo, for an
    item loaded from a file as well as one built in place."""
    kind, value, _expected = CASES[key]
    for item in (_add(ctx, MAKERS[kind]()), _reloaded(ctx, MAKERS[kind]())):
        before = _saved(item)
        try:
            ops.set_object_properties(ctx, item_ids=[_id(item)], properties={key: value})
        except PropertyRefused as refused:  # a loaded item may already hold the value
            assert refused.code == "unchanged"
            continue
        ctx.command_manager.undo()
        assert _saved(item) == before, key


@pytest.mark.parametrize(("make", "target"), [
    (lambda: CircleItem(500, 500, 80, object_type=ObjectType.TREE), "SHRUB"),
    (lambda: RectangleItem(0, 0, 200, 100, object_type=ObjectType.BENCH), "GENERIC_RECTANGLE"),
    (lambda: RectangleItem(0, 0, 200, 100), "BENCH"),
    (lambda: _polygon(ObjectType.LAWN), "HOUSE"),
    (lambda: _line(0), "WALL"),
])
def test_one_undo_of_a_type_change_restores_the_saved_item(
    ctx: OpContext, make: Any, target: str
) -> None:
    for item in (_add(ctx, make()), _reloaded(ctx, make())):
        ops.set_object_properties(ctx, item_ids=[_id(item)], properties={"name": "X"})
        before = _saved(item)
        ops.change_object_type(ctx, item_ids=[_id(item)], object_type=target)
        ctx.command_manager.undo()
        assert _saved(item) == before


def test_a_reference_point_has_no_generic_property_or_type(ctx: OpContext) -> None:
    """ADR-080: a reference point's own editor is its only one."""
    from open_garden_planner.core.reference_points import is_reference_point

    point = _add(ctx, CircleItem(100, 100, 5, object_type=ObjectType.GENERIC_CIRCLE))
    point.metadata["reference_point"] = True
    assert is_reference_point(point.metadata)
    assert ops.list_object_properties(ctx, item_id=_id(point))["properties"] == []
    for call in (
        lambda: ops.set_object_properties(ctx, item_ids=[_id(point)], properties={"name": "B"}),
        lambda: ops.change_object_type(ctx, item_ids=[_id(point)], object_type="TREE"),
    ):
        with pytest.raises(PropertyRefused):
            call()
    assert ctx.command_manager.undo_depth == 0
