"""The canonical geometry-apply path for canvas items (US-D2.2 / D2.6).

Every rect-backed resize in this app funnels through
:func:`apply_rect_like_geometry` and the builders beside it. Before US-D2.2 each
caller — the three numeric-entry branches in ``properties_panel`` and the
drag-release handler on each item class — carried its own local ``apply_func``
closure for :class:`~open_garden_planner.core.commands.ResizeItemCommand`, and
the copies had **drifted**: the drag-release closures re-pin
``transformOriginPoint`` onto the new rect centre (the #218 fix), while the
properties-panel closures never did. A rotated circle resized from the panel
therefore jumped — measurably 73.2 cm for a 30 degree rotation and a 50 to
100 cm radius change — and at 0 degrees the drift is exactly zero, which is why
it survived so long. See ``docs/11-risks-and-technical-debt/`` section 11.4.

Adding the Agent API's ``resize_object`` (US-D2.2) would have made that another
copy, so the copies were collapsed instead. US-D2.6 extends the same rule to
vertex commands: interactive vertex commits and the Agent API's vertex escape
hatches share the builders in this module rather than each constructing a
private apply callback.

.. _canonical-callers:

Who shares this path — the authoritative list
---------------------------------------------
**This docstring is the single statement of it.** ADR-036, §8.19, §11.4,
FR-AGENT-15 and ``docs/roadmap.md`` all point here rather than paraphrasing,
because during review those five paraphrases drifted into three mutually
inconsistent answers — in a change whose entire thesis is that copies drift. If
you change this list, change it *here*; the enumerations that survive elsewhere
(§11.4's historical pre-extraction one in particular) are snapshots — where
they disagree with this list, this list wins.

:func:`apply_rect_like_geometry` is the ``apply_func`` for every rect-backed
resize:

* the three numeric-entry branches in ``ui/panels/properties_panel.py``;
* the drag-release handlers on ``CircleItem`` / ``RectangleItem`` /
  ``EllipseItem``;
* ``RectVertexEditMixin._on_corner_move_end`` — the corner-drag **undo**
  closure (the live drag in ``_move_corner_to`` applies geometry directly, but
  solves its position through the same :func:`anchored_position`);
* the EQUAL and EDGE_LENGTH constraint **rectangle** size appliers
  (``core/tools/constraint_tool._apply_partner_extents``);
* the Agent API's ``resize_object``.

:func:`apply_rotation` has **exactly one** definition in the codebase, used by
every ``RotateItemCommand`` call site, for every item type. Drift-guarded.
:func:`register_rotation_command` is the one place a finished rotation gesture
turns into an undo entry (issue #485); the five per-class ``_on_rotation_end``
implementations all call it, so the partner corrections the live solver applied
ride in the same command as the angle.

The vertex builders — :func:`build_move_vertex_command`,
:func:`build_add_vertex_command`, and :func:`build_delete_vertex_command` —
are the one construction path for `MoveVertexCommand`, `AddVertexCommand`, and
`DeleteVertexCommand`. Their callers are the interactive vertex commit methods
on ``VertexEditMixin`` / ``PolylineVertexEditMixin`` and the Agent API's
``set_vertex`` / ``add_vertex`` / ``delete_vertex`` tools. The item-local
``_move_vertex_to`` / ``_insert_vertex`` / ``_remove_vertex`` methods remain the
one low-level mutation implementation for polygon and polyline vertices.

Two deliberate exceptions, both verified rather than assumed:

* **``PolygonItem``'s resize** keeps its own closure — its geometry dict is a
  *vertex list*, a different geometry model rather than a copy of this one.
  Vertex geometry belongs to the vertex tools.
* **``constraint_tool.circle_apply``** keeps its own — it rebuilds the rect
  around the *same local centre*, so ``_center``, ``rect().center()`` and
  ``transformOriginPoint`` stay coincident and it is already rotation-correct.
  Measured across rotations, not argued.

An extraction that claims "every caller" is worse than one that names its
exceptions, because the next reader stops looking (§11.4).

Qt-touching and **main-thread only** — the Agent API reaches it through
``MainThreadBridge``, never from the server thread.

Geometry dicts
--------------
One shape, used by every caller and stored in the undo stack::

    {"rect_x", "rect_y", "width", "height", "pos_x", "pos_y"}

plus, for :class:`~open_garden_planner.ui.canvas.items.CircleItem` only, the
bookkeeping the class keeps alongside its rect::

    {"center_x", "center_y", "radius"}

The dict is a *complete* description of the item's geometry, because
``ResizeItemCommand`` replays it in both directions: ``execute`` applies the
new dict and ``undo`` applies the old one through the same function.

Anchor policy
-------------
Two policies, both expressed through the same builder:

* **centre-preserving** (``keep_center=True``) — the object's scene centre is
  invariant. This is what the Agent API uses for every type, because
  ``create_object`` and every read tool speak in centres, so it is the only
  rule an agent can reason about without knowing an item's internal anchor.
  It is also what the panel already does for circles.
* **anchor-preserving** (``keep_center=False``) — the local rect origin is
  left alone, so the item grows right/down in item coordinates; ``pos`` is
  untouched at rotation 0 and recomputed under rotation so the scene top-left
  stays pinned (``anchored_position``, not a no-op). This is the panel's
  long-standing behaviour for rectangles and ellipses and is preserved
  exactly.

Both go through :func:`~open_garden_planner.ui.canvas.items.resize_handle.anchored_position`,
the single solved form of Qt's rotation transform, so neither policy can drift
from the other under rotation.
"""

