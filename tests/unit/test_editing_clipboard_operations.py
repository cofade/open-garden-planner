"""Duplicate, copy, cut and paste as operations (#832, ADR-084).

The operations take ids and values; each success is ONE undo step that one undo reverses,
each refusal leaves the plan, the undo stack and the clipboard as they were.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.core.project import ProjectManager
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
    return OpContext(
        SimpleNamespace(
            canvas_scene=scene, canvas_view=view, _project_manager=ProjectManager()
        )
    )


def _plan(ctx: OpContext) -> str:
    """The plan as saved, without the volatile runtime keys the snapshot also carries."""
    data = ctx.project_manager.snapshot_dict(ctx.scene)
    data.pop("agent_meta", None)
    data.get("metadata", {}).pop("modified", None)
    return json.dumps(data, default=str, sort_keys=True)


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


def test_duplicate_keeps_its_old_behaviour_while_paste_refuses(ctx: OpContext) -> None:
    """The owner's locked-destination guard covers Paste, not Duplicate (#1174 round 2)."""
    from open_garden_planner.models.layer import Layer

    bed, plant = _bed_with_plant(ctx)
    locked = Layer(name="Locked")
    ctx.scene.add_layer(locked)
    plant.layer_id = locked.id
    ctx.scene.update_layer_lock(locked.id, True)
    depth = _depth(ctx)

    duplicated = duplicate_objects(ctx, item_ids=[_ids(bed)], dx=1000.0, dy=0.0)

    assert duplicated["count"] == 2, "the bed and its external plant"
    assert _depth(ctx) == depth + 1, "duplicate is still one undo step"
    assert _count(ctx) == 4

    copy_objects(ctx, item_ids=[_ids(bed)])
    before, paste_depth = _plan(ctx), _depth(ctx)
    with pytest.raises(OperationRefused) as refused:
        paste_objects(ctx)

    assert refused.value.code == "layer_locked"
    assert _plan(ctx) == before and _depth(ctx) == paste_depth
    ctx.command_manager.undo()
    assert _count(ctx) == 2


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


def test_cut_with_the_plants_refuses_a_locked_plant_and_keeps_the_clipboard(
    ctx: OpContext,
) -> None:
    """Cut's shared delete body has the same protection; the clipboard is untouched."""
    from open_garden_planner.models.layer import Layer

    bed, plant = _bed_with_plant(ctx)
    locked = Layer(name="Locked")
    ctx.scene.add_layer(locked)
    plant.layer_id = locked.id
    ctx.scene.update_layer_lock(locked.id, True)
    ctx.view._clipboard = []
    depth, before = _depth(ctx), _plan(ctx)

    with pytest.raises(OperationRefused) as refused:
        cut_objects(ctx, item_ids=[_ids(bed)], contained_plants="delete")

    assert refused.value.code == "contains_locked"
    assert ctx.view._clipboard == [], "a refused Cut stores nothing"
    assert _depth(ctx) == depth and _plan(ctx) == before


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


def test_paste_refuses_a_copied_objects_locked_layer(ctx: OpContext) -> None:
    """Fable's third live case (#1174): the copy's original layer is locked."""
    from open_garden_planner.models.layer import Layer

    layer = Layer(name="Locked")
    ctx.scene.add_layer(layer)
    source = _rect(ctx)
    source.layer_id = layer.id
    copy_objects(ctx, item_ids=[_ids(source)])
    clipboard = list(ctx.view._clipboard)
    count, depth = _count(ctx), _depth(ctx)
    layer.locked = True
    before = _plan(ctx)

    with pytest.raises(OperationRefused) as refused:
        paste_objects(ctx)

    assert refused.value.code == "layer_locked"
    assert "Locked" in str(refused.value)
    assert (_count(ctx), _depth(ctx)) == (count, depth), "nothing was pasted"
    assert _plan(ctx) == before, "a refusal changes nothing"
    assert ctx.view._clipboard == clipboard


def test_paste_refuses_a_stale_layer_that_falls_back_to_a_locked_active_one(
    ctx: OpContext,
) -> None:
    """The effective destination is checked, not only the recorded id (#1174 P0)."""
    source = _rect(ctx)
    copy_objects(ctx, item_ids=[_ids(source)])
    ctx.view._clipboard[0]["layer_id"] = UNKNOWN
    active = ctx.scene.active_layer
    assert active is not None
    active.locked = True
    ctx.scene.update_layer_lock(active.id, True)
    count, depth, before = _count(ctx), _depth(ctx), _plan(ctx)

    with pytest.raises(OperationRefused) as refused:
        paste_objects(ctx)

    assert refused.value.code == "layer_locked"
    assert active.name in str(refused.value), "the effective (active) layer is named"
    assert (_count(ctx), _depth(ctx)) == (count, depth)
    assert _plan(ctx) == before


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


