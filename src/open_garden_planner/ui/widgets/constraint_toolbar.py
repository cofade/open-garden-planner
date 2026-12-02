"""FreeCAD-style horizontal constraint toolbar.

Shows all constraint tools in a row. Implemented tools are fully active;
not-yet-implemented tools appear grayed out with a "coming soon" tooltip.
"""

from __future__ import annotations

from typing import NamedTuple

from PyQt6.QtCore import QCoreApplication, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QButtonGroup, QToolBar, QToolButton, QWidget

from open_garden_planner.core.tools import ToolType
from open_garden_planner.ui.icons import get_icon
from open_garden_planner.ui.operations.binding import bind_signal
from open_garden_planner.ui.shortcut_text import localized_shortcut


class _ToolEntry(NamedTuple):
    """Descriptor for one button in the constraint toolbar."""

    icon_name: str
    tooltip_key: str  # untranslated English string (translated at runtime)
    shortcut: str
    tool_type: ToolType | None  # None → not yet implemented (disabled button)


# Separator sentinel
_SEP = None

#: The tools whose activation from this toolbar opens a prompt that writes the tool's
#: memory to the settings (Fillet's radius, Chamfer's distance): their buttons are not
#: view-only, so they stay counted by gate G7 (#826 group C). A test finds the prompting
#: tools at run time, by activating every tool the canvas registers with prompts allowed
#: (one that opens a dialog or writes a setting prompts), and checks that exactly these
#: buttons stay connected undeclared (tests/unit/test_tool_arming_declarations.py).
PROMPTING_TOOLS: frozenset[ToolType] = frozenset({ToolType.FILLET, ToolType.CHAMFER})

#: The CAD editing tools (not constraints): each makes its edit by its own clicks.
_CAD_EDIT_TOOLS: frozenset[ToolType] = frozenset({
    ToolType.CONSTRUCTION_LINE, ToolType.CONSTRUCTION_CIRCLE, ToolType.TRIM_EXTEND,
    ToolType.SPLIT, ToolType.OFFSET, ToolType.MIRROR,
})

# Full toolbar layout: implemented tools first, then grouped by category.
_TOOLBAR_ENTRIES: list[_ToolEntry | None] = [
    # ── Dimensional ──────────────────────────────────────────────────────────
    _ToolEntry(
        "constraint_distance", "Distance Constraint (K)", "K", ToolType.CONSTRAINT
    ),
    _ToolEntry(
        "constraint_edge_length",
        "Edge Length Constraint",
        "",
        ToolType.CONSTRAINT_EDGE_LENGTH,
    ),
    _ToolEntry(
        "constraint_h_distance",
        "Horizontal Distance",
        "",
        ToolType.CONSTRAINT_H_DISTANCE,
    ),
    _ToolEntry(
        "constraint_v_distance", "Vertical Distance", "", ToolType.CONSTRAINT_V_DISTANCE
    ),
    _SEP,
    # ── Geometric alignment ───────────────────────────────────────────────────
    _ToolEntry(
        "constraint_horizontal",
        "Horizontal Alignment",
        "",
        ToolType.CONSTRAINT_HORIZONTAL,
    ),
    _ToolEntry(
        "constraint_vertical", "Vertical Alignment", "", ToolType.CONSTRAINT_VERTICAL
    ),
    _SEP,
    # ── Geometric relational ──────────────────────────────────────────────────
    _ToolEntry(
        "constraint_coincident", "Coincident", "", ToolType.CONSTRAINT_COINCIDENT
    ),
    _ToolEntry("constraint_parallel", "Parallel", "", ToolType.CONSTRAINT_PARALLEL),
    _ToolEntry(
        "constraint_perpendicular",
        "Perpendicular",
        "",
        ToolType.CONSTRAINT_PERPENDICULAR,
    ),
    _ToolEntry("constraint_equal", "Equal Size", "", ToolType.CONSTRAINT_EQUAL),
    _ToolEntry("constraint_fixed", "Fix in Place", "", ToolType.CONSTRAINT_FIXED),
    _SEP,
    # ── Advanced ──────────────────────────────────────────────────────────────
    _ToolEntry("constraint_angle", "Angle Constraint", "", ToolType.CONSTRAINT_ANGLE),
    _ToolEntry(
        "constraint_symmetric", "Symmetry Constraint", "", ToolType.CONSTRAINT_SYMMETRY
    ),
    _SEP,
    # ── Construction geometry ──────────────────────────────────────────────────
    _ToolEntry(
        "construction_line", "Construction Line", "", ToolType.CONSTRUCTION_LINE
    ),
    _ToolEntry(
        "construction_circle", "Construction Circle", "", ToolType.CONSTRUCTION_CIRCLE
    ),
    _SEP,
    # ── CAD editing ───────────────────────────────────────────────────────────
    # The shortcut is deliberately NOT part of the tooltip text: the builder
    # below appends it once, localized (owner manual test 2026-10-31 saw
    # "Anfasen (Umschalt+C) — Ecke abschrägen (Shift+C)").
    _ToolEntry(
        "trim_extend", "Trim/Extend — X toggles mode", "I", ToolType.TRIM_EXTEND
    ),
    _ToolEntry(
        "split",
        "Split along line — cut the eligible closed shapes a two-point line crosses",
        "Shift+S",
        ToolType.SPLIT,
    ),
    _ToolEntry(
        "offset", "Offset — parallel copy or parallel line", "O", ToolType.OFFSET
    ),
    _ToolEntry("fillet", "Fillet — round a corner", "Shift+F", ToolType.FILLET),
    _ToolEntry("chamfer", "Chamfer — bevel a corner", "Shift+C", ToolType.CHAMFER),
    _ToolEntry(
        "mirror",
        "Mirror — reflect selection across an axis",
        "Shift+M",
        ToolType.MIRROR,
    ),
]


