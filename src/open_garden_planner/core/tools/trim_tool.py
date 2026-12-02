"""CAD-style Trim / Extend tool (US-11.16).

Trim mode  (default): hover highlights the sub-segment of a polyline or
  polygon edge that lies between two consecutive intersection points; left-
  click removes it.  The removed portion may split a polyline into two
  pieces, or convert a polygon to an open polyline.

Extend mode (X to toggle): hover previews an outward extension of the
  nearest polyline endpoint to the first cutting edge along the extension
  ray; left-click commits the extension.

All scene polylines and polygons act as implicit cutting edges — no
selection phase is required.

Shortcut: I (trIm).  Toggle trim/extend: X.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QT_TR_NOOP, QCoreApplication, QPointF, Qt
from PyQt6.QtGui import QColor, QKeyEvent, QMouseEvent, QPen
from PyQt6.QtWidgets import QGraphicsPathItem

from open_garden_planner.core.cad_geometry import (
    HOVER_TOLERANCE,
    collect_intersections_on_segment,
    interpolate,
    point_to_segment_distance,
    polygon_to_scene_segments,
    polyline_to_scene_segments,
    rectangle_to_scene_segments,
)
from open_garden_planner.core.tools.base_tool import BaseTool, ToolType

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_view import CanvasView

# ── Visual constants ──────────────────────────────────────────────────────────

_TRIM_COLOR = QColor(220, 80, 20, 220)
_EXTEND_COLOR = QColor(20, 140, 200, 220)
_HIGHLIGHT_EXTRA_WIDTH = 4.0
_HIGHLIGHT_Z = 999.0
_EXTEND_TOLERANCE_MULT = 3.0


# ── Internal state dataclasses ────────────────────────────────────────────────


class TrimExtendMode(Enum):
    TRIM = auto()
    EXTEND = auto()


@dataclass
class _TrimTarget:
    item: object
    seg_index: int
    t_start: float
    t_end: float
    p1_scene: QPointF
    p2_scene: QPointF


@dataclass
class _ExtendTarget:
    item: object
    endpoint_index: int  # 0 = start, -1 = end
    origin_scene: QPointF
    dest_scene: QPointF


# ── Scene-item helpers ────────────────────────────────────────────────────────


def _is_trimmable(item: object) -> bool:
    from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem
    from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem
    from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem

    return isinstance(item, (PolylineItem, PolygonItem, RectangleItem))


def _item_to_scene_segs(
    item: object,
) -> list[tuple[QPointF, QPointF]]:
    from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem
    from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem

    if isinstance(item, PolylineItem):
        return polyline_to_scene_segments(item)
    if isinstance(item, RectangleItem):
        return rectangle_to_scene_segments(item)
    return polygon_to_scene_segments(item)


def find_trim_target(
    scene: Any, cursor: QPointF, *, only_item: object | None = None
) -> _TrimTarget | None:
    """The stretch a trim click at ``cursor`` would remove, or ``None``.

    Picks the nearest segment within ``HOVER_TOLERANCE`` (of every trimmable item, or
    of ``only_item`` alone: the agent names the object it trims) and cuts it at the
    nearest crossings with every OTHER segment of every trimmable item (and the item's
    own other segments). With no crossing on the segment, the whole segment is the
    stretch (``t`` 0..1). Shared by the hover highlight and the ``trim_object``
    operation, so the preview and the edit cannot disagree.
    """
    all_items = [i for i in scene.items() if _is_trimmable(i)]

    # Collect all scene-space segments with metadata
    all_segs: list[tuple[QPointF, QPointF, object, int]] = []
    for item in all_items:
        for seg_i, (p1, p2) in enumerate(_item_to_scene_segs(item)):
            all_segs.append((p1, p2, item, seg_i))

    # Find the closest segment within tolerance
    best_dist = HOVER_TOLERANCE
    best: tuple[QPointF, QPointF, object, int] | None = None
    best_t_cursor = 0.0

    for p1, p2, item, seg_i in all_segs:
        if only_item is not None and item is not only_item:
            continue
        dist, t = point_to_segment_distance(cursor, p1, p2)
        if dist < best_dist:
            best_dist = dist
            best = (p1, p2, item, seg_i)
            best_t_cursor = t

    if best is None:
        return None

    p1, p2, target_item, target_seg_i = best

    # Build "other" segments (everything except the hovered segment itself)
    other_segs = [
        (q1, q2)
        for q1, q2, other_item, other_seg_i in all_segs
        if not (other_item is target_item and other_seg_i == target_seg_i)
    ]

    t_cuts = collect_intersections_on_segment(p1, p2, other_segs)
    cuts = [0.0, *t_cuts, 1.0]

    # Find the sub-interval containing the cursor projection
    t_start = 0.0
    t_end = 1.0
    for i in range(len(cuts) - 1):
        if cuts[i] <= best_t_cursor <= cuts[i + 1]:
            t_start = cuts[i]
            t_end = cuts[i + 1]
            break

    return _TrimTarget(
        item=target_item,
        seg_index=target_seg_i,
        t_start=t_start,
        t_end=t_end,
        p1_scene=p1,
        p2_scene=p2,
    )


def polyline_end_ray(item: Any, endpoint_index: int) -> tuple[QPointF, QPointF]:
    """``(end point, outward unit direction)`` of a polyline's start (0) or end (-1), in scene cm."""
    pts = item.points
    if endpoint_index == 0:
        end_s = item.mapToScene(pts[0])
        neighbour = item.mapToScene(pts[1])
    else:
        end_s = item.mapToScene(pts[-1])
        neighbour = item.mapToScene(pts[-2])
    dx = end_s.x() - neighbour.x()
    dy = end_s.y() - neighbour.y()
    length = math.hypot(dx, dy)
    direction = QPointF(dx / length, dy / length) if length > 1e-9 else QPointF(1, 0)
    return end_s, direction


