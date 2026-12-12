"""#816 - the five property operations: specs, validation and one undo step each.

``list_object_properties``, ``set_object_properties``, ``change_object_type``,
``get_plant_details`` and ``set_plant_details`` (``ui/operations/properties.py``) are
driven here without the app, over a scene and a context. Every refusal leaves the
plan and the undo stack untouched; every write is ONE undo step; a repeat of the same
call is refused as ``unchanged`` (the tools declare ``idempotent=True``).
"""

from __future__ import annotations

from collections.abc import Callable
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
    CalloutItem,
    CircleItem,
    EllipseItem,
    GroupItem,
    PolygonItem,
    PolylineItem,
    RectangleItem,
    TextItem,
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


def test_a_command_that_does_not_name_its_item_fails_loudly(ctx: OpContext) -> None:
    """``changed_item_ids`` comes from each command's ``item``; a builder returning a
    command without one must not be reported as having changed nothing."""
    from open_garden_planner.core.commands import ChangePropertyCommand, Command, CompoundCommand

    class Anonymous(Command):
        description = "anonymous"

        def execute(self) -> None: ...

        def undo(self) -> None: ...

    bed = _add(ctx, MAKERS["bed"]())
    named = ChangePropertyCommand(bed, "name", "", "X")
    assert ops._changed_ids(CompoundCommand([named])) == [_id(bed)]
    with pytest.raises(TypeError, match="Anonymous"):
        ops._changed_ids(CompoundCommand([named, Anonymous()]))


