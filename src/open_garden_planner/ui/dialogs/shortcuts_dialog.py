"""Keyboard shortcuts reference dialog."""

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import (
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.ui.operations.binding import bind_signal, declare_key


class ShortcutsDialog(QDialog):
    """Dialog showing all keyboard shortcuts."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Initialize the shortcuts dialog."""
        super().__init__(parent)
        self.setWindowTitle(self.tr("Keyboard Shortcuts"))
        self.setMinimumSize(500, 600)
        self._setup_ui()

    def _localize_shortcut(self, shortcut: str) -> str:
        """Localize keyboard modifier and arrow-key names for display.

        Delegates to :func:`open_garden_planner.ui.shortcut_text.translate_shortcut_tokens`
        so the shortcuts dialog and the constraint toolbar use one set of
        translations (PF-UI-32). The strings here are plain ("Ctrl+Shift+Up"),
        not key sequences, so no Qt native conversion is applied.
        """
        from open_garden_planner.ui.shortcut_text import translate_shortcut_tokens

        return translate_shortcut_tokens(shortcut)

    def _setup_ui(self) -> None:
        """Set up the dialog UI."""
        layout = QVBoxLayout(self)

        # Create scroll area for shortcuts
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)

        # Container widget for all shortcut groups
        container = QWidget()
        container_layout = QVBoxLayout(container)
        container_layout.setSpacing(16)

        # File operations
        file_group = self._create_shortcut_group(self.tr("File"), [
            (self._localize_shortcut("Ctrl+N"), self.tr("New Project")),
            (self._localize_shortcut("Ctrl+O"), self.tr("Open Project")),
            (self._localize_shortcut("Ctrl+S"), self.tr("Save")),
            (self._localize_shortcut("Ctrl+Shift+S"), self.tr("Save As")),
            (self._localize_shortcut("Alt+F4"), self.tr("Exit")),
        ])
        container_layout.addWidget(file_group)

        # Edit operations
        edit_group = self._create_shortcut_group(self.tr("Edit"), [
            (self._localize_shortcut("Ctrl+Z"), self.tr("Undo")),
            (self._localize_shortcut("Ctrl+Y"), self.tr("Redo")),
            (self._localize_shortcut("Ctrl+X"), self.tr("Cut")),
            (self._localize_shortcut("Ctrl+C"), self.tr("Copy")),
            (self._localize_shortcut("Ctrl+V"), self.tr("Paste")),
            (self._localize_shortcut("Ctrl+D"), self.tr("Duplicate")),
            (self._localize_shortcut("Delete"), self.tr("Delete selected")),
            (self._localize_shortcut("Ctrl+A"), self.tr("Select All")),
            (
                self._localize_shortcut("Ctrl+Shift+] / Ctrl+Shift+Up"),
                self.tr("Bring to Front"),
            ),
            (self._localize_shortcut("Ctrl+] / Ctrl+Up"), self.tr("Bring Forward")),
            (self._localize_shortcut("Ctrl+[ / Ctrl+Down"), self.tr("Send Backward")),
            (
                self._localize_shortcut("Ctrl+Shift+[ / Ctrl+Shift+Down"),
                self.tr("Send to Back"),
            ),
        ])
        container_layout.addWidget(edit_group)

        # View operations
        view_group = self._create_shortcut_group(self.tr("View"), [
            (self._localize_shortcut("Ctrl++"), self.tr("Zoom In")),
            (self._localize_shortcut("Ctrl+-"), self.tr("Zoom Out")),
            (self._localize_shortcut("Ctrl+0"), self.tr("Fit to Window")),
            ("G", self.tr("Toggle Grid")),
            ("S", self.tr("Toggle Snap to Grid")),
            (self._localize_shortcut("Ctrl+Shift+A"), self.tr("Garden Assistant")),
            ("F11", self.tr("Fullscreen Preview")),
            (self._localize_shortcut("Escape"), self.tr("Exit Fullscreen Preview")),
            (self.tr("Scroll Wheel"), self.tr("Zoom")),
            (self.tr("Middle Mouse Drag"), self.tr("Pan")),
        ])
        container_layout.addWidget(view_group)

        # The 3D workspace (Phase 17, ADR-060) — the camera keys act while the 3D
        # view has the keyboard (click into it first)
        view3d_group = self._create_shortcut_group(self.tr("3D View"), [
            (self._localize_shortcut("Alt+1"), self.tr("Plan only")),
            (self._localize_shortcut("Alt+2"), self.tr("3D only")),
            (self._localize_shortcut("Alt+3"), self.tr("Plan and 3D side by side (Split)")),
            (self.tr("Left Mouse Drag"), self.tr("Pan the 3D view")),
            (self.tr("Right Mouse Drag"), self.tr("Orbit the 3D view")),
            (self.tr("Scroll Wheel"), self.tr("Zoom")),
            (self.tr("Arrow Keys"), self.tr("Pan the 3D view")),
            (self._localize_shortcut("Alt+") + self.tr("Arrow Keys"),
             self.tr("Orbit the 3D view")),
            (self.tr("Page Up / Page Down"), self.tr("Zoom")),
            (
                QKeySequence(declare_key(
                    "ShortcutsDialog._setup_ui",
                    Qt.Key.Key_Home,
                    view_only="Only names the Home key in the shortcut list.",
                )).toString(
                    QKeySequence.SequenceFormat.NativeText
                ),
                self.tr("Reset 3D View"),
            ),
            (self.tr("Click"), self.tr("Select the object under the pointer")),
        ])
        container_layout.addWidget(view3d_group)

        walk_group = self._create_shortcut_group(self.tr("Walk Mode (3D)"), [
            (self.tr("W A S D / Arrow Keys"), self.tr("Walk")),
            (self._localize_shortcut("Shift"), self.tr("Run")),
            (self.tr("Mouse Drag"), self.tr("Look around")),
            (self._localize_shortcut("Escape"), self.tr("Leave walk mode")),
        ])
        container_layout.addWidget(walk_group)

        # Dashboard tabs (contiguous 1–5 since #310)
        tabs_group = self._create_shortcut_group(self.tr("Dashboard Tabs"), [
            (self._localize_shortcut("Ctrl+1"), self.tr("Garden Plan tab")),
            (self._localize_shortcut("Ctrl+2"), self.tr("Planting Calendar tab")),
            (self._localize_shortcut("Ctrl+3"), self.tr("Seed Inventory tab")),
            (self._localize_shortcut("Ctrl+4"), self.tr("Tasks tab")),
            (self._localize_shortcut("Ctrl+5"), self.tr("Harvest tab")),
        ])
        container_layout.addWidget(tabs_group)

        # Drawing tools
        tools_group = self._create_shortcut_group(self.tr("Drawing Tools"), [
            ("V", self.tr("Select Tool")),
            (
                self._localize_shortcut("Escape"),
                self.tr("Cancel and return to the Select tool"),
            ),
            ("M", self.tr("Measure Tool")),
            ("R", self.tr("Rectangle")),
            ("P", self.tr("Polygon")),
            ("C", self.tr("Circle")),
        ])
        container_layout.addWidget(tools_group)

        # CAD editing tools (the same shortcuts their toolbar buttons carry)
        cad_group = self._create_shortcut_group(self.tr("CAD Editing"), [
            (self._localize_shortcut("I"), self.tr("Trim/Extend")),
            (self._localize_shortcut("Shift+S"), self.tr("Split along line")),
            (self._localize_shortcut("O"), self.tr("Offset")),
            (self._localize_shortcut("Shift+F"), self.tr("Fillet")),
            (self._localize_shortcut("Shift+C"), self.tr("Chamfer")),
            (self._localize_shortcut("Shift+M"), self.tr("Mirror")),
        ])
        container_layout.addWidget(cad_group)

        # Property objects
        property_group = self._create_shortcut_group(self.tr("Property Objects"), [
            ("H", self.tr("House")),
            ("T", self.tr("Terrace/Patio")),
            ("D", self.tr("Driveway")),
            ("B", self.tr("Garden Bed")),
            ("F", self.tr("Fence")),
            ("W", self.tr("Wall")),
            ("L", self.tr("Path")),
        ])
        container_layout.addWidget(property_group)

        # Plant tools
        plant_group = self._create_shortcut_group(self.tr("Plant Tools"), [
            ("1", self.tr("Tree")),
            ("2", self.tr("Shrub")),
            ("3", self.tr("Perennial")),
            (self._localize_shortcut("Ctrl+K"), self.tr("Search Plant Database")),
        ])
        container_layout.addWidget(plant_group)

        # Object manipulation
        manipulation_group = self._create_shortcut_group(self.tr("Object Manipulation"), [
            (self.tr("Arrow Keys"), self.tr("Move selected (by grid size)")),
            (self.tr("Shift+Arrow Keys"), self.tr("Move selected (by 1cm)")),
            (self.tr("Double-click"), self.tr("Edit object label")),
        ])
        container_layout.addWidget(manipulation_group)

        container_layout.addStretch()

        scroll.setWidget(container)
        layout.addWidget(scroll)

        # Close button
        close_btn = QPushButton(self.tr("Close"))
        bind_signal(close_btn.clicked, self.accept, view_only="Closes the window.")
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)

    def _create_shortcut_group(
        self, title: str, shortcuts: list[tuple[str, str]]
    ) -> QGroupBox:
        """Create a group box with shortcuts.

        Args:
            title: Group title
            shortcuts: List of (shortcut, description) tuples

        Returns:
            QGroupBox containing the shortcuts
        """
        group = QGroupBox(title)
        layout = QVBoxLayout(group)
        layout.setSpacing(4)

        for shortcut, description in shortcuts:
            row = QHBoxLayout()

            # Shortcut label (styled as keyboard key - theme-aware)
            shortcut_label = QLabel(shortcut)
            shortcut_label.setStyleSheet(
                "QLabel {"
                "  background-color: palette(button);"
                "  color: palette(button-text);"
                "  border: 1px solid palette(mid);"
                "  border-radius: 3px;"
                "  padding: 2px 6px;"
                "  font-family: monospace;"
                "  font-weight: bold;"
                "}"
            )
            shortcut_label.setFixedWidth(140)
            shortcut_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

            # Description label
            desc_label = QLabel(description)

            row.addWidget(shortcut_label)
            row.addWidget(desc_label)
            row.addStretch()

            layout.addLayout(row)

        return group