def test_a_clipboard_the_serializer_cannot_rebuild_refuses_nothing_created(
    ctx: OpContext,
) -> None:
    """#1181: the second refusal the paste description now lists."""
    ctx.view._clipboard = [{"object_type": "GENERIC_RECTANGLE"}]
    ctx.view._clipboard_guild_members = {}
    depth, count = _depth(ctx), _count(ctx)
    with pytest.raises(OperationRefused) as refused:
        paste_objects(ctx)
    assert refused.value.code == "nothing_created"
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


def _nudge(ctx: OpContext, item: Any) -> None:
    """A 1 cm move east through the command every move path uses."""
    from PyQt6.QtCore import QPointF

    from open_garden_planner.core.commands import MoveItemsCommand

    ctx.command_manager.execute(MoveItemsCommand([item], QPointF(1.0, 0.0)))


def test_a_pasted_triangle_bed_keeps_its_plant_after_a_nudge(ctx: OpContext) -> None:
    """Round-3 review P1: the copied right-triangle bed (model 20000 cm², box about 43600)
    pasted over a 173 x 173 square (29929 cm²) kept its plant, and a 1 cm nudge moved the
    plant to the square, because the smallest-bed lookup ranked by ``boundingRect``.
    Both now rank by model area: the triangle is the smaller bed both times."""
    from PyQt6.QtCore import QPointF

    from open_garden_planner.ui.canvas.items import PolygonItem

    tri = PolygonItem([QPointF(0, 0), QPointF(200, 0), QPointF(0, 200)],
                      object_type=ObjectType.GARDEN_BED)
    tri.setPos(1000, 1000)
    ctx.scene.addItem(tri)
    plant = CircleItem(1030, 1030, 3.0, object_type=ObjectType.PERENNIAL)
    ctx.scene.addItem(plant)
    tri.add_child_id(plant.item_id)
    plant.parent_bed_id = tri.item_id
    square = RectangleItem(x=0.0, y=0.0, width=173.0, height=173.0,
                           object_type=ObjectType.RAISED_BED)
    ctx.scene.addItem(square)
    result = duplicate_objects(ctx, item_ids=[_ids(tri)], dx=-1000.0, dy=-1000.0)
    new = [_find(ctx, i) for i in result["item_ids"]]
    new_tri = next(i for i in new if i.object_type is ObjectType.GARDEN_BED)
    new_plant = next(i for i in new if i.object_type is ObjectType.PERENNIAL)
    assert new_plant.parent_bed_id == new_tri.item_id
    _nudge(ctx, new_plant)
    assert new_plant.parent_bed_id == new_tri.item_id
    assert new_plant.item_id in new_tri.child_item_ids
    assert new_plant.item_id not in square.child_item_ids


def test_a_square_copy_over_a_smaller_round_bed_leaves_its_plant_after_a_nudge(
    ctx: OpContext,
) -> None:
    """Round-3 review P1: a 95 x 95 copy (9025 cm²) pasted over a plant in a round bed of
    100 cm diameter (7854 cm²) left the plant in the round bed, and a 1 cm nudge moved it
    to the copy, whose ``boundingRect`` was the smaller. The round bed is smaller by
    model area, so it keeps the plant after the paste and after the nudge."""
    round_bed = CircleItem(1050, 1050, 50.0, object_type=ObjectType.GARDEN_BED)
    ctx.scene.addItem(round_bed)
    plant = CircleItem(1050, 1050, 3.0, object_type=ObjectType.PERENNIAL)
    ctx.scene.addItem(plant)
    round_bed.add_child_id(plant.item_id)
    plant.parent_bed_id = round_bed.item_id
    source = RectangleItem(x=0.0, y=0.0, width=95.0, height=95.0,
                           object_type=ObjectType.RAISED_BED)
    ctx.scene.addItem(source)
    result = duplicate_objects(ctx, item_ids=[_ids(source)], dx=1002.5, dy=1002.5)
    copy = _find(ctx, result["item_ids"][0])
    assert plant.parent_bed_id == round_bed.item_id
    _nudge(ctx, plant)
    assert plant.parent_bed_id == round_bed.item_id
    assert plant.item_id in round_bed.child_item_ids
    assert copy.child_item_ids == []


