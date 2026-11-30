"""Members leaving a group stay owned by the scene (#1095).

PyQt6's ``QGraphicsItemGroup.removeFromGroup`` binding hands a member that
leaves a top-level group back to Python (``sipTransferBack``): the member stays
in the scene, but its C++ item lives only while some Python reference does.
Without the fix a loaded plan lost items through a plain user flow (group,
undo, any new action: the redo stack drops the only reference), and a caller
that runs a command and drops it (a script, the agent, a test) lost them too.
Every test here drops every command and local reference to the members,
forces ``gc.collect()``, and then finds the members again by their ids.
"""

from __future__ import annotations

import gc
import uuid
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QPointF

from open_garden_planner.core.commands import (
    DeleteItemsCommand,
    GroupCommand,
    MoveItemsCommand,
    UngroupCommand,
)
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items import GroupItem, RectangleItem

Centres = dict[uuid.UUID, tuple[float, float]]


def _add_rect(scene: CanvasScene, x: float, w: float = 100.0) -> uuid.UUID:
    item = RectangleItem(
        x, 0.0, w, 80.0,
        object_type=ObjectType.GENERIC_RECTANGLE,
        layer_id=scene.active_layer.id,
    )
    scene.addItem(item)
    return item.item_id


def _rects(scene: CanvasScene) -> dict[uuid.UUID, RectangleItem]:
    return {
        item.item_id: item for item in scene.items() if isinstance(item, RectangleItem)
    }


def _centres(scene: CanvasScene) -> Centres:
    out: Centres = {}
    for item_id, item in _rects(scene).items():
        centre = item.mapToScene(item.rect().center())
        out[item_id] = (round(centre.x(), 3), round(centre.y(), 3))
    return out


def _top_group(scene: CanvasScene) -> GroupItem:
    return next(
        item for item in scene.items()
        if isinstance(item, GroupItem) and item.parentItem() is None
    )


def _collect_and_check(scene: CanvasScene, expected: Centres) -> None:
    """Free every unreachable wrapper, then require every member back."""
    gc.collect()
    rects = _rects(scene)
    assert set(rects) == set(expected), "a former group member left the scene"
    assert _centres(scene) == expected
    for item in rects.values():
        # Python-owned means "deleted when the wrapper goes" (#1095).
        assert sip.ispyowned(item) is False
        assert type(item) is RectangleItem


def test_ungroup_execute_keeps_members_after_the_command_is_dropped(
    canvas: CanvasView,
) -> None:
    scene = canvas.scene()
    ids = [_add_rect(scene, 0.0), _add_rect(scene, 200.0)]
    GroupCommand(scene, list(_rects(scene).values())).execute()
    expected = _centres(scene)
    assert set(expected) == set(ids)

    cmd = UngroupCommand(scene, _top_group(scene))
    cmd.execute()
    del cmd
    _collect_and_check(scene, expected)


def test_group_undo_keeps_members_after_the_command_is_dropped(
    canvas: CanvasView,
) -> None:
    scene = canvas.scene()
    _add_rect(scene, 0.0)
    _add_rect(scene, 200.0)
    expected = _centres(scene)

    cmd = GroupCommand(scene, list(_rects(scene).values()))
    cmd.execute()
    cmd.undo()
    del cmd
    _collect_and_check(scene, expected)
    assert not any(isinstance(item, GroupItem) for item in scene.items())


def test_nested_ungroups_keep_every_member_after_the_commands_are_dropped(
    canvas: CanvasView,
) -> None:
    scene = canvas.scene()
    _add_rect(scene, 0.0)
    _add_rect(scene, 200.0)
    GroupCommand(scene, list(_rects(scene).values())).execute()
    _add_rect(scene, 600.0, w=80.0)
    peer = next(item for item in _rects(scene).values() if item.parentItem() is None)
    GroupCommand(scene, [_top_group(scene), peer]).execute()
    del peer
    expected = _centres(scene)
    assert len(expected) == 3

    cmd = UngroupCommand(scene, _top_group(scene))
    cmd.execute()
    del cmd
    _collect_and_check(scene, expected)
    inner = _top_group(scene)
    assert sip.ispyowned(inner) is False

    cmd = UngroupCommand(scene, inner)
    del inner
    cmd.execute()
    del cmd
    _collect_and_check(scene, expected)