from __future__ import annotations

import math
from typing import Any

from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtWidgets import QGraphicsItem

from open_garden_planner.ui.canvas.items.resize_handle import anchored_position

__all__ = [
    "GEOMETRY_ROUNDTRIP_EPS_CM",
    "apply_rect_like_geometry",
    "apply_rotation",
    "build_add_vertex_command",
    "build_circle_resize",
    "build_delete_vertex_command",
    "build_ellipse_resize",
    "build_move_vertex_command",
    "build_rect_resize",
    "capture_rect_like_geometry",
    "is_resizable_rect_like",
    "is_round_like",
    "is_vertex_editable",
    "local_vertex_for_scene",
    "register_rotation_command",
    "scene_vertex_positions",
]

#: An unchanged scene-space vertex is snapped back to the item's exact local
#: ``QPointF`` before the inverse transform. ``mapToScene`` followed by
#: ``mapFromScene`` can otherwise perturb a rotated polyline by ~5.7e-14 cm —
#: invisible, but enough to make a get_geometry vertex fed straight back into
#: set_vertex look like a real mutation. This turns inverse-transform noise into
#: exact no-op detection; it is not user snapping.
GEOMETRY_ROUNDTRIP_EPS_CM = 1e-9


def is_resizable_rect_like(item: QGraphicsItem) -> bool:
    """Whether ``item`` is a rect-backed item this module can resize.

    Deliberately a duck-type check on ``rect()``/``setRect`` rather than an
    isinstance tuple: ``CircleItem``/``RectangleItem``/``EllipseItem`` are the
    current members, but the test is about the *capability* the apply function
    needs, so a future rect-backed item works without editing this predicate.
    Polygons and polylines fail it — they are vertex-backed and belong to
    US-D2.6's vertex tools, not here.
    """
    from open_garden_planner.core.reference_points import is_reference_point

    return (
        not is_reference_point(item)
        and hasattr(item, "rect")
        and hasattr(item, "setRect")
        and callable(getattr(item, "setRect", None))
    )


def is_round_like(item: QGraphicsItem) -> bool:
    """Whether ``item`` is circle-backed — it keeps ``_center``/``_radius``.

    Public because callers must choose a builder by the **same** rule the
    builders use internally. A caller testing only ``hasattr(item, "_radius")``
    while :func:`_resize_geometry` tests both attributes would reintroduce
    exactly the caller/callee divergence this module exists to remove.
    """
    return hasattr(item, "_center") and hasattr(item, "_radius")



def capture_rect_like_geometry(item: QGraphicsItem) -> dict[str, Any]:
    """Snapshot ``item``'s current geometry in the canonical dict shape.

    Used for the ``old_geometry`` half of every ``ResizeItemCommand`` built
    here, so undo restores precisely what was there — including a circle's
    ``_center``/``_radius`` bookkeeping.
    """
    rect: QRectF = item.rect()  # type: ignore[attr-defined]
    pos = item.pos()
    geometry: dict[str, Any] = {
        "rect_x": rect.x(),
        "rect_y": rect.y(),
        "width": rect.width(),
        "height": rect.height(),
        "pos_x": pos.x(),
        "pos_y": pos.y(),
    }
    if is_round_like(item):
        center: QPointF = item._center  # type: ignore[attr-defined]
        geometry["center_x"] = center.x()
        geometry["center_y"] = center.y()
        geometry["radius"] = item._radius  # type: ignore[attr-defined]
    return geometry


