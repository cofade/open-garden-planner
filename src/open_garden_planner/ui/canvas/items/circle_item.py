"""Circle item for the garden canvas."""

import uuid
from datetime import date
from typing import Any

from PyQt6.QtCore import QCoreApplication, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsSceneContextMenuEvent,
    QGraphicsSceneMouseEvent,
    QMenu,
    QStyleOptionGraphicsItem,
    QWidget,
)

from open_garden_planner.core.fill_patterns import FillPattern, create_pattern_brush
from open_garden_planner.core.furniture_renderer import is_furniture_type, paint_furniture
from open_garden_planner.core.growth_model import (
    resolve_plant_display_size,
)
from open_garden_planner.core.measurement_display import length_text as _format_edge_length
from open_garden_planner.core.object_types import ObjectType, StrokeStyle, get_style, is_bed_type
from open_garden_planner.core.plant_renderer import (
    PlantCategory,
    SpriteSeason,
    is_plant_type,
    paint_plant,
    sprite_season,
)
from open_garden_planner.core.plant_sizing import sizing_for_item, spacing_conflict_arcs
from open_garden_planner.ui.operations.binding import bind_action

from .fill_paint import paint_shape
from .garden_item import GardenItemMixin
from .resize_handle import (
    MINIMUM_SIZE_CM,
    AnnotationLabel,
    ResizeHandlesMixin,
    RotationHandleMixin,
    _format_coordinate,
    resize_rect_item_keeping_anchor,
)

_UNSET_DATE = object()
_UNSET_RING = object()

