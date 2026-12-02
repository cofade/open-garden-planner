"""Placement and editing of reference points (#666, ADR-080).

One dialog serves both gestures: a click on the canvas (create) and a
double-click on the point (edit). Every write is one undoable command, made by the
operations an agent's tools run (``create_reference_point``, ``edit_reference_point``,
#826), and the object itself is still the ordinary circle record plus additive
metadata. The dialog-free half lives in ``reference_point_model``; ``PointProperties``
and ``point_edit_command`` are re-exported here for their callers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

from PyQt6.QtCore import QCoreApplication, QPointF
from PyQt6.QtGui import QColor, QStandardItemModel
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMenu,
)

from open_garden_planner.core import reference_points as ref
from open_garden_planner.core.i18n import format_trimmed
from open_garden_planner.core.object_types import get_translated_display_name
from open_garden_planner.ui.canvas.items.reference_point_item import (
    ReferencePointItem,
    nearest_contour_position,
)
from open_garden_planner.ui.dialogs.properties_dialog import ColorButton
from open_garden_planner.ui.operations.binding import bind_action, bind_signal
from open_garden_planner.ui.reference_point_model import (
    PointProperties,
    contour_parents,
    has_geometric_constraint,
    usable_layer,
)
from open_garden_planner.ui.reference_point_model import (
    point_edit_command as point_edit_command,  # re-exported for its callers
)

if TYPE_CHECKING:
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
    from open_garden_planner.ui.canvas.canvas_view import CanvasView


def parent_name(item: Any) -> str:
    """A stable, readable label for the attachment combo."""
    kind = getattr(item, "object_type", None)
    label = getattr(item, "name", "") or (get_translated_display_name(kind) if kind else "")
    return f"{label} [{str(item.item_id)[:8]}]"


def reference_status(item: ReferencePointItem) -> str:
    """The one-line state shown in the status bar and the tooltip."""
    parent_uuid = ref.parent_id(item.metadata)
    if parent_uuid is None:
        return QCoreApplication.translate("ReferencePoints", "Independent point")
    parent = item.binding_parent
    if parent is None:
        # A deleted parent leaves the datum where it is; it reads as
        # independent until its next edit clears the dangling key.
        return QCoreApplication.translate("ReferencePoints", "Independent point")
    name = parent_name(parent)
    if ref.on_contour(item.metadata):
        return QCoreApplication.translate("ReferencePoints", "On outline of: {name}").format(name=name)
    return QCoreApplication.translate("ReferencePoints", "Attached to: {name}").format(name=name)


def reference_summary(item: ReferencePointItem) -> str:
    mode = ref.size_mode(item.metadata)
    unit = QCoreApplication.translate("ReferencePoints", "px") if mode == ref.SIZE_MODE_SCREEN else QCoreApplication.translate("ReferencePoints", "cm")
    return QCoreApplication.translate("ReferencePoints", "{name}\n{status}\nSymbol: {size} {unit}; stroke: {width} px").format(
        name=item.name,
        status=reference_status(item),
        size=format_trimmed(ref.size_value(item.metadata)),
        unit=unit,
        width=format_trimmed(ref.stroke_width(item.metadata)),
    )


def _nearest_parent(
    view: CanvasView, position: QPointF, candidates: list[Any]
) -> tuple[UUID | None, bool]:
    """The contour within eight screen pixels of *position*, if any."""
    threshold = 8.0 / max(view._zoom_factor, 0.01)
    best: tuple[UUID | None, float] | None = None
    for candidate in candidates:
        projection = nearest_contour_position(candidate, position)
        if projection is None or projection[1] > threshold:
            continue
        if best is None or projection[1] < best[1]:
            best = (candidate.item_id, projection[1])
    return (best[0], True) if best is not None else (None, False)


def attachment_constraint_message() -> str:
    return QCoreApplication.translate(
        "ReferencePoints",
        "A reference point can be attached to a parent or used in a geometric constraint.",
    )


def point_dialog(
    view: CanvasView,
    item: ReferencePointItem | None = None,
    position: QPointF | None = None,
) -> PointProperties | None:
    """Ask for a point's name, binding and look; ``None`` on Cancel."""
    dialog = QDialog(view)
    dialog.setWindowTitle(QCoreApplication.translate("ReferencePoints", "Reference point"))
    form = QFormLayout(dialog)
    options = PointProperties.from_item(item) if item is not None else PointProperties("")

    name_edit = QLineEdit(item.name if item is not None else "", dialog)
    form.addRow(QCoreApplication.translate("ReferencePoints", "Name"), name_edit)

    candidates = contour_parents(view._canvas_scene, item)
    if item is not None:
        current_parent = item.binding_parent
        if current_parent is not None and current_parent not in candidates:
            # A parent inside a group is still a valid binding; keep it in the
            # combo so editing the point cannot silently detach it.
            candidates.append(current_parent)
            candidates.sort(
                key=lambda candidate: (
                    getattr(candidate, "name", ""),
                    str(getattr(candidate, "item_id", "")),
                )
            )
    parents = QComboBox(dialog)
    parents.setObjectName("reference_point_parent")
    parents.addItem(QCoreApplication.translate("ReferencePoints", "Independent point"), None)
    for candidate in candidates:
        parents.addItem(parent_name(candidate), candidate.item_id)

    parent_id = options.parent_id
    contour_hint = False
    if item is None and position is not None:
        parent_id, contour_hint = _nearest_parent(view, position, candidates)
    index = parents.findData(parent_id)
    parents.setCurrentIndex(max(0, index))
    form.addRow(QCoreApplication.translate("ReferencePoints", "Attached to"), parents)

    contour = QCheckBox(QCoreApplication.translate("ReferencePoints", "Keep on the parent outline"), dialog)
    contour.setObjectName("reference_point_on_contour")
    contour.setChecked(options.on_contour or contour_hint)
    form.addRow(contour)

    sizing = QComboBox(dialog)
    sizing.setObjectName("reference_point_sizing")
    sizing.addItem(QCoreApplication.translate("ReferencePoints", "Fixed in plan (scales with zoom)"), ref.SIZE_MODE_PLAN)
    sizing.addItem(QCoreApplication.translate("ReferencePoints", "Constant on screen"), ref.SIZE_MODE_SCREEN)
    sizing.setCurrentIndex(
        0 if options.size_mode == ref.SIZE_MODE_PLAN else 1
    )
    form.addRow(QCoreApplication.translate("ReferencePoints", "Size mode"), sizing)

    size = QDoubleSpinBox(dialog)
    size.setDecimals(3)
    size.setObjectName("reference_point_size")
    size.setRange(int(ref.MIN_SIZE), int(ref.MAX_SIZE_PLAN))
    size.setValue(options.size)
    initial_size = size.value()
    form.addRow(QCoreApplication.translate("ReferencePoints", "Symbol size"), size)

    colour = ColorButton(QColor(options.color), dialog)
    colour.setObjectName("reference_point_color")
    form.addRow(QCoreApplication.translate("ReferencePoints", "Color"), colour)

    width = QDoubleSpinBox(dialog)
    width.setObjectName("reference_point_width")
    width.setRange(0.5, 8.0)
    width.setSingleStep(0.5)
    width.setSuffix(QCoreApplication.translate("ReferencePoints", " px"))
    width.setValue(options.stroke_width)
    initial_width = width.value()
    form.addRow(QCoreApplication.translate("ReferencePoints", "Stroke width"), width)

    status = QLabel(dialog)
    status.setWordWrap(True)
    form.addRow(status)

    locked = item is not None and item.is_position_locked()
    constrained = item is not None and has_geometric_constraint(item)
    if constrained:
        model = cast(QStandardItemModel, parents.model())
        for index in range(1, parents.count()):
            choice = model.item(index)
            if choice is not None:
                choice.setEnabled(False)
        parents.setToolTip(attachment_constraint_message())
    parents.setEnabled(not locked)
    sizes = {
        ref.SIZE_MODE_PLAN: ref.DEFAULT_SIZE_CM,
        ref.SIZE_MODE_SCREEN: ref.DEFAULT_SIZE_PX,
        options.size_mode: initial_size,
    }
    previous_mode = options.size_mode

    def update_controls() -> None:
        nonlocal previous_mode
        has_parent = parents.currentData() is not None
        contour.setEnabled(has_parent and not locked)
        if not has_parent:
            contour.setChecked(False)
        mode = sizing.currentData()
        size.setSuffix(QCoreApplication.translate("ReferencePoints", " cm") if mode == ref.SIZE_MODE_PLAN else QCoreApplication.translate("ReferencePoints", " px"))
        if mode != previous_mode:
            sizes[previous_mode] = size.value()
        size.setRange(
            ref.MIN_SIZE,
            ref.MAX_SIZE_SCREEN if mode == ref.SIZE_MODE_SCREEN else ref.MAX_SIZE_PLAN,
        )
        if mode != previous_mode:
            size.setValue(sizes[mode])
            previous_mode = mode
        status.setText(
            QCoreApplication.translate("ReferencePoints", "On outline of: {name}").format(name=parents.currentText())
            if has_parent and contour.isChecked()
            else QCoreApplication.translate("ReferencePoints", "Attached to: {name}").format(name=parents.currentText())
            if has_parent
            else QCoreApplication.translate("ReferencePoints", "Independent point")
        )

    bind_signal(
        parents.currentIndexChanged,
        update_controls,
        view_only="Enables the dialog's fields to match the choices; the dialog's OK writes.",
    )
    bind_signal(
        contour.toggled,
        update_controls,
        view_only="Enables the dialog's fields to match the choices; the dialog's OK writes.",
    )
    bind_signal(
        sizing.currentIndexChanged,
        update_controls,
        view_only="Enables the dialog's fields to match the choices; the dialog's OK writes.",
    )
    update_controls()

    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
        parent=dialog,
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    name_edit.setFocus()

    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    mode = cast(str, sizing.currentData())
    return PointProperties(
        name=name_edit.text().strip(),
        parent_id=options.parent_id if locked else cast(UUID | None, parents.currentData()),
        on_contour=options.on_contour if locked else contour.isChecked(),
        size_mode=mode,
        size=options.size if mode == options.size_mode and initial_size == size.value() else size.value(),
        color=colour.color.name(QColor.NameFormat.HexArgb),
        stroke_width=options.stroke_width if initial_width == width.value() else width.value(),
    )


