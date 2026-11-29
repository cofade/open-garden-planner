"""Members leaving a group stay owned by the scene (#1095).

PyQt6 marks ``QGraphicsItemGroup.removeFromGroup`` ``/TransferBack/``: a member
that leaves a group for the top level of the scene becomes owned by Python,
and its C++ item lives only while some Python reference does. In the app the
executed command on the undo stack holds that reference; a caller that runs a
command and drops it (a script, the agent, a test) loses the member at the
next cyclic garbage collection. Every test here drops the command and every
local reference to the members, forces ``gc.collect()``, and then finds the
members again by their ids.
"""

from __future__ import annotations

import gc
import uuid
from pathlib import Path

from PyQt6 import sip

from open_garden_planner.core.commands import GroupCommand, UngroupCommand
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
