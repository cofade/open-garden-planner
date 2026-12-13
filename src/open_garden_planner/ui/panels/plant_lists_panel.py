"""Sidebar panel for Plant Lists and Favourites (US-G4, issue #320).

Allows users to manage plant collections (⭐ Favorites + custom palettes),
drag species onto the canvas, edit notes, import/export lists as JSON,
and update species snapshots from placed plants.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QDrag, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.plant_renderer import render_plant_pixmap
from open_garden_planner.core.tools.refusal_messages import message_for
from open_garden_planner.models.plant_data import PlantSpeciesData
from open_garden_planner.models.plant_lists import (
    PlantListEntry,
    PlantListStore,
    get_plant_list_store,
)
from open_garden_planner.ui.operations import libraries as library_operations
from open_garden_planner.ui.operations.binding import bind_action, bind_signal
from open_garden_planner.ui.operations.context import OpContext, library_context
from open_garden_planner.ui.theme import set_text_role, theme_color, theme_qcolor

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene

logger = logging.getLogger(__name__)


class _DraggablePlantListWidget(QListWidget):
    """QListWidget supporting drag-to-canvas for plant list entries."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setDragEnabled(True)

    def startDrag(self, supportedActions: Qt.DropAction) -> None:  # noqa: ARG002
        item = self.currentItem()
        if not item:
            return
        entry_id = item.data(Qt.ItemDataRole.UserRole)
        species_json = item.data(Qt.ItemDataRole.UserRole + 1)
        if not entry_id:
            return

        drag = QDrag(self)
        from PyQt6.QtCore import QMimeData

        mime_data = QMimeData()
        mime_data.setText(f"plant_list:{entry_id}")
        if species_json:
            mime_data.setData("application/x-ogp-plant-data", species_json.encode("utf-8"))
        drag.setMimeData(mime_data)

        icon = item.icon()
        if not icon.isNull():
            pixmap = icon.pixmap(32, 32)
            drag.setPixmap(pixmap)
            drag.setHotSpot(QPoint(16, 16))

        drag.exec(Qt.DropAction.CopyAction)