@pytest.mark.parametrize("side", [300.0, 60.0])
def test_a_grouped_bed_copied_over_its_original_keeps_its_copied_plant(
    ctx: OpContext, side: float
) -> None:
    """Round-3 review P2: a plant inside a copied GROUP was not among the created plants,
    so it never got its frozen copied link: over the original it fell to the tie, and a
    redo after undo detached it could lose the copied bed."""
    from open_garden_planner.ui.canvas.items import GroupItem

    scene, view = ctx.scene, ctx.view
    bed = RectangleItem(x=500.0, y=500.0, width=side, height=side,
                        object_type=ObjectType.RAISED_BED)
    scene.addItem(bed)
    plant = CircleItem(500.0 + side * 0.7, 500.0 + side * 0.7, 3.0,
                       object_type=ObjectType.PERENNIAL)
    scene.addItem(plant)
    bed.add_child_id(plant.item_id)
    plant.parent_bed_id = bed.item_id
    scene.clearSelection()
    bed.setSelected(True)
    plant.setSelected(True)
    view.group_selected()
    group = next(i for i in scene.items() if isinstance(i, GroupItem) and i.parentItem() is None)
    result = duplicate_objects(ctx, item_ids=[_ids(group)], dx=5.0, dy=5.0)
    new_group = _find(ctx, result["item_ids"][0])
    new_bed = next(c for c in new_group.childItems()
                   if getattr(c, "object_type", None) is ObjectType.RAISED_BED)
    new_plant = next(c for c in new_group.childItems()
                     if getattr(c, "object_type", None) is ObjectType.PERENNIAL)

    def links_hold() -> None:
        assert new_plant.parent_bed_id == new_bed.item_id
        assert new_bed.child_item_ids == [new_plant.item_id]
        assert plant.parent_bed_id == bed.item_id
        assert bed.child_item_ids == [plant.item_id]

    links_hold()
    # Lay the copy UNDER the original, so a tie left to the topmost bed would hand the
    # redone plant to the original: only the frozen copied link keeps it on the copy.
    new_group.setZValue(group.zValue() - 10.0)
    ctx.command_manager.undo()
    ctx.command_manager.redo()
    links_hold()


@pytest.mark.parametrize("grouped", [False, True])
def test_a_copied_plant_landing_in_a_strictly_smaller_bed_goes_there(
    ctx: OpContext, grouped: bool
) -> None:
    """#443, smallest wins, for a copied plant too (ADR-084 addendum): a bed copied with
    its plant onto a spot where a strictly smaller existing bed (a pot) holds the copied
    plant's point links that plant to the pot. A plant inside a copied GROUP follows the
    same rule (round-3 review P2: it was not tracked, so it kept the copied bed)."""
    from open_garden_planner.ui.canvas.items import GroupItem

    scene, view = ctx.scene, ctx.view
    bed = RectangleItem(x=500.0, y=500.0, width=300.0, height=300.0,
                        object_type=ObjectType.RAISED_BED)
    scene.addItem(bed)
    plant = CircleItem(710.0, 710.0, 3.0, object_type=ObjectType.PERENNIAL)
    scene.addItem(plant)
    bed.add_child_id(plant.item_id)
    plant.parent_bed_id = bed.item_id
    pot = CircleItem(1710.0, 1710.0, 20.0, object_type=ObjectType.CONTAINER_ROUND)
    scene.addItem(pot)
    source: Any = bed
    if grouped:
        scene.clearSelection()
        bed.setSelected(True)
        plant.setSelected(True)
        view.group_selected()
        source = next(i for i in scene.items()
                      if isinstance(i, GroupItem) and i.parentItem() is None)
    result = duplicate_objects(ctx, item_ids=[_ids(source)], dx=1000.0, dy=1000.0)
    new = [_find(ctx, i) for i in result["item_ids"]]
    if grouped:
        new = new[0].childItems()
    new_bed = next(c for c in new if getattr(c, "object_type", None) is ObjectType.RAISED_BED)
    new_plant = next(c for c in new if getattr(c, "object_type", None) is ObjectType.PERENNIAL)
    assert new_plant.parent_bed_id == pot.item_id
    assert pot.child_item_ids == [new_plant.item_id]
    assert new_bed.child_item_ids == []
    ctx.command_manager.undo()
    assert pot.child_item_ids == []
    ctx.command_manager.redo()
    assert new_plant.parent_bed_id == pot.item_id and pot.child_item_ids == [new_plant.item_id]


def test_undo_gives_a_bed_its_children_back_in_their_order(ctx: OpContext) -> None:
    """A smaller copy that takes three of four plants from a big bed: one undo gives them
    back, and the big bed's child list is in its old order (a re-link appends, which
    left the taken plants after the one that stayed)."""
    big = RectangleItem(x=0.0, y=0.0, width=600.0, height=600.0,
                        object_type=ObjectType.GARDEN_BED, name="Big")
    small = RectangleItem(x=1000.0, y=1000.0, width=60.0, height=60.0,
                          object_type=ObjectType.RAISED_BED, name="Small")
    ctx.scene.addItem(big)
    ctx.scene.addItem(small)
    plants = []
    for x, y in ((310.0, 310.0), (100.0, 500.0), (330.0, 320.0), (320.0, 340.0)):
        plant = CircleItem(center_x=x, center_y=y, radius=3.0,
                           object_type=ObjectType.PERENNIAL, name="Basil")
        ctx.scene.addItem(plant)
        big.add_child_id(plant.item_id)
        plant.parent_bed_id = big.item_id
        plants.append(plant)
    before = big.child_item_ids
    result = duplicate_objects(ctx, item_ids=[_ids(small)], dx=-700.0, dy=-700.0)
    copy = _find(ctx, result["item_ids"][0])
    assert big.child_item_ids == [plants[1].item_id]
    assert set(copy.child_item_ids) == {plants[i].item_id for i in (0, 2, 3)}
    ctx.command_manager.undo()
    assert all(p.parent_bed_id == big.item_id for p in plants)
    assert big.child_item_ids == before