def _update_house_ridge_if_any(item: QGraphicsItem) -> None:
    """Re-derive a ridge-bearing building's ridge after canonical geometry was applied
    (a HOUSE, or since #768 a GREENHOUSE)."""
    from open_garden_planner.core.object_types import is_ridge_bearing_type
    from open_garden_planner.ui.canvas.roof_ridge_link import update_linked_ridge

    if is_ridge_bearing_type(getattr(item, "object_type", None)):
        update_linked_ridge(item)


def apply_rect_like_geometry(item: QGraphicsItem, geom: dict[str, Any]) -> None:
    """Apply a canonical geometry dict to a rect-backed item.

    **This is the ``apply_func`` every ``ResizeItemCommand`` for a rect-backed
    item must be given** — from the properties panel, from a drag release, and
    from the Agent API. It is called with the *new* dict on execute/redo and
    the *old* dict on undo, so it never reads the item's current state.

    Order matters and is load-bearing:

    1. ``prepareGeometryChange()`` **first**, to invalidate the old (possibly
       larger) bounding region before the geometry shrinks — otherwise Qt
       leaves stale pixels, e.g. the spacing-ring "ghost" disc behind a plant
       whose footprint was made smaller (#218 follow-up).
    2. ``setRect`` — the geometry itself.
    3. ``setTransformOriginPoint(rect().center())`` — the serializer invariant
       ``transformOriginPoint == rect().center()`` (#219). Skipping this is the
       panel bug this module exists to kill: a rotated item then pivots about a
       point that is no longer its centre, so it lurches away on the next
       repaint and saves a displaced position.
    4. ``setPos`` — placement, already solved by the builder for the requested
       anchor policy.
    """
    item.prepareGeometryChange()
    item.setRect(  # type: ignore[attr-defined]
        geom["rect_x"], geom["rect_y"], geom["width"], geom["height"]
    )
    if is_round_like(item) and "radius" in geom:
        item._center = QPointF(geom["center_x"], geom["center_y"])  # type: ignore[attr-defined]
        item._radius = geom["radius"]  # type: ignore[attr-defined]
    item.setTransformOriginPoint(item.rect().center())  # type: ignore[attr-defined]
    item.setPos(geom["pos_x"], geom["pos_y"])
    if hasattr(item, "update_resize_handles"):
        item.update_resize_handles()
    if hasattr(item, "_position_label"):
        item._position_label()
    if hasattr(item, "_update_area_label"):
        # A resize that leaves pos unchanged fires no itemChange, so the area
        # label would otherwise keep the old value (measured: stale "2.00 m²"
        # after a 400×300 resize).
        item._update_area_label()
    if hasattr(item, "_update_circle_annotations"):
        item._update_circle_annotations()
    # A rect-backed HOUSE's ridge is derived from this geometry, and a resize
    # that leaves pos unchanged fires no itemChange — without this, undo/redo
    # or a panel/agent resize leaves the ridge behind (review P1 of #690).
    _update_house_ridge_if_any(item)


def apply_rotation(item: QGraphicsItem, angle: float) -> None:
    """Apply a rotation angle to ``item`` — the canonical rotate ``apply_func``.

    Thin by design: ``RotationHandleMixin._apply_rotation`` is already the one
    implementation (it pins the pivot to ``rect().center()`` per #219 and
    refreshes the handles), and ``PolygonItem`` overrides it to keep an
    attached roof ridge on the boundary. Every per-item ``apply_rotation``
    closure in the codebase was already just this call; naming it here gives
    ``RotateItemCommand`` callers — including the Agent API — one importable
    function instead of a closure each.
    """
    item._apply_rotation(angle)  # type: ignore[attr-defined]
    _update_house_ridge_if_any(item)


#: Lets ``core.commands`` tell a canonical rotation applier apart from a resize
#: applier without importing this UI layer (the core-to-UI budget is shrink-only).
_rotation_wrapper: Any = apply_rotation
_rotation_wrapper._is_canonical_rotation = True


