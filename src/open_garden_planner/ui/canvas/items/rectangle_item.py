"""Rectangle item for the garden canvas."""

import math
import uuid
from typing import Any, cast

from PyQt6.QtCore import QCoreApplication, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QKeyEvent, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsSceneContextMenuEvent,
    QGraphicsSceneMouseEvent,
    QMenu,
    QStyleOptionGraphicsItem,
    QWidget,
)

from open_garden_planner.core.fill_patterns import FillPattern, create_pattern_brush
from open_garden_planner.core.furniture_renderer import (
    is_furniture_type,
    paint_furniture,
    paints_picture,
)
from open_garden_planner.core.object_height import effective_height_cm
from open_garden_planner.core.object_types import (
    ObjectType,
    StrokeStyle,
    get_style,
    is_bed_type,
    is_ridge_bearing_type,
)
from open_garden_planner.core.roof_style import roof_style
from open_garden_planner.ui.canvas.roof_ridge_link import (
    linked_ridge,
    outline_polygon,
    ridge_points_local,
)
from open_garden_planner.ui.operations.binding import bind_action, declare_key

from .fill_paint import paint_shape
from .garden_item import GardenItemMixin
from .greenhouse_paint import paint_greenhouse
from .pergola_paint import paint_pergola
from .resize_handle import RectVertexEditMixin, ResizeHandlesMixin, RotationHandleMixin
from .roof_paint import paint_building_roof


def _show_properties_dialog(item: QGraphicsRectItem) -> None:
    """Show properties dialog for an item (imported locally to avoid circular import)."""
    from open_garden_planner.core.object_types import get_style
    from open_garden_planner.ui.dialogs import PropertiesDialog

    dialog = PropertiesDialog(item)
    if dialog.exec():
        # Apply name change
        if hasattr(item, 'name'):
            item.name = dialog.get_name()
            # Update the label if it exists
            if hasattr(item, '_update_label'):
                item._update_label()

        # Apply layer change — consolidated onto MoveToLayerCommand (issue
        # #338); z is derived from the scene's normalized stacking order,
        # not set directly here.
        if hasattr(item, 'layer_id'):
            new_layer_id = dialog.get_layer_id()
            if new_layer_id is not None and new_layer_id != item.layer_id:
                from open_garden_planner.core.commands import MoveToLayerCommand

                scene = item.scene()
                if scene is not None:
                    target_layer = (
                        scene.get_layer_by_id(new_layer_id)
                        if hasattr(scene, 'get_layer_by_id')
                        else None
                    )
                    layer_name = target_layer.name if target_layer else str(new_layer_id)
                    cmd = MoveToLayerCommand([item], new_layer_id, scene, layer_name)
                    command_manager = getattr(scene, '_command_manager', None)
                    if command_manager:
                        command_manager.execute(cmd)
                    else:
                        cmd.execute()
                else:
                    item.layer_id = new_layer_id

        # Apply object type change (updates styling)
        new_object_type = dialog.get_object_type()
        if new_object_type and hasattr(item, 'object_type'):
            item.object_type = new_object_type
            # Update to default styling for new type
            style = get_style(new_object_type)
            pen = item.pen()
            pen.setColor(style.stroke_color)
            pen.setWidthF(style.stroke_width)
            pen.setStyle(style.stroke_style.to_qt_pen_style())
            item.setPen(pen)
            # Apply pattern brush and store pattern
            if hasattr(item, 'fill_pattern'):
                item.fill_pattern = style.fill_pattern
            brush = create_pattern_brush(
                style.fill_pattern, style.fill_color, item.fill_transform
            )
            item.setBrush(brush)

        # Apply custom fill color and pattern (overrides type default)
        fill_color = dialog.get_fill_color()
        fill_pattern = dialog.get_fill_pattern()
        # Store the pattern and base color
        if hasattr(item, 'fill_pattern'):
            item.fill_pattern = fill_pattern
        if hasattr(item, 'fill_color'):
            item.fill_color = fill_color
        brush = create_pattern_brush(fill_pattern, fill_color, item.fill_transform)
        item.setBrush(brush)

        # Apply custom stroke properties (overrides type default)
        stroke_color = dialog.get_stroke_color()
        stroke_width = dialog.get_stroke_width()
        stroke_style = dialog.get_stroke_style()
        # Store stroke properties
        if hasattr(item, 'stroke_color'):
            item.stroke_color = stroke_color
        if hasattr(item, 'stroke_width'):
            item.stroke_width = stroke_width
        if hasattr(item, 'stroke_style'):
            item.stroke_style = stroke_style
        pen = item.pen()
        pen.setColor(stroke_color)
        pen.setWidthF(stroke_width)
        pen.setStyle(stroke_style.to_qt_pen_style())
        item.setPen(pen)


