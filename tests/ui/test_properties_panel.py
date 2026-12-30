"""Tests for properties panel."""

import pytest
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtWidgets import (
    QAbstractSpinBox,
    QComboBox,
    QFormLayout,
    QLabel,
    QPushButton,
)

from open_garden_planner.core.commands import CommandManager
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.roof_style import OVERHANG_KINDS, ROOF_STYLE_KINDS
from open_garden_planner.ui.canvas.items import (
    CircleItem,
    PolygonItem,
    RectangleItem,
    ReferencePointItem,
)
from open_garden_planner.ui.panels import PropertiesPanel
from open_garden_planner.ui.panels.properties_panel import FIELD_WIDTH, ColorButton


class TestPropertiesPanel:
    """Tests for the PropertiesPanel class."""

    def test_creation(self, qtbot):
        """Test that a properties panel can be created."""
        panel = PropertiesPanel()
        assert panel is not None

    def test_no_selection(self, qtbot):
        """Test panel shows 'no selection' when nothing is selected."""
        panel = PropertiesPanel()
        panel.set_selected_items([])
        # Panel should show no selection message
        assert panel._form_layout.rowCount() > 0

    def test_single_item_selection(self, qtbot):
        """Test panel shows properties for single selected item."""
        panel = PropertiesPanel()
        item = RectangleItem(0, 0, 100, 50)
        panel.set_selected_items([item])
        # Panel should show properties
        assert panel._form_layout.rowCount() > 0

    def test_a_callout_offers_no_label_switch(self, qtbot):
        """A callout draws no name label and does not save one, so the panel offers no
        "Show label" switch for it (#816 review: the table and the panel agree)."""
        from open_garden_planner.ui.canvas.items import CalloutItem

        panel = PropertiesPanel()
        panel.set_selected_items([CalloutItem(QPointF(0, 0), QPointF(80, -60), content="Look")])
        labels = []
        for row in range(panel._form_layout.rowCount()):
            label = panel._form_layout.itemAt(row, QFormLayout.ItemRole.LabelRole)
            if label is not None and isinstance(label.widget(), QLabel):
                labels.append(label.widget().text())
        assert "Label:" not in labels
        panel.set_selected_items([RectangleItem(0, 0, 100, 50)])
        assert any(
            isinstance(w, QLabel) and w.text() == "Label:"
            for w in (panel._form_layout.itemAt(r, QFormLayout.ItemRole.LabelRole).widget()
                      for r in range(panel._form_layout.rowCount())
                      if panel._form_layout.itemAt(r, QFormLayout.ItemRole.LabelRole))
        )

    def test_selected_legacy_null_name_uses_an_empty_editor(self, qtbot):
        from PyQt6.QtWidgets import QLineEdit

        from open_garden_planner.core.project import ProjectManager

        panel = PropertiesPanel(command_manager=CommandManager())
        qtbot.addWidget(panel)
        item = ProjectManager._deserialize_item({
            "type": "rectangle", "x": 0, "y": 0, "width": 100, "height": 50, "name": None,
        })
        assert item is not None
        panel.set_selected_items([item])
        field, = [line for line in panel.findChildren(QLineEdit)
                  if hasattr(line, "_ogp_name_start")]
        assert field.text() == "" and not field.isReadOnly()
        field.editingFinished.emit()
        assert item.name is None

    def test_reference_point_has_one_read_only_editor(self, qtbot):
        """No generic circle marks; one summary and the reference editor (#666)."""
        panel = PropertiesPanel()
        point = ReferencePointItem(300, 100, 3.0)
        panel.set_selected_items([point])

        labels = [label.text() for label in panel.findChildren(QLabel)]
        assert any("Independent point" in text for text in labels)
        buttons = [button.text() for button in panel.findChildren(QPushButton)]
        assert any(text.startswith("Edit reference point") for text in buttons)
        # The generic circle's diameter is a second write path (#666 review).
        row_labels = []
        for row in range(panel._form_layout.rowCount()):
            item = panel._form_layout.itemAt(row, QFormLayout.ItemRole.LabelRole)
            widget = item.widget() if item is not None else None
            if isinstance(widget, QLabel):
                row_labels.append(widget.text())
        assert "Diameter:" not in row_labels
        # Type/name/styling are second write paths too: a Type change would
        # turn the datum into a tree (#666 review).
        assert "Type:" not in row_labels
        assert len(panel.findChildren(QComboBox)) == 1  # the layer combo only


