"""Edit the plan's surroundings together, in either view."""

from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QWidget

from open_garden_planner.core.surroundings import MAX_ELEVATION_CM, Surroundings
from open_garden_planner.ui.operations.binding import bind_signal
from open_garden_planner.ui.widgets.unit_spin_box import LengthSpinBox


def surface_names() -> dict[str, str]:
    """The same localized names in Properties and in the editor."""
    return {
        "meadow": QCoreApplication.translate("SurroundingsDialog", "Meadow"),
        "paved": QCoreApplication.translate("SurroundingsDialog", "Paved / urban"),
        "gravel": QCoreApplication.translate("SurroundingsDialog", "Gravel / soil"),
    }


class SurroundingsDialog(QDialog):
    def __init__(self, value: Surroundings, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Surroundings"))
        form = QFormLayout(self)
        self.surface = QComboBox()
        for kind, name in surface_names().items():
            self.surface.addItem(name, kind)
        self.surface.setCurrentIndex(self.surface.findData(value.kind))
        form.addRow(self.tr("Outside the plot"), self.surface)

        self.height_field = LengthSpinBox(value_unit_cm=100.0)
        self.height_field.setDecimals(2 if value.elevation_cm % 1 == 0 else 6)
        self.height_field.setRange(0, MAX_ELEVATION_CM / 100)
        self.height_field.setSuffix(" m")
        self.height_field.setValue(value.elevation_cm / 100)
        self._original_cm = value.elevation_cm
        self._height_edited = False
        bind_signal(self.height_field.valueChanged, self._height_changed,
                    view_only="Track edits so a surface change preserves the exact height.")
        form.addRow(self.tr("Elevation above ground"), self.height_field)
        hint = QLabel(self.tr("Raise the plot to put a building beneath it in 3D."))
        hint.setWordWrap(True)
        hint.setProperty("secondary", True)
        form.addRow(hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        bind_signal(buttons.accepted, self.accept, op="set_surroundings")
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _height_changed(self, _value: float) -> None:
        self._height_edited = True

    @property
    def elevation_cm(self) -> float:
        # A material-only edit preserves precision beyond the displayed digits.
        if not self._height_edited:
            return self._original_cm
        # 0.29 m should compare equal to 29 cm from the agent or the file.
        return round(self.height_field.value() * 100, 10)
