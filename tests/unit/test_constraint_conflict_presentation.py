"""#1334: the conflict dialog renders canonical rows as native checkable items."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog

from open_garden_planner.core.constraints import (
    AnchorRef,
    Constraint,
    ConstraintType,
)
from open_garden_planner.core.measure_snapper import AnchorType
from open_garden_planner.ui.canvas.canvas_scene import CanvasScene
from open_garden_planner.ui.canvas.items import RectangleItem
from open_garden_planner.ui.constraint_presentation import (
    constraint_item_labels,
    constraint_row_text,
    descriptor_for_name,
)
from open_garden_planner.ui.dialogs.constraint_conflict_dialog import (
    ConstraintConflictDialog,
)


def test_conflict_dialog_rows_are_native_checkable_items(qtbot: Any) -> None:
    first, second = uuid4(), uuid4()
    dialog = ConstraintConflictDialog(
        [(first, "Rectangle 1 – Rectangle 2   Coincident"),
         (second, "Rectangle 1 – Greenhouse   Distance   1.50 m")]
    )
    qtbot.addWidget(dialog)
    assert dialog._list.count() == 2
    for index, (cid, text) in enumerate(
        (
            (first, "Rectangle 1 – Rectangle 2   Coincident"),
            (second, "Rectangle 1 – Greenhouse   Distance   1.50 m"),
        )
    ):
        row = dialog._list.item(index)
        assert dialog._list.itemWidget(row) is None
        assert row.flags() & Qt.ItemFlag.ItemIsUserCheckable
        assert row.checkState() == Qt.CheckState.Checked
        assert row.text() == text
        assert row.data(Qt.ItemDataRole.UserRole) == str(cid)

    dialog._list.item(1).setCheckState(Qt.CheckState.Unchecked)
    dialog._on_accept()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.selected_ids == {first}


def test_conflict_dialog_ask_returns_none_on_cancel(
    qtbot: Any, monkeypatch: Any
) -> None:
    dialog = None

    def reject(self: ConstraintConflictDialog) -> QDialog.DialogCode:
        nonlocal dialog
        dialog = self
        self._selected_ids = {uuid4()}
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(ConstraintConflictDialog, "exec", reject)
    assert ConstraintConflictDialog.ask([(uuid4(), "Rectangle – Greenhouse   Coincident")]) is None
    assert dialog is not None
    assert dialog._list.count() == 1


def test_constraint_item_labels_and_row_text_are_shared_with_the_panel(
    qtbot: Any,
) -> None:
    scene = CanvasScene(width_cm=1200, height_cm=800)
    left = RectangleItem(0.0, 0.0, 100.0, 100.0)
    left.setPos(100.0, 100.0)
    scene.addItem(left)
    right = RectangleItem(0.0, 0.0, 100.0, 100.0)
    right.setPos(400.0, 100.0)
    scene.addItem(right)
    named = RectangleItem(0.0, 0.0, 50.0, 50.0, name="Shed")
    scene.addItem(named)

    labels = constraint_item_labels(scene)
    assert labels[named.item_id] == "Shed"
    assert {labels[left.item_id], labels[right.item_id]} == {
        "Rectangle 1",
        "Rectangle 2",
    }

    constraint = Constraint(
        constraint_id=uuid4(),
        constraint_type=ConstraintType.COINCIDENT,
        anchor_a=AnchorRef(left.item_id, AnchorType.CORNER, 0),
        anchor_b=AnchorRef(right.item_id, AnchorType.CORNER, 0),
        target_distance=0.0,
    )
    expected, _tooltip = descriptor_for_name("COINCIDENT").render(
        labels[left.item_id], labels[right.item_id], 0.0
    )
    assert constraint_row_text(constraint, labels) == expected

    unknown = Constraint(
        constraint_id=uuid4(),
        constraint_type=ConstraintType.DISTANCE,
        anchor_a=AnchorRef(UUID(int=1), AnchorType.CENTER, 0),
        anchor_b=AnchorRef(UUID(int=2), AnchorType.CENTER, 0),
        target_distance=150.0,
    )
    expected_unknown, _tooltip = descriptor_for_name("DISTANCE").render(
        "Object", "Object", 150.0
    )
    assert constraint_row_text(unknown, labels) == expected_unknown
    assert constraint_row_text(unknown, {}) == expected_unknown
