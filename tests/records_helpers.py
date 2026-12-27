"""Shared set-up for the garden-records operation tests (#820).

A real ``ProjectManager``, ``CanvasScene`` and ``CanvasView`` behind an ``OpContext``,
without the whole main window: the refresh targets (Tasks tab, planting calendar) are
stand-ins that count their calls.
"""

from __future__ import annotations

import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.project import ProjectManager
from open_garden_planner.services.soil_service import SoilService
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items.circle_item import CircleItem
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from open_garden_planner.ui.operations.context import OpContext

PLAN_DATE = datetime.date(2026, 6, 15)


class Refreshes:
    """A stand-in for the planting calendar and the Tasks tab: it counts refreshes."""

    def __init__(self) -> None:
        self.calendar = 0
        self.tasks = 0

    def refresh_plan_data(self) -> None:
        self.calendar += 1

    def schedule_refresh(self) -> None:
        self.tasks += 1


def make_context(qtbot: Any) -> OpContext:
    """A context over a fresh scene and an empty project (no file, so no photos yet)."""
    scene = CanvasScene()
    view = CanvasView(scene=scene)
    qtbot.addWidget(view)
    project = ProjectManager()
    refreshes = Refreshes()
    source = SimpleNamespace(
        canvas_scene=scene,
        canvas_view=view,
        _project_manager=project,
        _soil_service=SoilService(project),
        _sim_clock=SimpleNamespace(plan_date=PLAN_DATE),
        calendar_view=refreshes,
        tasks_view=refreshes,
    )
    ctx = OpContext(source)
    ctx.refreshes = refreshes  # type: ignore[attr-defined]
    return ctx


def add_bed(ctx: OpContext, object_type: ObjectType = ObjectType.RAISED_BED,
            x: float = 0.0, y: float = 0.0) -> str:
    """A bed (or any rectangle of ``object_type``) on the scene; returns its id."""
    item = RectangleItem(x, y, 200, 100)
    item.object_type = object_type
    ctx.scene.addItem(item)
    return str(item.item_id)


def add_plant(ctx: OpContext, species: dict[str, Any] | None = None,
              object_type: ObjectType = ObjectType.PERENNIAL) -> str:
    """A plant (a circle of ``object_type``) on the scene; returns its id."""
    item = CircleItem(400, 400, 20)
    item.object_type = object_type
    if species is not None:
        item.metadata["plant_species"] = dict(species)
    ctx.scene.addItem(item)
    return str(item.item_id)


def save_plan(ctx: OpContext, folder: Path) -> Path:
    """Give the project a file (a photo is copied next to it); returns the folder."""
    ctx.project_manager._current_file = folder / "plan.ogp"
    return folder


def write_image(path: Path) -> Path:
    """A tiny real PNG at ``path``."""
    from PyQt6.QtGui import QColor, QImage

    image = QImage(4, 4, QImage.Format.Format_RGB32)
    image.fill(QColor("green"))
    assert image.save(str(path))
    return path