class RectangleItem(RectVertexEditMixin, RotationHandleMixin, ResizeHandlesMixin, GardenItemMixin, QGraphicsRectItem):
    """A rectangle shape on the garden canvas.

    Supports property object types with appropriate styling.
    Supports selection, movement, resizing, rotation, and vertex editing.
    """

    def __init__(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        object_type: ObjectType = ObjectType.GENERIC_RECTANGLE,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        fill_pattern: FillPattern | None = None,
        stroke_style: StrokeStyle | None = None,
        layer_id: uuid.UUID | None = None,
    ) -> None:
        """Initialize the rectangle item.

        Args:
            x: X coordinate of top-left corner
            y: Y coordinate of top-left corner
            width: Width of rectangle
            height: Height of rectangle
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
        QGraphicsRectItem.__init__(self, x, y, width, height)

        # Initialize resize, rotation, and vertex editing handles
        self.init_resize_handles()
        self.init_rotation_handle()
        self.init_rect_vertex_edit()

        self._setup_styling()
        self._setup_flags()
        self.initialize_label()

    @property
    def paints_sprite(self) -> bool:
        """A furniture rectangle is painted as an SVG sprite; a pergola by its own
        parametric painter (#769) — both are pictures, not fills
        (``GardenItemMixin.paints_sprite``)."""
        return paints_picture(self.object_type)

    def _setup_styling(self) -> None:
        """Configure visual appearance based on object type."""
        style = get_style(self.object_type) if self.object_type else get_style(ObjectType.GENERIC_RECTANGLE)

        # An explicit tool-shed roof uses the stored fill and outline.
        explicit_tool_shed = (
            self.object_type == ObjectType.TOOL_SHED and roof_style(self.metadata) is not None
        )
        if self.paints_sprite and not explicit_tool_shed:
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
        self.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setFlag(QGraphicsRectItem.GraphicsItemFlag.ItemIsFocusable, True)
        self.enable_device_coordinate_cache()

    def boundingRect(self) -> QRectF:
        """Return bounding rect, expanded for shadow."""
        base = super().boundingRect()
        m = self._shadow_margin()
        if m > 0:
            base = base.adjusted(-m, -m, m, m)
        return base

    def _draw_grid_overlay(self, painter: QPainter) -> None:
        """Draw a square-foot grid overlay clipped to the rectangle boundary."""
        spacing = self._grid_spacing
        if spacing <= 0:
            return
        rect = self.rect()
        if rect.isEmpty():
            return

        # Clip to rect shape
        clip_path = QPainterPath()
        clip_path.addRect(rect)
        painter.save()
        painter.setClipPath(clip_path, Qt.ClipOperation.IntersectClip)

        pen = QPen(QColor(255, 255, 255, 120))
        pen.setCosmetic(True)
        pen.setWidthF(1.0)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        x0 = math.floor(rect.left() / spacing) * spacing
        y0 = math.floor(rect.top() / spacing) * spacing

        # Vertical lines
        x = x0
        while x <= rect.right():
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x += spacing

        # Horizontal lines
        y = y0
        while y <= rect.bottom():
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += spacing

        painter.restore()

    def grid_cell_count(self) -> int:
        """Return the number of grid cells inside the rectangle."""
        rect = self.rect()
        if rect.isEmpty() or self._grid_spacing <= 0:
            return 0
        cols = int(rect.width() / self._grid_spacing)
        rows = int(rect.height() / self._grid_spacing)
        return cols * rows

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        """Paint the rectangle item.

        For furniture types, renders an illustrated SVG instead of a
        flat colored rectangle. For non-furniture rectangles, delegates
        to the default rectangle painting.
        """
        # Draw painted shadow before the item itself
        if self._shadows_enabled:
            rect = self.rect()
            painter.save()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.SHADOW_COLOR)
            shadow_rect = rect.translated(self.SHADOW_OFFSET_X, self.SHADOW_OFFSET_Y)
            painter.drawRect(shadow_rect)
            painter.restore()

        if self.object_type in (ObjectType.HOUSE, ObjectType.GARAGE_SHED, ObjectType.TOOL_SHED):
            polygon = outline_polygon(self)
            if polygon is not None and paint_building_roof(
                painter, self, polygon, linked_ridge(self)
            ):
                return

        if is_furniture_type(self.object_type):
            rect = self.rect()
            # The canvas (and every export) draws the scene through a
            # scale(1, -1) Y-flip, so a picture laid into item-local
            # coordinates comes out upside-down (fire-pit flames pointing
            # down, #308 manual test): paint_furniture flips it back about the
            # rect centre, and rasterises it at the painter's own resolution
            # (#785, core.raster_resolution) instead of 1 px per cm.
            if paint_furniture(painter, rect, self.object_type):
                # Draw grid overlay on raised beds rendered as furniture
                if self._grid_enabled and is_bed_type(self.object_type):
                    self._draw_grid_overlay(painter)

                # Draw selection highlight
                if self.isSelected():
                    pen = QPen(QColor(0, 120, 215, 180))
                    pen.setWidthF(2.0)
                    pen.setStyle(Qt.PenStyle.DashLine)
                    painter.setPen(pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRect(rect)

                # Draw soil mismatch border on top of the pixmap-rendered raised
                # bed too — without this, RAISED_BED items never show the border
                # (US-12.10/F2.6b: this branch returns early before line 317).
                # The crop-rotation border has the same story (#842): it lives
                # below this early return, so it is drawn here too.
                if is_bed_type(self.object_type):
                    self._draw_rotation_status_border(painter, self._rotation_border_path())
                    self._draw_soil_mismatch_border(painter)
                return

        # A PERGOLA is drawn from its one parametric layout (#769), never a
        # stretched sprite: posts, beams, rafters and purlins at their real sizes.
        if self.object_type == ObjectType.PERGOLA:
            height = effective_height_cm(self.object_type, self.metadata)
            if not paint_pergola(painter, self.rect(), height or 250.0):
                paint_shape(self, painter, option, widget, super().paint)
        # A GREENHOUSE is a first-class building now (#768): its glass fill, then
        # the aluminium glazing bars the 3D frame puts at the same bay lines.
        elif self.object_type == ObjectType.GREENHOUSE:
            paint_shape(self, painter, option, widget, super().paint)
            polygon = outline_polygon(self)
            if polygon is not None:
                paint_greenhouse(
                    painter,
                    polygon,
                    self.pen(),
                    ridge_points_local(self, linked_ridge(self)),
                )
        else:
            # The fill tile at the painter's resolution (#785); at 100 % zoom
            # this IS the base class's paint.
            paint_shape(self, painter, option, widget, super().paint)

        # Draw square-foot grid overlay inside bed
        if self._grid_enabled and is_bed_type(self.object_type):
            self._draw_grid_overlay(painter)

        # The sun-study overlays lie ON the surface when a group lifts it above
        # them (#1031), over the soil and its grid but under every diagnostic.
        self.paint_ground_overlays(painter)

        # Draw crop rotation status indicator (colored inner border on beds)
        if self._rotation_status is not None:
            self._draw_rotation_status_border(painter, self._rotation_border_path())

        # Draw soil mismatch border outside rotation border (US-12.10d)
        if is_bed_type(self.object_type):
            self._draw_soil_mismatch_border(painter)
        # Container over-capacity badge (US-C3)
        self._draw_capacity_badge(painter)
        # The succession badge is a graphics-item child (managed in the mixin)
        # so it renders upright despite the canvas Y-flip.

    def _rotation_border_path(self) -> QPainterPath:
        """The crop-rotation inner outline, inset by the historical 2 cm gap (#842)."""
        path = QPainterPath()
        path.addRect(self.rect().adjusted(2.0, 2.0, -2.0, -2.0))
        return path

    def itemChange(
        self,
        change: QGraphicsItem.GraphicsItemChange,
        value: Any,
    ) -> Any:
        """Handle item state changes.

        Shows/hides resize and rotation handles based on selection state.
        Exits vertex edit mode when deselected.
        Updates annotations when position changes.
        """
        self.handle_item_change(change, value)
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedChange:
            if value:  # Being selected
                # Only show resize/rotation handles if not in vertex edit mode
                if not self.is_vertex_edit_mode:
                    self.show_resize_handles()
                    self.show_rotation_handle()
            else:  # Being deselected
                # Exit vertex edit mode when deselected
                if self.is_vertex_edit_mode:
                    self.exit_vertex_edit_mode()
                self.hide_resize_handles()
                self.hide_rotation_handle()
        elif change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            if self.is_vertex_edit_mode:
                self._update_rect_annotations()
            self._update_area_label()
            self._update_house_ridge()
        elif change == QGraphicsItem.GraphicsItemChange.ItemSceneChange and value is None:
            self.remove_rotation_handle()
        elif change in (
            QGraphicsItem.GraphicsItemChange.ItemTransformHasChanged,
            QGraphicsItem.GraphicsItemChange.ItemRotationHasChanged,
        ):
            self._update_area_label()
            self._update_house_ridge()

        return super().itemChange(change, value)

    def _update_house_ridge(self) -> None:
        """Keep a converted ridge-bearing building's linked ridge on the outline.

        A rectangle can become a HOUSE or GREENHOUSE (``get_valid_types_for_shape``),
        and the ridge is a separate scene item, so it must follow the host on a
        move, a rotation and a resize — otherwise the 2D ridge and the 3D roof
        keep stale geometry (PF-CAN-34; review P1 of #690, extended by #768).
        """
        if not is_ridge_bearing_type(self.object_type):
            return
        from open_garden_planner.ui.canvas.roof_ridge_link import update_linked_ridge

        update_linked_ridge(self)

    def _apply_rotation(self, angle: float) -> None:
        """Apply rotation and keep a converted building's ridge in step."""
        super()._apply_rotation(angle)
        self._update_house_ridge()

    def _compute_area_cm2(self) -> float | None:
        r = self.rect()
        return abs(r.width() * r.height())

    def _after_resize_geometry(self) -> None:
        """Sync bookkeeping after the shared rotation-aware resize primitive.

        Interactive-resize hook (``ResizeHandle._apply_resize``). The geometry
        (rect, position, transform origin) is already applied; this refreshes
        the dimension feedback, handles and labels. #218 follow-up.
        """
        if hasattr(self, '_dimension_display') and self._dimension_display is not None:
            r = self.rect()
            self._dimension_display.update_dimensions(
                r.width(), r.height(), self.mapToScene(r.bottomRight())
            )
        self.update_resize_handles()
        self._position_label()
        self._update_area_label()
        self._update_house_ridge()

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
        # and the Agent API's resize_object (ui.canvas.geometry_apply) — same
        # behaviour as the local closure it replaces, one copy to keep correct.
        from open_garden_planner.ui.canvas.geometry_apply import (
            apply_rect_like_geometry,
        )

        apply_geometry = apply_rect_like_geometry

        old_geometry = {
            'rect_x': initial_rect.x(),
            'rect_y': initial_rect.y(),
            'width': initial_rect.width(),
            'height': initial_rect.height(),
            'pos_x': initial_pos.x(),
            'pos_y': initial_pos.y(),
        }

        new_geometry = {
            'rect_x': current_rect.x(),
            'rect_y': current_rect.y(),
            'width': current_rect.width(),
            'height': current_rect.height(),
            'pos_x': current_pos.x(),
            'pos_y': current_pos.y(),
        }

        # Collect EQUAL-constraint partner resize undo data
        from open_garden_planner.core.tools.constraint_tool import (
            _build_equal_resize_fn,
        )
        partner_resizes = []
        for p_item, old_size, apply_fn, p_anchor_type in getattr(self, '_equal_partner_pre_states', []):
            new_size, _ = _build_equal_resize_fn(p_item, p_anchor_type)
            if new_size is not None and old_size != new_size:
                partner_resizes.append((p_item, old_size, new_size, apply_fn))

        command = ResizeItemCommand(
            self,
            old_geometry,
            new_geometry,
            apply_geometry,
            partner_resizes=partner_resizes or None,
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
            "RectangleItem.keyPressEvent",
            Qt.Key.Key_Escape,
            view_only="Leaves vertex editing; the vertex edits were written when made.",
        ) and self.is_vertex_edit_mode:
            self.exit_vertex_edit_mode()
            event.accept()
        else:
            super().keyPressEvent(event)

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
                _("RectangleItem", "Exit Vertex Edit Mode"),
                view_only="Leaves vertex editing; the vertex edits were written when made.",
                parent=menu,
            )
            menu.addAction(exit_edit_action)
            edit_vertices_action = None
        else:
            edit_vertices_action = bind_action(
                _("RectangleItem", "Edit Vertices"),
                view_only="Shows the vertex handles; each handle edit is its own entry.",
                parent=menu,
            )
            menu.addAction(edit_vertices_action)
            exit_edit_action = None

        # Edit label action
        edit_label_action = bind_action(
            _("RectangleItem", "Edit Label"),
            view_only="Starts editing the label; the edit's end is what writes.",
            parent=menu,
        )
        menu.addAction(edit_label_action)

        # Bed-specific actions (grid toggle, soil test, pest log, succession)
        # are built centrally on GardenItemMixin — see ADR-017 / §8.12.
        from open_garden_planner.core.object_types import is_plant_parent_type
        from open_garden_planner.ui.canvas.items.garden_item import BedMenuActions
        bed_actions = BedMenuActions()
        if is_plant_parent_type(self.object_type):
            # Grid + soil-test gate on the SOIL seam (is_bed_type): containers
            # get them, the trellis (parent-but-not-soil) does not.
            soil = is_bed_type(self.object_type)
            bed_actions = self.build_bed_context_menu(
                menu,
                grid_enabled=self._grid_enabled,
                supports_grid=soil,
                supports_soil=soil,
            )

        menu.addSeparator()

        # Move to Layer submenu (hidden when project has only one layer)
        move_layer_menu = self._build_move_to_layer_menu(menu)

        # Arrange submenu (Bring to Front / Forward / Send Backward / Back)
        arrange_menu = self._build_arrange_menu(menu)

        # Change Type submenu
        from open_garden_planner.core.object_types import get_valid_types_for_shape
        change_type_menu = self._build_change_type_menu(menu, get_valid_types_for_shape("rectangle"))

        # Show Area toggle
        show_area_action = menu.addAction(_("RectangleItem", "Show Area"))
        show_area_action.setCheckable(True)
        show_area_action.setChecked(self._area_label_visible)

        menu.addSeparator()

        # Delete action
        delete_action = bind_action(_("RectangleItem", "Delete"), op="delete_objects", parent=menu)
        menu.addAction(delete_action)

        menu.addSeparator()

        # Duplicate action
        from .common_menu import build_repeat_actions

        repeat_actions = build_repeat_actions(menu, "RectangleItem")

        # Boolean operations (union supports two or more closed shapes; the
        # other operations stay a two-shape relation)
        boolean_union_action = None
        boolean_intersect_action = None
        boolean_subtract_action = None
        array_along_path_action = None
        selected = self.scene().selectedItems()
        if len(selected) >= 2:
            from open_garden_planner.ui.canvas.items.circle_item import CircleItem
            from open_garden_planner.ui.canvas.items.ellipse_item import EllipseItem
            from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem
            from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem

            shape_types = (PolygonItem, RectangleItem, CircleItem, EllipseItem)
            if all(isinstance(s, shape_types) for s in selected):
                menu.addSeparator()
                bool_menu = menu.addMenu(_("RectangleItem", "Boolean"))
                boolean_union_action = bind_action(_("RectangleItem", "Union"), op="boolean_objects", parent=bool_menu)
                bool_menu.addAction(boolean_union_action)
                if len(selected) == 2:
                    boolean_intersect_action = bind_action(_("RectangleItem", "Intersect"), op="boolean_objects", parent=bool_menu)
                    bool_menu.addAction(boolean_intersect_action)
                    boolean_subtract_action = bind_action(_("RectangleItem", "Subtract"), op="boolean_objects", parent=bool_menu)
                    bool_menu.addAction(boolean_subtract_action)
            if len(selected) == 2 and any(isinstance(s, PolylineItem) for s in selected):
                array_along_path_action = bind_action(
                    QCoreApplication.translate("RectangleItem", "Array Along Path..."), op="create_array_along_path", parent=menu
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
            # Exit vertex edit mode
            self.exit_vertex_edit_mode()
        elif action == edit_label_action:
            # Edit the label
            self.start_label_edit()
        elif action == show_area_action:
            self.toggle_area_label()
        elif action == delete_action:
            # Delete the selection through the view: it owns linked ridges,
            # constraints and journal-note pruning (round-5 review of #690).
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

    @classmethod
    def from_rect(cls, rect: QRectF) -> "RectangleItem":
        """Create a RectangleItem from a QRectF.

        Args:
            rect: The rectangle geometry

        Returns:
            A new RectangleItem
        """
        return cls(rect.x(), rect.y(), rect.width(), rect.height())
