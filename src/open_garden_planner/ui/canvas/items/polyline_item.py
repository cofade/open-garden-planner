"""Polyline item for the garden canvas."""

import math
import uuid
from typing import Any, Final, cast

from PyQt6.QtCore import QCoreApplication, QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsSceneContextMenuEvent,
    QGraphicsSceneMouseEvent,
    QMenu,
    QStyleOptionGraphicsItem,
    QWidget,
)

from open_garden_planner.core.item_look import (
    adopt_pen,
    apply_line_look,
    copy_visual_style,
    line_look_for_preset,
)
from open_garden_planner.core.object_types import (
    ObjectType,
    PathFenceStyle,
    get_style,
    is_ridge_bearing_type,
)
from open_garden_planner.core.string_lights import Layout
from open_garden_planner.ui.operations.binding import bind_action, declare_key

from .garden_item import GardenItemMixin, is_interactive_paint
from .path_style_paint import (
    STYLES_PAINTED,
    PathStylePaint,
    WalkBudget,
    bounded_stroke_points,
    build_polyline_path,
    current_render_walk_cap,
    needs_bounded_stroke,
    style_paint_reach,
)
from .polygon_item import MAX_FULL_DETAIL_VERTICES, MAX_POLYGON_VERTICES
from .resize_handle import PolylineVertexEditMixin, RotationHandleMixin
from .string_lights_paint import paint_string_lights, string_layout
from .string_lights_paint import reach as string_lights_reach

#: Refusal limit for a polyline loaded from a plan file or created via Agent API,
#: matching the polygon limit (#703, #472).
MAX_POLYLINE_VERTICES: Final = MAX_POLYGON_VERTICES

#: The most elements ONE interactive paint of a styled line may generate. A
#: viewport at 100 % zoom holds far fewer (a 1200 x 800 cm window at the
#: smallest preset spacing is about 40 000), so ordinary plans are never
#: truncated; a 19 km line stopped generating its 475 001 elements outside the
#: window (#450). The ground bake has its own per-tile budget in
#: ``path_style_paint``.
CANVAS_PATH_ELEMENTS = 65_536
CANVAS_PATH_STEPS = 65_536
CANVAS_PATH_DASHES = 131_072
#: Walk cap for dense (> ``MAX_FULL_DETAIL_VERTICES``) polylines when stroked
#: in full width/style (selected canvas paint or export), bounding element
#: loops on tightly folded zigzags (#928).
DENSE_PATH_ELEMENTS = 1_500
DENSE_PATH_STEPS = 2_500
DENSE_PATH_DASHES = 2_000
#: Maximum raster dimension (px) for the selected dense-polyline pixmap cache.
_MAX_DENSE_CACHE_PX = 2048