class TestObjectTypeChange:
    """Tests for changing object types in the properties panel."""

    def test_change_rectangle_to_house(self, qtbot):
        """Test changing a rectangle to a house."""
        item = RectangleItem(0, 0, 100, 50)
        assert item.object_type == ObjectType.GENERIC_RECTANGLE

        # Change the object type
        item.object_type = ObjectType.HOUSE
        assert item.object_type == ObjectType.HOUSE

    def test_change_polygon_to_garden_bed(self, qtbot):
        """Test changing a polygon to a garden bed."""
        vertices = [QPointF(0, 0), QPointF(100, 0), QPointF(100, 50), QPointF(0, 50)]
        item = PolygonItem(vertices)
        assert item.object_type == ObjectType.GENERIC_POLYGON

        # Change the object type
        item.object_type = ObjectType.GARDEN_BED
        assert item.object_type == ObjectType.GARDEN_BED

    def test_change_circle_to_tree(self, qtbot):
        """Test changing a circle to a tree."""
        item = CircleItem(50, 50, 25)
        assert item.object_type == ObjectType.GENERIC_CIRCLE

        # Change the object type
        item.object_type = ObjectType.TREE
        assert item.object_type == ObjectType.TREE

    def test_change_house_to_pool(self, qtbot):
        """Test changing a house to a pool."""
        vertices = [QPointF(0, 0), QPointF(100, 0), QPointF(100, 50), QPointF(0, 50)]
        item = PolygonItem(vertices, object_type=ObjectType.HOUSE)
        assert item.object_type == ObjectType.HOUSE

        # Change the object type
        item.object_type = ObjectType.POND_POOL
        assert item.object_type == ObjectType.POND_POOL

    def test_change_garden_bed_to_terrace(self, qtbot):
        """Test changing a garden bed to a terrace."""
        vertices = [QPointF(0, 0), QPointF(100, 0), QPointF(100, 50), QPointF(0, 50)]
        item = PolygonItem(vertices, object_type=ObjectType.GARDEN_BED)
        assert item.object_type == ObjectType.GARDEN_BED

        # Change the object type
        item.object_type = ObjectType.TERRACE_PATIO
        assert item.object_type == ObjectType.TERRACE_PATIO

    def test_properties_panel_type_combo_includes_garden_bed(self, qtbot):
        """Test that the properties panel type combo includes Garden Bed."""
        from PyQt6.QtWidgets import QComboBox

        panel = PropertiesPanel()
        vertices = [QPointF(0, 0), QPointF(100, 0), QPointF(100, 50), QPointF(0, 50)]
        item = PolygonItem(vertices)
        panel.set_selected_items([item])

        # Find the type combo in the form layout
        type_combo = None
        for i in range(panel._form_layout.rowCount()):
            widget = panel._form_layout.itemAt(i, panel._form_layout.ItemRole.FieldRole)
            if widget and isinstance(widget.widget(), QComboBox):
                combo = widget.widget()
                # Check if this is the type combo by looking for object types
                for j in range(combo.count()):
                    if combo.itemData(j) == ObjectType.HOUSE:
                        type_combo = combo
                        break
                if type_combo:
                    break

        assert type_combo is not None, "Type combo not found in properties panel"

        # Check that Garden Bed is in the combo
        garden_bed_found = False
        for i in range(type_combo.count()):
            if type_combo.itemData(i) == ObjectType.GARDEN_BED:
                garden_bed_found = True
                break

        assert garden_bed_found, "Garden Bed not found in type combo"


