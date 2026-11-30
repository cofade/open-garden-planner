"""Chamfer tool — bevel a corner with a straight cut (Phase 13 Package B — US-B3)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import QCoreApplication, QTimer
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication

from open_garden_planner.config.settings import get_settings
from open_garden_planner.core.measurement_display import length_text
from open_garden_planner.core.tools.base_tool import ToolType
from open_garden_planner.core.tools.corner_edit_base import (
    CORNER_REFUSAL_CODES,
    CornerEditRefusal,
    CornerEditTool,
    CornerTarget,
)
from open_garden_planner.core.unit_preference import active_unit_system
from open_garden_planner.core.units import LengthStyle, UnitSystem

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_view import CanvasView


class ChamferTool(CornerEditTool):
    """Bevel one corner of a polyline / polygon / rectangle with a straight cut.

    Workflow mirrors ``FilletTool`` (``Shift+C`` shortcut, ``D`` mid-session
    to change distance), but the corner is replaced with a single straight
    segment instead of an arc — so no ``ArcItem`` is created and the host
    item alone carries the new geometry.
    """

    tool_type = ToolType.CHAMFER
    display_name = QCoreApplication.translate("ChamferTool", "Chamfer")
    shortcut = "Shift+C"

    def _translated_name(self) -> str:
        return QCoreApplication.translate("ChamferTool", "Chamfer")

    def __init__(self, view: CanvasView) -> None:
        super().__init__(view)
        self._distance: float = get_settings().chamfer_last_distance_cm

    def activate(self) -> None:
        super().activate()
        if hasattr(self._view, "set_status_message"):
            msg = QCoreApplication.translate(
                "ChamferTool",
                "Chamfer distance: {distance} — press D to change",
            ).format(distance=length_text(self._distance, style=LengthStyle.CENTIMETRES))
            self._view.set_status_message(msg)
        # Defer the modal dialog onto the next event-loop tick — see the
        # matching note in `FilletTool.activate()`.
        if _is_interactive_platform():
            QTimer.singleShot(0, self._prompt_for_distance_and_refocus)

    def _prompt_for_distance_and_refocus(self) -> None:
        self._prompt_for_distance()
        if hasattr(self._view, "viewport"):
            self._view.viewport().setMouseTracking(True)
        if hasattr(self._view, "setFocus"):
            self._view.setFocus()

    def key_press(self, event: QKeyEvent) -> bool:
        from PyQt6.QtCore import Qt

        if event.key() == Qt.Key.Key_D:
            self._prompt_for_distance()
            return True
        return super().key_press(event)

    def _prompt_for_distance(self) -> None:
        title = QCoreApplication.translate("ChamferTool", "Chamfer")
        label = (QCoreApplication.translate("ChamferTool", "Distance (cm):") if active_unit_system() == UnitSystem.METRIC else QCoreApplication.translate("ChamferTool", "Distance:"))
        from open_garden_planner.ui.widgets.unit_spin_box import get_length
        value, ok = get_length(
            self._view,
            title,
            label,
            self._distance,
            0.01,
            100000.0,
        )
        if ok:
            self._distance = float(value)
            get_settings().chamfer_last_distance_cm = self._distance

    # ── Apply the chamfer ─────────────────────────────────────────────

    def apply_to_target(self, target: CornerTarget) -> None:
        item_id = getattr(target.item, "item_id", None)
        if item_id is None:
            return
        # The same operation the agent's chamfer_corner runs (#818): the corner geometry,
        # the refusals, the replacement that keeps the id and the bed re-linking,
        # all in one undo step. The "last value" setting is written by the prompt
        # above, never by the operation.
        try:
            self._view.run_operation(
                "chamfer_corner",
                item_id=str(item_id),
                vertex_index=target.vertex_index,
                distance_cm=self._distance,
            )
        except ValueError as refused:
            code = getattr(refused, "code", "")
            if code == "distance_too_large":
                self._notify_too_large()
            elif code in CORNER_REFUSAL_CODES:
                self._notify_refusal(CORNER_REFUSAL_CODES[code])
            else:
                self._notify_refusal(CornerEditRefusal.CONSTRAINT)

    def _notify_too_large(self) -> None:
        msg = QCoreApplication.translate(
            "ChamferTool", "Chamfer distance too large for this corner"
        )
        if hasattr(self._view, "set_status_message"):
            self._view.set_status_message(msg)

    def _notify_refusal(self, refusal: CornerEditRefusal) -> None:
        messages = {
            CornerEditRefusal.GROUPED: QCoreApplication.translate(
                "ChamferTool",
                "Cannot edit this corner: the object is inside a group",
            ),
            CornerEditRefusal.UNSUPPORTED_TYPE: QCoreApplication.translate(
                "ChamferTool",
                "Cannot edit this corner: this object type has no polygonal form",
            ),
            CornerEditRefusal.CONSTRAINT: QCoreApplication.translate(
                "ChamferTool",
                "Cannot edit this corner: a constraint is attached to it or to its edges",
            ),
        }
        if hasattr(self._view, "set_status_message"):
            self._view.set_status_message(messages[refusal])


def _is_interactive_platform() -> bool:
    """Skip activation prompts under the offscreen Qt platform used by CI/tests."""
    app = QApplication.instance()
    return app is not None and app.platformName() != "offscreen"
