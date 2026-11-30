"""Constraints manager panel for listing, editing, and deleting constraints."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from PyQt6.QtCore import QSignalBlocker, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.core.object_types import get_translated_display_name
from open_garden_planner.ui.constraint_presentation import (
    VIOLATED_COLOR,
    constraint_satisfied,
    descriptor_for_name,
)
from open_garden_planner.ui.icons import get_icon, get_pixmap
from open_garden_planner.ui.operations.binding import bind_signal
from open_garden_planner.ui.theme import theme_color
from open_garden_planner.ui.units_notifier import units_notifier

if TYPE_CHECKING:
    from open_garden_planner.core.constraints import Constraint, ConstraintGraph
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene


def _make_status_icon(color: QColor, size: int = 14) -> QPixmap:
    """Create a small circle pixmap in the given color."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(color.darker(120), 1))
    painter.setBrush(color)
    painter.drawEllipse(2, 2, size - 4, size - 4)
    painter.end()
    return pixmap


class ConstraintListItem(QWidget):
    """Widget for a single constraint row in the list."""

    delete_requested = pyqtSignal(UUID)

    def __init__(
        self,
        constraint_id: UUID,
        label_a: str,
        label_b: str,
        target_distance: float,
        satisfied: bool,
        constraint_type_name: str = "DISTANCE",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.constraint_id = constraint_id
        self._setup_ui(
            label_a, label_b, target_distance, satisfied, constraint_type_name
        )

    def _setup_ui(
        self,
        label_a: str,
        label_b: str,
        target_distance: float,
        satisfied: bool,
        constraint_type_name: str,
    ) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(6)

        descriptor = descriptor_for_name(constraint_type_name)
        rgb = descriptor.satisfied_color if satisfied or descriptor.always_colored else VIOLATED_COLOR
        color = QColor(*rgb)

        pixmap = _make_status_icon(color)
        status_label = QLabel()
        status_label.setPixmap(pixmap)
        status_label.setFixedSize(QSize(20, 20))
        status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        status_label.setToolTip(
            self.tr("Satisfied") if satisfied else self.tr("Violated")
        )
        layout.addWidget(status_label)

        # Constraint-type icon (the toolbar glyph for this type) — replaces
        # the ◯ 🔒 ↔ ↕ ⦿ ⌒ text prefixes (#310)
        self._type_icon_name = descriptor.icon_name
        self._type_label = QLabel()
        self._type_label.setFixedSize(QSize(20, 20))
        self._type_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._type_label)

        text, tooltip = descriptor.render(label_a, label_b, target_distance)
        label = QLabel(text)
        label.setToolTip(tooltip)
        layout.addWidget(label, 1)

        # Delete button (provider cross icon — was a "×" text glyph, #310)
        self._delete_btn = QToolButton()
        self._delete_btn.setFixedSize(20, 20)
        self._delete_btn.setToolTip(self.tr("Delete constraint"))
        bind_signal(
            self._delete_btn.clicked,
            lambda: self.delete_requested.emit(self.constraint_id),
            op="remove_constraints",
        )
        layout.addWidget(self._delete_btn)
        self.refresh_theme_icons()

    def refresh_theme_icons(self) -> None:
        """Theme-switch hook (ui/theme._propagate_theme_colors): re-fetch the
        type icon and the delete cross — baked pixmaps do not follow the
        palette by themselves (senior review 2026-08-18)."""
        pixmap = get_pixmap(self._type_icon_name, 16)
        if pixmap is not None:
            self._type_label.setPixmap(pixmap)
        icon = get_icon("cross")
        if icon is not None:
            self._delete_btn.setIcon(icon)


