"""The dialog-free half of reference points (#666, ADR-080; #826 group A).

What a point's place and edit need besides the dialog: its editable properties, which
shapes may own it, which layer a new one lands on, and the editor's one undoable step.
The operations ``create_reference_point`` and ``edit_reference_point``
(``ui/operations/geometry.py``) and the dialog's module (``ui/reference_points.py``) both
use it; it opens no window.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from uuid import UUID

from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QColor, QPen
from PyQt6.QtWidgets import QGraphicsItem

from open_garden_planner.core import reference_points as ref
from open_garden_planner.core.constraints import ConstraintType
from open_garden_planner.core.snap.geometry import item_edges
from open_garden_planner.ui.canvas.items import PolygonItem, RectangleItem
from open_garden_planner.ui.object_property_apply import reference_point_command

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.items.reference_point_item import ReferencePointItem


@dataclass(frozen=True)
class PointProperties:
    """The editable appearance and binding of one reference point."""

    name: str
    parent_id: UUID | None = None
    on_contour: bool = False
    size_mode: str = ref.SIZE_MODE_PLAN
    size: float = ref.DEFAULT_SIZE_CM
    color: str = ref.DEFAULT_COLOR
    stroke_width: float = ref.DEFAULT_STROKE_WIDTH

    @classmethod
    def from_item(cls, item: ReferencePointItem) -> PointProperties:
        metadata = item.metadata
        return cls(
            name=item.name,
            parent_id=ref.parent_id(metadata),
            on_contour=ref.on_contour(metadata),
            size_mode=ref.size_mode(metadata),
            size=ref.size_value(metadata),
            color=ref.color(metadata),
            stroke_width=ref.stroke_width(metadata),
        )

    def to_metadata(self) -> dict[str, Any]:
        return ref.build_metadata(
            parent=self.parent_id,
            on_contour_value=self.on_contour,
            mode=self.size_mode,
            size=self.size,
            colour=self.color,
            stroke=self.stroke_width,
        )


#: The metadata keys a reference point's editor writes.
POINT_KEYS = (
    ref.MARKER,
    ref.PARENT_ID,
    ref.ON_CONTOUR,
    ref.SIZE_MODE,
    ref.SIZE,
    ref.COLOR,
    ref.STROKE_WIDTH,
)


def stored_point_keys(item: ReferencePointItem) -> dict[str, Any]:
    """The editor's keys exactly as the item stores them (absent keys left out)."""
    return {key: item.metadata[key] for key in POINT_KEYS if key in item.metadata}


def contour_parents(scene: Any, item: Any | None) -> list[Any]:
    """Top-level shapes with a straight outline that may own a point."""
    candidates: list[Any] = []
    for candidate in scene.items():
        if candidate is item or not candidate.isVisible():
            continue
        if candidate.parentItem() is not None:
            continue
        if not isinstance(candidate, (RectangleItem, PolygonItem)):
            continue
        if not (candidate.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsSelectable):
            continue
        if next(iter(item_edges(candidate)), None) is None:
            continue
        candidates.append(candidate)
    return sorted(
        candidates,
        key=lambda candidate: (getattr(candidate, "name", ""), str(getattr(candidate, "item_id", ""))),
    )


def usable_layer(scene: Any, parent: QGraphicsItem | None) -> Any | None:
    """The layer a new point lands on: its parent's, else the active one, else the top
    visible unlocked one; ``None`` when every layer is locked or hidden."""
    if parent is not None:
        layer_id = getattr(parent, "layer_id", None)
        if isinstance(layer_id, UUID):
            parent_layer = scene.get_layer_by_id(layer_id)
            if parent_layer is not None and not parent_layer.locked and parent_layer.visible:
                return parent_layer
    active = scene.active_layer
    if active is not None and not active.locked and active.visible:
        return active
    return next(
        (
            layer
            for layer in sorted(scene.layers, key=lambda item: -item.z_order)
            if not layer.locked and layer.visible
        ),
        None,
    )


def has_geometric_constraint(item: Any) -> bool:
    """The point takes part in a constraint other than the position lock (FIXED)."""
    scene = item.scene()
    graph = getattr(scene, "constraint_graph", None)
    return graph is not None and any(
        constraint.constraint_type != ConstraintType.FIXED
        for constraint in graph.get_item_constraints(item.item_id)
    )


def apply_properties(item: ReferencePointItem, value: tuple[Any, ...]) -> None:
    """Apply ``(options, position)``; an undo's value carries a third part, the keys
    as they were stored, so a point with default keys left out gets them left out
    again instead of written (#816: one undo restores the saved item exactly)."""
    options, position = value[0], value[1]
    item.name = options.name
    for key in POINT_KEYS:
        item.metadata.pop(key, None)
    item.metadata.update(value[2] if len(value) > 2 else options.to_metadata())
    item.setFlag(
        QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations,
        options.size_mode == ref.SIZE_MODE_SCREEN,
    )
    item.set_radius_centered(options.size / 2.0)
    item.stroke_color = QColor(options.color)
    item.stroke_width = options.stroke_width
    pen = QPen(item.pen())
    pen.setColor(QColor(options.color))
    pen.setWidthF(options.stroke_width)
    item.setPen(pen)
    parent_item = item.parentItem()
    item.set_pos_exact(
        parent_item.mapFromScene(position) if parent_item is not None else position
    )
    item.prepareGeometryChange()
    item.update()


def point_edit_command(
    item: ReferencePointItem, options: PointProperties, new_position: QPointF
) -> Any | None:
    """The editor's one step: appearance, binding and position; ``None`` if unchanged.

    The undo restores the editor's keys as they were STORED (a minimal record keeps
    its defaults absent), not as ``PointProperties`` would write them.
    """
    old_position = item.scenePos()   # pos() is the point's one anchor (ADR-080)
    previous = PointProperties.from_item(item)
    if (previous, old_position) == (options, new_position):
        return None
    old = (previous, old_position, stored_point_keys(item))
    return reference_point_command(item, old, (options, new_position), apply_properties)