def register_rotation_command(
    item: QGraphicsItem,
    initial_angle: float,
    followers: list[tuple[QGraphicsItem, QPointF, QPointF, float, float]] | None = None,
) -> bool:
    """Register the ONE ``RotateItemCommand`` a finished rotation gesture produced.

    Called by every item class's ``_on_rotation_end`` (all five had an identical
    private copy of this block). Beyond the angle, the command records the
    partner corrections the live constraint solver applied during the gesture
    — collected from the owning ``CanvasView`` (``_rotation_partner_moves``),
    which keeps each corrected item's pre-gesture position. That is what makes
    "rotate one end of a DISTANCE constraint" one atomic undo step (#485):
    replaying only the angle would leave the partner where the gesture put it.

    Returns ``True`` when a command was registered. A no-op rotation has
    neither an angle change nor partner changes and leaves history untouched.
    A returned-to-start angle can still leave solver corrections; those need
    the same undo entry as any other completed gesture.
    """
    from open_garden_planner.core.angles import is_zero_angle
    from open_garden_planner.core.commands import RotateItemCommand

    scene = item.scene()
    if scene is None or not hasattr(scene, "get_command_manager"):
        return False
    command_manager = scene.get_command_manager()
    if command_manager is None:
        return False

    current_angle = (
        item.rotation_angle
        if hasattr(item, "rotation_angle")
        else item.rotation()
    )
    partner_moves: list[tuple[QGraphicsItem, QPointF, QPointF]] = []
    partner_vertex_moves: list[tuple[QGraphicsItem, int, QPointF, QPointF]] = []
    partner_rotations: list[tuple[QGraphicsItem, float, float, Any]] = []
    collected_followers: list[tuple[QGraphicsItem, QPointF, QPointF, float, float]] = []
    views = scene.views()
    if views:
        view = views[0]
        collect = getattr(view, "_rotation_partner_moves", None)
        if callable(collect):
            partner_moves = collect(item)
        collect_vertices = getattr(view, "_rotation_partner_vertex_moves", None)
        if callable(collect_vertices):
            partner_vertex_moves = collect_vertices()
        collect_rotations = getattr(view, "_rotation_partner_rotations", None)
        if callable(collect_rotations):
            partner_rotations = collect_rotations(item)
        collect_children = getattr(view, "_rotation_child_moves", None)
        if callable(collect_children):
            collected_followers = collect_children()

    all_followers = [*(followers or []), *collected_followers] or None
    if (
        is_zero_angle(initial_angle - current_angle)
        and not partner_moves
        and not partner_vertex_moves
        and not partner_rotations
        and not all_followers
    ):
        return False

    rotate_command = RotateItemCommand(
        item,
        initial_angle,
        current_angle,
        apply_rotation,
        partner_moves=partner_moves or None,
        partner_vertex_moves=partner_vertex_moves or None,
        followers=all_followers,
        partner_rotations=partner_rotations or None,
    )
    # Turning a BED turns its boundary: the plants it holds must be re-decided
    # in the same undo step (#443). The command carries that tracker itself;
    # notify_applied() is the "geometry was already applied live" hook.
    rotate_command.notify_applied()
    command_manager.register_applied(rotate_command)
    return True


def is_vertex_editable(item: QGraphicsItem) -> bool:
    """Whether ``item`` exposes the shared polygon/polyline vertex protocol.

    This is a capability check, not a class-name allowlist. A future vertex-backed
    item with the same methods becomes supported without changing every caller.
    Rectangle corner editing is deliberately excluded: it is a rect resize, not a
    polygon/polyline vertex-list edit.
    """
    required = (
        "_get_vertex_position",
        "_get_vertex_count",
        "_get_minimum_vertex_count",
        "_move_vertex_to",
        "_insert_vertex",
        "_remove_vertex",
    )
    return all(callable(getattr(item, name, None)) for name in required)


def _require_vertex_editable(item: QGraphicsItem) -> None:
    if not is_vertex_editable(item):
        raise TypeError(
            f"{type(item).__name__} does not expose the polygon/polyline "
            "vertex-editing protocol."
        )


def scene_vertex_positions(item: QGraphicsItem) -> list[QPointF]:
    """Return every item-local vertex mapped into the scene's CAD Y-up frame."""
    _require_vertex_editable(item)
    count = int(item._get_vertex_count())  # type: ignore[attr-defined]
    return [
        item.mapToScene(item._get_vertex_position(index))  # type: ignore[attr-defined]
        for index in range(count)
    ]


