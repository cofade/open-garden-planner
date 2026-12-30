"""New Project dialog for creating projects with specified dimensions."""

from datetime import date

from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
)

from open_garden_planner.ui.operations.binding import bind_signal
from open_garden_planner.ui.widgets.unit_spin_box import LengthSpinBox


class NewProjectDialog(QDialog):
    """Dialog for creating a new project with specified canvas dimensions.

    Allows the user to specify width and height in meters, which are
    converted to centimeters for internal use.
    """

    # Default canvas size in meters
    DEFAULT_WIDTH_M = 50.0
    DEFAULT_HEIGHT_M = 30.0

    # Limits in meters
    MIN_SIZE_M = 1.0
    MAX_SIZE_M = 1000.0

    #: Emitted with ``(width_cm, height_cm)`` whenever a dimension changes (#1315).
    dimensions_changed = pyqtSignal(float, float)

    def __init__(
        self, parent: object = None, *, canvas_size_only: bool = False
    ) -> None:
        """Initialize the New Project dialog.

        Args:
            parent: Parent widget
            canvas_size_only: Show only the canvas-size fields (Edit > Canvas Size):
                hide the hint about resizing later and the unused garden-year group.
        """
        super().__init__(parent)
        self._canvas_size_only = canvas_size_only

        self.setWindowTitle(self.tr("New Project"))
        self.setModal(True)
        self.setMinimumWidth(350)

        self._setup_ui()

    def _setup_ui(self) -> None:
        """Set up the dialog UI."""
        layout = QVBoxLayout(self)

        # Canvas dimensions group
        dimensions_group = QGroupBox(self.tr("Canvas Dimensions"))
        dimensions_layout = QFormLayout(dimensions_group)

        # Width input
        width_layout = QHBoxLayout()
        self.width_spinbox = LengthSpinBox(value_unit_cm=100.0)
        self.width_spinbox.setRange(self.MIN_SIZE_M, self.MAX_SIZE_M)
        self.width_spinbox.setValue(self.DEFAULT_WIDTH_M)
        self.width_spinbox.setDecimals(1)
        self.width_spinbox.setSuffix(" m")
        self.width_spinbox.setMinimumWidth(120)
        width_layout.addWidget(self.width_spinbox)
        width_layout.addStretch()
        dimensions_layout.addRow(self.tr("Width:"), width_layout)

        # Height input
        height_layout = QHBoxLayout()
        self.height_spinbox = LengthSpinBox(value_unit_cm=100.0)
        self.height_spinbox.setRange(self.MIN_SIZE_M, self.MAX_SIZE_M)
        self.height_spinbox.setValue(self.DEFAULT_HEIGHT_M)
        self.height_spinbox.setDecimals(1)
        self.height_spinbox.setSuffix(" m")
        self.height_spinbox.setMinimumWidth(120)
        height_layout.addWidget(self.height_spinbox)
        height_layout.addStretch()
        dimensions_layout.addRow(self.tr("Height:"), height_layout)

        layout.addWidget(dimensions_group)

        # Connected after the initial values are set, so building the dialog
        # never emits a size change for its own defaults.
        bind_signal(
            self.width_spinbox.valueChanged,
            self._emit_dimensions_changed,
            op="set_canvas_size",
        )
        bind_signal(
            self.height_spinbox.valueChanged,
            self._emit_dimensions_changed,
            op="set_canvas_size",
        )

        # Garden year group
        self.year_group = QGroupBox(self.tr("Garden Year"))
        year_layout = QVBoxLayout(self.year_group)

        self._year_checkbox = QCheckBox(self.tr("Assign a year to this plan"))
        self._year_checkbox.setChecked(False)
        year_layout.addWidget(self._year_checkbox)

        year_spin_layout = QHBoxLayout()
        self._year_spinbox = QSpinBox()
        self._year_spinbox.setRange(2000, 2100)
        self._year_spinbox.setValue(date.today().year)
        self._year_spinbox.setMinimumWidth(100)
        self._year_spinbox.setEnabled(False)
        year_spin_layout.addWidget(self._year_spinbox)
        year_spin_layout.addStretch()
        year_layout.addLayout(year_spin_layout)

        bind_signal(
            self._year_checkbox.toggled,
            self._year_spinbox.setEnabled,
            view_only="Enables the year field.",
        )

        layout.addWidget(self.year_group)

        # Info label
        self.info_label = QLabel(
            self.tr("Tip: You can resize the canvas later from Edit > Canvas Size.")
        )
        self.info_label.setProperty("secondary", True)
        self.info_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.info_label)

        if self._canvas_size_only:
            self.year_group.setVisible(False)
            self.info_label.setVisible(False)

        # Add some spacing
        layout.addSpacing(10)

        # Dialog buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    @property
    def width_cm(self) -> float:
        """Get the canvas width in centimeters."""
        return self.width_spinbox.value() * 100.0

    @property
    def height_cm(self) -> float:
        """Get the canvas height in centimeters."""
        return self.height_spinbox.value() * 100.0

    @property
    def width_m(self) -> float:
        """Get the canvas width in meters."""
        return self.width_spinbox.value()

    @property
    def height_m(self) -> float:
        """Get the canvas height in meters."""
        return self.height_spinbox.value()

    @property
    def garden_year(self) -> int | None:
        """Get the selected garden year, or None if the year checkbox is unchecked."""
        if self._year_checkbox.isChecked():
            return self._year_spinbox.value()
        return None

    def _emit_dimensions_changed(self, _value: float = 0.0) -> None:
        """Announce the dialog's current size in centimetres for the live preview."""
        self.dimensions_changed.emit(self.width_cm, self.height_cm)

    def _apply_dimensions(self, width_m: float, height_m: float) -> None:
        """Set both fields without announcing a change (prefill is not an edit)."""
        with QSignalBlocker(self.width_spinbox), QSignalBlocker(self.height_spinbox):
            self.width_spinbox.setValue(width_m)
            self.height_spinbox.setValue(height_m)

    def set_dimensions_m(self, width_m: float, height_m: float) -> None:
        """Set the canvas dimensions in meters without emitting a change.

        Args:
            width_m: Width in meters
            height_m: Height in meters
        """
        self._apply_dimensions(width_m, height_m)

    def set_dimensions_cm(self, width_cm: float, height_cm: float) -> None:
        """Set the canvas dimensions in centimeters without emitting a change.

        Args:
            width_cm: Width in centimeters
            height_cm: Height in centimeters
        """
        self._apply_dimensions(width_cm / 100.0, height_cm / 100.0)