class TestNumericDimensionInput:
    """Tests for US-7.8: editable width/height/diameter in properties panel."""

    def _find_double_spinboxes(self, panel: PropertiesPanel) -> list:
        """Collect all QDoubleSpinBox widgets from the form layout."""
        from PyQt6.QtWidgets import QDoubleSpinBox, QWidget

        spinboxes = []
        for i in range(panel._form_layout.rowCount()):
            field = panel._form_layout.itemAt(i, panel._form_layout.ItemRole.FieldRole)
            if field is None:
                continue
            widget = field.widget()
            if isinstance(widget, QDoubleSpinBox):
                spinboxes.append(widget)
            elif isinstance(widget, QWidget):
                # Look inside compound widgets (e.g. size row)
                for child in widget.findChildren(QDoubleSpinBox):
                    spinboxes.append(child)
        return spinboxes

    def test_circle_diameter_spin_present(self, qtbot):
        """Diameter spin box is shown for circles with correct initial value."""
        item = CircleItem(50.0, 50.0, 25.0)
        panel = PropertiesPanel()
        panel.set_selected_items([item])

        spinboxes = self._find_double_spinboxes(panel)
        diameter_values = [s.value() for s in spinboxes if s.suffix() == " cm"]
        assert any(abs(v - 50.0) < 0.01 for v in diameter_values), (
            f"Expected 50.0 cm diameter spin box, found values: {diameter_values}"
        )

    def test_circle_diameter_change_updates_radius(self, qtbot):
        """Changing diameter spin updates circle radius and keeps center fixed."""
        item = CircleItem(50.0, 50.0, 25.0)
        # Initial center in item coords (since pos is at 0,0): (25, 25) in item local space
        # Scene center = pos + rect.center = (0,0) + (25,25) = (25,25)
        panel = PropertiesPanel()
        panel.set_selected_items([item])

        # Find the diameter spin box
        spinboxes = self._find_double_spinboxes(panel)
        diameter_spin = next((s for s in spinboxes if s.suffix() == " cm"), None)
        assert diameter_spin is not None, "Diameter spin box not found"

        # Change diameter from 50 to 100 cm
        diameter_spin.setValue(100.0)

        # Radius should now be 50 cm
        assert abs(item.radius - 50.0) < 0.01, f"Expected radius 50, got {item.radius}"

    def test_circle_diameter_change_preserves_center(self, qtbot):
        """Changing diameter keeps scene center position fixed."""
        item = CircleItem(0.0, 0.0, 30.0)
        # pos = (0,0), rect = (0,0,60,60), scene center = (30, 30)
        item.setPos(0.0, 0.0)

        panel = PropertiesPanel()
        panel.set_selected_items([item])

        spinboxes = self._find_double_spinboxes(panel)
        diameter_spin = next((s for s in spinboxes if s.suffix() == " cm"), None)
        assert diameter_spin is not None

        # Compute old scene center
        old_rect = item.rect()
        old_center_x = item.pos().x() + old_rect.x() + old_rect.width() / 2
        old_center_y = item.pos().y() + old_rect.y() + old_rect.height() / 2

        # Change diameter
        diameter_spin.setValue(40.0)

        # Check new scene center is same
        new_rect = item.rect()
        new_center_x = item.pos().x() + new_rect.x() + new_rect.width() / 2
        new_center_y = item.pos().y() + new_rect.y() + new_rect.height() / 2

        assert abs(new_center_x - old_center_x) < 0.01, (
            f"Center X shifted: was {old_center_x}, now {new_center_x}"
        )
        assert abs(new_center_y - old_center_y) < 0.01, (
            f"Center Y shifted: was {old_center_y}, now {new_center_y}"
        )

    def test_rectangle_size_spinboxes_present(self, qtbot):
        """Width and height spin boxes are shown for rectangles."""
        item = RectangleItem(0.0, 0.0, 120.0, 80.0)
        panel = PropertiesPanel()
        panel.set_selected_items([item])

        spinboxes = self._find_double_spinboxes(panel)
        # Filter out position spinboxes (they have no suffix); size spinboxes also have no suffix
        # We expect at least 4 spinboxes: X, Y (position) + W, H (size)
        # Identify by value: position are scene coords, size are rect dims
        values = [s.value() for s in spinboxes]
        assert 120.0 in values or any(abs(v - 120.0) < 0.01 for v in values), (
            f"Expected width 120 in spinboxes, got {values}"
        )
        assert any(abs(v - 80.0) < 0.01 for v in values), (
            f"Expected height 80 in spinboxes, got {values}"
        )

    def _find_rect_size_spins(self, panel: PropertiesPanel):
        """Find the W and H spin boxes in the Size row of the form layout."""
        from PyQt6.QtWidgets import QDoubleSpinBox, QLabel, QWidget

        for i in range(panel._form_layout.rowCount()):
            label_item = panel._form_layout.itemAt(i, panel._form_layout.ItemRole.LabelRole)
            field_item = panel._form_layout.itemAt(i, panel._form_layout.ItemRole.FieldRole)
            if label_item is None or field_item is None:
                continue
            label_widget = label_item.widget()
            if not isinstance(label_widget, QLabel):
                continue
            # Look for "Size:" row (text may include trailing colon)
            if "Size" not in label_widget.text():
                continue
            field_widget = field_item.widget()
            if isinstance(field_widget, QWidget):
                children = field_widget.findChildren(QDoubleSpinBox)
                if len(children) == 2:
                    return children[0], children[1]
        return None, None

    def test_rectangle_width_change_updates_rect(self, qtbot):
        """Changing width spin updates rectangle width."""
        item = RectangleItem(0.0, 0.0, 100.0, 50.0)
        panel = PropertiesPanel()
        panel.set_selected_items([item])

        w_spin, h_spin = self._find_rect_size_spins(panel)
        assert w_spin is not None, "Width spin box not found in Size row"
        assert h_spin is not None, "Height spin box not found in Size row"

        # Change width from 100 to 200
        w_spin.setValue(200.0)

        assert abs(item.rect().width() - 200.0) < 0.01, (
            f"Expected width 200, got {item.rect().width()}"
        )

    def test_rectangle_height_change_updates_rect(self, qtbot):
        """Changing height spin updates rectangle height."""
        item = RectangleItem(0.0, 0.0, 100.0, 50.0)
        panel = PropertiesPanel()
        panel.set_selected_items([item])

        _w_spin, h_spin = self._find_rect_size_spins(panel)
        assert h_spin is not None, "Height spin box not found in Size row"

        h_spin.setValue(90.0)

        assert abs(item.rect().height() - 90.0) < 0.01, (
            f"Expected height 90, got {item.rect().height()}"
        )

    def test_circle_resize_creates_undo_command(self, qtbot):
        """Resizing a circle via the panel creates a ResizeItemCommand."""
        from open_garden_planner.core.commands import CommandManager

        item = CircleItem(0.0, 0.0, 25.0)
        cmd_manager = CommandManager()
        panel = PropertiesPanel(command_manager=cmd_manager)
        panel.set_selected_items([item])

        spinboxes = self._find_double_spinboxes(panel)
        diameter_spin = next((s for s in spinboxes if s.suffix() == " cm"), None)
        assert diameter_spin is not None

        initial_undo_count = len(cmd_manager._undo_stack)
        diameter_spin.setValue(80.0)

        assert len(cmd_manager._undo_stack) > initial_undo_count, (
            "Expected undo command to be created after diameter change"
        )

    def test_rectangle_resize_creates_undo_command(self, qtbot):
        """Resizing a rectangle via the panel creates a ResizeItemCommand."""
        from open_garden_planner.core.commands import CommandManager

        item = RectangleItem(0.0, 0.0, 100.0, 50.0)
        cmd_manager = CommandManager()
        panel = PropertiesPanel(command_manager=cmd_manager)
        panel.set_selected_items([item])

        w_spin, _h_spin = self._find_rect_size_spins(panel)
        assert w_spin is not None, "Width spin box not found"

        initial_undo_count = len(cmd_manager._undo_stack)
        w_spin.setValue(150.0)

        assert len(cmd_manager._undo_stack) > initial_undo_count, (
            "Expected undo command to be created after width change"
        )


