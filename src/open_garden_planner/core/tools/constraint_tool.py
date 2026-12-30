"""Constraint tools for creating distance and alignment constraints between objects."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from typing import TYPE_CHECKING
from uuid import UUID

from PyQt6.QtCore import QCoreApplication, QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QCursor, QFont, QKeyEvent, QMouseEvent, QPen
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsTextItem,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from open_garden_planner.core.constraints import ConstraintGraph, ConstraintType
from open_garden_planner.core.i18n import LocalizedNumber, format_decimal
from open_garden_planner.core.measure_snapper import (
    AnchorPoint,
    AnchorType,
    find_nearest_anchor,
    get_anchor_points,
)
from open_garden_planner.core.measurement_display import length_text
from open_garden_planner.core.tools.base_tool import BaseTool, ToolType
from open_garden_planner.core.unit_preference import active_unit_system
from open_garden_planner.core.units import LengthStyle, UnitSystem

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_view import CanvasView

_log = logging.getLogger(__name__)

#: The tools whose dialog answer is the constraint's length (#819: the other
#: two-anchor tools pass no value, the relation itself is the target).
_LENGTH_TOOL_TYPES = frozenset({
    ConstraintType.DISTANCE,
    ConstraintType.HORIZONTAL_DISTANCE,
    ConstraintType.VERTICAL_DISTANCE,
})


def _log_refusal(refused: Exception) -> None:
    """A refusal the tool has no message for: the gesture ends with nothing pushed.

    The tools guard the obvious cases before calling (the same anchor twice, a
    missing item id), so this is a picking corner case, logged, never raised: an
    exception escaping a Qt event handler aborts the app.
    """
    _log.info("Constraint not created: %s", refused)

# Visual constants
ANCHOR_INDICATOR_RADIUS = 6.0
ANCHOR_INDICATOR_COLOR = QColor(255, 140, 0, 200)  # Orange
ANCHOR_SELECTED_COLOR = QColor(0, 120, 255, 220)  # Blue
PREVIEW_LINE_COLOR = QColor(0, 120, 255, 160)  # Semi-transparent blue for distance
PREVIEW_H_COLOR = QColor(180, 0, 200, 200)  # Purple for horizontal
PREVIEW_V_COLOR = QColor(0, 160, 80, 200)  # Green for vertical
PEN_WIDTH = 2.5


def _distance_preview_text(distance_cm: float) -> str:
    """A constraint drag's distance, in the UI language's decimal mark (#860)."""
    return length_text(distance_cm, style=LengthStyle.METRES)


def _angle_preview_text(angle_deg: float) -> str:
    """A constraint drag's angle, in the UI language's decimal mark (#860)."""
    return f"{format_decimal(angle_deg, 1)}°"


class DistanceInputDialog(QDialog):
    """Dialog for entering the target distance for a constraint."""

    def __init__(
        self,
        current_distance_cm: float,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(
            QCoreApplication.translate("DistanceInputDialog", "Set Constraint Distance")
        )
        self.setMinimumWidth(280)

        layout = QVBoxLayout(self)

        label = QLabel(
            QCoreApplication.translate(
                "DistanceInputDialog",
                "Enter the target distance (meters):",
            ) if active_unit_system() == UnitSystem.METRIC else QCoreApplication.translate("DistanceInputDialog", "Enter the target distance:")
        )
        layout.addWidget(label)

        from open_garden_planner.ui.widgets.unit_spin_box import LengthSpinBox
        self._spin = LengthSpinBox(LengthStyle.METRES, value_unit_cm=100.0)
        self._spin.setRange(0.01, 999.99)
        self._spin.setDecimals(2)
        self._spin.setSuffix(" m")
        self._spin.setSingleStep(0.10)
        # Pre-fill with current distance converted to meters
        self._spin.setValue(current_distance_cm / 100.0)
        self._spin.selectAll()
        layout.addWidget(self._spin)

        current_label = QLabel(
            QCoreApplication.translate(
                "DistanceInputDialog",
                "Current distance: {distance}",
            ).format(distance=length_text(current_distance_cm, style=LengthStyle.METRES))
        )
        current_label.setProperty("secondary", True)
        current_label.setStyleSheet("font-style: italic;")
        layout.addWidget(current_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def distance_cm(self) -> float:
        """Return the entered distance in scene units (cm)."""
        return self._spin.value() * 100.0


class ConstraintTool(BaseTool):
    """Tool for creating distance constraints between object anchors.

    Workflow:
    1. Hover over objects to see anchor indicators (small circles).
    2. Click an anchor on object A to select it.
    3. Click an anchor on object B.
    4. A dialog appears to set the target distance.
    5. The constraint is added via undo/redo.
    """

    # All constraint tools run their own anchor pick (legacy AnchorPoint
    # picker driven by find_nearest_anchor); opt out of Package A's
    # CanvasView snap so the click position stays raw.
    skip_anchor_snap = True

    # Subclasses override these to fix the constraint type and visual style
    _CONSTRAINT_TYPE: ConstraintType = ConstraintType.DISTANCE
    _PREVIEW_COLOR: QColor = PREVIEW_LINE_COLOR

    def __init__(self, view) -> None:
        super().__init__(view)
        self._anchor_a: AnchorPoint | None = None
        self._current_hover: AnchorPoint | None = None
        self._graphics_items: list = []
        self._anchor_indicators: list = []
        self._preview_line: QGraphicsLineItem | None = None
        self._preview_text: QGraphicsTextItem | None = None
        self._selected_marker: QGraphicsEllipseItem | None = None

    @property
    def tool_type(self) -> ToolType:
        return ToolType.CONSTRAINT

    @property
    def display_name(self) -> str:
        return QCoreApplication.translate("ConstraintTool", "Distance Constraint")

    @property
    def shortcut(self) -> str:
        return "K"

    @property
    def cursor(self) -> QCursor:
        return QCursor(Qt.CursorShape.CrossCursor)

    def activate(self) -> None:
        super().activate()
        self._reset()

    def deactivate(self) -> None:
        super().deactivate()
        self._reset()

    def _reset(self) -> None:
        """Clear all state and visuals."""
        self._anchor_a = None
        self._current_hover = None
        self._clear_all_visuals()

    def _clear_all_visuals(self) -> None:
        """Remove all graphics items from the scene."""
        scene = self._view.scene()
        if not scene:
            return
        for item in self._graphics_items:
            if item.scene():
                scene.removeItem(item)
        self._graphics_items.clear()
        self._clear_anchor_indicators()
        self._preview_line = None
        self._preview_text = None
        self._selected_marker = None

    def _clear_anchor_indicators(self) -> None:
        """Remove hover anchor indicators."""
        scene = self._view.scene()
        if not scene:
            return
        for item in self._anchor_indicators:
            if item.scene():
                scene.removeItem(item)
        self._anchor_indicators.clear()

    def _show_anchor_indicators(self, scene_pos: QPointF) -> None:
        """Show anchor indicators on objects near the mouse position."""
        from open_garden_planner.ui.canvas.items import GardenItemMixin
        from open_garden_planner.ui.canvas.items.construction_item import (
            ConstructionCircleItem,
            ConstructionLineItem,
        )

        scene = self._view.scene()
        if not scene:
            return

        self._clear_anchor_indicators()

        items_at = scene.items(scene_pos)
        hovered_item = None
        for item in items_at:
            is_target = isinstance(
                item, (GardenItemMixin, ConstructionLineItem, ConstructionCircleItem)
            )
            if is_target and item.flags() & item.GraphicsItemFlag.ItemIsSelectable:
                hovered_item = item
                break

        if hovered_item is None:
            return

        anchors = get_anchor_points(hovered_item)
        for anchor in anchors:
            r = ANCHOR_INDICATOR_RADIUS
            rect = QRectF(anchor.point.x() - r, anchor.point.y() - r, r * 2, r * 2)
            pen = QPen(ANCHOR_INDICATOR_COLOR, PEN_WIDTH)
            indicator = scene.addEllipse(rect, pen)
            indicator.setZValue(1002)
            self._anchor_indicators.append(indicator)

    def _find_nearest_anchor(self, scene_pos: QPointF) -> AnchorPoint | None:
        """Find the nearest anchor to the scene position."""
        scene = self._view.scene()
        if not scene:
            return None
        return find_nearest_anchor(scene_pos, scene.items())

    def _show_selected_anchor(self, anchor: AnchorPoint) -> None:
        """Show a filled marker at the selected anchor."""
        scene = self._view.scene()
        if not scene:
            return
        r = ANCHOR_INDICATOR_RADIUS + 2
        rect = QRectF(anchor.point.x() - r, anchor.point.y() - r, r * 2, r * 2)
        pen = QPen(ANCHOR_SELECTED_COLOR, PEN_WIDTH)
        self._selected_marker = scene.addEllipse(rect, pen)
        self._selected_marker.setZValue(1003)
        self._graphics_items.append(self._selected_marker)

    def _update_preview(self, end_pos: QPointF) -> None:
        """Update the preview line from anchor A to the current pos."""
        scene = self._view.scene()
        if not scene or self._anchor_a is None:
            return

        start = self._anchor_a.point
        color = self._PREVIEW_COLOR

        # Remove old preview items
        if self._preview_line and self._preview_line.scene():
            scene.removeItem(self._preview_line)
            self._graphics_items.remove(self._preview_line)
        if self._preview_text and self._preview_text.scene():
            scene.removeItem(self._preview_text)
            self._graphics_items.remove(self._preview_text)

        # For alignment constraints, snap the preview line to the constraint axis
        if self._CONSTRAINT_TYPE == ConstraintType.HORIZONTAL:
            snapped_end = QPointF(end_pos.x(), start.y())
        elif self._CONSTRAINT_TYPE == ConstraintType.VERTICAL:
            snapped_end = QPointF(start.x(), end_pos.y())
        else:
            snapped_end = end_pos

        pen = QPen(color, 2, Qt.PenStyle.DashLine)
        self._preview_line = scene.addLine(QLineF(start, snapped_end), pen)
        self._preview_line.setZValue(1001)
        self._graphics_items.append(self._preview_line)

        # Distance or alignment label
        if self._CONSTRAINT_TYPE == ConstraintType.HORIZONTAL:
            text = QCoreApplication.translate("ConstraintTool", "≡ H (same Y)")
        elif self._CONSTRAINT_TYPE == ConstraintType.VERTICAL:
            text = QCoreApplication.translate("ConstraintTool", "≡ V (same X)")
        else:
            distance_cm = QLineF(start, end_pos).length()
            text = _distance_preview_text(distance_cm)

        mid_x = (start.x() + snapped_end.x()) / 2
        mid_y = (start.y() + snapped_end.y()) / 2

        self._preview_text = scene.addText(text)
        self._preview_text.setDefaultTextColor(color)
        font = QFont()
        font.setPointSize(11)
        font.setBold(True)
        self._preview_text.setFont(font)

        text_rect = self._preview_text.boundingRect()
        self._preview_text.setPos(
            mid_x - text_rect.width() / 2,
            mid_y - text_rect.height() / 2,
        )
        self._preview_text.setFlag(
            QGraphicsTextItem.GraphicsItemFlag.ItemIgnoresTransformations
        )
        self._preview_text.setZValue(1002)
        self._graphics_items.append(self._preview_text)

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False

        anchor = self._find_nearest_anchor(scene_pos)
        if anchor is None:
            return True  # Consume but do nothing (no anchor near click)

        if self._anchor_a is None:
            # First click: select anchor A
            self._anchor_a = anchor
            self._clear_anchor_indicators()
            self._show_selected_anchor(anchor)
            return True
        else:
            # Second click: select anchor B and create constraint
            anchor_b = anchor

            # Don't allow constraining an anchor to itself (same item + same type + same index)
            if (
                hasattr(self._anchor_a.item, "item_id")
                and hasattr(anchor_b.item, "item_id")
                and self._anchor_a.item.item_id == anchor_b.item.item_id
                and self._anchor_a.anchor_type == anchor_b.anchor_type
                and self._anchor_a.anchor_index == anchor_b.anchor_index
            ):
                return True

            if self._CONSTRAINT_TYPE == ConstraintType.DISTANCE:
                dist = QLineF(self._anchor_a.point, anchor_b.point).length()
                dialog = DistanceInputDialog(dist, self._view)
                if dialog.exec() == QDialog.DialogCode.Accepted:
                    target_cm = dialog.distance_cm()
                    self._create_constraint(self._anchor_a, anchor_b, target_cm)
            else:
                # Alignment constraints need no dialog
                self._create_constraint(self._anchor_a, anchor_b, 0.0)

            self._reset()
            return True

    def _create_constraint(
        self,
        anchor_a: AnchorPoint,
        anchor_b: AnchorPoint,
        target_distance: float,
    ) -> None:
        """Create the constraint through the shared ``add_constraint`` body (#819)."""
        scene = self._view.scene()
        if not scene:
            return

        if not hasattr(anchor_a.item, "item_id") or not hasattr(
            anchor_b.item, "item_id"
        ):
            return

        refused = self._view.apply_constraint(
            self._CONSTRAINT_TYPE,
            anchor_a,
            anchor_b,
            value=target_distance if self._CONSTRAINT_TYPE in _LENGTH_TOOL_TYPES else None,
        )
        if refused is None:
            return
        if refused.code == "not_feasible":
            QMessageBox.warning(
                self._view,
                QCoreApplication.translate("ConstraintTool", "Conflicting Constraint"),
                QCoreApplication.translate(
                    "ConstraintTool",
                    "This constraint conflicts with existing constraints "
                    "and cannot be applied. The existing constraints are unchanged.",
                ),
            )
            return
        _log_refusal(refused)

    def mouse_move(self, _event: QMouseEvent, scene_pos: QPointF) -> bool:
        self._show_anchor_indicators(scene_pos)
        anchor = self._find_nearest_anchor(scene_pos)
        self._current_hover = anchor

        if self._anchor_a is not None:
            end = anchor.point if anchor else scene_pos
            self._update_preview(end)

        return True

    def mouse_release(self, _event: QMouseEvent, _scene_pos: QPointF) -> bool:
        return False

    def key_press(self, event: QKeyEvent) -> bool:
        from open_garden_planner.ui.operations.binding import declare_key

        if event.key() == declare_key(
            "ConstraintTool.key_press",
            Qt.Key.Key_Escape,
            view_only="Clears the tool's picked points; no constraint was added yet.",
        ):
            self._reset()
            return True
        return False

    def cancel(self) -> None:
        self._reset()


class HorizontalConstraintTool(ConstraintTool):
    """Tool for creating horizontal alignment constraints (same Y coordinate)."""

    _CONSTRAINT_TYPE = ConstraintType.HORIZONTAL
    _PREVIEW_COLOR = PREVIEW_H_COLOR

    @property
    def tool_type(self) -> ToolType:
        return ToolType.CONSTRAINT_HORIZONTAL

    @property
    def display_name(self) -> str:
        return QCoreApplication.translate(
            "HorizontalConstraintTool", "Horizontal Constraint"
        )

    @property
    def shortcut(self) -> str:
        return ""


class VerticalConstraintTool(ConstraintTool):
    """Tool for creating vertical alignment constraints (same X coordinate)."""

    _CONSTRAINT_TYPE = ConstraintType.VERTICAL
    _PREVIEW_COLOR = PREVIEW_V_COLOR

    @property
    def tool_type(self) -> ToolType:
        return ToolType.CONSTRAINT_VERTICAL

    @property
    def display_name(self) -> str:
        return QCoreApplication.translate(
            "VerticalConstraintTool", "Vertical Constraint"
        )

    @property
    def shortcut(self) -> str:
        return ""


PREVIEW_COINCIDENT_COLOR = QColor(0, 160, 200, 200)  # Teal for coincident


class CoincidentConstraintTool(ConstraintTool):
    """Unified coincident / point-on-edge / point-on-circle constraint tool.

    Workflow:
    1. Hover over objects to see anchor indicators (small circles).
    2. Click an anchor on object A to select it.
    3a. Hover near a vertex anchor on object B → COINCIDENT (A snaps to B).
    3b. Hover near a straight edge on any object → POINT_ON_EDGE (A locked to the infinite line).
    3c. Hover near a circle's perimeter → POINT_ON_CIRCLE (A locked to the circle).
    """

    _CONSTRAINT_TYPE = ConstraintType.COINCIDENT
    _PREVIEW_COLOR = PREVIEW_COINCIDENT_COLOR

    def __init__(self, view) -> None:
        super().__init__(view)
        self._hovered_edge: _EdgeResult | None = None
        self._edge_highlight: QGraphicsLineItem | None = None
        self._hovered_circle: _CircleEdgeResult | None = None
        self._circle_highlight = None  # QGraphicsEllipseItem added to scene

    @property
    def tool_type(self) -> ToolType:
        return ToolType.CONSTRAINT_COINCIDENT

    @property
    def display_name(self) -> str:
        return QCoreApplication.translate(
            "CoincidentConstraintTool", "Coincident Constraint"
        )

    @property
    def shortcut(self) -> str:
        return ""

    @staticmethod
    def _is_edge_midpoint_anchor(anchor: AnchorPoint) -> bool:
        """Whether ``anchor`` is a synthetic midpoint anchor on a straight-edged shape."""
        from open_garden_planner.core.measure_snapper import EDGE_ANCHOR_TYPES
        from open_garden_planner.ui.canvas.items import (
            PolygonItem,
            PolylineItem,
            RectangleItem,
        )

        return anchor.anchor_type in EDGE_ANCHOR_TYPES and isinstance(
            anchor.item, (PolygonItem, PolylineItem, RectangleItem)
        )

    def _find_nearest_true_anchor(self, scene_pos: QPointF) -> AnchorPoint | None:
        """Nearest anchor ignoring the synthetic edge midpoints of straight shapes."""
        scene = self._view.scene()
        if not scene:
            return None
        from open_garden_planner.core.measure_snapper import get_anchor_points
        from open_garden_planner.ui.canvas.items import GardenItemMixin
        from open_garden_planner.ui.canvas.items.construction_item import (
            ConstructionCircleItem,
            ConstructionLineItem,
        )

        best: AnchorPoint | None = None
        best_dist = 15.0
        for item in scene.items():
            if not isinstance(
                item, (GardenItemMixin, ConstructionLineItem, ConstructionCircleItem)
            ):
                continue
            if not (item.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsSelectable):
                continue
            for candidate in get_anchor_points(item):
                if self._is_edge_midpoint_anchor(candidate):
                    continue
                dx = candidate.point.x() - scene_pos.x()
                dy = candidate.point.y() - scene_pos.y()
                dist = math.hypot(dx, dy)
                if dist < best_dist:
                    best_dist = dist
                    best = candidate
        return best

    def _reset(self) -> None:
        self._hovered_edge = None
        self._edge_highlight = None
        self._hovered_circle = None
        self._circle_highlight = None
        super()._reset()

    def mouse_move(self, _event: QMouseEvent, scene_pos: QPointF) -> bool:
        scene = self._view.scene()
        if not scene:
            return True

        if self._anchor_a is None:
            # Phase 1: show vertex anchor indicators as usual
            self._show_anchor_indicators(scene_pos)
            return True

        # Phase 2: check anchor, straight edge, and circle perimeter.
        # True vertex/endpoint/centre/circle anchors always win; midpoint
        # EDGE_* anchors on a straight-edged shape must not hijack a point-on-edge
        # pick near the edge they sit on (#1317).
        self._clear_anchor_indicators()

        anchor = self._find_nearest_anchor(scene_pos)
        if anchor is not None and self._is_edge_midpoint_anchor(anchor):
            anchor = self._find_nearest_true_anchor(scene_pos)
        edge = _find_nearest_edge(scene_pos, scene.items()) if anchor is None else None
        circle = (
            _find_nearest_circle_edge(scene_pos, scene.items())
            if anchor is None
            else None
        )

        # When both edge and circle are within threshold, prefer the closer one
        if edge is not None and circle is not None:
            if circle.dist <= edge.dist:
                edge = None
            else:
                circle = None

        prefer_edge = anchor is None and edge is not None
        prefer_circle = anchor is None and circle is not None

        # Remove old straight-edge highlight
        if self._edge_highlight and self._edge_highlight.scene():
            scene.removeItem(self._edge_highlight)
            if self._edge_highlight in self._graphics_items:
                self._graphics_items.remove(self._edge_highlight)
            self._edge_highlight = None

        # Remove old circle highlight
        if self._circle_highlight and self._circle_highlight.scene():
            scene.removeItem(self._circle_highlight)
            if self._circle_highlight in self._graphics_items:
                self._graphics_items.remove(self._circle_highlight)
            self._circle_highlight = None

        if prefer_edge:
            self._hovered_edge = edge
            self._hovered_circle = None
            # Draw extended dashed highlight along the infinite line (+/- 200 cm)
            p1, p2 = edge.p1_scene, edge.p2_scene  # type: ignore[union-attr]
            edx, edy = p2.x() - p1.x(), p2.y() - p1.y()
            length = math.sqrt(edx * edx + edy * edy)
            if length > 1e-6:
                nx, ny = edx / length, edy / length
                ext = 200.0
                ext_p1 = QPointF(p1.x() - nx * ext, p1.y() - ny * ext)
                ext_p2 = QPointF(p2.x() + nx * ext, p2.y() + ny * ext)
                pen = QPen(PREVIEW_POINT_ON_EDGE_COLOR, 2, Qt.PenStyle.DashLine)
                self._edge_highlight = scene.addLine(QLineF(ext_p1, ext_p2), pen)
                self._edge_highlight.setZValue(1001)
                self._graphics_items.append(self._edge_highlight)
        elif prefer_circle:
            self._hovered_circle = circle
            self._hovered_edge = None
            # Draw dashed circle outline at the circle's perimeter
            c = circle
            r = c.radius
            from PyQt6.QtCore import QRectF

            pen = QPen(PREVIEW_POINT_ON_EDGE_COLOR, 2, Qt.PenStyle.DashLine)
            self._circle_highlight = scene.addEllipse(
                QRectF(c.center_scene.x() - r, c.center_scene.y() - r, r * 2, r * 2),
                pen,
            )
            self._circle_highlight.setZValue(1001)
            self._graphics_items.append(self._circle_highlight)
        else:
            self._hovered_edge = None
            self._hovered_circle = None

        end = anchor.point if anchor is not None else scene_pos
        self._update_preview(end)
        return True

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        """Phase 1: select anchor A. Phase 2: create COINCIDENT, POINT_ON_EDGE, or POINT_ON_CIRCLE."""
        if event.button() != Qt.MouseButton.LeftButton:
            return False

        if self._anchor_a is None:
            anchor = self._find_nearest_anchor(scene_pos)
            if anchor is None:
                return True
            self._anchor_a = anchor
            self._clear_anchor_indicators()
            self._show_selected_anchor(anchor)
            return True

        # Phase 2 — dispatch to appropriate constraint type
        if self._hovered_edge is not None:
            self._apply_point_on_edge()
        elif self._hovered_circle is not None:
            self._apply_point_on_circle()
        else:
            anchor_b = self._find_nearest_anchor(scene_pos)
            if anchor_b is None:
                return True
            if (
                hasattr(self._anchor_a.item, "item_id")
                and hasattr(anchor_b.item, "item_id")
                and self._anchor_a.item.item_id == anchor_b.item.item_id
                and self._anchor_a.anchor_type == anchor_b.anchor_type
                and self._anchor_a.anchor_index == anchor_b.anchor_index
            ):
                return True
            self._create_constraint(self._anchor_a, anchor_b, 0.0)

        self._reset()
        return True

    def _apply_point_on_edge(self) -> None:
        """Create a POINT_ON_EDGE constraint for the currently hovered edge."""
        edge = self._hovered_edge
        if edge is None or self._anchor_a is None:
            return
        if not hasattr(self._anchor_a.item, "item_id") or not hasattr(
            edge.item, "item_id"
        ):
            return
        start = AnchorPoint(point=edge.p1_scene, anchor_type=edge.anchor_type,
                            item=edge.item, anchor_index=edge.idx_start)
        end = AnchorPoint(point=edge.p2_scene, anchor_type=edge.anchor_type,
                          item=edge.item, anchor_index=edge.idx_end)
        refused = self._view.apply_constraint(
            ConstraintType.POINT_ON_EDGE, self._anchor_a, start, end
        )
        self._report_coincident_refusal(refused)

    def _apply_point_on_circle(self) -> None:
        """Create a POINT_ON_CIRCLE constraint for the currently hovered circle."""
        from open_garden_planner.core.measure_snapper import AnchorType as _AnchorType

        circle = self._hovered_circle
        if circle is None or self._anchor_a is None:
            return
        if not hasattr(self._anchor_a.item, "item_id") or not hasattr(
            circle.item, "item_id"
        ):
            return
        centre = AnchorPoint(point=circle.center_scene, anchor_type=_AnchorType.CENTER,
                             item=circle.item, anchor_index=0)
        refused = self._view.apply_constraint(
            ConstraintType.POINT_ON_CIRCLE, self._anchor_a, centre
        )
        self._report_coincident_refusal(refused)

    def _report_coincident_refusal(self, refused) -> None:
        if refused is None:
            return
        if refused.code == "not_feasible":
            QMessageBox.warning(
                self._view,
                QCoreApplication.translate(
                    "CoincidentConstraintTool", "Conflicting Constraint"
                ),
                QCoreApplication.translate(
                    "CoincidentConstraintTool",
                    "This constraint conflicts with existing constraints "
                    "and cannot be applied. The existing constraints are unchanged.",
                ),
            )
            return
        _log_refusal(refused)

    def _update_preview(self, end_pos: QPointF) -> None:
        """Show coincident preview, 'On Edge' label, or 'On Circle' label."""
        scene = self._view.scene()
        if not scene or self._anchor_a is None:
            return

        # Remove old preview items
        if self._preview_line and self._preview_line.scene():
            scene.removeItem(self._preview_line)
            if self._preview_line in self._graphics_items:
                self._graphics_items.remove(self._preview_line)
            self._preview_line = None
        if self._preview_text and self._preview_text.scene():
            scene.removeItem(self._preview_text)
            if self._preview_text in self._graphics_items:
                self._graphics_items.remove(self._preview_text)
            self._preview_text = None

        if self._hovered_circle is not None:
            # Circle mode: show "⊙ On Circle" label near cursor
            color = PREVIEW_POINT_ON_EDGE_COLOR
            text = QCoreApplication.translate("CoincidentConstraintTool", "⊙ On Circle")
            self._preview_text = scene.addText(text)
            self._preview_text.setDefaultTextColor(color)
            font = QFont()
            font.setPointSize(11)
            font.setBold(True)
            self._preview_text.setFont(font)
            self._preview_text.setFlag(
                QGraphicsTextItem.GraphicsItemFlag.ItemIgnoresTransformations
            )
            text_rect = self._preview_text.boundingRect()
            self._preview_text.setPos(
                end_pos.x() - text_rect.width() / 2,
                end_pos.y() - text_rect.height() - 20,
            )
            self._preview_text.setZValue(1002)
            self._graphics_items.append(self._preview_text)
        elif self._hovered_edge is not None:
            # Edge mode: show "⊥ On Edge" label near cursor
            color = PREVIEW_POINT_ON_EDGE_COLOR
            text = QCoreApplication.translate("CoincidentConstraintTool", "⊥ On Edge")
            self._preview_text = scene.addText(text)
            self._preview_text.setDefaultTextColor(color)
            font = QFont()
            font.setPointSize(11)
            font.setBold(True)
            self._preview_text.setFont(font)
            self._preview_text.setFlag(
                QGraphicsTextItem.GraphicsItemFlag.ItemIgnoresTransformations
            )
            text_rect = self._preview_text.boundingRect()
            self._preview_text.setPos(
                end_pos.x() - text_rect.width() / 2,
                end_pos.y() - text_rect.height() - 20,
            )
            self._preview_text.setZValue(1002)
            self._graphics_items.append(self._preview_text)
        else:
            # Vertex mode: dashed line + "⦿ Coincident" label at midpoint
            start = self._anchor_a.point
            color = self._PREVIEW_COLOR

            pen = QPen(color, 2, Qt.PenStyle.DashLine)
            self._preview_line = scene.addLine(QLineF(start, end_pos), pen)
            self._preview_line.setZValue(1001)
            self._graphics_items.append(self._preview_line)

            text = QCoreApplication.translate(
                "CoincidentConstraintTool", "⦿ Coincident"
            )
            mid_x = (start.x() + end_pos.x()) / 2
            mid_y = (start.y() + end_pos.y()) / 2

            self._preview_text = scene.addText(text)
            self._preview_text.setDefaultTextColor(color)
            font = QFont()
            font.setPointSize(11)
            font.setBold(True)
            self._preview_text.setFont(font)
            text_rect = self._preview_text.boundingRect()
            self._preview_text.setPos(
                mid_x - text_rect.width() / 2,
                mid_y - text_rect.height() / 2,
            )
            self._preview_text.setFlag(
                QGraphicsTextItem.GraphicsItemFlag.ItemIgnoresTransformations
            )
            self._preview_text.setZValue(1002)
            self._graphics_items.append(self._preview_text)


# ──────────────────────────────────────────────────────────────────────────────
# Point-on-Edge constraint tool
# ──────────────────────────────────────────────────────────────────────────────

PREVIEW_POINT_ON_EDGE_COLOR = QColor(0, 180, 160, 220)  # Teal-green for point-on-edge

# How close the cursor must be to an edge to snap to it (scene units / cm)
_EDGE_SNAP_THRESHOLD = 15.0


def _point_to_segment_distance(
    px: float,
    py: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
) -> float:
    """Return the perpendicular distance from point P to infinite line through A–B."""
    edx, edy = bx - ax, by - ay
    line_len_sq = edx * edx + edy * edy
    if line_len_sq < 1e-12:
        return math.sqrt((px - ax) ** 2 + (py - ay) ** 2)
    t = ((px - ax) * edx + (py - ay) * edy) / line_len_sq
    proj_x = ax + t * edx
    proj_y = ay + t * edy
    return math.sqrt((px - proj_x) ** 2 + (py - proj_y) ** 2)


class _EdgeResult:
    """Result of an edge-snap query."""

    __slots__ = (
        "item",
        "p1_scene",
        "p2_scene",
        "anchor_type",
        "idx_start",
        "idx_end",
        "dist",
    )

    def __init__(
        self,
        item,
        p1_scene: QPointF,
        p2_scene: QPointF,
        anchor_type,
        idx_start: int,
        idx_end: int,
        dist: float,
    ) -> None:
        self.item = item
        self.p1_scene = p1_scene
        self.p2_scene = p2_scene
        self.anchor_type = anchor_type
        self.idx_start = idx_start
        self.idx_end = idx_end
        self.dist = dist


class _CircleEdgeResult:
    """Result of a circle-perimeter snap query."""

    __slots__ = ("item", "center_scene", "radius", "dist")

    def __init__(self, item, center_scene: QPointF, radius: float, dist: float) -> None:
        self.item = item
        self.center_scene = center_scene
        self.radius = radius
        self.dist = dist


def _find_nearest_circle_edge(
    scene_pos: QPointF, scene_items
) -> _CircleEdgeResult | None:
    """Find the nearest CircleItem whose perimeter is within snap threshold of *scene_pos*."""
    from open_garden_planner.ui.canvas.items import CircleItem

    best: _CircleEdgeResult | None = None
    for item in scene_items:
        if not isinstance(item, CircleItem):
            continue
        rect = item.rect()
        radius = rect.width() / 2.0
        cx_local = rect.x() + radius
        cy_local = rect.y() + radius
        center = item.mapToScene(QPointF(cx_local, cy_local))
        dist_to_center = math.sqrt(
            (scene_pos.x() - center.x()) ** 2 + (scene_pos.y() - center.y()) ** 2
        )
        dist_to_perimeter = abs(dist_to_center - radius)
        if dist_to_perimeter < _EDGE_SNAP_THRESHOLD and (
            best is None or dist_to_perimeter < best.dist
        ):
            best = _CircleEdgeResult(item, center, radius, dist_to_perimeter)
    return best


def _find_nearest_edge(scene_pos: QPointF, scene_items) -> _EdgeResult | None:
    """Find the nearest edge to *scene_pos* within the snap threshold.

    Handles PolygonItem (CORNER vertices), PolylineItem (ENDPOINT vertices),
    and RectangleItem (CORNER vertices mapped from the bounding rect).

    Returns an _EdgeResult or None if nothing is within _EDGE_SNAP_THRESHOLD.
    """
    from open_garden_planner.core.measure_snapper import AnchorType
    from open_garden_planner.ui.canvas.items import (
        PolygonItem,
        PolylineItem,
        RectangleItem,
    )

    best: _EdgeResult | None = None

    def _check(item, p1: QPointF, p2: QPointF, at, i_start: int, i_end: int) -> None:
        nonlocal best
        d = _point_to_segment_distance(
            scene_pos.x(),
            scene_pos.y(),
            p1.x(),
            p1.y(),
            p2.x(),
            p2.y(),
        )
        if d < _EDGE_SNAP_THRESHOLD and (best is None or d < best.dist):
            best = _EdgeResult(
                item=item,
                p1_scene=p1,
                p2_scene=p2,
                anchor_type=at,
                idx_start=i_start,
                idx_end=i_end,
                dist=d,
            )

    for item in scene_items:
        if isinstance(item, RectangleItem):
            # Corner indices match measure_snapper._rectangle_anchors:
            # 0=TL, 1=TR, 2=BL, 3=BR
            r = item.rect()
            corners = [
                item.mapToScene(r.left(), r.top()),  # 0 TL
                item.mapToScene(r.right(), r.top()),  # 1 TR
                item.mapToScene(r.left(), r.bottom()),  # 2 BL
                item.mapToScene(r.right(), r.bottom()),  # 3 BR
            ]
            for i_start, i_end in ((0, 1), (1, 3), (2, 3), (0, 2)):
                _check(
                    item,
                    corners[i_start],
                    corners[i_end],
                    AnchorType.CORNER,
                    i_start,
                    i_end,
                )

        elif isinstance(item, PolygonItem):
            poly = item.polygon()
            n = poly.count()
            if n < 2:
                continue
            for i in range(n):
                _check(
                    item,
                    item.mapToScene(poly.at(i)),
                    item.mapToScene(poly.at((i + 1) % n)),
                    AnchorType.CORNER,
                    i,
                    (i + 1) % n,
                )

        elif isinstance(item, PolylineItem):
            pts = item.points
            n = len(pts)
            if n < 2:
                continue
            for i in range(n - 1):
                _check(
                    item,
                    item.mapToScene(pts[i]),
                    item.mapToScene(pts[i + 1]),
                    AnchorType.ENDPOINT,
                    i,
                    i + 1,
                )

    return best


# Angle constraint visual constants
PREVIEW_ANGLE_COLOR = QColor(200, 100, 0, 200)  # Orange for angle


class AngleInputDialog(QDialog):
    """Dialog for entering the target angle for an angle constraint.

    Provides common presets (90°, 45°, 60°, 120°) as quick buttons plus
    a numeric spin box for custom angles.
    """

    _PRESETS = [45.0, 60.0, 90.0, 120.0]

    def __init__(self, current_angle_deg: float, parent=None) -> None:
        from open_garden_planner.ui.operations.binding import bind_signal

        super().__init__(parent)
        self.setWindowTitle(
            QCoreApplication.translate("AngleInputDialog", "Set Angle Constraint")
        )
        self.setMinimumWidth(300)
        layout = QVBoxLayout(self)

        label = QLabel(
            QCoreApplication.translate(
                "AngleInputDialog", "Enter the target angle (degrees):"
            )
        )
        layout.addWidget(label)

        self._spin = QDoubleSpinBox()
        self._spin.setRange(1.0, 179.0)
        self._spin.setDecimals(1)
        self._spin.setSuffix("°")
        self._spin.setSingleStep(1.0)
        self._spin.setValue(round(current_angle_deg, 1))
        self._spin.selectAll()
        layout.addWidget(self._spin)

        current_label = QLabel(
            QCoreApplication.translate(
                "AngleInputDialog", "Current angle: {angle:.1f}°"
            ).format(angle=LocalizedNumber(current_angle_deg))
        )
        current_label.setProperty("secondary", True)
        current_label.setStyleSheet("font-style: italic;")
        layout.addWidget(current_label)

        # Preset buttons row
        preset_layout = QHBoxLayout()
        preset_label = QLabel(
            QCoreApplication.translate("AngleInputDialog", "Presets:")
        )
        preset_layout.addWidget(preset_label)
        for angle in self._PRESETS:
            btn = QPushButton(f"{angle:.0f}°")
            btn.setFixedWidth(50)
            bind_signal(
                btn.clicked,
                lambda _checked, a=angle: self._spin.setValue(a),
                view_only="Puts a preset angle into the dialog's field; the caller writes on OK.",
            )
            preset_layout.addWidget(btn)
        layout.addLayout(preset_layout)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def angle_degrees(self) -> float:
        """Return the entered angle in degrees."""
        return self._spin.value()


class AngleConstraintTool(BaseTool):
    """Tool for creating angle constraints between three object anchors.

    Workflow:
    1. Hover over objects to see anchor indicators (small circles).
    2. Click an anchor on object A (first ray endpoint).
    3. Click an anchor on object B (the vertex).
    4. Click an anchor on object C (second ray endpoint).
    5. A dialog appears to set the target angle (presets: 45°, 60°, 90°, 120°).
    6. The constraint is added via undo/redo.

    The angle constraint fixes the angle A-B-C at vertex B.
    """

    skip_anchor_snap = True  # Runs its own anchor picker.

    def __init__(self, view) -> None:
        super().__init__(view)
        self._anchor_a: AnchorPoint | None = None
        self._anchor_b: AnchorPoint | None = None  # vertex
        self._graphics_items: list = []
        self._anchor_indicators: list = []
        self._preview_line_a: QGraphicsLineItem | None = None
        self._preview_line_b: QGraphicsLineItem | None = None
        self._preview_text: QGraphicsTextItem | None = None
        self._selected_marker_a: QGraphicsEllipseItem | None = None
        self._selected_marker_b: QGraphicsEllipseItem | None = None

    @property
    def tool_type(self) -> ToolType:
        return ToolType.CONSTRAINT_ANGLE

    @property
    def display_name(self) -> str:
        return QCoreApplication.translate("AngleConstraintTool", "Angle Constraint")

    @property
    def shortcut(self) -> str:
        return ""

    @property
    def cursor(self) -> QCursor:
        return QCursor(Qt.CursorShape.CrossCursor)

    def activate(self) -> None:
        super().activate()
        self._reset()

    def deactivate(self) -> None:
        super().deactivate()
        self._reset()

    def _reset(self) -> None:
        self._anchor_a = None
        self._anchor_b = None
        self._clear_all_visuals()

    def _clear_all_visuals(self) -> None:
        scene = self._view.scene()
        if not scene:
            return
        for item in self._graphics_items:
            if item.scene():
                scene.removeItem(item)
        self._graphics_items.clear()
        self._clear_anchor_indicators()
        self._preview_line_a = None
        self._preview_line_b = None
        self._preview_text = None
        self._selected_marker_a = None
        self._selected_marker_b = None

    def _clear_anchor_indicators(self) -> None:
        scene = self._view.scene()
        if not scene:
            return
        for item in self._anchor_indicators:
            if item.scene():
                scene.removeItem(item)
        self._anchor_indicators.clear()

    def _show_anchor_indicators(self, scene_pos: QPointF) -> None:
        from open_garden_planner.ui.canvas.items import GardenItemMixin
        from open_garden_planner.ui.canvas.items.construction_item import (
            ConstructionCircleItem,
            ConstructionLineItem,
        )

        scene = self._view.scene()
        if not scene:
            return
        self._clear_anchor_indicators()
        items_at = scene.items(scene_pos)
        hovered_item = None
        for item in items_at:
            is_target = isinstance(
                item, (GardenItemMixin, ConstructionLineItem, ConstructionCircleItem)
            )
            if is_target and item.flags() & item.GraphicsItemFlag.ItemIsSelectable:
                hovered_item = item
                break
        if hovered_item is None:
            return
        from open_garden_planner.core.measure_snapper import get_anchor_points

        for anchor in get_anchor_points(hovered_item):
            r = ANCHOR_INDICATOR_RADIUS
            rect = QRectF(anchor.point.x() - r, anchor.point.y() - r, r * 2, r * 2)
            pen = QPen(ANCHOR_INDICATOR_COLOR, PEN_WIDTH)
            indicator = scene.addEllipse(rect, pen)
            indicator.setZValue(1002)
            self._anchor_indicators.append(indicator)

    def _find_nearest_anchor(self, scene_pos: QPointF) -> AnchorPoint | None:
        scene = self._view.scene()
        if not scene:
            return None
        return find_nearest_anchor(scene_pos, scene.items())

    def _show_selected_marker(
        self, anchor: AnchorPoint, color: QColor
    ) -> QGraphicsEllipseItem:
        scene = self._view.scene()
        r = ANCHOR_INDICATOR_RADIUS + 2
        rect = QRectF(anchor.point.x() - r, anchor.point.y() - r, r * 2, r * 2)
        pen = QPen(color, PEN_WIDTH)
        marker = scene.addEllipse(rect, pen)
        marker.setZValue(1003)
        self._graphics_items.append(marker)
        return marker

    def _update_preview(self, mouse_pos: QPointF) -> None:
        """Update preview lines showing the angle being formed."""
        scene = self._view.scene()
        if not scene:
            return
        color = PREVIEW_ANGLE_COLOR

        # Remove old preview items
        for attr in ("_preview_line_a", "_preview_line_b", "_preview_text"):
            item = getattr(self, attr)
            if item is not None and item.scene():
                scene.removeItem(item)
                if item in self._graphics_items:
                    self._graphics_items.remove(item)
            setattr(self, attr, None)

        pen = QPen(color, 2, Qt.PenStyle.DashLine)

        if self._anchor_a is None:
            return

        if self._anchor_b is None:
            # Phase 1: show line from A to mouse
            self._preview_line_a = scene.addLine(
                QLineF(self._anchor_a.point, mouse_pos), pen
            )
            self._preview_line_a.setZValue(1001)
            self._graphics_items.append(self._preview_line_a)
            return

        # Phase 2: anchor_a and anchor_b set, show both rays from B
        vertex = self._anchor_b.point
        end_a = self._anchor_a.point

        # Nearest anchor for C or mouse position
        nearest = self._find_nearest_anchor(mouse_pos)
        end_c = nearest.point if nearest else mouse_pos

        self._preview_line_a = scene.addLine(QLineF(vertex, end_a), pen)
        self._preview_line_a.setZValue(1001)
        self._graphics_items.append(self._preview_line_a)

        self._preview_line_b = scene.addLine(QLineF(vertex, end_c), pen)
        self._preview_line_b.setZValue(1001)
        self._graphics_items.append(self._preview_line_b)

        # Compute and display current angle
        ba_x, ba_y = end_a.x() - vertex.x(), end_a.y() - vertex.y()
        bc_x, bc_y = end_c.x() - vertex.x(), end_c.y() - vertex.y()
        ba_len = math.sqrt(ba_x**2 + ba_y**2)
        bc_len = math.sqrt(bc_x**2 + bc_y**2)
        if ba_len > 1e-6 and bc_len > 1e-6:
            cos_val = max(
                -1.0, min(1.0, (ba_x * bc_x + ba_y * bc_y) / (ba_len * bc_len))
            )
            angle_deg = math.degrees(math.acos(cos_val))
            text = _angle_preview_text(angle_deg)
            self._preview_text = scene.addText(text)
            self._preview_text.setDefaultTextColor(color)
            font = QFont()
            font.setPointSize(11)
            font.setBold(True)
            self._preview_text.setFont(font)
            self._preview_text.setFlag(
                QGraphicsTextItem.GraphicsItemFlag.ItemIgnoresTransformations
            )
            self._preview_text.setZValue(1002)
            text_rect = self._preview_text.boundingRect()
            self._preview_text.setPos(
                vertex.x() - text_rect.width() / 2,
                vertex.y() - text_rect.height() - 10,
            )
            self._graphics_items.append(self._preview_text)

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False

        anchor = self._find_nearest_anchor(scene_pos)
        if anchor is None:
            return True

        if self._anchor_a is None:
            # First click: select anchor A
            self._anchor_a = anchor
            self._clear_anchor_indicators()
            self._selected_marker_a = self._show_selected_marker(
                anchor, ANCHOR_SELECTED_COLOR
            )
            return True

        if self._anchor_b is None:
            # Second click: select anchor B (vertex)
            # Must not be the same anchor point as A (full identity includes type)
            if (
                hasattr(self._anchor_a.item, "item_id")
                and hasattr(anchor.item, "item_id")
                and self._anchor_a.item.item_id == anchor.item.item_id
                and self._anchor_a.anchor_type == anchor.anchor_type
                and self._anchor_a.anchor_index == anchor.anchor_index
            ):
                return True
            self._anchor_b = anchor
            self._selected_marker_b = self._show_selected_marker(
                anchor, QColor(0, 180, 0, 220)  # Green for vertex
            )
            return True

        # Third click: select anchor C and create constraint
        anchor_c = anchor
        if not (
            hasattr(self._anchor_a.item, "item_id")
            and hasattr(self._anchor_b.item, "item_id")
            and hasattr(anchor_c.item, "item_id")
        ):
            self._reset()
            return True

        # All three must be distinct anchor points (can be on the same item)
        anchor_keys = {
            (self._anchor_a.item.item_id, self._anchor_a.anchor_type, self._anchor_a.anchor_index),
            (self._anchor_b.item.item_id, self._anchor_b.anchor_type, self._anchor_b.anchor_index),
            (anchor_c.item.item_id, anchor_c.anchor_type, anchor_c.anchor_index),
        }
        if len(anchor_keys) < 3:
            return True

        # Compute current angle at vertex B
        vertex = self._anchor_b.point
        end_a = self._anchor_a.point
        end_c = anchor_c.point
        ba_x, ba_y = end_a.x() - vertex.x(), end_a.y() - vertex.y()
        bc_x, bc_y = end_c.x() - vertex.x(), end_c.y() - vertex.y()
        ba_len = math.sqrt(ba_x**2 + ba_y**2)
        bc_len = math.sqrt(bc_x**2 + bc_y**2)
        if ba_len < 1e-6 or bc_len < 1e-6:
            self._reset()
            return True

        cos_val = max(-1.0, min(1.0, (ba_x * bc_x + ba_y * bc_y) / (ba_len * bc_len)))
        current_angle_deg = math.degrees(math.acos(cos_val))

        dialog = AngleInputDialog(current_angle_deg, self._view)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            target_deg = dialog.angle_degrees()
            self._create_angle_constraint(
                self._anchor_a, self._anchor_b, anchor_c, target_deg
            )

        self._reset()
        return True

    def _create_angle_constraint(
        self,
        anchor_a: AnchorPoint,
        anchor_b: AnchorPoint,
        anchor_c: AnchorPoint,
        target_deg: float,
    ) -> None:
        """Create the angle constraint through the shared ``add_constraint`` body."""
        scene = self._view.scene()
        if not scene:
            return
        refused = self._view.apply_constraint(
            ConstraintType.ANGLE, anchor_a, anchor_b, anchor_c, value=target_deg
        )
        if refused is None:
            return
        if refused.code == "not_feasible":
            QMessageBox.warning(
                self._view,
                QCoreApplication.translate("ConstraintTool", "Conflicting Constraint"),
                QCoreApplication.translate(
                    "ConstraintTool",
                    "This constraint conflicts with existing constraints "
                    "and cannot be applied. The existing constraints are unchanged.",
                ),
            )
            return
        _log_refusal(refused)

    def mouse_move(self, _event: QMouseEvent, scene_pos: QPointF) -> bool:
        self._show_anchor_indicators(scene_pos)
        self._update_preview(scene_pos)
        return True

    def mouse_release(self, _event: QMouseEvent, _scene_pos: QPointF) -> bool:
        return False

    def key_press(self, event: QKeyEvent) -> bool:
        from open_garden_planner.ui.operations.binding import declare_key

        if event.key() == declare_key(
            "AngleConstraintTool.key_press",
            Qt.Key.Key_Escape,
            view_only="Clears the tool's picked points; no constraint was added yet.",
        ):
            self._reset()
            return True
        return False

    def cancel(self) -> None:
        self._reset()


# Symmetry constraint visual constants
PREVIEW_SYMMETRY_COLOR = QColor(140, 0, 180, 200)  # Purple for symmetry


class SymmetryAxisDialog(QDialog):
    """Dialog for choosing the symmetry axis (horizontal or vertical)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(
            QCoreApplication.translate("SymmetryAxisDialog", "Set Symmetry Axis")
        )
        self.setMinimumWidth(260)
        layout = QVBoxLayout(self)

        label = QLabel(
            QCoreApplication.translate("SymmetryAxisDialog", "Mirror across axis:")
        )
        layout.addWidget(label)

        self._combo = QComboBox()
        self._combo.addItem(
            QCoreApplication.translate(
                "SymmetryAxisDialog", "Horizontal axis (mirror top/bottom)"
            ),
            "H",
        )
        self._combo.addItem(
            QCoreApplication.translate(
                "SymmetryAxisDialog", "Vertical axis (mirror left/right)"
            ),
            "V",
        )
        layout.addWidget(self._combo)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def axis(self) -> str:
        """Return 'H' for horizontal axis or 'V' for vertical axis."""
        return self._combo.currentData()


class SymmetryConstraintTool(BaseTool):
    """Tool for creating symmetry (mirror) constraints between two object anchors.

    Workflow:
    1. Hover to see anchor indicators on objects.
    2. Click anchor A on object A.
    3. Click anchor B on object B.
    4. Choose axis (H or V) in dialog.
    5. The symmetry constraint is added: B mirrors A across the midpoint axis.
    """

    skip_anchor_snap = True  # Runs its own anchor picker.

    def __init__(self, view) -> None:
        super().__init__(view)
        self._anchor_a: AnchorPoint | None = None
        self._graphics_items: list = []
        self._anchor_indicators: list = []
        self._preview_line: QGraphicsLineItem | None = None
        self._preview_text: QGraphicsTextItem | None = None
        self._selected_marker: QGraphicsEllipseItem | None = None

    @property
    def tool_type(self) -> ToolType:
        return ToolType.CONSTRAINT_SYMMETRY

    @property
    def display_name(self) -> str:
        return QCoreApplication.translate(
            "SymmetryConstraintTool", "Symmetry Constraint"
        )

    @property
    def shortcut(self) -> str:
        return ""

    @property
    def cursor(self) -> QCursor:
        return QCursor(Qt.CursorShape.CrossCursor)

    def activate(self) -> None:
        super().activate()
        self._reset()

    def deactivate(self) -> None:
        super().deactivate()
        self._reset()

    def _reset(self) -> None:
        self._anchor_a = None
        self._clear_all_visuals()

    def _clear_all_visuals(self) -> None:
        scene = self._view.scene()
        if not scene:
            return
        for item in self._graphics_items:
            if item.scene():
                scene.removeItem(item)
        self._graphics_items.clear()
        self._clear_anchor_indicators()
        self._preview_line = None
        self._preview_text = None
        self._selected_marker = None

    def _clear_anchor_indicators(self) -> None:
        scene = self._view.scene()
        if not scene:
            return
        for item in self._anchor_indicators:
            if item.scene():
                scene.removeItem(item)
        self._anchor_indicators.clear()

    def _show_anchor_indicators(self, scene_pos: QPointF) -> None:
        from open_garden_planner.ui.canvas.items import GardenItemMixin
        from open_garden_planner.ui.canvas.items.construction_item import (
            ConstructionCircleItem,
            ConstructionLineItem,
        )

        scene = self._view.scene()
        if not scene:
            return
        self._clear_anchor_indicators()
        items_at = scene.items(scene_pos)
        hovered_item = None
        for item in items_at:
            is_target = isinstance(
                item, (GardenItemMixin, ConstructionLineItem, ConstructionCircleItem)
            )
            if is_target and item.flags() & item.GraphicsItemFlag.ItemIsSelectable:
                hovered_item = item
                break
        if hovered_item is None:
            return
        for anchor in get_anchor_points(hovered_item):
            r = ANCHOR_INDICATOR_RADIUS
            rect = QRectF(anchor.point.x() - r, anchor.point.y() - r, r * 2, r * 2)
            pen = QPen(ANCHOR_INDICATOR_COLOR, PEN_WIDTH)
            indicator = scene.addEllipse(rect, pen)
            indicator.setZValue(1002)
            self._anchor_indicators.append(indicator)

    def _find_nearest_anchor(self, scene_pos: QPointF) -> AnchorPoint | None:
        scene = self._view.scene()
        if not scene:
            return None
        return find_nearest_anchor(scene_pos, scene.items())

    def _show_selected_anchor(self, anchor: AnchorPoint) -> None:
        scene = self._view.scene()
        if not scene:
            return
        r = ANCHOR_INDICATOR_RADIUS + 2
        rect = QRectF(anchor.point.x() - r, anchor.point.y() - r, r * 2, r * 2)
        pen = QPen(ANCHOR_SELECTED_COLOR, PEN_WIDTH)
        self._selected_marker = scene.addEllipse(rect, pen)
        self._selected_marker.setZValue(1003)
        self._graphics_items.append(self._selected_marker)

    def _update_preview(self, end_pos: QPointF) -> None:
        scene = self._view.scene()
        if not scene or self._anchor_a is None:
            return

        start = self._anchor_a.point
        color = PREVIEW_SYMMETRY_COLOR

        if self._preview_line and self._preview_line.scene():
            scene.removeItem(self._preview_line)
            self._graphics_items.remove(self._preview_line)
        if self._preview_text and self._preview_text.scene():
            scene.removeItem(self._preview_text)
            self._graphics_items.remove(self._preview_text)

        pen = QPen(color, 2, Qt.PenStyle.DashLine)
        self._preview_line = scene.addLine(QLineF(start, end_pos), pen)
        self._preview_line.setZValue(1001)
        self._graphics_items.append(self._preview_line)

        text = QCoreApplication.translate("SymmetryConstraintTool", "\u27fa SYM")
        mid_x = (start.x() + end_pos.x()) / 2
        mid_y = (start.y() + end_pos.y()) / 2
        self._preview_text = scene.addText(text)
        self._preview_text.setDefaultTextColor(color)
        font = QFont()
        font.setPointSize(11)
        font.setBold(True)
        self._preview_text.setFont(font)
        text_rect = self._preview_text.boundingRect()
        self._preview_text.setPos(
            mid_x - text_rect.width() / 2, mid_y - text_rect.height() / 2
        )
        self._preview_text.setFlag(
            QGraphicsTextItem.GraphicsItemFlag.ItemIgnoresTransformations
        )
        self._preview_text.setZValue(1002)
        self._graphics_items.append(self._preview_text)

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False

        anchor = self._find_nearest_anchor(scene_pos)
        if anchor is None:
            return True

        if self._anchor_a is None:
            self._anchor_a = anchor
            self._clear_anchor_indicators()
            self._show_selected_anchor(anchor)
            return True

        # Second click: select anchor B
        anchor_b = anchor
        if (
            hasattr(self._anchor_a.item, "item_id")
            and hasattr(anchor_b.item, "item_id")
            and self._anchor_a.item.item_id == anchor_b.item.item_id
            and self._anchor_a.anchor_index == anchor_b.anchor_index
        ):
            return True  # Same anchor point — skip

        dialog = SymmetryAxisDialog(self._view)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            axis = dialog.axis()
            self._create_symmetry_constraint(self._anchor_a, anchor_b, axis)

        self._reset()
        return True

    def _create_symmetry_constraint(
        self,
        anchor_a: AnchorPoint,
        anchor_b: AnchorPoint,
        axis: str,
    ) -> None:
        """Create the symmetry constraint through the shared ``add_constraint`` body.

        The axis is set to the midpoint between the two anchors at creation time
        (by the operation), so the constraint is immediately satisfied.
        """
        scene = self._view.scene()
        if not scene:
            return
        if not hasattr(anchor_a.item, "item_id") or not hasattr(
            anchor_b.item, "item_id"
        ):
            return
        constraint_type = (
            ConstraintType.SYMMETRY_HORIZONTAL if axis == "H"
            else ConstraintType.SYMMETRY_VERTICAL
        )
        refused = self._view.apply_constraint(constraint_type, anchor_a, anchor_b)
        if refused is not None:
            _log_refusal(refused)

    def mouse_move(self, _event: QMouseEvent, scene_pos: QPointF) -> bool:
        self._show_anchor_indicators(scene_pos)
        if self._anchor_a is not None:
            anchor = self._find_nearest_anchor(scene_pos)
            end = anchor.point if anchor else scene_pos
            self._update_preview(end)
        return True

    def mouse_release(self, _event: QMouseEvent, _scene_pos: QPointF) -> bool:
        return False

    def key_press(self, event: QKeyEvent) -> bool:
        from open_garden_planner.ui.operations.binding import declare_key

        if event.key() == declare_key(
            "SymmetryConstraintTool.key_press",
            Qt.Key.Key_Escape,
            view_only="Clears the tool's picked points; no constraint was added yet.",
        ):
            self._reset()
            return True
        return False

    def cancel(self) -> None:
        self._reset()


# ─── Parallel constraint ──────────────────────────────────────────────────────

PREVIEW_PARALLEL_COLOR = QColor(20, 160, 100, 200)  # Green for parallel


_RotationChange = tuple[QGraphicsItem, float, float, Callable[[QGraphicsItem, float], None]]


def _rotation_component(graph: ConstraintGraph, start_id: UUID) -> set[UUID]:
    """Objects whose existing orientation constraints require co-rotation."""
    result = {start_id}
    pending = [start_id]
    while pending:
        current = pending.pop()
        for constraint in graph.get_item_constraints(current):
            if constraint.constraint_type not in {
                ConstraintType.PARALLEL, ConstraintType.PERPENDICULAR,
            }:
                continue
            for other in (constraint.anchor_a.item_id, constraint.anchor_b.item_id):
                if other not in result:
                    result.add(other)
                    pending.append(other)
    return result


def plan_edge_rotation(
    view: CanvasView,
    edge_a: AnchorPoint,
    edge_b: AnchorPoint,
    alpha_a: float,
    alpha_b: float,
    *,
    perpendicular: bool,
) -> tuple[float, list[_RotationChange]] | None:
    """Plan one atomic orientation edit without rotating FIXED geometry.

    Keep the established second-edge preference, including the first-edge
    fallback for existing orientation chains. A chain is one rotation group:
    any FIXED member pins it. Try the other group before refusing the edit.
    Returns ``None`` when neither can turn; it opens no window (#819).
    """
    from typing import Any

    from open_garden_planner.ui.canvas.geometry_apply import apply_rotation

    scene: Any = view.scene()
    if scene is None:
        return None
    graph = scene.constraint_graph
    offset = 90.0 if perpendicular else 0.0
    delta_b = (alpha_a + offset - alpha_b + 90.0) % 180.0 - 90.0
    if abs(delta_b) <= 0.01:
        # An already satisfied relation needs no geometry edit, even if fixed.
        return edge_b.item.rotation(), []
    delta_a = (alpha_b + offset - alpha_a + 90.0) % 180.0 - 90.0
    candidates = [(edge_b.item, edge_a.item, delta_b), (edge_a.item, edge_b.item, delta_a)]
    if graph.has_rotation_constraint(edge_b.item.item_id):
        candidates.reverse()
    items_by_id = {
        item.item_id: item
        for item in scene.items()
        if hasattr(item, "item_id") and hasattr(item, "_apply_rotation")
    }
    fixed_ids = graph.fixed_item_ids()
    for moving, reference, delta in candidates:
        group = _rotation_component(graph, moving.item_id)
        if group & fixed_ids or reference.item_id in group:
            continue
        if not group.issubset(items_by_id):
            continue
        changes: list[_RotationChange] = []
        for item_id in sorted(group, key=str):
            item = items_by_id[item_id]
            old_angle = item.rotation()
            changes.append((item, old_angle, old_angle + delta, apply_rotation))
        return moving.rotation() + delta, changes
    # The caller refuses ("rotation_blocked"); the tool shows the message (#819).
    return None


_plan_edge_rotation = plan_edge_rotation


def compute_edge_scene_angle(edge_anchor: AnchorPoint) -> float | None:
    """Compute the scene angle (degrees [0, 180)) of the edge identified by edge_anchor.

    Works for rectangles (EDGE_* anchors), polygons and polylines
    (EDGE_* midpoints with anchor_index = edge/segment index).
    Returns the angle in degrees [0, 180) or None if not computable.
    """
    import math as _math

    from open_garden_planner.core.measure_snapper import AnchorType, get_anchor_points
    from open_garden_planner.ui.canvas.items import PolylineItem, RectangleItem
    from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem

    item = edge_anchor.item
    anchor_type = edge_anchor.anchor_type
    anchor_index = edge_anchor.anchor_index
    anchors = get_anchor_points(item)

    if isinstance(item, RectangleItem):
        corner_map = {
            AnchorType.EDGE_TOP: (0, 1),
            AnchorType.EDGE_BOTTOM: (2, 3),
            AnchorType.EDGE_LEFT: (0, 2),
            AnchorType.EDGE_RIGHT: (1, 3),
        }
        if anchor_type not in corner_map:
            return None
        i0, i1 = corner_map[anchor_type]
        corners = {
            a.anchor_index: a.point
            for a in anchors
            if a.anchor_type == AnchorType.CORNER
        }
        if i0 not in corners or i1 not in corners:
            return None
        p1, p2 = corners[i0], corners[i1]
    elif isinstance(item, PolygonItem):
        polygon = item.polygon()
        n = polygon.count()
        if n < 2:
            return None
        i = anchor_index
        p1 = item.mapToScene(polygon.at(i))
        p2 = item.mapToScene(polygon.at((i + 1) % n))
    elif isinstance(item, PolylineItem):
        pts = item.points
        i = anchor_index
        if i < 0 or i + 1 >= len(pts):
            return None
        p1 = item.mapToScene(pts[i])
        p2 = item.mapToScene(pts[i + 1])
    else:
        return None

    dx = p2.x() - p1.x()
    dy = p2.y() - p1.y()
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        return None
    return _math.degrees(_math.atan2(dy, dx)) % 180.0


_compute_edge_scene_angle = compute_edge_scene_angle


def _find_nearest_edge_anchor(scene_pos, scene_items):
    """Find the nearest edge-midpoint anchor (EDGE_* type) across all garden items."""
    import math as _math

    from open_garden_planner.core.measure_snapper import AnchorType, get_anchor_points
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    SNAP_THRESHOLD = 40.0
    best = None
    best_dist = SNAP_THRESHOLD
    edge_types = {
        AnchorType.EDGE_TOP,
        AnchorType.EDGE_BOTTOM,
        AnchorType.EDGE_LEFT,
        AnchorType.EDGE_RIGHT,
    }

    for item in scene_items:
        if not isinstance(item, GardenItemMixin):
            continue
        if not (item.flags() & item.GraphicsItemFlag.ItemIsSelectable):
            continue
        for anchor in get_anchor_points(item):
            if anchor.anchor_type not in edge_types:
                continue
            dx = anchor.point.x() - scene_pos.x()
            dy = anchor.point.y() - scene_pos.y()
            dist = _math.sqrt(dx * dx + dy * dy)
            if dist < best_dist:
                best_dist = dist
                best = anchor

    return best


def edge_anchor_to_endpoints(anchor) -> tuple[AnchorPoint, AnchorPoint] | None:
    """Resolve an edge anchor to its concrete endpoint anchors."""
    from open_garden_planner.ui.canvas.items import PolylineItem, RectangleItem
    from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem

    item = anchor.item
    if isinstance(item, RectangleItem):
        corner_pairs = {
            AnchorType.EDGE_TOP: (0, 1),
            AnchorType.EDGE_BOTTOM: (2, 3),
            AnchorType.EDGE_LEFT: (0, 2),
            AnchorType.EDGE_RIGHT: (1, 3),
        }
        pair = corner_pairs.get(anchor.anchor_type)
        if pair is None:
            return None
        corners = {
            a.anchor_index: a
            for a in get_anchor_points(item)
            if a.anchor_type == AnchorType.CORNER
        }
        if pair[0] not in corners or pair[1] not in corners:
            return None
        return corners[pair[0]], corners[pair[1]]

    if isinstance(item, PolygonItem):
        polygon = item.polygon()
        n = polygon.count()
        if n < 2:
            return None
        i = anchor.anchor_index
        p1 = AnchorPoint(
            point=item.mapToScene(polygon.at(i)),
            anchor_type=AnchorType.CORNER,
            item=item,
            anchor_index=i,
        )
        p2_index = (i + 1) % n
        p2 = AnchorPoint(
            point=item.mapToScene(polygon.at(p2_index)),
            anchor_type=AnchorType.CORNER,
            item=item,
            anchor_index=p2_index,
        )
        return p1, p2

    if isinstance(item, PolylineItem):
        points = item.points
        i = anchor.anchor_index
        if i < 0 or i + 1 >= len(points):
            return None
        p1 = AnchorPoint(
            point=item.mapToScene(points[i]),
            anchor_type=AnchorType.ENDPOINT,
            item=item,
            anchor_index=i,
        )
        p2 = AnchorPoint(
            point=item.mapToScene(points[i + 1]),
            anchor_type=AnchorType.ENDPOINT,
            item=item,
            anchor_index=i + 1,
        )
        return p1, p2

    return None


_edge_anchor_to_endpoints = edge_anchor_to_endpoints


def compute_equal_dimension(anchor) -> float | None:
    """Compute the relevant 'size' dimension for an EQUAL constraint anchor.

    - CircleItem + any EDGE_* → radius
    - RectangleItem + EDGE_TOP/EDGE_BOTTOM → rect width
    - RectangleItem + EDGE_LEFT/EDGE_RIGHT → rect height
    - PolygonItem / PolylineItem + EDGE_* (with index) → segment length

    Returns the dimension in scene units (cm), or None if not computable.
    """
    import math as _math

    from open_garden_planner.core.measure_snapper import AnchorType
    from open_garden_planner.ui.canvas.items import PolylineItem, RectangleItem
    from open_garden_planner.ui.canvas.items.circle_item import CircleItem
    from open_garden_planner.ui.canvas.items.polygon_item import PolygonItem

    item = anchor.item
    anchor_type = anchor.anchor_type
    anchor_index = anchor.anchor_index

    if isinstance(item, CircleItem):
        return item._radius

    if isinstance(item, RectangleItem):
        rect = item.rect()
        if anchor_type in (AnchorType.EDGE_TOP, AnchorType.EDGE_BOTTOM):
            return abs(rect.width())
        if anchor_type in (AnchorType.EDGE_LEFT, AnchorType.EDGE_RIGHT):
            return abs(rect.height())
        return None

    if isinstance(item, PolygonItem):
        polygon = item.polygon()
        n = polygon.count()
        if n < 2:
            return None
        i = anchor_index
        p1 = item.mapToScene(polygon.at(i))
        p2 = item.mapToScene(polygon.at((i + 1) % n))
        dx, dy = p2.x() - p1.x(), p2.y() - p1.y()
        return _math.sqrt(dx * dx + dy * dy)

    if isinstance(item, PolylineItem):
        pts = item.points
        i = anchor_index
        if i < 0 or i + 1 >= len(pts):
            return None
        p1 = item.mapToScene(pts[i])
        p2 = item.mapToScene(pts[i + 1])
        dx, dy = p2.x() - p1.x(), p2.y() - p1.y()
        return _math.sqrt(dx * dx + dy * dy)

    return None


_compute_equal_dimension = compute_equal_dimension


def _apply_partner_extents(item: QGraphicsItem, width: float, height: float) -> None:
    """Resize an EQUAL-constraint partner to ``width`` x ``height``, centre held.

    ``ResizeItemCommand`` has **two** callable injection points — ``apply_func``
    and each ``partner_resizes`` entry's apply function — and it executes both on
    execute and undo. The US-D2.2 geometry-apply extraction enumerated only the
    first, so these partner appliers kept their own hand-rolled geometry and the
    rotation bug that came with it. This routes them through the same
    ``geometry_apply`` path as everything else rect-backed.

    Note ``circle_apply`` above is deliberately NOT routed here: it rebuilds the
    rect around the *same* local centre, so ``_center``, ``rect().center()`` and
    ``transformOriginPoint`` all stay coincident and it is already
    rotation-correct (verified by measurement, not assumed).
    """
    from open_garden_planner.ui.canvas.geometry_apply import (
        apply_rect_like_geometry,
        build_rect_resize,
    )

    _old, new_geometry = build_rect_resize(item, width, height, keep_center=True)
    apply_rect_like_geometry(item, new_geometry)


def build_equal_resize_fn(
    item: QGraphicsItem, anchor_type: AnchorType,
) -> tuple[float | None, Callable[[QGraphicsItem, float], None] | None]:
    """Return (old_size, apply_fn) for resizing item to equalize its dimension.

    apply_fn(item, new_size) resizes the item while keeping its visual center.
    Returns (None, None) if the item/anchor combination is not resizable.
    """
    from open_garden_planner.core.measure_snapper import AnchorType
    from open_garden_planner.ui.canvas.items import RectangleItem
    from open_garden_planner.ui.canvas.items.circle_item import CircleItem

    if isinstance(item, CircleItem):
        old_size = item._radius

        def circle_apply(it: QGraphicsItem, new_r: float) -> None:
            assert isinstance(it, CircleItem)
            r = it.rect()
            cx = r.x() + r.width() / 2
            cy = r.y() + r.height() / 2
            it.setRect(cx - new_r, cy - new_r, 2 * new_r, 2 * new_r)
            it._radius = new_r
            it.update_resize_handles()
            it._position_label()

        return old_size, circle_apply

    if isinstance(item, RectangleItem):
        rect = item.rect()
        if anchor_type in (AnchorType.EDGE_TOP, AnchorType.EDGE_BOTTOM):
            old_size = abs(rect.width())

            def rect_width_apply(it: QGraphicsItem, new_w: float) -> None:
                assert isinstance(it, RectangleItem)
                # Centre-preserving, via the canonical apply path. The previous
                # hand-rolled version solved for a new pos assuming NO rotation
                # (it treated the scene centre as pos + rect-centre), so an
                # EQUAL-constrained ROTATED partner drifted: measured 25.9 cm at
                # 30 degrees and 70.7 cm at 90, with the stored centre ending up
                # that far from the visible one (#219). build_rect_resize does
                # the same job rotation-correctly and re-pins the origin.
                _apply_partner_extents(it, new_w, it.rect().height())

            return old_size, rect_width_apply

        if anchor_type in (AnchorType.EDGE_LEFT, AnchorType.EDGE_RIGHT):
            old_size = abs(rect.height())

            def rect_height_apply(it: QGraphicsItem, new_h: float) -> None:
                assert isinstance(it, RectangleItem)
                # See rect_width_apply — same rotation bug, same fix.
                _apply_partner_extents(it, it.rect().width(), new_h)

            return old_size, rect_height_apply

    return None, None


_build_equal_resize_fn = build_equal_resize_fn


def _capture_equal_partner_pre_states(source_item, scene) -> list:
    """Snapshot ALL transitively EQUAL-connected partner sizes before a resize drag.

    Performs a BFS through the full EQUAL constraint chain so that every item
    reachable from source_item (however many hops) is captured for undo bundling.

    Returns list of (partner_item, old_size, apply_fn, partner_anchor_type).
    """
    import collections

    from open_garden_planner.core.constraints import ConstraintType
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    if not hasattr(source_item, "item_id") or not hasattr(scene, "constraint_graph"):
        return []

    graph = scene.constraint_graph
    item_map = {
        it.item_id: it
        for it in scene.items()
        if isinstance(it, GardenItemMixin) and hasattr(it, "item_id")
    }

    results = []
    visited: set = {source_item.item_id}
    queue = collections.deque([source_item])

    while queue:
        current = queue.popleft()
        for c in graph.get_item_constraints(current.item_id):
            if c.constraint_type != ConstraintType.EQUAL:
                continue

            if c.anchor_a.item_id == current.item_id:
                partner_id = c.anchor_b.item_id
                partner_anchor_type = c.anchor_b.anchor_type
            else:
                partner_id = c.anchor_a.item_id
                partner_anchor_type = c.anchor_a.anchor_type

            if partner_id in visited:
                continue
            visited.add(partner_id)

            partner = item_map.get(partner_id)
            if partner is None:
                continue

            old_size, apply_fn = _build_equal_resize_fn(partner, partner_anchor_type)
            if apply_fn is None:
                continue

            results.append((partner, old_size, apply_fn, partner_anchor_type))
            queue.append(partner)

    return results


def _apply_equal_propagation_live(source_item, scene) -> None:
    """Resize ALL transitively EQUAL-connected items to match source_item's current size.

    Performs a BFS so that chains like A→B→C→D all update in one call.
    At each hop the dimension is re-computed from the just-resized item so
    that the correct dimension (width vs height vs radius) is propagated even
    when anchor types differ along the chain.

    Guard against re-entrancy before calling this. The caller restores the trial
    geometry if a downstream partner refuses the new size.
    """
    import collections

    from open_garden_planner.core.constraints import ConstraintType
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    if not hasattr(source_item, "item_id") or not hasattr(scene, "constraint_graph"):
        return

    graph = scene.constraint_graph
    item_map = {
        it.item_id: it
        for it in scene.items()
        if isinstance(it, GardenItemMixin) and hasattr(it, "item_id")
    }

    class _AP:
        def __init__(self, item, anchor_type, anchor_index: int) -> None:
            self.item = item
            self.anchor_type = anchor_type
            self.anchor_index = anchor_index

    # BFS: each entry is the item we just finished resizing.
    # We compute its current dimension for each outgoing EQUAL constraint and
    # propagate to partners that haven't been updated yet.
    visited: set = {source_item.item_id}
    queue = collections.deque([source_item])

    while queue:
        current = queue.popleft()
        for c in graph.get_item_constraints(current.item_id):
            if c.constraint_type != ConstraintType.EQUAL:
                continue

            if c.anchor_a.item_id == current.item_id:
                src_type = c.anchor_a.anchor_type
                src_idx = c.anchor_a.anchor_index
                partner_id = c.anchor_b.item_id
                partner_type = c.anchor_b.anchor_type
            else:
                src_type = c.anchor_b.anchor_type
                src_idx = c.anchor_b.anchor_index
                partner_id = c.anchor_a.item_id
                partner_type = c.anchor_a.anchor_type

            if partner_id in visited:
                continue

            # Compute the current item's dimension for this constraint's port.
            # If the dimension doesn't match what was propagated (e.g. a rectangle
            # whose height is being queried but only its width changed), skip.
            new_size = _compute_equal_dimension(_AP(current, src_type, src_idx))
            if new_size is None:
                continue

            partner = item_map.get(partner_id)
            if partner is None:
                continue

            old_size, apply_fn = _build_equal_resize_fn(partner, partner_type)
            if apply_fn is None:
                continue
            # Rotated polygon edge lengths pass through scene coordinates.
            # Ignore roundoff before deciding that a locked partner must move.
            if old_size is None or not math.isclose(old_size, new_size, rel_tol=0.0, abs_tol=1e-9):
                if scene.is_layer_locked(partner.layer_id):
                    from open_garden_planner.core.operations import OperationRefused

                    raise OperationRefused(
                        "locked_layer",
                        f"EQUAL would resize {partner_id} on a locked layer. "
                        "Unlock the layer first (set_layer_property).",
                    )
                apply_fn(partner, new_size)
            visited.add(partner_id)
            queue.append(partner)


# ─── Equal-size constraint ─────────────────────────────────────────────────────

PREVIEW_EQUAL_COLOR = QColor(200, 100, 0, 200)  # Amber for equal-size constraint


class EdgeLengthConstraintTool(BaseTool):
    """Tool for creating direct edge-length constraints by clicking an edge."""

    skip_anchor_snap = True  # Runs its own anchor picker.

    def __init__(self, view) -> None:
        super().__init__(view)
        self._edge_indicators: list = []
        self._graphics_items: list = []
        self._selected_marker = None
        self._preview_line = None
        self._preview_text = None
        self._current_edge = None

    @property
    def tool_type(self) -> ToolType:
        return ToolType.CONSTRAINT_EDGE_LENGTH

    @property
    def display_name(self) -> str:
        return QCoreApplication.translate(
            "EdgeLengthConstraintTool", "Edge Length Constraint"
        )

    @property
    def shortcut(self) -> str:
        return ""

    @property
    def cursor(self) -> QCursor:
        return QCursor(Qt.CursorShape.CrossCursor)

    def activate(self) -> None:
        super().activate()
        self._reset()

    def deactivate(self) -> None:
        super().deactivate()
        self._reset()

    def _reset(self) -> None:
        self._current_edge = None
        self._clear_all_visuals()

    def _clear_all_visuals(self) -> None:
        scene = self._view.scene()
        if not scene:
            return
        for item in self._graphics_items:
            if item.scene():
                scene.removeItem(item)
        self._graphics_items.clear()
        for item in self._edge_indicators:
            if item.scene():
                scene.removeItem(item)
        self._edge_indicators.clear()
        self._selected_marker = None
        self._preview_line = None
        self._preview_text = None

    def _show_edge_indicators(self, scene_pos: QPointF) -> None:
        scene = self._view.scene()
        if not scene:
            return
        for item in self._edge_indicators:
            if item.scene():
                scene.removeItem(item)
        self._edge_indicators.clear()

        hovered_edge = _find_nearest_edge_anchor(scene_pos, scene.items())
        if hovered_edge is None:
            return
        self._current_edge = hovered_edge
        r = ANCHOR_INDICATOR_RADIUS
        rect = QRectF(
            hovered_edge.point.x() - r, hovered_edge.point.y() - r, r * 2, r * 2
        )
        pen = QPen(PREVIEW_LINE_COLOR, PEN_WIDTH)
        indicator = scene.addEllipse(rect, pen)
        indicator.setZValue(1002)
        self._edge_indicators.append(indicator)

        endpoints = _edge_anchor_to_endpoints(hovered_edge)
        if endpoints is not None:
            p1, p2 = endpoints
            if self._preview_line and self._preview_line.scene():
                scene.removeItem(self._preview_line)
                self._graphics_items.remove(self._preview_line)
            if self._preview_text and self._preview_text.scene():
                scene.removeItem(self._preview_text)
                self._graphics_items.remove(self._preview_text)
            pen = QPen(PREVIEW_LINE_COLOR, 2, Qt.PenStyle.DashLine)
            self._preview_line = scene.addLine(QLineF(p1.point, p2.point), pen)
            self._preview_line.setZValue(1001)
            self._graphics_items.append(self._preview_line)
            length_cm = QLineF(p1.point, p2.point).length()
            self._preview_text = scene.addText(_distance_preview_text(length_cm))
            self._preview_text.setDefaultTextColor(PREVIEW_LINE_COLOR)
            font = QFont()
            font.setPointSize(11)
            font.setBold(True)
            self._preview_text.setFont(font)
            mid_x = (p1.point.x() + p2.point.x()) / 2
            mid_y = (p1.point.y() + p2.point.y()) / 2
            text_rect = self._preview_text.boundingRect()
            self._preview_text.setPos(
                mid_x - text_rect.width() / 2, mid_y - text_rect.height() / 2
            )
            self._preview_text.setFlag(
                QGraphicsTextItem.GraphicsItemFlag.ItemIgnoresTransformations
            )
            self._preview_text.setZValue(1002)
            self._graphics_items.append(self._preview_text)

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        scene = self._view.scene()
        if not scene:
            return True
        edge = _find_nearest_edge_anchor(scene_pos, scene.items())
        if edge is None:
            return True
        endpoints = _edge_anchor_to_endpoints(edge)
        if endpoints is None:
            return True
        p1, p2 = endpoints
        current_length = QLineF(p1.point, p2.point).length()
        dialog = DistanceInputDialog(current_length, self._view)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return True
        target_cm = dialog.distance_cm()
        if not hasattr(edge.item, "item_id"):
            return True
        # The shared body probes a rectangle's proposed size (restoring its exact
        # geometry on refusal or on a probe error) and solves a polygon (#819).
        try:
            refused = self._view.apply_constraint(
                ConstraintType.EDGE_LENGTH, edge, value=target_cm
            )
            if refused is not None and refused.code == "not_feasible":
                QMessageBox.warning(
                    self._view,
                    QCoreApplication.translate(
                        "EdgeLengthConstraintTool", "Conflicting Constraint"
                    ),
                    QCoreApplication.translate(
                        "EdgeLengthConstraintTool",
                        "This constraint conflicts with existing constraints and cannot be applied. The existing constraints are unchanged.",
                    ),
                )
            elif refused is not None:
                _log_refusal(refused)
        finally:
            self._reset()
        return True

    def mouse_move(self, _event: QMouseEvent, scene_pos: QPointF) -> bool:
        self._show_edge_indicators(scene_pos)
        return True

    def mouse_release(self, _event: QMouseEvent, _scene_pos: QPointF) -> bool:
        return False

    def key_press(self, event: QKeyEvent) -> bool:
        from open_garden_planner.ui.operations.binding import declare_key

        if event.key() == declare_key(
            "EdgeLengthConstraintTool.key_press",
            Qt.Key.Key_Escape,
            view_only="Clears the tool's picked points; no constraint was added yet.",
        ):
            self._reset()
            return True
        return False

    def cancel(self) -> None:
        self._reset()


class EqualConstraintTool(BaseTool):
    """Tool for creating equal-size constraints between two items.

    Workflow:
    1. Hover over an item — edge midpoints are highlighted (amber circles).
    2. Click an edge midpoint on object A (reference):
       - EDGE_TOP/BOTTOM on rectangle → locks width
       - EDGE_LEFT/RIGHT on rectangle → locks height
       - any EDGE_* on circle → locks radius
       - EDGE_* (with index) on polygon/polyline → locks segment length
    3. Click an edge midpoint on object B — object B is immediately resized so
       its corresponding dimension equals object A's dimension.
    4. The constraint is stored with undo/redo bundling the resize.
    """

    skip_anchor_snap = True  # Runs its own anchor picker.

    def __init__(self, view) -> None:
        super().__init__(view)
        self._anchor_a = None
        self._graphics_items: list = []
        self._edge_indicators: list = []
        self._selected_marker = None
        self._preview_line = None
        self._preview_text = None

    @property
    def tool_type(self) -> ToolType:
        return ToolType.CONSTRAINT_EQUAL

    @property
    def display_name(self) -> str:
        return QCoreApplication.translate(
            "EqualConstraintTool", "Equal Size Constraint"
        )

    @property
    def shortcut(self) -> str:
        return ""

    @property
    def cursor(self) -> QCursor:
        return QCursor(Qt.CursorShape.CrossCursor)

    def activate(self) -> None:
        super().activate()
        self._reset()

    def deactivate(self) -> None:
        super().deactivate()
        self._reset()

    def _reset(self) -> None:
        self._anchor_a = None
        self._clear_all_visuals()

    def _clear_all_visuals(self) -> None:
        scene = self._view.scene()
        if not scene:
            return
        for item in self._graphics_items:
            if item.scene():
                scene.removeItem(item)
        self._graphics_items.clear()
        self._clear_edge_indicators()
        self._selected_marker = None
        self._preview_line = None
        self._preview_text = None

    def _clear_edge_indicators(self) -> None:
        scene = self._view.scene()
        if not scene:
            return
        for item in self._edge_indicators:
            if item.scene():
                scene.removeItem(item)
        self._edge_indicators.clear()

    def _show_edge_indicators(self, scene_pos: QPointF) -> None:
        from open_garden_planner.core.measure_snapper import AnchorType
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        scene = self._view.scene()
        if not scene:
            return
        self._clear_edge_indicators()

        edge_types = {
            AnchorType.EDGE_TOP,
            AnchorType.EDGE_BOTTOM,
            AnchorType.EDGE_LEFT,
            AnchorType.EDGE_RIGHT,
        }

        items_at = scene.items(scene_pos)
        hovered = None
        for it in items_at:
            if (
                isinstance(it, GardenItemMixin)
                and it.flags() & it.GraphicsItemFlag.ItemIsSelectable
            ):
                hovered = it
                break

        if hovered is None:
            return

        for anchor in get_anchor_points(hovered):
            if anchor.anchor_type not in edge_types:
                continue
            r = ANCHOR_INDICATOR_RADIUS
            rect = QRectF(anchor.point.x() - r, anchor.point.y() - r, r * 2, r * 2)
            pen = QPen(PREVIEW_EQUAL_COLOR, PEN_WIDTH)
            indicator = scene.addEllipse(rect, pen)
            indicator.setZValue(1002)
            self._edge_indicators.append(indicator)

    def _show_selected_anchor(self, anchor) -> None:
        scene = self._view.scene()
        if not scene:
            return
        r = ANCHOR_INDICATOR_RADIUS + 2
        rect = QRectF(anchor.point.x() - r, anchor.point.y() - r, r * 2, r * 2)
        pen = QPen(ANCHOR_SELECTED_COLOR, PEN_WIDTH)
        self._selected_marker = scene.addEllipse(rect, pen)
        self._selected_marker.setZValue(1003)
        self._graphics_items.append(self._selected_marker)

    def _update_preview(self, end_pos: QPointF) -> None:
        scene = self._view.scene()
        if not scene or self._anchor_a is None:
            return

        start = self._anchor_a.point
        color = PREVIEW_EQUAL_COLOR

        if self._preview_line and self._preview_line.scene():
            scene.removeItem(self._preview_line)
            self._graphics_items.remove(self._preview_line)
        if self._preview_text and self._preview_text.scene():
            scene.removeItem(self._preview_text)
            self._graphics_items.remove(self._preview_text)

        pen = QPen(color, 2, Qt.PenStyle.DashLine)
        self._preview_line = scene.addLine(QLineF(start, end_pos), pen)
        self._preview_line.setZValue(1001)
        self._graphics_items.append(self._preview_line)

        text = QCoreApplication.translate("EqualConstraintTool", "= Equal")
        mid_x = (start.x() + end_pos.x()) / 2
        mid_y = (start.y() + end_pos.y()) / 2
        self._preview_text = scene.addText(text)
        self._preview_text.setDefaultTextColor(color)
        font = QFont()
        font.setPointSize(11)
        font.setBold(True)
        self._preview_text.setFont(font)
        text_rect = self._preview_text.boundingRect()
        self._preview_text.setPos(
            mid_x - text_rect.width() / 2, mid_y - text_rect.height() / 2
        )
        self._preview_text.setFlag(
            QGraphicsTextItem.GraphicsItemFlag.ItemIgnoresTransformations
        )
        self._preview_text.setZValue(1002)
        self._graphics_items.append(self._preview_text)

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False

        scene = self._view.scene()
        if not scene:
            return True

        edge = _find_nearest_edge_anchor(scene_pos, scene.items())
        if edge is None:
            return True

        if self._anchor_a is None:
            self._anchor_a = edge
            self._clear_edge_indicators()
            self._show_selected_anchor(edge)
        else:
            anchor_b = edge
            if (
                hasattr(self._anchor_a.item, "item_id")
                and hasattr(anchor_b.item, "item_id")
                and self._anchor_a.item.item_id == anchor_b.item.item_id
                and self._anchor_a.anchor_type == anchor_b.anchor_type
                and self._anchor_a.anchor_index == anchor_b.anchor_index
            ):
                return True

            self._create_equal_constraint(self._anchor_a, anchor_b)
            self._reset()

        return True

    def _create_equal_constraint(self, anchor_a, anchor_b) -> None:
        """Make B's size equal A's through the shared ``add_constraint`` body (#819)."""
        scene = self._view.scene()
        if not scene:
            return
        if not hasattr(anchor_a.item, "item_id") or not hasattr(
            anchor_b.item, "item_id"
        ):
            return
        refused = self._view.apply_constraint(ConstraintType.EQUAL, anchor_a, anchor_b)
        if refused is None:
            return
        if refused.code == "no_dimension":
            QMessageBox.warning(
                self._view,
                QCoreApplication.translate(
                    "EqualConstraintTool", "Equal Size Constraint"
                ),
                QCoreApplication.translate(
                    "EqualConstraintTool",
                    "Cannot determine the size dimension for object A.",
                ),
            )
            return
        _log_refusal(refused)

    def mouse_move(self, _event: QMouseEvent, scene_pos: QPointF) -> bool:
        self._show_edge_indicators(scene_pos)
        if self._anchor_a is not None:
            scene = self._view.scene()
            items = scene.items() if scene else []
            edge = _find_nearest_edge_anchor(scene_pos, items)
            end = edge.point if edge else scene_pos
            self._update_preview(end)
        return True

    def mouse_release(self, _event: QMouseEvent, _scene_pos: QPointF) -> bool:
        return False

    def key_press(self, event: QKeyEvent) -> bool:
        from open_garden_planner.ui.operations.binding import declare_key

        if event.key() == declare_key(
            "EqualConstraintTool.key_press",
            Qt.Key.Key_Escape,
            view_only="Clears the tool's picked points; no constraint was added yet.",
        ):
            self._reset()
            return True
        return False

    def cancel(self) -> None:
        self._reset()


class ParallelConstraintTool(BaseTool):
    """Tool for creating parallel constraints between two item edges.

    Workflow:
    1. Hover over an item — edge midpoints are highlighted (green circles).
    2. Click an edge midpoint on object A (reference edge).
    3. Hover and click an edge midpoint on object B — object B is immediately
       rotated so its selected edge is parallel to object A's edge.
    4. The constraint is stored with undo/redo bundling the rotation.
    """

    skip_anchor_snap = True  # Runs its own anchor picker.

    def __init__(self, view) -> None:
        super().__init__(view)
        self._edge_a = None
        self._graphics_items: list = []
        self._edge_indicators: list = []
        self._selected_marker = None
        self._preview_line = None
        self._preview_text = None

    @property
    def tool_type(self) -> ToolType:
        return ToolType.CONSTRAINT_PARALLEL

    @property
    def display_name(self) -> str:
        return QCoreApplication.translate(
            "ParallelConstraintTool", "Parallel Constraint"
        )

    @property
    def shortcut(self) -> str:
        return ""

    @property
    def cursor(self) -> QCursor:
        return QCursor(Qt.CursorShape.CrossCursor)

    def activate(self) -> None:
        super().activate()
        self._reset()

    def deactivate(self) -> None:
        super().deactivate()
        self._reset()

    def _reset(self) -> None:
        self._edge_a = None
        self._clear_all_visuals()

    def _clear_all_visuals(self) -> None:
        scene = self._view.scene()
        if not scene:
            return
        for item in self._graphics_items:
            if item.scene():
                scene.removeItem(item)
        self._graphics_items.clear()
        self._clear_edge_indicators()
        self._selected_marker = None
        self._preview_line = None
        self._preview_text = None

    def _clear_edge_indicators(self) -> None:
        scene = self._view.scene()
        if not scene:
            return
        for item in self._edge_indicators:
            if item.scene():
                scene.removeItem(item)
        self._edge_indicators.clear()

    def _show_edge_indicators(self, scene_pos) -> None:
        from open_garden_planner.core.measure_snapper import (
            AnchorType,
            get_anchor_points,
        )
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        scene = self._view.scene()
        if not scene:
            return
        self._clear_edge_indicators()

        edge_types = {
            AnchorType.EDGE_TOP,
            AnchorType.EDGE_BOTTOM,
            AnchorType.EDGE_LEFT,
            AnchorType.EDGE_RIGHT,
        }

        items_at = scene.items(scene_pos)
        hovered = None
        for it in items_at:
            if (
                isinstance(it, GardenItemMixin)
                and it.flags() & it.GraphicsItemFlag.ItemIsSelectable
            ):
                hovered = it
                break

        if hovered is None:
            return

        for anchor in get_anchor_points(hovered):
            if anchor.anchor_type not in edge_types:
                continue
            r = ANCHOR_INDICATOR_RADIUS
            rect = QRectF(anchor.point.x() - r, anchor.point.y() - r, r * 2, r * 2)
            pen = QPen(PREVIEW_PARALLEL_COLOR, PEN_WIDTH)
            indicator = scene.addEllipse(rect, pen)
            indicator.setZValue(1002)
            self._edge_indicators.append(indicator)

    def _show_selected_edge(self, anchor) -> None:
        scene = self._view.scene()
        if not scene:
            return
        r = ANCHOR_INDICATOR_RADIUS + 2
        rect = QRectF(anchor.point.x() - r, anchor.point.y() - r, r * 2, r * 2)
        pen = QPen(ANCHOR_SELECTED_COLOR, PEN_WIDTH)
        self._selected_marker = scene.addEllipse(rect, pen)
        self._selected_marker.setZValue(1003)
        self._graphics_items.append(self._selected_marker)

    def _update_preview(self, end_pos) -> None:
        scene = self._view.scene()
        if not scene or self._edge_a is None:
            return

        start = self._edge_a.point
        color = PREVIEW_PARALLEL_COLOR

        if self._preview_line and self._preview_line.scene():
            scene.removeItem(self._preview_line)
            self._graphics_items.remove(self._preview_line)
        if self._preview_text and self._preview_text.scene():
            scene.removeItem(self._preview_text)
            self._graphics_items.remove(self._preview_text)

        pen = QPen(color, 2, Qt.PenStyle.DashLine)
        self._preview_line = scene.addLine(QLineF(start, end_pos), pen)
        self._preview_line.setZValue(1001)
        self._graphics_items.append(self._preview_line)

        text = QCoreApplication.translate("ParallelConstraintTool", "\u2225 Parallel")
        mid_x = (start.x() + end_pos.x()) / 2
        mid_y = (start.y() + end_pos.y()) / 2
        self._preview_text = scene.addText(text)
        self._preview_text.setDefaultTextColor(color)
        font = QFont()
        font.setPointSize(11)
        font.setBold(True)
        self._preview_text.setFont(font)
        text_rect = self._preview_text.boundingRect()
        self._preview_text.setPos(
            mid_x - text_rect.width() / 2, mid_y - text_rect.height() / 2
        )
        self._preview_text.setFlag(
            QGraphicsTextItem.GraphicsItemFlag.ItemIgnoresTransformations
        )
        self._preview_text.setZValue(1002)
        self._graphics_items.append(self._preview_text)

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False

        scene = self._view.scene()
        if not scene:
            return True

        edge = _find_nearest_edge_anchor(scene_pos, scene.items())
        if edge is None:
            return True

        if self._edge_a is None:
            self._edge_a = edge
            self._clear_edge_indicators()
            self._show_selected_edge(edge)
        else:
            edge_b = edge
            if (
                hasattr(self._edge_a.item, "item_id")
                and hasattr(edge_b.item, "item_id")
                and self._edge_a.item.item_id == edge_b.item.item_id
                and self._edge_a.anchor_type == edge_b.anchor_type
                and self._edge_a.anchor_index == edge_b.anchor_index
            ):
                return True

            self._create_parallel_constraint(self._edge_a, edge_b)
            self._reset()

        return True

    def _create_parallel_constraint(self, edge_a, edge_b) -> None:
        """Make the edges parallel through the shared ``add_constraint`` body (#819).

        Two edges of one polygon deform it (one vertex moves); two objects turn.
        """
        scene = self._view.scene()
        if not scene:
            return
        if not hasattr(edge_a.item, "item_id") or not hasattr(edge_b.item, "item_id"):
            return
        refused = self._view.apply_constraint(ConstraintType.PARALLEL, edge_a, edge_b)
        if refused is None:
            return
        if refused.code == "no_edge_angle_a":
            QMessageBox.warning(
                self._view,
                QCoreApplication.translate(
                    "ParallelConstraintTool", "Parallel Constraint"
                ),
                QCoreApplication.translate(
                    "ParallelConstraintTool",
                    "Cannot determine the angle of the selected edge on object A.",
                ),
            )
            return
        if refused.code == "no_edge_angle_b":
            QMessageBox.warning(
                self._view,
                QCoreApplication.translate(
                    "ParallelConstraintTool", "Parallel Constraint"
                ),
                QCoreApplication.translate(
                    "ParallelConstraintTool",
                    "Cannot determine the angle of the selected edge on object B.",
                ),
            )
            return
        _report_orientation_refusal(self._view, refused, perpendicular=False)

    def mouse_move(self, _event: QMouseEvent, scene_pos: QPointF) -> bool:
        self._show_edge_indicators(scene_pos)
        if self._edge_a is not None:
            scene = self._view.scene()
            items = scene.items() if scene else []
            edge = _find_nearest_edge_anchor(scene_pos, items)
            end = edge.point if edge else scene_pos
            self._update_preview(end)
        return True

    def mouse_release(self, _event: QMouseEvent, _scene_pos: QPointF) -> bool:
        return False

    def key_press(self, event: QKeyEvent) -> bool:
        from open_garden_planner.ui.operations.binding import declare_key

        if event.key() == declare_key(
            "ParallelConstraintTool.key_press",
            Qt.Key.Key_Escape,
            view_only="Clears the tool's picked points; no constraint was added yet.",
        ):
            self._reset()
            return True
        return False

    def cancel(self) -> None:
        self._reset()


# ─── Perpendicular constraint ─────────────────────────────────────────────────

PREVIEW_PERPENDICULAR_COLOR = QColor(20, 120, 160, 200)  # Blue-teal for perpendicular


class PerpendicularConstraintTool(BaseTool):
    """Tool for creating perpendicular constraints between two item edges.

    Workflow:
    1. Hover over an item — edge midpoints are highlighted (blue-teal circles).
    2. Click an edge midpoint on object A (reference edge).
    3. Hover and click an edge midpoint on object B — object B is immediately
       rotated so its selected edge is perpendicular (90°) to object A's edge.
    4. The constraint is stored with undo/redo bundling the rotation.
    """

    skip_anchor_snap = True  # Runs its own anchor picker.

    def __init__(self, view) -> None:
        super().__init__(view)
        self._edge_a = None
        self._graphics_items: list = []
        self._edge_indicators: list = []
        self._selected_marker = None
        self._preview_line = None
        self._preview_text = None

    @property
    def tool_type(self) -> ToolType:
        return ToolType.CONSTRAINT_PERPENDICULAR

    @property
    def display_name(self) -> str:
        return QCoreApplication.translate(
            "PerpendicularConstraintTool", "Perpendicular Constraint"
        )

    @property
    def shortcut(self) -> str:
        return ""

    @property
    def cursor(self):
        return QCursor(Qt.CursorShape.CrossCursor)

    def activate(self) -> None:
        super().activate()
        self._reset()

    def deactivate(self) -> None:
        super().deactivate()
        self._reset()

    def _reset(self) -> None:
        self._edge_a = None
        self._clear_all_visuals()

    def _clear_all_visuals(self) -> None:
        scene = self._view.scene()
        if not scene:
            return
        for item in self._graphics_items:
            if item.scene():
                scene.removeItem(item)
        self._graphics_items.clear()
        self._clear_edge_indicators()
        self._selected_marker = None
        self._preview_line = None
        self._preview_text = None

    def _clear_edge_indicators(self) -> None:
        scene = self._view.scene()
        if not scene:
            return
        for item in self._edge_indicators:
            if item.scene():
                scene.removeItem(item)
        self._edge_indicators.clear()

    def _show_edge_indicators(self, scene_pos: QPointF) -> None:
        """Highlight edge-midpoint anchors on the item nearest to scene_pos."""
        self._clear_edge_indicators()
        scene = self._view.scene()
        if not scene:
            return

        from open_garden_planner.core.measure_snapper import (
            AnchorType,
            get_anchor_points,
        )
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        edge_types = {
            AnchorType.EDGE_TOP,
            AnchorType.EDGE_BOTTOM,
            AnchorType.EDGE_LEFT,
            AnchorType.EDGE_RIGHT,
        }

        hovered = None
        best_dist = 40.0
        for scene_item in scene.items():
            if not isinstance(scene_item, GardenItemMixin):
                continue
            for anchor in get_anchor_points(scene_item):
                if anchor.anchor_type not in edge_types:
                    continue
                import math as _math

                dx = anchor.point.x() - scene_pos.x()
                dy = anchor.point.y() - scene_pos.y()
                d = _math.sqrt(dx * dx + dy * dy)
                if d < best_dist:
                    best_dist = d
                    hovered = scene_item

        if hovered is None:
            return

        for anchor in get_anchor_points(hovered):
            if anchor.anchor_type not in edge_types:
                continue
            r = ANCHOR_INDICATOR_RADIUS
            rect = QRectF(anchor.point.x() - r, anchor.point.y() - r, r * 2, r * 2)
            pen = QPen(PREVIEW_PERPENDICULAR_COLOR, PEN_WIDTH)
            indicator = scene.addEllipse(rect, pen)
            indicator.setZValue(1002)
            self._edge_indicators.append(indicator)

    def _show_selected_edge(self, anchor) -> None:
        scene = self._view.scene()
        if not scene:
            return
        r = ANCHOR_INDICATOR_RADIUS
        rect = QRectF(anchor.point.x() - r, anchor.point.y() - r, r * 2, r * 2)
        pen = QPen(ANCHOR_SELECTED_COLOR, PEN_WIDTH)
        self._selected_marker = scene.addEllipse(rect, pen)
        self._selected_marker.setZValue(1003)
        self._graphics_items.append(self._selected_marker)

    def _update_preview(self, end_pos: QPointF) -> None:
        scene = self._view.scene()
        if not scene or self._edge_a is None:
            return

        start = self._edge_a.point
        color = PREVIEW_PERPENDICULAR_COLOR

        if self._preview_line and self._preview_line.scene():
            scene.removeItem(self._preview_line)
            self._graphics_items.remove(self._preview_line)
        if self._preview_text and self._preview_text.scene():
            scene.removeItem(self._preview_text)
            self._graphics_items.remove(self._preview_text)

        pen = QPen(color, PEN_WIDTH, Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        self._preview_line = scene.addLine(QLineF(start, end_pos), pen)
        self._preview_line.setZValue(1001)
        self._graphics_items.append(self._preview_line)

        mid = QPointF((start.x() + end_pos.x()) / 2, (start.y() + end_pos.y()) / 2)
        text_item = scene.addText("\u22be")
        text_item.setDefaultTextColor(color)
        font = QFont()
        font.setPointSizeF(10.0)
        text_item.setFont(font)
        text_item.setPos(mid)
        text_item.setZValue(1001)
        self._preview_text = text_item
        self._graphics_items.append(self._preview_text)

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False

        scene = self._view.scene()
        if not scene:
            return True

        edge = _find_nearest_edge_anchor(scene_pos, scene.items())
        if edge is None:
            return True

        if self._edge_a is None:
            self._edge_a = edge
            self._clear_edge_indicators()
            self._show_selected_edge(edge)
        else:
            edge_b = edge
            if (
                hasattr(self._edge_a.item, "item_id")
                and hasattr(edge_b.item, "item_id")
                and self._edge_a.item.item_id == edge_b.item.item_id
                and self._edge_a.anchor_type == edge_b.anchor_type
                and self._edge_a.anchor_index == edge_b.anchor_index
            ):
                return True

            self._create_perpendicular_constraint(self._edge_a, edge_b)
            self._reset()

        return True

    def _create_perpendicular_constraint(self, edge_a, edge_b) -> None:
        """Make the edges perpendicular through the shared ``add_constraint`` body (#819).

        Two adjacent edges of one polygon become an ANGLE(90) constraint.
        """
        scene = self._view.scene()
        if not scene:
            return
        if not hasattr(edge_a.item, "item_id") or not hasattr(edge_b.item, "item_id"):
            return
        refused = self._view.apply_constraint(ConstraintType.PERPENDICULAR, edge_a, edge_b)
        if refused is None:
            return
        if refused.code == "no_edge_angle_a":
            QMessageBox.warning(
                self._view,
                QCoreApplication.translate(
                    "PerpendicularConstraintTool", "Perpendicular Constraint"
                ),
                QCoreApplication.translate(
                    "PerpendicularConstraintTool",
                    "Cannot determine the angle of the selected edge on object A.",
                ),
            )
            return
        if refused.code == "no_edge_angle_b":
            QMessageBox.warning(
                self._view,
                QCoreApplication.translate(
                    "PerpendicularConstraintTool", "Perpendicular Constraint"
                ),
                QCoreApplication.translate(
                    "PerpendicularConstraintTool",
                    "Cannot determine the angle of the selected edge on object B.",
                ),
            )
            return
        _report_orientation_refusal(self._view, refused, perpendicular=True)

    def mouse_move(self, _event: QMouseEvent, scene_pos: QPointF) -> bool:
        self._show_edge_indicators(scene_pos)
        if self._edge_a is not None:
            scene = self._view.scene()
            items = scene.items() if scene else []
            edge = _find_nearest_edge_anchor(scene_pos, items)
            end = edge.point if edge else scene_pos
            self._update_preview(end)
        return True

    def mouse_release(self, _event: QMouseEvent, _scene_pos: QPointF) -> bool:
        return False

    def key_press(self, event: QKeyEvent) -> bool:
        from open_garden_planner.ui.operations.binding import declare_key

        if event.key() == declare_key(
            "PerpendicularConstraintTool.key_press",
            Qt.Key.Key_Escape,
            view_only="Clears the tool's picked points; no constraint was added yet.",
        ):
            self._reset()
            return True
        return False

    def cancel(self) -> None:
        self._reset()


# ─── Orientation refusals ────────────────────────────────────────────────────


def _report_orientation_refusal(view, refused, *, perpendicular: bool) -> None:
    """Show what a parallel/perpendicular refusal showed before #819.

    The planning moved into ``ui.operations.constraints``; the messages, in their
    original translation contexts, stay with the tools.
    """
    code = refused.code
    if code == "rotation_blocked":
        QMessageBox.warning(
            view,
            QCoreApplication.translate("ConstraintTools", "Constraint cannot be applied"),
            QCoreApplication.translate(
                "ConstraintTools",
                "The selected edges cannot be aligned without changing a locked object "
                "or an existing orientation constraint. Unlock an object or remove "
                "the conflicting constraint first.",
            ),
        )
    elif code == "intraobject_unsupported":
        QMessageBox.information(
            view,
            QCoreApplication.translate("ConstraintTool", "Constraint"),
            QCoreApplication.translate(
                "ConstraintTool",
                "Intra-object edge constraints are only supported for polygons and polylines.",
            ),
        )
    elif code == "not_adjacent":
        QMessageBox.information(
            view,
            QCoreApplication.translate("ConstraintTool", "Constraint"),
            QCoreApplication.translate(
                "ConstraintTool",
                "Please select two adjacent (connected) edges of the same polygon.",
            ),
        )
    elif code == "too_few_vertices" and not perpendicular:
        QMessageBox.information(
            view,
            QCoreApplication.translate("ConstraintTool", "Parallel Constraint"),
            QCoreApplication.translate(
                "ConstraintTool",
                "The polygon needs at least 4 vertices for a parallel constraint "
                "between non-adjacent edges.",
            ),
        )
    elif code == "adjacent_edges":
        QMessageBox.information(
            view,
            QCoreApplication.translate("ConstraintTool", "Parallel Constraint"),
            QCoreApplication.translate(
                "ConstraintTool",
                "Adjacent edges of the same polygon cannot be made parallel. "
                "To set a specific corner angle, use the Angle constraint tool.",
            ),
        )
    else:
        # The same edge, a degenerate edge, edges already parallel, or a triangle's
        # corner: the tools ended these gestures silently before #819 too.
        _log_refusal(refused)


# ─── Fix in place constraint ──────────────────────────────────────────────────

PREVIEW_FIXED_COLOR = QColor(180, 130, 0, 220)  # Gold/amber for fixed constraint


class FixedConstraintTool(BaseTool):
    """Tool for fixing an item in place (blocking it from moving).

    Workflow:
    1. Hover over any item — it is highlighted with a dashed gold outline.
    2. Click the item — a FIXED constraint is created storing its current
       scene position (item.pos()). The item can no longer be dragged or
       moved by the constraint solver.
    3. To release the item, remove the FIXED constraint from the Constraints
       panel or via Ctrl+Z.
    """

    skip_anchor_snap = True  # Runs its own anchor picker.

    def __init__(self, view) -> None:
        super().__init__(view)
        self._graphics_items: list = []

    @property
    def tool_type(self) -> ToolType:
        return ToolType.CONSTRAINT_FIXED

    @property
    def display_name(self) -> str:
        return QCoreApplication.translate("FixedConstraintTool", "Fix in Place")

    @property
    def shortcut(self) -> str:
        return ""

    @property
    def cursor(self) -> QCursor:
        return QCursor(Qt.CursorShape.PointingHandCursor)

    def activate(self) -> None:
        super().activate()
        self._clear_graphics()

    def deactivate(self) -> None:
        super().deactivate()
        self._clear_graphics()

    def _clear_graphics(self) -> None:
        scene = self._view.scene()
        if scene:
            for g in self._graphics_items:
                if g.scene():
                    scene.removeItem(g)
        self._graphics_items.clear()

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False

        scene = self._view.scene()
        if scene is None:
            return True

        hit = self._find_garden_item_at(scene_pos)
        if hit is None:
            return True

        from open_garden_planner.core.measure_snapper import AnchorType

        # An already fixed item is ignored silently ("already_locked"), as before.
        refused = self._view.apply_constraint(
            ConstraintType.FIXED,
            AnchorPoint(point=hit.pos(), anchor_type=AnchorType.CENTER, item=hit),
        )
        if refused is not None and refused.code != "already_locked":
            _log_refusal(refused)
        return True

    def mouse_move(self, _event: QMouseEvent, scene_pos: QPointF) -> bool:
        self._clear_graphics()
        hit = self._find_garden_item_at(scene_pos)
        if hit is not None:
            self._draw_hover_indicator(hit)
        return True

    def mouse_release(self, _event: QMouseEvent, _scene_pos: QPointF) -> bool:
        return False

    def key_press(self, event: QKeyEvent) -> bool:
        from open_garden_planner.ui.operations.binding import declare_key

        if event.key() == declare_key(
            "FixedConstraintTool.key_press",
            Qt.Key.Key_Escape,
            view_only="Clears the tool's highlight; no constraint was added yet.",
        ):
            self._clear_graphics()
            return True
        return False

    def cancel(self) -> None:
        self._clear_graphics()

    def _find_garden_item_at(self, scene_pos: QPointF):
        """Return the topmost GardenItemMixin under scene_pos, or None."""
        from open_garden_planner.ui.canvas.items import GardenItemMixin

        scene = self._view.scene()
        if scene is None:
            return None
        for item in scene.items(scene_pos):
            if isinstance(item, GardenItemMixin) and hasattr(item, "item_id"):
                return item
        return None

    def _draw_hover_indicator(self, item) -> None:
        """Draw a dashed gold outline around the hovered item as a fix-preview."""
        scene = self._view.scene()
        if scene is None:
            return
        br_poly = item.mapToScene(item.boundingRect())
        xs = [br_poly[i].x() for i in range(4)]
        ys = [br_poly[i].y() for i in range(4)]
        rect = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

        from PyQt6.QtGui import QBrush
        from PyQt6.QtWidgets import QGraphicsSimpleTextItem

        pen = QPen(PREVIEW_FIXED_COLOR, 2, Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        outline = scene.addRect(rect, pen)
        outline.setZValue(1001)
        self._graphics_items.append(outline)

        label = QGraphicsSimpleTextItem(
            QCoreApplication.translate("FixedConstraintTool", "Fix in place")
        )
        font = QFont()
        font.setPointSize(10)
        font.setBold(True)
        label.setFont(font)
        label.setBrush(QBrush(PREVIEW_FIXED_COLOR))
        label.setFlag(label.GraphicsItemFlag.ItemIgnoresTransformations)
        label.setPos(rect.right(), rect.top())
        label.setZValue(1002)
        scene.addItem(label)
        self._graphics_items.append(label)


# H/V distance constraint visual constants
PREVIEW_H_DIST_COLOR = QColor(21, 101, 192, 200)  # Deep blue (dimensional)
PREVIEW_V_DIST_COLOR = QColor(21, 101, 192, 200)  # Deep blue (dimensional)


class HDistanceInputDialog(QDialog):
    """Dialog for entering the target horizontal distance for an H-distance constraint."""

    def __init__(self, current_h_dist_cm: float, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(
            QCoreApplication.translate(
                "HDistanceInputDialog", "Set Horizontal Distance"
            )
        )
        self.setMinimumWidth(300)
        layout = QVBoxLayout(self)

        label = QLabel(
            QCoreApplication.translate(
                "HDistanceInputDialog",
                "Enter the target horizontal distance (meters):",
            ) if active_unit_system() == UnitSystem.METRIC else QCoreApplication.translate("HDistanceInputDialog", "Enter the target horizontal distance:")
        )
        layout.addWidget(label)

        from open_garden_planner.ui.widgets.unit_spin_box import LengthSpinBox
        self._spin = LengthSpinBox(LengthStyle.METRES, value_unit_cm=100.0)
        self._spin.setRange(0.01, 999.99)
        self._spin.setDecimals(2)
        self._spin.setSuffix(" m")
        self._spin.setSingleStep(0.10)
        self._spin.setValue(current_h_dist_cm / 100.0)
        self._spin.selectAll()
        layout.addWidget(self._spin)

        current_label = QLabel(
            QCoreApplication.translate(
                "HDistanceInputDialog",
                "Current horizontal distance: {distance}",
            ).format(distance=length_text(current_h_dist_cm, style=LengthStyle.METRES))
        )
        current_label.setProperty("secondary", True)
        current_label.setStyleSheet("font-style: italic;")
        layout.addWidget(current_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def distance_cm(self) -> float:
        """Return the entered distance in scene units (cm)."""
        return self._spin.value() * 100.0


class VDistanceInputDialog(QDialog):
    """Dialog for entering the target vertical distance for a V-distance constraint."""

    def __init__(self, current_v_dist_cm: float, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(
            QCoreApplication.translate("VDistanceInputDialog", "Set Vertical Distance")
        )
        self.setMinimumWidth(300)
        layout = QVBoxLayout(self)

        label = QLabel(
            QCoreApplication.translate(
                "VDistanceInputDialog",
                "Enter the target vertical distance (meters):",
            ) if active_unit_system() == UnitSystem.METRIC else QCoreApplication.translate("VDistanceInputDialog", "Enter the target vertical distance:")
        )
        layout.addWidget(label)

        from open_garden_planner.ui.widgets.unit_spin_box import LengthSpinBox
        self._spin = LengthSpinBox(LengthStyle.METRES, value_unit_cm=100.0)
        self._spin.setRange(0.01, 999.99)
        self._spin.setDecimals(2)
        self._spin.setSuffix(" m")
        self._spin.setSingleStep(0.10)
        self._spin.setValue(current_v_dist_cm / 100.0)
        self._spin.selectAll()
        layout.addWidget(self._spin)

        current_label = QLabel(
            QCoreApplication.translate(
                "VDistanceInputDialog",
                "Current vertical distance: {distance}",
            ).format(distance=length_text(current_v_dist_cm, style=LengthStyle.METRES))
        )
        current_label.setProperty("secondary", True)
        current_label.setStyleSheet("font-style: italic;")
        layout.addWidget(current_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def distance_cm(self) -> float:
        """Return the entered distance in scene units (cm)."""
        return self._spin.value() * 100.0


class HorizontalDistanceConstraintTool(ConstraintTool):
    """Tool for creating horizontal distance constraints (fixed X-axis distance).

    Like FreeCAD's 'Horizontal Dimension'. Distinct from HorizontalConstraintTool
    (which aligns Y coordinates to zero); this tool fixes |bx - ax| = target.
    The Y-axis difference is left free.
    """

    _CONSTRAINT_TYPE = ConstraintType.HORIZONTAL_DISTANCE
    _PREVIEW_COLOR = PREVIEW_H_DIST_COLOR

    @property
    def tool_type(self) -> ToolType:
        return ToolType.CONSTRAINT_H_DISTANCE

    @property
    def display_name(self) -> str:
        return QCoreApplication.translate(
            "HorizontalDistanceConstraintTool", "Horizontal Distance Constraint"
        )

    @property
    def shortcut(self) -> str:
        return ""

    def _update_preview(self, end_pos: QPointF) -> None:
        """Override to show a horizontal-only preview arrow."""
        scene = self._view.scene()
        if not scene or self._anchor_a is None:
            return

        start = self._anchor_a.point
        color = self._PREVIEW_COLOR

        if self._preview_line and self._preview_line.scene():
            scene.removeItem(self._preview_line)
            self._graphics_items.remove(self._preview_line)
        if self._preview_text and self._preview_text.scene():
            scene.removeItem(self._preview_text)
            self._graphics_items.remove(self._preview_text)

        # Snap end to same Y as start — shows horizontal-only distance
        snapped_end = QPointF(end_pos.x(), start.y())

        pen = QPen(color, 2, Qt.PenStyle.DashLine)
        self._preview_line = scene.addLine(QLineF(start, snapped_end), pen)
        self._preview_line.setZValue(1001)
        self._graphics_items.append(self._preview_line)

        h_dist_cm = abs(end_pos.x() - start.x())
        text = QCoreApplication.translate(
            "HorizontalDistanceConstraintTool", "↔ {d}"
        ).format(d=length_text(h_dist_cm, style=LengthStyle.METRES))

        mid_x = (start.x() + snapped_end.x()) / 2
        mid_y = start.y()

        self._preview_text = scene.addText(text)
        self._preview_text.setDefaultTextColor(color)
        font = QFont()
        font.setPointSize(11)
        font.setBold(True)
        self._preview_text.setFont(font)

        text_rect = self._preview_text.boundingRect()
        self._preview_text.setPos(
            mid_x - text_rect.width() / 2,
            mid_y - text_rect.height() / 2,
        )
        self._preview_text.setFlag(
            QGraphicsTextItem.GraphicsItemFlag.ItemIgnoresTransformations
        )
        self._preview_text.setZValue(1002)
        self._graphics_items.append(self._preview_text)

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False

        anchor = self._find_nearest_anchor(scene_pos)
        if anchor is None:
            return True

        if self._anchor_a is None:
            self._anchor_a = anchor
            self._clear_anchor_indicators()
            self._show_selected_anchor(anchor)
            return True
        else:
            anchor_b = anchor
            if (
                hasattr(self._anchor_a.item, "item_id")
                and hasattr(anchor_b.item, "item_id")
                and self._anchor_a.item.item_id == anchor_b.item.item_id
                and self._anchor_a.anchor_type == anchor_b.anchor_type
                and self._anchor_a.anchor_index == anchor_b.anchor_index
            ):
                return True

            h_dist_cm = abs(anchor_b.point.x() - self._anchor_a.point.x())
            dialog = HDistanceInputDialog(h_dist_cm, self._view)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                target_cm = dialog.distance_cm()
                self._create_constraint(self._anchor_a, anchor_b, target_cm)

            self._reset()
            return True


class VerticalDistanceConstraintTool(ConstraintTool):
    """Tool for creating vertical distance constraints (fixed Y-axis distance).

    Like FreeCAD's 'Vertical Dimension'. Distinct from VerticalConstraintTool
    (which aligns X coordinates to zero); this tool fixes |by - ay| = target.
    The X-axis difference is left free.
    """

    _CONSTRAINT_TYPE = ConstraintType.VERTICAL_DISTANCE
    _PREVIEW_COLOR = PREVIEW_V_DIST_COLOR

    @property
    def tool_type(self) -> ToolType:
        return ToolType.CONSTRAINT_V_DISTANCE

    @property
    def display_name(self) -> str:
        return QCoreApplication.translate(
            "VerticalDistanceConstraintTool", "Vertical Distance Constraint"
        )

    @property
    def shortcut(self) -> str:
        return ""

    def _update_preview(self, end_pos: QPointF) -> None:
        """Override to show a vertical-only preview arrow."""
        scene = self._view.scene()
        if not scene or self._anchor_a is None:
            return

        start = self._anchor_a.point
        color = self._PREVIEW_COLOR

        if self._preview_line and self._preview_line.scene():
            scene.removeItem(self._preview_line)
            self._graphics_items.remove(self._preview_line)
        if self._preview_text and self._preview_text.scene():
            scene.removeItem(self._preview_text)
            self._graphics_items.remove(self._preview_text)

        # Snap end to same X as start — shows vertical-only distance
        snapped_end = QPointF(start.x(), end_pos.y())

        pen = QPen(color, 2, Qt.PenStyle.DashLine)
        self._preview_line = scene.addLine(QLineF(start, snapped_end), pen)
        self._preview_line.setZValue(1001)
        self._graphics_items.append(self._preview_line)

        v_dist_cm = abs(end_pos.y() - start.y())
        text = QCoreApplication.translate(
            "VerticalDistanceConstraintTool", "↕ {d}"
        ).format(d=length_text(v_dist_cm, style=LengthStyle.METRES))

        mid_x = start.x()
        mid_y = (start.y() + snapped_end.y()) / 2

        self._preview_text = scene.addText(text)
        self._preview_text.setDefaultTextColor(color)
        font = QFont()
        font.setPointSize(11)
        font.setBold(True)
        self._preview_text.setFont(font)

        text_rect = self._preview_text.boundingRect()
        self._preview_text.setPos(
            mid_x - text_rect.width() / 2,
            mid_y - text_rect.height() / 2,
        )
        self._preview_text.setFlag(
            QGraphicsTextItem.GraphicsItemFlag.ItemIgnoresTransformations
        )
        self._preview_text.setZValue(1002)
        self._graphics_items.append(self._preview_text)

    def mouse_press(self, event: QMouseEvent, scene_pos: QPointF) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False

        anchor = self._find_nearest_anchor(scene_pos)
        if anchor is None:
            return True

        if self._anchor_a is None:
            self._anchor_a = anchor
            self._clear_anchor_indicators()
            self._show_selected_anchor(anchor)
            return True
        else:
            anchor_b = anchor
            if (
                hasattr(self._anchor_a.item, "item_id")
                and hasattr(anchor_b.item, "item_id")
                and self._anchor_a.item.item_id == anchor_b.item.item_id
                and self._anchor_a.anchor_type == anchor_b.anchor_type
                and self._anchor_a.anchor_index == anchor_b.anchor_index
            ):
                return True

            v_dist_cm = abs(anchor_b.point.y() - self._anchor_a.point.y())
            dialog = VDistanceInputDialog(v_dist_cm, self._view)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                target_cm = dialog.distance_cm()
                self._create_constraint(self._anchor_a, anchor_b, target_cm)

            self._reset()
            return True
