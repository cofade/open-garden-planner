"""Duplicate, copy, cut and paste as operations (#832, ADR-084).

The operations take ids and values; each success is ONE undo step that one undo reverses,
each refusal leaves the plan, the undo stack and the clipboard as they were.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.editing import (
    copy_objects,
    cut_objects,
    duplicate_objects,
    paste_objects,
)

UNKNOWN = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def ctx(qtbot: Any) -> OpContext:
    scene = CanvasScene(width_cm=3000, height_cm=3000)
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    return OpContext(SimpleNamespace(canvas_scene=scene, canvas_view=view))


def _rect(ctx: OpContext, x: float = 100.0, y: float = 100.0, name: str = "Box") -> RectangleItem:
    item = RectangleItem(x=x, y=y, width=60.0, height=40.0,
                         object_type=ObjectType.GENERIC_RECTANGLE, name=name)
    ctx.scene.addItem(item)
    return item


def _bed_with_plant(ctx: OpContext) -> tuple[RectangleItem, CircleItem]:
    bed = RectangleItem(x=500.0, y=500.0, width=300.0, height=200.0,
                        object_type=ObjectType.RAISED_BED, name="Bed")
    ctx.scene.addItem(bed)
    plant = CircleItem(center_x=600.0, center_y=600.0, radius=20.0,
                       object_type=ObjectType.PERENNIAL, name="Basil")
    ctx.scene.addItem(plant)
    bed.add_child_id(plant.item_id)
    plant.parent_bed_id = bed.item_id
    return bed, plant


def _ids(item: Any) -> str:
    return str(item.item_id)


def _find(ctx: OpContext, item_id: str) -> Any:
    return ctx.scene.find_item_by_id(UUID(item_id))


def _count(ctx: OpContext) -> int:
    return len([i for i in ctx.scene.items() if hasattr(i, "item_id")])


def _depth(ctx: OpContext) -> int:
    return int(ctx.command_manager.undo_depth)


def _centre(item: Any) -> tuple[float, float]:
    c = item.sceneBoundingRect().center()
    return round(c.x(), 3), round(c.y(), 3)


def test_the_four_operations_are_registered() -> None:
    for name in ("duplicate_objects", "paste_objects", "cut_objects"):
        spec = OPERATIONS[name]
        assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
            "editing", "plan_write", "write_token", "one_step")
    copy = OPERATIONS["copy_objects"]
    assert (copy.effect, copy.undo) == ("view", "not_undoable")
    assert "clipboard" in (copy.reason or "")


def test_duplicate_is_one_step_and_the_copy_is_offset(ctx: OpContext) -> None:
    source = _rect(ctx)
    start = _centre(source)
    depth = _depth(ctx)
    result = duplicate_objects(ctx, item_ids=[_ids(source)], dx=30.0, dy=-15.0)

    assert result["action"] == "duplicate_objects" and result["count"] == 1
    (new_id,) = result["item_ids"]
    copy = _find(ctx, new_id)
    assert copy is not None and copy is not source
    assert _centre(copy) == (start[0] + 30.0, start[1] - 15.0)
    assert copy.name == "Box"
    assert _depth(ctx) == depth + 1
    assert ctx.command_manager.undo_description == "Create duplicated objects"
    ctx.command_manager.undo()
    assert _find(ctx, new_id) is None
    assert _count(ctx) == 1


def test_duplicate_defaults_are_twenty_twenty(ctx: OpContext) -> None:
    source = _rect(ctx)
    start = _centre(source)
    result = duplicate_objects(ctx, item_ids=[_ids(source)])
    assert _centre(_find(ctx, result["item_ids"][0])) == (start[0] + 20.0, start[1] + 20.0)


def test_duplicating_a_bed_copies_its_plants_and_relinks_them(ctx: OpContext) -> None:
    bed, plant = _bed_with_plant(ctx)
    result = duplicate_objects(ctx, item_ids=[_ids(bed)], dx=1000.0, dy=0.0)
    assert result["count"] == 2, "the bed and its plant"
    new = [_find(ctx, i) for i in result["item_ids"]]
    new_bed = next(i for i in new if i.object_type is ObjectType.RAISED_BED)
    new_plant = next(i for i in new if i.object_type is ObjectType.PERENNIAL)
    assert new_plant.parent_bed_id == new_bed.item_id
    assert new_bed.item_id != bed.item_id and new_plant.item_id != plant.item_id
    assert plant.parent_bed_id == bed.item_id, "the original link is untouched"
    ctx.command_manager.undo()
    assert _count(ctx) == 2
    assert plant.parent_bed_id == bed.item_id


#: (width, height, rotation): a fresh copy's ``boundingRect`` is about 1 cm larger per
#: side than its original's, which an area comparison read as "larger" for a bed under
#: about 100 cm a side (round-2 review P1-a); the link must not depend on the size.
BED_SHAPES = [(300.0, 200.0, 0.0), (60.0, 60.0, 0.0), (30.0, 30.0, 0.0), (60.0, 60.0, 30.0)]


@pytest.mark.parametrize(("width", "height", "rotation"), BED_SHAPES)
@pytest.mark.parametrize("offset", [20.0, 1000.0])
@pytest.mark.parametrize("how", ["duplicate", "paste"])
def test_a_copied_bed_keeps_its_copied_plants_even_over_the_original(
    ctx: OpContext, offset: float, how: str, width: float, height: float, rotation: float
) -> None:
    """Dogfood D: at the default (20, 20) offset the copy overlaps the original bed, and
    the copied plants were linked to the ORIGINAL bed (the new bed had no children)."""
    bed = RectangleItem(x=500.0, y=500.0, width=width, height=height,
                        object_type=ObjectType.RAISED_BED, name="Bed")
    ctx.scene.addItem(bed)
    if rotation:
        bed._apply_rotation(rotation)
    centre = bed.sceneBoundingRect().center()
    radius = min(20.0, width / 10.0)
    plants = []
    # Every plant lies inside the inscribed circle, so inside the bed at any turn. At the
    # (20, 20) offset the first copied plant lands inside the ORIGINAL bed, and the third
    # original plant stands inside the COPY, at every size.
    for name, fx, fy in (("Basil", -0.25, -0.25), ("Thyme", 0.1, 0.05), ("Sage", 0.3, 0.3)):
        plant = CircleItem(center_x=centre.x() + fx * width, center_y=centre.y() + fy * height,
                           radius=radius, object_type=ObjectType.PERENNIAL, name=name)
        ctx.scene.addItem(plant)
        bed.add_child_id(plant.item_id)
        plant.parent_bed_id = bed.item_id
        plants.append(plant)
    if how == "duplicate":
        result = duplicate_objects(ctx, item_ids=[_ids(bed)], dx=offset, dy=offset)
    else:
        copy_objects(ctx, item_ids=[_ids(bed)])
        result = paste_objects(ctx, dx=offset, dy=offset)
    new = [_find(ctx, i) for i in result["item_ids"]]
    new_bed = next(i for i in new if i.object_type is ObjectType.RAISED_BED)
    new_plants = [i for i in new if i.object_type is ObjectType.PERENNIAL]
    assert len(new_plants) == 3

    def links_hold() -> None:
        assert all(p.parent_bed_id == new_bed.item_id for p in new_plants)
        assert set(new_bed.child_item_ids) == {p.item_id for p in new_plants}
        assert set(bed.child_item_ids) == {p.item_id for p in plants}
        assert all(p.parent_bed_id == bed.item_id for p in plants)

    links_hold()
    # Undo detaches the copied plants; a redo must state the copied links again.
    ctx.command_manager.undo()
    assert set(bed.child_item_ids) == {p.item_id for p in plants}
    ctx.command_manager.redo()
    links_hold()


def test_a_smaller_copied_bed_still_takes_an_existing_plant(ctx: OpContext) -> None:
    """Smallest bed wins for a plant that already existed (#443): a small bed pasted over
    a plant standing in a large bed takes it; one undo gives it back."""
    big = RectangleItem(x=0.0, y=0.0, width=600.0, height=600.0,
                        object_type=ObjectType.GARDEN_BED, name="Big")
    small = RectangleItem(x=1000.0, y=1000.0, width=60.0, height=60.0,
                          object_type=ObjectType.RAISED_BED, name="Small")
    plant = CircleItem(center_x=320.0, center_y=320.0, radius=5.0,
                       object_type=ObjectType.PERENNIAL, name="Basil")
    for item in (big, small, plant):
        ctx.scene.addItem(item)
    big.add_child_id(plant.item_id)
    plant.parent_bed_id = big.item_id
    result = duplicate_objects(ctx, item_ids=[_ids(small)], dx=-700.0, dy=-700.0)
    copy = _find(ctx, result["item_ids"][0])
    assert plant.parent_bed_id == copy.item_id
    assert plant.item_id in copy.child_item_ids and plant.item_id not in big.child_item_ids
    ctx.command_manager.undo()
    assert plant.parent_bed_id == big.item_id and plant.item_id in big.child_item_ids


@pytest.mark.parametrize(
    ("tool", "args", "code"),
    [
        (duplicate_objects, {"item_ids": []}, "empty_list"),
        (duplicate_objects, {"item_ids": "x"}, "not_a_list"),
        (duplicate_objects, {"item_ids": ["a", "a"]}, "repeated_id"),
        (duplicate_objects, {"item_ids": ["a"], "dx": float("nan")}, "not_a_number"),
        (duplicate_objects, {"item_ids": ["a"], "dy": True}, "not_a_number"),
        (copy_objects, {"item_ids": []}, "empty_list"),
        (cut_objects, {"item_ids": ["a"], "contained_plants": "all"}, "bad_contained_plants"),
        (paste_objects, {"dx": float("inf")}, "not_a_number"),
        (paste_objects, {}, "clipboard_empty"),
    ],
)
def test_a_refusal_changes_nothing(
    ctx: OpContext, tool: Any, args: dict[str, Any], code: str
) -> None:
    source = _rect(ctx)
    ctx.view._clipboard = []
    before, depth = _count(ctx), _depth(ctx)
    with pytest.raises(OperationRefused) as refused:
        tool(ctx, **args)
    assert refused.value.code == code and str(refused.value)
    assert (_count(ctx), _depth(ctx)) == (before, depth)
    assert source.scene() is ctx.scene


@pytest.mark.parametrize("tool", [duplicate_objects, copy_objects, cut_objects])
def test_an_unknown_id_is_refused_and_the_clipboard_survives(ctx: OpContext, tool: Any) -> None:
    kept = _rect(ctx)
    copy_objects(ctx, item_ids=[_ids(kept)])
    clipboard = list(ctx.view._clipboard)
    depth = _depth(ctx)
    with pytest.raises(ValueError, match="No object with id"):
        tool(ctx, item_ids=[_ids(kept), UNKNOWN])
    assert ctx.view._clipboard == clipboard and _depth(ctx) == depth and _count(ctx) == 1


def test_a_group_member_is_refused(ctx: OpContext) -> None:
    from open_garden_planner.core.commands import GroupCommand

    a, b = _rect(ctx, 100, 100), _rect(ctx, 300, 100)
    ctx.command_manager.execute(GroupCommand(ctx.scene, [a, b]))
    depth = _depth(ctx)
    with pytest.raises(ValueError, match="member of a group"):
        duplicate_objects(ctx, item_ids=[_ids(a)])
    assert _depth(ctx) == depth


def test_a_locked_layer_is_refused(ctx: OpContext) -> None:
    from open_garden_planner.models.layer import Layer

    layer = Layer(name="Locked")
    ctx.scene.add_layer(layer)
    item = _rect(ctx)
    item.layer_id = layer.id
    layer.locked = True
    depth = _depth(ctx)
    with pytest.raises(ValueError, match="locked layer"):
        duplicate_objects(ctx, item_ids=[_ids(item)])
    assert _depth(ctx) == depth


def test_an_uncopyable_kind_is_named(ctx: OpContext, monkeypatch: pytest.MonkeyPatch) -> None:
    from open_garden_planner.core.project import ProjectManager

    item = _rect(ctx, name="Odd")
    monkeypatch.setattr(ProjectManager, "_serialize_item", staticmethod(lambda _i: None))
    depth = _depth(ctx)
    with pytest.raises(OperationRefused, match="Odd") as refused:
        duplicate_objects(ctx, item_ids=[_ids(item)])
    assert refused.value.code == "not_copyable" and _depth(ctx) == depth


def test_copy_fills_the_clipboard_without_touching_the_plan(ctx: OpContext) -> None:
    bed, _plant = _bed_with_plant(ctx)
    depth, count = _depth(ctx), _count(ctx)
    result = copy_objects(ctx, item_ids=[_ids(bed)])
    assert result == {"action": "copy_objects", "stored": 2, "dropped": 0, "undo_description": None}
    assert len(ctx.view._clipboard) == 2
    assert (_depth(ctx), _count(ctx)) == (depth, count)


def test_a_second_copy_replaces_the_clipboard(ctx: OpContext) -> None:
    a, b = _rect(ctx, 100, 100, "A"), _rect(ctx, 400, 100, "B")
    copy_objects(ctx, item_ids=[_ids(a)])
    copy_objects(ctx, item_ids=[_ids(b)])
    assert [r["name"] for r in ctx.view._clipboard] == ["B"]


def test_paste_is_one_step_and_not_cumulative(ctx: OpContext) -> None:
    source = _rect(ctx)
    start = _centre(source)
    copy_objects(ctx, item_ids=[_ids(source)])
    depth = _depth(ctx)

    first = paste_objects(ctx, dx=40.0, dy=10.0)
    second = paste_objects(ctx, dx=40.0, dy=10.0)

    assert _depth(ctx) == depth + 2
    centres = [_centre(_find(ctx, r["item_ids"][0])) for r in (first, second)]
    assert centres[0] == centres[1] == (start[0] + 40.0, start[1] + 10.0), "pasting twice stacks"
    assert ctx.command_manager.undo_description == "Create pasted objects"
    ctx.command_manager.undo()
    assert _count(ctx) == 2
    ctx.command_manager.undo()
    assert _count(ctx) == 1
    assert len(ctx.view._clipboard) == 1, "the clipboard stays filled"


def test_paste_restores_the_layer_or_falls_back_to_the_active_one(ctx: OpContext) -> None:
    from open_garden_planner.models.layer import Layer

    layer = Layer(name="Paths")
    ctx.scene.add_layer(layer)
    source = _rect(ctx)
    source.layer_id = layer.id
    copy_objects(ctx, item_ids=[_ids(source)])
    assert _find(ctx, paste_objects(ctx)["item_ids"][0]).layer_id == layer.id

    ctx.view._clipboard[0]["layer_id"] = UNKNOWN
    fallback = _find(ctx, paste_objects(ctx)["item_ids"][0])
    assert fallback.layer_id == (ctx.scene.active_layer.id if ctx.scene.active_layer else None)


def _house_with_ridge(ctx: OpContext) -> tuple[RectangleItem, Any]:
    from open_garden_planner.ui.canvas.roof_ridge_link import build_linked_ridge

    house = RectangleItem(x=1000.0, y=1000.0, width=400.0, height=300.0,
                          object_type=ObjectType.HOUSE, name="House")
    ctx.scene.addItem(house)
    ridge = build_linked_ridge(house, None)
    assert ridge is not None
    ctx.scene.addItem(ridge)
    return house, ridge


def test_a_lone_roof_ridge_cannot_be_pasted(ctx: OpContext) -> None:
    _house, ridge = _house_with_ridge(ctx)
    copy_objects(ctx, item_ids=[_ids(ridge)])
    depth, count = _depth(ctx), _count(ctx)
    with pytest.raises(OperationRefused) as refused:
        paste_objects(ctx)
    assert refused.value.code == "ridge_only"
    assert (_depth(ctx), _count(ctx)) == (depth, count)


def test_a_pasted_house_gets_its_own_ridge_in_the_same_step(ctx: OpContext) -> None:
    from open_garden_planner.ui.canvas.roof_ridge_link import linked_ridge

    house, ridge = _house_with_ridge(ctx)
    copy_objects(ctx, item_ids=[_ids(house)])
    before = _count(ctx)
    depth = _depth(ctx)
    result = paste_objects(ctx)
    assert _count(ctx) == before + 2, "the house and a fresh ridge"
    assert _depth(ctx) == depth + 1
    new_ridge = linked_ridge(_find(ctx, result["item_ids"][0]))
    assert new_ridge is not None and new_ridge is not ridge
    ctx.command_manager.undo()
    assert _count(ctx) == before


@pytest.mark.parametrize("contained", ["keep", "delete"])
def test_cut_is_one_step_and_one_undo_restores_everything(ctx: OpContext, contained: str) -> None:
    bed, plant = _bed_with_plant(ctx)
    depth = _depth(ctx)
    result = cut_objects(ctx, item_ids=[_ids(bed)], contained_plants=contained)

    assert result["action"] == "cut_objects" and result["stored"] == 2
    assert _depth(ctx) == depth + 1
    assert bed.scene() is None
    if contained == "delete":
        assert plant.scene() is None
    else:
        assert plant.scene() is ctx.scene and plant.parent_bed_id is None
    ctx.command_manager.undo()
    assert bed.scene() is ctx.scene and plant.scene() is ctx.scene
    assert plant.parent_bed_id == bed.item_id
    assert len(ctx.view._clipboard) == 2, "undo does not empty the clipboard"
    # the clipboard pastes the bed WITH its plant, whichever answer was given
    assert paste_objects(ctx, dx=500.0, dy=0.0)["count"] == 2


def test_cut_then_paste_moves_an_object(ctx: OpContext) -> None:
    source = _rect(ctx)
    start = _centre(source)
    cut_objects(ctx, item_ids=[_ids(source)])
    assert source.scene() is None
    result = paste_objects(ctx, dx=0.0, dy=0.0)
    assert _centre(_find(ctx, result["item_ids"][0])) == start


@pytest.mark.parametrize("side", [300.0, 60.0])
@pytest.mark.parametrize("how", ["duplicate", "paste"])
def test_the_gui_duplicate_at_its_default_offset_keeps_the_copied_links(
    ctx: OpContext, how: str, side: float
) -> None:
    """Edit > Duplicate and Edit > Paste run the same body (and master's had the same bug,
    dogfood D); a 60 cm bed is below the size a boundingRect comparison let through."""
    bed = RectangleItem(x=500.0, y=500.0, width=side, height=side,
                        object_type=ObjectType.RAISED_BED, name="Bed")
    ctx.scene.addItem(bed)
    plant = CircleItem(center_x=500.0 + side / 4, center_y=500.0 + side / 4, radius=5.0,
                       object_type=ObjectType.PERENNIAL, name="Basil")
    ctx.scene.addItem(plant)
    bed.add_child_id(plant.item_id)
    plant.parent_bed_id = bed.item_id
    view = ctx.view
    ctx.scene.clearSelection()
    bed.setSelected(True)
    if how == "duplicate":
        view.duplicate_selected()
    else:
        view.copy_selected()
        view.paste()
    new_bed = next(i for i in ctx.scene.items()
                   if getattr(i, "object_type", None) is ObjectType.RAISED_BED and i is not bed)
    new_plant = next(i for i in ctx.scene.items()
                     if getattr(i, "object_type", None) is ObjectType.PERENNIAL and i is not plant)
    assert new_plant.parent_bed_id == new_bed.item_id
    assert plant.parent_bed_id == bed.item_id
