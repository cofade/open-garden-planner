"""Find & Replace panel — floating tool window for searching and bulk-editing canvas items."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_view import CanvasView

from open_garden_planner.core import item_search
from open_garden_planner.ui.canvas.select_by_id import (
    click_target,
    is_selectable,
    item_with_id,
    replace_selection,
    select_by_ids,
)
from open_garden_planner.ui.operations.binding import bind_signal


class FindReplacePanel(QWidget):
    """Floating panel for finding canvas items by name/type/layer/species and bulk-editing them."""

    def __init__(self, canvas_view: CanvasView, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self._canvas_view = canvas_view
        self._matched_items: list = []
        self._selection_id = ""
        self._selection_timer = QTimer(self)
        self._selection_timer.setSingleShot(True)
        self._selection_timer.timeout.connect(self._select_result)
        self._setup_ui()
        self._canvas_view._canvas_scene.document_replaced.connect(self._clear_results)
        self.setVisible(False)
        self.setWindowTitle(self.tr("Find & Replace"))
        self.resize(320, 420)

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.setContentsMargins(8, 8, 8, 8)

        # --- Search criteria ---
        layout.addWidget(QLabel(self.tr("Name contains:")))
        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText(self.tr("(any)"))
        layout.addWidget(self._name_edit)

        layout.addWidget(QLabel(self.tr("Type:")))
        self._type_combo = QComboBox()
        layout.addWidget(self._type_combo)

        layout.addWidget(QLabel(self.tr("Layer:")))
        self._layer_combo = QComboBox()
        layout.addWidget(self._layer_combo)

        layout.addWidget(QLabel(self.tr("Species contains:")))
        self._species_edit = QLineEdit()
        self._species_edit.setPlaceholderText(self.tr("(any)"))
        layout.addWidget(self._species_edit)

        btn_row = QHBoxLayout()
        self._search_btn = QPushButton(self.tr("Search"))
        bind_signal(
            self._search_btn.clicked,
            self._on_search,
            view_only="Searches and highlights the matches; it changes nothing in the plan "
            "(find_objects is the agent's read).",
        )
        btn_row.addWidget(self._search_btn)
        self._select_all_btn = QPushButton(self.tr("Select All Matching"))
        bind_signal(
            self._select_all_btn.clicked,
            self._on_select_all,
            view_only="Runs the same search and selects the matches; the plan is not changed.",
        )
        btn_row.addWidget(self._select_all_btn)
        layout.addLayout(btn_row)

        # --- Results ---
        self._results_list = QListWidget()
        self._results_list.setMaximumHeight(160)
        self._results_list.itemClicked.connect(self._on_result_clicked)
        layout.addWidget(self._results_list)

        # --- Bulk actions ---
        layer_row = QHBoxLayout()
        layer_row.addWidget(QLabel(self.tr("Bulk change layer:")))
        self._target_layer_combo = QComboBox()
        layer_row.addWidget(self._target_layer_combo, 1)
        apply_layer_btn = QPushButton(self.tr("Apply"))
        bind_signal(apply_layer_btn.clicked, self._on_apply_layer, op="set_objects_layer")
        layer_row.addWidget(apply_layer_btn)
        layout.addLayout(layer_row)

        species_row = QHBoxLayout()
        species_row.addWidget(QLabel(self.tr("Replace species:")))
        self._replace_species_edit = QLineEdit()
        species_row.addWidget(self._replace_species_edit, 1)
        apply_species_btn = QPushButton(self.tr("Apply"))
        bind_signal(apply_species_btn.clicked, self._on_replace_species, op="replace_species")
        species_row.addWidget(apply_species_btn)
        layout.addLayout(species_row)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def refresh_combos(self) -> None:
        """Repopulate type and layer combos from the current scene."""
        scene = self._canvas_view.scene()
        if scene is None:
            return

        # Collect unique type display names from scene items
        from open_garden_planner.ui.canvas.items.garden_item import GardenItemMixin

        type_names: list[str] = []
        for item in scene.items():
            if isinstance(item, GardenItemMixin):
                ot = getattr(item, "object_type", None)
                if ot is not None:
                    name = getattr(ot, "name", str(ot))
                    if name not in type_names:
                        type_names.append(name)
        type_names.sort()

        current_type = self._type_combo.currentText()
        self._type_combo.blockSignals(True)
        self._type_combo.clear()
        self._type_combo.addItem(self.tr("All Types"), userData=None)
        for name in type_names:
            self._type_combo.addItem(name, userData=name)
        idx = self._type_combo.findText(current_type)
        if idx >= 0:
            self._type_combo.setCurrentIndex(idx)
        self._type_combo.blockSignals(False)

        # Layers
        layers = getattr(scene, "layers", None)
        layers_list = layers() if callable(layers) else (layers or [])

        current_layer = self._layer_combo.currentText()
        current_target = self._target_layer_combo.currentText()
        for combo in (self._layer_combo, self._target_layer_combo):
            combo.blockSignals(True)
            combo.clear()
        self._layer_combo.addItem(self.tr("All Layers"), userData=None)
        for layer in layers_list:
            self._layer_combo.addItem(layer.name, userData=layer.id)
            self._target_layer_combo.addItem(layer.name, userData=layer.id)
        idx = self._layer_combo.findText(current_layer)
        if idx >= 0:
            self._layer_combo.setCurrentIndex(idx)
        idx = self._target_layer_combo.findText(current_target)
        if idx >= 0:
            self._target_layer_combo.setCurrentIndex(idx)
        for combo in (self._layer_combo, self._target_layer_combo):
            combo.blockSignals(False)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _search(self) -> list:
        """Return all GardenItemMixin items matching the current criteria."""
        scene = self._canvas_view.scene()
        if scene is None:
            return []

        from open_garden_planner.ui.canvas.items.garden_item import GardenItemMixin

        name_filter = self._name_edit.text()
        type_filter = self._type_combo.currentData()
        layer_filter = self._layer_combo.currentData()
        species_filter = self._species_edit.text()

        results = []
        for item in scene.items():
            if not isinstance(item, GardenItemMixin):
                continue
            if not getattr(scene, "is_present", lambda _item: True)(item):
                continue
            ot = getattr(item, "object_type", None)
            ot_name = getattr(ot, "name", str(ot)) if ot is not None else ""
            # The matching rules are core/item_search.py's, shared with find_objects.
            if not (
                item_search.name_matches(getattr(item, "name", None), name_filter)
                and item_search.type_matches(ot_name, type_filter)
                and (layer_filter is None or getattr(item, "layer_id", None) == layer_filter)
                and item_search.species_matches(getattr(item, "metadata", None), species_filter)
            ):
                continue
            results.append(item)
        return results

    def _highlight(self, items: list) -> None:
        scene = self._canvas_view.scene()
        if scene is None:
            return
        targets = {id(target): target for item in items for target in (click_target(item),)
                   if is_selectable(target)}
        replace_selection(scene, list(targets.values()))

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    def _on_search(self) -> None:
        self._matched_items = self._search()
        self._results_list.clear()
        for item in self._matched_items:
            item_name = getattr(item, "name", None) or self.tr("(unnamed)")
            ot = getattr(item, "object_type", None)
            type_str = getattr(ot, "name", str(ot)) if ot is not None else "?"
            list_item = QListWidgetItem(f"{item_name}  [{type_str}]")
            # Stable UUIDs survive wrapper churn; a live item in QVariant can
            # dereference a deleted C++ pointer before Python can validate it.
            list_item.setData(Qt.ItemDataRole.UserRole, item.item_id_str)
            self._results_list.addItem(list_item)
        self._highlight(self._matched_items)

    def _on_select_all(self) -> None:
        self._on_search()

    def _on_result_clicked(self, list_item: QListWidgetItem) -> None:
        self._selection_id = str(list_item.data(Qt.ItemDataRole.UserRole) or "")
        self._selection_timer.start(0)

    def _select_result(self) -> None:
        scene = self._canvas_view.scene()
        if scene is None:
            return
        item = item_with_id(scene, self._selection_id)
        if item is None or not getattr(scene, "is_present", lambda _item: True)(item):
            return
        select_by_ids(scene, [self._selection_id])
        self._canvas_view.ensureVisible(item)

    def _clear_results(self) -> None:
        self._selection_timer.stop()
        self._selection_id = ""
        self._matched_items.clear()
        self._results_list.clear()

    def layer_refusal_messages(self) -> dict[str, str]:
        """The status text Apply's ``set_objects_layer`` shows for each refusal code
        (``layers.SET_OBJECTS_LAYER_CODES``; ``unchanged`` is never shown)."""
        from open_garden_planner.core.tools.refusal_messages import common_messages

        gone = self.tr("An object or the layer is no longer in the plan")
        return {
            **common_messages(),
            "invalid_layer_id": gone,
            "unknown_layer": gone,
            "not_a_list": gone,
            "empty_list": gone,
            "repeated_id": gone,
            "duplicate_uuid": gone,
            "unchanged": self.tr("The matching objects are already on that layer"),
        }

    def _on_apply_layer(self) -> None:
        """Move the matches to the chosen layer as ONE undo step: ``set_objects_layer``,
        the operation the agent's tool runs (#826 group B).

        As the panel always did, the target may be a locked layer and a journal pin moves
        with the rest (the GUI-only ``onto_locked`` and ``allow_journal_pin``). A match
        inside a group or on a locked layer is left alone, as the operation refuses it
        and as Replace species skips it, and the status bar says how many were skipped.
        Matches already on the target go along: the operation leaves them as they are and
        the undo label counts every match; when all are there, nothing happens.
        """
        target_layer_id = self._target_layer_combo.currentData()
        if target_layer_id is None or not self._matched_items:
            return
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.ui.canvas.items.group_item import GroupItem
        from open_garden_planner.ui.operations.layers import set_objects_layer
        from open_garden_planner.ui.operations.resolve import item_is_locked

        view = self._canvas_view
        if view.scene() is None:
            return
        ctx = view.operation_context
        candidates = [i for i in self._eligible_matches() if hasattr(i, "layer_id")]
        if not candidates:
            return
        members = [i for i in candidates if isinstance(i.parentItem(), GroupItem)]
        locked = [i for i in candidates if i not in members and item_is_locked(ctx, i)]
        items = [i for i in candidates if i not in members and i not in locked]
        if not items:
            view.set_status_message(
                self.tr(
                    "No matching object can change layer (skipped {members} inside groups "
                    "and {locked} on locked layers)"
                ).format(members=len(members), locked=len(locked))
            )
            return
        try:
            result = set_objects_layer(
                ctx,
                item_ids=[str(i.item_id) for i in items],
                layer_id=str(target_layer_id),
                onto_locked=True,
                allow_journal_pin=True,
            )
        except OperationRefused as refused:
            if refused.code != "unchanged":
                view.set_status_message(message_for(self.layer_refusal_messages(), refused))
            return
        if members or locked:
            view.set_status_message(
                self.tr(
                    "Moved {count} object(s) to the layer (skipped {members} inside groups "
                    "and {locked} on locked layers)"
                ).format(
                    count=len(result["changed_item_ids"]), members=len(members),
                    locked=len(locked),
                )
            )

    def _on_replace_species(self) -> None:
        """Give every matching plant that has a species the one typed here, as ONE undo step.

        The assignment is the shared ``replace_species_items`` body (the one ``set_species``
        and the agent's ``replace_species`` use): it changes the species data, the plant's
        picture and its footprint, marks the plan as changed and undoes with one Ctrl+Z.
        The name must be a species of the bundled database.
        """
        new_species = self._replace_species_edit.text().strip()
        if not new_species or not self._matched_items:
            return
        from open_garden_planner.core.object_types import is_plant_type
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.editing import (
            lookup_bundled_species,
            replace_species_items,
        )
        from open_garden_planner.ui.operations.resolve import item_is_locked

        view = self._canvas_view
        ctx = view.operation_context
        graph = ctx.scene.constraint_graph
        # Plants that have a species, loose in the plan (not a group member). The ones
        # with a constraint (a species change resizes the footprint) or on a locked layer
        # are left alone, as the agent's replace_species refuses them, and counted.
        candidates = [
            item
            for item in self._eligible_matches()
            if is_plant_type(getattr(item, "object_type", None))
            and isinstance(getattr(item, "metadata", None), dict)
            and item.metadata.get("plant_species") is not None
            and item.parentItem() is None
        ]
        locked = [item for item in candidates if item_is_locked(ctx, item)]
        constrained = [
            item for item in candidates
            if item not in locked and graph.get_item_constraints(item.item_id)
        ]
        plants = [item for item in candidates if item not in locked and item not in constrained]
        if not plants:
            view.set_status_message(self.tr("No matching plant can take a new species"))
            return
        try:
            record = lookup_bundled_species(new_species)
        except OperationRefused:
            # Only the bundled database is searched here (ADR-084 addendum of #832): a
            # species found online in the plant search dialog is not offered.
            view.set_status_message(
                self.tr(
                    "No species named \"{name}\" in the bundled plant database (online "
                    "species are not searched here)"
                ).format(name=new_species)
            )
            return
        try:
            outcome = replace_species_items(ctx, plants, record, apply_database_size=False)
        except OperationRefused:
            view.set_status_message(self.tr("The matching plants already have that species"))
            return
        if not (locked or constrained):
            view.set_status_message(
                self.tr("Replaced the species of {count} plant(s)").format(
                    count=len(outcome.changed)
                )
            )
            return
        view.set_status_message(
            self.tr(
                "Replaced the species of {count} plant(s) (skipped {constrained} with "
                "constraints and {locked} on locked layers)"
            ).format(count=len(outcome.changed), constrained=len(constrained), locked=len(locked))
        )

    def _eligible_matches(self) -> list[Any]:
        """Revalidate date presence; matched wrappers keep these temporary ids
        unique until the live-membership check. Rows themselves use UUIDs."""
        scene = self._canvas_view.scene()
        if scene is None:
            return []
        current = {id(item) for item in scene.items()}
        present = getattr(scene, "is_present", lambda _item: True)
        return [item for item in self._matched_items if id(item) in current and present(item)]
