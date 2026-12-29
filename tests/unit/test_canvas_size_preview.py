"""Display-only canvas size preview on the scene (#1315).

The live preview while a canvas-size dialog is open must change only what the
canvas paints; the committed plan, undo stack, dirty flag, autosave/recovery and
Agent API snapshot keep the committed size until the user accepts.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QImage, QPainter, QPixmap

from open_garden_planner.core.commands import CommandManager
from open_garden_planner.core.plan_setup_commands import ResizeCanvasCommand
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items import BackgroundImageItem


def _painted_background(scene: CanvasScene, rect: QRectF) -> QImage:
    image = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_RGB32)
    image.fill(0xFFFFFFFF)
    painter = QPainter(image)
    try:
        scene.drawBackground(painter, rect)
    finally:
        painter.end()
    return image


def test_preview_changes_display_paint_only_and_clear_restores(qtbot: Any) -> None:
    scene = CanvasScene(width_cm=1000.0, height_cm=800.0)
    manager = CommandManager()
    scene.set_command_manager(manager)
    pm = ProjectManager()
    manager.stack_changed.connect(pm.mark_dirty)
    manager.execute(ResizeCanvasCommand(scene, 1200.0, 900.0))
    pm.mark_clean()

    depth = manager.undo_depth
    undo_description = manager.undo_description
    committed_rect = QRectF(scene.canvas_rect)
    scene_rect = QRectF(scene.sceneRect())
    plan_revision = scene.plan_revision
    paint_revision = scene.paint_revision
    plan_events: list[int] = []
    scene.plan_changed.connect(plan_events.append)
    stack_events: list[bool] = []
    manager.stack_changed.connect(lambda: stack_events.append(True))
    snapshot_canvas = dict(pm.snapshot_dict(scene)["canvas"])
    recovery_canvas = dict(pm.recovery_dict(scene)["canvas"])

    scene.preview_canvas_size(2000.0, 1500.0)

    assert scene.display_canvas_rect() == QRectF(0.0, 0.0, 2000.0, 1500.0)
    assert scene.paint_revision > paint_revision
    assert plan_events == []
    assert scene.width_cm == 1200.0
    assert scene.height_cm == 900.0
    assert scene.canvas_rect == committed_rect
    assert scene.sceneRect() == scene_rect
    assert scene.plan_revision == plan_revision
    assert manager.undo_depth == depth
    assert manager.undo_description == undo_description
    assert stack_events == []
    assert not pm.is_dirty
    assert pm.snapshot_dict(scene)["canvas"] == snapshot_canvas
    assert pm.recovery_dict(scene)["canvas"] == recovery_canvas
    assert snapshot_canvas == {"width": 1200.0, "height": 900.0}

    scene.clear_canvas_preview()

    assert scene.display_canvas_rect() == committed_rect
    assert scene.width_cm == 1200.0
    assert scene.height_cm == 900.0
    assert scene.plan_revision == plan_revision
    assert plan_events == []
    assert not pm.is_dirty

    manager.undo()
    assert (scene.width_cm, scene.height_cm) == (1000.0, 800.0)
    manager.redo()
    assert (scene.width_cm, scene.height_cm) == (1200.0, 900.0)


def test_preview_changes_background_paint_and_clear_restores(qtbot: Any) -> None:
    scene = CanvasScene(width_cm=1000.0, height_cm=800.0)
    rect = QRectF(0.0, 0.0, 1400.0, 900.0)
    point = (1200, 100)  # inside the preview sheet, outside the committed canvas

    before = _painted_background(scene, rect)
    scene.preview_canvas_size(1400.0, 900.0)
    during = _painted_background(scene, rect)
    scene.clear_canvas_preview()
    after = _painted_background(scene, rect)

    assert before.pixelColor(*point) != scene.CANVAS_COLOR
    assert during.pixelColor(*point) == scene.CANVAS_COLOR
    assert after.pixelColor(*point) == before.pixelColor(*point)


def test_preview_ignores_invalid_sizes(qtbot: Any) -> None:
    scene = CanvasScene(width_cm=1000.0, height_cm=800.0)
    committed = scene.canvas_rect
    revision = scene.plan_revision

    for width, height in (
        (0.0, 900.0),
        (49.9, 900.0),
        (900.0, 100_000.1),
        (float("nan"), 900.0),
        (900.0, float("inf")),
        ("bad", 900.0),
    ):
        scene.preview_canvas_size(width, height)  # type: ignore[arg-type]
        assert scene.display_canvas_rect() == committed

    assert scene.width_cm == 1000.0
    assert scene.height_cm == 800.0
    assert scene.plan_revision == revision


def test_preview_clips_background_image_shape_to_display_rect(
    qtbot: Any, tmp_path: Path
) -> None:
    pixmap = QPixmap(100, 100)
    pixmap.fill()
    image_path = tmp_path / "background.png"
    assert pixmap.save(str(image_path))
    scene = CanvasScene(width_cm=1000.0, height_cm=800.0)
    item = BackgroundImageItem(str(image_path))
    scene.addItem(item)

    before = item.mapToScene(item.shape()).boundingRect()
    scene.preview_canvas_size(1500.0, 700.0)
    during = item.mapToScene(item.shape()).boundingRect()
    scene.clear_canvas_preview()
    after = item.mapToScene(item.shape()).boundingRect()

    assert (before.width(), before.height()) == pytest.approx((1000.0, 800.0))
    assert (during.width(), during.height()) == pytest.approx((1500.0, 700.0))
    assert (after.width(), after.height()) == pytest.approx((1000.0, 800.0))
