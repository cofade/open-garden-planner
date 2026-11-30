"""PropertyEdits: one responsibility extracted from PropertiesPanel."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QTimer

from open_garden_planner.core.commands import (
    Command,
    MoveToLayerCommand,
)
from open_garden_planner.core.object_properties import PropertyRefused
from open_garden_planner.ui.canvas.items import (
    PolylineItem,
)
from open_garden_planner.ui.object_property_apply import (
    fill_transform_command,
    property_command,
)
from open_garden_planner.ui.operations.properties import run_object_type_change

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
        if property_name == 'object_type':
            self._change_object_type(item, value)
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
        """The Type combo: the agent's and the context menu's body (#816).

        ``run_object_type_change`` resets a shape's fill and stroke to the new
        type's style, lets the item derive its own pen and brush from its new type
        (as a freshly drawn item and the context menu do; this panel used to leave
        a solid brush and pen on a sprite-painted type), adds or removes a
        ridge-bearing building's linked ridge in the same step (#690) and gives a
        line the new type's line look (#545). The value already set pushes nothing.
        """
        host = self._host
        if not hasattr(item, 'object_type') or value == item.object_type:
            return
        try:
            run_object_type_change(host._command_manager, [item], value)
        except PropertyRefused:
            return
        # Defer the panel refresh: the combo that sent the edit is still
        # processing its signal and must not be destroyed under it.
        refresh = QTimer(host)
        refresh.setSingleShot(True)
        refresh.timeout.connect(lambda: host.set_selected_items([item]))
        # Notify other panels that the object type changed
        refresh.timeout.connect(host.object_type_changed.emit)
        refresh.timeout.connect(refresh.deleteLater)
        refresh.start(0)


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