class TestFocusPreservation:
    """Regression tests for issue #200: live-edit fields must not lose focus.

    Typing in the Name (``QLineEdit``) or Text Content (``QTextEdit``) field
    emits ``can_undo_changed`` / ``can_redo_changed``, which (wired up in
    ``application.py``) deferred-calls ``set_selected_items``. If the panel's
    focus-preservation guard does not cover the focused widget, the whole form
    is rebuilt and the field being typed into is destroyed — dropping focus and
    the caret after every keystroke.
    """

    @staticmethod
    def _find_field_by_label(panel: PropertiesPanel, label_text: str):
        """Return the field widget whose form-row label contains label_text."""
        from PyQt6.QtWidgets import QLabel

        form = panel._form_layout
        for i in range(form.rowCount()):
            label_item = form.itemAt(i, form.ItemRole.LabelRole)
            field_item = form.itemAt(i, form.ItemRole.FieldRole)
            if label_item is None or field_item is None:
                continue
            label_widget = label_item.widget()
            if isinstance(label_widget, QLabel) and label_text in label_widget.text():
                return field_item.widget()
        return None

    def test_name_field_survives_rebuild_while_focused(self, qtbot, monkeypatch):
        """Issue #200: the Name field keeps its widget (and focus) across a rebuild."""
        from PyQt6.QtWidgets import QApplication, QLineEdit

        from open_garden_planner.core.commands import CommandManager

        item = RectangleItem(0, 0, 100, 50)
        panel = PropertiesPanel(command_manager=CommandManager())
        panel.set_selected_items([item])

        name_edit = self._find_field_by_label(panel, "Name")
        assert isinstance(name_edit, QLineEdit), "Name field not found in panel"

        # Simulate the field holding keyboard focus (deterministic, no window).
        monkeypatch.setattr(QApplication, "focusWidget", lambda: name_edit)  # type: ignore[attr-defined]

        # Mimic the per-keystroke rebuild trigger (can_undo/redo_changed).
        panel.set_selected_items([item])

        after = self._find_field_by_label(panel, "Name")
        assert after is name_edit, (
            "Name field was rebuilt while focused — focus/caret would be lost (#200)"
        )

    def test_name_field_rebuilds_when_unfocused(self, qtbot, monkeypatch):
        """Guard is not over-broad: an unfocused panel still rebuilds normally."""
        from PyQt6.QtWidgets import QApplication, QLineEdit

        item = RectangleItem(0, 0, 100, 50)
        panel = PropertiesPanel()
        panel.set_selected_items([item])

        # Nothing in the panel holds focus → the rebuild must proceed.
        monkeypatch.setattr(QApplication, "focusWidget", lambda: None)  # type: ignore[attr-defined]
        panel.set_selected_items([item])

        name_edit = self._find_field_by_label(panel, "Name")
        assert isinstance(name_edit, QLineEdit), (
            "Name field should still render after an unfocused rebuild"
        )

    def test_panel_updates_when_focus_outside_panel(self, qtbot, monkeypatch):
        """Guard fires only for the panel's own widgets: external focus still updates.

        Locks the ``and self.isAncestorOf(fw)`` clause — a focused editable widget
        that is *not* a descendant of the panel must not suppress the update. Since
        #206 a same-selection call refreshes the live widgets in place (the widget
        is reused, not recreated), so this asserts the refreshed *value* lands
        rather than a teardown.
        """
        from PyQt6.QtWidgets import QApplication, QLineEdit

        item = RectangleItem(0, 0, 100, 50)
        panel = PropertiesPanel()
        panel.set_selected_items([item])

        before = self._find_field_by_label(panel, "Name")
        assert isinstance(before, QLineEdit), "Name field not found in panel"

        # Mutate the model, then re-trigger with focus on a QLineEdit that is NOT
        # parented to the panel → isAncestorOf is False → the update must proceed
        # and the refreshed value must reach the (reused) field.
        item.name = "Birch"
        stray = QLineEdit()
        monkeypatch.setattr(QApplication, "focusWidget", lambda: stray)  # type: ignore[attr-defined]
        panel.set_selected_items([item])

        after = self._find_field_by_label(panel, "Name")
        assert after is before, "same selection should reuse the live widget (#206)"
        assert after.text() == "Birch", (
            "external focus must not suppress the in-place value refresh"
        )

    def test_text_content_field_survives_rebuild_while_focused(self, qtbot, monkeypatch):
        """Latent #200 sibling: the Text annotation Content box must also survive."""
        from PyQt6.QtWidgets import QApplication, QTextEdit

        from open_garden_planner.core.commands import CommandManager
        from open_garden_planner.ui.canvas.items import TextItem

        item = TextItem(10, 10, content="Hello")
        panel = PropertiesPanel(command_manager=CommandManager())
        panel.set_selected_items([item])

        content_edit = self._find_field_by_label(panel, "Content")
        assert isinstance(content_edit, QTextEdit), "Content field not found in panel"

        monkeypatch.setattr(QApplication, "focusWidget", lambda: content_edit)  # type: ignore[attr-defined]
        panel.set_selected_items([item])

        after = self._find_field_by_label(panel, "Content")
        assert after is content_edit, (
            "Text Content field was rebuilt while focused — focus would be lost (#200)"
        )


