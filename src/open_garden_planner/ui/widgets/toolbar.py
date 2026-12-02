"""Main toolbar with core drawing and selection tools (CAD-style).

Object-category dropdowns and the global object search live in the
separate `CategoryToolbar`, added to the right of the constraint toolbar.
"""

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QButtonGroup,
    QToolBar,
    QToolButton,
    QWidget,
)

from open_garden_planner.core.tools import ToolType
from open_garden_planner.ui.icons import get_icon
from open_garden_planner.ui.operations.binding import bind_signal


class MainToolbar(QToolBar):
    """CAD-style top toolbar with core tools: Select, Measure, annotations, Plant Grid.

    Signals:
        tool_selected: Emitted when a tool button is clicked (ToolType)
    """

    tool_selected = pyqtSignal(ToolType)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(self.tr("Tools"), parent)

        self._button_group = QButtonGroup(self)
        self._button_group.setExclusive(True)
        self._buttons: dict[ToolType, QToolButton] = {}
        self._icon_names: dict[ToolType, str] = {}

        self._setup_toolbar()
        self._connect_signals()

    def _load_icon(self, icon_name: str) -> QIcon | None:
        """Load a themed icon from the central provider (ui/icons.py)."""
        return get_icon(icon_name)

    def _setup_toolbar(self) -> None:
        self.setObjectName("MainToolbar")  # required for QMainWindow.saveState
        self.setMovable(False)
        self.setOrientation(Qt.Orientation.Horizontal)
        self.setIconSize(QSize(24, 24))

        self._add_tool_button(
            ToolType.SELECT, "select", self.tr("Select (V)"),
            self.tr("Select and move objects"), "V",
        )
        self._add_tool_button(
            ToolType.MEASURE, "measure", self.tr("Measure (M)"),
            self.tr("Measure distances between two points"), "M",
        )
        self._add_tool_button(
            ToolType.TEXT, "text_annotation", self.tr("Text"),
            self.tr("Place a text annotation"), "",
        )
        self._add_tool_button(
            ToolType.CALLOUT, "callout_annotation", self.tr("Callout"),
            self.tr("Place a callout annotation with leader line"), "",
        )
        self._add_tool_button(
            ToolType.JOURNAL_PIN, "journal_pin", self.tr("Journal Pin"),
            self.tr("Drop a garden-journal note pin"), "J",
        )

        self._add_tool_button(
            ToolType.PLANT_GRID, "plant_grid", self.tr("Plant Grid"),
            self.tr("Place a grid of plants"), "",
        )

        self._buttons[ToolType.SELECT].setChecked(True)

    def _add_tool_button(
        self,
        tool_type: ToolType,
        icon_name: str,
        label: str,
        tooltip: str,
        shortcut: str,
    ) -> None:
        button = QToolButton()
        button.setCheckable(True)
        button.setToolTip(f"{tooltip} ({shortcut})" if shortcut else tooltip)

        self._icon_names[tool_type] = icon_name
        icon = self._load_icon(icon_name)
        if icon:
            button.setIcon(icon)
            button.setIconSize(QSize(24, 24))
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        else:
            button.setText(label)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

        button.setFixedSize(36, 36)
        if shortcut:
            button.setShortcut(shortcut)

        self._button_group.addButton(button)
        self._buttons[tool_type] = button
        self.addWidget(button)

    def _connect_signals(self) -> None:
        for tool_type, button in self._buttons.items():
            def select(_checked: bool, tt: ToolType = tool_type) -> None:
                self.tool_selected.emit(tt)

            if tool_type == ToolType.MEASURE:
                # The Measure tool changes nothing: it reports the distance between two
                # points, which the agent reads with measure_distance (#818).
                bind_signal(
                    button.clicked,
                    select,
                    view_only="The Measure tool only reports a distance and changes no data",
                )
            else:
                bind_signal(
                    button.clicked,
                    select,
                    view_only="Arms a drawing tool; the object is created by the tool's clicks, an entry of its own.",
                )

    def set_active_tool(self, tool_type: ToolType) -> None:
        if tool_type in self._buttons:
            self._buttons[tool_type].setChecked(True)
        else:
            # A tool with no button on this toolbar is active (a constraint
            # tool, a gallery draw tool, …) — uncheck whichever button is
            # still checked so it doesn't stay highlighted alongside the
            # tool that's actually active. See #304.
            checked = self._button_group.checkedButton()
            if checked:
                self._button_group.setExclusive(False)
                checked.setChecked(False)
                self._button_group.setExclusive(True)

    def refresh_theme_icons(self) -> None:
        """Re-request all button icons after a theme switch (see §8.21)."""
        for tool_type, icon_name in self._icon_names.items():
            icon = self._load_icon(icon_name)
            if icon is not None:
                self._buttons[tool_type].setIcon(icon)
