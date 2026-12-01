"""Undoable commands for the plan's own settings (#833, ADR-084).

The garden location, the canvas size, the ruler guides and the background images were
direct setters before: no undo step, and the canvas size and the guides never marked the
plan as changed. Each is now one command. ``CommandManager`` marks the document dirty on
every execute, undo and redo (``stack_changed``), so a command needs no ``mark_dirty``.

None of these commands moves or reclassifies a garden object, so none needs the O(items)
restack scans (``changes_ground_band`` and ``changes_containment`` are False).
"""

from __future__ import annotations

import copy
from typing import Any

from PyQt6.QtCore import QCoreApplication

from open_garden_planner.core.commands import Command


class _SettingsCommand(Command):
    """A command that touches no garden object."""

    changes_ground_band = False
    changes_containment = False


class SetLocationCommand(_SettingsCommand):
    """Set or clear the garden location: ONE undo step.

    The old location is read at construction; both states go through
    ``ProjectManager.set_location``, so the sun, the calendar and the tasks hear
    ``location_changed`` on execute and on undo alike.
    """

    def __init__(self, project_manager: Any, location: dict[str, Any] | None) -> None:
        self._pm = project_manager
        self._old: dict[str, Any] | None = copy.deepcopy(project_manager.location)
        self._new: dict[str, Any] | None = copy.deepcopy(location)

    @property
    def description(self) -> str:
        if self._new is None:
            return QCoreApplication.translate("Commands", "Clear garden location")
        return QCoreApplication.translate("Commands", "Set garden location")

    def execute(self) -> None:
        self._pm.set_location(copy.deepcopy(self._new))

    def undo(self) -> None:
        self._pm.set_location(copy.deepcopy(self._old))


class ResizeCanvasCommand(_SettingsCommand):
    """Resize the canvas: ONE undo step. Objects are not moved."""

    def __init__(self, scene: Any, width_cm: float, height_cm: float) -> None:
        self._scene = scene
        self._old = (scene.width_cm, scene.height_cm)
        self._new = (float(width_cm), float(height_cm))

    @property
    def old_size(self) -> tuple[float, float]:
        """The canvas size before this command, ``(width_cm, height_cm)``."""
        return self._old

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Resize canvas")

    def execute(self) -> None:
        self._scene.resize_canvas(*self._new)

    def undo(self) -> None:
        self._scene.resize_canvas(*self._old)


class SetGuidesCommand(_SettingsCommand):
    """Replace every ruler guide: ONE undo step, however many guides change.

    ``guides`` are ``(is_horizontal, position)`` pairs in the scene frame (a horizontal
    guide's position is a y value). The scene gets fresh ``GuideLine`` objects on each
    execute and undo, so no live gesture object is ever shared with the stack.
    """

    def __init__(self, scene: Any, guides: list[tuple[bool, float]]) -> None:
        self._scene = scene
        self._old = [(g.is_horizontal, g.position) for g in scene.guide_lines]
        self._new = list(guides)

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Change guides")

    def _apply(self, guides: list[tuple[bool, float]]) -> None:
        from open_garden_planner.ui.canvas.canvas_scene import GuideLine

        self._scene.set_guide_lines([GuideLine(h, p) for h, p in guides])
        self._scene.update()

    def execute(self) -> None:
        self._apply(self._new)

    def undo(self) -> None:
        self._apply(self._old)


class AddBackgroundImageCommand(_SettingsCommand):
    """Put a background image on the canvas: ONE undo step.

    The item is built (and placed) by the caller; undo takes the SAME object out again,
    so redo brings back exactly the image that was removed, with its pixmap, position,
    opacity, lock and scale.
    """

    def __init__(self, scene: Any, item: Any) -> None:
        self._scene = scene
        self._item = item

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Import background image")

    def execute(self) -> None:
        if self._item.scene() is None:
            self._scene.addItem(self._item)

    def undo(self) -> None:
        if self._item.scene() is not None:
            self._scene.removeItem(self._item)


class RemoveBackgroundImageCommand(_SettingsCommand):
    """Take a background image off the canvas: ONE undo step; undo puts it back."""

    def __init__(self, scene: Any, item: Any) -> None:
        self._scene = scene
        self._item = item

    @property
    def description(self) -> str:
        return QCoreApplication.translate("Commands", "Remove background image")

    def execute(self) -> None:
        if self._item.scene() is not None:
            self._scene.removeItem(self._item)

    def undo(self) -> None:
        if self._item.scene() is None:
            self._scene.addItem(self._item)


class SetBackgroundImageStateCommand(_SettingsCommand):
    """Change a background image's opacity, lock and/or scale: ONE undo step.

    The three values are the image's saved state (``opacity``, ``locked``,
    ``scale_factor``); the old ones are read at construction.
    """

    def __init__(
        self,
        item: Any,
        *,
        opacity: float | None = None,
        locked: bool | None = None,
        scale_factor: float | None = None,
        description: str | None = None,
    ) -> None:
        self._item = item
        self._old = (item.opacity, item.locked, item.scale_factor)
        self._new = (
            self._old[0] if opacity is None else float(opacity),
            self._old[1] if locked is None else bool(locked),
            self._old[2] if scale_factor is None else float(scale_factor),
        )
        self._text = description

    @property
    def description(self) -> str:
        return self._text or QCoreApplication.translate("Commands", "Change background image")

    def execute(self) -> None:
        self._item.apply_state(*self._new)

    def undo(self) -> None:
        self._item.apply_state(*self._old)