class ConstraintsPanel(QWidget):
    """Sidebar panel for managing distance constraints.

    Lists all constraints with status (satisfied/violated), enables
    selecting, editing (double-click), and deleting constraints.

    Signals:
        constraint_selected: Emitted when a constraint row is clicked.
            Carries the constraint UUID.
        constraint_edit_requested: Emitted on double-click for distance editing.
            Carries the constraint UUID.
        constraint_delete_requested: Emitted when a row's delete button is clicked.
            Carries the constraint UUID.
        constraints_delete_requested: Emitted ONCE by "delete all", with every
            listed constraint's UUID, so the removal is one undo step (#819).
    """

    constraint_selected = pyqtSignal(object)  # UUID
    constraint_edit_requested = pyqtSignal(object)  # UUID
    constraint_delete_requested = pyqtSignal(object)  # UUID
    constraints_delete_requested = pyqtSignal(list)  # list[UUID]

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scene: CanvasScene | None = None
        #: The "delete all" action for this panel's section header. The panel
        #: owns it (icon, theme refresh, enabled only while there is something
        #: to delete); the main window places it and gives it its tooltip.
        self.delete_all_button = self._make_delete_all_button()
        self._setup_ui()
        units_notifier().changed.connect(self._on_units_changed)

    def _make_delete_all_button(self) -> QToolButton:
        button = QToolButton()
        button.setObjectName("constraintsDeleteAllBtn")
        button.setFixedSize(22, 22)
        button.setIconSize(QSize(16, 16))
        button.setEnabled(False)
        bind_signal(button.clicked, self.delete_all, op="remove_constraints")
        return button

    def refresh_theme_icons(self) -> None:
        """Theme-switch hook: the header's bin in the theme's error colour.

        It was a "×" character in a 20 px button with 4 px of padding — a red
        mark about 6 px across (#796).
        """
        icon = get_icon("delete", color=theme_color("error"))
        if icon is not None:
            self.delete_all_button.setIcon(icon)

    def _setup_ui(self) -> None:
        self.refresh_theme_icons()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # Constraint list
        self._list = QListWidget()
        self._list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._list.currentRowChanged.connect(self._on_row_changed)
        self._list.itemDoubleClicked.connect(self._on_double_click)
        layout.addWidget(self._list)

        # Empty state label (shown when no constraints)
        self._empty_label = QLabel(
            self.tr("No constraints yet.\nUse the Constraint tool (K) to add one.")
        )
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.setWordWrap(True)
        self._empty_label.setStyleSheet("QLabel { padding: 12px; font-style: italic; }")
        layout.addWidget(self._empty_label)

        layout.addStretch()

    def set_scene(self, scene: CanvasScene) -> None:
        """Set the canvas scene to read constraints from."""
        self._scene = scene

    def _on_units_changed(self) -> None:
        current = self._list.currentItem()
        selected_id = current.data(Qt.ItemDataRole.UserRole) if current is not None else None
        with QSignalBlocker(self._list):
            self.refresh()
            for row in range(self._list.count()):
                item = self._list.item(row)
                if item is not None and item.data(Qt.ItemDataRole.UserRole) == selected_id:
                    self._list.setCurrentRow(row)
                    break

    def refresh(self) -> None:
        """Rebuild the constraint list from the scene's constraint graph."""
        self._list.clear()

        if self._scene is None:
            self._show_empty(True)
            return

        graph: ConstraintGraph = self._scene.constraint_graph
        constraints = list(graph.constraints.values())

        if not constraints:
            self._show_empty(True)
            return

        self._show_empty(False)

        # Build item-id -> label lookup
        item_labels = self._build_item_labels()

        for constraint in constraints:
            label_a = item_labels.get(constraint.anchor_a.item_id, self.tr("Object"))
            label_b = item_labels.get(constraint.anchor_b.item_id, self.tr("Object"))
            satisfied = self._is_satisfied(constraint)

            row_widget = ConstraintListItem(
                constraint.constraint_id,
                label_a,
                label_b,
                constraint.target_distance,
                satisfied,
                constraint.constraint_type.name,
            )
            row_widget.delete_requested.connect(self.constraint_delete_requested.emit)

            item = QListWidgetItem(self._list)
            hint = row_widget.sizeHint()
            hint.setHeight(max(hint.height(), 32))
            item.setSizeHint(hint)
            # Store constraint id for later retrieval
            item.setData(Qt.ItemDataRole.UserRole, str(constraint.constraint_id))
            self._list.addItem(item)
            self._list.setItemWidget(item, row_widget)

        # Adjust height: show up to 6 rows then scroll
        self._adjust_list_height()

    def delete_all(self) -> None:
        """Delete all constraints (called from header button) as ONE request.

        One signal with every id: the app removes them in one undo step through
        ``remove_constraints`` (#819; before, one request per row made one step each).
        """
        ids = [
            UUID(self._list.item(i).data(Qt.ItemDataRole.UserRole))
            for i in range(self._list.count())
            if self._list.item(i) and self._list.item(i).data(Qt.ItemDataRole.UserRole)
        ]
        if ids:
            self.constraints_delete_requested.emit(ids)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _show_empty(self, empty: bool) -> None:
        """Toggle between empty state and list."""
        self._empty_label.setVisible(empty)
        self._list.setVisible(not empty)
        self.delete_all_button.setEnabled(not empty)

    def _build_item_labels(self) -> dict[UUID, str]:
        """Build a mapping from item UUID to a unique display label."""
        from open_garden_planner.ui.canvas.items.garden_item import GardenItemMixin

        raw: dict[UUID, str] = {}
        if self._scene is None:
            return raw

        for item in self._scene.items():
            if isinstance(item, GardenItemMixin):
                name = getattr(item, "name", "") or ""
                if name:
                    raw[item.item_id] = name
                    continue
                obj_type = getattr(item, "object_type", None)
                if obj_type is not None:
                    raw[item.item_id] = get_translated_display_name(obj_type)
                else:
                    raw[item.item_id] = self.tr("Object")

        # Append counters to disambiguate items with the same label
        label_count: dict[str, int] = {}
        for label in raw.values():
            label_count[label] = label_count.get(label, 0) + 1

        occurrence: dict[str, int] = {}
        labels: dict[UUID, str] = {}
        for item_id, label in raw.items():
            if label_count[label] > 1:
                occurrence[label] = occurrence.get(label, 0) + 1
                labels[item_id] = f"{label} {occurrence[label]}"
            else:
                labels[item_id] = label

        return labels

    def _is_satisfied(self, constraint: Constraint) -> bool:
        """Check whether a constraint is satisfied (within tolerance)."""
        return constraint_satisfied(self._scene, constraint)

    def _adjust_list_height(self) -> None:
        """Adjust list widget height based on number of rows."""
        row_height = 36
        count = self._list.count()
        max_visible = 6
        if count <= max_visible:
            self._list.setFixedHeight(max(row_height, count * row_height))
        else:
            height = max_visible * row_height
            self._list.setMaximumHeight(height)
            self._list.setMinimumHeight(height)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    def _on_row_changed(self, row: int) -> None:
        """Handle row selection — select both constrained objects on canvas."""
        if row < 0:
            return
        item = self._list.item(row)
        if item is None:
            return
        cid_str = item.data(Qt.ItemDataRole.UserRole)
        if cid_str:
            self.constraint_selected.emit(UUID(cid_str))

    def _on_double_click(self, item: QListWidgetItem) -> None:
        """Handle double-click — request distance editing."""
        cid_str = item.data(Qt.ItemDataRole.UserRole)
        if cid_str:
            self.constraint_edit_requested.emit(UUID(cid_str))
