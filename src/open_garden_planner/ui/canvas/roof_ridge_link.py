"""The linked ``ROOF_RIDGE`` of a ridge-bearing building — one construction and
lookup path.

A ridge-bearing building's ridge is derived geometry: ``core.roof_ridge`` computes
its two endpoints from the outline, and the ridge and its owner name each other in
``metadata`` (``owner_polygon_id`` / ``ridge_item_id``). A HOUSE has had one since
the start; since #768 a GREENHOUSE is a first-class parametric building with the
same ridge, so every path here asks the one predicate
(``core.object_types.is_ridge_bearing_type``) instead of naming HOUSE. The polygon
tool creates the ridge on draw and a type change into a ridge-bearing type does
too, through this module, so both callers produce the identical ridge rather than
a second construction path (the "one canonical path" discipline, §8.19 / ADR-046).

A greenhouse's ridge is anodised aluminium (``GREENHOUSE_RIDGE_COLOUR``), not a
house's dark-brown timber cap; the finish is applied here when the ridge is built
and re-applied when the owner changes type. Ridge metadata is additive: a ridge
without ``ridge_finish`` is a house's brown one, so old plans load unchanged.
"""

from __future__ import annotations

import math
import uuid
from typing import Any, Final

from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QColor, QPolygonF
from PyQt6.QtWidgets import QGraphicsItem

from open_garden_planner.core.commands import (
    Command,
    _capture_and_remove_constraints,
    _restore_constraints,
)
from open_garden_planner.core.greenhouse import (
    RIDGE_ALUMINIUM_HEX,
    RIDGE_ALUMINIUM_SHADOW_HEX,
)
from open_garden_planner.core.object_types import ObjectType, is_ridge_bearing_type
from open_garden_planner.core.roof_ridge import (
    compute_roof_ridge_endpoints,
    intersect_line_polygon,
)
from open_garden_planner.core.roof_style import (
    FLAT,
    HIP,
    ROOF_STYLE_KINDS,
    SHED,
    effective_roof_style,
)
from open_garden_planner.core.scene3d.builders.roofs import bounding_box_ridge

#: ``metadata`` key saying which finish a ridge wears. Absent: a house's brown.
RIDGE_FINISH_KEY: Final = "ridge_finish"
#: A greenhouse's anodised aluminium ridge (#768): body and shadow tone.
GREENHOUSE_RIDGE_COLOUR: Final = QColor(RIDGE_ALUMINIUM_HEX)
GREENHOUSE_RIDGE_SHADOW: Final = QColor(RIDGE_ALUMINIUM_SHADOW_HEX)


def outline_polygon(item: QGraphicsItem) -> QPolygonF | None:
    """A ridge-capable item's LOCAL outline as a closed polygon.

    ``PolygonItem`` states one directly; a rectangular shape is converted from
    its ``rect()`` (the four corners in the item's own frame). Anything else has
    no outline a ridge can be derived from and returns ``None``.
    """
    polygon = getattr(item, "polygon", None)
    if callable(polygon):
        poly = polygon()
        return QPolygonF(poly) if poly is not None and poly.count() >= 3 else None
    rect = getattr(item, "rect", None)
    if callable(rect):
        box = rect()
        if box.width() <= 0.0 or box.height() <= 0.0:
            return None
        return QPolygonF(
            [box.topLeft(), box.topRight(), box.bottomRight(), box.bottomLeft()]
        )
    return None


def is_owned_ridge(item: QGraphicsItem, candidate: QGraphicsItem | None) -> bool:
    """Whether *candidate* is a ``ROOF_RIDGE`` owned by *item*.

    The reverse ``owner_polygon_id`` is the ownership proof, so a copied or
    stale ``ridge_item_id`` never lets one house adopt another's ridge. A
    MISSING reverse link is tolerated: older and hand-authored plans predate
    it. This is the one predicate every ridge consumer uses (2D lookup, the 3D
    snapshot, the sun/shadow caster), so the rule cannot drift between them.
    """
    from open_garden_planner.ui.canvas.items import PolylineItem

    if not (
        isinstance(candidate, PolylineItem)
        and getattr(candidate, "object_type", None) == ObjectType.ROOF_RIDGE
    ):
        return False
    ridge_meta = getattr(candidate, "metadata", None)
    owner = ridge_meta.get("owner_polygon_id") if isinstance(ridge_meta, dict) else None
    return not owner or str(owner) == str(getattr(item, "item_id", ""))