class TestContainerProperties:
    """US-C3: container material/drainage/height/soil-volume controls."""

    def _labels(self, panel: PropertiesPanel) -> list:
        from PyQt6.QtWidgets import QLabel

        out = []
        for i in range(panel._form_layout.rowCount()):
            field = panel._form_layout.itemAt(i, panel._form_layout.ItemRole.LabelRole)
            if field and isinstance(field.widget(), QLabel):
                out.append(field.widget().text())
        return out

    def test_container_section_shown_for_container(self, qtbot):
        item = RectangleItem(0, 0, 80, 50, object_type=ObjectType.CONTAINER)
        panel = PropertiesPanel()
        panel.set_selected_items([item])
        labels = self._labels(panel)
        assert "Material:" in labels
        assert "Height:" in labels
        assert "Soil volume:" in labels

    def test_container_section_absent_for_plain_bed(self, qtbot):
        item = RectangleItem(0, 0, 80, 50, object_type=ObjectType.GARDEN_BED)
        panel = PropertiesPanel()
        panel.set_selected_items([item])
        assert "Material:" not in self._labels(panel)

    def test_editing_material_updates_metadata(self, qtbot):
        from PyQt6.QtWidgets import QComboBox

        from open_garden_planner.core import container_model as cm

        item = RectangleItem(0, 0, 80, 50, object_type=ObjectType.CONTAINER)
        panel = PropertiesPanel()
        panel.set_selected_items([item])

        combo = None
        for i in range(panel._form_layout.rowCount()):
            field = panel._form_layout.itemAt(i, panel._form_layout.ItemRole.FieldRole)
            widget = field.widget() if field else None
            if isinstance(widget, QComboBox) and widget.currentData() in cm.MATERIALS:
                combo = widget
                break
        assert combo is not None, "material combo not found"
        idx = cm.MATERIALS.index(cm.WOOD)
        combo.setCurrentIndex(idx)
        assert item.metadata["container_material"] == cm.WOOD

    def test_effective_volume_refreshes_on_footprint_change(self, qtbot):
        """The derived 'Effective' volume must re-compute on incremental refresh
        (e.g. after a canvas resize changes the footprint), not go stale."""
        from PyQt6.QtWidgets import QLabel

        item = RectangleItem(0, 0, 100, 100, object_type=ObjectType.CONTAINER)
        panel = PropertiesPanel()
        panel.set_selected_items([item])

        def effective_text() -> str:
            for i in range(panel._form_layout.rowCount()):
                lbl = panel._form_layout.itemAt(i, panel._form_layout.ItemRole.LabelRole)
                fld = panel._form_layout.itemAt(i, panel._form_layout.ItemRole.FieldRole)
                if (
                    lbl and isinstance(lbl.widget(), QLabel)
                    and lbl.widget().text() == "Effective:"
                    and fld and isinstance(fld.widget(), QLabel)
                ):
                    return fld.widget().text()
            return ""

        before = effective_text()
        # Shrink the footprint, then trigger an incremental refresh (no rebuild).
        item.setRect(0, 0, 50, 50)
        panel._refresh_field_values()
        after = effective_text()
        assert before and after and before != after, (
            f"Effective volume did not refresh on footprint change: {before!r} -> {after!r}"
        )

    def test_effective_volume_follows_a_live_volume_switch(self, qtbot):
        """#907: volume is its own quantity; a length-only signal left it stale."""
        from PyQt6.QtWidgets import QLabel

        from open_garden_planner.core.unit_preference import (
            Quantity,
            UnitProfile,
            get_unit_preference,
        )
        from open_garden_planner.core.units import UnitSystem

        get_unit_preference().set_profile(UnitProfile.all(UnitSystem.METRIC))
        item = RectangleItem(0, 0, 100, 100, object_type=ObjectType.CONTAINER)
        panel = PropertiesPanel()
        panel.set_selected_items([item])

        def effective_text() -> str:
            for i in range(panel._form_layout.rowCount()):
                lbl = panel._form_layout.itemAt(i, panel._form_layout.ItemRole.LabelRole)
                fld = panel._form_layout.itemAt(i, panel._form_layout.ItemRole.FieldRole)
                if (
                    lbl and isinstance(lbl.widget(), QLabel)
                    and lbl.widget().text() == "Effective:"
                    and fld and isinstance(fld.widget(), QLabel)
                ):
                    return fld.widget().text()
            return ""

        before = effective_text()
        get_unit_preference().set_quantity_system(Quantity.VOLUME, UnitSystem.IMPERIAL)
        qtbot.wait(1)
        after = effective_text()
        assert before and before != after, (
            f"Effective volume ignored the Volume row: {before!r} -> {after!r}"
        )
        assert "gal" in after or "qt" in after, after
        get_unit_preference().set_profile(UnitProfile.all(UnitSystem.METRIC))