#: A plant sprite is drawn this much wider than its footprint, because the
#: SVGs carry organic internal padding. A tool that previews a plant before it
#: exists (Plant Grid) reads the same factor so the preview matches the item.
PLANT_FILL_SCALE = 1.15
class CircleItem(RotationHandleMixin, ResizeHandlesMixin, GardenItemMixin, QGraphicsEllipseItem):
    """A circle shape on the garden canvas.

    Supports property object types with appropriate styling.
    Supports selection, movement, resizing, and rotation.
    """

    # PF-CAN-61: class-level defaults protect boundingRect during GC teardown.
    _radius: float = 0.0
    _cached_bounding_rect: QRectF | None = None
    _cached_bounding_rect_date: object = _UNSET_DATE
    _cached_bounding_rect_sig: Any = None
    _cached_visual_diameter: float | None = None
    _cached_visual_diameter_key: tuple[Any, ...] | None = None
    _cached_spacing_ring_cm: Any = _UNSET_RING
    _cached_spacing_ring_cm_key: tuple[Any, ...] | None = None
    _cached_spacing_ring: Any = None

    def __init__(
        self,
        center_x: float,
        center_y: float,
        radius: float,
        object_type: ObjectType = ObjectType.GENERIC_CIRCLE,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        fill_pattern: FillPattern | None = None,
        stroke_style: StrokeStyle | None = None,
        layer_id: uuid.UUID | None = None,
    ) -> None:
        """Initialize the circle item.

        Args:
            center_x: X coordinate of center
            center_y: Y coordinate of center
            radius: Radius of circle
            object_type: Type of property object
            name: Optional name/label for the object
            metadata: Optional metadata dictionary
            fill_pattern: Fill pattern (defaults to pattern from object type)
            stroke_style: Stroke style (defaults to style from object type)
            layer_id: Layer ID this item belongs to (optional)
        """
        # Get default pattern and color from object type if not provided
        style = get_style(object_type)
        if fill_pattern is None:
            fill_pattern = style.fill_pattern
        if stroke_style is None:
            stroke_style = style.stroke_style

        GardenItemMixin.__init__(
            self, object_type=object_type, name=name, metadata=metadata,
            fill_pattern=fill_pattern, fill_color=style.fill_color,
            stroke_color=style.stroke_color, stroke_width=style.stroke_width,
            stroke_style=stroke_style, layer_id=layer_id
        )
        # QGraphicsEllipseItem uses bounding rect (top-left corner + width/height)
        # Convert center+radius to rect coordinates
        x = center_x - radius
        y = center_y - radius
        diameter = radius * 2
        QGraphicsEllipseItem.__init__(self, x, y, diameter, diameter)
        self.setTransformOriginPoint(self.rect().center())

        self._center = QPointF(center_x, center_y)
        self._radius = radius
        self._plant_category: PlantCategory | None = None
        self._plant_species: str = ""
        self._cached_bounding_rect: QRectF | None = None
        self._cached_bounding_rect_date: object = _UNSET_DATE
        self._cached_bounding_rect_sig: Any = None
        self._cached_visual_diameter: float | None = None
        self._cached_visual_diameter_key: tuple[Any, ...] | None = None
        self._cached_spacing_ring_cm: Any = _UNSET_RING
        self._cached_spacing_ring_cm_key: tuple[Any, ...] | None = None
        self._cached_spacing_ring: tuple[
            tuple[Any, ...], tuple[tuple[float, float], ...], QPainterPath
        ] | None = None
        #: (stamp, tint) of ``_plant_tint`` - see its docstring.
        self._tint_cache: tuple[tuple[Any, ...], QColor | None] | None = None
        self._cached_plant_season: tuple[tuple[Any, ...], SpriteSeason | None] | None = None

        # Initialize resize and rotation handles
        self.init_resize_handles()
        self.init_rotation_handle()

        self._diameter_label: AnnotationLabel | None = None
        self._center_label: AnnotationLabel | None = None

        self._setup_styling()
        self._setup_flags()
        self.initialize_label()

    @property
    def paints_sprite(self) -> bool:
        """A plant or furniture circle is painted as an SVG sprite (``GardenItemMixin.paints_sprite``)."""
        return is_plant_type(self.object_type) or is_furniture_type(self.object_type)

    def _setup_styling(self) -> None:
        """Configure visual appearance based on object type."""
        style = get_style(self.object_type) if self.object_type else get_style(ObjectType.GENERIC_CIRCLE)

        # Plant and furniture types use SVG rendering — hide pen and brush
        if self.paints_sprite:
            self.setPen(QPen(Qt.PenStyle.NoPen))
            self.setBrush(QBrush())
            return

        # Use stored stroke properties if available, otherwise use style defaults
        stroke_color = self.stroke_color if self.stroke_color is not None else style.stroke_color
        stroke_width = self.stroke_width if self.stroke_width is not None else style.stroke_width
        stroke_style = self.stroke_style if self.stroke_style is not None else style.stroke_style

        pen = QPen(stroke_color)
        pen.setWidthF(stroke_width)
        pen.setStyle(stroke_style.to_qt_pen_style())
        self.setPen(pen)

        # Use stored fill_pattern and color if available, otherwise use style defaults
        pattern = self.fill_pattern if self.fill_pattern is not None else style.fill_pattern
        color = self.fill_color if self.fill_color is not None else style.fill_color
        brush = create_pattern_brush(pattern, color, self.fill_transform)
        self.setBrush(brush)

    def _setup_flags(self) -> None:
        """Configure item interaction flags."""
        self.setFlag(QGraphicsEllipseItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsEllipseItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsEllipseItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.enable_device_coordinate_cache()

    @property
    def plant_category(self) -> PlantCategory | None:
        """Plant category for SVG shape selection."""
        return self._plant_category

    @plant_category.setter
    def plant_category(self, value: PlantCategory | None) -> None:
        """Set the plant category and trigger repaint."""
        self._plant_category = value
        self.update()

    @property
    def plant_species(self) -> str:
        """Plant species name for SVG lookup."""
        return self._plant_species

    @plant_species.setter
    def plant_species(self, value: str) -> None:
        """Set the plant species and trigger repaint."""
        self._plant_species = value
        self.update()

    # Scale factor to fill the circle area (SVGs have organic internal padding)
    _PLANT_FILL_SCALE = PLANT_FILL_SCALE
    # Companion highlight ring dimensions (cm)
    _HIGHLIGHT_STROKE_WIDTH = 4.0
    _HIGHLIGHT_MARGIN = 3.0  # half stroke + tiny gap
    # Antagonist warning badge dimensions (cm); proportional to radius, capped
    _WARNING_MAX_SIZE = 12.0
    # Spacing ring (#786): an outline, never a fill. A filled translucent disc
    # per plant washed the whole plan red; the ring is a thin dashed line over a
    # light casing, so it reads on lawn, soil, roof and paving alike.
    _SPACING_RING_PX = 1.6        # stroke width on screen
    _SPACING_CASING_PX = 3.4      # the light line under it
    # The stroke is given in plan units so the item's cache and bounding rect
    # can hold it; it stops growing here when the plan is zoomed far out.
    _SPACING_RING_MAX_CM = 8.0
    _SPACING_DASH_PATTERN = (5.0, 4.0)   # in stroke widths
    _SPACING_COLOR_OVERLAP = QColor(200, 62, 28, 235)
    _SPACING_COLOR_IDEAL = QColor(46, 125, 50, 220)
    _SPACING_COLOR_NEUTRAL = QColor(60, 105, 165, 220)
    _SPACING_CASING_COLOR = QColor(255, 255, 255, 175)

    def prepareGeometryChange(self) -> None:
        """Drop cached geometry after Qt removes the old rect from its index (PF-CAN-43)."""
        super().prepareGeometryChange()
        self._cached_bounding_rect = None
        self._cached_bounding_rect_date = _UNSET_DATE
        self._cached_visual_diameter = None
        self._cached_spacing_ring_cm = _UNSET_RING
        self._cached_spacing_ring = None

    def setRect(self, *args: Any) -> None:
        """Invalidate cached geometry after C++ updates the ellipse rect."""
        super().setRect(*args)
        self._cached_bounding_rect = None
        self._cached_bounding_rect_date = _UNSET_DATE
        self._cached_visual_diameter = None
        self._cached_spacing_ring_cm = _UNSET_RING
        self._cached_spacing_ring = None

    def setPen(self, *args: Any) -> None:
        """Invalidate cached bounding rect after C++ updates the pen."""
        super().setPen(*args)
        self._cached_bounding_rect = None
        self._cached_bounding_rect_date = _UNSET_DATE

    #: Minimum interactive hit diameter (cm) so tiny seedlings remain clickable.
    _MIN_PLANT_HIT_DIAMETER_CM = 16.0

    def _growth_instance_sig(self) -> tuple[Any, ...]:
        """Cheap cache stamp of every ``plant_instance`` field that affects size."""
        meta = self._metadata
        instance = meta.get("plant_instance") if isinstance(meta, dict) else None
        if not isinstance(instance, dict):
            return (None, None, None, None, None, None, ())
        raw_obs = instance.get("size_observations")
        if isinstance(raw_obs, list):
            obs_sig: tuple[Any, ...] = tuple(
                (e.get("date"), e.get("height_cm"), e.get("spread_cm"))
                for e in raw_obs
                if isinstance(e, dict)
            )
        else:
            obs_sig = ()
        return (
            instance.get("current_spread_cm"),
            instance.get("current_diameter_cm"),
            instance.get("current_height_cm"),
            instance.get("planting_date"),
            instance.get("target_spread_cm"),
            instance.get("target_height_cm"),
            obs_sig,
        )

    def _is_growth_driven(self) -> bool:
        """True when timeline growth controls this plant's canopy size (#1309)."""
        if not is_plant_type(self.object_type):
            return False
        meta = self._metadata
        if not isinstance(meta, dict):
            return False
        species = meta.get("plant_species")
        species_dict = species if isinstance(species, dict) else None
        scene = self.scene()
        day = (getattr(scene, "drawn_plan_date", None) if scene is not None else None) or date.today()
        return resolve_plant_display_size(
            species_dict, meta, day, getattr(self.object_type, "name", "")
        ).growth_driven

    def _is_size_locked_by_details(self) -> bool:
        """True when Plant Details (growth curve, static measurement, or pruning cap)
        governs the displayed canopy diameter so 2D resize handles must not fight it (#1309)."""
        if not is_plant_type(self.object_type):
            return False
        meta = self._metadata
        if not isinstance(meta, dict):
            return False
        species = meta.get("plant_species")
        species_dict = species if isinstance(species, dict) else None
        scene = self.scene()
        day = (getattr(scene, "drawn_plan_date", None) if scene is not None else None) or date.today()
        return resolve_plant_display_size(
            species_dict, meta, day, getattr(self.object_type, "name", "")
        ).spread_locked_by_details

    def _visual_rect(self) -> QRectF:
        """Ellipse rect matching the painted canopy (or ``rect()`` for non-plants)."""
        rect = self.rect()
        if not is_plant_type(self.object_type):
            return rect
        diameter = self._visual_plant_diameter_cm(rect.width())
        if abs(diameter - rect.width()) < 1e-6:
            return rect
        half = diameter / 2.0
        center = rect.center()
        return QRectF(center.x() - half, center.y() - half, diameter, diameter)

    def shape(self) -> QPainterPath:
        """Hit-test against the visible plant canopy rather than a stale/oversized rect."""
        if not is_plant_type(self.object_type):
            return super().shape()
        rect = self.rect()
        diameter = max(
            self._visual_plant_diameter_cm(rect.width()),
            self._MIN_PLANT_HIT_DIAMETER_CM,
        )
        half = diameter / 2.0
        center = rect.center()
        path = QPainterPath()
        path.addEllipse(QRectF(center.x() - half, center.y() - half, diameter, diameter))
        return path

    def show_resize_handles(self) -> None:
        """Hide resize handles when Plant Details governs a plant's canopy size (#1309)."""
        if is_plant_type(self.object_type) and self._is_size_locked_by_details():
            self.hide_resize_handles()
            return
        super().show_resize_handles()

    def _update_resize_handle_visibility(self) -> None:
        if is_plant_type(self.object_type) and self._is_size_locked_by_details():
            self.hide_resize_handles()
            return
        super()._update_resize_handle_visibility()

    def refresh_growth_visuals(self) -> None:
        """Sync bounding rect, selection handles and annotations after growth edits or date moves."""
        self.prepareGeometryChange()
        if self.isSelected():
            if is_plant_type(self.object_type) and self._is_size_locked_by_details():
                self.hide_resize_handles()
            else:
                self.show_resize_handles()
            self._update_circle_annotations()
        self.update()

    def boundingRect(self) -> QRectF:
        """Return bounding rect, expanded for plant SVG overflow, shadow, and companion ring."""
        plan_date = getattr(self.scene(), "drawn_plan_date", None)
        sig = self._growth_instance_sig()
        if (
            self._cached_bounding_rect is not None
            and self._cached_bounding_rect_date == plan_date
            and self._cached_bounding_rect_sig == sig
        ):
            return self._cached_bounding_rect

        base = super().boundingRect()
        if is_plant_type(self.object_type):
            rect = self.rect()
            diameter = self._visual_plant_diameter_cm(rect.width())
            mature_overflow = rect.width() * (self._PLANT_FILL_SCALE - 1.0) / 2.0
            grown_overflow = (diameter * self._PLANT_FILL_SCALE - rect.width()) / 2.0
            overflow = max(mature_overflow, grown_overflow)
            base = base.adjusted(-overflow, -overflow, overflow, overflow)
        m = self._shadow_margin()
        if m > 0:
            base = base.adjusted(-m, -m, m, m)
        if self._companion_highlight is not None:
            h = self._HIGHLIGHT_MARGIN
            base = base.adjusted(-h, -h, h, h)
        if self._antagonist_warning and is_plant_type(self.object_type):
            s = min(self._radius * 0.45, self._WARNING_MAX_SIZE)
            overflow = s * 0.3
            base = base.adjusted(0, 0, overflow, overflow)
        spacing_r = self._painted_spacing_ring_cm()
        if spacing_r is not None:
            extra = max(0.0, spacing_r - self._radius) + self._SPACING_RING_MAX_CM
            base = base.adjusted(-extra, -extra, extra, extra)
        if is_plant_type(self.object_type):
            hit_half = self._MIN_PLANT_HIT_DIAMETER_CM / 2.0
            center = self.rect().center()
            base = base.united(
                QRectF(
                    center.x() - hit_half,
                    center.y() - hit_half,
                    self._MIN_PLANT_HIT_DIAMETER_CM,
                    self._MIN_PLANT_HIT_DIAMETER_CM,
                )
            )
        self._cached_bounding_rect = QRectF(base)
        self._cached_bounding_rect_date = plan_date
        self._cached_bounding_rect_sig = sig
        return base

    def grid_cover_path(self) -> QPainterPath:
        """A plant covers what its sprite covers: the leaves reach past the circle."""
        if not is_plant_type(self.object_type):
            return super().grid_cover_path()
        rect = self.rect()
        radius = self._visual_plant_diameter_cm(rect.width()) * self._PLANT_FILL_SCALE / 2.0
        path = QPainterPath()
        path.addEllipse(rect.center(), radius, radius)
        return path

    @property
    def _needs_live_spacing_paint(self) -> bool:
        """Warning arcs read other items' editing geometry on every paint."""
        return self._spacing_circles_visible and self._spacing_overlap == "overlap"

    def _painted_spacing_ring_cm(self) -> float | None:
        """Radius of the spacing ring this plant shows right now, or ``None``.

        The ring is shown for a plant that is too close to a neighbour (the
        warning) and for the selected plant (the planning aid). A plant whose
        spacing is fine and that is not selected shows nothing: a good state
        needs no mark on the plan (#786). ``core.plant_sizing`` resolves the
        radius (override > pruning cap > species max) and hides a ring only
        when it would sit inside the currently visible canopy (#1309).
        """
        if not self._spacing_circles_visible or not is_plant_type(self.object_type):
            return None
        selected = self.isSelected()
        if not (selected or self._spacing_overlap == "overlap"):
            return None
        meta = self._metadata
        species = meta.get("plant_species") if isinstance(meta, dict) else None
        sp_sig = (
            (
                id(species),
                species.get("max_spread_cm"),
                species.get("min_spacing_cm"),
            )
            if isinstance(species, dict)
            else None
        )
        visual_r = self._visual_plant_diameter_cm(self.rect().width()) / 2.0
        key = (
            self._spacing_circles_visible,
            self._spacing_overlap,
            selected,
            self._radius,
            visual_r,
            self._spacing_radius_cm,
            sp_sig,
            self._growth_instance_sig(),
            self.object_type,
        )
        if self._cached_spacing_ring_cm is not _UNSET_RING and self._cached_spacing_ring_cm_key == key:
            return self._cached_spacing_ring_cm  # type: ignore[no-any-return]
        result = sizing_for_item(self).spacing_ring_radius_for_visual_cm(visual_r)
        self._cached_spacing_ring_cm = result
        self._cached_spacing_ring_cm_key = key
        return result

    def _spacing_ring_data(
        self, spacing_r: float
    ) -> tuple[tuple[tuple[float, float], ...], QPainterPath]:
        """Return cached ``(arcs, path)`` for the spacing ring in item coordinates."""
        rect = self.rect()
        selected = self.isSelected()
        conflicts = () if selected else self._spacing_conflicts
        pos = self.pos()
        key: tuple[Any, ...] = (
            spacing_r,
            rect.x(),
            rect.y(),
            rect.width(),
            rect.height(),
            selected,
            conflicts,
            pos.x(),
            pos.y(),
            self.rotation(),
        )
        cached = self._cached_spacing_ring
        if cached is not None and cached[0] == key:
            return cached[1], cached[2]

        center = rect.center()
        ring = QRectF(
            center.x() - spacing_r, center.y() - spacing_r, spacing_r * 2.0, spacing_r * 2.0
        )
        path = QPainterPath()
        arcs: list[tuple[float, float]] = []
        if not selected and conflicts:
            neighbours = []
            for x, y, radius in conflicts:
                local = self.mapFromScene(QPointF(x, y))
                neighbours.append((local.x(), local.y(), radius))
            arcs = spacing_conflict_arcs((center.x(), center.y()), spacing_r, neighbours)
        if not arcs or arcs == [(0.0, 360.0)]:
            path.addEllipse(ring)
            arcs_tuple: tuple[tuple[float, float], ...] = ()
        else:
            for start, span in arcs:
                # QPainterPath measures angles the other way round in these
                # coordinates (its "counter-clockwise" assumes y pointing down).
                path.arcMoveTo(ring, -start)
                path.arcTo(ring, -start, -span)
            arcs_tuple = tuple(arcs)
        self._cached_spacing_ring = (key, arcs_tuple, path)
        return arcs_tuple, path

    def _spacing_ring_path(self, spacing_r: float) -> QPainterPath:
        """The part of the spacing ring to draw, in item coordinates.

        The selected plant shows its whole ring. An unselected plant that is
        too close to a neighbour shows only the arcs of its ring that lie
        inside that neighbour's ring, so the mark sits on the crowded spot
        (``core.plant_sizing.spacing_conflict_arcs``). When the two rings do
        not meet in the plane (a trellis measures along its bar only) the
        whole ring is the mark.
        """
        return self._spacing_ring_data(spacing_r)[1]

    def _paint_spacing_ring(self, painter: QPainter, spacing_r: float) -> None:
        """Draw the spacing ring: a dashed line in the state's colour on a light casing."""
        arcs, path = self._spacing_ring_data(spacing_r)
        if self._spacing_overlap == "overlap":
            color = self._SPACING_COLOR_OVERLAP
        elif self._spacing_overlap == "ideal":
            color = self._SPACING_COLOR_IDEAL
        else:
            color = self._SPACING_COLOR_NEUTRAL
        # Pixels per plan unit at this paint (the view's zoom, an export's
        # scale): the stroke keeps its width on screen up to the cap.
        lod = QStyleOptionGraphicsItem.levelOfDetailFromTransform(painter.worldTransform())
        px = 1.0 / lod if lod > 0 else 1.0
        width = min(self._SPACING_RING_PX * px, self._SPACING_RING_MAX_CM)
        casing_width = min(self._SPACING_CASING_PX * px, self._SPACING_RING_MAX_CM)

        def _draw_vector(p: QPainter) -> None:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setBrush(Qt.BrushStyle.NoBrush)
            casing = QPen(self._SPACING_CASING_COLOR)
            casing.setWidthF(casing_width)
            p.setPen(casing)
            p.drawPath(path)
            pen = QPen(color)
            pen.setWidthF(width)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            pen.setDashPattern(list(self._SPACING_DASH_PATTERN))
            p.setPen(pen)
            p.drawPath(path)

        painter.save()
        if self._needs_live_spacing_paint:
            live_items = getattr(self.scene(), "_live_spacing_ring_items", None)
            if live_items is not None:
                live_items.add(self)
        self._clip_spacing_ring_away_from_edit_handles(painter)
        _draw_vector(painter)
        painter.restore()

    def _clip_spacing_ring_away_from_edit_handles(self, painter: QPainter) -> None:
        """A higher-z tree must not paint warning arcs through another edit target.

        Labels have their own final pass; drag handles and vertex annotations
        remain children. Exclude their actual device bounds from the ring,
        including the screen-sized antialias margin, without walking the plan.
        """
        scene = self.scene()
        if scene is None:
            return
        if not scene.selectedItems():
            return
        world = painter.worldTransform()
        inverse, invertible = world.inverted()
        if not invertible:
            return
        scene_to_device = self.sceneTransform().inverted()[0] * world
        covers = getattr(scene, "edit_decoration_covers", None)
        if covers is None:
            return
        excluded = covers(scene_to_device)
        if excluded.isEmpty():
            return
        # Cull the shared device path to this ring before transforming it back
        # to item coordinates. Do not walk every selected subtree per plant.
        interest = QPainterPath()
        interest.addRect(world.mapRect(self.boundingRect()))
        excluded = excluded.intersected(interest)
        if excluded.isEmpty():
            return
        clipped_items = getattr(scene, "_clipped_spacing_ring_items", None)
        if clipped_items is not None:
            clipped_items.add(self)
        clip = QPainterPath()
        clip.addRect(self.boundingRect())
        clip = clip.subtracted(inverse.map(excluded))
        painter.setClipPath(clip, Qt.ClipOperation.IntersectClip)

    def _visual_plant_diameter_cm(self, footprint_diameter: float) -> float:
        """The diameter (cm) the plant's canopy renders at the plan date (#299, #1309).

        Resolves the growth-curve spread when observations exist, else the
        optional per-plant pruning/target spread, else ``footprint_diameter``.
        """
        meta = self.metadata
        if not isinstance(meta, dict):
            return footprint_diameter
        species = meta.get("plant_species")
        species_dict = species if isinstance(species, dict) else None
        scene = self.scene()
        day = (getattr(scene, "drawn_plan_date", None) if scene is not None else None) or date.today()
        inst_sig = self._growth_instance_sig()
        sp_sig = (
            (
                id(species_dict),
                species_dict.get("max_spread_cm"),
                species_dict.get("max_height_cm"),
                species_dict.get("days_to_maturity_min"),
                species_dict.get("days_to_maturity_max"),
                species_dict.get("growth_rate"),
                species_dict.get("cycle"),
            )
            if species_dict is not None
            else None
        )
        key = (
            footprint_diameter,
            day,
            sp_sig,
            inst_sig,
            self.object_type,
        )
        if self._cached_visual_diameter is not None and self._cached_visual_diameter_key == key:
            return self._cached_visual_diameter
        resolved = resolve_plant_display_size(
            species_dict,
            meta,
            day,
            getattr(self.object_type, "name", ""),
            fallback_spread_cm=footprint_diameter,
        )
        result = (
            resolved.spread_cm
            if resolved.spread_cm is not None
            else footprint_diameter
        )
        self._cached_visual_diameter = result
        self._cached_visual_diameter_key = key
        return result

    def refresh_plant_season(self) -> None:
        """Advance the date stamp without discarding an unchanged device cache."""
        previous = self._cached_plant_season
        current = self._plant_season()
        if previous is None or previous[1] != current:
            self.update()

    def _plant_season(self) -> SpriteSeason | None:
        scene = self.scene()
        day = getattr(scene, "drawn_plan_date", None)
        if day is None or self.object_type is None:
            return None
        location = getattr(scene, "plant_location", None)
        metadata = self.metadata if isinstance(self.metadata, dict) else {}
        species = metadata.get("plant_species")
        species = species if isinstance(species, dict) else {}
        instance = metadata.get("plant_instance")
        # As for the tint, recipe edits replace the override dict. Keep its
        # reference so a repeated paint never has to validate the recipe.
        key = (day, self.object_type, self._plant_species, self._plant_category,
               getattr(scene, "plant_location_revision", 0), species.get("harvest_start"),
               species.get("harvest_end"), species.get("anchor"), species.get("traits3d_override"),
               instance.get("traits3d_override") if isinstance(instance, dict) else None)
        cached = self._cached_plant_season
        if (cached is not None and cached[0][:-2] == key[:-2]
                and cached[0][-2] is key[-2] and cached[0][-1] is key[-1]):
            return cached[1]
        season = sprite_season(
            self.object_type, self._plant_species, self._plant_category, metadata, day, location)
        self._cached_plant_season = key, season
        return season

    def _plant_tint(self) -> QColor | None:
        """The wash over the plant sprite: the canopy colour of an overridden 3D-recipe
        palette (FR-RECIPE-07) while the fill is still the type's default; else the fill.

        A plant is built with its type's default fill. The fill colour's style command
        records ``metadata["fill_color_explicit"]`` whenever the user (or an agent)
        chooses a colour, so choosing exactly the type's default still wins over the
        recipe (#1215); a fill that differs from the default wins as before.

        Called from ``paint`` (§8.9.14: paint state is kept, never rebuilt in a paint), so
        the answer is cached against a cheap stamp of everything it reads - the fill, the
        type, the species/category, the explicit marker, and the two override dicts BY
        IDENTITY (the recipe command always installs a fresh dict, and the stamp holds the
        references so an id cannot be reused). A change to any of them recomputes on the
        next paint.
        """
        metadata = getattr(self, "metadata", None)
        meta = metadata if isinstance(metadata, dict) else {}
        species = meta.get("plant_species")
        instance = meta.get("plant_instance")
        sp_override = species.get("traits3d_override") if isinstance(species, dict) else None
        in_override = instance.get("traits3d_override") if isinstance(instance, dict) else None
        fill = self.fill_color
        explicit = bool(meta.get("fill_color_explicit"))
        stamp = (
            fill.rgba() if fill is not None else None,
            self.object_type,
            self._plant_species,
            self._plant_category,
            bool(species or instance),
            explicit,
            sp_override,
            in_override,
        )
        cached = self._tint_cache
        if (
            cached is not None
            and cached[0][:6] == stamp[:6]
            and cached[0][6] is stamp[6]
            and cached[0][7] is stamp[7]
        ):
            return cached[1]
        tint = self._compute_plant_tint(fill, meta, sp_override, in_override)
        self._tint_cache = (stamp, tint)
        return tint

    def _compute_plant_tint(
        self,
        fill: QColor | None,
        meta: dict[str, Any],
        sp_override: Any,
        in_override: Any,
    ) -> QColor | None:
        default = get_style(self.object_type).fill_color if self.object_type else None
        explicit = bool(meta.get("fill_color_explicit"))
        if fill is not None and (
            explicit or not (default is not None and fill.rgba() == default.rgba())
        ):
            return fill
        if not (meta.get("plant_species") or meta.get("plant_instance")):
            return fill
        from open_garden_planner.core.plant_art.recipe_edit import recipe_tint_hex

        category = self._plant_category
        hex_color = recipe_tint_hex(
            self.object_type.name if self.object_type is not None else "",
            self._plant_species,
            category.name if category is not None else None,
            sp_override,
            in_override,
        )
        return QColor(hex_color) if hex_color else fill

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        """Paint the circle item.

        For plant types (TREE, SHRUB, PERENNIAL), renders an illustrated
        SVG plant shape instead of a flat colored ellipse. The SVG is
        scaled up slightly so its organic edges touch/fill the circle
        boundary rather than floating inside it.

        For non-plant circles, delegates to the default ellipse painting.
        """
        rect = self.rect()
        is_plant = is_plant_type(self.object_type)
        # Resolved once and reused by both the decorative drop-shadow below
        # and the SVG render further down -- computing it twice risked the
        # two disagreeing, which is exactly how a prior cut of this left the
        # drop-shadow drawn at the full mature footprint while the icon
        # shrank (a young plant rendered as a large grey disc with a tiny
        # sprite inside it, #299 review). Equals rect.width() when there is
        # no growth data, so this is a no-op for every non-growth plant and
        # every non-plant circle.
        diameter = self._visual_plant_diameter_cm(rect.width()) if is_plant else rect.width()
        season = self._plant_season() if is_plant else None

        # Draw painted shadow before the item itself
        if self._shadows_enabled and (season is None or (season.foliage and not season.sparse)):
            painter.save()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.SHADOW_COLOR)
            if is_plant and diameter != rect.width():
                half = diameter / 2.0
                center = rect.center()
                shadow_rect = QRectF(
                    center.x() - half, center.y() - half, diameter, diameter
                ).translated(self.SHADOW_OFFSET_X, self.SHADOW_OFFSET_Y)
            else:
                shadow_rect = rect.translated(self.SHADOW_OFFSET_X, self.SHADOW_OFFSET_Y)
            painter.drawEllipse(shadow_rect)
            painter.restore()

        if is_plant:
            # Render at a larger size so organic shapes fill the circle
            render_diameter = diameter * self._PLANT_FILL_SCALE

            # Centered on the footprint rect regardless of how far
            # render_diameter has diverged from it (a young plant's icon
            # can now be considerably smaller than the footprint, #298
            # follow-up) -- equivalent to the old overflow-based offset
            # when diameter == rect.width(), see _visual_plant_diameter_cm.
            center = rect.center()
            draw_rect = QRectF(
                center.x() - render_diameter / 2.0,
                center.y() - render_diameter / 2.0,
                render_diameter,
                render_diameter,
            )
            # The sprite is rasterised at the painter's own resolution (#785):
            # paint_plant asks core.raster_resolution, this item states cm only.
            if paint_plant(
                painter,
                draw_rect,
                object_type=self.object_type,
                item_id=str(self._item_id),
                species=self._plant_species,
                category=self._plant_category,
                tint_color=self._plant_tint(),
                season=season,
            ):

                # Draw selection highlight around the visible canopy (#1309)
                canopy_rect = QRectF(
                    center.x() - diameter / 2.0,
                    center.y() - diameter / 2.0,
                    diameter,
                    diameter,
                )
                if self.isSelected():
                    pen = QPen(QColor(0, 120, 215, 180))
                    pen.setWidthF(2.0)
                    pen.setStyle(Qt.PenStyle.DashLine)
                    painter.setPen(pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawEllipse(canopy_rect)

                # The diagnostic decorations below are left out of a picture of
                # the plan (CanvasScene.set_diagnostic_overlays_visible, #786).
                if not self._diagnostics_painted():
                    return

                # Draw spacing ring (behind companion ring)
                spacing_r = self._painted_spacing_ring_cm()
                if spacing_r is not None:
                    self._paint_spacing_ring(painter, spacing_r)

                # Draw companion planting highlight ring
                if self._companion_highlight is not None:
                    ring_color = (
                        QColor(80, 200, 80, 210)
                        if self._companion_highlight == "beneficial"
                        else QColor(220, 60, 60, 210)
                    )
                    ring_pen = QPen(ring_color)
                    ring_pen.setWidthF(self._HIGHLIGHT_STROKE_WIDTH)
                    painter.setPen(ring_pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    gap = self._HIGHLIGHT_STROKE_WIDTH / 2.0
                    painter.drawEllipse(canopy_rect.adjusted(-gap, -gap, gap, gap))

                # Draw permanent antagonist-neighbour warning badge (top-right corner).
                # Canvas Y is flipped by the view: positive item-Y = visually UP.
                # So visual top-right = (rect.right(), rect.bottom()) in item coords.
                if self._antagonist_warning:
                    s = min(self._radius * 0.45, self._WARNING_MAX_SIZE)
                    h = s * 0.866  # equilateral triangle height
                    # Badge centre: slightly inside the visual top-right of the circle
                    cx = rect.right() - s * 0.3
                    cy = rect.bottom() - s * 0.3
                    # Equilateral triangle pointing upward (apex at larger Y = visually higher)
                    triangle = [
                        QPointF(cx, cy + h * 0.55),           # apex (visually top)
                        QPointF(cx + s * 0.5, cy - h * 0.45), # base-right (visually bottom)
                        QPointF(cx - s * 0.5, cy - h * 0.45), # base-left (visually bottom)
                    ]
                    painter.save()
                    painter.setBrush(QColor(255, 200, 0, 230))
                    warn_pen = QPen(QColor(180, 90, 0, 230))
                    warn_pen.setWidthF(s * 0.08)
                    painter.setPen(warn_pen)
                    painter.drawPolygon(*triangle)
                    # "!" mark: bar + dot using filled rectangles/ellipses
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(110, 50, 0, 240))
                    bar_w = s * 0.09
                    bar_h = s * 0.27
                    # Bar: centred in upper portion of triangle (positive Y = visually up)
                    bar_bot = cy + h * 0.07
                    painter.drawRect(QRectF(cx - bar_w / 2, bar_bot, bar_w, bar_h))
                    # Dot: below the bar (more negative Y = visually down)
                    dot_r = bar_w * 0.75
                    painter.drawEllipse(QPointF(cx, bar_bot - dot_r * 2.2), dot_r, dot_r)
                    painter.restore()
                return

        if is_furniture_type(self.object_type):
            rect = self.rect()
            # Upright (the canvas/export Y-flip undone, #308) and at the
            # painter's own resolution (#785) — both are paint_furniture's.
            if paint_furniture(painter, rect, self.object_type):
                # Draw selection highlight
                if self.isSelected():
                    pen = QPen(QColor(0, 120, 215, 180))
                    pen.setWidthF(2.0)
                    pen.setStyle(Qt.PenStyle.DashLine)
                    painter.setPen(pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawEllipse(rect)
                return

        # Fall back to standard ellipse painting for non-plant/furniture circles
        # (the fill tile at the painter's resolution, #785)
        paint_shape(self, painter, option, widget, super().paint)

        self.paint_ground_overlays(painter)

        # Crop-rotation status is a soil-bed diagnostic (#842).
        if is_bed_type(self.object_type) and self._rotation_status is not None:
            rotation_path = QPainterPath()
            rotation_path.addEllipse(self.rect().adjusted(2.0, 2.0, -2.0, -2.0))
            self._draw_rotation_status_border(painter, rotation_path)

        # Draw soil mismatch border for circular beds (US-12.10d)
        self._draw_soil_mismatch_border(painter)

        # Container over-capacity badge (US-C3)
        self._draw_capacity_badge(painter)

    @property
    def center(self) -> QPointF:
        """Get circle center point."""
        return self._center

    @property
    def radius(self) -> float:
        """Get circle radius."""
        return self._radius

    def set_radius_centered(self, new_radius: float) -> None:
        """Resize the circle to ``new_radius`` while keeping its scene center fixed.

        Used when applying a database species so the drawn footprint adopts the
        plant's real size (diameter == ``max_spread_cm``) without drifting on the
        canvas (issue #213). No-op when the radius is unchanged or non-positive.

        Keeps the codebase's circle invariant intact: ``transformOriginPoint ==
        center == rect.center()``. The serializer stores a circle's centre as
        ``pos + center`` (rotation is a separate angle pivoting on the centre), so
        the rotation origin **must** track the new centre — otherwise a rotated
        plant resized here would save a displaced ``center_x/center_y`` and drift
        on reload (and jump on the next rotation).

        This keeps the *visual* centre (``mapToScene(rect().center())``) fixed
        and snaps the serialized ``pos + center`` to it. Since #219 the rotation
        pivot is always ``rect().center()`` (no longer the asymmetric
        ``boundingRect().center()`` for a badged plant), so the two no longer
        diverge beforehand and this resize simply preserves an already-consistent
        centre.
        """
        if new_radius <= 0 or abs(new_radius - self._radius) < 1e-6:
            return
        # Centre of the current circle in the PARENT frame, the frame pos() lives in
        # (the scene for a top-level plant, its group's frame for a group member;
        # PF-CAN-81, #825). Correct under any rotation.
        scene_center = self.mapToParent(self.rect().center())
        diameter = new_radius * 2
        new_center = QPointF(new_radius, new_radius)
        # Keep the scene centre fixed: the centre-anchor case of the shared
        # rotation-aware primitive (#218). It calls prepareGeometryChange(),
        # applies the rect, re-pins the rotation origin onto the new centre,
        # and repositions so the centre stays put — the pos + center invariant.
        resize_rect_item_keeping_anchor(
            self, QRectF(0, 0, diameter, diameter), scene_center, new_center
        )
        self._center = new_center
        self._radius = new_radius
        if hasattr(self, "update_resize_handles"):
            self.update_resize_handles()
        self._update_circle_annotations()
        self._update_area_label()
        self.update()

    def itemChange(
        self,
        change: QGraphicsItem.GraphicsItemChange,
        value: Any,
    ) -> Any:
        """Handle item state changes.

        Shows/hides resize and rotation handles based on selection state.
        """
        self.handle_item_change(change, value)
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedChange:
            if value:  # Being selected
                self.show_resize_handles()
                self.show_rotation_handle()
                self._show_circle_annotations()
            else:  # Being deselected
                self.hide_resize_handles()
                self.hide_rotation_handle()
                self._hide_circle_annotations()
        elif change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            self._cached_spacing_ring = None
            self._update_circle_annotations()
            self._update_area_label()
        elif change in (
            QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged,
            QGraphicsItem.GraphicsItemChange.ItemSceneHasChanged,
        ):
            if (
                change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged
                and self._spacing_circles_visible
                and is_plant_type(self.object_type)
            ):
                self.prepareGeometryChange()
            else:
                self._cached_bounding_rect = None
                self._cached_bounding_rect_date = _UNSET_DATE
                self._cached_visual_diameter = None
                self._cached_spacing_ring_cm = _UNSET_RING
            self._cached_spacing_ring = None
        elif change == QGraphicsItem.GraphicsItemChange.ItemSceneChange and value is None:
            self.remove_rotation_handle()

        return super().itemChange(change, value)

    def _compute_area_cm2(self) -> float | None:
        import math
        return math.pi * self.radius ** 2

    def _show_circle_annotations(self) -> None:
        """Show diameter and center coordinate annotations."""
        rect = self._visual_rect()
        diameter_cm = rect.width()
        center_item = QPointF(rect.x() + rect.width() / 2, rect.y() + rect.height() / 2)
        center_scene = self.mapToScene(center_item)

        # Center coordinate label
        if self._center_label is None:
            self._center_label = AnnotationLabel(self)
        self._center_label.set_text(_format_coordinate(center_scene.x(), center_scene.y()))
        self._center_label.show()

        # Diameter label
        if self._diameter_label is None:
            self._diameter_label = AnnotationLabel(self)
        self._diameter_label.set_text(f"\u2300 {_format_edge_length(diameter_cm)}")
        self._diameter_label.show()
        self._layout_circle_annotations()

    # Screen pixels between the right-edge handle and the annotation labels,
    # and between the two labels.
    _ANNOTATION_HANDLE_GAP_PX = 12.0
    _ANNOTATION_STACK_GAP_PX = 3.0

    def _layout_circle_annotations(self) -> None:
        """Stack the position and diameter labels beside the right edge.

        Both hang on ONE anchor (the right-edge midpoint) and are stacked in
        screen pixels, so they cannot run into each other at any zoom. Before
        #790 the position label was anchored at the centre and the diameter
        label at the edge: on a plant narrower on screen than the position
        text the two overlapped.
        """
        if self._center_label is None or self._diameter_label is None:
            return
        rect = self._visual_rect()
        right_mid = QPointF(rect.right(), rect.y() + rect.height() / 2)
        position_h = self._center_label.plate_size().height()
        diameter_h = self._diameter_label.plate_size().height()
        top = -(position_h + self._ANNOTATION_STACK_GAP_PX + diameter_h) / 2.0
        pad = 3.0  # the plate reaches one padding up and left of the label's origin
        x = self._ANNOTATION_HANDLE_GAP_PX + pad
        self._center_label.setPos(right_mid)
        self._center_label.set_screen_offset(x, top + pad)
        self._diameter_label.setPos(right_mid)
        self._diameter_label.set_screen_offset(
            x, top + position_h + self._ANNOTATION_STACK_GAP_PX + pad
        )

    def _hide_circle_annotations(self) -> None:
        """Hide diameter and center coordinate annotations."""
        if self._center_label is not None:
            self._center_label.hide()
        if self._diameter_label is not None:
            self._diameter_label.hide()

    def _update_circle_annotations(self) -> None:
        """Update annotations after resize."""
        if self._center_label is None or not self._center_label.isVisible():
            return

        rect = self._visual_rect()
        diameter_cm = rect.width()
        center_item = QPointF(rect.x() + rect.width() / 2, rect.y() + rect.height() / 2)
        center_scene = self.mapToScene(center_item)

        self._center_label.set_text(_format_coordinate(center_scene.x(), center_scene.y()))
        if self._diameter_label is not None:
            self._diameter_label.set_text(f"\u2300 {_format_edge_length(diameter_cm)}")
        self._layout_circle_annotations()

    def _constrain_resize_size(
        self,
        new_width: float,
        new_height: float,
        *,
        width_driven: bool,
        height_driven: bool,
    ) -> tuple[float, float]:
        """Square the resize rect so the circle stays circular and tracks the cursor.

        Interactive-resize hook (``ResizeHandle._apply_resize``). The diameter
        follows whichever axis the dragged handle drives so the handle tracks
        the cursor: a corner handle reaches the farther axis (``max``), an edge
        handle follows its own axis (so a side handle can grow *or* shrink the
        circle — the old ``min(w, h)`` capped growth). #218 follow-up.
        """
        if width_driven and height_driven:
            diameter = max(new_width, new_height)
        elif width_driven:
            diameter = new_width
        elif height_driven:
            diameter = new_height
        else:
            # Unreachable for the 8 handle positions (each drives ≥1 axis);
            # guards a hypothetical future centre handle.
            diameter = self._radius * 2.0
        diameter = max(diameter, MINIMUM_SIZE_CM)
        return diameter, diameter

    def _after_resize_geometry(self) -> None:
        """Sync circle bookkeeping after the shared primitive set rect/pos/origin.

        Interactive-resize hook. The geometry (rect, position, transform origin)
        is already applied; this updates the derived ``_center``/``_radius``,
        the dimension feedback, handles, labels and annotations.
        """
        r = self.rect()
        # #657: the shared resize primitive keeps the rect's local origin (the
        # handle path rebuilds QRectF(init_rect.x(), init_rect.y(), w, h)), and a
        # circle's rect normally starts at ``center - radius``.  ``width / 2``
        # assumed origin (0, 0), so an interactive resize stored a displaced
        # centre that the visible drawing did not share: the serializer wrote it,
        # the object jumped on reload, and shadows / 3D footprints read it.
        self._center = r.center()
        self._radius = r.width() / 2.0
        # Single dimension readout: the circle annotates its own diameter ("Ø")
        # when annotations are visible, so only fall back to the handle's
        # width×height box when they are not (avoids the double label, #218).
        annotations_visible = (
            self._center_label is not None and self._center_label.isVisible()
        )
        if (
            not annotations_visible
            and hasattr(self, '_dimension_display')
            and self._dimension_display is not None
        ):
            self._dimension_display.update_dimensions(
                r.width(), r.height(), self.mapToScene(r.bottomRight())
            )
        self.update_resize_handles()
        self._position_label()
        self._update_area_label()
        self._update_circle_annotations()

    def _on_resize_end(
        self,
        initial_rect: QRectF | None,
        initial_pos: QPointF | None,
    ) -> None:
        """Called when resize operation completes. Registers undo command."""
        if initial_rect is None or initial_pos is None:
            return

        scene = self.scene()
        if scene is None or not hasattr(scene, 'get_command_manager'):
            return

        command_manager = scene.get_command_manager()
        if command_manager is None:
            return

        # Get current geometry
        current_rect = self.rect()
        current_pos = self.pos()

        # Only register command if geometry actually changed
        if (initial_rect == current_rect and initial_pos == current_pos):
            return

        from open_garden_planner.core.commands import ResizeItemCommand

        # US-D2.2: the canonical apply path, shared with the properties panel
        # and the Agent API's resize_object (ui.canvas.geometry_apply). It does
        # exactly what this local closure used to — prepareGeometryChange,
        # setRect, the #218 origin re-pin, setPos, handles + label — but there
        # is now only one copy of it to keep correct.
        from open_garden_planner.ui.canvas.geometry_apply import (
            apply_rect_like_geometry,
        )

        apply_geometry = apply_rect_like_geometry

        old_geometry = {
            'rect_x': initial_rect.x(),
            'rect_y': initial_rect.y(),
            'width': initial_rect.width(),  # Circles have equal width/height
            'height': initial_rect.height(),
            'center_x': initial_rect.x() + initial_rect.width() / 2.0,
            'center_y': initial_rect.y() + initial_rect.height() / 2.0,
            'radius': initial_rect.width() / 2.0,
            'pos_x': initial_pos.x(),
            'pos_y': initial_pos.y(),
        }

        new_geometry = {
            'rect_x': current_rect.x(),
            'rect_y': current_rect.y(),
            'width': current_rect.width(),
            'height': current_rect.height(),
            'center_x': self._center.x(),
            'center_y': self._center.y(),
            'radius': self._radius,
            'pos_x': current_pos.x(),
            'pos_y': current_pos.y(),
        }

        command = ResizeItemCommand(
            self,
            old_geometry,
            new_geometry,
            apply_geometry,
            partner_resizes=self._equal_partner_resizes(),
        )

        # Add to undo stack without executing (geometry already applied). A bed
        # resize also re-decides which plants it holds, in the SAME undo step (#443).
        from open_garden_planner.core.commands import register_applied_with_membership

        register_applied_with_membership(scene, command_manager, command, self)

    def _on_rotation_end(self, initial_angle: float) -> None:
        """Called when rotation operation completes. Registers undo command."""
        # One implementation for every item type (issue #485): the command also
        # carries the partner corrections the live solver applied during the
        # gesture, so undo/redo move the angle and the partner together.
        from open_garden_planner.ui.canvas.geometry_apply import (
            register_rotation_command,
        )

        register_rotation_command(self, initial_angle)

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        """Handle double-click to edit label inline."""
        if event.button() == Qt.MouseButton.LeftButton:
            self.start_label_edit()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event: QGraphicsSceneContextMenuEvent) -> None:
        """Show context menu on right-click."""
        self.normalize_context_menu_selection()

        _ = QCoreApplication.translate
        menu = QMenu()

        group_actions = self.build_group_context_menu(menu)
        if group_actions.offered:
            menu.addSeparator()

        # Move to Layer submenu (hidden when project has only one layer)
        move_layer_menu = self._build_move_to_layer_menu(menu)

        # Arrange submenu (Bring to Front / Forward / Send Backward / Back)
        arrange_menu = self._build_arrange_menu(menu)

        # Change Type submenu
        from open_garden_planner.core.object_types import get_valid_types_for_shape
        change_type_menu = self._build_change_type_menu(menu, get_valid_types_for_shape("circle"))
        from open_garden_planner.ui.guild_actions import build_guild_actions

        build_guild_actions(menu, self)

        # Bed-specific actions are built centrally — see ADR-017 / §8.12.
        # Circles can also be plants; for plant-type circles we only offer the
        # pest/disease log (the bed builder otherwise covers it for bed types).
        from open_garden_planner.core.object_types import is_bed_type, is_plant_parent_type
        from open_garden_planner.ui.canvas.items.garden_item import BedMenuActions
        bed_actions = BedMenuActions()
        plant_pest_log_action = None
        plant_harvest_log_action = None
        if is_plant_parent_type(self.object_type):
            bed_actions = self.build_bed_context_menu(
                menu,
                grid_enabled=self._grid_enabled,
                supports_grid=False,
                supports_soil=is_bed_type(self.object_type),
            )
        else:
            menu.addSeparator()
            plant_pest_log_action = bind_action(
                _("CircleItem", "Log Pest/Disease…"),
                op="add_pest_log",
                parent=menu,
            )
            menu.addAction(plant_pest_log_action)
            plant_harvest_log_action = bind_action(
                _("CircleItem", "Log Harvest…"),
                op="add_harvest_record",
                parent=menu,
            )
            menu.addAction(plant_harvest_log_action)

        # Show Area toggle
        show_area_action = bind_action(
            _("CircleItem", "Show Area"), op="set_object_properties", parent=menu
        )
        menu.addAction(show_area_action)
        show_area_action.setCheckable(True)
        show_area_action.setChecked(self._area_label_visible)

        menu.addSeparator()

        # Delete action
        delete_action = bind_action(_("CircleItem", "Delete"), op="delete_objects", parent=menu)
        menu.addAction(delete_action)

        menu.addSeparator()

        # Duplicate action
        from .common_menu import build_repeat_actions

        repeat_actions = build_repeat_actions(menu, "CircleItem")

        # Boolean operations (union supports two or more closed shapes; the
        # other operations stay a two-shape relation)
        boolean_union_action = None
        boolean_intersect_action = None
        boolean_subtract_action = None
        array_along_path_action = None
        selected = self.scene().selectedItems()
        if len(selected) >= 2:
            from open_garden_planner.ui.canvas.items.ellipse_item import EllipseItem
            from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem
            from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem
            from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem

            shape_types = (PolygonItem, RectangleItem, CircleItem, EllipseItem)
            if all(isinstance(s, shape_types) for s in selected):
                menu.addSeparator()
                _ = QCoreApplication.translate
                bool_menu = menu.addMenu(_("CircleItem", "Boolean"))
                boolean_union_action = bind_action(_("CircleItem", "Union"), op="boolean_objects", parent=bool_menu)
                bool_menu.addAction(boolean_union_action)
                if len(selected) == 2:
                    boolean_intersect_action = bind_action(_("CircleItem", "Intersect"), op="boolean_objects", parent=bool_menu)
                    bool_menu.addAction(boolean_intersect_action)
                    boolean_subtract_action = bind_action(_("CircleItem", "Subtract"), op="boolean_objects", parent=bool_menu)
                    bool_menu.addAction(boolean_subtract_action)
            if len(selected) == 2 and any(isinstance(s, PolylineItem) for s in selected):
                array_along_path_action = bind_action(
                    QCoreApplication.translate("CircleItem", "Array Along Path..."), op="create_array_along_path", parent=menu
                )
                menu.addAction(array_along_path_action)

        # Split along a two-click line (#664). The action dispatches through
        # the view and is disabled with its refusal reason as the tooltip.
        from .split_menu import build_split_action

        build_split_action(menu, self)

        # Execute menu and handle result
        menu.addSeparator()
        lock_action = self.build_lock_context_menu(menu)
        action = menu.exec(event.screenPos())

        if self.dispatch_group_action(action, group_actions):
            return
        if self.dispatch_lock_action(action, lock_action):
            return
        # Dispatch bed-specific actions via the shared mixin handler.
        if self.dispatch_bed_action(action, bed_actions):
            return

        if action == plant_pest_log_action and plant_pest_log_action is not None:
            scene = self.scene()
            if scene:
                views = scene.views()
                if views and hasattr(views[0], "request_pest_log"):
                    views[0].request_pest_log(str(self.item_id), self.name)
        elif action == plant_harvest_log_action and plant_harvest_log_action is not None:
            scene = self.scene()
            if scene:
                views = scene.views()
                if views and hasattr(views[0], "request_harvest_log"):
                    views[0].request_harvest_log(str(self.item_id), self.name)
        elif action == show_area_action:
            self.toggle_area_label()
        elif action == delete_action:
            from .common_menu import dispatch_delete_selection

            dispatch_delete_selection(self.scene())
        elif repeat_actions.dispatch(action, self.scene()):
            return
        elif action is not None and action in (
            boolean_union_action, boolean_intersect_action, boolean_subtract_action
        ):
            op_map = {
                boolean_union_action: "union",
                boolean_intersect_action: "intersect",
                boolean_subtract_action: "subtract",
            }
            scene = self.scene()
            if scene:
                for v in scene.views():
                    if hasattr(v, "boolean_operation"):
                        v.boolean_operation(op_map[action])
                        break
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

    def to_dict(self) -> dict:
        """Serialize the item to a dictionary for saving."""
        return {
            "type": "circle",
            "id": self.item_id,
            "center": {"x": self._center.x(), "y": self._center.y()},
            "radius": self._radius,
            "position": {"x": self.pos().x(), "y": self.pos().y()},
        }

    @classmethod
    def from_dict(cls, data: dict) -> "CircleItem":
        """Create a circle from a dictionary."""
        center = data["center"]
        item = cls(center["x"], center["y"], data["radius"])
        item.setPos(data["position"]["x"], data["position"]["y"])
        return item