def linked_ridge(item: QGraphicsItem) -> QGraphicsItem | None:
    """The live ``ROOF_RIDGE`` this item names, if it still exists and is one."""
    metadata = getattr(item, "metadata", None)
    if not isinstance(metadata, dict):
        return None
    ridge_id = metadata.get("ridge_item_id")
    if not ridge_id:
        return None
    scene = item.scene()
    if scene is None:
        return None
    try:
        wanted = uuid.UUID(str(ridge_id))
    except (TypeError, ValueError):
        return None
    finder = getattr(scene, "find_item_by_id", None)
    if callable(finder):
        ridge = finder(wanted)
    else:
        # A plain QGraphicsScene (unit tests, isolated probes) has no index;
        # the canonical lookup still has to work there.
        ridge = next(
            (i for i in scene.items() if getattr(i, "item_id", None) == wanted),
            None,
        )
    return ridge if is_owned_ridge(item, ridge) else None


def ridge_owner(ridge: QGraphicsItem) -> QGraphicsItem | None:
    """The building that owns *ridge* (reverse ``owner_polygon_id`` metadata lookup).

    Also resolves a ridge whose owner is named only by the forward ``ridge_item_id``
    link (legacy plans), through ``PolylineItem._find_owner_polygon``.
    """
    find = getattr(ridge, "_find_owner_polygon", None)
    return find() if callable(find) else None


def invalidate_ridge_owner(owner: QGraphicsItem | None) -> None:
    """Repaint the building whose 2D roof picture is derived from its linked ridge (#1332).

    A building is painted with Qt's ``DeviceCoordinateCache``; its roof pattern reads
    the linked ridge polyline at paint time, and mutating that separate ridge item does
    not invalidate the owner's cached pixmap. Every ridge mutation calls this so the 2D
    roof pattern updates on the same tick as the 3D view.
    """
    if owner is None:
        return
    update = getattr(owner, "update", None)
    if callable(update):
        update()


def restore_ridge_points(ridge: QGraphicsItem, points: list[QPointF]) -> bool:
    """Restore a linked ridge's exact pre-command points (undo of a type change)."""
    from open_garden_planner.ui.canvas.items import PolylineItem

    if not isinstance(ridge, PolylineItem):
        return False
    ridge._points = [QPointF(point) for point in points]
    ridge._rebuild_path()
    if getattr(ridge, "is_vertex_edit_mode", False):
        ridge._update_vertex_handles()
    ridge._position_label()
    invalidate_ridge_owner(ridge_owner(ridge))
    return True


def ridge_points_local(
    item: QGraphicsItem, ridge: QGraphicsItem | None
) -> tuple[QPointF, QPointF] | None:
    """A linked ridge's two ends in *item*'s LOCAL frame (for its 2D paint).

    The ridge stores its points in SCENE space (since #364), so both ends are
    mapped through the ridge's own transform and then the host's — never a second
    ``mapToScene`` on the host, which would rotate the axis twice (§11.4).
    """
    if ridge is None:
        return None
    points = getattr(ridge, "points", None)
    if not isinstance(points, list) or len(points) < 2:
        return None
    first = item.mapFromScene(ridge.mapToScene(points[0]))
    second = item.mapFromScene(ridge.mapToScene(points[-1]))
    if not (math.isfinite(first.x() + first.y() + second.x() + second.y())):
        return None
    return first, second