class TestObjectHeightField:
    """Every short input shares one control column; the height source tooltip updates (#596)."""

    @staticmethod
    def _fields(panel: PropertiesPanel) -> dict[str, object]:
        fields: dict[str, object] = {}
        for row in range(panel._form_layout.rowCount()):
            label = panel._form_layout.itemAt(row, QFormLayout.ItemRole.LabelRole)
            field = panel._form_layout.itemAt(row, QFormLayout.ItemRole.FieldRole)
            if label and field and label.widget() and field.widget():
                fields[label.widget().text()] = field.widget()
        return fields

    def test_width_and_source_tooltip_follow_an_explicit_edit(self, qtbot) -> None:
        item = RectangleItem(0, 0, 400, 250)
        item.object_type = ObjectType.RAISED_BED
        panel = PropertiesPanel(CommandManager())
        qtbot.addWidget(panel)
        panel.set_selected_items([item])
        panel.resize(450, 900)
        panel.show()
        qtbot.waitUntil(
            lambda: all(b.width() == 120 for b in panel.findChildren(ColorButton))
            and all(s.width() == 120 for s in panel.findChildren(QAbstractSpinBox))
            and all(c.width() == 120 for c in panel.findChildren(QComboBox)),
            timeout=5000,
        )

        fields = self._fields(panel)
        # The owner's screenshot (#596) showed four widths and three alignments
        # for these adjacent rows; the object-height field is the reference.
        for label in ("Spacing:", "Soil depth:", "Object height:", "Stroke Width:"):
            assert fields[label].width() == 120, label
            assert fields[label].alignment() & Qt.AlignmentFlag.AlignRight, label
        # Every short input shares that column, not only the four in the first
        # screenshot: position/size fields, combos and colour buttons too.
        for spin in panel.findChildren(QAbstractSpinBox):
            assert spin.width() == 120, spin
            assert spin.alignment() & Qt.AlignmentFlag.AlignRight, spin
        for combo in panel.findChildren(QComboBox):
            assert combo.width() == 120, combo
            # A fixed 120 px clips a long selected value (Qt draws no ellipsis);
            # the full text must stay reachable as a tooltip.
            assert combo.toolTip() == combo.currentText(), combo
        for button in panel.findChildren(ColorButton):
            assert button.width() == 120, button
        # The position/size pairs start at the column edge, and their second
        # box is one field plus the layout's 8 px away (the external labels
        # used to indent the first box by ~20 px).
        position = fields["Position:"]
        assert (
            position.mapTo(panel, QPoint(0, 0)).x()
            == fields["Type:"].mapTo(panel, QPoint(0, 0)).x()
        )
        pair = position.findChildren(QAbstractSpinBox)
        assert len(pair) == 2
        assert pair[1].x() - pair[0].x() == FIELD_WIDTH + 8

        fields["Object height:"].setValue(70.0)
        qtbot.waitUntil(
            lambda: "Custom height" in self._fields(panel)["Object height:"].toolTip()
        )
        height = self._fields(panel)["Object height:"]
        assert "Custom height" in height.toolTip()

        height.setValue(0.0)
        qtbot.waitUntil(
            lambda: "Default for this object type" in self._fields(panel)["Object height:"].toolTip()
            or "No height" in self._fields(panel)["Object height:"].toolTip()
        )
        height = self._fields(panel)["Object height:"]
        assert (
            "Default for this object type" in height.toolTip()
            or "No height" in height.toolTip()
        )

    def test_plant_spacing_radius_shares_the_same_shape(self, qtbot) -> None:
        item = CircleItem(0, 0, 50)
        item.object_type = ObjectType.TREE
        item.metadata["plant_species"] = {
            "common_name": "Apple Tree",
            "max_height_cm": 800.0,
            "max_spread_cm": 600.0,
        }
        panel = PropertiesPanel(CommandManager())
        qtbot.addWidget(panel)
        panel.set_selected_items([item])
        panel.resize(450, 900)
        panel.show()
        qtbot.waitUntil(
            lambda: self._fields(panel).get("Spacing radius:") is not None
            and self._fields(panel)["Spacing radius:"].width() == 120
        )

        spacing = self._fields(panel)["Spacing radius:"]
        assert spacing.width() == 120
        assert spacing.alignment() & Qt.AlignmentFlag.AlignRight


