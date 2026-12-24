"""The seven selection operations (#817): validation, one undo step, the compass facts.

delete, move, group, ungroup, align, distribute and arrange of SEVERAL objects. Each
operation refuses before it changes anything (plan and undo depth untouched) and makes
exactly one undo step that restores the plan exactly. The compass tests pin the meaning
of every align and distribute mode, which the tool descriptions state.
"""

from __future__ import annotations

import json
import math
import typing
from collections.abc import Callable
from typing import Any

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import QMessageBox

from open_garden_planner.agent_api.tools import selection as selection_tools
from open_garden_planner.app.application import GardenPlannerApp
from open_garden_planner.core.alignment import AlignMode, DistributeMode
from open_garden_planner.core.constraints import AnchorRef
from open_garden_planner.core.item_geometry import scene_frame_rect
from open_garden_planner.core.measure_snapper import AnchorType
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OPERATIONS, OperationRefused
from open_garden_planner.core.stacking import ArrangeMode
from open_garden_planner.models.layer import Layer
from open_garden_planner.ui.canvas.items import CircleItem, RectangleItem
from open_garden_planner.ui.operations.context import OpContext
from open_garden_planner.ui.operations.objects import move_object
from open_garden_planner.ui.operations.selection import (
    align_objects,
    arrange_objects,
    delete_objects,
    distribute_objects,
    group_objects,
    move_objects,
    ungroup_objects,
)
from tests.operation_calls import call_op
from tests.parity.harness import VOLATILE_KEYS

NAMES = ("delete_objects", "move_objects", "group_objects", "ungroup_objects",
         "align_objects", "distribute_objects", "arrange_objects")


