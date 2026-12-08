"""ClipboardOperations: one responsibility extracted from CanvasView."""
from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any, cast
from uuid import uuid4

from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QGraphicsItem

from open_garden_planner.core import reference_points as ref

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.canvas_view import CanvasView

_log = logging.getLogger(__name__)


def _is_garden_item(item: Any) -> bool:
    from open_garden_planner.ui.canvas.items import GardenItemMixin

    return isinstance(item, GardenItemMixin)


def _nested_item_ids(records: list[dict[str, Any]]) -> set[str]:
    """Every id that appears as a descendant record, at any depth."""
    result: set[str] = set()
    for record in records:
        for child in record.get("children") or []:
            child_id = child.get("item_id")
            if child_id:
                result.add(str(child_id))
            result.update(_nested_item_ids([child]))
    return result


def _normalized_copy_forest(
    records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """One copy forest in which each source item appears exactly once.

    A selected top-level bed can auto-include a plant that already lives inside
    another selected group. Serializing it as a root as well would give both
    copies the same id and link claim (#1022 review); a record nested at least
    once wins, and the root duplicate is dropped.
    """
    nested = _nested_item_ids(records)
    seen: set[str] = set()

    def clean(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for record in items:
            record_id = record.get("item_id")
            key = str(record_id) if record_id else None
            if key is not None and key in seen:
                continue
            if key is not None:
                seen.add(key)
            copied = dict(record)
            children = copied.get("children")
            if isinstance(children, list):
                copied["children"] = clean(children)
            result.append(copied)
        return result

    roots = [
        record
        for record in records
        if not (record.get("item_id") and str(record["item_id"]) in nested)
    ]
    return clean(roots)


def _new_item_ids(records: list[dict[str, Any]]) -> dict[str, str]:
    """Allocate IDs throughout a forest before resolving any copied links."""
    result: dict[str, str] = {}
    for record in records:
        if record.get("object_type") == "ROOF_RIDGE":
            continue
        if item_id := record.get("item_id"):
            result[item_id] = str(uuid4())
        result.update(_new_item_ids(record.get("children", [])))
    return result


def _strip_item_ids(
    data: dict[str, Any], new_ids: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Replace copied identities recursively or let the loader mint them.

    The same applies to the derived-sibling links: a copied HOUSE must not name
    the source's ``ROOF_RIDGE`` (nor may a copied ridge name the source house),
    or the copy would re-target the original's ridge on the next move and save
    a foreign id. A fresh ridge is built for the copy after deserialization
    (``_with_house_ridges``).
    """
    copy_d = data.copy()
    old_id = copy_d.pop("item_id", None)
    # A background image's own id (#833) is an identity too: a copy keeps the loader's
    # fresh one, or ``resolve_image`` finds the original first (#1188).
    copy_d.pop("image_id", None)
    if new_ids and old_id in new_ids:
        copy_d["item_id"] = new_ids[old_id]
    metadata = copy_d.get("metadata")
    if isinstance(metadata, dict):
        metadata = dict(metadata)
        metadata.pop("ridge_item_id", None)
        metadata.pop("owner_polygon_id", None)
        if ref.is_reference_point(metadata):
            parent = ref.parent_id(metadata)
            replacement = new_ids.get(str(parent)) if new_ids and parent is not None else None
            if replacement is None:
                metadata.pop(ref.PARENT_ID, None)
                metadata.pop(ref.ON_CONTOUR, None)
            else:
                metadata[ref.PARENT_ID] = replacement
        if metadata:
            copy_d["metadata"] = metadata
        else:
            copy_d.pop("metadata", None)
    if "children" in copy_d:
        copy_d["children"] = [
            _strip_item_ids(child, new_ids)
            for child in copy_d["children"]
            # A ridge nested in a copied group is replaced by the fresh ridge
            # built for its HOUSE; keeping it would draw two ridge lines.
            if child.get("object_type") != "ROOF_RIDGE"
        ]
    # Bed links are identities too: remap them against the same map, and drop
    # any endpoint that was not copied. Leaving them untouched made a copied
    # bed point at the source plant (and vice versa) (#1022 review).
    old_parent = copy_d.pop("parent_bed_id", None)
    if old_parent is not None and new_ids:
        replacement = new_ids.get(str(old_parent))
        if replacement is not None:
            copy_d["parent_bed_id"] = replacement
    old_children = copy_d.pop("child_item_ids", None)
    if isinstance(old_children, list) and new_ids:
        remapped = [
            new_ids[str(child_id)]
            for child_id in old_children
            if str(child_id) in new_ids
        ]
        if remapped:
            copy_d["child_item_ids"] = remapped
    return copy_d


def _with_house_ridges(items: list[QGraphicsItem]) -> list[QGraphicsItem]:
    """Give every copied ridge-bearing building its OWN linked ridge, before the
    create command (#712, #768).

    Copying a plan object means copying what makes it that object. The ridge is
    a free top-level sibling (ADR-046), so it is appended beside the copies and
    created in the same ``CreateItemsCommand`` (one undo step). A building nested
    in a copied group gets its ridge at the top level too, exactly as drawing
    one does; ``build_linked_ridge`` maps through the child's parent transform.
    """
    from open_garden_planner.core.object_types import is_ridge_bearing_type
    from open_garden_planner.ui.canvas.roof_ridge_link import build_linked_ridge

    def houses_of(item: QGraphicsItem) -> Iterator[QGraphicsItem]:
        if is_ridge_bearing_type(getattr(item, "object_type", None)):
            yield item
        for child in item.childItems():
            yield from houses_of(child)

    # A copied ridge whose owner was stripped is an orphan; the fresh ridge
    # built below replaces it. (Selecting a house and its ridge together used
    # to paste both, leaving one unowned line behind.)
    result = [
        item
        for item in items
        if not (
            getattr(getattr(item, "object_type", None), "name", "") == "ROOF_RIDGE"
            and not getattr(item, "metadata", {}).get("owner_polygon_id")
        )
    ]
    for item in list(result):
        for house in houses_of(item):
            ridge = build_linked_ridge(house, getattr(house, "layer_id", None))
            if ridge is not None:
                result.append(ridge)
    return result


def _offset_item_dict(data: dict[str, Any], dx: float, dy: float) -> dict[str, Any]:
    """Apply an offset (dx, dy) to all supported geometry coordinates in an item dict."""
    copy_d = data.copy()
    if "position" in copy_d and isinstance(copy_d["position"], dict):
        pos_copy = dict(copy_d["position"])
        if "x" in pos_copy:
            pos_copy["x"] += dx
        if "y" in pos_copy:
            pos_copy["y"] += dy
        copy_d["position"] = pos_copy
    if "x" in copy_d:
        copy_d["x"] += dx
    if "y" in copy_d:
        copy_d["y"] += dy
    if "center_x" in copy_d:
        copy_d["center_x"] += dx
    if "center_y" in copy_d:
        copy_d["center_y"] += dy
    if "target_x" in copy_d:
        copy_d["target_x"] += dx
    if "target_y" in copy_d:
        copy_d["target_y"] += dy
    if "through_x" in copy_d:
        copy_d["through_x"] += dx
    if "through_y" in copy_d:
        copy_d["through_y"] += dy
    if "x1" in copy_d:
        copy_d["x1"] += dx
    if "y1" in copy_d:
        copy_d["y1"] += dy
    if "x2" in copy_d:
        copy_d["x2"] += dx
    if "y2" in copy_d:
        copy_d["y2"] += dy
    if "points" in copy_d:
        copy_d["points"] = [
            {"x": p["x"] + dx, "y": p["y"] + dy}
            for p in copy_d["points"]
        ]
    for key in ("anchors", "handles_in", "handles_out"):
        if key in copy_d:
            copy_d[key] = [
                {"x": p["x"] + dx, "y": p["y"] + dy}
                for p in copy_d[key]
            ]
    return copy_d


class ClipboardOperations:
    """Uses the original host for state, translation context and command ownership."""

    def __init__(self, host: CanvasView) -> None:
        self._host = host

    def copy_selected(self) -> None:
        """Copy selected items to clipboard (auto-includes plant-parent children)."""
        host = self._host
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.editing import copy_items

        selected = list(cast("CanvasScene", host.scene()).selectedItems())
        if not selected:
            return
        try:
            outcome = copy_items(host.operation_context, selected)
        except OperationRefused:
            return  # nothing copyable: the clipboard keeps what it held
        host.set_status_message(
            QCoreApplication.translate("CanvasView", "Copied {count} item(s)").format(
                count=outcome.stored
            )
        )

    def cut_selected(self) -> None:
        """Cut selected items (copy then delete, ONE undo step)."""
        host = self._host
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.canvas.items.group_item import top_level_selection
        from open_garden_planner.ui.operations.editing import cut_items

        selected = top_level_selection(list(cast("CanvasScene", host.scene()).selectedItems()))
        if not selected:
            return
        # The "Delete Bed" question first: a cancelled cut copies nothing.
        delete_plants = host._ask_delete_contained_plants(selected)
        if delete_plants is None:
            return
        try:
            outcome = cut_items(
                host.operation_context,
                selected,
                delete_contained_plants=delete_plants,
                note_commands=host._journal_note_commands,
            )
        except OperationRefused as refused:
            if refused.code == "contains_locked":
                from open_garden_planner.core.tools.refusal_messages import message_for

                host.set_status_message(
                    message_for(host.delete_refusal_messages(), refused)
                )
            return
        host.set_status_message(
            QCoreApplication.translate("CanvasView", "Cut {count} item(s)").format(
                count=outcome.stored
            )
        )

    def paste(self) -> None:
        """Paste items from clipboard."""
        host = self._host
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.editing import paste_clipboard

        scene = cast("CanvasScene", host.scene())
        if not host._clipboard:
            host.set_status_message(QCoreApplication.translate("CanvasView", "Nothing to paste"))
            return
        try:
            outcome = paste_clipboard(host.operation_context, host._paste_offset, host._paste_offset)
        except OperationRefused as refused:
            from open_garden_planner.core.tools.refusal_messages import message_for

            # A refusal leaves the plan AND the selection as they were (#1174 review P1).
            host.set_status_message(message_for(host.paste_refusal_messages(), refused))
            return
        for item in scene.selectedItems():
            item.setSelected(False)
        for item in outcome.items:
            item.setSelected(True)
        host.set_status_message(
            QCoreApplication.translate("CanvasView", "Pasted {count} item(s)").format(
                count=len(outcome.items)
            )
        )

    def duplicate_selected(self) -> None:
        """Duplicate selected items (copy and paste in one action)."""
        host = self._host
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.ui.operations.editing import duplicate_items

        scene = cast("CanvasScene", host.scene())
        selected = list(scene.selectedItems())
        if not selected:
            host.set_status_message(QCoreApplication.translate("CanvasView", "Nothing to duplicate"))
            return
        try:
            outcome = duplicate_items(
                host.operation_context, selected, host._paste_offset, host._paste_offset
            )
        except OperationRefused as refused:
            if refused.code != "nothing_copyable":
                host.set_status_message(
                    QCoreApplication.translate("CanvasView", "Nothing to duplicate")
                )
            return
        for item in scene.selectedItems():
            item.setSelected(False)
        for item in outcome.items:
            item.setSelected(True)
        host.set_status_message(
            QCoreApplication.translate("CanvasView", "Duplicated {count} item(s)").format(
                count=len(outcome.items)
            )
        )

    def _run_array(self, make_outcome: Any, source: QGraphicsItem) -> Any:
        """Run an array body, then select the original and its copies.

        A refusal changes nothing and says why in the status bar, one text per code of
        ``editing.ARRAY_CODES`` (:func:`array_refusal_messages`).
        """
        from open_garden_planner.core.operations import OperationRefused
        from open_garden_planner.core.tools.refusal_messages import message_for

        try:
            outcome = make_outcome()
        except OperationRefused as refused:
            _log.info("Array refused: %s", refused)
            self._host.set_status_message(message_for(array_refusal_messages(), refused))
            return None
        scene = cast("CanvasScene", self._host.scene())
        scene.clearSelection()
        source.setSelected(True)
        for item in outcome.items:
            item.setSelected(True)
        return outcome

    def create_linear_array(self) -> None:
        """Create a linear array from the single selected item."""
        host = self._host
        selected = cast("CanvasScene", host.scene()).selectedItems()
        if len(selected) != 1:
            host.set_status_message(
                QCoreApplication.translate("CanvasView", "Select exactly one item to create a linear array")
            )
            return

        from PyQt6.QtWidgets import QDialog

        from open_garden_planner.ui.dialogs.linear_array_dialog import LinearArrayDialog
        from open_garden_planner.ui.operations.editing import linear_array_items

        dlg = LinearArrayDialog(host)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        source = selected[0]
        # The dialog's checkbox only means something for an item that can carry constraints.
        constraints = dlg.create_constraints and _is_garden_item(source)
        outcome = self._run_array(
            lambda: linear_array_items(
                host.operation_context,
                source,
                count=dlg.count,
                spacing_cm=dlg.spacing_cm,
                angle_deg=dlg.angle_deg,
                create_constraints=constraints,
            ),
            source,
        )
        if outcome is not None:
            host.set_status_message(
                QCoreApplication.translate("CanvasView", "Created linear array of {count} items").format(
                    count=dlg.count
                )
            )

    def create_grid_array(self) -> None:
        """Create a rectangular grid array from the single selected item."""
        host = self._host
        selected = cast("CanvasScene", host.scene()).selectedItems()
        if len(selected) != 1:
            host.set_status_message(
                QCoreApplication.translate("CanvasView", "Select exactly one item to create a grid array")
            )
            return

        from PyQt6.QtWidgets import QDialog

        from open_garden_planner.ui.dialogs.grid_array_dialog import GridArrayDialog
        from open_garden_planner.ui.operations.editing import grid_array_items

        dlg = GridArrayDialog(host)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        source = selected[0]
        constraints = dlg.create_constraints and _is_garden_item(source)
        outcome = self._run_array(
            lambda: grid_array_items(
                host.operation_context,
                source,
                rows=dlg.rows,
                cols=dlg.cols,
                row_spacing_cm=dlg.row_spacing_cm,
                col_spacing_cm=dlg.col_spacing_cm,
                create_constraints=constraints,
            ),
            source,
        )
        if outcome is not None:
            host.set_status_message(
                QCoreApplication.translate(
                    "CanvasView", "Created grid array of {count} items ({rows}×{cols})"
                ).format(count=dlg.rows * dlg.cols, rows=dlg.rows, cols=dlg.cols)
            )

    def create_circular_array(self) -> None:
        """Create a circular array from the single selected item."""
        host = self._host
        selected = cast("CanvasScene", host.scene()).selectedItems()
        if len(selected) != 1:
            host.set_status_message(
                QCoreApplication.translate("CanvasView", "Select exactly one item to create a circular array")
            )
            return

        from PyQt6.QtWidgets import QDialog

        from open_garden_planner.ui.dialogs.circular_array_dialog import (
            CircularArrayDialog,
        )
        from open_garden_planner.ui.operations.editing import circular_array_items

        dlg = CircularArrayDialog(host)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        source = selected[0]
        outcome = self._run_array(
            lambda: circular_array_items(
                host.operation_context,
                source,
                count=dlg.count,
                radius_cm=dlg.radius_cm,
                start_angle_deg=dlg.start_angle_deg,
                sweep_angle_deg=dlg.sweep_angle_deg,
            ),
            source,
        )
        if outcome is not None:
            host.set_status_message(
                QCoreApplication.translate("CanvasView", "Created circular array of {count} items").format(
                    count=dlg.count
                )
            )

    def create_array_along_path(self) -> None:
        """Create copies of an item distributed along a polyline path."""
        host = self._host
        from PyQt6.QtWidgets import QDialog

        from open_garden_planner.ui.canvas.items.polyline_item import PolylineItem
        from open_garden_planner.ui.dialogs.array_along_path_dialog import (
            ArrayAlongPathDialog,
        )
        from open_garden_planner.ui.operations.editing import path_array_items

        selected = cast("CanvasScene", host.scene()).selectedItems()
        if len(selected) != 2:
            host.set_status_message(
                QCoreApplication.translate("CanvasView", "Select one item and one polyline path for array along path")
            )
            return

        # Identify the path and the source item
        path_item = None
        source_item = None
        for item in selected:
            if isinstance(item, PolylineItem):
                path_item = item
            else:
                source_item = item

        if path_item is None or source_item is None:
            host.set_status_message(
                QCoreApplication.translate("CanvasView", "Select one item and one polyline path for array along path")
            )
            return

        dlg = ArrayAlongPathDialog(host)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        source, path = source_item, path_item
        outcome = self._run_array(
            lambda: path_array_items(
                host.operation_context,
                source,
                path,
                count=None if dlg.use_spacing_mode else dlg.count,
                spacing_cm=dlg.spacing_cm if dlg.use_spacing_mode else None,
                start_offset_pct=dlg.start_offset_pct,
                end_offset_pct=dlg.end_offset_pct,
                follow_tangent=dlg.follow_tangent,
            ),
            source,
        )
        if outcome is not None:
            host.set_status_message(
                QCoreApplication.translate("CanvasView", "Created array of {count} items along path").format(
                    count=len(outcome.items) + 1
                )
            )


    def _serialize_item(self, item: QGraphicsItem) -> dict[str, Any] | None:
        """Serialize a single graphics item.

        Delegates to ProjectManager._serialize_item (AUD-002, TD-018).
        """
        from open_garden_planner.core.project import ProjectManager

        return ProjectManager._serialize_item(item)


    def _restore_layer_id(self, item: QGraphicsItem, obj: dict[str, Any]) -> None:
        """Apply a clipboard dict's ``layer_id`` (if any) onto *item*.

        The one rule lives in ``ui.operations.editing.restore_layer_id``.
        """
        from open_garden_planner.ui.operations.editing import restore_layer_id

        restore_layer_id(cast("CanvasScene", self._host.scene()), item, obj)


    def _serialize_item_core(self, item: QGraphicsItem) -> dict[str, Any] | None:
        """Core serialization delegating to ProjectManager._serialize_item_core."""
        from open_garden_planner.core.project import ProjectManager

        return ProjectManager._serialize_item_core(item)


    def _remap_guild_copy(self, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        host = self._host
        from open_garden_planner.ui.guild_copy import copy_guild_records

        return copy_guild_records(cast("CanvasScene", host.scene()), records)


    def _deserialize_item(self, obj: dict[str, Any]) -> QGraphicsItem | None:
        """Deserialize a single object to a graphics item.

        Delegates to ProjectManager._deserialize_item (AUD-002, TD-018).
        """
        from open_garden_planner.core.project import ProjectManager

        return ProjectManager._deserialize_item(obj)


def array_refusal_messages() -> dict[str, str]:
    """The status text for every code of ``editing.ARRAY_CODES``."""
    from open_garden_planner.core import array_layout
    from open_garden_planner.core.tools.refusal_messages import common_messages

    cannot_repeat = QCoreApplication.translate("CanvasView", "This object cannot be repeated in an array")
    return {
        **common_messages(),
        "out_of_range": QCoreApplication.translate("CanvasView", "An array value is out of range"),
        "not_copyable": cannot_repeat,
        "nothing_created": QCoreApplication.translate("CanvasView", "No copies could be made"),
        "not_constrainable": QCoreApplication.translate("CanvasView", "This object cannot carry distance constraints"),
        "single_cell": QCoreApplication.translate("CanvasView", "A 1 by 1 grid has no copies"),
        "count_or_spacing": QCoreApplication.translate("CanvasView", "Give either a count or a spacing"),
        "offsets_overlap": QCoreApplication.translate("CanvasView",
            "The start and end offsets together must stay below 100 %"
        ),
        "path_not_polyline": QCoreApplication.translate("CanvasView", "The path must be a polyline"),
        "path_is_item": QCoreApplication.translate("CanvasView", "The path cannot be its own copy"),
        "path_has_no_length": QCoreApplication.translate("CanvasView", "The path has no length"),
        "too_many_copies": QCoreApplication.translate("CanvasView",
            "That spacing would place more than {limit} copies; use a larger spacing"
        ).format(limit=array_layout.PATH_MAX_COPIES),
        "clamped_constraints": QCoreApplication.translate("CanvasView",
            "A copy would lie past the canvas edge, so its constraint could not hold; "
            "turn off constraints or use a smaller spacing"
        ),
    }