def _building(kind: str, shape: str) -> object:
    if shape == "polygon":   # how the HOUSE tool draws one (polygon_tool)
        vertices = [QPointF(0, 0), QPointF(400, 0), QPointF(400, 250), QPointF(0, 250)]
        return PolygonItem(vertices, object_type=ObjectType[kind])
    return RectangleItem(0, 0, 400, 250, object_type=ObjectType[kind])


#: Each roof-styled kind in the shape its tool draws (canvas_view: HOUSE and
#: GARAGE_SHED by the polygon tool, TOOL_SHED by the rectangle tool), a HOUSE and
#: a GREENHOUSE given their type later, and a greenhouse polygon.
ROOF_ROW_CASES = [("HOUSE", "polygon"), ("GARAGE_SHED", "polygon"), ("TOOL_SHED", "rectangle"),
                  ("HOUSE", "rectangle"), ("GREENHOUSE", "rectangle"),
                  ("GREENHOUSE", "polygon")]


class TestRoofRows:
    """The roof rows (#388) share #596's control column; the 3D hint is on their labels.

    A greenhouse gets style and pitch only (#1316): no overhang row, no windows
    switch, and a hint that does not promise an overhang.
    """

    def test_the_cases_cover_every_roof_styled_kind(self) -> None:
        assert {kind for kind, _shape in ROOF_ROW_CASES} == ROOF_STYLE_KINDS

    @pytest.mark.parametrize(("kind", "shape"), ROOF_ROW_CASES)
    def test_a_building_s_roof_rows_share_the_column(self, qtbot, kind: str, shape: str) -> None:
        # Written before #596's column, the rows missed it in the merge: style 111 px,
        # pitch 54 px, overhang 79 px under a 120 px height field.
        assert kind in ROOF_STYLE_KINDS
        has_overhang = kind in OVERHANG_KINDS
        expected_labels = ["Roof style:", "Roof pitch:"]
        if has_overhang:
            expected_labels.append("Roof overhang:")
        panel = PropertiesPanel(CommandManager())
        qtbot.addWidget(panel)
        panel.set_selected_items([_building(kind, shape)])
        panel.resize(450, 900)
        panel.show()
        qtbot.waitUntil(
            lambda: all(
                label in TestObjectHeightField._fields(panel)
                and TestObjectHeightField._fields(panel)[label].width() == FIELD_WIDTH
                for label in expected_labels
            )
        )

        fields = TestObjectHeightField._fields(panel)
        assert set(expected_labels) <= set(fields)
        if not has_overhang:
            assert "Roof overhang:" not in fields and "Windows:" not in fields
        roof = [fields[label] for label in expected_labels]
        for field in roof:
            assert field.width() == FIELD_WIDTH, field
        for spin in panel.findChildren(QAbstractSpinBox):
            assert spin.width() == FIELD_WIDTH, spin
            assert spin.alignment() & Qt.AlignmentFlag.AlignRight, spin
        for combo in panel.findChildren(QComboBox):
            assert combo.width() == FIELD_WIDTH, combo
            assert combo.toolTip() == combo.currentText(), combo
        # the hint is on each row's own label, which stays the field's buddy
        labels = [panel._form_layout.labelForField(field) for field in roof]
        assert all(label.buddy() is field for label, field in zip(labels, roof, strict=True))
        hints = {label.toolTip() for label in labels} | {field.accessibleDescription() for field in roof}
        assert hints == {
            "The 2D plan draws the roof style. The sun study and 3D view also use pitch and overhang."
            if has_overhang
            else "The 2D plan draws the roof style. The sun study and 3D view also use pitch."
        }