@pytest.fixture
def window(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> GardenPlannerApp:
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    win = GardenPlannerApp()
    qtbot.addWidget(win)
    return win


@pytest.fixture
def ctx(window: GardenPlannerApp) -> OpContext:
    return window._agent_host.op_context


def rect(ctx: OpContext, x: float, y: float, w: float = 50, h: float = 50, *,
         layer: Any = None, object_type: ObjectType = ObjectType.GENERIC_RECTANGLE) -> Any:
    item = RectangleItem(x, y, w, h, object_type=object_type,
                         layer_id=(layer or ctx.scene.active_layer).id)
    ctx.scene.addItem(item)
    return item


def sid(item: Any) -> str:
    return str(item.item_id)


def frame(item: Any) -> tuple[float, float, float, float]:
    r = scene_frame_rect(item)
    return (r.left(), r.top(), r.right(), r.bottom())


def plan(ctx: OpContext) -> dict[str, Any]:
    """The plan as the parity harness compares it: ``snapshot_dict`` less its volatile keys."""
    snapshot = json.loads(json.dumps(
        ctx.project_manager.snapshot_dict(ctx.scene, as_of_date=ctx.plan_date()),
        default=str, sort_keys=True))
    for path in VOLATILE_KEYS:
        node = snapshot
        for key in path[:-1]:
            node = node.get(key, {})
        node.pop(path[-1], None)
    # Items added straight to the scene tie on their z, so the scene's iteration order of
    # them is not stable across a group and its undo; items the tools make do not tie (the
    # parity scenarios compare the lists unsorted). The constraints are NOT sorted: their
    # order is compared as it is (see the constraint-order test).
    snapshot["objects"].sort(key=lambda row: row.get("item_id", ""))
    return snapshot


def depth(ctx: OpContext) -> int:
    return ctx.command_manager.undo_depth


def refuses(ctx: OpContext, code: str, call: Callable[[], Any]) -> OperationRefused:
    """Run ``call`` and assert it refuses with ``code``, leaving plan and stack as they were."""
    before, before_depth = plan(ctx), depth(ctx)
    with pytest.raises(OperationRefused) as caught:
        call()
    assert caught.value.code == code, caught.value
    assert depth(ctx) == before_depth, "a refusal pushed an undo step"
    assert plan(ctx) == before, "a refusal changed the plan"
    return caught.value


def one_undo_restores(ctx: OpContext, before: dict[str, Any], start_depth: int) -> None:
    assert depth(ctx) == start_depth + 1, "exactly one undo step"
    ctx.command_manager.undo()
    assert depth(ctx) == start_depth
    assert plan(ctx) == before, "one undo restored the plan exactly"


def test_every_operation_is_a_token_gated_one_step_plan_write() -> None:
    expected = {
        "delete_objects": ("item_ids", "contained_plants"),
        # the last two are the arrow-key nudge's own (#826 group B); the tool never
        # passes them
        "move_objects": ("item_ids", "dx", "dy", "allow_journal_pins", "riders"),
        "group_objects": ("item_ids",),
        "ungroup_objects": ("group_ids",),
        "align_objects": ("item_ids", "mode"),
        "distribute_objects": ("item_ids", "mode"),
        "arrange_objects": ("item_ids", "action"),
    }
    for name in NAMES:
        spec = OPERATIONS[name]
        assert (spec.domain, spec.effect, spec.gate, spec.undo) == (
            "selection", "plan_write", "write_token", "one_step"), name
        assert spec.params == expected[name], name


def test_the_tool_choices_are_exactly_the_enums_the_operations_use() -> None:
    def literal(alias: Any) -> list[str]:
        return list(typing.get_args(alias))

    assert literal(selection_tools.AlignModeName) == [m.name for m in AlignMode]
    assert literal(selection_tools.DistributeModeName) == [m.name for m in DistributeMode]
    assert literal(selection_tools.ArrangeAction) == [m.value for m in ArrangeMode]


# --------------------------------------------------------------- id validation (all seven)


@pytest.mark.parametrize("name", NAMES)
def test_every_tool_refuses_a_bad_id_list_before_changing_anything(
    ctx: OpContext, name: str
) -> None:
    from open_garden_planner.core.operations import OPERATIONS

    fn = OPERATIONS[name].fn
    param = "group_ids" if name == "ungroup_objects" else "item_ids"
    extra: dict[str, Any] = {
        "delete_objects": {}, "move_objects": {"dx": 10.0, "dy": 0.0},
        "group_objects": {}, "ungroup_objects": {},
        "align_objects": {"mode": "LEFT"}, "distribute_objects": {"mode": "HORIZONTAL"},
        "arrange_objects": {"action": "bring_to_front"},
    }[name]
    a, b = rect(ctx, 0, 0), rect(ctx, 200, 0)

    def call(ids: Any) -> Any:
        return fn(ctx, **{param: ids}, **extra)

    refuses(ctx, "not_a_list", lambda: call("not a list"))
    refuses(ctx, "not_a_list", lambda: call([1, 2]))
    refuses(ctx, "empty_list", lambda: call([]))
    refuses(ctx, "repeated_id", lambda: call([sid(a), sid(a)]))
    refuses(ctx, "repeated_id", lambda: call([sid(a), sid(a).upper()]))
    refuses(ctx, "invalid_id", lambda: call([sid(a), "not-a-uuid"]))
    refuses(ctx, "unknown_object", lambda: call([sid(a), "12345678-1234-5678-1234-567812345678"]))
    ctx.scene.active_layer.locked = True
    try:
        refuses(ctx, "locked_layer", lambda: call([sid(a), sid(b)]))
    finally:
        ctx.scene.active_layer.locked = False


def test_a_group_member_is_refused_by_the_agent(ctx: OpContext) -> None:
    a, b, c = rect(ctx, 0, 0), rect(ctx, 100, 0), rect(ctx, 200, 0)
    group_objects(ctx, item_ids=[sid(a), sid(b)])
    refuses(ctx, "group_member", lambda: move_objects(ctx, item_ids=[sid(a)], dx=5, dy=0))
    refuses(ctx, "group_member", lambda: group_objects(ctx, item_ids=[sid(a), sid(c)]))


# --------------------------------------------------------------------------- group


def test_group_takes_the_first_members_layer_and_is_one_undo_step(ctx: OpContext) -> None:
    other = Layer(name="Other")
    ctx.scene.add_layer(other)
    base = ctx.scene.active_layer
    a = rect(ctx, 0, 0, layer=base)
    b = rect(ctx, 200, 0, layer=other)
    before, start = plan(ctx), depth(ctx)

    result = group_objects(ctx, item_ids=[sid(b), sid(a)])

    assert result["action"] == "group_objects"
    assert result["item_ids"] == [sid(b), sid(a)]
    assert result["layer_id"] == str(other.id), "the first member's layer"
    assert a.layer_id == other.id and b.layer_id == other.id, "every member moved to it"
    [group_id] = result["created_ids"]
    group = ctx.scene.find_item_by_id(__import__("uuid").UUID(group_id))
    assert group is not None and a.parentItem() is group and b.parentItem() is group
    one_undo_restores(ctx, before, start)
    assert a.layer_id == base.id and b.layer_id == other.id


def test_group_refuses_too_few_and_a_roof_ridge(ctx: OpContext) -> None:
    a = rect(ctx, 0, 0)
    ridge = rect(ctx, 100, 0, object_type=ObjectType.ROOF_RIDGE)
    refuses(ctx, "too_few", lambda: group_objects(ctx, item_ids=[sid(a)]))
    refuses(ctx, "roof_ridge", lambda: group_objects(ctx, item_ids=[sid(a), sid(ridge)]))


# ------------------------------------------------------------------------- ungroup


def _group(ctx: OpContext, *members: Any) -> str:
    return str(group_objects(ctx, item_ids=[sid(m) for m in members])["created_ids"][0])


def test_ungroup_releases_the_members_onto_the_groups_layer_in_one_step(ctx: OpContext) -> None:
    a, b = rect(ctx, 0, 0), rect(ctx, 200, 0)
    group_id = _group(ctx, a, b)
    before, start = plan(ctx), depth(ctx)

    result = ungroup_objects(ctx, group_ids=[group_id])

    assert result["action"] == "ungroup_objects"
    assert sorted(result["item_ids"]) == sorted([sid(a), sid(b)])
    assert result["layer_id"] == str(a.layer_id)
    assert a.parentItem() is None and b.parentItem() is None
    one_undo_restores(ctx, before, start)


def test_several_groups_dissolve_in_one_compound_step(ctx: OpContext) -> None:
    items = [rect(ctx, 300 * i, 0) for i in range(4)]
    g1, g2 = _group(ctx, items[0], items[1]), _group(ctx, items[2], items[3])
    before, start = plan(ctx), depth(ctx)

    result = ungroup_objects(ctx, group_ids=[g1, g2])

    assert result["undo_description"] == "Ungroup 2 groups"
    assert len(result["item_ids"]) == 4
    one_undo_restores(ctx, before, start)


def test_ungroup_refuses_a_non_group_and_a_group_with_an_unsupported_transform(
    ctx: OpContext,
) -> None:
    a, b = rect(ctx, 0, 0), rect(ctx, 200, 0)
    refuses(ctx, "not_a_group", lambda: ungroup_objects(ctx, group_ids=[sid(a)]))
    group_id = _group(ctx, a, b)
    group = ctx.scene.find_item_by_id(__import__("uuid").UUID(group_id))
    group.setScale(2.0)  # a non-rigid transform: the members cannot be handed back
    refuses(ctx, "unsupported_transform", lambda: ungroup_objects(ctx, group_ids=[group_id]))


# ------------------------------------------------------------------------- arrange


def test_arrange_several_is_one_step_and_refuses_with_the_outcome_word(ctx: OpContext) -> None:
    a, b, c = (rect(ctx, 0, 0, 100, 100) for _ in range(3))
    ids = [sid(a), sid(b)]
    before, start = plan(ctx), depth(ctx)

    result = arrange_objects(ctx, item_ids=ids, action="bring_to_front")

    assert result["action"] == "arrange_objects" and result["item_ids"] == ids
    one_undo_restores(ctx, before, start)
    error = refuses(ctx, "already_at_front",
                    lambda: arrange_objects(ctx, item_ids=[sid(c)], action="bring_to_front"))
    assert "already_at_front" in str(error)
    refuses(ctx, "unknown_action", lambda: arrange_objects(ctx, item_ids=ids, action="up"))


# ---------------------------------------------------- align and distribute: compass facts

#: Two objects: SOUTH-WEST at (100, 100), NORTH-EAST at (400, 600); both 50 x 50.
#: Scene y is NORTH, so the object at y=600 is the northern one.
ALIGN_EXPECTED = {
    # mode: (which object moves, its new (left, bottom-or-south y, right, top-or-north y))
    "LEFT": ("ne", (100, 600, 150, 650)),     # its WEST edge goes to the westernmost edge
    "RIGHT": ("sw", (400, 100, 450, 150)),    # its EAST edge goes to the easternmost edge
    "TOP": ("sw", (100, 600, 150, 650)),      # SOUTHERN object goes UP to the NORTH edge (#1125)
    "BOTTOM": ("ne", (400, 100, 450, 150)),   # NORTHERN object comes DOWN to the SOUTH edge (#1125)
    "CENTER_H": ("sw", (250, 100, 300, 150)),  # centres on the middle north-south line
    "CENTER_V": ("sw", (100, 350, 150, 400)),  # centres on the middle east-west line
}


@pytest.mark.parametrize("mode", list(ALIGN_EXPECTED))
def test_align_compass_meaning_of_every_mode(ctx: OpContext, mode: str) -> None:
    south_west, north_east = rect(ctx, 100, 100), rect(ctx, 400, 600)
    before, start = plan(ctx), depth(ctx)

    result = align_objects(ctx, item_ids=[sid(south_west), sid(north_east)], mode=mode)

    which, (left, y_min, right, y_max) = ALIGN_EXPECTED[mode]
    mover = north_east if which == "ne" else south_west
    left_, top_, right_, bottom_ = frame(mover)
    assert (left_, right_) == pytest.approx((left, right))
    # Scene "top" is the smallest y: the SOUTH edge of an object. The names below say
    # which compass edge the expected numbers are.
    assert (top_, bottom_) == pytest.approx((y_min, y_max))
    assert result["action"] == "align_objects"
    assert result["undo_description"] == {
        "LEFT": "Align left", "RIGHT": "Align right", "TOP": "Align top",
        "BOTTOM": "Align bottom", "CENTER_H": "Align center horizontally",
        "CENTER_V": "Align center vertically"}[mode]
    one_undo_restores(ctx, before, start)


def test_align_top_puts_the_objects_on_the_northernmost_edge(
    ctx: OpContext, window: GardenPlannerApp
) -> None:
    """``TOP`` aligns the NORTH edges — the UPPER edge on the (y-flipped) screen (#1125)."""
    south, north = rect(ctx, 0, 100), rect(ctx, 300, 700)
    view = window.canvas_view
    screen_y = {item: view.mapFromScene(scene_frame_rect(item).center()).y()
                for item in (south, north)}
    assert screen_y[north] < screen_y[south], "the northern object is HIGHER on screen"

    align_objects(ctx, item_ids=[sid(south), sid(north)], mode="TOP")

    assert frame(south)[3] == frame(north)[3] == pytest.approx(750)  # largest y (north edge)
    assert north.pos().y() == 0 and south.pos().y() == pytest.approx(600)
    after = [view.mapFromScene(scene_frame_rect(i).center()).y() for i in (south, north)]
    assert after[0] == after[1] == screen_y[north], "both stand where the UPPER one stood"


def test_align_bottom_puts_the_objects_on_the_southernmost_edge(ctx: OpContext) -> None:
    """``BOTTOM`` aligns the SOUTH edges — the LOWER edge on screen (#1125)."""
    south, north = rect(ctx, 0, 100), rect(ctx, 300, 700)
    align_objects(ctx, item_ids=[sid(south), sid(north)], mode="BOTTOM")
    assert frame(south)[1] == frame(north)[1] == pytest.approx(100)  # smallest y (south edge)
    assert south.pos().y() == 0 and north.pos().y() == pytest.approx(-600)


@pytest.mark.parametrize("mode, axis", [("HORIZONTAL", 0), ("VERTICAL", 1)])
def test_distribute_keeps_the_outermost_two_and_spaces_the_centres(
    ctx: OpContext, mode: str, axis: int
) -> None:
    def at(distance: float) -> Any:  # distance along the axis; the other coordinate is 100
        return rect(ctx, distance, 100) if axis == 0 else rect(ctx, 100, distance)

    far, near, mid = at(900), at(0), at(100)  # listed in no particular order
    before, start = plan(ctx), depth(ctx)

    result = distribute_objects(ctx, item_ids=[sid(far), sid(near), sid(mid)], mode=mode)

    centres = [(scene_frame_rect(i).center().x(), scene_frame_rect(i).center().y())
               for i in (near, mid, far)]
    along = [c[axis] for c in centres]
    assert along == pytest.approx([25, 475, 925]), "outermost two stay, the middle one centred"
    assert result["undo_description"] == (
        "Distribute horizontally" if axis == 0 else "Distribute vertically")
    one_undo_restores(ctx, before, start)


def test_align_and_distribute_refusals(ctx: OpContext) -> None:
    a, b, c = rect(ctx, 0, 0), rect(ctx, 100, 0), rect(ctx, 200, 0)
    ids = [sid(a), sid(b), sid(c)]
    refuses(ctx, "too_few", lambda: align_objects(ctx, item_ids=[sid(a)], mode="LEFT"))
    refuses(ctx, "too_few", lambda: distribute_objects(ctx, item_ids=ids[:2], mode="HORIZONTAL"))
    refuses(ctx, "unknown_mode", lambda: align_objects(ctx, item_ids=ids, mode="UP"))
    refuses(ctx, "unknown_mode", lambda: distribute_objects(ctx, item_ids=ids, mode="LEFT"))
    # already aligned (all at y = 0) and already equally spaced
    refuses(ctx, "unchanged", lambda: align_objects(ctx, item_ids=ids, mode="TOP"))
    refuses(ctx, "unchanged", lambda: distribute_objects(ctx, item_ids=ids, mode="HORIZONTAL"))


def _awkward(ctx: OpContext, rotation: float, count: int) -> list[Any]:
    """Objects at fractional positions and sizes, turned by ``rotation`` (+1 degree each)."""
    spots = [(100.137, 200.71), (433.3331, 517.29), (812.07, 931.913), (1201.3, 77.1)]
    items = []
    for i, (x, y) in enumerate(spots[:count]):
        item = rect(ctx, x, y, 123.457 + i, 77.77 + i)
        item.moveBy(0.1 * i, 0.3)
        if rotation:
            item._apply_rotation(rotation + i)
        items.append(item)
    return items


@pytest.mark.parametrize("rotation", [0.0, 33.3])
@pytest.mark.parametrize("mode", [m.name for m in AlignMode])
def test_a_repeated_align_is_refused_not_a_ghost_step(
    ctx: OpContext, mode: str, rotation: float
) -> None:
    """The same align right after the first changes nothing: refused ``unchanged``, no
    undo step of ~1e-13 cm (package-2 review P1.2), rotated or not."""
    ids = [sid(i) for i in _awkward(ctx, rotation, 3)]
    align_objects(ctx, item_ids=ids, mode=mode)
    after, start = plan(ctx), depth(ctx)
    refuses(ctx, "unchanged", lambda: align_objects(ctx, item_ids=ids, mode=mode))
    assert plan(ctx) == after and depth(ctx) == start


@pytest.mark.parametrize("rotation", [0.0, 33.3])
@pytest.mark.parametrize("mode", [m.name for m in DistributeMode])
def test_a_repeated_distribute_is_refused_not_a_ghost_step(
    ctx: OpContext, mode: str, rotation: float
) -> None:
    ids = [sid(i) for i in _awkward(ctx, rotation, 4)]
    distribute_objects(ctx, item_ids=ids, mode=mode)
    after, start = plan(ctx), depth(ctx)
    refuses(ctx, "unchanged", lambda: distribute_objects(ctx, item_ids=ids, mode=mode))
    assert plan(ctx) == after and depth(ctx) == start


def _constrain(ctx: OpContext, a: Any, b: Any) -> None:
    ctx.scene.constraint_graph.add_constraint(
        AnchorRef(item_id=a.item_id, anchor_type=AnchorType.CENTER),
        AnchorRef(item_id=b.item_id, anchor_type=AnchorType.CENTER), 300.0)


@pytest.mark.parametrize("name, kwargs", [
    ("align_objects", {"mode": "LEFT"}),
    ("distribute_objects", {"mode": "HORIZONTAL"}),
])
def test_align_and_distribute_still_refuse_a_constrained_object(
    ctx: OpContext, name: str, kwargs: dict[str, Any]
) -> None:
    a, b, c = rect(ctx, 0, 50), rect(ctx, 400, 0), rect(ctx, 900, 200)
    _constrain(ctx, a, b)
    error = refuses(ctx, "constrained",
                    lambda: OPERATIONS[name].fn(ctx, item_ids=[sid(a), sid(b), sid(c)], **kwargs))
    assert "constraint" in str(error)


def test_move_objects_moves_a_constrained_object_as_the_nudge_does(ctx: OpContext) -> None:
    """#825: the listed objects move, their constraint partner follows, ONE step."""
    a, b, c = rect(ctx, 0, 50), rect(ctx, 300, 50), rect(ctx, 900, 200)
    _constrain(ctx, a, b)
    before, start = plan(ctx), depth(ctx)
    b_before = QPointF(b.pos())
    result = move_objects(ctx, item_ids=[sid(a), sid(c)], dx=10.0, dy=0.0)
    assert b.pos() - b_before == QPointF(10, 0), "the partner followed"
    assert {row["item_id"] for row in result["moved_objects"]} == {sid(a), sid(b), sid(c)}
    one_undo_restores(ctx, before, start)


# --------------------------------------------------------------------------- move


def _planted_bed(ctx: OpContext) -> tuple[Any, Any]:
    bed = rect(ctx, 0, 0, 400, 300, object_type=ObjectType.GARDEN_BED)
    plant = CircleItem(100, 100, 20, object_type=ObjectType.TREE, layer_id=ctx.scene.active_layer.id)
    ctx.scene.addItem(plant)
    return bed, plant


def _link(window: GardenPlannerApp, bed: Any, plant: Any) -> None:
    call_op(window, "set_parent_bed", item_id=sid(plant), bed_id=sid(bed))


def test_move_carries_the_beds_plants_clamps_one_common_offset_and_is_one_step(
    ctx: OpContext, window: GardenPlannerApp
) -> None:
    bed, plant = _planted_bed(ctx)
    _link(window, bed, plant)
    other = rect(ctx, 1000, 1000)
    before, start = plan(ctx), depth(ctx)
    bed_before, plant_before = QPointF(bed.pos()), QPointF(plant.pos())

    result = move_objects(ctx, item_ids=[sid(bed), sid(other)], dx=30.0, dy=20.0)

    assert result["action"] == "move_objects"
    assert result["children_moved"] == 1 and result["item_ids"] == [sid(bed), sid(other)]
    assert bed.pos() - bed_before == QPointF(30, 20)
    assert plant.pos() - plant_before == QPointF(30, 20), "the plant went with its bed"
    one_undo_restores(ctx, before, start)


def test_a_plant_that_is_listed_too_moves_once(ctx: OpContext, window: GardenPlannerApp) -> None:
    bed, plant = _planted_bed(ctx)
    _link(window, bed, plant)
    start = QPointF(plant.pos())
    result = move_objects(ctx, item_ids=[sid(bed), sid(plant)], dx=10.0, dy=0.0)
    assert result["children_moved"] == 0
    assert plant.pos() - start == QPointF(10, 0)


def _bed_with_locked_plant(ctx: OpContext) -> tuple[Any, Any, Layer]:
    """Fable's live case (#1174): a tomato on a locked layer inside a bed on an open one."""
    locked = Layer(name="Locked")
    ctx.scene.add_layer(locked)
    bed = rect(ctx, 100, 100, 400, 300, object_type=ObjectType.GARDEN_BED)
    plant = CircleItem(
        200, 200, 20, object_type=ObjectType.PERENNIAL, name="Tomato", layer_id=locked.id
    )
    ctx.scene.addItem(plant)
    bed.add_child_id(plant.item_id)
    plant.parent_bed_id = bed.item_id
    ctx.scene.update_layer_lock(locked.id, True)
    return bed, plant, locked


@pytest.mark.parametrize("mode", ["LEFT", "HORIZONTAL", "VERTICAL"])
def test_layout_refuses_to_carry_a_locked_plant(ctx: OpContext, mode: str) -> None:
    bed, _plant, _locked = _bed_with_locked_plant(ctx)
    ids = [sid(bed), sid(rect(ctx, 0, 0)), sid(rect(ctx, 900, 900))]
    operation = align_objects if mode == "LEFT" else distribute_objects
    refuses(ctx, "carries_locked", lambda: operation(ctx, item_ids=ids, mode=mode))


def test_align_can_leave_the_carrier_stationary(ctx: OpContext) -> None:
    bed, plant, _locked = _bed_with_locked_plant(ctx)
    other = rect(ctx, 900, 900)
    before = QPointF(plant.pos())
    align_objects(ctx, item_ids=[sid(bed), sid(other)], mode="LEFT")
    assert plant.pos() == before


def test_move_objects_refuses_a_bed_carrying_a_locked_plant(ctx: OpContext) -> None:
    bed, plant, _locked = _bed_with_locked_plant(ctx)
    bed_before, plant_before = QPointF(bed.pos()), QPointF(plant.pos())

    error = refuses(
        ctx,
        "carries_locked",
        lambda: move_objects(ctx, item_ids=[sid(bed)], dx=50.0, dy=0.0),
    )

    assert "Tomato" in error.message and "'Locked'" in error.message
    assert bed.pos() == bed_before and plant.pos() == plant_before, "nothing moved"


def test_move_object_refuses_a_bed_carrying_a_locked_plant(ctx: OpContext) -> None:
    bed, plant, _locked = _bed_with_locked_plant(ctx)
    plant_before = QPointF(plant.pos())

    refuses(
        ctx,
        "carries_locked",
        lambda: move_object(ctx, item_id=sid(bed), dx=50.0, dy=0.0),
    )

    assert plant.pos() == plant_before


def _follower_bed_with_locked_plant(ctx: OpContext) -> tuple[Any, Any, Any]:
    """A mover constrained to a bed whose external plant is on a locked layer."""
    locked = Layer(name="Locked")
    ctx.scene.add_layer(locked)
    mover = rect(ctx, 100, 100)
    bed = rect(ctx, 500, 500, 400, 300, object_type=ObjectType.GARDEN_BED)
    plant = CircleItem(
        600, 600, 20, object_type=ObjectType.PERENNIAL, name="Tomato", layer_id=locked.id
    )
    ctx.scene.addItem(plant)
    bed.add_child_id(plant.item_id)
    plant.parent_bed_id = bed.item_id
    ctx.scene.update_layer_lock(locked.id, True)
    a_centre = mover.mapToScene(mover.rect().center())
    b_centre = bed.mapToScene(bed.rect().center())
    ctx.scene.constraint_graph.add_constraint(
        AnchorRef(mover.item_id, AnchorType.CENTER),
        AnchorRef(bed.item_id, AnchorType.CENTER),
        math.hypot(b_centre.x() - a_centre.x(), b_centre.y() - a_centre.y()),
    )
    return mover, bed, plant


@pytest.mark.parametrize("tool", ["move_objects", "move_object"])
def test_a_solver_following_bed_refuses_a_locked_plant(ctx: OpContext, tool: str) -> None:
    """The requested mover is clear; the SOLVER moves the bed (#1174 review P0)."""
    mover, bed, plant = _follower_bed_with_locked_plant(ctx)
    before = (QPointF(mover.pos()), QPointF(bed.pos()), QPointF(plant.pos()))
    error = (
        refuses(
            ctx,
            "carries_locked",
            lambda: move_objects(ctx, item_ids=[sid(mover)], dx=20.0, dy=0.0),
        )
        if tool == "move_objects"
        else refuses(
            ctx,
            "carries_locked",
            lambda: move_object(ctx, item_id=sid(mover), dx=20.0, dy=0.0),
        )
    )
    assert "Tomato" in error.message and "'Locked'" in error.message
    assert (QPointF(mover.pos()), QPointF(bed.pos()), QPointF(plant.pos())) == before


def test_moving_a_group_that_holds_a_bed_refuses_a_locked_external_plant(
    ctx: OpContext,
) -> None:
    """The command walks into groups, so the preflight must too (#1174 review P0)."""
    from open_garden_planner.core.commands import GroupCommand
    from open_garden_planner.ui.canvas.items.group_item import GroupItem

    locked = Layer(name="Locked")
    ctx.scene.add_layer(locked)
    bed = rect(ctx, 100, 100, 400, 300, object_type=ObjectType.GARDEN_BED)
    other = rect(ctx, 1000, 1000)
    plant = CircleItem(
        200, 200, 20, object_type=ObjectType.PERENNIAL, name="Tomato", layer_id=locked.id
    )
    ctx.scene.addItem(plant)
    bed.add_child_id(plant.item_id)
    plant.parent_bed_id = bed.item_id
    ctx.command_manager.execute(GroupCommand(ctx.scene, [bed, other]))
    group = next(i for i in ctx.scene.items() if isinstance(i, GroupItem))
    ctx.scene.update_layer_lock(locked.id, True)
    plant_before = QPointF(plant.pos())

    refuses(
        ctx,
        "carries_locked",
        lambda: move_object(ctx, item_id=sid(group), dx=50.0, dy=0.0),
    )
    refuses(
        ctx,
        "carries_locked",
        lambda: move_objects(ctx, item_ids=[sid(group)], dx=50.0, dy=0.0),
    )
    assert plant.pos() == plant_before


def test_move_offsets_are_in_the_north_up_frame(ctx: OpContext) -> None:
    a, b = rect(ctx, 0, 100), rect(ctx, 300, 100)
    move_objects(ctx, item_ids=[sid(a), sid(b)], dx=0, dy=40)  # NORTH is +y
    assert scene_frame_rect(a).top() == pytest.approx(140)


def test_move_is_clamped_for_the_whole_set(ctx: OpContext) -> None:
    canvas = ctx.scene.canvas_rect
    edge = rect(ctx, 100, 100)
    free = rect(ctx, 400, 100)
    # The set may not leave the canvas: a big westward offset is trimmed for BOTH objects
    move_objects(ctx, item_ids=[sid(edge), sid(free)], dx=-10_000, dy=0)
    assert scene_frame_rect(edge).left() == pytest.approx(canvas.left())
    assert scene_frame_rect(free).left() - scene_frame_rect(edge).left() == pytest.approx(300)


def test_move_refusals(ctx: OpContext, window: GardenPlannerApp) -> None:
    a, b = rect(ctx, 100, 100), rect(ctx, 400, 100)
    ids = [sid(a), sid(b)]
    for bad in (math.nan, math.inf, True, "5"):
        refuses(ctx, "bad_offset", lambda bad=bad: move_objects(ctx, item_ids=ids, dx=bad, dy=0))
    refuses(ctx, "no_offset", lambda: move_objects(ctx, item_ids=ids, dx=0, dy=0))
    # at the edge: push everything west until clamped, then ask for more
    move_objects(ctx, item_ids=ids, dx=-10_000, dy=0)
    refuses(ctx, "at_edge", lambda: move_objects(ctx, item_ids=ids, dx=-50, dy=0))
    # a plant a bed carries has a constraint of its own: since #825 the bed moves and
    # the plant stays where its constraint holds it, as the arrow-key nudge leaves it
    bed, plant = _planted_bed(ctx)
    _link(window, bed, plant)
    _constrain(ctx, plant, rect(ctx, 700, 700))
    plant_before = QPointF(plant.pos())
    result = move_objects(ctx, item_ids=[sid(bed)], dx=10, dy=0)
    assert result["children_moved"] == 0 and plant.pos() == plant_before


# -------------------------------------------------------------------------- delete


def test_delete_keep_detaches_the_plants_and_undo_links_them_again(
    ctx: OpContext, window: GardenPlannerApp
) -> None:
    bed, plant = _planted_bed(ctx)
    _link(window, bed, plant)
    other = rect(ctx, 1000, 0)
    assert plant.parent_bed_id == bed.item_id
    before, start = plan(ctx), depth(ctx)

    result = delete_objects(ctx, item_ids=[sid(bed), sid(other)])  # default: keep

    assert result["action"] == "delete_objects" and result["deleted_count"] == 2
    assert bed.scene() is None and other.scene() is None
    assert plant.scene() is ctx.scene and plant.parent_bed_id is None
    ctx.command_manager.undo()
    assert plant.parent_bed_id == bed.item_id
    ctx.command_manager.redo()
    one_undo_restores(ctx, before, start)
    assert plant.parent_bed_id == bed.item_id


def test_delete_with_the_plants_takes_them_along_in_one_step(
    ctx: OpContext, window: GardenPlannerApp
) -> None:
    bed, plant = _planted_bed(ctx)
    _link(window, bed, plant)
    before, start = plan(ctx), depth(ctx)

    result = delete_objects(ctx, item_ids=[sid(bed)], contained_plants="delete")

    assert result["deleted_count"] == 2 and result["item_ids"] == [sid(bed)]
    assert bed.scene() is None and plant.scene() is None
    one_undo_restores(ctx, before, start)
    assert plant.scene() is ctx.scene and plant.parent_bed_id == bed.item_id


def test_delete_with_the_plants_refuses_a_locked_plant_and_keep_leaves_it(
    ctx: OpContext,
) -> None:
    bed, plant, _locked = _bed_with_locked_plant(ctx)

    refuses(
        ctx,
        "contains_locked",
        lambda: delete_objects(ctx, item_ids=[sid(bed)], contained_plants="delete"),
    )

    result = delete_objects(ctx, item_ids=[sid(bed)], contained_plants="keep")
    assert result["deleted_count"] == 1
    assert bed.scene() is None
    assert plant.scene() is ctx.scene and plant.parent_bed_id is None
    ctx.command_manager.undo()
    assert bed.scene() is ctx.scene and plant.parent_bed_id == bed.item_id


def test_delete_removes_constraints_in_the_same_step_and_undo_brings_them_back(
    ctx: OpContext,
) -> None:
    a, b, c = rect(ctx, 0, 0), rect(ctx, 400, 0), rect(ctx, 900, 0)
    _constrain(ctx, a, b)
    _constrain(ctx, b, c)
    before, start = plan(ctx), depth(ctx)

    result = delete_objects(ctx, item_ids=[sid(a), sid(b)])

    assert result["constraints_removed"] == 2
    assert not ctx.scene.constraint_graph.constraints
    one_undo_restores(ctx, before, start)
    assert len(ctx.scene.constraint_graph.constraints) == 2


def test_delete_puts_the_constraints_back_in_their_original_order(ctx: OpContext) -> None:
    """The graph finds an item's constraints through a set, whose order changes from run to
    run; the delete must still remove them so that its undo restores the graph exactly."""
    a, b = rect(ctx, 0, 0), rect(ctx, 400, 0)
    for _ in range(8):  # eight orders: chance alone would restore them once in 40320 runs
        _constrain(ctx, a, b)
    graph = ctx.scene.constraint_graph
    order = list(graph.constraints)
    delete_objects(ctx, item_ids=[sid(a)])
    assert not graph.constraints
    ctx.command_manager.undo()
    assert list(ctx.scene.constraint_graph.constraints) == order


def test_delete_refuses_an_unknown_answer(ctx: OpContext) -> None:
    a = rect(ctx, 0, 0)
    refuses(ctx, "bad_contained_plants", lambda: delete_objects(ctx, item_ids=[sid(a)],
                                                     contained_plants="maybe"))


def test_delete_refuses_a_journal_pin(ctx: OpContext) -> None:
    from open_garden_planner.ui.canvas.items.journal_pin_item import JournalPinItem

    pin = JournalPinItem(x=10.0, y=20.0, note_id=__import__("uuid").uuid4())
    ctx.scene.addItem(pin)
    refuses(ctx, "journal_pin", lambda: delete_objects(ctx, item_ids=[sid(pin)]))


def test_get_geometry_counts_a_fresh_groups_members_only(ctx: OpContext) -> None:
    """Dogfood F: right after grouping, child_count was one too many (a non-document
    child such as a selection handle counted); after undo and redo it was right."""
    from open_garden_planner.ui.operations.geometry import get_geometry

    a, b = rect(ctx, 0, 0), rect(ctx, 200, 0)
    group_id = group_objects(ctx, item_ids=[sid(a), sid(b)])["created_ids"][0]
    group = ctx.scene.find_item_by_id(__import__("uuid").UUID(group_id))
    group.setSelected(True)
    assert get_geometry(ctx, item_id=group_id)["child_count"] == 2
    ctx.command_manager.undo()
    ctx.command_manager.redo()
    assert get_geometry(ctx, item_id=group_id)["child_count"] == 2


def test_a_redone_ungroup_restores_the_first_stacking_order(ctx: OpContext) -> None:
    """Dogfood G: with members drawn on two layers, every redo of an ungroup alternated
    between two stacking orders. Redo must reproduce the first application exactly."""
    second = Layer(name="Second")
    ctx.scene.add_layer(second)
    first_layer = ctx.scene.active_layer
    a = rect(ctx, 0, 0, layer=first_layer)
    b = rect(ctx, 20, 20, layer=second)
    c = rect(ctx, 40, 40, layer=first_layer)
    group_id = group_objects(ctx, item_ids=[sid(a), sid(b), sid(c)])["created_ids"][0]
    ungroup_objects(ctx, group_ids=[group_id])

    def order() -> list[tuple[str, Any, float]]:
        return [(sid(i), getattr(i, "stack_order", None), i.zValue()) for i in (a, b, c)]

    first = order()
    for _ in range(3):
        ctx.command_manager.undo()
        ctx.command_manager.redo()
        assert order() == first


@pytest.mark.parametrize("locked", [False, True])
def test_a_constrained_refusal_names_the_tools_that_free_it(ctx: OpContext, locked: bool) -> None:
    """Dogfood I: the refusal said "remove them or edit the object in the app"; an agent
    can do it itself: unlock_object_position for a position lock, remove_constraints for
    a constraint the move cannot keep (a DISTANCE to a locked partner, #825)."""
    from open_garden_planner.ui.operations.constraints import lock_object_position

    a, b = rect(ctx, 0, 0), rect(ctx, 300, 0)
    if locked:
        lock_object_position(ctx, item_id=sid(a))
    else:
        ctx.scene.constraint_graph.add_constraint(
            AnchorRef(item_id=a.item_id, anchor_type=AnchorType.CENTER),
            AnchorRef(item_id=b.item_id, anchor_type=AnchorType.CENTER),
            # held as drawn: the centres' distance (the items' pos() are both 0, 0)
            b.sceneBoundingRect().center().x() - a.sceneBoundingRect().center().x())
        lock_object_position(ctx, item_id=sid(b))
    error = refuses(ctx, "fixed" if locked else "constraints_unsatisfiable",
                    lambda: move_objects(ctx, item_ids=[sid(a)], dx=10.0, dy=0.0))
    text = str(error)
    assert "in the app" not in text
    assert ("unlock_object_position" in text) is locked
    assert ("remove_constraints" in text) is not locked