def outside_plan_text() -> str:
    """The text of the ``outside_plan`` refusal; the tool says it before its dialog too."""
    return QCoreApplication.translate(
        "ReferencePoints", "The position is too far outside the plan.")


def refusal_text(code: str) -> str:
    """The status text for a refusal of ``create_reference_point`` or
    ``edit_reference_point`` (``curve_edits.REFERENCE_POINT_CODES``), in the user's
    language."""
    failed = QCoreApplication.translate(
        "ReferencePoints", "The reference point could not be changed.")
    texts = {
        "no_layer": QCoreApplication.translate(
            "ReferencePoints", "Choose a visible, unlocked layer to place a reference point."),
        "locked_layer": QCoreApplication.translate(
            "ReferencePoints", "Unlock the layer to edit this reference point."),
        "constrained_attachment": attachment_constraint_message(),
        "group_member": QCoreApplication.translate(
            "ReferencePoints",
            "This reference point is in a scaled or sheared group; edit the group instead."),
        "outside_plan": outside_plan_text(),
        "invalid_value": QCoreApplication.translate(
            "ReferencePoints", "The values of the reference point cannot be used."),
    }
    return texts.get(code, failed)


def _dialog_answer(options: PointProperties) -> dict[str, Any]:
    """The dialog's answer as the operations' parameters."""
    return {
        "name": options.name,
        "on_contour": options.on_contour,
        "size_mode": options.size_mode,
        "size": options.size,
        "color": options.color,
        "stroke_width": options.stroke_width,
    }