def ridge_cap_is_active(owner: QGraphicsItem | None) -> bool:
    """Whether the stored ridge is the owner's currently displayed cap.

    Every roof-styled building (a HOUSE, a garage/shed, a GREENHOUSE) hides the cap
    for styles that have no gable ridge. A non-styled or orphan owner keeps the
    old rule (visible).
    """
    kind_name = getattr(getattr(owner, "object_type", None), "name", None)
    if kind_name not in ROOF_STYLE_KINDS:
        return True
    style = effective_roof_style(
        kind_name, getattr(owner, "metadata", None), has_live_ridge=True
    )
    return style not in (FLAT, HIP, SHED)


def _uses_sprite_ridge(item: QGraphicsItem) -> bool:
    """Whether *item* is a rectangle TOOL_SHED whose automatic ridge is its sprite's
    vertical (local y) one (#1318 keeps the existing sprite geometry)."""
    return (
        getattr(item, "object_type", None) is ObjectType.TOOL_SHED
        and callable(getattr(item, "rect", None))
        and not callable(getattr(item, "polygon", None))
    )


def _shed_ridge_endpoints(polygon: QPolygonF) -> tuple[QPointF, QPointF] | None:
    """The shed builders' automatic ridge line, clipped to the footprint (#1318).

    A GARAGE_SHED, or a TOOL_SHED drawn as a polygon, has always hung its gable on
    ``bounding_box_ridge``. Materialising a linked ridge for such a building must
    keep that exact line so an old plan's roof does not move; clipping the line to
    the outline keeps the editable segment on the building.
    """
    points = tuple(
        (point.x(), point.y()) for point in (polygon.at(index) for index in range(polygon.count()))
    )
    ends = bounding_box_ridge(points)
    if ends is None:
        return None
    first, second = QPointF(*ends[0]), QPointF(*ends[1])
    direction = QPointF(second.x() - first.x(), second.y() - first.y())
    clipped = intersect_line_polygon(polygon, first, direction)
    if clipped is not None:
        return clipped
    return first, second


def local_ridge_endpoints(
    item: QGraphicsItem, polygon: QPolygonF
) -> tuple[QPointF, QPointF] | None:
    """The item-local ridge of a ridge-bearing building, for build and update.

    The one canonical rule: a rectangle TOOL_SHED keeps the vertical line its sprite
    draws — through the middle of the outline's x bounds, from its minimum to its
    maximum y; a GARAGE_SHED or polygon TOOL_SHED keeps the auto-gable's own line
    (clipped to the footprint); every other building uses ``core.roof_ridge``'s
    dominant axis. Returns None when the outline is degenerate.
    """
    if polygon.count() < 3:
        return None
    if _uses_sprite_ridge(item):
        points = [polygon.at(index) for index in range(polygon.count())]
        xs = [point.x() for point in points]
        ys = [point.y() for point in points]
        if not (max(xs) - min(xs) > 0.0 and max(ys) - min(ys) > 0.0):
            return None
        middle = (min(xs) + max(xs)) / 2.0
        return QPointF(middle, min(ys)), QPointF(middle, max(ys))
    kind = getattr(getattr(item, "object_type", None), "name", None)
    if kind in ("GARAGE_SHED", "TOOL_SHED"):
        shed = _shed_ridge_endpoints(polygon)
        if shed is not None:
            return shed
    first, second = compute_roof_ridge_endpoints(polygon, QPointF(0.0, 0.0))
    return QPointF(first), QPointF(second)


def refresh_ridge_visibility(ridge: QGraphicsItem | None) -> None:
    """Apply the attached scene's layer and roof-style visibility rules."""
    if ridge is not None:
        apply = getattr(ridge.scene(), "_apply_item_visibility", None)
        if callable(apply):
            apply(ridge)
        invalidate_ridge_owner(ridge_owner(ridge))