def _ray_segment_intersect(
    ray_o: QPointF, ray_e: QPointF, seg_p1: QPointF, seg_p2: QPointF
) -> float | None:
    """Return the t-parameter along ray_o→ray_e where it hits seg_p1→seg_p2."""
    from open_garden_planner.core.cad_geometry import segment_segment_intersection

    result = segment_segment_intersection(ray_o, ray_e, seg_p1, seg_p2)
    if result is None:
        return None
    t_ray, _ = result
    # Require a minimum forward distance so the endpoint itself isn't a hit
    if t_ray < 1e-4:
        return None
    return t_ray


def find_ray_intersection(
    scene: Any, origin: QPointF, direction: QPointF, exclude_item: object
) -> QPointF | None:
    """Find the nearest point where a ray intersects any scene segment."""
    # Build a very long segment in the direction
    ray_len = 1e6
    ray_end = QPointF(
        origin.x() + direction.x() * ray_len,
        origin.y() + direction.y() * ray_len,
    )

    best_t: float | None = None

    for item in scene.items():
        if item is exclude_item or not _is_trimmable(item):
            continue
        for p1, p2 in _item_to_scene_segs(item):
            result = _ray_segment_intersect(origin, ray_end, p1, p2)
            if result is not None and (best_t is None or result < best_t):
                best_t = result

    if best_t is None:
        return None
    return interpolate(origin, ray_end, best_t)


# ── TrimExtendTool ────────────────────────────────────────────────────────────


