"""Guard against Python-owned scene items before save (#1100, follow-up of #1095)."""

from __future__ import annotations

import gc
import logging
from pathlib import Path

import pytest
from PyQt6 import sip

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.project import ProjectManager, audit_scene_ownership
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items import GroupItem, RectangleItem


def test_clean_scene_passes_ownership_audit(qtbot: object) -> None:
    scene = CanvasScene(1000, 800)
    rect = RectangleItem(10, 10, 100, 100, object_type=ObjectType.GARDEN_BED)
    scene.addItem(rect)
    a = RectangleItem(200, 10, 80, 80, object_type=ObjectType.GARDEN_BED)
    b = RectangleItem(300, 10, 80, 80, object_type=ObjectType.GARDEN_BED)
    scene.addItem(a)
    scene.addItem(b)
    group = GroupItem()
    scene.addItem(group)
    group.addToGroup(a)
    group.addToGroup(b)

    assert audit_scene_ownership(scene, strict=True) == []


def test_python_owned_scene_item_fails_loudly_in_strict_mode_and_on_save(
    qtbot: object, tmp_path: Path
) -> None:
    scene = CanvasScene(1000, 800)
    rect = RectangleItem(10, 10, 100, 100, object_type=ObjectType.GARDEN_BED)
    scene.addItem(rect)
    sip.transferback(rect)
    assert sip.ispyowned(rect)

    with pytest.raises(RuntimeError, match="Python-owned document item"):
        audit_scene_ownership(scene, strict=True)

    pm = ProjectManager()
    with pytest.raises(RuntimeError, match="Python-owned document item"):
        pm.save(scene, tmp_path / "plan.ogp")

    # Restore ownership so Qt teardown is clean.
    sip.transferto(rect, scene)


def test_release_mode_logs_repairs_ownership_and_preserves_item_across_gc(
    qtbot: object, caplog: pytest.LogCaptureFixture
) -> None:
    scene = CanvasScene(1000, 800)
    rect = RectangleItem(10, 10, 100, 100, object_type=ObjectType.GARDEN_BED)
    scene.addItem(rect)
    sip.transferback(rect)
    assert sip.ispyowned(rect)

    with caplog.at_level(logging.ERROR):
        repaired = audit_scene_ownership(scene, strict=False)

    assert repaired == [rect]
    assert not sip.ispyowned(rect)
    assert "Repaired Python-owned scene document item" in caplog.text

    # Drop the Python reference and force GC: C++ scene owns the item now.
    del rect, repaired
    gc.collect()
    assert len([i for i in scene.items() if hasattr(i, "item_id")]) == 1


def test_python_owned_group_child_is_caught_and_repaired(qtbot: object) -> None:
    scene = CanvasScene(1000, 800)
    child = RectangleItem(10, 10, 80, 80, object_type=ObjectType.GARDEN_BED)
    scene.addItem(child)
    group = GroupItem()
    scene.addItem(group)
    group.addToGroup(child)
    sip.transferback(child)
    assert sip.ispyowned(child)

    with pytest.raises(RuntimeError, match="Python-owned document item"):
        audit_scene_ownership(scene, strict=True)

    repaired = audit_scene_ownership(scene, strict=False)
    assert repaired == [child]
    assert not sip.ispyowned(child)


def test_read_only_snapshot_does_not_mutate_sip_ownership(
    qtbot: object, caplog: pytest.LogCaptureFixture
) -> None:
    """#1100 review: read-only snapshots (repair=False) log but never transfer SIP ownership."""
    scene = CanvasScene(1000, 800)
    rect = RectangleItem(10, 10, 100, 100, object_type=ObjectType.GARDEN_BED)
    scene.addItem(rect)
    sip.transferback(rect)
    assert sip.ispyowned(rect)

    with caplog.at_level(logging.ERROR):
        found = audit_scene_ownership(scene, strict=False, repair=False)

    assert found == [rect]
    assert sip.ispyowned(rect)
    assert "read-only snapshot" in caplog.text

    # Restore ownership so Qt teardown is clean.
    sip.transferto(rect, scene)