def apply_ridge_look(owner: QGraphicsItem, ridge: QGraphicsItem | None) -> None:
    """Give *ridge* the finish its owner's type asks for (#768).

    A greenhouse's ridge is anodised aluminium; a house's stays the brown
    ``ObjectType.ROOF_RIDGE`` style. Called when the ridge is built and when its
    owner changes type, never on load: an existing plan keeps the colour it was
    saved with and only the additive ``ridge_finish`` tells the canvas painter
    which palette to use.
    """
    if ridge is None:
        return
    greenhouse = getattr(owner, "object_type", None) is ObjectType.GREENHOUSE
    metadata = getattr(ridge, "metadata", None)
    if isinstance(metadata, dict):
        if greenhouse:
            metadata[RIDGE_FINISH_KEY] = "aluminium"
        else:
            metadata.pop(RIDGE_FINISH_KEY, None)
    ridge.stroke_color = (  # type: ignore[attr-defined]
        QColor(GREENHOUSE_RIDGE_COLOUR) if greenhouse else None
    )
    setup = getattr(ridge, "_setup_styling", None)
    if callable(setup):
        setup()
    update = getattr(ridge, "update", None)
    if callable(update):
        update()
    refresh_ridge_visibility(ridge)


def build_linked_ridge(
    item: QGraphicsItem, layer_id: uuid.UUID | None
) -> Any | None:
    """Build and cross-link a ridge-bearing building's ridge (not yet in a scene).

    Endpoints are computed in the item's local frame and mapped through its
    full transform, so a rotated shape gets the ridge along its rotated long
    axis — the same rule ``PolygonItem._update_ridge_on_boundary`` applies.
    """
    polygon = outline_polygon(item)
    owner_id = getattr(item, "item_id", None)
    if polygon is None or owner_id is None or not hasattr(item, "set_metadata"):
        return None
    from open_garden_planner.ui.canvas.items import PolylineItem

    ends = local_ridge_endpoints(item, polygon)
    if ends is None:
        return None
    local_1, local_2 = ends
    p1 = item.mapToScene(local_1)
    p2 = item.mapToScene(local_2)
    ridge = PolylineItem([p1, p2], object_type=ObjectType.ROOF_RIDGE, layer_id=layer_id)
    ridge.set_metadata("owner_polygon_id", str(owner_id))
    item.set_metadata("ridge_item_id", str(ridge.item_id))
    apply_ridge_look(item, ridge)
    return ridge


class RidgePropertyMaintainer:
    """Keeps a building's linked ``ROOF_RIDGE`` in step with a roof-style edit (#1327).

    A legacy flat building carries no ridge, so changing its roof style to a
    non-flat style materialises the editable linked ridge in the same undo step:
    undo removes it again and restores the exact old ``ridge_item_id`` (or its
    absence), and redo puts the same ridge object back (never a rebuilt one).
    A building that already has a live ridge keeps it untouched, including a
    hand-dragged one. The object-property applicator attaches this maintainer's
    ``after_execute`` / ``after_undo`` hooks to the roof-style
    ``ChangePropertyCommand``, keeping ``core/commands.py`` free of UI imports.
    """

    def __init__(self, item: QGraphicsItem) -> None:
        self._item = item
        self._created_ridge: QGraphicsItem | None = None
        self._ridge_constraints: list[Command] = []
        metadata = getattr(item, "metadata", None)
        self._old_ridge_id = (
            metadata.get("ridge_item_id") if isinstance(metadata, dict) else None
        )

    def _link_ridge(self, ridge: QGraphicsItem) -> None:
        """Name the linked ridge on the item in both directions."""
        metadata = getattr(self._item, "metadata", None)
        ridge_metadata = getattr(ridge, "metadata", None)
        ridge_id = getattr(ridge, "item_id", None)
        owner_id = getattr(self._item, "item_id", None)
        if isinstance(metadata, dict) and ridge_id is not None:
            metadata["ridge_item_id"] = str(ridge_id)
        if isinstance(ridge_metadata, dict) and owner_id is not None:
            ridge_metadata["owner_polygon_id"] = str(owner_id)

    def _restore_old_ridge_link(self) -> None:
        """Restore the exact pre-command ``ridge_item_id`` (or its absence)."""
        metadata = getattr(self._item, "metadata", None)
        if not isinstance(metadata, dict):
            return
        if self._old_ridge_id:
            metadata["ridge_item_id"] = str(self._old_ridge_id)
        else:
            metadata.pop("ridge_item_id", None)

    def after_execute(self) -> None:
        """Materialise the editable ridge a non-flat roof style needs (#1327)."""
        metadata = getattr(self._item, "metadata", None)
        kind = getattr(getattr(self._item, "object_type", None), "name", None)
        if not isinstance(metadata, dict):
            return
        style = effective_roof_style(kind, metadata, has_live_ridge=False)
        if style is None or style == FLAT:
            return
        if linked_ridge(self._item) is not None:
            return  # an existing ridge (possibly hand-dragged) stays as it is
        ridge = self._created_ridge
        if ridge is None:
            ridge = build_linked_ridge(
                self._item, getattr(self._item, "layer_id", None)
            )
            if ridge is None:
                return
            self._created_ridge = ridge
        else:
            # Redo: put the link back; the constraints follow once the ridge is
            # in its scene again (as in ChangeObjectTypeCommand).
            self._link_ridge(ridge)
        scene = self._item.scene()
        if ridge.scene() is None and scene is not None:
            scene.addItem(ridge)
        if self._created_ridge is ridge and self._ridge_constraints:
            _restore_constraints(self._ridge_constraints)
        apply_ridge_look(self._item, ridge)
        invalidate_ridge_owner(self._item)

    def after_undo(self) -> None:
        """Remove the ridge this edit materialised and restore the old link."""
        if self._created_ridge is None:
            return
        scene = self._created_ridge.scene()
        if scene is not None:
            _capture_and_remove_constraints(
                scene, self._created_ridge, self._ridge_constraints
            )
            scene.removeItem(self._created_ridge)
        self._restore_old_ridge_link()
        invalidate_ridge_owner(self._item)


