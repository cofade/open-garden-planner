"""Dialog for managing custom plant species."""

import contextlib
import logging
import tempfile
import weakref
from pathlib import Path

from PyQt6.QtCore import QEvent, QItemSelectionModel, QObject, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.plant_cycle_label import plant_cycle_label
from open_garden_planner.models.plant_data import PlantSpeciesData
from open_garden_planner.services import get_plant_library
from open_garden_planner.ui.operations import libraries as library_operations
from open_garden_planner.ui.operations.binding import bind_signal, declare_key
from open_garden_planner.ui.operations.context import OpContext, library_context
from open_garden_planner.ui.theme import set_text_role

logger = logging.getLogger(__name__)

#: The dialogs that are open now. The library does not announce changes, so an agent's
#: ``save_custom_plant`` asks them to reload (``refresh_open``).
_OPEN: "weakref.WeakSet[CustomPlantsDialog]" = weakref.WeakSet()


class CustomPlantsDialog(QDialog):
    """Dialog for viewing and managing custom plant species.

    Allows users to view, edit, and delete plants in their custom library.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """Initialize the custom plants dialog.

        Args:
            parent: Parent widget
        """
        super().__init__(parent)
        self.setWindowTitle(self.tr("Manage Custom Plants"))
        self.setMinimumSize(700, 500)
        self.resize(800, 600)

        # Edits are staged in a private copy of the library and only replayed through
        # the real library's operations when the user leaves via OK (#1219).
        self._real_library = get_plant_library()
        self._staging_dir = tempfile.TemporaryDirectory(prefix="ogp-custom-plants-")
        self._staging_cleaned = False
        self._library = self._real_library.copy_for_staging(Path(self._staging_dir.name))
        #: The real library as the dialog opened (or last refreshed); a staged edit is
        #: a difference from THIS, not merely from the real library (which an agent may
        #: have changed while the dialog was open).
        self._baseline = self._library.to_dict()
        self._commit_in_progress = False
        self._staging_operation = False
        #: What a failed commit already wrote, so the retry replays only the
        #: remainder (#1219). A created staged id maps to the real id the
        #: operation returned; an edited real id is remembered once written.
        self._committed_creations: dict[str, str] = {}
        self._committed_changes: set[str] = set()
        self._selected_plant: PlantSpeciesData | None = None
        self._selected_plant_id: str | None = None
        self._selected_plant_ids_cache: list[str] = []

        self._setup_ui()
        self._load_plants()
        _OPEN.add(self)

    @classmethod
    def refresh_open(cls) -> None:
        """Reload every open dialog from the library (called after an agent's write)."""
        for dialog in list(_OPEN):
            with contextlib.suppress(RuntimeError):  # the dialog was deleted under us
                dialog.refresh()

    def refresh(self) -> None:
        """Reload the table, keeping any still-present selected plants.

        An agent's write calls this through ``refresh_open``. With nothing staged yet,
        the table swaps to a fresh copy of the real library so that write is visible;
        with edits staged, the dialog keeps showing its own staged state — the real
        library is written only when the user leaves via OK (#1219).
        """
        if self._commit_in_progress or self._staging_operation:
            return
        if not self._has_staged_changes():
            self._library = self._real_library.copy_for_staging(
                Path(self._staging_dir.name)
            )
            self._baseline = self._library.to_dict()
            self._committed_creations.clear()
            self._committed_changes.clear()
        keep_ids = set(self._selected_plant_ids_cache)
        if not keep_ids and self._selected_plant_id is not None:
            keep_ids = {self._selected_plant_id}
        self._load_plants()
        sel_model = self.table.selectionModel()
        if keep_ids and sel_model is not None:
            flags = (
                QItemSelectionModel.SelectionFlag.Select
                | QItemSelectionModel.SelectionFlag.Rows
            )
            for row in range(self.table.rowCount()):
                cell = self.table.item(row, 4)
                if cell is not None and cell.text() in keep_ids:
                    sel_model.select(self.table.model().index(row, 0), flags)
        self._on_selection_changed()

    def _has_staged_changes(self) -> bool:
        """Whether the private copy differs from what the dialog opened with (#1219)."""
        return self._library.to_dict() != self._baseline

    def _commit_staged(self) -> bool:
        """Replay the staged difference through the real library's operations (#1219).

        Returns True when everything was written (or there was nothing to write) and
        the dialog may close. A refusal keeps the dialog open and leaves the real
        library holding whatever it had already accepted. :attr:`_committed_creations`
        and :attr:`_committed_changes` remember those successful operations, so a
        retry writes only the remainder and an agent's concurrent write is left alone.
        """
        real = self._real_library
        staged = dict(self._library.get_all_plants())
        current = dict(real.get_all_plants())
        # The difference the USER staged, against what the dialog opened with. This
        # deliberately ignores a write an agent made while the dialog was open: the
        # dialog must not delete an agent's new plant or overwrite its edited record.
        created = [
            (pid, plant) for pid, plant in staged.items()
            if pid not in self._baseline
            and pid not in self._committed_creations
            and pid not in current
        ]
        changed = [
            (pid, plant) for pid, plant in staged.items()
            if pid in self._baseline
            and pid not in self._committed_changes
            and plant.to_dict() != self._baseline[pid]
        ]
        deleted = [
            pid for pid in self._baseline if pid not in staged and pid in current
        ]
        # A creation that landed before a failed operation, and that the user has
        # since deleted from the staged list, still has a real copy to delete.
        for staged_id, real_id in self._committed_creations.items():
            if staged_id not in staged and real_id in current and real_id not in deleted:
                deleted.append(real_id)
        if not (created or changed or deleted):
            selected = (
                self._committed_creations.get(
                    self._selected_plant_id, self._selected_plant_id
                )
                if self._selected_plant_id
                else None
            )
            self._selected_plant_id = selected
            self._selected_plant = real.get_plant(selected) if selected else None
            return True

        ctx = library_context(self, plant_library=real)
        failed = False
        committed = False
        last_detail = ""
        notified = False
        from open_garden_planner.ui.library_actions import (
            _library_write_error_detail,
            handle_library_refusal,
        )

        self._commit_in_progress = True
        try:
            for staged_id, plant in created:
                try:
                    result = library_operations.save_custom_plant(
                        ctx, fields=plant.to_dict(), trusted=True,
                    )
                except OperationRefused as refused:
                    last_detail = _library_write_error_detail(refused.__cause__, self.window())
                    if not committed:
                        notified = handle_library_refusal(refused, self)
                    logger.warning("Custom plant commit refused: %s", refused.code)
                    failed = True
                    break
                self._committed_creations[staged_id] = str(result["plant_id"])
                committed = True
            if not failed:
                for plant_id, plant in changed:
                    try:
                        library_operations.save_custom_plant(
                            ctx, plant_id=plant_id, fields=plant.to_dict(), trusted=True,
                        )
                    except OperationRefused as refused:
                        last_detail = _library_write_error_detail(refused.__cause__, self.window())
                        if not committed:
                            notified = handle_library_refusal(refused, self)
                        logger.warning("Custom plant commit refused: %s", refused.code)
                        failed = True
                        break
                    self._committed_changes.add(plant_id)
                    committed = True
            if not failed:
                for plant_id in deleted:
                    try:
                        library_operations.delete_custom_plant(ctx, plant_id=plant_id)
                    except OperationRefused as refused:
                        last_detail = _library_write_error_detail(refused.__cause__, self.window())
                        if not committed:
                            notified = handle_library_refusal(refused, self)
                        logger.warning("Custom plant commit refused: %s", refused.code)
                        failed = True
                        break
                    self._forget_creation_for(plant_id)
                    committed = True
        finally:
            self._commit_in_progress = False

        if failed:
            if committed:
                QMessageBox.warning(
                    self,
                    self.tr("Could not save custom plants"),
                    self.tr("Some changes were saved, but the rest could not be saved.")
                    + (f"\n\n{last_detail}" if last_detail else ""),
                )
            elif not notified:
                QMessageBox.warning(
                    self,
                    self.tr("Could not save custom plants"),
                    self.tr(
                        "The custom plant library could not be changed. Nothing was saved."
                    ),
                )
            # Some of the change may have reached the real library; the table still
            # shows the staged intent, and the next OK replays only the remainder.
            return False

        selected = self._selected_plant_id
        if selected is not None:
            selected = self._committed_creations.get(selected, selected)
        if selected in deleted:
            selected = None
        self._selected_plant_id = selected
        self._selected_plant = real.get_plant(selected) if selected else None
        return True

    def _forget_creation_for(self, real_id: str) -> None:
        """Drop the staged→real mapping of a committed creation just deleted (#1219)."""
        for staged_id, mapped in list(self._committed_creations.items()):
            if mapped == real_id:
                del self._committed_creations[staged_id]

    def accept(self) -> None:
        """Commit the staged additions and deletions, or stay open on a refusal (#1219)."""
        if not self._commit_staged():
            return
        super().accept()

    def done(self, result: int) -> None:
        _OPEN.discard(self)
        if not self._staging_cleaned:
            self._staging_cleaned = True
            self._staging_dir.cleanup()
        super().done(result)

    def _context(self) -> OpContext:
        """What the operations run against: THIS dialog's library, in the app's context
        when the dialog is in the app's window."""
        return library_context(self, plant_library=self._library)

    def _setup_ui(self) -> None:
        """Set up the dialog UI."""
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        # Title
        title = QLabel(self.tr("Custom Plant Library"))
        set_text_role(title, "h1")
        layout.addWidget(title)

        # Description
        desc = QLabel(
            self.tr("Plants you've created or customized are stored here. "
            "These are available across all your projects.")
        )
        desc.setWordWrap(True)
        set_text_role(desc, color_role="secondary")
        layout.addWidget(desc)

        # Table for plant list
        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels([
            self.tr("Common Name"), self.tr("Scientific Name"), self.tr("Family"), self.tr("Cycle"), "ID"
        ])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.installEventFilter(self)

        # Make columns resize properly
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)

        # Hide the ID column (we use it internally)
        self.table.setColumnHidden(4, True)

        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        # Double-clicking a row confirms the selection (picker convenience).
        self.table.itemDoubleClicked.connect(lambda _item: self.accept())
        layout.addWidget(self.table)

        # Button row
        button_layout = QHBoxLayout()
        button_layout.setSpacing(8)

        # Create New button
        self.new_btn = QPushButton(self.tr("Create New"))
        self.new_btn.setToolTip(self.tr("Create a new custom plant species"))
        bind_signal(self.new_btn.clicked, self._on_create_new, op="save_custom_plant")
        button_layout.addWidget(self.new_btn)

        button_layout.addStretch()

        # Delete button
        self.delete_btn = QPushButton(self.tr("Delete"))
        self.delete_btn.setToolTip(self.tr("Delete the selected plant(s)"))
        self.delete_btn.setEnabled(False)
        bind_signal(self.delete_btn.clicked, self._on_delete, op="delete_custom_plant")
        button_layout.addWidget(self.delete_btn)

        layout.addLayout(button_layout)

        # Info label
        self.info_label = QLabel()
        set_text_role(self.info_label, "placeholder")
        layout.addWidget(self.info_label)

        # Dialog buttons: OK confirms the current selection (when used as a
        # picker), Cancel dismisses without assigning.
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    def _load_plants(self) -> None:
        """Load plants from the library into the table."""
        self.table.setRowCount(0)
        plants = self._library.get_all_plants()

        for plant_id, plant in plants:
            row = self.table.rowCount()
            self.table.insertRow(row)

            # Common Name
            common_item = QTableWidgetItem(plant.common_name or "")
            self.table.setItem(row, 0, common_item)

            # Scientific Name
            sci_item = QTableWidgetItem(plant.scientific_name or "")
            sci_item.setData(Qt.ItemDataRole.FontRole, None)
            font = sci_item.font()
            font.setItalic(True)
            sci_item.setFont(font)
            self.table.setItem(row, 1, sci_item)

            # Family
            family_item = QTableWidgetItem(plant.family or "")
            self.table.setItem(row, 2, family_item)

            # Cycle
            cycle_text = plant_cycle_label(plant.cycle)
            cycle_item = QTableWidgetItem(cycle_text)
            self.table.setItem(row, 3, cycle_item)

            # ID (hidden column)
            id_item = QTableWidgetItem(plant_id)
            self.table.setItem(row, 4, id_item)

        # Update info label
        count = len(plants)
        if count == 0:
            self.info_label.setText(self.tr("No custom plants yet. Click 'Create New' to add one."))
        else:
            self.info_label.setText(self.tr("{count} custom plant(s) in library").format(count=count))

    def _selected_plant_ids(self) -> list[str]:
        """Return the IDs of all currently selected rows in row order."""
        sel_model = self.table.selectionModel()
        if sel_model is None:
            return []
        rows = sorted({idx.row() for idx in sel_model.selectedRows()})
        ids: list[str] = []
        for row in rows:
            cell = self.table.item(row, 4)
            if cell is not None and cell.text():
                ids.append(cell.text())
        return ids

    def _on_selection_changed(self) -> None:
        """Handle selection change in the table."""
        ids = self._selected_plant_ids()
        self._selected_plant_ids_cache = ids
        if ids:
            current_row = self.table.currentRow()
            current_cell = self.table.item(current_row, 4) if current_row >= 0 else None
            primary_id = (
                current_cell.text()
                if current_cell is not None and current_cell.text() in ids
                else ids[0]
            )
            self._selected_plant_id = primary_id
            self._selected_plant = self._library.get_plant(primary_id)
            self.delete_btn.setEnabled(True)
        else:
            self._selected_plant = None
            self._selected_plant_id = None
            self.delete_btn.setEnabled(False)

    def eventFilter(self, watched: QObject | None, event: QEvent | None) -> bool:
        """Delete selected custom plant(s) on the Delete key sent to the table (#1193)."""
        if (
            watched is self.table
            and event is not None
            and event.type() == QEvent.Type.KeyPress
            and isinstance(event, QKeyEvent)
            and event.key() == declare_key(
                "CustomPlantsDialog.eventFilter",
                Qt.Key.Key_Delete,
                op="delete_custom_plant",
            )
        ):
            self._on_delete()
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def _on_create_new(self) -> None:
        """Create a new custom plant."""
        # Create a new plant with default values
        self._staging_operation = True
        try:
            plant_id = library_operations.save_custom_plant(
                self._context(),
                fields={
                    "scientific_name": self.tr("New Species"),
                    "common_name": self.tr("New Plant"),
                },
            )["plant_id"]
        except OperationRefused as refused:
            from open_garden_planner.ui.library_actions import show_library_save_error

            if not show_library_save_error(refused, self):
                logger.warning("Custom plant not created: %s", refused)
            return
        finally:
            self._staging_operation = False

        # Reload table and select the new plant
        self._load_plants()

        # Find and select the new row
        for row in range(self.table.rowCount()):
            if self.table.item(row, 4).text() == plant_id:
                self.table.selectRow(row)
                break

        self.info_label.setText(self.tr("New plant created. Edit it in the Plant Details panel."))

    def _on_delete(self) -> None:
        """Delete the selected plant(s) after a single confirmation (#1193)."""
        ids = self._selected_plant_ids()
        if not ids:
            return

        # Confirm deletion once for the whole selection
        if len(ids) == 1:
            plant = self._library.get_plant(ids[0])
            name = plant.common_name if plant is not None else ""
            title = self.tr("Delete Plant")
            message = self.tr(
                "Are you sure you want to delete '{name}'?\n\n"
                "This will remove it from your custom library. "
                "Plants already placed in projects will keep their data."
            ).format(name=name)
        else:
            title = self.tr("Delete Plants")
            message = self.tr(
                "Are you sure you want to delete {count} selected plants?\n\n"
                "This will remove them from your custom library. "
                "Plants already placed in projects will keep their data."
            ).format(count=len(ids))

        result = QMessageBox.question(
            self,
            title,
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if result == QMessageBox.StandardButton.Yes:
            ctx = self._context()
            self._staging_operation = True
            try:
                for plant_id in ids:
                    try:
                        library_operations.delete_custom_plant(ctx, plant_id=plant_id)
                    except OperationRefused as refused:
                        from open_garden_planner.ui.library_actions import (
                            show_library_save_error,
                        )

                        if not show_library_save_error(refused, self):
                            logger.warning("Custom plant %s not deleted: %s", plant_id, refused)
            finally:
                self._staging_operation = False
            self._selected_plant = None
            self._selected_plant_id = None
            self._selected_plant_ids_cache = []
            self._load_plants()
            self._on_selection_changed()

    @property
    def selected_plant(self) -> PlantSpeciesData | None:
        """Get the currently selected plant.

        Returns:
            The selected plant data, or None if no selection
        """
        return self._selected_plant

    @property
    def selected_plant_id(self) -> str | None:
        """Get the ID of the currently selected plant.

        Returns:
            The plant ID, or None if no selection
        """
        return self._selected_plant_id