class PolylineItem(PolylineVertexEditMixin, RotationHandleMixin, GardenItemMixin, QGraphicsPathItem):
    """A polyline (open path) on the garden canvas.

    Used for fences, walls, paths, and other linear features.
    Supports selection, movement, rotation, and style presets.
    """

    # PF-CAN-61: class-level defaults protect boundingRect during GC teardown.
    _path_fence_style: PathFenceStyle = PathFenceStyle.NONE
    _cached_bounding_rect: QRectF | None = None
    _cached_bounding_rect_key: tuple[Any, ...] | None = None
    _cached_shadow_footprint: tuple[Any, ...] | None = None

    def __init__(
        self,
        points: list[QPointF],
        object_type: ObjectType = ObjectType.FENCE,
        name: str = "",
        layer_id: uuid.UUID | None = None,
        path_fence_style: PathFenceStyle = PathFenceStyle.NONE,
    ) -> None:
        """Initialize the polyline item.

        Args:
            points: List of points defining the polyline
            object_type: Type of property object
            name: Optional name/label for the object
            layer_id: Layer ID this item belongs to (optional)
            path_fence_style: Visual style preset for paths/fences
        """
        GardenItemMixin.__init__(self, object_type=object_type, name=name, layer_id=layer_id)

        self._path_fence_style = path_fence_style

        # Create path from points
        path = QPainterPath()
        if points:
            path.moveTo(points[0])
            for point in points[1:]:
                path.lineTo(point)

        QGraphicsPathItem.__init__(self, path)

        self._points = points.copy()
        #: A string of lights' layout and the path it was made for (``_lights_layout``)
        self._lights_cache: tuple[QPainterPath, Layout] | None = None
        #: Bounded envelope stroke points/path for dense polylines (#928).
        self._dense_stroke_cache: tuple[QPainterPath, list[QPointF], QPainterPath] | None = None
        #: Cached stroked shape for hit-testing dense polylines (#928): key and path.
        self._dense_shape_cache: tuple[tuple[Any, ...], QPainterPath] | None = None
        #: Zoom-keyed item-local raster cache for selected dense polylines (#928).
        self._dense_selected_cache: tuple[tuple[Any, ...], QPixmap, QRectF] | None = None
        self._cached_bounding_rect: QRectF | None = None
        self._cached_bounding_rect_key: tuple[Any, ...] | None = None

        # Initialize rotation handle and vertex editing
        self.init_rotation_handle()
        self.init_vertex_edit()

        self._setup_styling()
        self._setup_flags()
        self.initialize_label()

    @property
    def points(self) -> list[QPointF]:
        """Get the polyline points."""
        return self._points.copy()

    @property
    def point_count(self) -> int:
        """How many points the polyline has — without copying them (``points`` does)."""
        return len(self._points)

    def clone_with_points(self, new_points: list[QPointF]) -> "PolylineItem":
        """Return a new PolylineItem with identical styling but a different point list.

        Args:
            new_points: Replacement points in item-local coordinates.

        Returns:
            A new PolylineItem not yet added to any scene.
        """
        clone = PolylineItem(
            points=new_points,
            object_type=self.object_type,
            name=self.name,
            layer_id=self.layer_id,
            path_fence_style=self._path_fence_style,
        )
        copy_visual_style(self, clone)  # brush, pen and the stroke attributes
        return clone

    @property
    def path_fence_style(self) -> PathFenceStyle:
        """Get the path/fence style preset."""
        return self._path_fence_style

    @path_fence_style.setter
    def path_fence_style(self, value: PathFenceStyle) -> None:
        """Set the path/fence style preset and update visuals."""
        if value == self._path_fence_style:
            return
        if hasattr(self, 'prepareGeometryChange'):
            self.prepareGeometryChange()
        self._path_fence_style = value
        if hasattr(self, 'update'):
            self.update()

    def prepareGeometryChange(self) -> None:
        """Invalidate derived dense-stroke, selected raster, and bounding rect caches (#928)."""
        super().prepareGeometryChange()
        self._dense_stroke_cache = None
        self._dense_shape_cache = None
        self._dense_selected_cache = None
        self._cached_bounding_rect = None

    def setPath(self, path: QPainterPath) -> None:
        """Invalidate cached bounding rect when path changes."""
        self.prepareGeometryChange()
        super().setPath(path)
        self._cached_bounding_rect = None

    def setPen(self, pen: QPen) -> None:
        """Notify while the old pen still determines our extra styled bounds."""
        self.prepareGeometryChange()
        super().setPen(pen)
        self._cached_bounding_rect = None

    def apply_style_preset(self) -> None:
        """Apply visual properties from the current style preset.

        Updates stroke color and width from the preset defaults.
        """
        if self._path_fence_style == PathFenceStyle.NONE:
            return
        apply_line_look(self, line_look_for_preset(self, self._path_fence_style))

    def _setup_styling(self) -> None:
        """Configure visual appearance based on object type and style preset.

        Construction uses the stored stroke attributes, else the type defaults,
        and the line states the pen it ends up with. Type and preset history use
        ``apply_line_look`` to restore snapshots. A line used to state no
        stroke until it had been through a project file: undoing a width or dash
        edit, or a type change, on a freshly drawn line raised on the ``None``.
        """
        style = get_style(self.object_type)

        pen = QPen(self.stroke_color if self.stroke_color is not None else style.stroke_color)
        pen.setWidthF(self.stroke_width if self.stroke_width is not None else style.stroke_width)
        if self.stroke_style is not None:  # a line that states none is solid, whatever its type
            pen.setStyle(self.stroke_style.to_qt_pen_style())
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        adopt_pen(self, pen)  # the pen AND the stroke attributes (core.item_look)

        # Polylines typically don't have fill
        self.setBrush(QBrush(QColor(0, 0, 0, 0)))

        # Apply style preset if set
        if self._path_fence_style != PathFenceStyle.NONE:
            self.apply_style_preset()

    def _setup_flags(self) -> None:
        """Configure item interaction flags."""
        self.setFlag(QGraphicsPathItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsPathItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsPathItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setFlag(QGraphicsPathItem.GraphicsItemFlag.ItemIsFocusable, True)
        self.enable_device_coordinate_cache()

    def _find_owner_polygon(self) -> "QGraphicsItem | None":
        """Look up the building that owns this ridge via metadata."""
        pid = self.get_metadata("owner_polygon_id") if hasattr(self, "get_metadata") else None
        scene = self.scene()
        if scene is None:
            return None

        if pid:
            finder = getattr(scene, "find_item_by_id", None)
            if callable(finder):
                try:
                    found = finder(uuid.UUID(str(pid)))
                except ValueError:
                    return None
                return found if isinstance(found, QGraphicsItem) else None
            return next((item for item in scene.items()
                         if str(getattr(item, "item_id", None)) == str(pid)), None)

        # Older plans can carry only the building-to-ridge link.
        ridge_id = str(self.item_id)
        owners = [
            item for item in scene.items()
            if isinstance(item, GardenItemMixin)
            and is_ridge_bearing_type(item.object_type)
            and str(item.get_metadata("ridge_item_id")) == ridge_id
        ]
        return owners[0] if len(owners) == 1 else None

    def _move_vertex_to(self, index: int, pos: QPointF) -> None:
        """Move a vertex, constraining ROOF_RIDGE endpoints to the outline boundary."""
        owner: QGraphicsItem | None = None
        if self.object_type == ObjectType.ROOF_RIDGE:
            owner = self._find_owner_polygon()
            if owner is not None:
                from open_garden_planner.ui.canvas.roof_ridge_link import outline_polygon

                outline = outline_polygon(owner)
                if outline is not None:
                    from .polygon_item import _project_to_polygon_boundary

                    # Convert new position from ridge-local → scene → owner-local
                    scene_pt = self.mapToScene(pos)
                    local_pt = owner.mapFromScene(scene_pt)
                    projected = _project_to_polygon_boundary(outline, local_pt)
                    # Convert back to ridge-local
                    pos = self.mapFromScene(owner.mapToScene(projected))

        super()._move_vertex_to(index, pos)
        if owner is not None:
            # The owner paints its roof pattern from this ridge inside its cached
            # pixmap: invalidate it so 2D updates on the same tick as 3D (#1332).
            from open_garden_planner.ui.canvas.roof_ridge_link import invalidate_ridge_owner

            invalidate_ridge_owner(owner)

    def grid_cover_path(self) -> QPainterPath:
        """What the line covers of the plan: its stroke, not what it encloses.

        ``shape()`` of a path item is its stroke united with the path FILLED,
        and a fill closes an open line from its end back to its start. A
        railing round three sides of a balcony therefore "covered" the whole
        balcony: the canvas grid was cut out of it, and the hours on the sun
        map's contours found no free place on it (#794). A fence stands on its
        own stroke — the rule the sun study has for its shadow too (#444).

        Above the paint bound of #472 (``MAX_FULL_DETAIL_VERTICES``, the
        polygon's) the answer is empty, as a polygon's is: the stroke of a line
        of 16,000 zigzag vertices is an outline of 64,000 elements that
        crosses itself everywhere, and filling it took 2.7 s on every repaint
        with the grid on (second review of the 2D branch). The grid is then
        drawn across the line.
        """
        if len(self._points) > MAX_FULL_DETAIL_VERTICES:
            return QPainterPath()
        stroker = QPainterPathStroker()
        stroker.setWidth(max(self.pen().widthF(), 1.0))
        stroker.setCapStyle(Qt.PenCapStyle.FlatCap)
        stroker.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        return stroker.createStroke(self.path())

    def _bounded_stroke_geometry(self) -> tuple[list[QPointF], QPainterPath]:
        """Return ``(points, path)`` bounded for wide/styled stroking (#928).

        Polylines that do not exceed the folding/vertex guard return their
        exact ``self._points`` and ``self.path()`` unchanged. Denser/folded
        polylines return an envelope-preserving decimation so Qt's
        ``QPainterPathStroker`` never resolves tens of thousands of
        self-intersections, while ``self._points`` and ``self.path()`` remain
        intact for editing and serialization.
        """
        path = self.path()
        if not needs_bounded_stroke(self._points):
            return self._points, path
        cached = self._dense_stroke_cache
        if cached is None or cached[0] != path:
            pts = bounded_stroke_points(self._points)
            bpath = build_polyline_path(pts)
            cached = (path, pts, bpath)
            self._dense_stroke_cache = cached
        return cached[1], cached[2]

    def shape(self) -> QPainterPath:
        """Return the visible stroke for hit-testing, never the enclosed interior.

        ``QGraphicsPathItem.shape()`` treats an open subpath as a filled region
        (it closes the end back to the start), so a path that loops around a
        polygon swallowed every click inside the loop (#1266). The stroke is
        what the user sees and can click; the same stroker is bounded for dense
        polylines (#928). Any painted style reach counts as part of that stroke.
        """
        path = self.path()
        pen = self.pen()
        cap_style, join_style = pen.capStyle(), pen.joinStyle()
        raw_width = pen.widthF()
        width = max(raw_width, 1.0)
        if self._path_fence_style in STYLES_PAINTED:
            width = max(width, 2.0 * style_paint_reach(width))
        if self.object_type == ObjectType.STRING_LIGHTS:
            # string_lights_reach maps a zero/invalid width to the painted default.
            width = max(width, 2.0 * string_lights_reach(raw_width))
        key = (path, width, cap_style, join_style)
        cached = self._dense_shape_cache
        if cached is None or cached[0] != key:
            _pts, bpath = self._bounded_stroke_geometry()
            stroker = QPainterPathStroker()
            stroker.setWidth(width)
            stroker.setCapStyle(cap_style)
            stroker.setJoinStyle(join_style)
            stroked = stroker.createStroke(bpath)
            cached = (key, stroked)
            self._dense_shape_cache = cached
        return cached[1]

    def boundingRect(self) -> QRectF:
        """Return bounding rect, expanded for shadow and style decorations."""
        key = (
            self._shadows_enabled,
            self._path_fence_style,
            self.object_type,
            self.pen().widthF(),
        )
        if self._cached_bounding_rect is not None and self._cached_bounding_rect_key == key:
            return self._cached_bounding_rect
        base = super().boundingRect()
        raw_width = self.pen().widthF()
        # The same minimum stroke width shape() uses, so a sub-1 cm pen cannot make
        # the hit area reach outside the item's bounding rect.
        pen_width = max(raw_width, 1.0)
        # Extra margin for styled rendering (wider than stroke)
        style_margin = pen_width / 2.0 + 2.0
        base = base.adjusted(-style_margin, -style_margin, style_margin, style_margin)
        if self._path_fence_style in STYLES_PAINTED:
            reach = style_paint_reach(pen_width)
            painted = self.path().controlPointRect().adjusted(-reach, -reach, reach, reach)
            base = base.united(painted)
        if self.object_type == ObjectType.STRING_LIGHTS:  # the bulbs' glow and the posts
            reach = string_lights_reach(raw_width)
            base = base.united(self.path().controlPointRect().adjusted(-reach, -reach, reach, reach))
        m = self._shadow_margin()
        if m > 0:
            base = base.adjusted(-m, -m, m, m)
        self._cached_bounding_rect = base
        self._cached_bounding_rect_key = key
        return base

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        """Paint the polyline with style-specific rendering and optional shadow."""
        if (
            len(self._points) > MAX_FULL_DETAIL_VERTICES
            and not self.isSelected()
            and (is_interactive_paint(self, widget) or current_render_walk_cap() is not None)
        ):
            pen = QPen(self.pen())
            pen.setCosmetic(True)
            pen.setWidthF(1.0)
            pen.setStyle(Qt.PenStyle.SolidLine)
            painter.save()
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(self.path())
            painter.restore()
            return
        # A string of lights (L5.4): its posts, wire and bulbs — no style, no drop
        # shadow (a 12 cm dark band beside a wire; the owner's manual test of #389)
        if self.object_type == ObjectType.STRING_LIGHTS:
            paint_string_lights(painter, self._lights_layout(), self.pen().widthF(),
                                self.pen().color())
            self._paint_selection(painter, option)
            return

        # Dense polylines (> MAX_FULL_DETAIL_VERTICES) when selected or exported:
        # preserve stored pen width and style without passing all N vertices to
        # Qt's path stroker, and cache the selected canvas raster (including
        # shadow) across repaints (#928).
        if needs_bounded_stroke(self._points) and self.object_type != ObjectType.ROOF_RIDGE:
            if (
                self.isSelected()
                and is_interactive_paint(self, widget)
                and self._paint_dense_selected_cached(painter, option, widget)
            ):
                return
            self._paint_dense_body(
                painter,
                option,
                widget,
                include_shadow=self._shadows_enabled,
            )
            return

        # Draw shadow first
        if self._shadows_enabled:
            self._paint_shadow(painter)

        # Roof ridge: custom cap rendering regardless of path_fence_style
        if self.object_type == ObjectType.ROOF_RIDGE:
            self._paint_roof_ridge(painter)
            return

        # Draw style-specific rendering — the painters are shared with the 3D ground
        # bake (path_style_paint.py): one implementation, two callers. A plain line
        # (and a style without a painter) is the base class's stroke, as it always
        # was: nothing is built for it.
        style = self._path_fence_style
        if style in STYLES_PAINTED:
            clip = self._canvas_paint_clip(option, widget)
            budget = WalkBudget(
                CANVAS_PATH_ELEMENTS,
                CANVAS_PATH_STEPS,
                CANVAS_PATH_DASHES,
            )
            if clip is None:
                clip = self._render_walk_clip()
                if clip is not None:
                    budget = current_render_walk_cap() or budget
            if clip is None:
                path_paint = PathStylePaint(
                    self._points,
                    self.pen(),
                    self.path(),
                    fill_transform=getattr(self, "fill_transform", None),
                    level_tiles=True,
                )
            else:
                path_paint = PathStylePaint(
                    self._points,
                    self.pen(),
                    self.path(),
                    clip=clip,
                    budget=budget,
                    fill_transform=getattr(self, "fill_transform", None),
                    level_tiles=True,
                )
            path_paint.paint(painter, style)
            self._paint_selection(painter, option)
        else:
            super().paint(painter, option, widget)

    def _paint_dense_body(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None,
        *,
        include_shadow: bool = False,
        include_selection: bool = True,
        use_whole_clip: bool = False,
    ) -> None:
        """Paint a dense polyline's body (and optionally shadow/selection) using
        bounded envelope geometry and capped style walks (#928).
        """
        if include_shadow and self._shadows_enabled:
            self._paint_shadow(painter)
        bounded_pts, bounded_path = self._bounded_stroke_geometry()
        style = self._path_fence_style
        if style in STYLES_PAINTED:
            clip = None if use_whole_clip else self._canvas_paint_clip(option, widget)
            if clip is None:
                clip = self._whole_item_clip()
            budget = WalkBudget(
                DENSE_PATH_ELEMENTS,
                DENSE_PATH_STEPS,
                DENSE_PATH_DASHES,
            )
            PathStylePaint(
                bounded_pts,
                self.pen(),
                bounded_path,
                clip=clip,
                budget=budget,
                fill_transform=getattr(self, "fill_transform", None),
                level_tiles=True,
            ).paint(painter, style)
        else:
            painter.save()
            painter.setPen(self.pen())
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(bounded_path)
            painter.restore()
        if include_selection:
            self._paint_selection(painter, option)

    def _paint_dense_selected_cached(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None,
    ) -> bool:
        """Cache and blit the selected dense polyline raster at the current zoom (#928)."""
        bounds = self.boundingRect()
        if not bounds.isValid() or bounds.isEmpty():
            return False
        wt = painter.worldTransform()
        scale = max(math.hypot(wt.m11(), wt.m12()), math.hypot(wt.m21(), wt.m22()), 0.25)
        device = painter.device()
        dpr = float(device.devicePixelRatioF()) if device is not None else 1.0
        px_scale = min(scale * max(dpr, 1.0), 8.0)
        pad_cm = 2.0 / px_scale
        target_rect = bounds.adjusted(-pad_cm, -pad_cm, pad_cm, pad_cm)
        px_w = math.ceil(target_rect.width() * px_scale)
        px_h = math.ceil(target_rect.height() * px_scale)
        if px_w <= 0 or px_h <= 0 or px_w > _MAX_DENSE_CACHE_PX or px_h > _MAX_DENSE_CACHE_PX:
            return False

        pen = self.pen()
        cache_key = (
            self.path(),
            pen.color().rgba(),
            pen.widthF(),
            pen.style().value,
            pen.capStyle().value,
            pen.joinStyle().value,
            self._path_fence_style,
            self._shadows_enabled,
            getattr(self, "fill_transform", None),
            round(px_scale, 3),
        )
        cached = self._dense_selected_cache
        if cached is None or cached[0] != cache_key:
            pixmap = QPixmap(px_w, px_h)
            pixmap.fill(Qt.GlobalColor.transparent)
            cache_painter = QPainter(pixmap)
            cache_painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            cache_painter.scale(px_scale, px_scale)
            cache_painter.translate(-target_rect.left(), -target_rect.top())
            try:
                self._paint_dense_body(
                    cache_painter,
                    option,
                    widget,
                    include_shadow=True,
                    include_selection=False,
                    use_whole_clip=True,
                )
            finally:
                cache_painter.end()
            cached = (cache_key, pixmap, target_rect)
            self._dense_selected_cache = cached

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(cached[2], cached[1], QRectF(cached[1].rect()))
        painter.restore()
        self._paint_selection(painter, option)
        return True

    def _whole_item_clip(self) -> tuple[float, float, float, float]:
        """Item-local bounding box expanded by style reach for dense walk caps."""
        rect = self.boundingRect()
        reach = style_paint_reach(self.pen().widthF())
        return (
            rect.left() - reach,
            rect.top() - reach,
            rect.right() + reach,
            rect.bottom() + reach,
        )

    def _lights_layout(self) -> Layout:
        """The string of lights' layout, made again only when its line changed: the
        line's path is rebuilt on every change of its points, and Qt compares two paths
        in C++. A paint never walks a long line in Python (security review of #389)."""
        path = self.path()
        cached = self._lights_cache
        if cached is None or cached[0] != path:
            cached = (path, string_layout(self._points))
            self._lights_cache = cached
        return cached[1]

    def _render_walk_clip(self) -> tuple[float, float, float, float] | None:
        """A whole-item clip when a caller has capped a small-surface render.

        ``scene.render`` for a thumbnail has no viewport to intersect with, so
        the clip is the item's whole bounding rect; the cap is what bounds the
        work. Returns None for an ordinary export, which paints every element.
        """
        if current_render_walk_cap() is None:
            return None
        rect = self.boundingRect()
        reach = style_paint_reach(self.pen().widthF())
        return (
            rect.left() - reach,
            rect.top() - reach,
            rect.right() + reach,
            rect.bottom() + reach,
        )

    def _canvas_paint_clip(
        self,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None,
    ) -> tuple[float, float, float, float] | None:
        """The part of this line a live paint can expose, in item coordinates.

        ``option.exposedRect`` is exact for an uncached paint, but Qt hands a
        cached paint the item's whole bounding rect (and a 19 km line has a
        19 km one). Intersect it with what the view actually shows, then grow
        by the style's decoration reach so a stone at the edge is not clipped
        away. An export/report/agent render disables caches first and keeps full
        detail — this returns None for it (#450).

        A clip and a budget travel together: the walk is clipped to what is
        visible, and the budget is what stops a path that zigzags through the
        whole viewport from costing an unbounded amount.
        """
        if current_render_walk_cap() is not None or not is_interactive_paint(self, widget):
            return None
        exposed = option.exposedRect
        if not exposed.isValid() or exposed.isEmpty():
            return None
        clip = QRectF(exposed)
        scene = self.scene()
        if scene is not None and scene.views():
            view = scene.views()[0]
            viewport = view.viewport()
            if viewport is not None:
                visible = view.mapToScene(viewport.rect()).boundingRect()
                item_visible = self.mapFromScene(visible).boundingRect()
                if item_visible.isValid() and not item_visible.isEmpty():
                    clip = clip.intersected(item_visible)
        if not clip.isValid() or clip.isEmpty():
            return None
        reach = style_paint_reach(self.pen().widthF())
        return (
            clip.left() - reach,
            clip.top() - reach,
            clip.right() + reach,
            clip.bottom() + reach,
        )

    def _paint_shadow(self, painter: QPainter) -> None:
        """Paint drop shadow for the polyline."""
        painter.save()
        shadow_pen = QPen(self.SHADOW_COLOR)
        shadow_pen.setWidthF(self.pen().widthF())
        if self._path_fence_style == PathFenceStyle.PAVED_PATH:
            shadow_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            shadow_pen.setJoinStyle(Qt.PenJoinStyle.BevelJoin)
        else:
            shadow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            shadow_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(shadow_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        _pts, stroke_path = self._bounded_stroke_geometry()
        shadow_path = stroke_path.translated(
            self.SHADOW_OFFSET_X, self.SHADOW_OFFSET_Y,
        )
        painter.drawPath(shadow_path)
        painter.restore()

    def _paint_roof_ridge(self, painter: QPainter) -> None:
        """Paint a roof ridge cap with layered width and highlight.

        A house's cap is terracotta; a greenhouse's is anodised aluminium (#768,
        ``ridge_finish`` in its metadata — set when the ridge is built, absent on
        every ridge that predates the glasshouse tool).
        """
        import math as _math

        from open_garden_planner.core.greenhouse import (
            RIDGE_ALUMINIUM_HEX,
            RIDGE_ALUMINIUM_SHADOW_HEX,
        )

        if self.get_metadata("ridge_finish") == "aluminium":
            base_colour = QColor(RIDGE_ALUMINIUM_SHADOW_HEX)
            body_colour = QColor(RIDGE_ALUMINIUM_HEX)
            highlight_colour = body_colour.lighter(115)
        else:
            base_colour, body_colour, highlight_colour = (
                QColor(70, 45, 20), QColor(155, 90, 52), QColor(210, 150, 100),
            )

        pts, path = self._bounded_stroke_geometry()
        if len(pts) < 2:
            painter.setPen(self.pen())
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Layer 1 – wide dark shadow base (ridge cap sides)
        pen_base = QPen(base_colour)
        pen_base.setWidthF(8.0)
        pen_base.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen_base.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen_base)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        # Layer 2 – main ridge body
        pen_body = QPen(body_colour)
        pen_body.setWidthF(5.5)
        pen_body.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen_body.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen_body)
        painter.drawPath(path)

        # Layer 3 – central highlight (peak of the ridge cap)
        pen_highlight = QPen(highlight_colour)
        pen_highlight.setWidthF(1.8)
        pen_highlight.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen_highlight)
        painter.drawPath(path)

        # Draw small semi-circular caps at each end segment
        for i in range(len(pts) - 1):
            seg_dx = pts[i + 1].x() - pts[i].x()
            seg_dy = pts[i + 1].y() - pts[i].y()
            seg_len = _math.sqrt(seg_dx * seg_dx + seg_dy * seg_dy)
            if seg_len < 1e-6:
                continue
            ux = seg_dx / seg_len
            uy = seg_dy / seg_len
            # Cap circles at each end point
            for end_pt in (pts[i], pts[i + 1]):
                r = 4.0
                painter.setPen(QPen(base_colour, 1.0))
                painter.setBrush(QBrush(body_colour))
                painter.drawEllipse(end_pt, r, r)
                # Highlight on cap
                painter.setPen(Qt.PenStyle.NoPen)
                highlight = QColor(highlight_colour)
                highlight.setAlpha(160)
                painter.setBrush(QBrush(highlight))
                painter.drawEllipse(
                    QPointF(end_pt.x() - ux * 0.5, end_pt.y() - uy * 0.5), r * 0.45, r * 0.45
                )

        painter.restore()

    def _paint_selection(self, painter: QPainter, option: QStyleOptionGraphicsItem) -> None:
        """Draw selection highlight if the item is selected."""
        from PyQt6.QtWidgets import QStyle
        if option.state & QStyle.StateFlag.State_Selected:
            painter.save()
            sel_pen = QPen(QColor(0, 120, 215), 1.0, Qt.PenStyle.DashLine)
            sel_pen.setCosmetic(True)
            painter.setPen(sel_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.boundingRect())
            painter.restore()

    def _invalidate_ridge_owner_if_any(self) -> None:
        """Invalidate the cached 2D picture of a linked ridge's building owner."""
        if self.object_type == ObjectType.ROOF_RIDGE:
            from open_garden_planner.ui.canvas.roof_ridge_link import (
                invalidate_ridge_owner,
                ridge_owner,
            )

            invalidate_ridge_owner(ridge_owner(self))

    def itemChange(
        self,
        change: QGraphicsItem.GraphicsItemChange,
        value: Any,
    ) -> Any:
        """Handle item state changes.

        Shows/hides rotation handle based on selection state.
        Exits vertex edit mode when deselected.
        Updates annotations when position changes.
        """
        self.handle_item_change(change, value)
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedChange:
            if value:  # Being selected
                if not self.is_vertex_edit_mode:
                    self.show_rotation_handle()
            else:  # Being deselected
                self._dense_selected_cache = None
                if self.is_vertex_edit_mode:
                    self.exit_vertex_edit_mode()
                self.hide_rotation_handle()
        elif change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            if self.is_vertex_edit_mode:
                self._update_annotations()
            self._invalidate_ridge_owner_if_any()
        elif change in (
            QGraphicsItem.GraphicsItemChange.ItemTransformHasChanged,
            QGraphicsItem.GraphicsItemChange.ItemRotationHasChanged,
        ):
            # Rotation and scale reach the item through setRotation/setTransform,
            # not through the position notice; a rotated linked ridge must repaint
            # its cached owner as well (#1332).
            self._invalidate_ridge_owner_if_any()
        elif change == QGraphicsItem.GraphicsItemChange.ItemSceneChange and value is None:
            self.remove_rotation_handle()

        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        """Handle double-click to enter vertex edit mode and start label edit."""
        if event.button() == Qt.MouseButton.LeftButton:
            if not self.is_vertex_edit_mode:
                # Exit vertex edit mode on any other item first
                for item in self.scene().items():
                    if item is not self and hasattr(item, 'is_vertex_edit_mode') and item.is_vertex_edit_mode:
                        item.exit_vertex_edit_mode()
                self.enter_vertex_edit_mode()
            self.start_label_edit()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Handle key presses - Escape exits vertex edit mode."""
        if event.key() == declare_key(
            "PolylineItem.keyPressEvent",
            Qt.Key.Key_Escape,
            view_only="Leaves vertex editing; the vertex edits were written when made.",
        ) and self.is_vertex_edit_mode:
            self.exit_vertex_edit_mode()
            event.accept()
        else:
            super().keyPressEvent(event)

    def _on_rotation_end(self, initial_angle: float) -> None:
        """Called when rotation operation completes. Registers undo command."""
        # One implementation for every item type (issue #485): the command also
        # carries the partner corrections the live solver applied during the
        # gesture, so undo/redo move the angle and the partner together.
        from open_garden_planner.ui.canvas.geometry_apply import (
            register_rotation_command,
        )

        register_rotation_command(self, initial_angle)

    def contextMenuEvent(self, event: QGraphicsSceneContextMenuEvent) -> None:
        """Show context menu on right-click."""
        self.normalize_context_menu_selection()

        _ = QCoreApplication.translate
        menu = QMenu()

        group_actions = self.build_group_context_menu(menu)
        if group_actions.offered:
            menu.addSeparator()

        # Edit vertices action
        if self.is_vertex_edit_mode:
            exit_edit_action = bind_action(
                _("PolylineItem", "Exit Vertex Edit Mode"),
                view_only="Leaves vertex editing; the vertex edits were written when made.",
                parent=menu,
            )
            menu.addAction(exit_edit_action)
            edit_vertices_action = None
        else:
            edit_vertices_action = bind_action(
                _("PolylineItem", "Edit Vertices"),
                view_only="Shows the vertex handles; each handle edit is its own entry.",
                parent=menu,
            )
            menu.addAction(edit_vertices_action)
            exit_edit_action = None

        # Edit label action
        edit_label_action = bind_action(
            _("PolylineItem", "Edit Label"),
            view_only="Starts editing the label; the edit's end is what writes.",
            parent=menu,
        )
        menu.addAction(edit_label_action)

        menu.addSeparator()

        # Move to Layer submenu (hidden when project has only one layer)
        move_layer_menu = self._build_move_to_layer_menu(menu)

        # Arrange submenu (Bring to Front / Forward / Send Backward / Back)
        arrange_menu = self._build_arrange_menu(menu)

        # Change Type submenu
        from open_garden_planner.core.object_types import get_valid_types_for_shape
        change_type_menu = self._build_change_type_menu(menu, get_valid_types_for_shape("polyline"))

        menu.addSeparator()

        # Delete action
        delete_action = bind_action(_("PolylineItem", "Delete"), op="delete_objects", parent=menu)
        menu.addAction(delete_action)

        menu.addSeparator()

        # Duplicate action
        from .common_menu import build_repeat_actions

        repeat_actions = build_repeat_actions(menu, "PolylineItem")

        # Array along path (requires exactly 2 selected, one being a polyline)
        array_along_path_action = None
        selected = self.scene().selectedItems()
        if len(selected) == 2:
            array_along_path_action = bind_action(
                _("PolylineItem", "Array Along Path..."), op="create_array_along_path", parent=menu
            )
            menu.addAction(array_along_path_action)

        # Execute menu and handle result
        lock_action = self.build_lock_context_menu(menu)
        action = menu.exec(event.screenPos())
        if self.dispatch_group_action(action, group_actions):
            return
        if self.dispatch_lock_action(action, lock_action):
            return

        if action == edit_vertices_action and edit_vertices_action is not None:
            # Enter vertex edit mode and switch to Select tool
            self.enter_vertex_edit_mode()
            self.setFocus()
            scene = self.scene()
            if scene:
                for v in scene.views():
                    if hasattr(v, "_tool_manager"):
                        from open_garden_planner.core.tools import ToolType
                        cast(Any, v).set_active_tool(ToolType.SELECT)
                        break
        elif action == exit_edit_action and exit_edit_action is not None:
            self.exit_vertex_edit_mode()
        elif action == edit_label_action:
            self.start_label_edit()
        elif action == delete_action:
            # Delete the selection through the view: it owns linked ridges,
            # constraints and journal-note pruning (round-5 review of #690).
            from .common_menu import dispatch_delete_selection

            dispatch_delete_selection(self.scene())
        elif repeat_actions.dispatch(action, self.scene()):
            return
        elif action == array_along_path_action and array_along_path_action is not None:
            scene = self.scene()
            if scene:
                for v in scene.views():
                    if hasattr(v, "create_array_along_path"):
                        v.create_array_along_path()
                        break
        elif move_layer_menu and action and action.parent() is move_layer_menu:
            self._dispatch_move_to_layer(action.data())
        elif arrange_menu and action and action.parent() is arrange_menu:
            self._dispatch_arrange(action.data())
        elif change_type_menu and action and action.parent() is change_type_menu:
            self._dispatch_change_type(action.data())
