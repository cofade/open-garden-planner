"""Plant database panel for displaying plant species metadata."""

import contextlib
import logging
from collections.abc import Callable
from copy import deepcopy
from datetime import date
from typing import Any, cast

from PyQt6.QtCore import (
    QCoreApplication,
    QDate,
    QObject,
    QSignalBlocker,
    Qt,
    QThread,
    pyqtSignal,
)
from PyQt6.QtGui import QShowEvent, QWheelEvent
from PyQt6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCalendarWidget,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDoubleSpinBox,
    QFormLayout,
    QGraphicsItem,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from open_garden_planner.core.growth_model import (
    SAMPLE_DERIVED,
    SAMPLE_FORECAST,
    SAMPLE_INTERPOLATED,
    SAMPLE_OBSERVED,
    SAMPLE_SPECIES,
    SAMPLE_TARGET,
    Dimension,
    current_height_from_metadata,
    current_spread_from_metadata,
    decimals_for_display_cm,
    has_growth_observations,
    normalize_plant_instance_growth,
    observations_for_dimension,
    planting_date_from_metadata,
    remove_observation,
    resolve_plant_display_size,
    target_height_from_metadata,
    target_spread_from_metadata,
    upsert_observation,
)
from open_garden_planner.core.i18n import format_short_date
from open_garden_planner.core.measurement_display import length_text, temperature_text
from open_garden_planner.core.object_types import ObjectType
from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.core.plant_cycle_label import plant_cycle_label
from open_garden_planner.core.sim_clock import MAX_PLAN_DATE, MIN_PLAN_DATE, plan_day_of
from open_garden_planner.core.unit_preference import UnitProfile
from open_garden_planner.core.units import LengthStyle, UnitSystem
from open_garden_planner.core.worker_lifecycle import retain_worker_until_finished
from open_garden_planner.models.plant_data import (
    FlowerType,
    PermacultureLayer,
    PlantCycle,
    PlantFunction,
    PlantSpeciesData,
    PollinationType,
    SunRequirement,
    WaterNeeds,
)
from open_garden_planner.services import get_plant_library
from open_garden_planner.ui.canvas.items.garden_item import note_plan_changed
from open_garden_planner.ui.date_fields import as_date_field
from open_garden_planner.ui.dialogs.growth_curve_dialog import (
    GrowthCurveDialog,
    GrowthCurvePreviewWidget,
)
from open_garden_planner.ui.edible_parts import display_edible_parts, parse_edible_parts
from open_garden_planner.ui.icons import get_icon
from open_garden_planner.ui.library_actions import toggle_favorite
from open_garden_planner.ui.operations.binding import bind_signal, declare_event
from open_garden_planner.ui.operations.context import library_context
from open_garden_planner.ui.operations.libraries import save_custom_plant
from open_garden_planner.ui.plant_species_assignment import plant_source_label
from open_garden_planner.ui.theme import set_text_role, theme_color
from open_garden_planner.ui.units_notifier import units_notifier
from open_garden_planner.ui.widgets.unit_spin_box import LengthSpinBox

logger = logging.getLogger(__name__)


def _qt_date(day: date) -> QDate:
    return QDate(day.year, day.month, day.day)


class _GrowthSizeSpinBox(LengthSpinBox):
    """Plant-size spinbox whose interactive step-down stays positive and monotonic in every unit system."""

    def stepBy(self, steps: int) -> None:
        if steps < 0:
            old = self.value()
            if old <= 0.0:
                return
            floor = min(1.0, old)
            with QSignalBlocker(self):
                super().stepBy(steps)
                # In metric, QDoubleSpinBox.stepBy skips valueChanged while blocked,
                # so read Qt's internal value directly; in imperial, LengthSpinBox.stepBy
                # routes through setValue() and updates self.value() (_exact).
                candidate = (
                    QDoubleSpinBox.value(self)
                    if self.unit_system() == UnitSystem.METRIC
                    else self.value()
                )
            clamped = max(floor, min(old, candidate))
            with QSignalBlocker(self):
                self.setValue(old)
            if clamped != old:
                self.setValue(clamped)
            return
        super().stepBy(steps)


class _PlanCalendar(QCalendarWidget):
    """Bound new calendar choices while the editor can display legacy dates."""

    def showEvent(self, event: QShowEvent | None) -> None:
        with QSignalBlocker(self):
            self.setDateRange(_qt_date(MIN_PLAN_DATE), _qt_date(MAX_PLAN_DATE))
        super().showEvent(event)