def materialize_linked_ridges(items: list[QGraphicsItem]) -> list[QGraphicsItem]:
    """Give legacy GARAGE_SHED / TOOL_SHED buildings their linked ridge on load (#1318).

    Before #1318 the sheds drew an automatic gable with no editable ridge. A
    plan saved without one now gets the canonical linked ``ROOF_RIDGE`` in the
    loader's dry-run phase, so saving persists it and the 3D builder keeps the
    old automatic geometry (the ridge is computed in the same local frame). A
    flat roof has no ridge to edit and gets none; a building that already names
    a surviving ridge, or that an existing ROOF_RIDGE already owns, is left
    alone. Returns the new ridges to append to the top-level deserialized items.
    """
    from open_garden_planner.ui.canvas.items.group_item import selection_tree

    flat = selection_tree(items)
    ridges_by_id = {
        str(getattr(item, "item_id", "")): item
        for item in flat
        if getattr(item, "object_type", None) is ObjectType.ROOF_RIDGE
    }
    owned = set()
    for existing in ridges_by_id.values():
        metadata = getattr(existing, "metadata", None)
        owner = metadata.get("owner_polygon_id") if isinstance(metadata, dict) else None
        if owner:
            owned.add(str(owner))

    created: list[QGraphicsItem] = []
    for item in flat:
        object_type = getattr(item, "object_type", None)
        kind = getattr(object_type, "name", None)
        if kind not in ("GARAGE_SHED", "TOOL_SHED"):
            continue
        metadata = getattr(item, "metadata", None)
        if not isinstance(metadata, dict):
            continue
        ridge_id = metadata.get("ridge_item_id")
        if ridge_id and str(ridge_id) in ridges_by_id:
            continue
        owner_id = str(getattr(item, "item_id", ""))
        if owner_id and owner_id in owned:
            continue
        if effective_roof_style(kind, metadata, has_live_ridge=False) == FLAT:
            continue
        ridge: Any = build_linked_ridge(item, getattr(item, "layer_id", None))
        if ridge is None:
            continue
        created.append(ridge)
        ridges_by_id[str(ridge.item_id)] = ridge
        if owner_id:
            owned.add(owner_id)
    return created


