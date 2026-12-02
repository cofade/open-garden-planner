"""Ellipse item for the garden canvas."""

import uuid
from typing import Any

from PyQt6.QtCore import QCoreApplication, QPointF, QRectF, Qt
from PyQt6.QtGui import QPainter, QPainterPath, QPen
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
from open_garden_planner.core.object_types import ObjectType, StrokeStyle, get_style
from open_garden_planner.ui.operations.binding import bind_action

from .fill_paint import paint_shape
from .garden_item import GardenItemMixin
from .resize_handle import ResizeHandlesMixin, RotationHandleMixin


class EllipseItem(RotationHandleMixin, ResizeHandlesMixin, GardenItemMixin, QGraphicsEllipseItem):
    """An ellipse shape on the garden canvas.

    Stored as a bounding QRectF (same as QGraphicsEllipseItem). Semi-axes are
    rect().width()/2 and rect().height()/2. Rotation is handled via rotation_angle.
    """

    def __init__(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        object_type: ObjectType = ObjectType.GENERIC_ELLIPSE,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        fill_pattern: FillPattern | None = None,
        stroke_style: StrokeStyle | None = None,
        layer_id: uuid.UUID | None = None,
    ) -> None:
        style = get_style(object_type)
        if fill_pattern is None:
            fill_pattern = style.fill_pattern
        if stroke_style is None:
            stroke_style = style.stroke_style

        GardenItemMixin.__init__(
            self, object_type=object_type, name=name, metadata=metadata,
            fill_pattern=fill_pattern, fill_color=style.fill_color,
            stroke_color=style.stroke_color, stroke_width=style.stroke_width,
            stroke_style=stroke_style, layer_id=layer_id,
        )
        QGraphicsEllipseItem.__init__(self, x, y, width, height)

        self.init_resize_handles()
        self.init_rotation_handle()

        self._setup_styling()
        self._setup_flags()
        self.initialize_label()

    def _setup_styling(self) -> None:
        style = get_style(self.object_type) if self.object_type else get_style(ObjectType.GENERIC_ELLIPSE)
        stroke_color = self.stroke_color if self.stroke_color is not None else style.stroke_color
        stroke_width = self.stroke_width if self.stroke_width is not None else style.stroke_width
        stroke_style = self.stroke_style if self.stroke_style is not None else style.stroke_style

        pen = QPen(stroke_color)
        pen.setWidthF(stroke_width)
        pen.setStyle(stroke_style.to_qt_pen_style())
        self.setPen(pen)

        pattern = self.fill_pattern if self.fill_pattern is not None else style.fill_pattern
        color = self.fill_color if self.fill_color is not None else style.fill_color
        self.setBrush(create_pattern_brush(pattern, color, self.fill_transform))

    def _setup_flags(self) -> None:
        self.setFlag(QGraphicsEllipseItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsEllipseItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsEllipseItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setFlag(QGraphicsEllipseItem.GraphicsItemFlag.ItemIsFocusable, True)
        self.enable_device_coordinate_cache()

    def boundingRect(self) -> QRectF:
        base = super().boundingRect()
        m = self._shadow_margin()
        if m > 0:
            base = base.adjusted(-m, -m, m, m)
        return base

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        if self._shadows_enabled:
            rect = self.rect()
            painter.save()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.SHADOW_COLOR)
            painter.drawEllipse(rect.translated(self.SHADOW_OFFSET_X, self.SHADOW_OFFSET_Y))
            painter.restore()

        # the fill tile at the painter's resolution (#785)
        paint_shape(self, painter, option, widget, super().paint)

        self.paint_ground_overlays(painter)

        # F9: soil-mismatch border for bed-typed ellipses (US-12.10d).
        from open_garden_planner.core.object_types import is_bed_type
        if is_bed_type(self.object_type):
            # The crop-rotation inner border was missing on ellipse/circle beds
            # while rectangle and polygon beds painted it (#842).
            if self._rotation_status is not None:
                rotation_path = QPainterPath()
                rotation_path.addEllipse(self.rect().adjusted(2.0, 2.0, -2.0, -2.0))
                self._draw_rotation_status_border(painter, rotation_path)
            self._draw_soil_mismatch_border(painter)

    def itemChange(
        self,
        change: QGraphicsItem.GraphicsItemChange,
        value: Any,
    ) -> Any:
        self.handle_item_change(change, value)
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedChange:
            if value:
                self.show_resize_handles()
                self.show_rotation_handle()
            else:
                self.hide_resize_handles()
                self.hide_rotation_handle()
        elif change == QGraphicsItem.GraphicsItemChange.ItemSceneChange and value is None:
            self.remove_rotation_handle()
        elif change in (
            QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged,
            QGraphicsItem.GraphicsItemChange.ItemTransformHasChanged,
        ):
            self._update_area_label()
        return super().itemChange(change, value)

    def _compute_area_cm2(self) -> float | None:
        import math
        r = self.rect()
        return math.pi * (r.width() / 2.0) * (r.height() / 2.0)

    def _after_resize_geometry(self) -> None:
        """Sync bookkeeping after the shared rotation-aware resize primitive.

        Interactive-resize hook (``ResizeHandle._apply_resize``). The geometry
        is already applied; this refreshes the dimension feedback, handles and
        labels. #218 follow-up.
        """
        if hasattr(self, '_dimension_display') and self._dimension_display is not None:
            r = self.rect()
            self._dimension_display.update_dimensions(
                r.width(), r.height(), self.mapToScene(r.bottomRight())
            )
        self.update_resize_handles()
        self._position_label()
        self._update_area_label()

    def _on_resize_end(
        self,
        initial_rect: QRectF | None,
        initial_pos: QPointF | None,
    ) -> None:
        if initial_rect is None or initial_pos is None:
            return

        scene = self.scene()
        if scene is None or not hasattr(scene, 'get_command_manager'):
            return

        command_manager = scene.get_command_manager()
        if command_manager is None:
            return

        current_rect = self.rect()
        current_pos = self.pos()

        if initial_rect == current_rect and initial_pos == current_pos:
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
            'rect_x': initial_rect.x(), 'rect_y': initial_rect.y(),
            'width': initial_rect.width(), 'height': initial_rect.height(),
            'pos_x': initial_pos.x(), 'pos_y': initial_pos.y(),
        }
        new_geometry = {
            'rect_x': current_rect.x(), 'rect_y': current_rect.y(),
            'width': current_rect.width(), 'height': current_rect.height(),
            'pos_x': current_pos.x(), 'pos_y': current_pos.y(),
        }

        command = ResizeItemCommand(self, old_geometry, new_geometry, apply_geometry)
        # A bed resize also re-decides which plants it holds, in one undo step (#443).
        from open_garden_planner.core.commands import register_applied_with_membership

        register_applied_with_membership(scene, command_manager, command, self)

    def _on_rotation_end(self, initial_angle: float) -> None:
        # One implementation for every item type (issue #485): the command also
        # carries the partner corrections the live solver applied during the
        # gesture, so undo/redo move the angle and the partner together.
        from open_garden_planner.ui.canvas.geometry_apply import (
            register_rotation_command,
        )

        register_rotation_command(self, initial_angle)

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.start_label_edit()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event: QGraphicsSceneContextMenuEvent) -> None:
        self.normalize_context_menu_selection()

        _ = QCoreApplication.translate
        menu = QMenu()

        group_actions = self.build_group_context_menu(menu)
        if group_actions.offered:
            menu.addSeparator()

        edit_label_action = bind_action(
            _("EllipseItem", "Edit Label"),
            view_only="Starts editing the label; the edit's end is what writes.",
            parent=menu,
        )
        menu.addAction(edit_label_action)

        # Bed-specific actions are built centrally — see ADR-017 / §8.12.
        from open_garden_planner.core.object_types import is_bed_type, is_plant_parent_type
        from open_garden_planner.ui.canvas.items.garden_item import BedMenuActions
        bed_actions = BedMenuActions()
        if is_plant_parent_type(self.object_type):
            bed_actions = self.build_bed_context_menu(
                menu,
                grid_enabled=self._grid_enabled,
                supports_grid=False,
                supports_soil=is_bed_type(self.object_type),
            )

        menu.addSeparator()

        move_layer_menu = self._build_move_to_layer_menu(menu)

        # Arrange submenu (Bring to Front / Forward / Send Backward / Back)
        arrange_menu = self._build_arrange_menu(menu)

        from open_garden_planner.core.object_types import get_valid_types_for_shape
        change_type_menu = self._build_change_type_menu(menu, get_valid_types_for_shape("ellipse"))

        # Show Area toggle
        show_area_action = bind_action(
            _("EllipseItem", "Show Area"), op="set_object_properties", parent=menu
        )
        menu.addAction(show_area_action)
        show_area_action.setCheckable(True)
        show_area_action.setChecked(self._area_label_visible)

        menu.addSeparator()

        delete_action = bind_action(_("EllipseItem", "Delete"), op="delete_objects", parent=menu)
        menu.addAction(delete_action)

        menu.addSeparator()

        from .common_menu import build_repeat_actions

        repeat_actions = build_repeat_actions(menu, "EllipseItem")

        # Boolean operations (union supports two or more closed shapes; the
        # other operations stay a two-shape relation)
        boolean_union_action = None
        boolean_intersect_action = None
        boolean_subtract_action = None
        array_along_path_action = None
        selected = self.scene().selectedItems()
        if len(selected) >= 2:
            from open_garden_planner.ui.canvas.items.circle_item import CircleItem
            from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem
            from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem
            from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem

            shape_types = (PolygonItem, RectangleItem, CircleItem, EllipseItem)
            if all(isinstance(s, shape_types) for s in selected):
                menu.addSeparator()
                bool_menu = menu.addMenu(_("EllipseItem", "Boolean"))
                boolean_union_action = bind_action(_("EllipseItem", "Union"), op="boolean_objects", parent=bool_menu)
                bool_menu.addAction(boolean_union_action)
                if len(selected) == 2:
                    boolean_intersect_action = bind_action(_("EllipseItem", "Intersect"), op="boolean_objects", parent=bool_menu)
                    bool_menu.addAction(boolean_intersect_action)
                    boolean_subtract_action = bind_action(_("EllipseItem", "Subtract"), op="boolean_objects", parent=bool_menu)
                    bool_menu.addAction(boolean_subtract_action)
            if len(selected) == 2 and any(isinstance(s, PolylineItem) for s in selected):
                array_along_path_action = bind_action(
                    _("EllipseItem", "Array Along Path..."), op="create_array_along_path", parent=menu
                )
                menu.addAction(array_along_path_action)

        # Split along a two-click line (#664). The action dispatches through
        # the view and is disabled with its refusal reason as the tooltip.
        from .split_menu import build_split_action

        build_split_action(menu, self)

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

        if action == edit_label_action:
            self.start_label_edit()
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