class ClickableDateEdit(QDateEdit):
    """A QDateEdit with a visible dropdown arrow for calendar popup.

    Uses the standard Qt approach with a dropdown button to open the calendar.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """Initialize the date edit."""
        super().__init__(parent)
        as_date_field(self, calendar=_PlanCalendar(self))
        self.setDateRange(_qt_date(MIN_PLAN_DATE), _qt_date(MAX_PLAN_DATE))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        # Make the line edit read-only
        line_edit = self.lineEdit()
        line_edit.setReadOnly(True)
        line_edit.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        # Set cursor to indicate clickability
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        # Initialize to today's date
        self.setDate(QDate.currentDate())

    def wheelEvent(self, event: QWheelEvent | None) -> None:
        # These are calendar selectors. Wheel gestures belong to the details
        # panel's scroll area, even when a date was the last focused control.
        declare_event("ClickableDateEdit.wheelEvent",
                      view_only="ignores the wheel so the details panel scrolls; no value changes")
        if event is not None:
            event.ignore()

    def set_stored_date(self, day: date | None) -> None:
        """Display old metadata faithfully; only new writes have clock bounds."""
        minimum = QDate(1, 1, 1) if self.specialValueText() else _qt_date(MIN_PLAN_DATE)
        maximum = _qt_date(MAX_PLAN_DATE)
        selected = _qt_date(day) if day is not None else (
            minimum if self.specialValueText() else QDate.currentDate())
        self.setDateRange(min(minimum, selected), max(maximum, selected))
        self.setDate(selected)


#: Edge of the plant drawing in the profile's 96 px tile, in logical pixels: the
#: tile less its border and a small margin.
_PROFILE_SPRITE_PX = 88


class _ThumbnailWorker(QThread):
    """Off-thread loader for plant profile thumbnails (US-G2, issue #765)."""

    thumbnail_ready = pyqtSignal(str, object)  # url, Path | None

    def __init__(self, url: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._url = url
        self._is_cancelled = False

    def cancel(self) -> None:
        """Mark the worker as cancelled so no signals are emitted."""
        self._is_cancelled = True

    def shutdown(self, timeout_ms: int = 100) -> None:
        """Cancel and detach/wait before widget teardown (PF-LIF-12)."""
        self.cancel()
        with contextlib.suppress(TypeError, RuntimeError):
            self.thumbnail_ready.disconnect()
        self.setParent(None)
        if self.isRunning():
            self.wait(timeout_ms)
            if self.isRunning():
                retain_worker_until_finished(self)

    def run(self) -> None:
        if self._is_cancelled:
            return
        from open_garden_planner.services.plant_api.thumbnail_loader import fetch_thumbnail

        path = fetch_thumbnail(self._url)
        if not self._is_cancelled:
            self.thumbnail_ready.emit(self._url, path)


class PlantDatabasePanel(QWidget):
    """Panel for displaying plant species information from the database.

    Shows botanical and growing information when a plant object is selected.
    Allows inline editing of all fields.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """Initialize the plant database panel.

        Args:
            parent: Parent widget
        """
        super().__init__(parent)
        self._current_plant_data: PlantSpeciesData | None = None
        self._current_plant_item: QGraphicsItem | None = None
        #: The packet whose germination temperature is on screen (#907), kept so
        #: a live unit switch can re-render it.
        self._current_seed_packet: Any | None = None
        units_notifier().profile_changed.connect(self._on_units_profile_changed)
        self._thumb_worker: _ThumbnailWorker | None = None
        self._command_manager = None
        # True while applying model values to widgets or building a command:
        # widget signals fired here must not create a nested command.
        self._in_commit = False
        # True after an undo/redo (stack_changed): the next set_selected_items
        # must refresh even a focused editor (#560). Ordinary notifications
        # keep protecting uncommitted typing.
        self._history_pending = False
        # Debounced notes commit: textChanged fires per keystroke, but undo
        # carries one committed edit (#559). The timer coalesces a typing run.
        self._pending_notes_value: str | None = None
        self._notes_has_pending = False
        # Coalescing handle (#559): consecutive valueChanged ticks of one spin
        # drag merge into this pending command instead of one undo entry per
        # tick. Cleared on selection change, history, or a non-spin commit.
        self._last_spin_cmd: Any = None
        # Spinbox that produced the pending command: only that widget may coalesce.
        self._last_spin_widget: Any = None
        from PyQt6.QtCore import QTimer as _QTimer

        self._notes_timer = _QTimer(self)
        self._notes_timer.setSingleShot(True)
        self._notes_timer.setInterval(800)
        self._notes_timer.timeout.connect(self._flush_pending_notes)

        from open_garden_planner.models.plant_lists import get_plant_list_store
        self._list_store = get_plant_list_store()
        self._list_store.changed.connect(self._update_favorite_button)

        self._setup_ui()
        for spin in self.findChildren(QDoubleSpinBox):
            bind_signal(
                spin.editingFinished,
                self._end_spin_gesture,
                view_only="Ends merging the spin's steps into one undo step; the spin's valueChanged writes.",
            )

    def set_command_manager(self, command_manager: Any) -> None:
        """Attach the shared undo stack; previous stack signals are detached."""
        try:
            if self._command_manager is not None:
                self._command_manager.before_history_navigation.disconnect(self.flush_pending_edits)
                with contextlib.suppress(Exception):
                    self._command_manager.history_navigated.disconnect(
                        self._on_history_changed
                    )
        except Exception:
            pass
        self._command_manager = command_manager
        if command_manager is not None:
            command_manager.before_history_navigation.connect(self.flush_pending_edits)
            with contextlib.suppress(Exception):
                command_manager.history_navigated.connect(self._on_history_changed)

    def _end_spin_gesture(self) -> None:
        self._last_spin_cmd = None
        self._last_spin_widget = None

    def flush_pending_edits(self) -> None:
        """Commit active input before save, navigation or document replacement."""
        if self._in_commit:
            return
        focused = QApplication.focusWidget()
        if focused is not None and self.isAncestorOf(focused):
            parent = focused.parentWidget()
            if isinstance(focused, QAbstractSpinBox):
                focused.interpretText()
            elif isinstance(focused, QLineEdit) and not isinstance(parent, QAbstractSpinBox):
                focused.editingFinished.emit()
            elif isinstance(parent, QAbstractSpinBox):
                parent.interpretText()
        self._flush_pending_notes()
        self._end_spin_gesture()

    def _on_history_changed(self) -> None:
        """Mark the next refresh as history-driven (#560).

        Connected to ``history_navigated`` (undo/redo only), never to the
        every-commit ``stack_changed`` — an own commit must not masquerade as
        a history transition and clobber the focused editor.
        """
        self._history_pending = True
        self._last_spin_cmd = None
        self._last_spin_widget = None

    def _setup_ui(self) -> None:
        """Set up the UI components."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 4, 2, 4)
        layout.setSpacing(8)

        # === PROFILE HEADER (US-G2, issue #317) ===
        self._profile_header = QWidget()
        # Wrapped labels need the height for the available width, rather than
        # a sizeHint cap. The scroll area's stretch gets surplus space (#905).
        header_policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        header_policy.setHeightForWidth(True)
        self._profile_header.setSizePolicy(header_policy)
        profile_layout = QHBoxLayout(self._profile_header)
        profile_layout.setContentsMargins(0, 0, 0, 0)
        profile_layout.setSpacing(8)

        # Thumbnail
        self._profile_thumbnail = QLabel()
        self._profile_thumbnail.setFixedSize(96, 96)
        self._profile_thumbnail.setStyleSheet(
            f"background-color: {theme_color('surface_alt')};"
            f" border: 1px solid {theme_color('border')};"
            " border-radius: 4px;"
        )
        self._profile_thumbnail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        profile_layout.addWidget(self._profile_thumbnail)

        # Text content
        profile_text = QVBoxLayout()
        profile_text.setSpacing(2)

        name_row = QHBoxLayout()
        name_row.setSpacing(4)
        name_row.setContentsMargins(0, 0, 0, 0)

        self._profile_name = QLabel()
        self._profile_name.setWordWrap(True)
        self._profile_name.setStyleSheet("font-weight: bold; font-size: 14px;")
        name_row.addWidget(self._profile_name, 1)

        self._favorite_btn = QToolButton()
        self._favorite_btn.setText("☆")
        self._favorite_btn.setToolTip(self.tr("Add to Favorites"))
        self._favorite_btn.setStyleSheet(
            "font-size: 16px; border: none; background: transparent; padding: 2px;"
        )
        self._favorite_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_signal(self._favorite_btn.clicked, self._on_toggle_favorite, op="set_favorite")
        name_row.addWidget(self._favorite_btn)

        profile_text.addLayout(name_row)

        self._profile_scientific = QLabel()
        self._profile_scientific.setWordWrap(True)
        set_text_role(self._profile_scientific, "hint")
        profile_text.addWidget(self._profile_scientific)

        self._profile_description = QLabel()
        self._profile_description.setWordWrap(True)
        set_text_role(self._profile_description, "secondary")
        profile_text.addWidget(self._profile_description)

        self._profile_source = QLabel()
        self._profile_source.setWordWrap(True)
        set_text_role(self._profile_source, "hint")
        profile_text.addWidget(self._profile_source)

        # Links row
        self._profile_links = QLabel()
        self._profile_links.setWordWrap(True)
        set_text_role(self._profile_links, "hint")
        self._profile_links.setOpenExternalLinks(True)
        profile_text.addWidget(self._profile_links)

        profile_text.addStretch()
        profile_layout.addLayout(profile_text)
        layout.addWidget(self._profile_header)

        # Button row at top
        button_layout = QHBoxLayout()
        button_layout.setSpacing(4)

        # Search button
        self.search_button = QPushButton(self.tr("Search"))
        self.search_button.setToolTip(self.tr("Search for plant species in online databases"))
        button_layout.addWidget(self.search_button)

        # Create custom plant button
        self.create_custom_button = QPushButton(self.tr("Create Custom"))
        self.create_custom_button.setToolTip(self.tr("Create a custom plant species entry"))
        bind_signal(
            self.create_custom_button.clicked,
            self._on_create_custom_plant,
            op="apply_custom_species",
        )
        button_layout.addWidget(self.create_custom_button)

        # Load from custom library button
        self.load_custom_button = QPushButton(self.tr("Load Custom"))
        self.load_custom_button.setToolTip(self.tr("Load a plant from your custom library"))
        bind_signal(
            self.load_custom_button.clicked,
            self._on_load_custom_plant,
            op="apply_custom_species",
        )
        button_layout.addWidget(self.load_custom_button)

        layout.addLayout(button_layout)

        # Scrollable area for plant info
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        #: The details viewport — exposed for the #905 layout test.
        self.details_scroll = scroll

        # Container for plant info
        self.info_widget = QWidget()
        self.info_widget.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self.info_layout = QVBoxLayout(self.info_widget)
        self.info_layout.setContentsMargins(2, 4, 2, 4)
        self.info_layout.setSpacing(4)

        # Info labels
        self.no_selection_label = QLabel(self.tr("Select a plant to view details"))
        self.no_selection_label.setWordWrap(True)
        self.no_selection_label.setProperty("secondary", True)
        self.no_selection_label.setStyleSheet("font-style: italic;")
        self.info_layout.addWidget(self.no_selection_label)

        # Form layout for plant details (hidden initially)
        self.details_form = QFormLayout()
        self.details_form.setSpacing(4)
        self.details_form.setContentsMargins(0, 0, 0, 0)
        # Make form fields expand to fill available width
        self.details_form.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow
        )
        self.details_form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.info_layout.addLayout(self.details_form)

        # Editable fields
        self._create_editable_fields()

        self.info_layout.addStretch()

        scroll.setWidget(self.info_widget)
        layout.addWidget(scroll, 1)

        # Initially hide details
        self._hide_details()

    def _create_editable_fields(self) -> None:
        """Create editable fields for displaying plant information.

        Fields are ordered logically for gardeners:
        1. Basic identity (common/scientific/family/variety)
        2. Plant characteristics (cycle)
        3. Care requirements (sun/water)
        4. Growth information (heights/spread)
        5. Edibility
        6. Hardiness
        7. Planting info
        8. Notes
        """
        from open_garden_planner.ui.widgets.trait_filters import trait_label

        self._trait_refreshers: list[tuple[QWidget, Callable[[PlantSpeciesData], None]]] = []
        self.layer_combo = QComboBox()
        for layer in (PermacultureLayer.UNKNOWN, *[v for v in PermacultureLayer if v != PermacultureLayer.UNKNOWN]):
            self.layer_combo.addItem(trait_label(layer.value), layer.value)
        bind_signal(
            self.layer_combo.currentIndexChanged,
            self._on_layer_changed,
            op="set_plant_details",
        )
        self.details_form.addRow(self.tr("Food-forest layer:"), self.layer_combo)
        self.functions_list = QListWidget()
        self.functions_list.setMaximumHeight(130)
        for function in PlantFunction:
            row = QListWidgetItem(trait_label(function.value))
            row.setData(Qt.ItemDataRole.UserRole, function.value)
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            row.setCheckState(Qt.CheckState.Unchecked)
            self.functions_list.addItem(row)
        bind_signal(
            self.functions_list.itemChanged,
            self._on_functions_changed,
            op="set_plant_details",
        )
        self.details_form.addRow(self.tr("Recorded functions:"), self.functions_list)
        self._register_refresh(self.layer_combo, self._refresh_layer)
        self._register_refresh(self.functions_list, self._refresh_functions)
        self.guild_label = QLabel()
        self.guild_label.setWordWrap(True)
        self.details_form.addRow(self.tr("Guild:"), self.guild_label)

        # === BASIC IDENTITY ===

        # Common name
        self.common_edit = QLineEdit()
        self.common_edit.setPlaceholderText(self.tr("Enter common name..."))
        self.common_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.common_edit.editingFinished.connect(self._on_field_changed)
        self.details_form.addRow(self.tr("Common Name:"), self.common_edit)

        # Scientific name
        self.scientific_edit = QLineEdit()
        self.scientific_edit.setPlaceholderText(self.tr("Enter scientific name..."))
        self.scientific_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.scientific_edit.editingFinished.connect(self._on_field_changed)
        self.details_form.addRow(self.tr("Scientific Name:"), self.scientific_edit)

        # Family
        self.family_edit = QLineEdit()
        self.family_edit.setPlaceholderText(self.tr("Enter plant family..."))
        self.family_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.family_edit.editingFinished.connect(self._on_field_changed)
        self.details_form.addRow(self.tr("Family:"), self.family_edit)

        # Variety/Cultivar (instance-specific)
        self.variety_edit = QLineEdit()
        self.variety_edit.setPlaceholderText(self.tr("Enter variety or cultivar..."))
        self.variety_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        bind_signal(
            self.variety_edit.editingFinished,
            self._on_instance_field_changed,
            op="set_plant_details",
        )
        self.details_form.addRow(self.tr("Variety:"), self.variety_edit)

        # === PLANT CHARACTERISTICS ===

        # Cycle (annual/perennial)
        self.cycle_combo = QComboBox()
        # Leading neutral entry so a species with no cycle data shows "—" rather
        # than being misrepresented as the first concrete option (#231).
        self.cycle_combo.addItem(self.tr("—"), PlantCycle.UNKNOWN.value)
        for item in PlantCycle:
            if item != PlantCycle.UNKNOWN:
                self.cycle_combo.addItem(plant_cycle_label(item), item.value)
        self.cycle_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.cycle_combo.currentIndexChanged.connect(self._on_field_changed)
        self.details_form.addRow(self.tr("Cycle:"), self.cycle_combo)

        # === REPRODUCTIVE CHARACTERISTICS ===

        # Flower Type (sexual system)
        self.flower_type_combo = QComboBox()
        flower_type_labels = {
            FlowerType.HERMAPHRODITE: self.tr("Hermaphrodite (perfect flowers)"),
            FlowerType.MONOECIOUS: self.tr("Monoecious (separate \u2642/\u2640 flowers)"),
            FlowerType.DIOECIOUS_MALE: self.tr("Dioecious Male (\u2642 only)"),
            FlowerType.DIOECIOUS_FEMALE: self.tr("Dioecious Female (\u2640 only)"),
        }
        self.flower_type_combo.addItem(self.tr("—"), FlowerType.UNKNOWN.value)
        for item in FlowerType:
            if item != FlowerType.UNKNOWN:
                label = flower_type_labels.get(item, item.value.replace("_", " ").title())
                self.flower_type_combo.addItem(label, item.value)
        self.flower_type_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.flower_type_combo.currentIndexChanged.connect(self._on_field_changed)
        self.details_form.addRow(self.tr("Flower Type:"), self.flower_type_combo)

        # Pollination Type (self-fertility)
        self.pollination_combo = QComboBox()
        pollination_labels = {
            PollinationType.SELF_FERTILE: self.tr("Self-fertile (no partner needed)"),
            PollinationType.PARTIALLY_SELF_FERTILE: self.tr("Partially self-fertile"),
            PollinationType.SELF_STERILE: self.tr("Self-sterile (needs partner)"),
            PollinationType.TRIPLOID: self.tr("Triploid (sterile pollen)"),
        }
        self.pollination_combo.addItem(self.tr("—"), PollinationType.UNKNOWN.value)
        for item in PollinationType:
            if item != PollinationType.UNKNOWN:
                label = pollination_labels.get(item, item.value.replace("_", " ").title())
                self.pollination_combo.addItem(label, item.value)
        self.pollination_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.pollination_combo.currentIndexChanged.connect(self._on_field_changed)
        self.details_form.addRow(self.tr("Pollination:"), self.pollination_combo)

        # === CARE REQUIREMENTS ===

        # Sun requirements
        self.sun_combo = QComboBox()
        sun_labels = {
            SunRequirement.FULL_SUN: self.tr("Full Sun"),
            SunRequirement.PARTIAL_SUN: self.tr("Partial Sun"),
            SunRequirement.PARTIAL_SHADE: self.tr("Partial Shade"),
            SunRequirement.FULL_SHADE: self.tr("Full Shade"),
        }
        self.sun_combo.addItem(self.tr("—"), SunRequirement.UNKNOWN.value)
        for item in SunRequirement:
            if item != SunRequirement.UNKNOWN:
                self.sun_combo.addItem(sun_labels.get(item, item.value), item.value)
        self.sun_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.sun_combo.currentIndexChanged.connect(self._on_field_changed)
        self.details_form.addRow(self.tr("Sun:"), self.sun_combo)

        # Water needs
        self.water_combo = QComboBox()
        water_labels = {
            WaterNeeds.LOW: self.tr("Low"),
            WaterNeeds.MEDIUM: self.tr("Medium"),
            WaterNeeds.HIGH: self.tr("High"),
        }
        self.water_combo.addItem(self.tr("—"), WaterNeeds.UNKNOWN.value)
        for item in WaterNeeds:
            if item != WaterNeeds.UNKNOWN:
                self.water_combo.addItem(water_labels.get(item, item.value), item.value)
        self.water_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.water_combo.currentIndexChanged.connect(self._on_field_changed)
        self.details_form.addRow(self.tr("Water:"), self.water_combo)

        # === GROWTH INFORMATION ===

        # Max Height
        self.max_height_spin = LengthSpinBox(LengthStyle.PLANT_SIZE)
        self.max_height_spin.setRange(0, 10000)
        self.max_height_spin.setSingleStep(10)
        self.max_height_spin.setDecimals(0)
        self.max_height_spin.setSuffix(" cm")
        # A non-empty special-value text is required to engage Qt's placeholder:
        # the minimum (0) is the "unset" sentinel, shown as "—" not "0 cm" (#231).
        self.max_height_spin.setSpecialValueText(self.tr("—"))
        self.max_height_spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.max_height_spin.valueChanged.connect(self._on_field_changed)
        self.details_form.addRow(self.tr("Max Height:"), self.max_height_spin)

        # Max Spread
        self.max_spread_spin = LengthSpinBox(LengthStyle.PLANT_SIZE)
        self.max_spread_spin.setRange(0, 10000)
        self.max_spread_spin.setSingleStep(10)
        self.max_spread_spin.setDecimals(0)
        self.max_spread_spin.setSuffix(" cm")
        self.max_spread_spin.setSpecialValueText(self.tr("—"))  # — when unset (#231)
        self.max_spread_spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.max_spread_spin.valueChanged.connect(self._on_field_changed)
        self.details_form.addRow(self.tr("Max Spread:"), self.max_spread_spin)

        # === PLAN-DATE SIZE & GROWTH CURVE (#1309) ===
        self._growth_form_start_row = self.details_form.rowCount()
        self.plan_date_size_header = QLabel(self.tr("Size at plan date:"))
        self.plan_date_size_header.setStyleSheet("font-weight: bold; margin-top: 4px;")
        self.details_form.addRow(self.plan_date_size_header)

        # Current Height (at plan date)
        height_row = QHBoxLayout()
        height_row.setSpacing(4)
        self.current_height_spin = _GrowthSizeSpinBox(LengthStyle.PLANT_SIZE)
        self.current_height_spin.setRange(0, 10000)
        self.current_height_spin.setSingleStep(10)
        self.current_height_spin.setDecimals(1)
        self.current_height_spin.setSuffix(" cm")
        self.current_height_spin.setKeyboardTracking(False)
        self.current_height_spin.setSpecialValueText(self.tr("—"))  # — when unset (#231)
        self.current_height_spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        bind_signal(
            self.current_height_spin.valueChanged,
            self._on_current_height_changed,
            op="set_plant_details",
        )
        bind_signal(
            self.current_height_spin.editingFinished,
            self._on_current_size_editing_finished,
            view_only="Restores the displayed measurement if the user typed 0 into the spinbox.",
        )
        height_row.addWidget(self.current_height_spin, 1)
        self.current_height_status = QLabel("")
        self.current_height_status.setProperty("secondary", True)
        self.current_height_status.setStyleSheet("font-size: 8pt;")
        height_row.addWidget(self.current_height_status)
        self.clear_current_height_btn = QToolButton()
        self.clear_current_height_btn.setToolTip(
            self.tr("Remove height measurement on this date / revert to automatic")
        )
        bind_signal(
            self.clear_current_height_btn.clicked,
            lambda: self._on_clear_current_dimension("height"),
            op="set_plant_details",
        )
        height_row.addWidget(self.clear_current_height_btn)
        self.details_form.addRow(self.tr("Height:"), height_row)
        self.height_override_notice = QLabel("")
        self.height_override_notice.setProperty("secondary", True)
        self.height_override_notice.setStyleSheet("font-size: 8pt;")
        self.height_override_notice.setWordWrap(True)
        self.height_override_notice.setVisible(False)
        self.details_form.addRow("", self.height_override_notice)

        # Current Spread (at plan date)
        spread_row = QHBoxLayout()
        spread_row.setSpacing(4)
        self.current_spread_spin = _GrowthSizeSpinBox(LengthStyle.PLANT_SIZE)
        self.current_spread_spin.setRange(0, 10000)
        self.current_spread_spin.setSingleStep(10)
        self.current_spread_spin.setDecimals(1)
        self.current_spread_spin.setSuffix(" cm")
        self.current_spread_spin.setKeyboardTracking(False)
        self.current_spread_spin.setSpecialValueText(self.tr("—"))  # — when unset (#231)
        self.current_spread_spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        bind_signal(
            self.current_spread_spin.valueChanged,
            self._on_current_spread_changed,
            op="set_plant_details",
        )
        bind_signal(
            self.current_spread_spin.editingFinished,
            self._on_current_size_editing_finished,
            view_only="Restores the displayed measurement if the user typed 0 into the spinbox.",
        )
        spread_row.addWidget(self.current_spread_spin, 1)
        self.current_spread_status = QLabel("")
        self.current_spread_status.setProperty("secondary", True)
        self.current_spread_status.setStyleSheet("font-size: 8pt;")
        spread_row.addWidget(self.current_spread_status)
        self.clear_current_spread_btn = QToolButton()
        self.clear_current_spread_btn.setToolTip(
            self.tr("Remove spread measurement on this date / revert to automatic")
        )
        bind_signal(
            self.clear_current_spread_btn.clicked,
            lambda: self._on_clear_current_dimension("spread"),
            op="set_plant_details",
        )
        spread_row.addWidget(self.clear_current_spread_btn)
        self.details_form.addRow(self.tr("Spread:"), spread_row)

        # Optional Pruning / Target Height Cap
        target_h_row = QHBoxLayout()
        target_h_row.setSpacing(4)
        self.target_height_spin = _GrowthSizeSpinBox(LengthStyle.PLANT_SIZE)
        self.target_height_spin.setRange(0, 10000)
        self.target_height_spin.setSingleStep(10)
        self.target_height_spin.setDecimals(1)
        self.target_height_spin.setSuffix(" cm")
        self.target_height_spin.setKeyboardTracking(False)
        self.target_height_spin.setSpecialValueText(self.tr("Auto"))
        self.target_height_spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        bind_signal(
            self.target_height_spin.valueChanged,
            self._on_target_height_changed,
            op="set_plant_details",
        )
        target_h_row.addWidget(self.target_height_spin, 1)
        self.clear_target_height_btn = QToolButton()
        self.clear_target_height_btn.setToolTip(self.tr("Reset height cap to species maximum"))
        bind_signal(
            self.clear_target_height_btn.clicked,
            lambda: self._on_clear_target_dimension("height"),
            op="set_plant_details",
        )
        target_h_row.addWidget(self.clear_target_height_btn)
        self.details_form.addRow(self.tr("Pruning Max H:"), target_h_row)

        # Optional Pruning / Target Spread Cap
        target_w_row = QHBoxLayout()
        target_w_row.setSpacing(4)
        self.target_spread_spin = _GrowthSizeSpinBox(LengthStyle.PLANT_SIZE)
        self.target_spread_spin.setRange(0, 10000)
        self.target_spread_spin.setSingleStep(10)
        self.target_spread_spin.setDecimals(1)
        self.target_spread_spin.setSuffix(" cm")
        self.target_spread_spin.setKeyboardTracking(False)
        self.target_spread_spin.setSpecialValueText(self.tr("Auto"))
        self.target_spread_spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        bind_signal(
            self.target_spread_spin.valueChanged,
            self._on_target_spread_changed,
            op="set_plant_details",
        )
        target_w_row.addWidget(self.target_spread_spin, 1)
        self.clear_target_spread_btn = QToolButton()
        self.clear_target_spread_btn.setToolTip(self.tr("Reset spread cap to species maximum"))
        self.refresh_theme_icons()
        bind_signal(
            self.clear_target_spread_btn.clicked,
            lambda: self._on_clear_target_dimension("spread"),
            op="set_plant_details",
        )
        target_w_row.addWidget(self.clear_target_spread_btn)
        self.details_form.addRow(self.tr("Pruning Max W:"), target_w_row)

        # Growth curve preview sparkline + interactive editor trigger
        curve_box = QWidget()
        curve_layout = QVBoxLayout(curve_box)
        curve_layout.setContentsMargins(0, 2, 0, 2)
        curve_layout.setSpacing(4)
        self.growth_curve_preview = GrowthCurvePreviewWidget()
        bind_signal(
            self.growth_curve_preview.clicked,
            self._on_edit_growth_curve,
            view_only="Opens the growth curve editor dialog; OK commits via set_plant_details.",
        )
        curve_layout.addWidget(self.growth_curve_preview)
        self.edit_growth_curve_btn = QPushButton(self.tr("Edit Growth Curve..."))
        bind_signal(
            self.edit_growth_curve_btn.clicked,
            self._on_edit_growth_curve,
            view_only="Opens the growth curve editor dialog; OK commits via set_plant_details.",
        )
        curve_layout.addWidget(self.edit_growth_curve_btn)
        self.details_form.addRow(self.tr("Growth Curve:"), curve_box)
        self._growth_form_end_row = self.details_form.rowCount()

        # === EDIBILITY ===

        # Edible (simple checkbox)
        self.edible_checkbox = QCheckBox()
        self.edible_checkbox.stateChanged.connect(self._on_field_changed)
        self.details_form.addRow(self.tr("Edible:"), self.edible_checkbox)

        # Edible parts
        self.edible_parts_edit = QLineEdit()
        self.edible_parts_edit.setPlaceholderText(self.tr("e.g., fruit, leaves, roots..."))
        self.edible_parts_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.edible_parts_edit.editingFinished.connect(self._on_field_changed)
        self.details_form.addRow(self.tr("Edible Parts:"), self.edible_parts_edit)

        # === HARDINESS ===

        # Hardiness zones (min/max on same row)
        hardiness_layout = QHBoxLayout()
        hardiness_layout.setSpacing(4)

        # Min zone
        min_label = QLabel(self.tr("Min:"))
        hardiness_layout.addWidget(min_label)

        self.hardiness_min_spin = QDoubleSpinBox()
        self.hardiness_min_spin.setRange(0, 13)
        self.hardiness_min_spin.setSingleStep(1)
        self.hardiness_min_spin.setDecimals(0)
        self.hardiness_min_spin.setSpecialValueText(self.tr("—"))  # — when unset (#231)
        self.hardiness_min_spin.setMinimumWidth(60)  # Ensure arrows are visible
        self.hardiness_min_spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.hardiness_min_spin.valueChanged.connect(self._on_field_changed)
        hardiness_layout.addWidget(self.hardiness_min_spin, 1)  # stretch factor 1

        # Max zone
        max_label = QLabel(self.tr("Max:"))
        hardiness_layout.addWidget(max_label)

        self.hardiness_max_spin = QDoubleSpinBox()
        self.hardiness_max_spin.setRange(0, 13)
        self.hardiness_max_spin.setSingleStep(1)
        self.hardiness_max_spin.setDecimals(0)
        self.hardiness_max_spin.setSpecialValueText(self.tr("—"))  # — when unset (#231)
        self.hardiness_max_spin.setMinimumWidth(60)  # Ensure arrows are visible
        self.hardiness_max_spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.hardiness_max_spin.valueChanged.connect(self._on_field_changed)
        hardiness_layout.addWidget(self.hardiness_max_spin, 1)  # stretch factor 1

        self.details_form.addRow(self.tr("Hardiness:"), hardiness_layout)

        # === SOIL REQUIREMENTS (US-12.10d) ===
        # pH window — used by SoilService.get_mismatched_plants to decide whether
        # the bed's soil pH is acceptable for this plant. Empty (0.0) = unknown.

        ph_layout = QHBoxLayout()
        ph_layout.setSpacing(4)
        ph_layout.addWidget(QLabel(self.tr("Min:")))
        self.ph_min_spin = QDoubleSpinBox()
        self.ph_min_spin.setRange(0.0, 14.0)
        self.ph_min_spin.setSingleStep(0.1)
        self.ph_min_spin.setDecimals(1)
        self.ph_min_spin.setSpecialValueText(self.tr("—"))  # — when 0.0 (= unknown) (#231)
        self.ph_min_spin.setMinimumWidth(60)
        self.ph_min_spin.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.ph_min_spin.valueChanged.connect(self._on_field_changed)
        ph_layout.addWidget(self.ph_min_spin, 1)

        ph_layout.addWidget(QLabel(self.tr("Max:")))
        self.ph_max_spin = QDoubleSpinBox()
        self.ph_max_spin.setRange(0.0, 14.0)
        self.ph_max_spin.setSingleStep(0.1)
        self.ph_max_spin.setDecimals(1)
        self.ph_max_spin.setSpecialValueText(self.tr("—"))  # — when unset (#231)
        self.ph_max_spin.setMinimumWidth(60)
        self.ph_max_spin.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.ph_max_spin.valueChanged.connect(self._on_field_changed)
        ph_layout.addWidget(self.ph_max_spin, 1)

        self.details_form.addRow(self.tr("pH range:"), ph_layout)

        # Per-nutrient demand (US-12.10d). Each combo's userData carries the
        # canonical string ("high"/"medium"/"low"/"fixer") or None for unknown.
        self.n_demand_combo = self._make_demand_combo()
        self.details_form.addRow(self.tr("N demand:"), self.n_demand_combo)
        self.p_demand_combo = self._make_demand_combo()
        self.details_form.addRow(self.tr("P demand:"), self.p_demand_combo)
        self.k_demand_combo = self._make_demand_combo()
        self.details_form.addRow(self.tr("K demand:"), self.k_demand_combo)

        # Legacy combined demand (US-10.5) — kept for crop rotation. When the
        # individual N/P/K demands are unset, get_mismatched_plants falls back
        # to this value via _effective_demand("heavy"→all-high, etc.).
        self.nutrient_demand_combo = QComboBox()
        for label_key, value in (
            (self.tr("—"), None),
            (self.tr("Heavy feeder"), "heavy"),
            (self.tr("Medium feeder"), "medium"),
            (self.tr("Light feeder"), "light"),
            (self.tr("Fixer (legume)"), "fixer"),
        ):
            self.nutrient_demand_combo.addItem(label_key, value)
        self.nutrient_demand_combo.currentIndexChanged.connect(self._on_field_changed)
        self.details_form.addRow(
            self.tr("Overall demand:"), self.nutrient_demand_combo
        )

        # === PLANTING INFO ===

        # Planting Date with age display (instance-specific)
        planting_layout = QHBoxLayout()
        planting_layout.setSpacing(4)

        self.planting_date_edit = ClickableDateEdit()
        self.planting_date_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        # Date is already initialized to minimum date in __init__, shows as empty
        bind_signal(
            self.planting_date_edit.dateChanged,
            self._on_planting_date_changed,
            op="set_plant_details",
        )
        planting_layout.addWidget(self.planting_date_edit, 1)

        # Age label (calculated from planting date)
        self.age_label = QLabel("")
        self.age_label.setProperty("secondary", True)
        self.age_label.setStyleSheet("font-style: italic;")
        planting_layout.addWidget(self.age_label)

        self.details_form.addRow(self.tr("Planted:"), planting_layout)

        removal_layout = QHBoxLayout()
        self.removal_date_edit = ClickableDateEdit()
        self.removal_date_edit.setSpecialValueText(self.tr("Not removed"))
        self.removal_date_edit.set_stored_date(None)
        bind_signal(
            self.removal_date_edit.dateChanged,
            self._on_removal_date_changed,
            op="set_plant_details",
        )
        removal_layout.addWidget(self.removal_date_edit, 1)
        self.clear_removal_button = QToolButton()
        self.clear_removal_button.setText(self.tr("Clear"))
        bind_signal(
            self.clear_removal_button.clicked,
            lambda: self.removal_date_edit.setDate(self.removal_date_edit.minimumDate()),
            op="set_plant_details",
        )
        removal_layout.addWidget(self.clear_removal_button)
        self.details_form.addRow(self.tr("Removed on:"), removal_layout)

        # === NOTES ===

        # Notes (instance-specific)
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setPlaceholderText(self.tr("Notes about this plant..."))
        self.notes_edit.setMaximumHeight(60)
        self.notes_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.notes_edit.textChanged.connect(self._on_notes_changed)
        self.details_form.addRow(self.tr("Notes:"), self.notes_edit)

        # === CUSTOM FIELDS ===

        # Custom fields container
        self.custom_fields_widget = QWidget()
        self.custom_fields_layout = QVBoxLayout(self.custom_fields_widget)
        self.custom_fields_layout.setContentsMargins(0, 0, 0, 0)
        self.custom_fields_layout.setSpacing(4)

        # Add custom field button
        add_field_btn = QPushButton(self.tr("+ Add Field"))
        add_field_btn.setToolTip(self.tr("Add a custom metadata field"))
        bind_signal(
            add_field_btn.clicked,
            self._on_add_custom_field,
            view_only="Adds an empty custom-field row; the row's own edits write.",
        )
        self.custom_fields_layout.addWidget(add_field_btn)

        self.details_form.addRow(self.tr("Custom:"), self.custom_fields_widget)

        # === SEED PACKET LINK (US-9.6) ===
        seed_link_widget = QWidget()
        seed_link_vbox = QVBoxLayout(seed_link_widget)
        seed_link_vbox.setContentsMargins(0, 0, 0, 0)
        seed_link_vbox.setSpacing(2)

        self.seed_packet_combo = QComboBox()
        self.seed_packet_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        bind_signal(
            self.seed_packet_combo.currentIndexChanged,
            self._on_seed_packet_changed,
            op="set_plant_details",
        )
        seed_link_vbox.addWidget(self.seed_packet_combo)

        self.seed_packet_info_lbl = QLabel()
        self.seed_packet_info_lbl.setWordWrap(True)
        self.seed_packet_info_lbl.setStyleSheet("font-size: 8pt;")
        seed_link_vbox.addWidget(self.seed_packet_info_lbl)

        self.details_form.addRow(self.tr("Seed Packet:"), seed_link_widget)

    def _make_demand_combo(self) -> QComboBox:
        """Build a NPK-demand combobox (US-12.10d)."""
        combo = QComboBox()
        for label, value in (
            (self.tr("—"), None),
            (self.tr("High"), "high"),
            (self.tr("Medium"), "medium"),
            (self.tr("Low"), "low"),
            (self.tr("Fixer"), "fixer"),
        ):
            combo.addItem(label, value)
        combo.currentIndexChanged.connect(self._on_field_changed)
        return combo

    @staticmethod
    def _set_combo_data(combo: QComboBox, value: object) -> None:
        """Select the combo entry whose userData matches ``value`` (None-safe)."""
        combo.blockSignals(True)
        for idx in range(combo.count()):
            if combo.itemData(idx) == value:
                combo.setCurrentIndex(idx)
                break
        else:
            combo.setCurrentIndex(0)  # Fall back to "—"
        combo.blockSignals(False)

    def _on_field_changed(self) -> None:
        """Handle field value changes - one committed edit, one undo step (#559, #1168).

        The edited record is saved to the custom-plant library first (an app-wide store,
        not undoable), then applied to the plant through the agent's
        ``apply_custom_species``, which builds the panel's ``PlantSpeciesEditCommand``:
        the species dict and the footprint undo together. A spin drag's ticks still merge
        into ONE step (``merge_into_last``).
        """
        if not self._current_plant_item or not self._current_plant_data:
            return
        if self._in_commit:
            return
        signature = self._species_form_signature()
        if signature == getattr(self, "_committed_species_form", None):
            return

        # Update the PlantSpeciesData object
        self._current_plant_data.common_name = self.common_edit.text().strip() or ""
        self._current_plant_data.scientific_name = (
            self.scientific_edit.text().strip() or "Unknown"
        )
        self._current_plant_data.family = self.family_edit.text().strip() or ""

        # Enums from combo boxes
        cycle_val = self.cycle_combo.currentData()
        if cycle_val:
            self._current_plant_data.cycle = PlantCycle(cycle_val)

        flower_type_val = self.flower_type_combo.currentData()
        if flower_type_val:
            self._current_plant_data.flower_type = FlowerType(flower_type_val)

        pollination_val = self.pollination_combo.currentData()
        if pollination_val:
            self._current_plant_data.pollination_type = PollinationType(pollination_val)

        sun_val = self.sun_combo.currentData()
        if sun_val:
            self._current_plant_data.sun_requirement = SunRequirement(sun_val)

        water_val = self.water_combo.currentData()
        if water_val:
            self._current_plant_data.water_needs = WaterNeeds(water_val)

        # Numbers from spinboxes
        max_height = self.max_height_spin.value()
        self._current_plant_data.max_height_cm = max_height if max_height > 0 else None

        max_spread = self.max_spread_spin.value()
        self._current_plant_data.max_spread_cm = max_spread if max_spread > 0 else None

        hardiness_min = self.hardiness_min_spin.value()
        self._current_plant_data.hardiness_zone_min = (
            int(hardiness_min) if hardiness_min > 0 else None
        )

        hardiness_max = self.hardiness_max_spin.value()
        self._current_plant_data.hardiness_zone_max = (
            int(hardiness_max) if hardiness_max > 0 else None
        )

        # Boolean from checkbox
        self._current_plant_data.edible = self.edible_checkbox.isChecked()

        # Edible parts (comma-separated list)
        self._current_plant_data.edible_parts = parse_edible_parts(
            self.edible_parts_edit.text(), self._current_plant_data.edible_parts
        )

        # Soil requirements (US-12.10d)
        ph_min_val = self.ph_min_spin.value()
        self._current_plant_data.ph_min = ph_min_val if ph_min_val > 0.0 else None
        ph_max_val = self.ph_max_spin.value()
        self._current_plant_data.ph_max = ph_max_val if ph_max_val > 0.0 else None
        self._current_plant_data.n_demand = self.n_demand_combo.currentData()
        self._current_plant_data.p_demand = self.p_demand_combo.currentData()
        self._current_plant_data.k_demand = self.k_demand_combo.currentData()
        self._current_plant_data.nutrient_demand = (
            self.nutrient_demand_combo.currentData()
        )

        # Save the edited record to the custom-plant library first (an app-wide store,
        # not undoable, #559), then give the plant that record through the agent's
        # apply_custom_species, which builds the panel's PlantSpeciesEditCommand (#1168).
        if not hasattr(self._current_plant_item, "metadata"):
            return
        custom_context = library_context(self)
        plant_id = ""
        try:
            if self._current_plant_data.data_source == "custom":
                # Already a custom plant - update it in the library (a record with no id,
                # or one the library no longer holds, becomes a new record below)
                plant_id = self._current_plant_data.source_id
                if plant_id and custom_context.plant_library.get_plant(plant_id) is not None:
                    save_custom_plant(
                        custom_context, plant_id=plant_id,
                        fields=self._current_plant_data.to_dict(), trusted=True,
                    )
                else:
                    plant_id = ""
            if not plant_id:
                # A bundled/API record, or a custom one with no library id: create it
                self._current_plant_data.data_source = "custom"
                plant_id = save_custom_plant(
                    custom_context, fields=self._current_plant_data.to_dict(),
                    trusted=True,
                )["plant_id"]
                self._current_plant_data.source_id = plant_id
        except OperationRefused as refused:
            from open_garden_planner.ui.library_actions import show_library_save_error

            if not show_library_save_error(refused, self):
                logger.warning("Custom plant not saved: %s", refused)
            return
        if not plant_id:
            return

        from PyQt6.QtWidgets import QAbstractSpinBox

        from open_garden_planner.core.commands import PlantSpeciesEditCommand
        from open_garden_planner.ui.operations.context import in_plan_scene, item_context
        from open_garden_planner.ui.operations.libraries import (
            apply_custom_species,
            custom_species_edit_command,
            species_edit_values,
        )

        item = self._current_plant_item
        sender = self.sender()
        spin = sender if isinstance(sender, QAbstractSpinBox) else None
        manager = self._command_manager
        pending = self._last_spin_cmd
        merge_into_last = bool(
            spin is not None
            and isinstance(pending, PlantSpeciesEditCommand)
            and manager is not None
            and manager.peek_undo() is pending
            and getattr(pending, "_item", None) is item
            and self._last_spin_widget is spin
        )
        applied = False
        if not in_plan_scene(item):
            # A plant in no plan (a loose item a test builds): no plan to write, so the
            # same builder is applied to it directly, as the panel always did. Read the
            # saved library record, not the panel's older snapshot, so a recipe the
            # library kept is not lost (#1040 senior review).
            record = custom_context.plant_library.get_plant(plant_id)
            old, new = species_edit_values(
                item,
                record.to_dict() if record is not None else self._current_plant_data.to_dict(),
            )
            if old is None or old != new:
                custom_species_edit_command(item, old, new).execute()
            applied = True
        else:
            context = item_context(self, item, manager)
            if context is None:
                return
            try:
                apply_custom_species(
                    context, item_id=str(item.item_id), plant_id=plant_id,
                    merge_into_last=merge_into_last, allow_constrained=True,
                    allow_group_member=True,
                )
            except OperationRefused as refused:
                if refused.code != "unchanged":
                    logger.warning("Plant species not applied: %s", refused)
                return
            top = manager.peek_undo() if manager is not None else None
            if isinstance(top, PlantSpeciesEditCommand):
                self._last_spin_cmd = top if spin is not None else None
                self._last_spin_widget = spin
            else:
                self._last_spin_cmd = None
                self._last_spin_widget = None
            applied = True
        if applied:
            # Keep the panel's model in step with the committed record (the library write
            # may have stamped a new custom id) without touching the widgets.
            data = item.metadata.get("plant_species")
            if isinstance(data, dict):
                with contextlib.suppress(KeyError, ValueError):
                    self._current_plant_data = PlantSpeciesData.from_dict(data)
            self._committed_species_form = signature

    def _species_form_signature(self) -> tuple:
        """Read only editable values, before library identity conversion."""
        widgets = (
            self.common_edit, self.scientific_edit, self.family_edit,
            self.cycle_combo, self.flower_type_combo, self.pollination_combo,
            self.sun_combo, self.water_combo, self.max_height_spin, self.max_spread_spin,
            self.hardiness_min_spin, self.hardiness_max_spin, self.edible_checkbox,
            self.edible_parts_edit, self.ph_min_spin, self.ph_max_spin,
            self.n_demand_combo, self.p_demand_combo, self.k_demand_combo,
            self.nutrient_demand_combo,
        )
        values: list[Any] = []
        for widget in widgets:
            if isinstance(widget, QComboBox):
                values.append(widget.currentData())
            elif isinstance(widget, QDoubleSpinBox):
                values.append(widget.value())
            elif isinstance(widget, QCheckBox):
                values.append(widget.isChecked())
            else:
                values.append(widget.text())
        return tuple(values)

    def _on_instance_field_changed(self) -> None:
        """Handle variety field change."""
        if not self._current_plant_item:
            return
        variety = self.variety_edit.text().strip() or None
        self._update_instance_metadata("variety_cultivar", variety)

    def _on_planting_date_changed(self) -> None:
        """Handle planting date change."""
        if not self._current_plant_item:
            return
        d = self.planting_date_edit.date()
        # Save the selected date
        value = d.toPyDate().isoformat()
        self._change_lifetime_date("planting_date", value)

    def _on_removal_date_changed(self) -> None:
        day = self.removal_date_edit.date()
        value = None if day == self.removal_date_edit.minimumDate() else day.toPyDate().isoformat()
        self._change_lifetime_date("removal_date", value)

    def _change_lifetime_date(self, field: str, value: str | None) -> None:
        if self._current_plant_item is None:
            return
        from open_garden_planner.ui.plant_lifetime import change_lifetime_date

        item = self._current_plant_item
        try:
            change_lifetime_date(item, field, value)
        except ValueError:
            QMessageBox.warning(self, self.tr("Invalid plant dates"),
                                self.tr("Choose dates between {min} and {max}. Removal must be after planting.").format(
                                    min=MIN_PLAN_DATE.isoformat(), max=MAX_PLAN_DATE.isoformat()))
        if self._current_plant_item is item:
            self._refresh_lifetime_dates(item)

    def _refresh_lifetime_dates(self, item: QGraphicsItem) -> None:
        from open_garden_planner.core.plan_timeline import instance_date

        removed = instance_date(getattr(item, "metadata", None), "removal_date")
        planted = instance_date(getattr(item, "metadata", None), "planting_date")
        self.planting_date_edit.blockSignals(True)
        self.planting_date_edit.set_stored_date(planted)
        self.planting_date_edit.blockSignals(False)
        self.removal_date_edit.blockSignals(True)
        self.removal_date_edit.set_stored_date(removed)
        self.removal_date_edit.blockSignals(False)
        self._update_age_label(planted)

    def refresh_plan_date(self) -> None:
        """Re-derive the age label and plan-date growth controls after the plan's day moved (#859, #1309)."""
        item = self._current_plant_item
        if item is None:
            return
        from open_garden_planner.core.plan_timeline import instance_date

        self._update_age_label(instance_date(getattr(item, "metadata", None), "planting_date"))
        self._refresh_growth_section(item)

    def _update_age_label(self, planting_date: date | None) -> None:
        """Update the age label based on planting date.

        Args:
            planting_date: The planting date to calculate age from
        """
        if not planting_date:
            self.age_label.setText("")
            return

        # The plant's age follows the PLAN's day (#859): the canvas and 3D grow
        # it at that date, so a wall-clock age would contradict the tree drawn
        # beside the label. A panel with no scene reads the wall date.
        item = self._current_plant_item
        today = plan_day_of(item.scene() if item is not None else None)
        if planting_date > today:
            self.age_label.setText(self.tr("(future)"))
            return

        # Calculate age
        delta = today - planting_date
        days = delta.days

        if days < 30:
            self.age_label.setText(self.tr("({days} days)").format(days=days))
        elif days < 365:
            months = days // 30
            self.age_label.setText(self.tr("({months} mo)").format(months=months))
        else:
            years = days // 365
            remaining_months = (days % 365) // 30
            if remaining_months > 0:
                self.age_label.setText(self.tr("({years}y {remaining_months}mo)").format(years=years, remaining_months=remaining_months))
            else:
                self.age_label.setText(self.tr("({years}y)").format(years=years))

    def _refresh_growth_section(self, plant_item: QGraphicsItem) -> None:
        """Populate plan-date size fields, status badges, pruning caps and curve sparkline."""
        meta = getattr(plant_item, "metadata", None)
        meta_dict = meta if isinstance(meta, dict) else {}
        species = meta_dict.get("plant_species")
        species_dict = species if isinstance(species, dict) else {}
        object_type = getattr(plant_item, "object_type", None)
        type_name = getattr(object_type, "name", "")
        day = plan_day_of(plant_item.scene() if plant_item is not None else None)

        self.plan_date_size_header.setText(
            self.tr("Size on {date}:").format(date=format_short_date(day))
        )

        status_labels = {
            SAMPLE_OBSERVED: self.tr("measured"),
            SAMPLE_INTERPOLATED: self.tr("curve"),
            SAMPLE_FORECAST: self.tr("forecast"),
            SAMPLE_DERIVED: self.tr("auto"),
        }

        planted = planting_date_from_metadata(meta_dict)
        has_dated_curve = bool(planted is not None or has_growth_observations(meta_dict))
        radius = getattr(plant_item, "radius", None)
        fallback_spread = (
            float(radius) * 2.0
            if isinstance(radius, (int, float)) and radius > 0
            else None
        )
        resolved = resolve_plant_display_size(
            species_dict,
            meta_dict,
            day,
            type_name,
            fallback_spread_cm=fallback_spread,
        )

        for dim, spin, status_lbl, clear_btn, res_val, res_src in (
            (
                "height",
                self.current_height_spin,
                self.current_height_status,
                self.clear_current_height_btn,
                resolved.height_cm,
                resolved.height_source,
            ),
            (
                "spread",
                self.current_spread_spin,
                self.current_spread_status,
                self.clear_current_spread_btn,
                resolved.spread_cm,
                resolved.spread_source,
            ),
        ):
            direct_obs = dict(observations_for_dimension(meta_dict, dim))
            has_direct_on_day = day in direct_obs
            legacy_val = (
                current_height_from_metadata(meta_dict)
                if dim == "height"
                else current_spread_from_metadata(meta_dict)
            )

            spin.blockSignals(True)
            if res_src == SAMPLE_DERIVED and res_val is not None:
                # Explicitly show the derived value rather than silently jumping on 0 (#1309).
                spin.setDecimals(1)
                spin.setSpecialValueText(
                    self.tr("Auto (~{size})").format(
                        size=length_text(res_val, style=LengthStyle.PLANT_SIZE)
                    )
                )
                spin.setValue(0.0)
                spin.setToolTip(
                    self.tr(
                        "Derived proportionally from the other dimension. Enter a value to set an explicit measurement."
                    )
                )
            elif (
                res_src in (SAMPLE_OBSERVED, SAMPLE_INTERPOLATED, SAMPLE_FORECAST)
                and res_val is not None
            ):
                spin.setDecimals(decimals_for_display_cm(float(res_val), default=1))
                spin.setSpecialValueText(self.tr("—"))
                spin.setValue(float(res_val))
                if not has_dated_curve and legacy_val is not None:
                    spin.setToolTip(self.tr("Measured static size."))
                elif res_src == SAMPLE_OBSERVED:
                    spin.setToolTip(
                        self.tr("Measured on this date.")
                        if has_direct_on_day
                        else self.tr("Measured static size.")
                    )
                else:
                    spin.setToolTip(
                        self.tr(
                            "Projected by the growth curve for this date. Edit to record a measurement on this date."
                        )
                    )
            elif res_src in (SAMPLE_TARGET, SAMPLE_SPECIES) and res_val is not None:
                spin.setDecimals(1)
                spin.setSpecialValueText(
                    self.tr("Auto ({size})").format(
                        size=length_text(res_val, style=LengthStyle.PLANT_SIZE)
                    )
                )
                spin.setValue(0.0)
                spin.setToolTip(self.tr("Not measured yet (uses species/target size)."))
            else:
                spin.setDecimals(1)
                spin.setSpecialValueText(self.tr("—"))
                spin.setValue(0.0)
                spin.setToolTip(self.tr("Not measured yet (uses species/target size)."))
            spin.blockSignals(False)

            status_lbl.setText(status_labels.get(res_src, ""))
            # On a dated curve the reset button removes ONLY an observation on the
            # displayed date; on an undated plant with a static measurement for
            # this dimension (no dated observations on it) it clears that static value.
            can_clear = has_direct_on_day or (
                planted is None and not direct_obs and legacy_val is not None
            )
            clear_btn.setEnabled(can_clear)

        from open_garden_planner.core.object_height import explicit_height_cm

        explicit_h = explicit_height_cm(meta_dict)
        if explicit_h is not None:
            self.height_override_notice.setText(
                self.tr("Effective height: {size} (custom override in Properties)").format(
                    size=length_text(explicit_h, style=LengthStyle.PLANT_SIZE)
                )
            )
            self.height_override_notice.setVisible(True)
        else:
            self.height_override_notice.setText("")
            self.height_override_notice.setVisible(False)

        # Pruning / target caps
        sp_h = species_dict.get("max_height_cm")
        sp_w = species_dict.get("max_spread_cm")
        self.target_height_spin.blockSignals(True)
        self.target_height_spin.setSpecialValueText(
            self.tr("Auto ({size})").format(
                size=length_text(float(sp_h), style=LengthStyle.PLANT_SIZE)
            )
            if isinstance(sp_h, (int, float)) and sp_h > 0
            else self.tr("Auto")
        )
        th = target_height_from_metadata(meta_dict)
        self.target_height_spin.setDecimals(decimals_for_display_cm(th, default=1))
        self.target_height_spin.setValue(float(th) if th is not None else 0.0)
        self.target_height_spin.blockSignals(False)
        self.clear_target_height_btn.setEnabled(th is not None)

        self.target_spread_spin.blockSignals(True)
        self.target_spread_spin.setSpecialValueText(
            self.tr("Auto ({size})").format(
                size=length_text(float(sp_w), style=LengthStyle.PLANT_SIZE)
            )
            if isinstance(sp_w, (int, float)) and sp_w > 0
            else self.tr("Auto")
        )
        tw = target_spread_from_metadata(meta_dict)
        self.target_spread_spin.setDecimals(decimals_for_display_cm(tw, default=1))
        self.target_spread_spin.setValue(float(tw) if tw is not None else 0.0)
        self.target_spread_spin.blockSignals(False)
        self.clear_target_spread_btn.setEnabled(tw is not None)

        self.growth_curve_preview.set_plant_state(
            species_dict,
            meta_dict,
            day,
            type_name,
            fallback_spread_cm=fallback_spread,
        )

    def _edit_current_dimension(self, dimension: Dimension, value: float, spin: QAbstractSpinBox) -> None:
        """Apply a plan-date height/spread edit as a control point on the growth curve.

        Zero is rejected on the spinboxes (keyboard/paste/arrows never silently
        delete a measurement or jump to a derived value — #1309); clearing is
        reserved for the explicit reset button.
        """
        item = self._current_plant_item
        if item is None:
            return
        if value <= 0.0:
            # Do not delete or trigger proportional fallback on typed/pasted 0.
            return
        meta = getattr(item, "metadata", None)
        meta_dict = meta if isinstance(meta, dict) else {}
        inst = meta_dict.get("plant_instance")
        inst_dict = inst if isinstance(inst, dict) else {}
        species = meta_dict.get("plant_species")
        species_dict = species if isinstance(species, dict) else {}
        planted = planting_date_from_metadata(meta_dict)
        has_obs = has_growth_observations(meta_dict)
        day = plan_day_of(item.scene())
        key = "current_height_cm" if dimension == "height" else "current_spread_cm"
        clean_val = float(value)

        details: dict[str, Any] = {}
        # Auto-preserve a manually shrunk static circle (e.g. bonsai oak) as target_spread_cm
        # when the user enters a measurement for the first time (#1309).
        if (
            not has_obs
            and current_height_from_metadata(meta_dict) is None
            and current_spread_from_metadata(meta_dict) is None
            and target_spread_from_metadata(meta_dict) is None
        ):
            radius = getattr(item, "radius", None)
            sp_max_w = species_dict.get("max_spread_cm")
            if (
                isinstance(radius, (int, float))
                and isinstance(sp_max_w, (int, float))
                and sp_max_w > 0
                and 0 < radius * 2.0 < sp_max_w * 0.99
                and (dimension != "spread" or clean_val < radius * 2.0)
            ):
                details["target_spread_cm"] = round(float(radius) * 2.0, 1)

        if planted is not None and day == planted and not inst_dict.get("size_observations"):
            details[key] = clean_val
        else:
            updated = upsert_observation(
                inst_dict,
                day,
                height_cm=clean_val if dimension == "height" else None,
                spread_cm=clean_val if dimension == "spread" else None,
                set_height=(dimension == "height"),
                set_spread=(dimension == "spread"),
            )
            normalized = normalize_plant_instance_growth(
                updated,
                explicit_observations=True,
            )
            norm_meta = {"plant_instance": normalized}
            details["size_observations"] = normalized.get("size_observations")
            if planted is not None:
                details["current_height_cm"] = current_height_from_metadata(norm_meta)
                details["current_spread_cm"] = current_spread_from_metadata(norm_meta)

        self._update_instance_fields(details, spin_widget=spin)
        self._refresh_growth_section(item)

    def _on_current_size_editing_finished(self) -> None:
        """Snap a zero-typed measurement spinbox back to the plant's real size (#1309)."""
        if self._current_plant_item is None:
            return
        if self.current_height_spin.value() <= 0.0 or self.current_spread_spin.value() <= 0.0:
            self._refresh_growth_section(self._current_plant_item)

    def _on_current_height_changed(self) -> None:
        """Handle plan-date height change."""
        if not self._current_plant_item:
            return
        self._edit_current_dimension(
            "height", self.current_height_spin.value(), self.current_height_spin
        )

    def _on_current_spread_changed(self) -> None:
        """Handle plan-date spread change."""
        if not self._current_plant_item:
            return
        self._edit_current_dimension(
            "spread", self.current_spread_spin.value(), self.current_spread_spin
        )

    def _on_clear_current_dimension(self, dimension: Dimension) -> None:
        """Explicitly clear ONLY the measurement on the active plan date (or undated static size)."""
        item = self._current_plant_item
        if item is None:
            return
        meta = getattr(item, "metadata", None)
        meta_dict = meta if isinstance(meta, dict) else {}
        inst = meta_dict.get("plant_instance")
        inst_dict = inst if isinstance(inst, dict) else {}
        day = plan_day_of(item.scene())
        planted = planting_date_from_metadata(meta_dict)
        obs = dict(observations_for_dimension(meta_dict, dimension))
        key = "current_height_cm" if dimension == "height" else "current_spread_cm"

        if day in obs:
            updated = remove_observation(inst_dict, day, dimension=dimension)
            normalized = normalize_plant_instance_growth(
                updated,
                explicit_observations=True,
            )
            norm_meta = {"plant_instance": normalized}
            details: dict[str, Any] = {
                "size_observations": normalized.get("size_observations"),
            }
            if planted is not None:
                details["current_height_cm"] = current_height_from_metadata(norm_meta)
                details["current_spread_cm"] = current_spread_from_metadata(norm_meta)
            self._update_instance_fields(details)
        elif planted is None and not obs:
            self._update_instance_fields({key: None})
        else:
            # Date-specific reset never erases measurements on other dates (#1309).
            return
        self._refresh_growth_section(item)

    def _on_target_height_changed(self) -> None:
        if not self._current_plant_item:
            return
        val = self.target_height_spin.value()
        self._update_instance_fields(
            {"target_height_cm": float(val) if val > 0 else None},
            spin_widget=self.target_height_spin,
        )
        self._refresh_growth_section(self._current_plant_item)

    def _on_target_spread_changed(self) -> None:
        if not self._current_plant_item:
            return
        val = self.target_spread_spin.value()
        self._update_instance_fields(
            {"target_spread_cm": float(val) if val > 0 else None},
            spin_widget=self.target_spread_spin,
        )
        self._refresh_growth_section(self._current_plant_item)

    def _on_clear_target_dimension(self, dimension: Dimension) -> None:
        if not self._current_plant_item:
            return
        key = "target_height_cm" if dimension == "height" else "target_spread_cm"
        self._update_instance_fields({key: None})
        self._refresh_growth_section(self._current_plant_item)

    def _on_edit_growth_curve(self) -> None:
        """Open the interactive Paint.NET-style growth curve editor dialog."""
        item = self._current_plant_item
        if item is None:
            return
        meta = getattr(item, "metadata", None)
        meta_dict = meta if isinstance(meta, dict) else {}
        species = meta_dict.get("plant_species")
        inst = meta_dict.get("plant_instance")
        day = plan_day_of(item.scene())
        name = getattr(item, "name", "") or (
            species.get("common_name", "") if isinstance(species, dict) else ""
        )
        type_name = getattr(getattr(item, "object_type", None), "name", "TREE")
        radius = getattr(item, "radius", None)
        fallback_spread = (
            float(radius) * 2.0
            if isinstance(radius, (int, float)) and radius > 0
            else None
        )
        dialog = GrowthCurveDialog(
            plant_name=str(name),
            species=species if isinstance(species, dict) else {},
            instance=inst if isinstance(inst, dict) else {},
            plan_date=day,
            object_type_name=type_name,
            fallback_spread_cm=fallback_spread,
            parent=self,
        )
        if dialog.exec() == GrowthCurveDialog.DialogCode.Accepted:
            if dialog.has_changes():
                self._update_instance_fields(dialog.result_details())
            self._refresh_growth_section(item)

    def _on_notes_changed(self) -> None:
        """Stage a notes edit; the debounce timer commits one undo step (#559)."""
        if not self._current_plant_item or self._in_commit:
            return
        try:
            self._pending_notes_value = self.notes_edit.toPlainText() or None
            self._notes_has_pending = True
            self._notes_timer.start()
        except Exception:
            pass

    def _flush_pending_notes(self) -> None:
        """Commit a staged notes edit as one undoable step, if changed."""
        with contextlib.suppress(Exception):
            self._notes_timer.stop()
        if not self._notes_has_pending:
            return
        self._notes_has_pending = False
        value = self._pending_notes_value
        self._pending_notes_value = None
        if not self._current_plant_item:
            return
        plant_meta = cast(Any, self._current_plant_item).metadata
        current = (plant_meta.get("plant_instance", {}) or {}).get("notes")
        if value == current:
            return
        self._update_instance_metadata("notes", value)

    def _populate_seed_packet_combo(
        self, plant_data: PlantSpeciesData, instance_data: dict
    ) -> None:
        """Populate the seed packet combo box for the given plant."""
        from open_garden_planner.models.seed_inventory import get_seed_inventory

        self.seed_packet_combo.blockSignals(True)
        self.seed_packet_combo.clear()
        self.seed_packet_combo.addItem(self.tr("— No packet linked —"), None)

        store = get_seed_inventory()
        packets = store.all()
        species_lower = (plant_data.common_name or plant_data.scientific_name or "").lower()
        matching = [p for p in packets if species_lower and (
            species_lower in p.species_name.lower() or p.species_name.lower() in species_lower
        )]
        others = [p for p in packets if p not in matching]
        for p in matching + others:
            label = p.species_name
            if p.variety:
                label += f" ({p.variety})"
            label += f" [{p.purchase_year}]"
            self.seed_packet_combo.addItem(label, p.id)

        linked_id = instance_data.get("seed_packet_id")
        if linked_id:
            idx = self.seed_packet_combo.findData(linked_id)
            self.seed_packet_combo.setCurrentIndex(idx if idx >= 0 else 0)
        else:
            self.seed_packet_combo.setCurrentIndex(0)
        self.seed_packet_combo.blockSignals(False)

        packet = store.get(linked_id) if linked_id else None
        self._update_seed_packet_info(packet)

    def _on_seed_packet_changed(self) -> None:
        """Handle seed packet link change — save to plant instance metadata."""
        if not self._current_plant_item:
            return
        from open_garden_planner.models.seed_inventory import get_seed_inventory

        packet_id = self.seed_packet_combo.currentData()
        self._update_instance_metadata("seed_packet_id", packet_id)
        packet = get_seed_inventory().get(packet_id) if packet_id else None
        self._update_seed_packet_info(packet)

    def _on_units_profile_changed(self, _profile: UnitProfile) -> None:
        self._update_seed_packet_info(self._current_seed_packet)
        if self._current_plant_item is not None:
            self._refresh_growth_section(self._current_plant_item)

    def _update_seed_packet_info(self, packet) -> None:
        """Show germination info for the linked seed packet."""
        self._current_seed_packet = packet
        if packet is None:
            self.seed_packet_info_lbl.setText("")
            return
        parts = []
        if packet.germination_days_min is not None:
            days = str(packet.germination_days_min)
            if packet.germination_days_max and packet.germination_days_max != packet.germination_days_min:
                days += f"\u2013{packet.germination_days_max}"
            parts.append(self.tr("Germination: %1 days").replace("%1", days))
        if packet.germination_temp_opt_c is not None:
            parts.append(
                self.tr("Opt. temp: {temp}").format(
                    temp=temperature_text(packet.germination_temp_opt_c, decimals=0)
                )
            )
        if packet.cold_stratification:
            parts.append(self.tr("Cold stratification"))
        self.seed_packet_info_lbl.setText("  \u00b7  ".join(parts))

    def _on_add_custom_field(self) -> None:
        """Add a new custom field."""
        if not self._current_plant_item:
            return

        # Create a new custom field row
        self._add_custom_field_row("", "")

    def _add_custom_field_row(self, key: str, value: str) -> QWidget:
        """Add a custom field row widget.

        Args:
            key: Field name
            value: Field value

        Returns:
            The created row widget
        """
        row_widget = QWidget()
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(4)

        # Key input
        key_edit = QLineEdit()
        key_edit.setPlaceholderText(self.tr("Field name"))
        key_edit.setText(key)
        key_edit.setMaximumWidth(100)
        bind_signal(
            key_edit.editingFinished,
            lambda: self._on_custom_field_changed(),
            op="set_plant_details",
        )
        row_layout.addWidget(key_edit)

        # Value input
        value_edit = QLineEdit()
        value_edit.setPlaceholderText(self.tr("Value"))
        value_edit.setText(value)
        bind_signal(
            value_edit.editingFinished,
            lambda: self._on_custom_field_changed(),
            op="set_plant_details",
        )
        row_layout.addWidget(value_edit, 1)

        # Remove button
        remove_btn = QPushButton("×")
        remove_btn.setFixedWidth(24)
        remove_btn.setToolTip(self.tr("Remove this field"))
        bind_signal(
            remove_btn.clicked,
            lambda: self._on_remove_custom_field(row_widget),
            op="set_plant_details",
        )
        row_layout.addWidget(remove_btn)

        # Store references for later retrieval
        row_widget.key_edit = key_edit
        row_widget.value_edit = value_edit

        # Insert before the "Add Field" button
        insert_index = self.custom_fields_layout.count() - 1
        self.custom_fields_layout.insertWidget(insert_index, row_widget)

        return row_widget

    def _on_remove_custom_field(self, row_widget: QWidget) -> None:
        """Remove a custom field row.

        Args:
            row_widget: The row widget to remove
        """
        self.custom_fields_layout.removeWidget(row_widget)
        row_widget.deleteLater()
        self._on_custom_field_changed()

    def _on_custom_field_changed(self) -> None:
        """Handle custom field changes - update metadata."""
        if not self._current_plant_item:
            return

        # Collect all custom fields
        custom_fields = {}
        for i in range(self.custom_fields_layout.count() - 1):  # -1 to skip Add button
            item = self.custom_fields_layout.itemAt(i)
            if item and item.widget():
                row_widget = item.widget()
                if hasattr(row_widget, "key_edit") and hasattr(row_widget, "value_edit"):
                    key = row_widget.key_edit.text().strip()
                    value = row_widget.value_edit.text().strip()
                    if key:  # Only save if key is not empty
                        custom_fields[key] = value

        self._update_instance_metadata("custom_fields", custom_fields if custom_fields else None)

    def _update_instance_metadata(self, key: str, value: Any) -> None:
        """Update one plant instance field as a single undoable step (#559)."""
        sender = self.sender()
        spin = sender if isinstance(sender, QAbstractSpinBox) else None
        self._update_instance_fields({key: value}, spin_widget=spin)

    def _update_instance_fields(
        self,
        details: dict[str, Any],
        *,
        spin_widget: QAbstractSpinBox | None = None,
    ) -> None:
        """Update one or more plant instance fields as ONE undoable step (#559, #1309)."""
        if not self._current_plant_item:
            return
        if self._in_commit:
            return

        from open_garden_planner.core.commands import PlantInstanceEditCommand
        from open_garden_planner.ui.operations.context import in_plan_scene, item_context
        from open_garden_planner.ui.operations.properties import set_plant_details
        from open_garden_planner.ui.plant_details_apply import plant_details_command

        item = self._current_plant_item
        if not in_plan_scene(item):
            # A plant in no plan (a loose item a test builds): no plan to write,
            # so the edit is applied to it directly, as the panel always did.
            try:
                command = plant_details_command(item, details)
            except OperationRefused:
                return
            command.execute()
            item.update()
            return
        context = item_context(self, item, self._command_manager)
        if context is None:  # pragma: no cover - an item in a plan's scene has a context
            return
        manager = context.command_manager
        spin = spin_widget
        pending = self._last_spin_cmd
        merge_into = (
            pending
            if spin is not None
            and isinstance(pending, PlantInstanceEditCommand)
            and getattr(pending, "_cmd_kind", None) == "instance"
            and manager.peek_undo() is pending
            and pending._item is item
            and self._last_spin_widget is spin
            else None
        )
        try:
            set_plant_details(context, item_id=str(item.item_id), details=details)
        except OperationRefused as refused:
            if refused.code != "unchanged":
                logger.warning("Plant detail not saved: %s", refused)
            return
        top = manager.peek_undo()
        if merge_into is not None and isinstance(top, PlantInstanceEditCommand):
            merge_into.absorb_applied(top)
            manager.discard(top)
        elif isinstance(top, PlantInstanceEditCommand):
            top._cmd_kind = "instance"  # type: ignore[attr-defined]
            self._last_spin_cmd = top if spin is not None else None
            self._last_spin_widget = spin
        else:
            self._last_spin_cmd = None
            self._last_spin_widget = None

        item.update()
        note_plan_changed(item.scene())

    def _register_refresh(self, widget: QWidget, refresher: Callable[[PlantSpeciesData], None]) -> None:
        self._trait_refreshers.append((widget, refresher))

    def _refresh_traits(self, data: PlantSpeciesData) -> None:
        for widget, refresher in self._trait_refreshers:
            previous = widget.blockSignals(True)
            try:
                refresher(data)
            finally:
                widget.blockSignals(previous)
        guild = getattr(self._current_plant_item, "metadata", {}).get("guild")
        if isinstance(guild, dict):
            from open_garden_planner.ui.widgets.trait_filters import trait_label

            role_value = guild.get("role")
            role = self.tr("Centre") if role_value == "centre" else trait_label(role_value) if isinstance(role_value, str) and role_value in {v.value for v in PlantFunction} else self.tr("Invalid role")
            name = guild.get("name") or guild.get("guild_id", "")
            scene = self._current_plant_item.scene() if self._current_plant_item is not None else None
            if scene is not None and guild.get("role") != "centre":
                from open_garden_planner.core.guild_commands import guild_members

                centre = next((plant for plant in guild_members(scene, guild.get("guild_id", "")) if plant.metadata["guild"].get("role") == "centre"), None)
                if centre is not None:
                    name = centre.metadata["guild"].get("name", name)
            self.guild_label.setText(self.tr("{name} — {role}").format(name=name, role=role))
        else:
            self.guild_label.setText(self.tr("No guild"))

    def _refresh_layer(self, data: PlantSpeciesData) -> None:
        self.layer_combo.setCurrentIndex(self.layer_combo.findData(data.permaculture_layer.value))

    def _refresh_functions(self, data: PlantSpeciesData) -> None:
        values = {f.value for f in data.functions}
        for i in range(self.functions_list.count()):
            row = cast(QListWidgetItem, self.functions_list.item(i))
            row.setCheckState(Qt.CheckState.Checked if row.data(Qt.ItemDataRole.UserRole) in values
                              else Qt.CheckState.Unchecked)

    def _on_layer_changed(self) -> None:
        from open_garden_planner.ui.plant_traits import change_trait

        if self._current_plant_item is not None:
            change_trait(self._current_plant_item, "permaculture_layer", self.layer_combo.currentData())

    def _on_functions_changed(self) -> None:
        from open_garden_planner.ui.plant_traits import change_trait

        if self._current_plant_item is not None:
            values = [cast(QListWidgetItem, self.functions_list.item(i)).data(Qt.ItemDataRole.UserRole)
                      for i in range(self.functions_list.count())
                      if cast(QListWidgetItem, self.functions_list.item(i)).checkState() == Qt.CheckState.Checked]
            change_trait(self._current_plant_item, "functions", values)

    def set_selected_items(self, items: list[QGraphicsItem]) -> None:
        """Update panel based on selected items.

        Args:
            items: List of selected graphics items
        """
        # A genuine selection change must not drop a coalesced notes edit for
        # the previous item: flush it as its own undo step before switching.
        # Same-item notifications (mid-typing) must NOT flush here.
        if (
            self._current_plant_item is not None
            and (len(items) != 1 or items[0] is not self._current_plant_item)
        ):
            with contextlib.suppress(Exception):
                self._flush_pending_notes()
            self._last_spin_cmd = None
            self._last_spin_widget = None
        # Consume a history transition first (#560): it outranks both the
        # trait-only fast path and the focus guard below.
        history = self._history_pending
        self._history_pending = False
        # Defensive backstop (#206): this panel reuses persistent widgets and
        # re-pushes values via _show_plant_data on every call. If it is called
        # for the *same* item that is already displayed while one of its own
        # editable fields holds focus (e.g. a stray signal mid-edit), skip the
        # re-push so it cannot stomp the active edit / drop the caret — the sole
        # reason the unguarded sibling here was "safe only by luck" (issue #200).
        # A genuine selection change still falls through and updates the panel.
        if len(items) == 1 and items[0] is self._current_plant_item:
            self._refresh_lifetime_dates(items[0])
            species = getattr(items[0], "metadata", {}).get("plant_species")
            if isinstance(species, dict):
                data = PlantSpeciesData.from_dict(species)
                self._refresh_traits(data)
                # Trait-only commands must never reset scroll position or active edits.
                old = self._current_plant_data
                if old is not None:
                    before, after = old.to_dict(), data.to_dict()
                    for field in ("permaculture_layer", "functions"):
                        before.pop(field, None)
                        after.pop(field, None)
                    if (before == after and not history and
                            getattr(self, "_shown_instance", None) == getattr(items[0], "metadata", {}).get("plant_instance", {})):
                        from open_garden_planner.core.object_height import explicit_height_cm

                        cur_radius = getattr(items[0], "radius", None)
                        cur_explicit_h = explicit_height_cm(getattr(items[0], "metadata", None))
                        if (
                            cur_radius != getattr(self, "_shown_radius", None)
                            or cur_explicit_h != getattr(self, "_shown_explicit_height", None)
                        ):
                            self._shown_radius = cur_radius
                            self._shown_explicit_height = cur_explicit_h
                            self._refresh_growth_section(items[0])
                        self._current_plant_data = data
                        return
        restore_editor = self._capture_active_editor() if (
            len(items) == 1 and items[0] is self._current_plant_item and not history
        ) else None
        # History transitions (#560) refresh even a focused editor; an
        # uncommitted notes edit is dropped (see below), not committed.
        if history:
            # Discard, never flush: committing here would push a NEW command
            # right after an undo/redo and wipe the redo stack. The refresh
            # below repaints the notes box from the model.
            with contextlib.suppress(Exception):
                self._notes_timer.stop()
            self._notes_has_pending = False
            self._pending_notes_value = None

        # Check if exactly one plant item is selected
        if len(items) != 1:
            self._hide_details()
            return

        item = items[0]

        # Check if it's a plant type
        if not hasattr(item, "object_type"):
            self._hide_details()
            return

        object_type = item.object_type
        if object_type not in (ObjectType.TREE, ObjectType.SHRUB, ObjectType.PERENNIAL):
            self._hide_details()
            return

        # Store current plant item for Create Custom functionality
        self._current_plant_item = item

        # Check if it has plant metadata / species data. Even without a species,
        # keep instance growth controls accessible so a capped/measured
        # species-less plant can still be inspected, edited or unlocked (#1309).
        species_data = (
            item.metadata.get("plant_species")
            if hasattr(item, "metadata") and isinstance(item.metadata, dict)
            else None
        )
        if not species_data:
            self._in_commit = True
            try:
                self._show_no_metadata()
                self._shown_instance = deepcopy(
                    item.metadata.get("plant_instance", {})
                    if hasattr(item, "metadata") and isinstance(item.metadata, dict)
                    else {}
                )
                from open_garden_planner.core.object_height import explicit_height_cm

                self._shown_radius = getattr(item, "radius", None)
                self._shown_explicit_height = explicit_height_cm(
                    getattr(item, "metadata", None)
                )
            finally:
                if restore_editor is not None:
                    restore_editor()
                self._in_commit = False
            return

        # Deserialize and display. Programmatic pushes must not create nested
        # commands: guard the whole push (P1-4). Every push path blocks its
        # own signals today, but a guard that never guards is worse than none.
        self._in_commit = True
        self._preserve_custom_editor = restore_editor is not None
        try:
            if isinstance(species_data, dict):
                plant_data = PlantSpeciesData.from_dict(species_data)
                self._show_plant_data(plant_data, item)
            elif isinstance(species_data, PlantSpeciesData):
                self._show_plant_data(species_data, item)
            else:
                self._show_no_metadata()
            self._shown_instance = deepcopy(item.metadata.get("plant_instance", {}))
            from open_garden_planner.core.object_height import explicit_height_cm

            self._shown_radius = getattr(item, "radius", None)
            self._shown_explicit_height = explicit_height_cm(getattr(item, "metadata", None))
        except Exception:
            self._show_no_metadata()
        finally:
            if restore_editor is not None:
                restore_editor()
            self._preserve_custom_editor = False
            self._in_commit = False

    def _capture_active_editor(self) -> Callable[[], None] | None:
        """Protect only the active input while unrelated model fields refresh."""
        focused = QApplication.focusWidget()
        if focused is None or not self.isAncestorOf(focused):
            return None
        if isinstance(focused, QDoubleSpinBox):
            focused = focused.lineEdit()
            if focused is None:
                return None
        if isinstance(focused, QLineEdit):
            text, cursor = focused.text(), focused.cursorPosition()
            start, selected = focused.selectionStart(), focused.selectedText()
            parent = focused.parentWidget()
            spin = parent if isinstance(parent, QDoubleSpinBox) else None
            value = spin.value() if spin is not None else 0.0

            def restore_line() -> None:
                if spin is not None:
                    with QSignalBlocker(spin):
                        spin.setValue(value)
                with QSignalBlocker(focused):
                    focused.setText(text)
                    focused.setCursorPosition(cursor)
                    if start >= 0:
                        focused.setSelection(start, len(selected))

            return restore_line
        if isinstance(focused, QPlainTextEdit):
            text, text_cursor = focused.toPlainText(), focused.textCursor()
            position, anchor = text_cursor.position(), text_cursor.anchor()
            scroll = focused.verticalScrollBar().value()

            def restore_notes() -> None:
                with QSignalBlocker(focused):
                    focused.setPlainText(text)
                    restored_cursor = focused.textCursor()
                    restored_cursor.setPosition(anchor)
                    restored_cursor.setPosition(position, restored_cursor.MoveMode.KeepAnchor)
                    focused.setTextCursor(restored_cursor)
                    focused.verticalScrollBar().setValue(scroll)

            return restore_notes
        return None

    def _holds_field_focus(self) -> bool:
        """True when one of this panel's editable input widgets currently has focus."""
        fw = QApplication.focusWidget()
        return (
            fw is not None
            and isinstance(fw, (QAbstractSpinBox, QLineEdit, QPlainTextEdit))
            and self.isAncestorOf(fw)
        )

    def _hide_details(self) -> None:
        """Hide plant details and show 'no selection' message."""
        self._current_plant_data = None
        self._current_plant_item = None
        self._update_favorite_button()
        self._clear_profile_header()
        self.no_selection_label.setText(self.tr("Select a plant to view details"))
        self.no_selection_label.setVisible(True)

        # Hide all species form rows; keep the instance growth-curve controls
        # accessible for a selected plant so measurements and pruning caps remain
        # editable even after a species is removed (#1309).
        for i in range(self.details_form.rowCount()):
            show_row = (
                self._current_plant_item is not None
                and self._growth_form_start_row <= i < self._growth_form_end_row
            )
            label_item = self.details_form.itemAt(i, QFormLayout.ItemRole.LabelRole)
            field_item = self.details_form.itemAt(i, QFormLayout.ItemRole.FieldRole)
            if label_item and label_item.widget():
                label_item.widget().setVisible(show_row)
            if field_item:
                if field_item.widget():
                    field_item.widget().setVisible(show_row)
                elif field_item.layout():
                    layout = field_item.layout()
                    for j in range(layout.count()):
                        widget = layout.itemAt(j).widget()
                        if widget:
                            widget.setVisible(show_row)
        if self._current_plant_item is not None:
            self._refresh_growth_section(self._current_plant_item)

    def _clear_profile_header(self) -> None:
        """Remove species identity and attribution when no species is displayed."""
        for label in (
            self._profile_name, self._profile_scientific, self._profile_description,
            self._profile_source, self._profile_links, self._profile_thumbnail,
        ):
            label.clear()
        self._profile_header.hide()
        if hasattr(self, "_license_label"):
            self._license_label.clear()
            self._license_label.hide()
        self._favorite_btn.setToolTip("")

        # The collapsible panel's source hint belongs to the same identity.
        parent_widget = self.parent()
        while parent_widget:
            if hasattr(parent_widget, "set_info_tooltip"):
                parent_widget.set_info_tooltip("")
                break
            parent_widget = parent_widget.parent()

    def _show_no_metadata(self) -> None:
        """Show message that selected plant has no metadata."""
        # Keep the plant item reference so Create Custom can use it
        # self._current_plant_item is set by set_selected_items
        self._current_plant_data = None
        self._update_favorite_button()
        self._clear_profile_header()
        self.no_selection_label.setText(
            self.tr(
                "No species data.\n\n"
                "Click 'Search' to find species online,\n"
                "or 'Create Custom' to define your own."
            )
        )
        self.no_selection_label.setVisible(True)

        # Hide all species form rows; keep the instance growth-curve controls
        # accessible for a selected plant so measurements and pruning caps remain
        # editable even after a species is removed (#1309).
        for i in range(self.details_form.rowCount()):
            show_row = (
                self._current_plant_item is not None
                and self._growth_form_start_row <= i < self._growth_form_end_row
            )
            label_item = self.details_form.itemAt(i, QFormLayout.ItemRole.LabelRole)
            field_item = self.details_form.itemAt(i, QFormLayout.ItemRole.FieldRole)
            if label_item and label_item.widget():
                label_item.widget().setVisible(show_row)
            if field_item:
                if field_item.widget():
                    field_item.widget().setVisible(show_row)
                elif field_item.layout():
                    layout = field_item.layout()
                    for j in range(layout.count()):
                        widget = layout.itemAt(j).widget()
                        if widget:
                            widget.setVisible(show_row)
        if self._current_plant_item is not None:
            self._refresh_growth_section(self._current_plant_item)

    def _show_plant_data(
        self, plant_data: PlantSpeciesData, plant_item: QGraphicsItem
    ) -> None:
        """Display plant species data.

        Args:
            plant_data: Plant species data to display
            plant_item: The graphics item this data belongs to
        """
        self._current_plant_data = plant_data
        self._current_plant_item = plant_item
        self._refresh_traits(plant_data)
        self.no_selection_label.setVisible(False)

        # Show all form widgets
        for i in range(self.details_form.rowCount()):
            label_item = self.details_form.itemAt(i, QFormLayout.ItemRole.LabelRole)
            field_item = self.details_form.itemAt(i, QFormLayout.ItemRole.FieldRole)
            if label_item and label_item.widget():
                label_item.widget().setVisible(True)
            if field_item:
                # Could be a widget or a layout
                if field_item.widget():
                    field_item.widget().setVisible(True)
                elif field_item.layout():
                    # Show all widgets in the layout (e.g., hardiness min/max)
                    layout = field_item.layout()
                    for j in range(layout.count()):
                        widget = layout.itemAt(j).widget()
                        if widget:
                            widget.setVisible(True)

        # Scroll to top to show basic identity fields
        # Find the scroll area parent
        scroll_parent = self.info_widget.parent()
        if scroll_parent and hasattr(scroll_parent, 'ensureVisible'):
            scroll_parent.ensureVisible(0, 0)

        # === BASIC IDENTITY ===

        self.common_edit.setText(plant_data.common_name or "")
        self.scientific_edit.setText(plant_data.scientific_name or "")
        self.family_edit.setText(plant_data.family or "")

        # === PLANT CHARACTERISTICS ===

        # Cycle - set combo box selection (block signals to avoid triggering changes)
        self.cycle_combo.blockSignals(True)
        cycle_index = self.cycle_combo.findData(plant_data.cycle.value)
        if cycle_index >= 0:
            self.cycle_combo.setCurrentIndex(cycle_index)
        else:
            # If unknown or not found, default to first item
            self.cycle_combo.setCurrentIndex(0)
        self.cycle_combo.blockSignals(False)

        # === REPRODUCTIVE CHARACTERISTICS ===

        # Flower Type
        self.flower_type_combo.blockSignals(True)
        flower_type_index = self.flower_type_combo.findData(plant_data.flower_type.value)
        if flower_type_index >= 0:
            self.flower_type_combo.setCurrentIndex(flower_type_index)
        else:
            self.flower_type_combo.setCurrentIndex(0)
        self.flower_type_combo.blockSignals(False)

        # Pollination Type
        self.pollination_combo.blockSignals(True)
        pollination_index = self.pollination_combo.findData(plant_data.pollination_type.value)
        if pollination_index >= 0:
            self.pollination_combo.setCurrentIndex(pollination_index)
        else:
            self.pollination_combo.setCurrentIndex(0)
        self.pollination_combo.blockSignals(False)

        # === CARE REQUIREMENTS ===

        # Sun
        self.sun_combo.blockSignals(True)
        sun_index = self.sun_combo.findData(plant_data.sun_requirement.value)
        if sun_index >= 0:
            self.sun_combo.setCurrentIndex(sun_index)
        else:
            # If unknown or not found, default to first item
            self.sun_combo.setCurrentIndex(0)
        self.sun_combo.blockSignals(False)

        # Water
        self.water_combo.blockSignals(True)
        water_index = self.water_combo.findData(plant_data.water_needs.value)
        if water_index >= 0:
            self.water_combo.setCurrentIndex(water_index)
        else:
            # If unknown or not found, default to first item
            self.water_combo.setCurrentIndex(0)
        self.water_combo.blockSignals(False)

        # === GROWTH INFORMATION ===

        # Max Height
        self.max_height_spin.blockSignals(True)
        self.max_height_spin.setValue(plant_data.max_height_cm or 0)
        self.max_height_spin.blockSignals(False)

        # Max Spread
        self.max_spread_spin.blockSignals(True)
        self.max_spread_spin.setValue(plant_data.max_spread_cm or 0)
        self.max_spread_spin.blockSignals(False)

        # === EDIBILITY ===

        # Edible checkbox
        self.edible_checkbox.blockSignals(True)
        self.edible_checkbox.setChecked(plant_data.edible)
        self.edible_checkbox.blockSignals(False)

        # Edible parts
        if plant_data.edible_parts:
            parts_text = display_edible_parts(plant_data.edible_parts)
            self.edible_parts_edit.setText(parts_text)
        else:
            self.edible_parts_edit.setText("")

        # === HARDINESS ===

        # Hardiness zones
        self.hardiness_min_spin.blockSignals(True)
        self.hardiness_min_spin.setValue(plant_data.hardiness_zone_min or 0)
        self.hardiness_min_spin.blockSignals(False)

        self.hardiness_max_spin.blockSignals(True)
        self.hardiness_max_spin.setValue(plant_data.hardiness_zone_max or 0)
        self.hardiness_max_spin.blockSignals(False)

        # Soil requirements (US-12.10d)
        self.ph_min_spin.blockSignals(True)
        self.ph_min_spin.setValue(plant_data.ph_min or 0.0)
        self.ph_min_spin.blockSignals(False)
        self.ph_max_spin.blockSignals(True)
        self.ph_max_spin.setValue(plant_data.ph_max or 0.0)
        self.ph_max_spin.blockSignals(False)
        self._set_combo_data(self.n_demand_combo, plant_data.n_demand)
        self._set_combo_data(self.p_demand_combo, plant_data.p_demand)
        self._set_combo_data(self.k_demand_combo, plant_data.k_demand)
        self._set_combo_data(self.nutrient_demand_combo, plant_data.nutrient_demand)

        # === PLANT INSTANCE FIELDS ===

        # Get instance data from item metadata
        instance_data = {}
        if hasattr(plant_item, "metadata") and plant_item.metadata:
            instance_data = plant_item.metadata.get("plant_instance", {})

        # Variety
        self.variety_edit.setText(instance_data.get("variety_cultivar") or "")

        # Planting date
        planting_date_str = instance_data.get("planting_date")
        planting_date_val = None
        self.planting_date_edit.blockSignals(True)
        if planting_date_str:
            try:
                planting_date_val = date.fromisoformat(planting_date_str)
                self.planting_date_edit.setDate(QDate(planting_date_val))
            except (ValueError, TypeError):
                # If invalid date, default to today
                self.planting_date_edit.setDate(QDate.currentDate())
        else:
            # No date saved - default to today
            self.planting_date_edit.setDate(QDate.currentDate())
        self.planting_date_edit.blockSignals(False)
        self._refresh_lifetime_dates(plant_item)

        # Update age label and plan-date growth controls (#1309)
        self._update_age_label(planting_date_val)
        self._refresh_growth_section(plant_item)

        # Notes
        self.notes_edit.blockSignals(True)
        self.notes_edit.setPlainText(instance_data.get("notes") or "")
        self.notes_edit.blockSignals(False)

        # === CUSTOM FIELDS ===

        # Keep an active custom-field editor alive during ordinary refreshes.
        focused = QApplication.focusWidget()
        preserve_custom = getattr(self, "_preserve_custom_editor", False) and focused is not None and self.custom_fields_widget.isAncestorOf(focused)
        if not preserve_custom:
            while self.custom_fields_layout.count() > 1:  # Keep the Add button
                custom_row = self.custom_fields_layout.takeAt(0)
                if custom_row and custom_row.widget():
                    custom_row.widget().deleteLater()
            for key, value in instance_data.get("custom_fields", {}).items():
                self._add_custom_field_row(key, str(value) if value else "")

        # === SEED PACKET LINK (US-9.6) ===
        self._populate_seed_packet_combo(plant_data, instance_data)

        # === SOURCE INFO ===
        # Set source info as tooltip on the panel header (via parent)
        source_text = self.tr("Data Source: {source}").format(
            source=plant_source_label(plant_data.data_source)
        )
        if plant_data.source_id:
            source_text += self.tr(" (ID: {id})").format(id=plant_data.source_id)

        # Find the CollapsiblePanel parent and set the info tooltip
        parent_widget = self.parent()
        while parent_widget:
            if hasattr(parent_widget, "set_info_tooltip"):
                parent_widget.set_info_tooltip(source_text)
                break
            parent_widget = parent_widget.parent()

        # === SOURCE LICENCE LINE ===
        # Show licence/attribution line for API-sourced plants
        from open_garden_planner.ui.plant_species_assignment import plant_source_license
        license_text = plant_source_license(plant_data.data_source)
        if license_text:
            if not hasattr(self, "_license_label"):
                self._license_label = QLabel()
                self._license_label.setWordWrap(True)
                set_text_role(self._license_label, "hint")
                # Insert after the button row, before the scroll area
                self.layout().insertWidget(2, self._license_label)
            self._license_label.setText(license_text)
            self._license_label.setVisible(True)
        elif hasattr(self, "_license_label"):
            self._license_label.setVisible(False)

        # === PROFILE HEADER (US-G2, issue #317) ===
        self._update_profile_header(plant_data)
        self._committed_species_form = self._species_form_signature()

    def _update_profile_header(self, plant_data: PlantSpeciesData) -> None:
        """Update the profile header with plant data (US-G2, issue #317).

        Shows thumbnail, names, description, source, and external links.
        """
        from open_garden_planner.services.plant_api.thumbnail_loader import (
            get_cached_thumbnail,
        )

        # Name
        name_parts = []
        if plant_data.common_name:
            name_parts.append(plant_data.common_name)
        if plant_data.scientific_name:
            name_parts.append(f"({plant_data.scientific_name})")
        self._profile_name.setText(" ".join(name_parts) if name_parts else "—")

        # Scientific name (separate line for readability)
        self._profile_scientific.setText(plant_data.scientific_name or "")

        # Description (truncated to 3 lines)
        desc = plant_data.description or ""
        if len(desc) > 200:
            desc = desc[:200] + "…"
        self._profile_description.setText(desc)
        self._profile_description.setVisible(bool(plant_data.description))

        # Source + licence
        from open_garden_planner.ui.plant_species_assignment import (
            plant_source_label,
            plant_source_license,
        )
        source_label = plant_source_label(plant_data.data_source)
        license_text = plant_source_license(plant_data.data_source)
        source_parts = [source_label]
        if license_text:
            source_parts.append(license_text)
        self._profile_source.setText(" · ".join(source_parts))
        self._profile_source.setVisible(bool(source_label))

        # External links
        links = []
        sci_name = plant_data.scientific_name
        if sci_name:
            from urllib.parse import quote
            encoded_name = quote(sci_name)
            # Wikipedia
            from open_garden_planner.app.settings import get_settings
            settings = get_settings()
            lang = settings.language if hasattr(settings, "language") else "en"
            if lang == "de":
                links.append(
                    f"<a href='https://de.wikipedia.org/wiki/{encoded_name}'>Wikipedia</a>"
                )
            else:
                links.append(
                    f"<a href='https://en.wikipedia.org/wiki/{encoded_name}'>Wikipedia</a>"
                )
            # PFAF
            links.append(
                f"<a href='https://pfaf.org/user/Plant.aspx?LatinName={encoded_name}'>PFAF</a>"
            )
            # POWO
            links.append(
                f"<a href='https://powo.science.kew.org/results?q={encoded_name}'>POWO</a>"
            )
        # Provider's own page
        if plant_data.data_source == "permapeople" and plant_data.slug:
            links.append(
                f"<a href='https://permapeople.org/plants/{plant_data.slug}'>Permapeople</a>"
            )
        self._profile_links.setText(" · ".join(links) if links else "")
        self._profile_links.setVisible(bool(links))

        # Thumbnail: the provider's photo when the species has one; until it is
        # there, and for a species without one, the plant's own drawing.
        thumb_url = plant_data.thumbnail_url or plant_data.image_url
        if thumb_url:
            cached = get_cached_thumbnail(thumb_url)
            if cached:
                from PyQt6.QtGui import QPixmap
                pixmap = QPixmap(str(cached))
                if not pixmap.isNull():
                    scaled = pixmap.scaled(
                        96, 96,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    self._profile_thumbnail.setPixmap(scaled)
                else:
                    self._show_drawn_thumbnail()
            else:
                self._show_drawn_thumbnail()
                self._start_thumbnail_fetch(thumb_url)
        else:
            self._show_drawn_thumbnail()

        # Show the header if there's any content
        has_content = bool(
            plant_data.common_name
            or plant_data.scientific_name
            or plant_data.description
            or thumb_url
        )
        self._profile_header.setVisible(has_content)

        # Update favorite button
        self._current_plant_data = plant_data
        self._update_favorite_button()

    def _show_drawn_thumbnail(self) -> None:
        """Show the selected plant as the plan draws it, where no photo is shown.

        The 118 bundled species carry no picture URL, so their profile showed a
        seedling emoji in an empty tile (#795). The app ships a drawing of every
        plant: the sprite on the canvas, resolved by the same rule
        (``core.plant_renderer.render_plant_pixmap``: species, then category,
        then the object type's default) and tinted like the item. Upright, not
        with the item's own turn. The emoji stays for an item that is no plant.
        """
        from PyQt6.QtGui import QPixmap

        from open_garden_planner.core.plant_renderer import is_plant_type, render_plant_pixmap

        item = self._current_plant_item
        object_type = getattr(item, "object_type", None)
        ratio = self._profile_thumbnail.devicePixelRatioF()
        sprite = None
        if item is not None and object_type is not None and is_plant_type(object_type):
            sprite = render_plant_pixmap(
                object_type,
                _PROFILE_SPRITE_PX * ratio,
                species=getattr(item, "plant_species", "") or "",
                category=getattr(item, "plant_category", None),
                tint_color=getattr(item, "fill_color", None),
            )
        if sprite is None:
            self._profile_thumbnail.setText("🌱")
            return
        # A copy: the renderer's cache hands the same pixmap to the canvas, which
        # must not get it back with this label's device pixel ratio.
        drawn = QPixmap(sprite)
        drawn.setDevicePixelRatio(ratio)
        self._profile_thumbnail.setPixmap(drawn)

    def shutdown(self) -> None:
        """Clean up background thumbnail worker on teardown (PF-LIF-12)."""
        if self._thumb_worker is not None:
            worker = self._thumb_worker
            self._thumb_worker = None
            worker.shutdown()

    def _start_thumbnail_fetch(self, url: str) -> None:
        """Start off-thread thumbnail download (US-G2, issue #765)."""
        if self._thumb_worker is not None:
            self._thumb_worker.shutdown()
            self._thumb_worker = None

        self._thumb_worker = _ThumbnailWorker(url, self)
        self._thumb_worker.thumbnail_ready.connect(self._on_thumbnail_ready)
        self._thumb_worker.start()

    def _on_thumbnail_ready(self, url: str, path: Any) -> None:
        """Handle downloaded thumbnail on the Qt main thread."""
        current_url = (
            (self._current_plant_data.thumbnail_url or self._current_plant_data.image_url)
            if self._current_plant_data
            else None
        )
        if url != current_url or path is None:
            return

        from PyQt6.QtGui import QPixmap

        pixmap = QPixmap(str(path))
        if not pixmap.isNull():
            scaled = pixmap.scaled(
                96,
                96,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._profile_thumbnail.setPixmap(scaled)

    def closeEvent(self, event: Any) -> None:
        """Clean up running worker before teardown."""
        self.shutdown()
        super().closeEvent(event)

    def _on_toggle_favorite(self) -> None:
        """Toggle favorite status for currently displayed plant."""
        if self._current_plant_data:
            toggle_favorite(self._list_store, self._current_plant_data, self)
            self._update_favorite_button()

    def _update_favorite_button(self) -> None:
        """Update favorite button state from store."""
        if not self._current_plant_data:
            self._favorite_btn.setEnabled(False)
            self._favorite_btn.setText("☆")
            return
        self._favorite_btn.setEnabled(True)
        is_fav = self._list_store.is_favorite(self._current_plant_data)
        self._favorite_btn.setText("⭐" if is_fav else "☆")
        self._favorite_btn.setToolTip(
            self.tr("Remove from Favorites") if is_fav else self.tr("Add to Favorites")
        )

    def _apply_species_to_item(
        self, plant_item: QGraphicsItem, plant_id: str
    ) -> bool:
        """Give a plant a custom-library species: one undo step (#213, #826, #1168).

        The agent's ``apply_custom_species`` (the operation Load Custom Plant and Create
        Custom run, and the Ctrl+K search for a custom result): the library record merged
        with the bundled calendar, the plant's species name/picture and its footprint. The
        panel-species rule applies to every caller, so a record sizes the same way here as
        in the Plant Details fields. A constrained plant takes the record as it always did
        here (``allow_constrained``, the panel's alone). Returns ``False`` when it was
        refused, with the reason in the canvas status bar.
        """
        from open_garden_planner.core.tools.refusal_messages import message_for
        from open_garden_planner.ui.operations.context import item_context
        from open_garden_planner.ui.operations.libraries import apply_custom_species
        from open_garden_planner.ui.operations.network import require_species_target

        context = item_context(self, plant_item, self._command_manager)
        if context is None:
            return False
        item_id = str(cast(Any, plant_item).item_id)
        try:
            require_species_target(
                context, item_id, allow_constrained=True, allow_group_member=True
            )
            apply_custom_species(
                context, item_id=item_id, plant_id=plant_id,
                allow_constrained=True, allow_group_member=True,
            )
        except OperationRefused as refused:
            if refused.code == "unchanged":
                return True  # already this record: nothing to do, nothing to say
            self._show_status(message_for(self.species_refusal_messages(), refused))
            return False
        return True

    @staticmethod
    def species_refusal_messages() -> dict[str, str]:
        """The status text Load and Create Custom Plant show for each refusal of their
        apply (``network.APPLY_SPECIES_CODES`` and ``libraries.APPLY_CUSTOM_SPECIES_CODES``):
        Search Plant Database's sentences."""
        from open_garden_planner.core.tools.refusal_messages import common_messages

        return {
            **common_messages(),
            "not_a_plant": QCoreApplication.translate(
                "GardenPlannerApp",
                "Select a plant object (tree, shrub, or perennial) to assign species data"
            ),
            "unchanged": QCoreApplication.translate(
                "GardenPlannerApp", "The plant already has this species data"
            ),
            "invalid_species": QCoreApplication.translate(
                "GardenPlannerApp", "The species record is incomplete"
            ),
            "not_a_bool": QCoreApplication.translate(
                "GardenPlannerApp", "The species record is incomplete"
            ),
            "unknown_plant": QCoreApplication.translate(
                "GardenPlannerApp", "The custom plant no longer exists"
            ),
        }

    def _show_status(self, text: str) -> None:
        """Show ``text`` in the window's status bar (the canvas view's), if any."""
        item = self._current_plant_item
        scene = item.scene() if item is not None else None
        for view in scene.views() if scene is not None else []:
            show = getattr(view, "set_status_message", None)
            if callable(show):
                show(text)
                return

    def _on_load_custom_plant(self) -> None:
        """Handle Load Custom Plant button click."""
        # Check if we have a selected plant item
        if not self._current_plant_item:
            QMessageBox.information(
                self,
                self.tr("No Plant Selected"),
                self.tr("Please select a plant object (tree, shrub, or perennial) first."),
            )
            return

        # Get custom plants from library
        library = get_plant_library()
        plants = library.get_all_plants()

        if not plants:
            QMessageBox.information(
                self,
                self.tr("No Custom Plants"),
                self.tr(
                    "Your custom plant library is empty.\n\n"
                    "Use 'Create Custom' to add plants, or use the Plants menu "
                    "to manage your custom plant library."
                ),
            )
            return

        # Show selection dialog
        from open_garden_planner.ui.dialogs.custom_plants_dialog import CustomPlantsDialog

        dialog = CustomPlantsDialog(self)
        dialog.setWindowTitle(self.tr("Select Custom Plant"))
        if dialog.exec() and dialog.selected_plant and dialog.selected_plant_id:
            # Assign the selected library record to the item (one undo step).
            plant_item = self._current_plant_item
            if not self._apply_species_to_item(plant_item, dialog.selected_plant_id):
                return

            # Show the plant data for editing
            self._show_plant_data(dialog.selected_plant, plant_item)

    def _on_create_custom_plant(self) -> None:
        """Handle Create Custom Plant button click."""
        # Check if we have a selected plant item
        if not self._current_plant_item:
            QMessageBox.information(
                self,
                self.tr("No Plant Selected"),
                self.tr("Please select a plant object (tree, shrub, or perennial) first."),
            )
            return

        # Create a new custom plant species
        custom_plant = PlantSpeciesData(
            scientific_name=self.tr("Custom Species"),
            common_name=self.tr("My Custom Plant"),
            data_source="custom",
        )

        # Store the current plant item reference
        plant_item = self._current_plant_item

        # Register it in the library first (an app-wide store, not undoable), then give
        # the placed plant that library record through the same operation Load Custom
        # Plant runs (#1168).
        try:
            plant_id = save_custom_plant(
                library_context(self), fields=custom_plant.to_dict(), trusted=True
            )["plant_id"]
        except OperationRefused as refused:
            from open_garden_planner.ui.library_actions import show_library_save_error

            if not show_library_save_error(refused, self):
                logger.warning("Custom plant not created: %s", refused)
            return
        custom_plant.source_id = plant_id

        # Assign to the selected plant item (undoable + repaints canvas)
        if not self._apply_species_to_item(plant_item, plant_id):
            return

        # Show the plant data for editing
        self._show_plant_data(custom_plant, plant_item)

    def refresh_theme_icons(self) -> None:
        """Re-tint the panel's reset buttons when the app switches theme."""
        icon = get_icon("undo", 14)
        if icon is None:
            return
        for btn in (
            self.clear_current_height_btn,
            self.clear_current_spread_btn,
            self.clear_target_height_btn,
            self.clear_target_spread_btn,
        ):
            btn.setIcon(icon)