class PlantListsPanel(QWidget):
    """Sidebar panel for browsing, managing, and dragging plant lists."""

    def __init__(
        self,
        store: PlantListStore | None = None,
        canvas_scene: CanvasScene | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._store = store or get_plant_list_store()
        self._canvas_scene = canvas_scene
        self._current_list_id: str = PlantListStore.FAVORITES_ID

        self._setup_ui()
        self._store.changed.connect(self._on_store_changed)
        self._refresh_lists_dropdown()
        self._refresh_entries()

    def set_canvas_scene(self, scene: CanvasScene | None) -> None:
        """Update canvas scene reference."""
        self._canvas_scene = scene

    def _context(self) -> OpContext:
        """What the operations run against: THIS panel's store (the app's own one in the
        running app), so a test that injects a store sees the same one the panel shows."""
        return library_context(
            self, plant_list_store=self._store, canvas_scene=self._canvas_scene
        )

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # Header / List Selector Row
        top_row = QHBoxLayout()
        top_row.setSpacing(4)

        self._list_combo = QComboBox()
        bind_signal(
            self._list_combo.currentIndexChanged,
            self._on_list_selected,
            view_only="Shows the chosen plant list.",
        )
        top_row.addWidget(self._list_combo, 1)

        self._menu_btn = QToolButton()
        from open_garden_planner.ui.icons import get_icon

        chevron = get_icon("chevron_down")
        if chevron is not None:
            self._menu_btn.setIcon(chevron)
        else:
            self._menu_btn.setText("...")
        self._menu_btn.setToolTip(self.tr("List Actions"))
        self._menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._setup_list_menu()
        top_row.addWidget(self._menu_btn)

        layout.addLayout(top_row)

        # Description label
        self._desc_label = QLabel()
        self._desc_label.setWordWrap(True)
        set_text_role(self._desc_label, "hint")
        self._desc_label.setStyleSheet(
            f"color: {theme_color('text_secondary')}; font-size: 11px;"
        )
        layout.addWidget(self._desc_label)

        # Entries list
        self._entries_list = _DraggablePlantListWidget()
        self._entries_list.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self._entries_list.customContextMenuRequested.connect(
            self._on_entry_context_menu
        )
        layout.addWidget(self._entries_list, 1)

        # Bottom action buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(4)

        self._add_selected_btn = QPushButton(
            self.tr("+ Add Selected from Plan")
        )
        self._add_selected_btn.setToolTip(
            self.tr("Add currently selected canvas plants to this list")
        )
        bind_signal(
            self._add_selected_btn.clicked,
            self._on_add_selected_from_canvas,
            op="add_plant_list_entry",
        )
        btn_layout.addWidget(self._add_selected_btn)

        layout.addLayout(btn_layout)

    def _setup_list_menu(self) -> None:
        menu = QMenu(self)

        act_new = bind_action(
            self.tr("New List..."), op="create_plant_list", parent=self,
            triggered=self._on_new_list,
        )
        menu.addAction(act_new)

        self._act_rename = bind_action(
            self.tr("Rename List..."), op="rename_plant_list", parent=self,
            triggered=self._on_rename_list,
        )
        menu.addAction(self._act_rename)

        self._act_delete = bind_action(
            self.tr("Delete List"), op="delete_plant_list", parent=self,
            triggered=self._on_delete_list,
        )
        menu.addAction(self._act_delete)

        menu.addSeparator()

        act_export = bind_action(
            self.tr("Export List to JSON..."), op="export_plant_list", parent=self,
            triggered=self._on_export_list,
        )
        menu.addAction(act_export)

        act_import = bind_action(
            self.tr("Import List from JSON..."), op="import_plant_list", parent=self,
            triggered=self._on_import_list,
        )
        menu.addAction(act_import)

        self._menu_btn.setMenu(menu)

    # ── Refresh logic ─────────────────────────────────────────────────────────

    def _on_store_changed(self) -> None:
        """Handle store change event."""
        self._refresh_lists_dropdown()
        self._refresh_entries()

    def _refresh_lists_dropdown(self) -> None:
        """Populate the list combo box."""
        self._list_combo.blockSignals(True)
        self._list_combo.clear()

        all_lists = self._store.all_lists()
        select_index = 0
        from open_garden_planner.ui.icons import get_icon

        star_icon = get_icon("star")
        for idx, pl in enumerate(all_lists):
            if pl.id == PlantListStore.FAVORITES_ID:
                fav_name = self.tr("Favorites")
                if star_icon is not None:
                    self._list_combo.addItem(star_icon, fav_name, pl.id)
                else:
                    self._list_combo.addItem(fav_name, pl.id)
            else:
                self._list_combo.addItem(pl.name, pl.id)
            if pl.id == self._current_list_id:
                select_index = idx

        if all_lists:
            self._list_combo.setCurrentIndex(select_index)
            self._current_list_id = self._list_combo.currentData() or PlantListStore.FAVORITES_ID

        self._list_combo.blockSignals(False)
        self._update_actions_state()

    def _update_actions_state(self) -> None:
        """Enable/disable actions based on current list."""
        is_fav = self._current_list_id == PlantListStore.FAVORITES_ID
        self._act_rename.setEnabled(not is_fav)
        self._act_delete.setEnabled(not is_fav)

        curr_list = self._store.get_list(self._current_list_id)
        if curr_list and curr_list.description:
            self._desc_label.setText(curr_list.description)
            self._desc_label.show()
        else:
            self._desc_label.hide()

    @staticmethod
    def _classify_object_type(species: PlantSpeciesData) -> ObjectType:
        """Heuristically classify species as tree, shrub, or perennial for icon rendering."""
        name_lower = f"{species.common_name or ''} {species.scientific_name or ''}".lower()
        height = species.max_height_cm or 0.0
        if height >= 350 or any(kw in name_lower for kw in ("tree", "baum", "arbor", "palm", "conifer")):
            return ObjectType.TREE
        if height >= 100 or any(kw in name_lower for kw in ("shrub", "bush", "strauch", "busch")):
            return ObjectType.SHRUB
        return ObjectType.PERENNIAL

    def _create_thumbnail_for_species(self, species: PlantSpeciesData) -> QIcon:
        """Generate a thumbnail icon for a species matching its botanical habit."""
        name = species.common_name or species.scientific_name or ""
        obj_type = self._classify_object_type(species)
        pixmap = render_plant_pixmap(
            obj_type, diameter=32, species=name
        )
        if pixmap and not pixmap.isNull():
            return QIcon(pixmap)

        # Fallback circle icon
        fallback = QPixmap(32, 32)
        fallback.fill(Qt.GlobalColor.transparent)
        from PyQt6.QtGui import QPainter
        painter = QPainter(fallback)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(theme_qcolor("accent"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(2, 2, 28, 28)
        painter.end()
        return QIcon(fallback)

    def _refresh_entries(self) -> None:
        """Populate the list entries widget, preserving selection and scroll position."""
        current_item = self._entries_list.currentItem()
        selected_entry_id = current_item.data(Qt.ItemDataRole.UserRole) if current_item else None
        v_bar = self._entries_list.verticalScrollBar()
        v_scroll = v_bar.value() if v_bar is not None else 0

        self._entries_list.clear()
        curr_list = self._store.get_list(self._current_list_id)
        if not curr_list:
            return

        reselect_item = None
        for entry in curr_list.entries:
            sp = entry.species
            common = sp.common_name or self.tr("Unknown Plant")
            scientific = sp.scientific_name

            title = f"{common} ({scientific})" if scientific and scientific != common else common
            note_line = self.tr("Note: {note}").format(note=entry.note)
            display_text = f"{title}\n{note_line}" if entry.note else title

            item = QListWidgetItem(display_text)
            item.setData(Qt.ItemDataRole.UserRole, entry.id)
            item.setData(Qt.ItemDataRole.UserRole + 1, json.dumps(sp.to_dict()))
            item.setIcon(self._create_thumbnail_for_species(sp))

            tooltip_parts = [title]
            if sp.data_source:
                tooltip_parts.append(self.tr("Source: {source}").format(source=sp.data_source.title()))
            if entry.note:
                tooltip_parts.append(self.tr("Note: {note}").format(note=entry.note))
            tooltip_parts.append(self.tr("Drag to place on canvas"))
            item.setToolTip("\n".join(tooltip_parts))

            self._entries_list.addItem(item)
            if selected_entry_id and entry.id == selected_entry_id:
                reselect_item = item

        if reselect_item:
            self._entries_list.setCurrentItem(reselect_item)
        if v_bar is not None:
            v_bar.setValue(v_scroll)

    def _run(self, operation: Any, **params: Any) -> None:
        """Run one library operation for a menu entry or a button.

        A ``write_failed`` refusal surfaces a translated warning dialog (#1148);
        benign refusals (the entry is gone, nothing would change) are logged and
        dropped so an exception never escapes a Qt slot."""
        from open_garden_planner.ui.library_actions import show_write_failed_warning

        try:
            operation(self._context(), **params)
        except OperationRefused as refused:
            if not show_write_failed_warning(self, refused.code) and refused.code not in (
                "unchanged",
                "already_listed",
            ):
                logger.warning("Plant list action refused: %s", refused)

    # ── List operations ───────────────────────────────────────────────────────

    def _on_list_selected(self, index: int) -> None:
        if index < 0:
            return
        list_id = self._list_combo.itemData(index)
        if list_id:
            self._current_list_id = list_id
            self._update_actions_state()
            self._refresh_entries()

    def _on_new_list(self) -> None:
        name, ok = QInputDialog.getText(
            self,
            self.tr("New Plant List"),
            self.tr("List name:"),
        )
        if ok and name.strip():
            from open_garden_planner.ui.library_actions import show_write_failed_warning

            try:
                created = library_operations.create_plant_list(
                    self._context(), name=name.strip()
                )
            except OperationRefused as refused:
                show_write_failed_warning(self, refused.code)
                return
            self._current_list_id = created["list_id"]
            self._refresh_lists_dropdown()
            self._refresh_entries()

    def _on_rename_list(self) -> None:
        curr_list = self._store.get_list(self._current_list_id)
        if not curr_list or curr_list.id == PlantListStore.FAVORITES_ID:
            return

        name, ok = QInputDialog.getText(
            self,
            self.tr("Rename Plant List"),
            self.tr("New name:"),
            text=curr_list.name,
        )
        if ok and name.strip():
            from open_garden_planner.ui.library_actions import show_write_failed_warning

            try:
                library_operations.rename_plant_list(
                    self._context(), list_id=curr_list.id, name=name.strip()
                )
            except OperationRefused as refused:
                show_write_failed_warning(self, refused.code)
                return  # the same name again: nothing to change
            self._refresh_lists_dropdown()

    def _on_delete_list(self) -> None:
        curr_list = self._store.get_list(self._current_list_id)
        if not curr_list or curr_list.id == PlantListStore.FAVORITES_ID:
            return

        reply = QMessageBox.question(
            self,
            self.tr("Delete Plant List"),
            self.tr("Are you sure you want to delete '{name}'?").format(
                name=curr_list.name
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            from open_garden_planner.ui.library_actions import show_write_failed_warning

            try:
                library_operations.delete_plant_list(self._context(), list_id=curr_list.id)
            except OperationRefused as refused:
                show_write_failed_warning(self, refused.code)
                return
            self._current_list_id = PlantListStore.FAVORITES_ID
            self._refresh_lists_dropdown()
            self._refresh_entries()

    def _on_export_list(self) -> None:
        curr_list = self._store.get_list(self._current_list_id)
        if not curr_list:
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Export Plant List"),
            f"{curr_list.name.replace(' ', '_')}.json",
            self.tr("JSON Files (*.json)"),
        )
        if file_path:
            try:
                json_data = library_operations.export_plant_list(
                    self._context(), list_id=curr_list.id
                )["json_text"]
                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(json_data)
                QMessageBox.information(
                    self,
                    self.tr("Export Successful"),
                    self.tr("List exported to {path}").format(path=file_path),
                )
            except OperationRefused as refused:
                QMessageBox.warning(
                    self,
                    self.tr("Export Failed"),
                    self.tr("Could not export list: {error}").format(
                        error=message_for(self.list_file_refusal_messages(), refused)
                    ),
                )
            except Exception as e:  # writing the file: the OS's own (localised) text
                QMessageBox.warning(
                    self,
                    self.tr("Export Failed"),
                    self.tr("Could not export list: {error}").format(error=str(e)),
                )

    @staticmethod
    def list_file_refusal_messages() -> dict[str, str]:
        """The panel's text for each refusal of ``import_plant_list`` and
        ``export_plant_list`` (``libraries.IMPORT_LIST_CODES``, ``EXPORT_LIST_CODES``)."""
        from PyQt6.QtCore import QCoreApplication

        return {
            "invalid_import": QCoreApplication.translate(
                "PlantListsPanel", "The file is not a plant list exported by this app."
            ),
            "too_large": QCoreApplication.translate(
                "PlantListsPanel", "The file is too large to be a plant list."
            ),
            "unknown_list": QCoreApplication.translate(
                "PlantListsPanel", "The list no longer exists."
            ),
            "write_failed": QCoreApplication.translate(
                "PlantListsPanel",
                "Could not save plant lists. Check that the folder is writable.",
            ),
        }

    def _on_import_list(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Import Plant List"),
            "",
            self.tr("JSON Files (*.json)"),
        )
        if file_path:
            try:
                # The file's size is checked before it is read whole: a UTF-8 character is
                # at most 4 bytes, so a file over 4x the limit is over it in characters too.
                if os.path.getsize(file_path) > library_operations.MAX_IMPORT_CHARS * 4:
                    QMessageBox.warning(
                        self,
                        self.tr("Import Failed"),
                        self.tr("Could not import list: {error}").format(
                            error=self.list_file_refusal_messages()["too_large"]
                        ),
                    )
                    return
                with open(file_path, encoding="utf-8") as f:
                    content = f.read()
                created = library_operations.import_plant_list(
                    self._context(), json_text=content
                )
                imported = self._store.get_list(created["list_id"])
                if imported is None:  # pragma: no cover - the operation just stored it
                    raise ValueError("the imported list is gone")
                self._current_list_id = imported.id
                self._refresh_lists_dropdown()
                self._refresh_entries()
                QMessageBox.information(
                    self,
                    self.tr("Import Successful"),
                    self.tr("Imported list '{name}' with {count} plants.").format(
                        name=imported.name, count=len(imported.entries)
                    ),
                )
            except OperationRefused as refused:
                QMessageBox.warning(
                    self,
                    self.tr("Import Failed"),
                    self.tr("Could not import list: {error}").format(
                        error=message_for(self.list_file_refusal_messages(), refused)
                    ),
                )
            except Exception as e:  # reading the file: the OS's own (localised) text
                QMessageBox.warning(
                    self,
                    self.tr("Import Failed"),
                    self.tr("Could not import list: {error}").format(error=str(e)),
                )

    # ── Entry Context Menu & Actions ──────────────────────────────────────────

    def _on_entry_context_menu(self, pos: QPoint) -> None:
        item = self._entries_list.itemAt(pos)
        if not item:
            return

        entry_id = item.data(Qt.ItemDataRole.UserRole)
        pl, entry = self._store.get_entry(entry_id)
        if not pl or not entry:
            return

        menu = QMenu(self)

        # Note action
        act_note = bind_action(
            self.tr("Edit Note..."), op="update_plant_list_entry", parent=self,
            triggered=lambda: self._on_edit_entry_note(entry),
        )
        menu.addAction(act_note)

        # Move to list submenu
        other_lists = [
            l_obj for l_obj in self._store.all_lists() if l_obj.id != pl.id
        ]
        if other_lists:
            move_menu = menu.addMenu(self.tr("Move to List"))
            if move_menu is not None:
                from open_garden_planner.ui.icons import get_icon

                star_icon = get_icon("star")
                for dest_list in other_lists:
                    is_fav = dest_list.id == PlantListStore.FAVORITES_ID
                    dest_name = self.tr("Favorites") if is_fav else dest_list.name
                    dest_id = dest_list.id
                    act_move = bind_action(
                        dest_name, op="update_plant_list_entry", parent=self,
                        triggered=lambda _, d_id=dest_id: self._run(
                            library_operations.update_plant_list_entry,
                            list_id=pl.id, entry_id=entry.id, move_to_list_id=d_id,
                        ),
                    )
                    if is_fav and star_icon is not None:
                        act_move.setIcon(star_icon)
                    move_menu.addAction(act_move)

        # Update from plan action
        canvas_plant = self._find_selected_canvas_plant_matching(entry.species_key)
        act_update = bind_action(
            self.tr("Update from Plan"), op="update_plant_list_entry", parent=self,
            triggered=(
                (lambda: self._on_update_entry_from_plan(entry, canvas_plant))
                if canvas_plant
                else None
            ),
        )
        act_update.setEnabled(canvas_plant is not None)
        if canvas_plant:
            act_update.setToolTip(
                self.tr("Update stored snapshot from selected canvas plant")
            )
        else:
            act_update.setToolTip(
                self.tr("Select matching plant on canvas to update snapshot")
            )
        menu.addAction(act_update)

        menu.addSeparator()

        # Remove action
        act_remove = bind_action(
            self.tr("Remove from List"), op="remove_plant_list_entry", parent=self,
            triggered=lambda: self._run(
                library_operations.remove_plant_list_entry, list_id=pl.id, entry_id=entry.id
            ),
        )
        menu.addAction(act_remove)

        menu.exec(self._entries_list.mapToGlobal(pos))

    def _on_edit_entry_note(self, entry: PlantListEntry) -> None:
        note, ok = QInputDialog.getText(
            self,
            self.tr("Edit Plant Note"),
            self.tr("Note for {name}:").format(
                name=entry.species.common_name or entry.species.scientific_name
            ),
            text=entry.note,
        )
        if ok:
            self._run(
                library_operations.update_plant_list_entry,
                list_id=self._current_list_id, entry_id=entry.id, note=note,
            )

    def _find_selected_canvas_plant_matching(
        self, target_species_key: str
    ) -> Any | None:
        """Find a selected canvas plant matching target_species_key."""
        if not self._canvas_scene:
            return None
        from open_garden_planner.models.plant_lists import _get_species_key

        for item in self._canvas_scene.selectedItems():
            meta = getattr(item, "metadata", None)
            if not isinstance(meta, dict):
                continue
            species_dict = meta.get("plant_species")
            if isinstance(species_dict, dict):
                sp_key = _get_species_key(species_dict)
                if sp_key == target_species_key:
                    return item
            else:
                item_plant_species = getattr(item, "plant_species", None)
                if item_plant_species:
                    sp_key = _get_species_key(item_plant_species)
                    if sp_key == target_species_key:
                        return item
        return None

    def _on_update_entry_from_plan(
        self, entry: PlantListEntry, canvas_plant: Any
    ) -> None:
        """Update entry's species snapshot from canvas plant."""
        meta = getattr(canvas_plant, "metadata", {})
        species_dict = meta.get("plant_species")
        if isinstance(species_dict, dict):
            new_species = PlantSpeciesData.from_dict(species_dict)
        else:
            name = getattr(canvas_plant, "plant_species", "")
            new_species = PlantSpeciesData(
                scientific_name=name, common_name=name
            )

        self._run(
            library_operations.update_plant_list_entry,
            list_id=self._current_list_id, entry_id=entry.id,
            refresh_species=new_species.to_dict(),
        )
        QMessageBox.information(
            self,
            self.tr("Snapshot Updated"),
            self.tr("Species data updated from selected canvas plant."),
        )

    # ── Canvas selection integration ──────────────────────────────────────────

    def _on_add_selected_from_canvas(self) -> None:
        """Add any currently selected canvas plants to the current list."""
        if not self._canvas_scene:
            return
        selected = self._canvas_scene.selectedItems()
        added_count = 0

        for item in selected:
            meta = getattr(item, "metadata", None)
            species_obj: PlantSpeciesData | None = None
            if isinstance(meta, dict) and isinstance(meta.get("plant_species"), dict):
                with contextlib.suppress(Exception):
                    species_obj = PlantSpeciesData.from_dict(meta["plant_species"])

            if not species_obj:
                name = getattr(item, "plant_species", None)
                if name:
                    from open_garden_planner.services.bundled_species_db import lookup_species
                    rec = lookup_species(name)
                    if rec:
                        species_obj = PlantSpeciesData.from_dict(rec)
                    else:
                        species_obj = PlantSpeciesData(
                            scientific_name=name, common_name=name
                        )

            if species_obj:
                # An entry that is already listed counts as added, as it always did.
                self._run(
                    library_operations.add_plant_list_entry,
                    list_id=self._current_list_id, species_record_data=species_obj.to_dict(),
                )
                added_count += 1

        if added_count == 0:
            QMessageBox.information(
                self,
                self.tr("No Plants Selected"),
                self.tr("Please select one or more plants on the canvas first."),
            )