def local_vertex_for_scene(
    item: QGraphicsItem, index: int, x: float, y: float
) -> QPointF:
    """Convert a scene-frame vertex request to the item's local coordinates.

    An unchanged request reuses the exact current local point. A Qt transform
    followed by its inverse is not bit-exact for every rotation, and #330 requires
    a byte-identical geometry read/write round trip.
    """
    _require_vertex_editable(item)
    count = int(item._get_vertex_count())  # type: ignore[attr-defined]
    if not 0 <= index < count:
        raise IndexError(f"vertex index {index} is outside 0..{count - 1}")
    current_local = QPointF(item._get_vertex_position(index))  # type: ignore[attr-defined]
    current_scene = item.mapToScene(current_local)
    if (
        math.hypot(x - current_scene.x(), y - current_scene.y())
        <= GEOMETRY_ROUNDTRIP_EPS_CM
    ):
        return current_local
    return item.mapFromScene(QPointF(x, y))


def _apply_vertex_position(item: QGraphicsItem, index: int, pos: QPointF) -> None:
    item._move_vertex_to(index, pos)  # type: ignore[attr-defined]


def _apply_insert_vertex(item: QGraphicsItem, index: int, pos: QPointF) -> None:
    item._insert_vertex(index, pos)  # type: ignore[attr-defined]


def _apply_remove_vertex(item: QGraphicsItem, index: int) -> None:
    item._remove_vertex(index)  # type: ignore[attr-defined]


def build_move_vertex_command(
    item: QGraphicsItem,
    index: int,
    old_pos: QPointF,
    new_pos: QPointF,
) -> Any:
    """Build the one ``MoveVertexCommand`` used by GUI and Agent API callers."""
    from open_garden_planner.core.commands import MoveVertexCommand

    _require_vertex_editable(item)
    return MoveVertexCommand(
        item,
        index,
        QPointF(old_pos),
        QPointF(new_pos),
        _apply_vertex_position,
    )


def build_add_vertex_command(
    item: QGraphicsItem,
    index: int,
    pos: QPointF,
    topology: object | None = None,
) -> Any:
    """Build the one ``AddVertexCommand`` used by GUI and Agent API callers.

    ``topology`` is the ``(before_snapshot, closed, vertex_count_before)`` tuple
    the interactive path captured before mutating the geometry.  When omitted
    (the Agent API builds before executing), the command captures the snapshot
    itself and derives the count and shape kind from the item.
    """
    from open_garden_planner.core.commands import AddVertexCommand

    _require_vertex_editable(item)
    count = int(item._get_vertex_count())  # type: ignore[attr-defined]
    if not 0 <= index <= count:
        raise IndexError(f"insertion index {index} is outside 0..{count}")
    return AddVertexCommand(
        item,
        index,
        QPointF(pos),
        _apply_insert_vertex,
        _apply_remove_vertex,
        topology=topology,  # type: ignore[arg-type]
    )


def build_delete_vertex_command(
    item: QGraphicsItem,
    index: int,
    pos: QPointF | None = None,
    topology: object | None = None,
) -> Any:
    """Build the one ``DeleteVertexCommand`` used by GUI and Agent API callers.

    ``pos`` is the deleted vertex's local position. The interactive path has
    already removed it and passes the captured position; the Agent API builds
    this before executing and therefore omits ``pos``, which is read here while
    the vertex still exists. Reading after an interactive deletion would record
    whatever vertex shifted into that index (or fall off the end).

    ``topology`` follows ``build_add_vertex_command``.
    """
    from open_garden_planner.core.commands import DeleteVertexCommand

    _require_vertex_editable(item)
    count = int(item._get_vertex_count())  # type: ignore[attr-defined]
    if pos is not None:
        # Interactive path: the removal already happened, so `index` is the
        # insertion point for undo and may equal the current count.
        if not 0 <= index <= count:
            raise IndexError(f"deleted index {index} is outside 0..{count}")
        deleted_pos = QPointF(pos)
    else:
        if not 0 <= index < count:
            raise IndexError(f"vertex index {index} is outside 0..{count - 1}")
        deleted_pos = QPointF(item._get_vertex_position(index))  # type: ignore[attr-defined]
    return DeleteVertexCommand(
        item,
        index,
        deleted_pos,
        _apply_insert_vertex,
        _apply_remove_vertex,
        topology=topology,  # type: ignore[arg-type]
    )


