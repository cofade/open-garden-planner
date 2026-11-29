"""PropertyEdits: one responsibility extracted from PropertiesPanel."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QColor, QPen

from open_garden_planner.core.commands import (
    ChangeObjectTypeCommand,
    ChangePropertyCommand,
    Command,
    MoveToLayerCommand,
)
from open_garden_planner.core.fill_patterns import FillPattern, create_pattern_brush
from open_garden_planner.core.item_look import (
    adopt_pen,
    apply_line_look,
    capture_line_look,
    line_look_for_type,
)
from open_garden_planner.core.object_types import (
    StrokeStyle,
    get_style,
)
from open_garden_planner.ui.canvas.items import (
    PolylineItem,
)
from open_garden_planner.ui.object_property_apply import (
    fill_transform_command,
    property_command,
)

if TYPE_CHECKING:
    from open_garden_planner.ui.panels.properties_panel import ColorButton, PropertiesPanel


class PropertyEdits:
    """Uses the original host for state, translation context and command ownership."""

    def __init__(self, host: PropertiesPanel) -> None:
        self._host = host

    def _run(self, command: Command | None) -> None:
        """Execute a table property's command as one undo step (#816).

        ``None`` is a value already set: no command and no undo entry. Without a
        command manager the edit is still applied.
        """
        if command is None:
            return
        manager = self._host._command_manager
        if manager:
            manager.execute(command)
        else:
            command.execute()

    def _capture_item_state(self, item: Any) -> dict[str, Any]:
        """Capture the current state of an item for undo purposes.

        Args:
            item: The item to capture state from

        Returns:
            Dictionary with all relevant property values
        """
        state = {}
        if hasattr(item, 'object_type'):
            state['object_type'] = item.object_type
        if hasattr(item, 'name'):
            state['name'] = item.name
        if hasattr(item, 'layer_id'):
            state['layer_id'] = item.layer_id
        if hasattr(item, 'fill_color'):
            state['fill_color'] = QColor(item.fill_color) if item.fill_color else None
        if hasattr(item, 'fill_pattern'):
            state['fill_pattern'] = item.fill_pattern
        if hasattr(item, 'fill_transform'):
            state['fill_transform'] = item.fill_transform
        if hasattr(item, 'stroke_color'):
            state['stroke_color'] = QColor(item.stroke_color) if item.stroke_color else None
        if hasattr(item, 'stroke_width'):
            state['stroke_width'] = item.stroke_width
        if hasattr(item, 'stroke_style'):
            state['stroke_style'] = item.stroke_style
        if hasattr(item, 'path_fence_style'):
            state['path_fence_style'] = item.path_fence_style
        return state


    def _apply_item_state(self, item: Any, state: dict[str, Any]) -> None:
        """Apply a captured state to an item.

        Args:
            item: The item to apply state to
            state: Dictionary with property values
        """
        if 'object_type' in state and hasattr(item, 'object_type'):
            item.object_type = state['object_type']

        if 'name' in state and hasattr(item, 'name'):
            item.name = state['name']
            if hasattr(item, '_update_label'):
                item._update_label()

        if 'layer_id' in state and hasattr(item, 'layer_id'):
            # z is derived from the scene's normalized stacking order
            # (issue #338), not set directly here -- but switching
            # layer_id moves the item into a different layer's z-band, so
            # both the old and new layer need an explicit refresh; nothing
            # else triggers one for a bare attribute write (issue #338
            # review P2: this write previously left the item's z stale
            # until some unrelated refresh happened to run).
            old_layer_id = item.layer_id
            new_layer_id = state['layer_id']
            item.layer_id = new_layer_id
            if old_layer_id != new_layer_id:
                scene = item.scene()
                refresh_layer = getattr(scene, "_refresh_layer_z", None)
                if callable(refresh_layer):
                    refresh_layer(old_layer_id)
                    refresh_layer(new_layer_id)
                else:
                    refresh_all = getattr(scene, "_update_items_z_order", None)
                    if callable(refresh_all):
                        refresh_all()

        if 'fill_color' in state and hasattr(item, 'fill_color'):
            item.fill_color = state['fill_color']
        if 'fill_pattern' in state and hasattr(item, 'fill_pattern'):
            item.fill_pattern = state['fill_pattern']
        if 'fill_transform' in state and hasattr(item, 'fill_transform'):
            item.fill_transform = state['fill_transform']
        if 'stroke_color' in state and hasattr(item, 'stroke_color'):
            item.stroke_color = state['stroke_color']
        if 'stroke_width' in state and hasattr(item, 'stroke_width'):
            item.stroke_width = state['stroke_width']
        if 'stroke_style' in state and hasattr(item, 'stroke_style'):
            item.stroke_style = state['stroke_style']
        if 'path_fence_style' in state and hasattr(item, 'path_fence_style'):
            item.path_fence_style = state['path_fence_style']
            if hasattr(item, 'apply_style_preset'):
                item.apply_style_preset()

        # Update visual appearance (the pattern transform travels with the rest
        # of the look, so undo/redo of any fill edit keeps angle/scale/offset)
        if not isinstance(item, PolylineItem):
            pattern = state.get('fill_pattern', FillPattern.SOLID)
            color = state.get('fill_color') or item.brush().color()
            transform = state.get('fill_transform', getattr(item, 'fill_transform', None))
            brush = create_pattern_brush(pattern, color, transform)
            item.setBrush(brush)

        stroke_color = state.get('stroke_color') or item.pen().color()
        stroke_width = state.get('stroke_width', item.pen().widthF())
        stroke_style = state.get('stroke_style', StrokeStyle.SOLID)
        pen = QPen(stroke_color)
        pen.setWidthF(cast(float, stroke_width))
        pen.setStyle(stroke_style.to_qt_pen_style())
        # The pen AND the stroke attributes (core.item_look): ``apply_style_preset``
        # above has just set the attributes to the preset's, and the pen built here is
        # the state's — the undo of a type change on a re-stroked preset line left
        # the two apart.
        adopt_pen(item, pen)

        # Update scene
        scene = item.scene()
        if scene:
            scene.update()


    def _on_property_changed(self, item: Any, property_name: str, value: Any) -> None:
        """Handle property change with undo support.

        Args:
            item: Item being edited
            property_name: Name of the property
            value: New value
        """
        host = self._host
        if host._updating:
            return

        # One line-style restore path for both UI surfaces. Snapshot callbacks do
        # not retain this panel, which may be rebuilt before an undo is requested.
        if isinstance(item, PolylineItem) and property_name == 'path_fence_style':
            self._run(property_command(item, 'path_fence_style', value))
            return
        if isinstance(item, PolylineItem) and property_name == 'object_type':
            if value == item.object_type:
                return
            before = capture_line_look(item)
            after = line_look_for_type(value)
            apply_line_look(item, after)
            if host._command_manager:
                command = ChangePropertyCommand(item, 'type', before, after, apply_line_look)
                host._command_manager.register_applied(command)
            refresh = QTimer(host)
            refresh.setSingleShot(True)
            refresh.timeout.connect(lambda: host.set_selected_items([item]))
            refresh.timeout.connect(host.object_type_changed.emit)
            refresh.timeout.connect(refresh.deleteLater)
            refresh.start(0)
            return

        # Apply the change to the item
        handlers = {
            "object_type": self._change_object_type,
            "label_visible": self._change_label_visible,
            "layer_id": self._change_layer_id,
            "fill_pattern": self._change_fill_pattern,
            "fill_transform": self._change_fill_transform,
            "stroke_width": self._change_stroke_width,
            "stroke_style": self._change_stroke_style,
        }
        handler = handlers.get(property_name)
        if handler is not None:
            handler(item, value)

        # Mark scene as modified
        scene = item.scene()
        if scene:
            scene.update()


    def _change_object_type(self, item: Any, value: Any) -> None:
        host = self._host
        if not (hasattr(item, 'object_type')):
            return
        old_state = host._capture_item_state(item)
        style = get_style(value)
        new_state = {
            'object_type': value,
            'fill_color': style.fill_color,
            'fill_pattern': style.fill_pattern,
            'stroke_color': style.stroke_color,
            'stroke_width': style.stroke_width,
            'stroke_style': style.stroke_style,
        }

        def apply_func(itm: Any, state: dict[str, Any]) -> None:
            host._apply_item_state(itm, state)

        # A HOUSE gains its linked ROOF_RIDGE in the same undo step (#690);
        # ChangeObjectTypeCommand owns that rule and is applied here first,
        # then registered — the panel's signal handler must not emit a stack
        # change while a widget is still processing the edit.
        cmd = ChangeObjectTypeCommand(
            item.scene(), item, old_state, new_state, apply_func
        )
        cmd.execute()

        # Create undo entry if we have a command manager
        if host._command_manager:
            host._command_manager.register_applied(cmd)

        # Defer panel refresh to avoid destroying widgets while signal is processing
        QTimer.singleShot(0, lambda: host.set_selected_items([item]))

        # Notify other panels that the object type changed
        QTimer.singleShot(0, host.object_type_changed.emit)


    def _change_label_visible(self, item: Any, value: Any) -> None:
        if not (hasattr(item, 'label_visible')):
            return
        self._run(property_command(item, 'label_visible', value))


    def _change_layer_id(self, item: Any, value: Any) -> None:
        host = self._host
        if not (hasattr(item, 'layer_id')):
            return
        if item.parentItem() is not None:
            # A group member stays on its group's layer (#771). The combo is
            # disabled for a drilled-down child; this is the invariant's
            # second line of defence.
            return
        old_layer = item.layer_id
        if old_layer == value:
            return
        scene = item.scene()
        if scene is not None and host._command_manager:
            target_layer = (
                scene.get_layer_by_id(value) if hasattr(scene, 'get_layer_by_id') else None
            )
            layer_name = target_layer.name if target_layer else str(value)
            layer_command = MoveToLayerCommand([item], value, scene, layer_name)
            host._command_manager.execute(layer_command)
        else:
            item.layer_id = value


    def _change_fill_pattern(self, item: Any, value: Any) -> None:
        self._run(property_command(item, 'fill_pattern', value))


    def _change_fill_transform(self, item: Any, value: Any) -> None:
        """Apply a pattern angle/scale/offset edit as one undoable command (#665).

        Unchanged values create no undo entry (issue #665).
        """
        if not hasattr(item, 'fill_transform'):
            return
        self._run(fill_transform_command(item, value))


    def _change_stroke_width(self, item: Any, value: Any) -> None:
        self._run(property_command(item, 'stroke_width', value))


    def _change_stroke_style(self, item: Any, value: Any) -> None:
        self._run(property_command(item, 'stroke_style', value))


    def _on_color_changed(self, item: Any, property_name: str, button: ColorButton) -> None:
        """Handle color button change with undo support.

        Args:
            item: Item being edited
            property_name: Name of the color property ('fill_color' or 'stroke_color')
            button: The color button that was changed
        """
        host = self._host
        if host._updating:
            return

        # A cancelled colour dialog leaves the colour as it was: no undo entry (#816).
        if property_name in ('fill_color', 'stroke_color'):
            self._run(property_command(item, property_name, button.color))

        # Mark scene as modified
        scene = item.scene()
        if scene:
            scene.update()