class TrimExtendTool(BaseTool):
    """Trim or extend polylines and polygon edges at intersection points.

    Press X while the tool is active to toggle between TRIM and EXTEND modes.
    """

    tool_type = ToolType.TRIM_EXTEND
    display_name = QT_TR_NOOP("Trim/Extend")
    shortcut = "I"
    cursor = Qt.CursorShape.CrossCursor

    def _translated_name(self) -> str:
        return QCoreApplication.translate("TrimExtendTool", "Trim/Extend")

    def __init__(self, view: CanvasView) -> None:
        super().__init__(view)
        self._mode: TrimExtendMode = TrimExtendMode.TRIM
        self._highlight: QGraphicsPathItem | None = None
        self._trim_target: _TrimTarget | None = None
        self._trim_cursor: QPointF | None = None  # the scene point the target was found at
        self._extend_target: _ExtendTarget | None = None

    # ── BaseTool interface ────────────────────────────────────────────────────

    def activate(self) -> None:
        super().activate()
        self._mode = TrimExtendMode.TRIM

    def deactivate(self) -> None:
        self._clear_highlight()
        super().deactivate()

    def cancel(self) -> None:
        self._clear_highlight()

    def key_press(self, event: QKeyEvent) -> bool:
        from open_garden_planner.ui.operations.binding import declare_key

        if event.key() == declare_key(
            "TrimExtendTool.key_press",
            Qt.Key.Key_X,
            view_only="Switches the tool between trim and extend; nothing is changed yet.",
        ):
            self._mode = (
                TrimExtendMode.EXTEND
                if self._mode == TrimExtendMode.TRIM
                else TrimExtendMode.TRIM
            )
            self._clear_highlight()
            return True
        return False

    def mouse_move(self, _event: QMouseEvent, scene_pos: QPointF) -> bool:
        if self._mode == TrimExtendMode.TRIM:
            self._update_trim_highlight(scene_pos)
        else:
            self._update_extend_highlight(scene_pos)
        return True

    def mouse_press(self, event: QMouseEvent, _scene_pos: QPointF) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        if self._mode == TrimExtendMode.TRIM:
            return self._execute_trim()
        return self._execute_extend()

    def mouse_release(self, _event: QMouseEvent, _scene_pos: QPointF) -> bool:
        return False

    # ── Highlight management ──────────────────────────────────────────────────

    def _clear_highlight(self) -> None:
        if self._highlight is not None:
            scene = self._view.scene()
            if self._highlight.scene() is scene:
                scene.removeItem(self._highlight)
            self._highlight = None
        self._trim_target = None
        self._trim_cursor = None
        self._extend_target = None

    def _show_highlight(self, path_item: QGraphicsPathItem) -> None:
        # Remove the old highlight graphic only — do NOT call _clear_highlight()
        # here because that would reset _trim_target/_extend_target.
        if self._highlight is not None:
            scene = self._view.scene()
            if self._highlight.scene() is scene:
                scene.removeItem(self._highlight)
            self._highlight = None
        path_item.setZValue(_HIGHLIGHT_Z)
        self._view.scene().addItem(path_item)
        self._highlight = path_item

    # ── Trim hover ────────────────────────────────────────────────────────────

    def _update_trim_highlight(self, cursor: QPointF) -> None:
        self._clear_highlight()
        target = self._find_trim_target(cursor)
        if target is None:
            return
        self._trim_target = target
        self._trim_cursor = QPointF(cursor)

        sub_p1 = interpolate(target.p1_scene, target.p2_scene, target.t_start)
        sub_p2 = interpolate(target.p1_scene, target.p2_scene, target.t_end)

        from PyQt6.QtGui import QPainterPath as _QPP

        path = _QPP()
        path.moveTo(sub_p1)
        path.lineTo(sub_p2)

        item_pen_width = getattr(target.item, "pen", lambda: QPen())().widthF()
        pen = QPen(_TRIM_COLOR, item_pen_width + _HIGHLIGHT_EXTRA_WIDTH)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)

        hi = QGraphicsPathItem()
        hi.setPath(path)
        hi.setPen(pen)
        self._show_highlight(hi)

    def _find_trim_target(self, cursor: QPointF) -> _TrimTarget | None:
        return find_trim_target(self._view.scene(), cursor)

    # ── Extend hover ──────────────────────────────────────────────────────────

    def _update_extend_highlight(self, cursor: QPointF) -> None:
        self._clear_highlight()
        target = self._find_extend_target(cursor)
        if target is None:
            return
        self._extend_target = target

        from PyQt6.QtGui import QPainterPath as _QPP

        path = _QPP()
        path.moveTo(target.origin_scene)
        path.lineTo(target.dest_scene)

        pen = QPen(_EXTEND_COLOR, _HIGHLIGHT_EXTRA_WIDTH)
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)

        hi = QGraphicsPathItem()
        hi.setPath(path)
        hi.setPen(pen)
        self._show_highlight(hi)

    def _find_extend_target(self, cursor: QPointF) -> _ExtendTarget | None:
        from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem

        scene = self._view.scene()
        tol = HOVER_TOLERANCE * _EXTEND_TOLERANCE_MULT

        # Find the nearest polyline endpoint within tolerance
        best_dist = tol
        best_item: PolylineItem | None = None
        best_ep_index = 0
        best_ep_scene = QPointF()
        best_dir = QPointF()

        for item in scene.items():
            if not isinstance(item, PolylineItem):
                continue
            pts = item.points
            if len(pts) < 2:
                continue
            # Start endpoint
            start_s = item.mapToScene(pts[0])
            d = math.hypot(cursor.x() - start_s.x(), cursor.y() - start_s.y())
            if d < best_dist:
                best_dist = d
                best_item = item
                best_ep_index = 0
                best_ep_scene = start_s
                # Outward direction: pts[0] → pts[1] reversed
                best_dir = polyline_end_ray(item, 0)[1]

            # End endpoint
            end_s = item.mapToScene(pts[-1])
            d = math.hypot(cursor.x() - end_s.x(), cursor.y() - end_s.y())
            if d < best_dist:
                best_dist = d
                best_item = item
                best_ep_index = -1
                best_ep_scene = end_s
                # Outward direction: pts[-2] → pts[-1]
                best_dir = polyline_end_ray(item, -1)[1]

        if best_item is None:
            return None

        # Cast ray from endpoint and find nearest intersection
        dest = self._find_ray_intersection(best_ep_scene, best_dir, best_item)
        if dest is None:
            return None

        return _ExtendTarget(
            item=best_item,
            endpoint_index=best_ep_index,
            origin_scene=best_ep_scene,
            dest_scene=dest,
        )

    def _find_ray_intersection(
        self,
        origin: QPointF,
        direction: QPointF,
        exclude_item: object,
    ) -> QPointF | None:
        """Find the nearest point where a ray intersects any scene segment."""
        return find_ray_intersection(self._view.scene(), origin, direction, exclude_item)

    # ── Trim execute ──────────────────────────────────────────────────────────

    def _notify_trim_refused(self, refused: ValueError) -> None:
        code = getattr(refused, "code", "")
        if code in ("plant_parent", "group_member", "constrained"):
            msg = QCoreApplication.translate(
                "TrimExtendTool",
                "Cannot trim this object: beds and group members cannot become an open line, and a constrained object must be unconstrained first.",
            )
        elif code == "locked_layer":
            msg = QCoreApplication.translate("CanvasView", "The shape is on a locked layer")
        else:
            msg = QCoreApplication.translate("TrimExtendTool", "Nothing to trim here")
        if hasattr(self._view, "set_status_message"):
            self._view.set_status_message(msg)

    def _execute_trim(self) -> bool:
        target = self._trim_target
        cursor = self._trim_cursor
        if target is None or cursor is None:
            return False

        self._clear_highlight()
        item_id = getattr(target.item, "item_id", None)
        if item_id is None:
            return True
        # The same operation the agent's trim_object runs (#818): the replacement keeps
        # the id, the pieces, the refusals and the one undo step.
        try:
            self._view.run_operation(
                "trim_object", item_id=str(item_id), x=cursor.x(), y=cursor.y()
            )
        except ValueError as refused:
            self._notify_trim_refused(refused)
        return True

    # ── Extend execute ────────────────────────────────────────────────────────

    def _execute_extend(self) -> bool:
        target = self._extend_target
        if target is None:
            return False

        item_id = getattr(target.item, "item_id", None)
        end = "start" if target.endpoint_index == 0 else "end"
        self._clear_highlight()
        if item_id is None:
            return True
        # The same operation the agent's extend_object runs (#818).
        try:
            self._view.run_operation("extend_object", item_id=str(item_id), end=end)
        except ValueError as refused:
            code = getattr(refused, "code", "")
            if code == "constrained":
                msg = QCoreApplication.translate(
                    "TrimExtendTool",
                    "Cannot extend the start of a constrained line: its vertices would be renumbered",
                )
            elif code == "locked_layer":
                msg = QCoreApplication.translate("CanvasView", "The shape is on a locked layer")
            else:
                msg = QCoreApplication.translate("TrimExtendTool", "Nothing to extend to here")
            if hasattr(self._view, "set_status_message"):
                self._view.set_status_message(msg)
        return True