def _resize_geometry(
    item: QGraphicsItem,
    new_rect: QRectF,
    *,
    keep_center: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build ``(old, new)`` geometry dicts for a resize of ``item``.

    ``keep_center`` selects the anchor policy documented in the module header.
    Both policies are solved with :func:`anchored_position`, so a rotated item
    lands correctly under either.

    Whether the circle bookkeeping (``center_x``/``center_y``/``radius``) is
    emitted is decided **from the item**, never from the caller. Letting a
    caller choose would allow `build_rect_resize(a_circle, …)` to produce a
    ``new`` dict without those keys while ``capture_rect_like_geometry`` put
    them in ``old`` — leaving ``_radius`` stale after the resize and silently
    restoring it on undo. Deriving it here makes that shape unrepresentable.
    """
    old_geometry = capture_rect_like_geometry(item)
    circle_bookkeeping = is_round_like(item)
    rotation = float(item.rotation())

    # The anchor is solved in the item's PARENT frame, the frame ``pos()`` lives in: the
    # scene for a top-level item, its group's frame for a group member. Solving a
    # member in scene coordinates displaced it by its group's offset and turn (#825).
    if keep_center:
        # Pin the item's CURRENT centre; the new rect's centre goes there.
        scene_anchor = item.mapToParent(item.rect().center())  # type: ignore[attr-defined]
        local_anchor = new_rect.center()
    else:
        # Pin the item's current top-left to the new rect's top-left, which
        # leaves pos untouched at rotation 0 and keeps the rotated case
        # coherent instead of accidentally correct.
        old_rect: QRectF = item.rect()  # type: ignore[attr-defined]
        scene_anchor = item.mapToParent(old_rect.topLeft())
        local_anchor = new_rect.topLeft()

    pos = anchored_position(new_rect, rotation, scene_anchor, local_anchor)

    new_geometry: dict[str, Any] = {
        "rect_x": new_rect.x(),
        "rect_y": new_rect.y(),
        "width": new_rect.width(),
        "height": new_rect.height(),
        "pos_x": pos.x(),
        "pos_y": pos.y(),
    }
    if circle_bookkeeping:
        center = new_rect.center()
        new_geometry["center_x"] = center.x()
        new_geometry["center_y"] = center.y()
        new_geometry["radius"] = new_rect.width() / 2.0
    return old_geometry, new_geometry


def build_circle_resize(
    item: QGraphicsItem, new_diameter: float, *, keep_center: bool = True
) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(old, new)`` geometry for resizing a circle to ``new_diameter`` cm.

    ``keep_center`` defaults to ``True`` because that is what both existing
    callers already want: the properties panel explicitly recomputes ``pos`` to
    hold the centre, and the Agent API's ``resize_object`` promises centre
    preservation for every type.
    """
    new_rect = QRectF(0.0, 0.0, new_diameter, new_diameter)
    return _resize_geometry(item, new_rect, keep_center=keep_center)


def build_rect_resize(
    item: QGraphicsItem,
    new_width: float,
    new_height: float,
    *,
    keep_center: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(old, new)`` geometry for resizing a rectangle to ``new_width`` x ``new_height``.

    ``keep_center`` defaults to ``False`` to preserve the properties panel's
    long-standing behaviour (the rectangle grows right/down from its existing
    local origin). The Agent API passes ``True``.
    """
    old_rect: QRectF = item.rect()  # type: ignore[attr-defined]
    new_rect = QRectF(old_rect.x(), old_rect.y(), new_width, new_height)
    return _resize_geometry(item, new_rect, keep_center=keep_center)


def build_ellipse_resize(
    item: QGraphicsItem,
    new_width: float,
    new_height: float,
    *,
    keep_center: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(old, new)`` geometry for resizing an ellipse to full extents in cm.

    Note the units: the properties panel's spin boxes hold **semi-axes**, so it
    passes ``rx * 2`` / ``ry * 2``. Everything stored and everything the Agent
    API exchanges is a full extent, matching ``width``/``height`` everywhere
    else.
    """
    return build_rect_resize(item, new_width, new_height, keep_center=keep_center)