def build_copy_ridges(items: list[QGraphicsItem]) -> list[QGraphicsItem]:
    """Build a fresh linked ROOF_RIDGE for every copied ridge-bearing building
    under *items* (issue #712; #768 adds GREENHOUSE).

    Walks the selection tree of each item (so nested houses inside groups
    are included). Clears any inherited ``ridge_item_id`` on copied buildings,
    builds a fresh ridge, sets the two-sided link, and returns all newly
    built ridges.
    """
    from open_garden_planner.ui.canvas.items.group_item import selection_tree

    new_ridges: list[QGraphicsItem] = []
    for item in selection_tree(items):
        if not is_ridge_bearing_type(getattr(item, "object_type", None)):
            continue
        meta = getattr(item, "metadata", None)
        if isinstance(meta, dict):
            meta.pop("ridge_item_id", None)
        ridge = build_linked_ridge(item, getattr(item, "layer_id", None))
        if ridge is not None:
            new_ridges.append(ridge)
    return new_ridges


def linked_ridges_under(item: QGraphicsItem) -> list[QGraphicsItem]:
    """Every live linked ridge of a ridge-bearing building in *item*'s child tree.

    A group is not a building: deleting the group only names the group, so a
    deletion path that inspects the selected wrapper alone leaves a nested
    house's free-standing ridge behind. The walk is shared by the GUI delete
    (``CanvasView._delete_selected_items``) and the ``delete_object`` operation
    (``ui/operations/objects.py``) so the two cannot drift.
    """
    from open_garden_planner.ui.canvas.items.group_item import selection_tree

    ridges: list[QGraphicsItem] = []
    for candidate in selection_tree([item]):
        if is_ridge_bearing_type(getattr(candidate, "object_type", None)):
            ridge = linked_ridge(candidate)
            if ridge is not None and ridge not in ridges:
                ridges.append(ridge)
    return ridges


def update_house_ridges_under(item: QGraphicsItem) -> None:
    """Re-derive the ridge of every ridge-bearing building inside *item*'s child tree.

    A group move/rotate changes each child's SCENE transform without changing
    its local ``pos()``, so a HOUSE (or GREENHOUSE, #768) nested in a moved group
    would otherwise leave its free-standing ridge behind (PF-CAN-34). Called from
    ``GroupItem.itemChange`` for position/transform changes.
    """
    for child in item.childItems():
        if is_ridge_bearing_type(getattr(child, "object_type", None)):
            update_linked_ridge(child)
        update_house_ridges_under(child)


def update_linked_ridge(
    item: QGraphicsItem, ridge: QGraphicsItem | None = None
) -> None:
    """Re-derive a ridge-bearing building's linked ridge from its outline/transform.

    The ridge is *derived* geometry (ADR-046): recomputing it from the item is
    self-healing and undo-safe, and one function serves every item kind that can
    bear a ridge (a polygon and a converted rectangle) instead of one method per
    class. A no-op when the item has no live linked ridge. ``ridge`` lets a caller
    that already holds the item's ridge (a type change in a detached graph) update
    it without a scene lookup.
    """
    from open_garden_planner.ui.canvas.items import PolylineItem

    if ridge is None:
        ridge = linked_ridge(item)
    if not isinstance(ridge, PolylineItem):
        return
    polygon = outline_polygon(item)
    if polygon is None:
        return
    ends = local_ridge_endpoints(item, polygon)
    if ends is None:
        return
    local_1, local_2 = ends
    new_points = [
        ridge.mapFromScene(item.mapToScene(local_1)),
        ridge.mapFromScene(item.mapToScene(local_2)),
    ]
    ridge._points = new_points
    ridge._rebuild_path()
    if getattr(ridge, "is_vertex_edit_mode", False):
        ridge._update_vertex_handles()
    ridge._position_label()
    invalidate_ridge_owner(item)


def refresh_ridge_after_type_change(
    item: QGraphicsItem, ridge: QGraphicsItem | None = None
) -> None:
    """Apply the owner's finish and re-derive the ridge geometry after a type change.

    Switching between ridge-bearing kinds (for example a garage and a rectangle
    tool shed) changes the finish and the ridge rule, so one call must update
    both. Kept here so core commands need one UI helper instead of two calls.
    """
    resolved = ridge if ridge is not None else linked_ridge(item)
    apply_ridge_look(item, resolved)
    update_linked_ridge(item, resolved)