@pytest.mark.parametrize("operation", ["set_object_properties", "change_object_type"])
def test_the_changed_ids_are_read_before_the_change(
    ctx: OpContext, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    """A raise from ``_changed_ids`` comes BEFORE ``execute``: the agent sees an error
    and the plan is unchanged, never an error over a plan that did change."""
    from open_garden_planner.core.commands import ChangePropertyCommand, Command, CompoundCommand

    class Anonymous(Command):
        description = "anonymous"

        def execute(self) -> None: ...

        def undo(self) -> None: ...

    bed = _add(ctx, MAKERS["bed"]())
    before, depth = bed.name, ctx.command_manager.undo_depth

    def build(*_args: Any) -> Command:
        return CompoundCommand([ChangePropertyCommand(bed, "name", bed.name, "X"), Anonymous()])

    monkeypatch.setattr(ops, "apply_object_properties", build)
    monkeypatch.setattr(ops, "object_type_command", build)
    with pytest.raises(TypeError, match="Anonymous"):
        if operation == "set_object_properties":
            ops.set_object_properties(ctx, item_ids=[_id(bed)], properties={"name": "X"})
        else:
            ops.change_object_type(ctx, item_ids=[_id(bed)], object_type="GARDEN_BED")
    assert bed.name == before
    assert ctx.command_manager.undo_depth == depth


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


def test_a_refusal_for_several_objects_names_the_one_that_failed(ctx: OpContext) -> None:
    """Live dogfood of #816: a rectangle and a path with stroke_width 50 were refused
    with "must be from 0.5 to 20, not 50", not saying which object. The path takes
    50 cm; the rectangle's outline does not, and the message now names it."""
    rect, path = _add(ctx, MAKERS["rect"]()), _add(ctx, MAKERS["path"]())
    before = _state(ctx, rect, path)
    with pytest.raises(PropertyRefused) as refused:
        ops.set_object_properties(ctx, item_ids=[_id(rect), _id(path)],
                                  properties={"stroke_width": 50})
    assert refused.value.code == "out_of_range"
    assert str(refused.value).startswith(f"GENERIC_RECTANGLE object {_id(rect)}: ")
    assert "not 50" in str(refused.value)
    assert _state(ctx, rect, path) == before and ctx.command_manager.undo_depth == 0
    # one object: the sentence alone, as before
    with pytest.raises(PropertyRefused) as alone:
        ops.set_object_properties(ctx, item_ids=[_id(rect)], properties={"stroke_width": 50})
    assert not str(alone.value).startswith("GENERIC_RECTANGLE object")


def test_a_type_change_refusal_for_several_objects_names_the_one_that_failed(
    ctx: OpContext,
) -> None:
    rect, line = _add(ctx, MAKERS["rect"]()), _add(ctx, _line(0))
    with pytest.raises(PropertyRefused) as refused:
        ops.change_object_type(ctx, item_ids=[_id(rect), _id(line)], object_type="HOUSE")
    assert refused.value.code == "not_applicable"
    assert str(refused.value).startswith(f"PATH object {_id(line)}: A polyline cannot become HOUSE")
    assert ctx.command_manager.undo_depth == 0


@pytest.mark.parametrize("item_id", ["nonsense", "00000000-0000-0000-0000-000000000000"])
def test_an_unknown_id_is_refused_before_anything_changes(ctx: OpContext, item_id: str) -> None:
    bed = _add(ctx, MAKERS["bed"]())
    with pytest.raises(ValueError, match="object id|No object"):
        ops.set_object_properties(ctx, item_ids=[_id(bed), item_id], properties={"name": "X"})
    assert bed.name == "" and ctx.command_manager.undo_depth == 0


def test_a_group_member_takes_its_own_properties(ctx: OpContext) -> None:
    """#825: the Properties panel edits a drilled-down member's own properties, and so
    does set_object_properties (one undo step); the member stays in its group. The
    table has no layer key, so a member's layer cannot change here."""
    group = _add(ctx, GroupItem())
    bed = MAKERS["bed"]()
    group.addToGroup(bed)
    keys = {row["key"] for row in ops.list_object_properties(
        ctx, item_id=_id(bed))["properties"]}
    assert "name" in keys and "layer" not in keys and "layer_id" not in keys
    ops.set_object_properties(ctx, item_ids=[_id(bed)], properties={"name": "X"})
    assert bed.name == "X" and bed.parentItem() is group
    assert ctx.command_manager.undo_depth == 1
    ctx.command_manager.undo()
    assert bed.name == ""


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


def test_a_key_that_depends_on_the_style_is_checked_against_the_preset(ctx: OpContext) -> None:
    """A textured path carries a pattern transform; a plain line does not. The
    request's other keys are checked against the line as the preset leaves it."""
    plain = _add(ctx, MAKERS["path"]())
    ops.set_object_properties(ctx, item_ids=[_id(plain)], properties={
        "path_fence_style": "GRAVEL_PATH", "fill_pattern_scale": 2.0})
    assert plain.path_fence_style is PathFenceStyle.GRAVEL_PATH
    assert _values(ctx, plain)["fill_pattern_scale"] == 2.0
    assert ctx.command_manager.undo_depth == 1

    gravel = _add(ctx, PolylineItem([QPointF(0, 100), QPointF(300, 100)],
                                    object_type=ObjectType.PATH,
                                    path_fence_style=PathFenceStyle.GRAVEL_PATH))
    before = _state(ctx, gravel)
    with pytest.raises(PropertyRefused) as refused:
        ops.set_object_properties(ctx, item_ids=[_id(gravel)], properties={
            "path_fence_style": "NONE", "fill_pattern_scale": 2.0})
    assert refused.value.code == "not_applicable"
    assert _state(ctx, gravel) == before and ctx.command_manager.undo_depth == 1

    with pytest.raises(PropertyRefused) as refused:  # every lost key is named, as plain text
        ops.set_object_properties(ctx, item_ids=[_id(gravel)], properties={
            "path_fence_style": "NONE", "fill_pattern_scale": 2.0,
            "fill_pattern_angle_deg": 10})
    message = str(refused.value)
    assert "fill_pattern_scale" in message and "fill_pattern_angle_deg" in message
    assert "'" not in message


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
    assert result["relinked_plant_ids"] == []
    assert result["undo_description"] == "Change type"
    assert manager.undo_depth == 1
    manager.undo()
    assert [x.object_type for x in lines] == [ObjectType.PATH, ObjectType.PATH, ObjectType.WALL]


def _bed_with_plants(ctx: OpContext, count: int = 3) -> tuple[Any, list[Any]]:
    bed = _add(ctx, RectangleItem(100.0, 100.0, 300.0, 300.0,
                                  object_type=ObjectType.GARDEN_BED))
    plants = []
    for x in (150.0, 250.0, 350.0)[:count]:
        plant = _add(ctx, CircleItem(x, 200.0, 3.0, object_type=ObjectType.PERENNIAL))
        bed.add_child_id(plant.item_id)
        plant.parent_bed_id = bed.item_id
        plants.append(plant)
    return bed, plants


def test_a_bed_lets_its_plants_go_and_the_result_names_them(ctx: OpContext) -> None:
    """#1135: the plants a type change re-links are reported, and only those."""
    bed, plants = _bed_with_plants(ctx)
    result = ops.change_object_type(ctx, item_ids=[_id(bed)],
                                    object_type="GENERIC_RECTANGLE")
    assert result["changed_item_ids"] == [_id(bed)]
    assert set(result["relinked_plant_ids"]) == {_id(plant) for plant in plants}
    assert all(plant.parent_bed_id is None for plant in plants)
    assert ctx.command_manager.undo_depth == 1
    ctx.command_manager.undo()
    assert [plant.parent_bed_id for plant in plants] == [bed.item_id] * 3


def test_a_shape_turned_into_a_bed_reports_the_plants_it_takes(ctx: OpContext) -> None:
    shape = _add(ctx, RectangleItem(100.0, 100.0, 300.0, 300.0,
                                    object_type=ObjectType.GENERIC_RECTANGLE))
    plants = [
        _add(ctx, CircleItem(x, 200.0, 3.0, object_type=ObjectType.PERENNIAL))
        for x in (150.0, 250.0)
    ]
    result = ops.change_object_type(ctx, item_ids=[_id(shape)], object_type="GARDEN_BED")
    assert set(result["relinked_plant_ids"]) == {_id(plant) for plant in plants}
    assert [plant.parent_bed_id for plant in plants] == [shape.item_id] * 2


def test_a_bed_to_bed_change_reports_no_relinked_plant(ctx: OpContext) -> None:
    bed, _plants = _bed_with_plants(ctx)
    result = ops.change_object_type(ctx, item_ids=[_id(bed)], object_type="RAISED_BED")
    assert result["relinked_plant_ids"] == []


def test_a_plant_whose_own_type_changes_can_be_relinked_too(ctx: OpContext) -> None:
    """#1135 review: the lists are not disjoint. A linked tree that also becomes a
    perennial is in item_ids, changed_item_ids AND relinked_plant_ids."""
    bed = _add(ctx, CircleItem(200.0, 200.0, 150.0,
                              object_type=ObjectType.CONTAINER_ROUND))
    tree = _add(ctx, CircleItem(200.0, 200.0, 80.0, object_type=ObjectType.TREE))
    bed.add_child_id(tree.item_id)
    tree.parent_bed_id = bed.item_id
    result = ops.change_object_type(ctx, item_ids=[_id(bed), _id(tree)],
                                    object_type="PERENNIAL")
    assert result["item_ids"] == [_id(bed), _id(tree)]
    assert set(result["changed_item_ids"]) == {_id(bed), _id(tree)}
    assert result["relinked_plant_ids"] == [_id(tree)]
    assert tree.parent_bed_id is None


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


@pytest.mark.parametrize(("details", "says"), [
    ({"planting_date": "01/03/2026"}, ["use YYYY-MM-DD", "planting_date"]),
    ({"planting_date": "1800-01-01"}, ["1971-01-01", "2999-12-31"]),
    ({"planting_date": "2026-05-01", "removal_date": "2026-04-01"},
     ["the removal date must be after the planting date", "2026-05-01"]),
])
def test_a_date_refusal_says_what_to_do(
    ctx: OpContext, tree: Any, details: dict[str, Any], says: list[str]
) -> None:
    with pytest.raises(PropertyRefused) as refused:
        ops.set_plant_details(ctx, item_id=_id(tree), details=details)
    for text in says:
        assert text in str(refused.value).lower() or text in str(refused.value)


def test_a_repeated_function_is_stored_once_in_its_first_place(ctx: OpContext, tree: Any) -> None:
    ops.set_plant_details(ctx, item_id=_id(tree), details={
        "functions": ["dye", "dye", "pollinator_attractor", "dye"]})
    assert tree.metadata["plant_species"]["functions"] == ["dye", "pollinator_attractor"]
    with pytest.raises(PropertyRefused) as refused:  # the same set again changes nothing
        ops.set_plant_details(ctx, item_id=_id(tree), details={
            "functions": ["dye", "pollinator_attractor", "pollinator_attractor"]})
    assert refused.value.code == "unchanged"


@pytest.mark.parametrize("empty", [None, ""])
def test_an_empty_text_or_null_removes_a_date(ctx: OpContext, tree: Any, empty: Any) -> None:
    """The description says null or an empty text removes a value, dates included."""
    ops.set_plant_details(ctx, item_id=_id(tree), details={
        "planting_date": "2026-05-01", "removal_date": "2026-09-01"})
    # the removal is also what the cross-date check sees: a later planting is no
    # conflict with a removal this same call takes away
    ops.set_plant_details(ctx, item_id=_id(tree), details={
        "removal_date": empty, "planting_date": "2026-10-01"})
    assert ops.get_plant_details(ctx, item_id=_id(tree))["dates"] == {
        "planting_date": "2026-10-01", "removal_date": None}
    ops.set_plant_details(ctx, item_id=_id(tree), details={"planting_date": empty})
    assert "planting_date" not in tree.metadata["plant_instance"]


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


# ── one undo restores the saved item exactly, for every builder ─────────────
#
# ONE table of every write the #816 builders make: every table key, every type
# change a shape allows (both ways), plant details (instance fields, dates,
# traits, mixed) from an absent, an empty and a filled instance, the Plant Details
# panel's single-field paths, a reference point's editor and a TOOL_SHED with an
# explicit roof. Each runs from a freshly built item and from the same item
# reloaded from its saved form. What a save writes must be the same before the
# write and after one undo, and the objects the command reports changed must be
# exactly the one written (``_changed_ids``: a builder whose command does not name
# its item fails here).


def _saved(item: Any) -> dict[str, Any]:
    """What a save writes, as a copy (the serialised form shares the item's dicts)."""
    from copy import deepcopy

    from open_garden_planner.core.project import ProjectManager

    return deepcopy(ProjectManager._serialize_item(item))


def _reloaded(ctx: OpContext, item: Any) -> Any:
    from open_garden_planner.core.project import ProjectManager

    return _add(ctx, ProjectManager._deserialize_item(_saved(item)))


def _shrub(instance: dict[str, Any] | None = None) -> CircleItem:
    item = CircleItem(500, 500, 60, object_type=ObjectType.SHRUB)
    item.metadata["plant_species"] = {"common_name": "Currant"}
    if instance is not None:
        item.metadata["plant_instance"] = dict(instance)
    return item


def _shrub_with_null_instance() -> CircleItem:
    """A hand-edited or legacy file's ``"plant_instance": null`` (a reload keeps it)."""
    item = _shrub()
    item.metadata["plant_instance"] = None
    return item


def _reference_point() -> Any:
    from open_garden_planner.ui.canvas.items.reference_point_item import ReferencePointItem
    from open_garden_planner.ui.reference_points import PointProperties

    return ReferencePointItem(100, 100, 3, name="A",
                              metadata=PointProperties(name="A").to_metadata())


def _minimal_reference_point() -> Any:
    """ADR-080's minimal record: the marker alone; every other key at its default."""
    from open_garden_planner.core import reference_points as ref
    from open_garden_planner.ui.canvas.items.reference_point_item import ReferencePointItem

    return ReferencePointItem(100, 100, 3, name="A", metadata={ref.MARKER: True})


def _edit_reference_point(ctx: OpContext, item: Any) -> Any:
    import dataclasses as dc

    from open_garden_planner.ui.reference_points import PointProperties, point_edit_command

    position = item.mapToScene(item.rect().center())
    new = dc.replace(PointProperties.from_item(item), name="B", color="#ff0000", size=10.0,
                     stroke_width=3.0)
    command = point_edit_command(item, new, position)  # the editor's own builder
    assert command is not None
    ctx.command_manager.execute(command)
    return command


def _set(properties: dict[str, Any]) -> Callable[[OpContext, Any], Any]:
    return lambda ctx, it: ops.set_object_properties(
        ctx, item_ids=[_id(it)], properties=properties)


def _retype(target: str) -> Callable[[OpContext, Any], Any]:
    return lambda ctx, it: ops.change_object_type(ctx, item_ids=[_id(it)], object_type=target)


def _details(details: dict[str, Any]) -> Callable[[OpContext, Any], Any]:
    return lambda ctx, it: ops.set_plant_details(ctx, item_id=_id(it), details=details)


def _run_command(build: Callable[[Any], Any]) -> Callable[[OpContext, Any], Any]:
    def run(ctx: OpContext, it: Any) -> Any:
        command = build(it)
        assert command is not None, "the builder built nothing"
        ctx.command_manager.execute(command)
        return command

    return run


def _shape_maker(shape: str, object_type: ObjectType) -> Callable[[], Any]:
    if shape == "rectangle":
        return lambda: RectangleItem(0, 0, 400, 300, object_type=object_type)
    if shape == "ellipse":
        return lambda: EllipseItem(0, 0, 400, 300, object_type=object_type)
    if shape == "circle":
        return lambda: CircleItem(500, 500, 60, object_type=object_type)
    if shape == "polygon":
        return lambda: _polygon(object_type)
    return lambda: PolylineItem([QPointF(0, 0), QPointF(300, 0)], object_type=object_type)


def _shed_with_roof() -> RectangleItem:
    item = RectangleItem(0, 0, 300, 200, object_type=ObjectType.TOOL_SHED)
    item.metadata["roof_style"] = "gable"
    item._setup_styling()  # as the roof_style write does: an explicit roof paints its pen
    return item


def _poly(object_type: ObjectType) -> PolygonItem:
    return _polygon(object_type)


def _line_of(object_type: ObjectType,
             style: PathFenceStyle = PathFenceStyle.NONE) -> PolylineItem:
    return PolylineItem([QPointF(0, 0), QPointF(300, 0)], object_type=object_type,
                        path_fence_style=style)


#: Every kind of object the sweep writes each of its keys on, built fresh: plain
#: shapes, beds and containers, buildings, sprite-painted ones (a raised bed, a
#: tool shed, a tree, a shrub), lines with and without a preset, and text.
SWEEP_MAKERS: dict[str, Callable[[], Any]] = {
    "rect": lambda: RectangleItem(0, 0, 400, 300),
    "ellipse": lambda: EllipseItem(0, 0, 400, 300),
    "circle": lambda: CircleItem(500, 500, 60),
    "polygon": lambda: _poly(ObjectType.GENERIC_POLYGON),
    "lawn": lambda: _poly(ObjectType.LAWN),
    "bed-polygon": lambda: _poly(ObjectType.GARDEN_BED),
    "raised-bed": lambda: RectangleItem(0, 0, 400, 300, object_type=ObjectType.RAISED_BED),
    "container-round": lambda: CircleItem(800, 800, 60, object_type=ObjectType.CONTAINER_ROUND),
    "container": lambda: RectangleItem(0, 0, 100, 100, object_type=ObjectType.CONTAINER),
    "house": lambda: RectangleItem(0, 0, 800, 600, object_type=ObjectType.HOUSE),
    "house-polygon": lambda: _poly(ObjectType.HOUSE),
    "greenhouse": lambda: RectangleItem(0, 0, 800, 600, object_type=ObjectType.GREENHOUSE),
    "tool-shed": lambda: RectangleItem(0, 0, 300, 200, object_type=ObjectType.TOOL_SHED),
    "tree": lambda: CircleItem(500, 500, 80, object_type=ObjectType.TREE),
    "shrub": lambda: CircleItem(500, 500, 80, object_type=ObjectType.SHRUB),
    "path": lambda: _line_of(ObjectType.PATH),
    "gravel-path": lambda: _line_of(ObjectType.PATH, PathFenceStyle.GRAVEL_PATH),
    "fence": lambda: _line_of(ObjectType.FENCE),
    "wall": lambda: _line_of(ObjectType.WALL),
    "text": lambda: TextItem(200, 200, content="Hello"),
    "callout": lambda: CalloutItem(QPointF(0, 0), QPointF(80, -60), content="Look"),
}


def _new_value(item: Any, key: str) -> Any:
    """A valid value for ``key`` on ``item`` that differs from the current one."""
    from open_garden_planner.ui.object_property_apply import item_facts, read_property

    spec = BY_KEY[key]
    row = spec.describe(item_facts(item))
    current = read_property(item, key)
    if spec.value_type == "text":
        return "Changed" if current != "Changed" else "Other"
    if spec.value_type == "bool":
        return not current if current is not None else True
    if spec.value_type == "color":
        return "#123456" if current != "#123456" else "#654321"
    if spec.value_type == "choice":
        return next(c for c in row["choices"] if c != current and c is not None)
    low, high = row["minimum"], row["maximum"]
    for share in (0.25, 0.5, 0.75):
        candidate = round(low + (high - low) * share, 1)
        if candidate != current:
            return candidate
    raise AssertionError(key)


def _sweep(key: str) -> Callable[[OpContext, Any], Any]:
    return lambda ctx, it: ops.set_object_properties(
        ctx, item_ids=[_id(it)], properties={key: _new_value(it, key)})


def _exactness_rows() -> list[Any]:
    from open_garden_planner.core.object_types import get_valid_types_for_shape
    from open_garden_planner.ui.object_property_apply import lifetime_date_command, trait_command
    from open_garden_planner.ui.plant_details_apply import plant_instance_command

    rows: list[Any] = []
    for key, (kind, value, _expected) in CASES.items():
        rows.append(pytest.param(MAKERS[kind], _set({key: value}), id=f"key-{key}"))
    rows += [
        pytest.param(MAKERS["path"], _set({"path_fence_style": "GRAVEL_PATH", "stroke_width": 80,
                                           "stroke_color": "#112233"}), id="preset+stroke"),
        pytest.param(MAKERS["path"], _set({"path_fence_style": "GRAVEL_PATH",
                                           "fill_pattern_scale": 2.0}), id="preset+transform"),
        pytest.param(lambda: RectangleItem(0, 0, 300, 200, object_type=ObjectType.TOOL_SHED),
                     _set({"roof_style": "gable"}), id="tool-shed-roof"),
        pytest.param(_shed_with_roof, _retype("GENERIC_RECTANGLE"),
                     id="type-tool-shed-with-roof-to-generic"),
    ]
    generic = {"rectangle": ObjectType.GENERIC_RECTANGLE, "ellipse": ObjectType.GENERIC_ELLIPSE,
               "circle": ObjectType.GENERIC_CIRCLE, "polygon": ObjectType.GENERIC_POLYGON,
               "polyline": ObjectType.PATH}
    for shape, base in generic.items():
        for target in get_valid_types_for_shape(shape):  # type: ignore[arg-type]
            if target is base:
                continue
            rows.append(pytest.param(_shape_maker(shape, base), _retype(target.name),
                                     id=f"type-{shape}-{base.name}-to-{target.name}"))
            rows.append(pytest.param(_shape_maker(shape, target), _retype(base.name),
                                     id=f"type-{shape}-{target.name}-to-{base.name}"))

    filled = {"notes": "old", "planting_date": "2024-04-01", "variety_cultivar": "Red"}
    starts: dict[str, Callable[[], Any]] = {
        "absent": lambda: _shrub(), "empty": lambda: _shrub({}),
        "filled": lambda: _shrub(filled), "null": _shrub_with_null_instance,
    }
    details: dict[str, dict[str, Any]] = {
        "notes": {"notes": "x"},
        "variety": {"variety_cultivar": "Titania"},
        "height": {"current_height_cm": 120},
        "spread": {"current_spread_cm": 80},
        "custom": {"custom_fields": {"rootstock": "M9"}},
        "seed": {"seed_packet_id": "pk-1"},
        "planting": {"planting_date": "2025-03-01"},
        "removal": {"removal_date": "2031-03-01"},
        "both-dates": {"planting_date": "2025-03-01", "removal_date": "2031-03-01"},
        "notes+date": {"notes": "x", "planting_date": "2025-03-01"},
        "layer": {"permaculture_layer": "shrub"},
        "functions": {"functions": ["dye"]},
        "everything": {"notes": "x", "current_height_cm": 90, "planting_date": "2025-03-01",
                       "removal_date": "2031-03-01", "permaculture_layer": "shrub",
                       "functions": ["dye", "pollinator_attractor"]},
    }
    for start, make in starts.items():
        for name, request in details.items():
            rows.append(pytest.param(make, _details(request), id=f"plant-{start}-{name}"))
        rows += [
            pytest.param(make, _run_command(lambda it: plant_instance_command(it, "notes", "y")),
                         id=f"panel-instance-{start}"),
            pytest.param(make, _run_command(
                lambda it: lifetime_date_command(it, "removal_date", "2032-05-01")),
                id=f"panel-date-{start}"),
            pytest.param(make, _run_command(
                lambda it: trait_command(it, "permaculture_layer", "shrub", checked=False)),
                id=f"panel-trait-{start}"),
        ]
    rows.append(pytest.param(_reference_point, _edit_reference_point, id="reference-point"))
    rows.append(pytest.param(_minimal_reference_point, _edit_reference_point,
                             id="reference-point-minimal"))
    return rows


@pytest.mark.parametrize(("make", "write"), _exactness_rows())
def test_one_undo_restores_the_saved_item_exactly(
    ctx: OpContext, make: Callable[[], Any], write: Callable[[OpContext, Any], Any],
) -> None:
    fresh, reloaded = _add(ctx, make()), _reloaded(ctx, make())
    assert type(reloaded) is type(fresh), (
        f"reloaded item class {type(reloaded).__name__} != {type(fresh).__name__}"
    )
    for variant, item in [("fresh", fresh), ("reloaded", reloaded)]:
        _check_exact(ctx, item, write, variant)


def test_rectangle_cannot_change_to_legacy_hedge_section(ctx: OpContext) -> None:
    """#1115: HEDGE_SECTION is excluded from rectangle types; every allowed rectangle
    type change survives save and reload as the same item class and object_type."""
    from open_garden_planner.core.object_types import get_valid_types_for_shape

    rect_types = get_valid_types_for_shape("rectangle")
    assert ObjectType.HEDGE_SECTION not in rect_types

    rect = _add(ctx, RectangleItem(0, 0, 200, 100, object_type=ObjectType.GENERIC_RECTANGLE))
    with pytest.raises(PropertyRefused):
        _retype("HEDGE_SECTION")(ctx, rect)

    for target in rect_types:
        if target is ObjectType.GENERIC_RECTANGLE:
            continue
        item = _add(ctx, RectangleItem(0, 0, 200, 100, object_type=ObjectType.GENERIC_RECTANGLE))
        _retype(target.name)(ctx, item)
        reloaded = _reloaded(ctx, item)
        assert type(reloaded) is RectangleItem, target.name
        assert reloaded.object_type is target, target.name


def _check_exact(ctx: OpContext, item: Any, write: Callable[[OpContext, Any], Any],
                 variant: str) -> None:
    """Write, then: one undo step, the item reported changed, the save changed, one undo
    gives the saved item back exactly, and a redo gives the written one."""
    before = _saved(item)
    depth = ctx.command_manager.undo_depth
    result = write(ctx, item)  # no refusal is caught: every variant is really written
    assert ctx.command_manager.undo_depth == depth + 1, variant
    changed = (result["changed_item_ids"] if isinstance(result, dict)
               else ops._changed_ids(result))
    assert changed == [_id(item)], variant
    after = _saved(item)
    assert after != before, f"{variant}: the write changed nothing a save writes"
    ctx.command_manager.undo()
    assert _saved(item) == before, f"{variant}: undo"
    ctx.command_manager.redo()
    assert _saved(item) == after, f"{variant}: redo"
    ctx.command_manager.undo()


@pytest.mark.parametrize("maker", list(SWEEP_MAKERS))
def test_every_key_on_every_kind_undoes_exactly(ctx: OpContext, maker: str) -> None:
    """EVERY table key the object has, written on a fresh and a reloaded object of
    every sweep kind with a value in that object's range: one undo restores the saved
    item exactly (#816 review round 2: a fresh sprite-painted item's stroke keys)."""
    from open_garden_planner.core.object_properties import PROPERTIES
    from open_garden_planner.ui.object_property_apply import item_facts

    make = SWEEP_MAKERS[maker]
    failures = []
    for spec in PROPERTIES:
        if not spec.applies(item_facts(make())):
            continue
        for variant, item in (("fresh", _add(ctx, make())), ("reloaded", _reloaded(ctx, make()))):
            try:
                _check_exact(ctx, item, _sweep(spec.key), variant)
            except (AssertionError, PropertyRefused) as error:
                failures.append(f"{spec.key} ({variant}): {str(error).splitlines()[0]}")
    assert not failures, "\n".join(failures)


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