def place_reference_point(view: CanvasView, position: QPointF) -> bool:
    """Create a point at *position* through the dialog, as one undo step: the operation
    ``create_reference_point`` the agent's tool runs (#826)."""
    from open_garden_planner.core.agent import cad_edits
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.operations.geometry import create_reference_point

    scene = view._canvas_scene
    canvas = scene.canvas_rect
    try:   # the operation's reach rule, asked before the dialog
        cad_edits.point(position.x(), position.y(), fields=("x", "y"),
                        canvas_width_cm=canvas.width(), canvas_height_cm=canvas.height())
    except ValueError:
        view.set_status_message(outside_plan_text())
        return False
    if usable_layer(scene, None) is None:   # refused before the dialog asks anything
        view.set_status_message(QCoreApplication.translate(
            "ReferencePoints", "Choose a visible, unlocked layer to place a reference point."))
        return False
    options = point_dialog(view, None, position)
    if options is None:
        return False
    try:
        result = create_reference_point(
            view.operation_context, x=position.x(), y=position.y(),
            parent_id=str(options.parent_id) if options.parent_id else None,
            **_dialog_answer(options),
        )
    except OperationRefused as refused:
        view.set_status_message(refusal_text(refused.code))
        return False
    item = scene.find_item_by_id(UUID(result["item_id"]))
    if isinstance(item, ReferencePointItem):
        scene.clearSelection()
        item.setSelected(True)
        view.set_status_message(reference_status(item))
    return True