class TestObjectTypeDropdownIcons:
    """Every valid object type in properties panel dropdowns has a preview icon (#643)."""

    def test_reported_missing_icons_are_resolved(self, qtbot) -> None:
        """Explicitly pin the items reported in issue #643."""
        for obj_type in (
            ObjectType.CONTAINER,
            ObjectType.WALL_PLANTER,
            ObjectType.TRELLIS,
            ObjectType.CONTAINER_ROUND,
            ObjectType.HEDGE_POLYGON,
            ObjectType.GENERIC_ELLIPSE,
        ):
            icon = PropertiesPanel._get_object_type_icon(obj_type)
            assert icon is not None, f"Missing icon for {obj_type.name}"
            assert not icon.isNull(), f"Null icon for {obj_type.name}"

    @pytest.mark.parametrize("shape", ["rectangle", "circle", "polygon", "polyline", "ellipse"])
    def test_all_valid_types_for_shape_have_icons(self, qtbot, shape: str) -> None:
        """Every object type selectable for any shape in the properties panel has an icon."""
        from open_garden_planner.core.object_types import get_valid_types_for_shape

        valid_types = get_valid_types_for_shape(shape)
        assert len(valid_types) > 0, f"No valid types for shape {shape}"
        for obj_type in valid_types:
            icon = PropertiesPanel._get_object_type_icon(obj_type)
            assert icon is not None, f"Shape '{shape}' type '{obj_type.name}' has no icon"
            assert not icon.isNull(), f"Shape '{shape}' type '{obj_type.name}' produced a null icon"

    def test_all_object_types_have_icons(self, qtbot) -> None:
        """Entire ObjectType enum has non-null preview icons."""
        for obj_type in ObjectType:
            icon = PropertiesPanel._get_object_type_icon(obj_type)
            assert icon is not None, f"ObjectType '{obj_type.name}' has no icon"
            assert not icon.isNull(), f"ObjectType '{obj_type.name}' produced a null icon"

    def test_no_object_type_shows_the_warning_fallback(self, qtbot) -> None:
        """A non-null icon is not enough: the last resort is the warning triangle, which
        on a valid type reads as an error. String Lights lost its sprite when it became a
        line (L5.4, #389) and fell through to it in every fence's Type dropdown — the
        null check above passed (senior review round 11)."""
        from open_garden_planner.ui.icons import get_icon

        warning = get_icon("warning").pixmap(32, 32).toImage()
        fallback = [obj_type.name for obj_type in ObjectType
                    if PropertiesPanel._get_object_type_icon(obj_type).pixmap(32, 32).toImage()
                    == warning]
        assert fallback == []

    def test_the_string_lights_icon_is_a_painted_picture_not_a_blank(self, qtbot) -> None:
        """Not-the-warning is not enough either: a blank icon passes the test above.
        Every icon must carry painted pixels, and the string's must carry its bulbs'
        cream (senior review round 12)."""
        image = PropertiesPanel._get_object_type_icon(
            ObjectType.STRING_LIGHTS).pixmap(32, 32).toImage()
        painted = [image.pixelColor(x, y) for y in range(image.height())
                   for x in range(image.width()) if image.pixelColor(x, y).alpha() > 200]
        assert len(painted) > 20, "the Type dropdown shows a picture, not a blank icon"
        # cream (238, 225, 198), not plain white: red - blue = 40 on the bulbs, 0 on white
        assert any(c.red() > 200 and c.green() > 190 and 150 < c.blue() < 215
                   and c.red() - c.blue() > 25 for c in painted), \
            "its cream bulbs are in the picture"