class ConstraintToolbar(QToolBar):
    """Horizontal toolbar with all constraint tools (FreeCAD Sketcher style).

    Implemented tools are enabled and checkable. Not-yet-implemented tools
    are shown with grayed-out icons and disabled, acting as a roadmap preview.

    Signals:
        tool_selected: Emitted when an enabled tool button is clicked (ToolType).
    """

    tool_selected = pyqtSignal(ToolType)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            QCoreApplication.translate("ConstraintToolbar", "Constraints"), parent
        )
        self._button_group = QButtonGroup(self)
        self._button_group.setExclusive(True)
        self._buttons: dict[ToolType, QToolButton] = {}
        self._icon_buttons: list[tuple[QToolButton, str]] = []

        self._setup_toolbar()

    def _load_icon(self, icon_name: str) -> QIcon | None:
        """Load a themed icon from the central provider (ui/icons.py)."""
        return get_icon(icon_name)

    def _setup_toolbar(self) -> None:
        self.setObjectName("ConstraintToolbar")  # required for QMainWindow.saveState
        self.setMovable(False)
        self.setOrientation(Qt.Orientation.Horizontal)
        self.setIconSize(QSize(24, 24))

        for entry in _TOOLBAR_ENTRIES:
            if entry is _SEP:
                self.addSeparator()
                continue

            implemented = entry.tool_type is not None
            tooltip = QCoreApplication.translate("ConstraintToolbar", entry.tooltip_key)

            button = QToolButton()
            button.setCheckable(implemented)
            button.setEnabled(implemented)
            if entry.shortcut:
                # One shortcut, in the user's own spelling: Qt's key name
                # ("Shift+C") with this app's modifier translation
                # ("Umschalt+C"). The tooltip key no longer repeats it.
                tooltip = f"{tooltip} ({localized_shortcut(entry.shortcut)})"
            button.setToolTip(tooltip)
            button.setFixedSize(36, 36)

            icon = self._load_icon(entry.icon_name)
            if icon:
                button.setIcon(icon)
                button.setIconSize(QSize(24, 24))
                button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            else:
                # Fallback text label derived from icon name
                button.setText(entry.icon_name.replace("constraint_", "").upper()[:3])
                button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

            if implemented:
                if entry.shortcut:
                    button.setShortcut(entry.shortcut)
                self._button_group.addButton(button)
                self._buttons[entry.tool_type] = button  # type: ignore[index]
                tool_type = entry.tool_type
                arm = lambda _checked, tt=tool_type: self.tool_selected.emit(tt)  # noqa: E731
                if tool_type in PROMPTING_TOOLS:
                    # Arming opens a prompt that writes the tool's memory to the settings.
                    button.clicked.connect(arm)
                elif tool_type in _CAD_EDIT_TOOLS:
                    bind_signal(
                        button.clicked, arm,
                        view_only="Arms a CAD tool; the edit is made by the tool's clicks, an entry of its own.",
                    )
                else:
                    bind_signal(
                        button.clicked, arm,
                        view_only="Arms a constraint tool; the constraint is added by the tool's clicks, an entry of its own.",
                    )

            self.addWidget(button)
            self._icon_buttons.append((button, entry.icon_name))

    def set_active_tool(self, tool_type: ToolType) -> None:
        """Highlight the button for the given tool type (called on external tool change).

        Args:
            tool_type: The tool type that became active.
        """
        if tool_type in self._buttons:
            self._buttons[tool_type].setChecked(True)
        else:
            # A non-constraint tool is active — uncheck all constraint buttons
            checked = self._button_group.checkedButton()
            if checked:
                self._button_group.setExclusive(False)
                checked.setChecked(False)
                self._button_group.setExclusive(True)

    def refresh_theme_icons(self) -> None:
        """Re-request all button icons after a theme switch (see §8.21)."""
        for button, icon_name in self._icon_buttons:
            icon = self._load_icon(icon_name)
            if icon is not None:
                button.setIcon(icon)