def edit_reference_point(item: ReferencePointItem) -> None:
    """Edit an existing point; appearance, binding and position are one step: the
    operation ``edit_reference_point`` the agent's tool runs (#826)."""
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.operations.geometry import (
        edit_reference_point as edit_operation,
    )

    raw_scene = item.scene()
    if raw_scene is None or not raw_scene.views():
        return
    scene = cast("CanvasScene", raw_scene)
    view = cast("CanvasView", scene.views()[0])
    layer = scene.get_layer_by_id(item.layer_id) if item.layer_id else None
    if layer is not None and layer.locked:
        view.set_status_message(QCoreApplication.translate(
            "ReferencePoints", "Unlock the layer to edit this reference point."))
        return
    from open_garden_planner.ui.operations.resolve import group_pose_is_saved

    if not group_pose_is_saved(item):   # the operation refuses it: say so before asking
        view.set_status_message(QCoreApplication.translate(
            "ReferencePoints",
            "This reference point is in a scaled or sheared group; edit the group instead."))
        return
    options = point_dialog(view, item)
    if options is None:
        return
    try:
        edit_operation(
            view.operation_context, item_id=str(item.item_id),
            parent_id=str(options.parent_id) if options.parent_id else "",
            **_dialog_answer(options),
        )
    except OperationRefused as refused:
        if refused.code != "unchanged":   # OK without a change: nothing to say
            view.set_status_message(refusal_text(refused.code))
        return
    view.set_status_message(reference_status(item))


def reference_context_menu(item: ReferencePointItem) -> tuple[QMenu, Any]:
    """The usual object actions, routed through the existing view commands.

    The lock action is returned so the caller can dispatch it after ``exec``
    (a menu-wide trigger hook would also fire for Edit, Copy and Delete).
    """
    raw_scene = item.scene()
    menu = QMenu()
    if raw_scene is None or not raw_scene.views():
        return menu, None
    scene = cast("CanvasScene", raw_scene)
    view = cast("CanvasView", scene.views()[0])
    layer = scene.get_layer_by_id(item.layer_id) if item.layer_id else None
    editable = layer is not None and not layer.locked
    if editable and not item.isSelected():
        scene.clearSelection()
        item.setSelected(True)

    edit = bind_action(
        QCoreApplication.translate("ReferencePoints", "Edit reference point…"),
        op="edit_reference_point",
        parent=menu,
    )
    menu.addAction(edit)
    assert edit is not None
    edit.setObjectName("reference_edit")
    edit.setEnabled(editable)
    bind_signal(edit.triggered, lambda: edit_reference_point(item), op="edit_reference_point")

    layer_menu = item._build_move_to_layer_menu(menu)
    if layer_menu is not None:
        layer_menu.setEnabled(editable)
        layer_menu.triggered.connect(lambda action: item._dispatch_move_to_layer(action.data()))
    arrange_menu = item._build_arrange_menu(menu)
    arrange_menu.setEnabled(editable)
    arrange_menu.triggered.connect(lambda action: item._dispatch_arrange(action.data()))

    menu.addSeparator()
    lock_action = item.build_lock_context_menu(menu)
    menu.addSeparator()

    copy = bind_action(
        QCoreApplication.translate("GardenPlannerApp", "&Copy"),
        op="copy_objects",
        parent=menu,
    )
    menu.addAction(copy)
    duplicate = bind_action(
        QCoreApplication.translate("CircleItem", "Duplicate"),
        op="duplicate_objects",
        parent=menu,
    )
    menu.addAction(duplicate)
    delete = bind_action(
        QCoreApplication.translate("CircleItem", "Delete"),
        op="delete_objects",
        parent=menu,
    )
    menu.addAction(delete)
    assert copy is not None and duplicate is not None and delete is not None
    copy.setEnabled(editable)
    bind_signal(copy.triggered, view.copy_selected, op="copy_objects")
    duplicate.setEnabled(editable)
    bind_signal(duplicate.triggered, view.duplicate_selected, op="duplicate_objects")
    delete.setEnabled(editable)
    bind_signal(delete.triggered, view._delete_selected_items, op="delete_objects")
    return menu, lock_action
