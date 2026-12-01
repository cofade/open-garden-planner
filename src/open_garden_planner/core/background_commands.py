"""The one undo step of loading a satellite background (#834, ADR-084).

File > Load Satellite Background and the agent's ``load_satellite_background`` replace
every background image of the plan with the fetched picture and resize the canvas to
the picture's size. Before #834 none of that was undoable. This command does all three
as one step and puts all three back on undo: the old images (the same objects, so their
position, opacity, lock state and scale come back exactly) and the old canvas size.

It is self-contained rather than a ``CompoundCommand`` of a delete, a create and a
canvas resize: the background-image and canvas-size commands are #833's to define, and
a background image is not a garden object, so the bed-membership bookkeeping of
``CreateItemCommand`` / ``DeleteItemsCommand`` does not apply to it.
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QCoreApplication

from open_garden_planner.core.commands import Command


class LoadSatelliteBackgroundCommand(Command):
    """Replace the background images with ``new_image`` and resize the canvas.

    Args:
        scene: The plan's ``CanvasScene`` (``resize_canvas``, ``width_cm``, ``height_cm``).
        old_images: The background images to remove (possibly none).
        new_image: The image to add, already positioned for the new canvas.
        new_size: The canvas size, in centimetres, the image needs.
    """

    def __init__(
        self,
        scene: Any,
        old_images: list[Any],
        new_image: Any,
        new_size: tuple[float, float],
    ) -> None:
        self._scene = scene
        self._old_images = list(old_images)
        self._new_image = new_image
        # Read when the command is built, which is right before it runs.
        self._old_size = (float(scene.width_cm), float(scene.height_cm))
        self._new_size = (float(new_size[0]), float(new_size[1]))

    @property
    def description(self) -> str:
        """The undo history's label."""
        return QCoreApplication.translate("Commands", "Load satellite background")

    def execute(self) -> None:
        """Remove the old images, add the new one, resize the canvas."""
        for image in self._old_images:
            if image.scene() is not None:
                self._scene.removeItem(image)
        if self._new_image.scene() is None:
            self._scene.addItem(self._new_image)
        self._scene.resize_canvas(*self._new_size)

    def undo(self) -> None:
        """Remove the new image, put the old ones back, restore the canvas size."""
        if self._new_image.scene() is not None:
            self._scene.removeItem(self._new_image)
        for image in self._old_images:
            if image.scene() is None:
                self._scene.addItem(image)
        self._scene.resize_canvas(*self._old_size)