def test_a_loaded_nested_group_keeps_its_peer_after_the_ungroup_is_dropped(
    canvas: CanvasView, tmp_path: Path,
) -> None:
    """The exact CI shape of #1095: a loaded outer group, ungrouped and dropped."""
    scene = canvas.scene()
    _add_rect(scene, 0.0)
    _add_rect(scene, 200.0)
    GroupCommand(scene, list(_rects(scene).values())).execute()
    _add_rect(scene, 600.0, w=80.0)
    peer = next(item for item in _rects(scene).values() if item.parentItem() is None)
    GroupCommand(scene, [_top_group(scene), peer]).execute()
    del peer

    target = tmp_path / "nested.ogp"
    ProjectManager().save(scene, target)
    loaded = CanvasScene(width_cm=5000, height_cm=3000)
    ProjectManager().load(loaded, target)
    expected = _centres(loaded)
    assert len(expected) == 3

    cmd = UngroupCommand(loaded, _top_group(loaded))
    cmd.execute()
    del cmd
    _collect_and_check(loaded, expected)


def test_user_flow_group_undo_then_a_new_action_keeps_a_loaded_plan(
    canvas: CanvasView, tmp_path: Path,
) -> None:
    """Group, undo, any new action: the redo stack drops the GroupCommand.

    Loaded items have no create command on the stack, so before #1095 the
    discarded GroupCommand held their only Python reference, and the next
    save wrote the plan without them.
    """
    source = CanvasScene(width_cm=5000, height_cm=3000)
    for x in (0.0, 200.0, 400.0):
        _add_rect(source, x)
    plan = tmp_path / "plan.ogp"
    ProjectManager().save(source, plan)
    del source

    scene = canvas.scene()
    ProjectManager().load(scene, plan)
    expected = _centres(scene)
    assert len(expected) == 3
    by_x = sorted(_rects(scene).values(), key=lambda item: item.sceneBoundingRect().x())
    scene.clearSelection()
    for item in by_x[:2]:
        item.setSelected(True)
    canvas.group_selected()
    assert any(isinstance(item, GroupItem) for item in scene.items())
    manager = canvas.command_manager
    manager.undo()
    assert manager.can_redo
    third = by_x[2]
    manager.execute(MoveItemsCommand([third], QPointF(10.0, 0.0)))
    assert not manager.can_redo
    x, y = expected[third.item_id]
    expected[third.item_id] = (x + 10.0, y)
    del by_x, item, third
    _collect_and_check(scene, expected)

    saved = tmp_path / "saved.ogp"
    ProjectManager().save(scene, saved)
    reopened = CanvasScene(width_cm=5000, height_cm=3000)
    ProjectManager().load(reopened, saved)
    assert _centres(reopened) == expected


def _ungrouped_pair(scene: CanvasScene) -> tuple[RectangleItem, RectangleItem]:
    """Group two rectangles and ungroup them, dropping both commands."""
    _add_rect(scene, 0.0)
    _add_rect(scene, 200.0)
    GroupCommand(scene, list(_rects(scene).values())).execute()
    UngroupCommand(scene, _top_group(scene)).execute()
    gc.collect()
    first, second = sorted(
        _rects(scene).values(), key=lambda item: item.sceneBoundingRect().x()
    )
    assert sip.ispyowned(first) is False
    assert sip.ispyowned(second) is False
    return first, second


def test_delete_undo_then_close_while_a_command_holds_a_released_member(
    canvas: CanvasView,
) -> None:
    """Ungroup, Delete a member, Undo Delete, then close the plan.

    The undone DeleteItemsCommand still holds the member when the plan is
    closed. The scene owns it again at that point, so ``clear()`` deletes the
    C++ item once and the command's wrapper only reports it deleted: no crash
    and no second delete when the command and the wrapper are then dropped.
    """
    scene = canvas.scene()
    member, other = _ungrouped_pair(scene)

    delete = DeleteItemsCommand(scene, [member])
    delete.execute()
    gc.collect()
    assert member.scene() is None
    assert sip.ispyowned(member) is True  # held by the command, as it must be
    assert sip.isdeleted(member) is False
    assert other.scene() is scene

    delete.undo()
    gc.collect()
    assert member.scene() is scene
    assert sip.ispyowned(member) is False
    assert sip.isdeleted(member) is False

    scene.clear()
    assert sip.isdeleted(member) is True
    assert sip.isdeleted(other) is True
    assert not _rects(scene)
    del delete, member, other
    gc.collect()
    assert not _rects(scene)


def test_close_while_the_delete_command_holds_a_removed_member(
    canvas: CanvasView,
) -> None:
    """The same sequence with the member still deleted when the plan closes.

    Out of the scene, the member is Python-owned and held by the command, so
    ``clear()`` must leave it alive; it goes when the command is dropped.
    """
    scene = canvas.scene()
    member, other = _ungrouped_pair(scene)

    delete = DeleteItemsCommand(scene, [member])
    delete.execute()
    assert member.scene() is None
    assert sip.ispyowned(member) is True

    scene.clear()
    assert sip.isdeleted(other) is True
    assert sip.isdeleted(member) is False
    assert sip.ispyowned(member) is True
    assert member.scene() is None
    del delete, other
    gc.collect()
    assert sip.isdeleted(member) is False
    del member
    gc.collect()
    assert not _rects(scene)
